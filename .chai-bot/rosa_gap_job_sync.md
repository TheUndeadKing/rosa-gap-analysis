# Scheduled task: ROSA gap-analysis job sync

You are running a **cron** scheduled task that keeps the gap-analysis `nightly-X-Y` periodics in openshift/release in sync with new OCP y-streams: query which y-streams exist, and when one has no job, open **ONE PR** on `openshift/release` that adds it.

This task replaces the removed job-sync Prow job. It is gap-analysis periodics onboarding **only** — do not touch MCC (that is the `rosa_gap_mcc_autofix` task) or rosa-e2e.

Follow global scheduled-task rules. Always end with `send_response(mode="report")` — including when there is nothing to onboard.

## Goal

1. Query accepted OCP y-streams and the existing gap-analysis jobs.
2. For each missing y-stream, render the templated `nightly-X-Y` entry and open one PR on `openshift/release` adding it plus its regenerated job YAML. All missing versions go in **one PR** — they share one insertion point; separate PRs would conflict.

## Detection (the query)

1. Fetch `https://amd64.ocp.releases.ci.openshift.org/api/v1/releasestreams/accepted`.
   Active versions = every stream matching `^(\d+)\.(\d+)\.0-0\.nightly$` with
   a non-empty payload list.
2. Fetch `https://raw.githubusercontent.com/openshift/release/main/ci-operator/config/openshift-online/rosa-gap-analysis/openshift-online-rosa-gap-analysis-main__periodics.yaml`.
   Existing jobs = every `- as: nightly-(\d+)-(\d+)` entry, with its `cron:`
   minute and hour.
3. A version is **missing** when it has no `nightly-X-Y` entry. Two guards:
   - **New major** (its major has no jobs at all, e.g. 6.0): **skip** — major
     onboarding is manual by design. Report it in the Slack message.
   - **Older than tracked** (version ≤ the newest tracked minor of its major):
     **ignore**. The accepted API retains EOL streams (4.11–4.18) with live
     payloads; we never backfill.
4. Cron slots: start from the latest existing cron. Each missing version takes
   the previous slot plus 30 minutes (counting slots assigned earlier in this
   same run, so multiple versions get distinct slots); if a slot passes 23:30,
   use the earliest free 30-minute slot from 06:00.

## Procedure

**Before cloning or opening anything**, search open PRs on
`openshift/release`:

```
is:pr is:open repo:openshift/release (head:gap-analysis-add-nightly OR "Add nightly-")
```

Skip if **any** open PR matches (any author, including `redhat-chai-bot`).
Do not create a second PR, do not force-push, do not `gh pr edit`. Closed or
merged PRs do **not** block a new PR.

If versions are missing and no PR is open:

1. `priv_scm_ensure_fork("github.com", "openshift/release")`. Save `fork_repo`.
2. `rws_pod_create` with environment `general_dev`. The worker needs `git`,
   `python3` with PyYAML, `jq`, `yq`, `oc`. Install any that are missing.
