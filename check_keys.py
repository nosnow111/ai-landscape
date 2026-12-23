#!/usr/bin/env python3
"""
Validate, rotate, and sync API keys for the ai-landscape pipeline.

Workflow for rotating a key manually:
  1. Log into the provider dashboard and generate a new key.
  2. Run:  python check_keys.py --rotate TAVILY_API_KEY=newvalue
     This validates the new key, writes it to .env, Vault, and GitHub Secrets.

Workflow for rotating OpenAI key programmatically (no dashboard needed):
  Prerequisites: set OPENAI_ADMIN_KEY and OPENAI_PROJECT_ID in .env once.
  Then run:  python check_keys.py --generate-openai
  This creates a new service account key via the OpenAI Admin API, validates it,
  updates .env + Vault + GitHub Secret, and revokes the old service account if OPENAI_SA_ID is set.

Workflow for rotating Anthropic key (semi-automated — creation is still manual):
  Prerequisites: set ANTHROPIC_ADMIN_KEY (sk-ant-admin...) in .env for auto-archive of old key.
  Step 1: create a new key at console.anthropic.com/settings/keys
  Step 2: python check_keys.py --generate-anthropic=sk-ant-...
  This validates the new key, updates .env + Vault + GitHub Secret, and archives the old key
  via the Anthropic Admin API if ANTHROPIC_ADMIN_KEY + ANTHROPIC_KEY_ID are set.

Usage:
  python check_keys.py                                     # validate all keys
  python check_keys.py --rotate KEY=value                  # update .env + Vault + GitHub Secret (repeatable)
  python check_keys.py --generate-openai                   # programmatic OpenAI key rotation (Admin API)
  python check_keys.py --generate-anthropic=sk-ant-...     # semi-automated Anthropic rotation
  python check_keys.py --generate-anthropic                # same, but prompts for the new key
  python check_keys.py --sync-github                       # push all current .env values → GitHub Secrets
  python check_keys.py --vault-push                        # push all current .env values → Vault
  python check_keys.py --vault-pull                        # pull all keys from Vault → .env
  python check_keys.py --interactive                       # prompted update for any invalid keys
  python check_keys.py --set KEY=value                     # update .env only (no GitHub/Vault push)

Vault setup (local Docker):
  Vault runs at http://127.0.0.1:8200 (started via vault-start.sh).
  Set VAULT_TOKEN in your environment or rely on the .vault-credentials file written by vault-start.sh.
  Keys are stored at secret/data/ai-landscape (KV v2).
  Other projects can read keys from Vault using vault_client.py (in sf_vault_terraforms/).

Provider dashboards (key rotation must be done manually there):
  Anthropic  → https://console.anthropic.com/settings/keys
  OpenAI     → https://platform.openai.com/api-keys  (or use --generate-openai)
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

# Local-only keys — go to Vault but never to GitHub Secrets
LOCAL_KEYS = [
    "OPENAI_ADMIN_KEY",
    "OPENAI_PROJECT_ID",
    "OPENAI_SA_ID",
    "ANTHROPIC_WORKSPACE_ID",
]

ALL_VAULT_KEYS = KEYS + LOCAL_KEYS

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
        # Org-scoped keys require anthropic-workspace-id for non-Admin API calls
        workspace_id = os.environ.get("ANTHROPIC_WORKSPACE_ID", "")
        extra_headers = {"anthropic-workspace-id": workspace_id} if workspace_id else {}
        c = anthropic.Anthropic(api_key=key, default_headers=extra_headers)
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
            "https://api.firecrawl.dev/v2/search",  # same endpoint research.py uses
            headers={"Authorization": f"Bearer {key}"},
            json={"query": "test", "limit": 1},
            timeout=15,
        )
        # 400/402/429 all mean the key was accepted; 401 = bad key
        if r.status_code in (200, 400, 402, 429):
            return True, f"HTTP {r.status_code}"
        if r.status_code == 401:
            return False, "401 Unauthorized"
        if r.status_code == 410:
            return False, "HTTP 410: endpoint removed, update the URL here and in research.py"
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


# ── Vault integration ────────────────────────────────────────────────────────

_VAULT_CREDS_FILE = Path("/Users/nosnow111/GITHUB/vxm/sf_vault_terraforms/.vault-credentials")
_VAULT_PATH       = "secret/data/ai-landscape"   # KV v2


def _vault_addr() -> str:
    return os.environ.get("VAULT_ADDR", "http://127.0.0.1:8200")


def _vault_token() -> str:
    token = os.environ.get("VAULT_TOKEN", "")
    if token:
        return token
    if _VAULT_CREDS_FILE.exists():
        for line in _VAULT_CREDS_FILE.read_text().splitlines():
            if line.startswith("ROOT_TOKEN="):
                return line.split("=", 1)[1].strip()
    return ""


def _vault_headers() -> dict | None:
    token = _vault_token()
    if not token:
        return None
    return {"X-Vault-Token": token, "Content-Type": "application/json"}


def _vault_available() -> bool:
    try:
        r = requests.get(f"{_vault_addr()}/v1/sys/health", timeout=3)
        return r.status_code in (200, 429, 472, 473)
    except Exception:
        return False


def _read_vault() -> dict:
    headers = _vault_headers()
    if not headers:
        return {}
    try:
        r = requests.get(f"{_vault_addr()}/v1/{_VAULT_PATH}", headers=headers, timeout=5)
        if r.status_code == 200:
            return r.json().get("data", {}).get("data", {})
        if r.status_code == 404:
            return {}
    except Exception:
        pass
    return {}


def write_vault(key: str, value: str) -> bool:
    """Update a single key in Vault, preserving all other keys at the same path."""
    headers = _vault_headers()
    if not headers or not _vault_available():
        return False
    current = _read_vault()
    current[key] = value
    try:
        r = requests.post(
            f"{_vault_addr()}/v1/{_VAULT_PATH}",
            headers=headers,
            json={"data": current},
            timeout=5,
        )
        if r.status_code in (200, 204):
            print(f"  Vault           → {key} updated  ({_vault_addr()}/{_VAULT_PATH})")
            return True
        print(f"  Vault           → {key} FAILED: HTTP {r.status_code}")
    except Exception as e:
        print(f"  Vault           → {key} FAILED: {e}")
    return False


def push_all_to_vault(env: dict):
    """Write all pipeline keys from env to Vault in a single request."""
    headers = _vault_headers()
    if not headers:
        print("  Vault           → skipped (VAULT_TOKEN not set)")
        return
    if not _vault_available():
        print(f"  Vault           → skipped (not reachable at {_vault_addr()})")
        return
    data = {k: v for k, v in env.items() if k in ALL_VAULT_KEYS and v and not v.startswith("your_")}
    try:
        r = requests.post(
            f"{_vault_addr()}/v1/{_VAULT_PATH}",
            headers=headers,
            json={"data": data},
            timeout=5,
        )
        if r.status_code in (200, 204):
            print(f"  Vault           → {len(data)} keys written to {_VAULT_PATH}")
        else:
            print(f"  Vault           → FAILED: HTTP {r.status_code}: {r.text[:120]}")
    except Exception as e:
        print(f"  Vault           → FAILED: {e}")


def pull_from_vault():
    """Pull all pipeline keys from Vault and write them to .env."""
    headers = _vault_headers()
    if not headers:
        print("  Vault           → cannot pull: VAULT_TOKEN not set")
        return {}
    if not _vault_available():
        print(f"  Vault           → cannot pull: not reachable at {_vault_addr()}")
        return {}
    data = _read_vault()
    if not data:
        print("  Vault           → no keys found (run --vault-push first)")
        return {}
    written = 0
    for k, v in data.items():
        if k in ALL_VAULT_KEYS and v:
            write_env(k, v)
            written += 1
    print(f"  Vault → .env    → {written} keys written")
    return data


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
    # ANTHROPIC_WORKSPACE_ID is required by the pipeline when using org-scoped keys
    ws_id = env.get("ANTHROPIC_WORKSPACE_ID", "")
    if ws_id:
        push_github_secret("ANTHROPIC_WORKSPACE_ID", ws_id)
    print()


# ── OpenAI Admin API key rotation ────────────────────────────────────────────

_OPENAI_ADMIN_API = "https://api.openai.com/v1/organization/projects/{project_id}/service_accounts"
_OPENAI_SA_DELETE = "https://api.openai.com/v1/organization/projects/{project_id}/service_accounts/{sa_id}"

_ANTHROPIC_ADMIN_KEYS = "https://api.anthropic.com/v1/organizations/api_keys"
_ANTHROPIC_KEY_UPDATE = "https://api.anthropic.com/v1/organizations/api_keys/{key_id}"
_ANTHROPIC_VERSION    = "2026-10-21"


_OPENAI_DEFAULT_TTL_DAYS = 90


def generate_openai(ttl_days: int = _OPENAI_DEFAULT_TTL_DAYS) -> bool:
    """
    Programmatic OpenAI key rotation via the Admin API — 3-step cycle:
      1. Create a new service account (returns a fresh API key)
      2. Validate the new key + update .env / GitHub Secret
      3. Revoke the old service account (if OPENAI_SA_ID is in .env)

    Requires in .env:
      OPENAI_ADMIN_KEY   — an org-level admin API key (create once at platform.openai.com)
      OPENAI_PROJECT_ID  — your OpenAI project ID (Settings → General in the platform)
    Optional:
      OPENAI_SA_ID       — service account ID of the current key (auto-set after first run)
    """
    load_dotenv(ENV_FILE, override=True)
    admin_key = os.environ.get("OPENAI_ADMIN_KEY", "")
    project_id = os.environ.get("OPENAI_PROJECT_ID", "")

    if not admin_key or admin_key.startswith("your_"):
        print("  ❌ OPENAI_ADMIN_KEY not set in .env")
        print("     Create an admin key at platform.openai.com → Organization → API keys")
        print("     Then add to .env:  OPENAI_ADMIN_KEY=sk-admin-...")
        return False
    if not project_id:
        print("  ❌ OPENAI_PROJECT_ID not set in .env")
        print("     Find it at platform.openai.com → Settings → General")
        print("     Then add to .env:  OPENAI_PROJECT_ID=proj_...")
        return False

    headers = {
        "Authorization": f"Bearer {admin_key}",
        "Content-Type": "application/json",
    }

    # Step 1 — create service account
    expires_in_seconds = ttl_days * 24 * 60 * 60
    print(f"\nGenerating new OpenAI service account key via Admin API (TTL: {ttl_days} days)…")
    url = _OPENAI_ADMIN_API.format(project_id=project_id)
    try:
        r = requests.post(url, headers=headers, json={
            "name": "ai-landscape-pipeline",
            "expires_in_seconds": expires_in_seconds,
        }, timeout=20)
    except Exception as e:
        print(f"  ❌ Request failed: {e}")
        return False

    if r.status_code != 200:
        print(f"  ❌ Admin API returned HTTP {r.status_code}: {r.text[:200]}")
        return False

    data = r.json()
    new_key = data.get("api_key", {}).get("value", "")
    new_sa_id = data.get("id", "")
    if not new_key:
        print(f"  ❌ Unexpected response — no api_key.value in: {data}")
        return False
    print(f"  Service account created: {new_sa_id}")
    print(f"  New key: {_mask(new_key)}")

    # Step 2 — validate + update .env + GitHub
    print("  Validating new key…")
    ok, msg = _check_openai(new_key)
    if not ok:
        print(f"  ❌ New key is INVALID: {msg}")
        print("  Aborting — revoking the new service account to avoid a dangling key.")
        _revoke_openai_sa(headers, project_id, new_sa_id)
        return False
    print("  ✅ Valid")
    write_env("OPENAI_API_KEY", new_key)
    write_env("OPENAI_SA_ID", new_sa_id)
    write_vault("OPENAI_API_KEY", new_key)
    if _gh_available():
        push_github_secret("OPENAI_API_KEY", new_key)

    # Step 3 — revoke old service account
    old_sa_id = os.environ.get("OPENAI_SA_ID", "")
    if old_sa_id and old_sa_id != new_sa_id:
        print(f"  Revoking old service account {old_sa_id}…")
        _revoke_openai_sa(headers, project_id, old_sa_id)
    elif not old_sa_id:
        print("  No OPENAI_SA_ID on record — skipping revocation of old key.")
        print("  Tip: manually revoke any stale keys at platform.openai.com")

    print("  OpenAI key rotation complete.")
    return True


def generate_anthropic(new_key: str = "") -> bool:
    """
    Semi-automated Anthropic key rotation — 3-step cycle:
      1. (Manual) Create a new key at console.anthropic.com/settings/keys
      2. Pass the new key value here → validate + update .env / GitHub Secret
      3. Archive the old key via the Admin API if ANTHROPIC_ADMIN_KEY + ANTHROPIC_KEY_ID are set

    Requires in .env:
      ANTHROPIC_ADMIN_KEY  — an org admin key (sk-ant-admin...) from the Claude Console
                             Only available to Claude Console organizations, not individual accounts
    Optional:
      ANTHROPIC_KEY_ID     — the API key ID of the current key (auto-set after first run)
                             Used to archive the old key programmatically
    """
    load_dotenv(ENV_FILE, override=True)
    admin_key = os.environ.get("ANTHROPIC_ADMIN_KEY", "")

    if not new_key:
        print("\nAnthropic does not support programmatic key creation.")
        print("Step 1 — Create a new key manually:")
        print("  → https://console.anthropic.com/settings/keys")
        print("  (Requires a Claude Console organization account)")
        new_key = input("\nPaste the new key value (sk-ant-...): ").strip()
    if not new_key:
        print("  No key provided — aborting.")
        return False

    # Step 2 — validate + update .env + GitHub
    print(f"\nValidating new key {_mask(new_key)}…")
    ok, msg = _check_anthropic(new_key)
    if not ok:
        print(f"  ❌ New key is INVALID: {msg}")
        print("  Aborting — .env and GitHub Secret NOT updated.")
        return False
    print("  ✅ Valid")
    write_env("ANTHROPIC_API_KEY", new_key)
    write_vault("ANTHROPIC_API_KEY", new_key)
    if _gh_available():
        push_github_secret("ANTHROPIC_API_KEY", new_key)

    # Discover + store the new key's ID via the Admin API
    new_key_id = ""
    if admin_key and not admin_key.startswith("your_"):
        new_key_id = _find_anthropic_key_id(admin_key, new_key)
        if new_key_id:
            write_env("ANTHROPIC_KEY_ID", new_key_id)
            print(f"  New key ID stored: {new_key_id}")

    # Step 3 — archive old key
    old_key_id = os.environ.get("ANTHROPIC_KEY_ID", "")
    if old_key_id and old_key_id != new_key_id:
        if not admin_key or admin_key.startswith("your_"):
            print(f"\n  Tip: set ANTHROPIC_ADMIN_KEY in .env to auto-archive old key {old_key_id}")
        else:
            print(f"  Archiving old key {old_key_id}…")
            _archive_anthropic_key(admin_key, old_key_id)
    elif not old_key_id:
        print("  No ANTHROPIC_KEY_ID on record — skipping archive of old key.")
        if not admin_key or admin_key.startswith("your_"):
            print("  Tip: set ANTHROPIC_ADMIN_KEY in .env on future runs to enable auto-archive.")
        print("  Manually retire any stale keys at console.anthropic.com/settings/keys")

    print("  Anthropic key rotation complete.")
    return True


def _find_anthropic_key_id(admin_key: str, key_value: str) -> str:
    """List all active keys and match by partial_key_hint against the new key's suffix."""
    headers = {
        "x-api-key": admin_key,
        "anthropic-version": _ANTHROPIC_VERSION,
    }
    suffix = key_value[-4:] if len(key_value) >= 4 else ""
    try:
        r = requests.get(
            _ANTHROPIC_ADMIN_KEYS,
            headers=headers,
            params={"status": "active", "limit": 100},
            timeout=20,
        )
        if r.status_code != 200:
            print(f"  ⚠️  Could not list keys (HTTP {r.status_code}) — key ID not stored")
            return ""
        for entry in r.json().get("data", []):
            hint = entry.get("partial_key_hint", "")
            if hint.endswith(suffix):
                return entry["id"]
        print("  ⚠️  New key not found in active key list — key ID not stored")
    except Exception as e:
        print(f"  ⚠️  Key lookup failed: {e}")
    return ""


