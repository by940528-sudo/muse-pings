#!/usr/bin/env python3
"""shadow_diff — Phase 1 影子对比逐日 diff（by940528-sudo/muse-ops#296，
设计 §9 Phase 1 任务 4）。

把影子义务（world 分支 inbox/*.json 中 kind ∈ review/rework/re-review）
与文员实际落行（world.json 内 board 快照的审查/返工行）按
(kind, PR 全 ref) 对齐，算一致率 = 命中 / 并集，并把差异逐条列出供
归因（影子错/文员错/口径差）。本脚本只判读与呈现，不落行、不关单；
归因结论由认领者在单内逐类确认后留档，脚本给的只是候选提示。

文员行分类口径（与现行 clerk 落行形态对齐）：
- kind=review 且 src 含 rereview 或标题以 [复审] 开头 -> re-review
- kind=review 其余 -> review（标题 [复核] 是机制类大件复核，影子无此
  义务类型，单列标口径差候选，不计入分母）
- 标题以 [返工] 开头或 src 以 xrepo-verdict- 开头 -> rework；但
  src 以 clerk-ci- 开头的 CI 返工行是 check_green 类义务（Phase 5
  by940528-sudo/muse-ops#312），derive 审查链不派此类，单列口径差
  不计入分母（2026-12-13 解卡核查实证：by940528-sudo/muse-pings#96 三条 CI 返工行
  被误计为影子漏派）
- 影子 review 且 subtype=merge-ready 是「approve 后审查者合入」义务，
  文员侧对应 [复核] 行或无行直接合入，无同名审行可对，单列口径差
  不计入分母（实证：by940528-sudo/muse-ops#353、by940528-sudo/muse-ops#381 approve 后影子 merge-ready
  被误计为影子有·文员无）
- [审催]/[催] 等 check 行是催办不是义务本体，不计
- 样本量提示：并集 <20 键时单个差异即低于 95%，率须连同归因判读
同一 PR 多条同 kind 行（如手工兜底与文员自动行并存）按一键计，
行号全列并标重复候选。

用法：
  python3 shadow_diff.py --world-dir <world 分支 checkout 目录>
      [--actions-minutes N] [--rest-note TEXT]
  输出 markdown 报告到 stdout；逐日留档进 metrics/。
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

KINDS = ("review", "rework", "re-review")
SHORT_REPO = {
    "ops": "by940528-sudo/muse-ops",
    "pings": "by940528-sudo/muse-pings",
    "trpg": "by940528-sudo/TRPG-muse",
    "btc": "by940528-sudo/muse-btc",
    "exp": "by940528-sudo/muse-exp",
    "math": "by940528-sudo/muse-math",
}


def full_ref(ref):
    """板行短 ref（ops#296）-> 全 ref；已是全 ref 或不可解析原样返回。"""
    if not ref or "#" not in ref:
        return ref or ""
    short, num = ref.rsplit("#", 1)
    if short in SHORT_REPO and num.isdigit():
        return f"{SHORT_REPO[short]}#{num}"
    return ref


def classify_board_row(row):
    """文员板行 -> (kind, flag)；非审查链行返回 (None, '')。
    flag 非空表示口径差行（'复核'/'CI返工'，不计分母）。"""
    if row.get("state") == "done":
        return None, ""
    title = row.get("title") or ""
    src = row.get("src") or ""
    if src.startswith("clerk-ci-"):
        return "rework", "CI返工"
    if title.startswith("[返工]") or src.startswith("xrepo-verdict-"):
        return "rework", ""
    if row.get("kind") == "review":
        if "rereview" in src or title.startswith("[复审]"):
            return "re-review", ""
        if title.startswith("[复核]"):
            return "review", "复核"
        return "review", ""
    return None, ""


_TITLE_PR = re.compile(
    r"(muse-ops|muse-pings|TRPG-muse|muse-btc|muse-exp|muse-math)"
    r" PR #(\d+)")


def row_pr_ref(row):
    """板行目标 PR 全 ref：标题明写 <仓> PR #N 时以标题为准（返工行
    ref 常挂工单号，如 ref=ops#346 而目标是 muse-ops PR #356），
    否则用行 ref 短名展开。"""
    m = _TITLE_PR.search(row.get("title") or "")
    if m:
        return f"by940528-sudo/{m.group(1)}#{m.group(2)}"
    return full_ref(row.get("ref") or "")


def board_keys(board):
    """-> ({(kind, ref): [行号...]}, [(行号, ref, flag)] 口径差行单列)"""
    keys, caliber = {}, []
    for row in board:
        kind, flag = classify_board_row(row)
        if kind is None:
            continue
        ref = row_pr_ref(row)
        if flag:
            caliber.append((row.get("id"), ref, flag))
            continue
        keys.setdefault((kind, ref), []).append(row.get("id"))
    return keys, caliber


