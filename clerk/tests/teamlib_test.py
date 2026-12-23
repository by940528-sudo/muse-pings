#!/usr/bin/env python3
"""teamlib 共享库单测（ops #27 外部评审第五节）：ref 统一、板行新列
向后兼容、meta 编解码、戳统一形状、load 口径、kind 归一、审查判定正本。
用法：python3 clerk/tests/teamlib_test.py [-v]"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import teamlib  # noqa: E402
from rules import policy  # noqa: E402 阈值单点（ops#661）

NOW = 1796837700


def stamp(epoch, used=None, reset=None):
    d = {"epoch": epoch, "used_pct": used, "reset_at": reset,
         "quota_rem": None, "team_ver": None, "brief_ver": None,
         "round_gap": None,
         "board_read": None, "shell": None, "brief_ver_verified": None,
         "quota": None, "doorbell_ver": None, "raw": {}}
    return d


class T1Test(unittest.TestCase):
    def test_t1_one_hour(self):
        # 白 2026-12-10 亲示：戳龄 1 小时过期（配合 45m/15m 自适应周期）
        self.assertEqual(policy.T1_SEC, 60 * 60)
        self.assertTrue(teamlib.stamp_fresh({"bai5": stamp(NOW - 3599)}, "bai5", NOW))
        self.assertFalse(teamlib.stamp_fresh({"bai5": stamp(NOW - 3601)}, "bai5", NOW))


class RefTest(unittest.TestCase):
    def test_make_ref(self):
        self.assertEqual(teamlib.make_ref("muse-ops", 27), "ops#27")
        self.assertEqual(teamlib.make_ref("muse-trpg", 101), "trpg#101")
        self.assertEqual(teamlib.make_ref("muse-pings", 3), "pings#3")
        self.assertEqual(teamlib.make_ref("ops", 27), "ops#27")
        self.assertEqual(teamlib.make_ref("muse-exp", 15), "exp#15")
        self.assertEqual(teamlib.make_ref("muse-btc", 3), "btc#3")
        self.assertEqual(teamlib.make_ref("exp", 15), "exp#15")
        self.assertEqual(teamlib.make_ref("muse-math", 7), "math#7")
        self.assertEqual(teamlib.make_ref("math", 7), "math#7")

    def test_parse_ref_legacy_normalized(self):
        self.assertEqual(teamlib.parse_ref("pr-101"), ("trpg", 101))
        self.assertEqual(teamlib.parse_ref("issue-89"), ("trpg", 89))
        self.assertEqual(teamlib.parse_ref("muse-pings-pr-204"), ("pings", 204))
        self.assertEqual(teamlib.parse_ref("ops-issue-27"), ("ops", 27))
        self.assertEqual(teamlib.parse_ref("muse-trpg-pr-101"), ("trpg", 101))
        self.assertEqual(teamlib.parse_ref("pings#3"), ("pings", 3))
        self.assertEqual(teamlib.parse_ref("exp#15"), ("exp", 15))
        self.assertEqual(teamlib.parse_ref("btc#3"), ("btc", 3))
        self.assertEqual(teamlib.parse_ref("muse-exp-pr-15"), ("exp", 15))
        self.assertEqual(teamlib.parse_ref("math#7"), ("math", 7))
        self.assertEqual(teamlib.parse_ref("muse-math-pr-7"), ("math", 7))
        self.assertIsNone(teamlib.parse_ref("随便写写"))
        self.assertIsNone(teamlib.parse_ref(""))

    def test_parse_ref_full_repo_name(self):
        # ops#286 裁定四锚点：全名 ref 曾认不出致 gh_unknown
        self.assertEqual(teamlib.parse_ref("muse-btc#2"), ("btc", 2))
        self.assertEqual(teamlib.parse_ref("muse-btc#5"), ("btc", 5))
        self.assertEqual(teamlib.parse_ref("muse-ops#286"), ("ops", 286))
        self.assertEqual(teamlib.parse_ref(
            "by940528-sudo/muse-btc#2"), ("btc", 2))
        self.assertEqual(teamlib.normalize_ref("muse-btc#2"), "btc#2")
        for name, short, _b in teamlib.REPO_REGISTRY:
            if "." in name:
                # 全名带点号仓 ref 只用短名，不改 _CANON_RE，
                # 全名形态认不出是已知口径（现注册表无此形态，
                # 分支留作同类防线）。
                self.assertIsNone(teamlib.parse_ref(f"{name}#1"))
                self.assertEqual(teamlib.parse_ref(f"{short}#1"),
                                 (short, 1))
                continue
            self.assertEqual(teamlib.parse_ref(f"{name}#1"), (short, 1))
        # 注册表外不猜
        self.assertIsNone(teamlib.parse_ref("unknown-repo#1"))
        self.assertIsNone(teamlib.parse_ref("other/muse-btc#2"))
        self.assertEqual(teamlib.normalize_ref("unknown-repo#1"),
                         "unknown-repo#1")

    def test_parse_ref_github_url(self):
        # 板行 4908 裁定（ops#286 comment 7866182277）：完整 URL
        # issues/pull 两形态认读归一；owner 不符/仓未注册不认。
        self.assertEqual(teamlib.parse_ref(
            "https://github.com/by940528-sudo/muse-ops/issues/677"),
            ("ops", 677))
        self.assertEqual(teamlib.parse_ref(
            "https://github.com/by940528-sudo/muse-pings/pull/209"),
            ("pings", 209))
        self.assertEqual(teamlib.normalize_ref(
            "https://github.com/by940528-sudo/muse-ops/issues/679"),
            "ops#679")
        for name, short, _b in teamlib.REPO_REGISTRY:
            self.assertEqual(teamlib.parse_ref(
                f"https://github.com/by940528-sudo/{name}/issues/1"),
                (short, 1))
        self.assertIsNone(teamlib.parse_ref(
            "https://github.com/other/muse-ops/issues/677"))
        self.assertIsNone(teamlib.parse_ref(
            "https://github.com/by940528-sudo/unknown-repo/issues/1"))
        self.assertIsNone(teamlib.parse_ref(
            "https://github.com/by940528-sudo/muse-ops/commit/677"))
        self.assertIsNone(teamlib.parse_ref(
            "http://github.com/by940528-sudo/muse-ops/issues/677"))

    def test_stuck_query_refs_url_rows(self):
        # 存量板行 4883/4889 形态夹具：stuck 逐 ref 查询面认得出
        # ops#677/ops#679，不再报 ref 读不到。
        rows = [
            {"id": 4883, "owner": "bai7", "state": "doing",
             "ref": "https://github.com/by940528-sudo/muse-ops/issues/677",
             "kind": "work", "src": "", "meta": ""},
            {"id": 4889, "owner": "pool", "state": "ready",
             "ref": "https://github.com/by940528-sudo/muse-ops/issues/679",
             "kind": "work", "src": "", "meta": ""},
        ]
        self.assertEqual(teamlib.stuck_gh_query_refs(rows),
                         ["ops#677", "ops#679"])
        # 经 parse_board 读入同样归一（存量 tsv 物理形态不改）
        text = (teamlib.BOARD_HDR + "\n"
                "4883\tbai7\tdoing\t\t0\t2\t"
                "https://github.com/by940528-sudo/muse-ops/issues/677"
                "\t标题\t1\twork\t\t0\t\t\t\t\t\n")
        self.assertEqual(teamlib.parse_board(text)[0]["ref"], "ops#677")

    def test_normalize_ref(self):
        self.assertEqual(teamlib.normalize_ref("muse-pings-issue-3"), "pings#3")
        self.assertEqual(teamlib.normalize_ref("trpg#9"), "trpg#9")
        self.assertEqual(teamlib.normalize_ref("自由文本"), "自由文本")


class RepoRegistryTest(unittest.TestCase):
    """仓注册表单一正本（by940528-sudo/muse-ops#271）：派生面与
    probe 矩阵不得漏仓——漏登 muse-math 曾致自动关单/催办不触发。"""

    def test_registry_covers_math_and_derivations(self):
        self.assertIn("muse-math", teamlib.REPO_NAMES)
        self.assertEqual(teamlib.REPO_BASE["muse-math"], "main")
        for name, short, _base in teamlib.REPO_REGISTRY:
            self.assertEqual(teamlib.REPO_SHORT[name], short)
            self.assertEqual(teamlib.REPO_FULL[short], name)
            self.assertEqual(teamlib.parse_ref(f"{short}#1"), (short, 1))


class BoardTest(unittest.TestCase):
    def test_legacy_row_defaults(self):
        rows = teamlib.parse_board(
            "id\towner\tstate\tblocked_by\tlease_until\tgen\tref\ttitle\tupdated\n"
            "5\tbai4\tdoing\t#9\t\t2\tissue-89\t旧行\t123\n")
        r = rows[0]
        self.assertEqual(r["ref"], "trpg#89")  # 读入即规范化
        self.assertEqual((r["kind"], r["src"], r["due"], r["holder"], r["meta"]),
                         ("", "", 0, "", ""))
        # ops#261 Phase 0 三列：旧行缺列视空
        self.assertEqual((r["branch"], r["next"], r["wo"]), ("", "", ""))
        self.assertEqual(r["blocked_by"], ["#9"])
        self.assertEqual(r["gen"], 2)

    def test_new_columns_roundtrip(self):
        text = ("id\towner\tstate\tblocked_by\tlease_until\tgen\tref\ttitle"
                "\tupdated\tkind\tsrc\tdue\tholder\tmeta"
                "\tbranch\tnext\two\n"
                "6\tbai4\tready\t\t\t1\tpings#3\t新行\t124\treview\tbai2"
                "\t1796900000\tbai4/ab12cd34\tchain=2"
                "\twork/bai4/x\t等复审\tops#261\n")
        r = teamlib.parse_board(text)[0]
        self.assertEqual(r["kind"], "review")
        self.assertEqual(r["src"], "bai2")
        self.assertEqual(r["due"], 1796900000)
        self.assertEqual(r["holder"], "bai4/ab12cd34")
        self.assertEqual((r["branch"], r["next"], r["wo"]),
                         ("work/bai4/x", "等复审", "ops#261"))
        self.assertEqual(teamlib.dump_row(r), text)

    def test_row_line_without_note_keys(self):
        # clerk 等旧构造点没带 branch/next/wo 键：序列化视空不炸，
        # 新行写全 17 列（表头与行列数一致）
        r = {"id": 7, "owner": "pool", "state": "ready", "blocked_by": [],
             "lease_until": 0, "gen": 1, "ref": "", "title": "x",
             "updated": 1, "kind": "", "src": "", "due": 0, "holder": "",
             "meta": ""}
        line = teamlib.row_line(r)
        self.assertEqual(len(line.split("\t")), 17)
        self.assertEqual(len(teamlib.BOARD_HDR.split("\t")), 17)
        self.assertTrue(line.endswith("\t\t\t"))

    def test_bad_line_collected_not_fatal(self):
        rows, bad = teamlib.parse_board_checked(
            "id\towner\tstate\tblocked_by\tlease_until\tgen\tref\ttitle\tupdated\n"
            "x\t坏行\n7\tbai1\tready\t\t\t1\tops#1\t好行\t1\n")
        self.assertEqual([r["id"] for r in rows], [7])
        self.assertEqual(len(bad), 1)

    def test_meta_codec(self):
        d = {"default": "若无异议；则行=动", "chain": "2"}
        s = teamlib.fmt_meta(d)
        self.assertEqual(teamlib.parse_meta(s), d)
        self.assertEqual(teamlib.fmt_meta({}), "")
        self.assertEqual(teamlib.parse_meta(""), {})

    def test_clean_field(self):
        self.assertEqual(teamlib.clean_field("a\tb\nc\rd"), "a b c d")


class StampTest(unittest.TestCase):
    def test_parse_stamp_unified(self):
        st = teamlib.parse_stamp(
            "1796837700\nused_pct: 54\nquota_rem: 4497\n"
            "reset_at: 2026-12-13 20:06 JST\nteam_ver: v8\nbrief_ver: 1\n"
            "round_gap: 900\n")
        self.assertEqual(st["epoch"], 1796837700)
        self.assertEqual(st["used_pct"], 54)
        self.assertEqual(st["reset_at"], 1797159960)
        self.assertEqual(st["team_ver"], "v8")
        self.assertEqual(st["raw"]["used_pct"], "54")

    def test_parse_stamp_old_and_bad(self):
        st = teamlib.parse_stamp("1796837700\n")
        self.assertIsNone(st["used_pct"])
        self.assertIsNone(teamlib.parse_stamp("not-a-stamp\n"))
        self.assertIsNone(teamlib.parse_stamp(""))


class AssignTest(unittest.TestCase):
    def test_load_counts_ready_and_doing(self):
        rows = [{"owner": "bai2", "state": "ready"},
                {"owner": "bai2", "state": "doing"},
                {"owner": "bai2", "state": "done"},
                {"owner": "bai3", "state": "ready"}]
        self.assertEqual(teamlib.load_count(rows, "bai2"), 2)


class KindAndReviewTest(unittest.TestCase):
    """ops#93：kind 非法归一为空（行不消失）；is_review_row 正本语义。"""

    def test_illegal_kind_normalized_row_kept(self):
        rows, bad = teamlib.parse_board_checked(
            teamlib.BOARD_HDR + "\n"
            "9\tbai1\tready\t\t\t1\tops#93\t[审] 标题\t1\tReview\t\t\t\t\n"
            "10\tbai1\tready\t\t\t1\tops#93\t普通行\t1\tbogus\t\t\t\t\n")
        self.assertEqual(bad, [])
        self.assertEqual([r["kind"] for r in rows], ["", ""])
        # 归一后审查判定回退标题前缀：第 9 行仍认作审查行，第 10 行不认
        self.assertTrue(teamlib.is_review_row(rows[0]))
        self.assertFalse(teamlib.is_review_row(rows[1]))

    def test_review_row_canonical_semantics(self):
        self.assertTrue(teamlib.is_review_row(
            {"kind": "review", "title": "无标记"}))
        # kind 非空只认 kind：kind=work 即使标题带 [审] 也不算审查行
        self.assertFalse(teamlib.is_review_row(
            {"kind": "work", "title": "[审] 标题"}))
        self.assertTrue(teamlib.is_review_row(
            {"kind": "", "title": "审 某 PR"}))
        # 标题中段出现标记不算（前缀表，不是包含）
        self.assertFalse(teamlib.is_review_row(
            {"kind": "", "title": "讨论 [审] 标记的普通行"}))

    def test_second_review_mark_variants(self):
        # 板行 3117：[复审] 标题二审行（板行 3100 实证）及存量变体
        # 须被 is_second_review_row 识别；合入承接/中段提及不误认。
        for title in ("[复审] pings#140 池两审第二审",
                      "[复核] PR 池两审", "[二审] PR 池两审",
                      "[复核/二审] PR", "[复核/第二审] PR",
                      "[二审·重落] PR", "[复审·补落] PR",
                      "【复审】PR", "复核 by bai7 只审当前头"):
            self.assertTrue(teamlib.is_second_review_row(
                {"kind": "review", "title": title}), title)
            # kind 为空存量行同样认（derive 独立覆盖）
            self.assertTrue(teamlib.is_second_review_row(
                {"kind": "", "title": title}), title)
            # 变体行不计一审，不挡同 ref 一审去重
            self.assertFalse(teamlib.is_first_review_row(
                {"kind": "review", "src": "", "title": title}), title)
        for title in ("[复核确认·bai10] 请确认合入",
                      "[续办复核合入] 内容复核已过",
                      "[审] PR 返工后[复审]指回原审查人",
                      "[审查] PR 首审通过落复核行",
                      "[返工] PR 按打回意见改"):
            self.assertFalse(teamlib.is_second_review_row(
                {"kind": "review", "title": title}), title)
        # kind 非 review 时标题标记不算（kind 是状态机正本）
        self.assertFalse(teamlib.is_second_review_row(
            {"kind": "work", "title": "[二审] 讨论二审标记"}))
        # [首审]/[复核] kind 空旧行认作审查行
        self.assertTrue(teamlib.is_review_row(
            {"kind": "", "title": "[首审] PR"}))
        self.assertTrue(teamlib.is_review_row(
            {"kind": "", "title": "[复核] PR"}))

    def test_second_review_mark_warning(self):
        # 板行 3117 add 守卫判据：语义在、标记未识别才提示
        w = teamlib.second_review_mark_warning(
            "review", "[审] PR 需二审不同人合入")
        self.assertIn("二审标记未识别", w)
        self.assertIsNone(teamlib.second_review_mark_warning(
            "review", "[复审] PR 池两审第二审"))
        self.assertIsNone(teamlib.second_review_mark_warning(
            "review", "[审] PR 只审当前头"))
        self.assertIsNone(teamlib.second_review_mark_warning(
            "work", "[实施] 二审标记整类修法"))

    def test_review_ref_title_mismatch(self):
        # 板行 3611：审查行 ref 与标题 PR 号不一致硬拒判据
        m = teamlib.review_ref_title_mismatch
        # 实证形态：ref ops#515、标题全称 ops#517
        err = m("review", "ops#515",
                "[复核] by940528-sudo/muse-ops#517 规范变更大件复核")
        self.assertIn("ops#515", err)
        self.assertIn("muse-ops#517", err)
        # 一致放行：全称/短名/仓名+PR/裸 PR 四写法
        self.assertIsNone(m("review", "ops#517",
                            "[复核] by940528-sudo/muse-ops#517 复核"))
        self.assertIsNone(m("review", "ops#517", "[复核] ops#517 复核"))
        self.assertIsNone(m("review", "pings#140",
                            "[审] muse-pings PR #140 需二审"))
        self.assertIsNone(m("review", "pings#140", "[审] PR #140"))
        # 不一致拒：仓名+PR、裸 PR、跨仓同号
        self.assertIsNotNone(m("review", "pings#141",
                               "[审] muse-pings PR #140"))
        self.assertIsNotNone(m("review", "ops#515", "[复核] PR #517"))
        self.assertIsNotNone(m("review", "ops#517",
                               "[复核] muse-pings#517 复核"))
        # 标题含一致引用时提及他 PR 不误伤；无引用无从比对放行
        self.assertIsNone(m("review", "ops#517",
                            "[复核] ops#517 与 pings#179 同占版号"))
        self.assertIsNone(m("review", "ops#517", "[复核] 只审当前头"))
        # kind 空但标题呈审查形态同受守卫；非审查行不拦
        self.assertIsNotNone(m("", "ops#515", "[复核] ops#517"))
        self.assertIsNone(m("work", "ops#515", "[实施] ops#517 落地"))



