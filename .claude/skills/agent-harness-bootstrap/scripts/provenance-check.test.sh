#!/usr/bin/env bash
# provenance-check.test.sh — regression test（隔離 fixture repo 方式）
#
# カバー範囲:
#   T1 整合した台帳 → PASS exit 0
#   T2 台帳が指す skill が存在しない → FAIL (C3)
#   T3 depends_on の参照先 id が無い → FAIL (C4)
#   T4 rubric に無い項目番号 → FAIL (C5)
#   T5 SKILL.md の metadata.provenance が台帳と不一致 → FAIL (C6)
#   T6 台帳未登録の skill に metadata.provenance がある → FAIL (C6)
#   T7 --report は常に exit 0
#   T8 未定義の provenance level → FAIL (C2)
#   T9 id 重複 → FAIL (C7)
#   T10 同一 skill を異なる provenance の element が二重所有 → FAIL (C8)
#   T11 related_skills 経由の参照は所有とみなさない → PASS
#   T12-T14 rubric の要素 id 列と台帳の双方向整合 (C9)
#   T15-T17 operational-knowhow.md の provenance 行と台帳の整合 (C10)
#   T18 同一 provenance でも skill の二重所有は FAIL (C8 強化)
#   T19-T20 files[] の実在検査 (C3)
#   T21-T25 --selection での harness-selection.json 検証 (C11)
#   T26 metadata.provenance: mixed は agent-harness-bootstrap 以外で FAIL (C6)
#   T27 C10 は複数ファイル（コロン区切り）を検査
#   T28-T30 skill-group の部分選択（skills[] 必須・部分集合）(C11)
#   T31-T32 decided_by:excluded ⇔ repo-specific の対応 (C11)
#   T33 cwd 非依存（別ディレクトリから絶対パスで実行）
#   T34-T44 --target の契約検査 (C12): マーカー残存・混入・paths:・import・.setup-automate gitignore・official 必須・抜け
#   T45 実台帳の契約自己検査（contract-selfcheck.sh が default 選択で PASS）
#   T46-T49 path_map（契約パスの読み替え）と CLAUDE.md grep の @import 先解決
#   T50-T52 deferred（長期計画）: issue 実在の要求・契約 skip・selected:true 必須
#   T53-T55 実台帳の claude-md-tdd-order: CLAUDE.md の工程順序の段落の契約 (C12) と depends_on (C11)
#   T56-T59（T58b 含む）no_frontmatter_paths（常時 load rules に frontmatter の paths: が無い）(C12)
#   T93-T119（T97b・T100b・T101b・T102b・T104b・T104c・T104d 含む。T110-T116 は設計 rev.2〜rev.4 で足した: 不正な UTF-8・空の core.hooksPath・単独の CR・path_map は entry だけ・BOM・別の repo の下の dir・追跡対象の中身を写さない）git_pre_push_hook と settings_hook（CR-118 の L2）: hook-status と同じ判定・core.hooksPath・worktree・GIT_DIR・対象の外のパスを出さない・壊れた入力・実台帳の契約 (C12)。T117-T119 は設計 rev.5 で足した: symlink の先の名前を表示に使わない・入口が対象の外・綴りが対象と違う置き場
#   T120-T121 実台帳の handoff-management の --target 契約: issue-workflow.md に本文の 8 見出し（「得られた成果と証拠」）があるか (C12。CR-167)
#   T160-T162 handoff-management・session-ledger の .gitignore の契約: .tmp/ の代わりに .tmp/* も認める (C12。CR-199)
#   T122-T124 実台帳の commit-identity-gate の契約 (C12。CR-168): 設計の値・1 つずつ欠いた時・非選択の時
#   T125-T127 実台帳の permissions-deny-irreversible-git の --target 契約 (C12。CR-192): 全部ある時・1 行欠けた時・全部無い時
#   T85-T92（T86b 含む）実台帳の review-cycle-parameters の --target 契約: 「進まない兆候」「進まない時の扱い」の有無、converged-autonomy の /収束/ と issue-lifecycle の括弧書きとの干渉 (C12)
# 実行: bash .claude/skills/agent-harness-bootstrap/scripts/provenance-check.test.sh

set -uo pipefail
CHECK="$(cd "$(dirname "$0")" && pwd)/provenance-check.sh"
PASS=0; FAIL=0
t() { # $1=name $2=expect $3=actual
  if [[ "$2" == "$3" ]]; then PASS=$((PASS+1)); echo "ok - $1"
  else FAIL=$((FAIL+1)); echo "NOT OK - $1 (expect=$2 got=$3)"; fi
}

FIX=$(mktemp -d) || { echo "FATAL: mktemp failed"; exit 1; }
trap 'rm -rf "$FIX"' EXIT
cd "$FIX" || { echo "FATAL: cd fixture failed"; exit 1; }
export PROVENANCE_ROOT="$FIX"   # 既定の skills / commands / files[] 解決先を fixture に向ける
export PROVENANCE_KNOWHOW="$FIX/harness/knowhow.md"   # 既定（移植元の operational-knowhow.md 等）を fixture 側に向ける（無ければ C10 はスキップ）
mkdir -p .claude/skills/alpha .claude/skills/beta .claude/commands harness

write_skill() { # $1=name $2=provenance or "" (no metadata)
  if [[ -n "$2" ]]; then
    printf -- '---\nname: %s\ndescription: x\nmetadata:\n  provenance: %s\n---\n# %s\n' "$1" "$2" "$1" > ".claude/skills/$1/SKILL.md"
  else
    printf -- '---\nname: %s\ndescription: x\n---\n# %s\n' "$1" "$1" > ".claude/skills/$1/SKILL.md"
  fi
}
write_skill alpha author-preference
write_skill beta ""
echo "# cmd" > .claude/commands/rev.md
write_rubric() { # $1 = 全行に付ける要素 id
  cat > harness/rubric.md <<EOF
| # | 項目 | 要素 id | Y/N |
|---|------|--------|-----|
| 1 | a | $1 |  |
| 2 | b | $1 |  |
| 28b | c | $1 |  |
EOF
}
write_rubric core

write_manifest() { # $1 = elements JSON array body
  cat > harness/provenance.json <<EOF
{
  "schema": "harness-provenance/v1",
  "provenance_levels": {
    "official": {"default_selection": "include"},
    "author-preference": {"default_selection": "ask"},
    "repo-specific": {"default_selection": "exclude"}
  },
  "elements": [ $1 ]
}
EOF
}
run() { PROVENANCE_MANIFEST=harness/provenance.json PROVENANCE_RUBRIC=harness/rubric.md bash "$CHECK" "$@" >/dev/null 2>&1; echo $?; }

GOOD='{"id":"core","provenance":"official","rubric_items":[1,2,"28b"],"depends_on":[]},
       {"id":"skill-alpha","provenance":"author-preference","skills":["alpha"],"commands":["rev"],"depends_on":["core"]}'

write_manifest "$GOOD"
t "T1 整合した台帳は PASS" 0 "$(run)"

write_manifest '{"id":"core","provenance":"official","skills":["ghost"]}'
t "T2 存在しない skill 参照は FAIL" 1 "$(run)"

write_manifest '{"id":"core","provenance":"official","depends_on":["nowhere"]}'
t "T3 存在しない depends_on は FAIL" 1 "$(run)"

write_manifest '{"id":"core","provenance":"official","rubric_items":[99]}'
t "T4 rubric に無い項目番号は FAIL" 1 "$(run)"

write_manifest '{"id":"skill-alpha","provenance":"official","skills":["alpha"]}'
t "T5 metadata.provenance 不一致は FAIL" 1 "$(run)"

write_manifest "$GOOD"
write_skill beta author-preference
t "T6 台帳未登録 skill の metadata.provenance は FAIL" 1 "$(run)"
write_skill beta ""

write_manifest '{"id":"core","provenance":"official","skills":["ghost"]}'
t "T7 --report は常に exit 0" 0 "$(run --report)"

write_manifest '{"id":"core","provenance":"unknown-level"}'
t "T8 未定義 level は FAIL" 1 "$(run)"

write_manifest '{"id":"core","provenance":"official"},{"id":"core","provenance":"official"}'
t "T9 id 重複は FAIL" 1 "$(run)"

write_manifest '{"id":"a","provenance":"author-preference","skills":["alpha"]},{"id":"b","provenance":"official","skills":["alpha"]}'
t "T10 同一 skill を異なる provenance で二重所有は FAIL" 1 "$(run)"

write_rubric a
write_manifest '{"id":"a","provenance":"author-preference","skills":["alpha"],"rubric_items":[1,2,"28b"]},{"id":"b","provenance":"official","related_skills":["alpha"]}'
t "T11 related_skills 経由の参照は所有とみなさず PASS" 0 "$(run)"

# C9: rubric の id 列（逆方向）。以降の台帳は alpha を所有しないので metadata を外して C6 を切り離す
write_skill alpha ""
cat > harness/rubric.md <<'EOF'
| # | 項目 | 要素 id | Y/N |
|---|------|--------|-----|
| 1 | a | core |  |
| 2 | b（`x\|y` を含む） | core / extra |  |
EOF
write_manifest '{"id":"core","provenance":"official","rubric_items":[1,2]},{"id":"extra","provenance":"official","rubric_items":[2]}'
t "T12 rubric id 列と台帳が双方向に整合すれば PASS（エスケープ済み \\| はセル区切り扱いしない）" 0 "$(run)"
write_manifest '{"id":"core","provenance":"official","rubric_items":[1,2]},{"id":"extra","provenance":"official","rubric_items":[]}'
t "T13 rubric id 列にあるが台帳の rubric_items に無い（片方向 drift）は FAIL" 1 "$(run)"
write_manifest '{"id":"core","provenance":"official","rubric_items":[1,2]}'
t "T14 rubric id 列に台帳に無い id があれば FAIL" 1 "$(run)"

