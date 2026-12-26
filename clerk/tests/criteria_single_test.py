"""判据层单点守卫与行为夹具（by940528-sudo/muse-ops#611 R3）。

验收口径：①每类判据 grep 只剩登记单点一处实现——本文件以 AST
扫生产代码的函数定义，登记单点外再出现同名定义即红（检测放
测试，方案 §2；EXP-0011 断言钉行为、单点守卫钉定义位置）；
②幂等/评审排除/租约行为断言；③单子与 PR 同种检测（行同种
检测、human_done 解析）同一底层。登记表正本见
muse-ops spec/参考层/工具重构-分层与判据单点清单.md §3。
"""
import ast
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "clerk"))

import boardactivity  # noqa: E402
import derive  # noqa: E402
import schema  # noqa: E402
import teamlib  # noqa: E402
from rules import predicates  # noqa: E402
import gh  # noqa: E402
from rules.lease import lease_verdict  # noqa: E402

# 判据类 -> 登记单点（文件相对仓根）。新增判据先登记 spec 清单 §3，
# 再在此加一行；同名定义出现在登记文件外即红。
SINGLE_POINTS = {
    "pool_queue_capacity": "poolqueue.py",  # pool 队列容量聚合判读
    "derive_merged_review_escape": "stuckloop.py",  # 审查行合入 escape 提议派生
    "obligation_key": "teamlib.py",          # 义务幂等键
    "same_obligation_rows": "teamlib.py",    # 义务去重
    "second_review_obligation": "derive.py",  # 第二审选义务
    "close_rule": "rules/close.py",          # 关单单函数（待关判据/work 阻断/PR 维度同源，ops#639）
    "review_excluded": "derive.py",          # 评审涉事排除名单
    "merge_row_excluded": "derive.py",       # 派生 excluded 并入行 meta 名单
    "merge_board_gate": "rules/mergeboard.py",  # 合入板行/登记面派生门
    "direct_merge_exempt": "rules/mergeboard.py",  # bai0 直落豁免标记判读
    "trace_approvers_consistent": "rules/mergeboard.py",  # merge-trace approvers 子集判读
    "second_review_rows": "rules/mergeboard.py",  # 同 PR 复核行覆盖判读
    "maintainer_classification": "rules/mergeboard.py",  # 维护人型分类单点
    "merge_ready_routing": "rules/mergeboard.py",  # 终审合入义务路由
    "pr_ready_verdict": "teamlib.py",        # PR 就绪判据（ready/merge 共用唯一判据）
    "checks_fallback_part": "rules/checksready.py",  # checks 403 替代核实分部
    "work_done_downstream_notice": "rules/harddep.py",  # 工作行 done 下游改挂义务派生
    "current_verdict": "derive.py",         # 当前头有效 verdict 判读
    "data_flow_verdict": "teamlib.py",       # 存活数据流双判（doctor）
    "template_verdict": "teamlib.py",        # 本机正文/薄壳版本一致性判据
    "hooks_verdict": "teamlib.py",           # 钩子在位判据（doctor）
    "degraded_verdict": "teamlib.py",        # degraded 判读（能力降级/心跳过期）
    "rate_limit_verdict": "teamlib.py",      # GitHub 配额一句话判据
    "presentation_allows": "teamlib.py",     # 定向呈现范围
    "confirm_review_block": "teamlib.py",    # 确认复核身份约束
    "claimable_pool": "teamlib.py",          # 池可认领判据（R6 归位）
    "named_first_claim_block": "poolqueue.py",  # 名下优先 claim 硬门
    "world_inbox_full": "inbox.py",          # 收件箱判读面（R6 下沉）
    "build_world": "inbox.py",              # world 纯判读核心（R6 下沉）
    "parse_contract": "inbox.py",            # 合同机读头解析（R6 下沉）
    "row_excluded": "teamlib.py",            # 板行机读排除名单读法
    "lease_verdict": "rules/lease.py",      # 板行租约/fencing（ops#655）
    "takeover_claim": "rules/lease.py",     # 他人 doing 接管判读
    "claim_transition": "rules/lease.py",   # 认领落行转换
    "guard_command": "rules/command.py",  # 命令评论/CLI 共用 guard（ops#657）
    "command_from_comment": "rules/command.py",
    "command_from_cli": "rules/command.py",
    "is_review_row": "teamlib.py",           # 行同种检测：审查行
    "is_silence_row": "teamlib.py",          # 行同种检测：静默行
    "is_b_proposal_row": "teamlib.py",       # 行同种检测：B 级提议行
    "is_norow_check_row": "teamlib.py",      # 行同种检测：无板行检出行
    "is_origin_check_row": "boardactivity.py",     # 行同种检测：origin 检查行
    "is_clerk_check_row": "boardactivity.py",      # 文员机制检查行同种检测
    "human_done_entries_from_meta": "teamlib.py",  # human 落痕解析
    # 文员动作判据（ops#612 R4）：文本事实解析单点 schema，
    # 动作判读单点 rules.predicates，跨仓关联提取单点 gh.source
    "clean_body": "schema.py",
    "find_command": "schema.py",
    "parse_verdict": "schema.py",
    "parse_rework_done": "schema.py",
    "parse_suspended_review": "schema.py",
    "suspended_review_signal": "rules/reviewhold.py",
    "parse_machine_line": "schema.py",
    "parse_signer": "schema.py",
    "parse_block_line": "schema.py",
    "cross_ref_lint": "schema.py",
    "parse_done_human": "rules/scans.py",
    "done_human_authorized": "rules/scans.py",
    "parse_acceptor_name": "rules/scans.py",
    "src_issue_number": "rules/scans.py",
    # 呈现层纯呈现（ops#613 R5）：stuck/load 判读单点 teamgraph，
    # 新鲜度/配额呈现拼装单点 teamlib
    "stuck_findings": "teamgraph.py",
    "check_no_wait_feature": "gates/mech_gates.py",  # 等待功能禁令门
    "substantive_activity_at": "boardactivity.py",  # 实质板面活动判据（ops#650）
    "gate_resume_at": "boardactivity.py",  # 门控等待活动钟恢复时刻
    "offline_diff": "boardactivity.py",  # 离线差集五类判读
    "title_ref_mentions": "teamlib.py",  # 标题显式仓引用识别
    "title_gate_errors": "teamlib.py",  # 标题门控与机读门控一致性判据
    "fix_inflight_suppression": "boardactivity.py",  # 归因修复在办抑制判据
    "derived_closure_owner": "boardactivity.py",  # 派生收口行落点判据
    "dispatch_protection_lapsed": "boardactivity.py",  # 派单保护提前失效判据（by940528-sudo/muse-ops#1077）
    "personal_owner": "teamlib.py",  # 个人机绑定行判据
    "chain_active": "reconciler/hygiene.py",  # 自派链推进判据
    "board_findings": "teamgraph.py",
    "load_assignable": "teamgraph.py",
    "freshness_line": "teamlib.py",
    "quota_numbers_line": "teamlib.py",
    "quota_exhausted": "rules/quota.py",  # 周用量硬耗尽判据
    "bai0_user_facing_pending": "boardactivity.py",  # bai0 用户面 relay-pending 判据
    "silence_chain_covered": "boardactivity.py",  # 静默链覆盖判据
    "capability_title_gate_errors": "boardactivity.py",  # 能力限定标题一致性判据
    "capability_gate_pending": "boardactivity.py",  # 能力门 confirmed 阻塞判据
    "valid_capability_slug": "boardactivity.py",  # 能力门 slug 判读单点
    "parse_capability_value": "boardactivity.py",  # capability 多 slug 严格解析
    "valid_capability_value": "boardactivity.py",  # capability 整值合法性
    "title_gate_errors": "teamlib.py",  # 标题门控声明一致性判据
    "merge_excluded_backfill": "poolqueue.py",  # excluded 只增不减补登判读
    "capability_pending_candidate": "boardactivity.py",  # capability_pending 单列候选判据
    "capability_holders": "boardactivity.py",  # 机读能力持有者可派判据
    "relay_gate_blockers": "boardactivity.py",  # doing 全 gate relay 行判据
    "ops_linked_numbers": "gh/source.py",
    "close_when_pr_refs": "gh/source.py",
    "detect_loop": "stuckloop.py",  # 卡死循环判定
    "add_loop_guard": "stuckloop.py",  # add 卡点去重门
    "waive_eligibility": "stuckloop.py",  # 广播份额超时豁免门
    "stale_signature": "stuckloop.py",  # 久未更新机读签名
    "is_attribution_row": "boardactivity.py",  # 归因行判读
    "with_origin_meta": "teamlib.py",  # 落行 origin＋时刻带入单点
    "_decide_coverage": "derive.py",  # decide 已裁判读（含归档行）
    "old_head_chain": "selfmerge.py",  # 解冲突自合旧头链判据
}


