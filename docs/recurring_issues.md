# Recurring Engineering Decisions

This file records defects fixed more than once in this repository, especially
where a later simplification removed the fix. Every entry is a permanent
invariant: a change that weakens one needs a failing regression test and an
explicit replacement design first.

Five classes are regressions: `C1` (host gate), `C2` (client IP), `C3` (SQLite
hot copy), `C5` (bounded output), and `C9` (simplification). Four were never
established: `C4` (restore isolation), `C6` (lock/state/supervision), `C7`
(input audit), and `C10` (backup invocation identity). `C8` was partial: a
mooted pin, no validation, no ignore file.
The recurring pattern is not only missing code; it is removing an existing
invariant while optimizing line count. Commit identifiers below are evidence,
not exceptions to the rules.

Audit baseline: every commit reachable through `c89f160` on 2026-12-02,
extending the previous baseline at `0481d3b`. Every later round must extend that
audit to every commit reachable at its start. The count is not written here: it
changes the moment the commit recording it merges, so `scripts/round_open.py`
derives it, and `--require-closed --entry "$BASE"` fails the PR whose baseline
has not reached the branch it lands on.

The chain is checked, not just recorded. A hash is cheap, so pasting a newer
one closes the gap exactly as well as auditing a commit; `scripts/round_open.py`
therefore requires the baseline to descend from the one named here, and exits
`4` when the predecessor is missing and `2` when it does not resolve or is not
an ancestor. Restarting or forking the chain is what would silently drop the
commits in between from every later round.

Both hashes are still written in one edit, so on its own the document only
certifies itself. With `--entry`, the predecessor must also be the baseline
recorded in this file at the base commit, and a base that records none exits
`5`. The pair is then compared against the branch the pull request lands on
instead of against itself.

## Target-Mode Prompt

Every new, resumed, review, optimization, scoring, release, and post-merge round
starts with this gate. The procedure itself lives in
`docs/target_mode.md`, and `python3.13 scripts/round_open.py` prints the skeleton
so no round opens from memory. Build one evidence row per class below containing
the history classification, authoritative guard, positive, boundary and
negative evidence, a named mutation control, and the observed result. Run the
named mutation control and prove that removing the guard changes the outcome.
If a row is failing, unverified, or shows a guard weakened by simplification,
repair the invariant in the same round before other work. `validate` reads the
matrix out of the pull request body and fails on a missing class, column, or
cell, so the skeleton cannot be left as shipped. Do not optimize,
score, merge, deploy, or claim completion while any row lacks evidence or has an
unclassified residual. Record the matrix in the PR or final report without
creating per-round files. The matrix is a review artifact, not a score: a
passing row requires observed command or test output.

The matrix covers the round's own commits and nothing else. Commits that are
already on `main` have no row here, so the same `validate` step also runs
`python3.13 scripts/round_open.py --require-closed --entry "$BASE"` and fails
when the audit baseline has not reached the pull request's base commit.
Reporting the owed count was advisory before: a round could read it, merge
anyway and hand the debt onward. The gate is what makes the baseline a rule.
The count past `HEAD` is not the gate, because the round's own commits are
always past the baseline by design.

`未验证` with a reason stays legal, except on a class whose `Authority:` file
the pull request itself edits: `validate` passes the changed file list to
`scripts/pr_matrix.py --touched` and that row must carry a real observation.
The diff is the one chance to check that guard.

## Every-Round Goal Gate

Before any other audit, optimization, scoring, or completion work in a round,
scan every recorded failure class below against the current implementation and
run its regression gate. For each class, trace reachable history with
`git log -S` and `git log -G`, then classify it as never fixed, regressed after
simplification, or partially fixed, and identify the one authoritative
implementation.

- If history shows a regression or a weakened invariant, restore that invariant
  in the round's first patch before unrelated optimization. Do not combine that
  patch with line-count reduction.
- Check every execution path that reaches the invariant, not only the path named
  in a previous fix. A guard on preflight, one command, or one caller is partial
  until all equivalent paths enforce it.
- Every class on every round must have positive, boundary, negative, and
  mutation-control tests. Run the named mutation control and verify that it
  fails when the authoritative guard is removed.
- Update the affected History, Final decision, and Regression gate when
  evidence changes.
- No score or completion claim is valid while any recorded gate is missing,
  failing, or unverified. An accepted residual stays explicitly open and never
  counts as passing.

## Host Policy And Health Escape

History: `5471baa` introduced `@outside_domain` plus a Caddy-answered `/health`,
`7856ff0` repaired the empty-value crash, `2552bc6` switched to
`@allowed`/`host(...localhost)`, `0ea83e3` switched to `@denied` plus `respond`,
and `a839ef2` rewrote it again while deleting `/health`. `3ec25bd` then pointed
the Fly probe at a path that needs the application.

Final decision: exactly one host matcher exists, in one ordered `route` chain
that also carries the health escape. An empty or blank `CADDY_DOMAINS` is
unset so the same matcher evaluates to allow-all; a non-empty value matches
each listed bare DNS name exactly; everything else answers 403 with the full
security header set. `/health` is answered by Caddy and never reaches the
application, so the Fly probe survives a dead app and a denied host.

Authority: `config/Caddyfile:@health`, `config/Caddyfile:@denied`, and
`scripts/entrypoint/config.sh:normalize_caddy_domains`.

Mutation control: `tests/runtime_smoke.py:check_host_policy` (health moved after
the gate, headers moved into the backend, `unset` removed).

Regression gate: unset, empty, and blank allowlists allow every host; a single
name, a space-separated list, upper case, and a denied host behave exactly;
denied responses keep every security header; the probe answers 200 with headers
for a denied host; a trailing dot in configuration is rejected; an empty value
without the `unset` stops Caddy adapting.

## Client IP Attribution

History: `5471baa` used `CF-Connecting-IP`, then `Fly-Client-IP`, then
`remote_host`. `0ea83e3` and `a839ef2` reduced it to `Fly-Client-IP` only, so a
Cloudflare request degraded to the edge address; `fd86130` restored the chain.

