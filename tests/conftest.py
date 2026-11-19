import os
import sys
from pathlib import Path

import pytest

# On Windows a real message box would wait for a click that never comes and hang the test run.
os.environ.setdefault("AMAZON_AGENT_NO_MESSAGEBOX", "1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from amazon_agent.config import load_settings  # noqa: E402
from amazon_agent.ledger import Ledger  # noqa: E402

ENV_VARS = ["LLM_API_KEY", "ANTHROPIC_API_KEY", "LLM_MODEL", "LLM_MODEL_FAST", "LLM_MODEL_STRONG",
            "LLM_BUDGET_TOTAL_USD", "LLM_BUDGET_DAILY_USD", "LLM_SHARE_KEYWORD_TEXT", "LLM_STRONG_REVIEW",
            "AMAZON_AGENT_DATA_DIR"]

SAMPLES = Path(__file__).resolve().parent / "samples"


class MemoryKeyring:
    """Stand-in for Windows Credential Manager, so tests never see a real key on this PC."""

    priority = 1

    def __init__(self):
        self.data = {}

    def get_password(self, service, user):
        return self.data.get((service, user))

    def set_password(self, service, user, password):
        self.data[(service, user)] = password

    def delete_password(self, service, user):
        self.data.pop((service, user), None)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for v in ENV_VARS:
        monkeypatch.delenv(v, raising=False)
    import keyring
    from keyring.backend import KeyringBackend

    class _Mem(MemoryKeyring, KeyringBackend):
        priority = 1

        def __init__(self):
            MemoryKeyring.__init__(self)

    mem = _Mem()
    old = keyring.get_keyring()
    keyring.set_keyring(mem)
    yield mem
    keyring.set_keyring(old)


@pytest.fixture
def settings(tmp_path):
    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "data")
    s.ensure_dirs()
    return s


@pytest.fixture
def ledger(settings):
    led = Ledger(settings.ledger_path)
    yield led
    led.close()


CARD = {
    "brand": "Trailo",
    "product_name": "Steel bottle 750",
    "store": "amazon.co.uk",
    "language": "en",
    "what_it_is": "insulated stainless steel water bottle",
    "category": "Sports water bottles",
    "key_features": ["keeps drinks cold for 24 hours", "leak-proof lid", "fits most car cup holders"],
    "material": "18/8 stainless steel",
    "size_or_capacity": "750 ml",
    "colour_or_variants": ["black", "sage green"],
    "pack_count": "1",
    "whats_in_the_box": ["bottle", "sport lid"],
    "who_it_is_for": ["hikers", "commuters"],
    "used_for": ["hiking", "gym"],
    "used_where": ["office", "car"],
    "season_or_occasion": ["summer"],
    "claims_with_proof": [{"claim": "BPA free", "proof": "lab report 2026-03"}],
    "seed_words": ["insulated water bottle", "steel water bottle"],
}
