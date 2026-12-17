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

    def test_local_action_is_rejected_until_it_can_be_checked(self):
        # ローカルの Action の中身は検査できないので、使わない（4B-1-R3 Claude #3・Codex #8）
        self.assert_rejected(GOOD.replace(PINNED, "./.github/actions/x"), "ローカルの Action")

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

    # ---- 3 回目のレビューの指摘（4B-1-R3） ----
    def test_plain_scalar_continuation_starting_with_dash_is_rejected(self):
        # 「- 」で始まる行は、YAML では直前の値の続きになりうる（Claude #1）
        text = GOOD + "        env:\n          A: ${{ 'a\n            - b' && toJSON(github) }}\n"
        self.assert_rejected(text, "より深い字下げ")

    def test_deeper_line_after_scalar_item_is_rejected(self):
        text = GOOD.replace("  pull_request:\n", "  pull_request:\n    types:\n      - opened\n        - x\n")
        self.assert_rejected(text, "より深い字下げ")

    def test_implicit_if_expression_is_checked(self):
        for cond in ("github.token != ''", "startsWith(github.token, 'x')", "startsWith(secrets.X, 'a')"):
            with self.subTest(cond=cond):
                self.assert_rejected(GOOD + f"      - run: echo x\n        if: {cond}\n", "認証情報")

    def test_braces_inside_string_do_not_end_expression(self):
        for expr in ("${{ format('}}{0}', secrets.TEST) }}", "${{ format('}}{0}', github.token) }}"):
            with self.subTest(expr=expr):
                self.assert_rejected(GOOD + f"        env:\n          T: \"{expr}\"\n", "認証情報")

    def test_github_object_filter_and_or_are_rejected(self):
        for expr in ("${{ toJSON(github.*) }}", "${{ toJSON(github || 'x') }}", "${{ toJSON(true && github || 'x') }}",
                     "${{ github }}", "${{ GitHub . TOKEN }}"):
            with self.subTest(expr=expr):
                self.assert_rejected(GOOD + f"        env:\n          T: \"{expr}\"\n", "認証情報")

    def test_safe_github_properties_and_strings_are_accepted(self):
        text = GOOD + ("        env:\n          A: ${{ github.event.pull_request.number }}\n"
                       "          B: ${{ 'secrets' }}\n          C: ${{ env.SECRETS }}\n"
                       "          D: https://github.com/${{ github.repository }}.git\n")
        self.assertEqual(self.msgs(text), [])

    # ---- 4 回目のレビューの指摘（4B-1-R4） ----
    def test_implicit_if_with_expression_marker_inside_string_is_checked(self):
        cond = "startsWith(github.token, 'x') || contains('${{', 'x')"
        self.assert_rejected(GOOD + f"      - run: echo x\n        if: {cond}\n", "認証情報")

    def test_deeper_comment_after_value_is_accepted(self):
        self.assertEqual(self.msgs(GOOD.replace("name: ok\n", "name: ok\n  # comment\n")), [])

    def test_deeper_comment_then_deeper_line_is_still_rejected(self):
        text = GOOD + "        env:\n          A: x\n            # c\n            - b\n"
        self.assert_rejected(text, "より深い字下げ")

    def test_spaced_property_access_is_not_a_context(self):
        text = GOOD + "        env:\n          A: ${{ env. SECRETS }}\n          B: ${{ vars . github }}\n"
        self.assertEqual(self.msgs(text), [])

    def test_uppercase_extension_is_a_workflow(self):
        repo_files = [".github/workflows/x.YML", ".github/workflows/y.Yaml", ".github/workflows/z.txt"]

        class FakeCtx:
            def tree_files(self):
                return repo_files
        self.assertEqual(workflows.workflow_files(FakeCtx()), repo_files[:2])

    def test_unpinned_container_images_are_rejected(self):
        digest = "node@sha256:" + "0" * 64
        self.assert_rejected(GOOD.replace("    runs-on: ubuntu-24.04", "    runs-on: ubuntu-24.04\n    container: node:latest"), "イメージ")
        self.assert_rejected(GOOD.replace("    runs-on: ubuntu-24.04", "    runs-on: ubuntu-24.04\n    container:\n      image: node:20"), "イメージ")
        self.assert_rejected(GOOD.replace("    runs-on: ubuntu-24.04", "    runs-on: ubuntu-24.04\n    services:\n      db:\n        image: postgres:16"), "イメージ")
        self.assertEqual(self.msgs(GOOD.replace("    runs-on: ubuntu-24.04", f"    runs-on: ubuntu-24.04\n    container: {digest}")), [])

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

    def test_bypass_attempts_fail_through_run(self):
        # 代表的なすり抜けの試みが、run(ctx) を通して FAIL になること（4B-1-R3 Claude #5）
        cases = {
            "bare-cr": GOOD.replace("  pull_request:\n", "  pull_request: #\r  pull_request_target:\n"),
            "continuation": GOOD + "        env:\n          A: ${{ 'a\n            - b' && toJSON(github) }}\n",
            "implicit-if": GOOD + "      - run: echo x\n        if: github.token != ''\n",
            "string-braces": GOOD + "        env:\n          T: \"${{ format('}}{0}', secrets.TEST) }}\"\n",
            "quoted-key": GOOD.replace(f"- uses: {PINNED}", '- "uses": actions/checkout@v4'),
            "if-with-marker-in-string": GOOD + "      - run: echo x\n        if: startsWith(github.token, 'x') || contains('${{', 'x')\n",
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                r = workflows.run(self.repo.context(None, self.head(text)))
                self.assertEqual(r.status, Status.FAIL, r.findings)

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
