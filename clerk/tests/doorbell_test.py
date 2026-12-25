#!/usr/bin/env python3
"""doorbell 门铃脚本夹具（by940528-sudo/muse-ops#307/#361）。

用法：python3 clerk/tests/doorbell_test.py [-v]
覆盖：空轮判定（新鲜 world 空收件箱判空、degraded 不冒充空轮）、
world 过期响亮报红（不现算、不冒充新鲜/空轮）、收件箱摘要比对（新增/消解）、
心跳先于 fetch 且带能力位、单实例锁、bai0 自动档位（恒 45、
池义务不可认领、额度文案无停接、统一安装选件）。
IO 全注入假件，不碰网络/git/真实戳。
"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import doorbell
import flags  # noqa: E402
import inbox  # noqa: E402 收件箱判读面（ops#614 下沉）
import teamlib  # noqa: E402

NOW = 1_800_000_000
UNDER = {"used_pct": "10", "quota_rem": "4000",
         "reset_at": "2027-01-18 00:00 JST"}


def ob(oid, kind="work", ref="1", excluded=()):
    return {"id": oid, "kind": kind,
            "target": {"type": "board", "ref": ref},
            "excluded": list(excluded), "suspended": False}


class FakeTransport:
    def __init__(self, dispatch_status=204):
        self.puts = []
        self.put_shas = []
        self.gets = []
        self.dispatches = []
        self.dispatch_status = dispatch_status
        self._rem = None

    def get_contents(self, repo, path, branch=None):
        self.gets.append((repo, path, branch))
        self._rem = 4936
        return 200, "x", "sha0"

    def last_response_remaining(self):
        return self._rem

    def put_contents(self, repo, path, content, message, sha=None,
                     branch=None):
        self.puts.append((path, content, branch))
        self.put_shas.append(sha)
        return 200, {}

    def call_api(self, method, repo, path, body=None):
        self.dispatches.append((method, repo, path, body))
        return self.dispatch_status, ""

    def call_root(self, method, path):
        return 200, {"resources": {"core": {"remaining": 4000}}}


class HeartbeatContentTest(unittest.TestCase):
    """板行 2705：心跳为唯一写戳路径，round_gap/team_ver/rest
    打点随心跳，brief_ver_verified 沿用上一戳不被 none 覆盖。"""

    def test_migrated_fields(self):
        prev = teamlib.parse_stamp(
            f"{NOW - 900}\nused_pct: 9\nteam_ver: v50\n"
            "brief_ver: 62\nbrief_ver_verified: 62\n"
            "doorbell_ver: doorbell-8\n")
        content = doorbell.heartbeat_content(
            NOW, UNDER, {"board_read": "full", "shell": "ok",
                         "brief_ver_verified": "none", "quota": "ok"},
            prev, team_ver="v51",
            rest_lines=["rest_delta: none", "rest_used: 1",
                        "rest_rem: 2"])
        self.assertIn("team_ver: v51\n", content)
        self.assertIn("brief_ver: 62\n", content)
        self.assertIn("brief_ver_verified: 62\n", content)
        self.assertIn("round_gap: 900\n", content)
        self.assertIn("doorbell_ver: doorbell-8\n", content)
        self.assertIn(
            f"schema_ver: {flags.STAMP_SCHEMA_VER}\n", content)
        self.assertEqual(teamlib.parse_stamp(content)["schema_ver"],
                         flags.STAMP_SCHEMA_VER)
        self.assertNotIn("next_interval_min", content)
        self.assertIn("rest_delta: none\n", content)
        # 未切换薄壳：版本戳显式 none，不冒充已装载（ops#692）
        self.assertIn("template_ver: none\n", content)
        self.assertIn("template_src: none\n", content)

    def test_template_version_stamp(self):
        # 薄壳装载版本随心跳落戳，parse_stamp 可读回（ops#692
        # 板行 5253：版本核对消费者为巡查/文员读戳）
        content = doorbell.heartbeat_content(
            NOW, UNDER, {}, None, team_ver="v51",
            template={"template_ver": "team-next-template-v3",
                      "template_src": "cache"})
        self.assertIn("template_ver: team-next-template-v3\n",
                      content)
        self.assertIn("template_src: cache\n", content)
        st = teamlib.parse_stamp(content)
        self.assertEqual(st["template_ver"],
                         "team-next-template-v3")
        self.assertEqual(st["template_src"], "cache")


class DoorbellRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "state")
        self.transport = FakeTransport()
        self.files = {}
        self._orig_read = inbox.read_branch_file
        inbox.read_branch_file = (
            lambda root, branch, path: self.files.get((branch, path)))

    def tearDown(self):
        inbox.read_branch_file = self._orig_read
        self.tmp.cleanup()

    def set_world(self, generated, mine, pool):
        self.files[("world", "world.json")] = json.dumps(
            {"generated_at": generated})
        self.files[("world", "inbox/bai6.json")] = json.dumps(
            {"member": "bai6", "generated_at": generated,
             "obligations": mine})
        self.files[("world", "inbox/pool.json")] = json.dumps(
            {"generated_at": generated, "obligations": pool})

    def run_doorbell(self, member="bai6", **kw):
        kw.setdefault("root", self.tmp.name)
        kw.setdefault("state_dir", self.state)
        kw.setdefault("now", NOW)
        kw.setdefault("transport", self.transport)
        kw.setdefault("report_fn", lambda now, transport=None: dict(UNDER))
        kw.setdefault("fetch_fn", lambda root, branches: [])
        return doorbell.run(member, **kw)

    def test_empty_round_fresh_world(self):
        self.set_world(NOW - 60, [], [])
        s = self.run_doorbell()
        self.assertEqual(s["source"], "world")
        self.assertIs(s["empty_round"], True)
        self.assertEqual(s["mine"], 0)
        self.assertEqual(s["pool_claimable"], 0)
        self.assertTrue(s["heartbeat"]["written"])
        self.assertEqual(self.transport.dispatches, [])
        self.assertFalse(s["world_refresh"]["triggered"])

    def test_nonempty_and_digest_compare(self):
        self.set_world(NOW - 60, [ob("a1")], [ob("p1", ref="2")])
        s1 = self.run_doorbell()
        self.assertIs(s1["empty_round"], False)
        self.assertEqual(sorted(s1["added"]), ["a1", "p1"])
        self.set_world(NOW - 30, [ob("a1")], [])
        s2 = self.run_doorbell()
        self.assertEqual(s2["added"], [])
        self.assertEqual(s2["gone"], ["p1"])
        self.assertNotEqual(s1["inbox_digest"], s2["inbox_digest"])

    def test_stale_world_red_no_obligations(self):
        # 终稿第 6 条：world 过期响亮报红，不本地现算、不产出
        # 义务清单冒充新鲜（陈旧义务不呈现），空轮判 unknown。
        self.set_world(NOW - 3600, [ob("old")], [ob("pold", ref="2")])
        s = self.run_doorbell()
        self.assertEqual(s["source"], "world-stale")
        self.assertIs(s["world_stale"], True)
        self.assertEqual(s["mine"], 0)
        self.assertEqual(s["pool_claimable"], 0)
        self.assertEqual(s["obligations"], [])
        self.assertIsNone(s["empty_round"])
        self.assertTrue(any("响亮报红" in d for d in s["degraded"]))

    def test_missing_world_red_never_empty(self):
        s = self.run_doorbell()   # 无 world 文件
        self.assertEqual(s["source"], "degraded")
        self.assertIs(s["world_stale"], True)
        self.assertEqual(s["mine"], 0)
        self.assertIsNone(s["empty_round"])
        self.assertTrue(any("响亮报红" in d for d in s["degraded"]))

    def test_heartbeat_first_with_capability(self):
        self.set_world(NOW - 60, [], [])
        seen = {}

        def fetch(root, branches):
            seen["puts_before_fetch"] = len(self.transport.puts)
            return []

        s = self.run_doorbell(
            fetch_fn=fetch,
            capability={"brief_ver_verified": "42"})
        self.assertEqual(seen["puts_before_fetch"], 1)
        path, content, branch = self.transport.puts[0]
        self.assertEqual((path, branch), ("stamps/bai6.txt", "stamps"))
        st = teamlib.parse_stamp(content)
        self.assertEqual(st["epoch"], NOW)
        self.assertEqual(st["used_pct"], 10)
        self.assertEqual(st["shell"], "ok")
        self.assertEqual(st["quota"], "ok")
        self.assertEqual(st["brief_ver_verified"], "42")
        self.assertEqual(st["doorbell_ver"], doorbell.DOORBELL_VER)
        self.assertNotIn("next_interval_min", s)
        self.assertNotIn("next_interval_min", st)

    def test_single_instance_lock(self):
        lock = doorbell.SingleInstance(self.state, "bai6")
        self.assertTrue(lock.acquire())
        try:
            s = self.run_doorbell()
            self.assertTrue(s["locked"])
            self.assertIsNone(s["empty_round"])
            self.assertEqual(self.transport.puts, [])
        finally:
            lock.release()

    def test_stale_world_triggers_refresh_once(self):
        # ops#498：world 年龄 >300 秒发 stale-refresh dispatch；
        # 同 generated_at 抑制窗内第二轮不重发（防环）。
        self.set_world(NOW - 3600, [], [])
        s1 = self.run_doorbell()
        self.assertTrue(s1["world_refresh"]["triggered"])
        self.assertEqual(s1["world_refresh"]["status"], 204)
        self.assertEqual(len(self.transport.dispatches), 1)
        method, repo, path, body = self.transport.dispatches[0]
        self.assertEqual((method, repo, path),
                         ("POST", "by940528-sudo/muse-pings", "dispatches"))
        self.assertEqual(body["event_type"], "cross-repo-event")
        self.assertEqual(body["client_payload"]["event"], "stale-refresh")
        self.assertEqual(body["client_payload"]["requester"], "bai6")
        s2 = self.run_doorbell()
        self.assertFalse(s2["world_refresh"]["triggered"])
        self.assertEqual(len(self.transport.dispatches), 1)

    def test_refresh_failure_degraded_not_empty_flip(self):
        # 触发失败 degraded 出声；world 过期本身报红判 unknown；
        # 失败不写抑制状态，下轮可重试。
        self.transport.dispatch_status = 403
        self.set_world(NOW - 3600, [], [])
        s = self.run_doorbell()
        self.assertFalse(s["world_refresh"]["triggered"])
        self.assertEqual(s["world_refresh"]["status"], 403)
        self.assertTrue(any("陈旧触发失败" in d for d in s["degraded"]))
        self.assertIsNone(s["empty_round"])
        self.transport.dispatch_status = 204
        s2 = self.run_doorbell()
        self.assertTrue(s2["world_refresh"]["triggered"])

    def test_bai0_auto_tier(self):
        # bai0：恒 45（用量软档内也不切 15）、池义务不可认领、
        # 额度文案无停接、本人点名义务照常呈现
        self.files[("world", "world.json")] = json.dumps(
            {"generated_at": NOW - 60})
        self.files[("world", "inbox/bai0.json")] = json.dumps(
            {"member": "bai0", "obligations": [ob("d1", ref="9")]})
        self.files[("world", "inbox/pool.json")] = json.dumps(
            {"obligations": [ob("p1", ref="2")]})
        s = self.run_doorbell(member="bai0")
        self.assertNotIn("next_interval_min", s)
        self.assertEqual(s["mine"], 1)
        self.assertEqual(s["pool_claimable"], 0)
        self.assertNotIn("停接池行新活", s["quota_route"])
        plan = doorbell.install_plan("bai0")
        self.assertIn("45 分钟↔2 小时", plan["interval_rule"])
        self.assertIn("不装通用 SOUL", plan["soul_template"])
        self.assertFalse(plan["interval_hardcoded_in_body"])
        self.assertEqual(plan["interval_min"], 45)
        self.assertEqual(plan["heartbeat_ttl_sec"], 2 * 3600)
        plan6 = doorbell.install_plan("bai6")
        self.assertIn("通用 SOUL", plan6["soul_template"])
        self.assertEqual(plan6["interval_min"], 15)
        self.assertIn("恒定 15 分钟", plan6["interval_rule"])
        self.assertEqual(plan6["heartbeat_ttl_sec"], 3600)


class MainOutputTest(unittest.TestCase):
    def test_no_next_interval_machine_line(self):
        # 板行 3384：stdout 不再输出 NEXT_INTERVAL_MIN 机读行
        import contextlib
        import io
        orig = doorbell.run
        doorbell.run = lambda *a, **k: {
            "member": "bai6", "locked": False, "empty_round": True,
            "source": "world", "inbox_digest": "x"}
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                self.assertEqual(doorbell.main(["--as", "bai6"]), 0)
        finally:
            doorbell.run = orig
        self.assertNotIn("NEXT_INTERVAL_MIN", out.getvalue())
        self.assertIn("EMPTY_ROUND=1", out.getvalue())


class PureJudgeTest(unittest.TestCase):
    def test_judge_empty(self):
        self.assertIs(doorbell.judge_empty([], [], []), True)
        self.assertIsNone(doorbell.judge_empty([], [], ["x"]))
        self.assertIs(doorbell.judge_empty([ob("a")], [], ["x"]), False)

    def test_claimable_pool_excluded_and_bai0(self):
        pool = [ob("p1"), ob("p2", excluded=["bai6"])]
        self.assertEqual(
            [o["id"] for o in teamlib.claimable_pool(pool, "bai6")],
            ["p1"])
        self.assertEqual(teamlib.claimable_pool(pool, "bai0"), [])

    def test_claimable_pool_excludes_broadcast(self):
        # 板行 3597：广播行不进门铃 obligations/pool_claimable
        # （3474/3482 误认领根因）。meta broadcast=1 无前缀标题
        # 靠 derive 标记排除；存量快照无标记靠 evidence 标题
        # 前缀回退排除；普通池行照常可认领。
        marked = ob("b1", ref="3596")
        marked.update({"broadcast": True, "evidence": "全队同步件"})
        legacy = ob("b2", ref="3482")
        legacy["evidence"] = "[全队] 恒定间隔模板更新，勿认领"
        pool = [marked, legacy, ob("p1")]
        self.assertEqual(
            [o["id"] for o in teamlib.claimable_pool(pool, "bai8")],
            ["p1"])
        self.assertIs(doorbell.judge_empty(
            [], teamlib.claimable_pool([marked, legacy], "bai8"),
            []), True)

    def test_claimable_pool_confirm_review_mislisted_hidden(self):
        # 板行 3312 首审打回必改 2：确认复核义务呈现名单误含
        # 非原复核者（bai9）时，未超时对 bai9 不可见、原复核
        # 者 bai5 可见、超时扩呈现后 bai9 可见。呈现面同调
        # teamlib.confirm_review_block，不只靠名单数据正确性。
        o = ob("c1", kind="review", ref="pings#158",
               excluded=["bai1", "bai7"])
        o["target"] = {"type": "pr", "ref": "pings#158"}  # derive
        # review 义务 target 恒 pr（登记表 ops#519 按 target 分路）
        o.update({"presentation": "targeted",
                  "presented_to": ["bai5", "bai9"],
                  "confirm_reviewer": "bai5",
                  "expand_at": NOW + 1800})
        self.assertEqual(teamlib.claimable_pool([o], "bai9", NOW), [])
        self.assertEqual(
            [x["id"] for x in teamlib.claimable_pool([o], "bai5", NOW)],
            ["c1"])
        self.assertEqual(
            [x["id"] for x in teamlib.claimable_pool(
                [o], "bai9", NOW + 1800)],
            ["c1"])
        self.assertEqual(teamlib.claimable_pool([o], "bai7", NOW), [])
        self.assertEqual(teamlib.claimable_pool([o], "bai1", NOW), [])


class WorldRefreshDecisionTest(unittest.TestCase):
    def test_decision_matrix(self):
        d = doorbell.world_refresh_decision
        self.assertFalse(d(NOW - 300, NOW)[0])       # 恰 300 不触发
        self.assertTrue(d(NOW - 301, NOW)[0])
        self.assertTrue(d(None, NOW)[0])             # 缺失/坏档触发
        last = {"generated_at": NOW - 3600, "at": NOW - 60}
        self.assertFalse(d(NOW - 3600, NOW, last)[0])  # 抑制窗内
        last_old = {"generated_at": NOW - 3600, "at": NOW - 300}
        self.assertTrue(d(NOW - 3600, NOW, last_old)[0])  # 窗满重试
        # generated_at 已前进（别人触发成功）不受旧抑制影响
        self.assertTrue(d(NOW - 900, NOW, last)[0])
        # 坏档类型守卫（pings#165 审查必改）：非数值 generated_at
        # 按缺失触发、不抛 TypeError 崩门铃整轮
        for bad in ("1797300000", {"t": NOW}, [NOW], True, float("nan")):
            self.assertTrue(d(bad, NOW)[0], repr(bad))
        # 本地状态 last.at 非数值／last 非 dict 按无抑制处理
        bad_at = {"generated_at": NOW - 3600, "at": "刚才"}
        self.assertTrue(d(NOW - 3600, NOW, bad_at)[0])
        self.assertTrue(d(NOW - 3600, NOW, "坏状态")[0])
        # last.generated_at 非数值与坏档 generated 同归一为 None：
        # 抑制窗内仍不重发（同值抑制语义不因坏档失效）
        bad_both = {"generated_at": "坏", "at": NOW - 60}
        self.assertFalse(d("坏", NOW, bad_both)[0])


class QuotaRemPreReadTest(unittest.TestCase):
    """quota_rem 由写戳预读 GET 响应头补填：组戳前预读、known_sha
    复用免第二次 GET；预读失败保持 unknown 不崩、不冒充。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "state")
        self.transport = FakeTransport()
        self._orig_read = inbox.read_branch_file
        inbox.read_branch_file = lambda root, branch, path: None

    def tearDown(self):
        inbox.read_branch_file = self._orig_read
        self.tmp.cleanup()

    def _run(self, transport):
        return doorbell.run(
            "bai6", root=self.tmp.name, state_dir=self.state, now=NOW,
            transport=transport,
            report_fn=lambda now, transport=None: {
                "used_pct": "10", "quota_rem": "unknown",
                "reset_at": "2027-01-18 00:00 JST"},
            fetch_fn=lambda root, branches: [])

    def test_pre_read_fills_quota_rem_zero_extra_get(self):
        s = self._run(self.transport)
        self.assertTrue(s["heartbeat"]["written"])
        self.assertEqual(s["quota"]["quota_rem"], "4936")
        path, content, branch = self.transport.puts[0]
        self.assertIn("quota_rem: 4936\n", content)
        self.assertEqual(len(self.transport.gets), 1)
        self.assertEqual(self.transport.put_shas, ["sha0"])

    def test_pre_read_failure_keeps_unknown(self):
        class Broken(FakeTransport):
            def get_contents(self, repo, path, branch=None):
                raise OSError("boom")
        t = Broken()
        s = self._run(t)
        self.assertEqual(s["quota"]["quota_rem"], "unknown")
        self.assertFalse(s["heartbeat"]["written"])



