---
id: ADR-0003
title: Unity 6000.4 の試作をアーカイブ用ブランチとタグで保全する
status: accepted
date_decided: 2026-12-16
date_recorded: 2026-12-16
record_type: retroactive
owner_approval:
  decision: approved 2026-12-16
  document: pending
supersedes: null
superseded_by: null
related: [ADR-0002, ADR-0004, ADR-0007]
---

# ADR-0003: Unity 6000.4 の試作をアーカイブ用ブランチとタグで保全する

## 背景

新規プロジェクトへ移行するので（[ADR-0002](0002-unity-6000-3-lts-new-project.md)）、既存の試作を参照できる形で残す必要があります。試作には、コミットされていない変更と、まだ追跡されていないファイルがありました。

- 変更済み: シーン、`manifest.json`、`packages-lock.json`、`TagManager.asset`
- 未追跡: `DishDetector.cs` とその `.meta`、外部 Skills 一式

## 要件と制約

- 元の作業ツリーとインデックスを変えない。未コミットのファイルも未追跡のファイルも失わない。
- 変更を「ゲーム本体」「ツール」「外部 Skills」「自動生成」に分ける。
- 外部 Skills は、ライセンスと再配布の条件が確認できるまで、公開リポジトリに push しない（[ADR-0007](0007-skills-single-source-and-license-gate.md)）。
- このフェーズ（Phase 4A）では push しない。

## 検討した選択肢

1. 作業ツリーで `git add` と `git commit` をする
2. `git stash` で退避する
3. 一時インデックス（`GIT_INDEX_FILE`）と `git commit-tree` でコミットを作り、ブランチとタグを作る
4. ZIP のバックアップだけで済ませる

## 決定

選択肢 3 を採用する。試作のコミット `5963de4` の上に、次のコミットを積む。

| コミット | 区分 | 内容 |
|---|---|---|
| `7d13e8a` | ゲーム本体 | `DishDetector.cs`、`Prototype01.unity`、`TagManager.asset`（Dish レイヤー） |
| `62890f0` | ツール | `manifest.json`（`com.unity.pipeline` 0.10.0-exp.1） |
| `18aa3a8` | 自動生成 | `packages-lock.json`、`DishDetector.cs.meta` |
| `346c8d5` | 外部 Skills | `.agents/skills`（33 件、237 ファイル） |

上の SHA は、ローカルのリポジトリのものである（まだ push していない）。push の前に作り直した場合は変わる（未決事項）。

- ブランチ `archive/proto-unity6000.4` → `18aa3a8`（外部 Skills を含まない。push の候補）
- 注釈つきタグ `archive/proto-unity6000.4-2026-12-16` → `18aa3a8`
- ブランチ `local-only/proto-unity6000.4-external-skills` → `346c8d5`（ローカル専用。push 禁止）

外部 Skills のコミットは、既存の作業状態を失わないための**保全上の例外**である。今後、確認していない外部 Skills を導入してよいという意味ではない（[skills-policy](../harness/skills-policy.md)）。

## 採用理由と不採用理由

- 3 を採用した理由: 作業ツリーにも本物のインデックスにも触れずに、区分ごとのコミットを作れる。
- 1 を採らない理由: 元プロジェクトのインデックスと状態が変わる。
- 2 を採らない理由: 作業ツリーが変わる。stash はブランチやタグのように見つけやすくない。
- 4 を採らない理由: Git で差分を比べられない。ZIP は、[ADR-0004](0004-google-drive-for-backups-and-records.md) の検証済みバックアップとして別に保持している。

## トレードオフ

- 利点: 元の状態がそのまま残る。区分ごとに差分を読める。外部 Skills を、公開してよい部分から切り離せる。
- 欠点:
  - 途中のコミット（`7d13e8a` と `62890f0`）は `.meta` がそろっておらず、それ単体では Unity で正しく開けない。
  - 保全が目的なので、通常のコミット規則（新しいファイルとその `.meta` を同じコミットにする）の例外になっている。
  - `TagManager.asset` は、Dish レイヤーの追加と、エディタによる自動変換が 1 つのファイルに混ざっている。

## 根拠

### 当時の根拠

- オーナーの指示（Phase 4A）: 元の作業状態を変えず、4 つの区分に分け、ローカルで作成するところまで。
- 検証済みのバックアップ（Phase 3B-1）があることが前提。
- 選択肢 3 なら作業ツリーとインデックスに触れないことは、Git の仕様（`GIT_INDEX_FILE` と `commit-tree`）から分かっていた。

### 事後の知見

- 作成の前後で、元プロジェクトの次の 2 つの SHA-256 が一致した。
  - `.git/index`
  - `git status --porcelain=v1 --untracked-files=all` の出力（243 行）
- `346c8d5` のツリーは、作業ツリーの全内容（無視されたファイルを除く）から作ったツリーと一致した。
- 作業のために worktree を作ったとき、`sparse-checkout` の初期化によって、元リポジトリの `.git/config` に `extensions.worktreeConfig` が一時的に追加された。sparse checkout をやめて設定を削除し、バックアップ時点の `.git/config` とバイト単位で一致することを確認した。

## 影響

- これらのブランチを push する前に、オーナーの承認を得る。`local-only/` で始まるブランチは push しない。
- 試作を見るときは、タグを checkout した別の worktree を使う。

## 再検討の条件

- 外部 Skills のライセンスと再配布の条件が確認できたとき。`local-only` ブランチの扱いを見直す。
- 新規プロジェクトへの移行が終わり、試作を参照する必要がなくなったとき。

## 未決事項

- `archive/` のブランチとタグを、いつリモートに push するか（オーナーの判断待ち）。
- アーカイブのコミットの作成者とコミッター、タグのタガーは、noreply アドレスではない。[ADR-0008](0008-github-permissions-and-gate0-first.md) の規則に合わないので、このままでは push しない。noreply で作り直すかどうか、その時期をオーナーが判断する（作り直すと SHA が変わる）。
