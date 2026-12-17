@AGENTS.md

# Claude Code 向けの補足

- このリポジトリのルールの正本は AGENTS.md。このファイルには Claude Code 固有のことだけを書く。
- `.claude/settings.json` は**補助的な防御**で、セキュリティの境界ではない。
  - merge、main への直接 push、強制 push などの代表的な書き方を拒否（deny）し、通常の push、`gh` コマンド、`git -C`、`git -c`、GitHub に書き込む T3 のツールは確認（ask）にする。対象の一覧は設定ファイルそのものを見る。
  - 確認に応答できない無人実行では、ask は許可されない。PR の読み取りには T3 の PR 用ツールを使い、git はリポジトリのディレクトリに `cd` してから使う。
  - 書き方を変えたコマンドはすり抜けうる。この設定を含むコミットを checkout した作業ツリーのルートで起動したときに効く。Codex と Antigravity（T3 で別に起動したエージェント）には効かない。各層の状態は [control-layers](docs/harness/control-layers.md) にある。
  - 本当の強制は GitHub の Rulesets で行う（[ADR-0008](docs/adr/0008-github-permissions-and-gate0-first.md)）。
  - この設定を外したり弱めたりしない。変えるときはオーナーの承認を得る。
- サブエージェントや T3 に委譲するときは、[タスク契約](docs/harness/task-contract-template.md)を渡す。会話の履歴が引き継がれることを前提にしない。
- Skills の正本は `.agents/skills`。`.claude/skills` からどう参照するかは、計測してから決める。決まるまでは `.claude/skills` に何も置かない（[skills-policy](docs/harness/skills-policy.md)）。
