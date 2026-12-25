#!/usr/bin/env python3
"""mergegate — team merge 合入执行段（常规/豁免两形态共用）。

调 merge 接口带 merge-trace 痕迹、删源分支读回、合入读回确认；
合并提交标题/注记走 schema.merge_commit_text 单点。判据（verdict
链/就绪）在 team/derive/teamlib，本模块只执行已判定的合入。
"""
import hashlib
import json
import os
import re
import sys
from urllib.parse import quote

import localfacts
import orgfacts
import schema
import selfmerge
from gh import batch as gh_batch
from gh import entity as gh_entity
from gh import transport



# 维护人同步文件白名单：合入后随正门附带的一笔同步提交只许
# 登记类文件（版本清单/变更日志），防借正门夹带未审代码；
# 提案本体仍须走 PR＋verdict 链审查。
SYNC_BASENAMES = ("manifest.json", "CHANGELOG.md")
SYNC_MAX_FILES = 2
SYNC_MAX_BYTES = 262144
_SYNC_TRACE_RE = re.compile(
    r"^sync-trace:\s+(\S+)\s+sha256=([0-9a-f]{64})\s*$",
    re.M)


def sync_hashes(sync):
    return {p: hashlib.sha256(c.encode()).hexdigest()
            for p, c in sorted((sync or {}).items())}


def sync_trace_lines(sync):
    return "\n".join(
        f"sync-trace: {p} sha256={h}"
        for p, h in sync_hashes(sync).items())


def prepare_sync(sync_files, error_cls):
    """--sync-file <仓内路径>=<本地路径> 列表 -> {仓内路径:
    文本}；合入前先全量校验并读入，任一非法/读不到在 merge
    接口调用前拒绝，不许合入后才发现同步料缺失。路径限
    SYNC_BASENAMES 白名单、仓内相对规范路径（段非空、非
    ./..、无空白/控制字符，保证 sync-trace 登记可回读）、
    每种 basename 至多一件、至多两件；manifest 须为
    {件名: v<主>.<次>} JSON。"""
    if not sync_files:
        return None
    if len(sync_files) > SYNC_MAX_FILES:
        raise error_cls(
            f"--sync-file 至多 {SYNC_MAX_FILES} 件"
            "（manifest.json＋CHANGELOG.md）")
    out = {}
    for spec in sync_files:
        path, sep, local = str(spec).partition("=")
        path, local = path.strip(), local.strip()
        if not sep or not path or not local:
            raise error_cls(
                f"--sync-file 形态须为 <仓内路径>=<本地路径>："
                f"{spec!r}")
        segs = path.split("/")
        if os.path.basename(path) not in SYNC_BASENAMES \
                or path.startswith("/") \
                or any(not s or s in (".", "..")
                       or any(c.isspace() or ord(c) < 32
                              or ord(c) == 127 for c in s)
                       for s in segs):
            raise error_cls(
                f"--sync-file 只许登记类文件"
                f"（{'/'.join(SYNC_BASENAMES)}）的仓内相对"
                f"规范路径（段非空、非 ./..、无空白/控制"
                f"字符）：{path!r}；提案本体走 PR 审查，"
                "不借同步夹带")
        if path in out:
            raise error_cls(f"--sync-file 路径重复：{path}")
        if any(os.path.basename(p)
               == os.path.basename(path) for p in out):
            raise error_cls(
                "--sync-file 每种登记文件至多一件"
                f"（manifest.json＋CHANGELOG.md 各一）：{path}")
        try:
            with open(local, encoding="utf-8") as f:
                content = f.read()
        except (OSError, UnicodeDecodeError) as e:
            raise error_cls(
                f"--sync-file 本地文件读不到 {local}：{e}"
                "（未合入，备齐同步料后重跑）")
        if not content.strip() \
                or len(content.encode()) > SYNC_MAX_BYTES:
            raise error_cls(
                f"--sync-file 内容为空或超 {SYNC_MAX_BYTES} "
                f"字节：{path}")
        if os.path.basename(path) == "manifest.json":
            try:
                data = json.loads(content)
            except ValueError:
                data = None
            if not isinstance(data, dict) or not data or any(
                    not isinstance(v, str)
                    or not re.fullmatch(r"v\d+\.\d+", v)
                    for v in data.values()):
                raise error_cls(
                    "--sync-file manifest.json 须为"
                    " {件名: v<主>.<次>} JSON 对象")
        out[path] = content
    return out


