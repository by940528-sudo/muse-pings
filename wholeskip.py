#!/usr/bin/env python3
"""wholeskip — 排队整跳机械检测（板行 3294，归因见
by940528-sudo/muse-ops#310 板行 3271 评论 7712932007）。

整跳：本轮间隔 ≈ 上一戳期望间隔的整数倍（旧戳沿用
next_interval_min 存量字段、新戳按身份常量其余 15/bai0 45，
板行 3384 裁定；±2min、≥2 倍），成因至少三类且戳面不可分：
整拍 coalesced、实际 cron schedule 与恒定间隔不符、或轮次
已触发但心跳未落戳（门铃执行前失败／心跳写失败，板行 3988：
bai3 cron.runs 相邻 scheduled_for 全为 900s 而戳序列缺拍）。
patrol 看不到成员本机 cron.runs，区分靠成员回帖的
scheduled_for 间隔与失败轮计数，行文案不预设成因。72h 头条 143 中整跳 80（56%），
此前只能靠临时脚本归因、靠本人每轮自查 cron，漏改一轮即整窗
污染指标且无人可见。本模块是整跳判据唯一实现，两个消费者同调：

  metrics_phase0 排队段逐人拆整跳 vs 不规则输出；
  patrol 检出同人 24h 内整跳头条 ≥3 次自动落行给本人核
  cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，
  带冷却防刷（已有未 done 行不重落；上一行 done 后 24h 内
  不再落）。

判定口径不变：头条仍为间隔 ≤2h 且 delay>5min，整跳仍计入
头条，本模块只做形态标注与催改，不改判定值、不靠改口径达线。
"""
import os
import re
import subprocess

import teamlib

SRC = "patrol-wholeskip"
REF = "ops#310"
TOLERANCE_SEC = 120          # 间隔与档位整数倍的容差（±2min）
HEADLINE_MAX_GAP_SEC = 2 * 3600
HEADLINE_MIN_DELAY_SEC = 5 * 60
WINDOW_SEC = 24 * 3600       # patrol 检出窗
THRESHOLD = 3                # 同人窗内整跳头条 ≥3 次落行
COOLDOWN_SEC = 24 * 3600     # 上一行 done 后冷却，防刷
MEMBER_RE = re.compile(r"^bai\d+$")


def classify_gap(gap_sec, interval_min):
    """(间隔秒, 上一戳档位分钟) -> (是否整跳, 倍数或 None)。

    倍数 k=round(gap/档位秒)；整跳 iff k≥2 且
    |gap-k×档位秒|≤TOLERANCE_SEC。档位缺失/非法返回
    (False, None)——判不了不冒充不规则之外的结论，调用方
    以 delay=None 的覆盖口径剔除。"""
    if gap_sec is None or not interval_min:
        return False, None
    step = int(interval_min) * 60
    if step <= 0:
        return False, None
    k = int(round(gap_sec / step))
    if k < 2:
        return False, None
    if abs(gap_sec - k * step) <= TOLERANCE_SEC:
        return True, k
    return False, None


def stamp_records(stamps, member=None):
    """单人戳 dict 列表（时刻升序）-> 逐轮记录。

    与 metrics_phase0.queue_delays 同口径：gap 取本戳
    round_gap（缺失时 epoch 差），delay=gap-上一戳期望间隔×60
    （旧戳存量字段/新戳身份常量）；另带 whole_skip/gap_multiple
    形态标注与 headline 标记（间隔≤2h 且 delay>5min，
    判定口径不变）。"""
    out = []
    for prev, cur in zip(stamps, stamps[1:]):
        gap = cur.get("round_gap")
        if gap is None:
            gap = cur["epoch"] - prev["epoch"]
        interval = teamlib.stamp_expected_interval_min(
            member or prev.get("member") or cur.get("member"), prev)
        delay = gap - interval * 60 if interval is not None else None
        whole, multiple = classify_gap(gap, interval)
        out.append({
            "epoch": cur["epoch"], "gap_sec": gap,
            "prev_interval_min": interval, "delay_sec": delay,
            "whole_skip": whole, "gap_multiple": multiple,
            "headline": bool(delay is not None
                             and gap <= HEADLINE_MAX_GAP_SEC
                             and delay > HEADLINE_MIN_DELAY_SEC),
        })
    return out


