#!/usr/bin/env python3
"""派生评审义务消解治根回归（by940528-sudo/muse-ops#500 裁定
验收七项，板行 3422）：dissolving 不呈现不可认领、claim 落行前
事实复核五类硬拒、verdict 身份识别顺序、事实失败不藏死、正常
路径不回归；板行 3566 义务键含 head、done 只挡同头。mock begin/commit/world/gh.entity 现查，不碰网络。
用法：python3 clerk/tests/dissolving_test.py [-v]"""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
import derive as D  # noqa: E402
import inbox  # noqa: E402 收件箱判读面（ops#614 下沉）
import doorbell  # noqa: E402
import gh  # noqa: E402
import teamlib  # noqa: E402
import worldio  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod_dissolving", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod_dissolving", _loader)
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

T = 1797300000
OLD = T - 7200


def pr_facts(**kw):
    base = {"repo": "by940528-sudo/muse-math", "number": 78,
            "state": "open", "merged_at": "", "head_sha": "5e9694d4aa",
            "head_pushed_at": OLD, "author": "bai3",
            "url": "https://example.invalid/math/78", "verdicts": []}
    base.update(kw)
    return base


def approve(by, at=OLD + 100):
    return {"value": "approve", "head_sha": "5e9694d4", "at": at,
            "by": by}


def second_ob(**kw):
    ob = {"id": "31c540fcb3e1", "kind": "review",
          "subtype": "second-review", "pool": True,
          "target": {"type": "pr", "ref": "math#78"},
          "excluded": ["bai3"], "suspended": False,
          "presentation": "expanded", "presented_to": [],
          "expand_at": OLD, "created_at": OLD}
    ob.update(kw)
    return ob


def board_row(**kw):
    r = {"id": 3402, "owner": "pool", "state": "ready",
         "blocked_by": [], "lease_until": 0, "gen": 1,
         "ref": "math#78", "title": "[复核] math#78 池两审复核",
         "updated": T, "kind": "review", "src": "", "due": 0,
         "holder": "", "meta": "author=bai3"}
    r.update(kw)
    return r


class ClaimHarness:
    """mock begin/commit/world 现查，跑 cmd_claim_ref。"""

    def __init__(self, test, rows, ob, fresh):
        self.test, self.rows, self.ob, self.fresh = test, rows, ob, fresh
        self.committed = False

    def __enter__(self):
        self.orig = (team.begin, team.transact_rows, team.print_task_brief,
                     team.read_state,
                     inbox.world_inbox_full,
                     gh.entity.pr_review_facts_detail)
        team._CLAIM_FRESH_CACHE.clear()

        def fake_begin(m, write_stamp=False):
            team.BEGIN_INFO["report"] = {"used_pct": 10}
            team.BEGIN_INFO["rows_at_begin"] = self.rows
            return T

        def fake_transact(fn, message):
            self.committed = True
            result = fn(self.rows, {}, {})
            return result[1], self.rows, {}

        team.begin, team.transact_rows = fake_begin, fake_transact
        # 同头去重落盘后复读（muse-ops#636）：复读见同一板面
        team.read_state = lambda: (self.rows, {}, {}, {})
        team.print_task_brief = lambda *a, **k: None
        inbox.world_inbox_full = (
            lambda root, m, t: {"pool": [self.ob], "suspended": []})
        gh.entity.pr_review_facts_detail = (
            lambda api, ref, board_rows=None: (self.fresh, "" if self.fresh
            else "pulls/78 LocalFactsError: world 快照过期"
                 "（generated_at=1，年龄 9999s）"))
        # claim_quota_gate 读 BEGIN_INFO report；额度内放行
        self.orig_gate = team.claim_quota_gate
        team.claim_quota_gate = lambda me, t: ("ok", None)
        return self

    def __exit__(self, *exc):
        (team.begin, team.transact_rows, team.print_task_brief,
         team.read_state,
         inbox.world_inbox_full, gh.entity.pr_review_facts_detail) = self.orig
        team.claim_quota_gate = self.orig_gate
        team._CLAIM_FRESH_CACHE.clear()
        return False

    def claim(self, me):
        with contextlib.redirect_stdout(io.StringIO()):
            return team.cmd_claim_ref(me, "math#78")


