#!/usr/bin/env python3
"""One-time repair of the gitmonitor store (2026-12-22): replay the
stamps-branch history through the fixed member ingest (segment-table
delta semantics) and rebuild the members-pool rows of stamps.jsonl.
Clerk rows and readings are untouched. Backups are written alongside.
"""
import json, os, subprocess, sys, tempfile
from dataclasses import asdict

sys.path.insert(0, "/opt/muse-pings")
sys.path.insert(0, "/opt/muse-pings/gitmonitor")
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
scratch_dir = tempfile.mkdtemp(prefix="gm-repair-")
store = Store(scratch_dir)
state = {"member_cum": {}, "member_segments": {},
         "clerk_segments": {}, "clerk_reading_at": 0}
total_versions = 0
for actor in sorted(actors):
    commits = git("log", "--format=%H", "--reverse",
                  f"--since={CUTOVER - 86400}", "origin/stamps",
                  "--", f"stamps/{actor}.txt").split()
    for c in commits:
        text = git("show", f"{c}:stamps/{actor}.txt")
        stamp = _parse_stamp(text)
        if not stamp:
            continue
        total_versions += 1
        ingest_member_stamp(store, state, actor=actor,
                            epoch=stamp["epoch"],
                            gm_cum=stamp["gm_cum"],
                            gm_segments=stamp["gm_segments"],
                            cutover_epoch=CUTOVER)
print("actors:", len(actors), "versions replayed:", total_versions)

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

for name in ("stamps.jsonl", "ingest-state.json"):
    src = os.path.join(DATA, name)
    with open(src, "rb") as f, open(src + ".bak-20261222", "wb") as g:
        g.write(f.read())

with open(live_path, "w") as f:
    for r in clerk_rows + member_rows:
        f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")

live_state = load_state(DATA)
live_state["member_cum"] = state["member_cum"]
live_state["member_segments"] = state["member_segments"]
save_state(DATA, live_state)
print("store repaired; state member_cum:",
      {k: v for k, v in sorted(state["member_cum"].items())})