def _sync_expect_shas(repo, base_ref, sync):
    """合入前捕获同步文件在 base 上的 blob sha 期望：合入
    本身不触登记文件，同步提交时以此核对，期间 base 上
    登记文件被并发改动即零写入失败、维护人重读合并再跑，
    不静默覆盖他人同步。文件在 base 不存在即拒绝，不借
    正门新建路径。"""
    expect = {}
    for path in sync:
        st, d = transport.call_api(
            "GET", repo,
            f"contents/{quote(path, safe='/')}"
            f"?ref={quote(base_ref, safe='')}")
        if st == 200 and isinstance(d, dict) and d.get("sha"):
            expect[path] = d["sha"]
        elif st == 404:
            raise RuntimeError(
                f"同步文件 {path} 在 base 上不存在："
                "只许同步既有登记文件，不借正门新建路径")
        else:
            raise RuntimeError(
                f"读 base 同步文件 {path} 失败 status={st}")
    return expect


def apply_sync(me, norm, repo, base_ref, sync, expect=None,
               num=None):
    """维护人同步提交：以当前 base 头为父、整树一次提交
    同步文件并读回；内容已在位不建空提交（重跑幂等）。
    失败在 PR 落待办评论（意图已登记于 merge commit
    sync-trace）。返回 0 成功、1 失败。"""
    msg = (f"[{me}] 维护人同步 "
           f"{'、'.join(sorted(sync))}（{norm} 合入后同步）"
           f"\n\n{sync_trace_lines(sync)}")
    try:
        r = gh_batch.batch_commit(
            repo, base_ref, dict(sync), msg,
            expect_shas=expect)
    except Exception as e:
        print(f"警告：{norm} 同步提交失败（{e}）；合入本身"
              "已完成，manifest/CHANGELOG 同步待办未清，"
              "重读 base 合并后重跑同一 team merge 命令"
              "（带相同 --sync-file）只补同步、不重复合入",
              file=sys.stderr)
        if num:
            try:
                transport.call_api(
                    "POST", repo, f"issues/{num}/comments",
                    {"body": f"[{me}] 维护人同步待办：{norm} "
                             "已合入但同步提交失败"
                             f"（{e}）；同步意图已登记于 "
                             "merge commit sync-trace"
                             f"（{sync_trace_lines(sync)}），"
                             "重跑同一 team merge 命令只补同步。"})
            except Exception:
                pass
        return 1
    if r["changed"]:
        print(f"维护人同步已提交 {base_ref} "
              f"{r['commit'][:8]}（{'、'.join(sorted(sync))}）")
    else:
        print(f"维护人同步内容已在位 {base_ref} "
              f"{r['commit'][:8]}，不建空提交")
    return 0


def apply_sync_only(me, norm, repo, num, pr, sync, error_cls):
    """已合入 PR 补同步的一次性授权核：merge commit 须带
    与本次内容哈希逐件相符的 sync-trace（合入时登记的
    意图），无登记/哈希不符一律拒绝——历史 PR 不得借
    补同步向 base 推新内容，内容变更走新 PR。"""
    sha = pr.get("merge_commit_sha") or ""
    if not sha:
        raise error_cls(
            f"{norm} merge commit sha 未取到，拒绝补同步")
    st, d = transport.call_api("GET", repo, f"commits/{sha}")
    msg = ((d.get("commit") or {}).get("message") or "") \
        if st == 200 and isinstance(d, dict) else ""
    registered = dict(_SYNC_TRACE_RE.findall(msg))
    if registered != sync_hashes(sync):
        raise error_cls(
            f"{norm} merge commit 无相符 sync-trace 登记"
            f"（登记 {registered or '无'}，本次 "
            f"{sync_hashes(sync)}）：拒绝补同步，"
            "登记内容变更走新 PR 审查合入")
    return apply_sync(me, norm, repo, pr.get("base_ref"),
                      sync, num=num)


