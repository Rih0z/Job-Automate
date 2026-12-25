#!/usr/bin/env bash
# pre-git-local-targets-gate.sh — PreToolUse(Bash) の補助の gate（local-targets v4）。
#
# 規則の本体: CLAUDE.md の local-targets の段落（KH-0013）。設計: .tmp/plans/2026-11-29-local-audit-targets-v4.md。
# 対象名を push の前に止める主な手段は git の pre-push hook（git-pre-push-local-targets.sh）。この gate はその保険:
#   - git の hook が無効な時（入っていない・別の pre-push がある・core.hooksPath の pre-push が呼ばない）
#   - コマンドに hook を飛ばす形（no-veri・hookspath・config-env・send-pack・local_targets_ の部分一致）がある時
#   に、未 push の commit（remote ごと）を照合して、対象名があれば deny する。コマンドの解析はしない。
# 動作: Bash 以外・`git` と（`push` か `send-pack`）を含まないコマンド・local ファイルの無い repo では何もしない。
#   local_targets.py hook pre-git が deny の JSON を出す。fail-closed: python が無い・時間切れ・0 以外の終了も deny。
# 送る道具（parallel-push-queue の push_own_commits.py。CR-173）の名前を含むコマンドも push として見る（中の push は文字列に出ないため）。
# 既知の限界: settings.json の timeout（60 秒）を超えると Claude Code は hook の失敗として通すので、ここで 45 秒で止める。
#   変数で組み立てた文字列・script・別名の push は見ない（git の hook が受け持つ）。
# python は command -v で探すだけで、起動して確かめない（WindowsApps のスタブは除外する）。-S（site を読まない）で起動する:
#   負荷の高い時の起動を短くするため。呼ぶ script は標準ライブラリと同じ置き場の部品だけを使う。
# 試験用の継ぎ目: LOCAL_TARGETS_SCRIPT（呼ぶ python script）・LOCAL_TARGETS_GATE_TIMEOUT_SEC（既定 45）。
# リポジトリのルート: CLAUDE_PROJECT_DIR > この script の位置（.claude/hooks/ の 2 つ上）。
# 緊急時に外すのは人（リポジトリの管理者）が行う: .claude/settings.json の PreToolUse にある本 hook の登録を外す。

set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="${LOCAL_TARGETS_SCRIPT:-$HERE/local_targets.py}"
ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$HERE/../.." && (pwd -W 2>/dev/null || pwd))}"
TIMEOUT="${LOCAL_TARGETS_GATE_TIMEOUT_SEC:-45}"
INPUT="$(cat)"
shopt -s nocasematch   # Windows では GIT PUSH も動くので、大文字小文字を無視する
case "$INPUT" in *git*|*push_own_commits*) ;; *) exit 0 ;; esac
case "$INPUT" in *push*|*send-pack*) ;; *) exit 0 ;; esac
shopt -u nocasematch

deny() {
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"%s"}}\n' \
    "[local-targets] ローカル専用の対象名の検査を評価できない（$1）。.claude/local-targets.json を直すか、人が hook の登録を外す。push するつもりが無く、文に語があるだけの時は、文の書き込みに Write のツールを使う"
  exit 0
}

PYTHON=""
for cand in python3 python py; do
  p="$(command -v "$cand" 2>/dev/null)" || continue
  case "$p" in
    */WindowsApps/*|*\\WindowsApps\\*) continue ;;
  esac
  PYTHON="$cand"; break
done
if [[ -z "$PYTHON" ]]; then
  # local ファイルが無い repo（別の環境）では止めない
  [[ -f "$ROOT/.claude/local-targets.json" ]] || exit 0
  deny "python が見つからない"
fi
export PYTHONUTF8=1

if command -v timeout >/dev/null 2>&1; then
  OUT="$(printf '%s' "$INPUT" | timeout "$TIMEOUT" "$PYTHON" -S "$SCRIPT" hook pre-git --root "$ROOT" 2>/dev/null)"
  RC=$?
else
  OUT="$(printf '%s' "$INPUT" | "$PYTHON" -S "$SCRIPT" hook pre-git --root "$ROOT" 2>/dev/null)"
  RC=$?
fi
[[ $RC -eq 124 ]] && deny "時間切れ（${TIMEOUT} 秒）"
[[ $RC -eq 0 ]] || deny "検査が exit ${RC} で終わった"
[[ -n "$OUT" ]] && printf '%s\n' "$OUT"
exit 0
