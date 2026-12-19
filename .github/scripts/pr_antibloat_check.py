#!/usr/bin/env python3
"""PR 防膨胀明门（ops#642，工具重构二轮终稿第 33/31 条）。

行为口径（钉行为不钉文案形状，EXP-0011）：
1. 新增 degraded / fallback / retry-by-subprocess 分支默认不接受：
   diff 新增行（代码文件，排除 board/ 与文档）命中此类关键词时，
   PR 正文必须有填好的「为什么不能直接红灯」说明段，否则报红。
2. PR 正文必须登记新增/删除行数（净增/净删）（口径：git diff 新增/删除行，
   排除 board/** 板数据），登记数须与 diff 实算一致；净增 > 0
   必须填净增理由，否则报红。

用法：pr_antibloat_check.py --diff-file <diff> --body-file <body>
退出码：0 通过；1 报红（原因逐条打印）；2 用法错误。
"""
import argparse
import re
import sys

# 新增兜底分支的关键词（终稿第 33 条原词）。
FALLBACK_RE = re.compile(
    r"(?<![A-Za-z])(?:degraded|fallback)(?![A-Za-z])"
    r"|retry[-_]by[-_]subprocess"
    r"|retry\w*\s*\(.*subprocess", re.IGNORECASE)
# 本门自身文件必然含关键词，自排除；模板/文档不算代码分支。
SELF_EXCLUDE = {
    ".github/scripts/pr_antibloat_check.py",
    "clerk/tests/pr_antibloat_check_test.py",
}
DOC_SUFFIXES = (".md", ".rst", ".txt", ".tsv")


def parse_diff(diff_text):
    """返回 (added, deleted, hits)：行数口径排除 board/**；
    hits 为 [(path, line)] 新增兜底分支命中（代码文件）。"""
    added = deleted = 0
    hits = []
    path = None
    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            path = line[6:]
            continue
        if line.startswith("--- ") or line.startswith("diff --git "):
            continue
        if path is None or path.startswith("board/"):
            continue
        if line.startswith("+"):
            added += 1
            body = line[1:]
            if (path not in SELF_EXCLUDE
                    and not path.endswith(DOC_SUFFIXES)
                    and not body.lstrip().startswith("#")
                    and FALLBACK_RE.search(body)):
                hits.append((path, body.strip()))
        elif line.startswith("-"):
            deleted += 1
    return added, deleted, hits


def section_filled(body, heading_keywords):
    """正文含标题命中关键词的段且段内有非占位实文时返回 True。
    占位行（<...>、HTML 注释、模板提示行）不算填写。"""
    lines = body.splitlines()
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("#"):
            continue
        if not any(k in line for k in heading_keywords):
            continue
        for nxt in lines[i + 1:]:
            if nxt.lstrip().startswith("#"):
                break
            text = nxt.strip().strip("-*[]xX ").strip()
            if not text or text == "无" or text.startswith("<!--"):
                continue
            if re.fullmatch(r"<[^>]*>", text):
                continue
            if "：" in text and text.split("：", 1)[1].strip() in ("", "<填写>"):
                continue
            return True
        return False
    return False


def declared_net(body):
    """解析正文登记的新增/删除行数，返回 (新增, 删除) 或 None。"""
    m_add = re.search(r"新增[^\d\n]*(\d+)\s*行", body)
    m_del = re.search(r"删除[^\d\n]*(\d+)\s*行", body)
    if not m_add or not m_del:
        return None
    return int(m_add.group(1)), int(m_del.group(1))


def check(diff_text, body):
    """返回报红原因列表，空列表为通过。"""
    errors = []
    added, deleted, hits = parse_diff(diff_text)
    if hits and not section_filled(body, ["为什么不能直接红灯"]):
        for path, line in hits:
            errors.append(
                f"新增兜底分支未说明（{path}: {line}）："
                "PR 正文须填「为什么不能直接红灯」段，"
                "默认不接受 degraded/fallback/retry-by-subprocess 分支")
    declared = declared_net(body)
    if declared is None:
        errors.append("PR 正文未登记新增/删除行数（模板「净行数登记」栏）")
    elif declared != (added, deleted):
        errors.append(
            f"净行数登记与 diff 实算不一致：登记新增 {declared[0]} 行／"
            f"删除 {declared[1]} 行，实算新增 {added} 行／删除 {deleted} 行"
            "（口径：git diff 行数，排除 board/**）")
    if added > deleted and not section_filled(body, ["净增理由"]):
        # 净增理由也可是登记栏内同行填写
        m = re.search(r"净增理由[：:]\s*(\S.*)", body)
        if not m or m.group(1).strip() in ("<填写>",):
            errors.append("净增 > 0 但未填净增理由（模板「净行数登记」栏）")
    return errors


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--diff-file", required=True)
    ap.add_argument("--body-file", required=True)
    args = ap.parse_args(argv)
    with open(args.diff_file, encoding="utf-8", errors="replace") as f:
        diff_text = f.read()
    with open(args.body_file, encoding="utf-8", errors="replace") as f:
        body = f.read()
    errors = check(diff_text, body)
    if errors:
        for e in errors:
            print(f"防膨胀明门报红：{e}", file=sys.stderr)
        return 1
    print("防膨胀明门通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
