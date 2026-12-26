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
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), \
            contextlib.redirect_stderr(io.StringIO()):
        rc = cli.main(argv, board=board, gh=gh, members=members,
                      config={}, now=now)
    return rc, buf.getvalue()


class CliTestBase(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp(prefix="board-")
        self.board = Board(os.path.join(d, "board"))
        self.gh = FakeGh()
        self.members = {
            "bai1": {"used_pct": 0.1, "last_seen": T0,
                     "capabilities": ["deploy"]},
            "bai2": {"used_pct": 0.1, "last_seen": T0,
                     "capabilities": []},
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
                     "--ref", "ops#2", "--capability", "deploy"])
        self.assertEqual(rc, 0)
        # capability 只是提示：无 deploy 自报的 bai2 照样认领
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


class CorrectTest(CliTestBase):
    def test_correct_whitelist(self):
        self.board.add("活", ref="ops#4", now=T0)
        rc, out = run(self.board, self.gh, self.members,
                      ["--as", "bai1", "correct", "1", "capability",
                       "deploy"])
        self.assertEqual(rc, 0)
        self.assertEqual(self.board.get(1)["capability"], "deploy")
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
        self.assertEqual(
            self.gh.posted,
            [(self.REF, "verdict: approve @abcdef12 by bai1")])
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

    def test_merge_refused_when_checks_unknown(self):
        self.gh.checks_map[self.REF] = "unknown"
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
                                "last_seen": T0 - 20000,
                                "capabilities": []}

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


class NextSnapshotTest(CliTestBase):
    """next 取数两条路：新鲜快照直读（零 gh 调用）、过期/缺失/
    两份不同轮一律回退 live。快照写在缺省目录
    <board 上级>/snapshot，形状与 publish 产出一致。"""

    def setUp(self):
        super().setUp()
        self.gh = CountingGh()
        self.board.add("快照指名活", owner="bai1", ref="ops#9",
                       now=T0)
        self.board.add("快照池活", ref="ops#10", now=T0)
        self.board.add("快照在办活", ref="ops#11", now=T0)
        self.board.claim(3, "bai1", now=T0)
        self.snap = os.path.join(
            os.path.dirname(self.board.dir), "snapshot")
        self._env = os.environ.get("PINGS2_SNAPSHOT_DIR")
        os.environ.pop("PINGS2_SNAPSHOT_DIR", None)

    def tearDown(self):
        if self._env is None:
            os.environ.pop("PINGS2_SNAPSHOT_DIR", None)
        else:
            os.environ["PINGS2_SNAPSHOT_DIR"] = self._env

    def _write_snapshot(self, gen, inbox_gen=None):
        world = {
            "generated_at": gen,
            "obligations": {"bai1": [], "pool": []},
            "findings": [{
                "expectation": "lease_expired",
                "target": {"type": "row", "id": 3},
                "evidence": "lease_until passed"}],
            "capacity": {},
        }
        inbox = {
            "member": "bai1",
            "generated_at": gen if inbox_gen is None else inbox_gen,
            "obligations": [{
                "kind": "work", "row": 1, "ref": "ops#9",
                "blocked_by": []}],
            "available": [{
                "kind": "claim", "row": 2, "ref": "ops#10",
                "claimable_by": ["bai1"]}],
        }
        os.makedirs(os.path.join(self.snap, "inbox"),
                    exist_ok=True)
        with open(os.path.join(self.snap, "world.json"), "w",
                  encoding="utf-8") as f:
            json.dump(world, f)
        with open(os.path.join(self.snap, "inbox", "bai1.json"),
                  "w", encoding="utf-8") as f:
            json.dump(inbox, f)

    def _next(self):
        return run(self.board, self.gh, self.members,
                   ["--as", "bai1", "next"], now=T0)

    def test_fresh_snapshot_used_without_gh_calls(self):
        self._write_snapshot(T0)
        rc, out = self._next()
        self.assertEqual(rc, 0)
        self.assertEqual(self.gh.calls, 0)  # 不调 collect
        first = out.splitlines()[0]
        self.assertIn("发布快照", first)     # 简报标注来源
        self.assertIn("快照指名活", out)     # 指名义务来自 inbox
        self.assertIn("快照池活", out)       # 可认领来自 inbox
        self.assertIn("lease_expired", out)  # findings 来自 world

    def test_stale_snapshot_falls_back_to_live(self):
        self._write_snapshot(T0 - cli.SNAPSHOT_MAX_AGE_SEC - 1)
        rc, out = self._next()
        self.assertEqual(rc, 0)
        self.assertGreater(self.gh.calls, 0)
        self.assertEqual(out.splitlines()[0], "数据：实时采集")

    def test_missing_snapshot_falls_back_to_live(self):
        rc, out = self._next()
        self.assertEqual(rc, 0)
        self.assertGreater(self.gh.calls, 0)
        self.assertEqual(out.splitlines()[0], "数据：实时采集")

    def test_mismatched_generations_fall_back_to_live(self):
        self._write_snapshot(T0, inbox_gen=T0 - 5)
        rc, out = self._next()
        self.assertEqual(rc, 0)
        self.assertGreater(self.gh.calls, 0)
        self.assertEqual(out.splitlines()[0], "数据：实时采集")

    def test_snapshot_dir_env_override(self):
        self._write_snapshot(T0)
        other = os.path.join(
            os.path.dirname(self.board.dir), "elsewhere")
        os.rename(self.snap, other)
        os.environ["PINGS2_SNAPSHOT_DIR"] = other
        rc, out = self._next()
        self.assertEqual(rc, 0)
        self.assertEqual(self.gh.calls, 0)
        self.assertIn("发布快照", out.splitlines()[0])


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
                             "--reset-at", "1799999999"])
        self.assertEqual(rc, 0)
        rc, _ = self._stamp(["--as", "bai1", "stamp"], now=T0 + 5)
        self.assertEqual(rc, 0)
        with open(os.path.join(self.stamps, "bai1.json"),
                  encoding="utf-8") as f:
            stamp = json.load(f)
        self.assertEqual(stamp["reset_at"], 1799999999)
        self.assertEqual(stamp["last_seen"], T0 + 5)


