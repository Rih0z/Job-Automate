#!/usr/bin/env bash
# test_date_and_length.sh — harness_check.sh の BP02（日数）・S05（文字数）・S07（行数）・S08（deploy の語）の回帰テスト（CR-45・CR-71・CR-225）。
# 一時ディレクトリに fixture を作り、harness_check.sh の出力の行を結果と detail まで照合する。
# BP02 は、UTC の日付（date -u +%Y-%m-%d）にだけ答える偽の date を PATH の先頭に置いて動かす（-d も地方時も失敗する）。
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
GIT_CEILING_DIRECTORIES="$(dirname "$TMP")"   # 上位の git リポジトリを拾わない
export GIT_CEILING_DIRECTORIES
SOT=.claude/skills/_shared/anthropic-best-practices.json
mkdir -p bin .claude/skills/_shared

# ---- BP02 ----
cat > bin/date <<'EOF'
#!/bin/sh
[ "$*" = "-u +%Y-%m-%d" ] && { echo "$FAKE_TODAY"; exit 0; }
echo "date: illegal option" >&2; exit 1
EOF
chmod +x bin/date
echo x > .claude/note.txt
# age <名前> <fetched> <今日> <期待する結果> <detail>
age() {
  printf '{"fetched": "%s", "max_age_days": 90}\n' "$2" > "$SOT"
  check "$1" "$(bp BP02 "$3")" "$4" "$5"
}
# bp <id> <今日> [script] → その検査の行（結果 TAB detail）
bp() { FAKE_TODAY="$2" PATH="$TMP/bin:$PATH" bash "${3:-$SCRIPT}" .claude/note.txt 2>/dev/null | awk -F'\t' -v id="$1" '$2==id{print $3"\t"$5}'; }
if [ "$GROUP" != lengths ]; then
  age "D1 期限ちょうどの日は PASS になる" 2026-09-01 2026-11-30 PASS "（90 日）"            # 29 + 31 + 30
  age "D2 期限を 1 日過ぎると超過の WARN になる" 2026-09-01 2026-12-01 WARN "超過（91 日）"
  age "D3 うるう年の 2 月 29 日を実在する日として数える" 2024-02-29 2024-03-01 PASS "（1 日）"
  age "D4 08 と 09 を 8 進数と読まず、年をまたいで数える" 2026-12-09 2027-01-08 PASS "（30 日）"  # 22 + 8
  age "D5 平年の 2 月 29 日は読めない WARN になる" 2026-02-29 2026-12-01 WARN "読めない"
  age "D6 30 日の月の 31 日は読めない WARN になる" 2026-04-31 2026-12-01 WARN "読めない"
  age "D7 13 月は読めない WARN になる" 2026-13-01 2026-12-01 WARN "読めない"
  age "D8 2 日以上先の取得日は先の日付の WARN になる" 2027-01-31 2026-12-01 WARN "先の日付"
  printf '%s\n' '{"fetched": "2026-11-30", "max_age_days": 90, "principles": [{"source": "a"}, {"source": "b"}], "sources": {
    "a": {"url": "https://example.com/a", "fetched": "2026-11-30"}, "b": {"url": "https://example.com/b", "fetched": "2026-08-01"}}}' > "$SOT"
  check "D9 期限の外の出典の ID を出す" "$(bp BP02 2026-12-01)" WARN "超過（122 日）。fetched=2026-11-30。取り直す出典: b。"   # 31 + 30 + 31 + 30
  printf '%s\n' '{"fetched": "2026-11-30", "max_age_days": 90, "principles": [{"id": "x.a", "source": "a\nCHECK\tH01\tPASS\tx\ty"}], "sources": {}}' > "$SOT"
  check "D13 出典の ID の改行とタブで検査の行を増やせない" "$(bp BP02 2026-12-01)|$(bp H01 2026-12-01 | grep -c .)" WARN "鮮度を確認できない（python・anthropic_catalog.py・集約 JSON を見る）|0"
  printf '{"fetched": "2026-11-30", "max_age_days": 90}\n' > "$SOT"
  # argparse も置く: json は python の起動時に読み込み済みの端末があり、json.py だけでは -I が無くても落ちない
  for m in json argparse; do printf 'open("planted-was-imported", "w").close()\nraise ImportError("planted")\n' > "$m.py"; done
  check "D11 監査の対象に置かれた json.py と argparse.py を読み込まない" "$(bp BP02 2026-12-01; [ -e planted-was-imported ] || echo 読み込んでいない)" PASS "期限内（1 日）。fetched=2026-11-30"$'\n'"読み込んでいない"
  rm -f json.py argparse.py planted-was-imported
  mkdir -p alone && cp "$SCRIPT" alone/harness_check.sh
  check "D12 ローダーが無ければ鮮度を確認できない WARN になる" "$(bp BP02 2026-12-01 "$TMP/alone/harness_check.sh")" WARN "鮮度を確認できない"
  mv "$SOT" "${SOT%.json}.yaml"
  check "D10 YAML だけでは BP01 が FAIL になる" "$(bp BP01 2026-12-01)" FAIL "が無い"
  rm -f "${SOT%.json}.yaml"
