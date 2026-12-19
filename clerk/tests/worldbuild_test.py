#!/usr/bin/env python3
"""worldbuild 影子胶水层单测（by940528-sudo/muse-ops#294）。

覆盖：wo 机读头合同解析、影子文件集组装（world/inbox/pool/relay/
latency）、内容哈希去重（同事实零提交、义务面变化才变）、延迟
P50/P95 现算与事件时刻提取、world 分支单提交发布与幂等重跑、
无 prev 种子水位、受管命名空间全量替换删陈旧成员 inbox。
worldio 依赖以假快照注入，不打真实 REST。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import worldbuild  # noqa: E402
import inbox  # noqa: E402 收件箱判读面（ops#614 下沉）

NOW = 1797110000


def snapshot(**over):
    snap = {
        "version": 1, "generated_at": NOW, "content_hash": "abc123",
        "watermarks": {}, "degraded": [], "rest": {"total": 6},
        "facts": {"prs": [], "issues": [], "branches": []},
        "board": [], "heartbeats": {},
    }
    snap.update(over)
    return snap


class ContractParseTest(unittest.TestCase):
    def test_wo_fence_parsed(self):
        issue = {"repo": "by940528-sudo/muse-ops", "number": 294,
                 "state": "open", "author": "bai8",
                 "body": "```yaml wo\nwo: 1\n"
                         "needs: [pr_merged(by940528-sudo/muse-pings#77)]\n"
                         "close_when: [issue_closed(by940528-sudo/muse-ops#293), "
                         "human(user:亲读)]\n"
                         "# due: 注释不算\n"
                         "decider: pool\n"
                         "origin: by940528-sudo/muse-ops#262 §9\n```\n正文"}
        c = inbox.parse_contract(issue)
        self.assertEqual(c["needs"],
                         ["pr_merged(by940528-sudo/muse-pings#77)"])
        self.assertEqual(len(c["close_when"]), 2)
        self.assertEqual(c["decider"], "pool")
        self.assertIn("#262", c["origin"])

    def test_no_fence_no_contract(self):
        self.assertIsNone(inbox.parse_contract(
            {"repo": "r", "number": 1, "state": "open", "body": "正文"}))

    def test_closed_issue_skipped(self):
        issue = {"repo": "r", "number": 1, "state": "closed",
                 "body": "```yaml wo\nwo: 1\n```"}
        self.assertEqual(inbox.parse_contracts([issue]), [])


class ShadowBuildTest(unittest.TestCase):
    def test_fileset_shape(self):
        files, result, digest = inbox.build_world(snapshot(), NOW)
        self.assertIn("world.json", files)
        self.assertIn("inbox/pool.json", files)
        self.assertIn("inbox/relay.json", files)
        self.assertIn("metrics/latency.json", files)
        world = json.loads(files["world.json"])
        self.assertEqual(world["derive"]["mode"], "derive")
        self.assertIn("derive_state", world)
        self.assertTrue(digest)

    def test_pool_row_becomes_pool_obligation(self):
        snap = snapshot(board=[{
            "id": 1477, "owner": "pool", "state": "ready",
            "blocked_by": [], "lease_until": 0, "gen": 1,
            "ref": "ops#294", "title": "影子", "updated": NOW - 3600,
            "branch": "", "wo": ""}])
        files, result, _ = inbox.build_world(snap, NOW)
        pool = json.loads(files["inbox/pool.json"])["obligations"]
        self.assertEqual(len(pool), 1)
        self.assertEqual(pool[0]["kind"], "work")

    def test_hash_ignores_latency_and_generated(self):
        _, _, d1 = inbox.build_world(
            snapshot(), NOW,
            latency_samples=[{"event": "schedule", "delay_s": 5}])
        _, _, d2 = inbox.build_world(
            snapshot(generated_at=NOW + 600), NOW + 600,
            latency_samples=[{"event": "schedule", "delay_s": 99}])
        self.assertEqual(d1, d2)

    def test_hash_changes_with_obligations(self):
        _, _, d1 = inbox.build_world(snapshot(), NOW)
        snap = snapshot(board=[{
            "id": 1, "owner": "pool", "state": "ready", "blocked_by": [],
            "lease_until": 0, "gen": 1, "ref": "", "title": "x",
            "updated": NOW - 3600, "branch": "", "wo": ""}])
        _, _, d2 = inbox.build_world(snap, NOW)
        self.assertNotEqual(d1, d2)


class LatencyTest(unittest.TestCase):
    def test_percentiles(self):
        vals = list(range(1, 101))
        self.assertEqual(inbox.percentile(vals, 50), 50)
        self.assertEqual(inbox.percentile(vals, 95), 95)
        self.assertIsNone(inbox.percentile([], 50))

    def test_summary_by_event(self):
        samples = [{"event": "pull_request", "delay_s": d}
                   for d in (10, 20, 30, 40)]
        s = inbox.latency_summary(samples)
        self.assertEqual(s["pull_request"]["n"], 4)
        self.assertEqual(s["all"]["p95_s"], 40)

    def test_event_time_payloads(self):
        self.assertEqual(inbox.event_time_from_payload(
            "repository_dispatch",
            {"client_payload": {"sent_at": NOW}}), NOW)
        self.assertIsNotNone(inbox.event_time_from_payload(
            "issue_comment",
            {"comment": {"created_at": "2026-12-12T20:00:00Z"}}))
        self.assertIsNone(inbox.event_time_from_payload(
            "schedule", {"schedule": "*/10 * * * *"}))


class PublishTest(unittest.TestCase):
    def _repo(self):
        tmp = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", tmp], check=True)
        subprocess.run(["git", "-C", tmp, "config", "user.email",
                        "t@t"], check=True)
        subprocess.run(["git", "-C", tmp, "config", "user.name", "t"],
                       check=True)
        return tmp

    def test_publish_idempotent_and_preserves_other_files(self):
        root = self._repo()
        files, _, digest = inbox.build_world(snapshot(), NOW)
        doc = json.loads(files["world.json"])
        doc["derive_hash"] = digest
        files["world.json"] = inbox._json_text(doc)
        files["keep.txt"] = "保留\n"
        r1 = worldbuild.publish_files(root, files, digest, push=False)
        self.assertTrue(r1["published"], r1)
        r2 = worldbuild.publish_files(root, files, digest, push=False)
        self.assertFalse(r2["published"])  # 同哈希零提交（EXP-0013）
        self.assertEqual(r1["commit"], r2["commit"])
        # 义务面变化 -> 新提交，旧文件保留
        snap = snapshot(content_hash="def456")
        files2, _, digest2 = inbox.build_world(snap, NOW + 60)
        doc2 = json.loads(files2["world.json"])
        doc2["derive_hash"] = digest2
        files2["world.json"] = inbox._json_text(doc2)
        r3 = worldbuild.publish_files(root, files2, digest2, push=False)
        self.assertTrue(r3["published"], r3)
        out = subprocess.run(
            ["git", "-C", root, "show", "world:keep.txt"],
            capture_output=True, text=True)
        self.assertEqual(out.stdout, "保留\n")

    def test_publish_deletes_stale_managed_keeps_unmanaged(self):
        def tree(root):
            out = subprocess.run(
                ["git", "-C", root, "ls-tree", "-r", "--name-only",
                 "world"], capture_output=True, text=True, check=True)
            return set(out.stdout.splitlines())

        def fileset(digest, members):
            files, _, _ = inbox.build_world(snapshot(), NOW)
            doc = json.loads(files["world.json"])
            doc["derive_hash"] = digest
            files["world.json"] = inbox._json_text(doc)
            for m in members:
                files[f"inbox/{m}.json"] = "{}\n"
            files["keep.txt"] = "保留\n"
            files["inbox/notes.md"] = "非受管\n"
            return files

        # 成员消失（新哈希）：旧 inbox 被删，非受管文件保留
        root = self._repo()
        r1 = worldbuild.publish_files(
            root, fileset("aaa111", ["bai1", "bai2"]), "aaa111",
            push=False)
        self.assertTrue(r1["published"], r1)
        self.assertIn("inbox/bai1.json", tree(root))
        r2 = worldbuild.publish_files(
            root, fileset("bbb222", ["bai2"]), "bbb222", push=False)
        self.assertTrue(r2["published"], r2)
        self.assertNotIn("inbox/bai1.json", tree(root))
        self.assertIn("inbox/bai2.json", tree(root))
        self.assertIn("keep.txt", tree(root))
        self.assertIn("inbox/notes.md", tree(root))

        # 哈希未变但已有陈旧受管文件：去重不得挡住清理，清理后才零提交
        root = self._repo()
        worldbuild.publish_files(
            root, fileset("ccc333", ["bai1"]), "ccc333", push=False)
        r3 = worldbuild.publish_files(
            root, fileset("ccc333", []), "ccc333", push=False)
        self.assertTrue(r3["published"], r3)
        self.assertNotIn("inbox/bai1.json", tree(root))
        self.assertIn("keep.txt", tree(root))
        r4 = worldbuild.publish_files(
            root, fileset("ccc333", []), "ccc333", push=False)
        self.assertFalse(r4["published"])  # 清净后同哈希零提交

    def test_publish_preserves_patrol_inbox(self):
        # ops#650 第 20 条：inbox/patrol.{json,md} 单写者 patrol.py，
        # world 全量替换不得删巡查产物。
        root = self._repo()
        files, _, digest = inbox.build_world(snapshot(), NOW)
        doc = json.loads(files["world.json"])
        doc["derive_hash"] = digest
        files["world.json"] = inbox._json_text(doc)
        files["inbox/patrol.json"] = '{"hash": "p1"}\n'
        files["inbox/patrol.md"] = "# 巡查\n"
        r1 = worldbuild.publish_files(root, files, digest, push=False)
        self.assertTrue(r1["published"], r1)
        snap = snapshot(content_hash="def456")
        files2, _, digest2 = inbox.build_world(snap, NOW + 60)
        doc2 = json.loads(files2["world.json"])
        doc2["derive_hash"] = digest2
        files2["world.json"] = inbox._json_text(doc2)
        r2 = worldbuild.publish_files(root, files2, digest2, push=False)
        self.assertTrue(r2["published"], r2)
        for path, want in (("inbox/patrol.json", '{"hash": "p1"}\n'),
                           ("inbox/patrol.md", "# 巡查\n")):
            out = subprocess.run(
                ["git", "-C", root, "show", f"world:{path}"],
                capture_output=True, text=True)
            self.assertEqual(out.stdout, want)


class HeartbeatCapabilityTest(unittest.TestCase):
    def test_capability_degraded_and_interval_passthrough(self):
        # 门铃能力位（设计 §4.1）：shell blocked 即降级进 derive 面；
        # next_interval_min 只透传旧戳存量字段（新戳不再产生）
        hb = inbox.heartbeats_for_derive({
            "bai6": {"epoch": NOW, "shell": "blocked",
                     "board_read": "full", "next_interval_min": 15},
            "bai0": {"epoch": NOW, "shell": "ok",
                     "board_read": "full", "next_interval_min": 45},
            "bai5": {"epoch": 0}})
        self.assertTrue(hb["bai6"]["degraded"])
        self.assertIn("shell=blocked", hb["bai6"]["reason"])
        self.assertFalse(hb["bai0"]["degraded"])
        self.assertEqual(hb["bai0"]["next_interval_min"], 45)
        self.assertNotIn("bai5", hb)


class RunPublishEntryTest(unittest.TestCase):
    def test_run_publish_dry_run_builds_world(self):
        # 钉 worldbuild 入口 -> inbox.build_world 调用形状（ops#655
        # 删 stale_auto/environ/root 参数后调用处漏改、签名漂移
        # 无覆盖，pings#276 一审必改）：走 run_publish 全入口
        # dry-run，签名再漂移即 TypeError 红灯。
        import worldio
        orig = worldio.assemble_snapshot
        worldio.assemble_snapshot = lambda *a, **k: snapshot()
        try:
            with tempfile.TemporaryDirectory() as root:
                out = worldbuild.run_publish(
                    root=root, dry_run=True, now=NOW,
                    api=lambda *a, **k: None)
        finally:
            worldio.assemble_snapshot = orig
        self.assertFalse(out["published"])
        self.assertTrue(out["derive_hash"])


class SeedTest(unittest.TestCase):
    def test_seed_watermarks_only(self):
        prev = worldbuild.seed_prev(NOW, 3, ["by940528-sudo/muse-ops"])
        self.assertIn("by940528-sudo/muse-ops", prev["watermarks"])
        self.assertEqual(prev["facts"]["prs"], [])


class FreshSkipTest(unittest.TestCase):
    """ops#498 新鲜守卫：补漏型触发年龄 <240 秒跳过，实体事件
    与手动触发不拦。"""

    def test_matrix(self):
        f = worldbuild.fresh_skip_reason
        prev = {"generated_at": NOW - 60}
        stale = {"client_payload": {"event": "stale-refresh"}}
        entity = {"client_payload": {"event": "pull_request"}}
        self.assertIsNotNone(f("schedule", None, prev, NOW))
        self.assertIsNotNone(f("repository_dispatch", stale, prev, NOW))
        self.assertIsNone(f("repository_dispatch", entity, prev, NOW))
        self.assertIsNone(f("workflow_dispatch", None, prev, NOW))
        self.assertIsNone(f("pull_request", None, prev, NOW))
        old = {"generated_at": NOW - 240}
        self.assertIsNone(f("schedule", None, old, NOW))
        self.assertIsNone(f("schedule", None, None, NOW))
        self.assertIsNone(f("schedule", None, {}, NOW))


if __name__ == "__main__":
    unittest.main()

