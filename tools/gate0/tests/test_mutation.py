"""G0-8: 検査そのものの検証（変異テスト）。

各検査の run を、わざと「常に合格」や「常に不合格」に差し替えて、その検査のテストを実行する。
- 「常に合格」にしたのにテストが全部通るなら、異常系のテストが検査を確かめていない。
- 「常に不合格」にしたのにテストが全部通るなら、正常系のテストが検査を確かめていない。
どちらの場合も、このテストが失敗する。
変異では、本来の run の結果の補足（note）を残し、結果（status）と問題の一覧（findings）だけを差し替える。
補足の文言の確認だけで変異が見つかってしまい、結果を確かめるテストの不足を見逃すことを防ぐため。

限界: PR の側で、検査とテストの両方を同時に書き換えれば、この自己テストもすり抜けられる。
そのため、CI では base の側（信頼できる側）の検査も実行する（docs/harness/gate0.md）。
"""
from __future__ import annotations

import dataclasses
import importlib
import io
import os
import unittest
from unittest import mock

import helpers  # noqa: F401
import gate0
from lib import Finding, Status

# 検査のモジュール名 → そのテストのモジュール名
TARGETS = {module.split(".", 1)[1]: f"test_{module.split('.', 1)[1]}" for _, module in gate0.CHECKS}


def run_suite(test_module: str, failfast: bool = True):
    """テストを実行する。変異の検出が目的なので、最初の失敗で止める（速くするため）。"""
    suite = unittest.defaultTestLoader.loadTestsFromName(test_module)
    return unittest.TextTestRunner(stream=io.StringIO(), verbosity=0, failfast=failfast).run(suite)


class MutationTests(unittest.TestCase):
    """差し替える前のテストが合格することは、通常のテストの実行で確かめる（ここでは繰り返さない）。"""

    def check_mutant(self, name: str, status: Status, findings: list[Finding], label: str):
        module = importlib.import_module(f"checks.{name}")
        real = module.run

        def mutant(ctx):
            return dataclasses.replace(real(ctx), status=status, findings=list(findings))

        with mock.patch.object(module, "run", mutant):
            mutated = run_suite(TARGETS[name])
        if mutated.failures or mutated.errors:
            return
        executed = mutated.testsRun - len(mutated.skipped)
        if executed == 0 and os.environ.get("GATE0_REQUIRE_TOOLS") != "1":
            self.skipTest(f"{name}: テストがすべて飛ばされた（外部ツールがない）")
        self.fail(f"{name}: run を「{label}」にしても、テストが失敗しない（実行 {executed} 件）")

    def test_always_pass_is_detected(self):
        for name in TARGETS:
            with self.subTest(check=name):
                self.check_mutant(name, Status.PASS, [], "常に合格")

    def test_always_fail_is_detected(self):
        for name in TARGETS:
            with self.subTest(check=name):
                self.check_mutant(name, Status.FAIL, [Finding("x", "mutant")], "常に不合格")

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
