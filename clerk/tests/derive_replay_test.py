#!/usr/bin/env python3
"""derive 独立正确性回放验收门（by940528-sudo/muse-ops#646，
终稿第 29 条）。

期望来自行为契约与真实事故/历史形态的人工标注（用例集
derive_replay_cases.json，每例带 source 出处），不来自旧文员
落行、也不来自 derive 自身输出——旧「与文员一致率」影子对比门
已同批退役，分母含文员陈旧/重复行、依赖成环。
本门离线运行：逐例把标注输入喂 derive 纯函数，义务投影集与
期望精确相等，任一不等即红；不设观察窗、无等待期。

输入约定：时刻写 "@"（=NOW）/"@-7200"/"@+3600" 相对偏移，
字符串内嵌同形态 token 亦展开（meta claimed_at 等）；prs/
issues/board/contracts 条目与下方默认模板合并，标注只写与
默认不同的字段。默认跑两轮（第二轮 prev=第一轮 state）以越过
出现防抖并产出 actions；steps 用例逐级喂输入、末级比期望
（防抖/消解类）。投影只钉行为面（kind/subtype/target/
assignee/pool/excluded/suspended/dissolving/broadcast 与
actions/relay），不钉 evidence/command 措辞（EXP-0011）。

用法：python3 clerk/tests/derive_replay_test.py [-v]
"""
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import derive as D  # noqa: E402

NOW = 1_800_000_000
CASES_PATH = os.path.join(HERE, "derive_replay_cases.json")

_PR = {"repo": "by940528-sudo/muse-pings", "number": 1,
       "state": "open", "merged_at": None, "base_ref": "main",
       "head_sha": "abc1234def", "author": "bai1",
       "created_at": "@-7200", "head_pushed_at": "@-7200",
       "mergeable": "clean", "verdicts": [], "changed_files": []}
_ISSUE = {"repo": "by940528-sudo/muse-ops", "number": 10,
          "state": "open", "created_at": "@-7200",
          "author": "bai0", "title": "工单", "body": ""}
_ROW = {"owner": "pool", "state": "ready", "ref": "",
        "title": "板行", "updated": "@-7200", "lease_until": 0,
        "blocked_by": [], "kind": "", "src": "", "meta": "",
        "branch": "", "wo": "", "gen": 1, "due": 0}
_CONTRACT = {"repo": "by940528-sudo/muse-ops", "number": 10,
             "needs": [], "close_when": []}

_AT = re.compile(r"@([+-]\d+)?")


