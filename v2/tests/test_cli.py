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

    def open_prs(self):
        return {r: f for r, f in self.facts.items()
                if f.get("kind") == "pr" and f.get("state") == "open"}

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
            "author": author, "head": head, "comments": [],
            "labels": [], "changed_files": 1, "additions": 10}
    fact.update(kw)
    return fact


def run(board, gh, members, argv, now=T0):
    buf, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf), \
            contextlib.redirect_stderr(err):
        rc = cli.main(argv, board=board, gh=gh, members=members,
                      config={}, now=now)
    # 错误指路走 stderr，测试要能断言它，不能吞掉。
    return rc, buf.getvalue() + err.getvalue()


class CliTestBase(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp(prefix="board-")
        self.board = Board(os.path.join(d, "board"))
        self.gh = FakeGh()
        self.members = {
            "bai1": {"used_pct": 0.1, "last_seen": T0},
            "bai2": {"used_pct": 0.1, "last_seen": T0},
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
                          members=None, config={}, now=T0)
        self.assertEqual(rc, 1)
        self.assertEqual(self.board.get(1)["state"], "ready")


class CorrectTest(CliTestBase):
    def test_correct_whitelist(self):
        self.board.add("活", ref="ops#4", now=T0)
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "correct", "1", "excluded",
                       "bai2"])
        self.assertEqual(rc, 0)
        self.assertEqual(self.board.get(1)["excluded"], "bai2")
        rc, _ = run(self.board, self.gh, self.members,
                    ["--as", "bai1", "correct", "1", "owner", "bai2"])
        self.assertEqual(rc, 1)  # 白名单外字段拒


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
        # bai1 的 doing 行，租约已过期 -> lease_expired finding
        self.board.add("在办的活", ref="ops#11", now=T0 - 7200)
        self.board.claim(3, "bai1", now=T0 - 7200)
        self.members["bai9"] = {"used_pct": 0.1,
                                "last_seen": T0 - 20000}

    def test_next_three_sections_and_on_duty_filter(self):
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai9", "next"], now=T0)
        self.assertEqual(rc, 0)
        self.assertIn("-- 本人活（bai9）--", out)
        self.assertIn("指名活", out)          # 指名义务照常呈现
        self.assertIn("-- 可认领 --", out)
        self.assertIn("不在岗", out)          # 静默超阈：池段被过滤
        self.assertNotIn("池活", out)
        self.assertIn("-- findings（与本人相关）--", out)
        self.assertLessEqual(len(out.rstrip().splitlines()), 40)

    def test_next_claimable_shown_when_on_duty(self):
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "next"], now=T0)
        self.assertEqual(rc, 0)
        self.assertIn("池活", out)
        self.assertIn("lease_expired", out)   # 本人相关 finding 出现
        self.assertIn("在办的活", out)


class CountingGh(FakeGh):
    """计 get_fact/open_prs 调用数的假通道：快照命中时应为 0。"""

    def __init__(self):
        super().__init__()
        self.calls = 0

    def get_fact(self, ref):
        self.calls += 1
        return super().get_fact(ref)

    def open_prs(self):
        self.calls += 1
        return super().open_prs()


