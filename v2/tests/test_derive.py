"""derive 通则与期望式测试：构造数据，python3 直接跑，零第三方依赖。

跑法：python3 tests/test_derive.py（在 pings2/ 下）或任意目录直接跑本文件。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from derive import (derive, parse_verdicts, review_state, patrol_scan_list,
                    malformed_verdict_lines, window_t,
                    DEFAULT_CONFIG)

NOW = 1_700_000_000
FAILURES = []


def check(name, cond):
    if cond:
        print(f"  ok {name}")
    else:
        FAILURES.append(name)
        print(f"  FAIL {name}")


def mkrow(id, **kw):
    row = {"id": id, "title": f"row{id}", "kind": "work", "owner": "pool",
           "state": "ready", "blocked_by": [], "lease_until": None,
           "gen": 1, "ref": None, "excluded": "",
           "next": None, "created": NOW - 100, "updated": NOW - 100}
    row.update(kw)
    return row


def mkmember(used_pct=0.1, last_seen=NOW - 60):
    return {"used_pct": used_pct, "last_seen": last_seen}


def mkpr(author="bai1", head="abcdef1234567890", comments=(), **kw):
    fact = {"kind": "pr", "state": "open", "merged": False,
            "author": author, "head": head, "comments": list(comments),
            "labels": [], "changed_files": 1, "additions": 10}
    fact.update(kw)
    return fact


def mkissue(state="open"):
    return {"kind": "issue", "state": state, "merged": False,
            "author": "bai1", "head": None, "comments": [],
            "labels": [], "changed_files": 0, "additions": 0}


MEMBERS = {"bai1": mkmember(), "bai2": mkmember(),
           "bai3": mkmember()}


def kinds(obs, who):
    return [o["kind"] for o in obs.get(who, [])]


def findings_of(out, name):
    return [f for f in out["findings"] if f["expectation"] == name]


# ---------------------------------------------------------------- ① 本人的活
print("① 本人的活")
rows = [mkrow(1, owner="bai1", state="doing"),
        mkrow(2, owner="bai1", state="ready"),
        mkrow(3, owner="bai1", state="done"),
        mkrow(4, owner="bai2", state="doing"),
        mkrow(5, owner="pool", state="doing")]
out = derive(rows, {}, MEMBERS, NOW)
check("doing+ready 都是本人的活", kinds(out["obligations"], "bai1") == ["work", "work"])
check("done 行不派生", all(o["row"] != 3 for o in out["obligations"]["bai1"]))
check("别人的行不进本人清单", kinds(out["obligations"], "bai2") == ["work"])
check("pool 的 doing 不算本人的活", "pool" not in
      [w for w, obs in out["obligations"].items() if any(
          o["kind"] == "work" and o["row"] == 5 for o in obs)])

# ---------------------------------------------------------------- ② 可认领
print("② 可认领")
rows = [mkrow(10),                                        # 无门槛
        mkrow(11),                                        # 无门槛
        mkrow(12, excluded="bai1"),                     # 排除 bai1
        mkrow(13, blocked_by=[14]),
        mkrow(14, owner="bai2", state="doing"),           # 未解阻塞
        mkrow(15, blocked_by=[16]),
        mkrow(16, owner="bai2", state="done"),            # 已解阻塞
        mkrow(17, state="doing")]                         # 非 ready
out = derive(rows, {}, MEMBERS, NOW)
claims = {o["row"]: o["claimable_by"] for o in out["obligations"].get("pool", [])
          if o["kind"] == "claim"}
check("无门槛行全员可认领", claims.get(10) == ["bai1", "bai2", "bai3"])
check("无门槛行全员可认领（11）", claims.get(11) == ["bai1", "bai2", "bai3"])
check("excluded 的人不出现在 claimable_by", claims.get(12) == ["bai2", "bai3"])
check("被未完行阻塞不可认领", 13 not in claims)
check("阻塞者已 done 则可认领", claims.get(15) == ["bai1", "bai2", "bai3"])
check("pool doing 行不可认领", 17 not in claims)
check("容量 claimable 只数有人能认领的行", out["capacity"]["claimable"] == 4)

# ---------------------------------------------------------------- ③ PR 待审
print("③ PR 待审")
H = "abcdef1234567890"
def v(verdict, head8, by):
    return f"verdict: {verdict} @{head8} by {by}"

gh = {"pings#1": mkpr(comments=[])}
out = derive([], gh, MEMBERS, NOW)
rev = [o for o in out["obligations"].get("pool", []) if o["kind"] == "review"]
check("无 verdict → 审查义务", len(rev) == 1 and rev[0]["ref"] == "pings#1")
check("作者不在 eligible", "bai1" not in rev[0]["eligible"])
check("小件需 1 个 approve", rev[0]["needed"] == 1)

gh = {"pings#1": mkpr(comments=[v("approve", "abcdef12", "bai2")])}
out = derive([], gh, MEMBERS, NOW)
check("当前头 approve 满额 → 无审查义务",
      not [o for o in out["obligations"].get("pool", []) if o["kind"] == "review"])

gh = {"pings#1": mkpr(comments=[v("approve", "00000000", "bai2")])}
out = derive([], gh, MEMBERS, NOW)
check("旧头 approve 不覆盖当前头 → 仍欠审查",
      len([o for o in out["obligations"].get("pool", []) if o["kind"] == "review"]) == 1)

gh = {"pings#1": mkpr(comments=[v("approve", "abcdef12", "bai1")])}
out = derive([], gh, MEMBERS, NOW)
check("作者自审不算 → 仍欠审查",
      len([o for o in out["obligations"].get("pool", []) if o["kind"] == "review"]) == 1)

gh = {"pings#1": mkpr(labels=["large"],
                      comments=[v("approve", "abcdef12", "bai2")])}
out = derive([], gh, MEMBERS, NOW)
rev = [o for o in out["obligations"].get("pool", []) if o["kind"] == "review"]
check("大件（标签）1 个 approve 即满额 → 无审查义务", len(rev) == 0)

gh = {"pings#1": mkpr(labels=["large"])}
out = derive([], gh, MEMBERS, NOW)
rev = [o for o in out["obligations"].get("pool", []) if o["kind"] == "review"]
check("大件无 verdict → 审查义务在，needed=1",
      len(rev) == 1 and rev[0]["needed"] == 1)
check("未 approve 的人进 eligible", "bai2" in rev[0]["eligible"])

gh = {"pings#1": mkpr(changed_files=20,
                      comments=[v("approve", "abcdef12", "bai2")])}
out = derive([], gh, MEMBERS, NOW)
rev = [o for o in out["obligations"].get("pool", []) if o["kind"] == "review"]
check("大件（体积）同样单 approve 即满额", len(rev) == 0)

gh = {"pings#1": mkpr(comments=[v("changes", "abcdef12", "bai2")])}
out = derive([], gh, MEMBERS, NOW)
check("最新是 changes → 作者返工义务",
      kinds(out["obligations"], "bai1") == ["rework"])
check("changes 后不再欠审查",
      not [o for o in out["obligations"].get("pool", []) if o["kind"] == "review"])

gh = {"pings#1": mkpr(comments=[v("approve", "abcdef12", "bai2"),
                                v("changes", "abcdef12", "bai3")])}
out = derive([], gh, MEMBERS, NOW)
check("approve 后被 changes → 此前 approve 作废、转返工",
      kinds(out["obligations"], "bai1") == ["rework"])

gh = {"pings#1": mkpr(comments=[v("changes", "abcdef12", "bai2"),
                                v("approve", "abcdef12", "bai3")])}
out = derive([], gh, MEMBERS, NOW)
check("changes 后重新 approve → 满额无义务",
      not out["obligations"].get("pool") and not out["obligations"].get("bai1"))

gh = {"pings#1": mkpr(state="closed", comments=[])}
out = derive([], gh, MEMBERS, NOW)
check("已关 PR 不派生审查", not out["obligations"].get("pool"))

check("verdict 行格式解析（含混排正文）",
      parse_verdicts(["前言\nverdict: approve @ABCDEF12 by bai2\n后语"])
      == [{"verdict": "approve", "head8": "abcdef12", "by": "bai2"}])
check("非机读格式不认", parse_verdicts(["LGTM", "approve @abcdef12"]) == [])
st = review_state(mkpr(comments=[v("approve", "abcdef12", "bai2")]),
                  dict(DEFAULT_CONFIG))
check("review_state 纯函数判读", st["status"] == "approved"
      and st["approvers"] == ["bai2"])

# ---------------------------------------------------------------- ④ 解卡
print("④ 解卡")
rows = [mkrow(20, owner="bai1", state="ready", blocked_by=[21]),
        mkrow(21, owner="bai2", state="doing"),
        mkrow(22, owner="bai3", state="ready", blocked_by=[21]),
        mkrow(23, owner="bai1", state="ready", blocked_by=[24]),
        mkrow(24, owner="bai1", state="doing"),
        mkrow(25, owner="bai2", state="ready", blocked_by=[26]),
        mkrow(26, owner="pool", state="ready")]
out = derive(rows, {}, MEMBERS, NOW)
unb = [o for o in out["obligations"]["bai2"] if o["kind"] == "unblock"]
check("blocker owner 欠解卡且合并同行", len(unb) == 1
      and unb[0]["row"] == 21 and sorted(unb[0]["for_rows"]) == [20, 22])
check("自己卡自己不另出解卡",
      not [o for o in out["obligations"]["bai1"] if o["kind"] == "unblock"])
check("blocker 是 pool 行不派解卡给个人",
      not [o for o in out["obligations"].get("bai3", [])
           if o["kind"] == "unblock"])

# ---------------------------------------------------------------- 期望对表
print("期望对表")
rows = [mkrow(30, owner="bai1", state="doing", lease_until=NOW - 10),
        mkrow(31, owner="bai1", state="doing", lease_until=NOW + 1000),
        mkrow(32, owner="bai1", state="ready", lease_until=NOW - 10),
        mkrow(33, updated=NOW - 7200, created=NOW - 7200),
        mkrow(34, updated=NOW - 60),
        mkrow(35, owner="bai1", state="ready", updated=NOW - 7200),
        mkrow(36, ref="ops#1"),
        mkrow(37, ref="ops#2"),
        mkrow(38, ref="ops#1", state="done"),
        mkrow(39, ref="pings#9"),
        mkrow(40, ref="pings#10"),
        mkrow(41, blocked_by=[42]),
        mkrow(42, owner="bai2", state="done"),
        mkrow(43, blocked_by=[999]),
        mkrow(44, blocked_by=[45]),
        mkrow(45, owner="bai2", state="doing")]
gh = {"ops#1": mkissue("closed"), "ops#2": mkissue("open"),
      "pings#9": mkpr(state="closed", merged=True),
      "pings#10": mkpr(state="closed", merged=False)}
members = dict(MEMBERS)
members["bai9"] = mkmember(last_seen=NOW - 7200)
out = derive(rows, gh, members, NOW)
check("doing 超租约 → lease_expired",
      [f["target"]["id"] for f in findings_of(out, "lease_expired")] == [30])
check("ready 行租约过期不报 lease_expired",
      all(f["target"]["id"] != 32 for f in findings_of(out, "lease_expired")))
check("doing 租约过期行进可认领池（与 ledger.claim 同口径）",
      any(ob["row"] == 30 for ob in out["obligations"].get("pool", [])
          if ob["kind"] == "claim"))
check("doing 租约未过期行不进可认领池",
      all(ob["row"] != 31 for ob in out["obligations"].get("pool", [])
          if ob["kind"] == "claim"))
check("pool ready 久置 → ready_unclaimed",
      [f["target"]["id"] for f in findings_of(out, "ready_unclaimed")] == [33])
check("具名 ready 久置不报 ready_unclaimed（①已覆盖）",
      all(f["target"]["id"] != 35 for f in findings_of(out, "ready_unclaimed")))
check("单据已关行未 done → issue_closed_row_open",
      [f["target"]["id"] for f in findings_of(out, "issue_closed_row_open")]
      == [36])
check("PR 已合行未 done → pr_merged_row_open",
      [f["target"]["id"] for f in findings_of(out, "pr_merged_row_open")]
      == [39])
check("blocked_by 指向 done/不存在 → dangling_blocker",
      sorted(f["target"]["id"] for f in findings_of(out, "dangling_blocker"))
      == [41, 43])
check("blocked_by 指向活行不报 dangling",
      all(f["target"]["id"] != 44 for f in findings_of(out, "dangling_blocker")))
sil = findings_of(out, "member_silent")
check("成员静默超阈 → member_silent",
      len(sil) == 1 and sil[0]["target"] == {"type": "member", "id": "bai9"})
check("finding 只带事实与分层",
      all(set(f) == {"expectation", "target", "evidence", "tier"}
          for f in out["findings"]))

# 对账分层误杀回归：残件/check 行 ref 已关也永不 auto
residual = {"id": 900, "title": "[部署后确认] GM/PL确认", "kind": "check",
            "owner": "pool", "state": "ready", "blocked_by": [],
            "lease_until": None, "ref": "ops#1", "excluded": "",
            "created": NOW-100,
            "updated": NOW-100}
plain = dict(residual, id=901, title="普通实施行", kind="work")
out2 = derive([residual, plain],
                     {"ops#1": {"kind": "issue", "state": "closed"}},
                     {}, NOW)
check("残件行不对账 auto、普通 work 行可 auto",
      out2["reconcile"]["auto_candidates"] == [901]
      and out2["reconcile"]["unclassified"] == 0)

# 旧格式 verdict 已删：不认，且出 malformed_verdict finding 让人重发
legacy = mkpr(comments=["結論：承認します。\n\n/verdict approve@abcdef1 ｜ 理由\n\nAgent: bai3"])
check("旧格式 verdict 不认",
      review_state(legacy, DEFAULT_CONFIG)["status"] == "awaiting")
check("旧格式行算畸形",
      malformed_verdict_lines(legacy["comments"])
      == ["/verdict approve@abcdef1 ｜ 理由"])
out = derive([], {"pings#2": legacy}, MEMBERS, NOW)
mf = findings_of(out, "malformed_verdict")
check("畸形 verdict 出 finding", len(mf) == 1
      and mf[0]["target"] == {"type": "pr", "id": "pings#2"})
check("head 只认等值：7 位 head 畸形不算 approve",
      review_state(mkpr(comments=["verdict: approve @abcdef1 by bai2"]),
                   DEFAULT_CONFIG)["status"] == "awaiting"
      and malformed_verdict_lines(["verdict: approve @abcdef1 by bai2"]))
check("head 差一位不绑当前头",
      review_state(mkpr(comments=[v("approve", "abcdef13", "bai2")]),
                   DEFAULT_CONFIG)["status"] == "awaiting")
check("缺署名畸形",
      malformed_verdict_lines(["verdict: approve @abcdef12"])
      == ["verdict: approve @abcdef12"])
check("普通正文不误报畸形",
      malformed_verdict_lines(["结论是 approve，verdict 见上"]) == [])

# 坏行隔离：blocked_by/excluded 只认一形
print("坏行隔离")
rows = [mkrow(60, blocked_by=61),                 # 单值非 list
        mkrow(61, owner="bai2", state="done"),
        mkrow(62, excluded=["bai1"]),             # list 非逗号串
        mkrow(63, excluded="bai1, bai2"),         # 带空格非规范形
        mkrow(64),                                # 合法行照常
        mkrow(65, blocked_by=[999])]              # 悬空阻塞
out = derive(rows, {}, MEMBERS, NOW)
bad_ids = sorted(f["target"]["id"]
                 for f in findings_of(out, "malformed_row"))
check("坏形行出 malformed_row finding", bad_ids == [60, 62, 63])
claims = {o["row"] for o in out["obligations"].get("pool", [])
          if o["kind"] == "claim"}
check("坏行不进可认领、合法行照常", claims == {64})
check("悬空 blocked_by 阻断认领（与 ledger 同口径）", 65 not in claims)
check("对账隔离计数可见", out["reconcile"]["quarantined"] == 3
      and out["reconcile"]["auto_candidates"] == [])

# ---------------------------------------------------------------- 池容量
print("池容量")
reset = NOW + 3 * 7 * 86400 // 4  # 窗已过 1/4：t=0.25，√t=0.5
members = {n: dict(mkmember(used_pct=u), reset_at=reset)
           for n, u in (("a", 0.4), ("b", 0.6), ("c", 0.0))}
rows = [mkrow(50, created=NOW - 300), mkrow(51, created=NOW - 900)]
out = derive(rows, {}, members, NOW)
check("√t 门：used 0.4/0.0 在内、0.6 在外", out["capacity"]["assignable"] == 2)
check("最老 ready 年龄直算", out["capacity"]["oldest_ready_age"] == 900)
out = derive([], {}, members, NOW)
check("无 ready 行时 oldest 为 None", out["capacity"]["oldest_ready_age"] is None)
check("空输入不炸", derive([], {}, {}, NOW)["capacity"]["claimable"] == 0)
check("缺 reset_at 时 window_t 未知", window_t(NOW, {"used_pct": 0.0}) is None)
check("reset_at 已过期 window_t 未知",
      window_t(NOW, {"reset_at": NOW - 1}) is None)
members = {"a": mkmember(used_pct=0.0),                      # 缺 reset
           "b": dict(mkmember(used_pct=0.0), reset_at=reset),
           "c": {"last_seen": NOW, "reset_at": reset}}       # 缺 used_pct
out = derive([], {}, members, NOW)
check("额度未知不算有量、单独计数",
      out["capacity"]["assignable"] == 1
      and out["capacity"]["assignable_unknown"] == 2)

# ---- 巡扫待扫清单（patrol_scan_list）----
rows = [mkrow(1, updated=NOW - 7200),
        mkrow(2, updated=NOW - 60),
        mkrow(3, owner="bai1", state="doing", blocked_by=[1],
              updated=NOW - 7200),
        mkrow(4, owner="bai1", state="done", updated=NOW - 7200),
        mkrow(5, blocked_by=[4], updated=None),
        mkrow(6, updated=NOW - 3600)]
out = patrol_scan_list(rows, NOW, scanned=[1])
check("巡扫：久未更新+年龄未知进待扫，年龄未知排最前",
      [e["id"] for e in out["scan"]] == [5, 1, 6])
check("巡扫：更新<1h 不扫", out["skipped_fresh"] == [2])
check("巡扫：blocked 不扫、blocker 已 done 不算 blocked",
      out["skipped_blocked"] == [3])
check("巡扫：done 只计数", out["done_count"] == 1)
check("巡扫：已扫标记与 remaining",
      out["scan"][1]["scanned"] is True and out["remaining"] == 2)
check("巡扫：恰 1h 进待扫（边界）",
      any(e["id"] == 6 and e["age_sec"] == 3600 for e in out["scan"]))
check("巡扫：空输入不炸", patrol_scan_list([], NOW)["scan"] == [])

print()
if FAILURES:
    print(f"{len(FAILURES)} 个失败：{FAILURES}")
    sys.exit(1)
print("全部通过")
