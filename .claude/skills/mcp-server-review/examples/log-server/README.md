# ログを DB に入れて問い合わせる MCP サーバーの見本

ログを SQLite に取り込み、Claude などの MCP クライアントから、時刻・重大度・出し元・語で絞って読むための小さな見本です。ログの種類は、読み取り関数を 1 つ書き、一覧に 1 行足せば増やせます。ディレクトリごと写して使います。

> **注意**: 取り込んだ DB には、元のログの本文がほぼそのまま入ります。伏せるのは下の表の形の秘密だけで、個人名やメールアドレスは残ります。DB は元のログと同じ扱いで置き、公開の repo に入れないでください。

節: いつ使うか・動かす・取り込みの決まり・ログの種類を足す・使い終わったら・秘密を伏せる決まり・守りの範囲・速さ・入れていない物・確かめた版と、変えた時の決まり・決まりの元

## いつ使うか

- **向く**: 同じログを何度も読む。複数のファイルを時刻の順に並べて見る。クライアントに、ログのディレクトリを直接読ませたくない。
- **要らない**: 数万行までのログを 1 度読むだけ。ログ解析の別のサーバーで、合成のログ（数万行まで）を使って比べた時、grep や Python でファイルを直接読む方式と、結論の正しさに差は無かった。読む量がもっと多い時に差が出るかは分かっていない。

| 答えられる問い | 答えられない問い |
|---|---|
| ある時間帯の、警告以上の記録を並べる | 1 時間ごとの件数の変わり方 |
| ある語を含む記録が何件あり、どこか | 2 つの種類の記録を組にして差を出す |
| どの出し元の記録が多いか | `attrs` の値での絞り込みと集計 |

右の問いが 2 回出たら、その問い専用の問い合わせを `log_db.py` に足し、`log_server.py` でツールにする。自由な SQL を受けるツールは、範囲と大きさを守りにくいので入れていない。

## 動かす

Python 3.11 以上。このディレクトリで打つ。DB とログは repo の外に置く。

```bash
python -m venv <環境のディレクトリ>
<環境の python> -m pip install -r requirements.txt

# 見本のログを取り込む（この道具だけなら pip install は要らない）
python -X utf8 log_db.py ingest --db <repo の外>/logs.db --logs samples --type jsonl jsonl.txt
python -X utf8 log_db.py ingest --db <repo の外>/logs.db --logs samples --type textline --utc-offset +09:00 textline.txt

# Claude Code に登録する（パスは全部、絶対パスで書く）
claude mcp add --transport stdio logs -- <環境の python> -X utf8 <このディレクトリ>/log_server.py --db <repo の外>/logs.db
```

Claude Code は、ファイルに書くツールとコマンドを打つツールも持つ。ログを読む session では、どちらも確認なしで使わせない（理由は「守りの範囲」）。

取り込みは 1 ファイル 1 行で結果を出す: `OK jsonl.txt: 4 件、伏せた値 2、UTC の時刻なし 1`。
登録したら「ログの DB に何が入っているか」「警告以上を時刻の順に」のように聞く。クライアントが選ぶ呼び出しは次のとおり。

| ツール | 使う時 | 例 |
|---|---|---|
| `log_describe_database` | 初めに 1 回。ファイル・件数・出し元・期間を見る。ファイルが 50 を超えたら、`next_file_offset` を渡して続きを見る | `{}`・`{"file_offset": 50}` |
| `log_search_records` | 条件で絞って一覧にする | `{"max_level": 3, "time_from": "2026-01-02T03:00:00+09:00", "text": "timeout"}` |
| `log_get_record` | 1 件の全部を読む | `{"file_id": 1, "record_no": 2}` |

重大度は 1 致命的・2 誤り・3 警告・4 情報・5 詳細。`max_level: 3` は警告より重い物の全部。

## 取り込みの決まり

