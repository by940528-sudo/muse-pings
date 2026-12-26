"""账本：分布式 Git 工作配合的板面状态机。

板面是 board 分支上的 board/<行号>.tsv，一行一个文件，并行写不冲突。
本模块是唯一的读写入口：一套解析/序列化、一套状态机、gen 乐观并发。

行字段（TSV 列序固定）：
    id, title, kind, owner, state, blocked_by, lease_until, gen,
    ref, excluded, next, created, updated

旧 meta 里的一切（归因、戳记、幂等键等）一律不存：能重算的由派生算，
写冲突靠 gen 校验，租约到期由读取方按 lease_until 判（无回收动作）。

坏数据处置：load 时未知文件、解析失败、文件名与行 id 不符、id 重复
的文件一律隔离（不载入）并记入 Board.warnings，其余行照常载入——
一行坏不砖死整板，警告不许静默。blocked_by 悬空（指向不存在行）
阻断认领，等 ungate 摘掉坏指针，不冒充已解。
"""

import copy
import hashlib
import math
import os
import re
import time

FIELDS = (
    "id", "title", "kind", "owner", "state", "blocked_by", "lease_until",
    "gen", "ref", "excluded", "next", "created", "updated",
)
KINDS = ("work", "review", "decide", "check")
STATES = ("ready", "doing", "done")
POOL = "pool"
LEASE_SEC = 3600

_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")

# ref 规范形：短别名#号（ops#1075）。全格式 owner/repo#号、
# 裸仓名 muse-ops#号在入口自动规范化——错误在最早处被后端
# 修掉，不进板面、不停管线；认不出的仓响亮拒绝带指路。
REF_ALIASES = {
    "pings": "by940528-sudo/muse-pings",
    "ops": "by940528-sudo/muse-ops",
    "trpg": "by940528-sudo/muse-trpg",
    "btc": "by940528-sudo/muse-btc",
    "exp": "by940528-sudo/muse-exp",
    "math": "by940528-sudo/muse-math",
    "sw": "by940528-sudo/sword-world-2-5",
    "tssl": "TSSL-ISI/sword-world-2-5-1",
}
_REF_FULL_TO_ALIAS = {v: k for k, v in REF_ALIASES.items()}
_REF_BARE_TO_ALIAS = {v.split("/", 1)[1]: k
                      for k, v in REF_ALIASES.items()}


def normalize_ref(ref):
    """ref -> 规范形短别名#号；空 ref 返空；认不出抛 LedgerError。"""
    ref = _clean_text(ref or "")
    if not ref:
        return ""
    head, sep, num = ref.partition("#")
    if not sep or not num.isdigit():
        raise LedgerError(
            f"ref 非法: {ref!r}；写短别名#号，如 ops#1075"
            f"（别名：{'/'.join(REF_ALIASES)}）")
    alias = head if head in REF_ALIASES else (
        _REF_FULL_TO_ALIAS.get(head) or _REF_BARE_TO_ALIAS.get(head))
    if alias is None:
        raise LedgerError(
            f"ref 仓认不出: {ref!r}；写短别名#号，如 ops#1075"
            f"（别名：{'/'.join(REF_ALIASES)}）")
    return f"{alias}#{int(num)}"


class LedgerError(Exception):
    """账本拒绝一次操作（业务规则不允许或数据不合法）。"""


class GenConflict(LedgerError):
    """写盘时发现磁盘上的 gen 已变：有人先写了，拒绝覆盖。"""


class ClaimDenied(LedgerError):
    """认领门未过（受阻/排除/额度/归属/状态）。"""


# ---------- 解析 / 序列化 ----------

def _clean_text(s):
    """title/next 等自由文本进 TSV 前去掉制表符与换行。"""
    return " ".join(str(s).split())


def _split_list(s):
    if not s:
        return ()
    return tuple(p.strip() for p in str(s).split(",") if p.strip())


def _int_or_none(s):
    s = (s or "").strip()
    return int(s) if s else None


