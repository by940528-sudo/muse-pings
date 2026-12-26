"""connector_tripwire 测试：python3 test_connector_tripwire.py 直接跑。

状态分支（board/stamps/world）推送豁免写侧计数，代码分支
照旧——防逐文件批量写仓的门不许误拦板/戳/快照正常推送。
短时高频判断：滚动 60 秒窗口连发超阈才拦，间隔拉开不拦。
fail-fast：kind 非法抛错、状态损坏隔离重建告警、阈值
配置非整数响亮报错，不静默回退。
"""

import os
import sys
import unittest
import unittest.mock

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




class ShortWindowTest(unittest.TestCase):
    """短时高频判断（2026-12-26 用户口径）：滚动 60 秒窗口，
    写侧 1 分钟内第 11 次拦、读侧第 41 次拦；间隔拉开不拦；
    窗口滑过自动恢复，不再长窗口累计误伤。"""

    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self._env = unittest.mock.patch.dict(
            os.environ,
            {"TEAM_FILE_READ_STATE":
             os.path.join(self._tmp.name, "window.json")})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def test_write_burst_blocked_at_eleventh(self):
        for i in range(10):
            blocked, _ = tw._tripwire_check("o/r", "write", now=1000 + i)
            self.assertIsNone(blocked, f"第 {i + 1} 次不应拦")
        blocked, _ = tw._tripwire_check("o/r", "write", now=1010)
        self.assertIsNotNone(blocked)
        self.assertIn("60 秒", blocked.decode())

    def test_write_spaced_not_blocked(self):
        # 每 61 秒一次，连写 15 次（长窗口旧口径第 11 次就拦）
        for i in range(15):
            blocked, _ = tw._tripwire_check(
                "o/r", "write", now=1000 + 61 * i)
            self.assertIsNone(blocked, f"间隔拉开第 {i + 1} 次不应拦")

    def test_write_recovers_after_window_slides(self):
        for i in range(10):
            tw._tripwire_check("o/r", "write", now=1000 + i)
        blocked, _ = tw._tripwire_check("o/r", "write", now=1010)
        self.assertIsNotNone(blocked)
        # 61 秒后最早的记录滑出窗口，恢复放行
        blocked, _ = tw._tripwire_check("o/r", "write", now=1061)
        self.assertIsNone(blocked)

    def test_read_burst_blocked_at_forty_first(self):
        for i in range(40):
            blocked, _ = tw._tripwire_check("o/r", "read", now=2000)
            self.assertIsNone(blocked, f"第 {i + 1} 次读不应拦")
        blocked, _ = tw._tripwire_check("o/r", "read", now=2000)
        self.assertIsNotNone(blocked)
        blocked, _ = tw._tripwire_check("o/r", "read", now=2061)
        self.assertIsNone(blocked)

    def test_read_write_counted_separately(self):
        for i in range(10):
            tw._tripwire_check("o/r", "write", now=3000 + i)
        blocked, _ = tw._tripwire_check("o/r", "read", now=3010)
        self.assertIsNone(blocked)


    def test_write_block_message_reason_and_guidance(self):
        # 拦截输出必须含原因与正确方法指路，不能只报错
        for i in range(10):
            tw._tripwire_check("o/r", "write", now=4000 + i)
        blocked, _ = tw._tripwire_check("o/r", "write", now=4010)
        text = blocked.decode()
        for phrase in ("未发送", "滚动 60 秒", "已 10 次",
                       "拦截线 10", "第 11 次", "拦的原因",
                       "二次限流", "整树一次提交", "gh.py push o/r",
                       "状态分支 board/stamps/world 已豁免",
                       "等窗口滑过约 50 秒"):
            self.assertIn(phrase, text)
        import json
        self.assertEqual(json.loads(text)["retry_after_seconds"], 50)

    def test_read_block_message_reason_and_guidance(self):
        for i in range(40):
            tw._tripwire_check("o/r", "read", now=5000)
        blocked, _ = tw._tripwire_check("o/r", "read", now=5030)
        text = blocked.decode()
        for phrase in ("未发送", "已 40 次", "拦截线 40",
                       "第 41 次", "拦的原因", "二次限流",
                       "gh.py repo-read o/r", "等窗口滑过约 30 秒"):
            self.assertIn(phrase, text)


class FailFastTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self._tmp.name, "window.json")
        self._env = unittest.mock.patch.dict(
            os.environ, {"TEAM_FILE_READ_STATE": self.state})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def test_illegal_kind_raises(self):
        for kind in ("Read", "reads", "", None):
            with self.assertRaises(ValueError):
                tw._tripwire_check("o/r", kind, now=1000)

    def test_corrupt_state_quarantined_and_rebuilt(self):
        import glob
        import io
        import json
        with open(self.state, "w", encoding="utf-8") as f:
            f.write("{not json")
        err = io.StringIO()
        with unittest.mock.patch("sys.stderr", err):
            blocked, _ = tw._tripwire_check("o/r", "read", now=1000)
        self.assertIsNone(blocked)
        self.assertIn("隔离", err.getvalue())
        quarantined = glob.glob(self.state + ".quarantine-*")
        self.assertEqual(len(quarantined), 1)
        with open(quarantined[0], encoding="utf-8") as f:
            self.assertEqual(f.read(), "{not json")
        with open(self.state, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"read:o/r": [1000]})

    def test_wrong_shape_state_quarantined(self):
        import glob
        with open(self.state, "w", encoding="utf-8") as f:
            f.write('{"read:o/r": "oops"}')
        with unittest.mock.patch("sys.stderr", __import__("io").StringIO()):
            blocked, _ = tw._tripwire_check("o/r", "read", now=1000)
        self.assertIsNone(blocked)
        self.assertEqual(len(glob.glob(self.state + ".quarantine-*")), 1)

    def test_invalid_threshold_raises(self):
        with unittest.mock.patch.dict(
                os.environ, {"TEAM_FILE_READ_WARN": "abc"}):
            with self.assertRaises(ValueError):
                tw._tripwire_check("o/r", "read", now=1000)


if __name__ == "__main__":
    unittest.main()
