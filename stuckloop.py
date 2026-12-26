#!/usr/bin/env python3
"""stuckloop — 卡死循环判定与脱离口（出处见 rules.registry）。

复盘对象：广播份额 15/16 一小时内齐，唯一缺席者份额
卡住后约 9 小时、50 条评论，巡查/停滞检查/处置行一轮接一轮，
每轮结论同为「等本人本机主 agent」，处置只有再落一行或关自己
行指向既有行，状态零变化。根因：检查者动作集没有「脱离」档、
同卡点无计数与变局阈值、单点依赖无替代路径、检查行按轮繁殖
不按卡点去重。本模块把四件事落成可判定条件与工具门：

卡死循环类定义（工具可直接判定，判据单点在本模块）：
  卡点签名 = (归一 ref, owner)；同一签名下
  1. 检查/处置轮次 >= LOOP_ROUNDS（同签名行总数，含已 done
     的检查行——每轮检查落一行，行数即轮次代理）；
  2. 未结行 >= LOOP_OPEN（卡点仍在板上活着）；
  3. 跨度 >= LOOP_SPAN_SEC（最老同签名行 created_at/updated
     至 now；存量行无 created_at 用 updated 兜底）；
  4. 状态无变化：签名内无 done 的非检查实质行在最近
     LOOP_SPAN_SEC 内完成（有实质进展即不算卡死）。
  四条全中 = 卡死循环，检查者禁止重复上一轮处置，必须走
  脱离动作（team escape）/点名裁定/举证状态变化三选一。

广播份额超时豁免门（X/M 按复盘真实时间线定）：
  前置合入 19:41 JST，13/16 份额 20:08 前登记完、15/16
  21:14 齐（正常完成窗约 1.5 小时），缺席者 20:20 已备好
  正文只差本机套用；此后巡查 22:13 起每轮重复处置至次日
  04:44 仍未脱离。X=3 小时（正常窗 2 倍，容忍跨时区/额度
  停顿；按复盘时间线广播行龄满 3h 约 21:40 后、提醒满
  2 次即可脱离，省约 6 小时全队检查消耗）；
  M=2 次提醒（同 ref 指名/处置行已落 >=2 行仍未登记，说明
  提醒通道已试过两轮，再提醒不改变状态）。
  前置已合入的机读代理：广播行 blocked_by 已空（前置行
  done 解锁）且已登记份额过半（多数人能办证明前置确实
  可用，不是前置没好全员在等）。

脱离动作（team escape，去中心化双人确认）：任何成员可发起
  提议（豁免/点名裁定/带披露关闭），另一名成员确认生效；
  发起人与确认人不得同人，豁免的被豁免者不得自确认。
  生效与提议全留痕 meta；豁免后被豁免者欠的实际动作转其
  名下普通行，不再阻塞广播行关行。
"""
import re

import boardactivity, teamlib

LOOP_ROUNDS = 3
LOOP_OPEN = 2
LOOP_SPAN_SEC = 2 * 3600
WAIVE_AFTER_SEC = 3 * 3600
WAIVE_MIN_REMINDERS = 2
CHECK_OPEN_LIMIT = 2
OWNER_OPEN_LIMIT = 3

ESCAPE_MODES = ("waive", "decide", "close")

# 检查者行为规范：写进巡查收件箱、检查行
# next 与 team-next 模板正文——检查者真正会读到的地方，单点
# 常量防三处文案漂移。
CHECKER_NORM = (
    "检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮"
    "处置（再落一行同义指名/检查行、关自己行指向既有行、原样"
    "转手等待）是被禁止的动作；必须三选一——①用脱离动作改变"
    "局面（team escape <行号> --mode waive|decide|close "
    "--reason <证据链接> 发起提议，另一成员 --confirm 生效）；"
    "②点名一个能裁的人落裁定行并给到期动作；③举证状态已经"
    "变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩"
    "后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由"
    "原样转手。")


def signature(ref, owner):
    """卡点签名：归一 ref + owner。ref 空无签名（返回空串，
    调用方不判循环）。"""
    r = teamlib.normalize_ref(ref or "")
    if not r:
        return ""
    return f"{r}|{(owner or '').strip()}"


def _row_time(row):
    meta = teamlib.parse_meta(row.get("meta") or "")
    for v in (meta.get("created_at"), row.get("updated")):
        try:
            t = int(float(v))
        except (TypeError, ValueError):
            continue
        if t > 0:
            return t
    return 0


def same_signature_rows(rows, ref, owner):
    sig = signature(ref, owner)
    if not sig:
        return []
    return [r for r in rows or ()
            if signature(r.get("ref"), r.get("owner")) == sig]


def detect_loop(rows, ref, owner, now):
    """卡死循环判定（纯函数）。返回 None 或 dict{rounds,
    open, span_sec, row_ids}。定义见模块头四条。"""
    same = same_signature_rows(rows, ref, owner)
    if len(same) < LOOP_ROUNDS:
        return None
    open_rows = [r for r in same if r.get("state") != "done"]
    if len(open_rows) < LOOP_OPEN:
        return None
    times = [t for t in (_row_time(r) for r in same) if t]
    if not times:
        return None
    span = now - min(times)
    if span < LOOP_SPAN_SEC:
        return None
    # 状态无变化：最近 LOOP_SPAN_SEC 内签名内有非检查实质行
    # done，说明卡点在动，不算卡死。
    for r in same:
        if (r.get("state") == "done"
                and (r.get("kind") or "") != "check"
                and now - _row_time(r) < LOOP_SPAN_SEC):
            return None
    return {"rounds": len(same), "open": len(open_rows),
            "span_sec": span,
            "row_ids": [r["id"] for r in same]}


CLOSURE_TITLE_PREFIXES = ("[收口]", "[转交]")


