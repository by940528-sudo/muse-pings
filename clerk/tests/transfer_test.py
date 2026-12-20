#!/usr/bin/env python3
"""transfer 暂存区清理测试（ops#87 T6）。

判据：文件名内嵌 JST 时间戳 +48 小时过期。覆盖：过期夹具被清（计划级
+ iolive 执行级真删）、未过期保留、README 保留、命名不合规／未来
时间戳不删且出声、清单未取到出声跳过、影子模拟不真删、gh.source
清单形状。冻结时刻 NOW = 2026-12-11 18:30 JST。

用法：python3 clerk/tests/transfer_test.py [-v]
"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import reconciler as clerk  # noqa: E402
import gh  # noqa: E402
from reconciler import apply as iolive  # noqa: E402
import store  # noqa: E402

JST = timezone(timedelta(hours=9))
NOW = int(datetime(2026, 12, 11, 18, 30, tzinfo=JST).timestamp())
EXPIRED = "bai0-to-bai1-202612091800-duizhaogao.md"   # 过期于 12-11 18:00
BOUNDARY = "bai2-to-bai1-202612091830-edge.md"        # 恰满 48 小时
FRESH = "bai0-to-bai1-202612111800-new.md"            # 放置 30 分钟
ALMOST = "bai3-to-bai1-202612091831-almost.md"        # 差 1 分钟满 48h


def kinds(actions):
    return [a["kind"] for a in actions]


class PlanTransferTest(unittest.TestCase):
    def test_expired_fixture_planned_for_delete(self):
        acts = clerk.reconcile_transfer_cleanup(
            [{"name": EXPIRED, "sha": "abc123"}], NOW)
        self.assertEqual(kinds(acts), ["transfer-expired"])
        self.assertEqual(acts[0]["delete_file"],
                         {"path": f"transfer/{EXPIRED}", "sha": "abc123"})
        self.assertEqual(acts[0]["writes"], 1)

    def test_boundary_exactly_48h_expired(self):
        acts = clerk.reconcile_transfer_cleanup([BOUNDARY], NOW)
        self.assertEqual(kinds(acts), ["transfer-expired"])

    def test_fresh_and_almost_kept(self):
        acts = clerk.reconcile_transfer_cleanup([FRESH, ALMOST], NOW)
        self.assertEqual(acts, [])

    def test_readme_kept(self):
        self.assertEqual(
            clerk.reconcile_transfer_cleanup(
                [{"name": "README.md", "sha": "x"}], NOW), [])

    def test_noncompliant_not_deleted_but_loud(self):
        bad = ["random.md",
               "bai1-to-bai1-202612010900-self.md",      # from==to
               "bai0-to-bai1-202613010900-baddate.md",   # 非真实日期
               "bai0-to-bai1-20261209-duizhaogao.md",    # 缺时分
               "bai0-to-baiX-202612010900-nope.md"]      # 非成员代号形状
        acts = clerk.reconcile_transfer_cleanup(bad, NOW)
        self.assertEqual(kinds(acts), ["needs-human"] * len(bad))
        for name, a in zip(bad, acts):
            # ops#94：真投递带 row 载荷，放置者解析不出落 pool，
            # 无对应单据 ref 为空，src 带文件名作去重键
            self.assertEqual(a["writes"], 1)
            self.assertNotIn("delete_file", a)
            self.assertTrue(a["draft"])
            self.assertEqual(a["row"]["owner"], "pool")
            self.assertEqual(a["row"]["ref"], "")
            self.assertEqual(a["row"]["kind"], "ask")
            self.assertEqual(a["row"]["src"],
                             f"needs-human:transfer:badname:{name}")

    def test_new_member_shape_compliant(self):
        # 成员代号形状已放宽 baiN（main 现算口径）：bai7 合规、过期照清
        acts = clerk.reconcile_transfer_cleanup(
            ["bai7-to-bai1-202612091800-hello.md"], NOW)
        self.assertEqual(kinds(acts), ["transfer-expired"])

    def test_future_timestamp_not_deleted_but_loud(self):
        name = "bai0-to-bai1-202612120900-future.md"
        acts = clerk.reconcile_transfer_cleanup([name], NOW)
        self.assertEqual(kinds(acts), ["needs-human"])
        self.assertIn("未来", acts[0]["text"])
        # 放置者可解析：行落放置者 bai0，真投递 writes=1
        self.assertEqual(acts[0]["writes"], 1)
        self.assertEqual(acts[0]["row"]["owner"], "bai0")
        self.assertEqual(acts[0]["row"]["src"],
                         f"needs-human:transfer:future:{name}")

    def test_missing_listing_skips_loudly(self):
        acts = clerk.reconcile_transfer_cleanup(None, NOW)
        self.assertEqual(kinds(acts), ["noop"])
        self.assertIn("跳过", acts[0]["text"])
        self.assertEqual(clerk.reconcile_transfer_cleanup([], NOW), [])

    def test_plan_scan_includes_transfer(self):
        payload = {"repository": {"name": "muse-pings"},
                   "transfer_files": [{"name": EXPIRED, "sha": "s1"},
                                      {"name": "README.md", "sha": "s2"},
                                      {"name": FRESH, "sha": "s3"}]}
        ev = clerk.normalize_event(payload, "schedule")
        acts = clerk.reconcile(ev, [], NOW, set(), stamps={})
        dels = [a for a in acts if a["kind"] == "transfer-expired"]
        self.assertEqual(len(dels), 1)
        self.assertEqual(dels[0]["delete_file"]["path"],
                         f"transfer/{EXPIRED}")


class FakeTransport:
    def __init__(self, delete_status=200):
        self.deleted = []
        self.delete_status = delete_status

    def put_contents(self, repo, path, content, message, sha=None, branch=None):
        return 200, {}

    def delete_contents(self, repo, path, message, sha=None, branch=None):
        self.deleted.append((repo, path, message, sha))
        return self.delete_status, {}


class ExecuteTransferTest(unittest.TestCase):
    def _actions(self):
        return clerk.reconcile_transfer_cleanup(
            [{"name": EXPIRED, "sha": "abc123"},
             {"name": "README.md", "sha": "r"},
             {"name": FRESH, "sha": "f"}], NOW)

    def test_expired_fixture_actually_deleted(self):
        tr = FakeTransport()
        w = iolive.ActionApplier(store.Store(tr), board_branch="main")
        result = w.apply(self._actions(), [], {}, NOW)
        self.assertEqual(result["deleted"], [f"transfer/{EXPIRED}"])
        self.assertEqual(result["failed"], [])
        repo, path, msg, sha = tr.deleted[0]
        self.assertEqual((path, sha), (f"transfer/{EXPIRED}", "abc123"))
        self.assertIn("[clerk] transfer-expired", msg)
        self.assertIn(EXPIRED, msg)

    def test_fake_backend_removes_real_file(self):
        with tempfile.TemporaryDirectory() as root:
            tdir = os.path.join(root, "transfer")
            os.makedirs(tdir)
            for name in (EXPIRED, "README.md", FRESH):
                with open(os.path.join(tdir, name), "w") as f:
                    f.write("fixture\n")
            w = iolive.ActionApplier(store.Store(store.FakeBackend(root)), board_branch="main")
            result = w.apply(self._actions(), [], {}, NOW)
            self.assertEqual(result["deleted"], [f"transfer/{EXPIRED}"])
            self.assertFalse(os.path.exists(os.path.join(tdir, EXPIRED)))
            self.assertTrue(os.path.exists(os.path.join(tdir, "README.md")))
            self.assertTrue(os.path.exists(os.path.join(tdir, FRESH)))

    def test_shadow_simulates_without_deleting(self):
        with tempfile.TemporaryDirectory() as root:
            tdir = os.path.join(root, "transfer")
            os.makedirs(tdir)
            path = os.path.join(tdir, EXPIRED)
            with open(path, "w") as f:
                f.write("fixture\n")
            w = iolive.ActionApplier(store.Store(store.FakeBackend(root)), board_branch="main")
            w.simulate_file_deletes = True
            result = w.apply(self._actions(), [], {}, NOW)
            self.assertEqual(result["deleted"], [f"transfer/{EXPIRED}"])
            self.assertTrue(os.path.exists(path))

    def test_needs_human_really_creates_row_and_dedups(self):
        # ops#94 执行级：不合规/未来时间戳真建行（不再 writes:0
        # 无载荷进 failed），同文件重放 skipped_dup 不重建
        bad = "random.md"
        future = "bai0-to-bai1-202612120900-future.md"
        acts = clerk.reconcile_transfer_cleanup([bad, future], NOW)
        w = iolive.ActionApplier(store.Store(FakeTransport()), board_branch="main")
        result = w.apply(acts, [], {}, NOW)
        rows = result["rows"]
        self.assertEqual(result["failed"], [])
        self.assertEqual(len(result["written"]), 2)
        by_src = {r["src"]: r for r in rows}
        self.assertEqual(
            by_src[f"needs-human:transfer:badname:{bad}"]["owner"],
            "pool")
        self.assertEqual(
            by_src[f"needs-human:transfer:future:{future}"]["owner"],
            "bai0")
        for r in rows:
            self.assertIn("note=", r["meta"])  # draft 真落 meta.note
        result2 = w.apply(acts, rows, {}, NOW)
        self.assertEqual(result2["written"], [])
        self.assertEqual(result2["failed"], [])
        self.assertEqual(sorted(result2["skipped_dup"]),
                         sorted(by_src))

    def test_delete_404_idempotent_and_500_fails_loud(self):
        w = iolive.ActionApplier(store.Store(FakeTransport(delete_status=404)), board_branch="main")
        self.assertEqual(w.apply(self._actions(), [], {}, NOW)["deleted"],
                         [f"transfer/{EXPIRED}"])
        w = iolive.ActionApplier(store.Store(FakeTransport(delete_status=500)), board_branch="main")
        result = w.apply(self._actions(), [], {}, NOW)
        self.assertEqual(result["deleted"], [])
        self.assertEqual(result["failed"], [f"transfer/{EXPIRED}"])
        self.assertEqual(result["failed_detail"],
                         [(f"transfer/{EXPIRED}", 500)])


class GhSourceTransferTest(unittest.TestCase):
    def test_listing_shape_and_dir_filtered(self):
        def api(method, repo, path):
            self.assertEqual((method, path), ("GET", "contents/transfer"))
            return 200, [{"name": "README.md", "sha": "a", "type": "file"},
                         {"name": "sub", "sha": "b", "type": "dir"}]
        gs = gh.GhSource(api=api)
        self.assertEqual(gs.transfer_files("by940528-sudo/muse-pings"),
                         [{"name": "README.md", "sha": "a"}])

    def test_404_empty_other_failure_none(self):
        gs = gh.GhSource(api=lambda m, r, p: (404, {}))
        self.assertEqual(gs.transfer_files("x/y"), [])
        gs = gh.GhSource(api=lambda m, r, p: (500, {}))
        self.assertIsNone(gs.transfer_files("x/y"))


if __name__ == "__main__":
    unittest.main()
