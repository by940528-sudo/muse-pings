#!/usr/bin/env python3
"""统一新鲜度戳与同快照判定夹具（by940528-sudo/muse-ops#589 §3-A）。

用法：python3 clerk/tests/freshness_test.py [-v]
验收对照：①门铃快照旧、next 有新行时门铃报未知不报空轮；
②各信号三元组字段与过期标有断言；③claim 拒绝文案含呈现时刻；
④池义务带快照时刻、同快照失效标。行为断言不钉措辞细节
（EXP-0011），只钉三元组字段/过期真值/未知判定。
"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import doorbell  # noqa: E402
import inbox  # noqa: E402 收件箱判读面（ops#614 下沉）
import teamlib  # noqa: E402
import wakebrief  # noqa: E402

NOW = 1_800_000_000
UNDER = {"used_pct": "10", "quota_rem": "4000",
         "reset_at": "2027-01-18 00:00 JST"}


class FakeTransport:
    def get_sha(self, repo, path, ref=None):
        return 200, "sha0"

    def put_contents(self, repo, path, content, message, sha=None,
                     branch=None):
        return 200, {}

    def call_api(self, method, repo, path, body=None):
        return 204, ""

    def call_root(self, method, path):
        return 200, {"resources": {"core": {"remaining": 4000}}}


class FreshnessTripleTest(unittest.TestCase):
    def test_triple_fields_and_stale(self):
        fr = teamlib.freshness(NOW - 60, "world", NOW,
                               teamlib.WORLD_FRESH_SEC)
        self.assertEqual(fr["as_of"], NOW - 60)
        self.assertEqual(fr["source"], "world")
        self.assertIs(fr["stale"], False)
        self.assertEqual(fr["age_sec"], 60)
        old = teamlib.freshness(NOW - 3600, "world", NOW,
                                teamlib.WORLD_FRESH_SEC)
        self.assertIs(old["stale"], True)
        unknown = teamlib.freshness(None, "world", NOW, 900)
        self.assertIs(unknown["stale"], True)
        self.assertIsNone(unknown["as_of"])
        for item in (fr, old, unknown):
            text = teamlib.format_freshness("world 快照", item)
            self.assertIn("截至", text)
            self.assertIn("来源 world", text)
        self.assertIn("已过期", teamlib.format_freshness("x", old))
        self.assertIn("新鲜", teamlib.format_freshness("x", fr))

    def test_snapshot_id_same(self):
        a = teamlib.snapshot_id("world", NOW, "abcdef1234567890")
        self.assertTrue(teamlib.same_snapshot(a, a))
        self.assertFalse(teamlib.same_snapshot(a, "world@1"))
        self.assertFalse(teamlib.same_snapshot("", ""))
        self.assertEqual(teamlib.snapshot_id("world", None), "")

    def test_annotate_and_invalid(self):
        fr = teamlib.freshness(NOW - 30, "world", NOW, 900)
        obs = teamlib.annotate_obligations(
            [{"kind": "work", "board_id": 7,
              "target": {"type": "board", "ref": "7"}},
             {"kind": "work", "board_id": 8,
              "target": {"type": "board", "ref": "8"}}],
            fr, "world@x")
        self.assertEqual(obs[0]["snapshot_as_of"], NOW - 30)
        self.assertEqual(obs[0]["snapshot_source"], "world")
        self.assertIs(obs[0]["snapshot_stale"], False)
        rows = [{"id": 7, "owner": "bai1", "state": "doing"},
                {"id": 8, "owner": "pool", "state": "ready"}]
        marked = teamlib.mark_invalid_obligations(obs, rows)
        self.assertIn("invalid", marked[0])       # 已被认领标失效
        self.assertNotIn("invalid", marked[1])

    def test_claim_rejection_note_has_presented_time(self):
        note = teamlib.claim_rejection_note(
            {"as_of": NOW - 600, "source": "world"}, NOW, "已被认领")
        self.assertIn("呈现快照", note)
        self.assertIn("vs 现查", note)
        self.assertIn("已被认领", note)
        none_note = teamlib.claim_rejection_note(None, NOW, "已办结")
        self.assertIn("呈现快照时刻未知", none_note)


class DoorbellStaleSnapshotTest(unittest.TestCase):
    """验收①：门铃快照旧（world 过期且现算失败回退陈旧空收件箱），
    next 侧现算有新行——门铃必须报未知，不得报空轮。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "state")
        self.files = {}
        self._orig = inbox.read_branch_file
        inbox.read_branch_file = (
            lambda root, branch, path: self.files.get((branch, path)))

    def tearDown(self):
        inbox.read_branch_file = self._orig
        self.tmp.cleanup()

    def test_stale_snapshot_unknown_not_empty(self):
        old = NOW - 3600
        self.files[("world", "world.json")] = json.dumps(
            {"generated_at": old, "content_hash": "abc123"})
        self.files[("world", "inbox/bai6.json")] = json.dumps(
            {"obligations": []})
        self.files[("world", "inbox/pool.json")] = json.dumps(
            {"obligations": []})

        def boom(root, member, prev, now, transport=None):
            raise RuntimeError("REST down")

        s = doorbell.run(
            "bai6", root=self.tmp.name, state_dir=self.state, now=NOW,
            transport=FakeTransport(), derive_fn=boom,
            report_fn=lambda now, transport=None: dict(UNDER),
            fetch_fn=lambda root, branches: [])
        self.assertIsNone(s["empty_round"])       # 未知，非空轮
        self.assertIs(s["freshness"]["stale"], True)
        self.assertEqual(s["freshness"]["as_of"], old)
        self.assertTrue(s["snapshot_id"].startswith("world-stale@"))
        self.assertIn("quota_freshness", s)
        self.assertIs(s["quota_freshness"]["stale"], False)

    def test_fresh_snapshot_empty_and_triple(self):
        gen = NOW - 60
        self.files[("world", "world.json")] = json.dumps(
            {"generated_at": gen, "content_hash": "abc123"})
        self.files[("world", "inbox/bai6.json")] = json.dumps(
            {"obligations": []})
        self.files[("world", "inbox/pool.json")] = json.dumps(
            {"obligations": []})
        s = doorbell.run(
            "bai6", root=self.tmp.name, state_dir=self.state, now=NOW,
            transport=FakeTransport(),
            report_fn=lambda now, transport=None: dict(UNDER),
            fetch_fn=lambda root, branches: [])
        self.assertIs(s["empty_round"], True)
        self.assertIs(s["freshness"]["stale"], False)
        self.assertEqual(s["snapshot_id"], f"world@{gen}#abc123")


class WakebriefFreshnessTest(unittest.TestCase):
    def test_pool_header_and_ob_line_carry_snapshot(self):
        fr = teamlib.freshness(NOW - 30, "world", NOW, 900)
        ob = teamlib.annotate_obligations(
            [{"kind": "work", "pool": True, "board_id": 7,
              "target": {"type": "board", "ref": "ops#1"},
              "evidence": "事项甲"}], fr, "world@x")[0]
        lines = wakebrief.render_wake_brief(
            "bai2", rows=[], pool=[ob], now=NOW, freshness=fr)
        joined = "\n".join(lines)
        self.assertIn("池里可认领", joined)
        self.assertIn("截至", joined)
        self.assertIn("来源 world", joined)


if __name__ == "__main__":
    unittest.main()
