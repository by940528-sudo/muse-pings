"""ledger.py 测试：python3 tests/test_ledger.py 直接跑，零第三方依赖。"""

import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ledger
from ledger import Board, ClaimDenied, GenConflict, LedgerError

T0 = 1_700_000_000


class FakePush:
    def __init__(self):
        self.calls = []

    def __call__(self, paths, message, expects=None):
        self.calls.append((list(paths), message, expects))


def fresh_board(push=None):
    d = tempfile.mkdtemp(prefix="board-")
    return Board(os.path.join(d, "board"), push=push), d


class RoundTripTest(unittest.TestCase):
    def test_serialize_parse_inverse(self):
        row = {
            "id": 42, "title": "做 一 件事", "kind": "review",
            "owner": "bai3", "state": "doing", "blocked_by": [7],
            "lease_until": T0 + 3600, "gen": 5, "ref": "ops#123",
            "excluded": "bai12,bai15", "next": "等复审",
            "created": T0, "updated": T0 + 10,
        }
        self.assertEqual(ledger.parse_row(ledger.serialize_row(row)), row)

    def test_empty_optionals(self):
        row = {
            "id": 1, "title": "x", "kind": "work", "owner": "pool",
            "state": "ready", "blocked_by": [], "lease_until": None,
            "gen": 1, "ref": "", "excluded": "",
            "next": "", "created": T0, "updated": T0,
        }
        line = ledger.serialize_row(row)
        self.assertEqual(len(line.rstrip("\n").split("\t")),
                         len(ledger.FIELDS))
        self.assertEqual(ledger.parse_row(line), row)

    def test_parse_rejects_bad_rows(self):
        with self.assertRaises(LedgerError):
            ledger.parse_row("1\tonly-two\n")
        bad_kind = "\t".join(["1", "t", "bogus", "pool", "ready", "", "",
                              "1", "", "", "", "", "1", "1"]) + "\n"
        with self.assertRaises(LedgerError):
            ledger.parse_row(bad_kind)

    def test_text_sanitized_on_write(self):
        b, _ = fresh_board()
        row = b.add("带\t制表符\n和换行", now=T0)
        self.assertNotIn("\t", row["title"].replace("\t", ""))
        self.assertEqual(row["title"], "带 制表符 和换行")
        b2 = Board(b.dir)
        self.assertEqual(b2.get(row["id"])["title"], "带 制表符 和换行")


class AddTest(unittest.TestCase):
    def test_add_pool_row_defaults(self):
        b, _ = fresh_board()
        row = b.add("池行", now=T0)
        self.assertEqual((row["state"], row["owner"], row["gen"]),
                         ("ready", "pool", 1))
        self.assertEqual((row["created"], row["updated"]), (T0, T0))
        self.assertTrue(os.path.exists(b.path_of(row["id"])))

    def test_add_ids_increment_and_named_owner(self):
        b, _ = fresh_board()
        a = b.add("一", now=T0)
        c = b.add("二", owner="bai7", kind="decide", now=T0)
        self.assertEqual(c["id"], a["id"] + 1)
        self.assertEqual(c["owner"], "bai7")

    def test_add_rejects(self):
        b, _ = fresh_board()
        with self.assertRaises(LedgerError):
            b.add("x", kind="bogus", now=T0)
        with self.assertRaises(LedgerError):
            b.add("   ", now=T0)
        with self.assertRaises(LedgerError):
            b.add("x", blocked_by=999, now=T0)

    def test_add_pushes_via_injected_channel(self):
        push = FakePush()
        b, _ = fresh_board(push=push)
        row = b.add("推送", now=T0)
        self.assertEqual(len(push.calls), 1)
        self.assertEqual(push.calls[0][0], [b.path_of(row["id"])])
        # 新行远端 CAS：同号已存在即拒（add 撞号防护）
        self.assertEqual(push.calls[0][2],
                         {b.path_of(row["id"]): "none"})

    def test_push_failure_rolls_back_local(self):
        def boom(paths, message, expects=None):
            raise RuntimeError("远端 CAS 拒绝（假）")
        b, _ = fresh_board(push=boom)
        with self.assertRaises(RuntimeError):
            b.add("落不了的行", now=T0)
        self.assertEqual(b.rows, {})
        self.assertFalse(os.path.exists(b.path_of(1)))


