#!/usr/bin/env python3
"""flags — 开关统一登记入口（by940528-sudo/muse-ops#645，
终稿第 11 条）。

env／仓内文件／workflow input 三种开关形态收进本登记表：
每开关登记默认值、负责规则、引入日与到期日，读取一律经
flags.get(name)，散落 os.environ 直读由 --check 机械拦截
（登记表外直读报红；凭据／身份／平台注入类在 EXEMPT 明示
豁免理由，不进登记表）。

到期规则：kind=expiring 的开关到期日距引入日 ≤14 天（参考值
落地口径）；到期未删 --check 报红，处置只有两条——删除开关
及旁路，或举证在用后改 kind=permanent/internal 并写明负责
规则续登记。permanent/internal/workflow-input 无到期日，
但负责规则必须写明谁在用、为何常设；无消费者即删
（EXP-0004），不许以「之后可能有用」续命。

存量开关引入日不可考，introduced 记登记日 2026-12-19
（D8 查证时点，by940528-sudo/muse-ops#644）；新开关
introduced 写真实引入日。三个已定死文件开关已由
by940528-sudo/muse-ops#638 删除，不登记。

兼容登记（by940528-sudo/muse-ops#662，终稿第 35 条）：
为旧戳格式保留的兼容解析逐项登记 COMPAT_REGISTRY，
每项写明可删阈值（活跃戳最低 schema_ver 达此值即
可删）与删除面。--check 读 origin/stamps 活跃戳水位，
达标未删报红逼删；无活跃戳/读不到 stamps 分支不判
达标（未知不冒充达标），夹具注入 stamps 同口径断言。
"""
import argparse
import ast
import datetime
import os
import re
import subprocess
import sys
import time

