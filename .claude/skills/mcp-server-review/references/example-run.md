# 通しの例（依頼から記録と報告まで）

作り物のサーバー `weather-tools`（天気を返すツールが 2 つ、stdio）の例。書き方を示すだけの物で、判定の見本ではないので、レビュアーには渡さない。判定の行は 3 項目だけを抜き出した。実物では、組の全項目を書く。

1. 依頼: 「`<対象のパス>` の MCP サーバーをレビューして」
2. 手順 1 で集めた事実:
   - ツールの定義は `server.py:20` から、サーバーの指示は `server.py:8`。転送は stdio。ログを DB に入れる物ではない
   - 直さない理由の置き場は `README.md` の「決めた事」
3. 手順 2 の組: `general`
4. 手順 3 の返答（抜き出し）:

   ```text
   profile | general | 天気の API を呼ぶだけで、ログも DB も扱わない（server.py:20）
   mcp-server-authoring.security.credentials | FAIL | server.py:12 に API の鍵の値が書いてある（grep で key・token・secret を探した）
   mcp-server-authoring.response.format-option | FAIL | server.py:31 返す形を選ぶ引数が無い。README.md:40 の「応答は 1 行だけなので要らない」は妥当
   mcp-server-authoring.security.local-http-binding | N/A | server.py:50 は stdio だけで、HTTP で待ち受けない
   ```

5. 手順 4: 1 行目を除いた ID を一覧と突き合わせ、欠けが無い事を確かめた
6. 手順 5: 件数を数え直し、must の FAIL が 1 件あるので全体は FAIL。`--check` が終了コード 0 になった記録:

   ```json
   {
     "schema": "review-record/v1",
     "skill": "mcp-server-review",
     "reviewed_at": "2027-01-01T09:00:00+09:00",
     "target": {"description": "weather-tools の MCP サーバー", "path_or_url": "<対象のパス>"},
     "verdict": "FAIL",
     "blocking_findings": ["mcp-server-authoring.security.credentials: API の鍵の値がソースにある"],
     "criteria": [
       {"id": "mcp-server-authoring.security.credentials", "result": "FAIL", "summary": "server.py:12 に API の鍵の値が書いてある（grep で key・token・secret を探した）"},
       {"id": "mcp-server-authoring.response.format-option", "result": "FAIL", "summary": "直さない理由が妥当: 応答は 1 行だけ（README.md:40）"},
       {"id": "mcp-server-authoring.security.local-http-binding", "result": "N/A", "summary": "HTTP で待ち受けない（stdio だけ。server.py:50）"}
     ],
     "summary": "組は general（ログも DB も扱わない。server.py:20）。must の FAIL 1 件、should の FAIL 1 件（直さない理由が妥当）"
   }
   ```

7. 手順 6 の報告:

   ```text
   合否: FAIL（観点の組: general。理由: ログも DB も扱わない）
   FAIL: must 1、should 1（うち直さない理由が妥当: 1）、may 0
   直す物: mcp-server-authoring.security.credentials: 鍵を環境変数に移す（server.py:12）
   指摘だけ（合否に数えない物）: 無し
   記録: <対象の repo の完全パス>/.claude/review-history/mcp-server-review/20270101-090000.json（--check: 終了コード 0）
   ```
