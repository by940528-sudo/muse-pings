"""发布器：周期性地把「当前状态」重算并发布，让所有人读同一份事实。

一个实现产四件（原子写：临时文件＋改名）：
  world.json         derive 全量输出（obligations/findings/capacity）
                     ＋ generated_at；
  facts.json         板行所涉 ref 的事实状态 {ref: {kind, state}}，
                     与 world.json 同轮同 generated_at：本轮采集
                     已含的对象记其实况，采不到的记 state="missing"
                     （与 closed 分开记，不许拿缺席冒充已关）。
                     事实采集全队只有这一处，下游执行步（如
                     autoclose）只读消费这份快照，不许再采；
  inbox/<成员>.json  每人义务子集：指名义务原样，池可认领段经在岗
                     过滤（过滤实现是 cli.on_duty，与 cli next 共用
                     同一个，不复制）；
  payload.json       面板唯一数据源，形状与现行线上 payload 兼容
                     （前端零改动）；meter 模式另写 meter.json。

world 产出另有一个分发出口（--snapshot-push api）：把
world.json＋inbox/ 整批一提交推到 world 分支的 snapshot/ 下，
成员机同步该目录后 cli next 直接命中快照（见 push_snapshot）。
本机文件永远是正本：分发失败只记 publish-status，不影响本机
产出与退出码；内容（除 generated_at）与上次已推一致时不推，
不为心跳烧写计数。

成员戳单一来源：stamps 分支上的 stamps/<成员>.{json,txt}；
publish 以 --stamps-sync api 在读戳前把分支镜像到本地 --stamps
目录，再汇成 members 快照（members.json）供 derive/cli 消费。
名册以戳分支全集为准：.json 是 v2 自报（用量为分数、含能力），
无 .json 的成员以 .txt 补名册（用量为百分数、重置时刻为 JST
字符串，汇算时换算）；能力只认 .json 自报。

失败语义：任一输入读不到 → 不覆盖上一份好产出，只把警告写进
publish-status.json，退出码非零。坏数据不冻结面板＝旧产出继续服役。

用法：publish.py [all|world|panel|meter] --out DIR [--board DIR]
      [--members FILE] [--stamps DIR] [--readings FILE]
      [--calls FILE] [--registry FILE] [--now EPOCH]
      [--stamps-sync api] [--snapshot-push api]
      推荐 --out = board 上级目录：members.json 正落在 cli 的缺省
      查找位置（<board 上级>/members.json）。
"""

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


def _stamp_caps(raw):
    if isinstance(raw, str):
        return [c.strip() for c in raw.split(",") if c.strip()]
    return list(raw or [])


def _parse_txt_stamp(path):
    """旧格式 .txt 戳 -> 同形记录。成员名册以戳分支全集为准：
    只有 .txt 戳的成员同样是成员（身份、用量、重置时刻都在 .txt 里），
    能力自报只认 .json（.txt 时代该字段从未落过戳）。"""
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    kv = {}
    last_seen = None
    for i, ln in enumerate(lines):
        if i == 0:
            try:
                last_seen = int(ln.strip())
            except ValueError:
                pass
            continue
        if ": " in ln:
            k, v = ln.split(": ", 1)
            kv[k.strip()] = v.strip()
    rec = {"used_pct": 0, "last_seen": last_seen, "capabilities": []}
    if kv.get("used_pct"):
        try:
            rec["used_pct"] = float(kv["used_pct"]) / 100.0  # .txt 是百分数
        except ValueError:
            pass
    if kv.get("capability_slugs"):
        rec["capabilities"] = _stamp_caps(kv["capability_slugs"])
    if kv.get("reset_at"):
        try:
            dt = datetime.strptime(kv["reset_at"], "%Y-%m-%d %H:%M JST")
            rec["reset_at"] = int(
                dt.replace(tzinfo=timezone(timedelta(hours=9))).timestamp())
        except ValueError:
            pass
    return rec


