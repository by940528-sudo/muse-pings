#!/usr/bin/env python3
"""组织仓 team merge 注册表纳入（板行 7540）：
owner/auth 维度、ref 解析（短名/仓名/owner 全称/URL，
同名异 owner 不认）、快照面排除、凭据路由、base 红线、
组织仓 readiness 口径、cmd_merge dry-run/合入执行段读回。
用法：python3 clerk/tests/org_merge_registry_test.py [-v]"""
import importlib.machinery
import importlib.util
import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "..", "..")
sys.path.insert(0, ROOT)
import gh  # noqa: E402
import mergegate  # noqa: E402
import schema  # noqa: E402
import teamlib  # noqa: E402
from gh import transport  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod_org", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod_org", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

ORG = "TSSL-ISI/sword-world-2-5-1"
HEAD = "c240bf0199d917166b5a2c5ee003324cc3b917c0"


class RegistryTest(unittest.TestCase):
    def test_ref_forms_normalize_tssl(self):
        for ref in ("tssl#36", "sword-world-2-5-1#36",
                    "TSSL-ISI/sword-world-2-5-1#36",
                    "tssl-isi/sword-world-2-5-1#36",
                    "https://github.com/TSSL-ISI/"
                    "sword-world-2-5-1/pull/36"):
            self.assertEqual(schema.parse_ref(ref), ("tssl", 36),
                             ref)
            self.assertEqual(schema.normalize_ref(ref), "tssl#36")
        self.assertEqual(schema.make_ref(ORG, 36), "tssl#36")
        self.assertEqual(schema.make_ref("sword-world-2-5-1", 36),
                         "tssl#36")
        self.assertEqual(teamlib.ref_target("tssl#36"), (ORG, 36))
        self.assertEqual(gh.ref_target("tssl#36"), (ORG, 36))

    def test_wrong_owner_not_recognized(self):
        for ref in ("someone-else/sword-world-2-5-1#36",
                    "by940528-sudo/sword-world-2-5-1#36",
                    "TSSL-ISI/muse-ops#1",
                    "https://github.com/someone-else/"
                    "sword-world-2-5-1/pull/36"):
            self.assertIsNone(schema.parse_ref(ref), ref)
        self.assertIsNone(schema.repo_full_target(
            "someone-else/sword-world-2-5-1"))
        self.assertIsNone(schema.repo_auth("muse-ops"))

    def test_owner_auth_base_dimension(self):
        self.assertEqual(schema.repo_owner("tssl"), "TSSL-ISI")
        self.assertEqual(schema.repo_owner("ops"),
                         "by940528-sudo")
        self.assertEqual(schema.repo_auth(ORG),
                         "surrogate:custom.github-tssl")
        self.assertEqual(
            schema.REPO_BASE["sword-world-2-5-1"], "dev")
        self.assertTrue(schema.is_org_repo(ORG))
        self.assertFalse(schema.is_org_repo("muse-ops"))
        self.assertEqual(schema.repo_full_target("ops"),
                         "by940528-sudo/muse-ops")
        self.assertEqual(
            schema.parse_head_single_declaration(
                "单：TSSL-ISI/sword-world-2-5-1#36"), (ORG, 36))
        self.assertEqual(
            schema.parse_head_single_declaration("单：ops#841"),
            ("by940528-sudo/muse-ops", 841))

    def test_snapshot_surfaces_exclude_org(self):
        # 不进 world 快照/xrepo 对账/open PR 巡查面
        self.assertNotIn("sword-world-2-5-1", schema.REPO_NAMES)
        self.assertNotIn(ORG, gh.repo_fulls())
        self.assertNotIn("sword-world-2-5-1", gh.XREPO_REPOS)
        self.assertIn("by940528-sudo/muse-ops", gh.repo_fulls())

    def test_team_refs_unchanged(self):
        self.assertEqual(schema.parse_ref("ops#841"), ("ops", 841))
        self.assertEqual(
            schema.parse_ref("by940528-sudo/muse-ops#841"),
            ("ops", 841))
        self.assertEqual(teamlib.ref_target("sw#1"),
                         ("by940528-sudo/sword-world-2-5", 1))