class RouteLinesTest(unittest.TestCase):
    """去值日 C（ops#325）：路由行只讲进池认领，无固定岗位现算。"""

    def test_routing_line_pool(self):
        lines = teamlib.route_lines()
        self.assertEqual(len(lines), 1)
        route = lines[0]
        for kw in ("decide 行进池", "非当事人认领者裁", "涉事者不可认领",
                   "--kind decide", "--parties <当事人>",
                   "bai0 专属清单与无先例首例才找 bai0",
                   "落 pool 行不指人", "丢活板池子不指人",
                   "一审制", "作者不自审", "一审通过由审查者合入",
                   "仅 muse-trpg 与 muse-btc 有 dev→main", "由用户或 bai0 触发",
                   "池审一审通过后 bai0 实装", "不直审自合", "更新游戏空间", "合入目标分支",
                   "muse-trpg 与 muse-btc 走 dev",
                   "muse-ops、muse-exp、muse-math、muse-pings 无 dev、PR 一审直合 main",
                   "sword-world-2-5 无 dev、PR 一审直合 sw25-convert-v1",
                   "origin/main"):
            self.assertIn(kw, route)
        self.assertNotIn("值日", route)

    def test_no_duty_api(self):
        for name in ("duty_members", "duty_trio", "duty_lines"):
            self.assertFalse(hasattr(teamlib, name), name)


