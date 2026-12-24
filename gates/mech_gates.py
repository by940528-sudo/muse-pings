#!/usr/bin/env python3
"""mech_gates — 四道机械门禁（出处见 rules.registry）。

① board schema lint：board/*.tsv 列数/枚举/文件名＝id，仓根散落
   *.tsv（行文件放错位置）一并报红。
② 体量门：函数 ≤120 行、文件 ≤1000 行；存量超标进灰名单
   （gates/size_baseline.json）只许缩不许增——基线集合比对、
   不比总数（EXP-0014）：名单外新超标红，名单内变长红，变短
   须同批把基线降到实测值（棘轮），已达标/已消失条目未删红；
   CI 另传 base 分支基线，抬高基线或新增条目红。
③ 注释出处门：生产代码注释与 docstring 不再写单号/板行号
   （出处写 rules.registry 的 since 字段，事故复盘写
   docs/incidents/）；存量进灰名单
   （gates/comment_baseline.json）只许缩不许增——条目身份＝
   文件＋命中行内容哈希（不带行号防漂移，EXP-0014）：名单外
   新增命中红，已清理未删基线红，CI 另传 base 基线、相对
   它新增条目或抬高计数红。触碰灰名单行即须同批清掉出处，
   改字保留出处等于新增条目。字符串字面量（用户可见文案、
   模板）不在本门范围，只查注释与 docstring。

统计口径：文件行数＝物理行数；函数行数＝def 行到末行（含空行、
注释、嵌套函数体，嵌套函数另行单独计）。扫描范围：仓根 *.py、
clerk/*.py、rules/*.py、reconciler/*.py、.github/scripts/*.py、gates/*.py 与 team（无扩展名
入口），注释出处门另加 gh/*.py；clerk/tests 不在门禁范围
（门禁对象是运行时代码）；board-archive 不在 schema lint 范围（存量旧列数行，单据范围
为 board/**）。
④ 等待功能禁令门：等待不合法、不许用时间挂活，预期等待
   功能已删且禁止复活——生产代码与模板出现其标记即红，
   仅 team 内已删除拒绝桩行与参数登记行豁免（拒绝入口
   本身不是功能）。受阻只认 blocked_by 指具体承接行。
检测放本工具与测试，生产代码不为此加判断。
"""
import ast
import glob
import hashlib
import io
import json
import os
import re
import sys
import tokenize

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import schema  # noqa: E402  板行形状唯一正本：BOARD_HDR/ROW_KINDS/MEMBER_SHAPE

FUNC_LIMIT = 120
FILE_LIMIT = 1000
ROW_STATES = ("ready", "doing", "done")
BASELINE_NAME = os.path.join("gates", "size_baseline.json")
COMMENT_BASELINE_NAME = os.path.join(
    "gates", "comment_baseline.json")
