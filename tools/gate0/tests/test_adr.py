"""G0-6 adr のテスト。異常系はすべて run(ctx) を通して FAIL になることを確かめる。

正常系の元データは、このリポジトリの HEAD にある docs/adr/（現在の main の ADR と README）。
壊すテストは、その写しを一時リポジトリに作って書き換える。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from helpers import RepoTestCase  # helpers が sys.path に tools/gate0 を足す
from lib import Context, Status
from checks import adr

REPO_ROOT = Path(__file__).resolve().parents[3]
README = "docs/adr/README.md"
TEMPLATE = "docs/adr/template.md"

_REAL: dict[str, str] | None = None


def real_files() -> dict[str, str]:
    """HEAD の docs/adr/ の .md（README と template を含む）。"""
    global _REAL
    if _REAL is None:
        ctx = Context(repo=REPO_ROOT, head="HEAD")
        _REAL = {
            p: ctx.read_blob(p).decode("utf-8")
            for p in ctx.tree_files()
            if p.startswith("docs/adr/") and p.endswith(".md")
        }
    return dict(_REAL)


def path_of(files: dict[str, str], number: str) -> str:
    return next(p for p in files if p.startswith(f"docs/adr/{number}-"))


def edit(files: dict[str, str], path: str, old: str, new: str) -> None:
    assert old in files[path], f"テストの前提が崩れた: {path} に {old!r} がない"
    files[path] = files[path].replace(old, new, 1)


class AdrTestBase(RepoTestCase):
    def run_adr(self, files: dict[str, str | bytes]):
        for p, c in files.items():
            self.repo.write(p, c)
        sha = self.repo.commit("adr")
        return adr.run(self.repo.context(None, sha))

    def assertFailsWith(self, files, needle: str):
        res = self.run_adr(files)
        self.assertEqual(res.status, Status.FAIL, res.note)
        messages = "\n".join(f.message for f in res.findings)
        self.assertIn(needle, messages)
        return res


class RealMainTests(unittest.TestCase):
    def test_real_head_passes(self):
        res = adr.run(Context(repo=REPO_ROOT, head="HEAD"))
        self.assertEqual(res.status, Status.PASS, [f.message for f in res.findings])

    def test_real_files_include_nine_adrs(self):
        nums = [p for p in real_files() if p[len("docs/adr/"):len("docs/adr/") + 4].isdigit()]
        self.assertGreaterEqual(len(nums), 9)


class NormalTests(AdrTestBase):
    def test_copy_passes(self):
        res = self.run_adr(real_files())
        self.assertEqual(res.status, Status.PASS, [f.message for f in res.findings])

    def test_crlf_passes(self):
        files = {p: c.replace("\n", "\r\n") for p, c in real_files().items()}
        res = self.run_adr({p: c.encode("utf-8") for p, c in files.items()})
        self.assertEqual(res.status, Status.PASS, [f.message for f in res.findings])

    def test_related_with_quoted_issue_and_pr(self):
        files = real_files()
        edit(files, path_of(files, "0002"), "related: [ADR-0003]", 'related: [ADR-0003, "#12", "PR #34"]  # 注記')
        res = self.run_adr(files)
        self.assertEqual(res.status, Status.PASS, [f.message for f in res.findings])

    def test_related_empty_list(self):
        files = real_files()
        edit(files, path_of(files, "0002"), "related: [ADR-0003]", "related: []")
        res = self.run_adr(files)
        self.assertEqual(res.status, Status.PASS, [f.message for f in res.findings])

    def test_document_reviewed(self):
        files = real_files()
        edit(files, path_of(files, "0002"), "  document: pending", "  document: reviewed 2026-12-17")
        res = self.run_adr(files)
        self.assertEqual(res.status, Status.PASS, [f.message for f in res.findings])

    def test_superseded_pair(self):
        files = real_files()
        p2 = path_of(files, "0002")
        edit(files, p2, "status: accepted", "status: superseded")
        edit(files, p2, "superseded_by: null", "superseded_by: ADR-0003")
        edit(files, README, "| accepted | approved 2026-12-16 |\n| [0003]", "| superseded | approved 2026-12-16 |\n| [0003]")
        res = self.run_adr(files)
        self.assertEqual(res.status, Status.PASS, [f.message for f in res.findings])


class FileNameTests(AdrTestBase):
    def test_uppercase_filename(self):
        files = real_files()
        files["docs/adr/0010-Bad-Name.md"] = files[path_of(files, "0001")]
        self.assertFailsWith(files, "ファイル名")

    def test_filename_without_description(self):
        files = real_files()
        files["docs/adr/0010.md"] = files[path_of(files, "0001")]
        self.assertFailsWith(files, "ファイル名")

    def test_duplicate_number(self):
        files = real_files()
        files["docs/adr/0001-another.md"] = files[path_of(files, "0001")]
        self.assertFailsWith(files, "重複")

    def test_subfolder_not_allowed(self):
        files = real_files()
        files["docs/adr/sub/0010-x.md"] = files[path_of(files, "0001")]
        self.assertFailsWith(files, "フォルダ")

    def test_no_adr(self):
        res = self.run_adr({README: real_files()[README], TEMPLATE: real_files()[TEMPLATE]})
        self.assertEqual(res.status, Status.FAIL)

    def test_empty_tree(self):
        res = self.run_adr({"other.txt": "x"})
        self.assertEqual(res.status, Status.FAIL)


class YamlTests(AdrTestBase):
    def mutate(self, number, old, new, needle):
        files = real_files()
        edit(files, path_of(files, number), old, new)
        return self.assertFailsWith(files, needle)

    def test_missing_key(self):
        self.mutate("0002", "related: [ADR-0003]\n", "", "必須のキー")

    def test_missing_nested_key(self):
        self.mutate("0002", "  document: pending\n", "", "owner_approval")

    def test_extra_key(self):
        self.mutate("0002", "related: [ADR-0003]\n", "related: [ADR-0003]\nfoo: bar\n", "余分なキー")

    def test_extra_nested_key(self):
        self.mutate("0002", "  document: pending\n", "  document: pending\n  other: x\n", "余分なキー")

    def test_id_mismatch(self):
        self.mutate("0002", "id: ADR-0002", "id: ADR-0003", "id はファイル名")

    def test_bad_status(self):
        self.mutate("0002", "status: accepted", "status: done", "status は")

    def test_bad_date_format(self):
        self.mutate("0002", "date_decided: 2026-12-16", "date_decided: 2026/12/16", "date_decided")

    def test_impossible_date(self):
        self.mutate("0002", "date_decided: 2026-12-16", "date_decided: 2026-13-45", "date_decided")

    def test_accepted_requires_decided_date(self):
        self.mutate("0002", "date_decided: 2026-12-16", "date_decided: null", "date_decided")

    def test_bad_record_type(self):
        self.mutate("0002", "record_type: retroactive", "record_type: later", "record_type")

    def test_bad_decision(self):
        self.mutate("0002", "  decision: approved 2026-12-16", "  decision: yes", "decision")

    def test_bad_document(self):
        self.mutate("0002", "  document: pending", "  document: approved 2026-12-16", "document")

    def test_accepted_with_pending_decision(self):
        self.mutate("0002", "  decision: approved 2026-12-16", "  decision: pending", "accepted")

    def test_accepted_with_rejected_decision(self):
        self.mutate("0002", "  decision: approved 2026-12-16", "  decision: rejected 2026-12-16", "accepted")

    def test_proposed_with_approved_decision(self):
        self.mutate("0009", "  decision: pending", "  decision: approved 2026-12-16", "proposed")

    def test_superseded_without_successor(self):
        self.mutate("0002", "status: accepted", "status: superseded", "superseded_by")

    def test_superseded_by_missing_adr(self):
        self.mutate("0002", "superseded_by: null", "superseded_by: ADR-0099", "ADR-0099")

    def test_supersedes_missing_adr(self):
        self.mutate("0002", "supersedes: null", "supersedes: ADR-0099", "ADR-0099")

    def test_supersedes_self(self):
        self.mutate("0002", "supersedes: null", "supersedes: ADR-0002", "自分自身")

    def test_related_missing_adr(self):
        self.mutate("0002", "related: [ADR-0003]", "related: [ADR-0003, ADR-0099]", "ADR-0099")

    def test_related_bad_item(self):
        self.mutate("0002", "related: [ADR-0003]", "related: [ADR-0003, hello]", "related の要素")

    def test_related_not_a_list(self):
        self.mutate("0002", "related: [ADR-0003]", "related: ADR-0003", "related")

    # ---- 対応していない書式は、黙って読み飛ばさず不合格にする ----
    def test_block_list_unsupported(self):
        self.mutate("0002", "related: [ADR-0003]", "related:\n  - ADR-0003", "YAML を読めない")

    def test_flow_mapping_unsupported(self):
        self.mutate("0002", "supersedes: null", "supersedes: {a: b}", "YAML を読めない")

    def test_anchor_unsupported(self):
        self.mutate("0002", "supersedes: null", "supersedes: &x ADR-0003", "YAML を読めない")

    def test_tab_unsupported(self):
        self.mutate("0002", "  document: pending", "\tdocument: pending", "YAML を読めない")

    def test_deep_nesting_unsupported(self):
        self.mutate("0002", "  document: pending", "  document: pending\n    deeper: x", "YAML を読めない")

    def test_duplicate_key(self):
        self.mutate("0002", "supersedes: null", "supersedes: null\nsupersedes: null", "重複")

    def test_empty_value_for_scalar(self):
        self.mutate("0002", "supersedes: null", "supersedes:", "YAML を読めない")

    def test_unclosed_list(self):
        self.mutate("0002", "related: [ADR-0003]", "related: [ADR-0003", "YAML を読めない")

    def test_unquoted_hash_item_is_comment(self):
        # YAML では ` #12` はコメントになるため、リストが閉じない。引用符で囲むのが正しい
        self.mutate("0002", "related: [ADR-0003]", "related: [ADR-0003, #12]", "YAML を読めない")

    def test_unclosed_quote(self):
        self.mutate("0002", "related: [ADR-0003]", 'related: [ADR-0003, "#12]', "YAML を読めない")

    def test_nested_list(self):
        self.mutate("0002", "related: [ADR-0003]", "related: [[ADR-0003]]", "YAML を読めない")

    def test_no_space_after_colon(self):
        self.mutate("0002", "supersedes: null", "supersedes:null", "YAML を読めない")

    def test_yaml_not_closed(self):
        files = real_files()
        p = path_of(files, "0002")
        files[p] = files[p].replace("\n---\n", "\n", 1)
        self.assertFailsWith(files, "YAML")

    def test_no_yaml(self):
        files = real_files()
        p = path_of(files, "0002")
        files[p] = "# ADR-0002: 何か\n\n本文だけ\n"
        self.assertFailsWith(files, "YAML")

    def test_empty_file(self):
        files = real_files()
        files[path_of(files, "0002")] = ""
        self.assertFailsWith(files, "YAML")

    def test_invalid_utf8(self):
        files = real_files()
        p = path_of(files, "0002")
        files[p] = b"---\nid: \xff\xfe\n---\n"
        res = self.run_adr(files)
        self.assertEqual(res.status, Status.FAIL)
        self.assertIn("UTF-8", "\n".join(f.message for f in res.findings))


class ParserUnitTests(unittest.TestCase):
    def test_parse_template(self):
        data, _ = adr.parse_front_matter(real_files()[TEMPLATE])
        self.assertEqual(data["status"], "proposed")
        self.assertIsNone(data["date_decided"])
        self.assertEqual(data["related"], [])
        self.assertEqual(data["owner_approval"], {"decision": "pending", "document": "pending"})

    def test_hash_inside_quotes_is_kept(self):
        data, _ = adr.parse_front_matter('---\nrelated: ["#12", "PR #34"]\n---\n')
        self.assertEqual(data["related"], ["#12", "PR #34"])

    def test_comment_removed(self):
        data, _ = adr.parse_front_matter("---\nstatus: proposed   # a | b\n---\n")
        self.assertEqual(data["status"], "proposed")

    def test_error_has_line_number(self):
        with self.assertRaises(adr.YamlError) as cm:
            adr.parse_front_matter("---\nid: ADR-0001\nbad line\n---\n")
        self.assertIn("3 行目", str(cm.exception))


class HeadingTests(AdrTestBase):
    def mutate(self, number, old, new, needle):
        files = real_files()
        edit(files, path_of(files, number), old, new)
        return self.assertFailsWith(files, needle)

    def test_missing_h2(self):
        self.mutate("0002", "## トレードオフ", "## 別の見出し", "## トレードオフ")

    def test_misordered_h2(self):
        files = real_files()
        p = path_of(files, "0009")
        text = files[p]
        text = text.replace("## 影響", "## @@A", 1).replace("## 再検討の条件", "## 影響", 1).replace("## @@A", "## 再検討の条件", 1)
        files[p] = text
        self.assertFailsWith(files, "順序")

    def test_duplicate_h2(self):
        self.mutate("0009", "## 影響", "## 影響\n\n仮\n\n## 影響", "個ある")

    def test_h2_only_inside_code_fence_does_not_count(self):
        self.mutate("0009", "## 未決事項", "```\n## 未決事項\n```", "## 未決事項")

    def test_missing_retro_subsection(self):
        self.mutate("0002", "### 事後の知見", "#### 事後の知見", "事後の知見")

    def test_retro_subsections_wrong_order(self):
        files = real_files()
        p = path_of(files, "0002")
        files[p] = files[p].replace("### 当時の根拠", "### @@", 1).replace("### 事後の知見", "### 当時の根拠", 1).replace("### @@", "### 事後の知見", 1)
        self.assertFailsWith(files, "より前")

    def test_retro_subsection_outside_basis_section(self):
        files = real_files()
        p = path_of(files, "0002")
        files[p] = files[p].replace("### 事後の知見", "#### x", 1) + "\n### 事後の知見\n\nx\n"
        self.assertFailsWith(files, "事後の知見")

    def test_h1_title_mismatch(self):
        files = real_files()
        p = path_of(files, "0002")
        first_line = next(l for l in files[p].split("\n") if l.startswith("# ADR-0002: "))
        files[p] = files[p].replace(first_line, first_line + "（違い）", 1)
        self.assertFailsWith(files, "title")

    def test_h1_number_mismatch(self):
        self.mutate("0002", "# ADR-0002: ", "# ADR-0003: ", "title")

    def test_h1_missing(self):
        files = real_files()
        p = path_of(files, "0002")
        files[p] = files[p].replace("# ADR-0002: ", "ADR-0002: ", 1)
        self.assertFailsWith(files, "見出し")

    def test_normal_adr_does_not_need_retro_subsections(self):
        res = self.run_adr(real_files())  # 0009 は normal。小節がなくても合格する
        self.assertEqual(res.status, Status.PASS)


class ReadmeTableTests(AdrTestBase):
    def mutate_readme(self, old, new, needle):
        files = real_files()
        edit(files, README, old, new)
        return self.assertFailsWith(files, needle)

    def test_row_missing(self):
        files = real_files()
        lines = files[README].split("\n")
        files[README] = "\n".join(l for l in lines if not l.startswith("| [0004]"))
        self.assertFailsWith(files, "ADR-0004 が一覧の表にない")

    def test_row_without_adr_file(self):
        files = real_files()
        edit(files, README, "| [0009]", "| [0010](0010-x.md) | x | proposed | pending |\n| [0009]")
        self.assertFailsWith(files, "ADR-0010")

    def test_row_duplicated(self):
        files = real_files()
        row = next(l for l in files[README].split("\n") if l.startswith("| [0004]"))
        edit(files, README, row, row + "\n" + row)
        self.assertFailsWith(files, "重複")

    def test_wrong_status(self):
        self.mutate_readme("| accepted | approved 2026-12-16 |\n| [0002]", "| proposed | approved 2026-12-16 |\n| [0002]", "状態")

    def test_wrong_decision(self):
        self.mutate_readme("| proposed | pending |", "| proposed | approved 2026-12-16 |", "判断の承認")

    def test_wrong_title(self):
        self.mutate_readme("設計判断を ADR で記録する |", "設計判断を記録する |", "タイトル")

    def test_wrong_link_target(self):
        self.mutate_readme("(0004-google-drive-for-backups-and-records.md)", "(0004-other.md)", "リンク先")

    def test_bad_first_cell(self):
        self.mutate_readme("| [0004](0004-google-drive-for-backups-and-records.md) |", "| 0004 |", "1 列目")

    def test_wrong_column_count(self):
        self.mutate_readme("| accepted | approved 2026-12-16 |\n| [0002]", "| accepted |\n| [0002]", "列数")

    def test_wrong_header(self):
        self.mutate_readme("| ADR | タイトル | 状態 | 判断の承認 |", "| ADR | 題 | 状態 | 判断の承認 |", "見出し")

    def test_section_missing(self):
        self.mutate_readme("## 一覧", "## 一覧表", "## 一覧")

    def test_readme_missing(self):
        files = real_files()
        del files[README]
        self.assertFailsWith(files, "README.md がない")

    def test_table_after_other_section_is_ignored(self):
        # 「承認済みで…」の表に ADR の行を足しても、一覧の代わりにはならない
        files = real_files()
        lines = files[README].split("\n")
        files[README] = "\n".join(l for l in lines if not l.startswith("| [0004]")) + "\n| [0004](0004-google-drive-for-backups-and-records.md) | x | accepted | approved 2026-12-16 |\n"
        self.assertFailsWith(files, "ADR-0004 が一覧の表にない")

    def test_readme_not_utf8(self):
        files = real_files()
        files[README] = b"\xff\xfe\x00"
        res = self.run_adr(files)
        self.assertEqual(res.status, Status.FAIL)


if __name__ == "__main__":
    unittest.main()