def add_loop_guard(rows, owner, ref, kind, idem_explicit=False,
                   supersedes=(), title="", archived_ids=()):
    """生成检查/指名行前的卡点去重门（循环检测）：同 ref 未结检查行已达 CHECK_OPEN_LIMIT，再落
    kind=check 行即拒绝（状态未变不派生新行，催原行或走
    脱离动作）；同 ref+owner 未结行已达 OWNER_OPEN_LIMIT，
    再落指名行即拒绝（防一人名下同卡点堆行，复盘实证 10 行）。显式 --idem 明示不同卡点、或 --supersedes 取代
    旧行者放行。返回拒绝文案或 None。"""
    # 收口/转交行另加一门（归因 missing_transition）：收口
    # 义务被新行承接时旧行必须同动作终结，否则新行 done
    # 后旧行留在 ready 无前置久未动。此前同 ref+owner 未结
    # 行只在落行后打印 notice，不要求裁决。故新行标题为
    # [收口]/[转交] 型且同 ref+owner 已有未结行（未被本行
    # supersedes 覆盖）时落行前硬拒：--supersedes 终结旧
    # 行，或显式 --idem 明示确属不同事项，或先关旧行。
    # 普通行行为不变。
    if not teamlib.normalize_ref(ref or ""):
        return None
    nref = teamlib.normalize_ref(ref)
    # 销账对象已终结门（归因 missing_transition，与上
    # 收口取代门同类第二形态）：销账型标题引用的对象行
    # 落行前已 done/已归档时，销账已由对象行自身终结
    # 表达，再落 ready 行只会出生即满足、挂指名 owner
    # 名下等一个不需要再发生的动作，直到巡查按久未动
    # 派生归因行。落行前硬拒：直接回帖证据，或显式
    # --idem 明示确有独立后续义务。对象未结、标题不
    # 含销账、检查/裁定/审查行行为不变。
    if (not idem_explicit
            and kind not in ("check", "decide", "review")
            and "销账" in (title or "")):
        by_id = {r.get("id"): r for r in rows or ()}
        arch = {int(x) for x in archived_ids or ()}
        settled = []
        for m in re.finditer(r"板行\s*#?\s*(\d+)", title or ""):
            tid = int(m.group(1))
            if tid in set(supersedes or ()):
                continue
            tgt = by_id.get(tid)
            if tid in arch or (tgt is not None
                               and tgt.get("state") == "done"):
                settled.append(tid)
        if settled:
            ids = "、".join(f"#{i}" for i in settled)
            return (f"销账对象已终结门：标题引用的对象行 {ids} "
                    "已 done/已归档，销账已由对象行自身终结"
                    "表达，不要再落 ready 行等 owner 二次"
                    "销账——直接回帖证据即可；确有独立后续"
                    "义务请带显式 --idem 明示不同事项并在"
                    "标题写清后续动作")
    if (not idem_explicit and owner and owner != "pool"
            and kind not in ("check", "decide", "review")
            and (title or "").strip().startswith(
                CLOSURE_TITLE_PREFIXES)):
        live = [r for r in rows or ()
                if r.get("state") != "done"
                and r.get("owner") == owner
                and r.get("id") not in set(supersedes or ())
                and teamlib.superseded_by_id(r) is None
                and teamlib.normalize_ref(r.get("ref") or "") == nref]
        if live:
            ids = "、".join(f"#{r['id']}" for r in live)
            return (f"收口取代门（板行 7896）：{owner} 名下 ref "
                    f"{nref} 已有未结行 {ids}，新收口/转交行承接"
                    "义务须同动作终结旧行——带 --supersedes "
                    f"{','.join(str(r['id']) for r in live)} 落行，"
                    "或显式 --idem 明示确属不同事项，或先关旧行；"
                    "只落新行会留旧行 ready 久未动")
    if idem_explicit or supersedes:
        return None
    if kind == "check":
        live = [r for r in rows or ()
                if r.get("state") != "done"
                and (r.get("kind") or "") == "check"
                and teamlib.normalize_ref(r.get("ref") or "") == nref]
        if len(live) >= CHECK_OPEN_LIMIT:
            ids = "、".join(f"#{r['id']}" for r in live)
            return (f"卡点去重（ops#692）：ref {nref} 已有未结检查行 "
                    f"{ids}，状态未变不派生新检查行——催原行、举证"
                    "状态已变化，或走脱离动作 team escape <行号> "
                    "--mode waive|decide|close --reason <证据链接>；"
                    "确属不同卡点请带显式 --idem 区分，或 "
                    "--supersedes 取代旧行")
    if owner and owner != "pool":
        live = [r for r in rows or ()
                if r.get("state") != "done"
                and r.get("owner") == owner
                and teamlib.normalize_ref(r.get("ref") or "") == nref]
        if len(live) >= OWNER_OPEN_LIMIT:
            ids = "、".join(f"#{r['id']}" for r in live)
            return (f"卡点去重（ops#692）：{owner} 名下 ref {nref} "
                    f"已有未结行 {ids}，同卡点不再堆指名行——催原行、"
                    "举证状态已变化，或走脱离动作 team escape "
                    "<行号> --mode waive|decide|close --reason "
                    "<证据链接>；确属不同事项请带显式 --idem 区分，"
                    "或 --supersedes 取代旧行")
    return None


def reminder_count(rows, broadcast_row, member):
    """提醒次数：同 ref、owner=被豁免者、非广播行本身的行数
    （指名/处置/接续行都算已提醒过一轮）。"""
    nref = teamlib.normalize_ref(broadcast_row.get("ref") or "")
    return sum(1 for r in rows or ()
               if r.get("id") != broadcast_row.get("id")
               and r.get("owner") == member
               and teamlib.normalize_ref(r.get("ref") or "") == nref)


def waive_eligibility(rows, broadcast_row, member, now):
    """广播份额超时豁免门（纯函数）：返回 (ok, [未过项...])。
    条件：广播行带名册、member 在名册且未登记、前置已解锁
    （blocked_by 空）且已登记过半、广播行龄 >= X 小时、
    提醒 >= M 次。X/M 依据见模块头。"""
    fails = []
    if not teamlib.is_broadcast(broadcast_row):
        return False, ["非广播行，无份额可豁免"]
    roster = teamlib.broadcast_roster(broadcast_row)
    if not roster:
        return False, ["广播行无 roster 名册（旧口径），不走超时豁免"]
    if member not in roster:
        fails.append(f"{member} 不在名册 {'、'.join(roster)} 内")
    elif member not in teamlib.broadcast_missing(broadcast_row):
        fails.append(f"{member} 份额已登记/已豁免，无须豁免")
    if broadcast_row.get("blocked_by"):
        fails.append("广播行 blocked_by 未空，前置未合入/未解锁，"
                     "不豁免（全员在等前置不是单点卡死）")
    done_n = len(teamlib.broadcast_shares_done(broadcast_row))
    if roster and done_n * 2 <= len(roster):
        fails.append(f"已登记份额 {done_n}/{len(roster)} 未过半，"
                     "前置可用性未证，不豁免")
    age = now - _row_time(broadcast_row)
    if age < WAIVE_AFTER_SEC:
        fails.append(f"广播行龄 {age // 60} 分钟未满超时豁免门 "
                     f"{WAIVE_AFTER_SEC // 3600} 小时")
    rem = reminder_count(rows, broadcast_row, member)
    if rem < WAIVE_MIN_REMINDERS:
        fails.append(f"提醒 {rem} 次未满 {WAIVE_MIN_REMINDERS} 次"
                     "（先落指名行提醒，提醒通道试过再豁免）")
    return not fails, fails


