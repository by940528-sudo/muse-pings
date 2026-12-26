#!/usr/bin/env python3
"""patrol — 脚本巡查（by940528-sudo/muse-ops#261 Phase 0 任务 6）。

旧巡查是 LLM 周期扫板：没事也唤醒、空转词元。本脚本替代它：跑 `team stuck --strict --json`（判据含blocker_idle，by940528-sudo/muse-pings#67已落地），结果组装巡查收件箱`inbox/patrol.{json,md}`并发布
world 分支（ops#650 第 20条，不再提交进main）；非空才落
kind=check异常行进池（owner=pool、src=patrol-stuck幂等，不唤醒特定人，by940528-sudo/muse-ops#286
评论7657114147去值日口径），空则不落行——空轮零LLM（EXP-0008：评论不是通知，非空必须落板行；EXP-0007：收件箱逐项写等谁/等什么/建议动作）。

非空口径：findings 非空，或 disclosures 里有读不到的
unknown（gh_unknown_refs/xrepo_error_repos）——读不到不当干净，宁可落池异常行让人看一眼，不静默漏报。stuck本身跑失败同理按非空处理（error进收件箱）。

REST 实测：stuck 前后各读一次 CLERK_GH_TOKEN 的 /rate_limit（该接口不计 core 额度），core used 差值写入收件箱并打印机读行
`patrol_rest ...`；令牌缺失/读不到记unknown，不编造。令牌只读环境变量，不打印、不落文件。

脚本巡查为定版唯一路径（仓内文件开关已按
by940528-sudo/muse-ops#638 删除，TEAM_PATROL_MODE env 面
已按 by940528-sudo/muse-ops#645 删除）；--mode 紧急覆盖
保留（优先级 --mode > script）。旧 LLM 扫板（legacy）路径已按
by940528-sudo/muse-ops#310 删除清单退役：脚本巡查为唯一巡查。
  script  脚本巡查（默认）：如上。
  off     全停：不跑 stuck、不写任何东西，退出码 0。

退出码（本地调度/预检消费）：0=空或 off，不唤醒；10=非空，已落池异常行；2=参数/开关非法（也应唤醒人看，不静默）。

落行与 world 发布只在 --emit-row 时做（文员轮 reconcile.yml 传，by940528-sudo/muse-ops#615 R7巡查并入文员；本地默认不落行不发布、只给退出码，--out-dir
才落产物文件到指定目录，不弄脏本机克隆工作区）。已有未done的巡查行不重落；转空时自动收尾未认领（ready）的巡查行，doing 的不抢（认领者已接手，由其 done）。

整跳检出（板行 3294，归因 by940528-sudo/muse-ops#310 板行3271）：同轮读 stamps 分支近26h戳史，wholeskip 唯一判据检出同人 24h
内整跳头条 ≥3 次，--emit-row 时自动落kind=check行给本人（owner=本人、src=patrol-wholeskip）核 cron schedule
与本档间隔（门铃 interval_min）一致并读回，按成员＋缺戳段身份去重（未 done 不重落；done
核销段不重报，未核销新段≥3才落新行且只报新段，by940528-sudo/muse-ops#560 板行 4061 裁定）。检出结果进收件箱
whole_skip段并打印机读行`patrol_wholeskip ...`；stamps 读不到记error披露、不当干净也不假报检出（不单独触发池巡查行，避免本地非
git根目录误唤醒；Actions 先 fetch stamps分支保证可读）。整跳仍计头条，判定口径不变。

单/PR 级久未更新（by940528-sudo/muse-ops#499 板行 3417）：stuck 的 stale_entity finding（非阻塞open 单/PR 最后更新超1.5
小时，判据正本teamgraph.stuck_findings）不进聚合巡查行，--emit-row
时按对象各落一张pool检查行（kind=check、src=patrol-stale-entity:<ref>、meta stale_entity=1/stale_ref/stale_kind/entity_updated_at/detected_at机读标记，采集器按src
前缀＋detected_at 按小时复算本检测丢进
pool的件数）；同对象已有活检查行不重落（src幂等），对象更新/转阻塞后自动收尾未认领（ready）检查行、doing不抢，xrepo读失败轮不收尾（读不到不当已更新）。处置口径写在行标题/next：先定位工具问题、是就同链立行修工具面向整类（工具自优化闭环），禁止刷updated销账。聚合巡查行只管其余 finding/unknown/error，不与检查行重复。
久未更新两类落归因＋修工具行（判据单点 stuckloop 归因段，出处见 rules.registry）：对象消解只标注不自动收尾，同类已归因在办并入计数，修复后复发落新行引用上次，归因行自指一层。

板行全终结单未关（原正向僵尸，by940528-sudo/muse-ops#549两段式）已改文员直关（by940528-sudo/muse-ops#559用户裁定：识别即关，不落池行、不等宽限、不要求关闭合同）：巡查findings不再报本类，本脚本不再落收尾行；存量未认领（ready）的patrol-zombie-issue收尾行由巡查清理收尾（meta patrol_closed=zombie_direct_close），doing
不抢。

反向僵尸与行级久未动（by940528-sudo/muse-ops#537 板行3830）：closed_issue_open_rows（issue 已closed 名下仍有 open
实质行）按单落pool收尾行（src=patrol-closed-issue:<ref>、meta closed_issue=1/closed_ref/open_row_ids/detected_at），义务＝逐行判done/cancel并回帖关单单据；stale_unblocked（行级ready
无阻塞超 1.5
小时未动）按行落pool检查行（src=patrol-stale-row:<行号>、meta stale_row=1/stale_row_id/detected_at），不再只躺收件箱/聚合行。三类与stale_entity同机制：src幂等不重落、finding
消解后自动收尾未认领行、doing 不抢、读不到不当已消解（GH 侧两类xrepo 读失败轮不收尾，closed_issue类另加逐 ref 读失败 gh_unknown
轮不收尾——窗外老关单只靠逐 ref证据，板行 3847；行级板侧只看 payload error）；人工done 后冷却在teamgraph 判读侧（同stale_entity
口径）。聚合巡查行排除四类，不重复唤醒。

活干完只剩 held 行（by940528-sudo/muse-ops#571 板行 4144，实证ops#563）：held_only_issue（open单实质行已有终结、剩余活行全
/hold 且 hold 超 1.5小时）同机制按单落
pool检查行（src=patrol-held-only:<ref>、meta held_only=1/held_ref/held_row_ids/hold_since/detected_at），义务＝证据齐关单、复测独立成行/事故重开或事件依赖gate，不许关单挂未来时间窗（ops#526禁等待期）；finding
消解（关单/解除 hold/新活行）后自动收尾未认领行，人工done 后冷却在 teamgraph判读侧。聚合巡查行排除本类。

长任务进度停滞（by940528-sudo/muse-ops#594 板行4248）：progress_stalled（doing＋派单标记＋进度指针行超
30分钟无进度上报，判据teamlib.progress_stall；blocked_by 未解的门控等待行活动钟暂停不检出、解锁后自解锁时刻恢复）同机制按行落pool检查行（src=patrol-progress-stalled:<行号>、meta progress_stalled=1/progress_row_id/progress_at/detected_at），义务＝owner核子agent/长跑存活，活着
team progress 续心跳；租约判读 stale 后才 claim --takeover 接管（派单保护期内只催 progress/落指名行，出处见 rules.registry）；进度更新消解后自动收尾未认领行，人工 done 后冷却在teamgraph 判读侧。聚合巡查行排除本类。

呈现层纯呈现（ops#613 R5）：stuck 判读单点 teamgraph.stuck_findings，本脚本只消费 findings落行/呈现，src前缀直引teamlib 单点，不再
import 呈现层 render。"""
import argparse
import json
import os
import subprocess
import sys
import time

