"""发布器：面板 payload 与共享 facts 缓存的周期刷新者之一。

去中心化后本模块不再是义务的中心生产者：义务由成员 cli next
本地 derive，共享的只有贵的那部分——facts＋members 缓存
（world 分支 snapshot/，见 cli.load_cache/refresh_cache）。
world 模式就是「顺手刷新一次缓存」的中心侧备份（成员唤醒时
也会刷，CAS 竞态单赢家）；panel 模式本地聚合产面板 payload.json＋空间三辅助文件
（形状与线上兼容，前端零改动），输入是共享 readings 缓存
（snapshot/readings.json）＋成员戳归因，任何成员可跑。

成员戳单一来源：stamps 分支 stamps/<成员>.json，汇算
实现在 cli.merge_stamps（成员刷新缓存与本模块共用一个）。

失败语义：任一输入读不到/空板/空名册 → 不覆盖上一份好产出，
警告写 publish-status.json，退出码非零。静默发空缓存会让
全队看到假「没活」（2026-12-26 22:13 实证），最不许犯。

用法：publish.py [all|world|panel] --out DIR [--board DIR]
      [--members FILE] [--stamps DIR] [--readings FILE]
      [--calls FILE] [--registry FILE] [--now EPOCH]
      [--stamps-sync api] [--snapshot-push api]"""

import json
import os
import re
import subprocess
import sys
import time
import types
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cli
import derive
import ledger
import meter

SCHEMA = 2


class PublishError(Exception):
    """发布拒绝：输入读不到或形状不合法（不覆盖旧产出）。"""


# ---------------------------------------------------------------- 基础

def write_json(path, obj):
    """原子写 JSON：同目录临时文件＋改名，读者永不见半份。"""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, path)


def _facts(gh, rows, warnings=None):
    # 单行坏在 collect_facts 内隔离警告、其余照常发；
    # 这里只剩整通道级失败才拒发保旧产出。
    try:
        return cli.collect_facts(gh, rows, warnings=warnings)
    except Exception as e:
        raise PublishError(f"GitHub 事实读不到: {e}") from e


def _meter_summary(readings, calls, registry):
    try:
        return meter.summarize(list(readings or []),
                               list(calls or []), registry or {})
    except meter.MeterError as e:
        raise PublishError(f"计量输入不合法: {e}") from e


# ---------------------------------------------------------------- world

def run_world(board, gh, members, out_dir, now, config=None,
              warnings=None):
    """刷新共享缓存（facts＋members）到 out_dir。空板/空名册
    响亮失败保旧缓存——只可能是目录指错或戳同步坏了。"""
    rows = list(board.rows.values())
    if not rows or not members:
        raise PublishError(
            f"拒绝发布空缓存：板行 {len(rows)}、成员 {len(members or {})}")
    # facts 缓存还在新鲜线内就不重采：采集一轮实测 144 次
    # REST、2 分多钟，调度每 5 分钟跑一遍等于系统自己吃掉
    # 全队额度大头。成员表照常刷新（戳同步便宜），facts 沿用。
    # 既有缓存可缺失/损坏（首跑、坏缓存）：那就重采，
    # 不能把「没有旧缓存」当发布失败——首跑永远发不出。
    try:
        existing = _load_json_file(
            os.path.join(out_dir, "facts.json"), "facts 缓存") or {}
    except PublishError:
        existing = {}
    if existing.get("generated_at") \
            and 0 <= now - existing["generated_at"] \
            <= cli.CACHE_MAX_AGE_SEC \
            and isinstance(existing.get("facts"), dict) \
            and existing["facts"]:
        cli.write_cache(out_dir, existing["facts"], members,
                        existing["generated_at"])
        return existing["facts"]
    facts = _facts(gh, rows, warnings=warnings)
    cli.write_cache(out_dir, facts, members, now)
    return facts


def push_snapshot(out_dir, repo, branch, now, gh=None, push=None):
    """把 out_dir 的 facts.json＋members.json 推到 repo@branch
    的 snapshot/ 下（整批一提交）。内容未变且已推缓存未超
    新鲜线才跳过；超线必须重推推进 generated_at，不许内容门
    把停摆冻成「成功」。返回状态 dict（永不抛错）。"""
    import hashlib
    state_path = os.path.join(out_dir, ".snapshot-pushed.json")
    try:
        docs = {}
        h = hashlib.sha256()
        names = ["facts.json", "members.json"]
        if os.path.isfile(os.path.join(out_dir, "readings.json")):
            names.append("readings.json")
        for name in names:
            doc = _load_json_file(os.path.join(out_dir, name),
                                  "共享缓存")
            docs[name] = doc
            h.update(json.dumps(
                {k: v for k, v in doc.items()
                 if k != "generated_at"},
                ensure_ascii=False, sort_keys=True).encode())
        digest = h.hexdigest()
        generated_at = docs["facts.json"].get("generated_at")
        state = {}
        if os.path.isfile(state_path):
            state = _load_json_file(state_path, "缓存分发状态") or {}
        if state.get("digest") == digest \
                and state.get("generated_at") \
                and now - state["generated_at"] <= cli.CACHE_MAX_AGE_SEC:
            return {"ok": True, "skipped": "unchanged",
                    "generated_at": generated_at}
        pairs = [(f"snapshot/{name}", os.path.join(out_dir, name))
                 for name in names]
        push = push if push is not None else cli.branch_batch_push(
            repo, branch)
        push(pairs, f"v2 facts 缓存刷新 {generated_at}", [])
        write_json(state_path, {"digest": digest,
                                "generated_at": generated_at,
                                "pushed_at": now})
        return {"ok": True, "generated_at": generated_at,
                "files": len(pairs)}
    except Exception as e:
        return {"ok": False, "detail": str(e)[:300]}



# ---------------------------------------------------------------- readings 缓存
#
# 面板去中心化：双计数器读数与归因调用进共享缓存
# snapshot/readings.json（world 分支），与 facts 同模式——
# 新鲜直接用、过期唤醒成员顺手刷新、CAS 单赢家。保留窗
# 48 小时（面板看 8 小时窗曲线＋24h 序列）。归因调用从
# 成员戳 gm_segments 累积，gm_cum 去重：同一戳读多少次
# 只入账一次；漏读中间戳的增量进残差，不猜。

