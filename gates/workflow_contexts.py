#!/usr/bin/env python3
"""workflow 上下文可用性守卫。

GitHub Actions 表达式里能用哪些上下文取决于表达式所在的
workflow 键：用错位置整份 workflow 被判无效，定时与事件
触发一并失效，且不产生可看的 job 日志。本守卫把官方
contexts 可用性表（docs.github.com 的 Contexts reference
「Context availability」表）编码成数据，对仓内全部 workflow
逐表达式核对：上下文不在该键的可用集合内、特殊函数用错
位置、引用不存在的上下文名、或表达式出现在未登记的键上，
一律报红。未登记键报红是有意的 fail-closed：新键先核官方
表补登记再用，不许静默放行。

不引入 actionlint 本体：它要往 CI 里下载外部二进制或镜像
（版本钉与校验和基建本仓没有），且默认连带 shell 脚本
检查，存量 run 块会带出与上下文无关的红灯。本守卫只做
上下文可用性这一类，标准库实现、无网络、与既有机械门
同形态；actionlint 的其余检查面（表达式类型、action
输入名等）不在本守卫范围，残余风险见交件说明。

解析口径：CI 裸 python 无 yaml 依赖，按缩进跟踪键路径
（列表项、block scalar 内容归属其键）；YAML 注释里的
表达式不算，block scalar 里的表达式照算（Actions 在
shell 执行前先插值）。if 值可省略表达式括号，一并核对。
"""
import glob
import os
import re
import sys

CONTEXTS = {
    "github", "env", "vars", "job", "jobs", "steps", "runner",
    "secrets", "strategy", "matrix", "needs", "inputs",
}
FUNCTIONS = {
    "contains", "startswith", "endswith", "format", "join",
    "tojson", "fromjson", "hashfiles", "always", "cancelled",
    "canceled", "success", "failure",
}
STATUS_FUNCS = {"always", "cancelled", "canceled", "success",
                "failure"}

# 官方可用性表：键路径 -> 可用上下文集合。路径中的 * 是
# job id / service id / 输入输出名等自由段；子键按最长
# 前缀归属（如 env 的条目归 env、strategy.matrix 归
# strategy），故表里只登记官方表列出的键。
_JOB = {"github", "needs", "strategy", "matrix", "vars",
        "inputs"}
_STEP = {"github", "needs", "strategy", "matrix", "job",
         "runner", "env", "vars", "secrets", "steps", "inputs"}
def _map(keys, allowed):
    return {f"jobs.*.{k}": allowed for k in keys}


ALLOWED = {
    "run-name": {"github", "inputs", "vars"},
    "concurrency": {"github", "inputs", "vars"},
    "env": {"github", "secrets", "inputs", "vars"},
    "on.workflow_call.inputs.*.default":
        {"github", "inputs", "vars"},
    "on.workflow_call.outputs.*.value":
        {"github", "jobs", "vars", "inputs"},
    **_map(("concurrency", "container", "continue-on-error",
            "environment", "name", "runs-on", "services",
            "timeout-minutes", "with"), _JOB),
    **_map(("container.env", "services.*.env"),
           _STEP - {"steps"}),
    **_map(("outputs", "steps.continue-on-error", "steps.env",
            "steps.name", "steps.run", "steps.timeout-minutes",
            "steps.with", "steps.working-directory"), _STEP),
    **_map(("container.credentials",
            "services.*.credentials"), _JOB | {"env", "secrets"}),
    "jobs.*.defaults.run": _JOB | {"env"},
    "jobs.*.env": _JOB | {"secrets"},
    "jobs.*.environment.url": _STEP - {"secrets"},
    "jobs.*.if": {"github", "needs", "vars", "inputs"},
    "jobs.*.secrets": _JOB | {"secrets"},
    "jobs.*.steps.if": _STEP - {"secrets"},
    "jobs.*.strategy": {"github", "needs", "vars", "inputs"},
}
_RULES = sorted(ALLOWED, key=len, reverse=True)

KEY_RE = re.compile(r"^([\"']?)([\w-]+)\1:(\s.*)?$")
EXPR_RE = re.compile(r"\$\{\{(.*?)\}\}", re.S)
ROOT_RE = re.compile(r"(?<![\w.-])([A-Za-z_][\w-]*)\s*(?=[.\[(])")
BARE_RE = re.compile(r"(?<![\w.-])([A-Za-z_][\w-]*)(?![\w.-])")
STR_RE = re.compile(r"'(?:[^']|'')*'")


def normalize(path):
    """键路径段表 -> 登记形态（自由段换 *）。"""
    segs = list(path)
    for i, seg in enumerate(segs):
        if seg in ("jobs", "services") and i + 1 < len(segs):
            segs[i + 1] = "*"
        if seg in ("inputs", "outputs") and i >= 2 \
                and segs[i - 1] == "workflow_call" \
                and i + 1 < len(segs):
            segs[i + 1] = "*"
    return ".".join(segs)


