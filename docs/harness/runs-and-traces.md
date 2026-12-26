# Run・Trace の記録規約

エラー分析と、エージェントやモデルの比較に使う。保管場所は [ADR-0004](../adr/0004-google-drive-for-backups-and-records.md) に従う。

## 誰がどこに記録するか

- **ディレクター**が記録する。委譲した先のエージェントは、報告に必要な情報（実行したコマンド、作った作業フォルダ、エラー）を書く。
- **Trace の本体は、リポジトリに入れない。** オーナーの非公開の保管場所（ADR-0004 の記録用フォルダの `traces/`）に、フェーズごとの JSON ファイルとして追記していく。ローカルのパスや環境の情報が含まれるため。
- `SHA256SUMS.txt` は、フェーズの終わりにまとめて更新する。

## 1 回の委譲（Run）ごとに記録する項目

| 項目 | 例 |
|---|---|
| phase / title / role | `4A` / `harness review` / `review` |
| task_id / thread_id | T3 が返す ID |
| provider_instance / driver / model / executed_model | T3 のインスタンス名 / ドライバ / モデル名 |
| options | 推論の強さなど |
| mode / isolation / runtime_mode | `async` / `worktree` / … |
| requested_at / started_at / completed_at（UTC）、duration_s | 分からなければ `unknown` とし、その理由も書く |
| status | `completed` / `failed` / `cancelled` |
| error | プロバイダのエラーをそのまま転記する。ただし秘密情報は消す |
| root_cause | 失敗の原因。分からなければ `unknown` |
| retry_of | 再試行のときは、元の task_id |
| reviewed_sha | レビューや検証の対象にしたコミット |
| result | 受け入れ条件ごとの合否の要約 |
| side_effects | 作ったり変えたりしたファイル。なければ `none` |
| work_folder | 作業フォルダと、片付けたかどうか |

## オーナーの承認の記録

main への変更の承認は、GitHub 上のオーナーの承認と merge が正本になる（[stop-and-approval](stop-and-approval.md)）。GitHub に残らない承認（Unity の起動、外部 Skills の導入、品質ゲートの変更に着手する承認など）は、この記録を正本とし、そのたびにディレクターが次の項目を記録する。

| 項目 | 例 |
|---|---|
| record_id | `<フェーズ>-A<連番>` |
| approved_action | Unity の起動 / 外部 Skills の導入 / 品質ゲートの変更 など |
| approved_sha | 40 文字の SHA（対象がコミットの場合） |
| scope | 承認された範囲 |
| approved_at（UTC） | 日時 |
| source | オーナーの指示の原文がある場所（会話のスレッドなど） |

## PR やレポートに書く公開用の要約

公開リポジトリに出る場所には、次の項目だけを書く。内部の ID、エラー全文、パスは書かない。

```markdown
| 役割 | エージェント / モデル | 対象 SHA | 結果 | 記録 ID |
|---|---|---|---|---|
| 独立レビュー | Codex / <モデル> | <40 文字の SHA> | 条件つき合格（major 2） | 4A-03 |
```

記録 ID（`<フェーズ>-<連番>`）を使えば、非公開の Trace と対応づけられる。タスク契約にも、同じ記録 ID を書く。

## ルール

1. **失敗も必ず記録する。** 原因が分からないときは `root_cause: unknown` と書き、推測と事実を分ける。
2. 再試行するときは、何を変えたか（プロバイダ、モデル、設定）を記録する。
3. 認証情報、トークン、個人情報、非公開資料の本文は記録しない。
4. 検証に使ったスクリプトとその結果（JSON など）も、同じ保管場所の `verification/` に保存する。
