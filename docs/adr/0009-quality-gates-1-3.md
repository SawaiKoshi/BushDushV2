---
id: ADR-0009
title: 品質ゲート Gate 1〜3 の具体的な構成
status: proposed
date_decided: null
date_recorded: 2026-12-16
record_type: normal
owner_approval:
  decision: pending
  document: pending
supersedes: null
superseded_by: null
related: [ADR-0005, ADR-0008]
---

# ADR-0009: 品質ゲート Gate 1〜3 の具体的な構成

> **提案中です。** 採用は決まっていません。実装の前提にしないでください。

## 背景

段階的な品質ゲートの**枠組み**は、Phase 0 ですでに示されています。

- Gate 0: 静的検査、セキュリティ、設定の検査
- Gate 1: コンパイルと機能テスト
- Gate 2: 回帰、統合、性能、アセット、見た目の評価
- Gate 3: 独立したエージェントによるレビュー
- 最終確認と承認: ディレクターが品質と統合を確認し、オーナーが最終承認する（[ADR-0005](0005-owner-approval-and-diff-learning.md)）

既に決まっていることは次のとおりです。

- 独立レビューと、オーナーの最終承認（[ADR-0005](0005-owner-approval-and-diff-learning.md)）
- Gate 0 を先に導入する順序（[ADR-0008](0008-github-permissions-and-gate0-first.md)）

この ADR で提案するのは、Gate 1〜3 を**具体的にどう実装するか**です。

## 要件と制約

- 公開リポジトリで、セルフホストランナーを使わない。
- Unity のライセンス情報は、オーナーが承認した Environment の secret にだけ置く。
- 実装担当が、テスト、評価セット、閾値を書き換えて合格させることを防ぐ。
- オーナーの承認なしに、追加費用を発生させない。

## 検討した選択肢

1. GitHub がホストするランナーで GameCI を動かす（Gate 1: Unity のコンパイルと、EditMode・PlayMode のテスト）
2. ローカルで実行し、その結果を PR に貼る
3. Gate 1 を作らず、レビューだけで済ませる

## 決定

（提案。未採用）

- **Gate 1**: 選択肢 1 を使う。
  - オーナーの承認が必要な Environment を経由して実行する。
  - エディタのバージョンは 6000.3.28f1 に合わせる。
- **Gate 2**: ゲームの仕様と、実測したベースラインが固まってから設計する。
- **Gate 3**: [independent-review](../harness/independent-review.md) の手順を使う。結果は PR の「10. 独立レビューの結果」に残す。
- 評価の閾値とテストの設定は、PR のブランチからではなく、**ベースブランチ（main）から読む**。

## 採用理由と不採用理由

（提案段階）

- 1 の理由: 実行環境を再現でき、記録も残る。
- 2 を採らない理由: 結果を改ざんしたり、取り違えたりできてしまう。
- 3 を採らない理由: コンパイルの失敗や仕様の後退を、機械的に止められない。

## トレードオフ

- 利点: 機械的に保証できる範囲が広がる。
- 欠点: CI の実行時間と、ライセンスの設定に手間がかかる。公開リポジトリなら無料の範囲に収まる見込みだが、確認が必要（推測）。

## 根拠

- Phase 0 で示されたゲートの枠組み。
- Phase 3A の調査: GameCI の現行イメージ（第 4 世代）を使うには、設定で `containerRegistryImageVersion: '4'` を指定する必要がある。出典は [GameCI Test runner](https://game.ci/docs/github/test-runner/#containerregistryimageversion)。設定の項目があり、既定値が `"3"` であることは、Phase 4A 追補の独立レビューで確認した。第 4 世代のイメージと、使う Unity のバージョンの組み合わせは未確認。

## 影響

（採用された場合）

- PR ごとに Unity の CI が走るので、merge までの時間が延びる。
- Unity のライセンスを secret として登録し、Environment の承認者をオーナーにする必要がある。
- テストを追加することが、ゲーム機能の受け入れ条件になる。

## 再検討の条件

- Gate 0 を導入して動作を確かめた後に、この ADR を判断する。

## 未決事項

- Gate 1〜3 の具体的な構成すべて（上の「決定」の内容）。
- Gate 2 の評価項目と閾値。
- 閾値をベースブランチから読む方法。`pull_request` で起動すると PR 側のワークフローが動き、`pull_request_target` では secret が信頼できないコードにさらされる危険がある。`.github/` の変更をオーナーのレビューで守ることと合わせて決める。
- fork からの PR と、信頼できないコードの扱い。secret が要らない検査と、審査済みのコードだけを対象にする Unity の CI を分けるか。Environment の自己承認の禁止と、管理者によるバイパスの設定も検証する。
