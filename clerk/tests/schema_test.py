#!/usr/bin/env python3
"""facts 事实层行为断言（ops#610 R2）：板行/meta/戳/ref 解析与
序列化形状、新鲜度同快照判定、板面只读快照读法。断言钉行为
（EXP-0011），不钉实现形状。"""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import boardio  # noqa: E402
import schema  # noqa: E402


class BoardShapeTest(unittest.TestCase):
    def test_row_roundtrip(self):
        row = {"id": 4347, "owner": "bai8", "state": "doing",
               "blocked_by": [4346], "lease_until": 123, "gen": 2,
               "ref": "ops#610", "title": "事实层", "updated": 456,
               "kind": "work", "src": "ops#608", "due": 0,
               "holder": "bai8:s1", "meta": "a=1", "branch": "b",
               "next": "", "wo": "ops#610"}
        got = schema.parse_board(schema.dump_row(row))
        self.assertEqual(got, [row])

    def test_bad_line_counted_not_fatal(self):
        rows, bad = schema.parse_board_checked(
            schema.BOARD_HDR + "\nnot-a-row\n")
        self.assertEqual(rows, [])
        self.assertEqual(bad, ["not-a-row"])

    def test_meta_roundtrip(self):
        meta = {"k": "v;v", "a": "1"}
        self.assertEqual(schema.parse_meta(schema.fmt_meta(meta)), meta)