class ClaimTest(unittest.TestCase):
    def setUp(self):
        self.b, _ = fresh_board()
        self.row = self.b.add("活", now=T0)

    def test_claim_pool_row(self):
        r = self.b.claim(self.row["id"], "bai3", now=T0)
        self.assertEqual((r["state"], r["owner"]), ("doing", "bai3"))
        self.assertEqual(r["lease_until"], T0 + ledger.LEASE_SEC)
        self.assertEqual(r["gen"], 2)

    def test_claim_blocked_refused_until_blocker_done(self):
        b = self.b
        blocker = b.add("前置", now=T0)
        row = b.add("后继", blocked_by=blocker["id"], now=T0)
        with self.assertRaises(ClaimDenied):
            b.claim(row["id"], "bai3", now=T0)
        b.claim(blocker["id"], "bai4", now=T0)
        b.done(blocker["id"], "bai4", now=T0 + 1)
        r = b.claim(row["id"], "bai3", now=T0 + 2)
        self.assertEqual(r["state"], "doing")
        self.assertEqual(r["blocked_by"], [])  # claim 顺手清 done 指针

    def test_claim_excluded_refused(self):
        row = self.b.add("确认", excluded="bai12,bai15", now=T0)
        with self.assertRaises(ClaimDenied):
            self.b.claim(row["id"], "bai12", now=T0)
        self.assertEqual(
            self.b.claim(row["id"], "bai3", now=T0)["owner"], "bai3")

    def test_claim_quota_gate(self):
        # used 0.9 > sqrt(0.25)=0.5 -> 拒；used 0.4 <= 0.5 -> 过
        with self.assertRaises(ClaimDenied):
            self.b.claim(self.row["id"], "bai3", quota=(0.9, 0.25), now=T0)
        r = self.b.claim(self.row["id"], "bai3",
                         quota=lambda m: (0.4, 0.25), now=T0)
        self.assertEqual(r["state"], "doing")

    def test_claim_named_row_only_by_assignee(self):
        row = self.b.add("指名", owner="bai7", now=T0)
        with self.assertRaises(ClaimDenied):
            self.b.claim(row["id"], "bai3", now=T0)
        self.assertEqual(
            self.b.claim(row["id"], "bai7", now=T0)["owner"], "bai7")

    def test_claim_live_lease_refused_expired_takeover_ok(self):
        b = self.b
        b.claim(self.row["id"], "bai3", now=T0)
        with self.assertRaises(ClaimDenied):
            b.claim(self.row["id"], "bai4", now=T0 + 60)
        r = b.claim(self.row["id"], "bai4", now=T0 + ledger.LEASE_SEC + 1)
        self.assertEqual(r["owner"], "bai4")

    def test_claim_own_live_lease_renews(self):
        b = self.b
        b.claim(self.row["id"], "bai3", now=T0)
        r = b.claim(self.row["id"], "bai3", now=T0 + 60)
        self.assertEqual(r["lease_until"], T0 + 60 + ledger.LEASE_SEC)

    def test_claim_done_refused(self):
        b = self.b
        b.claim(self.row["id"], "bai3", now=T0)
        b.done(self.row["id"], "bai3", now=T0 + 1)
        with self.assertRaises(ClaimDenied):
            b.claim(self.row["id"], "bai4", now=T0 + 2)


class DoneReleaseTest(unittest.TestCase):
    def setUp(self):
        self.b, _ = fresh_board()
        self.row = self.b.add("活", now=T0)
        self.b.claim(self.row["id"], "bai3", now=T0)

    def test_done_by_owner(self):
        r = self.b.done(self.row["id"], "bai3", now=T0 + 5)
        self.assertEqual(r["state"], "done")
        self.assertIsNone(r["lease_until"])

    def test_done_rejects_non_owner_and_wrong_state(self):
        with self.assertRaises(LedgerError):
            self.b.done(self.row["id"], "bai4", now=T0)
        self.b.done(self.row["id"], "bai3", now=T0 + 1)
        with self.assertRaises(LedgerError):
            self.b.done(self.row["id"], "bai3", now=T0 + 2)

    def test_done_from_ready_rejected(self):
        row = self.b.add("未领", now=T0)
        with self.assertRaises(LedgerError):
            self.b.done(row["id"], "pool", now=T0)

    def test_release_returns_to_pool(self):
        r = self.b.release(self.row["id"], "bai3", now=T0 + 5)
        self.assertEqual((r["state"], r["owner"]), ("ready", "pool"))
        self.assertIsNone(r["lease_until"])
        r2 = self.b.claim(self.row["id"], "bai9", now=T0 + 6)
        self.assertEqual(r2["owner"], "bai9")

    def test_release_rejects_non_owner(self):
        with self.assertRaises(LedgerError):
            self.b.release(self.row["id"], "bai4", now=T0)