READINGS_KEEP_SEC = 48 * 3600


def merge_readings_cache(old, new_readings, members, now):
    old = old or {}
    readings, seen = [], set()
    for r in list(old.get("readings") or []) + list(new_readings or []):
        if r.get("reset_at", 0) < now - READINGS_KEEP_SEC:
            continue
        key = (r.get("account"), r.get("counter"), r.get("reset_at"),
               r.get("read_at"), r.get("used"))
        if key in seen:
            continue
        seen.add(key)
        readings.append(r)
    readings.sort(key=lambda r: (r.get("read_at") or 0,
                                 str(r.get("counter"))))
    # 段计数是账本累积快照（同一 reset 内只涨不跌），入账只记
    # 增量：seen_seg 记每人每段每类已入账量，delta=现值-已入账。
    # 整段重复入账会随 cum 每涨一次把全段再记一遍（过归因）。
    # 旧缓存无 seen_seg 不反推已入账量（反推靠猜主人）：归因
    # 部分（calls/seen_cum）整份丢弃重建，读数本身有效保留；
    # 文件层隔离在 load_readings_cache。
    seen_seg = old.get("seen_seg")
    if isinstance(seen_seg, dict) and all(
            isinstance(v, dict) for v in seen_seg.values()) \
            and isinstance(old.get("seen_cum") or {}, dict):
        calls = [c for c in old.get("calls") or []
                 if c.get("reset_at", 0) >= now - READINGS_KEEP_SEC]
        seen_cum = dict(old.get("seen_cum") or {})
    else:
        if old.get("calls") or old.get("seen_cum"):
            print("警告：readings 旧缓存无 seen_seg，归因整份"
                  "丢弃重建（不反推）", file=sys.stderr)
        calls, seen_cum, seen_seg = [], {}, {}
    call_ids = {c.get("id") for c in calls}
    for actor, rec in sorted((members or {}).items()):
        cum = (rec or {}).get("gm_cum")
        if not isinstance(cum, int) or cum <= seen_cum.get(actor, -1):
            continue
        mine = seen_seg.setdefault(actor, {})
        for seg in rec.get("gm_segments") or []:
            reset = seg.get("reset")
            if not reset or reset < now - READINGS_KEEP_SEC:
                continue
            for key, count in sorted((seg.get("counts") or {}).items()):
                parts = key.split("|")
                if len(parts) != 3:
                    # 段键只有 凭据|actor|类别 三段一种形态，
                    # 旧两段键已删：跳过并警告，不猜 actor。
                    print(f"警告：gm_segments 段键形状不合法"
                          f"（{actor}: {key!r}），跳过该段",
                          file=sys.stderr)
                    continue
                label, who, category = parts
                # actor 空：文员凭据归文员，其余归戳主人；
                # actor 明示（world/clerk）原样保留成饼图块。
                who = who or ("clerk" if label == "clerk-pat"
                              else actor)
                if not isinstance(count, int) or count <= 0:
                    continue
                skey = f"{reset}|{label}|{who}|{category}"
                delta = count - mine.get(skey, 0)
                mine[skey] = max(mine.get(skey, 0), count)
                if delta <= 0:
                    continue
                cid = f"{actor}:{reset}:{key}:{mine[skey]}"
                if cid in call_ids:
                    continue
                call_ids.add(cid)
                calls.append({"credential": label, "actor": who,
                              "category": category, "count": delta,
                              "reset_at": reset, "id": cid})
        seen_cum[actor] = cum
    # generated_at 只认最后一条读数时刻：合并时刻冒充新鲜会
    # 让陈旧判断永不触发、读数冻结。
    gen = max((r.get("read_at") or 0 for r in readings),
              default=old.get("generated_at") or now)
    return {"generated_at": gen, "readings": readings,
            "calls": calls, "seen_cum": seen_cum,
            "seen_seg": seen_seg}


def load_readings_cache(cache_dir):
    path = os.path.join(cache_dir, "readings.json")
    if not os.path.isfile(path):
        return None
    try:
        doc = _load_json_file(path, "readings 缓存")
    except PublishError:
        doc = None
    if not isinstance(doc, dict) \
            or not isinstance(doc.get("readings"), list) \
            or not isinstance(doc.get("calls"), list) \
            or not isinstance(doc.get("seen_cum"), dict) \
            or not isinstance(doc.get("seen_seg"), dict):
        # 坏/旧形缓存（无 seen_seg 的旧缓存同列）隔离改名
        # 不静默清零：48h 归因账本丢了要看得见；回 None
        # 由调用方重建，不反推已入账量。
        try: os.replace(path, path + ".bad")
        except OSError: pass
        print(f"警告：readings 缓存损坏/旧形，已隔离 {path}.bad，"
              "将重建", file=sys.stderr)
        return None
    return doc


def read_counters(gh, now):
    """双计数器直读 -> meter 读数列表。A=/rate_limit 体，
    B=issues 探针头（gh 通道若提供 counter_b）。单路坏只
    警告该路、另一路照常入账（构成从窗 counters 看得出）；
    双路都坏返回空表，调用方保留旧缓存不推进 generated_at，
    不拿空读数冒充新鲜。"""
    out = []
    raw = None
    try:
        if gh is not None and hasattr(gh, "rate_limit"):
            raw = gh.rate_limit()
        elif gh is not None and hasattr(gh, "_api"):
            body = gh._api("GET", "/rate_limit")
            core = ((body or {}).get("resources") or {}).get("core") or {}
            raw = {"used": core.get("used"), "limit": core.get("limit"),
                   "reset_at": core.get("reset")}
        else:
            raise PublishError("无 rate_limit 通道")
        if not raw:
            raise PublishError("rate_limit 读数为空")
        out.append(meter.stamp_reading("account", "A", raw, now,
                                       via="member"))
    except Exception as e:
        print(f"警告：计数器 A 直读失败，本轮只用另一路：{e}",
              file=sys.stderr)
    probe = None
    try:
        if gh is not None and hasattr(gh, "counter_b"):
            probe = gh.counter_b()
        else:
            root = os.path.dirname(os.path.dirname(
                os.path.abspath(__file__)))
            if root not in sys.path:
                sys.path.insert(0, root)
            from gh.transport import probe_counter_b_reading
            probe = probe_counter_b_reading(
                "member", "panel", auth="surrogate:custom.github",
                auth_label="member")
        if not probe:
            raise PublishError("探针读数为空")
        out.append(meter.stamp_reading(
            "account", "B",
            {"used": probe.get("used"), "limit": probe.get("limit"),
             "reset_at": probe.get("reset")},
            int(probe.get("at") or now), via="member"))
    except Exception as e:
        print(f"警告：计数器 B 直读失败，本轮只用另一路：{e}",
              file=sys.stderr)
    if not out:
        print("警告：双计数器直读都失败，保留旧 readings 缓存"
              "不推进", file=sys.stderr)
    return out


