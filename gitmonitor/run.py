"""Host round for the Git monitor (ops#810 decide row 6994).

Single host (main-chat systemd surface): fetch stamps branch +
rest-clerk doc, ingest gm transport, direct-read members (and clerk
when clerk_reading_source=direct; transport otherwise, never both),
snapshot, aggregate, gate, atomic publish, mirror the same bytes to
world branch metrics/gitmonitor.json. Config JSON keys: data_dir,
out_path, clone, cutover_epoch, clerk_reading_source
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
    Collector, Store, default_fetcher)
from gitmonitor.ingest import (                  # noqa: E402
    ingest_clerk_doc, ingest_member_stamp, load_state, save_state)
from gitmonitor.model import Reading             # noqa: E402
from gitmonitor.snapshot import (                # noqa: E402
    ORG_REPOS, default_fetcher as snapshot_fetcher,
    fetch_all_github_items)
from reststamp import parse_gm_segments          # noqa: E402


def _git(clone, *args):
    return subprocess.run(["git", "-C", clone, *args],
                          capture_output=True, text=True)


def _show(clone, ref_path):
    r = _git(clone, "show", ref_path)
    return r.stdout if r.returncode == 0 else None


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

    0 when the round published with no violations and no failures.
    Data-quality signals -- quarantined unregistered buckets such as
    actions-token, gm_cum gaps, unknown categories -- stay listed in
    out["errors"] every round but do not fail the unit: a permanent,
    by-design quarantine must not drown the real failure signal.
    Publish failure, violations, snapshot failure, mirror failure,
    rest-clerk parse failure and pool read failures are in
    out["failures"] (or published/violations) and exit 1."""
    if out.get("published") and not out.get("violations") \
            and not out.get("failures"):
        return 0
    return 1


def run_round(cfg, now=None):
    now = int(time.time()) if now is None else int(now)
    clone = cfg["clone"]
    cutover = int(cfg.get("cutover_epoch") or 0)
    source = cfg.get("clerk_reading_source") or "transport"
    if source not in ("transport", "direct"):
        raise ValueError(f"clerk_reading_source {source!r}")
    store = Store(cfg["data_dir"])
    state = load_state(cfg["data_dir"])
    errors = []
    failures = []
    _git(clone, "fetch", "--quiet", "origin", "stamps", "main")
    listing = _git(clone, "ls-tree", "--name-only", "origin/stamps",
                   "stamps/")
    for name in listing.stdout.splitlines():
        if not name.endswith(".txt"):
            continue
        actor = os.path.basename(name)[:-4]
        stamp = _parse_stamp(_show(clone, f"origin/stamps:{name}"))
        if stamp:
            r = ingest_member_stamp(
                store, state, actor=actor, epoch=stamp["epoch"],
                gm_cum=stamp["gm_cum"],
                gm_segments=stamp["gm_segments"],
                cutover_epoch=cutover)
            errors += r["errors"]
    clerk_reading = None
    doc_text = _show(clone, "origin/main:metrics/rest-clerk.json")
    if doc_text:
        try:
            r, clerk_reading = ingest_clerk_doc(
                store, state, json.loads(doc_text),
                cutover_epoch=cutover)
            errors += r["errors"]
        except ValueError as e:
            errors.append(f"rest-clerk parse: {e}")
            failures.append(f"rest-clerk parse: {e}")
    save_state(cfg["data_dir"], state)
    pools = ("members", "clerk") if source == "direct" else ("members",)
    collector = Collector(store, cutover_epoch=cutover)
    result = collector.collect(default_fetcher, now=now, pools=pools)
    errors += result.errors
    failures += _pool_read_failures(result.errors, pools)
    if source == "transport" and clerk_reading:
        store.append_reading(Reading(
            pool="clerk", observed_at=int(clerk_reading["at"]),
            reset_at=int(clerk_reading["reset"]),
            limit=int(clerk_reading["limit"]),
            remaining=int(clerk_reading["remaining"]),
            used=int(clerk_reading["used"]), run_id=result.run_id))
    items = None
    try:
        items = _snapshot_items(cfg)
    except Exception as e:
        errors.append(f"snapshot fetch: {type(e).__name__}: {e}")
        failures.append(f"snapshot fetch: {type(e).__name__}: {e}")
    pub = publish(cfg["data_dir"], cfg["out_path"], generated_at=now,
                  cutover_epoch=cutover, snapshot_items=items)
    mirrored = False
    if pub.published and cfg.get("mirror"):
        mirrored = _mirror(cfg, pub)
        if not mirrored:
            errors.append("world mirror write failed")
            failures.append("world mirror write failed")
    return {"generated_at": now, "published": pub.published,
            "windows": pub.windows, "mirrored": mirrored,
            "clerk_reading_source": source,
            "violations": [{"code": v.code, "pool": v.pool,
                            "detail": v.detail}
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
    with open(args.config, encoding="utf-8") as f:
        cfg = json.load(f)
    out = run_round(cfg)
    print(json.dumps(out, ensure_ascii=False, sort_keys=True))
    return exit_code(out)


if __name__ == "__main__":
    raise SystemExit(main())
