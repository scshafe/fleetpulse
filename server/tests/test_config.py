import copy

import pytest

from conftest import raw_config
from fleetpulse_server.config import ConfigError, parse


def problems(mutate):
    data = copy.deepcopy(raw_config())
    mutate(data)
    with pytest.raises(ConfigError) as error:
        parse(data)
    return " | ".join(error.value.problems)


def test_valid_config_defaults_fresh_for_to_three_intervals():
    config = parse(raw_config())
    assert config.reporters["demo-mailer"].checks["mail-checked"].fresh_for == 180
    assert config.reporters["demo-mailer"].checks["backup-done"].fresh_for == 3600
    assert config.reporters["demo-sandbox"].checks["reachable"].fresh_for == 90


def test_typo_is_a_refusal_to_start_with_every_problem_named():
    def mutate(d):
        d["reporter"][0]["kind"] = "heartbeet"
        d["reporter"][1]["check"][0]["description"] = ""
        d["token"][1]["reporters"] = ["nobody"]
    text = problems(mutate)
    assert "kind" in text and "description" in text and "unknown reporter 'nobody'" in text


def test_reserved_and_duplicate_ids():
    assert "reserved" in problems(lambda d: d["reporter"][0].update(id="fleetpulse"))
    assert "duplicate" in problems(lambda d: d["reporter"].append(copy.deepcopy(d["reporter"][1])))


def test_probe_needs_a_probe_and_heartbeat_does_not():
    assert "probe.kind" in problems(lambda d: d["reporter"][2]["check"][0].pop("probe"))
    assert "only a probe" in problems(lambda d: d["reporter"][0]["check"][0].update(probe={"kind": "tcp"}))


def test_remote_runner_must_be_an_allowed_prober():
    assert "not a prober token id" in problems(lambda d: d["reporter"][2]["check"][0]["probe"].update(runner="nope"))
    assert "not allowed to speak" in problems(lambda d: d["token"][3].update(reporters=["demo-other"]))


def test_token_hash_must_be_a_sha256_hex_and_a_reporter_token_names_one():
    assert "sha256" in problems(lambda d: d["token"][1].update(sha256="plain-secret"))
    assert "exactly one" in problems(lambda d: d["token"][1].update(reporters=["demo-mailer", "demo-other"]))


def test_needs_an_enabled_reporter():
    def mutate(d):
        for r in d["reporter"]:
            r["enabled"] = False
    assert "enabled reporter" in problems(mutate)


def test_the_example_configuration_validates():
    from pathlib import Path

    from fleetpulse_server.config import load
    config = load(Path(__file__).parent.parent / "fleetpulse.example.toml")
    assert set(config.reporters) == {"demo-mailer", "demo-sandbox"}
