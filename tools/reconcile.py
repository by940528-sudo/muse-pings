#!/usr/bin/env python3
"""REST 打点对账口径（by940528-sudo/muse-ops#488 板行 3679，3678 裁 A）。

旧口径三处失效（数据帖 7764071742）：池总量只数 used 正增量，
限额窗重置段与窗首尾段不可观测而系统性低估；accounted 按落戳
时刻整段归窗，增量实际所属时段可跨窗；机器消费者快照若被采集
侧重复读入会重复入账。本模块为对账唯一口径，采集器
（team-quota-sync，bai0 本机）把本仓 tools/ 加入 sys.path 后
import reconcile 实算，不再另写一套。

口径：
1. 池总量 pool_total：used 采样曲线分段积分。无重置段按两端
   used 差（窗界处线性插值）；重置段（used 回落）用量不可直接
   观测，以窗内无重置段速率中位数乘段长校正，误差界取窗内
   速率 min/max 乘段长与校正值之差的最大者；窗首/尾未被分段
   覆盖的跨度（跨窗界段的插值部分已计入 raw，不再外推，防
   双重计数）以最近段速率外推（首段速率算 head、末段速率算
   tail，该段为重置段时回退速率中位数）并全额计入误差界。
   采样最大间隔（含未覆盖 head/tail）超 gap_max 的窗
   valid=False，不计入连续窗（顺延取窗）。已知局限：重置段
   内 used 爬回超过段首时该对采样看似无重置，重置前消耗不
   可见、会低估；速率中位数按段等权（非按段长加权），短段
   与长段同权。
2. accounted：记录须为增量（不是进程累计快照本身），带增量
   区间 [interval_start, interval_end]，跨窗按区间与窗的重叠
   时长比例机械分摊（各窗分摊之和恒等于记录总量）；无区间
   （start>=end）按 end 时刻点归窗。分桶口径（ops#677，
   2026-12-19 双池实测）：只有 member 桶占成员共享池；
   clerk-pat 自成一池（worldbuild/clerk 计数归此桶）、
   actions-token、collector 自身轮询桶均单列 non_shared，
   不进 accounted/residual，构成按桶前缀在
   non_shared_by_bucket 披露。判读为白名单：除 member 桶
   与无凭据前缀旧式桶键外，任何带凭据前缀的桶（含未登记
   的未知标签）一律 non_shared 并按池名披露，未知外池
   由此可见、不静默混入成员池。无桶构成、只有 total 的记录
   按 source 判：worldbuild/clerk/collector 整份 non_shared。
   采集器分桶判读一律 import 本模块 bucket_shared，不再
   自写一套；账本镜像落账须保留桶键凭据前缀（clerk-pat|
   等），消费端才能按桶过滤。累计快照契约：
   snapshot_counts 的 buckets 是进程累计、interval 为
   [进程首记, 末记]，同一进程先后两份累计 doc 直接入
   accounted 会重复计入前段——采集侧须只取每进程末份，或用
   snapshot_increment 对 successive 快照先差分再入账。
3. 恰入账一次：记录以 (source, interval_start, interval_end,
   total, 桶构成) 为幂等键去重（显式 key 优先；同区间同总量
   但桶构成不同的合法记录不互丢），重复读入的同一快照只计
   一次，去重数在结果中披露。
4. residual = 池总量 - accounted，判定线 |residual|/池总量<10%
   逐窗判定（3678 裁定），本模块只出数值与披露，不判达标。
5. clerk-pat 池（ops#679）：读数单一口径 (pool, resource,
   used, remaining, reset, at, source)，pool_readings 从发射
   文档提取、envelope_series 按 reset 切窗取单调包络（交错
   低读数抑制披露、下降坐实才认重置），pool_reconcile 逐窗
   实际 vs 归因出残差（成员零星支出单列 member_stray），
   pool_dataface 产出与成员池镜像同构的数据面供空间消费。
   采集器 import 本模块实算，不另写一套。
"""
import statistics

GAP_MAX_SEC = 900  # 采样间隔超 15 分钟的窗不可观测，不计入连续窗
# 占成员共享池的凭据桶前缀白名单（ops#677）：只有 member
# 桶占共享池；clerk-pat（自成一池）、actions-token、
# collector 及任何未登记的未知凭据前缀一律 non_shared。
SHARED_PREFIXES = ("member|",)
NON_SHARED_PREFIX = "actions-token|"  # 旧名兼容，勿再单独判读
# 无桶构成时整份属外池的来源（worldbuild/clerk 计数归
# clerk-pat 桶，collector 归其自身桶）。
NON_SHARED_SOURCES = frozenset({"worldbuild", "clerk", "collector"})


