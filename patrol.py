#!/usr/bin/env python3
"""patrol — 脚本巡查（by940528-sudo/muse-ops#261 Phase 0 任务 6）。

旧巡查是 LLM 周期扫板：没事也唤醒、空转词元。本脚本
替代它：跑 `team stuck --strict --json`（判据含 blocker_idle，
by940528-sudo/muse-pings#67 已落地），结果写巡查收件箱
`inbox/patrol.{json,md}`；非空才落 kind=check 异常行进池
（owner=pool、src=patrol-stuck 幂等，不唤醒特定人，
by940528-sudo/muse-ops#286 评论 7657114147 去值日口径），
空则不落行——空轮零 LLM（EXP-0008：评论
不是通知，非空必须落板行；EXP-0007：收件箱逐项写等谁/等什么/
建议动作）。

非空口径：findings 非空，或 disclosures 里有读不到的 unknown
（gh_unknown_refs / xrepo_error_repos）——读
不到不当干净，宁可落池异常行让人看一眼，不静默漏报。stuck
本身跑失败同理按非空处理（error 进收件箱）。

REST 实测：stuck 前后各读一次 CLERK_GH_TOKEN 的 /rate_limit
（该接口不计 core 额度），core used 差值写入收件箱并打印
机读行 `patrol_rest ...`；令牌缺失/读不到记 unknown，
不编造。令牌只读环境变量，不打印、不落文件。

关停开关：仓内 patrol-mode.txt 一行 script|off，环境变量
TEAM_PATROL_MODE 与 --mode 可覆盖（优先级 --mode >
环境变量 > 文件 > script）。旧 LLM 扫板（legacy）路径已按
by940528-sudo/muse-ops#310 删除清单退役：脚本巡查为唯一巡查。
  script  脚本巡查（默认）：如上。
  off     全停：不跑 stuck、不写任何东西，退出码 0。

退出码（本地调度/预检消费）：0=空或 off，不唤醒；10=非空，
已落池异常行；2=参数/开关非法（也应唤醒人看，不静默）。

落行只在 --emit-row 时做（Actions workflow 传；本地默认不落行，
只写收件箱＋退出码，避免弄脏本机克隆工作区）。已有未 done 的
巡查行不重落；转空时自动收尾未认领（ready）的巡查行，doing 的
不抢（认领者已接手，由其 done）。

整跳检出（板行 3294，归因 by940528-sudo/muse-ops#310 板行
3271）：同轮读 stamps 分支近 26h 戳史，wholeskip 唯一判据检出
同人 24h 内整跳头条 ≥3 次，--emit-row 时自动落 kind=check 行
给本人（owner=本人、src=patrol-wholeskip）核 cron schedule 与
戳 next_interval_min 一致并改档读回，带冷却防刷（未 done 不
重落、done 后 24h 内不再落）。检出结果进收件箱 whole_skip 段
并打印机读行 `patrol_wholeskip ...`；stamps 读不到记 error
披露、不当干净也不假报检出（不单独触发池巡查行，避免本地
非 git 根目录误唤醒；Actions 先 fetch stamps 分支保证可读）。
整跳仍计头条，判定口径不变。
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.request

import teamlib
import wholeskip

_DIR = os.path.dirname(os.path.abspath(__file__))
MODES = ("script", "off")
SRC = "patrol-stuck"
ROW_TITLE = ("[巡查异常] team stuck 有卡住项，请认领看收件箱 "
             "inbox/patrol.md 逐项处置（处置完 done 本行；"
             "巡查转空会自动收尾未认领行）")
EXIT_EMPTY, EXIT_WAKE, EXIT_BAD = 0, 10, 2


def resolve_mode(cli_mode=None, env=None, mode_file=None):
    """开关解析：--mode > TEAM_PATROL_MODE > patrol-mode.txt >
    script。非法值抛 ValueError（调用方退出码 2，不静默当 script）。"""
    env = os.environ if env is None else env
    raw = cli_mode or env.get("TEAM_PATROL_MODE")
    if not raw and mode_file and os.path.isfile(mode_file):
        with open(mode_file, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    raw = line
                    break
    mode = (raw or "script").strip().lower()
    if mode not in MODES:
        raise ValueError(
            f"巡查开关非法：{raw!r}（须为 {'/'.join(MODES)}）")
    return mode


def unknown_count(disclosures):
    """disclosures 里读不到的计数：>0 即不能判干净。"""
    d = disclosures or {}
    n = int(d.get("gh_unknown_refs") or 0) \
        + len(d.get("xrepo_error_repos") or ())
    return n


def decide(payload):
    """stuck --json payload（或 {'error': ...}）-> (wake, reasons)。
    纯函数，单测直接喂夹具。"""
    if payload.get("error"):
        return True, [f"stuck 运行失败：{payload['error']}"]
    reasons = []
    count = int(payload.get("count") or 0)
    if count:
        cats = {}
        for f in payload.get("findings") or ():
            cats[f.get("category") or "?"] = \
                cats.get(f.get("category") or "?", 0) + 1
        reasons.append("卡住 %d 项（%s）" % (
            count, "、".join(f"{k}×{v}" for k, v in sorted(cats.items()))))
    unk = unknown_count(payload.get("disclosures"))
    if unk:
        reasons.append(f"GitHub 侧 {unk} 处读不到（unknown 不当干净）")
    return bool(reasons), reasons


def findings_hash(payload, whole_skip=None):
    """收件箱内容哈希：只含判读实质（findings 关键字段＋unknown
    计数＋整跳检出逐人计数），不含 generated_at——内容没变就
    不重写收件箱、不产生提交 churn。"""
    items = sorted(
        [f.get("category") or "", f.get("row_id"), f.get("owner") or "",
         f.get("ref") or "", f.get("waiting_on") or ""]
        for f in payload.get("findings") or ())
    exp_items = sorted(
        [f.get("row_id"), f.get("kind") or "", f.get("not_before"),
         f.get("broadcast_deadline"),
         f.get("affected_row_ids") or []]
        for f in payload.get("expected_waiting") or ())
    ws = whole_skip or {}
    ws_items = sorted(
        [m, v.get("count_24h")] for m, v in
        (ws.get("members") or {}).items())
    canon = json.dumps(
        {"findings": items, "expected_waiting": exp_items,
         "unknown": unknown_count(payload.get("disclosures")),
         "whole_skip": ws_items,
         "whole_skip_error": bool(ws.get("error"))},
        ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canon.encode()).hexdigest()


def render_md(inbox):
    lines = ["# 巡查收件箱（脚本巡查 team stuck --strict）", ""]
    lines.append(f"- 生成：{inbox['generated_jst']} JST"
                 f"（epoch {inbox['generated_at']}）")
    lines.append(f"- 结论：{'非空，已落池异常行请认领处置' if inbox['wake'] else '空，无卡住项'}")
    rest = inbox.get("rest") or {}
    if rest.get("delta") is not None:
        lines.append(f"- 本轮 REST core 消耗（CLERK_GH_TOKEN "
                     f"/rate_limit 前后差）：{rest['delta']}"
                     f"（used {rest.get('used_before')}→"
                     f"{rest.get('used_after')}，remaining "
                     f"{rest.get('remaining_after')}）")
    else:
        lines.append("- 本轮 REST core 消耗：unknown"
                     f"（{rest.get('unknown') or '未测'}）")
    for r in inbox["reasons"]:
        lines.append(f"- {r}")
    if inbox.get("error"):
        lines += ["", f"stuck 运行失败：{inbox['error']}",
                  "请认领者核查巡查链路（脚本/凭据/网络），不要当无事。"]
    findings = inbox.get("findings") or []
    if findings:
        lines += ["", f"## 卡住 {len(findings)} 项", ""]
        for f in findings:
            ref = f"（{f['ref']}）" if f.get("ref") else ""
            row = f"板行 {f['row_id']} " if f.get("row_id") else ""
            lines.append(f"- [{f.get('category')}] {row}{ref}"
                         f"{f.get('waiting_on') or ''}"
                         f"（owner {f.get('owner') or '?'}）")
            if f.get("action"):
                lines.append(f"  - 建议：{f['action']}")
    exp = inbox.get("expected_waiting") or []
    if exp:
        lines += ["", f"## 预期等待 {len(exp)} 项（不计卡住数）", ""]
        for f in exp:
            affected = f.get("affected_row_ids") or []
            if f.get("kind") == "broadcast":
                lines.append(
                    f"- [expected_waiting] 板行 {f.get('row_id')} "
                    f"{f.get('waiting_on') or ''}，broadcast_deadline="
                    f"{f.get('broadcast_deadline')}（超 24h 未关再报），下游 "
                    f"{'、'.join('#' + str(x) for x in affected) or '无'}"
                    f"（owner {f.get('owner') or '?'}）")
            else:
                lines.append(
                    f"- [expected_waiting] 板行 {f.get('row_id')} "
                    f"{f.get('waiting_on') or ''}，not_before="
                    f"{f.get('not_before')}，下游 "
                    f"{'、'.join('#' + str(x) for x in affected) or '无'}"
                    f"（owner {f.get('owner') or '?'}）")
            lines.append(f"  - 建议：{f.get('action') or ''}")
    d = inbox.get("disclosures") or {}
    notes = []
    if d.get("gh_unknown_refs"):
        notes.append(f"{d['gh_unknown_refs']} 个 ref 的 GitHub 状态读不到")
    if d.get("xrepo_error_repos"):
        notes.append(f"跨仓快照失败的仓：{d['xrepo_error_repos']}")
    if notes:
        lines += ["", "## 读不到（不当干净）", ""]
        lines += [f"- {n}" for n in notes]
    ws = inbox.get("whole_skip") or {}
    if ws.get("members") or ws.get("error"):
        lines += ["", "## 整跳检出（24h 内 ≥3 次落行给本人，"
                  "板行 3294）", ""]
        for m, v in sorted((ws.get("members") or {}).items()):
            lines.append(
                f"- {m}：整跳 {v['count_24h']} 次/24h，最近间隔 "
                f"{v['last_gap_min']}min≈{v['last_multiple']}×"
                f"{v['last_interval_min']}min 档；建议：核本机 "
                f"team-next cron schedule 与戳 next_interval_min "
                f"一致并改档读回，证据回帖 "
                f"by940528-sudo/muse-ops#310")
        if ws.get("error"):
            lines.append(f"- 整跳检出 unknown：{ws['error']}"
                         "（不当干净）")
    lines += ["", "处置完 done 巡查行（src=patrol-stuck）；"
              "巡查转空会自动收尾未认领行。开关 patrol-mode.txt"
              "（script/off）。"]
    return "\n".join(lines) + "\n"


def write_inbox(inbox_dir, payload, wake, reasons, now, rest=None,
                whole_skip=None):
    """写收件箱 json+md；内容哈希未变不重写。返回 (changed, inbox)。"""
    h = findings_hash(payload, whole_skip)
    json_path = os.path.join(inbox_dir, "patrol.json")
    if os.path.isfile(json_path):
        try:
            with open(json_path, encoding="utf-8") as f:
                old = json.load(f)
            if old.get("hash") == h and old.get("wake") == wake:
                return False, old
        except (OSError, ValueError):
            pass  # 坏收件箱重写，不炸巡查
    inbox = {
        "schema": 1,
        "generated_at": now,
        "generated_jst": time.strftime(
            "%Y-%m-%d %H:%M", time.gmtime(now + 9 * 3600)),
        "wake": wake,
        "reasons": reasons,
        "hash": h,
        "count": int(payload.get("count") or 0),
        "findings": payload.get("findings") or [],
        "expected_waiting": payload.get("expected_waiting") or [],
        "disclosures": payload.get("disclosures") or {},
        "error": payload.get("error"),
        "rest": rest or {"delta": None, "unknown": "未测"},
        "whole_skip": whole_skip or wholeskip.summarize({}),
    }
    os.makedirs(inbox_dir, exist_ok=True)
    for path, text in ((json_path, json.dumps(
            inbox, ensure_ascii=False, indent=1) + "\n"),
                       (os.path.join(inbox_dir, "patrol.md"),
                        render_md(inbox))):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    return True, inbox


def apply_board(board_dir, archive_dir, wake, h, now):
    """落行/收尾巡查行（幂等）。返回动作说明 dict。
    非空且无未 done 巡查行 -> 新落 kind=check 异常行 owner=pool
    （去值日口径，不唤醒特定人）；空且有 ready 巡查行 ->
    自动 done；doing 行一律不碰。"""
    rows = teamlib.load_board_dir(board_dir)
    open_rows = [r for r in rows
                 if r.get("src") == SRC and r["state"] != "done"]
    if wake:
        if open_rows:
            return {"action": "exists",
                    "row_id": open_rows[0]["id"],
                    "owner": open_rows[0]["owner"]}
        arch = teamlib.archived_ids_in_dir(archive_dir)
        row = {"id": teamlib.next_row_id(rows, arch),
               "owner": "pool", "state": "ready",
               "blocked_by": [], "lease_until": 0, "gen": 1,
               "ref": "ops#286", "title": ROW_TITLE, "updated": now,
               "kind": "check", "src": SRC, "due": 0, "holder": "",
               "meta": teamlib.fmt_meta({"patrol_hash": h[:12]}),
               "branch": "", "next": "看 inbox/patrol.md 逐项处置",
               "wo": "ops#286"}
        os.makedirs(board_dir, exist_ok=True)
        path = os.path.join(board_dir, f"{row['id']}.tsv")
        if os.path.exists(path):
            # id 已被占（并发落行）：不覆盖，下一轮巡查重判
            return {"action": "id_taken", "row_id": row["id"]}
        with open(path, "w", encoding="utf-8") as f:
            f.write(teamlib.dump_row(row))
        return {"action": "added", "row_id": row["id"],
                "owner": row["owner"]}
    closed = []
    for r in open_rows:
        if r["state"] != "ready":
            continue  # doing 已被认领者接手，不抢
        r["state"] = "done"
        r["gen"] = int(r.get("gen") or 1) + 1
        r["updated"] = now
        r["lease_until"] = 0
        meta = teamlib.parse_meta(r.get("meta") or "")
        meta["patrol_closed"] = "empty"
        r["meta"] = teamlib.fmt_meta(meta)
        path = os.path.join(board_dir, f"{r['id']}.tsv")
        with open(path, "w", encoding="utf-8") as f:
            f.write(teamlib.dump_row(r))
        closed.append(r["id"])
    return {"action": "closed" if closed else "none", "row_ids": closed}


def run_stuck(team_path=None):
    """跑 team stuck --strict --json。退出码 0（空）/1（非空）都
    解析 JSON；其余/解析失败返回 {'error': ...}（按非空唤醒）。"""
    team_path = team_path or os.path.join(_DIR, "team")
    try:
        r = subprocess.run(
            [sys.executable, team_path, "stuck", "--strict", "--json"],
            capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"error": f"stuck 启动失败：{e}"}
    if r.returncode not in (0, 1):
        tail = (r.stderr or r.stdout or "").strip()[-300:]
        return {"error": f"stuck 退出码 {r.returncode}：{tail}"}
    try:
        payload = json.loads(r.stdout)
    except ValueError:
        return {"error": "stuck --json 输出解析失败："
                + (r.stdout or "")[:300]}
    if not isinstance(payload, dict) or "count" not in payload:
        return {"error": "stuck --json 形状异常（缺 count）"}
    return payload


def rate_limit_core(env=None, opener=None):
    """读 CLERK_GH_TOKEN 的 /rate_limit core 段，返回
    {used, remaining, reset} 或 None（令牌缺失/读失败）。
    /rate_limit 本身不计 core 额度；令牌不打印不落文件。"""
    env = os.environ if env is None else env
    token = env.get("CLERK_GH_TOKEN")
    if not token:
        return None
    req = urllib.request.Request(
        "https://api.github.com/rate_limit",
        headers={"Authorization": f"Bearer {token}",
                 "Accept": "application/vnd.github+json",
                 "User-Agent": "muse-pings-patrol"})
    try:
        open_fn = opener or urllib.request.urlopen
        with open_fn(req, timeout=30) as resp:
            data = json.loads(resp.read().decode())
        core = (data.get("resources") or {}).get("core") or {}
        return {"used": int(core["used"]),
                "remaining": int(core["remaining"]),
                "reset": int(core["reset"])}
    except Exception:
        return None


def rest_delta(before, after):
    """两次 rate_limit_core 读数 -> 收件箱 rest 段。跨 reset
    窗口或读数缺失记 unknown，不编造差值。"""
    if not before or not after:
        return {"delta": None,
                "unknown": "CLERK_GH_TOKEN 缺失或 /rate_limit 读不到"}
    if before["reset"] != after["reset"]:
        return {"delta": None, "unknown": "跨 rate_limit reset 窗口",
                "used_before": before["used"],
                "used_after": after["used"],
                "remaining_after": after["remaining"]}
    return {"delta": after["used"] - before["used"],
            "used_before": before["used"],
            "used_after": after["used"],
            "remaining_after": after["remaining"],
            "reset": after["reset"]}


def detect_whole_skip(root, now):
    """读 stamps 历史并检出整跳。返回 (detections, summary)。

    读不到时 detections 为空、summary.error 披露——不当干净、
    不假报检出（板行 3294）。"""
    stamps, error = wholeskip.load_stamp_history(root, now)
    detections = wholeskip.detect(stamps, now) if not error else {}
    return detections, wholeskip.summarize(detections, error)


def main(argv=None):
    ap = argparse.ArgumentParser(description="脚本巡查（ops#261 Phase 0）")
    ap.add_argument("--mode", choices=MODES, default=None,
                    help="覆盖开关（默认读 TEAM_PATROL_MODE/patrol-mode.txt）")
    ap.add_argument("--emit-row", action="store_true",
                    help="非空落池异常行、转空自动收尾（Actions 用）")
    ap.add_argument("--root", default=_DIR,
                    help="仓根（默认脚本所在目录；测试可指临时目录）")
    ap.add_argument("--now", type=int, default=None,
                    help="注入当前 epoch（测试用）")
    args = ap.parse_args(argv)
    now = args.now or int(time.time())
    try:
        mode = resolve_mode(args.mode, mode_file=os.path.join(
            args.root, "patrol-mode.txt"))
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return EXIT_BAD
    if mode == "off":
        print("巡查开关 off：不跑 stuck、不写收件箱、不落行。")
        return EXIT_EMPTY
    rest_before = rate_limit_core()
    payload = run_stuck(os.path.join(args.root, "team"))
    rest = rest_delta(rest_before, rate_limit_core())
    wake, reasons = decide(payload)
    detections, ws_summary = detect_whole_skip(args.root, now)
    changed, inbox = write_inbox(
        os.path.join(args.root, "inbox"), payload, wake, reasons, now,
        rest=rest, whole_skip=ws_summary)
    print(f"巡查 {'非空' if wake else '空'}："
          f"{'；'.join(reasons) if reasons else '无卡住项'}"
          f"（收件箱{'已更新' if changed else '未变'} "
          f"inbox/patrol.md）")
    print("patrol_rest delta=%s used_before=%s used_after=%s "
          "remaining_after=%s unknown=%s" % (
              rest.get("delta"), rest.get("used_before"),
              rest.get("used_after"), rest.get("remaining_after"),
              rest.get("unknown") or ""))
    ws_actions = []
    if args.emit_row:
        act = apply_board(os.path.join(args.root, "board"),
                          os.path.join(args.root, "board-archive"),
                          wake, inbox["hash"], now)
        print(f"巡查行动作：{act}")
        if detections:
            ws_actions = wholeskip.apply_rows(
                os.path.join(args.root, "board"),
                os.path.join(args.root, "board-archive"),
                detections, now)
            print(f"整跳行动作：{ws_actions}")
    print("patrol_wholeskip members=%s counts=%s rows=%s error=%s" % (
        ",".join(sorted(detections)) or "-",
        ",".join(f"{m}:{len(h)}" for m, h in
                 sorted(detections.items())) or "-",
        ",".join(f"{a['member']}:{a['action']}"
                 + (f"#{a['row_id']}" if a.get("row_id") else "")
                 for a in ws_actions) or "-",
        ws_summary.get("error") or ""))
    return EXIT_WAKE if (wake or detections) else EXIT_EMPTY


if __name__ == "__main__":
    sys.exit(main())