Final decision: one ordered fallback, `CF-Connecting-IP`, then `Fly-Client-IP`,
then the remote peer. An empty value falls through instead of being forwarded.
Headers are only read from trusted peers, so a client-supplied copy is not
believed. `X-Real-IP` and `X-Forwarded-For` carry the same single-hop value.

Authority: `config/Caddyfile:client_ip_headers` and `config/Caddyfile:header_up`.

Mutation control: `tests/runtime_smoke.py:check_client_ip` (Cloudflare hop
removed).

Regression gate: all three sources present, only the Fly header, only the remote
peer, all three empty, and a forged client header are covered, plus the
single-hop assertion on both forwarded headers.

## Consistent SQLite Backup

History: `0066949` and `9972497` used `sqlite3 .backup`, `PRAGMA
integrity_check`, and excluded the live files. `5471baa` deleted the copy and
shipped the live `kuma.db` with its sidecars; `e4fc3e5` restored the checked copy.

Final decision: the backup takes a `.backup` snapshot, proves the copy with a
single `ok` from `integrity_check`, and only then runs the backend. The live
database and its `-journal`/`-wal`/`-shm` sidecars are excluded. Any failure
aborts before the backend and records no success time; the temporary copy is
removed on success and on failure. The active top-level `/app/data/error.log`
is excluded as diagnostics rather than application state; ordinary data files
under `/app/data` remain in the snapshot.

Authority: `scripts/restic.sh:sqlite_snapshot` and
`scripts/restic.sh:sqlite_check`.

Mutation control: `tests/runtime_smoke.py:check_sqlite_consistency` (live files
and the application error log backed up directly).

Regression gate: a healthy database yields an `ok` check, a corrupted one aborts
without calling the backend, the snapshot contains no live file or application
`error.log`, an ordinary data file remains present, and the temporary copy never
survives either outcome.

## Restore Isolation And Confirmation

History: never established before this round; `restore` always overwrote
`/app/data` in place with no drill and no confirmation.

Final decision: the drill extracts into an isolated scratch directory,
validates SQLite there and then boots an isolated Uptime Kuma against a copy of
the restored database. The boot copy deactivates every monitor before launch,
so restored production state cannot execute checks or emit notifications. The
drill requires `/` to return `302`, stops the process with a bounded TERM/KILL
sequence and removes the app copy and log. In-place restore requires
`RESTORE_CONFIRM=yes`, refuses a symlinked or non-regular live database, stages
through `.restore`, and copies the current database to `kuma.db.previous` with
`.backup` before the swap, so a restorable previous state survives it. Stale
sidecars are dropped only at the swap, and a failed stage never touches the
live file.

Authority: `scripts/restic.sh:restore_test`,
`scripts/restic.sh:verify_restored_app` and `scripts/restic.sh:restore`.

Mutation control: `tests/runtime_smoke.py:check_restore_isolation` (drill
retargeted at the live data directory, then the boot check removed so a bare
database passes integrity checking).

Regression gate: isolated drill, missing confirmation refused, symlink refused,
non-regular file refused, a consistent non-application database rejected, a
valid database starts the app and answers `/` with `302`, copy failure leaves
the live database intact, and the rollback copy holds the pre-restore state
after a successful swap.

## Bounded Diagnostics

History: `1a9d3bb` used `tee -a` with no cap. `5471baa` and `a839ef2` rewrote
`log()`/`run()` between the crontab and the script while capture stayed
unbounded in shell memory; `e4fc3e5` restored trimming only before a backup, so
a failure after backend work was downgraded to a warning and still recorded as
success.

Final decision: output is bounded at capture time with `tail -c`, bounded again
before it is persisted, and the log file is replaced atomically inside its byte
cap. The per-file and per-directory caps are independent safeguards checked
before work and again after backend work. Capture, trim, and write failures
abort and record a failure instead of producing a false success. The
application has a separate unbounded writer: Uptime Kuma 2.5.9 opens an append
stream for every error and never rotates `/app/data/error.log`. That file is
excluded from snapshots but shares the small data volume; on 2026-11-10 it
reached 441 MiB and 5.93 million lines on a 974 MiB volume. Every non-library
`restic.sh` invocation therefore retains only the newest
`RESTIC_ERROR_LOG_MAX_BYTES` (default 8 MiB, maximum 64 MiB) before config and
backend work. The replacement uses a sibling temporary file and preserves the
latest tail; an exact-cap file is untouched, while symlinks and non-regular
paths fail closed.

Authority: `scripts/restic.sh:trim_logs`, `scripts/restic.sh:write_log_entry`,
`scripts/restic.sh:log`, and `scripts/restic.sh:trim_error_log`.

Mutation control: `tests/runtime_smoke.py:check_bounded_diagnostics` (persist-time
truncation removed, capture-failure guard removed, write-failure guard removed,
the post-run guard disabled, then the application-log call disabled). A broken
`tail` only fails the first stdin capture, so removing that guard is what turns
the same run from exit 2 into a false `ok`; the write control fails only
`mktemp` and proves the same downgrade for persistence. The truncation control
compares the mutated log against the guarded one in the same run, not against a
byte count: the entries carry timestamps, so a literal count measured its own
clock as much as the guard. With the application-log call disabled, a backup
still reports success while the diagnostic file remains above its configured
cap.

Regression gate: oversized output, a failing `tail`, an unmaintainable directory
before work (backend never called), an unmaintainable directory after work, and
a failing log write all fail closed inside their cap. Oversized application
diagnostics retain the newest bytes at the configured cap, an exact-cap file is
unchanged, and a symlink or non-regular diagnostic path stops the run before
the backend.

## Backup Invocation Privilege

History: never established before this round. `bf82d33` scheduled `/restic.sh`
under the unprivileged service table while Fly SSH still defaulted to `root`;
`75b410e` made an unmeasurable log directory fail closed. A manual read then
created mode-0600 root-owned logs under `/var/log/restic`; the next scheduled
backup could not measure them, failed closed during log maintenance, and
created no snapshot. The operator command that looked harmless disabled the
backup path.

