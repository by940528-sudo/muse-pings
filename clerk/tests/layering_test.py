"""分层依赖 lint（ops#608 方案§6 R0 基线）。

层序：0 传输 -> 1 事实 -> 2 判据 -> 3 呈现 -> 4 命令。
下层不依赖上层。存量上行边逐条登记在 KNOWN_VIOLATIONS：新增
上行边（登记外，含动态加载）使测试变红；修掉一条必须同批从
登记表删掉，登记表留有已消失的边也变红——登记表只许缩、不许
烂（EXP-0014：钉基线集合、不比总数，前提是基线集合完整，故
静态 import 与动态加载两条通道都检）。
语义越界边（同层/向下但职责越界）无层序判据可机械定义「同
类」，只登记在 KNOWN_SEMANTIC_EDGES 并做缩表执法（登记边消失
必须同批删行）；新增语义边不由本 lint 拦红，靠审查对照 docs
分层清单——不宣称机械拦截。
检测放测试里（方案§2），生产代码不为此加判断。
"""
import ast
import os
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

LAYER = {
    # 0 传输层：REST/打点/凭据通道
     "mech": 0, "flags": 0,  # 开关登记入口（ops#645），无上行依赖
    "execsnap": 0, "store": 0, "gh.transport": 0,
    # 1 事实层：板面/world/GitHub 事实的唯一读法（gh 读模型
    # 一层；gh.transport 传输子模块登记 0 层，ops#649；
    # localfacts 成员零 REST 本地事实层 ops#651）
    "gh": 1, "localfacts": 1, "connector_gh": 1, "connector_tripwire": 1,
    "orgfacts": 1,  # 组织仓 ref 状态发布/消费面
    "worldio": 1, "bookkeep": 1, "schema": 1, "archiveio": 1,
    "boardio": 1,  # 活板孤儿分支读法
    "langrules": 1,  # 语言规矩单点（schema 转出）
    "reststamp": 1,  # 戳尾 REST 打点行形状单点（schema 转出）
    "reporeg": 1,  # 仓注册表 owner/auth 单点（schema 转出）
    "teamsession": 1,  # 本机稳定会话号（只依赖 flags）
    # 2 判据层：判据单点
    "teamlib": 2, "derive": 2, "predicates": 2, "scans": 2,
    "wholeskip": 2, "boardactivity": 2,
    "inbox": 2, "close": 2,  # rules/close.py 关单判据包（by940528-sudo/muse-ops#639）
    "lease": 2,  # rules/lease.py 租约判读单函数（ops#655）
    "reviewhold": 2,  # rules/reviewhold.py 挂起续审判据（板行 4767）
    "mergeboard": 2,  # rules/mergeboard.py 合入板行/登记面派生门
    "checksready": 2,  # rules/checksready.py checks 替代核实判据分部
    "harddep": 2,  # rules/harddep.py 硬依赖下游改挂义务派生
    "registry": 2,  # rules/registry.py 规则注册表（纯数据，无依赖）
    "command": 2,  # rules/command.py 命令评论/CLI 共用 guard（ops#657）
    "teamgraph": 2, "policy": 2,  # rules/policy.py 阈值单点（ops#661）
    "stuckloop": 2,  # 卡死判定/豁免门/检查者规范单点（ops#692）
    "mergegate": 2,  # 合入门判据（只依赖事实层）
    "selfmerge": 2,  # 解冲突自合判据单点
    "poolqueue": 2,  # pool 队列容量聚合判读（只依赖判据层）
    "quota": 2,  # rules/quota.py 周用量额度判据单点
    # 3 呈现层：只呈现不判读
    "render": 3, "patrol": 3,
    # 4 命令层：只解析与调度
    "team": 4, "cli": 4, "doorbell": 4, "worldbuild": 4, "longrun_template": 4,
    "thin_shell": 4,  # 薄壳装载命令（ops#692 板行 5253，无仓内模块依赖）
    "worldrun": 4, "common": 4, "review": 4, "hygiene": 4,
    "commands": 4, "misc": 4, "xrepo": 4, "apply": 4, "entry": 4,
    "stale_copies": 4,  # reconciler 已归档副本清理 mixin
    "gm_flush": 4,  # reconciler gm 归因统一发射入口（只调度 emit_gm）
    "mergeaudit": 4,  # reconciler 已合入 PR verdict 链对账（命令层）
}

# 存量上行边：R2（ops#610）已清事实层 8 条静态边与动态边
# schema->team、gh.entity->gh.xrepo；R4（ops#612）清最后一条
# gh.entity->clerk：verdict/返工/机读行文本解析下沉事实层 schema，
# gh.entity 直引 schema、不再动态加载文员命令入口。登记表清零，
# 新增任一上行边即红。
KNOWN_VIOLATIONS = set()

