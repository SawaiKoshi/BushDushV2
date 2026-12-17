"""G0-6: ADR の形式と整合性の検査。

対象は head のツリーの docs/adr/。README.md と template.md 以外の .md が ADR。
- ファイル名、先頭の YAML、見出し、docs/adr/README.md の一覧表を検査する。
- YAML は外部ライブラリなしで読む。テンプレートと既存の ADR で使っている書式だけに対応し、
  それ以外の書式は黙って読み飛ばさず、不合格にする。
"""
from __future__ import annotations

import datetime
import re
import sys
from pathlib import Path

_GATE0 = Path(__file__).resolve().parents[1]
if str(_GATE0) not in sys.path:
    sys.path.insert(0, str(_GATE0))

from lib import CheckResult, Context, Finding  # noqa: E402

ID = "G0-6"
TITLE = "ADR の形式と整合性"

ADR_DIR = "docs/adr"
README_PATH = f"{ADR_DIR}/README.md"
NON_ADR_FILES = ("README.md", "template.md")
FILENAME_RE = re.compile(r"^(\d{4})-[a-z0-9]+(-[a-z0-9]+)*\.md$")

REQUIRED_KEYS = (
    "id", "title", "status", "date_decided", "date_recorded", "record_type",
    "owner_approval", "supersedes", "superseded_by", "related",
)
APPROVAL_KEYS = ("decision", "document")
STATUSES = ("proposed", "accepted", "rejected", "superseded", "deprecated")
RECORD_TYPES = ("normal", "retroactive")

# template.md の ## 見出し（この順で、すべてあること）
REQUIRED_H2 = (
    "背景", "要件と制約", "検討した選択肢", "決定", "採用理由と不採用理由",
    "トレードオフ", "根拠", "影響", "再検討の条件", "未決事項",
)
RETRO_H3 = ("当時の根拠", "事後の知見")

README_SECTION = "一覧"
README_HEADER = ("ADR", "タイトル", "状態", "判断の承認")

KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):(?: +(.*))?$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ADR_ID_RE = re.compile(r"^ADR-(\d{4})$")
RELATED_OTHER_RE = re.compile(r"^(#\d+|PR #\d+)$")
TABLE_SEP_RE = re.compile(r"^:?-{3,}:?$")
TABLE_LINK_RE = re.compile(r"^\[(\d{4})\]\(([^()\s]*)\)$")


class YamlError(ValueError):
    """対応していない書式、または壊れた書式。"""


# ---- 簡易 YAML -------------------------------------------------------------
def _strip_comment(s: str) -> str:
    """行末の ` # コメント` を除く。引用符の中の # は残す。"""
    quote = None
    for i, ch in enumerate(s):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'" and (i == 0 or s[i - 1] in " [,"):
            quote = ch
        elif ch == "#" and (i == 0 or s[i - 1] in " \t"):
            return s[:i]
    if quote:
        raise YamlError("引用符が閉じていない")
    return s


def _parse_scalar(v: str):
    v = v.strip()
    if v == "":
        raise YamlError("値が空")
    if v == "null":
        return None
    if v[0] in "\"'":
        if len(v) < 2 or v[-1] != v[0]:
            raise YamlError("引用符が閉じていない")
        inner = v[1:-1]
        if v[0] in inner or "\\" in inner:
            raise YamlError("引用符の中に引用符かバックスラッシュがある（対応していない書式）")
        return inner
    if v[0] in "[]{}&*!|>%@`#,":
        raise YamlError(f"対応していない書式（先頭が {v[0]!r}）")
    if v[:2] in ("- ", "? "):
        raise YamlError("対応していない書式")
    if ": " in v or v.endswith(":"):
        raise YamlError("対応していない書式（値の中の ':'）")
    return v


