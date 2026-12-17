"""G0-4: head のツリー全体と .meta の batch 読み込みを検証する。"""
import hashlib
from unittest.mock import patch

from helpers import RepoTestCase
from checks import unity_meta
from lib import GitError, Status


class UnityMetaTests(RepoTestCase):
    def meta(self, path, guid=None):
        guid = guid if guid is not None else hashlib.sha256(path.encode()).hexdigest()[:32]
        self.repo.write(path + ".meta", f"fileFormatVersion: 2\nguid: {guid}\n")

    def asset(self, path, content="asset"):
        self.repo.write(path, content)
        self.meta(path)

    def run_check(self):
        return unity_meta.run(self.repo.context(None, self.repo.commit()))

    def test_files_and_derived_folders_pass_without_assets_root_meta(self):
        self.asset("Assets/Folder/Nested/test.txt")
        self.meta("Assets/Folder")
        self.meta("Assets/Folder/Nested")
        self.assertEqual(Status.PASS, self.run_check().status)

    def test_missing_file_meta(self):
        self.repo.write("Assets/test.txt", "asset")
        result = self.run_check()
        self.assertEqual(Status.FAIL, result.status)
        self.assertEqual(["Assets/test.txt"], [f.path for f in result.findings])

    def test_missing_derived_folder_meta(self):
        self.asset("Assets/Folder/test.txt")
        result = self.run_check()
        self.assertEqual(Status.FAIL, result.status)
        self.assertEqual(["Assets/Folder"], [f.path for f in result.findings])

    def test_visible_parent_of_ignored_file_needs_meta(self):
        self.repo.write("Assets/Folder/.hidden", "ignored")
        result = self.run_check()
        self.assertEqual(Status.FAIL, result.status)
        self.assertEqual(["Assets/Folder"], [f.path for f in result.findings])

    def test_orphan_meta(self):
        self.meta("Assets/missing.txt")
        result = self.run_check()
        self.assertEqual(Status.FAIL, result.status)
        self.assertIn("孤立", result.findings[0].message)

    def test_folder_with_only_orphan_meta_is_still_a_folder(self):
        self.meta("Assets/Folder/missing.txt")
        self.meta("Assets/Folder")
        result = self.run_check()
        self.assertEqual(Status.FAIL, result.status)
        self.assertEqual(["Assets/Folder/missing.txt.meta"], [f.path for f in result.findings])

    def test_invalid_missing_empty_uppercase_or_duplicate_guid_lines(self):
        valid = "0123456789abcdef0123456789abcdef"
        invalid = [b"", b"fileFormatVersion: 2\n", b"guid: invalid\n",
                   f"guid: {valid.upper()}\n".encode(), f"guid: {valid[:-1]}\n".encode(),
                   f"guid: {valid}0\n".encode(), f"guid: {valid} \n".encode(),
                   f" guid: {valid}\n".encode(), f"guid: {valid}\nguid: {valid}\n".encode(),
                   f"guid: {valid}\nguid: broken\n".encode(), b"guid: \xff\x00\n"]
        self.repo.write("Assets/test.txt", "asset")
        for data in invalid:
            with self.subTest(data=data):
                self.repo.write("Assets/test.txt.meta", data)
                result = self.run_check()
                self.assertEqual(Status.FAIL, result.status)
                self.assertTrue(any("32 桁" in f.message for f in result.findings))

    def test_all_zero_guid_fails(self):
        self.repo.write("Assets/test.txt", "asset")
        self.repo.write("Assets/test.txt.meta", "fileFormatVersion: 2\nguid: " + "0" * 32 + "\n")
        self.assertEqual(Status.FAIL, self.run_check().status)

    def test_nested_indented_guid_is_not_a_candidate(self):
        # importer の設定の中にある字下げした guid: は、.meta 自身の GUID ではない（レビュー指摘 4B-1-R1 Claude #13）
        self.repo.write("Assets/test.txt", "asset")
        self.repo.write("Assets/test.txt.meta", "fileFormatVersion: 2\nguid: 0123456789abcdef0123456789abcdef\n"
                        "Importer:\n  externalObjects:\n    guid: fedcba9876543210fedcba9876543210\n")
        self.assertEqual(Status.PASS, self.run_check().status)

    def test_crlf_and_no_final_newline_guid_pass(self):
        self.repo.write("Assets/test.txt", "asset")
        self.repo.write("Assets/test.txt.meta", b"fileFormatVersion: 2\r\nguid: 0123456789abcdef0123456789abcdef")
        self.assertEqual(Status.PASS, self.run_check().status)

    def test_duplicate_guids_in_different_roots_and_folders(self):
        guid = "0123456789abcdef0123456789abcdef"
        self.asset("Assets/Folder/test.txt")
        self.meta("Assets/Folder", guid)
        self.asset("Packages/example/package.json", "{}")
        self.meta("Packages/example/package.json", guid)
        result = self.run_check()
        self.assertEqual(Status.FAIL, result.status)
        self.assertEqual(2, len(result.findings))
        self.assertTrue(all("重複" in f.message for f in result.findings))

    def test_embedded_package_files_and_folders_need_metas_but_root_does_not(self):
        self.asset("Packages/example/package.json", "{}")
        self.asset("Packages/example/Runtime/test.cs")
        self.meta("Packages/example/Runtime")
        self.repo.write("Packages/manifest.json", "{}")
        self.repo.write("Packages/packages-lock.json", "{}")
        self.repo.write("Packages/external/test.txt", "outside")
        self.assertEqual(Status.PASS, self.run_check().status)

    def test_embedded_package_missing_meta(self):
        self.repo.write("Packages/example/package.json", "{}")
        result = self.run_check()
        self.assertEqual(Status.FAIL, result.status)
        self.assertEqual("Packages/example/package.json", result.findings[0].path)

    def test_nested_package_json_does_not_define_embedded_root(self):
        self.repo.write("Packages/example/nested/package.json", "{}")
        self.assertEqual(Status.PASS, self.run_check().status)

    def test_unity_ignored_files_folders_and_metas_are_outside_scope(self):
        for name in (".hidden", "backup~", "cvs", "CVS", "CvS", "cache.tmp"):
            self.repo.write(f"Assets/{name}/nested/file.txt", "ignored")
            self.repo.write(f"Assets/{name}.meta", "also ignored, invalid guid")
            self.repo.write(f"Packages/example/{name}/file.txt", "ignored")
        self.asset("Packages/example/package.json", "{}")
        self.repo.write("Assets/.hidden.txt", "ignored")
        self.repo.write("Assets/backup.txt~", "ignored")
        self.repo.write("Assets/file.tmp", "ignored")
        self.assertEqual(Status.PASS, self.run_check().status)

    def test_full_head_tree_includes_unchanged_missing_meta(self):
        self.repo.write("Assets/existing.txt", "missing meta")
        base = self.repo.commit()
        self.repo.write("README.md", "new change")
        head = self.repo.commit()
        self.assertEqual(Status.FAIL, unity_meta.run(self.repo.context(base, head)).status)

    def test_worktree_repairs_do_not_change_head_result(self):
        self.repo.write("Assets/test.txt", "missing meta")
        head = self.repo.commit()
        self.meta("Assets/test.txt")
        self.assertEqual(Status.FAIL, unity_meta.run(self.repo.context(None, head)).status)

    def test_no_target_files_or_empty_tree_pass(self):
        result = self.run_check()
        self.assertEqual(Status.PASS, result.status)
        self.assertIn("0 件", result.note)
        self.repo.write("README.md", "outside")
        self.repo.write("Packages/manifest.json", "{}")
        self.assertEqual(Status.PASS, self.run_check().status)

    def test_batch_reads_all_metas_in_one_call(self):
        for i in range(25):
            self.asset(f"Assets/test-{i}.txt")
        ctx = self.repo.context(None, self.repo.commit())
        with patch.object(ctx, "git_bytes", wraps=ctx.git_bytes) as calls:
            self.assertEqual(Status.PASS, unity_meta.run(ctx).status)
        self.assertEqual(1, sum(c.args[:2] == ("cat-file", "--batch") for c in calls.call_args_list))

    def test_broken_batch_output_raises_instead_of_passing(self):
        self.asset("Assets/test.txt")
        ctx = self.repo.context(None, self.repo.commit())
        git_bytes = ctx.git_bytes
        for broken in (b"", b"missing\n", b"abcd blob 99\nshort\n"):
            def corrupt(*args, **kwargs):
                return broken if args[:2] == ("cat-file", "--batch") else git_bytes(*args, **kwargs)
            with self.subTest(broken=broken), patch.object(ctx, "git_bytes", side_effect=corrupt):
                with self.assertRaises(GitError):
                    unity_meta.run(ctx)

    def test_result_is_deterministic(self):
        self.repo.write("Assets/z.txt", "missing")
        self.repo.write("Assets/a.txt", "missing")
        ctx = self.repo.context(None, self.repo.commit())
        first = unity_meta.run(ctx)
        second = unity_meta.run(ctx)
        self.assertEqual(Status.FAIL, first.status)
        self.assertEqual(first.to_dict(), second.to_dict())
        self.assertEqual(["Assets/a.txt", "Assets/z.txt"], [f.path for f in first.findings])
