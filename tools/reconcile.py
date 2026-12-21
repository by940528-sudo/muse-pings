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
5. 时间切分单点化（by940528-sudo/muse-ops#684）：窗边界只在
   window_boundaries 一处定义——由（清洗后的）戳样本序列推导
   的池子重置窗，reconcile 逐窗系列与空间消费共用同一组边界，
   任何消费端不得再拿原始账本/戳按钟表范围另切。账本行 ts 是
   同步时刻、只作区间右端（interval_end 缺失时），区间左端取
   interval_start（或 prev_ts/span_start，即上次同步时刻）；
   一行跨窗按区间与窗的重叠时长比例分摊（与第 2 条同一规则，
   不许整行砸进 ts 所在窗），各窗分摊之和恒等于行总量。
   reconcile_series 逐窗输出（每窗 start/end、pool_total、
   accounted、residual、non_shared、by_member、by_category
   及全部披露），全程 totals 定义为逐窗求和（不是另算一遍），
   故任一窗 pool_total-accounted-residual=0 且逐窗和==全程和
   恒成立。范围（1/6/24 小时）= 整窗并集：sum_windows 只并
   完整落在范围内的窗、披露实际覆盖区间，两侧恒同界。
   幻影重置：各成员戳未同步交错时陈旧低读数会造成假回落
   （回落过半、随后爬回回落前水平），清洗时剔除该陈旧段，
   池总量与窗边界共用同一清洗序列；浅回落（未跌破自上次
   实质重置以来峰值之半、或其后 12 条/900 秒内爬回峰值）
   是交错读数噪声，不切界、不记不可观测段，按普通段净额
   计入（ops#690）；实质回落（跌破半峰且坐实）或低段带
   reset_epoch 真重置证据者才切界。无 reset_epoch 真证据
   的回落段另加保守门（by940528-sudo/muse-ops#795，门槛
   按 2026-12-21 真实分布重定）：相邻样本间隔 ≤360 秒且
   used 回落幅度 ≥200（等价于 remaining 升幅 ≥200）才认
   重置候选；回落 ≥1000 为强形状证据、直接认重置，弱
   形状证据（200≤回落<1000）还须距上一已认重置 ≥2700
   秒——真实成员回落中位约 393、最大 990，1000 单门槛
   把真重置全漏切（欠切），而限额窗为小时级、弱证据
   在上一重置后 45 分钟内再现只可能是交错碎片。无回落、
   间隔超限或回落幅度不足者一律不切界；带 reset_epoch
   真证据的段不受保守门限制，证据定界优先。文员包络
   样本（envelope_series 输出，带 segment/reset）可直接
   喂 window_boundaries/reconcile_series/pool_total，段
   变更在入口处转成 reset_epoch 证据、不被剥成二元组；
   亦可用 envelope_boundary_samples 显式转换。已知局限：
   首个重置后读数已爬回半峰之上（或已爬过段首）且无 reset_epoch
   时重置不可见；清洗层至多隔 3 读数爬回峰值者无条件
   判噪声、与时间无关，真重置在 3 读数内爬回亦不可见。
   低段带 reset_epoch 真重置证据者
   永不清洗（上一读数无 reset_epoch 的新旧格式混排亦认，
   同刻去重保留 reset_epoch 低读数证据，见 _clean_samples）。
   点记录（无区间）归窗 [窗首, 窗尾)、仅末窗含全程末端点，
   全程首尾与内部边界点各恰入账一次，入账量 point_assigned
   披露；单窗 accounted/reconcile_window 缺省保持旧口径
   [t0, t1)，end_inclusive=True 才含 t1 点。
   无 reset_epoch 时重置界取首个重置后读数、真实重置在
   (上一读数, 该读数] 内，逐窗以 boundary_uncertainty 披露
   该不确定带——边界带内突发可使单窗 residual 为负，这是
   观测分辨率而非切分不一致，不以钳制掩盖。invalid 窗
   （valid=False）数值只作披露，totals/sum_windows 以 valid
   字段传播，消费端不得把 invalid 窗当可信数值展示。
6. clerk-pat 池（ops#679）：读数单一口径 (pool, resource,
   used, remaining, reset, at, source)，pool_readings 从发射
   文档提取、envelope_series 按 reset 切窗取单调包络（交错
   低读数抑制披露、下降坐实才认重置），pool_reconcile 逐窗
   实际 vs 归因出残差（成员零星支出单列 member_stray），
   pool_dataface 产出与成员池镜像同构的数据面供空间消费。
   采集器 import 本模块实算，不另写一套。
7. 多组计数器分组定界（by940528-sudo/muse-ops#796）：成员戳
   rest_reset 是下次重置时刻（未来值），同一时刻戳面可并存
   多组不同 reset epoch——多组互相偏移的计数器读数合流成
   一条序列时，组间跳变污染 pool_total（逐窗可为负、valid
   塌陷）。样本带未来 reset（tuple 第三元或 dict reset，
   t<reset≤t+3660）者按 reset epoch 聚类分组（60 秒内合并，
   同组时钟抖动如 1797827323/24），组窗 [reset-3600, reset]，
   组内取单调包络（交错低读数抑制并披露）；各组是对同一池
   消耗的重叠估计而非分片（实测分组求和超额约 2.8 倍），
   组间不求和：目标窗按各组窗界切子段，每子段取覆盖组
   速率估计的中位数合成，组间离散（max-min）进 error_bound。
   分组时代的窗边界为各组 reset 的并集（界后有样本才切），
   与旧时代以分组覆盖起点分界；覆盖起点之后的无 reset
   旧样本抑制并披露计数（legacy_suppressed），防与分组估计
   双计。reset 为过去时刻者维持第 5 条证据语义（重置时刻），
   不进分组。池消耗不可为负：旧路估计为负时下限取 0，
   差额全额进 error_bound 并以 floored_negative 披露，
   不静默钳制。分组估计与旧路估计均非负，逐窗 pool_total
   恒非负。
