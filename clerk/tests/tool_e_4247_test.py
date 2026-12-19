#!/usr/bin/env python3
"""工具-E 拦停现场打包夹具（by940528-sudo/muse-ops#593 板行 4247，
方案 §3-E）。钉行为契约（EXP-0011）：打包字段与传入的远端读回行
一致、标题永不入件、令牌形态不出现在打包件、缺待执行动作响亮
失败、help/登记表同步。"""
import importlib.machinery
import importlib.util
import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
sys.path.insert(0, ROOT)
import wakebrief  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "team_mod_tool_e", os.path.join(ROOT, "team"))
_spec = importlib.util.spec_from_loader("team_mod_tool_e", _loader)
team = importlib.util.module_from_spec(_spec)
_loader.exec_module(team)

NOW = 1_797_582_801
TITLE = "祈使句标题不得入件-4247"


def doing_row(**kw):
    base = {"id": 4247, "owner": "bai12", "state": "doing",
            "blocked_by": "", "lease_until": "1797586382", "gen": 2,
            "ref": "ops#593", "title": TITLE, "updated": "1797582801",
            "kind": "", "src": "", "due": "",
            "holder": "bai12/bai12-20261218-1730",
            "meta": "design=https%3A%2F%2Fexample.invalid%2Fplan;"
                    "dispatched=1797582801",
            "branch": "", "next": "", "wo": ""}
    base.update(kw)
    return base


class HandoffPackTest(unittest.TestCase):
    def pack(self, row=None, **kw):
        kw.setdefault("actions", ["推分支 work/bai12/tool-e-handoff"])
        return wakebrief.handoff_pack(
            row or doing_row(), "bai12", "bai12-20261218-1730",
            packed_at=NOW, **kw)

    def test_fields_match_readback_row(self):
        # 验收①：打包字段与远端 board tsv 读回值一致（夹具行即读回值）
        p = self.pack()
        r = p["row"]
        self.assertEqual(
            (r["id"], r["owner"], r["gen"], r["state"], r["holder"],
             r["lease_until"], r["ref"]),
            (4247, "bai12", 2, "doing", "bai12/bai12-20261218-1730",
             "1797586382", "ops#593"))
        self.assertEqual(r["ref_full"], "by940528-sudo/muse-ops#593")
        self.assertEqual(
            r["ref_url"],
            "https://github.com/by940528-sudo/muse-ops/issues/593")
        self.assertEqual(p["session"], "bai12-20261218-1730")
        self.assertEqual(p["packed_by"], "bai12")
        text = "\n".join(wakebrief.fmt_handoff(p))
        for frag in ("owner=bai12", "gen=2", "state=doing",
                     "holder=bai12/bai12-20261218-1730",
                     "lease_until=1797586382",
                     "by940528-sudo/muse-ops#593"):
            self.assertIn(frag, text)

    def test_title_never_in_pack(self):
        p = self.pack(tried=["已试 git fetch 读回"],
                      files=["team", "wakebrief.py"])
        self.assertNotIn(TITLE, str(p))
        self.assertNotIn(TITLE, "\n".join(wakebrief.fmt_handoff(p)))
        self.assertTrue(p["title_excluded"])

    def test_no_token_shapes_in_pack(self):
        # 验收②：调用者填入的令牌形态一律脱敏，整件无令牌形态
        secrets = ["ghp_" + "a" * 36,
                   "github_pat_" + "B" * 30,
                   "sk-ant-" + "c" * 24,
                   "xoxb-" + "1" * 12,
                   "AKIA" + "D" * 16,
                   "Bearer " + "e" * 24,
                   "-----BEGIN RSA PRIVATE KEY-----"]
        p = self.pack(actions=["动作含 " + s for s in secrets],
                      tried=["已试 " + secrets[0]])
        blob = str(p) + "\n".join(wakebrief.fmt_handoff(p))
        for s in secrets:
            self.assertNotIn(s, blob)
        self.assertIsNone(wakebrief.TOKEN_SHAPE_RE.search(blob))
        self.assertEqual(p["redactions"], len(secrets) + 1)
        self.assertIn(wakebrief.REDACTED, blob)

    def test_commit_sha_not_redacted(self):
        sha = "0170ed717ab2705a3312124056afc8e0cbad191b"
        p = self.pack(actions=[f"核头提交 {sha}"])
        self.assertIn(sha, p["actions"][0])
        self.assertEqual(p["redactions"], 0)

    def test_empty_actions_fail_fast(self):
        with self.assertRaises(ValueError):
            wakebrief.handoff_pack(doing_row(), "bai12", "s", [],
                                   packed_at=NOW)
        with self.assertRaises(ValueError):
            wakebrief.handoff_pack(doing_row(), "bai12", "s", ["  "],
                                   packed_at=NOW)

    def test_unparseable_ref_presented_raw(self):
        p = self.pack(row=doing_row(ref="外仓#9"))
        self.assertEqual(p["row"]["ref_full"], "外仓#9")
        self.assertEqual(p["row"]["ref_url"], "")
        self.assertIn("未归一", "\n".join(wakebrief.fmt_handoff(p)))

    def test_archived_row_marked(self):
        p = wakebrief.handoff_pack(doing_row(state="done"), "bai12",
                                   "s", ["动作"], packed_at=NOW,
                                   archived=True)
        self.assertTrue(p["row"]["archived"])
        self.assertIn("已归档", "\n".join(wakebrief.fmt_handoff(p)))


class HandoffCliTest(unittest.TestCase):
    def test_registered_and_help_synced(self):
        # 验收③：help 与登记表同步（子命令清单含 handoff 用法）
        self.assertIn("handoff", team.COMMANDS)
        self.assertTrue(team.COMMANDS["handoff"].usage)
        self.assertTrue(
            team.COMMANDS["handoff"].usage.startswith("team handoff "))
        rc, args, _g = team.COMMANDS.cli_guard(["handoff", "--help"])
        self.assertEqual(rc, 0)
        rc, _a, _g = team.COMMANDS.cli_guard(["handoff", "--bogus", "--as",
                                      "bai12"])
        self.assertEqual(rc, 2)
        rc, args, globals_ = team.COMMANDS.cli_guard(
            ["handoff", "4247", "--action", "推分支",
             "--tried", "fetch", "--json", "--as", "bai12"])
        self.assertIsNone(rc)
        self.assertEqual(globals_["as"], "bai12")
        self.assertIn("--action", args)


if __name__ == "__main__":
    unittest.main()
