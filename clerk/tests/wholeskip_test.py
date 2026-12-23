#!/usr/bin/env python3
"""wholeskip 整跳机械检测单测（板行 3294，归因
by940528-sudo/muse-ops#310 板行 3271）。

构造样本验收：档位整数倍间隔检出为整跳、不规则间隔不误报、
同人 24h 内 ≥3 次才落行、未 done 不重落、done 核销后同段
（含归档后）不重落、未核销新段 ≥3 才落且只报新段、存量
wholeskip_last 锚抑制。判定口径不变（整跳仍计头条）。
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


def stamps(gaps_min, end=NOW):
    """按间隔分钟列表构造戳序列（末戳=end；无额度字段按快档）。"""
    epochs = [end]
    for g in reversed(gaps_min):
        epochs.append(epochs[-1] - int(g * 60))
    epochs.reverse()
    out = []
    for i, e in enumerate(epochs):
        out.append({"epoch": e,
                    "round_gap": (int(gaps_min[i - 1] * 60)
                                  if i else None)})
    return out


def hit(epoch):
    return {"epoch": epoch, "gap_sec": 45 * 60,
            "prev_interval_min": 15, "delay_sec": 30 * 60,
            "whole_skip": True, "gap_multiple": 3,
            "headline": True}


def write_row(directory, row):
    with open(os.path.join(directory, f"{row['id']}.tsv"),
              "w", encoding="utf-8") as f:
        f.write(teamlib.dump_row(row))


def done_row(rid, member, epochs, updated, legacy=False,
             cancelled=False):
    meta = {"wholeskip_count": len(epochs),
            "wholeskip_last": epochs[-1],
            "wholeskip_window_h": 24}
    if not legacy:
        meta["wholeskip_hits"] = ",".join(str(e) for e in epochs)
    if cancelled:
        meta["cancelled_by"] = member
    return {"id": rid, "owner": member, "state": "done",
            "blocked_by": [], "lease_until": 0, "gen": 2,
            "ref": "ops#310", "title": "[整跳催改] 已核销",
            "updated": updated, "kind": "check",
            "src": "patrol-wholeskip", "due": 0, "holder": "",
            "meta": teamlib.fmt_meta(meta), "branch": "",
            "next": "", "wo": "ops#310"}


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

    def test_stamps_use_identity_interval(self):
        # 无额度字段按快档：bai7 15 检整跳，bai0 45（90min=2 倍）
        seq7 = stamps([45, 45, 45])
        self.assertEqual(len(wholeskip.detect(
            {"bai7": seq7}, NOW)["bai7"]), 3)
        seq0 = stamps([90, 90, 90])
        self.assertEqual(len(wholeskip.detect(
            {"bai0": seq0}, NOW)["bai0"]), 3)

    def test_slow_tier_prev_stamp_not_whole_skip(self):
        # 上一戳额度判慢档（t=0.5、used=90）：bai7 期望 45 分钟，
        # 45 分钟间隔是正常一拍不误报整跳；90 分钟才是 2 倍整跳。
        # bai0 同用量 u>t 慢档 120 分钟，120 分钟间隔正常。
        def slow_stamps(gaps):
            seq = stamps(gaps)
            for st in seq:
                st["used_pct"] = 90
                st["reset_at"] = st["epoch"] + 7 * 86400 // 2
            return seq
        self.assertEqual(wholeskip.detect(
            {"bai7": slow_stamps([45, 45, 45])}, NOW), {})
        det = wholeskip.detect({"bai7": slow_stamps([90, 90, 90])}, NOW)
        self.assertEqual(len(det["bai7"]), 3)
        self.assertTrue(all(r["prev_interval_min"] == 45
                            for r in det["bai7"]))
        recs = wholeskip.stamp_records(slow_stamps([120, 120]),
                                       member="bai0")
        self.assertTrue(all(r["prev_interval_min"] == 120
                            and not r["whole_skip"]
                            and r["delay_sec"] == 0 for r in recs))

    def test_irregular_headline_not_detected(self):
        # 不规则头条（delay>5min）三次也不触发整跳落行
        det = wholeskip.detect({"bai9": stamps([26, 38, 24])}, NOW)
        self.assertEqual(det, {})

    def test_window_and_headline_bounds(self):
        # 整跳但间隔 >2h 归停跳、不计头条、不检出
        det = wholeskip.detect(
            {"bai8": stamps([150, 150, 150])}, NOW)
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
             "bai0": stamps([90, 90, 90])}, NOW)

    def rows(self):
        return teamlib.load_board_dir(self.board)

    def test_add_per_person_then_exists(self):
        acts = wholeskip.apply_rows(self.board, teamlib.load_board_dir(self.arch),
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
            # 一审打回第 1 条：直写 board 不经 ActionApplier）
            self.assertIn("【点名推进义务】", r["title"])
            self.assertIn("本档间隔", r["title"])
            self.assertIn("本档间隔", r["next"])
            meta = teamlib.parse_meta(r["meta"])
            epochs = [h["epoch"] for h in self.det[r["owner"]]]
            self.assertEqual(
                meta["wholeskip_hits"],
                ",".join(str(e) for e in epochs))
            self.assertEqual(int(meta["wholeskip_count"]),
                             len(epochs))
            self.assertEqual(int(meta["wholeskip_last"]),
                             epochs[-1])
            # 自动落行 created_at 与 team add 同口径（静默起算
            # 不早于行存在时刻，with_origin_meta 单点）
            self.assertEqual(meta["created_at"], str(NOW))
            self.assertNotIn("戳档位", r["next"])
        self.assertNotEqual(rows["bai0"]["id"], rows["bai7"]["id"])
        # 未 done 不重落
        acts2 = wholeskip.apply_rows(self.board, teamlib.load_board_dir(self.arch),
                                     self.det, NOW + 1800)
        self.assertEqual([a["action"] for a in acts2],
                         ["exists", "exists"])
        self.assertEqual(len(self.rows()), 2)

    def archive_done(self, member="bai7"):
        """落行后 done 并移入 archive（生产归档形态）。"""
        wholeskip.apply_rows(self.board, teamlib.load_board_dir(self.arch), self.det, NOW)
        row = [r for r in self.rows()
               if r["owner"] == member][0]
        row["state"] = "done"
        row["updated"] = NOW + 3600
        write_row(self.arch, row)
        os.remove(os.path.join(self.board, f"{row['id']}.tsv"))
        return row

    def test_done_archived_same_hits_suppressed(self):
        # 事故形态（by940528-sudo/muse-ops#560）：done 行归档
        # 移出 board 后，同段再检出不得重落
        row = self.archive_done()
        det = {"bai7": self.det["bai7"]}
        for i in range(3):
            acts = wholeskip.apply_rows(
                self.board, teamlib.load_board_dir(self.arch), det, NOW + 7200 + i * 900)
            self.assertEqual([a["action"] for a in acts],
                             ["suppressed"])
            self.assertEqual(acts[0]["unverified"], 0)
            self.assertEqual(acts[0]["last_verified_row_id"],
                             row["id"])
        self.assertEqual(
            [r for r in self.rows() if r["owner"] == "bai7"], [])

    def test_done_in_board_same_hits_suppressed(self):
        wholeskip.apply_rows(self.board, teamlib.load_board_dir(self.arch), self.det, NOW)
        for r in self.rows():
            r["state"] = "done"
            r["updated"] = NOW + 3600
            write_row(self.board, r)
        acts = wholeskip.apply_rows(self.board, teamlib.load_board_dir(self.arch),
                                    self.det, NOW + 7200)
        self.assertEqual([a["action"] for a in acts],
                         ["suppressed", "suppressed"])
        self.assertEqual(len(self.rows()), 2)

    def test_new_segment_added_only_fresh(self):
        row = self.archive_done()
        old = [h["epoch"] for h in self.det["bai7"]]
        fresh = [old[-1] + 3600 * (i + 1) for i in range(3)]
        det = {"bai7": [hit(e) for e in old + fresh]}
        acts = wholeskip.apply_rows(self.board, teamlib.load_board_dir(self.arch), det,
                                    NOW + 4 * 3600)
        self.assertEqual([a["action"] for a in acts], ["added"])
        self.assertEqual(acts[0]["count"], 3)
        self.assertEqual(acts[0]["detected"], 6)
        self.assertEqual(acts[0]["last_verified_row_id"],
                         row["id"])
        new = [r for r in self.rows() if r["owner"] == "bai7"][0]
        meta = teamlib.parse_meta(new["meta"])
        self.assertEqual(meta["wholeskip_hits"],
                         ",".join(str(e) for e in fresh))
        self.assertEqual(int(meta["wholeskip_prev_row"]),
                         row["id"])
        self.assertIn(f"上次核销板行 {row['id']}", new["title"])
        self.assertIn("整跳 3 次", new["title"])

    def test_fresh_below_threshold_suppressed(self):
        self.archive_done()
        old = [h["epoch"] for h in self.det["bai7"]]
        det = {"bai7": [hit(e) for e in
                        old + [old[-1] + 3600, old[-1] + 7200]]}
        acts = wholeskip.apply_rows(self.board, teamlib.load_board_dir(self.arch), det,
                                    NOW + 3 * 3600)
        self.assertEqual([a["action"] for a in acts],
                         ["suppressed"])
        self.assertEqual(acts[0]["unverified"], 2)
        self.assertEqual(
            [r for r in self.rows() if r["owner"] == "bai7"], [])

    def test_no_time_cooldown_for_new_segment(self):
        # done 刚发生（旧口径 24h 冷却内）但新段已达阈值：
        # 身份去重不误抑制真新缺口
        row = self.archive_done()
        fresh = [NOW + 3600 * (i + 1) for i in range(3)]
        acts = wholeskip.apply_rows(
            self.board, teamlib.load_board_dir(self.arch),
            {"bai7": [hit(e) for e in fresh]}, NOW + 4 * 3600)
        self.assertEqual([a["action"] for a in acts], ["added"])
        self.assertEqual(acts[0]["last_verified_row_id"],
                         row["id"])

    def test_legacy_anchor_replays_bai9_night(self):
        # 回放 2026-12-18 夜 bai9：存量行只有 last＋count，
        # 同段后续六行应全被抑制（by940528-sudo/muse-ops#560）
        last = 1797524015
        epochs = [last - 3600, last - 1800, last]
        write_row(self.arch, done_row(4013, "bai9", epochs,
                                      last + 1017, legacy=True))
        det = {"bai9": [hit(e) for e in epochs]}
        for i in range(6):
            acts = wholeskip.apply_rows(
                self.board, teamlib.load_board_dir(self.arch), det,
                last + 3600 * (i + 1))
            self.assertEqual([a["action"] for a in acts],
                             ["suppressed"])
            self.assertEqual(acts[0]["last_verified_row_id"],
                             4013)
        self.assertEqual(self.rows(), [])
        # 锚后真新段达阈值才落，且只报新段
        fresh = [last + 3600 * (i + 1) for i in range(3)]
        acts = wholeskip.apply_rows(
            self.board, teamlib.load_board_dir(self.arch),
            {"bai9": [hit(e) for e in epochs + fresh]},
            last + 4 * 3600)
        self.assertEqual([a["action"] for a in acts], ["added"])
        meta = teamlib.parse_meta(self.rows()[0]["meta"])
        self.assertEqual(meta["wholeskip_hits"],
                         ",".join(str(e) for e in fresh))
        self.assertEqual(int(meta["wholeskip_prev_row"]), 4013)

    def test_cancelled_done_row_not_verified(self):
        epochs = [h["epoch"] for h in self.det["bai7"]]
        write_row(self.arch, done_row(900, "bai7", epochs,
                                      NOW + 3600, cancelled=True))
        acts = wholeskip.apply_rows(
            self.board, teamlib.load_board_dir(self.arch), {"bai7": self.det["bai7"]},
            NOW + 7200)
        self.assertEqual([a["action"] for a in acts], ["added"])

    def test_archive_scan_bounded_by_window(self):
        cutoff = NOW - wholeskip.WINDOW_SEC - 3600
        for rid, updated in ((50, NOW), (49, cutoff - 10),
                             (48, cutoff - 20)):
            row = done_row(rid, "bai7", [NOW - 3600], updated)
            row["src"] = "other"
            write_row(self.arch, row)
        got = wholeskip._recent_archive_rows(teamlib.load_board_dir(self.arch), cutoff)
        # 读到 updated≤cutoff 的 49 即停，48 不再读
        self.assertEqual([r["id"] for r in got], [50, 49])


class SummarizeTest(unittest.TestCase):
    def test_verified_group_counts_unverified_only(self):
        # 板行 5290 裁定/5293：已核销组摘要未核销=0 并分列，
        # 不再以窗内总计数报头条；新段未核销达阈值照常计数
        epochs = [NOW - 7200, NOW - 3600, NOW]
        arch = [done_row(4787, "bai3", epochs, NOW + 600)]
        det = {"bai3": [hit(e) for e in epochs]}
        ws = wholeskip.summarize(det, board_rows=[],
                                 archive_rows=arch, now=NOW + 900)
        v = ws["members"]["bai3"]
        self.assertEqual((v["count_24h"], v["detected_24h"],
                          v["verified_24h"]), (0, 3, 3))
        self.assertEqual(v["last_verified_row_id"], 4787)
        fresh = [NOW + 3600 * (i + 1) for i in range(3)]
        det2 = {"bai3": [hit(e) for e in epochs + fresh]}
        v2 = wholeskip.summarize(
            det2, board_rows=[], archive_rows=arch,
            now=NOW + 4 * 3600)["members"]["bai3"]
        self.assertEqual((v2["count_24h"], v2["verified_24h"]),
                         (3, 3))
        self.assertEqual(v2["last_epoch"], fresh[-1])

    def test_summarize_without_board_legacy_counts_all(self):
        det = {"bai7": [hit(NOW - 3600 * i) for i in range(3)]}
        v = wholeskip.summarize(det)["members"]["bai7"]
        self.assertEqual((v["count_24h"], v["verified_24h"]),
                         (3, 0))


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
