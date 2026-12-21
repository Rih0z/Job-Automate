# 1.x からの移行（1.x の雛形で作った page を持つ repo だけが使う）

2.0.0 から検査が増えたので、1.x の雛形で作った page は落ちる。新しい雛形で作り直すのが早い時はそうする。直す時は、新たに落ちる条件ごとに次を足す:

| 検査 | 足すもの |
|---|---|
| E7 | 図（見える svg）を持つ各 tabpanel に `data-decision-question` の問い |
| E8 | `meta`（name="diagram-kind"）。behavior の page には実装の段（`data-level="impl"` の panel と、`data-impl="path:行@commit"` の要素の `text` 要素に `{file 名}:{行}`。path は追跡され、その commit で引け、行がその版の行数の中にあること） |
| E9 | 雛形の置き場所の文字（「(例)」など）を残さない |
| E10 | behavior の page に読み手テストの記録（`diagram-reader-check`）。記録は追跡された file で、page の file 名と全ての問いの原文を含む |
| W1・W2 | 新しい警告（合否に影響しない）。W2 は既定では commit の無い全ての path に出る。設定の `exempt_prefixes` で除く |

呼び出し側の変化: `--root` が directory でない時・設定の誤り・想定外の例外は exit 2 で stderr に 1 行（1.x は想定外の例外で traceback を出していた）。stdout と stderr は UTF-8 で出る。雛形そのものを検査する時は `--template --no-sources`。引数の file が無い・UTF-8 で読めない・読めない時は exit 1 で、見分けるには「NG {引数}:」の後の理由（「file が無い」「UTF-8 で読めない」「読めない」）を読む。