import boardio  # 活板孤儿分支机器面读板/物化/提交
import inbox as inbox_mod  # world 分支文件读（判据层）
import store  # world 发布单点（ops#647）
from gh import transport
import poolqueue, stuckloop, teamlib  # noqa: E401 队列聚合/检查者规范单点
import wholeskip

_DIR = os.path.dirname(os.path.abspath(__file__))
MODES = ("script", "off")
SRC = "patrol-stuck"
# 已按对象/行自动落 pool 检查行的 finding 类别（ops#537）：
# 聚合巡查行排除、main 逐类落行，单一登记防漏接新类。
ROW_CATEGORIES = ("stale_entity", "closed_issue_open_rows", "stale_unblocked", "held_only_issue", "progress_stalled")
ROW_TITLE = teamlib.with_advance_duty(
    "[巡查异常] team stuck 有卡住项，请认领看 world 分支收件箱 "
    "inbox/patrol.md（git show origin/world:inbox/patrol.md）"
    "逐项处置（处置完 done 本行；"
    "巡查转空会自动收尾未认领行）")  # 点名推进义务 ops#509
EXIT_EMPTY, EXIT_WAKE, EXIT_BAD = 0, 10, 2


def resolve_mode(cli_mode=None, env=None):
    """开关解析：--mode > script（定版默认；TEAM_PATROL_MODE
    env 面 D8 查证无人在用，已按 ops#645 删除）。非法值抛
    ValueError（调用方退出码 2，不静默当 script）。
    env 参数保留调用形状兼容，不再读。"""
    raw = cli_mode
    mode = (raw or "script").strip().lower()
    if mode not in MODES:
        raise ValueError(
            f"巡查开关非法：{raw!r}（须为 {'/'.join(MODES)}）")
    return mode


def unknown_count(disclosures):
    """disclosures 里读不到的计数：>0 即不能判干净。"""
    d = disclosures or {}
    n = int(d.get("gh_unknown_refs") or 0) \
        + int(d.get("stale_entity_unknown_updated") or 0) \
        + len(d.get("xrepo_error_repos") or ())
    return n


# 只消费 teamgraph 单点判据的单列标记，不重判（出处见 rules.registry）。
def _relay_pending(f): return bool(f.get("relay_pending"))
def _capability_pending(f): return bool(f.get("capability_pending"))
def _single_listed(f): return _relay_pending(f) or _capability_pending(f)


def decide(payload):
    """stuck payload -> (wake, reasons)；单列项不计唤醒。"""
    if payload.get("error"):
        return True, [f"stuck 运行失败：{payload['error']}"]
    reasons = []
    active = [f for f in payload.get("findings") or () if not _single_listed(f)]
    if active:
        cats = {}
        for f in active:
            cats[f.get("category") or "?"] = cats.get(f.get("category") or "?", 0) + 1
        reasons.append("卡住 %d 项（%s）" % (len(active), "、".join(f"{k}×{v}" for k, v in sorted(cats.items()))))
        reasons += [r] if (r := poolqueue.decide_reason((payload.get("disclosures") or {}).get("pool_queue"))) else []
    unk = unknown_count(payload.get("disclosures"))
    if unk:
        reasons.append(f"GitHub 侧 {unk} 处读不到（unknown 不当干净）")
    return bool(reasons), reasons


def aggregate_wake(payload):
    """聚合巡查行是否非空：已按对象/行落检查行的类别与单列项
    不进聚合行重复唤醒；其余 finding、unknown、error 照旧。"""
    if payload.get("error"):
        return True
    if unknown_count(payload.get("disclosures")):
        return True
    return any(f.get("category") not in ROW_CATEGORIES and not _single_listed(f)
               and not f.get("queue_aggregated") for f in payload.get("findings") or ())


def findings_inputs(payload, whole_skip=None):
    """巡查结论指纹的判据输入集（定版，ops#592 §3-D③）：findings
    关键字段＋unknown 计数＋整跳逐人计数；
    generated_at/rest 等每轮必变量不入集，防指纹抖动。"""
    # 稳定键不含 waiting_on 分钟数；capability-pending 单列项
    # 不入指纹，单列集合增减本身不落巡查行（出处见 rules.registry）。
    items = sorted(
        [f.get("category") or "", f.get("row_id"), f.get("owner") or "", f.get("ref") or "",
         f.get("blocker_id"), f.get("blocker_owner") or "",
         sorted(f.get("affected_row_ids") or ()), sorted(f.get("row_ids") or ()),
         bool(f.get("relay_pending")), f.get("capability_slug") or "",
         sorted(f.get("holders") or ())]
        for f in payload.get("findings") or ()
        if not f.get("queue_aggregated") and not _capability_pending(f))
    ws = whole_skip or {}
    ws_items = sorted([m, v.get("count_24h")] for m, v in
                      (ws.get("members") or {}).items())
    disc = payload.get("disclosures") or {}
    # 错误原文入指纹（ops#666）：原文变化即结论变化，收件箱
    # 重写且核销后同计数不同根因不被旧指纹抑制。
    err_items = sorted([str(k), str(v)] for k, v in
                       list((disc.get("xrepo_errors") or {}).items())
                       + list((disc.get("gh_unknown_detail") or {}).items()))
    return {"findings": items, "pool_queue_items": ((payload.get("disclosures") or {}).get("pool_queue") or {}).get("items") or [],
            "unknown": unknown_count(payload.get("disclosures")),
            "unknown_errors": err_items,
            "whole_skip": ws_items,
            "whole_skip_error": bool(ws.get("error"))}


