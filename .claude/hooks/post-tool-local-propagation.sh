#!/usr/bin/env bash
# post-tool-local-propagation.sh — PostToolUse・PostToolUseFailure hook（matcher: Bash|PowerShell）:
#   この session のツールが実行した commit の出力（[<branch> <sha>] の行）から sha を取り、
#   .tmp/local-propagation/commits-<session_id>.txt に足す。Stop の検査（stop-local-propagation-gate.sh）は、
#   ここにある commit（この session が作ったもの）だけで止め、他の commit は知らせるだけにする。
#
# 規則の本体: CLAUDE.md の KH-0021。処理は local_propagation.py hook post-tool に任せる。
# 動作: stdin に commit・cherry-pick・revert のどの文字も無ければ python を起動せずに終わる。
#   python が見つからない時・python が異常終了した時は、その旨を systemMessage で出して通す（常に終了コード 0）。
#   PYTHONUTF8=1 を置く（無いと Windows では stdin を cp1252 で読み、日本語の件名で入力を読めず記録が消える）。
# python は全部 -S（site を読まない）で起動する。負荷の高い時に site を読むだけで 5 秒を超え、時間切れになるため（CR-154）。呼ぶ script は標準ライブラリと同じ repo の部品だけを使う。
# 入力の大きさの上限は設けない（hook の timeout が上限）。
# 試験の継ぎ目: LOCAL_PROPAGATION_PYTHON が設定されていれば、その python だけを使う（無いパスなら python が無い扱い）。
# リポジトリのルート: CLAUDE_PROJECT_DIR > この script の位置（.claude/hooks/ の 2 つ上）。

set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$HERE/local_propagation.py"
ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$HERE/../.." && (pwd -W 2>/dev/null || pwd))}"
INPUT="$(cat 2>/dev/null || true)"
case "$INPUT" in *commit*|*cherry-pick*|*revert*) ;; *) exit 0 ;; esac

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
  printf '%s\n' '{"systemMessage": "local-propagation: python が見つからないので、この session の commit を記録していない"}'
  exit 0
fi
export PYTHONUTF8=1
OUT="$(printf '%s' "$INPUT" | "$PYTHON" -S "$SCRIPT" hook post-tool --root "$ROOT")"
RC=$?
if [[ $RC -ne 0 ]]; then
  # hook post-tool は常に 0 を返すので、0 でないのは異常終了（import の失敗・構文の誤りなど）だけ
  printf '{"systemMessage": "local-propagation: commit の記録が異常終了した（exit %d）"}\n' "$RC"
  exit 0
fi
[[ -n "$OUT" ]] && printf '%s\n' "$OUT"
exit 0
