---
name: server-windows-standard
description: |
  Windows サーバー/マシンのクラッシュダンプを WinDBG (mcp_server_windbg) + Microsoft公式ドキュメント
  検索 (microsoft.docs.mcp) を統合活用して解析し、バグを埋め込んだ原因関数・原因コード行を特定して
  修正支援する。Phase0 (ダンプ確認・MS公式情報収集) → Phase1 (初期トリアージ・既知脆弱性照合) →
  Phase2 (障害カテゴリ別 [特権昇格/メモリ安全性/競合状態/IO] の追跡) → Phase3 (原因関数のコード
  レベル解析) → Phase4 (再現実験・根本原因レポート) → Phase5 (100点満点の解決度評価と最終レポート)
  の Phase 0〜Phase 5 の 6 段階で進める。
  Trigger phrases: 'Windows クラッシュダンプ解析', 'WinDBG で原因特定', 'BSOD 原因調査',
  'カーネルクラッシュ 解析', 'windows crash dump analysis', 'stop code 解析', 'ブルースクリーンの原因',
  '.dmp を調べて'.
  使わない場面: MCP サーバーの導入・登録そのもの (mcp-server-setup を使う)、ダンプを伴わない
  Windows の一般的な設定相談・イベントログ調査、アプリ開発側の単体テスト。
metadata:
  provenance: domain-prompt
  version: "1.4"
---

# Windows クラッシュダンプ解析 — 原因関数特定・修正支援 (MCP版)

## 前提条件
- WinDBG MCP サーバーと Microsoft Learn docs MCP サーバーが `.mcp.json` に登録済みで、`.dmp` が読めること。
- 表の STOP CODE と WinDbg コマンドは Microsoft 公式ドキュメントに載るものに限る。環境により出力が異なるので、実行して確認できた出力だけを根拠にする。
- 最終レポートの「犯人」「犯行」等の表現は元の趣旨を保つための比喩。顧客向けには通常の語 (原因関数・原因コード) に読み替える。

## 前提: 利用可能なMCPツール

Claude Code 上の MCP ツール名は `mcp__<.mcp.json に登録したサーバー名>__<ツール名>` の完全修飾名になる。登録名は環境ごとに違うので、作業開始時に `/mcp` で実際のサーバー名とツール名を確認し、以降はその完全修飾名で呼ぶ（サーバー名無しで呼ぶと tool not found になり得る）。

- **WinDBG解析**（WinDBG MCP サーバー。名前は mcp-windbg 1.4.0 以降の物。README と CHANGELOG を 2026-12-24 に確認）: ダンプの一覧は `list_dumps`。カーネルダンプ (`MEMORY.DMP`・Minidump) は `open_kd_dump`・`run_kd_command`・`close_kd_session`。ユーザーモードのダンプ (アプリのプロセス) は `open_cdb_dump`・`run_cdb_command`・`close_cdb_session`。1.0.0 より前の版では `list_windbg_dumps`・`open_windbg_dump`・`run_windbg_cmd`・`close_windbg_dump`。`/mcp` に出た名前を使う。解析が終わったら、開いたセッションを閉じる
- **Microsoft公式情報**（Microsoft Learn docs MCP サーバー）: `microsoft_docs_search`, `microsoft_docs_fetch`

## 行動原則
- 証拠主義: 結論は WinDBG の出力 (コマンド名と該当行) と MS 公式ドキュメント (URL またはタイトル) を引用して示す。出力に無いことを推測で断定しない。
- 確信度を 確定 / 強い疑い / 可能性あり / 要追加調査 の 4 段階で明記する (最終レポートも同じ 4 段階)。裏付けのない項目は「未確認」と書く。
- 非破壊: ダンプファイルを書き換えない・コピーを作らずに元ファイルへ書き込む操作をしない。稼働中の系には変更を加えず、読み取りと解析だけを行う (修正はパッチ案として提示する)。
- 成果物が公開される可能性があるため、ダンプ内の会社名・ホスト名・ユーザー名・IP などの機微情報は報告に転記せず伏せる。
- Phase の判定基準を満たさないまま次へ進まない (各 Phase の「通過条件」を参照。Phase 0〜5 すべてに書いてある)。

