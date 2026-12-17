"""G0-1: GitHub Actions のワークフローの検査。

1. actionlint で、構文、式、型の誤りを検査する。
   - 検査するのは head のコミットにあるワークフローのファイルだけ。一時フォルダに書き出して検査するので、
     PR の側に置かれた actionlint の設定ファイルは使われない。
   - shellcheck と pyflakes との連携は使わない（実行環境によって結果が変わらないようにするため）。
2. CI の安全性の方針（AGENTS.md と ADR-0008）を、構造を読んで確かめる。
   - YAML の表記を、次の「制限された書き方」に限る。解釈できない表記は、それだけで不合格にする
     （引用符つきのキー、フロー形式の対応表、アンカーと別名、タグ、エスケープを含む二重引用符、
     複数行にまたがる値（1 行の値の後の、より深い字下げの行）、単独の CR などの改行と制御文字）。
     こうすることで、表記を変えて検査をすり抜ける道をふさぐ。キーは小文字にそろえて比べる。
     例外として、`{}` と、英数字だけを並べた `[a, b]` は使える。
   - トリガーは許可リスト（pull_request、push、workflow_dispatch、schedule、merge_group）に限る。
     pull_request_target、workflow_run、issue_comment などは使わない。
   - 外部の Action と再利用ワークフローは、完全なコミット SHA（40 文字）で固定する。
     ローカルの Action（./）は、中身を検査できないので使わない。コンテナのイメージは sha256 で固定する。
   - runs-on は GitHub ホストランナーのラベル（ubuntu-*、windows-*、macos-*）だけにする。
     セルフホストランナー、式、グループの指定は使わない。
   - ワークフローの最上位で permissions を宣言する。write と write-all は使わない。
   - 式（${{ }} の中と、if の値）の中で secrets と github.token を参照しない。github は
     github.<名前>（token 以外）の形だけを許す（許可リスト）。キーとしての secrets（secrets: inherit）も使わない。
     限界: 外部の Action は、参照を書かなくてもトークンを受け取れる（多くの Action は入力の既定値が
     github.token）。トークンでできることを決めるのは permissions なので、read と none に限っている。
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from lib import CheckResult, Context, Finding
from checks._tools import clean_env, find_tool

ID = "G0-1"
TITLE = "GitHub Actions のワークフロー"

WORKFLOW_DIR = ".github/workflows/"
SHA_PIN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(/[A-Za-z0-9_./-]+)?@[0-9a-f]{40}$")
DOCKER_PIN = re.compile(r"^docker://[^@\s]+@sha256:[0-9a-f]{64}$")
HOSTED_LABEL = re.compile(r"^(ubuntu|windows|macos)-[0-9a-z.-]+$")
ALLOWED_TRIGGERS = {"pull_request", "push", "workflow_dispatch", "schedule", "merge_group"}
PERMISSION_LEVELS = {"read", "none"}
# 式の中の文脈の参照。前に「.」や英数字があるもの（env.SECRETS など）は、文脈ではなくプロパティの名前
SECRETS_REF = re.compile(r"(?<![.\w-])secrets\b", re.IGNORECASE)
GITHUB_REF = re.compile(r"(?<![.\w-])github\b", re.IGNORECASE)
# github の参照で許すのは github.<識別子>（token 以外）だけ。github.*、github[...]、toJSON(github) などは拒否する
GITHUB_SAFE = re.compile(r"\s*\.\s*([A-Za-z_][A-Za-z0-9_-]*)")
IMAGE_PIN = re.compile(r"^[^@\s]+@sha256:[0-9a-f]{64}$")
# YAML が改行とみなす文字（単独の CR、NEL、LS、PS）と、タブと LF 以外の制御文字。行を隠せるので拒否する
BAD_CHARS = re.compile("[\x00-\x08\x0b-\x1f\x7f\x85\u2028\u2029\ufeff]")

KEY = re.compile(r"^([A-Za-z0-9_-]+):(?:[ ]+(.*))?$")
BLOCK_INDICATOR = re.compile(r"^[|>][-+]?[1-9]?$")
FLOW_WORDS = re.compile(r"^\[\s*(?:[A-Za-z0-9_.-]+\s*(?:,\s*[A-Za-z0-9_.-]+\s*)*)?\]$")
PLAIN_FORBIDDEN_START = tuple("&*!?|>%@`{[,#\"'")


@dataclass
class Entry:
    path: tuple[str, ...]   # 親のキーの並び。シーケンスの要素は "[]"
    key: str | None         # シーケンスの要素がスカラーのときは None
    value: str | None       # None は「子を持つ」（対応表かシーケンス）。ブロックスカラーは本文
    line: int


class Unparsable(Exception):
    def __init__(self, line: int, reason: str):
        super().__init__(reason)
        self.line = line
        self.reason = reason


def workflow_files(ctx: Context) -> list[str]:
    return [
        p for p in ctx.tree_files()
        if p.startswith(WORKFLOW_DIR) and p.lower().endswith((".yml", ".yaml")) and "/" not in p[len(WORKFLOW_DIR):]
    ]


def parse_scalar(text: str, no: int) -> str:
    """1 行の値を読み、行末のコメントを除いて返す。制限から外れた表記は Unparsable。"""
    text = text.strip()
    if not text or text.startswith("#"):
        return ""
    if text[0] == '"':
        end = text.find('"', 1)
        if end < 0:
            raise Unparsable(no, "二重引用符が同じ行で閉じていない")
        inner, rest = text[1:end], text[end + 1:]
        if "\\" in inner:
            raise Unparsable(no, "二重引用符の中のエスケープ（\\）は使えない")
    elif text[0] == "'":
        i, buf = 1, []
        while True:
            j = text.find("'", i)
            if j < 0:
                raise Unparsable(no, "単一引用符が同じ行で閉じていない")
            if text[j + 1:j + 2] == "'":
                buf.append(text[i:j] + "'")
                i = j + 2
                continue
            buf.append(text[i:j])
            inner, rest = "".join(buf), text[j + 1:]
            break
    else:
        m = re.search(r"[ \t]#", text)
        value = (text[:m.start()] if m else text).rstrip()
        if value == "{}" or FLOW_WORDS.match(value):
            return value
        if value.startswith(PLAIN_FORBIDDEN_START) or value.startswith(("- ", "-\t")) or value == "-":
            raise Unparsable(no, f"この表記は使えない（フロー形式、アンカー、タグなど）: {value[:40]}")
        if re.search(r":(\s|$)", value):
            raise Unparsable(no, "値の中に「: 」がある（引用符で囲む）")
        return value
    if rest.strip() and not re.match(r"^[ \t]+#", rest):
        raise Unparsable(no, "引用符の後に余分な文字がある")
    return inner


def parse(text: str) -> list[Entry]:
    """制限された書き方の YAML を読み、キーと値の一覧にする。"""
    entries: list[Entry] = []
    stack: list[tuple[int, str]] = []  # (字下げ, キー)
    block: tuple[int, Entry, list[str]] | None = None
    text = text.replace("\r\n", "\n")
    bad = BAD_CHARS.search(text)
    if bad:
        raise Unparsable(text.count("\n", 0, bad.start()) + 1,
                         f"使えない文字 U+{ord(bad.group()):04X}（単独の CR などの改行や制御文字）がある")
    lines = text.split("\n")
    scalar_indent: int | None = None  # 直前の行が 1 行の値で終わったときの、その行の字下げ
    for no, raw in enumerate(lines, start=1):
        if block is not None:
            indent0, entry, buf = block
            stripped = raw.lstrip(" ")
            if not stripped.strip() or len(raw) - len(stripped) > indent0:
                buf.append(raw)
                continue
            entry.value = "\n".join(buf)
            block = None
        if "\t" in raw[: len(raw) - len(raw.lstrip(" \t"))]:
            raise Unparsable(no, "字下げにタブは使えない")
        stripped = raw.lstrip(" ")
        if not stripped.strip():
            continue
        indent = len(raw) - len(stripped)
        # 1 行の値の後に、それより深い字下げの行が続くと、YAML では値の続き（複数行のプレーンスカラー）になる。
        # 「- 」で始まる行も続きになりうるので、要素と誤認しないように拒否する
        if stripped.startswith("#"):
            continue  # コメント行は値の続きにならない。直前の値の状態は保つ（次の行で判定する）
        if scalar_indent is not None and indent > scalar_indent:
            raise Unparsable(no, "値の後に、より深い字下げの行がある（複数行にまたがる値は使えない）")
        scalar_indent = None
        content = stripped.rstrip()
        is_item = content == "-" or content.startswith("- ")
        if is_item:
            rest = content[1:]
            content = rest.lstrip(" ")
            key_indent = indent + 1 + (len(rest) - len(content))
            while stack and stack[-1][0] >= indent:
                stack.pop()
            if not stack:
                raise Unparsable(no, "最上位のシーケンスは使えない")
            if not content:
                raise Unparsable(no, "中身のない「-」は使えない")
            if content == "-" or content.startswith("- "):
                raise Unparsable(no, "入れ子のシーケンスを 1 行に書けない")
            stack.append((indent, "[]"))
        else:
            key_indent = indent
            while stack and stack[-1][0] >= indent:
                stack.pop()
        path = tuple(k for _, k in stack)
        m = KEY.match(content) if not content.startswith(("'", '"')) else None
        if m is None:
            if not is_item:
                raise Unparsable(no, "解釈できない行（引用符つきのキー、複数行にまたがる値、フロー形式は使えない）")
            if content.startswith(("'", '"')) and re.search(r"""["']\s*:(\s|$)""", content):
                raise Unparsable(no, "キーは英数字、_、- だけで、引用符なしで書く")
            entries.append(Entry(path, None, parse_scalar(content, no), no))
            scalar_indent = indent
            continue
        # キーは小文字にそろえて比べる（大文字・小文字の違いで方針の検査をすり抜けないように）
        key, value_text = m.group(1).lower(), m.group(2) or ""
        bare = value_text.strip()
        if bare.startswith("#"):
            bare = ""
        if not bare:
            entries.append(Entry(path, key, None, no))
            stack.append((key_indent, key))
        else:
            head = re.split(r"[ \t]#", bare, maxsplit=1)[0].strip()
            if BLOCK_INDICATOR.match(head):
                entry = Entry(path, key, "", no)
                entries.append(entry)
                block = (key_indent, entry, [])
            else:
                entries.append(Entry(path, key, parse_scalar(bare, no), no))
                scalar_indent = key_indent
    if block is not None:
        block[1].value = "\n".join(block[2])
    return entries


