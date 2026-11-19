"""Live activity in plain language, shown in the UI feed.

Every line is written by the agent's own code (never by the AI model), so the feed costs no AI credits.
Lines go into the ledger's `activity` table; the UI reads them from there, so runs started by the
Windows scheduler show up live too.
"""

from __future__ import annotations

import threading

from .logs import get_logger

log = get_logger("activity")

PURPOSE_TEXT = {
    "judge_relevance": "check which keywords fit your product",
    "second_opinion": "double-check the most important keywords",
    "cluster_intents": "group keywords by what shoppers want",
    "write_listings": "write 3 listing drafts",
    "repair_listing_main": "fix rule problems in a draft",
    "repair_listing_strong": "fix a stubborn rule problem in a draft",
    "review_listings": "review the 3 drafts",
    "propose_seeds": "suggest seed search terms",
    "extract_card": "sort your notes into a product card",
    "doctor_ping": "answer a connection test",
}

STEP_TEXT = {
    "card": "Checking the product card",
    "seeds": "Checking seed search terms",
    "files": "Looking for your keyword files",
    "import": "Reading your keyword files",
    "relevance": "Checking which keywords fit your product",
    "score": "Scoring keywords",
    "plan": "Grouping keywords by shopper intent",
    "write": "Writing 3 listing drafts",
    "review": "Reviewing the drafts",
    "approval": "Checking for your approval",
}


def model_name(model: str) -> str:
    m = (model or "").lower()
    for fam in ("haiku", "sonnet", "opus"):
        if fam in m:
            return fam.capitalize()
    return model or "AI model"


def purpose_text(purpose: str) -> str:
    return PURPOSE_TEXT.get(purpose, purpose.replace("_", " "))


class Activity:
    def __init__(self, ledger=None, run_id: int | None = None):
        self.ledger = ledger
        self.run_id = run_id
        self.product: str | None = None
        self.step: str | None = None
        self._stop_beat = threading.Event()
        self._beat_thread: threading.Thread | None = None

    def context(self, product: str | None = None, step: str | None = None) -> None:
        self.product = product
        self.step = step

    def emit(self, kind: str, text: str, detail: str = "", done: int | None = None, total: int | None = None,
             cost_usd: float | None = None, product: str | None = None, step: str | None = None) -> None:
        log.info("[%s] %s%s", kind, text, f" ({detail})" if detail else "")
        if self.ledger is None:
            return
        try:
            self.ledger.add_activity(run_id=self.run_id, product=product or self.product, step=step or self.step,
                                     kind=kind, text=text, detail=detail, done=done, total=total, cost_usd=cost_usd)
        except Exception as exc:  # the feed must never stop the work
            log.warning("could not record activity: %s", exc)

    # shortcuts
    def info(self, text, detail="", done=None, total=None):
        self.emit("info", text, detail, done, total)

    def warn(self, text, detail=""):
        self.emit("warn", text, detail)

    def error(self, text, detail=""):
        self.emit("error", text, detail)

    def wait(self, text, detail=""):
        self.emit("wait", text, detail)

    # heartbeat: tells the UI the worker is alive during long AI calls
    def start_heartbeat(self, interval_s: float = 15.0) -> None:
        if self.ledger is None or self.run_id is None or self._beat_thread is not None:
            return

        def beat():
            while not self._stop_beat.wait(interval_s):
                try:
                    self.ledger.heartbeat(self.run_id)
                except Exception:
                    pass

        self._beat_thread = threading.Thread(target=beat, name="heartbeat", daemon=True)
        self._beat_thread.start()

    def stop_heartbeat(self) -> None:
        self._stop_beat.set()
        if self._beat_thread is not None:
            self._beat_thread.join(timeout=2)
            self._beat_thread = None


_default = Activity()
_local = threading.local()


def current() -> Activity:
    return getattr(_local, "activity", None) or _default


def use(activity: Activity | None) -> None:
    """Set the reporter for the current thread (None = back to the silent default)."""
    _local.activity = activity
