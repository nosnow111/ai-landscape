"""Confirmed product changes (product_changes.json), shared by the build scripts, generator and rename watch."""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

_PATH = Path(__file__).parent / "product_changes.json"
SHOWN_DAYS = 548  # the dashboard table covers about 18 months


def load_changes() -> list[dict]:
    return json.loads(_PATH.read_text())["changes"]


def dashboard_changes() -> list[dict]:
    """Table rows: pending deals first, then newest first, each with a readable date."""
    today = datetime.now(timezone.utc).date()
    rows = []
    for c in load_changes():
        day = date.fromisoformat(c["date"])
        if not c.get("pending") and day < today - timedelta(days=SHOWN_DAYS):
            continue
        shown = f"{day:%b} {day.day}, {day.year}"
        if c.get("pending"):
            shown = f"Pending (agreed {day:%b %Y})"
        elif day > today:
            shown += " (upcoming)"
        elif c.get("date_note"):
            shown += f" ({c['date_note']})"
        rows.append({**c, "shown_date": shown})
    return sorted(rows, key=lambda c: (bool(c.get("pending")), c["date"]), reverse=True)


def prompt_facts() -> str:
    """Facts for the generation prompts, one per line."""
    return "\n".join(f"- {c['prompt']}" for c in load_changes() if c.get("prompt"))


def settled_names() -> list[str]:
    """Names the rename watch should not report again. Pending deals stay on watch."""
    return [n for c in load_changes() if not c.get("pending") for n in c["names"]]
