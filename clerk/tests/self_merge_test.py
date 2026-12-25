#!/usr/bin/env python3
"""解冲突自合通道测试：等价核/旧头链/就绪硬门/白名单
允许清单/声明帖/痕迹往返/对账抽查。"""
import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _ROOT)
import cli  # noqa: E402
import derive  # noqa: E402
import selfmerge  # noqa: E402
import teamlib  # noqa: E402

OLD = "a" * 40
NEW = "b" * 40
TARGET = "c" * 40


def pr(verdicts, **kw):
    d = {"author": "bai1", "head_sha": NEW,
         "changed_files": ["README.md"], "verdicts": verdicts,
         "machine_line_valid": True}
    d.update(kw)
    return d


def approve(by="bai2", head=OLD):
    return {"value": "approve", "by": by, "head_sha": head,
            "at": "2026-12-25T10:00:00Z"}


def declaration(whitelist="-"):
    return (f"self-merge-declaration: old_head={OLD} "
            f"new_head={NEW} target_head={TARGET} "
            f"whitelist={whitelist}\n"
            "冲突文件：README.md 两侧保留\n"
            "检查证据：checks 全绿链接\n")


class OldHeadChain(unittest.TestCase):
    def test_ok(self):
        c = selfmerge.old_head_chain(pr([approve()]), OLD, "bai1")
        self.assertTrue(c["ok"], c["missing"])
        self.assertEqual(c["approvers"], ["bai2"])

    def test_no_approve_rejected(self):
        self.assertFalse(
            selfmerge.old_head_chain(pr([]), OLD, "bai1")["ok"])

    def test_author_and_pusher_not_counted(self):
        self.assertFalse(selfmerge.old_head_chain(
            pr([approve(by="bai1")]), OLD, "bai3")["ok"])
        # 旧头推头者的 approve 不计数（正门/对账同口径）
        self.assertFalse(selfmerge.old_head_chain(
            pr([approve(by="bai3")]), OLD, "bai3")["ok"])

    def test_changes_after_approve_rejected(self):
        v = [approve(), {"value": "changes", "by": "bai3",
                         "head_sha": OLD,
                         "at": "2026-12-25T11:00:00Z"}]
        self.assertFalse(
            selfmerge.old_head_chain(pr(v), OLD, "bai1")["ok"])

    def test_big_needs_two(self):
        self.assertFalse(selfmerge.old_head_chain(
            pr([approve()], changed_files=["spec/x.md"]),
            OLD, "bai1")["ok"])
        c2 = selfmerge.old_head_chain(
            pr([approve(), approve(by="bai3")],
               changed_files=["spec/x.md"]), OLD, "bai1")
        self.assertTrue(c2["ok"], c2["missing"])

    def test_full_sha_matches_abbrev_verdict(self):
        # verdict 绑 8 位、旧头全 sha：链成立（缩写入参形态
        # 由正门双亲核换全 sha 后再核，不误判）
        c = selfmerge.old_head_chain(
            pr([approve(head=OLD[:8])]), OLD, "bai1")
        self.assertTrue(c["ok"], c["missing"])


class DiffEquiv(unittest.TestCase):
    @staticmethod
    def F(name, patch):
        return {"filename": name, "patch": patch}

    def dev(self, name):
        old = [self.F(name, "@@\n-a\n+b")]
        new = [self.F(name, "@@\n-a\n+c")]
        return selfmerge.diff_equiv(old, new, [name])

    def test_equiv_pass(self):
        old = [self.F("a.md", "@@ -1 +1 @@\n-x\n+y")]
        new = [self.F("a.md", "@@ -5 +5 @@\n-x\n+y")]
        self.assertTrue(selfmerge.diff_equiv(old, new)["ok"])

    def test_unequiv_rejected(self):
        old = [self.F("a.md", "@@ -1 +1 @@\n-x\n+y")]
        new = [self.F("a.md", "@@ -1 +1 @@\n-x\n+z")]
        eq = selfmerge.diff_equiv(old, new)
        self.assertFalse(eq["ok"])
        self.assertEqual(eq["deviations"], ["a.md"])

    def test_whitelist_doc_deviation_pass(self):
        eq = self.dev("README.md")
        self.assertTrue(eq["ok"], eq)
        self.assertEqual(eq["whitelisted"], ["README.md"])

    def test_whitelist_generated_and_version_pass(self):
        for name in ("docs/INDEX.md", "VERSION",
                     "pkg/_bundled.py", "gen/x.generated.ts",
                     "generated/index.json"):
            self.assertTrue(self.dev(name)["ok"], name)

    def test_whitelist_executable_config_rejected(self):
        # 声明白名单不得放行可执行/配置/规则文件偏差
        for name in ("team", "Makefile",
                     ".github/workflows/x.yml", "rules/x.json",
                     "bin/tool", "x.py", "config.yaml",
                     "package.json", "requirements.txt",
                     ".hidden.md"):
            eq = self.dev(name)
            self.assertFalse(eq["ok"], name)
            self.assertEqual(eq["deviations"], [name])

    def test_missing_patch_fail_closed(self):
        old = [{"filename": "a.bin", "patch": None}]
        new = [{"filename": "a.bin", "patch": None}]
        self.assertFalse(selfmerge.diff_equiv(old, new)["ok"])


