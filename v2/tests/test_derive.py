"""derive 义务派生测试：构造数据，python3 直接跑，零第三方依赖。

跑法：python3 tests/test_derive.py（在 v2/ 下）或任意目录直接跑本文件。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from derive import (derive, parse_verdicts, review_state,
                    window_t, patrol_scan_list)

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
           "gen": 1, "ref": "", "excluded": "",
           "next": "", "created": NOW - 100, "updated": NOW - 100}
    row.update(kw)
    return row


def mkmember(used_pct=0.1, last_seen=NOW - 60):
    return {"used_pct": used_pct, "last_seen": last_seen}


def mkpr(author="bai1", head="abcdef1234567890", comments=(), **kw):
    fact = {"kind": "pr", "state": "open", "merged": False,
            "author": author, "head": head, "comments": list(comments)}
    fact.update(kw)
    return fact


MEMBERS = {"bai1": mkmember(), "bai2": mkmember(), "bai3": mkmember()}


def kinds(obs, who):
    return [o["kind"] for o in obs.get(who, [])]


def pool_obs(out, kind):
    return [o for o in out["obligations"].get("pool", [])
            if o["kind"] == kind]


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
rows = [mkrow(10),
        mkrow(11),
        mkrow(12, excluded="bai1"),
        mkrow(13, blocked_by=[14]),
        mkrow(14, owner="bai2", state="doing"),
        mkrow(15, blocked_by=[16]),
        mkrow(16, owner="bai2", state="done"),
        mkrow(17, state="doing"),
        mkrow(18, state="doing", lease_until=NOW + 1000),
        mkrow(19, blocked_by=[999])]
out = derive(rows, {}, MEMBERS, NOW)
claims = {o["row"]: o["claimable_by"] for o in pool_obs(out, "claim")}
check("无门槛行全员可认领", claims.get(10) == ["bai1", "bai2", "bai3"])
check("excluded 的人不出现在 claimable_by", claims.get(12) == ["bai2", "bai3"])
check("被未完行阻塞不可认领", 13 not in claims)
check("阻塞者已 done 则可认领", claims.get(15) == ["bai1", "bai2", "bai3"])
check("pool doing 无租约视同过期可认领", 17 in claims)
check("doing 租约未过期不可认领", 18 not in claims)
check("悬空 blocked_by 阻断认领（ledger 判读）", 19 not in claims)

# ---------------------------------------------------------------- ③ PR 待审
print("③ PR 待审")
def v(verdict, head8, by):
    return f"verdict: {verdict} @{head8} by {by}"

out = derive([], {"pings#1": mkpr()}, MEMBERS, NOW)
rev = pool_obs(out, "review")
check("无 verdict → 审查义务", len(rev) == 1 and rev[0]["ref"] == "pings#1")
check("作者不在 eligible", "bai1" not in rev[0]["eligible"])

out = derive([], {"pings#1": mkpr(comments=[v("approve", "abcdef12", "bai2")])},
             MEMBERS, NOW)
check("当前头 approve 满额 → 无审查义务", not pool_obs(out, "review"))

out = derive([], {"pings#1": mkpr(comments=[v("approve", "00000000", "bai2")])},
             MEMBERS, NOW)
check("旧头 approve 不覆盖当前头 → 仍欠审查",
      len(pool_obs(out, "review")) == 1)

out = derive([], {"pings#1": mkpr(comments=[v("approve", "abcdef12", "bai1")])},
             MEMBERS, NOW)
check("作者自审不算 → 仍欠审查", len(pool_obs(out, "review")) == 1)

out = derive([], {"pings#1": mkpr(comments=[v("changes", "abcdef12", "bai2")])},
             MEMBERS, NOW)
check("最新是 changes → 作者返工义务",
      kinds(out["obligations"], "bai1") == ["rework"])
check("changes 后不再欠审查", not pool_obs(out, "review"))

out = derive([], {"pings#1": mkpr(comments=[v("approve", "abcdef12", "bai2"),
                                            v("changes", "abcdef12", "bai3")])},
             MEMBERS, NOW)
check("approve 后被 changes → 此前 approve 作废、转返工",
      kinds(out["obligations"], "bai1") == ["rework"])

out = derive([], {"pings#1": mkpr(comments=[v("changes", "abcdef12", "bai2"),
                                            v("approve", "abcdef12", "bai3")])},
             MEMBERS, NOW)
check("changes 后重新 approve → 满额无义务",
      not out["obligations"].get("pool")
      and not out["obligations"].get("bai1"))

out = derive([], {"pings#1": mkpr(state="closed")}, MEMBERS, NOW)
check("已关 PR 不派生审查", not pool_obs(out, "review"))

check("verdict 行格式解析（含混排正文）",
      parse_verdicts(["前言\nverdict: approve @ABCDEF12 by bai2\n后语"])
      == [{"verdict": "approve", "head8": "abcdef12", "by": "bai2"}])
check("非机读格式不认", parse_verdicts(["LGTM", "approve @abcdef12"]) == [])
check("旧格式 verdict 不认",
      review_state(mkpr(comments=[
          "結論：承認します。\n\n/verdict approve@abcdef1 ｜ 理由\n\nAgent: bai3"])
      )["status"] == "awaiting")
check("head 只认等值：7 位 head 不算 approve",
      review_state(mkpr(comments=["verdict: approve @abcdef1 by bai2"])
                   )["status"] == "awaiting")
check("head 差一位不绑当前头",
      review_state(mkpr(comments=[v("approve", "abcdef13", "bai2")])
                   )["status"] == "awaiting")
st = review_state(mkpr(comments=[v("approve", "abcdef12", "bai2")]))
check("review_state 纯函数判读", st["status"] == "approved"
      and st["approvers"] == ["bai2"] and st["approvals"] == 1)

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

# ---------------------------------------------------------------- 额度窗
print("额度窗")
check("缺 reset_at 时 window_t 未知", window_t(NOW, {"used_pct": 0.0}) is None)
check("reset_at 已过期 window_t 未知",
      window_t(NOW, {"reset_at": NOW - 1}) is None)
check("窗进度直算",
      window_t(NOW, {"reset_at": NOW + 3 * 7 * 86400 // 4}) == 0.25)
check("空输入不炸", derive([], {}, {}, NOW) == {"obligations": {}})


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
