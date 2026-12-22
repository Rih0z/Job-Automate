# 全文読みの報告 2 / 4（CR-196: 自前と Anthropic のレビュー skill を比べて寄せる）

公式の prompt-audit の手引き（Claude Code 2.1.354 に同梱。sha256 は comparison.md）を別エージェントに全文読ませて実行した返り。文は返りのままで、端末の絶対パスだけ相対に直した。当てた物と当てなかった物は decisions.md。

# prompt-audit の結果（自前のレビュー skill 11 本）

## 前提
- 範囲: 指定の 11 skill。対象のモデル: claude-opus-5-6（Claude Code の設定ファイルとして監査）。プロジェクトのルート: 
- 11 skill のディレクトリは、起点の 6ce6f38 から変更なし（監査中に別の session の commit 8058428・8eccc2c が入ったが、対象の外）。下の行番号は今の版の物。
- 手順書から外れた点:
  - git は手順書の固い形ではなく、ふつうの `git log`・`blame`・`show`・`diff`・`status` で読んだ。
  - 手順書は言語の実行を禁じるが、JSON の照合に inline の Python を使い、`list_review_records.py --help` を 1 回動かした。
  - シンボリックリンクの一覧は取っていない。
- 確かめていない物:
  - chatbot-operation.json の公式 URL 5 件（引用が今もページにあるか）
  - review-blog の rubric.md 7 節のプラットフォームの制約と 8 節の法規制の表（公式ページとの照合）
  - WebFetch で読んだ公式の skills のページの、末尾の約 1 万字
- 1h は設定ファイルには当てない。Group 3 は 0 件。Group 4 は該当なし（API を呼ぶコードが無い）。
- .env files, credential files, private keys, and a coding agent's settings and MCP files are outside this audit, so a prompt or model ID kept in one may not have been checked.
- This audit did not run your code or prompts, so it has not measured what any change does on your project. Test each change before you rely on it.

## 要約
古いモデル向けの圧力の言葉や、考えさせる足場はほぼ無い。効くのは、事実や他の指示と食い違う所。
- review-business-idea は、作成側の skill が「扱わない」と決めている TAM/SAM/SOM を採点している（No.5）。
- review-blog は、検索できるレビュアーに「検索できない」と教え、同じ依頼文の中で「一次資料に当てろ」とも求めている（No.2）。
- review-persona-analysis は、もう当てはまらない起動の仕方を参照している（No.1）。

件数は 17（High 5、Medium 7、Low 5）。Group 1 は 2 件（No.7・8）、Group 2 は 13 件、どの行にもはっきり当たらない参考が 2 件（No.16・17）。

## 1. 読んだファイル（31 本。全部を全文読めた）
行数は `wc -l`。対象の 11 skill に scripts は無い。

| skill | ファイル（行数） |
|---|---|
| review-ai-automation | SKILL.md 152、references/rubric.md 137、references/output-format.md 91 |
| review-blog | SKILL.md 182、references/rubric.md 206、references/fact-check-patterns.md 120、references/output-format.md 54 |
| review-business-idea | SKILL.md 99、references/review-prompt-template.md 213 |
| review-chatbot-operation-design | SKILL.md 105、criteria/chatbot-operation.json 506 |
| review-ops | SKILL.md 160、references/rubric.md 170、references/output-format.md 66 |
| review-oss-contribution | SKILL.md 124、criteria/oss-contribution.json 53、references/rubric.md 49、references/output-format.md 25 |
| review-persona-analysis | SKILL.md 130、references/rubric.md 56、references/output-format.md 51 |
| review-proposal | SKILL.md 123、references/rubric.md 134、references/output-format.md 55 |
| review-specification | SKILL.md 187、references/review-criteria.md 100、references/reviewer-fallback.md 35 |
| research-deliverable-review | SKILL.md 215、references/criteria.md 94 |
| mcp-server-review | SKILL.md 70、criteria/profiles.json 60 |

照合のために読んだ物:
- 全文: readonly-reviewer.md、review-rubrics.yaml、business-idea の SKILL.md（更新履歴を除く）
- 一部: ai-automation・customer-persona-design・specification・review-changes の各 SKILL.md、agent-separation.md、workflows/content-creation/review-blog.md、CR-194 の報告
- 検索だけ: it-proposal・generic-proposal・business-proposal

