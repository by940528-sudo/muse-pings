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
        # clerk 独有：push board/** + 文员 schedule
        self.assertIn('paths: ["board/**"]', t)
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
        self.assertEqual(t.count("python3 -m reconciler"), 1)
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
                 t.index("Run world publish")]
        self.assertEqual(order, sorted(order))

    def test_patrol_commit_excludes_inbox(self):
        # by940528-sudo/muse-ops#650：巡查产物改发 world 分支，
        # 不再提交 main。巡查/发布重同步与巡查提交步均只碰
        # board（inbox 已不在 main，restore/add 含 inbox 会失败
        # 或把产物带回 main）。
        t = self.text
        self.assertIn("Commit patrol board changes", t)
        # 迁移第二步 2b：提交步只提交触碰路径到写目标分支，
        # 不再整目录 git add board 后在 main commit/rebase。
        self.assertIn("python3 patrol.py --commit-board", t)
        self.assertNotIn("git add board", t)
        self.assertNotIn("git add inbox", t)
        self.assertNotIn("-- board inbox", t)
        self.assertIn(
            "            git restore -q --source=origin/main "
            "--worktree -- board\n", t)

    def test_board_restore_tolerates_absent_main_board(self):
        # 活板迁孤儿分支后 main 可无 board/（残留行文件删尽）：
        # 三处重同步（sync/巡查/world 发布）restore 前须以
        # ls-tree 守卫，缺席只建空目录；裸 restore 以 pathspec
        # 不匹配整步失败、文员关单扫描随之停摆
        # （by940528-sudo/muse-ops#798 复盘）。
        t = self.text
        guard = ("if git ls-tree -d --name-only origin/main "
                 "board | grep -qx board; then")
        self.assertEqual(t.count(guard), 3)
        self.assertEqual(t.count("mkdir -p board"), 3)
        self.assertNotIn(
            "\n          git restore -q --source=origin/main "
            "--worktree -- board\n", t)
        self.assertNotIn("-- board metrics/rest-clerk.json", t)

    def test_leg_gates_preserve_old_trigger_semantics(self):
        t = self.text
        # 文员腿：repository_dispatch 与 world schedule 不跑
        self.assertIn(
            "github.event_name != 'repository_dispatch'", t)
        self.assertIn(
            f"github.event.schedule == '{WORLD_CRON}'", t)
        # publish 腿：push 与 clerk schedule 不发布，apply
        # 失败不拦发布
        self.assertIn("!cancelled()", t)
        self.assertIn("github.event_name != 'push'", t)
        # 巡查只随文员 schedule（非 world schedule）/push/dispatch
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