def exempt_error(norm, exempt, basis, derive_mod):
    """豁免形态入参先于链核校验：类型未知/缺依据指针/
    指针不合式返回拒绝文案（merge 接口不调用）；
    --basis 无 --exempt 同拒，防半截豁免。合式返回 None。"""
    if exempt is None and basis is None:
        return None
    if exempt not in derive_mod.MERGE_EXEMPT_TYPES:
        return (f"拒绝合入 {norm}：豁免类型 {exempt!r} 未知"
                f"（现行仅 {'/'.join(derive_mod.MERGE_EXEMPT_TYPES)}，"
                "用法 team merge <仓>#<PR号> --exempt user-direct "
                "--basis <指派留痕指针>）")
    if not derive_mod.exempt_basis_ok(basis):
        return (f"拒绝合入 {norm}：用户直达豁免缺依据指针"
                "（--basis 须为指派留痕的 GitHub 评论/单据 URL "
                "或仓#号，如 ops#525 或 "
                "https://github.com/<owner>/<repo>/pull/<号>"
                "#issuecomment-<id>）；缺指针不合入，"
                "补留痕后重跑 team merge")
    return None


def live_facts(norm, id_rows):
    """world 快照无法证明可合入时的 API 现读（有界例外）：只读
    单 PR 的 pulls/评论 verdict/头提交/改动文件/check-runs（403 时另读 Actions runs 替代核实），
    判据仍走 verdict_chain 与 pr_ready_verdict 单点。快照已能
    证明链齐时不调用，成员侧零 REST 读常态不变。组织仓按
    注册表凭据路由（线程级覆盖完后恢复）。"""
    repo = schema.repo_full_target(schema.parse_ref(norm)[0])
    with transport.auth_scope(schema.repo_auth(repo)):
        return gh_entity.pr_readiness_facts_detail(
            transport.call_api, norm, board_rows=id_rows)


def live_review_facts(norm, id_rows):
    """组织仓 claim 现查的 API 现读：组织仓按设计不进 world
    快照（reporeg：文员凭据读不到），claim 事实复核走
    localfacts 必报「不在 world facts」把审查行全堵死；与
    merge/ready 同路改走注册凭据 API 现读，只读单 PR 评审
    事实（不含 check-runs，claim 判据不消费）。团队仓不走
    本函数，常态零 REST 不变。"""
    repo = schema.repo_full_target(schema.parse_ref(norm)[0])
    with transport.auth_scope(schema.repo_auth(repo)):
        return gh_entity.pr_review_facts_detail(
            transport.call_api, norm, board_rows=id_rows)


def org_api(method, repo, path, body=None):
    """组织仓 ref 状态读单点（裁定 B＋A 发布面，出处见 rules.registry）：
    组织仓不进 world 快照，持注册凭据面（成员机）现读 API，
    与 merge/ready 同路；现读不可用（凭据通道缺失抛错——
    Actions patrol 无 surrogate——或网络层 status=0）时回退
    成员机生产者发布面 orgfacts（world org-facts.json，
    新鲜度内才供数，缺失/过期/真 404 照报读不到不豁免）。
    现读已答 HTTP 状态（含 404/403）为权威结果，不回退
    旧事实掩盖。团队仓不经此，常态零 REST 不变。"""
    try:
        with transport.auth_scope(schema.repo_auth(repo)):
            status, data = transport.call_api(
                method, repo, path, body)
    except Exception:
        return orgfacts.api(method, repo, path, body)
    if status == 0:
        return orgfacts.api(method, repo, path, body)
    return status, data


def claim_facts(norm, id_rows, team_detail):
    """claim 审查事实路由：组织仓走 API 现读，团队仓走本地
    事实（零 REST）；判据与 fail-closed 由调用方不变执行。"""
    parsed = schema.parse_ref(norm)
    if parsed and schema.is_org_repo(
            schema.repo_full_target(parsed[0])):
        return live_review_facts(norm, id_rows)
    return team_detail(norm, id_rows)


def issue_get(repo, num, team_get):
    """单据读取路由：组织仓走 API 现读，团队仓走本地事实。"""
    if schema.is_org_repo(repo):
        return org_api("GET", repo, f"issues/{num}")
    return team_get(repo, f"issues/{num}")


def ref_api(ref, local_api):
    """ref 状态读取路由单点：组织仓返回 org_api（注册凭据
    现读＋发布面回退，stuck/find/fetch_ref_status/claim
    同路），团队仓返回本地事实入口（零 REST）。"""
    parsed = schema.parse_ref(ref or "")
    if parsed and schema.is_org_repo(
            schema.repo_full_target(parsed[0])):
        return org_api
    return local_api