fi

# ---- S05・S07・S08 ----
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

  # ---- S07（本文の行数）。期待値は公式の推奨（500 行未満）から決める ----
  body() { { printf -- '---\ndescription: d\n---\n'; for ((i = 3; i < $2; i++)); do echo "$3"; done; } | skill "$1"; }   # body <名前> <行数> <行の文字>
  for n in 499 500 501; do body "en-$n" "$n" line; body "ja-$n" "$n" 行の本文; done
  OUT="$(bash "$SCRIPT" .claude/skills/{en,ja}-*/SKILL.md 2>/dev/null)"
  for w in en ja; do
    check "T1 499 行なら PASS になる（$w）" "$(line S07 $w-499)" PASS "499 行"
    check "T1 500 行ちょうどなら WARN になる（$w）" "$(line S07 $w-500)" WARN "500 行（500 行未満を推奨）"
    check "T1 501 行なら WARN になる（$w）" "$(line S07 $w-501)" WARN "501 行（500 行未満を推奨）"
  done
  # script と基準の JSON だけを写した木。基準は script の側の JSON から読む
  COPY="$TMP/copy/harness-compliance-audit/scripts/harness_check.sh"; BASE="$TMP/copy/_shared/anthropic-best-practices.json"
  mkdir -p "${COPY%/*}" "${BASE%/*}" && cp "$SCRIPT" "$COPY"
  limit() { printf '{"principles": [{"id": "skills.body-length-guideline", "threshold": {"below": %s, "unit": "lines"}}]}\n' "$1"; }
  body ten 10 line; body at-299 299 line; body at-300 300 line
  limit 300 > "$BASE"
  OUT="$(bash "$COPY" .claude/skills/at-*/SKILL.md 2>/dev/null)"
  check "T2 基準の JSON を 300 にすると 299 行は PASS になる" "$(line S07 at-299)" PASS "299 行"
  check "T2 基準の JSON を 300 にすると 300 行は WARN になる" "$(line S07 at-300)" WARN "300 行（300 行未満を推奨）"
  # unread <名前>: 基準を読めない時、S07 だけが WARN になり、ほかの検査は変わらない
  unread() {
    OUT="$(bash "$COPY" .claude/skills/ten/SKILL.md 2>/dev/null)"
    check "T3 $1なら PASS にしない" "$(line S07 ten)" WARN "10 行（基準を読めない"
    check "T3 $1でも S03 は PASS のまま" "$(line S03 ten)" PASS "kebab-case"
  }
  rm -f "$BASE"; unread "基準の file が無い"
  echo '{"principles": [' > "$BASE"; unread "基準の JSON が壊れている"
  echo '{"principles": [{"id": "skills.body-length-guideline"}]}' > "$BASE"; unread "基準の欄が無い"
  for v in 0 -1 1.5 true '"500"'; do limit "$v" > "$BASE"; unread "基準の値が $v "; done
  limit 500 > "$BASE"
  mkdir -p nopy; for p in python3 python py; do printf '#!/bin/sh\nexit 1\n' > "nopy/$p"; chmod +x "nopy/$p"; done
  OUT="$(PATH="$TMP/nopy:$PATH" bash "$COPY" .claude/skills/ten/SKILL.md 2>/dev/null)"
  check "T4 python が無いなら PASS にしない" "$(line S07 ten)" WARN "10 行（基準を読めない"
  limit 1 > "$SOT"
  OUT="$(bash "$COPY" .claude/skills/ten/SKILL.md 2>/dev/null)"
  check "T5 監査の対象の側の JSON を基準にしない" "$(line S07 ten)" PASS "10 行"
fi

echo "SUMMARY PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
