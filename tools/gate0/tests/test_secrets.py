from __future__ import annotations

import hashlib
import unittest

from helpers import RepoTestCase
from tooling import tools_dir
from lib import Status
from checks import secrets

ALNUM = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"


def fake_github_token() -> str:
    """検出の確認用の、本物ではないトークン。ソースに値をそのまま書かない（このリポジトリ自身の検査で検出されないように）。"""
    digest = hashlib.sha256(b"gate0-test-fixture-not-a-real-token").digest()
    body = "".join(ALNUM[b % len(ALNUM)] for b in digest)[:36]
    return "gh" + "p_" + body


class SecretsTests(RepoTestCase):
    def setUp(self):
        super().setUp()
        self.repo.write("README.md", "base\n")
        self.base = self.repo.commit("base")

    def test_no_base_is_skipped(self):
        self.assertEqual(secrets.run(self.repo.context(None, self.base)).status, Status.SKIP)

    def test_missing_tool_is_skipped_not_passed(self):
        self.repo.write("a.txt", "hello\n")
        head = self.repo.commit()
        self.assertEqual(secrets.run(self.repo.context(self.base, head)).status, Status.SKIP)

    def test_clean_change_passes(self):
        tools = tools_dir(self, "gitleaks")
        self.repo.write("a.txt", "hello\n")
        head = self.repo.commit()
        self.assertEqual(secrets.run(self.repo.context(self.base, head, tools_dir=tools)).status, Status.PASS)

    def test_token_fails_and_value_is_not_reported(self):
        tools = tools_dir(self, "gitleaks")
        token = fake_github_token()
        self.repo.write("config.txt", f"token = {token}\n")
        head = self.repo.commit()
        r = secrets.run(self.repo.context(self.base, head, tools_dir=tools))
        self.assertEqual(r.status, Status.FAIL)
        self.assertNotIn(token, repr(r.to_dict()))

    def test_token_added_then_removed_still_fails(self):
        tools = tools_dir(self, "gitleaks")
        self.repo.write("config.txt", f"token = {fake_github_token()}\n")
        self.repo.commit("add")
        self.repo.remove("config.txt")
        head = self.repo.commit("remove")
        self.assertEqual(secrets.run(self.repo.context(self.base, head, tools_dir=tools)).status, Status.FAIL)

    def test_pr_side_allowlist_and_ignore_files_are_ignored(self):
        tools = tools_dir(self, "gitleaks")
        self.repo.write(".gitleaks.toml", "[extend]\nuseDefault = true\n[allowlist]\npaths = ['''.*''']\n")
        self.repo.write(".gitleaksignore", "*\n")
        self.repo.write("config.txt", f"token = {fake_github_token()}  # gitleaks:allow\n")
        head = self.repo.commit()
        self.assertEqual(secrets.run(self.repo.context(self.base, head, tools_dir=tools)).status, Status.FAIL)

    def test_broken_tool_is_error(self):
        tools = tools_dir(self, "gitleaks")
        import pathlib, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            for n in ("gitleaks", "gitleaks.exe"):
                if (tools / n).is_file():
                    pathlib.Path(tmp, n).write_bytes(b"not a binary")
            self.repo.write("a.txt", "x\n")
            head = self.repo.commit()
            r = secrets.run(self.repo.context(self.base, head, tools_dir=pathlib.Path(tmp)))
        self.assertEqual(r.status, Status.ERROR)


if __name__ == "__main__":
    unittest.main()