"""
import statistics

GAP_MAX_SEC = 900  # 采样间隔超 15 分钟的窗不可观测，不计入连续窗
# 无 reset_epoch 真证据时认重置的保守门（ops#795，真实
# 分布重定）：相邻样本间隔 ≤360 秒、used 回落幅度
# （remaining 升幅等价量）≥200 才成候选；回落 ≥1000
# 为强形状证据直接认，弱证据（<1000）还须距上一已认
# 重置 ≥2700 秒（小时级限额窗内弱回落再现是交错碎片，
# 不是新重置）。真实成员回落中位约 393、p25 约 306、
# 最大 990：200 在 p25 之下保低用量时段真重置不漏，
# 碎片由最小重置间隔结构性抑制，不靠抬门槛。带真证据
# 的段不经此门。
NO_EVIDENCE_MAX_INTERVAL_SEC = 360
NO_EVIDENCE_MIN_DROP = 200
NO_EVIDENCE_STRONG_DROP = 1000
NO_EVIDENCE_MIN_RESET_GAP_SEC = 2700
# 占成员共享池的凭据桶前缀白名单（ops#677）：只有 member
# 桶占共享池；clerk-pat（自成一池）、actions-token、
# collector 及任何未登记的未知凭据前缀一律 non_shared。
SHARED_PREFIXES = ("member|",)
NON_SHARED_PREFIX = "actions-token|"  # 旧名兼容，勿再单独判读
# 无桶构成时整份属外池的来源（worldbuild/clerk 计数归
# clerk-pat 桶，collector 归其自身桶）。
NON_SHARED_SOURCES = frozenset({"worldbuild", "clerk", "collector"})
# 多组计数器分组（ops#796）：未来 reset 样本按 reset epoch
# 聚类，60 秒内视为同组时钟抖动；组窗长 3600 秒（core
# 限额窗），reset 距样本超 3660 秒者不是 core 窗下次重置
# （如周配额 reset_at 混入），不进分组、走旧路披露。
GROUP_RESET_CLUSTER_SEC = 60
GROUP_WINDOW_SEC = 3600
GROUP_MAX_AHEAD_SEC = 3660
GROUP_USED_CAP = 5000  # core 限额上限，包络钳制防误报钉死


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


def _coerce_samples(samples):
    """样本入口归一 -> [(epoch, used, reset_epoch|None)]。

    认三形态：(epoch, used)、(epoch, used, reset_epoch) 元组，
    与 dict 样本（envelope_series 输出：at/used/segment/reset，
    或 epoch|t/used/reset_epoch）。dict 带 segment 时段变更
    即重置证据：转成 reset_epoch（上一段 reset 若落在
    (上一读数, 本读数] 内取它、否则取本读数时刻），使文员
    包络证据在切界入口不被剥成 (at, used) 二元组而误过
    保守门（ops#795 验收打回：文员 25 窗被切成 3 窗）。
    dict 无 segment 但 reset（下次重置时刻）变新同理。"""
    raw = []
    for s in samples or []:
        if isinstance(s, dict):
            t = s.get("at", s.get("epoch", s.get("t")))
            if t is None or s.get("used") is None:
                continue
            raw.append((int(t), float(s["used"]),
                        s.get("reset_epoch"), s.get("segment"),
                        s.get("reset")))
        else:
            raw.append((int(s[0]), float(s[1]),
                        s[2] if len(s) > 2 else None, None, None))
    raw.sort(key=lambda x: x[0])
    out, prev = [], None
    for t, u, reset_epoch, segment, reset in raw:
        evidence = (int(reset_epoch)
                    if reset_epoch is not None else None)
        if prev is not None and evidence is None:
            seg_changed = (segment is not None
                           and prev[3] is not None
                           and segment != prev[3])
            reset_changed = (reset is not None
                             and prev[4] is not None
                             and int(reset) > int(prev[4]))
            if seg_changed or reset_changed:
                prev_reset = prev[4]
                evidence = (int(prev_reset)
                            if prev_reset is not None
                            and prev[0] < int(prev_reset) <= t
                            else t)
        out.append((t, u, evidence))
        prev = (t, u, reset_epoch, segment, reset)
    return out


def envelope_boundary_samples(envelope):
    """envelope_series 输出（或其 samples 列表）-> 切界样本
    [(epoch, used, reset_epoch|None)]：段首样本带 reset_epoch
    真证据，喂 window_boundaries/reconcile_series 时不经
    保守门。采集器文员路径应传本函数结果（或直接传
    envelope samples dict 列表，入口同口径归一），不得
    剥成 (at, used) 二元组（ops#795）。"""
    samples = (envelope.get("samples")
               if isinstance(envelope, dict) else envelope)
    return _coerce_samples(samples)