class HeartbeatRetryTest(unittest.TestCase):
    """by940528-sudo/muse-ops#595 §3-G②：心跳写失败当轮重试一次。"""

    def _transport(self, statuses):
        class T:
            def __init__(self):
                self.calls = 0
            def get_contents(self, repo, path, branch=None):
                # store 后端接口（by940528-sudo/muse-ops#676 板行
                # 4813）：读不到 sha 不再当新建盲写，替身须真给 sha
                return 200, "old\n", "sha0"
            def put_contents(self, repo, path, content, message,
                             sha=None, branch=None):
                st = statuses[min(self.calls, len(statuses) - 1)]
                self.calls += 1
                return st, {}
        return T()

    def test_non_conflict_failure_retried_once_then_ok(self):
        t = self._transport([500, 200])
        ok, note = doorbell.write_heartbeat("bai6", "x", backend=t)
        self.assertTrue(ok)
        self.assertEqual(t.calls, 2)
        self.assertIn("attempts=2", note)

    def test_failure_twice_reports_attempts(self):
        t = self._transport([500, 500])
        ok, note = doorbell.write_heartbeat("bai6", "x", backend=t)
        self.assertFalse(ok)
        self.assertEqual(t.calls, 2)
        self.assertIn("attempts=2", note)


if __name__ == "__main__":
    unittest.main()
