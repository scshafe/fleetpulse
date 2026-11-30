from fleetpulse_server.model import age_text, effective, worst


def test_fresh_until_boundary_is_inclusive():
    assert effective("ok", 100.0, 60, 160.0) == ("ok", None)
    level, reason = effective("ok", 100.0, 60, 160.001)
    assert level == "stale" and reason.startswith("silent for")


def test_never_reported_is_stale():
    assert effective(None, None, 60, 5) == ("stale", "never reported")


def test_old_ok_is_never_ok_and_failing_goes_stale_too():
    assert effective("failing", 0.0, 10, 1000.0)[0] == "stale"
    assert effective("warning", 0.0, 10, 1000.0)[0] == "stale"


def test_clock_moving_back_does_not_make_a_report_newer():
    # now is before received_at: counts as just received, not as "from the future"
    assert effective("ok", 500.0, 60, 100.0) == ("ok", None)


def test_severity_order_stale_above_warning():
    assert worst(["ok", "warning", "stale"]) == "stale"
    assert worst(["warning", "failing", "stale"]) == "failing"
    assert worst(["ok", "warning"]) == "warning"


def test_age_text():
    assert age_text(30) == "30 s" and age_text(600) == "10 min" and age_text(7200) == "2 h"