def _parse_list(v: str) -> list[str]:
    if not (v.startswith("[") and v.endswith("]")):
        raise YamlError("リストの閉じ括弧 ] がない、または ] の後に余分な文字がある")
    inner = v[1:-1]
    items: list[str] = []
    buf: list[str] = []
    quote = None
    for ch in inner:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "\"'" and (not buf or "".join(buf).strip() == ""):
            quote = ch
            buf.append(ch)
        elif ch in "[]{}":
            raise YamlError("入れ子のリストや辞書には対応していない")
        elif ch == ",":
            items.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    if quote:
        raise YamlError("引用符が閉じていない")
    last = "".join(buf)
    if inner.strip() == "":
        return []
    items.append(last)
    out: list[str] = []
    for raw in items:
        if raw.strip() == "":
            raise YamlError("リストに空の要素がある（末尾のカンマを含む）")
        val = _parse_scalar(raw)
        if val is None:
            raise YamlError("リストの要素に null は使えない")
        out.append(val)
    return out


def _parse_value(rest: str):
    rest = rest.strip()
    if rest.startswith("["):
        return _parse_list(rest)
    return _parse_scalar(rest)


def parse_front_matter(text: str) -> tuple[dict, int]:
    """先頭の YAML を読む。(辞書, 本文の開始行の添字) を返す。対応外の書式は YamlError。"""
    lines = text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].rstrip() != "---":
        raise YamlError("先頭が --- の行ではない（YAML がない）")
    end = None
    for i in range(1, len(lines)):
        if lines[i].rstrip() == "---":
            end = i
            break
    if end is None:
        raise YamlError("YAML を閉じる --- の行がない")

    data: dict = {}
    nest: dict | None = None
    for i in range(1, end):
        n = i + 1  # ファイルの行番号
        raw = lines[i].rstrip()
        if raw.strip() == "" or raw.lstrip().startswith("#"):
            continue
        if "\t" in raw:
            raise YamlError(f"{n} 行目: タブは使えない")
        try:
            indent = len(raw) - len(raw.lstrip(" "))
            if indent == 0:
                m = KEY_RE.match(raw)
                if not m:
                    raise YamlError("`key: value` の形ではない")
                key = m.group(1)
                if key in data:
                    raise YamlError(f"キー {key} が重複している")
                rest = _strip_comment(m.group(2) or "").strip()
                nest = None
                if rest == "":
                    if key != "owner_approval":
                        raise YamlError(f"キー {key} の値がない（null と書く）")
                    data[key] = {}
                    nest = data[key]
                else:
                    data[key] = _parse_value(rest)
            elif indent == 2 and nest is not None:
                m = KEY_RE.match(raw[2:])
                if not m:
                    raise YamlError("`key: value` の形ではない")
                key = m.group(1)
                if key in nest:
                    raise YamlError(f"キー {key} が重複している")
                rest = _strip_comment(m.group(2) or "").strip()
                if rest == "":
                    raise YamlError(f"キー {key} の値がない")
                val = _parse_value(rest)
                if isinstance(val, list):
                    raise YamlError(f"キー {key} にリストは使えない")
                nest[key] = val
            else:
                raise YamlError("対応していないインデント（入れ子は owner_approval の 1 段だけ）")
        except YamlError as exc:
            raise YamlError(f"{n} 行目: {exc}") from None
    return data, end + 1


# ---- Markdown の見出し -----------------------------------------------------
def _headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """コードブロックの外の見出し (行の添字, レベル, 文言)。"""
    result: list[tuple[int, int, str]] = []
    fence: tuple[str, int] | None = None
    for i, line in enumerate(lines):
        stripped = line.lstrip(" ")
        indent = len(line) - len(stripped)
        if indent <= 3 and stripped[:3] in ("```", "~~~"):
            ch = stripped[0]
            run = len(stripped) - len(stripped.lstrip(ch))
            if fence is None:
                fence = (ch, run)
                continue
            if ch == fence[0] and run >= fence[1] and stripped.strip(ch).strip() == "":
                fence = None
                continue
        if fence is not None:
            continue
        if indent <= 3 and stripped.startswith("#"):
            level = len(stripped) - len(stripped.lstrip("#"))
            rest = stripped[level:]
            if 1 <= level <= 6 and (rest == "" or rest[0] == " "):
                result.append((i, level, rest.strip()))
    return result


# ---- 本体 ------------------------------------------------------------------
def _valid_date(s: str) -> bool:
    if not DATE_RE.match(s):
        return False
    try:
        datetime.date.fromisoformat(s)
    except ValueError:
        return False
    return True


def _check_decision(v) -> bool:
    if v == "pending":
        return True
    if isinstance(v, str):
        parts = v.split(" ")
        return len(parts) == 2 and parts[0] in ("approved", "rejected") and _valid_date(parts[1])
    return False


