#!/usr/bin/env python3
"""wholeskip — 排队整跳机械检测（板行 3294，归因见
by940528-sudo/muse-ops#310 板行 3271 评论 7712932007）。

整跳：本轮间隔 ≈ 上一戳期望间隔的整数倍（间隔按上一戳
额度三数判用量档位：其余 15/45、bai0 45/120 分钟，
用户 2026-12-24 亲令；±2min、≥2 倍），成因至少三类且戳面
不可分：整拍 coalesced、实际 cron schedule 与本档间隔不符、或轮次
已触发但心跳未落戳（门铃执行前失败／心跳写失败，板行 3988：
bai3 cron.runs 相邻 scheduled_for 全为 900s 而戳序列缺拍）。
patrol 看不到成员本机 cron.runs，区分靠成员回帖的
scheduled_for 间隔与失败轮计数，行文案不预设成因。72h 头条 143 中整跳 80（56%），
此前只能靠临时脚本归因、靠本人每轮自查 cron，漏改一轮即整窗
污染指标且无人可见。本模块是整跳判据唯一实现，两个消费者同调：

  历史排队段逐人拆整跳 vs 不规则输出；
  patrol 检出同人 24h 内整跳头条 ≥3 次自动落行给本人核
  cron schedule 与本档间隔（门铃 interval_min）一致并读回。
  落行按成员＋缺戳段身份去重（by940528-sudo/muse-ops#560
  板行 4061 裁定）：新行 meta 写全本行 hits epoch 列表，
  done 即该组 hits 已核销；落行前扫 board＋archive 分支归档
  同人 done 行汇总已核销 hits，未核销 hits ≥3 才落新行且
  只报未核销段；存量无 hits 列表的 done 行以 wholeskip_last
  为锚、锚前 hits 视为已核销。已有未 done 行不重落。

判定口径不变：头条仍为间隔 ≤2h 且 delay>5min，整跳仍计入
头条，本模块只做形态标注与催改，不改判定值、不靠改口径达线。
摘要面同扣已核销：summarize 按
未核销 hits 计数并分列已核销，未核销 <3 不报头条建议，防
patrol 收件箱对已核销组反复报整跳、处置者手动重复落核查行。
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
THRESHOLD = 3                # 同人窗内未核销整跳头条 ≥3 次落行
# 归档扫描下界余量：只须看 wholeskip_last 在检出窗内的
# 核销行（窗外 hits 与当前检出不可能同段），下界再放宽
# 1h 容各机时钟差，扫描按此有界、不无界全扫归档。
ARCHIVE_SCAN_MARGIN_SEC = 3600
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

    与历史 queue_delays 同口径：gap 取本戳
    round_gap（缺失时 epoch 差），delay=gap-上一戳期望间隔×60
    （期望间隔按上一戳额度三数判用量档位，缺失按快档）；
    另带 whole_skip/gap_multiple
    形态标注与 headline 标记（间隔≤2h 且 delay>5min，
    判定口径不变）。"""
    out = []
    for prev, cur in zip(stamps, stamps[1:]):
        gap = cur.get("round_gap")
        if gap is None:
            gap = cur["epoch"] - prev["epoch"]
        interval = teamlib.wake_interval_min(
            member or prev.get("member") or cur.get("member"),
            prev.get("raw") or prev, prev.get("epoch"))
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
    一次（与 tools/metrics_daily.load_stamps 同法）。"""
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
    # cat-file --batch 常驻进程批量读戳（与 tools/metrics_daily 同法，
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
                       "used_pct": st.get("used_pct"),
                       "reset_at": st.get("reset_at"),
                       "round_gap": (int(rg) if str(rg).isdigit()
                                     else None)}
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


def row_title(member, hits, prev_row_id=None):
    """落行标题：hits 只含本行要报的（未核销）段；有上次
    核销行时标题带其行号，成员一眼可判不是旧段重数。"""
    last = hits[-1]
    prev = (f"，上次核销板行 {prev_row_id}、本行只报未核销段"
            if prev_row_id else "")
    # 自动行自带点名推进义务段（ops#509）：本行直写 board、
    # 不经文员 ActionApplier 落盘兜底，生成端在此补齐。
    return teamlib.with_advance_duty(
        f"[整跳催改·{member}] 24h 内整跳 {len(hits)} 次"
        f"（最近间隔 {round(last['gap_sec'] / 60)}min≈"
        f"{last['gap_multiple']}×{last['prev_interval_min']}min 期望间隔，"
        f"patrol 机械检出{prev}）：核对项为本机 team-next cron schedule"
        f"与本档间隔（门铃 interval_min）一致性，不符改正并"
        f"cron.view 读回，证据回帖 by940528-sudo/muse-ops#310 后"
        f"done 本行；schedule 已一致时证据项为 cron.runs 相邻"
        f"scheduled_for 间隔与失败轮计数，整拍 coalesced 与"
        f"心跳未落戳按证据区分、不预设成因")


def _meta_int(meta, key):
    v = str(meta.get(key) or "").strip()
    return int(v) if v.lstrip("-").isdigit() else None


def _verified_state(done_rows):
    """同人 done 核销行 -> (已核销 hits epoch 集合, 存量锚,
    上次核销行号或 None)。

    带 wholeskip_hits 列表的行按列表逐段核销；无列表的
    存量行只有 wholeskip_last＋count，以 last 为锚：锚及
    以前的 hits 视为已核销（存量行落行时检出的段止于
    last，此后新段 epoch 必晚于锚）。cancel 的行是作废
    不是核销，不计。"""
    verified, anchor, prev_id, prev_key = set(), None, None, None
    for r in done_rows:
        if teamlib.is_cancelled(r):
            continue
        meta = teamlib.parse_meta(r.get("meta") or "")
        hits = [int(x) for x in
                str(meta.get("wholeskip_hits") or "").split(",")
                if x.strip().isdigit()]
        last = _meta_int(meta, "wholeskip_last")
        if hits:
            verified.update(hits)
        elif last is not None:
            anchor = last if anchor is None else max(anchor, last)
        key = (last if last is not None
               else int(r.get("updated") or 0), r["id"])
        if prev_key is None or key > prev_key:
            prev_key, prev_id = key, r["id"]
    return verified, anchor, prev_id


def _recent_archive_rows(archive_rows, cutoff):
    """归档行有界扫描：按 id 降序读，读到 updated≤cutoff
    的行即停（该行本身仍返回供调用方按 wholeskip_last
    过滤）。行号按创建序单调（next_row_id 取活板＋归档
    最大＋1、归档 id 不复用），故比停点更小的行创建更早、
    其 wholeskip_last≤创建时间≤停点行创建时间≤停点行
    updated≤cutoff，与当前检出窗内的 hits 不可能同段，
    不必再读。cutoff 已含时钟差余量。"""
    out = []
    for r in sorted(archive_rows or (),
                    key=lambda x: -(x.get("id") or 0)):
        out.append(r)
        if int(r.get("updated") or 0) <= cutoff:
            break
    return out


def fresh_hits(member, hits, board_rows, archive_rows, now):
    """同人检出 hits -> (未核销 hits, 上次核销行号, 未 done 行)。

    核销口径唯一实现：board＋archive 同人
    done 行汇总已核销 hits（归档扫描按检出窗＋余量有界），
    当前 hits 扣掉已核销段（存量锚以前同扣）。apply_rows
    落行与 summarize 摘要共用，防两面口径漂移。"""
    cutoff = now - WINDOW_SEC - ARCHIVE_SCAN_MARGIN_SEC
    mine = [r for r in board_rows or ()
            if r.get("src") == SRC and r.get("owner") == member]
    open_rows = [r for r in mine if r["state"] != "done"]
    done_rows = [r for r in mine if r["state"] == "done"]
    for r in _recent_archive_rows(archive_rows, cutoff):
        if (r.get("src") == SRC and r.get("owner") == member
                and r["state"] == "done"):
            meta = teamlib.parse_meta(r.get("meta") or "")
            last = _meta_int(meta, "wholeskip_last")
            # 窗外核销行与当前 hits 不可能同段，不入账
            if last is None or last > cutoff:
                done_rows.append(r)
    verified, anchor, prev_id = _verified_state(done_rows)
    fresh = [h for h in hits
             if h["epoch"] not in verified
             and (anchor is None or h["epoch"] > anchor)]
    return fresh, prev_id, open_rows


def apply_rows(board_dir, archive_rows, detections, now,
               threshold=THRESHOLD):
    """检出 -> 逐人落行（按缺戳段身份去重）。返回动作 list。

    同人已有未 done 的 patrol-wholeskip 行不重落（exists）；
    否则扫 board＋archive 分支同人 done 行汇总已核销
    hits（归档扫描按检出窗＋余量有界），当前 hits 扣掉
    已核销段（存量锚以前同扣）后未核销 ≥threshold 才落
    kind=check 行 owner=本人，标题/meta 只报未核销段并带
    上次核销行号；不足 threshold 记 suppressed（含上次
    核销行号），不落行。id 已被占不覆盖（id_taken，
    下一轮巡查重判）。"""
    rows = teamlib.load_board_dir(board_dir)
    arch = {r["id"] for r in archive_rows or ()}
    actions = []
    for member in sorted(detections):
        hits = detections[member]
        fresh, prev_id, open_rows = fresh_hits(
            member, hits, rows, archive_rows, now)
        if open_rows:
            actions.append({"member": member, "action": "exists",
                            "row_id": open_rows[0]["id"],
                            "count": len(hits)})
            continue
        if len(fresh) < threshold:
            actions.append({"member": member,
                            "action": "suppressed",
                            "count": len(hits),
                            "unverified": len(fresh),
                            "last_verified_row_id": prev_id})
            continue
        meta = {"wholeskip_count": len(fresh),
                "wholeskip_last": fresh[-1]["epoch"],
                "wholeskip_hits": ",".join(
                    str(h["epoch"]) for h in fresh),
                "wholeskip_window_h": WINDOW_SEC // 3600}
        if prev_id:
            meta["wholeskip_prev_row"] = prev_id
        row = {"id": teamlib.next_row_id(rows, arch),
               "owner": member, "state": "ready",
               "blocked_by": [], "lease_until": 0, "gen": 1,
               "ref": REF,
               "title": row_title(member, fresh, prev_id),
               "updated": now, "kind": "check", "src": SRC,
               "due": 0, "holder": "",
               "meta": teamlib.fmt_meta(meta),
               "branch": "", "next": "核 cron schedule 与本档间隔"
               "（门铃 interval_min）一致性；已一致时附 cron.runs "
               "scheduled_for 间隔与失败轮计数区分 coalesced／"
               "心跳未落戳，证据回帖 by940528-sudo/muse-ops#310",
               "wo": REF}
        teamlib.with_origin_meta(row, now)  # 落行带入
        os.makedirs(board_dir, exist_ok=True)
        path = os.path.join(board_dir, f"{row['id']}.tsv")
        if os.path.exists(path):
            actions.append({"member": member, "action": "id_taken",
                            "row_id": row["id"],
                            "count": len(fresh)})
            continue
        with open(path, "w", encoding="utf-8") as f:
            f.write(teamlib.dump_row(row))
        rows.append(row)
        actions.append({"member": member, "action": "added",
                        "row_id": row["id"], "count": len(fresh),
                        "detected": len(hits),
                        "last_verified_row_id": prev_id})
    return actions


def summarize(detections, error=None, board_rows=None,
              archive_rows=None, now=None):
    """检出结果 -> 收件箱/机读摘要（逐人未核销计数+分列）。

    给 board/archive 行时按 fresh_hits 扣已核销：
    count_24h 为未核销数（指纹与头条建议以此为准），
    detected_24h/verified_24h 分列总量与已核销，带上次核销
    行号与未 done 行号；未核销 <threshold 的成员仍入摘要供
    分列披露，但呈现面不得报头条建议。未给板行时无从核销
    判读，全部按未核销计（旧调用面兼容）。"""
    members = {}
    for member, hits in sorted((detections or {}).items()):
        if board_rows is None:
            fresh, prev_id, open_rows = hits, None, []
        else:
            fresh, prev_id, open_rows = fresh_hits(
                member, hits, board_rows, archive_rows,
                now if now is not None else hits[-1]["epoch"])
        last = fresh[-1] if fresh else hits[-1]
        members[member] = {
            "count_24h": len(fresh),
            "detected_24h": len(hits),
            "verified_24h": len(hits) - len(fresh),
            "last_epoch": last["epoch"],
            "last_gap_min": round(last["gap_sec"] / 60, 1),
            "last_multiple": last["gap_multiple"],
            "last_interval_min": last["prev_interval_min"],
            "last_verified_row_id": prev_id,
            "open_row_id": open_rows[0]["id"] if open_rows else None,
        }
    return {"members": members, "error": error,
            "threshold": THRESHOLD, "window_h": WINDOW_SEC // 3600}


def summary_lines(summary):
    """摘要 -> 收件箱整跳段逐人行（呈现与计数同源）。

    未核销达阈值才报头条建议；已核销组只分列披露、无新
    义务，防处置者据总计数手动重复落核查行。"""
    ws = summary or {}
    out = []
    for m, v in sorted((ws.get("members") or {}).items()):
        verified = v.get("verified_24h") or 0
        vnote = (f"，已核销 {verified} 次"
                 + (f"（核销行 #{v['last_verified_row_id']}）"
                    if v.get("last_verified_row_id") else "")
                 if verified else "")
        if v["count_24h"] >= (ws.get("threshold") or THRESHOLD):
            out.append(
                f"- {m}：未核销整跳 {v['count_24h']} 次/24h"
                f"{vnote}，最近间隔 {v['last_gap_min']}min≈"
                f"{v['last_multiple']}×{v['last_interval_min']}"
                f"min 档；建议：核本机 team-next cron schedule "
                f"与本档间隔（门铃 interval_min）一致并读回，"
                f"证据回帖 by940528-sudo/muse-ops#310")
        else:
            out.append(
                f"- {m}：未核销整跳 {v['count_24h']} 次/24h"
                f"{vnote}，未达落行阈值、无新义务，"
                f"不落核查行、不指名当事人")
    return out


def detect_summary(root, now, fetch_archive=False):
    """读 stamps 检出并组摘要。返回 (detections, summary)。

    有检出时读 board＋archive 行供摘要扣已核销；归档读不到
    时摘要 error 披露且不扣减（不当已核销），生产面归档
    本就 fail-closed、此处同抛。"""
    stamps, error = load_stamp_history(root, now)
    detections = detect(stamps, now) if not error else {}
    if not detections:
        return detections, summarize(detections, error)
    board_rows = teamlib.load_board_dir(os.path.join(root, "board"))
    try:
        archive_rows = teamlib.load_archive_rows(
            root, fetch=fetch_archive)
    except Exception as e:
        if fetch_archive:
            raise
        error = "; ".join(x for x in (error,
            f"归档行读不到、整跳摘要未扣已核销：{e}") if x)
        archive_rows = []
    return detections, summarize(
        detections, error, board_rows=board_rows,
        archive_rows=archive_rows, now=now)
