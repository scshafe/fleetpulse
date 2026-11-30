"""APNs alert pushes (docs/design.md D3, section 7).

Policy, in `Dispatcher`: a check turning `failing` or `stale` is pushed once, not
again for 15 minutes; leaving that state is pushed as "recovered"; many changes
at once (a restart, a network cut) are one summary. The text is fixed and never
carries a check's message: pushes pass through Apple.

Transport, in `ApnsClient`: HTTP/2 with an ES256 provider token from the owner's
`.p8` key, read on use. Tests use `FakeApns` and a local HTTP/2 server.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from dataclasses import dataclass

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from .config import Push
from .service import Transition
from .store import Store

log = logging.getLogger("fleetpulse.push")
HOSTS = {"production": "https://api.push.apple.com", "sandbox": "https://api.sandbox.push.apple.com"}
BAD = ("failing", "stale")
QUIET_SECONDS = 900.0
BATCH_WINDOW = 5.0
SUMMARY_ABOVE = 3
TEXT = {
    "failing": "A check is failing",
    "stale": "A check has gone silent",
    "recovered": "A check recovered",
    "summary": "{n} checks changed",
}


@dataclass(frozen=True)
class Result:
    status: int
    reason: str | None = None


def _b64(data: bytes) -> bytes:
    return base64.urlsafe_b64encode(data).rstrip(b"=")


class ProviderToken:
    """ES256 provider token, reused for 50 minutes (Apple accepts 20 to 60)."""

    def __init__(self, push: Push, clock=time.time):
        self.push, self.clock = push, clock
        self._token: str | None = None
        self._issued = 0.0

    def get(self, *, renew: bool = False) -> str:
        now = self.clock()
        if renew or self._token is None or now - self._issued > 3000:
            with open(self.push.key_path, "rb") as handle:  # read on use: placing it later works
                key = serialization.load_pem_private_key(handle.read(), password=None)
            header = _b64(json.dumps({"alg": "ES256", "kid": self.push.key_id}).encode())
            claims = _b64(json.dumps({"iss": self.push.team_id, "iat": int(now)}).encode())
            signing = header + b"." + claims
            r, s = decode_dss_signature(key.sign(signing, ec.ECDSA(hashes.SHA256())))
            self._token = (signing + b"." + _b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))).decode()
            self._issued = now
        return self._token


class FakeApns:
    """Records pushes. Used by dev mode and the tests; `answer` scripts replies."""

    def __init__(self):
        self.sent: list[dict] = []
        self.answer = lambda device, env: Result(200)

    async def send(self, device_token: str, environment: str, payload: dict, collapse_id: str) -> Result:
        self.sent.append({"device": device_token, "environment": environment, "payload": payload, "collapse": collapse_id})
        return self.answer(device_token, environment)


class ApnsClient:
    def __init__(self, push: Push, *, base_url: str | None = None, clock=time.time):
        self.push, self.base_url = push, base_url
        self.token = ProviderToken(push, clock)
        self.clock = clock
        # HTTP/2 only; with a plain-http base_url (a test server) it is prior knowledge.
        self.http = httpx.AsyncClient(http1=False, http2=True, timeout=10)

    async def _post(self, device_token, environment, payload, collapse_id, *, renew=False) -> Result:
        base = self.base_url or HOSTS[environment]
        headers = {
            "authorization": f"bearer {self.token.get(renew=renew)}",
            "apns-topic": self.push.topic, "apns-push-type": "alert", "apns-priority": "10",
            "apns-expiration": str(int(self.clock()) + 3600), "apns-collapse-id": collapse_id[:64],
        }
        response = await self.http.post(f"{base}/3/device/{device_token}", content=json.dumps(payload), headers=headers)
        reason = None
        if response.status_code != 200:
            try:
                reason = response.json().get("reason")
            except ValueError:
                reason = None
        return Result(response.status_code, reason)

    async def send(self, device_token: str, environment: str, payload: dict, collapse_id: str) -> Result:
        try:
            result = await self._post(device_token, environment, payload, collapse_id)
            if result.reason in ("ExpiredProviderToken", "InvalidProviderToken"):
                result = await self._post(device_token, environment, payload, collapse_id, renew=True)
            return result
        except (httpx.HTTPError, OSError) as error:
            return Result(0, type(error).__name__)

    async def close(self):
        await self.http.aclose()


def alert(kind: str, transition: Transition | None = None, n: int = 0, reporter_name: str = "") -> tuple[dict, str]:
    """The alert text is fixed. The only variable part is the reporter's display name (D3);
    never a check's name or message."""
    text = TEXT[kind].format(n=n)
    if transition and reporter_name:
        text = f"{reporter_name}: {text}"
    payload = {"aps": {"alert": {"title": "fleetpulse", "body": text}, "sound": "default"}}
    collapse = "summary"
    if transition:
        payload["reporter"], payload["check"] = transition.reporter_id, transition.check_id
        collapse = f"{transition.reporter_id}.{transition.check_id}"
    return payload, collapse


