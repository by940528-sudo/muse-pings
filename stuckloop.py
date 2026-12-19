#!/usr/bin/env python3
"""stuckloop — 卡死循环判定与脱离口（by940528-sudo/muse-ops#692）。

复盘对象 ops#674：广播份额 15/16 一小时内齐，唯一缺席者份额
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

广播份额超时豁免门（X/M 按 ops#674 真实时间线定）：
  前置合入 19:41 JST，13/16 份额 20:08 前登记完、15/16
  21:14 齐（正常完成窗约 1.5 小时），缺席者 20:20 已备好
  正文只差本机套用；此后巡查 22:13 起每轮重复处置至次日
  04:44 仍未脱离。X=3 小时（正常窗 2 倍，容忍跨时区/额度
  停顿；按 #674 时间线广播行龄满 3h 约 21:40 后、提醒满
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

# 检查者行为规范（ops#692 第 4 项）：写进巡查收件箱、检查行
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
    """生成检查/指名行前的卡点去重门（ops#692 第 3 项循环
    检测）：同 ref 未结检查行已达 CHECK_OPEN_LIMIT，再落
    kind=check 行即拒绝（状态未变不派生新行，催原行或走
    脱离动作）；同 ref+owner 未结行已达 OWNER_OPEN_LIMIT，
    再落指名行即拒绝（防一人名下同卡点堆行，ops#674 实证
    10 行）。显式 --idem 明示不同卡点、或 --supersedes 取代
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
