"""
Rename / acquisition / discontinuation watch for content/*.json

Problem it solves: the pipeline propagates a known rename well (via generator
prompts + url_overrides.json), but it does not *detect* one. Products like
Cursor→Grok Build, Windsurf→Devin, Codeium→Devin, Weights & Biases→CoreWeave
were all caught by a human, then hard-coded. This watcher does the detecting.

What it does (report-only — never edits content/):
  1. Collect every product name (+ vendor) from the watched content sections.
  2. For each, run one Tavily search scoped to recent rename/acquisition news.
  3. Ask Claude Haiku to classify: UNCHANGED / RENAMED / ACQUIRED / DISCONTINUED,
     with the new name, a source URL, and a confidence score.
  4. Write rename_watch.json (full result) and, if anything is flagged,
     rename_watch_issue.md (a GitHub-issue body). The workflow opens an issue
     assigned to the maintainer so it arrives by email for human confirmation.

Usage:
  python rename_watch.py            # scan watched sections, write report
  python rename_watch.py --quiet    # suppress per-item lines
  python rename_watch.py --section=code_tools   # scan one section only

Exit code is always 0 (advisory). Presence of rename_watch_issue.md signals findings.
"""

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import anthropic
from vault_client import load_secrets

load_secrets()

CONTENT_DIR = Path(__file__).parent / "content"
REPORT_PATH = Path(__file__).parent / "rename_watch.json"
ISSUE_PATH = Path(__file__).parent / "rename_watch_issue.md"
ACK_PATH = Path(__file__).parent / "rename_watch_ack.json"
MAX_WORKERS = 8
MIN_CONFIDENCE = 0.7  # findings below this are kept in the report but not escalated to an issue

# Narrative / guidance / fast-churning sections have no stable product name to
# track — skip them. Everything else (ranked product sections) is watched.
EXCLUDE_SECTIONS = {
    "ai_news", "emerging_trends", "coding_context",
    "llm_optimization", "model_use_cases",
}

# Statuses worth surfacing to a human (UNCHANGED is dropped from the report).
ACTIONABLE = {"RENAMED", "DISCONTINUED", "ACQUIRED"}

_ws_id = os.environ.get("ANTHROPIC_WORKSPACE_ID", "")
_anthropic = anthropic.Anthropic(
    api_key=os.environ.get("ANTHROPIC_API_KEY"),
    default_headers={"anthropic-workspace-id": _ws_id} if _ws_id else {},
)


def _collect_products(only_section: str | None = None) -> list[dict]:
    """Every dict with a 'name' field across watched sections (deduped by name)."""
    seen: dict[str, dict] = {}
    for path in sorted(CONTENT_DIR.glob("*.json")):
        section = path.stem
        if section in EXCLUDE_SECTIONS:
            continue
        if only_section and section != only_section:
            continue
        try:
            data = json.loads(path.read_text())
        except Exception:
            continue
        for value in data.values():
            if not isinstance(value, list):
                continue
            for item in value:
                if not isinstance(item, dict):
                    continue
                name = item.get("name")
                if not name:
                    continue
                key = name.strip().lower()
                if key in seen:
                    seen[key]["sections"].add(section)
                    continue
                seen[key] = {
                    "name": name.strip(),
                    "vendor": item.get("vendor", "").strip(),
                    "url": item.get("url", ""),
                    "sections": {section},
                }
    products = list(seen.values())
    for p in products:
        p["sections"] = sorted(p["sections"])
    return products


def _search(name: str, vendor: str) -> str:
    """Tavily search for recent coverage. Neutral query (NOT leading) — a leading
    'renamed OR acquired' query makes every product look changed. Returns context."""
    try:
        from tavily import TavilyClient
        tavily = TavilyClient(api_key=os.environ.get("TAVILY_API_KEY"))
    except Exception:
        return ""
    year = datetime.now().year
    vend = f" {vendor}" if vendor else ""
    query = f'{name}{vend} AI tool latest news {year}'
    try:
        resp = tavily.search(query=query, search_depth="basic", max_results=6)
        lines = []
        for r in resp.get("results", []):
            title = r.get("title", "")
            url = r.get("url", "")
            content = (r.get("content", "") or "")[:300]
            lines.append(f"- {title} ({url})\n  {content}")
        return "\n".join(lines)
    except Exception:
        return ""


