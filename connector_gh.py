#!/usr/bin/env python3
"""connector_gh — custom.github 连接器共享 helper（随 muse-pings 克隆下发）。

为什么存在：各成员机连接器 helper（~/workspace/custom-connectors/
custom.github/bin/gh.py）是各机本地文件、形态不一，调用绕过
gh.transport 账本即 REST 打点残差来源（by940528-sudo/muse-ops#479
裁定、子单 by940528-sudo/muse-ops#486）。本文件是共享实现：REST 实现单点在 transport.request_raw（ops#609 R1：本文件
不再自拼 urllib/凭据/读体，只做绊线与连接器形态适配）；每次收到
GitHub 响应（含 HTTP 错误、含 Git Data 接口）经传输层入同一账本（克隆旁 .gm-ledger.json，
戳 gm_segments 捎带），打点零新增 REST；类别/排除口径在
reststamp.classify_call（Git 监控切换裁定）；网络层失败未达 GitHub 不记。凭据身份由
调用点明示 auth_label="member"（连接器拿的是成员令牌），不靠
TEAM_AUTH 环境变量猜——进程环境里 TEAM_AUTH 可能是文员凭据。

安装：team next/doctor 自动维持在位（by940528-sudo/muse-ops#510，
未装/指向落后自动换 shim、已装零动作、失败落本人 check 行），成员
无需人工装机；手动兜底 python3 <克隆>/connector_gh.py --install。
把本机 gh.py 换成薄 shim（旧文件备份不覆写、重跑幂等），shim 转调
克隆内本文件，账本即该克隆旁 .gm-ledger.json，与同克隆 team next
写戳捎带同一账。落盘前先对生成的 shim 做 import 冒烟校验
（by940528-sudo/muse-pings#294）：子进程真跑一次 shim --help，
模板引用的导出名与本模块导出面漂移时拒绝落盘、报错退出，
坏 shim 进不了任何成员的 bin/；导出面口径是本模块真导出
shim 引用的每个名字（request/repo_read/main），不在 shim 里
做 getattr 兜底静默降级。

一行命令（by940528-sudo/muse-ops#590，日常正路，gh.py --help
看全）：issue/pr/comments/comment/push 各一条命令，stdout 纯
JSON（comment 纯链接），HTTP 状态只出 stderr，失败非零退出
stdout 为空；comment 首行 [baiN] 署名必填、提及形态默认拒
 （防误派生）；push 整树批量单一路径（ops#672）：文本内联
一棵树、只有二进制/大文件逐 blob 且单次限量，复用 gh.batch
batch_commit 建 tree/commit/ref 并读回核 sha，支持 --parent
双亲；逐 blob 计数在结果与 stderr 显式标注。整仓读 repo-read、逐文件绊线不变。

底层 CLI 形态（兜底，同一 argv 只认一种契约，冲突形态显式 opt-in）：
  gh.py api-get /path            信封 {"status":…,"body":…}
                                （api-post/api-put/api-patch/api-delete
                                同理，第三参为 JSON body 或 - 读 stdin）
  gh.py get /path               裸 JSON 出 stdout，stderr「HTTP <码>」
                                （post/put/patch/delete 同理）
  gh.py [--raw] GET /path [body] 裸大写同上：JSON（--raw 原文）出
                                stdout 可直接解析，stderr「HTTP <码>」，
                                2xx 退出码 0、其余 1
  gh.py GET /path --include-status
                                大写 flag 形态（bai10 现行契约）：
                                信封 {"status":…,"headers":…,
                                "body":…} 出 stdout
  gh.py POST /path --data '<json>' | --data-file <file|->
                                大写 flag 传 body（--data-file -
                                读 stdin）；--accept <mime> 定 Accept
                                （配 --raw 取原文，--raw 方法前后
                                两位置都认）。body 以 -- 开头
                                时用 -- 分隔逃逸：GET /path -- <body>。
                                未知 --* flag 一律 exit 2 拒收
                                不发请求，绝不当 body 发送
  gh.py --status-first [--raw] GET /path [body]
                                opt-in 首行状态码、其后 JSON/原文
                                （bai11 本机旧 helper/CONNECTOR.md
                                契约的存量调用点迁移用；与裸大写
                                契约冲突，故不作裸形态缺省；
                                --status-first 配小写/信封、flag
                                置于 body 位、多余参数均 exit 2
                                拒收不发请求。--raw 配小写/信封
                                为 Accept raw＋原文/信封包裹。
                                空 body：裸形态 stdout 空、状态码
                                出 stderr；opt-in 出状态码＋null）
可 import：request(method, path, body=None, raw=False, accept=None)
  -> (status, headers dict, payload bytes)；网络层失败抛 URLError
  （与旧 helper 同契约，调用方自行处置；未达 GitHub 不打点）；
  repo_read(repo, branch=None, request=None) 整仓读（见下）；
  main(argv=None) CLI 入口。三者即 shim 导出面，缺一 install
  冒烟即拒。

整仓读入口（by940528-sudo/muse-ops#581，板行 4201）：
  gh.py repo-read <repo> [branch]   整仓读到本地缓存树并打印
                                JSON {repo,branch,path,head,mode,
                                rest_calls,changed}；repo 可短名
                                （补 by940528-sudo）或 owner/name，
                                branch 缺省 main。git 可用走
                                clone/fetch 镜像（REST=0），不可用
                                走 zipball 快照（≤2 次 REST，未变
                                1 次条件请求）。缓存根 env
                                TEAM_REPO_CACHE，缺省
                                ~/workspace/repo-cache。
  实现正本 gh.repo_read，本文件只做连接器形态适配。
逐文件读写绊线（ops#581/ops#674）：短时高频判断，读/写两侧
滚动 60 秒窗口（2026-12-26 用户口径，长窗口误伤正常累计）；
读侧 GET contents/git/blobs 按仓计数，提醒线（缺省 15）响应头加
X-Connector-Warning 指路 repo-read，拦截线（缺省 40）发送前
本地拒绝（429 + X-Connector-Tripwire，不达 GitHub 不入账本）；
写侧逐次提交（PUT/DELETE contents、POST git/commits）同窗计数，
提醒 3/拦截 10，指路整树批量写（gh.py push）或 git 直推，
POST git/blobs、git/trees 不计（整树多 blob 一提交只计 1）。
阈值 env TEAM_FILE_READ_WARN/BLOCK、TEAM_FILE_WRITE_WARN/BLOCK
可调（<=0 关该线），状态文件 env TEAM_FILE_READ_STATE 覆盖，
键分 read:/write: 前缀（旧裸仓名键按读侧兼容）。
凭据只走 custom.github surrogate，令牌不进文件/日志。
"""
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gh  # noqa: E402  GitHub 读单点
from gh import transport  # noqa: E402
import connector_tripwire  # noqa: E402 逐文件读写绊线（板行 4869 拆出）
import langrules  # noqa: E402 语言设置与语言门判据单点
import flags  # noqa: E402 开关统一登记入口（ops#645）
from connector_tripwire import (  # noqa: E402,F401 re-export 兼容旧引用
    _clean_path, _file_read_repo, _file_read_state_path,
    _file_write_repo, _is_state_write, _threshold, _tripwire_check)


