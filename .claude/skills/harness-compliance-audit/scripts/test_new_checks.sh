#!/usr/bin/env bash
# test_new_checks.sh — harness_check.sh の R01（rules は paths のみ）/ A02・A03（subagent）/ S12（長い参照ファイルの目次）/
# H03（settings の $schema）/ H04（hook timeout）と、reference/checks.json ⇔ harness_check.sh の check id 対応の回帰テスト。
# 一時ディレクトリに fixture を作り、そこを cwd にして harness_check.sh にパスを渡す（git 管理外なので pwd がルートになる）。
# 使い方: bash test_new_checks.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$HERE/harness_check.sh"
CHECKS_JSON="$HERE/../reference/checks.json"
PASS=0; FAIL=0
ok() { PASS=$((PASS+1)); echo "PASS: $1"; }
ng() { FAIL=$((FAIL+1)); echo "FAIL: $1"; [ -n "${2:-}" ] && printf '  %s\n' "$2"; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
cd "$TMP" || exit 2
GIT_CEILING_DIRECTORIES="$(dirname "$TMP")"   # 上位の git リポジトリを拾わない
export GIT_CEILING_DIRECTORIES
PY=""; for c in python3 python py; do command -v "$c" >/dev/null 2>&1 && "$c" -c 'print(1)' >/dev/null 2>&1 && { PY="$c"; break; }; done
mkdir -p .claude/rules .claude/agents .claude/skills/demo/references

run() { bash "$SCRIPT" "$@" 2>/dev/null; }
# expect <name> <id> <status> <file> — 該当行がちょうど存在するか
expect() {
  local out; out="$(run "$4" | awk -F'\t' -v id="$2" -v f="$4" '$2==id && $4==f {print $3}')"
  if [ "$out" = "$3" ]; then ok "$1"; else ng "$1" "id=$2 file=$4 expected=$3 actual=[$out]"; fi
}
# expect_none <name> <id> <file> — 該当 id の行が出ない
expect_none() {
  local out; out="$(run "$3" | awk -F'\t' -v id="$2" '$2==id')"
  if [ -z "$out" ]; then ok "$1"; else ng "$1" "unexpected: $out"; fi
}
lines() { for i in $(seq 1 "$1"); do echo "line $i"; done; }

# ---- R01: rules frontmatter は paths のみ ----
printf -- '---\npaths:\n  - "src/**/*.ts"\n---\n# r\n' > .claude/rules/p.md
expect "B1 rules frontmatter が paths のみ → R01 PASS" R01 PASS .claude/rules/p.md
printf -- '---\ndescription: x\npaths:\n  - "a"\n---\n# r\n' > .claude/rules/d.md
expect "B2 rules frontmatter に description → R01 WARN" R01 WARN .claude/rules/d.md
printf '# no frontmatter\n' > .claude/rules/n.md
expect "B3 rules frontmatter 無し → R01 PASS" R01 PASS .claude/rules/n.md

# ---- A01/A02/A03: subagent ----
printf -- '---\nname: x:y\ndescription: d\ntools: Read\n---\nbody\n' > .claude/agents/colon.md
expect "B4 agent name に ':' → A02 FAIL" A02 FAIL .claude/agents/colon.md
expect "B4 A01 は PASS のまま" A01 PASS .claude/agents/colon.md
printf -- '---\nname: all\ndescription: d\n---\nbody\n' > .claude/agents/all.md
expect "B5 tools も disallowedTools も無し → A03 WARN" A03 WARN .claude/agents/all.md
printf -- '---\nname: ro\ndescription: d\ntools: Read, Grep\n---\nbody\n' > .claude/agents/ro.md
expect "B6 tools あり → A03 PASS" A03 PASS .claude/agents/ro.md
printf -- '---\nname: dis\ndescription: d\ndisallowedTools: Write\n---\nbody\n' > .claude/agents/dis.md
expect "B6b disallowedTools のみ → A03 PASS" A03 PASS .claude/agents/dis.md

# ---- S12: 100 行超の参照ファイルの目次 ----
R=.claude/skills/demo/references
lines 120 > $R/long.md
expect "B7 120 行・目次なし → S12 WARN" S12 WARN $R/long.md
{ echo "# T"; echo "## 目次"; lines 118; } > $R/toc.md
expect "B8 120 行・目次見出しあり → S12 PASS" S12 PASS $R/toc.md
lines 80 > $R/short.md
expect "B9 80 行 → S12 PASS" S12 PASS $R/short.md
lines 100 > $R/hundred.md
expect "B9b 100 行ちょうど → S12 PASS" S12 PASS $R/hundred.md
lines 101 > $R/h101.md
expect "B9c 101 行・目次なし → S12 WARN" S12 WARN $R/h101.md
{ echo "# T"; echo "- [A](#a)"; echo "- [B](#b)"; echo "- [C](#c)"; lines 117; } > $R/links.md
expect "B9d 先頭にリンク列挙 3 行 → S12 PASS" S12 PASS $R/links.md
lines 120 > .claude/skills/demo/README.md
expect_none "B10 README.md は S12 対象外" S12 .claude/skills/demo/README.md
{ lines 31; echo "## 目次"; lines 90; } > $R/late.md
expect "B9e 目次見出しが 31 行目以降 → S12 WARN" S12 WARN $R/late.md
{ echo "# T"; echo "## Contents"; lines 118; } > $R/en.md
expect "B9f '## Contents' 見出し → S12 PASS" S12 PASS $R/en.md
{ echo "# T"; echo "## Table of Contents"; lines 118; } > $R/en2.md
expect "B9g '## Table of Contents' 見出し → S12 PASS" S12 PASS $R/en2.md
{ printf -- '---
name: demo
description: Use when testing.
---
'; lines 120; } > .claude/skills/demo/SKILL.md
expect_none "B10b SKILL.md は S12 対象外" S12 .claude/skills/demo/SKILL.md

# ---- S12: 「目次: 中身」の 1 行 ----
toc() { { echo "# T"; echo "$1"; lines 118; } > $R/one.md; }
k=0; for t in '目次: 1. a / 2. b' '目次：a' '**目次**: a' '**目次:** a' 'Contents: a'; do
  k=$((k+1)); toc "$t"; expect "B16-$k 1 行の目次「$t」→ S12 PASS" S12 PASS $R/one.md
done
for t in '目次' '目次:' '目次: ' '**目次:**' '目次；a' '- 目次: a' '  目次: a' '次の目次: a'; do
  k=$((k+1)); toc "$t"; expect "B16-$k 中身の無い目次か、行頭でない形か、別の字「$t」→ S12 WARN" S12 WARN $R/one.md
done
{ lines 29; echo "目次: a"; lines 90; } > $R/one.md
expect "B17 1 行の目次が 30 行目 → S12 PASS" S12 PASS $R/one.md
{ lines 30; echo "目次: a"; lines 90; } > $R/one.md
expect "B17b 1 行の目次が 31 行目 → S12 WARN" S12 WARN $R/one.md
export LC_ALL=C
toc '目次：a'; expect "B18 C ロケールでも全角のコロンの目次 → S12 PASS" S12 PASS $R/one.md
toc '目次；a'; expect "B18b C ロケールで全角のセミコロン → S12 WARN" S12 WARN $R/one.md
unset LC_ALL

# ---- S06: いつ使うか ----
K=.claude/skills/demo/SKILL.md
skill() { printf -- '---\nname: demo\n%s\n---\n# demo\n' "$1" > $K; }
k=0; for d in '議事録を作る。「議事録を作って」等で使用。' '議事録を作る。「議事録」で発動。' '議事録を作る。会議の後に使用。' '議事録の作成等で使用。本番には使用しない。'; do
  k=$((k+1)); skill "description: $d"; expect "B19-$k「$d」→ S06 PASS" S06 PASS $K
done
for d in '議事録を作る。' '議事録を作る。本番に使用しない。' '議事録を作る。X で使用しません。' '議事録を作る。採点には使わない。'; do
  k=$((k+1)); skill "description: $d"; expect "B19-$k「$d」→ S06 WARN" S06 WARN $K
done
skill $'description: 議事録を作る。\nwhen_to_use: 会議を終えたら。'
expect "B20 when_to_use だけに書いた → S06 PASS" S06 PASS $K
for w in 'when_to_use:' 'when_to_use: ""' "when_to_use: ''"; do
  skill $'description: 議事録を作る。\n'"$w"
  expect "B20a 空の「$w」→ S06 WARN" S06 WARN $K
done
skill 'when_to_use: 会議を終えたら。'
expect_none "B20b description が空 → S06 の行は出ない" S06 $K

# ---- C03/R03: 公式の数字ではない目安 ----
detail() { run "$2" | awk -F'\t' -v id="$1" '$2==id{print $3" "$5}'; }
soft() { # 名前 id file 期待する結果
  local out; out="$(detail "$2" "$3")"
  case "$4 $out" in "WARN WARN "*公式の数字ではない*|"PASS PASS "*) ok "$1";; *) ng "$1" "$out";; esac
}
{ echo "# T"; for j in 1 2 3; do echo "IMPORTANT $j"; done; } > CLAUDE.md
soft "B21 強調語 3 か所 → C03 PASS" C03 CLAUDE.md PASS
echo "YOU MUST 4" >> CLAUDE.md
soft "B21b 強調語 4 か所 → C03 WARN で、公式の数字ではないと出る" C03 CLAUDE.md WARN
lines 200 > .claude/rules/long.md
soft "B22 rules 200 行 → R03 PASS" R03 .claude/rules/long.md PASS
lines 201 > .claude/rules/long.md
soft "B22b rules 201 行 → R03 WARN で、公式の数字ではないと出る" R03 .claude/rules/long.md WARN