def _clean_samples(samples):
    """戳样本清洗（池总量与窗边界共用同一序列，ops#684）：
    按时刻排序、同刻多读数取最大 used（同刻最新池状态）；
    但同刻带 reset_epoch 的低读数是重置后读数证据，不随
    去重丢弃，作为同刻第二点保留在最大读数之后（重置前
    高读数与重置后低读数同刻并存，边界据此定界）。
    剔除幻影重置的陈旧低段——used 回落过半、随后（至多隔
    3 个读数）爬回回落前水平者，是未同步交错的陈旧戳。
    浅回落保留在序列中，由 _reset_segments 判噪声不切界
    （ops#690）；低段内任一读数带
    reset_epoch 且与上一保留读数不同（上一读数无
    reset_epoch 时须 reset_epoch 不早于上一保留读数时刻，
    旧窗陈旧戳的古 reset_epoch 不算证据）者是真重置证据，
    整段永不清洗——旧格式戳与新格式戳混排时上一读数常无
    reset_epoch，不得因此不认证据。
    样本形态见 _coerce_samples（元组或包络 dict），
    reset_epoch 为造成该读数所属窗的重置时刻。"""
    by_t = {}
    for t, u, reset in _coerce_samples(samples):
        by_t.setdefault(t, []).append((u, reset))
    pts = []
    for t in sorted(by_t):
        readings = by_t[t]
        # 同刻取最大 used（并列取带 reset_epoch 者）
        u, r = max(readings, key=lambda x: (x[0], x[1] is not None))
        pts.append((t, u, r))
        # 同刻 reset_epoch 证据保留：与最大读数所属窗不同的
        # 最低读数作为重置后第二点（同窗低读数是陈旧重复，
        # 不保留）
        evidence = [(uu, rr) for uu, rr in readings
                    if rr is not None and rr != r and uu < u]
        if evidence:
            eu, er = min(evidence)
            pts.append((t, eu, er))
    cleaned, i = [], 0
    while i < len(pts):
        pt = pts[i]
        if cleaned and pt[1] < cleaned[-1][1] / 2:
            prev_t, prev_u, prev_r = cleaned[-1]
            # 向后找爬回点：中间读数全低于 prev 且无重置证据
            j = i
            while (j < len(pts) and j - i <= 3
                   and pts[j][1] < prev_u
                   and not (pts[j][2] is not None
                            and pts[j][2] != prev_r
                            and (prev_r is not None
                                 or pts[j][2] >= prev_t))):
                j += 1
            if j < len(pts) and j - i <= 3 and pts[j][1] >= prev_u:
                i = j  # 陈旧低段整段剔除，从爬回点继续
                continue
        cleaned.append(pt)
        i += 1
    return cleaned


def _reset_segments(pts):
    """实质重置段下标集（ops#690，窗边界与分段共用单点）：
    回落段 ub<ua 为实质重置 iff reset_epoch 落段内，或
    ub 跌破自上次实质重置以来峰值之半且坐实（其后 12 条
    且 900 秒内无读数爬回峰值；envelope_series 坐实窗
    1800 秒会把重置后快速爬升误杀为噪声，故取半窗）。
    浅回落/爬回峰值者是交错噪声，不切界。无 reset_epoch
    真证据的回落段另须过保守门（ops#795 真实分布重定）：
    相邻间隔 ≤NO_EVIDENCE_MAX_INTERVAL_SEC 且回落幅度
    ua-ub ≥NO_EVIDENCE_MIN_DROP；弱形状证据（回落
    <NO_EVIDENCE_STRONG_DROP）还须距上一已认重置
    ≥NO_EVIDENCE_MIN_RESET_GAP_SEC，强回落与带真证据的
    段不受最小间隔限制；无回落段仅带新 reset_epoch
    证据时切界。"""
    out, peak, last_reset_t = set(), 0.0, None
    for idx, ((ta, ua, ra), (tb, ub, rb)) in enumerate(
            zip(pts, pts[1:])):
        peak = max(peak, ua)
        seg_lo = pts[idx - 1][0] if idx else ta
        exact = rb is not None and seg_lo < rb <= tb
        if ub >= ua:
            # 无回落但带新 reset_epoch 证据（重置后首读数
            # 已爬过前峰）：证据定界，不靠形状猜（ops#795
            # 文员包络段首形态）。同窗样本 reset_epoch 相同
            # 者不重复切。
            if not (exact and rb != ra and rb > ta):
                continue
        elif not exact:
            if (tb - ta > NO_EVIDENCE_MAX_INTERVAL_SEC
                    or ua - ub < NO_EVIDENCE_MIN_DROP):
                continue
            if (ua - ub < NO_EVIDENCE_STRONG_DROP
                    and last_reset_t is not None
                    and tb - last_reset_t
                    < NO_EVIDENCE_MIN_RESET_GAP_SEC):
                continue
            if ub > peak / 2:
                continue
            ahead = [u for t, u, _r in pts[idx + 2:idx + 14]
                     if t - tb <= 900]
            if any(u >= peak for u in ahead):
                continue
        out.add(idx)
        peak = ub
        last_reset_t = rb if exact else tb
    return out


