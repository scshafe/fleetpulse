"""`fleetpulse-prober`: the remote prober (docs/design.md 5.2, D5).

Runs on the machine that can reach the targets (for the assistant's sandbox, the
machine that hosts it). It holds one prober token and nothing else. It learns
its probes from the backend, asks its targets from here, and reports over the
tailnet. If the backend is unreachable it drops the results: the backend marks
the checks stale, which is the right outcome.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging

import httpx

from .config import Probe
from .probe import ProbeLoop, Scheduled

log = logging.getLogger("fleetpulse.prober")
REFRESH_SECONDS = 300


def parse_assignments(body: dict) -> list[Scheduled]:
    out = []
    for item in body.get("probes", []):
        out.append(Scheduled(item["reporter"], item["check"],
                             Probe(item["kind"], float(item["every"]), float(item["timeout"]), item["params"], "remote")))
    return out


class RemoteProber:
    def __init__(self, client: httpx.AsyncClient, token: str, run=None):
        self.client, self.token = client, token
        self.headers = {"Authorization": f"Bearer {token}"}
        self.run = run
        self._tasks: list[asyncio.Task] = []
        self._current: str | None = None

    async def assignments(self) -> list[Scheduled]:
        response = await self.client.get("/v1/probes", headers=self.headers)
        response.raise_for_status()
        return parse_assignments(response.json())

    async def submit(self, reporter: str, check: str, level: str, message: str):
        body = {"reporter": reporter, "checks": [{"id": check, "level": level, "message": message}]}
        response = await self.client.put("/v1/report", content=json.dumps(body), headers=self.headers)
        response.raise_for_status()

    async def refresh(self):
        """Fetch the assignments; restart the loops only if they changed. A failed
        fetch keeps what is running."""
        try:
            response = await self.client.get("/v1/probes", headers=self.headers)
            response.raise_for_status()
        except httpx.HTTPError as error:
            log.warning("could not fetch assignments: %s", type(error).__name__)
            return
        text = response.text
        if text == self._current:
            return
        await self.stop()
        kwargs = {"run": self.run} if self.run else {}
        self._tasks = ProbeLoop(parse_assignments(response.json()), self.submit, **kwargs).start()
        self._current = text

    async def stop(self):
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks = []

    async def run_forever(self):
        try:
            while True:
                await self.refresh()
                await asyncio.sleep(REFRESH_SECONDS)
        finally:
            await self.stop()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="fleetpulse-prober")
    parser.add_argument("--backend", required=True, help="the backend's base URL")
    parser.add_argument("--token-file", required=True, help="a file holding this prober's token")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    with open(args.token_file, encoding="utf-8") as handle:
        token = handle.read().strip()

    async def run():
        async with httpx.AsyncClient(base_url=args.backend, timeout=10) as client:
            await RemoteProber(client, token).run_forever()

    asyncio.run(run())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
