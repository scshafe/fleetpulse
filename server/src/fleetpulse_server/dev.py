"""Dev mode: made-up reporters, fixed tokens, a feeder that reports for them.

Fixtures for the app's tests and the first look at the interface. The tokens
are public on purpose and the mode refuses to run with a real database path.
"""

from __future__ import annotations

import asyncio

from .api import build_app, digest
from .push import FakeApns
from .runtime import build
from .config import Config, parse

DEV_READER = "dev-reader-token"
DEV_FEEDER = "dev-feeder-token"


def dev_config() -> Config:
    return parse({
        "server": {"db_path": ":memory:"},
        "reporter": [
            {"id": "demo-mailer", "name": "Demo mailer", "kind": "heartbeat", "group": "demo", "interval": 10,
             "check": [
                 {"id": "mail-checked", "name": "Mail checked in the last hour",
                  "description": "the mailer fetched mail recently"},
                 {"id": "backup-done", "name": "Last backup finished",
                  "description": "the nightly backup completed", "fresh_for": 3600}]},
            {"id": "demo-site", "name": "Demo site", "kind": "heartbeat", "group": "demo", "interval": 10,
             "check": [{"id": "answers", "name": "Site answers", "description": "the site returns 200"}]},
            {"id": "demo-silent", "name": "Demo silent reporter", "kind": "heartbeat", "group": "demo", "interval": 10,
             "check": [{"id": "alive", "name": "Reports at all", "description": "it said something"}]},
            {"id": "demo-sandbox", "name": "Demo sandbox", "kind": "probe", "group": "sandbox",
             "check": [{"id": "reachable", "name": "Answers from outside", "description": "its health endpoint answers",
                        "probe": {"kind": "http", "url": "http://probe.invalid/", "every": 30}}]},
        ],
        "token": [
            {"id": "dev-reader", "role": "reader", "sha256": digest(DEV_READER)},
            {"id": "dev-feeder", "role": "prober", "sha256": digest(DEV_FEEDER),
             "reporters": ["demo-mailer", "demo-site"]},
        ],
    })


async def _fake_probe(probe):
    return "ok", "ok, 12 ms"


def make_dev(config: Config):

    async def feed():
        async def loop():
            n = 0
            while True:
                n += 1
                service.ingest("demo-mailer", [
                    {"id": "mail-checked", "level": "ok", "message": "checked 4 min ago"},
                    {"id": "backup-done", "level": "warning", "message": "last run took 3x longer"}])
                service.ingest("demo-site", [
                    {"id": "answers", "level": "failing" if (n // 6) % 2 else "ok", "message": "HTTP 200" if (n // 6) % 2 == 0 else "HTTP 503"}])
                await asyncio.sleep(10)
        return [asyncio.create_task(loop())]

    service, app, _ = build(config, apns=FakeApns(), probe_run=_fake_probe, extra_tasks=feed)
    return service, app
