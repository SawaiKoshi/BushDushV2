---
id: ADR-0011
title: ゲーム体験の知識は独自の Skill 1 つにまとめ、公開できる素材だけを使う
status: accepted
date_decided: 2026-12-30
date_recorded: 2026-12-30
record_type: normal
owner_approval:
  decision: approved 2026-12-30
  document: pending
supersedes: null
superseded_by: null
related: [ADR-0005, ADR-0006, ADR-0007, ADR-0009]
---

# ADR-0011: ゲーム体験の知識は独自の Skill 1 つにまとめ、公開できる素材だけを使う

## 背景

ゲームの面白さ、操作感、演出、難易度を設計する力を高めるために、外部の Skill、ゲームデザインの考え方、参考サイト、無料の素材を導入する案がありました。一方で、ゲームの試作は、まだ初回の試遊をしていません。知識や道具を増やしすぎると、読む量と管理の手間が増え、ゲームの開発が遅れます。

## 要件と制約

- 詳しい知識は、必要なときだけ読めること。いつも読み込む量を抑えること。
- Claude Code、Codex、Antigravity が、同じ内容を使えること。同じ内容を複数のファイルに書かないこと。
- 公開リポジトリに、再配布の許可がないものを入れないこと。
- 面白さと操作感を、AI だけの判断で合格にしないこと。
- 数値を、固定された正解として扱わないこと。
- 品質ゲート、GitHub の設定、認証は、この判断では変えない。

## 検討した選択肢

1. 外部のゲームデザインの Skill を導入する
2. 独自の Skill を 3 つ作る（操作感、ゲームデザイン、素材の方針）
3. 独自の Skill を 1 つ作り、素材の方針は harness 文書にする
4. 何もしない

素材については、次を比べた。

- (a) 公開リポジトリに置ける素材だけを使う
- (b) 公開できない素材も使い、非公開の場所で管理する

## 決定

- 選択肢 3 を採用する。
  - Skill は `.agents/skills/bushdush-game-experience/`。`SKILL.md` は手順と案内だけにし、詳しい知識は `references/` に分ける。
  - 素材の方針は [asset-policy](../harness/asset-policy.md) に書く。
  - 入口は `AGENTS.md` に書く。Claude Code 用のコピーやリンクは作らない。
- 素材は (a) を採用する。(b) は、非公開の素材の管理環境を整えたときに再検討する。
- 面白さと操作感の合格は、オーナーの試遊だけで決める。
- 個々のメカニクスは、Skill に候補として記録する。**候補に書かれていることは、仕様の決定ではない。** 「皿の重ね持ち」も候補にとどめる。

## 採用理由と不採用理由

- 3 を採用した理由: 操作感とゲームデザインは、「試遊して直す」同じ作業の中で使う。1 つにまとめれば、案内の重複がなくなる。素材の扱いは手順ではなく守るべき条件なので、文書と検査で守るほうが合う（[skills-policy](../harness/skills-policy.md) の「BushDush 専用の Skills」）。
- 1 を採らない理由: 候補の 1 つには、ライセンスの表示がなかった。別の候補には CC BY 4.0 の表示があったが、元になった動画の権利は対象外と書かれていた。
- 2 を採らない理由: いつも読み込まれる説明が 3 つに増え、同じ場面で複数の Skill を読むことになる。
- 4 を採らない理由: 判断の基準が作業ごとに変わり、試遊の結果も積み重ならない。
- (b) を今は採らない理由: 管理する場所、認証、誤って公開しないための検査が必要になる。いまの作風では、そこまでして使いたい素材がない。

## トレードオフ

- 利点: いつも読む量が少ない。知識を、将来の作業でも同じ場所から使える。公開してはいけないものを、公開する危険が減る。
- 欠点、受け入れたリスク: 選べる素材が減る。Claude Code は `.agents/skills` を自動では見つけないので、`AGENTS.md` の案内に従って読む必要がある。案内を読み飛ばすと、Skill は使われない。

## 根拠

2026-12-30 に確認したこと。

- [luisMDev/game-mechanics-skill](https://github.com/luisMDev/game-mechanics-skill): ライセンスのファイルがなく、GitHub API の `license` も null だった。README に、非公式な文字起こしであり、元の内容の権利は作者にあると書かれていた。
- [kociden/sakurai-skill](https://github.com/kociden/sakurai-skill): [ADR-0007](0007-skills-single-source-and-license-gate.md) の時点ではライセンスの表示がなかったが、文章に CC BY 4.0 が付いた。元の動画と字幕の権利は含まないと、README に書かれている。
- [Megascans の無料化の発表](https://quixel.com/news/update-megascans-are-going-free-again)（2026-11-05）と、[Fab の規約の要約](https://www.fab.com/eula): 単体での再配布は、無料でも認められていない。規約の全文は確認できていない。
- Skill の探索場所: Codex は `.agents/skills` を読む（[公式文書](https://learn.chatgpt.com/docs/build-skills)）。Antigravity も同じ（[公式文書](https://antigravity.google/docs/skills)）。Claude Code の[公式文書](https://code.claude.com/docs/en/skills)で、プロジェクトの場所として書かれているのは `.claude/skills` だけだった。
- 推測: Skill を 1 つにすると、3 つに分けるより、いつも読み込む量が少ない。実測はしていない。

## 影響

- `AGENTS.md`、[skills-policy](../harness/skills-policy.md)、[independent-review](../harness/independent-review.md) に、案内と観点を加える。
- ゲーム体験に関わる PR には、試遊の結果を書く。
- 最初の素材を加える PR で、素材の台帳を作る。
- ゲームのコードと、初回の試遊で比べる試作は変えない。

## 再検討の条件

- エージェントが Skill を読まずに作業することが、2 回以上あったとき。
- 参照の文書が大きくなり、必要な部分だけを読めなくなったとき。
- 非公開の素材の管理環境を整えるとき。
- 公開できる素材だけでは、目指す見た目に届かないと分かったとき。

## 未決事項

- 素材の台帳を自動で検査する方法。品質ゲートの変更なので、別に承認を得る。
- 非公開の素材の管理環境。
- Claude Code から Skill を自動で見つけられるようにする方法（[ADR-0007](0007-skills-single-source-and-license-gate.md) の未決事項）。
- どのメカニクスを採用するか。