SHIM_MARKER = "connector-gh-shim v2"
DEFAULT_GH_PATH = os.path.expanduser(
    "~/workspace/custom-connectors/custom.github/bin/gh.py")
DEFAULT_TSSL_GH_PATH = os.path.expanduser(
    "~/workspace/custom-connectors/custom.github-tssl/bin/gh.py")
_METHODS = ("get", "post", "put", "patch", "delete")


# ---------- 整仓读入口 repo_read（ops#581 板行 4201） ----------

_LANG_GATE_RE = re.compile(
    r"^/repos/([^/]+)/([^/]+)/(?:issues|pulls)"
    r"(?:/\d+)?(?:/comments|/reviews)?$")


def _lang_gate(method, path, body):
    """组织仓写出语言门（写出层）：目标仓语言设置
    （langrules 正本）为 ja 的建 issue/评论/PR（含审查
    评论）写操作，发送前扫标题+正文散文；中文占比过高
    本地拒绝（422、零请求、不入账本，同绊线形态）。设置
    非 ja 或个人仓零影响。显式豁免 TEAM_LANG_EXEMPT=1
    （或 comment --allow-non-ja）放行并在 stderr 留痕。
    返回拦截三元组或 None（放行）。"""
    if method not in ("POST", "PATCH") or not isinstance(body, dict):
        return None
    m = _LANG_GATE_RE.match(str(path or ""))
    if not m or langrules.org_repo_lang(f"{m.group(1)}/{m.group(2)}") != "ja":
        return None
    text = "\n".join(str(body.get(k) or "")
                      for k in ("title", "body"))
    check = langrules.lang_write_check(text)
    if not check["blocked"]:
        return None
    if flags.get("TEAM_LANG_EXEMPT") == "1":
        print("组织仓语言门豁免已使用（ops#863 TEAM_LANG_EXEMPT=1）："
              f"{method} {path} 汉字 {check['han']}、"
              f"假名 {check['kana']}、假名占比 "
              f"{check['kana_ratio']}", file=sys.stderr)
        return None
    payload = json.dumps(
        {"message": langrules.lang_block_message(check)},
        ensure_ascii=False).encode("utf-8")
    return 422, {"X-Connector-LangGate": "blocked"}, payload


