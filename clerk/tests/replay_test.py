#!/usr/bin/env python3
"""文员 v0 干跑回放测试（收敛稿 §7 验收表）。

用合成夹具回放两起事故，冻结时刻 --now 1796837700（2026-12-10 02:35 JST）：
  A. #89 三个 PR 合入 -> 3 行 done + 核关闭条件行 + 板视图首行草稿
     （#89 正文无“关闭条件：机械”声明，故不代关，只建核查行）
  B. #230 只发评论请 main 确认（无 /ask，45 分钟前）-> 提醒一次
  C. 幂等：B 重放一次（去重记录已含 comment-9001）-> 跳过，零草稿
  D. 额度线函数（纯函数单测）：用户原例三点＋bai4 实况＋自动指派排除 main
  E. #89 单据关闭 -> 只置 ref=issue-89 的行 done；板视图 note 按实际匹配
     情况措辞，不谎称「全部板行 done」（自审新发现 S1）
硬约束断言：回放前后夹具板行文件字节不变；--live 与 --source cross-repo
均被拒绝（退出码 2）。

用法：python3 clerk/tests/replay_test.py [-v]
"""
import hashlib
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CLERK = os.path.join(HERE, "..", "clerk.py")
FIX = os.path.join(HERE, "fixtures")
NOW = "1796837700"  # 2026-12-10 02:35 JST

sys.path.insert(0, os.path.join(HERE, ".."))
import clerk as clerk_mod  # noqa: E402  （纯函数单测用；回放仍走子进程）


def run(*args):
    cmd = [sys.executable, CLERK, "--dry-run", "--now", NOW, *args]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60)


def digest_tree(root):
    out = {}
    for dirpath, _dirs, files in os.walk(root):
        for name in sorted(files):
            path = os.path.join(dirpath, name)
            with open(path, "rb") as f:
                out[os.path.relpath(path, root)] = hashlib.sha256(f.read()).hexdigest()
    return out


