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
# 入れ子のフェンスを探すときに行頭から除く文字（空白、タブ、引用記号、リスト記号、番号付きリストの数字と記号）
NESTED_PREFIX_CHARS = " \t>-*+.)0123456789"
# リンクの参照の定義の始まり（行頭の記号を除いた後）
REFERENCE_DEFINITION = re.compile(r"\[[^\]]*\]:")
MAX_BODY = 65536  # GitHub の PR 本文の上限（文字）


def is_gate(path: str) -> bool:
    return path in GATE_FILES or path.startswith(GATE_PREFIXES) or path.rsplit("/", 1)[-1] in GATE_NAMES


def has_declaration(body: str) -> bool:
    """表示される行（HTML コメントとコードブロックの外）に宣言があるか。改行コードは CRLF も LF も同じに扱う。

    コードブロックの判定は、1 列目から始まるフェンスについてだけ _clean_lines に任せる。
    次の行は、Markdown の入れ子の解釈が複雑で、宣言を表示されない場所に隠す余地がある。そのため、宣言より前に
    1 つでもあれば、宣言を数えない（不合格の方向に倒す）。
    - 1 列目以外から始まるフェンス（字下げした ```、「- ```」「> ```」「-<タブ>```」など）。コードブロックの中にあっても数える。
    - リンクの参照の定義（「[x]: /url "タイトル」。タイトルは複数の行にまたがれ、表示されない）。
    宣言は、これらより前に書くこと（PR テンプレートでは、最後の「確認事項」にある）。
    """
    hidden_possible = False
    for line, in_fence in _clean_lines(body):
        rest = line.lstrip(NESTED_PREFIX_CHARS)
        if rest[:3] in ("```", "~~~"):
            if rest != line:
                hidden_possible = True
            continue
        if in_fence:
            continue
        if REFERENCE_DEFINITION.match(rest):
            hidden_possible = True
            continue
        if not hidden_possible and DECLARATION.fullmatch(line):
            return True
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
        findings.append(Finding("PR body", "品質ゲートを変えているが、PR 本文に「品質ゲートの変更: あり」の行がない"))
    return CheckResult.from_findings(findings, note)