def ref_api_budget(ref, local_api, remaining, on_timeout):
    """stuck 逐 ref 读的预算门控路由：团队仓直回 local_api
    （已带预算门控的 localfacts 包装）；组织仓 org_api 外
    包一层剩余预算检查，耗尽调 on_timeout 并抛 TimeoutError
    标 unknown，不让组织现读挂起整轮 stuck。"""
    routed = ref_api(ref, local_api)
    if routed is local_api:
        return routed

    def call(method, repo, path, body=None):
        if remaining() <= 0:
            on_timeout()
            raise TimeoutError("stuck 时延预算耗尽")
        return routed(method, repo, path, body)
    return call


def org_sync_guard(norm, repo, sync_files, error_cls):
    """组织仓不支持 --sync-file 维护人同步（登记面同步只
    适用于团队仓），合入前恒拒。"""
    if sync_files and schema.is_org_repo(repo):
        raise error_cls(
            f"{norm} 组织仓不支持 --sync-file 维护人同步"
            "（登记面同步只适用于团队仓），未合入")


def org_base_guard(norm, repo, pr, error_cls):
    """组织仓 base 只许注册 base：main 一 push 自动部署
    生产，正门恒拒直合。团队仓不拦。"""
    if not schema.is_org_repo(repo):
        return
    want = schema.REPO_BASE[schema.repo_full_name(repo)]
    if pr.get("base_ref") != want:
        raise error_cls(
            f"{norm} base={pr.get('base_ref') or 'unknown'}"
            f" 不是组织仓注册 base {want}"
            "，拒绝合入（main 自动部署生产，不经正门直合）")


def merge_via_api(me, norm, repo, num, pr, head, trace,
                  error_cls, exempt=False, sync=None):
    """凭据路由：组织仓全程切其注册凭据（线程级覆盖，完后
    恢复），团队仓缺省不变。"""
    org_sync_guard(norm, repo, sync, error_cls)
    with transport.auth_scope(schema.repo_auth(repo)):
        return _merge_via_api(me, norm, repo, num, pr, head,
                              trace, error_cls, exempt=exempt,
                              sync=sync)


def _merge_via_api(me, norm, repo, num, pr, head, trace,
                   error_cls, exempt=False, sync=None):
    """team merge 合入执行段（常规/豁免两形态共用）：调 merge
    接口带 merge-trace 痕迹、删源分支读回、合入读回确认。
    合并提交标题/注记走 schema.merge_commit_text 单点（按
    PR 所在仓 REPO_LANG，ja 仓日语模板）。"""
    expect = None
    if sync:
        try:
            expect = _sync_expect_shas(
                repo, pr.get("base_ref"), sync)
        except Exception as e:
            raise error_cls(
                f"{norm} 同步期望捕获失败（{e}）：未合入，"
                "核对后重跑 team merge")
    title, note = schema.merge_commit_text(
        repo, norm, pr.get("base_ref"), me, exempt=exempt)
    status, data = transport.call_api(
        "PUT", repo, f"pulls/{num}/merge",
        {"sha": head, "merge_method": "merge",
         "commit_title": title,
         "commit_message": trace
         + (("\n" + sync_trace_lines(sync)) if sync else "")
         + "\n\n" + note})
    if status != 200 or not isinstance(data, dict) \
            or not data.get("merged"):
        raise error_cls(
            f"{norm} merge 接口失败 status={status}："
            f"{str(data)[:300]}（未合入，核对后重试）")
    merge_sha = data.get("sha") or ""
    print(f"已合入 {norm} -> {pr.get('base_ref')}，"
          f"merge commit {merge_sha[:8]}，痕迹：{trace}")
    # 删源分支并读回（保护分支不删）；删除失败不回滚合入， 明示待手工删，不谎报全办结。
    branch = pr.get("head_branch") or ""
    rc = 0
    if branch and pr.get("head_repo") != repo:
        # fork PR（或 head 仓读不到）：源分支不在本仓，不删，
        # 防误删本仓同名分支。
        print(f"源分支 {branch} 属 {pr.get('head_repo') or '未知仓'}"
              "，非本仓，不删")
    elif branch and branch not in ("main", "dev", "master", "stamps"):
        st, _d = transport.call_api( "DELETE", repo,
            "git/refs/heads/" + quote(branch, safe="/"))
        try:
            # 组织仓不在 world 快照，读回走 API 现读
            _read = (transport.call_api if schema.is_org_repo(repo)
                     else localfacts.api)
            st2, _d2 = _read(
                "GET", repo, "branches/" + quote(branch, safe=""))
        except Exception:
            st2 = None  # world 未刷新不谎报未删，DELETE 结果为准
        if st in (200, 204) and st2 == 404:
            print(f"源分支 {branch} 已删并读回确认（404）")
        elif st in (200, 204):
            # DELETE 成功即删除确认；world facts 滞后未刷新只披露。
            print(f"源分支 {branch} 已删（DELETE {st}；world 读回 "
                  f"status={st2} 未刷新，不谎报未删）")
        else:
            print(f"警告：源分支 {branch} 删除未确认"
                  f"（DELETE status={st}，读回 status={st2}），"
                  "请手工删并读回", file=sys.stderr)
            rc = 1
    try:
        _read = (transport.call_api if schema.is_org_repo(repo)
                 else localfacts.api)
        st, d = _read("GET", repo, f"pulls/{num}")
    except Exception:
        st, d = None, None  # world 未刷新，merge 接口响应为准
    if st == 200 and isinstance(d, dict) and d.get("merged"):
        print(f"读回确认：{norm} merged_at={d.get('merged_at')}")
    else:
        # merge 接口已回 merged+sha 为合入确认；world 滞后只披露。
        print(f"合入已由 merge 接口确认（merge commit "
              f"{merge_sha[:8]}；world 读回 status={st} 未刷新）")
    if sync:
        rc = apply_sync(me, norm, repo, pr.get("base_ref"),
                        sync, expect=expect, num=num) or rc
    return rc