def expand(obj):
    """相对时刻展开："@"->NOW、"@-7200"->NOW-7200（整串成 int，
    内嵌 token 替换为 epoch 文本）。"""
    if isinstance(obj, dict):
        return {k: expand(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [expand(v) for v in obj]
    if isinstance(obj, str):
        if _AT.fullmatch(obj):
            return NOW + int(obj[1:] or 0)
        return _AT.sub(
            lambda m: str(NOW + int(m.group(1) or 0)), obj)
    return obj


def _merged(template, items):
    return [expand({**template, **item}) for item in items or []]


def run_input(inp, prev):
    facts_in = inp.get("facts") or {}
    facts = {"prs": _merged(_PR, facts_in.get("prs")),
             "issues": _merged(_ISSUE, facts_in.get("issues")),
             "branches": expand(facts_in.get("branches") or [])}
    return D.derive(
        facts, _merged(_ROW, inp.get("board")),
        _merged(_CONTRACT, inp.get("contracts")),
        expand(inp.get("heartbeats") or {}), NOW, prev,
        auto_close_mode=inp.get("auto_close_mode", "A"),
        archived_rows=_merged(_ROW, inp.get("archived_rows")))


def run_case(case):
    if case.get("steps"):
        prev, result = None, None
        for step in case["steps"]:
            result = run_input(step, prev)
            prev = result["state"]
        return result
    prev, result = None, None
    for _ in range(case.get("rounds", 2)):
        result = run_input(case.get("input") or {}, prev)
        prev = result["state"]
    return result


def project_obligation(ob):
    return {"kind": ob["kind"], "subtype": ob.get("subtype") or "",
            "target": f"{ob['target']['type']}:{ob['target']['ref']}",
            "assignee": ob.get("assignee"), "pool": bool(ob["pool"]),
            "excluded": list(ob.get("excluded") or []),
            "suspended": bool(ob.get("suspended")),
            "dissolving": bool(ob.get("dissolving")),
            "broadcast": bool(ob.get("broadcast"))}


_OB_DEFAULT = {"subtype": "", "assignee": None, "pool": False,
               "excluded": [], "suspended": False,
               "dissolving": False, "broadcast": False}


def _sort_key(ob):
    return (ob["kind"], ob["subtype"], ob["target"],
            ob["assignee"] or "")


def project(result):
    obs = sorted((project_obligation(o)
                  for o in result["obligations"]), key=_sort_key)
    actions = sorted(
        ({k: a.get(k) for k in ("kind", "ref", "row", "from_owner")
          if a.get(k) is not None} for a in result["actions"]),
        key=lambda a: (a["kind"], str(a.get("ref") or a.get("row"))))
    return {"obligations": obs, "actions": actions,
            "relay": sorted(r["ref"] for r in result["relay"])}


def expected(case):
    exp = case.get("expect") or {}
    obs = sorted(({**_OB_DEFAULT, **o}
                  for o in exp.get("obligations") or []),
                 key=_sort_key)
    return {"obligations": obs,
            "actions": exp.get("actions") or [],
            "relay": exp.get("relay") or []}


def load_cases():
    with open(CASES_PATH, encoding="utf-8") as f:
        return json.load(f)["cases"]


class DeriveReplayGateTest(unittest.TestCase):
    """逐例精确相等：任一义务多/少/字段不等即红。"""

    def test_replay_cases(self):
        for case in load_cases():
            with self.subTest(case=case["id"]):
                result = run_case(case)
                self.assertEqual(
                    project(result), expected(case),
                    f"回放用例 {case['id']}（{case['title']}）"
                    f"derive 输出与人工标注期望不等；"
                    f"出处：{case['source']}")
                # 呈现面与义务面同判据：pool/inbox 必须恰为期望
                # 义务的 pool/assignee 投影（挂起与消解不呈现）。
                exp_obs = expected(case)["obligations"]
                self.assertEqual(
                    sorted(f"{o['target']['type']}:{o['target']['ref']}"
                           f"/{o['kind']}/{o.get('subtype') or ''}"
                           for o in result["pool"]),
                    sorted(f"{o['target']}/{o['kind']}/{o['subtype']}"
                           for o in exp_obs
                           if o["pool"] and not o["suspended"]
                           and not o["dissolving"]))
                self.assertEqual(
                    sorted(result["inbox"]),
                    sorted({o["assignee"] for o in exp_obs
                            if o["assignee"] and not o["suspended"]
                            and not o["dissolving"]}))


class ReplayCoverageTest(unittest.TestCase):
    """用例集自身完整性：数量、出处、类别与义务 kind 全覆盖，
    防用例集悄悄缩水后门禁空转。"""

    def test_case_set_shape(self):
        cases = load_cases()
        self.assertTrue(30 <= len(cases) <= 50,
                        f"用例数 {len(cases)} 不在 30–50")
        ids = [c["id"] for c in cases]
        self.assertEqual(len(ids), len(set(ids)), "用例 id 重复")
        for c in cases:
            self.assertTrue(c.get("source"), f"{c['id']} 缺 source")
            self.assertTrue(c.get("category"),
                            f"{c['id']} 缺 category")
        categories = {c["category"] for c in cases}
        for required in ("approve后待复核", "返工新头",
                         "PR合入后销行", "冲突转池", "跨仓PR"):
            self.assertIn(required, categories)
        kinds = {o["kind"] for c in cases
                 for o in (c.get("expect") or {})
                 .get("obligations") or []}
        self.assertEqual(
            kinds,
            {"work", "review", "rework", "re-review", "unblock",
             "close", "decide", "stale-lease", "conflict",
             "degraded"})


if __name__ == "__main__":
    unittest.main()
