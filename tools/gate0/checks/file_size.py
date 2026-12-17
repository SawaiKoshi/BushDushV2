"""G0-5: Git blob の大きさと、head の Git LFS 属性を検査する。

- base..head のどのコミットで入った blob も、SOFT_LIMIT を超えたら不合格（途中で消しても履歴に残るため）。
- head で追加・変更・種類の変更（AMT）をしたファイルの大きさと LFS 属性を検査する。
  どこかの .gitattributes が変わったときは、head の全ファイルを検査する（既存のファイルが LFS の対象になりうるため）。
- LFS の対象のファイルは、正しい書式の LFS ポインタでなければならない。
"""
from __future__ import annotations

import os
import re
from pathlib import Path
import subprocess

from lib import CheckResult, Context, Finding, GitError

ID = "G0-5"
TITLE = "ファイルサイズと Git LFS"
SOFT_LIMIT = 10 * 1024 * 1024
HARD_LIMIT = 100 * 1024 * 1024
LFS_POINTER = re.compile(rb"version https://git-lfs\.github\.com/spec/v1\noid sha256:[0-9a-f]{64}\nsize (0|[1-9][0-9]{0,18})\n")
LFS_MAX_SIZE = 2 ** 63 - 1  # Git LFS が受け付ける size の上限（符号付き 64 ビット）


