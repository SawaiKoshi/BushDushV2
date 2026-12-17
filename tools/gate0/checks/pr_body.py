"""G0-7: PR 本文の検査。

- PR テンプレートの番号つき見出し（## 1.〜## 12.）が、この順ですべてあること。
- 各見出しの下に本文があること（HTML コメント、小見出し、空白だけなら空）。
- ## 8. の ADR の参照が、head のツリーに存在すること。

PR 本文は信頼されていない入力。正規表現は入れ子の量指定子を使わず、長さに上限を置く。
Finding には本文の引用を入れない。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

_GATE0 = Path(__file__).resolve().parents[1]
if str(_GATE0) not in sys.path:
    sys.path.insert(0, str(_GATE0))

from lib import CheckResult, Context, Finding  # noqa: E402

ID = "G0-7"
TITLE = "PR 本文の検査"

PATH = "PR body"
MAX_BODY_CHARS = 65536

# .github/pull_request_template.md の見出し（テンプレートからは読まず、ここで持つ）
SECTIONS: tuple[str, ...] = (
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
)
FILES_SECTION = 3
ADR_SECTION = 8
FILES_SUBSECTIONS = ("設計上の変更", "機械的・自動生成の変更")

# 量指定子は単純なものだけ（入れ子にしない）。
ADR_ID_RE = re.compile(r"(?<![0-9A-Za-z])ADR-([0-9]{4})(?![0-9])")
ADR_PATH_RE = re.compile(r"docs/adr/([0-9]{4})-([a-z0-9-]+)\.md")
NUMBERED_RE = re.compile(r"^## ([0-9]{1,4})\.")


def _clean_lines(body: str) -> list[tuple[str, bool]]:
    """本文を行に分け、HTML コメントを除く。(行, コードブロックの中か) のリストを返す。

    コメントの途中で行が終わったら、次の行もコメントの続きとして扱う。閉じていないコメントは、
    末尾までコメントとみなす。CommonMark では、行の途中の閉じていないコメントや、空行をはさんで閉じるコメントは文字として表示される。
    限界: そのため、コメントの後ろの表示される内容（例: ADR の参照）を見落とすことがある。見出しや宣言が隠れる場合は不合格の方向に倒れる。コードブロックの中のコメント記号は文字として残す。
    """
    out: list[tuple[str, bool]] = []
    in_comment = False
    fence: tuple[str, int] | None = None
    for line in body.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not in_comment:
            stripped = line.lstrip(" ")
            indent = len(line) - len(stripped)
            if indent <= 3 and stripped[:3] in ("```", "~~~"):
                ch = stripped[0]
                run = len(stripped) - len(stripped.lstrip(ch))
                # バッククォートのフェンスの情報文字列には ` を含められない（含む行は段落で、フェンスを開かない）
                if fence is None:
                    if not (ch == "`" and "`" in stripped[run:]):
                        fence = (ch, run)
                        out.append((line, True))
                        continue
                # 閉じるフェンスの後ろに書けるのは空白とタブだけ（「``` `」は閉じない）
                elif ch == fence[0] and run >= fence[1] and stripped[run:].strip(" \t") == "":
                    fence = None
                    out.append((line, True))
                    continue
            if fence is not None:
                out.append((line, True))
                continue
        # コメントの除去（1 行の中を前から 1 回だけ走査する）
        buf: list[str] = []
        pos = 0
        n = len(line)
        while pos < n:
            if in_comment:
                end = line.find("-->", pos)
                if end < 0:
                    pos = n
                else:
                    in_comment = False
                    pos = end + 3
            else:
                start = line.find("<!--", pos)
                if start < 0:
                    buf.append(line[pos:])
                    pos = n
                else:
                    buf.append(line[pos:start])
                    in_comment = True
                    pos = start + 4
        out.append(("".join(buf), False))
    return out


def _heading(line: str) -> tuple[int, str] | None:
    """見出しなら (レベル, 文言)。"""
    stripped = line.lstrip(" ")
    if len(line) - len(stripped) > 3 or not stripped.startswith("#"):
        return None
    level = len(stripped) - len(stripped.lstrip("#"))
    rest = stripped[level:]
    if level > 6 or (rest != "" and rest[0] != " "):
        return None
    return level, rest.strip()


def _adr_numbers(files: list[str]) -> tuple[set[str], set[str]]:
    """head のツリーにある ADR の番号の集合と、ADR のパスの集合。"""
    numbers: set[str] = set()
    paths: set[str] = set()
    for p in files:
        if p.startswith("docs/adr/") and p.endswith(".md") and "/" not in p[len("docs/adr/"):]:
            name = p[len("docs/adr/"):]
            if name in ("README.md", "template.md"):
                continue
            paths.add(p)
            if name[:4].isdigit() and name[4:5] == "-":
                numbers.add(name[:4])
    return numbers, paths


def run(ctx: Context) -> CheckResult:
    body = ctx.pr_body()
    if body is None:
        return CheckResult.skipped("PR 本文がない（pull_request のイベントがない）")

    findings: list[Finding] = []

    def add(msg: str) -> None:
        findings.append(Finding(PATH, msg))

    if len(body) > MAX_BODY_CHARS:
        add(f"PR 本文が長すぎる（{len(body)} 文字。上限は {MAX_BODY_CHARS} 文字）。要点にまとめる")
        return CheckResult.from_findings(findings)

    cleaned = _clean_lines(body)

    # 見出しの位置（コードブロックの外）
    heads: list[tuple[int, int, str]] = []  # (行の添字, レベル, 文言)
    for i, (line, in_fence) in enumerate(cleaned):
        if in_fence:
            continue
        h = _heading(line)
        if h:
            heads.append((i, h[0], h[1]))

    # 番号つきの ## 見出し
    numbered: dict[int, list[tuple[int, str]]] = {}
    for i, level, text in heads:
        if level != 2:
            continue
        m = NUMBERED_RE.match("## " + text)
        if m:
            numbered.setdefault(int(m.group(1)), []).append((i, text))

    found_at: dict[int, int] = {}
    for n, title in enumerate(SECTIONS, start=1):
        expected = f"{n}. {title}"
        entries = numbered.get(n, [])
        exact = [e for e in entries if e[1] == expected]
        if not entries:
            add(f"見出し `## {expected}` がない")
            continue
        if not exact:
            add(f"見出し `## {n}.` の文言がテンプレートと違う（`## {expected}` にする）")
            continue
        if len(exact) > 1:
            add(f"見出し `## {expected}` が {len(exact)} 個ある（1 つにする）")
        found_at[n] = exact[0][0]
    for n in sorted(numbered):
        if n < 1 or n > len(SECTIONS):
            add(f"テンプレートにない番号の見出し `## {n}.` がある（## 1.〜## {len(SECTIONS)}. だけにする）")

    prev_n = None
    for n in sorted(found_at):
        if prev_n is not None and found_at[n] < found_at[prev_n]:
            add(f"見出し `## {n}.` の位置が `## {prev_n}.` より前にある（番号の順に並べる）")
        prev_n = n

    # 各節の範囲と本文
    h2_lines = [i for i, level, _ in heads if level <= 2]

    def section_range(n: int) -> tuple[int, int]:
        start = found_at[n]
        end = next((i for i in h2_lines if i > start), len(cleaned))
        return start + 1, end

    def has_content(lo: int, hi: int) -> bool:
        heading_idx = {i for i, _, _ in heads}
        for i in range(lo, hi):
            if i in heading_idx:
                continue
            if cleaned[i][0].strip() != "":
                return True
        return False

    for n in sorted(found_at):
        lo, hi = section_range(n)
        if not has_content(lo, hi):
            add(f"`## {n}. {SECTIONS[n - 1]}` の下に本文がない"
                "（HTML コメントと小見出しは本文に数えない。該当がなければ「なし」と書く）")

    # ## 3. の小見出し
    if FILES_SECTION in found_at:
        lo, hi = section_range(FILES_SECTION)
        subs = [(i, t) for i, level, t in heads if level == 3 and lo <= i < hi]
        last = -1
        for name in FILES_SUBSECTIONS:
            idx = [i for i, t in subs if t == name]
            if not idx:
                add(f"`## 3. {SECTIONS[FILES_SECTION - 1]}` の下に `### {name}` がない")
            elif idx[0] < last:
                add(f"`### {name}` の位置が違う（`### {FILES_SUBSECTIONS[0]}` の後にする）")
            else:
                last = idx[0]

    # ## 8. の ADR の参照
    if ADR_SECTION in found_at:
        lo, hi = section_range(ADR_SECTION)
        text = "\n".join(cleaned[i][0] for i in range(lo, hi))
        ids = sorted(set(ADR_ID_RE.findall(text)))
        paths = sorted({f"docs/adr/{m.group(1)}-{m.group(2)}.md" for m in ADR_PATH_RE.finditer(text)})
        if not ids and not paths:
            if "なし" not in text:
                add("`## 8.` に ADR の参照がない。参照がなければ「なし」と書く")
        else:
            numbers, adr_paths = _adr_numbers(ctx.tree_files())
            for num in ids:
                if num not in numbers:
                    add(f"`## 8.` の ADR-{num} に対応する ADR が、head のツリーにない")
            for p in paths:
                if p not in adr_paths:
                    add(f"`## 8.` の {p} が、head のツリーにない")

    return CheckResult.from_findings(findings, note="PR 本文を検査")
