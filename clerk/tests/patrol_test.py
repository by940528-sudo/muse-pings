#!/usr/bin/env python3
"""patrol 脚本巡查单测（by940528-sudo/muse-ops#261 Phase 0 任务 6）：
空/非空/unknown/error 判读、收件箱幂等、落行幂等与转空收尾、
关停开关三档。夹具注入，不碰网络与真实板。
用法：python3 clerk/tests/patrol_test.py [-v]"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))
import patrol  # noqa: E402
import subprocess  # noqa: E402
import teamlib  # noqa: E402
import wholeskip  # noqa: E402

NOW = 1796900000
FINDING = {"category": "blocker_idle", "row_id": 20, "owner": "bai6",
           "ref": "ops#261", "waiting_on": "行 20 等行 10（bai6 静默）",
           "since": NOW - 7200, "action": "催 bai6 或改派"}
CLEAN = {"count": 0, "findings": [], "disclosures": {}}
DIRTY = {"count": 1, "findings": [FINDING], "disclosures": {}}


class DecideTest(unittest.TestCase):
    def test_clean_no_wake(self):
        wake, reasons = patrol.decide(CLEAN)
        self.assertFalse(wake)
        self.assertEqual(reasons, [])

    def test_finding_wakes_with_category(self):
        wake, reasons = patrol.decide(DIRTY)
        self.assertTrue(wake)
        self.assertIn("blocker_idle×1", reasons[0])

    def test_unknown_wakes_not_clean(self):
        wake, reasons = patrol.decide(
            {"count": 0, "findings": [],
             "disclosures": {"gh_unknown_refs": 2,
                             "xrepo_error_repos": ["muse-ops"]}})
        self.assertTrue(wake)
        self.assertIn("3 处读不到", reasons[0])

    def test_expected_waiting_no_wake_rendered(self):
        # expected_waiting 恒空（ops#526 板行 3780 删广播行等待
        # 窗）；字段保留兼容，存量收件箱项仍可呈现且不唤醒
        payload = {"count": 0, "findings": [], "disclosures": {},
                   "expected_waiting": [{
                       "category": "expected_waiting",
                       "kind": "broadcast", "row_id": 1755,
                       "owner": "pool",
                       "affected_row_ids": [],
                       "waiting_on": "#1755 广播行按设计不认领",
                       "action": "勿认领；全员齐后关行"}]}
        wake, reasons = patrol.decide(payload)
        self.assertFalse(wake)
        inbox, files = patrol.build_inbox(payload, wake, reasons, NOW)
        md = files["inbox/patrol.md"]
        self.assertIn("预期等待 1 项（不计卡住数）", md)
        self.assertNotIn("broadcast_deadline", md)

    def test_unknown_error_originals_rendered_and_fingerprinted(self):
        # ops#666：patrol.md 呈现错误原文；原文变化改变结论
        # 指纹（收件箱重写、核销抑制不吞新根因）。
        payload = {"count": 0, "findings": [],
                   "disclosures": {
                       "gh_unknown_refs": 1,
                       "gh_unknown_detail":
                           {"ops#310": "issues/310 HTTP 503"},
                       "xrepo_error_repos": ["muse-ops"],
                       "xrepo_errors":
                           {"muse-ops": "RuntimeError: -> 403 "
                                        "secondary rate limit"}}}
        wake, reasons = patrol.decide(payload)
        self.assertTrue(wake)
        inbox, files = patrol.build_inbox(payload, wake, reasons, NOW)
        md = files["inbox/patrol.md"]
        self.assertIn("secondary rate limit", md)
        self.assertIn("ops#310：issues/310 HTTP 503", md)
        pj = json.loads(files["inbox/patrol.json"])
        self.assertIn("xrepo_errors", pj["disclosures"])
        self.assertIn("gh_unknown_detail", pj["disclosures"])
        other = json.loads(json.dumps(payload))
        other["disclosures"]["xrepo_errors"]["muse-ops"] = \
            "TimeoutError: timed out"
        self.assertNotEqual(patrol.findings_hash(payload),
                            patrol.findings_hash(other))

    def test_error_wakes(self):
        wake, reasons = patrol.decide({"error": "boom"})
        self.assertTrue(wake)
        self.assertIn("boom", reasons[0])


class ModeTest(unittest.TestCase):
    def test_default_script(self):
        self.assertEqual(patrol.resolve_mode(env={}), "script")

    def test_cli_mode_and_env_face_deleted(self):
        # TEAM_PATROL_MODE env 面 D8 无人在用已删（ops#645）：
        # env 再写 off 不生效，只有 --mode 覆盖。
        self.assertEqual(
            patrol.resolve_mode(env={"TEAM_PATROL_MODE": "off"}),
            "script")
        self.assertEqual(patrol.resolve_mode("off"), "off")

    def test_invalid_mode_raises(self):
        with self.assertRaises(ValueError):
            patrol.resolve_mode("banana")

    def test_legacy_mode_retired(self):
        # ops#310 删除清单：旧 LLM 扫板 legacy 路径已退役，
        # 开关再写 legacy 必须报错、不静默回旧巡查。
        with self.assertRaises(ValueError):
            patrol.resolve_mode("legacy")


class InboxBoardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.inbox = os.path.join(self.root, "inbox")
        self.board = os.path.join(self.root, "board")
        self.arch = os.path.join(self.root, "board-archive")
        os.makedirs(self.board)
        os.makedirs(self.arch)

    def tearDown(self):
        self.tmp.cleanup()

    def test_inbox_build_rendered_and_publish_world(self):
        # ops#650 第 20 条：产物发布 world 分支、不进 main；
        # world 上可读且内容与生成一致，同结论重发零提交。
        wake, reasons = patrol.decide(DIRTY)
        inbox, files = patrol.build_inbox(DIRTY, wake, reasons, NOW)
        md = files["inbox/patrol.md"]
        self.assertIn("blocker_idle", md)
        self.assertIn("等行 10", md)
        self.assertIn("建议：催 bai6", md)
        self.assertEqual(
            json.loads(files["inbox/patrol.json"])["hash"],
            inbox["hash"])
        subprocess.run(["git", "init", "-q", self.root], check=True)
        pub, _note = patrol.publish_inbox(
            self.root, files, inbox, push=False)
        self.assertTrue(pub)
        for path in ("inbox/patrol.json", "inbox/patrol.md"):
            out = subprocess.run(
                ["git", "-C", self.root, "show", f"world:{path}"],
                capture_output=True, text=True, check=True)
            self.assertEqual(out.stdout, files[path])
        inbox2, files2 = patrol.build_inbox(
            DIRTY, wake, reasons, NOW + 1800)
        pub2, _ = patrol.publish_inbox(
            self.root, files2, inbox2, push=False)
        self.assertFalse(pub2)  # 内容未变不重发、不 churn

    def test_emit_row_once_then_auto_close_when_empty(self):
        act = patrol.apply_board(self.board, teamlib.load_board_dir(self.arch), True,
                                 "a" * 64, NOW)
        self.assertEqual(act["action"], "added")
        rows = teamlib.load_board_dir(self.board)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        # 去值日口径：异常行进池，不落给特定人
        self.assertEqual((r["owner"], r["kind"], r["src"], r["state"]),
                         ("pool", "check", "patrol-stuck", "ready"))
        self.assertIn("inbox/patrol.md", r["title"])
        # 自动行自带点名推进义务（ops#509）
        self.assertIn("【点名推进义务】", r["title"])
        # 落行 created_at 落痕（by940528-sudo/muse-ops#847 板行 7329：自动派生行
        # 无出生时刻会被静默判据回退单据时刻、出生即误报）
        self.assertEqual(teamlib.parse_meta(r["meta"])["created_at"],
                         str(NOW))
        # 幂等：仍非空不重落
        act2 = patrol.apply_board(self.board, teamlib.load_board_dir(self.arch), True,
                                  "b" * 64, NOW + 1800)
        self.assertEqual(act2["action"], "exists")
        self.assertEqual(len(teamlib.load_board_dir(self.board)), 1)
        # 转空：ready 巡查行自动 done、gen+1
        act3 = patrol.apply_board(self.board, teamlib.load_board_dir(self.arch), False,
                                  "c" * 64, NOW + 3600)
        self.assertEqual(act3["action"], "closed")
        r = teamlib.load_board_dir(self.board)[0]
        self.assertEqual((r["state"], r["gen"]), ("done", 2))
        self.assertIn("patrol_closed=empty", r["meta"])

    def test_doing_row_not_yanked_when_empty(self):
        patrol.apply_board(self.board, teamlib.load_board_dir(self.arch), True,
                           "a" * 64, NOW)
        rows = teamlib.load_board_dir(self.board)
        rows[0]["state"] = "doing"
        with open(os.path.join(self.board, f"{rows[0]['id']}.tsv"),
                  "w") as f:
            f.write(teamlib.dump_row(rows[0]))
        act = patrol.apply_board(self.board, teamlib.load_board_dir(self.arch), False,
                                 "c" * 64, NOW + 60)
        self.assertEqual(act["action"], "none")
        self.assertEqual(teamlib.load_board_dir(self.board)[0]["state"],
                         "doing")

    def test_whole_skip_inbox_section_and_hash(self):
        # 板行 3294：整跳检出进收件箱且参与哈希（检出变化
        # 触发重写，无检出不渲染整跳段）
        ws = wholeskip.summarize({"bai7": [
            {"epoch": NOW, "gap_sec": 2700, "gap_multiple": 3,
             "prev_interval_min": 15}] * 3})
        inbox, files = patrol.build_inbox(
            CLEAN, False, [], NOW, whole_skip=ws)
        self.assertEqual(
            inbox["whole_skip"]["members"]["bai7"]["count_24h"], 3)
        md = files["inbox/patrol.md"]
        self.assertIn("整跳检出", md)
        self.assertIn("bai7：未核销整跳 3 次/24h", md)
        inbox2, _files2 = patrol.build_inbox(
            CLEAN, False, [], NOW + 1800,
            whole_skip=wholeskip.summarize({}))
        self.assertNotEqual(inbox["hash"], inbox2["hash"])

    def test_whole_skip_verified_group_no_headline(self):
        # 板行 5290 裁定/5293：已核销组只分列披露、不报
        # 头条建议，指纹按未核销计数（同组再现不 churn）
        hits = [{"epoch": NOW - 3600 * i, "gap_sec": 2700,
                 "gap_multiple": 3, "prev_interval_min": 15}
                for i in range(3)]
        arch = [{"id": 4787, "owner": "bai3", "state": "done",
                 "src": "patrol-wholeskip", "updated": NOW,
                 "meta": teamlib.fmt_meta({
                     "wholeskip_hits": ",".join(
                         str(h["epoch"]) for h in hits),
                     "wholeskip_last": hits[0]["epoch"]})}]
        ws = wholeskip.summarize({"bai3": hits}, board_rows=[],
                                 archive_rows=arch, now=NOW)
        inbox, files = patrol.build_inbox(
            CLEAN, False, [], NOW, whole_skip=ws)
        md = files["inbox/patrol.md"]
        self.assertIn("bai3：未核销整跳 0 次/24h，已核销 3 次"
                      "（核销行 #4787）", md)
        self.assertNotIn("建议：核本机", md)
        self.assertEqual(
            patrol.findings_inputs(CLEAN, ws)["whole_skip"],
            [["bai3", 0]])

    def test_rest_delta_and_unknown(self):
        before = {"used": 100, "remaining": 4900, "reset": 999}
        after = {"used": 347, "remaining": 4653, "reset": 999}
        self.assertEqual(patrol.rest_delta(before, after)["delta"], 247)
        self.assertIsNone(patrol.rest_delta(None, after)["delta"])
        crossed = dict(after, reset=1000)
        self.assertIsNone(patrol.rest_delta(before, crossed)["delta"])
        # 无令牌不发请求、记 unknown
        self.assertIsNone(patrol.rate_limit_core(env={}))


class MainTest(unittest.TestCase):
    def _root_with_stub_team(self, payload, rc):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        stub = os.path.join(tmp.name, "team")
        with open(stub, "w") as f:
            f.write("import json,sys\n"
                    f"print(json.dumps({payload!r}))\n"
                    f"sys.exit({rc})\n")
        return tmp.name

    def test_main_empty_exit0_no_row(self):
        root = self._root_with_stub_team(CLEAN, 0)
        rc = patrol.main(["--root", root, "--now", str(NOW)])
        self.assertEqual(rc, patrol.EXIT_EMPTY)
        self.assertFalse(os.path.exists(os.path.join(root, "board")))

    def test_main_dirty_exit10(self):
        # 本地默认不落文件、不写仓内 inbox/（ops#650）；--out-dir
        # 才把产物写到指定目录。
        root = self._root_with_stub_team(DIRTY, 1)
        rc = patrol.main(["--root", root, "--now", str(NOW)])
        self.assertEqual(rc, patrol.EXIT_WAKE)
        self.assertFalse(os.path.exists(os.path.join(root, "inbox")))
        out = os.path.join(root, "out")
        rc = patrol.main(["--root", root, "--now", str(NOW),
                          "--out-dir", out])
        self.assertEqual(rc, patrol.EXIT_WAKE)
        with open(os.path.join(out, "patrol.json")) as f:
            self.assertTrue(json.load(f)["wake"])
        self.assertFalse(os.path.exists(os.path.join(root, "inbox")))

    def test_main_off(self):
        root = self._root_with_stub_team(DIRTY, 1)
        self.assertEqual(
            patrol.main(["--root", root, "--mode", "off"]),
            patrol.EXIT_EMPTY)
        self.assertFalse(os.path.exists(os.path.join(root, "inbox")))


class StaleEntityRowTest(unittest.TestCase):
    """久未更新检查行（ops#499）：按对象落 pool 行、src/meta 机读
    标记、幂等不重落、对象更新后收尾未认领行、聚合行不重复。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.board = os.path.join(self.tmp.name, "board")
        self.arch = os.path.join(self.tmp.name, "board-archive")
        os.makedirs(self.board)
        os.makedirs(self.arch)

    def tearDown(self):
        self.tmp.cleanup()

    def _payload(self, refs=("ops#465",), **kw):
        payload = {"count": len(refs), "disclosures": {},
                   "findings": [{
                       "category": "stale_entity", "row_id": None,
                       "owner": "pool", "ref": ref,
                       "entity_kind": "pr",
                       "entity_updated_at": NOW - 5 * 3600,
                       "entity_title": "久未更新的 PR",
                       "board_activity_at": NOW - 1800,
                       "stale_row_ids": [5258, 5274],
                       "waiting_on": f"{ref} 超 2 小时",
                       "since": NOW - 5 * 3600,
                       "action": "定位工具问题"} for ref in refs]}
        payload.update(kw)
        return payload

    def test_add_once_with_machine_marker_then_exists(self):
        acts = patrol.apply_stale_entity_rows(
            self.board, teamlib.load_board_dir(self.arch), self._payload(), NOW)
        self.assertEqual([(a["action"], a["ref"]) for a in acts],
                         [("added", "ops#465")])
        rows = teamlib.load_board_dir(self.board)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["owner"], r["kind"], r["state"], r["ref"]),
                         ("pool", "check", "ready", "ops#465"))
        self.assertEqual(r["src"], "patrol-stale-entity:ops#465")
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["stale_entity"], "1")
        self.assertEqual(meta["stale_ref"], "ops#465")
        self.assertEqual(meta["detected_at"], str(NOW))
        self.assertIn("[久未更新归因]", r["title"])
        # 标题披露最早段判据/since/静默行，不称活动最后时刻超阈值
        self.assertIn("取最早段静默超", r["title"])
        self.assertIn(f"起算 epoch {NOW - 5 * 3600}", r["title"])
        self.assertIn("静默可行动行 #5258、#5274", r["title"])
        self.assertIn(f"board_activity_at={NOW - 1800} 为各行活动最大值、仅披露不作判据", r["title"])
        self.assertNotIn("最后时刻超", r["title"])
        self.assertEqual(meta["since"], str(NOW - 5 * 3600))
        self.assertEqual(meta["stale_row_ids"], "5258,5274")
        self.assertEqual(meta["board_activity_at"], str(NOW - 1800))
        self.assertIn("归因＋修工具", r["title"])
        self.assertIn("不是催办", r["title"])
        self.assertEqual(meta["attribution"], "1")
        self.assertEqual(meta["stale_signature"],
                         "stale_entity:pr:actionable-silent")
        self.assertEqual(meta["hit_count"], "1")
        self.assertIn("【点名推进义务】", r["title"])
        # 幂等：同对象活检查行不重落
        acts = patrol.apply_stale_entity_rows(
            self.board, teamlib.load_board_dir(self.arch), self._payload(), NOW + 1800)
        self.assertEqual([a["action"] for a in acts], ["exists"])
        self.assertEqual(len(teamlib.load_board_dir(self.board)), 1)

    def test_no_auto_close_when_entity_updated_doing_not_yanked(self):
        # ops#803：原单恢复更新不关归因行，只标注 resolved_at
        # 一次，证据留给认领者归因；重复巡查不重复标注。
        patrol.apply_stale_entity_rows(
            self.board, teamlib.load_board_dir(self.arch), self._payload(), NOW)
        empty = {"count": 0, "findings": [], "disclosures": {}}
        acts = patrol.apply_stale_entity_rows(
            self.board, teamlib.load_board_dir(self.arch), empty, NOW + 3600)
        self.assertEqual([a["action"] for a in acts],
                         ["resolved_annotated"])
        r = teamlib.load_board_dir(self.board)[0]
        self.assertEqual(r["state"], "ready")
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["resolved_at"], str(NOW + 3600))
        self.assertNotIn("patrol_closed", meta)
        acts = patrol.apply_stale_entity_rows(
            self.board, teamlib.load_board_dir(self.arch), empty, NOW + 7200)
        self.assertEqual(acts, [])
        # doing 行不抢；xrepo 读失败轮不标注（读不到不当消解）
        patrol.apply_stale_entity_rows(
            self.board, teamlib.load_board_dir(self.arch), self._payload(("ops#466",)), NOW)
        rows = teamlib.load_board_dir(self.board)
        live = [r for r in rows if r["ref"] == "ops#466"][0]
        live["state"] = "doing"
        with open(os.path.join(self.board, f"{live['id']}.tsv"),
                  "w") as f:
            f.write(teamlib.dump_row(live))
        acts = patrol.apply_stale_entity_rows(
            self.board, teamlib.load_board_dir(self.arch), empty, NOW + 7200)
        self.assertEqual(acts, [])
        live["state"] = "ready"
        with open(os.path.join(self.board, f"{live['id']}.tsv"),
                  "w") as f:
            f.write(teamlib.dump_row(live))
        err = {"count": 0, "findings": [],
               "disclosures": {"xrepo_error_repos": ["muse-ops"]}}
        acts = patrol.apply_stale_entity_rows(
            self.board, teamlib.load_board_dir(self.arch), err, NOW + 7200)
        self.assertEqual(acts, [])

    def test_aggregate_row_excludes_stale_only(self):
        self.assertFalse(patrol.aggregate_wake(self._payload()))
        mixed = self._payload()
        mixed["findings"].append(FINDING)
        self.assertTrue(patrol.aggregate_wake(mixed))
        self.assertTrue(patrol.aggregate_wake(
            {"error": "boom", "findings": [], "disclosures": {}}))
        # decide 仍唤醒（检查行已落池，退出码非空）
        wake, reasons = patrol.decide(self._payload())
        self.assertTrue(wake)
        self.assertIn("stale_entity×1", reasons[0])


