"""外部ツールを使うテストのための部品。

- 環境変数 GATE0_TOOLS_DIR に、fetch_tools.py で取得したツールのフォルダを指定する。
- 環境変数 GATE0_REQUIRE_TOOLS=1 のとき（CI）、ツールがなければテストを失敗させる（飛ばさない）。
"""
from __future__ import annotations

import os
import unittest
from pathlib import Path


def tools_dir(test: unittest.TestCase, name: str) -> Path:
    d = os.environ.get("GATE0_TOOLS_DIR")
    path = Path(d) if d else None
    if path and any((path / n).is_file() for n in (name, name + ".exe")):
        return path
    if os.environ.get("GATE0_REQUIRE_TOOLS") == "1":
        test.fail(f"{name} が GATE0_TOOLS_DIR にない（GATE0_REQUIRE_TOOLS=1）")
    test.skipTest(f"{name} がない（GATE0_TOOLS_DIR を指定すると実行する）")
    raise AssertionError("unreachable")