def valid_member(name):
    return bool(re.fullmatch(teamlib.MEMBER_SHAPE, name or ""))


# ---------- 脱离动作实现（命令层只解析调度，本处单点） ----------

def _escape_validate(me, mode, member, reason, confirm, error):
    if confirm and mode:
        raise error("escape refused: --confirm 与 --mode 互斥"
                    "（提议与确认分两步、双人确认）")
    if confirm:
        return
    if mode not in ESCAPE_MODES:
        raise error("escape refused: --mode 须为 "
                    f"{'|'.join(ESCAPE_MODES)}"
                    "（或 --confirm 确认既有提议）")
    if not reason.startswith(("http://", "https://")):
        raise error("escape refused: 提议须带 --reason <证据链接>"
                    "（http(s) URL），无出处不脱离")
    if mode == "waive":
        if not valid_member(member):
            raise error("escape refused: --mode waive 须 "
                        "--member baiN 指明被豁免者")
        if member == me:
            raise error("escape refused: 被豁免者不得自提议豁免"
                        "（双人确认代替中心批准，须另一成员发起）")
    elif member:
        raise error(f"escape refused: --mode {mode} 不带 --member"
                    "（--member 只用于 waive）")


def _escape_propose(rows, r, meta, me, t, mode, member, reason,
                    error):
    proposer = meta.get("escape_proposal_by", "")
    if meta.get("escape_proposal_mode") and proposer != me:
        raise error(f"#{r['id']} 已有脱离提议（mode="
                    f"{meta['escape_proposal_mode']} by {proposer}），"
                    "等另一成员 --confirm 生效；发起人本人可重提议"
                    "改口径，他人不得覆盖")
    if mode == "waive":
        ok, fails = waive_eligibility(rows, r, member, t)
        if not ok:
            raise error("escape refused: 豁免门未过："
                        + "；".join(fails))
    meta["escape_proposal_mode"] = mode
    meta["escape_proposal_by"] = me
    meta["escape_proposal_at"] = str(t)
    meta["escape_proposal_reason"] = reason
    if member:
        meta["escape_proposal_member"] = member
    else:
        meta.pop("escape_proposal_member", None)
    r["meta"] = teamlib.fmt_meta(meta)
    r["updated"] = t
    return {r["id"]}, None, []


def _escape_waive(rows, r, meta, me, t, pmember, preason, error,
                  archived_ids):
    # 确认时复核豁免门：提议后状态变化（份额已登记等）不许凭
    # 旧提议硬豁免。
    ok, fails = waive_eligibility(rows, r, pmember, t)
    if not ok:
        raise error("escape refused: 确认时豁免门未过："
                    + "；".join(fails) + "（提议保留）")
    cur = set(teamlib._member_list(meta.get("shares_waived", "")))
    meta["shares_waived"] = ",".join(sorted(
        cur | {pmember}, key=teamlib.member_sort_key))
    meta["waived_by"] = me
    meta["waived_at"] = str(t)
    meta["waive_reason"] = preason
    nid = teamlib.next_row_id(rows, archived_ids)
    title = f"[补办] {pmember} 广播份额补办（#{r['id']} escape 豁免后承接）"
    new_row = {
        "id": nid, "owner": pmember, "state": "ready",
        "blocked_by": [], "lease_until": 0, "gen": 1,
        "ref": teamlib.normalize_ref(r.get("ref") or ""),
        "title": teamlib.clean_field(title), "updated": t,
        "kind": "work", "src": "", "due": 0, "holder": "",
        "meta": teamlib.fmt_meta({
            "escape_followup_from": str(r["id"]),
            "escape_member": pmember, "created_at": str(t),
            "idem": teamlib.obligation_key(
                pmember, r.get("ref") or "", title, "work")}),
        "branch": "",
        "next": (f"办完本人份额后回帖登记；广播行 #{r['id']} "
                 "已走 escape 豁免，本行是唯一承接行，"
                 "不再另落指名/检查行"),
        "wo": r.get("wo") or ""}
    teamlib.with_origin_meta(new_row, t)
    rows.append(new_row)
    meta["escape_followup_row"] = str(nid)
    # 同卡点堆积销账：同 ref 未结指名行（owner=被豁免者）与未
    # 认领检查行一并 done 指向补办行；doing 检查行已被认领者
    # 接手，不抢。
    changed, closed = {r["id"]}, []
    nref = teamlib.normalize_ref(r.get("ref") or "")
    for x in rows:
        if (x["id"] in (r["id"], nid) or x["state"] == "done"
                or not nref
                or teamlib.normalize_ref(x.get("ref") or "") != nref
                or not (x.get("owner") == pmember
                        or ((x.get("kind") or "") == "check"
                            and x["state"] == "ready"))):
            continue
        x["state"] = "done"
        x["lease_until"] = 0
        x["holder"] = ""
        x["gen"] = int(x.get("gen") or 1) + 1
        x["updated"] = t
        xm = teamlib.parse_meta(x.get("meta") or "")
        xm["escape_superseded_by"] = str(nid)
        xm["escape_closed_at"] = str(t)
        x["meta"] = teamlib.fmt_meta(xm)
        x["next"] = f"escape 豁免销账，承接补办行 #{nid}"
        changed.add(x["id"])
        closed.append(x["id"])
    if closed:
        meta["escape_closed_rows"] = ",".join(
            str(i) for i in sorted(closed))
    r["meta"] = teamlib.fmt_meta(meta)
    if not teamlib.broadcast_missing(r):
        r["state"] = "done"
        r["lease_until"] = 0
        r["holder"] = ""
        r["gen"] = int(r.get("gen") or 1) + 1
    return changed, new_row, closed


