"""テスト用の部品: 一時的な Git リポジトリを作り、コミットを積む。

- 一時フォルダは環境変数 GATE0_TMP があればその下に作る（サンドボックスで書ける場所を指定するため）。
- 利用者の Git 設定に依存しないように、読み込んだ時点でテストのプロセスを Git の設定から切り離す
  （_isolate_git_environment）。一時リポジトリには専用の利用者を設定し、コミットの作成者などは毎回明示する。
- 異常系の入力に、本物の認証情報や個人情報は使わない。
"""
from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

GATE0_DIR = Path(__file__).resolve().parents[1]
if str(GATE0_DIR) not in sys.path:
    sys.path.insert(0, str(GATE0_DIR))

from lib import Context  # noqa: E402

NOREPLY = "12345678+example-user@users.noreply.github.com"


def _isolate_git_environment() -> None:
    """このテストのプロセスを、開発者の Git の設定から切り離す（Hermetic Testing）。

    GitHub のランナーには、利用者の Git の設定（名前、メールアドレスなど）がない。ローカルでだけ
    設定に頼って合格するテストを作らないように、ローカルでもランナーと同じ状態で実行する。
    実際の設定ファイルは読みも書きもせず、このプロセスの環境変数だけを変える。
    - 継承された GIT_ で始まる環境変数を消す（GIT_DIR、GIT_AUTHOR_*、GIT_CONFIG_PARAMETERS など）。
      GIT_EXEC_PATH だけは Git の動作に必要なので残す。
    - GIT_CONFIG_NOSYSTEM=1 でシステムの設定を、GIT_CONFIG_GLOBAL=空のファイルでグローバルな設定
      （~/.gitconfig と XDG の設定）を読まない。
    - HOME、USERPROFILE、XDG_CONFIG_HOME を空の一時フォルダにする。設定ファイルとは別に読まれる
      利用者ごとのファイル（~/.config/git/attributes、~/.config/git/ignore など）も読まない。
    - EMAIL を消す（設定がないとき、Git が利用者のメールアドレスを推測する材料になる）。
    """
    for name in [n for n in os.environ if n.startswith("GIT_") and n != "GIT_EXEC_PATH"]:
        del os.environ[name]
    os.environ.pop("EMAIL", None)
    root = os.environ.get("GATE0_TMP") or None
    if root:
        Path(root).mkdir(parents=True, exist_ok=True)
    home = tempfile.mkdtemp(prefix="gate0-home-", dir=root)
    atexit.register(shutil.rmtree, home, True)
    empty = os.path.join(home, "gitconfig-empty")
    open(empty, "wb").close()
    os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
    os.environ["GIT_CONFIG_GLOBAL"] = empty
    os.environ["HOME"] = home
    os.environ["USERPROFILE"] = home
    os.environ["XDG_CONFIG_HOME"] = os.path.join(home, ".config")


_isolate_git_environment()


def temp_dir() -> tempfile.TemporaryDirectory:
    """一時フォルダ。GATE0_TMP があれば、その下に作る（書き込める場所が限られる環境のため）。"""
    root = os.environ.get("GATE0_TMP")
    if root:
        Path(root).mkdir(parents=True, exist_ok=True)
    return tempfile.TemporaryDirectory(dir=root)


class TempRepo:
    def __init__(self) -> None:
        self._tmp = temp_dir()
        self.path = Path(self._tmp.name)
        self.git("init", "-q", "-b", "main")
        # git config を何回も呼ぶ代わりに、設定ファイルに直接追記する（プロセスの起動を減らして速くする）
        # [user] はこの一時リポジトリ専用の利用者。merge など、commit() 以外でコミッターの情報が要る操作のため
        # （GitHub のランナーには利用者の設定がなく、ないと終了コード 128 になる）。commit() は環境変数で上書きする
        # useConfigOnly: 設定がないときに、ホスト名などからメールアドレスを推測させない（どの環境でも同じ結果にする）
        with open(self.path / ".git" / "config", "a", encoding="utf-8") as fh:
            fh.write("[core]\n\tautocrlf = false\n[commit]\n\tgpgsign = false\n"
                     f"[user]\n\tname = Example User\n\temail = {NOREPLY}\n\tuseConfigOnly = true\n")

    def cleanup(self) -> None:
        self._tmp.cleanup()

    def git(self, *args: str, env: dict | None = None) -> str:
        e = dict(os.environ)
        e.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"})
        if env:
            e.update(env)
        out = subprocess.run(
            ["git", "-C", str(self.path), *args], capture_output=True, env=e, check=True
        )
        return out.stdout.decode("utf-8", "replace").strip()

    def write(self, rel: str, content: str | bytes) -> None:
        p = self.path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            content = content.encode("utf-8")
        p.write_bytes(content)

    def remove(self, rel: str) -> None:
        self.git("rm", "-q", rel)

    def commit(
        self,
        message: str = "test",
        author_email: str = NOREPLY,
        committer_email: str | None = None,
        name: str = "Example User",
    ) -> str:
        """作業ツリーの変更をすべてコミットし、その SHA を返す。"""
        self.git("add", "-A")
        env = {
            "GIT_AUTHOR_NAME": name,
            "GIT_AUTHOR_EMAIL": author_email,
            "GIT_COMMITTER_NAME": name,
            "GIT_COMMITTER_EMAIL": committer_email or author_email,
            "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
            "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
        }
        self.git("commit", "-q", "--allow-empty", "-m", message, env=env)
        return self.git("rev-parse", "HEAD")

    def context(self, base: str | None, head: str, **kw) -> Context:
        return Context(repo=self.path, base=base, head=head, **kw)


class RepoTestCase(unittest.TestCase):
    """setUp で空のリポジトリを用意する TestCase。"""

    def setUp(self) -> None:
        self.repo = TempRepo()
        self.addCleanup(self.repo.cleanup)


def pr_event(body: str | None, number: int = 1) -> dict:
    """pull_request イベントの JSON（必要な部分だけ）。"""
    return {"pull_request": {"number": number, "body": body}}
