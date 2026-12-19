#!/usr/bin/env python3
"""mech_gates — 两道机械门禁（by940528-sudo/muse-ops#643）。

① board schema lint：board/*.tsv 列数/枚举/文件名＝id，仓根散落
   *.tsv（行文件放错位置）一并报红。
② 体量门：函数 ≤120 行、文件 ≤1000 行；存量超标进灰名单
   （gates/size_baseline.json）只许缩不许增——基线集合比对、
   不比总数（EXP-0014）：名单外新超标红，名单内变长红，变短
   须同批把基线降到实测值（棘轮），已达标/已消失条目未删红；
   CI 另传 base 分支基线，抬高基线或新增条目红。

统计口径：文件行数＝物理行数；函数行数＝def 行到末行（含空行、
注释、嵌套函数体，嵌套函数另行单独计）。扫描范围：仓根 *.py、
clerk/*.py、rules/*.py、reconciler/*.py、.github/scripts/*.py、gates/*.py 与 team（无扩展名
入口）；clerk/tests 不在体量门范围（门禁对象是运行时代码），
board-archive 不在 schema lint 范围（存量旧列数行，单据范围
为 board/**）。
检测放本工具与测试，生产代码不为此加判断。
"""
import ast
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import schema  # noqa: E402  板行形状唯一正本：BOARD_HDR/ROW_KINDS/MEMBER_SHAPE

FUNC_LIMIT = 120
FILE_LIMIT = 1000
ROW_STATES = ("ready", "doing", "done")
BASELINE_NAME = os.path.join("gates", "size_baseline.json")
# 灰名单条目搬家/改名登记（ops#653）：函数身份随搬家延续，base
# 比对时旧键翻译为新键，数值仍只许缩——搬家不算新超标、也不许
# 借搬家抬高。新增搬家同批在此登记旧->新。
BASELINE_RENAMES = {
    "functions": {
        "clerk/clerk_actions.py:plan_merged_verdict_audit":
            "reconciler/xrepo.py:reconcile_merged_verdict_audit",
        "clerk/clerk_actions.py:plan_ops_issue_coverage":
            "reconciler/misc.py:reconcile_ops_issue_coverage",
        "clerk/clerk_actions.py:plan_slash_scan":
            "reconciler/commands.py:reconcile_slash_scan",
        "clerk/clerk_actions.py:plan_xrepo_reconcile":
            "reconciler/misc.py:reconcile_xrepo",
        "clerk/clerk_actions.py:plan_xrepo_rounds":
            "reconciler/xrepo.py:reconcile_xrepo_rounds",
        "clerk/clerk_actions.py:plan_xrepo_verdict_rows":
            "reconciler/xrepo.py:reconcile_xrepo_verdict_rows",
        "clerk/clerk_routing.py:_plan_inner":
            "reconciler/entry.py:_reconcile_inner",
        "clerk/clerk_routing.py:main": "reconciler/entry.py:main",
        "inbox.py:build_shadow": "inbox.py:build_world",
    },
    "files": {},
}
# 灰名单条目合并登记（ops#661 板行 4575）：多旧文件并成一新文件时，
# base 比对上限＝各前身基线（不在灰名单的前身按登记实测行数）之和，
# 合并后总量只许缩、此后按新条目棘轮；借合并抬高总量仍红。
# 前身值 None＝取 base 基线值。新增合并同批在此登记。
BASELINE_MERGES = {
    "files": {
        "schema.py": {"facts.py": None, "boardsnap.py": 76,
                      "boardhist.py": 388},
    },
}
SCAN_GLOBS = ("*.py", "clerk/*.py", "gh/*.py", "rules/*.py",
              "reconciler/*.py",
              ".github/scripts/*.py", "gates/*.py")
SCAN_FILES = ("team",)


# ---------- ① board schema lint ----------

def lint_board_text(filename, text):
    """单个 board 行文件（文件名＋全文）-> 错误列表，空＝合规。"""
    errs = []
    m = re.fullmatch(r"(\d+)\.tsv", filename)
    if not m:
        return [f"{filename}: 文件名须为 <id>.tsv"]
    lines = text.splitlines()
    if len(lines) != 2:
        return [f"{filename}: 须恰好 2 行（表头＋行），实测 {len(lines)} 行"]
    if lines[0] != schema.BOARD_HDR:
        errs.append(f"{filename}: 表头与 schema.BOARD_HDR 不符")
    cols = lines[1].split("\t")
    names = schema.BOARD_HDR.split("\t")
    if len(cols) != len(names):
        errs.append(f"{filename}: 列数须 {len(names)}，实测 {len(cols)}")
        return errs
    row = dict(zip(names, cols))
    if row["id"] != m.group(1):
        errs.append(f"{filename}: 文件名 id {m.group(1)} != 行内 id {row['id']}")
    if row["owner"] != "pool" and not re.fullmatch(schema.MEMBER_SHAPE,
                                                  row["owner"]):
        errs.append(f"{filename}: owner 枚举非法 {row['owner']!r}"
                    "（须 pool 或 bai<数字>）")
    if row["state"] not in ROW_STATES:
        errs.append(f"{filename}: state 枚举非法 {row['state']!r}"
                    f"（须 {'/'.join(ROW_STATES)}）")
    if row["kind"] and row["kind"] not in schema.ROW_KINDS:
        errs.append(f"{filename}: kind 枚举非法 {row['kind']!r}"
                    f"（须空或 {'/'.join(schema.ROW_KINDS)}）")
    if not row["gen"].isdigit() or int(row["gen"]) < 1:
        errs.append(f"{filename}: gen 须正整数，实测 {row['gen']!r}")
    for col in ("lease_until", "updated", "due"):
        if row[col] and not row[col].isdigit():
            errs.append(f"{filename}: {col} 须空或非负整数，"
                        f"实测 {row[col]!r}")
    if not row["title"].strip():
        errs.append(f"{filename}: title 不许空")
    return errs


