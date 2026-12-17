"""G0-9: Markdown の相対リンクの検査。

head のツリーのすべての .md（tools/gate0/tests/fixtures/ の下を除く）にある
`[text](target)` と `![alt](target)` のリンク先が、head のツリーに存在するかを調べる。
- http:、https:、mailto:、# で始まるリンクは対象外。
- コードブロックとインラインコードの中は対象外。
- 対応していないもの（参照式のリンク `[text][ref]`、インデントによるコードブロック、
  複数行にまたがるインラインコード）は、検査しない。
"""
from __future__ import annotations

import posixpath
import sys
from pathlib import Path
from urllib.parse import unquote

_GATE0 = Path(__file__).resolve().parents[1]
if str(_GATE0) not in sys.path:
    sys.path.insert(0, str(_GATE0))

from lib import CheckResult, Context, Finding  # noqa: E402

ID = "G0-9"
TITLE = "相対リンクの検査"

EXCLUDED_PREFIX = "tools/gate0/tests/fixtures/"
EXTERNAL_PREFIXES = ("http:", "https:", "mailto:", "#")
MAX_SHOWN = 200  # Finding に入れるリンク先の最大の長さ


def _blank_inline_code(line: str) -> str:
    """インラインコード（同じ数のバッククォートで囲まれた部分）を空白に置き換える。"""
    out: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        if line[i] != "`":
            out.append(line[i])
            i += 1
            continue
        j = i
        while j < n and line[j] == "`":
            j += 1
        run = j - i
        # 同じ長さのバッククォートの連続を探す
        k = j
        close = -1
        while k < n:
            if line[k] == "`":
                m = k
                while m < n and line[m] == "`":
                    m += 1
                if m - k == run:
                    close = m
                    break
                k = m
            else:
                k += 1
        if close < 0:
            out.append(line[i:j])  # 閉じていない: 文字として残す
            i = j
        else:
            out.append(" " * (close - i))
            i = close
    return "".join(out)


def _parse_destination(line: str, pos: int) -> str | None:
    """`](` の直後の位置から、リンク先を読む。読めなければ None。"""
    n = len(line)
    while pos < n and line[pos] in " \t":
        pos += 1
    if pos < n and line[pos] == "<":
        end = line.find(">", pos + 1)
        if end < 0:
            return None
        return line[pos + 1:end]
    depth = 0
    start = pos
    while pos < n:
        ch = line[pos]
        if ch in " \t":
            break
        if ch == "(":
            depth += 1
        elif ch == ")":
            if depth == 0:
                break
            depth -= 1
        pos += 1
    return line[start:pos]


def extract_links(text: str) -> list[tuple[int, str]]:
    """(行番号, リンク先) の一覧。コードブロックとインラインコードの中は除く。"""
    result: list[tuple[int, str]] = []
    fence: tuple[str, int] | None = None
    for no, line in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), start=1):
        stripped = line.lstrip(" ")
        indent = len(line) - len(stripped)
        if indent <= 3 and stripped[:3] in ("```", "~~~"):
            ch = stripped[0]
            run = len(stripped) - len(stripped.lstrip(ch))
            if fence is None:
                if ch == "~" or "`" not in stripped[run:]:
                    fence = (ch, run)
                    continue
            elif ch == fence[0] and run >= fence[1] and stripped.strip(ch).strip() == "":
                fence = None
                continue
        if fence is not None:
            continue
        code_free = _blank_inline_code(line)
        pos = 0
        while True:
            at = code_free.find("](", pos)
            if at < 0:
                break
            target = _parse_destination(code_free, at + 2)
            if target is not None:
                result.append((no, target))
            pos = at + 2
    return result


def resolve(source: str, target: str) -> str | None:
    """リンク先を、リポジトリのルートからの正規化したパスにする（"" はルート）。

    リポジトリの外に出るときは None。URL エンコードが不正なときは ValueError。
    """
    path = target.split("#", 1)[0]
    path = unquote(path, errors="strict")
    if path.startswith("/"):
        parts = path.split("/")
    else:
        parts = posixpath.dirname(source).split("/") + path.split("/")
    stack: list[str] = []
    for seg in parts:
        if seg in ("", "."):
            continue
        if seg == "..":
            if not stack:
                return None
            stack.pop()
        else:
            stack.append(seg)
    return "/".join(stack)


def _short(s: str) -> str:
    return s if len(s) <= MAX_SHOWN else s[:MAX_SHOWN] + "…"


def run(ctx: Context) -> CheckResult:
    files = ctx.tree_files()
    file_set = set(files)
    dir_set: set[str] = {""}
    for p in files:
        parts = p.split("/")
        for k in range(1, len(parts)):
            dir_set.add("/".join(parts[:k]))

    findings: list[Finding] = []
    md_files = [p for p in files if p.lower().endswith(".md") and not p.startswith(EXCLUDED_PREFIX)]
    for src in md_files:
        try:
            text = ctx.read_blob(src).decode("utf-8")
        except UnicodeDecodeError:
            findings.append(Finding(src, "UTF-8 として読めないので、リンクを検査できない"))
            continue
        for line_no, target in extract_links(text):
            if target.strip() == "":
                findings.append(Finding(src, "リンク先が空（`[text]()`）。リンク先を書くか、リンクをやめる", line_no))
                continue
            if target.lower().startswith(EXTERNAL_PREFIXES):
                continue
            shown = _short(target)
            try:
                resolved = resolve(src, target)
            except ValueError:
                findings.append(Finding(src, f"リンク先 `{shown}` の URL エンコードが不正", line_no))
                continue
            if resolved is None:
                findings.append(Finding(src, f"リンク先 `{shown}` がリポジトリの外を指している", line_no))
                continue
            path_part = target.split("#", 1)[0]
            want_dir = path_part.endswith("/")
            if resolved in dir_set or (not want_dir and resolved in file_set):
                continue
            findings.append(Finding(src, f"リンク先 `{shown}` が head のツリーにない（パスか、リンク元からの相対位置を確かめる）",
                                    line_no))

    return CheckResult.from_findings(findings, note=f".md {len(md_files)} 件を検査")
