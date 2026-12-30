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
4. その後は [stop-and-approval](../harness/stop-and-approval.md) の「PR までの流れ」に従う（PR、SHA の一致の確認、オーナーによる承認と merge）。

記述に直すところがあれば、先に直してから確認を受けます。

- **設計判断への賛同と、文書の記述の確認は別のものです。** オーナーが設計方針や全体の構成に賛同しても、それは `owner_approval.decision` に関わる意思表示で、`owner_approval.document` の確認ではありません。
- `document` を `reviewed` にするのは、オーナーが ADR ごとに記述を確認したと明示したときだけです。まとめて賛同を示す指示だけで、すべての ADR を `reviewed` にしません。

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

ADR の中で使うフェーズ名です。番号はオーナーの指示に合わせています。Phase 1 と Phase 2 という名前の作業はありません。

| フェーズ | 内容 |
|---|---|
| Phase 0 | 現状調査（読み取りのみ）。ここから Phase 4A 追補までは 2026-12-16 に実施 |
| Phase 3A | 技術選定と実行計画 |
| Phase 3B-1 | 移行前のフルバックアップ |
| Phase 3B-2 | ストレージ整理と、運用方針（ADR、PR、学習）の決定 |
| Phase 4A | 試作のアーカイブと、このハーネスの構築 |
| Phase 4A 追補 | 公開の準備（公開用のコミット、3 者による独立レビュー） |
| Phase 4A-3〜4A-4 | エージェントの実行環境の実測と、未確認の外部 Skills の退避（2026-12-16） |
| Phase 4A-5〜4A-8 | 独立レビュー用の CLI の制限の実測、公開履歴の移行（方式 B）、このリポジトリの作成と最初の PR（2026-12-17） |
| Phase 4A-9 | 最初の PR の merge 前の修正（2026-12-17） |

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
| [0010](0010-agents-submit-prs-via-github-app.md) | エージェントは 1 つの GitHub App で PR の提出まで行い、承認と merge はオーナーだけが行う | accepted | approved 2026-12-24 |
| [0011](0011-game-experience-skill-and-asset-policy.md) | ゲーム体験の知識は独自の Skill 1 つにまとめ、公開できる素材だけを使う | accepted | approved 2026-12-30 |

- 「判断の承認」は、各 ADR の `owner_approval.decision` と同じ値です。
- ADR の記述そのものは、オーナーが確認するまで `document: pending` です。更新の手順は上の「文書の確認」にあります。
- この一覧と各 ADR の YAML が一致しているかは、将来 Gate 0 で検査します。

## 承認済みで、起票を持ち越している判断

Phase 4A-5〜4A-8 で、オーナーは次の判断を承認しました。正式な ADR は、後続の改善 PR で起票します（番号は起票のときに割り当てる）。それまでは、この表が判断の所在を示します。既存の ADR の判断の記録は書き換えず、関係する ADR の未決事項に追補で参照を加えています。

| 候補 | 決定済みのこと | 未決のこと |
|---|---|---|
| 公開履歴の是正 | 以前の公開リポジトリは、名前を変えて非公開にし、削除せずに保全する。このリポジトリは別のリポジトリとして新しく作り、作成者とコミッターが noreply の基点から始まる履歴だけを公開する。既存の履歴は書き換えない | 非公開にした以前のリポジトリを、いつまで保持するか |
| noreply の採用 | 公開用のリポジトリごとに、リポジトリ単位の `user.name` と `user.email` を noreply で設定する。GitHub のアカウントで、メールアドレスを非公開にする設定と、非公開のアドレスを含むコマンドラインからの push を拒否する設定を有効にする。push の前に、作成者、コミッター、タガーを検査する。グローバルな設定は変えない | 検査を Gate 0 で自動化する方法（[ADR-0008](0008-github-permissions-and-gate0-first.md) の Gate 0 の候補） |
| 独立レビューの権限制御 | 独立レビューは、実測で書き込みを止められた構成（Claude CLI と Codex CLI）で行う。Antigravity と T3 経由の Codex は、read-only を強制する設定をしておらず、強制されていることも確認できていないので、技術的な read-only を保証する構成として扱わないと明記し、文書による指示や作業前後の照合を、OS やツールによる強制と区別する（[control-layers](../harness/control-layers.md)） | Antigravity を read-only で動かす方法 |
| 公開用リポジトリの分離 | push は、公開専用のローカルリポジトリから、明示した refspec だけで行う。元のリポジトリからは push しない。元のリポジトリの push 先は、ローカルの設定で無効にした（補助的な対策で、回避できる） | GitHub 側で誤 push を止める仕組み（Rulesets。[ADR-0008](0008-github-permissions-and-gate0-first.md)）。元のリポジトリに push を拒否するフックを置くか |

- 1 つ目と 4 つ目は、1 つの ADR にまとめることもできます。どうまとめるかは、起票のときにオーナーが判断します。
