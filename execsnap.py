#!/usr/bin/env python3
"""execsnap — 执行件启动快照（by940528-sudo/muse-ops#524）。

事故形态：team 每轮 read_state 对克隆 reset --hard 对齐
origin/main，逐文件更新非原子；进程已 import 旧 teamlib 时，
reset 中途把 doorbell.py/derive.py 换成引用新函数的版本，
惰性 import 载入新件与已载入旧件混载，派生收件箱抛
AttributeError 走 degraded（2026-12-16 同日两次）。

根治（候选 A）：入口进程在 import 任何同目录模块之前，把执行
闭包全集快照到临时目录并从快照 re-exec；reset 只动克隆，
在跑进程的 import 路径恒在快照内，代码集冻结于启动时刻，
下一轮进程自然取新版。快照拷贝本身可能与并发 reset 竞态：
拷贝后逐文件复核源哈希与快照一致，不一致整份重拷（上限
5 次），不让混载从拷贝窗漏进来；仍不一致响亮失败，不静默
跑混载代码。

启动自检判据（ops#511 野副本）同住本文件：父进程快照前以
原执行目录对 TEAM_CLONE 正本判读，子进程（快照内）不再判
——快照与正本的差异正是 reset 已推进的正常形态，不是野
副本。doctor 不走快照（诊断入口，版本环须看原执行目录）。

环境开关：TEAM_EXEC_SNAPSHOT=1 标记快照子进程（防递归）；
=0 关闭快照（回滚/夹具直跑；派生异常响亮上抛走 degraded，
无子进程重试兜底）。
"""
import ast
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import flags  # 开关统一登记入口（ops#645）

# 执行闭包全集：team 本体＋同目录导入闭包（含惰性导入）。
# 名单与 AST 实测闭包的相等由 team_selfcheck_test 钉死。
SELFCHECK_FILES = (
    "team", "archiveio.py", "boardactivity.py", "boardio.py",
    "cli.py",
    "connector_gh.py", "connector_tripwire.py",
    "derive.py", "execsnap.py", "schema.py", "flags.py",
    "langrules.py", "reporeg.py", "reststamp.py",
    "gh/__init__.py", "gh/batch.py", "gh/client.py", "gh/entity.py",
    "gh/repo.py", "gh/source.py", "gh/sync.py", "gh/transport.py",
    "gh/xrepo.py", "inbox.py", "localfacts.py", "mergegate.py",
    "orgfacts.py",
    "rules/__init__.py", "rules/close.py",
    "rules/predicates.py",
    "rules/registry.py", "rules/reviewhold.py", "rules/scans.py", "rules/lease.py",
    "rules/policy.py", "rules/command.py", "rules/mergeboard.py",
    "rules/checksready.py", "rules/harddep.py", "rules/quota.py",
    "gitmonitor/__init__.py", "gitmonitor/aggregate.py",
    "gitmonitor/collector.py", "gitmonitor/ingest.py",
    "gitmonitor/invariants.py", "gitmonitor/model.py",
    "gitmonitor/guard.py", "gitmonitor/hostconfig.py",
    "gitmonitor/panel.py", "gitmonitor/rebuild.py",
    "gitmonitor/run.py",
    "gitmonitor/snapshot.py", "gitmonitor/test_aggregate.py",
    "gitmonitor/test_deploy.py", "gitmonitor/test_guard.py",
    "gitmonitor/test_collector.py", "gitmonitor/test_ingest.py",
    "gitmonitor/test_invariants.py", "gitmonitor/test_panel.py", "gitmonitor/test_run.py",
    "gitmonitor/test_snapshot.py", "gitmonitor/test_guard_hook.py",
    "gitmonitor/test_space_frontend.py",
    "reconciler/__init__.py", "reconciler/__main__.py",
    "reconciler/apply.py", "reconciler/close.py",
    "reconciler/commands.py", "reconciler/common.py",
    "reconciler/entry.py", "reconciler/gm_flush.py",
    "reconciler/hygiene.py",
    "reconciler/misc.py", "reconciler/review.py",
    "reconciler/stale_copies.py", "reconciler/mergeaudit.py",
    "reconciler/xrepo.py",
    "poolqueue.py", "selfmerge.py", "store.py", "stuckloop.py",
    "teamgraph.py", "teamlib.py", "render.py", "teamsession.py")

# 快照额外件：gh.entity 惰性载入的 clerk 子件（现无额外件）。
SNAPSHOT_EXTRA_FILES = ()

SNAPSHOT_ENV = "TEAM_EXEC_SNAPSHOT"
ORIGIN_ENV = "TEAM_EXEC_ORIGIN"
_COPY_ATTEMPTS = 5


