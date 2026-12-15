#!/usr/bin/env python3
"""metrics_phase0 单测（ops#261 Phase 0）：核心纯函数——分位规则、
blocked 区间重建与分层、空轮判据、quota 跌幅下限、转达闭集
正则、排队延迟、src 配对解析。
用法：python3 clerk/tests/metrics_phase0_test.py [-v]"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))
import metrics_phase0 as mp  # noqa: E402


def row(owner="bai1", state="ready", blocked_by=(), **kw):
    r = {"id": 7, "owner": owner, "state": state,
         "blocked_by": list(blocked_by), "lease_until": 0, "gen": 1,
         "ref": "ops#1", "title": "活", "updated": 0, "kind": "",
         "src": "", "due": 0, "holder": "", "meta": ""}
    r.update(kw)
    return r


def ver(epoch, r, path="board/7.tsv", migration=False):
    return {"epoch": epoch, "row": r, "path": path,
            "migration": migration, "sha": "x", "subject": ""}


class SummarizeTest(unittest.TestCase):
    def test_nearest_rank(self):
        vals = list(range(1, 101))
        self.assertEqual(mp.pct_rank(vals, 50), 50)
        self.assertEqual(mp.pct_rank(vals, 95), 95)
        self.assertEqual(mp.pct_rank([10], 95), 10)
        self.assertIsNone(mp.pct_rank([], 50))

    def test_small_n_rules(self):
        s = mp.summarize([3, 1, 2])
        self.assertEqual(s["n"], 3)
        self.assertIsNone(s["p50"])
        self.assertEqual(s["raw_values"], [1, 2, 3])
        s = mp.summarize(list(range(10)))
        self.assertEqual(s["p50"], 4)
        self.assertIsNone(s["p95"])  # n<20 不报 P95
        self.assertEqual(s["max"], 9)
        s = mp.summarize(list(range(20)))
        self.assertEqual(s["p95"], 18)
        s = mp.summarize([])
        self.assertEqual(s["n"], 0)
        self.assertIsNone(s["p50"])


class BlockedIntervalsTest(unittest.TestCase):
    def test_reconstruct_and_reblock(self):
        vs = [ver(0, row()),
              ver(100, row(blocked_by=[9])),
              ver(100 + 3600, row()),               # 堵 60min 清零
              ver(5000, row(blocked_by=["bai0"])),  # 再堵为新一次
              ver(5000 + 600, row(state="done",
                                  blocked_by=["bai0"]))]
        ivs = mp.blocked_intervals(vs, until=10000, window_start=0,
                                   blocker_state=lambda b, e: "open")
        self.assertEqual(len(ivs), 2)
        self.assertEqual(ivs[0]["observed_sec"], 3600)
        self.assertEqual(ivs[0]["stratum"], "dependency")
        self.assertFalse(ivs[0]["censored"])
        self.assertEqual(ivs[1]["observed_sec"], 600)
        self.assertEqual(ivs[1]["stratum"], "gate")  # 自由文本

    def test_stale_and_censored(self):
        vs = [ver(0, row(blocked_by=[9]), migration=True)]
        ivs = mp.blocked_intervals(
            vs, until=7200, window_start=0,
            blocker_state=lambda b, e: "done")
        self.assertEqual(len(ivs), 1)
        self.assertTrue(ivs[0]["left_censored"])
        self.assertTrue(ivs[0]["right_censored"])
        self.assertEqual(ivs[0]["stratum"], "stale")
        self.assertEqual(ivs[0]["observed_sec"], 7200)

    def test_archive_ends_interval(self):
        vs = [ver(0, row(blocked_by=[9])),
              ver(1800, row(state="done", blocked_by=[9]),
                  path="board-archive/7.tsv")]
        ivs = mp.blocked_intervals(vs, until=9999, window_start=0,
                                   blocker_state=lambda b, e: "open")
        self.assertEqual(ivs[0]["end"], 1800)
        self.assertFalse(ivs[0]["right_censored"])


class EmptyRoundTest(unittest.TestCase):
    def test_state_criterion(self):
        rows = [row(owner="pool"), row(owner="bai2", state="doing")]
        empty, pool_n = mp.is_empty_round(rows, "bai1")
        self.assertTrue(empty)
        self.assertEqual(pool_n, 1)  # 池非空空轮分层依据
        rows.append(row(owner="bai1", blocked_by=[9]))
        empty, _ = mp.is_empty_round(rows, "bai1")
        self.assertTrue(empty)  # ready 但被堵不算名下义务
        rows.append(row(owner="bai1", state="doing"))
        empty, _ = mp.is_empty_round(rows, "bai1")
        self.assertFalse(empty)


class QuotaDropsTest(unittest.TestCase):
    def test_lower_bound(self):
        samples = [(0, 5000), (60, 4900), (120, 4950),  # 回升=重置
                   (180, 4800), (240, None), (300, 4800)]
        total, events, rises = mp.quota_drops(samples)
        self.assertEqual(total, 100 + 150)
        self.assertEqual(len(events), 2)
        self.assertEqual(rises, 1)


class RelayTest(unittest.TestCase):
    def test_closed_set(self):
        self.assertEqual(mp.relay_match("请 bai0 转达用户"), "请 bai0 转达")
        self.assertEqual(mp.relay_match("decider: user 待裁"),
                         "decider: user")
        self.assertIsNone(mp.relay_match("用户亲示：照此办"))
        self.assertIsNone(mp.relay_match("等 bai0 裁定"))


class QueueDelayTest(unittest.TestCase):
    def test_delay_uses_prev_interval(self):
        stamps = [{"epoch": 0, "round_gap": None,
                   "next_interval_min": 15},
                  {"epoch": 1500, "round_gap": 1500,
                   "next_interval_min": 45},
                  {"epoch": 1500 + 2700, "round_gap": 2700,
                   "next_interval_min": None}]
        out = mp.queue_delays(stamps)
        self.assertEqual(out[0]["delay_sec"], 1500 - 900)
        self.assertEqual(out[1]["delay_sec"], 2700 - 2700)
        # 新戳无字段：按身份常量（bai7 恒 15），不再剔除覆盖
        stamps[0]["next_interval_min"] = None
        out2 = mp.queue_delays(stamps, member="bai7")
        self.assertEqual(out2[0]["prev_interval_min"], 15)
        self.assertEqual(out2[0]["delay_sec"], 1500 - 900)
        # bai0 新戳按恒 45
        out0 = mp.queue_delays(stamps, member="bai0")
        self.assertEqual(out0[0]["prev_interval_min"], 45)

    def test_whole_skip_split_by_member(self):
        # 板行 3294 构造样本：bai7 15min 档整 45min 两次（整跳）
        # + 不规则 26min 一次；bai9 不规则头条一次。头条口径
        # 不变，整跳仍计头条。
        def seq(gaps, interval=15):
            epochs, e = [0], 0
            for g in gaps:
                e += g * 60
                epochs.append(e)
            return [{"epoch": ep,
                     "round_gap": (gaps[i - 1] * 60 if i else None),
                     "next_interval_min": interval}
                    for i, ep in enumerate(epochs)]
        records = []
        for member, gaps in (("bai7", [45, 45, 26, 15]),
                             ("bai9", [26, 15])):
            for rec in mp.queue_delays(seq(gaps)):
                rec["member"] = member
                records.append(rec)
        split = mp.queue_split(records)
        self.assertEqual(split["headline_whole_skip_count"], 2)
        self.assertEqual(split["headline_irregular_count"], 2)
        self.assertEqual(split["whole_skip_share_of_headline"], 0.5)
        self.assertEqual(split["by_member"]["bai7"], {
            "covered_rounds": 4, "headline_count": 3,
            "whole_skip_count": 2, "irregular_count": 1,
            "whole_skip_share_of_headline": 2 / 3})
        self.assertEqual(
            split["by_member"]["bai9"]["whole_skip_count"], 0)


class ParseSrcTest(unittest.TestCase):
    def test_patterns(self):
        self.assertEqual(mp.parse_src("xrepo-pr-muse-ops-12", ""),
                         ("pr_opened", "muse-ops", 12))
        self.assertEqual(mp.parse_src("pr-21", "pings#21"),
                         ("pr_opened", "muse-pings", 21))
        self.assertEqual(mp.parse_src("ops-issue-norow-33", ""),
                         ("issue_opened", "muse-ops", 33))
        self.assertEqual(
            mp.parse_src("comment-escalation:ops#9:7650000001", ""),
            ("comment", "muse-ops", 7650000001))
        self.assertIsNone(mp.parse_src("clerk-silence-bai1", ""))
        self.assertIsNone(mp.parse_src("", "ops#1"))
        self.assertIsNone(mp.parse_src(
            "needs-human:cross-ref:pings#50:71b30fc799f2", ""))

    def test_new_src_types_3084(self):
        # comment-escalation 不限 ops 仓（clerk 按 thread ref 生成）
        self.assertEqual(
            mp.parse_src("comment-escalation:pings#88:7650000002", ""),
            ("comment", "muse-pings", 7650000002))
        self.assertEqual(
            mp.parse_src("comment-escalation:trpg#9:7650000003", ""),
            ("comment", "muse-trpg", 7650000003))
        # 旧仓名别名 TRPG-muse 与注册表外硬编码漏登的 muse-math
        self.assertEqual(mp.parse_src("xrepo-pr-TRPG-muse-45", ""),
                         ("pr_opened", "muse-trpg", 45))
        self.assertEqual(mp.parse_src("xrepo-pr-muse-math-7", ""),
                         ("pr_opened", "muse-math", 7))
        self.assertEqual(
            mp.parse_src("xrepo-verdict-TRPG-muse-45-c7650000004", ""),
            ("comment", "muse-trpg", 7650000004))
        self.assertIn("muse-math", mp.KNOWN_REPOS)

    def test_derive_review_unpairable_3084(self):
        # derive-review-* 明示不可配对：parse_src 不配，
        # src_unpairable 给型名与理由供覆盖披露
        for src in ("derive-review-pings-122", "derive-review-ops-9",
                    "derive-review-trpg-45", "derive-review-math-7"):
            self.assertIsNone(mp.parse_src(src, "pings#122"))
            unp = mp.src_unpairable(src)
            self.assertIsNotNone(unp)
            self.assertEqual(unp[0], "derive-review-*")
            self.assertIn("认领", unp[1])
        self.assertEqual(
            mp.src_pattern_key("clerk-ci-muse-pings-123-abc123def456"),
            "clerk-ci-muse-pings-#-#")
        self.assertIsNone(mp.src_unpairable("pr-21"))
        self.assertIsNone(mp.src_unpairable(""))


class FlatVersionsTest(unittest.TestCase):
    def test_same_epoch_same_row_3084(self):
        # 同行同 epoch 多版本：旧 sorted 元组第三元 dict 比较
        # TypeError 崩溃（2026-12-14 验收实跑）；同键保原序
        v1 = ver(100, row(state="ready"))
        v2 = ver(100, row(state="doing"))
        v3 = ver(100, row(state="done"))
        versions = {7: [v1, v2, v3],
                    3: [ver(100, row())],
                    9: [ver(50, row()), ver(200, row())]}
        flat = mp.flat_versions_sorted(versions, until=150)
        self.assertEqual([(e, r) for e, r, _v in flat],
                         [(50, 9), (100, 3), (100, 7), (100, 7),
                          (100, 7)])
        self.assertEqual([v["row"]["state"] for _e, r, v in flat
                          if r == 7],
                         ["ready", "doing", "done"])


class GhParseTest(unittest.TestCase):
    """_gh 双接口兼容：api-get 信封优先，unknown command/非信封
    回退 get 裸 JSON（PR #70 返工，bai2 verdict 7654445177）。"""

    def test_envelope(self):
        st, data = mp._parse_gh_envelope(
            '{"status": 200, "body": [{"number": 1}]}')
        self.assertEqual(st, 200)
        self.assertEqual(data, [{"number": 1}])
        st, data = mp._parse_gh_envelope(
            '{"status": 403, "body": {"message": "rate limit"}}')
        self.assertEqual(st, 403)
        self.assertEqual(data["message"], "rate limit")
        # body 为 JSON 字符串时再解一层
        st, data = mp._parse_gh_envelope(
            '{"status": 200, "body": "{\\"a\\": 1}"}')
        self.assertEqual((st, data), (200, {"a": 1}))

    def test_non_envelope(self):
        self.assertIsNone(mp._parse_gh_envelope('[{"number": 1}]'))
        self.assertIsNone(mp._parse_gh_envelope("unknown command"))
        self.assertIsNone(mp._parse_gh_envelope(""))
        self.assertIsNone(mp._parse_gh_envelope(
            '{"status": "x", "body": null}'))

    def test_bare(self):
        st, data = mp._parse_gh_bare('[{"number": 2}]', "HTTP 200\n")
        self.assertEqual((st, data), (200, [{"number": 2}]))
        st, data = mp._parse_gh_bare("", "HTTP 404\n")
        self.assertEqual((st, data), (404, None))

    def test_gh_fallback_and_envelope(self):
        from unittest import mock

        def fake_run_factory(outputs):
            calls = []

            def fake_run(argv, **kw):
                calls.append(argv[2])
                out, err = outputs[argv[2]]
                return mock.Mock(stdout=out, stderr=err,
                                 returncode=0)
            return calls, fake_run

        # api-get 不存在（unknown command）→ 回退 get
        calls, fake = fake_run_factory({
            "api-get": ("", "unknown command: api-get"),
            "get": ('{"ok": true}', "HTTP 200\n")})
        with mock.patch.object(mp.subprocess, "run", fake), \
                mock.patch("time.sleep", lambda s: None):
            self.assertEqual(mp._gh("gh.py", "/rate_limit"),
                             (200, {"ok": True}))
        self.assertEqual(calls, ["api-get", "get"])
        # api-get 信封命中 → 不回退
        calls, fake = fake_run_factory({
            "api-get": ('{"status": 200, "body": {"ok": 1}}', ""),
            "get": ("", "unknown command: get")})
        with mock.patch.object(mp.subprocess, "run", fake), \
                mock.patch("time.sleep", lambda s: None):
            self.assertEqual(mp._gh("gh.py", "/rate_limit"),
                             (200, {"ok": 1}))
        self.assertEqual(calls, ["api-get"])


if __name__ == "__main__":
    unittest.main()