def findings_hash(payload, whole_skip=None):
    """收件箱内容哈希＝巡查结论指纹（teamlib.conclusion_fingerprint
    单点）：内容没变不重写收件箱、不产生提交 churn；同指纹已核销
    不重落行（apply_board）。"""
    return teamlib.conclusion_fingerprint(
        "patrol-stuck", findings_inputs(payload, whole_skip))[0]


def _latest_verified_done(rows, archive_rows, srcs):
    """src 集 -> 最近一张已核销 done 行（活板＋归档倒扫）。

    核销＝人工 done：自动收尾（meta patrol_closed）与 cancel
    作废不算核销（同 wholeskip 口径），同指纹再现照常落行。
    归档行由调用方自 archive 分支载入（ops#658），按 id
    倒序扫、集齐即停。"""
    want = set(srcs or ())
    out = {}
    if not want:
        return out

    def consider(r):
        src = r.get("src") or ""
        if src not in want or src in out or r.get("state") != "done":
            return
        if teamlib.is_cancelled(r):
            return
        if teamlib.parse_meta(r.get("meta") or "").get("patrol_closed"):
            return
        out[src] = r

    for r in sorted(rows or (), key=lambda x: -(x.get("id") or 0)):
        consider(r)
    if len(out) < len(want):
        for r in sorted(archive_rows or (),
                        key=lambda x: -(x.get("id") or 0)):
            if len(out) >= len(want):
                break
            consider(r)
    return out


def render_md(inbox):
    lines = ["# 巡查收件箱（脚本巡查 team stuck --strict）", ""]
    lines.append(f"- 生成：{inbox['generated_jst']} JST"
                 f"（epoch {inbox['generated_at']}）")
    _relay_n = sum(1 for f in inbox.get("findings") or () if _relay_pending(f))
    _cap_n = sum(1 for f in inbox.get("findings") or () if _capability_pending(f))  # 单列计数
    lines.append("- 结论：" + ("非空，已落池异常行请认领处置" if inbox["wake"] else
                 f"无聚合唤醒项（relay-pending {_relay_n} 项、capability-pending {_cap_n} 项单列于下，不落聚合巡查行）" if _relay_n or _cap_n else "空，无卡住项"))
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
    lines += [f"- {r}" for r in inbox["reasons"]]
    if inbox.get("error"):
        lines += ["", f"stuck 运行失败：{inbox['error']}",
                  "请认领者核查巡查链路（脚本/凭据/网络），不要当无事。"]
    findings = inbox.get("findings") or []
    relay = [f for f in findings if _relay_pending(f)]
    cap = [f for f in findings if _capability_pending(f)]
    active = [f for f in findings if not _single_listed(f)]  # 卡住面
    def emit(f):
        ref = f"（{f['ref']}）" if f.get("ref") else ""
        row = f"板行 {f['row_id']} " if f.get("row_id") else ""
        lines.append(f"- [{f.get('category')}] {row}{ref}"
                     f"{f.get('waiting_on') or ''}"
                     f"（owner {f.get('owner') or '?'}）")
        if f.get("action"):
            lines.append(f"  - 建议：{f['action']}")
    if active:
        lines += ["", f"## 卡住 {len(active)} 项", ""]
        for f in active: emit(f)
    if relay:
        lines += ["", f"## relay-pending {len(relay)} 项（blocker owner=bai0，聚合巡查不唤醒；blocker 静默超 24h 恢复聚合报告）", ""]
        for f in relay: emit(f)
    lines += poolqueue.capability_inbox_lines(cap)
    lines += poolqueue.inbox_lines((inbox.get("disclosures") or {}).get("pool_queue")) + stuckloop.attribution_count_lines(findings)
    d = inbox.get("disclosures") or {}
    notes = []
    if d.get("gh_unknown_refs"):
        notes.append(f"{d['gh_unknown_refs']} 个 ref 的 GitHub 状态读不到")
        for ref, err in sorted(
                (d.get("gh_unknown_detail") or {}).items()):
            notes.append(f"{ref}：{err}")
    if d.get("stale_entity_unknown_updated"):
        notes.append(
            f"{d['stale_entity_unknown_updated']} 个 open 单/PR 的 "
            "updated_at 读不到（久未更新检测跳过并计数）")
    if d.get("xrepo_error_repos"):
        notes.append(f"跨仓快照失败的仓：{d['xrepo_error_repos']}")
        for repo, err in sorted(
                (d.get("xrepo_errors") or {}).items()):
            notes.append(f"{repo}：{err}")
    if notes:
        lines += ["", "## 读不到（不当干净）", ""]
        lines += [f"- {n}" for n in notes]
    ws = inbox.get("whole_skip") or {}
    if ws.get("members") or ws.get("error"):
        lines += ["", "## 整跳检出（24h 内 ≥3 次落行给本人，"
                  "板行 3294）", ""]
        lines += wholeskip.summary_lines(ws)
        if ws.get("error"):
            lines.append(f"- 整跳检出 unknown：{ws['error']}"
                         "（不当干净）")
    lines += ["", "处置完 done 巡查行（src=patrol-stuck）；"
              "巡查转空会自动收尾未认领行。",
              "", stuckloop.CHECKER_NORM]
    return "\n".join(lines) + "\n"


