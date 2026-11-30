#!/usr/bin/env bash
# session-start-local-targets.sh — SessionStart hook: 端末ローカルの監査・テスト対象（.claude/local-targets.json）を確かめる。
#
# 規則の本体: CLAUDE.md の local-targets の段落（KH-0013）。処理は local_targets.py hook session-start に任せる:
#   .gitignore の行と local ファイルの雛形が無ければ作り、対象が未設定・一部が無い時は「利用者に聞く」旨を stdout に出す
#   （SessionStart の stdout は context に入る。原則 hooks.sessionstart-stdout-is-context）。対象の名前は伏せ字にする。
# python が無い時: 何もせず通す（session の開始は止めない）。
# リポジトリのルート: CLAUDE_PROJECT_DIR > この script の位置（.claude/hooks/ の 2 つ上）。

set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$HERE/local_targets.py"
ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$HERE/../.." && (pwd -W 2>/dev/null || pwd))}"

PYTHON=""
for cand in python3 python py; do
  p="$(command -v "$cand" 2>/dev/null)" || continue
  case "$p" in
    */WindowsApps/*|*\\WindowsApps\\*) continue ;;
  esac
  if "$cand" -c "print(1)" >/dev/null 2>&1; then
    PYTHON="$cand"; break
  fi
done
[[ -n "$PYTHON" ]] || exit 0
[[ -f "$SCRIPT" ]] || exit 0
export PYTHONUTF8=1
"$PYTHON" "$SCRIPT" hook session-start --root "$ROOT" 2>/dev/null
exit 0