# name -> (kind, default, 负责规则, introduced, expires)
# kind: permanent=常设在用 internal=代码内部注入非人工开关
#       expiring=到期删或举证续登记 workflow-input=workflow 入口
REGISTRY = {
    # ---- 常设在用（D8 查证有设置者证据） ----
    "TEAM_CLONE": ("permanent", "",
                   "各机 team-next 任务正文恒置克隆路径",
                   "2026-12-19", None),
    "GITMONITOR_CONFIG": ("permanent", "",
                          "gitmonitor 宿主配置路径覆写"
                          "（deploy 脚本与 install.sh 共用），"
                          "未置读 ~/.config/gitmonitor/config.json",
                          "2026-12-24", None),
    "GITMONITOR_DATA_DIR": ("permanent", "",
                            "gitmonitor 数据目录覆写，未置读"
                            "配置 data_dir 再回缺省路径",
                            "2026-12-24", None),
    "GITMONITOR_SPACE_DIR": ("permanent", "",
                             "gitmonitor 空间目录覆写，未置读"
                             "配置 space_dir 再回缺省路径",
                             "2026-12-24", None),
    "CLERK_MODE": ("permanent", "dry-run",
                   "reconcile.yml 由 inputs.mode 注入、自动轮缺省 live；"
                   "本地缺省 dry-run 防误写",
                   "2026-12-19", None),
    "CLERK_LIVE_ENABLE": ("permanent", "",
                          "reconcile.yml 恒置 1 放行 live 实写（转正门）",
                          "2026-12-19", None),
    # ---- workflow input（与 env 同表登记） ----
    "inputs.mode (reconcile.yml)": (
        "workflow-input", "dry-run",
        "手动 dispatch 选 reconcile 模式：dry-run 文员只读"
        "＋world 只算不发布，live 文员实写＋world 发布"
        "（ops#654 两 workflow 合成单 mode）",
        "2026-12-19", None),
    # ---- 内部注入（非人工开关，免到期） ----
    "TEAM_EXEC_ORIGIN": ("internal", "",
                         "execsnap 快照子进程内部注入原目录",
                         "2026-12-19", None),
    "TEAM_REST_COUNT_FILE": ("internal", "",
                             "gh.transport/execsnap 内部钉账本路径",
                             "2026-12-19", None),
    "TEAM_GM_ACTOR": ("internal", "",
                      "reconcile.yml 按进程注入 gm 归因 actor"
                      "（clerk/patrol/world）；"
                      "未置时 segment 键保持旧三段形态",
                      "2026-12-22", None),
    # ---- 到期类：D8 未核清（他机任务正文不可见）或回滚面，
    # 登记默认到期 2027-01-02（登记日+14 天）；到期未删 CI
    # 报红，届时删开关或举证在用续登记 ----
    "TEAM_EXEC_SNAPSHOT": ("expiring", "",
                           "=1 内部注入标记快照子进程；=0 关闭"
                           "快照回滚面 D8 未核清，到期删 =0 面"
                           "或举证续登记",
                           "2026-12-19", "2027-01-02"),
    "TEAM_WAKE_BRIEF": ("expiring", "",
                        "=full 回滚唤醒简报全文，D8 未核清",
                        "2026-12-19", "2027-01-02"),
    "TEAM_FILE_READ_WARN": ("expiring", "15",
                            "connector_gh 文件读绊线警告阈值，"
                            "D8 未核清",
                            "2026-12-19", "2027-01-02"),
    "TEAM_FILE_READ_BLOCK": ("expiring", "40",
                             "connector_gh 文件读绊线阻断阈值，"
                             "D8 未核清",
                             "2026-12-19", "2027-01-02"),
    "TEAM_FILE_READ_STATE": ("expiring", "",
                             "connector_gh 绊线状态文件覆盖，"
                             "D8 未核清",
                             "2026-12-19", "2027-01-02"),
    "TEAM_FILE_WRITE_WARN": ("expiring", "3",
                             "connector_gh 文件写绊线警告阈值"
                             "（ops#674），D8 未核清",
                             "2026-12-19", "2027-01-02"),
    "TEAM_FILE_WRITE_BLOCK": ("expiring", "10",
                              "connector_gh 文件写绊线阻断阈值"
                              "（ops#674），D8 未核清",
                              "2026-12-19", "2027-01-02"),
    "TEAM_CONNECTOR_AUTO_INSTALL": (
        "expiring", "",
        "=0 关连接器垫片自动安装，D8 未核清",
        "2026-12-19", "2027-01-02"),
    "TEAM_LANG_EXEMPT": (
        "permanent", "",
        "=1 组织仓语言门显式豁免（ops#863 引用原文/代码等正当"
        "情形），使用时连接器输出留痕",
        "2026-12-22", None),
    "TEAM_GH_CONNECTOR": (
        "internal", "",
        "连接器垫片注入连接名（custom.github 缺省，组织仓垫片"
        "注入 custom.github-tssl，ops#863）",
        "2026-12-22", None),
    "CONNECTOR_GH_TSSL_PATH": (
        "permanent", "",
        "组织仓连接器 gh.py 路径覆盖（ops#863 doctor 维持面）",
        "2026-12-22", None),
    "TEAM_LEASE_SEC": ("expiring", "3600",
                       "doing 租约调参，D8 未核清",
                       "2026-12-19", "2027-01-02"),
    "TEAM_DISPATCH_CAP_SEC": ("expiring", "21600",
                              "派单标记保护上限调参，D8 未核清",
                              "2026-12-19", "2027-01-02"),
    "TEAM_STUCK_BUDGET_SEC": ("expiring", "55",
                              "team stuck 预算调参，D8 未核清",
                              "2026-12-19", "2027-01-02"),
    "TEAM_REPO_CACHE": ("expiring", "~/workspace/repo-cache",
                        "connector_gh 整仓缓存根覆盖，D8 未核清",
                        "2026-12-19", "2027-01-02"),
    "TEAM_SESSION_FILE": ("expiring", "~/.team-session",
                          "稳定会话文件覆盖，D8 未核清",
                          "2026-12-19", "2027-01-02"),
    "TEAM_TASK_BODY_FILE": ("expiring", "",
                            "doctor 模板环读各机正文导出件，"
                            "D8 未核清（疑似多数机未置）",
                            "2026-12-19", "2027-01-02"),
    "TEAM_HOOKS_MANIFEST": ("expiring", "",
                            "doctor 钩子环读清单，D8 未核清",
                            "2026-12-19", "2027-01-02"),
    "CONNECTOR_GH_PATH": ("expiring", "",
                          "连接器 gh.py 路径覆盖，D8 未核清",
                          "2026-12-19", "2027-01-02"),
    "TEAM_USED_PCT": ("expiring", "",
                      "用量上报 env 入口，D8 未核清",
                      "2026-12-19", "2027-01-02"),
    "TEAM_QUOTA_REM": ("expiring", "",
                       "用量上报 env 入口，D8 未核清",
                       "2026-12-19", "2027-01-02"),
    "TEAM_RESET_AT": ("expiring", "",
                      "用量上报 env 入口，D8 未核清",
                      "2026-12-19", "2027-01-02"),
    "GH_API_TRANSPORT": ("expiring", "token",
                         "cross-repo-ci-poll 本地调试 surrogate "
                         "面，workflow 无设置者（D8 无人在用），"
                         "到期删或举证续登记",
                         "2026-12-19", "2027-01-02"),
}

