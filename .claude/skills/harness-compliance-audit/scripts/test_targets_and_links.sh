#!/usr/bin/env bash
# test_targets_and_links.sh — harness_check.sh の対象の集め方（日本語の名前）と、C02（@import）・S11（リンク先）の回帰テスト。
# 一時の git リポジトリに fixture を作り、出力の行を照合する。使い方: bash test_targets_and_links.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$HERE/harness_check.sh"
PASS=0; FAIL=0
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir "$TMP/repo" "$TMP/home"
cd "$TMP/repo" || exit 2
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.invalid GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.invalid
export HOME="$TMP/home"
# expect <名前> <出力> <id> <期待する結果> <行に含まれる文字列>。当たる行がちょうど 1 行の時だけ通る
expect() {
  local got; got="$(printf '%s\n' "$2" | awk -F'\t' -v id="$3" -v s="$5" '$2==id && index($0" ", s){print $3}')"
  if [ "$got" = "$4" ]; then PASS=$((PASS+1)); echo "PASS: $1"
  else FAIL=$((FAIL+1)); echo "FAIL: $1（期待: '$4' 実際: '${got:-行なし}'）"; fi
}
put() { mkdir -p "$(dirname "$1")"; printf '%s\n' "${2:-x}" > "$1"; }

# ---- 対象の集め方 ----
git init -q .
put 起点.txt
put .claude/変更.md
git add . && git commit -q -m base
put .claude/保存済み.md
git add . && git commit -q -m second
put .claude/変更.md y
put .claude/準備.md; git add .claude/準備.md
put .claude/未追跡.md
OUT="$(bash "$SCRIPT" 2>/dev/null)"
expect "T1 引数なしで、直近の commit に入った日本語の名前の file が対象になる" "$OUT" X00 PASS 保存済み.md
expect "T1 引数なしで、変えた日本語の名前の file が対象になる" "$OUT" X00 PASS 変更.md
expect "T1 引数なしで、stage した日本語の名前の file が対象になる" "$OUT" X00 PASS 準備.md
expect "T1 引数なしで、未追跡の日本語の名前の file が対象になる" "$OUT" X00 PASS 未追跡.md
OUT="$(bash "$SCRIPT" HEAD~1 2>/dev/null)"
expect "T2 git ref の指定で、commit 済みの日本語の名前の file が対象になる" "$OUT" X00 PASS 保存済み.md
expect "T2 git ref の指定で、未追跡の日本語の名前の file が対象になる" "$OUT" X00 PASS 未追跡.md

# ---- 対象を集められない時は、対象 0 件と見せずに 2 で止まる ----
# stops <名前> <終了コード> <標準出力> <標準エラーの file>
stops() {
  if [ "$2" = 2 ] && ! printf '%s' "$3" | grep -q '変更なし' && grep -q '対象を集められない' "$4" \
    && grep -qiE 'fatal|error|warning' "$4" && ! grep -q '2 行目' "$4" && [ "$(wc -l < "$4")" -le 3 ]; then PASS=$((PASS+1)); echo "PASS: $1"
  else FAIL=$((FAIL+1)); echo "FAIL: $1（終了コード $2、標準出力: $3、標準エラー: $(head -3 "$4" | tr '\n' ' ')）"; fi
}
mkdir -p "$TMP/plain/.claude" "$TMP/one/.claude"; echo x > "$TMP/plain/.claude/a.md"
OUT="$(cd "$TMP/plain" && GIT_CEILING_DIRECTORIES="$TMP" bash "$SCRIPT" 2>"$TMP/err")"
stops "T20 git の外で引数なし" $? "$OUT" "$TMP/err"
OUT="$(cd "$TMP/plain" && GIT_CEILING_DIRECTORIES="$TMP" bash "$SCRIPT" .claude/a.md 2>/dev/null)"
expect "T20 git の外でも、パスの指定は動く" "$OUT" X00 PASS a.md
(cd "$TMP/one" && git init -q . && echo x > .claude/a.md && git add . && git commit -q -m base)
OUT="$(cd "$TMP/one" && bash "$SCRIPT" 2>"$TMP/err")"
stops "T21 直前の版が無い repo で引数なし" $? "$OUT" "$TMP/err"
cp -R "$TMP/repo" "$TMP/broken"; printf 'broken' > "$TMP/broken/.git/index"
OUT="$(cd "$TMP/broken" && bash "$SCRIPT" 2>"$TMP/err")"
stops "T22 壊れた index で引数なし" $? "$OUT" "$TMP/err"
OUT="$(cd "$TMP/broken" && bash "$SCRIPT" HEAD~1 2>"$TMP/err")"
stops "T22 壊れた index で git ref の指定" $? "$OUT" "$TMP/err"