class ReadyMissing(unittest.TestCase):
    """就绪硬门结构化判读：只剔 verdict 链项。"""

    def ready(self, **kw):
        facts = {"state": "open", "draft": False,
                 "mergeable": True, "mergeable_state": "clean",
                 "base_ref": "main", "base_sha": TARGET,
                 "checks": [{"name": "mech-gates",
                             "status": "completed",
                             "conclusion": "success"}],
                 "base_checks": None, "ref": "pings#1",
                 "head_sha": NEW}
        facts.update(kw)
        chain = {"ok": False, "approvers": [],
                 "missing": ["当前头缺第1审 approve"]}
        return teamlib.pr_ready_verdict(
            facts, chain, now=1797584000)

    def test_only_verdict_missing_passes(self):
        self.assertEqual(
            selfmerge.ready_missing(self.ready()), [])

    def test_checks_red_plus_missing_verdict_rejected(self):
        ready = self.ready(
            checks=[{"name": "mech-gates", "status": "completed",
                     "conclusion": "failure"}],
            base_checks=[{"name": "mech-gates",
                          "status": "completed",
                          "conclusion": "success"}])
        missing = selfmerge.ready_missing(ready)
        self.assertTrue(
            any("checks 红灯" in m for m in missing), missing)

    def test_checks_pending_rejected(self):
        ready = self.ready(
            checks=[{"name": "mech-gates",
                     "status": "in_progress",
                     "conclusion": None}])
        missing = selfmerge.ready_missing(ready)
        self.assertTrue(
            any("checks 未完成" in m for m in missing), missing)

    def test_checks_unknown_rejected(self):
        ready = self.ready(checks=None,
                           checks_error="HTTP 500")
        missing = selfmerge.ready_missing(ready)
        self.assertTrue(
            any("checks 未核实" in m for m in missing), missing)

    def test_draft_and_blocked_rejected(self):
        missing = selfmerge.ready_missing(
            self.ready(draft=True,
                       mergeable_state="blocked"))
        self.assertTrue(any("draft" in m for m in missing))
        self.assertTrue(
            any("blocked" in m for m in missing), missing)


