#!/usr/bin/env python3
"""boardactivity — 实质板面活动判据单点（判据层，ops#650 板行 4698）。

stale_entity/stale_unblocked 静默起算与解除阻塞落痕同住一处：判据
substantive_activity_at 只认机读落痕时刻（created_at、unblocked_at、
returned_at/ready_at 与 doing 行的 claimed_at/dispatched/progress_at），落痕侧 stamp_unblocked/
gate_unblocked 写 unblocked_at，两侧口径不许分家。原住 teamlib，
因 teamlib 灰名单只许缩（mech-gates）移出成小模块；teamlib 的
行解析/终结判据仍为单点，本模块只组合不复刻。
"""
import re

import teamlib
from rules.policy import (BLOCKER_IDLE_BAI0_RELAY_SEC,
                          PATROL_COOLDOWN_SEC)


def _meta_epoch(meta, key):
    v = str((meta or {}).get(key) or "").strip()
    return int(v) if v.isdigit() else 0


# bai0 用户面标记（出处见 rules.registry）：relay/user-action/
# human-confirm 三类行等用户本人动作或回答，池认领者不能代替
# 转达或作答；self-channel/user-direct/milestone 不在此列，
# 照常按静默阈值检出。
BAI0_USER_FACING_REASONS = frozenset(
    ("relay", "user-action", "human-confirm"))


def bai0_user_facing_pending(r, now, since=None):
    """bai0 用户面 ready 行是否仍在 relay-pending 窗内：meta
    bai0_reason 为用户面三类且静默段未超既有 24h relay 窗
    （BLOCKER_IDLE_BAI0_RELAY_SEC，与 blocker_idle 同窗不新设
    阈值，出处见 rules.registry）时 True。stale_unblocked 与
    stale_entity 双面共用本判据：行级抑制而单级再报只繁殖
    归因行（与额度硬耗尽抑制同理）；超窗返回 False 照常
    检出，防无限掩盖。since 缺省取行 updated。"""
    if r.get("owner") != "bai0" or r.get("state") != "ready":
        return False
    reason = teamlib.parse_meta(
        r.get("meta") or "").get("bai0_reason") or ""
    if reason not in BAI0_USER_FACING_REASONS:
        return False
    base = since if since else (r.get("updated") or 0)
    return bool(base) and base <= now and \
        now - base <= BLOCKER_IDLE_BAI0_RELAY_SEC


CAPABILITY_SLUG_RE = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")


def valid_capability_slug(value):
    """单个能力 slug 形态单点：小写 slug 才合法，坏值不冒充机读标记（出处见 rules.registry）。"""
    v = value.strip() if isinstance(value, str) else ""
    return bool(CAPABILITY_SLUG_RE.fullmatch(v))


def parse_capability_value(value):
    """meta capability 值严格解析单点：逗号分隔 slug 清单（多 slug＝同一认领者须全持，AND）-> 去重排序元组；任一分量非法/为空整值作废，不部分认读（出处见 rules.registry）。"""
    parts = [p.strip() for p in str(value or "").split(",")]
    if any(not valid_capability_slug(p) for p in parts):
        return ()
    return tuple(sorted(set(parts)))


def valid_capability_value(value):
    """meta capability 整值合法性（入口校验单点）。"""
    return bool(parse_capability_value(value))


def capability_confirmed_slugs(r):
    """行 meta capability 合法 slug 元组（confirmed），无/坏值空元组；不认 suspected 标题启发。"""
    meta = teamlib.parse_meta((r or {}).get("meta") or "")
    return parse_capability_value(meta.get("capability"))


def capability_confirmed_slug(r):
    """confirmed slug 规范逗号串（分组/指纹键），无/坏值空串。"""
    return ",".join(capability_confirmed_slugs(r))


def capability_gate_pending(r):
    """pool ready 行是否等能力持有侧：meta capability 为合法 slug 清单（confirmed）时 True。供 stale_entity 单级面认阻塞——同一静默段已在行级 capability_pending 单列面出声，单级再报只叠归因行。suspected 标题启发、具名 owner、非 ready、坏 slug 均不抑制（出处见 rules.registry）。"""
    if r.get("owner") != "pool" or r.get("state") != "ready":
        return False
    return bool(capability_confirmed_slug(r))


def capability_pending_candidate(r, now):
    """capability_pending 单列候选 slug 规范串（不合返回空串，出处见 rules.registry）：pool ready、无未满足前置由调用方以 stale 静默段同源确认，本判据只判行形态——合法 slug 清单、非广播/held、decide 裁决窗内不进单列。归因行与真缺陷（title_gate/dangling/全员 excluded）排除在 teamgraph 组装面（同 poolqueue 真卡死面口径），不在此复刻。"""
    if not capability_gate_pending(r):
        return ""
    if teamlib.is_broadcast(r) or teamlib.is_held(r):
        return ""
    if r.get("kind") == "decide" and (r.get("due") or 0) > now:
        return ""
    return capability_confirmed_slug(r)


# 能力限定认领标题声明（出处见 rules.registry）：标题明示仅限能力持有者认领而 meta capability 非合法 slug 清单时，行在机读面呈真可认领、capability_pending 无从路由。
_CAPABILITY_TITLE_RE = re.compile(
    r"を持つ者のみ|持つ者のみ|ログイン済み[^，。；]{0,24}のみ"
    r"|実機(?:を持つ|所有)者?のみ|只有[^，。；]{0,32}才能(?:认领|claim)"
    r"|仅限[^，。；]{0,32}(?:认领|claim)|能力持有者(?:のみ|才能|才可)")
_CAPABILITY_TITLE_QUOTED_RE = re.compile(
    r"「[^」\n]*」|『[^』\n]*』|“[^”\n]*”|`[^`\n]*`")


def capability_title_gate_errors(title, meta=""):
    """能力限定认领标题与机读 capability 不一致 -> 错误文案列表（空＝一致，出处见 rules.registry）。引号段描述性提及不触发；合法 slug 清单（多 slug 全持）放行，任一分量坏整值作废照报。"""
    text = _CAPABILITY_TITLE_QUOTED_RE.sub("", title or "")
    if not _CAPABILITY_TITLE_RE.search(text):
        return []
    meta_d = meta if isinstance(meta, dict) else teamlib.parse_meta(meta or "")
    if valid_capability_value(meta_d.get("capability")):
        return []
    return ["能力限定认领标题（仅限能力持有者 claim）须带机读 capability："
            "落行带 --capability <slug[,slug...]>（如 live-browser，多能力逗号清单全持），存量行用 team correct-meta <行号> capability <slug[,slug...]> --reason <链接> 补登；"
            "只有标题声明的行呈现为真可认领、capability_pending 无从路由到持有者（出处见 rules.registry）"]