def _split_grouped(samples):
    """样本分流 -> (legacy 样本原样列表, groups)。

    groups: {代表 reset epoch: [(t, used), ...]}，只收未来
    reset 样本（t<reset≤t+GROUP_MAX_AHEAD_SEC；tuple 第三元
    或 dict reset/reset_epoch）。reset 为过去时刻者是第 5 条
    的重置证据语义、留在 legacy；无 reset 者同。reset 值
    60 秒内聚类合并、代表取最大值（同组时钟抖动不拆组）。"""
    legacy, grouped = [], []
    for s in samples or []:
        if isinstance(s, dict):
            t = s.get("at", s.get("epoch", s.get("t")))
            if t is None or s.get("used") is None:
                legacy.append(s)
                continue
            reset = s.get("reset")
            if reset is None:
                reset = s.get("reset_epoch")
            t, used = int(t), float(s["used"])
        else:
            t, used = int(s[0]), float(s[1])
            reset = s[2] if len(s) > 2 else None
        if (reset is not None
                and t < int(reset) <= t + GROUP_MAX_AHEAD_SEC):
            grouped.append((t, used, int(reset)))
        else:
            legacy.append(s)
    reps, cluster_min = {}, None
    for reset in sorted({r for _t, _u, r in grouped}):
        # 簇直径受限（非单链相邻差）：链式合并会把相位
        # 相差数百秒的异组并成一簇（独立批评必改）
        if (cluster_min is not None
                and reset - cluster_min
                <= GROUP_RESET_CLUSTER_SEC):
            rep = reps[cluster_min]
        else:
            rep, cluster_min = reset, reset
        reps[reset] = rep
    # 代表取聚类最大值：后到的大值成为代表，旧代表改指它
    groups = {}
    for t, used, reset in grouped:
        rep = reps[reset]
        # 同聚类内代表统一为聚类最大值
        rep = max(r for r, rp in reps.items() if rp == rep)
        groups.setdefault(rep, []).append((t, used))
    return legacy, groups


def _group_coverage_start(groups, t0, t1):
    """分组时代起点：与 [t0,t1] 相交的组窗左端最小值；
    无相交组时 None。左端恰为 t1 亦算：整窗在覆盖之前时
    仍走分组支计 uncovered，不落旧路 uncovered=0。"""
    starts = [ge - GROUP_WINDOW_SEC for ge in groups
              if ge > t0 and ge - GROUP_WINDOW_SEC <= t1]
    return min(starts) if starts else None


def _group_envelope(ge, pts):
    """一组读数 -> (V, env, suppressed_low)：env 为单调包络
    点列，V(t) 为组窗 [ge-3600, ge] 内累计消耗估计——首样本
    前自 (窗首, 0) 线性插值（used 是窗内累计，首读数之前的
    消耗已含在首读数里），样本间线性插值，末样本后按末段
    包络速率外推（单点组按首读数/已历时长）。包络之下被
    抑制的交错低读数计数披露。"""
    gs = ge - GROUP_WINDOW_SEC
    env, suppressed, peak = [], 0, 0.0
    for t, used in sorted(pts):
        t = min(max(t, gs), ge)
        used = min(used, GROUP_USED_CAP)
        if used < peak:
            suppressed += 1
        peak = max(peak, used)
        if env and env[-1][0] == t:
            env[-1] = (t, peak)
        else:
            env.append((t, peak))

    def value(t):
        if t <= gs:
            return 0.0
        if t < env[0][0]:
            return (env[0][1] * (t - gs)
                    / max(1, env[0][0] - gs))
        for (ta, ua), (tb, ub) in zip(env, env[1:]):
            if ta <= t <= tb:
                return ua + (ub - ua) * (t - ta) / max(1, tb - ta)
        if len(env) >= 2 and env[-1][0] > env[-2][0]:
            rate = ((env[-1][1] - env[-2][1])
                    / (env[-1][0] - env[-2][0]))
        else:
            rate = env[-1][1] / max(1, env[-1][0] - gs)
        return env[-1][1] + rate * (t - env[-1][0])

    return value, env, suppressed


