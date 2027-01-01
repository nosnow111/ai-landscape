import os
import json
from jinja2 import Environment, FileSystemLoader

from news_utils import merge_vendor_cache
from product_changes import dashboard_changes

CONTENT_DIR = os.path.join(os.path.dirname(__file__), "content")
DOCS_DIR = os.path.join(os.path.dirname(__file__), "docs")
VENDOR_CACHE_PATH = os.path.join(CONTENT_DIR, "vendor_news_cache.json")
REFRESH_HOURS = int(os.environ.get("REFRESH_INTERVAL_HOURS", 24))

_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")
with open(_CONFIG_PATH) as _f:
    SITE_CONFIG = json.load(_f)
with open(os.path.join(os.path.dirname(__file__), "vendor_changelogs.json")) as _f:
    VENDOR_CHANGELOGS = json.load(_f)["vendors"]


def load_content(key):
    path = os.path.join(CONTENT_DIR, f"{key}.json")
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return json.load(f)


def build():
    os.makedirs(DOCS_DIR, exist_ok=True)
    env = Environment(loader=FileSystemLoader("templates"))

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
        "ai_news": load_content("ai_news"),
        "local_inference": load_content("local_inference"),
        "model_use_cases": load_content("model_use_cases"),
    }

    # Vendor news rolling cache — one entry per story (deduped by article URL),
    # stale items aged out, label = newest item's actual date. See news_utils.
    vendor_cache_date = None
    if sections["ai_news"]:
        sections["ai_news"]["items"], vendor_cache_date = merge_vendor_cache(
            sections["ai_news"].get("items", []), VENDOR_CACHE_PATH)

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
        vendor_cache_date=vendor_cache_date, section_refreshed=section_refreshed,
        product_changes=dashboard_changes()
    )
    out = os.path.join(DOCS_DIR, "index.html")
    with open(out, "w") as f:
        f.write(html)
    print(f"Built {out}")

    news_html = env.get_template("news.html").render(
        ai_news=sections["ai_news"], refresh_hours=REFRESH_HOURS, config=SITE_CONFIG,
        vendor_changelogs=VENDOR_CHANGELOGS
    )
    news_out = os.path.join(DOCS_DIR, "news.html")
    with open(news_out, "w") as f:
        f.write(news_html)
    print(f"Built {news_out}")


if __name__ == "__main__":
    build()