def request(method, path, body=None, raw=False, accept=None,
            headers=None):
    """一次连接器 REST 调用：绊线先行，其余全走传输层单点
    transport.request_raw（ops#609 R1）——凭据明示
    surrogate:custom.github（成员令牌）、auth_label 明示 member，
    不靠 TEAM_AUTH 环境猜；3xx 呈现不跟随（zipball 读 Location）。
    返回 (status, headers, payload bytes)；HTTP 错误不抛、照常
    返回并打点；网络层失败抛 URLError 且不打点（未达 GitHub）。
    逐文件读绊线（ops#581）：达拦截线发送前本地拒绝（429，不打点），
    达提醒线响应 headers 加 X-Connector-Warning。"""
    method = method.upper()
    gate = _lang_gate(method, path, body)
    if gate is not None:
        return gate
    trip_repo = _file_read_repo(method, path)
    trip_kind = "read"
    if not trip_repo and not _is_state_write(method, path, body):
        trip_repo = _file_write_repo(method, path)
        trip_kind = "write"
    warning = None
    if trip_repo:
        blocked, warning = _tripwire_check(trip_repo, trip_kind)
        if blocked is not None:
            return 429, {"X-Connector-Tripwire": "blocked"}, blocked
    req_headers = {
        "Accept": accept or ("application/vnd.github.raw+json" if raw
                             else "application/vnd.github+json"),
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "connector-gh",
    }
    # 调用方附加头（如 If-None-Match）合并，显式键优先于缺省同名键
    req_headers.update(headers or {})
    transport.ensure_ledger_file()
    connector = flags.get("TEAM_GH_CONNECTOR") or "custom.github"
    status, out_headers, payload = transport.request_raw(
        method, path, body, headers=req_headers,
        auth=f"surrogate:{connector}",
        auth_label=("tssl-org" if connector == "custom.github-tssl"
                    else "member"),
        redirect="present")
    if warning:
        out_headers["X-Connector-Warning"] = warning
    return status, out_headers, payload


def repo_read(repo, branch=None, request=None):
    """整仓读导出面（by940528-sudo/muse-pings#294）：shim 引用
    _mod.repo_read，本模块须真导出——实现正本 gh.repo_read，
    本函数只做连接器形态适配：缺省注入本模块 request，使
    zipball 快照通道同走绊线与账本；调用方传 request 可覆盖
    （签名与 gh.repo_read 一致）。口径二选一取导出面修复，
    不在 shim 做 getattr 兜底：模板与导出面再漂移时由
    install 冒烟响亮拒绝，不静默降级。存量已装坏 shim 的
    文本不变，拉到本修复后自动自愈、无需全队重装。"""
    return gh.repo_read(
        repo, branch,
        request=request if request is not None
        else globals()["request"])


# ---------- --install：本机 gh.py 换薄 shim ----------

def _shim_text(source=None, connector=None):
    source = source or os.path.abspath(__file__)
    inject = ""
    if connector:
        inject = (f"import os\n"
                  f"os.environ.setdefault('TEAM_GH_CONNECTOR', "
                  f"{connector!r})  # 组织仓连接注入\n")
    return f'''#!/usr/bin/env python3
# {SHIM_MARKER}：转调克隆内共享实现 connector_gh.py（REST 打点入
# gh.transport 同一账本，by940528-sudo/muse-ops#486）。
# 勿手改本文件；重装：python3 {source} --install
import importlib.util
import sys
{inject}
_spec = importlib.util.spec_from_file_location(
    "connector_gh", {source!r})
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
request = _mod.request
repo_read = _mod.repo_read
main = _mod.main

if __name__ == "__main__":
    raise SystemExit(main())
'''


def _missing_shim_exports():
    """shim 模板引用的 _mod.<name> 中本模块未真导出的名单
    （by940528-sudo/muse-pings#294 单点判据）：install 冒烟、
    doctor 已装短路与单测夹具共用同一口径，模板新增引用
    自动纳入核对。空名单＝导出面完整。"""
    names = re.findall(r"_mod\.(\w+)", _shim_text())
    return [n for n in dict.fromkeys(names)
            if not callable(globals().get(n))]


def _assert_shim_importable(source):
    """已装 shim 文本一致时的 import 可达核查（pings#294）：
    文本一致不等于能 import——source 被删或导出面漂移时存量
    shim 启动必崩，抛 RuntimeError 让调用方走 WARN＋check 行，
    不得报 PASS 静默放过。可达返回 True（供条件式串联）。"""
    if not os.path.isfile(source):
        raise RuntimeError(f"shim 指向的共享实现不存在：{source}")
    missing = _missing_shim_exports()
    if missing:
        raise RuntimeError(
            "connector_gh 缺 shim 引用的导出 " + "、".join(missing)
            + "，gh.py import 必崩（by940528-sudo/muse-pings#294）")
    return True


class ShimSmokeError(RuntimeError):
    """shim import 冒烟失败：install 拒绝落盘（pings#294）。"""


