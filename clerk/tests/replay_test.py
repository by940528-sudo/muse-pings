#!/usr/bin/env python3
"""文员干跑回放测试（收敛稿 §7 验收表）。

用合成夹具回放两起事故，冻结时刻 --now 1796837700（2026-12-10 02:35 JST）：
  A. #89 三个 PR 合入 -> 3 行 done + 核关闭条件行 + 板视图首行草稿
     （#89 正文无“关闭条件：机械”声明，故不代关，只建核查行）
  B/C. #230 只发评论请 bai0 确认（无 /ask）-> 无斜杠命令不动作
     （评论不承载义务）；重放一次（去重记录已含 comment-9001）-> 跳过，零草稿
  D. 额度线函数（纯函数单测）：用户原例三点＋bai4 实况（auto_assign_eligible
     生产无调用方，R4 随别名同批删除，ops#93 登记）
  E. #89 单据关闭 -> 只置 ref=issue-89 的行 done；板视图 note 按实际匹配
     情况措辞，不谎称「全部板行 done」（自审新发现 S1）
  F. PR 开出／更新（派生单轨）：机读行完整 -> 存量待审行刷新、无存量行
     不预落待审行（derive 派生呈现）；缺机读行 -> 评论一次＋建「补机读
     行」行（已有补行不再提醒）；补上机读行后编辑事件 -> 补行置 done；
     变体标题（[一审]/[复审]/“审 PR …”）的待审行也认得出，只刷新
  G. /verdict（2026-12-11 新规一审制＋派生单轨）：通过／approve-final／
     打回 -> 认领行收口 done，下一步义务由 derive 派生，不转合入/返工
     行；非审查者／未署名／无理由 -> 不执行；变体标题行可落 verdict
  H. /ask（第 2 步）：完整格式 -> 建行（默认与期限记进行标题，确认文本进 meta.note）
     （行号、owner）；缺省默认无、期限 4h；同请求行已在 -> 不再建行
  J. /blocked（第 3 步首件）：完整格式 -> 行 blocked_by＋对象，确认文本进 meta.note
     （到期动作记入计划文本）；缺到期动作 -> needs-human 真建行请补，不登记；对象已在等 -> 不重复；
     本线程无署名者未 done 的行 -> 不登记
  K. 定时扫描·老化（第 3 步-2）：/ask 行到期未复 -> 默认生效翻转（bai0 24 小时否决窗）；未到期／已翻转不动；到期无默认 -> 不翻转，只置 due_alerted 标记
  L. 定时扫描·静默检出（第 3 步-3，ops#198）：阈值＝期望间隔＋15 分钟宽限（其余成员恒定 15 分钟→阈值 30 分钟；bai0 按用量档位 45↔120 分钟、缺额度按快档）；戳龄超阈值即 L1 文员 /ask，不以有未阻塞行为前提（无行／全行合法等待同样落行、文案注明行况）；已问两轮无应答 -> 升级落池行／改派；已问未满两轮 -> 不重复 /ask（报等待与下轮判读）；升级行已建未关闭 -> 不重复升级；戳整体缺失 -> 整轮跳过只留注记，不点名（硬约束）
  N. /handoff（第 3 步-5）：完整格式 -> 本线程署名者未 done 行交接（doing 优先、gen+1），确认文本进 meta.note；缺交接说明 -> needs-human 真建行请补；对象即本人／本线程无署名者行 -> 不交接
  P. PR 未合入关闭（旧工具审计 B 补）：不自动 done 其未完行，建「核去向」行给作者；无未完行 -> 无动作
  X. 跨仓对账（M7）：schedule 快照与活板对账——派生单轨不补建审查行，
     存量行收尾/销重、已合入 PR 关联机械单真关单＋回执；单仓快照失败
     出声跳过；执行级断言验重放幂等
硬约束断言：回放前后夹具板行文件字节不变；--live 未放行时被拒绝（退出码 2）。

用法：python3 clerk/tests/replay_test.py [-v]
"""
import hashlib
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
FIX = os.path.join(HERE, "fixtures")
NOW = "1796837700"  # 2026-12-10 02:35 JST
NOW_I = 1796837700

# 派生单轨（by940528-sudo/muse-ops#300 子单 2D-A 删回滚开关与文员
# 落行判读生成器）；派生呈现夹具见 review_chain_test.py。
sys.path.insert(0, ROOT)
import reconciler as clerk_mod  # noqa: E402  （纯函数单测用；回放仍走子进程）
import schema  # noqa: E402
import store  # noqa: E402
import teamlib  # noqa: E402


def run(*args):
    cmd = [sys.executable, "-m", "reconciler", "--dry-run",
           "--now", NOW, *args]
    return subprocess.run(cmd, capture_output=True, text=True,
                          timeout=60, cwd=ROOT)


def run_stamps(*args):
    """带戳目录的回放（第 2 步 /verdict 回放用）。"""
    return run("--stamps-dir", os.path.join(FIX, "stamps-f"), *args)


def digest_tree(root):
    out = {}
    for dirpath, _dirs, files in os.walk(root):
        for name in sorted(files):
            path = os.path.join(dirpath, name)
            with open(path, "rb") as f:
                out[os.path.relpath(path, root)] = hashlib.sha256(f.read()).hexdigest()
    return out