def bucket_shared(bucket):
    """桶键是否占成员共享池（白名单）：仅 member 桶（及无
    凭据前缀的旧式桶键，成员戳默认身份）为共享；其余带
    凭据前缀者——clerk-pat/actions-token/collector 及未
    登记的未知标签——一律 non_shared，由调用方按池名在
    non_shared_by_bucket 披露。采集器与消费端共用此单点
    判读（ops#677）。"""
    key = str(bucket)
    return "|" not in key or key.startswith(SHARED_PREFIXES)


def _bucket_pool(bucket):
    """桶键 -> 池名（凭据前缀，无前缀记 member）。"""
    head, sep, _ = str(bucket).partition("|")
    return head if sep else "member"


def _segments(samples, t0, t1):
    """窗内分段：[(a, b, used_a, used_b)]，a<b 均在 [t0,t1] 内；
    窗界落在无重置段内时 used 线性插值。返回 (segments, resets,
    max_gap, head_gap, tail_gap)。"""
    pts = sorted((int(t), float(u)) for t, u in samples)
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
    # head/tail 是 segs 未覆盖跨度，不是窗内首/末采样到窗界的
    # 距离：跨窗界段的插值部分已在 segs/raw 内，按首/末采样算
    # 会把跨界段重复外推（bai9 审查必改 1）。
    head = (segs[0][0] - t0) if segs else (t1 - t0)
    tail = (t1 - segs[-1][1]) if segs else 0
    # 未覆盖 head/tail 也是观测缺口，进 max_gap 判 valid（必改 2）
    max_gap = max(max_gap, head, tail)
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
    # 窗首/尾未覆盖跨度外推：head 用首段速率、tail 用末段速率
    # （最近段速率，必改 3），该段为重置段（速率不可观测）时
    # 回退窗内速率中位数；外推量全额计入误差界。
    def _seg_rate(seg):
        a, b, fa, fb = seg
        return (fb - fa) / (b - a) if fa is not None and b > a else rate_med
    head_rate = _seg_rate(segs[0]) if segs else rate_med
    tail_rate = _seg_rate(segs[-1]) if segs else rate_med
    edge = head_rate * head + tail_rate * tail
    correction += edge
    error += edge
    return {"pool_total": raw + correction, "raw_positive": raw,
            "correction": correction, "error_bound": error,
            "resets": resets, "max_gap_sec": max_gap,
            "head_gap_sec": head, "tail_gap_sec": tail,
            "valid": bool(segs) and max_gap <= gap_max and bool(rates)}


def _record_total(rec):
    """记录 -> (shared, non_shared, non_shared_by_bucket)。
    有桶构成按 bucket_shared 逐桶判；无桶只有 total 时按
    source 判（worldbuild/clerk/collector 整份外池，构成
    记其池名：clerk/worldbuild->clerk-pat、collector->
    collector）。"""
    buckets = rec.get("buckets") or {}
    if buckets:
        shared = non = 0.0
        by_bucket = {}
        for k, v in buckets.items():
            if bucket_shared(k):
                shared += v
            else:
                non += v
                pool = _bucket_pool(k)
                by_bucket[pool] = by_bucket.get(pool, 0.0) + v
        return shared, non, by_bucket
    total = float(rec.get("total") or 0)
    src = rec.get("source")
    if src in NON_SHARED_SOURCES:
        pool = "collector" if src == "collector" else "clerk-pat"
        return 0.0, total, ({pool: total} if total else {})
    return total, 0.0, {}


def _span_frac(rec, t0, t1):
    """记录区间与窗重叠分摊比（accounted 同口径单点）。"""
    _s, _e = rec.get("interval_start"), rec.get("interval_end")
    if _s is None and _e is None:
        start = end = int(t0)
    elif _s is None:
        start = end = int(_e)
    elif _e is None:
        start = end = int(_s)
    else:
        start, end = int(_s), int(_e)
    if end > start:
        frac = max(0, min(end, t1) - max(start, t0)) / (end - start)
    else:
        frac = 1.0 if t0 <= end < t1 or (end == t1 == t0) else 0.0
    return start, end, frac