# 名前を集める git の命令を 1 つずつ失敗させる（代役は、名指しの命令だけを失敗させ、残りは本物に渡す）
mkdir -p "$TMP/bin"
cat > "$TMP/bin/git" <<EOF
#!/bin/sh
a="\$*"; a="\${a#-c core.quotePath=false }"
[ "\$a" = "\$GIT_FAIL" ] && { printf 'fatal: 代役の失敗\n2 行目\n' >&2; exit 128; }
exec "$(command -v git)" "\$@"
EOF
chmod +x "$TMP/bin/git"
OUT="$(GIT_FAIL=none PATH="$TMP/bin:$PATH" bash "$SCRIPT" 2>/dev/null)"
expect "T23 代役が何も失敗させない時は、今までどおり集まる" "$OUT" X00 PASS 未追跡.md
for fail in 'diff --name-only HEAD~1' 'diff --name-only' 'diff --name-only --cached' 'ls-files --others --exclude-standard'; do
  OUT="$(GIT_FAIL="$fail" PATH="$TMP/bin:$PATH" bash "$SCRIPT" 2>"$TMP/err")"
  stops "T23 引数なしで、git $fail だけが失敗" $? "$OUT" "$TMP/err"
done
for fail in 'diff --name-only HEAD~1' 'ls-files --others --exclude-standard'; do
  OUT="$(GIT_FAIL="$fail" PATH="$TMP/bin:$PATH" bash "$SCRIPT" HEAD~1 2>"$TMP/err")"
  stops "T24 ref の指定で、git $fail だけが失敗" $? "$OUT" "$TMP/err"
done

# ---- 必要な時に読む決まり（REVIEW.md と workflows/*/rules/）----
# ok <名前> <見つけた物の説明> <条件の命令>...
ok() { local n="$1" d="$2"; shift 2; if "$@"; then PASS=$((PASS+1)); echo "PASS: $n"; else FAIL=$((FAIL+1)); echo "FAIL: $n（$d）"; fi; }
mkdir "$TMP/two" && cd "$TMP/two" || exit 2
git init -q . && git commit -q --allow-empty -m base && git commit -q --allow-empty -m second
OTHERS="docs/REVIEW.md docs/rules/a.md workflows/rules.md workflows/a/review-a.md"
for f in $OTHERS; do put "$f"; done
OUT="$(bash "$SCRIPT" 2>/dev/null)"
ok "T25 引数なしで、決まりでない file だけを変えた時は「変更なし」になる" "出力: $OUT" [ "$OUT" = "対象のハーネスファイル変更なし" ]
for f in $OTHERS; do
  OUT="$(bash "$SCRIPT" "$f" 2>&1)"; code=$?
  ok "T26 決まりでない $f をパスで渡すと、対象でないと断って 2" "終了コード $code、出力: $OUT" [ "$code $OUT" = "2 監査対象のリポジトリ相対パスまたは git ref を指定してください: $f" ]
done
RULES=(REVIEW.md workflows/a/rules/b.md workflows/a/b/rules/規約.md)
for f in "${RULES[@]}"; do
  put "$f"; OUT="$(bash "$SCRIPT" 2>/dev/null)"; rm "$f"
  expect "T27 引数なしで、$f だけを変えた時に対象になる" "$OUT" X00 PASS "	$f	"
done
# 公式原則の集約 JSON があれば、固有の検査が無い決まりは 0 で終わる。BP02 の結果は日付で変わるので、行があることだけを見る
for f in "${RULES[@]}"; do put "$f"; done
mkdir -p .claude/skills/_shared && cp "$HERE/../../_shared/anthropic-best-practices.json" .claude/skills/_shared/
OUT="$(bash "$SCRIPT" "${RULES[@]}" 2>/dev/null)"; code=$?
ok "T28 決まりをパスで渡すと 0 で、BP02 の行が出る" "終了コード $code、出力: $OUT" [ "$code $(printf '%s\n' "$OUT" | grep -c '	BP02	')" = "0 1" ]
for f in "${RULES[@]}"; do expect "T28 パスで渡した $f が対象になる" "$OUT" X00 PASS "	$f	"; done
cd "$TMP/repo" || exit 2