def _normalize(s: str) -> str:
    """Lowercase, strip '(formerly ...)' and punctuation for same-name comparison."""
    import re
    s = re.sub(r"\(.*?\)", "", s or "").lower()
    return re.sub(r"[^a-z0-9]", "", s)


def _judge(name: str, vendor: str, context: str) -> dict:
    """Classify one product from its search context. Returns a result dict."""
    base = {
        "name": name, "vendor": vendor,
        "status": "UNCHANGED", "new_name": "", "source": "", "confidence": 0.0,
        "note": "",
    }
    if not context.strip():
        base["note"] = "no search results"
        return base

    prompt = f"""You are an extremely skeptical analyst tracking whether a specific AI
product has changed its identity. Your DEFAULT answer is UNCHANGED. Most products
have not changed — do not invent a change to seem useful.

Product: "{name}"
Current vendor on record: "{vendor or 'unknown'}"

Recent web search results:
{context}

Report a change ONLY if the results contain an explicit statement that THIS exact
product was renamed, acquired, or shut down. Treat as UNCHANGED if:
- the results are about a new model/version release (that is NOT a rename)
- the results are about a different company or a namesake with a similar name
- the acquirer/new name is not clearly stated in the text
- it is a rumor, opinion, or "could be acquired" speculation
- you are inferring rather than quoting

Reply with EXACTLY one line, pipe-delimited, no extra text:

STATUS|NEW_NAME|CONFIDENCE|SOURCE_URL|ONE_SENTENCE_REASON

- STATUS: UNCHANGED, RENAMED, ACQUIRED, or DISCONTINUED
- NEW_NAME: the product's new name if RENAMED; the acquirer if ACQUIRED; else empty
- CONFIDENCE: 0.0-1.0 — reserve >0.8 for an explicit, unambiguous statement about THIS product
- SOURCE_URL: the single URL whose text states the change (empty if none)
- Reason under 20 words, and quote the key phrase from the source."""

    try:
        msg = _anthropic.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=160,
            messages=[{"role": "user", "content": prompt}],
        )
        answer = msg.content[0].text.strip().splitlines()[0]
        parts = [p.strip() for p in answer.split("|")]
        status = parts[0].upper() if parts else "UNCHANGED"
        if status not in {"UNCHANGED", "RENAMED", "ACQUIRED", "DISCONTINUED"}:
            status = "UNCHANGED"
        base["status"] = status
        base["new_name"] = parts[1] if len(parts) > 1 else ""
        try:
            base["confidence"] = float(parts[2]) if len(parts) > 2 else 0.0
        except ValueError:
            base["confidence"] = 0.0
        base["source"] = parts[3] if len(parts) > 3 else ""
        base["note"] = parts[4] if len(parts) > 4 else ""
    except Exception as e:
        base["note"] = f"judge skipped: {e}"
        return base

    # ── sanity filters + verification (kills the bulk of false positives) ──
    if base["status"] == "UNCHANGED":
        return base
    # "renamed to itself" or renamed to a name we already carry → not a change
    if base["status"] == "RENAMED" and _normalize(base["new_name"]) == _normalize(name):
        base["status"] = "UNCHANGED"
        base["note"] = "new name == current name"
        return base
    # Second pass: make the judge prove the claim with an explicit quote.
    if not _verify(name, base, context):
        base["note"] = f"unverified ({base['status']}→UNCHANGED): {base['note']}"
        base["status"] = "UNCHANGED"
    return base


