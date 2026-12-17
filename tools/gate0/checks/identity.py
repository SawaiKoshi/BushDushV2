"""コミットと注釈つきタグの公開用メールアドレスを検査する。"""
from __future__ import annotations

import re
from collections.abc import Iterable

from lib import CheckResult, Context, Finding

ID = "G0-3"
TITLE = "Git の noreply アドレス"

# fullmatch を使い、末尾の改行も許可しない。ドメインは小文字だけ。
NOREPLY = re.compile(rb"\d+\+[A-Za-z0-9-]+@users\.noreply\.github\.com")


def _email(data: bytes, role: bytes) -> bytes | None:
    """mailmap や Git の表示整形を通さず、ヘッダーの値をそのまま読む。"""
    headers = data.split(b"\n\n", 1)[0].split(b"\n")
    lines = [line for line in headers if line.startswith(role + b" ")]
    if len(lines) != 1:
        return None
    match = re.fullmatch(role + rb" [^<>\n]* <([^<>\n]*)> -?[0-9]+ [+-][0-9]{4}", lines[0])
    return match[1] if match else None


def run(ctx: Context) -> CheckResult:
    if not ctx.base:
        return CheckResult.skipped("base がないためコミットの範囲を検査できません。")
    commits = ctx.commits()
    findings = []
    for sha in commits:
        data = ctx.git_bytes("cat-file", "commit", sha)
        invalid = []
        for role, label in ((b"author", "作成者"), (b"committer", "コミッター")):
            email = _email(data, role)
            valid = email is not None and NOREPLY.fullmatch(email) is not None
            if role == b"committer" and email == b"noreply@github.com":
                valid = True
            if not valid:
                invalid.append(label)
        if invalid:
            findings.append(Finding("", f"コミット {sha[:12]}: {'・'.join(invalid)}のメールアドレスを指定形式の GitHub noreply に直してください。"))
    return CheckResult.from_findings(findings, f"コミット {len(commits)} 件を検査しました（merge を含む）。")


def check_tags(ctx: Context, tag_names: Iterable[str]) -> CheckResult:
    """push 予定のタグを明示してローカルで呼ぶ。軽量タグは検査しない。"""
    findings = []
    annotated = lightweight = 0
    for name in sorted(set(tag_names)):
        # refs/tags/ を付け、曖昧な revision 式やオプションとして解釈させない。
        ref = f"refs/tags/{name}"
        ctx.git("check-ref-format", ref)
        sha = ctx.git("rev-parse", "--verify", "--end-of-options", ref).strip()
        if ctx.git("cat-file", "-t", sha).strip() != "tag":
            lightweight += 1
            continue
        annotated += 1
        email = _email(ctx.git_bytes("cat-file", "tag", sha), b"tagger")
        if email is None or NOREPLY.fullmatch(email) is None:
            findings.append(Finding("", f"タグ {name}: タガーのメールアドレスを指定形式の GitHub noreply にしてタグを作り直してください。"))
    return CheckResult.from_findings(findings, f"注釈つきタグ {annotated} 件を検査しました。軽量タグ {lightweight} 件はタガーがないため対象外です。")
