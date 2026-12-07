#!/usr/bin/env python3
"""
Validate, rotate, and sync API keys for the ai-landscape pipeline.

Workflow for rotating a key:
  1. Log into the provider dashboard and generate a new key.
  2. Run:  python check_keys.py --rotate TAVILY_API_KEY=newvalue
     This validates the new key, writes it to .env, and pushes it to GitHub Secrets.

Usage:
  python check_keys.py                              # validate all keys
  python check_keys.py --rotate KEY=value           # update .env + GitHub Secret (repeatable)
  python check_keys.py --sync-github                # push all current .env values → GitHub Secrets
  python check_keys.py --interactive                # prompted update for any invalid keys
  python check_keys.py --set KEY=value              # update .env only (no GitHub push)

Provider dashboards (key rotation must be done manually there):
  Anthropic  → https://console.anthropic.com/settings/keys
  OpenAI     → https://platform.openai.com/api-keys
  Firecrawl  → https://www.firecrawl.dev/app/api-keys
  Tavily     → https://app.tavily.com/home
  Serper     → https://serper.dev/api-key
"""

import os
import sys
import argparse
import subprocess
import requests
from pathlib import Path
from dotenv import load_dotenv, set_key

ENV_FILE = Path(__file__).parent / ".env"
GITHUB_REPO = "nosnow111/ai-landscape"

KEYS = [
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "FIRECRAWL_API_KEY",
    "TAVILY_API_KEY",
    "SERPER_API_KEY",
]

DASHBOARDS = {
    "ANTHROPIC_API_KEY": "https://console.anthropic.com/settings/keys",
    "OPENAI_API_KEY":    "https://platform.openai.com/api-keys",
    "FIRECRAWL_API_KEY": "https://www.firecrawl.dev/app/api-keys",
    "TAVILY_API_KEY":    "https://app.tavily.com/home",
    "SERPER_API_KEY":    "https://serper.dev/api-key",
}


# ── masking ───────────────────────────────────────────────────────────────────

def _mask(val: str) -> str:
    if not val or len(val) < 12:
        return "***"
    return f"{val[:8]}...{val[-4:]}"


# ── live validators ───────────────────────────────────────────────────────────

def _check_anthropic(key: str) -> tuple[bool, str]:
    try:
        import anthropic
        c = anthropic.Anthropic(api_key=key)
        c.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=5,
            messages=[{"role": "user", "content": "Hi"}],
        )
        return True, "OK"
    except Exception as e:
        return False, str(e)[:120]


def _check_openai(key: str) -> tuple[bool, str]:
    try:
        import openai
        c = openai.OpenAI(api_key=key)
        c.models.list()
        return True, "OK"
    except Exception as e:
        return False, str(e)[:120]


def _check_firecrawl(key: str) -> tuple[bool, str]:
    try:
        r = requests.post(
            "https://api.firecrawl.dev/v1/scrape",
            headers={"Authorization": f"Bearer {key}"},
            json={"url": "https://example.com"},
            timeout=15,
        )
        # 400/402/429 all mean the key was accepted; 401 = bad key
        if r.status_code in (200, 400, 402, 429):
            return True, f"HTTP {r.status_code}"
        if r.status_code == 401:
            return False, "401 Unauthorized"
        return False, f"HTTP {r.status_code}"
    except Exception as e:
        return False, str(e)[:120]


def _check_tavily(key: str) -> tuple[bool, str]:
    try:
        r = requests.post(
            "https://api.tavily.com/search",
            json={"api_key": key, "query": "test", "max_results": 1},
            timeout=15,
        )
        if r.status_code == 200:
            return True, "OK"
        return False, f"HTTP {r.status_code}: {r.text[:80]}"
    except Exception as e:
        return False, str(e)[:120]


def _check_serper(key: str) -> tuple[bool, str]:
    try:
        r = requests.post(
            "https://google.serper.dev/search",
            headers={"X-API-KEY": key, "Content-Type": "application/json"},
            json={"q": "test"},
            timeout=15,
        )
        if r.status_code == 200:
            return True, "OK"
        return False, f"HTTP {r.status_code}: {r.text[:80]}"
    except Exception as e:
        return False, str(e)[:120]


CHECKERS = {
    "ANTHROPIC_API_KEY": _check_anthropic,
    "OPENAI_API_KEY":    _check_openai,
    "FIRECRAWL_API_KEY": _check_firecrawl,
    "TAVILY_API_KEY":    _check_tavily,
    "SERPER_API_KEY":    _check_serper,
}


# ── validation ────────────────────────────────────────────────────────────────

def validate_all(env: dict) -> dict:
    results = {}
    for key in KEYS:
        val = env.get(key, "")
        if not val or val.startswith("your_"):
            results[key] = (False, "NOT SET / placeholder", val)
            continue
        ok, msg = CHECKERS[key](val)
        results[key] = (ok, msg, val)
    return results


def print_results(results: dict):
    print()
    print("API Key Status")
    print("=" * 60)
    all_ok = True
    for key, (ok, msg, val) in results.items():
        status = "✅ VALID  " if ok else "❌ INVALID"
        if not ok:
            all_ok = False
        print(f"  {status}  {key}")
        print(f"             value : {_mask(val)}")
        if not ok:
            print(f"             error : {msg}")
            print(f"           rotate  → {DASHBOARDS.get(key, '')}")
    print()
    if all_ok:
        print("All keys valid.")
    else:
        invalid = [k for k, (ok, *_) in results.items() if not ok]
        print(f"Invalid: {', '.join(invalid)}")
        print("To rotate: get a new key from the dashboard above, then run:")
        print("  python check_keys.py --rotate KEY=newvalue")
    print()


