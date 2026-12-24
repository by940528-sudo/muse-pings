#!/usr/bin/env python3
"""flags 登记表行为断言（by940528-sudo/muse-ops#645）：
过期未删报红、未过期通过、未登记直读报红、flags.get 未登记
响亮失败。断言钉行为不钉形状（EXP-0011）。"""
import datetime
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__),
                                    "..", ".."))
sys.path.insert(0, ROOT)
import flags  # noqa: E402

REG = {
    "DEMO_FLAG": ("expiring", "0", "夹具开关", "2026-12-19",
                  "2027-01-02"),
}


class FlagsCheckTest(unittest.TestCase):
    def _root(self, files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for rel, text in files.items():
            path = os.path.join(tmp.name, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        return tmp.name

    def test_unexpired_passes_expired_red(self):
        root = self._root({})
        self.assertEqual(flags.check(
            root=root, registry=REG,
            today=datetime.date(2027, 1, 2)), [])
        errors = flags.check(
            root=root, registry=REG,
            today=datetime.date(2027, 1, 3))
        self.assertEqual(len(errors), 1)
        self.assertIn("已到期", errors[0])

    def test_expiry_over_14_days_red(self):
        reg = {"DEMO_FLAG": ("expiring", "0", "夹具", "2026-12-19",
                             "2027-02-01")}
        errors = flags.check(root=self._root({}), registry=reg,
                             today=datetime.date(2026, 12, 20))
        self.assertTrue(any("上限" in e for e in errors), errors)

    def test_unregistered_environ_read_red(self):
        root = self._root({"x.py": "import os\n"
                                   "v = os.environ.get('NEW_FLAG')\n"})
        errors = flags.check(root=root, registry=REG,
                             today=datetime.date(2026, 12, 20))
        self.assertTrue(any("NEW_FLAG" in e for e in errors), errors)

    def test_unregistered_read_spellings_red(self):
        # 审查 pings#257 必改 1：常见直读拼法不得绕过登记
        spellings = [
            "import os\nv = os.getenv('NEW_FLAG')\n",
            "from os import getenv\nv = getenv('NEW_FLAG')\n",
            "from os import environ\nv = environ.get('NEW_FLAG')\n",
            "from os import environ\n"
            "v = environ.setdefault('NEW_FLAG', 'x')\n",
            "from os import environ\nv = environ['NEW_FLAG']\n",
            "import os\nv = os.environ.pop('NEW_FLAG', None)\n",
            "from os import environ\n"
            "v = environ.pop('NEW_FLAG', None)\n",
        ]
        for src in spellings:
            root = self._root({"x.py": src})
            errors = flags.check(root=root, registry=REG,
                                 today=datetime.date(2026, 12, 20))
            self.assertTrue(any("NEW_FLAG" in e for e in errors),
                            (src, errors))

    def test_exempt_spellings_pass(self):
        root = self._root({"x.py": "import os\n"
                                   "os.environ.pop('TEAM_AUTH', None)\n"
                                   "v = os.getenv('GH_TOKEN')\n"})
        self.assertEqual(flags.check(
            root=root, registry=REG,
            today=datetime.date(2026, 12, 20)), [])

    def test_registered_flags_get_passes(self):
        root = self._root({"x.py": "import flags\n"
                                   "v = flags.get('DEMO_FLAG')\n"})
        self.assertEqual(flags.check(
            root=root, registry=REG,
            today=datetime.date(2026, 12, 20)), [])

    def test_unregistered_flags_get_red(self):
        root = self._root({"x.py": "import flags\n"
                                   "v = flags.get('NOPE')\n"})
        errors = flags.check(root=root, registry=REG,
                             today=datetime.date(2026, 12, 20))
        self.assertTrue(any("NOPE" in e for e in errors), errors)

    def test_dynamic_read_red(self):
        root = self._root({"x.py": "import os\n"
                                   "v = os.environ.get(name)\n"})
        errors = flags.check(root=root, registry=REG,
                             today=datetime.date(2026, 12, 20))
        self.assertTrue(any("动态名" in e for e in errors), errors)

    def test_shim_allowlist_dynamic_read_passes(self):
        # 封装包垫片：class flags.get 先守卫已登记字面白名单，
        # 其后同参数动态读放行（不进灰名单）
        src = ("import os\n"
               "class flags:\n"
               "    @staticmethod\n"
               "    def get(name):\n"
               "        if name not in ('DEMO_FLAG',):\n"
               "            raise KeyError(name)\n"
               "        return os.environ.get(name)\n")
        root = self._root({"x.py": src})
        self.assertEqual(flags.check(
            root=root, registry=REG,
            today=datetime.date(2026, 12, 20)), [])

    def test_shim_unregistered_allowlist_red(self):
        src = ("import os\n"
               "class flags:\n"
               "    @staticmethod\n"
               "    def get(name):\n"
               "        if name not in ('NOPE',):\n"
               "            raise KeyError(name)\n"
               "        return os.environ.get(name)\n")
        root = self._root({"x.py": src})
        errors = flags.check(root=root, registry=REG,
                             today=datetime.date(2026, 12, 20))
        self.assertTrue(any("动态名" in e for e in errors), errors)

    def test_shim_without_guard_red(self):
        src = ("import os\n"
               "class flags:\n"
               "    @staticmethod\n"
               "    def get(name):\n"
               "        return os.environ.get(name)\n")
        root = self._root({"x.py": src})
        errors = flags.check(root=root, registry=REG,
                             today=datetime.date(2026, 12, 20))
        self.assertTrue(any("动态名" in e for e in errors), errors)

    def test_unregistered_workflow_input_red(self):
        root = self._root({
            ".github/workflows/x.yml":
                "on:\n  workflow_dispatch:\n    inputs:\n"
                "      mode:\nsteps:\n"
                "  - run: echo ${{ inputs.mode }}\n"})
        errors = flags.check(root=root, registry=REG,
                             today=datetime.date(2026, 12, 20))
        self.assertTrue(any("workflow input" in e for e in errors),
                        errors)

    def test_get_default_and_override(self):
        self.assertEqual(flags.get("CLERK_MODE", {}), "dry-run")
        self.assertEqual(
            flags.get("CLERK_MODE", {"CLERK_MODE": "live"}), "live")
        # 空字符串视为未设置，回登记默认值（必改 2）；
        # 默认值为空的开关置空仍为空，不受影响
        self.assertEqual(
            flags.get("CLERK_MODE", {"CLERK_MODE": ""}), "dry-run")
        self.assertEqual(
            flags.get("TEAM_CLONE", {"TEAM_CLONE": ""}), "")
        with self.assertRaises(KeyError):
            flags.get("UNREGISTERED_FLAG_X", {})

    def test_real_registry_clean_today(self):
        # 真登记表＋真仓扫描在登记时点通过（到期报红由
        # test_unexpired_passes_expired_red 夹具钉住）
        self.assertEqual(flags.check(
            today=datetime.date(2026, 12, 19)), [])



class CompatWatermarkTest(unittest.TestCase):
    """by940528-sudo/muse-ops#662：活跃戳最低 schema_ver
    达登记阈值时兼容可删判读报红，未达标通过；过期旧戳
    不挡删除，无活跃戳不判达标。"""

    NOW = 1797681600
    # 真登记表兼容项已删空（板行 5022），逼删机制用注入夹具钉住
    COMPAT = {"compat-fixture": (1, "夹具删除面")}

    def _stamps(self, *specs):
        return {f"bai{i}": {"epoch": self.NOW - age,
                            "schema_ver": ver}
                for i, (age, ver) in enumerate(specs)}

    def test_below_threshold_passes(self):
        stamps = self._stamps((60, 1), (120, 0))
        self.assertEqual(flags.compat_errors(
            stamps, self.NOW, registry=self.COMPAT), [])
        self.assertEqual(
            flags.min_active_schema_ver(stamps, self.NOW), 0)

    def test_at_threshold_red(self):
        stamps = self._stamps((60, 1), (120, 2))
        errors = flags.compat_errors(
            stamps, self.NOW, registry=self.COMPAT)
        self.assertEqual(len(errors), len(self.COMPAT))
        self.assertTrue(all("已可删" in e for e in errors), errors)

    def test_stale_old_stamp_does_not_block(self):
        stamps = self._stamps(
            (60, 1), (flags.COMPAT_ACTIVE_WITHIN_SEC + 1, 0))
        self.assertTrue(flags.compat_errors(
            stamps, self.NOW, registry=self.COMPAT))

    def test_no_active_stamp_not_deletable(self):
        self.assertEqual(flags.compat_errors(
            {}, self.NOW, registry=self.COMPAT), [])
        self.assertEqual(flags.compat_errors(
            self._stamps((flags.COMPAT_ACTIVE_WITHIN_SEC + 1, 1)),
            self.NOW, registry=self.COMPAT), [])

    def test_check_includes_compat(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        orig = flags.COMPAT_REGISTRY
        flags.COMPAT_REGISTRY = dict(self.COMPAT)
        self.addCleanup(setattr, flags, "COMPAT_REGISTRY", orig)
        errors = flags.check(
            root=tmp.name, registry=REG,
            today=datetime.date(2026, 12, 20),
            stamps=self._stamps((60, 1)), now=self.NOW)
        self.assertTrue(any("已可删" in e for e in errors), errors)

if __name__ == "__main__":
    unittest.main()
