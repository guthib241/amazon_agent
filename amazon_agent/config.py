"""Settings: read from the .env file on the seller's PC. Secrets never leave that file."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from .logs import get_logger

log = get_logger("config")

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

BATCH_MODES = ("off", "overnight", "always")
SPAPI_REGIONS = ("na", "eu", "fe")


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
        value = float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from exc
    if not math.isfinite(value):        # "nan" would slip past every limit check
        raise ConfigError(f"{name} must be a number, got {raw!r}")
    return value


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
    api_key_source: str = ""                   # "secure store" | ".env" | ""
    model_fast: str = DEFAULT_MODEL_FAST
    model_main: str = DEFAULT_MODEL_MAIN
    model_strong: str = DEFAULT_MODEL_STRONG   # empty string = never use Opus
    budget_total_usd: float = HARD_CEILING_USD
    budget_daily_usd: float = 10.0
    share_keyword_text: bool = True            # send keyword text (never metrics) to the AI model
    strong_review: bool = True                 # Opus checks the 3 drafts once per writing run
    second_opinion: bool = True                # the writing model re-checks the top 30 keywords
    # Automation (all off by default). These cover decisions inside the agent only. Anything that would
    # change the seller's Amazon account always waits for a person (Amazon Agent Policy; CLAUDE.md).
    auto_seeds: bool = False                   # accept the suggested seed search terms
    auto_approve: bool = False                 # approve the best draft that passes every check
    auto_retry: bool = False                   # retry failed steps once they are 6+ hours old
    auto_run_on_files: bool = False            # start a run as soon as keyword files are added in the app
    batch_mode: str = "off"                    # off | overnight | always: half-price batch requests (slower)
    batch_max_wait_min: int = 30               # wait this long per batch request in one run, then continue next run
    watch_downloads: bool = False              # pick up Seller Central downloads from a folder
    watch_folder: str = ""                     # default: the Downloads folder of this Windows user
    spapi_region: str = ""                     # na | eu | fe (empty = Amazon connection off)
    spapi_marketplace_id: str = ""             # the store the reports are for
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
    def watch_dir(self) -> Path:
        return Path(self.watch_folder).expanduser() if self.watch_folder else Path.home() / "Downloads"

    @property
    def llm_enabled(self) -> bool:
        return bool(self.api_key)

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.products_dir, self.state_dir, self.cache_dir, self.logs_dir, self.reports_dir):
            d.mkdir(parents=True, exist_ok=True)


UI_SETTING_KEYS = ("model_fast", "model_main", "model_strong", "budget_total_usd", "budget_daily_usd",
                   "share_keyword_text", "strong_review", "second_opinion", "auto_seeds", "auto_approve", "auto_retry",
                   "auto_run_on_files", "batch_mode", "watch_downloads", "watch_folder", "spapi_region",
                   "spapi_marketplace_id")


def ui_settings_path(data_dir: Path) -> Path:
    return Path(data_dir) / "state" / "settings.json"


def _read_ui_settings(data_dir: Path) -> dict:
    import json

    p = ui_settings_path(data_dir)
    if not p.exists():
        return {}
    try:
        with open(p, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if k in UI_SETTING_KEYS}


_warned_saved: set = set()

# The names the Settings page uses, so a message points at the right place.
UI_SETTING_NAMES = {
    "model_fast": "AI model for sorting and grouping keywords", "model_main": "AI model for writing",
    "model_strong": "AI model for hard cases and final review", "budget_total_usd": "Total spending limit",
    "budget_daily_usd": "Daily spending limit", "share_keyword_text": "Send keyword text to the AI model",
    "strong_review": "Final review of every draft set", "auto_seeds": "Accept suggested seed search terms",
    "auto_approve": "Approve the best draft by itself", "auto_retry": "Retry failed steps",
    "auto_run_on_files": "Run when I add keyword files", "batch_mode": "Half-price mode",
    "watch_downloads": "Pick up my Seller Central downloads", "watch_folder": "Folder to watch",
    "spapi_region": "Amazon region", "spapi_marketplace_id": "Amazon store",
}


def _check_saved_ui_settings(data_dir: Path) -> tuple[dict, list[tuple[str, object, ConfigError]]]:
    """The saved settings that are still valid, and (key, value, problem) for each one that isn't.
    The folder to watch is not checked here: a USB drive may be unplugged for now; the watcher skips it."""
    out: dict = {}
    bad: list[tuple[str, object, ConfigError]] = []
    for k, v in _read_ui_settings(data_dir).items():
        try:
            out.update(validate_ui_settings({k: v}, check_folder=False))
        except ConfigError as exc:
            bad.append((k, v, exc))
    return out, bad


def _saved_problem_text(key: str, exc: ConfigError) -> str:
    reason = str(exc).strip().rstrip(".")
    return (f"Your saved setting '{UI_SETTING_NAMES.get(key, key)}' was skipped because it isn't valid any more "
            f"({reason}). The agent uses the value from the .env file or the default instead. "
            "Save it again in Settings to fix it.")


def saved_settings_problems(data_dir: Path) -> list[str]:
    """Plain-language messages for settings saved from the app that are skipped because they are no longer valid
    (the same check load_settings does). Empty when every saved setting is used."""
    return [_saved_problem_text(k, exc) for k, _, exc in _check_saved_ui_settings(data_dir)[1]]


def _log_saved_problems(data_dir: Path, bad: list[tuple[str, object, ConfigError]]) -> None:
    if not get_logger().handlers:
        # The log file isn't open yet (logs.setup_logging adds it): log_saved_settings_problems writes it once it is.
        return
    for k, v, exc in bad:
        mark = (str(data_dir), k, repr(v))
        if mark not in _warned_saved:
            _warned_saved.add(mark)
            log.warning("%s", _saved_problem_text(k, exc))


def log_saved_settings_problems(data_dir: Path) -> None:
    """Write each skipped saved setting to the log, once per process. Call it after logging is set up: settings
    are read before the log file can be opened, so their warnings wait until then and reach data/logs/agent.log."""
    _log_saved_problems(data_dir, _check_saved_ui_settings(data_dir)[1])


def _load_saved_ui_settings(data_dir: Path) -> dict:
    """Settings saved from the UI, checked one by one. A value that was fine when it was saved but isn't any
    more (a model whose price was removed in an update, a hand-edited file) is skipped with a warning, so the
    .env value or the default is used and every command (and the control panel, to fix it) still starts.
    The folder to watch is not checked here: a USB drive may be unplugged for now; the watcher skips it."""
    out, bad = _check_saved_ui_settings(data_dir)
    _log_saved_problems(data_dir, bad)
    return out


def validate_ui_settings(values: dict, check_folder: bool = True) -> dict:
    """Check settings changed in the UI. Raises ConfigError with a plain-language message."""
    out: dict = {}
    for k, v in values.items():
        if k not in UI_SETTING_KEYS:
            raise ConfigError(f"Unknown setting: {k}")
        if k in ("model_fast", "model_main"):
            out[k] = check_model_allowed(str(v))
        elif k == "model_strong":
            out[k] = "" if str(v).lower() in ("", "off", "none") else check_model_allowed(str(v))
        elif k in ("budget_total_usd", "budget_daily_usd"):
            try:
                f = float(v)
            except (TypeError, ValueError) as exc:
                raise ConfigError("Spending limits must be numbers.") from exc
            if not math.isfinite(f):        # NaN passes both checks below and would switch the limit off
                raise ConfigError("Spending limits must be numbers.")
            if f <= 0:
                raise ConfigError("Spending limits must be more than $0.")
            if f > HARD_CEILING_USD:
                raise ConfigError(f"The limit can't be more than ${HARD_CEILING_USD:.0f}.")
            out[k] = round(f, 2)
        elif k == "batch_mode":
            mode = str(v).strip().lower()
            if mode not in BATCH_MODES:
                raise ConfigError("Half-price mode must be off, overnight or always.")
            out[k] = mode
        elif k == "spapi_region":
            region = str(v or "").strip().lower()
            if region and region not in SPAPI_REGIONS:
                raise ConfigError("Amazon region must be na, eu or fe.")
            out[k] = region
        elif k == "spapi_marketplace_id":
            out[k] = str(v or "").strip()
        elif k == "watch_folder":
            p = str(v or "").strip()
            if check_folder and p and not Path(p).expanduser().is_dir():
                raise ConfigError(f"Folder not found: {p}")
            out[k] = p
        else:
            out[k] = bool(v)
    from .llm import pricing

    for k in ("model_fast", "model_main", "model_strong"):
        if out.get(k):
            try:
                pricing.price_for(out[k], 0)
            except pricing.UnknownModelPrice as exc:
                raise ConfigError(str(exc)) from exc
    return out


def save_ui_settings(data_dir: Path, changes: dict) -> dict:
    from .fsutil import atomic_write_json

    # Saved values are loaded leniently (a stale one is dropped and so cleaned up here); the changes are strict.
    # A watch folder sent back unchanged is not checked again (its USB drive may be unplugged for now).
    existing = _load_saved_ui_settings(data_dir)
    same_folder = ("watch_folder" in changes
                   and str(changes["watch_folder"] or "").strip() == existing.get("watch_folder"))
    merged = {**existing, **validate_ui_settings(changes, check_folder=not same_folder)}
    if merged.get("budget_daily_usd", 0) > merged.get("budget_total_usd", HARD_CEILING_USD):
        merged["budget_daily_usd"] = merged.get("budget_total_usd", HARD_CEILING_USD)
    atomic_write_json(ui_settings_path(data_dir), merged)
    return merged


def model_choices() -> list[str]:
    from .llm import pricing

    out = []
    for m in pricing.PRICES:
        try:
            out.append(check_model_allowed(m))
        except ConfigError:
            pass
    return out


def load_settings(root: Path | None = None, env_file: Path | None = None, **overrides) -> Settings:
    """Settings come from: .env, then settings saved in the UI (data/state/settings.json), then `overrides`.
    The API key comes from Windows Credential Manager first, then .env."""
    from . import keystore

    root = Path(root) if root else ROOT
    env_path = env_file if env_file else root / ".env"
    if env_path.exists():
        load_dotenv(env_path, override=False, encoding="utf-8")

    if overrides.get("data_dir"):
        data_dir = Path(overrides["data_dir"])
    else:
        # A relative AMAZON_AGENT_DATA_DIR is inside the agent's folder, wherever agent.bat was started from.
        data_dir = Path(_env("AMAZON_AGENT_DATA_DIR") or "data").expanduser()
        if not data_dir.is_absolute():
            data_dir = root / data_dir

    strong_raw = _env("LLM_MODEL_STRONG", DEFAULT_MODEL_STRONG)
    total = _env_float("LLM_BUDGET_TOTAL_USD", HARD_CEILING_USD)
    daily = _env_float("LLM_BUDGET_DAILY_USD", 10.0)
    if total <= 0 or daily <= 0:
        raise ConfigError("Budgets must be greater than 0.")
    batch_raw = _env("AGENT_BATCH_MODE")
    batch_mode = batch_raw.lower() or "off"
    if batch_mode not in BATCH_MODES:
        raise ConfigError(f"AGENT_BATCH_MODE must be off, overnight or always, got {batch_raw!r}")
    region_raw = _env("SPAPI_REGION")
    spapi_region = region_raw.lower()
    if spapi_region and spapi_region not in SPAPI_REGIONS:
        raise ConfigError(f"SPAPI_REGION must be na, eu or fe (or empty to leave the Amazon connection off), "
                          f"got {region_raw!r}")

    stored_key = keystore.get_key()
    env_key = _env("LLM_API_KEY") or _env("ANTHROPIC_API_KEY")
    values = dict(
        root=root,
        data_dir=data_dir,
        api_key=stored_key or env_key,
        api_key_source=("secure store" if stored_key else (".env" if env_key else "")),
        model_fast=check_model_allowed(_env("LLM_MODEL_FAST") or DEFAULT_MODEL_FAST),
        model_main=check_model_allowed(_env("LLM_MODEL") or DEFAULT_MODEL_MAIN),
        model_strong="" if strong_raw.lower() in ("", "none", "off", "no") else check_model_allowed(strong_raw),
        budget_total_usd=min(total, HARD_CEILING_USD),
        budget_daily_usd=min(daily, HARD_CEILING_USD),
        share_keyword_text=_env_bool("LLM_SHARE_KEYWORD_TEXT", True),
        strong_review=_env_bool("LLM_STRONG_REVIEW", True),
        auto_seeds=_env_bool("AGENT_AUTO_SEEDS", False),
        auto_approve=_env_bool("AGENT_AUTO_APPROVE", False),
        auto_retry=_env_bool("AGENT_AUTO_RETRY", False),
        auto_run_on_files=_env_bool("AGENT_AUTO_RUN_ON_FILES", False),
        batch_mode=batch_mode,
        spapi_region=spapi_region,
        spapi_marketplace_id=_env("SPAPI_MARKETPLACE_ID"),
    )
    values.update(_load_saved_ui_settings(data_dir))
    values.update(overrides)
    for key in ("budget_total_usd", "budget_daily_usd"):
        v = float(values[key])
        # Written so that anything not at or below the ceiling (NaN too) ends at the ceiling.
        values[key] = v if v <= HARD_CEILING_USD else HARD_CEILING_USD
    for key in ("model_fast", "model_main"):
        check_model_allowed(values[key])
    if values["model_strong"]:
        check_model_allowed(values["model_strong"])
    return Settings(**values)
