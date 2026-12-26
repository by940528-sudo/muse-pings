#!/usr/bin/env python3
"""verdict 链机械核防跳审合入夹具（板行 3554 裁定/板行 3555，
by940528-sudo/muse-ops#512 形态）。

用法：python3 clerk/tests/verdict_chain_test.py [-v]
覆盖验收：打回后无复审通过合入被正门拒绝、被文员对账检出落
decide；大件单 approve 不派 merge-ready 改派 second-review 进
池；双 approve 不同人正常合入（合入者为第二审）；旧头 approve
不计数；一般件一审 approve 可合入。板行 3673 裁定三例（实证
trpg#410 用户当面指派直合被误判）：豁免合入留痕对账不落
decide、无痕直合仍落 decide、豁免缺依据指针正门拒绝。
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "clerk"))
import derive as D  # noqa: E402
from rules import mergeboard as MB  # noqa: E402
import gh  # noqa: E402
import reconciler as CA  # noqa: E402
from reconciler import entry as CR  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod_vc", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod_vc", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

NOW = 1_800_000_000
OLD = NOW - 7200
HEAD = "b4b26a7618f3b08fe7487fc05d31ba8f0f862527"


def pr(**kw):
    base = {"repo": "by940528-sudo/muse-ops", "number": 512,
            "state": "open", "base_ref": "main", "head_sha": HEAD,
            "head_branch": "work/bai0/x",
            "head_repo": "by940528-sudo/muse-ops",
            "head_pushed_at": OLD,
            "author": "bai0", "head_pusher": "bai0",
            "created_at": OLD, "mergeable": "clean",
            "title": "[bai0] 新人手册拆分", "body": "",
            "changed_files": ["spec/协作规范.md"], "verdicts": []}
    base.update(kw)
    return base


def v(value, by, sha=HEAD, at=OLD):
    return {"value": value, "by": by, "head_sha": sha, "at": at}


def derive_obs(fact, board=None):
    r = D.derive({"prs": [fact]}, board or [], [], {}, NOW, None)
    return r


class ChainTest(unittest.TestCase):
    def test_ops512_shape_rejected(self):
        # ops#512 形态：规范大件、一审 bai8 打回（旧头）、作者
        # 返工推新头、无复审通过、无复核——链不齐，缺环明示。
        fact = pr(verdicts=[v("changes", "bai8", sha="oldhead123")])
        chain = D.verdict_chain(fact, merger="bai0")
        self.assertTrue(chain["big"])
        self.assertFalse(chain["ok"])
        self.assertTrue(any("缺第1审" in m for m in chain["missing"]))
        self.assertTrue(any("作者/推头者" in m
                            for m in chain["missing"]))

    def test_changes_on_current_head_blocks(self):
        fact = pr(changed_files=["team"],
                  verdicts=[v("approve", "bai1", at=OLD),
                            v("changes", "bai2", at=OLD + 60)])
        chain = D.verdict_chain(fact, merger="bai1")
        self.assertFalse(chain["ok"])
        self.assertTrue(any("打回后无复审通过" in m
                            for m in chain["missing"]))

    def test_old_head_approve_not_counted(self):
        fact = pr(changed_files=["team"],
                  verdicts=[v("approve", "bai1", sha="oldhead123")])
        chain = D.verdict_chain(fact, merger="bai1")
        self.assertFalse(chain["ok"])
        self.assertEqual(chain["approvers"], [])

    def test_general_one_approve_ok(self):
        fact = pr(changed_files=["team"], author="bai1",
                  head_pusher="bai1",
                  verdicts=[v("approve", "bai2")])
        self.assertTrue(D.verdict_chain(fact, merger="bai2")["ok"])
        # 合入者非审查者/作者自审 approve 均不放行
        self.assertFalse(D.verdict_chain(fact, merger="bai3")["ok"])
        self_fact = pr(changed_files=["team"], author="bai1",
                       head_pusher="bai1",
                       verdicts=[v("approve", "bai1")])
        self.assertFalse(
            D.verdict_chain(self_fact, merger="bai1")["ok"])

    def test_big_double_approve_second_merges(self):
        fact = pr(verdicts=[v("approve", "bai8", at=OLD),
                            v("approve", "bai1", at=OLD + 60)])
        self.assertTrue(D.verdict_chain(fact, merger="bai1")["ok"])
        # 第一审合入大件被拒；单 approve 被拒
        self.assertFalse(D.verdict_chain(fact, merger="bai8")["ok"])
        single = pr(verdicts=[v("approve", "bai8")])
        chain = D.verdict_chain(single, merger="bai8")
        self.assertFalse(chain["ok"])
        self.assertTrue(any("缺第2审" in m for m in chain["missing"]))

    def test_big_declared_and_unknown(self):
        declared = pr(changed_files=["x.md"], body="大小：大件\n")
        self.assertTrue(D.big_change(declared)[0])
        unknown = pr(changed_files=None)
        self.assertIsNone(D.big_change(unknown)[0])
        self.assertFalse(D.verdict_chain(
            unknown, merger="bai1")["ok"])


    def test_missing_machine_line_blocks_even_with_approve(self):
        # 板行 4083（pings#210 形态）：机读行缺失致 verdict
        # 无法派生时，即使已有绑头 /verdict approve，链恒不齐，
        # 缺环明示补机读行模板+/verdict+team merge 处置。
        fact = pr(changed_files=["team"], machine_line_valid=False,
                  verdicts=[v("approve", "bai8")])
        chain = D.verdict_chain(fact, merger="bai8")
        self.assertFalse(chain["ok"])
        self.assertTrue(any("缺有效机读行" in m
                            and "审查者：pool" in m
                            # 板行 8532：模板提示用规范｜形，不再写／形
                            and "Agent: baiN｜审查者：pool｜代次" in m
                            and "/verdict approve" in m
                            and "team merge" in m
                            for m in chain["missing"]))
        # 无 approve 时机读行缺环与缺审并列呈现，不互相吞。
        chain = D.verdict_chain(
            pr(changed_files=["team"], machine_line_valid=False))
        self.assertTrue(any("缺有效机读行" in m
                            for m in chain["missing"]))
        self.assertTrue(any("缺第1审" in m
                            for m in chain["missing"]))
        # 键缺失（旧事实面）不据此拦；显式 True 正常放行。
        self.assertTrue(D.verdict_chain(
            pr(changed_files=["team"],
               verdicts=[v("approve", "bai8")]),
            merger="bai8")["ok"])
        self.assertTrue(D.verdict_chain(
            pr(changed_files=["team"], machine_line_valid=True,
               verdicts=[v("approve", "bai8")]),
            merger="bai8")["ok"])
        # 板行 4114：审查者 pool 占位使机读行有效，但占位不充当
        # approver——无真实 /verdict approve 链仍不齐。
        chain = D.verdict_chain(
            pr(changed_files=["team"], machine_line_valid=True))
        self.assertFalse(chain["ok"])
        self.assertTrue(any("缺第1审" in m for m in chain["missing"]))


    def test_unknown_identity_approve_wording(self):
        # 板行 4682：当前头有 approve 但身份真未知——缺环文案
        # 明示身份未知，不冒充缺 approve；作者自审则照旧缺审。
        fact = pr(changed_files=["team"], author="bai11",
                  head_pusher="bai11",
                  verdicts=[v("approve", "")])
        chain = D.verdict_chain(fact, merger="bai3")
        self.assertFalse(chain["ok"])
        self.assertEqual(chain["unknown_approves"], 1)
        self.assertTrue(any("身份未知" in m
                            and "不等于缺 approve" in m
                            for m in chain["missing"]))
        self.assertFalse(any("缺第1审" in m
                             for m in chain["missing"]))
        self_fact = pr(changed_files=["team"], author="bai11",
                       head_pusher="bai11",
                       verdicts=[v("approve", "bai11")])
        chain = D.verdict_chain(self_fact, merger="bai11")
        self.assertTrue(any("缺第1审" in m
                            for m in chain["missing"]))


class DeriveTest(unittest.TestCase):
    def test_big_single_approve_second_review_pool(self):
        # 大件无第二审行：不派 merge-ready，派 second-review 进
        # 池且排除作者/首审。
        r = derive_obs(pr(verdicts=[v("approve", "bai8")]))
        self.assertFalse(any(o.get("subtype") == "merge-ready"
                             for o in r["obligations"]))
        pool = [o for o in r["pool"]
                if o.get("subtype") == "second-review"]
        self.assertEqual(len(pool), 1)
        self.assertIn("大件无第二审行", pool[0]["evidence"])
        self.assertFalse(D.claimable_by(pool[0], "bai0", NOW))
        self.assertFalse(D.claimable_by(pool[0], "bai8", NOW))
        self.assertTrue(D.claimable_by(pool[0], "bai1", NOW))

    def test_big_approve_final_single_not_final(self):
        r = derive_obs(pr(verdicts=[v("approve-final", "bai8")]))
        self.assertFalse(any(o.get("subtype") == "merge-ready"
                             for o in r["obligations"]))
        self.assertIn("second-review",
                      [o.get("subtype") for o in r["pool"]])

    def test_big_double_approve_merge_ready_to_second(self):
        r = derive_obs(pr(verdicts=[v("approve", "bai8", at=OLD),
                                    v("approve", "bai1",
                                      at=OLD + 60)]))
        obs = r["inbox"]["bai1"]
        self.assertEqual([o["subtype"] for o in obs], ["merge-ready"])
        self.assertIn("team merge", obs[0]["command"])

    def test_self_approve_final_not_dissolved(self):
        # 必改 1（板行 3561）：一般件作者/推头者/身份未知者自发
        # approve-final 不在适格 approvers 内，不消解审查义务。
        for by in ("bai0", ""):
            dissolved, _r, info = D.review_obligation_dissolved(
                pr(changed_files=["team"],
                   verdicts=[v("approve-final", by)]),
                board=[], subtype="review")
            self.assertFalse(dissolved, by)
            self.assertEqual(info["approvers"], [])
        dissolved, _r, _i = D.review_obligation_dissolved(
            pr(changed_files=["team"], head_pusher="bai2",
               verdicts=[v("approve-final", "bai2")]),
            board=[], subtype="review")
        self.assertFalse(dissolved)
        # 适格审查者 approve-final 照常消解（正例）
        dissolved, _r, _i = D.review_obligation_dissolved(
            pr(changed_files=["team"],
               verdicts=[v("approve-final", "bai8")]),
            board=[], subtype="review")
        self.assertTrue(dissolved)

    def test_author_final_after_first_not_dissolved_second(self):
        # 池两审一般件：首审 approve 后作者补 approve-final，
        # 待办第二审行在板——不消解、不派 merge-ready，第二审
        # 义务仍进池（derive 终审判读与 dissolved 同口径）。
        fact = pr(changed_files=["team"],
                  verdicts=[v("approve", "bai8", at=OLD),
                            v("approve-final", "bai0", at=OLD + 60)])
        board = [{"id": 2968, "owner": "pool", "state": "ready",
                  "ref": "ops#512", "kind": "review",
                  "updated": OLD,
                  "title": "[复核] PR #512 池两审第二审"}]
        dissolved, _r, _i = D.review_obligation_dissolved(
            fact, board=board, subtype="second-review")
        self.assertFalse(dissolved)
        r = derive_obs(fact, board=board)
        self.assertFalse(any(o.get("subtype") == "merge-ready"
                             for o in r["obligations"]))
        self.assertIn("second-review",
                      [o.get("subtype") for o in r["pool"]])

    def test_big_single_not_dissolved(self):
        dissolved, _reason, info = D.review_obligation_dissolved(
            pr(verdicts=[v("approve", "bai8")]), board=[],
            subtype="second-review")
        self.assertFalse(dissolved)
        self.assertTrue(info["big"])


def merged_pr(**kw):
    base = {"number": 512, "title": "[bai0] 新人手册拆分",
            "body": "代次：1｜执行人：bai0｜审查者：bai8｜验收人：pool",
            "created_at": "2026-12-15T10:00:00Z",
            "merged_at": "2026-12-15T15:11:41Z",
            "base_ref": "main", "head_sha": HEAD,
            "head_pushed_at": "2026-12-15T14:00:00Z",
            "head_commit_message": "[bai0] 返工",
            "merge_commit_message": "Merge pull request #512",
            "changed_files": ["spec/协作规范.md"],
            "comments": [{"body": "[bai8] 打回\n/verdict changes "
                                  "head=oldhead123",
                          "created_at": "2026-12-15T13:00:00Z"}]}
    base.update(kw)
    return base


class AuditTest(unittest.TestCase):
    def audit(self, item, rows=None, ev=None, repo="muse-ops"):
        return CA.reconcile_merged_verdict_audit(
            repo, {"merged_prs": [item]}, rows or [], ev or {})

    def test_ops512_shape_detected_decide_pool(self):
        actions = self.audit(merged_pr())
        rows = [a for a in actions if a.get("row")]
        self.assertEqual(len(rows), 1)
        row = rows[0]["row"]
        self.assertEqual(row["owner"], "pool")
        self.assertEqual(row["kind"], "decide")
        self.assertEqual(row["ref"], "ops#512")
        self.assertIn("parties=bai0", row["meta"].replace("%2C", ",")
                      if "parties" in row["meta"] else "")
        self.assertIn("无 merge-trace", rows[0]["draft"])

    def test_audit_parties_cover_all_verdict_authors(self):
        # 板行 4116（板行 4109 形态）：旧头首审打回、新头另一
        # 人 approve 后无痕合入——decide parties 须覆盖作者、
        # 推头者、全部 verdict 作者与评审行 owner（活板＋
        # 归档），只记作者与当前头 approver 致首审误认领。
        # 合入后 verdict 作者不进 parties；pool/他 ref/非评审
        # 行 owner 不进。
        item = merged_pr(
            title="[bai11] x",
            body="代次：1｜执行人：bai11｜审查者：bai7｜验收人：pool",
            head_commit_message="[bai9] 返工推头",
            comments=[
                {"body": "[bai1] 首审打回\n/verdict changes "
                         "head=oldhead123 ｜ 理由",
                 "created_at": "2026-12-15T13:00:00Z"},
                {"body": "[bai7] 复审通过\n/verdict approve head="
                         + HEAD[:8] + " ｜ 理由",
                 "created_at": "2026-12-15T14:30:00Z"},
                {"body": "[bai3] 合入后补\n/verdict changes head="
                         + HEAD[:8] + " ｜ 理由",
                 "created_at": "2026-12-15T16:00:00Z"}])
        rows = [
            {"id": 10, "owner": "bai5", "state": "done",
             "ref": "ops#512", "kind": "review", "title": "[审] x"},
            {"id": 11, "owner": "pool", "state": "ready",
             "ref": "ops#512", "kind": "review", "title": "[审] x"},
            {"id": 12, "owner": "bai4", "state": "done",
             "ref": "ops#512", "kind": "work", "title": "x"},
            {"id": 13, "owner": "bai2", "state": "done",
             "ref": "ops#999", "kind": "review", "title": "[审] x"}]
        arch = [{"id": 9, "owner": "bai6", "state": "done",
                 "ref": "ops#512", "kind": "review",
                 "title": "[审] x"}]
        acts = self.audit(item, rows=rows,
                          ev={"archived_rows": arch})
        dec = [a for a in acts if a.get("row")]
        self.assertEqual(len(dec), 1)
        meta = CA.teamlib.parse_meta(dec[0]["row"]["meta"])
        self.assertEqual(set(meta["parties"].split(",")),
                         {"bai11", "bai9", "bai1", "bai7",
                          "bai5", "bai6"})

    def test_rounds_exhausted_parties_full_set(self):
        # 板行 2719 形态：轮次耗尽 decide parties 同口径全集
        # （作者＋历任 verdict 作者＋评审行 owner），不只记
        # 作者与当前经手人。
        ev = {"repo": "muse-math", "number": 52,
              "thread_body": "代次：1｜执行人：bai7｜审查者：bai10"
                             "｜验收人：pool",
              "body": "", "comment_id": 1}
        row = {"id": 20, "owner": "bai10", "state": "doing",
               "ref": "math#52", "kind": "review", "title": "[审] x"}
        acts = CA.rounds_actions(
            ev, row, 3, "打回", "bai10",
            parties=["bai7", "bai2", "bai10"])
        dec = [a for a in acts
               if a["kind"] == "rounds-exhausted-row"]
        self.assertEqual(len(dec), 1)
        meta = CA.teamlib.parse_meta(dec[0]["row"]["meta"])
        self.assertEqual(set(meta["parties"].split(",")),
                         {"bai7", "bai2", "bai10"})

    def test_compliant_merge_no_row(self):
        comments = [
            {"body": "[bai8] 通过\n/verdict approve head=" + HEAD[:8],
             "created_at": "2026-12-15T14:01:00Z"},
            {"body": "[bai1] 复核通过\n/verdict approve head="
                     + HEAD[:8],
             "created_at": "2026-12-15T14:02:00Z"}]
        item = merged_pr(
            comments=comments,
            merge_commit_message=(
                f"Merge ops#512 into main\n\nmerge-trace: "
                f"head={HEAD} merger=bai1 approvers=bai8,bai1 "
                "big=yes"))
        self.assertEqual(self.audit(item), [])

    def _compliant_item(self, **kw):
        comments = [
            {"body": "[bai8] 通过\n/verdict approve head=" + HEAD[:8],
             "created_at": "2026-12-15T14:01:00Z"},
            {"body": "[bai1] 复核通过\n/verdict approve head="
                     + HEAD[:8],
             "created_at": "2026-12-15T14:02:00Z"}]
        return merged_pr(
            comments=comments,
            merge_commit_message=(
                f"Merge ops#512 into main\n\nmerge-trace: "
                f"head={HEAD} merger=bai1 approvers=bai8,bai1 "
                "big=yes"), **kw)

    @staticmethod
    def _check(name, conclusion, cid=1):
        return {"name": name, "status": "completed",
                "conclusion": conclusion, "id": cid}

    def test_red_merge_non_stock_decide(self):
        # 板行 10798：链齐正门痕迹齐但合入头 antibloat 红、
        # base 同名绿——红灯合入对账落 decide。
        item = self._compliant_item(
            head_checks=[self._check("antibloat", "failure")],
            base_checks=[self._check("antibloat", "success")])
        rows = [a for a in self.audit(item) if a.get("row")]
        self.assertEqual(len(rows), 1)
        self.assertIn("红灯合入", rows[0]["draft"])
        self.assertIn("antibloat", rows[0]["draft"])

    def test_red_merge_stock_red_no_row(self):
        item = self._compliant_item(
            head_checks=[self._check("mech-gates", "failure")],
            base_checks=[self._check("mech-gates", "failure")])
        self.assertEqual(self.audit(item), [])

    def test_red_merge_checks_unreadable_no_row(self):
        item = self._compliant_item(head_checks=None,
                                    base_checks=None)
        self.assertEqual(self.audit(item), [])

    def test_ops819_extra_approve_trace_subset_no_row(self):
        # 板行 7016（ops#819 实证，板行 6997 裁误报）：大件
        # 三枚同头 approve（bai3 首审、bai4 复核、bai5 超额
        # 二审），merge-trace 只记前两名、合入者 bai4 为
        # 第二审——trace approvers 为链子集且覆盖必需两审，
        # 对账不判违规、不落 decide。
        comments = [
            {"body": f"[{by}] 通过\n/verdict approve head="
                     + HEAD[:8],
             "created_at": f"2026-12-15T14:0{i + 1}:00Z"}
            for i, by in enumerate(("bai3", "bai4", "bai5"))]
        item = merged_pr(
            comments=comments,
            merge_commit_message=(
                f"Merge ops#819 into main\n\nmerge-trace: "
                f"head={HEAD} merger=bai4 approvers=bai3,bai4 "
                "big=yes"))
        self.assertEqual(self.audit(item), [])

    def test_trace_subset_missing_required_approver_decide(self):
        # 负例：trace 子集但缺必需审者——大件 trace 只有首审
        # bai3（合入者 bai4 不在 trace）、或 trace 含链外
        # bai9、或缺首审，照旧落 decide，不被子集容忍吞掉。
        comments = [
            {"body": f"[{by}] 通过\n/verdict approve head="
                     + HEAD[:8],
             "created_at": f"2026-12-15T14:0{i + 1}:00Z"}
            for i, by in enumerate(("bai3", "bai4", "bai5"))]
        for trace_approvers in ("bai3", "bai3,bai9", "bai4,bai5"):
            item = merged_pr(
                comments=comments,
                merge_commit_message=(
                    f"Merge ops#819 into main\n\nmerge-trace: "
                    f"head={HEAD} merger=bai4 "
                    f"approvers={trace_approvers} big=yes"))
            rows = [a for a in self.audit(item) if a.get("row")]
            self.assertEqual(len(rows), 1, trace_approvers)
            self.assertEqual(rows[0]["row"]["kind"], "decide")

    def test_general_extra_approve_trace_subset_no_row(self):
        # 一般件同口径：两枚 approve、trace 只记首审且合入者
        # 为首审，超额 approve 不判违规。
        comments = [
            {"body": f"[{by}] 通过\n/verdict approve head="
                     + HEAD[:8],
             "created_at": f"2026-12-15T14:0{i + 1}:00Z"}
            for i, by in enumerate(("bai3", "bai5"))]
        item = merged_pr(
            changed_files=["team"], comments=comments,
            merge_commit_message=(
                f"Merge ops#819 into main\n\nmerge-trace: "
                f"head={HEAD} merger=bai3 approvers=bai3 "
                "big=no"))
        self.assertEqual(self.audit(item), [])

    def test_missing_machine_line_audit_decide(self):
        # 板行 4083 对账面：机读行判据生效时点（板行 4119，
        # 2026-12-18T02:55:46Z）之后 verdict 与 merge-trace
        # 齐、正文无有效机读行合入，仍判违规落 decide
        # （缺环含机读行；评论时刻在合入前不变）。
        item = self.compliant()
        item["body"] = "> 板况：bai7 doing ｜ 板行 4070"
        item["merged_at"] = "2026-12-18T03:00:00Z"
        rows = [a for a in self.audit(item) if a.get("row")]
        self.assertEqual(len(rows), 1)
        self.assertIn("缺有效机读行", rows[0]["draft"])

    def machine_line_shape(self, number=181,
                           merged_at="2026-12-15T17:58:36Z",
                           approvers=("bai1",), big=False,
                           body="> 板况：bai1 doing ｜ 板行 3602",
                           trace=True, trace_approvers=None,
                           merger=None):
        # 板行 4119 夹具构造：正文默认无机读行（pings#181
        # 形态），approve 评论时刻固定在各形态合入前，
        # merge-trace 与 approvers 相符、合入者为末位
        # approver（大件即第二审）。
        comments = [
            {"body": f"[{by}] 通过\n/verdict approve head="
                     + HEAD[:8],
             "created_at": f"2026-12-15T14:0{i + 1}:00Z"}
            for i, by in enumerate(approvers)]
        merger = merger or (approvers[-1] if approvers else "bai1")
        trace_approvers = (list(approvers)
                           if trace_approvers is None
                           else list(trace_approvers))
        msg = f"Merge pull request #{number}"
        if trace:
            msg += ("\n\nmerge-trace: "
                    f"head={HEAD} merger={merger} approvers="
                    + (",".join(trace_approvers) or "-")
                    + f" big={'yes' if big else 'no'}")
        return merged_pr(
            number=number, title="[bai0] 形态件", body=body,
            merged_at=merged_at,
            head_commit_message="[bai0] 形态件",
            changed_files=(["spec/协作规范.md"] if big
                           else ["team"]),
            comments=comments, merge_commit_message=msg)

    def test_missing_machine_line_pre_epoch_noop(self):
        # 板行 4119（4110 裁定，pings#181 形态）：生效时点前
        # 合入、单 approver、trace 齐、唯一缺环为机读行
        # ——降知悉 noop、不落 decide。
        actions = self.audit(self.machine_line_shape(),
                             repo="muse-pings")
        self.assertFalse(any(a.get("row") for a in actions))
        self.assertTrue(any(
            "知悉" in a.get("text", "")
            and "pings#181" in a["text"]
            and "2026-12-15T17:58:36Z" in a["text"]
            and "bai1" in a["text"]
            and "merge-trace 齐" in a["text"]
            and "不追溯" in a["text"]
            for a in actions))

    def test_missing_machine_line_pre_epoch_batch_4102_4110(self):
        # 同批板行 4102–4110 九形态（父轮核读数据）：全部
        # 生效时点前合入、approve 与 trace 齐、仅缺机读行
        # ——逐例不落 decide、降知悉。
        cases = [
            # (板行, 仓, 号, merged_at, 大件, approvers)
            (4102, "muse-ops", 533, "2026-12-16T14:45:19Z",
             True, ("bai1", "bai10")),
            (4103, "muse-ops", 522, "2026-12-16T02:10:31Z",
             True, ("bai6", "bai4")),
            (4104, "muse-trpg", 416, "2026-12-17T12:20:20Z",
             False, ("bai4",)),
            (4105, "muse-trpg", 414, "2026-12-17T05:34:47Z",
             False, ("bai1",)),
            (4106, "muse-pings", 207, "2026-12-17T16:53:46Z",
             False, ("bai2",)),
            (4107, "muse-pings", 199, "2026-12-17T00:33:33Z",
             False, ("bai6",)),
            (4108, "muse-pings", 191, "2026-12-16T10:57:41Z",
             False, ("bai3",)),
            (4109, "muse-pings", 185, "2026-12-16T03:35:02Z",
             False, ("bai7",)),
            (4110, "muse-pings", 181, "2026-12-15T17:58:36Z",
             False, ("bai1",)),
        ]
        for row_id, repo, number, merged_at, big, approvers \
                in cases:
            with self.subTest(row=row_id, repo=repo,
                              number=number):
                item = self.machine_line_shape(
                    number=number, merged_at=merged_at,
                    approvers=approvers, big=big)
                actions = self.audit(item, repo=repo)
                self.assertFalse(
                    any(a.get("row") for a in actions))
                self.assertTrue(any(
                    "知悉" in a.get("text", "")
                    for a in actions))

    def test_missing_machine_line_pre_epoch_other_gaps_decide(self):
        # 负例：生效时点前但另有缺环——无 trace／缺
        # approve／trace approvers 不符，照旧落 decide。
        cases = [
            self.machine_line_shape(trace=False),
            self.machine_line_shape(approvers=()),
            self.machine_line_shape(
                trace_approvers=("bai2",)),
        ]
        for item in cases:
            actions = self.audit(item, repo="muse-pings")
            rows = [a for a in actions if a.get("row")]
            self.assertEqual(len(rows), 1, item)
            self.assertEqual(rows[0]["row"]["kind"], "decide")

    def test_missing_machine_line_epoch_boundary(self):
        # 边界：merged_at 恰为生效时点缺机读行落 decide；
        # 时点前 1 秒降知悉。
        at = self.machine_line_shape(
            merged_at="2026-12-18T02:55:46Z")
        rows = [a for a in self.audit(at, repo="muse-pings")
                if a.get("row")]
        self.assertEqual(len(rows), 1)
        self.assertIn("缺有效机读行", rows[0]["draft"])
        before = self.machine_line_shape(
            merged_at="2026-12-18T02:55:45Z")
        actions = self.audit(before, repo="muse-pings")
        self.assertFalse(any(a.get("row") for a in actions))
        self.assertTrue(any("知悉" in a.get("text", "")
                            for a in actions))

    def test_bypass_no_trace_detected_even_if_chain_ok(self):
        comments = [{"body": "[bai2] 通过\n/verdict approve head="
                             + HEAD[:8],
                     "created_at": "2026-12-15T14:01:00Z"}]
        item = merged_pr(
            title="[bai1] 小改", changed_files=["team"],
            head_commit_message="[bai1] 小改", comments=comments)
        actions = self.audit(item)
        self.assertEqual(len([a for a in actions if a.get("row")]), 1)

    def compliant(self, extra_comments=()):
        comments = [
            {"body": "[bai8] 通过\n/verdict approve head=" + HEAD[:8],
             "created_at": "2026-12-15T14:01:00Z"},
            {"body": "[bai1] 复核通过\n/verdict approve head="
                     + HEAD[:8],
             "created_at": "2026-12-15T14:02:00Z"}]
        comments += list(extra_comments)
        return merged_pr(
            comments=comments,
            merge_commit_message=(
                f"Merge ops#512 into main\n\nmerge-trace: "
                f"head={HEAD} merger=bai1 approvers=bai8,bai1 "
                "big=yes"))

    def test_post_merge_verdicts_ignored(self):
        # 必改 2（板行 3561）：合入后补 approve/changes 不计入
        # 合入时刻链——合规合入不误报。
        extra = [
            {"body": "[bai2] 补\n/verdict approve head=" + HEAD[:8],
             "created_at": "2026-12-15T16:00:00Z"},
            {"body": "[bai3] 后发现问题\n/verdict changes head="
                     + HEAD[:8],
             "created_at": "2026-12-15T16:01:00Z"}]
        self.assertEqual(self.audit(self.compliant(extra)), [])

    def test_post_merge_approve_does_not_fill_gap(self):
        # 合入时缺第二审、合入后补 approve——仍判违规落 decide。
        item = self.compliant()
        item["comments"] = [
            item["comments"][0],
            {"body": "[bai1] 补\n/verdict approve head=" + HEAD[:8],
             "created_at": "2026-12-15T16:00:00Z"}]
        rows = [a for a in self.audit(item) if a.get("row")]
        self.assertEqual(len(rows), 1)

    def test_verdict_time_unknown_skips(self):
        item = self.compliant()
        item["comments"][0]["created_at"] = ""
        actions = self.audit(item)
        self.assertFalse(any(a.get("row") for a in actions))
        self.assertTrue(any("时刻" in a.get("text", "")
                            for a in actions))

    def test_merge_message_none_skips_empty_violates(self):
        # 必改 3（板行 3561）：message 读不到（None/缺键）跳过
        # 披露不判违规；空字符串＝确认无痕迹，照判违规。
        for item in (merged_pr(merge_commit_message=None),):
            actions = self.audit(item)
            self.assertFalse(any(a.get("row") for a in actions))
            self.assertTrue(any("读不到" in a.get("text", "")
                                for a in actions))
        item = merged_pr()
        del item["merge_commit_message"]
        self.assertFalse(
            any(a.get("row") for a in self.audit(item)))
        rows = [a for a in self.audit(
            merged_pr(merge_commit_message="")) if a.get("row")]
        self.assertEqual(len(rows), 1)
        self.assertIn("无 merge-trace", rows[0]["draft"])

    def exempt_item(self, trace_tail, **kw):
        # trpg#410 形态：大件、当前头无 approver（旧头 changes）、
        # 用户当面指派直合——痕迹尾由用例给定。
        return merged_pr(
            merge_commit_message=(
                f"Merge ops#512 into main\n\nmerge-trace: "
                f"head={HEAD} merger=bai0 approvers=- big=yes"
                + trace_tail), **kw)

    def test_exempt_trace_audit_no_decide(self):
        # 夹具①（板行 3674）：豁免合入留完整痕迹（类型＋依据
        # 指针）→ 对账降知悉 noop、不落 decide，尽管链缺环。
        basis = ("https://github.com/by940528-sudo/muse-trpg"
                 "/pull/410#issuecomment-7761981382")
        actions = self.audit(self.exempt_item(
            f" exempt=user-direct basis={basis}"))
        self.assertFalse(any(a.get("row") for a in actions))
        self.assertTrue(any("知悉" in a.get("text", "")
                            and "user-direct" in a["text"]
                            and basis in a["text"]
                            for a in actions))
        # 短引用指针同认
        actions = self.audit(self.exempt_item(
            " exempt=user-direct basis=ops#525"))
        self.assertFalse(any(a.get("row") for a in actions))

    def test_no_trace_direct_merge_still_decide(self):
        # 夹具②：无痕直合（trpg#410 原形态）仍落 decide。
        rows = [a for a in self.audit(merged_pr()) if a.get("row")]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["row"]["kind"], "decide")
        self.assertIn("无 merge-trace", rows[0]["draft"])

    def test_exempt_trace_missing_basis_still_decide(self):
        # 豁免痕迹缺依据指针/指针不合式/类型未知：仍落 decide，
        # 且证据专判缺环（不与无痕混同）。
        for tail, needle in (
                (" exempt=user-direct", "豁免缺依据指针"),
                (" exempt=user-direct basis=用户说的",
                 "豁免缺依据指针"),
                (" exempt=whatever basis=ops#525", "豁免类型")):
            rows = [a for a in self.audit(self.exempt_item(tail))
                    if a.get("row")]
            self.assertEqual(len(rows), 1, tail)
            self.assertIn(needle, rows[0]["draft"])

    def test_exempt_trace_head_mismatch_still_decide(self):
        # 豁免不豁免痕迹失真：头不符仍落 decide。
        item = self.exempt_item(
            " exempt=user-direct basis=ops#525")
        item["merge_commit_message"] = item[
            "merge_commit_message"].replace(HEAD, "c" * 40)
        rows = [a for a in self.audit(item) if a.get("row")]
        self.assertEqual(len(rows), 1)
        self.assertIn("不符", rows[0]["draft"])

    def test_direct_exempt_marker_pr_body_no_decide(self):
        # 板行 6415 形态（pings#359）：bai0 作者、用户亲令
        # 直落、无 verdict、无 merge-trace，PR 正文带完整
        # merge-exempt 标记 -> 对账降知悉不落 decide。
        from rules.mergeboard import merge_exempt_marker_line
        basis = ("https://github.com/by940528-sudo/muse-ops"
                 "/issues/807#issuecomment-7909904145")
        item = merged_pr(body=(
            "代次：1｜执行人：bai0｜审查者：pool｜验收人：pool\n"
            + merge_exempt_marker_line(basis, head=HEAD)))
        actions = self.audit(item)
        self.assertFalse(any(a.get("row") for a in actions))
        self.assertTrue(any("直落豁免" in a.get("text", "")
                            and basis in a["text"]
                            and "pr-body" in a["text"]
                            for a in actions))

    def test_direct_exempt_marker_merge_commit_no_decide(self):
        # 他作者 PR 由 bai0 直落：标记写 merge commit 同认。
        from rules.mergeboard import merge_exempt_marker_line
        item = merged_pr(
            title="[bai1] x",
            body="代次：1｜执行人：bai1｜审查者：pool｜验收人：pool",
            head_commit_message="[bai1] 返工",
            merge_commit_message=(
                "Merge pull request #512\n\n"
                + merge_exempt_marker_line("ops#807")))
        actions = self.audit(item)
        self.assertFalse(any(a.get("row") for a in actions))
        self.assertTrue(any("merge-commit" in a.get("text", "")
                            for a in actions))

    def test_direct_exempt_marker_invalid_still_decide(self):
        # 标记不合式不豁免且专判缺环：缺指针/类型未知/
        # merger 非 bai0/绑头不符/正文标记作者非 bai0/
        # 两处冲突/字段不合式，无标记路径不变（另例覆盖）。
        cases = [
            ("merge-exempt: exempt=user-direct merger=bai0",
             "bai0", "缺依据指针"),
            ("merge-exempt: exempt=whatever basis=ops#807 "
             "merger=bai0", "bai0", "标记类型"),
            ("merge-exempt: exempt=user-direct basis=ops#807 "
             "merger=bai1", "bai0", "非 bai0"),
            ("merge-exempt: exempt=user-direct basis=ops#807 "
             "merger=bai0 head=" + "c" * 40, "bai0", "不符"),
            ("merge-exempt: exempt=user-direct basis=ops#807 "
             "merger=bai0", "bai1", "作者 bai1 非 bai0"),
            ("merge-exempt: exempt=user-direct basis=用户说的 "
             "merger=bai0", "bai0", "缺依据指针"),
            ("merge-exempt: exempt=user-direct basis=ops#807 "
             "merger=bai0 extra=1", "bai0", "不合式"),
        ]
        for marker, author, needle in cases:
            item = merged_pr(
                title=f"[{author}] x",
                body=(f"代次：1｜执行人：{author}｜审查者：pool"
                      f"｜验收人：pool\n{marker}"),
                head_commit_message=f"[{author}] 返工")
            rows = [a for a in self.audit(item) if a.get("row")]
            self.assertEqual(len(rows), 1, marker)
            self.assertIn(needle, rows[0]["draft"], marker)
        conflict = merged_pr(
            body=("代次：1｜执行人：bai0｜审查者：pool"
                  "｜验收人：pool\nmerge-exempt: "
                  "exempt=user-direct basis=ops#807 merger=bai0"),
            merge_commit_message=(
                "Merge\n\nmerge-exempt: exempt=user-direct "
                "basis=ops#999 merger=bai0"))
        rows = [a for a in self.audit(conflict) if a.get("row")]
        self.assertEqual(len(rows), 1)
        self.assertIn("冲突", rows[0]["draft"])

    def test_exempt_marker_template_example_not_violation(self):
        # 模板示例误判定位：正文围栏代码块里的形态示例与
        # 占位符模板行不是声明，不入判读；示例加常规 verdict
        # 链与正门痕迹齐备的合入不落 decide。不合式标记
        # 单独出现但链齐正门时同样不构成违规。
        example = ("```\nmerge-exempt: exempt=user-direct "
                   "basis=<依据指针> merger=bai0 "
                   "[head=<合入头 sha 前缀>]\n```\n"
                   "merge-exempt: exempt=user-direct "
                   "basis=<依据指针> merger=bai0")
        item = self.compliant()
        item["body"] += "\n" + example
        self.assertEqual(self.audit(item), [])
        item = self.compliant()
        item["body"] += ("\nmerge-exempt: exempt=user-direct "
                         "merger=bai0")
        self.assertEqual(self.audit(item), [])
        # 真标记与示例共存：示例不与真标记冲突，照常豁免。
        from rules.mergeboard import merge_exempt_marker_line
        item = merged_pr(body=(
            "代次：1｜执行人：bai0｜审查者：pool｜验收人：pool\n"
            + example + "\n"
            + merge_exempt_marker_line("ops#807", head=HEAD)))
        actions = self.audit(item)
        self.assertFalse(any(a.get("row") for a in actions))
        self.assertTrue(any("直落豁免" in a.get("text", "")
                            for a in actions))
        # 真不合式标记且无链：照常落 decide 并专判缺环；
        # 只有示例、无链同样落 decide（示例不豁免）。
        for body, needle in (
                ("merge-exempt: exempt=user-direct merger=bai0",
                 "缺依据指针"),
                (example, "无 merge-trace")):
            item = merged_pr(body=(
                "代次：1｜执行人：bai0｜审查者：pool"
                "｜验收人：pool\n" + body))
            rows = [a for a in self.audit(item) if a.get("row")]
            self.assertEqual(len(rows), 1, body)
            self.assertIn(needle, rows[0]["draft"], body)

    def test_idempotent_and_pre_epoch(self):
        src = f"merge-audit-muse-ops-512-{HEAD[:8]}"
        rows = [{"id": 1, "owner": "pool", "state": "done",
                 "src": src, "kind": "decide", "ref": "ops#512",
                 "title": "x"}]
        self.assertEqual(self.audit(merged_pr(), rows=rows), [])
        self.assertEqual(
            self.audit(merged_pr(), ev={"archived_srcs": [src]}), [])
        pre = merged_pr(merged_at="2026-12-15T14:11:41Z")
        self.assertEqual(self.audit(pre), [])

    def test_idempotent_across_repo_rename_alias(self):
        # 板行 5988 本件形态：5930 落行时仓名 sw-2.5.1（src
        # merge-audit-sw-2.5.1-4-af87163a），已裁 done 未归档；
        # 注册表对齐改名 sword-world-2-5（板行 5935）后事件轮/
        # 全量扫描同 PR 同头重扫，旧精确串比对失效致 5983 重落。
        # 仓段全名/短名/旧别名归一短名同键：done 未归档、归档
        # src、归档行三面任一在册零重落。
        head = "af87163aeee1cdd1ed415b0b8cc13271c7610abd"
        item = merged_pr(number=4, head_sha=head,
                         merged_at="2026-12-20T22:33:57Z")
        for old_src in ("merge-audit-sw-2.5.1-4-af87163a",
                        "merge-audit-sword-world-2-5-4-af87163a",
                        "merge-audit-sw-4-af87163a"):
            done_row = [{"id": 5930, "owner": "bai4",
                         "state": "done", "src": old_src,
                         "kind": "decide", "ref": "sw#4",
                         "title": "已裁"}]
            self.assertEqual(
                self.audit(item, rows=done_row,
                           repo="sword-world-2-5"), [], old_src)
            self.assertEqual(
                self.audit(item, ev={"archived_srcs": [old_src]},
                           repo="sword-world-2-5"), [], old_src)
            self.assertEqual(
                self.audit(item, ev={"archived_rows": done_row},
                           repo="sword-world-2-5"), [], old_src)
        # 正例：真新违规（无既有行）仍落 decide，新 src 仓段用
        # 稳定短名；异号/异头的旧行不误挡本件。
        rows = [a for a in self.audit(item, repo="sword-world-2-5")
                if a.get("row")]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["row"]["src"],
                         "merge-audit-sw-4-af87163a")
        for other in ("merge-audit-sw-2.5.1-5-af87163a",
                      "merge-audit-sw-2.5.1-4-00000000"):
            rows = [a for a in self.audit(
                item, ev={"archived_srcs": [other]},
                repo="sword-world-2-5") if a.get("row")]
            self.assertEqual(len(rows), 1, other)


    def _decide_row(self, rid, state="done", owner="bai4",
                    src="", meta="", title=None, kind="decide"):
        return {"id": rid, "owner": owner, "state": state,
                "src": src, "kind": kind, "ref": "ops#512",
                "meta": meta,
                "title": title or (
                    "[决断] ops#512 合入 verdict 链对账状态"
                    "（转手），实体待非当事人裁定")}

    def test_no_rederive_when_done_decide_or_anchor(self):
        # 板行 5989 已裁态：手工转手 decide 已 done（src 非
        # merge-audit）、归档 done、裁定证据锚行，任一在位
        # 均不重派生同义 decide，只 noop 披露锚行。
        cases = [
            ([self._decide_row(5977)], None),
            ([], {"archived_rows": [self._decide_row(5977)]}),
            ([self._decide_row(
                5978, state="ready", owner="pool",
                meta="ref_anchor=evidence")], None),
        ]
        for rows, ev in cases:
            actions = self.audit(merged_pr(), rows=rows, ev=ev)
            self.assertFalse(
                any(a.get("row") for a in actions), actions)
            self.assertTrue(any(
                "防重派生" in a.get("text", "")
                for a in actions), actions)

    def test_no_rederive_while_decide_open_and_unruled_derives(self):
        # 未裁态两分：同题决断未结在办不双落；无任何覆盖行
        # 照旧落 decide 进池（真新违规不误吞）。
        open_row = self._decide_row(5977, state="doing")
        actions = self.audit(merged_pr(), rows=[open_row])
        self.assertFalse(any(a.get("row") for a in actions))
        rows = [a for a in self.audit(merged_pr())
                if a.get("row")]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["row"]["kind"], "decide")
        # 同 ref 无关决断已 done 不误吞 verdict 链违规
        unrelated = self._decide_row(
            5900, title="[决断] ops#512 标题措辞请裁")
        rows = [a for a in self.audit(
            merged_pr(), rows=[unrelated]) if a.get("row")]
        self.assertEqual(len(rows), 1)

    def test_stock_duplicate_rows_cancelled_or_disclosed(self):
        # 存量重复：已裁后再生未认领自动行自动销；已认领
        # 重复行不强销只出声；多张未结无已裁保留一张、
        # 冗余未认领自动行销，均不新落 decide。再生行 src
        # 为异头键（同键行已被幂等键挡下、不再生）。
        auto = lambda rid, state="ready", owner="pool": \
            self._decide_row(
                rid, state=state, owner=owner,
                src="merge-audit-ops-512-00000000",
                title="[决断] ops#512 合入 verdict 链对账违规")
        actions = self.audit(merged_pr(), rows=[
            self._decide_row(5977), auto(5985)])
        self.assertFalse(any(a.get("row") for a in actions))
        self.assertEqual(
            [a["done"] for a in actions
             if a.get("kind") == "row-done"], [5985])
        actions = self.audit(merged_pr(), rows=[
            self._decide_row(5977),
            auto(5987, state="doing", owner="bai8")])
        self.assertFalse(any(a.get("row") for a in actions))
        self.assertFalse(any(
            a.get("kind") == "row-done" for a in actions))
        self.assertTrue(any(
            "待让路" in a.get("text", "") for a in actions))
        actions = self.audit(merged_pr(), rows=[
            auto(5985), auto(5986)])
        self.assertFalse(any(a.get("row") for a in actions))
        self.assertEqual(
            [a["done"] for a in actions
             if a.get("kind") == "row-done"], [5986])


    def pings257_item(self, comments, trace_approvers="bai3",
                      head_commit="[bai11] 返工推头"):
        head = "525cdc218f68bdc69440b9855e842b7625d3b68f"
        return merged_pr(
            number=257, title="[bai11] flags 登记",
            body="Agent: bai11\n板行: 4559\n代次: gen=2\n审查者: pool\n",
            merged_at="2026-12-19T06:58:14Z", head_sha=head,
            head_commit_message=head_commit,
            changed_files=["flags.py"], comments=comments,
            merge_commit_message=(
                "Merge pings#257 into main\n\nmerge-trace: "
                f"head={head} merger=bai3 "
                f"approvers={trace_approvers} big=no"))

    def test_audit_archived_review_row_zero_violation(self):
        # 板行 4682 本件形态：归档审查行 4664 owner=bai3 +
        # 无署名 approve@525cdc21（只写板行号）+ trace
        # approvers=bai3——对账零违规，不落 decide。
        item = self.pings257_item([{
            "body": "/verdict approve@525cdc21 ｜ 板行 4664/gen=1，"
                    "审查者 bai3。复审通过，合入 main。",
            "created_at": "2026-12-19T06:57:59Z"}])
        arch = [{"id": 4664, "owner": "bai3", "state": "done",
                 "ref": "pings#257", "kind": "review",
                 "title": "[复审] pings#257"}]
        self.assertEqual(
            self.audit(item, ev={"archived_rows": arch},
                       repo="muse-pings"), [])
        # 对照：不给归档行则身份落空（旧误判形态），文案明示
        # 身份未知、不冒充缺 approve，仍落 decide 请裁。
        rows = [a for a in self.audit(item, repo="muse-pings")
                if a.get("row")]
        self.assertEqual(len(rows), 1)
        self.assertIn("身份未知", rows[0]["draft"])
        self.assertNotIn("缺第1审 approve", rows[0]["draft"])

    def test_audit_true_missing_and_self_approve_decide(self):
        # 真缺 approve（无任何 verdict）仍落 decide 且文案
        # 明示缺审；作者自审（归档行 owner=作者）不计数。
        arch = [{"id": 4664, "owner": "bai11", "state": "done",
                 "ref": "pings#257", "kind": "review", "title": "x"}]
        for comments in (
                [],
                [{"body": "/verdict approve@525cdc21 ｜ 板行 4664",
                  "created_at": "2026-12-19T06:57:59Z"}]):
            item = self.pings257_item(comments)
            rows = [a for a in self.audit(
                item, ev={"archived_rows": arch}, repo="muse-pings")
                if a.get("row")]
            self.assertEqual(len(rows), 1, comments)
            self.assertEqual(rows[0]["row"]["kind"], "decide")
            self.assertIn("缺第1审 approve", rows[0]["draft"])

    def test_audit_head_pusher_archived_row(self):
        # 推头者同口径：头提交无署名只写板行 4650，归档行
        # owner=bai3——推头者=bai3，其 approve 不计数（推头者
        # 自审），对账落 decide；只查活板则推头者未知误放行。
        item = self.pings257_item(
            [{"body": "[bai3] 通过\n/verdict approve@525cdc21",
              "created_at": "2026-12-19T06:57:59Z"}],
            head_commit="同步 main 解冲突（板行 4650）")
        arch = [{"id": 4650, "owner": "bai3", "state": "done",
                 "ref": "pings#257", "kind": "work", "title": "x"}]
        rows = [a for a in self.audit(
            item, ev={"archived_rows": arch}, repo="muse-pings")
            if a.get("row")]
        self.assertEqual(len(rows), 1)
        self.assertIn("缺第1审 approve", rows[0]["draft"])


    def pings209_item(self, comments, trace_approvers="bai6",
                      big="no", changed=None):
        head = "85044320d38b17602bed8fdd98551900363e6407"
        return merged_pr(
            number=209, title="[bai11] wholeskip 去重",
            body="Agent: bai11\n板行: 4062\n代次: gen=2\n"
                 "审查者: pool\n",
            merged_at="2026-12-18T01:02:41Z", head_sha=head,
            head_commit_message="[bai11] wholeskip 去重",
            changed_files=changed or ["wholeskip.py"],
            comments=comments,
            merge_commit_message=(
                "Merge pings#209 into main\n\nmerge-trace: "
                f"head={head} merger=bai6 "
                f"approvers={trace_approvers} big={big}"))

    def test_audit_citation_row_not_approver_pings209(self):
        # 板行 4725 本件形态：无署名 verdict 首引裁定行
        # 4061（owner bai10）＋署名语境审查行 4064
        # （owner bai6），另有 bai6 署名 verdict，trace
        # approvers=bai6——对账零违规，不误认 bai10。
        arch = [
            {"id": 4061, "owner": "bai10", "state": "done",
             "ref": "ops#560", "kind": "decide", "title": "x"},
            {"id": 4064, "owner": "bai6", "state": "done",
             "ref": "pings#209", "kind": "review",
             "title": "[审] pings#209"}]
        comments = [
            {"body": "/verdict approve@85044320 ｜ 按 "
                     "by940528-sudo/muse-ops#560 板行 4061 "
                     "裁定六条逐项核对通过。\n\n审查记录"
                     "（bai6，板行 4064，审头 85044320）："
                     "通过。",
             "created_at": "2026-12-18T01:01:49Z"},
            {"body": "/verdict approve@85044320 ｜ 同前条。\n\n"
                     "Agent: bai6",
             "created_at": "2026-12-18T01:02:30Z"}]
        self.assertEqual(
            self.audit(self.pings209_item(comments),
                       ev={"archived_rows": arch},
                       repo="muse-pings"), [])

    def test_audit_big_citation_row_no_second_review(self):
        # 板行 4725 大件形态：真一审 bai8 署名 approve，
        # 另一无署名 approve 只引裁定行 4061（owner
        # bai10）——bai10 不凑第二审，对账落 decide。
        arch = [{"id": 4061, "owner": "bai10", "state": "done",
                 "ref": "ops#560", "kind": "decide",
                 "title": "x"}]
        comments = [
            {"body": "[bai8] 通过\n/verdict approve@85044320",
             "created_at": "2026-12-18T01:01:49Z"},
            {"body": "/verdict approve@85044320 ｜ 按板行 "
                     "4061 裁定通过。",
             "created_at": "2026-12-18T01:02:30Z"}]
        item = self.pings209_item(
            comments, trace_approvers="bai8,bai10", big="yes",
            changed=["team"])
        rows = [a for a in self.audit(
            item, ev={"archived_rows": arch},
            repo="muse-pings") if a.get("row")]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["row"]["kind"], "decide")

    def test_audit_citation_only_true_missing_decide(self):
        # 板行 4725：只有引用行 verdict、无真 approve——
        # 身份未知不计数，仍落 decide（不因引用行放行）。
        arch = [{"id": 4061, "owner": "bai10", "state": "done",
                 "ref": "ops#560", "kind": "decide",
                 "title": "x"}]
        comments = [{"body": "/verdict approve@85044320 ｜ "
                             "按板行 4061 裁定通过。",
                     "created_at": "2026-12-18T01:01:49Z"}]
        rows = [a for a in self.audit(
            self.pings209_item(comments,
                               trace_approvers="bai10"),
            ev={"archived_rows": arch}, repo="muse-pings")
            if a.get("row")]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["row"]["kind"], "decide")
        self.assertIn("身份未知", rows[0]["draft"])


class CarrierAuditTest(unittest.TestCase):
    """板行 8993：superseded/union 被并 PR 载体识别。
    正例取 by940528-sudo/muse-pings#444/#446 实证形态
    （板行 8987 裁定）：被并 PR 头为 union 载体头父提交、
    其 merge_commit_sha 等于载体头、载体双审 approve 后
    正门合入带 merge-trace。反例逐项抽掉一份证据，
    fail-closed 照旧落 decide。"""

    OWN_HEAD = "6631503e4c24b92bcaad1b5253e0509a02fc18b8"
    CARRIER_HEAD = "15f9ff3993d79700643956f43c1657c91f6dfc84"
    CARRIER_MERGE = "998fa34dfa4128404b7d2a00457cfb5dae8bc310"
    FLAGS_HEAD = "80a21a639a4de954a72b8f6df78bdf5a5a129e7f"

    def pair(self):
        own = merged_pr(
            number=444, title="[bai13] mech-gates 瘦身",
            body="代次：2｜执行人：bai13｜审查者：pool"
                 "｜验收人：pool",
            merged_at="2026-12-23T20:48:06Z",
            head_sha=self.OWN_HEAD,
            head_commit_message="[bai13] 瘦身",
            head_commit_parents=["47f89f0e" + "0" * 32],
            merge_commit_sha=self.CARRIER_HEAD,
            merge_commit_parents=[self.FLAGS_HEAD,
                                  self.OWN_HEAD],
            merge_commit_message="Merge branch work/bai13",
            changed_files=["team"],
            comments=[{"body": "[bai10] 内容通过、checks 红"
                               "\n/verdict changes head="
                               + self.OWN_HEAD[:8],
                       "created_at": "2026-12-23T19:51:41Z"}])
        carrier = merged_pr(
            number=446, title="[bai4] flags 修复 union",
            body="代次：1｜执行人：bai4｜审查者：pool"
                 "｜验收人：pool",
            merged_at="2026-12-23T20:48:04Z",
            head_sha=self.CARRIER_HEAD,
            head_commit_message="[bai4] union 合并",
            head_commit_parents=[self.FLAGS_HEAD,
                                 self.OWN_HEAD],
            merge_commit_sha=self.CARRIER_MERGE,
            merge_commit_parents=["f70dd178" + "0" * 32,
                                  self.CARRIER_HEAD],
            merge_commit_message=(
                "Merge pings#446 into main\n\nmerge-trace: "
                f"head={self.CARRIER_HEAD} merger=bai14 "
                "approvers=bai11,bai14 big=yes"),
            changed_files=["spec/协作规范.md"],
            comments=[
                {"body": "[bai11] 通过\n/verdict approve head="
                         + self.CARRIER_HEAD[:8],
                 "created_at": "2026-12-23T20:39:16Z"},
                {"body": "[bai14] 复核通过\n/verdict approve "
                         "head=" + self.CARRIER_HEAD[:8],
                 "created_at": "2026-12-23T20:47:27Z"}])
        return own, carrier

    def audit_many(self, items):
        return CA.reconcile_merged_verdict_audit(
            "muse-pings", {"merged_prs": items}, [], {})

    def own_rows(self, actions):
        return [a for a in actions if a.get("row")
                and a["row"]["ref"] == "pings#444"]

    def test_union_superseded_carrier_noop_no_decide(self):
        own, carrier = self.pair()
        actions = self.audit_many([own, carrier])
        self.assertFalse(any(a.get("row") for a in actions))
        self.assertTrue(any(
            "知悉" in a.get("text", "")
            and "pings#444" in a["text"]
            and "pings#446" in a["text"]
            and self.CARRIER_HEAD[:8] in a["text"]
            and self.CARRIER_MERGE[:8] in a["text"]
            and "bai11" in a["text"]
            and "bai14" in a["text"]
            and "不落 decide" in a["text"]
            for a in actions), actions)

    def test_direct_merge_no_carrier_still_decide(self):
        own, _carrier = self.pair()
        rows = self.own_rows(self.audit_many([own]))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["row"]["kind"], "decide")

    def test_carrier_evidence_gaps_fail_closed(self):
        # 逐项抽证据：载体无 trace／trace 头不符／approvers
        # 与载体链不符／本头非载体头祖先／merge_commit_sha
        # 不指向载体／载体合入时刻窗外——照旧落 decide。
        def no_trace(own, carrier):
            carrier["merge_commit_message"] = \
                "Merge pings#446 into main"

        def trace_head_mismatch(own, carrier):
            carrier["merge_commit_message"] = carrier[
                "merge_commit_message"].replace(
                    self.CARRIER_HEAD, "c" * 40)

        def approvers_mismatch(own, carrier):
            carrier["merge_commit_message"] = carrier[
                "merge_commit_message"].replace(
                    "bai11,bai14", "bai11,bai9")

        def head_not_ancestor(own, carrier):
            carrier["head_commit_parents"] = [
                self.FLAGS_HEAD, "e" * 40]
            own["merge_commit_parents"] = [
                self.FLAGS_HEAD, "e" * 40]

        def merge_sha_not_carrier(own, carrier):
            own["merge_commit_sha"] = "d" * 40

        def carrier_outside_window(own, carrier):
            own["merged_at"] = "2026-12-25T20:48:06Z"

        for mutate in (no_trace, trace_head_mismatch,
                       approvers_mismatch, head_not_ancestor,
                       merge_sha_not_carrier,
                       carrier_outside_window):
            with self.subTest(mutate=mutate.__name__):
                own, carrier = self.pair()
                mutate(own, carrier)
                rows = self.own_rows(
                    self.audit_many([own, carrier]))
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["row"]["kind"],
                                 "decide")

    def test_exempt_carrier_noop_no_decide(self):
        # 载体走有效豁免痕迹合入：同样降知悉并明示 exempt。
        own, carrier = self.pair()
        carrier["comments"] = []
        carrier["merge_commit_message"] = (
            "Merge pings#446 into main\n\nmerge-trace: "
            f"head={self.CARRIER_HEAD} merger=bai0 "
            "approvers=- big=yes exempt=user-direct "
            "basis=ops#525")
        actions = self.audit_many([own, carrier])
        self.assertFalse(self.own_rows(actions))
        self.assertTrue(any(
            "pings#446" in a.get("text", "")
            and "exempt=user-direct" in a["text"]
            for a in actions), actions)

    def test_carrier_of_carrier_chain_noop(self):
        # union 再被 union 并入：中间载体无 trace、其
        # merge_commit_sha 指向终载体头，递归识别终载体
        # 合规链后降知悉，文案明示经中间载体。
        own, mid = self.pair()
        ult_head = "a1" * 20
        ult_merge = "b2" * 20
        mid["merge_commit_sha"] = ult_head
        mid["merge_commit_parents"] = ["f0" * 20,
                                       self.CARRIER_HEAD]
        mid["merge_commit_message"] = "Merge branch union2"
        ult = merged_pr(
            number=447, title="[bai5] union2",
            body="代次：1｜执行人：bai5｜审查者：pool"
                 "｜验收人：pool",
            merged_at="2026-12-23T20:48:05Z",
            head_sha=ult_head,
            head_commit_message="[bai5] union2",
            head_commit_parents=["f0" * 20,
                                 self.CARRIER_HEAD],
            merge_commit_sha=ult_merge,
            merge_commit_parents=["f70dd178" + "0" * 32,
                                  ult_head],
            merge_commit_message=(
                "Merge pings#447 into main\n\nmerge-trace: "
                f"head={ult_head} merger=bai14 "
                "approvers=bai11,bai14 big=yes"),
            changed_files=["spec/协作规范.md"],
            comments=[
                {"body": "[bai11] 通过\n/verdict approve head="
                         + ult_head[:8],
                 "created_at": "2026-12-23T20:40:00Z"},
                {"body": "[bai14] 复核\n/verdict approve head="
                         + ult_head[:8],
                 "created_at": "2026-12-23T20:47:30Z"}])
        actions = self.audit_many([own, mid, ult])
        self.assertFalse(any(a.get("row") for a in actions),
                         actions)
        self.assertTrue(any(
            "pings#447" in a.get("text", "")
            and "经载体 pings#446" in a["text"]
            for a in actions), actions)


class CarrierFactsTest(unittest.TestCase):
    """载体关系事实两路同形：REST 与 GraphQL 快照的
    merged_prs 均带 merge_commit_sha 与头/merge commit
    父链，值一致。"""

    NOW = 1798070400  # 2026-12-24T00:00:00Z 前后
    OWN = CarrierAuditTest.OWN_HEAD
    CARRIER = CarrierAuditTest.CARRIER_HEAD
    FLAGS = CarrierAuditTest.FLAGS_HEAD

    def _rest_snapshot(self):
        def api(method, repo, path):
            if "issues?state=open" in path:
                return 200, []
            if "issues?state=closed" in path:
                return 200, [{
                    "number": 444, "title": "[bai13] x",
                    "body": "代次：2｜执行人：bai13"
                            "｜审查者：pool｜验收人：pool",
                    "created_at": "2026-12-23T19:00:00Z",
                    "updated_at": "2026-12-23T20:48:06Z",
                    "pull_request": {
                        "merged_at": "2026-12-23T20:48:06Z"}}]
            if path == "pulls/444":
                return 200, {
                    "head": {"sha": self.OWN, "ref": "work/x"},
                    "base": {"ref": "main"},
                    "merge_commit_sha": self.CARRIER}
            if path == f"commits/{self.OWN}":
                return 200, {
                    "commit": {"message": "[bai13] x",
                               "committer": {
                                   "date":
                                   "2026-12-23T19:30:00Z"}},
                    "parents": [{"sha": "47f89f0e" + "0" * 32}]}
            if path == f"commits/{self.CARRIER}":
                return 200, {
                    "commit": {"message": "Merge branch x"},
                    "parents": [{"sha": self.FLAGS},
                                {"sha": self.OWN}]}
            if path.startswith("pulls/444/files"):
                return 200, [{"filename": "team"}]
            if path.startswith("issues/444/comments"):
                return 200, []
            return 404, {}
        return gh.XRepoSource(api=api).build_snapshot(
            repos=("muse-pings",), now=self.NOW)

    def _gql_snapshot(self):
        def conn(nodes):
            return {"totalCount": len(nodes),
                    "pageInfo": {"hasNextPage": False,
                                 "endCursor": None},
                    "nodes": nodes}

        def graphql(query, variables=None):
            if "closedPrs:" in query:
                nodes = [{
                    "id": "P444", "number": 444,
                    "title": "[bai13] x",
                    "body": "代次：2｜执行人：bai13"
                            "｜审查者：pool｜验收人：pool",
                    "createdAt": "2026-12-23T19:00:00Z",
                    "updatedAt": "2026-12-23T20:48:06Z",
                    "mergedAt": "2026-12-23T20:48:06Z",
                    "closedAt": "2026-12-23T20:48:06Z",
                    "baseRefName": "main",
                    "headRefOid": self.OWN,
                    "commits": {"nodes": [{"commit": {
                        "committedDate":
                        "2026-12-23T19:30:00Z",
                        "message": "[bai13] x",
                        "parents": {"nodes": [
                            {"oid": "47f89f0e" + "0" * 32}]}}}]},
                    "mergeCommit": {
                        "oid": self.CARRIER,
                        "message": "Merge branch x",
                        "parents": {"nodes": [
                            {"oid": self.FLAGS},
                            {"oid": self.OWN}]}},
                    "files": {"totalCount": 1,
                              "nodes": [{"path": "team"}]},
                    "comments": conn([])}]
                return 200, {"data": {"repository": {
                    "closedPrs": conn(nodes)}}}
            for name in ("openIssues", "closedIssues",
                         "openPrs"):
                if name + ":" in query:
                    return 200, {"data": {"repository": {
                        name: conn([])}}}
            return 400, {"errors": [{"message": "unknown"}]}

        def api(method, repo, path):
            return 404, {}
        return gh.XRepoSource(api=api, graphql=graphql)\
            .build_snapshot(repos=("muse-pings",),
                            now=self.NOW)

    def test_rest_and_graphql_carrier_facts_same_shape(self):
        rest = self._rest_snapshot()["muse-pings"][
            "merged_prs"][0]
        gql = self._gql_snapshot()["muse-pings"][
            "merged_prs"][0]
        for item in (rest, gql):
            self.assertEqual(item["merge_commit_sha"],
                             self.CARRIER)
            self.assertEqual(item["head_commit_parents"],
                             ["47f89f0e" + "0" * 32])
            self.assertEqual(item["merge_commit_parents"],
                             [self.FLAGS, self.OWN])
        for key in ("head_sha", "merge_commit_sha",
                    "merge_commit_message",
                    "head_commit_parents",
                    "merge_commit_parents", "changed_files"):
            self.assertEqual(rest[key], gql[key], key)


class TeamMergeTest(unittest.TestCase):
    def run_merge(self, fact, me="bai1", snapshot="fact",
                  live="fact", live_calls=None, board=None,
                  reg_text=None, ref="ops#512",
                  board_unknown=False, **kw):
        calls = []
        snap = (fact, "") if snapshot == "fact" else snapshot

        def fake_live(norm, rows):
            if live_calls is not None:
                live_calls.append(norm)
            if live == "fact":
                return dict(fact, checks=[], checks_error="",
                            mergeable=True,
                            mergeable_state="clean",
                            draft=False), ""
            return live

        def fake_api(method, repo, path, body=None):
            calls.append((method, path, body))
            if path.startswith("contents/"):
                if reg_text is not None and "README" in path:
                    import base64
                    return 200, {"sha": "readme1", "content":
                                 base64.b64encode(
                                     reg_text.encode()).decode()}
                return 200, {"sha": "oldblob1"}
            if path == "git/ref/heads/main":
                return 200, {"object": {"sha": "base1111"}}
            if path == "git/commits/base1111":
                return 200, {"tree": {"sha": "tree0000"}}
            if path.startswith("git/trees/tree0000"):
                return 200, {"tree": [
                    {"path": "sw25/foundation/manifest.json",
                     "mode": "100644", "type": "blob",
                     "sha": "oldblob1"},
                    {"path": "sw25/foundation/CHANGELOG.md",
                     "mode": "100644", "type": "blob",
                     "sha": "oldblob1"}]}
            if (method, path) == ("POST", "git/trees"):
                return 201, {"sha": "tree1111"}
            if (method, path) == ("POST", "git/commits"):
                return 201, {"sha": "sync1111"}
            if method == "PATCH" and path.startswith("git/refs/"):
                return 200, {}
            if method == "PUT":
                return 200, {"merged": True, "sha": "abc123"}
            if method == "DELETE":
                return 204, {}
            if path.startswith("branches/"):
                return 404, {}
            return 200, {"merged": True,
                         "merged_at": "2026-12-15T15:00:00Z"}

        with mock.patch.object(team, "begin", return_value=NOW), \
                mock.patch.object(gh.entity, "pr_review_facts_detail",
                                  return_value=snap), \
                mock.patch.object(team, "_merge_live_facts",
                                  side_effect=fake_live), \
                mock.patch.object(team.transport, "call_api",
                                  side_effect=fake_api), \
                mock.patch.object(
                    team, "BEGIN_INFO",
                    {"rows_at_begin": board or [],
                     "board_unknown": board_unknown}):
            rc = team.cmd_merge(me, ref, **kw)
        return rc, calls

    def test_claim_merge_ready_pass_identity_rows(self):
        # 板行 4682：claim/merge/ready 三现查面统一传
        # _identity_rows（活板＋归档并集），不只传活板。
        sentinel = [{"id": 4664, "owner": "bai3"}]
        seen = {}

        def fake_facts(api, ref, rows=None, **kw):
            seen[ref] = rows if rows is not None \
                else kw.get("board_rows")
            return pr(changed_files=["team"], author="bai11",
                      head_pusher="bai11", verdicts=[]), ""

        with mock.patch.object(team, "_identity_rows",
                               return_value=sentinel), \
                mock.patch.object(gh.entity, "pr_review_facts_detail",
                                  side_effect=fake_facts):
            team._CLAIM_FRESH_CACHE.clear()
            self.assertIsNone(team._claim_fresh_block(
                "bai9", "pings#257",
                {"kind": "review", "id": "x", "subtype": "review",
                 "head_sha": HEAD}, []))
        self.assertIs(seen["pings#257"], sentinel)
        seen.clear()
        def fake_live(norm, rows):
            seen[norm] = rows
            return pr(changed_files=["team"], author="bai11",
                      head_pusher="bai11", verdicts=[],
                      checks=[], mergeable=True,
                      mergeable_state="clean", draft=False), ""

        with mock.patch.object(team, "begin", return_value=NOW), \
                mock.patch.object(team, "_identity_rows",
                                  return_value=sentinel), \
                mock.patch.object(team, "_merge_live_facts",
                                  side_effect=fake_live), \
                mock.patch.object(gh.entity, "pr_review_facts_detail",
                                  side_effect=fake_facts):
            self.assertEqual(
                team.cmd_merge("bai3", "pings#257", dry_run=True), 1)
        self.assertIs(seen["pings#257"], sentinel)
        seen.clear()

        def fake_ready(api, ref, board_rows=None):
            seen[ref] = board_rows
            return {"not_pr": True}, ""

        with mock.patch.object(team, "read_state",
                               return_value=([], {}, {}, {})), \
                mock.patch.object(team, "_identity_rows",
                                  return_value=sentinel), \
                mock.patch.object(gh.entity, "pr_readiness_facts_detail",
                                  side_effect=fake_ready):
            self.assertEqual(team.cmd_ready("bai9", "pings#257"), 1)
        self.assertIs(seen["pings#257"], sentinel)

    def test_reject_before_merge_api(self):
        # ops#512 形态：正门拒绝，merge 接口根本不调用。
        fact = pr(verdicts=[v("changes", "bai8", sha="oldhead123")])
        rc, calls = self.run_merge(fact, me="bai8")
        self.assertEqual(rc, 1)
        self.assertFalse(any(c[0] == "PUT" for c in calls))

    def test_missing_machine_line_rejected_with_remedy(self):
        # 板行 4083 正门面：无机读行即使 approve 齐也硬拦，
        # merge 接口不调用，提示写明补行+/verdict+重跑顺序。
        fact = pr(changed_files=["team"], machine_line_valid=False,
                  verdicts=[v("approve", "bai8", at=OLD)])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc, calls = self.run_merge(fact, me="bai8")
        self.assertEqual(rc, 1)
        self.assertFalse(any(c[0] == "PUT" for c in calls))
        out = buf.getvalue()
        self.assertIn("缺有效机读行", out)
        self.assertIn("处置顺序", out)
        self.assertIn("/verdict approve", out)

    def test_gh_entity_facts_carry_machine_line(self):
        # 生产者面：gh.entity 现查把机读行判读喂进事实，
        # 缺审查者=False、模板齐=True。
        def api_for(body):
            def api(method, repo, path, body_=None):
                if path == "pulls/210":
                    return 200, {"state": "open", "title": "[bai3] x",
                                 "body": body,
                                 "base": {"ref": "main"},
                                 "head": {"sha": HEAD,
                                          "ref": "work/bai3/x",
                                          "repo": {"full_name":
                                                   repo}}}
                if "comments" in path:
                    return 200, []
                if path.startswith("commits/"):
                    return 200, {"commit": {
                        "message": "[bai3] x",
                        "committer": {"date":
                                      "2026-12-18T01:00:00Z"}}}
                if "/files" in path:
                    return 200, [{"filename": "team"}]
                return 404, {}
            return api
        fact = gh.pr_review_facts(
            api_for("> 板况：bai7 doing ｜ 板行 4070\n\n正文"),
            "pings#210", [])
        self.assertFalse(fact["machine_line_valid"])
        fact = gh.pr_review_facts(
            api_for("代次：1｜执行人：bai3｜审查者：bai7｜"
                    "验收人：pool\n\n正文"), "pings#210", [])
        self.assertTrue(fact["machine_line_valid"])
        self.assertEqual(fact["machine_line_reviewer"], "bai7")

    def test_fork_head_branch_not_deleted(self):
        # 审查建议项：fork PR 源分支不在本仓，不删同名分支。
        fact = pr(head_repo="someone/muse-ops",
                  verdicts=[v("approve", "bai8", at=OLD),
                            v("approve", "bai1", at=OLD + 60)])
        rc, calls = self.run_merge(fact, me="bai1")
        self.assertEqual(rc, 0)
        self.assertFalse(any(c[0] == "DELETE" for c in calls))

    def test_big_double_approve_merges_with_trace(self):
        fact = pr(verdicts=[v("approve", "bai8", at=OLD),
                            v("approve", "bai1", at=OLD + 60)])
        rc, calls = self.run_merge(fact, me="bai1")
        self.assertEqual(rc, 0)
        put = [c for c in calls if c[0] == "PUT"][0]
        self.assertIn("merge-trace:", put[2]["commit_message"])
        self.assertIn("merger=bai1", put[2]["commit_message"])
        self.assertTrue(any(c[0] == "DELETE" for c in calls))


    # world 快照未收录/滞后时 API 现读兜底（板行 5865，
    # 实证 pings#329 正门被快照滞后堵住逼出无痕直合）。
    _MISSING = (None, "pulls/512 HTTP 404: "
                "by940528-sudo/muse-ops#512 不在 world facts"
                "（generated_at=1）")

    def _general(self, **kw):
        base = dict(changed_files=["team"], author="bai4",
                    head_pusher="bai4",
                    verdicts=[v("approve", "bai1")])
        base.update(kw)
        return pr(**base)

    def test_snapshot_missing_live_chain_ok_merges(self):
        fact = self._general()
        live = (dict(fact, mergeable=True,
                     mergeable_state="clean", draft=False,
                     checks=[{"name": "mech-gates", "id": 1,
                              "status": "completed",
                              "conclusion": "success",
                              "at": "2026-12-20T21:00:00Z"}]), "")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc, calls = self.run_merge(
                fact, me="bai1", snapshot=self._MISSING, live=live)
        self.assertEqual(rc, 0)
        put = [c for c in calls if c[0] == "PUT"][0]
        self.assertIn("merge-trace:", put[2]["commit_message"])
        self.assertIn("approvers=bai1", put[2]["commit_message"])
        self.assertIn("API 现读", buf.getvalue())
        self.assertIn("checks 全过", buf.getvalue())

    def test_snapshot_missing_live_chain_incomplete_rejected(self):
        fact = self._general(verdicts=[])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc, calls = self.run_merge(
                fact, me="bai1", snapshot=self._MISSING)
        self.assertEqual(rc, 1)
        self.assertFalse(any(c[0] == "PUT" for c in calls))
        self.assertIn("缺第1审", buf.getvalue())

    def test_snapshot_missing_live_old_head_approve_rejected(self):
        fact = self._general(
            verdicts=[v("approve", "bai1", sha="oldhead123")])
        rc, calls = self.run_merge(
            fact, me="bai1", snapshot=self._MISSING)
        self.assertEqual(rc, 1)
        self.assertFalse(any(c[0] == "PUT" for c in calls))

    def test_snapshot_missing_live_checks_red_rejected(self):
        fact = self._general()
        live = (dict(fact, mergeable=True,
                     mergeable_state="clean", draft=False,
                     checks=[{"name": "mech-gates", "id": 1,
                              "status": "completed",
                              "conclusion": "failure",
                              "at": "2026-12-20T21:00:00Z"}]), "")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc, calls = self.run_merge(
                fact, me="bai1", snapshot=self._MISSING, live=live)
        self.assertEqual(rc, 1)
        self.assertFalse(any(c[0] == "PUT" for c in calls))
        self.assertIn("checks 红灯", buf.getvalue())

    def test_snapshot_missing_live_read_fails_closed(self):
        fact = self._general()
        with self.assertRaises(team.BusinessError) as cm:
            self.run_merge(fact, me="bai1",
                           snapshot=self._MISSING,
                           live=(None, "pulls/512 HTTP 403"))
        self.assertIn("不得无痕直合", str(cm.exception))
        self.assertIn("HTTP 403", str(cm.exception))

    def test_snapshot_verdict_lag_live_ok_merges(self):
        fact = self._general()
        stale = (self._general(verdicts=[]), "")
        rc, calls = self.run_merge(fact, me="bai1", snapshot=stale)
        self.assertEqual(rc, 0)
        self.assertTrue(any(c[0] == "PUT" for c in calls))

    def test_snapshot_chain_ok_no_live_read(self):
        fact = self._general()
        live_calls = []
        rc, calls = self.run_merge(fact, me="bai1",
                                   live_calls=live_calls)
        self.assertEqual(rc, 0)
        self.assertEqual(live_calls, [])

    def test_exempt_missing_basis_rejected_at_gate(self):
        # 夹具③（板行 3674）：豁免缺依据指针正门拒绝，merge
        # 接口不调用；指针不合式/类型未知/只有 basis 同拒。
        fact = pr(verdicts=[v("changes", "bai8", sha="oldhead123")])
        for kw in ({"exempt": "user-direct"},
                   {"exempt": "user-direct", "basis": ""},
                   {"exempt": "user-direct", "basis": "用户说的"},
                   {"exempt": "whatever", "basis": "ops#525"},
                   {"basis": "ops#525"}):
            rc, calls = self.run_merge(fact, me="bai0", **kw)
            self.assertEqual(rc, 1, kw)
            self.assertFalse(any(c[0] == "PUT" for c in calls), kw)

    def test_exempt_merge_with_trace(self):
        # 夹具①正门侧：链缺环（大件无 approver、合入者为作者）
        # 用户直达豁免带指针走正门合入，痕迹结构化标注豁免
        # 类型与依据指针，且可被 parse_merge_trace 读回判完整。
        fact = pr(verdicts=[v("changes", "bai8", sha="oldhead123")])
        basis = ("https://github.com/by940528-sudo/muse-trpg"
                 "/pull/410#issuecomment-7761981382")
        rc, calls = self.run_merge(
            fact, me="bai0", exempt="user-direct", basis=basis)
        self.assertEqual(rc, 0)
        put = [c for c in calls if c[0] == "PUT"][0]
        trace = D.parse_merge_trace(put[2]["commit_message"])
        self.assertEqual(trace["exempt"], "user-direct")
        self.assertEqual(trace["basis"], basis)
        self.assertEqual(trace["approvers"], [])
        self.assertTrue(D.merge_exempt_valid(trace)[0])

    def _sync_files(self, tmp):
        mf = os.path.join(tmp, "manifest.json")
        with open(mf, "w", encoding="utf-8") as f:
            f.write('{"schema-x": "v1.0"}\n')
        return [f"sw25/foundation/manifest.json={mf}"]

    def test_maintainer_sync_merge_with_trace(self):
        # 维护人型合入：链齐正门合入＋登记文件同步提交，
        # merge commit 带 sync-trace 哈希登记。
        fact = self._general()
        with tempfile.TemporaryDirectory() as tmp:
            rc, calls = self.run_merge(
                fact, me="bai1",
                sync_files=self._sync_files(tmp))
        self.assertEqual(rc, 0)
        put = [c for c in calls if c[0] == "PUT"][0]
        self.assertIn("merge-trace:", put[2]["commit_message"])
        self.assertIn("sync-trace: sw25/foundation/"
                      "manifest.json sha256=",
                      put[2]["commit_message"])
        self.assertTrue(any(
            c[0] == "PATCH" and c[1].startswith("git/refs/")
            for c in calls))

    def test_sync_rejects_non_registry_and_bad_manifest(self):
        fact = self._general()
        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "x.py")
            with open(bad, "w") as f:
                f.write("x=1\n")
            with self.assertRaises(team.BusinessError):
                self.run_merge(fact, me="bai1", sync_files=[
                    f"sw25/foundation/x.py={bad}"])
            mf = os.path.join(tmp, "manifest.json")
            with open(mf, "w") as f:
                f.write('{"a": "not-a-version"}')
            with self.assertRaises(team.BusinessError):
                self.run_merge(fact, me="bai1", sync_files=[
                    f"sw25/foundation/manifest.json={mf}"])

    def test_sync_rejects_noncanonical_and_dup_basename(self):
        # 非规范路径（空格/空段/. 段）使 sync-trace 登记
        # 读不回、重复检查可绕开；同名两件与正文至多两件
        # （manifest＋CHANGELOG 各一）口径不符，均拒绝。
        import mergegate
        with tempfile.TemporaryDirectory() as tmp:
            mf = os.path.join(tmp, "manifest.json")
            with open(mf, "w", encoding="utf-8") as f:
                f.write('{"a": "v1.0"}\n')
            for bad_path in ("a b/manifest.json",
                             "./a/manifest.json",
                             "a//manifest.json",
                             "a/./manifest.json"):
                with self.assertRaises(team.BusinessError):
                    mergegate.prepare_sync(
                        [f"{bad_path}={mf}"],
                        team.BusinessError)
            with self.assertRaises(team.BusinessError):
                mergegate.prepare_sync(
                    [f"a/manifest.json={mf}",
                     f"b/manifest.json={mf}"],
                    team.BusinessError)

    def test_sync_only_requires_registered_trace(self):
        # 历史已合入 PR 无 sync-trace 登记：补同步拒绝，
        # 不开后门。
        import mergegate
        with tempfile.TemporaryDirectory() as tmp:
            sync = mergegate.prepare_sync(
                self._sync_files(tmp), team.BusinessError)
            fact = self._general(
                state="closed",
                merged_at="2026-12-21T00:00:00Z",
                merge_commit_sha="merge111")
            calls = []

            def fake_api(method, repo, path, body=None):
                calls.append((method, path, body))
                if path == "commits/merge111":
                    return 200, {"commit": {"message":
                                             "no trace"}}
                return 200, {}

            with mock.patch.object(
                    mergegate.transport, "call_api",
                    side_effect=fake_api):
                with self.assertRaises(team.BusinessError):
                    mergegate.apply_sync_only(
                        "bai1", "sw#9", "sword-world-2-5", 9,
                        fact, sync, team.BusinessError)
            self.assertFalse(any(c[0] == "PUT" for c in calls))


class ArchivedLiveEntryTest(unittest.TestCase):
    """板行 3758 回归：归档后零重落须在 live 入口层成立，
    不只 reconcile_merged_verdict_audit 单元层（旧夹具手工注入
    archived_srcs，漏了 main() 只给 schedule/comment 载入
    归档集、事件轮对账 ev 无 archived_srcs 的整类失效，
    实证 3751-3755 与归档行同 src 重落）。
    五类对账入口（schedule 扫描＋pr-opened/pr-closed/
    pr-merged/issue-closed 事件轮）同判据：已归档 src 的
    违规零落行（负例），未归档的新违规仍落 decide（正例）。
    板行 3760/3764 补：多次归档后同 src 零重落——同一 src
    先后三行 done 归档（3568->3754->3759 形态）及另两件
    同 src 多次归档（3598->3752->3761、3604->3751->3762
    形态）在五类入口仍零重落，不因归档次数/件数失效。
    """

    HDR = ("id\towner\tstate\tblocked_by\tlease_until\tgen\t"
           "ref\ttitle\tupdated\tkind\tsrc\tdue\tholder\tmeta\t"
           "branch\tnext\two\n")

    def _root(self, tmp):
        for d in ("board", "board-archive", "stamps"):
            os.makedirs(os.path.join(tmp, d))
        with open(os.path.join(tmp, "board", "1.tsv"), "w",
                  encoding="utf-8") as f:
            f.write(self.HDR)
            f.write("1\tbai3\tdoing\t\t\t1\tops#1\t在办\t"
                    f"{NOW}\t\t\t\t\t\t\t\t\n")
        # 多次归档：每件 src 各有三行 done 归档（原裁/重复裁/
        # 再落裁），归档集须整类挡住第四次重落（3760/3764）。
        archived = [
            (3568, 512, HEAD), (3754, 512, HEAD), (3759, 512, HEAD),
            (3598, 515, "e" * 40), (3752, 515, "e" * 40),
            (3761, 515, "e" * 40),
            (3604, 516, "f" * 40), (3751, 516, "f" * 40),
            (3762, 516, "f" * 40),
        ]
        for rid, num, head in archived:
            src = f"merge-audit-muse-ops-{num}-{head[:8]}"
            with open(os.path.join(tmp, "board-archive",
                                   f"{rid}.tsv"), "w",
                      encoding="utf-8") as f:
                f.write(self.HDR)
                f.write(f"{rid}\tbai8\tdone\t\t\t2\tops#{num}\t"
                        f"已裁\t{NOW}\tdecide\t{src}\t\t\t\t\t\t\n")
        # 归档集读 archive 孤儿分支（ops#658 fail-closed）：
        # 夹具建真 git 仓，board-archive 落 archive 分支。
        def git(*args):
            subprocess.run(["git", "-C", tmp] + list(args),
                           check=True, capture_output=True)
        git("init", "-q", "-b", "main")
        git("config", "user.email", "t@t")
        git("config", "user.name", "t")
        git("add", "board", "stamps")
        git("commit", "-qm", "board")
        git("checkout", "-q", "--orphan", "archive")
        git("rm", "-q", "-rf", "--ignore-unmatch", "board", "stamps")
        git("add", "board-archive")
        git("commit", "-qm", "archive")
        git("checkout", "-q", "main")
        git("remote", "add", "origin", tmp)
        git("fetch", "-q", "origin",
            "+refs/heads/archive:refs/remotes/origin/archive")
        return tmp

    def _events(self, xrepo):
        repo = {"name": "muse-pings",
                "full_name": "by940528-sudo/muse-pings"}

        def pr(action, merged):
            return ("pull_request", {
                "action": action, "repository": repo,
                "xrepo": xrepo,
                "pull_request": {
                    "number": 999, "state": "closed" if merged
                    else "open", "merged": merged,
                    "title": "[bai3] 触发事件", "body": "",
                    "head": {"sha": "d" * 40},
                    "base": {"ref": "main"},
                    "user": {"login": "by940528-sudo"}}})

        return [
            ("schedule", {"repository": repo, "xrepo": xrepo,
                          "transfer_files": []}),
            pr("opened", False),
            pr("closed", False),
            pr("closed", True),
            ("issues", {"action": "closed", "repository": repo,
                        "xrepo": xrepo,
                        "issue": {"number": 999, "body": ""}}),
        ]

    def _run(self, root, event_name, payload):
        path = os.path.join(root, "event.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = CR.main([
                "--event-name", event_name,
                "--event-file", path,
                "--board-dir", os.path.join(root, "board"),
                "--stamps-dir", os.path.join(root, "stamps"),
                "--now", str(NOW), "--dry-run"])
        self.assertEqual(rc, 0)
        return out.getvalue()

    def test_archived_src_no_reland_all_entries_new_still_lands(self):
        # 三件均已多次归档（512/515/516 形态），零重落
        archived_items = [
            merged_pr(),
            merged_pr(number=515, head_sha="e" * 40,
                      title="[bai12] 已裁件"),
            merged_pr(number=516, head_sha="f" * 40,
                      title="[bai12] 已裁件"),
        ]
        new_item = merged_pr(number=513, head_sha="c" * 40,
                             title="[bai4] 新违规")
        for items, want in ((archived_items, 0),
                            (archived_items + [new_item], 1)):
            xrepo = {"muse-ops": {
                "merged_prs": items, "open_prs": [],
                "closed_prs": []}}
            for event_name, payload in self._events(xrepo):
                with tempfile.TemporaryDirectory() as tmp:
                    out = self._run(self._root(tmp), event_name,
                                    payload)
                hits = [ln for ln in out.splitlines()
                        if "verdict 链对账违规落 decide" in ln]
                self.assertEqual(
                    len(hits), want,
                    f"{event_name} items={len(items)}: {hits}")
                if want:
                    self.assertIn("ops#513", hits[0])



class MergeBoardGateTest(unittest.TestCase):
    """板行 6095（6094 裁定，sw#11 形态）：待复核未终局与
    维护人型合入由板行/登记面派生拦截，不认 big 自报。"""

    def sw_fact(self, **kw):
        base = dict(repo="by940528-sudo/sword-world-2-5",
                    number=11, author="bai9", head_pusher="bai9",
                    base_ref="sw25-convert-v1",
                    changed_files=[
                        "sw25/foundation/app-data-model-mapping.md"],
                    verdicts=[v("approve", "bai10")])
        base.update(kw)
        return pr(**base)

    def board(self, second_state="doing"):
        return [
            {"id": 6084, "owner": "bai10", "state": "done",
             "ref": "sw#11", "kind": "review",
             "title": "[审] sw#11 mapping v1.1"},
            {"id": 6088, "owner": "bai13", "state": second_state,
             "ref": "ops#798", "kind": "review",
             "title": "[复核] sw#11 mapping v1.1（复核通过后"
                      "维护人合入同步 manifest/CHANGELOG）"},
        ]

    REG = ("# foundation\n\n- 维护人：bai2（地基期维护人 "
           "bai11，移交留痕）\n- 提案路径：审查者：bai11"
           "（维护人）\n")

    def test_registration_parse_ignores_template(self):
        self.assertEqual(
            MB.maintainer_from_registration(self.REG), "bai2")
        self.assertIsNone(MB.maintainer_from_registration(
            "审查者：bai11（维护人）"))

    def test_sw11_shape_blocked_both_gates(self):
        # 合入时点形态：一审 bai10 approve、复核 6088 未
        # 终局、登记维护人 bai2、合入者 bai10 自报一般件。
        gate = MB.merge_board_gate(
            self.sw_fact(), self.board(), merger="bai10",
            registrations={"sw25/foundation": "bai2"},
            approvers=["bai10"])
        self.assertFalse(gate["ok"])
        self.assertTrue(gate["derived_big"])
        self.assertTrue(gate["maintainer_type"])
        self.assertEqual(gate["pending_second"], [6088])
        self.assertTrue(any("6088" in m and "未终局" in m
                            for m in gate["missing"]))
        self.assertTrue(any("登记维护人 bai2" in m
                            for m in gate["missing"]))

    def test_maintainer_after_second_done_passes(self):
        gate = MB.merge_board_gate(
            self.sw_fact(), self.board(second_state="done"),
            merger="bai2",
            registrations={"sw25/foundation": "bai2"},
            approvers=["bai10", "bai13", "bai2"])
        self.assertTrue(gate["ok"], gate["missing"])

    def test_maintainer_without_own_verdict_blocked(self):
        gate = MB.merge_board_gate(
            self.sw_fact(), self.board(second_state="done"),
            merger="bai2",
            registrations={"sw25/foundation": "bai2"},
            approvers=["bai10", "bai13"])
        self.assertFalse(gate["ok"])
        self.assertTrue(any("维护人 bai2" in m
                            for m in gate["missing"]))

    def test_registration_unknown_fail_closed(self):
        gate = MB.merge_board_gate(
            self.sw_fact(), self.board(second_state="done"),
            merger="bai2",
            registrations={"sw25/foundation": None},
            approvers=["bai10", "bai2"])
        self.assertFalse(gate["ok"])
        self.assertTrue(any("登记面" in m
                            for m in gate["missing"]))

    def test_pending_second_blocks_general_pr(self):
        # 非 foundation 一般件：同 PR 复核行未终局同样拦，
        # 不靠改动面判 big。
        fact = pr(changed_files=["team"], author="bai1",
                  head_pusher="bai1",
                  verdicts=[v("approve", "bai2")])
        board = [{"id": 7001, "owner": "bai3", "state": "ready",
                  "ref": "ops#512", "kind": "review",
                  "title": "[复核] ops#512"}]
        gate = MB.merge_board_gate(
            fact, board, merger="bai2", registrations={},
            approvers=["bai2"])
        self.assertFalse(gate["ok"])
        self.assertFalse(gate["maintainer_type"])
        board[0]["state"] = "done"
        gate = MB.merge_board_gate(
            fact, board, merger="bai2", registrations={},
            approvers=["bai2"])
        self.assertTrue(gate["ok"], gate["missing"])

    def test_cmd_merge_sw11_shape_no_merge_api(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc, calls = TeamMergeTest().run_merge(
                self.sw_fact(), me="bai10", board=self.board(),
                reg_text=self.REG, ref="sw#11")
        self.assertEqual(rc, 1)
        self.assertFalse(any(c[0] == "PUT" for c in calls))
        out = buf.getvalue()
        self.assertIn("6088", out)
        self.assertIn("登记维护人 bai2", out)

    def test_board_unknown_fail_closed(self):
        # 板面未知（None）≠板面为空：派生门报缺环，
        # 一般件待复核拦截不被空板静默绕过。
        fact = pr(changed_files=["team"], author="bai1",
                  head_pusher="bai1",
                  verdicts=[v("approve", "bai2")])
        gate = MB.merge_board_gate(
            fact, None, merger="bai2", registrations={},
            approvers=["bai2"])
        self.assertFalse(gate["ok"])
        self.assertTrue(gate["derived_big"])
        self.assertTrue(any("板面未知" in m
                            for m in gate["missing"]))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc, calls = TeamMergeTest().run_merge(
                fact, me="bai2", board_unknown=True)
        self.assertEqual(rc, 1)
        self.assertFalse(any(c[0] == "PUT" for c in calls))
        self.assertIn("板面未知", buf.getvalue())

    def test_second_done_still_derived_big(self):
        # 复核行 done 后 derived_big 不回落：trace
        # big=yes，新头仅一审 approve 不得合入，双审
        # 齐且合入者为第二审者才放行。
        board = [{"id": 7001, "owner": "bai3",
                  "state": "done", "ref": "ops#512",
                  "kind": "review",
                  "title": "[复核] ops#512"}]
        fact = pr(changed_files=["team"], author="bai1",
                  head_pusher="bai1",
                  verdicts=[v("approve", "bai2")])
        gate = MB.merge_board_gate(
            fact, board, merger="bai2", registrations={},
            approvers=["bai2"])
        self.assertTrue(gate["ok"], gate["missing"])
        self.assertTrue(gate["derived_big"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc, calls = TeamMergeTest().run_merge(
                fact, me="bai2", board=board)
        self.assertEqual(rc, 1)
        self.assertFalse(any(c[0] == "PUT" for c in calls))
        self.assertIn("缺第二审", buf.getvalue())
        fact2 = pr(changed_files=["team"], author="bai1",
                   head_pusher="bai1",
                   verdicts=[v("approve", "bai2", at=OLD),
                             v("approve", "bai3",
                               at=OLD + 60)])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc, calls = TeamMergeTest().run_merge(
                fact2, me="bai3", board=board, dry_run=True)
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertIn("big=yes", buf.getvalue())

    def test_title_mention_not_maintainer_type(self):
        # 板行 6604（ops#801 裁定，6568/sw#56 形态）：标题
        # 正文提及他行「维护人合入行/维护人型/foundation」
        # 字样只是提及，不派生维护人分类；该行 done 后亦
        # 不得残留分类致登记判不准死锁。
        fact = pr(changed_files=["sw25/magic/magic.json"],
                  author="bai8", head_pusher="bai8",
                  verdicts=[v("approve", "bai9")])
        for state in ("doing", "done"):
            board = [{"id": 6568, "owner": "bai9",
                      "state": state, "ref": "ops#512",
                      "kind": "review",
                      "title": "[复核] ops#512 本PR一审，"
                               "维护人合入行6560 与维护人型、"
                               "foundation 字样仅提及"}]
            gate = MB.merge_board_gate(
                fact, board, merger="bai9", registrations={},
                approvers=["bai9", "bai10"])
            self.assertFalse(gate["maintainer_type"], state)
            self.assertEqual(gate["maintainers"], [], state)
            self.assertNotIn("登记维护人判不准",
                             " ".join(gate["missing"]), state)
            if state == "done":
                self.assertTrue(gate["ok"], gate["missing"])

    def test_leading_mark_maintainer_row_triggers(self):
        # 首标记维护人行仍派生维护人型（无 foundation 改
        # 动面）；done 后分类不回落、owner 兜底维护人集合，
        # 登记判定不死锁：维护人本人可过、他人仍拦。
        fact = pr(changed_files=["sw25/magic/magic.json"],
                  author="bai8", head_pusher="bai8",
                  verdicts=[v("approve", "bai9")])
        for state in ("doing", "done"):
            board = [{"id": 6560, "owner": "bai2",
                      "state": state, "ref": "ops#512",
                      "kind": "work",
                      "title": "[维护人合入] ops#512"}]
            gate = MB.merge_board_gate(
                fact, board, merger="bai2", registrations={},
                approvers=["bai9", "bai2"])
            self.assertTrue(gate["maintainer_type"], state)
            self.assertEqual(gate["maintainers"], ["bai2"],
                             state)
            self.assertTrue(gate["ok"], gate["missing"])
            gate = MB.merge_board_gate(
                fact, board, merger="bai9", registrations={},
                approvers=["bai9", "bai2"])
            self.assertFalse(gate["ok"], state)
            self.assertTrue(any("登记维护人 bai2" in m
                                for m in gate["missing"]),
                            state)

    def test_foundation_surface_still_maintainer_type(self):
        # 真实 foundation 改动面仍触发维护人型，与标题无
        # 关；登记面给维护人时他人合入仍拦。
        gate = MB.merge_board_gate(
            self.sw_fact(), [], merger="bai10",
            registrations={"sw25/foundation": "bai2"},
            approvers=["bai10", "bai2"])
        self.assertTrue(gate["maintainer_type"])
        self.assertEqual(gate["maintainers"], ["bai2"])
        self.assertFalse(gate["ok"])
        self.assertTrue(any("登记维护人 bai2" in m
                            for m in gate["missing"]))

    def test_stacked_downstream_title_mention_not_derived(self):
        # 板行 7689（7622 卡 7674 实证）：堆叠下游复审行
        # ref 明确指向同仓他 PR、标题提及上游 PR 号时，
        # 不得认作上游同 PR 待复核行（否则下游等上游
        # 合入、上游等下游终局成循环门）；维护人分类
        # 同走 pr_board_rows，一并不得误派生。
        fact = self.sw_fact(
            number=93,
            changed_files=["sw25/magic/magic.json"],
            verdicts=[v("approve", "bai10")])
        for ref in ("sw#94", "sword-world-2-5#94",
                    "by940528-sudo/sword-world-2-5#94"):
            board = [{"id": 7622, "owner": "bai12",
                      "state": "doing", "ref": ref,
                      "kind": "review",
                      "title": "[复审] sw#94 堆叠于 sw#93 "
                               "之上，等上游合入后改指"}]
            self.assertEqual(
                MB.pr_board_rows(fact, board), [], ref)
            self.assertEqual(
                MB.second_review_rows(board, fact), [], ref)
            gate = MB.merge_board_gate(
                fact, board, merger="bai10", registrations={},
                approvers=["bai10"])
            self.assertTrue(gate["ok"], (ref, gate["missing"]))
            self.assertEqual(gate["pending_second"], [], ref)
            self.assertFalse(gate["derived_big"], ref)
        board = [{"id": 7622, "owner": "bai12",
                  "state": "doing", "ref": "sw#94",
                  "kind": "work",
                  "title": "[维护人合入] sw#94 等 sw#93 "
                           "合入后改指"}]
        gate = MB.merge_board_gate(
            fact, board, merger="bai10", registrations={},
            approvers=["bai10"])
        self.assertFalse(gate["maintainer_type"])
        self.assertTrue(gate["ok"], gate["missing"])

    def test_cross_repo_title_mention_not_derived(self):
        # 板行 8983（8981 卡 ops#929 实证）：跨仓待审行
        # ref 明确指向他仓 PR、标题首引即该他仓 PR，后续
        # 提及本 PR 号（同步/同批关系说明）时，不得认作
        # 本 PR 待复核行——7689 首个同仓引用判据只看
        # 本仓引用序列，跨仓首引不在序列内致误认；首个
        # 仓引用（不限同仓）定主体后同类形态一并覆盖。
        # 维护人分类同走 pr_board_rows，一并不得误派生。
        fact = pr(number=929, changed_files=["spec/x.md"],
                  author="bai4", head_pusher="bai4",
                  verdicts=[v("approve", "bai12"),
                            v("approve", "bai13", at=OLD + 60)])
        for ref, title in (
                ("pings#449",
                 "[复核][大件双审] by940528-sudo/muse-pings#449"
                 " 存量红差分豁免落地；spec 同步"
                 " by940528-sudo/muse-ops#929 同批"),
                ("muse-pings#449",
                 "[复核] pings#449 复核，ops#929 同步后合入"),
                ("by940528-sudo/muse-pings#449",
                 "[复核] muse-pings#449 复核，muse-ops#929"
                 " 同批")):
            board = [{"id": 8981, "owner": "pool",
                      "state": "ready", "ref": ref,
                      "kind": "review", "title": title}]
            self.assertEqual(
                MB.pr_board_rows(fact, board), [], ref)
            self.assertEqual(
                MB.second_review_rows(board, fact), [], ref)
            gate = MB.merge_board_gate(
                fact, board, merger="bai13", registrations={},
                approvers=["bai12", "bai13"])
            self.assertTrue(gate["ok"], (ref, gate["missing"]))
            self.assertEqual(gate["pending_second"], [], ref)
            self.assertFalse(gate["derived_big"], ref)
        board = [{"id": 8981, "owner": "bai4",
                  "state": "doing", "ref": "pings#449",
                  "kind": "work",
                  "title": "[维护人合入] pings#449 等 ops#929"
                           " 合入后改指"}]
        gate = MB.merge_board_gate(
            fact, board, merger="bai13", registrations={},
            approvers=["bai12", "bai13"])
        self.assertFalse(gate["maintainer_type"])
        self.assertTrue(gate["ok"], gate["missing"])
        # 对称负例：本行主体即 ops#929（首引本 PR）而
        # 后续提及他仓 PR，照旧派生待复核拦截，不因
        # 跨仓提及收窄过头。
        board = [{"id": 8977, "owner": "bai13",
                  "state": "doing", "ref": "ops#800",
                  "kind": "review",
                  "title": "[复核] ops#929 复核（pings#449"
                           " 同批同步）"}]
        self.assertEqual(
            [r["id"] for r in
             MB.second_review_rows(board, fact)], [8977])
        gate = MB.merge_board_gate(
            fact, board, merger="bai13", registrations={},
            approvers=["bai12", "bai13"])
        self.assertFalse(gate["ok"], gate["missing"])
        self.assertEqual(gate["pending_second"], [8977])

    def test_same_pr_and_cross_repo_ref_title_mention_derives(self):
        # 负例（防收窄过头）：ref 同 PR（标题亦提及）仍
        # 派生待复核拦截；ref 挂他仓实施单、或挂同仓
        # 关联单而标题首引本 PR，照旧派生（既有实证
        # 形态不回退，ref 单看分不清关联单与他 PR）。
        fact = self.sw_fact(
            number=93,
            changed_files=["sw25/magic/magic.json"],
            verdicts=[v("approve", "bai10")])
        for ref, title in (
                ("sw#93", "[复审] sw#93 复核"),
                ("ops#801", "[复审] sw#93 复核"),
                ("sw#80", "[复审] sw#93 复核"
                          "（关联单 sw#80）")):
            board = [{"id": 7002, "owner": "bai12",
                      "state": "doing", "ref": ref,
                      "kind": "review", "title": title}]
            self.assertEqual(
                [r["id"] for r in
                 MB.second_review_rows(board, fact)],
                [7002], ref)
            gate = MB.merge_board_gate(
                fact, board, merger="bai10", registrations={},
                approvers=["bai10"])
            self.assertFalse(gate["ok"], ref)
            self.assertEqual(gate["pending_second"], [7002], ref)
            self.assertTrue(gate["derived_big"], ref)

    def test_cmd_merge_maintainer_passes_big_trace(self):
        fact = self.sw_fact(verdicts=[
            v("approve", "bai10", at=OLD),
            v("approve", "bai13", at=OLD + 60),
            v("approve", "bai2", at=OLD + 120)])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc, calls = TeamMergeTest().run_merge(
                fact, me="bai2",
                board=self.board(second_state="done"),
                reg_text=self.REG, ref="sw#11", dry_run=True)
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertIn("big=yes", buf.getvalue())
        self.assertFalse(any(c[0] == "PUT" for c in calls))

if __name__ == "__main__":
    unittest.main()
