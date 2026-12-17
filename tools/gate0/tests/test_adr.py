"""G0-6 adr のテスト。異常系はすべて run(ctx) を通して FAIL になることを確かめる。

正常系の元データは、tools/gate0/tests/fixtures/adr/ の合成の ADR（架空の内容）。
  0001 accepted / normal、0002 superseded / retroactive（0003 に置き換えられた）、
  0003 accepted / retroactive（0002 を置き換えた）、0004 proposed / normal。
ベースのコミットはクラスで 1 回だけ作る。各テストは、ベースから分岐して変更だけをコミットする
（テストの間で状態を共有しない）。

リポジトリの実物との同期のテスト（SyncWithRepoTests）は、REPO_ROOT が Git の作業ツリーで
docs/adr/ があるときだけ実行する。異常系の検出はこれに頼らない。
"""
from __future__ import annotations

import subprocess
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from helpers import NOREPLY, TempRepo
from lib import Context, Status
from checks import adr

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "adr"
README = "docs/adr/README.md"
TEMPLATE = "docs/adr/template.md"

_FIXTURES: dict[str, str] | None = None


def fixture_files() -> dict[str, str]:
    """fixtures/adr/ の .md を docs/adr/ の下のパスで返す（毎回新しい辞書）。"""
    global _FIXTURES
    if _FIXTURES is None:
        _FIXTURES = {
            f"docs/adr/{p.name}": p.read_bytes().decode("utf-8").replace("\r\n", "\n")
            for p in sorted(FIXTURE_DIR.glob("*.md"))
        }
    return dict(_FIXTURES)


def commit_files(repo: TempRepo, files: dict, parent: str | None = None,
                 parent_files: dict | None = None) -> str:
    """git fast-import で、作業ツリーを使わずにコミットを 1 つ作り、その SHA を返す（スレッドから呼んでよい）。

    parent を渡すと、そのコミットからの差分（parent_files との違い）だけを書く。
    """
    parent_files = parent_files or {}
    ref = "refs/tests/" + uuid.uuid4().hex
    marks = repo.path / ".git" / ("marks-" + uuid.uuid4().hex)
    msg = b"test"
    out = [("commit %s\nmark :1\ncommitter Example User <%s> 1767225600 +0000\n" % (ref, NOREPLY)).encode(),
           b"data %d\n" % len(msg), msg, b"\n"]
    if parent:
        out.append(("from %s\n" % parent).encode())
    for path in sorted(parent_files):
        if path not in files:
            out.append(("D %s\n" % path).encode("utf-8"))
    for path in sorted(files):
        if parent_files.get(path) == files[path]:
            continue
        data = files[path].encode("utf-8") if isinstance(files[path], str) else files[path]
        out += [("M 100644 inline %s\ndata %d\n" % (path, len(data))).encode("utf-8"), data, b"\n"]
    subprocess.run(["git", "-C", str(repo.path), "fast-import", "--quiet", "--export-marks=" + str(marks)],
                   input=b"".join(out), check=True, capture_output=True)
    sha = marks.read_text().split()[1]
    marks.unlink()
    return sha


def path_of(files: dict, number: str) -> str:
    return next(p for p in files if p.startswith(f"docs/adr/{number}-"))


def edit(files: dict, path: str, old: str, new: str) -> None:
    assert old in files[path], f"テストの前提が崩れた: {path} に {old!r} がない"
    files[path] = files[path].replace(old, new, 1)


class AdrTestBase(unittest.TestCase):
    repo: TempRepo
    base_sha: str

    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = TempRepo()
        cls.addClassCleanup(cls.repo.cleanup)
        for p, c in fixture_files().items():
            cls.repo.write(p, c)
        cls.base_sha = cls.repo.commit("base")

    def run_adr(self, files: dict):
        """files（パス → 内容。ベースにあって files にないものは削除）の状態をコミットして検査する。"""
        sha = commit_files(self.repo, files, self.base_sha, fixture_files())
        return adr.run(self.repo.context(None, sha))

    def assertPasses(self, files):
        res = self.run_adr(files)
        self.assertEqual(res.status, Status.PASS, [f.message for f in res.findings])
        return res

    def assertFailsWith(self, files, needle: str):
        res = self.run_adr(files)
        self.assertEqual(res.status, Status.FAIL, res.note)
        messages = "\n".join(f.message for f in res.findings)
        self.assertIn(needle, messages)
        return res

    def mutate(self, number, old, new, needle):
        files = fixture_files()
        edit(files, path_of(files, number), old, new)
        return self.assertFailsWith(files, needle)

    def check_cases(self, cases):
        """cases: [(ラベル, files, needle)]。各ケースを run(ctx) に通し（並列）、subTest で FAIL と needle を確かめる。"""
        with ThreadPoolExecutor(max_workers=8) as ex:
            results = list(ex.map(lambda c: self.run_adr(c[1]), cases))
        for (label, _, needle), res in zip(cases, results):
            with self.subTest(case=label):
                self.assertEqual(res.status, Status.FAIL, res.note)
                self.assertIn(needle, "\n".join(f.message for f in res.findings))

    def check_mutations(self, cases):
        """cases: [(ADR の番号, 置換前, 置換後, needle)]。"""
        built = []
        for number, old, new, needle in cases:
            files = fixture_files()
            edit(files, path_of(files, number), old, new)
            built.append((new, files, needle))
        self.check_cases(built)