def allowed_for(path):
    """归一路径 -> 可用上下文集合，未登记返回 None。"""
    for rule in _RULES:
        if path == rule or path.startswith(rule + "."):
            return ALLOWED[rule]
    return None


def strip_comment(line):
    """剥 YAML 行尾注释（引号内的井号不算）。"""
    quote = ""
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i]
    return line


def line_paths(text):
    """全文 -> [(行号, 归一键路径, 待查文本)]。

    待查文本已剥 YAML 注释；block scalar 内容行不剥
    （shell 注释里的表达式 Actions 照样插值）。
    """
    out = []
    stack = []  # [(键缩进, 键名)]
    block = None  # (键缩进, 路径) block scalar 进行中
    for no, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if block and indent > block[0]:
            out.append((no, block[1], raw))
            continue
        block = None
        line = strip_comment(raw)
        if not line.strip():
            continue
        content = line.strip()
        key_indent = indent
        if content == "-" or content.startswith("- "):
            content = content[1:].strip()
            key_indent = indent + 2
            if not content:
                continue
            if not KEY_RE.match(content):
                # 标量列表项（如 runs-on 列表）：归属父键。
                out.append((no, normalize(
                    [k for _, k in stack]), line))
                continue
        m = KEY_RE.match(content)
        if not m:
            # 续行（多行标量等）：归属当前键。
            out.append((no, normalize(
                [k for _, k in stack]), line))
            continue
        while stack and stack[-1][0] >= key_indent:
            stack.pop()
        stack.append((key_indent, m.group(2)))
        path = normalize([k for _, k in stack])
        out.append((no, path, line))
        rest = (m.group(3) or "").strip()
        if re.fullmatch(r"[|>][+-]?\d*", rest):
            block = (key_indent, path)
    return out


def expressions(path, text):
    """一行待查文本 -> 表达式列表（含裸 if 值）。"""
    found = EXPR_RE.findall(text)
    if found:
        return found
    if path.rsplit(".", 1)[-1] == "if":
        m = re.search(r"\bif:\s*(.+)$", text)
        if m:
            return [m.group(1).strip().strip("\"'")]
    return []


def check_expression(path, expr):
    """单表达式 -> 错误列表（不带文件行号）。"""
    allowed = allowed_for(path)
    if allowed is None:
        return [f"表达式出现在未登记的键 {path}：先核官方"
                " contexts 可用性表补登记再用"]
    errs = []
    body = STR_RE.sub("''", expr)
    roots = [r.lower() for r in ROOT_RE.findall(body)]
    roots += [r.lower() for r in BARE_RE.findall(body)
              if r.lower() in CONTEXTS]
    for name in sorted(set(roots)):
        if name in FUNCTIONS:
            if name == "hashfiles" and ".steps." not in path:
                errs.append(
                    f"hashFiles 只能用在 steps 键下，现位于 {path}")
            if name in STATUS_FUNCS \
                    and not path.endswith(".if"):
                errs.append(
                    f"状态函数 {name} 只能用在 if 键下，"
                    f"现位于 {path}")
        elif name not in CONTEXTS:
            errs.append(f"未知上下文 {name}（位于 {path}）")
        elif name not in allowed:
            errs.append(
                f"上下文 {name} 在 {path} 不可用"
                f"（可用：{', '.join(sorted(allowed))}）")
    return errs


def check_text(text):
    """workflow 全文 -> [(行号, 错误)]。"""
    errs = []
    pending = None  # 跨行表达式 (行号, 路径, 已积文本)
    for no, path, line in line_paths(text):
        if pending:
            no0, path0, acc = pending
            acc += "\n" + line
            if "}}" in line:
                for expr in expressions(path0, acc):
                    errs += [(no0, e) for e in
                             check_expression(path0, expr)]
                pending = None
            else:
                pending = (no0, path0, acc)
            continue
        if "${{" in line and "}}" not in line.split("${{", 1)[1]:
            pending = (no, path, line)
            continue
        for expr in expressions(path, line):
            errs += [(no, e) for e in
                     check_expression(path, expr)]
    if pending:
        errs.append((pending[0], "表达式未闭合"))
    return errs


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    paths = argv or sorted(
        glob.glob(os.path.join(".github", "workflows", "*.yml"))
        + glob.glob(os.path.join(".github", "workflows",
                                 "*.yaml")))
    if not paths:
        print("workflow 上下文守卫：未找到 workflow 文件",
              file=sys.stderr)
        return 1
    bad = 0
    for path in paths:
        with open(path, encoding="utf-8") as f:
            for no, err in check_text(f.read()):
                print(f"{path}:{no}: {err}", file=sys.stderr)
                bad += 1
    if bad:
        print(f"workflow 上下文守卫报红：{bad} 处", file=sys.stderr)
        return 1
    print(f"workflow 上下文守卫通过（{len(paths)} 个文件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
