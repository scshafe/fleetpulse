"""Probes (docs/design.md 5.2): ask a target from outside and decide the level.

The level comes from the rule here, never from text the target wrote. Messages
are fixed strings plus at most one number. A target that hangs, floods or
returns garbage is a `failing` result, never a problem for the prober.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx

from .config import Probe

log = logging.getLogger("fleetpulse.probe")
MAX_BODY = 4096


@dataclass(frozen=True)
class Scheduled:
    reporter: str
    check: str
    probe: Probe


async def _read_capped(response: httpx.Response) -> bytes:
    body = b""
    async for chunk in response.aiter_bytes():
        body += chunk
        if len(body) >= MAX_BODY:
            break
    return body[:MAX_BODY]


async def _http(probe: Probe, client: httpx.AsyncClient | None):
    own = client is None
    client = client or httpx.AsyncClient(timeout=probe.timeout, follow_redirects=False)
    started = time.monotonic()
    try:
        async with client.stream("GET", probe.params["url"], timeout=probe.timeout) as response:
            body = await _read_capped(response)
            status = response.status_code
    except (httpx.HTTPError, OSError):
        return "failing", "no answer"
    finally:
        if own:
            await client.aclose()
    ms = round((time.monotonic() - started) * 1000)
    if status != int(probe.params.get("expect_status", 200)):
        return "failing", f"unexpected status {status}"
    rule = probe.params.get("json")
    if rule:
        try:
            value = json.loads(body).get(rule["key"])
        except (ValueError, AttributeError):
            return "failing", "unexpected value"
        if value != rule.get("equals"):
            return "failing", "unexpected value"
    if "warn_ms" in probe.params and ms > float(probe.params["warn_ms"]):
        return "warning", f"slow: {ms} ms"
    return "ok", f"ok, {ms} ms"


async def _tcp(probe: Probe):
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(probe.params["host"], int(probe.params["port"])), probe.timeout
        )
    except (TimeoutError, OSError):
        return "failing", "no answer"
    writer.close()
    return "ok", "ok"


async def run_ssh(argv: list[str], timeout: float) -> tuple[int, bytes]:
    """Run an argv (never a shell string); output capped. The seam tests replace."""
    process = await asyncio.create_subprocess_exec(
        *argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
    )
    try:
        out = await asyncio.wait_for(process.stdout.read(MAX_BODY), timeout)
    except TimeoutError:
        process.kill()
        raise
    finally:
        if process.returncode is None:
            process.kill()
    return await process.wait(), out


async def _command(probe: Probe, runner):
    p = probe.params
    target = f"{p['user']}@{p['host']}" if p.get("user") else p["host"]
    argv = ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={max(1, int(probe.timeout))}",
            "-o", "StrictHostKeyChecking=yes", "-o", "ClearAllForwardings=yes"]
    if p.get("key_path"):
        argv += ["-i", str(p["key_path"]), "-o", "IdentitiesOnly=yes"]
    argv += [target, str(p["command"])]
    try:
        code, out = await runner(argv, probe.timeout)
    except (TimeoutError, OSError):
        return "failing", "no answer"
    if code == 255:  # ssh itself failed: unreachable, refused, host key
        return "failing", "no answer"
    if code != 0:
        return "failing", f"exit code {code}"
    first = out.decode("utf-8", "replace").strip().splitlines()[:1]
    if first and ("warn_above" in p or "fail_above" in p):
        try:
            value = float(first[0])
        except ValueError:
            return "failing", "unexpected value"
        if "fail_above" in p and value > float(p["fail_above"]):
            return "failing", f"value {value:g}"
        if "warn_above" in p and value > float(p["warn_above"]):
            return "warning", f"value {value:g}"
    return "ok", "ok"


async def run_probe(probe: Probe, *, client: httpx.AsyncClient | None = None, runner=run_ssh) -> tuple[str, str]:
    """(level, message). Never raises: a probe that cannot run is `failing`."""
    try:
        if probe.kind == "http":
            return await _http(probe, client)
        if probe.kind == "tcp":
            return await _tcp(probe)
        if probe.kind == "command":
            return await _command(probe, runner)
    except Exception:  # a bug or a surprise must not stop the loop
        log.exception("probe crashed")
    return "failing", "probe error"


class ProbeLoop:
    """One task per probe. `submit(reporter, check, level, message)` delivers a result:
    straight into ingest in the server, over HTTP in the remote prober."""

    def __init__(self, probes: list[Scheduled], submit: Callable[[str, str, str, str], Awaitable[None]],
                 on_cycle: Callable[[], None] | None = None, run=run_probe):
        self.probes, self.submit, self.on_cycle, self.run = probes, submit, on_cycle, run

    def start(self) -> list[asyncio.Task]:
        return [asyncio.create_task(self._loop(sp, index * 0.25)) for index, sp in enumerate(self.probes)]

    async def cycle(self, sp: Scheduled):
        try:
            level, message = await asyncio.wait_for(self.run(sp.probe), sp.probe.timeout + 5)
        except Exception:
            level, message = "failing", "probe error"
        try:
            await self.submit(sp.reporter, sp.check, level, message)
        except Exception:
            log.warning("could not deliver %s/%s", sp.reporter, sp.check)  # silence is noticed by the backend
            return
        if self.on_cycle:
            self.on_cycle()

    async def _loop(self, sp: Scheduled, stagger: float):
        await asyncio.sleep(stagger)
        while True:
            started = time.monotonic()
            await self.cycle(sp)
            await asyncio.sleep(max(0.0, sp.probe.every - (time.monotonic() - started)))