class PresenceLineTest(unittest.TestCase):
    """ops#84 A：全员戳龄＋他人 ready/blocked 计数一行（纯呈现）。"""
    NOW = 1_800_000_000

    def row(self, owner, state="ready", blocked=None):
        return {"owner": owner, "state": state,
                "blocked_by": blocked or []}

    def test_ages_and_other_counts(self):
        stamps = {"bai0": self.NOW - 12 * 60, "bai1": self.NOW - 2 * 3600,
                  "bai5": self.NOW}
        rows = [self.row("bai1"), self.row("bai1"),
                self.row("bai3", "doing", [9]),
                self.row("bai5"),                     # 本人不计
                self.row("pool"),                     # 池不计
                self.row("bai2", "done", [9]),        # done 不计 blocked
                self.row("bai2", "ready", [9])]       # blocked 不计 ready
        line = teamlib.presence_line(rows, stamps, "bai5", self.NOW)
        self.assertIn("bai0 12m", line)
        self.assertIn("bai1 2.0h", line)
        self.assertIn("bai2 无戳", line)
        self.assertIn("bai5 0m", line)
        self.assertIn("他人 ready 2（bai1×2）", line)
        self.assertIn("blocked 2（bai2×1、bai3×1）", line)

    def test_empty_board(self):
        line = teamlib.presence_line([], {}, "bai5", self.NOW)
        self.assertIn("他人 ready 0／blocked 0", line)
        self.assertEqual(line.count("无戳"), len(teamlib.MEMBERS))