# ---- 事前承認: 手順で使う形だけ ----
if out="$("$PY" -X utf8 "$HERE/test_preapproval.py" 2>&1)"; then ok "B23 事前承認は手順で使う 7 つの形だけで、手順のコマンドはどれも当たる"
else ng "B23 事前承認は手順で使う 7 つの形だけで、手順のコマンドはどれも当たる" "$(printf '%s' "$out" | tail -3)"; fi

# ---- H03/H04: settings ----
printf '{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"echo hi"}]}]}}' > .claude/settings.json
expect "B11 \$schema なし → H03 WARN" H03 WARN .claude/settings.json
expect "B13 hook に timeout なし → H04 WARN" H04 WARN .claude/settings.json
printf '{"$schema":"https://json.schemastore.org/claude-code-settings.json","hooks":{"Stop":[{"hooks":[{"type":"command","command":"echo hi","timeout":30}]}]}}' > .claude/settings.json
expect "B12 \$schema あり → H03 PASS" H03 PASS .claude/settings.json
expect "B14 全 hook に timeout → H04 PASS" H04 PASS .claude/settings.json
printf '{"$schema":"x","hooks":{"Stop":[{"hooks":[{"type":"command","command":"echo a","timeout":30}]}],"SessionStart":[{"hooks":[{"type":"command","command":"echo b"}]}]}}' > .claude/settings.json
expect "B14b 一部の hook だけ timeout → H04 WARN" H04 WARN .claude/settings.json