def _verify(name: str, result: dict, context: str) -> bool:
    """Skeptic second pass: the claim must be explicitly supported by the source text."""
    claim = result["status"]
    target = result["new_name"]
    verb = {"RENAMED": f"renamed to '{target}'",
            "ACQUIRED": f"acquired by '{target}'",
            "DISCONTINUED": "discontinued / shut down"}.get(claim, claim)
    prompt = f"""Below are web search results. Does the TEXT explicitly state that the
product "{name}" was {verb}? Do not infer. Answer YES only if a sentence in the
results directly says so about this exact product; otherwise NO.

{context}

Reply with exactly one word: YES or NO."""
    try:
        msg = _anthropic.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=5,
            messages=[{"role": "user", "content": prompt}],
        )
        return msg.content[0].text.strip().upper().startswith("YES")
    except Exception:
        return True  # don't drop on API error — let a human see it


def _check(product: dict) -> dict:
    context = _search(product["name"], product["vendor"])
    result = _judge(product["name"], product["vendor"], context)
    result["current_url"] = product["url"]
    result["sections"] = product["sections"]
    return result


def _write_issue_md(flagged: list[dict], scanned: int) -> None:
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    lines = [
        f"## 🔎 Rename / acquisition watch — {month}",
        "",
        f"Scanned **{scanned}** products across the ranked sections. "
        f"The items below may have been renamed, acquired, or discontinued. "
        f"**Nothing was changed automatically** — confirm each, then update "
        f"`generator.py` prompts + `url_overrides.json` (see the Cursor→Grok Build commit for the pattern).",
        "",
        "| Product | Status | New name / acquirer | Conf. | Section(s) | Source |",
        "|---|---|---|---|---|---|",
    ]
    for r in flagged:
        src = f"[link]({r['source']})" if r["source"] else "—"
        lines.append(
            f"| {r['name']} | {r['status']} | {r['new_name'] or '—'} | "
            f"{r['confidence']:.2f} | {', '.join(r['sections'])} | {src} |"
        )
    lines += ["", "<sub>Generated by `rename_watch.py`. Low-confidence rows may be false positives — verify before acting.</sub>"]
    ISSUE_PATH.write_text("\n".join(lines) + "\n")


def main() -> None:
    quiet = "--quiet" in sys.argv
    only = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--section=")), None)

    if not os.environ.get("ANTHROPIC_API_KEY") or not os.environ.get("TAVILY_API_KEY"):
        print("rename_watch: ANTHROPIC_API_KEY and TAVILY_API_KEY required — skipping.")
        return

    products = _collect_products(only)
    print(f"rename_watch: scanning {len(products)} products...")

    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(_check, p): p for p in products}
        for fut in as_completed(futures):
            r = fut.result()
            results.append(r)
            if not quiet and r["status"] in ACTIONABLE:
                print(f"  ⚑ {r['name']}: {r['status']} "
                      f"{('→ ' + r['new_name']) if r['new_name'] else ''} "
                      f"(conf {r['confidence']:.2f})")

    ack = {}
    if ACK_PATH.exists():
        try:
            ack = json.loads(ACK_PATH.read_text()).get("acknowledged", {})
        except Exception:
            ack = {}
    ack_norm = {_normalize(k) for k in ack}

    flagged = sorted(
        [r for r in results
         if r["status"] in ACTIONABLE
         and r["confidence"] >= MIN_CONFIDENCE
         and _normalize(r["name"]) not in ack_norm],
        key=lambda r: (-r["confidence"], r["name"].lower()),
    )

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scanned": len(products),
        "flagged_count": len(flagged),
        "flagged": flagged,
    }
    REPORT_PATH.write_text(json.dumps(report, indent=2) + "\n")

    if flagged:
        _write_issue_md(flagged, len(products))
        print(f"rename_watch: {len(flagged)} flagged → {REPORT_PATH.name}, {ISSUE_PATH.name}")
    else:
        if ISSUE_PATH.exists():
            ISSUE_PATH.unlink()
        print(f"rename_watch: nothing flagged ({len(products)} scanned) → {REPORT_PATH.name}")


if __name__ == "__main__":
    main()
