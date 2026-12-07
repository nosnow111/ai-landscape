#!/usr/bin/env python3
"""
Validate all API keys used by the ai-landscape pipeline and optionally update them in .env.

Usage:
  python check_keys.py                        # validate all keys
  python check_keys.py --set TAVILY_API_KEY=xyz  # update a specific key
  python check_keys.py --interactive          # prompted update for any invalid keys
"""

import os
import sys
import argparse
import requests
from pathlib import Path
from dotenv import load_dotenv, set_key

ENV_FILE = Path(__file__).parent / ".env"

KEYS = [
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "FIRECRAWL_API_KEY",
    "TAVILY_API_KEY",
    "SERPER_API_KEY",
]


def _mask(val: str) -> str:
    if not val or len(val) < 12:
        return "***"
    return f"{val[:8]}...{val[-4:]}"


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
    "OPENAI_API_KEY": _check_openai,
    "FIRECRAWL_API_KEY": _check_firecrawl,
    "TAVILY_API_KEY": _check_tavily,
    "SERPER_API_KEY": _check_serper,
}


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
        status = "✅ VALID" if ok else "❌ INVALID"
        if not ok:
            all_ok = False
        print(f"  {status}  {key}")
        print(f"           value : {_mask(val)}")
        if not ok:
            print(f"           error : {msg}")
    print()
    if all_ok:
        print("All keys valid.")
    else:
        invalid = [k for k, (ok, _, __) in results.items() if not ok]
        print(f"Invalid keys: {', '.join(invalid)}")
        print(f"Update with:  python check_keys.py --set KEY=newvalue")
        print(f"              python check_keys.py --interactive")
    print()


def set_key_in_env(key: str, value: str):
    if not ENV_FILE.exists():
        ENV_FILE.write_text("")
    set_key(str(ENV_FILE), key, value)
    print(f"  Updated {key} in {ENV_FILE}")


def interactive_update(results: dict):
    invalid = [(k, v) for k, (ok, _, v) in results.items() if not ok]
    if not invalid:
        print("All keys valid — nothing to update.")
        return
    print("Enter new values for invalid keys (press Enter to skip):")
    for key, old_val in invalid:
        new_val = input(f"  {key} [{_mask(old_val)}]: ").strip()
        if new_val:
            set_key_in_env(key, new_val)


def main():
    parser = argparse.ArgumentParser(description="Validate and rotate API keys for ai-landscape pipeline")
    parser.add_argument("--set", metavar="KEY=VALUE", action="append", default=[],
                        help="Set a key in .env (can be repeated)")
    parser.add_argument("--interactive", action="store_true",
                        help="Prompt to replace any invalid keys")
    args = parser.parse_args()

    # Apply --set overrides before loading so validation uses the new value
    for assignment in args.set:
        if "=" not in assignment:
            print(f"Error: --set requires KEY=VALUE format, got: {assignment}")
            sys.exit(1)
        k, v = assignment.split("=", 1)
        k = k.strip()
        if k not in KEYS:
            print(f"Warning: {k} is not a recognized pipeline key")
        set_key_in_env(k, v)

    load_dotenv(ENV_FILE, override=True)
    env = {k: os.environ.get(k, "") for k in KEYS}

    print("Validating API keys…")
    results = validate_all(env)
    print_results(results)

    if args.interactive:
        interactive_update(results)
        # Re-validate after updates
        load_dotenv(ENV_FILE, override=True)
        env = {k: os.environ.get(k, "") for k in KEYS}
        print("Re-validating after updates…")
        results = validate_all(env)
        print_results(results)


if __name__ == "__main__":
    main()
