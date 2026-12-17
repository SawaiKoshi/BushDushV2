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


class HermeticGitTests(unittest.TestCase):
    """テストが開発者の Git の設定に頼らないこと（GitHub のランナーと同じ状態）。PR #2 の初回の実測で見つかった問題の回帰テスト。"""

    def test_process_is_isolated_from_user_git_config(self):
        self.assertEqual(os.environ.get("GIT_CONFIG_NOSYSTEM"), "1")
        glob = os.environ.get("GIT_CONFIG_GLOBAL", "")
        self.assertTrue(glob and os.path.isfile(glob) and os.path.getsize(glob) == 0, glob)
        leaked = [n for n in os.environ if n.startswith("GIT_")
                  and n not in ("GIT_EXEC_PATH", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL")]
        self.assertEqual(leaked, [])
        self.assertNotIn("EMAIL", os.environ)
        # 利用者ごとのファイル（~/.config/git/attributes など）を探す場所も、空の一時フォルダ
        home = os.environ["HOME"]
        self.assertEqual(os.environ["USERPROFILE"], home)
        self.assertTrue(os.environ["XDG_CONFIG_HOME"].startswith(home))
        self.assertEqual(os.listdir(home), [os.path.basename(glob)])

    def test_temp_repo_sees_only_its_own_config(self):
        from helpers import TempRepo
        repo = TempRepo()
        self.addCleanup(repo.cleanup)
        scopes = {line.split("\t", 1)[0] for line in repo.git("config", "--list", "--show-scope").splitlines()}
        self.assertEqual(scopes, {"local"})

    def test_merge_without_identity_env_works(self):
        # 利用者の設定がなくても、一時リポジトリの merge でコミッターの情報が決まる
        from helpers import TempRepo
        repo = TempRepo()
        self.addCleanup(repo.cleanup)
        repo.write("a.txt", "a\n")
        repo.commit("a")
        repo.git("checkout", "-q", "-b", "pr")
        repo.write("b.txt", "b\n")
        repo.commit("b")
        repo.git("checkout", "-q", "main")
        repo.write("c.txt", "c\n")
        repo.commit("c")
        repo.git("checkout", "-q", "pr")
        repo.git("merge", "-q", "--no-ff", "-m", "merge", "main")
        self.assertEqual(len(repo.git("rev-list", "--parents", "-1", "HEAD").split()), 3)
        # 推測したアドレスではなく、一時リポジトリ専用の利用者が使われたこと
        from helpers import NOREPLY
        self.assertEqual(repo.git("log", "-1", "--format=%ce"), NOREPLY)


if __name__ == "__main__":
    unittest.main()