def build_inbox(payload, wake, reasons, now, rest=None,
                whole_skip=None):
    """巡查产物组装（纯函数）：返回 (inbox dict, 文件集
    {inbox/patrol.json, inbox/patrol.md})，发布 world 分支
    （ops#650 第 20 条），不再提交进 main。"""
    inbox = {
        "schema": 1, "generated_at": now,
        "generated_jst": time.strftime(
            "%Y-%m-%d %H:%M", time.gmtime(now + 9 * 3600)),
        "wake": wake, "reasons": reasons,
        "hash": findings_hash(payload, whole_skip),
        "count": int(payload.get("count") or 0),
        "findings": payload.get("findings") or [],
        "disclosures": payload.get("disclosures") or {},
        "error": payload.get("error"),
        "rest": rest or {"delta": None, "unknown": "未测"},
        "whole_skip": whole_skip or wholeskip.summarize({})}
    files = {"inbox/patrol.json": json.dumps(
                 inbox, ensure_ascii=False, indent=1) + "\n",
             "inbox/patrol.md": render_md(inbox)}
    return inbox, files


def publish_inbox(root, files, inbox, push=True):
    """巡查产物发布 world 分支（store.publish 单提交，非强推、
    撞并发重放）。world 上已有同 hash+wake 产物则跳过（零提交、
    不 churn generated_at）。返回 (是否发布, 说明)；发布失败抛
    store.WriteError 由调用方响亮失败、下轮重试。"""
    backend = store.GitBackend(root, push=push, ident="patrol")
    _st, prev_text, _sha = backend.get_contents(
        store.REPO, "inbox/patrol.json", branch=inbox_mod.WORLD_BRANCH)
    if prev_text:
        try:
            prev = json.loads(prev_text)
        except ValueError:
            prev = None
        if prev and prev.get("hash") == inbox["hash"] \
                and prev.get("wake") == inbox["wake"]:
            return False, "world 巡查产物未变，跳过发布"
    entries = [(p, files[p]) for p in sorted(files)]
    store.Store(backend).publish(
        lambda: (entries, None, backend.head(inbox_mod.WORLD_BRANCH)),
        f"patrol inbox {inbox['hash'][:12]} (by940528-sudo/muse-ops#650)",
        branch=inbox_mod.WORLD_BRANCH, retries=2,
        on_retry=lambda *a: None)
    return True, "巡查产物已发布 world 分支 inbox/patrol.{json,md}"


def write_out_dir(out_dir, files):
    """本地预检落文件到指定目录（不写仓内 inbox/）。返回是否
    与已有文件不同。"""
    changed = False
    os.makedirs(out_dir, exist_ok=True)
    for path, text in sorted(files.items()):
        dest = os.path.join(out_dir, os.path.basename(path))
        old = None
        if os.path.isfile(dest):
            with open(dest, encoding="utf-8") as f:
                old = f.read()
        if old != text:
            changed = True
            tmp = dest + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, dest)
    return changed


def apply_board(board_dir, archive_rows, wake, h, now, inputs=None):
    """落行/收尾巡查行（幂等）。返回动作说明 dict。
    非空且无未 done 巡查行 -> 新落 kind=check 异常行 owner=pool
    （去值日口径，不唤醒特定人）；空且有 ready 巡查行 ->
    自动 done；doing 行一律不碰。结论指纹销账（ops#592）：
    最近已核销巡查行指纹与本轮相同 -> 不重落（suppressed_fp）；
    指纹变化 -> 落新行，meta 带 prev 指纹与变化项、next 回明。"""
    rows = teamlib.load_board_dir(board_dir)
    open_rows = [r for r in rows
                 if r.get("src") == SRC and r["state"] != "done"]
    if wake:
        if open_rows:
            return {"action": "exists",
                    "row_id": open_rows[0]["id"],
                    "owner": open_rows[0]["owner"]}
        arch = {r["id"] for r in archive_rows or ()}
        prev = _latest_verified_done(rows, archive_rows, {SRC}).get(SRC)
        prev_meta = teamlib.parse_meta(
            (prev or {}).get("meta") or "")
        prev_fp = prev_meta.get("patrol_fp") or \
            prev_meta.get("patrol_hash") or ""
        if prev is not None and prev_fp and \
                h[:len(prev_fp)] == prev_fp:
            return {"action": "suppressed_fp", "row_id": prev["id"],
                    "fp": h[:12]}
        meta = {"patrol_hash": h[:12], "patrol_fp": h[:16]}
        nxt = ("看 world 分支 inbox/patrol.md 逐项处置"
               "（git show origin/world:inbox/patrol.md）")
        if inputs is not None:
            canon = teamlib.conclusion_fingerprint(
                "patrol-stuck", inputs)[1]
            blob = json.dumps(canon, ensure_ascii=False,
                              sort_keys=True)
            if len(blob) <= 1200:
                meta["patrol_inputs"] = blob
            if prev is not None and prev_fp:
                meta["patrol_prev_fp"] = prev_fp
                try:
                    old_inputs = json.loads(
                        prev_meta.get("patrol_inputs") or "{}")
                except ValueError:
                    old_inputs = {}
                changed = teamlib.fingerprint_changed_keys(
                    old_inputs, canon) if old_inputs else []
                if changed:
                    meta["patrol_changed"] = ",".join(changed)
                    nxt += (f"；结论指纹已变（上次核销行 "
                            f"#{prev['id']}），变化项："
                            f"{'、'.join(changed)}")
                else:
                    nxt += (f"；结论指纹已变（上次核销行 "
                            f"#{prev['id']}，变化项无存量输入可比）")
        nxt += "；" + stuckloop.CHECKER_NORM
        row = {"id": teamlib.next_row_id(rows, arch),
               "owner": "pool", "state": "ready",
               "blocked_by": [], "lease_until": 0, "gen": 1,
               "ref": "ops#286", "title": ROW_TITLE, "updated": now,
               "kind": "check", "src": SRC, "due": 0, "holder": "",
               "meta": teamlib.fmt_meta(meta),
               "branch": "", "next": nxt,
               "wo": "ops#286"}
        teamlib.with_origin_meta(row, now)  # 落行带入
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


def _gh_side_close_ok(payload):
    """GH 侧 finding 的自动收尾门：payload error 或 xrepo 有仓
    读失败时不收尾（读不到不当已消解）。"""
    disclosures = payload.get("disclosures") or {}
    return not payload.get("error") and not disclosures.get(
        "xrepo_error_repos")


