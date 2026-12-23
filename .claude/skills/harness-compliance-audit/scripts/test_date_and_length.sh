#!/usr/bin/env bash
# test_date_and_length.sh — harness_check.sh の BP02（日数）・S05（文字数）・S08（deploy の語）の回帰テスト（CR-45・CR-71）。
# 一時ディレクトリに fixture を作り、harness_check.sh の出力の行を結果と detail まで照合する。
# BP02 は、BSD と同じように -d を受け付けない偽の date を PATH の先頭に置いて動かす。
# 使い方: bash test_date_and_length.sh [dates|lengths]（省略時は両方。2 つの組は同時に動かせる）
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$HERE/harness_check.sh"
GROUP="${1:-all}"
case "$GROUP" in all|dates|lengths) ;; *) echo "引数は dates か lengths: $GROUP" >&2; exit 2;; esac
PASS=0; FAIL=0
# check <名前> <実際の行（結果 TAB detail）> <期待する結果> <detail に含まれる文字列>
check() {
  case "$2" in
    "$3"$'\t'*"$4"*) PASS=$((PASS+1)); echo "PASS: $1";;
    *) FAIL=$((FAIL+1)); echo "FAIL: $1"; echo "  expected: $3 [$4]"; echo "  actual:   $2";;
  esac
}

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
cd "$TMP" || exit 2
export GIT_CEILING_DIRECTORIES="$(dirname "$TMP")"   # 上位の git リポジトリを拾わない
SOT=.claude/skills/_shared/anthropic-best-practices.json
mkdir -p bin .claude/skills/_shared

# ---- BP02 ----
cat > bin/date <<'EOF'
#!/bin/sh
[ "$1" = "+%Y-%m-%d" ] && { echo "$FAKE_TODAY"; exit 0; }
echo "date: illegal option" >&2; exit 1
EOF
chmod +x bin/date
echo x > .claude/note.txt
# age <名前> <fetched> <今日> <期待する結果> <detail>
age() {
  printf '{"fetched": "%s", "max_age_days": 90}\n' "$2" > "$SOT"
  check "$1" "$(FAKE_TODAY="$3" PATH="$TMP/bin:$PATH" bash "$SCRIPT" .claude/note.txt 2>/dev/null | awk -F'\t' '$2=="BP02"{print $3"\t"$5}')" "$4" "$5"
}
if [ "$GROUP" != lengths ]; then
  age "D1 期限ちょうどの日は PASS になる" 2026-09-01 2026-11-30 PASS "（90 日）"            # 29 + 31 + 30
  age "D2 期限を 1 日過ぎると超過の WARN になる" 2026-09-01 2026-12-01 WARN "超過（91 日）"
  age "D3 うるう年の 2 月 29 日を実在する日として数える" 2024-02-29 2024-03-01 PASS "（1 日）"
  age "D4 08 と 09 を 8 進数と読まず、年をまたいで数える" 2026-12-09 2027-01-08 PASS "（30 日）"  # 22 + 8
  age "D5 平年の 2 月 29 日は読めない WARN になる" 2026-02-29 2026-12-01 WARN "読めない"
  age "D6 30 日の月の 31 日は読めない WARN になる" 2026-04-31 2026-12-01 WARN "読めない"
  age "D7 13 月は読めない WARN になる" 2026-13-01 2026-12-01 WARN "読めない"
fi

# ---- S05・S08 ----
rep() { printf "%${2}s" '' | sed "s/ /$1/g"; }   # rep <文字> <回数>
skill() { mkdir -p ".claude/skills/$1"; cat > ".claude/skills/$1/SKILL.md"; }
line() { printf '%s\n' "$OUT" | awk -F'\t' -v id="$1" -v f=".claude/skills/$2/SKILL.md" '$2==id && $4==f{print $3"\t"$5}'; }
if [ "$GROUP" != dates ]; then
  A="$(rep あ 1000)"
  printf -- '---\ndescription: "%s"\nwhen_to_use: %s\n---\nkind: deployment\nDeployment の図\n' "$A" "$(rep い 536)" | skill at-limit
  printf -- '---\ndescription: "%s"\nwhen_to_use: %s\n---\ndeploy する\n' "$A" "$(rep い 537)" | skill over-limit
  printf -- '---\ndescription: "日本𠮷😀a"\n---\nrun deploy\n' | skill astral
  printf -- '---\ndescription: |\n  あいう\n\nwhen_to_use: え\n---\nbody\n' | skill blank-after-block
  for loc in C C.UTF-8; do
    OUT="$(LC_ALL=$loc bash "$SCRIPT" .claude/skills/*/SKILL.md 2>/dev/null)"
    check "L1 日本語で上限ちょうどなら PASS になる（$loc）" "$(line S05 at-limit)" PASS " 1536 文字"
    check "L2 日本語で上限を 1 超えると WARN になる（$loc）" "$(line S05 over-limit)" WARN " 1537 文字"
    check "L3 BMP の外の文字は 2 と数える（$loc）" "$(line S05 astral)" PASS " 7 文字"              # 1+1+2+2+1
    check "L4 block の後の空行を数えない（$loc）" "$(line S05 blank-after-block)" PASS " 4 文字"    # 3+1
  done
  check "K1 名詞の deployment だけなら副作用と見なさない" "$(line S08 at-limit)" PASS "副作用語なし"
  check "K2 deploy の手順があれば WARN になる" "$(line S08 over-limit)" WARN "副作用"
  check "K3 行末の deploy でも WARN になる" "$(line S08 astral)" WARN "副作用"
fi

echo "SUMMARY PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