def parse_capability_slugs(value):
    """戳 capability_slugs 自报值解析单点：逗号分隔 slug 清单（或可迭代）-> 去重排序的合法 slug 元组；坏值逐项丢弃、不冒充持有声明（出处见 rules.registry）。"""
    parts = value.split(",") if isinstance(value, str) \
        else list(value or ())
    return tuple(sorted({p.strip() for p in parts
                         if isinstance(p, str)
                         and valid_capability_slug(p.strip())}))


def capability_holders(slug, stamp_epochs, stamp_meta, now,
                       excluded=()):
    """机读能力持有者中当前可派者（出处见 rules.registry）：戳 capability_slugs 自报全含所需 slug（单值/逗号串/可迭代，多 slug AND：分持者拼不出一名认领者）、戳新鲜（TTL 内）、额度已知未 over/未硬耗尽、非 excluded。无机读持有证据返回空，不拿 assignable 冒充；bai0/pool 不算持有者。"""
    required = set(parse_capability_value(slug) if isinstance(
        slug, str) else parse_capability_slugs(slug))
    if not required:
        return []
    out = []
    for name in sorted(stamp_epochs or ()):
        if name in ("pool", "bai0") or name in (excluded or ()):
            continue
        meta = (stamp_meta or {}).get(name) or {}
        if not required <= set(parse_capability_slugs(
                meta.get("capability_slugs"))):
            continue
        ep = (stamp_epochs or {}).get(name) or 0
        if not ep or ep > now or now - ep > teamlib.stamp_ttl_sec(
                meta, now, member=name):
            continue
        qn = teamlib.quota_numbers(meta, now)
        if qn is None or qn[0] > qn[2] \
                or teamlib.quota_exhausted(meta, now):
            continue
        out.append(name)
    return out


def relay_gate_blockers(r, by_id, archived_ids, now):
    """doing 行是否全 gate 于 bai0 用户面 relay 行（出处见
    rules.registry）：state=doing、owner 非 pool/bai0、
    blocked_by 未解且全部未解 blocker 均为 bai0 行、meta
    bai0_reason 属用户面三类（BAI0_USER_FACING_REASONS
    单点）、blocker 静默未超 24h relay 窗
    （BLOCKER_IDLE_BAI0_RELAY_SEC，与 blocker_idle
    relay_pending 同窗）。满足返回未解 blocker 行清单，
    否则 None：混合 blocker、悬空/文本门控、blocker 超窗
    或改派非用户面均照报 owner_silent，不抑制。已解
    blocker（blocked_resolved 单点，含 superseded 链/
    cancel/归档）不计入未解集。"""
    if (r or {}).get("state") != "doing" \
            or r.get("owner") in (None, "", "pool", "bai0"):
        return None
    bb = r.get("blocked_by") or []
    if not bb:
        return None
    out = []
    for b in bb:
        if isinstance(b, int) and teamlib.blocked_resolved(
                [b], by_id or {}, archived_ids or ()):
            continue
        tgt = (by_id or {}).get(b) if isinstance(b, int) else None
        if tgt is None or tgt.get("owner") != "bai0":
            return None
        reason = teamlib.parse_meta(
            tgt.get("meta") or "").get("bai0_reason") or ""
        upd = tgt.get("updated") or 0
        if reason not in BAI0_USER_FACING_REASONS or not upd \
                or upd > now \
                or now - upd > BLOCKER_IDLE_BAI0_RELAY_SEC:
            return None
        out.append(tgt)
    return out or None


def capability_pending_resolution(candidates, prior_findings,
                                  rows, stamp_epochs, stamp_meta,
                                  now, ready_unclaimed_sec):
    """capability_pending 候选定性组装（出处见 rules.registry）：候选 (行, slug 规范串, 静默起算) 中同行有真缺陷（prior_findings 含 title_gate/dangling）或属真卡死面（holder/personal_owner/ref 损坏/kind 未登记/全员excluded，同 poolqueue 口径）者退回 report 清单由调用方照报 stale_unblocked；其余按 slug 规范串分组（多 slug 同组须同一持有者全持），静默超 24h 或全持持有者可派且行龄超 ready_unclaimed_sec 时整组合并一条 active finding，否则逐行单列 finding。返回(findings, 单列行号->slug, report 清单)。"""
    bad_ids = {f["row_id"] for f in prior_findings
               if f["category"] in ("title_gate_mismatch",
                                    "dangling_block")}
    members = {m for m in teamlib.derive_members(
        rows, (stamp_epochs or {}).keys())
        if m not in ("pool", "bai0")}
    groups, report = {}, []
    for r, slug, since in candidates:
        ref = r.get("ref") or ""
        if r["id"] in bad_ids or r.get("holder") \
                or teamlib.personal_owner(r) \
                or (ref and teamlib.ref_target(ref) is None) \
                or ((r.get("kind") or "")
                    and r["kind"] not in teamlib.ROW_KINDS) \
                or (members and members
                    <= set(teamlib.row_excluded(r))):
            report.append((r, slug, since))
            continue
        groups.setdefault(slug, []).append((r, since))
    findings, pending_ids = [], {}
    for slug in sorted(groups):
        items = sorted(groups[slug], key=lambda x: x[0]["id"])
        holders = {r["id"]: capability_holders(
            slug, stamp_epochs, stamp_meta, now,
            excluded=teamlib.row_excluded(r)) for r, _ in items}
        reasons = []
        if any(now - since > BLOCKER_IDLE_BAI0_RELAY_SEC
               for _, since in items):
            reasons.append("over_24h")
        if any(holders[r["id"]]
               and now - since > ready_unclaimed_sec
               for r, since in items):
            reasons.append("holder_dispatchable")
        if reasons:
            all_holders = sorted({h for hs in holders.values()
                                  for h in hs})
            oldest_r, oldest_since = min(items, key=lambda x: x[1])
            ids = [r["id"] for r, _ in items]
            findings.append({
                "category": "capability_pending",
                "row_id": oldest_r["id"], "owner": "pool",
                "ref": oldest_r.get("ref") or "",
                "waiting_on": f"能力门 {slug.replace(',', '＋')}×{len(items)} 行"
                f"（{'、'.join('#' + str(i) for i in ids)}）"
                f"静默最老 {(now - oldest_since) // 3600} 小时"
                + (f"，可派持有者 {'、'.join(all_holders)}"
                   if all_holders else "，无机读可派持有者"),
                "since": oldest_since,
                "action": "敲能力持有侧认领或落 decide 升级，不再"
                "以等能力原样转手；按 slug 合并一条，不逐行归因",
                "capability_pending": False,
                "capability_slug": slug, "row_ids": ids,
                "holders": all_holders,
                "capability_realert": reasons})
            continue
        for r, since in items:
            pending_ids[r["id"]] = slug
            findings.append({
                "category": "capability_pending",
                "row_id": r["id"], "owner": "pool",
                "ref": r.get("ref") or "",
                "waiting_on": f"#{r['id']}（owner pool）等能力"
                f"持有者（{slug.replace(',', '＋')}）认领，静默起算={since} 起超 "
                f"{teamlib.stale_threshold_label()}未动",
                "since": since,
                "action": "capability-pending 单列：等持有者认领，"
                "聚合巡查不唤醒；静默超 24h 或持有者可派超 4h "
                "仍未认领按 slug 合并复报",
                "capability_pending": True,
                "capability_slug": slug})
    return findings, pending_ids, report