class Declaration(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(selfmerge.declaration_gap(
            [declaration()], OLD, NEW, []), "")
        self.assertEqual(selfmerge.declaration_gap(
            [declaration("README.md")], OLD, NEW,
            ["README.md"]), "")

    def test_missing_rejected(self):
        self.assertTrue(selfmerge.declaration_gap(
            ["普通评论"], OLD, NEW, []))

    def test_whitelist_mismatch_rejected(self):
        self.assertTrue(selfmerge.declaration_gap(
            [declaration()], OLD, NEW, ["README.md"]))

    def test_missing_sections_rejected(self):
        body = declaration().split("冲突文件")[0]
        self.assertTrue(selfmerge.declaration_gap(
            [body], OLD, NEW, []))


class Trace(unittest.TestCase):
    def line(self, **kw):
        args = {"self_merge_old_head": OLD, "equiv": "pass",
                "whitelist": ["README.md"],
                "old_pusher": "bai3"}
        args.update(kw)
        return derive.merge_trace_line(
            {"head_sha": NEW}, "bai1",
            {"approvers": ["bai2"], "big": False}, **args)

    def test_roundtrip(self):
        t = derive.parse_merge_trace(self.line())
        self.assertEqual(t["self_merge"], "conflict-resolution")
        self.assertEqual(t["old_head"], OLD)
        self.assertEqual(t["equiv"], "pass")
        self.assertEqual(t["whitelist"], ["README.md"])
        self.assertEqual(t["old_pusher"], "bai3")
        valid, gap = selfmerge.self_merge_trace_valid(t)
        self.assertTrue(valid, gap)

    def test_empty_whitelist_and_unknown_pusher(self):
        t = derive.parse_merge_trace(
            self.line(whitelist=[], old_pusher=""))
        self.assertEqual(t["whitelist"], [])
        self.assertEqual(t["old_pusher"], "")
        self.assertTrue(
            selfmerge.self_merge_trace_valid(t)[0])

    def test_abbrev_old_head_invalid(self):
        t = derive.parse_merge_trace(
            self.line(self_merge_old_head=OLD[:7]))
        self.assertFalse(
            selfmerge.self_merge_trace_valid(t)[0])

    def test_missing_fields_invalid(self):
        t = {"self_merge": "conflict-resolution",
             "old_head": OLD, "equiv": "pass"}
        self.assertFalse(
            selfmerge.self_merge_trace_valid(t)[0])
        t["whitelist"] = []
        self.assertFalse(
            selfmerge.self_merge_trace_valid(t)[0])

    def test_equiv_not_pass_invalid(self):
        t = derive.parse_merge_trace(
            self.line(equiv="unknown"))
        self.assertFalse(
            selfmerge.self_merge_trace_valid(t)[0])

    def test_sampled(self):
        self.assertEqual(
            selfmerge.self_merge_sampled("muse-pings", 1),
            selfmerge.self_merge_sampled("muse-pings", 1))
        # 带白名单偏差全数抽查
        for n in range(1, 20):
            self.assertTrue(selfmerge.self_merge_sampled(
                "muse-pings", n, ["README.md"]))


class Audit(unittest.TestCase):
    """文员对账认痕：旧链/推头者/声明帖/全数抽查。"""

    def violations(self, bodies, old_pusher="bai3",
                   whitelist=("README.md",)):
        from reconciler import mergeaudit
        fact = pr([approve(head=OLD[:8])],
                  comment_bodies=bodies)
        chain = {"ok": False, "approvers": [],
                 "missing": ["当前头缺第1审 approve"]}
        line = derive.merge_trace_line(
            {"head_sha": NEW}, "bai1",
            {"approvers": ["bai2"], "big": False},
            self_merge_old_head=OLD, equiv="pass",
            whitelist=list(whitelist),
            old_pusher=old_pusher)
        trace = derive.parse_merge_trace(line)
        return mergeaudit._merged_verdict_violations(
            fact, chain, trace, NEW, "")

    def test_compliant_self_merge_no_violation(self):
        self.assertEqual(
            self.violations([declaration("README.md")]), [])

    def test_missing_declaration_violation(self):
        v = self.violations([])
        self.assertTrue(
            any("声明" in x for x in v), v)

    def test_pusher_approve_not_counted_in_audit(self):
        # approver bai2 即旧头推头者：对账同口径排除
        v = self.violations([declaration("README.md")],
                            old_pusher="bai2")
        self.assertTrue(v)

    def test_whitelisted_always_sampled_in_audit(self):
        from reconciler import mergeaudit
        trace = {"self_merge": "conflict-resolution",
                 "old_head": OLD, "approvers": ["bai2"],
                 "merger": "bai1",
                 "whitelist": ["README.md"]}
        # 找一个机械未抽中号：带白名单仍须落抽查动作
        n = next(n for n in range(1, 100)
                 if not selfmerge.self_merge_sampled(
                     "muse-pings", n))
        act = mergeaudit._self_merge_sample_action(
            "muse-pings", n, "pings#%d" % n, trace, NEW)
        self.assertIsNotNone(act)
        trace["whitelist"] = []
        self.assertIsNone(
            mergeaudit._self_merge_sample_action(
                "muse-pings", n, "pings#%d" % n, trace, NEW))


class CliParse(unittest.TestCase):
    def test_registered_in_command_registry(self):
        # 回归：解析层认的自合 flag 必须同时登记进命令注册表，
        # 否则 CLI flag 门在调度前拒收、通道不可达（dry-run 实测）。
        # 经注册表入口断言，覆盖「只改解析漏注册」整类。
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader(
            "team_mod_selfmerge", os.path.join(_ROOT, "team"))
        spec = importlib.util.spec_from_loader(
            "team_mod_selfmerge", loader)
        team = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(team)
        merge = team.COMMANDS["merge"]
        self.assertIn("--self-merge-conflict", merge.bool_flags)
        self.assertIn("--old-head", merge.value_flags)
        self.assertIn("--whitelist-file", merge.value_flags)
        for flag in ("--self-merge-conflict", "--old-head",
                     "--whitelist-file"):
            self.assertIn(flag, merge.usage)
        rc, args, globals_ = team.COMMANDS.cli_guard(
            ["merge", "pings#479", "--self-merge-conflict",
             "--old-head", OLD, "--whitelist-file", "README.md",
             "--whitelist-file", "docs/x.md", "--dry-run",
             "--as", "bai9"])
        self.assertIsNone(rc)
        self.assertEqual(globals_, {"as": "bai9"})
        _rest, _e, _b, _s, sm = cli.parse_merge_args(args)
        self.assertTrue(sm["on"])
        self.assertEqual(sm["old_head"], OLD)
        self.assertEqual(sm["whitelist"],
                         ["README.md", "docs/x.md"])

    def test_parse(self):
        rest, _e, _b, _s, sm = cli.parse_merge_args(
            ["merge", "ops#1", "--self-merge-conflict",
             "--old-head", OLD, "--whitelist-file", "README.md",
             "--dry-run"])
        self.assertEqual(rest, ["ops#1"])
        self.assertTrue(sm["on"])
        self.assertEqual(sm["old_head"], OLD)
        self.assertEqual(sm["whitelist"], ["README.md"])


if __name__ == "__main__":
    unittest.main()