class DissolvingPresentationTest(unittest.TestCase):
    """验收 1 呈现面 + 验收 7 定向呈现不回归。"""

    def test_dissolving_not_presented_not_claimable(self):
        ob = second_ob(dissolving=True)
        self.assertFalse(D.claimable_by(ob, "bai6", T))
        self.assertEqual(teamlib.claimable_pool([ob], "bai6", T), [])

    def test_derive_dissolving_excluded_from_pool_inbox(self):
        facts = {"prs": [pr_facts(repo="by940528-sudo/muse-pings",
                                  number=1, author="bai1",
                                  created_at=OLD)]}
        first = D.derive(facts, [], [], {}, T)
        self.assertTrue(first["pool"])
        closed = {"prs": [pr_facts(repo="by940528-sudo/muse-pings",
                                   number=1, author="bai1",
                                   state="closed", created_at=OLD)]}
        second = D.derive(closed, [], [], {}, T, prev=first["state"])
        self.assertTrue(any(o["dissolving"]
                            for o in second["obligations"]))
        self.assertEqual(second["pool"], [])
        self.assertEqual(second["inbox"], {})

    def test_targeted_presentation_unchanged(self):
        ob = second_ob(presentation="targeted",
                       presented_to=["bai6"], expand_at=T + 1800)
        self.assertTrue(D.claimable_by(ob, "bai6", T))
        self.assertFalse(D.claimable_by(ob, "bai9", T))
        self.assertTrue(D.claimable_by(ob, "bai9", T + 1801))


