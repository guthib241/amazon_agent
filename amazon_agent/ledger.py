"""Progress ledger (local SQLite file): step states, AI spending, audit events, and the Amazon outbox.

Everything the agent needs to resume after a restart lives here.

AI spending is also kept in a small file next to the ledger (`ledger.sqlite.spending.json`, never in a backup),
so putting back an older ledger (restoring a backup) never lowers the spending the $100 limit counts.
"""

from __future__ import annotations

import json
import logging
import math
import os
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from .fsutil import atomic_write_json, sha256_file

log = logging.getLogger("amazon_agent.ledger")

# Next to the ledger file, with names that start with the ledger's own name (a backup leaves them all out).
SPENDING_SUFFIX = ".spending.json"      # spending record that a restore never rolls back
RESTORE_SUFFIX = ".restore.json"        # put there by unzipping a backup; read once on the next start
FLOOR_DAYS = 14                         # days of per-day spending kept in the spending record

SCHEMA = """
CREATE TABLE IF NOT EXISTS steps (
    product TEXT NOT NULL,
    step TEXT NOT NULL,
    status TEXT NOT NULL,              -- pending | running | done | waiting_user | retry_later | failed
    fingerprint TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    message TEXT,
    started_at TEXT,
    finished_at TEXT,
    PRIMARY KEY (product, step)
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    mode TEXT,
    status TEXT,
    summary TEXT
);
CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    day TEXT NOT NULL,
    product TEXT,
    step TEXT,
    purpose TEXT,
    model TEXT NOT NULL,
    cache_key TEXT,
    status TEXT NOT NULL,              -- reserved | done | cached | failed_no_charge | unknown_charge
    reserved_usd REAL NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0,
    input_tokens INTEGER DEFAULT 0,
    output_tokens INTEGER DEFAULT 0,
    cache_read_tokens INTEGER DEFAULT 0,
    cache_write_tokens INTEGER DEFAULT 0,
    note TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    product TEXT,
    kind TEXT NOT NULL,
    message TEXT
);
CREATE TABLE IF NOT EXISTS jobs (
    job TEXT PRIMARY KEY,
    last_run_at TEXT
);
-- Live activity in plain language, for the UI feed. Written by code, never by the AI model (costs nothing).
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    run_id INTEGER,
    product TEXT,
    step TEXT,
    kind TEXT NOT NULL,                -- run_start | product_start | step_start | info | ai_start | ai_done | warn | error | wait | step_done | run_end
    text TEXT NOT NULL,
    detail TEXT,
    done INTEGER,
    total INTEGER,
    cost_usd REAL
);
CREATE INDEX IF NOT EXISTS activity_run ON activity(run_id);
-- Phase 4: every write to Amazon is recorded here BEFORE it is sent, then checked after a restart.
CREATE TABLE IF NOT EXISTS amazon_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    product TEXT NOT NULL,
    action TEXT NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL,              -- planned | approved | sending | sent | confirmed | failed
    approved_by TEXT,
    approved_at TEXT,
    sent_at TEXT,
    response TEXT
);
"""


class BudgetExceeded(Exception):
    """An AI model call would take spending over the seller's limit."""


class SpendingRecordUnreadable(BudgetExceeded):
    """The spending record is there but can't be read. No AI call is sent until it can: treating it as missing
    would drop spending that a restored backup rolled back out of the ledger (the $100 limit would weaken)."""

    def __init__(self, path: Path, reason: str):
        self.reason = reason
        super().__init__(
            f"Stopped: the agent's spending record ({Path(path).name}) can't be read ({reason}), so the agent can't "
            "be sure your spending limits hold. Nothing was sent. If another program (antivirus, OneDrive, a backup "
            "tool) was holding the file, this clears by itself; if it stays, see README, 'Backups'.")


class DamagedCopy(sqlite3.DatabaseError):
    """The checked copy of the progress database failed SQLite's own check (the database is damaged)."""


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def today() -> str:
    return date.today().isoformat()