Final decision: every non-library `restic.sh` invocation requires an
unprivileged user, and the documented Fly command uses `-u node`. Backup tests
stage the image as root but execute the product path as `node`, matching the
scheduler instead of hiding an identity mismatch.

Authority: `scripts/restic.sh:require_unprivileged`; the service table in
`scripts/services.sh` keeps the scheduled product path unprivileged.

Mutation control: `tests/runtime_smoke.py:check_process_supervision` removes the
identity guard and proves that the same root invocation no longer returns the
authoritative exit 2. The same control proves the service-user path reaches
normal validation as `node`, and that `RESTIC_LIB_ONLY=1` still permits the
root-run configuration tests.

Regression gate: root execution is rejected with exit 2 and a specific
remediation message; library sourcing remains available to configuration tests;
actual backup, restore, freshness, and diagnostics cases run as `node`.

## State, Lock And Process Supervision

History: never established before this round. `restic unlock ... || true` hid a
stale lock, `@hourly` could overlap itself, and `overmind` restarted a dead
application while leaving a dead proxy dead. Nothing watched the age of
`last_success` either: a schedule that stopped firing, a rotated marker, or a
clock jump left a green status file next to a backup that was days old.

Final decision: one `flock` decides concurrency and only the holder publishes
`running`; a skipped run exits 3 without touching the marker. Missing,
unreadable, oversized, non-regular, stale-running, and in-flight states stay
distinct and none of them blocks the next run. Status writes rename a sibling
temp file, so a failure keeps the previous marker. One supervisor owns the
process table: Caddy and the scheduler restart after a validated positive
delay, and an application exit stops the container so Fly recovers the machine.
A missing `flock`, a rotated marker, or a clock jump must not silently age the
last success: every run derives the age from `last_success` and warns plus mails
once the age reaches `RESTIC_STALE_HOURS` (default 26, bounded to 8760). The age
is derived state rather than another marker, so one success clears it, a first
run with no history stays quiet, and a backwards clock never warns.

Authority: `scripts/restic.sh:write_status` and `scripts/services.sh:supervise`.
Staleness lives in `scripts/restic.sh:stale_backup`, called once from `main`
after `load_status` and `initCfg` (so the mailer is configured); its window is
bounded by `require_bounded_int`.

The advisory is only reached when something else runs, so a scheduler that
died with the application stayed silent by construction. The schedule itself is
therefore part of the guard: `scripts/restic.sh:check_freshness` re-runs the
same comparison as its own job at `:55` every hour and fails closed instead of
warning, while `config/crontab` keeps `backup` (`:25`), `check-freshness` and
the monthly `restore-test` as three separate duties, each off minute zero.
`check_freshness` never stamps `last_success`, so a passing check cannot launder
a stale backup.

Mutation control: `tests/runtime_smoke.py:check_lock_and_state` (in-place status
write, stale call removed, freshness comparison disabled) and
`tests/runtime_smoke.py:check_process_supervision` (restartable application,
non-restartable proxy); `tests/test_recurring_gate.py:test_restic_schedule_covers_backup_freshness_and_drill`
collapses the schedule, moves a job to minute zero, and downgrades the drill.

Regression gate: a held lock skips, an unusable status path fails closed, a stale
running marker, an unknown state, an oversized marker, and a symlinked marker all
recover, a failed rename keeps the old marker, a forced Caddy or scheduler exit
returns with a new pid and a logged backoff, the proxy serves again, an
application exit stops the container, and a zero or malformed delay fails closed
before any service starts. The stale window has its own cases: 30h warns and
mails, exactly 26h warns, one second under stays quiet, no history stays quiet,
and `0`, a fractional value, and an over-limit value fail with exit 2 naming the
variable. Removing the call leaves a stale backup silent while the run still
succeeds. The gate adds its own cases: 30h and exactly 26h both exit 2 with
`state=failed` and one mail, one second under passes, a first run passes, and a
future stamp stays quiet; disabling the comparison turns the fresh case red.
The crontab must keep exactly the three duties, both hourly jobs off minute
zero, and the drill pinned to day 1.

## Address And Secret Input Audit

History: never established before this round. `CADDY_DOMAINS`,
`RESTIC_REPOSITORY`, `HEALTHCHECK_URL`, and the `SMTP_*` values were spliced
into Caddy, restic, and `msmtprc` unvalidated, so a newline injected a config
line and an IP-shaped host silently never matched.

Final decision: one DNS host rule and one HTTPS URL rule are shared by every
call site, with an absolute path or unambiguous `s3://` rule for the restic
target. SMTP values may not span lines. A username requires a password and a
password a username. `SMTP_PORT` is a whole number in 1-65535 with both ends of
the range as boundary cases; the guard is an explicit `if` because
`test && test || fail` is not if-then-else. All of it runs at start-up and fails
closed.

Authority: `scripts/entrypoint/config.sh:valid_dns_name`,
`scripts/entrypoint/config.sh:validate_https_url`, and
`scripts/entrypoint/config.sh:validate_smtp`.

Mutation control: `tests/runtime_smoke.py:check_address_audit` (numeric host
guard removed, `//` segment guard removed, SMTP pairing guard disabled, port
upper bound removed).

Regression gate: legal names, digit-bearing labels, IPv4 in dotted, short, and
hex form, bracketed IPv6, userinfo, an empty S3 segment, a relative path, and a
newline are all covered as accepted or rejected, as are a lone username, a lone
password, and a complete credential pair. Ports 1, 587, and 65535 are accepted;
0 and 65536 are rejected; dropping the upper bound makes 65536 pass.

## Supply Chain And Public Surface

History: `f11e477`, `35ad898`, `74565b0`, `9972497`, and `133ee5d` each swapped
a mutable base tag (`nightly2-rootless`, `2`, a beta) with no digest, and the
scheduler had no checksum. There was no validation workflow, no `.dockerignore`,
and `.env` was committed. Each gap is closed in this round.