# 非行为开关豁免：凭据／身份／平台注入。直读只许出现在此表
# 名下；新增豁免须写明理由，行为开关不得借豁免绕登记。
EXEMPT = {
    "TEAM_AUTH": "凭据形态选择（surrogate/file/env），非行为开关",
    "TEAM_USER": "成员身份",
    "TEAM_SESSION": "会话身份（holder 判读）",
    "CLERK_GH_TOKEN": "凭据",
    "GH_TOKEN": "凭据",
    "GH_BOARD_TOKEN": "凭据",
    "GITHUB_EVENT_PATH": "Actions 平台注入",
    "GITHUB_REPOSITORY": "Actions 平台注入",
    "GITHUB_EVENT_NAME": "Actions 平台注入",
    "GIT_AUTHOR_NAME": "git 提交身份（环境已有则用）",
    "GIT_AUTHOR_EMAIL": "git 提交身份",
    "GIT_COMMITTER_NAME": "git 提交身份",
    "GIT_COMMITTER_EMAIL": "git 提交身份",
    "PATH": "操作系统平台注入（子进程 PATH 拼接），非行为开关",
}

# 动态名直读灰名单（只缩不增）：(文件, 理由)。登记表外动态
# 拼接名一律报红，此表是唯一例外，新增须审查确认非开关。
DYNAMIC_ALLOW = {
    "gh/transport.py": "TEAM_AUTH=env:<变量名> 按名取凭据值，"
                         "变量名来自凭据形态串、非开关名",
}

MAX_EXPIRY_DAYS = 14

# 兼容登记：name -> (可删阈值 schema_ver, 删除面说明)。
# 活跃戳＝戳龄 ≤ COMPAT_ACTIVE_WITHIN_SEC（成员心跳过期
# 上限随唤醒档位放宽：其余 1/2 小时、bai0 2/4.5 小时；
# 取全队上限 4.5 小时，过期戳不挡删除——其主人回来写
# 新戳即按新格式，旧字段不再产生）。
STAMP_SCHEMA_VER = 1  # 新戳格式版本；升版同批登记新兼容项
COMPAT_ACTIVE_WITHIN_SEC = 270 * 60  # 4.5 小时
# stamp-next-interval-min 兼容项已删（活跃戳最低 schema_ver
# 达阈值 1 后按逼删口径删除旧戳解析/沿用/透传，板行 5022）；
# 新兼容项随 schema 升版同批登记。
COMPAT_REGISTRY = {}


def min_active_schema_ver(stamps, now,
                          active_within=COMPAT_ACTIVE_WITHIN_SEC):
    """活跃戳最低 schema_ver；无活跃戳返回 None。
    stamps 为 {代号: parse_stamp dict}，缺 schema_ver＝0。"""
    vers = []
    for st in (stamps or {}).values():
        if not isinstance(st, dict):
            continue
        epoch = st.get("epoch")
        if not isinstance(epoch, int) or isinstance(epoch, bool):
            continue
        if now - epoch > active_within:
            continue
        ver = st.get("schema_ver")
        vers.append(ver if isinstance(ver, int)
                    and not isinstance(ver, bool) and ver > 0 else 0)
    return min(vers) if vers else None