def board_gate(me, repo, pr, board, chain):
    """登记面现读凭据路由同 merge_via_api。"""
    with transport.auth_scope(schema.repo_auth(repo)):
        return _board_gate(me, repo, pr, board, chain)


def _board_gate(me, repo, pr, board, chain):
    """板行/登记面派生门执行面：登记面现读＋判据单点
    rules.mergeboard.merge_board_gate。返回 (gate, chain,
    chain_missing)：派生大件时 chain.big 升 True（痕迹
    不自报 no）；维护人型且门齐时 verdict 链合入者位置
    规则让位登记面（维护人常为第三名 approver）。登记面
    读不到记 None 交判据 fail-closed。"""
    from rules import mergeboard
    regs = {}
    for d in mergeboard.foundation_dirs(
            pr.get("changed_files", [])) or []:
        who = None
        try:
            st, data = transport.call_api(
                "GET", repo,
                f"contents/{quote(d + '/README.md', safe='/')}"
                f"?ref={quote(pr.get('base_ref') or '', safe='')}")
            if st == 200 and isinstance(data, dict) \
                    and data.get("content"):
                import base64
                who = mergeboard.maintainer_from_registration(
                    base64.b64decode(data["content"]).decode(
                        "utf-8", "replace"))
        except Exception:
            who = None
        regs[d] = who
    gate = mergeboard.merge_board_gate(
        pr, board, merger=me, registrations=regs,
        approvers=chain["approvers"])
    missing = list(chain["missing"])
    if gate["derived_big"] and chain["big"] is False:
        chain = dict(chain, big=True, need=2,
                     big_reason="板行派生大件（复核行/维护人型"
                                "/板面未知）")
        # chain 缺环按一般件算过，升大件后双审规则随之
        # 生效（维护人型让位登记面，见下）；复核 done
        # 后推新头单审不得合入。
        if not gate["maintainer_type"]:
            approvers = chain["approvers"]
            if len(approvers) < 2:
                missing.append(
                    "缺第二审 approve（板行派生大件须双人，"
                    "当前头适格 approver："
                    f"{'、'.join(approvers) or '无'}）")
            elif me != approvers[1]:
                missing.append(
                    f"大件合入者须为第二审者 {approvers[1]}，"
                    f"不是 {me}")
    if gate["ok"] and gate["maintainer_type"]:
        missing = [m for m in missing if not m.startswith(
            ("大件合入者须为第二审者", "合入者须为审查者"))]
    return gate, chain, missing



