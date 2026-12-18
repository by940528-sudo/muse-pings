#!/usr/bin/env python3
"""iolive — 文员 live 写路径（ops #27 外部评审 P0-6）。

为什么存在：旧版 clerk 没有任何写板代码，emit() 的「每小时 20 项熔断」
只统计单次运行（Actions 每次都是新进程，等于没有护栏）；去重靠
--dedup-file 且 seen 在校验前就 add，失败事件会被去重吞掉。

本模块是现行执行器（只执行计划动作的写入与幂等/CAS 处置，
动作判据在 clerk_predicates、文本解析在 facts，ops#612 R4）：workflow 自动事件默认 live（CLERK_LIVE_ENABLE=1）
与 shadow 都经 clerk.py 调用本模块（shadow 落 board-shadow/）。

- 写板复用 team_transport 的 CAS（PUT 携带快照 blob sha，冲突不覆盖）；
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
写走 transport.put_contents(REPO, board/<id>.tsv, dump_row, msg, sha)。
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
import inspect
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import teamlib  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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
                  ("written", "closed", "commented", "comment_skipped",
                   "patched", "deleted"))
    if done_ok == 0:
        return 1
    auth = sum(1 for _key, st in (result.get("failed_detail") or [])
               if st in AUTH_FAIL_STATUSES)
    return 1 if auth >= 2 else 0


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
        out[f"{prefix}/{name}"] = hashlib.sha1(
            b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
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


def _done_meta(existing_meta, action, now, base_meta=None,
               preserve_done=False):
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
            meta = teamlib.parse_meta(_merge_meta_delta(
                base_meta, upd["meta"], existing_meta))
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


class BoardWriter:
    """CAS 写板执行器。transport 须有 put_contents(repo, path, content,
    message, sha) -> (status, data)（team_transport 同形）。"""

    def __init__(self, transport, repo=REPO, board_dir_name="board",
                 archive_dir_name="board-archive"):
        self.transport = transport
        self.repo = repo
        self.board_dir_name = board_dir_name
        self.archive_dir_name = archive_dir_name
        self.archived_ids = set()  # 调用方填：归档 id 集合，新 id 不复用
        self.simulate_file_deletes = False  # 影子模式置 True：delete_file 只记账不真删

    def _put_row(self, row, expect_sha, message):
        """返回 HTTP 状态码（调用方据此区分撞 id 与其他失败）。"""
        status, _data = self.transport.put_contents(
            self.repo, f"{self.board_dir_name}/{row['id']}.tsv",
            teamlib.dump_row(row), message, expect_sha)
        return status

    def _read_current(self, path):
        """重读仓内当前行文件 -> (row, sha)；传输无 get_contents、
        读失败或内容解析不出恰一行时返回 (None, None)，调用方
        据此放弃重试（不拿旧 sha 硬写、不无 sha 覆盖）。"""
        getter = getattr(self.transport, "get_contents", None)
        if getter is None:
            return None, None
        try:
            status, text, sha = getter(self.repo, path)
        except Exception:
            return None, None
        if status != 200 or not text:
            return None, None
        parsed = teamlib.parse_board(text)
        if len(parsed) != 1:
            return None, None
        return parsed[0], sha

    def _write_existing(self, row, mutate, expect_sha, message):
        """写已存在行（done／update 共用）：先按快照行＋mutate 改动
        落写；撞 409（快照后该行被并发提交改过）时重读当前行、把
        mutate 重放上去、用新 sha 只重试一次——不覆盖并发改动、
        不重试非冲突错误。返回 (status, final)：成功时 final 为
        实际落盘的行 dict，失败时为 None、status 为末次状态码。"""
        cand = dict(row)
        mutate(cand)
        status = self._put_row(cand, expect_sha, message)
        if status in (200, 201):
            return status, cand
        if status != CONFLICT_STATUS:
            return status, None
        fresh, fresh_sha = self._read_current(
            f"{self.board_dir_name}/{row['id']}.tsv")
        if fresh is None or fresh.get("id") != row["id"] or not fresh_sha:
            return status, None
        mutate(fresh)
        status = self._put_row(fresh, fresh_sha, message)
        if status in (200, 201):
            return status, fresh
        return status, None

    def _call_batch_archive(self, batch_archive, entries, msg, expect):
        """调传输 batch_archive 并传 expect_shas（板行 3354）。传输
        不支持 expect_shas 形参时回 (409, 原因) 零写入——核不了
        snapshot sha 的整批覆盖不许落盘（fail-closed），不降级成
        旧的无条件覆盖。"""
        try:
            params = inspect.signature(batch_archive).parameters
        except (TypeError, ValueError):
            params = {}
        if "expect_shas" not in params and not any(
                v.kind == inspect.Parameter.VAR_KEYWORD
                for v in params.values()):
            return CONFLICT_STATUS, "batch-archive-no-expect-sha"
        return batch_archive(self.repo, entries, msg, expect_shas=expect)

    def _archive_batch(self, batch_archive, batch_rows, shas):
        """整批归档（板行 3354）：entries 以快照行内容＋snapshot
        sha 核对落盘；撞 409（快照后有行被并发改过）时逐行重读
        现行行，仍 done 的以新内容＋新 sha 只重试一次（并发
        rounds 等 meta 更新随副本保留、不被 stale 快照吞掉），
        已非 done／读不到的行不归档、进 failed 出声。无 snapshot
        sha 的行不进批。返回 (成功行 id 列表, [(行 id, 状态/原因)])。"""
        pending, failed_detail = [], []
        for r in batch_rows:
            sha = shas.get(f"{self.board_dir_name}/{r['id']}.tsv")
            if not sha:
                failed_detail.append((r["id"], "archive-no-snapshot-sha"))
            else:
                pending.append((r, sha))
        for attempt in range(2):
            if not pending:
                break
            entries, expect = [], {}
            for r, sha in pending:
                entries.append((f"{self.archive_dir_name}/{r['id']}.tsv",
                                teamlib.dump_row(r)))
                board_path = f"{self.board_dir_name}/{r['id']}.tsv"
                entries.append((board_path, None))
                expect[board_path] = sha
            ids = [r["id"] for r, _sha in pending]
            msg = (f"{COMMIT_PREFIX} archive batch {len(ids)} rows\n\n"
                   + " ".join(f"#{i}" for i in ids))
            st, _data = self._call_batch_archive(
                batch_archive, entries, msg, expect)
            if st in (200, 201):
                return ids, failed_detail
            if st != CONFLICT_STATUS or attempt == 1:
                failed_detail.extend((i, st) for i in ids)
                return [], failed_detail
            # 409：重读合并后只重试一次。重读行仍 done 才以新内容
            # 归档；状态已变（被重开等）或读不到的不动原件。
            retry = []
            for r, _sha in pending:
                fresh, fresh_sha = self._read_current(
                    f"{self.board_dir_name}/{r['id']}.tsv")
                if (fresh is None or fresh.get("id") != r["id"]
                        or not fresh_sha):
                    failed_detail.append((r["id"], "archive-reread-failed"))
                elif fresh.get("state") != "done":
                    failed_detail.append(
                        (r["id"], "archive-no-longer-done"))
                else:
                    retry.append((fresh, fresh_sha))
            pending = retry
        return [], failed_detail

    def _archive_one(self, row, shas):
        """逐行归档回退（无 batch_archive 的传输，板行 3354 同
        口径）：先写归档副本再删原件；删原件 CAS（snapshot sha）
        撞 409 时重读现行行，仍 done 才以新内容重写副本（副本已
        存在则带其 sha 覆盖 stale 副本）后以新 sha 删，只重试
        一次——不拿新 sha 直接删、吞并发更新。无 snapshot sha
        不归档。返回 (成功 bool, 失败状态/原因或 None)。"""
        board_path = f"{self.board_dir_name}/{row['id']}.tsv"
        archive_path = f"{self.archive_dir_name}/{row['id']}.tsv"
        cur, cur_sha = row, shas.get(board_path)
        if not cur_sha:
            return False, "archive-no-snapshot-sha"
        dele = getattr(self.transport, "delete_contents", None)
        if dele is None:
            return False, "no-delete-transport"
        msg = f"{COMMIT_PREFIX} archive #{row['id']}"
        archive_sha = None
        for attempt in range(2):
            content = teamlib.dump_row(cur)
            st, _ = self.transport.put_contents(
                self.repo, archive_path, content, msg, archive_sha)
            if st == 422 and archive_sha is None:
                # 归档副本已存在：读回核对，内容不同（stale 副本）
                # 带其 sha 覆盖，相同则幂等继续删原件。
                _old, archive_sha = self._read_current(archive_path)
                if not archive_sha:
                    return False, st
                if teamlib.dump_row(_old) != content:
                    st, _ = self.transport.put_contents(
                        self.repo, archive_path, content, msg, archive_sha)
                    if st not in (200, 201):
                        return False, st
            elif st not in (200, 201):
                return False, st
            st2, _ = dele(self.repo, board_path, msg, cur_sha)
            if st2 in (200, 201):
                return True, None
            if st2 != CONFLICT_STATUS or attempt == 1:
                return False, st2
            fresh, fresh_sha = self._read_current(board_path)
            if fresh is None or fresh.get("id") != row["id"] \
                    or not fresh_sha:
                return False, "archive-reread-failed"
            if fresh.get("state") != "done":
                return False, "archive-no-longer-done"
            cur, cur_sha = fresh, fresh_sha
            # 下一轮重写副本须带副本现行 sha（首轮新建的副本 sha
            # 本层拿不到，读回取；读不到则下一轮 put 无 sha 撞
            # 422 后再读回覆盖，仍不吞更新）。
            _old, archive_sha = self._read_current(archive_path)
        return False, CONFLICT_STATUS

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
        # 归档批处理（板行 3268）：传输具备 batch_archive 时，本轮
        # 全部 archive 动作在首个 archive 动作处整批一次落盘
        # （一次 tree/commit，提交信息列全行号供对账）；不具备时
        # 回退旧逐行路径（单测假传输/影子外旧调用方同形兼容）。
        archive_ids = [a["archive"] for a in actions
                       if a.get("archive") and a.get("writes")]
        batch_archive = getattr(self.transport, "batch_archive", None)
        archive_batch_done = False
        # 熔断已删（2026-12-11，main）：计轮动作组（B2 group 标记）
        # 整组全数执行、不拆散丢弃，失败逐项进 failed 出声；
        # transfer 删除（ops#87）同口径，不设写入上限、不做熔断记账。
        for a in actions:
            if a.get("kind") == "double-write-invalid":
                failed.append(a.get("text", "double-write")[:60])
                failed_detail.append(
                    ("double-write", "invalid-shape-row-or-comment"))
                continue
            if a.get("patch_body"):
                # M11 状态块维护：PATCH 前重读正文再拼（快照正文可能
                # 已被人工改过，整帖替换不许覆盖人工叙事/新改动）；
                # 重拼后已一致则跳过（幂等）。读不到正文宁可失败
                # 出声重试，不盲写。残余窗口（S6）：GET 与 PATCH 之间
                # 无条件写（Issues API 无 If-Match），人工恰在此窗口
                # 改帖仍可能被覆盖——窗口已缩到单次往返，彻底消除
                # 需 API 条件写支持，现阶段接受并在此标明。
                if not a.get("writes"):
                    continue
                pb = a["patch_body"]
                repo = full_repo(pb.get("repo") or self.repo)
                number = int(pb["number"])
                getter = getattr(self.transport, "get_issue", None)
                patcher = getattr(self.transport, "patch_issue", None)
                if getter is None or patcher is None:
                    failed.append(number)
                    failed_detail.append((f"{repo}#{number}",
                                          "no-patch-body-transport"))
                    continue
                st, cur = getter(repo, number)
                if st != 200:
                    failed.append(number)
                    failed_detail.append((f"{repo}#{number}",
                                          f"get-issue-{st}"))
                    continue
                try:
                    new_body = bookkeep.splice_status_block(
                        (cur or {}).get("body") or "",
                        pb.get("row_ids") or [], pb.get("used"),
                        rows=pb.get("rows"))
                except bookkeep.AmbiguousStatusBlock:
                    # B1：重读后首部形似块认不准——出声失败待人工，
                    # 不盲插双块。
                    failed.append(number)
                    failed_detail.append((f"{repo}#{number}",
                                          "ambiguous-status-block"))
                    continue
                if new_body is None:
                    patch_skipped.append(number)
                    continue
                st, _d = patcher(repo, number, {"body": new_body})
                if st in (200, 201):
                    patched.append(number)
                else:
                    failed.append(number)
                    failed_detail.append((f"{repo}#{number}", st))
                continue
            if a.get("close_issue") or a.get("comment"):
                # M1 真投递：PATCH 关单 + POST 回执评论（评论带幂等标记，
                # 发前先查同 key 已发则跳过）。失败进 failed 出声，
                # 不许再像旧版那样无载荷静默跳过。
                if not a.get("writes"):
                    continue
                if a.get("_dw_requires") in dw_failed:
                    # 双写行头失败：帖头不发，不留半截，响亮 failed
                    failed.append(int(a["comment"]["number"]))
                    failed_detail.append(
                        ("double-write", "row-failed-comment-skipped"))
                    continue
                ci, cm = a.get("close_issue"), a.get("comment")
                tgt = ci or cm
                repo = full_repo(tgt.get("repo") or self.repo)
                number = int(tgt["number"])
                ok = True
                if ci:
                    patch = getattr(self.transport, "patch_issue", None)
                    if patch is None:
                        failed.append(number)
                        failed_detail.append((f"{repo}#{number}", "no-patch-transport"))
                        ok = False
                    else:
                        st, _d = patch(repo, number, {"state": "closed"})
                        if st in (200, 201):
                            closed.append(number)
                        else:
                            failed.append(number)
                            failed_detail.append((f"{repo}#{number}", st))
                            ok = False
                if ok and cm:
                    lister = getattr(self.transport, "list_comments", None)
                    poster = getattr(self.transport, "post_comment", None)
                    if lister is None or poster is None:
                        failed.append(number)
                        failed_detail.append((f"{repo}#{number}", "no-comment-transport"))
                    else:
                        st, existing = lister(repo, number)
                        if st != 200:
                            # 查不到已发评论就不发：宁可失败出声重试，
                            # 不冒重复评论的风险（幂等优先）。
                            failed.append(number)
                            failed_detail.append((f"{repo}#{number}", f"list-comments-{st}"))
                        elif cm.get("key") and has_clerk_marker(existing, cm["key"]):
                            comment_skipped.append(cm["key"])
                        else:
                            body = (with_clerk_marker(cm.get("body"), cm["key"])
                                    if cm.get("key") else (cm.get("body") or ""))
                            st, _d = poster(repo, number, body)
                            if st in (200, 201):
                                commented.append(number)
                            else:
                                failed.append(number)
                                failed_detail.append((f"{repo}#{number}", st))
                continue
            if a.get("delete_file") and a.get("writes"):
                # transfer 过期清理（ops#87）：Contents API DELETE 带 sha
                # （载荷 sha 优先，缺时用快照 shas 补）；影子模式只记账。
                # 熔断已删：不设上限，失败逐项进 failed 出声。
                path = a["delete_file"]["path"]
                if self.simulate_file_deletes:
                    deleted.append(path)
                    continue
                dele = getattr(self.transport, "delete_contents", None)
                if dele is None:
                    failed.append(path)
                    failed_detail.append((path, "no-delete-transport"))
                    continue
                sha = a["delete_file"].get("sha") or shas.get(path)
                name = path.rsplit("/", 1)[-1]
                st, _ = dele(self.repo, path,
                             f"{COMMIT_PREFIX} transfer-expired {name}", sha)
                if st in (200, 201):
                    deleted.append(path)
                elif st == 404:
                    deleted.append(path)  # 已不在：幂等视为已清
                else:
                    failed.append(path)
                    failed_detail.append((path, st))
                continue
            if a.get("done") and a.get("writes"):
                row = by_id.get(a["done"])
                if row is None:
                    failed.append(a["done"])
                    continue

                base_state, base_meta = base_by_id.get(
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
                    r["meta"] = _done_meta(r.get("meta"), _a, now,
                                           base_meta=_bm,
                                           preserve_done=already)
                    r["updated"] = now

                sha = shas.get(f"{self.board_dir_name}/{row['id']}.tsv")
                status, final = self._write_existing(
                    row, _mark_done, sha,
                    f"{COMMIT_PREFIX} done #{row['id']}")
                if final is not None:
                    row.clear()
                    row.update(final)
                    written.append(row["id"])
                else:
                    failed.append(row["id"])
                    failed_detail.append((row["id"], status))
                continue
            if a.get("archive") and a.get("writes"):
                if batch_archive is not None:
                    if archive_batch_done:
                        continue  # 已随整批处理，不逐行重复落盘
                    archive_batch_done = True
                    batch_rows, seen_ids = [], set()
                    for rid in archive_ids:
                        if rid in seen_ids:
                            continue
                        seen_ids.add(rid)
                        r = by_id.get(rid)
                        if r is None or r["state"] != "done":
                            failed.append(rid)
                        else:
                            batch_rows.append(r)
                    if batch_rows:
                        ok_ids, batch_failed = self._archive_batch(
                            batch_archive, batch_rows, shas)
                        ok_set = set(ok_ids)
                        for r in batch_rows:
                            if r["id"] in ok_set:
                                rows.remove(r)
                                del by_id[r["id"]]
                                self.archived_ids.add(r["id"])
                                written.append(r["id"])
                                archived.append(r["id"])
                        for rid, st in batch_failed:
                            failed.append(rid)
                            failed_detail.append((rid, st))
                    continue
                row = by_id.get(a["archive"])
                if row is None or row["state"] != "done":
                    failed.append(a["archive"])
                    continue
                ok, fail_st = self._archive_one(row, shas)
                if ok:
                    rows.remove(row)
                    del by_id[row["id"]]
                    self.archived_ids.add(row["id"])
                    written.append(row["id"])
                    archived.append(row["id"])
                else:
                    failed.append(row["id"])
                    if fail_st is not None:
                        failed_detail.append((row["id"], fail_st))
                continue
            payload = a.get("row") or a.get("update")
            if not payload or not a.get("writes"):
                if a.get("kind") == "needs-human":
                    # needs-human 必须带 row 真投递（ops#94）：无载荷
                    # 即假执行回归，进 failed 出声，不许静默跳过。
                    failed.append(a.get("text", "needs-human")[:60])
                    failed_detail.append(
                        ("needs-human", "no-row-payload"))
                continue  # noop 无载荷本就不落盘
            if a.get("row"):
                new = dict(a["row"])
                src = new.get("src")
                if src:
                    dup = next((r for r in rows
                                if r["state"] != "done"
                                and r.get("src") == src
                                and r.get("kind") == new.get("kind")), None)
                    if dup is not None:
                        skipped_dup.append(src)
                        continue
                # 一审行落盘去重（板行 2299）：计划快照之后手工行
                # 已先落板时，文员自动一审行不落第二张（src 不同、
                # 上面的 (kind, src) 去重挡不住手工行）。判据正本
                # teamlib.live_first_review_rows，与 team add 写时
                # 拒重、文员对账事后销重同口径。
                if teamlib.is_first_review_row(new):
                    dup = teamlib.live_first_review_rows(
                        rows, new.get("ref") or "")
                    if dup:
                        skipped_dup.append(
                            src or f"review:{new.get('ref')}")
                        continue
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
                            rows, ob_key):
                        skipped_dup.append(src or f"idem:{ob_key}")
                        continue
                if not teamlib.valid_owner(new.get("owner", "")):
                    # owner 写入边界兜底闸：不在成员集合拒写，
                    # 明细带 src 与非法 owner 供定位。
                    failed.append(new.get("id"))
                    failed_detail.append(
                        (src or new.get("title", "")[:40],
                         f"invalid-owner:{new.get('owner')!r}"))
                    # 本层只收 actions＋板快照、不载戳（戳在孤儿分支），
                    # 现算会误杀新人首行（owner 有戳无行时不在板推导集内），
                    # 故此最后一道闸用 valid_owner 无上下文口径（形状
                    # 准入，ops#193）；成员判定的正本在计划层
                    # （derive_members 现算，见 clerk._members）。
                    if a.get("_dw_id") is not None:
                        dw_failed.add(a["_dw_id"])
                    continue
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
                new["id"] = teamlib.next_row_id(rows, self.archived_ids)
                new.setdefault("state", "ready")
                new.setdefault("blocked_by", [])
                new.setdefault("lease_until", 0)
                new.setdefault("gen", 1)
                new["updated"] = now
                # 快照可能陈旧（base=dev 时 board 只到旧 id）：创建撞
                # 已存在 id（422）时顺延重试，不把整行丢成 failed
                # （板行 508）。只对 422 顺延——403/401/500 等换 id
                # 也不会好，盲目重试只放大限流/权限错误；上限 100
                # 覆盖实测陈旧差 30（dev max 481 vs main 511）。
                ok = False
                status = None
                for _attempt in range(100):
                    if a.get("draft"):
                        # draft 里的 {row_id} 以本次落盘实号填（撞 id
                        # 顺延时随实号变，不写计划阶段猜的号）。
                        new["meta"] = _note_meta(
                            new.get("meta"),
                            a["draft"].replace("{row_id}", str(new["id"])))
                        # draft 重建 meta 后再带 origin（ops#591
                        # 首审返工：防刚补的 origin 被覆盖丢弃）。
                        teamlib.with_origin_meta(new)
                    msg = (f"{COMMIT_PREFIX} add #{new['id']} "
                           f"({new.get('kind') or 'work'})")
                    status = self._put_row(new, None, msg)
                    if status in (200, 201):
                        ok = True
                        break
                    if status != 422:
                        break
                    new["id"] += 1
                if ok:
                    rows.append(new)
                    by_id[new["id"]] = new
                    written.append(new["id"])
                else:
                    # 报真实尝试过的 id（422 耗尽时为最后一个尝试 id，
                    # 循环已自增过头须回退一格）＋状态码明细。
                    real_id = new["id"] - 1 if status == 422 else new["id"]
                    failed.append(real_id)
                    failed_detail.append((real_id, status))
                    if a.get("_dw_id") is not None:
                        dw_failed.add(a["_dw_id"])
            else:  # update
                upd = a["update"]
                row = by_id.get(upd["id"])
                if row is None:
                    failed.append(upd["id"])
                    continue
                upd_set = dict(upd.get("set") or {})
                base_state, base_meta = base_by_id.get(
                    row["id"], (row["state"], row.get("meta")))

                def _apply_upd(r, _set=upd_set, _draft=a.get("draft"),
                               _bs=base_state, _bm=base_meta):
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
                    r["updated"] = now

                sha = shas.get(f"{self.board_dir_name}/{row['id']}.tsv")
                status, final = self._write_existing(
                    row, _apply_upd, sha,
                    f"{COMMIT_PREFIX} update #{row['id']}")
                if final is not None:
                    row.clear()
                    row.update(final)
                    written.append(row["id"])
                else:
                    failed.append(row["id"])
                    failed_detail.append((row["id"], status))
        return {"written": written, "skipped_dup": skipped_dup,
                "failed": failed,
                "failed_detail": failed_detail, "rows": rows,
                "closed": closed, "commented": commented,
                "comment_skipped": comment_skipped,
                "patched": patched, "patch_skipped": patch_skipped,
                "deleted": deleted, "archived": archived}


class LocalTransport:
    """本地文件传输（影子模式用）：put_contents 写到 root/<path>，
    sha 忽略（本地 checkout 即 CAS 基底，workflow 统一提交）。
    让 BoardWriter 的幂等/写入边界校验在影子模式原样生效，
    只是落点从 board/ 换成 board-shadow/（靠 BoardWriter 的
    board_dir_name 参数），真实板零写入。"""

    def __init__(self, root):
        self.root = root

    def put_contents(self, repo, path, content, message, sha=None):
        dest = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        data = content.encode("utf-8") if isinstance(content, str) else content
        with open(dest, "wb") as f:
            f.write(data)
        return 200, {}

    def delete_contents(self, repo, path, message, sha=None):
        dest = os.path.join(self.root, path)
        try:
            os.remove(dest)
        except FileNotFoundError:
            return 404, {}
        return 200, {}

    def batch_archive(self, repo, entries, message, expect_shas=None):
        """影子整批归档（板行 3268）：entries 同 live 口径
        [(path, content|None)]，本地逐文件落盘、workflow 统一
        提交，影子板与 live 归档结果同形。expect_shas（板行
        3354）：落盘前逐一核对本地文件 blob sha，任一不符回
        409 且零写入，与 live 基树核对同口径。"""
        for path, expect in (expect_shas or {}).items():
            dest = os.path.join(self.root, path)
            try:
                with open(dest, "rb") as f:
                    data = f.read()
            except FileNotFoundError:
                return CONFLICT_STATUS, {}
            actual = hashlib.sha1(
                b"blob " + str(len(data)).encode() + b"\0"
                + data).hexdigest()
            if actual != expect:
                return CONFLICT_STATUS, {}
        for path, content in entries:
            if content is None:
                self.delete_contents(repo, path, message)
            else:
                self.put_contents(repo, path, content, message)
        return 200, {}

    def get_contents(self, repo, path):
        """影子重读：本地文件即当前行，sha 由文件字节现算 blob
        sha（板行 3354：归档 409 重读合并要拿新 sha 重试，与
        live Contents GET 同形）。"""
        dest = os.path.join(self.root, path)
        try:
            with open(dest, "rb") as f:
                data = f.read()
        except FileNotFoundError:
            return 404, None, None
        sha = hashlib.sha1(
            b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        return 200, data.decode("utf-8"), sha

    # 影子 issue 侧：关单/评论只落
    # root/clerk-issues-shadow/<仓短名>/<号>.json（S1：全仓同号
    # 不共用影子文件），真实单据零写入；影子 diff 清单从这些
    # 文件读「将关哪张、将发哪条」。
    def _issue_path(self, repo, number):
        short = re.sub(r"[^A-Za-z0-9_.-]", "_",
                       str(repo or "").rsplit("/", 1)[-1] or "unknown")
        return os.path.join(self.root, "clerk-issues-shadow", short,
                            f"{number}.json")

    def _load_issue(self, repo, number):
        import json
        path = self._issue_path(repo, number)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        return {"repo": repo, "number": number, "state": "open",
                "comments": []}

    def _save_issue(self, repo, data):
        import json
        path = self._issue_path(repo, data["number"])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)

    def get_issue(self, repo, number):
        return 200, self._load_issue(repo, number)

    def patch_issue(self, repo, number, body):
        data = self._load_issue(repo, number)
        if (body or {}).get("state"):
            data["state"] = body["state"]
        if (body or {}).get("body") is not None:
            data["body"] = body["body"]
        self._save_issue(repo, data)
        return 200, data

    def list_comments(self, repo, number):
        return 200, self._load_issue(repo, number)["comments"]

    def post_comment(self, repo, number, body):
        data = self._load_issue(repo, number)
        data["comments"].append({"body": body})
        self._save_issue(repo, data)
        return 201, {}

