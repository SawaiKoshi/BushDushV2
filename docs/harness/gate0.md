# Gate 0: PR ごとの静的検査

Gate 0 は、PR を merge する前に、機械的に判定できる品質と安全性を、GitHub Actions で自動的に検査する仕組みです。
なぜ Gate 0 を Rulesets より先に作るのかは [ADR-0008](../adr/0008-github-permissions-and-gate0-first.md) にあります。

**状態（この文書を追加した時点）:** 実装とローカルでの検証まで。GitHub Actions 上ではまだ動かしていません。Rulesets で必須にもしていません。
必須にする手順は、下の「導入の手順」にあります。

## 全体の構成

```text
PR を作る・更新する・本文を編集する
  └─ .github/workflows/gate0.yml（pull_request で起動。権限なし）
       1. base と head のコミットを、認証なしで取得する
       2. base の側の tools/gate0/ を取り出す（信頼できる側の検査プログラム）
       3. tools.lock.json に従って actionlint と gitleaks を取得し、SHA-256 を照合する
       4. base の側の gate0.py で、head を検査する（G0-1〜G0-7、G0-9、G0-10）
       5. base の側の自己テスト（G0-8）
       6. PR の側の自己テスト（G0-8。PR で検査を変えた場合に、新しい版を確かめる）
  └─ 1 つでも失敗すれば、ジョブ「gate0」が失敗する
```

| ファイル | 役割 |
|---|---|
| `.github/workflows/gate0.yml` | CI の定義 |
| `tools/gate0/gate0.py` | ランナー。検査を順に実行し、結果をまとめる |
| `tools/gate0/lib.py` | 共通部品（結果の型、Git の呼び出し） |
| `tools/gate0/checks/*.py` | 検査。1 ファイル = 1 検査 |
| `tools/gate0/tools.lock.json` | 外部ツールのバージョンと SHA-256 |
| `tools/gate0/fetch_tools.py` | 外部ツールを取得して照合する |
| `tools/gate0/gitleaks.toml` | gitleaks の設定（信頼できる側のもの） |
| `tools/gate0/tests/` | 自己テスト（G0-8） |
| `.github/CODEOWNERS` | 品質ゲートのファイルの担当（オーナー） |

## 検査の一覧

| ID | 検査 | 不合格の条件（要約） | 実装 |
|---|---|---|---|
| G0-1 | ワークフロー | actionlint の指摘。制限された YAML の書き方から外れている（引用符つきのキー、フロー形式、アンカー、エスケープ、複数行の値、単独の CR などの改行や制御文字。解釈できない表記は不合格。キーは大文字・小文字を区別せずに比べる）。許可リストにないトリガー（`pull_request_target`、`workflow_run`、`issue_comment` など）。SHA で固定していない Action。`./.github/actions/` の外のローカルの Action。GitHub ホストランナー以外の `runs-on`。最上位の `permissions` がない・値が空、`write` や `write-all`。`secrets`（`secrets: inherit` を含む）や `github.token`（`github[...]`、`toJSON(github)` を含む）の参照 | `checks/workflows.py` |
| G0-2 | 秘密情報 | gitleaks が base..head のどれかのコミットで秘密情報を検出した（途中で消したものも、merge コミットにだけ入れたものも含む） | `checks/secrets.py` |
| G0-3 | noreply | base..head のコミットの作成者かコミッターが、GitHub の noreply アドレスではない | `checks/identity.py` |
| G0-4 | Unity の .meta | `.meta` がない、対応する実体がない、GUID がない・重複している | `checks/unity_meta.py` |
| G0-5 | サイズと LFS | 10 MiB を超えて LFS で追跡していない。100 MiB 以上。LFS の対象なのに、正しい書式の LFS ポインタではない。base..head の途中のコミットに 10 MiB を超える blob がある。`.gitattributes` を変えたときは、head の全ファイルを対象にする | `checks/file_size.py` |
| G0-6 | ADR | ファイル名、YAML の項目と値、見出し、README の一覧との不一致 | `checks/adr.py` |
| G0-7 | PR 本文 | 12 項目の `## n.` 見出しがない・空・順序が違う。3 節の小見出しがない。8 節の ADR の参照先がない（「なし」は可）。HTML コメントとコードブロックの中は数えない | `checks/pr_body.py` |
| G0-8 | 自己テスト | 各検査の正常系・異常系・境界値のテスト。変異テスト（検査を常に合格・常に不合格に差し替えると、テストが失敗すること） | `tests/` |
| G0-9 | 相対リンク | `.md` の相対リンクの参照先がない | `checks/links.py` |
| G0-10 | 品質ゲートの変更の分離 | 品質ゲートのファイル（どの階層の `.gitattributes` も含む）の変更に、文書以外の変更が混ざっている。PR 本文の表示される行（HTML コメントとコードブロックの外）に「品質ゲートの変更: あり」がない | `checks/gate_change.py` |