def _pr_comment_bodies(repo, num):
    """PR 评论正文分页现读（声明帖核用）；读不到/分页超限
    返回 None，调用方 fail-closed。"""
    bodies, page = [], 1
    while page <= 10:
        st, data = transport.call_api(
            "GET", repo,
            f"issues/{num}/comments?per_page=100&page={page}")
        if st != 200 or not isinstance(data, list):
            return None
        bodies += [c.get("body") or "" for c in data
                   if isinstance(c, dict)]
        if len(data) < 100:
            return bodies
        page += 1
    return None


def self_merge_check(norm, repo, num, pr, old_head, whitelist,
                     id_rows=None):
    """解冲突自合机械核：①新头为双亲合并提交（第一亲＝
    旧头、第二亲＝同步时目标头，不夹带额外提交/不
    rebase）；②旧头 approve 链齐（推头者排除）；③新头
    无 changes verdict；④mergeable clean；⑤diff 等价核
    （旧 diff＝第二亲...旧头，新 diff＝当前 base...新头，
    偏差只许白名单允许清单文件）；⑥自合声明帖在位且
    旧头/新头/白名单清单相符。任一核不准 fail-closed
    返回 missing，回复审。返回 (missing, info)，info 含
    approvers/whitelisted/big/old_full/old_pusher/
    target_head（trace 记全 sha 与推头者、白名单清单）。"""
    missing = []
    info = {"approvers": [], "whitelisted": [], "big": None,
            "old_full": "", "old_pusher": "", "target_head": ""}
    head = pr.get("head_sha") or ""
    if not old_head or len(old_head) < 7:
        return ["--self-merge-conflict 须带 --old-head <旧头sha>"], info
    if head.startswith(old_head):
        return ["旧头与当前头相同：无解冲突新头，不走自合"], info
    if pr.get("mergeable") is not True:
        missing.append(
            f"mergeable 非 clean（mergeable={pr.get('mergeable')} "
            f"state={pr.get('mergeable_state') or '?'}）："
            "冲突未解完不许自合")
    with transport.auth_scope(schema.repo_auth(repo)):
        st, cd = transport.call_api("GET", repo, f"commits/{head}")
        parents = [p.get("sha") or "" for p in
                   (cd.get("parents") or [])] \
            if st == 200 and isinstance(cd, dict) else []
        if len(parents) != 2 or not parents[0].startswith(old_head):
            missing.append(
                "新头非以旧头为第一亲的双亲合并提交"
                f"（parents={[p[:8] for p in parents]}）："
                "夹带/rebase 形态不许自合，回复审")
            return missing, info
        old_full, sync_base = parents
        info.update(old_full=old_full, target_head=sync_base)
        st, od = transport.call_api(
            "GET", repo, f"commits/{old_full}")
        if st == 200 and isinstance(od, dict):
            info["old_pusher"] = schema.resolve_identity(
                ((od.get("commit") or {}).get("message") or ""),
                id_rows, pr_ref=norm)
        chain = selfmerge.old_head_chain(
            pr, old_full, info["old_pusher"])
        info.update(approvers=chain["approvers"],
                    big=chain["big"])
        missing += chain["missing"]
        if any(v.get("value") == "changes"
               and head.startswith(v.get("head_sha") or "x")
               for v in pr.get("verdicts") or []):
            missing.append("当前头已有 changes verdict，不许自合")

        def compare(base, tip):
            st, d = transport.call_api(
                "GET", repo, f"compare/{base}...{tip}")
            if st != 200 or not isinstance(d, dict) \
                    or d.get("files") is None \
                    or len(d["files"]) >= 300:
                return None  # 取不到/截断，核不准 fail-closed
            return d["files"]

        old_files = compare(sync_base, old_full)
        new_files = compare(pr.get("base_sha") or "", head)
        if old_files is None or new_files is None:
            missing.append(
                "compare diff 取不到/截断，等价核核不准，回复审")
        else:
            eq = selfmerge.diff_equiv(
                old_files, new_files, whitelist)
            info["whitelisted"] = eq["whitelisted"]
            if not eq["ok"]:
                missing.append(
                    "diff 等价核不通过，偏差文件："
                    + "、".join(eq["deviations"][:10])
                    + "（白名单外偏差/可执行与配置规则文件偏差"
                    "必须复审；文档/生成物/生成索引/版号类纯"
                    "机械处置文件可用 --whitelist-file 逐项声明）")
        bodies = _pr_comment_bodies(repo, num)
        if bodies is None:
            missing.append(
                "PR 评论读不到，自合声明帖核不准，回复审")
        else:
            gap = selfmerge.declaration_gap(
                bodies, old_full, head, info["whitelisted"])
            if gap:
                missing.append(gap)
    return missing, info


