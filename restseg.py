#!/usr/bin/env python3
"""restseg — 戳尾 REST 打点行形状（事实层）。

rest_delta/rest_cum/rest_delta_seg 三行的唯一序列化与解析：
增量分桶、成员池本机累计、按限额窗 reset 分段的增量。
分段使归因入窗按构造精确：每段 reset 是该段调用所属
限额窗的结束时刻，消费端以段切分入窗，不按落戳时刻
整段归窗、也不按区间时长比例分摊。schema 转出本模块
符号，存量调用点不变。
"""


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

def format_rest_delta_seg(segments):
    """分段增量 -> 戳行值：段以「;」分隔，每段
    「<reset|unknown>/<resource>@<first>-<last>:<桶>=<数>,…」，
    桶写法同 rest_delta（member| 前缀省略）。reset 是该段
    调用所属限额窗的结束时刻（回包头 x-ratelimit-reset），
    归因入窗以此精确切分，不按落戳时刻整段归窗、也不按
    区间时长比例分摊。零段写 none，与旧戳缺行（未报分段）
    区分。"""
    parts = []
    for seg in segments or []:
        buckets = format_rest_delta(seg.get("buckets") or {})
        if buckets == "none":
            continue
        reset = seg.get("reset")
        first, last = seg.get("first_at"), seg.get("last_at")
        parts.append(
            f"{reset if isinstance(reset, int) else 'unknown'}"
            f"/{seg.get('resource') or 'core'}"
            f"@{first if isinstance(first, int) else 'unknown'}"
            f"-{last if isinstance(last, int) else 'unknown'}"
            f":{buckets}")
    return ";".join(parts) if parts else "none"


def parse_rest_delta_seg(text):
    """戳行 rest_delta_seg 值 -> [{reset, resource, first_at,
    last_at, buckets}]；none/空 -> []，坏段跳过不猜。"""
    out = []
    for part in str(text or "").split(";"):
        part = part.strip()
        if not part or part == "none" or ":" not in part:
            continue
        head, _, buckets_text = part.partition(":")
        buckets = parse_rest_delta(buckets_text)
        if not buckets or "@" not in head:
            continue
        reset_res, _, span = head.partition("@")
        reset_text, _, resource = reset_res.partition("/")
        first_text, _, last_text = span.partition("-")
        def _int_or_none(v):
            return int(v) if v.strip().isdigit() else None
        out.append({"reset": _int_or_none(reset_text),
                    "resource": resource.strip() or "core",
                    "first_at": _int_or_none(first_text),
                    "last_at": _int_or_none(last_text),
                    "buckets": buckets})
    return out


def rest_stamp_lines(delta, rest_cum=None, segments=None):
    """REST 打点戳尾两行：本人增量＋成员池本机累计（只增不减），
    取不到写 unknown。戳只承担归因，池级 used/remaining/reset
    裸标量不再发射（曾被拼成池总量/窗界成假象）；池总量与窗界
    只许来自单一权威观测流（tools/reconcile 的
    authoritative_pool_series）。旧戳三行 parse_stamp 仍认。"""
    cum = rest_cum if isinstance(rest_cum, int) else "unknown"
    lines = [f"rest_delta: {format_rest_delta(delta)}",
             f"rest_cum: {cum}"]
    if segments is not None:
        # 分段行与 rest_delta 同源（transport peek）：段桶
        # 求和恒等于 rest_delta，消费端以段精确入窗
        # ；不一致时消费端报错，不静默分摊。
        lines.append(
            f"rest_delta_seg: {format_rest_delta_seg(segments)}")
    return lines
