r"""G0-9: Markdown の相対リンクの検査。

head のツリーのすべての .md（tools/gate0/tests/fixtures/ の下を除く）にある
`[text](target)` と `![alt](target)` のリンク先が、head のツリーに存在するかを調べる。
- http:、https:、mailto:、# で始まるリンクは対象外。
- コードブロック、インラインコード、HTML コメントの中は対象外。
- `[` と対応しない `](` や、`\](` はリンクとして扱わない。リンク先のバックスラッシュによるエスケープは戻す。
- 対応していないもの（参照式のリンク `[text][ref]`、インデントによるコードブロック、
  複数行にまたがるインラインコード）は、検査しない。
"""
from __future__ import annotations

import posixpath
import re
import string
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
ASCII_PUNCT = set(string.punctuation)  # CommonMark でエスケープできる記号
MAX_SHOWN = 200  # Finding に入れるリンク先の最大の長さ


def _parse_destination(line: str, pos: int) -> str | None:
    """`](` の直後の位置から、リンク先を読む。読めなければ None。"""
    n = len(line)
    while pos < n and line[pos] in " \t":
        pos += 1
    if pos < n and line[pos] == "<":
        end = pos + 1
        while end < len(line) and not (line[end] == ">" and not _is_escaped(line, end)):
            end += 1
        if end >= len(line):
            return None
        inner = line[pos + 1:end]
        # 山括弧の形でも、バックスラッシュによるエスケープを戻す
        out_chars: list[str] = []
        k = 0
        while k < len(inner):
            if inner[k] == chr(92) and k + 1 < len(inner) and inner[k + 1] in ASCII_PUNCT:
                out_chars.append(inner[k + 1])
                k += 2
            else:
                out_chars.append(inner[k])
                k += 1
        return "".join(out_chars)
    depth = 0
    out: list[str] = []
    while pos < n:
        ch = line[pos]
        if ch == "\\" and pos + 1 < n and line[pos + 1] in ASCII_PUNCT:
            out.append(line[pos + 1])  # バックスラッシュによるエスケープ（\( など）は、記号そのものにする
            pos += 2
            continue
        if ch in " \t":
            break
        if ch == "(":
            depth += 1
        elif ch == ")":
            if depth == 0:
                break
            depth -= 1
        out.append(ch)
        pos += 1
    return "".join(out)


def _is_escaped(line: str, pos: int) -> bool:
    """line[pos] の直前に、奇数個のバックスラッシュがあるか。"""
    count = 0
    while pos - 1 - count >= 0 and line[pos - 1 - count] == "\\":
        count += 1
    return count % 2 == 1


def _has_opening_bracket(line: str, close: int) -> bool:
    """close の位置の ] に対応する、エスケープされていない [ があるか。"""
    depth = 0
    for i in range(close - 1, -1, -1):
        ch = line[i]
        if ch not in "[]" or _is_escaped(line, i):
            continue
        if ch == "]":
            depth += 1
        elif depth == 0:
            return True
        else:
            depth -= 1
    return False


def _blank_code_and_comments(line: str, in_comment: bool, closes_later: bool = False) -> tuple[str, bool]:
    """インラインコードと HTML コメントを空白にする。行の前から順に、先に始まったほうを優先する。

    コメントの中のバッククォートは文字、インラインコードの中の <!-- も文字として扱う（CommonMark と同じ）。
    closes_later は、同じ段落のこの行より後の行に --> があるか（行の途中で始まるコメントが後の行で閉じるか）。
    """
    out: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        if in_comment:
            end = line.find("-->", i)
            if end < 0:
                out.append(" " * (n - i))
                return "".join(out), True
            out.append(" " * (end + 3 - i))
            i = end + 3
            in_comment = False
            continue
        if line.startswith("<!--", i) and not _is_escaped(line, i):
            # 行頭（字下げ 3 文字まで）で始まるコメントは、行をまたいでよい（HTML ブロック）。
            # 行の途中で始まるコメントは、同じ段落の中で閉じるときだけコメントにする（閉じなければ文字）
            at_block_start = i <= 3 and line[:i].strip(" ") == ""
            if at_block_start or line.find("-->", i + 4) >= 0 or closes_later:
                in_comment = True
                continue
            out.append(line[i])
            i += 1
            continue
        if line[i] == "`" and _is_escaped(line, i):
            out.append(line[i])  # エスケープされたバッククォートはコードを始めない
            i += 1
            continue
        if line[i] == "`":
            j = i
            while j < n and line[j] == "`":
                j += 1
            run = j - i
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
                out.append(line[i:j])
                i = j
            else:
                out.append(" " * (close - i))
                i = close
            continue
        out.append(line[i])
        i += 1
    return "".join(out), in_comment


# 段落を終わらせるブロックの始まり（リスト、見出し、フェンス、引用、HTML のブロック）
BLOCK_START = re.compile(
    r"^[ ]{0,3}(?:[-*+][ \t]|[0-9]{1,9}[.)][ \t]|#{1,6}(?:[ \t]|$)|```|~~~|>|<"
    # 区切り線（--- *** ___）と、setext 見出しの下線（=== ---）
    r"|(?:-[ \t]*){3,}$|(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$|=+[ \t]*$|-+[ \t]*$)")


def _close_later_in_paragraph(lines: list[str]) -> list[bool]:
    """各行について、同じ段落の後の行（空行かブロックの始まりの手前まで）に --> があるか。

    行の途中で始まるコメントが、後の行で閉じるかどうかの判定に使う。後ろから 1 回だけ走査する（線形の時間）。
    段落の終わりを早めに判定するので、コメントでないと判断する方向（リンクを検査する方向）に倒れる。
    """
    n = len(lines)
    result = [False] * n
    for i in range(n - 2, -1, -1):
        nxt = lines[i + 1]
        if not nxt.strip() or BLOCK_START.match(nxt):
            continue  # 次の行から別のブロック
        result[i] = "-->" in nxt or result[i + 1]
    return result


def extract_links(text: str) -> list[tuple[int, str]]:
    """(行番号, リンク先) の一覧。コードブロックとインラインコードの中は除く。"""
    result: list[tuple[int, str]] = []
    fence: tuple[str, int] | None = None
    in_comment = False
    all_lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    closes_later = _close_later_in_paragraph(all_lines)
    for no, line in enumerate(all_lines, start=1):
        stripped = line.lstrip(" ")
        indent = len(line) - len(stripped)
        if not in_comment and indent <= 3 and stripped[:3] in ("```", "~~~"):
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
        code_free, in_comment = _blank_code_and_comments(line, in_comment, closes_later[no - 1])
        pos = 0
        while True:
            at = code_free.find("](", pos)
            if at < 0:
                break
            if _is_escaped(code_free, at) or not _has_opening_bracket(code_free, at):
                pos = at + 2  # 「\](」や、対応する [ のない「](」はリンクではない
                continue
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
