---
id: ADR-0010
title: エージェントは 1 つの GitHub App で PR の提出まで行い、承認と merge はオーナーだけが行う
status: accepted
date_decided: 2026-12-24
date_recorded: 2026-12-26
record_type: retroactive
owner_approval:
  decision: approved 2026-12-24
  document: pending
supersedes: null
superseded_by: null
related: [ADR-0005, ADR-0006, ADR-0008]
---

# ADR-0010: エージェントは 1 つの GitHub App で PR の提出まで行い、承認と merge はオーナーだけが行う

## 背景

[ADR-0008](0008-github-permissions-and-gate0-first.md) で、エージェント用の GitHub App を作ることと、Gate 0 を Rulesets で必須にすることを決めました。App をいくつ作るか、main を更新できる主体をどう限るか、エージェントがどこまで自分で進めてよいかは、未決のままでした。

## 要件と制約

- エージェントは PR の提出と修正まで。最終承認と merge はオーナーだけが行う。
- オーナーが承認した後でも、エージェントは merge できない。
- エージェントは、検査を書き換えて自分の変更を合格させられない。
- App の対象はこのリポジトリだけ。権限は必要最小限。
- 秘密鍵をエージェントの実行環境に置かない。トークンの値を、ログや会話に出さない。
- 検証のために main へ push しない。空のコミットでも行わない。
- オーナーの手作業を増やさない。

## 検討した選択肢

1. 開発用とレビュー用の 2 つの App に分ける
2. App は 1 つにして、merge を Rulesets で止める
3. App を使わず、オーナーの認証で運用を続ける

## 決定

選択肢 2 を採用する。

- **App は 1 つ。** 権限は Contents と Pull requests の書き込みと、Metadata の読み取りだけ。Workflows、Administration、Checks の権限は与えない。
- **秘密鍵はオーナー側の環境だけに置く。** エージェントには、このリポジトリに限った有効期限 1 時間のトークンだけを、自動で渡す。発行のたびに対象と権限を照合し、違っていれば失効させて渡さない。
- **push と PR の作成は App で行う。** push できるのは `ai/` で始まるブランチだけ。独立レビューと push の前の確認を済ませていれば、オーナーの個別の承認は要らない。
- **main を更新できるのはオーナーだけ。** しかも、PR を通したときだけ。
- **main への merge には、コードオーナー（オーナー）の承認と、`gate0` の合格を必須にする。** この 2 つには、オーナーも含めて例外を設けない。承認の後に差分が変われば、GitHub が承認を取り消す。
- **すべてのファイルのコードオーナーを、オーナーにする。**
- **レビュー担当のエージェントは、GitHub に投稿しない。** 報告はディレクターが PR 本文に転記する。

オーナー自身の変更は、オーナーが `ai/owner-<短い説明>` に push し、App が PR を作る。ワークフローの変更は、エージェントが案を出し、オーナーが確認して push する。手順は [stop-and-approval](../harness/stop-and-approval.md) に書く。

> push の個別の承認をなくす点は、「AI は PR の提出と修正までとし、最終承認とマージはオーナーだけが行う」という 2026-12-24 の指示を、ディレクターが具体化したものです。オーナーが、この ADR を含む PR を merge した時点で有効になります。

## 採用理由と不採用理由

- 2 を採用した理由: merge を止めるのは、App の数ではなく、GitHub が強制する規則である。App が PR を作れば、オーナーはその PR を承認できる。
- 1 を採らない理由: レビューの結果は PR 本文に書けば足りる。App を増やすと、鍵の管理とオーナーの手作業が増える。
- 3 を採らない理由: GitHub 上で、エージェントの操作とオーナーの操作を区別できない。PR の作成者がオーナーになるので、オーナーの承認も必須にできない。

## トレードオフ

- 利点: push のたびにオーナーを待たずに進められる。オーナーの判断は、PR の承認と merge に集まる。merge の制限は、文書ではなく GitHub が強制する。
- 欠点、受け入れたリスク:
  - レビューの前にオーナーが見ていない内容が、公開リポジトリのブランチに載る。push の前の確認（秘密情報、noreply、独立レビュー）で減らすが、なくせない。
  - オーナーは、自分が作成者になった PR を承認できないので、自分の変更も App を通す手間がかかる。
  - どのエージェントも同じ App で操作するので、GitHub の表示だけではエージェントを区別できない。コミットの `Co-Authored-By` と PR 本文で区別する。

## 根拠

### 当時の根拠

- GitHub では、PR の作成者は自分の PR を承認できない（[必須レビュー](https://docs.github.com/en/pull-requests/how-tos/review-pull-requests/approving-a-pull-request-with-required-reviews)）。
- App がワークフローのファイルを変えるには、専用の Workflows 権限が要る（[App の権限の選び方](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/choosing-permissions-for-a-github-app)）。
- 判断の内容は、オーナーの指示による（2026-12-24）。

### 事後の知見

2026-12-26 に、main と同じ規則を当てた検証用のブランチと、「更新はオーナーだけ」の規則だけを当てた検証用のブランチで、App の操作を試した。main には push していない。

| App で試した操作 | 結果 |
|---|---|
| 直接の push、強制 push、削除（main と同じ規則のブランチ） | 拒否された |
| `ai/` 以外のブランチの作成、タグの作成 | 拒否された |
| ワークフローを変えたコミットを `ai/` のブランチに push | 拒否された（Workflows の権限がない） |
| 自分の PR の承認 | 拒否された |
| PR の merge、直接の push（承認と CI を条件にしていないブランチ） | 拒否された（更新の制限） |
| API による merge、ブランチの付け替え、ファイルの書き込み（同じブランチ） | 拒否された（更新の制限） |
| 自動 merge の予約 | 拒否された（リポジトリの設定で自動 merge が無効なため。設定を有効にした場合は試していない） |
| `ai/` のブランチへの push、PR の作成、PR を閉じること、ブランチの削除 | できた |

承認と CI を条件にしていないブランチでも merge が拒否されたので、承認と CI がそろった後でも、App は merge できないと判断した。main にも同じ「更新はオーナーだけ」の規則が当たっていることは、公開 API で確かめた。

## 影響

- [stop-and-approval](../harness/stop-and-approval.md)、[control-layers](../harness/control-layers.md)、[organization](../harness/organization.md) などの harness 文書を、この判断に合わせて直す。
- `.github/CODEOWNERS` で、すべてのファイルの担当をオーナーにする。
- [ADR-0005](0005-owner-approval-and-diff-learning.md) と [ADR-0008](0008-github-permissions-and-gate0-first.md) の未決事項のうち、App の数、エージェントが push と PR の作成をしてよい範囲、main を更新できる主体は、この ADR で決まった。

## 再検討の条件

- PR の待ち時間が、開発の妨げになっていると計測されたとき。
- GitHub の Rulesets や、App の権限の仕組みが変わったとき。
- トークンの漏えいや、想定外の操作が見つかったとき。

## 未決事項

- `gate0` が壊れてどの PR も通らないときの、規則を一時的に外す手順の正式な記録方法。
- 検証用のブランチを、いつまで残すか。
