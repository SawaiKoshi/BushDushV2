---
id: ADR-0008
title: GitHub の権限を最小にし、Gate 0 を Rulesets より先に導入する
status: accepted
date_decided: 2026-12-16
date_recorded: 2026-12-16
record_type: retroactive
owner_approval:
  decision: approved 2026-12-16
  document: pending
supersedes: null
superseded_by: null
related: [ADR-0005, ADR-0009]
---

# ADR-0008: GitHub の権限を最小にし、Gate 0 を Rulesets より先に導入する

## 背景

エージェントが GitHub を操作するときの認証と権限を、オーナー個人のものから分けて管理する必要があります。分けていない構成では、エージェントが CI の設定や保護ルールを変えて自分の変更を合格させることができてしまい、最小権限の原則にも反します。

## 要件と制約

- 他のプロジェクトの GitHub 認証と、グローバルの GitHub 認証は、当面変更しない。
- 公開リポジトリで、セルフホストランナーを使わない（外部の PR からコードを実行されるおそれがあるため）。
- 動作を確かめていないチェックを、必須にしない。

## 検討した選択肢

1. 今の個人の認証のまま運用する
2. 最小の権限を持つ GitHub App をエージェント用に作る
3. 保護ルール（Rulesets）を先に必須にし、CI を後から作る
4. Gate 0（静的検査）を作って動作を確かめてから、Rulesets で必須にする

## 決定

- 選択肢 2 と 4 を採用する。
- GitHub App は、必要最小限の権限で作る。作るのは、オーナーが承認した後のフェーズ。
- Gate 0 を実装して検証してから、Rulesets で必須のチェックにする。
- セルフホストランナーは使わない。

## 採用理由と不採用理由

- 2 を採用した理由: エージェントの権限を、オーナーの権限から切り離せる。
- 4 を採用した理由: 壊れたチェックを必須にすると、すべての PR が止まってしまう。
- 1 を採らない理由: エージェントが、保護設定やワークフローを変えられてしまう。
- 3 を採らない理由: 確かめていないチェックのせいで、開発が止まるおそれがある。

## トレードオフ

- 利点: 権限が分離され、信頼の境界がはっきりする。チェックを段階的に導入できる。
- 欠点:
  - App の作成と鍵の管理に手間がかかる。
  - Rulesets を有効にするまでは、`.claude/settings.json`（Claude Code だけに効く補助的な防御）と、運用で守るしかない。

## 根拠

### 当時の根拠

- Phase 0 で、認証と、リポジトリの保護設定の構成を調査した。
- 判断の内容は、オーナーの指示による（Phase 3A と Phase 3B-1）。

### 事後の知見

