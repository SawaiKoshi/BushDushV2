"""head 全体の Unity アセットと .meta の対応、GUID を検査する。"""
from __future__ import annotations

import re
from pathlib import PurePosixPath

from lib import CheckResult, Context, Finding, GitError

ID = "G0-4"
TITLE = "Unity .meta の整合性"


def _ignored(parts: tuple[str, ...]) -> bool:
    return any(p.startswith(".") or p.endswith("~") or p.lower() == "cvs"
               or p.endswith(".tmp") for p in parts)


def _read_metas(ctx: Context, paths: list[str]) -> dict[str, bytes]:
    """パスの改行に依存せず OID で一括取得する。batch の長さも検証する。"""
    if not paths:
        return {}
    objects = {}
    wanted = set(paths)
    for entry in ctx.git_bytes("ls-tree", "-r", "-z", ctx.head).split(b"\0"):
        if not entry:
            continue
        info, raw_path = entry.split(b"\t", 1)
        path = raw_path.decode("utf-8")
        if path in wanted:
            _, kind, oid = info.split()
            if kind != b"blob":
                raise GitError(".meta を blob として読めません。")
            objects[path] = oid
    if set(objects) != wanted:
        raise GitError(".meta の Git オブジェクトが揃いません。")
    data = ctx.git_bytes("cat-file", "--batch", input_bytes=b"".join(objects[p] + b"\n" for p in paths))
    result = {}
    offset = 0
    for path in paths:
        end = data.find(b"\n", offset)
        header = data[offset:end].split() if end >= 0 else []
        if len(header) != 3 or header[:2] != [objects[path], b"blob"] or not header[2].isdigit():
            raise GitError(".meta の一括読み込み結果を解析できません。")
        size = int(header[2])
        start = end + 1
        offset = start + size + 1
        if offset > len(data) or data[offset - 1:offset] != b"\n":
            raise GitError(".meta の一括読み込み結果が途中で終わっています。")
        result[path] = data[start:start + size]
    if offset != len(data):
        raise GitError(".meta の一括読み込み件数が合いません。")
    return result


def run(ctx: Context) -> CheckResult:
    files = set(ctx.tree_files())
    roots = {"Assets"}
    roots.update(str(PurePosixPath(p).parent) for p in files
                 if len(PurePosixPath(p).parts) == 3
                 and p.startswith("Packages/") and p.endswith("/package.json"))
    assets: set[str] = set()
    metas: set[str] = set()
    for path in sorted(files):
        parts = PurePosixPath(path).parts
        if len(parts) < 2:
            continue
        root = "Assets" if parts[0] == "Assets" else "/".join(parts[:2])
        if root not in roots:
            continue
        relative = parts[len(PurePosixPath(root).parts):]
        if not relative:
            continue
        # 除外ファイルだけを含む場合でも、除外されない親フォルダは対象。
        for depth in range(len(PurePosixPath(root).parts) + 1, len(parts)):
            if not _ignored(parts[:depth]):
                assets.add("/".join(parts[:depth]))
        if _ignored(parts):
            continue
        # .tmp.meta なども、対応するアセットの除外規則に従う。
        is_meta = path.endswith(".meta")
        if is_meta and _ignored((*parts[:-1], parts[-1][:-5])):
            continue
        if is_meta:
            metas.add(path)
        else:
            assets.add(path)
    findings = []
    for path in sorted(assets):
        if path + ".meta" not in metas:
            findings.append(Finding(path, "対応する .meta がありません。Unity が生成した .meta を一緒に追加してください。"))
    guids: dict[bytes, list[str]] = {}
    for path, data in _read_metas(ctx, sorted(metas)).items():
        if path[:-5] not in assets:
            findings.append(Finding(path, "対応するファイルもフォルダもありません。孤立した .meta を修正してください。"))
        lines = data.splitlines()
        candidates = [line for line in lines if re.match(rb"guid\s*:", line)]  # 最上位（字下げなし）の guid だけ
        if len(candidates) != 1 or re.fullmatch(rb"guid: [0-9a-f]{32}", candidates[0]) is None or candidates[0] == b"guid: " + b"0" * 32:
            findings.append(Finding(path, "guid: に小文字の 16 進数 32 桁を記載した行が必要です。Unity の .meta を確認してください。"))
        else:
            guids.setdefault(candidates[0][6:], []).append(path)
    for duplicates in guids.values():
        if len(duplicates) > 1:
            for path in duplicates:
                findings.append(Finding(path, "GUID が他の .meta と重複しています。Unity で一意な GUID の .meta を生成し、参照を確認してください。"))
    return CheckResult.from_findings(findings, f"対象のファイル・フォルダ {len(assets)} 件、.meta {len(metas)} 件を検査しました。")
