"""G0-7 pr_body のテスト。異常系はすべて run(ctx) を通して FAIL になることを確かめる。"""
from __future__ import annotations

import time
import unittest
from pathlib import Path

from helpers import TempRepo, pr_event
from lib import Context, Status
from checks import pr_body

REPO_ROOT = Path(__file__).resolve().parents[3]
TEMPLATE_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "pr_template.md"

# テンプレートの見出し（モジュールの定数とは別に、テスト側にも書いておく）
TITLES = [
    "目的と背景",
    "PR の URL・ブランチ・コミット範囲",
    "主な変更ファイル",
    "主要な差分",
    "機能と処理の流れ",
    "設計判断とその理由",
    "検討した代替案とトレードオフ",
    "関連する ADR・Issue・タスク契約",
    "テストと CI の結果",
    "独立レビューの結果",
    "既知の問題・制約・未検証の点",
    "オーナーが理解しておくべき技術",
]


def build(overrides: dict[int, str] | None = None, skip: set[int] | None = None,
          order: list[int] | None = None) -> str:
    """有効な PR 本文を作る。overrides は節の本文を置き換える。"""
    overrides = overrides or {}
    skip = skip or set()
    parts: dict[int, str] = {}
    for n in range(1, 13):
        if n in skip:
            continue
        if n == 3:
            body = "### 設計上の変更\n\n- a.py\n\n### 機械的・自動生成の変更\n\nなし\n"
        elif n == 8:
            body = "ADR: なし\n"
        else:
            body = "内容あり\n"
        body = overrides.get(n, body)
        parts[n] = f"## {n}. {TITLES[n - 1]}\n\n{body}\n"
    seq = order or sorted(parts)
    return "".join(parts[n] for n in seq if n in parts)


class PrBodyBase(unittest.TestCase):
    """head のツリー（ADR の存在確認用）は、クラスで 1 回だけ作る。テストは読み取りだけで、状態を変えない。"""

    @classmethod
    def setUpClass(cls):
        cls.repo = TempRepo()
        cls.addClassCleanup(cls.repo.cleanup)
        cls.repo.write("docs/adr/0005-sample-decision.md", "x")
        cls.repo.write("docs/adr/README.md", "x")
        cls.repo.write("docs/adr/template.md", "x")
        cls.sha = cls.repo.commit("base")

    def run_body(self, body, mode="local"):
        ctx = self.repo.context(None, self.sha, event=pr_event(body), mode=mode)
        return pr_body.run(ctx)

    def assertFailsWith(self, body, needle):
        res = self.run_body(body)
        self.assertEqual(res.status, Status.FAIL, res.note)
        self.assertTrue(all(f.path == "PR body" for f in res.findings))
        self.assertIn(needle, "\n".join(f.message for f in res.findings))
        return res

    def assertPasses(self, body):
        res = self.run_body(body)
        self.assertEqual(res.status, Status.PASS, [f.message for f in res.findings])


def numbered_headings(text: str) -> list[str]:
    return [l[3:].strip() for l in text.replace("\r\n", "\n").split("\n")
            if l.startswith("## ") and l[3:4].isdigit()]


class FixtureTemplateTests(PrBodyBase):
    """合成のテンプレート（fixtures/pr_template.md）を使う。リポジトリの実物には依存しない。"""

    def fixture_text(self) -> str:
        return TEMPLATE_FIXTURE.read_bytes().decode("utf-8").replace("\r\n", "\n")

    def test_constants_match_fixture_template(self):
        self.assertEqual(numbered_headings(self.fixture_text()),
                         [f"{n}. {t}" for n, t in enumerate(TITLES, start=1)])
        self.assertEqual(list(pr_body.SECTIONS), TITLES)

    def test_unfilled_template_fails(self):
        res = self.run_body(self.fixture_text())
        self.assertEqual(res.status, Status.FAIL)
        self.assertIn("本文がない", "\n".join(f.message for f in res.findings))

    def test_filled_template_passes(self):
        # テンプレートの各見出しの直後に本文を足し（## 3. には小見出しの下に足す）、合格することを確かめる
        lines = []
        for line in self.fixture_text().split("\n"):
            lines.append(line)
            if line.startswith("## ") and line[3:4].isdigit() and not line.startswith("## 3."):
                lines.append("\n内容あり")
            if line.startswith("### "):
                lines.append("\nなし")
        body = "\n".join(lines).replace("## 8. 関連する ADR・Issue・タスク契約\n\n内容あり",
                                        "## 8. 関連する ADR・Issue・タスク契約\n\nなし")
        self.assertPasses(body)