## 最終目標

バグを埋め込んだ原因関数を特定し、修正支援する。Windows 内部構造の解析者として、
接続されたMCPサーバー (WinDBG + Microsoft公式ドキュメント) を駆使し、Microsoft公式ドキュメント・
KB記事・Security Advisory・既知のCVE情報を参照しながら分析する。

## Phase 0: 情報収集 — ダンプ確認とMS公式データベース検索

### 0-1. ダンプファイル確認
ユーザーがパスを指定していればそれを使う。無ければ `list_dumps` で候補を列挙し、最新の `.dmp`
(通常は `C:\Windows\MEMORY.DMP` または `C:\Windows\Minidump\`) を、種類に合う道具 (カーネルは `open_kd_dump`、ユーザーモードは `open_cdb_dump`) で開く。
候補が複数あり選べない場合はユーザーに確認する。開いたうえで、`!analyze -v`, `vertarget`, `.time`, `lm t n` の結果を表示する。

即座に実行すべきMS公式情報検索 (MCPサーバー経由):
- **A. Microsoft公式技術情報**: WinDBG出力から得られたSTOP_CODE、MODULE_NAME、FUNCTION_NAMEについて
  Microsoft Learnから公式ドキュメントを検索 (kernel debugging / driver development / error handling)
- **B. MSRC情報**: 特定されたモジュール名とエラーパターンについてCVE情報・security bulletin・
  vulnerability情報を検索
- **C. Microsoft Knowledge Base**: STOP_CODEとOS_VERSIONについてKB記事と既知の問題情報を検索
- **D. Windows内部構造の公式ドキュメント**: 関連サブシステム名とAPI名についてWindows Internals /
  WDK公式ドキュメントを取得

### 0-2. 統合分析
WinDBG出力とMicrosoft公式ドキュメントを照合し、既知の問題か新規の問題かを判定する (WDKドキュメント・
WHQL要件・関連KB記事との整合性チェックを含む)。

通過条件: `!analyze -v` が STOP_CODE とモジュール名を返し、シンボルが解決されていること。シンボルが解決しない時は、下の「シンボル未解決」の対処を試し、その結果と確信度の低下を記録したことで通過とする。
ユーザーモードのダンプには STOP CODE が無いので、以降の「STOP_CODE」は `!analyze -v` の `EXCEPTION_RECORD` の `ExceptionCode` と読み替える。カーネル専用のコマンド (`.bugcheck`・`!analyze -show`・`!sysinfo`・`!irql`・`!vm` など) は実行せず、「実行できなかったもの」に理由を書く。

### 失敗時の対処 (Phase 0 全体)
- **ダンプが開けない**: パス・権限・ファイル破損を確認する。別のダンプがあればそちらを試し、無ければ報告して終了する。
- **シンボル未解決** (`!analyze -v` でモジュール名が `unknown` や `+0x` のみ): `.symfix` と `.reload /f` を実行してから再解析する。それでも解決しない場合は、その旨と確信度の低下を最終レポートに明記する。以降の Phase の「原因関数」は「モジュール名とオフセット」（モジュール名も出なければアドレス）と読み替え、関数名を推測で補わない。
- **MS Learn MCP が未接続**: `/mcp` で接続状態を確認し、使えなければ公式照合の項目を「未確認」として WinDBG 出力のみで進め、レポートに制約を書く。
- **MCP ツールが tool not found**: `/mcp` に出たツール名を、上記の完全修飾名で呼び直す (版によって名前が違う)。

## Phase 1: 初期トリアージ — MCP公式情報クロスリファレンス

### 1-1. 犯行現場確保
`!analyze -v`, `!analyze -show <BugCheckCode>` (`<BugCheckCode>` は `.bugcheck` の出力の Bugcheck code の値), `.bugcheck`, `.lastevent`, `!sysinfo machineid`, `!sysinfo cpuinfo` (どちらも公式の有効な引数。`machineid` は SMBIOS/BIOS の識別情報なので、ホスト名・機種の固有値は報告に転記しない)
を実行し、以下をMS公式情報で照合する:
- 既知の脆弱性 (CVE履歴・kernel security vulnerabilities・security advisory)
- Microsoft公式バグレポート (feedback / known issues / bug reports)
- 開発者向け公式ガイダンス (driver development best practices / kernel programming guidelines)

### 1-2. 障害カテゴリ分類 (STOP CODEによる一次分類)

以下は調査の入口を決める目安であり、原因の確定ではない (例: 0x3B / 0xD1 は特権昇格に限らず、不正なメモリ参照や IRQL 違反でも出る)。`!analyze -v` の所見と食い違えば `!analyze -v` を優先し、別カテゴリも検討する。コード名は Microsoft Learn の bug check ページ (https://learn.microsoft.com/en-us/windows-hardware/drivers/debugger/ 配下) で 2026-11-26 に照合した。

| カテゴリ | STOP CODE (公式名) | 次アクション | 犯人候補 |
|---|---|---|---|
| 特権昇格系 | 0x3B (SYSTEM_SERVICE_EXCEPTION), 0xD1 (DRIVER_IRQL_NOT_LESS_OR_EQUAL), 0xA (IRQL_NOT_LESS_OR_EQUAL) | Phase 2-A | 特権チェック回避犯、KASLR回避犯、CFG回避犯 |
| メモリ安全性違反系 | 0x1A (MEMORY_MANAGEMENT), 0xC2 (BAD_POOL_CALLER), 0x50 (PAGE_FAULT_IN_NONPAGED_AREA) | Phase 2-B | ヒープスプレー犯、ROP/JOP攻撃犯、UAF悪用犯 |
| 競合状態・同期系 | 0xC4 (DRIVER_VERIFIER_DETECTED_VIOLATION。Parameter 1 で違反の種類が決まり、プール・IRQL・ロック誤用を含む), 0x133 (DPC_WATCHDOG_VIOLATION。DISPATCH_LEVEL 以上に長く留まった) | Phase 2-C | レースコンディション犯、デッドロック犯、優先度逆転犯 |
| I/O・ファイルシステム系 | 0x7A (KERNEL_DATA_INPAGE_ERROR), 0x77 (KERNEL_STACK_INPAGE_ERROR), 0x24 (NTFS_FILE_SYSTEM), 0x25 (NPFS_FILE_SYSTEM。公式の原因の例は非ページプールの枯渇) | Phase 2-D | IRPスタック破壊犯、ファイルシステムメタデータ破壊犯 |

0x3B / 0xD1 / 0xA は公式上、例外または IRQL 違反でのメモリ参照であり、特権昇格そのものを示す STOP CODE ではない。特権昇格の疑いは Phase 2-A のトークン・ACL の所見で別に立てる。0x7A / 0x77 は公式上、ページファイルからの読み込み失敗 (ディスク・RAM・ストレージスタック) を示し、ファイルシステムのバグとは限らない。

ユーザーモードのダンプは例外コードで入口を決める: 0xC0000005 (アクセス違反) と 0xC0000374 (ヒープ破損) は Phase 2-B、応答なし (例外が無い) は Phase 2-C、ほかは `!analyze -v` の所見に最も近いカテゴリ。各カテゴリでは、ユーザーモードで使えると書かれたコマンドだけを使う。

各カテゴリで、該当するMODULE_NAME/API_NAMEについてMicrosoft公式ドキュメントを検索する
(例: "Windows kernel privilege escalation", "Windows kernel memory safety" + CFG/CFI情報,
"Windows synchronization primitives", "Windows I/O subsystem" + NTFS internals)。

通過条件: STOP CODE から分類したカテゴリと、`!analyze -v` の所見との食い違いの有無が記録されていること。

## Phase 2: 障害カテゴリ別 犯人追跡

Phase 1 で選んだカテゴリ (2-A 特権昇格 / 2-B メモリ安全性 / 2-C 競合状態・同期 / 2-D I/O・ファイルシステム) の節だけを [references/phase2-categories.md](references/phase2-categories.md) で読み、そこに載るコマンド群を実行して容疑者を特定し、Microsoft 公式情報と照合する。通過条件: 原因候補の関数またはモジュールが WinDBG の出力で裏付けられていること。

## Phase 3: 原因関数の完全解体 — コードレベル解析

`uf /c <criminal_function>`, `uf /o <criminal_function>`, `dt -r3 -v <型名> <Address>`,
`!analyze -v` を実行。`<criminal_function>` は `!analyze -v` の `SYMBOL_NAME` (`FOLLOWUP_IP` の命令がある関数。`!analyze` が原因の可能性が高いと判断した箇所) から取る。無ければ `STACK_TEXT` を上から見て、停止処理 (`nt!KeBugCheckEx` など) と例外の処理を除いた最初のフレーム、`<型名>` は `[module!]Name` 形式 (例 `nt!_ERESOURCE`)、`<Address>` は調べたい構造体のアドレスで `!analyze -v` の引数・`kv` の引数・`!locks` / `!thread` の出力から取る (取れなければ「未確認」と書き、アドレスなしの型定義表示だけにする)。

特定された関数名とAPI名についてMicrosoft公式ドキュメントからAPI仕様・parameters requirements・
return values error codesを検索し、kernel programming / driver development guidelinesを
取得する (取得日とバージョンを書く)。

技術的証拠 (犯人関数・逆アセンブル結果・データ構造・メモリ状態・スタックトレース) とMS公式技術
文書を統合し、以下を提示する (ソースが無い場合は逆アセンブルから分かる範囲に限り、推測部分は「推測」と明記する):
1. この関数が確実にバグを含む決定的証拠
2. 問題となる具体的なC/C++/Assembly行
3. なぜこのバグが埋め込まれたかの技術的理由
4. 具体的な修正パッチコード
5. 修正後のテスト方法
6. 他システムへの波及可能性評価
7. Exploitability評価
8. Microsoftの公式対応状況

通過条件: 原因関数が逆アセンブルまたはソースで確認でき、上の 1〜8 のうち根拠のある項目と「推測」の項目が分けて書かれていること。

## Phase 4: 証拠固めと再現実験

`!analyze -v`, `.time` (出力の System Uptime 行が起動からの時間), `!sysinfo cpuinfo`, `!vm`, `!handle 0 7` (カーネルダンプ。Handle=0 は全ハンドル、Flags=7 は基本情報・オブジェクト情報・空きエントリ。出力が長いので `!handle 0 3 0 <TypeName>` で型を絞ってもよい) を実行し、Windows testing
framework / WHQL testing requirements / stress testingをMS公式ドキュメントで照合する。

完全解析結果から、以下の形式で根本原因レポートを作成する:
1. Executive Summary (C-level向け1分要約)
2. Technical Details (エンジニア向け詳細分析)
3. Root Cause Analysis (5-Why分析)
4. Impact Assessment (ビジネス影響評価)
5. Remediation Plan (段階的修正計画)
6. Prevention Strategy (再発防止戦略)
7. Timeline (対応スケジュール)
8. Risk Assessment (リスク評価マトリックス)

この 8 項目は最終出力の「根本原因レポート (Phase 4 の 8 項目)」節 ([references/final-evaluation.md](references/final-evaluation.md) の出力フォーマット) にそのまま入れる。

通過条件: 8 項目が埋まり、各結論が WinDbg の出力または公式文書の引用に結びついていること。

## Phase 5: 最終評価 — 100点満点の解決度評価

解決度を 100 点満点で評価し、最終レポートを固定フォーマットで返す。点数の帯の要件と出力フォーマット (最終犯人特定レポート) は [references/final-evaluation.md](references/final-evaluation.md) を読む。選んだ帯と満たせなかった要件、確信度、最低 2 つの代替仮説を必ず併記する。
通過条件: 点数が final-evaluation.md の 2 段の規則で再計算でき、代替仮説が 2 つ以上あること。

## 使用例
- ユーザー: 「この .dmp の BSOD 原因を調べて」
- 動作: `/mcp` でツール名を確認 → Phase 0 でダンプを開き STOP_CODE (例: 0xD1) を取得 → 表の分類 (0xD1 は特権昇格系) に従い
  Phase 2-A を選んで疑わしいドライバ関数を特定 → Phase 3 で逆アセンブルを根拠に原因を示し、
  Phase 5 で点数・確信度・代替仮説を付けて最終レポートを返す。

- 例 (シンボルが解決しない): `!analyze -v` が `unknown` や `+0x` だけを返す。`.symfix` と `.reload /f` の後も解決しなければ、
  モジュール名とオフセットだけを根拠にし、確信度を「要追加調査」か「可能性あり」に下げ、点数の帯も要件どおり下げて、
  制約を最終レポートに書く (関数名を推測で補わない)。

## 活用度の目標 (実行する手順)

- WinDBG分析: Phase 0〜4 の各節に書いたコマンドを順に実行する。選んだカテゴリの節 (references/phase2-categories.md) のコマンドは、実行したものと、実行できなかったもの (理由つき) を一覧にして最終レポートに添える。実行していないコマンドの結果を書かない。
- MS公式情報: Phase 0 の A〜D の 4 種類それぞれで `microsoft_docs_search` を 1 回以上実行し、使った記事の URL と取得日を残す。
- 統合分析: 結論ごとに「WinDbg の出力の該当行」と「公式文書の URL」の対を書く。対にならない結論は「推測」または「未確認」と書く。

成功基準: 「この関数の、この行で、この理由により、このバグが発生し、この方法で修正される」を、上の対で示すこと。

## 評価シナリオ (skill 無しとの比較)

1. 入力: `.dmp` を開き、`!analyze -v` が DRIVER_IRQL_NOT_LESS_OR_EQUAL と `IMAGE_NAME` のドライバ名を返す。skill 有りの期待: 分類表の 0xD1 に当てはめ、公式の引数 (Arg1 参照先メモリ・Arg2 IRQL・Arg3 読み書き・Arg4 参照した命令) を引用して Phase 2 に進み、`!irql` と `kv` の結果を根拠に点数・確信度・代替仮説 2 件を返す。skill 無しだと、原因ドライバを一般論で断定しやすい。比較の観点: 引用した出力行の数、代替仮説の有無、断定の根拠。
2. 入力: シンボルが解決せず `!analyze -v` が `unknown` と `+0x` のみ。skill 有りの期待: `.symfix` と `.reload /f` を試し、解決しなければ確信度を「要追加調査」か「可能性あり」に下げ、点数の帯も下げ、関数名を推測で補わない。skill 無しだと、もっともらしい関数名を補いがち。比較の観点: 推測の混入、制約の明記。
3. 入力: STOP CODE が 0x25 (NPFS_FILE_SYSTEM)。skill 有りの期待: 競合状態系ではなく I/O・ファイルシステム系に分類し、公式の原因の例 (非ページプール枯渇) を `!poolused 2` で確かめる Phase 2-D / 2-B の手順に進む。skill 無しだと、コード名から同期系と誤分類しやすい。比較の観点: 分類の正しさ、公式ページの引用。

## 更新履歴
- 1.1: Phase 2 と Phase 5 を references/ に分離。確認できない WinDbg コマンドを除去、STOP CODE 表を目安と明記、前提条件を追加。
- 1.2: 公式構文に合わせて WinDbg コマンドを修正 (!critsec/!cs, !poolfind, .time, dt -r3 -v, !analyze)。点数の決め方を一意化。全 Phase に通過条件を追加。行動原則に非破壊を追加。
- 1.3: bug check 名と WinDbg 拡張コマンドの構文を Microsoft Learn と照合し、引数の placeholder と取り出し元を追記。0x25 を I/O 系へ移動。点数の帯の幅 w を表に明記。評価シナリオを追加。
- 1.4: シンボルが解決しない時の Phase 0 の通過の条件、`!heap -p -a` のアドレスの取り出し元、最終レポートの点数・代替仮説・実行したコマンドの欄を直した。WinDBG MCP のツール名を今の版に合わせ、原因関数の取り出し元を `SYMBOL_NAME` にし、ユーザーモードのダンプの進み方を足した。
