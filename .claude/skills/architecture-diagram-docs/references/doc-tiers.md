# 文書の組（規模の段）

repo に要る文書を段で決める時と、足りない文書を調べる時に読む。図を描く時には要らない。

出典は表の条件と文書の括弧の中に書く（段ごとに複数の資料を並べるため、列にしない）。この節の段と規模の対応づけは repo-practice（この repo の運用の判断）で、出典が決めたものではない。出典のある部分は観点 technical-documentation.doc-44・45 にある。規模ごとに文書の組を持つ資料は ISO/IEC 29110（小さい組織向けの開発プロセス）と OSPS Baseline（公開の OSS の安全性の基準）だけで、どちらにも準拠は名乗らない（資料に沿う）。

| 段 | 条件（資料の区切りを並べた例。数の線は repo が決める） | 書く文書 |
|---|---|---|
| T1 | 小さいプロジェクト・始めたばかり（29110 Entry）／人数を問わない全プロジェクト（OSPS 級 1） | README と基本の使い方（technical-documentation.doc-44）。運用の手引きは利用者が求めた時だけ（repo-practice） |
| T2 | 1 チームで 1 製品（29110 Basic）／保守者 2 人以上・継続して使う人が少数（OSPS 級 2） | T1 に加えて、設計の概要・外部とのインターフェースの説明・変更の記録（technical-documentation.doc-45）、保守の手引き（repo-practice） |
| T3 | 複数のチーム（29110 Intermediate）／継続して使う人が多い（OSPS 級 3） | T2 に加えて、資料から決まる文書は無い。足すなら設計の決定の記録（SKILL.md の手順 7）と部品ごとの README（repo-practice） |

- LICENSE・貢献の手順・連絡先と脆弱性の窓口は、段ではなく公開するかで決まる（repo-practice）。
- 宣言: repo の `.claude/doc-tier.json` に `{"schema": "doc-tier/v1", "tier": "T1"}` の形で書く（tier は T1・T2・T3 のどれか。ほかのキーは書かない）。
- 手順:
  1. `.claude/doc-tier.json` を読む。file が無い・JSON でない・schema が違う・tier が 3 つのどれでもない時は、宣言が無いものとして扱う。
  2. 宣言が無い時は段を推測しない。利用者に段を聞き（聞く時機と方法は、その repo の利用者への質問の決まりに従う。決まりが無ければ AskUserQuestion で聞く）、答えを `.claude/doc-tier.json` に書いてから進む。聞けない実行や、その repo の決まりで作業の途中に聞かない時は、「段が未宣言」と報告して止まる。
  3. その段までの文書を並べ、repo にある文書と照らして、無いものを報告する。文書は勝手に作らない（作るかは利用者が決める）。
  4. 別のエージェントに、README を technical-documentation.doc-44 で、repo の文書の組を（T2 以上で）technical-documentation.doc-45 で判定させる。あわせて、各文書を SKILL.md の手順 3 の文の観点と構造と要素の観点で判定させる。返させる形は SKILL.md の手順 8-5 と同じで、結果は読み手テストの記録（置き場は SKILL.md の「前提」の節）に書き足す（図を作らず読み手テストの記録が無い時は、git で追跡された作業記録の file。置き場の決まりがあればその場所）。technical-documentation.doc-44・45 と、文の観点と構造と要素の観点は must_pass ではないので、SKILL.md の手順 8-5 では判定しない。
