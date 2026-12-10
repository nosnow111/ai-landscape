"""
Pydantic schemas for all content/*.json section outputs.

Usage:
    from schemas import validate_section
    valid, errors = validate_section("code_tools", data)
    if not valid:
        raise ValueError("Schema errors:\n" + "\n".join(errors))
"""

from pydantic import BaseModel, field_validator, model_validator
from typing import Any, Optional
import re


class _Base(BaseModel):
    model_config = {"extra": "allow"}  # tolerate extra fields (rank_agreement, sonnet_rank, etc.)


# ── item models ────────────────────────────────────────────────────────────

class RankedToolItem(_Base):
    name: str
    rank: int
    url: str

    @field_validator("name")
    @classmethod
    def name_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("name must not be empty")
        return v

    @field_validator("rank")
    @classmethod
    def rank_in_range(cls, v: int) -> int:
        if v < 1 or v > 20:
            raise ValueError(f"rank {v} out of expected range 1–20")
        return v

    @field_validator("url")
    @classmethod
    def url_starts_with_http(cls, v: str) -> str:
        if not v.startswith("http"):
            raise ValueError(f"url must start with http, got: {v!r}")
        return v


class ModelItem(RankedToolItem):
    vendor: str
    context_window: str
    open_source: bool
    cost_input: str
    cost_output: str


class PlatformItem(_Base):
    name: str
    url: str

    @field_validator("name")
    @classmethod
    def name_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("name must not be empty")
        return v

    @field_validator("url")
    @classmethod
    def url_starts_with_http(cls, v: str) -> str:
        if not v.startswith("http"):
            raise ValueError(f"url must start with http, got: {v!r}")
        return v


class NewsItem(_Base):
    headline: str
    summary: str
    source: str
    date: str
    url: str
    category: str

    @field_validator("date")
    @classmethod
    def date_format(cls, v: str) -> str:
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", v):
            raise ValueError(f"date must be YYYY-MM-DD, got: {v!r}")
        return v

    @field_validator("category")
    @classmethod
    def category_valid(cls, v: str) -> str:
        if v not in ("industry", "vendor"):
            raise ValueError(f"category must be 'industry' or 'vendor', got: {v!r}")
        return v

    @field_validator("url")
    @classmethod
    def url_starts_with_http(cls, v: str) -> str:
        if not v.startswith("http"):
            raise ValueError(f"url must start with http, got: {v!r}")
        return v


class TrendItem(RankedToolItem):
    description: str
    maturity: str


class UseCaseItem(_Base):
    task: str
    category: str
    top_model: str
    top_model_url: str

    @field_validator("top_model_url")
    @classmethod
    def url_starts_with_http(cls, v: str) -> str:
        if not v.startswith("http"):
            raise ValueError(f"top_model_url must start with http, got: {v!r}")
        return v


class VoiceToolItem(RankedToolItem):
    vendor: str


class PricingModelItem(_Base):
    name: str
    vendor: str
    url: str
    # pricing field names vary between generations; accept either form
    input_per_1m: Optional[str] = None
    output_per_1m: Optional[str] = None
    cost_input: Optional[str] = None
    cost_output: Optional[str] = None

    @field_validator("url")
    @classmethod
    def url_starts_with_http(cls, v: str) -> str:
        if not v.startswith("http"):
            raise ValueError(f"url must start with http, got: {v!r}")
        return v

    @model_validator(mode="after")
    def has_some_pricing(self) -> "PricingModelItem":
        has = (self.input_per_1m or self.cost_input or
               self.output_per_1m or self.cost_output)
        if not has:
            raise ValueError("must have at least one pricing field (input_per_1m or cost_input)")
        return self


class UnrankedToolItem(_Base):
    """For sections where tools are not ranked by adoption (observability, coding_context)."""
    name: str
    url: str

    @field_validator("name")
    @classmethod
    def name_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("name must not be empty")
        return v

    @field_validator("url")
    @classmethod
    def url_starts_with_http(cls, v: str) -> str:
        if not v.startswith("http"):
            raise ValueError(f"url must start with http, got: {v!r}")
        return v


# ── section registry ───────────────────────────────────────────────────────
# Maps section key -> (items_array_key, item_model_class)

