#!/usr/bin/env python3
"""REST 打点对账口径（by940528-sudo/muse-ops#488 板行 3679，3678 裁 A）。

旧口径三处失效（数据帖 7764071742）：池总量只数 used 正增量，
限额窗重置段与窗首尾段不可观测而系统性低估；accounted 按落戳
时刻整段归窗，增量实际所属时段可跨窗；机器消费者快照若被采集
侧重复读入会重复入账。本模块为对账唯一口径，采集器
（team-quota-sync，bai0 本机）导入本模块实算，不再另写一套。

口径：
1. 池总量 pool_total：used 采样曲线分段积分。无重置段按两端
   used 差（窗界处线性插值）；重置段（used 回落）用量不可直接
   观测，以窗内无重置段速率中位数乘段长校正，误差界取窗内
   速率 min/max 乘段长与校正值之差的最大者；窗首/尾无采样段
   以最近段速率外推并全额计入误差界。采样最大间隔超
   gap_max 的窗 valid=False，不计入连续窗（顺延取窗）。
2. accounted：记录带增量区间 [interval_start, interval_end]，
   跨窗按区间与窗的重叠时长比例机械分摊（各窗分摊之和恒等于
   记录总量）；无区间（start>=end）按 end 时刻点归窗。
   actions-token 桶不占共享池，单列 non_shared 不进 residual。
3. 恰入账一次：记录以 (source, interval_start, interval_end,
   total) 为幂等键去重（显式 key 优先），重复读入的同一快照
   只计一次，去重数在结果中披露。
4. residual = 池总量 - accounted，判定线 |residual|/池总量<10%
   逐窗判定（3678 裁定），本模块只出数值与披露，不判达标。
"""
import statistics

GAP_MAX_SEC = 900  # 采样间隔超 15 分钟的窗不可观测，不计入连续窗
NON_SHARED_PREFIX = "actions-token|"


def _segments(samples, t0, t1):
    """窗内分段：[(a, b, used_a, used_b)]，a<b 均在 [t0,t1] 内；
    窗界落在无重置段内时 used 线性插值。返回 (segments, resets,
    max_gap, head_gap, tail_gap)。"""
    pts = sorted((int(t), float(u)) for t, u in samples)
    inside = [(t, u) for t, u in pts if t0 <= t <= t1]
    max_gap = 0
    for (ta, _), (tb, _) in zip(pts, pts[1:]):
        if tb > t0 and ta < t1:
            max_gap = max(max_gap, min(tb, t1) - max(ta, t0))
    segs, resets = [], 0
    for (ta, ua), (tb, ub) in zip(pts, pts[1:]):
        if tb <= t0 or ta >= t1 or tb == ta:
            continue
        a, b = max(ta, t0), min(tb, t1)
        if ub < ua:  # 重置段：used 回落，段内用量不可直接观测
            resets += 1
            segs.append((a, b, None, None))
        else:
            fa = ua + (ub - ua) * (a - ta) / (tb - ta)
            fb = ua + (ub - ua) * (b - ta) / (tb - ta)
            segs.append((a, b, fa, fb))
    head = (inside[0][0] - t0) if inside else (t1 - t0)
    tail = (t1 - inside[-1][0]) if inside else 0
    return segs, resets, max_gap, head, tail