- 違反が 1 件でもあれば、その回の全部を取り消す。終了コードは 0 = 入った・もう入っていた、1 = ログの中身が約束に合わない、2 = 引数・パス・DB の誤り、3 = 想定外の誤り。
- `--check` を付けると、確かめるだけで DB に書かない。
- 時差の無い時刻は、`--utc-offset` を付けると UTC に直す。付けなければ「UTC は分からない」と記録し、時刻の絞り込みから外す（外した数は応答に出る）。夏時間の切り替えをまたぐログは、切り替えの前後でファイルを分ける。
- 同じ中身のファイルは飛ばす。追記されたログや、時差を直したいログは、新しい DB に取り込み直す。
- 取り込みはツールにしていない。サーバーは読むだけで済み、元のログを読む権限も要らない。取り込みを忘れると、ツールの誤りの文が、打つコマンドを知らせる。

## ログの種類を足す

1. `log_types.py` に、パスを受けて 1 件ずつ `yield` する読み取り関数を書く。返す 8 つのキーは、ファイルの先頭の説明にある。文字コードと時刻の形は、この関数が決める。
2. `LOG_TYPES` に 1 行足す。`time` は、時差つきの datetime を返すなら `utc`、時差なしなら `local`。
3. `samples/` に、手で作った合成のログを置く。本物のログは置かない。
4. `python -X utf8 test_log_server.py` を流す。足した種類の見本が、約束に合うかも確かめる。

`log_db.py` と `log_server.py` は変えない。ただし、**1 件 1 行に入らない形**（1 つの時刻に数百の数値が並ぶ性能の記録など）は、この表に合わない。別の表と、その問い合わせを `log_db.py` に足す。

## 使い終わったら

1. 登録を外す: `claude mcp remove logs`
2. クライアントを終える。サーバーも一緒に止まる。止まっていないと、Windows では次の削除が失敗する事がある。
3. DB のファイルと、同じ場所に `<DB の名前>-journal` が残っていればそれも消す。ほかで使わないなら、仮想環境も消す。

この道具は、DB も元のログも消さない。

## 秘密を伏せる決まり

取り込む時に、次の語が下の形で出たら、**その文字列の残りを最後まで** `[REDACTED]` にする。元の値が要る時は、人が元のファイルの `record_no`（行の番号）の所を見る。

語: `password`・`passwd`・`secret`・`token`・`api_key`・`access_key`・`secret_key`・`private_key`・`authorization`・`passphrase`・`pwd`・`cookie`・`bearer`。大小文字と、`_` を `-` か空白にした物・省いた物も同じ。`publicKeyToken` と、作業ディレクトリの `PWD=/…` は外す。

| 形 | 例 |
|---|---|
| 語の後に `=`・`:`・`>`・`\|`（間の引用符・`]`・`)`・`*`・`` ` ``・空白は無視） | `password=…`・`"db_password": "…"`・`**password**: …`・`Authorization: Basic …`・`<password>…` |
| 語と引用符の後に `,`・`;`・空白 | `["--password","…"]`・`<add key="password" value="…"/>` |
| `-` か `<` で始まる語、または `Bearer` の後に空白 | `--password …`・`Bearer …` |
| 秘密鍵の塊の始まり（`--BEGIN` から `PRIVATE KEY` まで）の後の全部 | PEM の形の鍵の、見出しの後 |
| URL の `://` と `@` の間（後ろは残す。JSON の文字列の中の `:\/\/` は、後ろも全部伏せる。名前の側が鍵の事もあるので、名前も伏せる） | `https://…@host/` |
| `attrs` のキー、配列の前の要素、`name`・`key`・`field`・`header` の値、出し元の名前が、語で終わる（組の中では、その名前のほかの値を全部伏せる。`name` と `key` のような欄が 2 つとも語で終われば、どれが名前か決められないので、両方伏せる） | `{"token": …}`・`["--password", …]`・`{"name": "password", "value": …}`・`INFO password: …` |

語・記号・値の間に、端末の色や位置の指定（`ESC[0m`・`ESC(B`・`ESC]8;;…` など）か、幅の無い空白のような見えない文字が入っていても、記号と英数字が全角でも、同じに伏せる。

**伏せられない物**（ここと上の表に無い言い換えも、伏せられない）:

