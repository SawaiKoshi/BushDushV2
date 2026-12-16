---
id: ADR-NNNN
title: 判断を一文で
status: proposed            # proposed | accepted | rejected | superseded | deprecated
date_decided: null          # YYYY-MM-DD（提案中は null）
date_recorded: YYYY-MM-DD
record_type: normal         # normal | retroactive（判断の後で書いた記録）
owner_approval:
  decision: pending         # pending | approved YYYY-MM-DD | rejected YYYY-MM-DD
  document: pending         # pending | reviewed YYYY-MM-DD
supersedes: null            # ADR-XXXX
superseded_by: null         # ADR-XXXX
related: []                 # [ADR-XXXX, "#12", "PR #34"]
---

# ADR-NNNN: 判断を一文で

## 背景

何が問題なのか。なぜ今決める必要があるのか。

## 要件と制約

- 守らなければならないこと（機能、費用、ハードウェア、権限、期限など）

## 検討した選択肢

1. 選択肢 A
2. 選択肢 B
3. 何もしない（現状維持）

## 決定

何を選んだか。提案中の場合は、「（提案）」と書いて提案内容を書く。

## 採用理由と不採用理由

- 採用した理由:
- 選択肢 X を採らなかった理由:

## トレードオフ

- 利点:
- 欠点、受け入れたリスク:

## 根拠

調査の出典（URL）、または計測の方法と結果を書く。推測には「推測」と書く。

record_type が retroactive の場合は、次の 2 つの小節に分けて書く。

### 当時の根拠

判断した時点で分かっていたこと。

### 事後の知見

判断の後で分かったこと。当時の根拠と混ぜない。

## 影響

コード、ワークフロー、エージェントの運用、費用などへの影響。

## 再検討の条件

どのような状況になったら、この判断を見直すか。

## 未決事項

この ADR では決めていないこと。採用済みとして扱わない。なければ「なし」と書く。
