# `.claude/issue-tracker.json` の書き方

`scripts/issue_tracker.py` の設定。相対パスは `.claude/` の親（repo のルート）が基準。`--config` を省くと、実行した場所から上へ `.claude/issue-tracker.json` を探す。

## md の issue（この skill の `issues/open → processing → closed` 運用）の例

```json
{
  "sources": [
    {"type": "md_dirs", "root": "issues",
     "active": ["open", "processing", "pending"], "closed": ["closed"],
     "merged_dir": "withdrawn", "merged_state": "withdrawn",
     "status_line": {"regex": "^status:\\s*\\S+", "template": "status: {state}"},
     "exclude": ["README.md", "_TEMPLATE*.md", "_evidence/**"],
     "index_files": ["issues/README.md"]}
  ],
  "related_field": "関連:"
}
```

| 項目 | 意味 |
|---|---|
| `root` | issue のディレクトリ |
| `active` / `closed` | 状態ディレクトリの名前。issue はその直下の `.md`。`related` は既定で `active` だけを見る（`--include-closed` で `closed` と `merged_dir` も） |
| `merged_dir` | `merge` で統合元を移す先。無い source では `merge` を拒否する（exit 2）。統合済みを closed に置く運用なら `"closed"` |
| `merged_state` | 統合元の状態欄に書く値（例: `withdrawn`、`closed（統合）`）。無ければ `merged_dir` の名前 |
| `status_line` | 本文の状態欄の正規表現と、書き換える形（`{state}` に状態が入る）。無ければ状態欄を書き換えない |
| `exclude` | issue とみなさない file。`*` は file 名、`<名前>/**` はそのディレクトリの下 |
| `index_files` | 移動の後に更新が要る索引。一覧に出すだけで書き換えない |
| `related_field` | 新規の issue に求める欄の名前（既定 `関連:`） |
| `acceptance_heading`（任意） | 新規の issue に求める合格の条件の節の見出し（既定 `合格の条件`。`## <見出し>` の節に空行とコメントを除いて 1 行以上）。`null` で md の合格の条件を check-new と triage で見ない |
| `check_related_shape`（任意） | `false` で、check-new が関連の値の形と指す先（相対パスか・index にあるか・id があるか）を見ない（既定 `true`）。md の関連は、値が `.md` のパス・`/` を含む語・課題の id（`CR-12` の形）・`#12` のどれかを含むか、「なし…確認済み」かだけを見る（1.8.0 より前と同じ）。JSON の `related` キーが無い新規 finding は今どおり止める |
| `check_json_acceptance`（任意） | `false` で、JSON の新規 finding の `acceptance` を check-new と triage で見ない（既定 `true`） |
| `created`（任意） | 起票日の frontmatter の行名（既定 `created`）。`triage` が「確認が古い」を測る時、`reviewed` が無ければこれを使う |

## JSON の issue（配列の各要素を issue とみなす）の例

```json
{"sources": [{"type": "json_findings", "path": "docs/findings.json", "array": "findings",
              "id": "id", "title": "finding", "status": "status", "closed_values": ["done"]}]}
```

JSON source の path が無い時、`check-new` は警告を出して飛ばす（台帳をまだ作っていない repo で毎回の commit を止めないため。md の root が無い時と同じ）。BOM 付きの台帳も読み書きでき、書き換えは BOM と改行の形を保つ。

任意の `created` は起票日のキー名（既定 `created`。例えば `"created": "date"`）。任意の `acceptance` は合格の条件のキー名（既定 `acceptance`。値は空でない文字列の配列）。終端に使う値（`done`・`false-positive`・`obsolete` など）はすべて `closed_values` に入れる（入れ忘れた値の issue は related や triage で active として出続ける）。

`triage` は JSON の要素の `priority`・`reviewed`・`premise`（`[{"path", "contains"?}]`、path はリポジトリ相対か `~/` 始まり）・`related` を読む。md の issue は `premise` を読まず、本文に backtick で書いたパスを見る。

`check-new` は、base（既定 HEAD）と index の id の差で増えた要素について、`related`（確かめた関連の配列。無ければ `[]`）があり、各要素が `<設定の基準からの相対パス>#<id>` か md の課題の相対パスで、index に追跡されたファイルとその index の版にある id を指すか、合格の条件（`acceptance`）があるかを見る。md の新規の issue は、「関連:」欄の値（括弧の中は除く）のパスと `## 合格の条件` の節を同じように見る。`git ls-files` に失敗した時、index にある台帳を `git show` で読めない時は exit 2。欠けの行は「起票の前に」で始めず、最後の案内の 1 行だけがそれで始まる。入力から取った値は制御文字を 16 進の表記にし、120 文字で切って出す。`triage` の「欄の欠け」は、合格の条件の欠けも出す（md は 1 MiB まで読み、超えたら警告して先頭だけで見る）。`merge` は JSON の要素には使えない（統合先の note に統合元の id と理由を書く）。`request` は、終えた課題（JSON は `closed_values` の状態、md は `closed` か `merged_dir` の下）なら、同じ原文が既にあっても、何も書かずに exit 2 で断る。`note` は断らない（終えた課題に足す `効き目の結果:`・`訂正:` のため）。

## 終了コード

0 正常 / 1 `check-new` で欠けがある / 2 引数・設定・対象が不正（`request` の終えた課題も）、`check-new`・`request`・`note` で台帳の JSON を読めない（stage した版・base の版を含む）、`request`・`note`・`merge` が 20 秒待ってもほかの session の書き込みが終わらない、想定外の例外（何も変えない。例外は `merge` の「統合済みだが統合元が残った」で、統合先と移動先は書き終えている。統合元を手で消し、git で追跡していれば手で stage する）

## `triage` の出力例

```
## 優先度順
P1  Low  2026-11-11  CR-50  release の closed 判定が 2 段しか認めない
-  -  2026-10-02  CR-9  （priority・severity が無い時は -）

## 前提が崩れた候補
CR-40  .claude/skills/_shared/compliance-status.json#CR-40  前提の文言が無い: ~/CLAUDE.md

## 確認が古い
（なし）

## 欄の欠け
CR-9  .claude/skills/_shared/compliance-status.json#CR-9  priority, 関連

## 重複の候補
0.83  CR-9  CR-10
```

各節は 0 件なら「（なし）」。`--json` は同じ内容を `order` / `premise_broken` / `stale` / `missing` / `duplicates` のキーで出す。
