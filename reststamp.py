#!/usr/bin/env python3
"""reststamp — 戳尾 REST 打点行形状单点（事实层，schema 转出）。

分桶/分段增量的戳行序列化与回读、戳尾行组装只此一处；
schema 体量灰名单只许缩，此块自 schema 抽出独立成模块
（同 langrules 先例），调用面经 schema 转出不变。
"""

# ---------- 戳尾 REST 打点行形状 ----------

def format_rest_delta(delta):
    """分桶增量 dict -> 戳行值：逗号分隔「<桶>=<数>」按桶序， member| 前缀省略（成员戳默认身份）；零增量写 none，与旧戳缺行（未报）区分。桶键不含逗号/等号（gh.transport 归
    一保证），可无歧义回读。"""
    items = []
    for k in sorted(delta or {}):
        v = int(delta[k])
        if v <= 0:
            continue
        key = k[len("member|"):] if k.startswith("member|") else k
        items.append(f"{key}={v}")
    return ",".join(items) if items else "none"

def parse_rest_delta(text):
    """戳行 rest_delta 值 -> {桶: 增量}；none/空/坏项 -> {}，无身份前缀的桶补 member|（与计数文件桶键同形）。"""
    out = {}
    for part in str(text or "").split(","):
        part = part.strip()
        if not part or part == "none" or "=" not in part:
            continue
        k, _, v = part.rpartition("=")
        k = k.strip()
        if not k or not v.strip().isdigit():
            continue
        if "|" not in k:
            k = "member|" + k
        out[k] = out.get(k, 0) + int(v)
    return out

def format_rest_segments(segments):
    """分段增量 -> 戳行值：段按 (resource, reset) 分组，
    形如「core@<reset>:<桶>=<数>,...;search@<reset>:...」；
    member| 前缀省略（与 rest_delta 同口径）。桶键不含
    ,=;:（transport 归一保证），可无歧义回读。"""
    parts = []
    for seg in segments or []:
        reset = seg.get("reset")
        buckets = seg.get("buckets") or {}
        if reset is None or not buckets:
            continue
        items = []
        for k in sorted(buckets):
            v = int(buckets[k])
            if v <= 0:
                continue
            key = k[len("member|"):] if k.startswith("member|") else k
            items.append(f"{key}={v}")
        if items:
            parts.append(f"{seg.get('resource') or 'core'}@{int(reset)}:"
                         + ",".join(items))
    return ";".join(parts)


def parse_rest_segments(text):
    """戳行 rest_segments 值 -> [{reset, resource, buckets}]，
    桶键补 member| 前缀与计数文件同形；坏段跳过不崩。"""
    out = []
    for part in str(text or "").split(";"):
        part = part.strip()
        if not part or "@" not in part or ":" not in part:
            continue
        head, _, rest = part.partition(":")
        resource, _, reset = head.rpartition("@")
        try:
            reset_i = int(reset)
        except ValueError:
            continue
        buckets = parse_rest_delta(rest)
        if buckets:
            out.append({"reset": reset_i,
                        "resource": resource or "core",
                        "buckets": buckets})
    return out


def rest_stamp_lines(delta, rest_cum=None, segments=None):
    """REST 打点戳尾两行：本人增量＋成员池本机累计（只增不减），
    取不到写 unknown。戳只承担归因，池级 used/remaining/reset
    裸标量不再发射（曾被拼成池总量/窗界成假象）；池总量与窗界
    只许来自单一权威观测流（tools/reconcile 的
    authoritative_pool_series）。旧戳三行 parse_stamp 仍认。"""
    cum = rest_cum if isinstance(rest_cum, int) else "unknown"
    lines = [f"rest_delta: {format_rest_delta(delta)}", f"rest_cum: {cum}"]
    seg_text = format_rest_segments(segments)
    if seg_text:
        lines.append(f"rest_segments: {seg_text}")
    return lines