def _check_document(v) -> bool:
    if v == "pending":
        return True
    if isinstance(v, str):
        parts = v.split(" ")
        return len(parts) == 2 and parts[0] == "reviewed" and _valid_date(parts[1])
    return False


def _check_adr_file(path: str, number: str, text: str, existing: set[str],
                    out: list[Finding]) -> dict | None:
    """1 つの ADR を検査する。YAML を読めたときは辞書を返す（README との照合に使う）。"""

    def add(msg: str, line: int | None = None) -> None:
        out.append(Finding(path, msg, line))

    try:
        data, body_start = parse_front_matter(text)
    except YamlError as exc:
        add(f"先頭の YAML を読めない: {exc}")
        return None

    ok = True
    missing = [k for k in REQUIRED_KEYS if k not in data]
    extra = sorted(k for k in data if k not in REQUIRED_KEYS)
    if missing:
        add(f"YAML に必須のキーがない: {', '.join(missing)}")
        ok = False
    if extra:
        add(f"YAML に余分なキーがある: {', '.join(extra)}")
        ok = False
    approval = data.get("owner_approval")
    if "owner_approval" in data:
        if not isinstance(approval, dict):
            add("owner_approval は decision と document を持つ入れ子にする")
            approval = None
            ok = False
        else:
            miss = [k for k in APPROVAL_KEYS if k not in approval]
            ext = sorted(k for k in approval if k not in APPROVAL_KEYS)
            if miss:
                add(f"owner_approval に必須のキーがない: {', '.join(miss)}")
                ok = False
            if ext:
                add(f"owner_approval に余分なキーがある: {', '.join(ext)}")
                ok = False

    def scalar(key: str):
        v = data.get(key)
        return v if isinstance(v, str) else None

    # id
    if "id" in data and data["id"] != f"ADR-{number}":
        add(f"id はファイル名の番号と一致する ADR-{number} にする")
        ok = False
    # title
    title = scalar("title")
    if "title" in data and (title is None or title.strip() == ""):
        add("title は空でない文字列にする")
        ok = False
    # status
    status = scalar("status")
    if "status" in data and status not in STATUSES:
        add(f"status は {' / '.join(STATUSES)} のどれかにする")
        ok = False
    # dates
    for key in ("date_decided", "date_recorded"):
        if key in data:
            v = data[key]
            if v is not None and not (isinstance(v, str) and _valid_date(v)):
                add(f"{key} は YYYY-MM-DD の実在する日付か null にする")
                ok = False
    if status in STATUSES and status != "proposed" and "date_decided" in data:
        v = data["date_decided"]
        if not (isinstance(v, str) and _valid_date(v)):
            add("status が proposed 以外のときは、date_decided に日付を書く")
            ok = False
    # record_type
    record_type = scalar("record_type")
    if "record_type" in data and record_type not in RECORD_TYPES:
        add(f"record_type は {' / '.join(RECORD_TYPES)} のどちらかにする")
        ok = False
    # owner_approval
    decision = document = None
    if isinstance(approval, dict):
        decision = approval.get("decision")
        document = approval.get("document")
        if "decision" in approval and not _check_decision(decision):
            add("owner_approval.decision は pending、approved YYYY-MM-DD、rejected YYYY-MM-DD のどれかにする")
            ok = False
        if "document" in approval and not _check_document(document):
            add("owner_approval.document は pending か reviewed YYYY-MM-DD にする")
            ok = False
        if _check_decision(decision):
            if status == "accepted" and not str(decision).startswith("approved "):
                add("status が accepted のときは、owner_approval.decision を approved YYYY-MM-DD にする"
                    "（オーナーが承認していなければ accepted にしない）")
                ok = False
            if status == "proposed" and decision != "pending":
                add("status が proposed のときは、owner_approval.decision を pending にする")
                ok = False
    # supersedes / superseded_by / related
    for key in ("supersedes", "superseded_by"):
        if key not in data:
            continue
        v = data[key]
        if v is None:
            continue
        m = ADR_ID_RE.match(v) if isinstance(v, str) else None
        if not m:
            add(f"{key} は null か ADR-NNNN（1 つ）にする")
            ok = False
        elif m.group(1) == number:
            add(f"{key} が自分自身を指している")
            ok = False
        elif m.group(1) not in existing:
            add(f"{key} の {v} に対応する ADR がない")
            ok = False
    if status == "superseded" and "superseded_by" in data and data["superseded_by"] is None:
        add("status が superseded のときは、superseded_by に後継の ADR を書く")
        ok = False
    if "related" in data:
        rel = data["related"]
        if not isinstance(rel, list):
            add("related は [ADR-NNNN, \"#12\", \"PR #34\"] の形のリストにする")
            ok = False
        else:
            for item in rel:
                m = ADR_ID_RE.match(item)
                if m:
                    if m.group(1) not in existing:
                        add(f"related の {item} に対応する ADR がない")
                        ok = False
                elif not RELATED_OTHER_RE.match(item):
                    add("related の要素は ADR-NNNN、\"#番号\"、\"PR #番号\" のどれかにする")
                    ok = False

    _check_headings(path, number, title, record_type, text, body_start, add)
    return data if ok else None