class RefAndIdentityTest(unittest.TestCase):
    def test_ref_normalize_variants(self):
        self.assertEqual(schema.normalize_ref("Muse-Ops#610"), "ops#610")
        self.assertEqual(schema.parse_ref("pings#237"), ("pings", 237))
        self.assertIsNone(schema.parse_ref("nope"))
        # 板行 4908 裁定：完整 URL 认读归一，owner 不符不认
        self.assertEqual(schema.parse_ref(
            "https://github.com/by940528-sudo/muse-ops/issues/677"),
            ("ops", 677))
        self.assertEqual(schema.normalize_ref(
            "https://github.com/by940528-sudo/muse-pings/pull/209"),
            "pings#209")
        self.assertIsNone(schema.parse_ref(
            "https://github.com/other/muse-ops/issues/677"))

    def test_identity_order(self):
        self.assertEqual(schema.resolve_identity("[bai8] 交件"), "bai8")
        self.assertEqual(
            schema.resolve_identity("交件（板行 4347）",
                                   [{"id": 4347, "owner": "bai8"}]),
            "bai8")
        # 引用语境不作身份线索（板行 4725）：见/按…裁定
        self.assertEqual(
            schema.resolve_identity("见板行 4347",
                                   [{"id": 4347, "owner": "bai8"}]),
            "")
        self.assertEqual(schema.resolve_identity("无署名"), "")

    def test_identity_rows_live_plus_archived(self):
        # 板行 4682（pings#257 形态）：无署名 verdict 靠板行号
        # 反查，审查行 4664 已归档——并集反查得 bai3，只传
        # 活板落空；同 id 活板优先（归档迁移竞态）。
        arch = [{"id": 4664, "owner": "bai3"},
                {"id": 7, "owner": "bai1"}]
        live = [{"id": 7, "owner": "bai2"}]
        rows = schema.identity_rows(live, arch)
        self.assertEqual(
            schema.resolve_identity(
                "/verdict approve@525cdc21 ｜ 板行 4664/gen=1", rows),
            "bai3")
        self.assertEqual(
            schema.resolve_identity(
                "/verdict approve@525cdc21 ｜ 板行 4664",
                live), "")
        self.assertEqual(
            schema.resolve_identity("交件（板行 7）", rows),
            "bai2")


    def test_identity_citation_row_not_clue(self):
        # 板行 4725（pings#209 形态）：无署名 verdict 首引
        # 裁定行 4061（owner bai10）不误认 approver；同帖
        # 署名语境审查行 4064 认 bai6。引用实施/他 PR 审查
        # 行同样不认；本 PR 审查行引用认；署名候选优先于
        # 审查行引用候选；首选署名行查不到不 fall-through。
        rows = [
            {"id": 4061, "owner": "bai10", "kind": "decide",
             "ref": "ops#560"},
            {"id": 4064, "owner": "bai6", "kind": "review",
             "ref": "pings#209"},
            {"id": 4062, "owner": "bai11", "kind": "work",
             "ref": "ops#560"},
            {"id": 4664, "owner": "bai3", "kind": "review",
             "ref": "pings#257"}]
        text = ("/verdict approve@85044320 ｜ 按 "
                "by940528-sudo/muse-ops#560 板行 4061 裁定"
                "六条逐项核对通过。\n\n审查记录（bai6，"
                "板行 4064，审头 85044320）：通过。")
        self.assertEqual(
            schema.resolve_identity(text, rows, "pings#209"),
            "bai6")
        self.assertEqual(
            schema.resolve_identity(
                "/verdict approve@85044320 ｜ 按板行 4061 "
                "裁定通过", rows, "pings#209"), "")
        self.assertEqual(
            schema.resolve_identity(
                "/verdict approve@85044320 ｜ 按板行 4062 "
                "实施口径通过", rows, "pings#209"), "")
        self.assertEqual(
            schema.resolve_identity(
                "/verdict approve@85044320 ｜ 按板行 4664 "
                "审查行要求通过", rows, "pings#209"), "")
        self.assertEqual(
            schema.resolve_identity(
                "按板行 4064 审查行要求核对通过", rows,
                "pings#209"), "bai6")
        self.assertEqual(
            schema.resolve_identity(
                "板行 4064 审查行要求已核（bai3，板行 4664）",
                rows, "pings#209"), "bai3")
        self.assertEqual(
            schema.resolve_identity(
                "通过（bai6，板行 9999）另见（板行 4064）",
                rows, "pings#209"), "")
        owner, pending = schema.resolve_board_candidates(
            [[9999, True]], rows, "pings#209")
        self.assertEqual((owner, pending), ("", [9999]))
        owner, pending = schema.resolve_board_candidates(
            [[4061, False]], rows, "pings#209")
        self.assertEqual((owner, pending), ("", []))

    def test_identity_quoted_signature_not_clue(self):
        # 板行 4725 返工（bai4 一审探针）：引用行/围栏/行内
        # 代码转引他人署名板行或 Agent 行不误认 approver；
        # 正文署名照认；转引＋本人正文署名认本人。
        rows = [
            {"id": 4064, "owner": "bai6", "kind": "review",
             "ref": "pings#273"},
            {"id": 4664, "owner": "bai3", "kind": "review",
             "ref": "pings#257"}]
        quoted = [
            "> /verdict approve ｜ 板行 4664/gen=1\n"
            "/verdict approve ｜ 同意",
            "/verdict approve\n```\n板行 4664/gen=1\n```",
            "/verdict approve ｜ 示例 `板行 4664/gen=1`",
            "/verdict approve\n```\nAgent: bai3\n```",
            "> Agent: bai3\n/verdict approve",
            "`Agent: bai3`\n/verdict approve"]
        for text in quoted:
            self.assertEqual(
                schema.resolve_identity(text, rows, "pings#273"),
                "", text)
            self.assertEqual(schema.identity_clues(text), ("", None))
        self.assertEqual(
            schema.resolve_identity(
                "/verdict approve ｜ 板行 4664/gen=1",
                rows, "pings#273"), "bai3")
        self.assertEqual(
            schema.resolve_identity(
                "Agent: bai3\n/verdict approve",
                rows, "pings#273"), "bai3")
        self.assertEqual(
            schema.resolve_identity(
                "> /verdict approve ｜ 板行 4664/gen=1\n"
                "/verdict approve ｜ 板行 4064/gen=1",
                rows, "pings#273"), "bai6")


    def test_machine_token_stops_at_chinese_comma(self):
        # 机读行 token 止于中文逗号，不吞其后文字
        m = schema.MACHINE_RE["author"].search("执行人：bai4，foo")
        self.assertEqual(m.group(1), "bai4")
        m = schema.MACHINE_RE["reviewer"].search("审查者：pool，待认领")
        self.assertEqual(m.group(1), "pool")

