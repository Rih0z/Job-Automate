#!/usr/bin/env bash
# session-start-local-propagation.sh — SessionStart hook: session の開始時刻を書き（Stop の検査が使う）、
#   端末ローカルの対象（.claude/local-targets.json）への未反映・基準の無い対象・壊れた基準を stdout で知らせる
#   （SessionStart の stdout は context に入る。原則 hooks.sessionstart-stdout-is-context）。
#   git の時間切れなどで検査できなかった時も stdout の 1 行で知らせる（CR-247）。python 自身の警告は stderr ごと捨てる。
#
# 規則の本体: CLAUDE.md の KH-0021。処理は local_propagation.py hook session-start に任せる。
# python は WindowsApps の外で `-S -c "print(1)"` で起動を確かめてから選ぶ（stop の入口と同じ）。見つからない時は何もせず通す。試験の継ぎ目: LOCAL_PROPAGATION_PYTHON（stop の入口と同じ）。
# リポジトリのルート: CLAUDE_PROJECT_DIR > この script の位置（.claude/hooks/ の 2 つ上）。

set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$HERE/local_propagation.py"
ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$HERE/../.." && (pwd -W 2>/dev/null || pwd))}"
INPUT="$(cat 2>/dev/null || true)"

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
[[ -n "$PYTHON" && -f "$SCRIPT" ]] || exit 0
export PYTHONUTF8=1
printf '%s' "$INPUT" | "$PYTHON" -S "$SCRIPT" hook session-start --root "$ROOT" 2>/dev/null
exit 0