Final decision: the base image is pinned by index digest and the downloaded
scheduler by per-architecture sha256 verified before use. Deployment names the
exact amd64 manifest digest produced by a build that passed `validate`;
`fly.toml` carries no image, and its `app` is the single recorded application
name that CI resolves and passes as `-a` to both the deploy and the verifier.
Every workflow action is pinned to a 40-character commit instead of a movable
tag, and keeps its release as a trailing comment so the pin stays reviewable.
Validation is a required check. That requirement lives in branch protection,
not in the repository, and `GITHUB_TOKEN` cannot read the rule (there is no
`administration` scope), so the rule is recorded in
`docs/branch_protection.json` and compared by `scripts/branch_rule.py`. A
`validate` job rename would otherwise leave a context nothing ever satisfies
and block every merge. Tracked files and reachable history carry no real
domain, bucket, token, or machine identifier.

The recorded rule also carries `strict`. Recorded as `false` on 2026-10-30, it
let a green check earned on an older base satisfy the requirement, so the
commit that merged was never validated against the commit it ran on. Final
decision: `strict` is `true`; a stale branch must update and re-run before it
merges.

Builds publish provenance attestations. They land in the same index as
`unknown/unknown` children, so the digest step filters on both architecture and
OS and requires exactly one match; the deploy image therefore stays a real
linux/amd64 image manifest, never an attestation.

Vulnerability and inventory history: the build was smoke-tested and deployed
after validation, but nothing inspected the image it was about to run and no
SBOM was retained. Final decision: `scan` consumes the exact amd64 manifest
digest recorded by `build`, generates a CycloneDX SBOM for that digest, and
runs two Trivy passes against it. The complete HIGH/CRITICAL inventory is
report-only and uploads SARIF; a second actionable pass fails on HIGH/CRITICAL
findings with a fixed version. This split is deliberate: the release 84 image
snapshot has 403 open Trivy code-scanning alerts, 9 critical and 394 high, all
with an empty `Fixed Version`, so making unfixed advisories blocking would keep
every build permanently red without providing a remediation. The SBOM artifact is
named from the digest and carries `sbom-image.txt`, so it cannot be silently
attached to a different image. `deploy` needs both `build` and `scan`; a failed,
missing, or report-only actionable pass therefore cannot deploy. Manual
dispatches may exercise this path on a feature branch, but deployment stays
restricted to `main`.

Runtime dependency history: the release image shipped the full npm installation
tree even though the application never installs packages at runtime. A Trivy
scan of the hardened image found no HIGH/CRITICAL findings under the Node.js
application target, but the npm bundle and stale lock metadata made the image
look larger and more vulnerable than the reachable surface. Final decision:
the build backports the pinned runtime clients, removes the generated root
lockfile and package-shipped historical lockfiles, then deletes
`/usr/local/lib/node_modules/npm` plus the `npm` and `npx` wrappers. The hidden
`node_modules/.package-lock.json` stays because it records the installed tree;
the application dependencies and that metadata remain loadable. On 2026-11-01,
Trivy 0.70.0 reported `Node.js: 0` and the actionable gate exited `0` for
`uptime-kuma:security-test-v3`.

On 2026-11-07, the natural upstream-update run merged the dependency bump and
immediately dispatched the publish workflow, whose actionable Trivy gate found
`/usr/bin/cloudflared` still embedding `golang.org/x/net v0.61.0`; the fixed
`v0.62.0` release made the HIGH finding blocking. The binary came from the
inherited Debian package, so changing npm pins could not repair it. Final
decision: purge that package, remove `/usr/bin/cloudflared` even if unmanaged,
and compile `2026.10.7` from commit
`872b241f94871665c1c157adefcf90c11f0ead96` with a checksum-pinned Go compiler and
source archive. The build requires `golang.org/x/net v0.62.0`, executes the
resulting binary's version command, and reads its embedded build metadata before
the image can reach the actionable scan. This keeps cloudflared's runtime
feature while preserving the required Trivy gate.

On 2026-11-10, the paginated code-scanning API reported 403 open alerts for the
release 84 image (`4c56ccd`, analysis `2139163606`): 9 critical and 394 high.
Every alert had an empty `Fixed Version`, so the actionable pass remained
report-only for this inherited Debian 12.15 set while still failing on any
future fixable HIGH/CRITICAL package. The nine critical alerts were assessed
without closing or suppressing them:

- `CVE-2023-45853` (`zlib1g` 1:1.2.13.dfsg-1) only affects MiniZip. The runtime
  package has no MiniZip API path observed, and the Node binary does not link
  the vulnerable system library.
- `CVE-2025-7458` (`sqlite3` and `libsqlite3-0` 3.40.1, plus bundled SQLite
  3.41.1) requires the attacker to execute arbitrary SQL. No public raw-SQL
  endpoint was found and existing database calls are parameterized; continued
  query review remains mandatory because the bundled engine is in range.
- `CVE-2026-102267` and `CVE-2026-102268` (`python3-jwt` 2.6.0) require unsafe
  JWT key substitution or redirect handling. The repository imports no Python
  JWT module and the application is Node.js.
- `CVE-2026-6653` (`libxml2` 2.9.14) requires malformed XML entity parsing. The
  application has no observed path that feeds untrusted XML to system
  `libxml2`.
- `CVE-2026-58016` (`libglib2.0-0` 2.74.6) requires malformed D-Bus
  introspection XML in `g_dbus_node_info_new_for_xml`; no D-Bus parsing path
  was observed.
- `CVE-2026-40469` (`gawk` 5.2.1) affects 32-bit builds, while the deployed
  image is `x86_64`. `CVE-2026-40468` needs crafted awk input; repository awk
  programs consume internally generated build or backup data, not public HTTP
  input.

This is a reachability assessment, not a fix or risk acceptance. The nine
critical alerts remain open. The image already runs `apt-get dist-upgrade` on
every build, and a Debian or Node-base major jump is not justified until fixed
package metadata exists because it changes native-library and runtime
compatibility. The weekly rebuild remains the detection and remediation path.

