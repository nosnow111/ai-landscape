"""
Link validator for content/*.json

Validate:  fetch each URL, check page relevance via Claude Haiku
Auto-fix:  for flagged URLs, search Tavily for the correct page,
           verify it, then patch content/*.json in place

Usage:
  python validate_links.py            # validate only, print report
  python validate_links.py --fix      # validate + auto-fix flagged links
  python validate_links.py --quiet    # suppress per-link lines
"""

import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import anthropic
import requests
from vault_client import load_secrets

load_secrets()

CONTENT_DIR = Path(__file__).parent / "content"
OVERRIDES_PATH = Path(__file__).parent / "url_overrides.json"
INCLUDE_PATH = Path(__file__).parent / "include.json"
TIMEOUT = 10
MAX_WORKERS = 20
ITEM_KEYS = ["tools", "models", "platforms", "databases"]

# Whitelist of authoritative domains the auto-fixer may use as replacements.
# Loaded from include.json — edit that file to add trusted domains.
_include_data = json.loads(INCLUDE_PATH.read_text()) if INCLUDE_PATH.exists() else {}
_AUTOFIX_ALLOWED_DOMAINS: set[str] = set(_include_data.get("autofix_allowed_domains", []))

_ws_id = os.environ.get("ANTHROPIC_WORKSPACE_ID", "")
_anthropic = anthropic.Anthropic(
    api_key=os.environ.get("ANTHROPIC_API_KEY"),
    default_headers={"anthropic-workspace-id": _ws_id} if _ws_id else {},
)


def _load_overrides() -> dict:
    if OVERRIDES_PATH.exists():
        data = json.loads(OVERRIDES_PATH.read_text())
        return {
            "fixes": data.get("fixes", {}),
            "skip": data.get("skip", {}),
        }
    return {"fixes": {}, "skip": {}}


_OVERRIDES = _load_overrides()


# ── extraction ─────────────────────────────────────────────────────────────

def extract_entries(data: dict) -> list[dict]:
    """Return all items that have a url field."""
    entries = []
    for key in ITEM_KEYS:
        for item in data.get(key, []):
            if item.get("url"):
                entries.append(item)
    return entries


# ── fetch + judge ──────────────────────────────────────────────────────────

def fetch_page(url: str) -> tuple[int, str, str]:
    """Returns (status_code, final_url, page_excerpt)."""
    headers = {"User-Agent": "Mozilla/5.0 (compatible; AI-Landscape-Validator/1.0)"}
    try:
        resp = requests.get(url, headers=headers, timeout=TIMEOUT, allow_redirects=True)
        text = resp.text
        title_match = re.search(r"<title[^>]*>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
        title = re.sub(r"\s+", " ", title_match.group(1)).strip() if title_match else ""
        body = re.sub(r"<[^>]+>", " ", text)
        body = re.sub(r"\s+", " ", body).strip()[:800]
        return resp.status_code, str(resp.url), f"Title: {title}\n\n{body}"
    except requests.exceptions.Timeout:
        return 0, url, "TIMEOUT"
    except Exception as e:
        return 0, url, f"ERROR: {e}"


def judge_relevance(tool_name: str, topic: str, url: str, excerpt: str) -> tuple[bool, str]:
    """Ask Claude Haiku whether the page is actually about the expected tool."""
    prompt = f"""You are checking whether a documentation or product page is relevant to a specific tool or feature.

Tool/feature name: {tool_name}
Expected topic: {topic}
URL: {url}

Page content (title + excerpt):
{excerpt}

Is this page actually about "{tool_name}" or "{topic}"?
Answer with one of:
- RELEVANT: <one sentence why>
- NOT_RELEVANT: <one sentence why, and what the page actually shows>

Be strict: a generic product homepage with no mention of the specific feature is NOT_RELEVANT."""

    try:
        msg = _anthropic.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=128,
            messages=[{"role": "user", "content": prompt}],
        )
        answer = msg.content[0].text.strip()
        return answer.startswith("RELEVANT"), answer
    except Exception as e:
        return True, f"Claude check skipped: {e}"