def accounted(records, t0, t1):
    """窗 [t0,t1] accounted（区间分摊＋幂等去重）与披露。
    records=[{source, interval_start, interval_end, buckets|total,
    key?}]，记录须为增量（累计快照契约见模块 docstring 第 2
    条）。interval_start/interval_end 任一为 None 时退化为另一
    端的点记录；两者皆 None 为无时刻记录，按窗首点计（调用方
    应避免）。"""
    seen, dup = set(), 0
    total = non_shared = 0.0
    by_source = {}
    non_by_bucket = {}
    for rec in records:
        start, end, frac = _span_frac(rec, t0, t1)
        shared, non, non_buckets = _record_total(rec)
        _buckets = rec.get("buckets") or {}
        key = rec.get("key") or (rec.get("source"), start, end,
                                 shared + non,
                                 tuple(sorted(_buckets.items())))
        if key in seen:
            dup += 1
            continue
        seen.add(key)
        if frac:
            total += shared * frac
            non_shared += non * frac
            for pool, v in non_buckets.items():
                non_by_bucket[pool] = (non_by_bucket.get(pool, 0.0)
                                       + v * frac)
            src = rec.get("source") or "?"
            by_source[src] = by_source.get(src, 0.0) + shared * frac
    return {"accounted": total, "non_shared": non_shared,
            "non_shared_by_bucket": non_by_bucket,
            "by_source": by_source, "duplicates_dropped": dup}


def snapshot_record(doc, prev_generated_at=None):
    """机器消费者快照（clerk/worldbuild metrics doc）-> 对账记录。
    区间优先取 doc 自带 interval_start/interval_end（发射端进程
    首/末记时刻）；interval_end 缺失才回退 generated_at（末记
    早于 generated_at，用后者会拉长区间稀释分摊），
    interval_start 缺失回退上一快照 generated_at，再缺失为点
    记录。注意 doc 是进程累计快照：同一进程多份 successive
    doc 不得直接逐份入 accounted（契约见模块 docstring 第 2
    条），只取末份或先经 snapshot_increment 差分。"""
    _e = doc.get("interval_end")
    if _e is None:
        _e = doc.get("generated_at")
    _s = doc.get("interval_start")
    if _s is None:
        _s = prev_generated_at
    if _e is None:
        _e = _s if _s is not None else 0
    if _s is None:
        _s = _e
    return {"source": doc.get("source") or "?",
            "interval_start": int(_s), "interval_end": int(_e),
            "buckets": doc.get("buckets") or {},
            "total": doc.get("total")}


def snapshot_increment(prev_doc, doc):
    """同一进程 successive 累计快照差分 -> 增量对账记录。

    prev_doc 为 None 时等同 snapshot_record(doc)（进程首份，
    累计即增量）。同进程差分区间为 [prev 末记, doc 末记]
    （末记优先 interval_end、回退 generated_at），桶逐键
    相减。新进程判读：两份 doc 的 interval_start（进程首记）
    均在位时以其为准——同进程 successive doc 该值恒同，
    不同即新进程；身份直比原始值不截断到秒（发射端
    first_at 是 time.time() 浮点，两进程首记可落在同一
    整数秒，int 截断会误判同进程而系统性少算；区间落账
    仍 int 化）；任一缺位时回退桶回落判读，遍历
    prev∪doc 桶键、缺席按 0（prev 有而 doc 缺席的桶在累计
    语义下即回落到 0，clerk 每轮新进程桶集合随本轮调用
    类型增减、桶消失是正常形态，只查 doc 现有桶会漏判而
    少算整份）。新进程整份 doc 按增量计，区间取 doc 自带
    [interval_start, interval_end]（缺 interval_start 才回退
    prev 末记），免新进程增量被错分到 prev 末记之后的窗。
    采集侧对同一进程的 successive doc 逐份差分后入
    accounted，各增量之和恒等于末份累计，不重复计前段。"""
    if prev_doc is None:
        return snapshot_record(doc)
    rec = snapshot_record(doc)
    prev_rec = snapshot_record(prev_doc)
    prev_buckets = prev_rec["buckets"] or {}
    buckets = rec["buckets"] or {}
    _ps, _ds = prev_doc.get("interval_start"), doc.get("interval_start")
    if _ps is not None and _ds is not None:
        new_process = _ps != _ds
    else:
        new_process = any(buckets.get(k, 0) < prev_buckets.get(k, 0)
                          for k in set(prev_buckets) | set(buckets))
    if new_process:
        diff = dict(buckets)
        total = rec.get("total")
        if total is None and buckets:
            total = sum(buckets.values())
        start = int(_ds) if _ds is not None else prev_rec["interval_end"]
        return {"source": rec["source"], "interval_start": start,
                "interval_end": rec["interval_end"],
                "buckets": diff, "total": total}
    if buckets:
        diff = {k: v - prev_buckets.get(k, 0)
                for k, v in buckets.items()
                if v - prev_buckets.get(k, 0) > 0}
        total = sum(diff.values())
    else:
        diff = {}
        _pt, _t = prev_rec.get("total"), rec.get("total")
        total = (_t - _pt) if (_t is not None and _pt is not None
                                and _t >= _pt) else _t
    return {"source": rec["source"],
            "interval_start": prev_rec["interval_end"],
            "interval_end": rec["interval_end"],
            "buckets": diff, "total": total}