def merge_stamps(stamps_dir):
    """stamps/<成员>.{json,txt} -> members 快照
    {成员: {used_pct, last_seen, capabilities}}。名册覆盖戳分支全集：
    .json 优先（v2 自报，含能力），无 .json 的成员用 .txt 补名册。
    单个 .json 戳坏了整轮抛 PublishError：宁可不发，不拿半份成员表算义务；
    .txt 坏行只跳过该字段，名册本身不丢人。"""
    members = {}
    if not stamps_dir or not os.path.isdir(stamps_dir):
        return members
    for name in sorted(os.listdir(stamps_dir)):
        if not name.endswith(".txt"):
            continue
        try:
            members[name[:-len(".txt")]] = _parse_txt_stamp(
                os.path.join(stamps_dir, name))
        except OSError:
            continue
    for name in sorted(os.listdir(stamps_dir)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(stamps_dir, name)
        try:
            with open(path, encoding="utf-8") as f:
                stamp = json.load(f)
        except (OSError, ValueError) as e:
            raise PublishError(f"戳文件读不到: {path}: {e}") from e
        rec = {
            "used_pct": stamp.get("used_pct") or 0,
            "last_seen": stamp.get("last_seen"),
            "capabilities": _stamp_caps(stamp.get("capabilities")),
        }
        if stamp.get("reset_at") is not None:
            rec["reset_at"] = stamp["reset_at"]
        members[name[:-len(".json")]] = rec
    return members


def sync_stamps_dir(gh, stamps_dir, repo, branch="stamps"):
    """读戳前先把 stamps 分支镜像到本地戳目录：戳的权威存放在
    分支上，本地目录只是镜像。读法走整仓快照（gh.repo_snapshot，
    ≤2 次 REST）：逐 blob 读有绊线计数、且戳量每轮全读必自噬，
    整包读不计。两种戳都镜像：.json（v2 自报）与 .txt（旧格式，
    名册补全靠它，merge_stamps 同口径）；分支没有的本地同类
    文件删掉。同步失败抛 PublishError——整轮不发，旧产出继续
    服役。"""
    try:
        tree_dir = gh.repo_snapshot(repo, branch)
    except cli.CliError as e:
        raise PublishError(f"戳分支同步失败: {e}") from e
    src = os.path.join(tree_dir, "stamps")
    os.makedirs(stamps_dir, exist_ok=True)
    present = set()
    if os.path.isdir(src):
        for fn in sorted(os.listdir(src)):
            if not (fn.endswith(".json") or fn.endswith(".txt")):
                continue
            with open(os.path.join(src, fn), "rb") as f:
                raw = f.read()
            tmp = os.path.join(stamps_dir, fn + ".tmp")
            with open(tmp, "wb") as f:
                f.write(raw)
            os.replace(tmp, os.path.join(stamps_dir, fn))
            present.add(fn)
    for fn in os.listdir(stamps_dir):
        if (fn.endswith(".json") or fn.endswith(".txt")) \
                and fn not in present:
            os.unlink(os.path.join(stamps_dir, fn))
    return sorted(present)



def _facts(gh, rows):
    try:
        return cli.collect_facts(gh, rows)
    except Exception as e:
        raise PublishError(f"GitHub 事实读不到: {e}") from e


def _meter_summary(readings, calls, registry):
    try:
        return meter.summarize(list(readings or []),
                               list(calls or []), registry or {})
    except meter.MeterError as e:
        raise PublishError(f"计量输入不合法: {e}") from e


# ---------------------------------------------------------------- world

def build_inbox(derived, members, now, cfg):
    """每人一份 {member, generated_at, obligations, available}：
    obligations 是指名义务（永不过滤），available 是池可认领段
    经在岗过滤后的子集（本人能认领的 claim＋能审的 review）。"""
    obligations = derived["obligations"]
    pool_obs = obligations.get("pool", [])
    names = sorted(set(members) | (set(obligations) - {"pool"}))
    inbox = {}
    for name in names:
        available = []
        if cli.on_duty(members.get(name), now, cfg):
            for ob in pool_obs:
                if ob["kind"] == "claim" and name in ob["claimable_by"]:
                    available.append(ob)
                elif ob["kind"] == "review" and name in ob["eligible"]:
                    available.append(ob)
        inbox[name] = {"member": name, "generated_at": now,
                       "obligations": obligations.get(name, []),
                       "available": available}
    return inbox


def build_facts_snapshot(rows, facts, now):
    """板行所涉 ref 的事实状态快照（facts.json 的内容）。

    只记板行所涉 ref（增量边界）：本轮 facts 里有的记
    {kind, state}，没有的（对象不存在/读不到）记
    {"kind": None, "state": "missing"}——missing 与 closed
    是两回事、分开记，下游按缺席处理，不许混同。"""
    out = {}
    for ref in sorted({r.get("ref") for r in rows if r.get("ref")}):
        fact = facts.get(ref)
        if fact is None:
            out[ref] = {"kind": None, "state": "missing"}
        else:
            out[ref] = {"kind": fact.get("kind"),
                        "state": fact.get("state")}
    return {"generated_at": now, "facts": out}


def run_world(board, gh, members, out_dir, now, config=None):
    rows = list(board.rows.values())
    facts = _facts(gh, rows)
    cfg = dict(derive.DEFAULT_CONFIG)
    if config:
        cfg.update(config)
    derived = derive.derive(rows, facts, members, now, config)
    world = dict(derived)
    world["generated_at"] = now
    write_json(os.path.join(out_dir, "world.json"), world)
    write_json(os.path.join(out_dir, "facts.json"),
               build_facts_snapshot(rows, facts, now))
    inbox = build_inbox(derived, members, now, cfg)
    inbox_dir = os.path.join(out_dir, "inbox")
    os.makedirs(inbox_dir, exist_ok=True)
    for name, doc in inbox.items():
        write_json(os.path.join(inbox_dir, f"{name}.json"), doc)
    # 发布面只留当前事实：已不在成员集合里的旧 inbox 清掉。
    for fn in os.listdir(inbox_dir):
        if fn.endswith(".json") and fn[:-len(".json")] not in inbox:
            os.unlink(os.path.join(inbox_dir, fn))
    return derived


# ---------------------------------------------------------- 快照分发
#
# world 产物的跨机出口：world.json＋inbox/ 推到目标分支的
# snapshot/ 下（与分支上既有内容同级并存、互不覆盖）。成员机
# 把该目录同步成本地快照目录后，cli next 命中快照（新鲜线
# 600 秒，判据在 cli.load_snapshot，本处不重写）。
#
# 推送形态：全部文件＋过期 inbox 的删除一棵树一次提交（走
# cli.branch_batch_push，与 board/stamps 同一个 shim 入口）——
# 写绊线按「一次提交」计数，逐文件推会把发布周期烧穿拦截线。
# 同理内容门：world/inbox 除 generated_at 外与上次已推一致
# 时整轮跳过（哈希存 out 目录的 .snapshot-pushed.json，推送
# 成功才推进）；忙时内容连变、推送被绊线拦下也只记状态，
# 下一轮内容仍不同会自动重试，不静默丢轮。

SNAPSHOT_PREFIX = "snapshot"


def _snapshot_digest(out_dir):
    """待分发内容的内容哈希：world 与各 inbox 去掉
    generated_at 后的规范 JSON 摘要。读不到抛 PublishError
    （调用方在本机产出已写完后才调，读不到属内部不一致）。"""
    import hashlib
    h = hashlib.sha256()

    def feed(name, doc):
        doc = {k: v for k, v in doc.items() if k != "generated_at"}
        h.update(name.encode("utf-8"))
        h.update(json.dumps(doc, ensure_ascii=False,
                            sort_keys=True).encode("utf-8"))

    feed("world.json", _load_json_file(
        os.path.join(out_dir, "world.json"), "world 快照"))
    inbox_dir = os.path.join(out_dir, "inbox")
    for fn in sorted(os.listdir(inbox_dir)):
        if fn.endswith(".json"):
            feed(f"inbox/{fn}", _load_json_file(
                os.path.join(inbox_dir, fn), "inbox 快照"))
    return h.hexdigest()


def _snapshot_branch_inbox(gh, repo, branch):
    """分支 snapshot/inbox/ 下现存文件名集合（删除过期 inbox
    用）。读不到返回 None——调用方宁可不删，不拿半份树删文件。"""
    try:
        tree = gh._api("GET",
                       f"/repos/{repo}/git/trees/{branch}?recursive=1")
    except Exception:
        return None
    if not isinstance(tree, dict) or tree.get("truncated"):
        return None
    pre = f"{SNAPSHOT_PREFIX}/inbox/"
    names = set()
    for node in tree.get("tree") or []:
        path = node.get("path") or ""
        if node.get("type") == "blob" and path.startswith(pre):
            name = path[len(pre):]
            if "/" not in name and name.endswith(".json"):
                names.add(name)
    return names


def push_snapshot(out_dir, repo, branch, now, gh=None, push=None):
    """把 out_dir 的 world.json＋inbox/ 推到 repo@branch 的
    snapshot/ 下。返回状态 dict（永不抛错）：
      {"ok": True, "generated_at": N}            已推；
      {"ok": True, "skipped": "unchanged", ...}  内容未变、未推；
      {"ok": False, "detail": ...}               失败（本机产出
                                                 不受影响，状态由
                                                 调用方记入
                                                 publish-status）。
    gh/push 可注入（测试用）；缺省 gh = cli.GhChannel（只用其
    _api 读分支树），push = cli.branch_batch_push（整批一提交）。
    """
    state_path = os.path.join(out_dir, ".snapshot-pushed.json")
    try:
        digest = _snapshot_digest(out_dir)
        # 分发状态是可选文件：还没有（首次分发）视为空状态，
        # 不走 _load_json_file 的「读不到即拒绝」口径。
        state = {}
        if os.path.isfile(state_path):
            state = _load_json_file(state_path, "快照分发状态") or {}
        world = _load_json_file(os.path.join(out_dir, "world.json"),
                                "world 快照") or {}
        generated_at = world.get("generated_at")
        if state.get("digest") == digest:
            return {"ok": True, "skipped": "unchanged",
                    "generated_at": generated_at}
        pairs = [(f"{SNAPSHOT_PREFIX}/world.json",
                  os.path.join(out_dir, "world.json"))]
        inbox_dir = os.path.join(out_dir, "inbox")
        local_inbox = set()
        for fn in sorted(os.listdir(inbox_dir)):
            if fn.endswith(".json"):
                local_inbox.add(fn)
                pairs.append((f"{SNAPSHOT_PREFIX}/inbox/{fn}",
                              os.path.join(inbox_dir, fn)))
        gh = gh if gh is not None else cli.GhChannel()
        deletes = []
        branch_inbox = _snapshot_branch_inbox(gh, repo, branch)
        if branch_inbox is not None:
            deletes = [f"{SNAPSHOT_PREFIX}/inbox/{fn}"
                       for fn in sorted(branch_inbox - local_inbox)]
        push = push if push is not None else cli.branch_batch_push(
            repo, branch)
        push(pairs, f"v2 发布快照 {generated_at}", deletes)
        write_json(state_path, {"digest": digest,
                                "generated_at": generated_at,
                                "pushed_at": now})
        return {"ok": True, "generated_at": generated_at,
                "files": len(pairs), "deleted": len(deletes)}
    except Exception as e:
        return {"ok": False, "detail": str(e)[:300]}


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


def _fact_item(ref, fact):
    """无枚举通道时的降级条目：字段只取 get_fact 事实里有的，
    没有的（title/url/时间戳）留空——生产通道是 PanelGhChannel，
    不走这里；降级形状在交付说明里明示。"""
    repo, number = _parse_ref(ref)
    return {
        "id": f"{repo}#{number}" if repo else ref,
        "ref": repo_ref(repo, number) if repo else ref,
        "kind": "pull" if fact.get("kind") == "pr" else "issue",
        "repo": repo,
        "number": number,
        "title": fact.get("title") or "",
        "state": fact.get("state") or "open",
        "created_at": fact.get("created_at"),
        "updated_at": fact.get("updated_at") or 0,
        "blocked_by": [],
        "owner": fact.get("author") or "",
        "url": fact.get("url") or "",
    }


def _panel_items(gh, rows):
    """面板条目全集：open issue/PR 枚举（或事实降级）＋板行。"""
    gh_items = []
    if gh is not None:
        open_items = getattr(gh, "open_items", None)
        if callable(open_items):
            try:
                gh_items = list(open_items() or [])
            except Exception as e:
                raise PublishError(f"GitHub 条目枚举读不到: {e}") from e
        else:
            facts = _facts(gh, rows)
            gh_items = [_fact_item(ref, f) for ref, f in facts.items()
                        if f.get("state") == "open"]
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
    live = [r for r in rows if r.get("board_state") != "cancelled"]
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
              collector_clone=None):
    rows = list(board.rows.values())
    items = _panel_items(gh, rows)
    panel = meter.panel_payload(summary, now)
    warnings = _panel_warnings(summary)
    collector = collector_code(_collector_clone(collector_clone))
    payload = build_payload(panel, rows, now, warnings, items=items,
                            segments=_segments_by_window(readings),
                            collector=collector)
    write_json(os.path.join(out_dir, "payload.json"), payload)
    return payload