Deployment-credential history: the publish path could start a release with an
expired or missing Fly token, and the notification action treated a missing
webhook as a successful skip. The failure therefore surfaced only after a
deploy had already begun, or not at all. Final decision: Automation Health's
scheduled and manual runs require an app-scoped `FlyV1` token, a
timezone-qualified expiry marker between 30 and 90 days away, and an HTTPS
webhook. The checker emits only generic errors and never echoes either value.
A watched workflow's own always-running notifier is the sole external alert for
that source failure; Automation Health does not duplicate it. The credential
guard lives in `scripts/check_automation_credentials.py:check` and
`.github/workflows/automation-health.yml:Deployment credentials are present and within policy`.

The publish workflow also carries one weekly `schedule`, so a base-image or
OS-package fix can ship without a code change. Scheduled runs use `main` HEAD
and traverse the same validate -> build -> deploy chain.

Docker layer cache history: the first rsync security update after the weekly
probe was published was found by Trivy, but the production build replayed its
old `apt-get dist-upgrade` layer from `type=gha` cache and shipped the vulnerable
3.2.7 package. The scanner correctly blocked deployment. Final decision:
production, tag, manual and scheduled builds set `no-cache: true` through the
non-PR expression; pull-request builds may use cache for feedback. A mutation
test removes or disables that setting and proves the gate turns red.

Scheduled automation history: the weekly cron rebuilt unconditionally, so an
image that was already current still cost a full build and a deploy, and every
such deploy moved `latest`. Final decision: `rebuild_check` probes the published
`latest` image through `scripts/rebuild.sh:count` and the build job continues
only on a positive, well-formed upgrade count. A zero count skips the chain, so
the deploy stays on the last verified digest. Probe failure, a malformed count,
and an unresolvable `latest` fail closed instead of reading as "no changes".
Push, tag, and manual events are real changes and bypass the probe.
The probe is otherwise only reachable on Mondays, so `workflow_dispatch`
carries a `mode` choice: `force` (default) publishes unconditionally and `probe`
runs the scheduled decision, which keeps the skip path exercisable on demand.

Moving pins had no scheduled owner either. The base-image version and digest,
the supercronic release, both architecture checksums, and the explicit direct
Node.js runtime packages could stay stale even while every workflow was green.
Final decision: `upstream-updates.yml` resolves those values daily through the
bounded, tested `scripts/upstream_deps.py`, rewrites only `Dockerfile`, pushes
`deps/upstream`, waits for the held `validate` run on that exact SHA, and
merges a stable upgrade after approving and passing that run, matching the
Vaultwarden delivery model. The
PR is created with `GITHUB_TOKEN`, which leaves its synthetic `pull_request`
check approval-required. The workflow first verifies that the PR changes only
`Dockerfile`, identifies the expected held check for the exact pushed SHA, and
approves only that run through its scoped `actions: write` permission. It then
waits for the real validator to succeed and requires branch protection to
report `CLEAN` before merging. Natural run `42597059408` exhausted the former
five-minute lookup without the held check appearing, so the workflow now polls
for up to 30 minutes. Natural run `42795296782` then approved the held check,
but its security contract still replaced a hard-coded `ws@8.22.1` even though
PR #122 had moved the pin to `8.22.2`; the mutation now derives the current pin
before downgrading it. Public metadata and asset reads make three bounded
attempts with `2s`/`4s` backoff for `429`, `500`, `502`, `503`, `504`, and
transient network failures; permanent `4xx` failures remain immediate. No PAT,
replacement dispatch, `--admin` merge or
synthetic success is accepted. The approved run must complete successfully; a
missing held check, a failed validator, a non-clean merge state, or a moved head
fails closed. The
resolver keeps the four installer-only `tar` overrides equal to the direct
`tar` pin. An npm pin already ahead of the registry's `latest` is retained
instead of being rolled back. A prerelease or downgrade stays open with
`needs-review`; major npm updates are not rejected by version number alone and
must pass the full image/runtime gate before merging. The merge explicitly
dispatches `ghcr.yaml`, because a push made with `GITHUB_TOKEN` does not
create a workflow-triggering event.

An automated update still needs an owner when its own schedule disappears.
`upstream-updates.yml` and `automation-health.yml` therefore watch each other
through `scripts/check_schedules.py`, while also checking the weekly publish,
drift, and cleanup schedules. A workflow cannot observe its own disabled state,
so checking itself would have looked like coverage without being coverage.
For a workflow that has never completed on schedule, GitHub's workflow
`updated_at` is not a safe onboarding anchor: it can remain years stale after a
schedule edit. The checker therefore walks recent commits for that workflow
file, reads the changed patch, and renews grace only for a commit that actually
adds or removes `schedule` or `cron`. A recent documentation edit cannot mask a
dead schedule. A missing recent schedule-changing commit and malformed commit
or patch data both fail closed, regardless of the workflow metadata timestamp.
The first implementation queried only successful scheduled runs. When both
mutually watching workflows were red, neither could produce the success the
other required; the recovery path itself deadlocked because no schedule line
had changed. Final decision: liveness is the newest completed scheduled run,
whatever its conclusion. The run's own failure and notifier remain the failure
signal, while an overdue completion, disabled workflow, malformed conclusion,
and absent recent schedule-changing anchor still fail closed.
`.github/dependabot.yml` separately opens a grouped daily PR for immutable
action pins. `dependabot-automerge.yml` executes only trusted base-branch code,
validates every changed line through `scripts/validate_action_pin_update.py`,
waits for the required `validate` check, and then merges the PR directly. It
rejects logic changes, new paths, local actions, short refs, missing version
comments, incomplete pairs, and cross-hunk moves.

The bot Matrix exemption failed once after real execution: run `41692407805`
approved and ran the held `validate` check on PR #99, then failed because a bot
PR cannot author a human `## Matrix`. Final decision: the required check owns
the scope proof before it skips Matrix. A same-repository Dependabot PR must
pass the same API-diff validator used by auto-merge, loaded from the trusted
base revision; a `github-actions[bot]` PR must come from `deps/upstream` and
change exactly `Dockerfile`. Removing the repository, branch, file or diff guard
fails `validate`; the normal image and runtime gates still run afterwards.
Neither bot receives a general skip.