変更ファイルは、base の先端ではなく、base と head の分岐点（merge-base）から求めます。PR の作成後に main が進んでも、main の側の変更を PR の変更として数えません。

各検査の結果は、次の 4 つのどれかです。

| 結果 | 意味 | CI での扱い |
|---|---|---|
| PASS | 検査して、問題がなかった | 合格 |
| FAIL | 検査して、問題が見つかった | 不合格 |
| ERROR | 検査そのものが実行できなかった（ツールの異常、Git の失敗、想定外の入力） | 不合格（合格として扱わない） |
| SKIP | 前提がない（ローカルで PR 本文がない、ツールがないなど） | 不合格（ローカルでは許す） |

## ローカルでの実行

```sh
# 外部ツールを取得する（初回だけ。.gate0-tools/ はコミットしない。.git/info/exclude に書いておく）
python tools/gate0/fetch_tools.py --dest .gate0-tools

# 検査（PR 本文がないので G0-7 は SKIP になる）
python tools/gate0/gate0.py --base origin/main --head HEAD --tools-dir .gate0-tools

# 自己テスト
GATE0_TOOLS_DIR=.gate0-tools python -B -m unittest discover -s tools/gate0/tests
```

- Python 3.10 以降の標準ライブラリだけを使います。追加のインストールは要りません。
- Gate 0 は push の後の確認です。noreply の確認は、push の前にも続けてください（[task-contract](task-contract-template.md)）。ローカルでも、push の前に `--only G0-3` で確かめられます。

## 技術の選び方

| 決めたこと | 採用理由 | 代替案と、採らなかった理由 | トレードオフ |
|---|---|---|---|
| 検査を Python の標準ライブラリだけで書く | 依存ライブラリの固定と更新が要らない。Windows でも Linux でも同じコードで動く。オーナーが読みやすい | シェルスクリプト（Windows で動かしにくく、テストしにくい）。PyYAML などの利用（依存の固定と供給網の管理が増える） | YAML を完全には解釈できない。ADR の YAML とワークフローの YAML は、使っている書式（制限された書き方）に限って読み、それ以外は不合格にする。書き方の自由度は下がる |
| 外部の Action を使わない | 外部のコードを、権限のある状態で動かさない。固定と更新の手間をなくす | `actions/checkout` などを SHA で固定して使う | 取得や展開の処理を自分で書いて、保守する必要がある |
| `permissions: {}` | 公開リポジトリは認証なしで取得できるので、トークンの権限は要らない | `contents: read` | 将来、PR へのコメントなどをするときは、権限を追加する必要がある（そのときは品質ゲートの変更になる） |
| actionlint と gitleaks をリリースの実行ファイルで使う | 公式のリリースの SHA-256 と照合できる。Action を使わずに済む | gitleaks-action（Action が増える）、Docker イメージ | バージョンの更新を自分で行う（`tools.lock.json`） |
| 検査のプログラムを base の側から取り出して実行する | PR の側で検査を書き換えても、その PR の判定に効かない | PR の側のプログラムをそのまま実行する | 検査を改善した PR では、改善は merge の後の PR から効く。base に Gate 0 がないときは PR の側を使い、警告を出す。ワークフローは `main` に向けた PR だけで動くので、これが起きるのは、main に Gate 0 を入れる最初の PR だけの想定 |
| ランナーは `ubuntu-24.04` に固定 | `ubuntu-latest` より、環境の変化による結果の違いが少ない | `ubuntu-latest` | イメージの更新は GitHub が行う。Python のパッチ版は変わることがある |
| shellcheck との連携を使わない | 実行環境に shellcheck があるかどうかで、結果が変わらないようにする | 使う | シェルの細かい誤りは見つけにくい。ワークフローのシェルは短く保つ |
| 秘密情報の検査は PR の全コミットが対象 | 公開リポジトリでは、途中で消した秘密情報も履歴に残る | 最新のツリーだけを検査する | コミットが多い PR では時間がかかる |
| Git LFS の実体を CI で取得しない | LFS の帯域（費用）を使わない。検査は Git のポインタだけを見る | 取得する | LFS の実体の中身は検査しない |