class ClaimFreshBlockTest(unittest.TestCase):
    """验收 1/2/3/4/6 claim 硬拦 + 验收 7 正常认领。"""

    def test_merged_snapshot_claim_hard_refused_no_row(self):
        rows = []
        fresh = pr_facts(state="closed",
                         merged_at="2026-12-15T03:48:01Z",
                         verdicts=[approve("bai1"), approve("bai6")])
        with ClaimHarness(self, rows, second_ob(), fresh) as h:
            with self.assertRaises(team.BusinessError) as cm:
                h.claim("bai9")
            self.assertIn("merged_at=2026-12-15T03:48:01Z",
                          str(cm.exception))
            self.assertFalse(h.committed)
            self.assertEqual(rows, [])

    def test_two_approvers_claim_refused_with_names(self):
        rows = [board_row()]
        fresh = pr_facts(verdicts=[approve("bai1"), approve("bai6")])
        with ClaimHarness(self, rows, second_ob(), fresh) as h:
            with self.assertRaises(team.BusinessError) as cm:
                h.claim("bai9")
            self.assertIn("bai1、bai6", str(cm.exception))
            self.assertFalse(h.committed)

    def test_first_reviewer_claim_second_refused_recomputed(self):
        # 快照 excluded 缺首审 bai1、presented 含 bai1：现查
        # 重算 approver 后硬拒（math#78 实证形态）。
        rows = [board_row()]
        ob = second_ob(excluded=["bai3"],
                       presentation="targeted",
                       presented_to=["bai1"], expand_at=T + 1800)
        fresh = pr_facts(verdicts=[approve("bai1")])
        with ClaimHarness(self, rows, ob, fresh) as h:
            with self.assertRaises(team.BusinessError) as cm:
                h.claim("bai1")
            self.assertIn("approver", str(cm.exception))
            self.assertFalse(h.committed)

    def test_stale_review_obligation_first_reviewer_refused(self):
        # bai3 一审必改形态：快照在首审 approve 前生成，义务
        # subtype=review、excluded 缺首审 bai1、presented_to 含
        # bai1；claim 现查 approvers=[bai1] 且待办第二审行在池。
        # approver 拦按现查阶段判，首审者硬拒不落行（不因快照
        # subtype 不是 second-review 放行自复核）。
        rows = [board_row()]
        ob = second_ob(subtype="review", excluded=["bai3"],
                       presentation="targeted",
                       presented_to=["bai1"], expand_at=T + 1800)
        fresh = pr_facts(verdicts=[approve("bai1")])
        with ClaimHarness(self, rows, ob, fresh) as h:
            with self.assertRaises(team.BusinessError) as cm:
                h.claim("bai1")
            self.assertIn("approver", str(cm.exception))
            self.assertFalse(h.committed)
            self.assertEqual((rows[0]["owner"], rows[0]["state"]),
                             ("pool", "ready"))

    def test_re_review_same_reviewer_claim_not_blocked(self):
        # 不误拦 re-review：最新 verdict=changes 时同审查者复审
        # 是正常路径。形态一（现查判据面）：同头先 approve 后
        # changes、第二审行在池，approver 拦不触发。形态二
        # （认领面）：changes 绑旧头、作者推新头，同审查者
        # claim re-review 义务成功落行。
        rows = [board_row()]
        fresh = pr_facts(verdicts=[
            approve("bai1", at=OLD + 100),
            {"value": "changes", "head_sha": "5e9694d4",
             "at": OLD + 200, "by": "bai1"}])
        with ClaimHarness(self, rows, second_ob(), fresh) as h:
            self.assertIsNone(team._claim_fresh_block(
                "bai1", "math#78",
                second_ob(subtype="review"), rows))
        rows = []
        ob = second_ob(kind="review", subtype="re-review",
                       excluded=["bai3"])
        fresh = pr_facts(
            head_sha="newhead1234",
            verdicts=[{"value": "changes", "head_sha": "5e9694d4",
                       "at": OLD + 100, "by": "bai1"}])
        with ClaimHarness(self, rows, ob, fresh) as h:
            rc = h.claim("bai1")
            self.assertEqual(rc, 0)
            self.assertEqual(rows[0]["owner"], "bai1")

    def test_done_obligation_claim_idempotent_refused(self):
        rows = [board_row(id=3409, owner="bai11", state="done",
                          meta="obligation=31c540fcb3e1;"
                               f"claimed_at={OLD + 60}")]
        fresh = pr_facts(verdicts=[approve("bai1")])
        with ClaimHarness(self, rows, second_ob(), fresh) as h:
            with self.assertRaises(team.BusinessError) as cm:
                h.claim("bai9")
            self.assertIn("幂等", str(cm.exception))
            self.assertFalse(h.committed)

    def test_fresh_failure_refused_then_recovers(self):
        rows = [board_row()]
        with ClaimHarness(self, rows, second_ob(), None) as h:
            with self.assertRaises(team.BusinessError) as cm:
                h.claim("bai6")
            self.assertIn("事实现查失败", str(cm.exception))
            # ops#683：拒绝文案带底层原因，不只统一文案
            self.assertIn("generated_at=1", str(cm.exception))
            self.assertIn("年龄 9999s", str(cm.exception))
            self.assertFalse(h.committed)
        # 事实恢复后可正常认领（不藏死）：单 approver＋第二审
        # 行在池，适格者 bai6 认领存量复核行。
        fresh = pr_facts(verdicts=[approve("bai1")])
        with ClaimHarness(self, rows, second_ob(), fresh) as h:
            rc = h.claim("bai6")
            self.assertEqual(rc, 0)
            self.assertEqual((rows[0]["owner"], rows[0]["state"]),
                             ("bai6", "doing"))

    def test_head_pusher_claim_refused_eligible_ok(self):
        # 板行 3462：作者 bai3、首审 bai1 approve、推头者
        # bai2——快照 excluded 未含推头者时 claim 现查仍硬拒
        # 推头者（不落行），适格者 bai6 可认领，作者/首审
        # 排除不变。
        rows = [board_row()]
        fresh = pr_facts(verdicts=[approve("bai1")],
                         head_pusher="bai2")
        with ClaimHarness(self, rows, second_ob(), fresh) as h:
            with self.assertRaises(team.BusinessError) as cm:
                h.claim("bai2")
            self.assertIn("推头者", str(cm.exception))
            self.assertFalse(h.committed)
            self.assertEqual((rows[0]["owner"], rows[0]["state"]),
                             ("pool", "ready"))
        for me in ("bai3", "bai1"):
            with ClaimHarness(self, [board_row()], second_ob(),
                              fresh) as h:
                with self.assertRaises(team.BusinessError, msg=me):
                    h.claim(me)
                self.assertFalse(h.committed)
        rows = [board_row()]
        with ClaimHarness(self, rows, second_ob(), fresh) as h:
            rc = h.claim("bai6")
            self.assertEqual(rc, 0)
            self.assertEqual((rows[0]["owner"], rows[0]["state"]),
                             ("bai6", "doing"))

    def test_history_changes_author_claim_second_refused(self):
        # 板行 3577 claim 面：历任 changes 作者不得充第二审。
        # 快照 subtype=review、无待办第二审行（大件现查形态：
        # big=True、approvers=[bai1]），claim 现查以 excluded
        # 硬拒旧头打回者 bai2，不落行；适格者 bai6 可认领。
        fresh = pr_facts(big=True, verdicts=[
            {"value": "changes", "head_sha": "oldhead999",
             "at": OLD + 50, "by": "bai2"},
            approve("bai1")])
        ob = second_ob(subtype="review", excluded=["bai3"])
        with ClaimHarness(self, [], ob, fresh) as h:
            with self.assertRaises(team.BusinessError) as cm:
                h.claim("bai2")
            self.assertIn("第二审涉事排除名单", str(cm.exception))
            self.assertFalse(h.committed)
        rows = []
        with ClaimHarness(self, rows, ob, fresh) as h:
            rc = h.claim("bai6")
            self.assertEqual(rc, 0)
            self.assertEqual(rows[0]["owner"], "bai6")

    def test_self_approve_changes_author_rereview_not_blocked(self):
        # pings#180 一审必改 1 回归：作者自 approve 不计数
        # （approvers=0，derive 走 re-review 池），claim 现查
        # second_stage 不成立，旧头打回者 bai2 复审不被
        # excluded 新拦误拒。approvers≥2 终审成立时合入者
        # 经板行号 claim 残留行（check_dissolved=False）同
        # 不进第二审拦。
        fresh = pr_facts(big=True, verdicts=[
            {"value": "changes", "head_sha": "oldhead999",
             "at": OLD + 50, "by": "bai2"},
            approve("bai3")])
        ob = second_ob(subtype="re-review", excluded=["bai3"])
        rows = []
        with ClaimHarness(self, rows, ob, fresh) as h:
            rc = h.claim("bai2")
            self.assertEqual(rc, 0)
            self.assertEqual(rows[0]["owner"], "bai2")
        fresh = pr_facts(verdicts=[approve("bai1"),
                                   approve("bai6", at=OLD + 200)])
        with ClaimHarness(self, [board_row()], second_ob(),
                          fresh) as h:
            self.assertIsNone(team._claim_fresh_block(
                "bai6", "math#78", second_ob(), [board_row()],
                check_dissolved=False))

    def test_confirm_reviewer_claim_second_not_blocked(self):
        # 板行 3577 例外 claim 面：确认复核原复核者 bai2
        # （旧头 bai1 approve 后 bai2 changes 打回、新头
        # bai1 复审 approve）不在 excluded 内，claim 第二审
        # 不被新拦误拒；旧头 approver 之外历任者仍排除。
        fresh = pr_facts(verdicts=[
            {"value": "approve", "head_sha": "oldhead999",
             "at": OLD + 50, "by": "bai1"},
            {"value": "changes", "head_sha": "oldhead999",
             "at": OLD + 80, "by": "bai2"},
            approve("bai1")])
        rows = [board_row()]
        with ClaimHarness(self, rows, second_ob(), fresh) as h:
            rc = h.claim("bai2")
            self.assertEqual(rc, 0)
            self.assertEqual((rows[0]["owner"], rows[0]["state"]),
                             ("bai2", "doing"))

    def test_normal_open_review_claim_succeeds(self):
        rows = []
        ob = second_ob(kind="review", subtype="",
                       target={"type": "pr", "ref": "math#78"})
        with ClaimHarness(self, rows, ob, pr_facts()) as h:
            rc = h.claim("bai6")
            self.assertEqual(rc, 0)
            self.assertEqual(rows[0]["owner"], "bai6")


