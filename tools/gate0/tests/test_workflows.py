from __future__ import annotations

import unittest

from helpers import RepoTestCase, temp_dir
from tooling import tools_dir
from lib import Status
from checks import workflows

PINNED = "actions/checkout@" + "a" * 40
GOOD = f"""name: ok
on:
  pull_request:
permissions: {{}}
jobs:
  build:
    runs-on: ubuntu-24.04
    steps:
      - uses: {PINNED}
      - run: echo hello
"""


class PolicyTests(unittest.TestCase):
    """行単位の方針の検査（外部ツールなし）。"""

    def msgs(self, text: str) -> list[str]:
        return [f.message for f in workflows.policy_findings("w.yml", text)]

    def test_good_workflow_has_no_findings(self):
        self.assertEqual(self.msgs(GOOD), [])

    def test_pull_request_target_is_rejected(self):
        self.assertTrue(any("pull_request_target" in m for m in self.msgs(GOOD.replace("pull_request:", "pull_request_target:"))))

    def test_tag_pinned_action_is_rejected(self):
        self.assertTrue(any("SHA" in m for m in self.msgs(GOOD.replace(PINNED, "actions/checkout@v4"))))

    def test_short_sha_is_rejected(self):
        self.assertTrue(any("SHA" in m for m in self.msgs(GOOD.replace(PINNED, "actions/checkout@" + "a" * 39))))

    def test_uppercase_sha_is_rejected(self):
        self.assertTrue(any("SHA" in m for m in self.msgs(GOOD.replace(PINNED, "actions/checkout@" + "A" * 40))))

    def test_quoted_pinned_action_is_accepted(self):
        self.assertEqual(self.msgs(GOOD.replace(PINNED, f"'{PINNED}'")), [])

    def test_local_action_is_accepted(self):
        self.assertEqual(self.msgs(GOOD.replace(PINNED, "./.github/actions/x")), [])

    def test_self_hosted_is_rejected(self):
        self.assertTrue(any("セルフホスト" in m for m in self.msgs(GOOD.replace("ubuntu-24.04", "[self-hosted, linux]"))))

    def test_runs_on_expression_is_rejected(self):
        self.assertTrue(any("runs-on" in m for m in self.msgs(GOOD.replace("ubuntu-24.04", "${{ matrix.os }}"))))

    def test_missing_permissions_is_rejected(self):
        self.assertTrue(any("permissions" in m for m in self.msgs(GOOD.replace("permissions: {}\n", ""))))

    def test_job_level_permissions_only_is_rejected(self):
        text = GOOD.replace("permissions: {}\n", "").replace("    runs-on:", "    permissions: {}\n    runs-on:")
        self.assertTrue(any("permissions" in m for m in self.msgs(text)))

    def test_secrets_reference_is_rejected(self):
        text = GOOD + "      - run: echo ok\n        env:\n          T: ${{ secrets.MY_TOKEN }}\n"
        self.assertTrue(any("secrets" in m for m in self.msgs(text)))

    def test_commented_out_violation_is_ignored(self):
        self.assertEqual(self.msgs(GOOD + "# uses: actions/checkout@v4\n"), [])

    # ---- 表記を変えたすり抜け（レビュー指摘 4B-1-R1 #1）。解釈できない表記は不合格 ----
    def assert_rejected(self, text: str, word: str = "") -> None:
        msgs = self.msgs(text)
        self.assertTrue(msgs, "不合格になるべき")
        if word:
            self.assertTrue(any(word in m for m in msgs), msgs)

    def test_quoted_uses_key_is_rejected(self):
        self.assert_rejected(GOOD.replace(f"- uses: {PINNED}", '- "uses": actions/checkout@v4'))

    def test_single_quoted_key_is_rejected(self):
        self.assert_rejected(GOOD.replace("    runs-on: ubuntu-24.04", "    'runs-on': self-hosted"))

    def test_flow_mapping_step_is_rejected(self):
        self.assert_rejected(GOOD.replace(f"- uses: {PINNED}", "- {uses: actions/checkout@v4}"), "制限された書き方")

    def test_flow_mapping_value_is_rejected(self):
        self.assert_rejected(GOOD.replace("runs-on: ubuntu-24.04", "runs-on: {group: mine}"), "制限された書き方")

    def test_escaped_self_hosted_is_rejected(self):
        self.assert_rejected(GOOD.replace("runs-on: ubuntu-24.04", 'runs-on: "self\\x2dhosted"'), "エスケープ")

    def test_unknown_runner_label_is_rejected(self):
        self.assert_rejected(GOOD.replace("runs-on: ubuntu-24.04", "runs-on: my-runner"), "ホストランナー")

    def test_runs_on_block_sequence_is_rejected(self):
        self.assert_rejected(GOOD.replace("runs-on: ubuntu-24.04", "runs-on:\n      - ubuntu-24.04"), "runs-on")

    def test_subscript_secrets_is_rejected(self):
        self.assert_rejected(GOOD + "        env:\n          T: ${{ secrets['MY_TOKEN'] }}\n", "secrets")

    def test_tojson_secrets_is_rejected(self):
        self.assert_rejected(GOOD + "      - run: echo '${{ toJSON(secrets) }}'\n", "secrets")

    def test_secrets_in_block_scalar_is_rejected(self):
        self.assert_rejected(GOOD + "      - run: |\n          echo ${{ secrets.X }}\n", "secrets")

    def test_secrets_inherit_is_rejected(self):
        text = GOOD + "  call:\n    uses: ./.github/workflows/other.yml\n    secrets: inherit\n"
        self.assert_rejected(text, "secrets")

    def test_github_token_is_rejected(self):
        self.assert_rejected(GOOD + "      - run: echo ${{ github.token }}\n", "github.token")

    def test_write_all_is_rejected(self):
        self.assert_rejected(GOOD.replace("permissions: {}", "permissions: write-all"), "permissions")

    def test_scoped_write_is_rejected(self):
        self.assert_rejected(GOOD.replace("permissions: {}", "permissions:\n  contents: write"), "contents")

    def test_scoped_read_is_accepted(self):
        self.assertEqual(self.msgs(GOOD.replace("permissions: {}", "permissions:\n  contents: read")), [])

    def test_workflow_run_trigger_is_rejected(self):
        self.assert_rejected(GOOD.replace("  pull_request:", "  workflow_run:"), "workflow_run")

    def test_issue_comment_trigger_is_rejected(self):
        self.assert_rejected(GOOD.replace("  pull_request:", "  issue_comment:"), "issue_comment")

    def test_scalar_trigger_list_is_checked(self):
        text = GOOD.replace("on:\n  pull_request:\n", "on: [push, issue_comment]\n")
        self.assert_rejected(text, "issue_comment")

    def test_anchor_and_alias_are_rejected(self):
        self.assert_rejected(GOOD.replace("runs-on: ubuntu-24.04", "runs-on: &r ubuntu-24.04"), "制限された書き方")

    def test_multiline_plain_value_is_rejected(self):
        self.assert_rejected(GOOD.replace("runs-on: ubuntu-24.04", "runs-on: ubuntu-24.04\n      self-hosted"), "制限された書き方")

    def test_tab_indent_is_rejected(self):
        self.assert_rejected(GOOD.replace("    runs-on:", "\truns-on:"), "タブ")

    # ---- 再レビューの指摘（4B-1-R2） ----
    def test_bare_cr_hiding_a_line_is_rejected(self):
        for hidden in ("  pull_request: #\r  pull_request_target:", "# x\r  pull_request_target:"):
            with self.subTest(hidden=hidden):
                text = GOOD.replace("  pull_request:\n", hidden + "\n")
                self.assert_rejected(text, "U+000D")

    def test_other_yaml_line_breaks_are_rejected(self):
        for ch in ("\x85", " ", " "):
            with self.subTest(ch=hex(ord(ch))):
                self.assert_rejected(GOOD.replace("    runs-on: ubuntu-24.04", "    runs-on: ubuntu-24.04 #" + ch + "    permissions: write-all"), "使えない文字")

    def test_control_character_is_rejected(self):
        self.assert_rejected(GOOD.replace("name: ok", "name: o\x0bk"), "使えない文字")

    def test_uppercase_keys_are_checked(self):
        self.assert_rejected(GOOD.replace("permissions: {}", "Permissions: write-all"), "permissions")
        self.assert_rejected(GOOD.replace(f"- uses: {PINNED}", "- Uses: actions/checkout@v4"), "SHA")
        self.assert_rejected(GOOD.replace("runs-on: ubuntu-24.04", "Runs-On: Self-Hosted"), "セルフホスト")
        self.assert_rejected(GOOD.replace("  pull_request:", "  Pull_Request_Target:"), "pull_request_target")

    def test_null_permissions_is_rejected(self):
        self.assert_rejected(GOOD.replace("permissions: {}", "permissions:"), "null")

    def test_local_action_outside_github_actions_is_rejected(self):
        self.assert_rejected(GOOD.replace(PINNED, "./tools/ci-action"), "ローカルの Action")
        self.assert_rejected(GOOD.replace(PINNED, "./.github/actions/../../tools/x"), "ローカルの Action")

    def test_indirect_github_token_is_rejected(self):
        for expr in ("${{ toJSON(github) }}", "${{ github['token'] }}", "${{ github[format('{0}', 'token')] }}"):
            with self.subTest(expr=expr):
                self.assert_rejected(GOOD + f"      - run: echo '{expr}'\n", "github.token")

    def test_word_secrets_outside_expression_is_accepted(self):
        # secrets の文脈は ${{ }} の中でだけ使える。ただの文字列は認証情報の参照ではない（4B-1-R2 Codex #6）
        self.assertEqual(self.msgs(GOOD + "      - run: echo no secrets here\n"), [])

    def test_dynamic_github_index_in_env_is_rejected(self):
        text = GOOD + "        env:\n          T: ${{ github[format('to{0}', 'ken')] }}\n"
        self.assert_rejected(text, "github.token")

    def test_unclosed_expression_is_treated_as_expression(self):
        self.assert_rejected(GOOD + "      - run: echo ${{ secrets.X\n", "secrets")

    def test_hash_without_space_is_not_a_comment_boundary_for_tabs(self):
        # YAML の空白はスペースとタブだけ。タブの後の # はコメント
        self.assertEqual(self.msgs(GOOD.replace("runs-on: ubuntu-24.04", "runs-on: ubuntu-24.04\t# c")), [])

    def test_crlf_workflow_is_accepted(self):
        self.assertEqual(self.msgs(GOOD.replace("\n", "\r\n")), [])

    def test_repository_workflow_follows_restricted_style(self):
        import pathlib
        repo_wf = pathlib.Path(__file__).resolve().parents[3] / ".github" / "workflows" / "gate0.yml"
        if not repo_wf.is_file():
            self.skipTest("リポジトリの外で実行している")
        self.assertEqual([f.message for f in workflows.policy_findings("gate0.yml", repo_wf.read_text(encoding="utf-8"))], [])