Publication history: the metadata step used to write `latest` before the image
existed, so the mutable tag moved even when the digest smoke test, the deploy,
or the readiness verification failed; a cancelled run left it on an unverified
image. Final decision: the metadata step publishes only
`build-<run>-<attempt>`. Once the deployment verification passes, that exact
index is retagged as `latest` and re-read, and both the index digest and its
linux/amd64 child must still equal the recorded values. A failed, cancelled, or
unverified build therefore leaves `latest` on the last verified image.

Pruning cannot be left to a bare cron either: GitHub disables a scheduled
workflow after a long quiet period (observed state: `disabled_inactivity`), so
the package grows without bound while the job looks configured. Cleanup
therefore also runs on every `main` push, shares the publish concurrency group
so it queues instead of deleting a `build-<run>-<attempt>` tag mid-verify, and
keeps a window long enough for a stalled review plus `keep-n-tagged` as a floor.

Sharing that group cuts both ways: the cleanup job holds it for as long as it
runs, so an unbounded cleanup queues every publish behind it — and a job with no
`timeout-minutes` inherits six hours. Final decision: the cleanup job carries an
explicit `timeout-minutes` of at most 30 and a pinned `ubuntu-24.04` runner, so
the hold is bounded and the runner image cannot move under the action without a
commit. `28053c3` added the shared group and left both out; the regression test
caught it as a missing guard rather than a taste question.

The listener port is part of the same surface: the container runs Caddy as the
unprivileged `node` user, and a Fly machine refuses `bind :80` with EACCES while
local Docker Desktop allows it. Every local gate therefore stayed green and the
first real deploy timed out on a crash loop. The listener, `internal_port` and
the health-check port are one unprivileged value (8080).

The deploy trigger is surface too. `push` rebuilt and redeployed on every
documentation or test edit, so three consecutive baseline bumps each moved
`latest` and restarted production for no image change. Final decision: the
`main` push trigger ignores exactly the paths that cannot reach the image
(`.gitignore`, `README.md`, `LICENSE`, `.github/**`, `docs/**`, `tests/**`,
`scripts/rebuild.sh`, `scripts/round_open.py`, `scripts/deploy_drift.py`) and
those paths must also be excluded from the build context, so the two lists
cannot silently disagree. `Dockerfile`, `fly.toml`, `config/**`, the entrypoint
scripts and `scripts/restic.sh`/`scripts/services.sh` stay deployable. GitHub
does not path-filter tag pushes, and `schedule` and `workflow_dispatch` never
see the filter, so releases and the weekly rebuild still publish.

CI is the only supported release path, but nothing proved that production still
matched it: a hand `fly deploy` builds the Dockerfile and reaches the machine
with no digest gate, and a promotion that silently never ran looks identical
from the outside. Final decision: `.github/workflows/deploy-drift.yml` reads the
newest completed release, every machine image and health, and the `latest`
amd64 child after every publish and daily, and fails on any difference. Each
machine must be `started`, report `host_status=ok`, and carry exactly one
`health` check in `passing` state. Fly's health check is answered by Caddy, so
the job also requires public `/health` to return `200` and `/` to return `302`
with `Location: /dashboard`; otherwise a live proxy could hide a dead Uptime
Kuma process. Every read is bounded, and an unreadable document exits `2`
rather than reading as "in sync". The redirect target is probed directly and
must return `200`; checking the `Location` string alone cannot prove that the
application route behind it answers. The detector is after the fact by design,
because a hand deploy cannot be blocked.
It runs on `workflow_run` rather than the push, because a release and a machine
move separately and reading between them looks like a broken app; the first
`main` push proved it by cancelling the publish run before any job started.
`workflow_run` names its source by workflow title, so renaming the publish
workflow without renaming the listener stops the check from ever being queued.
The job deliberately runs the default branch's own workflow, `fly.toml`, and
drift script. It never checks out `workflow_run.head_sha`; that SHA is event
metadata only, because executing event-selected code with registry and Fly
credentials is an untrusted checkout.

On 2026-11-07, scheduled drift run `42370206554` read a machine in Fly's
transient `replacing` state while the publish workflow was performing its
rolling update. The deploy-drift job now re-reads the release, machine, and
`latest` documents in a bounded 20-attempt loop and retries only that exact
`replacing` response. All other unreadable responses, including stopped,
unhealthy, mismatched, and malformed machines, still exit `2` immediately;
the retry cannot turn a real drift failure green.

Authority: `Dockerfile` digest/sha arguments,
`.github/workflows/validate.yml:validate`, and
`.github/workflows/ghcr.yaml:digest`, plus
`.github/workflows/ghcr.yaml:rebuild_check` with `scripts/rebuild.sh:count` and
`.github/workflows/ghcr.yaml:paths-ignore` with `.dockerignore`, and
`.github/workflows/deploy-drift.yml` with `scripts/deploy_drift.py:check`, and
`.github/workflows/ghcr-cleanup.yml:cleanup`, and
`.github/workflows/upstream-updates.yml:update` with
`scripts/upstream_deps.py:compare` and
`scripts/check_schedules.py:check_workflow`, and
`.github/workflows/dependabot-automerge.yml:validate-and-merge` with
`scripts/validate_action_pin_update.py:validate`, and
`.github/workflows/validate.yml:Automated dependency PR scope` with
`scripts/validate_action_pin_update.py:validate`, and
`.github/workflows/automation-health.yml:Deployment credentials are present and within policy`
with `scripts/check_automation_credentials.py:check`.
The recorded branch rule is `docs/branch_protection.json`, read by
`scripts/branch_rule.py:compare`.

