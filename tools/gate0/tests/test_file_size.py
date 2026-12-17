"""G0-5: 小さい fixture で境界を検証し、異常系も run を通す。"""
import os
import subprocess
from unittest.mock import patch

from helpers import RepoTestCase
from checks import file_size
from lib import Status

POINTER = (b"version https://git-lfs.github.com/spec/v1\n"
           b"oid sha256:" + b"0" * 64 + b"\nsize 123456789\n")


class FileSizeTests(RepoTestCase):
    def setUp(self):
        super().setUp()
        # LFS のインストール状態やユーザーの属性に依存せず、生の blob を作る。
        for key in ("filter.lfs.process", "filter.lfs.clean", "filter.lfs.smudge"):
            self.repo.git("config", key, "")
        self.repo.git("config", "filter.lfs.required", "false")
        self.repo.git("config", "core.attributesFile", os.devnull)
        self.base = self.repo.commit("base")

    def context(self):
        return self.repo.context(self.base, self.repo.commit())

    def test_default_limits(self):
        self.assertEqual(10 * 1024 * 1024, file_size.SOFT_LIMIT)
        self.assertEqual(100 * 1024 * 1024, file_size.HARD_LIMIT)

    def test_small_and_empty_files_pass(self):
        self.repo.write("small.txt", "small")
        self.repo.write("empty.txt", b"")
        result = file_size.run(self.context())
        self.assertEqual(Status.PASS, result.status)
        self.assertIn("2 件", result.note)

    def test_soft_boundary_and_hard_boundary_through_run(self):
        for size, expected in ((9, Status.PASS), (10, Status.PASS), (11, Status.FAIL),
                               (19, Status.FAIL), (20, Status.FAIL), (21, Status.FAIL)):
            with self.subTest(size=size):
                self.repo.write("data.bin", b"x" * size)
                ctx = self.context()
                with patch.object(file_size, "SOFT_LIMIT", 10), patch.object(file_size, "HARD_LIMIT", 20):
                    result = file_size.run(ctx)
                self.assertEqual(expected, result.status)
                self.assertEqual(size >= 20, any("上限" in f.message for f in result.findings))

    def test_hard_boundary_below_limit_with_lfs_pointer(self):
        self.repo.write(".gitattributes", "*.bin filter=lfs\n")
        self.repo.write("data.bin", POINTER)
        ctx = self.context()
        for hard, expected in ((len(POINTER) + 1, Status.PASS), (len(POINTER), Status.FAIL)):
            with self.subTest(hard=hard), patch.object(file_size, "SOFT_LIMIT", 30), \
                    patch.object(file_size, "HARD_LIMIT", hard):
                result = file_size.run(ctx)
                self.assertEqual(expected, result.status)
                if expected is Status.FAIL:
                    self.assertTrue(any("上限" in f.message for f in result.findings))

    def test_lfs_pointer_passes_with_size_of_pointer_not_declared_size(self):
        self.repo.write(".gitattributes", "*.bin filter=lfs\n")
        self.repo.write("data.bin", POINTER)
        with patch.object(file_size, "SOFT_LIMIT", 30):
            self.assertEqual(Status.PASS, file_size.run(self.context()).status)

    def test_lfs_pointer_with_trailing_data_fails_at_1024_and_1025_bytes(self):
        # 以前は 1024 バイト以下で先頭が合えば合格にしていた（レビュー指摘 4B-1-R1 Codex #3）。書式の外の末尾は不合格
        self.repo.write(".gitattributes", "*.bin filter=lfs\n")
        for size in (len(POINTER) + 1, 1024, 1025):
            with self.subTest(size=size):
                self.repo.write("data.bin", POINTER + b"x" * (size - len(POINTER)))
                result = file_size.run(self.context())
                self.assertEqual(Status.FAIL, result.status)

    def test_malformed_lfs_pointers_fail(self):
        self.repo.write(".gitattributes", "*.bin filter=lfs\n")
        version = b"version https://git-lfs.github.com/spec/v1\n"
        oid = b"oid sha256:" + b"0" * 64 + b"\n"
        for content in (version, version + oid, version + b"size 1\n",
                        version + b"oid sha256:" + b"0" * 63 + b"\nsize 1\n",
                        version + b"oid sha256:" + b"G" * 64 + b"\nsize 1\n",
                        version + oid + b"size 01\n", version + oid + b"size -1\n",
                        version + oid + b"size 1", POINTER.replace(b"\n", b"\r\n")):
            with self.subTest(content=content):
                self.repo.write("data.bin", content)
                result = file_size.run(self.context())
                self.assertEqual(Status.FAIL, result.status)
                self.assertTrue(any("ポインタ" in f.message for f in result.findings))

    def test_lfs_pointer_size_upper_boundary(self):
        # Git LFS が受け付ける size は符号付き 64 ビットまで（4B-1-R2 Codex #3）
        self.repo.write(".gitattributes", "*.bin filter=lfs\n")
        head = (b"version https://git-lfs.github.com/spec/v1\n"
                b"oid sha256:" + b"0" * 64 + b"\n")
        for size, expected in ((2 ** 63 - 1, Status.PASS), (2 ** 63, Status.FAIL), (10 ** 25, Status.FAIL)):
            with self.subTest(size=size):
                self.repo.write("data.bin", head + b"size " + str(size).encode() + b"\n")
                self.assertEqual(expected, file_size.run(self.context()).status)

    def test_attribute_change_checks_existing_files(self):
        # 既存の実体ファイルを、属性の変更だけで LFS の対象にする（レビュー指摘 4B-1-R1 Codex #4）
        self.repo.write("Assets/tex.bin", b"raw texture data")
        self.base = self.repo.commit()
        self.repo.write("Assets/.gitattributes", "*.bin filter=lfs\n")
        result = file_size.run(self.context())
        self.assertEqual(Status.FAIL, result.status)
        self.assertEqual(["Assets/tex.bin"], [f.path for f in result.findings])
        self.assertIn("全ファイル", result.note)

    def test_large_blob_in_intermediate_commit_fails(self):
        # 途中のコミットで入れて、後で消した大きな blob（レビュー指摘 4B-1-R1 Claude #8）
        self.repo.write("big.bin", b"x" * 31)
        self.repo.commit("add big")
        self.repo.remove("big.bin")
        with patch.object(file_size, "SOFT_LIMIT", 30):
            result = file_size.run(self.context())
        self.assertEqual(Status.FAIL, result.status)
        self.assertTrue(any(f.path == "big.bin" and "途中のコミット" in f.message for f in result.findings))

    def test_large_blob_replaced_by_small_one_fails(self):
        self.repo.write("data.bin", b"x" * 31)
        self.repo.commit("big")
        self.repo.write("data.bin", b"small")
        with patch.object(file_size, "SOFT_LIMIT", 30):
            result = file_size.run(self.context())
        self.assertEqual(Status.FAIL, result.status)

    def test_lfs_raw_empty_and_wrong_prefix_fail(self):
        self.repo.write(".gitattributes", "*.bin filter=lfs\n")
        for content in (b"", b"raw content", b"\n" + POINTER,
                        POINTER.replace(b"version", b"Version", 1)):
            with self.subTest(content=content):
                self.repo.write("data.bin", content)
                result = file_size.run(self.context())
                self.assertEqual(Status.FAIL, result.status)
                self.assertTrue(any(f.path == "data.bin" and "ポインタ" in f.message for f in result.findings))

    def test_large_lfs_raw_data_is_not_read_in_full(self):
        self.repo.write(".gitattributes", "*.bin filter=lfs\n")
        self.repo.write("data.bin", b"x" * 1025)
        ctx = self.context()
        with patch.object(ctx, "read_blob", wraps=ctx.read_blob) as read:
            self.assertEqual(Status.FAIL, file_size.run(ctx).status)
            read.assert_not_called()

    def test_head_lfs_tracking_is_used_when_worktree_removes_it(self):
        self.repo.write(".gitattributes", "*.bin filter=lfs\n")
        self.repo.write("data.bin", "raw content")
        ctx = self.context()
        self.repo.write(".gitattributes", "*.bin -filter\n")
        self.assertEqual(Status.FAIL, file_size.run(ctx).status)

    def test_worktree_lfs_tracking_cannot_make_head_pass(self):
        self.repo.write(".gitattributes", "*.bin -filter\n")
        self.repo.write("data.bin", POINTER)
        ctx = self.context()
        self.repo.write(".gitattributes", "*.bin filter=lfs\n")
        with patch.object(file_size, "SOFT_LIMIT", 30):
            self.assertEqual(Status.FAIL, file_size.run(ctx).status)

    def test_nested_head_attributes_and_paths_with_spaces_and_unicode(self):
        self.repo.write("folder/.gitattributes", "*.bin filter=lfs\n")
        self.repo.write("folder/example 資産.bin", POINTER)
        with patch.object(file_size, "SOFT_LIMIT", 30):
            self.assertEqual(Status.PASS, file_size.run(self.context()).status)

    def test_other_filter_is_not_lfs(self):
        self.repo.write(".gitattributes", "*.bin filter=example\n")
        self.repo.write("data.bin", b"x" * 40)
        with patch.object(file_size, "SOFT_LIMIT", 30):
            self.assertEqual(Status.FAIL, file_size.run(self.context()).status)

    def test_modified_files_are_checked_and_unchanged_files_are_excluded(self):
        self.repo.write("unchanged.bin", b"x" * 40)
        self.repo.write("modified.bin", "small")
        self.base = self.repo.commit()
        self.repo.write("modified.bin", b"x" * 31)
        with patch.object(file_size, "SOFT_LIMIT", 30):
            result = file_size.run(self.context())
        self.assertEqual(Status.FAIL, result.status)
        self.assertEqual(["modified.bin"], [f.path for f in result.findings])

    def test_worktree_size_does_not_override_git_blob_size(self):
        self.repo.write("data.bin", b"x" * 31)
        ctx = self.context()
        self.repo.write("data.bin", "small")
        with patch.object(file_size, "SOFT_LIMIT", 30):
            self.assertEqual(Status.FAIL, file_size.run(ctx).status)

    def test_no_base_is_skipped(self):
        self.assertEqual(Status.SKIP, file_size.run(self.repo.context(None, self.base)).status)

    def test_no_changes_and_deleted_files_pass_without_attribute_probe(self):
        self.repo.write("deleted.bin", b"x" * 40)
        self.base = self.repo.commit()
        self.repo.remove("deleted.bin")
        ctx = self.context()
        with patch.object(ctx, "blob_sizes", side_effect=AssertionError("unexpected size query")):
            result = file_size.run(ctx)
        self.assertEqual(Status.PASS, result.status)
        self.assertIn("0 件", result.note)
        self.assertEqual(Status.PASS, file_size.run(self.repo.context(self.base, self.base)).status)

    def test_old_git_source_failure_returns_error_without_fallback(self):
        self.repo.write("data.bin", "small")
        ctx = self.context()
        real_run = subprocess.run

        def old_git(command, **kwargs):
            if "check-attr" in command:
                return subprocess.CompletedProcess(command, 129, stdout=b"", stderr=b"unknown option source")
            return real_run(command, **kwargs)

        with patch.object(file_size.subprocess, "run", side_effect=old_git) as calls:
            result = file_size.run(ctx)
        self.assertEqual(Status.ERROR, result.status)
        probes = [c for c in calls.call_args_list if "check-attr" in c.args[0]]
        self.assertEqual(1, len(probes))
        self.assertIn(f"--source={ctx.head}", probes[0].args[0])

    def test_empty_or_malformed_attribute_output_is_error(self):
        self.repo.write("data.bin", "small")
        ctx = self.context()
        for raw in (b"", b"data.bin\0filter\0", b"wrong.bin\0filter\0lfs\0",
                    b"data.bin\0wrong\0lfs\0", b"data.bin\0filter\0\0"):
            with self.subTest(raw=raw), patch.object(file_size, "_attribute_output", return_value=raw):
                self.assertEqual(Status.ERROR, file_size.run(ctx).status)

    def test_info_attributes_cannot_override_head_tracking(self):
        self.repo.write(".gitattributes", "*.bin filter=lfs\n")
        self.repo.write("data.bin", "raw content")
        ctx = self.context()
        self.repo.write(".git/info/attributes", "*.bin -filter\n")
        result = file_size.run(ctx)
        self.assertEqual(Status.ERROR, result.status)
        self.assertIn("info/attributes", result.note)

    def test_global_attributes_do_not_change_head_result(self):
        self.repo.write("local-attributes", "*.bin filter=lfs\n")
        self.repo.git("config", "core.attributesFile", str(self.repo.path / "local-attributes"))
        self.repo.write("data.bin", "raw content")
        self.assertEqual(Status.PASS, file_size.run(self.context()).status)

    def test_attribute_command_disables_global_and_system_sources(self):
        self.repo.write("data.bin", "small")
        ctx = self.context()
        with patch.object(file_size.subprocess, "run", wraps=subprocess.run) as calls:
            self.assertEqual(Status.PASS, file_size.run(ctx).status)
        probes = [c for c in calls.call_args_list if "check-attr" in c.args[0]]
        self.assertEqual(1, len(probes))
        self.assertIn("core.attributesFile=", probes[0].args[0])
        self.assertEqual("1", probes[0].kwargs["env"]["GIT_ATTR_NOSYSTEM"])

    def test_missing_or_invalid_blob_size_is_error(self):
        self.repo.write("data.bin", "small")
        ctx = self.context()
        for sizes in ({}, {"data.bin": -1}, {"data.bin": "5"}, {"other.bin": 5}):
            with self.subTest(sizes=sizes), patch.object(ctx, "blob_sizes", return_value=sizes):
                self.assertEqual(Status.ERROR, file_size.run(ctx).status)

    def test_newline_path_is_error_instead_of_unsafe_batch_request(self):
        ctx = self.repo.context(self.base, self.base)
        with patch.object(ctx, "changed_files", return_value=["line\nbreak.bin"]):
            self.assertEqual(Status.ERROR, file_size.run(ctx).status)

    def test_results_are_sorted_and_deterministic(self):
        self.repo.write("z.bin", b"x" * 31)
        self.repo.write("a.bin", b"x" * 31)
        ctx = self.context()
        with patch.object(file_size, "SOFT_LIMIT", 30):
            result = file_size.run(ctx)
            self.assertEqual(result.to_dict(), file_size.run(ctx).to_dict())
        self.assertEqual(Status.FAIL, result.status)
        self.assertEqual(["a.bin", "z.bin"], [f.path for f in result.findings])
