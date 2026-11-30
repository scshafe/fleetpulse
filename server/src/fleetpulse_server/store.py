"""SQLite storage: the latest state per check, level transitions, devices."""

from __future__ import annotations

import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS state (
    reporter_id TEXT NOT NULL, check_id TEXT NOT NULL,
    level_reported TEXT, message TEXT NOT NULL DEFAULT '', received_at REAL,
    effective TEXT NOT NULL, effective_since REAL NOT NULL, created_at REAL NOT NULL,
    PRIMARY KEY (reporter_id, check_id));
CREATE TABLE IF NOT EXISTS transitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reporter_id TEXT NOT NULL, check_id TEXT NOT NULL, at REAL NOT NULL,
    from_level TEXT, to_level TEXT NOT NULL, message TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS transitions_check ON transitions (reporter_id, check_id, at);
CREATE TABLE IF NOT EXISTS notified (
    reporter_id TEXT NOT NULL, check_id TEXT NOT NULL, bad_at REAL NOT NULL, open INTEGER NOT NULL,
    PRIMARY KEY (reporter_id, check_id));
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT NOT NULL UNIQUE,
    environment TEXT NOT NULL, created_at REAL NOT NULL);
"""


class Store:
    def __init__(self, path: str):
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            if path != ":memory:":
                self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(SCHEMA)

    def state(self, reporter_id, check_id):
        with self._lock:
            return self._db.execute(
                "SELECT * FROM state WHERE reporter_id=? AND check_id=?", (reporter_id, check_id)
            ).fetchone()

    def all_state(self):
        with self._lock:
            return {(r["reporter_id"], r["check_id"]): r for r in self._db.execute("SELECT * FROM state")}

    def put_report(self, reporter_id, check_id, level, message, now):
        with self._lock:
            self._db.execute(
                """INSERT INTO state (reporter_id, check_id, level_reported, message, received_at, effective, effective_since, created_at)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT (reporter_id, check_id) DO UPDATE SET
                     level_reported=excluded.level_reported, message=excluded.message,
                     received_at=excluded.received_at""",
                (reporter_id, check_id, level, message, now, level, now, now),
            )

    def first_seen(self, reporter_id, check_id, now):
        """Create the row of a declared check that has never reported: stale from now."""
        with self._lock:
            self._db.execute(
                "INSERT OR IGNORE INTO state (reporter_id, check_id, effective, effective_since, created_at) VALUES (?,?,?,?,?)",
                (reporter_id, check_id, "stale", now, now),
            )

    def set_effective(self, reporter_id, check_id, level, since, from_level, message):
        with self._lock:
            self._db.execute("BEGIN")
            try:
                self._db.execute(
                    "UPDATE state SET effective=?, effective_since=? WHERE reporter_id=? AND check_id=?",
                    (level, since, reporter_id, check_id),
                )
                self._db.execute(
                    "INSERT INTO transitions (reporter_id, check_id, at, from_level, to_level, message) VALUES (?,?,?,?,?,?)",
                    (reporter_id, check_id, since, from_level, level, message),
                )
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def transitions(self, reporter_id, check_id, since):
        with self._lock:
            return [
                dict(r)
                for r in self._db.execute(
                    "SELECT at, from_level, to_level, message FROM transitions "
                    "WHERE reporter_id=? AND check_id=? AND at>=? ORDER BY at, id",
                    (reporter_id, check_id, since),
                )
            ]

    def level_at(self, reporter_id, check_id, at):
        """The effective level just before `at` (the last transition before it)."""
        with self._lock:
            row = self._db.execute(
                "SELECT to_level FROM transitions WHERE reporter_id=? AND check_id=? AND at<? ORDER BY at DESC, id DESC LIMIT 1",
                (reporter_id, check_id, at),
            ).fetchone()
            return row["to_level"] if row else None

    def prune(self, before):
        with self._lock:
            self._db.execute("DELETE FROM transitions WHERE at<?", (before,))

    def writable(self) -> bool:
        with self._lock:
            self._db.execute("CREATE TABLE IF NOT EXISTS probe_write (x INTEGER)")
            self._db.execute("INSERT INTO probe_write VALUES (1)")
            self._db.execute("DELETE FROM probe_write")
            return True

    def add_device(self, token, environment, now):
        with self._lock:
            self._db.execute(
                "INSERT INTO devices (token, environment, created_at) VALUES (?,?,?) "
                "ON CONFLICT (token) DO UPDATE SET environment=excluded.environment",
                (token, environment, now),
            )
            return self._db.execute("SELECT id FROM devices WHERE token=?", (token,)).fetchone()["id"]

    def remove_device(self, device_id=None, token=None):
        with self._lock:
            if device_id is not None:
                cur = self._db.execute("DELETE FROM devices WHERE id=?", (device_id,))
            else:
                cur = self._db.execute("DELETE FROM devices WHERE token=?", (token,))
            return cur.rowcount > 0

    def devices(self):
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT id, token, environment FROM devices ORDER BY id")]

    def notified(self, reporter_id, check_id):
        with self._lock:
            return self._db.execute(
                "SELECT bad_at, open FROM notified WHERE reporter_id=? AND check_id=?", (reporter_id, check_id)
            ).fetchone()

    def set_notified(self, reporter_id, check_id, bad_at, is_open):
        with self._lock:
            self._db.execute(
                "INSERT INTO notified (reporter_id, check_id, bad_at, open) VALUES (?,?,?,?) "
                "ON CONFLICT (reporter_id, check_id) DO UPDATE SET bad_at=excluded.bad_at, open=excluded.open",
                (reporter_id, check_id, bad_at, int(is_open)),
            )

    def close(self):
        with self._lock:
            self._db.close()
