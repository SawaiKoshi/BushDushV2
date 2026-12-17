"""Gate 0 の共通部品。

- 検査の結果の型（Status、Finding、CheckResult）
- 検査の対象を表す Context（どのリポジトリの、どの範囲を検査するか）
- Git の呼び出し

方針:
- 標準ライブラリだけを使う（依存ライブラリを固定・更新する手間をなくすため）。
- 失敗は安全側に倒す（fail closed）。Git の失敗や想定外の入力は ERROR にし、合格にしない。
"""
from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Iterable


class Status(str, Enum):
    PASS = "PASS"    # 検査して、問題がなかった
    FAIL = "FAIL"    # 検査して、問題が見つかった
    ERROR = "ERROR"  # 検査そのものが実行できなかった（合格として扱わない）
    SKIP = "SKIP"    # 検査の前提がない（例: ローカル実行で PR 本文がない）。CI では不合格として扱う


@dataclass(frozen=True)
class Finding:
    """見つかった問題 1 件。秘密情報の値や PR 本文そのものは入れない。"""

    path: str
    message: str
    line: int | None = None

    def to_dict(self) -> dict:
        return {"path": self.path, "line": self.line, "message": self.message}


@dataclass
class CheckResult:
    status: Status
    findings: list[Finding] = field(default_factory=list)
    note: str = ""

    @classmethod
    def passed(cls, note: str = "") -> "CheckResult":
        return cls(Status.PASS, [], note)

    @classmethod
    def from_findings(cls, findings: Iterable[Finding], note: str = "") -> "CheckResult":
        """問題が 1 件以上あれば FAIL、なければ PASS。"""
        items = sorted(findings, key=lambda f: (f.path, f.line or 0, f.message))
        return cls(Status.FAIL if items else Status.PASS, items, note)

    @classmethod
    def skipped(cls, note: str) -> "CheckResult":
        return cls(Status.SKIP, [], note)

    @classmethod
    def error(cls, note: str) -> "CheckResult":
        return cls(Status.ERROR, [], note)

    def to_dict(self) -> dict:
        return {
            "status": self.status.value,
            "note": self.note,
            "findings": [f.to_dict() for f in self.findings],
        }


class GitError(RuntimeError):
    """Git コマンドの失敗。検査は ERROR になる。"""


# 40 文字の 16 進数（SHA-1 のコミット ID）
def is_full_sha(value: str | None) -> bool:
    return bool(value) and len(value) == 40 and all(c in "0123456789abcdef" for c in value)


@dataclass
class Context:
    """検査の対象。

    repo:   検査するリポジトリ（PR の head の内容）
    base:   比較の基準のコミット（PR の base）。全体を検査するだけなら None でもよい
    head:   検査するコミット
    mode:   "local" または "ci"。ci では SKIP を不合格として扱う
    event:  GitHub の pull_request イベントの JSON（PR 本文など）。ローカルでは None
    tools_dir: actionlint と gitleaks の実行ファイルを置いたフォルダ
    """

    repo: Path
    head: str
    base: str | None = None
    mode: str = "local"
    event: dict | None = None
    tools_dir: Path | None = None

    # ---- Git -----------------------------------------------------------
    def git_bytes(self, *args: str, input_bytes: bytes | None = None) -> bytes:
        cmd = ["git", "-c", "core.quotepath=off", "-C", str(self.repo), *args]
        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["LC_ALL"] = "C"
        try:
            proc = subprocess.run(
                cmd, input=input_bytes, capture_output=True, env=env, check=False
            )
        except OSError as exc:  # git が見つからないなど
            raise GitError(f"git を実行できない: {exc}") from exc
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", "replace").strip()
            raise GitError(f"git {' '.join(args[:2])} が失敗した（終了コード {proc.returncode}）: {err}")
        return proc.stdout

    def git(self, *args: str) -> str:
        return self.git_bytes(*args).decode("utf-8", "replace")

    def require_base(self) -> str:
        if not self.base:
            raise GitError("base が指定されていない（差分の検査には base が必要）")
        return self.base

    def merge_base(self) -> str:
        """base と head の分岐点。PR の作成後に main が進んでも、PR 自身の変更だけを比べるために使う。"""
        base = self.require_base()
        out = self.git("merge-base", base, self.head).strip()
        if not is_full_sha(out):
            raise GitError("base と head の分岐点（merge-base）を求められない")
        return out

    def changed_files(self, diff_filter: str | None = None) -> list[str]:
        """分岐点（merge-base）から head までに変わったファイル（リネームは新旧の両方を含める）。

        git diff base...head と同じ。base の先端と直接比べると、PR の作成後に main で変わった
        ファイルまで「PR の変更」に数えてしまう。
        """
        base = self.merge_base()
        args = ["diff", "--name-status", "-z", "--no-renames" if diff_filter else "-M"]
        if diff_filter:
            args.append(f"--diff-filter={diff_filter}")
        args += [base, self.head]
        raw = self.git_bytes(*args).split(b"\0")
        paths: list[str] = []
        i = 0
        while i < len(raw) and raw[i]:
            status = raw[i].decode()
            if status[:1] in ("R", "C"):
                paths += [raw[i + 1].decode("utf-8"), raw[i + 2].decode("utf-8")]
                i += 3
            else:
                paths.append(raw[i + 1].decode("utf-8"))
                i += 2
        return sorted(set(paths))

    def commits(self) -> list[str]:
        """base..head のコミット（古い順）。"""
        base = self.require_base()
        out = self.git("rev-list", "--reverse", f"{base}..{self.head}")
        return [line for line in out.splitlines() if line]

    def tree_files(self) -> list[str]:
        """head のツリーにあるすべてのファイル。"""
        raw = self.git_bytes("ls-tree", "-r", "-z", "--name-only", self.head)
        return sorted(p.decode("utf-8") for p in raw.split(b"\0") if p)

    def read_blob(self, path: str) -> bytes:
        return self.git_bytes("cat-file", "blob", f"{self.head}:{path}")

    def blob_sizes(self, paths: Iterable[str]) -> dict[str, int]:
        """head での各ファイルの大きさ（バイト）。作業ツリーではなく Git オブジェクトを見る。"""
        paths = list(paths)
        if not paths:
            return {}
        req = "".join(f"{self.head}:{p}\n" for p in paths).encode("utf-8")
        out = self.git_bytes("cat-file", "--batch-check=%(objecttype) %(objectsize)", input_bytes=req)
        sizes: dict[str, int] = {}
        for path, line in zip(paths, out.decode().splitlines()):
            parts = line.split()
            if len(parts) != 2 or parts[0] != "blob":
                raise GitError(f"{path} を blob として読めない: {line}")
            sizes[path] = int(parts[1])
        if len(sizes) != len(paths):
            raise GitError("cat-file の結果の件数が合わない")
        return sizes

    # ---- PR のイベント -------------------------------------------------
    def pr_body(self) -> str | None:
        """PR 本文。信頼されていない入力なので、データとしてだけ扱う（シェルに渡さない）。"""
        if not self.event:
            return None
        pr = self.event.get("pull_request")
        if not isinstance(pr, dict):
            return None
        body = pr.get("body")
        return body if isinstance(body, str) else ""


def load_event(path: str | None) -> dict | None:
    if not path:
        return None
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("イベントの JSON がオブジェクトではない")
    return data
