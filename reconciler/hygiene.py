#!/usr/bin/env python3
"""reconciler 租约/清理类（ops#653 ③）：老化/静默/归档/租约过期/转交清理，电平触发全量对账。"""

import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "clerk"))
import teamlib  # noqa: E402
from rules.predicates import (  # noqa: E402 判据单点
    jst, _members, _epoch, parse_ask_row, SCAN_CYCLE_SEC, _silence_ask_row, _silence_esc_row, SILENCE_REF, _silence_threshold, TRANSFER_DIR, TRANSFER_TTL_SEC, TRANSFER_KEEP, parse_transfer_name,
)
from .common import (  # noqa: E402
    needs_human, noop,
)



def reconcile_aging(rows, now, stamps=None):
    """老化（收敛稿 §5 第 3 步）：/ask 到期默认生效翻转；
    到期无默认则只置 due_alerted 标记并留行内提示，不自动生效。"""
    actions = []
    for r in sorted(rows, key=lambda r: r["id"]):
        if r["state"] == "done":
            continue
        a = parse_ask_row(r)
        if a is not None:
            if a["defaulted"]:
                continue
            if a["deadline"] and now >= a["deadline"]:
                if a["default"]:
                    veto_until = a["deadline"] + 24 * 3600
                    draft = (f"@{r['owner']} 行 #{r['id']} 的请求已到期未复，默认生效：{a['default']}"
                             f"（原期限至 {jst(a['deadline'])}；bai0 24 小时否决窗至 {jst(veto_until)}）。")
                    meta_r = teamlib.parse_meta(r.get("meta", ""))
                    meta_r["defaulted"] = "1"
                    upd = {"meta": teamlib.fmt_meta(meta_r)}
                    suffix = ""
                    if a["src"] in _members(rows, stamps) and a["src"] != r["owner"]:
                        upd["owner"] = a["src"]  # 到期默认生效：行转请求人（P1-6）
                        suffix = f"，行转请求人 {a['src']}"
                    actions.append({
                        "kind": "ask-defaulted",
                        "text": (f"行 #{r['id']} /ask 到期翻转：默认「{a['default']}」生效"
                                 f"（owner={r['owner']}，期限 {jst(a['deadline'])} 已过，"
                                 f"bai0 否决窗至 {jst(veto_until)}）{suffix}"),
                        "writes": 1, "draft": draft,
                        "update": {"id": r["id"], "set": upd}})
                    actions.append({
                        "kind": "veto-row",
                        "text": (f"建 24 小时否决行给 bai0：行 #{r['id']} 默认生效"
                                 f"（否决窗至 {jst(veto_until)}，src=ask-{r['id']} 幂等）"),
                        "writes": 1, "draft": None,
                        "row": {"owner": "bai0", "state": "ready",
                                "ref": r["ref"], "kind": "veto",
                                "src": f"ask-{r['id']}",
                                "due": str(veto_until),
                                "title": f"[否决窗] 行 #{r['id']} 默认已生效：{a['default'][:40]}",
                                "meta": teamlib.fmt_meta({"ask_row": str(r["id"])})}})
                else:
                    meta_r = teamlib.parse_meta(r.get("meta", ""))
                    if meta_r.get("due_alerted") == "1":
                        continue
                    meta_r["due_alerted"] = "1"
                    actions.append({
                        "kind": "ask-due-alert",
                        "text": (f"行 #{r['id']} /ask 到期无默认：不翻转，升级告警"
                                 f"（owner={r['owner']}，期限 {jst(a['deadline'])} 已过）"),
                        "writes": 1,
                        "draft": (f"@by940528-sudo /ask 行 #{r['id']} 已到期且未写"
                                  f"默认值，文员不自动生效，请裁断：{a['request']}"),
                        "update": {"id": r["id"],
                                   "set": {"meta": teamlib.fmt_meta(meta_r)}}})
    return actions