# 同层/向下但语义越界的具名边：构建调呈现、巡查借呈现层判读、
# 命令入口互调。仅登记+缩表执法（见文件头）：修掉同批删行；
# 新增同类边本 lint 不拦红，审查时对照 docs 清单登记。
# worldbuild->wakebrief/metrics_daily 已由 R2 删除（relay 判据
# 下沉 teamlib、攒页呈现时现算、每日页命令层注入）；
# patrol->teamquery 已由 R5 删除（ops#613）；team->doorbell
# 已由 R6 删除（ops#614：收件箱判读面下沉判据层 inbox、
# claimable_pool 归位 teamlib）。语义越界登记表清零。
KNOWN_SEMANTIC_EDGES = set()

# 按路径动态加载模块的调用：第二位置参数为路径表达式。
_PATH_LOADERS = {"SourceFileLoader", "spec_from_file_location"}
# 按点分名动态加载的调用：第一位置参数为模块名字符串。
_NAME_LOADERS = {"import_module", "__import__"}


def _module_from_dotted(name):
    """点分模块名归一到登记模块：clerk.gh.xrepo -> gh.xrepo。"""
    if name in LAYER:
        return name
    parts = name.split(".")
    if parts[-1] in LAYER:
        return parts[-1]
    if parts[0] in LAYER:
        return parts[0]
    return None


def _static_path(expr):
    """路径表达式的静态部分：字符串常量、os.path.join 常量段、
    常量拼接。非常量段以空段占位，只保留可判定的尾部形态；
    完全不可判定时返回 None。"""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute) \
            and expr.func.attr == "join":
        parts = [_static_path(arg) for arg in expr.args]
        if all(part is None for part in parts):
            return None
        return "/".join(part or "" for part in parts)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        left, right = _static_path(expr.left), _static_path(expr.right)
        if left is None and right is None:
            return None
        return (left or "") + (right or "")
    return None


def _module_from_path(path):
    """路径常量归一模块名：clerk/clerk.py -> clerk、team -> team。"""
    if not path:
        return None
    base = os.path.basename(path.rstrip("/"))
    if base.endswith(".py"):
        base = base[:-3]
    return base if base in LAYER else None


def _call_name(node):
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


def _loader_path_arg(node):
    """loader 调用里的路径实参节点；非 loader 调用返回 None。"""
    if _call_name(node) not in _PATH_LOADERS:
        return None
    for kw in node.keywords:
        if kw.arg in ("path", "location"):
            return kw.value
    return node.args[1] if len(node.args) > 1 else None


def _wrapper_path_params(tree):
    """本地包装函数：函数体把某参数透传进 loader 路径位（如
    gh._load(name, relpath)），则该参数位是路径位；调用点
    的对应实参按路径常量解析。包装调包装迭代到不动点。"""
    funcs = {node.name: node for node in ast.walk(tree)
             if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    wrappers = {}
    changed = True
    while changed:
        changed = False
        for name, fn in funcs.items():
            params = [arg.arg for arg in fn.args.posonlyargs + fn.args.args]
            for node in ast.walk(fn):
                if not isinstance(node, ast.Call):
                    continue
                arg = _loader_path_arg(node)
                if arg is None and _call_name(node) in wrappers:
                    idx = wrappers[_call_name(node)]
                    arg = node.args[idx] if len(node.args) > idx else None
                used = [sub.id for sub in ast.walk(arg)
                        if isinstance(sub, ast.Name)] if arg else []
                for pname in used:
                    if pname not in params:
                        continue
                    idx = params.index(pname)
                    if wrappers.get(name) != idx:
                        wrappers[name] = idx
                        changed = True
    return wrappers


def _dynamic_targets(tree):
    """文件内动态加载的目标模块集（loader 直调、本地包装透传、
    import_module/__import__ 点分名）。"""
    wrappers = _wrapper_path_params(tree)
    targets = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node)
        arg = _loader_path_arg(node)
        if arg is None and name in wrappers:
            idx = wrappers[name]
            arg = node.args[idx] if len(node.args) > idx else None
        if arg is not None:
            mod = _module_from_path(_static_path(arg))
            if mod:
                targets.add(mod)
        elif name in _NAME_LOADERS and node.args:
            arg0 = node.args[0]
            if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                mod = _module_from_dotted(arg0.value)
                if mod:
                    targets.add(mod)
    return targets


