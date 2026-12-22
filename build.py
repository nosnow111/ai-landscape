import os
import re
import json
from jinja2 import Environment, FileSystemLoader
from datetime import datetime, timezone, timedelta

CONTENT_DIR = os.path.join(os.path.dirname(__file__), "content")
DOCS_DIR = os.path.join(os.path.dirname(__file__), "docs")
VENDOR_CACHE_PATH = os.path.join(CONTENT_DIR, "vendor_news_cache.json")
REFRESH_HOURS = int(os.environ.get("REFRESH_INTERVAL_HOURS", 24))
# Vendor cache: drop items older than this so stale announcements age out
VENDOR_CACHE_MAX_AGE_DAYS = 30

# Common filler words ignored when comparing headlines for near-duplicates
_STOPWORDS = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for",
              "with", "amid", "its", "as", "at", "by", "new"}


def _dedup_key(headline):
    """Normalize a headline so reordered/near-identical variants collapse to one key.
    e.g. 'GPT-6.3 Astra with motion and sound' == '... with sound and motion'."""
    words = re.findall(r"[a-z0-9]+", (headline or "").lower())
    words = [w for w in words if w not in _STOPWORDS]
    return " ".join(sorted(words))

_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")
with open(_CONFIG_PATH) as _f:
    SITE_CONFIG = json.load(_f)


def load_content(key):
    path = os.path.join(CONTENT_DIR, f"{key}.json")
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return json.load(f)


def build():
    os.makedirs(DOCS_DIR, exist_ok=True)
    env = Environment(loader=FileSystemLoader("templates"))

    def load_news_sorted(key):
        data = load_content(key)
        if "items" in data:
            data["items"] = sorted(data["items"], key=lambda x: x.get("date", ""), reverse=True)
        return data

    sections = {
        "code_tools": load_content("code_tools"),
        "models": load_content("models"),
        "repositories": load_content("repositories"),
        "enterprise_apis": load_content("enterprise_apis"),
        "ml_platforms": load_content("ml_platforms"),
        "databases": load_content("databases"),
        "observability": load_content("observability"),
        "voice_gen": load_content("voice_gen"),
        "image_gen": load_content("image_gen"),
        "video_gen": load_content("video_gen"),
        "mcp_tools": load_content("mcp_tools"),
        "web_scrapers": load_content("web_scrapers"),
        "ai_assistants": load_content("ai_assistants"),
        "workspace": load_content("workspace"),
        "fine_tuning": load_content("fine_tuning"),
        "llm_optimization": load_content("llm_optimization"),
        "coding_context": load_content("coding_context"),
        "emerging_trends": load_content("emerging_trends"),
        "model_pricing": load_content("model_pricing"),
        "ai_news": load_news_sorted("ai_news"),
        "local_inference": load_content("local_inference"),
        "model_use_cases": load_content("model_use_cases"),
    }

    # Vendor news rolling cache — merge today's vendor items with previous cache,
    # keep newest 10 unique items so the strip always has at least 5 to show
    ai_news_items = sections.get("ai_news", {}).get("items", [])
    vendor_items = [i for i in ai_news_items if i.get("category") == "vendor"]
    vendor_cache_date = None

    # Load existing cache
    _existing_cache = []
    if os.path.exists(VENDOR_CACHE_PATH):
        try:
            _cache = json.load(open(VENDOR_CACHE_PATH))
            _existing_cache = _cache.get("items", [])
            vendor_cache_date = _cache.get("date")
        except Exception:
            _existing_cache = []

    if vendor_items:
        # Merge: new items first, then cached, deduplicate by normalized headline
        # (catches reordered near-duplicates, not just exact matches)
        _age_cutoff = (datetime.now(timezone.utc) - timedelta(days=VENDOR_CACHE_MAX_AGE_DAYS)).strftime("%Y-%m-%d")
        _seen = set()
        _merged = []
        for item in vendor_items + _existing_cache:
            # Drop items older than the max-age window so the cache stays fresh
            if item.get("date", "") < _age_cutoff:
                continue
            key = _dedup_key(item.get("headline")) or item.get("url", "")
            if key and key not in _seen:
                _seen.add(key)
                _merged.append(item)
        # Keep newest 10, sorted by date desc
        _merged.sort(key=lambda x: x.get("date", ""), reverse=True)
        _merged = _merged[:10]
        # Label the strip with the newest item's actual date (honest freshness),
        # not the rebuild date
        vendor_cache_date = _merged[0].get("date") if _merged else None
        with open(VENDOR_CACHE_PATH, "w") as _vf:
            json.dump({"items": _merged, "date": vendor_cache_date}, _vf, indent=2)
        # Inject full merged vendor list back so strip has up to 5 to show
        non_vendor = [i for i in ai_news_items if i.get("category") != "vendor"]
        sections["ai_news"]["items"] = non_vendor + _merged
    elif _existing_cache:
        vendor_cache_date = vendor_cache_date  # already set above
        sections["ai_news"]["items"] = ai_news_items + _existing_cache

    # Final safety pass: drop any near-duplicate headlines across the whole
    # combined list (vendor + industry) before rendering index + news pages
    if sections.get("ai_news", {}).get("items"):
        _seen_all = set()
        _unique = []
        for item in sections["ai_news"]["items"]:
            key = _dedup_key(item.get("headline")) or item.get("url", "")
            if key and key in _seen_all:
                continue
            _seen_all.add(key)
            _unique.append(item)
        sections["ai_news"]["items"] = _unique

    # Build per-section last-refreshed map (UTC date string from _meta.generated_at)
    section_refreshed = {}
    for sk, sd in sections.items():
        raw = sd.get("_meta", {}).get("generated_at", "")
        if raw:
            try:
                section_refreshed[sk] = raw[:10]  # "YYYY-MM-DD"
            except Exception:
                pass

    html = env.get_template("index.html").render(
        sections=sections, refresh_hours=REFRESH_HOURS, config=SITE_CONFIG,
        vendor_cache_date=vendor_cache_date, section_refreshed=section_refreshed
    )
    out = os.path.join(DOCS_DIR, "index.html")
    with open(out, "w") as f:
        f.write(html)
    print(f"Built {out}")

    news_html = env.get_template("news.html").render(
        ai_news=sections["ai_news"], refresh_hours=REFRESH_HOURS, config=SITE_CONFIG
    )
    news_out = os.path.join(DOCS_DIR, "news.html")
    with open(news_out, "w") as f:
        f.write(news_html)
    print(f"Built {news_out}")



if __name__ == "__main__":
    build()