class FreshnessTest(unittest.TestCase):
    def test_same_snapshot判定(self):
        fr = schema.freshness(1000, "world", 1100, schema.WORLD_FRESH_SEC)
        self.assertFalse(fr["stale"])
        self.assertTrue(
            schema.freshness(1000, "world", 1000 + schema.WORLD_FRESH_SEC + 1,
                            schema.WORLD_FRESH_SEC)["stale"])
        sid = schema.snapshot_id("world", 1000, "abc")
        self.assertTrue(schema.same_snapshot(sid, sid))
        self.assertFalse(schema.same_snapshot(sid, "world@1001:abc"))


class ReadBoardStateTest(unittest.TestCase):
    def test_reads_board_and_stamps_from_git(self):
        tmp = tempfile.mkdtemp()
        def git(*args):
            subprocess.run(["git", "-C", tmp] + list(args),
                           check=True, capture_output=True)
        subprocess.run(["git", "init", "-q", "-b", "main", tmp],
                       check=True, capture_output=True)
        git("config", "user.email", "t@t")
        git("config", "user.name", "t")
        os.makedirs(os.path.join(tmp, "board"))
        row = {"id": 1, "owner": "pool", "state": "ready",
               "blocked_by": [], "lease_until": 0, "gen": 1,
               "ref": "ops#610", "title": "x", "updated": 1,
               "kind": "work", "src": "", "due": 0, "holder": "",
               "meta": "", "branch": "", "next": "", "wo": ""}
        with open(os.path.join(tmp, "board", "1.tsv"), "w") as f:
            f.write(schema.dump_row(row))
        git("add", "-A")
        git("commit", "-qm", "board")
        git("checkout", "-q", "--orphan", "archive")
        git("rm", "-q", "-rf", ".")
        os.makedirs(os.path.join(tmp, "board-archive"))
        with open(os.path.join(tmp, "board-archive", "2.tsv"), "w") as f:
            f.write(schema.dump_row(dict(row, id=2, state="done")))
        git("add", "-A")
        git("commit", "-qm", "archive")
        git("checkout", "-q", "main")
        git("remote", "add", "origin", tmp)
        state = schema.read_board_state(tmp)
        self.assertEqual([r["id"] for r in state["rows"]], [1])
        self.assertEqual(state["archived_ids"], {2})
        self.assertEqual(state["bad_files"], [])
        self.assertIn("board/1.tsv", state["shas"])
        # 孤儿分支未建：写目标 main，与迁移前逐字一致
        self.assertEqual(state["board_write_branch"], "main")
        self.assertEqual(state["board_src"], "main")


