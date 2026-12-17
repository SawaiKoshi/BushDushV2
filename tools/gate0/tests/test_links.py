"""G0-9 links のテスト。異常系はすべて run(ctx) を通して FAIL になることを確かめる。"""
from __future__ import annotations

import subprocess
import unittest
import uuid
from pathlib import Path

from helpers import NOREPLY, TempRepo
from lib import Context, Status
from checks import links

REPO_ROOT = Path(__file__).resolve().parents[3]


def commit_files(repo: TempRepo, files: dict) -> str:
    """git fast-import で、作業ツリーを使わずに、files だけを含む（親のない）コミットを作り、SHA を返す。"""
    ref = "refs/tests/" + uuid.uuid4().hex
    marks = repo.path / ".git" / ("marks-" + uuid.uuid4().hex)
    msg = b"test"
    out = [("commit %s\nmark :1\ncommitter Example User <%s> 1767225600 +0000\n" % (ref, NOREPLY)).encode(),
           b"data %d\n" % len(msg), msg, b"\n"]
    for path in sorted(files):
        data = files[path].encode("utf-8") if isinstance(files[path], str) else files[path]
        out += [("M 100644 inline %s\ndata %d\n" % (path, len(data))).encode("utf-8"), data, b"\n"]
    subprocess.run(["git", "-C", str(repo.path), "fast-import", "--quiet", "--export-marks=" + str(marks)],
                   input=b"".join(out), check=True, capture_output=True)
    sha = marks.read_text().split()[1]
    marks.unlink()
    return sha


class LinksBase(unittest.TestCase):
    """リポジトリはクラスで 1 つだけ作る。各テストは、親のない独立したコミットを作って検査する（状態を共有しない）。"""

    @classmethod
    def setUpClass(cls):
        cls.repo = TempRepo()
        cls.addClassCleanup(cls.repo.cleanup)

    def run_links(self, files: dict[str, str | bytes]):
        sha = commit_files(self.repo, files)
        return links.run(self.repo.context(None, sha))

    def assertPasses(self, files):
        res = self.run_links(files)
        self.assertEqual(res.status, Status.PASS, [(f.path, f.line, f.message) for f in res.findings])

    def assertFailsWith(self, files, needle=""):
        res = self.run_links(files)
        self.assertEqual(res.status, Status.FAIL, res.note)
        self.assertIn(needle, "\n".join(f.message for f in res.findings))
        return res


class SyncWithRepoTests(unittest.TestCase):
    """実際のリポジトリの .md が合格する（補助）。REPO_ROOT が Git の作業ツリーのときだけ。"""

    def setUp(self):
        if not (REPO_ROOT / ".git").exists():
            self.skipTest("REPO_ROOT が Git の作業ツリーではない（CI の git archive の展開先など）")

    def test_real_head_passes(self):
        res = links.run(Context(repo=REPO_ROOT, head="HEAD"))
        self.assertEqual(res.status, Status.PASS, [(f.path, f.line, f.message) for f in res.findings])


