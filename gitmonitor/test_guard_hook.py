"""守护钩子 shell 回归（by940528-sudo/muse-pings#442 返工）。

Run: python3 -m unittest gitmonitor.test_guard_hook
隔离：GITMONITOR_* 覆盖全部路径，假 git 只应答 fetch/show/diff，
假 runtime 把 silent/wake 打到 stdout。钉住：源快照过期不报
self-healed 且进唤醒/冷却；源新鲜 silent 且 host 与封装包同步；
host 新鲜而封装包缺失时补同步；payload 缺失报 payload_missing。
"""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

GUARD = Path(__file__).parent / "deploy" / "hooks" / "gitmonitor-guard.sh"
SHIM = Path(__file__).parent / "deploy" / "hooks" / "gitmonitor-guard-shim.sh"


class GuardHook(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.host = root / "host"
        self.pkg = root / "pkg" / "payload.json"
        self.space = root / "space" / "payload.json"
        self.state = root / "state.json"
        self.src = root / "src.json"
        (root / "clone" / ".git").mkdir(parents=True)
        bindir = root / "bin"
        bindir.mkdir()
        fake_git = bindir / "git"
        fake_git.write_text(
            "#!/usr/bin/env bash\n"
            'case "$*" in *diff*) exit 1;; *fetch*) exit 0;;'
            ' *checkout*) mkdir -p "$(dirname "$GITMONITOR_LOGIC")";'
            ' cp "$FAKE_LOGIC" "$GITMONITOR_LOGIC";;'
            ' *show*) cat "$FAKE_SRC";; *) exit 0;; esac\n')
        fake_git.chmod(0o755)
        runtime = root / "runtime.sh"
        runtime.write_text(
            'silent() { echo "SILENT $1 $2"; }\n'
            'wake() { echo "WAKE $1 $2"; }\n')
        self.env = {
            **os.environ,
            "PATH": f"{bindir}:{os.environ['PATH']}",
            "HATCH_HOOK_RUNTIME": str(runtime),
            "FAKE_SRC": str(self.src),
            "GITMONITOR_CLONE": str(root / "clone"),
            "GITMONITOR_HOST_DATA": str(self.host),
            "GITMONITOR_PKG_PAYLOAD": str(self.pkg),
            "GITMONITOR_SPACE_PAYLOAD": str(self.space),
            "GITMONITOR_DEF": str(root / "def.json"),
            "GITMONITOR_STATE": str(self.state),
        }
        self.now = int(time.time())

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, gen):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"generated_at": gen, "snapshot": {}, "pools": {}}))

    def run_guard(self):
        out = subprocess.run(
            ["bash", str(GUARD)], env=self.env,
            capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout

    def test_stale_source_wakes_not_self_healed(self):
        self.write(self.host / "payload.json", self.now - 7200)
        self.write(self.src, self.now - 7200)
        out = self.run_guard()
        self.assertIn("WAKE", out)
        self.assertIn("source_stale", out)
        self.assertNotIn("self-healed", out)
        self.assertTrue(self.state.exists())
        # 冷却期内再跑只 silent，不重复 wake、不清状态
        out = self.run_guard()
        self.assertIn("self_heal_failed_cooldown", out)
        self.assertNotIn("WAKE", out)
        self.assertTrue(self.state.exists())

    def test_fresh_source_heals_both_copies(self):
        self.state.write_text('{"last_wake": 1}')
        self.write(self.src, self.now - 60)
        out = self.run_guard()
        self.assertIn("SILENT snapshot self-healed", out)
        for path in (self.host / "payload.json", self.pkg):
            self.assertEqual(
                json.loads(path.read_text())["generated_at"],
                self.now - 60)
        self.assertFalse(self.state.exists())

    def test_missing_payload_reports_missing_not_epoch_age(self):
        self.write(self.src, self.now - 7200)
        out = self.run_guard()
        self.assertIn("payload_missing", out)
        self.assertIn('"age_min":null', out)

    def test_shim_execs_clone_logic(self):
        # 注册薄壳、逻辑走克隆：薄壳须 exec 到逻辑并自愈，
        # 防只拷盘上文件被运行时覆盖回旧版（2026-12-24 根因）
        self.write(self.src, self.now - 60)
        env = {**self.env, "GITMONITOR_LOGIC": str(GUARD)}
        out = subprocess.run(
            ["bash", str(SHIM)], env=env,
            capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("SILENT snapshot self-healed", out.stdout)

    def test_shim_restores_deleted_or_corrupt_clone_logic(self):
        # 克隆在但逻辑被删/损坏：薄壳须从克隆 git 恢复该文件再 exec，
        # 不能因克隆目录还在就跳过自愈落封装包/wake（bai9 复审打回点）
        logic = (Path(self.env["GITMONITOR_CLONE"]) / "gitmonitor"
                 / "deploy" / "hooks" / "gitmonitor-guard.sh")
        for corrupt in (False, True):
            with self.subTest(corrupt=corrupt):
                if corrupt:
                    logic.parent.mkdir(parents=True, exist_ok=True)
                    logic.write_text("if then broken\n")
                elif logic.exists():
                    logic.unlink()
                self.write(self.src, self.now - 60)
                (self.host / "payload.json").unlink(missing_ok=True)
                env = {**self.env, "GITMONITOR_LOGIC": str(logic),
                       "GITMONITOR_PKG_LOGIC": str(logic) + ".pkg",
                       "FAKE_LOGIC": str(GUARD)}
                out = subprocess.run(
                    ["bash", str(SHIM)], env=env,
                    capture_output=True, text=True, timeout=30)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertIn("SILENT snapshot self-healed", out.stdout)
                self.assertEqual(logic.read_text(), GUARD.read_text())

    def test_fresh_host_resyncs_missing_pkg(self):
        self.write(self.host / "payload.json", self.now - 60)
        out = self.run_guard()
        self.assertIn("SILENT snapshot fresh", out)
        self.assertEqual(
            json.loads(self.pkg.read_text())["generated_at"],
            self.now - 60)


    def test_stub_space_payload_resynced(self):
        # 残桩只有 generated_at 且时间新鲜：不得算有数据，须补同步完整版
        self.write(self.host / "payload.json", self.now - 60)
        self.space.parent.mkdir(parents=True, exist_ok=True)
        self.space.write_text(json.dumps({"generated_at": self.now}))
        out = self.run_guard()
        self.assertIn("SILENT snapshot fresh", out)
        data = json.loads(self.space.read_text())
        self.assertEqual(data["generated_at"], self.now - 60)
        self.assertIn("snapshot", data)

    def test_consumes_guard_wake_file_into_agent_wake(self):
        # 9726: space-sync 前端检查把唤醒写进 guard-wake.json，钩子
        # 须消费成 agent 唤醒（此前无人消费，唤醒躺文件里）；消费后
        # 文件消失、次轮不再重复唤醒。
        self.write(self.host / "payload.json", self.now - 60)
        clone = Path(self.env["GITMONITOR_CLONE"])
        (clone / "gitmonitor").mkdir(parents=True, exist_ok=True)
        shutil.copy(Path(__file__).parent / "guard.py",
                    clone / "gitmonitor" / "guard.py")
        self.host.mkdir(parents=True, exist_ok=True)
        wake_file = self.host / "guard-wake.json"
        wake_file.write_text(json.dumps({
            "at": self.now, "faults": ["space_frontend_stale"],
            "wake": True, "reason": "publish", "detail": {},
            "wakes": [{"wake_id": "space-frontend:1:abc",
                       "source": "space-frontend", "at": self.now,
                       "faults": ["space_frontend_stale"],
                       "reason": "publish",
                       "detail": {"changed_files": ["client/src/App.tsx"]}}]}))
        out = self.run_guard()
        self.assertIn("WAKE gitmonitor guard wake", out)
        self.assertIn("space_frontend_stale", out)
        self.assertFalse(wake_file.exists())
        out = self.run_guard()
        self.assertNotIn("WAKE", out)


if __name__ == "__main__":
    unittest.main()
