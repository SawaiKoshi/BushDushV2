from __future__ import annotations

import unittest

from helpers import RepoTestCase, pr_event
from lib import Status
from checks import gate_change

DECLARED = "## 1. 目的と背景\n\n品質ゲートの変更: あり\n"


class ClassifyTests(unittest.TestCase):
    def test_classification(self):
        gate, docs, other = gate_change.classify([
            ".github/workflows/gate0.yml", "tools/gate0/lib.py", ".gitattributes", ".claude/settings.json",
            "docs/harness/gate0.md", "README.md", "Assets/a.cs", "tools/other.py", "sub/README.md",
        ])
        self.assertEqual(gate, [".github/workflows/gate0.yml", "tools/gate0/lib.py", ".gitattributes", ".claude/settings.json"])
        self.assertEqual(docs, ["docs/harness/gate0.md", "README.md"])
        self.assertEqual(other, ["Assets/a.cs", "tools/other.py", "sub/README.md"])

    def test_prefix_lookalikes_are_not_gate(self):
        self.assertFalse(gate_change.is_gate("tools/gate0x/a.py"))
        self.assertFalse(gate_change.is_gate(".githubx/a"))


class RunTests(RepoTestCase):
    def setUp(self):
        super().setUp()
        self.repo.write("README.md", "base\n")
        self.base = self.repo.commit("base")

    def ctx(self, head, body, mode="ci"):
        return self.repo.context(self.base, head, mode=mode, event=pr_event(body))

    def test_no_gate_change_passes(self):
        self.repo.write("Assets/a.cs", "x\n")
        head = self.repo.commit()
        self.assertEqual(gate_change.run(self.ctx(head, "")).status, Status.PASS)

    def test_gate_only_with_declaration_passes(self):
        self.repo.write("tools/gate0/x.py", "x\n")
        self.repo.write("docs/harness/gate0.md", "x\n")
        head = self.repo.commit()
        self.assertEqual(gate_change.run(self.ctx(head, DECLARED)).status, Status.PASS)

    def test_gate_without_declaration_fails(self):
        self.repo.write(".github/workflows/w.yml", "x\n")
        head = self.repo.commit()
        self.assertEqual(gate_change.run(self.ctx(head, "品質ゲートの変更: なし")).status, Status.FAIL)

    def test_mixed_gate_and_code_fails(self):
        self.repo.write("tools/gate0/x.py", "x\n")
        self.repo.write("Assets/a.cs", "x\n")
        head = self.repo.commit()
        r = gate_change.run(self.ctx(head, DECLARED))
        self.assertEqual(r.status, Status.FAIL)
        self.assertEqual([f.path for f in r.findings], ["Assets/a.cs"])

    def test_gate_file_deleted_counts(self):
        self.repo.write(".gitattributes", "* text=auto\n")
        base2 = self.repo.commit()
        self.repo.remove(".gitattributes")
        self.repo.write("Assets/a.cs", "x\n")
        head = self.repo.commit()
        r = gate_change.run(self.repo.context(base2, head, mode="ci", event=pr_event(DECLARED)))
        self.assertEqual(r.status, Status.FAIL)

    def test_rename_out_of_gate_counts(self):
        self.repo.write("tools/gate0/x.py", "print(1)\n" * 20)
        base2 = self.repo.commit()
        (self.repo.path / "Assets").mkdir()
        self.repo.git("mv", "tools/gate0/x.py", "Assets/x.py")
        head = self.repo.commit()
        r = gate_change.run(self.repo.context(base2, head, mode="ci", event=pr_event(DECLARED)))
        self.assertEqual(r.status, Status.FAIL)

    def test_ci_without_body_fails(self):
        self.repo.write("tools/gate0/x.py", "x\n")
        head = self.repo.commit()
        r = gate_change.run(self.repo.context(self.base, head, mode="ci", event=None))
        self.assertEqual(r.status, Status.FAIL)

    def test_declaration_must_be_own_line(self):
        self.repo.write("tools/gate0/x.py", "x\n")
        head = self.repo.commit()
        r = gate_change.run(self.ctx(head, "（例: 品質ゲートの変更: あり と書く）"))
        self.assertEqual(r.status, Status.FAIL)

    # ---- レビュー指摘への対応（4B-1-R1） ----
    def gate_head(self):
        self.repo.write("tools/gate0/x.py", "x\n")
        return self.repo.commit()

    def test_crlf_declaration_passes(self):
        body = "## 1. 目的と背景\r\n\r\n品質ゲートの変更: あり\r\n\r\n## 2. 変更内容\r\n"
        self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.PASS)

    def test_declaration_in_html_comment_fails(self):
        body = "<!--\n品質ゲートの変更: あり\n-->\n品質ゲートの変更: なし\n"
        self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.FAIL)

    def test_declaration_in_code_block_fails(self):
        body = "```\n品質ゲートの変更: あり\n```\n"
        self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.FAIL)

    def test_declaration_in_indented_code_block_fails(self):
        for body in ("    品質ゲートの変更: あり\n", "\t品質ゲートの変更: あり\n"):
            with self.subTest(body=body):
                self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.FAIL)

    def test_declaration_with_up_to_three_spaces_passes(self):
        self.assertEqual(gate_change.run(self.ctx(self.gate_head(), "   品質ゲートの変更: あり\n")).status, Status.PASS)

    def test_declaration_as_code_inside_list_item_fails(self):
        # 「-」の後に空白 5 文字以上はリストの中のコードブロック（4B-1-R3 Codex #4）
        self.assertEqual(gate_change.run(self.ctx(self.gate_head(), "-     品質ゲートの変更: あり\n")).status, Status.FAIL)

    def test_declaration_inside_indented_fence_in_list_fails(self):
        # リストの中の、字下げしたフェンスの中の宣言（4B-1-R4 Codex #4）
        body = "- item\n\n    ```\n  品質ゲートの変更: あり\n    ```\n"
        self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.FAIL)

    def test_declaration_in_fence_opened_on_list_marker_line_fails(self):
        # 4B-1-R5 Codex #1: 「- ```」のように、リストの記号と同じ行で開くフェンス
        for body in ("- ```\n  品質ゲートの変更: あり\n  ```\n", "1. ~~~\n   品質ゲートの変更: あり\n   ~~~\n",
                     "> ```\n> 品質ゲートの変更: あり\n> ```\n"):
            with self.subTest(body=body):
                self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.FAIL)

    def test_far_indented_fence_line_does_not_close(self):
        # 4B-1-R5 Claude #1: 開いたフェンスより 4 文字以上深い ``` は閉じない（コードの中身）
        body = "- item\n\n    ```\n            ```\n  品質ゲートの変更: あり\n    ```\n"
        self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.FAIL)

    def test_list_marker_fence_inside_code_does_not_close(self):
        # 最終確認 Claude #1: コードの中身の「- ```」でフェンスを閉じない
        body = "- ```\n  - ```\n  品質ゲートの変更: あり\n  ```\n"
        self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.FAIL)

    def test_list_fence_inside_outer_code_block_fails_closed(self):
        # 最終確認 Claude #4 の例。最終確認 3 回目の後は、コードブロックの中の入れ子のフェンスも数え、不合格の方向に倒す
        body = "```\n- ```\n```\n品質ゲートの変更: あり\n"
        self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.FAIL)

    def test_final3_hidden_declarations_fail(self):
        # 最終確認 3 回目 Claude #1〜#3
        for body in ("``` a`\n```\n品質ゲートの変更: あり\n```\n",      # #1 情報文字列に ` がある行はフェンスでない
                     "- a\n  ```\n```\n品質ゲートの変更: あり\n```\n",   # #2 字下げしたフェンス
                     '[x]: /u "\n品質ゲートの変更: あり\n"\n',          # #3 参照の定義の複数行のタイトル
                     '- [x]: /u "\n  品質ゲートの変更: あり\n  "\n'):
            with self.subTest(body=body):
                self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.FAIL)

    def test_tilde_fence_with_backtick_info_still_opens(self):
        body = "~~~ a`\n品質ゲートの変更: あり\n~~~\n"
        self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.FAIL)

    def test_declaration_after_any_nested_fence_fails(self):
        # 最終確認 2 Claude A/B と、タブ区切りのリスト: 入れ子のフェンスより後の宣言は数えない（不合格の方向）
        for body in ("- ~~~\n  ```\n  ```\n  品質ゲートの変更: あり\n  ~~~\n",
                     "- ```\n  > ```\n  品質ゲートの変更: あり\n  ```\n",
                     "-\t```\n  品質ゲートの変更: あり\n  ```\n",
                     "- ```\n  ```\n品質ゲートの変更: あり\n"):
            with self.subTest(body=body):
                self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.FAIL)

    def test_declaration_before_nested_fence_passes(self):
        body = "品質ゲートの変更: あり\n\n- ```\n  code\n  ```\n"
        self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.PASS)

    def test_declaration_after_closed_fence_fails_closed(self):
        # 最終確認 4 回目の後: 宣言は、隠す仕組みの目印より前にあるときだけ数える（閉じたフェンスの後でも数えない）
        body = "```\nコード\n```\n品質ゲートの変更: あり\n"
        self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.FAIL)

    def test_final4_hidden_declarations_fail(self):
        # 最終確認 4 回目 Claude #1〜#3 と、HTML ブロック
        for body in ("`<!--`\n```\n-->\n品質ゲートの変更: あり\n```\n",     # #1 コードスパンの <!--
                     "<!-->\n```\n-->\n品質ゲートの変更: あり\n```\n",      # #1 HTML ブロック
                     "```\n``` `\n品質ゲートの変更: あり\n```\n",           # #2 閉じないフェンス
                     '[a\\]b]: /u "\n品質ゲートの変更: あり\n"\n',          # #3 エスケープした ]
                     '[\nx]: /u "\n品質ゲートの変更: あり\n"\n',            # #3 複数行のラベル
                     "<textarea>\n品質ゲートの変更: あり\n</textarea>\n",
                     "<PRE>\n品質ゲートの変更: あり\n</PRE>\n",
                     "<script>\n品質ゲートの変更: あり\n</script>\n",
                     "<style>\n品質ゲートの変更: あり\n</style>\n",
                     "<!-- ``` -->\n品質ゲートの変更: あり\n"):              # コメントの中の目印も数える
            with self.subTest(body=body):
                self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.FAIL)

    def test_final5_hidden_declarations_fail(self):
        # 最終確認 5 回目 Claude #1〜#3: 前の行から続く要素の中、HTML ブロックの中の宣言
        for body in ("[\n品質ゲートの変更: あり\n]: /u\n",                  # #1 参照の定義のラベル
                     '[a](/u "\n品質ゲートの変更: あり\n")\n',             # #2 リンクのタイトル
                     "![\n品質ゲートの変更: あり\n](x.png)\n",             # #2 画像の代替文字列
                     'x <span title="\n品質ゲートの変更: あり\n">\n',      # #2 属性の値
                     "<?\n\n品質ゲートの変更: あり\n\n?>\n",               # #3 処理命令
                     "<!X\n\n品質ゲートの変更: あり\n\n>\n",
                     "<![CDATA[\n\n品質ゲートの変更: あり\n\n]]>\n",
                     '<div title="\n\n品質ゲートの変更: あり\n\n">\n',
                     "</x title=\"\n\n品質ゲートの変更: あり\n",
                     "<details>\n\n品質ゲートの変更: あり\n",              # タグはすべて目印（安全側）
                     "- [ ] 確認\n品質ゲートの変更: あり\n",                # 直前の行が空行でない
                     "x\n<!-- c -->\n品質ゲートの変更: あり\n",             # コメントの行の前が空行でない
                     "<!-- <b> -->\n品質ゲートの変更: あり\n",             # コメントの中のタグも目印
                     # 最終確認 6 回目 Claude #1: コメントの終わりの解釈のずれ
                     "<!-- a --><!-- b\n-->\n\n品質ゲートの変更: あり\n",
                     "x <!-- b\n-->\n\n品質ゲートの変更: あり\n",
                     "<!-- a\n--> x\n\n品質ゲートの変更: あり\n",
                     "`List<T>`\n\n品質ゲートの変更: あり\n"):             # コードの中の <英字 も目印（安全側）
            with self.subTest(body=body):
                self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.FAIL)

    def test_declaration_starting_new_block_passes(self):
        for body in ("品質ゲートの変更: あり\n\n```\ncode\n```\n[x]: /u\n<pre>\n",   # 目印が宣言より後
                     "- [ ] 確認\n\n<!-- 説明 -->\n品質ゲートの変更: あり\n",      # テンプレートの形
                     "a < b\n\n<!-- x -->\n<!-- y -->\n品質ゲートの変更: あり",
                     "x\r\n\r\n品質ゲートの変更: あり\r\n"):
            with self.subTest(body=body):
                self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.PASS)

    def test_bulleted_declaration_passes(self):
        self.assertEqual(gate_change.run(self.ctx(self.gate_head(), "- 品質ゲートの変更：あり\n")).status, Status.PASS)

    def test_long_whitespace_body_is_fast_and_fails(self):
        import time
        body = " " * 60000 + "x"
        start = time.monotonic()
        r = gate_change.run(self.ctx(self.gate_head(), body))
        self.assertLess(time.monotonic() - start, 2.0)
        self.assertEqual(r.status, Status.FAIL)

    def test_too_long_body_fails(self):
        body = "品質ゲートの変更: あり\n" + "x" * 70000
        self.assertEqual(gate_change.run(self.ctx(self.gate_head(), body)).status, Status.FAIL)

    def test_nested_gitattributes_is_gate(self):
        self.assertTrue(gate_change.is_gate("Assets/.gitattributes"))
        self.repo.write("Assets/.gitattributes", "*.png filter=lfs diff=lfs merge=lfs -text\n")
        self.repo.write("Assets/a.cs", "x\n")
        head = self.repo.commit()
        r = gate_change.run(self.ctx(head, ""))
        self.assertEqual(r.status, Status.FAIL)
        self.assertIn("Assets/a.cs", [f.path for f in r.findings])

    def test_main_advancing_does_not_count_as_pr_change(self):
        # PR の作成後に main で品質ゲートが変わっても、PR 自身の変更（README だけ）では不合格にしない
        self.repo.git("checkout", "-q", "-b", "pr")
        self.repo.write("README.md", "pr\n")
        head = self.repo.commit("pr")
        self.repo.git("checkout", "-q", "main")
        self.repo.write("tools/gate0/x.py", "changed on main\n")
        main_tip = self.repo.commit("main advances")
        ctx = self.repo.context(main_tip, head, mode="ci", event=pr_event(""))
        self.assertEqual(ctx.changed_files(), ["README.md"])
        self.assertEqual(gate_change.run(ctx).status, Status.PASS)

    def test_unrelated_histories_is_error(self):
        self.repo.git("checkout", "-q", "--orphan", "other")
        self.repo.write("tools/gate0/x.py", "x\n")
        head = self.repo.commit("orphan")
        from gate0 import run_one
        r = run_one("checks.gate_change", self.ctx(head, DECLARED))
        self.assertIn("merge-base", r.note + " ".join(f.message for f in r.findings))
        self.assertEqual(r.status, Status.ERROR)

    def test_no_base_is_skipped(self):
        self.assertEqual(gate_change.run(self.repo.context(None, self.base)).status, Status.SKIP)


if __name__ == "__main__":
    unittest.main()
