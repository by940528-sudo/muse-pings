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
4. Install gitmonitor.service/.timer and
   gitmonitor-guard.service/.timer (user units; %h paths).
   Enable both timers; verify two consecutive 5-minute publishes,
   payload pools exactly {members, clerk}, per-pool
   last_reading_at freshness, panel alignment, and the world-branch
   mirror metrics/gitmonitor.json byte-identical to payload.json.
   Acceptance is a real timer-triggered round read back, not a
   manual run (EXP-0009).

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
  liveness, runs `python3 -m gitmonitor.guard --check-heartbeat`
  (same per-set cooldown; a stale/missing heartbeat is itself a
  waking fault), and turns guard-wake.json into an agent wake.
  Each side watches the other; neither is the only witness of
  its own health.
- Payload age is never a sentinel: missing/unparseable/future
  generated_at are named faults with age_min=null (the old guard
  misjudged a fresh payload as age_min=-1 and force-ran a round).

## State-loss recovery (ops#864 item 4)

If ingest-state.json is missing/corrupt, readings are gone while
stamps survive, or stamps sit outside every known window, the
next collection round rebuilds before ingest: readings from the
world-branch mirror metrics/gitmonitor.json (marked
run_id=rebuild:mirror), ingest cursors from the stamps branch /
rest-clerk doc (max-only, never rewinding dedupe), and stamps
still window-less after rebuild move to quarantine.jsonl with
reason orphan_stamp_rebuild (preserved, disclosed).
stamp_outside_window is a rebuild trigger, never a permanent
block. The round result carries a `rebuild` field and an error
line naming the loss reasons and counts.

## Acceptance (ops#864 item 6, bai0 host)

After reinstalling with this package: deliberately break one
attribution datum for one round, verify bai0 receives a wake
within one guard cycle (5 minutes), and post the evidence
(guard-wake.json content, heartbeat, wake receipt time) to
by940528-sudo/muse-ops#864. Manual guard runs are debugging
evidence only; the acceptance wake must come from the timer
path (EXP-0009).
