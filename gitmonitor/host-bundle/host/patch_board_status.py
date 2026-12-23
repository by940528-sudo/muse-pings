import re

SNAP = "/opt/muse-pings/gitmonitor/snapshot.py"
RUN = "/opt/muse-pings/gitmonitor/run.py"

src = open(SNAP, encoding="utf-8").read()

# 1) work-status helper + board TSV normalizer, inserted before build_snapshot
helper = '''

def _work_status(rows):
    """Panel work status for one issue/PR from its board rows.

    Cancelled rows are not substantive (clerk rule) and never count.
    Priority: doing > blocked > ready > awaiting_close > no_row --
    the most advanced live signal wins so one glance answers "who is
    on this and what is it waiting for".
    """
    live = [r for r in rows if r.get("board_state") != "cancelled"]
    doing = sorted({r.get("owner") for r in live
                    if r.get("board_state") == "doing" and r.get("owner")})
    if doing:
        return "doing", doing
    blocked = [r for r in live
               if r.get("board_state") == "blocked"
               or (r.get("state") == "open" and r.get("blocked_by"))]
    if blocked:
        owners = sorted({r.get("owner") for r in blocked
                         if r.get("owner") and r.get("owner") != "pool"})
        return "blocked", owners
    if any(r.get("board_state") == "ready" for r in live):
        return "ready", []
    if live and all(r.get("board_state") == "done" for r in live):
        return "awaiting_close", []
    return "no_row", []


_SHORT_REPO_TO_FULL = {v: k for k, v in REPO_SHORT_NAMES.items()}
for _s in ("ops", "pings", "trpg", "btc", "exp", "math"):
    _SHORT_REPO_TO_FULL[_s] = f"by940528-sudo/muse-{_s}"
_REF_RE = re.compile(r"^(.+)#(\\d+)$")


def board_item_from_tsv(row_id, text, known_ids):
    """Normalize one board/<id>.tsv (header + one row) to an item.

    blocked_by entries pointing at rows absent from the loaded set
    (already archived by the clerk) are dropped at this boundary:
    the panel must not die because the clerk archived a blocker.
    """
    lines = [l for l in (text or "").splitlines() if l.strip()]
    if len(lines) < 2:
        return None
    header = lines[0].split("\\t")
    row = dict(zip(header, lines[1].split("\\t")))
    state = (row.get("state") or "").strip()
    ref = (row.get("ref") or "").strip()
    created = None
    m = re.search(r"created_at=(\\d+)", row.get("meta") or "")
    if m:
        created = int(m.group(1))
    try:
        updated = int(row.get("updated") or 0)
    except ValueError:
        updated = 0
    if not updated:
        updated = created or 0
    blocked = []
    for tok in re.split(r"[,\\s]+", (row.get("blocked_by") or "").strip()):
        if tok and f"board:{tok}" in known_ids:
            blocked.append(f"board:{tok}")
    repo, number = "", None
    rm = _REF_RE.match(ref)
    if rm and rm.group(1) in _SHORT_REPO_TO_FULL:
        repo = _SHORT_REPO_TO_FULL[rm.group(1)]
        number = int(rm.group(2))
    return {
        "id": f"board:{row_id}",
        "ref": ref or f"board:{row_id}",
        "kind": "board",
        "repo": repo,
        "number": number,
        "title": row.get("title") or "",
        "state": "closed" if state in ("done", "cancelled") else "open",
        "board_state": state,
        "created_at": created if created is not None else updated,
        "updated_at": updated,
        "blocked_by": blocked,
        "owner": (row.get("owner") or "").strip(),
        "mentions_bai0": mentions_bai0(row.get("title")),
        "url": "",
    }


def board_items_from_tsvs(tsvs):
    """{row_id: tsv_text} -> normalized board items."""
    known = {f"board:{rid}" for rid in tsvs}
    out = []
    for rid, text in tsvs.items():
        it = board_item_from_tsv(rid, text, known)
        if it:
            out.append(it)
    return out

'''
anchor = "def build_snapshot(items, generated_at,"
assert anchor in src
src = src.replace(anchor, helper.strip("\n") + "\n\n\n" + anchor, 1)

