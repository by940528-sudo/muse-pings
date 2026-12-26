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

    def open_prs(self, known=()):
        return {r: f for r, f in self.facts.items()
                if r not in set(known or ())
                and f.get("kind") == "pr" and f.get("state") == "open"}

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
            "bai1": {"used_pct": 0.1, "last_seen": T0},
            "bai2": {"used_pct": 0.1, "last_seen": T0 - 20000},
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
    def test_cache_shapes(self):
        # 共享缓存只有 facts＋members，义务成员本地 derive。
        publish.run_world(self.board, self.gh, self.members,
                          self.out, T0)
        doc = read_json(os.path.join(self.out, "facts.json"))
        self.assertEqual(doc["generated_at"], T0)
        self.assertIn("ops#10", doc["facts"])
        self.assertIn("pings#510", doc["facts"])  # open PR 也进缓存
        members = read_json(os.path.join(self.out, "members.json"))
        self.assertEqual(set(members), {"bai1", "bai2"})

    def test_empty_board_or_roster_refused(self):
        empty = Board(os.path.join(self.root, "empty-board"))
        with self.assertRaises(publish.PublishError):
            publish.run_world(empty, self.gh, self.members,
                              self.out, T0)
        with self.assertRaises(publish.PublishError):
            publish.run_world(self.board, self.gh, {},
                              self.out, T0)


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
        kw.setdefault("members", self.members)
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
            T0 + 600, readings=readings, collector_clone="",
            members=self.members)
        windows = payload["pools"]["account"]["windows"]
        self.assertEqual(len(windows), 1)
        self.assertEqual(windows[0]["total"], 150)  # 取大不相加
        self.assertNotIn("counter", windows[0])
        self.assertEqual(len(windows[0]["segments"]), 2)  # 按计数器分套
        self.assertEqual(payload["warnings"], [])
        codes = [w["code"] for w in publish._backend_warnings(
            self._summary(readings))]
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
        self._old_ledger = os.environ.get("TEAM_REST_COUNT_FILE")
        os.environ["TEAM_REST_COUNT_FILE"] = os.path.join(
            self.root, "no-ledger.json")
        self._orig_auto = cli._auto_usage
        cli._auto_usage = lambda now: (0.25, 1799999999)

    def tearDown(self):
        cli._auto_usage = self._orig_auto
        if self._old_env is None:
            del os.environ["PINGS2_STAMPS_DIR"]
        else:
            os.environ["PINGS2_STAMPS_DIR"] = self._old_env
        if self._old_ledger is None:
            del os.environ["TEAM_REST_COUNT_FILE"]
        else:
            os.environ["TEAM_REST_COUNT_FILE"] = self._old_ledger

    def _stamp(self, argv, now):
        with contextlib.redirect_stdout(io.StringIO()):
            return cli.main(argv, board=self.board, gh=None,
                            members={}, now=now)

    def test_stamp_then_merge(self):
        rc = self._stamp(["--as", "bai1", "stamp"], T0)
        self.assertEqual(rc, 0)
        stamp = read_json(os.path.join(self.stamps, "bai1.json"))
        self.assertEqual(stamp, {"used_pct": 0.25, "last_seen": T0,
                                 "reset_at": 1799999999})
        # 自动读取失败再戳：响亮拒绝，旧戳原样保留不冒充现状。
        def boom(now):
            raise cli.CliError("用量自动读取失败")
        cli._auto_usage = boom
        rc = self._stamp(["--as", "bai1", "stamp"], T0 + 10)
        self.assertNotEqual(rc, 0)
        stamp = read_json(os.path.join(self.stamps, "bai1.json"))
        self.assertEqual(stamp["used_pct"], 0.25)
        self.assertEqual(stamp["last_seen"], T0)
        cli._auto_usage = lambda now: (0.25, 1799999999)
        rc = self._stamp(["--as", "bai1", "stamp"], T0 + 10)
        self.assertEqual(rc, 0)
        members = cli.merge_stamps(self.stamps)
        self.assertEqual(members, {"bai1": {
            "used_pct": 0.25, "last_seen": T0 + 10,
            "reset_at": 1799999999}})

    def test_stamp_carries_gm_ledger(self):
        # 落戳捎带本地账本归因：gm_cum/gm_segments 进戳，
        # merge_stamps 透传，publish 才能按成员归因。
        ledger_path = os.path.join(self.root, "ledger.json")
        with open(ledger_path, "w") as f:
            json.dump({"gm_cum": 12, "gm": {
                f"{T0 + 3600}|member|repo_read": 5,
                f"{T0 + 3600}|member|repo_write": 7}}, f)
        os.environ["TEAM_REST_COUNT_FILE"] = ledger_path
        rc = self._stamp(["--as", "bai1", "stamp"], T0)
        self.assertEqual(rc, 0)
        stamp = read_json(os.path.join(self.stamps, "bai1.json"))
        self.assertEqual(stamp["gm_cum"], 12)
        self.assertEqual(stamp["gm_segments"], [{
            "reset": T0 + 3600,
            "counts": {"member||repo_read": 5,
                       "member||repo_write": 7}}])
        members = cli.merge_stamps(self.stamps)
        self.assertEqual(members["bai1"]["gm_cum"], 12)

    def test_merge_stamps_non_json_member_unknown(self):
        # 戳只有 .json：非 .json 成员不进名册，警告点名、
        # 下次 stamp 自愈。
        os.makedirs(self.stamps, exist_ok=True)
        with open(os.path.join(self.stamps, "bai5.txt"), "w",
                  encoding="utf-8") as f:
            f.write("1798288826\nused_pct: 100\n"
                    "reset_at: 2026-12-28 21:40 JST\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            members = cli.merge_stamps(self.stamps)
        self.assertNotIn("bai5", members)
        self.assertIn("bai5", err.getvalue())
        self.assertIn("非 .json", err.getvalue())

    def test_merge_stamps_json_only(self):
        os.makedirs(self.stamps, exist_ok=True)
        with open(os.path.join(self.stamps, "bai5.txt"), "w",
                  encoding="utf-8") as f:
            f.write("1798288826\nused_pct: 100\n"
                    "reset_at: 2026-12-28 21:40 JST\n")
        with open(os.path.join(self.stamps, "bai5.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"used_pct": 0.3, "last_seen": T0}, f)
        members = cli.merge_stamps(self.stamps)
        self.assertEqual(members["bai5"]["used_pct"], 0.3)
        self.assertNotIn("reset_at", members["bai5"])  # 不继承 txt

    def test_merge_stamps_passes_reset_at_through(self):
        # S14：戳带的 reset_at 透传进 members 快照；没带的键不出现。
        os.makedirs(self.stamps, exist_ok=True)
        with open(os.path.join(self.stamps, "bai1.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"used_pct": 0.4, "last_seen": T0,
                       "reset_at": 1799999999}, f)
        with open(os.path.join(self.stamps, "bai2.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"used_pct": 0.1, "last_seen": T0}, f)
        members = cli.merge_stamps(self.stamps)
        self.assertEqual(members["bai1"]["reset_at"], 1799999999)
        self.assertNotIn("reset_at", members["bai2"])

    def test_publish_main_writes_members_snapshot(self):
        cli._auto_usage = lambda now: (0.5, 1799999999)
        self._stamp(["--as", "bai1", "stamp"], T0)
        out = os.path.join(self.root, "out")
        with contextlib.redirect_stdout(io.StringIO()):
            self.board.add({"title": "t", "kind": "work",
                        "owner": "pool", "state": "ready"})
        os.environ["PINGS2_NO_GH"] = "1"
        try:
            rc = publish.main(["world", "--out", out,
                               "--board", self.board.dir,
                               "--stamps", self.stamps,
                               "--now", str(T0)])
        finally:
            del os.environ["PINGS2_NO_GH"]
        self.assertEqual(rc, 0)
        members = read_json(os.path.join(out, "members.json"))
        self.assertEqual(members["bai1"]["used_pct"], 0.5)


class FakeGhApi:
    """内存版 gh 通道，供戳同步测试。戳同步走 repo_snapshot：
    把 files 物化成一棵快照树返回其根目录。"""

    def __init__(self, files):
        self.files = files
        self.shas = {p: f"sha{i}" for i, p in enumerate(sorted(files))}
        self._snap_root = None

    def repo_snapshot(self, repo, branch):
        if self._snap_root is None:
            self._snap_root = tempfile.mkdtemp(prefix="fake-snap-")
            for p, raw in self.files.items():
                dest = os.path.join(self._snap_root, p)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as f:
                    f.write(raw)
        return self._snap_root

    def _api(self, method, path):
        if "/git/trees/" in path:
            return {"truncated": False, "tree": [
                {"path": p, "type": "blob", "sha": s}
                for p, s in self.shas.items()]}
        if "/git/blobs/" in path:
            sha = path.rsplit("/", 1)[1]
            for p, s in self.shas.items():
                if s == sha:
                    # 真实 shim 契约：JSON 文件解析成对象返回，
                    # 其余原样字符串返回。
                    try:
                        return json.loads(self.files[p].decode("utf-8"))
                    except ValueError:
                        return self.files[p].decode("utf-8")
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
            json.dump({"used_pct": 0.9, "last_seen": T0}, f)
        self.fake = FakeGhApi({
            "stamps/bai9.json": json.dumps(
                {"used_pct": 0.33, "last_seen": T0,
                 "reset_at": 1799999999}).encode(),
            "stamps/bai0.txt": b"old format stays on branch only",
        })
        self.board = Board(os.path.join(self.root, "board"))
        self.board.add({"title": "t", "kind": "work",
                        "owner": "pool", "state": "ready"})
        self._orig = cli.GhChannel
        cli.GhChannel = lambda *a, **k: self.fake

    def tearDown(self):
        cli.GhChannel = self._orig

    def test_main_syncs_then_merges(self):
        out = os.path.join(self.root, "out")
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(err):
            rc = publish.main(["world", "--out", out, "--board", self.board.dir,
                               "--stamps", self.stamps,
                               "--stamps-sync", "api",
                               "--now", str(T0)])
        self.assertEqual(rc, 0)
        members = read_json(os.path.join(out, "members.json"))
        # bai9 走 .json 进名册；bai0 只有旧格式戳：不解析、
        # 不镜像，警告点名，下次 stamp 自愈。
        self.assertEqual(members, {"bai9": {
            "used_pct": 0.33, "last_seen": T0,
            "reset_at": 1799999999}})
        self.assertIn("bai0", err.getvalue())
        self.assertIn("非 .json", err.getvalue())
        self.assertFalse(os.path.exists(
            os.path.join(self.stamps, "ghost.json")))
        self.assertFalse(os.path.exists(
            os.path.join(self.stamps, "bai0.txt")))

    def test_sync_failure_keeps_old_output(self):
        def boom(repo, branch):
            raise cli.CliError("读不到")
        self.fake.repo_snapshot = boom
        out = os.path.join(self.root, "out")
        os.makedirs(out)
        sentinel = '{"sentinel": true}'
        with open(os.path.join(out, "facts.json"), "w",
                  encoding="utf-8") as f:
            f.write(sentinel)
        with contextlib.redirect_stderr(io.StringIO()):
            rc = publish.main(["world", "--out", out, "--board", self.board.dir,
                               "--stamps", self.stamps,
                               "--stamps-sync", "api",
                               "--now", str(T0)])
        self.assertEqual(rc, 1)
        with open(os.path.join(out, "facts.json"),
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), sentinel)
        status = read_json(os.path.join(out, "publish-status.json"))
        self.assertFalse(status["ok"])


class FakeTreeGh:
    """内存版树读通道：只服务 push_snapshot 的分支树查询。
    blob 内容不需要——删除判定只看路径。"""

    def __init__(self, paths=()):
        self.paths = list(paths)

    def _api(self, method, path):
        assert "/git/trees/" in path, path
        return {"truncated": False, "tree": [
            {"path": p, "type": "blob", "sha": "x"}
            for p in self.paths]}


class FakePush:
    """整批推送假替身：记录每次调用，可预置失败。"""

    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def __call__(self, pairs, message, deletes=()):
        self.calls.append((list(pairs), message, list(deletes)))
        if self.fail:
            raise cli.CliError("HTTP 429 绊线拦截（假）")


class SnapshotPushTest(PublishTestBase):
    """缓存分发：facts＋members 整批一提交推 snapshot/；内容
    （除 generated_at）未变不推；失败只回状态、不抛错、
    不推进哈希（下轮重试）。"""

    def setUp(self):
        super().setUp()
        publish.run_world(self.board, self.gh, self.members,
                          self.out, T0)
        self.push = FakePush()

    def _push(self, gh=None, now=T0):
        return publish.push_snapshot(
            self.out, "o/r", "world", now,
            gh=gh if gh is not None else FakeTreeGh(), push=self.push)

    def test_assembles_pairs(self):
        st = self._push()
        self.assertTrue(st["ok"])
        self.assertEqual(st["generated_at"], T0)
        self.assertEqual(len(self.push.calls), 1)
        pairs, _msg, deletes = self.push.calls[0]
        self.assertEqual({rel for rel, _ in pairs}, {
            "snapshot/facts.json", "snapshot/members.json"})
        self.assertEqual(deletes, [])

    def test_unchanged_content_skips_including_generated_at_only(self):
        st = self._push()
        self.assertTrue(st["ok"])
        doc = read_json(os.path.join(self.out, "facts.json"))
        doc["generated_at"] = T0 + 300
        publish.write_json(os.path.join(self.out, "facts.json"), doc)
        st = self._push(now=T0 + 300)
        self.assertEqual(st.get("skipped"), "unchanged")
        self.assertEqual(len(self.push.calls), 1)

    def test_unchanged_but_stale_snapshot_repushes(self):
        # 内容不变但分支上快照已超新鲜线：必须重推推进
        # generated_at，不许内容门把停摆冻成「成功」。
        self._push()
        publish.run_world(self.board, self.gh, self.members,
                          self.out, T0 + 900)
        st = self._push(now=T0 + 900)
        self.assertTrue(st["ok"])
        self.assertNotIn("skipped", st)
        self.assertEqual(len(self.push.calls), 2)

    def test_content_change_repushes(self):
        self._push()
        self.gh.facts["ops#10"] = issue_fact(state="closed")
        # 新鲜线内 run_world 不重采（省额度），内容变化要等
        # 过新鲜线重采后才进缓存并触发重推。
        publish.run_world(self.board, self.gh, self.members,
                          self.out, T0 + 900)
        st = self._push(now=T0 + 900)
        self.assertTrue(st["ok"])
        self.assertNotIn("skipped", st)
        self.assertEqual(len(self.push.calls), 2)

    def test_failure_returns_status_and_keeps_hash(self):
        self.push.fail = True
        st = self._push()
        self.assertFalse(st["ok"])
        self.assertIn("429", st["detail"])
        # 哈希未推进：恢复后下一轮仍会推（不静默丢轮）。
        self.assertFalse(os.path.exists(
            os.path.join(self.out, ".snapshot-pushed.json")))
        self.push.fail = False
        st = self._push()
        self.assertTrue(st["ok"])
        self.assertEqual(len(self.push.calls), 2)

    def test_main_records_snapshot_status(self):
        # main 接线：--snapshot-push api 后状态文件带
        # snapshot_push 子记录，本机产出 ok 不受分发影响。
        # 通道假替身须同时服务事实采集（FakeGh）与分支树读。
        class FakeChannelGh(FakeGh):
            def _api(self, method, path):
                assert "/git/trees/" in path, path
                return {"truncated": False, "tree": []}

        channel = FakeChannelGh()
        channel.facts = self.gh.facts
        members_path = os.path.join(self.root, "members.json")
        publish.write_json(members_path, self.members)
        fake_push = FakePush()
        orig_gh, orig_batch = cli.GhChannel, cli.branch_batch_push
        cli.GhChannel = lambda *a, **k: channel
        cli.branch_batch_push = lambda repo, branch, gh_bin=None: fake_push
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = publish.main([
                    "world", "--out", self.out,
                    "--board", os.path.join(self.root, "board"),
                    "--members", members_path,
                    "--snapshot-push", "api", "--now", str(T0)])
        finally:
            cli.GhChannel, cli.branch_batch_push = orig_gh, orig_batch
        self.assertEqual(rc, 0)
        status = read_json(os.path.join(self.out,
                                        "publish-status.json"))
        self.assertTrue(status["ok"])
        self.assertTrue(status["snapshot_push"]["ok"])
        self.assertEqual(len(fake_push.calls), 1)

    def test_main_snapshot_push_failure_nonzero(self):
        # 推送失败 publish 必须非零退出（sched 账本记失败重试），
        # 本机产出照常落盘，状态 ok=False 带 push_failed 警告。
        class FakeChannelGh(FakeGh):
            def _api(self, method, path):
                assert "/git/trees/" in path, path
                return {"truncated": False, "tree": []}

        channel = FakeChannelGh()
        channel.facts = self.gh.facts
        members_path = os.path.join(self.root, "members.json")
        publish.write_json(members_path, self.members)
        fake_push = FakePush(fail=True)
        orig_gh, orig_batch = cli.GhChannel, cli.branch_batch_push
        cli.GhChannel = lambda *a, **k: channel
        cli.branch_batch_push = lambda repo, branch, gh_bin=None: fake_push
        try:
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                rc = publish.main([
                    "world", "--out", self.out,
                    "--board", os.path.join(self.root, "board"),
                    "--members", members_path,
                    "--snapshot-push", "api", "--now", str(T0)])
        finally:
            cli.GhChannel, cli.branch_batch_push = orig_gh, orig_batch
        self.assertEqual(rc, 1)
        status = read_json(os.path.join(self.out,
                                        "publish-status.json"))
        self.assertFalse(status["ok"])
        self.assertFalse(status["snapshot_push"]["ok"])
        self.assertEqual(status["warnings"][0]["code"], "push_failed")
        self.assertTrue(os.path.exists(
            os.path.join(self.out, "facts.json")))


class ReadingsCacheTest(unittest.TestCase):
    def test_merge_dedup_trim_and_calls_from_stamps(self):
        old={"generated_at":T0-100,"readings":[
          {"account":"account","counter":"A","used":10,"limit":5000,"reset_at":T0+100,"read_at":T0-50},
          {"account":"account","counter":"A","used":5,"limit":5000,"reset_at":T0-49*3600,"read_at":T0-49*3600}],
         "calls":[],"seen_cum":{"bai1":100},"seen_seg":{}}
        new=[{"account":"account","counter":"A","used":10,"limit":5000,"reset_at":T0+100,"read_at":T0-50},
             {"account":"account","counter":"B","used":20,"limit":5000,"reset_at":T0+200,"read_at":T0}]
        members={"bai1":{"gm_cum":130,"gm_segments":[{"reset":T0+100,"counts":{"member||repo_read":3}}]},
                 "bai2":{"gm_cum":50,"gm_segments":[{"reset":T0+100,"counts":{"member|bai2|repo_write":2}}]}}
        doc=publish.merge_readings_cache(old,new,members,T0)
        self.assertEqual(len(doc["readings"]),2)
        self.assertEqual(sorted(c["count"] for c in doc["calls"]),[2,3])
        self.assertEqual(doc["seen_cum"],{"bai1":130,"bai2":50})
        again=publish.merge_readings_cache(doc,[],members,T0+10)
        self.assertEqual(len(again["calls"]),2)  # 同 gm_cum 不重复入账
        # 合并不产新读数时 generated_at 不许冒充新鲜：只认最后
        # 一条读数时刻，否则陈旧判断失效、曲线冻结两点。
        self.assertEqual(again["generated_at"], T0)

    def test_build_aux_three_files(self):
        with tempfile.TemporaryDirectory() as d:
            payload={"generated_at":T0,"snapshot":{"items":[
              {"kind":"board","owner":"bai0","updated_at":T0},
              {"kind":"issue","repo":"by940528-sudo/muse-ops","blocked":False,"work_status":"ready","updated_at":T0-8000}]}}
            members={"bai1":{"used_pct":0.5,"last_seen":T0,"reset_at":T0+86400}}
            publish.build_aux(payload,members,d,T0)
            series=read_json(os.path.join(d,"intervention-series.json"))
            self.assertEqual(series["totals"]["bai0_named"],1)
            self.assertEqual(series["totals"]["stale_pool"],1)
            quota=open(os.path.join(d,"team-quota-data.jsonl")).read()
            self.assertIn('"who": "bai1"',quota)
            # 空间契约 used_pct 字符串，数字会被整表丢弃
            self.assertIn('"used_pct": "50"',quota)
            hist=open(os.path.join(d,"team-usage-history.jsonl")).read()
            self.assertIn('"pct": 50',hist)


class SystemActorAttributionTest(unittest.TestCase):
    def test_world_and_clerk_slices(self):
        # 饼图须有 world 与文员块：world 明示 actor 原样保留，
        # 文员凭据（actor 空）归 clerk，不记成员头上；旧两段
        # 键已删，跳过并警告不猜 actor。
        members = {"bai1": {"gm_cum": 30, "gm_segments": [
            {"reset": T0 + 3600, "counts": {
                "member|world|repo_read": 12,
                "clerk-pat||issues_pulls_read": 7,
                "clerk-pat|repo_read": 3,
                "member||repo_read": 8}}]}}
        doc = publish.merge_readings_cache(None, [], members, T0)
        by_actor = {}
        for c in doc["calls"]:
            by_actor[c["actor"]] = by_actor.get(c["actor"], 0) \
                + c["count"]
        self.assertEqual(by_actor,
                         {"world": 12, "clerk": 7, "bai1": 8})


class MergeReadingsDeltaTest(unittest.TestCase):
    def test_segment_counts_ingested_as_delta(self):
        # 段计数是累积快照：cum 涨时只入账增量，整段不重记。
        members = {"bai1": {"gm_cum": 10, "gm_segments": [
            {"reset": T0 + 3600,
             "counts": {"member||repo_read": 10}}]}}
        doc = publish.merge_readings_cache(None, [], members, T0)
        self.assertEqual(sum(c["count"] for c in doc["calls"]), 10)
        members["bai1"]["gm_cum"] = 15
        members["bai1"]["gm_segments"][0]["counts"][
            "member||repo_read"] = 15
        doc = publish.merge_readings_cache(doc, [], members, T0 + 60)
        self.assertEqual(sum(c["count"] for c in doc["calls"]), 15)
        # 同戳重读不重复入账。
        doc = publish.merge_readings_cache(doc, [], members, T0 + 120)
        self.assertEqual(sum(c["count"] for c in doc["calls"]), 15)



class ReadCountersTest(unittest.TestCase):
    """单路坏警告、另一路照常；双路坏空表（调用方保旧）。"""

    def test_single_route_failure_warns_other_survives(self):
        class Gh:
            def rate_limit(self):
                raise RuntimeError("A 坏（假）")

            def counter_b(self):
                return {"used": 20, "limit": 5000,
                        "reset": T0 + 3600, "at": T0}
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            out = publish.read_counters(Gh(), T0)
        self.assertEqual([r["counter"] for r in out], ["B"])
        self.assertIn("计数器 A", err.getvalue())

    def test_both_routes_failure_empty_and_warns(self):
        class Gh:
            def rate_limit(self):
                raise RuntimeError("A 坏（假）")

            def counter_b(self):
                return None
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            out = publish.read_counters(Gh(), T0)
        self.assertEqual(out, [])
        self.assertIn("计数器 A", err.getvalue())
        self.assertIn("计数器 B", err.getvalue())
        self.assertIn("保留旧", err.getvalue())


class PanelGuardTest(PublishTestBase):
    def test_empty_board_or_roster_refused_keeps_old(self):
        os.makedirs(self.out, exist_ok=True)
        sentinel = '{"sentinel": true}'
        with open(os.path.join(self.out, "payload.json"), "w") as f:
            f.write(sentinel)
        empty = Board(os.path.join(self.root, "empty-board"))
        summary = meter.summarize([], [], meter.REGISTRY)
        with self.assertRaises(publish.PublishError):
            publish.run_panel(empty, self.gh, summary, self.out, T0,
                              collector_clone="",
                              members=self.members)
        with self.assertRaises(publish.PublishError):
            publish.run_panel(self.board, self.gh, summary,
                              self.out, T0, collector_clone="",
                              members={})
        with open(os.path.join(self.out, "payload.json")) as f:
            self.assertEqual(f.read(), sentinel)

    def test_no_open_items_channel_refused_not_downgraded(self):
        class FactsOnlyGh:
            def get_fact(self, ref):
                return issue_fact()

            def open_prs(self, known=()):
                return {}
        with self.assertRaises(publish.PublishError):
            publish._panel_items(FactsOnlyGh(),
                                 list(self.board.rows.values()))


class ModeValueTest(unittest.TestCase):
    def test_unknown_mode_values_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            for argv in (["bogus", "--out", d],
                         ["world", "--out", d,
                          "--stamps-sync", "bogus"],
                         ["world", "--out", d,
                          "--snapshot-push", "bogus"]):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc = publish.main(argv)
                self.assertEqual(rc, 2, argv)
                self.assertIn("未知模式", err.getvalue())


class LegacyReadingsCacheTest(unittest.TestCase):
    def test_legacy_cache_isolated_and_rebuilt(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "readings.json")
            publish.write_json(path, {
                "generated_at": T0, "readings": [],
                "calls": [{"credential": "member", "actor": "bai1",
                           "category": "repo_read", "count": 5,
                           "reset_at": T0 + 3600, "id": "x"}],
                "seen_cum": {"bai1": 5}})  # 无 seen_seg：旧形
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertIsNone(publish.load_readings_cache(d))
            self.assertTrue(os.path.isfile(path + ".bad"))
            self.assertIn("已隔离", err.getvalue())

    def test_merge_legacy_old_rebuilds_attribution(self):
        # 直接喂旧形 old 也不反推：归因丢弃、按现段重建，
        # 读数保留。
        old = {"generated_at": T0,
               "readings": [{"account": "account", "counter": "A",
                             "used": 10, "limit": 5000,
                             "reset_at": T0 + 3600, "read_at": T0}],
               "calls": [{"credential": "member", "actor": "bai1",
                          "category": "repo_read", "count": 5,
                          "reset_at": T0 + 3600, "id": "x"}],
               "seen_cum": {"bai1": 5}}
        members = {"bai1": {"gm_cum": 8, "gm_segments": [
            {"reset": T0 + 3600,
             "counts": {"member||repo_read": 8}}]}}
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            doc = publish.merge_readings_cache(old, [], members, T0)
        self.assertEqual(len(doc["readings"]), 1)
        self.assertEqual([c["count"] for c in doc["calls"]], [8])
        self.assertIn("不反推", err.getvalue())


class DualCounterFailureKeepsOldTest(unittest.TestCase):
    def test_main_panel_both_bad_keeps_old_readings(self):
        root = tempfile.mkdtemp(prefix="dual-bad-")
        board = Board(os.path.join(root, "board"))
        board.add("池活", ref="ops#10", now=T0)
        out = os.path.join(root, "out")
        cache_dir = os.path.join(root, "snapshot")
        os.makedirs(cache_dir)
        old_doc = {
            "generated_at": T0 - 10000,
            "readings": [meter.stamp_reading(
                "account", "A",
                {"used": 100, "limit": 5000,
                 "reset_at": T0 + 3600}, T0 - 10000, via="member")],
            "calls": [], "seen_cum": {}, "seen_seg": {}}
        publish.write_json(os.path.join(cache_dir, "readings.json"),
                           old_doc)
        members_path = os.path.join(root, "members.json")
        publish.write_json(members_path, {
            "bai1": {"used_pct": 0.1, "last_seen": T0}})

        class BadCountersGh(FakeGh):
            def rate_limit(self):
                raise RuntimeError("A 坏（假）")

            def counter_b(self):
                raise RuntimeError("B 坏（假）")
        orig = publish.PanelGhChannel
        publish.PanelGhChannel = lambda *a, **k: BadCountersGh()
        env = {k: os.environ.pop(k, None)
               for k in ("PINGS2_NO_GH", "PINGS2_NO_REFRESH")}
        try:
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(err):
                rc = publish.main([
                    "panel", "--out", out, "--board", board.dir,
                    "--members", members_path,
                    "--snapshot-dir", cache_dir,
                    "--collector-clone", "", "--now", str(T0)])
        finally:
            publish.PanelGhChannel = orig
            for k, v in env.items():
                if v is not None:
                    os.environ[k] = v
        self.assertEqual(rc, 0)
        self.assertIn("双计数器", err.getvalue())
        # 旧缓存原样保留：generated_at 不推进，文件未重写。
        kept = read_json(os.path.join(cache_dir, "readings.json"))
        self.assertEqual(kept["generated_at"], T0 - 10000)
        self.assertEqual(kept["readings"], old_doc["readings"])
        self.assertFalse(os.path.exists(
            os.path.join(out, "readings.json")))
        self.assertTrue(os.path.exists(
            os.path.join(out, "payload.json")))


if __name__ == "__main__":
    unittest.main()