def detect(stamps_by_member, now, window_sec=WINDOW_SEC,
           threshold=THRESHOLD):
    """{member: [stamp,...]} -> {member: [整跳头条记录,...]}。

    只收窗内（now-window, now] 的整跳头条轮；同人达到
    threshold 才进结果。成员名只认 bai+数字形状。"""
    out = {}
    for member, stamps in sorted((stamps_by_member or {}).items()):
        if not MEMBER_RE.match(member or ""):
            continue
        hits = [r for r in stamp_records(
                    sorted(stamps, key=lambda s: s["epoch"]),
                    member=member)
                if r["headline"] and r["whole_skip"]
                and now - window_sec < r["epoch"] <= now]
        if len(hits) >= threshold:
            out[member] = hits
    return out


def load_stamp_history(root, now, rev="origin/stamps",
                       lookback_sec=WINDOW_SEC + 2 * 3600):
    """从 stamps 分支 git 历史读近 lookback 的逐人戳序列。

    返回 ({member: [stamp,...]}, error_or_None)。多留 2h 是为
    窗口首轮取上一戳档位。rev 读不到返回 ({}, 错误串)，
    调用方披露 unknown、不当干净、也不假报检出。戳解析走
    teamlib.parse_stamp 唯一实现；同 epoch 重复写戳留最后
    一次（与 metrics_phase0.load_stamps 同法）。"""
    since = now - lookback_sec
    try:
        log = subprocess.run(
            ["git", "-C", root, "log", "--reverse",
             f"--since=@{since}", "--format=COMMIT\t%H\t%ct",
             "--name-status", rev, "--", "stamps"],
            capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {}, f"stamps 历史读取失败：{e}"
    if log.returncode != 0:
        tail = (log.stderr or log.stdout or "").strip()[-200:]
        return {}, f"stamps 历史读取失败（{rev}）：{tail}"
    commits, cur = [], None
    for line in log.stdout.splitlines():
        if line.startswith("COMMIT\t"):
            _c, sha, epoch = line.split("\t", 2)
            cur = {"sha": sha, "epoch": int(epoch), "paths": []}
            commits.append(cur)
        elif line.strip() and cur is not None:
            path = line.split("\t")[-1]
            if path.startswith("stamps/") and path.endswith(".txt"):
                cur["paths"].append(path)
    stamps = {}
    # cat-file --batch 常驻进程批量读戳（与 metrics_phase0 同法，
    # 避免逐文件 git show 的固定调用税）
    try:
        batch = subprocess.Popen(
            ["git", "-C", root, "cat-file", "--batch"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    except OSError as e:
        return {}, f"stamps 历史读取失败：{e}"

    def read_blob(spec):
        batch.stdin.write((spec + "\n").encode())
        batch.stdin.flush()
        header = batch.stdout.readline().decode().strip()
        parts = header.split()
        if len(parts) < 3 or parts[1] == "missing":
            return None
        size = int(parts[2])
        data = batch.stdout.read(size)
        batch.stdout.read(1)  # 尾随换行
        return data.decode(errors="replace")

    try:
        for c in commits:
            for path in c["paths"]:
                member = path[len("stamps/"):-len(".txt")]
                if not MEMBER_RE.match(member):
                    continue
                text = read_blob(f"{c['sha']}:{path}")
                if text is None:
                    continue
                st = teamlib.parse_stamp(text)
                if st is None or st["epoch"] > now:
                    continue
                rg = st.get("round_gap")
                rec = {"epoch": st["epoch"],
                       "round_gap": (int(rg) if str(rg).isdigit()
                                     else None),
                       "next_interval_min":
                           st.get("next_interval_min")}
                stamps.setdefault(member, []).append(rec)
    finally:
        try:
            batch.stdin.close()
            batch.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            batch.kill()
    for member in stamps:
        stamps[member].sort(key=lambda s: s["epoch"])
        dedup = []
        for s in stamps[member]:
            if dedup and dedup[-1]["epoch"] == s["epoch"]:
                dedup[-1] = s
            else:
                dedup.append(s)
        stamps[member] = dedup
    return stamps, None


def row_title(member, hits):
    last = hits[-1]
    # 自动行自带点名推进义务段（ops#509）：本行直写 board、
    # 不经文员 BoardWriter 落盘兜底，生成端在此补齐。
    return teamlib.with_advance_duty(
        f"[整跳催改·{member}] 24h 内整跳 {len(hits)} 次"
        f"（最近间隔 {round(last['gap_sec'] / 60)}min≈"
        f"{last['gap_multiple']}×{last['prev_interval_min']}min 期望间隔，"
        f"patrol 机械检出）：核对项为本机 team-next cron schedule"
        f"与恒定间隔（其余 15m/bai0 45m）一致性，不符改正并"
        f"cron.view 读回，证据回帖 by940528-sudo/muse-ops#310 后"
        f"done 本行；schedule 已一致时证据项为 cron.runs 相邻"
        f"scheduled_for 间隔与失败轮计数，整拍 coalesced 与"
        f"心跳未落戳按证据区分、不预设成因")


def apply_rows(board_dir, archive_dir, detections, now,
               cooldown_sec=COOLDOWN_SEC):
    """检出 -> 逐人落行（幂等+冷却）。返回动作说明 list。

    同人已有未 done 的 patrol-wholeskip 行不重落（exists）；
    上一行 done 且距今 <cooldown 不再落（cooldown，防刷）；
    其余落 kind=check 行 owner=本人。id 已被占不覆盖
    （id_taken，下一轮巡查重判）。"""
    rows = teamlib.load_board_dir(board_dir)
    arch = teamlib.archived_ids_in_dir(archive_dir)
    actions = []
    for member in sorted(detections):
        hits = detections[member]
        mine = [r for r in rows if r.get("src") == SRC
                and r.get("owner") == member]
        open_rows = [r for r in mine if r["state"] != "done"]
        if open_rows:
            actions.append({"member": member, "action": "exists",
                            "row_id": open_rows[0]["id"],
                            "count": len(hits)})
            continue
        last_done = max((int(r.get("updated") or 0) for r in mine),
                        default=0)
        if last_done and now - last_done < cooldown_sec:
            actions.append({"member": member, "action": "cooldown",
                            "count": len(hits),
                            "last_done": last_done})
            continue
        row = {"id": teamlib.next_row_id(rows, arch),
               "owner": member, "state": "ready",
               "blocked_by": [], "lease_until": 0, "gen": 1,
               "ref": REF, "title": row_title(member, hits),
               "updated": now, "kind": "check", "src": SRC,
               "due": 0, "holder": "",
               "meta": teamlib.fmt_meta({
                   "wholeskip_count": len(hits),
                   "wholeskip_last": hits[-1]["epoch"],
                   "wholeskip_window_h": WINDOW_SEC // 3600}),
               "branch": "", "next": "核 cron schedule 与恒定间隔"
               "（其余15m/bai0 45m）一致性；已一致时附 cron.runs "
               "scheduled_for 间隔与失败轮计数区分 coalesced／"
               "心跳未落戳，证据回帖 by940528-sudo/muse-ops#310",
               "wo": REF}
        os.makedirs(board_dir, exist_ok=True)
        path = os.path.join(board_dir, f"{row['id']}.tsv")
        if os.path.exists(path):
            actions.append({"member": member, "action": "id_taken",
                            "row_id": row["id"], "count": len(hits)})
            continue
        with open(path, "w", encoding="utf-8") as f:
            f.write(teamlib.dump_row(row))
        rows.append(row)
        actions.append({"member": member, "action": "added",
                        "row_id": row["id"], "count": len(hits)})
    return actions


def summarize(detections, error=None):
    """检出结果 -> 收件箱/机读摘要（逐人计数+最近一次形态）。"""
    members = {}
    for member, hits in sorted((detections or {}).items()):
        last = hits[-1]
        members[member] = {
            "count_24h": len(hits),
            "last_epoch": last["epoch"],
            "last_gap_min": round(last["gap_sec"] / 60, 1),
            "last_multiple": last["gap_multiple"],
            "last_interval_min": last["prev_interval_min"],
        }
    return {"members": members, "error": error,
            "threshold": THRESHOLD, "window_h": WINDOW_SEC // 3600}