## 2. 指摘
パスは `.claude/skills/` からの相対。Group 2 の直しは、手順書の決まりで、どれも「提案のみ。人が確かめてから当てる」。

### High

**No.1 review-persona-analysis/SKILL.md:126**
- 引用: 「エージェント分離レビューの構造は `/review-changes` コマンドに準拠。」
- 型: Group 2 / Volatile specifics（事実の古さ）
- 理由: review-changes は今、制限付きの別の `claude -p` セッションで動く（review-changes/SKILL.md:67・:173、agent-separation.md の一覧「Agent ツールの subagent では起動しない」）。この skill は Agent ツールで起動するので、準拠していない。
- 処置: remove（この 1 文だけ）

**No.2 review-blog/SKILL.md:126（:84・:144 と矛盾）**
- 引用: 「4-gate は下の「Phase 4b の結果」を根拠に判定する。あなたは検索できない。」
- 型: Group 2 / 互いに矛盾する指示・事実の古さ
- 理由:
  - 起動する readonly-reviewer の tools には WebSearch と WebFetch があり、同じ file の :84 も「使える」と書く。
  - 同じ依頼文の :144 は「自分で一次資料に当ててから出すこと」と求める。文字どおり従うと、修正文案の事実確認や参考リンクの確認をやめうる。
- 処置: rewrite。4-gate を自分の検索で決めない制限は残す。
  - 旧: 「あなたは検索できない。」
  - 新: 「4-gate の判定のために自分で検索して補わない（修正の文案の事実確認と、参考リンクの確認には検索を使ってよい）。」

**No.3 review-blog/references/rubric.md:87**
- 引用: 「原本の :330 付近の表と同じ。原本の早見表の「105 目安」と例5の「90.0 + 5.6」は食い違うが、第1〜10項目は各 10 点で 100 点なので 106 が正しい」
- 型: Group 2 / Volatile specifics、History narratives
- 理由: 例5 の「90.0 + 5.6」は満点ではなく得点で、原本は「95.6 点 / 106 点」と書いている（workflows/content-creation/review-blog.md:516・:530）。食い違うのは早見表の「105点」（同 :436）だけ。行番号の固定も古くなりやすい。
- 処置: rewrite
  - 新: 「106（第1〜10項目 100 + 第4節の軽量化列の合計 6.0。原本の早見表の「105点」は目安なので使わない）」
  - 根本の直しは原本 :436 を「106点」にすること（範囲の外。No.12）。直したら括弧の後半は要らない。

**No.4 review-blog/SKILL.md:9-11（description）**
- 引用: 「利用者がこういう依頼をしたときは、この skill を自動で実行せず `/review-blog` の使い方を案内する例: 「ブログ記事をレビューして」「記事を採点して」「公開前レビュー」「ブログ記事のコンプライアンスチェック」。」
- 型: Group 2 / Trigger-case enumeration、Volatile specifics
- 理由: 同じ frontmatter が `disable-model-invocation: true` なので、description は Claude の文脈に入らない（公式の表は「Description not in context」。https://code.claude.com/docs/en/skills 、2026-12-23 取得）。この案内は働かない。review-ops は 1.2 で、description をトリガー文言なしにしてある。
- 処置: rewrite
  - :9-11 を「手動専用。利用者が `/review-blog` に記事ファイルの絶対パスを付けて起動する。」に替える。
  - 自然文の依頼で案内を出したいなら、CLAUDE.md など常に読まれる場所に書く必要がある。

**No.5 review-business-idea/references/review-prompt-template.md:52・:54-56・:64-65・:200（business-idea と矛盾）**
- 引用: 「TAM（Total Addressable Market：全体市場規模）が数値で示されている」、「14〜15 | TAM/SAM/SOM分析が揃い…」、「TAM/SAM/SOM分析 | ✅ / ❌」
- 型: Group 2 / skill 同士の矛盾
- 理由:
  - business-idea/SKILL.md:3 は「TAM/SAM/SOMを含む本格的な事業計画書は business-proposal を使い、本 skill では扱わない」、:14 は「出典のない数値（市場規模・成長率…）は書かない」と決めている。
  - 決まりを守った企画書ほど、市場性の 15 点を取れない。CLAUDE.md の KH-0012（採点基準と採点対象の矛盾）の型でもある。