def compat_errors(stamps, now, registry=None):
    """兼容逼删判读：活跃戳最低版本达登记阈值而兼容项
    仍登记，逐项报红（删除兼容代码并删登记行后消红）。"""
    reg = COMPAT_REGISTRY if registry is None else registry
    low = min_active_schema_ver(stamps, now)
    if low is None:
        return []
    return [f"兼容 {name} 已可删（活跃戳最低 schema_ver={low} "
            f"≥ 阈值 {threshold}）未删——删除：{surface}；"
            "同批删 COMPAT_REGISTRY 登记行"
            for name, (threshold, surface) in sorted(reg.items())
            if low >= threshold]


def _live_stamps(root):
    """读 origin/stamps 分支活跃戳原文 -> {代号: {epoch,
    schema_ver}}；分支/文件读不到返回 None（不判达标）。
    只解析首行 epoch 与 schema_ver 行，不 import schema
    （schema 依赖本模块，防环）。"""
    def git(*args):
        return subprocess.run(["git", "-C", root] + list(args),
                              capture_output=True, text=True,
                              timeout=60)
    try:
        r = git("ls-tree", "--name-only", "origin/stamps",
                "stamps/")
        if r.returncode != 0:
            return None
        out = {}
        for path in r.stdout.splitlines():
            path = path.strip()
            if not (path.startswith("stamps/")
                    and path.endswith(".txt")):
                continue
            show = git("show", f"origin/stamps:{path}")
            if show.returncode != 0:
                continue
            lines = [l.strip() for l in show.stdout.splitlines()
                     if l.strip()]
            if not lines or not lines[0].isdigit():
                continue
            ver = 0
            for line in lines[1:]:
                if line.startswith("schema_ver:"):
                    v = line.split(":", 1)[1].strip()
                    ver = int(v) if v.isdigit() else 0
            out[path[len("stamps/"):-len(".txt")]] = {
                "epoch": int(lines[0]), "schema_ver": ver}
        return out
    except (OSError, subprocess.TimeoutExpired):
        return None


def get(name, environ=None):
    """统一开关读取：未登记名响亮 KeyError（fail-fast），
    未设置或置空返回登记默认值。"""
    if name not in REGISTRY:
        raise KeyError(f"开关未登记 flags.REGISTRY：{name!r}；"
                       "新开关先登记（默认值/负责规则/引入/"
                       "到期）再读取")
    env = os.environ if environ is None else environ
    # 空字符串视为未设置（旧 os.environ.get(X) or 默认口径）：
    # env 置空回登记默认值，默认值为空的开关不受影响。
    return env.get(name) or REGISTRY[name][1]


def _scan_files(root):
    skip_dirs = {".git", "__pycache__", "board", "board-archive",
                 "archive", "tests"}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs]
        for fn in sorted(filenames):
            if fn.endswith(".py") or fn == "team":
                yield os.path.join(dirpath, fn)