def _grouped_pool(groups, t0, t1, gap_max):
    """分组时代窗 [t0,t1] 池消耗：按各组窗界切子段，每子段
    取完整覆盖该子段的各组速率估计中位数合成（各组是重叠
    估计、不求和）；无组覆盖的子段估计 0 且 valid=False。
    返回披露 dict（字段与 pool_total 同形）。"""
    crit = {int(t0), int(t1)}
    for ge in groups:
        for b in (ge - GROUP_WINDOW_SEC, ge):
            if t0 < b < t1:
                crit.add(int(b))
    points = sorted(crit)
    envs = {ge: _group_envelope(ge, pts)
            for ge, pts in groups.items()}
    total = correction = error = 0.0
    uncovered = 0
    for a, b in zip(points, points[1:]):
        if b <= a:
            continue
        rates, extrap_fracs = [], []
        for ge, (value, env, _sup) in envs.items():
            # 单样本组不投票：一点连线外推整窗不可信
            if (len(env) >= 2
                    and ge - GROUP_WINDOW_SEC <= a and ge >= b):
                rates.append((value(b) - value(a)) / (b - a))
                # 子段落在该组样本跨度之外的比例（外推份额）
                outside = (max(0, min(b, env[0][0]) - a)
                           + max(0, b - max(a, env[-1][0])))
                extrap_fracs.append(outside / (b - a))
        if not rates:
            uncovered += b - a
            continue
        med = statistics.median(rates)
        est = med * (b - a)
        total += est
        # 组间离散全额进误差界：中位数估计的不确定性不掩盖
        error += (max(rates) - min(rates)) * (b - a)
        corr = est * statistics.median(extrap_fracs)
        correction += corr
        error += corr
    # 覆盖间隔：分组样本时刻（含窗界外样本对窗内的夹逼）
    times = sorted(t for pts in groups.values() for t, _u in pts)
    max_gap, head, tail = 0, 0, 0
    if times:
        before = [t for t in times if t <= t0]
        inside = [t for t in times if t0 < t < t1]
        after = [t for t in times if t >= t1]
        seq = ([before[-1]] if before else []) + inside \
            + ([after[0]] if after else [])
        for ta, tb in zip(seq, seq[1:]):
            max_gap = max(max_gap, min(tb, t1) - max(ta, t0))
        head = 0 if before else (inside[0] - t0 if inside
                                 else t1 - t0)
        tail = 0 if after else (t1 - inside[-1] if inside
                                else t1 - t0)
        max_gap = max(max_gap, head, tail)
    else:
        max_gap = head = t1 - t0
    return {"pool_total": total,
            "raw_positive": total - correction,
            "correction": correction, "error_bound": error,
            "resets": sum(1 for ge in groups if t0 < ge <= t1),
            "max_gap_sec": max_gap, "head_gap_sec": head,
            "tail_gap_sec": tail,
            "valid": bool(times) and not uncovered
            and max_gap <= gap_max,
            "reset_groups": len(groups),
            "suppressed_low": sum(s for _v, _e, s in envs.values()),
            "uncovered_sec": uncovered}


def _boundary_details(samples, t0, t1):
    """重置界明细 [(界, 不确定带左端)]：界的唯一推导处。
    分组时代（ops#796）界为各组 reset 并集＋覆盖起点，
    旧时代界走旧判据且只取覆盖起点之前者。"""
    legacy, groups = _split_grouped(samples)
    cover = _group_coverage_start(groups, t0, t1)
    if cover is not None:
        legacy = [s for s in legacy
                  if _coerce_samples([s])
                  and _coerce_samples([s])[0][0] < cover]
        out = []
        # 覆盖起点界无条件切（bai11/bai3 审查必改）：无 legacy
        # 样本时窗首未覆盖段也须单独成窗出声，不得并入分组窗
        # 静默当 0
        if t0 < cover < t1:
            out.append((int(cover), None))
        grouped_times = [t for pts in groups.values()
                         for t, _u in pts]
        for ge in sorted(groups):
            if not (t0 < ge < t1):
                continue
            # 界后无样本的尾窗不可观测：不切（与旧路同口径）
            if not any(ge < t <= t1 for t in grouped_times):
                continue
            if ge != cover:
                out.append((int(ge), None))
        legacy_details = _legacy_boundary_details(legacy, t0, t1)
        out = [d for d in legacy_details if d[0] < cover] + out
        out.sort()
        dedup = []
        for d in out:
            if not dedup or dedup[-1][0] < d[0]:
                dedup.append(d)
        return dedup
    return _legacy_boundary_details(samples, t0, t1)


def _legacy_boundary_details(samples, t0, t1):
    pts = _clean_samples(samples)
    resets = _reset_segments(pts)
    out = []
    for idx, ((ta, ua, _ra), (tb, ub, rb)) in enumerate(
            zip(pts, pts[1:])):
        if idx not in resets:
            continue
        # reset_epoch 只在落在回落段内才定界，段外值（如下次
        # 重置时刻）不得把界推迟到段外。回落段左端取 ta 的
        # 前一读数时刻：同刻重置前/后两点并存时 ta==tb，
        # reset_epoch 可早于 ta（上一读数之后即为本段证据）。
        seg_lo = pts[idx - 1][0] if idx else ta
        exact = rb is not None and seg_lo < rb <= tb
        b = rb if exact else tb
        if not (t0 < b < t1):
            continue
        # 界后无采样读数的尾窗不可观测：不切，重置段留在
        # 末窗内由 pool_total 校正并以 valid 披露。
        if not any(b < t <= t1 for t, _u, _r in pts):
            continue
        if not out or out[-1][0] < b:
            out.append((int(b), None if exact else int(ta)))
    return out


def window_boundaries(samples, t0, t1):
    """池子重置窗边界的唯一定义（ops#684）：返回 [t0, ..., t1]，
    相邻两界构成一窗。重置界取 reset_epoch（落在回落段内时）
    或首个重置后读数时刻。消费端（空间曲线/饼图）只许消费
    reconcile_series 的逐窗系列，不得自切。"""
    return ([int(t0)]
            + [b for b, _u in _boundary_details(samples, t0, t1)]
            + [int(t1)])


