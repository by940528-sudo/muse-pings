#!/usr/bin/env python3
"""板行 3270 team 写路 REST 降耗单测（by940528-sudo/muse-ops#310）。

覆盖五处可证重复的消除，行为口径不变：
1. 非 next 命令 begin 不读 BRIEF（GET contents@muse-ops）；next 照读。
2. rate_limit_remaining 复用本进程响应头 remaining，不打 /rate_limit。
3. store.write_file 带 known_sha 跳过 GET sha；冲突重试回退 GET。
4. 回收派单保护期内不回收（分支事实走快照 dict，零逐行 REST，ops#655）。
5. fetch_ref_status 同进程 60 秒同 ref 复用。
6. doorbell 本地现算缓存：同 member/同 world 生成时刻/10 分钟内
   复用（doorbell 与 team next 同轮不重复全仓现算），过期重算。
IO 全注入假件，不碰网络/git/真实戳。
"""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
import doorbell  # noqa: E402
import inbox  # noqa: E402 收件箱判读面（ops#614 下沉）
import store  # noqa: E402
import teamlib  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod_3270", os.path.join(ROOT, "team"))
spec = importlib.util.spec_from_loader("team_mod_3270", _loader)
team = importlib.util.module_from_spec(spec)
spec.loader.exec_module(team)

T = 1797280000


class BeginBriefTest(unittest.TestCase):
    """板行 2705：begin 不写戳、不读 BRIEF，额度读门铃心跳上一戳；
    离线窗口 prev_epoch = 戳 epoch - round_gap。"""

    def setUp(self):
        self.orig = (team.read_state, team.brief_info,
                     dict(team.BEGIN_INFO))
        self.brief_calls = []
        team.read_state = lambda: ([], {"bai8": T}, {},
                                   {"bai8": {"used_pct": "10",
                                             "quota_rem": "4000",
                                             "reset_at": "x",
                                             "brief_ver": "60",
                                             "round_gap": "900"}})
        team.brief_info = lambda: (self.brief_calls.append(1),
                                   ("61", ["s"], [], [], [61]))[1]
        team.BEGIN_INFO.clear()

    def tearDown(self):
        (team.read_state, team.brief_info) = self.orig[:2]
        team.BEGIN_INFO.clear()
        team.BEGIN_INFO.update(self.orig[2])

    def test_begin_skips_brief_and_stamp_write(self):
        team.begin("bai8")
        self.assertEqual(self.brief_calls, [])
        self.assertEqual(team.BEGIN_INFO["report"]["used_pct"], "10")
        self.assertEqual(team.BEGIN_INFO["prev_epoch"], T - 900)
        self.assertFalse(hasattr(team, "save_stamp"))
        self.assertFalse(hasattr(team, "fresh_stamp_report"))


class RateLimitHeaderTest(unittest.TestCase):
    def test_reuses_snapshot_remaining(self):
        orig_snap = team.transport.last_response_remaining
        orig_root = team.transport.call_root
        calls = []
        team.transport.last_response_remaining = lambda: 4321
        team.transport.call_root = lambda m, p: calls.append(p)
        try:
            self.assertEqual(team.rate_limit_remaining(), "4321")
            self.assertEqual(calls, [])
        finally:
            team.transport.last_response_remaining = orig_snap
            team.transport.call_root = orig_root

    def test_no_rate_limit_fallback_zero_rest_read(self):
        # ops#651：无响应头不打 /rate_limit，返回 None（未核实）。
        orig_snap = team.transport.last_response_remaining
        orig_root = team.transport.call_root
        calls = []
        team.transport.last_response_remaining = lambda: None
        team.transport.call_root = lambda m, p: calls.append(p)
        try:
            self.assertIsNone(team.rate_limit_remaining())
            self.assertEqual(calls, [])
        finally:
            team.transport.last_response_remaining = orig_snap
            team.transport.call_root = orig_root


class WriteFileKnownShaTest(unittest.TestCase):
    """store.write_file（ops#647 收敛）：known_sha 首轮跳过 GET，
    冲突重试轮回退 GET 现行 sha。"""

    def setUp(self):
        self.gets = []
        self.puts = []
        outer = self

        class Backend:
            def get_contents(self, repo, path, branch=None):
                outer.gets.append(path)
                return 200, "x", "fresh-sha"

            def put_contents(self, repo, path, content, msg, sha=None,
                             branch=None):
                outer.puts.append(sha)
                return outer.seq.pop(0)

        self.backend = Backend()
        self.seq = [(200, {})]

    def _write(self, known_sha):
        store.Store(self.backend,
                    sleep=lambda attempt: None).write_file(
            "stamps/bai8.txt", "x", "m", branch="stamps",
            known_sha=known_sha, on_retry=lambda *a: None)

    def test_known_sha_skips_get(self):
        self._write("known-sha")
        self.assertEqual(self.gets, [])
        self.assertEqual(self.puts, ["known-sha"])

    def test_conflict_retry_falls_back_to_get(self):
        self.seq = [(409, {"message": "conflict"}), (200, {})]
        self._write("stale-sha")
        self.assertEqual(self.puts, ["stale-sha", "fresh-sha"])
        self.assertEqual(len(self.gets), 1)