def stamp_record(member, prev_epoch, epoch, delta):
    """成员戳 rest_delta -> 对账记录：区间为（上一戳, 本戳]，
    桶键补 member 前缀与计数文件同形；已带凭据前缀的桶
    （成员戳里混入的 clerk-pat| 行，ops#677）原样保留，
    accounted 按前缀单列 non_shared，不混进成员切片。"""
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


# ---------- clerk-pat 池读数口径与对账（ops#679） ----------
# 摆动成因（2026-12-19 实测＋代码核读）：旧发射文档只有一个
# last_used——record_response 全进程单值，clerk 进程里
# clerk-pat/actions-token 两池互相覆盖（buckets 只有
# actions-token 的文档 last_used 是 actions 池读数），core 与
# search/graphql 两 resource 亦然；worldbuild 文档虽只有
# clerk-pat 桶，序列仍呈两条交错单调曲线（高低交替、约 2 倍），
# 且文档不带 reset，下降无法区分真重置与交错低读数。本节定
# 单一口径：读数 = (pool, resource, used, remaining, reset,
# at, source)，发射端按池分开（team_transport.readings）；
# 序列按 reset 切窗、窗内取单调包络（交错低读数抑制并披露，
# 下降须 reset 变新或后续读数坐实才认重置，与成员池下降
# 坐实法同判据）。采集器 import 本节函数产出数据面，不另写。


def pool_readings(docs, pool="clerk-pat", resource="core"):
    """发射文档流 -> (该池读数列表, 披露 dict)。

    认三种文档形态：metrics doc（readings 数组，worldbuild/
    clerk）、冷却时钟文件（rest_counts 内嵌 metrics doc，
    事件轮计数 ops#679）、patrol 收件箱（rest.used_after/
    reset，独立第二双眼睛，source=patrol）。旧文档无 readings
    时仅当 buckets 凭据池恰为该池一池才合成 legacy 读数
    （worldbuild 形态）；混池旧文档（clerk 两池）last_used
    无池别、不可归池，计数披露 ambiguous_legacy_docs 不猜。"""
    docs = [d for d in (docs or []) if isinstance(d, dict)]
    # 已知 reset 界（新 readings/patrol 带 reset）：legacy 文档
    # 区间跨界时其 last_used 可能属界前旧窗，归窗不明不猜。
    known_resets = set()
    for doc in docs:
        inner = doc.get("rest_counts") or doc
        for r in inner.get("readings") or []:
            if r.get("reset"):
                known_resets.add(int(r["reset"]))
        rest = doc.get("rest") or {}
        if rest.get("reset"):
            known_resets.add(int(rest["reset"]))
    out, ambiguous, legacy = [], 0, 0
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        if isinstance(doc.get("rest_counts"), dict):
            doc = doc["rest_counts"]
        src = doc.get("source") or "?"
        readings = doc.get("readings")
        if readings:
            for r in readings:
                if (r.get("pool") == pool
                        and (r.get("resource") or "core") == resource
                        and r.get("used") is not None
                        and r.get("at") is not None):
                    out.append({"pool": pool, "resource": resource,
                                "used": float(r["used"]),
                                "remaining": r.get("remaining"),
                                "reset": r.get("reset"),
                                "at": int(r["at"]),
                                "source": r.get("source") or src,
                                "legacy": False})
            continue
        rest = doc.get("rest") or {}
        if rest.get("used_after") is not None and pool == "clerk-pat":
            out.append({"pool": pool, "resource": resource,
                        "used": float(rest["used_after"]),
                        "remaining": rest.get("remaining_after"),
                        "reset": rest.get("reset"),
                        "at": int(doc.get("generated_at") or 0),
                        "source": "patrol", "legacy": False})
            continue
        if doc.get("last_used") is None:
            continue
        pools = {_bucket_pool(k)
                 for k in (doc.get("buckets") or {})}
        if pools == {pool}:
            at = doc.get("interval_end") or doc.get("generated_at")
            if at is None:
                continue
            start = doc.get("interval_start") or doc.get(
                "generated_at") or at
            if any(start < r - 3600 < at for r in known_resets):
                ambiguous += 1
                continue
            legacy += 1
            out.append({"pool": pool, "resource": resource,
                        "used": float(doc["last_used"]),
                        "remaining": doc.get("last_remaining"),
                        "reset": doc.get("last_reset"),
                        "at": int(at), "source": src,
                        "legacy": True})
        else:
            ambiguous += 1
    out.sort(key=lambda r: (r["at"], r["used"]))
    return out, {"ambiguous_legacy_docs": ambiguous,
                 "legacy_readings": legacy}


