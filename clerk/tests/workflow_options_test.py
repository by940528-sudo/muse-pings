#!/usr/bin/env python3
"""workflow choice options 回归守卫（by940528-sudo/muse-ops#287）。

YAML 1.1 把裸 off/on/yes/no 解析成布尔值：options 里的裸
off 实际选项是 False，dispatch 传 mode=off 回 422「not in
the list of allowed values」。此守卫机械扫全部 workflow 的
options 行，裸布尔词即红；选项一律加引号。巡查已并入文员
（ops#615 R7）：patrol.yml 不得复活，reconcile.yml 须含巡查步（ops#654 合成）。
"""
import glob
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
BOOL_WORDS = {"on", "off", "yes", "no", "true", "false"}


def option_tokens(path):
    tokens = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = re.match(r"\s*options:\s*\[(.*)\]\s*$", line)
            if m:
                tokens += [t.strip() for t in m.group(1).split(",")]
    return tokens


class WorkflowOptionsTest(unittest.TestCase):
    def test_no_bare_yaml_bool_option(self):
        files = sorted(glob.glob(os.path.join(
            ROOT, ".github", "workflows", "*.yml")))
        self.assertTrue(files)
        for path in files:
            for tok in option_tokens(path):
                self.assertNotIn(
                    tok.lower(), BOOL_WORDS,
                    f"{os.path.basename(path)} options 裸布尔词 {tok!r}，"
                    "YAML 会解析成布尔值，须加引号")

    def test_patrol_merged_into_clerk(self):
        # ops#615 R7：独立 patrol 通道已撤，巡查随文员轮跑。
        self.assertFalse(os.path.exists(os.path.join(
            ROOT, ".github", "workflows", "patrol.yml")))
        with open(os.path.join(
                ROOT, ".github", "workflows", "reconcile.yml"),
                encoding="utf-8") as f:
            clerk = f.read()  # reconcile.yml 全文
        self.assertIn("python3 patrol.py --emit-row", clerk)
        # 巡查 commit 步提交后须丢弃 stamps/metrics 等工作区残留，
        # 否则 rebase 因 unstaged changes 失败、落行整轮丢失。
        self.assertIn("git restore --worktree -- .", clerk)
        self.assertIn('cron: "4,19,34,49 * * * *"', clerk)


if __name__ == "__main__":
    unittest.main()