- 処置: rewrite。向きは仮定（blame では business-idea 側が 352399f・2026-11-27、採点側が 8552fec・2026-10-30 で新しいが、どちらもまとめ commit）。
  - :52 → 「> 目的：想定する市場と成長の見立て、収益化の方向性が、根拠のある事実と推測を分けて示されているかを確認する。」
  - :54-56 → 次の 3 行
    - 「- [ ] 想定する市場（誰の、どの代替手段や支出を置き換えるか）が示されているか」
    - 「- [ ] 最初に狙う顧客層と、その後の広げ方が示されているか」
    - 「- [ ] 市場規模の数値には出典があり、無い場合は「要調査」と書かれているか（TAM/SAM/SOM の数値が無いことは減点しない。その分析は business-proposal の段階で見る）」
  - :64 → 「| 14〜15 | 市場と最初の顧客層が具体的で、成長の見立てと収益モデルが示され、数値に出典か「要調査」が付いている |」
  - :65 → 「| 11〜13 | 市場の見立てはあるが、顧客層または収益モデルの一部が不十分 |」
  - :200 → 「| 市場の見立て（数値は出典か「要調査」） | ✅ / ❌ | |」
  - 元プロンプト `workflows/business-planning/review-business-idea.md` に同じ文があれば、一緒に直す（未確認）。

### Medium

**No.6 review-ai-automation/SKILL.md:71・:143（:49 も同じ趣旨）**
- 引用: 「初期投資0円・無料枠のみ・bashスクリプト完結・週10時間の前提を満たさないモデルは、内容がどれほど優れていても実現可能性の得点を大幅に減点すること」
- 型: Group 2 / skill 同士の矛盾
- 理由: ai-automation/SKILL.md:15（8552fec・2026-10-30）は、前提条件を利用者の指定で上書きできる。採点側の文（5f0ea80・2026-08-27）は既定値に固定なので、利用者が「週 20 時間」と指定した案を、前提違反として大きく減点する。
- 処置: rewrite
  - :71 の「前提条件の遵守を最優先で確認すること: 」の直後に足す: 「文書に利用者の指定で変えた前提が書かれていればその値を、無ければ次の既定値を基準にする。」
  - :143 の末尾に足す: 「（文書に利用者の指定で変えた前提があれば、その値で見る）」

**No.7 review-chatbot-operation-design/SKILL.md:55-59**
- 引用: 「criterion の得点 = weight ×（満たす 1・一部 0.5・満たさない 0 の平均。該当なしは母数から除く）」、「合計は残りの weight の合計を 100 に換算する」
- 型: 1b / 計算をモデルにさせる点数表
- 理由: 40 前後の check の平均、重み、換算をモデルが頭の中で行う。計算はコードに任せ、モデルには判定だけを残すのが今の勧め。readonly-reviewer は Bash を持つ。
- 処置: add。:59 の後に 1 行足す: 「- 判定は自分で行い、得点・合計・100 への換算は Bash で計算して、式と結果を載せる（Bash が使えなければ、check ごとの判定と式を書く）」

**No.8 review-blog/references/rubric.md:67・:79・:197-206**
- 引用: 「Must 項目…の欠落は配点の 50%、Nice 項目（★ なし）の欠落は 20%。複数欠落は合算し、下限 0 点」、「換算点 = 素点 × 100 / 該当配点合計」
- 型: 1b（No.7 と同じ）
- 理由: 3 つのモードの配点、減点率、N/A の縮小、換算が重なる。減点の決まりそのものは著者の基準なので残す。
- 処置: add。:79 の末尾に足す: 「減点・合計・換算は Bash で計算し、式と結果を総合評価に載せる（Bash が使えなければ式を書く）。」