def envelope_series(readings, confirm_lookahead=12,
                    confirm_window_sec=1800):
    """读数 -> 单调包络样本（按 reset 切段，段内只升不降）。

    下降判重置：reset 已知且变新即重置；reset 未知（legacy）
    时下降须坐实——其后 confirm_lookahead 条（或
    confirm_window_sec 内）读数无一回到下降前包络，才认
    重置；交错低读数（下一条即跳回包络之上）抑制并计数
    suppressed_low，不进样本。返回 {samples, resets,
    suppressed_low}，samples 每条带 segment 段号，段内 used
    单调，可直接作图/切窗。已知局限：legacy 下重置后用量在
    坐实窗内爬回旧包络之上时重置不可见、实际消耗低估，
    新文档带 reset 后此局限消失。"""
    pts = sorted(readings or [], key=lambda r: (r["at"], r["used"]))
    samples, resets, suppressed = [], 0, 0
    seg, env, seg_reset = -1, None, None
    for i, pt in enumerate(pts):
        used, reset = float(pt["used"]), pt.get("reset")
        new_seg = False
        if seg < 0:
            new_seg = True
        elif seg_reset is not None and pt["at"] > seg_reset:
            new_seg = True  # 已过已知 reset 时刻，必属新窗
        elif reset is not None and seg_reset is not None:
            if reset > seg_reset:
                new_seg = True
            elif reset < seg_reset:
                suppressed += 1  # 旧窗迟到读数
                continue
            elif used < env:
                suppressed += 1  # 同窗交错低读数
                continue
        elif used < env:
            # legacy 下降坐实：后续读数回到包络即交错低读数
            ahead = [q for q in pts[i + 1:i + 1 + confirm_lookahead]
                     if q["at"] - pt["at"] <= confirm_window_sec]
            if not ahead or any(float(q["used"]) >= env
                                for q in ahead):
                suppressed += 1
                continue
            new_seg = True
        if new_seg:
            seg += 1
            if seg > 0:
                resets += 1
            env, seg_reset = used, reset
        else:
            env = max(env, used)
            if seg_reset is None:
                seg_reset = reset
        samples.append({"at": int(pt["at"]), "used": env,
                        "remaining": pt.get("remaining"),
                        "reset": reset if reset is not None
                        else seg_reset,
                        "source": pt.get("source"),
                        "pool": pt.get("pool"),
                        "segment": seg})
    return {"samples": samples, "resets": resets,
            "suppressed_low": suppressed}




def pool_attributed(records, t0, t1, pool="clerk-pat"):
    """窗内该池账本归因：按 source 与端点构成，成员零星支出
    单列 member_stray（source 为成员代号、桶属该池者），不混
    进 worldbuild/clerk 份额（ops#679 第 4 条）。记录须为增量，
    区间分摊与幂等去重同 accounted。无桶 total 按 source 判
    池（worldbuild/clerk->clerk-pat、collector->collector、
    其余->member）。"""
    seen, dup = set(), 0
    total = stray = 0.0
    by_source, by_endpoint = {}, {}
    for rec in records or []:
        start, end, frac = _span_frac(rec, t0, t1)
        buckets = rec.get("buckets") or {}
        key = rec.get("key") or (rec.get("source"), start, end,
                                 tuple(sorted(buckets.items())),
                                 rec.get("total"))
        if key in seen:
            dup += 1
            continue
        seen.add(key)
        if not frac:
            continue
        src = rec.get("source") or "?"
        mine = {k: v for k, v in buckets.items()
                if _bucket_pool(k) == pool}
        if buckets:
            amount = sum(mine.values()) * frac
            for k, v in mine.items():
                ep = k.split("|", 1)[1] if "|" in k else k
                by_endpoint[ep] = by_endpoint.get(ep, 0.0) + v * frac
        else:
            rec_pool = ("collector" if src == "collector" else
                        "clerk-pat" if src in ("worldbuild", "clerk")
                        else "member")
            amount = (float(rec.get("total") or 0) * frac
                      if rec_pool == pool else 0.0)
        if amount:
            total += amount
            by_source[src] = by_source.get(src, 0.0) + amount
            if src not in NON_SHARED_SOURCES:
                stray += amount
    return {"attributed": total, "by_source": by_source,
            "by_endpoint": by_endpoint, "member_stray": stray,
            "duplicates_dropped": dup}