def _segments(samples, t0, t1):
    """窗内分段：[(a, b, used_a, used_b)]，a<b 均在 [t0,t1] 内；
    窗界落在无重置段内时 used 线性插值。返回 (segments, resets,
    max_gap, head_gap, tail_gap)。"""
    cleaned = _clean_samples(samples)
    reset_idx = _reset_segments(cleaned)
    pts = [(t, u) for t, u, _r in cleaned]
    max_gap = 0
    for (ta, _), (tb, _) in zip(pts, pts[1:]):
        if tb > t0 and ta < t1:
            max_gap = max(max_gap, min(tb, t1) - max(ta, t0))
    segs, resets = [], 0
    for idx, ((ta, ua), (tb, ub)) in enumerate(zip(pts, pts[1:])):
        if tb == ta and idx in reset_idx and t0 <= tb <= t1:
            resets += 1  # 同刻重置证据：切界与计数同口径
            continue
        if tb <= t0 or ta >= t1 or tb == ta:
            continue
        a, b = max(ta, t0), min(tb, t1)
        if idx in reset_idx:  # 实质重置段：用量不可直接观测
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
    """窗 [t0,t1] 池总消耗校正值与披露。samples=[(epoch, used)]，
    或带未来 reset 的分组样本（ops#796，见模块 docstring 第
    7 条）：分组时代走分组估计，旧时代走旧路，两段在覆盖
    起点分界相加、覆盖起点后的旧样本抑制披露不双计。"""
    legacy, groups = _split_grouped(samples)
    cover = _group_coverage_start(groups, t0, t1)
    if cover is None:
        out = _pool_total_legacy(samples, t0, t1, gap_max)
        out.update({"reset_groups": 0, "legacy_suppressed": 0,
                    "suppressed_low": 0, "uncovered_sec": 0})
        return out
    kept, suppressed = [], 0
    for s in legacy:
        coerced = _coerce_samples([s])
        if coerced and coerced[0][0] >= cover:
            if t0 <= coerced[0][0] <= t1:
                suppressed += 1
        else:
            kept.append(s)
    parts = []
    if kept and t0 < cover:
        parts.append(_pool_total_legacy(
            kept, t0, min(t1, cover), gap_max))
    grouped = _grouped_pool(groups, max(t0, cover), t1, gap_max)
    parts.append(grouped)
    # 窗首早于分组覆盖起点且无 legacy part 承载 [t0,cover]
    # 段时，该段无任何样本与覆盖：计 uncovered、valid=False、
    # head_gap 至少 cover−t0，不得静默当 0（bai11/bai3 必改；
    # 同形旧路 valid=False、head_gap=cover−t0 为对照）
    head_uncovered = (int(min(t1, cover) - t0)
                      if t0 < cover and not kept else 0)
    out = {
        "pool_total": sum(p["pool_total"] for p in parts),
        "raw_positive": sum(p["raw_positive"] for p in parts),
        "correction": sum(p["correction"] for p in parts),
        "error_bound": sum(p["error_bound"] for p in parts),
        "resets": sum(p["resets"] for p in parts),
        "max_gap_sec": max([p["max_gap_sec"] for p in parts]
                           + [head_uncovered]),
        "head_gap_sec": max(parts[0]["head_gap_sec"],
                            head_uncovered),
        "tail_gap_sec": parts[-1]["tail_gap_sec"],
        "valid": (all(p["valid"] for p in parts)
                  and not head_uncovered),
        "reset_groups": grouped["reset_groups"],
        "legacy_suppressed": suppressed,
        "suppressed_low": grouped["suppressed_low"],
        "uncovered_sec": (grouped["uncovered_sec"]
                          + head_uncovered),
        "floored_negative": sum(
            p.get("floored_negative", 0.0) for p in parts),
    }
    return out


def _pool_total_legacy(samples, t0, t1, gap_max=GAP_MAX_SEC):
    segs, resets, max_gap, head, tail = _segments(samples, t0, t1)
    rates = [(fb - fa) / (b - a)
             for i, (a, b, fa, fb) in enumerate(segs)
             if fa is not None and b > a and fb >= fa
             and not (i and segs[i - 1][2] is not None
                      and segs[i - 1][3] < segs[i - 1][2])]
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
        if fa is None or b <= a or fb < fa:
            return rate_med
        return (fb - fa) / (b - a)
    head_rate = _seg_rate(segs[0]) if segs else rate_med
    tail_rate = _seg_rate(segs[-1]) if segs else rate_med
    edge = head_rate * head + tail_rate * tail
    correction += edge
    error += edge
    total = raw + correction
    # 池消耗不可为负（ops#796）：交错噪声使净额估计为负时
    # 下限取 0，差额全额进误差界并披露，不静默钳制。
    floored = -total if total < 0 else 0.0
    if floored:
        error += floored
        total = 0.0
    return {"pool_total": total, "raw_positive": raw,
            "correction": correction, "error_bound": error,
            "resets": resets, "max_gap_sec": max_gap,
            "head_gap_sec": head, "tail_gap_sec": tail,
            "floored_negative": floored,
            "valid": bool(segs) and max_gap <= gap_max
            and (bool(rates) or resets == 0)}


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


def _record_categories(rec):
    """记录 -> {类别: 共享量}（by_category 口径）：有桶构成取
    member/无前缀桶的类别段（桶键 | 之后）；无桶取 category
    字段（缺省 total），外池来源不进类别。"""
    buckets = rec.get("buckets") or {}
    if buckets:
        cats = {}
        for k, v in buckets.items():
            if bucket_shared(k):
                cat = str(k).partition("|")[2] or str(k)
                cats[cat] = cats.get(cat, 0.0) + v
        return cats
    if rec.get("source") in NON_SHARED_SOURCES:
        return {}
    return {rec.get("category") or "total":
            float(rec.get("total") or 0)}