# *_verdict 命名枚举豁免基线（EXP-0014：集合比对、只缩不增）。
# 每名钉住唯一定义文件并写明非判据理由；新增册外 *_verdict、
# 基线名被登记/删除/搬家/复制后未同批删基线，均红。基线只许
# 随处置变小，新增条目须在 PR 正文单独说明理由并经审查。
VERDICT_EXEMPT_BASELINE = {
    "_guard_verdict": (
        "rules/command.py",
        "私有子判读：guard_command（已登记）按命令名分发的"
        "/verdict 分支，非独立公开判据，登记 guard_command 即"
        "钉住入口单点；本基线另钉其定义文件防复制/搬家"),
    "reconcile_verdict": (
        "reconciler/__init__.py",
        "包级入口包装：只把事件归一后转 command_actions，判读"
        "在 guard_command（已登记）、动作组装在 "
        "reconciler.review.verdict_actions，非判据本身；"
        "原 review.py 同名动作组装已改名 verdict_actions "
        "消除双定义，本基线钉住余下唯一定义文件"),
}


def _verdict_definitions():
    """生产代码全部 *_verdict 函数定义 {名: [相对路径]}。

    含私有名前缀与 async/嵌套定义：改名加下划线或嵌套不得
    绕过枚举（存量 _guard_verdict 即由此纳入处置）。
    """
    found = {}
    for rel in _production_files():
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            tree = ast.parse(f.read(), rel)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef,
                                 ast.AsyncFunctionDef)) \
                    and node.name.endswith("_verdict"):
                found.setdefault(node.name, []).append(rel)
    return found


