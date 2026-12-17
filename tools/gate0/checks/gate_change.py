"""G0-10: 評価基準と CI 設定の変更を、ほかの変更から分ける。

品質ゲート（検査のプログラム、テストの入力、CI の設定、閾値、保護の設定）を変える PR は、
- 文書（docs/ の下と、ルートの .md）以外の変更と混ぜない。
- PR 本文に「品質ゲートの変更: あり」と書く（オーナーの承認と独立レビューが必要なことを明示する）。

これは、通常の実装の PR の中で、検査を弱めて合格させることを防ぐための仕組みです。
ただし、この検査は PR の側の CI の設定から呼ばれるので、CI の設定そのものを書き換えられると
回避できる。その限界と対策は docs/harness/gate0.md の「評価基準の改変への対策」にある。
"""
from __future__ import annotations

import re

from lib import CheckResult, Context, Finding
from checks.pr_body import _clean_lines

ID = "G0-10"
TITLE = "品質ゲートの変更の分離"

GATE_PREFIXES = (".github/", "tools/gate0/")
GATE_FILES = {
    ".gitleaks.toml", ".gitleaksignore", ".lfsconfig", ".claude/settings.json",
    "CODEOWNERS", "docs/CODEOWNERS",
}
# どの階層にあっても品質ゲートとして扱うファイル名（下位フォルダの .gitattributes も LFS の判定を変える）
GATE_NAMES = {".gitattributes"}
# 1 行全体が宣言であること。行頭の箇条書きの記号は 1 つまで（正規表現が二乗の時間にならない形）
# 字下げは 3 文字まで（4 文字以上やタブは Markdown のコードブロックになり、宣言として表示されない）
# 箇条書きの記号の後の空白は 1〜4 文字（5 文字以上はリストの中のコードブロックになる）
DECLARATION = re.compile(r"[ ]{0,3}(?:[-*][ ]{1,4})?品質ゲートの変更[ \t]*[:：][ \t]*あり[ \t]*")
# 宣言を表示されない場所に隠せる仕組みの目印: フェンス、参照の定義、HTML（コメント <!-- 以外のタグ・<? ・<! の始まり）
HIDING_MARKERS = re.compile(r"```|~~~|\]:|<(?:[A-Za-z/?]|!(?!--))")
# _clean_lines とブラウザでコメントの終わりがずれうる行（-->の後ろに文字がある、行の途中から <!-- が始まる）も目印にする
COMMENT_MISMATCH = re.compile(r"-->[ \t]*\S|^(?![ ]{0,3}<!--).*<!--")
# 行全体が 1 つの HTML コメント（宣言の直前に何行でも置いてよい）
COMMENT_LINE = re.compile(r"[ ]{0,3}<!--(?:(?!-->).)*-->[ \t]*")
MAX_BODY = 65536  # GitHub の PR 本文の上限（文字）


def is_gate(path: str) -> bool:
    return path in GATE_FILES or path.startswith(GATE_PREFIXES) or path.rsplit("/", 1)[-1] in GATE_NAMES


def has_declaration(body: str) -> bool:
    """表示される行（HTML コメントとコードブロックの外）に宣言があるか。改行コードは CRLF も LF も同じに扱う。

    Markdown の解釈を正確にまねるのは難しく、まねると宣言を表示されない場所に隠す余地が残る（独立レビューで
    何度も見つかった）。そのため、次の 2 つを満たす宣言だけを数え、それ以外は不合格の方向に倒す。
    1. 隠す仕組みの目印（HIDING_MARKERS: ``` 、~~~ 、]: 、コメント以外の HTML。COMMENT_MISMATCH: コメントの
       終わりの解釈がずれうる行）を含む最初の行より前にある。コメントやコードの中の行も目印として数える。
       コードの中の List<T> のように、< の後に英字が続く書き方も目印になる（安全側の誤検出）。
    2. 新しい段落として始まる: 直前の行が空行か本文の先頭。間に、行全体が 1 つの HTML コメントの行を何行でも挟んでよい。
       これで、前の行から続くリンクのタイトル・画像の代替文字列・参照の定義のラベルの中に宣言を置けない。
    HTML コメントの中の宣言を数えないために、_clean_lines の結果も使う。
    隠す余地を減らすための規則で、完全ではない。宣言は人のレビューでも確かめる。
    PR テンプレートでは、宣言は最後の「確認事項」にあり、空行とコメントの行の後にあって、その前に目印はない。
    """
    raw = body.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    block_start = True  # 次の行が新しい段落として始まれるか
    for raw_line, (line, in_fence) in zip(raw, _clean_lines(body)):
        if HIDING_MARKERS.search(raw_line) or COMMENT_MISMATCH.search(raw_line):
            return False
        if block_start and not in_fence and DECLARATION.fullmatch(line):
            return True
        if raw_line.strip(" \t") == "":
            block_start = True
        elif not (block_start and COMMENT_LINE.fullmatch(raw_line)):
            block_start = False
    return False


def is_doc(path: str) -> bool:
    return path.startswith("docs/") or ("/" not in path and path.lower().endswith(".md"))


def classify(paths: list[str]) -> tuple[list[str], list[str], list[str]]:
    gate = [p for p in paths if is_gate(p)]
    docs = [p for p in paths if not is_gate(p) and is_doc(p)]
    other = [p for p in paths if not is_gate(p) and not is_doc(p)]
    return gate, docs, other


def run(ctx: Context) -> CheckResult:
    if not ctx.base:
        return CheckResult.skipped("base がない")
    gate, docs, other = classify(ctx.changed_files())
    if not gate:
        return CheckResult.passed("品質ゲートの変更はない")
    findings: list[Finding] = []
    for path in other:
        findings.append(Finding(path, "品質ゲートの変更と同じ PR に、文書以外の変更が含まれている（別の PR に分ける）"))
    body = ctx.pr_body()
    note = f"品質ゲートの変更 {len(gate)} 件（オーナーの承認と独立レビューが必要）"
    if body is None:
        if ctx.mode == "ci":
            findings.append(Finding("PR body", "PR 本文を読めないので、品質ゲートの変更の宣言を確かめられない"))
        else:
            note += "。PR 本文がないので宣言は確かめていない"
    elif len(body) > MAX_BODY:
        findings.append(Finding("PR body", f"PR 本文が長すぎる（{MAX_BODY} 文字まで）"))
    elif not has_declaration(body):
        findings.append(Finding("PR body", "品質ゲートを変えているが、PR 本文に数えられる「品質ゲートの変更: あり」の行がない"
                                           "（空行の直後に書く。コードブロック・HTML・<英字 などより前、たとえば本文の先頭に書く）"))
    return CheckResult.from_findings(findings, note)
