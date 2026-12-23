#!/usr/bin/env bash
# test_fm_get.sh — fm_get()/frontmatter() (harness_check.sh) の単体テスト（CR-09）。
# harness_check.sh から frontmatter()/fm_get() の定義だけを抽出して読み込み、
# 実行時に生成するフィクスチャに対して抽出結果を検証する（ほかの skill のファイルは読まない）。
# 使い方: bash test_fm_get.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$HERE/harness_check.sh"
PASS=0; FAIL=0

# frontmatter()/fm_get() の定義だけを抽出（次の関数 count_lines() の手前まで）
eval "$(awk '/^frontmatter\(\)/{p=1} /^count_lines\(\)/{p=0} p' "$SCRIPT")"
if ! command -v fm_get >/dev/null 2>&1 || ! command -v frontmatter >/dev/null 2>&1; then
  echo "FATAL: harness_check.sh からの frontmatter()/fm_get() 抽出に失敗した（関数境界マーカーがずれている可能性）"
  exit 2
fi

assert_eq() { # name actual expected
  if [ "$2" = "$3" ]; then PASS=$((PASS+1)); echo "PASS: $1"
  else FAIL=$((FAIL+1)); echo "FAIL: $1"; printf '  actual:   [%s]\n' "$2"; printf '  expected: [%s]\n' "$3"; fi
}
assert_contains() { # name haystack needle
  case "$2" in
    *"$3"*) PASS=$((PASS+1)); echo "PASS: $1" ;;
    *) FAIL=$((FAIL+1)); echo "FAIL: $1"; printf '  missing needle: [%s]\n' "$3"; printf '  in: [%s]\n' "$2" ;;
  esac
}

TMPDIR="$(mktemp -d)"
trap 'rm -rf "$TMPDIR"' EXIT

# ---- 合成フィクスチャ ----
cat > "$TMPDIR/block-colon.md" <<'EOF'
---
name: fixture-block-colon
description: |
  Trigger: 'foo', 'bar'.
  Second line without colon.
---
body
EOF

cat > "$TMPDIR/block-strip.md" <<'EOF'
---
name: fixture-block-strip
description: |-
  Line one.
  Line two.
---
EOF

cat > "$TMPDIR/quoted.md" <<'EOF'
---
name: fixture-quoted
description: "Quoted single line text."
---
EOF

cat > "$TMPDIR/missing-desc.md" <<'EOF'
---
name: fixture-missing-desc
---
EOF

cat > "$TMPDIR/nested-metadata.md" <<'EOF'
---
name: fixture-nested-metadata
description: >
  Folded description line one
  continues here.
metadata:
  provenance: author-preference
---
EOF

cat > "$TMPDIR/name-block.md" <<'EOF'
---
name: |
  weird
  name
description: "ok"
---
EOF

cat > "$TMPDIR/empty-line-block.md" <<'EOF'
---
name: fixture-empty-line
description: |
  First paragraph.

  Second paragraph.
---
EOF

cat > "$TMPDIR/rules-style.md" <<'EOF'
---
description: |
  Rule description line one
  line two.
paths:
  - "src/**/*.ts"
---
EOF

cat > "$TMPDIR/commands-style.md" <<'EOF'
---
description: "Command description text"
---
EOF

cat > "$TMPDIR/agents-style.md" <<'EOF'
---
name: my-agent
description: >
  Agent does X and Y
  across multiple lines.
---
EOF

cat > "$TMPDIR/block-plus.md" <<'EOF'
---
name: fixture-block-plus
description: |+
  Kept line one.
  Kept line two.
---
EOF

cat > "$TMPDIR/folded-strip.md" <<'EOF'
---
name: fixture-folded-strip
description: >-
  Folded line one.
  Folded line two.
---
EOF

echo "== 合成フィクスチャ =="
assert_eq "block scalar(|)・コロン混入は空白区切りで連結される" \
  "$(fm_get "$TMPDIR/block-colon.md" description)" \
  "Trigger: 'foo', 'bar'. Second line without colon."

