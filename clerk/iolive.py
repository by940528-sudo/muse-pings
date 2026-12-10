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

行文件读写：读走调用方给的快照（rows＋shas，与 team read_state 同形），
写走 transport.put_contents(REPO, board/<id>.tsv, dump_row, msg, sha)。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import teamlib  # noqa: E402

REPO = "by940528-sudo/muse-pings"
MAX_WRITES_PER_HOUR = 20  # 与 clerk.emit 的计划上限同值，转正时以本处为准
COMMIT_PREFIX = "[clerk]"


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
        dropped = 0
        used = recent_writes
        for a in actions:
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
                if ok:
                    dele = getattr(self.transport, "delete_contents", None)
                    if dele is None:
                        ok = False
                    else:
                        st2, _ = dele(
                            self.repo,
                            f"{self.board_dir_name}/{row['id']}.tsv", msg,
                            shas.get(f"{self.board_dir_name}/{row['id']}.tsv"))
                        ok = st2 in (200, 201)
                if ok:
                    rows.remove(row)
                    del by_id[row["id"]]
                    self.archived_ids.add(row["id"])
                    written.append(row["id"])
                    used += a["writes"]
                else:
                    failed.append(row["id"])
                continue
            payload = a.get("row") or a.get("update")
            if not payload or not a.get("writes"):
                continue
            if used + a["writes"] > MAX_WRITES_PER_HOUR:
                dropped += 1
                continue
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
                for k, v in (upd.get("set") or {}).items():
                    row[k] = v
                row["updated"] = now
                sha = shas.get(f"{self.board_dir_name}/{row['id']}.tsv")
                msg = f"{COMMIT_PREFIX} update #{row['id']}"
                status = self._put_row(row, sha, msg)
                if status in (200, 201):
                    written.append(row["id"])
                    used += a["writes"]
                else:
                    failed.append(row["id"])
                    failed_detail.append((row["id"], status))
        return {"written": written, "skipped_dup": skipped_dup,
                "dropped": dropped, "failed": failed,
                "failed_detail": failed_detail, "rows": rows}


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
