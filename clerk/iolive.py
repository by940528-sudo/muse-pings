#!/usr/bin/env python3
"""iolive — 文员 live 写路径（ops #27 外部评审 P0-6）。

为什么存在：旧版 clerk 没有任何写板代码，emit() 的「每小时 20 项熔断」
只统计单次运行（Actions 每次都是新进程，等于没有护栏）；去重靠
--dedup-file 且 seen 在校验前就 add，失败事件会被去重吞掉。

本模块是转正时才接线的执行器（当前干跑硬约束不变，clerk.py 的 --live
仍被拒绝，本模块不被 bai0 调用）：

- 写板复用 team_transport 的 CAS（PUT 携带快照 blob sha，冲突不覆盖）；
- 幂等靠板上判据：新建行带 src（来源评论 id／请求人），同 kind＋src 的
  未完行已存在就不再建——不靠 dedup 文件；
- 熔断改为统计最近 60 分钟提交信息以 [clerk] 开头的提交数（仓内事实，
  跨进程成立），与本轮计划数合计不超 MAX_WRITES_PER_HOUR；
- seen 在写成功后才记：apply() 只把真正落盘的动作回报给调用方，
  调用方据此记 seen；失败/被熔断丢弃的事件不进 seen，下轮可重试。
- 写冲突处置（B 方案）：已存在行按快照 sha 落写撞 409（快照后被
  并发提交改过）时，重读当前行、把本轮字段改动重放上去、用新 sha
  只重试一次；非冲突错误不重试。整轮退出分级见 grade_round()：
  个别行失败只警告退出 0，全灭/系统性错误才退出 1——失败行靠下一
  轮幂等重规划自愈，不许整轮判红放大成假事故，也不许静默吞。

行文件读写：读走调用方给的快照（rows＋shas，与 team read_state 同形），
写走 transport.put_contents(REPO, board/<id>.tsv, dump_row, msg, sha)。
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import teamlib  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bookkeep  # noqa: E402  M11 状态块拼接纯函数（与 planner 同一份）

REPO = "by940528-sudo/muse-pings"
MAX_WRITES_PER_HOUR = 20  # 与 clerk.emit 的计划上限同值，转正时以本处为准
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
                  ("written", "closed", "commented", "comment_skipped"))
    if done_ok == 0:
        return 1
    auth = sum(1 for _key, st in (result.get("failed_detail") or [])
               if st in AUTH_FAIL_STATUSES)
    return 1 if auth >= 2 else 0


# ---------- M1：issue 侧真动作（关单／评论）与评论幂等 ----------

def full_repo(repo):
    """仓名 -> owner/repo 全名：已带 / 原样；短名（muse-pings 等）补 owner；
    规范短名（pings/ops/trpg/btc/exp）走 teamlib.REPO_FULL。"""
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


def count_recent_clerk_commits(commits, now, window=3600):
    """commits 为 (epoch, subject) 可迭代对象；数 window 秒内
    subject 以 [clerk] 开头的提交（熔断的真实判据，纯函数可测）。"""
    return sum(1 for ts, subj in commits
               if now - window <= ts <= now
               and str(subj).startswith(COMMIT_PREFIX))


def recent_clerk_commits(clone_dir, now):
    """从本地 clone 的 git log 取最近提交的 (epoch, subject) 列表。
    取不到返回空列表（熔断退化为只看本轮计划数，不臆造）。"""
    import subprocess
    try:
        out = subprocess.run(
            ["git", "-C", clone_dir, "log", "-200", "--format=%ct%x09%s"],
            capture_output=True, text=True, timeout=30)
        res = []
        for line in out.stdout.splitlines():
            ts, _, subj = line.partition("\t")
            if ts.isdigit():
                res.append((int(ts), subj))
        return res
    except Exception:
        return []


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

    def apply(self, actions, rows, shas, now, recent_writes=0):
        """执行 plan 动作里带结构化载荷的部分（row=新建行，update=改行）。

        rows/shas 为快照（不就地改调用方的 list：内部复制）。
        返回 {"written": [行 id], "skipped_dup": [src], "dropped": n,
              "failed": [行 id], "rows": 执行后行表}。
        熔断：recent_writes（最近 60 分钟 [clerk] 提交数）＋本轮已写
        不超 MAX_WRITES_PER_HOUR，超额动作丢弃并计数（不算失败）。"""
        rows = [dict(r) for r in rows]
        by_id = {r["id"]: r for r in rows}
        written, skipped_dup, failed, failed_detail = [], [], [], []
        closed, commented, comment_skipped = [], [], []
        patched, patch_skipped = [], []
        dropped = 0
        used = recent_writes
        # B2 动作组熔断：同 group（计轮组）整体保留/整体丢弃并计
        # failed 待重试，不逐动作拆散（只剩计数落板、账被丢）。
        group_cost = {}
        for a in actions:
            if a.get("group") and a.get("writes"):
                group_cost[a["group"]] = \
                    group_cost.get(a["group"], 0) + a["writes"]
        dead_groups = set()
        for a in actions:
            if a.get("kind") == "circuit-dropped":
                # emit 层熔断丢弃标记：计 dropped+failed 出声待重试
                kinds = a.get("dropped_kinds") or []
                dropped += len(kinds)
                failed.append(a.get("dropped_group"))
                failed_detail.append((a.get("dropped_group"),
                                      "circuit-breaker-dropped"))
                continue
            gid = a.get("group")
            if gid and a.get("writes"):
                if gid not in dead_groups \
                        and used + group_cost[gid] > MAX_WRITES_PER_HOUR:
                    dead_groups.add(gid)
                    failed.append(gid)
                    failed_detail.append((gid, "circuit-breaker-dropped"))
                if gid in dead_groups:
                    dropped += 1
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
                if used + a["writes"] > MAX_WRITES_PER_HOUR:
                    dropped += 1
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
                        pb.get("row_ids") or [], pb.get("used"))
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
                    used += a["writes"]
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
                if used + a["writes"] > MAX_WRITES_PER_HOUR:
                    dropped += 1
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
                if number in closed or number in commented or cm and cm.get("key") in comment_skipped:
                    used += a["writes"]
                continue
            if a.get("done") and a.get("writes"):
                if used + a["writes"] > MAX_WRITES_PER_HOUR:
                    dropped += 1
                    continue
                row = by_id.get(a["done"])
                if row is None:
                    failed.append(a["done"])
                    continue

                def _mark_done(r, _draft=a.get("draft")):
                    r["state"] = "done"
                    if _draft:
                        r["meta"] = _note_meta(r.get("meta"), _draft)
                    r["updated"] = now

                sha = shas.get(f"{self.board_dir_name}/{row['id']}.tsv")
                status, final = self._write_existing(
                    row, _mark_done, sha,
                    f"{COMMIT_PREFIX} done #{row['id']}")
                if final is not None:
                    row.clear()
                    row.update(final)
                    written.append(row["id"])
                    used += a["writes"]
                else:
                    failed.append(row["id"])
                    failed_detail.append((row["id"], status))
                continue
            if a.get("archive") and a.get("writes"):
                if used + a["writes"] > MAX_WRITES_PER_HOUR:
                    dropped += 1
                    continue
                row = by_id.get(a["archive"])
                if row is None or row["state"] != "done":
                    failed.append(a["archive"])
                    continue
                # 先写归档副本再删原件，任一步失败下轮重试幂等。
                msg = f"{COMMIT_PREFIX} archive #{row['id']}"
                st, _ = self.transport.put_contents(
                    self.repo, f"{self.archive_dir_name}/{row['id']}.tsv",
                    teamlib.dump_row(row), msg, None)
                ok = st in (200, 201, 422)  # 422：归档副本已存在
                st2 = None
                if ok:
                    dele = getattr(self.transport, "delete_contents", None)
                    if dele is None:
                        ok = False
                    else:
                        path = f"{self.board_dir_name}/{row['id']}.tsv"
                        st2, _ = dele(self.repo, path, msg, shas.get(path))
                        if st2 == CONFLICT_STATUS:
                            # 删原件撞并发改动：重读新 sha 只重试一次
                            _cur, fresh_sha = self._read_current(path)
                            if fresh_sha:
                                st2, _ = dele(self.repo, path, msg, fresh_sha)
                        ok = st2 in (200, 201)
                if ok:
                    rows.remove(row)
                    del by_id[row["id"]]
                    self.archived_ids.add(row["id"])
                    written.append(row["id"])
                    used += a["writes"]
                else:
                    failed.append(row["id"])
                    if st2 is not None:
                        failed_detail.append((row["id"], st2))
                continue
            payload = a.get("row") or a.get("update")
            if not payload or not a.get("writes"):
                continue  # 无载荷动作（noop／needs-human）：本就不落盘
            if used + a["writes"] > MAX_WRITES_PER_HOUR:
                dropped += 1
                continue
            if a.get("row"):
                new = dict(a["row"])
                if a.get("draft"):
                    new["meta"] = _note_meta(new.get("meta"), a["draft"])
                src = new.get("src")
                if src:
                    dup = next((r for r in rows
                                if r["state"] != "done"
                                and r.get("src") == src
                                and r.get("kind") == new.get("kind")), None)
                    if dup is not None:
                        skipped_dup.append(src)
                        continue
                if not teamlib.valid_owner(new.get("owner", "")):
                    failed.append(new.get("id"))
                    continue  # 写入边界校验：owner 不在成员集合拒写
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
                    used += a["writes"]
                else:
                    # 报真实尝试过的 id（422 耗尽时为最后一个尝试 id，
                    # 循环已自增过头须回退一格）＋状态码明细。
                    real_id = new["id"] - 1 if status == 422 else new["id"]
                    failed.append(real_id)
                    failed_detail.append((real_id, status))
            else:  # update
                upd = a["update"]
                row = by_id.get(upd["id"])
                if row is None:
                    failed.append(upd["id"])
                    continue
                upd_set = dict(upd.get("set") or {})

                def _apply_upd(r, _set=upd_set, _draft=a.get("draft")):
                    s = dict(_set)
                    if _draft:
                        s["meta"] = _note_meta(
                            s.get("meta", r.get("meta")), _draft)
                    for k, v in s.items():
                        r[k] = v
                    r["updated"] = now

                sha = shas.get(f"{self.board_dir_name}/{row['id']}.tsv")
                status, final = self._write_existing(
                    row, _apply_upd, sha,
                    f"{COMMIT_PREFIX} update #{row['id']}")
                if final is not None:
                    row.clear()
                    row.update(final)
                    written.append(row["id"])
                    used += a["writes"]
                else:
                    failed.append(row["id"])
                    failed_detail.append((row["id"], status))
        return {"written": written, "skipped_dup": skipped_dup,
                "dropped": dropped, "failed": failed,
                "failed_detail": failed_detail, "rows": rows,
                "closed": closed, "commented": commented,
                "comment_skipped": comment_skipped,
                "patched": patched, "patch_skipped": patch_skipped}


class LocalTransport:
    """本地文件传输（影子模式用）：put_contents 写到 root/<path>，
    sha 忽略（本地 checkout 即 CAS 基底，workflow 统一提交）。
    让 BoardWriter 的幂等/熔断/写入边界校验在影子模式原样生效，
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

    def get_contents(self, repo, path):
        """影子重读：本地文件即当前行，sha 不适用回 None（本地写
        不带 sha 校验、不会撞 409，此口仅为与 live 传输同形）。"""
        dest = os.path.join(self.root, path)
        try:
            with open(dest, encoding="utf-8") as f:
                return 200, f.read(), None
        except FileNotFoundError:
            return 404, None, None

    # 影子 issue 侧：关单/评论只落
    # root/clerk-issues-shadow/<仓短名>/<号>.json（S1：五仓同号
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