def _verdict_enumeration_errors(found, single_points, baseline):
    """枚举守卫纯判读：册外/陈尸基线/基线漂移逐条报错。"""
    errors = []
    for name, files in sorted(found.items()):
        if name in single_points:
            continue  # 定义位置由 SinglePointDefinitionTest 钉
        if name not in baseline:
            errors.append(
                f"{name}（{files}）未登记 SINGLE_POINTS 亦不在"
                "豁免基线：新 *_verdict 判据须同批登记清单与 "
                "rules/registry.py criterion 条目，或进带理由的"
                "豁免基线（基线只缩不增，新增须单独说明）")
    for name, (want_file, reason) in sorted(baseline.items()):
        if not str(reason).strip():
            errors.append(f"豁免基线 {name} 理由为空")
        if name in single_points:
            errors.append(
                f"豁免基线 {name} 已登记 SINGLE_POINTS，"
                "须同批删基线（已处置未删基线即红）")
        elif found.get(name) != [want_file]:
            errors.append(
                f"豁免基线 {name} 应只在 {want_file} 定义，实得 "
                f"{found.get(name, [])}：已删除/搬家/复制后须"
                "同批删或改基线并说明，不得留陈尸基线")
    return errors


def _production_files():
    out = []
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs
                   if d not in (".git", "tests", "__pycache__",
                                "board", "board-archive", "stamps",
                                "metrics", "world", "transfer")]
        for name in files:
            if name.endswith(".py") or name == "team":
                out.append(os.path.relpath(
                    os.path.join(base, name), ROOT))
    return sorted(out)


class SinglePointDefinitionTest(unittest.TestCase):
    def test_each_criterion_defined_once_at_registered_point(self):
        found = {name: [] for name in SINGLE_POINTS}
        for rel in _production_files():
            with open(os.path.join(ROOT, rel),
                      encoding="utf-8") as f:
                tree = ast.parse(f.read(), rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) \
                        and node.name in found:
                    found[node.name].append(rel)
        for name, want in SINGLE_POINTS.items():
            self.assertEqual(
                found[name], [want],
                f"{name} 应只在登记单点 {want} 定义，实得 "
                f"{found[name]}（同种判据复制一份即漂移，"
                "ops#611 R3）")