# C10: operational-knowhow.md の provenance 行
cat > harness/rubric.md <<'EOF'
| # | 項目 | 要素 id | Y/N |
|---|------|--------|-----|
| 1 | a | core |  |
EOF
write_manifest '{"id":"core","provenance":"official","rubric_items":[1]},{"id":"pref","provenance":"author-preference"}'
printf '### x\n\n> provenance: author-preference · id: pref\n\n### y\n\n> provenance: official · id: core（補足）\n' > harness/knowhow.md
runk() { PROVENANCE_MANIFEST=harness/provenance.json PROVENANCE_RUBRIC=harness/rubric.md PROVENANCE_KNOWHOW=harness/knowhow.md bash "$CHECK" "$@" >/dev/null 2>&1; echo $?; }
t "T15 knowhow の provenance 行が台帳と一致すれば PASS" 0 "$(runk)"
printf '### x\n\n> provenance: official · id: pref\n' > harness/knowhow.md
t "T16 knowhow の provenance 行の level が台帳と不一致なら FAIL" 1 "$(runk)"
printf '### x\n\n> provenance: author-preference · id: ghost\n' > harness/knowhow.md
t "T17 knowhow の provenance 行の id が台帳に無ければ FAIL" 1 "$(runk)"
rm -f harness/knowhow.md   # 以降のテストに C10 の残骸を持ち込まない

# C8 強化: provenance が同じでも二重所有は FAIL
write_rubric core
write_skill alpha author-preference
write_manifest '{"id":"core","provenance":"official","rubric_items":[1,2,"28b"]},{"id":"a","provenance":"author-preference","skills":["alpha"]},{"id":"b","provenance":"author-preference","skills":["alpha"]}'
t "T18 同一 provenance でも skill の二重所有は FAIL" 1 "$(run)"

# C3: files[]
write_manifest '{"id":"core","provenance":"official","rubric_items":[1,2,"28b"]},{"id":"a","provenance":"author-preference","skills":["alpha"],"files":["shared/rubric.yaml"]}'
t "T19 files[] のパスが存在しなければ FAIL" 1 "$(run)"
mkdir -p shared && echo "x: 1" > shared/rubric.yaml
t "T20 files[] のパスが存在すれば PASS" 0 "$(run)"

# C11: --selection
write_manifest '{"id":"core","provenance":"official","rubric_items":[1,2,"28b"]},{"id":"a","provenance":"author-preference","skills":["alpha"],"files":["shared/rubric.yaml"],"depends_on":["core"],"soft_depends_on":["rs"]},{"id":"rs","provenance":"repo-specific"}'
write_sel() { printf '{"schema":"harness-selection/v1","decided_by":"user","selections":{%s}}' "$1" > harness/sel.json; }
runs() { PROVENANCE_MANIFEST=harness/provenance.json PROVENANCE_RUBRIC=harness/rubric.md bash "$CHECK" --selection harness/sel.json >/dev/null 2>&1; echo $?; }
write_sel '"core":{"selected":true,"decided_by":"default"},"a":{"selected":true,"decided_by":"user"},"rs":{"selected":false,"decided_by":"excluded"}'
t "T21 全要素を網羅し依存も満たす selection は PASS（soft_depends_on 欠落は WARN のみ）" 0 "$(runs)"
write_sel '"core":{"selected":true,"decided_by":"default"},"a":{"selected":true,"decided_by":"user"}'
t "T22 selection に無い要素があれば FAIL" 1 "$(runs)"
write_sel '"core":{"selected":false,"decided_by":"user"},"a":{"selected":true,"decided_by":"user"},"rs":{"selected":false,"decided_by":"excluded"}'
t "T23 depends_on が非選択なら FAIL" 1 "$(runs)"
write_sel '"core":{"selected":true,"decided_by":"default"},"a":{"selected":false,"decided_by":"scale"},"rs":{"selected":true,"decided_by":"user"}'
t "T24 repo-specific を selected:true にすると FAIL" 1 "$(runs)"
write_sel '"core":{"selected":true,"decided_by":"maybe"},"a":{"selected":false,"decided_by":"scale"},"rs":{"selected":false,"decided_by":"excluded"}'
t "T25 decided_by の値域外は FAIL" 1 "$(runs)"

# C6: mixed は台帳保持者のみ / C10: 複数ファイル
write_rubric core
write_manifest '{"id":"core","provenance":"official","rubric_items":[1,2,"28b"]}'
write_skill alpha mixed
t "T26 agent-harness-bootstrap 以外の metadata.provenance: mixed は FAIL" 1 "$(run)"
write_skill alpha ""
printf '> provenance: official · id: core\n' > harness/k1.md
printf '> provenance: author-preference · id: core\n' > harness/k2.md
runk2() { PROVENANCE_MANIFEST=harness/provenance.json PROVENANCE_RUBRIC=harness/rubric.md PROVENANCE_KNOWHOW=harness/k1.md:harness/k2.md bash "$CHECK" >/dev/null 2>&1; echo $?; }
t "T27 C10 はコロン区切りの複数ファイルを検査する（2 つ目の不一致で FAIL）" 1 "$(runk2)"

# C11: skill-group の部分選択 / excluded の対応 / cwd 非依存
write_manifest '{"id":"core","provenance":"official","rubric_items":[1,2,"28b"]},{"id":"grp","kind":"skill-group","provenance":"author-preference","skills":["alpha"]},{"id":"rs","provenance":"repo-specific"}'
write_skill alpha author-preference
write_sel '"core":{"selected":true,"decided_by":"default"},"grp":{"selected":true,"decided_by":"user"},"rs":{"selected":false,"decided_by":"excluded"}'
t "T28 skill-group を selected:true にして skills[] が無ければ FAIL" 1 "$(runs)"
write_sel '"core":{"selected":true,"decided_by":"default"},"grp":{"selected":true,"decided_by":"user","skills":["ghost"]},"rs":{"selected":false,"decided_by":"excluded"}'
t "T29 skills[] に要素に無い skill があれば FAIL" 1 "$(runs)"
write_sel '"core":{"selected":true,"decided_by":"default"},"grp":{"selected":true,"decided_by":"user","skills":["alpha"]},"rs":{"selected":false,"decided_by":"excluded"}'
t "T30 skills[] が部分集合なら PASS" 0 "$(runs)"
write_sel '"core":{"selected":false,"decided_by":"excluded"},"grp":{"selected":false,"decided_by":"user","skills":["alpha"]},"rs":{"selected":false,"decided_by":"excluded"}'
t "T31 群 D 以外に decided_by:excluded を使うと FAIL" 1 "$(runs)"
write_sel '"core":{"selected":true,"decided_by":"default"},"grp":{"selected":false,"decided_by":"user"},"rs":{"selected":false,"decided_by":"user"}'
t "T32 群 D が excluded 以外なら FAIL" 1 "$(runs)"
write_sel '"core":{"selected":true,"decided_by":"default"},"grp":{"selected":true,"decided_by":"user","skills":["alpha"]},"rs":{"selected":false,"decided_by":"excluded"}'
t "T33 別 cwd（/）から絶対パス指定で実行しても PASS（cwd 非依存）" 0 "$(cd / && PROVENANCE_MANIFEST="$FIX/harness/provenance.json" PROVENANCE_RUBRIC="$FIX/harness/rubric.md" bash "$CHECK" --selection "$FIX/harness/sel.json" >/dev/null 2>&1; echo $?)"

# C12: --target（生成物の契約検査）。beta は rs（repo-specific）が所有するので metadata を合わせる
mkdir -p tgt/.claude/rules tgt/.claude/skills
write_skill beta repo-specific
write_manifest '{"id":"core","provenance":"official","rubric_items":[1,2,"28b"],"target_contract":{"when_selected":[{"type":"file_exists","path":"CLAUDE.md"},{"type":"grep_absent","path":"CLAUDE.md","pattern":"<!-- id:"},{"type":"emphasis_max","path":"CLAUDE.md","max":5}],"when_unselected":[]}},{"id":"split","provenance":"official","target_contract":{"when_selected":[{"type":"file_exists","path":".claude/rules/code-quality.md"},{"type":"import","path":".claude/rules/code-quality.md"},{"type":"frontmatter_paths","path":".claude/rules/review.md"}],"when_unselected":[]}},{"id":"issue","provenance":"author-preference","target_contract":{"when_selected":[{"type":"grep","path":".claude/rules","pattern":"issues/open"}],"when_unselected":[{"type":"grep_absent","path":"CLAUDE.md","pattern":"issues/open"},{"type":"dir_absent","path":"issues"}]}},{"id":"grp","kind":"skill-group","provenance":"author-preference","skills":["alpha"]},{"id":"rs","provenance":"repo-specific","skills":["beta"]}'
write_sel_t() { printf '{"schema":"harness-selection/v1","decided_by":"user","selections":{%s}}' "$1" > tgt/.claude/harness-selection.json; }
runt() { PROVENANCE_MANIFEST=harness/provenance.json PROVENANCE_RUBRIC=harness/rubric.md bash "$CHECK" --target tgt >/dev/null 2>&1; echo $?; }
write_sel_t '"core":{"selected":true,"decided_by":"default"},"split":{"selected":true,"decided_by":"default"},"issue":{"selected":false,"decided_by":"user"},"grp":{"selected":false,"decided_by":"user"},"rs":{"selected":false,"decided_by":"excluded"}'
printf '# CLAUDE.md\n\n@.claude/rules/code-quality.md\n\n## ルート構成\nIMPORTANT: x\n' > tgt/CLAUDE.md
printf -- '---\ndescription: cq\n---\n# cq\n' > tgt/.claude/rules/code-quality.md
printf -- '---\ndescription: r\npaths:\n  - "**/*.ts"\n---\n# review\n' > tgt/.claude/rules/review.md
t "T34 契約を満たす生成物は PASS" 0 "$(runt)"
printf '# CLAUDE.md\n<!-- id: core -->\n@.claude/rules/code-quality.md\n' > tgt/CLAUDE.md
t "T35 id マーカーが残っていれば FAIL" 1 "$(runt)"
printf '# CLAUDE.md\n\n@.claude/rules/code-quality.md\n' > tgt/CLAUDE.md
mkdir -p tgt/issues
t "T36 非選択要素のディレクトリ（issues/）があれば FAIL（混入）" 1 "$(runt)"
rmdir tgt/issues
printf -- '---\ndescription: r\n---\n# review\n' > tgt/.claude/rules/review.md
t "T37 path-scope rules に paths: が無ければ FAIL" 1 "$(runt)"
printf -- '---\ndescription: r\npaths:\n  - "**/*.ts"\n---\n# review\n' > tgt/.claude/rules/review.md
mkdir -p tgt/.claude/skills/alpha && echo "---" > tgt/.claude/skills/alpha/SKILL.md
t "T38 非選択 skill が対象にあれば FAIL（混入）" 1 "$(runt)"
rm -rf tgt/.claude/skills/alpha
printf '# CLAUDE.md\n\n## x\n' > tgt/CLAUDE.md
t "T39 選択要素の import 行が無ければ FAIL（名ばかり常時 load）" 1 "$(runt)"
printf '# CLAUDE.md\n\n@.claude/rules/code-quality.md\n' > tgt/CLAUDE.md
mkdir -p tgt/.setup-automate
t "T40 .setup-automate/ があるのに .gitignore 未登録なら FAIL" 1 "$(runt)"
printf '.setup-automate/\n' > tgt/.gitignore
t "T41 .gitignore に登録すれば PASS" 0 "$(runt)"
write_sel_t '"core":{"selected":false,"decided_by":"user"},"split":{"selected":true,"decided_by":"default"},"issue":{"selected":false,"decided_by":"user"},"grp":{"selected":false,"decided_by":"user"},"rs":{"selected":false,"decided_by":"excluded"}'
t "T42 official 要素を selected:false にすると FAIL（公式由来は外せない）" 1 "$(runt)"
write_sel_t '"core":{"selected":true,"decided_by":"default"},"split":{"selected":true,"decided_by":"default"},"issue":{"selected":true,"decided_by":"user"},"grp":{"selected":false,"decided_by":"user"},"rs":{"selected":false,"decided_by":"excluded"}'
t "T43 選択した要素の契約語句（issues/open）が rules に無ければ FAIL（抜け）" 1 "$(runt)"
printf -- '---\ndescription: iw\npaths:\n  - "issues/**"\n---\n# issue-workflow\nissues/open に起票\n' > tgt/.claude/rules/issue-workflow.md
t "T44 契約語句を含めれば PASS" 0 "$(runt)"