**No.9 review-blog/references/rubric.md:71-79**
- 引用: 「| A | 88〜98 | 80% 以上 | 軽微な修正後に公開可 |」（列の見出しは「素点（110 点満点時）」と「比率」）
- 型: Group 2 / 矛盾
- 理由:
  - 満点が 110 でない記事で、素点の帯と比率のどちらで判定するかが書かれていない。
  - 一緒に読む原本の例3 は「85.0 点 / 100 点」を「B（77〜87点）」とし、比率 80% 以上の A と食い違う。例2・4・5 は比率で決めている。
  - 満点 100 の記事は多く（概念解説・エッセイ・ハウツーなど）、判定が 1 段ずれる。
- 処置: rewrite。:79 の「換算は…明記する。」の後に足す: 「判定は、満点にかかわらず換算点（比率）で決める。素点の列は 110 点満点の時の目安で、原本の例3 の判定（B）は使わない。」

**No.10 review-business-idea/SKILL.md:88（:54 と矛盾）、review-blog/SKILL.md:143 と references/output-format.md:54（同 :47 と矛盾）**
- 引用: 「引用できない減点は行わせない」（:54 は「丸ごと欠けている場合も除外せず、…該当軸を低得点として指摘させる」）、「引用できない指摘は行わない」（output-format.md:47 は「バツ | 満たしていない、記載が無い、誤りがある」）
- 型: Group 2 / 同じ skill の中の矛盾
- 理由: 書かれていないことは引用できない。文字どおり従うと、欠落の減点（再現手順が無い、展開計画が無い）が落ちる。review-chatbot-operation-design は「無ければ「記述なし」」で解決済み。
- 処置: flag（禁止の文を緩めるため、人が決める）。文案は、3 か所の「引用できない…」の文を次に替える: 「記述が無いことを理由にする指摘は、引用の代わりに「記述なし」と、探した節の名前を書く。どちらも書けない指摘は出さない。」

**No.11 review-persona-analysis/SKILL.md:34、references/rubric.md:38・:47-52、references/output-format.md:47-48（customer-persona-design と矛盾）**
- 引用: 「仮説検証の方法（インタビュー・A/Bテスト）、開発チームでの活用形式、更新サイクル、KPI設定。」「- 0-9: 検証計画・活用設計がない」「アンチペルソナ」
- 型: Group 2 / skill 同士の矛盾
- 理由:
  - customer-persona-design/SKILL.md:59 は、最終成果物を Phase 5 のサマリーに限り、「Phase 1〜4 の作業メモの再掲や、サマリーに無い項目の追加はしない」とする。サマリーに検証方法・KPI・更新・アンチペルソナの欄は無い。
  - 手順どおりの成果物は軸 5（20 点）がほぼ 0〜9 点になる。採点側が集める「Phase 1〜4 の分析」も残らない。
- 処置: flag。決めることは、(a) 作成側のサマリーに検証計画の欄を足し、Phase 1〜4 の分析も残すか、(b) 採点側の軸 5 とアンチペルソナを外して配点を振り直すか。

**No.12 workflows/content-creation/review-blog.md:436・例3・例4（範囲の外。review-blog が「食い違う細部は原本を優先」として読ませる file）**
- 引用: 「105点（G + 軽量化分縮小、目安）」、「判定: **B**（77〜87点、修正推奨）」、「Q = 2.0 − 0.4（Q-3 測定誤差言及なし、Nice 欠落）」
- 型: Group 2 / 矛盾
- 理由: 例4 は整合性検証モードなのに Nice を減点している。同じ原本の「緩和モードの計算式」と rubric.md:206 は「Nice は減点しない」。105 と例3 は No.3・No.9 のとおり。
- 処置: flag（範囲の外）。直すなら次の 3 つ。
  - :436 を「106点」にする。
  - 例3 を A にする。
  - 例4 を Q = 2.0、サブ計 8.25、素点 98.25、換算 90.1、判定 S にする。

### Low（どれも flag。差分は出さない）

**No.13 review-specification/references/review-criteria.md:45-92、review-proposal/references/rubric.md:31-33・:48-49**
- 採点側だけが求める項目がある。矛盾ではなく欠けなので Low。
  - 仕様書: specification の雛形に、カバレッジ目標・アラート・CI/CD・運用コスト・技術的負債・データ移行の欄が無い。外部 API の無い企画では、雛形が第 4 節を「該当なし」と書かせるのに、採点側に N/A の扱いが無い。
  - 提案書: it-proposal・generic-proposal の雛形に TAM/SAM/SOM の欄が無い（市場規模の欄はある）。