class SyncWithRepoTests(unittest.TestCase):
    """実際のリポジトリとの同期（補助）。Git の作業ツリーで、docs/adr/ があるときだけ。"""

    def setUp(self):
        if not (REPO_ROOT / ".git").exists():
            self.skipTest("REPO_ROOT が Git の作業ツリーではない（CI の git archive の展開先など）")
        if not (REPO_ROOT / "docs" / "adr").is_dir():
            self.skipTest("REPO_ROOT に docs/adr/ がない")

    def test_real_head_passes(self):
        res = adr.run(Context(repo=REPO_ROOT, head="HEAD"))
        self.assertEqual(res.status, Status.PASS, [f.message for f in res.findings])

    def test_real_template_has_same_front_matter_as_fixture(self):
        real = (REPO_ROOT / "docs" / "adr" / "template.md").read_bytes().decode("utf-8").replace("\r\n", "\n")
        real_data, _ = adr.parse_front_matter(real)
        fix_data, _ = adr.parse_front_matter(fixture_files()[TEMPLATE])
        self.assertEqual(real_data, fix_data)


class NormalTests(AdrTestBase):
    def test_fixture_passes(self):
        res = self.assertPasses(fixture_files())
        self.assertEqual(res.note, "ADR 4 件を検査")

    def test_crlf_passes(self):
        files = {p: c.replace("\n", "\r\n").encode("utf-8") for p, c in fixture_files().items()}
        self.assertPasses(files)

    def test_related_with_quoted_issue_and_pr(self):
        files = fixture_files()
        edit(files, path_of(files, "0001"), "related: [ADR-0003]", 'related: [ADR-0003, "#12", "PR #34"]  # 注記')
        self.assertPasses(files)

    def test_related_empty_list(self):
        files = fixture_files()
        edit(files, path_of(files, "0001"), "related: [ADR-0003]", "related: []")
        self.assertPasses(files)

    def test_document_reviewed(self):
        files = fixture_files()
        edit(files, path_of(files, "0001"), "  document: pending", "  document: reviewed 2026-12-17")
        self.assertPasses(files)

    def test_rejected_adr(self):
        files = fixture_files()
        p = path_of(files, "0004")
        edit(files, p, "status: proposed", "status: rejected")
        edit(files, p, "date_decided: null", "date_decided: 2026-02-06")
        edit(files, p, "  decision: pending", "  decision: rejected 2026-02-06")
        edit(files, README, "| proposed | pending |", "| rejected | rejected 2026-02-06 |")
        self.assertPasses(files)

    def test_normal_adr_does_not_need_retro_subsections(self):
        # 0001 と 0004 は normal。「当時の根拠」「事後の知見」がなくても合格する
        files = fixture_files()
        self.assertNotIn("### 当時の根拠", files[path_of(files, "0001")])
        self.assertPasses(files)


class FileNameTests(AdrTestBase):
    def test_bad_filenames(self):
        src = fixture_files()[path_of(fixture_files(), "0001")]
        built = []
        for name in ("0010-Bad-Name.md", "0010.md", "10-short.md", "0010-a_b.md"):
            files = fixture_files()
            files[f"docs/adr/{name}"] = src
            built.append((name, files, "ファイル名"))
        self.check_cases(built)

    def test_duplicate_number(self):
        files = fixture_files()
        files["docs/adr/0001-another.md"] = files[path_of(files, "0001")]
        self.assertFailsWith(files, "重複")

    def test_subfolder_not_allowed(self):
        files = fixture_files()
        files["docs/adr/sub/0010-x.md"] = files[path_of(files, "0001")]
        self.assertFailsWith(files, "フォルダ")

    def test_no_adr(self):
        base = fixture_files()
        res = self.run_adr({README: base[README], TEMPLATE: base[TEMPLATE]})
        self.assertEqual(res.status, Status.FAIL)

    def test_empty_tree(self):
        res = self.run_adr({"other.txt": "x"})
        self.assertEqual(res.status, Status.FAIL)