def _attribute_output(ctx: Context, paths: list[str]) -> bytes:
    # --source でも info/attributes は最優先。無効化する Git オプションが
    # ないので、存在する場合は判定しない（内容を推測して解析しない）。
    info_path = ctx.git("rev-parse", "--path-format=absolute", "--git-path", "info/attributes").rstrip("\r\n")
    if not info_path:
        raise GitError("info/attributes の場所を取得できません。")
    try:
        Path(info_path).stat()
    except FileNotFoundError:
        pass
    else:
        raise GitError("info/attributes があるため head だけの属性を確認できません。")
    # Context の Git 呼び出しには env 引数がないため、この呼び出しだけ
    # ここで実装する。global/system 属性を無効化し、作業ツリーも参照しない。
    env = dict(os.environ)
    env.update(GIT_ATTR_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    command = ["git", "-c", "core.quotepath=off", "-c", "core.attributesFile=",
               "-C", str(ctx.repo), "check-attr", "-z", f"--source={ctx.head}", "--stdin", "filter"]
    try:
        proc = subprocess.run(command, input=b"".join(p.encode("utf-8") + b"\0" for p in paths),
                              capture_output=True, env=env, check=False)
    except OSError as exc:
        raise GitError("git check-attr を実行できません。") from exc
    if proc.returncode != 0:
        raise GitError("git check-attr --source に失敗しました。")
    return proc.stdout


def _lfs_attributes(ctx: Context, paths: list[str]) -> dict[str, bool]:
    # --source を外した再試行はしない。作業ツリーの属性では判定できない。
    raw = _attribute_output(ctx, paths)
    fields = raw.split(b"\0")
    if fields[-1] != b"" or len(fields) != 3 * len(paths) + 1:
        raise GitError("LFS 属性の結果の件数が合いません。")
    result = {}
    for i, path in enumerate(paths):
        returned_path, attr, value = fields[3 * i:3 * i + 3]
        if returned_path != path.encode("utf-8") or attr != b"filter" or not value:
            raise GitError("LFS 属性の結果を解析できません。")
        result[path] = value == b"lfs"
    return result


def _valid_pointer(data: bytes) -> bool:
    """Git LFS のポインタの書式（version、oid、size の 3 行）に合うか。"""
    m = LFS_POINTER.fullmatch(data)
    return m is not None and int(m.group(1)) <= LFS_MAX_SIZE


def _head_blobs(ctx: Context) -> dict[str, str]:
    """head のツリーにある通常のファイル（blob）のパスと SHA。サブモジュールなどは含めない。"""
    out: dict[str, str] = {}
    for entry in ctx.git_bytes("ls-tree", "-r", "-z", ctx.head).split(b"\0"):
        if not entry:
            continue
        meta, _, path = entry.partition(b"\t")
        parts = meta.split()
        if len(parts) == 3 and parts[1] == b"blob":
            out[path.decode("utf-8")] = parts[2].decode()
    return out


def _history_large_blobs(ctx: Context, exclude: set[str]) -> list[tuple[str, int]]:
    """base..head のどこかのコミットで入った blob のうち、SOFT_LIMIT を超えるもの。

    途中のコミットで入れて後で消した大きなファイルも、公開リポジトリでは履歴に残る。
    LFS で管理したファイルは Git には小さいポインタとして入るので、大きな blob はどれも LFS の外にある。
    """
    listing = ctx.git_bytes("rev-list", "--objects", f"{ctx.require_base()}..{ctx.head}")
    shas: list[str] = []
    names: dict[str, str] = {}
    for line in listing.decode("utf-8", "replace").splitlines():
        sha, _, name = line.partition(" ")
        if sha and sha not in exclude and sha not in names:
            shas.append(sha)
            names[sha] = name
    if not shas:
        return []
    out = ctx.git_bytes("cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize)",
                        input_bytes="".join(f"{s}\n" for s in shas).encode())
    found = []
    for line in out.decode().splitlines():
        parts = line.split()
        if len(parts) != 3:
            raise GitError("cat-file の結果を解釈できません。")
        if parts[1] == "blob" and int(parts[2]) > SOFT_LIMIT:
            found.append((names.get(parts[0]) or parts[0], int(parts[2])))
    return sorted(found)


def run(ctx: Context) -> CheckResult:
    if not ctx.base:
        return CheckResult.skipped("base がないため追加・変更ファイルを検査できません。")
    changed_all = ctx.changed_files()
    # 属性（どの階層の .gitattributes でも）が変わったら、既存のファイルも LFS の対象になりうるので全体を見る
    attributes_changed = any(p.rsplit("/", 1)[-1] == ".gitattributes" for p in changed_all)
    head_blobs = _head_blobs(ctx) if attributes_changed or changed_all else {}
    if attributes_changed:
        paths = sorted(head_blobs)
    else:
        paths = sorted(set(ctx.changed_files(diff_filter="AMT")))
        if head_blobs:
            paths = [p for p in paths if p in head_blobs]
    history = _history_large_blobs(ctx, {head_blobs[p] for p in paths if p in head_blobs})
    findings = [
        Finding(path, f"途中のコミットに {SOFT_LIMIT} バイトを超える blob（{size} バイト）がある。公開リポジトリでは消しても履歴に残るので、履歴から外してください。")
        for path, size in history
    ]
    if not paths:
        return CheckResult.from_findings(findings, "追加・変更ファイルは 0 件です。")
    # 共通 blob_sizes は改行区切りの batch。誤ったパスを照会させない。
    if any("\n" in p or "\r" in p for p in paths):
        return CheckResult.error("改行を含むパスのサイズを安全に取得できません。パスを変更してください。")
    sizes = ctx.blob_sizes(paths)
    if set(sizes) != set(paths) or any(type(n) is not int or n < 0 for n in sizes.values()):
        return CheckResult.error("Git blob のサイズを正しく取得できません。")
    try:
        lfs = _lfs_attributes(ctx, paths)
    except (GitError, OSError):
        return CheckResult.error("head の LFS 属性を確認できません。info/attributes のない環境と git check-attr --source 対応の Git を使用してください。")
    for path in paths:
        size = sizes[path]
        if size >= HARD_LIMIT:
            findings.append(Finding(path, f"Git blob が上限 {HARD_LIMIT} バイト以上です。実体を履歴から外し、必要なら Git LFS で追加し直してください。"))
        if size > SOFT_LIMIT and not lfs[path]:
            findings.append(Finding(path, f"Git blob が {SOFT_LIMIT} バイトを超えています。Git LFS で追跡して追加し直してください。"))
        if lfs[path] and (size > 1024 or not _valid_pointer(ctx.read_blob(path))):
            findings.append(Finding(path, "Git LFS の対象ですが、正しい LFS ポインタ（version、oid sha256、size の 3 行、1024 バイト以下）ではありません。実体を Git LFS 経由で追加し直してください。"))
    scope = "属性の変更があるので head の全ファイル" if attributes_changed else "追加・変更ファイル"
    return CheckResult.from_findings(findings, f"{scope} {len(paths)} 件を検査しました。")