- 作成側に欄を足すか、採点側で種類ごとに扱いを分けるかを決める。

**No.14 mcp-server-review を除く 10 本の SKILL.md の「## 更新履歴」**
- 位置: review-ai-automation:150、review-blog:174、review-business-idea:97、review-chatbot-operation-design:103、review-ops:157、review-oss-contribution:120、review-persona-analysis:128、review-proposal:121、review-specification:182、research-deliverable-review:213
- Group 2 / History narratives。起動のたびに読まれ、実行の役に立たない。
- ただし review-skill の採点（skill-quality.json の P2「バージョン情報・更新履歴が管理されているか（metadata 等）」）が求め、扱いは未完了の CR-113（skills-audit の判定の割れ）で決まっていない。review-ops:154 は本文から更新履歴を参照する。外すなら、これらと一緒に決める。

**No.15 「## 評価シナリオ」の節**
- 位置: review-ai-automation:131、review-chatbot-operation-design:95、review-ops:139、review-oss-contribution:114、review-persona-analysis:109、review-specification:174
- 引用の例: 「無しでは好意的に推定しがち」（review-ops:146）
- CR-194 の F-04 と同じ型。どのモデルで見た傾向かが無く、Opus 5.6 では差が消えている可能性がある。次に比べ直す時に確かめる。

**No.16 research-deliverable-review/SKILL.md:63・:144**
- 引用: 「「過去レビュー記録」として渡す」、「上記Markdown出力に加え、…JSON も1ブロックとして出力させること」
- どちらも依頼文のテンプレート（:78-142）に入れる場所が無く、呼び出し側が書き足さないと届かない。入れるなら、過去の判定は「前提にせず、今の対象で独立に採点する」と添える。

**No.17 review-oss-contribution/SKILL.md:95-98、references/rubric.md:18-21（共有の review-rubrics.yaml の go3 も同じ）**
- 独自性が △ の時の総合判定が、どの規則にも無い。出力の形は独自性に △ を許し、rubric.md:31 は記載不足を「△ 以下」とするので、実際に起きる。HOLD にするかを決める。

## 指摘にしなかった物
- 「**絶対に実装セッション内で直接レビューしない**。必ず Agent ツールで…」（9 本の注意事項。research-deliverable-review は「このセッション内で直接採点しない」）: 人が置いた審査の gate で、理由が各 file の冒頭にある。CR-194 の判断と同じ。
- 「1〜2行」「70字以内」: 欄の形の指定。CR-194 の判断と同じ。
- 5〜6 軸の点の単純な足し算、出力の雛形、rubrics が無い環境の代替の表（写し同士は一致）、chatbot-operation.json の「Claude Haiku 4.5」（日付つきの逐語の引用）。
- mcp-server-review: profiles.json が引く ID は全部カタログにあり、`only_here`・`map` とも一致した。

## 3. skill ごとの件数
| skill | 件数 |
|---|---|
| review-ai-automation | 3（No.6・14・15） |
| review-blog | 8（No.2・3・4・8・9・10・14、原本の No.12） |
| review-business-idea | 3（No.5・10・14） |
| review-chatbot-operation-design | 3（No.7・14・15） |
| review-ops | 2（No.14・15。Low だけ） |
| review-oss-contribution | 3（No.14・15・17。Low だけ） |
| review-persona-analysis | 4（No.1・11・14・15） |
| review-proposal | 2（No.13・14。Low だけ） |
| review-specification | 3（No.13・14・15。Low だけ） |
| research-deliverable-review | 2（No.14・16。Low だけ） |
| mcp-server-review | 無し |

No.10・13・14・15 は複数の skill にまたがるので、表の合計は 17 を超える。

## 当てる時の注意
- 差分案に入れられるのは No.1〜9（High か Medium で flag でない物）。旧・新の文は上のとおり。
- skill を変えると review-skill の PASS の記録が失効し、再レビューが要る。
- 効果を確かめるなら、No.5 は business-idea の決まりどおりの企画書 1 本、No.9 は満点 100 で 85 点前後の記事 1 本を、直す前と後で採点して比べる。