class ReplayTest(unittest.TestCase):
    def test_a_89_three_prs_merged(self):
        before = digest_tree(os.path.join(FIX, "board-a"))
        outs = []
        for pr in ("pr-101", "pr-102", "pr-103"):
            r = run("--event-name", "pull_request",
                    "--event-file", os.path.join(FIX, f"{pr}.json"),
                    "--board-dir", os.path.join(FIX, "board-a"))
            self.assertEqual(r.returncode, 0, r.stderr)
            outs.append(r.stdout)
        joined = "\n".join(outs)
        # 3 行 done（每 PR 各一行）
        for rid in ("#201", "#202", "#203"):
            self.assertIn(f"行 {rid} 置 done", joined)
        # Closes #89：#89 无机械声明 -> 建核关闭条件行给首行 owner（bai2），不代关
        self.assertIn("建「核关闭条件」行给 bai2：ref=trpg#89", joined)
        self.assertNotIn("关单 #89", joined)
        # 板视图首行草稿（只由带 Closes 的 PR 触发一次）
        self.assertEqual(joined.count("单 #89 首行草稿"), 1)
        # 板视图按“计划后”状态算：#201 已 done，球转给下一行 #202 的 bai3
        self.assertIn("【板视图｜2026-12-10 02:35 JST】球在 bai3 · 行 #202（doing）", joined)
        self.assertIn("PR #101 已合入，待核关闭条件", joined)
        # 干跑：实际写入永远 0
        self.assertIn("实际写入 0 项", joined)
        # 硬约束：夹具板行文件字节不变
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-a")))


    def test_c_230_replay_is_deduped(self):
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "comment-230.json"),
                "--board-dir", os.path.join(FIX, "board-b"),
                "--dedup-file", os.path.join(FIX, "dedup-230.json"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("重复事件，已去重（key=comment-9001）", r.stdout)
        self.assertNotIn("提醒一次", r.stdout)
        self.assertNotIn("草稿｜", r.stdout)

    def test_e_89_issue_closed_note_matches_reality(self):
        # E. #89 单据关闭 -> 只置 ref=issue-89 的行 done；板视图 note 按实际
        # 匹配情况措辞，不谎称「全部板行 done」（自审新发现 S1）。
        before = digest_tree(os.path.join(FIX, "board-e"))
        r = run("--event-name", "issues",
                "--event-file", os.path.join(FIX, "issue-89.json"),
                "--board-dir", os.path.join(FIX, "board-e"))
        self.assertEqual(r.returncode, 0, r.stderr)
        # 只 done issue-89 行；同单 pr-101 行与他单 issue-90 行不动
        self.assertIn("行 #301 置 done", r.stdout)
        self.assertNotIn("行 #302 置 done", r.stdout)
        self.assertNotIn("行 #303 置 done", r.stdout)
        # 板视图：球转给下一活行 #302 的 bai3；note 如实写 1 行 done、仍有 2 行未 done
        self.assertIn("【板视图｜2026-12-10 02:35 JST】球在 bai3 · 行 #302（doing）", r.stdout)
        self.assertIn("单已关闭，本单 1 行 done，板上仍有 2 行未 done", r.stdout)
        self.assertNotIn("全部板行 done", r.stdout)
        self.assertIn("实际写入 0 项", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-e")))
        # 全 done 情形：板上只剩被关单的这一行时才称「全部板行 done」
        before2 = digest_tree(os.path.join(FIX, "board-e2"))
        r2 = run("--event-name", "issues",
                 "--event-file", os.path.join(FIX, "issue-89.json"),
                 "--board-dir", os.path.join(FIX, "board-e2"))
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("行 #311 置 done", r2.stdout)
        self.assertIn("单已关闭，全部板行 done", r2.stdout)
        self.assertIn("球在 bai2 · 行 #311 已 done", r2.stdout)
        self.assertEqual(before2, digest_tree(os.path.join(FIX, "board-e2")))
        # 零匹配情形：板上只有 pr-N 行，零行 done，note 如实写无匹配
        before3 = digest_tree(os.path.join(FIX, "board-a"))
        r3 = run("--event-name", "issues",
                 "--event-file", os.path.join(FIX, "issue-89.json"),
                 "--board-dir", os.path.join(FIX, "board-a"))
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertNotIn("置 done", r3.stdout)
        self.assertIn("单已关闭，本单无匹配板行", r3.stdout)
        self.assertEqual(before3, digest_tree(os.path.join(FIX, "board-a")))

    def test_f_pr_opened_review_row(self):
        # F1. 机读行完整、待审行已在 -> 刷新待审行，不新建
        # 带 stamps-f：成员集合改现算后（戳∪板行 owner），场景须如
        # 生产一样带戳，否则引用板外成员（bai3/bai5）的机读行会被
        # 误判无效——生产板/戳恒全量，不存在此缺口。
        before = digest_tree(os.path.join(FIX, "board-f"))
        r = run_stamps("--event-name", "pull_request",
                "--event-file", os.path.join(FIX, "pr-opened-201.json"),
                "--board-dir", os.path.join(FIX, "board-f"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("刷新待审行 #401（owner=bai2，PR #201 有更新）", r.stdout)
        self.assertNotIn("建待审行给", r.stdout)
        self.assertNotIn("草稿｜", r.stdout)
        self.assertIn("实际写入 0 项", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-f")))
        # F2. 机读行完整、待审行不在 -> 不预落待审行，derive 派生呈现
        r2 = run_stamps("--event-name", "pull_request",
                 "--event-file", os.path.join(FIX, "pr-opened-204.json"),
                 "--board-dir", os.path.join(FIX, "board-f"))
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("派生驱动：PR #204 待审义务由 derive 收件箱＋池认领呈现，文员不预落待审行", r2.stdout)
        self.assertNotIn("建待审行给", r2.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-f")))

    def test_f_pr_opened_missing_machine_line(self):
        # F3. 缺机读行、无补行 -> 评论一次＋建「补机读行」行给作者
        before = digest_tree(os.path.join(FIX, "board-f"))
        r = run("--event-name", "pull_request",
                "--event-file", os.path.join(FIX, "pr-opened-203.json"),
                "--board-dir", os.path.join(FIX, "board-f"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("建「补机读行」行给 bai4：ref=pings#203，PR #203 缺机读行（缺审查者）", r.stdout)
        self.assertIn("草稿｜@bai4 PR #203 正文开头缺有效的机读行（缺审查者），审查义务无法派生呈现。", r.stdout)
        self.assertIn("草稿｜请按模板补首行：`Agent: baiN`＋`审查者：pool`", r.stdout)
        self.assertIn("实际写入 0 项", r.stdout)
        # F4. 缺机读行、补行已在 -> 不再提醒、不建行
        r2 = run("--event-name", "pull_request",
                 "--event-file", os.path.join(FIX, "pr-opened-202.json"),
                 "--board-dir", os.path.join(FIX, "board-f"))
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("补机读行行 #402 已在，不再提醒", r2.stdout)
        self.assertNotIn("建「补机读行」行给", r2.stdout)
        self.assertNotIn("草稿｜", r2.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-f")))
        # F4b. 缺机读行、连执行人代号都没有 -> 补机读行行暂缓，改在 PR 上
        # 发提示评论（2026-12-11 修：旧版只留日志草稿、从未真发，#39/#45/#46）
        r3 = run_stamps("--event-name", "pull_request",
                 "--event-file", os.path.join(FIX, "pr-opened-205.json"),
                 "--board-dir", os.path.join(FIX, "board-f"))
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertIn("PR #205 缺机读行（缺审查者），且执行人代号未知，补机读行行暂缓，在 PR 上发提示评论", r3.stdout)
        self.assertIn("草稿｜PR #205 正文开头缺有效的机读行（缺审查者），审查义务无法派生呈现，也无法确定执行人代号。", r3.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-f")))

    def test_f_pr_edited_adds_machine_line(self):
        # F5. 补上机读行后编辑事件 -> 补行置 done，待审义务派生呈现
        before = digest_tree(os.path.join(FIX, "board-f"))
        r = run_stamps("--event-name", "pull_request",
                "--event-file", os.path.join(FIX, "pr-edited-202.json"),
                "--board-dir", os.path.join(FIX, "board-f"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("行 #402 置 done（机读行已补，ref=pings#202）", r.stdout)
        self.assertIn("派生驱动：PR #202 待审义务由 derive", r.stdout)
        self.assertNotIn("建待审行给", r.stdout)
        self.assertIn("实际写入 0 项", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-f")))

    def test_f_pr_opened_variant_titles(self):
        # F6. 一审打回 B：待审行标题谓词放宽——[一审]/“审 PR …”形标题也认得
        # 出，synchronize／开出只刷新、不重复建行。
        before = digest_tree(os.path.join(FIX, "board-i"))
        # synchronize PR #231，[一审] 行 #431 在位 -> 只刷新
        r = run("--event-name", "pull_request",
                "--event-file", os.path.join(FIX, "pr-sync-231.json"),
                "--board-dir", os.path.join(FIX, "board-i"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("刷新待审行 #431（owner=bai2，PR #231 有更新）", r.stdout)
        self.assertNotIn("建待审行给", r.stdout)
        self.assertIn("实际写入 0 项", r.stdout)
        # opened PR #233，“审 PR …”行 #433 在位 -> 只刷新
        r2 = run("--event-name", "pull_request",
                 "--event-file", os.path.join(FIX, "pr-opened-233.json"),
                 "--board-dir", os.path.join(FIX, "board-i"))
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("刷新待审行 #433（owner=bai3，PR #233 有更新）", r2.stdout)
        self.assertNotIn("建待审行给", r2.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-i")))

    def test_g_verdict_approve_to_merge(self):
        # G1. 一审通过 -> 认领行收口 done，merge-ready 由 derive 派生
        before = digest_tree(os.path.join(FIX, "board-g"))
        r = run_stamps("--event-name", "issue_comment",
                       "--event-file", os.path.join(FIX, "verdict-approve-211.json"),
                       "--board-dir", os.path.join(FIX, "board-g"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("派生驱动：认领行 #411 /verdict approve 收口 done", r.stdout)
        self.assertNotIn("放行给二审", r.stdout)
        self.assertIn("实际写入 0 项", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-g")))

    def test_g_verdict_second_approve_to_merge(self):
        # G2. 待审行（旧二审行）通过 -> 同样收口 done
        before = digest_tree(os.path.join(FIX, "board-g"))
        r = run_stamps("--event-name", "issue_comment",
                       "--event-file", os.path.join(FIX, "verdict-approve-212.json"),
                       "--board-dir", os.path.join(FIX, "board-g"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("派生驱动：认领行 #412 /verdict approve 收口 done", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-g")))

    def test_g_verdict_approve_final(self):
        # G3. 一审行上 approve-final -> 同义收口 done
        before = digest_tree(os.path.join(FIX, "board-g"))
        r = run_stamps("--event-name", "issue_comment",
                       "--event-file", os.path.join(FIX, "verdict-final-211.json"),
                       "--board-dir", os.path.join(FIX, "board-g"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("派生驱动：认领行 #411 /verdict approve-final 收口 done", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-g")))

    def test_g_verdict_changes_back_to_author(self):
        # G4. 打回 -> 认领行收口 done，rework 由 derive 派生进作者收件箱
        before = digest_tree(os.path.join(FIX, "board-g"))
        r = run_stamps("--event-name", "issue_comment",
                       "--event-file", os.path.join(FIX, "verdict-changes-213.json"),
                       "--board-dir", os.path.join(FIX, "board-g"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("派生驱动：认领行 #413 /verdict changes 收口 done", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-g")))

    def test_g_verdict_guards(self):
        # G5. 非审查者署名 -> 不执行；未署名 -> 不执行；打回无理由 -> 只留草稿请补理由
        before = digest_tree(os.path.join(FIX, "board-g"))
        r = run_stamps("--event-name", "issue_comment",
                       "--event-file", os.path.join(FIX, "verdict-wrong-211.json"),
                       "--board-dir", os.path.join(FIX, "board-g"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("/verdict 署名 bai5 非当前审查者（行 #411 owner=bai2），不执行", r.stdout)
        r2 = run_stamps("--event-name", "issue_comment",
                        "--event-file", os.path.join(FIX, "verdict-nosign-211.json"),
                        "--board-dir", os.path.join(FIX, "board-g"))
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("/verdict 未署名 [代号]，无法核对审查者身份，不执行（#211）", r2.stdout)
        r3 = run_stamps("--event-name", "issue_comment",
                        "--event-file", os.path.join(FIX, "verdict-noreason-213.json"),
                        "--board-dir", os.path.join(FIX, "board-g"))
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertIn("/verdict changes 未附理由，行 #413 不动，建行请 bai2 补理由", r3.stdout)
        self.assertIn("草稿｜@bai2 打回请附一句理由：`/verdict changes ｜ 理由`，文员才能把行 #413 落到下一步。", r3.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-g")))

    def test_g_verdict_variant_titles(self):
        # G6. 一审打回 B：变体标题的待审行也能落 /verdict——[一审]／[复审]／
        # “审 PR …”行通过均收口 done（一审制，自由文本不解析链位）。
        before = digest_tree(os.path.join(FIX, "board-i"))
        r = run_stamps("--event-name", "issue_comment",
                       "--event-file", os.path.join(FIX, "verdict-approve-231.json"),
                       "--board-dir", os.path.join(FIX, "board-i"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("派生驱动：认领行 #431 /verdict approve 收口 done", r.stdout)
        r2 = run_stamps("--event-name", "issue_comment",
                        "--event-file", os.path.join(FIX, "verdict-approve-232.json"),
                        "--board-dir", os.path.join(FIX, "board-i"))
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("派生驱动：认领行 #432 /verdict approve 收口 done", r2.stdout)
        r3 = run_stamps("--event-name", "issue_comment",
                        "--event-file", os.path.join(FIX, "verdict-approve-233.json"),
                        "--board-dir", os.path.join(FIX, "board-i"))
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertIn("派生驱动：认领行 #433 /verdict approve 收口 done", r3.stdout)
        self.assertIn("实际写入 0 项", r3.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-i")))

    def test_g_verdict_approve_needs_reason(self):
        # G7. 一审打回 D：approve 无理由 -> 只留草稿请补理由（与 changes 同口径；
        # v2 §4 格式要求理由对两者都有）。
        before = digest_tree(os.path.join(FIX, "board-g"))
        r = run_stamps("--event-name", "issue_comment",
                       "--event-file", os.path.join(FIX, "verdict-approve-noreason-214.json"),
                       "--board-dir", os.path.join(FIX, "board-g"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("/verdict approve 未附理由，行 #413 不动，建行请 bai2 补理由", r.stdout)
        self.assertIn("草稿｜@bai2 通过请附一句理由：`/verdict approve ｜ 理由`，文员才能把行 #413 落到下一步。", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-g")))

    def test_h_ask_full(self):
        # H1. 完整 /ask -> 建行（行号以落盘实号为准）＋确认文本进 meta.note
        before = digest_tree(os.path.join(FIX, "board-h"))
        r = run_stamps("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "ask-221.json"),
                "--board-dir", os.path.join(FIX, "board-h"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("建行给 bai3（行号以落盘实号为准）：ref=pings#221，标题「[问] 请确认 #221 的关闭条件 ｜ 默认：若无异议则按机械关闭 ｜ 期限：4h（至 2026-12-10 06:35 JST）」", r.stdout)
        self.assertIn("草稿｜@bai4 已建行 #{row_id} 给 @bai3：请确认 #221 的关闭条件。", r.stdout)
        self.assertIn("草稿｜默认：若无异议则按机械关闭；期限 4h（至 2026-12-10 06:35 JST，到期未复则默认生效，bai0 有 24 小时否决窗）。", r.stdout)
        self.assertIn("实际写入 0 项", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-h")))

    def test_h_ask_minimal_defaults(self):
        # H2. 只有 @对象＋所求 -> 默认无、期限 4h
        before = digest_tree(os.path.join(FIX, "board-h"))
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "ask-min-222.json"),
                "--board-dir", os.path.join(FIX, "board-h"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("建行给 bai5（行号以落盘实号为准）：ref=pings#222，标题「[问] 请看一下 #222 ｜ 默认：无 ｜ 期限：4h（至 2026-12-10 06:35 JST）」", r.stdout)
        self.assertIn("草稿｜默认：无；期限 4h（至 2026-12-10 06:35 JST", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-h")))

    def test_h_ask_duplicate_noop(self):
        # H3. 同请求行已在 -> 不再建行
        before = digest_tree(os.path.join(FIX, "board-h2"))
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "ask-221.json"),
                "--board-dir", os.path.join(FIX, "board-h2"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("同请求行 #422 已在（owner=bai3），不再建行", r.stdout)
        self.assertNotIn("建行 #", r.stdout)
        self.assertNotIn("草稿｜", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-h2")))

    def test_live_refused_without_enable(self):
        # 不带 --dry-run 时 live 未放行仍拒绝（--dry-run 覆盖 live
        # 的语义由 Ops94Test 钉住，故此处直调子进程不经 run()）。
        env = {k: v for k, v in os.environ.items()
               if k not in ("CLERK_LIVE_ENABLE", "CLERK_MODE")}
        for extra in (["--live"], ["--mode", "live"]):
            r = subprocess.run(
                [sys.executable, "-m", "reconciler", "--now", NOW, *extra,
                 "--event-name", "schedule",
                 "--event-file", os.path.join(FIX, "comment-230.json"),
                 "--board-dir", os.path.join(FIX, "board-b")],
                capture_output=True, text=True, timeout=60, env=env, cwd=ROOT)
            self.assertEqual(r.returncode, 2)
            self.assertIn("CLERK_LIVE_ENABLE=1", r.stderr)

    def test_j_blocked_full(self):
        # J1. 完整 /blocked -> 行 blocked_by＋对象，确认文本进 meta.note（到期动作记入计划文本）
        before = digest_tree(os.path.join(FIX, "board-j"))
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "blocked-231.json"),
                "--board-dir", os.path.join(FIX, "board-j"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("行 #204 登记合法等待：blocked_by+=#149（到期动作：落点裁定到即推分支开 PR）", r.stdout)
        self.assertIn("草稿｜@bai4 已登记合法等待：行 #204 blocked_by=#149，到期动作：落点裁定到即推分支开 PR。静默检出将跳过此行直至等待解除。", r.stdout)
        self.assertIn("实际写入 0 项", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-j")))

    def test_j_blocked_missing_action(self):
        # J2. 缺到期动作 -> needs-human 真建行请补，不登记
        before = digest_tree(os.path.join(FIX, "board-j"))
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "blocked-min-232.json"),
                "--board-dir", os.path.join(FIX, "board-j"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("/blocked 未附到期动作，行不动（#229）", r.stdout)
        self.assertIn("草稿｜@bai4 登记合法等待请补到期动作：`/blocked bai0 ｜ 到期动作`", r.stdout)
        self.assertIn("计划写入 1 项", r.stdout)  # needs-human 真建行计写入
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-j")))

    def test_j_blocked_duplicate_noop(self):
        # J3. 对象已在等 -> 不再重复登记
        before = digest_tree(os.path.join(FIX, "board-j2"))
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "blocked-dup-233.json"),
                "--board-dir", os.path.join(FIX, "board-j2"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("行 #204 已在等 #149，不再重复登记", r.stdout)
        self.assertNotIn("草稿｜", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-j2")))

    def test_j_blocked_no_row(self):
        # J4. 本线程无署名者未 done 的行 -> 不登记
        before = digest_tree(os.path.join(FIX, "board-b"))
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "blocked-norow-234.json"),
                "--board-dir", os.path.join(FIX, "board-b"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("本线程无 bai4 未 done 的行，/blocked 无行可登记（#230）", r.stdout)
        self.assertNotIn("草稿｜", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-b")))

    def test_k_aging_ask_flip(self):
        # K1. /ask 到期翻转：#501 到期未复 -> 默认生效；#502 未到期、#503 已翻转不动
        before = digest_tree(os.path.join(FIX, "board-k"))
        r = run("--event-name", "schedule",
                "--event-file", os.path.join(FIX, "scan-501.json"),
                "--board-dir", os.path.join(FIX, "board-k"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("行 #501 /ask 到期翻转：默认「若无异议则按机械关闭」生效", r.stdout)
        self.assertIn("bai0 否决窗至 2026-12-11 01:35 JST", r.stdout)
        self.assertNotIn("行 #502 /ask 到期翻转", r.stdout)
        self.assertNotIn("行 #503 /ask 到期翻转", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-k")))


    def test_p_pr_closed_unmerged_check_row(self):
        # P1. PR 未合入关闭：未完行 #951 不自动 done，建核去向行；
        # 已 done 行与他单行不牵动。身份口径（外部评审 P0-3）：PR 正文
        # 无机读行 -> 取不到执行人，行落 bai0 并标「身份缺失」，
        # 不许拿 GitHub 登录名（夹具里是 bai4）当作者代号。
        r = run("--event-name", "pull_request",
                "--event-file", os.path.join(FIX, "pr-closed-281.json"),
                "--board-dir", os.path.join(FIX, "board-p"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("建「核 PR 未合入关闭去向」行给 pool（身份缺失：PR 正文无机读行执行人，暂落 pool）", r.stdout)
        self.assertIn("其未完行 #951 不自动 done", r.stdout)
        self.assertNotIn("行 #951 置 done", r.stdout)
        self.assertNotIn("行 #953 置 done", r.stdout)

    def test_p_pr_closed_with_machine_line_author(self):
        # P2. PR 正文有机读行执行人 -> 核去向行给执行人本人，无身份缺失标
        r = run("--event-name", "pull_request",
                "--event-file", os.path.join(FIX, "pr-closed-282.json"),
                "--board-dir", os.path.join(FIX, "board-p2"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("建「核 PR 未合入关闭去向」行给 bai4：", r.stdout)
        self.assertNotIn("身份缺失", r.stdout)
        self.assertIn("其未完行 #961 不自动 done", r.stdout)

    def _scan(self, stamps_dir, board_dir):
        return run("--stamps-dir", os.path.join(FIX, stamps_dir),
                   "--event-name", "schedule",
                   "--event-file", os.path.join(FIX, "scan-601.json"),
                   "--board-dir", os.path.join(FIX, board_dir))

    def test_l_silence_l1_ask_all_row_states(self):
        # L1（ops#198）. bai2 静默 200 分钟且有未阻塞行 -> /ask；bai3
        # 全行合法等待、bai4 无行 -> 同样 /ask（断戳本身即处置对象），
        # 文案注明行况；新戳无字段按快档阈值 30 分钟；无 L2
        r = self._scan("stamps-l1", "board-l1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("L1 静默检出：bai2 戳龄 200 分钟（>阈值 30 分钟＝期望间隔 15 分钟＋15 分钟宽限", r.stdout)
        self.assertIn("有未阻塞行 #601 在办", r.stdout)
        self.assertIn("L1 静默检出：bai3", r.stdout)
        self.assertIn("名下行全在合法等待", r.stdout)
        self.assertIn("L1 静默检出：bai4", r.stdout)
        self.assertIn("名下无未完行", r.stdout)
        self.assertNotIn("L2 ", r.stdout)

    def _silence_plan(self, age_min, rows=()):
        stamps = {"bai2": {"epoch": NOW_I - age_min * 60}}
        return clerk_mod.reconcile_silence(list(rows), NOW_I, stamps)

    def test_l_silence_threshold_by_interval(self):
        # L8（ops#198）. 阈值＝身份间隔＋15 分钟宽限：bai2 恒 15
        # 档，31 分钟落问行、29 分钟不落；文案写清阈值来源。
        # 无活行同样落（行况注明、ref 挂 ops#198）
        acts = self._silence_plan(31)
        self.assertEqual([a["kind"] for a in acts], ["silence-ask"])
        self.assertIn("阈值 30 分钟＝期望间隔 15 分钟＋15 分钟宽限",
                      acts[0]["text"])
        self.assertIn("名下无未完行", acts[0]["text"])
        self.assertEqual(acts[0]["row"]["owner"], "bai2")
        self.assertEqual(acts[0]["row"]["ref"], "ops#198")
        self.assertEqual(acts[0]["row"]["src"], "clerk-silence-bai2")
        self.assertEqual(self._silence_plan(29), [])

    def test_l_silence_no_work_and_no_duplicate_ask(self):
        # L9（ops#198）. 全行合法等待超阈值照样落问行；已有问行未满
        # 两轮不重复落（只留等待注记）；问行满两轮升级行 src 与问行
        # 分键（iolive 以 src+kind 判重，同键会吞升级行）
        blocked = {"id": 601, "owner": "bai2", "state": "doing",
                   "blocked_by": ["bai0"], "ref": "ops#1",
                   "title": "[bai2] 合法等待中", "updated": NOW_I - 3600,
                   "kind": "", "meta": ""}
        acts = self._silence_plan(31, [blocked])
        self.assertEqual([a["kind"] for a in acts], ["silence-ask"])
        self.assertIn("名下行全在合法等待", acts[0]["text"])
        self.assertEqual(acts[0]["row"]["ref"], "ops#1")
        ask = {"id": 602, "owner": "bai2", "state": "ready",
               "blocked_by": [], "ref": "ops#198",
               "title": "[问] 静默确认：bai2 请回岗落戳",
               "updated": NOW_I - 1800, "kind": "silence",
               "meta": "member=bai2"}
        acts = self._silence_plan(31, [ask])
        self.assertEqual(len(acts), 1)
        self.assertNotIn("row", acts[0])
        self.assertIn("本轮不重复 /ask", acts[0]["text"])
        ask_old = dict(ask, updated=NOW_I - 3700)
        acts = self._silence_plan(120, [ask_old])
        self.assertEqual([a["kind"] for a in acts], ["silence-escalate"])
        self.assertEqual(acts[0]["row"]["src"], "clerk-silence-esc-bai2")
        self.assertEqual(acts[0]["row"]["owner"], "pool")

    def test_l_silence_escalate_after_two_rounds(self):
        # L2. bai6 已被 /ask 且 70 分钟（>两轮）无应答 -> 升级，不再重复 /ask
        r = self._scan("stamps-l2", "board-l2")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("L1 升级：bai6 静默 300 分钟（阈值 30 分钟＝期望间隔 15 分钟＋15 分钟宽限", r.stdout)
        self.assertIn("文员 /ask 已两轮", r.stdout)
        self.assertIn("升级行进池", r.stdout)
        self.assertNotIn("L1 静默检出：bai6", r.stdout)


    def test_l_silence_monitor_alert_only(self):
        # L5. 硬约束 1：戳整体缺失 -> 无从核实，静默检出整轮跳过，
        # 不点名成员、不建行（只留 noop 注记）
        r = self._scan("stamps-none", "board-l1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("静默检出跳过：戳源数据整体缺失", r.stdout)
        self.assertNotIn("L1 静默检出", r.stdout)
        self.assertIn("计划写入 0 项", r.stdout)

    def test_l_silence_asked_within_two_rounds_waits(self):
        # L6. 跨轮抑制：bai6 已问 30 分钟（未满两轮）-> 不重复 /ask，
        # noop 报已问时刻与下轮判读时刻（bai1 一审亲测复现例）
        r = self._scan("stamps-l2", "board-l2b")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("L1 静默等待：bai6 已于 2026-12-10 02:05 JST 被 /ask（行 #612）", r.stdout)
        self.assertIn("下轮判读 2026-12-10 03:05 JST", r.stdout)
        self.assertNotIn("L1 静默检出：bai6", r.stdout)
        self.assertNotIn("L1 升级：bai6", r.stdout)

    def test_l_silence_escalate_suppressed_when_row_open(self):
        # L7. 跨轮抑制：升级行 #613（标题含「静默升级 bai6」）已建未关闭 ->
        # 不再重复升级，noop 报已升级
        r = self._scan("stamps-l2", "board-l2c")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("L1 静默已升级：bai6 的升级行 #613 已建", r.stdout)
        self.assertNotIn("L1 升级：bai6", r.stdout)
        self.assertNotIn("L1 静默检出：bai6", r.stdout)


    def test_n_handoff_full(self):
        # N1. 完整 /handoff -> 取 doing 优先的 #701 交接给 bai3（gen 1->2）
        before = digest_tree(os.path.join(FIX, "board-n"))
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "handoff-241.json"),
                "--board-dir", os.path.join(FIX, "board-n"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("行 #701 交接：owner bai4→bai3（gen 1→2）：驱动在本机跑，日志在 hidden 目录，断点在第 3 段", r.stdout)
        self.assertIn("草稿｜@bai4 已把行 #701 交接给 @bai3", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-n")))

    def test_n_handoff_guards(self):
        # N2. 缺说明 -> 草稿请补；对象即本人 -> 不交接；本线程无署名者行 -> 不交接
        r = run_stamps("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "handoff-nonote-242.json"),
                "--board-dir", os.path.join(FIX, "board-n"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("/handoff 未附交接说明，行不动（#701）", r.stdout)
        r2 = run_stamps("--event-name", "issue_comment",
                 "--event-file", os.path.join(FIX, "handoff-self-244.json"),
                 "--board-dir", os.path.join(FIX, "board-n"))
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("/handoff 对象即署名者本人（bai4），不交接（#701）", r2.stdout)
        r3 = run_stamps("--event-name", "issue_comment",
                 "--event-file", os.path.join(FIX, "handoff-norow-243.json"),
                 "--board-dir", os.path.join(FIX, "board-n"))
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertIn("本线程无 bai5 未 done 的行，/handoff 无行可交（#702）", r3.stdout)
    # ---------- S 组：外部评审批次 3（P1／§3／§7） ----------

    def test_s_verdict_big_tier_final_is_final(self):
        # P1-7 改（一审制）：档位「大」approve-final 同样收口，不再有链位门
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "verdict-final-big.json"),
                "--board-dir", os.path.join(FIX, "board-g3"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("派生驱动：认领行 #414 /verdict approve-final 收口 done", r.stdout)

    def test_s_verdict_small_tier_approve_is_final(self):
        # P1-7：档位「小」approve 即收口（一审制下各档同口径）
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "verdict-approve-small.json"),
                "--board-dir", os.path.join(FIX, "board-g3"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("派生驱动：认领行 #415 /verdict approve 收口 done", r.stdout)

    def test_s_verdict_sha_mismatch_refused(self):
        # P1-8：verdict 绑头 sha 与 PR 当前头不一致 -> 拒绝
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "verdict-sha-mismatch.json"),
                "--board-dir", os.path.join(FIX, "board-g"),
                "--stamps-dir", os.path.join(FIX, "stamps-f"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("与 PR #211 当前头 abc1234 不一致，旧审作废", r.stdout)
        self.assertNotIn("收口 done", r.stdout)

    def test_s_verdict_sha_match_proceeds(self):
        # P1-8：绑头一致 -> 正常收口
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "verdict-sha-match.json"),
                "--board-dir", os.path.join(FIX, "board-g"),
                "--stamps-dir", os.path.join(FIX, "stamps-f"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("派生驱动：认领行 #411 /verdict approve 收口 done", r.stdout)

    def _plan_fixture(self, name, event_name, board):
        with open(os.path.join(FIX, name), encoding="utf-8") as f:
            payload = json.load(f)
        ev = clerk_mod.normalize_event(payload, event_name)
        rows = schema.load_board_dir(os.path.join(FIX, board))
        stamps = {"bai2": NOW_I, "bai4": NOW_I}
        return clerk_mod.reconcile(ev, rows, NOW_I, set(), stamps)

    def test_s_verdict_stale_row_refused(self):
        # P1-8＋板行 3099：stale 行未绑头 verdict 仍拒，文案明示
        # 绑头正法（无需作者编辑 PR）
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "verdict-stale.json"),
                "--board-dir", os.path.join(FIX, "board-g4"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("已因 PR 新头标 stale", r.stdout)
        self.assertIn("verdict 未绑头", r.stdout)
        self.assertIn("请按当前头重审后发绑头 verdict"
                      "（`/verdict approve@<当前头> ｜ 理由`），绑头即清 "
                      "stale，无需作者编辑 PR", r.stdout)
        self.assertNotIn("收口 done", r.stdout)

    def test_s_verdict_stale_bound_current_head_clears(self):
        # 板行 3099：stale 行绑当前头 verdict（署名=行 owner bai2）
        # 受理收口，meta 无 stale
        acts = self._plan_fixture("verdict-stale-bound-match.json",
                                  "issue_comment", "board-g4")
        done = [a for a in acts if a.get("done") == 416]
        self.assertEqual(len(done), 1, acts)
        self.assertIn("绑头自证清 stale", done[0]["text"])
        meta = done[0]["update"]["set"]["meta"]
        self.assertNotIn("stale", meta)
        self.assertIn("verdict=approve", meta)

    def test_s_verdict_stale_bound_old_head_refused(self):
        # 板行 3099：stale 行绑旧头 verdict 拒，文案含绑头正法
        r = run("--event-name", "issue_comment",
                "--event-file",
                os.path.join(FIX, "verdict-stale-bound-old.json"),
                "--board-dir", os.path.join(FIX, "board-g4"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("绑头 fffffff 与 PR #216 当前头 abc1234 不一致",
                      r.stdout)
        self.assertIn("绑头即清 stale，无需作者编辑 PR", r.stdout)
        self.assertNotIn("收口 done", r.stdout)

    def test_s_pr_edited_keeps_stale(self):
        # 板行 3099：edited 事件只刷新 head，stale 仍在（作者编辑
        # PR 不再无条件清 stale）
        acts = self._plan_fixture("pr-edited-216.json", "pull_request",
                                  "board-g4")
        refresh = [a for a in acts if a["kind"] == "refresh-review-row"]
        self.assertEqual(len(refresh), 1, acts)
        meta = refresh[0]["update"]["set"]["meta"]
        self.assertIn("stale=1", meta)
        self.assertIn("head=abc1234", meta)

    def test_s_quoted_command_not_executed(self):
        # P1-9：围栏代码块与 > 引用里的命令不触发；无行首命令的评论
        # 一律不动作（请求须落板行，评论不承载义务）
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "comment-quote.json"),
                "--board-dir", os.path.join(FIX, "board-b"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("评论无斜杠命令，文员不动作", r.stdout)
        self.assertNotIn("建「问」行", r.stdout)
        self.assertNotIn("无行可落", r.stdout)

    def test_s_request_without_addressee_no_remind(self):
        # 无命令的请求评论（哪怕点了名）也不动作：评论不承载义务，
        # 请求走 /ask 或直接落板行
        r = run("--event-name", "issue_comment",
                "--event-file", os.path.join(FIX, "comment-norecipient.json"),
                "--board-dir", os.path.join(FIX, "board-b"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("评论无斜杠命令，文员不动作", r.stdout)
        self.assertNotIn("建「问」行", r.stdout)

    def test_s_ask_columns_due_variants(self):
        # P1-6：列化 /ask 到期三态——有默认：翻转+转请求人+否决行；
        # 无默认：不翻转只告警；已翻转（meta defaulted）：不再动作
        # stamps-k3 只放 bai3 新鲜戳：成员现算须含 /ask 请求人 bai3
        # （行转请求人判据），且不触发静默检出（戳新鲜直接跳过）。
        r = self._scan("stamps-k3", "board-k3")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("行 #521 /ask 到期翻转：默认「若无异议则直接上线」生效", r.stdout)
        self.assertIn("行转请求人 bai3", r.stdout)
        self.assertIn("建 24 小时否决行给 bai0：行 #521 默认生效", r.stdout)
        self.assertIn("行 #522 /ask 到期无默认：不翻转，升级告警", r.stdout)
        self.assertNotIn("#523 /ask", r.stdout)

    def test_s_multi_pr_parent_last_flag(self):
        # P1-12：机读行「单：#N／末件：否」-> 不核关闭；末件：是 -> 建核行
        r = run("--event-name", "pull_request",
                "--event-file", os.path.join(FIX, "pr-merged-last-no.json"),
                "--board-dir", os.path.join(FIX, "board-a2"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("行 #211 置 done", r.stdout)
        self.assertIn("不核关闭，等末件合入", r.stdout)
        self.assertNotIn("核关闭条件」行", r.stdout)
        r = run("--event-name", "pull_request",
                "--event-file", os.path.join(FIX, "pr-merged-last-yes.json"),
                "--board-dir", os.path.join(FIX, "board-a2"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("行 #212 置 done", r.stdout)
        self.assertIn("建「核关闭条件」行给 bai4", r.stdout)

    def test_s_silence_t1_threshold(self):
        # 新戳无字段按快档阈值 30 分钟，戳龄 100 分钟即判静默
        r = self._scan("stamps-l5", "board-l5")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("L1 静默检出：bai2 戳龄 100 分钟（>阈值 30 分钟＝期望间隔 15 分钟＋15 分钟宽限", r.stdout)


class GhSourceShapeTest(unittest.TestCase):
    """Q 组：真实载荷形状（外部评审 P0-1/P0-5）。夹具按 GitHub 官方
    文档 schema 构造（webhook 字段集），刻意不含自造的 comments /
    issue_bodies 字段——plan 必须在真实形状下工作。"""

    def test_q_fixtures_have_no_invented_fields(self):
        for name in ("gh-pr-merged.json", "gh-comment-verdict.json",
                     "gh-comment-unauth.json"):
            with open(os.path.join(FIX, name), encoding="utf-8") as f:
                payload = json.load(f)
            self.assertNotIn("comments", payload)
            self.assertNotIn("issue_bodies", payload)

    def test_q_gh_source_output_shape(self):
        import gh

        def fake_api(method, repo, path):
            self.assertEqual(method, "GET")
            if path == "issues/77":
                return 200, {"body": "正文"}
            if path == "pulls/77":
                return 200, {"head": {"sha": "deadbeef"}}
            if path == "contents/transfer":  # ops#87 暂存区清单
                return 200, [{"name": "README.md", "sha": "aa",
                              "type": "file"}]
            raise AssertionError(path)

        gs = gh.GhSource(api=fake_api)
        self.assertEqual(gs.issue_body("by940528-sudo/muse-pings", 77), "正文")
        self.assertEqual(gs.pr_head("by940528-sudo/muse-pings", 77), "deadbeef")
        payload = gs.build_schedule_payload("by940528-sudo/muse-pings")
        self.assertEqual(payload["repository"]["name"], "muse-pings")
        self.assertNotIn("comments", payload)
        self.assertEqual(payload["transfer_files"],
                         [{"name": "README.md", "sha": "aa"}])

    def test_q_real_pr_merged_payload(self):
        # 真实形状的 merged 载荷（无 issue_bodies）-> 行 done + 核关闭行，
        # 不因缺自造字段崩溃或误关单
        r = run("--event-name", "pull_request",
                "--event-file", os.path.join(FIX, "gh-pr-merged.json"),
                "--board-dir", os.path.join(FIX, "board-a"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("行 #201 置 done（ref=trpg#101", r.stdout)
        self.assertIn("建「核关闭条件」行给 bai2：ref=trpg#89", r.stdout)
        self.assertNotIn("关单 #89", r.stdout)

    def test_q_captured_real_payload_backfill(self):
        # P0-1 回填：实采载荷（run 48504752622 capture artifact，
        # PR #17 合入事件）原样入夹具——顶层键集与真实事件一致，
        # 无自造字段，head sha 为真实提交而非合成占位。
        with open(os.path.join(FIX, "gh-pr-merged-real.json"),
                  encoding="utf-8") as f:
            payload = json.load(f)
        self.assertEqual(set(payload), {"action", "number", "pull_request",
                                        "repository", "sender"})
        self.assertEqual(payload["action"], "closed")
        self.assertTrue(payload["pull_request"]["merged"])
        self.assertNotIn("0123456789abcdef",
                         payload["pull_request"]["head"]["sha"])
        r = run("--event-name", "pull_request",
                "--event-file", os.path.join(FIX, "gh-pr-merged-real.json"),
                "--board-dir", os.path.join(FIX, "board-a"))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_q_real_comment_verdict_payload(self):
        # 真实形状的评论载荷：登录名是仓主账号、身份靠署名 [bai2]，
        # author_association=OWNER 过授权门 -> verdict 正常收口
        r = run_stamps("--event-name", "issue_comment",
                       "--event-file", os.path.join(FIX, "gh-comment-verdict.json"),
                       "--board-dir", os.path.join(FIX, "board-g"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("派生驱动：认领行 #411 /verdict approve 收口 done", r.stdout)

    def test_q_unauthorized_comment_refused(self):
        # author_association=NONE 的外部账号冒充 [bai2] 署名 -> 授权门拦下
        r = run_stamps("--event-name", "issue_comment",
                       "--event-file", os.path.join(FIX, "gh-comment-unauth.json"),
                       "--board-dir", os.path.join(FIX, "board-g"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("评论未通过授权校验（author_association=NONE", r.stdout)
        self.assertNotIn("一审通过", r.stdout)


class IoLiveTest(unittest.TestCase):
    """R 组：live 写路径（外部评审 P0-6）——CAS 复用、src 幂等、
    不设写入上限（2026-12-11 删熔断：大批量计划全数执行、无丢弃）、
    seen 写成功后才记、写入边界校验。
    干跑硬约束不变：iolive 只单测，不接 clerk bai0。"""

    def _writer(self):
        from reconciler import apply as iolive

        class FakeTransport:
            def __init__(self):
                self.puts = []

            def put_contents(self, repo, path, content, message, sha=None, branch=None):
                self.puts.append((path, content, message, sha))
                return 201, {}

            def delete_contents(self, repo, path, message, sha=None, branch=None):
                self.puts.append(("DELETE " + path, "", message, sha))
                return 200, {}

        ft = FakeTransport()
        return iolive.ActionApplier(store.Store(ft), board_branch="main"), ft

    def _ask_action(self):
        return {"kind": "ask-row", "text": "建行", "writes": 1, "draft": None,
                "row": {"owner": "bai3", "state": "ready", "ref": "pings#221",
                        "title": "[问] 请确认", "kind": "ask",
                        "src": "comment-9201", "due": 1796852100, "meta": ""}}

    def test_r_create_idempotent_by_src(self):
        from reconciler import apply as iolive
        w, ft = self._writer()
        res1 = w.apply([self._ask_action()], [], {}, NOW_I)
        self.assertEqual(res1["written"], [1])
        # 同一事件重放两次：第二次同 src+kind 未完行已在 -> 不重建
        res2 = w.apply([self._ask_action()], res1["rows"],
                       {"board/1.tsv": "sha1"}, NOW_I)
        self.assertEqual(res2["written"], [])
        self.assertEqual(res2["skipped_dup"], ["comment-9201"])
        self.assertEqual(len(ft.puts), 1)
        self.assertTrue(ft.puts[0][2].startswith("[clerk]"))

    def test_r_archive_moves_done_row_and_id_not_reused(self):
        w, ft = self._writer()
        done = {"id": 9, "owner": "bai1", "state": "done", "blocked_by": [],
                "lease_until": 0, "gen": 1, "ref": "ops#53", "title": "归档行",
                "updated": NOW_I - 25 * 3600, "kind": "work", "src": "",
                "due": 0, "holder": "", "meta": ""}
        act = {"kind": "archive-row", "text": "归档", "writes": 1,
               "draft": None, "archive": 9}
        res = w.apply([act], [done], {"board/9.tsv": "sha9"}, NOW_I)
        self.assertEqual(res["written"], [9])
        self.assertEqual(res["rows"], [])
        self.assertEqual([p[0] for p in ft.puts],
                         ["board-archive/9.tsv", "DELETE board/9.tsv"])
        res2 = w.apply([self._ask_action()], res["rows"], {}, NOW_I)
        self.assertEqual(res2["written"], [10])

    def test_r_archive_batch_two_stage_and_atomic_failure(self):
        # 板行 3268＋ops#658：整批两段落盘（副本落 archive
        # 分支、删除落 main、副本终同步），提交信息列全行号；
        # 首段失败无一行被移走、全部进 failed。
        from reconciler import apply as iolive

        class BatchTransport:
            def __init__(self, status=200):
                self.calls = []
                self.status = status

            def put_contents(self, repo, path, content, message, sha=None, branch=None):
                raise AssertionError("批路径不许逐行 put")

            def batch_write(self, repo, branch, entries, message,
                              expect_shas=None):
                self.calls.append((entries, message, expect_shas))
                return self.status, {}

        def done_row(rid):
            return {"id": rid, "owner": "bai1", "state": "done",
                    "blocked_by": [], "lease_until": 0, "gen": 1,
                    "ref": "ops#53", "title": "归档行",
                    "updated": NOW_I - 25 * 3600, "kind": "work",
                    "src": "", "due": 0, "holder": "", "meta": ""}

        acts = [{"kind": "archive-row", "text": "归档", "writes": 1,
                 "draft": None, "archive": rid} for rid in (9, 10, 11)]
        ft = BatchTransport()
        w = iolive.ActionApplier(store.Store(ft), board_branch="main")
        snap_shas = {f"board/{r}.tsv": f"sha{r}" for r in (9, 10, 11)}
        res = w.apply(acts, [done_row(r) for r in (9, 10, 11)],
                      snap_shas, NOW_I)
        self.assertEqual(len(ft.calls), 3)
        arch_entries, msg, arch_expect = ft.calls[0]
        board_entries, _msg2, expect = ft.calls[1]
        self.assertEqual(arch_expect, {})
        self.assertEqual([p for p, _c in arch_entries],
                         ["board-archive/9.tsv", "board-archive/10.tsv",
                          "board-archive/11.tsv"])
        # 板行 3354：main 删除段带 snapshot sha 核对
        self.assertEqual(expect, snap_shas)
        self.assertEqual([p for p, _c in board_entries],
                         ["board/9.tsv", "board/10.tsv", "board/11.tsv"])
        self.assertEqual([p for p, _c in ft.calls[2][0]],
                         [p for p, _c in arch_entries])
        self.assertTrue(msg.startswith("[clerk] archive batch 3 rows"))
        for rid in (9, 10, 11):
            self.assertIn(f"#{rid}", msg)
        self.assertEqual(res["archived"], [9, 10, 11])
        self.assertEqual(res["rows"], [])
        self.assertEqual(res["failed"], [])

        ft2 = BatchTransport(status=422)
        w2 = iolive.ActionApplier(store.Store(ft2), board_branch="main")
        res2 = w2.apply(acts, [done_row(r) for r in (9, 10, 11)],
                        snap_shas, NOW_I)
        self.assertEqual(res2["archived"], [])
        self.assertEqual(sorted(res2["failed"]), [9, 10, 11])
        self.assertEqual(len(res2["rows"]), 3)

    def test_r_create_collision_retries_next_id(self):
        # 板行 508：快照陈旧分配到已存在 id，创建失败顺延重试不丢行
        from reconciler import apply as iolive

        class CollidingTransport:
            def __init__(self):
                self.puts = []

            def put_contents(self, repo, path, content, message, sha=None, branch=None):
                self.puts.append(path)
                return (422, {}) if path in ("board/1.tsv", "board/2.tsv") else (201, {})

        ft = CollidingTransport()
        w = iolive.ActionApplier(store.Store(ft), board_branch="main")
        res = w.apply([self._ask_action()], [], {}, NOW_I)
        self.assertEqual(res["written"], [3])
        self.assertEqual(res["failed"], [])
        self.assertEqual(ft.puts, ["board/1.tsv", "board/2.tsv", "board/3.tsv"])

    def test_r_create_non_collision_failure_no_retry(self):
        # 板行 515：403 等非撞 id 失败不顺延，failed 报真实 id＋状态码
        from reconciler import apply as iolive

        class ForbiddenTransport:
            def __init__(self):
                self.puts = []

            def put_contents(self, repo, path, content, message, sha=None, branch=None):
                self.puts.append(path)
                return 403, {}

        ft = ForbiddenTransport()
        w = iolive.ActionApplier(store.Store(ft), board_branch="main")
        res = w.apply([self._ask_action()], [], {}, NOW_I)
        self.assertEqual(res["written"], [])
        self.assertEqual(res["failed"], [1])
        self.assertEqual(res["failed_detail"], [(1, 403)])
        self.assertEqual(ft.puts, ["board/1.tsv"])

    def test_r_create_collision_stale_gap_30(self):
        # 板行 515：实测陈旧差 30（dev max 481 vs main 511），
        # 顺延上限须覆盖，30 次 422 后仍能落行
        from reconciler import apply as iolive

        class StaleTransport:
            def __init__(self):
                self.puts = []

            def put_contents(self, repo, path, content, message, sha=None, branch=None):
                self.puts.append(path)
                n = int(path.split("/")[1].split(".")[0])
                return (422, {}) if n <= 30 else (201, {})

        ft = StaleTransport()
        w = iolive.ActionApplier(store.Store(ft), board_branch="main")
        res = w.apply([self._ask_action()], [], {}, NOW_I)
        self.assertEqual(res["written"], [31])
        self.assertEqual(res["failed"], [])
        self.assertEqual(len(ft.puts), 31)

    def test_r_no_write_cap_big_batch(self):
        # 2026-12-11 删熔断：计划项数超过旧上限 20 也全数执行、无丢弃
        # （旧版按最近 60 分钟 [clerk] 提交数熔断，超额静默丢弃并只
        # 在结果里留 dropped 计数——待审行即如此被饿死）。
        w, ft = self._writer()
        acts = []
        for i in range(25):
            a = self._ask_action()
            a["row"] = {**a["row"], "src": f"comment-{9000 + i}",
                        "ref": f"pings#{300 + i}"}
            acts.append(a)
        res = w.apply(acts, [], {}, NOW_I)
        self.assertEqual(len(res["written"]), 25)
        self.assertEqual(res["failed"], [])
        self.assertNotIn("dropped", res)
        self.assertEqual(len(ft.puts), 25)

    def test_r_owner_boundary_rejects_bad_owner(self):
        w, ft = self._writer()
        bad = self._ask_action()
        bad["row"] = {**bad["row"], "owner": "by940528-sudo"}
        res = w.apply([bad], [], {}, NOW_I)
        self.assertEqual(res["written"], [])
        self.assertEqual(res["failed"], [None])  # 无 id 的新建行被边界校验拦下
        self.assertEqual(len(ft.puts), 0)

    def test_r_plan_does_not_consume_seen(self):
        # plan 只查 seen 不记 seen：同一事件连算两次结果一致，seen 不变
        with open(os.path.join(FIX, "comment-230.json"), encoding="utf-8") as f:
            payload = json.load(f)
        ev = clerk_mod.normalize_event(payload, "issue_comment")
        rows = schema.load_board_dir(os.path.join(FIX, "board-b"))
        seen = set()
        a1 = clerk_mod.reconcile(ev, rows, NOW_I, seen)
        a2 = clerk_mod.reconcile(ev, rows, NOW_I, seen)
        self.assertEqual([x["kind"] for x in a1], [x["kind"] for x in a2])
        self.assertEqual(seen, set())

    def test_r_owner_guard_intercepts_and_delivers(self):
        # 合并口径：owner 计划层现算成员闸（main 用户裁定）先拦，
        # emit 拦下转 needs-human 真投递建行给 pool（ops#94，不产
        # writes:0 假动作）；直达执行层的非法 owner 仍由 ActionApplier
        # 写入边界拒写进 failed 带明细、零落盘。
        import contextlib
        import io as _io
        buf = _io.StringIO()
        with contextlib.redirect_stdout(buf):
            kept = clerk_mod.emit(
                [{"kind": "ask-row", "text": "建行给外部名",
                  "writes": 1, "draft": None,
                  "row": {"owner": "external-person", "ref": "pings#221"}}],
                return_kept=True)
        self.assertIn("拒写：计划行 owner='external-person' 不在成员集合",
                      buf.getvalue())
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["kind"], "needs-human")
        self.assertEqual(kept[0]["writes"], 1)
        self.assertEqual(kept[0]["row"]["owner"], "pool")
        w, ft = self._writer()
        bad = self._ask_action()
        bad["row"] = {**bad["row"], "owner": "external-person"}
        res = w.apply([bad], [], {}, NOW_I)
        self.assertEqual(res["written"], [])
        self.assertEqual(len(res["failed"]), 1)
        self.assertIn("invalid-owner", str(res["failed_detail"]))
        self.assertEqual(len(ft.puts), 0)

class QuotaTest(unittest.TestCase):
    """D 组：额度线函数（收敛稿 §1 软档，用户 2026-12-10 02:45 JST 补充）。"""

    def test_d_user_examples(self):
        # 用户原例：周期过 1% 可用 10%，过 64% 可用 80%，到 100% 用满 100%
        now = 1_000_000
        period = 7 * 86400
        for t, limit_pct, over_pct in ((0.01, 10, 11), (0.64, 80, 81),
                                       (1.0, 100, None)):
            reset_at = now + int((1 - t) * period)
            allowed, u, tt, limit = teamlib.quota_allows_new_work(
                limit_pct, reset_at, now)
            self.assertTrue(allowed, (t, limit_pct))
            self.assertAlmostEqual(tt, t, places=6)
            self.assertAlmostEqual(limit, t ** 0.5, places=6)
            if over_pct is not None:
                self.assertFalse(
                    teamlib.quota_allows_new_work(over_pct, reset_at, now)[0])

    def test_d_bai4_now(self):
        # bai4 实况：used 54%，reset 2026-12-13 20:06 JST，冻结时刻 02:35 JST
        allowed, u, t, limit = teamlib.quota_allows_new_work(
            54, 1797159960, 1796837700)
        self.assertTrue(allowed)
        self.assertAlmostEqual(t, 0.467, places=3)
        self.assertAlmostEqual(limit, 0.683, places=3)



class DryRunModeTest(unittest.TestCase):
    """T 组：shadow 模式已删（ops#653 第 18 条剩余部分）。--mode
    shadow 被入口拒绝；dry-run 零写入、真实 board/ 逐字节不变。"""

    def _root_with_board(self, board_fixture):
        import shutil
        import tempfile
        root = tempfile.mkdtemp(prefix="reconciler-dryrun-")
        shutil.copytree(os.path.join(FIX, board_fixture),
                        os.path.join(root, "board"))
        shutil.copytree(os.path.join(FIX, "stamps-f"),
                        os.path.join(root, "stamps"))
        # 归档读 archive 分支 fail-closed（ops#658）：夹具建真
        # git 仓＋archive 分支，origin 指自身供 fetch。
        def git(*args):
            subprocess.run(["git", "-C", root, "-c", "user.name=t",
                            "-c", "user.email=t@t", *args],
                           check=True, capture_output=True)
        git("init", "-q", "-b", "main")
        git("add", ".")
        git("commit", "-q", "-m", "fixture")
        git("branch", "archive")
        git("remote", "add", "origin", root)
        return root

    def _run_mode(self, root, mode, *args):
        cmd = [sys.executable, "-m", "reconciler", "--mode", mode,
               "--now", NOW, "--board-dir", os.path.join(root, "board"),
               *args]
        return subprocess.run(cmd, capture_output=True, text=True,
                              timeout=60, cwd=ROOT)

    def test_t_shadow_mode_rejected(self):
        root = self._root_with_board("board-g")
        r = self._run_mode(root, "shadow", "--event-name", "issue_comment",
                           "--event-file",
                           os.path.join(FIX, "gh-comment-verdict.json"))
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(root, "board-shadow")))

    def test_t_dry_run_writes_nothing(self):
        root = self._root_with_board("board-g")
        before = digest_tree(os.path.join(root, "board"))
        r = self._run_mode(root, "dry-run", "--event-name", "issue_comment",
                           "--event-file",
                           os.path.join(FIX, "gh-comment-verdict.json"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("模式 dry-run", r.stdout)
        self.assertEqual(before, digest_tree(os.path.join(root, "board")))
        self.assertFalse(os.path.exists(os.path.join(root, "board-shadow")))


class CrossRefLintTest(unittest.TestCase):
    """跨仓引用误链 lint：裸 #N 只链本仓，仓名+裸号/行 #N 须提示。"""

    def test_pings_ref_in_ops(self):
        tips = clerk_mod.cross_ref_lint("pings 件双审已齐（muse-pings PR #21）",
                                        "muse-ops")
        self.assertEqual(len(tips), 1)
        self.assertIn("by940528-sudo/muse-pings#21", tips[0])

    def test_trpg_ref_in_ops(self):
        tips = clerk_mod.cross_ref_lint("TRPG #295 双审在审", "muse-ops")
        self.assertEqual(len(tips), 1)
        self.assertIn("by940528-sudo/muse-trpg#295", tips[0])

    def test_board_row_ref(self):
        tips = clerk_mod.cross_ref_lint("活板行 #492 已读回", "muse-ops")
        self.assertEqual(len(tips), 1)
        self.assertIn("板行 492", tips[0])

    def test_correct_forms_pass(self):
        body = ("by940528-sudo/muse-pings#21 与板行 492 已读回，"
                "本仓单 #52 照常裸写；链接 https://github.com/"
                "by940528-sudo/muse-trpg/pull/295")
        self.assertEqual(clerk_mod.cross_ref_lint(body, "muse-ops"), [])
        # 同仓仓名+裸号不误链
        self.assertEqual(
            clerk_mod.cross_ref_lint("muse-pings PR #21", "muse-pings"), [])

    def test_seen_hit_skips_lint(self):
        # seen 命中（重复事件）只回 noop，不追加 needs-human 提醒
        ev = {"key": "k1", "type": "comment", "repo": "muse-ops",
              "number": 52, "body": "见 muse-pings PR #21 与行 #492"}
        actions = clerk_mod.reconcile(ev, [], NOW_I, {"k1"})
        self.assertEqual([a["kind"] for a in actions], ["noop"])
        # 未去重时同一事件仍出提醒（对照）
        actions = clerk_mod.reconcile(ev, [], NOW_I, set())
        self.assertIn("needs-human", [a["kind"] for a in actions])

    def test_same_thread_tips_share_dedupe_src(self):
        # 同单正文编辑后提示集合变化，去重键（src）须一致，
        # 否则同 ref 落两行未 done 的重复提示（板行 2382/2386）。
        srcs = []
        for body in ("见 muse-pings PR #21 与行 #492",
                     "只剩 muse-pings PR #21"):
            ev = {"key": body, "type": "comment", "repo": "muse-ops",
                  "number": 52, "body": body}
            actions = clerk_mod.reconcile(ev, [], NOW_I, set())
            srcs += [a["row"]["src"] for a in actions
                     if a["kind"] == "needs-human"]
        self.assertEqual(srcs, ["needs-human:cross-ref:ops#52"] * 2)

    def test_inline_code_and_draft_do_not_self_trigger(self):
        # 行内代码引反例不误报
        self.assertEqual(clerk_mod.cross_ref_lint(
            "反例写法 `muse-pings PR #21`、`行 #492` 不要这样写",
            "muse-ops"), [])
        # 提醒草稿全文贴回评论不再命中自己
        tips = clerk_mod.cross_ref_lint(
            "见 muse-pings PR #21 与行 #492", "muse-ops")
        self.assertEqual(len(tips), 2)
        draft = ("引用格式提醒（裸 # 号只链本仓同号单）：\n"
                 + "\n".join(f"- {t}" for t in tips))
        self.assertEqual(clerk_mod.cross_ref_lint(draft, "muse-ops"), [])


class SuccessorRowTest(unittest.TestCase):
    """多步父单 PR 合入后自动放后继行；doing 租约过期定时回收。"""

    def _row(self, **kw):
        r = {"id": 2, "owner": "bai5", "state": "doing", "blocked_by": [],
             "lease_until": NOW_I + 3600, "gen": 3, "ref": "trpg#80",
             "title": "LT-3", "updated": NOW_I, "kind": "", "src": "",
             "due": "", "holder": "", "meta": ""}
        r.update(kw)
        return r

    def test_merged_nonlast_parent_doing_gets_successor(self):
        # 机读行只读首行：单／末件须同处首行单行格式
        ev = {"key": "pr-296:merged", "type": "pr-merged",
              "repo": "muse-trpg", "number": 296,
              "body": "单：#80｜末件：否", "issue_bodies": {}}
        actions = clerk_mod.reconcile(ev, [self._row()], NOW_I, set())
        succ = [a for a in actions if a["kind"] == "successor-row"]
        self.assertEqual(len(succ), 1)
        self.assertEqual(succ[0]["row"]["owner"], "bai5")
        self.assertEqual(succ[0]["row"]["ref"], "trpg#80")
        self.assertEqual(succ[0]["row"]["state"], "ready")

    def test_no_successor_when_ready_exists_or_last(self):
        ev = {"key": "pr-296:merged", "type": "pr-merged",
              "repo": "muse-trpg", "number": 296,
              "body": "单：#80｜末件：否", "issue_bodies": {}}
        rows = [self._row(), self._row(id=9, state="ready")]
        actions = clerk_mod.reconcile(ev, rows, NOW_I, set())
        self.assertNotIn("successor-row", [a["kind"] for a in actions])
        # review/check ready 行不算已有后继，不抑制后继行
        rows = [self._row(), self._row(id=9, state="ready", kind="review")]
        actions = clerk_mod.reconcile(ev, rows, NOW_I, set())
        self.assertIn("successor-row", [a["kind"] for a in actions])
        # 末件：是 不放后继行
        ev = dict(ev, body="单：#80｜末件：是")
        actions = clerk_mod.reconcile(ev, [self._row()], NOW_I, set())
        self.assertNotIn("successor-row", [a["kind"] for a in actions])

    def test_no_last_marker_no_successor_close_still_planned(self):
        # 无末件标记（is_last=None）：不放后继行，关单照常规划不被吞
        ev = {"key": "pr-296:merged", "type": "pr-merged",
              "repo": "muse-trpg", "number": 296,
              "body": "Closes #80",
              "pr_created_at": "2026-12-11T02:00:00Z",
              "issue_bodies": {"80": "关闭条件：机械"},
              "issue_created_ats": {"80": "2026-12-11T01:00:00Z"}}
        actions = clerk_mod.reconcile(ev, [self._row()], NOW_I, set())
        kinds = [a["kind"] for a in actions]
        self.assertNotIn("successor-row", kinds)
        self.assertIn("close-issue", kinds)

    def test_mech_close_blocked_when_pr_older_than_issue(self):
        # ops#467：机械关单同过时间门——PR 建于关联单之前不代关，
        # 落核关闭条件行交人工。
        ev = {"key": "pr-297:merged", "type": "pr-merged",
              "repo": "muse-trpg", "number": 297,
              "body": "Closes #80",
              "pr_created_at": "2026-12-10T02:00:00Z",
              "issue_bodies": {"80": "关闭条件：机械"},
              "issue_created_ats": {"80": "2026-12-11T01:00:00Z"}}
        actions = clerk_mod.reconcile(ev, [self._row()], NOW_I, set())
        kinds = [a["kind"] for a in actions]
        self.assertNotIn("close-issue", kinds)
        self.assertIn("check-closure-row", kinds)

    def test_lease_expired_plan(self):
        rows = [self._row(lease_until=NOW_I - 1),
                self._row(id=3, lease_until=NOW_I + 3600)]
        actions = clerk_mod.reconcile_reap(
            rows, NOW_I, stamps={"bai5": NOW_I})
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["update"]["set"]["state"], "ready")
        self.assertEqual(actions[0]["update"]["set"]["gen"], 4)



class ClosureSectionsTest(unittest.TestCase):
    """M8 关闭条件三段化（ops#82）：文员建核行时拆段呈现、明示归谁。"""

    def _merged(self, body, owner="bai2"):
        ev = {"key": "pr-300:merged", "type": "pr-merged",
              "repo": "muse-ops", "number": 300,
              "body": "Closes #82", "issue_bodies": {"82": body}}
        rows = [{"id": 691, "owner": owner, "state": "doing",
                 "blocked_by": [], "lease_until": 0, "gen": 2,
                 "ref": "ops#300", "title": "T1", "updated": NOW_I,
                 "kind": "work", "src": "", "due": "", "holder": "",
                 "meta": ""}]
        return clerk_mod.reconcile(ev, rows, NOW_I, set())

    def test_structured_three_sections_owners(self):
        acts = self._merged(
            "证据：机械，合入 main＋单测绿\n"
            "转交：活板实跑一例给 bai5 立行\n"
            "判断：值日验收关单\n验收人：值日")
        chk = [a for a in acts if a["kind"] == "check-closure-row"]
        self.assertEqual(len(chk), 1)
        self.assertIn("关闭条件三段", chk[0]["text"])
        self.assertIn("文员判（机械）", chk[0]["text"])
        self.assertIn("文员核板行", chk[0]["text"])
        self.assertIn("判断：值日验收关单（归池内认领者）", chk[0]["text"])
        import teamlib as _tl
        meta = _tl.parse_meta(chk[0]["row"]["meta"])
        self.assertEqual(meta["closure"], "structured")
        self.assertEqual(meta["closure_evidence"], "clerk")
        self.assertEqual(meta["closure_handoff"], "clerk")
        self.assertEqual(meta["closure_judgment"], "acceptor")

    def test_unstructured_explicitly_acceptor(self):
        acts = self._merged("关闭条件：两项均落地，值日验收关单。\n验收人：值日")
        chk = [a for a in acts if a["kind"] == "check-closure-row"]
        self.assertEqual(len(chk), 1)
        self.assertIn("未结构化", chk[0]["text"])
        self.assertIn("整体归池内认领者判断", chk[0]["text"])
        import teamlib as _tl
        self.assertEqual(_tl.parse_meta(chk[0]["row"]["meta"])["closure"],
                         "unstructured")


    def test_bai0_inferred_owner_rerouted_to_pool(self):
        # 推断落点 bai0（匹配行 owner）不落 bai0：验收人声明
        # bai0 亦不构成非 bai0 不可类别，改落 pool 待认领核查。
        acts = self._merged("关闭条件：两项均落地。\n验收人：bai0",
                            owner="bai0")
        chk = [a for a in acts if a["kind"] == "check-closure-row"]
        self.assertEqual(len(chk), 1)
        self.assertEqual(chk[0]["row"]["owner"], "pool")
        self.assertIn("改落 pool", chk[0]["text"])
        self.assertIn("整体归bai0判断", chk[0]["text"])

    def test_bai0_inferred_owner_rerouted_despite_acceptor(self):
        acts = self._merged("关闭条件：两项均落地。\n验收人：bai5",
                            owner="bai0")
        chk = [a for a in acts if a["kind"] == "check-closure-row"]
        self.assertEqual(chk[0]["row"]["owner"], "pool")

    def test_acceptor_declaration_does_not_route_to_bai0(self):
        # 验收人声明只是判断归属呈现：匹配行 owner 非 bai0 时
        # 落点不变，声明 bai0 不把收口行路由给 bai0。
        acts = self._merged("关闭条件：两项均落地。\n验收人：bai0")
        chk = [a for a in acts if a["kind"] == "check-closure-row"]
        self.assertEqual(chk[0]["row"]["owner"], "bai2")
        self.assertIn("整体归bai0判断", chk[0]["text"])

    def test_pr_closed_bai0_author_rerouted_to_pool(self):
        ev = {"key": "pr-301:closed", "type": "pr-closed",
              "repo": "muse-ops", "number": 301,
              "body": "Agent: bai0\n审查者：pool"}
        rows = [{"id": 692, "owner": "bai2", "state": "doing",
                 "blocked_by": [], "lease_until": 0, "gen": 2,
                 "ref": "ops#301", "title": "T1", "updated": NOW_I,
                 "kind": "work", "src": "", "due": "", "holder": "",
                 "meta": ""}]
        acts = clerk_mod.reconcile(ev, rows, NOW_I, set(),
                                   stamps={"bai0": NOW_I,
                                           "bai2": NOW_I})
        chk = [a for a in acts if a["kind"] == "check-closure-row"]
        self.assertEqual(len(chk), 1)
        self.assertEqual(chk[0]["row"]["owner"], "pool")
        self.assertIn("改落 pool", chk[0]["text"])

    def test_emit_reroutes_derived_closure_row_from_bai0(self):
        # emit 落盘前兜底：生成端漏改的 check-closure-row
        # 仍不落 bai0；非收口派生行（如否决行）不受影响。
        acts = [
            {"kind": "check-closure-row", "text": "建核行给 bai0",
             "writes": 1, "draft": None,
             "row": {"owner": "bai0", "state": "ready",
                     "ref": "ops#82", "kind": "check",
                     "src": "pr-300:merged", "title": "[核] x",
                     "meta": ""}},
            {"kind": "veto-row", "text": "建否决行给 bai0",
             "writes": 1, "draft": None,
             "row": {"owner": "bai0", "state": "ready",
                     "ref": "ops#82", "kind": "veto",
                     "src": "veto-1", "title": "[否决] x",
                     "meta": ""}}]
        kept = clerk_mod.emit(acts, return_kept=True,
                              members={"bai0", "bai2"})
        self.assertEqual(kept[0]["row"]["owner"], "pool")
        self.assertIn("emit 兜底", kept[0]["text"])
        self.assertEqual(kept[1]["row"]["owner"], "bai0")


class LiveExecutionTest(unittest.TestCase):
    """M1 组：执行级断言（文员波第 3 波）——夹具事件经 iolive 执行层后，
    在替身 API 上断言真实调用与终态，不只断言计划形状：
    PR 合入＋Closes＋机械条件 -> 目标单终态 closed、回执评论已发出
    （带 clerk 幂等标记、重放不重发）；关单失败出声进 failed；
    给 agent 的提示改向板行 meta.note、不发 GitHub 评论。"""

    def _transport(self, patch_status=200):
        class FakeIssueTransport:
            def __init__(self):
                self.puts = []
                self.patches = []
                self.issues = {89: {"state": "open", "comments": []}}

            def put_contents(self, repo, path, content, message, sha=None, branch=None):
                self.puts.append((path, content, message, sha))
                return 201, {}

            def delete_contents(self, repo, path, message, sha=None, branch=None):
                return 200, {}

            def get_issue(self, repo, number):
                # M11 状态块维护重读正文（ops#83）
                return 200, {"body": self.issues.get(number, {})
                             .get("body", "")}

            def patch_issue(self, repo, number, body):
                self.patches.append((repo, number, body))
                if patch_status in (200, 201):
                    ent = self.issues.setdefault(
                        number, {"state": "open", "comments": []})
                    if body.get("state"):
                        ent["state"] = body["state"]
                    if body.get("body") is not None:
                        ent["body"] = body["body"]
                return patch_status, {}

            def list_comments(self, repo, number):
                return 200, list(self.issues[number]["comments"])

            def post_comment(self, repo, number, body):
                self.issues[number]["comments"].append({"body": body})
                return 201, {}

        return FakeIssueTransport()

    def _mech_actions(self):
        with open(os.path.join(FIX, "pr-merged-mech-981.json"),
                  encoding="utf-8") as f:
            payload = json.load(f)
        ev = clerk_mod.normalize_event(payload, "pull_request")
        rows = schema.load_board_dir(os.path.join(FIX, "board-m1"))
        return clerk_mod.reconcile(ev, rows, NOW_I, set()), rows

    def test_m1_close_issue_executes_to_closed_with_receipt(self):
        from reconciler import apply as iolive
        actions, rows = self._mech_actions()
        # 计划级断言保留：计划里有 close-issue（原有口径不删）
        self.assertIn("close-issue", [a["kind"] for a in actions])
        ft = self._transport()
        w = iolive.ActionApplier(store.Store(ft), board_branch="main")
        res = w.apply(actions, rows, {"board/981.tsv": "sha981"}, NOW_I)
        # 执行级断言：真实 PATCH 调用 + 目标单终态 closed
        self.assertEqual(
            [p for p in ft.patches if "state" in p[2]],
            [("by940528-sudo/muse-pings", 89, {"state": "closed"})])
        self.assertEqual(ft.issues[89]["state"], "closed")
        self.assertEqual(res["closed"], [89])
        self.assertEqual(res["failed"], [])
        # 回执评论已发出且带幂等标记；板视图回执也已发出
        bodies = [c["body"] for c in ft.issues[89]["comments"]]
        self.assertTrue(any("文员回执" in b and "<!-- clerk:close-89-pr-981 -->" in b
                            for b in bodies), bodies)
        self.assertEqual(res["commented"], [89, 89])
        # 匹配板行经 done 载荷真置 done（put_contents 真调用、终态 done）
        row981 = [r for r in res["rows"] if r["id"] == 981][0]
        self.assertEqual(row981["state"], "done")
        self.assertTrue(any(p[0] == "board/981.tsv" for p in ft.puts))
        # 重放同一计划：评论幂等——同 key 已发则跳过，不产生第二条回执
        res2 = w.apply(actions, res["rows"], {"board/981.tsv": "sha981b"}, NOW_I)
        bodies2 = [c["body"] for c in ft.issues[89]["comments"]]
        self.assertEqual(len([b for b in bodies2 if "close-89-pr-981" in b]), 1)
        self.assertIn("close-89-pr-981", res2["comment_skipped"])

    def test_m1_close_failure_is_loud_no_comment(self):
        from reconciler import apply as iolive
        actions, rows = self._mech_actions()
        ft = self._transport(patch_status=403)
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply(
            actions, rows, {"board/981.tsv": "sha981"}, NOW_I)
        self.assertEqual(ft.issues[89]["state"], "open")
        self.assertIn(89, res["failed"])
        self.assertIn(("by940528-sudo/muse-pings#89", 403), res["failed_detail"])  # S4：failed_detail 带仓名
        # 关单失败不发「已关」回执
        self.assertFalse(any("文员回执" in c["body"]
                             for c in ft.issues[89]["comments"]))

    def test_m1_prompt_goes_to_row_meta_note_not_comment(self):
        from reconciler import apply as iolive
        import teamlib
        ft = self._transport()
        act = {"kind": "ask-row", "text": "建行", "writes": 1,
               "draft": "@bai3 已建行：请确认关闭条件。",
               "row": {"owner": "bai3", "state": "ready", "ref": "pings#221",
                       "title": "[问] 请确认", "kind": "ask",
                       "src": "comment-9201", "due": 1796852100, "meta": ""}}
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply([act], [], {}, NOW_I)
        self.assertEqual(res["written"], [1])
        meta = teamlib.parse_meta(res["rows"][0]["meta"])
        self.assertIn("请确认关闭条件", meta.get("note", ""))
        # 提示不走 GitHub 评论：替身单据侧零评论、零 PATCH
        self.assertEqual(ft.patches, [])
        self.assertTrue(all(not i["comments"] for i in ft.issues.values()))


class GradedWriteTest(unittest.TestCase):
    """B 组：写冲突重试一次＋整轮分级退出（用户 2026-12-11 亲点 B）——
    执行级断言：(a) 已存在行落写撞 409 -> 重读当前行、改动重放、
    新 sha 重试成功，不记 failed 且并发改动不被覆盖；(b) 重试后仍有
    个别行失败、其余成功 -> 整轮完成、grade 0（警告口径）；(c) 写
    尝试全部失败、或多行系统性 403（另有一行成功）-> grade 1。
    非冲突错误不重试（PUT 次数与无 get 读可证）。"""

    def _row(self, rid, title="原标题", state="ready"):
        return {"id": rid, "owner": "bai1", "state": state,
                "blocked_by": [], "lease_until": 0, "gen": 1,
                "ref": "ops#86", "title": title, "updated": NOW_I - 60,
                "kind": "work", "src": "", "due": 0, "holder": "",
                "meta": ""}

    def _remote(self, current, always_conflict=(), force_status=None):
        """替身远端板：path -> [text, sha]；PUT 的 sha 与现行不符
        回 409；always_conflict 里的行 PUT 恒 409（重试也撞）；
        force_status 非空时 PUT 恒回该状态码。"""
        import teamlib

        class Remote:
            def __init__(self):
                self.files = {f"board/{rid}.tsv": [teamlib.dump_row(r), sha]
                              for rid, (r, sha) in current.items()}
                self.puts = []
                self.gets = 0

            def put_contents(self, repo, path, content, message, sha=None, branch=None):
                self.puts.append((path, sha))
                if force_status is not None:
                    return force_status, {}
                rid = int(path.split("/")[1].split(".")[0])
                if rid in always_conflict:
                    return 409, {}
                cur = self.files.get(path)
                if cur is not None and sha != cur[1]:
                    return 409, {}
                self.files[path] = [content, f"sha-w{len(self.puts)}"]
                return 201, {}

            def get_contents(self, repo, path, branch=None):
                self.gets += 1
                cur = self.files.get(path)
                if cur is None:
                    return 404, None, None
                return 200, cur[0], cur[1]

            def delete_contents(self, repo, path, message, sha=None, branch=None):
                return 200, {}

        return Remote()

    def test_b_conflict_retry_succeeds_preserving_concurrent_edit(self):
        from reconciler import apply as iolive
        import teamlib
        snap = self._row(5, title="快照标题")
        conc = self._row(5, title="并发改过的标题")
        ft = self._remote({5: (conc, "cur5")})
        w = iolive.ActionApplier(store.Store(ft), board_branch="main")
        act = {"kind": "done-row", "text": "置 done", "writes": 1,
               "draft": None, "done": 5}
        res = w.apply([act], [snap], {"board/5.tsv": "stale5"}, NOW_I)
        self.assertEqual(res["written"], [5])
        self.assertEqual(res["failed"], [])
        self.assertEqual(iolive.grade_round(res), 0)
        # 恰两次 PUT（首撞 409＋新 sha 重试）＋一次重读
        self.assertEqual(len(ft.puts), 2)
        self.assertEqual(ft.puts[0][1], "stale5")
        self.assertEqual(ft.puts[1][1], "cur5")
        self.assertEqual(ft.gets, 1)
        # 落盘行：本轮改动（done）与并发改动（标题）都在，没互相覆盖
        stored = teamlib.parse_board(ft.files["board/5.tsv"][0])[0]
        self.assertEqual(stored["state"], "done")
        self.assertEqual(stored["title"], "并发改过的标题")
        self.assertEqual(res["rows"][0]["title"], "并发改过的标题")

    def test_b_persistent_conflict_one_row_warns_grade0(self):
        from reconciler import apply as iolive
        rows = [self._row(5), self._row(6)]
        ft = self._remote({5: (self._row(5), "cur5"),
                           6: (self._row(6), "cur6")},
                          always_conflict=(5,))
        w = iolive.ActionApplier(store.Store(ft), board_branch="main")
        acts = [{"kind": "update-row", "text": "改 5", "writes": 1,
                 "draft": None, "update": {"id": 5, "set": {"state": "doing"}}},
                {"kind": "update-row", "text": "改 6", "writes": 1,
                 "draft": None, "update": {"id": 6, "set": {"state": "doing"}}}]
        res = w.apply(acts, rows,
                      {"board/5.tsv": "snap5", "board/6.tsv": "cur6"}, NOW_I)
        self.assertEqual(res["written"], [6])
        self.assertEqual(res["failed"], [5])
        self.assertEqual(res["failed_detail"], [(5, 409)])
        # 整轮完成、另有成功 -> 分级退出 0（警告口径，不判红）
        self.assertEqual(iolive.grade_round(res), 0)

    def test_b_all_fail_and_systemic_auth_grade1(self):
        from reconciler import apply as iolive
        # 全部写尝试都失败（恒 403，非冲突不重试）-> grade 1
        ft = self._remote({5: (self._row(5), "cur5"),
                           6: (self._row(6), "cur6")}, force_status=403)
        w = iolive.ActionApplier(store.Store(ft), board_branch="main")
        acts = [{"kind": "update-row", "text": "改 5", "writes": 1,
                 "draft": None, "update": {"id": 5, "set": {"state": "doing"}}},
                {"kind": "update-row", "text": "改 6", "writes": 1,
                 "draft": None, "update": {"id": 6, "set": {"state": "doing"}}}]
        res = w.apply(acts, [self._row(5), self._row(6)],
                      {"board/5.tsv": "cur5", "board/6.tsv": "cur6"}, NOW_I)
        self.assertEqual(res["written"], [])
        self.assertEqual(res["failed"], [5, 6])
        self.assertEqual(iolive.grade_round(res), 1)
        self.assertEqual(len(ft.puts), 2)  # 403 不重试、不重读
        self.assertEqual(ft.gets, 0)
        # 系统性：两行 403、另一行成功 -> 仍 grade 1（权限类成片出错）
        res2 = {"written": [6], "closed": [], "commented": [],
                "comment_skipped": [], "failed": [5, 7],
                "failed_detail": [(5, 403), (7, 403)]}
        self.assertEqual(iolive.grade_round(res2), 1)
        # 对照：单行 403＋另有成功 -> grade 0（个别失败，警告即可）
        res3 = {"written": [6], "closed": [], "commented": [],
                "comment_skipped": [], "failed": [5],
                "failed_detail": [(5, 403)]}
        self.assertEqual(iolive.grade_round(res3), 0)


class XRepoSourceTest(unittest.TestCase):
    """M7 组-源：跨仓快照构建（假 api）——issues 列表里筛 PR 条目、
    merged_at 判合入、关联单正文/状态回填、单仓失败只标 error。"""

    def _api(self):
        def api(method, repo, path):
            if repo.endswith("muse-btc"):
                return 403, {"message": "nope"}
            if "issues?state=open" in path:
                return 200, [
                    {"number": 15, "title": "通病文档", "body": "B15",
                     "pull_request": {"url": "u"}},
                    {"number": 71, "title": "普通单", "body": "B71"}]
            if "issues?state=closed" in path:
                return 200, [
                    {"number": 14, "title": "定义修订", "body": "Closes #70",
                     "pull_request": {"merged_at": "2026-12-11T01:00:00Z"}},
                    {"number": 13, "title": "未合入关闭", "body": "",
                     "pull_request": {"merged_at": None}},
                    {"number": 72, "title": "普通关单", "body": ""}]
            if path == "issues/70":
                return 200, {"body": "正文。\n关闭条件：机械", "state": "open"}
            return 404, {}
        return api

    def test_x_snapshot_shape_and_error_isolation(self):
        import gh
        snap = gh.XRepoSource(api=self._api()).build_snapshot(
            repos=("muse-exp", "muse-btc"), now=NOW_I)
        exp = snap["muse-exp"]
        self.assertEqual([p["number"] for p in exp["open_prs"]], [15])
        self.assertEqual([p["number"] for p in exp["merged_prs"]], [14])
        self.assertEqual(exp["issue_states"], {"70": "open"})
        self.assertIn("关闭条件：机械", exp["issue_bodies"]["70"])
        self.assertIn("error", snap["muse-btc"])


class XRepoReconcileTest(unittest.TestCase):
    """M7 组：跨仓对账（schedule 夹具快照）——计划级断言走子进程干跑；
    执行级断言经 iolive 在替身传输上验终态与幂等（同 M1 组口径）：
    派生单轨不补建审查行、机械关单恰一次、第二轮扫描零重复、
    陈旧快照重放不重复发回执。"""

    def _fixture_ev_rows(self):
        with open(os.path.join(FIX, "scan-xrepo.json"), encoding="utf-8") as f:
            payload = json.load(f)
        ev = clerk_mod.normalize_event(payload, "schedule")
        rows = schema.load_board_dir(os.path.join(FIX, "board-xrepo"))
        return ev, rows

    def test_x_dry_run_plan(self):
        before = digest_tree(os.path.join(FIX, "board-xrepo"))
        r = run("--event-name", "schedule",
                "--event-file", os.path.join(FIX, "scan-xrepo.json"),
                "--board-dir", os.path.join(FIX, "board-xrepo"))
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        # 派生单轨：开放 PR 缺审查行不补建（derive 派生呈现）
        self.assertNotIn("跨仓对账建待审行", out)
        self.assertNotIn("ref=exp#16", out)
        self.assertNotIn("ref=ops#32", out)
        self.assertNotIn("ref=exp#15", out)
        # ② 机械关单：ops#78（Closes＋机械＋open）、exp#70（auto-close）
        self.assertIn("跨仓对账关单 muse-ops#78", out)
        self.assertIn("跨仓对账关单 muse-exp#70", out)
        # 不关：ops#79 无机械声明；trpg#306 快照状态已 closed
        self.assertNotIn("跨仓对账关单 muse-ops#79", out)
        self.assertNotIn("跨仓对账关单 muse-trpg#306", out)
        # 单仓读取失败：出声跳过该仓，不拖垮整轮
        self.assertIn("muse-btc 快照读取失败", out)
        self.assertEqual(before, digest_tree(os.path.join(FIX, "board-xrepo")))

    def _issue_transport(self):
        class FakeTransport:
            def __init__(self):
                self.puts = []
                self.patches = []
                self.issues = {
                    ("by940528-sudo/muse-ops", 78):
                        {"state": "open", "comments": []},
                    ("by940528-sudo/muse-exp", 70):
                        {"state": "open", "comments": []}}

            def put_contents(self, repo, path, content, message, sha=None, branch=None):
                self.puts.append((path, content, message, sha))
                return 201, {}

            def delete_contents(self, repo, path, message, sha=None, branch=None):
                return 200, {}

            def get_issue(self, repo, number):
                return 200, {"body": self.issues.get((repo, number), {})
                             .get("body", "")}

            def patch_issue(self, repo, number, body):
                self.patches.append((repo, number, body))
                ent = self.issues.setdefault(
                    (repo, number), {"state": "open", "comments": []})
                if body.get("state"):
                    ent["state"] = body["state"]
                if body.get("body") is not None:
                    ent["body"] = body["body"]
                return 200, {}

            def list_comments(self, repo, number):
                return 200, list(self.issues[(repo, number)]["comments"])

            def post_comment(self, repo, number, body):
                self.issues[(repo, number)]["comments"].append({"body": body})
                return 201, {}

        return FakeTransport()

    def test_x_reconcile_executes_and_idempotent(self):
        from reconciler import apply as iolive
        ev, rows = self._fixture_ev_rows()
        actions = clerk_mod.reconcile(ev, rows, NOW_I, set())
        kinds = [a["kind"] for a in actions]
        self.assertEqual(kinds.count("review-row"), 0)
        self.assertEqual(kinds.count("close-issue"), 2)
        ft = self._issue_transport()
        w = iolive.ActionApplier(store.Store(ft), board_branch="main")
        # done 即归档（by940528-sudo/muse-ops#526 板行 3720）：
        # 夹具 done 行 701 本轮即归档，给 snapshot sha 走逐行回退
        res = w.apply(actions, rows, {"board/701.tsv": "sha701"}, NOW_I)
        self.assertEqual(res["failed"], [])
        self.assertEqual(res["archived"], [701])
        self.assertNotIn(701, [r["id"] for r in res["rows"]])
        # 不补建审查行：板上无新行
        new_rows = [r for r in res["rows"] if r["id"] not in (701, 702)]
        self.assertEqual(new_rows, [])
        # 关单真投递到对应仓、终态 closed，回执带仓名幂等键
        self.assertEqual(
            ft.issues[("by940528-sudo/muse-ops", 78)]["state"], "closed")
        self.assertEqual(
            ft.issues[("by940528-sudo/muse-exp", 70)]["state"], "closed")
        self.assertTrue(any(
            "<!-- clerk:close-muse-ops-78-pr-31 -->" in c["body"]
            for c in ft.issues[("by940528-sudo/muse-ops", 78)]["comments"]))
        self.assertTrue(any(
            "<!-- clerk:close-muse-exp-70-pr-14 -->" in c["body"]
            for c in ft.issues[("by940528-sudo/muse-exp", 70)]["comments"]))
        # 第二轮扫描（板已含新行、单据状态已 closed）：零对账动作
        with open(os.path.join(FIX, "scan-xrepo.json"), encoding="utf-8") as f:
            payload2 = json.load(f)
        payload2["xrepo"]["muse-ops"]["issue_states"]["78"] = "closed"
        payload2["xrepo"]["muse-exp"]["issue_states"]["70"] = "closed"
        ev2 = clerk_mod.normalize_event(payload2, "schedule")
        actions2 = clerk_mod.reconcile(ev2, res["rows"], NOW_I, set())
        self.assertEqual(
            [a for a in actions2
             if a["kind"] in ("review-row", "close-issue")], [])
        # 第一轮动作原样重放（快照陈旧）：不重复发回执评论
        res2 = w.apply(actions, res["rows"], {}, NOW_I)
        self.assertEqual(
            len([r for r in res2["rows"] if r["ref"] in ("exp#16", "ops#32")]), 0)
        self.assertEqual(
            len(ft.issues[("by940528-sudo/muse-ops", 78)]["comments"]), 1)
        self.assertIn("close-muse-ops-78-pr-31", res2["comment_skipped"])

    def test_x_reconcile_pings_no_backfill_no_autoclose(self):
        # muse-pings 本仓入对账：派生单轨开放 PR 缺审查行不补建；
        # 本仓已合入 PR 纵有机械关闭声明也不由对账代关（走事件链
        # 第 1 步）。
        import gh
        self.assertIn("muse-pings", gh.XREPO_REPOS)
        self.assertEqual(tuple(gh.XREPO_REPOS),
                         tuple(clerk_mod.XREPO_REPOS))
        snap = {"muse-pings": {
            "open_prs": [
                {"number": 40, "title": "本仓待审行漏建",
                 "body": "代次：1｜执行人：bai1｜审查者：bai2｜验收人：bai0"},
                {"number": 41, "title": "已有待审行",
                 "body": "代次：1｜执行人：bai1｜审查者：bai2"}],
            "merged_prs": [{"number": 39, "title": "已合入",
                            "body": "Closes #88"}],
            "issue_bodies": {"88": "正文。\n关闭条件：机械"},
            "issue_states": {"88": "open"}}}
        ev = {"type": "schedule", "xrepo": snap}
        rows = [{"id": 5, "owner": "bai2", "state": "ready",
                 "blocked_by": [], "lease_until": 0, "gen": 1,
                 "ref": "pings#41", "title": "[审] PR #41",
                 "updated": NOW_I, "kind": "review", "src": "pr-41",
                 "due": 0, "holder": "", "meta": ""}]
        actions = clerk_mod.reconcile_xrepo(ev, rows, NOW_I)
        self.assertEqual(
            [a for a in actions if a["kind"] == "review-row"], [])
        self.assertEqual([a for a in actions if a.get("close_issue")], [])



class MathXrepoTest(unittest.TestCase):
    """by940528-sudo/muse-ops#271：muse-math 入对账范围——注册表派生一致（漏仓即红，防再漏）；派生单轨开放
    PR 不补待审行。"""

    def test_registry_derivations_cover_all_repos(self):
        import teamlib
        import gh
        self.assertEqual(tuple(gh.XREPO_REPOS),
                         tuple(teamlib.REPO_NAMES))
        self.assertIn("muse-math", gh.XREPO_REPOS)
        for name in teamlib.REPO_NAMES:
            self.assertEqual(clerk_mod.REPO_ALIASES[name.lower()], name)
        self.assertEqual(clerk_mod.REPO_ALIASES["math"], "muse-math")
        self.assertEqual(clerk_mod.REPO_ALIASES["exp"], "muse-exp")

    def test_math_open_pr_no_backfill(self):
        snap = {"muse-math": {
            "open_prs": [{"number": 80, "title": "数学待审",
                          "body": "代次：1｜执行人：bai7｜审查者：pool"}],
            "merged_prs": [], "closed_prs": [],
            "issue_bodies": {}, "issue_states": {}}}
        ev = {"type": "schedule", "xrepo": snap}
        actions = clerk_mod.reconcile_xrepo(ev, [], NOW_I)
        self.assertEqual(
            [a for a in actions if a["kind"] == "review-row"], [])


class Ops195ReviewGuardTest(unittest.TestCase):
    """ops#195 组：存量待审行保障——事件轮对账（不再只挂
    schedule）、文员行在 PR 关闭后自动收尾；派生单轨不补建、
    不落审催行（超时扩呈现归 derive）。plan 级断言。"""

    def _row(self, **kw):
        r = {"id": 1, "owner": "pool", "state": "ready",
             "blocked_by": [], "lease_until": 0, "gen": 1,
             "ref": "trpg#400", "title": "[审] muse-trpg PR #400",
             "updated": NOW_I, "kind": "review",
             "src": "xrepo-pr-muse-trpg-400", "due": 0,
             "holder": "", "meta": ""}
        r.update(kw)
        return r

    def _snap(self, repo, open_prs=(), closed_prs=()):
        return {repo: {"open_prs": list(open_prs),
                       "closed_prs": list(closed_prs),
                       "merged_prs": [], "issue_bodies": {},
                       "issue_states": {}}}

    def test_x_snapshot_closed_prs(self):
        # gh.xrepo 快照带已关闭 PR 全集（含未合入关闭），供对账收尾判读
        import gh

        def api(method, repo, path):
            if "issues?state=open" in path:
                return 200, []
            if "issues?state=closed" in path:
                return 200, [
                    {"number": 14, "title": "合入", "body": "",
                     "pull_request": {"merged_at": "2026-12-11T01:00:00Z"}},
                    {"number": 13, "title": "未合入关闭", "body": "",
                     "pull_request": {"merged_at": None}},
                    {"number": 72, "title": "普通关单", "body": ""}]
            return 404, {}

        snap = gh.XRepoSource(api=api).build_snapshot(
            repos=("muse-exp",), now=NOW_I)
        closed = {p["number"]: p["merged_at"]
                  for p in snap["muse-exp"]["closed_prs"]}
        self.assertEqual(closed, {14: "2026-12-11T01:00:00Z", 13: ""})

    def test_event_run_reconcile_no_review_row(self):
        # 事件轮（本仓 PR opened）顺带对账：本仓与跨仓开放 PR
        # 均不预落待审行，义务由 derive 派生。
        snap = self._snap("muse-trpg", open_prs=[
            {"number": 400, "title": "跨仓新 PR", "body": ""}])
        snap.update(self._snap("muse-pings", open_prs=[
            {"number": 900, "title": "本仓 PR",
             "body": "代次：1｜执行人：bai1｜审查者：bai2｜验收人：bai0"}]))
        ev = {"key": "pr-900:opened", "type": "pr-opened",
              "repo": "muse-pings", "number": 900,
              "title": "本仓 PR", "action": "opened", "head": "",
              "body": "代次：1｜执行人：bai1｜审查者：bai2｜验收人：bai0",
              "xrepo": snap}
        actions = clerk_mod.reconcile(ev, [], NOW_I, set())
        self.assertEqual(
            [a for a in actions if a["kind"] == "review-row"], [])
        self.assertTrue(any("派生驱动：PR #900" in a["text"]
                            for a in actions))

    def test_reconcile_autodone_closed_pr(self):
        # ③ 收尾：文员行对应 PR 已合入/已关闭且未认领 -> row-done；
        # doing 行（已被接手）、人工行（无 xrepo src）、仍 open 的
        # （含关闭又重开）一律不动；行 done 后重扫不重复产。
        rows = [
            self._row(id=11, ref="trpg#401",
                      src="xrepo-pr-muse-trpg-401"),
            self._row(id=12, owner="bai3", state="doing",
                      ref="trpg#402", src="xrepo-pr-muse-trpg-402"),
            self._row(id=13, ref="trpg#403", src=""),
            self._row(id=14, ref="trpg#404",
                      src="xrepo-pr-muse-trpg-404"),
        ]
        snap = self._snap(
            "muse-trpg",
            open_prs=[{"number": 404, "title": "重开", "body": ""}],
            closed_prs=[{"number": 401, "merged_at": "2026-12-12T01:00:00Z"},
                        {"number": 402, "merged_at": "2026-12-12T01:00:00Z"},
                        {"number": 403, "merged_at": ""},
                        {"number": 404, "merged_at": ""}])
        ev = {"type": "schedule", "xrepo": snap}
        actions = clerk_mod.reconcile_xrepo(ev, rows, NOW_I)
        dones = [a["done"] for a in actions if a["kind"] == "row-done"]
        self.assertEqual(dones, [11])
        rows[0]["state"] = "done"
        actions2 = clerk_mod.reconcile_xrepo(ev, rows, NOW_I)
        self.assertEqual(
            [a for a in actions2 if a["kind"] == "row-done"], [])

    def test_reconcile_no_esc_row_for_stale_pool(self):
        # 派生单轨：池待审行超 T1 不再落审催行（30 分钟超时扩
        # 呈现归 derive，见 review_chain_test）
        stale = self._row(id=21, ref="trpg#405",
                          src="xrepo-pr-muse-trpg-405",
                          updated=NOW_I - 2 * 3600)
        fresh = self._row(id=22, ref="trpg#406",
                          src="xrepo-pr-muse-trpg-406",
                          updated=NOW_I - 600)
        snap = self._snap("muse-trpg", open_prs=[
            {"number": 405, "title": "t", "body": ""},
            {"number": 406, "title": "t", "body": ""}])
        ev = {"type": "schedule", "xrepo": snap}
        actions = clerk_mod.reconcile_xrepo(ev, [stale, fresh], NOW_I)
        self.assertEqual(
            [a for a in actions if a["kind"] == "review-esc-row"], [])


class ReviewDedup2299Test(unittest.TestCase):
    """板行 2299：手工带依赖门审查行与文员跨仓自动行竞态双建
    （实证板行 2294/2295，updated 差 5 秒）防双认领双审——对账
    ①已有行判据 ref 异写法同判；⑧事后销重保留依赖门目标/已
    认领/手工行，冗余文员自动行未认领自动销、已认领出声让路；
    复审行与跨仓同号不误伤。"""

    def _row(self, **kw):
        r = {"id": 1, "owner": "pool", "state": "ready",
             "blocked_by": [], "lease_until": 0, "gen": 1,
             "ref": "trpg#372", "title": "[审] muse-trpg PR #372",
             "updated": NOW_I, "kind": "review", "src": "",
             "due": 0, "holder": "", "meta": ""}
        r.update(kw)
        return r

    def _snap(self, open_prs=()):
        return {"muse-trpg": {"open_prs": list(open_prs),
                              "closed_prs": [], "merged_prs": [],
                              "issue_bodies": {}, "issue_states": {}}}

    def test_2294_2295_shape_cancels_clerk_row_keeps_gate_row(self):
        # 实证形态：2294 文员自动行 ready/pool，2295 手工行
        # ready/pool 且是 2183 的依赖门目标 -> 只销 2294。
        rows = [
            self._row(id=2294, src="xrepo-pr-muse-trpg-372"),
            self._row(id=2295, title="[审] muse-trpg PR #372 M1"
                      "开局会：此行是 M2 板行 2183 的硬依赖门"),
            self._row(id=2183, owner="bai2", state="doing",
                      ref="ops#411", kind="", blocked_by=[2295],
                      title="[设计拆分·M2] 段循环换面"),
        ]
        ev = {"type": "schedule",
              "xrepo": self._snap([{"number": 372, "title": "t",
                                    "body": ""}])}
        actions = clerk_mod.reconcile_xrepo(ev, rows, NOW_I)
        self.assertEqual([a for a in actions
                          if a["kind"] == "review-row"], [])
        self.assertEqual([a["done"] for a in actions
                          if a["kind"] == "row-done"], [2294])

    def test_both_claimed_noop_yield_not_yank(self):
        # 双行都已被认领（实证 23:14/23:15 形态）：不强销任何
        # 一行，出声待让路，保留行判依赖门目标 2295。
        rows = [
            self._row(id=2294, owner="bai6", state="doing",
                      src="xrepo-pr-muse-trpg-372"),
            self._row(id=2295, owner="bai9", state="doing"),
            self._row(id=2183, owner="bai2", state="doing",
                      ref="ops#411", kind="", blocked_by=[2295],
                      title="[设计拆分·M2] 段循环换面"),
        ]
        actions = clerk_mod.reconcile_review_dedup(rows)
        self.assertEqual([a for a in actions if a.get("done")], [])
        self.assertTrue(any("待让路" in a["text"]
                            and "#2295" in a["text"]
                            for a in actions))

    def test_manual_row_ref_variant_blocks_auto_row(self):
        # 手工行 ref 写全名 by940528-sudo/muse-trpg#372：对账①
        # 规范化后同判，不新建自动行。
        rows = [self._row(id=2295,
                          ref="by940528-sudo/muse-trpg#372")]
        ev = {"type": "schedule",
              "xrepo": self._snap([{"number": 372, "title": "t",
                                    "body": ""}])}
        actions = clerk_mod.reconcile_xrepo(ev, rows, NOW_I)
        self.assertEqual([a for a in actions
                          if a["kind"] == "review-row"], [])

    def test_rereview_and_cross_repo_same_number_not_deduped(self):
        # 复审行与一审行同 ref 并存合法；跨仓同号（ops#372 与
        # trpg#372）不是同一 PR，均不销重。
        rows = [
            self._row(id=2294, src="xrepo-pr-muse-trpg-372"),
            self._row(id=2300, owner="bai6",
                      title="[复审] muse-trpg PR #372 返工新头",
                      src="xrepo-rereview-muse-trpg-372-c1-13a68df"),
            self._row(id=2301, ref="ops#372",
                      src="xrepo-pr-muse-ops-372"),
        ]
        self.assertEqual(clerk_mod.reconcile_review_dedup(rows), [])

    def test_done_row_not_counted(self):
        # 已 done 一审行不参与销重（活行只剩一张即无重复）。
        rows = [
            self._row(id=2294, state="done", owner="bai6",
                      src="xrepo-pr-muse-trpg-372"),
            self._row(id=2295, owner="bai9", state="doing"),
        ]
        self.assertEqual(clerk_mod.reconcile_review_dedup(rows), [])


class StaleReviewGuard1713Test(unittest.TestCase):
    """板行 1713（bai6 裁定，pings#80 评论 7660971361）：文员防
    滞后审查行两道防线——① pr-opened 处理前校验 PR 当前状态，
    已关闭/合入不建待审行；② 对账收尾③扩围到全部文员自造
    审查行 ready 未认领者＋审催行，doing 不碰。"""

    BODY = "代次：1｜执行人：bai1｜审查者：bai2｜验收人：bai0"

    def _row(self, **kw):
        r = {"id": 1, "owner": "pool", "state": "ready",
             "blocked_by": [], "lease_until": 0, "gen": 1,
             "ref": "pings#80", "title": "[审] PR #80",
             "updated": NOW_I, "kind": "review", "src": "pr-80",
             "due": 0, "holder": "", "meta": ""}
        r.update(kw)
        return r

    def _snap(self, repo, open_prs=(), closed_prs=()):
        return {repo: {"open_prs": list(open_prs),
                       "closed_prs": list(closed_prs),
                       "merged_prs": [], "issue_bodies": {},
                       "issue_states": {}}}

    def _opened_ev(self, **kw):
        ev = {"key": "pr-80:synchronize", "type": "pr-opened",
              "repo": "muse-pings", "number": 80, "title": "t",
              "action": "synchronize", "head": "9bec9410",
              "body": self.BODY, "pr_state": "open", "pr_merged": False}
        ev.update(kw)
        return ev

    def test_late_pr_opened_after_merge_no_rebuild_pings80(self):
        # 复现 pings#80 时序：PR 合入、原审查行 1616 已 done 销行后，
        # 迟到 pr-opened 事件（载荷 state 仍 open）到达——快照显示
        # 已合入关闭，不得复活审查行（原事故新建了板行 1627）。
        rows = [self._row(id=1616, owner="bai9", state="done")]
        snap = self._snap("muse-pings", closed_prs=[
            {"number": 80, "merged_at": "2026-12-12T20:17:10Z"}])
        actions = clerk_mod.reconcile(self._opened_ev(xrepo=snap), rows,
                                 NOW_I, set())
        self.assertEqual(
            [a for a in actions if a["kind"] == "review-row"], [])
        self.assertTrue(any(a["kind"] == "noop" and "防滞后审查行"
                            in a["text"] for a in actions))
        # 无快照时载荷/enrich 状态 closed 同样挡（edited 亦然）
        for kw in ({"pr_state": "closed"},
                   {"pr_state": "closed", "pr_merged": True,
                    "action": "edited", "key": "pr-80:edited"}):
            actions = clerk_mod.reconcile(self._opened_ev(**kw), rows,
                                     NOW_I, set())
            self.assertEqual(
                [a for a in actions if a["kind"] == "review-row"], [], kw)
            self.assertTrue(any("不建待审行" in a["text"]
                                for a in actions), kw)

    def test_reopened_pr_event_no_review_row(self):
        # 关闭后重开：快照 open 名单优先（closed 窗口内仍有旧记录），
        # 派生单轨不重建待审行，义务由 derive 重新派生。
        rows = [self._row(id=1616, owner="bai9", state="done")]
        snap = self._snap(
            "muse-pings",
            open_prs=[{"number": 80, "title": "t", "body": self.BODY}],
            closed_prs=[{"number": 80, "merged_at": ""}])
        ev = self._opened_ev(action="reopened", key="pr-80:reopened",
                             xrepo=snap)
        actions = clerk_mod.reconcile(ev, rows, NOW_I, set())
        self.assertEqual(
            [a for a in actions if a["kind"] == "review-row"], [])
        self.assertTrue(any("派生驱动：PR #80" in a["text"]
                            for a in actions))

    def test_enrich_current_state_overrides_stale_payload(self):
        # --source gh：enrich 现查当前状态覆盖载荷快照（板行 1713
        # ①的 live 证据面）；现查失败记降级、不挂 pr_current。
        import gh
        payload = {"action": "synchronize",
                   "repository": {"name": "muse-pings"},
                   "pull_request": {"number": 80, "state": "open",
                                    "merged": False, "title": "t",
                                    "body": self.BODY,
                                    "head": {"sha": "9bec9410"},
                                    "base": {"ref": "main"},
                                    "user": {"login": "by940528-sudo"}}}
        gs = gh.GhSource(api=lambda m, r, p: (
            200, {"state": "closed", "merged": True}))
        out = gs.enrich_payload(dict(payload), "pull_request",
                                "by940528-sudo/muse-pings")
        self.assertEqual(out["pr_current"],
                         {"state": "closed", "merged": True})
        ev = clerk_mod.normalize_event(out, "pull_request")
        self.assertEqual(ev["type"], "pr-opened")
        self.assertEqual(ev["pr_state"], "closed")
        self.assertTrue(ev["pr_merged"])
        actions = clerk_mod.reconcile(
            ev, [self._row(id=1616, owner="bai9", state="done")],
            NOW_I, set())
        self.assertEqual(
            [a for a in actions if a["kind"] == "review-row"], [])
        gs2 = gh.GhSource(api=lambda m, r, p: (500, {}))
        out2 = gs2.enrich_payload(dict(payload), "pull_request",
                                  "by940528-sudo/muse-pings")
        self.assertNotIn("pr_current", out2)
        self.assertEqual(len(gs2.degraded), 1)

    def test_reconcile_expanded_autodone_and_esc(self):
        # ②扩围：点名 ready（pr-<号>）、复审 ready、池 ready 均销；
        # doing 不销、open 不销；审催行 PR 已关闭销、审查行已 done
        # （PR 仍 open/窗口外）销、doing 审催与审查行活着的审催不销。
        rows = [
            self._row(id=1627, owner="bai2"),  # 点名 ready，活例形态
            self._row(id=1671, kind="check",
                      src="clerk-review-esc-muse-pings-80",
                      title="[审催] muse-pings PR #80 待审行 #1627",
                      meta="esc=1;review_row=1627"),
            self._row(id=31, owner="bai3", state="doing",
                      ref="pings#81", src="pr-81"),
            self._row(id=32, owner="bai2", ref="pings#82", src="pr-82"),
            self._row(id=41, owner="bai1", ref="trpg#401",
                      src="xrepo-rereview-muse-trpg-401-c9001-def5678"),
            self._row(id=42, ref="trpg#402",
                      src="xrepo-pr-muse-trpg-402"),
            self._row(id=99, owner="bai1", state="done",
                      ref="trpg#403", src="xrepo-pr-muse-trpg-403"),
            self._row(id=43, kind="check", ref="trpg#403",
                      src="clerk-review-esc-muse-trpg-403",
                      title="[审催] muse-trpg PR #403 待审行 #99",
                      meta="esc=1;review_row=99"),
            self._row(id=44, owner="bai4", state="doing", kind="check",
                      ref="trpg#403",
                      src="clerk-review-esc-muse-trpg-403",
                      title="[审催] doing", meta="esc=1;review_row=99"),
            self._row(id=45, owner="bai1", ref="trpg#404",
                      src="xrepo-pr-muse-trpg-404"),
            self._row(id=46, kind="check", ref="trpg#404",
                      src="clerk-review-esc-muse-trpg-404",
                      title="[审催] 审查行活着",
                      meta="esc=1;review_row=45"),
            self._row(id=47, owner="bai2", ref="trpg#405",
                      src="pr-405"),  # src 与 ref 仓对不上：不碰
        ]
        snap = self._snap(
            "muse-pings",
            open_prs=[{"number": 82, "title": "t", "body": ""}],
            closed_prs=[
                {"number": 80, "merged_at": "2026-12-12T20:17:10Z"},
                {"number": 81, "merged_at": "2026-12-12T20:17:10Z"},
                {"number": 82, "merged_at": ""}])
        snap.update(self._snap(
            "muse-trpg",
            open_prs=[{"number": 403, "title": "t", "body": ""},
                      {"number": 404, "title": "t", "body": ""}],
            closed_prs=[
                {"number": 401, "merged_at": "2026-12-12T01:00:00Z"},
                {"number": 402, "merged_at": ""},
                {"number": 405, "merged_at": "2026-12-12T01:00:00Z"}]))
        ev = {"type": "schedule", "xrepo": snap}
        actions = clerk_mod.reconcile_xrepo(ev, rows, NOW_I)
        dones = sorted(a["done"] for a in actions
                       if a["kind"] == "row-done")
        self.assertEqual(dones, [41, 42, 43, 1627, 1671])
        # 销后重扫零重复
        for r in rows:
            if r["id"] in dones:
                r["state"] = "done"
        actions2 = clerk_mod.reconcile_xrepo(ev, rows, NOW_I)
        self.assertEqual(
            [a for a in actions2 if a["kind"] == "row-done"], [])

    def test_merged_event_and_reconcile_no_double_done(self):
        # pr-merged 事件路销行＋同轮对账收尾③扩围命中同一行：
        # row-done 只产一份，不双写。
        rows = [self._row(id=1627, owner="bai2")]
        snap = self._snap("muse-pings", closed_prs=[
            {"number": 80, "merged_at": "2026-12-12T20:17:10Z"}])
        ev = {"key": "pr-80:merged", "type": "pr-merged",
              "repo": "muse-pings", "number": 80, "body": self.BODY,
              "issue_bodies": {}, "xrepo": snap}
        actions = clerk_mod.reconcile(ev, rows, NOW_I, set())
        self.assertEqual(
            [a["done"] for a in actions if a["kind"] == "row-done"],
            [1627])


class Ops197VerdictRowsTest(unittest.TestCase):
    """ops#197 组：跨仓 PR /verdict 对账收尾（派生单轨不建返工/
    复审行，义务由 derive 派生）——池行被取代收尾、手工行覆盖、
    重扫零重复。"""

    VTS = "2026-12-12T01:00:00Z"
    STAMPS = {"bai1": 1, "bai2": 1, "bai6": 1}

    def _row(self, **kw):
        r = {"id": 1, "owner": "bai1", "state": "doing",
             "blocked_by": [], "lease_until": 0, "gen": 1,
             "ref": "trpg#400", "title": "[审] muse-trpg PR #400",
             "updated": NOW_I, "kind": "review",
             "src": "xrepo-pr-muse-trpg-400", "due": 0,
             "holder": "", "meta": ""}
        r.update(kw)
        return r

    def _snap(self, comments, head_sha="abc1234deadbeef",
              head_ts="2026-12-12T00:30:00Z"):
        return {"muse-trpg": {
            "open_prs": [{"number": 400, "title": "[bai6] 某件",
                          "body": "代次：1｜执行人：bai6｜审查者：pool"
                                  "｜验收人：bai0"}],
            "closed_prs": [], "merged_prs": [], "issue_bodies": {},
            "issue_states": {},
            "pr_comments": {"400": comments},
            "pr_heads": {"400": {"sha": head_sha, "ts": head_ts}}}}

    def _comment(self, body, cid=9001, ts=None, assoc="OWNER"):
        return {"id": cid, "body": body,
                "created_at": ts or self.VTS,
                "author_association": assoc,
                "author_login": "by940528-sudo"}

    def _plan(self, snap, rows):
        ev = {"type": "schedule", "xrepo": snap}
        return clerk_mod.reconcile_xrepo(
            ev, rows, NOW_I, self.STAMPS)

    def test_changes_no_rework_row_rescan_idempotent(self):
        snap = self._snap([self._comment(
            "[bai1] /verdict changes@abc1234 ｜ 证据不足，补回放")])
        rows = [self._row()]
        actions = self._plan(snap, rows)
        self.assertEqual(
            [a for a in actions
             if a["kind"] in ("rework-row", "rereview-row")], [])
        # 已认领审查行不被文员收尾（审查者本人 done）
        self.assertEqual(
            [a for a in actions if a["kind"] == "row-done"], [])
        actions2 = self._plan(snap, rows)
        self.assertEqual(
            [a for a in actions2
             if a["kind"] in ("rework-row", "rereview-row")], [])

    def test_new_head_no_rereview_row(self):
        # 绑头打回后作者推新头：re-review 由 derive 派生，不落行
        snap = self._snap(
            [self._comment(
                "[bai1] /verdict changes@abc1234 ｜ 证据不足")],
            head_sha="def5678cafebabe",
            head_ts="2026-12-12T02:00:00Z")
        actions = self._plan(snap, [self._row(state="done")])
        self.assertEqual(
            [a for a in actions
             if a["kind"] in ("rework-row", "rereview-row")], [])

    def test_unbound_verdict_new_head_by_time(self):
        # 打回未绑头：头提交时刻晚于 verdict 评论即新头，同样不落行
        snap = self._snap(
            [self._comment("[bai1] /verdict changes ｜ 证据不足")],
            head_sha="def5678cafebabe",
            head_ts="2026-12-12T02:00:00Z")
        actions = self._plan(snap, [self._row(state="done")])
        self.assertEqual(
            [a for a in actions
             if a["kind"] in ("rework-row", "rereview-row")], [])

    def test_manual_rows_cover_and_pool_row_superseded(self):
        # 手工兜底返工行已在板（标题带评论 id）：不重落；
        # 未认领池待审行被取代自动收尾
        snap = self._snap([self._comment(
            "[bai1] /verdict changes@abc1234 ｜ 证据不足")])
        pool = self._row(owner="pool", state="ready")
        manual = self._row(
            id=2, owner="bai6", state="ready", kind="",
            src="", title="[返工] muse-trpg PR #400 打回"
                          "（verdict 评论 9001，手工兜底）")
        actions = self._plan(snap, [pool, manual])
        self.assertEqual(
            [a for a in actions if a["kind"] == "rework-row"], [])
        self.assertEqual(
            [a["done"] for a in actions if a["kind"] == "row-done"],
            [1])

    def test_pool_verdict_dones_pool_no_rework_row(self):
        # 池行未认领时成员 verdict：不落返工行、池行收尾
        snap = self._snap([self._comment(
            "[bai1] /verdict changes@abc1234 ｜ 证据不足")])
        actions = self._plan(
            snap, [self._row(owner="pool", state="ready")])
        self.assertEqual(
            [a for a in actions if a["kind"] == "rework-row"], [])
        self.assertEqual(
            [a["done"] for a in actions if a["kind"] == "row-done"],
            [1])

    def test_invalid_or_approve_verdicts_land_nothing(self):
        cases = [
            # 非当前审查人署名
            [self._comment("[bai2] /verdict changes@abc1234 ｜ 不行")],
            # 作者自审打回
            [self._comment("[bai6] /verdict changes@abc1234 ｜ 不行")],
            # 无理由
            [self._comment("[bai1] /verdict changes@abc1234")],
            # 未授权评论者
            [self._comment("[bai1] /verdict changes@abc1234 ｜ 不行",
                           assoc="NONE")],
            # 最新 verdict 已 approve（打回已被后续通过取代）
            [self._comment("[bai1] /verdict changes@abc1234 ｜ 不行"),
             self._comment("[bai1] /verdict approve@abc1234 ｜ 已改好",
                           cid=9002, ts="2026-12-12T03:00:00Z")],
        ]
        for comments in cases:
            actions = self._plan(self._snap(comments), [self._row()])
            self.assertEqual(
                [a for a in actions
                 if a["kind"] in ("rework-row", "rereview-row")],
                [], comments)

    def test_snapshot_fetches_pr_comments_and_head(self):
        # gh.xrepo 快照补开放 PR 评论；verdict 头（pr_heads）只在评论
        # 含 /verdict 时补；CI 面（pr_checks，2026-12-13 先行件）
        # 则全开放 PR 补 pulls 状态，401 亦在内、其 pulls 读取
        # 失败记 None＋降级，不拖垮快照。
        import gh
        calls = []

        def api(method, repo, path):
            calls.append(path)
            if "issues?state=open" in path:
                return 200, [
                    {"number": 400, "title": "[bai6] 某件", "body": "B",
                     "pull_request": {"url": "u"}},
                    {"number": 401, "title": "[bai6] 另一件",
                     "body": "B", "pull_request": {"url": "u"}}]
            if "issues?state=closed" in path:
                return 200, []
            if path.startswith("issues/400/comments"):
                return 200, [{
                    "id": 9001, "created_at": self.VTS,
                    "body": "[bai1] /verdict changes@abc1234 ｜ 不行",
                    "author_association": "OWNER",
                    "user": {"login": "by940528-sudo"}}]
            if path.startswith("issues/401/comments"):
                return 200, [{
                    "id": 9002, "created_at": self.VTS,
                    "body": "[bai1] 接审",
                    "author_association": "OWNER",
                    "user": {"login": "by940528-sudo"}}]
            if path == "pulls/400":
                return 200, {"head": {"sha": "abc1234deadbeef"}}
            if path == "commits/abc1234deadbeef":
                return 200, {"commit": {"committer": {
                    "date": "2026-12-12T00:30:00Z"}}}
            return 404, {}

        snap = gh.XRepoSource(api=api).build_snapshot(
            repos=("muse-trpg",), now=NOW_I)
        entry = snap["muse-trpg"]
        self.assertEqual(entry["pr_comments"]["400"][0]["id"], 9001)
        self.assertEqual(entry["pr_heads"]["400"],
                         {"sha": "abc1234deadbeef",
                          "ts": "2026-12-12T00:30:00Z"})
        self.assertNotIn("401", entry["pr_heads"])
        self.assertIn("pulls/401", calls)  # CI 面全 PR 补状态
        self.assertIsNone(entry["pr_checks"]["401"])
        self.assertEqual(entry["pr_checks"]["400"]["sha"],
                         "abc1234deadbeef")
        self.assertEqual(entry["pr_checks"]["400"]["checks_error"],
                         "404")


class Ops401RereviewGateTest(unittest.TestCase):
    """ops#401 组：返工未交件的在途新头不计轮、存量自动复审行
    同门销（活例 TRPG-muse#364 两在途头 9401829/ca0a420）；
    派生单轨不落复审行；真返工打回正常计轮至预警；同 PR 同头
    复审行去重。"""

    STAMPS = {"bai1": 1, "bai6": 1, "bai8": 1}

    def _row(self, **kw):
        r = {"id": 1, "owner": "bai1", "state": "done",
             "blocked_by": [], "lease_until": 0, "gen": 1,
             "ref": "trpg#364", "title": "[审] TRPG-muse PR #364",
             "updated": NOW_I, "kind": "review",
             "src": "xrepo-pr-TRPG-muse-364", "due": 0,
             "holder": "", "meta": ""}
        r.update(kw)
        return r

    def _rework(self, **kw):
        base = {"id": 2, "owner": "bai8", "state": "doing",
                "kind": "work", "src": "xrepo-verdict-TRPG-muse-364-c101",
                "title": "[返工] TRPG-muse PR #364 打回"}
        base.update(kw)
        return self._row(**base)

    def _comment(self, body, cid, ts):
        return {"id": cid, "body": body, "created_at": ts,
                "author_association": "OWNER",
                "author_login": "by940528-sudo"}

    def _data(self, comments, head_sha="9401829f89acd466",
              head_ts="2026-12-13T02:00:00Z"):
        return {"open_prs": [{"number": 364, "title": "[bai8] 件",
                              "body": "代次：1｜执行人：bai8｜"
                                      "审查者：pool｜验收人：bai0"}],
                "closed_prs": [], "merged_prs": [],
                "pr_comments": {"364": comments},
                "pr_heads": {"364": {"sha": head_sha, "ts": head_ts}}}

    def _verdict(self, cid=101, sha="44ea213", ts="2026-12-13T01:00:00Z"):
        return self._comment(
            f"[bai1] /verdict changes@{sha} ｜ 四项未修", cid, ts)

    def test_in_transit_head_no_rereview_row(self):
        # 活例回放：返工行 doing 时推在途头 9401829，不落复审行
        data = self._data([self._verdict()])
        acts = clerk_mod.reconcile_xrepo_verdict_rows(
            "TRPG-muse", data, [self._row(), self._rework()],
            self.STAMPS)
        self.assertEqual(
            [a for a in acts if a["kind"] == "rereview-row"], [])
        self.assertTrue(any("在途" in a.get("text", "")
                            for a in acts))

    def test_in_transit_auto_rereview_row_cancelled(self):
        # 存量自动复审行指在途头且 ready：交件门自动销
        auto = self._row(
            id=3, owner="bai1", state="ready",
            src="xrepo-rereview-TRPG-muse-364-c101-9401829",
            title="[复审] TRPG-muse PR #364 返工新头 9401829")
        acts = clerk_mod.reconcile_xrepo_verdict_rows(
            "TRPG-muse", self._data([self._verdict()]),
            [self._row(), self._rework(), auto], self.STAMPS)
        self.assertIn(3, [a["done"] for a in acts
                          if a["kind"] == "row-done"])
        self.assertEqual(
            [a for a in acts if a["kind"] == "rereview-row"], [])

    def test_rework_done_no_rereview_row(self):
        # 交件后 re-review 由 derive 派生，文员不落复审行
        acts = clerk_mod.reconcile_xrepo_verdict_rows(
            "TRPG-muse", self._data([self._verdict()]),
            [self._row(), self._rework(state="done")], self.STAMPS)
        self.assertEqual(
            [a for a in acts if a["kind"] == "rereview-row"], [])

    def test_author_request_no_rereview_row(self):
        comments = [self._verdict(), self._comment(
            "[bai8] 返工交件，请复审新头 9401829", 102,
            "2026-12-13T03:00:00Z")]
        acts = clerk_mod.reconcile_xrepo_verdict_rows(
            "TRPG-muse", self._data(comments),
            [self._row(), self._rework()], self.STAMPS)
        self.assertEqual(
            [a for a in acts if a["kind"] == "rereview-row"], [])

    def test_same_head_rereview_dedup(self):
        # 同头已有池复审行＋手工复审行：不新建，ready 重复销一
        pool = self._row(id=3, owner="pool", state="ready", src="",
                         title="[复审] TRPG-muse PR #364 头 9401829")
        manual = self._row(id=4, owner="bai1", state="ready", src="",
                           title="[复审] PR #364 新头 9401829 手工")
        acts = clerk_mod.reconcile_xrepo_verdict_rows(
            "TRPG-muse", self._data([self._verdict()]),
            [self._row(), self._rework(state="done"), pool, manual],
            self.STAMPS)
        self.assertEqual(
            [a for a in acts if a["kind"] == "rereview-row"], [])
        dones = [a["done"] for a in acts if a["kind"] == "row-done"]
        self.assertIn(3, dones)       # 池行销重/收尾
        self.assertNotIn(4, dones)    # 指名手工行保留为唯一行

    def test_pool_rereview_only_leaves_one_live_row(self):
        # 板行 2671（推翻 PR #106 旧口径）：池复审行独存且覆盖
        # 当前头＋返工行 done——池行本身就是保留行，不新建指名
        # 行、不销池行，最终恰一张活复审行。旧口径「建指名行
        # 同轮销池行」在 derive 档指名行被抑制、销行照执行，
        # 致 muse-pings#121 板行 2658/2670 两度孤儿误销。
        pool = self._row(id=3, owner="pool", state="ready", src="",
                         title="[复审] TRPG-muse PR #364 头 9401829")
        rows = [self._row(), self._rework(state="done"), pool]
        acts = clerk_mod.reconcile_xrepo_verdict_rows(
            "TRPG-muse", self._data([self._verdict()]), rows,
            self.STAMPS)
        dones = {a["done"] for a in acts if a["kind"] == "row-done"}
        new = [a for a in acts if a["kind"] == "rereview-row"]
        live_after = [r for r in rows
                      if r["state"] != "done"
                      and "[复审]" in r["title"]
                      and r["id"] not in dones]
        self.assertEqual(len(live_after) + len(new), 1)
        self.assertEqual(len(new), 0)
        self.assertNotIn(3, dones)  # 覆盖当前头的池行不得销

    def test_pool_rereview_variants_leave_one_live_row(self):
        # 同类形态：多张池 ready 复审行独存（留最早、余者销重）、
        # 已认领池复审行独存，最终都恰一张活复审行、不新建
        for extra, want_new in (
                ([self._row(id=3, owner="pool", state="ready",
                            src="",
                            title="[复审] PR #364 头 9401829"),
                  self._row(id=4, owner="pool", state="ready",
                            src="",
                            title="[复审] PR #364 头 9401829 再")], 0),
                ([self._row(id=3, owner="pool", state="doing",
                            src="",
                            title="[复审] PR #364 头 9401829")], 0)):
            rows = [self._row(), self._rework(state="done")] + extra
            acts = clerk_mod.reconcile_xrepo_verdict_rows(
                "TRPG-muse", self._data([self._verdict()]), rows,
                self.STAMPS)
            dones = {a["done"] for a in acts
                     if a["kind"] == "row-done"}
            new = [a for a in acts if a["kind"] == "rereview-row"]
            live_after = [r for r in rows
                          if r["state"] != "done"
                          and "[复审]" in r["title"]
                          and r["id"] not in dones]
            self.assertEqual(len(new), want_new)
            self.assertEqual(len(live_after) + len(new), 1)

    def test_gate_manual_pool_rereview_not_tail_killed(self):
        # 交件门明示不销的手工池复审行，不得被池收尾段同轮销掉
        pool = self._row(id=3, owner="pool", state="ready", src="",
                         title="[复审] TRPG-muse PR #364 头 9401829")
        acts = clerk_mod.reconcile_xrepo_verdict_rows(
            "TRPG-muse", self._data([self._verdict()]),
            [self._row(), self._rework(), pool], self.STAMPS)
        self.assertNotIn(3, [a["done"] for a in acts
                             if a["kind"] == "row-done"])
        self.assertEqual(
            [a for a in acts if a["kind"] == "rereview-row"], [])

    def _rounds(self, comments, rows):
        return clerk_mod.reconcile_xrepo_rounds(
            "TRPG-muse", self._data(comments), rows, self.STAMPS)

    def test_live_example_two_in_transit_heads_not_counted(self):
        # 活例回放：一审打回计 1，两在途头打回不计、不落预警/
        # 耗尽行，来源落 rounds_skip 防重计
        comments = [
            self._verdict(101, "44ea213", "2026-12-13T01:00:00Z"),
            self._verdict(102, "9401829", "2026-12-13T04:00:00Z"),
            self._verdict(103, "ca0a420", "2026-12-13T07:00:00Z")]
        rows = [self._row(), self._rework()]
        acts = self._rounds(comments, rows)
        counts = [a for a in acts if a["kind"] == "rounds-count"]
        self.assertEqual(len(counts), 1)
        self.assertIn("rounds=1", counts[0]["update"]["set"]["meta"])
        import teamlib
        meta = teamlib.parse_meta(
            counts[0]["update"]["set"]["meta"])
        self.assertEqual(meta.get("rounds_skip"), "c102,c103")
        self.assertEqual(
            [a for a in acts if a["kind"] in
             ("rounds-warning-row", "rounds-exhausted-row")], [])
        # 重扫（meta 已落）：零新计
        rows[0] = dict(rows[0],
                       meta=counts[0]["update"]["set"]["meta"])
        acts2 = self._rounds(comments, rows)
        self.assertEqual(
            [a for a in acts2 if a["kind"] == "rounds-count"], [])

    def test_true_rework_changes_counts_to_warning(self):
        # 作者请复审后的真返工打回计第 2 轮并落预警行
        comments = [
            self._verdict(101, "44ea213", "2026-12-13T01:00:00Z"),
            self._comment("[bai8] 返工交件，请复审", 102,
                          "2026-12-13T03:00:00Z"),
            self._verdict(103, "9401829", "2026-12-13T04:00:00Z")]
        acts = self._rounds(comments, [self._row(), self._rework()])
        counts = [a for a in acts if a["kind"] == "rounds-count"]
        self.assertIn("rounds=2", counts[0]["update"]["set"]["meta"])
        self.assertEqual(
            len([a for a in acts
                 if a["kind"] == "rounds-warning-row"]), 1)

    def test_rework_done_in_window_counts(self):
        # 返工行窗口内 done 亦为交件信号
        from datetime import datetime, timezone
        done_ts = int(datetime(2026, 12, 13, 3,
                               tzinfo=timezone.utc).timestamp())
        comments = [
            self._verdict(101, "44ea213", "2026-12-13T01:00:00Z"),
            self._verdict(103, "9401829", "2026-12-13T04:00:00Z")]
        rows = [self._row(),
                self._rework(state="done", updated=done_ts)]
        acts = self._rounds(comments, rows)
        counts = [a for a in acts if a["kind"] == "rounds-count"]
        self.assertIn("rounds=2", counts[0]["update"]["set"]["meta"])


class ClerkPoolReview2671Test(unittest.TestCase):
    """板行 2671 组：文员误销 pool 复审行（muse-pings#121 板行
    2658 落池 115 秒被销、补落 2670 再被销）。派生单轨下：PR
    open 且当前头无 verdict 的审查行不得销（覆盖当前头的池行
    作保留行；无活保留行时不销存量池行），销行 meta 必记理由
    （iolive 单点 done_by/done_at/done_reason）。"""

    NOW = 1797202805  # 2026-12-14 08:00 JST，误销时刻

    def _rows(self, pool_title, pool_updated=None):
        return [
            {"id": 2599, "owner": "bai1", "state": "done",
             "blocked_by": [], "lease_until": 0, "gen": 2,
             "ref": "pings#121", "kind": "review", "src": "",
             "title": "[复审] muse-pings PR #121 头 70d484f0",
             "updated": self.NOW - 3600, "due": 0, "holder": "",
             "meta": ""},
            {"id": 2658, "owner": "pool", "state": "ready",
             "blocked_by": [], "lease_until": 0, "gen": 1,
             "ref": "pings#121", "kind": "review", "src": "",
             "title": pool_title,
             "updated": pool_updated or self.NOW - 115,
             "due": 0, "holder": "", "meta": ""}]

    def _snap(self):
        return {"muse-pings": {
            "open_prs": [{"number": 121, "title": "[bai10] REST 打点",
                          "body": "代次：1｜执行人：bai10｜审查者：pool"
                                  "｜验收人：bai0"}],
            "closed_prs": [], "merged_prs": [], "issue_bodies": {},
            "issue_states": {},
            "pr_comments": {"121": [
                {"id": 7681919129,
                 "created_at": "2026-12-13T22:44:39Z",
                 "author_association": "OWNER",
                 "body": "[bai1 复审·打回]\n/verdict "
                         "changes@70d484f0 ｜ 改 v37 后推新头重走池审"},
                {"id": 7682119291,
                 "created_at": "2026-12-13T22:57:46Z",
                 "author_association": "OWNER",
                 "body": "[bai10 返工交件] 新头 f6e711da，请复审"}]},
            "pr_heads": {"121": {
                "sha": "f6e711dab27cd067c430762a9f968192d3a1dc1f",
                "ts": "2026-12-13T22:57:00Z"}}}}

    def _plan(self, rows):
        ev = {"type": "schedule", "key": "schedule",
              "xrepo": self._snap()}
        stamps = {m: {"epoch": self.NOW}
                  for m in ("bai1", "bai3", "bai10")}
        return clerk_mod.reconcile(ev, rows, self.NOW, set(),
                              stamps=stamps)

    def test_accident_fixture_pool_rereview_not_cancelled(self):
        # 事故同型夹具（2658 与补落 2670 两种标题）：open PR＋
        # 新头无 verdict 的 pool 复审行，不销、不另建指名复审行
        # （池行即保留行）
        for title in (
                "[复审] muse-pings PR #121 返工新头 f6e711da"
                "（作者 bai10，板行 2653）",
                "[复审·补落] muse-pings PR #121 返工新头 f6e711da"
                "（作者 bai10，板行 2653）"):
            acts = self._plan(self._rows(title))
            self.assertNotIn(
                2658, [a["done"] for a in acts if a.get("done")], title)
            self.assertEqual(
                [a for a in acts if a["kind"] == "rereview-row"],
                [], title)

    def test_stale_pool_row_not_cancelled_no_keeper(self):
        # 旧头池行（不覆盖当前头）＋无活保留行：替代义务只在
        # 派生面、未落板，存量行不孤儿销、不新建指名行
        rows = self._rows("[审] muse-pings PR #121 头 70d484f0",
                          pool_updated=self.NOW - 7200)
        acts = self._plan(rows)
        self.assertNotIn(2658,
                         [a["done"] for a in acts if a.get("done")])
        self.assertEqual(
            [a for a in acts if a["kind"] == "rereview-row"], [])

    def test_row_done_meta_records_reason(self):
        # 销行 meta 必记理由：iolive 单点落 done_by/done_at/
        # done_reason，动作自带 update meta（verdict 收口）同批
        # 合并、不被吞
        from reconciler import apply as iolive
        import teamlib

        class FakeTransport:
            def __init__(self):
                self.puts = []

            def put_contents(self, repo, path, content, message,
                             sha=None):
                self.puts.append((path, content, message, sha))
                return 201, {}

        ft = FakeTransport()
        row = {"id": 7, "owner": "bai2", "state": "doing",
               "blocked_by": [], "lease_until": 0, "gen": 1,
               "ref": "pings#121", "kind": "review", "src": "",
               "title": "[审] muse-pings PR #121",
               "updated": self.NOW - 60, "due": 0, "holder": "",
               "meta": "chain=1"}
        act = {"kind": "row-done", "writes": 1, "draft": None,
               "done": 7,
               "text": "派生驱动：认领行 #7 /verdict approve "
                       "收口 done",
               "update": {"id": 7, "set": {"meta": teamlib.fmt_meta(
                   {"chain": "1", "verdict": "approve",
                    "verdict_by": "bai2"})}}}
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply(
            [act], [row], {"board/7.tsv": "sha7"}, self.NOW)
        self.assertEqual(res["written"], [7])
        meta = teamlib.parse_meta(res["rows"][0]["meta"])
        self.assertEqual(meta.get("done_by"), "clerk")
        self.assertEqual(meta.get("done_at"), str(self.NOW))
        self.assertIn("/verdict approve", meta.get("done_reason", ""))
        self.assertEqual(meta.get("verdict"), "approve")
        self.assertEqual(meta.get("verdict_by"), "bai2")
        self.assertEqual(res["rows"][0]["state"], "done")


class Ops94Test(unittest.TestCase):
    """ops#94 执行级终态断言：needs-human 真投递、--dry-run 覆盖
    live 零写入、降级计数披露。撤掉任一修复须变红（回退验证）。"""

    def _transport(self, collide=()):
        class FakeTransport:
            def __init__(self):
                self.puts = []

            def put_contents(self, repo, path, content, message, sha=None, branch=None):
                self.puts.append((path, content))
                return (422, {}) if path in collide else (201, {})

            def delete_contents(self, repo, path, message, sha=None, branch=None):
                return 200, {}
        return FakeTransport()

    def _row(self, **kw):
        r = {"id": 413, "owner": "bai2", "state": "ready", "blocked_by": [],
             "lease_until": 0, "gen": 1, "ref": "pings#213", "title": "[审] PR",
             "updated": NOW_I, "kind": "review", "src": "pr-213",
             "due": "", "holder": "", "meta": ""}
        r.update(kw)
        return r

    def _deliver(self, actions, rows=()):
        from reconciler import apply as iolive
        ft = self._transport()
        w = iolive.ActionApplier(store.Store(ft), board_branch="main")
        res = w.apply(actions, list(rows), {}, NOW_I)
        return res, ft, w

    def test_needs_human_sites_really_create_rows(self):
        cases = []
        # verdict 无理由 -> 行给审查者 bai2
        ev = {"key": "c1", "type": "comment", "repo": "muse-pings",
              "number": 213, "body": "[bai2] /verdict changes",
              "signer": "bai2", "is_pr": True, "thread_body": "",
              "author_association": "OWNER", "author_login": "by940528-sudo"}
        cases.append((clerk_mod.reconcile(ev, [self._row()], NOW_I, set()),
                      [self._row()], "bai2", "ask"))
        # blocked 无到期动作 -> 行给署名者 bai4
        ev = {**ev, "key": "c2", "number": 229,
              "body": "[bai4] /blocked bai0", "signer": "bai4"}
        cases.append((clerk_mod.reconcile(ev, [], NOW_I, set()), [], "bai4", "ask"))
        # handoff 无说明 -> 行给署名者 bai4
        ev = {**ev, "key": "c3", "body": "[bai4] /handoff @bai5"}
        # 现算成员（main）：bai5 须有戳入集，否则 reconcile_handoff 先 noop
        cases.append((clerk_mod.reconcile(ev, [], NOW_I, set(),
                                      {"bai4": {}, "bai5": {}}),
                      [], "bai4", "ask"))
        # PR 缺机读行且执行人未知：main 已改在 PR 上真发提示评论
        # （MachineLineWindowTest 覆盖），不再建 pool check 行。
        # 跨仓引用 lint -> 行给署名者 bai4
        ev = {"key": "c4", "type": "comment", "repo": "muse-ops",
              "number": 52, "body": "[bai4] 见 muse-pings PR #21",
              "signer": "bai4", "is_pr": False, "thread_body": "",
              "author_association": "OWNER", "author_login": "by940528-sudo"}
        acts = [a for a in clerk_mod.reconcile(ev, [], NOW_I, set())
                if a["kind"] == "needs-human"]
        cases.append((acts, [], "bai4", "ask"))
        for actions, rows, owner, kind in cases:
            nh = [a for a in actions if a["kind"] == "needs-human"]
            self.assertEqual(len(nh), 1, actions)
            self.assertEqual(nh[0]["writes"], 1)
            self.assertEqual(nh[0]["row"]["owner"], owner)
            self.assertEqual(nh[0]["row"]["kind"], kind)
            res, ft, w = self._deliver(nh, rows)
            self.assertEqual(len(res["written"]), 1, res)
            self.assertEqual(res["failed"], [])
            new = [r for r in res["rows"] if r["id"] == res["written"][0]][0]
            self.assertEqual(new["owner"], owner)
            self.assertIn("note=", new["meta"])  # draft 真落 meta.note
            # 同因重放：同 (kind,src) 未 done 行在板，不重建
            res2 = w.apply(nh, res["rows"], {}, NOW_I)
            self.assertEqual(res2["written"], [])
            self.assertEqual(res2["skipped_dup"], [nh[0]["row"]["src"]])
            self.assertEqual(len(ft.puts), 1)

    def test_needs_human_without_payload_fails_loudly(self):
        res, ft, _w = self._deliver(
            [{"kind": "needs-human", "text": "只打日志", "writes": 0,
              "draft": "草稿"}])
        self.assertEqual(res["written"], [])
        self.assertEqual(len(res["failed"]), 1)
        self.assertIn("no-row-payload", str(res["failed_detail"]))

    def test_dry_run_flag_overrides_live_zero_writes(self):
        import shutil
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            board = os.path.join(tmp, "board")
            shutil.copytree(os.path.join(FIX, "board-h"), board)
            # 归档集读 archive 孤儿分支（ops#658 fail-closed）
            def git(*args):
                subprocess.run(["git", "-C", tmp] + list(args),
                               check=True, capture_output=True)
            git("init", "-q", "-b", "main")
            git("config", "user.email", "t@t")
            git("config", "user.name", "t")
            git("add", "board")
            git("commit", "-qm", "board")
            git("checkout", "-q", "--orphan", "archive")
            git("rm", "-q", "-rf", "board")
            os.makedirs(os.path.join(tmp, "board-archive"))
            open(os.path.join(tmp, "board-archive", ".gitkeep"),
                 "w").close()
            git("add", "board-archive")
            git("commit", "-qm", "archive")
            git("checkout", "-q", "main")
            git("remote", "add", "origin", tmp)
            git("fetch", "-q", "origin",
                "+refs/heads/archive:refs/remotes/origin/archive")
            before = digest_tree(board)
            env = {**os.environ, "CLERK_MODE": "live",
                   "CLERK_LIVE_ENABLE": "1"}
            r = subprocess.run(
                [sys.executable, "-m", "reconciler", "--dry-run", "--mode", "live",
                 "--now", NOW, "--event-name", "issue_comment",
                 "--event-file", os.path.join(FIX, "ask-221.json"),
                 "--board-dir", board],
                capture_output=True, text=True, timeout=60, env=env, cwd=ROOT)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("模式 dry-run", r.stdout)
            self.assertIn("实际写入 0 项", r.stdout)
            self.assertEqual(before, digest_tree(board))
            self.assertFalse(os.path.exists(os.path.join(tmp, "board-shadow")))
            self.assertFalse(os.path.exists(os.path.join(tmp, "clerk-drafts")))

    def test_degradations_counted_and_disclosed(self):
        import gh
        from reconciler import apply as iolive
        import gh
        # enrich：单项失败保留已取正文，降级计数可见
        def api(method, repo, path):
            if path == "issues/1":
                return 200, {"body": "正文一"}
            return 500, {}
        gs = gh.GhSource(api=api)
        payload = {"action": "closed",
                   "pull_request": {"merged": True,
                                    "body": "Closes #1 Closes #2"}}
        out = gs.enrich_payload(payload, "pull_request", "o/r")
        self.assertEqual(out["issue_bodies"], {"1": "正文一"})
        self.assertEqual(len(gs.degraded), 1)
        self.assertIn("#2", gs.degraded[0])
        # 戳源坏：返回空 + 降级说明，不与没人静默混同
        stamps, degraded = clerk_mod.load_stamps_branch("/nonexistent-ops94")
        self.assertEqual(stamps, {})
        self.assertEqual(len(degraded), 1)
        # （熔断计数源 recent_clerk_commits 已随 main 删熔断移除，
        # 其降级披露随之退役，不再断言。）
        # gh.xrepo 非 list + truncated：逐项进 degraded，planner 出声
        def xapi(method, repo, path):
            if "state=open" in path:
                return 200, {"not": "a list"}
            return 200, [{"number": i} for i in range(gh.PER_PAGE)]
        snap = gh.XRepoSource(api=xapi).build_snapshot(
            repos=("muse-ops",), now=NOW_I)
        self.assertEqual(len(snap["muse-ops"]["degraded"]), 2)
        ev = {"key": "schedule", "type": "schedule", "repo": "muse-pings",
              "number": None, "xrepo": snap}
        actions = clerk_mod.reconcile(ev, [], NOW_I, set(), {})
        disclosed = [a for a in actions if "降级披露" in a["text"]]
        self.assertEqual(len(disclosed), 2)

    def test_ask_draft_row_id_is_real_landed_id(self):
        from reconciler import apply as iolive
        ev = {"key": "c9", "type": "comment", "repo": "muse-pings",
              "number": 221, "comment_id": 9201,
              "body": "[bai4] /ask @bai3 请确认", "signer": "bai4",
              "is_pr": False, "thread_body": "",
              "author_association": "OWNER", "author_login": "by940528-sudo"}
        # 现算成员（main）：bai3 须有戳入集，否则 reconcile_ask 先 noop
        actions = clerk_mod.reconcile(ev, [self._row(id=421)], NOW_I, set(),
                                 {"bai3": {}, "bai4": {}})
        ft = self._transport(collide={"board/422.tsv"})
        res = iolive.ActionApplier(store.Store(ft), board_branch="main").apply(
            actions, [self._row(id=421)], {}, NOW_I)
        self.assertEqual(res["written"], [423])  # 撞 id 顺延到实号
        landed = [c for path, c in ft.puts if path == "board/423.tsv"][0]
        self.assertNotIn("{row_id}", landed)
        import teamlib
        note = teamlib.parse_meta(
            [r for r in res["rows"] if r["id"] == 423][0]["meta"])["note"]
        self.assertIn("已建行 #423", note)


class MachineLineWindowTest(unittest.TestCase):
    """机读行首部窗口解析（容忍引用行开头、字段分两行；板行 4113
    改首部至首个标题、计窗 15 行、空行/状态块不占窗）＋实在解析
    不出时在 PR 上真发提示评论（不再只留草稿）。"""

    def test_parse_quote_first_line(self):
        # #39/#45 形态：首行是引用行，机读字段在第二行
        body = ("> 交件待审｜板行 #701\n"
                "代次：2｜执行人：bai5｜审查者：bai3｜验收人：bai0\n\n正文。")
        ml = clerk_mod.parse_machine_line(body)
        self.assertTrue(ml["valid"])
        self.assertEqual(ml["author"], "bai5")
        self.assertEqual(ml["reviewer"], "bai3")
        self.assertEqual(ml["gen"], "2")

    def test_parse_fields_split_two_lines(self):
        # #46 形态：首行只有代次与执行人，审查者在第二行
        body = "代次：2｜执行人：bai5\n审查者：bai3｜验收人：bai0\n\n正文。"
        ml = clerk_mod.parse_machine_line(body)
        self.assertTrue(ml["valid"])
        self.assertEqual(ml["author"], "bai5")
        self.assertEqual(ml["reviewer"], "bai3")

    def test_parse_beyond_window_not_picked_up(self):
        # 窗口（首部计窗 15 行）之外的字段不认，防正文后文随口
        # 提及误取；首个标题之后同样不认（板行 4113）。
        body = "\n".join(["正文一行。"] * 16
                         + ["代次：2｜执行人：bai5｜审查者：bai3"])
        ml = clerk_mod.parse_machine_line(body)
        self.assertFalse(ml["valid"])
        self.assertIsNone(ml["reviewer"])
        body2 = ("## 背景\n"
                 "Agent: bai5\n审查者：pool\n代次：板行 4113 gen=2\n")
        ml2 = clerk_mod.parse_machine_line(body2, ["bai5"])
        self.assertFalse(ml2["valid"])
        self.assertIsNone(ml2["reviewer"])

    def test_parse_window_blank_and_block_lines_not_counted(self):
        # 板行 4113（bai10 必改 2 形态）：状态块+14 空行后接模板
        # 三行仍判有效——空行与状态块不占窗；状态块+出处行把
        # 审查者挤出旧 5 行窗的形态同样有效。
        body = ("> 板况：bai5 doing ｜ 板行 4113\n"
                + "\n" * 14
                + "Agent: bai5\n审查者：pool\n"
                "代次：板行 4113 gen=2（owner=bai5）\n")
        ml = clerk_mod.parse_machine_line(body, ["bai5"])
        self.assertTrue(ml["valid"])
        self.assertEqual((ml["author"], ml["reviewer"], ml["gen"]),
                         ("bai5", "pool", "2"))
        body2 = ("> 板况：bai5 doing ｜ 板行 4113\n\n"
                 "出处：板行 4103 裁定\n\n关联：板行 4124\n\n"
                 "Agent: bai5\n审查者：pool\n"
                 "代次：板行 4113 gen=2（owner=bai5）\n\n"
                 "## 背景\n审查者：bai1\n")
        ml2 = clerk_mod.parse_machine_line(body2, ["bai5", "bai1"])
        self.assertTrue(ml2["valid"])
        self.assertEqual(ml2["reviewer"], "pool")

    def test_parse_template_pool_placeholder_ops533(self):
        # 板行 4114（4102 裁定，by940528-sudo/muse-ops#533 实证）：
        # 模板形态 Agent 行＋「审查者：pool，池中认领…」须判有效——
        # 字段捕获止于中文标点、作者以 Agent 行为准、pool 为池审占位。
        body = ("> 板况：pool ready ｜ 板行 3801\n\n"
                "Agent: bai3\n\n"
                "状态：待一审（审查者：pool，池中认领、不指定人）\n"
                "任务：板行 3798\n")
        ml = clerk_mod.parse_machine_line(body, ["bai3"])
        self.assertTrue(ml["valid"])
        self.assertEqual(ml["author"], "bai3")
        self.assertEqual(ml["reviewer"], "pool")
        # ops 模板首部原样：代次行 gen= 写法亦认
        body2 = ("Agent: bai11\n审查者：pool\n"
                 "代次：板行 4114 gen=2（owner=bai11）\n")
        ml2 = clerk_mod.parse_machine_line(body2, ["bai11"])
        self.assertTrue(ml2["valid"])
        self.assertEqual((ml2["author"], ml2["gen"]), ("bai11", "2"))
        # pool 占位不放宽自审：审查者写本人代号仍无效
        ml3 = clerk_mod.parse_machine_line(
            "Agent: bai3\n审查者：bai3\n", ["bai3"])
        self.assertFalse(ml3["valid"])
        # 非成员审查者仍无效（捕获止于标点不等于放行任意词）
        ml4 = clerk_mod.parse_machine_line(
            "Agent: bai3\n审查者：不存在的人，池审\n", ["bai3"])
        self.assertFalse(ml4["valid"])

    def test_no_machine_line_posts_real_comment(self):
        # 完全无机读行：计划出真评论动作（带 comment 载荷），经
        # iolive 真投递到 PR 线程；重放同动作不重复发（幂等标记）。
        from reconciler import apply as iolive
        ev = {"key": "pr-999:opened", "type": "pr-opened",
              "repo": "muse-pings", "number": 999,
              "body": "只有正文，无机读行。", "title": "无机读行 PR",
              "action": "opened", "head": ""}
        actions = clerk_mod.reconcile(ev, [], NOW_I, set())
        comments = [a for a in actions if a.get("comment")]
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["comment"]["number"], 999)
        self.assertIn("审查者：pool",
                      comments[0]["comment"]["body"])

        class FakeTransport:
            def __init__(self):
                self.comments = []
                self.puts = []

            def put_contents(self, repo, path, content, message, sha=None, branch=None):
                self.puts.append(path)
                return 201, {}

            def list_comments(self, repo, number):
                return 200, list(self.comments)

            def post_comment(self, repo, number, body):
                self.comments.append({"body": body})
                return 201, {}

        ft = FakeTransport()
        w = iolive.ActionApplier(store.Store(ft), board_branch="main")
        res = w.apply(actions, [], {}, NOW_I)
        self.assertEqual(res["commented"], [999])
        self.assertEqual(len(ft.comments), 1)
        self.assertIn("正文开头缺有效的机读行", ft.comments[0]["body"])
        self.assertIn("<!-- clerk:machine-line-999 -->",
                      ft.comments[0]["body"])
        res2 = w.apply(actions, [], {}, NOW_I)
        self.assertEqual(res2["comment_skipped"], ["machine-line-999"])
        self.assertEqual(len(ft.comments), 1)



class OpsIssueCoverageTest(unittest.TestCase):
    """ops#84 B：muse-ops 开放 Issue 无板行检出——仅 T0 后新建、
    检出即落行（2h 宽限已删，by940528-sudo/muse-ops#526 板行
    3780）、总单/档案豁免、任一状态（含归档）ref 行算覆盖、
    幂等、真行出现/关单后 check 行自销（照搬 origin 模式）。"""
    T0 = clerk_mod.OPS_ISSUE_COVERAGE_T0

    def _iso(self, epoch):
        from datetime import datetime, timezone
        return datetime.fromtimestamp(
            epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _ev(self, issues, archived_refs=None, archived_srcs=None,
            closed_issues=None, degraded=None,
            archived_real_refs=None):
        data = {"open_prs": [], "merged_prs": [],
                "open_issues": issues,
                "closed_issues": closed_issues or [],
                "issue_bodies": {}, "issue_states": {}}
        if degraded:
            data["degraded"] = degraded
        ev = {"type": "schedule", "repo": "muse-pings", "number": None,
              "key": "schedule", "archived_refs": archived_refs or [],
              "archived_srcs": archived_srcs or [],
              "xrepo": {"muse-ops": data}}
        if archived_real_refs is not None:
            ev["archived_real_refs"] = archived_real_refs
        return ev

    def _issue(self, n, title="普通单", created=None):
        return {"number": n, "title": title,
                "created_at": self._iso(
                    self.T0 + 60 if created is None else created)}

    def _check_row(self, n, rid=900, state="ready"):
        return {"id": rid, "ref": f"ops#{n}", "state": state,
                "kind": "check", "src": f"ops-issue-norow-{n}",
                "owner": "pool"}

    def test_builds_check_pool_row_immediately(self):
        # 判据：新单无行检查行即时出现（建单 1 分钟后检出即落，
        # 无 2h 宽限）
        ev = self._ev([self._issue(500)])
        actions = clerk_mod.reconcile_ops_issue_coverage(
            ev, [], self.T0 + 120)
        self.assertEqual(len(actions), 1)
        row = actions[0]["row"]
        self.assertEqual((row["owner"], row["state"], row["ref"],
                          row["kind"], row["src"]),
                         ("pool", "ready", "ops#500", "check",
                          "ops-issue-norow-500"))
        # 幂等：check 行本身即覆盖，第二轮零动作（不自销：真行
        # 未出现、单未关）
        self.assertEqual(clerk_mod.reconcile_ops_issue_coverage(
            ev, [self._check_row(500)], self.T0 + 180), [])

    def test_pre_t0_exempt_and_no_created(self):
        now = self.T0 + 3 * 3600
        cases = [
            self._issue(502, created=self.T0 - 3600),       # T0 前存量
            self._issue(503, title="[总单] 某计划"),          # 总单豁免
            self._issue(504, title="某档案单"),              # 档案豁免
            {"number": 505, "title": "无时刻", "created_at": ""},
        ]
        self.assertEqual(clerk_mod.reconcile_ops_issue_coverage(
            self._ev(cases), [], now), [])
        # 旧宽限窗内（建单未满 2h）照样即时落行
        actions = clerk_mod.reconcile_ops_issue_coverage(
            self._ev([self._issue(501, created=self.T0 + 2 * 3600)]),
            [], now)
        self.assertEqual([a["kind"] for a in actions], ["check-row"])

    def test_covered_by_done_or_archived_row(self):
        now = self.T0 + 3 * 3600
        ev = self._ev([self._issue(506), self._issue(507)],
                      archived_refs=["ops#507"])
        rows = [{"id": 1, "ref": "ops#506", "state": "done",
                 "kind": "work", "src": ""}]
        self.assertEqual(
            clerk_mod.reconcile_ops_issue_coverage(ev, rows, now), [])

    def test_self_cancel_when_real_row_appears(self):
        # 判据：真行落下后检查行自动 done
        now = self.T0 + 3 * 3600
        ev = self._ev([self._issue(510)])
        rows = [self._check_row(510),
                {"id": 901, "ref": "ops#510", "state": "doing",
                 "kind": "work", "src": "", "owner": "bai1"}]
        actions = clerk_mod.reconcile_ops_issue_coverage(ev, rows, now)
        self.assertEqual([(a["kind"], a["done"]) for a in actions],
                         [("row-done", 900)])
        # 真行已 done 归档（archived_refs 在册）同样自销
        ev2 = self._ev([self._issue(511)],
                       archived_refs=["ops#511"])
        actions = clerk_mod.reconcile_ops_issue_coverage(
            ev2, [self._check_row(511)], now)
        self.assertEqual([(a["kind"], a["done"]) for a in actions],
                         [("row-done", 900)])

    def test_check_rows_do_not_trigger_self_cancel(self):
        # PR #195 审查 F2：check 行不是真行——双生 norow 不互销、
        # 异机制 check（origin/b-proposal）同 ref 不使 norow 自销，
        # 否则单仍无真行而盲区被归档双查钉死。
        now = self.T0 + 3 * 3600
        ev = self._ev([self._issue(517)])
        twin = [self._check_row(517, rid=900),
                self._check_row(517, rid=901)]
        self.assertEqual(
            clerk_mod.reconcile_ops_issue_coverage(ev, twin, now), [])
        for src in ("origin-check:muse-ops#517", "b-proposal-517"):
            rows = [self._check_row(517),
                    {"id": 902, "ref": "ops#517", "state": "ready",
                     "kind": "check", "src": src, "owner": "pool"}]
            self.assertEqual(
                clerk_mod.reconcile_ops_issue_coverage(ev, rows, now), [],
                src)
        # 归档侧同口径：归档 ref 只有 check 行（archived_real_refs
        # 空集，live 按 kind 现算）不自销；夹具缺该字段时退
        # archived_srcs 对照，check 类 src 在册同样不自销。
        ev2 = self._ev([self._issue(518)],
                       archived_refs=["ops#518"],
                       archived_real_refs=[])
        self.assertEqual(clerk_mod.reconcile_ops_issue_coverage(
            ev2, [self._check_row(518)], now), [])
        ev3 = self._ev([self._issue(519)],
                       archived_refs=["ops#519"],
                       archived_srcs=["origin-check:muse-ops#519"])
        self.assertEqual(clerk_mod.reconcile_ops_issue_coverage(
            ev3, [self._check_row(519)], now), [])
        # 归档确有非 check 真行（kind 现算集在册）仍自销，
        # 即使同单 check src 也已归档不误挡。
        ev4 = self._ev([self._issue(520)],
                       archived_refs=["ops#520"],
                       archived_srcs=["ops-issue-norow-520"],
                       archived_real_refs=["ops#520"])
        actions = clerk_mod.reconcile_ops_issue_coverage(
            ev4, [self._check_row(520)], now)
        self.assertEqual([(a["kind"], a["done"]) for a in actions],
                         [("row-done", 900)])

    def test_self_cancel_on_close_not_on_degraded_absence(self):
        now = self.T0 + 3 * 3600
        rows = [self._check_row(512)]
        # 单已关闭（不在开放快照、快照完整）-> 自销
        actions = clerk_mod.reconcile_ops_issue_coverage(
            self._ev([]), rows, now)
        self.assertEqual([(a["kind"], a["done"]) for a in actions],
                         [("row-done", 900)])
        # 降级/截断快照缺席不证明已关闭 -> 不误销
        actions = clerk_mod.reconcile_ops_issue_coverage(
            self._ev([], degraded=["open_issues 截断"]), rows, now)
        self.assertEqual(actions, [])
        # closed_issues 正证据在降级快照下仍自销
        actions = clerk_mod.reconcile_ops_issue_coverage(
            self._ev([], closed_issues=[{"number": 512}],
                     degraded=["open_issues 截断"]), rows, now)
        self.assertEqual([(a["kind"], a["done"]) for a in actions],
                         [("row-done", 900)])

    def test_self_cancel_exempt_title_and_claimed_kept(self):
        now = self.T0 + 3 * 3600
        # 标题改总单豁免 -> 自销
        actions = clerk_mod.reconcile_ops_issue_coverage(
            self._ev([self._issue(513, title="[总单] 改名")]),
            [self._check_row(513)], now)
        self.assertEqual([(a["kind"], a["done"]) for a in actions],
                         [("row-done", 900)])
        # 已认领（doing）check 行不自动销，留认领者收口
        rows = [self._check_row(514, state="doing"),
                {"id": 902, "ref": "ops#514", "state": "ready",
                 "kind": "work", "src": "", "owner": "pool"}]
        self.assertEqual(clerk_mod.reconcile_ops_issue_coverage(
            self._ev([self._issue(514)]), rows, now), [])
        # src/ref 对不上判不准，不动
        bad = dict(self._check_row(515), ref="ops#999")
        self.assertEqual(clerk_mod.reconcile_ops_issue_coverage(
            self._ev([]), [bad], now), [])

    def test_done_check_row_not_revived(self):
        # 认领者销行后 src 归档在册：仍无真行也不复活（照 origin）
        now = self.T0 + 3 * 3600
        ev = self._ev([self._issue(516)],
                      archived_srcs=["ops-issue-norow-516"])
        self.assertEqual(
            clerk_mod.reconcile_ops_issue_coverage(ev, [], now), [])

    def test_snapshot_open_issues_all_repos_with_created_at(self):
        # main 的 M11 已把 open_issues 扩到全仓（状态块维护消费 body）；
        # ops#84 B 只读 muse-ops 并靠 created_at 判 T0，两口径并存。
        import gh
        def api(method, repo, path):
            if "issues?state=open" in path:
                return 200, [
                    {"number": 15, "title": "PR", "body": "",
                     "pull_request": {"url": "u"}},
                    {"number": 71, "title": "普通单", "body": "",
                     "created_at": "2026-12-11T10:00:00Z",
                     "updated_at": "2026-12-11T11:00:00Z"}]
            return 200, []
        snap = gh.XRepoSource(api=api).build_snapshot(
            repos=("muse-ops", "muse-exp"), now=NOW_I)
        # updated_at 一并入快照（ops#499 久未更新检测，零新增请求）
        want = [{"number": 71, "title": "普通单", "body": "",
                 "merged_at": "", "base_ref": "",
                 "created_at": "2026-12-11T10:00:00Z",
                 "updated_at": "2026-12-11T11:00:00Z"}]
        self.assertEqual(snap["muse-ops"]["open_issues"], want)
        self.assertEqual(snap["muse-exp"]["open_issues"], want)


class OpsCloseExtrasTest(unittest.TestCase):
    """gh.xrepo 证据面补齐（ops#305）：显式关联/合同点名 PR 补
    base_ref、开放单评论分页取全、超上限按读取失败。旧文员
    关键词自动关单/催办已删，关单只走 close_when/B 级提议。"""
    NOW = 1797000000

    def _iso(self, epoch):
        from datetime import datetime, timezone
        return datetime.fromtimestamp(
            epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_snapshot_extras_comments_base_and_merged_at(self):
        import gh

        def api(method, repo, path):
            if repo.endswith("muse-pings"):
                if "issues?state=open" in path:
                    return 200, []
                if "issues?state=closed" in path:
                    return 200, [
                        {"number": 59, "title": "[bai1] 施工",
                         "body": "Closes by940528-sudo/muse-ops#700",
                         "pull_request": {
                             "merged_at": "2026-12-11T09:00:00Z"}}]
                if path == "pulls/59":
                    return 200, {"base": {"ref": "main"}}
                return 404, {}
            if repo.endswith("muse-ops"):
                if "issues?state=open" in path:
                    return 200, [{"number": 700, "title": "候选单",
                                  "body": "正文",
                                  "created_at": "2026-12-11T08:00:00Z"}]
                if "issues?state=closed" in path:
                    return 200, []
                if path.startswith("issues/700/comments"):
                    return 200, [{"body": "[bai2] 可关",
                                  "created_at": "2026-12-11T10:00:00Z",
                                  "html_url": "https://example/cc"}]
                return 404, {}
            return 404, {}

        snap = gh.XRepoSource(api=api).build_snapshot(
            repos=("muse-ops", "muse-pings"), now=self.NOW)
        pr = snap["muse-pings"]["merged_prs"][0]
        self.assertEqual(pr["merged_at"], "2026-12-11T09:00:00Z")
        self.assertEqual(pr["base_ref"], "main")
        comments = snap["muse-ops"]["issue_comments"]["700"]
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0]["html_url"], "https://example/cc")

    def test_contract_named_pr_base_enriched(self):
        # ops#305：单机读头 close_when 点名的 PR 补 base_ref
        # （pr_merged 按 base_ref 判落地）；正文顺带提及不补。
        import gh

        def api(method, repo, path):
            if repo.endswith("muse-trpg"):
                if "issues?state=open" in path:
                    return 200, []
                if "issues?state=closed" in path:
                    return 200, [
                        {"number": 77, "title": "[bai7] 施工", "body": "",
                         "created_at": self._iso(self.NOW - 10800),
                         "pull_request": {
                             "merged_at": self._iso(self.NOW - 7200)}}]
                if path == "pulls/77":
                    return 200, {"base": {"ref": "main"}}
                return 404, {}
            if repo.endswith("muse-ops"):
                if "issues?state=open" in path:
                    return 200, [
                        {"number": 701, "title": "候选单",
                         "body": "```yaml wo\nclose_when: "
                         "[pr_merged(by940528-sudo/muse-trpg#77)]\n```",
                         "created_at": self._iso(self.NOW - 86400)}]
                if "issues?state=closed" in path:
                    return 200, []
                if path.startswith("issues/701/comments"):
                    return 200, [{"body": "[bai1] 交件回帖：证据在此",
                                  "created_at": self._iso(self.NOW - 3600),
                                  "html_url": "https://example/c7"}]
                return 404, {}
            return 404, {}

        snap = gh.XRepoSource(api=api).build_snapshot(
            repos=("muse-ops", "muse-trpg"), now=self.NOW)
        pr = snap["muse-trpg"]["merged_prs"][0]
        self.assertEqual(pr["base_ref"], "main")

    def _comments_api(self, issue_no, page_map):
        """给 _snapshot_for_comments 用的假 api 工厂：page_map 为
        {页码: 评论列表}，未列出的页返回空表。"""
        def api(method, repo, path):
            if repo.endswith("muse-pings"):
                if "issues?state=open" in path:
                    return 200, []
                if "issues?state=closed" in path:
                    return 200, [
                        {"number": 88, "title": "[bai1] 施工",
                         "body": f"Closes by940528-sudo/muse-ops#{issue_no}",
                         "pull_request": {
                             "merged_at": "2026-12-11T09:00:00Z"}}]
                if path == "pulls/88":
                    return 200, {"base": {"ref": "main"}}
                return 404, {}
            if repo.endswith("muse-ops"):
                if "issues?state=open" in path:
                    return 200, [{"number": issue_no, "title": "候选单",
                                  "body": "正文",
                                  "created_at": "2026-12-11T08:00:00Z"}]
                if "issues?state=closed" in path:
                    return 200, []
                if path.startswith(f"issues/{issue_no}/comments"):
                    for page, items in page_map.items():
                        if path.endswith(f"page={page}"):
                            return 200, items
                    return 200, []
                return 404, {}
            return 404, {}
        return api

    def test_comments_paginated_beyond_first_page(self):
        # 评论超 100 条必须分页取全，最旧第一页之外的最新
        # 评论（B 级反馈/斜杠命令都在尾部）要读得到。
        import gh
        filler = [{"body": f"旧评论 {i}",
                   "created_at": "2026-12-11T08:00:00Z",
                   "html_url": f"https://example/old{i}"}
                  for i in range(100)]
        tail = [{"body": "[bai1] 交件回帖：证据在此",
                 "created_at": "2026-12-11T10:00:00Z",
                 "html_url": "https://example/mid"},
                {"body": "[bai2] 最新一条",
                 "created_at": "2026-12-11T11:00:00Z",
                 "html_url": "https://example/last"}]
        api = self._comments_api(702, {1: filler, 2: tail})
        snap = gh.XRepoSource(api=api).build_snapshot(
            repos=("muse-ops", "muse-pings"), now=self.NOW)
        comments = snap["muse-ops"]["issue_comments"]["702"]
        self.assertEqual(len(comments), 102)
        self.assertEqual(comments[-1]["html_url"],
                         "https://example/last")

    def test_comments_over_cap_unreadable(self):
        # 评论页数超上限：按读取失败处理（记 None＋degraded
        # 披露），planner 本轮跳过该单，不拿截断证据面判读。
        import gh
        full_page = [{"body": "评论", "created_at": "2026-12-11T08:00:00Z",
                      "html_url": "https://example/x"}] * 100
        api = self._comments_api(703, {p: full_page
                                       for p in range(1, 30)})
        snap = gh.XRepoSource(api=api).build_snapshot(
            repos=("muse-ops", "muse-pings"), now=self.NOW)
        self.assertIsNone(snap["muse-ops"]["issue_comments"]["703"])
        self.assertTrue(any("评论" in d
                            for d in snap["muse-ops"]["degraded"]))


class CommentEscalationTest(unittest.TestCase):
    """评论请裁/需落行捕手：未覆盖建 check 行给署名者；已有覆盖行、
    裁决帖、否定句、T0 前存量、未授权评论不触发；src 幂等。"""
    NOW = clerk_mod.COMMENT_ESCALATION_T0 + 3600

    def _iso(self, epoch):
        from datetime import datetime, timezone
        return datetime.fromtimestamp(
            epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _ev(self, comments, **kw):
        repos = {"muse-ops": {
            "open_issues": [{"number": 143, "title": "单",
                             "body": "", "created_at": ""}],
            "issue_comments": {"143": comments}}}
        return {"type": "schedule", "repo": "muse-pings", "number": None,
                "key": "schedule", "archived_ids": kw.get("archived_ids", []),
                "archived_srcs": kw.get("archived_srcs", []),
                "xrepo": repos}

    def _comment(self, body, cid=7646446043, ago=600):
        return {"id": cid, "body": body,
                "created_at": self._iso(self.NOW - ago),
                "html_url": f"https://example/c{cid}"}

    def _row(self, rid=953, title="行", src=""):
        return {"id": rid, "owner": "bai2", "state": "done",
                "blocked_by": [], "ref": "ops#143", "kind": "work",
                "src": src, "title": title, "meta": ""}

    BAD = ("[bai2] 核查完成 ｜ 板行 953\n"
           "- 需落行事项（评论不承载义务，请父轮／值日同动作落行）："
           "③疑似项请 bai0 或值日裁。")

    def test_uncovered_escalation_builds_check_row_for_signer(self):
        # 头引自己的工作行 953 不算覆盖
        ev = self._ev([self._comment(self.BAD)])
        actions = clerk_mod.reconcile_ops_comment_escalation(
            ev, [self._row()], self.NOW)
        self.assertEqual(len(actions), 1)
        row = actions[0]["row"]
        self.assertEqual((row["owner"], row["kind"], row["ref"]),
                         ("bai2", "check", "ops#143"))
        self.assertEqual(row["src"],
                         "comment-escalation:ops#143:7646446043")
        self.assertIn("落 decide 行进池", row["title"])
        self.assertIn("bai0 专属", row["title"])

    def test_covered_by_row_citing_comment_id(self):
        ev = self._ev([self._comment(self.BAD)])
        rows = [self._row(970, "改装（结论见 comment 7646446043）")]
        self.assertEqual(clerk_mod.reconcile_ops_comment_escalation(
            ev, rows, self.NOW), [])

    def test_covered_by_landed_row_statement(self):
        body = "[bai2] 请裁事项已落行：板行 971 给值日 bai5。"
        ev = self._ev([self._comment(body)])
        rows = [self._row(971, "请值日裁疑似三项")]
        self.assertEqual(clerk_mod.reconcile_ops_comment_escalation(
            ev, rows, self.NOW), [])

    def test_closure_repost_variants_do_not_retrigger(self):
        # by940528-sudo/muse-ops#382 板行 2123-2127/2200：收口/已派回帖复述未决事项或
        # 规则原文，被捕手再次补落行（递归）。已落行声明的实际
        # 措辞（已落板行/新落板行/已派：板行/对应行号为）算覆盖；
        # 描述性枚举「请裁或/请裁、/请裁事项/请裁默认」不触发。
        cases = (
            ("[bai4] 新增「有卡点、请裁或需用户本人处理的事，"
             "通过 Git 立行给 bai0」", 1951),
            ("[bai8] 已改「卡点、请裁、需用户本人处理的事」；"
             "已同动作落板行 2004（owner=bai0）", 2004),
            ("已派：板行 1990 补落 decide 行进池"
             "（评论 7667254316 请裁事项）— bai3", 1990),
            ("[bai3] 未决请裁在未改项：请 bai0 裁定落点。"
             "新落板行 **2020**：owner=bai0", 2020),
            ("[bai5] 「日常请裁默认走值日」残留已落板行 1974 给 bai0；"
             "对应行号为板行 1974", 1974),
            ("已派：板行 2126 补落行核办"
             "（评论 7667821524 请裁是否已被板行 2020 覆盖）", 2126),
        )
        for i, (body, rid) in enumerate(cases):
            ev = self._ev([self._comment(body, cid=30 + i)])
            self.assertEqual(clerk_mod.reconcile_ops_comment_escalation(
                ev, [self._row(rid)], self.NOW), [], body)
        # 负控：描述性剥除不吞同行真请裁；声明的行号不在板不算覆盖
        genuine = "[bai2] 有卡点、请裁或需处理的事，另有一事需落行请 bai0 裁。"
        ev = self._ev([self._comment(genuine, cid=40)])
        self.assertEqual(len(clerk_mod.reconcile_ops_comment_escalation(
            ev, [self._row()], self.NOW)), 1)
        unknown = "[bai2] 请裁事项已落板行 9999 给 bai0。"
        ev = self._ev([self._comment(unknown, cid=41)])
        self.assertEqual(len(clerk_mod.reconcile_ops_comment_escalation(
            ev, [self._row()], self.NOW)), 1)
        # 负控（审查打回 PR #111 评论 7672118241）：否定/未完成
        # 形态即使行号在板也不算覆盖，真请裁仍建行——未落板行、
        # 请落板行（无完成前缀）与板行覆盖不了（否定后接）。
        for j, body in enumerate((
                "[bai2] 此事请裁，尚未落板行 971。",
                "[bai2] 请落板行 971 处理此事，请裁。",
                "[bai2] 板行 971 覆盖不了此事，请裁。")):
            ev = self._ev([self._comment(body, cid=42 + j)])
            self.assertEqual(len(clerk_mod.reconcile_ops_comment_escalation(
                ev, [self._row(971)], self.NOW)), 1, body)
        # 负控（复审打回评论 7672840396＋轮次耗尽裁决 7672941953
        # 冻结范围）：复合否定前导与已覆盖否定后接，行号在板仍建行。
        for j, body in enumerate((
                "[bai2] 板行 971 已覆盖不了此事，请裁。",
                "[bai2] 此事并非已落板行 971，请裁。",
                "[bai2] 没有对应行号为板行 971，请裁。",
                "[bai2] 不是已派：板行 971，请裁。",
                "[bai2] 尚未已派：板行 971，请裁。")):
            ev = self._ev([self._comment(body, cid=45 + j)])
            self.assertEqual(len(clerk_mod.reconcile_ops_comment_escalation(
                ev, [self._row(971)], self.NOW)), 1, body)

    def test_ruling_post_and_quoted_text_do_not_trigger(self):
        ruling = "[bai5] 值日裁疑似三项：已裁，处置行另落。"
        quoted = "> 需落行事项请父轮落行\n[bai2] 上为引用原文，分析见正文。"
        ev = self._ev([self._comment(ruling, cid=1),
                       self._comment(quoted, cid=2)])
        self.assertEqual(clerk_mod.reconcile_ops_comment_escalation(
            ev, [self._row()], self.NOW), [])

    def test_pre_t0_and_idempotent_and_unsigned_pool(self):
        old = self._comment(self.BAD, cid=3, ago=7200)
        ev = self._ev([old])
        self.assertEqual(clerk_mod.reconcile_ops_comment_escalation(
            ev, [self._row()], self.NOW), [])
        unsigned = self._comment("需落行事项：请值日裁。", cid=4)
        ev = self._ev([unsigned])
        actions = clerk_mod.reconcile_ops_comment_escalation(
            ev, [self._row()], self.NOW)
        self.assertEqual(actions[0]["row"]["owner"], "pool")
        ev2 = self._ev([unsigned], archived_srcs=[
            "comment-escalation:ops#143:4"])
        self.assertEqual(clerk_mod.reconcile_ops_comment_escalation(
            ev2, [self._row()], self.NOW), [])

    def test_comment_event_path(self):
        ev = {"type": "comment", "repo": "muse-pings", "number": 230,
              "body": "[bai3] 需落行事项：请 bai0 或值日裁。",
              "comment_id": 9208, "key": "comment-9208",
              "author_association": "OWNER",
              "author_login": "by940528-sudo"}
        actions = clerk_mod.reconcile_comment_escalation(
            ev, [self._row()], {"bai3": {}})
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["row"]["owner"], "bai3")
        ev["body"] = "[bai3] 普通进展，无待办。"
        self.assertEqual(clerk_mod.reconcile_comment_escalation(
            ev, [self._row()], {"bai3": {}}), [])

    def test_comment_event_requires_authorization(self):
        # 本仓为 public：外部账号冒充 [bai2] 署名不得建行；
        # 事件路与斜杠命令同过 author_association 授权门。
        for assoc in ("NONE", "FIRST_TIME_CONTRIBUTOR"):
            ev = {"type": "comment", "repo": "muse-pings", "number": 50,
                  "body": "[bai2] 需落行事项：请值日裁。",
                  "comment_id": 9209, "key": "comment-9209",
                  "author_association": assoc,
                  "author_login": "external-user"}
            actions = clerk_mod.reconcile_comment_escalation(
                ev, [self._row()], {"bai2": {}})
            self.assertEqual([a["kind"] for a in actions], ["noop"], assoc)
            self.assertEqual(sum(a.get("writes", 0) for a in actions), 0)
            inner = clerk_mod._reconcile_inner(
                ev, [self._row()], self.NOW, set(), {"bai2": {}})
            self.assertEqual(sum(a.get("writes", 0) for a in inner), 0, assoc)
        ev["author_association"] = "OWNER"
        ev["author_login"] = "by940528-sudo"
        actions = clerk_mod.reconcile_comment_escalation(
            ev, [self._row()], {"bai2": {}})
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["row"]["owner"], "bai2")
        # 扫描路快照带 author_association 时同门
        c = self._comment("[bai2] 需落行事项：请值日裁。", cid=9210)
        c["author_association"] = "NONE"
        c["author_login"] = "external-user"
        self.assertEqual(clerk_mod.reconcile_ops_comment_escalation(
            self._ev([c]), [self._row()], self.NOW), [])

    def test_multiline_ruling_post_does_not_trigger(self):
        # 裁决按整帖判：标题行裁决标记覆盖后续逐项行
        ruling = "[bai5] 值日裁定如下：\n请裁事项维持原判。"
        ev = self._ev([self._comment(ruling, cid=11)])
        self.assertEqual(clerk_mod.reconcile_ops_comment_escalation(
            ev, [self._row()], self.NOW), [])
        # 同帖另起的新请裁（强形态）不被裁决段吞掉
        ruling_new = ruling + "\n另有一事需落行：请值日裁。"
        ev = self._ev([self._comment(ruling_new, cid=12)])
        actions = clerk_mod.reconcile_ops_comment_escalation(
            ev, [self._row()], self.NOW, {"bai5": {}})
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["row"]["owner"], "bai5")

    def test_negated_escalation_does_not_trigger(self):
        for i, body in enumerate((
                "[bai2] 本件无需落行、无需请裁。",
                "[bai2] 本件不需落行，也不必请裁。",
                "[bai2] 本件不用请值日裁。")):
            ev = self._ev([self._comment(body, cid=20 + i)])
            self.assertEqual(clerk_mod.reconcile_ops_comment_escalation(
                ev, [self._row()], self.NOW), [], body)

    def test_ops486_false_positive_chain_no_new_rows(self):
        # by940528-sudo/muse-ops#509 回归夹具：ops#486 真实误报链
        # 评论 7731335266→7731423079→7731437799（板行
        # 3476/3477/3478）。首帖「无停件请裁项」是否定结论；核销帖
        # 引用条件句「落decide行进池请裁」与「请裁条件未触发」；
        # 收口帖引用「无停件请裁项」。三帖捕手零新行。
        chain = (
            "[bai7] 板行 3437 实施证据\n## 能力缺口\n"
            "无。GET/POST/PUT/PATCH 四方法 gh.py 均具备，"
            "无停件请裁项。\nAgent: bai7",
            "[bai7] 板行 3476 补落行核查：捕手误报，无 decide 行可落。\n"
            "已读评论 7731335266 全文。其为板行 3437 实施证据帖，"
            "末节「能力缺口」原文：「无。GET/POST/PUT/PATCH 四方法 "
            "gh.py 均具备，无停件请裁项。」\n"
            "对照板行 3437 条件句：「若某helper有gh.py不具备的"
            "能力,停该件逐条回帖举证并落decide行进池请裁」——评论"
            "明确回答无能力缺失、无停件请裁项，即请裁条件未触发，"
            "无待裁事项。故不落空 decide 行；捕手系命中「请裁」"
            "字面触发误报。\n本行 3476 证据齐后 done 收口。\n"
            "Agent: bai7",
            "[bai7] 收口：板行 3476 已 done。依据见上一帖评论 "
            "7731423079：评论 7731335266 明确「无停件请裁项」，"
            "捕手误报，无 decide 行可落。\nAgent: bai7",
        )
        catcher = self._row(3476, "[补落行] ops#486 评论 7731335266",
                            src="comment-escalation:ops#486:7731335266")
        catcher["owner"] = "bai7"
        for i, body in enumerate(chain):
            ev = self._ev([self._comment(body, cid=7731335266 + i)])
            self.assertEqual(clerk_mod.reconcile_ops_comment_escalation(
                ev, [catcher], self.NOW), [], body)
        # 正例不误杀：新事项、无对应行的正常请裁仍落行，且新行
        # 自带点名推进义务段（ops#509 自动行模板）。
        genuine = "[bai2] 新事项：两方案冲突，请裁定走哪条。"
        ev = self._ev([self._comment(genuine, cid=60)])
        actions = clerk_mod.reconcile_ops_comment_escalation(
            ev, [self._row()], self.NOW)
        self.assertEqual(len(actions), 1)
        self.assertIn("【点名推进义务】", actions[0]["row"]["title"])
        self.assertIn("先落指名行给该成员", actions[0]["row"]["title"])
        # 引用条件句不吞同帖引号外真请裁；「无对应行需落行」是
        # 真请求不被否定支吞。
        for j, body in enumerate((
                "[bai7] 引用条件句「落decide行进池请裁」，但本件另有"
                "新事需落行请 bai5 裁。",
                "[bai2] 无对应板行，需落行处理此事。",
                # 无逗号形态的动词性真请求不被否定支吞
                # （pings#174 一审打回第 2 条）
                "[bai2] 无对应板行请裁定走哪条。",
                "[bai2] 没有对应行请裁定走哪条。",
                "[bai2] 未见覆盖行请裁定走哪条。",
                "[bai2] 不存在对应板行请裁定走哪条。")):
            ev = self._ev([self._comment(body, cid=61 + j)])
            self.assertEqual(len(clerk_mod.reconcile_ops_comment_escalation(
                ev, [self._row()], self.NOW)), 1, body)
        # 名词性否定结论仍不触发
        for k, body in enumerate((
                "[bai2] 无停件请裁项。",
                "[bai2] 无待裁事项。",
                "[bai2] 没有请裁事项。",
                "[bai2] 未见待裁事宜。")):
            ev = self._ev([self._comment(body, cid=80 + k)])
            self.assertEqual(clerk_mod.reconcile_ops_comment_escalation(
                ev, [self._row()], self.NOW), [], body)

    def test_catcher_row_closure_post_structural_no_retrigger(self):
        # 结构性防自触发（ops#509）：本人就自己名下捕手行的核销/
        # 收口帖，残留裸「请裁」回指不生成新行；同帖另起强形态
        # 新请裁照常建行；他人引用同一捕手行不算核销帖。
        catcher = self._row(3476, "[补落行] ops#486 评论 1",
                            src="comment-escalation:ops#486:1")
        catcher["owner"] = "bai7"
        closure = ("[bai7] 板行 3476 核销收口：原帖请裁字面系回指，"
                   "事项本身无待办。")
        ev = self._ev([self._comment(closure, cid=70)])
        self.assertEqual(clerk_mod.reconcile_ops_comment_escalation(
            ev, [catcher], self.NOW), [])
        reopened = closure + "另有一新事需落行请 bai5 裁。"
        ev = self._ev([self._comment(reopened, cid=71)])
        self.assertEqual(len(clerk_mod.reconcile_ops_comment_escalation(
            ev, [catcher], self.NOW)), 1)
        # 同帖另起裸请裁定（另/新事项语境）不被核销判定吞掉
        # （pings#174 一审打回第 3 条）
        bare = ("[bai7] 板行 3476 核销：条件未触发。"
                "另有一新事项请裁定走哪条。")
        ev = self._ev([self._comment(bare, cid=73)])
        self.assertEqual(len(clerk_mod.reconcile_ops_comment_escalation(
            ev, [catcher], self.NOW)), 1)
        bare2 = ("[bai7] 板行 3476 核销收口。"
                 "请裁定另一新事项走哪条。")
        ev = self._ev([self._comment(bare2, cid=74)])
        self.assertEqual(len(clerk_mod.reconcile_ops_comment_escalation(
            ev, [catcher], self.NOW)), 1)
        other = closure.replace("[bai7]", "[bai2]")
        ev = self._ev([self._comment(other, cid=72)])
        self.assertEqual(len(clerk_mod.reconcile_ops_comment_escalation(
            ev, [catcher], self.NOW)), 1)

    def test_comment_event_archived_coverage(self):
        # 事件路与扫描路同口径：明写已落行且行已归档、src 已归档，
        # 均不重复建行
        base = {"type": "comment", "repo": "muse-pings", "number": 50,
                "comment_id": 9211, "key": "comment-9211",
                "author_association": "OWNER",
                "author_login": "by940528-sudo"}
        ev = {**base, "body": "[bai2] 请裁事项已落行：板行 971 给值日。",
              "archived_ids": [971], "archived_srcs": []}
        actions = clerk_mod.reconcile_comment_escalation(
            ev, [self._row()], {"bai2": {}})
        self.assertEqual([a["kind"] for a in actions], ["noop"])
        ev = {**base, "body": "[bai2] 需落行事项：请值日裁。",
              "archived_ids": [],
              "archived_srcs": ["comment-escalation:pings#50:9211"]}
        actions = clerk_mod.reconcile_comment_escalation(
            ev, [self._row()], {"bai2": {}})
        self.assertEqual(sum(a.get("writes", 0) for a in actions), 0)



class SlashScanTest(unittest.TestCase):
    """ops#209：斜杠命令轮询扫描（schedule 轮扫 muse-pings 近期评论
    执行 /blocked、/handoff、/ask、/round；/verdict 不在此重复）。"""

    def _row(self, **kw):
        r = {"id": 2, "owner": "bai5", "state": "doing", "blocked_by": [],
             "lease_until": NOW_I + 3600, "gen": 3, "ref": "pings#59",
             "title": "施工", "updated": NOW_I, "kind": "work", "src": "",
             "due": "", "holder": "", "meta": ""}
        r.update(kw)
        return r

    def _comment(self, cid, body, age_sec=600, assoc="OWNER"):
        from datetime import datetime, timezone
        ts = datetime.fromtimestamp(NOW_I - age_sec,
                                    timezone.utc).strftime(
                                        "%Y-%m-%dT%H:%M:%SZ")
        return {"id": cid, "body": body, "created_at": ts,
                "html_url": "", "author_association": assoc,
                "author_login": "by940528-sudo"}

    def _ev(self, pr_comments=None, issue_comments=None, open_prs=None):
        return {"key": "schedule", "type": "schedule",
                "repo": "muse-pings", "number": None,
                "xrepo": {"muse-pings": {
                    "open_prs": open_prs or [], "open_issues": [],
                    "merged_prs": [], "closed_prs": [],
                    "issue_bodies": {}, "issue_states": {},
                    "issue_comments": issue_comments or {},
                    "pr_comments": pr_comments or {},
                    "pr_heads": {}, "degraded": []}}}

    def test_blocked_and_ask_from_pr_comments(self):
        ev = self._ev(pr_comments={"59": [
            self._comment(101, "[bai5] /blocked #123 ｜ 对象回帖后继续"),
            self._comment(102, "[bai5] /ask @bai3 请确认口径"),
        ]})
        stamps = {"bai3": {}, "bai5": {}}
        acts = clerk_mod.reconcile_slash_scan(ev, [self._row()], NOW_I, stamps)
        kinds = [a["kind"] for a in acts]
        self.assertEqual(kinds, ["blocked-row", "ask-row"])
        self.assertEqual(acts[0]["update"]["set"]["blocked_by"], ["#123"])
        self.assertEqual(acts[1]["row"]["src"], "comment-102")
        # 重扫幂等：blocked 已登记、ask 来源 src 已建行 -> 零动作
        rows = [self._row(blocked_by=["#123"]),
                self._row(id=9, owner="bai3", state="done", kind="ask",
                          src="comment-102", title="[问] 请确认口径")]
        acts2 = clerk_mod.reconcile_slash_scan(ev, rows, NOW_I, stamps)
        self.assertEqual(acts2, [])

    def test_handoff_from_issue_comments_and_window(self):
        ev = self._ev(issue_comments={"59": [
            self._comment(201, "[bai5] /handoff @bai3 断点在测算表"),
            self._comment(202, "[bai3] /blocked #9 ｜ 等回帖",
                          age_sec=4 * 3600),  # 窗外旧命令不重放
        ]})
        acts = clerk_mod.reconcile_slash_scan(
            ev, [self._row()], NOW_I, {"bai3": {}, "bai5": {}})
        self.assertEqual([a["kind"] for a in acts], ["handoff-row"])
        self.assertEqual(acts[0]["update"]["set"]["owner"], "bai3")
        self.assertEqual(acts[0]["update"]["set"]["gen"], 4)

    def test_handoff_rescan_multi_row_idempotent(self):
        # 署名者同 ref 两行未 done：首扫只交 doing 行，来源评论
        # 标记随交接落进行 meta；窗内逐轮重扫不再级联交第二行。
        ev = self._ev(issue_comments={"59": [
            self._comment(201, "[bai5] /handoff @bai3 断点在测算表")]})
        stamps = {"bai3": {}, "bai5": {}}
        rows = [self._row(), self._row(id=3, state="ready")]
        acts = clerk_mod.reconcile_slash_scan(ev, rows, NOW_I, stamps)
        self.assertEqual([a["kind"] for a in acts], ["handoff-row"])
        self.assertEqual(acts[0]["update"]["id"], 2)
        meta = acts[0]["update"]["set"]["meta"]
        self.assertIn("handoff_src=c201", meta)
        applied = [self._row(owner="bai3", gen=4, meta=meta),
                   self._row(id=3, state="ready")]
        for _ in range(3):
            self.assertEqual(
                clerk_mod.reconcile_slash_scan(ev, applied, NOW_I, stamps),
                [])
        # 交接行 done 后标记仍在，重扫同样短路
        applied[0]["state"] = "done"
        self.assertEqual(
            clerk_mod.reconcile_slash_scan(ev, applied, NOW_I, stamps), [])

    def test_needs_human_rescan_after_done_idempotent(self):
        # /blocked 缺到期动作、/handoff 缺说明：needs-human 的
        # src 带来源评论 id，建出的行 done 后窗内重扫不重建。
        ev = self._ev(issue_comments={"59": [
            self._comment(211, "[bai5] /blocked #123"),
            self._comment(212, "[bai5] /handoff @bai3"),
        ]})
        stamps = {"bai3": {}, "bai5": {}}
        acts = clerk_mod.reconcile_slash_scan(ev, [self._row()], NOW_I, stamps)
        self.assertEqual([a["kind"] for a in acts],
                         ["needs-human", "needs-human"])
        srcs = [a["row"]["src"] for a in acts]
        self.assertEqual(srcs, [
            "needs-human:blocked-no-action:pings#59:bai5:c211",
            "needs-human:handoff-no-note:pings#59:bai5:c212"])
        rows = [self._row()] + [
            self._row(id=10 + i, owner="bai5", state="done",
                      kind="ask", src=s)
            for i, s in enumerate(srcs)]
        self.assertEqual(
            clerk_mod.reconcile_slash_scan(ev, rows, NOW_I, stamps), [])

    def test_verdict_and_unauthorized_not_executed(self):
        ev = self._ev(pr_comments={"59": [
            self._comment(301, "[bai3] /verdict changes@abc1234 ｜ 理由"),
            self._comment(302, "[bai5] /blocked #1 ｜ 等",
                          assoc="NONE"),
        ]})
        acts = clerk_mod.reconcile_slash_scan(
            ev, [self._row()], NOW_I, {"bai3": {}, "bai5": {}})
        self.assertEqual(acts, [])

    def test_round_from_pr_comments(self):
        row = self._row(owner="bai3", kind="review", title="[审] PR")
        ev = self._ev(
            open_prs=[{"number": 59,
                       "body": "代次：1｜执行人：bai5｜审查者：bai3｜验收人：bai0",
                       "title": "PR"}],
            pr_comments={"59": [
                self._comment(401, "[bai5] /round 异议往返 ｜ 口径分歧")]})
        acts = clerk_mod.reconcile_slash_scan(
            ev, [row], NOW_I, {"bai3": {}, "bai5": {}})
        self.assertIn("rounds-count", [a["kind"] for a in acts])

class CiRedReminderTest(unittest.TestCase):
    """CI 存量行收尾（CI 下架 by940528-sudo/muse-ops#473/#489，
    板行 3256）：CI 红义务已消灭，存量 clerk-ci 活行不等回绿/
    PR 关闭一律自动销；手工行、已 done 行、他仓行不碰。"""

    SHA = "b1a330066915e80bf82d209397528a52c9653191"

    def _data(self, info=None, closed=()):
        return {"open_prs": [{
                    "number": 347, "title": "[bai2] 服务结算",
                    "body": "状态：交池审｜审查者：pool"}],
                "closed_prs": [{"number": n, "merged_at": ""}
                               for n in closed],
                "pr_checks": {"347": info} if info else {}}

    def _row(self, **kw):
        r = {"id": 9, "owner": "bai2", "state": "ready",
             "blocked_by": [], "lease_until": 0, "gen": 1,
             "ref": "trpg#347", "title": "[返工] CI", "updated": NOW_I,
             "kind": "work", "src": "clerk-ci-muse-trpg-347-b1a3300",
             "due": 0, "holder": "", "meta": ""}
        r.update(kw)
        return r

    def _plan(self, info=None, rows=(), closed=()):
        return clerk_mod.reconcile_xrepo_ci_rows(
            "muse-trpg", self._data(info, closed), list(rows), NOW_I)

    def test_stock_row_done_regardless_ci_state(self):
        # 红/pending/事实缺失任一形态：存量行都销，不等回绿
        infos = [
            {"sha": self.SHA, "ts": "", "mergeable_state": "unstable",
             "checks": [{"name": "lint", "status": "completed",
                         "conclusion": "failure"}],
             "checks_error": ""},
            {"sha": self.SHA, "ts": "", "mergeable_state": "blocked",
             "checks": None, "checks_error": "403"},
            None,
        ]
        for info in infos:
            self.assertEqual(self._plan(info), [], info)
            acts = self._plan(info, [self._row(state="doing")])
            self.assertEqual([a.get("done") for a in acts], [9], info)
            self.assertIn("CI 已下架", acts[0]["text"])

    def test_manual_done_and_other_repo_rows_kept(self):
        manual = self._row(src="", title="[返工] PR #347 CI 未过")
        self.assertEqual(self._plan(None, [manual]), [])
        self.assertEqual(
            self._plan(None, [self._row(state="done")]), [])
        other = self._row(src="clerk-ci-muse-ops-347-b1a3300")
        self.assertEqual(self._plan(None, [other]), [])

    def test_snapshot_checks_carry_run_order_fields(self):
        # 快照须带 id/started_at/completed_at，同名多跑才判得了
        # 先后（板行 2063）；缺字段时 planner 只能优先级兜底。
        import gh
        def api(method, repo, path):
            if "issues?state=open" in path:
                return 200, [{"number": 400, "title": "[bai6] 某件",
                              "body": "B",
                              "pull_request": {"url": "u"}}]
            if "issues?state=closed" in path:
                return 200, []
            if path.startswith("issues/400/comments"):
                return 200, []
            if path == "pulls/400":
                return 200, {"head": {"sha": "abc1234deadbeef"},
                             "mergeable_state": "clean"}
            if path == "commits/abc1234deadbeef":
                return 200, {"commit": {"committer": {
                    "date": "2026-12-12T00:30:00Z"}}}
            if path == "commits/abc1234deadbeef/check-runs":
                return 200, {"check_runs": [{
                    "id": 77, "name": "lint", "status": "completed",
                    "conclusion": "cancelled",
                    "started_at": "2026-12-13T01:00:00Z",
                    "completed_at": "2026-12-13T01:01:00Z"}]}
            return 404, {}
        snap = gh.XRepoSource(api=api).build_snapshot(
            repos=("muse-trpg",), now=NOW_I)
        checks = snap["muse-trpg"]["pr_checks"]["400"]["checks"]
        self.assertEqual(checks, [{
            "name": "lint", "status": "completed",
            "conclusion": "cancelled", "id": 77,
            "started_at": "2026-12-13T01:00:00Z",
            "completed_at": "2026-12-13T01:01:00Z"}])


if __name__ == "__main__":
    unittest.main(verbosity=2)