def parse_row(line):
    """一行 TSV 文本 -> 行 dict。列数、枚举或字段形状不合即抛
    LedgerError（load 时据此隔离该文件）。excluded 只认规范逗号串
    （"" 或 "bai1,bai2"，无空格/空段/重复），blocked_by 只认
    无重复的 id 列表，与 derive 同一形。"""
    parts = line.rstrip("\n").split("\t")
    if len(parts) != len(FIELDS):
        raise LedgerError(f"列数 {len(parts)} != {len(FIELDS)}")
    raw = dict(zip(FIELDS, parts))
    if raw["kind"] not in KINDS:
        raise LedgerError(f"kind 非法: {raw['kind']!r}")
    if raw["state"] not in STATES:
        raise LedgerError(f"state 非法: {raw['state']!r}")
    if raw["owner"] != POOL and not _NAME_RE.match(raw["owner"]):
        raise LedgerError(f"owner 非法: {raw['owner']!r}")
    if not raw["title"].strip():
        raise LedgerError("title 不可为空")
    _check_excluded_shape(raw["excluded"])
    try:
        row = {
            "id": int(raw["id"]),
            "gen": int(raw["gen"]),
            "created": int(raw["created"]),
            "updated": int(raw["updated"]),
            "blocked_by": [int(x) for x in
                           _split_list(raw["blocked_by"])],
            "lease_until": _int_or_none(raw["lease_until"]),
        }
    except ValueError as e:
        raise LedgerError(f"数值列非法: {e}") from e
    if row["id"] < 1 or row["gen"] < 1:
        raise LedgerError(f"id/gen 须为正整数: {raw['id']!r}/{raw['gen']!r}")
    if len(set(row["blocked_by"])) != len(row["blocked_by"]) or \
            any(b < 1 for b in row["blocked_by"]):
        raise LedgerError(f"blocked_by 非法: {raw['blocked_by']!r}")
    for k in ("title", "owner", "ref", "excluded", "next"):
        row[k] = raw[k]
    row["kind"] = raw["kind"]
    row["state"] = raw["state"]
    return row


def _check_excluded_shape(s):
    """excluded 规范形校验：只认 str 逗号串，无空格/空段/重复。"""
    if not isinstance(s, str):
        raise LedgerError(f"excluded 须为逗号串: {s!r}")
    if not s:
        return
    names = s.split(",")
    if any(not _NAME_RE.match(n) for n in names):
        raise LedgerError(f"excluded 成员名非法: {s!r}")
    if len(set(names)) != len(names):
        raise LedgerError(f"excluded 有重复: {s!r}")


def serialize_row(row):
    """行 dict -> 一行 TSV 文本（含尾换行）。与 parse_row 互逆。
    形状不对直接抛错，不把 list 之类 str() 成垃圾落盘。"""
    blocked = row.get("blocked_by")
    if not isinstance(blocked, list) or any(
            isinstance(b, bool) or not isinstance(b, int) or b < 1
            for b in blocked) or len(set(blocked)) != len(blocked):
        raise LedgerError(f"blocked_by 须为无重复 list[int]: {blocked!r}")
    _check_excluded_shape(row.get("excluded"))
    vals = []
    for k in FIELDS:
        v = row.get(k)
        if k == "blocked_by":
            v = ",".join(str(i) for i in blocked)
        vals.append("" if v is None else str(v))
    return "\t".join(vals) + "\n"


def excluded_members(row):
    _check_excluded_shape(row.get("excluded"))
    return _split_list(row.get("excluded"))


def _check_names(s, what):
    # 只认逗号串一形：list 等旧形直接拒，不归一化兼容。
    try:
        _check_excluded_shape(s)
    except LedgerError as e:
        raise LedgerError(f"{what}: {e}") from e


def _now(now):
    return int(time.time()) if now is None else int(now)


# ---------- 存储层 ----------

