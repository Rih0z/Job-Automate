#!/usr/bin/env bash
# test_hook_scripts.sh — harness_check.sh の H02（hook が呼ぶ script の実在）の回帰テスト。
# 1 つの settings.json に書き方を全部並べ、検査を 1 回だけ動かして、出た行を script の名前ごとに照合する。
# 使い方: bash test_hook_scripts.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$HERE/harness_check.sh"
PASS=0; FAIL=0
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
cd "$TMP" || exit 2
GIT_CEILING_DIRECTORIES="$(dirname "$TMP")"   # 上位の git リポジトリを拾わない
export GIT_CEILING_DIRECTORIES
mkdir -p .claude/hooks
: > .claude/hooks/ok-quoted.sh
cat > .claude/settings.json <<'EOF2'
{"hooks": {"Stop": [{"hooks": [
  {"type": "command", "command": "bash .claude/hooks/no-plain.sh"},
  {"type": "command", "command": "bash \"$CLAUDE_PROJECT_DIR\"/.claude/hooks/no-quoted.sh"},
  {"type": "command", "command": "bash \"$CLAUDE_PROJECT_DIR\"/.claude/hooks/ok-quoted.sh"},
  {"type": "command", "command": "\"${CLAUDE_PROJECT_DIR}/.claude/hooks/no-braces.sh\" --x"},
  {"type": "command", "command": "bash", "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/no-args.sh"]},
  {"type": "command", "command": "cd \"$CLAUDE_PROJECT_DIR\" && ./.claude/hooks/no-dot.sh"},
  {"type": "command", "command": "bash ~/.claude/hooks/home.sh"},
  {"type": "command", "command": "bash \"$HOME/.claude/hooks/home-var.sh\""},
  {"type": "command", "command": "echo hi"}
]}]}}
EOF2
OUT="$(bash "$SCRIPT" .claude/settings.json 2>/dev/null)"
# expect <名前> <script の名前> <期待する結果。行が出ないことを期待する時は空>
expect() {
  local got; got="$(printf '%s\n' "$OUT" | awk -F'\t' -v s="/$2 " '$2=="H02" && index($5" ", s){print $3}')"
  if [ "$got" = "$3" ]; then PASS=$((PASS+1)); echo "PASS: $1"
  else FAIL=$((FAIL+1)); echo "FAIL: $1（期待: '${3:-行なし}' 実際: '${got:-行なし}'）"; fi
}
expect "変数の無いパスの script が無いと FAIL になる" no-plain.sh FAIL
expect "変数を引用符で囲んだパスの script が無いと FAIL になる" no-quoted.sh FAIL
expect "変数を引用符で囲んだパスの script が有れば PASS になる" ok-quoted.sh PASS
expect "波括弧の変数のパスの script が無いと FAIL になる" no-braces.sh FAIL
expect "args に置いたパスの script が無いと FAIL になる" no-args.sh FAIL
expect "./ で始まるパスの script が無いと FAIL になる" no-dot.sh FAIL
expect "~ の下の script はリポジトリの外なので見ない" home.sh ""
expect "HOME の下の script はリポジトリの外なので見ない" home-var.sh ""
n="$(printf '%s\n' "$OUT" | awk -F'\t' '$2=="H02"' | wc -l | tr -d ' ')"
if [ "$n" = 6 ]; then PASS=$((PASS+1)); echo "PASS: H02 の行は 6 本だけ出る"; else FAIL=$((FAIL+1)); echo "FAIL: H02 の行は 6 本だけ出る（実際: $n）"; fi
echo "SUMMARY PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