def _escape_decide(rows, r, meta, me, t, proposer, preason,
                   archived_ids):
    # 当事人面：行 owner＋提议人＋广播缺席名册。
    # 广播行 owner=pool 时，整行去留裁定直接改变缺席成员的
    # 份额状态，缺席者即事项当事人（《裁决授权》池裁当事人
    # 不可认领）；parties 并入 broadcast_missing 后，claim 门
    # decide_block 读同一 parties 名单机械拦截，不另写判据。
    # 非广播行 broadcast_missing 为 []，口径不变。
    parties = []
    for p in (r.get("owner"), proposer,
              *teamlib.broadcast_missing(r)):
        if p and valid_member(p) and p not in parties:
            parties.append(p)
    if not parties:
        parties = [proposer]
    # 去重：已有同 ref、
    # 同 parties 未结 decide 行（裁定面已在）不新建并行
    # 双裁行，提议转 escape_decide_row 指向既有行；proposal
    # meta 由 _escape_confirm 统一清。
    nref = teamlib.normalize_ref(r.get("ref") or "")
    for x in rows:
        if x["id"] == r["id"] or x["state"] == "done" \
                or (x.get("kind") or "") != "decide" \
                or teamlib.normalize_ref(x.get("ref") or "") != nref:
            continue
        xp = teamlib._member_list(teamlib.parse_meta(
            x.get("meta") or "").get("parties", ""))
        if set(xp) == set(parties):
            meta["escape_decide_row"] = str(x["id"])
            return {r["id"]}, None, []
    nid = teamlib.next_row_id(rows, archived_ids)
    title = f"[裁定] #{r['id']} 卡点脱离裁定（escape decide）"
    new_row = {
        "id": nid, "owner": "pool", "state": "ready",
        "blocked_by": [], "lease_until": 0, "gen": 1,
        "ref": teamlib.normalize_ref(r.get("ref") or ""),
        "title": teamlib.clean_field(title), "updated": t,
        "kind": "decide", "src": me, "due": t + 24 * 3600,
        "holder": "",
        "meta": teamlib.fmt_meta({
            "parties": ",".join(parties), "no_default": "1",
            "escape_decide_from": str(r["id"]),
            "escape_reason": preason, "created_at": str(t),
            "idem": teamlib.obligation_key(
                "pool", r.get("ref") or "", title, "decide")}),
        "branch": "",
        "next": (f"24h 内非当事人认领裁定 #{r['id']} 卡点"
                 f"（当事人回避 {'、'.join(parties)}）；"
                 "到期无人认领升级提示、无默认翻转；"
                 f"证据 {preason}"),
        "wo": r.get("wo") or ""}
    teamlib.with_origin_meta(new_row, t)
    rows.append(new_row)
    meta["escape_decide_row"] = str(nid)
    return {r["id"]}, new_row, []


def _escape_confirm(rows, r, meta, me, t, error, archived_ids):
    pmode = meta.get("escape_proposal_mode", "")
    if pmode not in ESCAPE_MODES:
        raise error(f"#{r['id']} 无脱离提议可确认（先 team escape "
                    f"{r['id']} --mode waive|decide|close "
                    "--reason <证据链接> 发起提议）")
    proposer = meta.get("escape_proposal_by", "")
    pmember = meta.get("escape_proposal_member", "")
    preason = meta.get("escape_proposal_reason", "")
    if me == proposer:
        raise error("escape refused: 发起人不得自确认"
                    "（双人确认，须另一成员 --confirm）")
    if pmode == "waive" and me == pmember:
        raise error("escape refused: 被豁免者不得自确认豁免"
                    "（双人确认，须第三方成员 --confirm）")
    if pmode == "waive":
        changed, new_row, closed = _escape_waive(
            rows, r, meta, me, t, pmember, preason, error,
            archived_ids)
    elif pmode == "decide":
        changed, new_row, closed = _escape_decide(
            rows, r, meta, me, t, proposer, preason, archived_ids)
    else:  # close 带披露关闭
        r["state"] = "done"
        r["lease_until"] = 0
        r["holder"] = ""
        r["gen"] = int(r.get("gen") or 1) + 1
        meta["escape_closed"] = "1"
        meta["escape_closed_by"] = me
        meta["escape_closed_at"] = str(t)
        meta["escape_close_reason"] = preason
        changed, new_row, closed = {r["id"]}, None, []
    for k in ("escape_proposal_mode", "escape_proposal_by",
              "escape_proposal_at", "escape_proposal_reason",
              "escape_proposal_member"):
        meta.pop(k, None)
    meta["escape_mode"] = pmode
    meta["escape_proposed_by"] = proposer
    meta["escape_confirmed_by"] = me
    meta["escape_confirmed_at"] = str(t)
    meta["escape_reason"] = preason
    if pmember:
        meta["escape_member"] = pmember
    r["meta"] = teamlib.fmt_meta(meta)
    r["updated"] = t
    return changed, new_row, closed