def relay_gate_findings(r, stamp_epoch, by_id, archived_ids, now):
    """doing 行全 gate 于 relay 行时的 owner_silent 单列
    finding 清单（判据 relay_gate_blockers 单点，出处见
    rules.registry）；不满足返回 None，调用方照报
    owner_silent。"""
    blockers = relay_gate_blockers(r, by_id, archived_ids, now)
    if not blockers:
        return None
    return [{"category": "owner_silent", "row_id": r["id"],
             "owner": r["owner"], "ref": r.get("ref") or "",
             "waiting_on": f"#{r['id']}（owner {r['owner']}）"
             f"等 #{tgt['id']}（owner bai0）转达，"
             "owner 戳过期、行 gate 中",
             "since": stamp_epoch,
             "action": "relay-pending：等 bai0 推进或收口 "
             f"#{tgt['id']}，聚合巡查不重复唤醒，"
             "blocker 静默超 24h 恢复报告",
             "relay_pending": True, "blocker_id": tgt["id"],
             "blocker_owner": "bai0",
             "blocker_state": tgt["state"],
             "blocker_updated": tgt["updated"]}
            for tgt in blockers]


def merge_single_listed(findings, cap_pending_ids):
    """单列项组装收尾（出处见 rules.registry）：下游等
    capability_pending 单列行的 blocker_idle 同单列标记；
    owner_silent relay 项与同行同 blocker 的 blocker_idle
    relay 项去重为一条，保留 blocker_idle 项并标注 owner
    戳过期信息，不双计单列。返回新 findings 清单。"""
    idle_relay = {}
    for f in findings:
        if f["category"] == "blocker_idle" \
                and f.get("blocker_id") in cap_pending_ids:
            slug = cap_pending_ids[f["blocker_id"]]
            f["capability_pending"] = True
            f["capability_slug"] = slug
            f["action"] = ("capability-pending 单列：等能力持有者"
                           f"（{slug.replace(',', '＋')}）推进 #{f['blocker_id']} "
                           "解锁下游，聚合巡查不唤醒")
        if f["category"] == "blocker_idle" \
                and f.get("relay_pending"):
            idle_relay[(f["row_id"], f.get("blocker_id"))] = f
    out = []
    for f in findings:
        key = (f["row_id"], f.get("blocker_id"))
        if f["category"] == "owner_silent" \
                and f.get("relay_pending") and key in idle_relay:
            idle_relay[key]["waiting_on"] += \
                "；owner 戳过期、行 gate 中"
            continue
        out.append(f)
    return out


def silence_chain_covered(owner, rows, now):
    """指名 owner 是否已在文员静默链处置中：活的静默问行
    （owner 本人、kind=silence/src=clerk-silence-<代号>）或静默
    升级行（meta esc=1/member=<代号>）任一在板即覆盖——等待
    对象与到期动作（两轮无应答升级进池改派/回收）已被静默链
    机读承载，行级/单级 stale 再报只繁殖归因行（与额度硬
    耗尽、bai0 用户面抑制同理，出处见 rules.registry）。问行
    覆盖有界：问行 updated 超 STALE_THRESHOLD_SEC 仍未升级
    说明静默链本身断裂，不再覆盖、照常检出防无限掩盖；升级
    行是 pool ready 行，自身不报 stale_unblocked（静默行不
    自触发），脱离口是池面 ready_unclaimed：无人认领超
    READY_UNCLAIMED_SEC 即出声，不另设界。作废行（meta
    cancelled_by，判据 teamlib.is_cancelled 单点）与 done 行
    同列终结、不覆盖，防 state 未同步时无限掩盖。pool/bai0
    不走静默链，恒不覆盖。"""
    if not owner or owner in ("pool", "bai0"):
        return False
    for r in rows or ():
        if r.get("state") == "done" or teamlib.is_cancelled(r) \
                or not teamlib.is_silence_row(r):
            continue
        meta = teamlib.parse_meta(r.get("meta") or "")
        if meta.get("esc") == "1":
            if meta.get("member") == owner:
                return True
            continue
        if r.get("owner") == owner:
            upd = r.get("updated") or 0
            if upd and upd <= now and \
                    now - upd <= teamlib.STALE_THRESHOLD_SEC:
                return True
    return False