class MergeBoardRowsTest(unittest.TestCase):
    """ops#685 双读合并：孤儿优先、main 兜底、gen 优先再 updated。"""

    def _row(self, rid, updated, gen=1, title="x"):
        return {"id": rid, "updated": updated, "gen": gen,
                "title": title}

    def test_newer_wins_and_union(self):
        main = [self._row(1, 10, title="main旧"),
                self._row(2, 10, title="main独有"),
                self._row(3, 30, title="main新")]
        orphan = [self._row(1, 20, title="孤儿新"),
                  self._row(3, 20, title="孤儿旧"),
                  self._row(4, 10, title="孤儿独有")]
        got = {r["id"]: r["title"]
               for r in boardio.merge_board_rows(main, orphan)}
        self.assertEqual(got, {1: "孤儿新", 2: "main独有",
                               3: "main新", 4: "孤儿独有"})

    def test_tie_prefers_orphan_then_gen(self):
        got = boardio.merge_board_rows(
            [self._row(1, 10, gen=2, title="main")],
            [self._row(1, 10, gen=2, title="孤儿")])
        self.assertEqual(got[0]["title"], "孤儿")
        got = boardio.merge_board_rows(
            [self._row(1, 10, gen=3, title="main高gen")],
            [self._row(1, 10, gen=2, title="孤儿低gen")])
        self.assertEqual(got[0]["title"], "main高gen")

    def test_gen_fence_beats_later_updated(self):
        # 第二步：旧 gen 晚写（note 类）不得覆盖新 claim
        got = boardio.merge_board_rows(
            [self._row(1, 99, gen=2, title="main旧gen晚写")],
            [self._row(1, 10, gen=3, title="孤儿新claim")])
        self.assertEqual(got[0]["title"], "孤儿新claim")
        got = boardio.merge_board_rows(
            [self._row(1, 10, gen=3, title="main新claim")],
            [self._row(1, 99, gen=2, title="孤儿旧gen晚写")])
        self.assertEqual(got[0]["title"], "main新claim")

    def test_archived_tombstone_not_resurrected(self):
        # 归档删原件后另一面旧 done/cancelled 副本不复活
        # （原行为）；重开行（gen 高于归档版）保留。
        done = dict(self._row(1, 10), state="done", meta="")
        reopened = dict(self._row(2, 30, gen=3), state="doing",
                        meta="")
        cancelled = dict(self._row(3, 10), state="ready",
                         meta="cancelled_by=bai1")
        arch = {i: dict(self._row(i, 20, gen=2), state="done",
                        meta="") for i in (1, 2, 3)}
        got = boardio.merge_board_rows(
            [done, reopened, cancelled], [], archived_ids={1, 2, 3},
            archived_rows=arch)
        self.assertEqual([r["id"] for r in got], [2])

    def test_archived_stale_ready_doing_copies_not_resurrected(self):
        # 实证形态：main 旧 ready gen1 副本、旧
        # doing 同 gen 早 updated 副本，归档版 gen2 done；
        # 孤儿面无此行。旧副本不得复活为活行。
        stale_ready = dict(self._row(5864, 100, gen=1),
                           state="ready", meta="")
        stale_doing = dict(self._row(5866, 150, gen=2),
                           state="doing", meta="")
        arch = {i: dict(self._row(i, 200, gen=2), state="done",
                        meta="") for i in (5864, 5866)}
        got = boardio.merge_board_rows(
            [stale_ready, stale_doing], [],
            archived_ids={5864, 5866}, archived_rows=arch)
        self.assertEqual(got, [])
        # 无归档版证据 fail-closed：只给 id 集也剔除，
        # 不放行复活（重开须有归档版比对证据）。
        got = boardio.merge_board_rows(
            [stale_ready], [], archived_ids={5864})
        self.assertEqual(got, [])

    def test_archived_reopened_same_gen_later_updated_kept(self):
        # 同 gen 重开（updated 晚于归档版 done 时刻、非
        # 终结态）保留；同 gen 同刻异状态墓碑赢平局剔除。
        reopened = dict(self._row(1, 30, gen=2), state="ready",
                        meta="")
        tie = dict(self._row(2, 20, gen=2), state="doing",
                   meta="")
        arch = {i: dict(self._row(i, 20, gen=2), state="done",
                        meta="") for i in (1, 2)}
        got = boardio.merge_board_rows(
            [reopened, tie], [], archived_ids={1, 2},
            archived_rows=arch)
        self.assertEqual([r["id"] for r in got], [1])

    def test_same_gen_same_updated_conflict_recorded(self):
        conflicts = []
        got = boardio.merge_board_rows(
            [self._row(1, 10, gen=2, title="main")],
            [self._row(1, 10, gen=2, title="孤儿")],
            conflicts=conflicts)
        self.assertEqual(got[0]["title"], "孤儿")
        self.assertEqual(conflicts, ["board-merge-conflict:1"])

    def test_empty_orphan_is_main(self):
        main = [self._row(1, 10)]
        self.assertEqual(boardio.merge_board_rows(main, []), main)
        self.assertEqual(boardio.merge_board_rows([], []), [])