- ここに無い語（`パスワード：…`・`api.key=…`）、語の付いていない鍵、語の後に続きが付く名前（`password_old=`）、文の中の `password hunter2` と `[password, …]`、`/` で始まるパスワードの `pwd=/…`、`/` を含む URL の値（`https://u:a/b@host`）、`:` が無く、引用符か `<>` を含む URL の値（`https://a'b@host`。`:\/\/` の URL では、`:` があっても）
- 別の書き方にされた物: percent-encoding・base64・HTML の文字参照の中、`\u001b[0m` のように文字で書かれた色の指定、ESC の字だけが落ちた残り（`password[0m=`）、見た目の似た別の字の区切り（`∶`・`꞉`）
- 語と値が別の記録か、本文と `attrs` に分かれた物。1 行ずつ別の記録になった秘密鍵の本文も
- 語の途中に行の区切りの字（U+2028 など）が入った物と、壊れた文: 語が色や題名の指定の中にあり、語の後ろにも別の指定がある物（`ESC[password` の後や、`ESC]0;token` を BEL で閉じた後に `ESC[0m=`）、1 つの URL に半角と全角の `@` が並ぶ物

これらが出るログは、読み取り関数で先に直すか、`log_db.py` の `WORD` と `STEMS` に語を足す。

**伏せすぎる物**: `Token: expired at 10, retry on host-b` は `Token` より後ろが消える。`access key: rotated`・`"token_type":"bearer",`・`the bearer of …` の後ろも同じ。出し元の名前が `auth.token` のような記録は、本文の全部が消える。`{"name": "token", "key": "k1"}` は `k1` も消える。`f(token): …` のように、語の後が `)` と `:` の文も後ろが消える。`PWD: /home/a` と `{"PWD": "/home/a"}`、`ssh://git@host` の `git`、`https://host?mail=a@b` の `host` から `@` までも伏せる。URL の `://` と `@` の間に語があると（`https://x-access-token:…@host/path`・`x://host;password=…@…`）、`://` より後ろが全部消える。どのくらい消えるかはログによる（多さは測れていない）。取り込みの出力の「伏せた値」の数で見当を付け、困る時は語を外す。

**決まりを変えた時**: 語を足す・外す時は、`log_db.py` の `VERSION` も変える。前の決まりで作った DB には伏せていない値が残っているので、サーバーも取り込みも開かなくなる。新しい DB のパスに取り込み直し、件数を確かめてから、前の DB を自分で消す（自動では消さない）。

## 守りの範囲

- ログは信頼しない。SQL に見える文はただの文字として扱い、見えない文字は `\x1b` のような表記で返す（改行とタブは除く。異体字の選択子も見せるので、一部の漢字と絵文字の後に `\ufe0f` のような表記が付く）。問い合わせの接続は読むだけ。
- 要る権限は、取り込みがログの読み取りと DB の書き込み、サーバーが DB の読み取りだけ。鍵やネットワークは使わない。
- ログの中の指示にモデルが従う事は、防ぎきれない。応答の `notice` と、欄に分けた形で「データ」と示すだけなので、このサーバーと一緒に、書き込みのできるツールを無確認で使わせない。
- 長すぎて切れた欄の残りは、応答の `hint` が「人に頼む」と案内する。元のログを読めるクライアントが自分で開く事は止められないので、元のログは、クライアントが読めない所に置く。
- `--logs` の外のファイルは読まない（リンクの先も確かめる）。ネットワークのパスは受けない。`\\host` のような書き方は触る前に断る。ネットワークを指すドライブとリンクは、先をたどってから断るので、相手に触る事がある。
- 想定外の誤りの文は、サーバーの stderr に出る。パスやログの一部が入り、クライアントの記録に残る事がある。
- DB のファイルを直接開く人からは守れない。自分だけが読めるディレクトリに置く。確かめ方は、Windows では `icacls <DB>`、ほかでは `ls -l <DB>`（直すのは `chmod 600 <DB>`）。