class GateNoteProgressTest(unittest.TestCase):
    def setUp(self):
        self.b, _ = fresh_board()
        self.a = self.b.add("甲", now=T0)
        self.c = self.b.add("乙", now=T0)

    def test_gate_set_and_clear(self):
        r = self.b.gate(self.c["id"], self.a["id"], now=T0)
        self.assertEqual(r["blocked_by"], [self.a["id"]])
        r = self.b.gate(self.c["id"], self.a["id"], now=T0)
        self.assertEqual(r["blocked_by"], [self.a["id"]])  # 重复加幂等
        with self.assertRaises(ClaimDenied):
            self.b.claim(self.c["id"], "bai3", now=T0)
        r = self.b.ungate(self.c["id"], self.a["id"], now=T0 + 1)
        self.assertEqual(r["blocked_by"], [])
        self.assertEqual(
            self.b.claim(self.c["id"], "bai3", now=T0 + 2)["state"],
            "doing")

    def test_gate_multi_blockers_all_must_resolve(self):
        d = self.b.add("丙", now=T0)
        self.b.gate(self.c["id"], self.a["id"], now=T0)
        r = self.b.gate(self.c["id"], d["id"], now=T0)
        self.assertEqual(r["blocked_by"], [self.a["id"], d["id"]])
        self.b.claim(self.a["id"], "bai3", now=T0)
        self.b.done(self.a["id"], "bai3", now=T0 + 1)
        with self.assertRaises(ClaimDenied):  # 还剩 d 未解
            self.b.claim(self.c["id"], "bai3", now=T0 + 2)
        r = self.b.ungate(self.c["id"], now=T0 + 3)  # 全清
        self.assertEqual(r["blocked_by"], [])

    def test_gate_rejects_self_missing_done(self):
        with self.assertRaises(LedgerError):
            self.b.gate(self.a["id"], self.a["id"], now=T0)
        with self.assertRaises(LedgerError):
            self.b.gate(self.a["id"], 999, now=T0)
        self.b.claim(self.a["id"], "bai3", now=T0)
        self.b.done(self.a["id"], "bai3", now=T0 + 1)
        with self.assertRaises(LedgerError):
            self.b.gate(self.c["id"], self.a["id"], now=T0 + 2)
        with self.assertRaises(LedgerError):
            self.b.ungate(self.a["id"], now=T0 + 2)

    def test_note_sets_next_and_refuses_done(self):
        r = self.b.note(self.a["id"], "先等部署", now=T0)
        self.assertEqual(r["next"], "先等部署")
        self.b.claim(self.a["id"], "bai3", now=T0)
        self.b.done(self.a["id"], "bai3", now=T0 + 1)
        with self.assertRaises(LedgerError):
            self.b.note(self.a["id"], "太晚了", now=T0 + 2)

    def test_progress_updates_updated_and_next(self):
        self.b.claim(self.a["id"], "bai3", now=T0)
        r = self.b.progress(self.a["id"], "bai3", next_text="做到一半",
                            now=T0 + 100)
        self.assertEqual((r["updated"], r["next"]), (T0 + 100, "做到一半"))
        r = self.b.progress(self.a["id"], "bai3", now=T0 + 200)
        self.assertEqual((r["updated"], r["next"]), (T0 + 200, "做到一半"))

    def test_progress_rejects_non_owner_and_ready(self):
        with self.assertRaises(LedgerError):
            self.b.progress(self.a["id"], "bai3", now=T0)
        self.b.claim(self.a["id"], "bai3", now=T0)
        with self.assertRaises(LedgerError):
            self.b.progress(self.a["id"], "bai4", now=T0 + 1)