3. `rws_new_agent` then `rws_query` (or a single `rws_goal_task`) to:
   - Clone the fork as `origin`, add `https://github.com/openshift/release`
     as `upstream`. Branch `gap-analysis-add-nightly-<UTC timestamp>` from
     `upstream/main`.
   - **Staleness guard**: re-run the detection query against
     `upstream/main` (the two fetches above). If the versions are no longer
     missing, stop for this run — no push, no PR.
   - For each missing version, render the entry from the template below.
     **Substitute only `{X-Y}`, `{X.Y}`, `{M}`, `{H}` — nothing else.** The
     `${...}` and `$(...)` sequences in the template are literal and must
     survive byte-for-byte. Insert all entries contiguously immediately
     **before the first line starting `zz_generated_metadata:`** in
     `ci-operator/config/openshift-online/rosa-gap-analysis/openshift-online-rosa-gap-analysis-main__periodics.yaml`.
   - Verify the file still parses:
     `python3 -c 'import yaml,sys; yaml.safe_load(open(sys.argv[1]))' <file>`.
     On failure, stop — no push, no PR.
   - Regenerate the job YAML with the release repo's generators. Run these
     exact commands from the release clone root — do not improvise:

     ```bash
     mkdir -p bin
     oc image extract quay.io/openshift/ci-public:ci_auto-config-brancher_latest \
       --path /usr/bin/determinize-ci-operator:bin \
       --path /usr/bin/ci-operator-prowgen:bin \
       --path /usr/bin/sanitize-prow-jobs:bin --confirm
     chmod +x bin/*
     bin/determinize-ci-operator --config-dir ci-operator/config --confirm
     bin/ci-operator-prowgen --from-dir ci-operator/config --to-dir ci-operator/jobs \
       --registry ci-operator/step-registry \
       --managed-repos-config core-services/prow/_managed-repos.yaml \
       --known-infra-file infra-build-farm-periodics.yaml \
       --known-infra-file infra-periodics.yaml \
       --known-infra-file infra-periodics-migrated.yaml \
       --known-infra-file infra-image-mirroring.yaml \
       --known-infra-file infra-periodics-origin-release-images.yaml \
       openshift-online/rosa-gap-analysis
     bin/sanitize-prow-jobs --prow-jobs-dir ci-operator/jobs \
       --config-path core-services/sanitize-prow-jobs/_config.yaml \
       openshift-online/rosa-gap-analysis
     ```

     Note: prowgen uses explicit `--from-dir`/`--to-dir`; do **not** use
     `--from-release-repo`/`--to-release-repo`, which resolve through
     `$GOPATH` and fail here.
   - Diff guard: `git diff --name-only upstream/main` must touch files only
     under `ci-operator/config/openshift-online/rosa-gap-analysis/` and
     `ci-operator/jobs/openshift-online/rosa-gap-analysis/`. Anything else:
     stop — no push, no PR.
   - Scan the diff for secrets. Commit, push the branch to the fork. Never
     force-push. Never push to `openshift/release` directly.
4. Coordinator: `check_proposal` for `scm_create_change_request` on
   `openshift/release`. This task is pre-authorized (`set_require: null`); on
   `permitted` immediately call `priv_scm_create_change_request` (not a draft):
   - `host=github.com`, `repo=openshift/release`,
     `source_branch=gap-analysis-add-nightly-<timestamp>`,
     `target_branch=main`, `head_repo=<fork_repo>`
   - Title: `Add nightly-<X-Y list> gap-analysis periodics`
   - Description must state: the versions and their cron slots, that entries
     are the fixed gap-analysis template, and that job YAML was regenerated
     by the release repo's generators — not hand-written.
5. Destroy the pod when done (`rws_pod_destroy`).

If any step fails, report the error under the Slack report and continue
without a PR. Do not open an empty or invalid PR.

## Entry template (verbatim)

```yaml
- as: nightly-{X-Y}
  cron: {M} {H} * * *
  steps:
    test:
    - as: {X-Y}-gap-analysis
      commands: |-
        set -euo pipefail
        mkdir -p ${ARTIFACT_DIR}/rosa-gap-analysis-reports
        export REPORT_DIR=${ARTIFACT_DIR}/rosa-gap-analysis-reports
        export OPENSHIFT_VERSION={X.Y}
        export OCM_CLIENT_ID=$(cat /var/run/ocm-credentials/sso-client-id)
        export OCM_CLIENT_SECRET=$(cat /var/run/ocm-credentials/sso-client-secret)
        export OCM_URL=stage
        ./scripts/gap-all.sh
      credentials:
      - collection: rosa-e2e
        group: gap-analysis
        mount_path: /var/run/ocm-credentials
      from: src
      resources:
        requests:
          cpu: 100m
          memory: 200Mi
```

## Slack report

Call `send_response(mode="report")` with Slack `mrkdwn`. Keep it concise:

```
*ROSA Gap Analysis Job Sync — {Mon D, YYYY}*
• Opened: <{pr_url}|Add nightly-{X-Y} gap-analysis periodics> — {versions with cron slots}
• Skipped (PR already open): {N}
• New major skipped (manual): {N} — OCP {major}
```

When there is nothing to onboard:

```
*ROSA Gap Analysis Job Sync — {Mon D, YYYY}*
• No y-streams to onboard. :white_check_mark:
```

Omit lines whose count is 0.

## Constraints

- Never modify the entry template. Substitution of `{X-Y}`, `{X.Y}`, `{M}`, `{H}` is the only permitted edit.
- Never hand-write or hand-edit `ci-operator/jobs` content — generators only.
- Never push to `openshift/release` directly; push to the fork. Never force-push.
- One open job-sync PR at a time. Skip if it already exists.
- Never auto-merge. Humans `/lgtm` and `/approve`.
- Do not modify the health-report or MCC autofix tasks.
- `send_response()` ends the turn — no tool calls after it.
