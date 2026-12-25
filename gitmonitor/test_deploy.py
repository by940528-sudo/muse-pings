"""Deploy config + state-rebuild tests (ops#864 items 3-4).

Run: python3 -m unittest gitmonitor.test_deploy
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

try:
    from .aggregate import publish
    from .collector import Store
    from .hostconfig import validate_config
    from .model import AttributionStamp, Reading
    from .rebuild import (
        detect_state_loss, quarantine_orphan_stamps,
        rebuild_ingest_state, rebuild_readings_from_mirror)
except ImportError:  # direct: python3 gitmonitor/test_deploy.py
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    from gitmonitor.aggregate import publish
    from gitmonitor.collector import Store
    from gitmonitor.hostconfig import validate_config
    from gitmonitor.model import AttributionStamp, Reading
    from gitmonitor.rebuild import (
        detect_state_loss, quarantine_orphan_stamps,
        rebuild_ingest_state, rebuild_readings_from_mirror)

HOME = "/home/tester"
RESET = 1_800_000_000


class HostConfig(unittest.TestCase):
    def test_defaults_land_under_home(self):
        cfg = validate_config({}, home=HOME)
        for key in ("data_dir", "out_path", "clone"):
            self.assertTrue(cfg[key].startswith(HOME + "/"), cfg)

    def test_volatile_paths_refused(self):
        for bad in ("/var/lib/gitmonitor", "/etc/gitmonitor",
                    "/opt/muse-pings", "/tmp/gm", "/run/gm"):
            with self.assertRaises(ValueError, msg=bad):
                validate_config({"data_dir": bad}, home=HOME)
            with self.assertRaises(ValueError, msg=bad):
                validate_config(
                    {"out_path": bad + "/payload.json"}, home=HOME)
            with self.assertRaises(ValueError, msg=bad):
                validate_config({"clone": bad}, home=HOME)

    def test_outside_home_and_relative_refused(self):
        with self.assertRaises(ValueError):
            validate_config({"data_dir": "/srv/gitmonitor"},
                            home=HOME)
        with self.assertRaises(ValueError):
            validate_config({"data_dir": "data"}, home=HOME)

    def test_home_paths_accepted_and_expanded(self):
        cfg = validate_config(
            {"data_dir": "~/.local/share/gitmonitor",
             "out_path": "~/payload.json",
             "clone": "~/workspace/muse-pings"}, home=HOME)
        self.assertEqual(cfg["data_dir"],
                         HOME + "/.local/share/gitmonitor")


def seed_window(store, pool="members", reset_at=RESET, total=55):
    store.append_reading(Reading(
        pool=pool, observed_at=reset_at - 60, reset_at=reset_at,
        limit=5000, remaining=5000 - total, used=total,
        run_id="t"))
    store.append_stamp(AttributionStamp(
        ts=reset_at - 1000, pool=pool, actor="bai1",
        category="repo_read", count=20, event_id="e1",
        segment_reset=reset_at))


class Rebuild(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = os.path.join(self.tmp.name, "data")
        self.out = os.path.join(self.tmp.name, "payload.json")
        self.store = Store(self.data)

    def tearDown(self):
        self.tmp.cleanup()

    def test_healthy_state_no_loss(self):
        seed_window(self.store)
        with open(os.path.join(self.data, "ingest-state.json"),
                  "w", encoding="utf-8") as f:
            json.dump({"member_cum": {}}, f)
        self.assertEqual(detect_state_loss(self.data), [])

    def test_missing_state_and_orphan_stamp_detected(self):
        seed_window(self.store)
        self.assertIn("ingest_state_missing",
                      detect_state_loss(self.data))
        with open(os.path.join(self.data, "ingest-state.json"),
                  "w", encoding="utf-8") as f:
            f.write("{corrupt")
        self.assertIn("ingest_state_corrupt",
                      detect_state_loss(self.data))

    def test_rebuild_from_mirror_unwedges_publish(self):
        # Readings lost, stamps survive: stamp_outside_window.
        self.store.append_stamp(AttributionStamp(
            ts=RESET - 1000, pool="members", actor="bai1",
            category="repo_read", count=20, event_id="e1",
            segment_reset=RESET))
        self.assertIn("readings_missing_stamps_present",
                      detect_state_loss(self.data))
        mirror = {"generated_at": RESET, "pools": {"members": {
            "last_reading_at": RESET - 60,
            "windows": [{"reset_at": RESET, "total": 55}]}}}
        self.assertEqual(
            rebuild_readings_from_mirror(self.store, mirror), 1)
        # Idempotent: second rebuild appends nothing.
        self.assertEqual(
            rebuild_readings_from_mirror(self.store, mirror), 0)
        self.assertEqual(quarantine_orphan_stamps(self.store), 0)
        result = publish(self.data, self.out, generated_at=RESET)
        self.assertTrue(result.published, result.violations)

    def test_rebuild_legacy_two_pools_same_reset_once(self):
        # Legacy members+clerk mirrors of one counter/reset rebuild
        # as a single account reading (largest total, never summed);
        # a second call appends nothing and returns 0.
        mirror = {"generated_at": RESET, "pools": {
            "members": {"last_reading_at": RESET - 60, "windows": [
                {"reset_at": RESET, "total": 55}]},
            "clerk": {"last_reading_at": RESET - 30, "windows": [
                {"reset_at": RESET, "total": 70}]}}}
        self.assertEqual(
            rebuild_readings_from_mirror(self.store, mirror), 1)
        readings = self.store.load_readings()
        self.assertEqual(len(readings), 1)
        self.assertEqual(readings[0].pool, "account")
        self.assertEqual(readings[0].used, 70)
        self.assertEqual(
            rebuild_readings_from_mirror(self.store, mirror), 0)
        self.assertEqual(len(self.store.load_readings()), 1)

    def test_rebuild_account_pool_authoritative_over_legacy(self):
        # ops#913: account present => legacy pools beside it are
        # not read; a larger stale legacy total cannot outvote it.
        mirror = {"generated_at": RESET, "pools": {
            "account": {"last_reading_at": RESET - 60, "windows": [
                {"reset_at": RESET, "total": 55}]},
            "members": {"last_reading_at": RESET - 30, "windows": [
                {"reset_at": RESET, "total": 9999}]}}}
        self.assertEqual(
            rebuild_readings_from_mirror(self.store, mirror), 1)
        readings = self.store.load_readings()
        self.assertEqual(len(readings), 1)
        self.assertEqual(readings[0].used, 55)

    def test_orphan_stamp_quarantined_not_dropped(self):
        seed_window(self.store)
        self.store.append_stamp(AttributionStamp(
            ts=RESET + 100, pool="members", actor="bai1",
            category="repo_read", count=3, event_id="orphan1",
            segment_reset=RESET + 3600))
        result = publish(self.data, self.out, generated_at=RESET)
        # The orphan stamp grades error and marks the payload, but
        # no longer freezes publication (ops#872 ruling 2026-12-22);
        # quarantine is what removes it from the ledger.
        self.assertTrue(result.published)
        self.assertIn("stamp_outside_window",
                      [v.code for v in result.violations])
        self.assertEqual(quarantine_orphan_stamps(self.store), 1)
        quarantine = self.store.load_quarantine()
        self.assertEqual(quarantine[0]["reason"],
                         "orphan_stamp_rebuild")
        self.assertEqual(quarantine[0]["count"], 3)
        result = publish(self.data, self.out, generated_at=RESET)
        self.assertTrue(result.published, result.violations)

    def test_ingest_cursors_rebuilt_max_only(self):
        state = rebuild_ingest_state(
            member_stamps=[("bai1", 100), ("bai2", 5)],
            clerk_doc={"gm": {"segments": {"1|clerk-pat|repo_read": 7}},
                       "clerk_reading": {"at": 42}},
            existing={"member_cum": {"bai1": 120},
                      "future_key": {"keep": True}})
        self.assertEqual(state["member_cum"],
                         {"bai1": 120, "bai2": 5})
        self.assertEqual(
            state["clerk_segments"], {"1|clerk-pat|repo_read": 7})
        self.assertEqual(state["clerk_reading_at"], 42)
        self.assertEqual(state["future_key"], {"keep": True})


class SymlinkAndInstall(unittest.TestCase):
    """Review minors: symlink into volatile zone, install target
    validation, no silent overwrite."""

    def setUp(self):
        # Home fixture must not sit under a volatile prefix
        # (/tmp), or validation rightly refuses everything in it.
        repo_root = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
        self.tmp = tempfile.TemporaryDirectory(dir=repo_root)
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)

    def tearDown(self):
        self.tmp.cleanup()

    def test_symlink_into_volatile_zone_refused(self):
        link = os.path.join(self.home, "data")
        os.symlink("/var/lib", link)
        with self.assertRaises(ValueError):
            validate_config({"data_dir": "~/data/gitmonitor"},
                            home=self.home)

    def test_install_write_target_and_overwrite(self):
        from gitmonitor.deploy.install import main
        target = os.path.join(self.home, ".config", "gitmonitor",
                              "config.json")
        self.assertEqual(
            main(["--write", target], home=self.home), 0)
        self.assertTrue(os.path.exists(target))
        # Existing config: refused without --force, kept intact.
        with open(target, encoding="utf-8") as f:
            before = f.read()
        self.assertEqual(
            main(["--write", target], home=self.home), 1)
        with open(target, encoding="utf-8") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(
            main(["--write", target, "--force"], home=self.home), 0)
        # Target itself in a volatile zone: refused.
        self.assertEqual(
            main(["--write", "/var/lib/gitmonitor/config.json"],
                 home=self.home), 1)


class CallerHomeIgnored(unittest.TestCase):
    """A sudo reinstall carries HOME=/root (or no HOME at all);
    rendering must derive the deployment home from the clone
    location and produce byte-identical units either way."""

    def setUp(self):
        # Home fixture must not sit under a volatile prefix
        # (/tmp), or validation rightly refuses everything in it.
        repo_root = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
        self.tmp = tempfile.TemporaryDirectory(dir=repo_root)
        self.home = os.path.realpath(
            os.path.join(self.tmp.name, "home"))
        self.clone = os.path.join(
            self.home, "workspace", "muse-pings")
        deploy_dst = os.path.join(
            self.clone, "gitmonitor", "deploy")
        shutil.copytree(
            os.path.join(repo_root, "gitmonitor", "deploy"),
            deploy_dst,
            ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("__init__.py", "hostconfig.py"):
            shutil.copy(
                os.path.join(repo_root, "gitmonitor", name),
                os.path.join(self.clone, "gitmonitor", name))
        self.config = os.path.join(
            self.home, ".config", "gitmonitor", "config.json")
        os.makedirs(os.path.dirname(self.config))
        os.makedirs(os.path.join(
            self.home, "workspace", "ts-spaces", "git-jian-kong"))
        with open(self.config, "w", encoding="utf-8") as f:
            json.dump({
                "data_dir": "~/workspace/gitmonitor-host/data",
                "out_path":
                    "~/workspace/gitmonitor-host/data/payload.json",
                "clone": "~/workspace/muse-pings",
                "space_dir": "~/workspace/ts-spaces/git-jian-kong",
            }, f)
        self.script = os.path.join(deploy_dst, "install.sh")

    def tearDown(self):
        self.tmp.cleanup()

    def dry_run(self, env):
        proc = subprocess.run(
            ["bash", self.script, "--dry-run"], env=env,
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def test_render_identical_whatever_caller_home(self):
        path = os.environ["PATH"]
        rendered = [
            self.dry_run({"PATH": path, "HOME": "/root"}),
            self.dry_run({"PATH": path, "HOME": self.home}),
            self.dry_run({"PATH": path}),
        ]
        self.assertEqual(rendered[0], rendered[1])
        self.assertEqual(rendered[1], rendered[2])
        self.assertNotIn("/root", rendered[0])
        # All four services pin the derived home and config.
        self.assertEqual(
            rendered[0].count(
                "Environment=HOME=" + self.home + "\n"), 4)
        self.assertEqual(
            rendered[0].count(
                "Environment=GITMONITOR_CONFIG="
                + self.config + "\n"), 4)

    def test_derive_home_from_clone_location(self):
        from gitmonitor.deploy.install import derive_home
        self.assertEqual(derive_home(self.clone), self.home)
        self.assertEqual(
            derive_home("/home/tester/workspace/worktrees/8953"),
            "/home/tester")
        self.assertIsNone(derive_home("/opt/muse-pings"))

    def test_sync_clone_carries_executable_bit(self):
        # ExecStartPre points straight at the script; losing the
        # bit silently skips the pre-round sync (ops#928 residual).
        repo_root = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
        for path in (
                os.path.join(repo_root, "gitmonitor", "deploy",
                             "sync-clone.sh"),
                os.path.join(self.clone, "gitmonitor", "deploy",
                             "sync-clone.sh")):
            self.assertTrue(os.access(path, os.X_OK), path)

    def test_one_click_ignores_caller_home(self):
        # Same sudo trap as install.sh, one wrapper up: the hook
        # registration and data dir must land under the derived
        # home, never the caller's /root.
        os.makedirs(os.path.join(self.clone, "data"))
        for name in ("team-quota-data.jsonl",
                     "team-usage-history.jsonl",
                     "intervention-series.json", "payload.json"):
            path = os.path.join(
                self.clone, "payload.json" if name == "payload.json"
                else os.path.join("data", name))
            with open(path, "w", encoding="utf-8") as f:
                f.write("{}\n")
        os.makedirs(os.path.join(
            self.clone, "gitmonitor", "space"), exist_ok=True)
        script = os.path.join(
            self.clone, "gitmonitor", "deploy",
            "install-one-click.sh")
        outputs = []
        for env in ({"PATH": os.environ["PATH"], "HOME": "/root"},
                    {"PATH": os.environ["PATH"]}):
            proc = subprocess.run(
                ["bash", script, "--dry-run"], env=env,
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            outputs.append(proc.stdout)
        self.assertEqual(outputs[0], outputs[1])
        self.assertIn("部署 home: " + self.home, outputs[0])
        self.assertNotIn("/root", outputs[0])

    def test_check_tilde_config_under_root_home(self):
        proc = subprocess.run(
            ["python3", "-m", "gitmonitor.deploy.install",
             "--check", "~/.config/gitmonitor/config.json"],
            cwd=self.clone,
            env={"PATH": os.environ["PATH"], "HOME": "/root"},
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(self.home, proc.stdout)
        self.assertNotIn("/root", proc.stdout)



class TildeConfigPaths(unittest.TestCase):
    """ops#1008: install.py writes ~/... config paths by default;
    every reader (config values and env overrides alike) must
    expand them. The unexpanded clone in space_aux_build fell
    through to the guard shallow clone and space-sync quota_errored
    on a fresh install."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name
        self.repo_root = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
        # team-next shallow clone present too: an unexpanded
        # ~/... clone must not fall through to it (ops#1008).
        for rel in ("workspace/muse-pings",
                    "workspace/team-next/muse-pings",
                    "data", "space", ".config/gitmonitor"):
            os.makedirs(os.path.join(self.home, rel))
        cfg = {"clone": "~/workspace/muse-pings",
               "data_dir": "~/data", "space_dir": "~/space"}
        with open(os.path.join(
                self.home, ".config/gitmonitor/config.json"),
                "w", encoding="utf-8") as f:
            json.dump(cfg, f)

    def tearDown(self):
        self.tmp.cleanup()

    def run_import(self, module, expr, extra_env=None):
        env = {"PATH": os.environ["PATH"], "HOME": self.home,
               "GITMONITOR_CONFIG":
                   "~/.config/gitmonitor/config.json"}
        env.update(extra_env or {})
        proc = subprocess.run(
            ["python3", "-c",
             f"from gitmonitor.deploy import {module} as m; "
             f"print({expr})"],
            cwd=self.repo_root, env=env,
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def test_space_aux_expands_config_tilde_paths(self):
        out = self.run_import(
            "space_aux_build", "m.CLONE, m.HOST_DATA, m.SPACE")
        self.assertEqual(
            out, " ".join((self.home + "/workspace/muse-pings",
                           self.home + "/data",
                           self.home + "/space")))

    def test_space_aux_expands_env_tilde_paths(self):
        out = self.run_import(
            "space_aux_build", "m.HOST_DATA, m.SPACE",
            {"GITMONITOR_DATA_DIR": "~/env-data",
             "GITMONITOR_SPACE_DIR": "~/env-space"})
        self.assertEqual(
            out, " ".join((self.home + "/env-data",
                           self.home + "/env-space")))

    def test_stale_series_expands_tilde_paths(self):
        out = self.run_import("stale_series", "m.HOST_DATA")
        self.assertEqual(out, self.home + "/data")
        out = self.run_import(
            "stale_series", "m.HOST_DATA",
            {"GITMONITOR_DATA_DIR": "~/env-data"})
        self.assertEqual(out, self.home + "/env-data")


class SyncCloneFailLoud(unittest.TestCase):
    """ops#928 supplement (comment 8008274172): sync-clone.sh must
    never swallow a sync failure as exit 0 with no log line. Every
    unsyncable state exits non-zero with the reason on stderr
    (journal-visible under systemd); only synced/ahead/just
    fast-forwarded exits 0."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        self.origin = os.path.join(root, "origin.git")
        self.seed = os.path.join(root, "seed")
        self.clone = os.path.join(root, "clone")
        self.git("init", "--bare", "-b", "main", self.origin)
        self.git("clone", "--quiet", self.origin, self.seed)
        self.git("-C", self.seed, "config", "user.email", "t@t")
        self.git("-C", self.seed, "config", "user.name", "t")
        self.commit(self.seed, "a.txt", "one\n", "one")
        self.git("-C", self.seed, "push", "--quiet", "origin", "main")
        self.git("clone", "--quiet", self.origin, self.clone)
        self.git("-C", self.clone, "config", "user.email", "t@t")
        self.git("-C", self.clone, "config", "user.name", "t")
        repo_root = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
        self.script = os.path.join(
            repo_root, "gitmonitor", "deploy", "sync-clone.sh")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        proc = subprocess.run(["git", *args], capture_output=True,
                              text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def commit(self, repo, name, text, msg):
        with open(os.path.join(repo, name), "w", encoding="utf-8") as f:
            f.write(text)
        self.git("-C", repo, "add", name)
        self.git("-C", repo, "commit", "--quiet", "-m", msg)

    def advance_origin(self):
        self.commit(self.seed, "b.txt", "two\n", "two")
        self.git("-C", self.seed, "push", "--quiet", "origin", "main")

    def run_sync(self, clone=None):
        env = {"PATH": os.environ["PATH"],
               "GITMONITOR_CLONE": clone or self.clone,
               "HOME": self.tmp.name}
        return subprocess.run(["bash", self.script], env=env,
                              capture_output=True, text=True)

    def test_up_to_date_exits_zero(self):
        proc = self.run_sync()
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_behind_clean_fast_forwards(self):
        self.advance_origin()
        proc = self.run_sync()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            self.git("-C", self.clone, "rev-parse", "HEAD"),
            self.git("-C", self.seed, "rev-parse", "HEAD"))

    def test_bad_remote_fails_loud(self):
        # The ops#928 acceptance case: break the remote URL, the
        # script must exit non-zero with git's reason on stderr.
        self.git("-C", self.clone, "remote", "set-url", "origin",
                 os.path.join(self.tmp.name, "no-such-repo.git"))
        proc = self.run_sync()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("sync-clone:", proc.stderr)
        self.assertIn("fetch", proc.stderr)

    def test_dirty_behind_fails_loud(self):
        self.advance_origin()
        with open(os.path.join(self.clone, "a.txt"), "a",
                  encoding="utf-8") as f:
            f.write("dirty\n")
        proc = self.run_sync()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("dirty", proc.stderr)
        self.assertIn("a.txt", proc.stderr)

    def test_diverged_fails_loud(self):
        self.advance_origin()
        self.commit(self.clone, "c.txt", "local\n", "local")
        proc = self.run_sync()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("diverged", proc.stderr)

    def test_tilde_clone_env_expands(self):
        # GITMONITOR_CLONE in ~/... form (ops#1008 class): HOME is
        # the tmp root, clone sits at $HOME/clone.
        proc = self.run_sync(clone="~/clone")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_missing_clone_fails_loud(self):
        proc = self.run_sync(
            clone=os.path.join(self.tmp.name, "missing"))
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("sync-clone:", proc.stderr)


class OneClickGaps(unittest.TestCase):
    """一键安装四缺口：布局判定/host_id/钩子参数/验收判定。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(
            dir=os.path.expanduser("~/workspace"))
        self.home = os.path.join(self.tmp.name, "home")
        self.clone = os.path.join(
            self.home, "workspace", "muse-pings")
        repo_root = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
        shutil.copytree(
            os.path.join(repo_root, "gitmonitor"),
            os.path.join(self.clone, "gitmonitor"),
            ignore=shutil.ignore_patterns("__pycache__"))
        self.script = os.path.join(
            self.clone, "gitmonitor", "deploy",
            "install-one-click.sh")
        self.env = {"PATH": os.environ["PATH"], "HOME": self.home}

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, *args):
        return subprocess.run(
            ["bash", self.script, *args], env=self.env,
            capture_output=True, text=True)

    def test_repo_layout_dry_run_without_packaged_data(self):
        # 仓内布局无 data//payload.json，dry-run 不再报错退出。
        proc = self.run_script("--dry-run")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("布局: repo", proc.stdout)
        self.assertIn("跳过打包数据检查", proc.stdout)

    def test_refuses_install_without_host_id(self):
        proc = self.run_script()
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--host-id", proc.stderr)

    def test_prefix_writes_host_id(self):
        prefix = os.path.join(self.tmp.name, "prefix")
        proc = self.run_script(
            "--prefix", prefix, "--host-id", "bai16",
            "--primary-host", "bai0")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(os.path.join(prefix, "config.json")) as f:
            cfg = json.load(f)
        self.assertEqual(cfg["host_id"], "bai16")
        self.assertEqual(cfg["primary_host"], "bai0")

    def test_install_py_write_and_set_host(self):
        from gitmonitor.deploy.install import main as install_main
        cfg_path = os.path.join(
            self.home, ".config", "gitmonitor", "config.json")
        os.makedirs(os.path.dirname(cfg_path))
        self.assertEqual(install_main(
            ["--write", cfg_path, "--host-id", "bai16"],
            home=self.home), 0)
        with open(cfg_path) as f:
            self.assertEqual(json.load(f)["host_id"], "bai16")
        self.assertEqual(install_main(
            ["--set-host", cfg_path, "--host-id", "bai6",
             "--primary-host", "bai0"], home=self.home), 0)
        with open(cfg_path) as f:
            cfg = json.load(f)
        self.assertEqual(
            (cfg["host_id"], cfg["primary_host"]), ("bai6", "bai0"))
        self.assertEqual(install_main(
            ["--set-host", cfg_path], home=self.home), 1)

    def test_check_payload_acceptance(self):
        from gitmonitor.deploy.install import check_payload
        now = 1_800_000_000
        good = {"schema": 2, "generated_at": now - 60,
                "pools": {"account": {}},
                "collector_code": {"code_stale": False}}
        self.assertEqual(
            check_payload(good, host_id="bai16", now=now), [])
        # 备机 out_path 是主镜像副本，host_id 可为 primary/缺失。
        self.assertEqual(check_payload(
            dict(good, host_id="bai0"), host_id="bai16",
            now=now), [])
        for bad in (dict(good, schema=1),
                    dict(good, pools={"members": {}}),
                    dict(good, generated_at=now - 7200),
                    dict(good, collector_code={"code_stale": True})):
            self.assertTrue(
                check_payload(bad, host_id="bai16", now=now), bad)

    def test_check_payload_rejects_pre_install_payload(self):
        # 装前已存在的新鲜 payload 不验收，装后新 payload 才通过。
        from gitmonitor.deploy.install import check_payload
        now = 1_800_000_000
        install_start = now - 120
        stale_but_fresh = {
            "schema": 2, "generated_at": install_start - 60,
            "pools": {"account": {}},
            "collector_code": {"code_stale": False}}
        problems = check_payload(
            stale_but_fresh, host_id="bai16", now=now,
            not_before=install_start)
        self.assertTrue(
            any("not after install start" in p for p in problems),
            problems)
        after = dict(stale_but_fresh,
                     generated_at=install_start + 60)
        self.assertEqual(check_payload(
            after, host_id="bai16", now=now,
            not_before=install_start), [])

    def test_prefix_rerun_updates_host_id(self):
        prefix = os.path.join(self.tmp.name, "prefix")
        proc = self.run_script(
            "--prefix", prefix, "--host-id", "bai16",
            "--primary-host", "bai0")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.run_script(
            "--prefix", prefix, "--host-id", "bai6",
            "--primary-host", "bai9")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(os.path.join(prefix, "config.json")) as f:
            cfg = json.load(f)
        self.assertEqual(cfg["host_id"], "bai6")
        self.assertEqual(cfg["primary_host"], "bai9")



if __name__ == "__main__":
    unittest.main()
