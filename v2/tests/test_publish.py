"""publish.py 测试：python3 tests/test_publish.py 直接跑，零第三方依赖。

全程走假 gh 通道＋临时 board/stamps 目录，不碰网络与真实数据。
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
import derive
import meter
import publish
from ledger import Board

T0 = 1_700_000_000


def gh_item(repo, number, kind, title, owner="someone"):
    """publish 归一条目形状（PanelGhChannel.open_items 的产出）。"""
    return {"id": f"{repo}#{number}",
            "ref": publish.repo_ref(repo, number), "kind": kind,
            "repo": repo, "number": number, "title": title,
            "state": "open", "created_at": T0 - 100,
            "updated_at": T0 - 50, "blocked_by": [], "owner": owner,
            "url": f"https://github.com/{repo}/issues/{number}"}


class FakeGh:
    def __init__(self):
        self.facts = {}
        self.items = [
            gh_item("by940528-sudo/muse-ops", 9, "issue", "单九"),
            gh_item("by940528-sudo/muse-ops", 10, "issue", "单十"),
            gh_item("by940528-sudo/muse-pings", 510, "pull", "PR十"),
        ]

    def get_fact(self, ref):
        return self.facts.get(ref)

    def open_prs(self):
        return {r: f for r, f in self.facts.items()
                if f.get("kind") == "pr" and f.get("state") == "open"}

    def open_items(self):
        return list(self.items)


def issue_fact(state="open"):
    return {"kind": "issue", "state": state, "merged": False,
            "author": "bai2", "head": "", "comments": [], "labels": [],
            "changed_files": 0, "additions": 0}


def pr_fact(author="bai3"):
    return {"kind": "pr", "state": "open", "merged": False,
            "author": author, "head": "abcdef1234567890", "comments": [],
            "labels": [], "changed_files": 1, "additions": 10}


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class PublishTestBase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="publish-")
        self.board = Board(os.path.join(self.root, "board"))
        self.out = os.path.join(self.root, "out")
        self.gh = FakeGh()
        self.members = {
            "bai1": {"used_pct": 0.1, "last_seen": T0,
                     "capabilities": []},
            "bai2": {"used_pct": 0.1, "last_seen": T0 - 20000,
                     "capabilities": []},
        }
        self.board.add("池活", ref="ops#10", now=T0)                    # 1
        self.board.add("指名活", owner="bai1", ref="ops#9", now=T0)    # 2
        self.board.add("静默者的活", owner="bai2", ref="ops#12",
                       now=T0)                                          # 3
        self.gh.facts["ops#9"] = issue_fact()
        self.gh.facts["ops#10"] = issue_fact()
        self.gh.facts["ops#12"] = issue_fact(state="closed")
        self.gh.facts["pings#510"] = pr_fact()


class WorldTest(PublishTestBase):
    def test_world_and_inbox_shapes(self):
        publish.run_world(self.board, self.gh, self.members,
                          self.out, T0)
        world = read_json(os.path.join(self.out, "world.json"))
        self.assertEqual(world["generated_at"], T0)
        for key in ("obligations", "findings", "capacity"):
            self.assertIn(key, world)
        self.assertEqual(world["capacity"]["claimable"], 1)

        bai1 = read_json(os.path.join(self.out, "inbox", "bai1.json"))
        self.assertEqual(bai1["member"], "bai1")
        self.assertEqual(bai1["generated_at"], T0)
        own_rows = [o["row"] for o in bai1["obligations"]
                    if o["kind"] == "work"]
        self.assertEqual(own_rows, [2])
        avail = {(o["kind"], o.get("row"), o.get("ref"))
                 for o in bai1["available"]}
        self.assertIn(("claim", 1, "ops#10"), avail)
        self.assertIn(("review", None, "pings#510"), avail)

    def test_inbox_filter_matches_cli_on_duty(self):
        # 在岗过滤与 cli next 是同一个实现（cli.on_duty），不是副本。
        self.assertIs(publish.cli.on_duty, cli.on_duty)
        cfg = dict(derive.DEFAULT_CONFIG)
        self.assertTrue(cli.on_duty(self.members["bai1"], T0, cfg))
        self.assertFalse(cli.on_duty(self.members["bai2"], T0, cfg))
        publish.run_world(self.board, self.gh, self.members,
                          self.out, T0)
        bai2 = read_json(os.path.join(self.out, "inbox", "bai2.json"))
        # 静默者：池段被过滤干净，但指名义务永不过滤、照常呈现。
        self.assertEqual(bai2["available"], [])
        own_rows = [o["row"] for o in bai2["obligations"]
                    if o["kind"] == "work"]
        self.assertEqual(own_rows, [3])


class PanelTest(PublishTestBase):
    def _readings(self):
        # 两窗分属两个计数器：A 窗 [T0, T0+3600) 两条读数，
        # B 窗 [T0+3600, T0+7200) 一条（panel 窗过滤要求
        # start < now，故 now 取 B 窗内 T0+3700）。
        return [
            meter.stamp_reading("account", "A",
                                {"used": 100, "limit": 5000,
                                 "reset_at": T0 + 3600}, T0 + 100,
                                via="member"),
            meter.stamp_reading("account", "A",
                                {"used": 130, "limit": 5000,
                                 "reset_at": T0 + 3600}, T0 + 200,
                                via="member"),
            meter.stamp_reading("account", "B",
                                {"used": 150, "limit": 5000,
                                 "reset_at": T0 + 7200}, T0 + 3700,
                                via="clerk"),
        ]

    def _summary(self, readings=None):
        calls = [{"credential": "cred-m", "actor": "bai1",
                  "category": "issues", "count": 40,
                  "reset_at": T0 + 3600}]
        registry = {"cred-m": {"account": "account", "kind": "member"}}
        return meter.summarize(readings or self._readings(),
                               calls, registry)

    def _run(self, **kw):
        kw.setdefault("collector_clone", "")
        return publish.run_panel(self.board, self.gh, self._summary(),
                                 self.out, T0 + 3700,
                                 readings=self._readings(), **kw)

    def test_payload_shape(self):
        payload = self._run()
        on_disk = read_json(os.path.join(self.out, "payload.json"))
        self.assertEqual(on_disk, payload)
        self.assertEqual(payload["schema"], 2)
        self.assertEqual(payload["generated_at"], T0 + 3700)
        self.assertNotIn("collector_code", payload)  # 克隆为空：整节不发
        acct = payload["pools"]["account"]
        self.assertEqual(acct["last_reading_at"], T0 + 3700)
        self.assertEqual(len(acct["windows"]), 2)
        for w in acct["windows"]:
            self.assertEqual(set(w), {"reset_at", "start", "total",
                                      "unattributed", "by_actor",
                                      "by_category", "segments",
                                      "counter"})
        wa, wb = acct["windows"]
        self.assertEqual((wa["total"], wa["counter"]), (130, "a"))
        self.assertEqual((wb["total"], wb["counter"]), (150, "b"))
        counts = payload["snapshot"]["counts"]
        self.assertEqual(counts["board_rows"], 3)
        self.assertEqual(counts["open_issues"], 2)
        self.assertEqual(counts["open_pulls"], 1)
        self.assertEqual(counts["blocked"], 0)
        self.assertEqual(counts["bai0_mentions"], 0)
        self.assertEqual(payload["snapshot"]["generated_at"], T0 + 3700)
        for w in payload["warnings"]:
            self.assertEqual(set(w), {"code", "detail", "pool",
                                      "reset_at", "severity"})

    def test_window_segments(self):
        # D2：segments 从原始读数重建：[窗起,0] 起、累计 max、
        # 只记变化点；总量仍以 meter 窗为准。
        payload = self._run()
        wa, wb = payload["pools"]["account"]["windows"]
        # A 窗已闭合（reset <= now）：末点补 [reset_at, total] 收尾点。
        self.assertEqual(wa["segments"],
                         [[[T0, 0], [T0 + 100, 100], [T0 + 200, 130],
                           [T0 + 3600, 130]]])
        # B 窗未闭合：不补未来点。
        self.assertEqual(wb["segments"],
                         [[[T0 + 3600, 0], [T0 + 3700, 150]]])

    def test_snapshot_items(self):
        # D1：items 19 字段齐全；板行 ref 解析到 open 单据时
        # title 发单据标题、行文本进 row_title；work_status
        # 由板行派生；counts_by_repo 与列表同源。
        payload = self._run()
        snap = payload["snapshot"]
        want_keys = {"id", "ref", "kind", "repo", "repo_short",
                     "number", "title", "row_title", "state", "owner",
                     "created_at", "updated_at", "url", "blocked_by",
                     "blocked", "mentions_bai0", "board_state",
                     "work_status", "work_owners"}
        self.assertEqual(len(snap["items"]), 6)  # 3 单据/PR＋3 板行
        for it in snap["items"]:
            self.assertEqual(set(it), want_keys)
        by_id = {it["id"]: it for it in snap["items"]}
        row1 = by_id["board:1"]  # ref=ops#10
        self.assertEqual(row1["title"], "单十")
        self.assertEqual(row1["row_title"], "池活")
        self.assertEqual(row1["board_state"], "ready")
        issue9 = by_id["by940528-sudo/muse-ops#9"]
        self.assertEqual(issue9["work_status"], "ready")
        self.assertEqual(issue9["work_owners"], ["bai1"])
        self.assertEqual(issue9["url"],
                         "https://github.com/by940528-sudo/muse-ops"
                         "/issues/9")
        self.assertEqual(snap["counts_by_repo"], {
            "by940528-sudo/muse-ops": {
                "repo_short": "ops", "open_issues": 2, "open_pulls": 0},
            "by940528-sudo/muse-pings": {
                "repo_short": "pings", "open_issues": 0,
                "open_pulls": 1},
        })
        self.assertEqual(snap["bai0_mention_ids"], [])

    def test_blocked_graph_and_bai0_mentions(self):
        # D1：板行 gate 派生 blocked/blocked_by；同单据内部
        # gate 不算单据阻塞自己；bai0 点名只认 owner=bai0 的行。
        self.board.add("阻塞源", owner="bai2", ref="ops#10",
                       now=T0)                                       # 4
        self.board.add("被阻塞行", owner="bai1", ref="ops#9",
                       blocked_by=4, now=T0)                         # 5
        self.board.add("点名活", owner="bai0", ref="ops#10",
                       now=T0)                                       # 6
        payload = self._run()
        snap = payload["snapshot"]
        by_id = {it["id"]: it for it in snap["items"]}
        self.assertTrue(by_id["board:5"]["blocked"])
        self.assertEqual(by_id["board:5"]["blocked_by"], ["board:4"])
        issue9 = by_id["by940528-sudo/muse-ops#9"]
        self.assertEqual(issue9["work_status"], "blocked")
        self.assertEqual(issue9["work_owners"], ["bai1"])
        # ops#10 名下两行互不 gate、行 4 本身不阻塞 -> 单据不阻塞。
        issue10 = by_id["by940528-sudo/muse-ops#10"]
        self.assertNotEqual(issue10["work_status"], "blocked")
        self.assertEqual(snap["counts"]["blocked"], 1)
        self.assertEqual(snap["counts"]["bai0_mentions"], 1)
        self.assertEqual(snap["bai0_mention_ids"], ["board:6"])

    def test_multi_counter_window_omits_counter(self):
        # D3：A/B 同窗（两计数器同 reset）时 counter 不发，
        # 并随行 counter_identity_conflict 警告。
        readings = [
            meter.stamp_reading("account", "A",
                                {"used": 100, "limit": 5000,
                                 "reset_at": T0 + 3600}, T0 + 600,
                                via="member"),
            meter.stamp_reading("account", "B",
                                {"used": 150, "limit": 5000,
                                 "reset_at": T0 + 3600}, T0 + 600,
                                via="clerk"),
        ]
        payload = publish.run_panel(
            self.board, self.gh, self._summary(readings), self.out,
            T0 + 600, readings=readings, collector_clone="")
        windows = payload["pools"]["account"]["windows"]
        self.assertEqual(len(windows), 1)
        self.assertEqual(windows[0]["total"], 150)  # 取大不相加
        self.assertNotIn("counter", windows[0])
        self.assertEqual(len(windows[0]["segments"]), 2)  # 按计数器分套
        codes = [w["code"] for w in payload["warnings"]]
        self.assertIn("counter_identity_conflict", codes)


class CollectorCodeTest(unittest.TestCase):
    def _git(self, cwd, *args):
        import subprocess
        subprocess.run(["git", "-C", cwd, *args], check=True,
                       capture_output=True, text=True)

    def test_collector_code_states(self):
        # D4：无克隆 -> None；有头无 origin -> code_stale=None
        # （未知不冒充新鲜）；与 origin 一致 -> False；已跟踪
        # 代码改动 -> True 且 dirty 列出路径。
        self.assertIsNone(publish.collector_code(""))
        self.assertIsNone(publish.collector_code("/nonexistent-xyz"))
        root = tempfile.mkdtemp(prefix="collector-")
        self._git(root, "init", "-q")
        self._git(root, "config", "user.email", "t@example.invalid")
        self._git(root, "config", "user.name", "t")
        os.makedirs(os.path.join(root, "v2"))
        with open(os.path.join(root, "v2", "x.py"), "w") as f:
            f.write("x = 1\n")
        self._git(root, "add", ".")
        self._git(root, "commit", "-qm", "init")
        code = publish.collector_code(root)
        self.assertTrue(code["head"])
        self.assertIsNone(code["origin_main"])
        self.assertIsNone(code["code_stale"])
        self._git(root, "update-ref", "refs/remotes/origin/main",
                  "HEAD")
        code = publish.collector_code(root)
        self.assertEqual(code["head"], code["origin_main"])
        self.assertFalse(code["code_stale"])
        with open(os.path.join(root, "v2", "x.py"), "a") as f:
            f.write("x = 2\n")
        code = publish.collector_code(root)
        self.assertTrue(code["code_stale"])
        self.assertEqual(code["dirty_code_paths"], ["v2/x.py"])


class FailureTest(unittest.TestCase):
    def test_bad_board_keeps_old_output_and_fails(self):
        root = tempfile.mkdtemp(prefix="publish-fail-")
        out = os.path.join(root, "out")
        os.makedirs(out)
        sentinel = '{"sentinel": true}'
        with open(os.path.join(out, "world.json"), "w",
                  encoding="utf-8") as f:
            f.write(sentinel)
        bad_board = os.path.join(root, "badboard")
        os.makedirs(bad_board)
        with open(os.path.join(bad_board, "1.tsv"), "w",
                  encoding="utf-8") as f:
            f.write("坏行\t只有两列\n")
        old_env = os.environ.get("PINGS2_NO_GH")
        os.environ["PINGS2_NO_GH"] = "1"
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                rc = publish.main(["world", "--out", out,
                                   "--board", bad_board,
                                   "--now", str(T0)])
        finally:
            if old_env is None:
                del os.environ["PINGS2_NO_GH"]
            else:
                os.environ["PINGS2_NO_GH"] = old_env
        self.assertEqual(rc, 1)
        with open(os.path.join(out, "world.json"),
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), sentinel)  # 旧产出未被覆盖
        status = read_json(os.path.join(out, "publish-status.json"))
        self.assertFalse(status["ok"])
        self.assertEqual(status["warnings"][0]["code"],
                         "publish_failed")


class StampMergeTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="stamps-")
        self.board = Board(os.path.join(self.root, "board"))
        self.stamps = os.path.join(self.root, "stamps")
        self._old_env = os.environ.get("PINGS2_STAMPS_DIR")
        os.environ["PINGS2_STAMPS_DIR"] = self.stamps

    def tearDown(self):
        if self._old_env is None:
            del os.environ["PINGS2_STAMPS_DIR"]
        else:
            os.environ["PINGS2_STAMPS_DIR"] = self._old_env

    def _stamp(self, argv, now):
        with contextlib.redirect_stdout(io.StringIO()):
            return cli.main(argv, board=self.board, gh=None,
                            members={}, config={}, now=now)

    def test_stamp_then_merge(self):
        rc = self._stamp(["--as", "bai1", "stamp", "--used-pct", "0.25",
                          "--capabilities", "deploy,review"], T0)
        self.assertEqual(rc, 0)
        stamp = read_json(os.path.join(self.stamps, "bai1.json"))
        self.assertEqual(stamp, {"used_pct": 0.25, "last_seen": T0,
                                 "capabilities": ["deploy", "review"]})
        # 不带参数再戳一次：used_pct/capabilities 沿用，last_seen 刷新。
        rc = self._stamp(["--as", "bai1", "stamp"], T0 + 10)
        self.assertEqual(rc, 0)
        stamp = read_json(os.path.join(self.stamps, "bai1.json"))
        self.assertEqual(stamp["used_pct"], 0.25)
        self.assertEqual(stamp["capabilities"], ["deploy", "review"])
        self.assertEqual(stamp["last_seen"], T0 + 10)
        members = publish.merge_stamps(self.stamps)
        self.assertEqual(members, {"bai1": {
            "used_pct": 0.25, "last_seen": T0 + 10,
            "capabilities": ["deploy", "review"]}})

    def test_merge_stamps_passes_reset_at_through(self):
        # S14：戳带的 reset_at 透传进 members 快照；没带的键不出现。
        os.makedirs(self.stamps, exist_ok=True)
        with open(os.path.join(self.stamps, "bai1.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"used_pct": 0.4, "last_seen": T0,
                       "capabilities": [],
                       "reset_at": 1799999999}, f)
        with open(os.path.join(self.stamps, "bai2.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"used_pct": 0.1, "last_seen": T0,
                       "capabilities": []}, f)
        members = publish.merge_stamps(self.stamps)
        self.assertEqual(members["bai1"]["reset_at"], 1799999999)
        self.assertNotIn("reset_at", members["bai2"])

    def test_publish_main_writes_members_snapshot(self):
        self._stamp(["--as", "bai1", "stamp", "--used-pct", "0.5",
                     "--capabilities", "deploy"], T0)
        out = os.path.join(self.root, "out")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = publish.main(["meter", "--out", out,
                               "--stamps", self.stamps,
                               "--now", str(T0)])
        self.assertEqual(rc, 0)
        members = read_json(os.path.join(out, "members.json"))
        self.assertEqual(members["bai1"]["used_pct"], 0.5)
        self.assertEqual(members["bai1"]["capabilities"], ["deploy"])
        self.assertTrue(os.path.isfile(os.path.join(out, "meter.json")))


class FakeGhApi:
    """内存版 gh --raw 通道（树/blob 两读），供戳同步测试。
    blob 读回按真实 shim 契约返回解析后的文件内容。"""

    def __init__(self, files):
        self.files = files
        self.shas = {p: f"sha{i}" for i, p in enumerate(sorted(files))}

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
        raise AssertionError(f"未知路径 {path}")


class StampSyncWiringTest(unittest.TestCase):
    """publish 输入接线：--stamps-sync api 先镜像 stamps 分支，
    再 merge_stamps；同步失败整轮不发（旧产出保留）。"""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="publish-sync-")
        self.stamps = os.path.join(self.root, "stamps")
        os.makedirs(self.stamps)
        # 本地有一份分支上已不存在的旧戳，同步后应被镜像清掉。
        with open(os.path.join(self.stamps, "ghost.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"used_pct": 0.9, "last_seen": T0,
                       "capabilities": []}, f)
        self.fake = FakeGhApi({
            "stamps/bai9.json": json.dumps(
                {"used_pct": 0.33, "last_seen": T0,
                 "capabilities": ["deploy"],
                 "reset_at": 1799999999}).encode(),
            "stamps/bai0.txt": b"old format stays on branch only",
        })
        self._orig = cli.GhChannel
        cli.GhChannel = lambda *a, **k: self.fake

    def tearDown(self):
        cli.GhChannel = self._orig

    def test_main_syncs_then_merges(self):
        out = os.path.join(self.root, "out")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = publish.main(["meter", "--out", out,
                               "--stamps", self.stamps,
                               "--stamps-sync", "api",
                               "--now", str(T0)])
        self.assertEqual(rc, 0)
        members = read_json(os.path.join(out, "members.json"))
        self.assertEqual(members, {"bai9": {
            "used_pct": 0.33, "last_seen": T0,
            "capabilities": ["deploy"], "reset_at": 1799999999}})
        self.assertFalse(os.path.exists(
            os.path.join(self.stamps, "ghost.json")))
        self.assertFalse(os.path.exists(
            os.path.join(self.stamps, "bai0.txt")))

    def test_sync_failure_keeps_old_output(self):
        def boom(method, path):
            raise cli.CliError("读不到")
        self.fake._api = boom
        out = os.path.join(self.root, "out")
        os.makedirs(out)
        sentinel = '{"sentinel": true}'
        with open(os.path.join(out, "meter.json"), "w",
                  encoding="utf-8") as f:
            f.write(sentinel)
        with contextlib.redirect_stderr(io.StringIO()):
            rc = publish.main(["meter", "--out", out,
                               "--stamps", self.stamps,
                               "--stamps-sync", "api",
                               "--now", str(T0)])
        self.assertEqual(rc, 1)
        with open(os.path.join(out, "meter.json"),
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), sentinel)
        status = read_json(os.path.join(out, "publish-status.json"))
        self.assertFalse(status["ok"])


if __name__ == "__main__":
    unittest.main()