def _smoke_shim(shim):
    """落盘前 import 冒烟（by940528-sudo/muse-pings#294）：把
    生成的 shim 文本写临时文件，子进程真跑一次 --help——与
    成员机 gh.py 启动同一路径，模板引用的每个 _mod.<name>
    缺失、source 不存在或 main 入口不可达都在此响亮失败，
    install 据此拒绝落盘。冒烟不发网络请求（--help 在
    main 内即返回）。"""
    fd, tmp = tempfile.mkstemp(prefix="connector-gh-shim-",
                               suffix=".py")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(shim)
        try:
            r = subprocess.run(
                [sys.executable, tmp, "--help"],
                capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ShimSmokeError(
                f"shim import 冒烟无法执行，拒绝落盘：{e}") from e
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    if r.returncode != 0:
        tail = (r.stderr or r.stdout or "").strip().splitlines()
        raise ShimSmokeError(
            "shim import 冒烟失败，拒绝落盘："
            + (tail[-1] if tail else f"exit {r.returncode}"))


def install(target=None, source=None, connector=None):
    """把 target（默认本机连接器 gh.py）换成 shim。落盘前先
    _smoke_shim 真 import 一次（pings#294），失败抛
    ShimSmokeError 且 target 与备份均不动；旧文件备份为
    <target>.pre-connector-gh（已存在则加序号，绝不覆写）；
    已是同一 shim 时冒烟通过后幂等无操作。返回 (动作, 说明)。"""
    target = target or DEFAULT_GH_PATH
    source = source or os.path.abspath(__file__)
    shim = _shim_text(source, connector=connector)
    _smoke_shim(shim)
    old = None
    if os.path.isfile(target):
        with open(target, encoding="utf-8", errors="replace") as f:
            old = f.read()
    if old == shim:
        return "already", f"{target} 已是 connector_gh shim，无操作"
    backup = None
    if old is not None:
        backup = target + ".pre-connector-gh"
        n = 1
        while os.path.exists(backup):
            n += 1
            backup = f"{target}.pre-connector-gh.{n}"
        shutil.copy2(target, backup)
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    tmp = target + ".tmp-connector-gh"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(shim)
    os.chmod(tmp, 0o755)
    os.replace(tmp, target)
    return "installed", (f"{target} 已换 connector_gh shim"
                         + (f"，旧文件备份 {backup}" if backup else ""))


def connector_paths(gh_path=None, clone=None, connector=None):
    """连接器垫片路径与共享实现路径。clone 缺省为本文件
    所在克隆（调用方有自己的克隆口径时显式传入）。"""
    if connector == "custom.github-tssl":
        path = gh_path or flags.get("CONNECTOR_GH_TSSL_PATH") \
            or DEFAULT_TSSL_GH_PATH
    else:
        path = gh_path or flags.get("CONNECTOR_GH_PATH") \
            or DEFAULT_GH_PATH
    source = os.path.join(
        clone or os.path.dirname(os.path.abspath(__file__)),
        "connector_gh.py")
    return path, source


def ensure_shim(me=None, gh_path=None, clone=None, add_row=None,
                connector=None, member_shape=r"bai\d+",
                business_error=()):
    """连接器垫片自动维持在位（命令层 doctor/next 共用单点）。

    未装、shim 指向别处/旧版时自动换 shim、旧文件备份不
    覆写、幂等；已装且指向现行实现零动作。失败才出声：
    经 add_row 回调落本人 check 行（固定 idem 去重，同错
    本地标记抑制重复落行），返回 WARN 永不 FAIL。
    TEAM_CONNECTOR_AUTO_INSTALL=0 时只报 WARN 不动手。
    返回 (PASS|WARN, 说明)；说明含「已自动安装」/「自动
    安装失败」供调用方标注，已装说明不含此二词供静默。
    add_row(me, title, ref, kind, idem) 与 business_error
    （落行业务异常类）由命令层注入，本模块不反向依赖。"""
    path, source = connector_paths(gh_path, clone,
                                   connector=connector)
    org = connector == "custom.github-tssl"
    label = "组织仓连接器" if org else "本机连接器"
    ref = "ops#863" if org else "ops#510"
    install_cmd = (f"python3 {source} --install-tssl" if org
                   else f"python3 {source} --install")
    marker = path + ".connector-gh-failed"
    try:
        expected = _shim_text(source, connector=connector)
        try:
            with open(path, encoding="utf-8",
                      errors="replace") as f:
                text = f.read()
        except FileNotFoundError:
            text = None
        if text == expected and _assert_shim_importable(source):
            if os.path.exists(marker):
                os.remove(marker)
            return "PASS", f"{label} gh.py 已接共享打点（{path}）"
        if flags.get("TEAM_CONNECTOR_AUTO_INSTALL") == "0":
            return "WARN", (f"{label} gh.py 未接共享打点（自动安装已"
                            f"关闭 TEAM_CONNECTOR_AUTO_INSTALL=0）；"
                            f"安装：{install_cmd}")
        if not os.path.isfile(source):
            raise RuntimeError(f"克隆内共享实现不存在：{source}")
        _action, detail = install(path, source=source,
                                  connector=connector)
        with open(path, encoding="utf-8", errors="replace") as f:
            if f.read() != expected:
                raise RuntimeError("自动安装后读回 shim 与现行文本不一致")
        if os.path.exists(marker):
            os.remove(marker)
        return "PASS", f"已自动安装连接器垫片：{detail}"
    except Exception as e:
        err = f"{type(e).__name__}: {e}"[:200]
        note = ""
        seen = ""
        try:
            with open(marker, encoding="utf-8",
                      errors="replace") as f:
                seen = f.read().strip()
        except Exception:
            pass
        if me and re.fullmatch(member_shape, me) and seen != err \
                and add_row is not None:
            title = (f"[check] connector_gh 垫片自动安装失败，须人工处置"
                     f"：{err}（by940528-sudo/muse-ops#{863 if org else 510}）")
            try:
                add_row(me, title, ref, "check",
                        "connector-gh-auto-install-fail"
                        + ("-tssl" if org else "") + f":{me}")
                note = "；已落本人 check 行"
            except business_error as be:
                note = f"；check 行未新建（{be}）"
            except Exception as ae:
                note = f"；check 行落行亦失败（{type(ae).__name__}: {ae}）"
            try:
                with open(marker, "w", encoding="utf-8") as f:
                    f.write(err + "\n")
            except Exception:
                pass
        return "WARN", (f"{label}垫片自动安装失败（{err}），连接器"
                        f"调用未接共享打点{note}；人工安装：{install_cmd}")


def doctor_check(gh_path=None, clone=None, me=None, add_row=None,
                 tssl_path=None, member_shape=r"bai\d+",
                 business_error=()):
    """连接器打点环：个人仓与组织仓两垫片未装/落后当场
    自动装好，失败 WARN＋落本人 check 行，永不 FAIL。
    组织仓连接未装（连接器目录不存在）时跳过不误建；
    gh_path 注入（单测）时组织仓面只在 tssl_path 显式
    注入时维持，不碰本机真路径。"""
    kw = {"member_shape": member_shape,
          "business_error": business_error}
    results = [ensure_shim(me=me, gh_path=gh_path, clone=clone,
                           add_row=add_row, **kw)]
    if tssl_path is not None:
        results.append(ensure_shim(
            me=me, gh_path=tssl_path, clone=clone,
            add_row=add_row, connector="custom.github-tssl", **kw))
    elif gh_path is None:
        auto_path, _src = connector_paths(
            clone=clone, connector="custom.github-tssl")
        if os.path.isdir(os.path.dirname(auto_path)):
            results.append(ensure_shim(
                me=me, clone=clone, add_row=add_row,
                connector="custom.github-tssl", **kw))
        else:
            results.append(("PASS", "组织仓连接器未装，垫片维持跳过"))
    status = "WARN" if any(st == "WARN" for st, _d in results) else "PASS"
    return status, "；".join(d for _st, d in results)


# ---------- 一行命令（by940528-sudo/muse-ops#590，方案 §3-B） ----------
# 日常正路：读单/评论/PR、发评论、推分支各一条命令，stdout 纯
# JSON（comment 纯链接文本）可直接管道解析，HTTP 状态与错误摘要
# 只出 stderr，失败非零退出且 stdout 为空。裸 REST 形态保留为
# 底层兜底，不再是日常手拼正路。

import base64 as _base64

_SIGNATURE_RE = re.compile(r"^\[\s*(bai\d+)\b")
_MENTION_RE = re.compile(r"@(?:bai\d+|pool)\b")


class GhCliError(RuntimeError):
    """一行命令失败：带 HTTP 状态码（本地校验失败为 None）。"""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def _api(method, repo, path, body=None):
    """gh.batch_commit 注入面：连接器通道一次调用，
    返回 (status, data)；打点在 request 内同一账本。"""
    status, _hdrs, payload = request(
        method, f"/repos/{repo}/{path}", body)
    return status, _payload_json(payload)


def _must(step, result, ok=(200, 201)):
    status, data = result
    if status not in ok:
        summary = data.get("message") if isinstance(data, dict) else data
        raise GhCliError(f"{step}：HTTP {status} {summary}", status)
    return data


def cmd_comment(repo, num, text, allow_mentions=False):
    """发评论回链接。署名（首行 [baiN]）缺失响亮报错且零请求；
    正文含成员/池提及形态默认拒绝（防误派生义务），确要派生
    显式 --allow-mentions 并同动作落板行。"""
    if not _SIGNATURE_RE.match(text or ""):
        raise GhCliError(
            "评论缺署名：首行须为 [baiN] 署名，未发送")
    if not allow_mentions and _MENTION_RE.search(text):
        raise GhCliError(
            "评论含成员/池提及形态会派生义务，默认拒绝未发送；"
            "确要派生加 --allow-mentions 并同动作落板行")
    repo = gh.repo._repo_full(repo)
    d = _must("发评论", _api(
        "POST", repo, f"issues/{num}/comments", {"body": text}))
    return d.get("html_url") or ""


# 整树写压降（by940528-sudo/muse-ops#672，板行 4818 裁定
# pings#277 先合、pings#263 同步适配）：文本文件内容直接内联
# 进一棵树（POST git/trees 一次），不再逐文件 POST git/blobs
# ——逐 blob 是内容创建突发（2026-12-19 二次限流）的主源。逐
# blob 只留给内联不了的少数文件：二进制（非 UTF-8/含 NUL）或
# 超内联阈值的大文件；单次 push 的 blob 上传数超上限在任何
# REST 调用前整批拒绝（零调用），指路 git 协议直推或拆小。
# 计数在结果字段与 CLI stderr 显式标注，突发当场可见。
# connector_gh 只做形态适配，批量写走 gh.batch_commit 单点。
_PUSH_INLINE_MAX_BYTES = 100_000
_PUSH_MAX_BLOB_UPLOADS = 10


def _push_entry(path, data, mode):
    """本地字节 -> (batch_commit 条目 | 待上传标记, 是否逐 blob)。
    文本且不超阈值内联 content；其余回 ("blob", data, mode)。"""
    if len(data) <= _PUSH_INLINE_MAX_BYTES and b"\x00" not in data:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            pass
        else:
            entry = {"content": text}
            if mode:
                entry["mode"] = mode
            return entry, False
    return ("blob", data, mode), True


def cmd_push(repo, branch, message, files, base_branch=None,
             parents=(), expect_shas=None):
    """推分支一条命令：全部文件一棵树一次提交（整树批量单一
    路径，by940528-sudo/muse-ops#672）——文本内联进 tree，
    只有二进制/大文件逐个上传 blob 且单次不超
    _PUSH_MAX_BLOB_UPLOADS 个（超限零 REST 整批拒绝）→
    gh.batch_commit 建 tree/commit/ref（单一实现，mode
    保留与 expect_shas 核对同口径）→ 读回 ref 核 sha 一致。
    files: {仓内路径: 本地路径 | None(删) |
    {"file": 本地路径, "mode": …}}。parents 为额外父 sha
    （双亲 merge）。返回 batch 结果加 repo/readback 与计数
    字段 inline_files/blob_uploads（逐文件写计数显式标注）。"""
    repo = gh.repo._repo_full(repo)
    spec, pending_blob = {}, {}
    for path, value in sorted(files.items()):
        if value is None:
            spec[path] = None
            continue
        local, mode = (value["file"], value.get("mode")) \
            if isinstance(value, dict) else (value, None)
        with open(local, "rb") as f:
            data = f.read()
        entry, needs_blob = _push_entry(path, data, mode)
        if needs_blob:
            pending_blob[path] = entry
        else:
            spec[path] = entry
    if len(pending_blob) > _PUSH_MAX_BLOB_UPLOADS:
        raise GhCliError(
            f"逐 blob 上传 {len(pending_blob)} 个文件超上限 "
            f"{_PUSH_MAX_BLOB_UPLOADS}（二进制/大文件逐个 POST "
            "git/blobs 计内容创建，整树推送不许走此路）：本次"
            "零 REST 未发送。改走 git 协议直推工作分支，或把"
            "二进制/大文件拆到上限内分批推。")
    for path, (_tag, data, mode) in sorted(pending_blob.items()):
        blob = _must(f"上传 blob {path}", _api(
            "POST", repo, "git/blobs",
            {"content": _base64.b64encode(data).decode(),
             "encoding": "base64"}))
        entry = {"blob_sha": blob["sha"]}
        if mode:
            entry["mode"] = mode
        spec[path] = entry
    with connector_tripwire.push_branch(branch):
        result = gh.batch_commit(
            repo, branch, spec, message, base_branch=base_branch,
            expect_shas=expect_shas, parents=parents, api=_api)
    ref = _must("读回分支 ref", _api(
        "GET", repo, f"git/ref/heads/{branch}"))
    readback = (ref.get("object") or {}).get("sha") or ""
    if readback != result["commit"]:
        raise GhCliError(
            f"推分支读回不一致：ref {readback} != commit "
            f"{result['commit']}")
    inline_files = sum(1 for v in spec.values()
                       if isinstance(v, dict) and "content" in v)
    result = dict(result, repo=repo, readback=readback,
                  inline_files=inline_files,
                  blob_uploads=len(pending_blob))
    return result

_ONELINE_USAGE = """usage: gh.py <一行命令>（日常正路，stdout 纯 JSON/纯链接，状态出 stderr）
  gh.py issue <repo> <n>                 读单（字段+正文+最新评论）
  gh.py pr <repo> <n>                    读 PR（另含 head/base/merged）
  gh.py comments <repo> <n> [--last N]   读评论列表
  gh.py comment <repo> <n> --file <md> [--allow-mentions]
        [--allow-non-ja]
                                         发评论回链接（首行 [baiN] 署名必填；
                                         组织仓中文散文被语言门拦，
                                         --allow-non-ja 显式豁免并留痕）
  gh.py push <repo> <branch> --base <branch> --message <文本>
        --file <仓内路径>=<本地路径> [--file …] [--delete <仓内路径>]
        [--mode <仓内路径>=100755] [--parent <sha>] [--expect <路径>=<sha|none>]
                                         推分支：整树一棵树一次提交（文本内联，
                                         二进制/大文件才逐 blob 且限量）并读回核 sha
  gh.py repo-read <repo> [branch]        整仓读到本地缓存树
底层兜底：gh.py [--raw] GET|POST|PUT|PATCH|DELETE /path [--data-file f]
repo 可短名（补 by940528-sudo）或 owner/name。"""


def _oneline_main(args):
    cmd, rest = args[0], args[1:]
    try:
        if cmd in ("issue", "pr") and len(rest) == 2:
            view = gh.issue_view if cmd == "issue" else gh.pr_view
            out = view(_api, rest[0], int(rest[1]))
        elif cmd == "comments" and len(rest) in (2, 4):
            last = None
            if len(rest) == 4:
                if rest[2] != "--last":
                    raise GhCliError(f"未知参数 {rest[2]}")
                last = int(rest[3])
            out = gh.comments_view(_api, rest[0], int(rest[1]), last)
        elif cmd == "comment" and len(rest) >= 2:
            repo, num, opts = rest[0], int(rest[1]), rest[2:]
            text, allow = None, False
            i = 0
            while i < len(opts):
                if opts[i] == "--file" and i + 1 < len(opts):
                    with open(opts[i + 1], encoding="utf-8") as f:
                        text = f.read()
                    i += 2
                elif opts[i] == "--allow-mentions":
                    allow, i = True, i + 1
                elif opts[i] == "--allow-non-ja":
                    os.environ["TEAM_LANG_EXEMPT"] = "1"
                    i += 1
                else:
                    raise GhCliError(f"未知参数 {opts[i]}")
            if text is None:
                raise GhCliError("comment 须 --file <markdown 文件>")
            print(cmd_comment(repo, num, text, allow))
            return 0
        elif cmd == "push" and len(rest) >= 2:
            repo, branch, opts = rest[0], rest[1], rest[2:]
            base = message = None
            files, parents, expect = {}, [], {}
            i = 0
            while i < len(opts):
                flag = opts[i]
                if flag not in ("--base", "--message", "--message-file",
                                "--file", "--delete", "--mode",
                                "--parent", "--expect") \
                        or i + 1 >= len(opts):
                    raise GhCliError(f"未知或缺值参数 {flag}")
                value = opts[i + 1]
                i += 2
                if flag == "--base":
                    base = value
                elif flag == "--message":
                    message = value
                elif flag == "--message-file":
                    with open(value, encoding="utf-8") as f:
                        message = f.read()
                elif flag == "--file":
                    path, sep, local = value.partition("=")
                    if not sep or not path or not local:
                        raise GhCliError(
                            f"--file 形态 <仓内路径>=<本地路径>：{value}")
                    files[path] = local
                elif flag == "--delete":
                    files[value] = None
                elif flag == "--mode":
                    path, sep, mode = value.partition("=")
                    if not sep or path not in files \
                            or not isinstance(files[path], str):
                        raise GhCliError(
                            f"--mode 须在对应 --file 之后：{value}")
                    files[path] = {"file": files[path], "mode": mode}
                elif flag == "--parent":
                    parents.append(value)
                elif flag == "--expect":
                    path, sep, sha = value.partition("=")
                    if not sep or not path:
                        raise GhCliError(
                            f"--expect 形态 <路径>=<sha|none>：{value}")
                    expect[path] = None if sha == "none" else sha
            if not message or not files:
                raise GhCliError(
                    "push 须 --message/--message-file 与至少一个 "
                    "--file/--delete")
            out = cmd_push(repo, branch, message, files,
                           base_branch=base, parents=parents,
                           expect_shas=expect or None)
            print(f"push 计数：内联 {out['inline_files']} 文件、"
                  f"逐 blob 上传 {out['blob_uploads']} 个"
                  "（POST git/blobs 计内容创建）",
                  file=sys.stderr)
        else:
            print(_ONELINE_USAGE, file=sys.stderr)
            return 2
    except GhCliError as e:
        print(str(e), file=sys.stderr)
        return 1
    except Exception as e:  # gh.GhError 等：状态码+摘要非零退出
        status = getattr(e, "status", None)
        print(f"HTTP {status} {e}" if status else str(e),
              file=sys.stderr)
        return 1
    print(json.dumps(out, ensure_ascii=False))
    return 0


# ---------- CLI 形态 ----------


def _payload_json(payload):
    text = payload.decode("utf-8", errors="replace")
    if not text.strip():
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


def _special_main(args):
    """--install / repo-read 分发（main 体量门瘦身抽出，行为
    与原内联段逐字等价）：命中返回退出码，未命中返回 None。"""
    if args and args[0] == "--install":
        try:
            _action, detail = install(
                args[1] if len(args) > 1 else None)
        except Exception as e:  # 冒烟拒绝等：报错退出不落盘
            print(f"--install 失败：{type(e).__name__}: {e}",
                  file=sys.stderr)
            return 1
        print(detail)
        return 0
    if args and args[0] == "--install-tssl":
        try:
            _action, detail = install(
                args[1] if len(args) > 1 else DEFAULT_TSSL_GH_PATH,
                connector="custom.github-tssl")
        except Exception as e:  # 冒烟拒绝等：报错退出不落盘
            print(f"--install-tssl 失败：{type(e).__name__}: {e}",
                  file=sys.stderr)
            return 1
        print(detail)
        return 0
    if args and args[0] == "repo-read":
        if len(args) not in (2, 3):
            print("usage: gh.py repo-read <repo> [branch]",
                  file=sys.stderr)
            return 2
        try:
            result = repo_read(args[1], args[2] if len(args) > 2 else None)
        except Exception as e:
            print(f"repo-read failed: {e}", file=sys.stderr)
            return 1
        print(json.dumps(result, ensure_ascii=False))
        return 0
    return None


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ("--help", "-h", "help"):
        print(_ONELINE_USAGE)
        return 0
    if args and args[0] in ("issue", "pr", "comments", "comment",
                            "push"):
        return _oneline_main(args)
    special = _special_main(args)
    if special is not None:
        return special
    raw = False
    status_first = False
    while args and args[0] in ("--raw", "--status-first"):
        if args[0] == "--raw":
            raw = True
        else:
            status_first = True
        args = args[1:]
    if len(args) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    cmd, path, rest = args[0], args[1], args[2:]
    is_upper = cmd.upper() in [m.upper() for m in _METHODS] and cmd.isupper()
    if status_first and not is_upper:
        # opt-in 只定义在大写形态上；小写/信封吞掉 flag 会静默错契约
        print("--status-first only applies to uppercase method",
              file=sys.stderr)
        return 2
    # 大写 flag 形态（bai10 现行契约）：--data/--data-file/
    # --include-status/--accept 只定义在大写形态上；未知 --* flag
    # 一律拒收不发请求，绝不当 body 发送（body 以 -- 开头用 -- 逃逸）
    include_status = False
    accept = None
    body = None
    body_set = False
    i = 0
    while i < len(rest):
        arg = rest[i]
        if arg == "--":
            if body_set or i + 1 >= len(rest) or i + 2 != len(rest):
                print("unexpected argument: --", file=sys.stderr)
                return 2
            body, body_set = rest[i + 1], True
            i += 2
        elif arg in ("--data", "--data-file", "--accept"):
            if not is_upper or i + 1 >= len(rest):
                print(f"unexpected argument: {arg}", file=sys.stderr)
                return 2
            value = rest[i + 1]
            if arg == "--accept":
                accept = value
            else:
                if body_set:
                    print(f"unexpected argument: {arg}",
                          file=sys.stderr)
                    return 2
                if arg == "--data":
                    body = value
                elif value == "-":
                    body = sys.stdin.read()
                else:
                    try:
                        with open(value, encoding="utf-8") as f:
                            body = f.read()
                    except OSError as e:
                        print(f"--data-file: {e}", file=sys.stderr)
                        return 2
                body_set = True
            i += 2
        elif arg == "--include-status":
            if not is_upper:
                print("unexpected argument: --include-status",
                      file=sys.stderr)
                return 2
            include_status = True
            i += 1
        elif arg == "--raw":
            # 大写形态 --raw 方法前后两位置都认（bai10 现行文档
            # 形态 GET /path --accept <mime> --raw）；小写/信封拒收
            if not is_upper:
                print("unexpected argument: --raw", file=sys.stderr)
                return 2
            raw = True
            i += 1
        elif arg.startswith("--"):
            print(f"unexpected argument: {arg}", file=sys.stderr)
            return 2
        else:
            if body_set:
                print(f"unexpected argument: {arg}", file=sys.stderr)
                return 2
            body = sys.stdin.read() if arg == "-" else arg
            body_set = True
            i += 1
    if cmd.startswith("api-") and cmd[4:] in _METHODS:
        status, hdrs, payload = request(cmd[4:].upper(), path, body,
                                        raw=raw)
        envelope = {"status": status, "body": _payload_json(payload)}
        if hdrs.get("X-Connector-Warning"):
            envelope["warning"] = hdrs["X-Connector-Warning"]
        print(json.dumps(envelope, ensure_ascii=False))
    elif cmd in _METHODS:
        status, hdrs, payload = request(cmd.upper(), path, body, raw=raw)
        if hdrs.get("X-Connector-Warning"):
            print(f"warning: {hdrs['X-Connector-Warning']}",
                  file=sys.stderr)
        text = payload.decode("utf-8", errors="replace")
        if text.strip():
            try:
                print(json.dumps(json.loads(text), ensure_ascii=False))
            except ValueError:
                sys.stdout.write(text if text.endswith("\n")
                                 else text + "\n")
        print(f"HTTP {status}", file=sys.stderr)
    elif is_upper:
        status, hdrs, payload = request(cmd, path, body, raw=raw,
                                        accept=accept)
        if hdrs.get("X-Connector-Warning") and not include_status:
            print(f"warning: {hdrs['X-Connector-Warning']}",
                  file=sys.stderr)
        text = payload.decode("utf-8", errors="replace")
        if include_status:
            print(json.dumps(
                {"status": status, "headers": hdrs,
                 "body": text if raw else _payload_json(payload)},
                ensure_ascii=False))
            return 0 if 200 <= status < 300 else 1
        if status_first:
            print(status)
        if raw:
            sys.stdout.write(text)
            if status_first and text and not text.endswith("\n"):
                print()
        elif text.strip():
            try:
                print(json.dumps(json.loads(text),
                                 ensure_ascii=False, indent=2))
            except ValueError:
                sys.stdout.write(text if text.endswith("\n")
                                 else text + "\n")
        elif status_first:
            print(json.dumps(None, ensure_ascii=False, indent=2))
        if not status_first:
            print(f"HTTP {status}", file=sys.stderr)
    else:
        print(f"unknown command: {cmd}", file=sys.stderr)
        return 2
    return 0 if 200 <= status < 300 else 1


if __name__ == "__main__":
    raise SystemExit(main())
