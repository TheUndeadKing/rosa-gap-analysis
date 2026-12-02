---
name: e2e-validation-gap
description: >
  Validate target-version ROSA e2e results and alert monitoring from existing
  rosa-e2e JUnit. Hybrid check: ordinary failed tests are reported as FAIL in the
  report and do not fail the job; missing JUnit is SKIP. Alert monitoring is a
  hard gate: a present-and-failing VerifyNoCriticalAlerts fails the check (exit 1);
  absent → SKIP.
compatibility:
  required_tools:
    - python3
    - curl (for Prow job-history and GCS artifact fetch)
---

# Target E2E Validation and alert monitoring

Consume `junit-rosa-e2e.xml` from the existing rosa-e2e test step. Target
version only — do not diff baseline vs target e2e.

## When to Use

- Confirming the target minor's latest HCP, Classic, and OSD GCP rosa-e2e JUnit is green
- Gating on firing critical alerts via the rosa-e2e "no critical alerts firing" test (ticket shorthand `VerifyNoCriticalAlerts`)
- Running as part of `gap-all.sh` before Feature Gates

## Script Usage

```bash
python3 ./scripts/gap-e2e-validation.py --version 4.22
python3 ./scripts/gap-e2e-validation.py --baseline 4.21 --target 4.22
python3 ./scripts/gap-e2e-validation.py --baseline 4.22 --target 5.0 --topology classic
python3 ./scripts/gap-e2e-validation.py --junit /tmp/junit-rosa-e2e.xml --topology hcp --baseline 4.21 --target 4.22
./scripts/gap-all.sh --version 4.22 --steps e2e-validation
```

`--baseline` is accepted for `gap-all.sh` compatibility. Only the **target**
JUnit is fetched.

## Data Source

Prow GCS artifact from HCP, Classic, and OSD GCP core jobs:

- Step `as:`: `rosa-e2e-test`
- File: `junit-rosa-e2e.xml` (under the step's nested `artifacts/` folder)

Jobs covered: daily HCP, Classic STS, and OSD GCP periodics.
OSD GCP is skipped for OpenShift 5.x (AWS/STS-only). Not HCP FIPS.
Fetches that topology's target JUnit.

Prow channel: GA minors use the `staging-stable` job; pre-GA minors use
`staging-candidate` if that job has JUnit, otherwise `staging-nightly`.

## Alert monitoring (hard gate)

Looks for the rosa-e2e Ginkgo test whose name contains one of (`ALERT_MARKERS`).
The real published spec is:

> `ROSA Cluster Monitoring should have no critical alerts firing [Importance:Critical, Positivity:Positive, Platform:HCP, Platform:Classic, Platform:OSD-GCP, Area:Monitoring]`

Matched substrings:

- `should have no critical alerts firing`
- `no critical alerts firing`
- `verifynocriticalalerts` (defensive alias for the ticket shorthand)

Semantics:

- **Present and passing** → subsection **PASS**
- **Present and failing** → subsection **FAIL** → Check #12 exits **1** and fails
  the job (distinct from ordinary e2e failures, which stay informational)
- **Absent** from a JUnit → subsection **SKIP**; does not fail the check (covers
  older JUnit or jobs not yet running the test)

If the published test name changes, update `ALERT_MARKERS` in
`scripts/gap-e2e-validation.py` to match.

Do not treat Check #10 `alerts.json` as firing state — those are PrometheusRule
definitions only.

## Exit Codes

- `0` - Success. Missing JUnit is SKIP; ordinary failed e2e tests are reported
  (informational); alert monitoring PASS/SKIP.
- `1` - Alert-monitoring gate failed (`VerifyNoCriticalAlerts` present and failing)
  or execution error.