@dataclass
class StepRow:
    product: str
    step: str
    status: str
    fingerprint: str | None
    attempts: int
    message: str | None
    started_at: str | None
    finished_at: str | None


# Spending that counts against the budget. Reserved and unknown calls count at their worst case.
_COMMITTED_SQL = """
SELECT COALESCE(SUM(CASE
    WHEN status IN ('reserved', 'unknown_charge') THEN reserved_usd
    ELSE cost_usd END), 0)
FROM llm_calls
"""
_EPS = 1e-9          # the spending record counts only when it is above the ledger by more than rounding noise
_SYNC = 1e-6         # a settled call brings the record back to the ledger's figure when they differ by less


def _contribution(status: str, reserved_usd: float, cost_usd: float) -> float:
    """What one llm_calls row adds to the committed spending (as _COMMITTED_SQL counts it)."""
    return float(reserved_usd or 0) if status in ("reserved", "unknown_charge") else float(cost_usd or 0)


def _fold(value) -> str:
    """Case folding for search that works for every language (SQLite's LIKE folds only A-Z)."""
    return "" if value is None else str(value).casefold()


def _beat_fresh(row, max_age_s: int = 90) -> bool:
    beat = row["heartbeat_at"] or row["started_at"]
    try:
        age = (datetime.now().astimezone() - datetime.fromisoformat(beat)).total_seconds()
    except (TypeError, ValueError):
        return False
    return age <= max_age_s


def apply_restore_note(path: Path) -> str | None:
    """A backup holds the ledger and a note with the ledger's fingerprint. When the seller unzips the backup,
    the old database's leftover -wal/-shm files stay in the folder, and SQLite would replay them onto the restored
    file (undoing the restore or damaging it). So, before the ledger is opened: if the note is there and the
    ledger file is exactly the one from the backup, those leftovers belong to the replaced database and are
    removed. Returns the backup's name when a restore was finished here."""
    path = Path(path)
    note = path.with_name(path.name + RESTORE_SUFFIX)
    if not note.exists():
        return None
    claimed = note.with_name(f"{note.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}")
    try:
        os.rename(note, claimed)        # only one process finishes the restore
    except OSError:
        return None
    try:
        info = json.loads(claimed.read_text(encoding="utf-8"))
        want = info.get("ledger_sha256") if isinstance(info, dict) else None
        if not want or not path.is_file() or sha256_file(path) != want:
            return None                 # an old note: the ledger was not replaced by that backup's copy
        for suffix in ("-wal", "-shm"):
            leftover = path.with_name(path.name + suffix)
            try:
                leftover.unlink(missing_ok=True)
            except OSError as exc:
                log.warning("restore: couldn't remove %s: %s", leftover.name, exc)
        return str(info.get("backup") or "a backup")
    except (OSError, ValueError) as exc:
        log.warning("restore note couldn't be read: %s", exc)
        return None
    finally:
        try:
            claimed.unlink(missing_ok=True)
        except OSError:
            pass


