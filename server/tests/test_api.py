import json

import pytest
from starlette.testclient import TestClient

from conftest import MAILER, OTHER, PROBER, READER
from fleetpulse_server.api import build_app

BODY = {"checks": [{"id": "mail-checked", "level": "ok", "message": "fine"}]}


@pytest.fixture
def client(service):
    with TestClient(build_app(service, tick=False)) as client:
        yield client


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def put(client, token, body=BODY):
    return client.put("/v1/report", content=json.dumps(body), headers=auth(token) if token else {})


def test_report_requires_a_valid_token(client):
    assert put(client, None).status_code == 401
    assert put(client, "wrong").status_code == 401
    assert put(client, READER).status_code == 403  # a reader cannot write
    assert put(client, MAILER).status_code == 204


def test_a_reporter_cannot_speak_for_another(client):
    # the other reporter's token with the mailer's check id: refused, nothing stored
    assert put(client, OTHER).status_code == 422
    assert put(client, OTHER, {"reporter": "demo-mailer", **BODY}).status_code == 403
    view = client.get("/v1/overview", headers=auth(READER)).json()
    mail = next(r for r in view["reporters"] if r["id"] == "demo-mailer")["checks"]
    assert all(c["level"] == "stale" for c in mail)


def test_a_prober_names_only_its_own_reporters(client):
    body = {"reporter": "demo-sandbox", "checks": [{"id": "reachable", "level": "ok"}]}
    assert put(client, PROBER, body).status_code == 204
    assert put(client, PROBER, {**body, "reporter": "demo-mailer"}).status_code == 403
    assert put(client, PROBER, {"checks": body["checks"]}).status_code == 403  # no reporter named


def test_bad_bodies(client):
    assert client.put("/v1/report", content=b"not json", headers=auth(MAILER)).status_code == 400
    assert client.put("/v1/report", content=b'{"checks": 3}', headers=auth(MAILER)).status_code == 400
    assert client.put("/v1/report", content=b"x" * 70000, headers=auth(MAILER)).status_code == 413
    bad = {"checks": [{"id": "mail-checked", "level": "stale"}]}
    assert put(client, MAILER, bad).status_code == 422


def test_overview_needs_a_reader_token_and_matches_the_contract(client):
    assert client.get("/v1/overview").status_code == 401
    assert client.get("/v1/overview", headers=auth(MAILER)).status_code == 403
    put(client, MAILER)
    response = client.get("/v1/overview", headers=auth(READER))
    assert response.headers["cache-control"] == "no-store"
    view = response.json()
    assert set(view) == {"server_time", "level", "reporters"}
    mail = next(r for r in view["reporters"] if r["id"] == "demo-mailer")["checks"]
    check = next(c for c in mail if c["id"] == "mail-checked")
    assert set(check) == {"id", "name", "description", "level", "level_reported", "message",
                          "received_at", "fresh_until", "since"}
    assert check["level"] == "ok" and check["fresh_until"].endswith("Z")


def test_history_endpoint(client):
    put(client, MAILER)
    body = client.get("/v1/checks/demo-mailer/mail-checked/history", headers=auth(READER)).json()
    assert body["transitions"][0]["to"] == "ok"
    assert client.get("/v1/checks/demo-mailer/zzz/history", headers=auth(READER)).status_code == 404


def test_healthz_is_open_and_says_nothing_about_the_fleet(client):
    response = client.get("/healthz")
    assert response.status_code == 200 and response.json() == {"ok": True}


def test_devices(client):
    token = "a" * 64
    added = client.post("/v1/devices", json={"token": token, "environment": "sandbox"}, headers=auth(READER))
    again = client.post("/v1/devices", json={"token": token, "environment": "production"}, headers=auth(READER))
    assert added.status_code == 200 and again.json() == added.json()
    assert client.post("/v1/devices", json={"token": token, "environment": "x"}, headers=auth(READER)).status_code == 400
    assert client.post("/v1/devices", json={"token": token, "environment": "sandbox"}, headers=auth(MAILER)).status_code == 403
    assert client.delete(f"/v1/devices/{added.json()['id']}", headers=auth(READER)).status_code == 204
    assert client.delete("/v1/devices/999", headers=auth(READER)).status_code == 404