上限（どれも暫定の値。変える時は、数を区切りなしで 3 つの `log_*.py` から探す。欄の上限は、切れたかを見分けるために `substr` が 1 多い数で読む所も一緒に変える。1 MiB は `1 << 20`）: 1 回の応答 12,000 字（同じ中身を、構造と文の両方で返す。12,000 字は、それぞれの JSON の大きさ）、一覧の本文 300 字、1 件の本文 7,000 字、`attrs` 3,000 字、一覧 1 回 100 件（ファイルは 50 件）、引数の `source` と `text` 200 字・`type` 32 字・時刻 64 字、1 回 5 秒、60 秒に 60 回、ログの 1 行 1 MiB。

## 速さ

合成のログ（1 行 90 字ほど）を、2026-12-28 に Windows 11 の端末で測った（取り込みは 1 回、問い合わせは 3 回の一番速い値）。ほかの作業も動いている端末なので、目安として読む。

| | 10 万件 | 100 万件 |
|---|---|---|
| 取り込み | 8.5 秒 | 61.9 秒 |
| 元のログ → DB の大きさ | 8.9 → 23.0 MB | 89.4 → 231.4 MB |
| `log_describe_database` | 0.15 秒 | 0.81 秒 |
| 本文の語で絞る（当たらない語） | 0.1 秒 | 0.91 秒 |
| 時間帯と重大度で絞る | 0.03 秒 | 0.04 秒 |

表のログは英数字だけの行。日本語や色の指定が入った行は、伏せる語を探す手間が増え、取り込みが 2 倍ほどかかる（2026-12-30 に同じ端末で測ると、10 万件で、英数字だけの行は 6〜7 秒、日本語と色の行は 12 秒ほど。問い合わせは測っていない）。

100 万件までは、1 回 5 秒の上限に余裕がある。もっと多い時は、時間帯か種類で絞る。それでも足りなければ、本文の全文の索引を足す。

## 入れていない物

- **評価の問いの集まり**（`mcp-server-authoring.evaluation.realistic-read-only-tasks`）: 見本のログで作っても、本物のログでの良し悪しは測れない。写した先で、本物の問いを使って作る（下の「変えた時の決まり」の 6）。
- **応答の形を選ぶ引数**（`mcp-server-authoring.response.format-option`）: 短い一覧と 1 件の全部を、2 つのツールに分けてある。
- **本文の検索の索引**（`log-analysis.index.full-text-for-messages`）: 上の件数までは要らない。

## 確かめた版と、変えた時の決まり

依存の新しい版で壊れても、自動では気づかない（写す元の repo の CI は、SDK を使う試験を飛ばす。写した先では、CI に SDK を入れるかを決める）。確かめた版はこれ:

- Python 3.11.9（Windows 11）
- anyio 4.16.0、jsonschema 4.26.0、mcp 2.4.1、mcp-types 2.4.1、pydantic 2.14.4、pydantic_core 2.50.5、starlette 1.11.2、typing_extensions 4.16.0、uvicorn 0.58.0
- ほかの依存: annotated-types 0.8.0、attrs 26.1.0、cffi 2.1.1、click 8.5.1、cryptography 51.0.1、h11 0.16.0、httpcore2 2.18.2、httpx2 2.18.2、idna 3.22、jsonschema-specifications 2025.9.1、opentelemetry-api 1.46.2、pycparser 3.12、PyJWT 2.15.1、python-multipart 0.0.37、pywin32 312、referencing 0.37.0、rpds-py 2026.9.1、sse-starlette 5.0.0、truststore 0.10.5、typing-inspection 0.4.5

見本を変えたら、次の順で確かめる。写した先でも、初めの commit の前に 1 度行う。

1. 上の版の一覧を直す。
2. `git add` し、作業ツリーとの差が無い事を見る。
3. `requirements.txt` の SDK を入れた環境で `python -X utf8 test_log_server.py` を流す。`skipped` が出たら、その版の SDK が入っていない。
4. 流した環境の版が 1 と違っていたら、書き直して初めからやる。
5. commit の文に `sdk-test: OK <件数> 件 skip 0 / mcp <版> / Python <版>` と書く。
6. 写した先では、使い始める前に、自分のログで答えの分かっている問いを 10 ほど作り、クライアントに答えさせて、呼んだツールと答えを確かめる。