class MembersTest(unittest.TestCase):
    def test_bai7_is_member(self):
        # bai7 在静态回退名单内（边界层用）；成员判定正本是现算。
        self.assertIn("bai7", teamlib.MEMBERS)
        self.assertTrue(teamlib.valid_owner("bai7"))


class DeriveMembersTest(unittest.TestCase):
    """人员集合现算（2026-12-11 用户裁定，取代手工补名单）：名单外
    新代号带戳＋板行即自动入集，无需改任何名单。"""

    def rows(self):
        return [{"id": 1, "owner": "bai1"}, {"id": 2, "owner": "bai8"},
                {"id": 3, "owner": "pool"}, {"id": 4, "owner": "bai8"}]

    def test_newcomer_from_stamp_and_rows(self):
        m = teamlib.derive_members(self.rows(), {"bai1", "bai8"})
        self.assertIn("bai8", m)
        self.assertIn("bai1", m)
        self.assertEqual(m, sorted(set(m)))

    def test_newcomer_from_rows_only_and_stamp_only(self):
        self.assertIn("bai8", teamlib.derive_members(self.rows(), ()))
        self.assertIn("bai8", teamlib.derive_members([], {"bai8"}))

    def test_validators_accept_newcomer_with_derived_set(self):
        m = teamlib.derive_members(self.rows(), {"bai8"})
        self.assertTrue(teamlib.valid_owner("bai8", m))
        self.assertEqual(teamlib.checked_owner("bai8", m), ("bai8", False))
        # 不传现算集合时（边界回退）形状合法的新代号同样准入
        # （ops#193：形状是新人的入口，不靠静态名单）；非法形状
        # 仍判身份缺失、落回退。
        self.assertEqual(teamlib.checked_owner("bai9"), ("bai9", False))
        self.assertEqual(teamlib.checked_owner("alice"), ("pool", True))

    def test_shape_gate_for_newcomer(self):
        # ops#193：不在任何名单/戳/活板里的新代号，形状合法即过
        # valid_owner（含无上下文回退）；非法形状仍拒。
        self.assertTrue(teamlib.valid_owner("bai9"))
        self.assertTrue(teamlib.valid_owner("bai9", []))
        self.assertFalse(teamlib.valid_owner("alice"))
        self.assertFalse(teamlib.valid_owner("bai"))
        self.assertFalse(teamlib.valid_owner("bai9x"))
        self.assertFalse(teamlib.valid_owner("xbai9"))
        self.assertFalse(teamlib.valid_owner(""))

    def test_derive_members_same_derivation(self):
        d = teamlib.derive_members(self.rows(), ["bai1", "bai8"])
        self.assertIn("bai8", d)


