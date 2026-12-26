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


class FakeGh:
    def __init__(self):
        self.facts = {}

    def get_fact(self, ref):
        return self.facts.get(ref)

    def open_prs(self):
        return {r: f for r, f in self.facts.items()
                if f.get("kind") == "pr" and f.get("state") == "open"}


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
    def _summary(self):
        # 窗 = [T0, T0+3600)，读数在窗内 T0+600 采（panel 的窗过滤
        # 要求 start < now，读数时刻即 now）。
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
        calls = [{"credential": "cred-m", "actor": "bai1",
                  "category": "issues", "count": 40,
                  "reset_at": T0 + 3600}]
        registry = {"cred-m": {"account": "account", "kind": "member"}}
        return meter.summarize(readings, calls, registry)

    def test_payload_shape(self):
        payload = publish.run_panel(self.board, self.gh,
                                    self._summary(), self.out, T0 + 600)
        on_disk = read_json(os.path.join(self.out, "payload.json"))
        self.assertEqual(on_disk, payload)
        self.assertIsInstance(payload["schema"], int)
        self.assertEqual(payload["generated_at"], T0 + 600)
        acct = payload["pools"]["account"]
        self.assertEqual(acct["last_reading_at"], T0 + 600)
        self.assertEqual(len(acct["windows"]), 1)
        # 双计数器取大：总量 150，不是 100+150。
        self.assertEqual(acct["windows"][0]["total"], 150)
        counts = payload["snapshot"]["counts"]
        self.assertEqual(counts["board_rows"], 3)
        self.assertEqual(counts["open_issues"], 2)
        self.assertEqual(counts["open_pulls"], 1)
        self.assertEqual(counts["blocked"], 0)
        self.assertEqual(payload["snapshot"]["generated_at"], T0 + 600)
        for w in payload["warnings"]:
            self.assertEqual(set(w), {"code", "detail", "severity"})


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


if __name__ == "__main__":
    unittest.main()