def build_aux(payload, members, out_dir, now):
    """空间三辅助文件本地派生（旧 space_aux_build 口径）：
    intervention-series（48h 小时桶，bai0_named=当刻 owner
    为 bai0 的 open 板行数、stale_pool=open issue 久未更新
    >2h 非组织仓非阻塞存量）、team-quota-data（成员用量
    快照）、team-usage-history（用量点追加）。历史桶/点靠
    空间根既有文件续写，生产者是谁都行。"""
    os.makedirs(out_dir, exist_ok=True)
    items = (payload.get("snapshot") or {}).get("items") or []
    gen = int(payload.get("generated_at") or now)
    hour = gen - gen % 3600
    named = sum(1 for it in items if it.get("kind") == "board"
                and it.get("owner") == "bai0")
    stale = sum(1 for it in items if it.get("kind") == "issue"
                and (it.get("repo") or "").split("/")[0]
                in ("", "by940528-sudo")
                and not it.get("blocked")
                and it.get("work_status") != "blocked"
                and gen - int(it.get("updated_at") or gen) > 7200)
    series_path = os.path.join(out_dir, "intervention-series.json")
    series = {"buckets": []}
    if os.path.isfile(series_path):
        try:
            series = _load_json_file(series_path, "intervention") or series
        except PublishError:
            series = {"buckets": []}
    buckets = {b["start"]: b for b in series.get("buckets") or []
               if isinstance(b, dict) and "start" in b}
    buckets[hour] = {"start": hour, "bai0_named": named,
                     "stale_pool": stale}
    ordered = [buckets[k] for k in sorted(buckets)][-48:]
    write_json(series_path, {
        "generated_at": gen, "bucket_seconds": 3600,
        "stale_pool_kind": "stock_open_issues_stale_gt_2h",
        "buckets": ordered,
        "totals": {"bai0_named": ordered[-1]["bai0_named"],
                   "stale_pool": ordered[-1]["stale_pool"]}})
    quota_rows = []
    for who in sorted(members or {}):
        rec = members[who] or {}
        quota_rows.append({
            "who": who, "stamp_ts": rec.get("last_seen"),
            # 空间 readTeamQuotaData 契约 used_pct 是字符串
            # （旧戳原样），写数字整表会被解析丢弃、用量页空白。
            "used_pct": str(round((rec.get("used_pct") or 0) * 100)),
            "quota_rem": (str(rec["quota_rem"]) if rec.get("quota_rem") is not None else None),
            "reset_at": str(rec["reset_at"]) if rec.get("reset_at")
            else None,
            "sync_ts": now})
    if quota_rows:
        tmp = os.path.join(out_dir, "team-quota-data.jsonl.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            for r in quota_rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        os.replace(tmp, os.path.join(out_dir, "team-quota-data.jsonl"))
        hpath = os.path.join(out_dir, "team-usage-history.jsonl")
        existing = set()
        if os.path.isfile(hpath):
            with open(hpath, encoding="utf-8") as f:
                for ln in f:
                    try:
                        r = json.loads(ln)
                        existing.add((r["who"], int(r["ts"])))
                    except Exception:
                        pass
        with open(hpath, "a", encoding="utf-8") as f:
            for r in quota_rows:
                if r["stamp_ts"] and (r["who"], r["stamp_ts"]) not in existing:
                    f.write(json.dumps(
                        {"who": r["who"], "ts": r["stamp_ts"],
                         "pct": int(r["used_pct"]),
                         "reset": int(r["reset_at"] or 0)},
                        ensure_ascii=False) + "\n")

# ---------------------------------------------------------------- 面板
#
# payload 与现行线上同形状（前端零改动）：{schema, generated_at,
# pools{账号: {last_reading_at, windows}}, snapshot{generated_at,
# items, counts, counts_by_repo, bai0_mention_ids},
# warnings[{code, detail, pool, reset_at, severity}],
# collector_code{...}}。
#
# 条目合成口径（与旧 gitmonitor/snapshot.py 同源，单一派生）：
# - 条目 = 全部 open issue/PR（列表端点全量枚举）＋全部板行；
#   counts、counts_by_repo、bai0_mention_ids 都从同一份发布列表
#   数出来，不许第二处重算。
# - blocked 图：issue/PR 的直接阻塞 = 自身 open blocked_by（恒空）
#   ＋其名下 open 板行的 open blocked_by；同一单据名下板行互 gate
#   是内部排序，不算该单据阻塞自己。work_status 的 blocked 标签
#   与 blocked 字段读同一张图，不许分家。
# - 标题唯一：板行的 ref 能解析到同表 open issue/PR 时，title
#   发该单据标题原文，行自身文本进 row_title；解析不到两个都发
#   行自身文本。
# - bai0 提及只认「真点名」：owner 为 bai0 的 open 板行。标题/
#   正文里出现 bai0 字样不算（旧口径，2026-12-24 用户裁定）。

# 面板仓短名（旧 snapshot.REPO_SHORT_NAMES＋个人仓约定）：
# 组织仓 TSSL-ISI/sword-world-2-5-1 显示 sw2.5.1；个人仓
# muse-<x> 显示 <x>、其余个人仓显示裸名；未登记组织仓保留全名。
_REPO_SHORT_NAMES = {
    "TSSL-ISI/sword-world-2-5-1": "sw2.5.1",
    "by940528-sudo/sword-world-2-5": "sw2.5",
}
# 板行 ref 短名 -> 全仓名（旧 _SHORT_REPO_TO_FULL＋cli.REPOS 别名）。
_SHORT_REPO_TO_FULL = {v: k for k, v in _REPO_SHORT_NAMES.items()}
for _s in ("ops", "pings", "trpg", "btc", "exp", "math"):
    _SHORT_REPO_TO_FULL[_s] = f"by940528-sudo/muse-{_s}"
_SHORT_REPO_TO_FULL["sw"] = "by940528-sudo/sword-world-2-5"
_SHORT_REPO_TO_FULL["tssl"] = "TSSL-ISI/sword-world-2-5-1"
_REF_RE = re.compile(r"^(.+)#(\d+)$")

# 面板枚举仓：旧采集器宿主配置的仓单（个人 7 仓）＋组织仓。
# 环境 PINGS2_PANEL_REPOS（逗号分隔全仓名）可覆盖。
PANEL_REPOS = [
    "by940528-sudo/muse-ops",
    "by940528-sudo/muse-pings",
    "by940528-sudo/muse-trpg",
    "by940528-sudo/muse-btc",
    "by940528-sudo/muse-exp",
    "by940528-sudo/muse-math",
    "by940528-sudo/sword-world-2-5",
    "TSSL-ISI/sword-world-2-5-1",
]


def repo_short_name(repo):
    if repo in _REPO_SHORT_NAMES:
        return _REPO_SHORT_NAMES[repo]
    owner, _, name = (repo or "").partition("/")
    if owner == "by940528-sudo" and name:
        return name[5:] if name.startswith("muse-") else name
    return repo or ""


def repo_ref(repo, number):
    return f"{repo_short_name(repo)}#{number}"


def _parse_ref(ref):
    """ref 短名 -> (全仓名, 号)；解析不到返回 ("", None)。"""
    m = _REF_RE.match(ref or "")
    if not m:
        return "", None
    repo = _SHORT_REPO_TO_FULL.get(m.group(1))
    if repo is None:
        repo = cli.REPOS.get(m.group(1))
    if repo is None:
        return "", None
    return repo, int(m.group(2))


def _parse_iso_epoch(text):
    dt = datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
    return int(dt.replace(tzinfo=timezone.utc).timestamp())


class PanelGhChannel(cli.GhChannel):
    """面板专用事实通道：在 cli 通道上加 open issue/PR 全量枚举。

    枚举走 issues 列表端点（一遍同时出 issue 与 PR，靠
    pull_request 键区分），带组条目所需的 title/url/时间戳/
    作者；单仓读失败整轮抛错——宁可不发，不发截断的快照。
    组织仓经 _api 按仓分流到组织 shim（gh_bin 字典路由）。
    """

    def __init__(self, *args, panel_repos=None, **kwargs):
        super().__init__(*args, **kwargs)
        env = os.environ.get("PINGS2_PANEL_REPOS")
        if panel_repos is not None:
            self.panel_repos = list(panel_repos)
        elif env:
            self.panel_repos = [r.strip() for r in env.split(",")
                                if r.strip()]
        else:
            self.panel_repos = list(PANEL_REPOS)

    def open_items(self):
        items = []
        for repo in self.panel_repos:
            page = 1
            while True:
                raw = self._api(
                    "GET", f"/repos/{repo}/issues?state=open"
                           f"&per_page=100&page={page}")
                if not isinstance(raw, list):
                    raise cli.CliError(f"{repo} issues 列表形状不合法")
                for obj in raw:
                    items.append(self._item(repo, obj))
                if len(raw) < 100:
                    break
                page += 1
        return items

    @staticmethod
    def _item(repo, raw):
        number = raw["number"]
        return {
            "id": f"{repo}#{number}",
            "ref": repo_ref(repo, number),
            "kind": "pull" if raw.get("pull_request") else "issue",
            "repo": repo,
            "number": number,
            "title": raw.get("title") or "",
            "state": raw.get("state") or "open",
            "created_at": _parse_iso_epoch(raw["created_at"]),
            "updated_at": _parse_iso_epoch(raw["updated_at"]),
            "blocked_by": [],
            "owner": (raw.get("user") or {}).get("login") or "",
            "url": raw.get("html_url") or "",
        }


def _board_items(rows):
    """板行 -> 归一条目（done 行以 closed 身份进表，只供阻塞
    解析与 work_status 卷积，不发布）。blocked_by 只保留指向
    本板现存行、且不是自己 的边：指向已归档行的边在这一层
    丢弃，面板不为文员归档停摆。"""
    known = {r["id"] for r in rows}
    items = []
    for r in rows:
        bids = []
        for bid in r.get("blocked_by") or []:
            if bid in known and bid != r["id"]:
                iid = f"board:{bid}"
                if iid not in bids:
                    bids.append(iid)
        repo, number = _parse_ref(r.get("ref"))
        items.append({
            "id": f"board:{r['id']}",
            "ref": r.get("ref") or f"board:{r['id']}",
            "kind": "board",
            "repo": repo,
            "number": number,
            "title": r.get("title") or "",
            "state": "closed" if r.get("state") == "done" else "open",
            "board_state": r.get("state") or "",
            "created_at": r.get("created"),
            "updated_at": r.get("updated") or 0,
            "blocked_by": bids,
            "owner": r.get("owner") or "",
            "url": "",
        })
    return items


def _panel_items(gh, rows):
    """面板条目全集：open issue/PR 枚举＋板行。gh 通道必须
    提供 open_items 全量枚举；无枚举通道不降级用 facts 拼
    截断条目（title/url/时间戳缺失会发假快照），响亮拒绝
    保旧产出。gh=None（离线显式模式）只发板行。"""
    gh_items = []
    if gh is not None:
        open_items = getattr(gh, "open_items", None)
        if not callable(open_items):
            raise PublishError(
                "gh 通道无 open_items 枚举，拒绝降级拼面板条目")
        try:
            gh_items = list(open_items() or [])
        except Exception as e:
            raise PublishError(f"GitHub 条目枚举读不到: {e}") from e
    return gh_items + _board_items(rows)


def _canonical_ref(it):
    if it.get("repo") and isinstance(it.get("number"), int):
        return repo_ref(it["repo"], it["number"])
    ref = it.get("ref") or ""
    repo, number = _parse_ref(ref)
    if repo:
        return repo_ref(repo, number)
    return ref or it.get("id") or ""


def _rows_by_canonical_ref(items):
    rows = {}
    for it in items:
        if it.get("kind") == "board" and it.get("ref"):
            rows.setdefault(_canonical_ref(it), []).append(it)
    return rows


def _direct_blockers(item, by_id, rows_by_ref):
    """一条目的直接阻塞（id 去重保序）：自身 open blocked_by，
    issue/PR 再加其名下 open 板行的 open blocked_by；阻塞方是
    条目自身、或条目同 ref 的板行（同单据内部排序）时排除。"""
    out = []
    seen = set()
    item_ref = _canonical_ref(item)

    def add(bid):
        target = by_id.get(bid)
        if target is None or target.get("state") != "open":
            return
        if bid in seen or bid == item.get("id"):
            return
        if item.get("kind") in ("issue", "pull") \
                and target.get("kind") == "board" \
                and _canonical_ref(target) == item_ref:
            return
        seen.add(bid)
        out.append(bid)

    for bid in item.get("blocked_by") or []:
        add(bid)
    if item.get("kind") in ("issue", "pull"):
        for row in rows_by_ref.get(item_ref, []):
            if row.get("state") != "open":
                continue
            for bid in row.get("blocked_by") or []:
                add(bid)
    return out


def _work_status(rows, direct_blockers=()):
    """issue/PR 的工作状态与责任人（旧 _work_status 口径）：
    blocked（读同一张阻塞图）> doing > ready > awaiting_close
    > no_row。blocked 的责任人只取「带着活阻塞边的 open 行」
    的非 pool owner；done 行不点名。"""
    live = list(rows)
    if direct_blockers:
        gates = set(direct_blockers)
        owners = sorted({r.get("owner") for r in live
                         if r.get("board_state") != "done"
                         and r.get("owner") and r.get("owner") != "pool"
                         and gates.intersection(
                             r.get("blocked_by") or [])})
        return "blocked", owners
    doing = sorted({r.get("owner") for r in live
                    if r.get("board_state") == "doing"
                    and r.get("owner")})
    if doing:
        return "doing", doing
    ready_owners = sorted({r.get("owner") for r in live
                           if r.get("board_state") == "ready"
                           and r.get("owner")
                           and r.get("owner") != "pool"})
    if any(r.get("board_state") == "ready" for r in live):
        return "ready", ready_owners
    if live and all(r.get("board_state") == "done" for r in live):
        return "awaiting_close", []
    return "no_row", []


def _build_snapshot(items, now):
    """归一条目 -> snapshot 节（发布列表单次派生，口径见节首）。"""
    by_id = {it["id"]: it for it in items}
    rows_by_ref = {}
    for b in items:
        if b.get("kind") != "board":
            continue
        if b.get("ref"):
            rows_by_ref.setdefault(b["ref"], []).append(b)
        if b.get("repo") and isinstance(b.get("number"), int):
            canonical = repo_ref(b["repo"], b["number"])
            if canonical != b.get("ref"):
                rows_by_ref.setdefault(canonical, []).append(b)
    canon_rows = _rows_by_canonical_ref(items)
    graph = {it["id"]: _direct_blockers(it, by_id, canon_rows)
             for it in items}
    titles = {}
    for it in items:
        if it.get("kind") in ("issue", "pull") \
                and it.get("state") == "open":
            if it.get("repo") and isinstance(it.get("number"), int):
                titles[(it["repo"], it["number"])] = it.get("title") or ""
            titles[_canonical_ref(it)] = it.get("title") or ""
    out = []
    for it in items:
        if it["state"] != "open":
            continue
        open_blockers = [bid for bid in it.get("blocked_by") or []
                         if by_id[bid]["state"] == "open"]
        named_bai0 = it["kind"] == "board" and it.get("owner") == "bai0"
        item_ref = (repo_ref(it["repo"], it["number"])
                    if it.get("repo") and isinstance(it.get("number"), int)
                    else it["id"])
        work_status, work_owners = "", []
        if it["kind"] in ("issue", "pull"):
            work_status, work_owners = _work_status(
                rows_by_ref.get(item_ref, []), graph.get(it["id"], ()))
        own = it.get("title") or ""
        if it["kind"] == "board":
            resolved = None
            if it.get("repo") and isinstance(it.get("number"), int):
                resolved = titles.get((it["repo"], it["number"]))
            if resolved is None:
                resolved = titles.get(_canonical_ref(it))
            title, row_title = (own, own) if resolved is None \
                else (resolved, own)
        else:
            title, row_title = own, ""
        out.append({
            "id": it["id"],
            "ref": it.get("ref") or item_ref,
            "kind": it["kind"],
            "repo": it.get("repo") or "",
            "repo_short": repo_short_name(it.get("repo") or ""),
            "number": it.get("number"),
            "title": title,
            "row_title": row_title,
            "state": "open",
            "owner": it.get("owner") or "",
            "created_at": it.get("created_at"),
            "updated_at": it["updated_at"],
            "url": it.get("url") or "",
            "blocked_by": open_blockers,
            "blocked": bool(open_blockers),
            "mentions_bai0": named_bai0,
            "board_state": it.get("board_state") or "",
            "work_status": work_status,
            "work_owners": work_owners,
        })
    out.sort(key=lambda x: (x["kind"], x["repo"],
                            x["number"] if isinstance(
                                x["number"], int) else 0, x["id"]))
    bai0_ids = [x["id"] for x in out if x["mentions_bai0"]]
    return {
        "generated_at": now,
        "items": out,
        "counts": {
            "open_issues": sum(1 for x in out if x["kind"] == "issue"),
            "open_pulls": sum(1 for x in out if x["kind"] == "pull"),
            "board_rows": sum(1 for x in out if x["kind"] == "board"),
            "blocked": sum(1 for x in out if x["blocked"]),
            "bai0_mentions": len(bai0_ids),
        },
        "counts_by_repo": {
            repo: {
                "repo_short": repo_short_name(repo),
                "open_issues": sum(
                    1 for x in out
                    if x["repo"] == repo and x["kind"] == "issue"),
                "open_pulls": sum(
                    1 for x in out
                    if x["repo"] == repo and x["kind"] == "pull"),
            }
            for repo in sorted({x["repo"] for x in out if x["repo"]})
        },
        "bai0_mention_ids": bai0_ids,
    }


def _segments_by_window(readings):
    """原始读数 -> {(账号, reset_at): segments}。

    segments 是按计数器分套的点列：每套以 [窗起, 0] 开头，随后
    只在累计 max 变化时记 [read_at, used]（与旧 aggregate 的窗
    内曲线同形）。meter.summarize 只留窗总量、丢点列，面板的
    曲线必须在发布层从同一份原始读数重建——重建只读读数，
    不重算总量，总量仍以 meter 窗为准。"""
    groups = {}
    for r in readings or []:
        key = (r.get("account"), r.get("reset_at"), r.get("counter"))
        groups.setdefault(key, []).append(r)
    out = {}
    for (account, reset_at, _counter), rs in sorted(
            groups.items(), key=lambda kv: (str(kv[0][0]), kv[0][1],
                                            str(kv[0][2]))):
        rs = sorted(rs, key=lambda r: r["read_at"])
        points = [[reset_at - meter.WINDOW_SEC, 0]]
        run = 0
        for r in rs:
            if r["used"] > run:
                run = r["used"]
                points.append([r["read_at"], run])
        out.setdefault((account, reset_at), []).append(points)
    return out


def _panel_window(w, segments, now):
    """meter 窗 -> 现行窗形状 {reset_at, start, total,
    unattributed, by_actor, by_category, segments, counter?}。
    counter：窗内计数器恰一个时发其小写名；多个计数器同窗
    （实测 A/B 两套 reset 不重合，稳态不应出现）不发，服务端
    不得再靠相位猜——缺字段即异常信号，另有警告随行。
    segments 收尾点：已闭合窗（reset_at <= now）单套点列的
    末点补 [reset_at, total]，与旧 aggregate 的窗收尾同形；
    未闭合窗不补未来点。"""
    segs = (segments or {}).get((w.get("account"), w["reset_at"]), [])
    if len(segs) == 1 and w["reset_at"] <= now and segs[0] \
            and segs[0][-1][0] < w["reset_at"] \
            and segs[0][-1][1] == w["total"]:
        segs = [segs[0] + [[w["reset_at"], w["total"]]]]
    out = {
        "reset_at": w["reset_at"],
        "start": w["start"],
        "total": w["total"],
        "unattributed": w["unattributed"],
        "by_actor": w.get("by_actor") or {},
        "by_category": w.get("by_category") or {},
        "segments": segs,
    }
    counters = w.get("counters") or []
    if len(counters) == 1:
        out["counter"] = counters[0].lower()
    return out


# 采集器代码身份的代码路径集：产 payload 的代码 = 仓内 v2/。
_COLLECTOR_CODE_PREFIX = "v2/"


def collector_code(clone_dir):
    """collector_code 等价节：部署克隆的 HEAD 与 origin/main，
    以及两者在 v2/ 路径上的差异（code_stale）。

    语义照旧 run._collector_code：head/origin_main 取不到 ->
    对应字段 None、code_stale=None（未知不冒充新鲜，守卫按
    旧口径回退 sha 比较）；diff 算不出 -> code_stale=None；
    算得出 -> 有代码路径差异或已跟踪工作区改动即 True。
    git 只跑 rev-parse/diff/status 三个只读命令。
    clone_dir 为空/不存在 -> None（整节不发，交付说明明示）。"""
    if not clone_dir or not os.path.isdir(clone_dir):
        return None

    def git(*args):
        return subprocess.run(["git", "-C", clone_dir, *args],
                              capture_output=True, text=True)

    def rev(ref):
        r = git("rev-parse", ref)
        sha = (r.stdout or "").strip()
        return sha if r.returncode == 0 and sha else None

    head, origin = rev("HEAD"), rev("origin/main")
    out = {"head": head, "origin_main": origin, "code_stale": None,
           "code_changed_paths": [], "code_changed_count": 0,
           "dirty_code_paths": []}
    if not head or not origin:
        return out
    diff = git("diff", "--name-only", "-z", "--no-renames",
               head, origin, "--", _COLLECTOR_CODE_PREFIX)
    status = git("status", "--porcelain", "-z",
                 "--untracked-files=no", "--", _COLLECTOR_CODE_PREFIX)
    if diff.returncode != 0 or status.returncode != 0:
        return out
    changed = [p for p in diff.stdout.split("\0") if p]
    dirty = []
    fields = [f for f in status.stdout.split("\0") if f]
    i = 0
    while i < len(fields):
        entry = fields[i]
        i += 1
        if " -> " in entry:  # 重命名：旧路径也算改动，原名在下一格
            i += 1
        path = entry[3:] if len(entry) > 3 else ""
        if path:
            dirty.append(path)
    out["code_changed_paths"] = changed
    out["code_changed_count"] = len(changed)
    out["dirty_code_paths"] = dirty
    out["code_stale"] = bool(changed or dirty)
    return out


def _collector_clone(opt):
    if opt is not None:
        return opt or None
    env = os.environ.get("PINGS2_COLLECTOR_CLONE")
    if env is not None:
        return env or None
    return os.path.expanduser("~/workspace/team-pilot/pings-work")


def build_payload(panel, rows, now, warnings, items=None,
                  segments=None, collector=None):
    """现行 payload 形状：{schema, generated_at, pools{账号:
    {last_reading_at, windows}}, snapshot{generated_at, items,
    counts, counts_by_repo, bai0_mention_ids},
    warnings[{code, detail, pool, reset_at, severity}],
    collector_code{...}}（collector 算不出时整节不发）。"""
    pools = {}
    for account, acc in (panel.get("accounts") or {}).items():
        cur = acc.get("current") or {}
        pools[account] = {
            "last_reading_at": cur.get("read_at"),
            "windows": [_panel_window(w, segments, now)
                        for w in acc.get("windows") or []],
        }
    if items is None:
        items = _board_items(rows)
    payload = {"schema": SCHEMA, "generated_at": now, "pools": pools,
               "snapshot": _build_snapshot(items, now),
               "warnings": warnings}
    if collector is not None:
        payload["collector_code"] = collector
    return payload


def _panel_warnings(summary):
    """计量警告 -> 现行警告形状。作废窗带 pool/reset_at 出，
    code 用现行词表 attribution_over_total；其余计量警告
    pool/reset_at 为 None（无从归属，不编）。多计数器同窗的
    counter 缺失警告也在这里发（见 _panel_window）。"""
    warnings = []
    voided = {(w["account"], w["reset_at"])
              for w in summary.get("voided") or []}
    for w in summary.get("voided") or []:
        warnings.append({
            "code": "attribution_over_total",
            "detail": (f"窗作废 {w['account']}@{w['reset_at']}: "
                       f"归因 {w['attributed']} > 总量 {w['total']}"),
            "pool": w["account"], "reset_at": w["reset_at"],
            "severity": "error"})
    for text in summary.get("warnings") or []:
        if any(f"{a}@{r}" in text for a, r in voided):
            continue  # 作废窗已带结构化字段发过，不重复发字符串版
        warnings.append({"code": "meter", "detail": text,
                         "pool": None, "reset_at": None,
                         "severity": "warn"})
    for acc in (summary.get("accounts") or {}).values():
        for w in acc.get("windows") or []:
            if len(w.get("counters") or []) > 1:
                warnings.append({
                    "code": "counter_identity_conflict",
                    "detail": (f"窗 {w['account']}@{w['reset_at']} "
                               f"计数器多于一个 "
                               f"{w['counters']}，counter 字段不发"),
                    "pool": w["account"], "reset_at": w["reset_at"],
                    "severity": "error"})
    return warnings


def run_panel(board, gh, summary, out_dir, now, readings=None,
              collector_clone=None, members=None, extra_warnings=None):
    rows = list(board.rows.values())
    if not rows or not members:
        # 空板/空名册只可能是目录指错或同步坏了：拒发保旧
        # 产出（在写任何文件之前抛错），不发假空面板。
        raise PublishError(
            f"panel 拒绝发布：板行 {len(rows)}、"
            f"成员 {len(members or {})}，保留上一份好产出；"
            "先同步 board/stamps/world 检出再跑")
    items = _panel_items(gh, rows)
    panel = meter.panel_payload(summary, now)
    warnings = _panel_warnings(summary)
    # 采集隔离警告进面板诊断（后端看得见、自动处置中，
    # 不是把原始报错抛给用户）：坏行跳过、其余数据照常新鲜。
    for text in extra_warnings or []:
        warnings.append({"code": "collect_isolated", "detail": text,
                         "pool": None, "reset_at": None,
                         "severity": "warn"})
    collector = collector_code(_collector_clone(collector_clone))
    payload = build_payload(panel, rows, now, warnings, items=items,
                            segments=_segments_by_window(readings),
                            collector=collector)
    write_json(os.path.join(out_dir, "payload.json"), payload)
    build_aux(payload, members or {}, out_dir, now)
    return payload


# ---------------------------------------------------------------- 入口

def _load_json_file(path, what):
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise PublishError(f"{what}读不到: {path}: {e}") from e


def _parse_opts(argv):
    opts = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--") and i + 1 < len(argv):
            opts[a[2:]] = argv[i + 1]
            i += 2
        else:
            raise PublishError(f"参数无法解析: {a}")
    return opts


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    mode = "all"
    if argv and not argv[0].startswith("--"):
        mode, argv = argv[0], argv[1:]
    if mode not in ("all", "world", "panel"):
        print(f"未知模式: {mode}", file=sys.stderr)
        return 2
    try:
        opts = _parse_opts(argv)
    except PublishError as e:
        print(str(e), file=sys.stderr)
        return 2
    out_dir = opts.get("out")
    if not out_dir:
        print("缺 --out DIR", file=sys.stderr)
        return 2
    # 模式值只认 api/未设：未知值（拼错/旧值）响亮报错，
    # 不静默当未设跳过同步/推送。
    sync_mode = opts.get("stamps-sync") or os.environ.get(
        "PINGS2_STAMPS_SYNC")
    snap_mode = opts.get("snapshot-push") or os.environ.get(
        "PINGS2_SNAPSHOT_PUSH")
    for flag, value in (("--stamps-sync", sync_mode),
                        ("--snapshot-push", snap_mode)):
        if value not in (None, "api"):
            print(f"未知模式值: {flag} {value!r}（只认 api）",
                  file=sys.stderr)
            return 2
    now = int(opts["now"]) if opts.get("now") else int(time.time())
    # publish 采集是系统消耗，归因 actor=world（饼图 world
    # 块），不记在跑 publish 的宿主成员头上。
    os.environ.setdefault("GM_ACTOR", "world")
    try:
        os.makedirs(out_dir, exist_ok=True)
        members = _load_json_file(opts.get("members"), "成员表") or {}
        # 戳同步（输入接线）：--stamps-sync api（或环境
        # PINGS2_STAMPS_SYNC=api）时，读戳前先把 stamps 分支
        # 镜像进 --stamps 目录；离线模式（PINGS2_NO_GH=1）跳过，
        # 用本地目录原样。仓/分支可经 --stamps-repo/
        # --stamps-branch 或同名 PINGS2_ 环境覆盖。
        if sync_mode == "api" \
                and os.environ.get("PINGS2_NO_GH") != "1":
            if not opts.get("stamps"):
                raise PublishError(
                    "--stamps-sync api 须同时给 --stamps 目录")
            cli.sync_stamps_dir(
                cli.GhChannel(), opts["stamps"],
                opts.get("stamps-repo")
                or os.environ.get("PINGS2_STAMPS_REPO")
                or "by940528-sudo/muse-pings",
                opts.get("stamps-branch")
                or os.environ.get("PINGS2_STAMPS_BRANCH")
                or "stamps")
        stamps = cli.merge_stamps(opts.get("stamps"))
        if stamps:
            members = stamps
            write_json(os.path.join(out_dir, "members.json"), members)
        # 输入先全量校验/计算，任何一环坏掉都不动既有产出。
        board = gh = summary = readings = None
        if mode in ("all", "world", "panel"):
            board_dir = opts.get("board") or os.environ.get(
                "PINGS2_BOARD_DIR",
                os.path.expanduser("~/workspace/pings2/board"))
            board = ledger.Board(board_dir)
            if os.environ.get("PINGS2_NO_GH") != "1":
                # panel 的条目枚举要 title/url/时间戳，走面板通道；
                # 它是 GhChannel 子类，world 派生照常可用。
                gh = PanelGhChannel() if mode in ("all", "panel") \
                    else cli.GhChannel()
        readings_doc = None
        if mode in ("all", "panel"):
            if opts.get("readings"):
                readings = _load_json_file(opts.get("readings"), "读数")
                summary = _meter_summary(
                    readings,
                    _load_json_file(opts.get("calls"), "调用记录"),
                    _load_json_file(opts.get("registry"), "注册表")
                    or meter.REGISTRY)
            else:
                # 去中心化默认路：共享 readings 缓存＋戳归因，
                # 缓存陈旧且未禁刷新时顺手直读双计数器并回写
                # 缓存（推送走 snapshot-push 同批 CAS）。
                cache_dir = opts.get("snapshot-dir") or os.environ.get(
                    "PINGS2_SNAPSHOT_DIR") or cli.snapshot_dir(board)
                old = load_readings_cache(cache_dir)
                age = now - (old.get("generated_at") or 0) if old \
                    else None
                stale = age is None or age < 0 \
                    or age > cli.CACHE_MAX_AGE_SEC
                attempted = stale and gh is not None \
                    and not os.environ.get("PINGS2_NO_REFRESH")
                fresh = read_counters(gh, now) if attempted else []
                if attempted and not fresh:
                    # 双计数器都坏（read_counters 已逐路警告）：
                    # 保留旧缓存原样派生，不写回、不推进
                    # generated_at、不推送，下轮重试。
                    readings = (old or {}).get("readings") or []
                    summary = _meter_summary(
                        readings, (old or {}).get("calls") or [],
                        meter.REGISTRY)
                    readings_doc = None
                else:
                    readings_doc = merge_readings_cache(
                        old, fresh, members, now)
                    readings = readings_doc["readings"]
                    summary = _meter_summary(readings,
                                             readings_doc["calls"],
                                             meter.REGISTRY)
                    write_json(os.path.join(cache_dir,
                                            "readings.json"),
                               readings_doc)
                    write_json(os.path.join(out_dir, "readings.json"),
                               readings_doc)
        snap_status = None
        push_failures = []
        collect_warnings = []
        if mode in ("all", "world"):
            run_world(board, gh, members, out_dir, now,
                      warnings=collect_warnings)
            # 快照分发（world 产物的跨机出口）：--snapshot-push
            # api（或环境 PINGS2_SNAPSHOT_PUSH=api）时把刚产出的
            # world＋inbox 推到 world 分支 snapshot/；离线模式
            # 跳过。目标仓/分支可经 --snapshot-repo/
            # --snapshot-branch 或同名 PINGS2_ 环境覆盖。推送
            # 失败本机产出照常落盘，但 publish 非零退出——
            # sched 账本须记失败触发重试，不许缓存静默停更。
            if snap_mode == "api" \
                    and os.environ.get("PINGS2_NO_GH") != "1":
                snap_status = push_snapshot(
                    out_dir,
                    opts.get("snapshot-repo")
                    or os.environ.get("PINGS2_SNAPSHOT_REPO")
                    or "by940528-sudo/muse-pings",
                    opts.get("snapshot-branch")
                    or os.environ.get("PINGS2_SNAPSHOT_BRANCH")
                    or "world",
                    now)
                if not snap_status.get("ok"):
                    push_failures.append(
                        f"snapshot-push: {snap_status.get('detail')}")
                    print(f"快照分发失败（本机产出不受影响）："
                          f"{snap_status.get('detail')}",
                          file=sys.stderr)
        if mode in ("all", "panel"):
            run_panel(board, gh, summary, out_dir, now,
                      readings=readings,
                      collector_clone=opts.get("collector-clone"),
                      members=members,
                      extra_warnings=collect_warnings)
        if mode == "panel" and snap_mode == "api" \
                and os.environ.get("PINGS2_NO_GH") != "1" \
                and readings_doc is not None:
            try:
                cli.branch_batch_push(
                    opts.get("snapshot-repo")
                    or os.environ.get("PINGS2_SNAPSHOT_REPO")
                    or "by940528-sudo/muse-pings", "world")(
                    [("snapshot/readings.json",
                      os.path.join(out_dir, "readings.json"))],
                    f"v2 readings 缓存刷新 {now}", [])
            except Exception as e:
                push_failures.append(f"readings-push: {e}")
                print(f"readings 缓存分发失败：{e}", file=sys.stderr)
    except (PublishError, ledger.LedgerError, cli.CliError) as e:
        try:
            write_json(os.path.join(out_dir, "publish-status.json"),
                       {"generated_at": now, "ok": False, "mode": mode,
                        "warnings": [{"code": "publish_failed",
                                      "detail": str(e),
                                      "severity": "error"}]})
        except OSError:
            pass
        print(f"发布失败：{e}", file=sys.stderr)
        return 1
    status = {"generated_at": now, "ok": not push_failures,
              "mode": mode,
              "warnings": [{"code": "push_failed", "detail": d,
                            "severity": "error"}
                           for d in push_failures]
              + [{"code": "collect_isolated", "detail": d,
                  "severity": "warn"} for d in collect_warnings]}
    if snap_status is not None:
        status["snapshot_push"] = snap_status
    write_json(os.path.join(out_dir, "publish-status.json"), status)
    print(f"published mode={mode} -> {out_dir}")
    return 1 if push_failures else 0


if __name__ == "__main__":
    sys.exit(main())