## 評価基準の改変への対策

**問題:** PR の側で、検査のプログラム、テストの入力、CI の設定、閾値を書き換えると、検査をすり抜けられるおそれがあります。
また、検査とその自己テストを同時に書き換えれば、自己テスト（G0-8）だけでは見抜けません。

| 対策 | 何を防ぐか | 状態 | 強さと限界 |
|---|---|---|---|
| 検査のプログラムを base の側から実行する | PR の側で `tools/gate0/` を書き換えて、その PR を合格させること | **実装済み**（GitHub Actions 上では未検証） | ワークフローのファイル自体は PR の側のものが使われる（`pull_request` の仕様）。ワークフローを書き換えられると、この対策も外せる |
| G0-10（品質ゲートの変更の分離） | 実装の PR に、検査を弱める変更を紛れ込ませること | **実装済み**（base の側から実行） | 同じく、ワークフローを書き換えられると外せる。分離と宣言を強制するだけで、変更の中身の妥当性は人とレビューで判断する |
| 外部ツールのバージョンと SHA-256 の固定 | ツールのすり替え | **実装済み** | `tools.lock.json` は base の側のものを使う |
| PR の側の `.gitleaks.toml`、`.gitleaksignore`、`gitleaks:allow`、actionlint の設定を無視する | PR の側で許可リストを足して、検出を止めること | **実装済み**（テストで確認。`.gitleaksignore` は正しい書式の指紋で確認） | gitleaks は、検査するフォルダの `.gitleaksignore` を、指定とは別に読む。そのため作業ツリーではなく `.git` のフォルダを検査させる |
| ワークフローの YAML を制限された書き方に限る（G0-1） | 引用符やフロー形式など、表記を変えて方針の検査をすり抜けること | **実装済み** | 検査は文字列ではなく、キーの位置を読んで行う。制限から外れた表記は不合格にするので、書き方の自由度は下がる |
| 出力の制御文字をエスケープする | パスやメッセージの改行で、ログに `::error::` などのワークフローコマンドを書き込むこと | **実装済み** | — |
| 自己テストと変異テスト（G0-8） | 検査が常に合格（または常に不合格）になる壊れ方 | **実装済み** | 変異では補足（note）を残し、結果と問題の一覧だけを差し替える。検査とテストを同時に書き換える変更は見抜けない。base の側の自己テストも合わせて実行する。PR の側の自己テストがない、または 0 件のときは不合格 |
| 品質ゲートの変更の PR は、オーナーの承認と独立レビューを必須にする | 検査を弱める変更が、気づかれずに merge されること | **運用**（[stop-and-approval](stop-and-approval.md)） | 人の確認に頼る |
| CODEOWNERS | 品質ゲートのファイルの変更に、オーナーのレビューを依頼する | **ファイルは追加済み。強制力なし** | Rulesets で必須にするまでは、依頼するだけ。PR の作成者がオーナーの認証なので、オーナーは自分の PR を承認できない |
| Rulesets で `gate0` を必須のチェックにする | Gate 0 が失敗した PR の merge | **将来**（オーナーが設定する） | 下の「必須チェックの実行元」も参照 |
| 必須チェックの実行元の確認 | 同じ名前のチェックを、別の主体が成功として報告すること | **将来**（Rulesets でチェックの送信元を GitHub Actions に限れるかを確かめる。【未検証】） | GitHub Actions に限っても、PR の側のワークフローが同じ名前のジョブを作れば区別できない |
| オーナーの認証とエージェントの認証を分ける。エージェントの GitHub App に Workflows の書き込み権限を与えない | エージェントが `.github/workflows/` を書き換えて push すること | **将来**（[control-layers](control-layers.md) の「GitHub の権限分離の方針」） | GitHub は、ワークフローのファイルの変更に、専用の権限（OAuth トークンの `workflow` スコープ、または App とファイングレインドトークンの Workflows 権限）を求める（[GitHub App の権限の選び方](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/choosing-permissions-for-a-github-app)）。実際に push が拒否されることは【未検証】。これが、ワークフローの書き換えを技術的に止められる唯一の手段の候補 |