class YamlTests(AdrTestBase):
    def test_missing_and_extra_keys(self):
        cases = [
            ("0001", "related: [ADR-0003]\n", "", "必須のキー"),
            ("0001", "  document: pending\n", "", "owner_approval"),
            ("0001", "related: [ADR-0003]\n", "related: [ADR-0003]\nfoo: bar\n", "余分なキー"),
            ("0001", "  document: pending\n", "  document: pending\n  other: x\n", "余分なキー"),
        ]
        self.check_mutations(cases)

    def test_field_values(self):
        cases = [
            ("0001", "id: ADR-0001", "id: ADR-0003", "id はファイル名"),
            ("0001", "status: accepted", "status: done", "status は"),
            ("0001", "date_decided: 2026-01-10", "date_decided: 2026/01/10", "date_decided"),
            ("0001", "date_decided: 2026-01-10", "date_decided: 2026-13-45", "date_decided"),
            ("0001", "date_decided: 2026-01-10", "date_decided: null", "date_decided"),
            ("0001", "record_type: normal", "record_type: later", "record_type"),
            ("0001", "  decision: approved 2026-01-10", "  decision: yes", "decision"),
            ("0001", "  document: pending", "  document: approved 2026-01-10", "document"),
        ]
        self.check_mutations(cases)

    def test_status_and_decision_consistency(self):
        cases = [
            ("0001", "  decision: approved 2026-01-10", "  decision: pending", "accepted"),
            ("0001", "  decision: approved 2026-01-10", "  decision: rejected 2026-01-10", "accepted"),
            ("0004", "  decision: pending", "  decision: approved 2026-01-10", "proposed"),
            ("0001", "status: accepted", "status: superseded", "superseded_by"),
            ("0002", "superseded_by: ADR-0003", "superseded_by: null", "superseded_by"),
        ]
        self.check_mutations(cases)

    def test_links_between_adrs(self):
        cases = [
            ("0001", "supersedes: null", "supersedes: ADR-0099", "ADR-0099"),
            ("0002", "superseded_by: ADR-0003", "superseded_by: ADR-0099", "ADR-0099"),
            ("0001", "supersedes: null", "supersedes: ADR-0001", "自分自身"),
            ("0001", "related: [ADR-0003]", "related: [ADR-0003, ADR-0099]", "ADR-0099"),
            ("0001", "related: [ADR-0003]", "related: [ADR-0003, hello]", "related の要素"),
            ("0001", "related: [ADR-0003]", "related: ADR-0003", "related"),
        ]
        self.check_mutations(cases)

    # ---- 対応していない書式は、黙って読み飛ばさず不合格にする ----
    def test_unsupported_formats(self):
        cases = [
            ("related: [ADR-0003]", "related:\n  - ADR-0003"),       # ブロックのリスト
            ("supersedes: null", "supersedes: {a: b}"),               # フローの辞書
            ("supersedes: null", "supersedes: &x ADR-0003"),          # アンカー
            ("  document: pending", "\tdocument: pending"),           # タブ
            ("  document: pending", "  document: pending\n    deeper: x"),  # 深い入れ子
            ("supersedes: null", "supersedes:"),                      # 空の値
            ("related: [ADR-0003]", "related: [ADR-0003"),            # 閉じていないリスト
            ("related: [ADR-0003]", "related: [ADR-0003, #12]"),      # ` #` はコメント
            ("related: [ADR-0003]", 'related: [ADR-0003, "#12]'),     # 閉じていない引用符
            ("related: [ADR-0003]", "related: [[ADR-0003]]"),         # 入れ子のリスト
            ("supersedes: null", "supersedes:null"),                  # コロンの後に空白がない
        ]
        self.check_mutations([("0001", old, new, "YAML を読めない") for old, new in cases])

    def test_duplicate_key(self):
        self.mutate("0001", "supersedes: null", "supersedes: null\nsupersedes: null", "重複")

    def test_broken_documents(self):
        base = fixture_files()
        p = path_of(base, "0001")
        cases = {
            "not_closed": base[p].replace("\n---\n", "\n", 1),
            "no_yaml": "# ADR-0001: 何か\n\n本文だけ\n",
            "empty": "",
        }
        built = []
        for name, text in cases.items():
            files = fixture_files()
            files[p] = text
            built.append((name, files, "YAML"))
        self.check_cases(built)

    def test_invalid_utf8(self):
        files = fixture_files()
        files[path_of(files, "0001")] = b"---\nid: \xff\xfe\n---\n"
        res = self.run_adr(files)
        self.assertEqual(res.status, Status.FAIL)
        self.assertIn("UTF-8", "\n".join(f.message for f in res.findings))


