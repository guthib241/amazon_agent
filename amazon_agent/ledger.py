"""Progress ledger (local SQLite file): step states, AI spending, audit events, and the Amazon outbox.

Everything the agent needs to resume after a restart lives here.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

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


class Ledger:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), timeout=60, isolation_level=None, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=FULL")
        self._conn.executescript(SCHEMA)
        cols = {r[1] for r in self._conn.execute("PRAGMA table_info(runs)")}
        if "heartbeat_at" not in cols:
            self._conn.execute("ALTER TABLE runs ADD COLUMN heartbeat_at TEXT")
        if "pid" not in cols:
            self._conn.execute("ALTER TABLE runs ADD COLUMN pid INTEGER")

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
        beat = row["heartbeat_at"] or row["started_at"]
        try:
            age = (datetime.now().astimezone() - datetime.fromisoformat(beat)).total_seconds()
        except ValueError:
            return None
        return dict(row) if age <= max_age_s else None

    def last_run(self) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None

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
        with self._tx() as c:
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
    def committed_total(self) -> float:
        with self._lock:
            return float(self._conn.execute(_COMMITTED_SQL).fetchone()[0])

    def committed_day(self, day: str | None = None) -> float:
        with self._lock:
            return float(self._conn.execute(_COMMITTED_SQL + " WHERE day=?", (day or today(),)).fetchone()[0])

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
        """Reserve the worst-case cost of a call before sending it. Raises BudgetExceeded if over a limit."""
        day = today()
        with self._tx() as c:
            total = float(c.execute(_COMMITTED_SQL).fetchone()[0])
            daily = float(c.execute(_COMMITTED_SQL + " WHERE day=?", (day,)).fetchone()[0])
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
            return int(cur.lastrowid)

    def settle_llm(self, call_id: int, *, status: str, cost_usd: float = 0.0, usage: dict | None = None, note: str = "") -> None:
        usage = usage or {}
        with self._tx() as c:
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

    def activity_search(self, query: str, limit: int = 200, kinds: tuple[str, ...] = ()) -> list[dict]:
        """Search the whole activity history (newest first), by words in the text or detail."""
        sql = "SELECT * FROM activity WHERE 1=1"
        args: list = []
        for word in (query or "").split()[:6]:
            sql += " AND (text LIKE ? ESCAPE '\\' OR detail LIKE ? ESCAPE '\\' OR product LIKE ? ESCAPE '\\')"
            pat = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            args += [pat, pat, pat]
        if kinds:
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            args += list(kinds)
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
        """Consistent copy of the ledger, safe while a run is writing (SQLite backup API)."""
        import sqlite3

        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        dest = sqlite3.connect(str(target))
        try:
            with self._lock:
                self._conn.backup(dest)
        finally:
            dest.close()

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
