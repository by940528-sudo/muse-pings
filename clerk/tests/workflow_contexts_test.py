#!/usr/bin/env python3
"""workflow 上下文可用性守卫用例（合成文本钉行为契约）。

真实 workflow 的整仓扫描由 mech-gates 直接跑守卫本体，
本文件只钉判定行为：事故旧形（job env 置 runner 上下文）
必红、新形（step env / GITHUB_ENV 下发）必绿，以及其余
键位置的整类误用（顶层 env、job if、runs-on、strategy、
steps if、concurrency、reusable with 等）逐类覆盖。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from gates.workflow_contexts import check_text  # noqa: E402


def errs(text):
    return [e for _, e in check_text(text)]


def wf(body):
    return "name: t\non: push\n" + body


class WorkflowContextsTest(unittest.TestCase):
    def test_job_env_runner_old_form_red(self):
        text = wf(
            "jobs:\n  a:\n    runs-on: ubuntu-latest\n"
            "    env:\n"
            "      F: ${{ runner.temp }}/x.json\n"
            "    steps:\n      - run: echo hi\n")
        self.assertTrue(any("runner" in e and "jobs.*.env" in e
                            for e in errs(text)), errs(text))

    def test_step_env_runner_and_github_env_green(self):
        text = wf(
            "jobs:\n  a:\n    runs-on: ubuntu-latest\n"
            "    env:\n"
            "      M: ${{ inputs.mode || 'live' }}\n"
            "      T: ${{ secrets.TOK }}\n"
            "    steps:\n"
            "      - run: echo \"F=$RUNNER_TEMP/x\" >> \"$GITHUB_ENV\"\n"
            "      - name: s\n"
            "        env:\n"
            "          D: ${{ runner.temp }}/team-clone\n"
            "          S: ${{ steps.prev.outcome }}\n"
            "        run: echo ok\n")
        self.assertEqual(errs(text), [])

    def test_top_level_and_job_keys(self):
        cases = [
            # (片段, 应红的上下文名或 None 表示应绿)
            ("env:\n  A: ${{ runner.temp }}\n", "runner"),
            ("env:\n  A: ${{ secrets.TOK }}\n", None),
            ("concurrency: ${{ env.X }}\n", "env"),
            ("concurrency: ${{ github.ref }}\n", None),
            ("run-name: ${{ secrets.TOK }}\n", "secrets"),
        ]
        for frag, bad in cases:
            got = errs(wf(frag + "jobs:\n  a:\n"
                          "    runs-on: ubuntu-latest\n"
                          "    steps:\n      - run: echo hi\n"))
            if bad:
                self.assertTrue(any(bad in e for e in got),
                                (frag, got))
            else:
                self.assertEqual(got, [], frag)

    def test_job_level_keys(self):
        def job(frag):
            return wf("jobs:\n  a:\n" + frag +
                      "    steps:\n      - run: echo hi\n")
        red = [
            ("    if: ${{ secrets.TOK != '' }}\n"
             "    runs-on: ubuntu-latest\n", "secrets"),
            ("    if: env.X == '1'\n"
             "    runs-on: ubuntu-latest\n", "env"),
            ("    runs-on: ${{ env.RUNNER }}\n", "env"),
            ("    strategy:\n      matrix:\n"
             "        os: [\"${{ matrix.os }}\"]\n"
             "    runs-on: ubuntu-latest\n", "matrix"),
            ("    with:\n      tok: ${{ secrets.TOK }}\n"
             "    uses: ./.github/workflows/x.yml\n", "secrets"),
            ("    name: ${{ runner.os }}\n"
             "    runs-on: ubuntu-latest\n", "runner"),
            ("    environment:\n"
             "      url: ${{ secrets.URL }}\n"
             "    runs-on: ubuntu-latest\n", "secrets"),
            ("    container:\n      env:\n"
             "        A: ${{ steps.s.outputs.v }}\n"
             "    runs-on: ubuntu-latest\n", "steps"),
        ]
        for frag, bad in red:
            got = errs(job(frag))
            self.assertTrue(any(bad in e for e in got),
                            (frag, got))
        green = [
            "    if: ${{ github.ref == 'refs/heads/main' }}\n"
            "    runs-on: ${{ matrix.os }}\n",
            "    outputs:\n"
            "      o: ${{ steps.s.outputs.v }}\n"
            "    runs-on: ubuntu-latest\n",
            "    environment:\n"
            "      url: ${{ steps.d.outputs.url }}\n"
            "    runs-on: ubuntu-latest\n",
        ]
        for frag in green:
            self.assertEqual(errs(job(frag)), [], frag)

    def test_step_keys_and_special_functions(self):
        def step(frag):
            return wf("jobs:\n  a:\n"
                      "    runs-on: ubuntu-latest\n"
                      "    steps:\n" + frag)
        red = [
            "      - if: ${{ secrets.TOK != '' }}\n"
            "        run: echo hi\n",
            "      - env:\n"
            "          H: ${{ hashFiles('x') }}\n"
            "        run: echo hi\n",  # step env 允许 hashFiles
        ]
        self.assertTrue(any("secrets" in e
                            for e in errs(step(red[0]))))
        self.assertEqual(errs(step(red[1])), [])
        # hashFiles 挪到 job env 即红；状态函数挪出 if 即红
        got = errs(wf(
            "jobs:\n  a:\n    runs-on: ubuntu-latest\n"
            "    env:\n      H: ${{ hashFiles('x') }}\n"
            "      S: ${{ success() }}\n"
            "    steps:\n      - run: echo hi\n"))
        self.assertTrue(any("hashFiles" in e for e in got), got)
        self.assertTrue(any("success" in e for e in got), got)
        green = step(
            "      - if: ${{ !cancelled() && env.X == '1' }}\n"
            "        run: |\n"
            "          echo \"${{ runner.temp }} ${{ secrets.TOK }}\"\n")
        self.assertEqual(errs(green), [])

    def test_unknown_context_and_unregistered_key(self):
        got = errs(wf(
            "jobs:\n  a:\n    runs-on: ubuntu-latest\n"
            "    env:\n      F: ${{ runnerr.temp }}\n"
            "    steps:\n      - run: echo hi\n"))
        self.assertTrue(any("runnerr" in e for e in got), got)
        got = errs("name: ${{ github.ref }}\non: push\n")
        self.assertTrue(any("未登记" in e for e in got), got)

    def test_comments_and_strings_not_contexts(self):
        text = wf(
            "# 说明里写 ${{ runner.temp }} 不算表达式\n"
            "jobs:\n  a:\n    runs-on: ubuntu-latest\n"
            "    env:\n"
            "      A: ${{ github.ref }} # 尾注 ${{ runner.os }}\n"
            "      B: ${{ format('runner.temp {0}', github.sha) }}\n"
            "    steps:\n      - run: echo hi\n")
        self.assertEqual(errs(text), [])


if __name__ == "__main__":
    unittest.main()