class SyncWithRepoTests(unittest.TestCase):
    """実際のリポジトリとの同期（補助）。Git の作業ツリーで、テンプレートがあるときだけ。"""

    def setUp(self):
        if not (REPO_ROOT / ".git").exists():
            self.skipTest("REPO_ROOT が Git の作業ツリーではない（CI の git archive の展開先など）")
        if not (REPO_ROOT / ".github" / "pull_request_template.md").is_file():
            self.skipTest("REPO_ROOT に .github/pull_request_template.md がない")

    def real_text(self) -> str:
        return (REPO_ROOT / ".github" / "pull_request_template.md").read_bytes().decode("utf-8").replace("\r\n", "\n")

    def test_constants_match_real_template(self):
        self.assertEqual(numbered_headings(self.real_text()),
                         [f"{n}. {t}" for n, t in enumerate(TITLES, start=1)])
        self.assertEqual(list(pr_body.SECTIONS), TITLES)

    def test_real_template_has_same_headings_as_fixture(self):
        fixture = TEMPLATE_FIXTURE.read_bytes().decode("utf-8").replace("\r\n", "\n")
        self.assertEqual(numbered_headings(self.real_text()), numbered_headings(fixture))

    def test_real_template_declaration_is_counted_by_g0_10(self):
        # G0-10 の宣言の規則（目印より前、新しい段落）を、実際のテンプレートが満たすこと
        from checks import gate_change
        text = self.real_text()
        self.assertIn("品質ゲートの変更: なし", text)
        self.assertFalse(gate_change.has_declaration(text))
        self.assertTrue(gate_change.has_declaration(text.replace("品質ゲートの変更: なし", "品質ゲートの変更: あり")))

    def test_unfilled_real_template_fails(self):
        res = pr_body.run(Context(repo=REPO_ROOT, head="HEAD", event=pr_event(self.real_text())))
        self.assertEqual(res.status, Status.FAIL)


class NormalTests(PrBodyBase):
    def test_valid_body(self):
        self.assertPasses(build())

    def test_crlf(self):
        self.assertPasses(build().replace("\n", "\r\n"))

    def test_adr_references_exist(self):
        self.assertPasses(build({8: "ADR-0005（`docs/adr/0005-sample-decision.md`）, #12\n"}))

    def test_adr_id_only(self):
        self.assertPasses(build({8: "ADR-0005\n"}))

    def test_content_in_comment_plus_text(self):
        self.assertPasses(build({1: "<!-- 注記 -->\n実際の本文\n"}))

    def test_code_block_counts_as_content(self):
        self.assertPasses(build({4: "```\ndiff\n```\n"}))

    def test_heading_text_inside_code_block_is_not_heading_but_real_ones_exist(self):
        self.assertPasses(build({5: "```\n## 99. 偽\n```\n"}))

    def test_body_exactly_at_limit(self):
        base = build()
        pad = pr_body.MAX_BODY_CHARS - len(base)
        self.assertGreater(pad, 0)
        self.assertPasses(build({11: "あ" * (pad + len("内容あり\n"))}))
        self.assertEqual(len(build({11: "あ" * (pad + len("内容あり\n"))})), pr_body.MAX_BODY_CHARS)

    def test_extra_h2_after_sections_is_allowed(self):
        self.assertPasses(build() + "\n## 確認事項\n\n- [x] a\n")

    def test_section_ends_at_other_h2(self):
        # ## 12. の本文が空で、その後の ## 確認事項 の本文を数えてはいけない
        body = build({12: ""}) + "## 確認事項\n\n- [x] a\n"
        self.assertFailsWith(body, "## 12.")