def substantive_activity_at(row, by_id=None, archived_ids=()):
    """活行最近一次实质板面活动时刻（epoch），无可靠记录返回 0。

    stale_entity 静默起算基准（出处见 rules.registry）：长阻塞
    单的静默是预期等待，解除
    阻塞/认领/派工/进度之后单据 updated_at 仍停在阻塞前，只看
    单据时刻会在刚解除、刚认领时误报久未更新；同理派生/指名
    ready 行刚落行（推进义务刚有着落）时单据 updated_at 仍停在
    落行前，只看单据时刻会在新建数分钟后误报。只认机器落痕的
    实质活动时刻——meta created_at（一切落行路径机械落、
    teamlib.with_origin_meta 单点，
    不可被 note/lease 刷新，创建后静默满阈值照报、不掩盖真
    静默）、meta unblocked_at（回收自动解除/gate 撤空门控时
    落）、meta returned_at（租约回收送回 ready 时落，
    reconciler.hygiene 落痕）与 meta ready_at（/ready 恢复时
    落）——机器把行重新变成可行动的时刻即新静默段起点，与
    解锁同口径；不认则刚回收回池的行按回收前单据时刻起算、
    回池未满阈值即叠归因行（实证见 rules.registry：回池 47 分钟即叠归因行、段起算停在回收前）。回收/恢复
    后静默满阈值照报、不掩盖真静默。另认 doing 行的
    claimed_at/dispatched/progress_at；明确
    不认行 updated、lease_until 与 note 类刷新（任意触碰都能
    刷，认了会掩盖真静默）。ready 行不认 claimed_at/dispatched/progress_at：
    那是上一手残留，现行未认领状态下不构成活动。blocked_by
    尚在但前置已全终结（回收未及清板）时，解除时刻取最晚
    前置终结行的 updated 近似；前置被取代（链式解除）或已
    归档时时刻不可靠，不取、等回收落 unblocked_at。"""
    row = row or {}
    meta = teamlib.parse_meta(row.get("meta") or "")
    cands = [_meta_epoch(meta, "created_at"),
             _meta_epoch(meta, "unblocked_at"),
             _meta_epoch(meta, "returned_at"),
             _meta_epoch(meta, "ready_at")]
    bb = row.get("blocked_by") or []
    if bb and by_id is not None and teamlib.blocked_resolved(
            bb, by_id, archived_ids):
        preds = [by_id.get(b) for b in bb if isinstance(b, int)]
        if len(preds) == len(bb) and all(
                p is not None and teamlib.dependency_terminal(p)
                and teamlib.superseded_by_id(p) is None for p in preds):
            cands.append(max((int(p.get("updated") or 0)
                              for p in preds), default=0))
    if row.get("state") == "doing":
        cands.append(_meta_epoch(meta, "claimed_at"))
        cands.append(teamlib.dispatched_ts(row))
        prog = teamlib.row_progress(row)
        if prog:
            cands.append(prog["at"])
    return max(cands)
ORIGIN_CHECK_SRC_PREFIX = "origin-check:"


def is_origin_check_row(row):
    """文员 origin 机读头检查行：kind=check 且 src 带
    origin-check: 前缀。机制自造催补载体，非实质工作行
    （出处见 rules.registry）。"""
    row = row or {}
    return (row.get("kind") == "check"
            and str(row.get("src") or "").startswith(
                ORIGIN_CHECK_SRC_PREFIX))


def is_clerk_check_row(row):
    """文员机制检查行同种检测单点：origin 检查/B 级提议/静默/
    无板行检出四类文员自造义务载体，已有行级生命周期（自动
    销行/行级静默检出），不算单据实质行。stale_entity 若把
    它们算可行动行，实质工作行全阻塞的单会被误报非阻塞
    久未更新、再叠一张归因行（出处与实证见 rules.registry）。
    巡查机制行另有 teamlib.is_patrol_row，不并入本判据。"""
    return (is_origin_check_row(row)
            or teamlib.is_b_proposal_row(row)
            or teamlib.is_silence_row(row)
            or teamlib.is_norow_check_row(row))


def stamp_unblocked(row, t):
    """回收自动解除阻塞时落 meta unblocked_at（done 行不落）。

    stale_entity 静默起算认此机读时刻，不认 updated（note/lease
    刷新同刷 updated，认了会掩盖真静默）。"""
    if row["state"] != "done":
        meta = teamlib.parse_meta(row.get("meta") or "")
        meta["unblocked_at"] = str(t)
        row["meta"] = teamlib.fmt_meta(meta)


def gate_unblocked(meta, was_blocked, blocked, t):
    """gate 撤空门控即解除、落 unblocked_at（同回收自动解除）；
    gate 后仍有门控则清旧值，防旧解除时刻在下一段阻塞里冒充活动。"""
    if was_blocked and not blocked:
        meta["unblocked_at"] = str(t)
    elif blocked:
        meta.pop("unblocked_at", None)


def stale_baseline(updated, rows, by_id, archived_ids, now):
    """返回 (board_activity_at, 静默起算)：逐可行动行起算
    max(单据 updated_at, 该行解锁时刻 teamlib.unblocked_since
    ——含归档前置/superseded 链末端/cancel，ops#668 板行 4716，
    与实质板面活动 substantive_activity_at 取大)，对象起算取
    各行最早一段（ops#650 板行 4698＋ops#668 合并口径）：刚
    解锁/刚认领派工的行不掩盖早已可行动行的真静默，全部可
    行动行刚解锁/刚活动未满阈值不报；解除后久未认领、doing
    认领后久无进度/单据更新则起算照样超阈值照报。无可行动
    行（无行单/仅检查行/全终结）以 updated_at 起算、活动 0，
    维持原口径不漏报。board_activity_at 为各行解锁/活动候选
    最大值（披露用）。未来时刻是坏数据，不作起算/活动（不换
    无限宽限）。"""
    activity, segments = stale_segments(
        updated, rows, by_id, archived_ids, now)
    return activity, min((seg for _, seg in segments),
                         default=updated)


def stale_segments(updated, rows, by_id, archived_ids, now):
    """逐可行动行静默段 [(行号, 起算时刻)] 与活动最大值。"""
    activity, segments = 0, []
    for r in rows:
        cand = max(
            substantive_activity_at(r, by_id, archived_ids),
            teamlib.unblocked_since(
                r.get("blocked_by") or [], by_id,
                archived_ids) or 0)
        if cand > now:
            cand = 0
        activity = max(activity, cand)
        segments.append((r.get("id"), max(updated, cand)))
    return activity, segments


def gate_waiting(row, by_id=None, archived_ids=()):
    """行是否在门控等待：blocked_by 非空且未全解（判解单点
    teamlib.blocked_resolved，含 superseded 链/cancel/归档；
    文本门控与悬空号永不自动解、照算等待，悬空另有检出不
    掩盖）。by_id 缺省时整数前置无从核终结、按未解计——
    调用方有板面上下文必须传 by_id/archived_ids。"""
    bb = (row or {}).get("blocked_by") or []
    return bool(bb) and not teamlib.blocked_resolved(
        bb, by_id or {}, archived_ids)