class ReadBoardStateOrphanTest(unittest.TestCase):
    def test_orphan_branch_priority_main_fallback(self):
        tmp = tempfile.mkdtemp()
        def git(*args):
            subprocess.run(["git", "-C", tmp] + list(args),
                           check=True, capture_output=True)
        subprocess.run(["git", "init", "-q", "-b", "main", tmp],
                       check=True, capture_output=True)
        git("config", "user.email", "t@t")
        git("config", "user.name", "t")
        base = {"id": 1, "owner": "pool", "state": "ready",
                "blocked_by": [], "lease_until": 0, "gen": 1,
                "ref": "ops#685", "title": "main版", "updated": 10,
                "kind": "work", "src": "", "due": 0, "holder": "",
                "meta": "", "branch": "", "next": "", "wo": ""}
        os.makedirs(os.path.join(tmp, "board"))
        for rid, title, upd in ((1, "main版", 10), (2, "main独有", 10),
                                (4, "main旧ready副本", 10)):
            with open(os.path.join(tmp, "board", f"{rid}.tsv"),
                      "w") as f:
                f.write(schema.dump_row(
                    dict(base, id=rid, title=title, updated=upd)))
        git("add", "-A"); git("commit", "-qm", "main board")
        git("checkout", "-q", "--orphan", "board")
        git("rm", "-q", "-rf", ".")
        os.makedirs(os.path.join(tmp, "board"))
        for rid, title, upd in ((1, "孤儿新版", 20),
                                (3, "孤儿独有", 10)):
            with open(os.path.join(tmp, "board", f"{rid}.tsv"),
                      "w") as f:
                f.write(schema.dump_row(
                    dict(base, id=rid, title=title, updated=upd)))
        # 重开行 5：孤儿面 gen3 doing，归档版 gen2 done
        with open(os.path.join(tmp, "board", "5.tsv"), "w") as f:
            f.write(schema.dump_row(dict(
                base, id=5, title="重开行", updated=30, gen=3,
                state="doing")))
        git("add", "-A"); git("commit", "-qm", "orphan board")
        git("checkout", "-q", "--orphan", "archive")
        git("rm", "-q", "-rf", ".")
        os.makedirs(os.path.join(tmp, "board-archive"))
        with open(os.path.join(tmp, "board-archive", "9.tsv"),
                  "w") as f:
            f.write(schema.dump_row(dict(base, id=9, state="done")))
        # 墓碑回归：4 已归档（gen2 done），main 旧 ready
        # gen1 副本不得复活；5 归档版 gen2 done 供重开比对
        for rid in (4, 5):
            with open(os.path.join(
                    tmp, "board-archive", f"{rid}.tsv"), "w") as f:
                f.write(schema.dump_row(dict(
                    base, id=rid, state="done", gen=2,
                    updated=20)))
        git("add", "-A"); git("commit", "-qm", "archive")
        git("checkout", "-q", "main")
        git("remote", "add", "origin", tmp)
        state = schema.read_board_state(tmp)
        got = {r["id"]: r["title"] for r in state["rows"]}
        self.assertEqual(got, {1: "孤儿新版", 2: "main独有",
                               3: "孤儿独有", 5: "重开行"})
        self.assertEqual(state["board_src"], "board+main")
        # 第二步写改投孤儿：写目标 board，CAS sha 配孤儿树
        # （board/1 为孤儿版 blob，main 独有 board/2 无 sha
        # ＝在孤儿新建，孤儿独有 board/3 有 sha）
        self.assertEqual(state["board_write_branch"], "board")
        orphan_sha = subprocess.run(
            ["git", "-C", tmp, "rev-parse", "origin/board:board/1.tsv"],
            capture_output=True, text=True).stdout.strip()
        self.assertEqual(state["shas"]["board/1.tsv"], orphan_sha)
        self.assertNotIn("board/2.tsv", state["shas"])
        self.assertIn("board/3.tsv", state["shas"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
