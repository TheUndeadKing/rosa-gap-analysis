# Release Notes Fleet Risk (Check #14)

Deterministic (non-AI) scan of a target OCP version's release notes against a
curated catalog of known ROSA/OSD fleet-risk patterns. It runs both as **Check
#14** in the gap-analysis pipeline and as a standalone script an SRE can run by
hand before a release.

## Location

- Script: `scripts/gap-release-notes-fleet-risk.py`
- Catalog: `scripts/release-notes-risk-rules.yaml`
- Template: `scripts/templates/release-notes-fleet-risk.html.j2`
- CI step: `ci-operator/step-registry/rosa/gap-analysis/release-notes/`

## Purpose

Motivated by incident **itn-2026-00265** (the CVO-managed default `openshift`
`ClusterImagePolicy`), which existing checks could not catch because none of them
read release notes. For a target version, this check:

1. Fetches the official release notes from `docs.redhat.com`.
2. Regex-matches each rule in the catalog against the notes (case-insensitive).
   A rule fires when **any** of its `patterns` match; matches under
   "Fixed issues"/"Bug fixes" headings are ignored (resolved problems, not risks).
3. Overlays the live ROSA/OSD fleet (OCM): each finding's `applies_to` minors are
   intersected with the versions the fleet actually runs, annotated with per-minor
   cluster counts.
4. Emits an HTML + JSON report and a `status-check-14.json` for the orchestrator.

### Scope / limitation (important)

