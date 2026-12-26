#!/usr/bin/env python3
"""cli — team 命令注册表（终稿第 10 条，by940528-sudo/muse-ops#656）。

每条命令在注册表里一次声明 usage/example/flags/guard/mutator
与身份、额度门属性；帮助文本、入口 flag 防呆、身份门与调度
全部由注册表统一生成，命令实现只剩 guard（落盘前校验）与
mutator（经 store 写板或只读呈现）小函数。新增命令＝注册表
加一行＋写 guard/mutator，不再散落改帮助表/flag 表/调度链。
"""
import sys
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Command:
    """一条命令的全部声明。guard(ctx)->rc|None：非 None 即拒收
    不执行 mutator；mutator(ctx)->rc。identity: required=无身份
    拒、optional=只读查询可无身份。quota_guard 非空表示该命令
    受额度门约束，门判据由注册表统一持有、mutator 在落盘事务
    内经 quota_check 调用（额度判定依赖行面事实，不能在解析
    层预判）。"""
    name: str
    usage: str = ""
    example: str = ""
    value_flags: tuple = ()
    bool_flags: tuple = ()
    guard: object = None
    mutator: object = None
    identity: str = "required"
    quota_guard: object = None
    internal: bool = False
    positional: str = ""   # 位置参数形态，guard 由注册表生成


@dataclass
class Context:
    me: str
    args: list          # 清洗后参数，args[0] 为命令名
    spec: Command = None
    extra: dict = field(default_factory=dict)


GLOBAL_VALUE_FLAGS = {"--as": "as", "--used-pct": "used_pct",
                      "--quota-rem": "quota_rem",
                      "--reset-at": "reset_at"}


