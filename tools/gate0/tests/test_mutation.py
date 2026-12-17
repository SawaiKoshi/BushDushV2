"""G0-8: 検査そのものの検証（変異テスト）。

各検査の run を、わざと「常に合格」や「常に不合格」に差し替えて、その検査のテストを実行する。
- 「常に合格」にしたのにテストが全部通るなら、異常系のテストが検査を確かめていない。
- 「常に不合格」にしたのにテストが全部通るなら、正常系のテストが検査を確かめていない。
どちらの場合も、このテストが失敗する。

限界: PR の側で、検査とテストの両方を同時に書き換えれば、この自己テストもすり抜けられる。
そのため、CI では base の側（信頼できる側）の検査も実行する（docs/harness/gate0.md）。
"""
from __future__ import annotations

import importlib
import io
import os
import unittest
from unittest import mock

import helpers  # noqa: F401
import gate0
from lib import CheckResult, Finding

# 検査のモジュール名 → そのテストのモジュール名
TARGETS = {module.split(".", 1)[1]: f"test_{module.split('.', 1)[1]}" for _, module in gate0.CHECKS}


def run_suite(test_module: str):
    suite = unittest.defaultTestLoader.loadTestsFromName(test_module)
    result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
    return result


class MutationTests(unittest.TestCase):
    def check_mutant(self, name: str, stub_result: CheckResult, label: str):
        module = importlib.import_module(f"checks.{name}")
        baseline = run_suite(TARGETS[name])
        executed = baseline.testsRun - len(baseline.skipped)
        if executed == 0:
            if os.environ.get("GATE0_REQUIRE_TOOLS") == "1":
                self.fail(f"{name}: テストが 1 件も実行されなかった")
            self.skipTest(f"{name}: テストがすべて飛ばされた（外部ツールがない）")
        self.assertTrue(baseline.wasSuccessful(), f"{name}: 差し替える前のテストが失敗している")
        with mock.patch.object(module, "run", lambda ctx: stub_result):
            mutated = run_suite(TARGETS[name])
        broken = len(mutated.failures) + len(mutated.errors)
        self.assertGreater(broken, 0, f"{name}: run を「{label}」にしても、テストが失敗しない")

    def test_always_pass_is_detected(self):
        for name in TARGETS:
            with self.subTest(check=name):
                self.check_mutant(name, CheckResult.passed("mutant"), "常に合格")

    def test_always_fail_is_detected(self):
        for name in TARGETS:
            with self.subTest(check=name):
                self.check_mutant(name, CheckResult.from_findings([Finding("x", "mutant")]), "常に不合格")

    def test_every_check_has_a_test_module(self):
        for name, test_module in TARGETS.items():
            with self.subTest(check=name):
                importlib.import_module(test_module)

    def test_runner_blocking_rule_mutation_is_detected(self):
        with mock.patch.object(gate0, "is_blocking", lambda result, mode: False):
            mutated = run_suite("test_runner")
        self.assertGreater(len(mutated.failures) + len(mutated.errors), 0)


if __name__ == "__main__":
    unittest.main()