def _closed_issue_close_ok(payload):
    """closed_issue 收尾行专属收尾门（板行 3847 一审必改）：
    检出证据一半来自逐 ref 查询（窗外老关单只靠 gh_by_ref），
    故除 xrepo 读失败外，任一 ref 读失败（gh_unknown_refs>0）
    轮也不自动收尾——该轮 findings 为空分不清「已消解」与
    「没读到」。取舍：只用既有计数整类保守挡收尾（不改
    disclosures schema 带 unknown 清单逐 ref 放行），代价是
    无关 ref 读失败时收尾延后一轮，换整类不误收尾、不 churn
    行号。stale_entity 证据只走 xrepo，不受此门影响。"""
    disclosures = payload.get("disclosures") or {}
    return _gh_side_close_ok(payload) and not disclosures.get(
        "gh_unknown_refs")


def _finding_row_specs():
    """自动落行三类的登记表（ops#537）：类别 -> 落行规格。
    key(finding)->幂等键（src 后缀）；build(finding, now)->
    (ref, title, next, wo, meta)；close_reason 自动收尾 meta
    标记；close_ok(payload) 本轮可否自动收尾。新增同机制
    类别只加一行登记＋ROW_CATEGORIES，不复制落行逻辑。"""
    def stale_entity_build(f, now):
        ref = f["ref"]
        kind = f.get("entity_kind") or "issue"
        title = (f.get("entity_title") or "")[:40]
        ids = f.get("stale_row_ids") or []
        since = f.get("since") or ""
        return (ref,
                teamlib.with_advance_duty(
                    f"[久未更新归因] {ref}"
                    f"（{'PR' if kind == 'pr' else '单'}）非阻塞，"
                    f"逐可行动行 max(单据最后更新,解锁/实质板面活动) 取最早段静默超 {teamlib.stale_threshold_label()}"
                    f"（起算 epoch {since}，静默可行动行 "
                    f"{'、'.join('#' + str(i) for i in ids) or '无'}；"
                    f"board_activity_at={f.get('board_activity_at') or '无'} 为各行活动最大值、仅披露不作判据）"
                    + (f"「{title}」" if title else "")
                    + "：请认领归因＋修工具（不是催办）。"
                      + stuckloop.ATTRIBUTION_DUTY),
                "归因登记 gap_category 并修工具走池审", "ops#803",
                {"stale_entity": "1", "stale_ref": ref, "stale_kind": kind,
                 "since": since, "stale_row_ids": ",".join(str(i) for i in ids),
                 "entity_updated_at": f.get("entity_updated_at") or "",
                 "board_activity_at": f.get("board_activity_at") or "",
                 "attribution": "1", "hit_count": "1",
                 "stale_signature": stuckloop.stale_signature(f),
                 "last_detected_at": now, "detected_at": now})

    def closed_issue_build(f, now):
        ref = f["ref"]
        ids = f.get("row_ids") or []
        title = (f.get("entity_title") or "")[:40]
        return (ref,
                teamlib.with_advance_duty(
                    f"[关单收尾] {ref} 已 closed 但名下仍有 "
                    f"{len(ids)} 行 open"
                    f"（{'、'.join('#' + str(i) for i in ids)}）"
                    + (f"「{title}」" if title else "")
                    + "：请认领逐行判 done/cancel（活已完/"
                      "已转手落新行改指/作废 cancel），并回帖"
                      "关单单据写明每行去向；确需续办重开单或"
                      "落新单改指，不许留 open 行挂已关单"
                      "（ops#537）"),
                "逐行判 done/cancel 并回帖关单单据（ops#537）", "ops#537",
                {"closed_issue": "1", "closed_ref": ref,
                 "open_row_ids": ",".join(str(i) for i in ids),
                 "detected_at": now})

    def stale_row_build(f, now):
        rid = f["row_id"]
        ref = f.get("ref") or "ops#537"
        return (ref,
                teamlib.with_advance_duty(
                    f"[行级久未动归因] 板行 #{rid}"
                    f"（owner {f.get('owner') or '?'}"
                    + (f"，{f['ref']}" if f.get("ref") else "")
                    + f"）ready 无未满足前置但超 {teamlib.stale_threshold_label()}未动："
                      "请认领归因＋修工具（不是催办：确在等前置"
                      "须归因依赖表达缺口并 gate 写明等谁、到期"
                      "动作）。" + stuckloop.ATTRIBUTION_DUTY),
                "归因登记 gap_category 并修工具走池审", "ops#803",
                {"stale_row": "1", "stale_row_id": rid,
                 "stale_owner": f.get("owner") or "", "since": f.get("since") or "",
                 "attribution": "1", "stale_signature": stuckloop.stale_signature(f),
                 "attribution_depth": "1" if f.get("attribution_row") else "0",
                 "hit_count": "1", "last_detected_at": now, "detected_at": now})

    def held_only_build(f, now):
        ref = f["ref"]
        ids = f.get("row_ids") or []
        title = (f.get("entity_title") or "")[:40]
        return (ref,
                teamlib.with_advance_duty(
                    f"[held 滞留检查] {ref} 实质行已有终结、"
                    f"剩余活行 {'、'.join('#' + str(i) for i in ids)} "
                    f"全为 /hold 暂停超 {teamlib.stale_threshold_label()}、单仍 open"
                    + (f"「{title}」" if title else "")
                    + "：请认领核关闭条件与关联 PR 合入证据，"
                      "证据齐即关单并收尾 held 行（复测独立"
                      "成行/成单、坏了走事故落单重开，关单"
                      "不许挂未来时间窗）；确等事件就 gate 挂 "
                      "blocked_by 写明等谁与到期动作并 /ready "
                      "解除 hold；禁止续 /hold 无限挂起"
                      "（ops#571）"),
                "证据齐关单收尾 held 行，或事件依赖 gate（ops#571）", "ops#571",
                {"held_only": "1", "held_ref": ref,
                 "held_row_ids": ",".join(str(i) for i in ids),
                 "hold_since": f.get("hold_since") or "",
                 "detected_at": now})

    def progress_stalled_build(f, now):
        rid = f["row_id"]
        ref = f.get("ref") or "ops#594"
        return (ref,
                teamlib.with_advance_duty(
                    f"[进度停滞检查] 板行 #{rid}"
                    f"（owner {f.get('owner') or '?'}"
                    + (f"，{f['ref']}" if f.get("ref") else "")
                    + "）长任务超 30 分钟无进度上报"
                    + (f"（最后进度 epoch {f['progress_at']}、"
                       f"阶段「{f['progress_stage']}」、已完成 "
                       f"{f['progress_done']}）"
                       if f.get("progress_at") else "")
                    + "：请认领核子 agent/长跑存活，活着由 "
                      "owner team progress 上报进度续心跳；"
                      "已死或超时先看租约判读：stale 后 claim --takeover 接管，派单保护期内催 owner progress/落指名行（ops#969）"
                      "收口；禁止只刷 updated 销账（ops#594）"),
                "核长任务存活并续进度心跳或接续/接管（ops#594）", "ops#594",
                {"progress_stalled": "1",
                 "progress_row_id": rid,
                 "progress_owner": f.get("owner") or "",
                 "progress_at": f.get("progress_at") or "",
                 "detected_at": now})

    return {
        "stale_entity": {"attribution": True,
            "prefix": teamlib.STALE_ENTITY_SRC_PREFIX,
            "key": lambda f: f.get("ref"),
            "build": stale_entity_build,
            "close_reason": "entity_updated",
            "close_ok": _gh_side_close_ok},
        "closed_issue_open_rows": {
            "prefix": teamlib.CLOSED_ISSUE_SRC_PREFIX,
            "key": lambda f: f.get("ref"),
            "build": closed_issue_build,
            "close_reason": "closed_rows_resolved",
            "close_ok": _closed_issue_close_ok},
        "stale_unblocked": {"attribution": True,
            "prefix": teamlib.STALE_ROW_SRC_PREFIX,
            "key": lambda f: (str(f["row_id"])
                              if f.get("row_id") is not None
                              else None),
            "build": stale_row_build,
            # 行级板侧判据：xrepo 读失败不影响消解判定，
            # 只 payload error（无 findings 可信面）不收尾。
            "close_reason": "stale_row_resolved",
            "close_ok": lambda payload: not payload.get("error")},
        "held_only_issue": {
            "prefix": teamlib.HELD_ONLY_SRC_PREFIX,
            "key": lambda f: f.get("ref"),
            "build": held_only_build,
            "close_reason": "held_only_resolved",
            # 检出证据含 xrepo open 列表：读失败轮不收尾
            # （同 stale_entity 门）。
            "close_ok": _gh_side_close_ok},
        "progress_stalled": {
            "prefix": teamlib.PROGRESS_STALLED_SRC_PREFIX,
            "key": lambda f: (str(f["row_id"])
                              if f.get("row_id") is not None
                              else None),
            "build": progress_stalled_build,
            # 行级板侧判据：同 stale_unblocked，只 payload
            # error 轮不收尾。
            "close_reason": "progress_resumed", "close_ok": lambda payload: not payload.get("error")},
    }


