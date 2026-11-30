#!/usr/bin/env bash
# pre-git-local-targets-gate.sh — git commit / git push の前に、端末ローカルの対象名（gitignore した
# .claude/local-targets.json の対象パス・名前・private_terms）が入っていないかを確かめる（PreToolUse, Bash）。
#
# 規則の本体: CLAUDE.md の local-targets の段落（KH-0013）。処理は local_targets.py hook pre-git に任せる。
# 動作:
#   - Bash 以外・git と commit/push を含まないコマンド・local ファイルの無い repo（別の環境）では何もしない。
#   - 検出したら local_targets.py が deny の JSON を出す（この script はそれを通す）。
#   - fail-closed: python が無い・時間切れ・local_targets.py が 0 以外で終わった時も deny する（漏れを防ぐ gate なので）。
# 既知の限界: コマンド文字列の照合なので、git の別名・script 経由の commit/push は見ない。settings.json の hook の
#   timeout（30 秒）を超えると Claude Code は hook の失敗として通すので、ここで先に 20 秒で止める。
# 試験用の継ぎ目: LOCAL_TARGETS_SCRIPT（呼ぶ python script）・LOCAL_TARGETS_GATE_TIMEOUT_SEC（既定 20）。
# リポジトリのルート: CLAUDE_PROJECT_DIR > この script の位置（.claude/hooks/ の 2 つ上）。
# 緊急時に外すのは人（リポジトリの管理者）が行う: .claude/settings.json の PreToolUse にある本 hook の登録を外す。

set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="${LOCAL_TARGETS_SCRIPT:-$HERE/local_targets.py}"
ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$HERE/../.." && pwd)}"
TIMEOUT="${LOCAL_TARGETS_GATE_TIMEOUT_SEC:-20}"
INPUT="$(cat)"
case "$INPUT" in *git*) ;; *) exit 0 ;; esac
case "$INPUT" in *commit*|*push*) ;; *) exit 0 ;; esac
[[ -f "$ROOT/.claude/local-targets.json" ]] || exit 0

deny() {
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"%s"}}\n' \
    "[local-targets] ローカル専用の対象名の検査を評価できない（$1）。.claude/local-targets.json を直すか、人が hook の登録を外す"
  exit 0
}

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
[[ -n "$PYTHON" ]] || deny "python が見つからない"
export PYTHONUTF8=1

if command -v timeout >/dev/null 2>&1; then
  OUT="$(printf '%s' "$INPUT" | timeout "$TIMEOUT" "$PYTHON" "$SCRIPT" hook pre-git --root "$ROOT" 2>/dev/null)"
  RC=$?
else
  OUT="$(printf '%s' "$INPUT" | "$PYTHON" "$SCRIPT" hook pre-git --root "$ROOT" 2>/dev/null)"
  RC=$?
fi
[[ $RC -eq 124 ]] && deny "時間切れ（${TIMEOUT} 秒）"
[[ $RC -eq 0 ]] || deny "検査が exit ${RC} で終わった"
[[ -n "$OUT" ]] && printf '%s\n' "$OUT"
exit 0