def org_pr(**kw):
    pr = {"repo": ORG, "number": 36, "ref": "tssl#36",
          "state": "open", "base_ref": "dev", "head_sha": HEAD,
          "head_branch": "muse/C05-data-and-ports-7061",
          "head_repo": ORG, "author": "bai15",
          "head_pusher": "bai15", "title": "C05",
          "body": "Agent: bai15\n审查者：pool\n",
          "changed_files": ["packages/data/src/ids.ts"],
          "machine_line_valid": True,
          "verdicts": [{"value": "approve", "by": "bai8",
                        "head_sha": HEAD,
                        "at": "2026-12-22T00:00:00Z"}],
          "mergeable": True, "mergeable_state": "unstable",
          "draft": False, "checks": None,
          "checks_error": "HTTP 403"}
    pr.update(kw)
    return pr


class ReadinessTest(unittest.TestCase):
    def test_org_unstable_checks_unknown_disclosed_not_blocked(
            self):
        import derive
        pr = org_pr()
        chain = derive.verdict_chain(pr, merger="bai8")
        self.assertTrue(chain["ok"], chain["missing"])
        ready = teamlib.pr_ready_verdict(pr, chain, org=True)
        self.assertEqual(ready["kind"], "ready", ready)
        self.assertTrue(any("checks 未核实" in n
                            for n in ready["notes"]))
        # 团队仓同形态仍 blocked（口径不扩散）
        team_pr = org_pr(repo="by940528-sudo/muse-ops")
        ready2 = teamlib.pr_ready_verdict(team_pr, chain)
        self.assertEqual(ready2["kind"], "blocked")

    def test_org_readable_red_checks_still_block(self):
        import derive
        pr = org_pr(checks=[{"name": "ci", "status": "completed",
                             "conclusion": "failure", "id": 1,
                             "at": "2026-12-22T00:00:00Z"}],
                    checks_error="")
        chain = derive.verdict_chain(pr, merger="bai8")
        ready = teamlib.pr_ready_verdict(pr, chain, org=True)
        self.assertEqual(ready["kind"], "blocked")
        self.assertTrue(any("checks 红灯" in b
                            for b in ready["blockers"]))


class CmdMergeOrgTest(unittest.TestCase):
    def run_merge(self, pr, **kw):
        calls = []

        def fake_api(method, repo, path, body=None):
            calls.append((method, repo, path,
                          transport._auth_mode()[1]
                          if transport._auth_mode()[0]
                          == "surrogate" else ""))
            if method == "PUT":
                return 200, {"merged": True, "sha": "a3cf15be"}
            if method == "DELETE":
                return 204, {}
            if path.startswith("branches/"):
                return 404, {}
            return 200, {"merged": True,
                         "merged_at": "2026-12-22T00:00:00Z"}

        out = io.StringIO()
        with mock.patch.object(team, "begin",
                               return_value=1800000000), \
                mock.patch.object(team, "_identity_rows",
                                  return_value=[]), \
                mock.patch.object(
                    team, "_merge_live_facts",
                    return_value=(pr, "")), \
                mock.patch.object(team.transport, "call_api",
                                  side_effect=fake_api), \
                mock.patch.object(
                    team, "BEGIN_INFO",
                    {"rows_at_begin": [],
                     "board_unknown": False}), \
                redirect_stdout(out):
            rc = team.cmd_merge("bai8", "tssl#36", **kw)
        return rc, calls, out.getvalue()

    def test_dry_run_org_no_merge_api(self):
        rc, calls, out = self.run_merge(org_pr(), dry_run=True)
        self.assertEqual(rc, 0, out)
        self.assertIn("dry-run", out)
        self.assertEqual(calls, [])

    def test_merge_org_auth_routed_and_readback(self):
        rc, calls, out = self.run_merge(org_pr())
        self.assertEqual(rc, 0, out)
        puts = [c for c in calls if c[0] == "PUT"]
        self.assertEqual(len(puts), 1)
        self.assertEqual(puts[0][1], ORG)
        # 合入/删分支/读回全程组织凭据
        self.assertTrue(all(c[3] == "custom.github-tssl"
                            for c in calls), calls)
        self.assertIn("源分支", out)
        # 线程凭据已恢复
        self.assertNotEqual(transport._auth_mode()[1],
                            "custom.github-tssl")

    def test_base_main_refused(self):
        with self.assertRaises(team.BusinessError) as cm:
            self.run_merge(org_pr(base_ref="main"), dry_run=True)
        self.assertIn("拒绝合入", str(cm.exception))

    def test_sync_file_refused_org(self):
        with self.assertRaises(team.BusinessError):
            team.cmd_merge("bai8", "tssl#36", dry_run=True,
                           sync_files=["manifest.json=/tmp/x"])

    def test_prose_verdict_not_counted(self):
        # 散文 approve 不算 verdict 链：缺 /verdict 恒拒
        rc, calls, out = self.run_merge(org_pr(verdicts=[]),
                                        dry_run=True)
        self.assertEqual(rc, 1)
        self.assertIn("缺第1审", out)
        self.assertEqual(calls, [])


