#!/usr/bin/env python3
"""patrol — 脚本巡查（by940528-sudo/muse-ops#261 Phase 0 任务 6）。

旧巡查是值日/bai0 的 LLM 周期扫板：没事也唤醒、空转词元。本脚本
替代它：跑 `team stuck --strict --json`（判据含 blocker_idle，
by940528-sudo/muse-pings#67 已落地），结果写值日收件箱
`inbox/duty-patrol.{json,md}`；非空才落 kind=check 行给当日值日
（teamlib.duty_trio 现算、src=patrol-stuck 幂等），空则不落行——
值日 LLM 只在有义务时被唤醒处置，空轮零 LLM（EXP-0008：评论
不是通知，非空必须落板行；EXP-0007：收件箱逐项写等谁/等什么/
建议动作）。

非空口径：findings 非空，或 disclosures 里有读不到的 unknown
（gh_unknown_refs / pr_facts_unknown / xrepo_error_repos）——读
不到不当干净，宁可唤醒值日看一眼，不静默漏报。stuck 本身跑失败
同理按非空处理（error 进收件箱）。

关停开关（旧巡查保留一个 Phase，回滚路径）：仓内 patrol-mode.txt
一行 script|legacy|off，环境变量 TEAM_PATROL_MODE 与 --mode 可
覆盖（优先级 --mode > 环境变量 > 文件 > script）。
  script  新巡查（默认）：如上。
  legacy  切回旧巡查：本脚本不写收件箱、不落行；本地调用退出码
          11 通知调度方按旧方式唤醒 LLM 扫板，Actions 侧只留
          summary 说明（旧 cron 由值日机恢复）。
  off     全停：不跑 stuck、不写任何东西，退出码 0。

退出码（本地调度/预检消费）：0=空或 off，不唤醒；10=非空，唤醒
值日看收件箱；11=legacy，唤醒旧巡查；2=参数/开关非法（也应唤醒
人看，不静默）。

落行只在 --emit-row 时做（Actions workflow 传；本地默认不落行，
只写收件箱＋退出码，避免弄脏本机克隆工作区）。已有未 done 的
巡查行不重落；转空时自动收尾未认领（ready）的巡查行，doing 的
不抢（值日已接手，由其 done）。
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time

import teamlib

_DIR = os.path.dirname(os.path.abspath(__file__))
MODES = ("script", "legacy", "off")
SRC = "patrol-stuck"
ROW_TITLE = ("[巡查] team stuck 有卡住项，请值日看收件箱 "
             "inbox/duty-patrol.md 逐项处置（处置完 done 本行；"
             "巡查转空会自动收尾未认领行）")
EXIT_EMPTY, EXIT_WAKE, EXIT_LEGACY, EXIT_BAD = 0, 10, 11, 2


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
        + int(d.get("pr_facts_unknown") or 0) \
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


def findings_hash(payload):
    """收件箱内容哈希：只含判读实质（findings 关键字段＋unknown
    计数），不含 generated_at——内容没变就不重写收件箱、不产生
    提交 churn。"""
    items = sorted(
        [f.get("category") or "", f.get("row_id"), f.get("owner") or "",
         f.get("ref") or "", f.get("waiting_on") or ""]
        for f in payload.get("findings") or ())
    canon = json.dumps(
        {"findings": items,
         "unknown": unknown_count(payload.get("disclosures"))},
        ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canon.encode()).hexdigest()


def render_md(inbox):
    lines = ["# 值日收件箱（脚本巡查 team stuck --strict）", ""]
    lines.append(f"- 生成：{inbox['generated_jst']} JST"
                 f"（epoch {inbox['generated_at']}）")
    lines.append(f"- 结论：{'非空，请值日处置' if inbox['wake'] else '空，无卡住项'}")
    for r in inbox["reasons"]:
        lines.append(f"- {r}")
    if inbox.get("error"):
        lines += ["", f"stuck 运行失败：{inbox['error']}",
                  "请值日核查巡查链路（脚本/凭据/网络），不要当无事。"]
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
    d = inbox.get("disclosures") or {}
    notes = []
    if d.get("gh_unknown_refs"):
        notes.append(f"{d['gh_unknown_refs']} 个 ref 的 GitHub 状态读不到")
    if d.get("pr_facts_unknown"):
        notes.append(f"{d['pr_facts_unknown']} 个 PR 的审查结论读不到")
    if d.get("xrepo_error_repos"):
        notes.append(f"跨仓快照失败的仓：{d['xrepo_error_repos']}")
    if notes:
        lines += ["", "## 读不到（不当干净）", ""]
        lines += [f"- {n}" for n in notes]
    lines += ["", "处置完 done 巡查行（src=patrol-stuck）；"
              "巡查转空会自动收尾未认领行。开关 patrol-mode.txt"
              "（script/legacy/off）。"]
    return "\n".join(lines) + "\n"


def write_inbox(inbox_dir, payload, wake, reasons, now):
    """写收件箱 json+md；内容哈希未变不重写。返回 (changed, inbox)。"""
    h = findings_hash(payload)
    json_path = os.path.join(inbox_dir, "duty-patrol.json")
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
        "disclosures": payload.get("disclosures") or {},
        "error": payload.get("error"),
    }
    os.makedirs(inbox_dir, exist_ok=True)
    for path, text in ((json_path, json.dumps(
            inbox, ensure_ascii=False, indent=1) + "\n"),
                       (os.path.join(inbox_dir, "duty-patrol.md"),
                        render_md(inbox))):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    return True, inbox


def apply_board(board_dir, archive_dir, wake, duty_owner, h, now):
    """落行/收尾巡查行（幂等）。返回动作说明 dict。
    非空且无未 done 巡查行 -> 新落 kind=check 行给 duty_owner
    （无值日可用落 pool）；空且有 ready 巡查行 -> 自动 done；
    doing 行一律不碰。"""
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
               "owner": duty_owner or "pool", "state": "ready",
               "blocked_by": [], "lease_until": 0, "gen": 1,
               "ref": "ops#261", "title": ROW_TITLE, "updated": now,
               "kind": "check", "src": SRC, "due": 0, "holder": "",
               "meta": teamlib.fmt_meta({"patrol_hash": h[:12]}),
               "branch": "", "next": "看 inbox/duty-patrol.md 逐项处置",
               "wo": "ops#261"}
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
            continue  # doing 已被值日接手，不抢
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


def duty_owner_now(now):
    """当日值日（teamlib.duty_trio 现算唯一正本）；取不到返回 None
    （落 pool，不编造人）。"""
    try:
        import boardsnap
        snap = boardsnap.snapshot()
        roster = teamlib.duty_trio(
            snap["all_rows"], snap["stamp_meta"], now).get("roster") or []
        return roster[0][1] if roster else None
    except Exception as e:
        print(f"值日现算失败（落 pool）：{e}", file=sys.stderr)
        return None


def main(argv=None):
    ap = argparse.ArgumentParser(description="脚本巡查（ops#261 Phase 0）")
    ap.add_argument("--mode", choices=MODES, default=None,
                    help="覆盖开关（默认读 TEAM_PATROL_MODE/patrol-mode.txt）")
    ap.add_argument("--emit-row", action="store_true",
                    help="非空落巡查行给值日、转空自动收尾（Actions 用）")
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
    if mode == "legacy":
        print("巡查开关 legacy：已切回旧巡查，本脚本不写收件箱、"
              "不落行；请按旧方式唤醒 LLM 扫板（旧 cron 由值日机恢复）。")
        return EXIT_LEGACY
    payload = run_stuck(os.path.join(args.root, "team"))
    wake, reasons = decide(payload)
    changed, inbox = write_inbox(
        os.path.join(args.root, "inbox"), payload, wake, reasons, now)
    print(f"巡查 {'非空' if wake else '空'}："
          f"{'；'.join(reasons) if reasons else '无卡住项'}"
          f"（收件箱{'已更新' if changed else '未变'} "
          f"inbox/duty-patrol.md）")
    if args.emit_row:
        owner = duty_owner_now(now) if wake else None
        act = apply_board(os.path.join(args.root, "board"),
                          os.path.join(args.root, "board-archive"),
                          wake, owner, inbox["hash"], now)
        print(f"巡查行动作：{act}")
    return EXIT_WAKE if wake else EXIT_EMPTY


if __name__ == "__main__":
    sys.exit(main())