def lint_board(root):
    """仓根 -> board/** schema 错误列表（含仓根散落 .tsv）。"""
    errs = []
    for path in sorted(glob.glob(os.path.join(root, "*.tsv"))):
        errs.append(f"{os.path.basename(path)}: 行文件放错位置，"
                    "须在 board/ 下")
    board = os.path.join(root, "board")
    for path in sorted(glob.glob(os.path.join(board, "*"))):
        name = os.path.basename(path)
        if not os.path.isfile(path):
            errs.append(f"board/{name}: board/ 下不许有子目录")
            continue
        with open(path, encoding="utf-8") as fh:
            errs += [f"board/{e}" for e in lint_board_text(name, fh.read())]
    return errs


# ---------- ② 体量门 ----------

def _func_sizes(tree):
    """AST -> {限定名: 行数}；同名重复定义取最大（身份不带行号，
    防漂移误伤，EXP-0014）。"""
    out = {}

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual = prefix + child.name
                size = child.end_lineno - child.lineno + 1
                out[qual] = max(out.get(qual, 0), size)
                walk(child, qual + ".")
            elif isinstance(child, ast.ClassDef):
                walk(child, prefix + child.name + ".")
            else:
                walk(child, prefix)

    walk(tree, "")
    return out


def measure_sizes(root):
    """仓根 -> {"files": {相对路径: 行数},
    "functions": {"<相对路径>:<限定名>": 行数}}，只含超标项。"""
    rels = set(SCAN_FILES)
    for pat in SCAN_GLOBS:
        for path in glob.glob(os.path.join(root, pat)):
            rels.add(os.path.relpath(path, root))
    files, funcs = {}, {}
    for rel in sorted(rels):
        if not os.path.isfile(os.path.join(root, rel)):
            continue
        with open(os.path.join(root, rel), encoding="utf-8") as fh:
            src = fh.read()
        n = len(src.splitlines())
        if n > FILE_LIMIT:
            files[rel] = n
        for qual, size in _func_sizes(ast.parse(src, rel)).items():
            if size > FUNC_LIMIT:
                funcs[f"{rel}:{qual}"] = size
    return {"files": files, "functions": funcs}


def check_sizes(measured, baseline, base_baseline=None):
    """实测超标集 vs 灰名单基线 -> 错误列表，空＝通过。

    baseline/base_baseline 形如 measure_sizes 返回。base_baseline
    为 base 分支基线：相对它抬高数值或新增条目即红（防同批改
    基线放行变长）。"""
    errs = []
    for kind, limit in (("files", FILE_LIMIT), ("functions", FUNC_LIMIT)):
        cur, base = measured[kind], baseline.get(kind, {})
        for key in sorted(set(cur) | set(base)):
            if key not in base:
                errs.append(f"体量门 {key}: {cur[key]} 行超 {limit}，"
                            "不在灰名单（新超标须拆小，不许进名单）")
            elif key not in cur:
                errs.append(f"体量门 {key}: 已达标/消失，"
                            "须同批从灰名单删行")
            elif cur[key] > base[key]:
                errs.append(f"体量门 {key}: 灰名单内变长 "
                            f"{base[key]} -> {cur[key]}，只许缩")
            elif cur[key] < base[key]:
                errs.append(f"体量门 {key}: 已缩 {base[key]} -> "
                            f"{cur[key]}，须同批把基线降到实测值"
                            "（--write-baseline）")
        if base_baseline is not None:
            renames = BASELINE_RENAMES.get(kind, {})
            old = {renames.get(k, k): v
                   for k, v in base_baseline.get(kind, {}).items()}
            merges = BASELINE_MERGES.get(kind, {})
            for key in sorted(base):
                if key in merges:
                    cap = sum(old.get(src, size or 0)
                              for src, size in merges[key].items())
                    if base[key] > cap:
                        errs.append(f"体量门 {key}: 基线被抬高 "
                                    f"合并上限 {cap} -> {base[key]}，不许")
                elif key not in old:
                    errs.append(f"体量门 {key}: 灰名单新增条目不许"
                                "（存量基线只许变小）")
                elif base[key] > old[key]:
                    errs.append(f"体量门 {key}: 基线被抬高 "
                                f"{old[key]} -> {base[key]}，不许")
    return errs


def load_baseline(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main(argv):
    root = "."
    base_baseline = None
    write = False
    it = iter(argv)
    for arg in it:
        if arg == "--root":
            root = next(it)
        elif arg == "--base-baseline":
            base_baseline = load_baseline(next(it))
        elif arg == "--write-baseline":
            write = True
        else:
            print(f"未知参数 {arg}", file=sys.stderr)
            return 2
    if write:
        path = os.path.join(root, BASELINE_NAME)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(measure_sizes(root), fh, ensure_ascii=False,
                      indent=1, sort_keys=True)
            fh.write("\n")
        print(f"基线已写 {path}")
        return 0
    errs = lint_board(root)
    errs += check_sizes(measure_sizes(root),
                        load_baseline(os.path.join(root, BASELINE_NAME)),
                        base_baseline)
    for e in errs:
        print(e)
    print(f"mech_gates: {'红 ' + str(len(errs)) + ' 项' if errs else '绿'}")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