def escape_command(me, tid, mode="", member="", reason="",
                   confirm=False, *, begin, transact_rows,
                   writes_of, error, archived_ids):
    """脱离动作：任一成员发起提议、另一成员确认生效（双人确
    认代替中心批准；发起人不得自确认、被豁免者不得自提议/
    自确认）。waive 广播份额超时豁免（豁免门见
    waive_eligibility；生效后份额记豁免、欠的动作转被豁免者
    名下补办行、堆积行销账指向补办行、名册齐广播行关行）；
    decide 落 pool 裁定行（当事人回避、到期 24h、无默认翻
    转）；close 带披露关闭。提议与生效全留痕 meta，可回滚依
    据即 meta＋reason 证据链接。写板经命令层注入的事务单点。"""
    mode = (mode or "").strip()
    member = (member or "").strip()
    reason = (reason or "").strip()
    _escape_validate(me, mode, member, reason, confirm, error)
    t = begin(me)

    def fn(rows, stamps, shas):
        stamps[me] = t
        r = {x["id"]: x for x in rows}.get(tid)
        if r is None:
            raise error(f"板行 #{tid} 不存在（活板无此行；核行号，"
                        "或 team find <ref/关键词> 查行）")
        if r["state"] == "done":
            raise error(f"#{tid} 已 done，无卡点可脱离")
        meta = teamlib.parse_meta(r.get("meta") or "")
        if confirm:
            changed, new_row, closed = _escape_confirm(
                rows, r, meta, me, t, error, archived_ids)
            how = "confirmed"
        else:
            changed, new_row, closed = _escape_propose(
                rows, r, meta, me, t, mode, member, reason, error)
            how = "proposed"
        writes = writes_of(rows, shas, changed)
        if new_row is not None:
            writes = writes + [(new_row, None)]
        return writes, (r, how, new_row, closed)

    (r, how, new_row, closed), _, _ = transact_rows(
        fn, f"team escape #{tid} by {me}")
    if how == "proposed":
        print(f"escape proposed #{r['id']} mode={mode} by {me}"
              + (f" member={member}" if member else "")
              + f"：另一成员 team escape {tid} --confirm 生效"
              "（双人确认，发起人/被豁免者不得自确认）")
    else:
        print(f"escape confirmed #{r['id']} state={r['state']} "
              f"by {me}"
              + (f"；新行 #{new_row['id']} owner={new_row['owner']}"
                 f" kind={new_row['kind']}" if new_row else "")
              + (f"；堆积行销账 "
                 f"{'、'.join('#' + str(i) for i in closed)}"
                 if closed else ""))
    return 0




# 等待声明词表（出处见 rules.registry）：外部产出同义词、转交巡扫跟进、保持 open 不销、等管理员/账号侧通道、交/升级主聊天定路径，一并拦截指路 gate。等待不合法：不许用时间挂活，散文等待声明一律拒。
_WAIT_NEXT_RE = re.compile(
    r"(等|待)[^，。；]{0,16}(确认|回复|答复|回答|反馈)|等对方|等外部|(跟进|催办|复核)归[^，。；]{0,16}巡扫|保持\s*open\s*不销|巡扫按年龄|不设[^，。；]{0,8}到期"
    r"|无(此|该|管理员|账号侧)?通道|无(管理员)?(权限|凭据)|须[^，。；]{0,12}(管理员|账号侧)[^，。；]{0,8}(通道|权限|凭据)"
    r"|交(主聊天|bai0|用户)[^，。；]{0,8}定[^，。；]{0,8}(路径|执行)|等(管理员|账号侧|主聊天|用户裁定)|待(管理员|账号侧|主聊天)|预期等待\s*(至|到|：|:)|升级(主聊天|bai0)[^，。；]{0,8}定[^，。；]{0,8}(路径|执行)|到期(未执行|未终结|动作)|续期须[^，。；]{0,8}新证据")


SYSTEM_ESCAPE_PROPOSER = "patrol"


def _iso_epoch(s):
    """GitHub ISO8601（...Z）-> epoch；坏值/缺失返回 None。"""
    if not s:
        return None
    from datetime import datetime, timezone
    try:
        return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
                   .replace(tzinfo=timezone.utc).timestamp())
    except (ValueError, TypeError):
        return None


def _merged_review_auto_close(row, meta, closed_epoch):
    """存量审查行自动收尾判据（板行 10798）：行落行时刻
    （meta created_at）不晚于 PR 合入时刻、且非合入后补审
    （标题含补审或 meta post_merge_review 标记）者，义务随
    合入消解可自动 done；落行晚于合入者是补审/证据锚义务，
    不进候选；时刻缺失 fail-safe 只提议不自动关。"""
    if not closed_epoch:
        return False
    v = str(meta.get("created_at") or "")
    if not v.isdigit() or int(v) > closed_epoch:
        return False
    if meta.get("post_merge_review"):
        return False
    return "补审" not in (row.get("title") or "")


def merged_review_escape_candidates(rows, gh_by_ref):
    """审查行 ref 合入后收尾候选单点（出处见
    rules.registry）：kind=review/re-review、owner=pool、
    state=ready、ref 为 PR 且已 merged、尚无既有提议、非证据
    锚行。合入前存量行 auto_close=True 由 patrol 自动 done
    （板行 10798）；合入后落行（补审/证据锚）不进候选保留
    义务；时刻缺失只提议。closed 未合入/doing 不派生。"""
    out = []
    for r in sorted(rows or (), key=lambda x: x["id"]):
        ref = r.get("ref") or ""
        st = (gh_by_ref or {}).get(ref)
        meta = teamlib.parse_meta(r.get("meta") or "")
        if ((r.get("kind") or "") not in ("review", "re-review")
                or r.get("owner") != "pool" or r.get("state") != "ready"
                or not st or not st.get("merged") or not st.get("is_pr")
                or meta.get("escape_proposal_mode")
                or meta.get("ref_anchor") == "evidence"):
            continue
        closed_epoch = _iso_epoch(
            st.get("closed_at") or st.get("merged_at") or "")
        v = str(meta.get("created_at") or "")
        if closed_epoch and v.isdigit() \
                and int(v) > closed_epoch:
            continue  # 合入后补审/证据锚：义务存活，不收尾
        target = teamlib.ref_target(ref)
        if target is not None:
            out.append({"row_id": r["id"], "ref": ref, "pr_url":
                        f"https://github.com/{target[0]}/pull/{target[1]}",
                        "auto_close": _merged_review_auto_close(
                            r, meta, closed_epoch)})
    return out