def run_meter(summary, out_dir, now):
    doc = meter.panel_payload(summary, now)
    write_json(os.path.join(out_dir, "meter.json"), doc)
    return doc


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
    if mode not in ("all", "world", "panel", "meter"):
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
    now = int(opts["now"]) if opts.get("now") else int(time.time())
    try:
        os.makedirs(out_dir, exist_ok=True)
        members = _load_json_file(opts.get("members"), "成员表") or {}
        # 戳同步（输入接线）：--stamps-sync api（或环境
        # PINGS2_STAMPS_SYNC=api）时，读戳前先把 stamps 分支
        # 镜像进 --stamps 目录；离线模式（PINGS2_NO_GH=1）跳过，
        # 用本地目录原样。仓/分支可经 --stamps-repo/
        # --stamps-branch 或同名 PINGS2_ 环境覆盖。
        sync_mode = opts.get("stamps-sync") or os.environ.get(
            "PINGS2_STAMPS_SYNC")
        if sync_mode == "api" \
                and os.environ.get("PINGS2_NO_GH") != "1":
            if not opts.get("stamps"):
                raise PublishError(
                    "--stamps-sync api 须同时给 --stamps 目录")
            sync_stamps_dir(
                cli.GhChannel(), opts["stamps"],
                opts.get("stamps-repo")
                or os.environ.get("PINGS2_STAMPS_REPO")
                or "by940528-sudo/muse-pings",
                opts.get("stamps-branch")
                or os.environ.get("PINGS2_STAMPS_BRANCH")
                or "stamps")
        stamps = merge_stamps(opts.get("stamps"))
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
        if mode in ("all", "panel", "meter"):
            readings = _load_json_file(opts.get("readings"), "读数")
            summary = _meter_summary(
                readings,
                _load_json_file(opts.get("calls"), "调用记录"),
                _load_json_file(opts.get("registry"), "注册表"))
        snap_status = None
        if mode in ("all", "world"):
            run_world(board, gh, members, out_dir, now)
            # 快照分发（world 产物的跨机出口）：--snapshot-push
            # api（或环境 PINGS2_SNAPSHOT_PUSH=api）时把刚产出的
            # world＋inbox 推到 world 分支 snapshot/；离线模式
            # 跳过。目标仓/分支可经 --snapshot-repo/
            # --snapshot-branch 或同名 PINGS2_ 环境覆盖。失败
            # 只记状态（push_snapshot 永不抛错），本机产出为准。
            snap_mode = opts.get("snapshot-push") or os.environ.get(
                "PINGS2_SNAPSHOT_PUSH")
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
                    print(f"快照分发失败（本机产出不受影响）："
                          f"{snap_status.get('detail')}",
                          file=sys.stderr)
        if mode in ("all", "meter"):
            run_meter(summary, out_dir, now)
        if mode in ("all", "panel"):
            run_panel(board, gh, summary, out_dir, now,
                      readings=readings,
                      collector_clone=opts.get("collector-clone"))
    except (PublishError, ledger.LedgerError) as e:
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
    status = {"generated_at": now, "ok": True, "mode": mode,
              "warnings": []}
    if snap_status is not None:
        status["snapshot_push"] = snap_status
    write_json(os.path.join(out_dir, "publish-status.json"), status)
    print(f"published mode={mode} -> {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
