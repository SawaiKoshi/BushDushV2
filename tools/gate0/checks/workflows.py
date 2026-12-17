"""G0-1: GitHub Actions のワークフローの検査。

1. actionlint で、構文、式、型の誤りを検査する。
   - 検査するのは head のコミットにあるワークフローのファイルだけ。一時フォルダに書き出して検査するので、
     PR の側に置かれた actionlint の設定ファイルは使われない。
   - shellcheck と pyflakes との連携は使わない（実行環境によって結果が変わらないようにするため）。
2. CI の安全性の方針（AGENTS.md と ADR-0008）を、行単位の検査で確かめる。
   - pull_request_target を使わない
   - 外部の Action は、完全なコミット SHA（40 文字）で固定する
   - セルフホストランナーを使わない（runs-on に self-hosted や式を使わない）
   - ワークフローの最上位で permissions を宣言する
   - secrets を参照しない（CI に認証情報を渡さない）
   行単位の検査は簡易なもので、YAML を完全には解釈しない。actionlint と組み合わせて使う。
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path

from lib import CheckResult, Context, Finding
from checks._tools import clean_env, find_tool

ID = "G0-1"
TITLE = "GitHub Actions のワークフロー"

WORKFLOW_DIR = ".github/workflows/"
SHA_PIN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(/[A-Za-z0-9_./-]+)?@[0-9a-f]{40}$")
DOCKER_PIN = re.compile(r"^docker://[^@\s]+@sha256:[0-9a-f]{64}$")
USES = re.compile(r"^\s*(?:-\s+)?uses\s*:\s*(.*?)\s*$")
RUNS_ON = re.compile(r"^\s*(?:-\s+)?runs-on\s*:\s*(.*?)\s*$")


def workflow_files(ctx: Context) -> list[str]:
    return [
        p for p in ctx.tree_files()
        if p.startswith(WORKFLOW_DIR) and p.endswith((".yml", ".yaml")) and "/" not in p[len(WORKFLOW_DIR):]
    ]


def strip_comment(line: str) -> str:
    """行末のコメントを除く（簡易。引用符の中の # は考えない）。"""
    if line.lstrip().startswith("#"):
        return ""
    return re.split(r"\s#", line, maxsplit=1)[0]


def unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def policy_findings(path: str, text: str) -> list[Finding]:
    findings: list[Finding] = []
    has_top_permissions = False
    for no, raw in enumerate(text.splitlines(), start=1):
        line = strip_comment(raw)
        if not line.strip():
            continue
        if re.match(r"^permissions\s*:", line):
            has_top_permissions = True
        if "pull_request_target" in line:
            findings.append(Finding(path, "pull_request_target を使っている（PR のコードを、書き込み権限のある状態で動かす危険がある）", no))
        if re.search(r"\$\{\{\s*secrets\.", line):
            findings.append(Finding(path, "secrets を参照している（Gate 0 では CI に認証情報を渡さない）", no))
        m = USES.match(line)
        if m:
            ref = unquote(m.group(1))
            if not (ref.startswith("./") or SHA_PIN.match(ref) or DOCKER_PIN.match(ref)):
                findings.append(Finding(path, f"Action が完全なコミット SHA で固定されていない: {ref}", no))
        m = RUNS_ON.match(line)
        if m:
            value = m.group(1)
            if "self-hosted" in value:
                findings.append(Finding(path, "セルフホストランナーを使っている", no))
            elif "${{" in value or not value:
                findings.append(Finding(path, "runs-on に式か複数行の指定を使っている（実行環境を静的に確かめられない）", no))
    if not has_top_permissions:
        findings.append(Finding(path, "ワークフローの最上位に permissions の宣言がない（既定の権限が広すぎる場合がある）"))
    return findings


def run_actionlint(ctx: Context, files: list[str]) -> tuple[list[Finding], str | None]:
    """actionlint を実行する。戻り値は (問題の一覧, エラーの説明)。"""
    tool = find_tool(ctx, "actionlint")
    if tool is None:
        return [], "actionlint が見つからない"
    with tempfile.TemporaryDirectory() as tmp:
        rels = []
        for path in files:
            dest = Path(tmp, *path.split("/"))
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(ctx.read_blob(path))
            rels.append(path)
        try:
            proc = subprocess.run(
                [str(tool), "-no-color", "-shellcheck=", "-pyflakes=", "-format", "{{json .}}", *rels],
                cwd=tmp, capture_output=True, env=clean_env(), check=False, timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return [], f"actionlint を実行できない: {type(exc).__name__}"
    if proc.returncode not in (0, 1):
        return [], f"actionlint が異常終了した（終了コード {proc.returncode}）"
    try:
        items = json.loads(proc.stdout.decode("utf-8") or "[]")
    except json.JSONDecodeError:
        return [], "actionlint の出力を解釈できない"
    if not isinstance(items, list):
        return [], "actionlint の出力が想定外の形式"
    findings = [
        Finding(str(i.get("filepath", "")).replace("\\", "/"), f"actionlint [{i.get('kind')}] {i.get('message')}", i.get("line"))
        for i in items
    ]
    if proc.returncode == 1 and not findings:
        return [], "actionlint が失敗を返したが、問題の一覧がない"
    if proc.returncode == 0 and findings:
        return [], "actionlint が成功を返したが、問題の一覧がある"
    return findings, None


def run(ctx: Context) -> CheckResult:
    files = workflow_files(ctx)
    if not files:
        return CheckResult.passed("ワークフローがない")
    findings: list[Finding] = []
    for path in files:
        text = ctx.read_blob(path).decode("utf-8", "strict")
        findings += policy_findings(path, text)
    lint, err = run_actionlint(ctx, files)
    if err == "actionlint が見つからない":
        if findings:
            return CheckResult.from_findings(findings, "方針の検査だけを実行した（actionlint が見つからない）")
        return CheckResult.skipped("actionlint が見つからない（方針の検査は合格）")
    if err:
        return CheckResult.error(err)
    return CheckResult.from_findings(findings + lint, f"{len(files)} ファイル")
