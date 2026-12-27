#!/usr/bin/env bash
# session-start-local-targets.sh — SessionStart hook: 端末ローカルの監査・テスト対象（.claude/local-targets.json）と
# git の pre-push hook を確かめる（local-targets v4）。
#
# 規則の本体: CLAUDE.md の local-targets の段落（KH-0013）。処理は local_targets.py hook session-start に任せる:
#   .gitignore の行・設定の雛形・git の pre-push hook（core.hooksPath が未設定の時）を無ければ入れ、対象が未設定・一部が無い時や
#   git の hook が無効な時は、その旨を stdout に出す（SessionStart の stdout は context に入る。原則 hooks.sessionstart-stdout-is-context）。
#   対象の名前は伏せ字にする。
# python は command -v で探すだけで、起動して確かめない（WindowsApps のスタブは除外する）。見つからない時は何もせず通す。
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
  PYTHON="$cand"; break
done
[[ -n "$PYTHON" ]] || exit 0
[[ -f "$SCRIPT" ]] || exit 0
export PYTHONUTF8=1
"$PYTHON" -S "$SCRIPT" hook session-start --root "$ROOT" 2>/dev/null
exit 0
