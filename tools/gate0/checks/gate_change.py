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
LIST_OR_QUOTE_PREFIX = re.compile(r"[ ]*(?:(?:[-*+]|[0-9]{1,9}[.)])[ ]+|>[ ]?)*")
QUOTE_PREFIX = re.compile(r"[ ]*(?:>[ ]?)*")
MAX_BODY = 65536  # GitHub の PR 本文の上限（文字）


def is_gate(path: str) -> bool:
    return path in GATE_FILES or path.startswith(GATE_PREFIXES) or path.rsplit("/", 1)[-1] in GATE_NAMES


def has_declaration(body: str) -> bool:
    """表示される行（HTML コメントとコードブロックの外）に宣言があるか。改行コードは CRLF も LF も同じに扱う。

    リストの中のコードブロック（字下げしたフェンスや「- ```」）も除くため、フェンスを開く行は、
    字下げの深さとリストの記号にかかわらず探す（宣言を数えない方向に倒す。安全側）。
    フェンスを閉じる行は、空白と引用の > だけを除いて探し、開いたフェンスとの字下げの差が 3 文字以内のときだけ閉じる
    （コードの中身の「- ```」で閉じないように）。外側のコードブロック（_clean_lines が判定）の中は見ない。
    """
    fence = None  # (記号, 長さ, 開始の列)
    for line, in_fence in _clean_lines(body):
        if in_fence:
            fence = None  # 外側のコードブロックの中身。判定は _clean_lines に任せる
            continue
        # 開く行はリストの記号（-、*、+、1.）と引用（>）を、閉じる行は空白と引用だけを除いた位置で探す
        m = (LIST_OR_QUOTE_PREFIX if fence is None else QUOTE_PREFIX).match(line)
        col = m.end()
        rest = line[col:]
        if rest[:3] in ("```", "~~~"):
            ch = rest[0]
            run = len(rest) - len(rest.lstrip(ch))
            if fence is None:
                fence = (ch, run, col)
            elif ch == fence[0] and run >= fence[1] and rest.strip(ch).strip() == "" and abs(col - fence[2]) <= 3:
                fence = None  # 閉じるのは、開いたフェンスと字下げの差が 3 文字以内のときだけ
            continue
        if fence is None and DECLARATION.fullmatch(line):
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
