#!/usr/bin/env python3
"""world 带 brief 单测（by940528-sudo/muse-ops#650 终稿第 5 条）。

验收断言：①world 发布物含 brief 且与正本派生一致（夹具比对）；
②成员命令读 brief 走 world 本地文件、零 REST（请求计数断言）；
正本读不到时发布保留上一轮派生物并 degraded 出声；world 无
brief 时成员侧 fail-fast，不回退旧副本。IO 全注入假件/本地 git，
不碰网络。"""
import base64
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
import inbox  # noqa: E402
import worldbuild  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod_brief", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod_brief", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

NOW = 1797660000
BRIEF_TEXT = """# 轮次简报（BRIEF）

brief_ver: 99

## 静态要点

1. 要点一。〔执行件：工具〕
2. 要点二。〔执行件：LLM〕

## 按场景提示

- 审查时：先留接审。

## 变更摘要

- v99：夹具版。
- v98：上一版。
"""


def snapshot(**over):
    snap = {
        "version": 1, "generated_at": NOW, "content_hash": "abc123",
        "watermarks": {}, "degraded": [], "rest": {"total": 6},
        "facts": {"prs": [], "issues": [], "branches": []},
        "board": [], "heartbeats": {},
    }
    snap.update(over)
    return snap


class BriefDeriveTest(unittest.TestCase):
    def test_brief_file_matches_source_fixture(self):
        doc = json.loads(inbox.brief_file(BRIEF_TEXT))
        self.assertEqual(doc["brief_ver"], "99")
        self.assertEqual(doc["statics"],
                         ["1. 要点一。〔执行件：工具〕",
                          "2. 要点二。〔执行件：LLM〕"])
        self.assertEqual(doc["scenes"], ["审查时：先留接审。"])
        self.assertEqual(doc["change_vers"], [99, 98])
        self.assertEqual(doc["sha256"], hashlib.sha256(
            BRIEF_TEXT.encode("utf-8")).hexdigest())
        # 纯派生：同正本逐字节同产物
        self.assertEqual(inbox.brief_file(BRIEF_TEXT),
                         inbox.brief_file(BRIEF_TEXT))

    def test_brief_without_ver_fails_loud(self):
        with self.assertRaises(ValueError):
            inbox.brief_file("# 无版号\n")

    def test_build_shadow_carries_brief_and_hash_tracks_it(self):
        brief = inbox.brief_file(BRIEF_TEXT)
        files, _r, digest = inbox.build_shadow(
            snapshot(), NOW, brief_file_text=brief)
        self.assertEqual(files["brief.json"], brief)
        files2, _r2, digest2 = inbox.build_shadow(
            snapshot(), NOW,
            brief_file_text=inbox.brief_file(
                BRIEF_TEXT.replace("brief_ver: 99", "brief_ver: 100")))
        self.assertNotEqual(digest, digest2)  # brief 升版即触发发布
        files3, _r3, _d3 = inbox.build_shadow(snapshot(), NOW)
        self.assertNotIn("brief.json", files3)


class FetchBriefTest(unittest.TestCase):
    def test_fetch_derives_from_source(self):
        calls = []

        def api(method, repo, path):
            calls.append((method, repo, path))
            return 200, {"content": base64.b64encode(
                BRIEF_TEXT.encode("utf-8")).decode()}

        text, deg = worldbuild.fetch_brief_file(api, ROOT, "world")
        self.assertIsNone(deg)
        self.assertEqual(text, inbox.brief_file(BRIEF_TEXT))
        self.assertEqual(calls, [("GET", inbox.BRIEF_REPO,
                                  "contents/spec/BRIEF.md?ref=main")])

    def test_fetch_failure_keeps_prev_and_degrades(self):
        with tempfile.TemporaryDirectory() as root:
            subprocess.run(["git", "init", "-q", root], check=True)
            prev = inbox.brief_file(BRIEF_TEXT)
            files = {"brief.json": prev, "world.json": "{}\n"}
            worldbuild.publish_files(root, files, "d1", push=False)
            # 本地仓无 origin/world：补远程跟踪引用模拟 Actions 面
            subprocess.run(
                ["git", "-C", root, "update-ref",
                 "refs/remotes/origin/world", "refs/heads/world"],
                check=True)
            text, deg = worldbuild.fetch_brief_file(
                lambda *a: (503, {}), root, "world")
            self.assertEqual(text, prev)
            self.assertIn("保留上一轮", deg)

    def test_fetch_failure_without_prev_degrades(self):
        with tempfile.TemporaryDirectory() as root:
            subprocess.run(["git", "init", "-q", root], check=True)
            text, deg = worldbuild.fetch_brief_file(
                lambda *a: (503, {}), root, "world")
            self.assertIsNone(text)
            self.assertIn("不带 brief.json", deg)


class TeamBriefLocalTest(unittest.TestCase):
    def _repo_with_world_brief(self):
        tmp = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", tmp], check=True)
        files = {"brief.json": inbox.brief_file(BRIEF_TEXT),
                 "world.json": "{}\n"}
        worldbuild.publish_files(tmp, files, "d1", push=False)
        subprocess.run(
            ["git", "-C", tmp, "update-ref",
             "refs/remotes/origin/world", "refs/heads/world"],
            check=True)
        return tmp

    def test_brief_info_reads_world_local_zero_rest(self):
        orig_clone = team.CLONE
        orig_call = team.transport.call_api
        calls = []
        team.CLONE = self._repo_with_world_brief()
        team.transport.call_api = (
            lambda *a, **k: calls.append(a) or (200, {}))
        try:
            ver, statics, scenes, changes, vers = team.brief_info()
        finally:
            team.CLONE = orig_clone
            team.transport.call_api = orig_call
        self.assertEqual(calls, [])  # 零 REST
        self.assertEqual(ver, "99")
        self.assertEqual(len(statics), 2)
        self.assertEqual(scenes, ["审查时：先留接审。"])
        self.assertEqual(vers, [99, 98])

    def test_brief_info_missing_world_brief_fail_fast(self):
        orig_clone = team.CLONE
        with tempfile.TemporaryDirectory() as root:
            subprocess.run(["git", "init", "-q", root], check=True)
            team.CLONE = root
            try:
                with self.assertRaises(RuntimeError):
                    team.brief_info()
            finally:
                team.CLONE = orig_clone


if __name__ == "__main__":
    unittest.main()
