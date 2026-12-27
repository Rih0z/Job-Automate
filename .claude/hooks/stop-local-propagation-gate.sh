#!/usr/bin/env bash
# stop-local-propagation-gate.sh — Stop hook: この session の開始後に移植できる要素（.claude/skills・hooks・agents）を
#   変えた commit が、端末ローカルの対象（.claude/local-targets.json）へ反映した記録を持たなければ、終了を止める。
#
# 規則の本体: CLAUDE.md の KH-0021（改善を端末ローカルの対象へ反映する）。判定は local_propagation.py hook stop に任せる。
# 動作: stdin の stop_hook_active が true なら python を起動せずに通す（1 turn に 1 回だけ止める）。
#   python が見つからない時は、評価できない旨を systemMessage で出して通す。
#   python が異常終了した（終了コードが 0 でない）時も、その旨を systemMessage で出して通す。
# 試験の継ぎ目: LOCAL_PROPAGATION_PYTHON が設定されていれば、その python だけを使う（無いパスなら python が無い扱い）。
# リポジトリのルート: CLAUDE_PROJECT_DIR > この script の位置（.claude/hooks/ の 2 つ上）。

set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$HERE/local_propagation.py"
ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$HERE/../.." && (pwd -W 2>/dev/null || pwd))}"
INPUT="$(cat 2>/dev/null || true)"
case "$INPUT" in *'"stop_hook_active": true'*|*'"stop_hook_active":true'*) exit 0 ;; esac

PYTHON=""
if [[ -n "${LOCAL_PROPAGATION_PYTHON:-}" ]]; then
  [[ -f "$LOCAL_PROPAGATION_PYTHON" ]] && PYTHON="$LOCAL_PROPAGATION_PYTHON"
else
  for cand in python3 python py; do
    p="$(command -v "$cand" 2>/dev/null)" || continue
    case "$p" in *[\\/]WindowsApps[\\/]*) continue ;; esac
    if "$cand" -S -c "print(1)" >/dev/null 2>&1; then PYTHON="$cand"; break; fi
  done
fi
if [[ -z "$PYTHON" || ! -f "$SCRIPT" ]]; then
  printf '%s\n' '{"systemMessage": "local-propagation: python が見つからないので、端末ローカルの対象への反映の検査をしていない"}'
  exit 0
fi
export PYTHONUTF8=1
OUT="$(printf '%s' "$INPUT" | "$PYTHON" -S "$SCRIPT" hook stop --root "$ROOT")"
RC=$?
if [[ $RC -ne 0 ]]; then
  # hook stop は常に 0 を返すので、0 でないのは異常終了（import の失敗・構文の誤りなど）だけ
  printf '{"systemMessage": "local-propagation: 反映の検査が異常終了した（exit %d）"}\n' "$RC"
  exit 0
fi
[[ -n "$OUT" ]] && printf '%s\n' "$OUT"
exit 0
