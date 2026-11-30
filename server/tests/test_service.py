import pytest

from conftest import raw_config
from fleetpulse_server.config import parse
from fleetpulse_server.service import Refused, Service
from fleetpulse_server.store import Store

CHECK = {"id": "mail-checked", "level": "ok", "message": "fine"}


def levels(service, reporter):
    r = next(r for r in service.overview()["reporters"] if r["id"] == reporter)
    return {c["id"]: c["level"] for c in r["checks"]}


def test_declared_check_that_never_reported_is_stale_from_the_start(service):
    assert levels(service, "demo-mailer") == {"mail-checked": "stale", "backup-done": "stale"}
    view = service.overview()
    assert view["level"] == "stale"
    check = next(r for r in view["reporters"] if r["id"] == "demo-mailer")["checks"][0]
    assert check["message"] == "never reported" and check["received_at"] is None


def test_report_then_silence_goes_stale_exactly_after_fresh_for(service, clock):
    service.ingest("demo-mailer", [CHECK])
    assert levels(service, "demo-mailer")["mail-checked"] == "ok"
    clock.advance(180)  # exactly fresh_for: still believed
    assert levels(service, "demo-mailer")["mail-checked"] == "ok"
    clock.advance(1)
    view = service.overview()
    check = next(r for r in view["reporters"] if r["id"] == "demo-mailer")["checks"]
    mail = next(c for c in check if c["id"] == "mail-checked")
    assert mail["level"] == "stale" and mail["level_reported"] == "ok"
    assert mail["message"].startswith("silent for")


def test_transitions_are_recorded_once_and_at_the_right_time(service, clock):
    seen = []
    service.on_transition = seen.append
    t0 = clock()
    service.ingest("demo-mailer", [CHECK])                    # stale -> ok
    clock.advance(500)
    service.tick()                                            # ok -> stale at t0+180
    service.tick()                                            # nothing new
    service.ingest("demo-mailer", [{**CHECK, "level": "failing", "message": "bad"}])  # stale -> failing
    mine = [t for t in seen if t.reporter_id == "demo-mailer" and t.check_id == "mail-checked"]
    assert [(t.from_level, t.to_level) for t in mine] == [("stale", "ok"), ("ok", "stale"), ("stale", "failing")]
    assert mine[1].at == t0 + 180


def test_undeclared_check_refuses_the_whole_request_and_stores_nothing(service):
    with pytest.raises(Refused) as refused:
        service.ingest("demo-mailer", [CHECK, {"id": "typo", "level": "ok"}])
    assert refused.value.status == 422 and refused.value.extra["unknown"] == ["typo"]
    assert levels(service, "demo-mailer")["mail-checked"] == "stale"


def test_stale_cannot_be_reported_and_message_is_truncated(service):
    with pytest.raises(Refused):
        service.ingest("demo-mailer", [{"id": "mail-checked", "level": "stale"}])
    service.ingest("demo-mailer", [{**CHECK, "message": "x" * 1000}])
    mail = next(r for r in service.overview()["reporters"] if r["id"] == "demo-mailer")["checks"]
    assert len(next(c for c in mail if c["id"] == "mail-checked")["message"]) == 200


def test_the_server_reporter_cannot_be_written_to(service):
    with pytest.raises(Refused) as refused:
        service.ingest("fleetpulse", [{"id": "store", "level": "ok"}])
    assert refused.value.status == 403


def test_unexpected_reports_surface_as_a_check_of_the_server(service, clock):
    with pytest.raises(Refused):
        service.ingest("demo-mailer", [{"id": "typo", "level": "ok"}])
    service.tick()
    assert levels(service, "fleetpulse")["unexpected-reports"] == "warning"
    clock.advance(601)
    service.tick()
    assert levels(service, "fleetpulse")["unexpected-reports"] == "ok"


def test_a_stopped_ticker_makes_the_server_check_stale(service, clock):
    service.tick()
    assert levels(service, "fleetpulse")["ticker"] == "ok"
    clock.advance(61)
    assert levels(service, "fleetpulse")["ticker"] == "stale"


def test_a_broken_store_is_a_failing_check_not_a_crash(service, monkeypatch):
    def boom():
        raise RuntimeError("disk")
    monkeypatch.setattr(service.store, "writable", boom)
    service.tick()
    assert levels(service, "fleetpulse")["store"] == "failing"


def test_rollups_worst_first_and_disabled_reporters_are_listed_not_counted(clock):
    data = raw_config()
    data["reporter"][1]["enabled"] = False
    service = Service(parse(data), Store(":memory:"), clock)
    service.ingest("demo-mailer", [CHECK, {"id": "backup-done", "level": "warning"}])
    view = service.overview()
    by = {r["id"]: r for r in view["reporters"]}
    assert by["demo-mailer"]["level"] == "warning"
    assert by["demo-other"]["level"] is None and by["demo-other"]["enabled"] is False
    assert view["level"] == "stale"  # the sandbox never reported; disabled one ignored
    ordering = [r["id"] for r in view["reporters"]]
    assert ordering.index("demo-other") == len(ordering) - 1  # disabled last


def test_history_and_up_ratio(service, clock):
    service.ingest("demo-mailer", [CHECK])          # ok from t0
    clock.advance(100)
    service.ingest("demo-mailer", [CHECK])
    clock.advance(100)
    service.ingest("demo-mailer", [{**CHECK, "level": "failing"}])  # failing from t0+200
    clock.advance(100)
    history = service.history("demo-mailer", "mail-checked")
    assert [t["to"] for t in history["transitions"]] == ["ok", "failing"]
    # window starts at creation (t0): 200 s ok out of 300 s
    assert history["up_ratio_30d"] == pytest.approx(200 / 300, abs=0.001)


def test_history_unknown_check(service):
    with pytest.raises(Refused) as refused:
        service.history("demo-mailer", "nope")
    assert refused.value.status == 404


def test_old_transitions_are_pruned(clock):
    service = Service(parse(raw_config(retention_days=1)), Store(":memory:"), clock)
    service.ingest("demo-mailer", [CHECK])
    clock.advance(2 * 86400)
    service.tick()
    assert all(t["at"] >= clock() - 86400 for t in service.store.transitions("demo-mailer", "mail-checked", 0))