# path_map: 既存プロジェクトの実在ファイルへ契約パスを読み替え / CLAUDE.md の grep は @import 先も見る
mkdir -p tgt/docs/protocols
printf -- '---\ndescription: dev\npaths:\n  - "**/*"\n---\n# dev rules\n' > tgt/docs/protocols/rules-dev.md
rm -f tgt/.claude/rules/review.md
printf '{"schema":"harness-selection/v1","decided_by":"user","path_map":{".claude/rules/review.md":"docs/protocols/rules-dev.md"},"selections":{"core":{"selected":true,"decided_by":"default"},"split":{"selected":true,"decided_by":"default"},"issue":{"selected":true,"decided_by":"user"},"grp":{"selected":false,"decided_by":"user"},"rs":{"selected":false,"decided_by":"excluded"}}}' > tgt/.claude/harness-selection.json
t "T46 path_map で frontmatter_paths の対象を実在ファイルに読み替えれば PASS" 0 "$(runt)"
printf '{"schema":"harness-selection/v1","decided_by":"user","path_map":{".claude/rules/review.md":"docs/protocols/ghost.md"},"selections":{"core":{"selected":true,"decided_by":"default"},"split":{"selected":true,"decided_by":"default"},"issue":{"selected":true,"decided_by":"user"},"grp":{"selected":false,"decided_by":"user"},"rs":{"selected":false,"decided_by":"excluded"}}}' > tgt/.claude/harness-selection.json
t "T47 path_map の読み替え先が無ければ FAIL" 1 "$(runt)"
write_sel_t '"core":{"selected":true,"decided_by":"default"},"split":{"selected":true,"decided_by":"default"},"issue":{"selected":false,"decided_by":"user"},"grp":{"selected":false,"decided_by":"user"},"rs":{"selected":false,"decided_by":"excluded"}'
printf -- '---\ndescription: r\npaths:\n  - "**/*.ts"\n---\n# review\n' > tgt/.claude/rules/review.md
printf '# CLAUDE.md\n\n@.claude/rules/code-quality.md\n@docs/protocols/rules-dev.md\n' > tgt/CLAUDE.md
printf -- '---\ndescription: dev\n---\n# dev\nissues/open に起票する\n' > tgt/docs/protocols/rules-dev.md
t "T48 非選択要素の語句が @import 先にあっても FAIL（CLAUDE.md の grep は import 先を含む）" 1 "$(runt)"
printf -- '---\ndescription: dev\n---\n# dev\n' > tgt/docs/protocols/rules-dev.md
t "T49 import 先から語句を消せば PASS" 0 "$(runt)"

# deferred（長期計画）: 契約を skip し issue の実在を要求する
printf '{"schema":"harness-selection/v1","decided_by":"user","selections":{"core":{"selected":true,"decided_by":"default"},"split":{"selected":true,"decided_by":"default"},"issue":{"selected":true,"decided_by":"user","deferred":true,"issue":"docs/issues/open/x.md"},"grp":{"selected":false,"decided_by":"user"},"rs":{"selected":false,"decided_by":"excluded"}}}' > tgt/.claude/harness-selection.json
rm -f tgt/.claude/rules/issue-workflow.md
t "T50 deferred で issue ファイルが無ければ FAIL" 1 "$(runt)"
mkdir -p tgt/docs/issues/open && echo "# issue" > tgt/docs/issues/open/x.md
t "T51 deferred + issue 実在なら契約未充足でも PASS（実装は長期計画）" 0 "$(runt)"
printf '{"schema":"harness-selection/v1","decided_by":"user","selections":{"core":{"selected":true,"decided_by":"default"},"split":{"selected":true,"decided_by":"default"},"issue":{"selected":false,"decided_by":"user","deferred":true,"issue":"docs/issues/open/x.md"},"grp":{"selected":false,"decided_by":"user"},"rs":{"selected":false,"decided_by":"excluded"}}}' > tgt/.claude/harness-selection.json
t "T52 deferred は selected:true が必要（false なら FAIL）" 1 "$(runt)"
write_sel_t '"core":{"selected":true,"decided_by":"default"},"split":{"selected":true,"decided_by":"default"},"issue":{"selected":false,"decided_by":"user"},"grp":{"selected":false,"decided_by":"user"},"rs":{"selected":false,"decided_by":"excluded"}'

# no_frontmatter_paths（常時 load の rules に paths: が無いこと。grep_absent は MULTILINE 無しで ^ が効かないため専用 type）
write_manifest '{"id":"core","provenance":"official","rubric_items":[1,2,"28b"]},{"id":"np","provenance":"official","target_contract":{"when_selected":[{"type":"no_frontmatter_paths","path":".claude/rules/always.md"}],"when_unselected":[]}},{"id":"grp","kind":"skill-group","provenance":"author-preference","skills":["alpha"]},{"id":"rs","provenance":"repo-specific","skills":["beta"]}'
write_sel_t '"core":{"selected":true,"decided_by":"default"},"np":{"selected":true,"decided_by":"default"},"grp":{"selected":false,"decided_by":"user"},"rs":{"selected":false,"decided_by":"excluded"}'
printf '# CLAUDE.md\n\n## ルート構成\n' > tgt/CLAUDE.md
printf -- '---\npaths:\n  - "**/*.ts"\n---\n# always\n' > tgt/.claude/rules/always.md
t "T56 no_frontmatter_paths: frontmatter に paths: があれば FAIL" 1 "$(runt)"
printf -- '---\nfoo: bar\n---\n# always\n' > tgt/.claude/rules/always.md
t "T57 no_frontmatter_paths: frontmatter に paths: が無ければ PASS" 0 "$(runt)"
printf '# always\n\npaths: は本文の説明文にだけ出る\n' > tgt/.claude/rules/always.md
t "T58 no_frontmatter_paths: 本文にだけ paths: がある（frontmatter 無し）なら PASS" 0 "$(runt)"
printf -- '---
foo: bar
---
# always

paths: 本文の説明
' > tgt/.claude/rules/always.md
t "T58b no_frontmatter_paths: frontmatter はあるが paths: は本文にだけある → PASS" 0 "$(runt)"
rm -f tgt/.claude/rules/always.md
t "T59 no_frontmatter_paths: 対象ファイルが無ければ FAIL" 1 "$(runt)"

# 実台帳の契約自己検査（default 選択で契約が満たせる・矛盾しない）。fixture ではなく本リポジトリの台帳で走る
t "T45 実台帳: default 選択の target_contract は満たせて矛盾しない（contract-selfcheck.sh）" 0 "$(env -u PROVENANCE_ROOT -u PROVENANCE_KNOWHOW bash "$(dirname "$CHECK")/contract-selfcheck.sh" >/dev/null 2>&1; echo $?)"