class VerdictEnumerationGuardTest(unittest.TestCase):
    """*_verdict 命名枚举：册外判据不再靠纪律防漏登记。

    覆盖口径此前以 SINGLE_POINTS 为枚举源，册外判据天然不在
    枚举内（pr_ready_verdict 漏登记实证）；本守卫反向枚举生产
    代码定义面，每名须登记或进豁免基线。is_*（多为形状谓词）
    与 *_block（多为呈现拼装）枚举面过宽，本件不纳入，扩面
    判据见交件 PR 正文。
    """

    def test_every_verdict_definition_registered_or_exempt(self):
        self.assertEqual(
            _verdict_enumeration_errors(
                _verdict_definitions(), SINGLE_POINTS,
                VERDICT_EXEMPT_BASELINE), [])

    def test_new_unregistered_verdict_is_red(self):
        errors = _verdict_enumeration_errors(
            {"brand_new_verdict": ["teamlib.py"]},
            SINGLE_POINTS, {})
        self.assertEqual(len(errors), 1)
        self.assertIn("brand_new_verdict", errors[0])

    def test_stale_baseline_is_red(self):
        base = {"x_verdict": ("a.py", "非判据理由")}
        # 已处置（登记）未删基线
        self.assertTrue(_verdict_enumeration_errors(
            {"x_verdict": ["a.py"]}, {"x_verdict": "a.py"}, base))
        # 定义已删未删基线
        self.assertTrue(_verdict_enumeration_errors({}, {}, base))
        # 搬家/复制未同批处置基线
        self.assertTrue(_verdict_enumeration_errors(
            {"x_verdict": ["b.py"]}, {}, base))
        self.assertTrue(_verdict_enumeration_errors(
            {"x_verdict": ["a.py", "b.py"]}, {}, base))
        # 理由为空
        self.assertTrue(_verdict_enumeration_errors(
            {"x_verdict": ["a.py"]}, {},
            {"x_verdict": ("a.py", " ")}))
        # 基线命中且位置未漂移不红
        self.assertEqual(_verdict_enumeration_errors(
            {"x_verdict": ["a.py"]}, {}, base), [])


class PrReadyVerdictRegistrationTest(unittest.TestCase):
    """pr_ready_verdict 登记覆盖：清单在册＋判据行为冒烟。

    注册表侧等值覆盖由 rule_registry_test 复算；此处钉住
    清单条目本身不被静默删去，且登记单点确为可调用判据。
    """

    def test_registered_and_ready_behavior(self):
        self.assertEqual(SINGLE_POINTS["pr_ready_verdict"],
                         "teamlib.py")
        facts = {"ref": "pings#1", "state": "open",
                 "head_sha": "abc123", "base_ref": "main",
                 "mergeable_state": "clean", "mergeable": True,
                 "draft": False, "checks": [],
                 "checks_error": "", "title": "t"}
        chain = {"ok": True, "approvers": ["bai11"],
                 "missing": []}
        v = teamlib.pr_ready_verdict(facts, chain, now=1797584000)
        self.assertEqual(v["kind"], "ready")


class IdempotencyBehaviorTest(unittest.TestCase):
    def test_obligation_key_ref_and_title_forms_same_key(self):
        k1 = teamlib.obligation_key(
            "pool", "ops#611", "[工具] 判据单点", "work")
        k2 = teamlib.obligation_key(
            "POOL", "by940528-sudo/muse-ops#611",
            "工具判据单点", "WORK")
        self.assertTrue(k1)
        self.assertEqual(k1, k2)

    def test_same_obligation_rows_explicit_idem_not_bypassed(self):
        auto = teamlib.obligation_key("pool", "ops#611", "同题", "")
        rows = [{"id": 1, "state": "ready", "owner": "pool",
                 "ref": "ops#611", "title": "同题", "kind": "",
                 "meta": "idem=explicit-key;idem_explicit=1"}]
        self.assertEqual(
            teamlib.same_obligation_rows(rows, auto), [])
        self.assertEqual(
            [r["id"] for r in teamlib.same_obligation_rows(
                rows, "explicit-key")], [1])


