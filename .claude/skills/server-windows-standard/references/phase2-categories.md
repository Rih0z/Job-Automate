# Phase 2 障害カテゴリ別の追跡手順

SKILL.md から分離した詳細。Phase 1 の分類で選んだカテゴリの節だけ読む。

コマンドの構文と意味は Microsoft Learn の WinDbg コマンド一覧（https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/ 配下の各コマンドのページ）で 2026-11-26 に確認した。引数の `<...>` は placeholder で、右に「取り出し元」を書く。取り出し元が無い値は推測せず「未確認」と書く。

## Phase 2: 障害カテゴリ別 犯人追跡

各カテゴリで共通のパターン:
1. 該当するWinDBGコマンド群を実行して容疑者を特定する
2. Microsoft公式セキュリティ/技術情報と照合する (MCP経由)
3. 統合分析で、関数・STOP Code・Exception Address・IRQL等の技術分析とMS公式ドキュメントを
   突き合わせ、以下を確認する: 制約事項の確認・WDF仕様との整合性・CFG/CET対応状況・最新の
   Security Mitigationとの関係・類似CVE事例。犯人特定要求として、コード行レベルの問題箇所・
   セキュリティ境界の違反パターン・Attack surface・修正すべき具体的API呼び出しを求める。

### Phase 2-A: 特権昇格
実行するコマンド (カーネルダンプ):
- `!process 0 7`: 全プロセスを詳細表示 (Process=0 は全プロセス、Flags=7 は時間統計・スレッド・待ち状態)。出力が長いので、疑わしいプロセスの `Token` 行のアドレスと `PROCESS` 行のアドレスを控える。
- `!thread <ThreadAddress>`: `<ThreadAddress>` は `!process 0 7` の `THREAD` 行、または `!analyze -v` の現在スレッド。省略すると現在のスレッド。
- `!token <TokenAddress>`: `<TokenAddress>` は `!process <ProcessAddress> 1` の `Token` 行。省略または 0 で現在スレッドのトークン。`-n` (友好名表示) はユーザーモード専用。トークンの特権情報 (Privs) もここで確認する。
- `!acl <Address> [Flags]`: `<Address>` は ACL の 16 進アドレス。`!sd` で得た SECURITY_DESCRIPTOR の DACL のアドレス (未確認: 出力にアドレスが直接出るかは環境依存。出なければ本引数は使わず `!sd` の出力だけを根拠にする)。Flags=1 で SID の友好名を併記する。
- `!sd <Address> [Flags]`: `<Address>` は SECURITY_DESCRIPTOR のアドレス。アドレスの取り出し手順は公式の「Determining the ACL of an Object」(https://learn.microsoft.com/en-us/windows-hardware/drivers/debugger/determining-the-acl-of-an-object) に従う (本 skill では取り出し方を独自に定めない)。Flags=1 で友好名を併記する。
- `kv`: 現在スレッドのスタック。
- `!irql [Processor]`: ダンプ取得直前の IRQL。`<Processor>` はプロセッサ番号で、省略すると現在のプロセッサ。
- `uf /c <疑わしい関数名>`: 関数名の取り方は SKILL.md の Phase 3 の `<criminal_function>` と同じ (`!analyze -v` の `SYMBOL_NAME`)。
- `!analyze -hang -v`: ハング向けの解析 (カーネルでは保持ロックと DPC キューを調べる)。
- `!locks -v [Address]`: ERESOURCE ロック。`<Address>` は省略可 (全ロック)。
- `dt nt!_TOKEN <TokenAddress>` など `dt <型名> -r3 <Address>`: 構造体の中身を見る。

Windows Security Model / access control / TOKEN_TYPE、Exploit Guard / Kernel CFG / セキュリティ緩和策をMS公式ドキュメントで照合する。

### Phase 2-B: メモリ安全性
- `!heap -p -a <Address>`: `<Address>` は調べたいヒープのアドレスで、`!analyze -v` の例外の情報 (アクセス違反なら `Parameter[1]` の参照先アドレス) や `kv` の引数から取る。page heap が有効なプロセスで使う。ユーザーモードのダンプ向けで、カーネルダンプでは使えない。
- `!heap -flt s <Size>`: `<Size>` は調べたい割り当てサイズ (16 進)。ユーザーモード向け。`-flt` は版によって無い場合があり、`!heap -?` で確認する。
- `!poolused 2`: プールタグ別の使用量を、非ページプール使用量順に並べる。Flags の 2 は非ページ順、4 はページ順 (2 と 4 は併用不可)。
- `!poolfind <Tag> [PoolType]`: `<Tag>` は 4 文字のプールタグで、`!poolused` の出力または `!analyze -v` の出力から取る。PoolType は 0=NonPaged (既定) / 1=Paged / 2=Special / 4=Session。実行に長時間かかることがある。
- `!verifier 4 [Quantity]`: Driver Verifier の fault injection 記録を表示する。Driver Verifier が有効だったダンプでのみ意味がある。`<Quantity>` は表示件数 (省略時 4 件)。プールの割り当て状況の確認には `!verifier 1` を使う。
- `!analyze -hang -v`: 上記と同じ。

Windows memory management / heap corruption detection / CFI / Intel CET Windows support、secure coding practicesをMS公式ドキュメントで照合する。Heap Manager内部動作・LFH・Segment Heap・Pool corruption detection・CET/ARM Pointer Authentication対応状況を確認し、メモリ破壊を引き起こす具体的コード行 (不正ポインタ演算・Double-free/UAF・integer overflow/underflow) を特定する。

### Phase 2-C: 競合状態・同期
- `!locks -v [Address]` (カーネルダンプ): 保持中の ERESOURCE ロックを詳細表示する。`-d` を付けると競合の無いロックも出す。ユーザーモードのダンプにある同名コマンド (`!ntsdexts.locks`) はクリティカルセクションの一覧で、オプションの意味が異なる。
- ユーザーモードのダンプでクリティカルセクションを調べる順序 (どちらもカーネルダンプには使わない):
  1. 先に `!cs -l -o`。アドレス不要で、ロック中のものだけを所有スレッドのスタック付きで出す。完全なシンボル (対象プロセスと ntdll) が要る。
  2. 疑わしいものが見つかったら、そのクリティカルセクションのアドレスを `!critsec <Address>` に渡して詳細を確認する (`!cs` の `Critical section =` の値が取り出し元)。
  3. `!cs` が動かない (シンボル不足) ときは `!locks` (ユーザーモード版) でクリティカルセクションを列挙する。
- `!stacks 2`: 全スレッドのカーネルスタックを要約。Detail の 2 はページアウト中のスタックと全パラメータを含む。
- `!ready [Flags]`: READY 状態のスレッドを優先度順に表示する。Flags 省略時は 0x6。
- `!running [-i] [-t]`: 全プロセッサで実行中のスレッド。`-t` でスタック、`-i` でアイドルプロセッサも含める。

Windows synchronization primitives / dispatcher objects / concurrent programming / lock-free programmingをMS公式ドキュメントで照合する。Dispatcher Objects内部状態・ERESOURCE・Fast Mutex vs Mutex vs Critical Section・IRQLレベル遷移・Spin Lockを確認し、デッドロックのlock acquisition順序・race conditionの発生箇所・priority inversion・lock-free実装ミスを特定する。

### Phase 2-D: I/O・ファイルシステム
- `!irp <Address> [Detail]`: `<Address>` は IRP の 16 進アドレスで、`!devobj` の `Current Irp` 行、`!process <ProcessAddress> 7` のスレッド情報、または `!analyze -v` の引数から取る。Detail に任意の値 (例 1) を付けると全 I/O スタックの詳細を出す。
- `!devobj <DeviceObject>`: `<DeviceObject>` はデバイスオブジェクトの 16 進アドレスまたはデバイス名 (接頭辞なしなら `\Device\` が補われる)。取り出し元は `!drvobj` の `Device Object list`、`!devnode`、`!devstack` の出力。
- `!drvobj <DriverObject> [Flags]`: `<DriverObject>` はドライバオブジェクトのアドレスまたはドライバ名 (接頭辞なしなら `\Driver\`)。取り出し元は `!analyze -v` の `IMAGE_NAME`、`!irp` の各スタック位置に出るドライバ名。Flags は 0x1 (所有デバイス、既定)、0x2 (ディスパッチルーチンの入口)、0x4 (所有デバイスの詳細、0x1 が必要)。
- `!devstack <DeviceObject>`: `<DeviceObject>` は `!devobj` と同じ。デバイススタック (上下の階層) を整形して出す。フィルタドライバの並びを確認する。
- `!fileobj <FileObject>`: `<FileObject>` は FILE_OBJECT のアドレス。取り出し元は `!irp <Address> 1` の各スタック位置の `File` 列、または `!handle` の出力 (FILE_OBJECT のアドレスが出るかは未確認)。
- `!process 0 7 System`: System プロセスの詳細 (Process=0 のとき ImageName を指定できる)。

Windows I/O architecture / NTFS internals / WDF / IRP processingをMS公式ドキュメントで照合する。I/O Manager・IRP completion routine・Fast I/O vs Standard I/O・Filter Driver・VSSを確認し、IRPを破壊するfilter driver処理・file system metadataを破壊するアクセスパターン・Cache Manager との整合性を破るI/O操作・Memory Mapped I/Oでのページング競合箇所を特定する。

## 確認に使った公式ページ

上のコマンドごとに確認したページ。

- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-acl
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-sd
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-devstack
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-irp
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-devobj
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-drvobj
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-fileobj
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-process
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-thread
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-token
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-irql
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-locks---kdext--locks-
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-locks---ntsdexts-locks-
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-heap
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-poolused
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-poolfind
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-verifier
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-critsec
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-cs
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-stacks
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-ready
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/-running
- https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/dt--display-type-