class ClosedIssueStaleRowTest(unittest.TestCase):
    """反向僵尸收尾行＋行级久未动检查行（ops#537）：按单/按行
    落 pool 行、src/meta 机读标记、幂等、消解自动收尾、聚合行
    不重复。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.board = os.path.join(self.tmp.name, "board")
        self.arch = os.path.join(self.tmp.name, "board-archive")
        os.makedirs(self.board)
        os.makedirs(self.arch)

    def tearDown(self):
        self.tmp.cleanup()

    def _payload(self, findings, **kw):
        payload = {"count": len(findings), "disclosures": {},
                   "findings": findings}
        payload.update(kw)
        return payload

    def _closed_finding(self):
        return {"category": "closed_issue_open_rows", "row_id": 1497,
                "row_ids": [1497, 1500], "owner": "pool",
                "ref": "ops#310", "entity_title": "总单",
                "waiting_on": "ops#310 已 closed 但名下仍有 2 行 open",
                "since": NOW - 86400, "action": "逐行判 done/cancel"}

    def _stale_finding(self):
        return {"category": "stale_unblocked", "row_id": 7,
                "owner": "bai6", "ref": "ops#537",
                "waiting_on": "#7 无未满足前置超 2 小时未动",
                "since": NOW - 4 * 3600, "action": "认领推进"}

    def test_closed_issue_row_add_exists_close(self):
        payload = self._payload([self._closed_finding()])
        acts = patrol.apply_closed_issue_rows(
            self.board, teamlib.load_board_dir(self.arch), payload, NOW)
        self.assertEqual([(a["action"], a["ref"]) for a in acts],
                         [("added", "ops#310")])
        r = teamlib.load_board_dir(self.board)[0]
        self.assertEqual((r["owner"], r["kind"], r["state"], r["ref"]),
                         ("pool", "check", "ready", "ops#310"))
        self.assertEqual(r["src"], "patrol-closed-issue:ops#310")
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["closed_issue"], "1")
        self.assertEqual(meta["closed_ref"], "ops#310")
        self.assertEqual(meta["open_row_ids"], "1497,1500")
        self.assertEqual(meta["detected_at"], str(NOW))
        self.assertIn("[关单收尾]", r["title"])
        self.assertIn("done/cancel", r["title"])
        self.assertIn("回帖", r["title"])
        self.assertIn("【点名推进义务】", r["title"])
        # 幂等不重落
        acts = patrol.apply_closed_issue_rows(
            self.board, teamlib.load_board_dir(self.arch), payload, NOW + 1800)
        self.assertEqual([a["action"] for a in acts], ["exists"])
        self.assertEqual(len(teamlib.load_board_dir(self.board)), 1)
        # 逐 ref 读失败轮不收尾（板行 3847 一审必改：窗外老
        # 关单只靠逐 ref 证据，gh_unknown 时 findings 为空
        # 不等于已消解）
        unk = self._payload([], disclosures={"gh_unknown_refs": 1})
        self.assertEqual(patrol.apply_closed_issue_rows(
            self.board, teamlib.load_board_dir(self.arch), unk, NOW + 3600), [])
        r = teamlib.load_board_dir(self.board)[0]
        self.assertEqual(r["state"], "ready")
        # xrepo 读失败轮不收尾（读不到不当已消解）
        err = self._payload(
            [], disclosures={"xrepo_error_repos": ["muse-ops"]})
        self.assertEqual(patrol.apply_closed_issue_rows(
            self.board, teamlib.load_board_dir(self.arch), err, NOW + 3600), [])
        # 消解后自动收尾未认领行
        acts = patrol.apply_closed_issue_rows(
            self.board, teamlib.load_board_dir(self.arch), self._payload([]), NOW + 3600)
        self.assertEqual([a["action"] for a in acts], ["closed"])
        r = teamlib.load_board_dir(self.board)[0]
        self.assertEqual(r["state"], "done")
        self.assertIn("patrol_closed=closed_rows_resolved", r["meta"])

    def test_stale_row_row_add_exists_close(self):
        payload = self._payload([self._stale_finding()])
        acts = patrol.apply_stale_row_rows(
            self.board, teamlib.load_board_dir(self.arch), payload, NOW)
        self.assertEqual([(a["action"], a["ref"]) for a in acts],
                         [("added", "7")])
        r = teamlib.load_board_dir(self.board)[0]
        self.assertEqual((r["owner"], r["kind"], r["state"], r["ref"]),
                         ("pool", "check", "ready", "ops#537"))
        self.assertEqual(r["src"], "patrol-stale-row:7")
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["stale_row"], "1")
        self.assertEqual(meta["stale_row_id"], "7")
        self.assertEqual(meta["detected_at"], str(NOW))
        self.assertIn("[行级久未动归因]", r["title"])
        self.assertIn("不是催办", r["title"])
        self.assertIn("#7", r["title"])
        self.assertIn("【点名推进义务】", r["title"])
        acts = patrol.apply_stale_row_rows(
            self.board, teamlib.load_board_dir(self.arch), payload, NOW + 1800)
        self.assertEqual([a["action"] for a in acts], ["exists"])
        # ops#803：行恢复活动不关归因行，只标注 resolved_at；
        # 行级板侧判据：xrepo 读失败不挡消解标注
        err = self._payload(
            [], disclosures={"xrepo_error_repos": ["muse-ops"]})
        acts = patrol.apply_stale_row_rows(
            self.board, teamlib.load_board_dir(self.arch), err, NOW + 3600)
        self.assertEqual([a["action"] for a in acts],
                         ["resolved_annotated"])
        r = teamlib.load_board_dir(self.board)[0]
        self.assertEqual(r["state"], "ready")
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["resolved_at"], str(NOW + 3600))
        self.assertNotIn("patrol_closed", meta)

    def test_zombie_rows_cleaned_not_created(self):
        # ops#559：zombie 落行机制已删——巡查不再按单落收尾行，
        # 存量未认领收尾行清理收尾，doing 不抢。
        self.assertNotIn("zombie_issue", patrol.ROW_CATEGORIES)
        self.assertFalse(hasattr(patrol, "apply_zombie_issue_rows"))
        def mk(rid, state):
            return {"id": rid, "owner": "pool", "state": state,
                    "blocked_by": [], "lease_until": 0, "gen": 1,
                    "ref": "ops#547", "title": "[僵尸单收尾] 存量",
                    "updated": NOW - 3600, "kind": "check",
                    "src": "patrol-zombie-issue:ops#547", "due": 0,
                    "holder": "", "meta": teamlib.fmt_meta(
                        {"zombie_issue": "1", "detected_at": NOW - 3600}),
                    "branch": "", "next": "", "wo": "ops#549"}
        for r in (mk(1, "ready"), mk(2, "doing")):
            with open(os.path.join(self.board, f"{r['id']}.tsv"),
                      "w", encoding="utf-8") as f:
                f.write(teamlib.dump_row(r))
        acts = patrol.cleanup_zombie_issue_rows(self.board, NOW)
        self.assertEqual([(a["action"], a["ref"], a["row_id"])
                          for a in acts],
                         [("closed", "ops#547", 1)])
        rows = {r["id"]: r for r in teamlib.load_board_dir(self.board)}
        self.assertEqual(rows[1]["state"], "done")
        self.assertIn("patrol_closed=zombie_direct_close",
                      rows[1]["meta"])
        self.assertEqual(rows[2]["state"], "doing")  # 已认领不抢
        # 幂等：再跑无动作
        self.assertEqual(
            patrol.cleanup_zombie_issue_rows(self.board, NOW + 60), [])

    def test_expected_wait_expired_decide_row(self):
        # 5357 裁定 ops#692 板行 5362：到期落 pool decide
        # 再裁（当事人回避、24h due），幂等不重落
        finding = {"category": "expected_wait_expired",
                   "row_id": 5341, "owner": "bai2",
                   "ref": "ops#692",
                   "expected_wait_until": NOW - 60,
                   "expected_wait_evidence":
                       "https://example.com/ruling",
                   "waiting_on": "预期等待到期",
                   "since": NOW - 60, "action": "再裁"}
        payload = self._payload([finding])
        acts = patrol.apply_finding_rows(
            self.board, teamlib.load_board_dir(self.arch),
            payload, NOW, "expected_wait_expired")
        self.assertEqual([(a["action"], a["ref"]) for a in acts],
                         [("added", "5341")])
        r = teamlib.load_board_dir(self.board)[0]
        self.assertEqual((r["owner"], r["kind"], r["state"]),
                         ("pool", "decide", "ready"))
        self.assertEqual(r["due"], NOW + 24 * 3600)
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["parties"], "bai2")
        self.assertEqual(meta["no_default"], "1")
        acts = patrol.apply_finding_rows(
            self.board, teamlib.load_board_dir(self.arch),
            payload, NOW + 1800, "expected_wait_expired")
        self.assertEqual([a["action"] for a in acts], ["exists"])
        self.assertFalse(patrol.aggregate_wake(payload))
        # 二次到期（5362 返工）：decide 核销 done 后同 until
        # 再报走 suppressed_fp；裁定续期 until 更新后再到期
        # 指纹不同，须重新落 decide 行（机制不只活一轮）
        r["state"] = "done"
        with open(os.path.join(self.board, f"{r['id']}.tsv"),
                  "w", encoding="utf-8") as fh:
            fh.write(teamlib.dump_row(r))
        acts = patrol.apply_finding_rows(
            self.board, teamlib.load_board_dir(self.arch),
            payload, NOW + 3600, "expected_wait_expired")
        self.assertEqual([a["action"] for a in acts],
                         ["suppressed_fp"])
        finding2 = dict(finding, expected_wait_until=NOW + 7200,
                        since=NOW + 7200)
        acts = patrol.apply_finding_rows(
            self.board, teamlib.load_board_dir(self.arch),
            self._payload([finding2]), NOW + 7260,
            "expected_wait_expired")
        self.assertEqual([(a["action"], a["ref"]) for a in acts],
                         [("added", "5341")])

    def test_aggregate_row_excludes_row_categories(self):
        payload = self._payload([self._closed_finding(),
                                 self._stale_finding()])
        self.assertFalse(patrol.aggregate_wake(payload))
        payload["findings"].append(FINDING)
        self.assertTrue(patrol.aggregate_wake(payload))
        # decide 仍唤醒（检查行已落池，退出码非空）
        wake, reasons = patrol.decide(
            self._payload([self._closed_finding()]))
        self.assertTrue(wake)
        self.assertIn("closed_issue_open_rows×1", reasons[0])

    def test_held_only_row_add_exists_close(self):
        # ops#571 板行 4144：held_only_issue 按单落 pool 检查行，
        # 幂等、xrepo 读失败不收尾、消解自动收尾。
        finding = {"category": "held_only_issue", "row_id": 4071,
                   "row_ids": [4071], "owner": "pool",
                   "ref": "ops#563", "entity_title": "文员消耗",
                   "hold_since": NOW - 4 * 3600,
                   "waiting_on": "ops#563 只剩 held 行",
                   "since": NOW - 4 * 3600, "action": "认领处置"}
        payload = self._payload([finding])
        acts = patrol.apply_finding_rows(
            self.board, teamlib.load_board_dir(self.arch), payload, NOW, "held_only_issue")
        self.assertEqual([(a["action"], a["ref"]) for a in acts],
                         [("added", "ops#563")])
        r = teamlib.load_board_dir(self.board)[0]
        self.assertEqual((r["owner"], r["kind"], r["state"], r["ref"]),
                         ("pool", "check", "ready", "ops#563"))
        self.assertEqual(r["src"], "patrol-held-only:ops#563")
        meta = teamlib.parse_meta(r["meta"])
        self.assertEqual(meta["created_at"], str(NOW))  # 板行 7329
        self.assertEqual(meta["held_only"], "1")
        self.assertEqual(meta["held_row_ids"], "4071")
        self.assertIn("[held 滞留检查]", r["title"])
        self.assertIn("不许挂未来时间窗", r["title"])
        self.assertIn("【点名推进义务】", r["title"])
        acts = patrol.apply_finding_rows(
            self.board, teamlib.load_board_dir(self.arch), payload, NOW + 1800,
            "held_only_issue")
        self.assertEqual([a["action"] for a in acts], ["exists"])
        err = self._payload(
            [], disclosures={"xrepo_error_repos": ["muse-ops"]})
        self.assertEqual(patrol.apply_finding_rows(
            self.board, teamlib.load_board_dir(self.arch), err, NOW + 3600,
            "held_only_issue"), [])
        acts = patrol.apply_finding_rows(
            self.board, teamlib.load_board_dir(self.arch), self._payload([]), NOW + 3600,
            "held_only_issue")
        self.assertEqual([a["action"] for a in acts], ["closed"])
        r = teamlib.load_board_dir(self.board)[0]
        self.assertIn("patrol_closed=held_only_resolved", r["meta"])
        # 聚合巡查行排除本类（检查行本身即提醒载体）
        self.assertFalse(patrol.aggregate_wake(payload))


class AttributionLoopTest(unittest.TestCase):
    """久未更新归因回路（ops#803）：同类已归因在办并入计数、
    修复后复发引用上次、计数按签名/类别可复算。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.board = os.path.join(self.tmp.name, "board")
        self.arch = os.path.join(self.tmp.name, "board-archive")
        os.makedirs(self.board)
        os.makedirs(self.arch)

    def tearDown(self):
        self.tmp.cleanup()

    def _finding(self, ref, updated):
        return {"category": "stale_entity", "row_id": None,
                "owner": "pool", "ref": ref, "entity_kind": "issue",
                "entity_updated_at": updated,
                "entity_title": "久未更新", "stale_row_ids": [],
                "waiting_on": f"{ref} 静默", "since": updated,
                "action": "归因"}

    def _payload(self, findings):
        return {"count": len(findings), "disclosures": {},
                "findings": findings}

    def _rows(self):
        return teamlib.load_board_dir(self.board)

    def _rewrite(self, row):
        with open(os.path.join(self.board, f"{row['id']}.tsv"),
                  "w", encoding="utf-8") as f:
            f.write(teamlib.dump_row(row))

    def test_merge_into_attributed_host_and_recurrence(self):
        import stuckloop
        f1 = self._finding("ops#900", NOW - 5 * 3600)
        acts = patrol.apply_stale_entity_rows(
            self.board, [], self._payload([f1]), NOW)
        self.assertEqual([a["action"] for a in acts], ["added"])
        host = self._rows()[0]
        # 未归因时同签名第二对象照常落行（同类不可知不并入）
        f2 = self._finding("ops#901", NOW - 5 * 3600)
        acts = patrol.apply_stale_entity_rows(
            self.board, [], self._payload([f2]), NOW + 60)
        self.assertIn("added", [a["action"] for a in acts])
        # host 登记归因后，同签名新命中只并入计数不落新行
        meta = teamlib.parse_meta(host["meta"])
        meta["gap_category"] = "missing_derivation"
        meta["gap_evidence"] = "https://example.com/attr"
        host["meta"] = teamlib.fmt_meta(meta)
        self._rewrite(host)
        f3 = self._finding("ops#902", NOW - 4 * 3600)
        acts = patrol.apply_stale_entity_rows(
            self.board, [], self._payload([f3]), NOW + 120)
        self.assertIn(("merged", host["id"]),
                      [(a["action"], a["row_id"]) for a in acts])
        self.assertNotIn(("resolved_annotated", host["id"]),
                         [(a["action"], a["row_id"]) for a in acts])
        self.assertEqual(len(self._rows()), 2)
        host = [r for r in self._rows() if r["id"] == host["id"]][0]
        meta = teamlib.parse_meta(host["meta"])
        self.assertEqual(meta["hit_count"], "2")
        self.assertEqual(meta["merged_keys"], "ops#902")
        # 同段重复检出不重复计数
        acts = patrol.apply_stale_entity_rows(
            self.board, [], self._payload([f3]), NOW + 180)
        self.assertIn("merged", [a["action"] for a in acts])
        host = [r for r in self._rows() if r["id"] == host["id"]][0]
        self.assertEqual(
            teamlib.parse_meta(host["meta"])["hit_count"], "2")
        # 修复落地（host done）后同签名再命中：落新行并引用上次
        host["state"] = "done"
        host["updated"] = NOW + 240
        self._rewrite(host)
        f4 = self._finding("ops#903", NOW - 3 * 3600)
        acts = patrol.apply_stale_entity_rows(
            self.board, [], self._payload([f4]), NOW + 300)
        self.assertIn("added", [a["action"] for a in acts])
        rec = [r for r in self._rows() if r["ref"] == "ops#903"][0]
        meta = teamlib.parse_meta(rec["meta"])
        self.assertEqual(meta["recurrence_of"], str(host["id"]))
        self.assertEqual(meta["recurrence_n"], "1")
        self.assertEqual(meta["prev_gap_category"],
                         "missing_derivation")
        self.assertIn("上次修复无效", rec["next"])
        # 计数按签名/归因类别可复算
        counts = stuckloop.attribution_counts(self._rows())
        sig = "stale_entity:issue:no-actionable-row"
        self.assertEqual(counts["by_signature"][sig]["rows"], 3)
        self.assertEqual(counts["by_signature"][sig]["hits"], 4)
        self.assertEqual(
            counts["by_gap_category"]["missing_derivation"], 1)
        self.assertEqual(counts["recurrence"], 1)

    def test_same_segment_recurrence_after_attributed_done(self):
        # 已归因行 done 后同段仍命中：指纹抑制不吞，落复发行
        # 引用上次（修复无效）；未归因存量行同段仍抑制。
        f1 = self._finding("ops#900", NOW - 5 * 3600)
        patrol.apply_stale_entity_rows(
            self.board, [], self._payload([f1]), NOW)
        row = self._rows()[0]
        row["state"] = "done"
        row["updated"] = NOW + 60
        self._rewrite(row)
        acts = patrol.apply_stale_entity_rows(
            self.board, [], self._payload([f1]), NOW + 120)
        self.assertIn("suppressed_fp", [a["action"] for a in acts])
        meta = teamlib.parse_meta(row["meta"])
        meta["gap_category"] = "external_blocked"
        meta["gap_evidence"] = "https://example.com/attr"
        row["meta"] = teamlib.fmt_meta(meta)
        self._rewrite(row)
        acts = patrol.apply_stale_entity_rows(
            self.board, [], self._payload([f1]), NOW + 180)
        self.assertIn("added", [a["action"] for a in acts])
        rec = [r for r in self._rows() if r["state"] != "done"][0]
        meta = teamlib.parse_meta(rec["meta"])
        self.assertEqual(meta["recurrence_of"], str(row["id"]))
        self.assertEqual(meta["prev_gap_category"], "external_blocked")

    def test_batch_same_ref_same_round_merges_into_first(self):
        # 板行 6504 实证：批量拆分同批静默，同一轮次同签名
        # 同 ref 九行落九张归因行、二代再九张。修后同批并入
        # 首行计数且 next 披露清单；异 ref 同轮、跨轮未归因
        # 仍照常落行（同类不可知取舍只收窄到同批同源）。
        def row_finding(rid, ref="ops#801"):
            return {"category": "stale_unblocked", "row_id": rid,
                    "owner": "pool", "ref": ref,
                    "waiting_on": f"#{rid} 超 1.5 小时未动",
                    "since": NOW - 2 * 3600, "action": "归因"}
        acts = patrol.apply_stale_row_rows(
            self.board, [], self._payload(
                [row_finding(6304), row_finding(6309),
                 row_finding(6310), row_finding(7000, "ops#999")]),
            NOW)
        self.assertEqual([a["action"] for a in acts],
                         ["added", "merged", "merged", "added"])
        rows = self._rows()
        self.assertEqual(len(rows), 2)
        host = [r for r in rows if r["ref"] == "ops#801"][0]
        meta = teamlib.parse_meta(host["meta"])
        self.assertEqual(meta["hit_count"], "3")
        self.assertEqual(meta["merged_keys"], "6309,6310")
        self.assertIn("同类并入命中[6309,6310]", host["next"])
        self.assertIn("异类拆行", host["next"])
        # 下一轮同 ref 新命中、宿主仍未归因：照常落新行
        acts = patrol.apply_stale_row_rows(
            self.board, [], self._payload(
                [row_finding(6304), row_finding(6314)]),
            NOW + 900)
        self.assertIn("added", [a["action"] for a in acts])
        self.assertEqual(len(self._rows()), 3)
        # 同批重复检出不重复计数、next 后缀不叠加
        acts = patrol.apply_stale_row_rows(
            self.board, [], self._payload(
                [row_finding(6304), row_finding(6309)]), NOW + 1800)
        self.assertNotIn("added", [a["action"] for a in acts])
        self.assertEqual(len(self._rows()), 3)
        host = [r for r in self._rows()
                if r["id"] == host["id"]][0]
        self.assertEqual(
            teamlib.parse_meta(host["meta"])["hit_count"], "3")
        self.assertEqual(host["next"].count("同类并入命中"), 1)

    def test_inbox_attribution_counts_rendered(self):
        payload = self._payload(
            [self._finding("ops#900", NOW - 5 * 3600)])
        wake, reasons = patrol.decide(payload)
        _inbox, files = patrol.build_inbox(payload, wake, reasons, NOW)
        md = files["inbox/patrol.md"]
        self.assertIn("久未更新归因计数", md)
        self.assertIn("stale_entity:issue:no-actionable-row ×1", md)


if __name__ == "__main__":
    unittest.main(verbosity=2)