_SECTION_SCHEMA: dict[str, tuple[str, type[_Base]]] = {
    "code_tools":       ("tools",     RankedToolItem),
    "models":           ("models",    ModelItem),
    "ai_assistants":    ("tools",     RankedToolItem),
    "fine_tuning":      ("tools",     RankedToolItem),
    "image_gen":        ("tools",     RankedToolItem),
    "local_inference":  ("tools",     RankedToolItem),
    "mcp_tools":        ("tools",     RankedToolItem),
    "observability":    ("tools",     UnrankedToolItem),
    "video_gen":        ("tools",     RankedToolItem),
    "web_scrapers":     ("tools",     RankedToolItem),
    "workspace":        ("tools",     RankedToolItem),
    "coding_context":   ("tools",     UnrankedToolItem),
    "repositories":     ("platforms", PlatformItem),
    "enterprise_apis":  ("platforms", PlatformItem),
    "ml_platforms":     ("platforms", PlatformItem),
    "databases":        ("databases", PlatformItem),
    "emerging_trends":  ("trends",    TrendItem),
    "ai_news":          ("items",     NewsItem),
    "model_use_cases":  ("use_cases", UseCaseItem),
    "model_pricing":    ("models",    PricingModelItem),
    "voice_gen_tts":    ("tts_tools", VoiceToolItem),
    "voice_gen_stt":    ("stt_tools", VoiceToolItem),
}


# ── public API ─────────────────────────────────────────────────────────────

def validate_section(key: str, data: dict) -> tuple[bool, list[str]]:
    """
    Validate a generated section dict against its schema.

    Returns (is_valid, error_messages).
    Unknown section keys pass through without error (future-proof).
    """
    errors: list[str] = []

    if not isinstance(data, dict):
        return False, ["top-level value must be a JSON object"]

    # ai_news uses as_of instead of summary
    summary_field = "as_of" if key == "ai_news" else "summary"
    if summary_field not in data:
        errors.append(f"missing required field: {summary_field!r}")

    # voice_gen has two sub-arrays; validate each separately
    if key == "voice_gen":
        for sub_key in ("tts_tools", "stt_tools"):
            schema_key = f"voice_gen_{sub_key.split('_')[0]}"
            items_key, model_cls = _SECTION_SCHEMA.get(f"voice_gen_{sub_key.split('_')[0]}",
                                                        (sub_key, VoiceToolItem))
            errs = _validate_items(data.get(sub_key, []), sub_key, model_cls)
            errors.extend(errs)
        return len(errors) == 0, errors

    cfg = _SECTION_SCHEMA.get(key)
    if cfg is None:
        return True, []  # unknown section — no schema yet

    items_key, model_cls = cfg
    items = data.get(items_key)

    if items is None:
        errors.append(f"missing required array: {items_key!r}")
        return False, errors

    if not isinstance(items, list):
        errors.append(f"{items_key!r} must be an array, got {type(items).__name__}")
        return False, errors

    if len(items) == 0:
        errors.append(f"{items_key!r} array is empty")
        return False, errors

    errors.extend(_validate_items(items, items_key, model_cls))
    return len(errors) == 0, errors


def _validate_items(items: list, array_name: str, model_cls: type[_Base]) -> list[str]:
    errors: list[str] = []
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"{array_name}[{i}]: expected object, got {type(item).__name__}")
            continue
        try:
            model_cls.model_validate(item)
        except Exception as exc:
            # Pydantic v2 ValidationError — extract field-level messages
            for err in getattr(exc, "errors", lambda: [{"msg": str(exc)}])():
                field = ".".join(str(x) for x in err.get("loc", ["?"]))
                msg = err.get("msg", str(err))
                name = item.get("name", f"item[{i}]")
                errors.append(f"{array_name}[{i}] ({name!r}) {field}: {msg}")
    return errors


def format_errors_for_prompt(errors: list[str]) -> str:
    """Format validation errors into a string suitable for injecting into a re-prompt."""
    return (
        "Your previous response failed schema validation. Fix these issues:\n"
        + "\n".join(f"  - {e}" for e in errors[:10])
        + ("\n  (and more...)" if len(errors) > 10 else "")
    )
