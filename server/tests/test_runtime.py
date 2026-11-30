import asyncio
import json

import httpx
import pytest
from starlette.testclient import TestClient

from conftest import PROBER, READER, MAILER, raw_config
from fleetpulse_server.config import parse
from fleetpulse_server.prober import RemoteProber
from fleetpulse_server.push import Dispatcher, FakeApns
from fleetpulse_server.runtime import build


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_probes_endpoint_gives_a_prober_only_its_own_probes():
    service, app, _ = build(parse(raw_config()), tick=False)
    with TestClient(app) as client:
        mine = client.get("/v1/probes", headers=auth(PROBER)).json()["probes"]
        assert [(p["reporter"], p["check"], p["kind"], p["every"]) for p in mine] == [("demo-sandbox", "reachable", "http", 30.0)]
        assert client.get("/v1/probes", headers=auth(READER)).status_code == 403
        assert client.get("/v1/probes", headers=auth(MAILER)).status_code == 403
        assert client.get("/v1/probes").status_code == 401


async def test_remote_prober_reports_over_http_and_its_silence_is_stale():
    service, app, _ = build(parse(raw_config()), tick=False)

    async def run(probe):
        return "failing", "no answer"

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://backend") as client:
        prober = RemoteProber(client, PROBER, run=run)
        await prober.refresh()
        await asyncio.sleep(0.2)
        await prober.stop()
    view = service.overview()
    sandbox = next(r for r in view["reporters"] if r["id"] == "demo-sandbox")["checks"][0]
    assert (sandbox["level"], sandbox["message"]) == ("failing", "no answer")
    # nothing more arrives: the backend, not the prober, notices
    later = service.overview(service.clock() + 91)
    assert next(r for r in later["reporters"] if r["id"] == "demo-sandbox")["checks"][0]["level"] == "stale"


async def test_a_remote_prober_keeps_working_when_the_assignment_fetch_fails():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(200, json={"probes": []})
        raise httpx.ConnectError("down")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://b") as client:
        prober = RemoteProber(client, "t")
        await prober.refresh()
        await prober.refresh()  # fails: keeps what runs, does not raise
        await prober.stop()


async def test_a_check_turning_failing_reaches_the_fake_apns_end_to_end():
    fake = FakeApns()
    service, app, dispatcher = build(parse(raw_config()), apns=fake, tick=False)
    dispatcher.batch_window = 0.05
    service.store.add_device("d" * 64, "sandbox", 0)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://b") as client:
        async with app.router.lifespan_context(app):
            body = {"checks": [{"id": "mail-checked", "level": "failing", "message": "secret details"}]}
            response = await client.put("/v1/report", content=json.dumps(body), headers=auth(MAILER))
            assert response.status_code == 204
            await asyncio.sleep(0.4)
    assert [s["payload"]["check"] for s in fake.sent] == ["mail-checked"]
    assert "secret details" not in json.dumps(fake.sent)


def test_push_is_a_self_check_only_when_configured():
    data = raw_config()
    data["push"] = {"key_path": "/nonexistent", "key_id": "K", "team_id": "T", "topic": "t"}
    service, _, dispatcher = build(parse(data), apns=FakeApns(), tick=False)
    assert "push" in service.reporters["fleetpulse"].checks and dispatcher is not None
    plain, _, none = build(parse(raw_config()), tick=False)
    assert "push" not in plain.reporters["fleetpulse"].checks and none is None


def test_a_half_configured_push_section_refuses_to_start():
    from fleetpulse_server.config import ConfigError
    data = raw_config()
    data["push"] = {"key_id": "K"}
    with pytest.raises(ConfigError, match="push"):
        parse(data)