class GenConflictTest(unittest.TestCase):
    def test_stale_writer_refused(self):
        b1, _ = fresh_board()
        row = b1.add("活", now=T0)
        b2 = Board(b1.dir)  # 另一克隆视图，同 gen 载入
        b1.note(row["id"], "先写", now=T0 + 1)   # gen 1 -> 2
        with self.assertRaises(GenConflict):
            b2.note(row["id"], "后写", now=T0 + 2)
        # 磁盘上仍是先写者的内容
        b3 = Board(b1.dir)
        self.assertEqual(b3.get(row["id"])["next"], "先写")
        self.assertEqual(b3.get(row["id"])["gen"], 2)

    def test_reload_sees_writes(self):
        b, _ = fresh_board()
        row = b.add("活", now=T0)
        b.claim(row["id"], "bai3", now=T0)
        b2 = Board(b.dir)
        got = b2.get(row["id"])
        self.assertEqual((got["state"], got["owner"], got["gen"]),
                         ("doing", "bai3", 2))



class ClaimQuotaScopeTest(unittest.TestCase):
    """额度门只拦池行新认领：指名/在办超线照常（正文口径）。"""

    def setUp(self):
        self.b, _ = fresh_board()
        self.over = (0.74, 0.23)  # used > sqrt(elapsed)

    def test_pool_row_over_quota_refused(self):
        row = self.b.add("池活", now=T0)
        with self.assertRaises(ClaimDenied):
            self.b.claim(row["id"], "bai6", quota=self.over, now=T0)

    def test_named_row_over_quota_allowed(self):
        row = self.b.add("指名活", owner="bai6", now=T0)
        r = self.b.claim(row["id"], "bai6", quota=self.over, now=T0)
        self.assertEqual((r["state"], r["owner"]), ("doing", "bai6"))

    def test_own_doing_renewal_over_quota_allowed(self):
        row = self.b.add("在办活", owner="bai6", now=T0)
        self.b.claim(row["id"], "bai6", now=T0)
        r = self.b.claim(row["id"], "bai6", quota=self.over, now=T0 + 60)
        self.assertEqual(r["state"], "doing")

class PurposeFixTest(unittest.TestCase):
    def test_progress_renews_lease(self):
        b, _ = fresh_board()
        r = b.add("长活", now=1000)
        b.claim(r["id"], "bai6", now=1000)
        b.progress(r["id"], "bai6", now=1000 + 3000)
        self.assertGreater(b.rows[r["id"]]["lease_until"], 1000 + 3600)

    def test_gate_cycle_rejected(self):
        b, _ = fresh_board()
        a = b.add("A", now=1000); c = b.add("C", now=1000)
        b.gate(a["id"], c["id"], now=1000)
        with self.assertRaises(LedgerError):
            b.gate(c["id"], a["id"], now=1000)

    def test_correct_excluded_self_rejected(self):
        b, _ = fresh_board()
        r = b.add("排除行", excluded="bai6", now=1000)
        with self.assertRaises(LedgerError):
            b.correct(r["id"], "excluded", "", actor="bai6", now=1000)
        b.correct(r["id"], "excluded", "", actor="bai7", now=1000)



class NormalizeRefTest(unittest.TestCase):
    """ref 入口规范化：全格式自动修、认不出响亮拒绝。"""

    def test_full_and_bare_normalized_at_add_and_correct(self):
        b, _ = fresh_board()
        row = b.add("活", ref="by940528-sudo/muse-ops#1075", now=T0)
        self.assertEqual(row["ref"], "ops#1075")
        row = b.correct(row["id"], "ref",
                        "TSSL-ISI/sword-world-2-5-1#233", now=T0)
        self.assertEqual(row["ref"], "tssl#233")
        self.assertEqual(ledger.normalize_ref("muse-pings#510"),
                         "pings#510")
        self.assertEqual(ledger.normalize_ref(""), "")

    def test_unknown_ref_rejected_with_guidance(self):
        b, _ = fresh_board()
        with self.assertRaises(ledger.LedgerError):
            b.add("活", ref="someone/else#1", now=T0)
        with self.assertRaises(ledger.LedgerError):
            b.add("活", ref="ops1075", now=T0)