def gate_resume_at(row, by_id=None, archived_ids=(), now=None):
    """门控等待的活动钟恢复时刻：仍在等待返回 None；已解锁
    返回 max(前置终结时刻, meta unblocked_at 落痕)——回收
    清 blocked_by 后靠落痕、未清时靠终结时刻。无门控历史
    返回 0（无宽限）。未来时刻是坏数据、不换豁免：传 now
    时超 now 的候选剔除。"""
    row = row or {}
    if gate_waiting(row, by_id, archived_ids):
        return None
    cand = [teamlib.unblocked_since(
        row.get("blocked_by") or [], by_id or {},
        archived_ids) or 0,
        _meta_epoch(teamlib.parse_meta(row.get("meta") or ""),
                    "unblocked_at")]
    if now is not None:
        cand = [c for c in cand if c <= now]
    return max(cand) if cand else 0


def dispatch_protection_lapsed(row, now, resume=0, lease_until=None):
    """派单保护提前失效判据（出处见 rules.registry）：保护期内
    租约已过期且最后活动（派单/进度/解锁取大）静默超 T1
    时返回 True——子 agent 已死信号齐备，保护不再无条件保行
    满 6 小时，lease_verdict/activity_finding 同调本单点打开
    stale/takeover 出口。租约未过期、活动新鲜（进度续报或刚
    派单未满 T1）、无租约时 False，保护照旧；保护期满本身
    不算提前失效（由 cap 口径承接）。进度停滞 30 分钟先报
    检查行，满 T1＋租约过期才失效，两段不混。"""
    row = row or {}
    dts = teamlib.dispatched_ts(row)
    if not dts or now - max(dts, resume or 0) \
            >= teamlib.DISPATCH_PROTECT_SEC:
        return False
    lease = (int(row.get("lease_until") or 0)
             if lease_until is None else int(lease_until or 0))
    if not lease or lease >= now:
        return False
    meta = teamlib.parse_meta(row.get("meta") or "")
    activity = max(dts, resume or 0,
                   _meta_epoch(meta, "progress_at"))
    return now - activity > teamlib.T1_SEC


def activity_finding(row, now, by_id, archived_ids, dispatch_cap):
    """doing 行施工活动检出类别（出处见 rules.registry）：
    门控等待期间 dispatch_stale/lease_expired 全停；解锁后
    派单上限自 max(dispatched, 解锁) 计、租约检出须满解锁
    +T1 宽限。返回 (类别, since) 或 None。"""
    resume = gate_resume_at(row, by_id, archived_ids, now=now)
    if resume is None:
        return None
    dts = teamlib.dispatched_ts(row)
    if dts and now - max(dts, resume) > dispatch_cap:
        return "dispatch_stale", dts
    if row.get("lease_until") and row["lease_until"] < now \
            and now - resume > teamlib.T1_SEC and not (
                dts and now - max(dts, resume) <= dispatch_cap
                and not dispatch_protection_lapsed(
                    row, now, resume)):
        return "lease_expired", row["lease_until"]
    return None


def progress_stall(row, now, by_id=None, archived_ids=()):
    """进度停滞判读（teamlib.progress_stall 转调本单点）：
    doing＋派单标记＋进度指针，基准 max(dispatched,
    progress_at, 解锁时刻) 超阈值返回停滞 dict，否则 None。
    held、门控等待豁免；派单超
    保护期由 dispatch_stale 承接不双报。"""
    row = row or {}
    if row.get("state") != "doing" or teamlib.is_held(row):
        return None
    resume = gate_resume_at(row, by_id, archived_ids, now=now)
    if resume is None:
        return None
    dts = teamlib.dispatched_ts(row)
    prog = teamlib.row_progress(row)
    if not dts or prog is None:
        return None
    if now - max(dts, resume) > teamlib.DISPATCH_PROTECT_SEC:
        return None
    last_at = max(dts, prog["at"], resume)
    if now - last_at <= teamlib.PROGRESS_STALL_SEC:
        return None
    return {"last_at": last_at, "age_sec": now - last_at,
            "pointer": prog["pointer"], "stage": prog["stage"],
            "done": prog["done"], "total": prog["total"]}


# 外部等待标题形态（出处见 rules.registry）：标题自带等外部
# 裁定/事件/样本/空间宿主处置义务却无行号可挂 blocked_by，
# 行以裸 ready 存在、patrol 按久未动误检并繁殖归因行。形态取窄：回指标记/带回主聊天
# 请用户定/经bai0转达/空间宿主处置，或「待…发生后」一类
# 未来条件、或「到期动作：」散文声明；普通提及等待或空间
# 宿主的工具活不触发。回指义务按职能认不按括号认：标题以
# 「回指」起头（无括号形态亦同）为转达义务，其可
# 行动性取决于被回指事项的前置（审查/合入/裁定），无机读
# 依赖则解锁事件无从派生给行主、静默钟自落行起算。bai0
# 名下行标题自述「待池审/待合入/合入后收口」同理：bai0 行
# 是转达/裁定面不是实施面，自述待审查即声明前置未完，须挂
# blocked_by（实施行标题述及待池审不受此限）。
# 等待不合法：不许用时间挂活。stuckloop 已达体量上限不进。
_EXTERNAL_WAIT_TITLE_RE = re.compile(
    r"^\s*\[?\s*回指|\[回指\s*bai0[^\]]*\]"
    r"|带回主聊天请用户定|请bai0带回主聊天"
    r"|经bai0转达|空间宿主处置"
    r"|待[^，。；]{0,24}(?:发生后|出现后|到达后|齐备后|就绪后)"
    r"|到期动作\s*[：:]"
    r"|(?:待|等)用户[^，。；]{0,16}(?:验收|实测|确认)"
    r"|用户[^，。；]{0,8}实测(?:事项|验收|后)"
    r"|预期等待\s*(?:至|到|：|:)"
    r"|(?:向用户请示|请示用户|等用户[^，。；]{0,8}(?:裁示|处置|拍板))"
    r"|升级(?:主聊天|bai0)[^，。；]{0,8}定[^，。；]{0,8}(?:路径|执行)")
