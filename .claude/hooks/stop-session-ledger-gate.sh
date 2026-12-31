#!/usr/bin/env bash
# stop-session-ledger-gate.sh — Stop hook: 振り分けていない指示と、完了と報告したのに満たしていない指示を 1 回の block にまとめて知らせる（stop_hook_active の turn は止めず、残りを systemMessage で知らせる）。
#
# 規則の本体: CLAUDE.md「利用者の新しい要望の扱い」（session-ledger。運用者の好み・CR-60）。
# 処理は session_ledger.py hook stop に任せる（stdin の hook 入力をそのまま渡す）。台帳は <project>/.tmp/session-ledger/。
# python が見つからない時: systemMessage で確かめられない旨を出して通す。
# python は全部 -S（site を読まない）で起動する。負荷の高い時に site を読むだけで 5 秒を超え、時間切れになるため（CR-154）。呼ぶ script は標準ライブラリと同じ repo の部品だけを使う。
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
  echo '{"systemMessage": "[session-ledger] python が見つからないため、指示の台帳（振り分けと完了の確認）を確かめられません（止めていません）。"}'
  exit 0
fi
if [[ ! -f "$LEDGER" ]]; then
  echo '{"systemMessage": "[session-ledger] session_ledger.py が見つからないため、指示の台帳を確かめられません（止めていません）。"}'
  exit 0
fi
exec "$PYTHON" -S "$LEDGER" hook stop --root "$ROOT"