class ParserUnitTests(unittest.TestCase):
    def test_parse_template(self):
        data, _ = adr.parse_front_matter(fixture_files()[TEMPLATE])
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
    def test_missing_h2(self):
        self.mutate("0001", "## トレードオフ", "## 別の見出し", "## トレードオフ")

    def test_misordered_h2(self):
        files = fixture_files()
        p = path_of(files, "0004")
        files[p] = (files[p].replace("## 影響", "## @@A", 1)
                    .replace("## 再検討の条件", "## 影響", 1)
                    .replace("## @@A", "## 再検討の条件", 1))
        self.assertFailsWith(files, "順序")

    def test_duplicate_h2(self):
        self.mutate("0004", "## 影響", "## 影響\n\n仮\n\n## 影響", "個ある")

    def test_h2_only_inside_code_fence_does_not_count(self):
        self.mutate("0004", "## 未決事項", "```\n## 未決事項\n```", "## 未決事項")

    def test_missing_retro_subsection(self):
        self.mutate("0003", "### 事後の知見", "#### 事後の知見", "事後の知見")

    def test_retro_subsections_wrong_order(self):
        files = fixture_files()
        p = path_of(files, "0003")
        files[p] = (files[p].replace("### 当時の根拠", "### @@", 1)
                    .replace("### 事後の知見", "### 当時の根拠", 1)
                    .replace("### @@", "### 事後の知見", 1))
        self.assertFailsWith(files, "より前")

    def test_retro_subsection_outside_basis_section(self):
        files = fixture_files()
        p = path_of(files, "0003")
        files[p] = files[p].replace("### 事後の知見", "#### x", 1) + "\n### 事後の知見\n\nx\n"
        self.assertFailsWith(files, "事後の知見")

    def test_h1_problems(self):
        base = fixture_files()
        first_line = next(l for l in base[path_of(base, "0001")].split("\n") if l.startswith("# ADR-0001: "))
        cases = {
            "title_mismatch": (first_line, first_line + "（違い）", "title"),
            "number_mismatch": ("# ADR-0001: ", "# ADR-0003: ", "title"),
            "missing_h1": ("# ADR-0001: ", "ADR-0001: ", "見出し"),
        }
        self.check_mutations([("0001", old, new, needle) for old, new, needle in cases.values()])


class ReadmeTableTests(AdrTestBase):
    def mutate_readme(self, old, new, needle):
        files = fixture_files()
        edit(files, README, old, new)
        return self.assertFailsWith(files, needle)

    def test_row_missing(self):
        files = fixture_files()
        files[README] = "\n".join(l for l in files[README].split("\n") if not l.startswith("| [0004]"))
        self.assertFailsWith(files, "ADR-0004 が一覧の表にない")

    def test_row_without_adr_file(self):
        self.mutate_readme("| [0004]", "| [0010](0010-x.md) | x | proposed | pending |\n| [0004]", "ADR-0010")

    def test_row_duplicated(self):
        files = fixture_files()
        row = next(l for l in files[README].split("\n") if l.startswith("| [0004]"))
        edit(files, README, row, row + "\n" + row)
        self.assertFailsWith(files, "重複")

    def test_cell_mismatches(self):
        cases = [
            ("| accepted | approved 2026-01-10 |", "| proposed | approved 2026-01-10 |", "状態"),
            ("| proposed | pending |", "| proposed | approved 2026-01-10 |", "判断の承認"),
            ("記録の方法を決める |", "記録の方法を変える |", "タイトル"),
            ("(0004-pending-idea.md)", "(0004-other.md)", "リンク先"),
            ("| [0004](0004-pending-idea.md) |", "| 0004 |", "1 列目"),
            ("| accepted | approved 2026-01-10 |", "| accepted |", "列数"),
            ("| ADR | タイトル | 状態 | 判断の承認 |", "| ADR | 題 | 状態 | 判断の承認 |", "見出し"),
            ("## 一覧", "## 一覧表", "## 一覧"),
        ]
        built = []
        for old, new, needle in cases:
            files = fixture_files()
            edit(files, README, old, new)
            built.append((new, files, needle))
        self.check_cases(built)

    def test_readme_missing(self):
        files = fixture_files()
        del files[README]
        self.assertFailsWith(files, "README.md がない")

    def test_table_after_other_section_is_ignored(self):
        # 別の節の表に ADR の行を足しても、一覧の代わりにはならない
        files = fixture_files()
        row = next(l for l in files[README].split("\n") if l.startswith("| [0004]"))
        files[README] = "\n".join(l for l in files[README].split("\n") if l != row) + "\n" + row + "\n"
        self.assertFailsWith(files, "ADR-0004 が一覧の表にない")

    def test_readme_not_utf8(self):
        files = fixture_files()
        files[README] = b"\xff\xfe\x00"
        res = self.run_adr(files)
        self.assertEqual(res.status, Status.FAIL)


if __name__ == "__main__":
    unittest.main()