_BAI0_PENDING_REVIEW_RE = re.compile(
    r"待池审|待合入|合入后|需[^，。；]{0,24}(?:令牌|凭据)")

def add_title_wait_guard(title, blocked_by, owner=""):
    """team add 外部等待形态门（出处见 rules.registry）：
    标题声明等外部裁定/事件/处置却无机读依赖表达
    （blocked_by）时返回拒绝文案，否则 None。等待不合法：
    不许登记时间等待，受阻挂具体前置行或改写可行动步。
    与 stuckloop 的 note_next_wait_guard 同口径。"""
    if not title:
        return None
    if not _EXTERNAL_WAIT_TITLE_RE.search(title) and not (
            owner == "bai0"
            and _BAI0_PENDING_REVIEW_RE.search(title)):
        return None
    if blocked_by:
        return None
    return ("标题呈外部等待形态（回指/经bai0转达/空间宿主处置/"
            "待事件发生/bai0名下待池审待合入/到期动作散文）"
            "但无机读依赖表达：等待不合法，不许用时间挂活——"
            "请二选一：--blocked-by 挂具体前置行（等谁写清）、"
            "或改标题写清现在能独立办的动作；"
            "裸 ready 等待行会被 patrol 按久未动误检并繁殖归因行")


# 点名 bai0 入口门类别：owner=bai0 且落行人非 bai0 本人时必须
# 以 --bai0-reason 写明非 bai0 不可类别，类别存 meta 留痕供
# 审计；写不出类别即非 bai0 不可不成立，改 pool decide 或
# 自办。规范变更裁决已移出 bai0 专属、改池裁，故无
# rule-change 类别：试图用它点名 bai0 拒落并指引
# pool decide。bai0 自派不带类别不经本门；
# 带类别则无论落行人是谁
# 都须在合法值域内，落盘前拒（非法类别存 meta 会污染审计，
# 落行后 print 查本表亦会 KeyError）。本模块未达体量上限，
# 门逻辑住此、team 只留接线（team 灰名单只许缩不许增）。
BAI0_REASONS = {
    "user-action": "需用户本人操作",
    "relay": "转达许可（须 bai0 转达或以 bai0 名义发声）",
    "human-confirm": "已池裁须真人确认",
    "user-direct": "用户亲裁转交",
    "milestone": "里程碑落点",
    "self-channel": "本人通道（bai0 本机/凭据/authored 返工/广播份额）",
}


_BAI0_CLOSURE_TITLE_RE = re.compile(
    r"^\s*\[(?:合入)?收口\]")
_BAI0_ACCEPTANCE_TITLE_RE = re.compile(
    r"^\s*\[(?:合入)?收口待验收\]")


def is_bai0_closure_row(title, kind):
    """合入收口核查形态：[收口]/[合入收口] 前缀，或 kind=check
    且标题含收口。此类核查谁都能做、非 bai0 不可不成立，
    落 bai0 后无人能销。仅 [收口待验收] 前缀形态除外
    （用户实测是 bai0 转达面）；标题别处含验收字样不豁免。"""
    title = title or ""
    if _BAI0_ACCEPTANCE_TITLE_RE.search(title):
        return False
    return bool(_BAI0_CLOSURE_TITLE_RE.search(title)) or (
        kind == "check" and "收口" in title)


def add_bai0_reason_guard(me, owner, bai0_reason, error,
                          title="", kind=""):
    """team add 点名 bai0 类别门：校验 --bai0-reason 并返回归一
    类别（无类别返回空串）；非法抛 error、未落行。收口形态
    行落 bai0 除 user-direct（用户亲裁转交）外一律拒落，
    类别写得再全也不放行——收口核查默认审查者自收或落
    pool、不回作者/开单人。"""
    reason = (bai0_reason or "").strip()
    if owner == "bai0" and reason != "user-direct" \
            and is_bai0_closure_row(title, kind):
        raise error(
            "add refused: 合入收口/check 行不落 bai0（收口核查"
            "谁都能做、非 bai0 不可不成立，带 --bai0-reason "
            "类别亦不放行）：审查者自收或落 --owner pool，"
            "不回作者/开单人；确属用户亲裁转交带 "
            "--bai0-reason user-direct 并在标题写明出处，"
            "未落行（板行 9386，ops#933 评论 8034543144）")
    cats = "、".join(f"{k}（{v}）" for k, v in BAI0_REASONS.items())
    # rule-change 已删：试图用它点名 bai0 时拒绝提示直说改
    # pool decide，不只列合法类别让人猜。
    rule_hint = ("规范变更裁决已移出 bai0 专属、改池裁"
                 "（by940528-sudo/muse-ops#1087）：改落 pool "
                 "decide（--owner pool --kind decide "
                 "--parties <当事人>）由非当事人裁，不点名 "
                 "bai0；" if reason == "rule-change" else "")
    if reason and owner != "bai0":
        raise error(
            "add refused: --bai0-reason 只许 --owner bai0 的点名行"
            "（类别是点名 bai0 的留痕，非 bai0 行带它只会污染审计），"
            "未落行")
    if owner == "bai0" and me == "bai0" and reason \
            and reason not in BAI0_REASONS:
        raise error(
            "add refused: --bai0-reason 类别非法"
            f"（合法类别：{cats}），未落行。{rule_hint}bai0 "
            "自派不带类别"
            "放行，带类别须在合法值域内，非法类别存 meta 会污染"
            "审计留痕（by940528-sudo/muse-ops#878、#961 板行 9308）")
    if owner == "bai0" and me != "bai0" \
            and reason not in BAI0_REASONS:
        raise error(
            "add refused: 点名 bai0 须写明非 bai0 不可类别"
            f"（--bai0-reason <类别>，合法类别：{cats}），"
            f"未落行。{rule_hint}写不出类别即非 bai0 不可不"
            "成立：判断类改"
            "落 pool decide（--owner pool --kind decide "
            "--parties <当事人>）由非当事人裁，能自办的自办，"
            "合入收口/check 默认审查者自收或落 pool、不回作者/"
            "开单人，余项受阻的挂具体前置行"
            "（--blocked-by <前置行>）不另派平行收口行"
            "（by940528-sudo/muse-ops#878、#961 板行 9308）")
    return reason


