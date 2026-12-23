#!/usr/bin/env python3
"""One-time repair of the gitmonitor store (2026-12-22, rework of
PR #390): replay the stamps-branch history through the RESTORED
incremental member ingest (origin/main semantics: gm_segments are
deltas since the writer's last stamp, event_id binds the gm_cum
endpoint) and rebuild the members-pool rows of stamps.jsonl.
Clerk rows and readings are untouched. Segment-table state
(member_segments) is dropped. Backups written alongside with the
.bak-pre-incremental-20261222 suffix; the segment-era
.bak-20261222 backups stay untouched as the rollback source.
"""
import json, os, subprocess, sys, tempfile
from dataclasses import asdict

sys.path.insert(0, "/opt/muse-pings")
from gitmonitor.collector import Store
from gitmonitor.ingest import ingest_member_stamp, load_state, save_state
from gitmonitor.run import _parse_stamp

CLONE = "/opt/muse-pings"
DATA = "/home/hatch/workspace/gitmonitor-host/data"
CUTOVER = 1797881499

def git(*args):
    return subprocess.run(["git", "-C", CLONE, *args],
                          capture_output=True, text=True).stdout

git("fetch", "--quiet", "origin", "stamps")
actors = [n[:-4] for n in git("ls-tree", "--name-only",
          "origin/stamps:stamps").split() if n.endswith(".txt")]
scratch_dir = tempfile.mkdtemp(prefix="gm-repair-inc-")
store = Store(scratch_dir)
state = {"member_cum": {}, "clerk_segments": {}, "clerk_reading_at": 0}
total_versions = 0
gaps = {}
for actor in sorted(actors):
    commits = git("log", "--format=%H", "--reverse",
                  f"--since={CUTOVER - 86400}", "origin/stamps",
                  "--", f"stamps/{actor}.txt").split()
    for c in commits:
        text = git("show", f"{c}:stamps/{actor}.txt")
        stamp = _parse_stamp(text)
        if not stamp or stamp["gm_cum"] is None:
            continue
        total_versions += 1
        r = ingest_member_stamp(store, state, actor=actor,
                                epoch=stamp["epoch"],
                                gm_cum=stamp["gm_cum"],
                                gm_segments=stamp["gm_segments"],
                                cutover_epoch=CUTOVER)
        if r["gap"]:
            gaps[actor] = gaps.get(actor, 0) + r["gap"]
print("actors:", len(actors), "versions replayed:", total_versions)
print("gaps disclosed:", gaps)

member_rows = [asdict(s) for s in store.load_stamps()]
live_path = os.path.join(DATA, "stamps.jsonl")
live_rows = [json.loads(l) for l in open(live_path) if l.strip()]
clerk_rows = [r for r in live_rows if r.get("pool") == "clerk"]
old_member = [r for r in live_rows if r.get("pool") == "members"]
print("live member rows:", len(old_member),
      "sum:", sum(r["count"] for r in old_member))
print("replayed member rows:", len(member_rows),
      "sum:", sum(r["count"] for r in member_rows))
print("clerk rows kept:", len(clerk_rows))
per_actor = {}
for r in member_rows:
    per_actor[r["actor"]] = per_actor.get(r["actor"], 0) + r["count"]
print("replayed per-actor sums:", dict(sorted(per_actor.items())))
print("state member_cum:", dict(sorted(state["member_cum"].items())))
# Reconciliation: per actor, stamps sum + gaps == final member_cum
# (chains start at cum 0 inside the replay window).
bad = []
for a, cum in sorted(state["member_cum"].items()):
    if per_actor.get(a, 0) + gaps.get(a, 0) != cum:
        bad.append((a, per_actor.get(a, 0), gaps.get(a, 0), cum))
print("reconciliation mismatches:", bad)
if bad:
    print("ABORT: no swap")
    sys.exit(1)

for name in ("stamps.jsonl", "ingest-state.json"):
    src = os.path.join(DATA, name)
    with open(src, "rb") as f, \
            open(src + ".bak-pre-incremental-20261222", "wb") as g:
        g.write(f.read())

with open(live_path, "w") as f:
    for r in clerk_rows + member_rows:
        f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")

live_state = load_state(DATA)
live_state["member_cum"] = state["member_cum"]
live_state.pop("member_segments", None)
save_state(DATA, live_state)
print("store repaired (incremental); member_segments dropped")
