"""计量：共享 GitHub REST 配额用了多少、还剩多少、谁用的。

只回答这一个问题。一条管道只算一次，两个消费者共用同一份结果：
额度门读 gate_view，面板只读 panel_payload，不许各自重算。

口径（定版，删代码不删口径）：
- 限额按账号不按令牌：一个账号一个池。同账号的多个凭据（成员 PAT、
  clerk PAT）同绑一池；同一计数器经任何通道读到的都是同一笔钱。
- 总量只来自计数器直读，永不由归因戳求和；同一窗的总量 = 窗内读数
  的最大值。双计数器 A=/rate_limit、B=issues 探测头，相位错开，
  只读一个会系统性漏量，所以两个都读、取大。
- 计数器身份在读取时记录（读数自带 account/counter/read_at/via），
  永不事后靠相位聚类猜身份；raw 载荷里混的同名字段不采信。
- 窗 = [reset_at-3600, reset_at)，键 = (账号, reset_at)。
- 未归因 = 总量 - 已归因，是独立残差字段：不 clamp、不并入任何
  类别；为负 = 测量坏了，整窗作废留档，信号随 warnings 发布。
- 组织通道（注册表 kind=org 的凭据）退出归因：其调用不进任何归因
  维度，消耗只体现在残差里，量记在窗的 org_excluded 披露。
- 未登记凭据的调用隔离披露，不猜池。归因戳按自己记录的段
  reset_at 入窗；没有对应读数的窗不存在，落在窗外的戳隔离，
  永不跨窗挪。带 id 的调用记录按 id 去重（同一笔只记一次）；
  同 id 异载荷是数据冲突，后到者隔离披露，不静默吞。±5 秒
  偏差内有多个候选窗即多窗歧义，隔离不猜。读数 read_at 落在
  自己窗外（[reset_at-3600, reset_at) 之外）隔离披露，t 不钳制
  冒充窗内读数。隔离按原因聚合计数进 warnings（后端
  publish-status），不逐条刷屏、不进面板 payload/前端。
"""

WINDOW_SEC = 3600
DAY_SEC = 24 * 3600
COUNTERS = ("A", "B")
CRED_KINDS = ("member", "clerk", "org")
# 凭据注册表（ops#914 单池口径）：member 与 clerk-pat 同绑
# account 池；tssl-org 组织通道退出归因、量入残差。
REGISTRY = {
    "member": {"account": "account", "kind": "member"},
    "clerk-pat": {"account": "account", "kind": "clerk"},
    "tssl-org": {"account": "account", "kind": "org"},
}


class MeterError(Exception):
    """计量拒绝一份输入（读数、调用记录或注册表形状不合法）。"""


# ---------- 计数器读数 ----------

def _check_int(name, value, lo):
    if isinstance(value, bool) or not isinstance(value, int):
        raise MeterError(f"{name} 须为整数: {value!r}")
    if value < lo:
        raise MeterError(f"{name} 须 >= {lo}: {value!r}")
    return value


def stamp_reading(account, counter, raw, read_at, via=None):
    """通道返回的原始读数 -> 带身份的读数 dict。

    身份只认本函数的参数（counter 是哪个端点产的、via 是哪条凭据
    通道读的、read_at 是读取时刻），raw 里混了同名字段也不采信。
    raw 须含 used/limit/reset_at。
    """
    if counter not in COUNTERS:
        raise MeterError(f"未知计数器: {counter!r}")
    if not isinstance(account, str) or not account:
        raise MeterError(f"account 须为非空字符串: {account!r}")
    read_at = _check_int("read_at", read_at, 1)
    if not isinstance(raw, dict):
        raise MeterError(f"读数须为 dict: {raw!r}")
    try:
        used = _check_int("used", raw["used"], 0)
        limit = _check_int("limit", raw["limit"], 1)
        reset_at = _check_int("reset_at", raw["reset_at"], 1)
    except KeyError as e:
        raise MeterError(f"读数缺字段 {e}") from e
    return {
        "account": str(account), "counter": counter, "via": via,
        "used": used, "limit": limit, "reset_at": reset_at,
        "read_at": read_at,
    }


