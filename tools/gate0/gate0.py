"""Gate 0 のランナー: すべての検査を実行し、結果をまとめる。

使い方（ローカル）:
    python tools/gate0/gate0.py --base origin/main --head HEAD
CI では .github/workflows/gate0.yml から --mode ci で呼ばれる。

終了コード:
    0  すべて PASS（local では SKIP も許す）
    1  FAIL か ERROR がある（ci では SKIP も含む）
    2  引数や入力が不正で、検査を始められなかった
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from lib import CheckResult, Context, GitError, Status, is_full_sha, load_event  # noqa: E402

# 実行する検査（順番も固定）。G0-8 は自己テストなので、ここではなく unittest で実行する。
CHECKS: list[tuple[str, str]] = [
    ("G0-1", "checks.workflows"),
    ("G0-2", "checks.secrets"),
    ("G0-3", "checks.identity"),
    ("G0-4", "checks.unity_meta"),
    ("G0-5", "checks.file_size"),
    ("G0-6", "checks.adr"),
    ("G0-7", "checks.pr_body"),
    ("G0-9", "checks.links"),
    ("G0-10", "checks.gate_change"),
]


def run_one(module_name: str, ctx: Context) -> CheckResult:
    """1 つの検査を実行する。例外や不正な戻り値は ERROR にする（合格にしない）。"""
    try:
        module = importlib.import_module(module_name)
        result = module.run(ctx)
    except GitError as exc:
        return CheckResult.error(str(exc))
    except Exception as exc:  # noqa: BLE001  想定外の失敗も ERROR として報告する
        return CheckResult.error(f"{type(exc).__name__}: {exc}")
    if not isinstance(result, CheckResult) or not isinstance(result.status, Status):
        return CheckResult.error("検査が CheckResult を返さなかった")
    return result


def is_blocking(result: CheckResult, mode: str) -> bool:
    if result.status in (Status.FAIL, Status.ERROR):
        return True
    if result.status is Status.SKIP and mode == "ci":
        return True
    return result.status is not Status.PASS and result.status is not Status.SKIP


def run_all(ctx: Context, only: set[str] | None = None) -> tuple[dict[str, CheckResult], bool]:
    results: dict[str, CheckResult] = {}
    for check_id, module_name in CHECKS:
        if only and check_id not in only:
            continue
        results[check_id] = run_one(module_name, ctx)
    ok = bool(results) and not any(is_blocking(r, ctx.mode) for r in results.values())
    return results, ok


def safe(value: object) -> str:
    """出力用に、制御文字（改行を含む）を \\xNN の形にする。

    パスやツールのメッセージは PR の側が決められる。改行をそのまま出すと、ログの行頭に
    ::error:: などの GitHub Actions のワークフローコマンドを書き込めてしまう。
    """
    out = []
    for ch in str(value):
        code = ord(ch)
        if code < 0x20 or code == 0x7F or 0x80 <= code < 0xA0 or code in (0x2028, 0x2029):
            out.append(f"\\x{code:02x}" if code < 0x100 else f"\\u{code:04x}")
        else:
            out.append(ch)
    return "".join(out)


def render_text(results: dict[str, CheckResult], ok: bool) -> str:
    lines = []
    for check_id, r in results.items():
        lines.append(f"[{r.status.value:5}] {check_id}  {safe(r.note)}".rstrip())
        for f in r.findings:
            loc = f"{f.path}:{f.line}" if f.line else f.path
            lines.append(f"         - {safe(loc)}: {safe(f.message)}")
    lines.append("gate0: " + ("PASS" if ok else "FAIL"))
    return "\n".join(lines)


def render_markdown(results: dict[str, CheckResult], ok: bool, ctx: Context) -> str:
    lines = [
        f"## Gate 0: {'PASS' if ok else 'FAIL'}",
        "",
        f"- base: `{ctx.base}`",
        f"- head: `{ctx.head}`",
        "",
        "| 検査 | 結果 | 件数 | 補足 |",
        "|---|---|---|---|",
    ]
    for check_id, r in results.items():
        note = safe(r.note).replace("|", "\\|").replace("<", "&lt;")
        lines.append(f"| {check_id} | {r.status.value} | {len(r.findings)} | {note} |")
    return "\n".join(lines) + "\n"


def to_json(results: dict[str, CheckResult], ok: bool, ctx: Context) -> str:
    data = {
        "base": ctx.base,
        "head": ctx.head,
        "mode": ctx.mode,
        "ok": ok,
        "checks": {k: v.to_dict() for k, v in results.items()},
    }
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)


def build_context(args: argparse.Namespace) -> Context:
    probe = Context(repo=Path(args.repo).resolve(), head="HEAD")
    head = probe.git("rev-parse", "--verify", f"{args.head}^{{commit}}").strip()
    base = None
    if args.base:
        base = probe.git("rev-parse", "--verify", f"{args.base}^{{commit}}").strip()
    if args.mode == "ci" and not (is_full_sha(head) and is_full_sha(base)):
        raise GitError("ci では base と head の両方が必要")
    return Context(
        repo=probe.repo,
        head=head,
        base=base,
        mode=args.mode,
        event=load_event(args.event),
        tools_dir=Path(args.tools_dir).resolve() if args.tools_dir else None,
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="BushDush Gate 0")
    p.add_argument("--repo", default=".")
    p.add_argument("--head", default="HEAD")
    p.add_argument("--base")
    p.add_argument("--mode", choices=["local", "ci"], default="local")
    p.add_argument("--event", help="pull_request イベントの JSON ファイル")
    p.add_argument("--tools-dir", help="actionlint と gitleaks を置いたフォルダ")
    p.add_argument("--only", help="実行する検査（例: G0-3,G0-6）")
    p.add_argument("--json", help="結果を JSON で書き出すパス")
    args = p.parse_args(argv)

    try:
        ctx = build_context(args)
    except (GitError, ValueError, OSError) as exc:
        print(f"gate0: 入力が不正: {exc}", file=sys.stderr)
        return 2

    only = {s.strip() for s in args.only.split(",")} if args.only else None
    if only and args.mode == "ci":
        print("gate0: ci では --only を使えない（一部の検査だけで合格にしないため）", file=sys.stderr)
        return 2
    results, ok = run_all(ctx, only)
    print(render_text(results, ok))
    if args.json:
        Path(args.json).write_text(to_json(results, ok, ctx) + "\n", encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(render_markdown(results, ok, ctx))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