class ReapDispatchedSkipBranchTest(unittest.TestCase):
    """回收只在 Actions（ops#655）：分支事实是快照 dict 查表，
    不再逐行查分支 REST；派单保护期内零动作。"""

    def _row(self, dispatched_at):
        return {"id": 9, "owner": "bai4", "state": "doing",
                "blocked_by": [], "lease_until": T - 600, "gen": 2,
                "ref": "pings#1", "title": "x", "updated": T - 3600,
                "kind": "", "src": "", "due": "", "holder": "",
                "branch": "work/bai4/x",
                "meta": teamlib.fmt_meta(
                    {"dispatched": str(dispatched_at)})}

    def test_protected_row_not_recycled(self):
        from reconciler.hygiene import reconcile_reap
        r = self._row(T - 3600)  # 派单 1 小时 < 6 小时保护期
        acts = reconcile_reap(
            [r], T, stamps={"bai4": T},
            branch_pushed={"work/bai4/x": T - 7200})
        self.assertEqual(acts, [])

    def test_unprotected_row_recycled_from_snapshot(self):
        from reconciler.hygiene import reconcile_reap
        r = self._row(T - 7 * 3600)  # 保护期已过，分支头陈旧
        acts = reconcile_reap(
            [r], T, stamps={"bai4": T},
            branch_pushed={"work/bai4/x": T - 7200})
        self.assertEqual([a["kind"] for a in acts],
                         ["stale-lease-return"])


class RefStatusCacheTest(unittest.TestCase):
    def test_same_ref_reused_within_60s(self):
        orig = team.localfacts.api
        calls = []

        def fake_api(method, repo, path):
            calls.append(path)
            return 200, {"state": "open", "title": "t", "body": "b"}

        team.localfacts.api = fake_api
        team._REF_STATUS_CACHE.clear()
        try:
            a = team.fetch_ref_status("ops#310")
            b = team.fetch_ref_status("ops#310")
            self.assertEqual(a, b)
            self.assertEqual(len(calls), 1)
        finally:
            team.localfacts.api = orig
            team._REF_STATUS_CACHE.clear()


class DeriveCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.orig_read = inbox.read_branch_file
        self.orig_derive = inbox.local_derive
        self.generated = T - 3600
        inbox.read_branch_file = (
            lambda root, branch, path: json.dumps(
                {"generated_at": self.generated})
            if path == "world.json" else None)
        self.calls = []

        def fake_derive(root, member, prev_world, now, transport=None):
            self.calls.append(now)
            return ([{"id": "m1"}], [{"id": "p1"}], [], [])

        inbox.local_derive = fake_derive

    def tearDown(self):
        inbox.read_branch_file = self.orig_read
        inbox.local_derive = self.orig_derive
        self.tmp.cleanup()

    def test_second_call_same_round_reuses_cache(self):
        r1 = inbox.world_inbox_full(self.tmp.name, "bai8", T)
        r2 = inbox.world_inbox_full(self.tmp.name, "bai8", T + 120)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(r1["mine"], r2["mine"])
        self.assertEqual(r2["source"], "local-derive")

    def test_expired_cache_rederives(self):
        inbox.world_inbox_full(self.tmp.name, "bai8", T)
        inbox.world_inbox_full(
            self.tmp.name, "bai8", T + inbox.DERIVE_CACHE_SEC + 1)
        self.assertEqual(len(self.calls), 2)

    def test_malformed_cache_shape_rederives(self):
        # 合法 JSON 但非 dict / 字段非 list 的坏档：走现算不冒泡
        for bad in ("[1, 2]",
                    json.dumps({"member": "bai8",
                                "generated_at": self.generated,
                                "at": T, "mine": "x", "pool": [],
                                "suspended": [], "degraded": []})):
            with open(inbox._derive_cache_path(self.tmp.name, "bai8"),
                      "w", encoding="utf-8") as f:
                f.write(bad)
            r = inbox.world_inbox_full(self.tmp.name, "bai8", T)
            self.assertEqual(r["mine"], [{"id": "m1"}])
        self.assertEqual(len(self.calls), 2)

    def test_new_world_generation_rederives(self):
        inbox.world_inbox_full(self.tmp.name, "bai8", T)
        self.generated = T - 1800  # world 已推进（仍过期）
        inbox.world_inbox_full(self.tmp.name, "bai8", T + 60)
        self.assertEqual(len(self.calls), 2)


if __name__ == "__main__":
    unittest.main()
