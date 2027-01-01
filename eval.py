"""
Content quality eval harness for AI Landscape Dashboard.

Checks current content/*.json against a golden set of expected items,
measures cross-run stability, and validates structural health.

Usage:
    python eval.py                   # full eval, prints report
    python eval.py --section=models  # one section only
    python eval.py --save            # save results to eval_results.json

Extend the GOLDEN dict below to add more known-good items over time.
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

CONTENT_DIR = Path(__file__).parent / "content"
PREV_RESULTS_PATH = Path(__file__).parent / "eval_results.json"


# ── golden set ─────────────────────────────────────────────────────────────
# Format: {section_key: [{name, max_rank, url_contains}]}
# max_rank: item must appear at this rank or better (lower number)
# url_contains: substring that must appear in the item's url
GOLDEN: dict[str, list[dict]] = {
    "code_tools": [
        {"name": "GitHub Copilot",  "max_rank": 3,  "url_contains": "github.com"},
        {"name": "Grok Build",      "max_rank": 5,  "url_contains": "x.ai"},
        {"name": "Claude Code",     "max_rank": 8,  "url_contains": "claude"},
    ],
    "models": [
        {"name": "GPT",             "max_rank": 3,  "url_contains": "openai.com"},
        {"name": "Claude",          "max_rank": 5,  "url_contains": "anthropic"},
        {"name": "Gemini",          "max_rank": 5,  "url_contains": "google"},
    ],
    "ai_assistants": [
        {"name": "ChatGPT",         "max_rank": 2,  "url_contains": "chatgpt.com"},
        {"name": "Claude",          "max_rank": 5,  "url_contains": "claude.ai"},
        {"name": "Gemini",          "max_rank": 5,  "url_contains": "google"},
    ],
    "image_gen": [
        {"name": "Midjourney",      "max_rank": 3,  "url_contains": "midjourney"},
        {"name": "ChatGPT",         "max_rank": 5,  "url_contains": "chatgpt.com"},
    ],
    "enterprise_apis": [
        {"name": "Bedrock",         "max_rank": 3,  "url_contains": "amazon"},
        {"name": "Azure",           "max_rank": 3,  "url_contains": "microsoft"},
    ],
    "emerging_trends": [
        {"name": "Reasoning",       "max_rank": 5,  "url_contains": "http"},
        {"name": "Agents",          "max_rank": 5,  "url_contains": "http"},
    ],
}


# ── helpers ────────────────────────────────────────────────────────────────

def _normalize(name: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]", "", name.lower())


# Words that don't identify a product, dropped before comparing names between runs
_GENERIC = {
    "ai", "and", "api", "app", "by", "formerly", "fine", "for", "legacy", "mcp", "model", "models", "of",
    "platform", "server", "studio", "the", "tool", "tools", "tuning", "with",
}


def _name_variants(name: str) -> list[set]:
    """Word sets that identify a name: main text, plus any "formerly X" alias. Versions are ignored."""
    import re

    def words(text):
        found = [w.removesuffix("s") for w in re.findall(r"[a-z0-9]+", text.lower())]
        kept = {w for w in found if w not in _GENERIC and not re.fullmatch(r"v?\d+[a-z]?", w)}
        return kept or set(found)

    variants = [words(re.sub(r"\(.*?\)", " ", name))]
    variants += [words(alias) for alias in re.findall(r"formerly ([^)]+)", name, flags=re.I)]
    return [v for v in variants if v]


# Trend names are phrases that get reworded every run, so they are compared by subject.
# The first pattern that matches decides, so specific subjects come before broad ones.
_TREND_TOPICS = [
    ("reasoning", r"reasoning|inference-time|test-time"),
    ("coding", r"\bcod(e|ing)\b|software engineering"),
    ("computer use", r"computer[- ]use|browser|\bui agents?"),
    ("protocols", r"protocol|interoperab|\bmcp\b"),
    ("voice", r"voice|speech"),
    ("world models", r"world model"),
    ("robotics", r"robot|physical|embodied"),
    ("synthetic data", r"synthetic"),
    ("small models", r"small language|\bslms?\b|on-device|\bedge\b"),
    ("fine-tuning", r"fine-tun|distillation"),
    ("open models", r"open[- ](weight|source|model)"),
    ("agents", r"agentic|multi-agent|\bagents?\b"),
    ("multimodal", r"multi-?modal"),
    ("inference", r"inference|serving"),
]


def trend_topic(name: str) -> str | None:
    """Subject of a trend name, or None if it is not one of the known subjects."""
    import re
    return next((topic for topic, pattern in _TREND_TOPICS if re.search(pattern, name, re.I)), None)


def same_trend(a: str, b: str) -> bool:
    """True if two trend names cover the same subject."""
    x, y = trend_topic(a), trend_topic(b)
    return x == y if x and y else _same_item(a, b)


def _same_item(a: str, b: str) -> bool:
    """True if two names refer to the same item, ignoring versions and extra wording."""
    if _normalize(a) == _normalize(b):
        return True
    return any(x <= y or y <= x for x in _name_variants(a) for y in _name_variants(b))


def _compare_names(prev: list[str], new: list[str], key: str = "") -> tuple[float, list[str], list[str]]:
    """Returns (jaccard, added, dropped), pairing each name at most once and exact matches first."""
    prev_left, new_left = list(prev), list(new)
    for same in (lambda a, b: _normalize(a) == _normalize(b),
                 same_trend if key == "emerging_trends" else _same_item):
        for n in list(new_left):
            match = next((p for p in prev_left if same(p, n)), None)
            if match is not None:
                prev_left.remove(match)
                new_left.remove(n)
    common = len(new) - len(new_left)
    total = common + len(prev_left) + len(new_left)
    return (round(common / total, 2) if total else 1.0), new_left, prev_left


def _items_key(key: str) -> str:
    mapping = {
        "models": "models", "model_pricing": "models",
        "repositories": "platforms", "enterprise_apis": "platforms", "ml_platforms": "platforms",
        "databases": "databases",
        "emerging_trends": "trends",
        "ai_news": "items",
        "model_use_cases": "use_cases",
    }
    return mapping.get(key, "tools")


def _load_section(key: str) -> dict | None:
    path = CONTENT_DIR / f"{key}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def _fuzzy_match(needle: str, name: str) -> bool:
    """True if needle is a fuzzy substring of name (case/punct insensitive)."""
    n = _normalize(needle)
    h = _normalize(name)
    return n in h or h.startswith(n[:6])


# ── per-section checks ─────────────────────────────────────────────────────

def check_golden(key: str, data: dict) -> dict:
    """Check golden items are present and ranked correctly."""
    golds = GOLDEN.get(key, [])
    if not golds:
        return {"skipped": True, "reason": "no golden items defined"}

    items = data.get(_items_key(key), [])
    results = []
    for g in golds:
        matched = next(
            (item for item in items if _fuzzy_match(g["name"], item.get("name", ""))),
            None,
        )
        if matched is None:
            results.append({
                "name": g["name"], "status": "MISSING",
                "detail": "not found in output",
            })
        else:
            rank = matched.get("rank", 999)
            url = matched.get("url", "")
            rank_ok = rank <= g["max_rank"]
            url_ok = g["url_contains"].lower() in url.lower()
            status = "PASS" if (rank_ok and url_ok) else "FAIL"
            results.append({
                "name": g["name"],
                "status": status,
                "actual_rank": rank,
                "max_rank": g["max_rank"],
                "rank_ok": rank_ok,
                "url": url,
                "url_ok": url_ok,
            })

    total = len(results)
    passed = sum(1 for r in results if r["status"] == "PASS")
    return {
        "total": total,
        "passed": passed,
        "score": round(passed / total, 2) if total else 0,
        "items": results,
    }


def check_structure(key: str, data: dict) -> dict:
    """Check structural health: summary present, item count, URL validity."""
    errors = []
    warnings = []

    summary_field = "as_of" if key == "ai_news" else "summary"
    if not data.get(summary_field):
        errors.append(f"missing {summary_field!r} field")

    ik = _items_key(key)
    items = data.get(ik, [])

    if key == "voice_gen":
        tts = data.get("tts_tools", [])
        stt = data.get("stt_tools", [])
        if len(tts) < 3:
            warnings.append(f"tts_tools has only {len(tts)} items (expected ≥3)")
        if len(stt) < 3:
            warnings.append(f"stt_tools has only {len(stt)} items (expected ≥3)")
        items = tts + stt
    elif key not in ("coding_context", "llm_optimization", "model_use_cases"):
        if len(items) < 5:
            warnings.append(f"{ik!r} has only {len(items)} items (expected ≥5)")
        if len(items) > 20:
            warnings.append(f"{ik!r} has {len(items)} items (suspiciously many)")

    bad_urls = [
        item.get("name", "?") for item in items
        if item.get("url") and not item["url"].startswith("http")
    ]
    if bad_urls:
        errors.append(f"bad urls (not http): {bad_urls[:5]}")

    # News-specific: check date freshness
    if key == "ai_news":
        from datetime import datetime, timezone, timedelta
        cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")
        stale = [i.get("headline", "?")[:50] for i in items if i.get("date", "") < cutoff]
        if stale:
            warnings.append(f"{len(stale)} news item(s) older than 30 days")

    return {
        "errors": errors,
        "warnings": warnings,
        "item_count": len(items),
        "healthy": len(errors) == 0,
    }


def check_cross_run_stability(key: str, data: dict) -> dict:
    """Compare current output to previous eval results for rank stability."""
    if not PREV_RESULTS_PATH.exists():
        return {"skipped": True, "reason": "no previous eval_results.json"}

    try:
        prev = json.loads(PREV_RESULTS_PATH.read_text())
    except Exception:
        return {"skipped": True, "reason": "could not read eval_results.json"}

    prev_section = prev.get("sections", {}).get(key)
    if not prev_section or "item_names" not in prev_section:
        return {"skipped": True, "reason": "no previous item list for this section"}

    ik = _items_key(key)
    current_names = [i.get("name", "") for i in data.get(ik, [])[:10]]
    prev_names = prev_section["item_names"][:10]

    if not current_names or not prev_names:
        return {"skipped": True, "reason": "empty item list"}

    jaccard, added, removed = _compare_names(prev_names, current_names, key)

    status = "STABLE" if jaccard >= 0.6 else ("DRIFT" if jaccard >= 0.4 else "UNSTABLE")
    return {
        "jaccard": jaccard,
        "status": status,
        "added": sorted(added),
        "removed": sorted(removed),
    }


# ── main eval ──────────────────────────────────────────────────────────────

def eval_section(key: str) -> dict:
    data = _load_section(key)
    if data is None:
        return {"key": key, "status": "MISSING", "error": f"content/{key}.json not found"}

    structure = check_structure(key, data)
    golden = check_golden(key, data)
    stability = check_cross_run_stability(key, data)

    ik = _items_key(key)
    items = data.get(ik, []) if key != "voice_gen" else (
        data.get("tts_tools", []) + data.get("stt_tools", [])
    )

    overall = "PASS"
    if not structure["healthy"]:
        overall = "FAIL"
    elif not golden.get("skipped") and golden.get("score", 1) < 0.5:
        overall = "FAIL"
    elif structure["warnings"] or stability.get("status") == "UNSTABLE":
        overall = "WARN"

    return {
        "key": key,
        "overall": overall,
        "structure": structure,
        "golden": golden,
        "stability": stability,
        "item_names": [i.get("name", "") for i in items[:10]],
    }


def check_semantic_diff(
    key: str,
    new_data: dict,
    prev_data: dict,
    max_drop_pct: float = 0.20,
    min_jaccard: float = 0.50,
) -> dict:
    """
    Gate check: compare new vs previous content before committing a build.
    Fails if item count drops >max_drop_pct OR top-10 Jaccard similarity <min_jaccard.
    Returns {"ok": bool, "reason": str, "jaccard": float, "count_prev": int, "count_new": int}
    """
    ik = _items_key(key)
    if key == "voice_gen":
        prev_items = prev_data.get("tts_tools", []) + prev_data.get("stt_tools", [])
        new_items  = new_data.get("tts_tools", [])  + new_data.get("stt_tools", [])
    else:
        prev_items = prev_data.get(ik, [])
        new_items  = new_data.get(ik, [])

    n_prev, n_new = len(prev_items), len(new_items)

    # Count-drop gate
    if n_prev > 0:
        drop_pct = (n_prev - n_new) / n_prev
        if drop_pct > max_drop_pct:
            return {
                "ok": False,
                "reason": f"item count dropped {drop_pct:.0%} ({n_prev}→{n_new}), threshold {max_drop_pct:.0%}",
                "jaccard": None, "count_prev": n_prev, "count_new": n_new,
            }

    # Jaccard gate on top-10 names
    prev_names = [i.get("name", "") for i in prev_items[:10]]
    new_names  = [i.get("name", "") for i in new_items[:10]]
    if prev_names and new_names:
        jaccard, added, dropped = _compare_names(prev_names, new_names, key)
        if jaccard < min_jaccard:
            return {
                "ok": False,
                "reason": f"top-10 Jaccard={jaccard} < {min_jaccard} threshold; new: {added}; dropped: {dropped}",
                "jaccard": jaccard, "count_prev": n_prev, "count_new": n_new,
            }
    else:
        jaccard = None

    return {"ok": True, "reason": "ok", "jaccard": jaccard, "count_prev": n_prev, "count_new": n_new}


def run_semantic_diff_gate(
    sections: list[str] | None = None,
    prev_dir: Path | None = None,
    verbose: bool = True,
) -> dict:
    """
    Run check_semantic_diff for all sections using eval_results.json item_names as baseline.
    Returns {"passed": bool, "failures": list[dict], "warnings": list[dict]}
    """
    _SKIP = {"vendor_news_cache"}
    all_keys = sections or sorted(p.stem for p in CONTENT_DIR.glob("*.json")
                                  if p.stem not in _SKIP)

    failures, warnings = [], []

    if not PREV_RESULTS_PATH.exists():
        if verbose:
            print("  [diff-gate] No eval_results.json baseline — skipping diff gate")
        return {"passed": True, "failures": [], "warnings": [], "skipped": True}

    try:
        prev_eval = json.loads(PREV_RESULTS_PATH.read_text())
    except Exception:
        return {"passed": True, "failures": [], "warnings": [], "skipped": True}

    for key in all_keys:
        new_data = _load_section(key)
        if new_data is None:
            continue

        prev_section = prev_eval.get("sections", {}).get(key, {})
        prev_names = prev_section.get("item_names", [])
        if not prev_names:
            continue

        # Reconstruct a minimal prev_data dict from stored item_names
        ik = _items_key(key)
        prev_data = {ik: [{"name": n} for n in prev_names]}

        result = check_semantic_diff(key, new_data, prev_data)
        result["key"] = key
        if not result["ok"]:
            failures.append(result)
            if verbose:
                print(f"  [diff-gate] FAIL {key}: {result['reason']}")
        elif verbose and result.get("jaccard") is not None and result["jaccard"] < 0.70:
            warnings.append(result)
            print(f"  [diff-gate] WARN {key}: Jaccard={result['jaccard']} (low but above threshold)")

    passed = len(failures) == 0
    if verbose:
        status = "PASSED" if passed else f"FAILED ({len(failures)} section(s))"
        print(f"  [diff-gate] {status}")
    return {"passed": passed, "failures": failures, "warnings": warnings}


def run_eval(sections: list[str] | None = None, save: bool = False) -> dict:
    _SKIP = {"vendor_news_cache"}  # internal cache files, not content
    all_keys = sections or sorted(p.stem for p in CONTENT_DIR.glob("*.json")
                                  if p.stem not in _SKIP)

    results = {}
    for key in all_keys:
        results[key] = eval_section(key)

    summary = {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "total": len(results),
        "pass": sum(1 for r in results.values() if r.get("overall") == "PASS"),
        "warn": sum(1 for r in results.values() if r.get("overall") == "WARN"),
        "fail": sum(1 for r in results.values() if r.get("overall") in ("FAIL", "MISSING")),
    }

    output = {"summary": summary, "sections": results}

    _print_report(output)

    if save:
        PREV_RESULTS_PATH.write_text(json.dumps(output, indent=2))
        print(f"\nSaved to {PREV_RESULTS_PATH}")

    return output


def _print_report(output: dict):
    s = output["summary"]
    print(f"\n{'═'*62}")
    print(f"  AI Landscape Eval — {s['run_at'][:19]} UTC")
    print(f"{'═'*62}")
    print(f"  Total: {s['total']}  PASS: {s['pass']}  WARN: {s['warn']}  FAIL: {s['fail']}")
    print(f"{'─'*62}")

    for key, r in sorted(output["sections"].items()):
        if r.get("status") == "MISSING":
            print(f"  {'❌':3} {key:<22} MISSING")
            continue

        icon = {"PASS": "✅", "WARN": "⚠️ ", "FAIL": "❌"}.get(r["overall"], "?")
        st = r.get("structure", {})
        g = r.get("golden", {})
        stab = r.get("stability", {})

        parts = [f"items={st.get('item_count', '?')}"]
        if not g.get("skipped"):
            parts.append(f"golden={g.get('passed', 0)}/{g.get('total', 0)}")
        if not stab.get("skipped"):
            parts.append(f"jaccard={stab.get('jaccard', '?')} ({stab.get('status', '?')})")

        print(f"  {icon} {key:<22} {r['overall']:<6}  {', '.join(parts)}")

        for e in st.get("errors", []):
            print(f"       ERROR: {e}")
        for w in st.get("warnings", [])[:2]:
            print(f"       warn:  {w}")
        for item in g.get("items", []):
            if item.get("status") != "PASS":
                print(f"       golden FAIL: {item['name']} — {item.get('detail', '')} "
                      f"rank={item.get('actual_rank','?')} (max {item.get('max_rank','?')})")

    print(f"{'═'*62}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Content quality eval harness",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--section", help="Evaluate one section only")
    parser.add_argument("--save", action="store_true", help="Save results to eval_results.json")
    parser.add_argument("--diff-gate", action="store_true",
                        help="Run semantic diff gate against eval_results.json baseline; exit 1 on failure")
    args = parser.parse_args()

    if args.diff_gate:
        sections = [args.section] if args.section else None
        diff = run_semantic_diff_gate(sections=sections, verbose=True)
        sys.exit(0 if diff["passed"] else 1)

    sections = [args.section] if args.section else None
    result = run_eval(sections=sections, save=args.save)
    fails = result["summary"]["fail"]
    sys.exit(1 if fails > 0 else 0)