class HeadBoundObligationTest(unittest.TestCase):
    """板行 3566：派生 PR 义务幂等键含 head，done 认领行只
    挡同头义务、不挡新头（ops#508 行 3503 形态复刻）。"""

    NEW_HEAD = "78d72c0a8520928cf906a515a43091ffbe89853d"
    OLD_HEAD = "62da0fb45324646c47238a3884e44b69a3773a06"

    def test_obligation_id_bound_to_head(self):
        a = D._ob("re-review", "pr", "ops#508", OLD, head=self.OLD_HEAD)
        b = D._ob("re-review", "pr", "ops#508", OLD, head=self.NEW_HEAD)
        c = D._ob("re-review", "pr", "ops#508", OLD, head=self.NEW_HEAD)
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(b["id"], c["id"])
        self.assertEqual(b["head_sha"], self.NEW_HEAD)
        # ops#592 义务 id 归一：全称/短名/大小写同 id（旧 id
        # 289f01bf0431 由 done_obligation_row 过渡认读，不再钉字面）
        legacy = D._ob("re-review", "pr",
                       "by940528-sudo/muse-ops#508", OLD)
        short = D._ob("re-review", "pr", "OPS#508", OLD)
        self.assertEqual(legacy["id"], short["id"])

    def test_incident_derive_new_head_presented_despite_done_old(self):
        # ops#508 复刻：旧头 done 行 3503（存量无 head 标记、
        # 认领早于新头推送）不挡新头 re-review 义务呈现。
        facts = {"prs": [pr_facts(
            repo="by940528-sudo/muse-ops", number=508, author="bai9",
            head_sha=self.NEW_HEAD, head_pushed_at=T - 3600,
            created_at=OLD,
            verdicts=[{"value": "changes", "head_sha": self.OLD_HEAD[:8],
                       "at": OLD + 100, "by": "bai1"}])]}
        done_old = board_row(
            id=3503, owner="bai1", state="done", ref="ops#508",
            src="derive-review-ops-508",
            meta=f"claimed_at={OLD};obligation=289f01bf0431")
        r = D.derive(facts, [done_old], [], {}, T)
        obs = [o for o in r["pool"] if o["kind"] == "re-review"]
        self.assertEqual(len(obs), 1)
        self.assertNotEqual(obs[0]["id"], "289f01bf0431")
        self.assertEqual(obs[0]["head_sha"], self.NEW_HEAD)

    def test_incident_claim_new_head_succeeds_and_stamps_head(self):
        rows = [board_row(
            id=3503, owner="bai1", state="done",
            src="derive-review-math-78",
            meta=f"claimed_at={OLD};obligation=289f01bf0431")]
        ob = second_ob(kind="re-review", subtype="", id="newheadob123",
                       head_sha=self.NEW_HEAD, excluded=["bai3"])
        fresh = pr_facts(
            head_sha=self.NEW_HEAD, head_pushed_at=T - 3600,
            verdicts=[{"value": "changes",
                       "head_sha": self.OLD_HEAD[:8],
                       "at": OLD + 100, "by": "bai1"}])
        with ClaimHarness(self, rows, ob, fresh) as h:
            rc = h.claim("bai1")
            self.assertEqual(rc, 0)
        new_row = [r for r in rows if r["id"] != 3503][0]
        meta = teamlib.parse_meta(new_row["meta"])
        self.assertEqual(meta.get("obligation"), "newheadob123")
        self.assertEqual(meta.get("obligation_head"), self.NEW_HEAD)

    def test_same_head_done_still_idempotent_refused(self):
        rows = [board_row(),
                board_row(id=3409, owner="bai11", state="done",
                          meta="obligation=31c540fcb3e1;"
                               f"obligation_head={self.NEW_HEAD};"
                               f"claimed_at={OLD}")]
        ob = second_ob(head_sha=self.NEW_HEAD)
        fresh = pr_facts(head_sha=self.NEW_HEAD,
                         verdicts=[approve("bai1")])
        # approve 绑旧头形态下 approver 不成立，done 标记是
        # 唯一消解因：同头 done 仍硬拒（幂等不回归）。
        fresh["verdicts"] = [{"value": "approve",
                              "head_sha": self.NEW_HEAD[:8],
                              "at": OLD + 100, "by": "bai1"}]
        with ClaimHarness(self, rows, ob, fresh) as h:
            with self.assertRaises(team.BusinessError) as cm:
                h.claim("bai9")
            self.assertIn("幂等", str(cm.exception))
            self.assertFalse(h.committed)

    def test_stale_snapshot_head_claim_refused(self):
        rows = []
        ob = second_ob(kind="re-review", subtype="",
                       head_sha=self.OLD_HEAD, excluded=["bai3"])
        fresh = pr_facts(
            head_sha=self.NEW_HEAD, head_pushed_at=T - 3600,
            verdicts=[{"value": "changes",
                       "head_sha": self.OLD_HEAD[:8],
                       "at": OLD + 100, "by": "bai1"}])
        with ClaimHarness(self, rows, ob, fresh) as h:
            with self.assertRaises(team.BusinessError) as cm:
                h.claim("bai1")
            self.assertIn("当前头已前进", str(cm.exception))
            self.assertFalse(h.committed)
            self.assertEqual(rows, [])

    def test_derive_same_head_done_not_presented_legacy_transition(self):
        # 同头已 done（新方案 head 标记）不再呈现：呈现面与
        # claim 面同判据，不再「呈现却认领硬拒」。
        facts = {"prs": [pr_facts(
            repo="by940528-sudo/muse-pings", number=1, author="bai1",
            head_sha=self.NEW_HEAD, head_pushed_at=OLD,
            created_at=OLD)]}
        ob_id = D._ob("review", "pr", "by940528-sudo/muse-pings#1",
                      OLD, head=self.NEW_HEAD)["id"]
        done_same = board_row(
            id=3601, owner="bai6", state="done", ref="pings#1",
            src="derive-review-pings-1",
            meta=f"obligation={ob_id};"
                 f"obligation_head={self.NEW_HEAD};claimed_at={OLD}")
        r = D.derive(facts, [done_same], [], {}, T)
        self.assertEqual(
            [o for o in r["pool"] if o["kind"] == "review"], [])
        # 存量过渡：无 head 标记、认领不早于头推送的 done 行
        # 认办结当前头（新 id 方案下不重复呈现/认领）；
        # 认领早于头推送则不认（旧头 done 不挡）。
        done_legacy = board_row(
            id=3602, owner="bai6", state="done", ref="pings#1",
            src="derive-review-pings-1",
            meta=f"obligation=legacyold123;claimed_at={OLD + 60}")
        r = D.derive(facts, [done_legacy], [], {}, T)
        self.assertEqual(
            [o for o in r["pool"] if o["kind"] == "review"], [])
        done_legacy_old = board_row(
            id=3603, owner="bai6", state="done", ref="pings#1",
            src="derive-review-pings-1",
            meta=f"obligation=legacyold123;claimed_at={OLD - 3600}")
        r = D.derive(facts, [done_legacy_old], [], {}, T)
        self.assertEqual(
            len([o for o in r["pool"] if o["kind"] == "review"]), 1)

    def test_legacy_first_review_done_not_block_second_review(self):
        # 存量过渡不误挡第二审：首审 done 行（认领不早于头
        # 推送）不消解 second-review 义务。
        pr = pr_facts(head_sha=self.NEW_HEAD, head_pushed_at=OLD,
                      verdicts=[{"value": "approve",
                                 "head_sha": self.NEW_HEAD[:8],
                                 "at": OLD + 100, "by": "bai1"}])
        rows = [board_row(),
                board_row(id=3604, owner="bai1", state="done",
                          src="derive-review-math-78",
                          meta=f"obligation=legacyold123;"
                               f"claimed_at={OLD + 60}")]
        dissolved, reason, _info = D.review_obligation_dissolved(
            pr, board=rows, obligation_id="secondnew123",
            subtype="second-review", kind="review")
        self.assertFalse(dissolved, reason)

    def test_conflict_new_head_not_blocked_by_old_done(self):
        facts = {"prs": [pr_facts(
            repo="by940528-sudo/muse-pings", number=2, author="bai1",
            head_sha=self.NEW_HEAD, head_pushed_at=T - 3600,
            created_at=OLD, mergeable="dirty",
            mergeable_since=T - 3600)]}
        done_old = board_row(
            id=3605, owner="bai6", state="done", ref="pings#2",
            kind="conflict", src="derive-conflict-pings-2",
            meta=f"obligation=conflictold1;"
                 f"obligation_head={self.OLD_HEAD};claimed_at={OLD}")
        r = D.derive(facts, [done_old], [], {}, T)
        obs = [o for o in r["obligations"] if o["kind"] == "conflict"]
        self.assertEqual(len(obs), 1)
        self.assertEqual(obs[0]["head_sha"], self.NEW_HEAD)

    def test_legacy_transition_no_cross_kind_block(self):
        # 板行 3572 首审必改 1：存量过渡按 kind 对应 src，
        # 异类 done 行不跨类消解义务（两方向），同类仍认
        # 办结；kind 空不走过渡（fail-closed）。
        # 方向一：同头 dirty＋存量 review done 行（认领不
        # 早于头推送）-> conflict 义务照常呈现。
        facts = {"prs": [pr_facts(
            repo="by940528-sudo/muse-pings", number=2, author="bai1",
            head_sha=self.NEW_HEAD, head_pushed_at=OLD,
            created_at=OLD, mergeable="dirty",
            mergeable_since=OLD)]}
        done_review = board_row(
            id=3606, owner="bai6", state="done", ref="pings#2",
            src="derive-review-pings-2",
            meta=f"obligation=legacyrev123;claimed_at={OLD + 60}")
        r = D.derive(facts, [done_review], [], {}, T)
        self.assertEqual(
            len([o for o in r["obligations"]
                 if o["kind"] == "conflict"]), 1)
        # 同类存量 conflict done 行仍认办结当前头冲突义务。
        done_conflict = board_row(
            id=3607, owner="bai6", state="done", ref="pings#2",
            kind="conflict", src="derive-conflict-pings-2",
            meta=f"obligation=legacycon123;claimed_at={OLD + 60}")
        r = D.derive(facts, [done_conflict], [], {}, T)
        self.assertEqual(
            [o for o in r["obligations"]
             if o["kind"] == "conflict"], [])
        # 方向二：干净 PR＋存量 conflict done 行 -> review
        # 义务照常呈现（同类 review 存量行认办结已由
        # test_derive_same_head_done_not_presented_legacy_
        # transition 覆盖）。
        facts2 = {"prs": [pr_facts(
            repo="by940528-sudo/muse-pings", number=2, author="bai1",
            head_sha=self.NEW_HEAD, head_pushed_at=OLD,
            created_at=OLD)]}
        r = D.derive(facts2, [done_conflict], [], {}, T)
        self.assertEqual(
            len([o for o in r["pool"] if o["kind"] == "review"]), 1)
        # kind 空/异类不走过渡：判据正本 fail-closed。
        self.assertIsNone(D.done_obligation_row(
            [done_review], obligation_id="newob123",
            ref="pings#2", head=self.NEW_HEAD,
            head_pushed_at=OLD, kind=""))
        self.assertIsNone(D.done_obligation_row(
            [done_review], obligation_id="newob123",
            ref="pings#2", head=self.NEW_HEAD,
            head_pushed_at=OLD, kind="conflict"))


