"""The HTTP interface (docs/design.md section 8)."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import logging

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .config import Config, Token
from .service import Refused, Service

log = logging.getLogger("fleetpulse")
BODY_LIMIT = 64 * 1024
TICK_SECONDS = 15


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Auth:
    """Bearer tokens, stored as hashes; compared in constant time."""

    def __init__(self, tokens: tuple[Token, ...]):
        self.tokens = tokens

    def who(self, request: Request) -> Token | None:
        header = request.headers.get("authorization", "")
        if not header.lower().startswith("bearer "):
            return None
        wanted = digest(header[7:].strip())
        found = None
        for token in self.tokens:  # no early exit: same work for every guess
            if hmac.compare_digest(token.sha256, wanted):
                found = token
        return found


def build_app(service: Service, *, tick: bool = True, extra_startup=None) -> Starlette:
    auth = Auth(service.config.tokens)

    def error(status, message, **extra):
        return JSONResponse({"error": message, **extra}, status_code=status)

    async def healthz(request):
        try:
            service.store.writable()
        except Exception:
            return JSONResponse({"ok": False}, status_code=503)
        return JSONResponse({"ok": True})

    async def report(request: Request):
        token = auth.who(request)
        if token is None:
            return error(401, "unauthorized")
        if token.role not in ("reporter", "prober"):
            return error(403, "this token cannot write")
        raw = await request.body()
        if len(raw) > BODY_LIMIT:
            return error(413, "body too large")
        try:
            body = json.loads(raw)
            checks = body["checks"]
            if not isinstance(body, dict) or not isinstance(checks, list) or not all(isinstance(c, dict) for c in checks):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return error(400, "body must be {\"checks\": [{id, level, message}]}")
        named = body.get("reporter")
        if token.role == "reporter":
            reporter_id = token.reporters[0]
            if named not in (None, reporter_id):
                return error(403, "token is bound to another reporter")
        else:
            reporter_id = named
            if reporter_id not in token.reporters:
                return error(403, "prober may not speak for that reporter")
        try:
            service.ingest(reporter_id, checks)
        except Refused as refused:
            return error(refused.status, refused.error, **refused.extra)
        return Response(status_code=204)

    def reader(request):
        token = auth.who(request)
        if token is None:
            return None, error(401, "unauthorized")
        if token.role != "reader":
            return None, error(403, "this token cannot read")
        return token, None

    async def overview(request):
        _, denied = reader(request)
        if denied:
            return denied
        return JSONResponse(service.overview(), headers={"Cache-Control": "no-store"})

    async def history(request):
        _, denied = reader(request)
        if denied:
            return denied
        try:
            return JSONResponse(service.history(request.path_params["reporter"], request.path_params["check"]))
        except Refused as refused:
            return error(refused.status, refused.error)

    async def probes(request):
        token = auth.who(request)
        if token is None:
            return error(401, "unauthorized")
        if token.role != "prober":
            return error(403, "this token cannot fetch probes")
        mine = [
            {"reporter": r.id, "check": c.id, "kind": c.probe.kind, "every": c.probe.every,
             "timeout": c.probe.timeout, "params": c.probe.params}
            for r in service.config.reporters.values() if r.enabled
            for c in r.checks.values() if c.probe and c.probe.runner == token.id
        ]
        return JSONResponse({"probes": mine})

    async def devices_add(request):
        _, denied = reader(request)
        if denied:
            return denied
        try:
            body = json.loads(await request.body())
            token, environment = body["token"], body["environment"]
            if environment not in ("sandbox", "production") or not isinstance(token, str) or not (16 <= len(token) <= 400):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return error(400, "body must be {token, environment: sandbox|production}")
        device_id = service.store.add_device(token, environment, service.clock())
        return JSONResponse({"id": device_id})

    async def devices_remove(request):
        _, denied = reader(request)
        if denied:
            return denied
        try:
            device_id = int(request.path_params["id"])
        except ValueError:
            return error(404, "unknown device")
        if not service.store.remove_device(device_id=device_id):
            return error(404, "unknown device")
        return Response(status_code=204)

    async def ticker():
        while True:
            try:
                await asyncio.to_thread(service.tick)
            except Exception:
                log.exception("tick failed")  # the ticker check goes stale: it is seen
            await asyncio.sleep(TICK_SECONDS)

    @contextlib.asynccontextmanager
    async def lifespan(app):
        tasks = []
        if tick:
            await asyncio.to_thread(service.tick)
            tasks.append(asyncio.create_task(ticker()))
        if extra_startup:
            tasks.extend(await extra_startup())
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    routes = [
        Route("/healthz", healthz),
        Route("/v1/report", report, methods=["PUT"]),
        Route("/v1/overview", overview),
        Route("/v1/probes", probes),
        Route("/v1/checks/{reporter}/{check}/history", history),
        Route("/v1/devices", devices_add, methods=["POST"]),
        Route("/v1/devices/{id}", devices_remove, methods=["DELETE"]),
    ]
    return Starlette(routes=routes, lifespan=lifespan)