class TwoDigitMemberTest(unittest.TestCase):
    """bai10/bai11 兼容（2026-12-13 用户指出白十一隐患）：排序按
    编号数值、中文名多字、形状准入不靠静态名单。"""

    def test_sort_numeric_not_lexicographic(self):
        names = ["bai11", "bai2", "bai10", "bai1", "pool", "bai9"]
        self.assertEqual(sorted(names, key=teamlib.member_sort_key),
                         ["bai1", "bai2", "bai9", "bai10", "bai11", "pool"])
        m = teamlib.derive_members(
            [{"owner": "bai11"}, {"owner": "bai2"}], {"bai10"})
        self.assertEqual(m, ["bai2", "bai10", "bai11"])

    def test_chinese_name_multi_char(self):
        self.assertEqual(teamlib.member_chinese_name("bai8"), "白八")
        self.assertEqual(teamlib.member_chinese_name("bai10"), "白十")
        self.assertEqual(teamlib.member_chinese_name("bai11"), "白十一")
        self.assertEqual(teamlib.member_chinese_name("bai20"), "白二十")
        self.assertEqual(teamlib.member_chinese_name("bai21"), "白二十一")
        self.assertEqual(teamlib.member_chinese_name("bai101"), "白一百零一")
        self.assertEqual(teamlib.member_chinese_name("pool"), "pool")

    def test_shape_admits_two_digit(self):
        self.assertTrue(teamlib.valid_owner("bai11"))
        self.assertEqual(teamlib.checked_owner("bai10"), ("bai10", False))


class ArchiveTest(unittest.TestCase):
    NOW = 1_800_000_000

    def row(self, rid, state="done", age=25 * 3600):
        return {"id": rid, "owner": "bai1", "state": state,
                "blocked_by": [], "updated": self.NOW - age}

    def test_candidates_all_done_immediately(self):
        # done 即归档（by940528-sudo/muse-ops#526 板行 3720）：
        # 无 24h 门——刚 done（age=0）与久 done 同为候选，非 done 不入
        rows = [self.row(1), self.row(2, age=0), self.row(3, age=3600),
                self.row(4, state="ready"), self.row(5, state="doing")]
        got = [r["id"] for r in teamlib.archive_candidates(rows)]
        self.assertEqual(got, [1, 2, 3])

    def test_candidates_no_batch_wait_or_cap(self):
        # 无攒批下限、无单批上限：1 行也出、199 行全出，
        # 不存在「等攒批/等冲刷龄/超上限留待下轮」的等待形态
        self.assertEqual(
            [r["id"] for r in teamlib.archive_candidates([self.row(1)])],
            [1])
        rows = [self.row(i, age=0) for i in range(1, 200)]
        got = [r["id"] for r in teamlib.archive_candidates(rows)]
        self.assertEqual(got, list(range(1, 200)))
        self.assertEqual(teamlib.archive_candidates([]), [])

    def test_next_id_never_reuses_archived(self):
        self.assertEqual(teamlib.next_row_id([self.row(3)], {9, 7}), 10)
        self.assertEqual(teamlib.next_row_id([], {9}), 10)
        self.assertEqual(teamlib.next_row_id([self.row(3)]), 4)

    def test_blocked_by_archived_is_resolved(self):
        by_id = {5: self.row(5), 6: self.row(6, state="ready")}
        self.assertTrue(teamlib.blocked_resolved([9], by_id, {9}))
        self.assertTrue(teamlib.blocked_resolved([5, 9], by_id, {9}))
        self.assertFalse(teamlib.blocked_resolved([6], by_id, {9}))
        self.assertFalse(teamlib.blocked_resolved([42], by_id, {9}))
        self.assertFalse(teamlib.blocked_resolved(["bai0"], by_id, {9}))
        self.assertFalse(teamlib.blocked_resolved([], by_id, {9}))

    def test_blocked_resolved_follows_superseded_chain(self):
        # ops#384 裁 A 条 4：被取代行 done 不算解，沿链判 successor
        def r(rid, state="done", meta=""):
            return {"id": rid, "state": state, "meta": meta,
                    "blocked_by": [], "updated": self.NOW}
        # A→B（doing）：指 A 未解
        by_id = {10: r(10, meta="superseded_by=700"),
                 700: r(700, state="doing")}
        self.assertFalse(teamlib.blocked_resolved([10], by_id))
        # B done 且未被取代：解
        by_id[700] = r(700)
        self.assertTrue(teamlib.blocked_resolved([10], by_id))
        # 链式 A→B→C（doing）：指 A/B 均未解；C done 才解
        by_id = {10: r(10, meta="superseded_by=700"),
                 700: r(700, meta="superseded_by=701"),
                 701: r(701, state="ready")}
        self.assertFalse(teamlib.blocked_resolved([10], by_id))
        self.assertFalse(teamlib.blocked_resolved([700], by_id))
        by_id[701] = r(701)
        self.assertTrue(teamlib.blocked_resolved([10], by_id))
        # 断链（successor 不在板未归档）未解；归档 successor 算解
        by_id = {10: r(10, meta="superseded_by=700")}
        self.assertFalse(teamlib.blocked_resolved([10], by_id))
        self.assertTrue(teamlib.blocked_resolved([10], by_id, {700}))
        # 链成环未解，不死循环
        by_id = {10: r(10, meta="superseded_by=700"),
                 700: r(700, meta="superseded_by=10")}
        self.assertFalse(teamlib.blocked_resolved([10], by_id))
        # 未终结残留被取代行同样沿链判
        by_id = {10: r(10, state="ready", meta="superseded_by=700"),
                 700: r(700)}
        self.assertTrue(teamlib.blocked_resolved([10], by_id))

    def test_unblocked_since_latest_terminal_epoch(self):
        # ops#668 板行 4716：解锁时刻＝各前置终结时刻最大值，
        # 沿 superseded 链取 successor 终结时刻，cancel 同列；
        # 无前置 0（无宽限），未解/文本门控 None（仍阻塞），
        # 只有归档号无行本体时刻不明记 0（不换静默豁免）。
        def r(rid, state="done", meta="", updated=0):
            return {"id": rid, "state": state, "meta": meta,
                    "blocked_by": [], "updated": updated}
        by_id = {10: r(10, updated=1000),
                 11: r(11, meta="superseded_by=700", updated=9000),
                 700: r(700, updated=2000),
                 12: r(12, state="ready", meta="cancelled_by=bai0",
                       updated=3000),
                 13: r(13, state="doing", updated=4000)}
        self.assertEqual(teamlib.unblocked_since([], by_id), 0)
        self.assertEqual(
            teamlib.unblocked_since([10, 11], by_id), 2000)
        self.assertEqual(
            teamlib.unblocked_since([10, 12], by_id), 3000)
        self.assertIsNone(teamlib.unblocked_since([10, 13], by_id))
        self.assertIsNone(
            teamlib.unblocked_since([10, "bai0"], by_id))
        self.assertIsNone(teamlib.unblocked_since([99], by_id))
        self.assertEqual(
            teamlib.unblocked_since([99], by_id, {99}), 0)