`log_server.py` は、知らない引数を拒むために、公式の文書に約束の無い SDK の口を 2 つ使う（`arg_model` と `parameters`）。SDK の版を変えた時は、`test_unknown_argument_is_refused` を見る。

## 決まりの元

`mcp-server-review` skill が使う 2 つのカタログ（MCP サーバーの作り方の一般 `mcp-server-authoring` と、ログ解析 `log-analysis`）の項目に沿う。項目の文と出典は、カタログを ID で引く。写した後の審査も、同じ skill の観点の組 `log-analysis` でできる。

| この見本の決まり | 項目の ID |
|---|---|
| ツールを、作業の単位の 3 つにする | `log-analysis.mcp.workflow-sized-tools`・`mcp-server-authoring.design.workflow-sized-tools` |
| 名前に `log_` を付け、動詞で表す | `mcp-server-authoring.design.namespaced-tool-names`・`log-analysis.mcp.namespaced-described-tools` |
| 読むだけの注釈を 4 つとも付ける | `mcp-server-authoring.design.tool-annotations` |
| 説明とサーバーの指示に、いつ使うか・限界を書く | `mcp-server-authoring.description.what-when-params-limits`・`mcp-server-authoring.description.server-instructions` |
| 時刻の前後は、入力の形でなくコードで確かめる | `mcp-server-authoring.input.no-root-combinators` |
| 知らない引数・範囲の外を拒み、時刻は時差つきだけを受ける | `mcp-server-authoring.input.strict-schemas`・`log-analysis.mcp.strict-inputs` |
| 一覧は件数と続きの番号を返し、応答の全体に上限を置く | `mcp-server-authoring.response.paginate-with-metadata`・`mcp-server-authoring.response.fit-client-limits`・`log-analysis.mcp.paginate-and-limit` |
| 返す形を宣言し、構造でも返す | `mcp-server-authoring.response.structured-output` |
| 件数と絞り込みはコードで数える | `mcp-server-authoring.response.compute-in-code`・`log-analysis.mcp.compute-in-code` |
| 誤りは結果の中で、次の操作まで言う。内部の中身は出さない | `mcp-server-authoring.errors.actionable-in-result`・`mcp-server-authoring.errors.no-internal-details`・`log-analysis.mcp.actionable-errors` |
| パスと引数を確かめ、呼び出しの数を制限する | `mcp-server-authoring.security.validate-inputs`・`log-analysis.mcp.server-security` |
| 記録は stderr だけに出す | `mcp-server-authoring.transport.stdio-logs-to-stderr` |
| ログの本文をデータとして返す | `log-analysis.mcp.log-text-is-untrusted` |
| 秘密は、DB に入れる前に伏せる | `log-analysis.mcp.keep-sensitive-out-of-context` |
| 共通の列と `attrs` に分け、元の重大度の文字も残す | `log-analysis.storage.common-core-plus-attributes` |
| 元の時刻・UTC・UTC の根拠の 3 つを持つ | `log-analysis.storage.utc-with-known-offset` |
| 元のファイルと行の番号で、元の行に戻れる | `log-analysis.storage.when-where-who-what` |
| まとめて書き、同じファイルは飛ばし、版の違う DB は開かない | `log-analysis.storage.bulk-insert-in-transactions`・`log-analysis.storage.idempotent-ingest`・`log-analysis.storage.schema-version` |
| 値はプレースホルダで渡し、読むだけの接続で、時間の上限を置く | `log-analysis.storage.bind-parameters`・`log-analysis.query.read-only-connection`・`log-analysis.query.time-and-size-limits` |
| 並びを決め、時刻と出し元に索引を置く | `log-analysis.query.deterministic-order`・`log-analysis.index.match-query-patterns`・`log-analysis.index.covering-for-hot-queries` |
