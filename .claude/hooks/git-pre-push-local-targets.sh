#!/usr/bin/env bash
# local-targets pre-push v1
# git-pre-push-local-targets.sh — git の pre-push hook の入口（local-targets v4）。
#
# 規則の本体: CLAUDE.md の local-targets の段落（KH-0013）。設計: .tmp/plans/2026-11-29-local-audit-targets-v4.md。
# `python .claude/hooks/local_targets.py ensure`（SessionStart の hook が実行する）が、core.hooksPath が未設定の時に
# この file を common dir の hooks/pre-push へ写す（改行は LF にそろえる）。core.hooksPath を使う repo では、その置き場の
# pre-push から `local_targets.py githook pre-push "$@"` か、この file（git-pre-push-local-targets.sh "$@"）を呼ぶ
# （どちらも stdin をそのまま渡す）。
# 動作: main の作業ツリー（common dir の親）の .claude/hooks/local_targets.py に stdin と引数を渡し、送る commit・ref の名前・
#   tag の本文に .claude/local-targets.json の対象名があれば push を止める。評価できない時も止める（fail-closed）。
# python は command -v で探すだけで、起動して確かめない（WindowsApps のスタブは除外する）。-S（site を読まない）で起動する:
#   負荷の高い時の起動を短くするため。呼ぶ script は標準ライブラリと同じ置き場の部品だけを使う。
# 試験の継ぎ目: LOCAL_TARGETS_PYTHON（使う python）。
# 意図的な回避（--no-verify など）は KH-0013 で禁じる。Claude Code の Bash から届く回避の形は補助の gate が受け持つ。

set -uo pipefail
fail() {
  echo "[local-targets] 評価できないため push を止めた: $1（.claude/local-targets.json・KH-0013）" >&2
  exit 1
}

COMMON="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || fail "git の common dir が分からない"
[[ -n "$COMMON" ]] || fail "git の common dir が分からない"
MAIN="$(dirname "$COMMON")"
SCRIPT="$MAIN/.claude/hooks/local_targets.py"
[[ -f "$SCRIPT" ]] || fail "local_targets.py が見つからない"

PY="${LOCAL_TARGETS_PYTHON:-}"
if [[ -n "$PY" ]]; then
  PY_U="$(cygpath -u "$PY" 2>/dev/null || printf '%s' "$PY")"
  if [[ ! -f "$PY_U" ]] && ! command -v "$PY" >/dev/null 2>&1; then
    fail "python が無い（LOCAL_TARGETS_PYTHON）"
  fi
  # 試験の継ぎ目が hook を外す道にならないよう、python の file 名だけを受け付ける（例: true を拒む）
  NAME="$(basename "$PY_U")"
  NAME="${NAME%.exe}"
  case "$NAME" in
    python|python3|python3.[0-9]*|py) ;;
    *) fail "LOCAL_TARGETS_PYTHON が python でない" ;;
  esac
else
  for cand in python3 python py; do
    p="$(command -v "$cand" 2>/dev/null)" || continue
    case "$p" in
      */WindowsApps/*|*\\WindowsApps\\*) continue ;;
    esac
    PY="$cand"; break
  done
  [[ -n "$PY" ]] || fail "python が無い"
fi
export PYTHONUTF8=1
exec "$PY" -S "$SCRIPT" githook pre-push "$@"