def derive_merged_review_escape(board_dir, candidates, now):
    """合入后审查行收尾（出处见 rules.registry）：auto_close
    存量行（合入前落行、非补审）自动置 done 并 meta 留痕
    merged_review_auto_closed（板行 10798，防 claim 硬拒
    样本 10808 类存量行占池）；其余落 escape close 系统
    提议、第二名成员 --confirm 才生效。落笔前重读板面复核
    仍 pool ready 审查行且无既有提议，幂等不覆盖人工提议。"""
    actions = []
    rows = {r["id"]: r for r in teamlib.load_board_dir(board_dir)}
    for cand in candidates or ():
        rid, r = cand.get("row_id"), rows.get(cand.get("row_id"))
        if r is None:
            actions.append({"action": "missing", "row_id": rid}); continue
        meta = teamlib.parse_meta(r.get("meta") or "")
        if meta.get("escape_proposal_mode"):
            actions.append({"action": "exists", "row_id": rid, "mode": meta["escape_proposal_mode"],
                            "by": meta.get("escape_proposal_by", "")}); continue
        if ((r.get("kind") or "") not in ("review", "re-review")
                or r.get("owner") != "pool" or r.get("state") != "ready"):
            actions.append({"action": "skipped", "row_id": rid}); continue
        if cand.get("auto_close"):
            meta.update(merged_review_auto_closed=str(now),
                        merged_review_auto_closed_reason=
                        cand.get("pr_url") or "")
            r["meta"], r["updated"] = teamlib.fmt_meta(meta), now
            r["state"] = "done"
            _write_board_row(board_dir, r)
            actions.append({"action": "auto_closed",
                            "row_id": rid, "ref": cand.get("ref"),
                            "reason": cand.get("pr_url")})
            continue
        meta.update(escape_proposal_mode="close",
                    escape_proposal_by=SYSTEM_ESCAPE_PROPOSER,
                    escape_proposal_at=str(now),
                    escape_proposal_reason=cand.get("pr_url") or "")
        meta.pop("escape_proposal_member", None)
        r["meta"], r["updated"] = teamlib.fmt_meta(meta), now
        _write_board_row(board_dir, r)
        actions.append({"action": "proposed", "row_id": rid, "ref": cand.get("ref"),
                        "reason": cand.get("pr_url")})
    return actions


def note_next_wait_guard(next_step, blocked_by, via="note"):
    """自由文本 next 等待声明门：next 写明在等外部确认/回复
    却无机读依赖表达（blocked_by）时返回拒绝文案，否则
    None。等待不合法：不许登记时间等待，散文等待对巡查
    不可见、与可行动静默同形；当场二选一：gate 挂
    blocked_by 写明等谁、或改写为现在能做的可行动步。"""
    if not next_step or not _WAIT_NEXT_RE.search(next_step):
        return None
    if blocked_by:
        return None
    return ("next 含等待声明但无机读依赖表达：等待不合法，"
            "不许用时间挂活——请二选一：team gate 挂 "
            "blocked_by 写明等谁、或把 next 改写为现在能做"
            "的可行动步；散文等待巡查看不见、会逐轮再生"
            "久未动归因行")


def write_next_guarded(row, next_step, via="note",
                       error=ValueError):
    """next 落写单点：先过等待声明门，再 clean 写 row["next"]；
    next_step 为 None 时不写。note/progress 两入口共用此单点，
    防散文等待经异入口再生。"""
    msg = note_next_wait_guard(next_step, row.get("blocked_by"),
                               via=via)
    if msg:
        raise error(msg)
    if next_step is not None:
        row["next"] = teamlib.clean_field(next_step)


# ---------- 久未更新归因＋修工具回路（出处见 rules.registry） ----------
# 检测端现成（teamgraph stale_entity/stale_unblocked、patrol
# 自动落 pool 行），本段是其下游单点：归因类别表、机读签名、
# 两段义务文案、归因登记校验、按类计数。处置终点是工具被改
# 掉，不是原单动起来——原单恢复更新只标注消解、不关归因行；
# 「某人忘了」不是归因终点，人会忘说明工具缺提醒/自动流转。
# 同类已归因且修复在办的后续命中只并入计数（patrol 落行层
# 消费本签名＋gap_category），同一轮次同签名同 ref 的批量
# 命中并入本轮首落行（首行未归因窗口不逐行繁殖），修复落地
# 后同签名再命中落新行并引用上次（recurrence_of），重复处置
# 不改变状态即没修好
# （EXP-0017）。归因行自己久未更新同样被 stale_unblocked
# 命中（teamgraph 自指一层，深度 meta attribution_depth 封顶
# 防套娃繁殖），不另设人工巡查保回路。

ATTRIBUTION_CATEGORIES = ("stale_entity", "stale_unblocked")

# 归因类别表（认领者归因落点，team note --gap-category 登记）：
# 键为机读类别，值为人读缺口。external_blocked 是唯一「工具
# 无缺口」出口，须同时证明阻塞已被工具正确表达（blocked_by
# 已挂、到期动作已写），否则仍是 missing_dependency。
GAP_CATEGORIES = {
    "missing_state": "缺一个状态（卡住形态在工具里无处安放）",
    "missing_transition": "缺一次转换（状态在、流转不过去）",
    "missing_derivation": "缺一个自动派生（义务没被事实派生出来）",
    "missing_exit": "缺一个出口（无脱离/关闭/改派路径）",
    "missing_dependency": "缺依赖表达（只能靠人记着等谁）",
    "missing_reminder": "缺提醒或自动流转（人会忘、工具没敲/没推）",
    "external_blocked": "工具无缺口、真实外部阻塞且已被正确表达",
}

ATTRIBUTION_DUTY = (
    "两段活（ops#803）：①归因——查清为什么久未更新，结论必须"
    "落到工具缺口层（缺状态/转换/自动派生/出口/依赖表达/"
    "提醒自动流转），「某人忘了看/忘了更新」不是归因终点；"
    "归因后同动作登记机读类别 team note <本行号> "
    "--gap-category <类别> --gap-evidence <归因帖链接>（类别表："
    + "、".join(GAP_CATEGORIES) + "）。②修工具——按归因修协作"
    "工具本身（team/文员/模板/规矩承载方式），修复走正常池审"
    "落地；只把原单催动、只修原单本身不算完成本行。关行条件："
    "工具修复已落地并回帖引 PR/合入证据；或归因证明工具无缺口、"
    "属真实外部阻塞且已被工具正确表达（blocked_by 已挂、到期"
    "动作已写，类别登记 external_blocked）。原单恢复更新不构成"
    "关行证据（patrol 只标注消解、不自动收尾本行）；禁止自动"
    "评论/刷 updated 销账。")


# 归因行判读单点在 boardactivity（fix_inflight 同源消费，
# 本模块再导出供既有调用点不变；出处见 rules.registry）。
is_attribution_row = boardactivity.is_attribution_row