class Board:
    """一个 board 克隆目录的全部行 + 唯一写入口。

    push: 可注入的推送通道，签名 push(paths, message, expects)，
    expects={路径: 远端应有 blob sha 或 "none"} 是远端 CAS：本地
    检出陈旧时远端已被他人写过，推送被拒而不是覆盖（claim 撞车/
    add 撞号都靠这一条）。None 表示只写本地（测试/离线）。
    """

    def __init__(self, board_dir, push=None):
        self.dir = board_dir
        self.push = push
        self.rows = {}          # id -> row dict
        self._gen = {}          # id -> 载入时磁盘上的 gen（写时校验）
        self.warnings = []      # load 隔离记录 [{file, reason}]
        self._reserved_ids = set()  # 文件名占用的 id（含隔离文件）
        self.load()

    # -- 读 --

    def path_of(self, row_id):
        return os.path.join(self.dir, f"{row_id}.tsv")

    def load(self):
        """载入全部行。未知文件/坏行/id 不符/重复一律隔离记
        warnings，其余照常——不砖整板，也不静默吞掉。"""
        self.rows = {}
        self._gen = {}
        self.warnings = []
        self._reserved_ids = set()
        if not os.path.isdir(self.dir):
            return self
        for name in sorted(os.listdir(self.dir)):
            path = os.path.join(self.dir, name)
            m = re.fullmatch(r"(\d+)\.tsv", name)
            if m is None or not os.path.isfile(path):
                self.warnings.append(
                    {"file": name, "reason": "未知文件，已隔离"})
                continue
            stem = int(m.group(1))
            self._reserved_ids.add(stem)
            try:
                with open(path, encoding="utf-8") as f:
                    lines = [ln for ln in f.read().splitlines()
                             if ln.strip()]
                if len(lines) != 1:
                    raise LedgerError(f"文件须恰一行，实有 {len(lines)} 行")
                row = parse_row(lines[0])
            except (OSError, UnicodeDecodeError, LedgerError) as e:
                self.warnings.append(
                    {"file": name, "reason": f"坏行已隔离: {e}"})
                continue
            if row["id"] != stem:
                self.warnings.append({
                    "file": name,
                    "reason": f"文件名 id {stem} 与行 id {row['id']} "
                              "不符，已隔离"})
                continue
            if row["id"] in self.rows:
                self.warnings.append(
                    {"file": name,
                     "reason": f"行号重复: {row['id']}，已隔离"})
                continue
            self.rows[row["id"]] = row
            self._gen[row["id"]] = row["gen"]
        return self

    def get(self, row_id):
        try:
            return self.rows[row_id]
        except KeyError:
            raise LedgerError(f"行不存在: {row_id}") from None

    def unresolved_blockers(self, row):
        """未解阻塞者：blocked_by 中指向未 done 的行，以及指向
        不存在（悬空/被隔离）行的坏指针——悬空不算已解，认领
        阻断，等 ungate 摘掉；全部阻塞者都 done 才算解。"""
        out = []
        for b in row.get("blocked_by") or []:
            t = self.rows.get(b)
            if t is None or t["state"] != "done":
                out.append(b)
        return out

    def blocker_resolved(self, row):
        return not self.unresolved_blockers(row)

    # -- 写（唯一出口） --

    def _commit(self, row, message, now, is_new=False):
        path = self.path_of(row["id"])
        old_raw = None
        if is_new:
            if os.path.exists(path):
                raise GenConflict(f"行文件已存在: {path}")
            expect = "none"  # 远端同号已存在即撞号，拒推不覆盖
        else:
            disk_gen = None
            if os.path.exists(path):
                with open(path, "rb") as f:
                    old_raw = f.read()
                disk_gen = parse_row(
                    old_raw.decode("utf-8").splitlines()[0])["gen"]
            if disk_gen != self._gen.get(row["id"]):
                raise GenConflict(
                    f"#{row['id']} gen 冲突：载入 {self._gen.get(row['id'])}"
                    f"，磁盘 {disk_gen}")
            row["gen"] = disk_gen + 1
            # git blob sha：远端文件不是这一版即有人先写，拒推。
            expect = hashlib.sha1(
                b"blob " + str(len(old_raw)).encode() + b"\0"
                + old_raw).hexdigest()
        row["updated"] = _now(now)
        os.makedirs(self.dir, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(serialize_row(row))
        os.replace(tmp, path)
        prev_row = copy.deepcopy(self.rows.get(row["id"]))
        prev_gen = self._gen.get(row["id"])
        self.rows[row["id"]] = row
        self._gen[row["id"]] = row["gen"]
        if self.push is not None:
            try:
                self.push([path], message, {path: expect})
            except Exception:
                # 推失败（含远端 CAS 拒绝）回滚本地：本地不许
                # 领先远端冒充已认领/已落行。
                if old_raw is None:
                    os.unlink(path)
                else:
                    with open(path, "wb") as f:
                        f.write(old_raw)
                if prev_row is None:
                    self.rows.pop(row["id"], None)
                    self._gen.pop(row["id"], None)
                else:
                    self.rows[row["id"]] = prev_row
                    self._gen[row["id"]] = prev_gen
                raise
        return row

    # -- 状态机操作 --

    def add(self, title, kind="work", owner=POOL, ref="",
            excluded="", next="", blocked_by=None, actor=None, now=None):
        """建行：state=ready，owner 为 pool（池行）或成员名（指名行）。"""
        if kind not in KINDS:
            raise LedgerError(f"kind 非法: {kind!r}；合法 kind：{'/'.join(KINDS)}")
        title = _clean_text(title)
        if not title:
            raise LedgerError("title 不可为空")
        if owner != POOL and not _NAME_RE.match(owner or ""):
            raise LedgerError(f"owner 非法: {owner!r}")
        _check_names(excluded, "excluded 成员名")
        blockers = []
        if blocked_by is not None:
            blockers = ([blocked_by] if isinstance(blocked_by, int)
                        else list(blocked_by))
            if len(set(blockers)) != len(blockers) or any(
                    isinstance(b, bool) or not isinstance(b, int)
                    for b in blockers):
                raise LedgerError(f"blocked_by 非法: {blockers!r}")
            for b in blockers:
                self._check_block_target(b, self_id=None)
        now = _now(now)
        row = {
            # 隔离文件占用的 id 也不复用，免得新行撞上坏文件。
            "id": max([*self.rows, *self._reserved_ids], default=0) + 1,
            "title": title, "kind": kind, "owner": owner, "state": "ready",
            "blocked_by": blockers, "lease_until": None, "gen": 1,
            "ref": normalize_ref(ref),
            "excluded": ",".join(_split_list(excluded)),
            "next": _clean_text(next), "created": now, "updated": now,
        }
        return self._commit(row, f"add #{row['id']} {title}", now,
                            is_new=True)

    def claim(self, row_id, member, quota=None,
              lease_sec=LEASE_SEC, now=None):
        """认领：ready -> doing，写租约，owner=member。

        校验（任一不过抛 ClaimDenied）：
        - 状态须 ready；doing 且租约已过期的行视同回池可再认领
          （到期与否只按 lease_until 读判，不另写回收动作）；
        - 指名行（owner 为他人）不可抢；
        - blocked_by 未解不可 claim；
        - member 在 excluded 内不可 claim；
        - 额度门：quota 给出 (used, elapsed) 或 member->(used, elapsed)
          的可调用对象时，须 used <= sqrt(elapsed)；只拦池行新
          认领，指名行/在办续租照常（正文口径：超线只停从池
          认领新活，在办、点名、已接审查照常）。
        """
        row = self.get(row_id)
        now = _now(now)
        if row["state"] == "done":
            raise ClaimDenied(f"#{row_id} 已 done")
        owner = row["owner"]
        if row["state"] == "doing":
            live = (row["lease_until"] is not None
                    and row["lease_until"] > now)
            if live:
                if owner != member:
                    raise ClaimDenied(
                        f"#{row_id} 正由 {owner} 持有（租约未过期）")
                # 本人续租：继续走完其余校验
            else:
                owner = POOL  # 租约已过期：视同回池，不再算原持有者指名
        if owner not in (POOL, member):
            raise ClaimDenied(
                f"#{row_id} 是 {row['owner']} 的指名行，不可代领")
        if not self.blocker_resolved(row):
            raise ClaimDenied(
                f"#{row_id} 被 {self.unresolved_blockers(row)} 卡住，未解")
        if member in excluded_members(row):
            raise ClaimDenied(f"#{row_id} 已排除 {member}")
        if quota is not None and owner == POOL:
            try:
                used, elapsed = quota(member) if callable(quota) else quota
            except (TypeError, ValueError) as e:
                raise ClaimDenied(f"额度形状非法: {quota!r}") from e
            # elapsed=None（缺 reset_at，见 derive.window_t）= 额度
            # 未知：未知不算有量，池行认领阻断并明说，不冒充放行。
            if isinstance(used, bool) or isinstance(elapsed, bool) \
                    or not isinstance(used, (int, float)) \
                    or not isinstance(elapsed, (int, float)) \
                    or not math.isfinite(used) \
                    or not math.isfinite(elapsed) \
                    or not (0 <= used <= 1) or not (0 <= elapsed <= 1):
                raise ClaimDenied(
                    f"额度未知或非法（used={used!r}, "
                    f"elapsed={elapsed!r}）：池行认领阻断，先补额度戳")
            if used > math.sqrt(elapsed):
                raise ClaimDenied(
                    f"额度门：used {used} > sqrt({elapsed})")
        # 顺手清已 done 的阻塞指针：阻塞已解的残留不留给人工。
        row["blocked_by"] = [b for b in row.get("blocked_by") or []
                             if self.rows.get(b, {}).get("state") != "done"]
        row["state"] = "doing"
        row["owner"] = member
        row["lease_until"] = now + int(lease_sec)
        return self._commit(row, f"claim #{row_id} by {member}", now)

    def done(self, row_id, member, now=None):
        """办结：doing -> done（须本人），清租约。"""
        row = self.get(row_id)
        if row["state"] != "doing":
            raise LedgerError(f"#{row_id} 非 doing（{row['state']}）")
        if row["owner"] != member:
            raise LedgerError(f"#{row_id} 持有者是 {row['owner']}")
        row["state"] = "done"
        row["lease_until"] = None
        return self._commit(row, f"done #{row_id} by {member}", now)

    def release(self, row_id, member, now=None):
        """放回：doing -> ready（须本人），清租约，owner 回 pool。"""
        row = self.get(row_id)
        if row["state"] != "doing":
            raise LedgerError(f"#{row_id} 非 doing（{row['state']}）")
        if row["owner"] != member:
            raise LedgerError(f"#{row_id} 持有者是 {row['owner']}")
        row["state"] = "ready"
        row["owner"] = POOL
        row["lease_until"] = None
        return self._commit(row, f"release #{row_id} by {member}", now)

    def _check_block_target(self, target_id, self_id):
        if target_id == self_id:
            raise LedgerError("不可卡住自己")
        target = self.rows.get(target_id)
        if target is None:
            raise LedgerError(f"blocked_by 目标不存在: {target_id}")
        if target["state"] == "done":
            raise LedgerError(f"blocked_by 目标 #{target_id} 已 done")

    def gate(self, row_id, blocked_by, actor=None, now=None):
        """给行加一个阻塞者（已在列中则幂等）。一行可被多行阻塞，
        全部阻塞者 done 才算解。"""
        row = self.get(row_id)
        if row["state"] == "done":
            raise LedgerError(f"#{row_id} 已 done，不可 gate")
        if blocked_by in (row.get("blocked_by") or []):
            return row  # 幂等：已在列中不写盘、不涨 gen
        self._check_block_target(blocked_by, self_id=row_id)
        # 成环检出：阻塞链绕回自己则两行永久互卡、无人能解。
        seen, stack = set(), [blocked_by]
        while stack:
            cur_id = stack.pop()
            if cur_id == row_id:
                raise LedgerError(
                    f"gate 成环：#{blocked_by} 的阻塞链绕回 #{row_id}，"
                    "互卡无解；先 ungate 拆掉链上某一环")
            if cur_id in seen: continue
            seen.add(cur_id)
            t = self.rows.get(cur_id)
            if t: stack.extend(t.get("blocked_by") or [])
        cur = list(row.get("blocked_by") or [])
        cur.append(blocked_by)
        row["blocked_by"] = cur
        return self._commit(row, f"gate #{row_id} -> #{blocked_by}", now)

    def ungate(self, row_id, blocked_by=None, actor=None, now=None):
        """去掉一个阻塞者；blocked_by 不给则全清。"""
        row = self.get(row_id)
        if row["state"] == "done":
            raise LedgerError(f"#{row_id} 已 done，不可 ungate")
        cur = list(row.get("blocked_by") or [])
        if blocked_by is None:
            if not cur:
                return row  # 幂等：本就无阻塞，不写盘、不涨 gen
            cur = []
        elif blocked_by in cur:
            cur.remove(blocked_by)
        else:
            return row  # 幂等：该阻塞者本就不在列中
        row["blocked_by"] = cur
        msg = (f"ungate #{row_id} -#{blocked_by}"
               if blocked_by is not None else f"ungate #{row_id}")
        return self._commit(row, msg, now)

    def note(self, row_id, next_text, actor=None, now=None):
        """改 next（一句话）。done 行不可改。"""
        row = self.get(row_id)
        if row["state"] == "done":
            raise LedgerError(f"#{row_id} 已 done，不可 note")
        row["next"] = _clean_text(next_text)
        return self._commit(row, f"note #{row_id}", now)

    def progress(self, row_id, member, next_text=None, now=None):
        """报进度：doing 本人刷新 updated，并可同时改 next。"""
        row = self.get(row_id)
        if row["state"] != "doing":
            raise LedgerError(f"#{row_id} 非 doing（{row['state']}）")
        if row["owner"] != member:
            raise LedgerError(f"#{row_id} 持有者是 {row['owner']}")
        now = _now(now)  # now 可省，自动取当前时刻
        if next_text is not None:
            row["next"] = _clean_text(next_text)
        # 报进度即续租：长活派工期间行不回池，防他人重复认领。
        row["lease_until"] = now + LEASE_SEC
        return self._commit(row, f"progress #{row_id} by {member}", now)

    CORRECT_FIELDS = ("excluded", "ref", "title", "next")

    def correct(self, row_id, field, value, actor=None, now=None):
        """订正元数据：只许 CORRECT_FIELDS 四个字段，走 gen 校验。"""
        if field not in self.CORRECT_FIELDS:
            raise LedgerError(
                f"correct 不许改字段 {field}；可改："
                f"{'/'.join(self.CORRECT_FIELDS)}")
        row = self.get(row_id)
        if row["state"] == "done":
            raise LedgerError(f"#{row_id} 已 done，不可 correct")
        if field == "excluded":
            if actor and actor in excluded_members(row) \
                    and actor not in _split_list(value):
                raise LedgerError(
                    f"#{row_id} 已排除 {actor}，当事人不可自助解除排除；"
                    "请落行请他人订正")
            _check_names(value, "excluded 成员名")
            row[field] = ",".join(_split_list(value))
        else:
            v = _clean_text(value)
            if field == "ref":
                v = normalize_ref(v)
            if field == "title" and not v:
                raise LedgerError("title 不可为空")
            row[field] = v
        return self._commit(row, f"correct #{row_id} {field}", now)