def pool_total(samples, t0, t1, gap_max=GAP_MAX_SEC):
    """窗 [t0,t1] 池总消耗校正值与披露。samples=[(epoch, used)]。"""
    segs, resets, max_gap, head, tail = _segments(samples, t0, t1)
    rates = [(fb - fa) / (b - a) for a, b, fa, fb in segs
             if fa is not None and b > a]
    rate_med = statistics.median(rates) if rates else 0.0
    rate_lo = min(rates) if rates else 0.0
    rate_hi = max(rates) if rates else 0.0
    raw = sum(fb - fa for _, _, fa, fb in segs if fa is not None)
    correction = error = 0.0
    for a, b, fa, _fb in segs:
        if fa is None:  # 重置段校正：速率中位数×段长
            est = rate_med * (b - a)
            correction += est
            error += max(est - rate_lo * (b - a),
                         rate_hi * (b - a) - est, 0.0)
    # 窗首/尾无采样段外推（最近段速率），全额计入误差界
    edge = rate_med * (head + tail)
    correction += edge
    error += edge
    return {"pool_total": raw + correction, "raw_positive": raw,
            "correction": correction, "error_bound": error,
            "resets": resets, "max_gap_sec": max_gap,
            "head_gap_sec": head, "tail_gap_sec": tail,
            "valid": bool(segs) and max_gap <= gap_max and bool(rates)}


def _record_total(rec):
    buckets = rec.get("buckets") or {}
    if buckets:
        shared = sum(v for k, v in buckets.items()
                     if not k.startswith(NON_SHARED_PREFIX))
        non = sum(v for k, v in buckets.items()
                  if k.startswith(NON_SHARED_PREFIX))
        return shared, non
    return float(rec.get("total") or 0), 0.0


def accounted(records, t0, t1):
    """窗 [t0,t1] accounted（区间分摊＋幂等去重）与披露。
    records=[{source, interval_start, interval_end, buckets|total,
    key?}]。"""
    seen, dup = set(), 0
    total = non_shared = 0.0
    by_source = {}
    for rec in records:
        _s = rec.get("interval_start")
        start = int(rec["interval_end"] if _s is None else _s)
        end = int(rec["interval_end"])
        shared, non = _record_total(rec)
        key = rec.get("key") or (rec.get("source"), start, end,
                                 shared + non)
        if key in seen:
            dup += 1
            continue
        seen.add(key)
        if end > start:
            frac = max(0, min(end, t1) - max(start, t0)) / (end - start)
        else:
            frac = 1.0 if t0 <= end < t1 or (end == t1 == t0) else 0.0
        if frac:
            total += shared * frac
            non_shared += non * frac
            src = rec.get("source") or "?"
            by_source[src] = by_source.get(src, 0.0) + shared * frac
    return {"accounted": total, "non_shared": non_shared,
            "by_source": by_source, "duplicates_dropped": dup}


def snapshot_record(doc, prev_generated_at=None):
    """机器消费者快照（clerk/worldbuild metrics doc）-> 对账记录。
    区间优先取 doc 自带 interval_start（发射端进程首记时刻），
    缺失回退上一快照 generated_at，再缺失为点记录。"""
    end = int(doc["generated_at"])
    start = doc.get("interval_start") or prev_generated_at or end
    return {"source": doc.get("source") or "?",
            "interval_start": int(start), "interval_end": end,
            "buckets": doc.get("buckets") or {},
            "total": doc.get("total")}


def stamp_record(member, prev_epoch, epoch, delta):
    """成员戳 rest_delta -> 对账记录：区间为（上一戳, 本戳]，
    桶键补 member 前缀与计数文件同形。"""
    buckets = {}
    for k, v in (delta or {}).items():
        buckets[k if "|" in k else f"member|{k}"] = v
    return {"source": member, "interval_start": int(epoch if prev_epoch is None else prev_epoch),
            "interval_end": int(epoch), "buckets": buckets}


def reconcile_window(samples, records, t0, t1, gap_max=GAP_MAX_SEC):
    """单窗对账：池总量（校正）/accounted（分摊）/residual/占比
    与全部披露字段。valid=False 的窗不计入连续窗。"""
    pool = pool_total(samples, t0, t1, gap_max=gap_max)
    acc = accounted(records, t0, t1)
    residual = pool["pool_total"] - acc["accounted"]
    ratio = residual / pool["pool_total"] if pool["pool_total"] else None
    return {**pool, **acc, "window": [t0, t1], "residual": residual,
            "residual_ratio": ratio}