def local_imports():
    files = ["team"] + [f for f in os.listdir(ROOT) if f.endswith(".py")]
    files += ["clerk/" + f for f in os.listdir(os.path.join(ROOT, "clerk"))
              if f.endswith(".py")]
    files += ["gh/" + f for f in os.listdir(os.path.join(ROOT, "gh"))
              if f.endswith(".py")]
    files += ["rules/" + f for f in os.listdir(os.path.join(ROOT, "rules"))
              if f.endswith(".py") and f != "__init__.py"]
    files += ["reconciler/" + f
              for f in os.listdir(os.path.join(ROOT, "reconciler"))
              if f.endswith(".py") and f not in ("__init__.py", "__main__.py")]
    edges = set()
    for rel in files:
        mod = "gh.transport" if rel == "gh/transport.py" else \
            "gh" if rel.startswith("gh/") else \
            os.path.splitext(os.path.basename(rel))[0]
        with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    target = _module_from_dotted(alias.name)
                    if target:
                        names.add(target)
            elif isinstance(node, ast.ImportFrom):
                if node.level and mod in ("gh", "gh.transport"):
                    # gh 包内相对导入（from . import xrepo 等）是包内
                    # 子模块，不是同名 reconciler.xrepo（ops#653 搬家
                    # 后同名撞车）：归一到 gh 本身，自边过滤。
                    names.add("gh")
                    continue
                if node.module:
                    target = _module_from_dotted(node.module)
                    if target:
                        names.add(target)
                if node.module in (None, "clerk"):
                    for alias in node.names:
                        if alias.name in LAYER:
                            names.add(alias.name)
                if node.module == "gh":
                    for alias in node.names:
                        dotted = f"gh.{alias.name}"
                        if dotted in LAYER:
                            names.discard("gh")
                            names.add(dotted)
        names |= _dynamic_targets(tree)
        for name in names:
            if name != mod:
                edges.add((mod, name))
    return edges


