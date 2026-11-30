"""Wires the pieces for a running server: service, local prober, push."""

from __future__ import annotations

import logging

from .api import build_app
from .config import Config
from .probe import ProbeLoop, Scheduled
from .push import ApnsClient, Dispatcher
from .service import Service
from .store import Store

log = logging.getLogger("fleetpulse")


def build(config: Config, *, apns=None, store: Store | None = None, tick: bool = True, probe_run=None, extra_tasks=None):
    """(service, asgi app, dispatcher or None). `apns` replaces the real client (tests, dev)."""
    service = Service(config, store or Store(config.db_path))
    dispatcher = None
    if config.push.key_path or apns is not None:
        dispatcher = Dispatcher(service.store, apns or ApnsClient(config.push),
                               names={r.id: r.name for r in config.reporters.values()})
        service.on_transition = dispatcher.submit
        if "push" in service.reporters["fleetpulse"].checks:  # declared only with a real [push]
            service.self_status["push"] = dispatcher.health
    else:
        log.info("push is off: no [push] section; devices can register but nothing is sent")

    local = [Scheduled(r.id, c.id, c.probe) for r in config.reporters.values() if r.enabled
             for c in r.checks.values() if c.probe and c.probe.runner == "server"]

    async def startup():
        import asyncio

        tasks = []
        if dispatcher:
            dispatcher.bind()
            tasks.append(asyncio.create_task(dispatcher.run()))
        if local:
            async def submit(reporter, check, level, message):
                await asyncio.to_thread(service.ingest, reporter, [{"id": check, "level": level, "message": message}])

            def cycle():
                service.report_self("prober", "ok")

            kwargs = {"run": probe_run} if probe_run else {}
            tasks.extend(ProbeLoop(local, submit, cycle, **kwargs).start())
        if extra_tasks:
            tasks.extend(await extra_tasks())
        return tasks

    return service, build_app(service, tick=tick, extra_startup=startup), dispatcher
