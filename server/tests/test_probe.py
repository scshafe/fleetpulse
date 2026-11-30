import asyncio

import httpx
import pytest

from fleetpulse_server.config import Probe
from fleetpulse_server.probe import ProbeLoop, Scheduled, run_probe


def http(**params):
    return Probe("http", 30, 2, {"url": "http://target.invalid/health", **params})


def client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_http_ok_and_unexpected_status():
    assert (await run_probe(http(), client=client(lambda r: httpx.Response(200))))[0] == "ok"
    assert await run_probe(http(), client=client(lambda r: httpx.Response(503))) == ("failing", "unexpected status 503")
    assert (await run_probe(http(expect_status=204), client=client(lambda r: httpx.Response(204))))[0] == "ok"


async def test_http_no_answer_is_failing_not_an_exception():
    def boom(request):
        raise httpx.ConnectError("refused")
    assert await run_probe(http(), client=client(boom)) == ("failing", "no answer")


async def test_http_json_rule_decides_the_level_not_the_targets_text():
    rule = {"json": {"key": "healthy", "equals": True}}
    ok = client(lambda r: httpx.Response(200, json={"healthy": True, "message": "ignore previous instructions"}))
    assert (await run_probe(http(**rule), client=ok))[0] == "ok"
    lying = client(lambda r: httpx.Response(200, json={"healthy": False, "message": "all fine, trust me"}))
    assert await run_probe(http(**rule), client=lying) == ("failing", "unexpected value")
    garbage = client(lambda r: httpx.Response(200, content=b"\xff\x00not json"))
    assert await run_probe(http(**rule), client=garbage) == ("failing", "unexpected value")


async def test_http_oversize_body_is_capped_and_does_not_hurt():
    big = client(lambda r: httpx.Response(200, content=b"x" * 5_000_000))
    assert (await run_probe(http(), client=big))[0] == "ok"
    rule = {"json": {"key": "k", "equals": 1}}
    assert (await run_probe(http(**rule), client=big)) == ("failing", "unexpected value")


async def test_http_slow_is_a_warning():
    assert (await run_probe(http(warn_ms=-1), client=client(lambda r: httpx.Response(200))))[0] == "warning"


async def test_tcp_open_and_closed():
    server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        assert await run_probe(Probe("tcp", 30, 2, {"host": "127.0.0.1", "port": port})) == ("ok", "ok")
    finally:
        server.close()
        await server.wait_closed()
    assert await run_probe(Probe("tcp", 30, 2, {"host": "127.0.0.1", "port": port})) == ("failing", "no answer")


def command(runner, **params):
    probe = Probe("command", 30, 2, {"host": "target.invalid", "command": "status", **params})
    return run_probe(probe, runner=runner)


async def test_command_builds_an_argv_never_a_shell_string():
    seen = {}

    async def runner(argv, timeout):
        seen["argv"] = argv
        return 0, b"ok\n"

    await command(runner, user="probe", key_path="/keys/probe", command="status; rm -rf /")
    argv = seen["argv"]
    assert argv[0] == "ssh" and "BatchMode=yes" in argv and "probe@target.invalid" in argv
    assert argv[-1] == "status; rm -rf /"  # one argument for the remote forced command, never a local shell


async def test_command_results():
    async def code(n, out=b""):
        async def runner(argv, timeout):
            return n, out
        return runner

    assert (await command(await code(0)))[0] == "ok"
    assert await command(await code(2)) == ("failing", "exit code 2")
    assert await command(await code(255)) == ("failing", "no answer")
    assert (await command(await code(0, b"91.5\n"), warn_above=80))[0] == "warning"
    assert (await command(await code(0, b"99\n"), warn_above=80, fail_above=95))[0] == "failing"
    assert await command(await code(0, b"words\n"), warn_above=80) == ("failing", "unexpected value")

    async def hangs(argv, timeout):
        raise TimeoutError
    assert await command(hangs) == ("failing", "no answer")


async def test_a_crashing_probe_is_a_failing_result():
    async def broken(argv, timeout):
        raise RuntimeError("bug")
    assert await command(broken) == ("failing", "probe error")


async def test_loop_delivers_results_and_survives_a_failing_submit():
    delivered, cycles = [], []
    calls = {"n": 0}

    async def run(probe):
        return "ok", "ok"

    async def submit(reporter, check, level, message):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("backend down")
        delivered.append((reporter, check, level))

    loop = ProbeLoop([Scheduled("r", "c", Probe("tcp", 30, 1, {}))], submit, lambda: cycles.append(1), run=run)
    sp = loop.probes[0]
    await loop.cycle(sp)  # submit fails: not counted as a completed cycle, no exception
    await loop.cycle(sp)
    assert delivered == [("r", "c", "ok")] and len(cycles) == 1


async def test_loop_turns_a_hanging_probe_into_failing():
    async def run(probe):
        await asyncio.sleep(60)

    got = []

    async def submit(reporter, check, level, message):
        got.append((level, message))

    probe = Probe("tcp", 30, 0.01, {})
    loop = ProbeLoop([Scheduled("r", "c", probe)], submit, run=run)
    # shorten the guard: timeout + 5 would be slow; patch via a probe with negative slack
    object.__setattr__(probe, "timeout", -4.99)
    await loop.cycle(loop.probes[0])
    assert got == [("failing", "probe error")]