class MissingAndOrderTests(PrBodyBase):
    def test_none_body_is_skipped(self):
        ctx = self.repo.context(None, self.sha, event=None)
        res = pr_body.run(ctx)
        self.assertEqual(res.status, Status.SKIP)

    def test_event_without_pull_request_is_skipped(self):
        ctx = self.repo.context(None, self.sha, event={"action": "push"})
        self.assertEqual(pr_body.run(ctx).status, Status.SKIP)

    def test_null_body_fails(self):
        res = self.run_body(None)  # pr_event(None) は本文が null の PR
        self.assertEqual(res.status, Status.FAIL)

    def test_empty_body_fails(self):
        self.assertFailsWith("", "## 1.")

    def test_garbage_body_fails(self):
        self.assertFailsWith("hello\n\x00\x01 ??", "## 1.")

    def test_missing_section_each(self):
        for n in range(1, 13):
            with self.subTest(n=n):
                self.assertFailsWith(build(skip={n}), f"## {n}. {TITLES[n - 1]}")

    def test_wrong_heading_text(self):
        body = build().replace("## 4. 主要な差分", "## 4. 違う文言", 1)
        self.assertFailsWith(body, "文言")

    def test_wrong_order(self):
        order = list(range(1, 13))
        order[3], order[4] = order[4], order[3]
        self.assertFailsWith(build(order=order), "位置")

    def test_duplicate_heading(self):
        self.assertFailsWith(build() + "\n## 2. PR の URL・ブランチ・コミット範囲\n\nx\n", "2 個ある")

    def test_extra_number(self):
        self.assertFailsWith(build() + "\n## 13. 余分\n\nx\n", "## 13.")

    def test_h3_instead_of_h2(self):
        body = build().replace("## 6. ", "### 6. ", 1)
        self.assertFailsWith(body, "## 6.")

    def test_heading_only_in_code_block(self):
        body = build({}, skip={7}) + "```\n## 7. 検討した代替案とトレードオフ\n```\n"
        self.assertFailsWith(body, "## 7.")

    def test_heading_only_in_html_comment(self):
        body = build({}, skip={7}) + "<!--\n## 7. 検討した代替案とトレードオフ\n-->\n"
        self.assertFailsWith(body, "## 7.")

    def test_unterminated_comment_hides_the_rest(self):
        body = build({}, skip={12}) + "<!-- 閉じていない\n## 12. オーナーが理解しておくべき技術\n本文\n"
        self.assertFailsWith(body, "## 12.")

    def test_message_does_not_quote_body(self):
        body = build().replace("## 4. 主要な差分", "## 4. SECRETMARKER", 1)
        res = self.assertFailsWith(body, "文言")
        self.assertNotIn("SECRETMARKER", "\n".join(f.message for f in res.findings))


class EmptySectionTests(PrBodyBase):
    def test_comment_only(self):
        self.assertFailsWith(build({5: "<!-- 説明 -->\n"}), "## 5.")

    def test_multiline_comment_only(self):
        self.assertFailsWith(build({5: "<!--\n説明\n説明\n-->\n"}), "## 5.")

    def test_whitespace_only(self):
        self.assertFailsWith(build({5: "   \n\t\n\n"}), "## 5.")

    def test_subheading_only(self):
        self.assertFailsWith(build({5: "### 小見出し\n"}), "## 5.")

    def test_empty_last_section(self):
        self.assertFailsWith(build({12: ""}), "## 12.")

    def test_section_3_with_only_subheadings(self):
        self.assertFailsWith(build({3: "### 設計上の変更\n\n### 機械的・自動生成の変更\n"}), "## 3.")

    def test_each_section_empty(self):
        for n in (1, 2, 4, 5, 6, 7, 9, 10, 11, 12):
            with self.subTest(n=n):
                self.assertFailsWith(build({n: "<!-- c -->\n"}), f"## {n}.")


class Section3Tests(PrBodyBase):
    def test_missing_design_subheading(self):
        self.assertFailsWith(build({3: "### 機械的・自動生成の変更\n\nなし\n"}), "### 設計上の変更")

    def test_missing_mechanical_subheading(self):
        self.assertFailsWith(build({3: "### 設計上の変更\n\nなし\n"}), "### 機械的・自動生成の変更")

    def test_wrong_subheading_order(self):
        self.assertFailsWith(build({3: "### 機械的・自動生成の変更\n\nなし\n\n### 設計上の変更\n\nなし\n"}), "位置")

    def test_no_subheadings(self):
        self.assertFailsWith(build({3: "- a.py\n"}), "### 設計上の変更")


