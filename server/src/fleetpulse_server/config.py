"""The central configuration file (D7): reporters, checks, probes, token hashes.

It lives outside the repository. The server refuses to start on a file it cannot
validate, and says every problem at once.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
SELF_REPORTER = "fleetpulse"  # reserved: the server's own checks
PROBE_KINDS = ("http", "tcp", "command")
DEFAULT_RETENTION_DAYS = 90


class ConfigError(Exception):
    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("invalid configuration:\n  - " + "\n  - ".join(problems))


@dataclass(frozen=True)
class Probe:
    kind: str
    every: float
    timeout: float
    params: dict
    runner: str = "server"  # "server" or the id of a prober token


@dataclass(frozen=True)
class Check:
    id: str
    name: str
    description: str
    fresh_for: float
    probe: Probe | None = None


@dataclass(frozen=True)
class Reporter:
    id: str
    name: str
    kind: str  # heartbeat | probe
    group: str
    enabled: bool
    checks: dict[str, Check]


@dataclass(frozen=True)
class Token:
    id: str
    role: str  # reporter | prober | reader
    sha256: str
    reporters: tuple[str, ...] = ()


@dataclass(frozen=True)
class Push:
    key_path: str | None = None
    key_id: str | None = None
    team_id: str | None = None
    topic: str | None = None


@dataclass(frozen=True)
class Config:
    db_path: str
    retention_days: int
    reporters: dict[str, Reporter]
    tokens: tuple[Token, ...]
    push: Push = field(default_factory=Push)


def _num(value, what, problems, *, minimum=1):
    if isinstance(value, bool) or not isinstance(value, int | float) or value < minimum:
        problems.append(f"{what}: must be a number >= {minimum}")
        return None
    return float(value)


def _text(value, what, problems):
    if not isinstance(value, str) or not value.strip():
        problems.append(f"{what}: required, non-empty text")
        return None
    return value.strip()


def parse(data: dict) -> Config:
    problems: list[str] = []
    server = data.get("server", {})
    db_path = server.get("db_path", "fleetpulse.sqlite3")
    retention = server.get("retention_days", DEFAULT_RETENTION_DAYS)
    if not isinstance(db_path, str) or not db_path:
        problems.append("server.db_path: must be text")
    if not isinstance(retention, int) or retention < 1:
        problems.append("server.retention_days: must be a whole number >= 1")

    reporters: dict[str, Reporter] = {}
    for index, raw in enumerate(data.get("reporter", [])):
        rid = raw.get("id")
        where = f"reporter[{index}]" + (f" ({rid})" if isinstance(rid, str) else "")
        if not isinstance(rid, str) or not SLUG.match(rid):
            problems.append(f"{where}: id must be a lowercase slug")
            continue
        if rid == SELF_REPORTER:
            problems.append(f"{where}: id '{SELF_REPORTER}' is reserved for the server")
        if rid in reporters:
            problems.append(f"{where}: duplicate id")
            continue
        name = _text(raw.get("name"), f"{where}.name", problems)
        kind = raw.get("kind")
        if kind not in ("heartbeat", "probe"):
            problems.append(f"{where}.kind: must be 'heartbeat' or 'probe'")
        interval = None
        if kind == "heartbeat":
            interval = _num(raw.get("interval"), f"{where}.interval (seconds between reports)", problems)
        checks: dict[str, Check] = {}
        for cindex, craw in enumerate(raw.get("check", [])):
            cid = craw.get("id")
            cwhere = f"{where}.check[{cindex}]" + (f" ({cid})" if isinstance(cid, str) else "")
            if not isinstance(cid, str) or not SLUG.match(cid):
                problems.append(f"{cwhere}: id must be a lowercase slug")
                continue
            if cid in checks:
                problems.append(f"{cwhere}: duplicate id")
                continue
            cname = _text(craw.get("name"), f"{cwhere}.name", problems)
            desc = _text(craw.get("description"), f"{cwhere}.description (the job it vouches for)", problems)
            probe = None
            period = interval
            if kind == "probe":
                praw = craw.get("probe")
                if not isinstance(praw, dict) or praw.get("kind") not in PROBE_KINDS:
                    problems.append(f"{cwhere}.probe.kind: one of {', '.join(PROBE_KINDS)}")
                else:
                    every = _num(praw.get("every"), f"{cwhere}.probe.every", problems, minimum=5)
                    timeout = _num(praw.get("timeout", 5), f"{cwhere}.probe.timeout", problems)
                    params = {k: v for k, v in praw.items() if k not in ("kind", "every", "timeout", "runner")}
                    _check_probe_params(praw["kind"], params, cwhere, problems)
                    if every and timeout:
                        probe = Probe(praw["kind"], every, timeout, params, str(praw.get("runner", "server")))
                        period = every
            elif "probe" in craw:
                problems.append(f"{cwhere}: only a probe reporter's checks have a probe")
            fresh = craw.get("fresh_for")
            if fresh is None:
                fresh = period * 3 if period else None
            else:
                fresh = _num(fresh, f"{cwhere}.fresh_for", problems)
            if cname and desc and fresh:
                checks[cid] = Check(cid, cname, desc, float(fresh), probe)
        if not checks:
            problems.append(f"{where}: needs at least one check")
        if name and kind in ("heartbeat", "probe"):
            reporters[rid] = Reporter(rid, name, kind, str(raw.get("group", "")), bool(raw.get("enabled", True)), checks)

    if not any(r.enabled for r in reporters.values()):
        problems.append("at least one enabled reporter is required")

    tokens: list[Token] = []
    seen_ids = set()
    for index, raw in enumerate(data.get("token", [])):
        tid = raw.get("id")
        where = f"token[{index}]" + (f" ({tid})" if isinstance(tid, str) else "")
        role = raw.get("role")
        digest = raw.get("sha256", "")
        if not isinstance(tid, str) or not SLUG.match(tid) or tid in seen_ids:
            problems.append(f"{where}: id must be a unique lowercase slug")
            continue
        seen_ids.add(tid)
        if role not in ("reporter", "prober", "reader"):
            problems.append(f"{where}.role: reporter, prober or reader")
        if not isinstance(digest, str) or not HEX64.match(digest):
            problems.append(f"{where}.sha256: the hex SHA-256 of the token (see `fleetpulse-server token`)")
        bound = tuple(raw.get("reporters", ()))
        if role in ("reporter", "prober"):
            if not bound or (role == "reporter" and len(bound) != 1):
                problems.append(f"{where}.reporters: a reporter token names exactly one reporter, a prober token one or more")
            for rid in bound:
                if rid not in reporters:
                    problems.append(f"{where}.reporters: unknown reporter '{rid}'")
        elif bound:
            problems.append(f"{where}: a reader token has no reporters")
        tokens.append(Token(str(tid), str(role), str(digest), bound))

    # a probe that runs elsewhere must name an existing prober token
    prober_ids = {t.id for t in tokens if t.role == "prober"}
    for r in reporters.values():
        for c in r.checks.values():
            if c.probe and c.probe.runner != "server":
                if c.probe.runner not in prober_ids:
                    problems.append(f"reporter {r.id} check {c.id}: runner '{c.probe.runner}' is not a prober token id")
                else:
                    t = next(t for t in tokens if t.id == c.probe.runner)
                    if r.id not in t.reporters:
                        problems.append(f"reporter {r.id} check {c.id}: prober '{t.id}' is not allowed to speak for it")

    praw = data.get("push", {})
    push = Push(praw.get("key_path"), praw.get("key_id"), praw.get("team_id"), praw.get("topic"))
    given = [v for v in (push.key_path, push.key_id, push.team_id, push.topic) if v]
    if given and len(given) != 4:
        problems.append("push: key_path, key_id, team_id and topic are all needed, or none (push off)")

    if problems:
        raise ConfigError(problems)
    return Config(db_path, retention, reporters, tuple(tokens), push)


def _check_probe_params(kind, params, where, problems):
    required = {"http": ("url",), "tcp": ("host", "port"), "command": ("host", "command")}[kind]
    for key in required:
        if key not in params:
            problems.append(f"{where}.probe: {kind} needs '{key}'")


def load(path: str | Path) -> Config:
    try:
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ConfigError([f"{path}: {error}"]) from error
    return parse(data)