class Dispatcher:
    def __init__(self, store: Store, client, clock=time.time, *, batch_window=BATCH_WINDOW, quiet=QUIET_SECONDS,
                 names: dict[str, str] | None = None):
        self.store, self.client, self.clock = store, client, clock
        self.names = names or {}  # reporter id -> display name
        self.batch_window, self.quiet = batch_window, quiet
        self.status: tuple[str, str] = ("ok", "")
        self._queue: asyncio.Queue | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    # -- called by the service from any thread ---------------------------
    def submit(self, transition: Transition):
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, transition)

    def health(self) -> tuple[str, str]:
        return self.status

    def bind(self):
        """Attach to the running loop. Called at startup, before any request is served,
        so no transition can arrive while the queue does not exist yet."""
        if self._loop is None:
            self._loop, self._queue = asyncio.get_running_loop(), asyncio.Queue()

    async def run(self):
        self.bind()
        while True:
            batch = [await self._queue.get()]
            await asyncio.sleep(self.batch_window)
            while not self._queue.empty():
                batch.append(self._queue.get_nowait())
            try:
                await self.process(batch)
            except Exception:
                log.exception("push failed")
                self.status = ("failing", "push error")

    def decide(self, batch: list[Transition]) -> list[tuple[str, Transition]]:
        now, out = self.clock(), []
        for t in batch:
            row = self.store.notified(t.reporter_id, t.check_id)
            if t.to_level in BAD:
                if row and now - row["bad_at"] < self.quiet:
                    self.store.set_notified(t.reporter_id, t.check_id, row["bad_at"], True)  # still bad, quiet
                    continue
                self.store.set_notified(t.reporter_id, t.check_id, now, True)
                out.append((t.to_level, t))
            elif row and row["open"]:
                self.store.set_notified(t.reporter_id, t.check_id, row["bad_at"], False)
                out.append(("recovered", t))
        return out

    async def process(self, batch: list[Transition]):
        notes = self.decide(batch)
        if not notes:
            return
        if len(notes) > SUMMARY_ABOVE:
            await self.deliver(*alert("summary", n=len(notes)))
        else:
            for kind, t in notes:
                await self.deliver(*alert(kind, t, reporter_name=self.names.get(t.reporter_id, t.reporter_id)))

    async def deliver(self, payload: dict, collapse: str):
        devices = self.store.devices()
        if not devices:
            self.status = ("warning", "no device registered: alerts cannot be delivered")
            return
        accepted = 0
        last = "no reply"
        for device in devices:
            result = await self.client.send(device["token"], device["environment"], payload, collapse)
            if result.status == 400 and result.reason == "BadDeviceToken":
                # Apple also says this for a token sent to the other environment's host
                other = "production" if device["environment"] == "sandbox" else "sandbox"
                retry = await self.client.send(device["token"], other, payload, collapse)
                if retry.status == 200:
                    self.store.add_device(device["token"], other, self.clock())
                result = retry
            if result.status == 200:
                accepted += 1
            elif result.status == 410:
                self.store.remove_device(token=device["token"])  # Unregistered: forget it
                last = "device unregistered"
            else:
                last = f"APNs {result.status} {result.reason or ''}".strip()
        self.status = ("ok", "") if accepted else ("failing", last)
