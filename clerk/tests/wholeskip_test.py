#!/usr/bin/env python3
"""wholeskip 整跳机械检测单测（板行 3294，归因
by940528-sudo/muse-ops#310 板行 3271）。

构造样本验收：档位整数倍间隔检出为整跳、不规则间隔不误报、
同人 24h 内 ≥3 次才落行、未 done 不重落、done 后冷却防刷、
冷却过后仍检出再落。判定口径不变（整跳仍计头条）。
用法：python3 clerk/tests/wholeskip_test.py [-v]"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))
import teamlib  # noqa: E402
import wholeskip  # noqa: E402

NOW = 1797288000


def stamps(gaps_min, interval=15, end=NOW):
    """按间隔分钟列表构造戳序列（末戳=end，档位恒 interval）。"""
    epochs = [end]
    for g in reversed(gaps_min):
        epochs.append(epochs[-1] - int(g * 60))
    epochs.reverse()
    out = []
    for i, e in enumerate(epochs):
        out.append({"epoch": e,
                    "round_gap": (int(gaps_min[i - 1] * 60)
                                  if i else None),
                    "next_interval_min": interval})
    return out


class ClassifyTest(unittest.TestCase):
    def test_whole_multiples(self):
        # 15min 档实际 45min（bai7 型）：3 倍整跳
        self.assertEqual(wholeskip.classify_gap(45 * 60, 15),
                         (True, 3))
        # 45min 档实际 90min：2 倍整跳
        self.assertEqual(wholeskip.classify_gap(90 * 60, 45),
                         (True, 2))
        # 容差 ±2min 内仍整跳，超出不算
        self.assertEqual(wholeskip.classify_gap(45 * 60 + 120, 15),
                         (True, 3))
        self.assertEqual(wholeskip.classify_gap(45 * 60 + 121, 15),
                         (False, None))

    def test_irregular_and_normal_not_whole(self):
        self.assertEqual(wholeskip.classify_gap(15 * 60, 15),
                         (False, None))       # 正常一拍
        self.assertEqual(wholeskip.classify_gap(26 * 60, 15),
                         (False, None))       # 不规则真堵/抖动
        self.assertEqual(wholeskip.classify_gap(45 * 60, None),
                         (False, None))       # 档位缺失判不了


class DetectTest(unittest.TestCase):
    def test_threshold_three_in_24h(self):
        # bai7 型：15min 档反复整 45min 三次 -> 检出
        det = wholeskip.detect({"bai7": stamps([45, 15, 45, 45])},
                               NOW)
        self.assertEqual(len(det["bai7"]), 3)
        self.assertTrue(all(r["headline"] and r["whole_skip"]
                            for r in det["bai7"]))
        # 只有两次不落行
        self.assertEqual(
            wholeskip.detect({"bai7": stamps([45, 15, 45])}, NOW),
            {})

    def test_new_stamps_without_field_use_identity(self):
        # 新戳无 next_interval_min：bai7 按恒 15 检整跳，
        # bai0 按恒 45（90min=2 倍）
        seq7 = stamps([45, 45, 45], interval=None)
        self.assertEqual(len(wholeskip.detect(
            {"bai7": seq7}, NOW)["bai7"]), 3)
        seq0 = stamps([90, 90, 90], interval=None)
        self.assertEqual(len(wholeskip.detect(
            {"bai0": seq0}, NOW)["bai0"]), 3)

    def test_irregular_headline_not_detected(self):
        # 不规则头条（delay>5min）三次也不触发整跳落行
        det = wholeskip.detect({"bai9": stamps([26, 38, 24])}, NOW)
        self.assertEqual(det, {})

    def test_window_and_headline_bounds(self):
        # 整跳但间隔 >2h 归停跳、不计头条、不检出
        det = wholeskip.detect(
            {"bai8": stamps([150, 150, 150], interval=15)}, NOW)
        self.assertEqual(det, {})
        # 24h 窗外整跳不计：三次整跳都在窗外
        old = stamps([45, 45, 45], end=NOW - 25 * 3600)
        self.assertEqual(wholeskip.detect({"bai7": old}, NOW), {})


class ApplyRowsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.board = os.path.join(self.tmp.name, "board")
        self.arch = os.path.join(self.tmp.name, "board-archive")
        os.makedirs(self.board)
        os.makedirs(self.arch)
        self.det = wholeskip.detect(
            {"bai7": stamps([45, 45, 45]),
             "bai0": stamps([90, 90, 90], interval=45)}, NOW)

    def rows(self):
        return teamlib.load_board_dir(self.board)

    def test_add_per_person_then_exists(self):
        acts = wholeskip.apply_rows(self.board, self.arch,
                                    self.det, NOW)
        self.assertEqual([a["action"] for a in acts],
                         ["added", "added"])
        rows = {r["owner"]: r for r in self.rows()}
        self.assertEqual(set(rows), {"bai0", "bai7"})
        for r in rows.values():
            self.assertEqual((r["state"], r["kind"], r["src"],
                              r["ref"]),
                             ("ready", "check", "patrol-wholeskip",
                              "ops#310"))
            self.assertIn("cron schedule", r["title"])
            # 自动行自带点名推进义务段（ops#509，pings#174
            # 一审打回第 1 条：直写 board 不经 BoardWriter）
            self.assertIn("【点名推进义务】", r["title"])
            self.assertIn("恒定间隔", r["title"])
            self.assertIn("恒定", r["next"])
            self.assertNotIn("戳档位", r["next"])
        self.assertNotEqual(rows["bai0"]["id"], rows["bai7"]["id"])
        # 未 done 不重落
        acts2 = wholeskip.apply_rows(self.board, self.arch,
                                     self.det, NOW + 1800)
        self.assertEqual([a["action"] for a in acts2],
                         ["exists", "exists"])
        self.assertEqual(len(self.rows()), 2)

    def test_cooldown_after_done_then_readd(self):
        wholeskip.apply_rows(self.board, self.arch, self.det, NOW)
        for r in self.rows():
            r["state"] = "done"
            r["updated"] = NOW + 3600
            with open(os.path.join(self.board, f"{r['id']}.tsv"),
                      "w", encoding="utf-8") as f:
                f.write(teamlib.dump_row(r))
        # done 后 24h 内冷却，不再落
        acts = wholeskip.apply_rows(self.board, self.arch, self.det,
                                    NOW + 7200)
        self.assertEqual([a["action"] for a in acts],
                         ["cooldown", "cooldown"])
        self.assertEqual(len(self.rows()), 2)
        # 冷却过后仍检出 -> 再落新行
        acts = wholeskip.apply_rows(
            self.board, self.arch, self.det,
            NOW + 3600 + wholeskip.COOLDOWN_SEC + 1)
        self.assertEqual([a["action"] for a in acts],
                         ["added", "added"])
        self.assertEqual(len(self.rows()), 4)


class RowTitleTest(unittest.TestCase):
    def test_title_covers_heartbeat_not_landed(self):
        # 板行 3988：schedule 已一致且 cron.runs 全 900s 时，
        # 缺拍成因是心跳未落戳而非 coalesced，文案不预设二分
        hits = wholeskip.stamp_records(
            stamps([45, 45, 45]), member="bai3")
        title = wholeskip.row_title("bai3", hits)
        self.assertIn("cron.runs", title)
        self.assertIn("心跳未落戳", title)
        self.assertNotIn("已一致则回帖说明整拍 coalesced", title)


if __name__ == "__main__":
    unittest.main(verbosity=2)