def expressions(text: str) -> list[str]:
    """${{ }} の式の中身を、文字列リテラル（'...'）を除いて返す。

    文字列の中の }} では式を終えない。閉じていない式は、末尾までを式とみなす（安全側）。
    閉じていない文字列は、末尾までを文字列として飛ばす（GitHub はどちらも式の誤りとして扱うと考えられる。未検証）。
    """
    out: list[str] = []
    i = 0
    n = len(text)
    while True:
        start = text.find("${{", i)
        if start < 0:
            return out
        j = start + 3
        buf: list[str] = []
        while j < n:
            if text[j] == "'":
                end = j + 1
                while end < n:
                    if text[end] == "'" and text[end + 1:end + 2] == "'":
                        end += 2
                        continue
                    if text[end] == "'":
                        break
                    end += 1
                buf.append(" ")
                j = end + 1
                continue
            if text.startswith("}}", j):
                break
            buf.append(text[j])
            j += 1
        out.append("".join(buf))
        i = j + 2


def credential_refs(expr: str) -> list[str]:
    """式（文字列リテラルを除いたもの）の中の、認証情報に届きうる参照。"""
    found = []
    # 「env . SECRETS」のような、空白をはさんだプロパティの参照を、「env.SECRETS」にそろえる
    expr = re.sub(r"\s*\.\s*", ".", expr)
    if SECRETS_REF.search(expr):
        found.append("secrets")
    for m in GITHUB_REF.finditer(expr):
        safe = GITHUB_SAFE.match(expr, m.end())
        if not safe or safe.group(1).lower() == "token":
            found.append("github（github.<名前> 以外の形、または github.token）")
    return found