class ReviewExclusionBehaviorTest(unittest.TestCase):
    PR = {"author": "bai1", "head_pusher": "bai2",
          "head_sha": "abc1234",
          "verdicts": [
              {"by": "bai3", "value": "changes",
               "head_sha": "old9999", "at": "2026-12-18T00:00:00Z"},
              {"by": "bai4", "value": "approve",
               "head_sha": "abc1234", "at": "2026-12-18T01:00:00Z"}]}

    def test_first_stage_excludes_author_pusher_approver(self):
        self.assertEqual(
            derive.review_excluded(self.PR, approvers=("bai4",)),
            ["bai1", "bai2", "bai4"])

    def test_second_stage_adds_prior_verdict_authors(self):
        out = derive.review_excluded(
            self.PR, approvers=("bai4",), second_stage=True)
        self.assertIn("bai3", out)  # 旧头打回者不得再充第二审

    def test_presentation_and_confirm_boundary(self):
        ob = {"presentation": "targeted",
              "presented_to": ["bai5"], "expand_at": 2000,
              "confirm_reviewer": "bai5"}
        self.assertFalse(teamlib.presentation_allows(ob, "bai6", 1000))
        self.assertTrue(teamlib.presentation_allows(ob, "bai6", 2000))
        self.assertIsNotNone(
            teamlib.confirm_review_block(ob, "bai6", 1000))
        self.assertIsNone(teamlib.confirm_review_block(ob, "bai5", 1000))
        self.assertIsNone(
            teamlib.confirm_review_block(ob, "bai6", 2000))


class LeaseBehaviorTest(unittest.TestCase):
    def test_stale_held_unknown_and_push_renew(self):
        row = {"state": "doing", "lease_until": 1000, "meta": ""}
        self.assertTrue(lease_verdict(
            row, 2000, branch_fact_known=True)["stale"])
        held = dict(row, meta="hold=等窗")
        v = lease_verdict(held, 2000, branch_fact_known=True)
        self.assertFalse(v["stale"] or v["unknown"])
        declared = dict(row, branch="work/x")
        v = lease_verdict(declared, 2000)
        self.assertTrue(v["unknown"])  # 分支事实取不到不误判 stale
        v = lease_verdict(
            declared, 2000, branch_pushed_at=1900,
            branch_fact_known=True)
        self.assertFalse(v["stale"] or v["unknown"])  # 推送续期


class CloseAndSameKindBehaviorTest(unittest.TestCase):
    def test_close_verdict_blocked_by_open_linked_pr(self):
        facts = {
            "issues": [{"repo": "by940528-sudo/muse-ops",
                        "number": 611, "state": "open",
                        "title": "R3", "body": ""}],
            "prs": [{"repo": "by940528-sudo/muse-pings",
                     "number": 240, "state": "open",
                     "merged_at": None, "title": "R3",
                     "body": "关联：by940528-sudo/muse-ops#611"}],
        }
        board = [{"id": 4348, "state": "done", "ref": "ops#611",
                  "kind": "work", "src": "", "title": "R3"}]
        from rules.close import close_rule
        out = close_rule(facts, board)["verdicts"]
        verdict = out["by940528-sudo/muse-ops#611"]
        self.assertFalse(verdict["pending_close"])
        self.assertEqual(verdict["open_linked_prs"],
                         ["by940528-sudo/muse-pings#240"])

    def test_second_review_obligation_selection(self):
        obs = [
            {"subtype": "", "target": {"ref": "pings#240"}},
            {"subtype": "second-review",
             "target": {"ref": "by940528-sudo/muse-pings#240"}},
        ]
        self.assertIs(
            derive.second_review_obligation(obs, "PINGS#240"),
            obs[1])
        self.assertIsNone(
            derive.second_review_obligation(obs, "pings#241"))

    def test_row_kind_detection_single_semantics(self):
        # 标题正文提及 [审] 不是审查行（首标记口径，旧 clerk
        # 子串版误认）；裸「审查：」首标记是审查行（旧版漏认）
        self.assertFalse(teamlib.is_review_row(
            {"kind": "", "title": "[工作] 落 [审] 行请复核"}))
        self.assertTrue(teamlib.is_review_row(
            {"kind": "", "title": "审查：pings#240"}))
        # 标题含「静默」的实质行不是静默行（不靠标题猜）
        self.assertFalse(teamlib.is_silence_row(
            {"kind": "work", "title": "静默检出修复", "src": ""}))
        self.assertTrue(teamlib.is_silence_row(
            {"kind": "", "title": "x", "src": "clerk-silence-bai1"}))
        self.assertTrue(teamlib.is_b_proposal_row(
            {"src": "b-proposal-611"}))
        self.assertTrue(teamlib.is_norow_check_row(
            {"kind": "check", "src": "ops-issue-norow-611"}))
        self.assertFalse(teamlib.is_norow_check_row(
            {"kind": "work", "src": "ops-issue-norow-611"}))
        # 文员机制检查行：origin 检查须 kind=check＋src 前缀，
        # 标题提及不算；四类并入 is_clerk_check_row，实质行不入
        self.assertTrue(boardactivity.is_origin_check_row(
            {"kind": "check", "src": "origin-check:muse-ops#842"}))
        self.assertFalse(boardactivity.is_origin_check_row(
            {"kind": "work", "src": "origin-check:muse-ops#842"}))
        for r in ({"kind": "check", "src": "origin-check:muse-ops#842"},
                  {"kind": "check", "src": "b-proposal-611"},
                  {"kind": "silence", "src": ""},
                  {"kind": "check", "src": "ops-issue-norow-611"}):
            self.assertTrue(boardactivity.is_clerk_check_row(r), r)
        self.assertFalse(boardactivity.is_clerk_check_row(
            {"kind": "work", "src": "", "title": "origin 检查修复"}))

    def test_human_done_parse(self):
        meta = {"human_done": '[{"who": "user"}, 1, "x"]'}
        self.assertEqual(
            teamlib.human_done_entries_from_meta(meta),
            [{"who": "user"}])
        self.assertEqual(
            teamlib.human_done_entries_from_meta(
                {"human_done": "坏JSON"}), [])