def _read_sites(path):
    """AST 扫一文件 env 直读与 flags.get 调用，产出
    (kind, name_or_None, lineno)；kind: environ/flags。"""
    with open(path, encoding="utf-8", errors="replace") as f:
        tree = ast.parse(f.read(), filename=path)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        func = node.func
        # env 直读常见拼法全覆盖（审查 pings#257 必改 1）：
        # os.environ.get/setdefault/pop、裸 environ 同三法
        # （from os import environ）、os.getenv 与裸 getenv
        # （from os import getenv）。别名赋值（env=os.environ
        # 后 env.get）不在扫描面内，靠审查兜底。
        is_environ = False
        is_flags = False
        if isinstance(func, ast.Name) and func.id == "getenv":
            is_environ = True
        elif isinstance(func, ast.Attribute):
            if func.attr == "getenv" and isinstance(
                    func.value, ast.Name) and func.value.id == "os":
                is_environ = True
            elif func.attr in ("get", "setdefault", "pop") and (
                    (isinstance(func.value, ast.Attribute)
                     and func.value.attr == "environ")
                    or (isinstance(func.value, ast.Name)
                        and func.value.id == "environ")):
                is_environ = True
            elif func.attr == "get" and isinstance(
                    func.value, ast.Name) and func.value.id == "flags":
                is_flags = True
        if not (is_environ or is_flags):
            continue
        arg = node.args[0]
        name = arg.value if isinstance(arg, ast.Constant) \
            and isinstance(arg.value, str) else None
        yield ("flags" if is_flags else "environ"), name, node.lineno
    # os.environ["X"]／裸 environ["X"] 下标直读
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) \
                and ((isinstance(node.value, ast.Attribute)
                      and node.value.attr == "environ")
                     or (isinstance(node.value, ast.Name)
                         and node.value.id == "environ")) \
                and isinstance(node.ctx, ast.Load):
            sl = node.slice
            name = sl.value if isinstance(sl, ast.Constant) \
                and isinstance(sl.value, str) else None
            yield "environ", name, node.lineno


def _shim_dynamic_lines(path, reg):
    """封装包独立运行的 flags 垫片动态读放行行号集。

    垫片是 flags.get 本身的实现（无仓根 flags.py 时兜底），
    动态名不可避免；放行条件定死：class flags 的 get 方法内，
    先有 `if <参数> not in (字面名, ...)` 白名单守卫、白名单
    全部已登记（或 EXEMPT），其后对同一参数的 env 动态读。
    无守卫、白名单含未登记名、读的不是守卫参数，一律不放行
    （照常报红）。这样同类垫片自然做对，不靠灰名单逐文件豁免。
    """
    with open(path, encoding="utf-8", errors="replace") as f:
        tree = ast.parse(f.read(), filename=path)
    allowed = set()
    for cls in ast.walk(tree):
        if not (isinstance(cls, ast.ClassDef) and cls.name == "flags"):
            continue
        for fn in cls.body:
            if not (isinstance(fn, ast.FunctionDef)
                    and fn.name == "get" and fn.args.args):
                continue
            param = fn.args.args[-1].arg
            guard_line = None
            for node in fn.body:
                if not (isinstance(node, ast.If)
                        and isinstance(node.test, ast.Compare)
                        and len(node.test.ops) == 1
                        and isinstance(node.test.ops[0], ast.NotIn)
                        and isinstance(node.test.left, ast.Name)
                        and node.test.left.id == param
                        and len(node.test.comparators) == 1
                        and isinstance(node.test.comparators[0],
                                       (ast.Tuple, ast.List, ast.Set))):
                    continue
                names = [e.value for e in
                         node.test.comparators[0].elts
                         if isinstance(e, ast.Constant)
                         and isinstance(e.value, str)]
                if (names and len(names)
                        == len(node.test.comparators[0].elts)
                        and all(n in reg or n in EXEMPT
                                for n in names)
                        and any(isinstance(s, ast.Raise)
                                for s in node.body)):
                    guard_line = node.lineno
                    break
            if guard_line is None:
                continue
            for node in ast.walk(fn):
                if (isinstance(node, ast.Call) and node.args
                        and isinstance(node.args[0], ast.Name)
                        and node.args[0].id == param
                        and node.lineno > guard_line):
                    allowed.add(node.lineno)
    return allowed