def shadow_keys(obligations):
    """影子义务 -> ({(kind, ref): [义务 id...]},
    [(义务 id, ref)] merge-ready 口径差单列)，只取审查链三类。"""
    keys, caliber = {}, []
    for ob in obligations:
        if ob.get("kind") not in KINDS:
            continue
        ref = (ob.get("target") or {}).get("ref") or ""
        if ob.get("subtype") == "merge-ready":
            caliber.append((ob.get("id"), ref))
            continue
        keys.setdefault((ob["kind"], ref), []).append(ob.get("id"))
    return keys, caliber


def diff(shadow, board):
    """-> dict(matched, shadow_only, board_only, rate)。
    rate = |交集| / |并集|；并集为空时 rate=None（无样本不报率）。"""
    s, b = set(shadow), set(board)
    union = s | b
    return {
        "matched": sorted(s & b),
        "shadow_only": sorted(s - b),
        "board_only": sorted(b - s),
        "rate": (len(s & b) / len(union)) if union else None,
    }


def load_world(world_dir):
    with open(os.path.join(world_dir, "world.json"), encoding="utf-8") as f:
        world = json.load(f)
    obligations = []
    inbox = os.path.join(world_dir, "inbox")
    for name in sorted(os.listdir(inbox)):
        if not name.endswith(".json"):
            continue
        with open(os.path.join(inbox, name), encoding="utf-8") as f:
            obligations.extend(json.load(f).get("obligations", []))
    return world, obligations


def render(world, obligations, actions_minutes=None, rest_note=""):
    bkeys, bcaliber = board_keys(world.get("board", []))
    skeys, scaliber = shadow_keys(obligations)
    d = diff(skeys, bkeys)
    gen = world.get("generated_at")
    when = (datetime.fromtimestamp(gen, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ") if gen else "unknown")
    rate = "无样本" if d["rate"] is None else f"{d['rate']:.1%}"
    lines = [
        f"影子快照 generated_at={when}（world.json）；"
        f"审查链影子义务 {len(skeys)} 键、文员落行 {len(bkeys)} 键、"
        f"命中 {len(d['matched'])}、一致率（命中/并集）{rate}。",
        "",
        "| 类别 | kind | PR | 证据 | 归因候选（认领者确认） |",
        "|---|---|---|---|---|",
    ]
    for kind, ref in d["matched"]:
        rows = ",".join(str(i) for i in bkeys[(kind, ref)])
        dup = "；同键多行，重复落行候选" if len(bkeys[(kind, ref)]) > 1 else ""
        lines.append(f"| 命中 | {kind} | {ref} | 板行 {rows} | —{dup} |")
    for kind, ref in d["shadow_only"]:
        lines.append(
            f"| 影子有·文员无 | {kind} | {ref} | 影子义务 "
            f"{','.join(str(i) for i in skeys[(kind, ref)])} | "
            "文员漏落行 / 影子误派 / 口径差，逐条核 PR 现况 |")
    for kind, ref in d["board_only"]:
        rows = ",".join(str(i) for i in bkeys[(kind, ref)])
        lines.append(
            f"| 文员有·影子无 | {kind} | {ref} | 板行 {rows} | "
            "影子漏派（种子窗口外/防抖未满）/ 文员陈旧行 / 口径差，"
            "逐条核 PR 现况 |")
    for rid, ref, flag in bcaliber:
        why = ("[复核] 机制类大件复核，影子无此义务类型"
               if flag == "复核" else
               "CI 返工行属 check_green 类，derive 审查链不派此类")
        kind = "review" if flag == "复核" else "rework"
        lines.append(
            f"| 口径差（不计分母） | {kind} | {ref} | 板行 {rid} | {why} |")
    for oid, ref in scaliber:
        lines.append(
            f"| 口径差（不计分母） | review | {ref} | 影子义务 {oid} | "
            "merge-ready：approve 后审查者合入，文员侧对应 [复核] 行"
            "或无行直接合入 |")
    union = len(d["matched"]) + len(d["shadow_only"]) + len(d["board_only"])
    if 0 < union < 20:
        lines += ["", f"样本量提示：并集 {union} 键 <20，单个差异即把"
                  f"一致率压到 {(union - 1) / union:.1%}，95% 门槛在"
                  "小样本下等价于零差异；验收判读须连同逐条归因看，"
                  "不能只看率。"]
    rest = (world.get("rest") or {}).get("total")
    lines += ["", f"本轮影子 REST 请求数（world.json rest.total）={rest}；"
              f"{rest_note or '逐日 REST 与 Phase 0 基线对比在验收帖汇总。'}"]
    if actions_minutes is not None:
        lines.append(f"Actions 分钟数（调用方实测填入）={actions_minutes}，"
                     "与设计 §7 基线（双腿约 200 分钟/日）对比。")
    return "\n".join(lines) + "\n", d


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--world-dir", required=True,
                    help="world 分支 checkout 目录（含 world.json 与 inbox/）")
    ap.add_argument("--actions-minutes", type=float, default=None)
    ap.add_argument("--rest-note", default="")
    args = ap.parse_args(argv)
    world, obligations = load_world(args.world_dir)
    text, _ = render(world, obligations, args.actions_minutes,
                     args.rest_note)
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
