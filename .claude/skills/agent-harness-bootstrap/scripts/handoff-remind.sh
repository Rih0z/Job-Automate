#!/usr/bin/env bash
# handoff-remind.sh — SessionStart hook: 受領済みで残っている handoff と、未受領で古い handoff をファイル名だけで知らせる。
#
# 本文は出さない（handoff は利用者が貼るか指定した時だけ読む）。python が無い時と、設定（.claude/handoff-lifecycle.json）も
# .tmp/handoffs も無い時は何も出さない。設定や台帳を確かめられない時は「確かめられなかった」と 1 行出る。
# 常に exit 0（通知が失敗しても session を止めない）。
set -uo pipefail
HERE="${BASH_SOURCE[0]%/*}"
[[ "$HERE" == "${BASH_SOURCE[0]}" ]] && HERE="."
ROOT="${CLAUDE_PROJECT_DIR:-$PWD}"
CFG="$ROOT/.claude/handoff-lifecycle.json"
[[ -d "$ROOT/.tmp/handoffs" || -f "$CFG" ]] || exit 0  # 設定は、置き場を別の親の .tmp/handoffs に変えられる
# WindowsApps 配下の python stub は実行するとハングすることがあるので避ける（hook-session-start-setup.sh と同じ方法）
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
[[ -n "$PYTHON" ]] || exit 0
export PYTHONUTF8=1
if [[ -f "$CFG" ]]; then
  # config があれば除外（keep_referenced）と追跡の扱いを渡す。worktree の中では通知しない
  "$PYTHON" -S "$HERE/handoff_lifecycle.py" remind --config "$CFG" --only-main-worktree || true
else
  "$PYTHON" -S "$HERE/handoff_lifecycle.py" remind --dir "$ROOT/.tmp/handoffs" --only-main-worktree || true
fi
exit 0