assert_eq "block scalar(|-)でも本文を収集する" \
  "$(fm_get "$TMPDIR/block-strip.md" description)" \
  "Line one. Line two."

assert_eq "quoted 1行値は従来どおりクォートを外して返す（回帰）" \
  "$(fm_get "$TMPDIR/quoted.md" description)" \
  "Quoted single line text."

assert_eq "description 欠落時は空文字列を返す" \
  "$(fm_get "$TMPDIR/missing-desc.md" description)" \
  ""

assert_eq "block scalar(>)の直後の metadata: ネストキーを本文に混入させない" \
  "$(fm_get "$TMPDIR/nested-metadata.md" description)" \
  "Folded description line one continues here."

assert_eq "name に block scalar が来てもクラッシュせず決定的な値を返す" \
  "$(fm_get "$TMPDIR/name-block.md" name)" \
  "weird name"

assert_eq "block scalar 中の空行を含めても破綻しない" \
  "$(fm_get "$TMPDIR/empty-line-block.md" description)" \
  "First paragraph.  Second paragraph."

assert_eq "rules形式(description block, R01と同パターン)でも抽出できる" \
  "$(fm_get "$TMPDIR/rules-style.md" description)" \
  "Rule description line one line two."

assert_eq "commands形式(description 1行, K01と同パターン)でも抽出できる" \
  "$(fm_get "$TMPDIR/commands-style.md" description)" \
  "Command description text"

assert_eq "agents形式(name 1行, A01と同パターン)でも抽出できる" \
  "$(fm_get "$TMPDIR/agents-style.md" name)" \
  "my-agent"
assert_eq "agents形式(description block, A01と同パターン)でも抽出できる" \
  "$(fm_get "$TMPDIR/agents-style.md" description)" \
  "Agent does X and Y across multiple lines."

assert_eq "block scalar(|+)でも本文を収集する（indicator 6種の網羅）" \
  "$(fm_get "$TMPDIR/block-plus.md" description)" \
  "Kept line one. Kept line two."

assert_eq "block scalar(>-)でも本文を収集する（indicator 6種の網羅）" \
  "$(fm_get "$TMPDIR/folded-strip.md" description)" \
  "Folded line one. Folded line two."

cat > "$TMPDIR/quoted-oneline.md" <<'EOF'
---
name: quoted-oneline
description: "Alpha 'quoted' value: with colon."
---
EOF
assert_eq "引用符つきの 1 行の description は引用符を外した全文を返す" \
  "$(fm_get "$TMPDIR/quoted-oneline.md" description)" \
  "Alpha 'quoted' value: with colon."

# ---- 実在の skill の frontmatter の形を写した fixture（ほかの skill のファイルを読まない。CR-48・CR-71）----
FX="$TMPDIR/skills"; mkdir -p "$FX"
cat > "$FX/review-ops.md" <<'EOF'
---
name: review-ops
description: |
  運用スクリプト・サーバー初期設定・自動化構成・標準化手順 (server-init / server-automation) を、
  セキュリティ・冪等性の観点で採点する。
  Trigger phrases: '運用スクリプトをレビューして',
  'init.md/automation.md/windows-standard.md の成果物レビュー'.
metadata:
  provenance: domain-prompt
---
EOF
cat > "$FX/year-end-adjustment-csv.md" <<'EOF'
---
name: year-end-adjustment-csv
description: |
    給与明細データ・社員基本情報・企業独自項目情報を解析し、年末調整システムのインポート仕様に
    準拠したCSVデータを作成する。
    Trigger phrases: '年末調整 CSV作成', 'year-end adjustment csv'.
metadata:
  provenance: domain-prompt
