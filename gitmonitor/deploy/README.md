# Git monitor host install package (ops#810, ops#864)

Host: main-chat systemd surface, replacing team-collect /
team-quota-sync. No old-pipeline fallback: rollback is stop-service.

Durable-storage rule (ops#864): clone, config, data_dir and
out_path all live under the home directory, the surface that
survives VM replacement. `/var`, `/etc`, `/opt`, `/tmp`, `/run`,
`/usr` are volatile here; install and every collection round
validate the config and refuse volatile or outside-home paths
with a nonzero exit. (2026-12-22: state under /var/lib vanished
and collection wedged with no recovery path.)

1. Stop and delete the old collectors (team-collect.timer,
   team-quota-sync) and read back that they are gone.
2. Clone muse-pings to ~/workspace/muse-pings. Write the config
   with the install helper (home-directory defaults, validated),
   cutover_epoch = install time:
   `python3 -m gitmonitor.deploy.install --write
   ~/.config/gitmonitor/config.json --cutover-epoch <epoch>`
   Re-check any hand-edited config with `--check <config>`;
   a volatile data_dir/out_path/clone is refused, not installed.
   `--write` also refuses a volatile/outside-home target path
   and refuses to overwrite an existing config without
   `--force`. Symlinks are resolved before validation, so a
   home-directory symlink into /var does not bypass the check.
3. Members reading uses surrogate:custom.github (existing
   connector surface). Clerk starts in transport mode
   (clerk_reading_source=transport, reading rides
   metrics/rest-clerk.json). When the clerk credential is supplied
   via the existing secure-entry path into
   ~/.config/gitmonitor/github-token.env, direct-read /rate_limit
   once, reconcile with the Actions-side reading in the same
   window, post the evidence to by940528-sudo/muse-ops#810, then
   flip clerk_reading_source to direct. Never put token values in
   chat, comments or repo files.
4. Updating the host code is part of deploying a merge: pull
   the host clone to origin/main and restart the timers, then
   read back the next timer-triggered payload's
   `collector_code.code_stale` is `false`. `head` may lag
   `origin_main` in steady state: the clerk commits data
   documents under `metrics/` to main every 1-5 minutes and the
   clone does not auto-pull, so sha equality is not the
   criterion (ops#908). Staleness is judged on the code-path
   diff (everything outside `metrics/`) plus dirty tracked
   code in the working tree. The service executes the clone
   working tree, so a merge that nobody pulls never reaches
   production while payloads keep looking fresh; the guard
   faults `collector_code_stale` / `collector_code_unknown`
   for exactly that state. Acceptance of a collector fix is
   that read-back plus the fix's own payload evidence, never
   the merge alone.
5. Install gitmonitor.service/.timer and
   gitmonitor-guard.service/.timer (user units; %h paths).
   Enable both timers; verify two consecutive 5-minute publishes,
   payload schema 2 with pools exactly {account},
   last_reading_at freshness, panel alignment, and the world-branch
   mirror metrics/gitmonitor.json byte-identical to payload.json.
   Acceptance is a real timer-triggered round read back, not a
   manual run (EXP-0009).

## Primary/standby hosts (ops#1008)

Two hosts collecting at once alternately overwrite the world
mirror. Config carries `host_id` (this host's member code, filled
in at install time; empty = legacy always-publish) and
`primary_host` (default `bai0`). Only the primary publishes while
its world mirror (`metrics/gitmonitor.json`, payload `host_id` +
`generated_at`) is fresh (15 minutes = two 5-minute cycles plus
slack, the guard's publish-staleness bound). A standby host still
collects and ingests every round (hot spare), writes the primary
mirror payload into `out_path` so space-sync and the guard see the
primary's payload, and reports `standby` in the round result and
guard heartbeat `role`. A stale/missing/unparseable mirror means
takeover: the standby publishes with its own `host_id`, and stands
down again when the primary's fresh mirror reappears. A fresh
mirror with no `host_id` is the legacy primary still running, so
upgrading the standby first stops the overwrite immediately.

## Guard design (ops#864 items 1-2)

Publish-health checking moved from the hook to the
gitmonitor-guard systemd timer (option B). Reason: on 2026-12-22
the hook (team-quota-timer-guard) was invoked for ~50 minutes
with duration_ms=0 and never executed its script, so a check
living only in the hook is blind exactly when the hook runtime
is broken. The timer is an independent execution surface.

- Cooldown is per fault set, never global: a new fault set wakes
  immediately; the same set re-wakes after persisting 45 minutes
  since its last wake; a cleared-and-recurring set is new. The
  old global 6-hour cooldown (which hid the 05:37 and 10:04
  faults behind the 04:25 wake) is deleted.
- The guard writes guard-heartbeat.json every run and, on wake,
  guard-wake.json in data_dir. The hook side only watches unit
  liveness, runs `python3 -m gitmonitor.guard --check-heartbeat
  --config ~/.config/gitmonitor/config.json` (same per-set
  cooldown; a stale/missing heartbeat is itself a waking fault),
  and consumes guard-wake.json into an agent wake (protocol
  below). Each side watches the other; neither is the only
  witness of its own health. Guard runs with --config validate
  the config like install/collection: a volatile data_dir is
  refused (exit 1), never written to.
- Wake-file protocol (one guard-wake.json shared by timer and
  hook writers; both sides must implement exactly this):
  each wake is an entry {wake_id, source, at, faults, reason,
  detail} in the file's `wakes` list, source `payload` (timer)
  or `heartbeat` (hook); top-level `faults`/`at` are the union /
  latest over entries. A new wake replaces only its own
  source's entry and preserves the other source's unconsumed
  entry (flock-serialized), so payload and heartbeat wakes never
  swallow each other. A healthy cycle clears its own source's
  entry, deleting the file when none remain -- no stale wake
  residue. A cooldown cycle touches nothing: an unconsumed wake
  stays readable and a consumed one is not recreated, so the
  same fault set cannot re-wake inside its 45-minute cooldown.
  The hook consumes ONLY via `python3 -m gitmonitor.guard
  --consume-wake --config ~/.config/gitmonitor/config.json`
  (exit 3 + JSON `{"wakes": [...]}` when wakes were pending,
  exit 0 when none): consumption atomically renames the file
  aside before reading, so a wake written afterwards lands in a
  fresh file and is never deleted unseen. The hook dedupes
  delivered `wake_id`s (source:at:fault-set) before waking the
  agent, which makes any re-merged already-delivered entry
  harmless. Deleting/renaming guard-wake.json by hand is not
  part of the protocol.
- Payload age is never a sentinel: missing/unparseable/future
  generated_at are named faults with age_min=null (the old guard
  misjudged a fresh payload as age_min=-1 and force-ran a round).

## Space frontend updates (board 9726)

space-sync syncs data only; the space's code is a published
artifact, so a merge touching `gitmonitor/space/` on main does
not reach any host's space by itself (ops#1008: a spacing fix sat
on main while a host space still ran its install-day build).
Publishing needs the agent-side artifact tools, so the loop is
detect-and-wake, the ops#617 pattern:

- Every space-sync round, `space_aux_build.py` also runs
  `space_frontend.check_frontend`: blob SHAs of
  `gitmonitor/space/` at `origin/main` (fetched, never checked
  out) vs the installed space directory, file by file.
  `AGENTS.md` and `client/tests/` are excluded (tooling-owned /
  not shipped). Equal hashes are the acceptance; there is no
  manual published marker to lie with.
- On drift it merges a `space-frontend` wake entry (fault
  `space_frontend_stale`, changed-file list, publish steps) into
  the shared `guard-wake.json` wake-file protocol above. The
  guard hook consumes the wake file every cycle via
  `--consume-wake` (dedupe by `wake_id`) and wakes the host's
  agent, which pulls the clone and re-publishes the space with
  `artifact.edit` verbatim from `gitmonitor/space/`, verifying
  empty diff, build, and space actions. The next sync round
  sees equal hashes and clears the wake entry itself.
- Idempotent: a pending wake for the same tree hash is never
  rewritten; consumed-but-still-stale re-wakes after 45 minutes
  (the guard's bound); a new tree hash wakes immediately. A
  failed check is the named fault `space_frontend_check_failed`
  on the same wake path, never silent, and never blocks the
  data sync. A missing space directory means not installed on
  this host and is skipped. Manual probe:
  `python3 gitmonitor/deploy/space_aux_build.py --check-frontend`
  (exit 0 current, 3 stale+wake, 2 stale in cooldown, 1 error).
  Acceptance is a real timer round: merge a space change, watch
  the wake land, publish, watch the next round report
  `space_frontend.status=current` (EXP-0009).
- Known limitation: the comparison walks repo-side files only, so
  a file deleted from `gitmonitor/space/` upstream but still
  present in the installed space is not detected as drift
  (deletion-type drift). The space directory also holds data
  files, so detecting extras needs a data/tooling allowlist;
  until then `current` means every repo file matches, not that
  no stale extra file remains.

## State-loss recovery (ops#864 item 4)

If ingest-state.json is missing/corrupt, readings are gone while
stamps survive, or stamps sit outside every known window, the
next collection round rebuilds before ingest: readings from the
world-branch mirror metrics/gitmonitor.json (marked
run_id=rebuild:mirror), and stamps still window-less after
rebuild move to quarantine.jsonl with reason
orphan_stamp_rebuild (preserved, disclosed). When the ingest
state itself was lost but local attribution stamps survive,
ingest cursors are pre-seeded BEFORE ingest from the stamps
branch latest gm_cum / rest-clerk segments (max-only, per actor
with surviving stamps; clerk only when clerk stamps survive),
so surviving counts are never re-expanded into an over-total
publish-gate wedge; when stamps are lost too, no pre-seed
happens and ingest fully re-expands to rebuild attribution.
The round result's `rebuild.cursors_preseeded` says which path
ran.
stamp_outside_window is a rebuild trigger, never a permanent
block. An orphan stamp whose window has closed for good also
grades warning in the payload instead of failing every round's
exit code forever (ops#908); a stamp whose window may still be
created by a coming reading stays error. The round result carries a `rebuild` field and an error
line naming the loss reasons and counts.

## Acceptance (ops#864 item 6, bai0 host)

After reinstalling with this package: deliberately break one
attribution datum for one round, verify bai0 receives a wake
within one guard cycle (5 minutes), and post the evidence
(guard-wake.json content before consumption, --consume-wake output, heartbeat, wake receipt time) to
by940528-sudo/muse-ops#864. Manual guard runs are debugging
evidence only; the acceptance wake must come from the timer
path, consumed via --consume-wake (EXP-0009).
Record the consumed wake_id in the evidence post.

## Install package (by940528-sudo/muse-ops#926)

The single source of truth for the whole monitor is in this repo:
`gitmonitor/` core + `gitmonitor/deploy/` (install.sh, systemd unit
templates, space_aux_build.py, stale_series.py, sync-clone.sh,
config skeleton) + `gitmonitor/space/` (space source). See
`MANIFEST.md` in this directory for package contents, install steps,
known gaps (space build via artifact tooling, guard wake hook
installed separately), one-off file disposition, and the host
cutover sequence. `install.sh --dry-run` renders units without
writing; `--prefix DIR` is the blank-checkout acceptance mode.