# 2) build_snapshot: group board rows by ref before the output loop
old = """    by_id = {it["id"]: it for it in items}
    out = []
    for it in items:
        if it["state"] != "open":
            continue  # closed items resolve blockers, never publish"""
new = """    by_id = {it["id"]: it for it in items}
    rows_by_ref = {}
    for b in items:
        if b.get("kind") == "board" and b.get("ref"):
            rows_by_ref.setdefault(b["ref"], []).append(b)
    out = []
    for it in items:
        if it["state"] != "open":
            continue  # closed items resolve blockers, never publish"""
assert old in src
src = src.replace(old, new, 1)

# 3) build_snapshot: output dict gains ref preservation, board_state,
#    and the derived work status on issue/pull items
old = """        out.append({
            "id": it["id"],
            "ref": (repo_ref(it["repo"], it["number"])
                    if it.get("repo") and isinstance(
                        it.get("number"), int) else it["id"]),"""
new = """        item_ref = (repo_ref(it["repo"], it["number"])
                    if it.get("repo") and isinstance(
                        it.get("number"), int) else it["id"])
        work_status, work_owners = "", []
        if it["kind"] in ("issue", "pull"):
            work_status, work_owners = _work_status(
                rows_by_ref.get(item_ref, []))
        out.append({
            "id": it["id"],
            "ref": it.get("ref") or item_ref,"""
assert old in src
src = src.replace(old, new, 1)

old = """            "blocked_by": open_blockers,
            "blocked": bool(open_blockers),
            "stale": stale,
            "mentions_bai0": named_bai0,
        })"""
new = """            "blocked_by": open_blockers,
            "blocked": bool(open_blockers),
            "stale": stale,
            "mentions_bai0": named_bai0,
            "board_state": it.get("board_state") or "",
            "work_status": work_status,
            "work_owners": work_owners,
        })"""
assert old in src
src = src.replace(old, new, 1)
open(SNAP, "w", encoding="utf-8").write(src)
print("snapshot.py patched")

# 4) run.py: board wiring
src = open(RUN, encoding="utf-8").read()
old = """from gitmonitor.snapshot import (                # noqa: E402
    ORG_REPOS, default_fetcher as snapshot_fetcher,
    fetch_all_github_items)"""
new = """from gitmonitor.snapshot import (                # noqa: E402
    ORG_REPOS, board_items_from_tsvs,
    default_fetcher as snapshot_fetcher,
    fetch_all_github_items)"""
assert old in src
src = src.replace(old, new, 1)

old = """    items = None
    try:
        items = _snapshot_items(cfg)
    except Exception as e:
        errors.append(f"snapshot fetch: {type(e).__name__}: {e}")"""
new = """    items = None
    try:
        items = _snapshot_items(cfg)
    except Exception as e:
        errors.append(f"snapshot fetch: {type(e).__name__}: {e}")
    if items is not None:
        try:
            items = items + _board_items(cfg)
        except Exception as e:
            errors.append(f"board fetch: {type(e).__name__}: {e}")"""
assert old in src
src = src.replace(old, new, 1)

old = """def run_round(cfg, now=None):"""
new = """def _board_items(cfg):
    \"\"\"Board rows from the clone's origin/board branch, normalized.

    This is the wiring load_items_file's docstring promised at the
    cutover step (5/5) and the rewrite shipped without: without it
    the published snapshot carries zero board rows and the panel
    cannot show any per-ticket work status.
    \"\"\"
    clone = cfg["clone"]
    _git(clone, "fetch", "--quiet", "origin", "board")
    listing = _git(clone, "ls-tree", "--name-only", "origin/board",
                   "board/")
    tsvs = {}
    for name in listing.stdout.splitlines():
        if not name.endswith(".tsv"):
            continue
        text = _show(clone, f"origin/board:{name}")
        if text:
            tsvs[os.path.basename(name)[:-4]] = text
    return board_items_from_tsvs(tsvs)


def run_round(cfg, now=None):"""
assert old in src
src = src.replace(old, new, 1)
open(RUN, "w", encoding="utf-8").write(src)
print("run.py patched")