def check(root=None, today=None, registry=None,
          stamps=None, now=None):
    """登记表自洽＋到期＋直读扫描，返回错误字符串列表
    （空＝通过）。today/registry 可注入供夹具断言。"""
    root = root or os.path.dirname(os.path.abspath(__file__))
    today = today or datetime.date.today()
    if stamps is not None:
        errors_compat = compat_errors(
            stamps, int(now if now is not None else time.time()))
    else:
        errors_compat = []
    reg = REGISTRY if registry is None else registry
    errors = []
    for name, (kind, _d, rule, introduced, expires) in reg.items():
        if not rule.strip():
            errors.append(f"{name}：负责规则为空")
        try:
            intro = datetime.date.fromisoformat(introduced)
        except ValueError:
            errors.append(f"{name}：introduced 非日期 {introduced!r}")
            continue
        if kind == "expiring":
            if not expires:
                errors.append(f"{name}：expiring 缺到期日")
                continue
            exp = datetime.date.fromisoformat(expires)
            if (exp - intro).days > MAX_EXPIRY_DAYS:
                errors.append(
                    f"{name}：到期距引入 {(exp - intro).days} 天"
                    f" > {MAX_EXPIRY_DAYS} 天上限")
            if today > exp:
                errors.append(
                    f"{name}：已到期（{expires}）未删——删除开关"
                    "及旁路，或举证在用改 permanent/internal "
                    "续登记")
        elif expires is not None:
            errors.append(f"{name}：kind={kind} 不应带到期日"
                          "（到期类改 kind=expiring）")
    for path in _scan_files(root):
        rel = os.path.relpath(path, root)
        if rel == "flags.py":
            continue
        shim_lines = _shim_dynamic_lines(path, reg)
        for kind, name, lineno in _read_sites(path):
            if name is None:
                if rel not in DYNAMIC_ALLOW \
                        and lineno not in shim_lines:
                    errors.append(
                        f"{rel}:{lineno}：动态名 env 直读未登记"
                        "（改 flags.get 字面名，或进只缩灰名单"
                        "并写明非开关理由）")
            elif kind == "flags":
                if name not in reg:
                    errors.append(
                        f"{rel}:{lineno}：flags.get 未登记开关 "
                        f"{name!r}")
            elif name not in EXEMPT:
                errors.append(
                    f"{rel}:{lineno}：os.environ 直读 {name!r} "
                    "未走 flags 入口（登记后改 flags.get，"
                    "凭据/身份/平台类进 EXEMPT 写明理由）")
    # workflow input 面：inputs.<名> 须有登记条目
    wf_dir = os.path.join(root, ".github", "workflows")
    if os.path.isdir(wf_dir):
        for fn in sorted(os.listdir(wf_dir)):
            if not fn.endswith((".yml", ".yaml")):
                continue
            text = open(os.path.join(wf_dir, fn),
                        encoding="utf-8").read()
            for m in sorted(set(re.findall(r"inputs\.(\w+)", text))):
                key = f"inputs.{m} ({fn})"
                if key not in reg:
                    errors.append(
                        f".github/workflows/{fn}：workflow input "
                        f"{m!r} 未登记 flags（键 {key!r}）")
    return errors + errors_compat


def main(argv=None):
    ap = argparse.ArgumentParser(description="开关登记表检查/列示")
    ap.add_argument("--check", action="store_true",
                    help="到期＋直读扫描，有错退出 1（CI 报红）")
    ap.add_argument("--today", default=None,
                    help="注入今日日期 YYYY-MM-DD（夹具/回放）")
    ap.add_argument("--list", action="store_true", help="列登记表")
    args = ap.parse_args(argv)
    if args.list:
        for name, (kind, default, rule, intro, exp) in \
                sorted(REGISTRY.items()):
            print(f"{name}\t{kind}\tdefault={default!r}\t"
                  f"introduced={intro}\texpires={exp or '-'}\t{rule}")
    if args.check:
        today = datetime.date.fromisoformat(args.today) \
            if args.today else None
        root = os.path.dirname(os.path.abspath(__file__))
        errors = check(today=today, stamps=_live_stamps(root))
        for e in errors:
            print(f"flags-check: {e}", file=sys.stderr)
        if errors:
            print(f"flags-check: {len(errors)} 项不合登记规则",
                  file=sys.stderr)
            return 1
        print(f"flags-check: 通过（登记 {len(REGISTRY)} 项，"
              f"豁免 {len(EXEMPT)} 项）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