def derived_closure_owner(owner):
    """文员派生收口核查行落点判据（出处见 rules.registry）：
    推断出的 owner 为 bai0 时改落 pool，其余原样。推断来源
    （匹配行 owner／PR 作者）与单据正文验收人声明都不是
    非 bai0 不可类别声明：验收人声明只作关闭条件判断归属
    呈现、不作落行路由，核关闭条件谁都能做，默认进池由
    认领者核；认领后确属 bai0 专属类别的，再带类别落行。
    显式点名与专属机制派生（用户点名、否决窗、命令 target、
    本人静默确认、父行后继、作者补机读行等）不经本判据。"""
    return "pool" if owner == "bai0" else owner


def derived_closure_route(owner, missing_mark=""):
    """派生收口行落点＋动作呈现标记：身份缺失标记优先，
    推断 bai0 改落 pool 时明示改落，其余无标记。"""
    routed = derived_closure_owner(owner)
    if missing_mark:
        return routed, missing_mark
    return routed, ("（推断落点 bai0，收口核查不落 bai0、"
                    "改落 pool）" if routed != owner else "")


def escape_close_hint(tid):
    """他人行 done/claim/cancel 拒绝出口指引：事项已被
    证据覆盖时 escape close 双人确认是正解，拒绝文案
    统一指向它、不等 owner/回收。"""
    return ("事项已被证据覆盖/取代/作废时正解 team escape "
            f"{tid} --mode close --reason <证据链接> 提议、"
            "另一成员 --confirm 生效，不等 owner/回收"
            "（板行 9386 missing_exit）")


def add_row_warnings(rows, row, title, blocked_by, kind,
                     archived_ids, error):
    """落行前终态校验与警告组合（出处见 rules.registry）：
    标题门控一致性硬拒——校验 supersedes 换行后的
    blocked_by/meta 终态，标题声明前置行号未挂 blocked_by、
    触发型标题无机读门控当场拒明示缺行（判据单点
    teamlib.title_gate_errors，gate/巡查同调）；硬依赖
    （blocked_by 挂工作行而已有对应审查行/含硬依赖语义
    时提示改挂审查行）与二审标记（kind=review 标题含第二审
    语义但首标记未被识别时提示，防再造 derive 不认的二审行）
    只警告不拦截落行（判据单点 teamlib.hard_dep_warnings/
    second_review_mark_warning）。返回警告列表，硬拒抛
    error 未落行。本模块只组合不复刻判据。"""
    errs = teamlib.title_gate_errors(
        rows, row["title"], row["blocked_by"], kind=kind,
        meta=row["meta"], archived_ids=archived_ids)
    errs += capability_title_gate_errors(row["title"],
                                         row["meta"])
    if errs:
        raise error("add refused: " + "；".join(errs) + "，未落行")
    warns = teamlib.hard_dep_warnings(rows, title, blocked_by)
    sr = teamlib.second_review_mark_warning(
        kind, teamlib.clean_field(title))
    if sr:
        warns = warns + [sr]
    return warns


def offline_diff(old_rows, new_rows, me, archived_ids=()):
    """两份板快照间与我有关的变化（纯函数，出处见
    rules.registry）。返回 new/in/out/done/unblocked 五类：
    新落我名下／转给我的／被改派走的／期间办结的／刚解锁的
    （本来就在我名下、旧快照真被卡、新快照已不被卡，含前置
    终结清板未到；真被卡判读走 gate_waiting 单点）。刚解锁
    只在转换轮命中，存量已解行不逐轮重复报。"""
    old = {r["id"]: r for r in old_rows}
    new_by_id = {r["id"]: r for r in new_rows}
    out = {k: [] for k in ("new", "in", "out", "done", "unblocked")}
    for r in new_rows:
        o = old.get(r["id"])
        if (o is not None and o["owner"] == me and o["state"] != "done"
                and r["state"] == "done"):
            out["done"].append(r)
            continue
        if r["owner"] == me and r["state"] != "done":
            if o is None:
                out["new"].append(r)
            elif o["owner"] != me:
                out["in"].append(r)
            elif (o["state"] != "done" and gate_waiting(o, old)
                    and not gate_waiting(r, new_by_id, archived_ids)):
                out["unblocked"].append(r)
        elif o is not None and o["owner"] == me and r["owner"] != me:
            out["out"].append(r)
    return out


ATTRIBUTION_TITLE_MARKERS = ("[行级久未动归因]", "[久未更新归因]",
                             "[巡扫归因]")


def is_attribution_row(row):
    """归因行判读单点（出处见 rules.registry）：stale/pool队列 src，或标题标记起头的人工归因行；[巡扫处置] 为巡扫轮人工处置形态，须题内含「归因」才认，泛处置不误认。"""
    row, title = row or {}, (row or {}).get("title") or ""
    src = row.get("src") or ""
    return (src.startswith((teamlib.STALE_ENTITY_SRC_PREFIX,
            teamlib.STALE_ROW_SRC_PREFIX, teamlib.POOL_QUEUE_SRC))
            or title.startswith(ATTRIBUTION_TITLE_MARKERS)
            or (title.startswith("[巡扫处置]") and "归因" in title))


FIX_INFLIGHT_SUPPRESS_SEC = 4 * 3600


def fix_inflight_suppression(rows, archive_rows, key, finding, now):
    """归因修复在办抑制判据（出处见 rules.registry）：同键
    已有 done 归因行（patrol src、meta 键或人工标题标记＋
    目标认读；或该键曾作为同类并入命中记在宿主 meta
    merged_keys/merged_hits）、done 在抑制窗内、且本次
    命中与上次同静默段（段信息双边齐备才比对，缺失以窗
    为准；并入键以 merged_hits 同段标签为准）时返回上次
    归因行 id，patrol 不重复派生归因行；窗外返回 None，
    同段再命中照常按复发落行。归因行 done 只证明归因与修工具
    已派生，修复合入与存量登记在其后，窗内重派生只繁殖同义行
    争认领容量；并入键同享抑制，防修复合入前误判复发重落。"""
    seg = str((finding or {}).get("entity_updated_at")
              or (finding or {}).get("since") or "")
    best = None
    for r in list(rows or ()) + list(archive_rows or ()):
        if r.get("state") != "done":
            continue
        src, title = r.get("src") or "", r.get("title") or ""
        if not is_attribution_row(r):
            continue
        meta = teamlib.parse_meta(r.get("meta") or "")
        # 标题认读须带数字边界：子串兜底会把超串异行
        # 误认同键，静默误抑制真静默行。
        if str(key).isdigit():
            title_hit = re.search(
                r"板行\s*#?" + str(key) + r"(?!\d)", title)
        else:
            title_hit = re.search(
                re.escape(str(key)) + r"(?!\d)", title)
        own_hit = key in (meta.get("stale_row_id"),
                          meta.get("stale_ref")) \
            or src.endswith(":" + str(key)) or title_hit
        merged_hit = str(key) in (
            meta.get("merged_keys") or "").split(",")
        if not own_hit and not merged_hit:
            continue
        if merged_hit and not own_hit:
            # 并入键静默段以 merged_hits 标签 key@segment
            # 为准（宿主自有 since 是另一对象的段，不比对）；
            # 段齐备而标签不含同段＝新静默段，照常落行。
            if seg and f"{key}@{seg}" not in (
                    meta.get("merged_hits") or "").split(","):
                continue
        else:
            prev_seg = str(meta.get("entity_updated_at")
                           or meta.get("since") or "")
            if seg and prev_seg and seg != prev_seg:
                continue
        if 0 <= now - int(r.get("updated") or 0) \
                < FIX_INFLIGHT_SUPPRESS_SEC:
            if best is None or r["id"] > best:
                best = r["id"]
    return best