def _envelope_actual(samples, t0, t1):
    """包络样本在窗 [t0,t1] 的实际消耗：逐段取段内包络增量
    （窗界值取界前最近样本，阶梯口径不插值编造）；段首样本
    在窗内且无界前样本时该段以首样本为基线、首样本之前的
    消耗不可观测，head_gap 披露。返回 (actual, head_gap,
    tail_gap, n_samples_in_window)。"""
    actual, head_gap = 0.0, None
    segs = {}
    for s in samples:
        segs.setdefault(s["segment"], []).append(s)
    for seg_samples in segs.values():
        before = [s for s in seg_samples if s["at"] <= t0]
        inside = [s for s in seg_samples if t0 < s["at"] <= t1]
        if not inside and not before:
            continue
        if before:
            base = before[-1]["used"]
            if head_gap is None:
                head_gap = 0
        elif inside:
            base = inside[0]["used"]
            gap = inside[0]["at"] - t0
            head_gap = gap if head_gap is None else min(head_gap, gap)
        else:
            continue
        top = max([base] + [s["used"] for s in inside])
        actual += top - base
    in_win = [s for s in samples if t0 < s["at"] <= t1]
    last_at = max([s["at"] for s in samples if s["at"] <= t1],
                  default=None)
    tail_gap = (t1 - last_at) if last_at is not None else (t1 - t0)
    return actual, (head_gap if head_gap is not None else t1 - t0), \
        tail_gap, len(in_win)


def pool_reconcile(readings, records, windows, pool="clerk-pat"):
    """逐窗对账（ops#679 第 2 条）：每窗实际（包络增量）/
    已归因（账本端点计数）/未归因残差三数齐全，残差占比与
    构成（by_source/by_endpoint/member_stray 单列）同出。
    windows=[(t0,t1),...]。"""
    env = envelope_series(readings)
    rows = []
    for t0, t1 in windows:
        actual, head_gap, tail_gap, n = _envelope_actual(
            env["samples"], t0, t1)
        att = pool_attributed(records, t0, t1, pool=pool)
        residual = actual - att["attributed"]
        rows.append({
            "window": [int(t0), int(t1)], "actual": actual,
            "attributed": att["attributed"],
            "residual": residual,
            "residual_ratio": (residual / actual if actual else None),
            "by_source": att["by_source"],
            "by_endpoint": att["by_endpoint"],
            "member_stray": att["member_stray"],
            "samples": n, "head_gap_sec": head_gap,
            "tail_gap_sec": tail_gap,
            "duplicates_dropped": att["duplicates_dropped"]})
    return {"pool": pool, "windows": rows,
            "resets": env["resets"],
            "suppressed_low": env["suppressed_low"]}


def pool_dataface(readings, records, t0, t1, window_sec=3600,
                  pool="clerk-pat", generated_at=None):
    """供空间消费的数据面（ops#679 第 3 条）：与成员池镜像
    同构——samples 为 (at, used) 单调包络序列（空间现行切段/
    画图逻辑可直接复用，另带 reset/source/segment），windows
    为逐窗消耗＋按身份/端点构成＋残差。采集器每轮以
    pool_readings(文档流)＋账本记录调用本函数，产出落空间
    镜像目录（建议名 clerk-pat-pool.json），空间改动不在
    本单范围。"""
    windows = []
    t = int(t0)
    while t < t1:
        windows.append((t, min(t + window_sec, int(t1))))
        t += window_sec
    rec = pool_reconcile(readings, records, windows, pool=pool)
    env = envelope_series(readings)
    return {"format": "pool-dataface-v1", "pool": pool,
            "resource": "core", "generated_at": generated_at,
            "samples": [s for s in env["samples"]
                        if t0 <= s["at"] <= t1],
            "windows": rec["windows"],
            "disclosed": {"resets": rec["resets"],
                          "suppressed_low": rec["suppressed_low"]}}