def read_counters(source, account, now, via=None):
    """source(counter_id) -> raw dict | None：逐个计数器直读并打身份。

    读不到（返回 None 或抛错）的计数器跳过：单计数器读数仍可用，
    缺了谁从汇总窗的 counters 构成上看得出来，不假装读全了。
    """
    out, errors = [], []
    for counter in COUNTERS:
        try:
            raw = source(counter)
            if raw is None: errors.append(f"计数器{counter} 无读数"); continue
            out.append(stamp_reading(account, counter, raw, now, via=via))
        except Exception as e:
            errors.append(f"计数器{counter} 读失败隔离: {e}")
    read_counters.last_errors = errors
    return out


# ---------- 归因与汇总 ----------

def _check_call(call):
    if not isinstance(call, dict):
        raise MeterError(f"调用记录须为 dict: {call!r}")
    for f in ("credential", "actor", "category"):
        if not isinstance(call.get(f), str) or not call[f]:
            raise MeterError(f"调用记录缺 {f}: {call!r}")
    _check_int("count", call.get("count"), 1)
    _check_int("reset_at", call.get("reset_at"), 1)
    cid = call.get("id")
    if cid is not None and (isinstance(cid, bool)
                            or not isinstance(cid, (str, int))):
        raise MeterError(f"调用记录 id 非法: {cid!r}")


def _bump(d, key, n):
    d[key] = d.get(key, 0) + n


def _current(r):
    """一条读数 -> 当前视图（额度门 √t 判读所需的全部字段）。"""
    start = r["reset_at"] - WINDOW_SEC
    t = (r["read_at"] - start) / WINDOW_SEC
    return {
        "counter": r["counter"], "used": r["used"], "limit": r["limit"],
        "remaining": r["limit"] - r["used"],
        "used_pct": r["used"] / r["limit"],
        "reset_at": r["reset_at"], "window_start": start,
        # t 不钳制：窗外读数已在 summarize 隔离，进到这里的
        # read_at 必在窗内，t 自然在 [0,1)。
        "t": t, "read_at": r["read_at"],
    }


def _reading_error(r):
    """读数形状校验，返回错误说明或 None。窗外读数单独判（隔离
    理由不同），不在此列。"""
    if not isinstance(r, dict):
        return f"读数非 dict: {r!r}"
    if not isinstance(r.get("account"), str) or not r["account"]:
        return f"account 非法: {r.get('account')!r}"
    if r.get("counter") not in COUNTERS:
        return f"未知计数器: {r.get('counter')!r}"
    for f, lo in (("used", 0), ("limit", 1), ("reset_at", 1),
                  ("read_at", 1)):
        try:
            _check_int(f, r.get(f), lo)
        except MeterError as e:
            return str(e)
    if r["used"] > r["limit"]:
        return f"used>limit 隔离: {r['used']}>{r['limit']}"
    return None