def _sha256_file(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def _team_ver_of(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            m = re.search(r'^TEAM_VER\s*=\s*"(v\d+)"', f.read(), re.M)
        return m.group(1) if m else "未知"
    except OSError:
        return "未知"


def executing_copy_check(exec_dir, clone):
    """执行副本与正本一致性判据（ops#511 唯一实现）：放行返回
    None；不一致返回响亮失败信息。正本尚未建克隆无可比对，
    放行。"""
    exec_dir = os.path.realpath(exec_dir)
    clone = os.path.realpath(clone)
    if exec_dir == clone:
        return None
    if not os.path.isfile(os.path.join(clone, "team")):
        return None
    diffs = [n for n in SELFCHECK_FILES
             if _sha256_file(os.path.join(exec_dir, n))
             != _sha256_file(os.path.join(clone, n))]
    if not diffs:
        return None
    exec_team = os.path.join(exec_dir, "team")
    clone_team = os.path.join(clone, "team")
    return (f"error: 正在执行的 team 不是正本克隆的版本，"
            f"拒绝静默跑旧代码（ops#511）\n"
            f"  执行副本：{exec_team}（{_team_ver_of(exec_team)}）\n"
            f"  正本克隆：{clone_team}（{_team_ver_of(clone_team)}，"
            f"TEAM_CLONE={clone}）\n"
            f"  不一致文件：{'、'.join(diffs)}\n"
            f"  正解：改从正本调用 python3 {clone_team} <命令>；"
            f"或设 TEAM_CLONE={exec_dir} 使本副本成为正本"
            f"（将被 fetch+reset 对齐 origin/main）")


def _resolve_module(origin, dotted):
    """点分模块名 → origin 内存在的相对文件集（含沿途包
    __init__）；不存在返回空集（外部/缺件不造错误）。"""
    parts = [p for p in dotted.split(".") if p]
    out = []
    for i in range(1, len(parts) + 1):
        base = "/".join(parts[:i])
        for cand in (base + ".py", base + "/__init__.py"):
            if os.path.isfile(os.path.join(origin, cand)):
                out.append(cand)
    return out


def _imports_of(origin, rel):
    """AST 解析 rel 的本地导入目标文件集：绝对/相对 import、
    from 包 import 子模块、importlib.import_module/__import__
    字面量。解析失败返回空集（缺件形态不变）。"""
    try:
        with open(os.path.join(origin, rel), encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError, UnicodeDecodeError):
        return set()
    # 当前文件所在包（相对导入基准）：包内文件以其目录为包，
    # 顶层文件包为空。
    pkg_parts = rel.split("/")[:-1]
    found = set()
    for node in ast.walk(tree):
        dotted_names = []
        if isinstance(node, ast.Import):
            dotted_names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = list(pkg_parts)
            if node.level:
                base = base[:len(base) - (node.level - 1)] \
                    if node.level - 1 <= len(base) else []
            else:
                base = []
            if node.module:
                base = base + node.module.split(".")
            if base:
                dotted_names.append(".".join(base))
            # from X import sub：sub 可能是子模块，一并试解析
            dotted_names += [".".join(base + [a.name])
                             for a in node.names if base]
        elif isinstance(node, ast.Call) and node.args and isinstance(
                node.args[0], ast.Constant) and isinstance(
                node.args[0].value, str):
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else \
                getattr(fn, "id", "")
            if name in ("import_module", "__import__"):
                dotted_names = [node.args[0].value.lstrip(".")]
        for dotted in dotted_names:
            found.update(_resolve_module(origin, dotted))
    return found


def _ast_import_closure(origin, seeds):
    """seeds 出发的 AST 导入闭包（传递、确定序）：登记名单
    漏登的新增同目录模块自动并入（langrules 事故
    整类），不再靠人记 SELFCHECK_FILES。"""
    seen = []
    seen_set = set()
    queue = [r for r in seeds
             if os.path.isfile(os.path.join(origin, r))]
    while queue:
        rel = queue.pop(0)
        if rel in seen_set:
            continue
        seen_set.add(rel)
        seen.append(rel)
        for dep in sorted(_imports_of(origin, rel)):
            if dep not in seen_set:
                queue.append(dep)
    return seen


def snapshot_relpaths(origin, entry_name=None):
    """快照文件清单（相对 origin）：闭包全集＋clerk 子件全集
    （gh.entity 惰性载入 clerk/gh.py、clerk/gh.py）＋开关
    文件。只收存在者；缺件由子进程 import 如实失败，与原地
    执行同形态，不在此另造错误。"""
    # 入口件本身恒入快照（doorbell 入口不在 team 导入闭包内，
    # ops#614 team→doorbell 边删除后尤其须明示，缺了 re-exec
    # 找不到入口件）。
    rels = list(SELFCHECK_FILES) + list(SNAPSHOT_EXTRA_FILES)
    if entry_name and entry_name not in rels:
        rels.append(entry_name)
    clerk_dir = os.path.join(origin, "clerk")
    try:
        rels += ["clerk/" + n for n in sorted(os.listdir(clerk_dir))
                 if n.endswith(".py")]
    except OSError:
        pass
    # rules 判据包（ops#639 关单单函数）：derive/team 导入
    # rules.close，快照缺包文件子进程 import 即失败，整包同抄。
    for pkg in ("rules", "reconciler"):
        pkg_dir = os.path.join(origin, pkg)
        try:
            rels += [pkg + "/" + n for n in sorted(os.listdir(pkg_dir))
                     if n.endswith(".py")
                     and pkg + "/" + n not in rels]
        except OSError:
            pass
    # 登记名单 ∪ AST 导入闭包：名单漏登的新增本地
    # 模块（schema→langrules 形态）运行期自动并入快照；名单
    # 本身仍由 team_selfcheck_test 钉死供野副本判据用。
    for rel in _ast_import_closure(origin, rels):
        if rel not in rels:
            rels.append(rel)
    return [r for r in rels
            if os.path.isfile(os.path.join(origin, r))]


def make_snapshot(origin, entry_name=None):
    """把执行闭包快照到临时目录并复核源未在拷贝中途变化；
    返回快照目录。源持续变化（并发 reset 未停）重试上限后
    抛 RuntimeError 响亮失败。"""
    origin = os.path.realpath(origin)
    for _attempt in range(_COPY_ATTEMPTS):
        snap = tempfile.mkdtemp(prefix="team-exec-")
        try:
            rels = snapshot_relpaths(origin, entry_name)
            for rel in rels:
                dst = os.path.join(snap, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(os.path.join(origin, rel), dst)
            # 复核：拷贝期间源被 reset 换过任一文件（或文件集
            # 变化）即整份重拷，混载不从拷贝窗漏入。
            if snapshot_relpaths(origin, entry_name) == rels and all(
                    _sha256_file(os.path.join(origin, r))
                    == _sha256_file(os.path.join(snap, r))
                    for r in rels):
                return snap
        except Exception:
            shutil.rmtree(snap, ignore_errors=True)
            raise
        shutil.rmtree(snap, ignore_errors=True)
        time.sleep(0.05)
    raise RuntimeError(
        "执行件快照拷贝期间源文件持续变化（并发 reset 未停），"
        "拒绝跑可能混载的代码（by940528-sudo/muse-ops#524）；"
        "稍后重跑")


# 只读命令（help/show/find 等，ops#591）：不受启动版本自检
# （野副本护栏）拦截——只读不写板，旧副本读数至多陈旧、不得
# 连 help 都打不开。写命令护栏不变。判据单点在此，team 入口
# 同调（team.READONLY_CMDS 引本表）。
READONLY_CMDS = ("help", "--help", "-h", "show", "find", "chain",
                 "load", "stuck", "quota", "doctor")


def _command_of(argv):
    """剥前置全局 flag 对后取子命令 token（与 team 入口同口径）。"""
    args = list(argv)
    i = 0
    while i < len(args):
        tok = args[i].split("=", 1)[0]
        if tok in ("--as", "--used-pct", "--quota-rem", "--reset-at"):
            i += 1 if "=" in args[i] else 2
        else:
            break
    return args[i] if i < len(args) else ""


def is_readonly_invocation(argv):
    """本次调用是否只读：子命令在 READONLY_CMDS，或 flag 位带
    --help/-h（值位不算：紧跟在 --flag 之后的是值）。"""
    if _command_of(argv) in READONLY_CMDS:
        return True
    prev = ""
    for tok in argv:
        if tok == "--":
            break
        if tok in ("--help", "-h") and not prev.startswith("--"):
            return True
        prev = tok
    return False


def should_snapshot(argv, environ=None):
    """是否走快照：已在快照子进程内或显式关闭时不走；doctor
    是诊断入口不走（版本环须看原执行目录）。命令判定与
    team.bai0 同口径剥 --as/额度自报 flag 对。"""
    env = os.environ if environ is None else environ
    if flags.get("TEAM_EXEC_SNAPSHOT", env) in ("0", "1"):
        return False
    args = list(argv)
    for flag in ("--as", "--used-pct", "--quota-rem", "--reset-at"):
        if flag in args:
            i = args.index(flag)
            del args[i:i + 2]
    return not args or args[0] != "doctor"


def reexec(entry_path, argv, clone=None):
    """快照后从快照 re-exec 入口件，返回子进程退出码；不走
    快照时返回 None（调用方原地继续）。clone 非空时先做野
    副本自检（ops#511），不一致打印并返回 1，不快照。"""
    if not should_snapshot(argv):
        return None
    origin = os.path.realpath(os.path.dirname(
        os.path.abspath(entry_path)))
    if clone and not is_readonly_invocation(argv):
        bad = executing_copy_check(origin, clone)
        if bad:
            print(bad, file=sys.stderr)
            return 1
    try:
        snap = make_snapshot(origin, os.path.basename(entry_path))
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    env = dict(os.environ)
    env[SNAPSHOT_ENV] = "1"
    env[ORIGIN_ENV] = origin
    # REST 打点账本原落执行目录旁（gh.transport 缺省口径）；
    # 快照是临时目录，明示回原目录防账本随快照销毁丢失。
    env.setdefault("TEAM_REST_COUNT_FILE",
                   os.path.join(origin, ".gm-ledger.json"))
    entry = os.path.join(snap, os.path.basename(entry_path))
    try:
        return subprocess.run(
            [sys.executable, entry] + list(argv), env=env).returncode
    except KeyboardInterrupt:
        return 130
    finally:
        shutil.rmtree(snap, ignore_errors=True)
