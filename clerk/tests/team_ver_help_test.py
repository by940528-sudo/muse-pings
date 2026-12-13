#!/usr/bin/env python3
"""team help 版号校验单测（by940528-sudo/muse-ops#437 板行 2660）。

判据正本在 .github/scripts/cross-repo-ci-lint.py 的
team_ver_help_mismatches（CI pull_request 事件同调，仓根有 team
文件才生效）；本夹具钉行为契约（EXP-0011）：说明句版号与变更日志
条目出处对齐则绿、任一处手写分叉则红，不钉文案形状。
事故复刻：REST 打点说明句误写 v35（事实 v37，板行 2653 返工）。
"""
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
_spec = importlib.util.spec_from_file_location(
    "cross_repo_ci_lint",
    os.path.join(ROOT, ".github", "scripts", "cross-repo-ci-lint.py"))
lint = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lint)
check = lint.team_ver_help_mismatches

LOG = ('TEAM_VER = "v37"  # 脚本版本；v37＝by940528-sudo/muse-ops#437 '
       'REST 打点；v36＝by940528-sudo/muse-ops#297 评审链；'
       'v35＝by940528-sudo/muse-ops#384 supersede rewiring\n')


def src(help_text, log=LOG):
    return '#!/usr/bin/env python3\n"""' + help_text + '"""\n' + log


GOOD = src("格式（v6 起；v7 起戳尾追加脚本三行）。\n"
           "v37 起戳尾再追加 REST 打点三行（ops#437 行 A，脚本自写）：\n")


class TeamVerHelpTest(unittest.TestCase):
    def test_aligned_green(self):
        self.assertEqual(check(GOOD), [])

    def test_incident_v35_fork_red(self):
        bad = GOOD.replace("v37 起戳尾", "v35 起戳尾")
        fails = check(bad)
        self.assertEqual(len(fails), 1)
        self.assertIn("v35", fails[0])
        self.assertIn("ops#437", fails[0])

    def test_wrong_ref_anchor_red(self):
        bad = GOOD.replace("（ops#437 行 A", "（ops#384 行 A")
        self.assertEqual(len(check(bad)), 1)

    def test_missing_anchor_red(self):
        bad = GOOD.replace("（ops#437 行 A，脚本自写）", "（脚本自写）")
        fails = check(bad)
        self.assertEqual(len(fails), 1)
        self.assertIn("锚点", fails[0])

    def test_future_version_red(self):
        bad = GOOD.replace("v37 起", "v38 起")
        self.assertTrue(any("未来版号 v38" in f for f in check(bad)))

    def test_team_ver_vs_log_head_red(self):
        bad = src("v37 起戳尾再追加 REST 打点三行（ops#437）：",
                  LOG.replace('"v37"', '"v38"', 1))
        self.assertTrue(any("TEAM_VER=v38" in f for f in check(bad)))

    def test_log_gap_red(self):
        log = LOG.replace("v36＝by940528-sudo/muse-ops#297 评审链；", "")
        bad = src("v37 起戳尾再追加 REST 打点三行（ops#437）：", log)
        self.assertTrue(any("连续" in f for f in check(bad)))

    def test_pre_log_history_exempt(self):
        # 日志起点（v35）之前的历史说明无条目可对，不要求锚点
        self.assertEqual(check(src("格式（v6 起；v7 起戳尾三行）。")), [])

    def test_real_team_file_green(self):
        with open(os.path.join(ROOT, "team"), encoding="utf-8") as f:
            self.assertEqual(check(f.read()), [])

    def test_no_team_file_skips(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(lint.check_team_ver_help(d), [])


if __name__ == "__main__":
    unittest.main()