def _labels(value: str) -> list[str]:
    if value.startswith("["):
        return [v.strip() for v in value[1:-1].split(",") if v.strip()]
    return [value]


def policy_findings(path: str, text: str) -> list[Finding]:
    try:
        entries = parse(text)
    except Unparsable as exc:
        return [Finding(path, f"制限された書き方から外れている: {exc.reason}", exc.line)]
    findings: list[Finding] = []
    has_top_permissions = False

    def add(msg: str, no: int) -> None:
        findings.append(Finding(path, msg, no))

    for e in entries:
        texts = [t.lower() for t in (e.key, e.value) if t]
        # secrets と github の文脈は式の中でだけ使える。式は ${{ }} の中と、if の値（${{ }} を省略できる）。
        # 通常の文字列（例: echo no secrets）は対象外。式の外では、キーとしての secrets（secrets: inherit など）だけを見る
        value = e.value or ""
        exprs = expressions(value)
        if e.key == "if":
            # if の値は、${{ }} がなくても全体が式。値の中（文字列の中を含む）に ${{ があっても、全体も式として調べる
            exprs += expressions("${{ " + value + " }}")
        refs = [r for x in exprs for r in credential_refs(x)]
        if e.key == "secrets" or refs:
            add(f"認証情報に届く参照がある: {', '.join(sorted(set(refs)) or ['secrets'])}（Gate 0 では式の中で認証情報を参照しない）", e.line)
        if any("pull_request_target" in t or "workflow_run" in t for t in texts):
            add("pull_request_target か workflow_run を使っている（書き込み権限や秘密情報のある状態で PR のコードを動かす危険がある）", e.line)
        # トリガー
        if e.path == ("on",) and e.key is not None and e.key not in ALLOWED_TRIGGERS:
            add(f"許可していないトリガー: {e.key}", e.line)
        if e.path == ("on", "[]") and e.key is None:
            for t in _labels(e.value or ""):
                if t.lower() not in ALLOWED_TRIGGERS:
                    add(f"許可していないトリガー: {t}", e.line)
        if e.path == () and e.key == "on" and e.value is not None:
            if e.value == "":
                add("on の値が空", e.line)
            for t in _labels(e.value):
                if t.lower() not in ALLOWED_TRIGGERS:
                    add(f"許可していないトリガー: {t}", e.line)
        # 権限
        if e.key == "permissions":
            if e.path == ():
                has_top_permissions = True
            if e.value is None and not any(c.path == e.path + ("permissions",) for c in entries):
                add("permissions の値が空（null）。{} か、項目ごとの read と none を書く", e.line)
            if e.value is not None and e.value.lower() not in ("{}", "read-all"):
                add(f"permissions の値が許可されていない: {e.value}（{{}}、read-all、または項目ごとの read と none だけ）", e.line)
        if e.path and e.path[-1] == "permissions" and e.key is not None:
            if (e.value or "").lower() not in PERMISSION_LEVELS:
                add(f"permissions の {e.key} が {e.value}（read と none だけを使う。write はオーナーの承認を得て検査を変える）", e.line)
        # Action と再利用ワークフロー
        if e.key == "uses":
            ref = e.value or ""
            if ref.startswith("./"):
                add(f"ローカルの Action は使わない（中身を Gate 0 で検査できないため）: {ref}", e.line)
            elif not (SHA_PIN.match(ref) or DOCKER_PIN.match(ref)):
                add(f"Action が完全なコミット SHA で固定されていない: {ref}", e.line)
        # コンテナのイメージ（container: の値か container.image、services.<名前>.image）
        is_image = (e.key == "container" and e.value is not None) or (
            e.key == "image" and len(e.path) >= 1 and (e.path[-1] == "container" or (len(e.path) >= 2 and e.path[-2] == "services")))
        if is_image and not IMAGE_PIN.match(e.value or ""):
            add(f"コンテナのイメージが sha256 のダイジェストで固定されていない: {e.value}", e.line)
        # ランナー
        if e.key == "runs-on":
            if e.value is None:
                add("runs-on に複数行の指定を使っている（GitHub ホストランナーのラベル 1 つだけにする）", e.line)
            elif "${{" in e.value:
                add("runs-on に式を使っている（実行環境を静的に確かめられない）", e.line)
            else:
                labels = _labels(e.value)
                if any("self-hosted" in t.lower() for t in labels):
                    add("セルフホストランナーを使っている", e.line)
                elif len(labels) != 1 or not HOSTED_LABEL.match(labels[0]):
                    add(f"runs-on が GitHub ホストランナーのラベルではない: {e.value}", e.line)
    if not has_top_permissions:
        findings.append(Finding(path, "ワークフローの最上位に permissions の宣言がない（既定の権限が広すぎる場合がある）"))
    if not any(e.path == () and e.key == "on" for e in entries):
        findings.append(Finding(path, "最上位に on（トリガー）がない"))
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
        try:
            text = ctx.read_blob(path).decode("utf-8", "strict")
        except UnicodeDecodeError:
            findings.append(Finding(path, "UTF-8 として読めない"))
            continue
        findings += policy_findings(path, text)
    lint, err = run_actionlint(ctx, files)
    if err == "actionlint が見つからない":
        if findings:
            return CheckResult.from_findings(findings, "方針の検査だけを実行した（actionlint が見つからない）")
        return CheckResult.skipped("actionlint が見つからない（方針の検査は合格）")
    if err:
        return CheckResult.error(err)
    return CheckResult.from_findings(findings + lint, f"{len(files)} ファイル")
