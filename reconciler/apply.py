#!/usr/bin/env python3
"""reconciler.apply — live 写路径（ops #27 外部评审 P0-6）。

为什么存在：旧版 clerk 没有任何写板代码，emit() 的「每小时 20 项熔断」
只统计单次运行（Actions 每次都是新进程，等于没有护栏）；去重靠
--dedup-file 且 seen 在校验前就 add，失败事件会被去重吞掉。

本模块是现行执行器（只执行计划动作的写入与幂等/CAS 处置，
动作判据在 rules.predicates、文本解析在 facts，ops#612 R4）：workflow 自动事件默认 live（CLERK_LIVE_ENABLE=1），
经 reconciler 入口调用本模块。

- 写板经 store 单点（CAS＋重试唯一实现，ops#647）：本模块只给
  transact 闭包与动作判据，后端由调用方注入（live=GitBackend、
  测试=FakeBackend）；
- 幂等靠板上判据：新建行带 src（来源评论 id／请求人），同 kind＋src 的
  未完行已存在就不再建——不靠 dedup 文件；再叠义务幂等键去重
  （teamlib.obligation_key 单点，ops#592），src 不同但同一义务
  （含大小写/全称短名变体）不落第二张，落盘行 meta.idem 留键；
- 评论＋落行双写（ops#592）：同动作带 comment＋row 先落行后发帖，
  行失败帖不发、帖失败重跑只补帖，形态不全整动作 failed；
- 不设写入上限（2026-12-11 删熔断，用户亲示）：旧版按最近 60 分钟
  [clerk] 提交数熔断、超额动作静默丢弃，实测把待审行饿死且不留
  记录（PR #40/#41/#42/#44）；计划有几项写几项，写失败走 failed
  出声＋分级退出，不靠丢弃护栏。
- seen 在写成功后才记：apply() 只把真正落盘的动作回报给调用方，
  调用方据此记 seen；失败的事件不进 seen，下轮可重试。
- 写冲突处置（B 方案）：已存在行按快照 sha 落写撞 409（快照后被
  并发提交改过）时，重读当前行、把本轮字段改动重放上去、用新 sha
  只重试一次；非冲突错误不重试。整轮退出分级见 grade_round()：
  个别行失败只警告退出 0，全灭/系统性错误才退出 1——失败行靠下一
  轮幂等重规划自愈，不许整轮判红放大成假事故，也不许静默吞。
- CAS 配对（板行 3335）：rows 与 shas 必须同源同一快照。2026-12-15
  实发：行内容取 workflow 开局同步的本地快照、blob sha 却在落盘时
  现取远端 HEAD 树，done 提交恰落两读之间时新 sha 配旧行整行写回，
  已 done 行被计轮更新复活回 doing。board 的 sha 一律由快照文件
  本地现算（snapshot_shas），与行内容天然配对；并发改动必撞 409
  走重读合并。合并亦守终态：重读行已 done 而快照未 done 时，元数据
  更新只合并 meta 增量，不许改 state/lease_until/holder/owner
  （整类同窗写同口径，不只计轮一条）。

行文件读写：读走调用方给的快照（rows＋shas，与 team read_state 同形），
写走 store.transact/publish（board/<id>.tsv，dump_row，snapshot sha）。
- 归档同窗（板行 3354）：归档是整批「写副本＋删原件」，同样必须
  带 snapshot sha 核对——旧路以快照行内容整批覆盖＋删除、不核 sha，
  快照与落盘之间并发的 rounds 等 meta 更新会被 stale 归档副本吞掉
  （不复活、但更新丢失）。现行：batch entries 附 expect_shas，落盘层
  对基树/本地文件核对，不符回 409 且零写入；本层重读现行行（仍
  done 才归档）以新内容＋新 sha 只重试一次。逐行回退路径同口径：
  删原件 CAS 撞 409 时重读合并重写副本，不拿新 sha 直接删。无
  snapshot sha 的行不归档（failed 出声），不无条件覆盖。
"""
import hashlib
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import archiveio  # noqa: E402 归档分支读法/分流（ops#658）
import store  # noqa: E402 写板单点（CAS/重试/三后端）
import teamlib  # noqa: E402
sys.path.insert(0, os.path.join(_ROOT, "clerk"))
import bookkeep  # noqa: E402  M11 状态块拼接纯函数（与 planner 同一份）

REPO = "by940528-sudo/muse-pings"
COMMIT_PREFIX = "[clerk]"
CONFLICT_STATUS = 409  # Contents PUT 的 sha 与现行 blob 不符（快照后被并发改过）
AUTH_FAIL_STATUSES = (401, 403)


def grade_round(result):
    """整轮退出分级（B 方案，用户 2026-12-11 亲点）：个别行写失败
    （已在 _write_existing 里重试一次仍没成）只出声警告、退出 0——
    失败行靠下一轮幂等重规划自愈，整轮判红只会把日常 CAS 冲突
    放大成假事故。退出 1 只留三种：本轮写尝试全部失败、系统性
    错误（多条 401/403，多为凭据/权限问题）、整轮未跑完（崩溃
    由进程非零退出天然覆盖，不在此函数内判）。"""
    failed = result.get("failed") or []
    if not failed:
        return 0
    done_ok = sum(len(result.get(k) or []) for k in
                  ("written", "closed", "commented", "comment_skipped", "patched", "deleted"))
    if done_ok == 0:
        return 1
    auth = sum(1 for _key, st in (result.get("failed_detail") or [])
               if st in AUTH_FAIL_STATUSES)
    return 1 if auth >= 2 else 0


class _ExpectMismatch(Exception):
    """update.expect fencing 不符（规划后行已被并发换手）：
    跳过该动作不 clobber，下轮电平重规划自愈（ops#655）。"""


# ---------- M1：issue 侧真动作（关单／评论）与评论幂等 ----------

def full_repo(repo):
    """仓名 -> owner/repo 全名：已带 / 原样；短名（muse-pings 等）补 owner；
    规范短名走 teamlib.REPO_FULL（仓注册表派生）。"""
    repo = str(repo or "")
    if "/" in repo:
        return repo
    if repo in teamlib.REPO_FULL:
        return "by940528-sudo/" + teamlib.REPO_FULL[repo]
    return "by940528-sudo/" + repo


