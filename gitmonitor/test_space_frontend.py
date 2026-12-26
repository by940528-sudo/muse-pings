"""Space-frontend freshness check + publish wake (board 9726).

Run: python3 -m unittest gitmonitor.test_space_frontend
A real temp git repo stands in for the clone (origin/main ref),
a temp dir for the installed space; the wake file is the real
guard-wake.json protocol in space_frontend.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from gitmonitor.deploy import space_frontend as sf

NOW = 1_800_000_000


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True,
                   capture_output=True, text=True,
                   env={**os.environ,
                        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t"})


class SpaceFrontend(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.clone = root / "clone"
        space = self.clone / "gitmonitor" / "space"
        (space / "client" / "src").mkdir(parents=True)
        (space / "client" / "src" / "App.tsx").write_text("v1\n")
        (space / "AGENTS.md").write_text("builder notes v1\n")
        (space / "package.json").write_text(
            '{\n  "name": "hatch-ts-space-git-jian-kong",\n'
            '  "private": true\n}\n')
        (space / "client" / "tests").mkdir()
        (space / "client" / "tests" / "a.test.ts").write_text("t1\n")
        git(self.clone, "init", "-q", "-b", "main")
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-qm", "v1")
        git(self.clone, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.space_dir = root / "ts-spaces" / "git-jian-kong"
        shutil.copytree(space, self.space_dir)
        self.wake = root / "data" / "guard-wake.json"
        self.wake.parent.mkdir(parents=True)
        self.state = {}

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, now=NOW):
        return sf.check_frontend(str(self.clone), str(self.space_dir),
                                 str(self.wake), self.state, now,
                                 fetch=False)

    def bump_main(self, text="v2\n"):
        p = self.clone / "gitmonitor/space/client/src/App.tsx"
        p.write_text(text)
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-qm", "v2")
        git(self.clone, "update-ref", "refs/remotes/origin/main", "HEAD")

    def test_current_no_wake(self):
        r = self.check()
        self.assertEqual(r["status"], "current")
        self.assertFalse(self.wake.exists())
        self.assertEqual(self.state["space_frontend"]["published_hash"],
                         r["repo_hash"])

    def test_stale_wakes_once_idempotent(self):
        self.bump_main()
        r = self.check()
        self.assertEqual(r["status"], "stale")
        self.assertTrue(r["wake"])
        self.assertEqual(r["changed_files"], ["client/src/App.tsx"])
        entries = sf.wake_entries(str(self.wake))
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["source"], "space-frontend")
        self.assertEqual(entries[0]["faults"], ["space_frontend_stale"])
        self.assertIn("artifact.edit", entries[0]["reason"])
        first = self.wake.read_text()
        r2 = self.check(now=NOW + 60)
        self.assertEqual(r2["status"], "stale")
        self.assertFalse(r2["wake"])  # pending wake not rewritten
        self.assertEqual(self.wake.read_text(), first)

    def test_consumed_but_still_stale_rewakes_after_cooldown(self):
        self.bump_main()
        self.check()
        taken = sf.consume_wake(str(self.wake))
        self.assertEqual(len(taken), 1)
        r = self.check(now=NOW + 60)
        self.assertFalse(r["wake"])  # inside 45-min cooldown
        self.assertFalse(self.wake.exists())
        r = self.check(now=NOW + sf.REWAKE_SECONDS)
        self.assertTrue(r["wake"])  # publish never happened: re-wake
        entries = sf.wake_entries(str(self.wake))
        self.assertNotEqual(entries[0]["wake_id"], taken[0]["wake_id"])

    def test_publish_clears_wake(self):
        self.bump_main()
        self.check()
        self.assertTrue(self.wake.exists())
        # agent re-publishes: installed code now matches main
        shutil.copy(self.clone / "gitmonitor/space/client/src/App.tsx",
                    self.space_dir / "client/src/App.tsx")
        r = self.check(now=NOW + 120)
        self.assertEqual(r["status"], "current")
        self.assertFalse(self.wake.exists())

    def test_new_hash_wakes_immediately_despite_cooldown(self):
        self.bump_main("v2\n")
        self.check()
        sf.consume_wake(str(self.wake))
        self.bump_main("v3\n")
        r = self.check(now=NOW + 60)
        self.assertTrue(r["wake"])

    def test_agents_and_tests_excluded(self):
        (self.clone / "gitmonitor/space/AGENTS.md").write_text("v2\n")
        (self.clone / "gitmonitor/space/client/tests/a.test.ts"
         ).write_text("t2\n")
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-qm", "docs+tests")
        git(self.clone, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.assertEqual(self.check()["status"], "current")

    def test_package_json_name_only_diff_is_current(self):
        # build system rewrites installed name to the space slug
        # (by940528-sudo/muse-ops#1028): not stale, no wake
        p = self.space_dir / "package.json"
        p.write_text(p.read_text().replace(
            "hatch-ts-space-git-jian-kong",
            "hatch-ts-space-git-jian-kong-2"))
        r = self.check()
        self.assertEqual(r["status"], "current")
        self.assertFalse(self.wake.exists())

    def test_package_json_other_field_diff_is_stale(self):
        p = self.space_dir / "package.json"
        p.write_text(p.read_text()
                     .replace("hatch-ts-space-git-jian-kong",
                              "hatch-ts-space-git-jian-kong-2")
                     .replace('"private": true', '"private": false'))
        r = self.check()
        self.assertEqual(r["status"], "stale")
        self.assertEqual(r["changed_files"], ["package.json"])

    def test_missing_file_is_stale(self):
        os.unlink(self.space_dir / "client/src/App.tsx")
        r = self.check()
        self.assertEqual(r["status"], "stale")
        self.assertEqual(r["missing_files"], ["client/src/App.tsx"])

    def test_extra_old_file_is_stale_data_whitelisted(self):
        # 源头删掉的旧文件在目标端留着：漂移报 extra_files；
        # 数据文件与生成件白名单不报。
        (self.space_dir / "client/src/Old.tsx").write_text("旧\n")
        (self.space_dir / "payload.json").write_text("{}")
        (self.space_dir / ".harness").mkdir()
        (self.space_dir / ".harness" / "x.json").write_text("{}")
        (self.space_dir / "app.db").write_text("db")
        (self.space_dir / "client" / "dist").mkdir()
        (self.space_dir / "client" / "dist" / "index.html").write_text("x")
        # 构建中途的暂存目录同属生成件，不报漂移（否则守护 wake
        # 宿主重发、重发再造暂存，自激循环）。
        for staging in (".space-build-staging",
                        ".space-build-cloudflare-staging",
                        ".space-build-cvm-staging"):
            (self.space_dir / staging).mkdir()
            (self.space_dir / staging / "index.html").write_text("x")
        r = self.check()
        self.assertEqual(r["status"], "stale")
        self.assertEqual(r["extra_files"], ["client/src/Old.tsx"])
        entries = sf.wake_entries(str(self.wake))
        self.assertEqual(entries[0]["detail"]["extra_files"],
                         ["client/src/Old.tsx"])
        self.assertIn("extra_files", entries[0]["reason"])

    def test_mirror_space_deletes_extra_keeps_data(self):
        (self.space_dir / "client/src/Old.tsx").write_text("旧\n")
        (self.space_dir / "payload.json").write_text('{"keep":1}')
        (self.space_dir / "client/src/App.tsx").write_text("stale\n")
        r = sf.mirror_space(str(self.clone), str(self.space_dir))
        self.assertEqual(r["deleted"], ["client/src/Old.tsx"])
        self.assertFalse((self.space_dir / "client/src/Old.tsx").exists())
        self.assertEqual((self.space_dir / "payload.json").read_text(),
                         '{"keep":1}')
        self.assertEqual(
            (self.space_dir / "client/src/App.tsx").read_text(), "v1\n")
        self.assertEqual(self.check()["status"], "current")

    def test_not_installed_skips_without_wake(self):
        r = sf.check_frontend(str(self.clone), str(self.space_dir) + "-x",
                              str(self.wake), self.state, NOW,
                              fetch=False)
        self.assertEqual(r["status"], "not_installed")
        self.assertFalse(self.wake.exists())

    def test_other_source_wake_preserved(self):
        sf.merge_wake(str(self.wake), {
            "wake_id": "payload:1:x", "source": "payload", "at": NOW,
            "faults": ["payload_stale"], "reason": "r", "detail": {}})
        self.bump_main()
        self.check()
        sources = {e["source"] for e in sf.wake_entries(str(self.wake))}
        self.assertEqual(sources, {"payload", "space-frontend"})
        shutil.copy(self.clone / "gitmonitor/space/client/src/App.tsx",
                    self.space_dir / "client/src/App.tsx")
        self.check(now=NOW + 60)
        sources = {e["source"] for e in sf.wake_entries(str(self.wake))}
        self.assertEqual(sources, {"payload"})  # only own entry cleared

    def test_bad_wake_file_quarantined_preserved_not_overwritten(self):
        # 坏 wake 文件隔离保全：原字节存 .bad-<哈希>，新唤醒
        # 照常写入，不把坏文件静默当空表覆盖销毁。
        self.wake.write_text("{坏 json")
        self.bump_main()
        r = self.check()
        self.assertEqual(r["status"], "stale")
        preserved = list(self.wake.parent.glob("guard-wake.json.bad-*"))
        self.assertEqual(len(preserved), 1)
        self.assertEqual(preserved[0].read_text(), "{坏 json")
        entries = sf.wake_entries(str(self.wake))
        self.assertEqual([e["source"] for e in entries],
                         ["space-frontend"])

    def test_mixed_wake_entries_preserve_original_copy(self):
        self.wake.write_text(json.dumps({"wakes": [
            {"wake_id": "payload:1:x", "source": "payload",
             "at": NOW, "faults": ["payload_stale"],
             "reason": "r", "detail": {}},
            "坏条目"]}, ensure_ascii=False))
        entries = sf.wake_entries(str(self.wake))
        self.assertEqual([e["source"] for e in entries], ["payload"])
        preserved = list(self.wake.parent.glob("guard-wake.json.bad-*"))
        self.assertEqual(len(preserved), 1)
        self.assertIn("坏条目", preserved[0].read_text())

    def test_bad_state_section_quarantined_not_crash(self):
        self.state = {"space_frontend": "坏形状"}
        r = self.check()
        self.assertEqual(r["status"], "current")
        self.assertEqual(
            self.state["space_frontend_quarantined"], "坏形状")
        self.assertIsInstance(self.state["space_frontend"], dict)

    def test_fetch_failure_is_degraded_not_current(self):
        # 测试仓无 origin remote：fetch 必失败。与旧 ref 一致
        # 只能报 degraded，不清 pending wake、不记 published。
        sf.merge_wake(str(self.wake), {
            "wake_id": "space-frontend:1:x",
            "source": "space-frontend", "at": NOW,
            "faults": ["space_frontend_stale"], "reason": "r",
            "detail": {"wake_key": "old"}})
        r = sf.check_frontend(str(self.clone), str(self.space_dir),
                              str(self.wake), self.state, NOW,
                              fetch=True)
        self.assertEqual(r["status"], "degraded")
        self.assertTrue(r["degraded"])
        self.assertEqual(r["fault"], "space_frontend_fetch_failed")
        self.assertNotIn(
            "published_hash",
            self.state.get("space_frontend") or {})
        entries = sf.wake_entries(str(self.wake))
        self.assertEqual(entries[0]["faults"],
                         ["space_frontend_fetch_failed"])

    def test_broken_clone_wakes_check_failed_not_silent(self):
        git(self.clone, "update-ref", "-d", "refs/remotes/origin/main")
        r = self.check()
        self.assertEqual(r["status"], "error")
        self.assertTrue(r["wake"])
        entries = sf.wake_entries(str(self.wake))
        self.assertEqual(entries[0]["faults"],
                         ["space_frontend_check_failed"])


if __name__ == "__main__":
    unittest.main()
