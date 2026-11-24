#!/usr/bin/env bash
# user-prompt-capture.sh — UserPromptSubmit hook: 届いた利用者の指示を原文のまま session の台帳に記録し、U-id を 1 行出す（作業中に届いた指示も含む）。
#
# 規則の本体: CLAUDE.md「利用者の新しい要望の扱い」（session-ledger。運用者の好み・CR-60）。
# 処理は session_ledger.py hook capture に任せる（stdin の hook 入力をそのまま渡す）。台帳は <project>/.tmp/session-ledger/。
# python が見つからない時: 何もせず通す（利用者の入力を止めない）。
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
    */WindowsApps/*|*\WindowsApps\*) continue ;;
  esac
  if "$cand" -c "print(1)" >/dev/null 2>&1; then
    PYTHON="$cand"; break
  fi
done
if [[ -z "$PYTHON" ]]; then
  exit 0
fi
[[ -f "$LEDGER" ]] || exit 0  # script が無い時は通す（利用者の入力・終了を止めない）
exec "$PYTHON" "$LEDGER" hook capture --root "$ROOT"
