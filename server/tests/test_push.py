import asyncio
import base64
import json

import h2.config
import h2.connection
import h2.events
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from fleetpulse_server.config import Push
from fleetpulse_server.push import ApnsClient, Dispatcher, FakeApns, Result
from fleetpulse_server.service import Transition
from fleetpulse_server.store import Store


class Now:
    t = 10_000.0

    def __call__(self):
        return self.t


def T(check="c1", to="failing", frm="ok", reporter="demo-a"):
    return Transition(reporter, check, 0.0, frm, to, "msg")


@pytest.fixture
def parts():
    store, fake, now = Store(":memory:"), FakeApns(), Now()
    store.add_device("d" * 64, "sandbox", 0)
    return store, fake, now, Dispatcher(store, fake, now, batch_window=0, names={"demo-a": "Demo Mailer"})


async def test_a_failing_check_is_pushed_with_fixed_text_never_its_message(parts):
    store, fake, now, d = parts
    await d.process([T()])
    assert len(fake.sent) == 1
    payload = fake.sent[0]["payload"]
    assert payload["aps"]["alert"]["body"] == "Demo Mailer: A check is failing"
    assert "msg" not in json.dumps(payload) and payload["check"] == "c1"
    assert "c1" not in json.dumps(payload["aps"])  # the check's name stays out of the text
    assert fake.sent[0]["collapse"] == "demo-a.c1"
    assert d.health() == ("ok", "")


async def test_stale_is_pushed_but_warning_and_ok_are_not(parts):
    _, fake, _, d = parts
    await d.process([T(to="warning"), T(check="c2", to="ok", frm="stale")])
    assert fake.sent == []
    await d.process([T(check="c3", to="stale")])
    assert fake.sent[0]["payload"]["aps"]["alert"]["body"] == "Demo Mailer: A check has gone silent"


async def test_the_same_check_is_not_pushed_again_within_15_minutes(parts):
    _, fake, now, d = parts
    await d.process([T()])
    await d.process([T(to="stale", frm="failing")])  # still bad, different kind: quiet
    assert len(fake.sent) == 1
    now.t += 901
    await d.process([T(to="failing", frm="stale")])
    assert len(fake.sent) == 2


async def test_recovery_is_pushed_once_and_only_after_a_push(parts):
    _, fake, _, d = parts
    await d.process([T(check="never-pushed", to="ok", frm="failing")])
    assert fake.sent == []
    await d.process([T()])
    await d.process([T(to="ok", frm="failing")])
    await d.process([T(to="ok", frm="failing")])
    kinds = [s["payload"]["aps"]["alert"]["body"] for s in fake.sent]
    assert kinds == ["Demo Mailer: A check is failing", "Demo Mailer: A check recovered"]


async def test_flapping_inside_the_quiet_period_still_gets_its_recovery(parts):
    _, fake, now, d = parts
    await d.process([T()])
    await d.process([T(to="ok", frm="failing")])      # recovered
    now.t += 60
    await d.process([T()])                            # bad again, quiet: no push
    await d.process([T(to="ok", frm="failing")])      # but its recovery is pushed
    kinds = [s["payload"]["aps"]["alert"]["body"] for s in fake.sent]
    assert kinds == ["Demo Mailer: A check is failing", "Demo Mailer: A check recovered", "Demo Mailer: A check recovered"]


async def test_many_changes_at_once_are_one_summary(parts):
    _, fake, _, d = parts
    await d.process([T(check=f"c{i}", to="stale") for i in range(6)])
    assert len(fake.sent) == 1
    assert fake.sent[0]["payload"]["aps"]["alert"]["body"] == "6 checks changed"
    assert "check" not in fake.sent[0]["payload"]


async def test_a_reporter_without_a_name_is_shown_by_its_id(parts):
    store, fake, now, _ = parts
    d = Dispatcher(store, fake, now, batch_window=0)
    await d.process([T(reporter="demo-x")])
    assert fake.sent[0]["payload"]["aps"]["alert"]["body"] == "demo-x: A check is failing"


async def test_no_device_registered_is_a_warning_not_silence():
    store = Store(":memory:")
    d = Dispatcher(store, FakeApns(), Now(), batch_window=0)
    await d.process([T()])
    assert d.health()[0] == "warning" and "no device" in d.health()[1]


async def test_apns_failures_are_visible_and_unregistered_devices_are_forgotten(parts):
    store, fake, _, d = parts
    fake.answer = lambda device, env: Result(503, "ServiceUnavailable")
    await d.process([T()])
    assert d.health() == ("failing", "APNs 503 ServiceUnavailable")
    fake.answer = lambda device, env: Result(410, "Unregistered")
    await d.process([T(check="c2")])
    assert store.devices() == []


async def test_bad_device_token_is_retried_on_the_other_environment(parts):
    store, fake, _, d = parts
    fake.answer = lambda device, env: Result(200) if env == "production" else Result(400, "BadDeviceToken")
    await d.process([T()])
    assert [s["environment"] for s in fake.sent] == ["sandbox", "production"]
    assert store.devices()[0]["environment"] == "production" and d.health() == ("ok", "")


