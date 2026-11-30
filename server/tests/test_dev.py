from starlette.testclient import TestClient

from fleetpulse_server.dev import DEV_READER, dev_config, make_dev


def test_dev_mode_serves_made_up_reporters():
    service, app = make_dev(dev_config())
    with TestClient(app) as client:
        view = client.get("/v1/overview", headers={"Authorization": f"Bearer {DEV_READER}"}).json()
    ids = {r["id"] for r in view["reporters"]}
    assert {"demo-mailer", "demo-silent", "demo-sandbox", "fleetpulse"} <= ids
