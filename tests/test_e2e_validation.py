"""Tests for Check #12 alert-monitoring detection and the hard gate.

Guards against ALERT_MARKERS drifting away from the real rosa-e2e spec name.
The real published Ginkgo spec (from junit-rosa-e2e.xml) is:

  ROSA Cluster Monitoring should have no critical alerts firing
  [Importance:Critical, Positivity:Positive, Platform:HCP, Platform:Classic,
   Platform:OSD-GCP, Area:Monitoring]
"""

from tests.conftest import gap_e2e_validation as e2e

# The exact spec name as it appears in junit-rosa-e2e.xml (Ginkgo prefixes [It]).
REAL_ALERT_TEST = (
    "[It] ROSA Cluster Monitoring should have no critical alerts firing "
    "[Importance:Critical, Positivity:Positive, Platform:HCP, Platform:Classic, "
    "Platform:OSD-GCP, Area:Monitoring]"
)


def _junit(alert_case=None, extra_failures=0):
    """Build a minimal JUnit suite; alert_case is ('pass'|'fail') or None (absent)."""
    cases = ['<testcase name="should create a machinepool" classname="ROSA E2E Tests"/>']
    failures = extra_failures
    if alert_case == "pass":
        cases.append(f'<testcase name="{REAL_ALERT_TEST}" classname="ROSA E2E Tests"/>')
    elif alert_case == "fail":
        cases.append(
            f'<testcase name="{REAL_ALERT_TEST}" classname="ROSA E2E Tests">'
            '<failure message="2 critical alerts firing">KubePodCrashLooping</failure>'
            "</testcase>"
        )
        failures += 1
    tests = len(cases)
    return (
        f'<testsuite name="ROSA E2E Tests" tests="{tests}" '
        f'failures="{failures}" errors="0" skipped="0">'
        + "".join(cases)
        + "</testsuite>"
    )


# ---- marker detection -------------------------------------------------------


def test_is_alert_test_matches_real_spec_name():
    assert e2e.is_alert_test(REAL_ALERT_TEST) is True


def test_is_alert_test_matches_with_classname_prefix():
    assert e2e.is_alert_test(f"ROSA E2E Tests {REAL_ALERT_TEST}") is True


def test_is_alert_test_ignores_ordinary_tests():
    assert e2e.is_alert_test("ROSA Cluster should create a machinepool") is False
    assert e2e.is_alert_test("") is False
    assert e2e.is_alert_test(None) is False


def test_is_alert_test_ignores_short_phrase_substring():
    # ALERT_MARKERS must be specific enough that an unrelated spec merely containing
    # the shorthand "no critical alerts firing" does NOT trip the hard gate.
    assert (
        e2e.is_alert_test(
            "operator logs should include no critical alerts firing in the sample"
        )
        is False
    )


# ---- alert_monitoring_from_cases --------------------------------------------


def test_alert_monitoring_present_and_passing():
    cases = e2e.parse_junit(_junit(alert_case="pass"))["cases"]
    alert = e2e.alert_monitoring_from_cases(cases)
    assert alert["status"] == "PASS"
    assert "no critical alerts firing" in alert["test_name"].lower()


def test_alert_monitoring_present_and_failing():
    cases = e2e.parse_junit(_junit(alert_case="fail"))["cases"]
    alert = e2e.alert_monitoring_from_cases(cases)
    assert alert["status"] == "FAIL"
    assert alert["failed_tests"]


def test_alert_monitoring_absent_is_skip():
    cases = e2e.parse_junit(_junit(alert_case=None))["cases"]
    alert = e2e.alert_monitoring_from_cases(cases)
    assert alert["status"] == "SKIP"


def test_alert_monitoring_present_but_ginkgo_skipped_is_skip():
    # Present in the suite but Ginkgo-skipped (did not run) → SKIP, not PASS.
    junit = (
        '<testsuite name="ROSA E2E Tests" tests="1" failures="0" errors="0" skipped="1">'
        f'<testcase name="{REAL_ALERT_TEST}" classname="ROSA E2E Tests">'
        '<skipped message="skipped on this platform"/></testcase>'
        "</testsuite>"
    )
    cases = e2e.parse_junit(junit)["cases"]
    alert = e2e.alert_monitoring_from_cases(cases)
    assert alert["status"] == "SKIP"


def test_alert_monitoring_failure_message_is_captured():
    cases = e2e.parse_junit(_junit(alert_case="fail"))["cases"]
    alert = e2e.alert_monitoring_from_cases(cases)
    assert alert["status"] == "FAIL"
    assert alert["failure_messages"]
    assert "critical alerts firing" in alert["failure_messages"][0]


# ---- topology evaluation + hard gate ----------------------------------------


def _topology(alert_case, extra_failures=0):
    snapshot = {"junit-rosa-e2e.xml": _junit(alert_case, extra_failures), "source": {}}
    return e2e.evaluate_topology("hcp", snapshot)


def test_gate_fires_only_when_alert_test_fails():
    failing = _topology("fail")
    assert failing["alert_monitoring"]["status"] == "FAIL"
    assert e2e.alert_gate_topologies([failing])  # non-empty → gate

    passing = _topology("pass")
    assert not e2e.alert_gate_topologies([passing])

    absent = _topology(None)
    assert not e2e.alert_gate_topologies([absent])


def test_ordinary_e2e_failure_does_not_trip_alert_gate():
    # A non-alert test fails, alert test passes: topology FAILs but the gate stays empty.
    snapshot = {
        "junit-rosa-e2e.xml": (
            '<testsuite name="ROSA E2E Tests" tests="2" failures="1" errors="0" skipped="0">'
            '<testcase name="should create a machinepool" classname="ROSA E2E Tests">'
            '<failure message="boom">err</failure></testcase>'
            f'<testcase name="{REAL_ALERT_TEST}" classname="ROSA E2E Tests"/>'
            "</testsuite>"
        ),
        "source": {},
    }
    result = e2e.evaluate_topology("hcp", snapshot)
    assert result["status"] == "FAIL"
    assert result["alert_monitoring"]["status"] == "PASS"
    assert not e2e.alert_gate_topologies([result])
