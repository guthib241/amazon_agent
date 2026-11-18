"""Settings: read from the .env file on the seller's PC. Secrets never leave that file."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

# The seller's instruction: never spend more than 100 US dollars on the AI model, ever.
# No setting can raise the budget above this number; only a code change can.
HARD_CEILING_USD = 100.0

# The seller allowed Haiku, Sonnet and Opus. Fable (and Mythos) are blocked.
ALLOWED_MODEL_FAMILIES = ("claude-haiku-", "claude-sonnet-", "claude-opus-")
BLOCKED_MODEL_WORDS = ("fable", "mythos")

DEFAULT_MODEL_FAST = "claude-haiku-5-5"      # sorting and grouping many keywords
DEFAULT_MODEL_MAIN = "claude-sonnet-5-5"     # writing titles, bullets, descriptions
DEFAULT_MODEL_STRONG = "claude-opus-5-5"     # only for hard cases: last-chance repair and final review


class ConfigError(Exception):
    """A setting is missing or not allowed."""


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name)
    if not raw:
        return default
    return raw.lower() in ("1", "yes", "y", "true", "on")


def _env_float(name: str, default: float) -> float:
    raw = _env(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from exc


def check_model_allowed(model: str) -> str:
    """Return the model id if the seller allowed it, otherwise raise ConfigError."""
    m = model.strip().lower()
    if any(word in m for word in BLOCKED_MODEL_WORDS):
        raise ConfigError(f"Model {model!r} is blocked (no Fable or Mythos models). Use Haiku, Sonnet or Opus.")
    if not m.startswith(ALLOWED_MODEL_FAMILIES):
        raise ConfigError(f"Model {model!r} is not allowed. Use a claude-haiku-*, claude-sonnet-* or claude-opus-* model.")
    return model.strip()


@dataclass(frozen=True)
class Settings:
    root: Path
    data_dir: Path
    api_key: str = field(repr=False, default="")
    model_fast: str = DEFAULT_MODEL_FAST
    model_main: str = DEFAULT_MODEL_MAIN
    model_strong: str = DEFAULT_MODEL_STRONG   # empty string = never use Opus
    budget_total_usd: float = HARD_CEILING_USD
    budget_daily_usd: float = 10.0
    share_keyword_text: bool = True            # send keyword text (never metrics) to the AI model
    strong_review: bool = True                 # Opus checks the 3 drafts once per writing run
    request_timeout_s: float = 600.0

    @property
    def products_dir(self) -> Path:
        return self.data_dir / "products"

    @property
    def state_dir(self) -> Path:
        return self.data_dir / "state"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"

    @property
    def ledger_path(self) -> Path:
        return self.state_dir / "ledger.sqlite"

    @property
    def stop_file(self) -> Path:
        return self.data_dir / "STOP"

    @property
    def store_overrides_path(self) -> Path:
        return self.root / "config" / "store_overrides.yaml"

    @property
    def llm_enabled(self) -> bool:
        return bool(self.api_key)

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.products_dir, self.state_dir, self.cache_dir, self.logs_dir, self.reports_dir):
            d.mkdir(parents=True, exist_ok=True)


def load_settings(root: Path | None = None, env_file: Path | None = None, **overrides) -> Settings:
    """Load settings from <root>/.env (or env_file) plus the process environment."""
    root = Path(root) if root else ROOT
    env_path = env_file if env_file else root / ".env"
    if env_path.exists():
        load_dotenv(env_path, override=False, encoding="utf-8")

    data_dir = Path(_env("AMAZON_AGENT_DATA_DIR") or (root / "data"))

    model_fast = check_model_allowed(_env("LLM_MODEL_FAST") or DEFAULT_MODEL_FAST)
    model_main = check_model_allowed(_env("LLM_MODEL") or DEFAULT_MODEL_MAIN)
    strong_raw = _env("LLM_MODEL_STRONG", DEFAULT_MODEL_STRONG)
    model_strong = "" if strong_raw.lower() in ("", "none", "off", "no") else check_model_allowed(strong_raw)

    total = _env_float("LLM_BUDGET_TOTAL_USD", HARD_CEILING_USD)
    daily = _env_float("LLM_BUDGET_DAILY_USD", 10.0)
    if total <= 0 or daily <= 0:
        raise ConfigError("Budgets must be greater than 0.")

    values = dict(
        root=root,
        data_dir=data_dir,
        api_key=_env("LLM_API_KEY") or _env("ANTHROPIC_API_KEY"),
        model_fast=model_fast,
        model_main=model_main,
        model_strong=model_strong,
        budget_total_usd=min(total, HARD_CEILING_USD),
        budget_daily_usd=min(daily, HARD_CEILING_USD),
        share_keyword_text=_env_bool("LLM_SHARE_KEYWORD_TEXT", True),
        strong_review=_env_bool("LLM_STRONG_REVIEW", True),
    )
    values.update(overrides)
    if "budget_total_usd" in overrides:
        values["budget_total_usd"] = min(float(overrides["budget_total_usd"]), HARD_CEILING_USD)
    for key in ("model_fast", "model_main"):
        check_model_allowed(values[key])
    if values["model_strong"]:
        check_model_allowed(values["model_strong"])
    return Settings(**values)