class NormalTests(LinksBase):
    def test_relative_file_and_folder(self):
        self.assertPasses({
            "README.md": "[a](docs/a.md) [d](docs/) [d2](docs) [root](.)\n",
            "docs/a.md": "[up](../README.md) [self](a.md#sec) [dot](./a.md)\n",
        })

    def test_root_relative(self):
        self.assertPasses({"README.md": "x", "docs/deep/a.md": "[r](/README.md) [d](/docs/deep/)\n"})

    def test_fragment_and_title(self):
        self.assertPasses({"README.md": '[a](a.md#x "title") [b](a.md \'t\') [c](a.md#y)\n', "a.md": "x"})

    def test_angle_brackets_and_spaces(self):
        self.assertPasses({"README.md": "[a](<my file.md>) [b](my%20file.md)\n", "my file.md": "x"})

    def test_percent_encoded_japanese(self):
        self.assertPasses({"README.md": "[a](%E6%97%A5%E6%9C%AC.md)\n", "日本.md": "x"})

    def test_image(self):
        self.assertPasses({"README.md": "![alt](img/a.png)\n", "img/a.png": b"\x89PNG"})

    def test_nested_image_link(self):
        self.assertPasses({"README.md": "[![alt](img/a.png)](docs/a.md)\n", "img/a.png": b"x", "docs/a.md": "x"})

    def test_external_and_anchor_links_ignored(self):
        self.assertPasses({"README.md": (
            "[a](https://example.com/x) [b](http://example.com) [c](mailto:a@example.com) "
            "[d](#section) [e](HTTPS://EXAMPLE.COM)\n")})

    def test_parentheses_in_path(self):
        self.assertPasses({"README.md": "[a](a(1).md)\n", "a(1).md": "x"})

    def test_fenced_code_block_ignored(self):
        self.assertPasses({"README.md": "```\n[a](missing.md)\n```\n~~~md\n[b](missing.md)\n~~~\n"})

    def test_four_backtick_fence_with_inner_fence(self):
        self.assertPasses({"README.md": "````\n```\n[a](missing.md)\n```\n[b](missing.md)\n````\n"})

    def test_inline_code_ignored(self):
        self.assertPasses({"README.md": "`[a](missing.md)` と ``[b](`x`)(missing.md)``\n"})

    def test_fixtures_directory_excluded(self):
        self.assertPasses({"README.md": "x", "tools/gate0/tests/fixtures/bad.md": "[a](missing.md)\n"})

    def test_no_md_files(self):
        self.assertPasses({"a.txt": "[a](missing.md)"})

    def test_empty_md(self):
        self.assertPasses({"README.md": ""})

    def test_crlf(self):
        self.assertPasses({"README.md": "[a](a.md)\r\n", "a.md": "x"})

    def test_link_to_non_md_file(self):
        self.assertPasses({"README.md": "[a](.github/x.yml)\n", ".github/x.yml": "a: 1\n"})

    def test_uppercase_extension_is_checked_too(self):
        res = self.run_links({"A.MD": "[a](missing.md)\n"})
        self.assertEqual(res.status, Status.FAIL)