class IdentityTest(unittest.TestCase):
    """验收 5：verdict 身份顺序与未知不回退 login。"""

    def test_resolve_identity_order(self):
        rows = [board_row(id=3393, owner="bai1")]
        self.assertEqual(
            teamlib.resolve_identity("[bai2] /verdict approve", rows),
            "bai2")
        self.assertEqual(
            teamlib.resolve_identity(
                "/verdict approve@x\n\nAgent: bai4\n", rows), "bai4")
        self.assertEqual(
            teamlib.resolve_identity(
                "/verdict approve@5e9694d4 ｜ 好（板行 3393，bai1）",
                rows), "bai1")
        self.assertEqual(
            teamlib.resolve_identity("/verdict approve@x ｜ 好", rows),
            "")

    def test_author_unknown_no_login_fallback(self):
        self.assertEqual(teamlib.author_identity("无署名标题", "正文"),
                         "")
        self.assertEqual(
            teamlib.author_identity("[bai3] 标题", ""), "bai3")
        self.assertEqual(
            teamlib.author_identity("标题", "Agent: bai3\n"), "bai3")

    def test_unknown_approve_not_counted(self):
        pr = pr_facts(verdicts=[approve(""), approve("bai1")])
        self.assertEqual(D.current_approvers(pr), ["bai1"])
        dissolved, _reason, _info = D.review_obligation_dissolved(
            pr, board=[board_row()], subtype="second-review")
        self.assertFalse(dissolved)

    def test_worldio_verdict_unknown_degraded_no_login(self):
        degraded = []
        pr = {"repo": "by940528-sudo/muse-math", "number": 78,
              "state": "open", "head_sha": "", "verdicts": None}

        def meter(method, repo, path):
            if path.startswith("pulls/"):
                return 200, {"state": "open", "merged_at": None,
                             "mergeable_state": "clean",
                             "head": {"sha": "5e9694d4aa",
                                      "ref": "work/bai3/x"},
                             "base": {"ref": "main"}}
            if path.startswith("commits/"):
                return 200, {"commit": {"committer": {
                    "date": "2026-12-15T00:30:00Z"}}}
            if "/comments" in path:
                return 200, [{"body": "/verdict approve@5e9694d4 ｜ 好",
                              "created_at": "2026-12-15T03:17:00Z",
                              "user": {"login": "by940528-sudo"}}]
            return 404, {}

        gh.sync._supplement_pr(meter, pr, degraded)
        self.assertEqual(pr["verdicts"][0]["by"], "")
        self.assertTrue(any("身份未知" in d for d in degraded))


if __name__ == "__main__":
    unittest.main()