**まとめ:** 今の Gate 0 が技術的に防げるのは、「検査のプログラムや設定を、PR の側で書き換えて、その PR を合格させる」ことまでです。
ワークフローのファイルそのものの書き換えは、オーナーの認証とエージェントの認証を分けるまで、人の確認（G0-10 による分離と宣言、オーナーの承認、独立レビュー）で防ぎます。

## 導入の手順（予定）

1. この PR を独立レビューし、オーナーが push を承認する。
2. GitHub Actions 上で、正常系が合格することを確かめる（この PR 自身。base に Gate 0 がないので、PR の側の Gate 0 が使われる）。
3. 意図的に異常系を入れた検証用の PR で、検査ごとに不合格になることを確かめる（merge しない）。
4. 必須にしない状態で merge し、その後の PR で、base の側の Gate 0 が使われることを確かめる。
5. オーナーが Rulesets で `gate0` を必須のチェックにする（強制 push と削除の禁止、PR の必須化も合わせて）。
6. 必須にした後、異常系の PR が merge できないことを確かめる。

## 検査を追加・変更するとき

- 品質ゲートの変更として、文書以外の変更と混ぜずに、単独の PR にする。PR 本文に「品質ゲートの変更: あり」と書く。
- 新しい検査は、`checks/<name>.py` に `ID`、`TITLE`、`run(ctx)` を置き、`gate0.py` の `CHECKS` に登録する。
- `tests/test_<name>.py` に、正常系、異常系（`run(ctx)` を通して不合格になること）、境界値のテストを書く。変異テストが、自動的に対象にする。
- 外部ツールを更新するときは、公式のリリースの checksums と照合した SHA-256 を `tools.lock.json` に書く。
- 改善した検査が効くのは、merge した後の PR からです。

## 未決事項と、ADR の候補

次の設計判断は、ADR の候補です。正式な ADR は、オーナーの承認の後に起票します。

1. 検査のプログラムを base の側から実行する信頼のモデルと、最初の導入の PR の扱い
2. 外部の Action を使わず、外部ツールを SHA-256 で固定して取得する方針
3. 品質ゲートのファイルの範囲と、G0-10 で文書の変更だけは混ぜてよいとする判断
4. G0-3 で、コミッターの `noreply@github.com`（GitHub の Web 上の操作で作られるコミット）を許す判断
5. G0-5 の閾値（10 MiB と 100 MiB）。LFS の対象の拡張子は、Unity の移行で決める

ほかの未決事項:

- gitleaks の誤検知が出たときの扱い（許可リストの追加は品質ゲートの変更になる）
- 緊急時に Rulesets を外すときの手順と記録
- GitHub App の導入と、必須のレビューを有効にする時期（ADR-0008）
