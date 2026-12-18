"""分层依赖 lint（ops#608 方案§6 R0 基线）。

层序：0 传输 -> 1 事实 -> 2 判据 -> 3 呈现 -> 4 命令。
下层不依赖上层。存量违规逐条登记在 KNOWN_VIOLATIONS：新增违规
（登记外上行边）使测试变红；修掉一条必须同批从登记表删掉，
登记表留有已消失的边也变红——登记表只许缩、不许烂。
检测放测试里（方案§2），生产代码不为此加判断。
"""
import ast
import os
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

LAYER = {
    # 0 传输层：REST/打点/凭据通道
    "team_transport": 0, "ghclient": 0, "mech": 0, "execsnap": 0,
    # 1 事实层：板面/world/GitHub 事实的唯一读法
    "ghread": 1, "connector_gh": 1, "worldio": 1, "boardhist": 1,
    "boardsnap": 1, "teamgraph": 1, "ghsource": 1, "bookkeep": 1,
    "iolive": 1,
    # 2 判据层：判据单点
    "teamlib": 2, "derive": 2, "clerk_predicates": 2, "wholeskip": 2,
    "xrepos": 2,
    # 3 呈现层：只呈现不判读
    "wakebrief": 3, "teamquery": 3, "patrol": 3, "metrics_phase0": 3,
    "metrics_daily": 3, "stats_extract": 3, "shadow_diff": 3,
    "reconcile": 3,
    # 4 命令层：只解析与调度
    "team": 4, "doorbell": 4, "clerk": 4, "clerk_actions": 4,
    "clerk_routing": 4, "worldbuild": 4, "longrun_template": 4,
}

# 存量上行边（2026-12-18 基线，ops#608）：事实层模块为解析板面/
# 戳等事实被迫 import 判据层 teamlib——teamlib 混装事实解析与判据
# 是根因，R2/R3 拆分后逐条删除本表对应行。
KNOWN_VIOLATIONS = {
    ("boardhist", "teamlib"),
    ("boardsnap", "teamlib"),
    ("bookkeep", "teamlib"),
    ("ghread", "teamlib"),
    ("ghsource", "teamlib"),
    ("iolive", "teamlib"),
    ("teamgraph", "teamlib"),
    ("worldio", "teamlib"),
}

# 同层/向下但语义越界的具名边：构建调呈现、巡查借呈现层判读、
# 命令入口互调。修掉同批删行，新增同类边须先登记并说明。
KNOWN_SEMANTIC_EDGES = {
    ("worldbuild", "wakebrief"),    # world 构建不应生成呈现文案
    ("worldbuild", "metrics_daily"),  # 构建不应依赖指标呈现
    ("patrol", "teamquery"),        # stuck 判读在呈现层被巡查复用
    ("team", "doorbell"),           # 命令入口互调，应走共享下层
}
WATCHED_SEMANTIC = KNOWN_SEMANTIC_EDGES  # 现阶段只登记存量，不扩围


def local_imports():
    files = ["team"] + [f for f in os.listdir(ROOT) if f.endswith(".py")]
    files += ["clerk/" + f for f in os.listdir(os.path.join(ROOT, "clerk"))
              if f.endswith(".py")]
    edges = set()
    for rel in files:
        mod = os.path.splitext(os.path.basename(rel))[0]
        with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            for name in names:
                if name in LAYER and name != mod:
                    edges.add((mod, name))
    return edges


class LayeringTest(unittest.TestCase):
    def test_every_module_has_a_layer(self):
        files = [f for f in os.listdir(ROOT) if f.endswith(".py")]
        files += [f for f in os.listdir(os.path.join(ROOT, "clerk"))
                  if f.endswith(".py")]
        mods = {os.path.splitext(f)[0] for f in files} | {"team"}
        self.assertEqual(mods - set(LAYER), set(),
                         "新模块必须先登记层级（docs 分层清单）")

    def test_no_new_upward_edges(self):
        upward = {(a, b) for a, b in local_imports()
                  if LAYER[b] > LAYER[a]}
        self.assertEqual(upward - KNOWN_VIOLATIONS, set(),
                         "新增下层依赖上层：判据/事实先找现有单点")
        self.assertEqual(KNOWN_VIOLATIONS - upward, set(),
                         "违规已修掉：同批从 KNOWN_VIOLATIONS 删行")

    def test_semantic_edges_registered(self):
        edges = local_imports()
        self.assertEqual(KNOWN_SEMANTIC_EDGES - edges, set(),
                         "语义越界边已修掉：同批从登记表删行")


if __name__ == "__main__":
    unittest.main(verbosity=2)