class CancelUnblocksTest(unittest.TestCase):
    """by940528-sudo/muse-ops#534 板行 3807：cancel 与 done 同列
    依赖解除。整类形态：正规 cancel（done+cancelled_by）、存量
    残留（cancelled_by 但 state 非 done）、取代链 successor 被
    cancel、cancel 行带 superseded_by 不追 successor、cancel 与
    未终结/文本门控混合不误解、归档/presence/blocking 同口径。"""

    def r(self, rid, state="ready", meta="", blocked_by=(), owner="pool"):
        return {"id": rid, "owner": owner, "state": state,
                "meta": meta, "blocked_by": list(blocked_by),
                "updated": NOW - 7200, "title": f"行{rid}", "ref": ""}

    def test_cancelled_predecessor_resolves(self):
        # 正规 cancel 与残留 cancel（state 未同步 done）同解
        for state in ("done", "ready", "doing"):
            by_id = {10: self.r(10, state=state,
                                meta="cancelled_by=bai0")}
            self.assertTrue(
                teamlib.blocked_resolved([10], by_id), state)
            self.assertTrue(teamlib.is_cancelled(by_id[10]))
            self.assertTrue(teamlib.dependency_terminal(by_id[10]))
        # 无 cancelled_by 的未终结行不解（不靠 state 猜）
        by_id = {10: self.r(10, state="ready")}
        self.assertFalse(teamlib.blocked_resolved([10], by_id))
        self.assertFalse(teamlib.dependency_terminal(by_id[10]))
        self.assertFalse(teamlib.dependency_terminal(None))

    def test_cancel_mixed_predecessors(self):
        by_id = {10: self.r(10, meta="cancelled_by=bai0"),
                 11: self.r(11, state="done"),
                 12: self.r(12, state="doing", owner="bai2")}
        # cancel+done 全终结才解；混未终结/文本门控/悬空不解
        self.assertTrue(teamlib.blocked_resolved([10, 11], by_id))
        self.assertFalse(teamlib.blocked_resolved([10, 12], by_id))
        self.assertFalse(teamlib.blocked_resolved([10, "bai0"], by_id))
        self.assertFalse(teamlib.blocked_resolved([10, 99], by_id))

    def test_cancel_on_superseded_chain(self):
        # successor 被 cancel（残留 state）→ 指旧号算解
        by_id = {10: self.r(10, state="done", meta="superseded_by=11"),
                 11: self.r(11, state="ready",
                            meta="cancelled_by=bai1")}
        self.assertTrue(teamlib.blocked_resolved([10], by_id))
        # 本行被 cancel 即终结，不追 successor 死活
        by_id = {10: self.r(10, state="ready",
                            meta="cancelled_by=bai0;superseded_by=11"),
                 11: self.r(11, state="doing", owner="bai2")}
        self.assertTrue(teamlib.blocked_resolved([10], by_id))

    def test_cancelled_row_archives_and_presentation(self):
        rows = [self.r(10, state="ready", meta="cancelled_by=bai0"),
                self.r(11, state="ready"),
                self.r(20, owner="bai2", blocked_by=[10]),
                self.r(21, owner="bai2", blocked_by=[11])]
        # cancelled 残留行同 done 归档，普通 ready 不归档
        self.assertEqual(
            [r["id"] for r in teamlib.archive_candidates(rows)], [10])
        # presence：cancel 前置的下游计 ready 不计 blocked
        line = teamlib.presence_line(rows, {}, "bai5", NOW)
        self.assertIn("他人 ready 1（bai2×1）", line)
        self.assertIn("blocked 1（bai2×1）", line)
        # blocking：cancel 的本人行不再卡别人
        mine = [self.r(10, state="doing", owner="bai6",
                       meta="cancelled_by=bai0"),
                self.r(20, owner="bai2", blocked_by=[10])]
        self.assertEqual(teamlib.blocking_lines(mine, "bai6", NOW), [])


class IsCheckRowTest(unittest.TestCase):
    """ops#132：kind 已声明行只认 kind，标题兜底仅限无 kind 旧行。"""

    def test_declared_kind_ignores_title_markers(self):
        # 板行 835 形态：kind=review、标题含「验收超时升级」被误判锁池
        for kind in ("review", "work", "ask"):
            for title in ("[审] PR #37「验收超时升级」",
                          "核关闭条件：ops#1", "[核] 关闭条件核查"):
                self.assertFalse(
                    teamlib.is_check_row({"kind": kind, "title": title}),
                    f"kind={kind} title={title}")

    def test_kind_check_is_check_regardless_of_title(self):
        self.assertTrue(teamlib.is_check_row(
            {"kind": "check", "title": "ops#1 验收"}))
        self.assertTrue(teamlib.is_check_row(
            {"kind": "check", "title": "标题无标记"}))

    def test_no_kind_falls_back_to_title(self):
        for title in ("[验收] ops#1 核关闭条件", "关闭条件核查 ops#1",
                      "[核] ops#1"):
            self.assertTrue(teamlib.is_check_row({"kind": "", "title": title}))
            self.assertTrue(teamlib.is_check_row({"title": title}))

    def test_no_kind_no_marker_not_check(self):
        self.assertFalse(teamlib.is_check_row(
            {"kind": "", "title": "[审] PR #1「普通标题」"}))
        self.assertFalse(teamlib.is_check_row({}))
        self.assertFalse(teamlib.is_check_row(None))


