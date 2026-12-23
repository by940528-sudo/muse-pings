#!/usr/bin/env python3
"""reconcile workflow 合成结构断言（by940528-sudo/muse-ops#654，
工具重构二轮终稿第 14 条）。

验收口径机械钉住：
①仓内仅一个 reconcile workflow 订阅原触发面（clerk.yml 与
  world.yml 两旧触发并集），两旧文件不存在；
②单 job、单 checkout、reconciler/worldrun 入口各至多一处
  调用，步序 sync→derive/apply→巡查→publish，腿门控保持
  两旧各自触发语义（不借合并扩大任一腿的 REST 面）；
③既有测试绿由全量测试面另行保证，本文件只钉结构契约。

文本断言而非 YAML 解析：CI 裸 python 无 yaml 依赖，触发面
与门控表达式本就是要钉住的契约原文。
"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
WF = os.path.join(ROOT, ".github", "workflows")
CLERK_CRON = "4,19,34,49 * * * *"
WORLD_CRON = "*/10 * * * *"


def read(name):
    with open(os.path.join(WF, name), encoding="utf-8") as f:
        return f.read()


class ReconcileWorkflowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = read("reconcile.yml")

    def test_old_workflows_gone(self):
        for name in ("clerk.yml", "world.yml", "world-shadow.yml",
                     "patrol.yml"):
            self.assertFalse(
                os.path.exists(os.path.join(WF, name)),
                f"{name} 不得存在（ops#654 合成后两旧同批删除）")
        # 订阅对账触发面的 workflow 恰一个：其余 workflow
        # （mech-gates/pr-antibloat）不得订阅 repository_dispatch
        # 或两条对账 cron。
        for name in sorted(os.listdir(WF)):
            if name == "reconcile.yml" or not name.endswith(".yml"):
                continue
            other = read(name)
            self.assertNotIn("repository_dispatch", other, name)
            self.assertNotIn(CLERK_CRON, other, name)
            self.assertNotIn(WORLD_CRON, other, name)

    def test_trigger_surface_is_union_of_old(self):
        t = self.text
        self.assertIn("name: reconcile", t)
        # 两旧共同事件腿
        self.assertIn(
            "pull_request:\n    types: [opened, synchronize, "
            "reopened, edited, closed]", t)
        self.assertIn("issues:\n    types: [closed]", t)
        self.assertIn("issue_comment:\n    types: [created]", t)
        # clerk 独有：文员 schedule；main 上无 board/，
        # 不再有 main board/** push 触发（board 分支 push
        # 无 workflow 定义，靠 schedule＋事件腿，ops#685）
        self.assertNotIn('paths: ["board/**"]', t)
        self.assertIn(f'cron: "{CLERK_CRON}"', t)
        # world 独有：repository_dispatch + world schedule
        self.assertIn(
            "repository_dispatch:\n    types: [cross-repo-event]", t)
        self.assertIn(f'cron: "{WORLD_CRON}"', t)
        # dispatch 单一 mode：dry-run 缺省、live 全开
        self.assertIn("options: [dry-run, live]", t)
        self.assertIn("default: dry-run", t)
        self.assertEqual(t.count("workflow_dispatch:"), 1)

    def test_single_job_single_checkout_single_entries(self):
        t = self.text
        jobs = re.findall(r"^  (\w[\w-]*):\n    runs-on:", t, re.M)
        self.assertEqual(jobs, ["reconcile"])
        self.assertEqual(t.count("actions/checkout@"), 1)
        # 对账入口一处 + job 起点 gm 探针（逐 job
        # 对账起点读数，dry-run 只打日志）+ 末尾 gm 统一
        # 发射一处（ops#872）
        self.assertEqual(t.count("python3 -m reconciler"), 3)
        self.assertEqual(t.count("reconciler.gm_flush"), 2)
        self.assertIn("Probe gm counters at job start", t)
        # 起点探针是诊断步：失败不许跳过文员腿。
        self.assertEqual(t.count("continue-on-error: true"), 1)
        self.assertEqual(t.count("python3 worldrun.py publish"), 1)
        self.assertEqual(t.count("python3 patrol.py --emit-row"), 1)
        self.assertEqual(t.count("concurrency:"), 1)
        self.assertIn("group: reconcile", t)

    def test_step_order_sync_apply_patrol_publish(self):
        t = self.text
        order = [t.index("Sync board snapshot"),
                 t.index("Run reconciler"),
                 t.index("Run patrol"),
                 t.index("Commit patrol"),
                 t.index("Run world publish"),
                 t.index("- name: Emit gm attribution")]
        self.assertEqual(order, sorted(order))

    def test_gm_attribution_shared_ledger_three_actors(self):
        # ops#872：三进程共用账本文件（checkout 后一步写
        # $GITHUB_ENV 单点下发）、各步 TEAM_GM_ACTOR 分
        # clerk/patrol/world、末尾统一发射；任一腿真跑过
        # 才发射，腿全跳过不写。
        t = self.text
        self.assertEqual(t.count("TEAM_REST_COUNT_FILE="), 1)
        self.assertIn(
            'echo "TEAM_REST_COUNT_FILE='
            '$RUNNER_TEMP/gm-ledger.json" >> "$GITHUB_ENV"', t)
        # 下发步在 checkout 后、三腿之前
        self.assertLess(t.index("actions/checkout@"),
                        t.index("- name: Set gm ledger path"))
        self.assertLess(t.index("- name: Set gm ledger path"),
                        t.index("Run reconciler"))
        for actor in ("clerk", "patrol", "world"):
            self.assertIn(f"TEAM_GM_ACTOR: {actor}", t)
        self.assertIn("steps.patrol.outcome", t)
        self.assertIn("steps.world.outcome", t)
        self.assertIn("--mode \"$CLERK_MODE\"", t)

    def test_gm_legs_present_hooks_three_legs(self):
        # by940528-sudo/muse-ops#872 条件1：三腿入口各登记
        # legs_present（零花费也 present），gm_flush 发射步
        # 本身不登记（它不是腿，不冒充 clerk present）。
        for rel in ("reconciler/entry.py", "patrol.py",
                    "worldrun.py"):
            with open(os.path.join(ROOT, rel),
                      encoding="utf-8") as f:
                self.assertIn("register_gm_leg", f.read(), rel)
        with open(os.path.join(ROOT, "reconciler",
                               "gm_flush.py"),
                  encoding="utf-8") as f:
            self.assertNotIn("register_gm_leg", f.read())

    def test_no_runner_context_in_job_env(self):
        # job 级 env 可用上下文不含 runner（GitHub contexts
        # 可用性表）：置 ${{ runner.* }} 使 workflow 整体
        # 无效——schedule 不触发、push 即时失败且无 jobs，
        # 2026-12-22 reconcile 因此停摆、world 快照过期
        # （by940528-sudo/muse-ops#379）。全仓 workflow 的
        # job env 块（4 空格 env: + 6 空格条目）一律禁
        # runner 上下文；step env（8/10 空格）不在此列。
        for name in sorted(os.listdir(WF)):
            if not name.endswith(".yml"):
                continue
            text = read(name)
            for block in re.findall(
                    r"^    env:\n((?:^      .*\n)+)",
                    text, re.M):
                self.assertNotIn("${{ runner.", block, name)

    def test_patrol_commit_excludes_inbox(self):
        # by940528-sudo/muse-ops#650：巡查产物改发 world 分支，
        # 不再提交 main。巡查/发布重同步与巡查提交步均只碰
        # board（inbox 已不在 main，restore/add 含 inbox 会失败
        # 或把产物带回 main）。
        t = self.text
        self.assertIn("Commit patrol board changes", t)
        # 提交步只提交触碰路径到 board 分支，不再整目录
        # git add board 后在 main commit/rebase。
        self.assertIn("python3 patrol.py --commit-board", t)
        self.assertNotIn("git add board", t)
        self.assertNotIn("git add inbox", t)
        self.assertNotIn("-- board inbox", t)

    def test_no_board_restore_from_main(self):
        # 活板正本在孤儿分支、main 无 board/（by940528-sudo/
        # muse-ops#685「切后不留残余」）：三处重同步（sync/
        # 巡查/world 发布）不得再 restore board、不得留
        # ls-tree 守卫或 mkdir 兜底——守卫是对已不存在路径的
        # 残余防御。下游 reconciler/patrol/worldio 各自显式
        # fetch 后只读 board 分支；patrol 腿 board/ 缺席时
        # materialize_board 以 os.makedirs 自建目录物化。
        t = self.text
        self.assertNotIn("双读", t)
        self.assertNotIn("--worktree -- board", t)
        self.assertNotIn("ls-tree -d --name-only origin/main", t)
        self.assertNotIn("mkdir -p board", t)
        self.assertNotIn("-- board metrics/rest-clerk.json", t)
        # 非 board 的同步面不动：metrics 与 stamps restore 在位。
        self.assertIn("--worktree -- metrics/rest-clerk.json", t)
        self.assertIn("--worktree -- stamps", t)

    def test_leg_gates_preserve_old_trigger_semantics(self):
        t = self.text
        # 文员腿：repository_dispatch 与 world schedule 不跑
        self.assertIn(
            "github.event_name != 'repository_dispatch'", t)
        self.assertIn(
            f"github.event.schedule == '{WORLD_CRON}'", t)
        # publish 腿：clerk schedule 不发布，apply 失败不拦
        # 发布；无 push 触发（board 分支 push 无 workflow）
        self.assertIn("!cancelled()", t)
        self.assertNotIn("github.event_name == 'push'", t)
        self.assertNotIn("github.event_name != 'push'", t)
        # 巡查只随文员 schedule（非 world schedule）/dispatch
        self.assertIn(
            f"github.event.schedule == '{CLERK_CRON}'", t)
        patrol_if = re.search(
            r"Run patrol.*?if: \$\{\{ (.*?) \}\}", t, re.S).group(1)
        self.assertIn(CLERK_CRON, patrol_if)
        self.assertNotIn(WORLD_CRON, patrol_if)
        # dispatch mode 单点派生两腿模式，自动轮 live/publish
        self.assertIn("inputs.mode == 'live' && 'publish'", t)


if __name__ == "__main__":
    unittest.main()