def _check_headings(path, number, title, record_type, text, body_start, add) -> None:
    lines = text.replace("\r\n", "\n").split("\n")
    heads = [h for h in _headings(lines) if h[0] >= body_start]
    # H1
    h1 = [h for h in heads if h[1] == 1]
    if len(h1) != 1:
        add(f"`# ADR-{number}: タイトル` の見出しが 1 つだけあること（現在 {len(h1)} 個）")
    elif title is not None and h1[0][2] != f"ADR-{number}: {title.strip()}":
        add(f"`# ADR-{number}: ` の見出しが、YAML の title と一致しない", h1[0][0] + 1)
    elif title is None and not h1[0][2].startswith(f"ADR-{number}: "):
        add(f"見出しが `# ADR-{number}: タイトル` の形ではない", h1[0][0] + 1)
    # H2
    h2 = [h for h in heads if h[1] == 2]
    pos = -1
    for name in REQUIRED_H2:
        idxs = [k for k, h in enumerate(h2) if h[2] == name]
        if not idxs:
            add(f"見出し `## {name}` がない")
            continue
        if len(idxs) > 1:
            add(f"見出し `## {name}` が {len(idxs)} 個ある（1 つにする）")
        if idxs[0] < pos:
            add(f"見出し `## {name}` の順序が違う（template.md の順にする）", h2[idxs[0]][0] + 1)
        else:
            pos = idxs[0]
    # 遡及記録の小節
    if record_type == "retroactive":
        k = next((k for k, h in enumerate(h2) if h[2] == "根拠"), None)
        if k is None:
            return  # 「根拠」がないことは上で報告済み
        lo = h2[k][0]
        hi = h2[k + 1][0] if k + 1 < len(h2) else len(lines)
        h3 = [h[2] for h in heads if h[1] == 3 and lo < h[0] < hi]
        for name in RETRO_H3:
            if name not in h3:
                add(f"record_type が retroactive の ADR は、`## 根拠` の下に `### {name}` が必要")
        if all(n in h3 for n in RETRO_H3) and h3.index(RETRO_H3[0]) > h3.index(RETRO_H3[1]):
            add("`### 当時の根拠` は `### 事後の知見` より前に書く")