def reconcile_silence(rows, now, stamps):
    """静默检出（收敛稿 §5 第 3 步＋外部评审 P1-1/P1-2/P1-4，ops#198）。

    阈值＝期望间隔＋15 分钟宽限（旧戳沿用 next_interval_min
    存量字段，新戳按身份常量：其余恒 15 -> 30 分钟，bai0 恒 45
    放宽 120 分钟；板行 3384 裁定）。戳龄超阈值
    即落问行给当事人走 /ask 升级链（两轮无应答升级落池行，涉事成员除外），不以
    名下有未阻塞活行为前提：无未完行、全行合法等待同样落行，文案
    注明行况——断戳本身即须有人处置，不等用户发现。戳整体缺失 =
    无从核实，本轮跳过只留注记。跨轮抑制：已问未满两轮不重复
    /ask、升级行已建未关闭不重复升级；判据走 kind/meta 列（旧行
    回退标题）。问行/升级行 src 按人分键（clerk-silence-<代号>／
    clerk-silence-esc-<代号>）：reconciler.apply 以 src+kind 判重，全队共用
    一键会把第二人的问行与本人的升级行当重复吞掉。"""
    if not stamps:
        return [noop("静默检出跳过：戳源数据整体缺失（stamps 为空），"
                     "无法核实成员新鲜度，本轮不点名、不建行")]
    live = [r for r in rows if r["state"] != "done"]
    actions = []
    for name in sorted(stamps, key=teamlib.member_sort_key):
        st = stamps[name]
        if st is None:
            continue
        age = now - st["epoch"]
        thr_sec, thr_src = _silence_threshold(st, name)
        if age <= thr_sec:
            continue
        mine = [r for r in live if r["owner"] == name]
        work = [r for r in mine if not r["blocked_by"]
                and not teamlib.is_silence_row(r)]
        if work:
            row_state = ("有未阻塞行 " + "、".join(f"#{r['id']}" for r in work)
                         + " 在办")
        elif mine:
            row_state = "名下行全在合法等待"
        else:
            row_state = "名下无未完行"
        ref = (work[0]["ref"] if work
               else mine[0]["ref"] if mine else SILENCE_REF)
        ask = _silence_ask_row(mine)
        if ask is not None:
            asked_at = _epoch(ask["updated"])
            if now - asked_at >= 2 * SCAN_CYCLE_SEC:
                esc = _silence_esc_row(live, name)
                if esc is not None:
                    actions.append(noop(
                        f"L1 静默已升级：{name} 的升级行 #{esc['id']} 已建"
                        f"（{jst(_epoch(esc['updated']))}）且未关闭，跨轮抑制"
                        f"不重复升级；池内认领者处置前文员不再动作"))
                    continue
                actions.append({
                    "kind": "silence-escalate",
                    "text": (f"L1 升级：{name} 静默 {age // 60} 分钟（{thr_src}），"
                             f"文员 /ask 已两轮（>=60 分钟）无应答 -> 升级行进池"
                             f"（涉事成员 {name} 除外，有量者认领处置）；行况：{row_state}；"
                             f"升级行标题须含「静默升级 {name}」"
                             f"（跨轮去重键：未关闭的同键升级行在板则不再升级）"),
                    "writes": 1,
                    "draft": (f"@by940528-sudo 静默升级：{name} 静默超 {age // 60} 分钟"
                              f"且两轮未应答，已升级落池行；行况：{row_state}。"),
                    "row": {"owner": "pool", "state": "ready",
                            "ref": ref, "kind": "silence",
                            "src": f"clerk-silence-esc-{name}",
                            "title": f"[静默升级] {name} 静默两轮无应答，请池内认领者判读／改派（涉事 {name} 除外）",
                            "meta": teamlib.fmt_meta({"member": name, "esc": "1",
                                                              "exclude": name})}})
                continue
            actions.append(noop(
                f"L1 静默等待：{name} 已于 {jst(asked_at)} 被 /ask（行 #{ask['id']}），"
                f"未满两轮（已问 {(now - asked_at) // 60} 分钟 <60 分钟），"
                f"本轮不重复 /ask；下轮判读 {jst(asked_at + 2 * SCAN_CYCLE_SEC)}"
                f"（届时仍无应答则升级）"))
            continue
        actions.append({
            "kind": "silence-ask",
            "text": (f"L1 静默检出：{name} 戳龄 {age // 60} 分钟（>{thr_src}），"
                     f"{row_state} -> 文员 /ask 本人确认，两轮无应答升级"),
            "writes": 1,
            "draft": (f"@{name} 文员静默检出：你的戳已 {age // 60} 分钟未更新"
                      f"（{thr_src}），{row_state}。请回岗落戳；退避/限流只停从 pool "
                      f"认领新活，不得停跑 team next 落戳，已分配活照常推进。"),
            "row": {"owner": name, "state": "ready", "ref": ref,
                    "kind": "silence", "src": f"clerk-silence-{name}",
                    "title": f"[问] 静默确认：{name} 请回岗落戳",
                    "meta": teamlib.fmt_meta({"member": name})}})
    return actions


def reconcile_archive(rows, now):
    """done 即归档（by940528-sudo/muse-ops#526，板行 3720）：全部
    done 行本轮移 board-archive/，无 24h 门、无攒批等待；候选判据
    单点 teamlib.archive_candidates，执行层整批一次 tree/commit
    并入文员当轮提交。"""
    return [{"kind": "archive-row",
             "text": f"归档行 #{r['id']}（done 即归档，移 board-archive/）",
             "writes": 1, "draft": None, "archive": r["id"]}
            for r in teamlib.archive_candidates(rows)]


