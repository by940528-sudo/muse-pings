"""autoclose 执行步测试：证据完整自动 done、证据不全一律不动、
重复跑幂等、单行失败不半途、dry-run 零写；事实来源只消费
publish 的 facts.json 快照（缺失/过期整轮跳过、missing 不冒充
closed），自己永不采集。"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import autoclose
import cli
import derive
import ledger

T0 = 1_800_000_000


def issue(state="closed"):
    return {"kind": "issue", "state": state}


class AutocloseTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.board = ledger.Board(self.dir)

    def add(self, ref, **kw):
        return self.board.add(kw.pop("title", f"行 {ref}"), ref=ref, **kw)

    def bytes_of(self, row_id):
        with open(self.board.path_of(row_id), "rb") as f:
            return f.read()

    # -- 证据完整自动 done --

    def test_ready_rows_close_pool_and_named(self):
        a = self.add("ops#1")
        b = self.add("ops#2", owner="bai3")
        facts = {"ops#1": issue(), "ops#2": issue()}
        res = autoclose.run(self.board, facts, T0)
        self.assertEqual(res["applied"], [a["id"], b["id"]])
        self.assertEqual(res["failed"], [])
        for row in (self.board.get(a["id"]), self.board.get(b["id"])):
            self.assertEqual(row["state"], "done")
            self.assertIsNone(row["lease_until"])
            self.assertIn("autoclose:", row["next"])
            self.assertIn(f"ref={row['ref']}", row["next"])
            self.assertIn("issue_state=closed", row["next"])
        # owner 保留：谁名下关的一眼可查
        self.assertEqual(self.board.get(b["id"])["owner"], "bai3")

    # -- 挂阻塞不动 --

    def test_blocked_row_untouched(self):
        blocker = self.add("ops#9")
        row = self.add("ops#1", blocked_by=[blocker["id"]])
        before = self.bytes_of(row["id"])
        facts = {"ops#1": issue(), "ops#9": issue("open")}
        res = autoclose.run(self.board, facts, T0)
        self.assertEqual(res["applied"], [])
        self.assertEqual([s["reason"] for s in res["skips"]], ["blocked"])
        self.assertEqual(self.bytes_of(row["id"]), before)
        self.assertEqual(self.board.get(row["id"])["state"], "ready")

    def test_chain_unblocks_same_run(self):
        blocker = self.add("ops#2")
        row = self.add("ops#1", blocked_by=[blocker["id"]])
        facts = {"ops#1": issue(), "ops#2": issue()}
        res = autoclose.run(self.board, facts, T0)
        self.assertEqual(res["applied"], [blocker["id"], row["id"]])
        self.assertEqual(self.board.get(row["id"])["state"], "done")
        self.assertEqual(self.board.get(blocker["id"])["state"], "done")

    # -- 租约中不动 / 租约过期可收 --

    def test_live_lease_untouched(self):
        row = self.add("ops#1")
        self.board.claim(row["id"], "bai1", now=T0)
        before = self.bytes_of(row["id"])
        res = autoclose.run(self.board, {"ops#1": issue()}, T0 + 60)
        self.assertEqual(res["applied"], [])
        self.assertEqual([s["reason"] for s in res["skips"]],
                         ["lease_live"])
        self.assertEqual(self.bytes_of(row["id"]), before)
        self.assertEqual(self.board.get(row["id"])["state"], "doing")

    def test_expired_lease_closes(self):
        row = self.add("ops#1")
        self.board.claim(row["id"], "bai1", now=T0)
        res = autoclose.run(self.board, {"ops#1": issue()},
                            T0 + ledger.LEASE_SEC + 1)
        self.assertEqual(res["applied"], [row["id"]])
        self.assertEqual(self.board.get(row["id"])["state"], "done")

    # -- ref 对不上不动 --

    def test_issue_reopened_untouched(self):
        row = self.add("ops#1")
        before = self.bytes_of(row["id"])
        res = autoclose.run(self.board, {"ops#1": issue("open")}, T0)
        self.assertEqual(res["applied"], [])
        self.assertEqual(res["closes"], [])
        self.assertEqual(self.bytes_of(row["id"]), before)

    def test_fact_missing_untouched(self):
        row = self.add("ops#1")
        before = self.bytes_of(row["id"])
        res = autoclose.run(self.board, {}, T0)
        self.assertEqual(res["applied"], [])
        self.assertEqual(self.bytes_of(row["id"]), before)

    def test_pr_ref_not_closed_by_executor_recheck(self):
        # derive 对 merged PR 只产 pr_merged_row_open、不产本期望；
        # 执行步复核是第二道防线：伪造一条 finding 喂计划层，
        # ref 事实是 PR 也必须 skip ref_not_issue。
        row = self.add("pings#7")
        findings = [{"expectation": "issue_closed_row_open",
                     "target": {"type": "row", "id": row["id"]},
                     "evidence": {"ref": "pings#7",
                                  "issue_state": "closed"}}]
        facts = {"pings#7": {"kind": "pr", "state": "closed",
                             "merged": True}}
        closes, skips = autoclose.plan_closes(
            list(self.board.rows.values()), findings, facts, T0)
        self.assertEqual(closes, [])
        self.assertEqual([s["reason"] for s in skips], ["ref_not_issue"])
        self.assertEqual(self.board.get(row["id"])["state"], "ready")

    def test_merged_pr_row_not_autoclosed(self):
        row = self.add("pings#7")
        facts = {"pings#7": {"kind": "pr", "state": "closed",
                             "merged": True}}
        res = autoclose.run(self.board, facts, T0)
        self.assertEqual(res["applied"], [])
        self.assertEqual(self.board.get(row["id"])["state"], "ready")

    # -- 幂等 --

    def test_second_run_noop(self):
        row = self.add("ops#1")
        facts = {"ops#1": issue()}
        res1 = autoclose.run(self.board, facts, T0)
        self.assertEqual(res1["applied"], [row["id"]])
        gen_after = self.board.get(row["id"])["gen"]
        before = self.bytes_of(row["id"])
        res2 = autoclose.run(self.board, facts, T0 + 10)
        self.assertEqual(res2["applied"], [])
        self.assertEqual(res2["closes"], [])
        self.assertEqual(self.bytes_of(row["id"]), before)
        self.assertEqual(self.board.get(row["id"])["gen"], gen_after)

    def test_stale_finding_on_done_row_skips(self):
        row = self.add("ops#1")
        facts = {"ops#1": issue()}
        rows = list(self.board.rows.values())
        findings = derive.derive(rows, facts, {}, T0)["findings"]
        autoclose.run(self.board, facts, T0)
        closes, skips = autoclose.plan_closes(
            list(self.board.rows.values()), findings, facts, T0 + 10)
        self.assertEqual(closes, [])
        self.assertEqual([s["reason"] for s in skips], ["already_done"])

    # -- 失败不半途 --

    def test_gen_conflict_row_untouched_others_apply(self):
        a = self.add("ops#1")
        b = self.add("ops#2")
        facts = {"ops#1": issue(), "ops#2": issue()}
        # 另一写者在计划/执行之间改了 a 的文件（gen 推进）
        path = self.board.path_of(a["id"])
        with open(path, encoding="utf-8") as f:
            disk = ledger.parse_row(f.readline())
        disk["gen"] += 1
        with open(path, "w", encoding="utf-8") as f:
            f.write(ledger.serialize_row(disk))
        external_bytes = self.bytes_of(a["id"])
        res = autoclose.run(self.board, facts, T0)
        self.assertEqual(res["applied"], [b["id"]])
        self.assertEqual([f["row"] for f in res["failed"]], [a["id"]])
        # 失败行文件保持外部写者的版本，一字未动
        self.assertEqual(self.bytes_of(a["id"]), external_bytes)
        fresh = ledger.Board(self.dir)
        self.assertEqual(fresh.get(a["id"])["state"], "ready")
        self.assertEqual(fresh.get(b["id"])["state"], "done")

    def test_push_failure_row_failed_others_apply(self):
        # 推送通道失败（CliError，如写绊线拦截）与账本护栏同类：
        # 该行记 failed、整轮不半途，其余行照常收口。
        a = self.add("ops#1")
        b = self.add("ops#2")
        facts = {"ops#1": issue(), "ops#2": issue()}

        def flaky_push(paths, _message):
            if any(os.path.basename(p) == f"{a['id']}.tsv"
                   for p in paths):
                raise cli.CliError("推送失败（模拟绊线）")

        board = ledger.Board(self.dir, push=flaky_push)
        res = autoclose.run(board, facts, T0)
        self.assertEqual(res["applied"], [b["id"]])
        self.assertEqual([f["row"] for f in res["failed"]], [a["id"]])
        self.assertEqual(board.get(b["id"])["state"], "done")

    # -- dry-run 不落板 --

    def test_dry_run_plans_without_writing(self):
        row = self.add("ops#1")
        before = self.bytes_of(row["id"])
        res = autoclose.run(self.board, {"ops#1": issue()}, T0,
                            dry_run=True)
        self.assertEqual([c["row"] for c in res["closes"]], [row["id"]])
        self.assertEqual(res["applied"], [])
        self.assertEqual(self.bytes_of(row["id"]), before)
        self.assertEqual(self.board.get(row["id"])["state"], "ready")

    # -- ledger 护栏直测 --

    def test_ledger_guards(self):
        blocker = self.add("ops#9")
        row = self.add("ops#1", blocked_by=[blocker["id"]])
        with self.assertRaises(ledger.LedgerError):
            self.board.autoclose(row["id"], "autoclose: x", now=T0)
        self.board.ungate(row["id"], now=T0)
        self.board.claim(row["id"], "bai1", now=T0)
        with self.assertRaises(ledger.LedgerError):
            self.board.autoclose(row["id"], "autoclose: x", now=T0 + 1)
        done_row = self.add("ops#3")
        self.board.claim(done_row["id"], "bai1", now=T0)
        self.board.done(done_row["id"], "bai1", now=T0)
        with self.assertRaises(ledger.LedgerError):
            self.board.autoclose(done_row["id"], "autoclose: x", now=T0)


class SnapshotSourceTest(unittest.TestCase):
    """入口层：main 只读 facts.json 快照（PINGS2_SNAPSHOT_DIR
    指向临时快照目录），无任何 gh 通道参与。"""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.board_dir = os.path.join(self.root, "board")
        self.snap_dir = os.path.join(self.root, "snapshot")
        os.makedirs(self.snap_dir)
        self.board = ledger.Board(self.board_dir)
        self._env = unittest.mock.patch.dict(
            os.environ, {"PINGS2_SNAPSHOT_DIR": self.snap_dir})
        self._env.start()
        self.addCleanup(self._env.stop)

    def write_facts(self, doc):
        with open(os.path.join(self.snap_dir, "facts.json"),
                  "w", encoding="utf-8") as f:
            json.dump(doc, f)

    def read_status(self):
        with open(os.path.join(self.snap_dir,
                               "autoclose-status.json"),
                  encoding="utf-8") as f:
            return json.load(f)

    def bytes_of(self, row_id):
        with open(self.board.path_of(row_id), "rb") as f:
            return f.read()

    def run_main(self, now):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = autoclose.main(["run", "--board", self.board_dir,
                                 "--now", str(now)])
        return rc, buf.getvalue()

    def test_fresh_snapshot_closes_and_records_status(self):
        row = self.board.add("行 ops#1", ref="ops#1", now=T0)
        self.write_facts({"generated_at": T0, "facts": {
            "ops#1": {"kind": "issue", "state": "closed"}}})
        rc, out = self.run_main(T0 + 30)
        self.assertEqual(rc, 0)
        self.assertIn(f"closed #{row['id']}", out)
        fresh = ledger.Board(self.board_dir)
        self.assertEqual(fresh.get(row["id"])["state"], "done")
        st = self.read_status()
        self.assertTrue(st["ok"])
        self.assertEqual(st["facts_generated_at"], T0)
        self.assertEqual(st["applied"], [row["id"]])

    def test_missing_snapshot_skips_round(self):
        row = self.board.add("行 ops#1", ref="ops#1", now=T0)
        before = self.bytes_of(row["id"])
        rc, out = self.run_main(T0)
        self.assertEqual(rc, 0)
        self.assertIn("skipped reason=facts_missing", out)
        self.assertEqual(self.bytes_of(row["id"]), before)
        self.assertEqual(self.read_status()["skipped"],
                         "facts_missing")

    def test_stale_snapshot_skips_round(self):
        row = self.board.add("行 ops#1", ref="ops#1", now=T0)
        before = self.bytes_of(row["id"])
        self.write_facts({"generated_at": T0 - 601, "facts": {
            "ops#1": {"kind": "issue", "state": "closed"}}})
        rc, out = self.run_main(T0)
        self.assertEqual(rc, 0)
        self.assertIn("skipped reason=facts_stale", out)
        self.assertEqual(self.bytes_of(row["id"]), before)
        self.assertEqual(self.read_status()["skipped"],
                         "facts_stale")

    def test_future_snapshot_skips_round(self):
        row = self.board.add("行 ops#1", ref="ops#1", now=T0)
        before = self.bytes_of(row["id"])
        self.write_facts({"generated_at": T0 + 60, "facts": {
            "ops#1": {"kind": "issue", "state": "closed"}}})
        rc, out = self.run_main(T0)
        self.assertEqual(rc, 0)
        self.assertIn("skipped reason=facts_stale", out)
        self.assertEqual(self.bytes_of(row["id"]), before)

    def test_missing_state_ref_not_closed(self):
        # publish 把采不到的 ref 记 state="missing"：消费侧剔除，
        # 行按无事实留着，绝不冒充 closed 收口。
        row = self.board.add("行 ops#1", ref="ops#1", now=T0)
        before = self.bytes_of(row["id"])
        self.write_facts({"generated_at": T0, "facts": {
            "ops#1": {"kind": None, "state": "missing"}}})
        rc, out = self.run_main(T0)
        self.assertEqual(rc, 0)
        self.assertNotIn("closed #", out)
        self.assertEqual(self.bytes_of(row["id"]), before)
        self.assertEqual(ledger.Board(self.board_dir)
                         .get(row["id"])["state"], "ready")

    def test_load_facts_filters_missing(self):
        self.write_facts({"generated_at": T0, "facts": {
            "ops#1": {"kind": "issue", "state": "closed"},
            "ops#2": {"kind": None, "state": "missing"}}})
        facts, gen = autoclose.load_facts(self.board, T0)
        self.assertEqual(gen, T0)
        self.assertEqual(facts, {"ops#1": {"kind": "issue",
                                          "state": "closed"}})


if __name__ == "__main__":
    unittest.main()