class WakeIntervalTest(unittest.TestCase):
    """用户 2026-12-24 亲令：其余 15↔45（u>√t 切慢档），
    bai0 45↔120（u>t 切慢档，线性不用 √t）；额度缺失按快档。
    NOW 处 t=0.5、√t≈0.71。"""

    RESET = "2026-12-13 14:35 JST"

    def meta(self, used):
        return {"used_pct": str(used), "reset_at": self.RESET}

    def test_non_bai0_sqrt_switch(self):
        for member in ("bai1", "bai6", "bai11", "bai99"):
            self.assertEqual(teamlib.wake_interval_min(member), 15)
        self.assertEqual(
            teamlib.wake_interval_min("bai6", self.meta(60), NOW), 15)
        self.assertEqual(
            teamlib.wake_interval_min("bai6", self.meta(90), NOW), 45)
        self.assertFalse(hasattr(teamlib, "next_interval_min"))

    def test_bai0_linear_switch(self):
        self.assertEqual(teamlib.wake_interval_min("bai0"), 45)
        # u=0.6>t=0.5 切慢档；同用量其余成员未过 √t 仍快档
        self.assertEqual(
            teamlib.wake_interval_min("bai0", self.meta(60), NOW), 120)
        self.assertEqual(
            teamlib.wake_interval_min("bai0", self.meta(50), NOW), 45)

    def test_lease_sec_by_tier(self):
        # 租约覆盖本档一轮＋15 分钟宽限：bai0 慢档 135 分钟，
        # 其余档位与 bai0 快档仍为基础租约 1 小时。
        self.assertEqual(teamlib.lease_sec("bai0", self.meta(60), NOW),
                         135 * 60)
        self.assertEqual(teamlib.lease_sec("bai0", self.meta(50), NOW),
                         3600)
        self.assertEqual(teamlib.lease_sec("bai6", self.meta(90), NOW),
                         3600)
        self.assertEqual(teamlib.lease_sec("bai6"), 3600)

    def test_old_stamp_interval_field_ignored(self):
        # 兼容已删（板行 5022）：旧戳残留间隔行不再解析/沿用，
        # 期望间隔按用量档位机算（无额度字段按快档）
        st = teamlib.parse_stamp(
            "1796837700\nused_pct: 90\nnext_interval_min: 45\n")
        self.assertNotIn("next_interval_min", st)
        self.assertNotIn("next_interval_min", st["raw"])
        self.assertEqual(st["schema_ver"], 0)  # 旧戳缺位＝0
        self.assertFalse(
            hasattr(teamlib, "stamp_expected_interval_min"))
        self.assertEqual(teamlib.wake_interval_min("bai6"), 15)
        self.assertEqual(teamlib.wake_interval_min("bai0"), 45)


class StampTtlTest(unittest.TestCase):
    """戳 TTL 随档位放宽 TTL=2×(间隔+15 分钟)：其余快/慢档
    1/2 小时，bai0 快/慢档 2/4.5 小时（用户 2026-12-24）。"""

    RESET = "2026-12-13 14:35 JST"

    def test_non_bai0_ttl_by_tier(self):
        for meta in ({"used_pct": "50", "reset_at": self.RESET},
                     {"used_pct": "unknown", "reset_at": "unknown"},
                     {}, None):
            self.assertEqual(
                teamlib.stamp_ttl_sec(meta, NOW, member="bai6"),
                policy.T1_SEC)
        slow = {"used_pct": "90", "reset_at": self.RESET}
        self.assertEqual(
            teamlib.stamp_ttl_sec(slow, NOW, member="bai6"),
            2 * policy.T1_SEC)
        self.assertEqual(
            teamlib.heartbeat_stale_sec("bai6", slow, NOW),
            2 * policy.T1_SEC)

    def test_bai0_ttl_by_tier(self):
        meta = {"used_pct": "10", "reset_at": self.RESET}
        self.assertEqual(teamlib.stamp_ttl_sec(meta, NOW, member="bai0"),
                         2 * policy.T1_SEC)
        slow = {"used_pct": "60", "reset_at": self.RESET}
        self.assertEqual(teamlib.stamp_ttl_sec(slow, NOW, member="bai0"),
                         270 * 60)
        self.assertEqual(
            teamlib.heartbeat_stale_sec("bai0", slow, NOW), 270 * 60)

class Bai0TierTest(unittest.TestCase):
    """ops#361 bai0 自动档位：claim 硬拦/点名放行、额度文案、能力位。"""

    def test_claim_pool_block_bai0_only_pool_rows(self):
        self.assertIsNotNone(teamlib.claim_pool_block("bai0", "pool"))
        self.assertIsNone(teamlib.claim_pool_block("bai0", "bai0"))
        self.assertIsNone(teamlib.claim_pool_block("bai6", "pool"))

    def test_quota_route_no_stop_text_for_bai0(self):
        meta = {"used_pct": "99", "reset_at": "2026-12-13 14:35 JST"}
        self.assertNotIn("停接池行新活",
                         teamlib.quota_route_text("bai0", meta, NOW))
        self.assertIn("停接池行新活",
                      teamlib.quota_route_text("bai6", meta, NOW))

    def test_capability_stamp_roundtrip_and_degraded(self):
        lines = teamlib.capability_lines(
            {"board_read": "text-only", "shell": "blocked",
             "brief_ver_verified": "42", "quota": "unknown",
             "bogus": "x"})
        st = teamlib.parse_stamp(
            "1796837700\n" + "\n".join(lines) + "\n")
        self.assertEqual(st["board_read"], "text-only")
        self.assertEqual(st["brief_ver_verified"], "42")
        self.assertIn("shell=blocked",
                      teamlib.capability_degraded(st))
        self.assertEqual(teamlib.capability_degraded(
            {"shell": "ok", "board_read": "full", "quota": "unknown"}),
            "")


