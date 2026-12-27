#!/usr/bin/env bash
# user-prompt-capture.sh — UserPromptSubmit hook: 届いた利用者の指示を原文のまま file に残してから session の台帳に入れ、U-id を 1 行出す（作業中に届いた指示も含む）。
#
# 規則の本体: CLAUDE.md「利用者の新しい要望の扱い」（session-ledger。運用者の好み・CR-60）。
# 順番: (1) bash の中だけで hook の入力を <project>/.tmp/session-ledger/<session_id>.spool/<pid>-<乱数>.raw に書く。
#   (2) session_ledger.py hook capture が台帳に取り込み、file を消す。(2) が時間切れで止まっても原文は残り、
#   次の指示・Stop などが取り込む（CR-61。前は、書く前の子プロセスの起動が重なって登録の timeout を超え、指示が抜けた）。
# だから (1) より前に外の命令や $( ) を足さない。起動するのは、置き場がまだ無い時の mkdir だけ。
# 台帳に入れられない時: 「記録を保留」と原文の場所を出す。原文を書けない時: 「記録できなかった」を出す。どちらも 0（利用者の入力を止めない）。
# python は -S（site を読まない）で起動する。負荷の高い時に site を読むだけで 5 秒を超えるため（CR-154）。呼ぶ script は標準ライブラリと同じ repo の部品だけを使う。
# 残る限界: (1) が終わる前に登録の timeout を超えた時は、その指示は残らない。
# データの置き場（repo のルート）: CLAUDE_PROJECT_DIR > この script の位置（.claude/hooks/ の 2 つ上）。

set -uo pipefail
self="${BASH_SOURCE[0]//\\//}"  # Windows の \ 区切りで呼ばれた時も / で切れるようにする
case "$self" in */*) HERE="${self%/*}" ;; *) HERE=. ;; esac
# 呼ぶ script のパス。移植先で script を別の場所に置いた時は、この 1 行だけを書き換える
LEDGER="$HERE/../skills/agent-harness-bootstrap/scripts/session_ledger.py"
ROOT="${CLAUDE_PROJECT_DIR:-$HERE/../..}"
[[ -f "$LEDGER" ]] || exit 0  # script が無い時は通す（利用者の入力を止めない）

LC_ALL=C IFS= read -r -d '' raw  # バイトのまま、末尾の改行も残す
[[ -n "$raw" ]] || exit 0
# 文の中の同じ形は引用符が \" になるので一致しない。取れない時も捨てず unknown に入れる。長さなどの可否は script が決める
sid_re='"session_id"[[:space:]]*:[[:space:]]*"([A-Za-z0-9_.-]+)"'
if [[ $raw =~ $sid_re ]]; then sid="${BASH_REMATCH[1]}"; else sid=unknown; fi

dir="$ROOT/.tmp/session-ledger/$sid.spool"
# 台帳は取り込んだ file をこの名前で見分けるので、消えた file とも重ならない乱数にする。SRANDOM は bash 5.1 から
name="$$-${SRANDOM:-$RANDOM$RANDOM}-${SRANDOM:-$RANDOM$RANDOM}.raw"  # 古い script が拾う *.json にしない
file="$dir/$name"
set -o noclobber
save() { printf '%s' "$raw" >"$file"; }
if ! { save || { mkdir -p "$dir" && save; }; } 2>/dev/null; then
  echo "[session-ledger] 記録できなかった: $file に書けない"
  exit 0
fi

for cand in python3 python py; do
  p="$(command -v "$cand" 2>/dev/null)" || continue
  case "$p" in
    */WindowsApps/*|*\\WindowsApps\\*) continue ;;
  esac
  "$cand" -S "$LEDGER" hook capture --root "$ROOT" --session "$sid" --src "$name" && exit 0
done
echo "[session-ledger] 記録を保留（記録の script を動かせない）: $file"
exit 0