class LayeringTest(unittest.TestCase):
    def test_every_module_has_a_layer(self):
        files = [f for f in os.listdir(ROOT) if f.endswith(".py")]
        files += [f for f in os.listdir(os.path.join(ROOT, "clerk"))
                  if f.endswith(".py")]
        files += [f for f in os.listdir(os.path.join(ROOT, "rules"))
                  if f.endswith(".py") and f != "__init__.py"]
        files += [f for f in os.listdir(os.path.join(ROOT, "reconciler"))
                  if f.endswith(".py")
                  and f not in ("__init__.py", "__main__.py")]
        mods = {os.path.splitext(f)[0] for f in files} | {"team", "gh", "gh.transport"}
        self.assertEqual(set(LAYER), mods,
                         "LAYER 键集须与模块集相等：新模块先登记层级"
                         "（spec 分层清单），已删模块同批删登记行")

    def test_no_new_upward_edges(self):
        upward = {(a, b) for a, b in local_imports()
                  if LAYER[b] > LAYER[a]}
        self.assertEqual(upward - KNOWN_VIOLATIONS, set(),
                         "新增下层依赖上层（含动态加载）："
                         "判据/事实先找现有单点")
        self.assertEqual(KNOWN_VIOLATIONS - upward, set(),
                         "违规已修掉：同批从 KNOWN_VIOLATIONS 删行")

    def test_rest_single_point(self):
        # ops#609 R1：REST 直调（urllib.request / api.github.com）
        # 只许传输层 gh.transport 一处实现；其余登记模块上层
        # 只调登记接口。跨仓 CI 两脚本正本在 muse-ops、本仓副本
        # 已删（ops#660），不在扫描集；原 Actions shell curl 例外
        # clerk-token-probe/forwarder-template 已按
        # by940528-sudo/muse-ops#641 删除。
        files = ["team"] + [
            f for f in os.listdir(ROOT) if f.endswith(".py")]
        files += ["clerk/" + f for f in os.listdir(
            os.path.join(ROOT, "clerk")) if f.endswith(".py")]
        files += ["gh/" + f for f in os.listdir(
            os.path.join(ROOT, "gh")) if f.endswith(".py")]
        files += ["rules/" + f for f in os.listdir(
            os.path.join(ROOT, "rules")) if f.endswith(".py")]
        files += ["reconciler/" + f for f in os.listdir(
            os.path.join(ROOT, "reconciler")) if f.endswith(".py")]
        offenders = []
        for rel in files:
            if rel == "gh/transport.py":
                continue
            with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
                src = fh.read()
            if "urllib.request" in src or "api.github.com" in src:
                offenders.append(rel)
        self.assertEqual(offenders, [],
                         "REST 直调只剩传输层一处：上层调 "
                         "gh.transport 登记接口")

    def test_no_vendored_ci_scripts_or_design_docs(self):
        # ops#660：跨仓 CI 两脚本与设计文档正本在 muse-ops
        # （.github/scripts/ 与 spec/参考层/），本仓不留副本，
        # 防 vendored 同步负担与第二份源头回潮。
        for rel in (".github/scripts/cross-repo-ci-lint.py",
                    ".github/scripts/cross-repo-ci-poll.py",
                    "docs/工具重构-分层与判据单点清单.md",
                    "team-query-design.md"):
            self.assertFalse(os.path.exists(os.path.join(ROOT, rel)),
                             f"{rel} 正本在 muse-ops，本仓不留副本")

    def test_presentation_layer_no_judgment(self):
        # R5（ops#613）：呈现层只呈现不判读——render
        # 不得定义 findings 判读/巡查冷却，不得自设阈值/src 前缀
        # 常量（只调 teamgraph/teamlib 单点）；patrol 不得 import
        # teamquery。检测放测试，生产代码不为此加判断（方案§2）。
        for rel in ("render.py",):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef):
                    self.assertFalse(
                        node.name.endswith("_findings")
                        or node.name == "_patrol_cooled",
                        f"{rel}:{node.name} 判读实现应归位判据层"
                        "（teamgraph.stuck_findings）")
                if isinstance(node, ast.Assign):
                    for tgt in node.targets:
                        if isinstance(tgt, ast.Name):
                            self.assertFalse(
                                tgt.id.endswith(
                                    ("_SEC", "_SRC_PREFIX")),
                                f"{rel}:{tgt.id} 阈值/前缀常量应只"
                                "在判据单点定义")
        self.assertNotIn(("patrol", "render"), local_imports())

    def test_semantic_edges_registered(self):
        # 仅缩表执法：登记边消失必须同批删行；新增语义边不拦红。
        edges = local_imports()
        self.assertEqual(KNOWN_SEMANTIC_EDGES - edges, set(),
                         "语义越界边已修掉：同批从登记表删行")

    def test_command_layer_no_alias_or_history(self):
        # ops#614 R6：命令层（team/doorbell）兼容别名/纯转调包装与
        # 版本沿革清零的机械守卫（整类覆盖，不靠人工 grep）：
        # 1) 顶层不得有 `X = <下层模块>.X` 同名别名赋值；
        # 2) 顶层函数体不得只剩单句转调下层同名函数（形状适配/
        #    缺省绑定等有自身逻辑者不在此列）；
        # 3) TEAM_VER/DOORBELL_VER 行尾变更日志只留当前版一条
        #    （沿革在 git 历史），文件头 docstring 不含旧版条目。
        import re as _re
        lower = {"teamlib", "schema", "derive", "inbox", "execsnap",
                 "teamgraph", "render"}
        for rel, ver_name in (("team", "TEAM_VER"),
                              ("doorbell.py", "DOORBELL_VER")):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
                src = fh.read()
            tree = ast.parse(src)
            for node in tree.body:
                if isinstance(node, ast.Assign) and isinstance(
                        node.value, ast.Attribute) and isinstance(
                        node.value.value, ast.Name) and \
                        node.value.value.id in lower and any(
                        isinstance(tg, ast.Name)
                        and tg.id == node.value.attr
                        for tg in node.targets):
                    self.fail(f"{rel}:{node.lineno} 同名别名赋值 "
                              f"{node.value.attr}：直引正本")
                if isinstance(node, ast.FunctionDef):
                    body = [x for x in node.body if not (
                        isinstance(x, ast.Expr) and isinstance(
                            x.value, ast.Constant))]
                    if len(body) == 1 and isinstance(
                            body[0], ast.Return) and isinstance(
                            body[0].value, ast.Call) and isinstance(
                            body[0].value.func, ast.Attribute) and \
                            isinstance(body[0].value.func.value,
                                       ast.Name) and \
                            body[0].value.func.value.id in lower and \
                            body[0].value.func.attr == node.name and \
                            [ast.unparse(a) for a in
                             body[0].value.args] == [
                                a.arg for a in node.args.args] and \
                            not body[0].value.keywords:
                        self.fail(f"{rel}:{node.lineno} 纯转调包装 "
                                  f"{node.name}：调用点直引正本")
            m = _re.search(rf'^{ver_name} = "([^"]+)"\s*#(.*)$',
                           src, _re.M)
            self.assertIsNotNone(m, f"{rel} 缺 {ver_name} 定义行")
            cur = m.group(1)
            marks = _re.findall(r"(?:v|doorbell-)(\d+)＝", m.group(2))
            self.assertEqual(
                len(marks), 1,
                f"{rel} {ver_name} 变更日志只留当前版一条，"
                f"现 {len(marks)} 条（沿革在 git 历史）")
            doc = ast.get_docstring(tree) or ""
            self.assertNotIn("沿革", doc.replace("版本沿革在 git 历史", "")
                             .replace("不进 help 与文件头", ""))
            self.assertIsNone(
                _re.search(r"\bv\d+ 起", doc),
                f"{rel} 文件头含旧版说明条目：沿革清零")


if __name__ == "__main__":
    unittest.main(verbosity=2)