class ClerkCriteriaBehaviorTest(unittest.TestCase):
    """R4 归位判读行为：动作层只消费结论，判读口径在此钉住。"""

    def test_done_human_parse_and_authorization(self):
        self.assertEqual(
            predicates.parse_done_human("human:亲读 ｜ 备注", "bai7"),
            ("bai7", "亲读"))
        self.assertEqual(
            predicates.parse_done_human("human:user:亲读", "bai0"),
            ("user", "亲读"))
        self.assertIsNone(
            predicates.parse_done_human("亲读", "bai7"))
        self.assertEqual(
            predicates.parse_done_human("human:｜x", "bai7"),
            ("bai7", ""))
        self.assertTrue(predicates.done_human_authorized(
            "user", "bai0"))
        self.assertFalse(predicates.done_human_authorized(
            "user", "bai7"))
        self.assertTrue(predicates.user_mention_item("1001:bai3"))
        self.assertFalse(predicates.user_mention_item("亲读"))

    def test_acceptor_and_src_number(self):
        self.assertEqual(predicates.parse_acceptor_name(
            "验收人：bai3。池审", "bai1"), "bai3")
        self.assertEqual(predicates.parse_acceptor_name(
            "验收人：pool", "bai1"), "池内认领者")
        self.assertEqual(predicates.parse_acceptor_name(
            "无声明", "bai1"), "bai1")
        self.assertEqual(predicates.src_issue_number(
            "ops-issue-norow-612", "ops-issue-norow-"), 612)
        self.assertIsNone(predicates.src_issue_number(
            "ops-issue-norow-612x", "ops-issue-norow-"))
        self.assertEqual(predicates.src_issue_number(
            "origin-check:muse-ops#612", "origin-check:muse-ops#"), 612)

    def test_text_parse_single_point_behavior(self):
        self.assertEqual(
            schema.parse_verdict("[bai1]\n/verdict changes@abc1234 ｜ 改"),
            {"action": "changes", "sha": "abc1234", "reason": "改"})
        self.assertIsNone(schema.parse_verdict("> /verdict approve"))
        self.assertTrue(schema.parse_rework_done("[bai1] 返工交件"))
        self.assertFalse(schema.parse_rework_done("> 返工交件"))
        ml = schema.parse_machine_line(
            "代次：板行 4349 gen=2\n审查者：pool", ["bai8"])
        self.assertTrue(ml["valid"])
        self.assertEqual(ml["gen"], "2")

    def test_ops_linked_numbers(self):
        self.assertEqual(gh.ops_linked_numbers(
            "muse-pings", "t", "Closes by940528-sudo/muse-ops#612"),
            [612])
        self.assertEqual(gh.ops_linked_numbers(
            "muse-pings", "ops#612 顺带提及", ""), [])
        self.assertEqual(gh.close_when_pr_refs(
            "close_when: pr_merged(by940528-sudo/muse-pings#240)"),
            [("muse-pings", 240)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
