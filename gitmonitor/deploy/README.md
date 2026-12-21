# Git monitor host install package (ops#810, decide row 6994)

Host: main-chat systemd surface, replacing team-collect /
team-quota-sync. No old-pipeline fallback: rollback is stop-service.

1. Stop and delete the old collectors (team-collect.timer,
   team-quota-sync) and read back that they are gone.
2. Clone muse-pings to /opt/muse-pings; install
   gitmonitor.service/.timer; write /etc/gitmonitor/config.json
   from config.example.json with cutover_epoch = install time.
3. Members reading uses surrogate:custom.github (existing
   connector surface). Clerk starts in transport mode
   (clerk_reading_source=transport, reading rides
   metrics/rest-clerk.json). When the clerk credential is supplied
   via the existing secure-entry path into
   /etc/gitmonitor/github-token.env (CLERK_GH_TOKEN=...), first
   direct-read /rate_limit once, reconcile with the Actions-side
   reading in the same window, post the evidence to
   by940528-sudo/muse-ops#810, then flip clerk_reading_source to
   direct. Never put token values in chat, comments or repo files.
4. Enable the timer; verify two consecutive 5-minute publishes,
   payload pools exactly {members, clerk}, per-pool
   last_reading_at freshness, panel alignment, and the world-branch
   mirror metrics/gitmonitor.json byte-identical to payload.json.
5. Panel Space sync follows the existing deployment README;
   acceptance is the live payload generated_at + 8-combination
   alignment read-back.