# 灰名单条目搬家/改名登记：函数身份随搬家延续，base
# 比对时旧键翻译为新键，数值仍只许缩——搬家不算新超标、也不许
# 借搬家抬高。新增搬家同批在此登记旧->新。
BASELINE_RENAMES = {
    "functions": {
        "clerk/clerk_actions.py:plan_merged_verdict_audit":
            "reconciler/xrepo.py:reconcile_merged_verdict_audit",
        "reconciler/xrepo.py:reconcile_merged_verdict_audit":
            "reconciler/mergeaudit.py:reconcile_merged_verdict_audit",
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
# 灰名单条目合并登记：多旧文件并成一新文件时，
# base 比对上限＝各前身基线（不在灰名单的前身按登记实测行数）之和，
# 合并后总量只许缩、此后按新条目棘轮；借合并抬高总量仍红。
# 前身值 None＝取 base 基线值。新增合并同批在此登记。
# 合并已落 base（新条目已在 base 基线里）时上限改取该条目
# 本身棘轮——再按前身之和算会把已合入的存量误判抬高，
# 使此后每个 PR 与 main 自身恒红。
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
                    cap = old[key] if key in old else sum(
                        old.get(src, size or 0)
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


# ---------- ③ 注释出处门 ----------

COMMENT_SCAN_GLOBS = SCAN_GLOBS + ("gh/*.py",)
# 注释灰名单合并登记：多旧文件并成一新文件时，base 比对时
# 前身条目翻译到新文件、计数上限＝各前身之和，只许缩——
# 搬家不算新增、借合并新增条目或抬高计数仍红（同体量门
# BASELINE_MERGES 口径）。新增合并同批在此登记。
COMMENT_BASELINE_MERGES = {
    "schema.py": ("facts.py", "boardsnap.py", "boardhist.py"),
    "render.py": ("teamquery.py", "wakebrief.py"),
    # 合入审计簇自跨仓对账文件拆出：存量注释条目随函数搬家，
    # 上限为原文件条目集，不借搬家新增。
    "reconciler/mergeaudit.py": ("reconciler/xrepo.py",),
}
# 单号/板行号形态：ops 井号数字、仓名井号数字、裸井号数字、
# 板行加数字。井号前须非词字符，防颜色码与锚点误伤。
COMMENT_REF_RE = re.compile(
    r"(?<![\w#])(?:ops#\d+|muse-ops#\d+|muse-pings#\d+|#\d+)"
    r"|板行\s*\d+")


def comment_ref_lines(src):
    """源码 -> 含单号/板行号的注释与 docstring 行（归一空白）。"""
    out = []
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            out.append(tok.string)
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, (ast.Module, ast.FunctionDef,
                             ast.AsyncFunctionDef, ast.ClassDef)) \
                and node.body and isinstance(node.body[0], ast.Expr) \
                and isinstance(node.body[0].value, ast.Constant) \
                and isinstance(node.body[0].value.value, str):
            seg = ast.get_source_segment(src, node.body[0])
            if seg:
                out.extend(seg.splitlines())
    return [" ".join(line.split()) for line in out
            if COMMENT_REF_RE.search(line)]


def measure_comment_refs(root):
    """仓根 -> {相对路径: {命中行哈希: 计数}}，只含命中文件。"""
    rels = set(SCAN_FILES)
    for pat in COMMENT_SCAN_GLOBS:
        for path in glob.glob(os.path.join(root, pat)):
            rels.add(os.path.relpath(path, root))
    out = {}
    for rel in sorted(rels):
        if not os.path.isfile(os.path.join(root, rel)):
            continue
        with open(os.path.join(root, rel), encoding="utf-8") as fh:
            lines = comment_ref_lines(fh.read())
        if not lines:
            continue
        counts = {}
        for line in lines:
            key = hashlib.sha1(line.encode("utf-8")).hexdigest()[:12]
            counts[key] = counts.get(key, 0) + 1
        out[rel] = counts
    return out


def check_comment_refs(measured, baseline, base_baseline=None):
    """实测命中集 vs 灰名单基线 -> 错误列表，空＝通过。

    基线集合比对、不比总数：名单外新增红，已清理未删基线红；
    base_baseline 为 base 分支基线，相对它新增条目或抬高计数
    红（防同批改基线放行新增出处）。"""
    errs = []
    for rel in sorted(set(measured) | set(baseline)):
        cur, base = measured.get(rel, {}), baseline.get(rel, {})
        for key in sorted(set(cur) | set(base)):
            if key not in base:
                errs.append(
                    f"注释出处门 {rel}: 新增单号/板行号注释"
                    f"（条目 {key}），出处写 rules.registry，"
                    "不许进灰名单")
            elif key not in cur:
                errs.append(
                    f"注释出处门 {rel}: 条目 {key} 已清理，"
                    "须同批从灰名单删行")
            elif cur[key] > base[key]:
                errs.append(
                    f"注释出处门 {rel}: 条目 {key} 计数变多 "
                    f"{base[key]} -> {cur[key]}，只许缩")
            elif cur[key] < base[key]:
                errs.append(
                    f"注释出处门 {rel}: 条目 {key} 已缩 "
                    f"{base[key]} -> {cur[key]}，须同批把基线"
                    "降到实测值（--write-baseline）")
    if base_baseline is not None:
        for rel in sorted(baseline):
            old = dict(base_baseline.get(rel, {}))
            for src in COMMENT_BASELINE_MERGES.get(rel, ()):
                for key, n in base_baseline.get(src, {}).items():
                    old[key] = old.get(key, 0) + n
            for key in sorted(baseline[rel]):
                if key not in old:
                    errs.append(
                        f"注释出处门 {rel}: 灰名单新增条目 {key} "
                        "不许（存量基线只许变小）")
                elif baseline[rel][key] > old[key]:
                    errs.append(
                        f"注释出处门 {rel}: 条目 {key} 基线被抬高 "
                        f"{old[key]} -> {baseline[rel][key]}，不许")
    return errs


def dump_comment_baseline(data):
    """灰名单 -> JSON 文本，一文件一行（diff 按文件看增减）。"""
    lines = ["{"]
    items = sorted(data.items())
    for i, (rel, counts) in enumerate(items):
        comma = "," if i < len(items) - 1 else ""
        lines.append(" " + json.dumps(rel, ensure_ascii=False)
                     + ": " + json.dumps(counts, sort_keys=True)
                     + comma)
    lines.append("}")
    return "\n".join(lines) + "\n"



# 等待功能标记（拼接构造，避免本文件自命中）：功能已删，
# 任何一处重新出现即复活，门禁直接红、无灰名单。
_WAIT_TOKENS = ("expected_" + "wait", "--wait-" + "until",
                "--wait-" + "evidence", "--covers-" + "ref",
                "covers_" + "refs", "wait_" + "until",
                "wait_" + "evidence")


def check_no_wait_feature(root):
    """等待功能禁令门（出处见 rules.registry）：扫生产代码
    与模板文本，标记出现即红；team 的已删除拒绝桩行与
    value_flags 参数登记行豁免（拒绝入口不是功能）。"""
    errs = []
    pats = ("*.py", "clerk/*.py", "rules/*.py",
            "reconciler/*.py", "gates/*.py", "gh/*.py",
            "gitmonitor/*.py", "team-next-body.md", "team")
    seen = set()
    for pat in pats:
        for path in sorted(glob.glob(os.path.join(root, pat))):
            rel = os.path.relpath(path, root)
            if rel in seen or rel.startswith("clerk/tests"):
                continue
            if rel.startswith("gitmonitor/test"):
                continue
            seen.add(rel)
            with open(path, encoding="utf-8",
                      errors="replace") as fh:
                for i, line in enumerate(fh, 1):
                    if not any(t in line for t in _WAIT_TOKENS):
                        continue
                    if rel == "team" and ("已删除" in line
                                          or "value_flags" in line):
                        continue
                    if rel == "gates/mech_gates.py":
                        continue
                    errs.append(
                        f"等待功能禁令：{rel}:{i} 出现已删等待"
                        "功能标记，等待不合法、不许复活"
                        "（受阻挂 blocked_by 指具体承接行）")
    return errs


def load_baseline(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main(argv):
    root = "."
    base_baseline = None
    base_comment_baseline = None
    write = False
    it = iter(argv)
    for arg in it:
        if arg == "--root":
            root = next(it)
        elif arg == "--base-baseline":
            base_baseline = load_baseline(next(it))
        elif arg == "--base-comment-baseline":
            base_comment_baseline = load_baseline(next(it))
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
        path = os.path.join(root, COMMENT_BASELINE_NAME)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(dump_comment_baseline(
                measure_comment_refs(root)))
        print(f"基线已写 {path}")
        return 0
    errs = lint_board(root)
    errs += check_sizes(measure_sizes(root),
                        load_baseline(os.path.join(root, BASELINE_NAME)),
                        base_baseline)
    errs += check_comment_refs(
        measure_comment_refs(root),
        load_baseline(os.path.join(root, COMMENT_BASELINE_NAME)),
        base_comment_baseline)
    errs += check_no_wait_feature(root)
    for e in errs:
        print(e)
    print(f"mech_gates: {'红 ' + str(len(errs)) + ' 项' if errs else '绿'}")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