# ── .env helpers ──────────────────────────────────────────────────────────────

def write_env(key: str, value: str):
    if not ENV_FILE.exists():
        ENV_FILE.write_text("")
    set_key(str(ENV_FILE), key, value)
    print(f"  .env         → {key} updated")


# ── GitHub Secrets via gh CLI ─────────────────────────────────────────────────

def _gh_available() -> bool:
    try:
        r = subprocess.run(["gh", "auth", "status"], capture_output=True)
        return r.returncode == 0
    except FileNotFoundError:
        return False


def push_github_secret(key: str, value: str) -> bool:
    """Push a single key to GitHub Actions secrets via gh CLI."""
    r = subprocess.run(
        ["gh", "secret", "set", key, "--repo", GITHUB_REPO, "--body", value],
        capture_output=True, text=True,
    )
    if r.returncode == 0:
        print(f"  GitHub Secret → {key} updated")
        return True
    else:
        print(f"  GitHub Secret → {key} FAILED: {r.stderr.strip()[:120]}")
        return False


def sync_all_to_github(env: dict):
    """Push all keys currently in env to GitHub Secrets."""
    if not _gh_available():
        print("gh CLI not available or not authenticated. Run: gh auth login")
        return
    print("Syncing all keys to GitHub Secrets…")
    for key in KEYS:
        val = env.get(key, "")
        if val and not val.startswith("your_"):
            push_github_secret(key, val)
        else:
            print(f"  GitHub Secret → {key} skipped (not set locally)")
    print()


# ── rotation (validate + write .env + push GitHub) ───────────────────────────

def rotate(key: str, value: str):
    """Validate a new key value, then write to .env and GitHub Secrets."""
    print(f"\nRotating {key}…")
    print(f"  Validating new value {_mask(value)}…")
    ok, msg = CHECKERS[key](value)
    if not ok:
        print(f"  ❌ New key is INVALID: {msg}")
        print("  Aborting — .env and GitHub Secret NOT updated.")
        return False
    print(f"  ✅ Valid")
    write_env(key, value)
    if _gh_available():
        push_github_secret(key, value)
    else:
        print("  GitHub Secret → skipped (gh CLI not authenticated)")
    return True


# ── interactive update ────────────────────────────────────────────────────────

def interactive_update(results: dict, push_github: bool):
    invalid = [(k, v) for k, (ok, _, v) in results.items() if not ok]
    if not invalid:
        print("All keys valid — nothing to update.")
        return
    print("Enter new values for invalid keys (press Enter to skip):")
    for key, old_val in invalid:
        print(f"  Dashboard: {DASHBOARDS.get(key, '')}")
        new_val = input(f"  {key} [{_mask(old_val)}]: ").strip()
        if new_val:
            if push_github:
                rotate(key, new_val)
            else:
                write_env(key, new_val)


# ── main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Validate, rotate, and sync API keys for ai-landscape pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--rotate", metavar="KEY=VALUE", action="append", default=[],
                        help="Validate new key, write to .env, and push to GitHub Secret")
    parser.add_argument("--set", metavar="KEY=VALUE", action="append", default=[],
                        help="Write to .env only (no GitHub push, no validation)")
    parser.add_argument("--sync-github", action="store_true",
                        help="Push all current .env values to GitHub Secrets")
    parser.add_argument("--interactive", action="store_true",
                        help="Prompt to replace any invalid keys (also pushes to GitHub)")
    args = parser.parse_args()

    # --set: write to .env only, no validation
    for assignment in args.set:
        if "=" not in assignment:
            print(f"Error: --set requires KEY=VALUE format, got: {assignment}")
            sys.exit(1)
        k, v = assignment.split("=", 1)
        k = k.strip()
        if k not in KEYS:
            print(f"Warning: {k} is not a recognized pipeline key")
        write_env(k, v)

    # --rotate: validate + .env + GitHub
    for assignment in args.rotate:
        if "=" not in assignment:
            print(f"Error: --rotate requires KEY=VALUE format, got: {assignment}")
            sys.exit(1)
        k, v = assignment.split("=", 1)
        k = k.strip()
        if k not in KEYS:
            print(f"Warning: {k} is not a recognized pipeline key")
        rotate(k, v)

    # Always load .env fresh after any writes
    load_dotenv(ENV_FILE, override=True)
    env = {k: os.environ.get(k, "") for k in KEYS}

    # --sync-github: push everything to GitHub
    if args.sync_github:
        sync_all_to_github(env)

    # Validate and print status
    print("Validating API keys…")
    results = validate_all(env)
    print_results(results)

    # --interactive: prompt for invalid keys
    if args.interactive:
        interactive_update(results, push_github=_gh_available())
        load_dotenv(ENV_FILE, override=True)
        env = {k: os.environ.get(k, "") for k in KEYS}
        print("Re-validating after updates…")
        results = validate_all(env)
        print_results(results)


if __name__ == "__main__":
    main()
