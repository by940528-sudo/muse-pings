"""发布器：周期性地把「当前状态」重算并发布，让所有人读同一份事实。

一个实现产三件（原子写：临时文件＋改名）：
  world.json         derive 全量输出（obligations/findings/capacity）
                     ＋ generated_at；
  inbox/<成员>.json  每人义务子集：指名义务原样，池可认领段经在岗
                     过滤（过滤实现是 cli.on_duty，与 cli next 共用
                     同一个，不复制）；
  payload.json       面板唯一数据源，形状与现行线上 payload 兼容
                     （前端零改动）；meter 模式另写 meter.json。

成员戳单一来源：stamps/<成员>.json（cli stamp 写），publish 汇成
members 快照（members.json）供 derive/cli 消费；有戳时戳即成员表。

失败语义：任一输入读不到 → 不覆盖上一份好产出，只把警告写进
publish-status.json，退出码非零。坏数据不冻结面板＝旧产出继续服役。

用法：publish.py [all|world|panel|meter] --out DIR [--board DIR]
      [--members FILE] [--stamps DIR] [--readings FILE]
      [--calls FILE] [--registry FILE] [--now EPOCH]
      推荐 --out = board 上级目录：members.json 正落在 cli 的缺省
      查找位置（<board 上级>/members.json）。
"""

import json
import os
import sys
import time
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cli
import derive
import ledger
import meter

SCHEMA = 1


class PublishError(Exception):
    """发布拒绝：输入读不到或形状不合法（不覆盖旧产出）。"""


# ---------------------------------------------------------------- 基础

def write_json(path, obj):
    """原子写 JSON：同目录临时文件＋改名，读者永不见半份。"""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, path)