def apply_finding_rows(board_dir, archive_rows, payload, now,
                       category):
    """一类 finding 按对象/行落 pool 检查行（幂等，ops#499/
    ops#537 同机制）。返回动作 dict 列表 [{action:
    added/exists/closed/id_taken, ref, row_id}]（ref 为幂等键：
    单/PR 类是 ref，行级类是行号字符串）。同键已有活检查行
    （src 前缀＋键）不重落；本轮无 finding 的 ready 检查行
    自动 done（对象已消解），doing 不抢；close_ok 不过轮
    不收尾（读不到不当已消解），落行照常（已检出证据在手）。
    """
    spec = _finding_row_specs()[category]
    prefix = spec["prefix"]
    findings, aggregated_keys = poolqueue.split_findings(payload, category, spec["key"])
    rows = teamlib.load_board_dir(board_dir)
    arch = {r["id"] for r in archive_rows or ()}
    live_checks = {}
    for r in rows:
        src = r.get("src") or ""
        if src.startswith(prefix) and r["state"] != "done":
            live_checks.setdefault(src[len(prefix):], r)
    # 结论指纹销账（ops#592）：同对象已核销行指纹未变不重落，
    # 变了落新行并回明变化项。指纹输入定版：类别＋对象键＋
    # ref＋关联行号集＋entity_updated_at（detected_at 不入集）。
    verified = _latest_verified_done(rows, archive_rows, {prefix + spec["key"](f) for f in findings})
    actions = []
    seen_keys, merged_host_ids = set(), set()
    for f in findings:
        key = spec["key"](f)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        handled = stuckloop.attribution_handle(board_dir, rows, live_checks, key, f, now, merged_host_ids, archive_rows) if spec.get("attribution") else ({"action": "exists", "ref": key, "row_id": live_checks[key]["id"]} if key in live_checks else None)
        if handled:
            actions.append(handled)
            continue
        ref, title, nxt, wo, meta = spec["build"](f, now)
        fp_inputs = {"category": category, "key": key, "ref": f.get("ref") or "",
                     "row_ids": f.get("row_ids") or [],
                     "entity_updated_at": f.get("entity_updated_at") or ""}
        # stale_entity 静默段以板面活动分段（ops#650 板行 4698）：活动后
        # 新一段与活动前已核销段指纹须不同；无活动不入集，存量指纹不变。
        if f.get("board_activity_at"): fp_inputs["board_activity_at"] = f["board_activity_at"]
        fp, canon = teamlib.conclusion_fingerprint(f"patrol-{category}", fp_inputs)
        prev = verified.get(prefix + key)
        prev_meta = teamlib.parse_meta((prev or {}).get("meta") or "")
        # 已归因行 done 后同段再命中是复发不抑制（出处见 rules.registry）
        if prev is not None and prev_meta.get("fp") == fp and not (spec.get("attribution") and prev_meta.get("gap_category")):
            actions.append({"action": "suppressed_fp", "ref": key,
                            "row_id": prev["id"], "fp": fp})
            continue
        meta = dict(meta, fp=fp)
        if prev is not None and prev_meta.get("fp"):
            meta["fp_prev"] = prev_meta["fp"]
            try:
                old_inputs = json.loads(
                    prev_meta.get("fp_inputs") or "{}")
            except ValueError:
                old_inputs = {}
            changed = teamlib.fingerprint_changed_keys(
                old_inputs, canon) if old_inputs else []
            if changed:
                meta["fp_changed"] = ",".join(changed)
                nxt += (f"；结论指纹已变（上次核销行 #{prev['id']}），"
                        f"变化项：{'、'.join(changed)}")
        if spec.get("attribution"):
            meta, nxt = stuckloop.apply_recurrence(rows, archive_rows, prev, meta, nxt)
        blob = json.dumps(canon, ensure_ascii=False, sort_keys=True)
        if len(blob) <= 1200:
            meta["fp_inputs"] = blob
        if spec.get("kind", "check") == "check":
            nxt += "；" + stuckloop.CHECKER_NORM
        row = {"id": teamlib.next_row_id(rows, arch), "owner": "pool",
               "state": "ready", "blocked_by": [], "lease_until": 0,
               "gen": 1, "ref": ref, "title": title, "updated": now,
               "kind": spec.get("kind", "check"), "src": prefix + key,
               "holder": "", "meta": teamlib.fmt_meta(meta),
               "due": now + spec["due_sec"] if spec.get("due_sec") else 0,
               "branch": "", "next": nxt, "wo": wo}
        teamlib.with_origin_meta(row, now)  # 落行带入
        os.makedirs(board_dir, exist_ok=True)
        path = os.path.join(board_dir, f"{row['id']}.tsv")
        if os.path.exists(path):
            actions.append({"action": "id_taken", "ref": key,
                            "row_id": row["id"]})
            continue
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(teamlib.dump_row(row))
        rows.append(row)
        live_checks[key] = row
        actions.append({"action": "added", "ref": key, "row_id": row["id"]})
    if spec["close_ok"](payload):
        for key, r in sorted(live_checks.items()):
            if key in aggregated_keys:
                act = poolqueue.close_stock(board_dir, r, key, now)
                if act: actions.append(act)
                continue
            if key in seen_keys or r["state"] != "ready":
                continue  # 仍未消解，或 doing 已被认领者接手
            if spec.get("attribution"):
                act = poolqueue.close_resolved_stock(board_dir, payload, r, key, now, rows, archive_rows) if category == "stale_unblocked" else None
                if act: actions.append(act)
                elif act is None and stuckloop.annotate_resolved(board_dir, r, now, merged_host_ids):
                    actions.append({"action": "resolved_annotated", "ref": key, "row_id": r["id"]})
                continue
            r["state"] = "done"
            r["gen"] = int(r.get("gen") or 1) + 1
            r["updated"] = now
            r["lease_until"] = 0
            meta = teamlib.parse_meta(r.get("meta") or "")
            meta["patrol_closed"] = spec["close_reason"]
            r["meta"] = teamlib.fmt_meta(meta)
            path = os.path.join(board_dir, f"{r['id']}.tsv")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(teamlib.dump_row(r))
            actions.append({"action": "closed", "ref": key,
                            "row_id": r["id"]})
    return actions


