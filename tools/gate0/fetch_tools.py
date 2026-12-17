"""外部ツール（actionlint、gitleaks）を取得し、SHA-256 を照合して展開する。

    python tools/gate0/fetch_tools.py --dest .gate0-tools [--archive-dir <取得済みのアーカイブ>]

- バージョンと SHA-256 は tools.lock.json で固定する。一致しなければ展開せずに失敗する。
- アーカイブの中から、決めた 1 つのファイル（実行ファイル）だけを取り出す（パスの細工による上書きを防ぐ）。
- --archive-dir を指定すると、ネットワークを使わずに、そのフォルダのアーカイブを使う（ローカルのテスト用）。
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import platform
import stat
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCK = HERE / "tools.lock.json"
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024


class FetchError(RuntimeError):
    pass


def platform_key() -> str:
    system = platform.system().lower()
    machine = platform.machine().lower()
    arch = {"amd64": "x86_64", "x86_64": "x86_64"}.get(machine, machine)
    return f"{system}-{arch}"


def load_lock(path: Path = LOCK) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def download(url: str) -> bytes:
    if not url.startswith("https://github.com/"):
        raise FetchError(f"想定外の取得元: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "gate0-fetch-tools"})
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310  取得元は上で限定している
        data = resp.read(MAX_ARCHIVE_BYTES + 1)
    if len(data) > MAX_ARCHIVE_BYTES:
        raise FetchError(f"アーカイブが大きすぎる: {url}")
    return data


def extract_member(archive: bytes, url: str, member: str) -> bytes:
    """アーカイブから member という名前のファイルだけを取り出す（フォルダの中のものは使わない）。"""
    if url.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(archive)) as zf:
            names = [n for n in zf.namelist() if n == member]
            if len(names) != 1:
                raise FetchError(f"{member} がアーカイブにない")
            return zf.read(names[0])
    if url.endswith(".tar.gz"):
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tf:
            infos = [m for m in tf.getmembers() if m.name == member and m.isfile()]
            if len(infos) != 1:
                raise FetchError(f"{member} がアーカイブにない")
            fh = tf.extractfile(infos[0])
            if fh is None:
                raise FetchError(f"{member} を読めない")
            return fh.read()
    raise FetchError(f"対応していない形式: {url}")


def fetch(dest: Path, archive_dir: Path | None = None, lock: dict | None = None,
          key: str | None = None) -> dict[str, Path]:
    lock = lock if lock is not None else load_lock()
    key = key or platform_key()
    dest.mkdir(parents=True, exist_ok=True)
    out: dict[str, Path] = {}
    for name, spec in sorted(lock.items()):
        plat = spec.get("platforms", {}).get(key)
        if not plat:
            raise FetchError(f"{name}: この環境（{key}）用の定義がない")
        url, expected, member = plat["url"], plat["sha256"].lower(), plat["member"]
        if archive_dir:
            archive = (archive_dir / url.rsplit("/", 1)[1]).read_bytes()
        else:
            archive = download(url)
        actual = sha256(archive)
        if actual != expected:
            raise FetchError(f"{name}: SHA-256 が一致しない（期待 {expected}、実際 {actual}）")
        target = dest / member
        target.write_bytes(extract_member(archive, url, member))
        target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        out[name] = target
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--dest", required=True)
    p.add_argument("--archive-dir")
    args = p.parse_args(argv)
    try:
        got = fetch(Path(args.dest), Path(args.archive_dir) if args.archive_dir else None)
    except (FetchError, OSError, KeyError, ValueError) as exc:
        print(f"fetch_tools: {exc}", file=sys.stderr)
        return 1
    for name, path in got.items():
        print(f"{name}: {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
