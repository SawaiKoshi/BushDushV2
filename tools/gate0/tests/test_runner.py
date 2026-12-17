from __future__ import annotations

import io
import json
import os
import sys
import types
import unittest
from unittest import mock

from helpers import RepoTestCase
import gate0
from lib import CheckResult, Finding, Status


def fake_module(result=None, exc=None):
    m = types.ModuleType("fake_check")

    def run(ctx):
        if exc:
            raise exc
        return result
    m.run = run
    return m


class RunOneTests(unittest.TestCase):
    def run_with(self, module) -> CheckResult:
        with mock.patch.dict(sys.modules, {"fake_check": module}):
            return gate0.run_one("fake_check", ctx=None)

    def test_exception_becomes_error(self):
        self.assertEqual(self.run_with(fake_module(exc=ValueError("x"))).status, Status.ERROR)

    def test_non_result_becomes_error(self):
        self.assertEqual(self.run_with(fake_module(result="PASS")).status, Status.ERROR)
        self.assertEqual(self.run_with(fake_module(result=None)).status, Status.ERROR)

    def test_missing_module_becomes_error(self):
        self.assertEqual(gate0.run_one("checks.no_such_check", ctx=None).status, Status.ERROR)


class BlockingTests(unittest.TestCase):
    def test_blocking_rules(self):
        cases = [
            (Status.PASS, "ci", False), (Status.PASS, "local", False),
            (Status.SKIP, "local", False), (Status.SKIP, "ci", True),
            (Status.FAIL, "local", True), (Status.ERROR, "local", True),
            (Status.FAIL, "ci", True), (Status.ERROR, "ci", True),
        ]
        for status, mode, expected in cases:
            with self.subTest(status=status, mode=mode):
                self.assertIs(gate0.is_blocking(CheckResult(status), mode), expected)

    def test_run_all_ok_only_when_nothing_blocks(self):
        ctx = types.SimpleNamespace(mode="ci")
        with mock.patch.object(gate0, "CHECKS", [("A", "a"), ("B", "b")]), \
             mock.patch.object(gate0, "run_one", side_effect=[CheckResult.passed(), CheckResult.skipped("x")]):
            _, ok = gate0.run_all(ctx)
        self.assertFalse(ok)
        with mock.patch.object(gate0, "CHECKS", [("A", "a")]), \
             mock.patch.object(gate0, "run_one", side_effect=[CheckResult.passed()]):
            _, ok = gate0.run_all(ctx)
        self.assertTrue(ok)

    def test_run_all_with_no_checks_is_not_ok(self):
        with mock.patch.object(gate0, "CHECKS", []):
            _, ok = gate0.run_all(types.SimpleNamespace(mode="local"))
        self.assertFalse(ok)


class MainTests(RepoTestCase):
    def setUp(self):
        super().setUp()
        self.repo.write("README.md", "x\n")
        self.base = self.repo.commit()
        self.repo.write("a.txt", "y\n")
        self.head = self.repo.commit()

    def main(self, *args):
        # CI の中で実行しても、ジョブの要約（GITHUB_STEP_SUMMARY）とログに、テスト用の結果を混ぜない
        with mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": ""}), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out, \
                mock.patch("sys.stderr", new_callable=io.StringIO):
            code = gate0.main(["--repo", str(self.repo.path), *args])
        self.stdout = out.getvalue()
        return code

    def test_summary_file_is_not_written(self):
        summary = self.repo.path / "summary.md"
        with mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}):
            self.main("--base", self.base, "--only", "G0-3")
        self.assertFalse(summary.exists())

    def test_control_characters_in_findings_are_escaped(self):
        evil = CheckResult.from_findings([Finding("a"+chr(10)+"::error::forged.txt", "m"+chr(13)+chr(10)+"::add-mask::x")], "n"+chr(10)+"x")
        with mock.patch.object(gate0, "run_one", return_value=evil):
            self.main("--base", self.base, "--only", "G0-3")
        for line in self.stdout.splitlines():
            self.assertFalse(line.lstrip().startswith("::"), line)
        self.assertIn(chr(92) + "x0a::error::", self.stdout)

    def test_unknown_base_is_input_error(self):
        self.assertEqual(self.main("--base", "no-such-ref"), 2)

    def test_ci_requires_base(self):
        self.assertEqual(self.main("--mode", "ci"), 2)

    def test_only_is_rejected_in_ci(self):
        self.assertEqual(self.main("--mode", "ci", "--base", self.base, "--only", "G0-3"), 2)

    def test_broken_event_is_input_error(self):
        bad = self.repo.path / "event.json"
        bad.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.main("--base", self.base, "--event", str(bad)), 2)

    def test_failing_check_gives_exit_1_and_passing_gives_0(self):
        with mock.patch.object(gate0, "run_one", return_value=CheckResult.from_findings([Finding("a", "b")])):
            self.assertEqual(self.main("--base", self.base, "--only", "G0-3"), 1)
        with mock.patch.object(gate0, "run_one", return_value=CheckResult.passed()):
            self.assertEqual(self.main("--base", self.base, "--only", "G0-3"), 0)

    def test_json_output_is_reproducible(self):
        outs = []
        for i in range(2):
            path = self.repo.path / f"out{i}.json"
            self.main("--base", self.base, "--only", "G0-3,G0-10", "--json", str(path))
            outs.append(json.loads(path.read_text(encoding="utf-8")))
        self.assertEqual(outs[0], outs[1])
        self.assertEqual(outs[0]["head"], self.head)


if __name__ == "__main__":
    unittest.main()