- GitHub では、PR の作成者は自分の PR を承認できない。また、CODEOWNERS を置くだけでは、レビューは必須にならない（[必須レビュー](https://docs.github.com/en/pull-requests/how-tos/review-pull-requests/approving-a-pull-request-with-required-reviews)、[CODEOWNERS](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners)）。
  - そのため、オーナーの承認を GitHub 上で必須にするには、PR をオーナー以外の主体（GitHub App など）が作る必要がある。
- Claude Code の権限ルールは、コマンドの書き方に依存する。公式ドキュメントでも、セキュリティの境界ではないとされている（[permissions](https://code.claude.com/docs/en/permissions)）。
- レビューを必須にするだけでは、merge できる主体をオーナーに限れない。GitHub App が `Contents: write` を持つと、承認済みの PR を merge する API も使える（[merge API](https://docs.github.com/en/rest/pulls/pulls#merge-a-pull-request)）。main を更新できる主体を限定するルールを、必須レビューとは別に組む必要がある（Phase 4A 追補の独立レビューによる）。
- Phase 4A 追補で、オーナーは、公開用のコミットを GitHub の noreply アドレスで作るよう指示した。
- GitHub App を入れるまでは、エージェントもオーナーの GitHub の認証で操作する。そのため、PR へのコメントが、オーナー本人のものかエージェントのものかを、GitHub 上では区別できない。
- PR を作る権限（`Pull requests: write`）で、PR のレビュー（Approve を含む）もできる。App の権限だけでは Approve を防げず、オーナーの承認を必須にするには CODEOWNERS と Rulesets が要る。
- GitHub App を導入するだけでは、権限の分離にならない場合がある。エージェントが、同じ PC にあるオーナーの GitHub の認証にアクセスできるなら、App の権限を絞っても、エージェントはオーナーの権限で操作できる（Phase 4A-9 のオーナーの指示による）。

> 次の項目は、判断を承認した後に、Phase 4A 追補のレビューを受けて加えたものです。この「事後の知見」の、merge の主体、noreply の指示、認証の区別、Approve の権限の 4 項目。「影響」の、Gate 0 の候補のうちメールアドレスと ADR へのリンクの検査、noreply の項目、承認の記録の項目。オーナーの承認は、この文書の確認（`owner_approval.document`）で行います。確認されるまでは、ディレクターからの提案として扱います。

## 影響

- Gate 0 の候補は次のとおり。
  - actionlint
  - gitleaks
  - `.meta` の整合性の検査
  - ファイルサイズと LFS の検査
  - ADR の YAML と一覧の検査
  - PR テンプレートの見出しと本文の検査（本文を編集したときにも、再び検査する）
  - コミットの作成者とコミッター、タグのタガーのメールアドレスが noreply であることの検査
  - PR の「8. 関連する ADR」に書かれた ADR のパスや URL が存在するかの検査（ADR が不要な PR は「なし」と書く）
- 公開リポジトリに push するコミットの作成者とコミッター、注釈つきタグのタガーは、GitHub の noreply アドレスにする（Phase 4A 追補のオーナー指示）。push の前にディレクターが確かめる。Gate 0 は push の後の二重の確認で、push の前の確認の代わりにはならない（CI が動くのは公開した後なので）。
- 将来は、Rulesets と CODEOWNERS で、オーナーのレビューを必須にする。
- GitHub App を導入するまでは、オーナーの承認を、オーナーによる merge と、オーナーの承認の指示を残した非公開の記録で記録する。PR へのコメントは補助にとどめる（[stop-and-approval](../harness/stop-and-approval.md)）。

## 再検討の条件

- GitHub のプランや機能（Rulesets、App の権限の種類）が変わったとき。
- リポジトリを非公開にすると判断したとき。

## 未決事項

- GitHub App を、開発用とレビュー用の 2 つに分けるか（提案中）。→ [ADR-0010](0010-agents-submit-prs-via-github-app.md) で、1 つにすると決定した。
- Rulesets の細かい設定（バイパスを許可する対象など）。→ [ADR-0010](0010-agents-submit-prs-via-github-app.md) で決定した。
- `.gitattributes` と Git LFS の設定（Unity 移行の PR で扱う）。
- noreply アドレスを使うための設定の方法（リポジトリの設定にするか、など。グローバルな設定は変えない）。
- 既に公開されているコミット（`5963de4`）に記録された、noreply ではないメールアドレスをどう扱うか（オーナーの判断待ち。履歴を書き換える場合は、既存の SHA が変わる）。
- main を更新できる主体をオーナーに限るルールの構成と、その検証。確かめること: App は作業ブランチへの push と PR の作成ができ、main の更新と merge はできない。オーナーも、必須のチェックに失敗した PR を通常の方法では merge できない。→ 構成は [ADR-0010](0010-agents-submit-prs-via-github-app.md) で決定した。検証の結果は [control-layers](../harness/control-layers.md) の「GitHub の権限分離の方針」にある。

> 次の追補は、Phase 4A-5〜4A-9 で加えたものです。上の未決事項の記述は、判断の経緯として残しています。この追補と、「事後の知見」の GitHub App の項目は、オーナーの文書の確認（`owner_approval.document`）を待っています。

- 上の未決事項のうち、noreply アドレスの設定の方法と、`5963de4` に記録されたメールアドレスの扱いは、2026-12-17 にオーナーが決定した。内容は [ADR の README](README.md) の「承認済みで、起票を持ち越している判断」にあり、正式な ADR は後続の PR で起票する。
- 権限の分離ができたかどうかは、App の導入だけで判断しない。次の 4 つをまとめて検証する方針とする（Phase 4A-9 のオーナーの指示）。手順は [control-layers](../harness/control-layers.md) の「GitHub の権限分離の方針」にある。
  1. エージェントの実行環境から、オーナーの認証情報へのアクセス経路
  2. App の権限
  3. Rulesets
  4. main を更新できる主体
