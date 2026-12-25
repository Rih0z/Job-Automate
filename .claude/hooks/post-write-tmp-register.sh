#!/usr/bin/env bash
# post-write-tmp-register.sh — PostToolUse(Write) hook: .tmp/ の下に Write したファイルを、使い終わったら消す一時ファイルとして台帳に in-use で足す（除外の永続ファイルは足さない。Bash で作ったファイルは拾えない）。
#
# 規則の本体: CLAUDE.md「利用者の新しい要望の扱い」（session-ledger。運用者の好み・CR-60）。
# 処理は session_ledger.py hook register に任せる（stdin の hook 入力をそのまま渡す）。台帳は <project>/.tmp/session-ledger/。
# python が見つからない時: 何もせず通す。
# python は全部 -S（site を読まない）で起動する。負荷の高い時に site を読むだけで 5 秒を超え、時間切れになるため（CR-154）。呼ぶ script は標準ライブラリと同じ repo の部品だけを使う。
# 登録の timeout で中断されると登録は落ち、知らせる物は無い。落ちても .tmp/ に file が残るだけなので、気づく仕組みは置かない（使い終わったら session_ledger.py register で足すか、手で消す）。
# データの置き場（repo のルート）: CLAUDE_PROJECT_DIR > この script の位置（.claude/hooks/ の 2 つ上）。

set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# 呼ぶ script の完全パス。移植先で script を別の場所に置いた時は、この 1 行だけを書き換える
LEDGER="$HERE/../skills/agent-harness-bootstrap/scripts/session_ledger.py"
ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$HERE/../.." && (pwd -W 2>/dev/null || pwd))}"

PYTHON=""
for cand in python3 python py; do
  p="$(command -v "$cand" 2>/dev/null)" || continue
  case "$p" in
    */WindowsApps/*|*\\WindowsApps\\*) continue ;;
  esac
  if "$cand" -S -c "print(1)" >/dev/null 2>&1; then
    PYTHON="$cand"; break
  fi
done
if [[ -z "$PYTHON" ]]; then
  exit 0
fi
[[ -f "$LEDGER" ]] || exit 0  # script が無い時は通す（利用者の入力・終了を止めない）
exec "$PYTHON" -S "$LEDGER" hook register --root "$ROOT"