def apply_correct_ref(rows, me, tid, value, reason, t, error,
                      row_or_raise, stamp):
    """correct-meta ref 订正：改行 ref 列。

    只许未 done 行（done 行 ref 是历史证据、不改写）；新值须可
    解析 ref 并归一落行（完整 URL/仓全名同 add 口径）；no-op
    硬拒；审查行新 ref 与标题 PR 号不一致硬拒（同 add/retype
    守卫 teamlib.review_ref_title_mismatch）；订正后成一审行且
    同新 ref 已有未 done 一审行硬拒（同 add/retype 去重，不许
    靠改 ref 造第二张一审行）。meta origin 若原等于旧 ref（落
    行机械带入）同动作改新 ref；非显式 idem 按新 ref 重派生
    （obligation_key 单点），显式 idem 不动。corrected_* 留痕
    同 correct-meta 口径（ref 不进 meta）。owner/state/gen/
    blocked_by/kind/title 不动——订正不是转球。"""
    value = (value or "").strip()
    if teamlib.parse_ref(value) is None:
        raise error(
            f"correct-meta ref 新值非法：{value!r}（须仓短名#号"
            "形态，如 tssl#195；完整 URL/仓全名可认并归一）")
    new = teamlib.normalize_ref(value)
    r = row_or_raise(rows, tid)
    if r["state"] == "done":
        raise error(
            f"#{tid} 已 done，ref 是历史证据不订正，硬拒"
            "（续办请落新行带正确 ref）")
    old = teamlib.normalize_ref(r.get("ref") or "")
    if old == new:
        raise error(
            f"#{tid} ref 已是 {new}（no-op），correct-meta 硬拒")
    _rr_err = teamlib.review_ref_title_mismatch(
        r.get("kind") or "", new, r.get("title") or "")
    if _rr_err:
        raise error(f"correct-meta refused: #{tid} {_rr_err}")
    if teamlib.is_first_review_row({**r, "ref": new}):
        same_ref = teamlib.live_first_review_rows(
            rows, new, exclude_ids={tid})
        if same_ref:
            ids = "、".join(
                f"#{x['id']}（owner {x['owner']}、{x['state']}）"
                for x in same_ref)
            raise error(
                f"correct-meta 合并提示：ref {new} 已有未 done "
                f"一审行 {ids}，#{tid} 不改成第二张一审行"
                "（防双认领双审）——先催原行，或 cancel 本行后"
                "用 --supersedes 取代原行")
    meta = teamlib.parse_meta(r.get("meta") or "")
    if teamlib.normalize_ref(meta.get("origin") or "") == old and old:
        meta["origin"] = new
    if meta.get("idem") and not teamlib.row_idem_explicit(r):
        meta["idem"] = teamlib.obligation_key(
            r.get("owner") or "", new, r.get("title") or "",
            r.get("kind") or "")
    r["ref"] = new
    stamp(r, meta, "ref", old, new, me, t, reason)
    meta = teamlib.parse_meta(r["meta"])
    meta.pop("ref", None)  # ref 是列，meta 只留 corrected_* 留痕
    r["meta"] = teamlib.fmt_meta(meta)
    return r, old, new, False


def activity_covered_rows(rows, by_id, prior_findings, now):
    """行级活动覆盖的行号集（出处见 rules.registry）：静默段
    已被 progress_stalled/dispatch_stale 活 finding 覆盖，或有
    同行 progress 检查行覆盖时，单级不再叠归因行——同一静默段
    只许一张活检查行。检查行人工处置后 finding 被冷却过滤，
    覆盖信号从检查行本身读回：非终结（终结判据
    teamlib.dependency_terminal，done/archived/cancelled 同列）
    算活覆盖，终结走冷却窗判读（非 patrol 自动收尾）；工作行
    当前 progress_at 晚于检查行 meta progress_at 即基准已推进
    （新一段），不覆盖——单据本身更新不算进度推进。冷却过后
    progress_stalled 再检出、活 finding 覆盖续上；不再停滞则
    单级照报。"""
    covered = {f.get("row_id") for f in prior_findings or ()
               if f.get("category") in ("progress_stalled",
                                        "dispatch_stale")}
    prefix = teamlib.PROGRESS_STALLED_SRC_PREFIX
    for r in rows or ():
        src = r.get("src") or ""
        if not src.startswith(prefix) \
                or not src[len(prefix):].isdigit():
            continue
        rid = int(src[len(prefix):])
        if rid in covered:
            continue
        meta = teamlib.parse_meta(r.get("meta") or "")
        pat = meta.get("progress_at", "")
        if meta.get("patrol_closed") or not pat.isdigit():
            continue
        cur = teamlib.parse_meta(
            (by_id.get(rid) or {}).get("meta") or ""
        ).get("progress_at", "")
        if cur.isdigit() and int(cur) > int(pat):
            continue
        if not teamlib.dependency_terminal(r):
            covered.add(rid)
            continue
        det = meta.get("detected_at", "")
        if det.isdigit() and now - max(
                int(det), r.get("updated") or 0) \
                <= PATROL_COOLDOWN_SEC:
            covered.add(rid)
    return covered