def accounted(records, t0, t1, end_inclusive=False,
              count_untimed=True):
    """窗 [t0,t1] accounted（区间分摊＋幂等去重）与披露。
    records=[{source, interval_start, interval_end, buckets|total,
    key?}]，记录须为增量（累计快照契约见模块 docstring 第 2
    条）。账本行形态（ops#684）：ts/sync_ts 是同步时刻、只作
    区间右端，prev_ts/span_start 是上次同步、作区间左端；
    跨窗按区间重叠比例分摊，禁止整行按 ts 归窗。
    interval_start/interval_end 任一为 None 时退化为另一
    端的点记录；两者皆 None 为无时刻记录，按窗首点计（调用方
    应避免）。点记录归窗约定：归 [t0, t1)（t0 点计入、t1 点
    不计，单窗旧口径不变）；end_inclusive=True 时 t1 点亦归
    本窗（逐窗系列仅末窗开启：内部边界点归后窗、全程 t0 点
    归首窗、t1 点归末窗，边界点恰入账一次，不静默丢弃）。
    点记录入账量在 point_assigned 披露。"""
    seen, dup = set(), 0
    total = non_shared = 0.0
    by_source = {}
    by_category = {}
    non_by_bucket = {}
    untimed = point_assigned = 0.0
    for rec in records:
        _s = next((rec[k] for k in
                   ("interval_start", "prev_ts", "span_start")
                   if rec.get(k) is not None), None)
        _e = next((rec[k] for k in
                   ("interval_end", "ts", "sync_ts")
                   if rec.get(k) is not None), None)
        if _s is None and _e is None:
            if not count_untimed:
                continue
            start = end = int(t0)
        elif _s is None:
            start = end = int(_e)
        elif _e is None:
            start = end = int(_s)
        else:
            start, end = int(_s), int(_e)
        shared, non, non_buckets = _record_total(rec)
        _buckets = rec.get("buckets") or {}
        key = rec.get("key") or (rec.get("source"), start, end,
                                 shared + non,
                                 tuple(sorted(_buckets.items())))
        if key in seen:
            dup += 1
            continue
        seen.add(key)
        if end > start:
            frac = max(0, min(end, t1) - max(start, t0)) / (end - start)
        elif _s is None and _e is None:
            frac = 1.0  # 无时刻行按窗首计（count_untimed 已门控）
        else:
            frac = 1.0 if (t0 <= end < t1
                           or (end_inclusive and end == t1)
                           or end == t1 == t0) else 0.0
        if frac:
            total += shared * frac
            non_shared += non * frac
            for pool, v in non_buckets.items():
                non_by_bucket[pool] = (non_by_bucket.get(pool, 0.0)
                                       + v * frac)
            if _s is None and _e is None:
                untimed += shared * frac
            elif end <= start:
                point_assigned += shared * frac
            src = rec.get("source") or "?"
            if shared * frac:
                by_source[src] = (by_source.get(src, 0.0)
                                  + shared * frac)
            for cat, v in _record_categories(rec).items():
                by_category[cat] = by_category.get(cat, 0.0) + v * frac
    return {"accounted": total, "non_shared": non_shared,
            "non_shared_by_bucket": non_by_bucket,
            "by_source": by_source, "by_member": dict(by_source),
            "by_category": by_category, "untimed": untimed,
            "point_assigned": point_assigned,
            "duplicates_dropped": dup}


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


def reconcile_window(samples, records, t0, t1, gap_max=GAP_MAX_SEC,
                     end_inclusive=False, count_untimed=True):
    """单窗对账：池总量（校正）/accounted（分摊）/residual/占比
    与全部披露字段。valid=False 的窗不计入连续窗。
    end_inclusive 语义同 accounted（点记录 t1 点归本窗），
    缺省 False 保持单窗旧口径 [t0, t1)。"""
    pool = pool_total(samples, t0, t1, gap_max=gap_max)
    acc = accounted(records, t0, t1, end_inclusive=end_inclusive,
                    count_untimed=count_untimed)
    residual = pool["pool_total"] - acc["accounted"]
    ratio = residual / pool["pool_total"] if pool["pool_total"] else None
    return {**pool, **acc, "window": [t0, t1], "start": t0, "end": t1,
            "residual": residual, "residual_ratio": ratio}



