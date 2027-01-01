"""Session storage: one SQLite file, independent of models and interfaces.

Two tables:

- ``sessions``: one row per conversation with everything a list needs (title,
  times, working directory, message count, model), so listing never reads a
  conversation.
- ``entries``: the conversation itself, in order, one row per event: user and
  assistant messages, the model-context messages of each turn (tool calls and
  their results), tool records, routing, subagent records, notices, markers
  (/compact, /clear) and turn ends.

Durability and concurrency: WAL journal with ``synchronous=FULL`` (a committed
write survives a crash or power loss), one short transaction per write, and a
busy timeout so two SILVIA processes can share the file. A session is "owned"
by the process that has it open (pid + process start time). Another process
won't resume it while that owner is alive; once the owner is gone, its
unfinished turn is marked interrupted on the next resume.

Schema changes bump ``SCHEMA_VERSION`` (stored in ``PRAGMA user_version``) and
add a step to ``_MIGRATIONS``. A file from a newer SILVIA is refused, not
rewritten.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1

_SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS sessions (
    id            TEXT PRIMARY KEY,
    title         TEXT NOT NULL DEFAULT '',
    title_set     INTEGER NOT NULL DEFAULT 0,      -- 1: named by the user, not from the first message
    cwd           TEXT NOT NULL,
    created       REAL NOT NULL,
    updated       REAL NOT NULL,
    model_override TEXT,                           -- worker | orchestrator | NULL (routing decides)
    route_mode    TEXT NOT NULL DEFAULT 'auto',
    last_role     TEXT,
    last_model    TEXT,
    messages      INTEGER NOT NULL DEFAULT 0,      -- user + assistant messages
    owner_pid     INTEGER,
    owner_started REAL,
    open_turn     INTEGER                          -- seq of the user entry of an unfinished turn
);
CREATE INDEX IF NOT EXISTS sessions_updated ON sessions(updated DESC);
CREATE TABLE IF NOT EXISTS entries (
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    seq        INTEGER NOT NULL,
    ts         REAL NOT NULL,
    kind       TEXT NOT NULL,
    text       TEXT NOT NULL DEFAULT '',
    data       TEXT,
    PRIMARY KEY (session_id, seq)
) WITHOUT ROWID;
"""

_MIGRATIONS = {1: _SCHEMA_V1}   # version -> script that brings version-1 up to it

ENTRY_KINDS = ("user", "assistant", "message", "text", "route", "tool", "subagent", "notice",
               "turn_end", "marker", "resumed")


class SessionError(RuntimeError):
    pass


class SessionNotFound(SessionError):
    pass


class SessionInUse(SessionError):
    pass


@dataclass
class SessionInfo:
    id: str
    title: str
    cwd: str
    created: float
    updated: float
    model_override: str | None
    route_mode: str
    last_role: str | None
    last_model: str | None
    messages: int
    owner_pid: int | None
    owner_started: float | None
    open_turn: int | None
    title_set: bool = False

    @property
    def short_id(self) -> str:
        return self.id[:8]

    @property
    def display_title(self) -> str:
        return self.title or "(untitled)"

    def owned_by_other(self) -> bool:
        """Open in another SILVIA process that is still running."""
        return (self.owner_pid is not None and not _is_me(self.owner_pid, self.owner_started)
                and _alive(self.owner_pid, self.owner_started))

    @property
    def interrupted(self) -> bool:
        """A turn was left unfinished by a process that is gone."""
        return self.open_turn is not None and not _alive(self.owner_pid, self.owner_started)


@dataclass
class Entry:
    seq: int
    ts: float
    kind: str
    text: str
    data: dict[str, Any]


# ── Process identity (who owns a session) ─────────────────────────────────────

def _my_started() -> float:
    try:
        import psutil
        return psutil.Process(os.getpid()).create_time()
    except Exception:
        return 0.0


_ME = (os.getpid(), _my_started())


def _is_me(pid: int | None, started: float | None) -> bool:
    return pid == _ME[0] and abs((started or 0.0) - _ME[1]) < 1.0


