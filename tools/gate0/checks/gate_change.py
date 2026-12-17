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

ID = "G0-10"
TITLE = "品質ゲートの変更の分離"

GATE_PREFIXES = (".github/", "tools/gate0/")
GATE_FILES = {
    ".gitleaks.toml", ".gitleaksignore", ".gitattributes", ".claude/settings.json",
    "CODEOWNERS", "docs/CODEOWNERS",
}
DECLARATION = re.compile(r"^[ \t]*[-*]?[ \t]*品質ゲートの変更[ \t]*[:：][ \t]*あり[ \t]*$", re.MULTILINE)


def is_gate(path: str) -> bool:
    return path in GATE_FILES or path.startswith(GATE_PREFIXES)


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
    elif not DECLARATION.search(body):
        findings.append(Finding("PR body", "品質ゲートを変えているが、PR 本文に「品質ゲートの変更: あり」の行がない"))
    return CheckResult.from_findings(findings, note)