def clerk_marker(key):
    """文员评论幂等标记：正文末尾的 HTML 注释，GitHub 页面不渲染、
    API 可回读。key 为动作的稳定去重键（如 close-89-pr-981）。"""
    return f"<!-- clerk:{key} -->"


def with_clerk_marker(body, key):
    body = body or ""
    marker = clerk_marker(key)
    return body if marker in body else body.rstrip() + f"\n\n{marker}"


def has_clerk_marker(comments, key):
    """已有评论列表（dict 列表，取 body）里是否已有同 key 标记。"""
    marker = clerk_marker(key)
    return any(marker in (c.get("body") or "") for c in comments or ())


def _note_meta(existing_meta, draft):
    """提示改向（M1 第 3 项）：给 agent 的提示/催办不走 GitHub 评论，
    写进对应板行 meta 的 note 键（team next 读板时随行呈现）。
    草稿压成单行（meta 列不许含制表/换行），超长截断留省略号。"""
    meta = teamlib.parse_meta(existing_meta or "")
    note = " ".join(str(draft or "").split())
    if len(note) > 300:
        note = note[:297] + "..."
    if note:
        meta["note"] = note
    return teamlib.fmt_meta(meta)


def snapshot_shas(board_dir, prefix="board"):
    """快照目录 *.tsv -> {f"{prefix}/<name>": git blob sha}，由文件
    字节本地现算（sha1("blob <len>\\0"+bytes)，与 GitHub blob sha
    同算法）。CAS 的 sha 必须与 rows 同源同一快照（板行 3335）：
    拿落盘时现取的远端 sha 配快照旧行，等于无条件整行覆盖，并发
    done 会被元数据更新复活。目录不存在回 {}（写时无 sha、撞
    422/409 进 failed 出声，不静默覆盖）。"""
    out = {}
    if not board_dir or not os.path.isdir(board_dir):
        return out
    for name in sorted(os.listdir(board_dir)):
        if not name.endswith(".tsv"):
            continue
        with open(os.path.join(board_dir, name), "rb") as f:
            data = f.read()
        out[f"{prefix}/{name}"] = hashlib.sha1( b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
    return out


def _merge_meta_delta(base_meta, target_meta, fresh_meta):
    """meta 三方合并：只把 target 相对 base 的增量（改/增/删键）
    重放到 fresh 上，fresh 里并发写入的其它键原样保留。计划层给的
    update.set.meta 是按快照行拼的整串，冲突重放时整串覆盖会抹掉
    并发 meta（如 done_by/verdict），故只重放增量（板行 3335）。"""
    base = teamlib.parse_meta(base_meta or "")
    target = teamlib.parse_meta(target_meta or "")
    merged = teamlib.parse_meta(fresh_meta or "")
    for k, v in target.items():
        if base.get(k) != v:
            merged[k] = v
    for k in base:
        if k not in target:
            merged.pop(k, None)
    return teamlib.fmt_meta(merged)


def _done_meta(existing_meta, action, now, base_meta=None, preserve_done=False):
    """文员销行 meta 单点留痕（板行 2671）：一切 row-done 落盘
    必记 done_by/done_at/done_reason（理由取动作 text，缺时退
    draft/kind），不许无理由销账——此前 text 只进日志、meta 无
    销账理由，误销无从追责（muse-pings#121 板行 2658）。动作
    自带 update.set.meta（如 /verdict 收口的 verdict/verdict_by）
    同批合并落盘，不再被 done 分支吞掉；draft 仍走 note 键。
    base_meta 在位时 upd meta 只重放相对快照的增量（冲突重读合并，
    不抹并发键）；preserve_done（重读行已被并发置 done）时保留
    既有 done_by/done_at/done_reason，不改写销账事实。"""
    meta = teamlib.parse_meta(existing_meta or "")
    upd = ((action.get("update") or {}).get("set") or {})
    if upd.get("meta"):
        if base_meta is None:
            meta.update(teamlib.parse_meta(upd["meta"]))
        else:
            meta = teamlib.parse_meta(_merge_meta_delta( base_meta, upd["meta"], existing_meta))
    draft = action.get("draft")
    if draft:
        note = " ".join(str(draft).split())
        if len(note) > 300:
            note = note[:297] + "..."
        if note:
            meta["note"] = note
    reason = " ".join(str(action.get("text") or draft
                          or action.get("kind") or "row-done").split())
    if len(reason) > 300:
        reason = reason[:297] + "..."
    # preserve_done：行已被并发置 done（team 侧 done 不写 done_by，
    # 故不以 done_by 在位为条件），不冒记 clerk 销账事实。
    if not preserve_done:
        meta["done_by"] = "clerk"
        meta["done_at"] = str(now)
        meta["done_reason"] = reason
    return teamlib.fmt_meta(meta)


class _ApplyCtx:
    """apply 一轮共享状态（各动作分支方法共用，替代闭包 locals）。"""

    def __init__(self, **kw):
        self.__dict__.update(kw)


class ActionApplier:
    """文员动作执行器：计划动作的写入与幂等处置。写板经注入的
    store.Store（CAS/重试单点，后端决定落点：live 本地 git、
    测试 FakeBackend）；issue 侧经 issues
    后端（缺省同 store 后端，live 时为 RestBackend 凭据分离）。"""

    def __init__(self, store_, issues=None, repo=REPO, board_dir_name="board",
                 archive_dir_name="board-archive", board_branch="unknown"):
        self.store = store_
        self.issues = issues if issues is not None else store_.backend
        self.repo = repo
        self.board_dir_name = board_dir_name
        self.archive_dir_name = archive_dir_name
        self.archived_ids = set()  # 调用方填：归档 id 集合，新 id 不复用
        # 写目标必须明示 board/main（缺省 unknown fail-closed）
        self.board_branch, self.main_only_ids = board_branch, set()
        self.main_won_ids, self.main_shas = set(), {}  # main CAS 面
        self.main_copy_shas = {}  # main 面全部 board 文件 sha（5981 归档删 main 副本）
        self.simulate_file_deletes = False  # 影子模式置 True：delete_file 只记账不真删

    @property
    def _archive_branch(self):
        # 真归档副本落 archive 分支；夹具目录名落 main 同名目录。
        return "archive" if self.archive_dir_name == "board-archive" else "main"

    def _read_current(self, path, branch=None):
        """重读仓内当前行文件 -> (row, sha)；后端无 get_contents、
        读失败或内容解析不出恰一行时返回 (None, None)，调用方
        据此放弃重试（不拿旧 sha 硬写、不无 sha 覆盖）。"""
        if getattr(self.store.backend, "get_contents", None) is None:
            return None, None
        try:
            status, text, sha = self.store.read(path, branch=branch)
        except Exception:
            return None, None
        if status != 200 or not text:
            return None, None
        parsed = teamlib.parse_board(text)
        if len(parsed) != 1:
            return None, None
        return parsed[0], sha

    def _main_cas_ok(self, rid):
        """main 版胜出行落写前核 main 现行 sha 与快照一致。"""
        if rid not in self.main_won_ids:
            return True
        path = f"{self.board_dir_name}/{rid}.tsv"
        return self._read_current(path, branch="main")[1] == self.main_shas.get(path)

    def _write_existing(self, row, mutate, expect_sha, message):
        """写已存在行（done／update 共用）：经 store.transact
        落写，撞 409 时 plan 重放——重读当前行、把 mutate 重放
        上去、用新 sha 只重试一次（retries=2）；非冲突错误不
        重试。返回 (status, final)：成功 final 为实际落盘行
        dict，失败 final=None、status 为末次状态码。"""
        if not self._main_cas_ok(row["id"]): return CONFLICT_STATUS, None
        state = {"first": True}

        def plan():
            if state["first"]:
                state["first"] = False
                cand = dict(row)
                mutate(cand)
                return [store.Write(f"{self.board_dir_name}/{row['id']}.tsv", teamlib.dump_row(cand), expect_sha, branch=self.board_branch)], cand
            fresh, fresh_sha = self._read_current(f"{self.board_dir_name}/{row['id']}.tsv", branch=self.board_branch)
            if fresh is None or fresh.get("id") != row["id"] \
                    or not fresh_sha:
                raise store.WriteError(CONFLICT_STATUS, "reread-failed", str(row["id"]))
            mutate(fresh)
            return [store.Write(f"{self.board_dir_name}/{row['id']}.tsv",
                teamlib.dump_row(fresh), fresh_sha, branch=self.board_branch)], fresh

        try:
            final = self.store.transact(plan, message, retries=2, on_retry=lambda *a: None)
            return 201, final
        except store.WriteError as e:
            return e.status, None

    def _cleanup_archive_copies(self, copy_ids, msg, failed_detail):
        """清先写副本，不留活行与副本并存（读不到行由调用方
        排除：可能已被并发归档，副本是唯一件）。"""
        copy_ids = list(dict.fromkeys(copy_ids))
        if not copy_ids:
            return
        entries = [(f"{self.archive_dir_name}/{i}.tsv", None)
                   for i in copy_ids]  # 删除条目
        try:
            self.store.publish(lambda: (entries, {}, []), msg, branch=self._archive_branch,
                               retries=2, on_retry=lambda *a: None)
        except store.WriteError:
            failed_detail.extend((i, "archive-copy-cleanup-failed")
                                 for i in copy_ids)

    def _delete_face_copies(self, branch, items, msg):
        """整批删一面旧副本 items=[(id, path, sha)]，expect
        sha CAS 一次 publish。返回失败 [(id, 原因)]，成功
        空表。删除失败不回滚已归档正本：存量清扫下轮凭
        boardio.stale_archive_copies 重算重试（可重入，
        EXP-0013 批外幂等尾步）。"""
        items = list(dict.fromkeys(items))
        if not items:
            return []
        entries = [(path, None) for _i, path, _sha in items]
        expect = {path: sha for _i, path, sha in items}
        try:
            self.store.publish(
                lambda: (entries, expect, [i for i, _p, _s in items]),
                msg, branch=branch, retries=2,
                on_retry=lambda *a: None)
            return []
        except store.WriteError:
            return [(i, "stale-copy-cleanup-failed")
                    for i, _p, _s in items]

    def sweep_stale_copies(self, stale_copies, msg=None):
        """存量清扫（5981）：删双面已归档旧副本（清单由
        boardio.machine_snapshot 按 archive 正本 gen/updated
        不低于副本算出）。返回 (已删 [(branch,id)], 失败
        [(id,原因)])；逐面整批一次 publish，不逐文件。"""
        deleted, failed = [], []
        for branch in sorted(stale_copies or {}):
            items = stale_copies[branch]
            if not items:
                continue
            bad = self._delete_face_copies(
                branch, items,
                msg or f"{COMMIT_PREFIX} sweep archived stale copies")
            bad_ids = {i for i, _r in bad}
            deleted.extend((branch, i) for i, _p, _s in items
                           if i not in bad_ids)
            failed.extend(bad)
        return deleted, failed

    def _delete_main_copies(self, ids, msg):
        """归档同批删 main 面副本（5981）：写目标为 board
        时 board 删除只落 board 面，main 旧副本须同批删，
        不再靠墓碑过滤长期留存；main_only 行同理（此前只
        落 archive 副本、main 原件永留）。无 main 副本 sha
        的行跳过（存量清扫兜底）。"""
        if self.board_branch != "board":
            return []
        items = [(i, f"{self.board_dir_name}/{i}.tsv",
                  self.main_copy_shas[f"{self.board_dir_name}/{i}.tsv"])
                 for i in ids
                 if self.main_copy_shas.get(
                     f"{self.board_dir_name}/{i}.tsv")]
        return [(i, "archive-main-copy-cleanup-failed")
                for i, _r in self._delete_face_copies(
                    "main", items, msg)]

    def _archive_batch(self, batch_rows, shas):
        """整批归档（板行 3354）：经 store.publish 整批一次落盘，
        entries 以快照行内容＋snapshot sha 核对；撞 409 时 plan
        重放逐行重读现行行，仍 done 的以新内容＋新 sha 只重试
        一次（并发 rounds 等 meta 更新随副本保留），已非 done／
        读不到的行不归档、进 failed 出声。无 snapshot sha 的行
        不进批。返回 (成功行 id 列表, [(行 id, 状态/原因)])。"""
        pending, failed_detail = [], []
        for r in batch_rows:
            sha = shas.get(f"{self.board_dir_name}/{r['id']}.tsv")
            if not sha and r["id"] not in self.main_only_ids:
                failed_detail.append((r["id"], "archive-no-snapshot-sha"))
            else:  # main 独有行落副本，main 原件同批删（5981）
                pending.append((r, sha, r["id"] in self.main_only_ids))
        pending = [x for x in pending if self._main_cas_ok(x[0]["id"]) or
                   failed_detail.append((x[0]["id"], "archive-main-cas-mismatch"))]
        if not pending:
            return [], failed_detail
        state = {"pending": pending, "first": True, "stale": [], "unreadable": []}

        def plan():
            if not state["first"]:
                retry = []
                for r, _sha, main_only in state["pending"]:
                    fresh, fresh_sha = self._read_current(f"{self.board_dir_name}/{r['id']}.tsv", branch="main" if main_only else self.board_branch)
                    if (fresh is None or fresh.get("id") != r["id"]
                            or not fresh_sha):
                        state["unreadable"].append(r["id"])
                        failed_detail.append( (r["id"], "archive-reread-failed"))
                    elif fresh.get("state") != "done":
                        state["stale"].append(r["id"])
                        failed_detail.append( (r["id"], "archive-no-longer-done"))
                    else:
                        retry.append((fresh, None if main_only else fresh_sha, main_only))
                state["pending"] = retry
                if not retry:
                    raise store.WriteError(CONFLICT_STATUS, "archive-none-retryable")
            state["first"] = False
            entries, expect = [], {}
            for r, sha, main_only in state["pending"]:
                entries.append((f"{self.archive_dir_name}/{r['id']}.tsv", teamlib.dump_row(r)))
                if sha and not main_only:
                    board_path = f"{self.board_dir_name}/{r['id']}.tsv"
                    entries.append((board_path, None))
                    expect[board_path] = sha
            return entries, expect, [r["id"] for r, _s, _m in state["pending"]]

        ids = [r["id"] for r, _sha, _m in pending]
        msg = (f"{COMMIT_PREFIX} archive batch {len(ids)} rows\n\n"
               + " ".join(f"#{i}" for i in ids))
        # 两段落盘：副本先落 archive、删除再落写目标分支。
        def split_plan(want_arch):
            def _plan():
                entries, expect, ok = plan()
                arch, board = archiveio.archive_batch_split( entries, self.archive_dir_name)
                return ((arch, {}, ok) if want_arch
                        else (board, expect, ok))
            return _plan

        def cleanup_stale():
            self._cleanup_archive_copies(state["stale"], msg, failed_detail)

        stage = "archive"
        try:
            self.store.publish(split_plan(True), msg, branch=self._archive_branch, retries=2, on_retry=lambda *a: None)
            stage, state["first"] = "board", True
            ok_ids = self.store.publish(split_plan(False), msg, branch=self.board_branch, retries=2, on_retry=lambda *a: None)
        except store.WriteError as e:
            done_ids = {rid for rid, _st in failed_detail}
            failed_detail.extend( (i, e.status) for i in ids if i not in done_ids)
            if stage == "board":  # 副本已落、删除失败：全清
                self._cleanup_archive_copies( (i for i in ids if i not in
                     set(state["unreadable"])), msg, failed_detail)
            else:
                cleanup_stale()
            return [], failed_detail
        # board 面删除已落地：同批删 main 面旧副本（5981），
        # 失败只出声进 failed_detail，存量清扫下轮重试，
        # 不报全批失败、不回滚 archive 正本。
        failed_detail.extend(self._delete_main_copies(ok_ids, msg))
        # 删除已落地：终同步失败只出声，不报全批失败。
        sync = [(f"{self.archive_dir_name}/{r['id']}.tsv", teamlib.dump_row(r))
                for r, _s, _m in state["pending"]]
        try:
            self.store.publish(lambda: (sync, {}, ok_ids), msg, branch=self._archive_branch, retries=2, on_retry=lambda *a: None)
        except store.WriteError:
            failed_detail.extend((i, "archive-copy-sync-failed")
                                 for i in ok_ids)
        cleanup_stale()
        return ok_ids, failed_detail

    def _archive_one(self, row, shas):
        """逐行归档回退（后端无 batch_write 时，板行 3354 同
        口径）：经 store.transact 同笔写归档副本＋删原件（删带
        snapshot sha CAS）；撞 409 plan 重放重读现行行，仍 done
        才以新内容重写副本后删，只重试一次——不拿新 sha 直接
        删、吞并发更新。无 snapshot sha 不归档。返回
        (成功 bool, 失败状态/原因或 None)。"""
        board_path = f"{self.board_dir_name}/{row['id']}.tsv"
        archive_path = f"{self.archive_dir_name}/{row['id']}.tsv"
        main_only = row["id"] in self.main_only_ids
        if not shas.get(board_path) and not main_only:
            return False, "archive-no-snapshot-sha"
        if getattr(self.store.backend, "delete_contents", None) is None:
            return False, "no-delete-backend"
        if not self._main_cas_ok(row["id"]): return False, "archive-main-cas-mismatch"
        state = {"cur": row, "cur_sha": shas.get(board_path),
                 "first": True, "copy_present": False}

        def plan():
            if not state["first"]:
                fresh, fresh_sha = self._read_current(
                    board_path, branch="main" if main_only else self.board_branch)
                if fresh is None or fresh.get("id") != row["id"] \
                        or not fresh_sha:
                    raise store.WriteError(
                        CONFLICT_STATUS, "archive-reread-failed")
                if fresh.get("state") != "done":
                    raise store.WriteError(
                        CONFLICT_STATUS, "archive-no-longer-done")
                state["cur"], state["cur_sha"] = fresh, fresh_sha
            state["first"] = False
            content = teamlib.dump_row(state["cur"])
            old, archive_sha = self._read_current(
                archive_path, branch=self._archive_branch)
            writes = []
            if old is not None and teamlib.dump_row(old) == content:
                state["copy_present"] = True
            else:
                writes.append(store.Write(
                    archive_path, content, archive_sha,
                    branch=self._archive_branch, on_success=lambda:
                    state.update(copy_present=True)))
            if not main_only:
                writes.append(store.Write(board_path, None, state["cur_sha"],
                                          branch=self.board_branch))
            return writes, None

        try:
            self.store.transact(
                plan, f"{COMMIT_PREFIX} archive #{row['id']}",
                retries=2, on_retry=lambda *a: None)
            # 同批删 main 面旧副本（5981，含 main_only 原件）；
            # 失败不推翻已归档，原因随成功返回由调用方披露，
            # 存量清扫下轮重试。
            bad = self._delete_main_copies(
                [row["id"]],
                f"{COMMIT_PREFIX} archive #{row['id']}")
            return True, (bad[0][1] if bad else None)
        except store.WriteError as e:
            if e.detail == "archive-reread-failed":
                return False, e.detail  # 可能已并发归档，副本不清
            # 副本已先写而删原件失败/行已重开：清副本。
            _o, copy_sha = self._read_current(
                archive_path, branch=self._archive_branch)
            if copy_sha and state["copy_present"]:
                ok, _st, _detail = self.store.attempt_write(
                    store.Write(archive_path, None, copy_sha,
                                branch=self._archive_branch),
                    f"{COMMIT_PREFIX} archive #{row['id']} cleanup")
                if not ok:
                    return False, "archive-copy-cleanup-failed"
            if e.detail == "archive-no-longer-done":
                return False, e.detail
            return False, e.status

    def _put_new_row(self, new, draft):
        """新建行落盘：快照陈旧撞已存在 id（422）时经 store bump
        顺延重试（板行 508，上限 100）；非撞号失败不顺延。
        返回 (ok, status)，new["id"] 为最终尝试号。"""
        bumps = [0]

        def row_write():
            if draft:
                # draft 里的 {row_id} 以本次落盘实号填（撞 id 顺延
                # 时随实号变，不写计划阶段猜的号）；重建 meta 后再
                # 带 origin（ops#591 首审返工：防 origin 被覆盖）。
                new["meta"] = _note_meta(
                    new.get("meta"),
                    draft.replace("{row_id}", str(new["id"])))
                teamlib.with_origin_meta(new)
            return store.Write(f"{self.board_dir_name}/{new['id']}.tsv",
                teamlib.dump_row(new), None, bump=bump, branch=self.board_branch,
                message=f"{COMMIT_PREFIX} add #{new['id']} ({new.get('kind') or 'work'})")

        def bump():
            if bumps[0] >= 99:
                return None
            bumps[0] += 1
            new["id"] += 1
            return row_write()

        try:
            self.store.transact(lambda: ([row_write()], None), f"{COMMIT_PREFIX} add",
                                retries=1, on_retry=lambda *a: None)
            return True, 201
        except store.WriteError as e:
            return False, e.status

    def _apply_patch_body(self, a, ctx):
        # M11 状态块维护：PATCH 前重读正文再拼（快照正文可能
        # 已被人工改过，整帖替换不许覆盖人工叙事/新改动）；
        # 重拼后已一致则跳过（幂等）。读不到正文宁可失败
        # 出声重试，不盲写。残余窗口（S6）：GET 与 PATCH 之间
        # 无条件写（Issues API 无 If-Match），人工恰在此窗口
        # 改帖仍可能被覆盖——窗口已缩到单次往返，彻底消除
        # 需 API 条件写支持，现阶段接受并在此标明。
        if not a.get("writes"):
            return
        pb = a["patch_body"]
        repo = full_repo(pb.get("repo") or self.repo)
        number = int(pb["number"])
        getter, patcher = (getattr(self.issues, "get_issue", None),
                           getattr(self.issues, "patch_issue", None))
        if getter is None or patcher is None:
            ctx.failed.append(number)
            ctx.failed_detail.append((f"{repo}#{number}", "no-patch-body-backend"))
            return
        st, cur = getter(repo, number)
        if st != 200:
            ctx.failed.append(number)
            ctx.failed_detail.append((f"{repo}#{number}", f"get-issue-{st}"))
            return
        try:
            new_body = bookkeep.splice_status_block(
                (cur or {}).get("body") or "",
                pb.get("row_ids") or [], pb.get("used"),
                rows=pb.get("rows"))
        except bookkeep.AmbiguousStatusBlock:
            # B1：重读后首部形似块认不准——出声失败待人工，
            # 不盲插双块。
            ctx.failed.append(number)
            ctx.failed_detail.append((f"{repo}#{number}", "ambiguous-status-block"))
            return
        if new_body is None:
            ctx.patch_skipped.append(number)
            return
        st, _d = patcher(repo, number, {"body": new_body})
        if st in (200, 201):
            ctx.patched.append(number)
        else:
            ctx.failed.append(number)
            ctx.failed_detail.append((f"{repo}#{number}", st))
        return

    def _apply_close_comment(self, a, ctx):
        # M1 真投递：PATCH 关单 + POST 回执评论（评论带幂等标记，
        # 发前先查同 key 已发则跳过）。失败进 failed 出声，
        # 不许再像旧版那样无载荷静默跳过。
        if not a.get("writes"):
            return
        if a.get("_dw_requires") in ctx.dw_failed:
            # 双写行头失败：帖头不发，不留半截，响亮 failed
            ctx.failed.append(int(a["comment"]["number"]))
            ctx.failed_detail.append(
                ("double-write", "row-failed-comment-skipped"))
            return
        ci, cm = a.get("close_issue"), a.get("comment")
        tgt = ci or cm
        repo = full_repo(tgt.get("repo") or self.repo)
        number = int(tgt["number"])
        ok = True
        if ci:
            patch = getattr(self.issues, "patch_issue", None)
            if patch is None:
                ctx.failed.append(number)
                ctx.failed_detail.append((f"{repo}#{number}", "no-patch-backend"))
                ok = False
            else:
                st, _d = patch(repo, number, {"state": "closed"})
                if st in (200, 201):
                    ctx.closed.append(number)
                else:
                    ctx.failed.append(number)
                    ctx.failed_detail.append((f"{repo}#{number}", st))
                    ok = False
        if ok and cm:
            lister = getattr(self.issues, "list_comments", None)
            poster = getattr(self.issues, "post_comment", None)
            if lister is None or poster is None:
                ctx.failed.append(number)
                ctx.failed_detail.append((f"{repo}#{number}", "no-comment-backend"))
            else:
                st, existing = lister(repo, number)
                if st != 200:
                    # 查不到已发评论就不发：宁可失败出声重试，
                    # 不冒重复评论的风险（幂等优先）。
                    ctx.failed.append(number)
                    ctx.failed_detail.append((f"{repo}#{number}", f"list-comments-{st}"))
                elif cm.get("key") and has_clerk_marker(existing, cm["key"]):
                    ctx.comment_skipped.append(cm["key"])
                else:
                    body = (with_clerk_marker(cm.get("body"), cm["key"])
                            if cm.get("key") else (cm.get("body") or ""))
                    st, _d = poster(repo, number, body)
                    if st in (200, 201):
                        ctx.commented.append(number)
                    else:
                        ctx.failed.append(number)
                        ctx.failed_detail.append((f"{repo}#{number}", st))
        return

    def _apply_delete_file(self, a, ctx):
        # transfer 过期清理（ops#87）：Contents API DELETE 带 sha
        # （载荷 sha 优先，缺时用快照 shas 补）；影子模式只记账。
        # 熔断已删：不设上限，失败逐项进 failed 出声。
        path = a["delete_file"]["path"]
        if self.simulate_file_deletes:
            ctx.deleted.append(path)
            return
        if getattr(self.store.backend, "delete_contents",
                   None) is None:
            ctx.failed.append(path)
            ctx.failed_detail.append((path, "no-delete-backend"))
            return
        sha = a["delete_file"].get("sha") or ctx.shas.get(path)
        name = path.rsplit("/", 1)[-1]
        _ok, st, _detail = self.store.attempt_write(
            store.Write(path, None, sha, branch="main"),
            f"{COMMIT_PREFIX} transfer-expired {name}")
        if st in (200, 201):
            ctx.deleted.append(path)
        elif st == 404:
            ctx.deleted.append(path)  # 已不在：幂等视为已清
        else:
            ctx.failed.append(path)
            ctx.failed_detail.append((path, st))
        return

    def _apply_done(self, a, ctx):
        row = ctx.by_id.get(a["done"])
        if row is None:
            ctx.failed.append(a["done"])
            return

        base_state, base_meta = ctx.base_by_id.get(
            row["id"], (row["state"], row.get("meta")))

        def _mark_done(r, _a=a, _bs=base_state, _bm=base_meta):
            # update.set 的非 meta 字段同批落（如 lease
            # 清理）；meta 走 _done_meta 合并＋销行理由
            # 单点留痕（板行 2671）。冲突重读行已被并发置
            # done（快照未 done）时保留其 lease/holder 与
            # 销账事实，只合并 meta 增量（板行 3335）。
            already = r["state"] == "done" and _bs != "done"
            for k, v in ((_a.get("update") or {})
                         .get("set") or {}).items():
                if k in ("meta", "state"):
                    continue
                if already and k in ("lease_until", "holder",
                                     "owner", "gen"):
                    continue
                r[k] = v
            r["state"] = "done"
            r["meta"] = _done_meta(r.get("meta"), _a, ctx.now,
                                   base_meta=_bm,
                                   preserve_done=already)
            r["updated"] = ctx.now

        sha = ctx.shas.get(f"{self.board_dir_name}/{row['id']}.tsv")
        status, final = self._write_existing(
            row, _mark_done, sha,
            f"{COMMIT_PREFIX} done #{row['id']}")
        if final is not None:
            row.clear()
            row.update(final)
            ctx.written.append(row["id"])
        else:
            ctx.failed.append(row["id"])
            ctx.failed_detail.append((row["id"], status))
        return

    def _apply_archive(self, a, ctx):
        if ctx.batch_write is not None:
            if ctx.archive_batch_done:
                return  # 已随整批处理，不逐行重复落盘
            ctx.archive_batch_done = True
            batch_rows, seen_ids = [], set()
            for rid in ctx.archive_ids:
                if rid in seen_ids:
                    return
                seen_ids.add(rid)
                r = ctx.by_id.get(rid)
                if r is None or r["state"] != "done":
                    ctx.failed.append(rid)
                else:
                    batch_rows.append(r)
            if batch_rows:
                ok_ids, batch_failed = self._archive_batch(
                    batch_rows, ctx.shas)
                ok_set = set(ok_ids)
                for r in batch_rows:
                    if r["id"] in ok_set:
                        ctx.rows.remove(r)
                        del ctx.by_id[r["id"]]
                        self.archived_ids.add(r["id"])
                        ctx.written.append(r["id"])
                        ctx.archived.append(r["id"])
                for rid, st in batch_failed:
                    if rid not in ok_set:
                        ctx.failed.append(rid)
                    ctx.failed_detail.append((rid, st))
            return
        row = ctx.by_id.get(a["archive"])
        if row is None or row["state"] != "done":
            ctx.failed.append(a["archive"])
            return
        ok, fail_st = self._archive_one(row, ctx.shas)
        if ok and fail_st is not None:
            ctx.failed_detail.append((row["id"], fail_st))
        if ok:
            ctx.rows.remove(row)
            del ctx.by_id[row["id"]]
            self.archived_ids.add(row["id"])
            ctx.written.append(row["id"])
            ctx.archived.append(row["id"])
        else:
            ctx.failed.append(row["id"])
            if fail_st is not None:
                ctx.failed_detail.append((row["id"], fail_st))
        return

    def _apply_new_row(self, a, ctx):
        new = dict(a["row"])
        src = new.get("src")
        if src:
            dup = next((r for r in ctx.rows
                        if r["state"] != "done"
                        and r.get("src") == src
                        and r.get("kind") == new.get("kind")), None)
            if dup is not None:
                ctx.skipped_dup.append(src)
                return
        # 一审行落盘去重（板行 2299）：计划快照之后手工行
        # 已先落板时，文员自动一审行不落第二张（src 不同、
        # 上面的 (kind, src) 去重挡不住手工行）。判据正本
        # teamlib.live_first_review_rows，与 team add 写时
        # 拒重、文员对账事后销重同口径。
        if teamlib.is_first_review_row(new):
            dup = teamlib.live_first_review_rows(
                ctx.rows, new.get("ref") or "")
            if dup:
                ctx.skipped_dup.append(
                    src or f"review:{new.get('ref')}")
                return
        # 义务幂等键落盘去重（ops#592）：src 不同但同一义务
        # （owner＋kind＋归一 ref＋标题摘要，teamlib 单点）
        # 已有未 done 行不落第二张——手工行与文员行、大小写/
        # 全称短名变体同键。落盘即 done 的落痕行不参与。
        ob_key = ""
        if new.get("state") != "done":
            # 载荷自带 meta.idem 为显式区分键：只按精确键
            # 去重并落显式标记，不被现算自动键绕过/误命中
            # （ops#592 首审返工）；无自带键才现算自动键。
            _pre = teamlib.parse_meta(new.get("meta") or "")
            ob_key = _pre.get("idem") or teamlib.obligation_key(
                new.get("owner") or "", new.get("ref") or "",
                new.get("title") or "", new.get("kind") or "")
            if ob_key and teamlib.same_obligation_rows(
                    ctx.rows, ob_key):
                ctx.skipped_dup.append(src or f"idem:{ob_key}")
                return
        if not teamlib.valid_owner(new.get("owner", "")):
            # owner 写入边界兜底闸：不在成员集合拒写，
            # 明细带 src 与非法 owner 供定位。
            ctx.failed.append(new.get("id"))
            ctx.failed_detail.append(
                (src or new.get("title", "")[:40],
                 f"invalid-owner:{new.get('owner')!r}"))
            # 本层只收 actions＋板快照、不载戳（戳在孤儿分支），
            # 现算会误杀新人首行（owner 有戳无行时不在板推导集内），
            # 故此最后一道闸用 valid_owner 无上下文口径（形状
            # 准入，ops#193）；成员判定的正本在计划层
            # （derive_members 现算，见 clerk._members）。
            if a.get("_dw_id") is not None:
                ctx.dw_failed.add(a["_dw_id"])
            return
        # 自动行点名推进义务兜底（ops#509）：文员一切
        # 自动落行（needs_human 已带者幂等不重复、直构
        # row 载荷者在此补齐）；落盘即 done 的落痕行不带。
        if new.get("state") != "done":
            new["title"] = teamlib.with_advance_duty(
                new.get("title") or "")
            if ob_key:
                _m = teamlib.parse_meta(new.get("meta") or "")
                if _m.get("idem"):
                    _m.setdefault("idem_explicit", "1")
                _m.setdefault("idem", ob_key)
                new["meta"] = teamlib.fmt_meta(_m)
        # origin 机械带入（ops#591）：文员一切落行 ref
        # 明确即存 meta origin，单点 teamlib。
        teamlib.with_origin_meta(new)
        new["id"] = teamlib.next_row_id(ctx.rows, self.archived_ids)
        new.setdefault("state", "ready")
        new.setdefault("blocked_by", [])
        new.setdefault("lease_until", 0)
        new.setdefault("gen", 1)
        new["updated"] = ctx.now
        ok, status = self._put_new_row(new, a.get("draft"))
        if ok:
            ctx.rows.append(new)
            ctx.by_id[new["id"]] = new
            ctx.written.append(new["id"])
        else:
            # 报真实尝试过的 id＋状态码明细。
            real_id = new["id"]
            ctx.failed.append(real_id)
            ctx.failed_detail.append((real_id, status))
            if a.get("_dw_id") is not None:
                ctx.dw_failed.add(a["_dw_id"])

    def _apply_update(self, a, ctx):
        upd = a["update"]
        row = ctx.by_id.get(upd["id"])
        if row is None:
            ctx.failed.append(upd["id"])
            return
        upd_set = dict(upd.get("set") or {})
        base_state, base_meta = ctx.base_by_id.get(
            row["id"], (row["state"], row.get("meta")))

        def _apply_upd(r, _set=upd_set, _draft=a.get("draft"),
                       _bs=base_state, _bm=base_meta,
                       _expect=upd.get("expect") or {},
                       _keep_updated=bool(upd.get("keep_updated"))):
            # fencing（ops#655）：规划快照的 gen/owner/state 与
            # 落盘时现行行不符＝并发已换手/终结，整动作跳过，
            # 不许绝对值 set 覆盖新一手（回收改派/送池同理）。
            for _k, _v in _expect.items():
                if r.get(_k) != _v:
                    raise _ExpectMismatch(
                        f"#{r['id']} {_k} expect={_v} 现行={r.get(_k)}")
            # 元数据更新不得复活已 done 行（板行 3335，整类
            # 同窗写）：现行行已 done 而规划快照未 done
            # （并发 done 先落，或同批前一动作刚置 done）
            # 时，只合并 meta 增量，state/lease_until/
            # holder/owner/gen（租约代次同属生命周期字段）
            # 保留现行终态值；meta 一律三方增量合并，不整串
            # 覆盖并发键（同键双改时本轮增量胜、last-writer，
            # 计轮靠 rounds_src 下轮重计自愈）。快照本就
            # done 的行（如计轮载体）不受此限，照常更新。
            # 防整行覆盖靠 CAS 配对（snapshot_shas）保证
            # 并发改动必撞 409、重读后进到这里。
            resurrect_guard = (r["state"] == "done"
                               and _bs != "done")
            for k, v in _set.items():
                if k == "meta":
                    continue
                if resurrect_guard and k in (
                        "state", "lease_until", "holder",
                        "owner", "gen"):
                    continue
                r[k] = v
            if "meta" in _set:
                r["meta"] = _merge_meta_delta(
                    _bm, _set["meta"], r.get("meta"))
            if _draft:
                r["meta"] = _note_meta(r.get("meta"), _draft)
            if not _keep_updated:
                r["updated"] = ctx.now

        sha = ctx.shas.get(f"{self.board_dir_name}/{row['id']}.tsv")
        try:
            status, final = self._write_existing(
                row, _apply_upd, sha,
                f"{COMMIT_PREFIX} update #{row['id']}")
        except _ExpectMismatch as e:
            ctx.skipped_dup.append(f"expect-mismatch:{e}")
            return
        if final is not None:
            row.clear()
            row.update(final)
            ctx.written.append(row["id"])
        else:
            ctx.failed.append(row["id"])
            ctx.failed_detail.append((row["id"], status))

    def _apply_payload(self, a, ctx):
        payload = a.get("row") or a.get("update")
        if not payload or not a.get("writes"):
            if a.get("kind") == "needs-human":
                # needs-human 必须带 row 真投递（ops#94）：无载荷
                # 即假执行回归，进 failed 出声，不许静默跳过。
                ctx.failed.append(a.get("text", "needs-human")[:60])
                ctx.failed_detail.append(
                    ("needs-human", "no-row-payload"))
            return  # noop 无载荷本就不落盘
        if a.get("row"):
            self._apply_new_row(a, ctx)
        else:
            self._apply_update(a, ctx)

    def apply(self, actions, rows, shas, now):
        """执行 plan 动作里带结构化载荷的部分（row=新建行，update=改行）。

        rows/shas 为快照（不就地改调用方的 list：内部复制）。
        返回 {"written": [行 id], "skipped_dup": [src],
              "failed": [行 id], "failed_detail": [(标识, 状态/原因)],
              "rows": 执行后行表, "closed": [已关单号],
              "commented": [已发评论单号],
              "comment_skipped": [幂等跳过的评论 key],
              "patched": [已维护状态块单号],
              "patch_skipped": [幂等跳过的状态块 key]}。
        不设写入上限（2026-12-11 删熔断）：计划有几项执行几项，
        失败逐项进 failed 出声，不静默丢弃。"""
        if self.board_branch not in ("main", "board"):
            raise store.WriteError(None, "board-write-branch-unknown", self.board_branch)
        rows = [dict(r) for r in rows]
        by_id = {r["id"]: r for r in rows}
        # 规划快照 base（板行 3335 自审必改）：全部动作都对同一
        # 快照规划，守卫与 meta 增量的 base 必须固定取快照值，
        # 不能取执行时已被同批前一动作改写的 by_id 行——否则同轮
        # 先 close 置 done、后租约回收 update 时 base 已是 done、
        # 守卫失效，done 被同批动作复活；rounds 先落、lease 后写
        # 时 rounds 还会被当删键抹掉。
        base_by_id = {r["id"]: (r["state"], r.get("meta")) for r in rows}
        written, skipped_dup, failed, failed_detail = [], [], [], []
        closed, commented, comment_skipped = [], [], []
        patched, patch_skipped = [], []
        # 评论＋落行双写（ops#592 §3-D④）：同动作带 comment＋row
        # 展开为「先落行、后发帖」两步同批执行（EXP-0013 标记同批、
        # 批外幂等）：行落盘失败则帖不发（不留半截）并响亮 failed；
        # 行已存在（skipped_dup）或落盘成功才发帖，帖带幂等标记，
        # 帖失败下轮重跑同一动作行去重命中、只补帖，不双落不双发。
        # 形态不全（row 缺 owner/title、comment 缺 repo/number/body/key、
        # 或与 close_issue 混搭）整动作拒绝进 failed，不执行任一头。
        expanded = []
        for idx, a in enumerate(actions):
            if a.get("comment") and a.get("row"):
                row_p, cm_p = a["row"], a["comment"]
                if (a.get("close_issue")
                        or not row_p.get("owner")
                        or not row_p.get("title")
                        or not cm_p.get("repo")
                        or not cm_p.get("number")
                        or not cm_p.get("body")
                        or not cm_p.get("key")):
                    expanded.append({
                        "kind": "double-write-invalid", "writes": 1,
                        "text": a.get("text") or "double-write"})
                    continue
                row_act = {k: v for k, v in a.items()
                           if k != "comment"}
                row_act["_dw_id"] = idx
                cm_act = {"kind": a.get("kind") or "double-write",
                          "writes": a.get("writes", 1),
                          "text": a.get("text") or "",
                          "draft": None, "comment": cm_p,
                          "_dw_requires": idx}
                expanded.extend([row_act, cm_act])
            else:
                expanded.append(a)
        actions = expanded
        dw_failed = set()
        deleted = []
        archived = []
        # 归档批处理（板行 3268）：后端具备 batch_write 时，本轮
        # 全部 archive 动作在首个 archive 动作处整批一次落盘
        # （一次 tree/commit，提交信息列全行号供对账）；不具备时
        # 回退逐行路径（同 CAS 口径）。
        archive_ids = [a["archive"] for a in actions
                       if a.get("archive") and a.get("writes")]
        batch_write = getattr(self.store.backend, "batch_write", None)
        # 熔断已删（2026-12-11，main）：计轮动作组（B2 group 标记）
        # 整组全数执行、不拆散丢弃，失败逐项进 failed 出声；
        # transfer 删除（ops#87）同口径，不设写入上限、不做熔断记账。
        ctx = _ApplyCtx(
            rows=rows, by_id=by_id, base_by_id=base_by_id,
            written=written, skipped_dup=skipped_dup, failed=failed,
            failed_detail=failed_detail, closed=closed,
            commented=commented, comment_skipped=comment_skipped,
            patched=patched, patch_skipped=patch_skipped,
            deleted=deleted, archived=archived, dw_failed=dw_failed,
            shas=shas, now=now, archive_ids=archive_ids,
            batch_write=batch_write, archive_batch_done=False)

        for a in actions:
            if a.get("kind") == "double-write-invalid":
                failed.append(a.get("text", "double-write")[:60])
                failed_detail.append(
                    ("double-write", "invalid-shape-row-or-comment"))
                continue
            if a.get("patch_body"):
                self._apply_patch_body(a, ctx)
            elif a.get("close_issue") or a.get("comment"):
                self._apply_close_comment(a, ctx)
            elif a.get("delete_file") and a.get("writes"):
                self._apply_delete_file(a, ctx)
            elif a.get("done") and a.get("writes"):
                self._apply_done(a, ctx)
            elif a.get("archive") and a.get("writes"):
                self._apply_archive(a, ctx)
            else:
                self._apply_payload(a, ctx)
        return {"written": written, "skipped_dup": skipped_dup,
                "failed": failed,
                "failed_detail": failed_detail, "rows": rows,
                "closed": closed, "commented": commented,
                "comment_skipped": comment_skipped,
                "patched": patched, "patch_skipped": patch_skipped,
                "deleted": deleted, "archived": archived}


