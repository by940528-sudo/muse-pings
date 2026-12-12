#!/usr/bin/env python3
"""workflow choice options 回归守卫（by940528-sudo/muse-ops#287）。

YAML 1.1 把裸 off/on/yes/no 解析成布尔值：patrol.yml 的
options: [..., off] 实际选项是 False，dispatch 传 mode=off 回
422「not in the list of allowed values」，关停开关 off 档在
Actions 侧不可演练。此守卫机械扫全部 workflow 的 options 行，
裸布尔词即红；选项一律加引号。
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

    def test_patrol_off_option_quoted(self):
        toks = option_tokens(os.path.join(
            ROOT, ".github", "workflows", "patrol.yml"))
        self.assertIn('"off"', toks)


if __name__ == "__main__":
    unittest.main()
