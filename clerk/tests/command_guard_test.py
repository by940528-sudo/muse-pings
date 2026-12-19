#!/usr/bin/env python3
"""命令评论与 team CLI 共用 guard/apply 夹具（终稿第 13 条，
by940528-sudo/muse-ops#657）。

验收：①同一动作经评论与 CLI 两入口 guard 判读一致（成对夹具：
每例评论正文与 CLI 参数同义，decision+code 必须相等）；
②同一评论 id 重复投递只生效一次（apply 落盘后重投 noop，
CLI 带同一 idem 键同样 noop）；③评论侧旧门禁实现零命中
（handler/entry 不再自带授权/署名/幂等判读）；④既有测试绿
由全集运行承重。

用法：python3 clerk/tests/command_guard_test.py [-v]
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(HERE, ".."))
import store  # noqa: E402
import teamlib  # noqa: E402
from reconciler.apply import ActionApplier  # noqa: E402
from reconciler.commands import apply_command, cli_command  # noqa: E402
from rules.command import (  # noqa: E402
    command_from_cli, command_from_comment, guard_command,
)

NOW = 1_800_000_000
OLD = NOW - 7200


def row(**kw):
    r = {"id": 10, "owner": "bai7", "state": "doing", "blocked_by": [],
         "lease_until": NOW + 3600, "gen": 2, "ref": "ops#657",
         "title": "施工", "updated": OLD, "kind": "work", "src": "",
         "due": "", "holder": "bai7/abc", "meta": ""}
    r.update(kw)
    return r


def board():
    return [row(),
            row(id=11, owner="bai5", ref="ops#657", title="另一行"),
            row(id=12, owner="bai7", ref="pings#99", kind="review",
                title="[审] PR #99")]


def ev(body, cid=501, repo="muse-ops", number=657, is_pr=False,
       assoc="OWNER"):
    return {"repo": repo, "number": number, "body": body,
            "comment_id": cid, "is_pr": is_pr,
            "author_association": assoc,
            "author_login": "by940528-sudo", "thread_body": "",
            "pr_head": ""}


# 成对夹具：(例名, 评论事件, CLI (name, actor, ref, args, kw),
# 期望 (decision, code))。评论与 CLI 同义输入必须同判读。
PAIRS = [
    ("ask-allow", ev("[bai7] /ask @bai5 请确认接口"),
     ("ask", "bai7", "ops#657",
      {"target": "bai5", "request": "请确认接口", "default": None,
       "deadline_sec": 14400}, {}), ("allow", "ok")),
    ("ask-bad-target", ev("[bai7] /ask @mallory 请确认接口"),
     ("ask", "bai7", "ops#657",
      {"target": "mallory", "request": "请确认接口", "default": None,
       "deadline_sec": 14400}, {}), ("noop", "bad-target")),
    ("blocked-allow", ev("[bai7] /blocked 4567 ｜ 到期改派"),
     ("blocked", "bai7", "ops#657",
      {"object": "4567", "action": "到期改派"}, {}), ("allow", "ok")),
    ("blocked-no-action", ev("[bai7] /blocked 4567"),
     ("blocked", "bai7", "ops#657",
      {"object": "4567", "action": None}, {}),
     ("needs-human", "blocked-no-action")),
    ("hold-allow", ev("[bai7] /hold 等上游接口"),
     ("hold", "bai7", "ops#657", {"reason": "等上游接口"}, {}),
     ("allow", "ok")),
    ("hold-no-reason", ev("[bai7] /hold"),
     ("hold", "bai7", "ops#657", {"reason": ""}, {}),
     ("needs-human", "hold-no-reason")),
    ("hold-no-row", ev("[bai3] /hold 原因"),
     ("hold", "bai3", "ops#657", {"reason": "原因"}, {}),
     ("noop", "no-row")),
    ("ready-no-held", ev("[bai7] /ready"),
     ("ready", "bai7", "ops#657", {}, {}), ("noop", "no-row")),
    ("done-allow", ev("[bai7] /done human:接口确认"),
     ("done", "bai7", "ops#657",
      {"who": "bai7", "item": "接口确认"}, {}), ("allow", "ok")),
    ("done-not-actor", ev("[bai7] /done human:bai5:接口确认"),
     ("done", "bai7", "ops#657",
      {"who": "bai5", "item": "接口确认"}, {}),
     ("noop", "not-authorized-actor")),
    ("handoff-allow", ev("[bai7] /handoff @bai5 断点在 guard"),
     ("handoff", "bai7", "ops#657",
      {"target": "bai5", "note": "断点在 guard"}, {}),
     ("allow", "ok")),
    ("handoff-self", ev("[bai7] /handoff @bai7 说明"),
     ("handoff", "bai7", "ops#657",
      {"target": "bai7", "note": "说明"}, {}),
     ("noop", "bad-target")),
    ("handoff-no-note", ev("[bai7] /handoff @bai5"),
     ("handoff", "bai7", "ops#657",
      {"target": "bai5", "note": None}, {}),
     ("needs-human", "handoff-no-note")),
    ("close-allow", ev("[bai7] /close 已完成"),
     ("close", "bai7", "ops#657", {"reason": "已完成"}, {}),
     ("allow", "ok")),
    ("verdict-allow",
     ev("[bai7] /verdict approve ｜ 审查通过", repo="muse-pings",
        number=99, is_pr=True),
     ("verdict", "bai7", "pings#99",
      {"action": "approve", "sha": None, "reason": "审查通过"},
      {"is_pr": True}), ("allow", "ok")),
    ("verdict-not-reviewer",
     ev("[bai5] /verdict approve ｜ 审查通过", repo="muse-pings",
        number=99, is_pr=True),
     ("verdict", "bai5", "pings#99",
      {"action": "approve", "sha": None, "reason": "审查通过"},
      {"is_pr": True}), ("noop", "not-reviewer")),
    ("verdict-no-reason",
     ev("[bai7] /verdict changes", repo="muse-pings", number=99,
        is_pr=True),
     ("verdict", "bai7", "pings#99",
      {"action": "changes", "sha": None, "reason": ""},
      {"is_pr": True}), ("needs-human", "verdict-no-reason")),
    ("round-allow",
     ev("[bai7] /round 异议往返", repo="muse-pings", number=99,
        is_pr=True),
     ("round", "bai7", "pings#99", {"event": "异议往返"},
      {"is_pr": True}), ("allow", "ok")),
    ("round-not-party",
     ev("[bai5] /round 异议往返", repo="muse-pings", number=99,
        is_pr=True),
     ("round", "bai5", "pings#99", {"event": "异议往返"},
      {"is_pr": True}), ("noop", "not-party")),
]


class PairedGuardTest(unittest.TestCase):
    def test_comment_and_cli_guard_agree(self):
        for name, event, cli, expected in PAIRS:
            with self.subTest(case=name):
                rows = board()
                v_comment = guard_command(
                    command_from_comment(event), rows, NOW)
                cname, actor, ref, args, kw = cli
                v_cli = guard_command(
                    command_from_cli(cname, actor, ref, args, **kw),
                    rows, NOW)
                self.assertEqual(
                    (v_comment["decision"], v_comment["code"]),
                    expected)
                self.assertEqual(
                    (v_cli["decision"], v_cli["code"]), expected)

    def test_unauthorized_both_entrances(self):
        rows = board()
        v = guard_command(command_from_comment(
            ev("[bai7] /hold 原因", assoc="NONE")), rows, NOW)
        self.assertEqual((v["decision"], v["code"]),
                         ("noop", "unauthorized"))
        v = guard_command(command_from_cli(
            "hold", "mallory", "ops#657", {"reason": "原因"}),
            rows, NOW)
        self.assertEqual((v["decision"], v["code"]),
                         ("noop", "unauthorized"))


class IdempotentApplyTest(unittest.TestCase):
    def _applier(self, rows):
        files = {f"board/{r['id']}.tsv": teamlib.dump_row(r)
                 for r in rows}
        backend = store.FakeBackend(files=files)
        applier = ActionApplier(store.Store(backend))
        shas = {p: store.blob_sha(t) for p, t in files.items()}
        return backend, applier, shas

    def test_same_comment_id_applies_once(self):
        rows = board()
        backend, applier, shas = self._applier(rows)
        event = ev("[bai7] /hold 等上游接口", cid=501)
        acts, result = apply_command(
            command_from_comment(event), rows, shas, NOW,
            applier=applier)
        self.assertEqual([a["kind"] for a in acts], ["hold-row"])
        self.assertEqual(result["written"], [10])
        writes_after_first = len(backend.writes)
        # 同一评论 id 重复投递：guard 凭 meta.hold_src 短路 noop，
        # 不再落盘。
        acts2, result2 = apply_command(
            command_from_comment(event), result["rows"], shas,
            NOW + 60, applier=applier)
        self.assertEqual([a["kind"] for a in acts2], ["noop"])
        self.assertEqual(result2["written"], [])
        self.assertEqual(len(backend.writes), writes_after_first)
        # CLI 带同一 idem 键（c501）同判 noop：两入口同一幂等空间。
        acts3, _ = apply_command(
            command_from_cli("hold", "bai7", "ops#657",
                             {"reason": "等上游接口"},
                             idem_key="c501"),
            result["rows"], shas, NOW + 120, applier=applier)
        self.assertEqual([a["kind"] for a in acts3], ["noop"])


class CliVerdictParseTest(unittest.TestCase):
    def test_verdict_branch_parses_without_name_error(self):
        # 回归（板行 5143）：cli_command verdict 分支用 re.fullmatch
        # 解析 approve[@sha]，模块漏 import re 时整条 CLI 入口
        # NameError。空板面下合法 verdict 走 guard noop（rc=1、
        # 派生驱动提示），非法文本走格式提示，均不得抛异常。
        import contextlib
        import io

        def run(text):
            vals = {k: None for k in (
                "--target", "--request", "--default",
                "--deadline-sec", "--object", "--action", "--who",
                "--reason", "--idem", "--pr-head")}
            vals["--ref"] = "pings#299"
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = cli_command(
                    "bai11", ["command", "verdict", text], vals, True,
                    lambda: ([], {}, {}, {}),
                    store.Store(store.FakeBackend(files={})),
                    set(), NOW)
            return rc, out.getvalue()

        rc, out = run("approve@7032f086")
        self.assertEqual(rc, 1)
        self.assertIn("派生驱动", out)
        rc, out = run("bogus")
        self.assertEqual(rc, 1)
        self.assertIn("格式无法解析", out)


class OldGateZeroHitTest(unittest.TestCase):
    def test_comment_side_gates_only_in_guard(self):
        # 评论侧旧门禁实现零命中：handler/entry 不再自带授权、署名、
        # 格式、幂等、当事人判读（判据只住 rules/command.py 与
        # rules/predicates.py 的 event_authorized 单点）。
        banned = ("event_authorized", "parse_command_signer",
                  "_cmd_seen", "done_human_authorized", "parse_ask",
                  "parse_blocked", "parse_handoff", "parse_verdict",
                  "rounds_srcs", "_needs_human_src",
                  "_src_already_built")
        for rel in ("reconciler/commands.py", "reconciler/review.py",
                    "reconciler/entry.py", "reconciler/close.py"):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                text = f.read()
            for token in banned:
                self.assertNotIn(token, text, f"{rel} 残留旧门禁 {token}")


if __name__ == "__main__":
    unittest.main()