def apply_stale_entity_rows(board_dir, archive_rows, payload, now):
    """stale_entity 按对象落 pool 检查行（ops#499，机制见
    apply_finding_rows）。"""
    return apply_finding_rows(board_dir, archive_rows, payload, now,
                              "stale_entity")


def apply_closed_issue_rows(board_dir, archive_rows, payload, now):
    """closed_issue_open_rows 按单落 pool 收尾行（ops#537）。"""
    return apply_finding_rows(board_dir, archive_rows, payload, now,
                              "closed_issue_open_rows")


def cleanup_zombie_issue_rows(board_dir, now):
    """存量 zombie 收尾行清理（ops#559）：落行机制已停用删除，
    板行全终结单改文员直关；存量未认领（ready）的
    patrol-zombie-issue 行自动 done（义务已由直关通道承接，
    留板只会变无人消费的僵尸行），doing 已被认领者接手不抢。
    返回动作 dict 列表 [{action: closed, ref, row_id}]。"""
    actions = []
    for r in teamlib.load_board_dir(board_dir):
        src = r.get("src") or ""
        if not src.startswith(teamlib.ZOMBIE_ISSUE_SRC_PREFIX) \
                or r["state"] != "ready":
            continue
        r["state"] = "done"
        r["gen"] = int(r.get("gen") or 1) + 1
        r["updated"] = now
        r["lease_until"] = 0
        meta = teamlib.parse_meta(r.get("meta") or "")
        meta["patrol_closed"] = "zombie_direct_close"
        r["meta"] = teamlib.fmt_meta(meta)
        path = os.path.join(board_dir, f"{r['id']}.tsv")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(teamlib.dump_row(r))
        actions.append({"action": "closed",
                        "ref": src[len(teamlib.ZOMBIE_ISSUE_SRC_PREFIX):],
                        "row_id": r["id"]})
    return actions


def apply_stale_row_rows(board_dir, archive_rows, payload, now):
    """stale_unblocked 按行落 pool 检查行（ops#537）。"""
    return apply_finding_rows(board_dir, archive_rows, payload, now,
                              "stale_unblocked")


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


def rate_limit_core(env=None):
    """读 CLERK_GH_TOKEN 的 /rate_limit core 段，返回
    {used, remaining, reset} 或 None（令牌缺失/读失败）。
    /rate_limit 本身不计 core 额度；令牌不打印不落文件。
    REST 走传输层单点 transport.call_root（ops#609 R1，
    原自拼 urllib 直调删除），凭据明示 bearer、账本 auth_label
    明示 clerk-pat——调用入同一账本，增量与实际一致。
    耗时明示（首审建议）：call_root 为 GET 读重试形态，网络层
    失败至多 3 次尝试×30s timeout（旧直调单次 30s），最坏
    约 90s+退避；巡查前后各读一次，网络全断时本项最坏约
    3 分钟，不静默拖长——失败回 None 记 unknown 不编造。"""
    env = os.environ if env is None else env
    token = env.get("CLERK_GH_TOKEN") or ""
    if not token:
        return None
    try:
        status, data = transport.call_root(
            "GET", "rate_limit", timeout=30,
            auth=f"bearer:{token}", auth_label="clerk-pat")
        if status != 200 or not isinstance(data, dict):
            return None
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