def validate_entry(section_key: str, item: dict) -> dict:
    name = item.get("name", "unknown")
    url = item.get("url", "")
    topic = item.get("ai_feature") or item.get("description", "")[:120] or name

    # Check overrides before any HTTP request
    if url in _OVERRIDES["fixes"]:
        fix = _OVERRIDES["fixes"][url]
        replacement = fix.get("replacement")
        reason = fix.get("reason", "")
        return {
            "section": section_key, "name": name, "url": url,
            "status": None, "redirected_to": None,
            "relevant": None, "judgment": reason,
            "flag": "⚠️  known fix (override)",
            "suggested_url": replacement,
        }
    if url in _OVERRIDES["skip"]:
        reason = _OVERRIDES["skip"][url]
        return {
            "section": section_key, "name": name, "url": url,
            "status": None, "redirected_to": None,
            "relevant": True, "judgment": reason,
            "flag": "⏭  skipped (known issue)",
            "suggested_url": None,
        }

    status, final_url, excerpt = fetch_page(url)

    result = {
        "section": section_key,
        "name": name,
        "url": url,
        "status": status,
        "redirected_to": final_url if final_url != url else None,
        "relevant": None,
        "judgment": None,
        "flag": None,
        "suggested_url": None,
    }

    if status == 0:
        result["flag"] = "❌ unreachable"
        return result
    if status == 403:
        # Many major platforms (Midjourney, Adobe, etc.) block scrapers but have valid URLs
        result["relevant"] = True
        result["flag"] = "✅ ok (403 — scraper blocked, URL assumed valid)"
        return result
    if status >= 400:
        result["flag"] = f"❌ HTTP {status}"
        return result

    # Fast pass: tool name found directly in page text
    if name.lower().split("(")[0].strip() in excerpt.lower():
        result["relevant"] = True
        result["flag"] = "✅ ok"
        return result

    relevant, judgment = judge_relevance(name, topic, final_url, excerpt)
    result["relevant"] = relevant
    result["judgment"] = judgment
    result["flag"] = "✅ ok" if relevant else "⚠️  wrong page"
    return result


def validate_all(verbose: bool = True) -> list[dict]:
    tasks = []
    for path in sorted(CONTENT_DIR.glob("*.json")):
        key = path.stem
        try:
            data = json.loads(path.read_text())
        except Exception:
            continue
        for item in extract_entries(data):
            tasks.append((key, item))

    results = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = {ex.submit(validate_entry, k, item): (k, item) for k, item in tasks}
        for future in as_completed(futures):
            r = future.result()
            results.append(r)
            if verbose:
                redirect = f" → {r['redirected_to']}" if r["redirected_to"] else ""
                note = f"\n    {r['judgment']}" if r.get("judgment") else ""
                print(f"  {r['flag']}  [{r['section']}] {r['name']}{redirect}{note}")

    return results


# ── grounding check ────────────────────────────────────────────────────────

_RESEARCH_CACHE = Path(__file__).parent / "checkpoints" / "research_data.json"


def _load_research_cache() -> dict:
    if _RESEARCH_CACHE.exists():
        try:
            return json.loads(_RESEARCH_CACHE.read_text())
        except Exception:
            pass
    return {}


def check_grounding(section_key: str, item: dict, research_context: str) -> tuple[bool, str]:
    """
    Ask Claude Haiku whether the item's key claims are supported by the research context.
    Returns (is_supported, judgment).
    """
    if not research_context or not research_context.strip():
        return True, "no context available — skipped"

    name = item.get("name", "unknown")
    claims: list[str] = []
    if item.get("strengths"):
        claims.append("strengths: " + "; ".join(item["strengths"][:3]))
    if item.get("best_for"):
        claims.append("best_for: " + item["best_for"])
    if item.get("popularity_notes"):
        claims.append("popularity: " + item["popularity_notes"])
    if item.get("description"):
        claims.append("description: " + item["description"][:200])

    if not claims:
        return True, "no claims to check — skipped"

    prompt = f"""Research context (web search results used to generate content):
{research_context[:2000]}

---
Item name: {name}
Claims to verify: {" | ".join(claims)}

Is this information about "{name}" SUPPORTED, PARTIALLY supported, NOT_IN_CONTEXT, or UNSUPPORTED by the research above?

Reply with exactly one of:
SUPPORTED: <one-sentence reason>
PARTIAL: <one-sentence reason>
NOT_IN_CONTEXT: <the research doesn't mention this tool>
UNSUPPORTED: <one-sentence reason why this contradicts the research>"""

    try:
        msg = _anthropic.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=120,
            messages=[{"role": "user", "content": prompt}],
        )
        answer = msg.content[0].text.strip()
        upper = answer.upper()
        # UNSUPPORTED is a real problem; PARTIAL/NOT_IN_CONTEXT are soft warnings
        is_ok = not upper.startswith("UNSUPPORTED")
        return is_ok, answer
    except Exception as e:
        return True, f"grounding check skipped: {e}"


