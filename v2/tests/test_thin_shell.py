"""thin_shell 同步自愈测试：脏克隆留档后对齐 origin/main。"""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import thin_shell


def git(cwd, *args):
    subprocess.run(["git", "-C", cwd, "-c", "user.email=t@t",
                    "-c", "user.name=t"] + list(args),
                   check=True, capture_output=True, text=True)


class SyncCloneTest(unittest.TestCase):
    def test_dirty_clone_archived_and_aligned(self):
        root = tempfile.mkdtemp(prefix="thin-shell-")
        origin = os.path.join(root, "origin.git")
        subprocess.run(["git", "init", "--bare", "-q", origin],
                       check=True)
        seed = os.path.join(root, "seed")
        subprocess.run(["git", "clone", "-q", origin, seed],
                       check=True, capture_output=True)
        git(seed, "checkout", "-q", "-b", "main")
        with open(os.path.join(seed, "f.txt"), "w") as f:
            f.write("new\n")
        git(seed, "add", ".")
        git(seed, "commit", "-qm", "new")
        git(seed, "push", "-q", "origin", "main")
        clone = os.path.join(root, "clone")
        subprocess.run(["git", "clone", "-q", origin, clone],
                       check=True, capture_output=True)
        git(clone, "checkout", "-q", "main")
        # 脏改动＋未跟踪残留：旧 ff-only 会中止，自愈须留档对齐
        with open(os.path.join(clone, "f.txt"), "w") as f:
            f.write("dirty\n")
        os.makedirs(os.path.join(clone, "v2"), exist_ok=True)
        with open(os.path.join(clone, "v2", "old.py"), "w") as f:
            f.write("old\n")
        note = thin_shell.sync_clone(clone)
        self.assertIn("留档", note)
        with open(os.path.join(clone, "f.txt")) as f:
            self.assertEqual(f.read(), "new\n")
        self.assertFalse(os.path.exists(
            os.path.join(clone, "v2", "old.py")))
        out = subprocess.run(
            ["git", "-C", clone, "stash", "list"],
            capture_output=True, text=True).stdout
        self.assertIn("thin-shell-sync-archive", out)


if __name__ == "__main__":
    unittest.main()
