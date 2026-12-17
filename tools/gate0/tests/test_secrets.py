from __future__ import annotations

import hashlib
import unittest

from helpers import RepoTestCase, temp_dir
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

    def test_secret_only_in_merge_commit_fails(self):
        # 秘密情報を、merge コミット（競合の解消など）にだけ入れる。ほかのコミットには入っていない
        tools = tools_dir(self, "gitleaks")
        self.repo.git("checkout", "-q", "-b", "pr")
        self.repo.write("a.txt", "pr\n")
        self.repo.commit("pr")
        self.repo.git("checkout", "-q", "main")
        self.repo.write("b.txt", "main\n")
        self.repo.commit("main")
        self.repo.git("checkout", "-q", "pr")
        self.repo.git("merge", "-q", "--no-ff", "--no-commit", "main")
        self.repo.write("config.txt", f"token = {fake_github_token()}\n")
        head = self.repo.commit("merge main into pr")
        self.assertEqual(len(self.repo.git("rev-list", "--parents", "-1", head).split()), 3, "merge コミットであること")
        r = secrets.run(self.repo.context(self.base, head, tools_dir=tools))
        self.assertEqual(r.status, Status.FAIL, r.note)

    def test_pr_side_valid_fingerprint_ignore_is_ignored(self):
        # .gitleaksignore に「正しい書式の指紋」を書いても、PR の側の除外は効かない
        import subprocess
        tools = tools_dir(self, "gitleaks")
        self.repo.write("config.txt", f"token = {fake_github_token()}\n")
        leak_commit = self.repo.commit("add")
        first = secrets.run(self.repo.context(self.base, leak_commit, tools_dir=tools))
        self.assertEqual(first.status, Status.FAIL)
        rule = first.findings[0].message.split("ルール ")[1].split("（")[0]
        self.repo.write(".gitleaksignore", f"{leak_commit}:config.txt:{rule}:1\n")
        head = self.repo.commit("ignore")
        # 指紋が正しいこと: リポジトリの ignore を読ませると、0 件になる
        exe = next(p for p in (tools / "gitleaks", tools / "gitleaks.exe") if p.is_file())
        proc = subprocess.run(
            [str(exe), "git", str(self.repo.path), "--log-opts", f"{self.base}..{head}", "--config", str(secrets.CONFIG),
             "--gitleaks-ignore-path", str(self.repo.path), "--no-banner", "--log-level", "error", "--exit-code", "3"],
            capture_output=True, check=False, timeout=120,
        )
        self.assertEqual(proc.returncode, 0, "指紋が正しくない（このテストの前提が崩れている）")
        self.assertEqual(secrets.run(self.repo.context(self.base, head, tools_dir=tools)).status, Status.FAIL)

    def test_broken_tool_is_error(self):
        tools = tools_dir(self, "gitleaks")
        import pathlib, tempfile
        with temp_dir() as tmp:
            for n in ("gitleaks", "gitleaks.exe"):
                if (tools / n).is_file():
                    pathlib.Path(tmp, n).write_bytes(b"not a binary")
            self.repo.write("a.txt", "x\n")
            head = self.repo.commit()
            r = secrets.run(self.repo.context(self.base, head, tools_dir=pathlib.Path(tmp)))
        self.assertEqual(r.status, Status.ERROR)


if __name__ == "__main__":
    unittest.main()