This is a **keyword/phrase highlighter**. It only matches wording already in the
catalog, so it cannot discover a genuinely new risk on its own: a new default
object phrased differently from the catalog — or one absent from the prose — is
invisible here, but **is** visible in the release payload via
`oc adm release extract` (a separate check, not this tool). A no-match result
means "no catalogued phrase matched", **not** "no risk". See
[Maintaining the catalog](#maintaining-the-catalog).

How it differs from neighbouring checks:

- **Check #8 (Feature Gates)** tracks feature-gate state, not release-note prose.
- **Check #9 (API Resources and CRD Diff)** shows a CRD appearing, but does not
  interpret its enforcement semantics or fleet impact. This check reads the prose
  that explains the fleet-impacting default (and would have flagged
  `ClusterImagePolicy`).

## Prerequisites

```bash
# Python dependencies (requests + beautifulsoup4 + PyYAML + Jinja2)
pip install -r requirements.txt

# Optional: log in to OCM for the live fleet overlay (per-minor cluster counts).
# Without it the scan still runs; pass --allow-static-fleet to map onto a static
# fleet estimate instead.
ocm login --use-auth-code
```

In the CI image these dependencies are already installed (see `ci/Containerfile`).

## Usage

```bash
# Scan a target version's release notes (recommended)
python3 scripts/gap-release-notes-fleet-risk.py --version 5.0
python3 scripts/gap-release-notes-fleet-risk.py --version 4.22

# Map findings onto a static fleet estimate when OCM is unavailable
python3 scripts/gap-release-notes-fleet-risk.py --version 5.0 --allow-static-fleet

# Use an alternate catalog, or a custom report directory
python3 scripts/gap-release-notes-fleet-risk.py --version 5.0 --rules-file /path/to/rules.yaml
python3 scripts/gap-release-notes-fleet-risk.py --version 5.0 --report-dir /tmp/rn
```

## CLI Arguments

| Flag | Required | Default | Description |
|------|----------|---------|-------------|
| `--version` | Yes | — | Target OCP version whose notes are scanned (e.g. `5.0`, `4.22`; full versions like `4.22.0-rc.0` are accepted and reduced to the minor). |
| `--report-dir` | No | `reports` | Output directory for the HTML + JSON reports. |
| `--rules-file` | No | `scripts/release-notes-risk-rules.yaml` | Alternate risk-rule catalog. |
| `--allow-static-fleet` | No | off | When the live OCM inventory is unavailable, map findings onto a static fleet estimate instead of leaving the overlay empty. |
| `--verbose` | No | off | Verbose logging. |

## Output

The script writes to `--report-dir` (default `reports/`):

- `gap-analysis-release-notes-fleet-risk_<minor>_<timestamp>.html` — dark-theme
  report. Open it in a browser.
- `gap-analysis-release-notes-fleet-risk_<minor>_<timestamp>.json` — structured
  findings for tooling.
- `status-check-14.json` — orchestrator status (written always; see Exit Codes).

Under the orchestrator (`GAP_FULL_REPORT=1`, set by `gap-all.sh`) the per-check
HTML is skipped and a combined report is generated instead.

Each **finding** shows: risk type, severity, the matching quote + source section,
`Applies to` (the minors the rule covers) vs `In fleet` (those minors the fleet
actually runs, with cluster counts), and a recommended action
(`ack` / `mcc-change` / `sop` / `fleet-comms` / `no-op`). A clean scan renders
"no catalogued fleet-risk rule matched" with the highlighter caveat.

## Exit Codes

Always exits **0** — it is informational and never fails the job. The
`status-check-14.json` status is:

- `PASS` — no catalogued rule matched.
- `WARNING` — one or more rules matched (surfaced for review; still exit 0).
- `SKIP` — the notes/catalog could not be read (e.g. docs.redhat.com served a
  non-release-notes page, or a fetch/network failure).

A true execution crash exits 1 and fails `gap-all.sh` (like any check).

## As a pipeline check (Check #14)

In CI it runs informationally over the **target** version
(`--version $TARGET`), after Upgrade E2E (#13) and before Feature Gates (#8). It
mounts OCM credentials for the fleet overlay and degrades gracefully if they are
absent. Because the docs.redhat.com fetch can be unreliable in CI (rate-limiting
or a client-rendered page), the check will frequently land on **SKIP** there —
by design it never fails the job.

## The risk-rule catalog

`scripts/release-notes-risk-rules.yaml` holds the rules. Each rule the scanner
reads:

| Field | Meaning |
|-------|---------|
| `id` | Unique slug. |
| `risk_type` | One of `default-cr-conflict`, `version-skew-enforcement`, `signature-requirement`, `upgrade-blocker`, `admin-ack-gap`, `default-behavior-change`. |
| `title` | Short title (≤80 chars). |
| `severity` | `high` / `medium` / `low`. |
| `patterns` | 1-N case-insensitive regexes; the rule fires when **any** matches. |
| `applies_to` | Minors the risk is present on (introduced-version and newer). Intersected with the live fleet; minors with no clusters are dropped. |
| `topologies` | `[]` = all; else a subset of `HCP`, `Classic`, `OSD GCP`, `OSD AWS`. |
| `recommended_action` | `ack` / `mcc-change` / `sop` / `fleet-comms` / `no-op`. |
| `explanation` | Why it is a ROSA/OSD fleet risk. |
| `provenance` | Documentation-only: which release(s)/section(s) the rule came from. |

## Maintaining the catalog

The catalog is **hand-maintained**. Because this is a keyword highlighter, it
only finds risks it already knows about — so it must be updated as new OCP
versions ship. There is no automatic refresh; keep it current with this process.

**When:** whenever a new OCP minor publishes release notes — fold it into the
GA-readiness review / release checklist for that minor.

**Who:** the SRE doing the GA-readiness review for that version (same owners as
the other gap-analysis checks).

**How:**

1. Read the new version's release notes — focus on *New features and
   enhancements*, *Deprecated and removed features*, *Notable technical changes*,
   and *Known issues* — for the catalogued risk classes (new default CRs/reserved
   names, version-skew enforcement, signature/sigstore/mirror changes,
   `Upgradeable=False` / admin-ack gates, and default-behavior changes that affect
   existing clusters without customer action). Skip opt-in features, pure bug
   fixes, and announce-only deprecations.
2. For a **new** risk class, add a rule: pick distinctive multi-word `patterns`
   (avoid single generic tokens, which over-match), set `severity`,
   `recommended_action`, `explanation`, and `applies_to` (the minor it is
   introduced on, and newer). Record `provenance` (version + section).
3. For an **existing** rule whose behavior now also applies to the new minor, add
   that minor to its `applies_to`.
4. Validate before committing:
   ```bash
   # catalog parses, ids unique, all regexes compile
   python3 - <<'PY'
   import yaml, re
   rules = yaml.safe_load(open("scripts/release-notes-risk-rules.yaml"))["rules"]
   ids = set()
   for r in rules:
       assert r["id"] not in ids, f"dup {r['id']}"; ids.add(r["id"])
       for p in r["patterns"]:
           re.compile(p, re.IGNORECASE)
   print(f"OK: {len(rules)} rules")
   PY
   make test
   ```
5. Run the scan against the new version and sanity-check the findings/quotes:
   ```bash
   python3 scripts/gap-release-notes-fleet-risk.py --version <new-minor>
   ```
6. (Optional) Cross-check coverage: compare the deterministic findings against a
   one-off read of the same notes (manual or AI-assisted). Anything the catalog
   missed is a candidate new rule.

**Tips:** prefer distinctive phrases over bare tokens (e.g. `native client IP
preservation` rather than `NLB`); remember code-formatted terms can be split
across lines in the extracted text (match on the surrounding prose instead); keep
severities honest (`high` only when it can block upgrades or break existing
clusters without action).

## Related

- Ticket: ROSAENG-66061
- Incident: itn-2026-00265
- [Validation Checks](validation-checks.md) · [Reports](reports.md)