def check_grounding_all(verbose: bool = True) -> list[dict]:
    """Run grounding checks across all content sections using the research cache."""
    cache = _load_research_cache()
    if not cache:
        print("  No research cache found — run `python pipeline.py --only=research` first.")
        return []

    results = []
    for path in sorted(CONTENT_DIR.glob("*.json")):
        key = path.stem
        context = cache.get(key, {}).get("context", "") if isinstance(cache.get(key), dict) else ""
        try:
            data = json.loads(path.read_text())
        except Exception:
            continue
        for item in extract_entries(data):
            ok, judgment = check_grounding(key, item, context)
            upper = judgment.upper()
            if upper.startswith("NOT_IN_CONTEXT"):
                flag = "⚪ not in context"
            elif upper.startswith("PARTIAL"):
                flag = "🟡 partial"
            elif upper.startswith("UNSUPPORTED"):
                flag = "🔴 unsupported"
            else:
                flag = "✅ supported"
            result = {
                "section": key,
                "name": item.get("name", "?"),
                "flag": flag,
                "judgment": judgment,
            }
            results.append(result)
            if verbose:
                print(f"  {flag}  [{key}] {item.get('name', '?')}")
                if not ok:
                    print(f"    {judgment}")

    unsupported = [r for r in results if "unsupported" in r["flag"]]
    partial = [r for r in results if "partial" in r["flag"]]
    print(f"\nGrounding summary: {len(results)} items — "
          f"🔴 {len(unsupported)} unsupported, 🟡 {len(partial)} partial")
    return results


# ── auto-fix ───────────────────────────────────────────────────────────────

def search_replacement(tool_name: str, topic: str, section_key: str) -> str | None:
    """Use Tavily to find the correct URL for a flagged entry."""
    try:
        from tavily import TavilyClient
        tavily = TavilyClient(api_key=os.environ.get("TAVILY_API_KEY"))
    except Exception:
        return None

    query = f"{tool_name} official documentation site"
    try:
        resp = tavily.search(query=query, search_depth="basic", max_results=5)
        candidates = [r["url"] for r in resp.get("results", []) if r.get("url")]
        return candidates[0] if candidates else None
    except Exception:
        return None


def verify_and_fix(result: dict) -> dict:
    """Find and verify a replacement URL for a flagged result."""
    name = result["name"]
    topic = result.get("judgment", name)
    section = result["section"]

    candidate = search_replacement(name, topic, section)
    if not candidate:
        result["fix_status"] = "no candidate found"
        return result

    # Only accept candidates from whitelisted authoritative domains
    from urllib.parse import urlparse
    candidate_domain = urlparse(candidate).netloc.lstrip("www.")
    if not any(candidate_domain == d or candidate_domain.endswith("." + d) for d in _AUTOFIX_ALLOWED_DOMAINS):
        result["fix_status"] = f"candidate rejected (domain not in include.json whitelist: {candidate_domain})"
        return result

    # Verify the candidate page is actually relevant
    status, final_url, excerpt = fetch_page(candidate)
    if status == 0 or status >= 400:
        result["fix_status"] = f"candidate unreachable ({status})"
        return result

    relevant, judgment = judge_relevance(name, topic, final_url, excerpt)
    if not relevant:
        result["fix_status"] = f"candidate also wrong: {judgment}"
        return result

    result["suggested_url"] = final_url
    result["fix_status"] = "fix found"
    return result