class AbnormalTests(LinksBase):
    def test_missing_file_reports_source_line_target(self):
        res = self.assertFailsWith({"docs/a.md": "ok\n\nちがう [x](nothing.md) です\n"}, "nothing.md")
        f = res.findings[0]
        self.assertEqual((f.path, f.line), ("docs/a.md", 3))

    def test_resolved_from_source_directory_not_root(self):
        self.assertFailsWith({"README.md": "x", "docs/a.md": "[r](README.md)\n"}, "README.md")

    def test_root_relative_missing(self):
        self.assertFailsWith({"docs/a.md": "[r](/nothing.md)\n"}, "nothing.md")

    def test_outside_repository(self):
        self.assertFailsWith({"a.md": "[r](../outside.md)\n"}, "リポジトリの外")

    def test_outside_repository_after_descending(self):
        self.assertFailsWith({"docs/a.md": "[r](../../x.md)\n"}, "リポジトリの外")

    def test_dotdot_that_stays_inside_is_ok_but_missing(self):
        self.assertFailsWith({"docs/a.md": "[r](x/../nothing.md)\n"}, "nothing.md")

    def test_missing_image(self):
        self.assertFailsWith({"README.md": "![alt](img/none.png)\n"}, "none.png")

    def test_missing_folder(self):
        self.assertFailsWith({"README.md": "[d](nodir/)\n"}, "nodir/")

    def test_file_with_trailing_slash(self):
        self.assertFailsWith({"README.md": "[d](a.md/)\n", "a.md": "x"}, "a.md/")

    def test_case_mismatch(self):
        self.assertFailsWith({"README.md": "[a](Docs/A.md)\n", "docs/a.md": "x"}, "Docs/A.md")

    def test_backslash_path(self):
        self.assertFailsWith({"README.md": "[a](docs\\a.md)\n", "docs/a.md": "x"}, "a.md")

    def test_bad_percent_encoding(self):
        self.assertFailsWith({"README.md": "[a](%FF.md)\n"}, "エンコード")

    def test_encoded_name_not_found(self):
        self.assertFailsWith({"README.md": "[a](my%20file.md)\n", "my_file.md": "x"}, "my%20file.md")

    def test_empty_target(self):
        self.assertFailsWith({"README.md": "[a]()\n"}, "空")

    def test_fragment_only_with_path_still_checks_path(self):
        self.assertFailsWith({"README.md": "[a](nothing.md#section)\n"}, "nothing.md#section")

    def test_unknown_scheme_is_not_exempt(self):
        self.assertFailsWith({"README.md": "[a](ftp://example.com/x)\n"}, "ftp:")

    def test_non_utf8_md(self):
        self.assertFailsWith({"README.md": b"[a](\xff.md)\n"}, "UTF-8")

    def test_broken_link_after_code_block(self):
        res = self.assertFailsWith({"README.md": "```\n[a](x.md)\n```\n[b](missing.md)\n"}, "missing.md")
        self.assertEqual(res.findings[0].line, 4)

    def test_unclosed_fence_hides_following_lines_like_markdown(self):
        # 閉じていないコードブロックは末尾まで続く（CommonMark と同じ）。前の行のリンクは検査される
        res = self.assertFailsWith({"README.md": "[a](missing.md)\n```\n[b](also-missing.md)\n"}, "missing.md")
        self.assertEqual(len(res.findings), 1)

    def test_unmatched_backtick_does_not_hide_link(self):
        self.assertFailsWith({"README.md": "`未完 [a](missing.md)\n"}, "missing.md")

    def test_inline_code_does_not_hide_other_link_on_the_line(self):
        self.assertFailsWith({"README.md": "`code` [a](missing.md)\n"}, "missing.md")

    def test_multiple_findings_are_sorted_and_deterministic(self):
        files = {"b.md": "[x](n1.md)\n[y](n2.md)\n", "a.md": "[z](n3.md)\n"}
        r1 = self.run_links(files)
        keys = [(f.path, f.line) for f in r1.findings]
        self.assertEqual(keys, [("a.md", 1), ("b.md", 1), ("b.md", 2)])

    def test_fixture_exclusion_is_only_for_that_directory(self):
        self.assertFailsWith({"tools/gate0/tests/other/bad.md": "[a](missing.md)\n"}, "missing.md")