def _check_readme(text: str, adrs: dict[str, dict | None], names: dict[str, str],
                  out: list[Finding]) -> None:
    def add(msg: str, line: int | None = None) -> None:
        out.append(Finding(README_PATH, msg, line))

    lines = text.replace("\r\n", "\n").split("\n")
    heads = _headings(lines)
    start = next((h[0] for h in heads if h[1] == 2 and h[2] == README_SECTION), None)
    if start is None:
        add(f"`## {README_SECTION}` の節がない")
        return
    end = next((h[0] for h in heads if h[0] > start and h[1] <= 2), len(lines))

    rows: list[tuple[int, list[str]]] = []
    for i in range(start + 1, end):
        s = lines[i].strip()
        if s.startswith("|"):
            body = s[1:-1] if s.endswith("|") else s[1:]
            rows.append((i + 1, [c.strip() for c in body.split("|")]))
    if len(rows) < 2:
        add("一覧の表がない")
        return
    if tuple(rows[0][1]) != README_HEADER:
        add(f"一覧の表の見出しが `| {' | '.join(README_HEADER)} |` ではない", rows[0][0])
    if not all(TABLE_SEP_RE.match(c) for c in rows[1][1]):
        add("一覧の表の 2 行目が区切り行（---）ではない", rows[1][0])

    seen: dict[str, int] = {}
    for line_no, cells in rows[2:]:
        if len(cells) != 4:
            add(f"一覧の表の行の列数が 4 ではない（{len(cells)} 列）", line_no)
            continue
        m = TABLE_LINK_RE.match(cells[0])
        if not m:
            add("一覧の表の 1 列目が `[NNNN](ファイル名)` の形ではない", line_no)
            continue
        num, target = m.group(1), m.group(2)
        if num in seen:
            add(f"ADR-{num} の行が重複している", line_no)
            continue
        seen[num] = line_no
        if num not in names:
            add(f"一覧に ADR-{num} があるが、対応する ADR のファイルがない", line_no)
            continue
        if target != names[num]:
            add(f"ADR-{num} のリンク先が `{names[num]}` ではない", line_no)
        data = adrs.get(num)
        if data is None:
            continue  # YAML の不備は ADR 側で報告済み
        title = data.get("title")
        status = data.get("status")
        decision = data.get("owner_approval", {}).get("decision")
        if cells[1] != title:
            add(f"ADR-{num} のタイトルが ADR の YAML の title と一致しない", line_no)
        if cells[2] != status:
            add(f"ADR-{num} の状態が ADR の YAML の status（{status}）と一致しない", line_no)
        if cells[3] != decision:
            add(f"ADR-{num} の判断の承認が ADR の YAML の owner_approval.decision（{decision}）と一致しない",
                line_no)
    for num in sorted(names):
        if num not in seen:
            add(f"ADR-{num} が一覧の表にない")


def _decode(raw: bytes) -> str:
    return raw.decode("utf-8").lstrip("﻿")


def run(ctx: Context) -> CheckResult:
    files = ctx.tree_files()
    findings: list[Finding] = []
    prefix = ADR_DIR + "/"

    adr_paths: list[str] = []
    for p in files:
        if not p.startswith(prefix) or not p.lower().endswith(".md"):
            continue
        rest = p[len(prefix):]
        if "/" in rest:
            findings.append(Finding(p, "docs/adr/ の下にフォルダを作らない（ADR は docs/adr/ 直下に置く）"))
            continue
        if rest in NON_ADR_FILES:
            continue
        adr_paths.append(p)

    by_number: dict[str, list[str]] = {}
    for p in adr_paths:
        name = p[len(prefix):]
        m = FILENAME_RE.match(name)
        if not m:
            findings.append(Finding(p, "ファイル名は `NNNN-短い英語の説明.md`（4 桁の番号、小文字の英数字とハイフン）にする"))
            continue
        by_number.setdefault(m.group(1), []).append(p)

    for num, paths in sorted(by_number.items()):
        if len(paths) > 1:
            for p in paths:
                findings.append(Finding(p, f"番号 {num} が重複している（番号は再利用しない）"))

    existing = set(by_number)
    names = {num: paths[0][len(prefix):] for num, paths in by_number.items() if len(paths) == 1}

    parsed: dict[str, dict | None] = {}
    for num in sorted(by_number):
        for p in by_number[num]:
            try:
                text = _decode(ctx.read_blob(p))
            except UnicodeDecodeError:
                findings.append(Finding(p, "UTF-8 として読めない"))
                parsed[num] = None
                continue
            data = _check_adr_file(p, num, text, existing, findings)
            if len(by_number[num]) == 1:
                parsed[num] = data

    if not adr_paths:
        findings.append(Finding(ADR_DIR, "ADR が 1 つもない"))

    if README_PATH not in files:
        findings.append(Finding(README_PATH, "README.md がない"))
    else:
        try:
            readme = _decode(ctx.read_blob(README_PATH))
        except UnicodeDecodeError:
            findings.append(Finding(README_PATH, "UTF-8 として読めない"))
        else:
            _check_readme(readme, parsed, names, findings)

    return CheckResult.from_findings(findings, note=f"ADR {len(adr_paths)} 件を検査")