def stale_signature(finding):
    """久未更新机读签名（同类判定代理，归因前可算）：类别＋形态。stale_entity
    分单/PR 与有无静默可行动行（无行＝覆盖/派生缺口形态，有行静默＝流转/
    提醒缺口形态）；stale_unblocked 分池行无人认领/指名行静默/bai0 队列
    静默/归因行自指。bai0 单列：其行豁免回收与 SLA、单通道绑定行只能
    排队，混签会错引复发形态。签名只作去重并入与复发计数的同类代理，
    归因类别以认领者登记的 gap_category 为准，两者不互相冒充。"""
    f = finding or {}
    cat = f.get("category") or ""
    if cat == "stale_entity":
        kind = f.get("entity_kind") or "issue"
        shape = ("actionable-silent" if f.get("stale_row_ids")
                 else "no-actionable-row")
        return f"stale_entity:{kind}:{shape}"
    if cat == "stale_unblocked":
        if f.get("attribution_row"):
            return "stale_unblocked:attribution-row"
        owner = f.get("owner") or ""
        return {"pool": "stale_unblocked:pool-unclaimed",
                "bai0": "stale_unblocked:bai0-queue-silent"}.get(
                    owner, "stale_unblocked:named-owner-silent")
    return ""


def note_gap(meta, category, evidence, error, now=0):
    """team note 归因登记校验＋落 meta：类别与证据
    双件同给，类别须在 GAP_CATEGORIES 表内，证据须 http(s)
    链接（归因帖）；同给空串清除。登记即同类去重并入与复发
    引用的机读依据，无登记的归因不算落到工具缺口层。"""
    if (category is None) != (evidence is None):
        raise error('note --gap-category 与 --gap-evidence 须同给'
                    '（归因类别＋归因帖链接双件；同给空串清除）')
    if category is None:
        return meta
    if bool(category) != bool(evidence):
        raise error('note --gap-category 与 --gap-evidence 须同为'
                    '空串（清除）或同为非空合法值')
    if category and category not in GAP_CATEGORIES:
        raise error(
            f'note --gap-category 非法：{category!r}（须为 '
            + "/".join(GAP_CATEGORIES) + '）')
    if evidence and not evidence.startswith(("http://", "https://")):
        raise error('note --gap-evidence 须为归因帖 http(s) 链接')
    if category:
        meta["gap_category"] = category
        meta["gap_evidence"] = evidence
        if now:
            meta["gap_at"] = str(now)
    else:
        for k in ("gap_category", "gap_evidence", "gap_at"):
            meta.pop(k, None)
    return meta


def attribution_counts(rows):
    """归因行按签名/归因类别计数（同类复发能
    按归因类别计数，修复落地后对应类别复发应可见下降）。
    返回 {by_signature, by_gap_category, recurrence}，只数
    归因行；hit_count 并入计数计入 by_signature 的 hits。"""
    by_sig, by_gap, recurrence = {}, {}, 0
    for r in rows or ():
        if not is_attribution_row(r):
            continue
        meta = teamlib.parse_meta(r.get("meta") or "")
        sig = meta.get("stale_signature") or "(未签名存量)"
        slot = by_sig.setdefault(sig, {"rows": 0, "open": 0,
                                       "hits": 0})
        slot["rows"] += 1
        if r.get("state") != "done":
            slot["open"] += 1
        try:
            slot["hits"] += max(1, int(meta.get("hit_count") or 1))
        except ValueError:
            slot["hits"] += 1
        gap = meta.get("gap_category") or "(未归因)"
        by_gap[gap] = by_gap.get(gap, 0) + 1
        if meta.get("recurrence_of"):
            recurrence += 1
    return {"by_signature": by_sig, "by_gap_category": by_gap,
            "recurrence": recurrence}


ATTRIBUTION_ACTION = (
    "认领归因＋修工具（出处见 rules.registry，不是催办）："
    "归因到工具缺口层并登记 gap_category，修工具走池审落地；"
    "原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账")


def attribution_self_trigger(row):
    """归因行自指判据：归因行自己久未更新同样被行级检测命中，
    深度封顶一层（meta attribution_depth>=1 不再自触发），
    防无人认领套娃繁殖；存量归因行无深度标按 0 层计。"""
    if not is_attribution_row(row):
        return False
    depth = teamlib.parse_meta(row.get("meta") or "").get(
        "attribution_depth") or "0"
    return not (depth.isdigit() and int(depth) >= 1)


def _write_board_row(board_dir, row):
    import os
    os.makedirs(board_dir, exist_ok=True)
    with open(os.path.join(board_dir, f"{row['id']}.tsv"),
              "w", encoding="utf-8") as fh:
        fh.write(teamlib.dump_row(row))


def _hit_segment(finding):
    """一次命中的分段身份：对象更新时刻/静默起算。同段重复
    检出是同一次命中不重复计数，新段才是新命中/复发。"""
    return str(finding.get("entity_updated_at")
               or finding.get("since") or "")


def merge_attribution_hit(board_dir, row, key, finding, now):
    """同类命中并入既有归因行计数：hit_count 只按新分段/新
    并入键递增，同段每轮巡查不 churn 板面；merged_hits 记
    key@segment 去重封顶 50。返回是否写板。"""
    meta = teamlib.parse_meta(row.get("meta") or "")
    seg = _hit_segment(finding)
    tag = f"{key}@{seg}"
    merged = [x for x in (meta.get("merged_hits") or "").split(",")
              if x]
    own_seg = str(meta.get("entity_updated_at")
                  or meta.get("since") or "")
    is_own = (row.get("src") or "").endswith(":" + key)
    if tag in merged or (is_own and seg and seg == own_seg
                         and not meta.get("resolved_at")):
        return False
    try:
        meta["hit_count"] = str(int(meta.get("hit_count") or 1) + 1)
    except ValueError:
        meta["hit_count"] = "2"
    meta["merged_hits"] = ",".join((merged + [tag])[-50:])
    keys = [x for x in (meta.get("merged_keys") or "").split(",")
            if x]
    if not is_own and key not in keys:
        keys = (keys + [key])[-50:]
        meta["merged_keys"] = ",".join(keys)
    if keys:
        # 并入清单披露到 next 呈现面：只存 meta 认领者看不见，
        # 合并即隐藏、无从逐个核异类。后缀整段替换不叠加，
        # 宿主原 next 前缀保留。
        base = re.sub(r"；同类并入命中\[[^\]]*\][^；]*", "",
                      row.get("next") or "")
        row["next"] = (base + "；同类并入命中["
                       + ",".join(keys)
                       + "]归因须逐个核、异类拆行")
    meta["last_detected_at"] = str(now)
    meta.pop("resolved_at", None)
    row["meta"] = teamlib.fmt_meta(meta)
    _write_board_row(board_dir, row)
    return True