def summarize(readings, calls, registry):
    """读数 + 调用记录 + 凭据注册表 -> 汇总（本模块唯一的计算）。

    registry: {credential: {"account": 账号, "kind": member|clerk|org}}。
    调用记录: {credential, actor, category, count, reset_at[, id]}，
    账号只从注册表来，记录本身不带账号。

    返回 {
      "accounts": {账号: {"windows": [窗...], "current": 当前视图|None}},
      "voided": [作废窗...], "quarantine": [隔离的调用记录...],
      "quarantined_readings": [隔离的读数...],
      "warnings": [str...]（作废/隔离/org_excluded 全部披露）,
    }
    窗 dict: {account, reset_at, start, total, limit, counters,
              by_credential, by_actor, by_category, attributed,
              unattributed, org_excluded}。
    坏读数/坏调用只隔离自己、其余照算；注册表形状非法是配置
    错误，整份拒绝（MeterError），不猜。
    """
    if not isinstance(readings,(list,tuple)) or not isinstance(calls,(list,tuple)):
        raise MeterError("readings/calls 须为 list")
    if not isinstance(registry, dict) or not registry:
        raise MeterError(f"注册表须为非空 dict: {registry!r}")
    for cred, reg in registry.items():
        if not isinstance(reg, dict) or reg.get("kind") not in CRED_KINDS \
                or not isinstance(reg.get("account"), str) \
                or not reg["account"]:
            raise MeterError(f"注册表条目非法: {cred!r} -> {reg!r}")

    warnings = []
    quarantine = []
    quarantined_readings = []

    def quarantine_call(call, reason):
        # 明细只留后端 quarantine 列表；warnings 按原因聚合，
        # 不逐条生成原始报错刷屏（no_window 曾刷满面板）。
        quarantine.append({**call, "reason": reason})

    # 读数先过形状+窗内校验：窗外读数隔离，不钳 t、不进总量/current。
    good_readings = []
    for r in readings or []:
        err = _reading_error(r)
        if err is None and not (r["reset_at"] - WINDOW_SEC
                                <= r["read_at"] < r["reset_at"]):
            err = (f"read_at {r['read_at']} 落在窗 "
                   f"[{r['reset_at'] - WINDOW_SEC}, {r['reset_at']}) 外")
            reason = "reading_outside_window"
        else:
            reason = "malformed_reading"
        if err is not None:
            entry = dict(r) if isinstance(r, dict) else {"raw": repr(r)}
            entry.update({"reason": reason, "error": err})
            quarantined_readings.append(entry)
            warnings.append(f"隔离读数 {reason}: {err}")
            continue
        good_readings.append(r)

    windows = {}
    for r in good_readings:
        key = (r["account"], r["reset_at"])
        w = windows.get(key)
        if w is None:
            w = windows[key] = {
                "account": r["account"], "reset_at": r["reset_at"],
                "start": r["reset_at"] - WINDOW_SEC,
                "total": -1, "limit": 0, "counters": set(),
                "by_credential": {}, "by_actor": {}, "by_category": {},
                "attributed": 0, "org_excluded": 0,
            }
        if r["used"] > w["total"]:
            w["total"], w["limit"] = r["used"], r["limit"]
        w["counters"].add(r["counter"])

    seen_ids = {}  # id -> 首见载荷指纹
    for call in calls or []:
        try:
            _check_call(call)
        except MeterError as e:
            bad = dict(call) if isinstance(call, dict) \
                else {"raw": repr(call)}
            quarantine_call({**bad, "error": str(e)}, "malformed_call")
            continue
        cid = call.get("id")
        if cid is not None:
            fingerprint = tuple(sorted(
                (k, repr(v)) for k, v in call.items() if k != "id"))
            if cid in seen_ids:
                if seen_ids[cid] == fingerprint:
                    continue  # 同 id 同载荷：同一笔，只记一次
                quarantine_call(call, "duplicate_id_conflict")
                continue
            seen_ids[cid] = fingerprint
        reg = registry.get(call["credential"])
        if reg is None:
            quarantine_call(call, "unregistered")
            continue
        w = windows.get((reg["account"], call["reset_at"]))
        if w is None:
            # 同窗 reset 秒级偏差：账本段 reset 来自响应头
            # x-ratelimit-reset，读数窗 reset 来自 /rate_limit
            # 体，两者实测差 1-2 秒；±5 秒内只有一个候选窗时
            # 即同一窗，不是跨窗挪（窗长 3600 秒，偏差三数量
            # 级更小）。多个候选 = 多窗歧义，隔离不猜最近者。
            near = [x for (acct, reset), x in windows.items()
                    if acct == reg["account"]
                    and abs(reset - call["reset_at"]) <= 5]
            if len(near) == 1:
                w = near[0]
            elif len(near) > 1:
                quarantine_call(call, "ambiguous_window")
                continue
        if w is None:
            quarantine_call(call, "no_window")
            continue
        if reg["kind"] == "org":
            w["org_excluded"] += call["count"]
            continue
        n = call["count"]
        w["attributed"] += n
        _bump(w["by_credential"], call["credential"], n)
        _bump(w["by_actor"], call["actor"], n)
        _bump(w["by_category"], call["category"], n)

    accounts = {}
    voided = []
    for w in windows.values():
        w["counters"] = sorted(w["counters"])
        w["unattributed"] = w["total"] - w["attributed"]
        if w["org_excluded"]:
            warnings.append(
                f"组织通道排除归因 {w['account']}@{w['reset_at']}: "
                f"org_excluded={w['org_excluded']}（计入残差，"
                "不进归因维度）")
        if w["unattributed"] < 0:
            voided.append(w)
            accounts.setdefault(w["account"],{"windows":[],"current":None})
            warnings.append(
                f"窗作废 {w['account']}@{w['reset_at']}: "
                f"归因 {w['attributed']} > 总量 {w['total']}")
            continue
        acct = accounts.setdefault(
            w["account"], {"windows": [], "current": None})
        acct["windows"].append(w)
    for acct in accounts.values():
        acct["windows"].sort(key=lambda w: w["reset_at"])

    voided_keys={(w["account"],w["reset_at"]) for w in voided}
    latest = {}
    for r in good_readings:
        if (r["account"],r["reset_at"]) in voided_keys:
            continue  # 作废窗坏读数不作 current
        k = (r["account"], r["counter"])
        if k not in latest or r["read_at"] > latest[k]["read_at"]:
            latest[k] = r
    freshest = {}
    for (account, _c), r in latest.items():
        freshest.setdefault(account, []).append(r)
    for account, rs in freshest.items():
        best = max(rs, key=lambda r: r["used"] / r["limit"])
        acct = accounts.setdefault(
            account, {"windows": [], "current": None})
        cur=_current(best); cur["stale"]=bool(voided_keys and max((x[1] for x in voided_keys if x[0]==account),default=0)>best["reset_at"]); acct["current"]=cur

    from collections import Counter
    for reason, n in sorted(Counter(
            q["reason"] for q in quarantine).items()):
        total = sum(q.get("count") or 0 for q in quarantine
                    if q["reason"] == reason
                    and isinstance(q.get("count"), int))
        warnings.append(f"隔离调用 {reason}: {n} 条 count合计{total}")
    return {"accounts": accounts, "voided": voided,
            "quarantine": quarantine,
            "quarantined_readings": quarantined_readings,
            "warnings": warnings}


# ---------- 两个消费者视图 ----------

def gate_view(summary):
    """额度门视图：{账号: 当前视图}。used_pct 与 √t 判读只看这一份。"""
    return {a: v["current"] for a, v in summary["accounts"].items()
            if v["current"] is not None}


def panel_payload(summary, now):
    """面板唯一数据源：24h 窗序列 + 当前余量 + 构成。面板只读不算。

    作废窗不进序列（坏数字不呈现）；隔离只给计数，明细与
    warnings 留后端 publish-status，不进面板/前端。org_excluded 逐窗在窗
    dict 里、逐账号在 org_excluded 合计里披露。
    """
    lo = now - DAY_SEC
    accounts = {}
    for account, v in summary["accounts"].items():
        series = [w for w in v["windows"]
                  if w["reset_at"] > lo and w["start"] < now]
        accounts[account] = {
            "current": v["current"], "windows": series,
            "org_excluded": sum(w["org_excluded"] for w in series),
        }
    return {
        "generated_at": now, "accounts": accounts,
        "voided_count": len(summary["voided"]),
        "quarantine_count": len(summary["quarantine"]),
    }
