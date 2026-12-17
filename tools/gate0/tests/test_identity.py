"""G0-3: 実際の Git オブジェクトと、非公開値を出さないことを検証する。"""
import json
from unittest.mock import patch

from helpers import NOREPLY, RepoTestCase
from checks import identity
from lib import Status


class IdentityTests(RepoTestCase):
    def setUp(self):
        super().setUp()
        self.base = self.repo.commit("base")

    def raw_commit(self, author=NOREPLY, committer=NOREPLY, parents=None):
        tree = self.repo.git("rev-parse", "HEAD^{tree}")
        parents = [self.base] if parents is None else parents
        data = (f"tree {tree}\n" + "".join(f"parent {p}\n" for p in parents)
                + f"author Example <{author}> 1767225600 +0000\n"
                + f"committer Example <{committer}> 1767225600 +0000\n\ntest\n")
        ctx = self.repo.context(self.base, self.base)
        return ctx.git_bytes("hash-object", "-t", "commit", "-w", "--stdin",
                             input_bytes=data.encode()).decode().strip()

    def raw_tag(self, name, email=NOREPLY, tagger=True):
        data = f"object {self.base}\ntype commit\ntag {name}\n"
        if tagger:
            data += f"tagger Example <{email}> 1767225600 +0000\n"
        data += "\ntest\n"
        ctx = self.repo.context(None, self.base)
        # 欠損ヘッダーの fixture も書き込めるよう、Git の fsck をここだけ外す。
        sha = ctx.git_bytes("hash-object", "--literally", "-t", "tag", "-w", "--stdin",
                            input_bytes=data.encode()).decode().strip()
        self.repo.git("update-ref", f"refs/tags/{name}", sha)

    def test_valid_author_and_web_committer(self):
        first = self.repo.commit()
        head = self.raw_commit(committer="noreply@github.com", parents=[first])
        result = identity.run(self.repo.context(self.base, head))
        self.assertEqual(Status.PASS, result.status)
        self.assertIn("2 件", result.note)

    def test_username_case_allowed_by_exact_pattern(self):
        head = self.raw_commit(author="123+Example-USER@users.noreply.github.com")
        self.assertEqual(Status.PASS, identity.run(self.repo.context(self.base, head)).status)

    def test_invalid_addresses_and_whitespace(self):
        invalid = ["example@example.com", "example-user@users.noreply.github.com",
                   "noreply@github.com", "123+example@USERS.noreply.github.com",
                   "123+example@users.noreply.GITHUB.com",
                   " 123+example@users.noreply.github.com",
                   "123+example@users.noreply.github.com ",
                   "123+example_user@users.noreply.github.com",
                   "１２３+example@users.noreply.github.com", ""]
        for email in invalid:
            with self.subTest(email=email):
                head = self.raw_commit(author=email)
                result = identity.run(self.repo.context(self.base, head))
                self.assertEqual(Status.FAIL, result.status)
                self.assertEqual(1, len(result.findings))
                self.assertIn(head[:12], result.findings[0].message)
                self.assertIn("作成者", result.findings[0].message)
                self.assertNotIn("コミッター", result.findings[0].message)
                self.assertNotIn("@", json.dumps(result.to_dict()))

    def test_invalid_committer(self):
        head = self.raw_commit(committer="example@example.com")
        result = identity.run(self.repo.context(self.base, head))
        self.assertEqual(Status.FAIL, result.status)
        self.assertIn("コミッター", result.findings[0].message)
        self.assertNotIn("作成者", result.findings[0].message)

    def test_one_finding_per_commit_and_all_commits_checked(self):
        first = self.raw_commit(author="example@example.com", committer="other@example.com")
        head = self.raw_commit(author="example@example.com", parents=[first])
        result = identity.run(self.repo.context(self.base, head))
        self.assertEqual(Status.FAIL, result.status)
        self.assertEqual(2, len(result.findings))
        first_finding = next(f for f in result.findings if first[:12] in f.message)
        self.assertIn("作成者・コミッター", first_finding.message)
        self.assertNotIn("@", json.dumps(result.to_dict()))

    def test_merge_and_second_parent_are_checked(self):
        first = self.raw_commit()
        second = self.raw_commit(author="example@example.com")
        merge = self.raw_commit(committer="other@example.com", parents=[first, second])
        result = identity.run(self.repo.context(self.base, merge))
        self.assertEqual(Status.FAIL, result.status)
        self.assertEqual(2, len(result.findings))
        self.assertTrue(any(second[:12] in f.message for f in result.findings))
        self.assertTrue(any(merge[:12] in f.message for f in result.findings))
        self.assertIn("3 件", result.note)

    def test_mailmap_and_worktree_do_not_hide_invalid_identity(self):
        self.repo.write(".mailmap", f"Example <{NOREPLY}> <example@example.com>\n")
        head = self.repo.commit(author_email="example@example.com")
        result = identity.run(self.repo.context(self.base, head))
        self.assertEqual(Status.FAIL, result.status)

    def test_empty_or_malformed_commit_fails(self):
        head = self.raw_commit()
        ctx = self.repo.context(self.base, head)
        for data in (b"", b"author invalid\ncommitter invalid\n\n", b"\n\nauthor hidden"):
            with self.subTest(data=data), patch.object(ctx, "git_bytes", return_value=data), \
                    patch.object(ctx, "commits", return_value=[head]):
                self.assertEqual(Status.FAIL, identity.run(ctx).status)

    def test_no_base_is_skipped(self):
        self.assertEqual(Status.SKIP, identity.run(self.repo.context(None, self.base)).status)

    def test_empty_commit_range_passes(self):
        result = identity.run(self.repo.context(self.base, self.base))
        self.assertEqual(Status.PASS, result.status)
        self.assertIn("0 件", result.note)

    def test_tags_valid_annotated_and_lightweight(self):
        self.raw_tag("annotated")
        self.repo.git("tag", "lightweight", self.base)
        result = identity.check_tags(self.repo.context(None, self.base), ["lightweight", "annotated"])
        self.assertEqual(Status.PASS, result.status)
        self.assertIn("注釈つきタグ 1 件", result.note)
        self.assertIn("軽量タグ 1 件", result.note)

    def test_tags_invalid_or_missing_tagger(self):
        for i, email in enumerate(("example@example.com", "noreply@github.com",
                                   "example@users.noreply.github.com", " " + NOREPLY)):
            self.raw_tag(f"bad-{i}", email=email)
        self.raw_tag("no-tagger", tagger=False)
        names = [f"bad-{i}" for i in range(4)] + ["no-tagger"]
        result = identity.check_tags(self.repo.context(None, self.base), names)
        self.assertEqual(Status.FAIL, result.status)
        self.assertEqual(5, len(result.findings))
        self.assertNotIn("@", json.dumps(result.to_dict()))

    def test_empty_tags_pass(self):
        self.assertEqual(Status.PASS, identity.check_tags(self.repo.context(None, self.base), []).status)