def attribution_handle(board_dir, rows, live_checks, key, finding,
                       now, merged_host_ids, archive_rows=()):
    """归因类命中落行前处置（出处见 rules.registry）：同键活行/
    已并入键/同签名已登记活行/同轮同 ref 并入，同键 done
    归因行抑制窗内不重复派生；返回动作或 None（照常落行）。"""
    if key in live_checks:
        row0 = live_checks[key]
        merged = merge_attribution_hit(board_dir, row0, key,
                                       finding, now)
        return {"action": "merged" if merged else "exists",
                "ref": key, "row_id": row0["id"]}
    # 已并入某活宿主的键跨轮次仍归该宿主：宿主未归因时
    # 下一轮不得为已并入键再落行，否则同批合并只撑一轮。
    merged_host = next(
        (r for r in rows if r["state"] != "done"
         and is_attribution_row(r)
         and key in (teamlib.parse_meta(r.get("meta") or "")
                     .get("merged_keys") or "").split(",")), None)
    if merged_host is not None:
        merge_attribution_hit(board_dir, merged_host, key,
                              finding, now)
        merged_host_ids.add(merged_host["id"])
        return {"action": "merged", "ref": key,
                "row_id": merged_host["id"]}
    prev = boardactivity.fix_inflight_suppression(
        rows, archive_rows, key, finding, now)
    if prev is not None:
        return {"action": "suppressed_fix_inflight", "ref": key,
                "row_id": prev}
    sig = stale_signature(finding)

    def _host_rank(r):
        if r["state"] == "done" or not is_attribution_row(r):
            return None
        meta = teamlib.parse_meta(r.get("meta") or "")
        if meta.get("stale_signature") != sig:
            return None
        if meta.get("gap_category"):
            return 0
        same_round = meta.get("detected_at") == str(now)
        same_ref = finding.get("ref") and r.get("ref") == finding["ref"]
        if same_round and (sig.endswith("bai0-queue-silent") or same_ref):
            return 1
        return None

    hosts = [(rank, r) for r in rows
             if (rank := _host_rank(r)) is not None]
    host = min(hosts, key=lambda t: t[0])[1] if hosts else None
    if host is None:
        return None
    merge_attribution_hit(board_dir, host, key, finding, now)
    merged_host_ids.add(host["id"])
    return {"action": "merged", "ref": key, "row_id": host["id"]}


def apply_recurrence(rows, archive_rows, prev, meta, nxt):
    """复发引用：同键上次归因行优先，否则同签名最近已 done
    归因行（修复落地后同类再命中＝上次修复无效，行内引用
    上次类别与证据）。返回 (meta, nxt)。"""
    rec = prev
    if rec is None:
        sig = meta.get("stale_signature") or ""
        done_attr = [
            r for r in list(rows) + list(archive_rows or ())
            if r.get("state") == "done" and is_attribution_row(r)
            and sig and teamlib.parse_meta(r.get("meta") or "")
                .get("stale_signature") == sig]
        rec = max(done_attr, key=lambda r: r["id"], default=None)
    if rec is None:
        return meta, nxt
    rec_meta = teamlib.parse_meta(rec.get("meta") or "")
    try:
        rec_n = int(rec_meta.get("recurrence_n") or 0) + 1
    except ValueError:
        rec_n = 1
    meta["recurrence_of"] = str(rec["id"])
    meta["recurrence_n"] = str(rec_n)
    if rec_meta.get("gap_category"):
        meta["prev_gap_category"] = rec_meta["gap_category"]
    nxt += (f"；复发（第 {rec_n} 次）：上次同类归因行 #{rec['id']}"
            + (f"（归因类别 {rec_meta['gap_category']}，证据 "
               f"{rec_meta.get('gap_evidence') or '未登记'}）"
               if rec_meta.get("gap_category") else "")
            + "已 done 后同类再命中，视为上次修复无效，归因须答"
              "上次为什么没挡住")
    return meta, nxt


def annotate_resolved(board_dir, row, now, merged_host_ids):
    """对象消解只标注 resolved_at 一次不关归因行（原单恢复
    更新不构成关行证据）；本轮刚并入命中的宿主行未消解。
    返回是否标注。"""
    if row["id"] in merged_host_ids:
        return False
    meta = teamlib.parse_meta(row.get("meta") or "")
    if meta.get("resolved_at"):
        return False
    meta["resolved_at"] = str(now)
    row["meta"] = teamlib.fmt_meta(meta)
    _write_board_row(board_dir, row)
    return True


def attribution_count_lines(findings):
    """巡查收件箱归因计数段：本轮命中按机读签名计数，与归因
    行 meta hit_count/gap_category 同口径复算。"""
    attr = [f for f in findings or ()
            if f.get("category") in ATTRIBUTION_CATEGORIES]
    if not attr:
        return []
    counts = {}
    for f in attr:
        sig = stale_signature(f)
        counts[sig] = counts.get(sig, 0) + 1
    lines = ["", "## 久未更新归因计数", ""]
    lines += [f"- {sig} ×{counts[sig]}" for sig in sorted(counts)]
    queue_n = sum(1 for f in findings or ()
                  if f.get("queue_aggregated"))
    if queue_n:
        lines.append(f"- pool 队列同根因聚合 ×{queue_n}"
                     "（一条聚合义务承接，不逐行派生归因行）")
    lines.append("- 处置终点是修工具：归因行不因原单更新自动"
                 "收尾，同类已归因在办只并入计数，修复后复发"
                 "落新行引用上次。")
    return lines


def note_gap_row(meta, row, category, evidence, error, now=0):
    """归因登记行级门：只许归因行登记 gap_category。"""
    if category and not is_attribution_row(row):
        raise error(f"#{row['id']} 不是久未更新归因行（src 非 stale/pool-queue "
                    "且标题无归因标记），--gap-category 只登记归因行")
    return note_gap(meta, category, evidence, error, now=now)
