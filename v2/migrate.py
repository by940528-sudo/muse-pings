"""存量迁移（一次性工具）：旧板面 TSV（17 列＋meta）→ 新 schema（14 列）。
用法：python3 migrate.py <旧板面目录> <输出目录>
规则（定版）：kind 四值原样、silence 整行丢弃、空 kind 记 work 并点名；
meta 只提取 capability/excluded/created_at（URL 解码），余键丢弃并统计；
其余字段直搬，created 缺失用 updated 兜底并点名；state 别的值停下报错。
产出 <id>.tsv（无表头）＋同级 MIGRATION-REPORT.md；写完用 ledger.Board
重开校验，结果记入报告，不过退出码 3。已知冲突（待裁定）：旧板面 13 行
blocked_by 是逗号多值列表，ledger 只收单个整数，derive 契约却按列表
设计；本工具直搬不截断，ledger 校验因此不过，详见报告。
"""

import os
import sys
from collections import Counter
from urllib.parse import unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ledger  # noqa: E402

KEEP_KINDS = ("work", "review", "decide", "check")
STATES = ("ready", "doing", "done")
META_KEEP = ("capability", "excluded", "created_at")
CARRY = ("id", "title", "owner", "blocked_by", "lease_until", "gen", "ref", "next", "updated")

class MigrateError(Exception):
    pass


def parse_meta(meta):
    """meta 打包串 -> (提取 dict, 丢弃键 Counter)。"""
    kept, dropped = {}, Counter()
    for part in (meta or "").split(";"):
        if not part:
            continue
        key, _, val = part.partition("=")
        if key in META_KEEP:
            kept[key] = unquote(val)
        else:
            dropped[key] += 1
    return kept, dropped


def convert(old):
    """一行旧 dict -> (新行 dict 或 None, 标记 dict)。"""
    state = old.get("state", "")
    if state not in STATES:
        raise MigrateError(f"#{old.get('id')} state 非法: {state!r}，不猜")
    kept, dropped = parse_meta(old.get("meta", ""))
    flags = {"dropped_meta": dropped}
    kind = old.get("kind", "")
    if kind == "silence":
        return None, flags
    if kind == "":
        kind, flags["kind_inferred"] = "work", True
    elif kind == "ask":
        # ask（欠一个回答）与 decide（欠一个裁定）在状态机上同形，合并
        kind, flags["kind_inferred"] = "decide", True
    elif kind not in KEEP_KINDS:
        raise MigrateError(f"#{old.get('id')} kind 未知: {kind!r}，不猜")
    created = kept.get("created_at") or ""
    if not created:
        created, flags["created_fallback"] = old.get("updated", ""), True
    row = {k: old.get(k, "") for k in CARRY}
    # blocked_by 在新 schema 是 id 列表；旧值是逗号字符串，
    # 必须解析成 int 列表——原样搬字符串会被 serialize 逐字拆开
    raw_bb = old.get("blocked_by", "") or ""
    try:
        row["blocked_by"] = [int(x) for x in raw_bb.split(",") if x.strip()]
    except ValueError:
        raise MigrateError(
            f"#{old.get('id')} blocked_by 无法解析: {raw_bb!r}，不猜")
    row.update(kind=kind, state=state, created=created,
               capability=kept.get("capability", ""),
               excluded=kept.get("excluded", ""))
    return row, flags


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    src, out = argv[1], argv[2]
    os.makedirs(out, exist_ok=True)
    dropped, kind_inf, created_fb, meta_dropped = [], [], [], Counter()
    total = written = 0
    for name in sorted(os.listdir(src)):
        if not name.endswith(".tsv"):
            continue
        with open(os.path.join(src, name), encoding="utf-8") as f:
            lines = [ln for ln in f.read().splitlines() if ln]
        old = dict(zip(lines[0].split("\t"), lines[1].split("\t")))
        total += 1
        row, flags = convert(old)
        meta_dropped.update(flags["dropped_meta"])
        if row is None:
            dropped.append((old["id"], old.get("title", ""), "kind=silence"))
            continue
        item = (old["id"], old.get("title", ""))
        if flags.get("kind_inferred"): kind_inf.append(item)
        if flags.get("created_fallback"): created_fb.append(item)
        with open(os.path.join(out, f"{row['id']}.tsv"), "w",
                  encoding="utf-8") as f:
            f.write(ledger.serialize_row(row))
        written += 1
    verify_ok, verify_msg = verify(out, written)
    report_path = os.path.join(os.path.dirname(os.path.abspath(out)),
                               "MIGRATION-REPORT.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(render_report(total, written, dropped, kind_inf, created_fb,
                              meta_dropped, verify_ok, verify_msg))
    print(f"迁移写出：{total} -> {written}（丢弃 {len(dropped)}）；ledger "
          f"校验{'通过' if verify_ok else '未过'}；报告 {report_path}")
    if not verify_ok:
        print(f"校验未过原因：{verify_msg}")
        return 3
    return 0


def verify(out, written):
    """用新账本重开校验，结果如实返回，不过不掩盖。"""
    try:
        board = ledger.Board(out)
    except ledger.LedgerError as e:
        return False, f"ledger.Board 打开失败：{e}"
    if len(board.rows) != written:
        return False, f"行数不符：ledger 读到 {len(board.rows)}，应为 {written}"
    return True, f"ledger.Board 打开成功，{written} 行全部解析通过"


def _section(title, items):
    return ["", f"## {title}", ""] + (items or ["（无）"])


def render_report(total, written, dropped, kind_inf, created_fb, meta_drop,
                  verify_ok, verify_msg):
    out = ["# 存量迁移演练报告", "",
           f"- 旧板面总行数：{total}", f"- 迁移后行数：{written}",
           f"- 丢弃行数：{len(dropped)}",
           "", "## ledger 校验", "",
           f"- 结果：{'通过' if verify_ok else '未通过'}",
           f"- 详情：{verify_msg}"]
    if not verify_ok:
        out.append("- 冲突说明：旧板面 13 行 blocked_by 为逗号多值列表，"
                   "ledger.parse_row 只收单个整数，derive 契约却按列表"
                   "设计；本工具直搬不截断不猜，待父 agent 裁定（建议 "
                   "ledger 的 blocked_by 改收逗号列表，与 derive 对齐）。")
    out += _section("丢弃行清单（id＋标题＋理由）",
                    [f"- {i}｜{t}｜{r}" for i, t, r in dropped])
    out += _section("kind 推断清单（空 kind → work）",
                    [f"- {i}｜{t}" for i, t in kind_inf])
    out += _section("created 兜底清单（meta 无 created_at，用 updated）",
                    [f"- {i}｜{t}" for i, t in created_fb])
    out += ["", "## meta 丢弃键统计（出现次数）", "",
            "| 键 | 次数 |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in meta_drop.most_common()]
    out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
