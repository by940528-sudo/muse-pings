#!/usr/bin/env python3
"""reststamp — 戳尾 gm 打点行形状单点（Git 监控切换裁定一）。

gm_segments 形如「core@<reset>:<凭据标签>|<类别>=<数>,...;...」，
只报自上次成功写戳以来的增量；gm_cum 为本机 members 累计
（只增不减，漏读中间戳差分校验）。旧 rest_* 行只由 schema
解析容忍忽略，生产者已删。
"""


def format_gm_segments(segments):
    parts = []
    for seg in segments or []:
        reset = seg.get("reset")
        counts = seg.get("counts") or {}
        items = [f"{k}={int(counts[k])}" for k in sorted(counts)
                 if int(counts[k]) > 0]
        if reset is not None and items:
            parts.append(f"core@{int(reset)}:" + ",".join(items))
    return ";".join(parts)


def parse_gm_segments(text):
    """gm_segments 值 -> [{reset, counts}]；坏段跳过不崩。"""
    out = []
    for part in str(text or "").split(";"):
        part = part.strip()
        if not part or "@" not in part or ":" not in part:
            continue
        head, _, rest = part.partition(":")
        _res, _, reset = head.rpartition("@")
        try:
            reset_i = int(reset)
        except ValueError:
            continue
        counts = {}
        for item in rest.split(","):
            k, _, v = item.strip().rpartition("=")
            if k and v.strip().isdigit() and int(v) > 0:
                counts[k] = counts.get(k, 0) + int(v)
        if counts:
            out.append({"reset": reset_i, "counts": counts})
    return out


def gm_stamp_lines(segments, gm_cum=None):
    cum = gm_cum if isinstance(gm_cum, int) else "unknown"
    lines = [f"gm_cum: {cum}"]
    text = format_gm_segments(segments)
    if text:
        lines.append(f"gm_segments: {text}")
    return lines
