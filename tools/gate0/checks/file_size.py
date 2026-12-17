"""変更した Git blob の大きさと、head の Git LFS 属性を検査する。"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess

from lib import CheckResult, Context, Finding, GitError

ID = "G0-5"
TITLE = "ファイルサイズと Git LFS"
SOFT_LIMIT = 10 * 1024 * 1024
HARD_LIMIT = 100 * 1024 * 1024
LFS_PREFIX = b"version https://git-lfs.github.com/spec/v1"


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


def run(ctx: Context) -> CheckResult:
    if not ctx.base:
        return CheckResult.skipped("base がないため追加・変更ファイルを検査できません。")
    paths = sorted(set(ctx.changed_files(diff_filter="AM")))
    if not paths:
        return CheckResult.passed("追加・変更ファイルは 0 件です。")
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
    findings = []
    for path in paths:
        size = sizes[path]
        if size >= HARD_LIMIT:
            findings.append(Finding(path, f"Git blob が上限 {HARD_LIMIT} バイト以上です。実体を履歴から外し、必要なら Git LFS で追加し直してください。"))
        if size > SOFT_LIMIT and not lfs[path]:
            findings.append(Finding(path, f"Git blob が {SOFT_LIMIT} バイトを超えています。Git LFS で追跡して追加し直してください。"))
        if lfs[path] and (size > 1024 or not ctx.read_blob(path).startswith(LFS_PREFIX)):
            findings.append(Finding(path, "Git LFS の対象ですが 1024 バイト以下の LFS ポインタではありません。実体を Git LFS 経由で追加し直してください。"))
    return CheckResult.from_findings(findings, f"追加・変更ファイル {len(paths)} 件を検査しました。")