class NextCacheTest(CliTestBase):
    """去中心化 next：新鲜共享缓存本地 derive（零 gh 调用）；
    缓存缺失/陈旧且刷新失败时按板面派生，池活不被藏住。"""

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

    def test_missing_cache_refresh_fails_still_shows_pool(self):
        # gh 假通道无 repo_snapshot：刷新失败降级板面派生，
        # 池活照常呈现，不呈现假「没活」。
        rc, out = self._next()
        self.assertEqual(rc, 0)
        self.assertIn("板面本地派生", out.splitlines()[0])
        self.assertIn("池活", out)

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
        self.assertIn("板面本地派生", out.splitlines()[0])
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
    随戳走并在重戳时沿用。推送通道以假 _branch_push 截获。"""

    def setUp(self):
        d = tempfile.mkdtemp(prefix="stamp-push-")
        self.board = Board(os.path.join(d, "board"))
        self.stamps = os.path.join(d, "stamps")
        self.env_keys = ("PINGS2_STAMPS_DIR", "PINGS2_STAMPS_PUSH",
                         "PINGS2_STAMPS_REPO", "PINGS2_STAMPS_BRANCH")
        self._env = {k: os.environ.get(k) for k in self.env_keys}
        os.environ["PINGS2_STAMPS_DIR"] = self.stamps
        self.pushes = []          # (root, repo, branch)
        self.sent = []            # (paths, message)
        self._orig_branch_push = cli._branch_push

        def fake_branch_push(root, repo, branch, gh_bin=None):
            self.pushes.append((root, repo, branch))

            def push(paths, message):
                self.sent.append((list(paths), message))
            return push
        cli._branch_push = fake_branch_push

    def tearDown(self):
        cli._branch_push = self._orig_branch_push
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _stamp(self, argv, now=T0):
        return run(self.board, FakeGh(), {}, argv, now=now)

    def test_no_push_by_default(self):
        rc, _ = self._stamp(["--as", "bai1", "stamp",
                             "--used-pct", "0.3"])
        self.assertEqual(rc, 0)
        self.assertEqual(self.pushes, [])
        self.assertTrue(os.path.isfile(
            os.path.join(self.stamps, "bai1.json")))

    def test_push_to_stamps_branch_when_enabled(self):
        os.environ["PINGS2_STAMPS_PUSH"] = "api"
        rc, out = self._stamp(["--as", "bai1", "stamp",
                               "--used-pct", "0.3",
                               "--reset-at", "1799999999"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.pushes), 1)
        _root, repo, branch = self.pushes[0]
        self.assertEqual(repo, "by940528-sudo/muse-pings")
        self.assertEqual(branch, "stamps")
        paths, message = self.sent[0]
        self.assertEqual(paths, [os.path.join(self.stamps,
                                              "bai1.json")])
        self.assertEqual(message, "stamp bai1")
        self.assertIn("pushed stamps/bai1.json -> stamps", out)
        with open(paths[0], encoding="utf-8") as f:
            stamp = json.load(f)
        self.assertEqual(stamp["reset_at"], 1799999999)

    def test_reset_at_carried_forward(self):
        rc, _ = self._stamp(["--as", "bai1", "stamp",
                             "--used-pct", "0.3",
                             "--reset-at", "1799999999"])
        self.assertEqual(rc, 0)
        rc, _ = self._stamp(["--as", "bai1", "stamp",
                             "--used-pct", "0.4"], now=T0 + 5)
        self.assertEqual(rc, 0)
        with open(os.path.join(self.stamps, "bai1.json"),
                  encoding="utf-8") as f:
            stamp = json.load(f)
        self.assertEqual(stamp["reset_at"], 1799999999)
        self.assertEqual(stamp["last_seen"], T0 + 5)
        self.assertEqual(stamp["used_pct"], 0.4)

    def test_stamp_requires_fresh_used_pct(self):
        # 缺 --used-pct 不许沿用旧值冒充现状（陈旧用量让全队
        # 误判谁有量、额度门误拦/漏拦）。
        rc, out = self._stamp(["--as", "bai1", "stamp"])
        self.assertNotEqual(rc, 0)
        self.assertIn("--used-pct", out)

    def test_merge_stamps_json_inherits_txt_fields(self):
        # json 戳没带 reset_at/gm 时继承 txt 戳：reset_at 一丢
        # √t 门失效（t=1 不拦人）。
        os.makedirs(self.stamps, exist_ok=True)
        with open(os.path.join(self.stamps, "bai1.txt"), "w") as f:
            f.write("1798290000\nused_pct: 70\n"
                    "reset_at: 2026-12-30 14:11 JST\n"
                    "gm_cum: 123\n"
                    "gm_segments: core@1798295613:member|repo_read=2\n")
        with open(os.path.join(self.stamps, "bai1.json"), "w") as f:
            json.dump({"used_pct": 0.83, "last_seen": 1798295000}, f)
        members = cli.merge_stamps(self.stamps)
        self.assertEqual(members["bai1"]["used_pct"], 0.83)
        self.assertEqual(members["bai1"]["reset_at"], 1798607460)
        self.assertEqual(members["bai1"]["gm_cum"], 123)
        self.assertTrue(members["bai1"]["gm_segments"])

    def test_merge_stamps_rejects_percent_integer(self):
        # 旧版落戳把百分数整数写成 used_pct（70 而非 0.70）：
        # 不兼容纠正，响亮报错指路 pull 最新重新 stamp，
        # 否则面板显示 7000%、全队误判用量。
        os.makedirs(self.stamps, exist_ok=True)
        with open(os.path.join(self.stamps, "bai12.json"), "w") as f:
            json.dump({"used_pct": 70, "last_seen": 1798295737}, f)
        with self.assertRaises(cli.CliError) as cm:
            cli.merge_stamps(self.stamps)
        self.assertIn("bai12.json", str(cm.exception))
        self.assertIn("0.94", str(cm.exception))

    def test_stamp_rejects_percent_integer(self):
        rc, out = self._stamp(
            ["--as", "bai1", "stamp", "--used-pct", "70"])
        self.assertNotEqual(rc, 0)
        self.assertIn("0.94", out)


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

if __name__ == "__main__":
    unittest.main()
