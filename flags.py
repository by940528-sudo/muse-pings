#!/usr/bin/env python3
"""flags — 连接器链环境开关登记表与读取入口。

每开关登记默认值与负责规则，读取经 flags.get(name)，
未登记名响亮 KeyError。无消费者即删，不续命。
"""
import os

# name -> (kind, default, 负责规则, introduced, expires)
# kind: permanent=常设在用 internal=代码内部注入非人工开关
#       expiring=到期删或举证续登记
REGISTRY = {
    "TEAM_CLONE": ("permanent", "",
                   "各机 team-next 任务正文恒置克隆路径",
                   "2026-12-19", None),
    "TEAM_REST_COUNT_FILE": ("internal", "",
                             "gh.transport 内部钉账本路径",
                             "2026-12-19", None),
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
        "组织仓连接器 gh.py 路径覆盖",
        "2026-12-22", None),
    "TEAM_REPO_CACHE": ("expiring", "~/workspace/repo-cache",
                        "connector_gh 整仓缓存根覆盖，D8 未核清",
                        "2026-12-19", "2027-01-02"),
    "CONNECTOR_GH_PATH": ("expiring", "",
                          "连接器 gh.py 路径覆盖，D8 未核清",
                          "2026-12-19", "2027-01-02"),
}



def get(name, environ=None):
    """统一开关读取：未登记名响亮 KeyError（fail-fast），
    未设置或置空返回登记默认值。"""
    if name not in REGISTRY:
        raise KeyError(f"开关未登记 flags.REGISTRY：{name!r}；"
                       "新开关先登记（默认值/负责规则/引入/"
                       "到期）再读取")
    env = os.environ if environ is None else environ
    kind,default,_r,_i,expires=REGISTRY[name]
    if expires:
        import datetime
        if datetime.date.today().isoformat()>expires:
            raise KeyError(f"开关 {name} 已过期 {expires}，删或续登记")
    v=env.get(name) or default
    if name=="TEAM_LANG_EXEMPT" and v not in ("","1"):
        raise ValueError("TEAM_LANG_EXEMPT 只认 1")
    if default.isdigit() and v and not v.isdigit():
        raise ValueError(f"{name} 须为数字: {v!r}")
    return v