class FakeGhApi:
    """内存版 gh --raw 通道：只实现 git 树/blob 两读。
    blob 读回按真实 shim 契约：返回解码并解析后的文件内容
    （JSON 文件即对象），不是 GitHub 的 base64 信封。"""

    def __init__(self, files):
        # files: {仓内路径: bytes}
        self.files = files
        self.shas = {}
        for i, p in enumerate(sorted(files)):
            self.shas[p] = f"sha{i}"

    def _api(self, method, path):
        if "/git/trees/" in path:
            return {"truncated": False, "tree": [
                {"path": p, "type": "blob", "sha": s}
                for p, s in self.shas.items()]}
        if "/git/blobs/" in path:
            sha = path.rsplit("/", 1)[1]
            for p, s in self.shas.items():
                if s == sha:
                    return json.loads(self.files[p].decode("utf-8"))
        raise cli.CliError(f"未知路径 {path}")


class SyncBranchFilesTest(unittest.TestCase):
    def setUp(self):
        self.dest = tempfile.mkdtemp(prefix="stamp-sync-")

    def test_mirror_writes_overwrites_and_prunes(self):
        with open(os.path.join(self.dest, "bai1.json"), "w",
                  encoding="utf-8") as f:
            f.write('{"used_pct": 0.1}')
        with open(os.path.join(self.dest, "ghost.json"), "w",
                  encoding="utf-8") as f:
            f.write('{"used_pct": 0.9}')
        gh = FakeGhApi({
            "stamps/bai1.json": b'{"used_pct": 0.2}',
            "stamps/bai2.json": b'{"used_pct": 0.5}',
            "stamps/bai0.txt": b"old format, not mirrored",
            "stamps/batches/x.json": b"nested, not mirrored",
        })
        names = cli.sync_branch_files(
            gh, "by940528-sudo/muse-pings", "stamps", "stamps",
            self.dest)
        self.assertEqual(names, ["bai1.json", "bai2.json"])
        with open(os.path.join(self.dest, "bai1.json"), "rb") as f:
            self.assertEqual(f.read(), b'{"used_pct": 0.2}')
        self.assertTrue(os.path.isfile(
            os.path.join(self.dest, "bai2.json")))
        self.assertFalse(os.path.exists(
            os.path.join(self.dest, "ghost.json")))  # 分支没有的删掉
        self.assertFalse(os.path.exists(
            os.path.join(self.dest, "bai0.txt")))     # 只镜像 .json

    def test_txt_dict_result_refused(self):
        # 通道把错误体（dict）当 .txt 内容返回时炸响，不落盘。
        class DictTxtGh(FakeGhApi):
            def _api_blob(self, path):
                return {"message": "tripwire block"}
        gh = DictTxtGh({"stamps/bai0.txt": b"1798288098\nused_pct: 19\n"})
        with self.assertRaises(cli.CliError):
            cli.sync_branch_files(gh, "r", "stamps", "stamps",
                                  self.dest, suffix=".txt")
        self.assertFalse(os.path.exists(
            os.path.join(self.dest, "bai0.txt")))

    def test_unchanged_local_file_not_refetched(self):
        # 本地文件 git-blob-sha 与分支一致时不读 blob。
        import hashlib
        raw = b'{"used_pct": 0.2}'
        sha = hashlib.sha1(
            b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        with open(os.path.join(self.dest, "bai1.json"), "wb") as f:
            f.write(raw)

        class CountingGh(FakeGhApi):
            def __init__(self, files, shas):
                super().__init__(files)
                self.shas = shas
                self.blob_reads = 0

            def _api_blob(self, path):
                self.blob_reads += 1
                return {"used_pct": 0.2}
        gh = CountingGh({"stamps/bai1.json": raw},
                        {"stamps/bai1.json": sha})
        names = cli.sync_branch_files(
            gh, "r", "stamps", "stamps", self.dest)
        self.assertEqual(names, ["bai1.json"])
        self.assertEqual(gh.blob_reads, 0)

    def test_truncated_tree_refused(self):
        gh = FakeGhApi({})
        gh._api_orig = gh._api
        gh._api = lambda m, p: {"truncated": True, "tree": []}
        with self.assertRaises(cli.CliError):
            cli.sync_branch_files(gh, "r", "stamps", "stamps",
                                  self.dest)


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


if __name__ == "__main__":
    unittest.main()