Mutation control: `tests/test_recurring_gate.py:test_privacy_mutation_detects_planted_identifier`,
`tests/test_recurring_gate.py:test_digest_mutation_allows_mutable_base` and
`tests/test_recurring_gate.py:test_latest_is_promoted_only_after_verification`;
`tests/test_recurring_gate.py:test_container_security_mutations_turn_red`
removes the cloudflared package purge, Go/source checksums, x/net override and
embedded-build assertions independently and proves each missing guard turns
the runtime contract red;
`tests/test_deploy_drift.py:DeployDriftMutationTest` removes the machine-state,
host-health and passing-health guards independently and proves stopped,
unhealthy and failing inputs then read as `in sync`;
`tests/test_deploy_drift.py:test_public_probe_checks_the_application_not_only_caddy`
accepts a different root status and proves the application probe turns red;
`tests/test_deploy_drift.py:test_public_probe_reaches_the_dashboard_it_redirects_to`
changes the dashboard response to `302` and proves checking only the redirect
target string is no longer sufficient;
`tests/test_recurring_gate.py:test_deploy_drift_workflow_is_wired` replaces the
narrow `replacing` match with `true` and proves a retry that catches every
unreadable result fails the contract;
`tests/test_automation_credentials.py:test_webhook_anchor_mutation_turns_rejection_red`,
`tests/test_automation_credentials.py:test_timezone_mutation_turns_rejection_red`, and
`tests/test_automation_credentials.py:test_failure_output_never_contains_credential_values`
remove full-match, timezone, and secret-redaction enforcement;
`tests/test_recurring_gate.py:test_published_digest_is_scanned_and_sbom_bound`
replaces the digest with `latest`, makes the actionable Trivy pass report-only,
makes unfixed findings blocking again, makes the complete inventory blocking,
and removes the scan dependency independently;
`tests/test_recurring_gate.py:test_scheduled_rebuild_requires_package_drift`
executes the probe against fake `docker` output;
`tests/test_recurring_gate.py:test_upstream_updates_are_scheduled_and_gated`
controls the merge boundary, publish dispatch, and mutual watchdog links, and
`tests/test_recurring_gate.py:test_upstream_deps_resolves_and_rewrites_only_the_pins`
controls bounded resolution and the five-line rewrite, and
`tests/test_upstream_deps.py:test_compare_and_apply_do_not_downgrade_an_ahead_pin`
changes the registry target below the existing pin and proves compare stays
unchanged while apply refuses the rollback;
`tests/test_upstream_deps.py:test_transient_asset_failure_is_retried_before_success`
proves a `504` recovers on the next bounded attempt;
`tests/test_upstream_deps.py:test_permanent_http_failure_is_not_retried`
proves a `404` fails immediately; and
`tests/test_upstream_deps.py:test_transient_failure_retries_are_bounded`
proves the `2s`/`4s` sequence stops after three attempts.
`tests/test_upstream_deps.py:test_compare_and_apply_do_not_downgrade_ws_overrides`
proves the nested `engine.io-client` and `socket.io-adapter` overrides follow
the direct `ws` pin without allowing a downgrade; and
`tests/test_upstream_deps.py:test_divergent_ws_override_fails_closed` rejects a
nested override that drifts from that pin. The image contract
`tests/test_image_contracts.py:test_nested_websocket_clients_use_the_patched_ws`
proves both client resolution paths reach the patched `ws`; and
`tests/test_image_contracts.py:test_npm_cache_is_not_in_the_runtime` proves the
build-only npm cache is absent from the runtime image.
`tests/test_recurring_gate.py:test_container_security_mutations_turn_red`
derives the live `ws@` pin before forcing a downgrade, so a dependency bump
cannot silently remove that mutation. The same suite rejects deprecated,
prerelease, identity-drift, missing, unexpected, and divergent tar metadata,
then verifies the workflow carries the resolved package map into both compare
and apply, and
`tests/test_recurring_gate.py:test_schedule_checker_fails_closed` exercises a
disabled, stale, and future-dated workflow plus schedule-changing and unrelated
recent commits, and
`tests/test_action_pin_update.py:ActionPinUpdateTest` removes
the API-diff validator and the Dependabot matrix exemption;
`tests/test_recurring_gate.py:test_matrix_step_reads_the_pull_request_body`
removes the bot scope step, relaxes the repository/branch/file proof, drops the
Dependabot API-diff check, requires the `github-actions[bot]` matrix again, and
reorders the scope after Matrix;
the deploy verifier carries its own control that deletes the digest comparison. The
port invariant is controlled inside
`tests/test_recurring_gate.py:test_listen_port_is_unprivileged_and_matches_fly`,
which rewrites the listener back to 80 and drifts `internal_port` to 8081.
A bare SHA is immutable but unreadable, so each pin also carries its release as
a trailing comment. `tests/test_recurring_gate.py:test_every_action_is_pinned_to_a_commit`
locates the current checkout pin in the workflow, replaces it with a floating
tag, then deletes its version comment while keeping the SHA; only the matching
rule catches each mutation.
The required check is one of these reachability questions: renaming the
`validate` job, or the workflow that supplies half of its reported context,
leaves a requirement nothing can satisfy.
`tests/test_recurring_gate.py:test_required_context_names_a_real_job` resolves
every recorded context against the real jobs, and
`tests/test_recurring_gate.py:test_recorded_rule_matches_the_live_rule` runs
`scripts/branch_rule.py` over a live payload; renaming the job, mis-titling the
workflow, unbinding admins, emptying the list, or dropping a field each turns
red.
`validate.yml` is reachable two ways — standalone, and called from the publish
workflow — so a scope it declares must also be granted by the caller. Asking for
`pull-requests: read` inside the called file alone killed the whole publish with
`startup_failure`, zero jobs, while the PR-only run stayed green (run
`41080321915`). `tests/test_recurring_gate.py:test_caller_grants_every_permission_validate_asks_for`
compares the two blocks, and both the missing block and the missing scope turn
red.
The release path is also the only one Fly answers 5xx on independently of the
commit (observed twice: `failed to create release (status 503)` while reads
stayed healthy), so
`tests/test_recurring_gate.py:test_deploy_retries_only_transient_errors` pins a
bounded, digest-idempotent retry with a growing delay, a transient-only filter
and a fail-closed last attempt.
The trigger filter has its own control set in
`tests/test_recurring_gate.py:test_docs_only_changes_skip_the_production_build`:
removing the filter, ignoring an input the image is built from, and dropping a
still-needed context entry each turn red.
The retry only covers the step it lives in, so the toolchain must not depend on
the same service: the setup action resolved `latest` through a Fly-hosted
manifest and died there with 503 before any retry ran (run `40959357266`).
`tests/test_recurring_gate.py:test_flyctl_is_pinned_and_not_fetched_through_fly`
therefore installs the version-pinned GitHub release asset, verifies its sha256
and asserts the action is gone; a control re-inserts it, and another drifts the
asset name away from the pinned version.

