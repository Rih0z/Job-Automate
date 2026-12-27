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

# ---- cd の移動先と、出力の書き込み先は、script と読まない（hook が失敗する形は FAIL のまま） ----
mkdir -p .claude/logs .claude/dir1 .claude/dir3 .claude/dir8 .claude/dir11 .claude/dir12 .claude/dir13 .claude/dir21
: > .claude/hooks/ok-after-out.sh
cat > .claude/settings.json <<'EOF2'
{"hooks": {"Stop": [{"hooks": [
  {"type": "command", "command": "cd \"$CLAUDE_PROJECT_DIR/.claude/dir1\" && bash x.sh"},
  {"type": "command", "command": "cd .claude/no-dir2 && bash x.sh"},
  {"type": "command", "command": "cd .claude/dir3 && bash \"$CLAUDE_PROJECT_DIR\"/.claude/hooks/no-after-cd.sh"},
  {"type": "command", "command": "echo x >> \"$CLAUDE_PROJECT_DIR\"/.claude/logs/out4.log"},
  {"type": "command", "command": "date > .claude/logs/out5.log; bash .claude/hooks/ok-after-out.sh"},
  {"type": "command", "command": "2> .claude/logs/err6.log bash .claude/hooks/no-after-err.sh"},
  {"type": "command", "command": "cat < .claude/logs/no-in7.txt"},
  {"type": "command", "command": "bash -c 'cd .claude/dir8 && ./x.sh'"},
  {"type": "command", "command": "echo x >> .claude/no-dir9/out9.log"},
  {"type": "command", "command": "bash .claude/hooks/no-first.sh > .claude/logs/out10.log"},
  {"type": "command", "command": "my-cd .claude/dir11"},
  {"type": "command", "command": "cd .claude/dir12 && date > \"$CLAUDE_PROJECT_DIR\"/.claude/logs/out12.log; bash \"$CLAUDE_PROJECT_DIR\"/.claude/hooks/no-after-two.sh"},
  {"type": "command", "command": "date > .claude/dir13"},
  {"type": "command", "command": "echo x >> .claude/logs/$(date +%F)/out14.log"},
  {"type": "command", "command": "echo x >> \"$CLAUDE_PROJECT_DIR/.claude/logs/my dir/out15.log\""},
  {"type": "command", "command": "date > .claude/logs/new16/"},
  {"type": "command", "command": "date 2>> .claude/logs/out18.log& wait"},
  {"type": "command", "command": "(date &> .claude/logs/out19.log)"},
  {"type": "command", "command": "date > .claude/logs/out_20-a.log|cat"},
  {"type": "command", "command": "cd \"$CLAUDE_PROJECT_DIR/.claude/dir21 b\" && bash x.sh"},
  {"type": "command", "command": "date > .claude/logs/pre22\"$X\"/y.log"}
]}]}}
EOF2
OUT="$(bash "$SCRIPT" .claude/settings.json 2>/dev/null)"
expect "有るディレクトリへ cd するだけの hook では、行が出ない" dir1 ""
expect "cd の移動先が無いと FAIL になる" no-dir2 FAIL
expect "有るディレクトリへ cd した後の script が無いと FAIL になる" no-after-cd.sh FAIL
expect "出力の書き込み先の file が無くても、行が出ない" out4.log ""
expect "書き込み先の後ろの script が有れば PASS になる" ok-after-out.sh PASS
expect "エラーの書き込み先の後ろの script が無いと FAIL になる" no-after-err.sh FAIL
expect "入力の file が無いと FAIL になる" no-in7.txt FAIL
expect "bash -c の引用の中の cd でも、行が出ない" dir8 ""
expect "書き込み先の親ディレクトリが無いと FAIL になる" out9.log FAIL
expect "script の後ろに書き込み先があっても、script を見る" no-first.sh FAIL
expect "script の後ろの書き込み先は、行が出ない" out10.log ""
expect "cd で終わる別の名前の命令の引数は飛ばさない" dir11 FAIL
expect "cd と書き込み先が続いても、その後ろの script が無いと FAIL になる" no-after-two.sh FAIL
expect "書き込み先がディレクトリだと FAIL になる" dir13 FAIL
expect "書き込み先のパスに展開があると飛ばさず FAIL になる" 'logs/$(date' FAIL
expect "書き込み先のパスに空白があると飛ばさず FAIL になる" logs/my FAIL
expect "書き込み先が / で終わると FAIL になる" new16/ FAIL
expect "2>> の書き込み先の直後が & でも、行が出ない" out18.log ""
expect "&> の書き込み先の直後が ) でも、行が出ない" out19.log ""
expect "名前に _ と - がある書き込み先の直後が | でも、行が出ない" out_20-a.log ""
expect "cd の移動先のパスに空白があると飛ばさず FAIL になる" dir21 FAIL
expect "書き込み先のパスの途中から展開が続くと飛ばさず FAIL になる" logs/pre22 FAIL
n="$(printf '%s\n' "$OUT" | awk -F'\t' '$2=="H02"' | wc -l | tr -d ' ')"
if [ "$n" = 15 ]; then PASS=$((PASS+1)); echo "PASS: H02 の行は 15 本だけ出る"; else FAIL=$((FAIL+1)); echo "FAIL: H02 の行は 15 本だけ出る（実際: $n）"; fi
echo "SUMMARY PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