class RunTests(RepoTestCase):
    def head(self, text: str) -> str:
        self.repo.write(".github/workflows/w.yml", text)
        return self.repo.commit()

    def test_no_workflows_passes(self):
        self.repo.write("README.md", "x\n")
        head = self.repo.commit()
        self.assertEqual(workflows.run(self.repo.context(None, head)).status, Status.PASS)

    def test_policy_violation_fails_without_actionlint(self):
        head = self.head(GOOD.replace(PINNED, "actions/checkout@v4"))
        self.assertEqual(workflows.run(self.repo.context(None, head)).status, Status.FAIL)

    def test_good_workflow_without_actionlint_is_skip_not_pass(self):
        head = self.head(GOOD)
        self.assertEqual(workflows.run(self.repo.context(None, head)).status, Status.SKIP)

    def test_good_workflow_passes_actionlint(self):
        tools = tools_dir(self, "actionlint")
        head = self.head(GOOD)
        r = workflows.run(self.repo.context(None, head, tools_dir=tools))
        self.assertEqual(r.status, Status.PASS, r.findings)

    def test_syntax_error_fails_actionlint(self):
        tools = tools_dir(self, "actionlint")
        head = self.head(GOOD.replace("runs-on: ubuntu-24.04", "runs-on: ubuntu-24.04\n    steps2: 1"))
        r = workflows.run(self.repo.context(None, head, tools_dir=tools))
        self.assertEqual(r.status, Status.FAIL)
        self.assertTrue(any("actionlint" in f.message for f in r.findings))

    def test_undefined_expression_fails_actionlint(self):
        tools = tools_dir(self, "actionlint")
        head = self.head(GOOD.replace("echo hello", "echo ${{ github.no_such_property }}"))
        r = workflows.run(self.repo.context(None, head, tools_dir=tools))
        self.assertEqual(r.status, Status.FAIL)

    def test_pr_side_actionlint_config_is_ignored(self):
        tools = tools_dir(self, "actionlint")
        self.repo.write(".github/actionlint.yaml", "paths:\n  .github/workflows/**/*.yml:\n    ignore: ['.*']\n")
        head = self.head(GOOD.replace("runs-on: ubuntu-24.04", "runs-on: ubuntu-24.04\n    steps2: 1"))
        r = workflows.run(self.repo.context(None, head, tools_dir=tools))
        self.assertEqual(r.status, Status.FAIL)

    def test_broken_tool_is_error(self):
        tools = tools_dir(self, "actionlint")
        import shutil, tempfile, pathlib
        with temp_dir() as tmp:
            for n in ("actionlint", "actionlint.exe"):
                if (tools / n).is_file():
                    pathlib.Path(tmp, n).write_bytes(b"not a binary")
            head = self.head(GOOD)
            r = workflows.run(self.repo.context(None, head, tools_dir=pathlib.Path(tmp)))
        self.assertEqual(r.status, Status.ERROR)


if __name__ == "__main__":
    unittest.main()
