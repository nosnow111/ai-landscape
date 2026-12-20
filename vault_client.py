"""
Thin shim — re-exports everything from the central vault_client in sf_vault_terraforms.
Keeps pipeline scripts clean: `from vault_client import load_secrets`
If the central file moves, update the path here only.
"""
import sys
from pathlib import Path

_CENTRAL = Path("/Users/nosnow111/GITHUB/vxm/sf_vault_terraforms/vault_client.py")

if _CENTRAL.exists():
    import importlib.util
    _spec = importlib.util.spec_from_file_location("_vault_central", _CENTRAL)
    _mod  = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    # re-export public API
    get_key      = _mod.get_key
    get_all_keys = _mod.get_all_keys
    load_into_env = _mod.load_into_env
    load_secrets  = _mod.load_secrets
    is_available  = _mod.is_available
else:
    # Central Vault not reachable — provide a no-op fallback so imports never break
    def load_secrets(env_file=".env", verbose=False):
        from pathlib import Path as _Path
        try:
            from dotenv import load_dotenv
            load_dotenv(_Path(__file__).parent / env_file)
        except ImportError:
            pass

    def get_key(name, default=""):      return default
    def get_all_keys():                 return {}
    def load_into_env(override=False):  return {}
    def is_available():                 return False