# ---- P1: 監査の対象に置かれた module を読まない ----
# 置いた module が読まれるかは端末の python の構成に依る（起動時に json を読み込む端末では、-I が無くても読まれない）ので、渡し方を見る
mkdir -p bin .claude/hooks; : > .claude/hooks/日本語.sh
printf '#!/bin/sh\necho "$1" >> "%s/py-args"\nexec "%s" "$@"\n' "$TMP" "$(command -v "$PY")" > bin/python3; chmod +x bin/python3
printf '{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"bash .claude/hooks/日本語.sh","timeout":30}]}]}}' > .claude/settings.json
out="$(PATH="$TMP/bin:$PATH" run .claude/settings.json | awk -F'\t' '$2=="H01"||$2=="H02"||$2=="H04"{printf "%s=%s ", $2, $3}')"
calls="$(grep -c . py-args)"; bare="$(grep -vcx -- -I py-args)"
if [ "$out" = "H01=PASS H02=PASS H04=PASS " ] && [ "$calls" -ge 4 ] && [ "$bare" = 0 ]; then ok "P1 settings.json の検査は python をどれも -I で起動し、日本語の名前の hook も見つける"
else ng "P1 settings.json の検査は python をどれも -I で起動し、日本語の名前の hook も見つける" "結果=[$out] 呼び出し=$calls -I の無い呼び出し=$bare"; fi
rm -rf bin py-args

# ---- B15: checks.json ⇔ harness_check.sh ----
if [ ! -f "$CHECKS_JSON" ]; then
  ng "B15 reference/checks.json が存在する" "missing: $CHECKS_JSON"
else
  js="$("$PY" -c 'import json,sys; print("\n".join(sorted(c["id"] for c in json.load(open(sys.argv[1],encoding="utf-8"))["checks"])))' "$CHECKS_JSON" 2>/dev/null | tr -d '\r')"
  sh="$(grep -oE 'emit [A-Z]+[0-9]{2}' "$SCRIPT" | awk '{print $2}' | sort -u)"
  if [ -n "$js" ] && [ "$js" = "$sh" ]; then ok "B15 checks.json と harness_check.sh の check id が一致"
  else ng "B15 checks.json と harness_check.sh の check id が一致" "diff: $(diff <(echo "$js") <(echo "$sh") | tr '\n' ' ')"; fi
fi

echo "SUMMARY PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