class MergegateAuthTest(unittest.TestCase):
    def test_board_gate_org_auth(self):
        seen = []

        def fake_api(method, repo, path, body=None):
            seen.append(transport._auth_mode())
            return 404, {}

        pr = org_pr(changed_files=["x/foundation/README.md"])
        with mock.patch.object(mergegate.transport, "call_api",
                               side_effect=fake_api):
            gate, _chain, _missing = mergegate.board_gate(
                "bai8", ORG, pr, [],
                {"approvers": ["bai8"], "missing": [],
                 "big": False})
        self.assertEqual(seen, [("surrogate",
                                 "custom.github-tssl")])
        self.assertFalse(gate["ok"])  # 登记面取不到 fail-closed


class ReworkNonBlockingTest(unittest.TestCase):
    def test_issue_fact_org_auth_routed(self):
        seen = []

        def fake_api(method, repo, path, body=None):
            seen.append((repo, transport._auth_mode()))
            return 200, {"state": "open", "title": "t",
                         "body": "b"}

        fact, err = gh.Client(api=fake_api).issue_fact("tssl#36")
        self.assertIsNone(err)
        self.assertEqual(fact["repo"], ORG)
        self.assertEqual(seen, [(ORG, ("surrogate",
                                       "custom.github-tssl"))])
        self.assertNotEqual(transport._auth_mode()[1],
                            "custom.github-tssl")

    def test_title_ref_owner_must_pair_with_repo(self):
        # 异 owner 全称不认作该仓引用：标题无可比对引用不拒
        self.assertIsNone(teamlib.review_ref_title_mismatch(
            "review", "ops#841",
            "[审查] TSSL-ISI/muse-ops#999 某 PR"))
        # 配对全称仍认：号码不一致照拒
        self.assertIsNotNone(teamlib.review_ref_title_mismatch(
            "review", "ops#841",
            "[审查] by940528-sudo/muse-ops#999 某 PR"))
        self.assertIsNone(teamlib.review_ref_title_mismatch(
            "review", "tssl#36",
            "[审查] TSSL-ISI/sword-world-2-5-1#36 某 PR"))