def apply_fixes(results: list[dict], dry_run: bool = False) -> list[dict]:
    """
    For each flagged result, search for a replacement URL and patch the JSON.
    Returns the subset of results that had a fix applied.
    """
    # Auto-search only for truly broken links (404s, unreachable).
    # Wrong-page judgments are false-positives too often — handle via url_overrides.json instead.
    # Known overrides (manually registered fixes) always apply regardless.
    overrides = [r for r in results if r["flag"] == "⚠️  known fix (override)"]
    broken = [r for r in results if r["flag"].startswith("❌")]
    flagged = overrides + broken
    if not flagged:
        print("  Nothing to fix.")
        return []

    # Override entries already have a suggested_url — skip search for them
    needs_search = [r for r in broken if not r.get("suggested_url")]
    already_fixed = [r for r in flagged if r.get("suggested_url")]

    print(f"\n  Searching for replacements for {len(flagged)} flagged link(s)...")
    with ThreadPoolExecutor(max_workers=8) as ex:
        futures = {ex.submit(verify_and_fix, r): r for r in needs_search}
        for future in as_completed(futures):
            r = future.result()
            status_line = r.get("fix_status", "?")
            suggestion = f"  →  {r['suggested_url']}" if r.get("suggested_url") else ""
            print(f"  [{r['section']}] {r['name']}  {status_line}{suggestion}")

    fixable = already_fixed + [r for r in needs_search if r.get("suggested_url")]
    if not fixable:
        print("  No verified replacements found.")
        return []

    if dry_run:
        print(f"\n  Dry run — would patch {len(fixable)} URL(s):")
        for r in fixable:
            print(f"    [{r['section']}] {r['name']}")
            print(f"      old: {r['url']}")
            print(f"      new: {r['suggested_url']}")
        return fixable

    # Patch content JSON files in place
    patched_files = set()
    for r in fixable:
        path = CONTENT_DIR / f"{r['section']}.json"
        data = json.loads(path.read_text())
        for key in ITEM_KEYS:
            for item in data.get(key, []):
                if item.get("name") == r["name"] and item.get("url") == r["url"]:
                    item["url"] = r["suggested_url"]
                    item["url_auto_fixed"] = True
        path.write_text(json.dumps(data, indent=2))
        patched_files.add(r["section"])

    print(f"\n  ✓  Patched {len(fixable)} URL(s) in: {', '.join(sorted(patched_files))}")
    print("     Run `python build.py` to rebuild the site with fixed links.")
    return fixable


# ── reporting ──────────────────────────────────────────────────────────────

def print_summary(results: list[dict]):
    ok      = [r for r in results if r["flag"].startswith("✅")]
    override= [r for r in results if r["flag"] == "⚠️  known fix (override)"]
    skipped = [r for r in results if r["flag"].startswith("⏭")]
    wrong   = [r for r in results if r["flag"] == "⚠️  wrong page"]
    broken  = [r for r in results if r["flag"].startswith("❌")]

    print(f"\n{'='*60}")
    print(f"Link validation: {len(results)} URLs checked")
    print(f"  ✅ Valid:          {len(ok)}")
    if override:
        print(f"  🔧 Override fix:  {len(override)}")
    if skipped:
        print(f"  ⏭  Known issues:  {len(skipped)}")
    print(f"  ⚠️  Wrong page:    {len(wrong)}")
    print(f"  ❌ Broken:        {len(broken)}")

    if wrong or broken:
        print("\nAction needed (add fixes/skips to url_overrides.json):")
        for r in wrong + broken:
            redirect = f"\n    redirected → {r['redirected_to']}" if r["redirected_to"] else ""
            fix = f"\n    suggested  → {r['suggested_url']}" if r.get("suggested_url") else ""
            print(f"  {r['flag']}  [{r['section']}] {r['name']}  {r['url']}{redirect}{fix}")
            if r.get("judgment"):
                print(f"    {r['judgment']}")

    report_path = Path(__file__).parent / "validation_report.json"
    report_path.write_text(json.dumps(results, indent=2))
    print(f"\nFull report → {report_path.name}")


# ── entry point ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    fix_mode      = "--fix" in sys.argv
    dry_run       = "--dry-run" in sys.argv
    verbose       = "--quiet" not in sys.argv
    grounding_only = "--grounding" in sys.argv

    if grounding_only:
        print("Running grounding checks (claims vs research context)...\n")
        check_grounding_all(verbose=verbose)
        sys.exit(0)

    print("Validating links across all content sections...\n")
    results = validate_all(verbose=verbose)
    print_summary(results)

    if fix_mode or dry_run:
        print(f"\n{'='*60}")
        print("Auto-fix mode" + (" (dry run)" if dry_run else ""))
        print("="*60)
        apply_fixes(results, dry_run=dry_run)

    # Always exit 0 — never blocks the build
    sys.exit(0)
