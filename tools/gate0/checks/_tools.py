"""外部ツールの場所を探す（G0-1、G0-2 で使う）。"""
from __future__ import annotations

import os
from pathlib import Path

from lib import Context


def find_tool(ctx: Context, name: str) -> Path | None:
    if not ctx.tools_dir:
        return None
    for candidate in (name, name + ".exe"):
        p = ctx.tools_dir / candidate
        if p.is_file():
            return p
    return None


def clean_env() -> dict:
    """ツールに渡す環境変数。設定の差し替えに使える変数を取り除く。"""
    env = dict(os.environ)
    for key in ("GITLEAKS_CONFIG", "GITLEAKS_CONFIG_TOML"):
        env.pop(key, None)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env
