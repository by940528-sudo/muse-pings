#!/usr/bin/env python3
"""stats_extract 单测（查询面第 5 步）：临时 git 仓夹具——建行、
认领、置 done、归档四段历史，断言事件序列与类别。
用法：python3 clerk/tests/stats_extract_test.py [-v]"""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import stats_extract  # noqa: E402
import teamlib  # noqa: E402

E = [1796800000 + 1000 * i for i in range(5)]


def row(state="ready", owner="pool", gen=1, **kw):
    r = {"id": 7, "owner": owner, "state": state, "blocked_by": [],
         "lease_until": 0, "gen": gen, "ref": "ops#1", "title": "活",
         "updated": 0, "kind": "work", "src": "", "due": 0,
         "holder": "", "meta": ""}
    r.update(kw)
    return r


class ExtractTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="statsx-")
        self.git("init", "-q")
        self.git("config", "user.email", "t@t")
        self.git("config", "user.name", "t")
        os.makedirs(os.path.join(self.dir, "board"))
        self._put("board/7.tsv", row(), E[0])
        self._put("board/7.tsv", row(state="doing", owner="bai1", gen=2),
                  E[1])
        self._put("board/7.tsv", row(state="done", owner="bai1", gen=2),
                  E[2])
        os.makedirs(os.path.join(self.dir, "board-archive"))
        os.rename(os.path.join(self.dir, "board", "7.tsv"),
                  os.path.join(self.dir, "board-archive", "7.tsv"))
        self._put("board-archive/7.tsv",
                  row(state="done", owner="bai1", gen=2), E[3],
                  add_path="-A")

    def git(self, *args, env_extra=None):
        env = dict(os.environ)
        if env_extra:
            env.update(env_extra)
        r = subprocess.run(["git", "-C", self.dir] + list(args),
                           capture_output=True, text=True, env=env)
        assert r.returncode == 0, r.stderr
        return r

    def _put(self, path, r, epoch, add_path=None):
        with open(os.path.join(self.dir, path), "w", encoding="utf-8") as f:
            f.write(teamlib.dump_row(r))
        self.git("add", add_path or path)
        env = {"GIT_AUTHOR_DATE": f"@{epoch} +0000",
               "GIT_COMMITTER_DATE": f"@{epoch} +0000"}
        self.git("commit", "-q", "-m", f"v{epoch}", env_extra=env)

    def test_event_sequence(self):
        evs = list(stats_extract.extract(self.dir))
        self.assertEqual([e["category"] for e in evs],
                         ["created", "claimed", "done", "archived"])
        self.assertEqual([e["epoch"] for e in evs], E[:4])
        self.assertIsNone(evs[0]["from"])
        self.assertEqual(evs[1]["from"]["state"], "ready")
        self.assertEqual(evs[1]["to"]["owner"], "bai1")
        self.assertTrue(all(e["row_id"] == 7 for e in evs))

    def test_archive_migration_no_double_count(self):
        # main 删归档副本＋同内容归档行重现（迁移/同步形态）
        # 都不是行转移，archived 只计最初一次。
        os.remove(os.path.join(self.dir, "board-archive", "7.tsv"))
        self.git("add", "-A")
        env = {"GIT_AUTHOR_DATE": f"@{E[4]} +0000",
               "GIT_COMMITTER_DATE": f"@{E[4]} +0000"}
        self.git("commit", "-q", "-m", "del-archive", env_extra=env)
        self._put("board-archive/7.tsv",
                  row(state="done", owner="bai1", gen=2), E[4] + 500,
                  add_path="-A")
        evs = list(stats_extract.extract(self.dir))
        self.assertEqual([e["category"] for e in evs],
                         ["created", "claimed", "done", "archived"])

    def test_since_filter(self):
        evs = list(stats_extract.extract(self.dir, since=E[2]))
        self.assertEqual([e["category"] for e in evs], ["done", "archived"])

    def test_classify_units(self):
        a = row(state="doing", owner="bai1", gen=2)
        b = row(state="ready", owner="bai1", gen=3)
        self.assertEqual(stats_extract.classify(a, b, "board/7.tsv"),
                         "reaped")
        c = row(state="ready", owner="bai2", gen=3)
        self.assertEqual(stats_extract.classify(b, c, "board/7.tsv"),
                         "reassigned")
        d = row(state="doing", owner="bai1", gen=2,
                meta=teamlib.fmt_meta({"dispatched": "1796801000"}))
        self.assertEqual(stats_extract.classify(a, d, "board/7.tsv"),
                         "dispatched")


if __name__ == "__main__":
    unittest.main(verbosity=2)