class ClaimOrgTest(unittest.TestCase):
    """板行 8041：组织仓不进 world 快照，claim 现查走 API。"""

    def setUp(self):
        team._CLAIM_FRESH_CACHE.clear()
        team._CONTRACT_DECIDER_CACHE.clear()
        team._REF_STATUS_CACHE.clear()

    def claim_block(self, me, pr, err=""):
        ob = {"id": "", "kind": "review", "subtype": "second-review"}
        with mock.patch.object(team, "_identity_rows",
                               return_value=[]), \
                mock.patch.object(
                    team.mergegate, "live_review_facts",
                    return_value=(pr, err)) as live, \
                mock.patch.object(
                    team._GH, "pr_review_detail",
                    side_effect=AssertionError("组织仓不走 localfacts")):
            # 待办二审行在板（8032 形态）：单审 approve 不消解
            board = [{"id": 8032, "state": "ready", "owner": "pool",
                      "kind": "review", "ref": "tssl#21",
                      "title": "[二审] 审查 tssl#21", "meta": ""}]
            out = team._claim_fresh_block(
                me, "tssl#21", ob, board, check_dissolved=True)
        live.assert_called_once()
        return out

    def test_org_review_claim_reads_live_facts(self):
        # 作者 bai10、推头 bai1、首审 approve bai8：bai9 可认领二审
        pr = org_pr(number=21, ref="tssl#21", author="bai10",
                    head_pusher="bai1")
        self.assertIsNone(self.claim_block("bai9", pr))

    def test_org_review_claim_author_and_pusher_blocked(self):
        pr = org_pr(number=21, ref="tssl#21", author="bai10",
                    head_pusher="bai1")
        self.assertIn("自己的 PR", self.claim_block("bai10", pr))
        team._CLAIM_FRESH_CACHE.clear()
        self.assertIn("推头者", self.claim_block("bai1", pr))

    def test_org_review_claim_live_failure_fail_closed(self):
        out = self.claim_block("bai9", None, "pulls/21 HTTP 500")
        self.assertIn("事实现查失败", out)
        self.assertIn("HTTP 500", out)
        self.assertNotIn("不在 world facts", out)

    def test_live_review_facts_auth_routed(self):
        seen = []

        def fake_api(method, repo, path, body=None):
            seen.append((repo, path, transport._auth_mode()))
            if path == "pulls/21":
                return 200, {
                    "state": "open", "title": "R04", "body": "",
                    "head": {"sha": HEAD, "ref": "work/x",
                             "repo": {"full_name": ORG}},
                    "base": {"ref": "dev"},
                    "user": {"login": "by940528-sudo"},
                    "html_url": "https://example.invalid/21"}
            if path.startswith("issues/21/comments"):
                return 200, []
            if path == f"commits/{HEAD}":
                return 200, {"commit": {
                    "message": "[bai1] 解冲突",
                    "committer": {"date": "2026-12-22T09:00:00Z"}}}
            if path.startswith("pulls/21/files"):
                return 200, [{"filename": "docs/R04.md"}]
            return 404, {"message": "Not Found"}

        with mock.patch.object(mergegate.transport, "call_api",
                               side_effect=fake_api):
            pr, err = mergegate.live_review_facts("tssl#21", [])
        self.assertEqual(err, "")
        self.assertEqual(pr["head_sha"], HEAD)
        self.assertEqual(pr["head_pusher"], "bai1")
        self.assertTrue(seen)
        self.assertTrue(all(
            s[0] == ORG and s[2] == ("surrogate",
                                     "custom.github-tssl")
            for s in seen), seen)
        self.assertNotEqual(transport._auth_mode()[1],
                            "custom.github-tssl")

    def test_contract_decider_org_api(self):
        seen = []

        def fake_api(method, repo, path, body=None):
            seen.append((repo, transport._auth_mode()))
            return 200, {"state": "open", "body": "正文",
                         "user": {"login": "by940528-sudo"}}

        with mock.patch.object(team.transport, "call_api",
                               side_effect=fake_api):
            decider, err = team.contract_decider_for_ref("tssl#21")
        self.assertEqual((decider, err), ("", None))
        self.assertEqual(seen, [(ORG, ("surrogate",
                                        "custom.github-tssl"))])

    def test_fetch_ref_status_org_api(self):
        def fake_api(method, repo, path, body=None):
            self.assertEqual(transport._auth_mode(),
                             ("surrogate", "custom.github-tssl"))
            if path == "issues/21":
                return 200, {"state": "open", "title": "R04",
                             "body": "首行",
                             "pull_request": {"url": "x"}}
            return 200, {"state": "open", "merged": False,
                         "head": {"sha": HEAD}}

        with mock.patch.object(team.transport, "call_api",
                               side_effect=fake_api):
            st = team.fetch_ref_status("tssl#21")
        self.assertTrue(st["is_pr"])
        self.assertEqual(st["head"], HEAD[:8])


if __name__ == "__main__":
    unittest.main()