class FailFastTest(unittest.TestCase):
    """悬空阻断/隔离警告/幂等不涨 gen/progress 自动 now/额度未知。"""

    def test_dangling_blocker_blocks_claim_until_ungate(self):
        b, _ = fresh_board()
        row = b.add("后继", now=T0)
        # 手工塞悬空指针（模拟目标行被删/隔离后的板面）
        row["blocked_by"] = [999]
        with open(b.path_of(row["id"]), "w", encoding="utf-8") as f:
            f.write(ledger.serialize_row(row))
        b2 = Board(b.dir)
        self.assertEqual(b2.unresolved_blockers(b2.get(row["id"])), [999])
        with self.assertRaises(ClaimDenied):
            b2.claim(row["id"], "bai3", now=T0)
        b2.ungate(row["id"], 999, now=T0)  # 摘掉坏指针即解
        self.assertEqual(b2.claim(row["id"], "bai3", now=T0)["state"],
                         "doing")

    def test_load_isolates_unknown_mismatch_and_bad_files(self):
        b, _ = fresh_board()
        good = b.add("好行", now=T0)
        def put(name, text):
            with open(os.path.join(b.dir, name), "w",
                      encoding="utf-8") as f:
                f.write(text)
        put("README.txt", "不是行文件\n")                 # 未知文件
        put("77.tsv", ledger.serialize_row(
            dict(good, id=78, title="id 不符")))          # 文件名≠行 id
        put("88.tsv", "坏行只有一列\n")                    # 解析失败
        put("099.tsv", ledger.serialize_row(
            dict(good, id=99, title="先到")))             # 合法（stem 99）
        put("99.tsv", ledger.serialize_row(
            dict(good, id=99, title="重复")))             # id 重复
        b2 = Board(b.dir)
        self.assertEqual(sorted(b2.rows), [good["id"], 99])
        warned = {w["file"] for w in b2.warnings}
        self.assertEqual(warned,
                         {"README.txt", "77.tsv", "88.tsv", "99.tsv"})
        self.assertTrue(all(w["reason"] for w in b2.warnings))
        # 新行 id 不复用隔离文件占用的号
        self.assertGreater(b2.add("新行", now=T0)["id"], 99)

    def test_gate_ungate_idempotent_no_gen_bump(self):
        push = FakePush()
        b, _ = fresh_board(push=push)
        a = b.add("甲", now=T0)
        c = b.add("乙", now=T0)
        r = b.gate(c["id"], a["id"], now=T0)
        gen, calls = r["gen"], len(push.calls)
        r = b.gate(c["id"], a["id"], now=T0 + 10)      # 重复 gate
        self.assertEqual((r["gen"], len(push.calls)), (gen, calls))
        r = b.ungate(c["id"], 424242, now=T0 + 10)     # 摘不存在的
        self.assertEqual((r["gen"], len(push.calls)), (gen, calls))
        r = b.ungate(c["id"], a["id"], now=T0 + 20)
        gen = r["gen"]
        r = b.ungate(c["id"], now=T0 + 30)             # 本就全清
        self.assertEqual(r["gen"], gen)

    def test_progress_now_defaults_to_current_time(self):
        b, _ = fresh_board()
        row = b.add("长活", now=T0)
        b.claim(row["id"], "bai3", now=T0)
        before = int(time.time())
        r = b.progress(row["id"], "bai3")              # 不给 now
        self.assertGreaterEqual(r["lease_until"],
                                before + ledger.LEASE_SEC)
        self.assertGreaterEqual(r["updated"], before)

    def test_quota_unknown_blocks_pool_claim_only(self):
        b, _ = fresh_board()
        pool_row = b.add("池活", now=T0)
        with self.assertRaises(ClaimDenied):
            b.claim(pool_row["id"], "bai3", quota=(0.0, None), now=T0)
        named = b.add("指名活", owner="bai3", now=T0)
        r = b.claim(named["id"], "bai3", quota=(0.0, None), now=T0)
        self.assertEqual(r["state"], "doing")


if __name__ == "__main__":
    unittest.main(verbosity=2)