class Ledger:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.spending_path = self.path.with_name(self.path.name + SPENDING_SUFFIX)
        self._seen: dict | None = None      # the last spending record this process read or wrote
        restored = apply_restore_note(self.path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), timeout=60, isolation_level=None, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.create_function("agent_fold", 1, _fold, deterministic=True)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=FULL")
        self._conn.executescript(SCHEMA)
        cols = {r[1] for r in self._conn.execute("PRAGMA table_info(runs)")}
        if "heartbeat_at" not in cols:
            self._conn.execute("ALTER TABLE runs ADD COLUMN heartbeat_at TEXT")
        if "pid" not in cols:
            self._conn.execute("ALTER TABLE runs ADD COLUMN pid INTEGER")
        try:
            self._check_spending_record()
            if restored:
                self.event("restore", f"progress database restored from {restored}")
                self.add_activity(run_id=None, product=None, step=None, kind="info",
                                  text=f"Restored your progress from {restored}",
                                  detail="AI spending made after that backup still counts toward your limits.")
        except sqlite3.DatabaseError as exc:    # a damaged database still opens, so the health check can say so
            log.warning("progress database problem at start: %s", exc)

    # ---------- spending record (survives a restore) ----------
    def _read_spending(self) -> dict | None:
        """The spending record, or None only when there is none yet. A record that is there but can't be read or
        makes no sense raises SpendingRecordUnreadable; it is never taken for a missing one."""
        for attempt in range(5):
            try:
                raw = self.spending_path.read_text(encoding="utf-8")
                break
            except FileNotFoundError:
                return None
            except OSError as exc:      # Windows: antivirus, OneDrive or a backup tool holding it for a moment
                if attempt == 4:
                    raise SpendingRecordUnreadable(self.spending_path, str(exc)) from exc
                time.sleep(0.1 * (attempt + 1))
        try:
            data = json.loads(raw)
            if not isinstance(data, dict) or not isinstance(data.get("days", {}), dict):
                raise ValueError("not a spending record")
            rec = {"total": float(data.get("total") or 0), "max_id": int(data.get("max_id") or 0),
                   "inherited_upto": int(data.get("inherited_upto") or 0),
                   "days": {str(k): float(v or 0) for k, v in data.get("days", {}).items()}}
            if not all(math.isfinite(v) and v >= 0 for v in (rec["total"], *rec["days"].values())):
                raise ValueError("spending that isn't a plain amount")
        except (TypeError, ValueError) as exc:
            raise SpendingRecordUnreadable(self.spending_path, "its contents are damaged") from exc
        self._seen = {**rec, "days": dict(rec["days"])}    # a copy: callers change rec before writing it
        return rec

    def _write_spending(self, rec: dict) -> None:
        keep = (date.today() - timedelta(days=FLOOR_DAYS)).isoformat()
        rec = {**rec, "days": {d: round(v, 9) for d, v in sorted(rec["days"].items()) if d >= keep}}
        rec["total"] = round(rec["total"], 9)
        atomic_write_json(self.spending_path, rec)
        self._seen = rec

    def _shown_record(self) -> dict | None:
        """For showing spending: the record, or the last one this process read or wrote when it can't be read
        right now (the limits themselves are checked in reserve_llm, which refuses in that case)."""
        try:
            return self._read_spending()
        except SpendingRecordUnreadable as exc:
            log.warning("spending record couldn't be read (%s); showing the last one read", exc.reason)
            return self._seen

    def spending_record_problem(self) -> str | None:
        """Why the spending record can't be read (no AI call is sent until it can), or None."""
        try:
            self._read_spending()
        except SpendingRecordUnreadable as exc:
            return exc.reason
        return None

    @staticmethod
    def _top_call_id(c) -> int:
        row = c.execute("SELECT seq FROM sqlite_sequence WHERE name='llm_calls'").fetchone()
        top = c.execute("SELECT COALESCE(MAX(id), 0) FROM llm_calls").fetchone()[0]
        return max(int(row[0]) if row else 0, int(top or 0))

    def _catch_up(self, c, rec: dict) -> bool:
        """Notice that an older ledger was put back (a restored backup): the record has seen AI calls this ledger
        doesn't have. Then its spending keeps counting, and new calls get numbers the lost calls never had (so an
        answer still on its way for one of them can't land on a new one). True when the record changed."""
        if rec["max_id"] <= self._top_call_id(c):
            return False
        if c.execute("SELECT 1 FROM sqlite_sequence WHERE name='llm_calls'").fetchone():
            c.execute("UPDATE sqlite_sequence SET seq=? WHERE name='llm_calls'", (rec["max_id"],))
        else:
            c.execute("INSERT INTO sqlite_sequence(name, seq) VALUES('llm_calls', ?)", (rec["max_id"],))
        rec["inherited_upto"] = rec["max_id"]
        c.execute("INSERT INTO events(ts, product, kind, message) VALUES(?,?,?,?)",
                  (now_iso(), None, "budget_note", "an older progress database was put back; AI spending "
                                                   f"recorded before (${rec['total']:.4f}) still counts"))
        return True

    def _check_spending_record(self) -> None:
        """Start the spending record, or catch up with a restored backup (see _catch_up). A record that is there
        but can't be read is left alone (never rebuilt from the ledger); AI calls wait until it can be read."""
        with self._tx() as c:
            try:
                rec = self._read_spending()
            except SpendingRecordUnreadable as exc:
                log.warning("spending record couldn't be read at start (%s); AI calls wait until it can", exc.reason)
                return
            if rec is None:
                keep = (date.today() - timedelta(days=FLOOR_DAYS)).isoformat()
                days = {r[0]: float(r[1]) for r in c.execute(
                    "SELECT day, SUM(CASE WHEN status IN ('reserved', 'unknown_charge') THEN reserved_usd "
                    "ELSE cost_usd END) FROM llm_calls WHERE day>=? GROUP BY day", (keep,))}
                rec = {"total": float(c.execute(_COMMITTED_SQL).fetchone()[0]), "days": days,
                       "max_id": self._top_call_id(c), "inherited_upto": 0}
            elif not self._catch_up(c, rec):
                return
            try:
                self._write_spending(rec)
            except OSError as exc:
                log.warning("spending record couldn't be saved: %s", exc)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def _tx(self):
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    # ---------- steps ----------
    def get_step(self, product: str, step: str) -> StepRow | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM steps WHERE product=? AND step=?", (product, step)
            ).fetchone()
        return StepRow(**dict(row)) if row else None

    def steps_for(self, product: str) -> list[StepRow]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM steps WHERE product=?", (product,)).fetchall()
        return [StepRow(**dict(r)) for r in rows]

    def start_step(self, product: str, step: str, fingerprint: str) -> int:
        """Mark a step running. Returns the attempt number for this fingerprint."""
        with self._tx() as c:
            row = c.execute("SELECT fingerprint, attempts FROM steps WHERE product=? AND step=?", (product, step)).fetchone()
            attempts = 1
            if row and row["fingerprint"] == fingerprint:
                attempts = (row["attempts"] or 0) + 1
            c.execute(
                """INSERT INTO steps(product, step, status, fingerprint, attempts, message, started_at, finished_at)
                   VALUES(?,?,?,?,?,?,?,NULL)
                   ON CONFLICT(product, step) DO UPDATE SET status=excluded.status, fingerprint=excluded.fingerprint,
                   attempts=excluded.attempts, message=excluded.message, started_at=excluded.started_at, finished_at=NULL""",
                (product, step, "running", fingerprint, attempts, None, now_iso()),
            )
        return attempts

    def finish_step(self, product: str, step: str, status: str, message: str | None = None) -> None:
        with self._tx() as c:
            c.execute(
                "UPDATE steps SET status=?, message=?, finished_at=? WHERE product=? AND step=?",
                (status, message, now_iso(), product, step),
            )

    def reset_steps(self, product: str, step: str | None = None) -> None:
        with self._tx() as c:
            if step:
                c.execute("DELETE FROM steps WHERE product=? AND step=?", (product, step))
            else:
                c.execute("DELETE FROM steps WHERE product=?", (product,))

    # ---------- runs / events / jobs ----------
    def start_run(self, mode: str) -> int:
        import os

        with self._tx() as c:
            cur = c.execute("INSERT INTO runs(started_at, mode, status, heartbeat_at, pid) VALUES(?,?,?,?,?)",
                            (now_iso(), mode, "running", now_iso(), os.getpid()))
            return int(cur.lastrowid)

    def heartbeat(self, run_id: int) -> None:
        with self._tx() as c:
            c.execute("UPDATE runs SET heartbeat_at=? WHERE id=?", (now_iso(), run_id))

    def live_run(self, max_age_s: int = 90) -> dict | None:
        """The run that is working right now (status running and a recent heartbeat), or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM runs WHERE status='running' ORDER BY id DESC LIMIT 1").fetchone()
        if not row:
            return None
        return dict(row) if _beat_fresh(row, max_age_s) else None

    def last_run(self) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None

    def last_agent_run(self, finished_only: bool = False, max_age_s: int = 90) -> dict | None:
        """The newest run of the agent itself (test-bench runs left out), with 'live': True while it is
        working now. A row still marked running whose heartbeat stopped is a run that ended unexpectedly
        ('live': False). finished_only: only runs that ended normally or were stopped (status not running)."""
        sql = "SELECT * FROM runs WHERE COALESCE(mode, '')<>'bench'"
        if finished_only:
            sql += " AND status<>'running'"
        with self._lock:
            row = self._conn.execute(sql + " ORDER BY id DESC LIMIT 1").fetchone()
        if not row:
            return None
        return {**dict(row), "live": row["status"] == "running" and _beat_fresh(row, max_age_s)}

    def agent_has_run(self) -> bool:
        """True once a run of the agent itself (not the test bench) has finished its work or was paused."""
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM runs WHERE COALESCE(mode, '')<>'bench' AND status IN ('ok', 'paused') LIMIT 1"
            ).fetchone()
        return row is not None

    # ---------- activity ----------
    def add_activity(self, *, run_id, product, step, kind, text, detail="", done=None, total=None,
                     cost_usd=None) -> int:
        with self._tx() as c:
            cur = c.execute(
                """INSERT INTO activity(ts, run_id, product, step, kind, text, detail, done, total, cost_usd)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (now_iso(), run_id, product, step, kind, text[:500], (detail or "")[:4000], done, total, cost_usd),
            )
            if run_id:
                c.execute("UPDATE runs SET heartbeat_at=? WHERE id=?", (now_iso(), run_id))
            return int(cur.lastrowid)

    def activity_after(self, after_id: int = 0, limit: int = 300) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM activity WHERE id>? ORDER BY id LIMIT ?", (after_id, limit)).fetchall()
        return [dict(r) for r in rows]

    def activity_tail(self, limit: int = 200) -> list[dict]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM activity ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in reversed(rows)]

    def finish_run(self, run_id: int, status: str, summary: str = "") -> None:
        with self._tx() as c:
            c.execute("UPDATE runs SET finished_at=?, status=?, summary=? WHERE id=?", (now_iso(), status, summary, run_id))

    def interrupted_runs(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM runs WHERE status='running' ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def mark_runs_interrupted(self) -> int:
        """Close runs left 'running' by a crash or power cut. Returns how many were runs of the agent itself: a
        cut-off test bench is closed too, but it isn't an agent run that 'continues where it stopped'."""
        with self._tx() as c:
            c.execute("UPDATE runs SET status='interrupted', finished_at=?, summary=? WHERE status='running' "
                      "AND mode='bench'", (now_iso(), "the test bench was cut off before it finished"))
            cur = c.execute("UPDATE runs SET status='interrupted', finished_at=? WHERE status='running'", (now_iso(),))
            return cur.rowcount

    def event(self, kind: str, message: str, product: str | None = None) -> None:
        with self._tx() as c:
            c.execute("INSERT INTO events(ts, product, kind, message) VALUES(?,?,?,?)", (now_iso(), product, kind, message))

    def recent_events(self, limit: int = 50, product: str | None = None) -> list[dict]:
        with self._lock:
            if product:
                rows = self._conn.execute(
                    "SELECT * FROM events WHERE product=? ORDER BY id DESC LIMIT ?", (product, limit)
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def job_last_run(self, job: str) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT last_run_at FROM jobs WHERE job=?", (job,)).fetchone()
        return row["last_run_at"] if row else None

    def set_job_run(self, job: str) -> None:
        with self._tx() as c:
            c.execute(
                "INSERT INTO jobs(job, last_run_at) VALUES(?,?) ON CONFLICT(job) DO UPDATE SET last_run_at=excluded.last_run_at",
                (job, now_iso()),
            )

    # ---------- AI model spending ----------
    @staticmethod
    def _at_least(ledger_value: float, recorded: float | None) -> float:
        """The ledger's figure, or the spending record's when that is higher (an older ledger was put back)."""
        return recorded if recorded is not None and recorded > ledger_value + _EPS else ledger_value

    def committed_total(self) -> float:
        with self._lock:
            total = float(self._conn.execute(_COMMITTED_SQL).fetchone()[0])
        rec = self._shown_record()
        return self._at_least(total, rec["total"] if rec else None)

    def committed_day(self, day: str | None = None) -> float:
        day = day or today()
        with self._lock:
            spent = float(self._conn.execute(_COMMITTED_SQL + " WHERE day=?", (day,)).fetchone()[0])
        rec = self._shown_record()
        return self._at_least(spent, rec["days"].get(day) if rec else None)

    def reserve_llm(
        self,
        *,
        model: str,
        worst_usd: float,
        budget_total: float,
        budget_daily: float,
        product: str | None,
        step: str | None,
        purpose: str,
        cache_key: str,
    ) -> int:
        """Reserve the worst-case cost of a call before sending it. Raises BudgetExceeded if over a limit, or when
        the spending record can't be read (SpendingRecordUnreadable: the limits can't be checked, nothing is sent)."""
        day = today()
        with self._tx() as c:
            rec = self._read_spending()
            if rec is not None:
                self._catch_up(c, rec)      # (when the record couldn't be read at start)
            total = self._at_least(float(c.execute(_COMMITTED_SQL).fetchone()[0]), rec["total"] if rec else None)
            daily = self._at_least(float(c.execute(_COMMITTED_SQL + " WHERE day=?", (day,)).fetchone()[0]),
                                   rec["days"].get(day) if rec else None)
            if total + worst_usd > budget_total:
                raise BudgetExceeded(
                    f"Stopped: this call could cost up to ${worst_usd:.4f}; total AI spending would pass the "
                    f"${budget_total:.2f} limit (already ${total:.4f})."
                )
            if daily + worst_usd > budget_daily:
                raise BudgetExceeded(
                    f"Stopped for today: this call could cost up to ${worst_usd:.4f}; today's spending would pass the "
                    f"${budget_daily:.2f} daily limit (already ${daily:.4f}). It continues tomorrow."
                )
            cur = c.execute(
                """INSERT INTO llm_calls(ts, day, product, step, purpose, model, cache_key, status, reserved_usd)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (now_iso(), day, product, step, purpose, model, cache_key, "reserved", worst_usd),
            )
            call_id = int(cur.lastrowid)
            # Booked in the spending record before the reservation is final; if that fails, nothing is sent.
            rec = rec or {"total": 0.0, "days": {}, "max_id": 0, "inherited_upto": 0}
            rec["total"] = total + worst_usd
            rec["days"][day] = daily + worst_usd
            rec["max_id"] = max(rec["max_id"], call_id)
            self._write_spending(rec)
            return call_id

    def settle_llm(self, call_id: int, *, status: str, cost_usd: float = 0.0, usage: dict | None = None, note: str = "") -> None:
        usage = usage or {}
        with self._tx() as c:
            old = c.execute("SELECT id, day, status, reserved_usd, cost_usd FROM llm_calls WHERE id=?",
                            (call_id,)).fetchone()
            c.execute(
                """UPDATE llm_calls SET status=?, cost_usd=?, input_tokens=?, output_tokens=?,
                   cache_read_tokens=?, cache_write_tokens=?, note=? WHERE id=?""",
                (
                    status,
                    cost_usd,
                    int(usage.get("input_tokens") or 0),
                    int(usage.get("output_tokens") or 0),
                    int(usage.get("cache_read_input_tokens") or 0),
                    int(usage.get("cache_creation_input_tokens") or 0),
                    note[:500],
                    call_id,
                ),
            )
            if old is not None:
                self._settle_spending(c, old, _contribution(status, old["reserved_usd"], cost_usd))

    def _settle_spending(self, c, old, new_amount: float) -> None:
        """Carry a settled call into the spending record. A call from before a restore never lowers it (that
        call may already be counted at its final cost from the time after the backup)."""
        delta = new_amount - _contribution(old["status"], old["reserved_usd"], old["cost_usd"])
        if abs(delta) <= _EPS:
            return
        try:
            rec = self._read_spending()
        except SpendingRecordUnreadable as exc:     # the ledger itself is right; the record is never rebuilt lower
            log.warning("spending record couldn't be read to settle call %s: %s", old["id"], exc.reason)
            return
        if rec is None:
            return
        if old["id"] <= rec["inherited_upto"]:
            delta = max(0.0, delta)
        total_now = float(c.execute(_COMMITTED_SQL).fetchone()[0])
        day_now = float(c.execute(_COMMITTED_SQL + " WHERE day=?", (old["day"],)).fetchone()[0])
        # Never below the ledger; back in step with it when only rounding is left between them.
        rec["total"] = total_now if rec["total"] + delta <= total_now + _SYNC else rec["total"] + delta
        day_rec = rec["days"].get(old["day"], 0.0) + delta
        rec["days"][old["day"]] = day_now if day_rec <= day_now + _SYNC else day_rec
        try:
            self._write_spending(rec)
        except OSError as exc:              # the ledger itself is right; the record just stays higher
            log.warning("spending record couldn't be saved: %s", exc)

    def record_cache_hit(self, *, model: str, product: str | None, step: str | None, purpose: str, cache_key: str) -> None:
        with self._tx() as c:
            c.execute(
                """INSERT INTO llm_calls(ts, day, product, step, purpose, model, cache_key, status, reserved_usd, cost_usd)
                   VALUES(?,?,?,?,?,?,?,?,0,0)""",
                (now_iso(), today(), product, step, purpose, model, cache_key, "cached"),
            )

    def stale_reservations_to_unknown(self) -> int:
        """After a crash, a 'reserved' call may or may not have been charged. Keep its worst case on the books."""
        with self._tx() as c:
            cur = c.execute(
                "UPDATE llm_calls SET status='unknown_charge', note='agent stopped during this call; counted at worst case' "
                "WHERE status='reserved'"
            )
            return cur.rowcount

    def spending_by_model(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT model,
                          COUNT(*) AS calls,
                          SUM(CASE WHEN status='cached' THEN 1 ELSE 0 END) AS cache_hits,
                          SUM(CASE WHEN status IN ('reserved','unknown_charge') THEN reserved_usd ELSE cost_usd END) AS usd,
                          SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens
                   FROM llm_calls GROUP BY model ORDER BY usd DESC"""
            ).fetchall()
        return [dict(r) for r in rows]

    def spending_by_day(self, days: int = 30) -> list[dict]:
        """One row per local day with spending (worst case for calls still open), oldest first."""
        with self._lock:
            rows = self._conn.execute(
                """SELECT day, model,
                          SUM(CASE WHEN status IN ('reserved','unknown_charge') THEN reserved_usd ELSE cost_usd END) AS usd,
                          COUNT(*) AS calls
                   FROM llm_calls GROUP BY day, model ORDER BY day DESC LIMIT ?""", (days * 6,)).fetchall()
        by_day: dict[str, dict] = {}
        for r in rows:
            d = by_day.setdefault(r["day"], {"day": r["day"], "usd": 0.0, "calls": 0, "by_model": {}})
            d["usd"] += r["usd"] or 0
            d["calls"] += r["calls"] or 0
            d["by_model"][r["model"]] = round(r["usd"] or 0, 6)
        out = sorted(by_day.values(), key=lambda d: d["day"])[-days:]
        for d in out:
            d["usd"] = round(d["usd"], 6)
        return out

    def activity_search(self, query: str, limit: int = 200, kinds: tuple[str, ...] = (),
                        product: str | None = None) -> list[dict]:
        """Search the whole activity history (newest first), by words in the text, detail or product name.
        Upper and lower case match in every language. Every filter applies before the row limit."""
        sql = "SELECT * FROM activity WHERE 1=1"
        args: list = []
        for word in _fold(query).split()[:6]:
            sql += (" AND (agent_fold(text) LIKE ? ESCAPE '\\' OR agent_fold(detail) LIKE ? ESCAPE '\\'"
                    " OR agent_fold(product) LIKE ? ESCAPE '\\')")
            pat = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            args += [pat, pat, pat]
        if kinds:
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            args += list(kinds)
        if product:
            sql += " AND product=?"
            args.append(product)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(int(limit))
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def integrity_ok(self) -> bool:
        with self._lock:
            row = self._conn.execute("PRAGMA quick_check").fetchone()
        return bool(row) and row[0] == "ok"

    def backup_to(self, target: Path) -> None:
        """Consistent copy of the ledger, safe while a run is writing (SQLite backup API). The copy is one
        self-contained file (no -wal file of its own) and is checked before this returns."""
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        dest = sqlite3.connect(str(target))
        try:
            with self._lock:
                self._conn.backup(dest)
            dest.execute("PRAGMA journal_mode=DELETE")
            try:
                row = dest.execute("PRAGMA quick_check").fetchone()
            except sqlite3.OperationalError:
                raise                       # disk full, file busy: a problem making the copy, not damage
            except sqlite3.DatabaseError as exc:    # 'database disk image is malformed'
                raise DamagedCopy(f"the copy of the progress database is damaged ({exc})") from exc
        finally:
            dest.close()
        if not row or row[0] != "ok":
            raise DamagedCopy(f"the copy of the progress database is damaged ({row[0] if row else '?'})")

    def spending_by_purpose(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT purpose, model,
                          SUM(CASE WHEN status!='cached' THEN 1 ELSE 0 END) AS calls,
                          SUM(CASE WHEN status='cached' THEN 1 ELSE 0 END) AS cache_hits,
                          SUM(CASE WHEN status IN ('reserved','unknown_charge') THEN reserved_usd ELSE cost_usd END) AS usd,
                          MAX(ts) AS last_ts
                   FROM llm_calls GROUP BY purpose, model ORDER BY last_ts DESC"""
            ).fetchall()
        return [dict(r) for r in rows]

    def spending_by_product(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT COALESCE(product,'-') AS product,
                          SUM(CASE WHEN status IN ('reserved','unknown_charge') THEN reserved_usd ELSE cost_usd END) AS usd,
                          COUNT(*) AS calls
                   FROM llm_calls GROUP BY product ORDER BY usd DESC"""
            ).fetchall()
        return [dict(r) for r in rows]

    # ---------- Amazon outbox (used from phase 4) ----------
    def outbox_add(self, product: str, action: str, payload: dict) -> int:
        with self._tx() as c:
            cur = c.execute(
                "INSERT INTO amazon_outbox(created_at, product, action, payload, status) VALUES(?,?,?,?,?)",
                (now_iso(), product, action, json.dumps(payload, ensure_ascii=False), "planned"),
            )
            return int(cur.lastrowid)

    def outbox_pending_check(self) -> list[dict]:
        """Writes that may have reached Amazon before a restart. Phase 4 checks each with Amazon before anything else."""
        with self._lock:
            rows = self._conn.execute("SELECT * FROM amazon_outbox WHERE status IN ('sending','sent')").fetchall()
        return [dict(r) for r in rows]