class ReplayTest(unittest.TestCase):
    def test_a_89_three_prs_merged(self):
        before = digest_tree(os.path.join(FIX, "board-a"))
        outs = []
        for pr in ("pr-101", "pr-102", "pr-103"):
            r = run("--event-name", "pull_request",
                    "--event-file", os.path.join(FIX, f"{pr}.json"),
                    "--board-dir", os.path.join(FIX, "board-a"))
            self.assertEqual(r.returncode, 0, r.stderr)
            outs.append(r.stdout)
        joined = "\n".join(outs)
        # 3 行 done（每 PR 各一行）
        for rid in ("#201", "#202", "#203"):
            self.assertIn(f"行 {rid} 置 done", joined)
        # Closes #89：#89 无机械声明 -> 建核关闭条件行给首行 owner（bai2），不代关
        self.assertIn("建「核关闭条件」行给 bai2：ref=issue-89", joined)
        self.assertNotIn("关单 #89", joined)
        # 板视图首行草稿（只由带 Closes 的 PR 触发一次）
        self.assertEqual(joined.count("单 #89 首行草稿"), 1)
        # 板视图按“计划后”状态算：#201 已 done，球转给下一行 #202 的 bai3
        self.assertIn("【板视图｜2026-12-10 02:35 JST】球在 bai3 · 行 #202（doing）", joined)
        self.assertIn("PR #101 已合入，待核关闭条件", joined)
        # 干跑：实际写入永远 0
        self.assertIn("实际写入 0 项", joined)
        # 硬约束：夹具板行文件字节不变
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-a")))

    def test_b_230_comment_only_reminds_once(self):
        before = digest_tree(os.path.join(FIX, "board-b"))
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "comment-230.json"),
                "--board-dir", os.path.join(FIX, "board-b"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("提醒一次：评论有请求、板上无行已 45 分钟（#230，评论 9001）", r.stdout)
        self.assertIn("草稿｜@bai4 这条评论像是在提请求", r.stdout)
        self.assertIn("草稿｜请用一行命令重提：`/ask @对象 所求一句", r.stdout)
        self.assertIn("实际写入 0 项", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-b")))

    def test_c_230_replay_is_deduped(self):
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "comment-230.json"),
                "--board-dir", os.path.join(FIX, "board-b"),
                "--dedup-file", os.path.join(FIX, "dedup-230.json"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("重复事件，已去重（key=comment-9001）", r.stdout)
        self.assertNotIn("提醒一次", r.stdout)
        self.assertNotIn("草稿｜", r.stdout)

    def test_e_89_issue_closed_note_matches_reality(self):
        # E. #89 单据关闭 -> 只置 ref=issue-89 的行 done；板视图 note 按实际
        # 匹配情况措辞，不谎称「全部板行 done」（自审新发现 S1）。
        before = digest_tree(os.path.join(FIX, "board-e"))
        r = run("--event-name", "issues",
                "--event-file", os.path.join(FIX, "issue-89.json"),
                "--board-dir", os.path.join(FIX, "board-e"))
        self.assertEqual(r.returncode, 0, r.stderr)
        # 只 done issue-89 行；同单 pr-101 行与他单 issue-90 行不动
        self.assertIn("行 #301 置 done", r.stdout)
        self.assertNotIn("行 #302 置 done", r.stdout)
        self.assertNotIn("行 #303 置 done", r.stdout)
        # 板视图：球转给下一活行 #302 的 bai3；note 如实写 1 行 done、仍有 2 行未 done
        self.assertIn("【板视图｜2026-12-10 02:35 JST】球在 bai3 · 行 #302（doing）", r.stdout)
        self.assertIn("单已关闭，本单 1 行 done，板上仍有 2 行未 done", r.stdout)
        self.assertNotIn("全部板行 done", r.stdout)
        self.assertIn("实际写入 0 项", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-e")))
        # 全 done 情形：板上只剩被关单的这一行时才称「全部板行 done」
        before2 = digest_tree(os.path.join(FIX, "board-e2"))
        r2 = run("--event-name", "issues",
                 "--event-file", os.path.join(FIX, "issue-89.json"),
                 "--board-dir", os.path.join(FIX, "board-e2"))
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("行 #311 置 done", r2.stdout)
        self.assertIn("单已关闭，全部板行 done", r2.stdout)
        self.assertIn("球在 bai2 · 行 #311 已 done", r2.stdout)
        self.assertEqual(before2, digest_tree(os.path.join(FIX, "board-e2")))
        # 零匹配情形：板上只有 pr-N 行，零行 done，note 如实写无匹配
        before3 = digest_tree(os.path.join(FIX, "board-a"))
        r3 = run("--event-name", "issues",
                 "--event-file", os.path.join(FIX, "issue-89.json"),
                 "--board-dir", os.path.join(FIX, "board-a"))
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertNotIn("置 done", r3.stdout)
        self.assertIn("单已关闭，本单无匹配板行", r3.stdout)
        self.assertEqual(before3, digest_tree(os.path.join(FIX, "board-a")))

    def test_live_and_cross_repo_refused(self):
        r = run("--live", "--event-name", "schedule",
                "--event-file", os.path.join(FIX, "comment-230.json"),
                "--board-dir", os.path.join(FIX, "board-b"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("拒绝：v0 只有干跑模式", r.stderr)
        r = run("--source", "cross-repo", "--event-name", "schedule",
                "--event-file", os.path.join(FIX, "comment-230.json"),
                "--board-dir", os.path.join(FIX, "board-b"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("跨仓事件接入待", r.stderr)


class QuotaTest(unittest.TestCase):
    """D 组：额度线函数（收敛稿 §1 软档，用户 2026-12-10 02:45 JST 补充）。"""

    def test_d_user_examples(self):
        # 用户原例：周期过 1% 可用 10%，过 64% 可用 80%，到 100% 用满 100%
        now = 1_000_000
        period = 7 * 86400
        for t, limit_pct, over_pct in ((0.01, 10, 11), (0.64, 80, 81),
                                       (1.0, 100, None)):
            reset_at = now + int((1 - t) * period)
            allowed, u, tt, limit = clerk_mod.quota_allows_new_work(
                limit_pct, reset_at, now)
            self.assertTrue(allowed, (t, limit_pct))
            self.assertAlmostEqual(tt, t, places=6)
            self.assertAlmostEqual(limit, t ** 0.5, places=6)
            if over_pct is not None:
                self.assertFalse(
                    clerk_mod.quota_allows_new_work(over_pct, reset_at, now)[0])

    def test_d_bai4_now(self):
        # bai4 实况：used 54%，reset 2026-12-13 20:06 JST，冻结时刻 02:35 JST
        allowed, u, t, limit = clerk_mod.quota_allows_new_work(
            54, 1797159960, 1796837700)
        self.assertTrue(allowed)
        self.assertAlmostEqual(t, 0.467, places=3)
        self.assertAlmostEqual(limit, 0.683, places=3)

    def test_d_auto_assign_excludes_main(self):
        ok = dict(author="bai5", prev_owner="bai2",
                  stamp_fresh=True, quota_ok=True)
        self.assertFalse(clerk_mod.auto_assign_eligible("main", **ok))
        self.assertTrue(clerk_mod.auto_assign_eligible("bai4", **ok))
        self.assertFalse(clerk_mod.auto_assign_eligible("bai5", **ok))  # 作者
        self.assertFalse(clerk_mod.auto_assign_eligible("bai2", **ok))  # 上一环
        self.assertFalse(clerk_mod.auto_assign_eligible(
            "bai4", **{**ok, "stamp_fresh": False}))
        self.assertFalse(clerk_mod.auto_assign_eligible(
            "bai4", **{**ok, "quota_ok": False}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