async def test_run_batches_transitions_from_other_threads():
    store, fake = Store(":memory:"), FakeApns()
    store.add_device("d" * 64, "sandbox", 0)
    d = Dispatcher(store, fake, Now(), batch_window=0.05)
    task = asyncio.create_task(d.run())
    await asyncio.sleep(0.01)
    await asyncio.to_thread(d.submit, T(check="a"))
    await asyncio.to_thread(d.submit, T(check="b"))
    await asyncio.sleep(0.3)
    task.cancel()
    assert len(fake.sent) == 2


# ---- the real HTTP/2 client against a local HTTP/2 server -------------------

class H2Server:
    """A cleartext HTTP/2 (prior knowledge) stand-in for APNs; records requests."""

    def __init__(self):
        self.requests, self.reply = [], (200, {})

    async def handle(self, reader, writer):
        conn = h2.connection.H2Connection(config=h2.config.H2Configuration(client_side=False))
        conn.initiate_connection()
        writer.write(conn.data_to_send())
        streams = {}
        while data := await reader.read(65535):
            for event in conn.receive_data(data):
                if isinstance(event, h2.events.RequestReceived):
                    streams[event.stream_id] = {"headers": {k.decode(): v.decode() for k, v in event.headers}, "body": b""}
                elif isinstance(event, h2.events.DataReceived):
                    streams[event.stream_id]["body"] += event.data
                    conn.acknowledge_received_data(len(event.data), event.stream_id)
                elif isinstance(event, h2.events.StreamEnded):
                    request = streams.pop(event.stream_id)
                    self.requests.append(request)
                    status, body = self.reply
                    raw = json.dumps(body).encode() if body else b""
                    conn.send_headers(event.stream_id, [(":status", str(status)), ("content-length", str(len(raw)))])
                    conn.send_data(event.stream_id, raw, end_stream=True)
            writer.write(conn.data_to_send())
            await writer.drain()
        writer.close()


@pytest.fixture
async def h2server():
    server = H2Server()
    listener = await asyncio.start_server(server.handle, "127.0.0.1", 0)
    server.url = f"http://127.0.0.1:{listener.sockets[0].getsockname()[1]}"
    yield server
    listener.close()
    await listener.wait_closed()


@pytest.fixture
def key(tmp_path):
    private = ec.generate_private_key(ec.SECP256R1())
    path = tmp_path / "key.p8"
    path.write_bytes(private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return private, str(path)


def b64d(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


async def test_the_real_client_sends_what_apns_expects(h2server, key):
    private, path = key
    now = Now()
    client = ApnsClient(Push(path, "KEYID12345", "TEAMID1234", "com.example.fleetpulse"), base_url=h2server.url, clock=now)
    result = await client.send("ab" * 32, "sandbox", {"aps": {"alert": "x"}}, "demo-a.c1")
    await client.close()
    assert result == Result(200, None)
    request = h2server.requests[0]
    h = request["headers"]
    assert h[":path"] == "/3/device/" + "ab" * 32 and h[":method"] == "POST"
    assert h["apns-topic"] == "com.example.fleetpulse" and h["apns-push-type"] == "alert"
    assert h["apns-priority"] == "10" and h["apns-collapse-id"] == "demo-a.c1"
    assert int(h["apns-expiration"]) == int(now.t) + 3600
    assert json.loads(request["body"]) == {"aps": {"alert": "x"}}
    header, claims, signature = h["authorization"].removeprefix("bearer ").split(".")
    assert json.loads(b64d(header)) == {"alg": "ES256", "kid": "KEYID12345"}
    assert json.loads(b64d(claims)) == {"iss": "TEAMID1234", "iat": int(now.t)}
    raw = b64d(signature)
    assert len(raw) == 64
    private.public_key().verify(  # a real ES256 signature, not just a plausible string
        encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
        f"{header}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))


async def test_the_real_client_reports_apns_reasons_and_renews_a_refused_token(h2server, key):
    _, path = key
    client = ApnsClient(Push(path, "K", "T", "com.example.fleetpulse"), base_url=h2server.url)
    h2server.reply = (410, {"reason": "Unregistered"})
    assert await client.send("ab" * 32, "production", {}, "c") == Result(410, "Unregistered")
    h2server.reply = (403, {"reason": "ExpiredProviderToken"})
    result = await client.send("ab" * 32, "production", {}, "c")
    await client.close()
    assert result.reason == "ExpiredProviderToken"
    assert len(h2server.requests) == 3  # the refused token was renewed and tried once more


async def test_an_unreachable_apns_is_a_result_not_an_exception(key):
    _, path = key
    client = ApnsClient(Push(path, "K", "T", "t"), base_url="http://127.0.0.1:9")
    result = await client.send("ab" * 32, "sandbox", {}, "c")
    await client.close()
    assert result.status == 0
