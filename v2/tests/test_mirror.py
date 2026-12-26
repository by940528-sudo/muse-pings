"""镜像同步：源没有的目标文件删掉，白名单保留。

Run: python3 -m unittest v2.tests.test_mirror
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import mirror


class MirrorTree(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.src, self.dst = root / "src", root / "dst"
        (self.src / "sub").mkdir(parents=True)
        (self.src / "a.py").write_text("new\n")
        (self.src / "sub" / "b.py").write_text("b\n")
        (self.dst / "sub").mkdir(parents=True)
        (self.dst / "a.py").write_text("old\n")
        (self.dst / "stale.py").write_text("旧残留\n")
        (self.dst / "sub" / "gone.py").write_text("旧残留\n")
        (self.dst / "state").mkdir()
        (self.dst / "state" / "ledger.json").write_text("{}\n")
        (self.dst / "payload.json").write_text("{}\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_extra_deleted_preserve_kept(self):
        r = mirror.mirror_tree(str(self.src), str(self.dst),
                               preserve=("state", "payload.json"))
        self.assertEqual(r["deleted"], ["stale.py", "sub/gone.py"])
        self.assertFalse((self.dst / "stale.py").exists())
        self.assertTrue((self.dst / "state" / "ledger.json").exists())
        self.assertTrue((self.dst / "payload.json").exists())
        self.assertEqual((self.dst / "a.py").read_text(), "new\n")
        self.assertEqual((self.dst / "sub" / "b.py").read_text(), "b\n")

    def test_empty_dirs_pruned(self):
        (self.dst / "old-dir").mkdir()
        (self.dst / "old-dir" / "x.py").write_text("x\n")
        mirror.mirror_tree(str(self.src), str(self.dst),
                           preserve=("state", "payload.json"))
        self.assertFalse((self.dst / "old-dir").exists())
        self.assertTrue((self.dst / "state").exists())

    def test_refuses_dst_containing_src(self):
        with self.assertRaises(ValueError):
            mirror.mirror_tree(str(self.src), str(self.src.parent))


class CloneClean(unittest.TestCase):
    def test_only_tool_path_untracked_removed(self):
        with tempfile.TemporaryDirectory() as td:
            clone = Path(td)
            env = {**os.environ, "GIT_AUTHOR_NAME": "t",
                   "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                   "GIT_COMMITTER_EMAIL": "t@t"}
            subprocess.run(["git", "-C", td, "init", "-q", "-b", "main"],
                           check=True, capture_output=True, env=env)
            (clone / "v2").mkdir()
            (clone / "v2" / "cli.py").write_text("x\n")
            subprocess.run(["git", "-C", td, "add", "-A"], check=True,
                           capture_output=True, env=env)
            subprocess.run(["git", "-C", td, "commit", "-qm", "v1"],
                           check=True, capture_output=True, env=env)
            (clone / "v2" / "old_module.py").write_text("旧\n")
            (clone / "v2" / "__pycache__").mkdir()
            (clone / "v2" / "__pycache__" / "old.pyc").write_text("x")
            (clone / "stale_root.py").write_text("旧\n")
            (clone / ".gm-ledger.json").write_text("{}\n")
            (clone / "my-notes.md").write_text("成员自己的\n")
            removed = mirror.clone_clean(td)
            self.assertIn("v2/old_module.py", removed)
            self.assertIn("stale_root.py", removed)
            self.assertFalse((clone / "v2" / "old_module.py").exists())
            self.assertFalse((clone / "v2" / "__pycache__").exists())
            self.assertTrue((clone / "v2" / "cli.py").exists())
            self.assertTrue((clone / ".gm-ledger.json").exists())
            self.assertTrue((clone / "my-notes.md").exists())


if __name__ == "__main__":
    unittest.main()


class MirrorDstContainsSrcTest(unittest.TestCase):
    def test_tmp_inside_dst_rejected_with_guidance(self):
        # run-sched 旧形状：同步临时目录建在目标内，必被拒且指路。
        with tempfile.TemporaryDirectory() as td:
            dst = os.path.join(td, "pings2")
            src = os.path.join(dst, ".sync-tmp.abc")
            os.makedirs(src)
            with self.assertRaisesRegex(ValueError, "临时目录须建在目标外"):
                mirror.mirror_tree(src, dst)

    def test_run_sched_tmp_outside_dst(self):
        script = open(os.path.join(os.path.dirname(__file__), "..",
                                   "deploy", "run-sched.sh")).read()
        self.assertIn("mktemp -d /home/hatch/workspace/.pings2-sync.",
                      script)
        self.assertNotIn("pings2/.sync-tmp", script)


class SyncCheck(unittest.TestCase):
    def test_probe_extra_and_status(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            clone, runtime = root / "clone", root / "pings2"
            (clone / "v2").mkdir(parents=True)
            (clone / "v2" / "cli.py").write_text("x\n")
            env = {**os.environ, "GIT_AUTHOR_NAME": "t",
                   "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                   "GIT_COMMITTER_EMAIL": "t@t"}
            subprocess.run(["git", "-C", str(clone), "init", "-q",
                            "-b", "main"], check=True, capture_output=True,
                           env=env)
            subprocess.run(["git", "-C", str(clone), "add", "-A"],
                           check=True, capture_output=True, env=env)
            subprocess.run(["git", "-C", str(clone), "commit", "-qm", "v1"],
                           check=True, capture_output=True, env=env)
            runtime.mkdir()
            (runtime / "cli.py").write_text("x\n")
            (runtime / "__stale_probe__.py").write_text("探针\n")
            r = mirror.sync_check(str(clone), str(runtime))
            self.assertFalse(r["ok"])
            self.assertEqual(r["extra"], ["__stale_probe__.py"])
            self.assertTrue(r["clone_head"])
            mirror.mirror_tree(str(clone / "v2"), str(runtime),
                               preserve=("state", "board-checkout"))
            mirror.write_sync_status(str(runtime), True)
            r = mirror.sync_check(str(clone), str(runtime))
            self.assertTrue(r["ok"], r)
            self.assertTrue(r["sync_status"]["ok"])
            mirror.write_sync_status(str(runtime), False, "boom")
            r = mirror.sync_check(str(clone), str(runtime))
            self.assertFalse(r["ok"])
            self.assertEqual(r["sync_status"]["error"], "boom")
