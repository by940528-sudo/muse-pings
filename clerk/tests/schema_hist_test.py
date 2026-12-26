#!/usr/bin/env python3
"""schema 单测（查询面第 2 步）：临时 git 仓夹具——按行走版本、
转移序列、版本时间（当前 (state, owner) 组合进入时刻）。
用法：python3 clerk/tests/schema_hist_test.py [-v]"""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import schema  # noqa: E402
import teamlib  # noqa: E402

E1, E2, E3, E4, E5 = 1796800000, 1796801000, 1796802000, 1796803000, 1796804000


def row(rid=5, owner="bai1", state="ready", title="活", gen=1, meta=""):
    return {"id": rid, "owner": owner, "state": state, "blocked_by": [],
            "lease_until": 0, "gen": gen, "ref": "ops#1", "title": title,
            "updated": 0, "kind": "work", "src": "", "due": 0,
            "holder": "", "meta": meta}


class HistRepo(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="schema-")
        self.git("init", "-q")
        self.git("config", "user.email", "t@t")
        self.git("config", "user.name", "t")
        os.makedirs(os.path.join(self.dir, "board"))
        self._put("board/5.tsv", row(), E1)
        self._put("board/5.tsv", row(state="doing", gen=2), E2)
        self._put("board/5.tsv", row(owner="bai2", state="doing", gen=3), E3)
        os.makedirs(os.path.join(self.dir, "board-archive"))
        os.rename(os.path.join(self.dir, "board", "5.tsv"),
                  os.path.join(self.dir, "board-archive", "5.tsv"))
        self._put("board-archive/5.tsv",
                  row(owner="bai2", state="done", gen=3), E4, add_path="-A")
        self._put("board-archive/5.tsv",
                  row(owner="bai2", state="done", gen=3, title="活（改名）"),
                  E5)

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

    def test_versions_walk_board_and_archive(self):
        vs = schema.row_versions(self.dir, 5)
        self.assertEqual([e for e, _ in vs], [E1, E2, E3, E4, E5])
        self.assertEqual([r["state"] for _, r in vs],
                         ["ready", "doing", "doing", "done", "done"])

    def test_transitions_and_entered_at(self):
        vs = schema.row_versions(self.dir, 5)
        tr = schema.transitions(vs)
        self.assertEqual(tr[0]["changed"], ["created"])
        self.assertIn("state", tr[1]["changed"])
        self.assertIn("owner", tr[2]["changed"])
        # 当前组合 (done, bai2) 自 E4 进入；E5 只改标题不重置版本时间
        self.assertEqual(schema.entered_at(vs), E4)
        self.assertEqual(schema.ages_for(self.dir, [5]), {5: E4})

    def test_ages_for_budget_deadline_degrades_unknown(self):
        # 板行 3832 首审必改 2：ages 受预算约束，deadline 已过
        # 不发起 git、行列 unfinished 供标 unknown；预算充足
        # 时与 ages_for 同结果且 unfinished 为空。
        import time
        ages, unfinished = schema.ages_for_budget(
            self.dir, [5, 6], time.monotonic() - 1)
        self.assertEqual(ages, {5: None, 6: None})
        self.assertEqual(unfinished, [5, 6])
        ages, unfinished = schema.ages_for_budget(
            self.dir, [5], time.monotonic() + 60)
        self.assertEqual(ages, {5: E4})
        self.assertEqual(unfinished, [])

    def test_dispatched_marker_events(self):
        vs = [(E1, row(state="doing")),
              (E2, row(state="doing",
                       meta=teamlib.fmt_meta({"dispatched": str(E2)}))),
              (E3, row(state="doing"))]
        tr = schema.transitions(vs)
        self.assertEqual(tr[1]["dispatched"], "set")
        self.assertEqual(tr[2]["dispatched"], "cleared")

    def test_entered_at_fast_equivalent_and_early_stop(self):
        # ops#666：快路与全史路逐行一致（含归档移动 E4 组合段、
        # 标题变更不重置）；组合变化即停——blob 读取数远少于
        # 全史版本数（大历史下预算内算完的机制证据）。
        self.assertEqual(schema.entered_at_fast(self.dir, 5), E4)
        self.assertEqual(schema.entered_at_fast(self.dir, 5),
                         schema.entered_at(
                             schema.row_versions(self.dir, 5)))
        self.assertIsNone(schema.entered_at_fast(self.dir, 999))
        reads = []
        orig = schema._row_at
        schema._row_at = lambda c, s, r, deadline=None: (
            reads.append(s), orig(c, s, r, deadline=deadline))[1]
        try:
            # 深历史：同组合段之上再叠 30 个标题版本，快路仍只
            # 读到组合段边界（E3 组合不同即停），不读 E1/E2。
            for i in range(30):
                self._put("board-archive/5.tsv",
                          row(owner="bai2", state="done", gen=3,
                              title=f"活{i}"), E5 + 100 + i)
            self.assertEqual(
                schema.entered_at_fast(self.dir, 5), E4)
        finally:
            schema._row_at = orig
        self.assertLessEqual(len(reads), 34)  # 30 标题版+E5+E4+E3 边界
        self.assertEqual(schema.ages_for(self.dir, [5]), {5: E4})

    def test_fast_deadline_enforced_on_blocking_reads(self):
        # ops#666 返工（bai5 必改 4）：git log / cat-file 阻塞无
        # 输出时 deadline 必须强制到期，不靠逐行核时；无
        # deadline 时 FAST_TIMEOUT_SEC 封顶（ages_for 同享）。
        import io
        import time
        class FakeProc:
            def __init__(self):
                r, self._w = os.pipe()
                self.stdout = os.fdopen(r, "rb", buffering=0)
                self.stdin = io.BytesIO()
                self.terminated = False
            def poll(self):
                return None
            def __enter__(self):
                return self
            def __exit__(self, *exc):
                return False
            def communicate(self, input=None, timeout=None):
                return "", ""
            def terminate(self):
                self.terminated = True
            def wait(self, timeout=None):
                return 0
            def kill(self):
                pass
            def close(self):
                os.close(self._w)
                self.stdout.close()
        # git log 阻塞：deadline 0.2s 内抛 TimeoutError 并终止 proc。
        # entered_at_fast 先经 _existing_refs 以 subprocess.run
        # 预检 ref（内部 with Popen），故只拦 git log、其余
        # （rev-parse 预检）走真 Popen，不让预检撞坏夹具。
        fake = FakeProc()
        orig_popen, orig_cap = (schema.subprocess.Popen,
                                schema.FAST_TIMEOUT_SEC)
        def popen_for(fake_proc):
            return lambda *a, **k: (
                fake_proc if "log" in a[0]
                else orig_popen(*a, **k))
        schema.subprocess.Popen = popen_for(fake)
        try:
            t0 = time.monotonic()
            with self.assertRaises(TimeoutError):
                schema.entered_at_fast(
                    self.dir, 5, deadline=t0 + 0.2)
            self.assertLess(time.monotonic() - t0, 3)
            self.assertTrue(fake.terminated)
            # 无 deadline：封顶值改小后同样强制到期
            fake2 = FakeProc()
            schema.subprocess.Popen = popen_for(fake2)
            schema.FAST_TIMEOUT_SEC = 0.2
            t0 = time.monotonic()
            with self.assertRaises(TimeoutError):
                schema.entered_at_fast(self.dir, 5)
            self.assertLess(time.monotonic() - t0, 3)
            fake2.close()
        finally:
            schema.subprocess.Popen = orig_popen
            schema.FAST_TIMEOUT_SEC = orig_cap
            fake.close()
        # cat-file 阻塞：_Batch.read deadline 到期抛错并关进程
        batch = schema._Batch(self.dir)
        fake3 = FakeProc()
        batch.proc = fake3
        t0 = time.monotonic()
        with self.assertRaises(TimeoutError):
            batch.read("deadbeef:board/5.tsv", deadline=t0 + 0.2)
        self.assertLess(time.monotonic() - t0, 3)
        self.assertIsNone(batch.proc)
        fake3.close()

    def test_missing_row(self):
        self.assertEqual(schema.row_versions(self.dir, 999), [])
        self.assertIsNone(schema.entered_at([]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