---
EOF
cat > "$FX/mcp-server-setup.md" <<'EOF'
---
name: mcp-server-setup
description: "Adds Serena MCP (semantic codebase analysis via uvx) to a project's .mcp.json. 使わない場面: MCP サーバー自体の新規実装や既存サーバーの不具合修正。"
allowed-tools: Read Write Edit Glob Bash
---
EOF
cat > "$FX/skill-authoring-guide.md" <<'EOF'
---
name: skill-authoring-guide
description: "Reference manual (based on Anthropic's official 'The Complete Guide to Building Skills for Claude') for designing SKILL.md files: folder structure and frontmatter rules."
---
EOF
cat > "$FX/agent-harness-bootstrap.md" <<'EOF'
---
name: agent-harness-bootstrap
description: 運用 harness（rules + hooks）を生成・剪定する。
when_to_use: 「CLAUDE.md を作って」「`/init` の代わりに公式準拠で生成して」等。**対象が明示された**依頼に限る (他の節と同じ条件)。対象が明示されない曖昧な「セットアップして」は対象外
metadata:
  provenance: mixed
---
EOF
cat > "$FX/harness-compliance-audit.md" <<'EOF'
---
name: harness-compliance-audit
description: "変更分を監査する。"
when_to_use: >
  skill を新しく作った直後、「公式準拠監査」と言われたとき、
  公式レビューを促す PostToolUse hook を入れた環境で、その hook が促したとき。
argument-hint: "[git ref]"
---
EOF

echo "== 実在の形の fixture =="
D_REVIEW_OPS="$(fm_get "$FX/review-ops.md" description)"
assert_contains "review-ops: description(block, コロン含有)の先頭が取れる" "$D_REVIEW_OPS" "運用スクリプト・サーバー初期設定・自動化構成・標準化手順"
assert_contains "review-ops: description(block)の末尾が取れる（本文欠落なし）" "$D_REVIEW_OPS" "init.md/automation.md/windows-standard.md の成果物レビュー'."

D_NENMATSU="$(fm_get "$FX/year-end-adjustment-csv.md" description)"
assert_contains "year-end-adjustment-csv: description(block, インデント幅違い)の先頭が取れる" "$D_NENMATSU" "給与明細データ・社員基本情報・企業独自項目情報を解析し"
assert_contains "year-end-adjustment-csv: description(block)の末尾が取れる" "$D_NENMATSU" "'year-end adjustment csv'."

D_MCP="$(fm_get "$FX/mcp-server-setup.md" description)"
assert_contains "mcp-server-setup: description(quoted 1行)の先頭が取れる" "$D_MCP" "Adds Serena MCP (semantic codebase analysis via uvx)"
assert_contains "mcp-server-setup: description(quoted 1行)の末尾が取れる（本文欠落なし）" "$D_MCP" "既存サーバーの不具合修正。"

D_SKILLGUIDE="$(fm_get "$FX/skill-authoring-guide.md" description)"
assert_contains "skill-authoring-guide: description(quoted 1行)は従来どおり返す（回帰）" "$D_SKILLGUIDE" "Reference manual (based on Anthropic's official 'The Complete Guide to Building Skills for Claude')"

# 注意: このテストは fm_get() 単体を直接呼ぶ。harness_check.sh の S05 判定は description と
# when_to_use をどちらも同じ fm_get() で取るので、ここで確かめた値がそのまま S05 に使われる。
W_BOOTSTRAP="$(fm_get "$FX/agent-harness-bootstrap.md" when_to_use)"
assert_contains "agent-harness-bootstrap: fm_get が when_to_use の1行値の先頭を返す（line82一本化後の前提）" "$W_BOOTSTRAP" "CLAUDE.md を作って"
assert_contains "agent-harness-bootstrap: fm_get が when_to_use の1行値の末尾まで欠落させない（line82一本化後の前提）" "$W_BOOTSTRAP" "対象が明示されない曖昧な「セットアップして」は対象外"

W_AUDIT="$(fm_get "$FX/harness-compliance-audit.md" when_to_use)"
assert_contains "harness-compliance-audit: when_to_use(block >)の先頭が取れる" "$W_AUDIT" "skill を新しく作った直後"
assert_contains "harness-compliance-audit: when_to_use(block >)の末尾が取れる" "$W_AUDIT" "その hook が促したとき。"

echo "SUMMARY PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -gt 0 ] && exit 1 || exit 0