def reconcile_lease_expired(rows, now, branch_pushed=None, stale_auto=None):
    """doing 租约判读回收（by940528-sudo/muse-ops#309，判据正本
    teamlib.lease_verdict）：分支推送续期中不回收；双条件 stale
    送回 pool（meta returned_from/stale_lease 留痕）；分支事实
    unknown 只回 ready owner 不变、不送池。stale_auto 缺省读
    判读 teamlib.stale_lease_auto_resolve（定版默认开）。"""
    if stale_auto is None:
        stale_auto = teamlib.stale_lease_auto_from_env("CLERK", now)
    branch_pushed = branch_pushed or {}
    out = []
    for r in rows:
        if r["state"] != "doing":
            continue
        # /hold 暂停、租约未到期、派单保护、推送续期一律由
        # teamlib.lease_verdict 单点判读（ops#611 R3：删动作侧
        # held/lease 预筛复判，预筛与判据等价但两处维护必漂移；
        # 分支事实是 dict 查表无 IO 成本，不需预筛省调用）。
        branch = r.get("branch") or ""
        pushed = branch_pushed.get(branch) if branch else None
        verdict = teamlib.lease_verdict(
            r, now, branch_pushed_at=pushed,
            branch_fact_known=bool(pushed))
        if not verdict["stale"] and not verdict["unknown"]:
            continue  # 推送续期/派单保护：零写保行
        meta = teamlib.parse_meta(r.get("meta") or "")
        meta.pop("dispatched", None)
        gen = int(r["gen"] or 0) + 1
        if verdict["stale"] and stale_auto:
            meta.update({"returned_from": r["owner"],
                         "returned_at": str(now),
                         "stale_lease": "returned"})
            out.append({"kind": "stale-lease-return",
                        "text": f"行 #{r['id']} stale-lease（租约过期且分支无新推送）→ 送回 pool（原 owner {r['owner']}，gen {r['gen']}→{gen}，meta returned_from 留痕）",
                        "writes": 1, "draft": None,
                        "update": {"id": r["id"],
                                   "set": {"owner": "pool",
                                           "state": "ready",
                                           "lease_until": 0,
                                           "holder": "", "gen": gen,
                                           "meta": teamlib.fmt_meta(meta)}}})
        else:
            why = ("自动送池被注入判读关闭"
                   if verdict["stale"]
                   else "分支事实 unknown 不送池")
            out.append({"kind": "lease-expired",
                        "text": f"行 #{r['id']} doing 租约过期 → ready（owner {r['owner']} 不变，gen {r['gen']}→{gen}；{why}）",
                        "writes": 1, "draft": None,
                        "update": {"id": r["id"],
                                   "set": {"state": "ready",
                                           "lease_until": 0,
                                           "holder": "", "gen": gen,
                                           "meta": teamlib.fmt_meta(meta)}}})
    return out


def reconcile_transfer_cleanup(files, now):
    """transfer/ 过期清理（ops#87）：files 为 [{name, sha}] 或文件名列表，
    None 表示清单未取到（计划层跳过并出声，不当空目录；入口层
    main() 在 transfer_files 为 None 时回退读本地 transfer/ 目录
    清单、删除 sha 由 tree 快照补，故 gh 清单取失败实际走本地回退
    而非跳过——本地 checkout 即仓内现状，sha 校验兜底）。过期（放置时刻
    +48h <= now）-> transfer-expired 删除动作（reconciler.apply 走 Contents API
    DELETE 带 sha，提交信息留痕）；README 与未过期不动；命名不合规或
    时间戳在未来 1 小时以上 -> 不删、needs-human 真建行请处置
    （ops#94：带 row 载荷投递，owner 取可解析的放置者、解析不出
    落 pool，src 带文件名去重，同文件未 done 行在板不重建；无对应
    单据 ref 为空，与 emit 非法 owner 行同口径），直到放文件的人
    改名或自删后关行。"""
    if files is None:
        return [noop("transfer 清理跳过：暂存区文件清单未取到"
                     "（transfer_files 缺失），本轮不判过期")]
    actions = []
    for f in files:
        name = f.get("name") if isinstance(f, dict) else f
        sha = f.get("sha") if isinstance(f, dict) else None
        if not name or name in TRANSFER_KEEP:
            continue
        info = parse_transfer_name(name)
        if info is None or info["placed"] > now + 3600:
            why = ("命名不合规" if info is None
                   else f"时间戳 {jst(info['placed'])} 在未来")
            actions.append(needs_human(
                f"transfer/{name} {why}，文员不删；"
                f"请放文件的人按 transfer/README.md 命名改名或自删",
                f"transfer/{name} {why}，文员不会自动清理。"
                f"合规命名：<from>-to-<to>-<YYYYMMDDHHMM JST>"
                f"-<slug>.<ext>，48 小时过期即删。"
                f"改名或自删后关本行。",
                info["from"] if info else "pool", "",
                f"needs-human:transfer:"
                f"{'future' if info else 'badname'}:{name}",
                title=f"[问] transfer/{name} {why}，请改名或自删"))
            continue
        expires = info["placed"] + TRANSFER_TTL_SEC
        if now >= expires:
            actions.append({
                "kind": "transfer-expired",
                "text": (f"清 transfer/{name}（{info['from']}->{info['to']}，"
                         f"放置 {jst(info['placed'])}，48 小时已过期于 "
                         f"{jst(expires)}，过期即删不留档）"),
                "writes": 1, "draft": None,
                "delete_file": {"path": f"{TRANSFER_DIR}/{name}",
                                "sha": sha}})
    return actions
