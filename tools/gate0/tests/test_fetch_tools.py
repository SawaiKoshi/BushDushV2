from __future__ import annotations

import hashlib
import io
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

import helpers  # noqa: F401  sys.path を設定する
from helpers import temp_dir
import fetch_tools
from fetch_tools import FetchError


def make_tar(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def make_zip(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


class FetchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = temp_dir()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.archives = self.dir / "archives"
        self.archives.mkdir()

    def lock(self, filename: str, data: bytes, member: str, sha: str | None = None) -> dict:
        (self.archives / filename).write_bytes(data)
        return {"tool": {"platforms": {"test-x": {
            "url": f"https://github.com/example/tool/releases/download/v1/{filename}",
            "sha256": sha or hashlib.sha256(data).hexdigest(),
            "member": member,
        }}}}

    def fetch(self, lock):
        return fetch_tools.fetch(self.dir / "out", archive_dir=self.archives, lock=lock, key="test-x")

    def test_tar_member_is_extracted(self):
        lock = self.lock("t.tar.gz", make_tar({"tool": b"BIN", "README": b"r"}), "tool")
        got = self.fetch(lock)
        self.assertEqual(got["tool"].read_bytes(), b"BIN")
        self.assertEqual(sorted(p.name for p in (self.dir / "out").iterdir()), ["tool"])

    def test_zip_member_is_extracted(self):
        lock = self.lock("t.zip", make_zip({"tool.exe": b"BIN"}), "tool.exe")
        self.assertEqual(self.fetch(lock)["tool"].read_bytes(), b"BIN")

    def test_checksum_mismatch_fails_and_writes_nothing(self):
        lock = self.lock("t.tar.gz", make_tar({"tool": b"BIN"}), "tool", sha="0" * 64)
        with self.assertRaises(FetchError):
            self.fetch(lock)
        self.assertFalse((self.dir / "out" / "tool").exists())

    def test_missing_member_fails(self):
        lock = self.lock("t.tar.gz", make_tar({"other": b"BIN"}), "tool")
        with self.assertRaises(FetchError):
            self.fetch(lock)

    def test_member_in_subfolder_or_traversal_is_not_used(self):
        lock = self.lock("t.tar.gz", make_tar({"../tool": b"EVIL", "x/tool": b"EVIL"}), "tool")
        with self.assertRaises(FetchError):
            self.fetch(lock)

    def test_unknown_platform_fails(self):
        lock = self.lock("t.tar.gz", make_tar({"tool": b"BIN"}), "tool")
        with self.assertRaises(FetchError):
            fetch_tools.fetch(self.dir / "out", archive_dir=self.archives, lock=lock, key="other-y")

    def test_non_github_url_is_rejected(self):
        with self.assertRaises(FetchError):
            fetch_tools.download("https://example.com/tool.tar.gz")

    def test_real_lock_file_is_well_formed(self):
        lock = fetch_tools.load_lock()
        self.assertEqual(sorted(lock), ["actionlint", "gitleaks"])
        for name, spec in lock.items():
            for key in ("linux-x86_64", "windows-x86_64"):
                plat = spec["platforms"][key]
                self.assertRegex(plat["sha256"], r"^[0-9a-f]{64}$")
                self.assertTrue(plat["url"].startswith("https://github.com/"))
                self.assertIn(spec["version"], plat["url"])


if __name__ == "__main__":
    unittest.main()