# ---------- clerk-pat 池读数口径与对账（ops#679） ----------
# 摆动成因（2026-12-19 实测＋代码核读）：旧发射文档只有一个
# last_used——record_response 全进程单值，clerk 进程里
# clerk-pat/actions-token 两池互相覆盖（buckets 只有
# actions-token 的文档 last_used 是 actions 池读数），core 与
# search/graphql 两 resource 亦然；worldbuild 文档虽只有
# clerk-pat 桶，序列仍呈两条交错单调曲线（高低交替、约 2 倍），
# 且文档不带 reset，下降无法区分真重置与交错低读数。本节定
# 单一口径：读数 = (pool, resource, used, remaining, reset,
# at, source)，发射端按池分开（gh.transport readings）；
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
    suppressed_low}，samples 每条带 segment 段号、段首带
    reset_epoch 证据，段内 used 单调，可直接喂
    window_boundaries/reconcile_series 切窗（入口归一
    保留证据），或经 envelope_boundary_samples 转换；
    不得剥成 (at, used) 二元组再切界（ops#795）。已知局限：legacy 下重置后用量在
    坐实窗内爬回旧包络之上时重置不可见、实际消耗低估，
    新文档带 reset 后此局限消失。"""
    pts = sorted(readings or [], key=lambda r: (r["at"], r["used"]))
    samples, resets, suppressed = [], 0, 0
    seg, env, seg_reset, seg_epoch = -1, None, None, None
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
            # 段首证据：上一段已知 reset 落在界内取它，
            # 否则取段首读数时刻；随样本带出，消费端剥
            # 二元组时亦可保留第三元（ops#795）。
            seg_epoch = (int(seg_reset)
                         if seg > 0 and seg_reset is not None
                         and samples
                         and samples[-1]["at"] < int(seg_reset)
                         <= int(pt["at"])
                         else int(pt["at"]) if seg > 0 else None)
            env, seg_reset = used, reset
        else:
            env = max(env, used)
            if seg_reset is None:
                seg_reset = reset
        samples.append({"at": int(pt["at"]), "used": env,
                        "remaining": pt.get("remaining"),
                        "reset_epoch": seg_epoch if new_seg else None,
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


def reconcile_series(samples, records, t0, t1, gap_max=GAP_MAX_SEC):
    """逐窗系列（ops#684 唯一消费面）：边界由 window_boundaries
    单点推导，逐窗 reconcile_window，totals 为逐窗求和。
    返回 {boundaries, windows, totals}；每窗含 start/end、
    pool_total、accounted、residual、non_shared、by_member、
    by_category 与 valid/resets 等披露。空间曲线与饼图只读
    本系列，范围汇总走 sum_windows（整窗并集）。"""
    details = _boundary_details(samples, t0, t1)
    bounds = [int(t0)] + [b for b, _u in details] + [int(t1)]
    windows = []
    for i, (a, b) in enumerate(zip(bounds, bounds[1:])):
        w = reconcile_window(
            samples, records, a, b, gap_max=gap_max,
            # 点记录 [a,b) 归窗、仅末窗含全程 t1 点：
            # t0/内部边界/t1 点各恰入账一次
            end_inclusive=(i == len(bounds) - 2),
            count_untimed=(i == 0))
        # 本窗左界的不确定带 [上一读数, 界]；首窗/reset_epoch
        # 精确定界为 None。
        w["boundary_uncertainty"] = (
            [details[i - 1][1], a]
            if i and details[i - 1][1] is not None else None)
        windows.append(w)
    totals = {k: sum(w[k] for w in windows) for k in
              ("pool_total", "accounted", "residual", "non_shared")}
    for field in ("by_member", "by_category",
                  "non_shared_by_bucket"):
        agg = {}
        for w in windows:
            for k, v in w[field].items():
                agg[k] = agg.get(k, 0.0) + v
        totals[field] = agg
    totals["window"] = [int(t0), int(t1)]
    totals["valid"] = all(w["valid"] for w in windows)
    totals["invalid_windows"] = sum(
        1 for w in windows if not w["valid"])
    totals["untimed"] = sum(w["untimed"] for w in windows)
    totals["point_assigned"] = sum(
        w["point_assigned"] for w in windows)
    # 去重在逐窗各报一次，totals 取最大值不求和防虚增
    totals["duplicates_dropped"] = max(
        (w["duplicates_dropped"] for w in windows), default=0)
    return {"boundaries": bounds, "windows": windows,
            "totals": totals}


def sum_windows(windows, t0, t1, expand=False):
    """范围汇总=整窗并集（ops#684）：只并完整落在 [t0,t1] 内
    的窗（不切窗、不按钟表范围重算），披露实际覆盖区间
    covered=[首窗 start, 末窗 end]（无整窗时 None）与窗数；
    两侧（池子/账本）恒同界，未归因不再因切分不一致为负。
    expand=True 时先把范围扩到窗边界（并入与范围重叠的整
    窗），供「近 N 小时」这类不对齐范围使用，covered 披露
    扩后实际区间。valid 传播：任一入选窗 invalid 则汇总
    valid=False 并报 invalid_windows 数。"""
    if expand:
        sel = [w for w in windows
               if w["start"] < t1 and w["end"] > t0]
    else:
        sel = [w for w in windows
               if w["start"] >= t0 and w["end"] <= t1]
    sel.sort(key=lambda w: w["start"])
    out = {k: sum(w[k] for w in sel) for k in
           ("pool_total", "accounted", "residual", "non_shared")}
    for field in ("by_member", "by_category",
                  "non_shared_by_bucket"):
        agg = {}
        for w in sel:
            for k, v in w[field].items():
                agg[k] = agg.get(k, 0.0) + v
        out[field] = agg
    out["valid"] = bool(sel) and all(w["valid"] for w in sel)
    out["invalid_windows"] = sum(
        1 for w in sel if not w["valid"])
    out["windows"] = len(sel)
    out["covered"] = ([sel[0]["start"], sel[-1]["end"]]
                      if sel else None)
    return out
