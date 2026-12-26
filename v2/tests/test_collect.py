"""collect.py 测试：python3 tests/test_collect.py 直接跑。

全程临时数据目录，不碰网络与真实落盘数据。
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import collect
import meter

T0 = 1_700_000_000


def _write_jsonl(dirpath, name, rows):
    with open(os.path.join(dirpath, name), "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def reading(counter="a", used=100, reset_at=T0 + 3600, **kw):
    r = {"limit": 5000, "observed_at": T0 + 60, "pool": "account",
         "remaining": 5000 - used, "reset_at": reset_at,
         "run_id": "x", "used": used}
    if counter is not None:
        r["counter"] = counter
    r.update(kw)
    return r


def stamp(ts=T0 + 120, segment_reset=T0 + 3600, eid="e1", **kw):
    s = {"actor": "bai1", "category": "repo_read", "count": 3,
         "credential_label": "member", "event_id": eid,
         "pool": "account", "segment_reset": segment_reset, "ts": ts}
    s.update(kw)
    return s


class CollectTestBase(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp(prefix="collect-")


class ReadingsTest(CollectTestBase):
    def test_counter_identity_filter_and_shape(self):
        _write_jsonl(self.data, "readings.jsonl", [
            reading("a", used=100), reading("b", used=150),
            reading(None, used=999),  # 无身份旧读数：不猜、不入
        ])
        _write_jsonl(self.data, "stamps.jsonl", [])
        readings, _calls, _reg, stats = collect.collect(self.data)
        self.assertEqual(len(readings), 2)
        self.assertEqual(readings[0], {
            "account": "account", "counter": "A", "via": "account",
            "used": 100, "limit": 5000, "reset_at": T0 + 3600,
            "read_at": T0 + 60})
        self.assertEqual(readings[1]["counter"], "B")
        self.assertEqual(stats["readings_in"], 3)
        self.assertEqual(stats["readings_kept"], 2)
        self.assertEqual(stats["readings_dropped_no_counter"], 1)


class CallsTest(CollectTestBase):
    def setUp(self):
        super().setUp()
        _write_jsonl(self.data, "readings.jsonl", [
            reading("a", reset_at=T0 + 3600),
            reading("b", reset_at=T0 + 5400),
        ])

    def test_segment_reset_direct_and_dedupe(self):
        _write_jsonl(self.data, "stamps.jsonl", [
            stamp(eid="e1"), stamp(eid="e1"),  # 同 event_id 去重
            stamp(eid="e2", credential_label="tssl-org", count=7),
        ])
        _r, calls, registry, stats = collect.collect(self.data)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["reset_at"], T0 + 3600)
        self.assertEqual(calls[0]["id"], "e1")
        self.assertEqual(registry["tssl-org"]["kind"], "org")
        # 第二份 e1 在 collect 侧 seen 集合去重并计数。
        self.assertEqual(stats["calls_dup_event_id"], 1)
        self.assertEqual(stats["calls_kept"], 2)

    def test_segment_reset_zero_placed_by_ts(self):
        _write_jsonl(self.data, "stamps.jsonl", [
            # ts 落在 [T0, T0+3600) 与 [T0+1800, T0+5400) 两窗交叠
            stamp(eid="amb", segment_reset=0, ts=T0 + 2000),
            # 只落 B 窗
            stamp(eid="only-b", segment_reset=0, ts=T0 + 4000),
            # 落不进任何窗
            stamp(eid="out", segment_reset=0, ts=T0 - 10),
        ])
        _r, calls, _reg, stats = collect.collect(self.data)
        by_id = {c["id"]: c for c in calls}
        self.assertEqual(by_id["amb"]["reset_at"], T0 + 3600)
        self.assertEqual(by_id["only-b"]["reset_at"], T0 + 5400)
        self.assertNotIn("out", by_id)
        self.assertEqual(stats["calls_reset_from_ts"], 2)
        self.assertEqual(stats["calls_reset_ambiguous"], 1)
        self.assertEqual(stats["calls_dropped_unplaced"], 1)


class FailureTest(CollectTestBase):
    def test_missing_input_is_error_not_empty(self):
        with self.assertRaises(collect.CollectError):
            collect.collect(self.data)

    def test_bad_json_line_is_error(self):
        with open(os.path.join(self.data, "readings.jsonl"), "w",
                  encoding="utf-8") as f:
            f.write("{not json}\n")
        _write_jsonl(self.data, "stamps.jsonl", [])
        with self.assertRaises(collect.CollectError):
            collect.collect(self.data)


class MainTest(CollectTestBase):
    def test_main_writes_four_files_and_meter_consumes(self):
        _write_jsonl(self.data, "readings.jsonl",
                     [reading("a", used=100),
                      reading("b", used=150)])
        _write_jsonl(self.data, "stamps.jsonl", [stamp()])
        out = os.path.join(self.data, "inputs")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = collect.main(["--data-dir", self.data,
                               "--out", out])
        self.assertEqual(rc, 0)
        for name in ("readings.json", "calls.json", "registry.json",
                     "collect-stats.json"):
            self.assertTrue(os.path.isfile(os.path.join(out, name)),
                            name)
        with open(os.path.join(out, "readings.json"),
                  encoding="utf-8") as f:
            readings = json.load(f)
        with open(os.path.join(out, "calls.json"),
                  encoding="utf-8") as f:
            calls = json.load(f)
        with open(os.path.join(out, "registry.json"),
                  encoding="utf-8") as f:
            registry = json.load(f)
        summary = meter.summarize(readings, calls, registry)
        acct = summary["accounts"]["account"]
        # 双计数器取大，总量 150；归因 3 落 A/B 共窗（reset 相同）
        self.assertEqual(acct["windows"][0]["total"], 150)
        self.assertEqual(acct["windows"][0]["by_actor"],
                         {"bai1": 3})

    def test_main_missing_data_dir_rc1(self):
        with contextlib.redirect_stderr(io.StringIO()):
            rc = collect.main(["--data-dir",
                               os.path.join(self.data, "nope"),
                               "--out", os.path.join(self.data, "o")])
        self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
