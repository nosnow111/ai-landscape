"""
Pipeline observability — structured per-run metrics.

Usage (automatic when pipeline.py runs):
    from run_log import log, finish_run

    log.init(mode="force", sections=["ai_news"])

    # inside generator.py, per LLM call:
    log.llm_call(section="code_tools", model="claude-opus-5-6", role="primary",
                 input_tokens=2500, output_tokens=1800, latency_ms=3400,
                 fallback_used=False, parse_ok=True, schema_valid=True)

    # inside pipeline.py, per stage:
    log.stage("research", elapsed_s=14.2, sections=18)

    # at pipeline end:
    finish_run()   # prints summary + writes runs/{datetime}.json

Standalone reporting:
    python run_log.py              # print last run summary
    python run_log.py --all        # print all runs
    python run_log.py --compare    # compare last two runs
"""

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

RUNS_DIR = Path(__file__).parent / "runs"

# ── pricing table (USD per 1M tokens) ─────────────────────────────────────
# Update when provider pricing changes.
_PRICING: dict[str, dict[str, float]] = {
    "claude-opus-5-6":        {"input":  4.00, "output": 20.00},
    "claude-sonnet-5-6":      {"input":  2.00, "output": 10.00},
    "claude-opus-4-8":        {"input":  5.00, "output": 25.00},
    "claude-opus-4-7":        {"input":  5.00, "output": 25.00},
    "claude-sonnet-4-6":      {"input":  3.00, "output": 15.00},
    "claude-haiku-4-5":       {"input":  1.00, "output":  5.00},
    "claude-haiku-4-5-20251001": {"input": 1.00, "output": 5.00},
    "gpt-6-luna":             {"input":  0.10, "output":  0.50},
    "gpt-4o":                 {"input":  2.50, "output": 10.00},
    "gpt-4o-mini":            {"input":  0.15, "output":  0.60},
}
_DEFAULT_PRICING = {"input": 10.00, "output": 30.00}


def _cost(model: str, input_tokens: int, output_tokens: int) -> float:
    p = _PRICING.get(model, _DEFAULT_PRICING)
    return round((input_tokens * p["input"] + output_tokens * p["output"]) / 1_000_000, 6)


# ── run state ──────────────────────────────────────────────────────────────

class RunLog:
    def __init__(self):
        self._lock = threading.Lock()
        self._data: dict = {}

    def init(self, mode: str = "resume", sections: list | None = None):
        with self._lock:
            self._data = {
                "run_id": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ"),
                "started_at": datetime.now(timezone.utc).isoformat(),
                "finished_at": None,
                "mode": mode,
                "sections_requested": sections or "all",
                "stages": {},
                "llm_calls": [],
            }

    def stage(self, name: str, elapsed_s: float, **kwargs):
        with self._lock:
            if not self._data:
                return
            self._data["stages"][name] = {"elapsed_s": round(elapsed_s, 1), **kwargs}

    def llm_call(
        self,
        section: str,
        model: str,
        role: str,                  # "primary" | "critic" | "validator" | "fallback"
        input_tokens: int,
        output_tokens: int,
        latency_ms: int,
        fallback_used: bool = False,
        parse_ok: bool = True,
        schema_valid: bool = True,
    ):
        entry = {
            "section": section,
            "model": model,
            "role": role,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "latency_ms": latency_ms,
            "cost_usd": _cost(model, input_tokens, output_tokens),
            "fallback_used": fallback_used,
            "parse_ok": parse_ok,
            "schema_valid": schema_valid,
            "ts": datetime.now(timezone.utc).strftime("%H:%M:%S"),
        }
        with self._lock:
            if self._data:
                self._data["llm_calls"].append(entry)

    def _summarise(self) -> dict:
        calls = self._data.get("llm_calls", [])
        total_cost = round(sum(c["cost_usd"] for c in calls), 4)
        total_in   = sum(c["input_tokens"] for c in calls)
        total_out  = sum(c["output_tokens"] for c in calls)

        by_model: dict[str, dict] = {}
        for c in calls:
            m = c["model"]
            if m not in by_model:
                by_model[m] = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
            by_model[m]["calls"]         += 1
            by_model[m]["input_tokens"]  += c["input_tokens"]
            by_model[m]["output_tokens"] += c["output_tokens"]
            by_model[m]["cost_usd"]      = round(by_model[m]["cost_usd"] + c["cost_usd"], 4)

        stages = self._data.get("stages", {})
        total_elapsed = round(sum(s.get("elapsed_s", 0) for s in stages.values()), 1)

        started  = self._data.get("started_at", "")
        finished = self._data.get("finished_at", "")
        wall_s = None
        if started and finished:
            from datetime import datetime as _dt
            try:
                wall_s = round(
                    (_dt.fromisoformat(finished) - _dt.fromisoformat(started)).total_seconds(), 1
                )
            except Exception:
                pass

        return {
            "total_llm_calls":     len(calls),
            "total_input_tokens":  total_in,
            "total_output_tokens": total_out,
            "estimated_cost_usd":  total_cost,
            "fallback_count":      sum(1 for c in calls if c["fallback_used"]),
            "parse_failure_count": sum(1 for c in calls if not c["parse_ok"]),
            "schema_error_count":  sum(1 for c in calls if not c["schema_valid"]),
            "total_stage_elapsed_s": total_elapsed,
            "wall_clock_s":        wall_s,
            "by_model":            by_model,
        }

    def finish(self) -> dict:
        with self._lock:
            if not self._data:
                return {}
            self._data["finished_at"] = datetime.now(timezone.utc).isoformat()
            self._data["summary"] = self._summarise()
            snapshot = dict(self._data)

        RUNS_DIR.mkdir(exist_ok=True)
        path = RUNS_DIR / f"{snapshot['run_id']}.json"
        path.write_text(json.dumps(snapshot, indent=2))

        _print_summary(snapshot["summary"], snapshot.get("stages", {}), path)
        return snapshot


