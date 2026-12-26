"""cli.py 测试：python3 tests/test_cli.py 直接跑，零第三方依赖。

全程走假通道（FakeGh＋临时 Board），不碰网络与真实 board。
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import cli
import ledger
from ledger import Board

T0 = 1_700_000_000


class FakeGh:
    """内存版 gh 通道：facts 可预置，评论落进 fact，merge 翻 merged。"""

    def __init__(self):
        self.facts = {}        # ref -> fact dict
        self.posted = []       # (ref, body)
        self.checks_map = {}   # ref -> green/red/pending/unknown

    def get_fact(self, ref):
        return self.facts.get(ref)

    def open_prs(self, known=()):
        return {r: f for r, f in self.facts.items()
                if r not in set(known or ())
                and f.get("kind") == "pr" and f.get("state") == "open"}

    def post_comment(self, ref, body):
        self.posted.append((ref, body))
        fact = self.facts.get(ref)
        if fact is not None:
            fact.setdefault("comments", []).append(body)

    def checks(self, ref):
        return self.checks_map.get(ref, "unknown")

    def merge(self, ref):
        fact = self.facts.get(ref)
        if fact is not None:
            fact["merged"] = True
            fact["state"] = "closed"
        return bool(fact and fact["merged"])


def pr_fact(head="abcdef1234567890", author="bai2", **kw):
    fact = {"kind": "pr", "state": "open", "merged": False,
            "author": author, "head": head, "comments": []}
    fact.update(kw)
    return fact


def run(board, gh, members, argv, now=T0):
    buf, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf), \
            contextlib.redirect_stderr(err):
        rc = cli.main(argv, board=board, gh=gh, members=members, now=now)
    # 错误指路走 stderr，测试要能断言它，不能吞掉。
    return rc, buf.getvalue() + err.getvalue()


class CliTestBase(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp(prefix="board-")
        self.board = Board(os.path.join(d, "board"))
        self.gh = FakeGh()
        self.members = {
            "bai1": {"used_pct": 0.1, "last_seen": T0,
                     "reset_at": T0 + 3 * 86400},
            "bai2": {"used_pct": 0.1, "last_seen": T0,
                     "reset_at": T0 + 3 * 86400},
        }


class AddTest(CliTestBase):
    def test_add_idempotent_replay(self):
        argv = ["--as", "bai1", "add", "--title", "修一件事",
                "--ref", "ops#1"]
        rc1, out1 = run(self.board, self.gh, self.members, argv)
        rc2, out2 = run(self.board, self.gh, self.members, argv)
        self.assertEqual((rc1, rc2), (0, 0))
        self.assertIn("added #1", out1)
        self.assertIn("exists #1", out2)
        self.assertEqual(len(self.board.rows), 1)

    def test_add_done_row_does_not_block_readd(self):
        self.board.add("旧活", ref="ops#1", now=T0)
        self.board.claim(1, "bai1", now=T0)
        self.board.done(1, "bai1", now=T0)
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "add", "--title", "旧活",
                       "--ref", "ops#1"])
        self.assertEqual(rc, 0)
        self.assertIn("added #2", out)


class ClaimDoneTest(CliTestBase):
    def test_claim_done_full_flow(self):
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai1", "add", "--title", "干活",
                     "--ref", "ops#2"])
        self.assertEqual(rc, 0)
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai2", "claim", "1"])
        self.assertEqual(rc, 0)
        self.assertIn("claimed #1 by bai2", out)
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai2", "release", "1"])
        self.assertEqual(rc, 0)
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "claim", "1"])
        self.assertEqual(rc, 0)
        self.assertIn("claimed #1 by bai1", out)
        self.assertEqual(self.board.get(1)["state"], "doing")
        # 他人不可代 done
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai2", "done", "1"])
        self.assertEqual(rc, 1)
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "done", "1"])
        self.assertEqual(rc, 0)
        self.assertEqual(self.board.get(1)["state"], "done")

    def test_claim_newer_not_restricted(self):
        # 老的优先是推荐序不限制人：认领新行无须理由。
        self.board.add("老活", ref="ops#1", now=T0)
        self.board.add("新活", ref="ops#2", now=T0 + 3600)
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "claim", "2"])
        self.assertEqual(rc, 0)
        self.assertIn("claimed #2", out)

    def test_next_pool_line_informative(self):
        self.board.add("[F] dev GM/PL確認：画面を見る",
                       kind="check", ref="ops#9", now=T0)
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "next"], now=T0 + 90000)
        self.assertEqual(rc, 0)
        self.assertIn("[check] 等了1天", out)
        self.assertNotIn("需登录/实机", out)
        self.assertIn("入口：ops#9 单据", out)

    def test_release_returns_to_pool(self):
        self.board.add("活", ref="ops#3", now=T0)
        self.board.claim(1, "bai1", now=T0)
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai1", "release", "1"])
        self.assertEqual(rc, 0)
        row = self.board.get(1)
        self.assertEqual((row["state"], row["owner"]),
                         ("ready", ledger.POOL))


class ClaimQuotaWiringTest(CliTestBase):
    """claim 额度门成员表定位须与 next 共用共享缓存：
    文档口径只带 PINGS2_SNAPSHOT_DIR（或缺省 <board 上级>/
    snapshot），不设 PINGS2_MEMBERS，超 √t 仍须被拒。"""

    def setUp(self):
        super().setUp()
        self.board.add("池活", ref="ops#5", now=T0)
        over = {"bai6": {"used_pct": 0.74, "last_seen": T0,
                         "reset_at": T0 + 7 * 86400 // 2}}
        snap = os.path.join(os.path.dirname(self.board.dir),
                            "snapshot")
        cli.write_cache(snap, {}, over, T0)
        self._env = {k: os.environ.get(k) for k in
                     ("PINGS2_MEMBERS", "PINGS2_SNAPSHOT_DIR")}
        for k in self._env:
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_over_quota_claim_rejected_doc_env(self):
        # members=None 走 main 的真实装载路径（注入成员表测不到接线）
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = cli.main(["--as", "bai6", "claim", "1"],
                          board=self.board, gh=self.gh,
                          members=None, now=T0)
        self.assertEqual(rc, 1)
        self.assertEqual(self.board.get(1)["state"], "ready")


class CorrectTest(CliTestBase):
    def test_correct_any_field_except_identity(self):
        self.board.add("活", ref="ops#4", now=T0)
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "correct", "1", "excluded",
                       "bai2"])
        self.assertEqual(rc, 0)
        self.assertEqual(self.board.get(1)["excluded"], "bai2")
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai1", "correct", "1", "owner", "bai2"])
        self.assertEqual(rc, 0)  # 无白名单：owner 也可订正
        self.assertEqual(self.board.get(1)["owner"], "bai2")
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai1", "correct", "1", "gen", "9"])
        self.assertEqual(rc, 1)  # gen 是 CAS，不可订正


class VerdictMergeTest(CliTestBase):
    REF = "pings#510"

    def setUp(self):
        super().setUp()
        self.gh.facts[self.REF] = pr_fact()
        self.gh.checks_map[self.REF] = "green"

    def test_verdict_then_merge_passes(self):
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "verdict", self.REF, "approve"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.gh.posted), 1)
        body = self.gh.posted[0][1]
        self.assertIn("verdict: approve @abcdef12 by bai1", body)
        self.assertIn("Agent: bai1", body)  # 署名不许裸发
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai2", "merge", self.REF])
        self.assertEqual(rc, 0)
        self.assertIn("merged", out)
        self.assertTrue(self.gh.facts[self.REF]["merged"])

    def test_merge_refused_without_verdict(self):
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai1", "merge", self.REF])
        self.assertEqual(rc, 1)
        self.assertFalse(self.gh.facts[self.REF]["merged"])

    def test_merge_checks_unknown_disclosed_not_refused(self):
        # CI 停摆既定处置下 unknown 恒拒＝合入路径关闭；
        # 未核实明示后可合，red 才拒。
        self.gh.checks_map[self.REF] = "unknown"
        run(self.board, self.gh, self.members,
            ["--as", "bai1", "verdict", self.REF, "approve"])
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai2", "merge", self.REF])
        self.assertEqual(rc, 0)
        self.assertIn("未核实", out)
        self.assertTrue(self.gh.facts[self.REF]["merged"])

    def test_merge_refused_when_checks_red(self):
        self.gh.checks_map[self.REF] = "red"
        run(self.board, self.gh, self.members,
            ["--as", "bai1", "verdict", self.REF, "approve"])
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai2", "merge", self.REF])
        self.assertEqual(rc, 1)
        self.assertFalse(self.gh.facts[self.REF]["merged"])

    def test_author_self_verdict_does_not_open_gate(self):
        run(self.board, self.gh, self.members,
            ["--as", "bai2", "verdict", self.REF, "approve"])
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai1", "merge", self.REF])
        self.assertEqual(rc, 1)


class NextTest(CliTestBase):
    def setUp(self):
        super().setUp()
        # 指名给 bai9 的活（bai9 静默中，指名义务永不过滤）
        self.board.add("指名活", owner="bai9", ref="ops#9", now=T0)
        # 池里人人可认领的活
        self.board.add("池活", ref="ops#10", now=T0)
        # bai1 的 doing 行，租约已过期 -> 池里可接手
        self.board.add("在办的活", ref="ops#11", now=T0 - 7200)
        self.board.claim(3, "bai1", now=T0 - 7200)
        self.members["bai9"] = {"used_pct": 0.1,
                                "last_seen": T0 - 20000,
                                "reset_at": T0 + 3 * 86400}

    def test_next_sections_and_silent_member_pool_shown(self):
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai9", "next"], now=T0)
        self.assertEqual(rc, 0)
        self.assertIn("-- 本人活（bai9）--", out)
        self.assertIn("指名活", out)          # 指名义务照常呈现
        self.assertIn("-- 可认领 --", out)
        # 静默超阈但本人跑 next 即已醒：池段不藏活（自锁修复）
        self.assertIn("池活", out)
        self.assertIn("在办的活", out)
        self.assertIn("租约过期可接手", out)
        self.assertNotIn("findings", out)

    def test_next_order_pr_first_then_oldest(self):
        # 排序契约：优先 PR 审查，然后单子；组内久的在前。
        self.board.add("新单", ref="ops#20", now=T0 - 100)
        self.board.add("旧单", ref="ops#21", now=T0 - 9000)
        obs = [{"kind": "claim", "ref": "ops#20", "since": T0 - 100},
               {"kind": "review", "ref": "pings#30", "since": T0 - 50},
               {"kind": "claim", "ref": "ops#21", "since": T0 - 9000},
               {"kind": "review", "ref": "pings#31", "since": T0 - 8000}]
        obs.sort(key=cli._pool_order_key)
        self.assertEqual([o["ref"] for o in obs],
                         ["pings#31", "pings#30", "ops#21", "ops#20"])
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "next"], now=T0)
        self.assertEqual(rc, 0)
        seg = out.split("-- 可认领 --")[1]
        self.assertLess(seg.index("旧单"), seg.index("新单"))

    def test_next_blocked_rows_not_shown(self):
        # 阻塞单不呈现：本人名下阻塞、池里阻塞都不列，
        # 只一行计数；能接的照常按序呈现。
        blocker = self.board.add("阻塞者", ref="ops#30", now=T0)
        self.board.add("池阻塞单", ref="ops#31", now=T0,
                       blocked_by=blocker["id"])
        self.board.add("名下阻塞单", owner="bai1", ref="ops#32",
                       now=T0, blocked_by=blocker["id"])
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "next"], now=T0)
        self.assertEqual(rc, 0)
        self.assertNotIn("池阻塞单", out)
        self.assertNotIn("名下阻塞单", out)
        self.assertNotIn("卡于", out)
        self.assertIn("阻塞 2 件不呈现", out)
        self.assertIn("池活", out)
        self.assertIn("可认领共", out)

    def test_next_unknown_member_pool_not_hidden(self):
        # 无 json 戳不在名册/额度未知：next 照常呈现池活
        # 并明示先 stamp，不藏活自锁（bai13/15/8/0 实证）。
        for name in ("bai13", "bai15", "bai8", "bai0"):
            rc, out = run(self.board, self.gh, self.members,
                          ["--as", name, "next"], now=T0)
            self.assertEqual(rc, 0, name)
            seg = out.split("-- 可认领 --")[1]
            self.assertIn("池活", seg, name)
            self.assertIn("额度未知", seg, name)
            self.assertIn("先 stamp", seg, name)
        # 已知低额度照常呈现且无未知提示
        self.members["bai14"] = {"used_pct": 0.09,
                                 "last_seen": T0 - 20000,
                                 "reset_at": T0 + 3 * 86400}
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai14", "next"], now=T0)
        self.assertEqual(rc, 0)
        seg = out.split("-- 可认领 --")[1]
        self.assertIn("池活", seg)
        self.assertNotIn("额度未知", seg)

    def test_next_claimable_shown(self):
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "next"], now=T0)
        self.assertEqual(rc, 0)
        self.assertIn("池活", out)
        self.assertIn("在办的活", out)        # 租约过期行进池呈现
        self.assertIn("租约过期可接手", out)


class CountingGh(FakeGh):
    """计 get_fact/open_prs 调用数的假通道：快照命中时应为 0。"""

    def __init__(self):
        super().__init__()
        self.calls = 0

    def get_fact(self, ref):
        self.calls += 1
        return super().get_fact(ref)

    def open_prs(self, known=()):
        self.calls += 1
        return super().open_prs(known=known)


class NextCacheTest(CliTestBase):
    """去中心化 next：永不阻塞呈现——缓存先出带年龄，过期
    只触发后台单飞刷新；缓存缺失按板面派生，池活不藏。"""

    def setUp(self):
        super().setUp()
        self.gh = CountingGh()
        self.board.add("指名活", owner="bai1", ref="ops#9", now=T0)
        self.board.add("池活", ref="ops#10", now=T0)
        self.snap = os.path.join(
            os.path.dirname(self.board.dir), "snapshot")
        self._env = os.environ.get("PINGS2_SNAPSHOT_DIR")
        os.environ.pop("PINGS2_SNAPSHOT_DIR", None)

    def tearDown(self):
        if self._env is None:
            os.environ.pop("PINGS2_SNAPSHOT_DIR", None)
        else:
            os.environ["PINGS2_SNAPSHOT_DIR"] = self._env

    def _next(self):
        return run(self.board, self.gh, self.members,
                   ["--as", "bai1", "next"], now=T0)

    def test_fresh_cache_local_derive_no_gh(self):
        cli.write_cache(self.snap, {}, self.members, T0)
        rc, out = self._next()
        self.assertEqual(rc, 0)
        self.assertEqual(self.gh.calls, 0)
        self.assertIn("共享缓存", out.splitlines()[0])
        self.assertIn("指名活", out)
        self.assertIn("池活", out)

    def test_missing_cache_still_shows_pool_no_block(self):
        # 无缓存：板面派生立刻呈现，只触发后台刷新（假通道
        # 计数为零证明呈现不等采集），不呈现假「没活」。
        spawned = []
        orig = cli.spawn_background_refresh
        cli.spawn_background_refresh = \
            lambda ctx: spawned.append(1) or True
        try:
            rc, out = self._next()
        finally:
            cli.spawn_background_refresh = orig
        self.assertEqual(rc, 0)
        self.assertEqual(spawned, [1])
        self.assertEqual(self.gh.calls, 0)
        self.assertIn("板面本地派生", out)
        self.assertIn("后台刷新中", out)
        self.assertIn("池活", out)

    def test_stale_cache_presented_with_age_no_block(self):
        cli.write_cache(self.snap, {}, self.members,
                        T0 - 3600)
        spawned = []
        orig = cli.spawn_background_refresh
        cli.spawn_background_refresh = \
            lambda ctx: spawned.append(1) or True
        try:
            rc, out = self._next()
        finally:
            cli.spawn_background_refresh = orig
        self.assertEqual(rc, 0)
        self.assertEqual(spawned, [1])
        self.assertEqual(self.gh.calls, 0)
        self.assertIn("共享缓存（60 分钟前）", out.splitlines()[0])
        self.assertIn("后台刷新中", out.splitlines()[0])
        self.assertIn("池活", out)

    def test_future_cache_treated_stale(self):
        # generated_at 在未来不算新鲜：触发后台刷新，不许
        # 未来戳冒充新鲜冻结缓存；呈现本身不阻塞。
        cli.write_cache(self.snap, {}, self.members, T0 + 100000)
        spawned = []
        orig = cli.spawn_background_refresh
        cli.spawn_background_refresh = \
            lambda ctx: spawned.append(1) or True
        try:
            rc, out = self._next()
        finally:
            cli.spawn_background_refresh = orig
        self.assertEqual(rc, 0)
        self.assertEqual(spawned, [1])
        self.assertIn("时间异常", out.splitlines()[0])
        self.assertIn("池活", out)

    def test_bad_cache_isolated_for_recollect(self):
        os.makedirs(self.snap, exist_ok=True)
        with open(os.path.join(self.snap, "facts.json"), "w") as f:
            f.write("{坏 json")
        with open(os.path.join(self.snap, "members.json"), "w") as f:
            json.dump(self.members, f)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertIsNone(cli.load_cache(self.board))
        self.assertTrue(os.path.isfile(
            os.path.join(self.snap, "facts.json.bad")))
        self.assertIn("已隔离", err.getvalue())

    def test_no_refresh_env_is_read_only(self):
        # 缓存陈旧＋PINGS2_NO_REFRESH：不采集不推送，板面派生
        cli.write_cache(self.snap, {}, self.members,
                        T0 - cli.CACHE_MAX_AGE_SEC - 1000)
        os.environ["PINGS2_NO_REFRESH"] = "1"
        calls = []
        orig = cli.refresh_cache
        cli.refresh_cache = lambda *a: calls.append(a) or ({}, {})
        try:
            rc, out = self._next()
        finally:
            cli.refresh_cache = orig
            os.environ.pop("PINGS2_NO_REFRESH", None)
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [])
        self.assertEqual(self.gh.calls, 0)
        self.assertIn("共享缓存（", out.splitlines()[0])
        self.assertIn("池活", out)

    def test_cache_dir_env_override(self):
        cli.write_cache(self.snap, {}, self.members, T0)
        other = os.path.join(
            os.path.dirname(self.board.dir), "elsewhere")
        os.rename(self.snap, other)
        os.environ["PINGS2_SNAPSHOT_DIR"] = other
        rc, out = self._next()
        self.assertEqual(rc, 0)
        self.assertEqual(self.gh.calls, 0)
        self.assertIn("共享缓存", out.splitlines()[0])


class IdentityTest(CliTestBase):
    def test_missing_identity_rejected(self):
        rc, _ = run(self.board, self.gh, self.members,
                    ["add", "--title", "x"])
        self.assertEqual(rc, 2)


class StampTransportTest(unittest.TestCase):
    """戳传输（S6/S14）：stamp 写本地＋推 stamps 分支；reset_at
    随戳走并在重戳时沿用。推送通道以假 branch_batch_push 截获。"""

    def setUp(self):
        d = tempfile.mkdtemp(prefix="stamp-push-")
        self.board = Board(os.path.join(d, "board"))
        self.stamps = os.path.join(d, "stamps")
        self.env_keys = ("PINGS2_STAMPS_DIR", "PINGS2_STAMPS_PUSH",
                         "PINGS2_STAMPS_REPO", "PINGS2_STAMPS_BRANCH")
        self._env = {k: os.environ.get(k) for k in self.env_keys}
        os.environ["PINGS2_STAMPS_DIR"] = self.stamps
        self.pushes = []          # (repo, branch)
        self.sent = []            # (pairs, message, deletes)
        self._orig_branch_push = cli.branch_batch_push

        def fake_batch_push(repo, branch, gh_bin=None):
            self.pushes.append((repo, branch))

            def push(pairs, message, deletes=(), expects=None):
                self.sent.append((list(pairs), message,
                                  list(deletes)))
            return push
        cli.branch_batch_push = fake_batch_push
        self._orig_auto = cli._auto_usage
        self.auto = (0.3, 1799999999)
        cli._auto_usage = lambda now: self.auto

    def tearDown(self):
        cli.branch_batch_push = self._orig_branch_push
        cli._auto_usage = self._orig_auto
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _stamp(self, argv, now=T0):
        return run(self.board, FakeGh(), {}, argv, now=now)

    def test_no_push_by_default(self):
        rc, _ = self._stamp(["--as", "bai1", "stamp"])
        self.assertEqual(rc, 0)
        self.assertEqual(self.pushes, [])
        self.assertTrue(os.path.isfile(
            os.path.join(self.stamps, "bai1.json")))

    def test_push_to_stamps_branch_when_enabled(self):
        os.environ["PINGS2_STAMPS_PUSH"] = "api"
        rc, out = self._stamp(["--as", "bai1", "stamp"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.pushes), 1)
        repo, branch = self.pushes[0]
        self.assertEqual(repo, "by940528-sudo/muse-pings")
        self.assertEqual(branch, "stamps")
        pairs, message, deletes = self.sent[0]
        self.assertEqual(pairs, [("stamps/bai1.json",
                                  os.path.join(self.stamps,
                                               "bai1.json"))])
        self.assertEqual(deletes, [])
        self.assertEqual(message, "stamp bai1")
        self.assertIn("pushed stamps/bai1.json -> stamps", out)
        with open(pairs[0][1], encoding="utf-8") as f:
            stamp = json.load(f)
        self.assertEqual(stamp["reset_at"], 1799999999)

    def test_reset_at_carried_forward(self):
        rc, _ = self._stamp(["--as", "bai1", "stamp"])
        self.assertEqual(rc, 0)
        self.auto = (0.4, 1799999999)
        rc, _ = self._stamp(["--as", "bai1", "stamp"], now=T0 + 5)
        self.assertEqual(rc, 0)
        with open(os.path.join(self.stamps, "bai1.json"),
                  encoding="utf-8") as f:
            stamp = json.load(f)
        self.assertEqual(stamp["reset_at"], 1799999999)
        self.assertEqual(stamp["last_seen"], T0 + 5)
        self.assertEqual(stamp["used_pct"], 0.4)

    def test_stamp_auto_usage_failure_is_loud(self):
        # 用量自动读取失败响亮报错，不沿用旧值落假戳。
        def boom(now):
            raise cli.CliError("用量自动读取失败")
        cli._auto_usage = boom
        rc, out = self._stamp(["--as", "bai1", "stamp"])
        self.assertNotEqual(rc, 0)
        self.assertIn("用量自动读取失败", out)

    def test_merge_stamps_json_only(self):
        # 戳只有 .json：字段只认 json 本身，旧格式文件
        # 里的 reset_at/gm 不继承进来。
        os.makedirs(self.stamps, exist_ok=True)
        with open(os.path.join(self.stamps, "bai1.txt"), "w") as f:
            f.write("1798290000\nused_pct: 70\n"
                    "reset_at: 2026-12-30 14:11 JST\n"
                    "gm_cum: 123\n")
        with open(os.path.join(self.stamps, "bai1.json"), "w") as f:
            json.dump({"used_pct": 0.83, "last_seen": 1798295000}, f)
        members = cli.merge_stamps(self.stamps)
        self.assertEqual(members["bai1"]["used_pct"], 0.83)
        self.assertNotIn("reset_at", members["bai1"])
        self.assertNotIn("gm_cum", members["bai1"])

    def test_merge_stamps_non_json_warns(self):
        # 非 .json 旧格式不进名册，警告点名、下次 stamp 自愈。
        os.makedirs(self.stamps, exist_ok=True)
        with open(os.path.join(self.stamps, "bai5.txt"), "w") as f:
            f.write("1798290000\nused_pct: 70\n")
        with open(os.path.join(self.stamps, "bai1.json"), "w") as f:
            json.dump({"used_pct": 0.1, "last_seen": T0}, f)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            members = cli.merge_stamps(self.stamps)
        self.assertEqual(set(members), {"bai1"})
        self.assertIn("bai5", err.getvalue())
        self.assertIn("非 .json", err.getvalue())
        self.assertIn("重新 stamp", err.getvalue())

    def test_merge_stamps_bad_json_isolates_member(self):
        # 单份坏 json 只隔离该成员，其余照常汇表，不整表停。
        os.makedirs(self.stamps, exist_ok=True)
        with open(os.path.join(self.stamps, "bai9.json"), "w") as f:
            f.write("{坏")
        with open(os.path.join(self.stamps, "bai1.json"), "w") as f:
            json.dump({"used_pct": 0.1, "last_seen": T0}, f)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            members = cli.merge_stamps(self.stamps)
        self.assertEqual(set(members), {"bai1"})
        self.assertIn("bai9", err.getvalue())
        self.assertIn("隔离", err.getvalue())

    def test_merge_stamps_percent_integer_isolates_member(self):
        # 旧版落戳把百分数整数写成 used_pct（70 而非 0.70）：
        # 不兼容纠正，隔离该成员并警告指路 pull 最新重新
        # stamp，其余成员不受影响。
        os.makedirs(self.stamps, exist_ok=True)
        with open(os.path.join(self.stamps, "bai12.json"), "w") as f:
            json.dump({"used_pct": 70, "last_seen": 1798295737}, f)
        with open(os.path.join(self.stamps, "bai1.json"), "w") as f:
            json.dump({"used_pct": 0.1, "last_seen": T0}, f)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            members = cli.merge_stamps(self.stamps)
        self.assertEqual(set(members), {"bai1"})
        self.assertIn("bai12.json", err.getvalue())
        self.assertIn("自动读取", err.getvalue())

    def test_stamp_rejects_manual_used_pct(self):
        # 用量自动读取，手动参数整类删除：带了就响亮拒绝。
        rc, out = self._stamp(
            ["--as", "bai1", "stamp", "--used-pct", "70"])
        self.assertNotEqual(rc, 0)


class AutoUsageParseTest(unittest.TestCase):
    """_parse_usage_output：subscription-status 输出的时区标签
    必须认（10843：bai7 本机输出 CST，只认 JST 时落不了戳）。
    now 固定 2026-12-26 14:14 UTC（JST 23:14、CST 08:14），
    期望 epoch 在测试内按标签偏移独立算出，不借被测实现。"""

    NOW = 1798294440  # 2026-12-26 14:14:00 UTC

    def _epoch(self, y, mo, d, h, mi, offset):
        import calendar as _cal
        return _cal.timegm((y, mo, d, h, mi, 0)) - offset

    def test_jst_shape_unchanged(self):
        pct, reset = cli._parse_usage_output(
            "Usage: 27% of weekly limit.\n"
            "Weekly limit resets Jan 2 at 3:04 AM JST\n", self.NOW)
        self.assertEqual(pct, 0.27)
        # 2027-01-02 03:04 JST（2026 年内该时刻已过，顺延一年）
        self.assertEqual(reset, self._epoch(2027, 1, 2, 3, 4, 9 * 3600))

    def test_cst_shape_bai7_repro(self):
        # 复现原文：Usage 14% / resets Jan 1 11:29 PM CST。
        # CST 按 bai7 本机实测口径 UTC+8：其包装换算落戳
        # reset_at=1798817340 已读回（10843 行），解析必须
        # 复现同一个值，去包装直落戳才验得过。
        pct, reset = cli._parse_usage_output(
            "Usage: 14% of weekly limit.\n"
            "Weekly limit resets Jan 1 at 11:29 PM CST\n", self.NOW)
        self.assertEqual(pct, 0.14)
        self.assertEqual(reset, self._epoch(2027, 1, 1, 23, 29, 8 * 3600))
        self.assertEqual(reset, 1798817340)

    def test_cst_and_jst_same_moment_agree(self):
        # 同一时刻两种标签写法必须换算出同一个 epoch：
        # Jan 1 23:29 CST(UTC+8) = Jan 2 00:29 JST。
        _, cst = cli._parse_usage_output(
            "Usage: 14%\nresets Jan 1 at 11:29 PM CST\n", self.NOW)
        _, jst = cli._parse_usage_output(
            "Usage: 14%\nresets Jan 2 at 12:29 AM JST\n", self.NOW)
        self.assertEqual(cst, jst)

    def test_utc_shape(self):
        pct, reset = cli._parse_usage_output(
            "Usage: 3%\nresets Jan 1 at 5:29 AM UTC\n", self.NOW)
        self.assertEqual(pct, 0.03)
        self.assertEqual(reset, self._epoch(2027, 1, 1, 5, 29, 0))

    def test_unknown_tz_label_is_loud(self):
        with self.assertRaises(cli.CliError):
            cli._parse_usage_output(
                "Usage: 14%\nresets Jan 1 at 11:29 PM XYZ\n", self.NOW)

    def test_auto_usage_end_to_end_cst_binary(self):
        # _auto_usage 全路径：假 subscription-status 出 CST 形状，
        # 经 PINGS2_SUBSCRIPTION_STATUS_BIN 注入，必须落得出戳值。
        import stat as _stat
        d = tempfile.mkdtemp(prefix="substat-")
        binp = os.path.join(d, "subscription-status")
        with open(binp, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n"
                    "echo 'Usage: 14% of weekly limit.'\n"
                    "echo 'Weekly limit resets Jan 1 at 11:29 PM CST'\n")
        os.chmod(binp, os.stat(binp).st_mode | _stat.S_IEXEC)
        old = os.environ.get("PINGS2_SUBSCRIPTION_STATUS_BIN")
        os.environ["PINGS2_SUBSCRIPTION_STATUS_BIN"] = binp
        try:
            pct, reset = cli._auto_usage(self.NOW)
        finally:
            if old is None:
                os.environ.pop("PINGS2_SUBSCRIPTION_STATUS_BIN", None)
            else:
                os.environ["PINGS2_SUBSCRIPTION_STATUS_BIN"] = old
        self.assertEqual(pct, 0.14)
        self.assertEqual(reset, 1798817340)


class BranchPushTest(unittest.TestCase):
    """分支推送通道的形态：_branch_push 逐文件一提交（board/
    stamps 既有口径），branch_batch_push 整批一提交（快照分发
    用）。_gh_push 是两者共用的单次调用点——以假 subprocess
    记录 argv 核对，不碰真实 shim。"""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="push-")
        self.board_dir = os.path.join(self.root, "board")
        os.makedirs(self.board_dir)
        self.calls = []
        self._orig_run = cli.subprocess.run

        def fake_run(args, **kw):
            self.calls.append(list(args))
            import types
            return types.SimpleNamespace(
                returncode=0, stdout='{"changed": true}', stderr="")
        cli.subprocess.run = fake_run

    def tearDown(self):
        cli.subprocess.run = self._orig_run

    def _file(self, name):
        p = os.path.join(self.board_dir, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write("x\n")
        return p

    def test_branch_push_per_file(self):
        push = cli._branch_push(self.root, "o/r", "board",
                                gh_bin="/bin/gh")
        push([self._file("1.tsv"), self._file("2.tsv")], "msg")
        self.assertEqual(len(self.calls), 2)  # 逐文件各一提交
        for call, name in zip(self.calls, ("1.tsv", "2.tsv")):
            self.assertIn(f"board/{name}={os.path.join(self.board_dir, name)}",
                          call)

    def test_batch_push_single_commit(self):
        push = cli.branch_batch_push("o/r", "world", gh_bin="/bin/gh")
        p1, p2 = self._file("a.json"), self._file("b.json")
        push([("snapshot/world.json", p1), ("snapshot/inbox/x.json", p2)],
             "snap", deletes=["snapshot/inbox/gone.json"])
        self.assertEqual(len(self.calls), 1)  # 整批一棵树一次提交
        call = self.calls[0]
        self.assertIn(f"snapshot/world.json={p1}", call)
        self.assertIn(f"snapshot/inbox/x.json={p2}", call)
        i = call.index("--delete")
        self.assertEqual(call[i + 1], "snapshot/inbox/gone.json")

    def test_push_failure_raises(self):
        def fail_run(args, **kw):
            import types
            return types.SimpleNamespace(
                returncode=1, stdout="", stderr="HTTP 429 绊线")
        cli.subprocess.run = fail_run
        push = cli.branch_batch_push("o/r", "world", gh_bin="/bin/gh")
        with self.assertRaises(cli.CliError):
            push([("snapshot/world.json", self._file("a.json"))], "s")



class ChecksLatestRunTest(unittest.TestCase):
    """同名检查重跑：只认最新一次，旧 failure 不永久判 red。"""

    def _checks(self, runs):
        ch = cli.GhChannel(gh_bin="/nonexistent", repos={"pings": "o/r"})
        ch.get_fact = lambda ref: {"head": "abc123"}
        ch._api = lambda method, path, data=None: {"check_runs": runs}
        return ch.checks("pings#1")

    def test_rerun_success_overrides_old_failure(self):
        runs = [
            {"name": "test", "status": "completed",
             "conclusion": "failure", "started_at": "2026-01-01T00:00:00Z",
             "id": 1},
            {"name": "test", "status": "completed",
             "conclusion": "success", "started_at": "2026-01-01T01:00:00Z",
             "id": 2},
        ]
        self.assertEqual(self._checks(runs), "green")

    def test_rerun_failure_is_red(self):
        runs = [
            {"name": "test", "status": "completed",
             "conclusion": "success", "started_at": "2026-01-01T00:00:00Z",
             "id": 1},
            {"name": "test", "status": "completed",
             "conclusion": "failure", "started_at": "2026-01-01T01:00:00Z",
             "id": 2},
        ]
        self.assertEqual(self._checks(runs), "red")

    def test_completed_without_conclusion_is_unknown(self):
        # completed 却无 conclusion：未知，不许判 green。
        runs = [{"name": "test", "status": "completed",
                 "conclusion": None,
                 "started_at": "2026-01-01T00:00:00Z", "id": 1}]
        self.assertEqual(self._checks(runs), "unknown")
        runs.append({"name": "lint", "status": "completed",
                     "conclusion": "success",
                     "started_at": "2026-01-01T00:00:00Z", "id": 2})
        self.assertEqual(self._checks(runs), "unknown")

    def test_other_check_failure_still_red(self):
        runs = [
            {"name": "test", "status": "completed",
             "conclusion": "failure", "started_at": "2026-01-01T00:00:00Z",
             "id": 1},
            {"name": "test", "status": "completed",
             "conclusion": "success", "started_at": "2026-01-01T01:00:00Z",
             "id": 2},
            {"name": "lint", "status": "completed",
             "conclusion": "failure", "started_at": "2026-01-01T00:30:00Z",
             "id": 3},
        ]
        self.assertEqual(self._checks(runs), "red")


class GetFactFallbackTest(unittest.TestCase):
    """get_fact 只 404 回退 issues；其余错误事实未知抛错，
    调用方保留旧缓存，不冒充不存在。"""

    def _channel(self, pulls, issues):
        ch = cli.GhChannel(gh_bin="/nonexistent",
                           repos={"ops": "o/r"})
        calls = []

        def fake_api(method, path, data=None):
            calls.append(path)
            if "/pulls/" in path:
                if isinstance(pulls, Exception):
                    raise pulls
                return pulls
            if isinstance(issues, Exception):
                raise issues
            return issues
        ch._api = fake_api
        return ch, calls

    def test_pulls_404_falls_back_to_issue(self):
        ch, _ = self._channel(
            cli.CliError("gh GET x: HTTP 404 Not Found"),
            {"state": "open", "user": {"login": "bai1"},
             })
        fact = ch.get_fact("ops#1")
        self.assertEqual(fact["kind"], "issue")

    def test_pulls_500_is_unknown_not_issue(self):
        ch, calls = self._channel(
            cli.CliError("gh GET x: HTTP 500 Server Error"),
            {"state": "open", "user": {"login": "bai1"},
             })
        with self.assertRaises(cli.CliError) as cm:
            ch.get_fact("ops#1")
        self.assertIn("事实未知", str(cm.exception))
        self.assertEqual(len(calls), 1)  # 不回退 issues

    def test_issues_404_is_nonexistent(self):
        ch, _ = self._channel(
            cli.CliError("gh GET x: HTTP 404 Not Found"),
            cli.CliError("gh GET x: HTTP 404 Not Found"))
        self.assertIsNone(ch.get_fact("ops#1"))

    def test_issues_429_is_unknown(self):
        ch, _ = self._channel(
            cli.CliError("gh GET x: HTTP 404 Not Found"),
            cli.CliError("gh GET x: HTTP 429 Too Many"))
        with self.assertRaises(cli.CliError):
            ch.get_fact("ops#1")


class ClaimQuotaUnknownTest(CliTestBase):
    """额度未知：读本人戳，不全队刷新；仍未知只阻断池认领，
    指名行照常。"""

    def setUp(self):
        super().setUp()
        self.board.add("池活", ref="ops#20", now=T0)              # 1
        self.board.add("指名活", owner="bai3", ref="ops#21",
                       now=T0)                                    # 2
        self.stamps = os.path.join(
            os.path.dirname(self.board.dir), "stamps")
        os.makedirs(self.stamps, exist_ok=True)
        self._env = os.environ.get("PINGS2_STAMPS_DIR")
        os.environ["PINGS2_STAMPS_DIR"] = self.stamps
        self._orig_refresh = cli.refresh_cache
        self.refresh_calls = []
        cli.refresh_cache = lambda *a: \
            self.refresh_calls.append(1) or ({}, {})

    def tearDown(self):
        cli.refresh_cache = self._orig_refresh
        if self._env is None:
            os.environ.pop("PINGS2_STAMPS_DIR", None)
        else:
            os.environ["PINGS2_STAMPS_DIR"] = self._env

    def test_unknown_blocks_pool_not_named_no_refresh(self):
        rc, out = run(self.board, self.gh, {},
                      ["--as", "bai3", "claim", "1"])
        self.assertEqual(rc, 1)
        self.assertIn("额度未知", out)
        self.assertEqual(self.refresh_calls, [])  # 不全队刷新
        self.assertEqual(self.board.get(1)["state"], "ready")
        rc, out = run(self.board, self.gh, {},
                      ["--as", "bai3", "claim", "2"])
        self.assertEqual(rc, 0)
        self.assertIn("claimed #2 by bai3", out)

    def test_own_stamp_recovers_quota(self):
        with open(os.path.join(self.stamps, "bai3.json"), "w") as f:
            json.dump({"used_pct": 0.1, "last_seen": T0,
                       "reset_at": T0 + 3 * 86400}, f)
        rc, out = run(self.board, self.gh, {},
                      ["--as", "bai3", "claim", "1"])
        self.assertEqual(rc, 0)
        self.assertIn("claimed #1 by bai3", out)
        self.assertEqual(self.refresh_calls, [])


class CollectFactsSignatureTest(unittest.TestCase):
    def test_open_prs_single_signature_no_fallback(self):
        class OldGh:
            def get_fact(self, ref):
                return None

            def open_prs(self):  # 旧无参签名：不回退，响亮抛错
                return {}
        with self.assertRaises(TypeError):
            cli.collect_facts(OldGh(), [{"ref": "ops#1"}])


class RefreshCasTest(unittest.TestCase):
    """refresh CAS 只吞 expect 不符，其余推送失败抛出。"""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="refresh-cas-")
        self.board = Board(os.path.join(self.root, "board"))
        self.board.add("活", ref="ops#1", now=T0)
        tree = os.path.join(self.root, "tree", "stamps")
        os.makedirs(tree)
        with open(os.path.join(tree, "bai1.json"), "w") as f:
            json.dump({"used_pct": 0.1, "last_seen": T0}, f)
        self.tree = os.path.join(self.root, "tree")

        class Gh:
            def repo_snapshot(inner, repo, branch):
                return self.tree

            def get_fact(inner, ref):
                return None

            def open_prs(inner, known=()):
                return {}
        self.ctx = cli.Ctx("bai1", self.board, Gh(), {}, T0)
        self._env = {k: os.environ.get(k) for k in
                     ("PINGS2_STAMPS_DIR", "PINGS2_SNAPSHOT_DIR")}
        os.environ["PINGS2_STAMPS_DIR"] = os.path.join(
            self.root, "stamps")
        os.environ["PINGS2_SNAPSHOT_DIR"] = os.path.join(
            self.root, "snapshot")
        self._orig_push = cli.branch_batch_push

    def tearDown(self):
        cli.branch_batch_push = self._orig_push
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _refresh_with_push_error(self, msg):
        def push(pairs, message, deletes=(), expects=None):
            raise cli.CliError(msg)
        cli.branch_batch_push = lambda repo, branch, gh_bin=None: push
        return cli.refresh_cache(
            self.ctx, list(self.board.rows.values()), None)

    def test_expect_mismatch_swallowed(self):
        facts, members = self._refresh_with_push_error(
            "分支推送失败 o/r@world: HTTP 409 expect_shas "
            "基树核对 {'expect_shas_mismatch': []}")
        self.assertEqual(set(members), {"bai1"})

    def test_other_push_failure_raises(self):
        with self.assertRaises(cli.CliError):
            self._refresh_with_push_error(
                "分支推送失败 o/r@world: HTTP 429 绊线")


class CollectFactsIsolateTest(unittest.TestCase):
    """一行坏 ref/读失败隔离警告，其余照常采集不停管线。"""

    def test_bad_ref_and_read_failure_isolated(self):
        class Gh:
            def get_fact(self, ref):
                if ref == "ops#2":
                    raise cli.CliError("boom")
                return {"state": "open", "ref": ref}
        warnings = []
        facts = cli.collect_facts(Gh(), [
            {"ref": "by940528-sudo/muse-ops#1075"},
            {"ref": "someone/else#1"},
            {"ref": "ops#2"},
            {"ref": "ops#3"}], warnings=warnings)
        self.assertIn("ops#1075", facts)   # 全格式自动规范化采到
        self.assertIn("ops#3", facts)      # 其余照常
        self.assertEqual(len(warnings), 2)  # 坏行+读失败各一警告


class CollectFactsIncrementalTest(unittest.TestCase):
    """增量采集：未变/已关闭复用，只采新与变化 ref。"""

    def test_only_changed_and_new_collected(self):
        calls = []

        class Gh:
            def open_refs(self):
                return {"ops#1": ("issue", 100),
                        "ops#2": ("issue", 200),
                        "ops#4": ("pr", 400)}

            def get_fact(self, ref):
                calls.append(ref)
                return {"kind": "issue", "state": "open",
                        "updated_at": 999, "ref": ref}
        known = {
            "ops#1": {"kind": "issue", "state": "open",
                      "updated_at": 100},
            "ops#2": {"kind": "issue", "state": "open",
                      "updated_at": 150},
            "ops#3": {"kind": "issue", "state": "closed",
                      "updated_at": 50},
        }
        facts = cli.collect_facts(
            Gh(), [{"ref": "ops#1"}, {"ref": "ops#2"},
                   {"ref": "ops#3"}], known=known)
        self.assertEqual(sorted(calls), ["ops#2", "ops#4"])
        self.assertIs(facts["ops#1"], known["ops#1"])
        self.assertIs(facts["ops#3"], known["ops#3"])
        self.assertIn("ops#4", facts)  # open PR 审查义务来源


class StampOldFormatTest(CliTestBase):
    """落戳清本人旧格式文件，旧字段不沿用。"""

    def test_stamp_clears_own_txt_and_capabilities(self):
        root = os.path.dirname(self.board.dir)
        stamps = os.path.join(root, "stamps")
        os.makedirs(stamps, exist_ok=True)
        with open(os.path.join(stamps, "bai1.txt"), "w") as f:
            f.write("used_pct 93\n")
        with open(os.path.join(stamps, "bai1.json"), "w") as f:
            json.dump({"used_pct": 0.5, "last_seen": T0,
                       "capabilities": ["x"]}, f)
        with open(os.path.join(stamps, "bai2.txt"), "w") as f:
            f.write("keep\n")
        orig = cli._auto_usage
        cli._auto_usage = lambda now: (0.2, T0 + 86400)
        env = os.environ.pop("PINGS2_STAMPS_PUSH", None)
        try:
            rc, out = run(self.board, self.gh, self.members,
                          ["--as", "bai1", "stamp",
                           "--template-ver", "team-next-template-v35"])
        finally:
            cli._auto_usage = orig
            if env is not None:
                os.environ["PINGS2_STAMPS_PUSH"] = env
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(
            os.path.join(stamps, "bai1.txt")))
        self.assertTrue(os.path.exists(
            os.path.join(stamps, "bai2.txt")))  # 只清本人
        with open(os.path.join(stamps, "bai1.json")) as f:
            stamp = json.load(f)
        self.assertNotIn("capabilities", stamp)
        self.assertEqual(stamp["template_ver"],
                         "team-next-template-v35")



if __name__ == "__main__":
    unittest.main()