class Registry:
    def __init__(self, commands):
        self._by_name = {}
        for spec in commands:
            if spec.name in self._by_name:
                raise ValueError(f"命令重复登记：{spec.name}")
            if spec.mutator is None:
                raise ValueError(f"命令 {spec.name} 缺 mutator")
            if not spec.internal and not spec.usage:
                raise ValueError(f"命令 {spec.name} 缺 usage")
            self._by_name[spec.name] = spec

    def __contains__(self, name):
        return name in self._by_name

    def __getitem__(self, name):
        return self._by_name[name]

    def names(self):
        return sorted(self._by_name)

    def public_names(self):
        return sorted(n for n, s in self._by_name.items()
                      if not s.internal)

    # ---- 帮助：由注册表生成，长度/内容断言沿用 ----
    def help_text(self, cmd=None):
        if cmd and cmd in self._by_name and self._by_name[cmd].usage:
            spec = self._by_name[cmd]
            lines = ["usage: " + spec.usage]
            if spec.example:
                lines.append("示例: " + spec.example)
            return "\n".join(lines) + "\n"
        lines = [
            "team — 单表协作命令（活板在 muse-pings 仓 board/）",
            "身份缺省取本机 git 配置 user.name（baiN），克隆缺省取"
            "脚本所在克隆；显式 --as/TEAM_CLONE 优先。",
            "子命令用法（team help <子命令> 看示例）：",
        ]
        lines += ["  " + self._by_name[c].usage
                  for c in self.public_names()]
        return "\n".join(lines) + "\n"

    def print_help(self, cmd=None):
        sys.stdout.write(self.help_text(cmd))

    # ---- 入口防呆：flag 登记即注册表声明 ----
    def cli_guard(self, argv):
        """返回 (rc, args, globals)。rc 非 None＝已打印用法/错误、
        零副作用直接返回该码；rc None＝args 为清洗后参数（全局
        flag 已抽出、--flag=值已展开、-- 分隔已消费）。
        --help/-h 只在 flag 位触发，值位（如 --next --help）是值；
        未登记 flag 一律拒收，防 --help 被当标题落垃圾行。"""
        args = list(argv)
        if args and args[0] in ("help", "--help", "-h"):
            self.print_help(args[1] if len(args) > 1 else None)
            return 0, [], {}
        i = 0
        while i < len(args):
            tok = args[i].split("=", 1)[0]
            if tok in GLOBAL_VALUE_FLAGS:
                i += 1 if "=" in args[i] else 2
            else:
                break
        if i >= len(args):
            return None, args, {}
        cmd = args[i]
        if cmd in ("help", "--help", "-h"):
            self.print_help()
            return 0, [], {}
        if cmd not in self._by_name:
            # 未知命令走 unknown command 路；全局 flag 仍须抽出，
            # 否则身份门先于命令判定打印整段 help、unknown
            # command 永不可达。
            globals_ = {}
            j = 0
            while j < len(args):
                name, eq, val = args[j].partition("=")
                if name in GLOBAL_VALUE_FLAGS and (
                        eq or j + 1 < len(args)):
                    globals_[GLOBAL_VALUE_FLAGS[name]] = \
                        val if eq else args[j + 1]
                    j += 1 if eq else 2
                else:
                    j += 1
            return None, args, globals_
        spec = self._by_name[cmd]
        out, globals_ = [], {}
        j = 0
        while j < len(args):
            tok = args[j]
            if j == i:
                out.append(tok)
                j += 1
                continue
            if tok == "--":
                out.extend(args[j + 1:])
                break
            name, eq, val = tok.partition("=")
            if tok in ("--help", "-h"):
                self.print_help(cmd)
                return 0, [], {}
            if name in GLOBAL_VALUE_FLAGS or name in spec.value_flags:
                if eq:
                    value = val
                    j += 1
                elif j + 1 < len(args):
                    value = args[j + 1]
                    j += 2
                else:
                    print(f"error: {name} 缺值\nusage: "
                          + (spec.usage or f"team {cmd}"),
                          file=sys.stderr)
                    return 2, [], {}
                if name in GLOBAL_VALUE_FLAGS:
                    globals_[GLOBAL_VALUE_FLAGS[name]] = value
                else:
                    out.extend([name, value])
                continue
            if name in spec.bool_flags:
                if eq:
                    print(f"error: {name} 不带值（收到 {tok!r}）\nusage: "
                          + (spec.usage or f"team {cmd}"),
                          file=sys.stderr)
                    return 2, [], {}
                out.append(tok)
                j += 1
                continue
            if tok.startswith("-") and tok != "-":
                print(f"error: 未知 flag {tok!r}（team {cmd} 不认，"
                      "拒收不执行；标题/查询词以 - 开头用 -- 分隔）\n"
                      "usage: " + (spec.usage or f"team {cmd}"),
                      file=sys.stderr)
                return 2, [], {}
            out.append(tok)
            j += 1
        return None, out, globals_

    # ---- 身份门：由注册表 identity 声明统一生成 ----
    def identity_gate(self, me, cmd, member_shape):
        """返回拒收 rc 或 None。me 非空但代号形状非法一律拒
        （查询也不例外）；me 为空时仅 identity=optional 的只读
        查询放行，写命令拒。合法＝member_shape 形状（bai+数字）：
        新人未落首戳前不在任何名单里，形状是唯一不鸡生蛋的
        准入口。未知命令不经本门（调度层报 unknown）。"""
        import re
        if me and not re.fullmatch(member_shape, me):
            print(f"error: 身份 {me!r} 不是合法代号（须为 bai+数字；"
                  f"正解：--as baiN，或 git config --global user.name "
                  f"baiN 设本机身份）", file=sys.stderr)
            return 2
        spec = self._by_name.get(cmd)
        if not me and spec is not None and spec.identity != "optional":
            print("error: 缺身份：--as/TEAM_USER 未给，本机 git 配置 "
                  "user.name 也不是 bai+数字代号（正解：加 --as baiN，"
                  "或 git config --global user.name baiN 后免带）",
                  file=sys.stderr)
            return 2
        return None

    # ---- 额度门：判据随命令声明持有，事务内统一调用 ----
    def quota_check(self, name, me, t):
        spec = self._by_name[name]
        if spec.quota_guard is None:
            return ("pass", None)
        return spec.quota_guard(me, t)

    # ---- 调度：guard 先行，拒收不进 mutator ----
    def dispatch(self, me, args):
        spec = self._by_name.get(args[0]) if args else None
        if spec is None:
            print(f"error: 未知子命令 {args[0] if args else ''!r}"
                  f"（正解：team --help 看子命令清单）",
                  file=sys.stderr)
            return 2
        ctx = Context(me=me, args=args, spec=spec)
        rc = self._positional_guard(spec, args)
        if rc is not None:
            return rc
        if spec.guard is not None:
            rc = spec.guard(ctx)
            if rc is not None:
                return rc
        return spec.mutator(ctx)

    def _positional_guard(self, spec, args):
        """位置参数 guard：形态由命令声明，校验与拒收文案统一
        生成（参数非法在进 mutator 前拒收、零副作用）。"""
        kind = spec.positional
        if not kind:
            return None
        rest, i = [], 1
        while i < len(args):
            tok = args[i]
            if tok in spec.value_flags:
                i += 2
            elif tok.startswith("--"):
                i += 1
            else:
                rest.append(tok)
                i += 1
        def refuse(msg, err=True):
            print(msg, file=sys.stderr if err else sys.stdout)
            return 2
        if kind in ("row", "row+kind", "row+key+value"):
            if not rest or not rest[0].isdigit():
                return refuse(
                    f"usage: team {spec.name} <行号> --as <代号>")
            if kind == "row+kind" and len(rest) < 2:
                return refuse(f"{spec.name} needs <id> <kind>")
            if kind == "row+key+value" and len(rest) < 3:
                return refuse(
                    "usage: team correct-meta <行号> <key> "
                    "<行号[,行号...]|URL|仓#号|baiN[,baiM]|evidence|slug> "
                    "--reason <链接出处> "
                    "[--unmirrored-waiver <说明>] --as <代号>")
            if spec.name == "handoff" and "--action" not in args:
                return refuse(
                    "error: handoff 缺待执行动作（至少一条，"
                    "调用者填入被拦的命令/文件）\nusage: "
                    + spec.usage)
            return None
        if kind == "row-or-ref":
            if not rest or not (rest[0].isdigit() or "#" in rest[0]):
                return refuse(
                    f"usage: team {spec.name} <行号> --as <代号>")
            return None
        if kind == "ref":
            if not rest or "#" not in rest[0]:
                return refuse(f"usage: team {spec.name} <仓>#<PR号> "
                              "[--json] --as <代号>"
                              if spec.name == "ready" else
                              "usage: team merge <仓>#<PR号> "
                              "[--dry-run] [--exempt user-direct "
                              "--basis <依据指针>] "
                              "[--self-merge-conflict --old-head "
                              "<旧头sha> [--whitelist-file <路径>]...] "
                              "--as <代号>")
            return None
        if kind == "query":
            if not rest:
                return refuse(
                    "usage: team find <单号|PR|ref|关键词> [--json]"
                    if spec.name == "find" else
                    "usage: team chain <行号|ref> [--json]")
            return None
        if kind == "accept-ref":
            if "--ref" not in args:
                return refuse("usage: " + spec.usage)
            return None
        if kind == "title":
            if not rest:
                return refuse("add needs a title", err=False)
            return None
        raise ValueError(f"未知 positional 形态：{kind}")