# ── module-level singleton ─────────────────────────────────────────────────
log = RunLog()


def finish_run() -> dict:
    return log.finish()


# ── pretty printer ─────────────────────────────────────────────────────────

def _print_summary(summary: dict, stages: dict, saved_path: Path | None = None):
    w = 62
    print(f"\n{'═' * w}")
    print(f"  Run summary")
    print(f"{'─' * w}")

    # Stage timings
    if stages:
        print("  Stage timings:")
        for name, s in stages.items():
            elapsed = s.get("elapsed_s", "?")
            extras = {k: v for k, v in s.items() if k != "elapsed_s"}
            extras_str = "  " + "  ".join(f"{k}={v}" for k, v in extras.items()) if extras else ""
            print(f"    {name:<12} {elapsed:>6}s{extras_str}")

    wall = summary.get("wall_clock_s")
    if wall:
        print(f"  Wall clock:  {wall}s")

    print(f"{'─' * w}")

    # LLM call breakdown by model
    print("  LLM calls by model:")
    for model, m in summary.get("by_model", {}).items():
        short = model.replace("claude-", "").replace("-20251001", "")
        print(f"    {short:<24}  {m['calls']:>3} calls  "
              f"{m['input_tokens']:>7} in  {m['output_tokens']:>7} out  "
              f"${m['cost_usd']:.4f}")

    print(f"{'─' * w}")
    print(f"  Total calls:   {summary['total_llm_calls']}")
    print(f"  Total tokens:  {summary['total_input_tokens']:,} in  "
          f"{summary['total_output_tokens']:,} out")
    print(f"  Estimated cost: ${summary['estimated_cost_usd']:.4f}")

    flags = []
    if summary["fallback_count"]:
        flags.append(f"⚠️  {summary['fallback_count']} fallback(s)")
    if summary["parse_failure_count"]:
        flags.append(f"❌ {summary['parse_failure_count']} parse failure(s)")
    if summary["schema_error_count"]:
        flags.append(f"🟡 {summary['schema_error_count']} schema error(s) (used as-is)")
    if flags:
        print("  Flags:  " + "  ".join(flags))

    if saved_path:
        print(f"\n  Saved → {saved_path.relative_to(Path(__file__).parent)}")
    print(f"{'═' * w}\n")


# ── standalone reporting ───────────────────────────────────────────────────

def _load_runs() -> list[dict]:
    if not RUNS_DIR.exists():
        return []
    runs = []
    for p in sorted(RUNS_DIR.glob("*.json")):
        try:
            runs.append(json.loads(p.read_text()))
        except Exception:
            pass
    return runs


def _report_run(run: dict):
    s = run.get("summary", {})
    stages = run.get("stages", {})
    print(f"\n  Run: {run['run_id']}  mode={run.get('mode','?')}  "
          f"sections={run.get('sections_requested','all')}")
    _print_summary(s, stages)


def _compare_runs(a: dict, b: dict):
    sa, sb = a.get("summary", {}), b.get("summary", {})
    print(f"\n  Compare: {a['run_id']}  vs  {b['run_id']}")
    print(f"  {'Metric':<28} {'older':>10} {'newer':>10}  {'delta':>10}")
    print(f"  {'─'*60}")
    metrics = [
        ("total_llm_calls",      "LLM calls"),
        ("total_input_tokens",   "input tokens"),
        ("total_output_tokens",  "output tokens"),
        ("estimated_cost_usd",   "cost USD"),
        ("fallback_count",       "fallbacks"),
        ("parse_failure_count",  "parse failures"),
        ("schema_error_count",   "schema errors"),
        ("wall_clock_s",         "wall clock (s)"),
    ]
    for key, label in metrics:
        va, vb = sa.get(key), sb.get(key)
        if va is None and vb is None:
            continue
        va = va or 0
        vb = vb or 0
        delta = vb - va
        sign = "+" if delta > 0 else ""
        print(f"  {label:<28} {va:>10}  {vb:>10}  {sign}{delta:>9}")


if __name__ == "__main__":
    import sys
    runs = _load_runs()
    if not runs:
        print("No runs found in runs/ directory.")
        sys.exit(0)

    if "--compare" in sys.argv and len(runs) >= 2:
        _compare_runs(runs[-2], runs[-1])
    elif "--all" in sys.argv:
        for r in runs:
            _report_run(r)
    else:
        _report_run(runs[-1])