Regression gate: the digest check rejects a mutable image, a tampered binary
fails the build, the deploy job needs `build` which needs `validate`, the
published digest is the amd64 manifest, and the history scan stays clean. The
scan gate requires the build digest for the SBOM and both inventory and
actionable Trivy passes, rejects a mutable tag, keeps all findings reviewable,
requires the actionable pass to exit non-zero, and makes `deploy` wait for
`scan`; each mutation turns its control red. A manual dispatch on a feature
branch can run the scan without unlocking a non-main deploy. The runtime image
contract separately proves `npm` and `npx` are absent, the hidden lockfile is
present, root and nested historical lockfiles are absent, and the pinned
application dependencies remain loadable. It also proves the distribution
cloudflared package is purged, the source commit and both archives are pinned,
the compiler cannot be auto-downloaded, and the resulting binary reports Go
1.27.3 with `golang.org/x/net v0.62.0` before Trivy runs. The
recorded app name matches the README and every `-a` in the deploy job, and
renaming it in one place, or documenting the deploy token for another app,
fails. The two verifier filters are executed
against fixture JSON: a stale release, an unfinished release, a stale machine
digest, a stopped machine, a critical, a missing or an unmatchable health check,
a bad host, and an undeployed app all reject, while the matching one passes.
Any non-SHA `uses:` reference fails with its `file:line`, and a single floating
tag is enough to reproduce it.
The digest filter requires both `amd64` and `linux` and an exactly-one result;
removing the filter makes an unfiltered index (image plus attestation children)
slip through the assertion.
Exactly one weekly cron entry is required with `* *` for day-of-month and month
and `1` for day-of-week; turning it into a monthly rebuild fails.
`latest` may not appear in the build metadata, promotion must follow the
verifier, and a re-read mismatch on either the index digest or the amd64 child
must fail; re-adding the metadata tag or dropping the comparison each turns red.
A scheduled run must probe the published image and skip the build on zero
upgrades; dropping the zero test or the numeric guard each turns red. Probe
output is counted only on `<name>/<suite> <version>` rows, so a clean image or a
`Listing...` banner alone never fabricates drift.
Cleanup must keep exactly one cron entry, keep the `main` push trigger, share
the publish concurrency group with `cancel-in-progress: false`, and hold an
`older-than` window of at least 7 days plus a `keep-n-tagged` floor. Dropping
the push trigger, giving cleanup its own group, or tightening the window to a
day each fails with its own mutation control. Because that shared group is held
for the whole job, the cleanup must also pin `ubuntu-24.04` and declare a
`timeout-minutes` of at most 30; the shipped `ubuntu-latest`-without-timeout
shape and a six-hour limit each turn the same test red.
The required check must name the real job and workflow it is recorded against,
and admins must stay bound. Renaming the job, mis-titling the workflow,
unbinding admins, emptying the context list, or dropping a field from the live
payload each fails on its own control. `strict` must be `true`: recording it as
`false` passes a stale green and fails on its own control.
Every permission `validate.yml` declares must appear in the calling job's block;
a scope added only to the called file is a `startup_failure`, not a red check.
The Caddyfile listener must be above 1024 and equal to both
`http_service.internal_port` and `checks.health.port`; moving the listener back
to 80, or drifting `internal_port` away from it, each fails on its own control.
An ignored path must also be absent from the build context and every `COPY`
source must stay triggerable, so the ignore list and `.dockerignore` cannot
diverge; a docs edit is required to stay filtered while `scripts/services.sh`
is required to stay admitted.
Drift is proven on fixtures, not on the live app: a matching triple is in sync,
a hand deploy is drift, a machine and its release disagreeing is unreadable, and
two amd64 children, an absent machine and an absent completed release all fail
closed. `tests/test_deploy_drift.py:DeployDriftMutationTest` removes the digest
comparison, the attestation filter and the release cross-check independently.
It has also caught a real one: a hand deploy of the previous digest failed the
next run with `DRIFT: …615bbab9… but latest is …964758a0…`, and the redeployed
digest turned the following run back to `in sync`.
The workflow must trigger on the publish completing, not on the push, execute
the trusted default-branch check without checking out the published commit, and
queue rather than cancel; dropping the trigger, restoring the untrusted `ref`,
or making the group cancel each turns its own control red.
`validate.yml` is both a `workflow_call` target and a standalone workflow, so
its concurrency group must include the workflow name: keyed only on the ref,
the nested copy and its standalone twin share a group under
`cancel-in-progress: true` and the publish run is cancelled before `build`
(observed: run `40904431995`, 3s, `build` and `deploy` skipped).

## Simplification Rule

History: `a839ef2` removed 177 lines in one commit and took the SQLite hot copy,
`/health`, and the Cloudflare hop with it. Log maintenance moved between crontab
and script three times without gaining a bound.

Final decision: line-count reduction is not evidence of quality. A
simplification may remove duplication only after authority boundaries,
fail-closed behaviour, bounded resources, atomic state, rollback paths, and the
negative control for each guard are preserved. This rule outranks further
compaction, and every class keeps its History, Final decision, Authority,
Mutation control, and Regression gate sections.

Authority: `tests/test_recurring_gate.py:assert_recurrence_contract`.

Mutation control: `tests/test_recurring_gate.py:test_contract_mutation_removes_authoritative_field`
and, for the matrix checks the file carries,
`tests/test_recurring_gate.py:test_matrix_parser_reads_a_real_body`, which
blanks each check in turn and asserts its ghost passes again.

Regression gate: the class set and all five fields per class are required, every
named reference resolves, every gate clause is present, and every existing
mutation control still turns red when its guard is removed.
