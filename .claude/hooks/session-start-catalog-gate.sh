#!/usr/bin/env bash
# session-start-catalog-gate.sh — SessionStart hook: カタログの検査の git の pre-commit hook を入れて確かめる（CR-143）。
#
# 設計: .tmp/work/cr143/design.md（rev.20）の 3.1・3.6。処理は catalog_gate.py hook session-start に任せる:
#   登録簿のある repo で、core.hooksPath が未設定なら入口（git-pre-commit-catalog.sh）を common dir の hooks/pre-commit へ写し、
#   無効な時（別の pre-commit がある・core.hooksPath を使う等）は、その旨を stdout に 1 行出す（SessionStart の stdout は context に入る）。
# python は command -v で探すだけで、起動して確かめない（WindowsApps のスタブは除外する）。見つからない時は何もせず通す
#   （その時は hook が入らず、知らせもしない。設計 3.7 の限界 2）。
# リポジトリのルート: CLAUDE_PROJECT_DIR > この script の位置（.claude/hooks/ の 2 つ上）。

set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$HERE/catalog_gate.py"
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
