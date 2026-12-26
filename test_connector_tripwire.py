"""connector_tripwire 测试：python3 test_connector_tripwire.py 直接跑。

状态分支（board/stamps/world）推送豁免写侧计数，代码分支
照旧——防逐文件批量写仓的门不许误拦板/戳/快照正常推送。
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import connector_tripwire as tw


class StateWriteTest(unittest.TestCase):
    def test_contents_write_state_branch_exempt(self):
        for branch in ("board", "stamps", "world"):
            self.assertTrue(tw._is_state_write(
                "PUT", "/repos/o/r/contents/board/1.tsv",
                {"branch": branch}))

    def test_contents_write_code_branch_not_exempt(self):
        self.assertFalse(tw._is_state_write(
            "PUT", "/repos/o/r/contents/x.py", {"branch": "main"}))
        self.assertFalse(tw._is_state_write(
            "PUT", "/repos/o/r/contents/x.py", None))

    def test_batch_commit_branch_context(self):
        self.assertFalse(tw._is_state_write(
            "POST", "/repos/o/r/git/commits", {"message": "x"}))
        with tw.push_branch("board"):
            self.assertTrue(tw._is_state_write(
                "POST", "/repos/o/r/git/commits", {"message": "x"}))
        with tw.push_branch("main"):
            self.assertFalse(tw._is_state_write(
                "POST", "/repos/o/r/git/commits", {"message": "x"}))
        # 上下文退出后不残留
        self.assertFalse(tw._is_state_write(
            "POST", "/repos/o/r/git/commits", {"message": "x"}))


if __name__ == "__main__":
    unittest.main()