def _alive(pid: int | None, started: float | None) -> bool:
    """Is that process still running (and not a new one that reused the pid)?"""
    if not pid:
        return False
    try:
        import psutil
        p = psutil.Process(pid)
        return not started or abs(p.create_time() - started) < 1.0
    except Exception:
        return False


# ── The store ─────────────────────────────────────────────────────────────────

class SessionStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = self._open()

    def _open(self) -> sqlite3.Connection:
        try:
            db = self._connect()
            try:
                db.execute("PRAGMA quick_check").fetchone()
            except sqlite3.DatabaseError:
                db.close()
                raise
        except sqlite3.DatabaseError as e:
            # A damaged file is set aside, never overwritten.
            aside = self.path.with_name(f"{self.path.name}.damaged-{int(time.time())}")
            log.error("Session store %s is unreadable (%s); moved it to %s", self.path, e, aside)
            for suffix in ("", "-wal", "-shm"):
                p = Path(str(self.path) + suffix)
                if p.exists():
                    p.rename(Path(str(aside) + suffix))
            db = self._connect()
        self._migrate(db)
        return db

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5.0, isolation_level=None,
                             check_same_thread=False)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA busy_timeout=5000")
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA foreign_keys=ON")
        except sqlite3.DatabaseError:
            db.close()
            raise
        return db

    def _migrate(self, db: sqlite3.Connection) -> None:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise SessionError(f"{self.path} was written by a newer SILVIA (schema {version}, "
                               f"this one knows {SCHEMA_VERSION}); not touching it")
        for v in range(version + 1, SCHEMA_VERSION + 1):
            db.execute("BEGIN IMMEDIATE")
            try:
                for stmt in _split(_MIGRATIONS[v]):
                    db.execute(stmt)
                db.execute(f"PRAGMA user_version={v}")
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise

    def _read(self, sql: str, args: Any = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def close(self) -> None:
        try:
            self._db.close()
        except Exception:
            pass

    # ── Transactions ──────────────────────────────────────────────────────────

    def _tx(self):
        store = self

        class _T:
            def __enter__(self):
                store._lock.acquire()
                try:
                    store._db.execute("BEGIN IMMEDIATE")
                except BaseException:
                    store._lock.release()
                    raise
                return store._db

            def __exit__(self, et, e, tb):
                try:
                    store._db.execute("COMMIT" if et is None else "ROLLBACK")
                finally:
                    store._lock.release()
                return False
        return _T()

    # ── Sessions ──────────────────────────────────────────────────────────────

    def create(self, *, cwd: str, model_override: str | None = None, route_mode: str = "auto",
               title: str = "") -> SessionInfo:
        sid = uuid.uuid4().hex
        now = time.time()
        with self._tx() as db:
            db.execute(
                "INSERT INTO sessions (id, title, title_set, cwd, created, updated, model_override,"
                " route_mode, owner_pid, owner_started) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (sid, title, 1 if title else 0, cwd, now, now, model_override, route_mode, *_ME))
        return self.get(sid)

    def get(self, ref: str) -> SessionInfo:
        """By full id or a unique prefix (4+ characters)."""
        ref = (ref or "").strip().lower()
        if len(ref) < 4:
            raise SessionNotFound("give at least 4 characters of the session id")
        rows = self._read("SELECT * FROM sessions WHERE id LIKE ? ESCAPE '\\' LIMIT 3",
                          (_like_prefix(ref),))
        if not rows:
            raise SessionNotFound(f"no session {ref}")
        exact = [r for r in rows if r["id"] == ref]
        if len(rows) > 1 and not exact:
            raise SessionNotFound(f"{ref} matches more than one session; give more of the id")
        return _info(exact[0] if exact else rows[0])

    def list(self, *, limit: int = 50, cwd: str | None = None) -> list[SessionInfo]:
        sql, args = "SELECT * FROM sessions", []
        if cwd:
            sql += " WHERE cwd = ?"
            args.append(cwd)
        sql += " ORDER BY updated DESC LIMIT ?"
        args.append(limit)
        return [_info(r) for r in self._read(sql, args)]

    def most_recent(self, cwd: str | None = None) -> SessionInfo | None:
        rows = self.list(limit=1, cwd=cwd)
        return rows[0] if rows else None

    def search(self, query: str, *, limit: int = 50) -> list[tuple[SessionInfo, str]]:
        """Sessions whose title or messages contain ``query`` (case-insensitive),
        newest first, each with a snippet of the first match."""
        q = (query or "").strip()
        if not q:
            return [(s, "") for s in self.list(limit=limit)]
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        rows = self._read(
            "SELECT s.*, (SELECT e.text FROM entries e WHERE e.session_id = s.id"
            "   AND e.kind IN ('user','assistant') AND e.text LIKE ?1 ESCAPE '\\'"
            "   ORDER BY e.seq LIMIT 1) AS hit"
            " FROM sessions s WHERE s.title LIKE ?1 ESCAPE '\\' OR s.cwd LIKE ?1 ESCAPE '\\'"
            "   OR EXISTS (SELECT 1 FROM entries e WHERE e.session_id = s.id"
            "   AND e.kind IN ('user','assistant') AND e.text LIKE ?1 ESCAPE '\\')"
            " ORDER BY s.updated DESC LIMIT ?2", (like, limit))
        return [(_info(r), _snippet(r["hit"] or "", q)) for r in rows]

    def rename(self, ref: str, title: str) -> SessionInfo:
        s = self.get(ref)
        title = " ".join((title or "").split())[:120]
        if not title:
            raise SessionError("the new title is empty")
        with self._tx() as db:
            db.execute("UPDATE sessions SET title = ?, title_set = 1, updated = ? WHERE id = ?",
                       (title, time.time(), s.id))
        return self.get(s.id)

    def delete(self, ref: str) -> SessionInfo:
        s = self.get(ref)
        if s.owned_by_other():
            raise SessionInUse(f"session {s.short_id} is open in another SILVIA (pid {s.owner_pid})")
        with self._tx() as db:
            db.execute("DELETE FROM entries WHERE session_id = ?", (s.id,))
            db.execute("DELETE FROM sessions WHERE id = ?", (s.id,))
        return s

    def update(self, sid: str, **fields: Any) -> None:
        allowed = {"model_override", "route_mode", "last_role", "last_model", "open_turn"}
        bad = set(fields) - allowed
        if bad:
            raise ValueError(f"not updatable: {sorted(bad)}")
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self._tx() as db:
            db.execute(f"UPDATE sessions SET {cols}, updated = ? WHERE id = ?",
                       (*fields.values(), time.time(), sid))

    # ── Ownership and crash recovery ──────────────────────────────────────────

    def claim(self, ref: str) -> SessionInfo:
        """Open a session in this process. Refused while another live SILVIA
        has it; an unfinished turn left by a process that is gone is closed
        as interrupted (it is not run again)."""
        s = self.get(ref)
        with self._tx() as db:
            row = db.execute("SELECT * FROM sessions WHERE id = ?", (s.id,)).fetchone()
            cur = _info(row)
            if cur.owned_by_other():
                raise SessionInUse(f"session {cur.short_id} is open in another SILVIA "
                                   f"(pid {cur.owner_pid}). Close it there first.")
            if cur.open_turn is not None and not _is_me(cur.owner_pid, cur.owner_started):
                self._append(db, cur.id, "turn_end", "", {
                    "status": "interrupted", "reason": "exited",
                    "detail": "SILVIA exited or the terminal closed before this request finished"})
                db.execute("UPDATE sessions SET open_turn = NULL WHERE id = ?", (cur.id,))
            db.execute("UPDATE sessions SET owner_pid = ?, owner_started = ? WHERE id = ?",
                       (*_ME, cur.id))
        return self.get(s.id)

    def release(self, sid: str) -> None:
        with self._tx() as db:
            db.execute("UPDATE sessions SET owner_pid = NULL, owner_started = NULL"
                       " WHERE id = ? AND owner_pid = ?", (sid, _ME[0]))

    # ── Entries ───────────────────────────────────────────────────────────────

    def append(self, sid: str, kind: str, text: str = "", data: dict[str, Any] | None = None) -> int:
        with self._tx() as db:
            return self._append(db, sid, kind, text, data)

    def _append(self, db: sqlite3.Connection, sid: str, kind: str, text: str,
                data: dict[str, Any] | None) -> int:
        if kind not in ENTRY_KINDS:
            raise ValueError(f"unknown entry kind {kind}")
        seq = db.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM entries WHERE session_id = ?",
                         (sid,)).fetchone()[0]
        now = time.time()
        db.execute("INSERT INTO entries (session_id, seq, ts, kind, text, data) VALUES (?,?,?,?,?,?)",
                   (sid, seq, now, kind, text or "", json.dumps(data, default=str) if data else None))
        counts = 1 if kind in ("user", "assistant") else 0
        db.execute("UPDATE sessions SET updated = ?, messages = messages + ? WHERE id = ?",
                   (now, counts, sid))
        if kind == "user":
            db.execute("UPDATE sessions SET open_turn = ?, title = CASE WHEN title_set = 0 AND title = ''"
                       " THEN ? ELSE title END WHERE id = ?", (seq, auto_title(text), sid))
        elif kind == "turn_end":
            db.execute("UPDATE sessions SET open_turn = NULL WHERE id = ?", (sid,))
        return seq

    def entries(self, sid: str, kinds: Iterable[str] | None = None) -> list[Entry]:
        sql, args = "SELECT seq, ts, kind, text, data FROM entries WHERE session_id = ?", [sid]
        if kinds:
            kinds = list(kinds)
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            args += kinds
        sql += " ORDER BY seq"
        return [Entry(r["seq"], r["ts"], r["kind"], r["text"], json.loads(r["data"]) if r["data"] else {})
                for r in self._read(sql, args)]


# ── Helpers ───────────────────────────────────────────────────────────────────

def _split(script: str) -> list[str]:
    return [s.strip() for s in script.split(";") if s.strip()]


def _like_prefix(ref: str) -> str:
    return ref.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _info(r: sqlite3.Row) -> SessionInfo:
    return SessionInfo(
        id=r["id"], title=r["title"], cwd=r["cwd"], created=r["created"], updated=r["updated"],
        model_override=r["model_override"], route_mode=r["route_mode"], last_role=r["last_role"],
        last_model=r["last_model"], messages=r["messages"], owner_pid=r["owner_pid"],
        owner_started=r["owner_started"], open_turn=r["open_turn"], title_set=bool(r["title_set"]))


def auto_title(text: str, width: int = 60) -> str:
    t = " ".join((text or "").split())
    return t if len(t) <= width else t[: width - 1].rstrip() + "…"


def _snippet(text: str, q: str, width: int = 80) -> str:
    t = " ".join(text.split())
    i = t.lower().find(q.lower())
    if i < 0:
        return t[:width]
    start = max(0, i - width // 3)
    if start:
        space = t.find(" ", start, i)
        start = space + 1 if space != -1 else start     # don't start mid-word
    s = t[start:start + width]
    return ("…" if start else "") + s + ("…" if start + width < len(t) else "")


def age(ts: float, now: float | None = None) -> str:
    """'just now', '5 min ago', '3 h ago', 'yesterday', or a date."""
    d = (now or time.time()) - ts
    if d < 60:
        return "just now"
    if d < 3600:
        return f"{int(d // 60)} min ago"
    if d < 86400:
        return f"{int(d // 3600)} h ago"
    if d < 2 * 86400:
        return "yesterday"
    import datetime
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


_store: SessionStore | None = None


def get_session_store() -> SessionStore:
    """The store at <runtime dir>/sessions.db (re-opened if that path changes)."""
    global _store
    from silvia import config as cfg
    path = Path(cfg.RUNTIME_DIR) / "sessions.db"
    if _store is None or _store.path != path:
        _store = SessionStore(path)
    return _store