def detect_whole_skip(root, now, fetch_archive=False):
    """读 stamps 历史并检出整跳。返回 (detections, summary)。

    读不到时 detections 为空、summary.error 披露——不当干净、
    不假报检出（板行 3294）。"""
    return wholeskip.detect_summary(root, now, fetch_archive)
materialize_board, commit_board = boardio.materialize_board, boardio.commit_board

def main(argv=None):
    ap = argparse.ArgumentParser(description="脚本巡查（ops#261 Phase 0）")
    ap.add_argument("--mode", choices=MODES, default=None, help="覆盖开关（缺省 script）")
    ap.add_argument("--commit-board", action="store_true",
                    help="只提交 board/ 触碰路径到 board 分支（workflow 提交步）")
    ap.add_argument("--emit-row", action="store_true",
                    help="非空落池异常行、转空自动收尾（Actions 用）")
    ap.add_argument("--root", default=_DIR, help="仓根（默认脚本所在目录）")
    ap.add_argument("--now", type=int, default=None, help="注入当前 epoch（测试用）")
    ap.add_argument("--out-dir", default=None,
                    help="本地预检把巡查产物写到该目录（缺省不落文件；"
                         "生产 --emit-row 发布 world 分支）")
    args = ap.parse_args(argv)
    if args.commit_board:
        return commit_board(args.root)
    now = args.now or int(time.time())
    try:
        mode = resolve_mode(args.mode)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return EXIT_BAD
    if mode == "off":
        print("巡查开关 off：不跑 stuck、不写收件箱、不落行。"); return EXIT_EMPTY
    transport.register_gm_leg(now=now)  # 零花费也 present
    rest_before = rate_limit_core()
    payload = run_stuck(os.path.join(args.root, "team"))
    rest = rest_delta(rest_before, rate_limit_core())
    wake, reasons = decide(payload)
    detections, ws_summary = detect_whole_skip(
        args.root, now, args.emit_row)
    inbox, files = build_inbox(
        payload, wake, reasons, now, rest=rest,
        whole_skip=ws_summary)
    if args.emit_row:
        try:
            _pub, note = publish_inbox(args.root, files, inbox)
        except store.WriteError as e:
            print(f"error: 巡查产物发布 world 失败：{e}；"
                  "本轮不落行，下轮重试", file=sys.stderr)
            return EXIT_BAD
    elif args.out_dir:
        changed = write_out_dir(args.out_dir, files)
        note = f"产物{'已更新' if changed else '未变'} {args.out_dir}/patrol.md"
    else:
        note = "本地未落文件（--out-dir 指定目录查看）"
    print(f"巡查 {'非空' if wake else '空'}："
          f"{'；'.join(reasons) if reasons else '无卡住项'}"
          f"（{note}）")
    print("patrol_rest delta=%s used_before=%s used_after=%s "
          "remaining_after=%s unknown=%s" % (
              rest.get("delta"), rest.get("used_before"),
              rest.get("used_after"), rest.get("remaining_after"),
              rest.get("unknown") or ""))
    ws_actions = []
    row_actions = {cat: [] for cat in ROW_CATEGORIES}
    if args.emit_row:
        archive_rows = teamlib.load_archive_rows(
            args.root, fetch=True)
        try:
            materialize_board(args.root, archive_rows)
        except RuntimeError as e:  # unknown fail-closed 不落行
            print(f"error: {e}，本轮不落行下轮重试", file=sys.stderr)
            return EXIT_BAD
        act = apply_board(os.path.join(args.root, "board"),
                          archive_rows,
                          aggregate_wake(payload), inbox["hash"], now,
                          inputs=findings_inputs(payload, ws_summary))
        print(f"巡查行动作：{act}")
        for cat in ROW_CATEGORIES:
            row_actions[cat] = apply_finding_rows(
                os.path.join(args.root, "board"),
                archive_rows,
                payload, now, cat)
            if row_actions[cat]:
                print(f"{cat} 检查行动作：{row_actions[cat]}")
        print(f"pool 队列聚合行动作：{poolqueue.apply_row(os.path.join(args.root, 'board'), archive_rows, payload, now, _latest_verified_done)}")
        esc = stuckloop.derive_merged_review_escape(os.path.join(args.root, "board"), (payload.get("disclosures") or {}).get("merged_review_escape_candidates"), now)
        if esc: print(f"审查行合入 escape 提议派生：{esc}")
        zombie_cleanup = cleanup_zombie_issue_rows(
            os.path.join(args.root, "board"), now)
        if zombie_cleanup:
            print(f"存量 zombie 收尾行清理：{zombie_cleanup}")
        if detections:
            ws_actions = wholeskip.apply_rows(
                os.path.join(args.root, "board"),
                archive_rows,
                detections, now)
            print(f"整跳行动作：{ws_actions}")
    for cat, label in (("stale_entity", "patrol_stale_entity"),
                       ("closed_issue_open_rows",
                        "patrol_closed_issue"),
                       ("stale_unblocked", "patrol_stale_row"),
                       ("held_only_issue", "patrol_held_only"),
                       ("progress_stalled", "patrol_progress_stalled")):
        acts = row_actions[cat]
        print("%s added=%s exists=%s closed=%s refs=%s" % (
            label,
            sum(1 for a in acts if a["action"] == "added"),
            sum(1 for a in acts if a["action"] == "exists"),
            sum(1 for a in acts if a["action"] == "closed"),
            ",".join(a["ref"] for a in acts
                     if a["action"] == "added") or "-"))
    ws_members = ws_summary.get("members") or {}
    print("patrol_wholeskip members=%s counts=%s rows=%s error=%s" % (
        ",".join(sorted(detections)) or "-",
        ",".join(f"{m}:{ws_members.get(m, {}).get('count_24h', len(h))}"
                 f"/{len(h)}" for m, h in
                 sorted(detections.items())) or "-",
        ",".join(f"{a['member']}:{a['action']}"
                 + (f"#{a['row_id']}" if a.get("row_id") else "")
                 for a in ws_actions) or "-",
        ws_summary.get("error") or ""))
    # 已核销组不再唤醒：未核销达阈值才算整跳头条。
    ws_wake = any(v.get("count_24h", 0) >=
                  (ws_summary.get("threshold") or 3)
                  for v in ws_members.values())
    return EXIT_WAKE if (wake or ws_wake) else EXIT_EMPTY


if __name__ == "__main__":
    sys.exit(main())