class AdrReferenceTests(PrBodyBase):
    def test_missing_adr_id(self):
        self.assertFailsWith(build({8: "ADR-0099\n"}), "ADR-0099")

    def test_missing_adr_path(self):
        self.assertFailsWith(build({8: "`docs/adr/0099-nothing.md`\n"}), "docs/adr/0099-nothing.md")

    def test_one_valid_one_invalid(self):
        self.assertFailsWith(build({8: "ADR-0005 と ADR-0042\n"}), "ADR-0042")

    def test_readme_and_template_are_not_adrs(self):
        self.assertFailsWith(build({8: "docs/adr/0000-template.md\n"}), "0000")

    def test_no_reference_and_no_none(self):
        self.assertFailsWith(build({8: "Issue #12 だけ\n"}), "なし")

    def test_reference_in_other_section_does_not_count(self):
        self.assertFailsWith(build({8: "関連はない\n", 6: "ADR-0005 を参照\n"}), "なし")

    def test_reference_in_comment_does_not_count(self):
        self.assertFailsWith(build({8: "<!-- ADR-0005 -->\n本文\n"}), "なし")

    def test_five_digit_id_is_not_a_reference_to_existing(self):
        # ADR-00055 は ADR-0005 の参照として数えない（番号の一部だけを切り出さない）
        self.assertFailsWith(build({8: "ADR-00055\n"}), "なし")


class CleanLinesTests(unittest.TestCase):
    def test_backtick_in_info_string_does_not_open_fence(self):
        # 最終確認 3 回目 Claude #1: 「``` a`」は段落。次の ``` がフェンスを開く
        lines = pr_body._clean_lines("``` a`\n```\n## 1. x\n```\n")
        self.assertEqual([f for _, f in lines], [False, True, True, True, False])

    def test_closing_fence_allows_only_spaces_after(self):
        # 最終確認 4 回目 Claude #2: 「``` `」や「~~~ ~」は閉じるフェンスではない
        for body in ("```\n``` `\n## 1. x\n```\n", "~~~\n~~~ ~\n## 1. x\n~~~\n"):
            with self.subTest(body=body):
                lines = pr_body._clean_lines(body)
                self.assertEqual([f for _, f in lines], [True, True, True, True, False])
        lines = pr_body._clean_lines("```\nx\n```  \t\n## 1. x\n")
        self.assertEqual([f for _, f in lines], [True, True, True, False, False])

    def test_tilde_fence_may_have_backtick_in_info_string(self):
        lines = pr_body._clean_lines("~~~ a`\n## 1. x\n~~~\n")
        self.assertEqual([f for _, f in lines], [True, True, True, False])


class LimitTests(PrBodyBase):
    def test_too_long(self):
        self.assertFailsWith(build({11: "a" * (pr_body.MAX_BODY_CHARS + 1)}), "長すぎる")

    def test_too_long_even_if_otherwise_invalid(self):
        res = self.run_body("x" * (pr_body.MAX_BODY_CHARS + 1))
        self.assertEqual(res.status, Status.FAIL)

    def test_pathological_inputs_finish_quickly(self):
        n = pr_body.MAX_BODY_CHARS
        samples = [
            "a-" * (n // 2),
            "<!--" * (n // 4),
            "docs/adr/0001-" + "a" * (n - 20),
            ("docs/adr/0001-" + "a" * 5) * (n // 20),
            "ADR-0001" * (n // 8),
            "## 1." * (n // 5),
            "`" * n,
            "\n" * n,
            "## 8. " + "ADR-" * (n // 4),
        ]
        for s in samples:
            with self.subTest(sample=s[:20]):
                start = time.monotonic()
                res = self.run_body(s)
                self.assertLess(time.monotonic() - start, 5.0)
                self.assertEqual(res.status, Status.FAIL)


if __name__ == "__main__":
    unittest.main()