def run_exempt_merge(me, norm, repo, num, pr, head, chain, gate,
                     exempt, basis, sync, dry_run, derive_mod,
                     error_cls):
    """用户直达豁免合入执行段（正门分支自 team 抽出）。"""
    if gate["missing"]:
        print("板行派生门缺环（豁免下不拦，留痕）："
              + "；".join(gate["missing"]))
    trace = derive_mod.merge_trace_line(
        pr, me, chain, exempt=exempt, basis=basis)
    print(f"用户直达豁免合入 {norm}（当前头 {head[:8]}，"
          f"{'大件' if chain['big'] else '一般件'}，"
          f"verdict 链{'齐' if chain['ok'] else '缺环：' + '；'.join(chain['missing'])}；"
          f"豁免类型 {exempt}，依据指针 {basis}，合入者 {me}）")
    if dry_run:
        print(f"dry-run：未合入。{trace}")
        return 0
    return merge_via_api(me, norm, repo, num, pr, head, trace,
                         error_cls, exempt=True, sync=sync)


def run_self_merge(me, norm, repo, num, pr, head, chain, gate,
                   org, self_merge, dry_run, exempt, sync,
                   derive_mod, id_rows, error_cls, teamlib_mod):
    """解冲突自合执行段：机械核＋就绪硬门＋板行门全过才
    合入。就绪判读结构化只剔当前头 verdict 链项，checks
    红灯/pending/读不到、draft、blocked 等照拦。"""
    if exempt or sync:
        print("拒绝合入：--self-merge-conflict 不与 "
              "--exempt/--sync-file 同用")
        return 1
    sm_missing, sm_info = self_merge_check(
        norm, repo, num, pr, self_merge.get("old_head"),
        self_merge.get("whitelist") or [], id_rows=id_rows)
    # 板行门：维护人型/板面未知照拦；待复核行在旧头双审
    # 链齐时不拦（复核义务已被旧头链覆盖）。
    gate_missing = [m for m in gate["missing"]
                    if not (m.startswith("同 PR 待复核板行")
                            and len(sm_info["approvers"]) >= 2)]
    ready = teamlib_mod.pr_ready_verdict(pr, chain, org=org)
    for item in selfmerge.ready_missing(ready):
        if ("mergeable" in item or "冲突" in item) and any(
                "mergeable" in m for m in sm_missing):
            continue  # 与自合核 mergeable 项同因，不重复报
        if item not in sm_missing:
            sm_missing.append(f"就绪判读未过：{item}")
    if sm_missing or gate_missing:
        print(f"拒绝自合 {norm}（当前头 {head[:8]}）：")
        for m in sm_missing + gate_missing:
            print(f"  - {m}")
        print("核不准 fail-closed：落复审行进池，"
              "不许直调 merge 接口绕过。")
        return 1
    chain = dict(chain, approvers=sm_info["approvers"],
                 big=sm_info["big"])
    trace = derive_mod.merge_trace_line(
        pr, me, chain,
        self_merge_old_head=sm_info["old_full"], equiv="pass",
        whitelist=sm_info["whitelisted"],
        old_pusher=sm_info["old_pusher"])
    print(f"自合等价核通过：{norm} 旧头 "
          f"{sm_info['old_full'][:8]} approve 链 "
          f"{'、'.join(sm_info['approvers'])}，当前头 "
          f"{head[:8]}，白名单偏差 "
          f"{'、'.join(sm_info['whitelisted']) or '无'}，"
          f"合入者 {me}")
    if dry_run:
        print(f"dry-run：未合入。{trace}")
        return 0
    return merge_via_api(me, norm, repo, num, pr, head, trace,
                         error_cls)
