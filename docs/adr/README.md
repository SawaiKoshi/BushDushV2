# ADR（Architecture Decision Record）

重要な設計判断を「なぜそう決めたか」とともに残す記録です。採用の理由は [ADR-0001](0001-record-decisions-with-adr.md) にあります。

## いつ書くか

次のどれかに当たるときに書きます。

- 後から変えにくい判断、または影響が広い判断（エンジンのバージョン、アーキテクチャ、データ形式、権限、CI、外部依存など）
- 複数の選択肢を比べて選んだ判断
- 開発の進め方のルールを変えるとき

小さな実装上の選択は ADR にせず、PR の「6. 設計判断とその理由」に書きます。

## 状態

| status | 意味 |
|---|---|
| `proposed` | 提案中。まだ採用していないので、実装の前提にしない |
| `accepted` | 採用済み |
| `rejected` | 検討したうえで却下した。理由を残すために保存する |
| `superseded` | 新しい ADR に置き換えられた。`superseded_by` に後継の ADR を書く |
| `deprecated` | 後継のないまま廃止した |

- **オーナーの承認**は、状態とは別に 2 つ記録します。
  - `owner_approval.decision`: 判断そのものへの承認
  - `owner_approval.document`: この文書の記述内容への確認
- 値の書き方は `pending`、`approved YYYY-MM-DD`、`rejected YYYY-MM-DD`、`reviewed YYYY-MM-DD` のどれかに統一します。
- 判断をオーナーが承認していなければ、`accepted` にしません。
- 決まっていないことは「未決事項」に書き、採用済みのように書きません。

## 新しい判断と実装の順番

- **影響の大きい判断**: 先に `proposed` の ADR だけの PR を出し、オーナーの承認を得て `accepted` にしてから実装します。
- **小さな判断**: 実装の PR に、`proposed` の ADR を同梱してもかまいません。
  1. オーナーが判断を承認したら、ディレクターが ADR を `accepted` に更新してコミットします。
  2. オーナーは、その最終 SHA を確認してから merge します（[stop-and-approval](../harness/stop-and-approval.md) の「SHA の一致の確認」）。
- `accepted` に更新するときは、`status`、`date_decided`、`owner_approval.decision`、下の一覧、本文の「提案中」の表示を、同じコミットでまとめて更新します。

## 文書の確認（`owner_approval.document`）

`document` は、ADR の記述内容をオーナーが確認したかどうかを表します。判断の承認（`decision`）とは別に、次の順で更新します。

1. オーナーが ADR の記述を読み、確認したことをディレクターに伝える。
2. ディレクターは、確認された ADR の `owner_approval.document` を `reviewed YYYY-MM-DD` に変えるコミットを、ローカルで作る。変えてよいのは、その項目と、承認の後の追補に付けた「確認されるまでは提案」という注記（harness 文書に付けた同じ注記を含む）だけ。機械的な変更として扱い、複数の ADR をまとめてよい。
3. 差分がそれだけであることを、別のエージェントが確かめる（軽いレビュー）。
4. その後は [stop-and-approval](../harness/stop-and-approval.md) の「PR までの流れ」に従う（push の承認、PR、SHA の一致の確認、オーナーによる merge）。

記述に直すところがあれば、先に直してから確認を受けます。

## 書き方のルール

1. ファイル名は `NNNN-短い英語の説明.md`（4 桁の連番）。番号は再利用しない。
2. [template.md](template.md) をコピーして書く。先頭の YAML と `##` の見出しは CI で検査する予定なので、キー名と見出しを変えない。該当がない節には「なし」と書く。
3. `accepted` になった ADR の本文は、判断の内容を変えるような書き換えをしない。判断を変えるときは新しい ADR を書き、古い ADR は `superseded` にして、相互にリンクする。
   - 次の変更は許可する: 誤字の修正、リンクの追加、YAML の `status`・`superseded_by`・`owner_approval` の更新。
   - `owner_approval.document` が `pending` の間は、判断を変えない範囲で、事実の誤りや記述の不足を直してよい（独立レビューの反映など）。
4. **遡及記録**（判断の後で書いた ADR）は `record_type: retroactive` にする。根拠の節を「当時の根拠」と「事後の知見」に分けて書き、後から分かったことを当時の理由のように書かない。
5. 根拠には、出典（URL）または計測の方法と結果を書く。推測には「推測」と書く。
6. 公開リポジトリに置く前提で書く。認証情報、非公開資料の内容、個人情報、ローカルの絶対パス、機密性のあるログ、まだ対策していない弱点の詳細は書かない。

## フェーズ名

ADR の中で使うフェーズ名です。すべて 2026-12-16 に実施しました。番号はオーナーの指示に合わせています。Phase 1 と Phase 2 という名前の作業はありません。

| フェーズ | 内容 |
|---|---|
| Phase 0 | 現状調査（読み取りのみ） |
| Phase 3A | 技術選定と実行計画 |
| Phase 3B-1 | 移行前のフルバックアップ |
| Phase 3B-2 | ストレージ整理と、運用方針（ADR、PR、学習）の決定 |
| Phase 4A | 試作のアーカイブと、このハーネスの構築 |
| Phase 4A 追補 | 公開の準備（公開用のコミット、3 者による独立レビュー） |

## 一覧

| ADR | タイトル | 状態 | 判断の承認 |
|---|---|---|---|
| [0001](0001-record-decisions-with-adr.md) | 設計判断を ADR で記録する | accepted | approved 2026-12-16 |
| [0002](0002-unity-6000-3-lts-new-project.md) | Unity 6000.3 LTS の新規プロジェクトへ移行する | accepted | approved 2026-12-16 |
| [0003](0003-archive-6000-4-prototype.md) | Unity 6000.4 の試作をアーカイブ用ブランチとタグで保全する | accepted | approved 2026-12-16 |
| [0004](0004-google-drive-for-backups-and-records.md) | バックアップと作業記録を Google Drive に保管する | accepted | approved 2026-12-16 |
| [0005](0005-owner-approval-and-diff-learning.md) | オーナー承認フローと Git 差分による技術学習 | accepted | approved 2026-12-16 |
| [0006](0006-multi-agent-organization.md) | T3 Code 上のマルチエージェント体制と、実装・検証の分離 | accepted | approved 2026-12-16 |
| [0007](0007-skills-single-source-and-license-gate.md) | Skills の正本を一本化し、外部 Skills の導入にライセンス確認を必須にする | accepted | approved 2026-12-16 |
| [0008](0008-github-permissions-and-gate0-first.md) | GitHub の権限を最小にし、Gate 0 を Rulesets より先に導入する | accepted | approved 2026-12-16 |
| [0009](0009-quality-gates-1-3.md) | 品質ゲート Gate 1〜3 の具体的な構成 | proposed | pending |

- 「判断の承認」は、各 ADR の `owner_approval.decision` と同じ値です。
- ADR の記述そのものは、オーナーが確認するまで `document: pending` です。更新の手順は上の「文書の確認」にあります。
- この一覧と各 ADR の YAML が一致しているかは、将来 Gate 0 で検査します。
