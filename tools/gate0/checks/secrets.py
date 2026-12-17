"""G0-2: 秘密情報の検査（gitleaks）。

- base..head のすべてのコミットを検査する（途中のコミットで入れて、後で消した秘密情報も見つけるため。
  公開リポジトリでは、消しても履歴に残る）。merge コミットは、最初の親との差分を検査する。
- 信頼できる側の設定（tools/gate0/gitleaks.toml）を --config で渡し、検査するリポジトリの
  .gitleaks.toml と .gitleaksignore は使わない。コード中の gitleaks:allow のコメントも無視する。
- 結果の表示では、秘密情報の値を伏せる（--redact）。
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from lib import CheckResult, Context, Finding
from checks._tools import clean_env, find_tool

ID = "G0-2"
TITLE = "秘密情報（gitleaks）"

CONFIG = Path(__file__).resolve().parents[1] / "gitleaks.toml"
LEAKS_EXIT_CODE = 3  # 秘密情報が見つかったときの終了コード（エラーの 1 と区別するため）


def run(ctx: Context) -> CheckResult:
    if not ctx.base:
        return CheckResult.skipped("base がない")
    tool = find_tool(ctx, "gitleaks")
    if tool is None:
        return CheckResult.skipped("gitleaks が見つからない")
    if not CONFIG.is_file():
        return CheckResult.error("gitleaks の設定ファイルがない")
    git_dir = ctx.git("rev-parse", "--absolute-git-dir").strip()
    if not git_dir or Path(git_dir, ".gitleaksignore").exists():
        return CheckResult.error(".git のフォルダを特定できないか、その中に .gitleaksignore がある")
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.json"
        empty_ignore_dir = Path(tmp) / "no-ignore"
        empty_ignore_dir.mkdir()
        cmd = [
            # 作業ツリーではなく .git のフォルダを渡す。gitleaks は、--gitleaks-ignore-path とは別に、
            # 検査対象のフォルダの .gitleaksignore も読む。作業ツリーには PR の側のファイルがあるので使わない。
            str(tool), "git", git_dir,
            # merge コミットも、最初の親との差分を検査する（競合の解消などで merge にだけ入れた値を見逃さない）。
            # 最初の親にない行はすべて差分に出るので、merge が持ち込んだ値はどの親から来ても検査される。
            "--log-opts", f"--diff-merges=first-parent {ctx.base}..{ctx.head}",
            "--config", str(CONFIG),
            "--gitleaks-ignore-path", str(empty_ignore_dir),
            "--ignore-gitleaks-allow",
            "--redact", "--no-banner", "--no-color", "--log-level", "error",
            "--exit-code", str(LEAKS_EXIT_CODE),
            "--report-format", "json", "--report-path", str(report),
        ]
        try:
            # 作業フォルダも空の一時フォルダにする（現在のフォルダの設定を読ませない）
            proc = subprocess.run(cmd, capture_output=True, env=clean_env(), check=False, timeout=300, cwd=tmp)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return CheckResult.error(f"gitleaks を実行できない: {type(exc).__name__}")
        try:
            items = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else None
        except json.JSONDecodeError:
            items = None
    if items is None or not isinstance(items, list):
        return CheckResult.error(f"gitleaks の結果を読めない（終了コード {proc.returncode}）")
    if proc.returncode == 0 and not items:
        return CheckResult.passed("秘密情報は見つからなかった")
    if proc.returncode == LEAKS_EXIT_CODE and items:
        findings = [
            Finding(
                str(i.get("File", "")).replace("\\", "/"),
                f"秘密情報の疑い: ルール {i.get('RuleID')}（コミット {str(i.get('Commit', ''))[:7]}）。値は表示しない",
                i.get("StartLine"),
            )
            for i in items
        ]
        return CheckResult.from_findings(findings)
    return CheckResult.error(f"gitleaks の終了コードと結果が合わない（終了コード {proc.returncode}、{len(items)} 件）")