def _archive_anthropic_key(admin_key: str, key_id: str):
    headers = {
        "x-api-key": admin_key,
        "anthropic-version": _ANTHROPIC_VERSION,
        "Content-Type": "application/json",
    }
    url = _ANTHROPIC_KEY_UPDATE.format(key_id=key_id)
    try:
        r = requests.post(url, headers=headers, json={"status": "archived"}, timeout=20)
        if r.status_code == 200:
            print(f"  ✅ Archived {key_id}")
        else:
            print(f"  ⚠️  Archive returned HTTP {r.status_code}: {r.text[:120]}")
            print(f"     Manually archive key {key_id} at console.anthropic.com/settings/keys")
    except Exception as e:
        print(f"  ⚠️  Archive request failed: {e}")
        print(f"     Manually archive key {key_id} at console.anthropic.com/settings/keys")


def _revoke_openai_sa(headers: dict, project_id: str, sa_id: str):
    url = _OPENAI_SA_DELETE.format(project_id=project_id, sa_id=sa_id)
    try:
        r = requests.delete(url, headers=headers, timeout=20)
        if r.status_code in (200, 204):
            print(f"  ✅ Revoked {sa_id}")
        else:
            print(f"  ⚠️  Revoke returned HTTP {r.status_code}: {r.text[:120]}")
            print(f"     Manually delete service account {sa_id} at platform.openai.com")
    except Exception as e:
        print(f"  ⚠️  Revoke request failed: {e}")
        print(f"     Manually delete service account {sa_id} at platform.openai.com")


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
    write_vault(key, value)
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
    parser.add_argument("--generate-openai", action="store_true",
                        help="Programmatic OpenAI key rotation via Admin API (requires OPENAI_ADMIN_KEY + OPENAI_PROJECT_ID in .env)")
    parser.add_argument("--openai-key-ttl", type=int, default=_OPENAI_DEFAULT_TTL_DAYS, metavar="DAYS",
                        help=f"Expiration in days for the new OpenAI service account key (default: {_OPENAI_DEFAULT_TTL_DAYS})")
    parser.add_argument("--generate-anthropic", metavar="KEY", nargs="?", const="",
                        help="Semi-automated Anthropic rotation: validate new key, update .env + GitHub, archive old key (requires ANTHROPIC_ADMIN_KEY in .env for archive step)")
    parser.add_argument("--set", metavar="KEY=VALUE", action="append", default=[],
                        help="Write to .env only (no GitHub push, no validation)")
    parser.add_argument("--sync-github", action="store_true",
                        help="Push all current .env values to GitHub Secrets")
    parser.add_argument("--vault-push", action="store_true",
                        help="Push all current .env values to Vault (secret/data/ai-landscape)")
    parser.add_argument("--vault-pull", action="store_true",
                        help="Pull all keys from Vault into .env")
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

    # --generate-openai: Admin API key rotation
    if args.generate_openai:
        generate_openai(ttl_days=args.openai_key_ttl)

    # --generate-anthropic: semi-automated rotation (validate + archive old)
    if args.generate_anthropic is not None:
        generate_anthropic(new_key=args.generate_anthropic)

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

    # --vault-pull: pull keys from Vault into .env (do this before loading env)
    if args.vault_pull:
        print("Pulling keys from Vault…")
        pull_from_vault()
        print()

    # Always load .env fresh after any writes
    load_dotenv(ENV_FILE, override=True)
    env = {k: os.environ.get(k, "") for k in KEYS}

    # --sync-github: push everything to GitHub
    if args.sync_github:
        sync_all_to_github(env)

    # --vault-push: push everything to Vault (pipeline keys + local-only admin keys)
    if args.vault_push:
        print("Pushing all keys to Vault…")
        full_env = {k: os.environ.get(k, "") for k in ALL_VAULT_KEYS}
        push_all_to_vault(full_env)
        print()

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
