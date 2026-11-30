"""The service: ingest with authorization, the freshness engine, snapshot, history.

All time comes from `clock`, so every boundary is testable with a fake one.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from .config import SELF_REPORTER, Check, Config, Reporter
from .model import REPORTABLE, SEVERITY, effective, iso, worst
from .store import Store

MESSAGE_LIMIT = 200
SELF_FRESH_FOR = 60.0
DAY = 86400.0


class Refused(Exception):
    """A request the server will not act on. `status` is the HTTP status."""

    def __init__(self, status: int, error: str, **extra):
        self.status, self.error, self.extra = status, error, extra
        super().__init__(error)


@dataclass(frozen=True)
class Transition:
    reporter_id: str
    check_id: str
    at: float
    from_level: str | None
    to_level: str
    message: str


def self_reporter(config: Config) -> Reporter:
    def c(cid, name, description):
        return Check(cid, name, description, SELF_FRESH_FOR)

    checks = {
        "store": c("store", "Database accepts writes", "the backend can write its database"),
        "ticker": c("ticker", "Freshness ticker running", "the backend re-evaluates every check on schedule"),
        "unexpected-reports": c("unexpected-reports", "No unexpected reports", "no reporter sent a check that is not declared"),
    }
    # Only what is in use: a self-check nothing reports would be stale forever.
    server_probes = [ch.probe.every for r in config.reporters.values() for ch in r.checks.values()
                     if ch.probe and ch.probe.runner == "server" and r.enabled]
    if server_probes:
        checks["prober"] = Check("prober", "Local prober running", "the backend's own prober finished a cycle recently",
                                 max(SELF_FRESH_FOR, 3 * min(server_probes)))
    if config.push.key_path:
        checks["push"] = c("push", "Push alerts delivered", "the last push alert was accepted by APNs")
    return Reporter(SELF_REPORTER, "fleetpulse", "heartbeat", "fleetpulse", True, checks)


class Service:
    def __init__(self, config: Config, store: Store, clock: Callable[[], float] = time.time,
                 on_transition: Callable[[Transition], None] | None = None):
        self.config, self.store, self.clock = config, store, clock
        self.on_transition = on_transition or (lambda t: None)
        self.reporters: dict[str, Reporter] = dict(config.reporters)
        self.reporters[SELF_REPORTER] = self_reporter(config)
        self._rejected: deque[float] = deque()
        # name -> () -> (level, message): self-checks the ticker reports (e.g. push health)
        self.self_status: dict[str, Callable[[], tuple[str, str]]] = {}
        self.reconcile_all()  # a declared check that never reports is stale from now

    # ---- ingest -------------------------------------------------------

    def ingest(self, reporter_id: str, checks: list[dict], now: float | None = None):
        """Store a reporter's checks. All or nothing: one undeclared id refuses the lot."""
        now = self.clock() if now is None else now
        reporter = self.reporters.get(reporter_id)
        if reporter is None or reporter_id == SELF_REPORTER:
            raise Refused(403, "reporter not allowed")
        clean, unknown = [], []
        for item in checks:
            cid, level = item.get("id"), item.get("level")
            if cid not in reporter.checks:
                unknown.append(str(cid)[:64])
            elif level not in REPORTABLE:
                raise Refused(422, "level must be ok, warning or failing", check=str(cid)[:64])
            else:
                message = item.get("message", "")
                if not isinstance(message, str):
                    raise Refused(422, "message must be text", check=str(cid)[:64])
                clean.append((cid, level, message[:MESSAGE_LIMIT]))
        if unknown:
            self._rejected.append(now)
            raise Refused(422, "undeclared checks", unknown=unknown)
        for cid, level, message in clean:
            self.store.put_report(reporter_id, cid, level, message, now)
            self._reconcile(reporter, reporter.checks[cid], now)

    def report_self(self, check_id: str, level: str, message: str = "", now: float | None = None):
        now = self.clock() if now is None else now
        reporter = self.reporters[SELF_REPORTER]
        self.store.put_report(SELF_REPORTER, check_id, level, message[:MESSAGE_LIMIT], now)
        self._reconcile(reporter, reporter.checks[check_id], now)

    # ---- the engine ---------------------------------------------------

    def _reconcile(self, reporter: Reporter, check: Check, now: float):
        """Bring one check's stored effective level up to `now`; record a transition."""
        self.store.first_seen(reporter.id, check.id, now)
        row = self.store.state(reporter.id, check.id)
        level, reason = effective(row["level_reported"], row["received_at"], check.fresh_for, now)
        if level != row["effective"]:
            since = now
            if level == "stale" and row["received_at"] is not None:
                since = min(now, row["received_at"] + check.fresh_for)
            message = reason or row["message"]
            self.store.set_effective(reporter.id, check.id, level, since, row["effective"], message)
            self.on_transition(Transition(reporter.id, check.id, since, row["effective"], level, message))

    def reconcile_all(self, now: float | None = None):
        now = self.clock() if now is None else now
        for reporter in self.reporters.values():
            if not reporter.enabled:
                continue
            for check in reporter.checks.values():
                self._reconcile(reporter, check, now)

    def tick(self, now: float | None = None):
        """One pass of the ticker: write test, rejected-report check, re-evaluate, prune."""
        now = self.clock() if now is None else now
        try:
            self.store.writable()
            self.report_self("store", "ok", "", now)
        except Exception as error:  # a broken store is a failing check, then stale
            try:
                self.report_self("store", "failing", f"write failed: {type(error).__name__}", now)
            except Exception:
                pass
        while self._rejected and self._rejected[0] < now - 600:
            self._rejected.popleft()
        if self._rejected:
            self.report_self("unexpected-reports", "warning", f"{len(self._rejected)} refused in 10 min", now)
        else:
            self.report_self("unexpected-reports", "ok", "", now)
        self.report_self("ticker", "ok", "", now)
        for name, status in self.self_status.items():
            level, message = status()
            self.report_self(name, level, message, now)
        self.reconcile_all(now)
        self.store.prune(now - self.config.retention_days * DAY)

    # ---- reads ----------------------------------------------------------

    def overview(self, now: float | None = None) -> dict:
        now = self.clock() if now is None else now
        self.reconcile_all(now)
        states = self.store.all_state()
        out, fleet_levels = [], []
        for reporter in self.reporters.values():
            checks = []
            for check in reporter.checks.values():
                row = states.get((reporter.id, check.id))
                reported = row["level_reported"] if row else None
                received = row["received_at"] if row else None
                level, reason = effective(reported, received, check.fresh_for, now)
                checks.append({
                    "id": check.id, "name": check.name, "description": check.description,
                    "level": level, "level_reported": reported,
                    "message": reason or (row["message"] if row else ""),
                    "received_at": iso(received),
                    "fresh_until": iso(received + check.fresh_for) if received is not None else None,
                    "since": iso(row["effective_since"]) if row else iso(now),
                })
            checks.sort(key=lambda c: (-SEVERITY[c["level"]], c["name"]))
            level = worst(c["level"] for c in checks) if reporter.enabled else None
            if reporter.enabled:
                fleet_levels.append(level)
            out.append({"id": reporter.id, "name": reporter.name, "group": reporter.group,
                        "enabled": reporter.enabled, "level": level, "checks": checks})
        out.sort(key=lambda r: (-(SEVERITY[r["level"]] if r["level"] else -1), r["group"], r["name"]))
        return {"server_time": iso(now), "level": worst(fleet_levels), "reporters": out}

    def history(self, reporter_id: str, check_id: str, now: float | None = None) -> dict:
        now = self.clock() if now is None else now
        reporter = self.reporters.get(reporter_id)
        if reporter is None or check_id not in reporter.checks:
            raise Refused(404, "unknown check")
        self.reconcile_all(now)
        start = now - self.config.retention_days * DAY
        transitions = self.store.transitions(reporter_id, check_id, start)
        window = now - 30 * DAY
        return {
            "transitions": [
                {"at": iso(t["at"]), "from": t["from_level"], "to": t["to_level"], "message": t["message"]}
                for t in transitions
            ],
            "up_ratio_30d": self._up_ratio(reporter_id, check_id, window, now),
        }

    def _up_ratio(self, reporter_id, check_id, window_start, now):
        """Share of the last 30 days the effective level was ok. None before any data."""
        row = self.store.state(reporter_id, check_id)
        if row is None:
            return None
        events = self.store.transitions(reporter_id, check_id, window_start)
        level = self.store.level_at(reporter_id, check_id, window_start)
        start = window_start
        if level is None:  # no transition before the window: the level at its start
            start = max(window_start, row["created_at"])
            level = events[0]["from_level"] if events else row["effective"]
        span = now - start
        if span <= 0:
            return None
        ok, cursor = 0.0, start
        for t in events:
            if t["at"] < start:
                continue
            if level == "ok":
                ok += t["at"] - cursor
            cursor, level = t["at"], t["to_level"]
        if level == "ok":
            ok += now - cursor
        return round(ok / span, 4)