def parse_value_opts(rest, defaults, start=1, bool_flags=()):
    """严格值旗标解析单点：rest[start:] 须全为 defaults 键的
    --flag value 对（bool_flags 为无值旗标，跳过）；未知 token
    或缺值返回 None，调用方打印用法并 exit 2。返回填好的
    defaults 副本（不改入参）。"""
    vals = dict(defaults)
    i = start
    while i < len(rest):
        if rest[i] in vals and i + 1 < len(rest):
            vals[rest[i]] = rest[i + 1]
            i += 2
        elif rest[i] in bool_flags:
            i += 1
        else:
            return None
    return vals


def parse_merge_args(args):
    """team merge 参数解析：返回 (rest, exempt, basis,
    sync_files, self_merge)；flag 在而值缺位以空串传入，由
    cmd_merge 正门拒绝明示。--sync-file/--whitelist-file
    可重复收集；--self-merge-conflict 为无值旗标，须带
    --old-head <旧头sha>（解冲突自合通道）。"""
    rest, exempt, basis, sync, i = [], None, None, [], 1
    self_merge = {"on": False, "old_head": None, "whitelist": []}
    while i < len(args):
        a = args[i]
        if a == "--self-merge-conflict":
            self_merge["on"] = True
            i += 1
        elif a in ("--exempt", "--basis", "--sync-file",
                   "--old-head", "--whitelist-file"):
            val = args[i + 1] if i + 1 < len(args) else ""
            if a == "--exempt":
                exempt = val
            elif a == "--basis":
                basis = val
            elif a == "--sync-file":
                sync.append(val)
            elif a == "--old-head":
                self_merge["old_head"] = val
            else:
                self_merge["whitelist"].append(val)
            i += 2 if i + 1 < len(args) else 1
        elif a.startswith("--"):
            i += 1
        else:
            rest.append(a)
            i += 1
    return rest, exempt, basis, sync, self_merge
