"""Shared news helpers: merge today's stories with the vendor cache, without duplicates."""

import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

VENDOR_CACHE_SIZE = 10

# Rolling pages that carry many different stories under one URL, so the URL alone
# does not identify a story. For these, the headline must match too.
_SHARED_PAGE = re.compile(r"/(release-notes|changelog|news|blog|ai|whats-new[^/]*)?$")
_URL_DATE = re.compile(r"/(20\d{2})[/-](\d{2})[/-](\d{2})(?=/|$)")


def story_key(item: dict) -> str:
    """Identity of a story: its article URL, or URL + headline on shared pages."""
    headline = " ".join(item.get("headline", "").lower().split())
    parts = urlsplit(item.get("url", ""))
    if not parts.netloc:
        return headline
    path = parts.path.rstrip("/")
    url = parts.netloc.lower().removeprefix("www.") + path
    return f"{url}#{headline}" if _SHARED_PAGE.search(path or "/") else url


def _true_date(copies: list) -> str:
    """Date in the article URL if there is one, else the earliest date any copy was given.

    The model sometimes re-dates an old article to the day it was found, so the
    earliest date is the safer one.
    """
    match = _URL_DATE.search(urlsplit(copies[0].get("url", "")).path)
    if match:
        return "-".join(match.groups())
    return min((c["date"] for c in copies if c.get("date")), default="")


def dedupe_news(items: list) -> list:
    """One entry per story (the first copy's wording wins), newest first."""
    groups = {}
    for item in items:
        key = story_key(item)
        if key:
            groups.setdefault(key, []).append(item)
    merged = [{**copies[0], "date": _true_date(copies)} for copies in groups.values()]
    return sorted(merged, key=lambda x: x["date"], reverse=True)


def merge_vendor_cache(items: list, cache_path: str) -> tuple:
    """Merge today's items with the rolling vendor cache and update the cache.

    Returns (all items to show, date of the cache as it was before this run).
    The cache is only rewritten when today's items include vendor news.
    """
    cached, cache_date = [], None
    if os.path.exists(cache_path):
        try:
            with open(cache_path) as f:
                cache = json.load(f)
            cached, cache_date = cache.get("items", []), cache.get("date")
        except (OSError, ValueError):
            pass

    merged = dedupe_news(items + cached)
    vendor = [i for i in merged if i.get("category") == "vendor"][:VENDOR_CACHE_SIZE]
    other = [i for i in merged if i.get("category") != "vendor"]

    if any(i.get("category") == "vendor" for i in items):
        with open(cache_path, "w") as f:
            json.dump({"items": vendor, "date": datetime.now(timezone.utc).strftime("%Y-%m-%d")}, f, indent=2)
    return other + vendor, cache_date