# 実台帳の claude-md-tdd-order（工程順序の段落）: 契約語句の抜け検出 (C12) と depends_on の成立条件 (C11)
REAL_MANIFEST="$(cd "$(dirname "$CHECK")/.." && pwd)/provenance.json"
PY=""; for c in python3 python py; do pp="$(command -v "$c" 2>/dev/null)" || continue
  case "$pp" in */WindowsApps/*) continue ;; esac
  if "$c" -c "print(1)" >/dev/null 2>&1; then PY="$c"; break; fi; done
gen_real_sel() { # $1=出力パス $2=selected:true を強制する id(カンマ区切り) $3=selected:false を強制する id
  "$PY" - "$REAL_MANIFEST" "$1" "$2" "$3" <<'PY'
import json, sys
man, out, force_true, force_false = sys.argv[1:5]
els = json.load(open(man, encoding="utf-8"))["elements"]
by = {e["id"]: e for e in els}
ft = [x for x in force_true.split(",") if x]
ff = set(x for x in force_false.split(",") if x)
sel = set()
def add(i):
    if i in sel or i in ff:
        return
    sel.add(i)
    for dep in by[i].get("depends_on", []):
        add(dep)
for e in els:
    if e["provenance"] == "official":
        add(e["id"])
for i in ft:
    add(i)
out_sel = {}
for e in els:
    i = e["id"]
    if e["provenance"] == "repo-specific" or e.get("portable") is False:
        out_sel[i] = {"selected": False, "decided_by": "excluded"}
    elif i in sel:
        ent = {"selected": True, "decided_by": "default"}
        if e.get("kind") == "skill-group":
            ent["skills"] = e.get("skills", [])[:1]
        out_sel[i] = ent
    else:
        out_sel[i] = {"selected": False, "decided_by": "user"}
json.dump({"schema": "harness-selection/v1", "decided_by": "user", "selections": out_sel},
          open(out, "w", encoding="utf-8"), ensure_ascii=False)
PY
}
runreal() { env -u PROVENANCE_ROOT -u PROVENANCE_KNOWHOW bash "$CHECK" "$@" 2>&1 | grep -c "claude-md-tdd-order"; }
mkdir -p real/.claude
gen_real_sel real/.claude/harness-selection.json claude-md-tdd-order ""
printf '# CLAUDE.md\n\n## 応答ルール\n完全パスを明記する。\n' > real/CLAUDE.md
t "T53 claude-md-tdd-order を選択して CLAUDE.md に工程順序の語句が無ければ違反として報告される" 1 "$(runreal --target real)"
printf '# CLAUDE.md\n\n## 実装の工程順序\n設計 → テスト設計 → テスト実装(Red) → 実装 の順で行う。\n' > real/CLAUDE.md
t "T54 語句を含めれば claude-md-tdd-order の違反は出ない" 0 "$(runreal --target real)"
gen_real_sel real/.claude/harness-selection.json claude-md-tdd-order skill-single-session-tdd
t "T55 claude-md-tdd-order を選び skill-single-session-tdd を外すと depends_on で違反" 1 "$(runreal --selection real/.claude/harness-selection.json)"

# 実台帳の model-selection-policy / model-selection-operator-defaults の --target 契約
runid() { local id="$1"; shift; env -u PROVENANCE_ROOT -u PROVENANCE_KNOWHOW bash "$CHECK" "$@" 2>&1 | grep -c "^C12 $id "; }
rm -rf ms && mkdir -p ms/.claude
printf '# CLAUDE.md\n\n## モデルの選び方\n.claude/model-selection.json に従う。\n' > ms/CLAUDE.md
printf '{"requirements": [{"id": "MS-01", "origin": "official"}]}\n' > ms/.claude/model-selection.json
gen_real_sel ms/.claude/harness-selection.json model-selection-policy model-selection-operator-defaults
t "T60 model-selection-policy を選び JSON と CLAUDE.md の参照があれば違反は出ない" 0 "$(runid model-selection-policy --target ms)"
rm -f ms/.claude/model-selection.json
t "T61 model-selection-policy を選び .claude/model-selection.json が無ければ違反（file_exists と files[] の 2 件）" 2 "$(runid model-selection-policy --target ms)"
printf '{"requirements": [{"id": "OP-01", "origin":"operator"}]}\n' > ms/.claude/model-selection.json
printf '{}\n' > ms/.claude/model-selection.operator.json
t "T62 operator を選ばずに operator ファイルと origin operator が持ち込まれると違反（file_absent・files[]・grep_absent の 3 件）" 3 "$(runid model-selection-operator-defaults --target ms)"
rm -f ms/.claude/model-selection.operator.json
printf '{"requirements": [{"id": "MS-01", "origin": "official"}]}\n' > ms/.claude/model-selection.json
t "T63 operator を選ばず持ち込みも無ければ operator の違反は出ない" 0 "$(runid model-selection-operator-defaults --target ms)"
gen_real_sel ms/.claude/harness-selection.json model-selection-operator-defaults ""
t "T64 operator を選んだのに .claude/model-selection.operator.json が無ければ違反（file_exists と files[] の 2 件）" 2 "$(runid model-selection-operator-defaults --target ms)"

# 実台帳の session-boundary-policy の --target 契約（handoff-management を選ばない移植先）
rm -rf sb && mkdir -p sb/.claude
printf '# CLAUDE.md\n\n## セッションの区切り方\n同じ session で続けるか、区切るか、引継ぎメモを書くかは .claude/session-boundary.json の判定表（上から順に当てはめる）で決める。後始末や同じ作業の続きは同じ session で続け、引継ぎメモは作らない。\n' > sb/CLAUDE.md
printf '{"schema": "session-boundary/v1"}\n' > sb/.claude/session-boundary.json
gen_real_sel sb/.claude/harness-selection.json session-boundary-policy handoff-management
t "T65 session-boundary-policy を選び JSON と CLAUDE.md の参照があれば違反は出ない" 0 "$(runid session-boundary-policy --target sb)"
t "T68 session-boundary-policy を選び handoff-management を選ばない時、note の文面を貼っても handoff-management の違反は出ない" 0 "$(runid handoff-management --target sb)"
rm -f sb/.claude/session-boundary.json
t "T66 session-boundary-policy を選び .claude/session-boundary.json が無ければ違反（file_exists と files[] の 2 件）" 2 "$(runid session-boundary-policy --target sb)"
printf '{"schema": "session-boundary/v1"}\n' > sb/.claude/session-boundary.json
gen_real_sel sb/.claude/harness-selection.json "" session-boundary-policy
t "T67 session-boundary-policy を選ばずに JSON と CLAUDE.md の参照が持ち込まれると違反（file_absent・files[]・grep_absent の 3 件）" 3 "$(runid session-boundary-policy --target sb)"

# 実台帳の handoff-management / session-restore-hook の script 契約（移植先に script が無ければ検出する）
rm -rf hm && mkdir -p hm/.claude/rules hm/.claude/scripts
printf '# CLAUDE.md\n\nhandoff は利用者が貼った時だけ受領する。\n' > hm/CLAUDE.md
printf 'handoff の規約。本文の見出しに「得られた成果と証拠」を持つ\n' > hm/.claude/rules/issue-workflow.md
printf '.tmp/\n' > hm/.gitignore
printf '{"hooks": {"SessionStart": []}}\n' > hm/.claude/settings.json
gen_real_sel hm/.claude/harness-selection.json handoff-management,session-restore-hook ""
t "T69 handoff-management を選んだのに .claude/scripts/handoff_lifecycle.py が無ければ違反 1 件" 1 "$(runid handoff-management --target hm)"
t "T70 session-restore-hook を選んだのに .claude/scripts/handoff-remind.sh が無ければ違反 1 件" 1 "$(runid session-restore-hook --target hm)"
printf '# x\n' > hm/.claude/scripts/handoff_lifecycle.py
printf '# x\n' > hm/.claude/scripts/handoff-remind.sh
t "T71 script が両方あれば handoff-management と session-restore-hook の違反は出ない" 0 "$(( $(runid handoff-management --target hm) + $(runid session-restore-hook --target hm) ))"
printf 'handoff の規約\n' > hm/.claude/rules/issue-workflow.md
t "T120 handoff-management を選んだのに issue-workflow.md に本文の 8 見出しの「得られた成果と証拠」が無ければ違反 1 件（CR-167）" 1 "$(runid handoff-management --target hm)"
printf 'handoff の規約。本文の見出しに「得られた成果と証拠」を持つ\n' > hm/.claude/rules/issue-workflow.md
t "T121 issue-workflow.md に「得られた成果と証拠」があれば handoff-management の違反は出ない" 0 "$(runid handoff-management --target hm)"
# handoff を追跡する書き方（.tmp/* と !.tmp/handoffs/）でも、.tmp/ と同じく除外済みと数える（CR-199 の審査の指摘）
printf '.tmp/*\n!.tmp/handoffs/\n' > hm/.gitignore
t "T160 .gitignore が案内の 2 行（.tmp/* と !.tmp/handoffs/）でも handoff-management の違反は出ない" 0 "$(runid handoff-management --target hm)"
printf '!.tmp/handoffs/\n' > hm/.gitignore
t "T161 .tmp/ も .tmp/* も無ければ handoff-management の違反 1 件" 1 "$(runid handoff-management --target hm)"
printf '.tmp/\n' > hm/.gitignore
printf '# CLAUDE.md\n' > hm/CLAUDE.md
rm -rf hm/.claude/rules
printf '{}\n' > hm/.claude/settings.json
gen_real_sel hm/.claude/harness-selection.json "" handoff-management,session-restore-hook
t "T72 handoff-management と session-restore-hook を選ばないのに script を持ち込むと、それぞれ違反 1 件" 2 "$(( $(runid handoff-management --target hm) + $(runid session-restore-hook --target hm) ))"

# 実台帳の permissions-deny-irreversible-git の --target 契約（取り消せない git の操作の deny の 36 行。CR-192）
dg_settings() { # $1=出力パス $2=入れない規則（空なら全部入れる）
  "$PY" - "$1" "$2" <<'PY'
import json, sys
forms = ["git reset --hard*", "git reset * --hard*", "git clean *", "git stash drop *", "git stash clear *",
         "git push --force*", "git push * --force*", "git push -f *", "git push * -f*",
         "git push* -f*", "git push* -uf*", "git push* +*", "git -* push* --force*", "git -* push* -f*",
         "git -* reset* --hard*", "git -* clean -*", "git -* stash drop*", "git -* stash clear*"]
deny = [f"{tool}({x})" for tool in ("Bash", "PowerShell") for x in forms]
assert not sys.argv[2] or sys.argv[2] in deny
json.dump({"permissions": {"deny": [r for r in deny if r != sys.argv[2]]}}, open(sys.argv[1], "w", encoding="utf-8"), indent=2)
PY
}
rm -rf dg && mkdir -p dg/.claude && printf '# CLAUDE.md\n' > dg/CLAUDE.md
gen_real_sel dg/.claude/harness-selection.json permissions-deny-irreversible-git ""
dg_settings dg/.claude/settings.json ""
t "T125 deny の 36 行がそろえば違反は出ない（CR-192）" 0 "$(runid permissions-deny-irreversible-git --target dg)"
dg_settings dg/.claude/settings.json 'PowerShell(git push* +*)'
t "T126 1 行（PowerShell の + の形）が無ければ違反 1 件" 1 "$(runid permissions-deny-irreversible-git --target dg)"
printf '{}\n' > dg/.claude/settings.json
t "T127 deny が 1 行も無ければ違反 36 件" 36 "$(runid permissions-deny-irreversible-git --target dg)"

# 実台帳の changelog-practice の --target 契約（ファイルの有無ではなく、harness の変更エントリの有無で判定する）
rm -rf cl && mkdir -p cl/.claude
printf '# CLAUDE.md\n' > cl/CLAUDE.md
printf '# Changelog\n\nThe format is based on Keep a Changelog.\n\n## [Unreleased]\n\n### Added\n- 料金プランページ\n' > cl/CHANGELOG.md
gen_real_sel cl/.claude/harness-selection.json "" changelog-practice
t "T73 changelog-practice を選ばず、harness の記述が無い製品の CHANGELOG.md があっても違反は出ない" 0 "$(runid changelog-practice --target cl)"
printf '# CHANGELOG\n\n- **11-01**: `CLAUDE.md` に応答ルールの節を足した。\n' > cl/CHANGELOG.md
t "T74 changelog-practice を選ばずに harness の変更エントリがある CHANGELOG.md を持ち込むと違反 1 件" 1 "$(runid changelog-practice --target cl)"
gen_real_sel cl/.claude/harness-selection.json changelog-practice ""
t "T75 changelog-practice を選び、CHANGELOG.md に harness の変更エントリがあれば違反は出ない" 0 "$(runid changelog-practice --target cl)"
printf '# Changelog\n\n## [Unreleased]\n- 料金プランページ\n' > cl/CHANGELOG.md
t "T76 changelog-practice を選んだのに CHANGELOG.md に harness の変更エントリが無ければ違反 1 件" 1 "$(runid changelog-practice --target cl)"

# 実台帳の claude-md-requirements-midwork-capture の --target 契約（作業中に届いた要望を要件台帳へ足す 1 節）
rm -rf mw && mkdir -p mw/.claude
printf '# CLAUDE.md

## 作業中に届いた要望
開発対象の機能・改善の要望を作業中に受けたら、作業を続ける前に test-first-development の要件台帳へ原文のまま add する。
' > mw/CLAUDE.md
gen_real_sel mw/.claude/harness-selection.json claude-md-requirements-midwork-capture,skill-test-first-development ""
t "T77 claude-md-requirements-midwork-capture を選び CLAUDE.md に節があれば違反は出ない" 0 "$(runid claude-md-requirements-midwork-capture --target mw)"
printf '# CLAUDE.md
' > mw/CLAUDE.md
t "T78 claude-md-requirements-midwork-capture を選んだのに CLAUDE.md に節が無ければ違反 1 件" 1 "$(runid claude-md-requirements-midwork-capture --target mw)"
gen_real_sel mw/.claude/harness-selection.json "" claude-md-requirements-midwork-capture
t "T79 claude-md-requirements-midwork-capture を選ばず節も無ければ違反は出ない" 0 "$(runid claude-md-requirements-midwork-capture --target mw)"
printf '# CLAUDE.md

要件台帳へ原文のまま add する。
' > mw/CLAUDE.md
t "T80 claude-md-requirements-midwork-capture を選ばないのに節を持ち込むと違反 1 件" 1 "$(runid claude-md-requirements-midwork-capture --target mw)"

# 実台帳の session-ledger の --target 契約（script・hook 5 本・CLAUDE.md の段落・.tmp/ の gitignore）
rm -rf sl && mkdir -p sl/.claude/scripts sl/.claude/hooks
printf '# CLAUDE.md\n\nsession の指示の台帳: 利用者の指示は hook が .tmp/session-ledger/ に記録する（session-ledger）。\n' > sl/CLAUDE.md
printf '.tmp/\n' > sl/.gitignore
touch sl/.claude/scripts/session_ledger.py sl/.claude/hooks/user-prompt-capture.sh sl/.claude/hooks/post-write-tmp-register.sh sl/.claude/hooks/stop-session-ledger-gate.sh sl/.claude/hooks/session-end-ledger.sh sl/.claude/hooks/session-start-ledger-orphans.sh
gen_real_sel sl/.claude/harness-selection.json session-ledger,issue-tracker,knowhow-ledger ""
t "T81 session-ledger を選び script・hook 5 本・CLAUDE.md の段落があれば違反は出ない" 0 "$(runid session-ledger --target sl)"
printf '.tmp/*\n!.tmp/handoffs/\n' > sl/.gitignore
t "T162 .gitignore が .tmp/* と !.tmp/handoffs/ でも session-ledger の違反は出ない" 0 "$(runid session-ledger --target sl)"
printf '.tmp/\n' > sl/.gitignore
rm -f sl/.claude/scripts/session_ledger.py
t "T82 session-ledger を選んだのに script をコピーし忘れると違反 1 件" 1 "$(runid session-ledger --target sl)"
rm -rf sl && mkdir -p sl/.claude
printf '# CLAUDE.md\n' > sl/CLAUDE.md
gen_real_sel sl/.claude/harness-selection.json "" session-ledger
t "T83 session-ledger を選ばず script も hook も無ければ違反は出ない" 0 "$(runid session-ledger --target sl)"
mkdir -p sl/.claude/hooks && touch sl/.claude/hooks/user-prompt-capture.sh
t "T84 session-ledger を選ばないのに hook を持ち込むと違反 1 件" 1 "$(runid session-ledger --target sl)"

# 実台帳の review-cycle-parameters の --target 契約（CR-81 の段 3: 不合格は回数で止めず、直しが進まない兆候で見直す）
RC_NEW_REVIEW='# review\n\n独立 2〜4 本並列 + converged findings。不合格は回数で止めず直す。次の、直しが進まない兆候のどれかが出たら見直す。\n'
RC_NEW_CLAUDE='# CLAUDE.md\n\n3. 作業 → 自検証 → 他者レビュー。skills → レビュー用 skill で 90 点合格。不合格は直して再レビュー（直しが進まない時の扱いは `.claude/rules/review.md`）\n'
rm -rf rc && mkdir -p rc/.claude/rules
gen_real_sel rc/.claude/harness-selection.json review-cycle-parameters ""
printf '%b' "$RC_NEW_REVIEW" > rc/.claude/rules/review.md
printf '%b' "$RC_NEW_CLAUDE" > rc/CLAUDE.md
t "T85 review-cycle-parameters を選び review.md に converged と「進まない兆候」、CLAUDE.md に「進まない時の扱い」があれば違反は出ない" 0 "$(runid review-cycle-parameters --target rc)"
printf '# review\n\n独立 2〜4 本並列 + converged findings。3 回 FAIL で中断・ユーザーに報告。\n' > rc/.claude/rules/review.md
t "T86 review-cycle-parameters を選んだのに review.md に「進まない兆候」が無ければ違反 1 件" 1 "$(runid review-cycle-parameters --target rc)"
printf '%b' "$RC_NEW_REVIEW" > rc/.claude/rules/review.md
printf '# CLAUDE.md\n\n3. 作業 → 自検証 → 他者レビュー。skills → レビュー用 skill で 90 点合格／3 回 FAIL で起票・中断\n' > rc/CLAUDE.md
t "T86b review-cycle-parameters を選んだのに CLAUDE.md に「進まない時の扱い」が無ければ違反 1 件" 1 "$(runid review-cycle-parameters --target rc)"
rm -rf rc && mkdir -p rc/.claude/rules
gen_real_sel rc/.claude/harness-selection.json "" review-cycle-parameters
printf '# review\n\n別エージェントでレビューする。不合格なら修正して再レビュー。\n' > rc/.claude/rules/review.md
printf '# CLAUDE.md\n\n3. 作業 → 自検証 → 他者レビュー。不合格なら修正して再レビュー\n' > rc/CLAUDE.md
t "T87 review-cycle-parameters を選ばず、どちらの語も無ければ違反は出ない" 0 "$(runid review-cycle-parameters --target rc)"
printf '# review\n\n不合格なら修正して再レビュー。直しが進まない兆候が出たら見直す。\n' > rc/.claude/rules/review.md
t "T88 review-cycle-parameters を選ばないのに review.md に「進まない兆候」があれば違反 1 件" 1 "$(runid review-cycle-parameters --target rc)"
rm -f rc/.claude/rules/review.md
printf '%b' "$RC_NEW_CLAUDE" > rc/CLAUDE.md
t "T89 review-cycle-parameters を選ばないのに CLAUDE.md に「進まない時の扱い」があれば違反 1 件" 1 "$(runid review-cycle-parameters --target rc)"
rm -rf rc && mkdir -p rc/.claude/rules
gen_real_sel rc/.claude/harness-selection.json converged-autonomy,review-cycle-parameters ""
printf '%b' "$RC_NEW_REVIEW" > rc/.claude/rules/review.md
printf '%b' "$RC_NEW_CLAUDE" > rc/CLAUDE.md
t "T90 新しい語は converged-autonomy の「収束」の確かめを空振りにしない" 1 "$(runid converged-autonomy --target rc)"
rm -rf rc && mkdir -p rc/.claude/rules
gen_real_sel rc/.claude/harness-selection.json review-cycle-parameters issue-lifecycle
printf '%b' "$RC_NEW_REVIEW" > rc/.claude/rules/review.md
printf '%b' "$RC_NEW_CLAUDE" > rc/CLAUDE.md
t "T91 issue-lifecycle を選ばず括弧書きを削った review.md なら違反は出ない" 0 "$(( $(runid review-cycle-parameters --target rc) + $(runid issue-lifecycle --target rc) ))"
printf '# review\n\n独立 2〜4 本並列 + converged findings。直しが進まない兆候が出たら見直し、同じ兆候なら利用者に報告する（issue-lifecycle を選んだ時は issues/open/ に起票する）。\n' > rc/.claude/rules/review.md
t "T92 issue-lifecycle を選ばないのに review.md に起票の括弧書きが残ると違反 1 件" 1 "$(runid issue-lifecycle --target rc)"

# ---------- CR-118 L2: git_pre_push_hook と settings_hook（設計 .tmp/work/cr118/design-l2l3.md rev.5.2 のテスト戦略） ----------
# fixture の git は端末の設定から隔離する（global の core.hooksPath などで期待値が崩れないように）
: > "$FIX/gitconfig-empty"
export GIT_CONFIG_GLOBAL="$FIX/gitconfig-empty" GIT_CONFIG_NOSYSTEM=1
mkdir -p "$FIX/ghroot"
printf '| # | 項目 | 要素 id | Y/N |\n|---|------|--------|-----|\n' > harness/gh-rubric.md
GH_GIT='{"type":"git_pre_push_hook","entry":"entry.sh","mark":"# mark v1","chained_pattern":"runner\\.py|entry\\.sh"}'
GH_SET='{"type":"settings_hook","event":"PreToolUse","pattern":"gate\\.sh"}'
gh_manifest() { # $1 = when_selected の中身
  cat > harness/gh.json <<EOF
{"schema": "harness-provenance/v1", "provenance_levels": {"author-preference": {"default_selection": "ask"}},
 "elements": [{"id": "gh", "provenance": "author-preference", "target_contract": {"when_selected": [ $1 ], "when_unselected": []}}]}
EOF
}
gh_manifest "$GH_GIT,$GH_SET"
ENTRY_TXT=$'#!/bin/sh\n# mark v1\n'
gh_settings() { # $1=dir $2=JSON
  printf '%s\n' "$2" > "$1/.claude/settings.json"
}
GH_SETTINGS_OK='{"hooks":{"PreToolUse":[{"matcher":"Bash","hooks":[{"type":"command","command":"bash x/gate.sh"}]}]}}'
GH_SEL='{"schema":"harness-selection/v1","decided_by":"user","selections":{"gh":{"selected":true,"decided_by":"user"}}}'
gh_setup() { # $1=dir（git init・entry.sh・settings.json・選択記録。hook は置かない）
  rm -rf "$1"; mkdir -p "$1/.claude"
  git init -q "$1"
  printf '%s' "$ENTRY_TXT" > "$1/entry.sh"
  gh_settings "$1" "$GH_SETTINGS_OK"
  printf '%s' "$GH_SEL" > "$1/.claude/harness-selection.json"
}
gh_hook() { # $1=hook の file $2=中身（printf の %b）
  mkdir -p "$(dirname "$1")"; printf '%b' "$2" > "$1"; chmod +x "$1"
}
gh_run() { # $1=dir。残りは env の代入。出力は $FIX/gh.out、exit を返す
  local d="$1"; shift
  env "$@" PROVENANCE_ROOT="$FIX/ghroot" PROVENANCE_MANIFEST=harness/gh.json PROVENANCE_RUBRIC=harness/gh-rubric.md \
    bash "$CHECK" --target "$d" > "$FIX/gh.out" 2>&1; echo $?
}
gh_has() { grep -qF -- "$1" "$FIX/gh.out" && echo yes || echo no; }   # 固定の文字列で照合する（'.' を任意の 1 字にしない）

gh_setup gh1; gh_hook gh1/.git/hooks/pre-push "$ENTRY_TXT"
t "T93 hook と登録が揃えば PASS" 0 "$(gh_run gh1)"
rm -f gh1/.git/hooks/pre-push
t "T94 pre-push が無ければ FAIL" 1 "$(gh_run gh1)"
t "T94 出力に「pre-push の hook が無い」と対象からの相対パスがあり、fixture の絶対パスを含まない" "yes yes no" "$(gh_has 'pre-push の hook が無い') $(gh_has .git/hooks/pre-push) $(gh_has "$(basename "$FIX")")"
gh_hook gh1/.git/hooks/pre-push "${ENTRY_TXT}echo extra\n"
t "T95 印はあるが入口と違う（古い版）なら「pre-push の hook が入口と違う」と置き場の表示で FAIL" "1 yes yes" "$(gh_run gh1) $(gh_has 'pre-push の hook が入口と違う') $(gh_has .git/hooks/pre-push)"
gh_hook gh1/.git/hooks/pre-push '#!/bin/sh\necho other\n'
t "T96 印の無い別の hook なら「pre-push の hook が入口と違う」と置き場の表示で FAIL" "1 yes yes" "$(gh_run gh1) $(gh_has 'pre-push の hook が入口と違う') $(gh_has .git/hooks/pre-push)"
gh_hook gh1/.git/hooks/pre-push '#!/bin/sh\r\n# mark v1\r\n'
t "T97 CRLF の写しは同じとみなして PASS" 0 "$(gh_run gh1)"
if [[ "$(python -c 'import os;print(os.name)' 2>/dev/null)" == "nt" ]]; then
  echo "skip - T97b POSIX で実行の権限が無ければ FAIL（os.name が nt の端末では見ない）"
else
  gh_hook gh1/.git/hooks/pre-push "$ENTRY_TXT"; chmod 644 gh1/.git/hooks/pre-push
  t "T97b POSIX で実行の権限が無ければ FAIL" 1 "$(gh_run gh1)"
  t "T97b 出力に「実行の権限が無い」" yes "$(gh_has 実行の権限が無い)"
fi
gh_setup gh2; git -C gh2 config core.hooksPath .githooks
gh_hook gh2/.githooks/pre-push '#!/bin/sh\nexec .claude/hooks/entry.sh "$@"\n'
t "T98 core.hooksPath の先から入口を呼べば PASS" 0 "$(gh_run gh2)"
gh_hook gh2/.githooks/pre-push '#!/bin/sh\npython runner.py githook pre-push "$@"\n'
t "T99 core.hooksPath の先から runner を直接呼べば PASS" 0 "$(gh_run gh2)"
rm -f gh2/.githooks/pre-push; gh_hook gh2/.git/hooks/pre-push "$ENTRY_TXT"
t "T100 core.hooksPath を設定したのに .git/hooks にだけあれば「pre-push の hook が無い」で FAIL（git が使わない置き場は数えない）" "1 yes" "$(gh_run gh2) $(gh_has 'pre-push の hook が無い')"
gh_hook gh2/.githooks/pre-push '#!/bin/sh\necho nothing\n'
t "T100b core.hooksPath の先の pre-push が入口を呼ばなければ「pre-push の hook が入口を呼んでいない」と置き場の表示で FAIL" "1 yes yes" "$(gh_run gh2) $(gh_has 'pre-push の hook が入口を呼んでいない') $(gh_has .githooks/pre-push)"
rm -rf ghmain ghwt; git init -q ghmain
git -C ghmain -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m init
git -C ghmain worktree add -q "$FIX/ghwt" 2>/dev/null
mkdir -p ghwt/.claude; printf '%s' "$ENTRY_TXT" > ghwt/entry.sh; gh_settings ghwt "$GH_SETTINGS_OK"
printf '%s' "$GH_SEL" > ghwt/.claude/harness-selection.json
gh_hook ghmain/.git/hooks/pre-push "$ENTRY_TXT"
t "T101 worktree の対象は common dir の hook で PASS" 0 "$(gh_run ghwt)"
rm -f ghmain/.git/hooks/pre-push
t "T101b worktree の対象で hook が無ければ FAIL" 1 "$(gh_run ghwt)"
t "T101b 出力に「対象の外の置き場」があり本体の dir の名前を含まない" "yes no" "$(gh_has 対象の外の置き場) $(gh_has ghmain)"
gh_setup gh3; rm -rf gh3/.git
t "T102 git のリポジトリでなければ FAIL" 1 "$(gh_run gh3)"
t "T102 出力に「確かめられない」があり git の stderr（fatal:）を含まない" "yes no" "$(gh_has 確かめられない) $(gh_has fatal:)"
gh_setup gh4; gh_setup gh5; gh_hook gh5/.git/hooks/pre-push "$ENTRY_TXT"
t "T102b 受け継いだ GIT_DIR の repo の hook では PASS せず、対象の「pre-push の hook が無い」で FAIL" "1 yes" "$(gh_run gh4 GIT_DIR="$FIX/gh5/.git") $(gh_has 'pre-push の hook が無い')"
OUTSIDE="$FIX/ghoutside-$$"; rm -rf "$OUTSIDE"; mkdir -p "$OUTSIDE"; gh_setup gh6; git -C gh6 config core.hooksPath "$OUTSIDE"
t "T104 対象の外の置き場の hook が無ければ FAIL" 1 "$(gh_run gh6)"
t "T104 出力に「対象の外の置き場」があり外の dir の名前を含まない" "yes no" "$(gh_has 対象の外の置き場) $(gh_has "$(basename "$OUTSIDE")")"
rm -rf "$OUTSIDE"
# T104d 置き場の表示は大文字と小文字を保つ（rev.8。nt では normcase した path から作ると小文字になる）
gh_setup gh9; git -C gh9 config core.hooksPath MyHooks; mkdir -p gh9/MyHooks
t "T104d core.hooksPath の先に hook が無ければ FAIL" 1 "$(gh_run gh9)"
t "T104d 出力に MyHooks/pre-push がそのままの表記である" yes "$(gh_has MyHooks/pre-push)"
gh_setup gh7; gh_hook gh7/.git/hooks/pre-push "$ENTRY_TXT"; rm -f gh7/entry.sh
t "T104b 入口が無ければ FAIL" 1 "$(gh_run gh7)"
t "T104b 出力に「入口が無い」" yes "$(gh_has 入口が無い)"
# T104c 壊れた入力は違反になり落ちない（1 本の規則の表）
gh_case() { # $1=名前 $2=期待する語
  local rc; rc=$(gh_run gh8)
  t "T104c $1 は FAIL で Traceback を出さず「$2」" "1 no yes" "$rc $(gh_has Traceback) $(gh_has "$2")"
}
gh_setup gh8; mkdir -p gh8/.git/hooks/pre-push
gh_case "(a) pre-push が dir" 確かめられない
gh_setup gh8; gh_hook gh8/.git/hooks/pre-push "$ENTRY_TXT"
gh_manifest '{"type":"git_pre_push_hook","entry":"entry.sh","chained_pattern":"x"},'"$GH_SET"
gh_case "(b) mark が無い" "check の欄が不正"
gh_manifest '{"type":"git_pre_push_hook","entry":"entry.sh","mark":"# mark v1","chained_pattern":"("},'"$GH_SET"
gh_case "(c) chained_pattern がコンパイルできない" "check の欄が不正"
gh_manifest "$GH_GIT"',{"type":"settings_hook","event":"PreToolUse","pattern":5}'
gh_case "(d) settings_hook の pattern が数" "check の欄が不正"
gh_manifest "$GH_GIT,$GH_SET"
rm -f gh8/.claude/settings.json
gh_case "(e) settings.json が無い" "に当たる登録が無い"
t "T104c (e) 出力に「settings.json が無い」を添える" yes "$(gh_has 'settings.json が無い')"
gh_settings gh8 '{"hooks": []}'
gh_case "(f) hooks が配列" "に当たる登録が無い"
gh_settings gh8 '{"hooks":{"PreToolUse":{"hooks":[{"command":"gate.sh"}]}}}'
gh_case "(g) hooks.PreToolUse が object" "に当たる登録が無い"
gh_settings gh8 '{"hooks":{"PreToolUse":[{"matcher":"Bash"}]}}'
gh_case "(h) 要素に hooks が無い" "に当たる登録が無い"
gh_settings gh8 '{"hooks":{"PreToolUse":[{"hooks":[{"command":5}]}]}}'
gh_case "(i) command が数" "に当たる登録が無い"
gh_setup gh9; gh_hook gh9/.git/hooks/pre-push "$ENTRY_TXT"; gh_settings gh9 '{"hooks":{"PreToolUse":[]}}'
t "T105 settings.json に登録が無ければ「に当たる登録が無い」で FAIL" "1 yes" "$(gh_run gh9) $(gh_has 'に当たる登録が無い')"
gh_settings gh9 '{"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":"bash x/gate.sh"}]}]}}'
t "T106 別の event に登録しても「に当たる登録が無い」で FAIL" "1 yes" "$(gh_run gh9) $(gh_has 'に当たる登録が無い')"
printf '{"hooks": ' > gh9/.claude/settings.json
t "T107 settings.json が JSON でなければ「JSON として読めない」で FAIL" "1 yes" "$(gh_run gh9) $(gh_has 'JSON として読めない')"

# T110-T116（設計 .tmp/work/cr118/design-l2l3.md rev.2〜rev.4 で足した。基準の HEAD では新しい種類が「未知の check type」になり Red。記録は .tmp/work/cr118/evidence/red-l2l3-r3-head.log、rev.5 の T117〜T119 は red-l2l3-r5.log）
gh_setup gh11; printf '%b' "${ENTRY_TXT}\xff\n" > gh11/entry.sh; gh_hook gh11/.git/hooks/pre-push "${ENTRY_TXT}\xff\n"
t "T110 不正な UTF-8 の行が hook と入口の両方にあれば、置換して読んで同じとみなし PASS" 0 "$(gh_run gh11)"
gh_setup gh12; git -C gh12 config core.hooksPath ""; gh_hook gh12/.git/hooks/pre-push "$ENTRY_TXT"
t "T111 空の core.hooksPath では git が .git/hooks を使わないので「pre-push の hook が無い」「対象の外の置き場」で FAIL" "1 yes yes" "$(gh_run gh12) $(gh_has 'pre-push の hook が無い') $(gh_has 対象の外の置き場)"
gh_setup gh13; gh_hook gh13/.git/hooks/pre-push '#!/bin/sh\r# mark v1\n'
t "T112 1 行目の改行が単独の CR なら、CRLF だけを直す規則では入口と違うので「入口と違う」で FAIL（splitlines で比べる実装なら同じとみなして通る）" "1 yes" "$(gh_run gh13) $(gh_has 入口と違う)"
gh_setup gh14; mkdir -p gh14/tools; mv gh14/entry.sh gh14/tools/entry.sh; gh_hook gh14/.git/hooks/pre-push "$ENTRY_TXT"
printf '%s' '{"schema":"harness-selection/v1","decided_by":"user","path_map":{"entry.sh":"tools/entry.sh"},"selections":{"gh":{"selected":true,"decided_by":"user"}}}' > gh14/.claude/harness-selection.json
t "T113 (a) path_map で entry を読み替えれば PASS" 0 "$(gh_run gh14)"
mkdir -p gh14/alt; gh_settings gh14 '{"hooks":{"PreToolUse":[]}}'; printf '%s\n' "$GH_SETTINGS_OK" > gh14/alt/settings.json
printf '%s' '{"schema":"harness-selection/v1","decided_by":"user","path_map":{"entry.sh":"tools/entry.sh",".claude/settings.json":"alt/settings.json"},"selections":{"gh":{"selected":true,"decided_by":"user"}}}' > gh14/.claude/harness-selection.json
t "T113 (b) settings.json は path_map で読み替えず、固定の場所に登録が無ければ「に当たる登録が無い」で FAIL" "1 yes" "$(gh_run gh14) $(gh_has 'に当たる登録が無い')"
gh_setup gh15; gh_hook gh15/.git/hooks/pre-push "$ENTRY_TXT"; printf '\xef\xbb\xbf%s\n' "$GH_SETTINGS_OK" > gh15/.claude/settings.json
t "T114 BOM つきの settings.json も読んで PASS" 0 "$(gh_run gh15)"
rm -rf gh16; git init -q gh16; mkdir -p gh16/sub/.claude; printf '%s' "$ENTRY_TXT" > gh16/sub/entry.sh
gh_settings gh16/sub "$GH_SETTINGS_OK"; printf '%s' "$GH_SEL" > gh16/sub/.claude/harness-selection.json; gh_hook gh16/.git/hooks/pre-push "$ENTRY_TXT"
t "T115 対象が別の repo の下の dir なら、git が返す外側の hooks で判定して PASS" 0 "$(gh_run gh16/sub)"
gh_setup gh17; git -C gh17 config core.hooksPath .githooks; gh_hook gh17/.githooks/pre-push '#!/bin/sh\necho MARKER_ZZ9\n'
gh_settings gh17 '{"hooks":{"PreToolUse":[{"hooks":[{"type":"command","command":"bash MARKER_ZZ9.sh"}]}]}}'
t "T116 目的の 2 つの違反の文と置き場の表示を出し、追跡対象の file の中身（目印の文字列）は写さずに FAIL" "1 yes yes yes no" "$(gh_run gh17) $(gh_has 'pre-push の hook が入口を呼んでいない') $(gh_has .githooks/pre-push) $(gh_has 'に当たる登録が無い') $(gh_has MARKER_ZZ9)"
# T117-T119（設計 .tmp/work/cr118/design-l2l3.md rev.5。implementation ゲート 1 回目の指摘: 表示を git が返した置き場から作り、symlink の先の名前を使わない・path_map の入口が対象の外なら違反）
gh_symlink() { # $1=link の先 $2=link。作れなければ 1（この端末の Git Bash は既定で写しを作るので nativestrict で作る）
  MSYS=winsymlinks:nativestrict ln -s "$1" "$2" 2>/dev/null && [[ -L "$2" ]]
}
gh_setup gh18; git -C gh18 config core.hooksPath .githooks; mkdir -p gh18/docs gh18/.githooks; printf '#!/bin/sh\necho other\n' > gh18/docs/NAME_ZZ8
if gh_symlink "$PWD/gh18/docs/NAME_ZZ8" gh18/.githooks/pre-push; then
  t "T117 symlink の pre-push では、表示は git の置き場で、link の先の名前を写さずに FAIL" "1 yes yes no" "$(gh_run gh18) $(gh_has 'pre-push の hook が入口を呼んでいない') $(gh_has .githooks/pre-push) $(gh_has NAME_ZZ8)"
else echo "skip - T117 symlink を作れない端末では見ない（表示が realpath を使わないことはコードで確かめる）"; fi
OUT118="$FIX/ghout118-$$"; rm -rf "$OUT118"; mkdir -p "$OUT118"; printf '%s' "$ENTRY_TXT" > "$OUT118/entry.sh"
gh_setup gh19; gh_hook gh19/.git/hooks/pre-push "$ENTRY_TXT"
printf '{"schema":"harness-selection/v1","decided_by":"user","path_map":{"entry.sh":"../%s/entry.sh"},"selections":{"gh":{"selected":true,"decided_by":"user"}}}' "$(basename "$OUT118")" > gh19/.claude/harness-selection.json
t "T118 path_map の入口が対象の外なら「入口が対象の外」で FAIL し、外の dir の名前を含まない" "1 yes no" "$(gh_run gh19) $(gh_has 入口が対象の外) $(gh_has "$(basename "$OUT118")")"
gh_setup gh20; gh_hook gh20/.git/hooks/pre-push "$ENTRY_TXT"; rm -f gh20/entry.sh
if gh_symlink "$OUT118/entry.sh" gh20/entry.sh; then
  t "T118b symlink の入口が対象の外なら「入口が対象の外」で FAIL し、外の dir の名前を含まない" "1 yes no" "$(gh_run gh20) $(gh_has 入口が対象の外) $(gh_has "$(basename "$OUT118")")"
else echo "skip - T118b symlink を作れない端末では見ない"; fi
gh_setup gh22; gh_hook gh22/.git/hooks/pre-push "$ENTRY_TXT"; mkdir -p gh22/tools; mv gh22/entry.sh gh22/tools/entry.sh
if gh_symlink "$PWD/gh22/tools/entry.sh" gh22/entry.sh; then
  t "T118c symlink の入口が対象の中を指すなら PASS（誤って「入口が対象の外」にしない）" "0 no" "$(gh_run gh22) $(gh_has 入口が対象の外)"
else echo "skip - T118c symlink を作れない端末では見ない"; fi
gh_setup gh23; gh_hook gh23/.git/hooks/pre-push "$ENTRY_TXT"
printf '{"schema":"harness-selection/v1","decided_by":"user","path_map":{"entry.sh":"../gh23/entry.sh"},"selections":{"gh":{"selected":true,"decided_by":"user"}}}' > gh23/.claude/harness-selection.json
t "T118d path_map が字の上で ../ でも、解くと対象の中なら PASS（誤って「入口が対象の外」にしない）" "0 no" "$(gh_run gh23) $(gh_has 入口が対象の外)"
gh_setup gh21; mkdir -p gh21/.githooks
SHORT21=""; [[ "$(python -c 'import os;print(os.name)')" == nt ]] && SHORT21=$(python -c "import ctypes,sys;b=ctypes.create_unicode_buffer(1024);ctypes.windll.kernel32.GetShortPathNameW(sys.argv[1],b,1024);print(b.value)" "$(cygpath -w "$PWD/gh21/.githooks")" 2>/dev/null)
LONG21=$(cygpath -w "$PWD/gh21/.githooks" 2>/dev/null)
if [[ -n "$SHORT21" && "$SHORT21" != "$LONG21" ]]; then
  git -C gh21 config core.hooksPath "$SHORT21"
  SHORT_PART21=$(python -c 'import sys; s=sys.argv[1].split(chr(92)); l=sys.argv[2].split(chr(92)); print(next(a for a, b in zip(s, l) if a != b))' "$SHORT21" "$LONG21")   # 短い名前と長い名前で違う最初の構成要素（短い名前の側）
  t "T119 短い名前の構成要素（~ を含む）を取り出せた（取り出せないと下の否定の確かめが空振りする）" yes "$([[ "$SHORT_PART21" == *"~"* ]] && echo yes || echo no)"
  t "T119 綴りが対象と違う置き場は「対象の中の置き場（綴りが対象と違う）」で FAIL し、短い名前を写さない" "1 yes yes no" "$(gh_run gh21) $(gh_has 'pre-push の hook が無い') $(gh_has '対象の中の置き場（綴りが対象と違う）') $(gh_has "$SHORT_PART21")"
else echo "skip - T119 8.3 の短い名前を取れない端末では見ない"; fi

# T108 hook-status と同じ判定（実物の台帳・local_targets.py・入口で 8 状態を比べる）
REAL_DIR="$(cd "$(dirname "$CHECK")/.." && pwd)"
REAL_LT="$REAL_DIR/../../hooks/local_targets.py"
REAL_ENTRY="$REAL_DIR/../../hooks/git-pre-push-local-targets.sh"
if [[ ! -f "$REAL_LT" || ! -f "$REAL_ENTRY" ]]; then
  echo "skip - T108 移植元の local_targets.py が無い環境では見ない"
else
  REAL_CHECK=$(python - "$REAL_DIR/provenance.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
e = next(x for x in d["elements"] if x.get("id") == "local-targets")
c = [c for c in e["target_contract"]["when_selected"] if c.get("type") == "git_pre_push_hook"]
print(json.dumps(c[0]) if len(c) == 1 else "")
PY
)
  if [[ -z "$REAL_CHECK" ]]; then
    t "T108 実台帳の local-targets に git_pre_push_hook の check がある" yes no
  else
    gh_manifest "$REAL_CHECK"
    ENTRY_REL=$(python -c 'import json,sys;print(json.loads(sys.argv[1])["entry"])' "$REAL_CHECK")
    t108_mismatch=0
    for st in same crlf extra other none hp_runner hp_entry hp_none; do
      gh_setup gh10; mkdir -p "gh10/$(dirname "$ENTRY_REL")"; cp "$REAL_ENTRY" "gh10/$ENTRY_REL"
      hp=0; hookf=gh10/.git/hooks/pre-push
      case $st in hp_*) hp=1; git -C gh10 config core.hooksPath .githooks; hookf=gh10/.githooks/pre-push;; esac
      case $st in
        same) cp "$REAL_ENTRY" "$hookf"; chmod +x "$hookf";;
        crlf) mkdir -p "$(dirname "$hookf")"; tr -d '\r' < "$REAL_ENTRY" | sed 's/$/\r/' > "$hookf"; chmod +x "$hookf";;
        extra) cp "$REAL_ENTRY" "$hookf"; echo "echo extra" >> "$hookf"; chmod +x "$hookf";;
        other) gh_hook "$hookf" '#!/bin/sh\necho other\n';;
        none) :;;
        hp_runner) gh_hook "$hookf" '#!/bin/sh\npython .claude/hooks/local_targets.py githook pre-push "$@"\n';;
        hp_entry) gh_hook "$hookf" '#!/bin/sh\nexec .claude/hooks/git-pre-push-local-targets.sh "$@"\n';;
        hp_none) gh_hook "$hookf" '#!/bin/sh\necho nothing\n';;
      esac
      want=$(python - "$REAL_LT" "$hp" "$hookf" "gh10/$ENTRY_REL" <<'PY'
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location("lt_real", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
rd = lambda p: open(p, "rb").read().decode("utf-8", errors="replace") if os.path.isfile(p) else None
st = m.hook_install_decision(sys.argv[2] == "1", rd(sys.argv[3]), m._lf(rd(sys.argv[4]) or ""))
print(0 if st in ("keep", "chained") else 1)
PY
)
      got=$(gh_run gh10)
      case $st in same|crlf|hp_runner|hp_entry) design=0;; *) design=1;; esac   # 設計の表: keep 2・chained 2 は満たす、他は違反
      [[ "$want" == "$got" && "$want" == "$design" ]] || { t108_mismatch=$((t108_mismatch+1)); echo "  T108 $st: 設計=$design hook_install_decision=$want provenance-check=$got"; }
    done
    t "T108 8 状態で設計の表・hook_install_decision・provenance-check の判定が一致" 0 "$t108_mismatch"
  fi
fi
t "T109 実台帳の local-targets に git_pre_push_hook 1 件と settings_hook 2 件（PreToolUse・SessionStart）が設計の値で" yes "$(python - "$REAL_DIR/provenance.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
ws = next(x for x in d["elements"] if x.get("id") == "local-targets")["target_contract"]["when_selected"]
want = [{"type": "git_pre_push_hook", "entry": ".claude/hooks/git-pre-push-local-targets.sh", "mark": "# local-targets pre-push v1",
         "chained_pattern": "local_targets\\.py|git-pre-push-local-targets\\.sh"},
        {"type": "settings_hook", "event": "PreToolUse", "pattern": "pre-git-local-targets-gate\\.sh"},
        {"type": "settings_hook", "event": "SessionStart", "pattern": "session-start-local-targets\\.sh"}]
got = [c for c in ws if c.get("type") in ("git_pre_push_hook", "settings_hook")]
key = lambda c: json.dumps(c, sort_keys=True)
print("yes" if sorted(map(key, got)) == sorted(map(key, want)) else "no")
PY
)"

# ---------- CR-168: 実台帳の commit-identity-gate（設計 plan.md 4 節の P1〜P3） ----------
CI_CONTRACT=$(python - "$REAL_DIR/provenance.json" harness/gh.json <<'PY'
import json, sys
man, out = sys.argv[1:3]
e = next((x for x in json.load(open(man, encoding="utf-8"))["elements"] if x.get("id") == "commit-identity-gate"), {"target_contract": {}})
json.dump({"schema": "harness-provenance/v1", "provenance_levels": {"author-preference": {"default_selection": "ask"}},
           "elements": [{"id": "gh", "provenance": "author-preference", "target_contract": e["target_contract"]}]}, open(out, "w", encoding="utf-8"))
H = ".claude/hooks/"
grep = {"path": "CLAUDE.md", "pattern": "commit-identity\\.local\\.json"}
want = {"when_selected": [{"type": "file_exists", "path": H + "pre-git-commit-identity-gate.sh"},
                          {"type": "file_exists", "path": H + "commit_identity.py"},
                          {"type": "file_exists", "path": H + "skill_review_narrow.py"},
                          dict(grep, type="grep"),
                          {"type": "gitignore", "pattern": ".claude/commit-identity.local.json"},
                          {"type": "settings_hook", "event": "PreToolUse", "pattern": "pre-git-commit-identity-gate\\.sh"}],
        "when_unselected": [{"type": "file_absent", "path": H + "pre-git-commit-identity-gate.sh"},
                            {"type": "file_absent", "path": H + "commit_identity.py"},
                            dict(grep, type="grep_absent")]}
print("yes" if e["target_contract"] == want else "no")
PY
)
t "T122 実台帳の commit-identity-gate の契約が設計の値と一致する" yes "$CI_CONTRACT"
ci_setup() { # $1=dir（全部そろった対象）
  gh_setup "$1"; mkdir -p "$1/.claude/hooks"
  : > "$1/.claude/hooks/pre-git-commit-identity-gate.sh"; : > "$1/.claude/hooks/commit_identity.py"; : > "$1/.claude/hooks/skill_review_narrow.py"
  printf '# x\n\n設定は .claude/commit-identity.local.json に書く。\n' > "$1/CLAUDE.md"
  printf '.claude/commit-identity.local.json\n' > "$1/.gitignore"
  gh_settings "$1" '{"hooks":{"PreToolUse":[{"matcher":"Bash|PowerShell","hooks":[{"type":"command","command":"bash .claude/hooks/pre-git-commit-identity-gate.sh"}]}]}}'
}
ci_setup ci1
t "T123 選んだ対象に全部あれば PASS" 0 "$(gh_run ci1)"
ci_setup ci2; : > ci2/.gitignore
t "T123 .gitignore の行が無ければ FAIL し、その行を示す" "1 yes" "$(gh_run ci2) $(gh_has .claude/commit-identity.local.json)"
ci_setup ci3; gh_settings ci3 "$GH_SETTINGS_OK"
t "T123 settings.json の登録が無ければ FAIL し、hook の名前を示す" "1 yes" "$(gh_run ci3) $(gh_has pre-git-commit-identity-gate)"
ci_setup ci4; printf '# x\n' > ci4/CLAUDE.md
t "T123 CLAUDE.md に設定の置き場が無ければ FAIL し、CLAUDE.md を示す" "1 yes" "$(gh_run ci4) $(gh_has CLAUDE.md)"
ci_setup ci5; rm -f ci5/.claude/hooks/skill_review_narrow.py
t "T123 照合の部品が無ければ FAIL し、その名前を示す" "1 yes" "$(gh_run ci5) $(gh_has skill_review_narrow.py)"
ci_unselect() { printf '{"schema":"harness-selection/v1","decided_by":"user","selections":{"gh":{"selected":false,"decided_by":"user"}}}' > "$1/.claude/harness-selection.json"; }
ci_setup ci6; ci_unselect ci6; printf '# x\n' > ci6/CLAUDE.md; rm -f ci6/.claude/hooks/pre-git-commit-identity-gate.sh ci6/.claude/hooks/commit_identity.py
t "T124 選ばない対象に照合の部品だけがあっても PASS" 0 "$(gh_run ci6)"
: > ci6/.claude/hooks/commit_identity.py
t "T124 選ばない対象に本体があれば FAIL し、その名前を示す" "1 yes" "$(gh_run ci6) $(gh_has commit_identity.py)"
unset GIT_CONFIG_GLOBAL GIT_CONFIG_NOSYSTEM

echo "---"
echo "PASS=$PASS FAIL=$FAIL"
[[ $FAIL -eq 0 ]]
