import pytest

from fleetpulse_server.api import digest
from fleetpulse_server.config import parse
from fleetpulse_server.service import Service
from fleetpulse_server.store import Store

READER, MAILER, OTHER, PROBER = "reader-secret", "mailer-secret", "other-secret", "prober-secret"


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


def raw_config(**server):
    return {
        "server": {"db_path": ":memory:", **server},
        "reporter": [
            {"id": "demo-mailer", "name": "Demo mailer", "kind": "heartbeat", "group": "demo", "interval": 60,
             "check": [
                 {"id": "mail-checked", "name": "Mail checked", "description": "mail fetched recently"},
                 {"id": "backup-done", "name": "Backup", "description": "last backup finished", "fresh_for": 3600}]},
            {"id": "demo-other", "name": "Demo other", "kind": "heartbeat", "interval": 60,
             "check": [{"id": "alive", "name": "Alive", "description": "it reports"}]},
            {"id": "demo-sandbox", "name": "Demo sandbox", "kind": "probe",
             "check": [{"id": "reachable", "name": "Reachable", "description": "health endpoint answers",
                        "probe": {"kind": "http", "url": "http://sandbox.invalid/", "every": 30, "runner": "remote"}}]},
        ],
        "token": [
            {"id": "reader", "role": "reader", "sha256": digest(READER)},
            {"id": "mailer", "role": "reporter", "sha256": digest(MAILER), "reporters": ["demo-mailer"]},
            {"id": "other", "role": "reporter", "sha256": digest(OTHER), "reporters": ["demo-other"]},
            {"id": "remote", "role": "prober", "sha256": digest(PROBER), "reporters": ["demo-sandbox"]},
        ],
    }


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def service(clock):
    config = parse(raw_config())
    return Service(config, Store(":memory:"), clock)
