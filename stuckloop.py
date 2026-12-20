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

import teamlib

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


def add_loop_guard(rows, owner, ref, kind, idem_explicit=False,
                   supersedes=()):
    """生成检查/指名行前的卡点去重门（循环检测）：同 ref 未结检查行已达 CHECK_OPEN_LIMIT，再落
    kind=check 行即拒绝（状态未变不派生新行，催原行或走
    脱离动作）；同 ref+owner 未结行已达 OWNER_OPEN_LIMIT，
    再落指名行即拒绝（防一人名下同卡点堆行，复盘实证 10 行）。显式 --idem 明示不同卡点、或 --supersedes 取代
    旧行者放行。返回拒绝文案或 None。"""
    if idem_explicit or supersedes or not teamlib.normalize_ref(ref or ""):
        return None
    nref = teamlib.normalize_ref(ref)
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
    teamlib.with_origin_meta(new_row)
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
    # 去重（出处见 boardactivity.expected_wait）：已有同 ref、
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
    teamlib.with_origin_meta(new_row)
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




def expected_wait_decide_build(f, now):
    """patrol expected_wait_expired 落行规格 build（出处见
    boardactivity.expected_wait）：pool decide 再裁，
    parties=行 owner 当事人回避、无默认翻转。"""
    rid, owner = f["row_id"], f.get("owner") or ""
    return (f.get("ref") or "ops#692",
            f"[裁定] 板行 #{rid} 预期等待到期再裁（owner {owner}，"
            f"until={f.get('expected_wait_until') or ''} epoch）："
            "非当事人认领裁定续期（新裁定证据）/恢复/改派/豁免，"
            f"证据 {f.get('expected_wait_evidence') or ''}",
            f"24h 内非当事人认领裁定（当事人回避 {owner}）；"
            "到期无人认领升级提示、无默认翻转", "ops#692",
            {"expected_wait_expired": "1",
             "expected_wait_row_id": rid, "parties": owner,
             "no_default": "1",
             "expected_wait_until":
                 f.get("expected_wait_until") or "",
             "expected_wait_evidence":
                 f.get("expected_wait_evidence") or "",
             "detected_at": now})


def note_expected_wait(meta, wait_until, wait_evidence, error):
    """team note 预期等待登记校验＋落 meta（出处见
    boardactivity.expected_wait）：双件同给、同给空串清除。"""
    if (wait_until is None) != (wait_evidence is None):
        raise error('note --wait-until 与 --wait-evidence 须同给'
                    '（预期等待机读呈现双件；同给空串清除）')
    if wait_until is None:
        return meta
    if bool(wait_until) != bool(wait_evidence):
        raise error('note --wait-until 与 --wait-evidence 须同为空串'
                    '（清除）或同为非空合法值，一空一非空不登记')
    if wait_until and (not str(wait_until).isdigit()
                       or int(wait_until) <= 0):
        raise error('note --wait-until 须为到期 epoch 正整数')
    if wait_evidence and not wait_evidence.startswith(
            ("http://", "https://")):
        raise error('note --wait-evidence 须为裁定证据 http(s) 链接')
    if wait_until:
        meta["expected_wait_until"] = str(wait_until)
        meta["expected_wait_evidence"] = wait_evidence
    else:
        meta.pop("expected_wait_until", None)
        meta.pop("expected_wait_evidence", None)
    return meta
