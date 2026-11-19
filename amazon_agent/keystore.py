"""API key storage in the operating system's own secure store.

On Windows this is Windows Credential Manager: the key is encrypted with your Windows login and only
your user account can read it. It is never written to a file, a log, the ledger or GitHub, and the
agent only sends it to api.anthropic.com. The .env file still works as a fallback.
"""

from __future__ import annotations

import re

SERVICE = "amazon_agent"
ACCOUNT = "anthropic_api_key"


class KeyStoreUnavailable(Exception):
    pass


def _keyring():
    import os

    if os.environ.get("AMAZON_AGENT_NO_KEYSTORE") == "1":  # tests: never touch the real key store
        return None
    try:
        import keyring
        from keyring.backends import fail
    except ImportError:
        return None
    kr = keyring.get_keyring()
    if isinstance(kr, fail.Keyring):
        return None
    return keyring


def available() -> bool:
    return _keyring() is not None


def store_name() -> str:
    kr = _keyring()
    if kr is None:
        return "none"
    name = type(kr.get_keyring()).__name__
    return "Windows Credential Manager" if "Win" in name else name


def get_key() -> str:
    kr = _keyring()
    if kr is None:
        return ""
    try:
        return (kr.get_password(SERVICE, ACCOUNT) or "").strip()
    except Exception:
        return ""


def set_key(key: str) -> None:
    kr = _keyring()
    if kr is None:
        raise KeyStoreUnavailable("No secure key store on this computer. Put the key in the .env file instead.")
    kr.set_password(SERVICE, ACCOUNT, key.strip())


def delete_key() -> None:
    kr = _keyring()
    if kr is None:
        return
    try:
        kr.delete_password(SERVICE, ACCOUNT)
    except Exception:
        pass


_KEY_RE = re.compile(r"^sk-ant-[A-Za-z0-9_\-]{20,}$")


def looks_valid(key: str) -> bool:
    return bool(_KEY_RE.match((key or "").strip()))


def mask(key: str) -> str:
    key = (key or "").strip()
    if not key:
        return ""
    return f"{key[:7]}…{key[-4:]}" if len(key) > 12 else "…"


# ---- other secrets (Amazon SP-API keys), same secure store
# Only on a PC without a secure key store, the keys are read from .env instead, under the upper-case name
# (spapi_client_id -> SPAPI_CLIENT_ID).
def get_secret(name: str) -> str:
    kr = _keyring()
    if kr is None:
        import os

        return os.environ.get(name.upper(), "").strip()
    try:
        return (kr.get_password(SERVICE, name) or "").strip()
    except Exception:
        return ""


def set_secret(name: str, value: str) -> None:
    kr = _keyring()
    if kr is None:
        raise KeyStoreUnavailable("No secure key store on this computer. Put the Amazon keys in the .env file "
                                  "instead, as SPAPI_CLIENT_ID, SPAPI_CLIENT_SECRET and SPAPI_REFRESH_TOKEN, "
                                  "together with SPAPI_REGION and SPAPI_MARKETPLACE_ID.")
    kr.set_password(SERVICE, name, value)


def delete_secret(name: str) -> None:
    kr = _keyring()
    if kr is None:
        return
    try:
        kr.delete_password(SERVICE, name)
    except Exception:
        pass
