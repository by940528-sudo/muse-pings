"""Host round for the Git monitor (ops#810 decide row 6994).

Single host (main-chat systemd surface): fetch stamps branch +
rest-clerk doc, ingest gm transport, direct-read members (and clerk
when clerk_reading_source=direct; transport otherwise, never both),
snapshot, aggregate, gate, atomic publish, mirror the same bytes to
world branch metrics/gitmonitor.json. Primary/standby (ops#1008):
only primary_host publishes while its world mirror is fresh; a
standby host keeps collecting locally, mirrors the primary payload
into out_path for space-sync, and takes over when the mirror goes
stale. Config JSON keys: data_dir, out_path, clone, host_id,
primary_host, cutover_epoch, clerk_reading_source
(transport|direct), repos, org_repos (optional; default
snapshot.ORG_REPOS, [] disables the org channel), mirror (bool).
Credential values never appear here: members via
surrogate:custom.github, org repos read-only via
surrogate:custom.github-tssl, clerk direct via
env:CLERK_GH_TOKEN from the host EnvironmentFile.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from gitmonitor.aggregate import publish          # noqa: E402
from gitmonitor.collector import (               # noqa: E402
    Collector, Store, default_counter_b_probe, default_fetcher)
from gitmonitor.ingest import (                  # noqa: E402
    ingest_clerk_doc, ingest_member_stamp, load_state, save_state)
from gitmonitor.model import Reading             # noqa: E402
from gitmonitor.hostconfig import validate_config  # noqa: E402
from gitmonitor.rebuild import (                 # noqa: E402
    detect_state_loss, quarantine_orphan_stamps,
    rebuild_ingest_state, rebuild_readings_from_mirror)
from gitmonitor.snapshot import (                # noqa: E402
    ORG_REPOS, board_items_from_tsvs,
    default_fetcher as snapshot_fetcher,
    fetch_all_github_items)
from reststamp import parse_gm_segments          # noqa: E402


def _git(clone, *args):
    return subprocess.run(["git", "-C", clone, *args],
                          capture_output=True, text=True)


# Machine-written data documents the clerk commits to main every
# 1-5 minutes (metrics/rest-clerk.json, metrics/last-full-scan.json).
# They are inputs the round reads via origin/main, never code the
# host executes, so a host clone lagging origin/main by only these
# paths is not running stale code (by940528-sudo/muse-ops#908).
# Everything outside this prefix counts as code -- collector,
# rules, panel, deploy units, config-shaped data alike -- so a new
# path class fails closed (stale) instead of silently widening the
# exemption. A new machine-written data file belongs under
# metrics/ for the same reason.
DATA_ONLY_PREFIXES = ("metrics/",)


def _code_paths(paths):
    return [p for p in paths
            if not p.startswith(DATA_ONLY_PREFIXES)]


def _collector_code(clone):
    """Code identity of this round: the clone HEAD actually
    executing, beside the origin/main the round fetched, plus
    whether the two differ on any code path (code_stale).

    The service runs from the clone working tree, so a clone
    nobody updates runs stale code while every payload still
    looks fresh; stamping both shas makes that state
    mechanically visible to the guard and to acceptance
    read-backs. Comparing the shas alone false-alarms forever:
    the clerk commits data documents to main every 1-5 minutes,
    so HEAD lags origin/main in steady state even when the
    executing code is current (ops#908). Since 2026-12-23 the
    service's ExecStartPre (gitmonitor-host/sync-clone.sh)
    fast-forwards a tracked-clean clone to origin/main before
    each round, so a code_stale report now means the clone is
    dirty or diverged -- states a machine must not auto-resolve,
    left for the guard to escalate. Staleness is judged on the
    code-path diff HEAD..origin/
    main, plus tracked working-tree edits (the working tree is
    what executes; a dirty code file is code origin/main does
    not have). code_stale is None when the diff cannot be
    computed, and the guard then falls back to the legacy sha
    comparison rather than reading unknown as fresh."""
    def rev(ref):
        r = _git(clone, "rev-parse", ref)
        sha = r.stdout.strip()
        return sha if r.returncode == 0 and sha else None
    head, origin = rev("HEAD"), rev("origin/main")
    out = {"head": head, "origin_main": origin,
           "code_stale": None, "code_changed_paths": [],
           "code_changed_count": 0, "dirty_code_paths": []}
    if not head or not origin:
        return out
    # --no-renames: a rename out of a code path must list the
    # code path as deleted, not only its data-path destination.
    diff = _git(clone, "diff", "--name-only", "-z", "--no-renames",
                head, origin, "--", ".")
    status = _git(clone, "status", "--porcelain", "-z",
                  "--untracked-files=no")
    if diff.returncode != 0 or status.returncode != 0:
        return out
    changed = _code_paths(
        [p for p in diff.stdout.split("\0") if p])
    dirty = []
    fields = [f for f in status.stdout.split("\0") if f]
    i = 0
    while i < len(fields):
        entry = fields[i]
        i += 1
        # Porcelain v1 -z: "XY path"; a rename/copy adds a second
        # NUL field holding the source path.
        if len(entry) > 3:
            dirty.append(entry[3:])
        if entry[:2].strip()[:1] in ("R", "C") and i < len(fields):
            dirty.append(fields[i])
            i += 1
    dirty = _code_paths(dirty)
    out["code_stale"] = bool(changed or dirty)
    out["code_changed_count"] = len(changed)
    out["code_changed_paths"] = changed[:20]
    out["dirty_code_paths"] = dirty[:20]
    return out


def _show(clone, ref_path):
    r = _git(clone, "show", ref_path)
    return r.stdout if r.returncode == 0 else None


# Standby freshness: collection runs every 5 minutes, so a mirror
# younger than two cycles plus slack (15 min, same bound the guard
# uses for publish staleness) means the primary is alive.
PRIMARY_FRESH_SECONDS = 15 * 60


def decide_role(cfg, mirror, now):
    """(role, reason) for this round: "primary" publishes,
    "standby" only collects. Pure; mirror is the parsed world
    metrics/gitmonitor.json payload or None.

    A host with no host_id (legacy config) or host_id ==
    primary_host always publishes. A standby host stands down
    while the mirror is fresh and was not published by itself --
    including a fresh mirror with no host_id, which is the legacy
    primary still running, so upgrading the standby first stops
    the alternating overwrite without waiting for the primary to
    gain a host_id. A stale/missing/unparseable mirror, or a fresh
    mirror this host itself published (it already took over),
    publishes: takeover, and automatic stand-down again once the
    primary's fresh mirror reappears."""
    host_id = cfg.get("host_id") or ""
    primary = cfg.get("primary_host") or "bai0"
    if not host_id or host_id == primary:
        return "primary", "configured_primary"
    if isinstance(mirror, dict):
        generated = mirror.get("generated_at")
        if isinstance(generated, (int, float)) \
                and -120 <= now - generated \
                <= PRIMARY_FRESH_SECONDS \
                and mirror.get("host_id") != host_id:
            return "standby", "primary_mirror_fresh"
    return "primary", "mirror_stale_takeover"


def _mirror_payload(clone):
    """(text, parsed) of the world mirror, (None, None) if absent
    or unparseable. Fetches world first so the standby decision
    reads the newest mirror, not the round-start snapshot."""
    _git(clone, "fetch", "--quiet", "origin", "world")
    text = _show(clone, "origin/world:metrics/gitmonitor.json")
    if not text:
        return None, None
    try:
        return text, json.loads(text)
    except ValueError:
        return None, None


def _write_text_atomic(path, text):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    tmp = os.path.join(directory, f".{os.path.basename(path)}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _parse_stamp(text):
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    if not lines or not lines[0].isdigit():
        return None
    out = {"epoch": int(lines[0]), "gm_cum": None, "gm_segments": []}
    for line in lines[1:]:
        k, _, v = line.partition(":")
        k, v = k.strip(), v.strip()
        if k == "gm_cum" and v.isdigit():
            out["gm_cum"] = int(v)
        elif k == "gm_segments":
            out["gm_segments"] = parse_gm_segments(v)
    return out


def _snapshot_items(cfg):
    """Snapshot items for the host round, org channel included.

    Goes through snapshot.fetch_all_github_items -- the same wiring
    as the snapshot CLI -- so the org repos (default ORG_REPOS,
    cfg["org_repos"] overrides, [] disables) are joined into the
    repo list and routed through the org credential channel here
    too. Calling fetch_github_items directly with cfg["repos"] is
    the ops#810 acceptance defect (comment 7924060358): the module
    tests passed while the deployed host round fetched no org repo.
    Returns None when no repo is configured at all.
    """
    repos = cfg.get("repos") or []
    org_repos = cfg["org_repos"] if "org_repos" in cfg else ORG_REPOS
    if not repos and not org_repos:
        return None
    return fetch_all_github_items(
        repos, org_repos=org_repos, fetcher_factory=snapshot_fetcher)


def _pool_read_failures(errors, pools):
    """Collector errors that are pool read failures, not data quality.

    Collector prefixes a failed pool read (no credential configured,
    fetch/parse exception) with "<pool>: "; per-event data-quality
    signals (unregistered bucket quarantine, unknown category,
    malformed/unclassified event) start with "event ". Only the
    former are round failures for exit-code purposes
    (by940528-sudo/muse-ops#866)."""
    prefixes = tuple(f"{pool}: " for pool in pools)
    return [e for e in errors if e.startswith(prefixes)]


def exit_code(out):
    """Process exit code for one round (by940528-sudo/muse-ops#866).

    0 when the round published with no error violations/failures.
    Warning-severity violations (ops#872 graded over-total) publish
    with the payload and do not fail the round.
    Data-quality signals -- quarantined unregistered buckets such as
    actions-token, gm_cum gaps, unknown categories -- stay listed in
    out["errors"] every round but do not fail the unit: a permanent,
    by-design quarantine must not drown the real failure signal.
    Publish failure, violations, snapshot failure, mirror failure,
    rest-clerk parse failure and pool read failures are in
    out["failures"] (or published/violations) and exit 1."""
    if out.get("standby") and not out.get("failures"):
        return 0
    if out.get("published") and not any(
            v.get("severity", "error") != "warning"
            for v in out.get("violations") or []) \
            and not out.get("failures"):
        return 0
    return 1


def _board_items(cfg):
    """Board rows from the clone's origin/board branch, normalized.

    This is the wiring load_items_file's docstring promised at the
    cutover step (5/5) and the rewrite shipped without: without it
    the published snapshot carries zero board rows and the panel
    cannot show any per-ticket work status.

    Any read failure (fetch, ls-tree, or one row's show) raises:
    returning an empty or partial set here would silently publish
    board_rows=0 or a false no_row, which is the defect this
    wiring exists to fix, in silent form.
    """
    clone = cfg["clone"]
    fetched = _git(clone, "fetch", "--quiet", "origin", "board")
    if fetched.returncode != 0:
        raise RuntimeError(
            "git fetch origin board failed: "
            f"{(fetched.stderr or '').strip()}")
    listing = _git(clone, "ls-tree", "--name-only", "origin/board",
                   "board/")
    if listing.returncode != 0:
        raise RuntimeError(
            "git ls-tree origin/board failed: "
            f"{(listing.stderr or '').strip()}")
    tsvs = {}
    for name in listing.stdout.splitlines():
        if not name.endswith(".tsv"):
            continue
        text = _show(clone, f"origin/board:{name}")
        if not text:
            # A listed row that cannot be read must not be dropped
            # silently: its issue/PR would misreport no_row.
            raise RuntimeError(
                f"git show origin/board:{name} failed or empty")
        tsvs[os.path.basename(name)[:-4]] = text
    return board_items_from_tsvs(tsvs)


def run_round(cfg, now=None):
    # ops#864: refuse volatile/outside-home paths at start, never
    # silently run a deployment that loses state on VM replacement.
    cfg = validate_config(cfg)
    now = int(time.time()) if now is None else int(now)
    clone = cfg["clone"]
    cutover = int(cfg.get("cutover_epoch") or 0)
    source = cfg.get("clerk_reading_source") or "transport"
    if source not in ("transport", "direct"):
        raise ValueError(f"clerk_reading_source {source!r}")
    store = Store(cfg["data_dir"])
    errors = []
    failures = []
    _git(clone, "fetch", "--quiet", "origin", "stamps", "main",
         "world")
    # ops#864 item 4: state loss rebuilds from the in-repo mirrors
    # (world metrics/gitmonitor.json + stamps branch) and starts;
    # stamp_outside_window is a rebuild trigger, not a permanent
    # wedge. Healthy state is untouched.
    rebuild_info = None
    loss = detect_state_loss(cfg["data_dir"])
    if loss:
        mirror_text = _show(
            clone, "origin/world:metrics/gitmonitor.json")
        mirror = None
        if mirror_text:
            try:
                mirror = json.loads(mirror_text)
            except ValueError:
                errors.append("rebuild: mirror payload unparseable")
        appended = rebuild_readings_from_mirror(store, mirror)
        orphans = quarantine_orphan_stamps(store)
        rebuild_info = {"reasons": loss,
                        "readings_rebuilt": appended,
                        "orphan_stamps_quarantined": orphans}
        errors.append(f"rebuild after state loss {loss}: "
                      f"{appended} readings from mirror, "
                      f"{orphans} orphan stamps quarantined")
    state = load_state(cfg["data_dir"])
    # Fetch writer-published stamps/doc first, ingest second: when
    # the ingest state was lost but local attribution stamps
    # survive, cursors must be pre-seeded from the writers' latest
    # values BEFORE ingest, or an empty cursor re-expands counts
    # already in the surviving stamps (newer-epoch stamp, event_id
    # differs, dedupe misses) and the publish gate wedges
    # permanently on over-total -- the same permanent block
    # ops#864 item 4 forbids, via a different gate. Pre-seeding is
    # per actor: only actors with surviving local stamps (and the
    # clerk only when clerk stamps survive) are pre-seeded, so an
    # actor whose stamps are gone still gets a full re-expand to
    # rebuild attribution. Stamps wholly lost: no pre-seed at all.
    member_stamps = []
    listing = _git(clone, "ls-tree", "--name-only", "origin/stamps",
                   "stamps/")
    for name in listing.stdout.splitlines():
        if not name.endswith(".txt"):
            continue
        actor = os.path.basename(name)[:-4]
        stamp = _parse_stamp(_show(clone, f"origin/stamps:{name}"))
        if stamp:
            member_stamps.append((actor, stamp))
    doc_text = _show(clone, "origin/main:metrics/rest-clerk.json")
    clerk_doc = None
    if doc_text:
        try:
            clerk_doc = json.loads(doc_text)
        except ValueError as e:
            errors.append(f"rest-clerk parse: {e}")
            failures.append(f"rest-clerk parse: {e}")
    if rebuild_info is not None:
        cursor_lost = any(r in loss for r in
                          ("ingest_state_missing",
                           "ingest_state_corrupt"))
        surviving = {s.actor for s in store.load_stamps()}
        preseed_members = [(actor, stamp["gm_cum"])
                           for actor, stamp in member_stamps
                           if actor in surviving]
        preseed_clerk = clerk_doc if "clerk" in surviving else None
        preseeded = bool(cursor_lost
                         and (preseed_members or preseed_clerk))
        rebuild_info["cursors_preseeded"] = preseeded
        if preseeded:
            reading_at = state.get("clerk_reading_at") or 0
            reading_b_at = state.get("clerk_reading_b_at") or 0
            state = rebuild_ingest_state(
                member_stamps=preseed_members,
                clerk_doc=preseed_clerk, existing=state)
            # Segment cursors pre-seed; the clerk reading itself
            # must still land this round (freshness), so its
            # cursor is not advanced by the pre-seed.
            state["clerk_reading_at"] = reading_at
            state["clerk_reading_b_at"] = reading_b_at
            errors.append(
                "rebuild: ingest cursors pre-seeded before ingest "
                f"for {sorted(a for a, _ in preseed_members)}"
                + (" + clerk segments" if preseed_clerk else "")
                + " (surviving stamps must not double-count)")
    for actor, stamp in member_stamps:
        r = ingest_member_stamp(
            store, state, actor=actor, epoch=stamp["epoch"],
            gm_cum=stamp["gm_cum"],
            gm_segments=stamp["gm_segments"],
            cutover_epoch=cutover)
        errors += r["errors"]
    clerk_readings = []
    if clerk_doc is not None:
        r, clerk_readings = ingest_clerk_doc(
            store, state, clerk_doc, cutover_epoch=cutover)
        errors += r["errors"]
    save_state(cfg["data_dir"], state)
    # Single pool (ops#914): the member channel direct-reads the
    # account counters every round. clerk_reading_source stays
    # accepted for config compatibility: "transport" additionally
    # merges the clerk channel's readings as samples of the same
    # counters; "direct" no longer opens a second pool.
    pools = ("account",)
    collector = Collector(store, cutover_epoch=cutover)
    result = collector.collect(
        default_fetcher, now=now, pools=pools,
        counter_b_probe=default_counter_b_probe)
    errors += result.errors
    failures += _pool_read_failures(result.errors, pools)
    if source == "transport":
        for clerk_reading in clerk_readings:
            store.append_reading(Reading(
                pool="account", observed_at=int(clerk_reading["at"]),
                reset_at=int(clerk_reading["reset"]),
                limit=int(clerk_reading["limit"]),
                remaining=int(clerk_reading["remaining"]),
                used=int(clerk_reading["used"]),
                run_id=result.run_id,
                counter=str(clerk_reading.get("counter") or "")))
    items = None
    try:
        items = _snapshot_items(cfg)
    except Exception as e:
        errors.append(f"snapshot fetch: {type(e).__name__}: {e}")
        failures.append(f"snapshot fetch: {type(e).__name__}: {e}")
    if items is not None:
        try:
            items = items + _board_items(cfg)
        except Exception as e:
            # Board rows are part of the snapshot (ops#866 exit-code
            # ruling, same as snapshot fetch): a snapshot published
            # without them must not exit 0, so this is a failure,
            # not only an error note.
            errors.append(f"board fetch: {type(e).__name__}: {e}")
            failures.append(f"board fetch: {type(e).__name__}: {e}")
    collector_code = _collector_code(clone)
    if collector_code["code_stale"] or (
            collector_code["code_stale"] is None
            and collector_code["head"]
            and collector_code["origin_main"]
            and collector_code["head"]
            != collector_code["origin_main"]):
        sample = (collector_code["code_changed_paths"]
                  + collector_code["dirty_code_paths"])[:5]
        errors.append(
            "collector code stale: head "
            f"{collector_code['head'][:12]} vs origin/main "
            f"{collector_code['origin_main'][:12]} differ on "
            f"{collector_code['code_changed_count']} code "
            f"path(s) {sample}; update the host clone and "
            "restart the timer")
    # Primary/standby (ops#1008): a standby host has collected and
    # ingested above (hot spare), but while the primary mirror is
    # fresh it must not publish or mirror -- two hosts alternating
    # the world mirror is the defect. It writes the primary
    # payload into out_path instead, so space-sync and the guard
    # see the primary's fresh payload, not a thin local one.
    mirror_text, mirror_payload = (None, None)
    if (cfg.get("host_id") or "") and \
            cfg.get("host_id") != (cfg.get("primary_host")
                                   or "bai0"):
        mirror_text, mirror_payload = _mirror_payload(clone)
    role, role_reason = decide_role(cfg, mirror_payload, now)
    if role == "standby":
        _write_text_atomic(cfg["out_path"], mirror_text)
        return {"generated_at": now, "published": False,
                "standby": True, "role": role,
                "role_reason": role_reason,
                "host_id": cfg.get("host_id") or None,
                "primary_host": cfg.get("primary_host") or "bai0",
                "mirror_generated_at":
                    mirror_payload.get("generated_at"),
                "mirror_host_id": mirror_payload.get("host_id"),
                "windows": {}, "mirrored": False,
                "clerk_reading_source": source,
                "collector_code": collector_code,
                "rebuild": rebuild_info, "violations": [],
                "errors": errors, "failures": failures}
    pub = publish(cfg["data_dir"], cfg["out_path"], generated_at=now,
                  cutover_epoch=cutover, snapshot_items=items,
                  collector_code=collector_code,
                  host_id=cfg.get("host_id") or None)
    mirrored = False
    if pub.published and cfg.get("mirror"):
        mirrored = _mirror(cfg, pub)
        if not mirrored:
            errors.append("world mirror write failed")
            failures.append("world mirror write failed")
    return {"generated_at": now, "published": pub.published,
            "standby": False, "role": role,
            "role_reason": role_reason,
            "host_id": cfg.get("host_id") or None,
            "primary_host": cfg.get("primary_host") or "bai0",
            "windows": pub.windows, "mirrored": mirrored,
            "clerk_reading_source": source,
            "collector_code": collector_code,
            "rebuild": rebuild_info,
            "violations": [{"code": v.code, "pool": v.pool,
                            "reset_at": v.reset_at,
                            "detail": v.detail,
                            "severity": v.severity}
                           for v in pub.violations],
            "errors": errors, "failures": failures}


def _mirror(cfg, pub):
    import store as store_mod
    with open(cfg["out_path"], encoding="utf-8") as f:
        text = f.read()
    try:
        store_mod.Store(store_mod.RestBackend(),
                        repo=cfg.get(
                            "repo", "by940528-sudo/muse-pings")
                        ).write_file(
            "metrics/gitmonitor.json", text,
            "[gitmonitor] payload mirror (ops#810)",
            branch="world", retries=1, on_retry=lambda *a: None)
        return True
    except Exception:
        return False


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(
        description="Git monitor host round (ops#810).")
    parser.add_argument("--config", required=True)
    args = parser.parse_args(argv)
    with open(os.path.expanduser(args.config),
              encoding="utf-8") as f:
        cfg = json.load(f)
    out = run_round(cfg)
    print(json.dumps(out, ensure_ascii=False, sort_keys=True))
    return exit_code(out)


if __name__ == "__main__":
    raise SystemExit(main())
