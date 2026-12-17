from __future__ import annotations

import unittest

from helpers import RepoTestCase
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
        with tempfile.TemporaryDirectory() as tmp:
            for n in ("actionlint", "actionlint.exe"):
                if (tools / n).is_file():
                    pathlib.Path(tmp, n).write_bytes(b"not a binary")
            head = self.head(GOOD)
            r = workflows.run(self.repo.context(None, head, tools_dir=pathlib.Path(tmp)))
        self.assertEqual(r.status, Status.ERROR)


if __name__ == "__main__":
    unittest.main()