class UnitTests(unittest.TestCase):
    def test_resolve(self):
        self.assertEqual(links.resolve("docs/a.md", "../README.md"), "README.md")
        self.assertEqual(links.resolve("docs/a.md", "/x/y.md"), "x/y.md")
        self.assertEqual(links.resolve("a.md", "."), "")
        self.assertIsNone(links.resolve("a.md", "../x"))
        with self.assertRaises(ValueError):
            links.resolve("a.md", "%FF")

    def test_extract_links(self):
        self.assertEqual(links.extract_links("[a](x.md) ![b](y.png \"t\")\n"), [(1, "x.md"), (1, "y.png")])

    # ---- 誤検出の修正（レビュー指摘 4B-1-R1 Codex #8） ----
    def test_bracket_paren_without_opening_bracket_is_not_link(self):
        self.assertEqual(links.extract_links("配列 a] (b) と x](y.md)\n"), [])

    def test_escaped_bracket_is_not_link(self):
        self.assertEqual(links.extract_links("\\[a\\](x.md)\n"), [])

    def test_escaped_parens_in_destination_are_unescaped(self):
        self.assertEqual(links.extract_links("[a](file\\(1\\).md)\n"), [(1, "file(1).md")])

    def test_nested_brackets_in_text(self):
        self.assertEqual(links.extract_links("[a [b] c](x.md)\n"), [(1, "x.md")])

    def test_html_comment_is_skipped_across_lines(self):
        text = "<!-- [a](missing.md)\n[b](missing2.md) -->\n[c](x.md)\n"
        self.assertEqual(links.extract_links(text), [(3, "x.md")])


    # ---- 4B-1-R2 Codex #4・#5 ----
    def test_backticks_inside_comment_do_not_extend_comment(self):
        text = "<!-- `a --> [x](missing.md) `b`\n"
        self.assertEqual(links.extract_links(text), [(1, "missing.md")])

    def test_comment_marker_inside_code_span_is_literal(self):
        self.assertEqual(links.extract_links("`<!--` [x](missing.md)\n"), [(1, "missing.md")])

    def test_fence_inside_comment_does_not_start_code_block(self):
        text = "<!--\n```\n-->\n[x](missing.md)\n"
        self.assertEqual(links.extract_links(text), [(4, "missing.md")])

    # ---- 4B-1-R3 ----
    def test_escaped_gt_inside_angle_brackets(self):
        self.assertEqual(links.extract_links("[x](<file\\>x.md>)\n"), [(1, "file>x.md")])

    def test_escaped_backtick_does_not_start_code(self):
        self.assertEqual(links.extract_links("\\`[x](missing.md) `\n"), [(1, "missing.md")])

    def test_unclosed_inline_comment_is_literal(self):
        text = "text <!-- not closed\n[x](missing.md)\n"
        self.assertEqual(links.extract_links(text), [(2, "missing.md")])

    def test_block_comment_at_line_start_spans_lines(self):
        text = "<!-- start\n[x](missing.md)\n-->\n[y](y.md)\n"
        self.assertEqual(links.extract_links(text), [(4, "y.md")])

    # ---- 4B-1-R4 ----
    def test_inline_comment_closed_on_later_line_of_same_paragraph(self):
        text = "text <!--\n[x](missing.md)\n-->\n[y](y.md)\n"
        self.assertEqual(links.extract_links(text), [(4, "y.md")])

    def test_inline_comment_not_closed_before_blank_line_is_literal(self):
        text = "text <!--\n[x](missing.md)\n\n-->\n"
        self.assertEqual(links.extract_links(text), [(2, "missing.md")])

    def test_escaped_comment_start_is_literal(self):
        self.assertEqual(links.extract_links("\\<!-- [x](missing.md) -->\n"), [(1, "missing.md")])

    # ---- 4B-1-R5 ----
    def test_inline_comment_end_search_stops_at_block_start(self):
        for sep in ("# heading", "- item", "> quote"):
            with self.subTest(sep=sep):
                text = f"text <!--\n{sep}\n[x](missing.md)\n-->\n"
                self.assertIn((3, "missing.md"), links.extract_links(text))

    def test_thematic_break_and_setext_underline_end_paragraph(self):
        # 最終確認 Claude #2
        for sep in ("---", "***", "___", "===", "- - -"):
            with self.subTest(sep=sep):
                text = f"見出し <!-- [x](missing.md)\n{sep}\n-->\n"
                self.assertIn((1, "missing.md"), links.extract_links(text))

    def test_many_closed_comment_lines_are_fast(self):
        # 最終確認 Claude #3: 同じ行で閉じるコメントや、コメントの中の行では、後の行を走査しない
        import time
        for row in ("ordinary <!-- ok -->\n", "a <!--\n"):
            with self.subTest(row=row):
                start = time.monotonic()
                links.extract_links(row * 8000)
                self.assertLess(time.monotonic() - start, 1.0)

    def test_long_paragraph_is_linear_time(self):
        import time
        text = "ordinary text\n" * 20000
        start = time.monotonic()
        links.extract_links(text)
        self.assertLess(time.monotonic() - start, 1.0)

    def test_angle_bracket_destination_is_unescaped(self):
        self.assertEqual(links.extract_links("[x](<file\\(1\\).md>)\n"), [(1, "file(1).md")])


class EscapedLinkRunTests(LinksBase):
    def test_escaped_parens_to_existing_file_pass(self):
        self.assertPasses({"a.md": "[x](file\\(1\\).md)\n", "file(1).md": "x\n"})

    def test_escaped_parens_to_missing_file_fail(self):
        self.assertFailsWith({"a.md": "[x](file\\(2\\).md)\n", "file(1).md": "x\n"}, "file(2).md")

    def test_link_after_comment_still_checked(self):
        self.assertFailsWith({"a.md": "<!-- note -->[x](missing.md)\n"}, "missing.md")


if __name__ == "__main__":
    unittest.main()
