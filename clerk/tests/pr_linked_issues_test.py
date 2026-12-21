#!/usr/bin/env python3
"""PR↔单关联首部锚定「单：」声明扩认（ops#574 板行 4175 裁定）。

裁决口径：rules.close 关单判读扩认首部锚定「单：」声明，与
Closes/Fixes/Resolves、「关联：owner/repo#N」整行并列为显式声明；
标题尾全称、正文顺带提及、「清单：」子串仍不认。解析单点
teamlib.parse_head_single_declaration，rules.close（待关/B 级提议）、
gh.linked_issue_numbers（机械关单同仓口径）、reconciler
轮次账落点三消费方同判——本文件以交叉夹具钉死不分叉。
用法：python3 clerk/tests/pr_linked_issues_test.py [-v]
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import gh  # noqa: E402
from rules.close import _pr_linked_issues as linked_issues  # noqa: E402 关单关联判读单点（close_rule 内部）
import teamlib  # noqa: E402

PINGS = "by940528-sudo/muse-pings"
OPS571 = "by940528-sudo/muse-ops#571"


def pr(body, title="修法 PR", repo=PINGS):
    return {"repo": repo, "number": 219, "title": title, "body": body}


class HeadSingleDeclarationTest(unittest.TestCase):
    def test_219_original_form_recognized(self):
        # 引发 ops#574 的原样形态：正文「单：」全称＋尾随括注，
        # 标题尾括号全称只是陪衬（认的是正文声明，不是标题）。
        body = "单：by940528-sudo/muse-ops#571（板行 4144，bai2 gen=2）\n正文。"
        self.assertEqual(
            linked_issues(pr(body, title="修法（by940528-sudo/muse-ops#571）")),
            {OPS571})

    def test_title_tail_only_not_recognized(self):
        self.assertEqual(linked_issues(pr(
            "正文顺带提及 by940528-sudo/muse-ops#571 与 ops#571。",
            title="修法（by940528-sudo/muse-ops#571）")), set())

    def test_deep_body_single_not_recognized(self):
        body = "一\n二\n三\n四\n单：by940528-sudo/muse-ops#571\n"
        self.assertEqual(linked_issues(pr(body)), set())

    def test_qingdan_substring_not_recognized(self):
        self.assertEqual(linked_issues(pr("清单：ops#571\n")), set())
        self.assertEqual(linked_issues(pr(
            "代次：2｜执行人：bai7｜清单：#571\n")), set())

    def test_machine_line_embedded_same_repo(self):
        body = "代次：2｜执行人：bai7｜审查者：pool｜单：#571\n"
        self.assertEqual(linked_issues(pr(body)),
                         {"by940528-sudo/muse-pings#571"})

    def test_after_status_block_third_line(self):
        body = ("代次：2｜执行人：bai7｜审查者：pool\n"
                "> 交件待审 ｜ 板行 4175\n"
                "单：ops#574\n正文。")
        self.assertEqual(linked_issues(pr(body)),
                         {"by940528-sudo/muse-ops#574"})

    def test_repo_forms(self):
        for decl in ("单：ops#574", "单：muse-ops#574",
                     "单：by940528-sudo/muse-ops#574"):
            self.assertEqual(linked_issues(pr(decl + "\n")),
                             {"by940528-sudo/muse-ops#574"}, decl)

    def test_bare_number_same_repo(self):
        self.assertEqual(linked_issues(pr("单：574\n", repo="muse-pings")),
                         {"by940528-sudo/muse-pings#574"})

    def test_first_declaration_only(self):
        body = "单：ops#1\n单：ops#2\n"
        self.assertEqual(linked_issues(pr(body)),
                         {"by940528-sudo/muse-ops#1"})

    def test_status_block_line_skipped(self):
        body = "> 单：ops#574 ｜ 板行 4175\n正文。"
        self.assertEqual(linked_issues(pr(body)), set())

    def test_unknown_repo_not_recognized(self):
        self.assertEqual(linked_issues(pr("单：foo#574\n")), set())

    def test_existing_forms_unchanged(self):
        self.assertEqual(linked_issues(pr(
            "关联：by940528-sudo/muse-ops#574\n")),
            {"by940528-sudo/muse-ops#574"})
        self.assertEqual(linked_issues(pr("Closes #574\n")),
                         {f"{PINGS}#574"})


class CrossConsumerSameVerdictTest(unittest.TestCase):
    """三消费方同判：同一正文，derive 全形、gh.source 同仓口径、
    teamlib 单点三者结论一致，不许再分叉。"""

    CASES = [
        # (正文, 单点期望, gh.source 同仓期望)
        ("单：by940528-sudo/muse-ops#571（板行 4144）\n",
         ("by940528-sudo/muse-ops", 571), []),
        ("单：ops#574\n", ("by940528-sudo/muse-ops", 574), []),
        ("代次：2｜执行人：bai7｜单：#83\n", (None, 83), [83]),
        ("单：83\n", (None, 83), [83]),
        # slash 形态同样走注册表校验（bai5 一审必改 1）：错 owner、
        # 未注册仓（正确 owner 与任意 owner 两型）一律不认，三消费方
        # 同判（rounds_actions 与本单点共用同一 decl，落点随之不劫持）。
        ("单：evil/muse-ops#574\n", None, []),
        ("单：foo/bar#1\n", None, []),
        ("单：by940528-sudo/foo#1\n", None, []),
        # owner+短名、大小写变体归一到规范 ref，derive 认到规范关联。
        ("单：by940528-sudo/ops#574\n",
         ("by940528-sudo/muse-ops", 574), []),
        ("单：By940528-Sudo/Muse-Ops#574\n",
         ("by940528-sudo/muse-ops", 574), []),
        # 不认的 slash 声明不占「首个」名额，继续扫首部其余行
        # （与裸 token 注册表外同口径）。
        ("单：evil/muse-ops#1\n单：ops#2\n",
         ("by940528-sudo/muse-ops", 2), []),
        ("清单：#83\n", None, []),
        ("一\n二\n三\n四\n单：#83\n", None, []),
        ("> 在办 ｜ 板行 692\n单：#83\n", (None, 83), [83]),
    ]

    def test_same_verdict(self):
        for body, decl, same_repo in self.CASES:
            self.assertEqual(
                teamlib.parse_head_single_declaration(body), decl, body)
            self.assertEqual(gh.linked_issue_numbers(body),
                             same_repo, body)
            linked = linked_issues(pr(body))
            if decl is None:
                self.assertEqual(linked, set(), body)
            elif decl[0] is None:
                self.assertEqual(linked, {f"{PINGS}#{decl[1]}"}, body)
            else:
                self.assertEqual(linked, {f"{decl[0]}#{decl[1]}"}, body)


class MachineLineRowRefTest(unittest.TestCase):
    """机读行「代次：板行 N」经板行 ref 派生关联单
    （by940528-sudo/muse-ops#798 复盘，main 侧原落
    扫描落行测试，随其退役移至本文件钉关联判读单点）。"""

    ROWS = [{"id": 5194, "ref": "ops#689"}]

    def test_machine_line_row_ref_derives_linked_issue(self):
        body = ("Agent: bai1\n审查者：pool\n"
                "代次：板行 5194 gen=2\n\n"
                "实施单 by940528-sudo/muse-ops#689，散文提及。")
        self.assertEqual(linked_issues(pr(body), self.ROWS),
                         {"by940528-sudo/muse-ops#689"})

    def test_machine_line_unknown_row_no_derivation(self):
        body = "Agent: bai1\n审查者：pool\n代次：板行 9999 gen=2\n"
        self.assertEqual(linked_issues(pr(body), self.ROWS), set())

    def test_machine_line_without_rows_no_derivation(self):
        body = "Agent: bai1\n审查者：pool\n代次：板行 5194 gen=2\n"
        self.assertEqual(linked_issues(pr(body)), set())

if __name__ == "__main__":
    unittest.main()