def merge_stamps(stamps_dir):
    """stamps/<成员>.json -> members 快照
    {成员: {used_pct, last_seen, capabilities}}。
    单个戳坏了整轮抛 PublishError：宁可不发，不拿半份成员表算义务。"""
    members = {}
    if not stamps_dir or not os.path.isdir(stamps_dir):
        return members
    for name in sorted(os.listdir(stamps_dir)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(stamps_dir, name)
        try:
            with open(path, encoding="utf-8") as f:
                stamp = json.load(f)
        except (OSError, ValueError) as e:
            raise PublishError(f"戳文件读不到: {path}: {e}") from e
        caps = stamp.get("capabilities") or []
        if isinstance(caps, str):
            caps = [c.strip() for c in caps.split(",") if c.strip()]
        members[name[:-len(".json")]] = {
            "used_pct": stamp.get("used_pct") or 0,
            "last_seen": stamp.get("last_seen"),
            "capabilities": list(caps),
        }
    return members



def _facts(gh, rows):
    try:
        return cli.collect_facts(gh, rows)
    except Exception as e:
        raise PublishError(f"GitHub 事实读不到: {e}") from e


def _meter_summary(readings, calls, registry):
    try:
        return meter.summarize(list(readings or []),
                               list(calls or []), registry or {})
    except meter.MeterError as e:
        raise PublishError(f"计量输入不合法: {e}") from e


# ---------------------------------------------------------------- world

def build_inbox(derived, members, now, cfg):
    """每人一份 {member, generated_at, obligations, available}：
    obligations 是指名义务（永不过滤），available 是池可认领段
    经在岗过滤后的子集（本人能认领的 claim＋能审的 review）。"""
    obligations = derived["obligations"]
    pool_obs = obligations.get("pool", [])
    names = sorted(set(members) | (set(obligations) - {"pool"}))
    inbox = {}
    for name in names:
        available = []
        if cli.on_duty(members.get(name), now, cfg):
            for ob in pool_obs:
                if ob["kind"] == "claim" and name in ob["claimable_by"]:
                    available.append(ob)
                elif ob["kind"] == "review" and name in ob["eligible"]:
                    available.append(ob)
        inbox[name] = {"member": name, "generated_at": now,
                       "obligations": obligations.get(name, []),
                       "available": available}
    return inbox


def run_world(board, gh, members, out_dir, now, config=None):
    rows = list(board.rows.values())
    facts = _facts(gh, rows)
    cfg = dict(derive.DEFAULT_CONFIG)
    if config:
        cfg.update(config)
    derived = derive.derive(rows, facts, members, now, config)
    world = dict(derived)
    world["generated_at"] = now
    write_json(os.path.join(out_dir, "world.json"), world)
    inbox = build_inbox(derived, members, now, cfg)
    inbox_dir = os.path.join(out_dir, "inbox")
    os.makedirs(inbox_dir, exist_ok=True)
    for name, doc in inbox.items():
        write_json(os.path.join(inbox_dir, f"{name}.json"), doc)
    # 发布面只留当前事实：已不在成员集合里的旧 inbox 清掉。
    for fn in os.listdir(inbox_dir):
        if fn.endswith(".json") and fn[:-len(".json")] not in inbox:
            os.unlink(os.path.join(inbox_dir, fn))
    return derived


# ---------------------------------------------------------------- 面板

def build_payload(panel, rows, facts, now, warnings):
    """现行 payload 形状：{schema, generated_at, pools{账号:
    {last_reading_at, windows}}, snapshot{counts, generated_at},
    warnings[{code, detail, severity}]}。collector_code 一类自指
    字段不移植。"""
    pools = {}
    for account, acc in (panel.get("accounts") or {}).items():
        cur = acc.get("current") or {}
        pools[account] = {"last_reading_at": cur.get("read_at"),
                          "windows": acc.get("windows") or []}
    by_id = {r.get("id"): r for r in rows}
    blocked = 0
    for r in rows:
        if r.get("state") == "done":
            continue
        b = r.get("blocked_by")
        bids = b if isinstance(b, list) else ([] if b is None else [b])
        if any((by_id.get(x) or {}).get("state") not in (None, "done")
               for x in bids):
            blocked += 1
    counts = {
        "board_rows": sum(1 for r in rows if r.get("state") != "done"),
        "open_issues": sum(1 for f in facts.values()
                           if f.get("kind") == "issue"
                           and f.get("state") == "open"),
        "open_pulls": sum(1 for f in facts.values()
                          if f.get("kind") == "pr"
                          and f.get("state") == "open"),
        "blocked": blocked,
    }
    return {"schema": SCHEMA, "generated_at": now, "pools": pools,
            "snapshot": {"counts": counts, "generated_at": now},
            "warnings": warnings}


def run_panel(board, gh, summary, out_dir, now):
    rows = list(board.rows.values())
    facts = _facts(gh, rows)
    panel = meter.panel_payload(summary, now)
    warnings = [{"code": "meter", "detail": w, "severity": "warn"}
                for w in summary.get("warnings") or []]
    if gh is not None:
        missing = sorted({r["ref"] for r in rows if r.get("ref")})
        warnings += [{"code": "fact_missing", "detail": ref,
                      "severity": "info"}
                     for ref in missing if ref not in facts]
    payload = build_payload(panel, rows, facts, now, warnings)
    write_json(os.path.join(out_dir, "payload.json"), payload)
    return payload


def run_meter(summary, out_dir, now):
    doc = meter.panel_payload(summary, now)
    write_json(os.path.join(out_dir, "meter.json"), doc)
    return doc


# ---------------------------------------------------------------- 入口

def _load_json_file(path, what):
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise PublishError(f"{what}读不到: {path}: {e}") from e


def _parse_opts(argv):
    opts = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--") and i + 1 < len(argv):
            opts[a[2:]] = argv[i + 1]
            i += 2
        else:
            raise PublishError(f"参数无法解析: {a}")
    return opts


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    mode = "all"
    if argv and not argv[0].startswith("--"):
        mode, argv = argv[0], argv[1:]
    if mode not in ("all", "world", "panel", "meter"):
        print(f"未知模式: {mode}", file=sys.stderr)
        return 2
    try:
        opts = _parse_opts(argv)
    except PublishError as e:
        print(str(e), file=sys.stderr)
        return 2
    out_dir = opts.get("out")
    if not out_dir:
        print("缺 --out DIR", file=sys.stderr)
        return 2
    now = int(opts["now"]) if opts.get("now") else int(time.time())
    try:
        os.makedirs(out_dir, exist_ok=True)
        members = _load_json_file(opts.get("members"), "成员表") or {}
        stamps = merge_stamps(opts.get("stamps"))
        if stamps:
            members = stamps
            write_json(os.path.join(out_dir, "members.json"), members)
        # 输入先全量校验/计算，任何一环坏掉都不动既有产出。
        board = gh = summary = None
        if mode in ("all", "world", "panel"):
            board_dir = opts.get("board") or os.environ.get(
                "PINGS2_BOARD_DIR",
                os.path.expanduser("~/workspace/pings2/board"))
            board = ledger.Board(board_dir)
            if os.environ.get("PINGS2_NO_GH") != "1":
                gh = cli.GhChannel()
        if mode in ("all", "panel", "meter"):
            summary = _meter_summary(
                _load_json_file(opts.get("readings"), "读数"),
                _load_json_file(opts.get("calls"), "调用记录"),
                _load_json_file(opts.get("registry"), "注册表"))
        if mode in ("all", "world"):
            run_world(board, gh, members, out_dir, now)
        if mode in ("all", "meter"):
            run_meter(summary, out_dir, now)
        if mode in ("all", "panel"):
            run_panel(board, gh, summary, out_dir, now)
    except (PublishError, ledger.LedgerError) as e:
        try:
            write_json(os.path.join(out_dir, "publish-status.json"),
                       {"generated_at": now, "ok": False, "mode": mode,
                        "warnings": [{"code": "publish_failed",
                                      "detail": str(e),
                                      "severity": "error"}]})
        except OSError:
            pass
        print(f"发布失败：{e}", file=sys.stderr)
        return 1
    write_json(os.path.join(out_dir, "publish-status.json"),
               {"generated_at": now, "ok": True, "mode": mode,
                "warnings": []})
    print(f"published mode={mode} -> {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