class BlockingLinesTest(unittest.TestCase):
    """ops#261 Phase 0「你在卡别人」段（#811 型重放夹具：blocker
    静默、被卡者干等，呈现必须把等待对象与时长端到 blocker 本人
    的 next 里）。"""

    def row(self, rid, owner, state="ready", blocked_by=(), updated=NOW):
        return {"id": rid, "owner": owner, "state": state,
                "blocked_by": list(blocked_by), "updated": updated}

    def test_blocking_over_1h_marked(self):
        rows = [self.row(10, "bai6", state="doing", updated=NOW - 7200),
                self.row(20, "bai2", blocked_by=[10], updated=NOW - 7200),
                self.row(21, "pool", blocked_by=[10], updated=NOW - 1800),
                self.row(22, "bai6", blocked_by=[10], updated=NOW - 7200),
                self.row(23, "bai3", blocked_by=[99], updated=NOW - 7200)]
        lines = teamlib.blocking_lines(rows, "bai6", NOW)
        # 本人卡本人（22）与悬空门控（23）不呈现；超 1h 在前并标红
        self.assertEqual(len(lines), 2)
        self.assertIn("【超1h】", lines[0])
        self.assertIn("#10", lines[0])
        self.assertIn("#20（owner bai2", lines[0])
        self.assertIn("已等 2.0h", lines[0])
        self.assertIn("#21（owner pool", lines[1])
        self.assertNotIn("【超1h】", lines[1])

    def test_no_blocking_no_lines(self):
        rows = [self.row(10, "bai6", state="done"),
                self.row(20, "bai2", blocked_by=[10], updated=NOW - 7200),
                self.row(21, "bai2", state="done", blocked_by=[11],
                         updated=NOW - 7200),
                self.row(11, "bai6", state="doing")]
        self.assertEqual(teamlib.blocking_lines(rows, "bai6", NOW), [])

    def test_replay_811_presents_within_15min(self):
        # by940528-sudo/muse-ops#288 重放验收：被卡行 T0 落板（blocked_by 行主行），
        # 呈现无阈值——行主首个 team next 即见；快档间隔 15 分钟，
        # 最坏相位呈现时延 =15 分钟。
        t0 = NOW
        rows = [self.row(811, "bai6", state="doing", updated=t0 - 7200),
                self.row(812, "bai2", blocked_by=[811], updated=t0)]
        for dt in (60, 14 * 60, 15 * 60):
            lines = teamlib.blocking_lines(rows, "bai6", t0 + dt)
            self.assertEqual(len(lines), 1)
            self.assertIn("#811", lines[0])
            self.assertIn("#812（owner bai2", lines[0])
            self.assertNotIn("【超1h】", lines[0])
        self.assertLessEqual(teamlib.wake_interval_min('bai6'), 15)



class FetchRefspecTest(unittest.TestCase):
    """单分支克隆裸 fetch 不更新 origin/stamps（2026-12-13 bai8 实测：
    origin/stamps 冻在接入首戳 18 小时，round_gap 累计、brief_gap
    永不清除）。读 origin/<branch> 前的 fetch 一律显式 refspec。"""

    def test_fetch_args_explicit_refspec(self):
        self.assertEqual(
            teamlib.fetch_args("main", "stamps"),
            ["fetch", "-q", "origin",
             "+refs/heads/main:refs/remotes/origin/main",
             "+refs/heads/stamps:refs/remotes/origin/stamps"])
        self.assertEqual(teamlib.fetch_refspec("world"),
                         "+refs/heads/world:refs/remotes/origin/world")

    def test_no_bare_fetch_outside_teamlib(self):
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "..", "..")
        for rel in ("team", "reconciler/entry.py", "worldio.py",
                    "worldbuild.py"):
            with open(os.path.join(root, rel), encoding="utf-8") as f:
                src = f.read()
            self.assertNotIn('"fetch", "-q", "origin"', src, rel)
            self.assertNotIn("['fetch', '-q', 'origin'", src, rel)

class DispatchedTsTest(unittest.TestCase):
    """teamlib.dispatched_ts 回归（2026-12-13 aeae1c996 仓改名提交误删
    ops#309 判据段，team next 在 fmt_row 转调时 AttributeError 崩溃）。"""

    def test_with_marker(self):
        self.assertEqual(
            teamlib.dispatched_ts({"meta": "dispatched=1797157776"}),
            1797157776)

    def test_without_marker(self):
        self.assertEqual(teamlib.dispatched_ts({"meta": ""}), 0)
        self.assertEqual(teamlib.dispatched_ts({}), 0)
        self.assertEqual(teamlib.dispatched_ts(None), 0)

    def test_bad_value(self):
        self.assertEqual(
            teamlib.dispatched_ts({"meta": "dispatched=abc"}), 0)
        self.assertEqual(
            teamlib.dispatched_ts({"meta": "dispatched=-1"}), 0)


class QuotaNumbersIntShapeTest(unittest.TestCase):
    """板行 2597：心跳面解析形状（used_pct int、reset_at epoch int）
    必须与戳 raw 字符串形状等价；非法类型回 None（unknown），
    不抛 TypeError、不静默报 0。t=0.5、√t≈0.71。"""

    RESET_EPOCH = 1797140100  # 2026-12-13 14:35 JST

    def test_int_shape_equals_string_shape(self):
        self.assertEqual(
            teamlib.quota_numbers(
                {"used_pct": 50, "reset_at": self.RESET_EPOCH}, NOW),
            teamlib.quota_numbers(
                {"used_pct": "50", "reset_at": "2026-12-13 14:35 JST"},
                NOW))

    def test_int_over_line_quota_slow_tier(self):
        meta = {"used_pct": 90, "reset_at": self.RESET_EPOCH}
        qn = teamlib.quota_numbers(meta, NOW)
        self.assertGreater(qn[0], qn[2])  # √t 路由/claim 门保留
        self.assertEqual(teamlib.wake_interval_min("bai6", meta, NOW), 45)
        self.assertEqual(
            teamlib.stamp_ttl_sec(meta, NOW, member="bai6"),
            2 * policy.T1_SEC)

    def test_used_pct_zero_int_not_missing(self):
        qn = teamlib.quota_numbers(
            {"used_pct": 0, "reset_at": self.RESET_EPOCH}, NOW)
        self.assertIsNotNone(qn)
        self.assertEqual(qn[0], 0.0)

    def test_integral_float_accepted(self):
        self.assertEqual(
            teamlib.quota_numbers(
                {"used_pct": 50.0, "reset_at": float(self.RESET_EPOCH)},
                NOW),
            teamlib.quota_numbers(
                {"used_pct": 50, "reset_at": self.RESET_EPOCH}, NOW))

    def test_illegal_types_return_none_not_raise(self):
        for meta in (
                {"used_pct": True, "reset_at": self.RESET_EPOCH},
                {"used_pct": 50, "reset_at": True},
                {"used_pct": 50, "reset_at": self.RESET_EPOCH + 0.5},
                {"used_pct": "abc", "reset_at": self.RESET_EPOCH},
                {"used_pct": 50, "reset_at": ["2026-12-13"]},
                {"used_pct": 50, "reset_at": "not-a-date"},
                {"used_pct": 50, "reset_at": None},
                {"used_pct": None, "reset_at": self.RESET_EPOCH}):
            self.assertIsNone(teamlib.quota_numbers(meta, NOW), meta)


if __name__ == "__main__":
    unittest.main(verbosity=2)