# ---- C02 ----
put here.md; put sub/near.md; put "$HOME/mine.md"; put "$TMP/abs.md"
printf '# t\n@here.md\n@gone.md\n@~/mine.md\n@~/lost.md\n@%s\n@%s.none\n@Z:/no/such.md\n' "$TMP/abs.md" "$TMP/abs.md" > CLAUDE.md
printf '# t\n@near.md\n@here.md\n@../here.md\n@Z:/no/such.md\n' > sub/CLAUDE.md
OUT="$(bash "$SCRIPT" sub/CLAUDE.md 2>/dev/null)"
expect "T3 下位の CLAUDE.md の相対の import は、その隣にあれば PASS" "$OUT" C02 PASS " near.md "
expect "T3 下位の CLAUDE.md の ../ の import は、上にあれば PASS" "$OUT" C02 PASS " ../here.md "
expect "T4 下位の CLAUDE.md の import 先が、ルートにだけあれば FAIL" "$OUT" C02 FAIL " here.md "
expect "T7 下位の CLAUDE.md のドライブ文字の import は、無ければ FAIL" "$OUT" C02 FAIL " Z:/no/such.md "
OUT="$(bash "$SCRIPT" CLAUDE.md 2>/dev/null)"
expect "T5 ~/ の import は、ホームにあれば PASS" "$OUT" C02 PASS " ~/mine.md "
expect "T6 ~/ の import が、ホームに無ければ WARN" "$OUT" C02 WARN " ~/lost.md "
expect "T7 ルートの CLAUDE.md の相対の import は、有れば PASS" "$OUT" C02 PASS " here.md "
expect "T7 ルートの CLAUDE.md の相対の import は、無ければ FAIL" "$OUT" C02 FAIL " gone.md "
expect "T7 絶対パスの import は、有れば PASS" "$OUT" C02 PASS " $TMP/abs.md "
expect "T7 絶対パスの import は、無ければ FAIL" "$OUT" C02 FAIL " $TMP/abs.md.none "
printf '# t\n@%s\n@%s.none\n' "$TMP/abs.md" "$TMP/abs.md" > sub/CLAUDE.md
OUT="$(bash "$SCRIPT" sub/CLAUDE.md 2>/dev/null)"
expect "T7 下位の CLAUDE.md の絶対パスの import も、有れば PASS" "$OUT" C02 PASS " $TMP/abs.md "
# ドライブ文字の形を相対と取り違えないことは、Windows では実在する file を C:/ の形で、ほかでは隣に置いた同じ形の相対パスで見る
if command -v cygpath >/dev/null 2>&1; then
  DRIVE="$(cygpath -m "$TMP/abs.md")"; printf '# t\n@%s\n' "$DRIVE" > sub/CLAUDE.md; WANT=PASS
else
  DRIVE=Z:/no/such.md; put "sub/$DRIVE"; printf '# t\n@%s\n' "$DRIVE" > sub/CLAUDE.md; WANT=FAIL
fi
expect "T7 ドライブ文字の import を、隣の相対パスと取り違えない" "$(bash "$SCRIPT" sub/CLAUDE.md 2>/dev/null)" C02 "$WANT" " $DRIVE "
OUT="$(env -u HOME bash "$SCRIPT" CLAUDE.md 2>/dev/null)"
expect "T6 HOME が無い環境でも止まらず、残りの検査が続く" "$OUT" C04 PASS CLAUDE.md
expect "T6 HOME が無い環境では、~/ の import は WARN" "$OUT" C02 WARN " ~/lost.md "
printf '# t\n@~%s\n' "$TMP/abs.md" > sub/CLAUDE.md
expect "T6 HOME が空の環境で、~/ をルートからのパスと読まない" "$(HOME= bash "$SCRIPT" sub/CLAUDE.md 2>/dev/null)" C02 WARN " ~$TMP/abs.md "

# ---- S11 ----
put .claude/skills/demo/references/a.md; put .claude/skills/demo/references/b.md
printf -- '---\nname: demo\ndescription: Use when testing.\n---\n[a](references/a.md#節) [b](references/none.md#節) [c](references/a.md) [d](references/b.md#節)\n' > .claude/skills/demo/SKILL.md
OUT="$(bash "$SCRIPT" .claude/skills/demo/SKILL.md 2>/dev/null)"
expect "T8 節つきのリンクは、file があれば PASS" "$OUT" S11 PASS "references/b.md "
expect "T8 同じ file への節つきと節なしのリンクは 1 行にまとまる" "$OUT" S11 PASS "references/a.md"
expect "T9 節つきのリンクは、file が無ければ FAIL" "$OUT" S11 FAIL "references/none.md "

echo "SUMMARY PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
