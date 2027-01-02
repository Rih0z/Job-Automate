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
#   T181-T195 CLAUDE.md の取り込みの読み方（CR-216）: 確かに読まれる形・読まれうる形・段と相対・未確認・link・上限・下の階と上の階・comment・文字コードと .gitignore の BOM
#   T50-T52 deferred（長期計画）: issue 実在の要求・契約 skip・selected:true 必須
#   T53-T55 実台帳の claude-md-tdd-order: CLAUDE.md の工程順序の段落の契約 (C12) と depends_on (C11)
#   T56-T59（T58b 含む）no_frontmatter_paths（常時 load rules に frontmatter の paths: が無い）(C12)
#   T93-T119（T97b・T100b・T101b・T102b・T104b・T104c・T104d 含む。T110-T116 は設計 rev.2〜rev.4 で足した: 不正な UTF-8・空の core.hooksPath・単独の CR・path_map は entry だけ・BOM・別の repo の下の dir・追跡対象の中身を写さない）git_pre_push_hook と settings_hook（CR-118 の L2）: hook-status と同じ判定・core.hooksPath・worktree・GIT_DIR・対象の外のパスを出さない・壊れた入力・実台帳の契約 (C12)。T117-T119 は設計 rev.5 で足した: symlink の先の名前を表示に使わない・入口が対象の外・綴りが対象と違う置き場
#   T200-T203 C:/ と C:\ の形のパス・コメントの中の入口名・実台帳の local-propagation の hook の登録・壊れた選択記録の --report
#   T196-T199 契約と共通の検査が読むパスの入口・調べる量の上限・読めない物・選択記録の file 自身（CR-216）
#   T220-T224 移植元の clone を中身で見つける・deny の違反の理由の文・review-commands だけの移植・調べられない隣と link・gate の要素の script の欠け（CR-75・CR-251）
#   T225-T227 改善のループの要素（CR-219）: 気づきの記録の契約・一部だけを選んだ時の WARN・組で入れた対象と気づきの記録だけを選ばない対象
#   T228 第一原則の要素（CR-185）: 対象に貼る template.md の文面が契約を満たす・選ばない時の混入・既定で入らない・ほかの要素の混入と読まれない
#   T120-T121 実台帳の handoff-management の --target 契約: issue-workflow.md に本文の 8 見出し（「得られた成果と証拠」）があるか (C12。CR-167)
#   T210-T217 実台帳の契約（CR-44・CR-41・CR-54）: .env の deny の書き方・通知の script の置き場・選ばない要素に残った参照・外した要素の記録・check の欄の誤り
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
git init -q tgt   # git に聞けない対象は、下の階の CLAUDE.md の有無が分からず「未確認」（終了コード 3）になる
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
mv tgt/.claude/rules/issue-workflow.md harness/   # 前の試験の rules にも選ばない要素の語句があり、残すと「未確認」になる
t "T49 import 先から語句を消せば PASS" 0 "$(runt)"
mv harness/issue-workflow.md tgt/.claude/rules/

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

# ---------- CR-44・CR-41・CR-54: 書き方と置き場の違い・選ばない要素の参照・外した要素の記録 ----------
v44() { env -u PROVENANCE_ROOT -u PROVENANCE_KNOWHOW bash "$CHECK" --target "$1" > "$FIX/v44.out" 2>&1; grep -q '検査が途中で止まった' "$FIX/v44.out" && printf '途中停止 '; printf '%s %s' "$(grep -c "^C12 $2 " "$FIX/v44.out")" "$(grep -c "^未確認 $2 " "$FIX/v44.out")"; } # 要素 $2 の「違反の数 未確認の数」。検査が途中で落ちた時は、0 件と読まない
v44_has() { grep -qF -- "$1" "$FIX/v44.out" && echo yes || echo no; }
v44_map() { # $1=選択の記録 $2=path_map の JSON
  "$PY" - "$1" "$2" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8")); d["path_map"] = json.loads(sys.argv[2])
json.dump(d, open(sys.argv[1], "w", encoding="utf-8"), ensure_ascii=False)
PY
}
# T210-T213 実台帳の permissions-deny-sensitive: deny の配列だけを、公式の文書にある書き方の一覧と照らす
rm -rf ds && mkdir -p ds/.claude ds/alt && printf '# CLAUDE.md\n' > ds/CLAUDE.md
gen_real_sel ds/.claude/harness-selection.json permissions-deny-sensitive ""
ds_run() { printf '%s\n' "$1" > ds/.claude/settings.json; v44 ds permissions-deny-sensitive; } # $1=settings.json の中身
for r in 'Read(./.env)' 'Read(.env)' 'Read(**/.env)' 'Read(//**/.env)' 'Read(*.env)'; do
  t "T210 deny に $r があれば、違反も未確認も出ない（CR-44）" "0 0" "$(ds_run "{\"permissions\":{\"deny\":[5,null,\"$r\"]}}")"
done
t "T210 JSON の escape で書いた形（\\u0052ead(.env)）も、解いて照らす" "0 0" "$(ds_run '{"permissions":{"deny":["\u0052ead(.env)"]}}')"
t "T210 BOM と CRLF のある settings.json も読む" "0 0" "$(ds_run $'\xef\xbb\xbf{"permissions":\r\n{"deny":["Read(.env)"]}}\r')"
t "T211 Read(./.env) が allow にだけあれば違反 1 件" "1 0" "$(ds_run '{"permissions":{"allow":["Read(./.env)"],"deny":["Read(./secrets/**)"]}}')"
t "T211 違反の文は、認める書き方の一覧を出し、対象の deny の中身を写さない" "yes no" "$(v44_has 'Read(./.env) / Read(.env) / Read(**/.env) / Read(//**/.env) / Read(*.env)') $(v44_has 'secrets')"
t "T211 deny が別の名前（Read(**/.env.local)）だけなら違反 1 件" "1 0" "$(ds_run '{"permissions":{"deny":["Read(**/.env.local)"]}}')"
t "T212 deny が配列でなければ違反 1 件" "1 0" "$(ds_run '{"permissions":{"deny":"Read(./.env)"}}')"
t "T212 最上位がオブジェクトでなければ違反 1 件" "1 0" "$(ds_run '["Read(./.env)"]')"
t "T212 permissions がオブジェクトでなければ違反 1 件" "1 0" "$(ds_run '{"permissions":["Read(./.env)"]}')"
for j in '{}' '{"permissions":{"allow":[]}}' '{"permissions":{"deny":[]}}'; do t "T212 deny が無いか空（$j）なら違反 1 件（見張り）" "1 0" "$(ds_run "$j")"; done
t "T212 壊れた JSON は違反 1 件" "1 0" "$(ds_run '{"permissions":{"deny":["Read(./.env)"]}')"
printf '{"permissions":{"deny":["Read(./.env)"]}}\n' > ds/alt/s.json; v44_map ds/.claude/harness-selection.json '{".claude/settings.json":"alt/s.json"}'
t "T212 settings.json は path_map の先でなく、決まった場所を見る" "1 0" "$(ds_run '{}')"
v44_map ds/.claude/harness-selection.json '{}'; rm -f ds/.claude/settings.json
t "T212 settings.json が無ければ違反 1 件（見張り）" "1 0" "$(v44 ds permissions-deny-sensitive)"
printf '{"permissions":{"deny":["Read(./.env)"]},"x":"\x83\x5c"}' > ds/.claude/settings.json
t "T212 UTF-8 の文章として読めない settings.json は、違反でなく「未確認」" "0 0 yes" "$(v44 ds permissions-deny-sensitive) $(v44_has '.claude/settings.json に、中を確かめられない物が')"
t "T213 deny に打ち消し（Read(!…)）もあれば、違反でなく「未確認」1 件" "0 1" "$(ds_run '{"permissions":{"deny":["Read(./.env)","Read(!.env.zz6)"]}}')"
t "T213 未確認の文に、打ち消しの行の中身を写さない" no "$(v44_has zz6)"
t "T213 認める書き方が無く、打ち消しだけなら違反 1 件" "1 0" "$(ds_run '{"permissions":{"deny":["Read(!.env)"]}}')"
# T214 path_map で script の置き場を変えた移植: 通知の script は、同じディレクトリの handoff_lifecycle.py を呼ぶ
rm -rf pm && mkdir -p pm/.claude/scripts pm/tools && printf '# CLAUDE.md\n' > pm/CLAUDE.md && printf '{"hooks":{"SessionStart":[]}}\n' > pm/.claude/settings.json
HL=.claude/scripts/handoff_lifecycle.py; HR=.claude/scripts/handoff-remind.sh
for f in "$HL" "$HR" tools/handoff_lifecycle.py tools/handoff-remind.sh; do printf '# x\n' > "pm/$f"; done
pm_run() { gen_real_sel pm/.claude/harness-selection.json handoff-management,session-restore-hook ""; v44_map pm/.claude/harness-selection.json "$1"; v44 pm session-restore-hook; } # $1=path_map
t "T214 2 本とも既定の置き場なら違反は出ない" "0 0" "$(pm_run '{}')"
t "T214 2 本を同じ別のディレクトリに置けば違反は出ない（CR-44）" "0 0" "$(pm_run "{\"$HL\":\"./tools/handoff_lifecycle.py\",\"$HR\":\"tools/handoff-remind.sh\"}")"
t "T214 handoff_lifecycle.py だけを移すと違反 1 件" "1 0" "$(pm_run "{\"$HL\":\"tools/handoff_lifecycle.py\"}")"
t "T214 handoff-remind.sh だけを移しても違反 1 件" "1 0" "$(pm_run "{\"$HR\":\"tools/handoff-remind.sh\"}")"
# T215 実台帳の model-selection-policy: 選ばない時に残った参照
rm -rf mr && mkdir -p mr/.claude
gen_real_sel mr/.claude/harness-selection.json "" model-selection-policy,model-selection-operator-defaults
mr_run() { printf '# CLAUDE.md\n\n%s\n' "$1" > mr/CLAUDE.md; v44 mr model-selection-policy; } # $1=CLAUDE.md の本文
t "T215 選ばないのに model-selection.json への参照が残れば違反 1 件（CR-41）" "1 0" "$(mr_run '.claude/model-selection.json に従う。')"
t "T215 参照が無ければ違反は出ない" "0 0" "$(mr_run 'なし')"
t "T215 operator の割り当て（model-selection.operator.json）への参照は、この要素の違反にしない" "0 0" "$(mr_run '.claude/model-selection.operator.json')"
gen_real_sel mr/.claude/harness-selection.json model-selection-policy model-selection-operator-defaults; printf '{}\n' > mr/.claude/model-selection.json
t "T215 選んだのに CLAUDE.md に参照が無ければ違反 1 件（見張り）" "1 0" "$(mr_run 'なし')"
# T216 外した要素の記録（CR-54）: 判定の文が decided_by の値で絞らない。default で外した要素の持ち込みは、今のまま違反
SKD="$(dirname "$REAL_MANIFEST")"
for f in rubric.md:2 SKILL.md:1 selection-flow.md:1; do t "T216 ${f%:*} の ${f#*:} 行に、外した要素の decided_by の値は問わないと書いてある（CR-54）" "${f#*:}" "$(grep -cF '`decided_by` の値は問わない' "$SKD/${f%:*}")"; done
t "T216 rubric.md と SKILL.md に、decided_by の値を条件に挙げる古い文が残っていない" "0 0" "$(grep -c 'decided_by: "' "$SKD/rubric.md") $(grep -cF '`decided_by` は `user` か `scale`' "$SKD/SKILL.md")"
gen_real_sel pm/.claude/harness-selection.json "" handoff-management,session-restore-hook; "$PY" - pm/.claude/harness-selection.json <<'PY'
import sys
s = open(sys.argv[1], encoding="utf-8").read(); open(sys.argv[1], "w", encoding="utf-8").write(s.replace('"user"', '"default"'))
PY
t "T216 非対話の既定（default）で外した要素の script を持ち込むと違反 1 件（見張り）" "1 0" "$(v44 pm session-restore-hook)"
# T217 台帳の check の欄の誤り
"$PY" - "$REAL_MANIFEST" "$FIX/m217" <<'PY'
import json, sys
ok = "Read(./.env)"; no = object()
bad = [("settings_deny", {"any_of": x}) for x in (no, ok, [], [ok, 5], [ok, ""])]
bad += [("same_dir", {"path": "CLAUDE.md", "with": "CLAUDE.md", k: x}) for k in ("path", "with") for x in (no, 5, "")]
bad = [{"type": ty, **{k: x for k, x in fields.items() if x is not no}} for ty, fields in bad]
for n, c in enumerate(bad):
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    next(e for e in d["elements"] if e["id"] == "permissions-deny-sensitive")["target_contract"]["when_selected"] = [c]
    json.dump(d, open(f"{sys.argv[2]}.{n}", "w", encoding="utf-8"), ensure_ascii=False)
PY
printf '{"permissions":{"deny":["Read(./.env)"]}}\n' > ds/.claude/settings.json
for n in {0..10}; do t "T217 check の欄の誤り（$("$PY" -c 'import json,sys; print(json.dumps(next(e for e in json.load(open(sys.argv[1], encoding="utf-8"))["elements"] if e["id"] == "permissions-deny-sensitive")["target_contract"]["when_selected"][0]))' "$FIX/m217.$n")）は「check の欄が不正」の違反 1 件" "1 0 yes" "$(PROVENANCE_MANIFEST="$FIX/m217.$n" v44 ds permissions-deny-sensitive) $(v44_has 'check の欄が不正')"; done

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
gh_setup gh18; git -C gh18 config core.hooksPath .githooks; mkdir -p gh18/docs gh18/.githooks; printf '#!/bin/sh\necho other\n' > gh18/docs/NAME_ZZ8; chmod +x gh18/docs/NAME_ZZ8
if gh_symlink "$PWD/gh18/docs/NAME_ZZ8" gh18/.githooks/pre-push; then
  t "T117 symlink の pre-push では、表示は git の置き場で、link の先の名前を写さずに FAIL" "1 yes yes no" "$(gh_run gh18) $(gh_has 'pre-push の hook が入口を呼んでいない') $(gh_has .githooks/pre-push) $(gh_has NAME_ZZ8)"
else echo "skip - T117 symlink を作れない端末では見ない（表示が realpath を使わないことはコードで確かめる）"; fi
OUT118="$FIX/ghout118-$$"; rm -rf "$OUT118"; mkdir -p "$OUT118"; printf '%s' "$ENTRY_TXT" > "$OUT118/entry.sh"
gh_setup gh19; gh_hook gh19/.git/hooks/pre-push "$ENTRY_TXT"
printf '{"schema":"harness-selection/v1","decided_by":"user","path_map":{"entry.sh":"../%s/entry.sh"},"selections":{"gh":{"selected":true,"decided_by":"user"}}}' "$(basename "$OUT118")" > gh19/.claude/harness-selection.json
t "T118 path_map の入口が対象の外なら「入口が対象の外」で FAIL し、外の dir の名前を含まない" "1 yes no" "$(gh_run gh19) $(gh_has 入口が対象の外) $(gh_has "$(basename "$OUT118")")"
gh_setup gh20; gh_hook gh20/.git/hooks/pre-push "$ENTRY_TXT"; rm -f gh20/entry.sh
if gh_symlink "$OUT118/entry.sh" gh20/entry.sh; then
  t "T118b symlink の入口は、先に触れずに「未確認」に出し（合格にしない）、外の dir の名前を含まない" "3 yes no" "$(gh_run gh20) $(gh_has '契約のパス: entry.sh が link なので') $(gh_has "$(basename "$OUT118")")"
else echo "skip - T118b symlink を作れない端末では見ない"; fi
gh_setup gh22; gh_hook gh22/.git/hooks/pre-push "$ENTRY_TXT"; mkdir -p gh22/tools; mv gh22/entry.sh gh22/tools/entry.sh
if gh_symlink "$PWD/gh22/tools/entry.sh" gh22/entry.sh; then
  t "T118c symlink の入口が対象の中を指す時も違反にしない（誤って「入口が対象の外」にしない。対象に link があるので、合格でなく「未確認」の 3 になる）" "3 no" "$(gh_run gh22) $(gh_has 入口が対象の外)"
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

# T108 hook-status と同じ判定（実物の台帳・local_targets.py・入口で 11 状態を比べる）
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
    for st in same crlf extra other none hp_runner hp_entry hp_none hp_comment hp_list hp_args_first; do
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
        hp_comment) gh_hook "$hookf" '#!/bin/sh\n# .claude/hooks/git-pre-push-local-targets.sh\necho nothing # local_targets.py githook pre-push\n';;
        hp_list) gh_hook "$hookf" '#!/bin/sh\npython .claude/hooks/local_targets.py list\n';;
        hp_args_first) gh_hook "$hookf" '#!/bin/sh\nset -- githook pre-push "$@"\npython .claude/hooks/local_targets.py "$@"\n';;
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
      case $st in same|crlf|hp_runner|hp_entry|hp_args_first) design=0;; *) design=1;; esac   # 設計の表: keep 2・chained 3 は満たす、他は違反
      [[ "$want" == "$got" && "$want" == "$design" ]] || { t108_mismatch=$((t108_mismatch+1)); echo "  T108 $st: 設計=$design hook_install_decision=$want provenance-check=$got"; }
    done
    t "T108 11 状態で設計の表・hook_install_decision・provenance-check の判定が一致" 0 "$t108_mismatch"
  fi
fi
t "T109 実台帳の local-targets に git_pre_push_hook 1 件と settings_hook 2 件（PreToolUse・SessionStart）が設計の値で" yes "$(python - "$REAL_DIR/provenance.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
ws = next(x for x in d["elements"] if x.get("id") == "local-targets")["target_contract"]["when_selected"]
want = [{"type": "git_pre_push_hook", "entry": ".claude/hooks/git-pre-push-local-targets.sh", "mark": "# local-targets pre-push v1",
         "chained_pattern": r"git-pre-push-local-targets\.sh|\A(?=[\s\S]*local_targets\.py)[\s\S]*githook\s+pre-push"},
        {"type": "settings_hook", "event": "PreToolUse", "pattern": "pre-git-local-targets-gate\\.sh"},
        {"type": "settings_hook", "event": "SessionStart", "pattern": "session-start-local-targets\\.sh"}]
got = [c for c in ws if c.get("type") in ("git_pre_push_hook", "settings_hook")]
key = lambda c: json.dumps(c, sort_keys=True)
print("yes" if sorted(map(key, got)) == sorted(map(key, want)) else "no")
PY
)"

# ---------- T200-T203: Windows の形のパス・コメントの中の入口名・local-propagation の登録・壊れた記録の --report（CR-105・CR-115・CR-206） ----------
gh_manifest "$GH_GIT"; gh_setup w20; git -C w20 config core.hooksPath .githooks
w20_ok() { gh_hook w20/.githooks/pre-push '#!/bin/sh\nexec .claude/hooks/entry.sh "$@"\n'; }
w20_sel() { env PROVENANCE_ROOT="$FIX/ghroot" PROVENANCE_MANIFEST=harness/gh.json PROVENANCE_RUBRIC=harness/gh-rubric.md bash "$CHECK" "$@" > "$FIX/gh.out" 2>&1; echo $?; }
w20_ok
if command -v cygpath > /dev/null 2>&1; then
  w_m=$(cygpath -m "$FIX/w20"); w_b=$(cygpath -w "$FIX/w20")
  t "T200a C:/ の形の --target は、違反の無い対象で 0 になる" 0 "$(gh_run "$w_m")"
  t "T200c C:\\ の形の --target も、違反の無い対象で 0 になる" 0 "$(gh_run "$w_b")"
  gh_hook w20/.githooks/pre-push '#!/bin/sh\necho nothing\n'
  t "T200b C:/ の形の --target は、違反のある対象で 1 と、その違反の文を出す" "1 yes" "$(gh_run "$w_m") $(gh_has 'pre-push の hook が入口を呼んでいない')"; w20_ok
  printf '{' > w20/bad.json
  t "T200d C:/ の形の --selection は、その選択記録を読む（違反の無い記録で 0、壊れた記録で 1 と位置）" "0 1 yes" "$(w20_sel --selection "$w_m/.claude/harness-selection.json") $(w20_sel --selection "$w_m/bad.json") $(gh_has 'selection JSON parse error')"
else echo "skip - T200a-T200d C:/ と C:\\ の形のパス（Windows だけ）"; fi
t "T200e 相対の --target は、cwd から読む（見張り）" 0 "$(gh_run w20)"
for v in 'C:foo' 'C:' 'ab:/x'; do t "T200f $v は相対のまま、cwd の下として扱う（見張り）" "1 yes" "$(gh_run "$v") $(gh_has "--target $FIX/$v がディレクトリでない")"; done
gh_hook w20/.githooks/pre-push '#!/bin/sh\necho "$#"; exec .claude/hooks/entry.sh "$@"\n'
t "T201a \"\$#\" の後ろで呼ぶ hook は、呼んでいるとみなす（見張り）" 0 "$(gh_run w20)"
gh_hook w20/.githooks/pre-push '#!/bin/sh\nexec .claude/hooks/entry.sh "$@"   # 名前の検査\n'
t "T201b 呼ぶ行の後ろにコメントがあっても、呼んでいるとみなす（見張り）" 0 "$(gh_run w20)"
gh_manifest "$(python - "$REAL_DIR/provenance.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
ws = next(x for x in d["elements"] if x.get("id") == "local-propagation")["target_contract"]["when_selected"]
print(",".join(json.dumps(c) for c in ws if c.get("type") == "settings_hook"))
PY
)"
w_stop='"Stop":[{"hooks":[{"type":"command","command":"bash .claude/hooks/stop-local-propagation-gate.sh"}]}]'
w_start='"SessionStart":[{"hooks":[{"type":"command","command":"bash .claude/hooks/session-start-local-propagation.sh"}]}]'
w20_reg() { gh_settings w20 "{\"hooks\":{$1}}"; echo "$(gh_run w20) $(gh_has 'settings.json の Stop に') $(gh_has 'settings.json の SessionStart に')"; }
t "T202a 実台帳の local-propagation は、2 本とも未登録なら、2 つの登録の違反を両方出す" "1 yes yes" "$(w20_reg '')"
t "T202b Stop だけ登録なら、SessionStart の違反だけを出す" "1 no yes" "$(w20_reg "$w_stop")"
t "T202b SessionStart だけ登録なら、Stop の違反だけを出す" "1 yes no" "$(w20_reg "$w_start")"
t "T202c 2 本とも登録なら、違反が無い（見張り）" "0 no no" "$(w20_reg "$w_stop,$w_start")"
printf '{' > w20/.claude/harness-selection.json; w20_sel --report --target w20 > /dev/null
t "T203 壊れた選択記録では、--report も parse error の位置を出す（見張り）" "yes yes no" "$(gh_has 'selection JSON parse error') $(gh_has 'line 1 column') $(gh_has Traceback)"
rm -rf w20

# ---------- T220-T224: 移植元の clone を中身で見つける・deny の理由の文・review-commands だけの移植（CR-75・CR-251） ----------
rm -rf cc && mkdir -p cc/.claude && git init -q cc && printf '# x\n' > cc/CLAUDE.md
printf '{"schema":"harness-provenance/v1","provenance_levels":{"author-preference":{"default_selection":"ask"}},"elements":[{"id":"a","provenance":"author-preference"}]}' > harness/cc.json
printf '{"schema":"harness-selection/v1","decided_by":"user","selections":{"a":{"selected":true,"decided_by":"user"}}}' > cc/.claude/harness-selection.json
cc_clone() { mkdir -p "cc/$1/.claude/skills/agent-harness-bootstrap" && printf '{}' > "cc/$1/.claude/skills/agent-harness-bootstrap/provenance.json"; }
cc() { PROVENANCE_SKILLS_DIR="$FIX/none" PROVENANCE_MANIFEST=harness/cc.json PROVENANCE_RUBRIC=harness/cc.md bash "$CHECK" --target cc > cc.out 2>&1; echo "$? $(grep -c '^C12 common: 移植元の clone' cc.out)"; }
: > harness/cc.md
t "T220 clone が無ければ合格" "0 0" "$(cc)"
cc_clone .job-automate
t "T220 別の名前の clone が .gitignore に無ければ違反（CR-75）" "1 1" "$(cc)"
t "T220 違反の文が、見つけた置き場の名前を出す" 1 "$(grep -c "^C12 common: 移植元の clone '.job-automate/' " cc.out)"
printf '.job-automate/\n' > cc/.gitignore; t "T220 .gitignore に書けば合格" "0 0" "$(cc)"
cc_clone tools; t "T220 clone が 2 つで片方だけ .gitignore にあれば、無い方だけが違反" "1 1" "$(cc)"
t "T220 無い方の名前を出す" 1 "$(grep -c "^C12 common: 移植元の clone 'tools/' " cc.out)"; rm -rf cc/tools
mkdir -p cc/.setup-automate; t "T220 .setup-automate/ は、中が空でも今までどおり違反" "1 1" "$(cc)"
cc_clone .setup-automate; t "T220 .setup-automate/ が clone の時も、違反は 1 件だけ" "1 1" "$(cc)"; rm -rf cc/.setup-automate
mkdir -p cc/lib/.claude/skills/other cc/deep; mv cc/.job-automate cc/deep/clone; t "T220 clone でないディレクトリと、直下でない clone は違反にしない" "0 0" "$(cc)"; rm -rf cc/lib cc/deep
cc_clone .job-automate; rm cc/.gitignore; mkdir cc/.gitignore; t "T220 .gitignore がディレクトリなら、行が無い時と同じ違反" "1 1" "$(cc)"; rmdir cc/.gitignore; rm -rf cc/.job-automate
cc_link() { MSYS=winsymlinks:nativestrict ln -s "$1" "$2" 2>/dev/null && [[ -L "$2" ]]; }
mkdir -p cc/.setup-automate cc/web cc/shared cc/kit; cc_clone .job-automate
if [[ "$(uname -s)" == Linux ]]; then ln -s ../shared cc/web/.claude; else (cd cc/web && cmd //c "mklink /J .claude ..\\shared") > /dev/null; fi
t "T223 調べられない隣のディレクトリがあっても、ほかの clone の違反は消えない" "1 2" "$(cc)"
t "T223 調べられない物は、何が分からないかを「未確認」に出す" 1 "$(grep -c 'web が移植元の clone かを調べられない' cc.out)"
printf '.setup-automate/\n.job-automate/\nweb/\n' > cc/.gitignore; cc > /dev/null
t "T223 .gitignore に書いてあるディレクトリは、clone かを調べない" 0 "$(grep -c 'clone かを調べられない' cc.out)"; rm -f cc/.gitignore
rm -rf cc/.setup-automate cc/.job-automate cc/web/.claude
if cc_link kit cc/.setup-automate; then t "T223 .setup-automate が同じ階の別名の link でも、今までどおり違反" "1 1" "$(cc)"
else echo "skip - T223 symlink を作れない端末（.setup-automate が別名の link の場合だけ）"; fi
rm -rf cc/.setup-automate cc/.job-automate cc/web cc/shared cc/kit

rm -rf de && mkdir -p de/.claude && printf '# x\n' > de/CLAUDE.md && gen_real_sel de/.claude/harness-selection.json permissions-deny-sensitive ""
de() { env -u PROVENANCE_ROOT -u PROVENANCE_KNOWHOW bash "$CHECK" --target de 2>&1 | grep '^C12 permissions-deny-sensitive ' | grep -cF -- "$1"; }
t "T221 settings.json が無い時は、無いと書く" 1 "$(de '（settings.json が無い）')"
printf '{' > de/.claude/settings.json; t "T221 settings.json が壊れている時は、読めないと書く" 1 "$(de '（JSON として読めない）')"
printf '{}' > de/.claude/settings.json; t "T221 deny が無いだけの時は、どちらも書かない（見張り）" "1 0 0" "$(de '次のどれも無い') $(de 'settings.json が無い）') $(de 'JSON として読めない')"

rm -rf rc && mkdir -p rc/.claude/skills && printf '# x\n' > rc/CLAUDE.md && printf '{}' > rc/.claude/settings.json
gen_real_sel rc/.claude/harness-selection.json review-commands skill-review-gate-hook
cp -R "$(dirname "$REAL_MANIFEST")/../review-skill" rc/.claude/skills/review-skill
t "T222 review-commands だけを選んで review-skill を丸ごと写しても、選ばない gate の要素の違反は出ない" 0 "$(runid skill-review-gate-hook --target rc)"
printf '{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"bash .claude/skills/review-skill/scripts/hook-skill-review-gate.sh"}]}]}}' > rc/.claude/settings.json
t "T222 選ばないのに gate の hook を登録していれば違反 1 件" 1 "$(runid skill-review-gate-hook --target rc)"
gen_real_sel rc/.claude/harness-selection.json "review-commands,skill-review-gate-hook" ""
t "T224 gate の要素を選び、review-skill がそろっていれば違反 0" 0 "$(runid skill-review-gate-hook --target rc)"
rm rc/.claude/skills/review-skill/scripts/hook-skill-review-gate.sh
t "T224 gate の要素を選んだのに、hook の script が無ければ違反 1 件" 1 "$(runid skill-review-gate-hook --target rc)"

# ---------- T225-T227: 改善のループの要素（CR-219。表は improvement-loop.md） ----------
LOOP=issue-lifecycle,issue-tracker,knowhow-ledger,claude-md-user-request-rule,close-verification-4-steps
lp_out() { env -u PROVENANCE_ROOT -u PROVENANCE_KNOWHOW bash "$CHECK" "$@" > lp.out 2>&1; }
lp_sel() { rm -f lp/.claude/harness-selection.json; gen_real_sel lp/.claude/harness-selection.json "$1" "$2"; }
lp_bad() { [[ -f lp/.claude/harness-selection.json ]] || { echo "選択記録を作れない"; return; }; lp_out --target lp; grep -q '検査が途中で止まった' lp.out && printf '途中停止 '; grep -cE "^C1[12] (claude-md-discovery-log|claude-md-response-rules|${LOOP//,/|}) |^C11 .*'(claude-md-discovery-log|${LOOP//,/|})'" lp.out; }
rm -rf lp && mkdir -p lp/.claude/rules && printf '# x\n' > lp/CLAUDE.md && printf '{}' > lp/.claude/settings.json
lp_sel claude-md-discovery-log ""
t "T225 気づきの記録を選んだのに、CLAUDE.md に discovery-log が無ければ違反 1 件" 1 "$(lp_bad)"
printf '# x\n別件に気づいたら .tmp/discovery-log.md に 1 行足す。\n' > lp/CLAUDE.md
t "T225 あれば違反は出ない" 0 "$(lp_bad)"
lp_sel "" claude-md-discovery-log
t "T225 選ばない対象に、自前の気づきの記録があっても違反は出ない" 0 "$(lp_bad)"
lp_sel claude-md-response-rules claude-md-discovery-log; printf '# x\n編集した file の完全パスを書く。\n' > lp/CLAUDE.md
t "T225 応答ルールだけを選んだ対象は、discovery-log の語が無くても違反は出ない" 0 "$(lp_bad)"
printf '# x\n' > lp/CLAUDE.md
t "T225 応答ルールを選んだのに、完全パスの語が無ければ違反 1 件" 1 "$(lp_bad)"
lp_sel knowhow-ledger ""; lp_out --selection lp/.claude/harness-selection.json
lp_warn() { grep -c "^WARN selection '$1': soft_depends_on '$2' " lp.out; }
t "T226 knowhow-ledger だけを選ぶと、足りない 2 つを WARN で知らせ、違反にはしない" "1 1 0" "$(lp_warn knowhow-ledger issue-lifecycle) $(lp_warn knowhow-ledger claude-md-user-request-rule) $(grep -c '^C11 ' lp.out)"
lp_sel issue-lifecycle ""; lp_out --selection lp/.claude/harness-selection.json
t "T226 issue-lifecycle だけを選ぶと、足りない 2 つを WARN で知らせ、違反にはしない" "1 1 0" "$(lp_warn issue-lifecycle close-verification-4-steps) $(lp_warn issue-lifecycle claude-md-discovery-log) $(grep -c '^C11 ' lp.out)"
LP_BP=.claude/skills/_shared/best-practices/general; mkdir -p lp/issues/open "lp/$LP_BP" lp/.claude/skills/issue-lifecycle-tracking; printf "x\n" > lp/.claude/skills/issue-lifecycle-tracking/SKILL.md
for f in task-management incident-learning ai-agent-operation; do printf '{}' > "lp/$LP_BP/$f.json"; done
printf -- '---\npaths:\n  - "issues/**"\n---\nissues/open に置く。\n' > lp/.claude/rules/issue-workflow.md
printf 'negative test をする。\n' > lp/.claude/rules/test-verify.md
printf '{}' > lp/.claude/knowhow.json; printf '{}' > lp/.claude/issue-tracker.json
printf '# x\n別件は .tmp/discovery-log.md に足す。決まりは .claude/knowhow.json に入れ、要望の反映先を書く。\n' > lp/CLAUDE.md
lp_sel "$LOOP,claude-md-discovery-log" ""
t "T227 6 つを組で入れた対象は、6 つに関わる違反が 0 で、6 つどうしの WARN も出ない" "0 0" "$(lp_bad) $(grep -cE "^WARN selection '[^']*': soft_depends_on '(claude-md-discovery-log|${LOOP//,/|})' " lp.out)"
lp_sel "$LOOP" claude-md-discovery-log
t "T227 気づきの記録だけを対象が自分で持つ時も、6 つに関わる違反は 0" 0 "$(lp_bad)"

# ---------- T228: 第一原則の要素（CR-185。対象に貼る文面の正本は template.md の同じ id の節） ----------
OFP=orchestrator-first-principle
rm -rf op && mkdir -p op/.claude && printf '{}' > op/.claude/settings.json
"$PY" - "$SKD/template.md" op/sec.md "$OFP" <<'PY'
import re, sys
s = open(sys.argv[1], encoding="utf-8").read()
m = re.search(r"^<!-- id: " + re.escape(sys.argv[3]) + r" -->\n(## [^\n]*\n.*?)(?=^(?:## |<!-- id: |````))", s, re.S | re.M)
open(sys.argv[2], "w", encoding="utf-8", newline="\n").write(m.group(1) if m else "")
PY
op_md() { printf '# CLAUDE.md\n\n' > op/CLAUDE.md; if [[ "$1" == sec ]]; then cat op/sec.md >> op/CLAUDE.md; fi; } # $1=sec なら貼る文面を足す
op_sel() { rm -f op/.claude/harness-selection.json; gen_real_sel op/.claude/harness-selection.json "$1" "$2" 2> /dev/null; grep -q "\"$OFP\"" op/.claude/harness-selection.json 2> /dev/null; }
op_run() { [[ "$1" != sec || -s op/sec.md ]] || { echo "貼る文面が無い"; return; }; op_md "$1"; op_sel "$2" "$3" || { echo "要素が台帳に無い"; return; }; v44 op "$OFP"; } # $1=sec|none $2=選ぶ id $3=外す id
t "T228 第一原則を選んだのに、CLAUDE.md に節が無ければ違反 1 件（CR-185）" "1 0" "$(op_run none "$OFP" "")"
t "T228 template.md の文面を貼れば、選んだ要素の契約を満たす" "0 0" "$(op_run sec "$OFP" "")"
t "T228 選ばないのに節が残れば違反 1 件" "1 0" "$(op_run sec "" "$OFP")"
t "T228 選ばず節も無ければ違反は出ない" "0 0" "$(op_run none "" "$OFP")"
t "T228 黙って入らず（著者の好みで、既定の上書きが無い）、移植もできる" "author-preference None True" "$("$PY" - "$REAL_MANIFEST" "$OFP" <<'PY'
import json, sys
e = next((x for x in json.load(open(sys.argv[1], encoding="utf-8"))["elements"] if x["id"] == sys.argv[2]), {})
print(e.get("provenance"), e.get("default_selection_override"), e.get("portable", True))
PY
)"
op_others() { # $1=sec|none。この要素のほかの行。検査が動かなかった時は、その文を返して終了コード 1
  rm -f "$FIX/v44.out"; local r; r="$(op_run "$1" "$OFP" "")"; [[ "$r" =~ ^[0-9]+\ [0-9]+$ ]] || { echo "$r"; return 1; }
  grep -E '^(C12|未確認) ' "$FIX/v44.out" | grep -vE "^(C12|未確認) $OFP " | sort; }
op_more() { # 節を足して増える行の数。同じ一時 file を使うので、順に 1 つずつ流す
  local a b; a="$(op_others none)" || { echo "$a"; return; }; b="$(op_others sec)" || { echo "$b"; return; }
  [[ -n "$a" ]] || { echo "比べる行が無い"; return; }
  comm -13 <(printf '%s\n' "$a") <(printf '%s\n' "$b") | grep -c .; }
t "T228 貼る文面の語は、選ばないほかの要素の混入と読まれない（節を足して増える行が無い）" 0 "$(op_more)"
t "T228 貼る文面は、この repo だけの file と番号を指さない" "有 0" "$([[ -s op/sec.md ]] && printf '有 ' || printf '節が無い '; grep -cE 'KH-|CR-|parallel-work|request-intake|model-selection' op/sec.md)"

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
# ---------- CR-216: CLAUDE.md の取り込みの読み方（設計 plan.md 3 節の表） ----------
# 答えは「選んだ側の違反 選ばない側の違反」。0 1 = 確かに読まれる、1 1 = 読まれうる、1 0 = 読まれない
python - harness/im.json <<'PY'
import json, sys
g = lambda t, w: [{"type": t, "path": "CLAUDE.md", "pattern": w}]
json.dump({"schema": "harness-provenance/v1", "provenance_levels": {"author-preference": {"default_selection": "ask"}},
           "elements": [{"id": "want", "provenance": "author-preference", "target_contract": {"when_selected": g("grep", "WANTW")}},
                        {"id": "ban", "provenance": "author-preference", "target_contract": {"when_unselected": g("grep_absent", "BANW")}}]},
          open(sys.argv[1], "w", encoding="utf-8"))
PY
mkdir -p im/.claude im/docs/sub im_root/.claude/skills; git init -q im; printf '| # | 項目 | 要素 id | Y/N |\n|---|------|--------|-----|\n' > harness/im-rubric.md
im_map() { printf '{"schema":"harness-selection/v1","decided_by":"user","path_map":%s,"selections":{"want":{"selected":true,"decided_by":"user"},"ban":{"selected":false,"decided_by":"user"}}}' "$1" > im/.claude/harness-selection.json; }
im_map '{}'
im_run() { PROVENANCE_ROOT="$FIX/im_root" PROVENANCE_MANIFEST="harness/${IM_M:-im}.json" PROVENANCE_RUBRIC=harness/im-rubric.md ${IM_T:+timeout $IM_T} bash "$CHECK" --target "${IM_D:-im}" ${IM_S:+--selection "$IM_S"} ${IM_R:+"$IM_R"} > "$FIX/im.out" 2>&1; echo "$?" > "$FIX/im.rc"; echo "$(grep -c '^C12 want ' "$FIX/im.out") $(grep -c '^C12 ban ' "$FIX/im.out")"; }
im() { printf '%s\n' "$1" > im/CLAUDE.md; im_run; }
im_has() { grep -qF -- "$1" "$FIX/im.out" && echo yes || echo no; }
W='WANTW BANW\n'; printf '%b' "$W" > im/docs/x.md; printf '%b' "$W" > 'im/docs/a b.md'; printf '%b' "$W" > im/docs/規約.md
for f in docs/x.txt docs/a-b.md docs/x.mdc docs/snake_case.md docs/__init__.md 規約.md 'docs/c#.md'; do printf '%b' "$W" > "im/$f"; done

# T181 確かに読まれる形
while IFS='|' read -r name body; do
  t "T181 $name の @ は、選んだ側の根拠にもなる" "0 1" "$(im "$(printf '%b' "$body")")"
done <<'EOF'
@ だけの行|# t\n\n@docs/x.md
文と見出しの続きの行|## 一覧\n`a.md` は常時 <a.md>\n\n下は `b` で読む\n@docs/x.md\n文
3 字の字下げ|# t\n\n   @docs/x.md
空白を \ で書いたパス|# t\n\n@docs/a\\ b.md
txt の file|# t\n\n@docs/x.txt
日本語の名前|# t\n\n@./docs/規約.md
下線でつないだ名前|# t\n\n@docs/snake_case.md
1 行の comment の後|<!-- KH-1 -->\n\n@docs/x.md
コードと見出しの後|# h `x`\n\n文 <!-- KH-1 --> `<y>` 文\n\n@docs/x.md
後ろに空白とタブがある行|# t\n\n@docs/x.md\x20\t
途中の --- の後|# t\n\n---\n\n@docs/x.md
- のある名前|# t\n\n@docs/a-b.md
EOF
if [[ "$(uname -s)" == Linux ]]; then t "T181 対象の中を指す絶対パスの @ は、選んだ側の根拠にもなる" "0 1" "$(im "@$FIX/im/docs/x.md")"
else echo "skip - T181 絶対パス（Linux だけ。Windows の C: は綴りの条件に入らない）"; fi
# T182 読まれうる形（選んだ側の根拠にはしない）
while IFS='|' read -r name body; do
  t "T182 $name の @ は、選ばない側だけが見る" "1 1" "$(im "$(printf '%b' "$body")")"
done <<'EOF'
文の途中|# t\n\n規約は @docs/x.md を見る
箇条書き|# t\n\n- git @docs/x.md
すぐ後ろに句点がある|# t\n\n規約は @docs/x.md。
見出しの印がある名前|# t\n\n@docs/x.md#sec
囲みの中|```\n@docs/x.md\n```
閉じた囲みの後|```\nx\n```\n\n@docs/x.md
文の途中の囲みの印の後|# t\n\n文 ``` 文\n\n@docs/x.md
塊の HTML（pre）の後|<pre>x</pre>\n\n@docs/x.md
全角空白だけの行をまたぐコードの中|文 `開く\n　\n@docs/x.md\n　\n閉じる` 文
同じ行で閉じない comment の後|文 <!-- 開く\n\n@docs/x.md
中に印のある comment の行の段落|<!-- a ` b -->\n@docs/x.md\n文 `
閉じない囲みの後|~~~\nx\n\n@docs/x.md
1 行で閉じるコードの後の囲みの中|```x```\n\n```\n\n@docs/x.md\n\ny\n```
強調の印になる下線のある名前|# t\n\n@docs/__init__.md
英数字で始まらない名前|# t\n\n@規約.md
# を含む名前|# t\n\n@docs/c#.md
.md と .txt のほかの拡張子|# t\n\n@docs/x.mdc
コードの中|# t\n\n`@docs/x.md` は読まない
行をまたぐコードの中|# t\n\n開く ` は\n@docs/x.md\n閉じる `
逆斜線の付いたコードの印の後|# t\n\nx \\` y ` z\n@docs/x.md\nw ` v
逆斜線の付いた印を除くと、どの行でも印が対になる段落|# t\n\nx \\` y ` z\n@docs/x.md\nw ` v \\`
行をまたぐリンクの題の中|# t\n\n[x]: y "題\n@docs/x.md\n"
HTML の後|# t\n\n<br>\n@docs/x.md
空行をまたぐ comment の中|<!-- 開く\n\n@docs/x.md\n\n-->
空行をまたぐ pre の中|<pre>\n\n@docs/x.md\n\n</pre>
先頭の frontmatter の中|---\nname: x\n\n@docs/x.md\n\n---
4 字の字下げ|# t\n\n    @docs/x.md
タブの字下げ|# t\n\n\t@docs/x.md
段落の 2 行目にコードの印がある|# t\n\n文\n開く ` は\n@docs/x.md\n閉じる `
段落の後の行にコードの印がある|# t\n\n@docs/x.md\n文 `
段落の後の行に < がある|# t\n\n@docs/x.md\na < b
塊の HTML（script）の後|<script>x</script>\n\n@docs/x.md
塊の HTML（style）の後|<style>x</style>\n\n@docs/x.md
塊の HTML（textarea）の後|<textarea>x</textarea>\n\n@docs/x.md
大文字の PRE の後|<PRE>x</PRE>\n\n@docs/x.md
<? の後|<?x?>\n\n@docs/x.md
<! の後|<!X>\n\n@docs/x.md
中に ` のある comment の後|<!-- a ` b -->\n\n@docs/x.md
中に [ のある comment の後|<!-- a [ b -->\n\n@docs/x.md
中に逆斜線のある comment の後|<!-- a \\ b -->\n\n@docs/x.md
中に < のある comment の後|<!-- a < b -->\n\n@docs/x.md
~~~ の囲みの中|~~~\n@docs/x.md\n~~~
英数字のすぐ後ろ|# t\n\nx@docs/x.md
余分な拡張子を足した、無い名前|# t\n\n@docs/x.md.md
文の途中の、空白を \ で書いたパス|# t\n\n文 @docs/a\\ b.md 文
EOF
if [[ "$(uname -s)" == Linux ]]; then printf '%b' "$W" > 'im/docs\x.md'
  t "T182 名前に \\ のある file が在っても、選んだ側の根拠にしない" "1 1" "$(im '@docs\x.md')"; rm -f 'im/docs\x.md'
else echo "skip - T182 名前の \\（Linux だけ）"; fi
t "T182 \\ で区切ったパスの @ は、選んだ側の根拠にしない" 1 "$(im '@docs\x.md' | cut -d' ' -f1)"
printf 'x\n' > 'im/docs/c#.md'; printf '%b' "$W" > im/docs/c
t "T182 後ろの字を外した名前は、長い名前の file があっても見る" "1 1" "$(im '@docs/c#.md')"; rm -f im/docs/c; printf '%b' "$W" > 'im/docs/c#.md'
# T183 読まれない形
while IFS='|' read -r name body; do
  t "T183 $name は、どちらの側も見ない（「未確認」にもしない）" "1 0 no" "$(im "$(printf '%b' "$body")") $(im_has 未確認)"
done <<'EOF'
無い file を指す @|# t\n\n@docs/none.md
ディレクトリを指す @|# t\n\n@docs
\ の無い空白で切れたパス|# t\n\n@docs/a b.md
引用符で囲んだパス|# t\n\n@"docs/x.md"
EOF

# T184 段と、書いた file からの相対
im_chain() { local i; for i in 1 2 3 4 5; do printf '@h%s.md\n' "$((i+1))" > "im/docs/sub/h$i.md"; done; printf '%b' "$W" > "im/docs/sub/h$1.md"; }
im_chain 2; far() { im_has "未確認 want [selected] /WANTW/ は、2 段目より先の取り込み（$1）にだけある"; }
t "T184 2 段目を、取り込みを書いた file からの相対で読む。選んだ側は「未確認」に出す" "0 1 yes" "$(im '@docs/sub/h1.md') $(far docs/sub/h2.md)"
im_chain 4; t "T184 4 段目は読む。選んだ側は「未確認」に出す" "0 1 yes" "$(im '@docs/sub/h1.md') $(far docs/sub/h4.md)"
im_chain 5; t "T184 5 段目は読まない" "1 0" "$(im '@docs/sub/h1.md')"
im_chain 5; t "T184 1 段目でも 4 段目でも届く file の先の語は、読む順を決められないので「未確認」に出す" "0 1 yes" "$(im "$(printf '@docs/sub/h1.md\n@docs/sub/h4.md')") $(far docs/sub/h5.md)"
im_chain 4; t "T184 1 段目でも 4 段目でも届く file 自身の語は、選んだ側の根拠になる" "0 1 no" "$(im "$(printf '@docs/sub/h1.md\n@docs/sub/h4.md')") $(im_has 未確認)"
printf '@../docs/sub/h1.md\n' > im/.claude/CLAUDE.md; im_chain 5; printf '@../../CLAUDE.md\n' > im/docs/sub/h3.md
t "T184 ほかの起点から 4 段目で CLAUDE.md に着いても、CLAUDE.md から直に取り込んだ file は根拠になる" "0 1 no" "$(im '@docs/x.md') $(im_has 未確認)"; rm -f im/.claude/CLAUDE.md
printf '文の途中の @../x.md\n' > im/docs/sub/h1.md; t "T184 取り込み先の中の、文の途中の @ の先は、選ばない側だけが見る" "1 1" "$(im '@docs/sub/h1.md')"
printf '@h2.md\n@../../CLAUDE.md\n' > im/docs/sub/h1.md; printf '@h1.md\n' > im/docs/sub/h2.md
t "T184 循環していても終わる" "1 0" "$(im '@docs/sub/h1.md')"
printf '@h2.md\n' > im/docs/sub/h1.md; printf '%b' "$W" > im/docs/sub/h2.md
t "T184 文の途中の @ の先の @ は、選ばない側だけが見る" "1 1" "$(im 'x @docs/sub/h1.md')"

# T185 対象の外
printf '%b' "$W" > outside.md
while IFS='|' read -r name ref; do
  got=$(im "# t

$ref")
  t "T185 $name は中を読まず、確かめられないと「未確認」に出す" "1 0 yes no" "$got $(im_has '未確認 CLAUDE.md の取り込み: CLAUDE.md に、中を確かめられない物が 1 件') $(im_has outside.md)"
done <<EOF
上の階層|@../outside.md
絶対パス|@$(cd "$FIX" && { pwd -W 2>/dev/null || pwd; })/outside.md
~ のパス|文の途中の @~/outside.md も
ほかの機械のパス|@//host.invalid/share/outside.md
EOF
mkdir -p im-side out.d; printf '%b' "$W" > out.d/r.md; printf '%b' "$W" > im-side/x.md
t "T185 対象と名前の始めが同じ、隣のディレクトリも対象の外" "1 0 yes" "$(im '@../im-side/x.md') $(im_has '中を確かめられない物が 1 件')"
im '@../im-side/none.md' > /dev/null; t "T185 隣のディレクトリの物は、在るかどうかも調べずに「未確認」に出す" yes "$(im_has '中を確かめられない物が 1 件')"
im "$(printf '@../a.md\n@~/b.md @docs/x.md\n@../a.md')" > /dev/null
t "T185 同じ file の中の物は 1 行にまとめ、違う先の数を書く" "yes 1" "$(im_has 'CLAUDE.md に、中を確かめられない物が 2 件') $(grep -c '^未確認 CLAUDE' "$FIX/im.out")"
im_abs="$(python -c "import os, sys; print(os.path.abspath(sys.argv[1]).replace(os.sep, '/'))" "$PWD/im")"      # 検査が受け取る対象と同じ綴り（Windows の一時ディレクトリは 8.3 の短い名前になりうる）
printf '何も無い\n' > im/docs/z.md; printf 'BANW\n' > i                # 後ろの字を外した名前（../i と、絶対パスの途中）が、対象の隣の file に当たる形
t "T185 相対の @ が対象の中を指す時、後ろの字を外して外へ出た名前は読まない" "1 0 no" "$(im '文の途中の @../im/docs/z.md も') $(im_has 未確認)"
t "T185 絶対パスの @ が対象の中を指す時、後ろの字を外して外へ出た名前は読まない" "1 0 no" "$(im "文の途中の @$im_abs/docs/z.md も") $(im_has 未確認)"
printf 'BANW\n' > im/docs/z.md; for r in '../im/docs/z.md' "$im_abs/docs/z.md"; do
  t "T185 外へ出た名前を飛ばしても、対象の中の名前は見る（見張り。${r%%/*}/…）" "1 1 no yes" "$(im "文の途中の @$r。") $(im_has 未確認) $(im_has '混入）（docs/z.md')"; done
t "T185 行の番号を付けた @ でも、元の file を見る（見張り）" "1 1" "$(im '文の途中の @docs/z.md:12 も')"
t "T185 # で切ると対象の外の file を指す @ は、全体が対象の中を指す形でも「未確認」に出し、外の file を読まない" "1 0 yes" "$(printf 'BANW\n' > a.md; im '文の途中の @../a.md#/../im/docs/z.md も' > /dev/null; printf 'x\n' > im/docs/z.md; im_run) $(im_has '中を確かめられない物が 1 件')"
t "T185 # で切っても対象の中を指す @ は「未確認」にしない（見張り）" "1 0 no" "$(im '文の途中の @../im/docs/z.md#sec-1 も') $(im_has 未確認)"; rm -f a.md i
if [[ "$(uname -s)" != Linux ]]; then printf 'BANW\n' > im/docs/z.md; mkdir -p im_far; printf 'BANW\n' > im_far/a.md; (cd im/docs && cmd //c "mklink /J lnk ..\\..\\im_far") > /dev/null; printf 'docs/lnk\n' >> im/.git/info/exclude
  t "T185 途中の段の末尾に点があっても、link の先を見ず「未確認」に出す（Windows だけ）" "1 0 yes" "$(im '文の途中の @../im./docs/lnk/a.md も') $(im_has '中を確かめられない物が 1 件')"; rm -f im/docs/lnk; rm -rf im_far
  t "T196 ディレクトリの別の書き方の @ は「未確認」に出す（Windows だけ）" "1 0 yes" "$(im '文の途中の @docs::$INDEX_ALLOCATION/z.md も') $(im_has '中を確かめられない物が 1 件')"
else echo "skip - T185 段の末尾の点・T196 ディレクトリの別の書き方（Windows だけ）"; fi
t "T185 git の URL の形は、元の名前が無いので「未確認」にしない（見張り）" "1 0 no" "$(im '複製元は git@github.com:org/repo.git です') $(im_has 未確認)"
t "T185 # で切ると対象のルート自身になる @ は「未確認」にしない（見張り）" "1 0 no" "$(im '文の途中の @./#sec も') $(im_has 未確認)"
if [[ "$(uname -s)" == Linux ]]; then printf 'x\n' > im/docs/z.md; mkdir im_d; ln -s "$PWD/im" im_d/lk; printf '文の途中の @./docs/z.md も\n' > im/CLAUDE.md
  t "T185 対象のルート自身が link でも、./ で始まる @ を「未確認」にしない" no "$(IM_D=im_d/lk im_run > /dev/null; im_has '中を確かめられない物')"; rm -rf im_d
else echo "skip - T185 対象のルートが link（Linux だけ）"; fi; rm -f im/docs/z.md
im '@docs/x.md' > /dev/null; t "T185 対象の外が無ければ「未確認」を出さない" no "$(im_has 未確認)"
printf '# t\nWANTW @~/a.md\n' > im/CLAUDE.md; im_run > /dev/null; t "T185 「未確認」だけなら終了コードは 3 で、最後の行に件数と、見るまで合格としないことを出す" "3 未確認 1 件: 上の「未確認」の行を人か審査役が見るまで、合格としない" "$(cat "$FIX/im.rc") $(tail -1 "$FIX/im.out")"
last() { cat "$FIX/im.rc"; tail -1 "$FIX/im.out" | cut -d: -f1; }
im 'BANW WANTW @~/a.md' > /dev/null; t "T185 違反がある時も、最後の行に「未確認」の件数を出す（終了コードは 1）" "1 未確認 1 件" "$(last | tr '\n' ' ' | sed 's/ $//')"
IM_R=--report im 'BANW WANTW @~/a.md' > /dev/null; t "T185 --report でも、最後の行に「未確認」の件数を出す（終了コードは 0）" "0 未確認 1 件" "$(last | tr '\n' ' ' | sed 's/ $//')"
im 'WANTW @~/a.md' > /dev/null
t "T185 「未確認」がある時は、合格の行（PASS）を出さない" "no yes" "$(im_has 'PASS: ') $(im_has '違反 0 件（未確認あり）')"
im "$(printf '# t\nWANTW')" > /dev/null; t "T185 「未確認」が無ければ、最後の行は PASS のまま" yes "$(tail -1 "$FIX/im.out" | grep -q '^PASS: ' && echo yes || echo no)"
# link: 先には触れず「未確認」に出す。同じディレクトリの中の別名だけを解く
lk() { t "T185 $1 は、中を読まず「未確認」に出す" "1 0 yes" "$2 $(im_has '取り込み: CLAUDE.md に、中を確かめられない物が 1 件')"; }
if [[ "$(uname -s)" == Linux ]]; then
  ln -s "$FIX/outside.md" im/docs/link.md; lk "対象の外を指す link" "$(im '@docs/link.md')"
  ln -sfn sub/../x.md im/docs/link.md; lk "対象の中の、置き場の変わる link" "$(im '@docs/link.md')"
  ln -sfn x.md im/docs/link.md; t "T185 同じディレクトリの中の別名の link は解く" "0 1 no" "$(im '@docs/link.md') $(im_has 未確認)"
  ln -sfn ./x.md im/docs/link.md; t "T185 ./ の付いた、同じディレクトリの中の別名の link も解く" "0 1 no" "$(im '@docs/link.md') $(im_has 未確認)"; ln -sfn x.md im/docs/link.md
  ln -s link.md im/docs/link2.md; t "T185 同じディレクトリの中の別名が続いても解く" "0 1 no" "$(im '@docs/link2.md') $(im_has 未確認)"
  ln -sfn "$FIX/outside.md" im/docs/link.md; lk "同じディレクトリの中の別名の先が、対象の外への link" "$(im '@docs/link2.md')"
  rm -f im/docs/link.md; prev=x.md; for i in $(seq 10); do ln -s "$prev" "im/docs/n$i.md"; prev=n$i.md; done
  t "T185 別名が 10 個続いても解く" "0 1 no" "$(im '@docs/n10.md') $(im_has 未確認)"
  ln -s n10.md im/docs/n11.md; lk "11 個続く別名" "$(im '@docs/n11.md')"; rm -f im/docs/n[0-9]*.md
  ln -sfn link2.md im/docs/link.md; lk "自分へ戻る link" "$(im '@docs/link2.md')"; rm -f im/docs/link2.md
  rm -f im/CLAUDE.md; ln -s ../outside.md im/CLAUDE.md; lk "対象の外への link の CLAUDE.md" "$(im_run)"; rm -f im/CLAUDE.md
  printf '@docs/x.md\n' > im/AGENTS.md; ln -s AGENTS.md im/CLAUDE.md
  t "T185 AGENTS.md への link の CLAUDE.md（公式の例）は、ふつうに読む" "0 1 no" "$(im_run) $(im_has 未確認)"; rm -f im/CLAUDE.md im/AGENTS.md
  # 取り込みの途中のディレクトリが link（実体からの相対と、link のある所からの相対のどちらでも）
  mkdir -p im/shared/deep; ln -s shared/deep im/l1; printf '%b' "$W" > im/shared/deep/r.md; lk "link のディレクトリを通る @" "$(im '@l1/r.md')"
  printf '%b' "$W" > im/y.md; printf '%b' "$W" > im/shared/y.md
  lk "link のディレクトリを .. で戻る @" "$(im '@l1/../y.md')"; rm -f im/y.md; lk "link のディレクトリを .. で戻る、実体の側にだけある @" "$(im '@l1/../y.md')"
  lk "文の途中の、link のディレクトリを通る @" "$(im 'x @l1/r.md を見る')"
  # .claude/rules
  mkdir -p im/.claude/rules; for ref in ../../shared/deep ../../../out.d; do ln -sfn "$ref" im/.claude/rules/in
    t "T186 .claude/rules の下のディレクトリの link（$ref）は、中を見ず「未確認」に出す" "1 0 yes" "$(im '# t') $(im_has '.claude/rules/in に、中を確かめられない物が 1 件')"; done
  rm -f im/.claude/rules/in; ln -s ../../docs/x.md im/.claude/rules/r.md
  t "T186 .claude/rules の下の file の link も同じ" "1 0 yes" "$(im '# t') $(im_has '.claude/rules/r.md に、中を確かめられない物が 1 件')"; rm -rf im/.claude/rules
  ln -s ../shared im/.claude/rules; t "T186 .claude/rules そのものが link の時も同じ" "1 0 yes" "$(im '# t') $(im_has '.claude/rules に、中を確かめられない物が 1 件')"; rm -f im/.claude/rules
  rm -rf im/l1 im/y.md im/shared
  mv im/.claude im/cfg; ln -s cfg im/.claude; printf '%b' "$W" > im/cfg/CLAUDE.md
  t "T185 .claude そのものが link の時は、中の CLAUDE.md・rules・settings を見ず「未確認」に出す" "1 0 yes yes yes" "$(IM_S=im/cfg/harness-selection.json im '# t') $(im_has '.claude/CLAUDE.md に、中を') $(im_has '.claude/rules に、中を') $(im_has '.claude/settings.json に、中を')"
  rm -f im/.claude im/cfg/CLAUDE.md; mv im/cfg im/.claude
  mkdir -p im/.claude/rules/d; printf '%b' "$W" > im/.claude/rules/d/r.txt; ln -s d/r.txt im/.claude/rules/a.md; ln -s d im/.claude/rules/e; im '# t' > /dev/null
  t "T186 .claude/rules の下の、file の link と、同じディレクトリの中のディレクトリへの別名は「未確認」に出す" "yes yes" "$(im_has '.claude/rules/a.md に、中を') $(im_has '.claude/rules/e に、中を')"
  rm -rf im/.claude/rules/*; printf '%b' "$W" > im/.claude/rules/b.txt; ln -s b.txt im/.claude/rules/a.md; im '# t' > /dev/null
  t "T186 .claude/rules の下の、同じディレクトリの中の file への別名は中を見る" "yes no" "$(im_has '.claude/rules/a.md') $(im_has '.claude/rules/a.md に、中を')"; rm -rf im/.claude/rules
  printf '{"claudeMdExcludes":["x"]}' > im/.claude/s.json; ln -s s.json im/.claude/settings.json; im '# t' > /dev/null
  t "T192 settings.json が、同じディレクトリの中の別名の時は中を見る" yes "$(im_has 'claudeMdExcludes がある')"; rm -f im/.claude/settings.json im/.claude/s.json
  ln -s im im_l; printf '@docs/x.md\n' > im/CLAUDE.md; t "T185 対象のルートそのものが link でも、中はふつうに読む" "0 1 no" "$(IM_D=im_l im_run) $(im_has 未確認)"; rm -f im_l
  ln -s . im_p; t "T185 対象のルートより上に link があっても、中はふつうに読む" "0 1 no" "$(IM_D=im_p/im im_run) $(im_has 未確認)"; rm -f im_p
else
  # Windows では、管理者の権限が要らない junction で同じことを見る
  mkdir -p im/shared/deep im/.claude/rules; printf '%b' "$W" > im/shared/deep/r.md; (cd im && cmd //c "mklink /J l1 shared\\deep" && cd .claude/rules && cmd //c "mklink /J in ..\\..\\shared\\deep") > /dev/null
  lk "junction のディレクトリを通る @" "$(im '@l1/r.md' | cut -c1-3)"
  t "T186 .claude/rules の下の junction は、中を見ず「未確認」に出す" "1 0 yes" "$(im '# t') $(im_has '.claude/rules/in に、中を確かめられない物が 1 件')"
  rm -f im/l1 im/.claude/rules/in; mkdir -p im/pk/.claude/rules; (cd im/pk/.claude/rules && cmd //c "mklink /J in ..\\..\\..\\shared\\deep") > /dev/null; im '# t' > /dev/null
  t "T192 下の階の .claude/rules の下の junction は、git が中の file の名前を挙げるので、名前と、途中の link の両方で数える" yes "$(im_has '別の git の repo が 1 件、link が 1 件ある')"
  rm -f im/pk/.claude/rules/in; rm -rf im/pk im/shared im/.claude/rules
  echo "skip - T184・T185・T186 symlink（Linux だけ）"
fi
rm -f im/docs/link.md
printf '%b' "$W" > im/docs/no.md; chmod 000 im/docs/no.md
if [[ ! -r im/docs/no.md ]]; then t "T185 権限が無くて読めない file は「未確認」に出し、落ちない" "1 0 yes" "$(im '@docs/no.md') $(im_has '中を確かめられない物が 1 件')"
else echo "skip - T185 読めない file（権限を外せない環境）"; fi
rm -f im/docs/no.md
mkdir -p im/shut im/.claude/rules/shut; printf '%b' "$W" > im/shut/x.md; printf '%b' "$W" > im/.claude/rules/shut/r.md; chmod 000 im/shut im/.claude/rules/shut
if [[ ! -r im/shut ]]; then lk "入れないディレクトリの中を指す @" "$(im '@shut/x.md')"
  im '# t' > /dev/null; t "T186 .claude/rules の下の入れないディレクトリは「未確認」に出す" yes "$(im_has '.claude/rules/shut に、中を確かめられない物が 1 件')"
  t "T192 git が入れないディレクトリがある時は、下の階が分からないと「未確認」に出す" yes "$(im_has 'git に聞けない')"
else echo "skip - T185・T186・T192 入れないディレクトリ（権限を外せない環境）"; fi
chmod 755 im/shut im/.claude/rules/shut; rm -rf im/shut im/.claude/rules

# T186 もう 1 つの置き場 .claude/CLAUDE.md
printf 'BANW WANTW\n' > im/.claude/CLAUDE.md
t "T186 .claude/CLAUDE.md の語は、選ばない側だけが見る" "1 1" "$(im '# t')"
rm -f im/CLAUDE.md; t "T186 ルートの CLAUDE.md が無くても、選ばない側は .claude/CLAUDE.md を見る" "1 1" "$(im_run)"
printf '@../docs/x.md\n' > im/.claude/CLAUDE.md; t "T186 .claude/CLAUDE.md の @ は、その場所からの相対で読む" "1 1" "$(im '# t')"
printf '%b' "$W" > im/.claude/CLAUDE.md; t "T186 ルートから取り込んだ .claude/CLAUDE.md は、選んだ側の根拠にもなる（下の階とは数えない）" "0 1 no" "$(im '@.claude/CLAUDE.md') $(im_has 未確認)"
rm -f im/.claude/CLAUDE.md
printf 'x @docs/x.md\n' > im/CLAUDE.local.md; t "T186 CLAUDE.local.md とその @ の先は、選ばない側だけが見る" "1 1" "$(im '# t')"; rm -f im/CLAUDE.local.md
mkdir -p im/.claude/rules/s; printf '@../../../docs/x.md\n' > im/.claude/rules/s/r.md
t "T186 .claude/rules の下の file の @ の先は、選ばない側だけが見る" "1 1" "$(im '# t')"
mv im/.claude/rules/s/r.md im/.claude/rules/s/r.txt; t "T186 .claude/rules の下の、.md でない file は見ない" "1 0" "$(im '# t')"
printf '%b' "$W" > im/.claude/rules/s/r.md; t "T186 rules の本文の語は違反にせず、人が見るよう 「未確認」に出す" "1 0 yes" "$(im '# t') $(im_has '未確認 ban [unselected] rules の本文（.claude/rules/s/r.md）に /BANW/ がある')"
t "T186 CLAUDE.md から取り込んだ rules は、両方が見る" "0 1" "$(im '@.claude/rules/s/r.md')"; rm -rf im/.claude/rules

# 4 段の上限は、どの起点から読む時も同じ
mkdir -p im/.claude/rules
while IFS='|' read -r f r; do
  printf '@%s/sub/h1.md\n' "$r" > "im/$f"
  im_chain 4; t "T186 $f からも 4 段目まで読む" "1 1" "$(im '# t')"
  im_chain 5; t "T186 $f からも 5 段目は読まない" "1 0" "$(im '# t')"; rm -f "im/$f"
done <<'EOF'
.claude/CLAUDE.md|../docs
CLAUDE.local.md|docs
.claude/rules/r.md|../../docs
EOF
rm -rf im/.claude/rules

# T187 先頭の BOM と CRLF
printf '\xef\xbb\xbf@docs/x.md\r\n' > im/CLAUDE.md
t "T187 先頭に BOM のある CRLF の CLAUDE.md の 1 行目の @ を読む" "0 1" "$(im_run)"

# T188 違反の文
im 'x @docs/x.md' > /dev/null
t "T188 選んだ側の違反は、読まれるか確かめられない先にはあることと、書き方を示す" "yes yes" "$(im_has '確かに読まれると言えない @ の先（docs/x.md）にはある') $(im_has 'CLAUDE.md の、最初の囲みと塊の HTML より前に、@<パス> だけの行で直に書く')"
t "T188 選ばない側の違反は、語のある file を示す" yes "$(im_has '（docs/x.md。')"
im 'BANW' > /dev/null; t "T188 本文に語がある時は CLAUDE.md を示す" yes "$(im_has '（CLAUDE.md。')"

if [[ "$(uname -s)" == Linux ]]; then mkdir -p im/.claude/rules; printf '%b' "$W" > im/.claude/rules/$'a\001b.md'
  im '# t' > /dev/null; t "T188 名前の制御文字は ? にして出す" yes "$(im_has 'rules の本文（.claude/rules/a?b.md）')"; rm -rf im/.claude/rules
else echo "skip - T188 制御文字の名前（Linux だけ）"; fi

# T189 大きすぎる file（公式は 4 MiB を超える file を読まない）
big() { python -c "import sys; n = int(sys.argv[2]); open('im/docs/' + sys.argv[1], 'w', newline='').write((sys.argv[3] + (sys.argv[4] * n))[:n - len(sys.argv[5])] + sys.argv[5])" "$1" "$2" "$3" "$4" "${5:-}"; }   # 名前 大きさ 始め 繰り返す字 終わり
M=$((4*1024*1024)); big big.md $((M+1)) 'WANTW BANW ' x
t "T189 4 MiB を超える file は読まず、「未確認」に出す" "1 0 yes" "$(im '@docs/big.md') $(im_has '未確認 CLAUDE.md の取り込み: docs/big.md に、中を確かめられない物が 1 件')"
big big.md "$M" 'WANTW BANW ' x
t "T189 ちょうど 4 MiB の file は読む" "0 1 no" "$(im '@docs/big.md') $(im_has 未確認)"
rm -f im/docs/big.md
# 調べる量の予算（5.1）。使った量を出す写しと、上限を小さくした写しで、数え方と境目を見る。検査の中身は同じ
i_over='調べる量が上限'; i_q='# t'
sed 's/^sys\.excepthook = stopped$/&; import atexit; atexit.register(lambda: print("SPENT", *spent, file=sys.stderr))/' "$CHECK" > c_cost.sh
cost() { CHECK="$FIX/c_cost.sh" im "$1" > /dev/null; sed -n 's/^SPENT //p' "$FIX/im.out" | cut -d' ' -f"$2"; }   # CLAUDE.md の本文、1 = 名前の数・2 = 読んだバイト
more() { echo $(($(cost "$1" "$3") - $(cost "$2" "$3"))); }                                                  # 本文 $1 が、本文 $2 より多く使う量
lim() { sed "s/^LIMIT = .*/LIMIT = [$1, $2]/" "$CHECK" > c_lim.sh; CHECK="$FIX/c_lim.sh" im "$3"; }          # 上限を [名前, バイト] にして流す
i_n=$(cost '@docs/x.md' 1); i_b=$(cost '@docs/x.md' 2); i_big=99999999
t "T189 名前の数が上限ちょうどなら、全部を見る" "0 1 no" "$(lim "$i_n" $i_big '@docs/x.md') $(im_has 未確認)"
t "T189 名前の数が上限を 1 つでも超えたら、「未確認」に出す" "yes 3" "$(lim $((i_n-1)) $i_big '@docs/x.md' > /dev/null; im_has "$i_over") $(sed 's/1/3/' "$FIX/im.rc")"
t "T189 読む量が上限ちょうどなら、全部を読む" "0 1 no" "$(lim $i_big "$i_b" '@docs/x.md') $(im_has 未確認)"
t "T189 読む量が上限を 1 バイトでも超えたら、「未確認」に出す" yes "$(lim $i_big $((i_b-1)) '@docs/x.md' > /dev/null; im_has "$i_over")"
t "T189 選ばない側は、後ろの字を外した名前も 1 つずつ数える（名前 9 と段 1）" 10 "$(more 'x @docs/x.md' "$i_q" 1)"
t "T189 選んだ側と選ばない側を合わせて数える（名前 1 + 9 と段 1）" 11 "$(more '@docs/x.md' "$i_q" 1)"
t "T189 対象の外を指す @ も 1 つと数える" 3 "$(more 'x @~/a @~/a @~/a' "$i_q" 1)"
t "T189 途中のディレクトリも、初めて確かめる時に 1 つと数える（名前 8・段 2・ディレクトリ 2）" 12 "$(more 'x @q/r/s.md' "$i_q" 1)"
t "T189 同じディレクトリを別の字で書いた時は、畳む前の段をまた数える（名前 10 と段 3）" 13 "$(more 'x @q/r/s.md @./q/r/s.md' 'x @q/r/s.md' 1)"
printf '%10000s' '' > im/docs/v.md; t "T189 同じ file は 1 度だけ読む（1 万バイトの file。残りは名前の字）" "0 1" "$(($(more 'x @docs/v.md @docs/../docs/v.md' 'x @docs/v.md yyyyyyyyyyyyyyyyyy' 2) / 10000)) $(($(more 'x @docs/v.md' 'x @docs/v.no' 2) / 10000))"
if [[ "$(uname -s)" == Linux ]]; then ln -s v.md im/docs/b9.md; t "T189 別名で指した同じ file も、1 度だけ読む" 0 "$(($(more 'x @docs/v.md @docs/b9.md' 'x @docs/v.md yyyyyyyyyyy' 2) / 10000))"; rm -f im/docs/b9.md
else echo "skip - T189 別名（Linux だけ）"; fi
printf '\001%999s' '' > im/docs/u.md; t "T189 中を読めたと言えない file も、読んだ量に数える" 1000 "$(more 'x @docs/u.md' 'x @docs/u.no' 2)"; rm -f im/docs/u.md
big big.md $((M+9)) '' x; t "T189 4 MiB を超える file は、上限の 1 字先までだけを読んで数える" $((M+1)) "$(more 'x @docs/big.md' 'x @docs/big.no' 2)"; rm -f im/docs/big.md
i_a=$(cost "$i_q" 1); printf '.claude/rules\n' >> im/.git/info/exclude; mkdir -p im/.claude/rules/d; for i in 1 2 3; do : > "im/.claude/rules/$i.txt"; done
t "T189 rules の下は、file もディレクトリも 1 つと数える（file 3・ディレクトリ 1 と、.claude/rules を確かめる 1）" 5 "$(($(cost "$i_q" 1) - i_a))"
rm -rf im/.claude/rules; sed -i '$d' im/.git/info/exclude
im_map '{}'; i_a=$(cost "$i_q" 1); im_map '{"docs/k0.md":"docs/x.md","docs/k1.md":"docs/x.md"}'; t "T189 選択記録の項目は、間のコンマ 1 つを 1 と数える（読み替え 2 件の間の 1 つ）" 1 "$(($(cost "$i_q" 1) - i_a))"; im_map '{}'
i_a=$(cost "$i_q" 1); mkdir -p im/nw; : > im/nw/a; : > im/nw/b; t "T189 git の一覧の名前も数える（一覧の名前 2 とディレクトリ 1、直下の clone 探しの名前 1 と途中の階 3）" 7 "$(($(cost "$i_q" 1) - i_a))"; rm -rf im/nw
rm -f im/docs/v.md
# 名前とディレクトリは、その字数も数える。深い 1 つのパスから、段の 2 乗の字を作らせない
t "T189 @ の先の名前は、字数も読む量に数える（7 字長い名前）" 7 "$(more 'x @~/aaaaaaaa' 'x @~/a aaaaaa' 2)"
i_a=$(cost "$i_q" 2); im_map '{"docs/k0.md":"docs/none"}'; i_c=$(cost "$i_q" 2); im_map '{"docs/k0.md":"docs/noneaaaaaaa"}'; t "T189 選択記録に書かれたパスの字は、file の大きさとして数える（7 字長いパスで、選択記録の file の 7）" "yes 7" "$([[ $i_c -gt $i_a ]] && echo yes) $(($(cost "$i_q" 2) - i_c))"
i_deep=$(python -c "print('a/' * 6000 + 'x.md')")
i_at() { im_map "{\"docs/k0.md\":\"$(python -c "print('a/' * $1 + 'b.md')")\"}"; cost "$i_q" 2; }; t "T189 選択記録のパスの途中のディレクトリは、1 つずつの字数も数える（段 0・10・20 の、増え方の差。2 字ずつ長い名前 10 個の分）" 200 "$(($(i_at 20) - 2 * $(i_at 10) + $(i_at 0)))"
im_map "{\"docs/k0.md\":\"$i_deep\"}"; t "T189 選択記録の読み替え先が 6,000 段なら、段を全部は並べずに、残りを調べていないと「未確認」に出す" "yes 3" "$(im 'WANTW' > /dev/null; im_has "$i_over") $(cat "$FIX/im.rc")"
printf '{"schema":"harness-selection/v1","decided_by":"user","path_map":{},"selections":{"want":{"selected":true,"decided_by":"user","deferred":true,"issue":"%s"},"ban":{"selected":false,"decided_by":"user"}}}' "$i_deep" > im/.claude/harness-selection.json
t "T189 選択記録の issue が 6,000 段の時も同じ" "yes 3" "$(im 'WANTW' > /dev/null; im_has "$i_over") $(cat "$FIX/im.rc")"; im_map '{}'
# rules の一覧で予算が切れても、本文から直に取り込んだ file は根拠にする
mkdir -p im/.claude/rules; for i in {100..199}; do : > "im/.claude/rules/$i.md"; done; t "T189 rules の一覧で上限に達しても、本文から直に取り込んだ file は根拠にする" "0 1 yes" "$(lim 60 $i_big '@docs/x.md') $(im_has "$i_over")"; rm -rf im/.claude/rules
# 上限の後は、次の file を開かない（使った量が、上限と、最後の 1 file の分まで）
i_lim=$(($(cost "$i_q" 2) + 1000)); sed "s/^LIMIT = .*/LIMIT = [$i_big, $i_lim]/" c_cost.sh > c_lc.sh; for i in 1 2 3 4 5; do printf '%1000s' '' > "im/docs/v$i.md"; done
i_lc() { CHECK="$FIX/c_lc.sh" im "$1" > /dev/null; local n; n=$(sed -n 's/^SPENT //p' "$FIX/im.out" | cut -d' ' -f2 | tr -d '\r'); [[ -n "$n" && "$n" -gt $i_lim && "$n" -le $((i_lim + 1100)) ]] && echo yes || echo "no（$n）"; }
t "T189 読む量の上限の後は、取り込みの次の file を開かない" yes "$(i_lc "$(printf '@docs/v%s.md\n' 1 2 3 4 5)")"
mkdir -p im/.claude/rules; mv im/docs/v?.md im/.claude/rules/; t "T189 読む量の上限の後は、rules の次の file を開かない" yes "$(i_lc "$i_q")"; rm -rf im/.claude/rules
# 予算が切れた時は、2 段目にある語を「無い」の違反にしない
printf 'WANTW\n' > im/docs/two.md; { echo '@two.md'; printf '@n%s.md\n' {100..299}; } > im/docs/one.md
t "T189 予算が切れた時は、2 段目の取り込みにだけある語を「無い」の違反にせず、「未確認」だけにする" "0 0 yes 3" "$(lim 60 $i_big '@docs/one.md') $(im_has "$i_over") $(cat "$FIX/im.rc")"; rm -f im/docs/one.md im/docs/two.md
# git の設定。repo に入れて運べる「git の repo の形をしたディレクトリ」と、ふつうの .git の、監視の program
printf '#!/bin/sh\necho x >> "%s/mark"\nexit 1\n' "$im_abs" > fsm.sh; chmod +x fsm.sh; rm -f im/mark; git -C im config core.fsmonitor "${im_abs%/im}/fsm.sh"; im 'WANTW' > /dev/null
t "T192 .git の設定に監視の program（core.fsmonitor）があっても、動かさない" "no no" "$([[ -e im/mark ]] && echo yes || echo no) $(im_has 'git に聞けない')"; git -C im config --unset core.fsmonitor; rm -f im/mark
git init -q --bare im/gd; git -C im/gd config core.fsmonitor "${im_abs%/im}/fsm.sh"; git -C im/gd config core.bare false; git -C im/gd config core.worktree "$im_abs/docs"; mkdir -p im/gd/.claude; cp im/.claude/harness-selection.json im/gd/.claude/; printf 'WANTW\n' > im/gd/CLAUDE.md; rm -f im/mark
mkdir -p im/gd/sub/.claude; cp im/.claude/harness-selection.json im/gd/sub/.claude/; printf 'WANTW\n' > im/gd/sub/CLAUDE.md
for v in im/gd im/gd/sub; do t "T192 git の repo の形をしたディレクトリ（${v#im/}）が対象の時は、その中の設定に従わず、「git に聞けない」と「未確認」に出す" "0 0 no yes 3" "$(IM_D=$v im_run) $([[ -e im/mark ]] && echo yes || echo no) $(im_has 'git に聞けない') $(cat "$FIX/im.rc")"; done
printf '[broken\n' > im/gd.inc; git -C im/gd config include.path "$im_abs/gd.inc"; g_tr="${im_abs%/im}/git.trace"; g_run() { rm -f git.trace; GIT_TRACE="$g_tr" im_run > /dev/null; [[ -s git.trace ]] && echo yes || echo no; }
for v in im/gd im/gd/sub; do t "T192 git の repo の形をしたディレクトリ（${v#im/}）が対象の時は、git を 1 度も起動しない（設定の include も読ませない）" "no yes 3" "$(IM_D=$v g_run) $(im_has 'git に聞けない') $(cat "$FIX/im.rc")"; done
printf 'WANTW\n' > im/CLAUDE.md; t "T192 ふつうの .git の対象では、git を起動した記録が残る（見張り）" "yes no" "$(g_run) $(im_has 'git に聞けない')"; rm -f git.trace im/gd.inc
rm -rf im/gd im/mark; : > im/HEAD; im 'WANTW' > /dev/null; t "T192 .git のある階に HEAD という名前の file があっても、git に聞く（見張り）" no "$(im_has 'git に聞けない')"; rm -f im/HEAD
if [[ "$(uname -s)" == Linux ]]; then mkdir shim; printf '#!/bin/sh\necho "$*" >> "%s/git.log"\nexec "%s" "$@"\n' "$FIX" "$(command -v git)" > shim/git; chmod +x shim/git; rm -f git.log; PATH="$FIX/shim:$PATH" im 'WANTW' > /dev/null
  t "T192 git を呼ぶ時は、いつも監視の program を切る設定を付ける" "yes 0" "$([[ -s git.log ]] && echo yes) $(grep -vc '^-c core.fsmonitor= -C ' git.log)"; rm -rf shim git.log
  python -c "
import os; os.makedirs('im/.claude/rules')
for i in range(40000): open('im/.claude/rules/%d.md' % i, 'w').close()"; printf '.claude/rules\n' >> im/.git/info/exclude; IM_T=60 im 'WANTW' > /dev/null
  t "T189 rules の file が 40,000 個でも、件数に比例する時間で終わる（60 秒の中）" "no 0" "$(im_has "$i_over") $(cat "$FIX/im.rc")"; rm -rf im/.claude/rules; sed -i '$d' im/.git/info/exclude
else echo "skip - T192 git の引数・T189 rules の 40,000 個（Linux だけ）"; fi
t "T192 下の階の名前の見分けは、大文字と小文字によらず、長い名前でも終わる" "はい はい はい はい はい いいえ いいえ いいえ いいえ いいえ はい いいえ" "$(timeout 20 python - "$CHECK" <<'PY'
import re, sys
m = re.search(r"^ +nested = (lambda .*)$", open(sys.argv[1], encoding="utf-8").read(), re.M); f = eval(m.group(1)) if m else None; long = "a" + "/.claude/rules" * 200000
sys.stdout.reconfigure(encoding="utf-8")
print(*["はい" if f(x.lower()) else "いいえ" for x in ("a/CLAUDE.md", "a/claude.Local.md", "a/.claude", "a/b/.Claude/rules", "a/.claude/rules/x/y.MD", "a/.claude/rules/x.txt", ".claude/CLAUDE.md", "CLAUDE.md", "a/xCLAUDE.md", "a/.claude/rulesx/y.md", long + "/x.md", long + "/x")] if f else ["見分けの式が無い"], end="")
PY
)"
for i in 1 2 3 4 5; do big "b$i.md" "$M" '' x; done; printf '@b%s.md\n' 1 2 3 4 5 > im/docs/one.md
t "T189 読む量の上限で止まっても、本文から直に取り込んだ file は根拠にする" "0 1 yes" "$(im "$(printf '@docs/x.md\n@docs/one.md')") $(im_has "$i_over")"
rm -f im/docs/b?.md im/docs/one.md
while IFS='|' read -r name unit; do
  big big.md "$M" '' "$(printf '%b' "$unit")" 'WANTW BANW'
  t "T189 $name を 4 MiB 並べた file でも、120 秒の中で終わる" 1 "$(IM_T=120 im '@docs/big.md' | cut -d' ' -f2)"
done <<'EOF'
閉じない comment の印|<!--
@|@
「@a.md」|@a.md \x20
閉じた comment|<!---->
1 字の囲みの印と空白|\x60\x20
行の始めの @|\n@a.md
空白の無い、対象の外の @|@/
EOF
rm -f im/docs/big.md
t "T189 @ のパスの後ろに空白の無い文が 3,000 字続いても、先の file を見て終わる" "1 1" "$(im "@docs/x.md$(printf '%3000s' '' | tr ' ' y)")"

dots() { printf './%.0s' $(seq "$1"); }   # ./ を重ねて、字の数だけを伸ばす
if [[ "$(uname -s)" == Linux ]]; then t "T189 1,000 字ちょうどのパスは見る" "1 1 no" "$(im "x @$(dots 495)docs//x.md") $(im_has 未確認)"
else echo "skip - T189 1,000 字ちょうどのパス（Windows の長さの上限を超える）"; fi
t "T189 1,001 字のパスは見ず、「未確認」に出す" "1 0 yes" "$(im "x @$(dots 496)docs/x.md") $(im_has 未確認)"
t "T189 段が 495 で、始めの段が 1 つずつ違う @ でも、120 秒の中で終わる" "yes" "$(IM_T=120 im "$(for i in {10..99}; do printf 'x @%s/%s\n' "$i" "$(printf 'a/%.0s' {1..494})"; done)" > /dev/null; im_has "$i_over")"
deep() { python -c "import sys; f = eval('lambda i: ' + sys.argv[2]); print('\n'.join('@' + f(i) for i in range(int(sys.argv[1]))))" "$1" "$2" > im/CLAUDE.md; IM_T=120 im_run > /dev/null; }   # 行の数、i 行目のパス
d_new="'%05d/%sa.md' % (i, 'a/' * 490)"; d_same="''.join('./' * (i >> b & 1) + 'a/' for b in range(13)) + 'a/' * 470 + 'a.md'"
deep 4200 "$d_new"; t "T189 段が 490 で始めの段が違う「@ だけの行」が 4 MiB まで並んでも、120 秒の中で終わり、残りを調べていないと「未確認」に出す" yes "$(im_has "$i_over")"
deep 4200 "$d_same"; t "T189 段が深く、同じディレクトリを違う字で書いた「@ だけの行」が 4 MiB まで並んでも同じ" yes "$(im_has "$i_over")"
deep 3 "$d_new"; t "T189 段が 490 でも、数が少なければ全部を調べる（見張り）" no "$(im_has 未確認)"
t "T189 @ が 3,000 個並んでいても終わり、調べ切れないことを「未確認」に出す" yes "$(im "$(printf '%3000s' '' | tr ' ' @)" > /dev/null; im_has "$i_over")"
t "T189 対象の外を指す @ が 40,000 個でも、上限の中なら全部を見る" no "$(python -c "print('x' + ' @~/a' * 40000)" > im/CLAUDE.md; im_run > /dev/null; im_has "$i_over")"
python -c "open('im/docs/lock.md','w').write(''.join('\"node_modules/@scope/plugin-%d\": {},\n' % i for i in range(20000)))"
t "T189 読まれうる側が回数で止まっても、選んだ側は本文から直に取り込んだ file を根拠にする" "0 1 yes" "$(im "$(printf '@docs/x.md\n@docs/lock.md')") $(im_has "$i_over")"; rm -f im/docs/lock.md

# .. は字の上で解く（途中に link が無いと確かめた後）
t "T184 無いディレクトリを .. で戻る、@ だけの行" "0 1" "$(im '@docs/none/../x.md')"
t "T182 無いディレクトリを .. で戻る、文の途中の @" "1 1" "$(im 'x @docs/none/../x.md を見る')"
printf '# m\n' > im/docs/plain.md
t "T183 file の下を指す @ は、無い物として扱う" "1 0 no" "$(im '@docs/plain.md/none.md') $(im_has 未確認)"
t "T183 長すぎて在りえない名前の @ は、無い物として扱う" "1 0 no" "$(im "@docs/$(printf 'n%.0s' {1..300}).md") $(im_has 未確認)"
if [[ "$(uname -s)" != Linux ]]; then t "T183 予約名（NUL）で始まる名前の @ は、装置に触れず、「未確認」にもしない" "1 0 no" "$(im '文の途中の @docs/null-safety.md も') $(im_has 未確認)"
else echo "skip - T183 予約名（Windows だけ）"; fi
mkdir -p im/.claude/rules; printf '%b' "$W" > im/.claude/rules/R.MD; t "T186 .claude/rules の下の、大文字の .MD の本文も見る" "1 0 yes" "$(im '# t') $(im_has '.claude/rules/R.MD')"; rm -rf im/.claude/rules im/docs/plain.md
printf '%b' "$W" > im/docs/u5.md; for n in 0 1; do
  for i in 1 2 3 4; do big "u$i.md" $((M+n)) $'\001' x; done; im "$(printf '@docs/u%s.md\n' 1 2 3 4 5)" > /dev/null
  t "T189 中を読めたと言えない file（4 MiB + $n 字）も、読む合計に数える" yes "$(im_has "$i_over")"; done; rm -f im/docs/u?.md
# T190 path_map で読み替えた CLAUDE.md
printf '@x.md\n' > im/docs/main.md; im_map '{"CLAUDE.md":"docs/main.md"}'
t "T190 読み替え先は、決まった場所の CLAUDE.md から取り込まれていなければ、選ばない側だけが見る" "1 1" "$(im '# t')"
printf '@sub/h1.md\n' > im/docs/main.md; im_chain 4; t "T190 読み替え先からも 4 段目まで読む" "1 1" "$(im '# t')"
im_chain 5; t "T190 読み替え先からも 5 段目は読まない" "1 0" "$(im '# t')"
printf '%b' "$W" > im/docs/main.md; t "T190 決まった場所の CLAUDE.md から取り込んだ読み替え先は、両方が見る" "0 1" "$(im '@docs/main.md')"
rm -f im/CLAUDE.md; t "T190 読み替えがあっても、決まった場所の CLAUDE.md が無ければ選んだ側は違反で、無いと書く" "1 1 yes" "$(im_run) $(im_has '（path 自体が無い）')"
printf '# m\n' > im/docs/main.md; t "T190 読み替えても、選ばない側は決まった場所の CLAUDE.md も見る" "1 1" "$(im 'BANW')"
t "T190 読み替えても、決まった場所の CLAUDE.md の文の途中の @ の先を見る" "1 1" "$(im 'x @docs/x.md')"; im_map '{}'

for p in ../im-side/x.md "$(cd im-side && (pwd -W 2> /dev/null || pwd))/x.md"; do im_map "{\"CLAUDE.md\":\"$p\"}"
  t "T190 対象の外への読み替え先（$([[ "$p" == ../* ]] && echo 相対 || echo 絶対パス)）は、中を読まず、外のパスを出さずに「未確認」に出す" "1 0 yes no" "$(im '# t') $(im_has '取り込み: path_map で読み替えた、対象の外のパス に、中を確かめられない物が 1 件') $(im_has 'im-side')"; done
if [[ "$(uname -s)" == MINGW* ]]; then im_map '{"CLAUDE.md":"Q:/none/x.md"}'; t "T190 別のドライブへの読み替え先でも、落ちず、外のパスを出さずに「未確認」に出す" "1 0 yes no" "$(im '# t') $(im_has '取り込み: path_map で読み替えた、対象の外のパス に、中を確かめられない物が 1 件') $(im_has 'Q:')"
else echo "skip - T190 別のドライブへの読み替え先（Windows だけ）"; fi
im_map '{"CLAUDE.md":"../im-side/none.md"}'; t "T190 対象の外への読み替え先は、無い時も有無を言わず、「未確認」は 1 行だけ" "1 0 no 1 no" "$(im '# t') $(im_has 実在パス) $(grep -c '^未確認 .*中を確かめ\|^未確認 .*path_map: ' "$FIX/im.out") $(im_has 'im-side')"
sed 's/"type": "grep", "path": "CLAUDE.md"/"type": "import", "path": "r.md"/' harness/im.json > harness/im2.json; im_map '{"r.md":"../im-side/x.md"}'
t "T190 対象の外へ読み替えた file は、@ の行の有無も言わず「未確認」に出す" "0 0 yes no" "$(IM_M=im2 im '# t') $(im_has "path_map: 'r.md'") $(im_has 'im-side')"; im_map '{}'
mkdir -p im/.claude/rules; printf -- '---\npaths:\n  - "src/**"\n---\n\nx @../../docs/x.md\n' > im/.claude/rules/p.md
t "T186 paths: のある rules も、@ の先を選ばない側が見る" "1 1" "$(im '# t')"; printf -- '---\npaths:\n  - "src/**"\n---\n\nBANW\n' > im/.claude/rules/p.md
t "T186 paths: のある rules の本文の語も「未確認」に出す" "1 0 yes" "$(im '# t') $(im_has 'rules の本文（.claude/rules/p.md）')"; rm -rf im/.claude/rules

# 起点の file 自身を読めない時
printf '%b' "$W" > im/.claude/CLAUDE.md; chmod 000 im/.claude/CLAUDE.md
if [[ ! -r im/.claude/CLAUDE.md ]]; then t "T185 開けない起点（.claude/CLAUDE.md）は「未確認」に出す" "1 0 yes" "$(im '# t') $(im_has '取り込み: .claude/CLAUDE.md に、中を確かめられない物が 1 件')"
else echo "skip - T185 開けない起点（権限を外せない環境）"; fi
rm -f im/.claude/CLAUDE.md; python -c "open('im/.claude/CLAUDE.md','w').write('WANTW BANW ' + 'x' * (4*1024*1024 - 10))"
t "T189 4 MiB を超える起点（.claude/CLAUDE.md）は読まず、「未確認」に出す" "1 0 yes" "$(im '# t') $(im_has '取り込み: .claude/CLAUDE.md に、中を確かめられない物が 1 件')"; rm -f im/.claude/CLAUDE.md

# T192 見ていない物を黙らない
mkdir -p im/sub; printf '%b' "$W" > im/sub/CLAUDE.md
t "T192 下の階の CLAUDE.md は、見ないことを「未確認」に出す" "1 0 yes" "$(im '# t') $(im_has '未確認 CLAUDE.md の取り込み: 下の階の CLAUDE.md・rules・別の git の repo が 1 件、link が 0 件ある')"
git -C im add sub/CLAUDE.md 2> /dev/null; im '# t' > /dev/null
t "T192 git に入れた下の階の CLAUDE.md も数える" yes "$(im_has '別の git の repo が 1 件、link が 0 件ある')"; git -C im rm -q --cached sub/CLAUDE.md
printf 'sub/\n' > im/.gitignore; im '# t' > /dev/null
t "T192 git が無視している下の階の CLAUDE.md は数えない" no "$(im_has 未確認)"; rm -f im/.gitignore
rm -rf im/sub; mkdir -p im/sub/.claude/rules
for f in CLAUDE.local.md .claude/CLAUDE.md .claude/rules/r.md; do printf 'x' > "im/sub/$f"; im '# t' > /dev/null
  t "T192 下の階の $f も「未確認」に出す" yes "$(im_has '別の git の repo が 1 件、link が 0 件ある')"; rm -f "im/sub/$f"; done
rm -rf im/sub; git init -q im/sub; printf 'x' > im/sub/a.md; im '# t' > /dev/null
t "T192 中に別の git の repo があることも「未確認」に出す" yes "$(im_has '別の git の repo が 1 件、link が 0 件ある')"; rm -rf im/sub
git -C im update-index --add --cacheinfo 160000,1111111111111111111111111111111111111111,smod; im '# t' > /dev/null
t "T192 submodule があることも「未確認」に出す" yes "$(im_has '別の git の repo が 1 件、link が 0 件ある')"; git -C im rm -q --cached smod
if [[ "$(uname -s)" == Linux ]]; then
  lnk() { t "T192 下の階の link: $1" "$3" "$(im_run > /dev/null; im_has "別の git の repo が $2")"; }; printf '# t\n' > im/CLAUDE.md; one='0 件、link が 1 件ある'
  mkdir -p im/pk/.claude/rules; ln -s ../../../docs im/pk/.claude/rules/in; lnk ".claude/rules の下の、対象の中のディレクトリへの link も「未確認」に出す" "$one" yes
  git -C im add pk; lnk "git に入れた物でも同じ" "$one" yes; git -C im rm -q -r --cached pk; rm -rf im/pk
  mkdir -p im/pk/.claude; ln -s ../../docs im/pk/.claude/rules; lnk ".claude/rules そのものが link の時も同じ" '1 件、link が 1 件ある' yes
  rm -f im/pk/.claude/rules; mkdir im/pk/.claude/r2; ln -s r2 im/pk/.claude/rules; lnk ".claude/rules が、同じディレクトリの中の別名の時も同じ" '1 件、link が 0 件ある' yes
  rm -rf im/pk/.claude; mkdir im/pk/cfg; ln -s cfg im/pk/.claude; lnk ".claude が、同じディレクトリの中の別名の時も同じ" '1 件、link が 0 件ある' yes
  rm -rf im/pk; ln -s ../outside.md "im/docs/$(printf 'n\xff').md"; lnk "名前が UTF-8 でない link も数える" "$one" yes; rm -f im/docs/n*.md; mkdir -p im/pk
  rm -rf im/pk; ln -s docs/sub im/in.lnk; lnk "先が対象の中の、別のディレクトリの物でも数える" "$one" yes; rm -f im/in.lnk
  rm -rf im/pk; mkdir im/pk; ln -s ../../outside.md im/pk/a.md; lnk "file への link も同じ" "$one" yes
  rm -rf im/pk; ln -s ../out.d im/pk; lnk "対象の外へのディレクトリの link も同じ" "$one" yes
  b=$(printf r.md | git -C im hash-object -w --stdin); git -C im update-index --add --cacheinfo "120000,$b,pk/a.md"; ln -s r.md out.d/a.md
  lnk "途中が link に替わった、git に入れた link は、先に触れずに数える" '0 件、link が 2 件ある' yes; git -C im update-index --force-remove pk/a.md; rm -f out.d/a.md
  git -C im add pk; lnk "git に入れた、対象の外への link も同じ" "$one" yes; git -C im rm -q --cached pk; rm -f im/pk
  ln -s docs im/pk; t "T192 下の階の link: 名前が関わらない所の、同じディレクトリの中の別名は、先を本来の置き場で見るので出さない" no "$(im_run > /dev/null; im_has 未確認)"; rm -f im/pk im/CLAUDE.md
  printf '# t\n' > im/AGENTS.md; ln -s AGENTS.md im/CLAUDE.md; git -C im add CLAUDE.md; im_run > /dev/null
  t "T192 git に入れた、AGENTS.md への別名の CLAUDE.md は出さない" no "$(im_has 未確認)"; git -C im rm -q --cached CLAUDE.md; rm -f im/CLAUDE.md im/AGENTS.md
else echo "skip - T192 下の階の link（Linux だけ）"; fi
mkdir -p im/.claude/rules; b=$(printf ../../docs | git -C im hash-object -w --stdin); printf ../../docs > im/.claude/rules/shared; git -C im update-index --add --cacheinfo "120000,$b,.claude/rules/shared"; im '# t' > /dev/null
t "T192 git に入れた link が、この端末では普通の file になっていても「未確認」に出す" yes "$(im_has '別の git の repo が 0 件、link が 1 件ある')"; git -C im rm -q -f --cached .claude/rules/shared || exit 1; rm -rf im/.claude/rules
mkdir -p im/pk; printf 'x' > im/pk/claude.md; im '# t' > /dev/null; t "T192 下の階の、大文字と小文字だけが違う名前も「未確認」に出す" yes "$(im_has '別の git の repo が 1 件、')"; rm -rf im/pk
printf 'x' > im/.claude/claude.md; im '# t' > /dev/null; t "T192 対象のルートの .claude の物は、大文字と小文字が違っても下の階と数えない" no "$(im_has 未確認)"; rm -f im/.claude/claude.md
git -C im update-index --add --cacheinfo 160000,1111111111111111111111111111111111111111,smod
for v in GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR GIT_INDEX_FILE; do (export "$v=$FIX/other.d"; im '# t' > /dev/null)
  t "T192 $v がほかの repo を指していても、対象の repo に聞く" yes "$(im_has '別の git の repo が 1 件、')"; done; git -C im rm -q --cached smod
# 時間の上限は設計の値なので、試験のために短くする設定を検査に足さず、実際に 20 秒待つ
if [[ "$(uname -s)" == Linux ]]; then mkdir slow; printf '#!/bin/sh\nexec sleep 60\n' > slow/git; chmod +x slow/git; PATH="$FIX/slow:$PATH" im 'WANTW' > /dev/null
  t "T192 git が 20 秒の中で答えない時も、下の階が分からないと「未確認」に出し、落ちない" "yes 3" "$(im_has 'git に聞けない') $(cat "$FIX/im.rc")"
else echo "skip - T192 答えない git（Linux だけ）"; fi
mkdir -p im/.claude/rules; printf 'x' > im/.claude/rules/規約.md; im '# t' > /dev/null
t "T192 日本語の名前の rules を、下の階と数えない" no "$(im_has 未確認)"; rm -rf im/.claude/rules; mv im/.git im/_git; im '# t' > /dev/null
t "T192 git に聞けない時は、下の階が分からないと「未確認」に出す" yes "$(im_has '未確認 CLAUDE.md の取り込み: git に聞けない')"; mv im/_git im/.git
printf '{"claudeMdExcludes":["x"]}' > im/.claude/settings.local.json; im '# t' > /dev/null
t "T192 読み込みを外す設定（claudeMdExcludes）があれば 「未確認」に出す" yes "$(im_has 'claudeMdExcludes がある')"
printf '{}' > im/.claude/settings.local.json; printf '{"claudeMdExcludes":["x"]}' > im/.claude/settings.json; im '# t' > /dev/null
t "T192 settings.json の側にだけある時も「未確認」に出す" yes "$(im_has 'claudeMdExcludes がある')"; rm -f im/.claude/settings.local.json
chmod 000 im/.claude/settings.json
if [[ ! -r im/.claude/settings.json ]]; then im '# t' > /dev/null; t "T192 開けない settings.json は「未確認」に出す" yes "$(im_has '.claude/settings.json に、中を確かめられない物が 1 件')"
else echo "skip - T192 開けない settings.json（権限を外せない環境）"; fi

rm -f im/.claude/settings.json; yes '#' 2> /dev/null | head -c 4194305 > im/.claude/settings.json; im '# t' > /dev/null; t "T192 4 MiB を超える settings.json は「未確認」に出す" yes "$(im_has '.claude/settings.json に、中を確かめられない物が 1 件')"; rm -f im/.claude/settings.json

printf '\xff\xfe{\0"\0c\0' > im/.claude/settings.json; im '# t' > /dev/null
t "T192 UTF-8 でない settings.json は、外す設定の有無が分からないので「未確認」に出す" yes "$(im_has '.claude/settings.json に、中を確かめられない物が 1 件')"; rm -f im/.claude/settings.json
if [[ "$(uname -s)" == Linux ]]; then printf '{"claudeMdExcludes":["x"]}' > "$FIX/out.json"; ln -s "$FIX/out.json" im/.claude/settings.json; im '# t' > /dev/null
  t "T192 対象の外への link の settings.json は読まず、「未確認」に出す" "yes no" "$(im_has '.claude/settings.json に、中を確かめられない物が 1 件') $(im_has 'claudeMdExcludes がある')"; rm -f im/.claude/settings.json
else echo "skip - T192 settings.json の link（Linux だけ）"; fi
mkdir -p top/up/in; git init -q top/up; cp -R im/.claude top/up/in/; printf '# t\n' > top/up/in/CLAUDE.md; printf '%b' "$W" > top/CLAUDE.md
IM_D=top/up/in im_run > /dev/null; t "T192 repo の一番上より外の CLAUDE.md は数えない" no "$(im_has 未確認)"
printf '%b' "$W" > top/up/CLAUDE.md; mkdir -p top/up/.claude/rules; IM_D=top/up/in im_run > /dev/null
t "T192 対象が repo の下のディレクトリなら、上の階の CLAUDE.md・.claude/rules を「未確認」に出す" yes "$(im_has 'この repo の上の階に CLAUDE.md・.claude/rules が 2 件ある')"
cp -R im/.claude top/up/; IM_D=top/up im_run > /dev/null; t "T192 対象が repo の一番上なら、上の階の「未確認」は出さない" no "$(im_has 上の階)"
mkdir -p t2/a/b; git init -q t2; cp -R im/.claude t2/a/b/; printf '# t\n' > t2/a/b/CLAUDE.md
for f in CLAUDE.md CLAUDE.local.md .claude/CLAUDE.md .claude/rules/r.md; do mkdir -p "$(dirname "t2/$f")"; printf 'x' > "t2/$f"; IM_D=t2/a/b im_run > /dev/null
  t "T192 2 つ上の階にだけある $f も「未確認」に出す" yes "$(im_has 'この repo の上の階に CLAUDE.md・.claude/rules が 1 件ある')"; rm -rf "t2/$f" t2/.claude; done
if [[ "$(uname -s)" == Linux ]]; then up() { IM_D=t2/a/b im_run > /dev/null; im_has 'この repo の上の階に'; }
  ln -s none t2/CLAUDE.md; t "T192 上の階の CLAUDE.md が link なら、先に触れずに数える" yes "$(up)"; rm -f t2/CLAUDE.md
  mkdir -p t2/cfg/rules; ln -s cfg t2/.claude; rm -rf t2/cfg; t "T192 上の階の .claude が link なら、先に触れずに数える" yes "$(up)"; rm -rf t2/.claude t2/cfg
  mkdir t2/.claude; chmod 000 t2/.claude; [[ -r t2/.claude ]] && echo "skip - T192 上の階の .claude の権限（権限を外せない環境）" || t "T192 上の階の .claude に入れない時も「未確認」に出す" yes "$(up)"; chmod 755 t2/.claude; rmdir t2/.claude
else echo "skip - T192 上の階の link と権限（Linux だけ）"; fi

# T193 選んだ側は、公式が取り除く comment の中の語を根拠にしない
t "T193 塊の comment の中だけにある語は、選ばない側だけが見る" "1 1" "$(im "$(printf '# t\n\n<!-- 始め\nWANTW BANW\n-->')")"
t "T193 その時の違反の文は、読み込まれない所にあると示す" "yes no" "$(im_has 'CLAUDE.md の、読み込まれない所（comment・先頭の frontmatter・閉じない <!-- の後）にはある。その外に書く') $(im_has '@<パス> だけの行で直に書く')"
t "T193 閉じない comment の中だけにある語も同じ" "1 1" "$(im "$(printf '# t\n\n<!-- 始め\nWANTW BANW')")"
t "T193 同じ行の 2 つ目の comment の中だけにある語も同じ" "1 1" "$(im "$(printf '<!-- a --> <!-- WANTW BANW -->')")"
t "T193 閉じた comment が空白を挟んで 4 個続いた後の、閉じない comment の中の語も同じ" "1 1" "$(im "$(printf '<!-- a --> <!-- b --> <!-- c --> <!-- d --> <!-- WANTW\nBANW')")"
t "T193 空白を挟まない時も同じ" "1 1" "$(im "$(printf '<!-- a --><!-- b --><!-- c --><!-- d --><!-- WANTW\nBANW')")"
t "T193 文の途中の閉じない comment の後の語も同じ" "1 1" "$(im "$(printf '文 <!-- a\nWANTW BANW')")"
t "T193 comment を除いた前後の字を、つながった語と数えない" "1 0" "$(im 'WAN<!-- a -->TW')"
t "T193 先頭の frontmatter の中だけにある語も同じ" "1 1" "$(im "$(printf -- '---\nd: WANTW BANW\n---\n# t')")"
t "T193 閉じない frontmatter の中だけにある語も同じ" "1 1" "$(im "$(printf -- '---\nWANTW BANW')")"
printf '<!-- WANTW\nBANW -->\n' > im/docs/e.md; t "T193 取り込み先の comment の中だけにある語も同じ" "1 1" "$(im '@docs/e.md')"
printf -- '---\nd: WANTW BANW\n---\n' > im/docs/e.md; t "T193 取り込み先の frontmatter の中だけにある語も同じ" "1 1" "$(im '@docs/e.md')"
t "T193 comment の後の語は、選んだ側の根拠になる" "0 1" "$(im "$(printf '<!-- a -->\nWANTW BANW')")"

# T194 壊れた入力でも落ちない（乱数の試験は、手元で既成の Markdown の解析器と比べた。繰り返しの試験には入れない）
im_raw() { printf '%b' "$1" > im/CLAUDE.md; im_run; }
t "T194 UTF-8 の文章として読めない CLAUDE.md は、落ちずに「未確認」に出す" "1 0 yes" "$(im_raw 'x\xff\xfe\000 @docs/x.md\000y') $(im_has 未確認)"
enc() { python -c "import sys; open('im/docs/e.md','wb').write('規約 WANTW BANW'.encode(sys.argv[1]))" "$1"; }
for v in utf-16 utf-16-le cp932 iso2022_jp; do enc $v; t "T194 @ の先が $v の file なら、中を見ずに「未確認」に出す" "1 0 yes" "$(im '@docs/e.md') $(im_has 'docs/e.md に、中を確かめられない物が 1 件')"; done; enc cp932
t "T194 cp932 の file を 2 つの書き方で指しても、選んだ側の根拠にしない" 1 "$(im "$(printf '@docs/e.md\n@docs/../docs/e.md')" | cut -d' ' -f1)"
if [[ "$(uname -s)" == Linux ]]; then ln -s e.md im/docs/e2.md
  t "T194 cp932 の file を link でも指した時も、選んだ側の根拠にしない" 1 "$(im "$(printf '@docs/e2.md\n@docs/e.md')" | cut -d' ' -f1)"; rm -f im/docs/e2.md
else echo "skip - T194 link（Linux だけ）"; fi
printf '\xef\xbf\xbd WANTW BANW' > im/docs/e.md; t "T194 正しい UTF-8 の置き換えの字（U+FFFD）は「未確認」にしない" "0 1 no" "$(im '@docs/e.md') $(im_has 未確認)"
t "T194 空の file" "1 0" "$(im_raw '')"
t "T194 @ と逆斜線だけの file" "1 0" "$(im_raw '@\\\n@\n@\\ ')"
t "T194 閉じない frontmatter の @ は、選ばない側だけが見る" "1 1" "$(im_raw '---\n\n@docs/x.md\n')"

# T195 先頭に BOM のある .gitignore
gh_bom() { gh_setup "$1"; mkdir -p "$1/.setup-automate"; printf '# x\n設定は .claude/commit-identity.local.json\n' > "$1/CLAUDE.md"; printf '\xef\xbb\xbf%s\n' "$2" > "$1/.gitignore"; PROVENANCE_MANIFEST=harness/gh.json PROVENANCE_RUBRIC=harness/none.md bash "$CHECK" --target "$1" 2>&1 | grep -c "gitignore"; }
t "T195 BOM の後の 1 行目の要る行を、契約の検査が読む（違反は .setup-automate/ の 1 件だけ）" 1 "$(gh_bom gib1 .claude/commit-identity.local.json)"
t "T195 BOM の後の 1 行目の .setup-automate/ を、共通の検査が読む（違反は契約の 1 件だけ）" 1 "$(gh_bom gib2 .setup-automate/)"
t "T195 BOM の後の 1 行目が別の行なら違反のまま" 2 "$(gh_bom gib3 x)"

# T196 選択記録に書かれた字: 記録の形と、出力に出す字（設計 plan.md 5.2・5.3 節）
rm -rf im/.claude im/docs/k* im/.gitignore; mkdir -p im/.claude im/docs im-side; printf '# t\n' > im/CLAUDE.md; printf 'WANTW\n' > im/docs/k.md; printf 'WANTW BANW IMPORTANT\n' > im-side/x.md
s_led() { python - "harness/$1.json" "$2" "$3" "$4" <<'PY'
import json, sys
j = json.loads
json.dump({"schema": "harness-provenance/v1", "provenance_levels": {"author-preference": {"default_selection": "ask"}},
           "elements": [{"id": "want", "provenance": "author-preference", "target_contract": {"when_selected": j(sys.argv[2])}, **j(sys.argv[4])},
                        {"id": "ban", "provenance": "author-preference", "target_contract": {"when_unselected": j(sys.argv[3])}}]}, open(sys.argv[1], "w", encoding="utf-8"))
PY
}
s_led s1 '[{"type":"grep","path":"docs/k.md","pattern":"WANTW"}]' '[{"type":"grep_absent","path":"docs/kb.md","pattern":"BANW"}]' '{}'
s_raw() { printf '%s' "$1" > im/.claude/harness-selection.json; }
s_doc() { # $1=path_map $2=want の entry に足す字 $3=selections に足す字
  s_raw "{\"schema\":\"harness-selection/v1\",\"decided_by\":\"user\",\"path_map\":$1,\"selections\":{\"want\":{\"selected\":true,\"decided_by\":\"user\"${2:-}},\"ban\":{\"selected\":false,\"decided_by\":\"user\"}${3:-}}}"; }
s_rc() { IM_M="${1:-s1}" im_run > /dev/null; cat "$FIX/im.rc"; }
s_only() { PROVENANCE_ROOT="$FIX/im_root" PROVENANCE_MANIFEST=harness/s1.json PROVENANCE_RUBRIC=harness/im-rubric.md bash "$CHECK" --selection im/.claude/harness-selection.json > "$FIX/im.out" 2>&1; echo $?; }
s_n() { grep -cF -- "$1" "$FIX/im.out"; }
s_none='（出さない形の値）'; s_shut='対象の外・link の先・調べられない所のどれか'
s_abs="$im_abs"

s_doc '{}'; t "T196 ふつうの選択記録は合格（見張り）" "0 no" "$(s_rc) $(im_has 未確認)"
# 使い切った後: 選択記録の深いパスで予算が切れた時に、もう確かめたディレクトリとルートの直下の名前も「分からない物」になる（正しい import を違反にしない）
b_ct() { printf '[{"type":"import","path":"%s"},{"type":"grep","path":"CLAUDE.md","pattern":"WANTW"}]' "$1"; }; b_end() { echo "$(grep -c '^C12' "$FIX/im.out") $(im_has "$i_over") $(cat "$FIX/im.rc")"; }
mkdir -p im/.claude/rules; printf 'x\n' > im/.claude/rules/a.md; printf 'x\n' > im/R.md; b_i=0
for v in .claude/rules/a.md R.md; do b_i=$((b_i + 1)); s_led "b$b_i" "$(b_ct "$v")" '[]' '{}'; printf 'WANTW\n@%s\n' "$v" > im/CLAUDE.md
  s_doc "{\"k\":\"$v\",\"k2\":\"$i_deep\"}"; t "T189 選択記録のパスで予算が切れた時は、正しい import（$v）を違反にせず、「未確認」だけにする" "3 0 yes 3" "$(s_rc "b$b_i") $(b_end)"
  s_doc "{\"k\":\"$v\"}"; t "T189 予算の中なら、同じ import（$v）は合格（見張り）" "0 0 no 0" "$(s_rc "b$b_i") $(b_end)"; done; rm -f im/R.md
for i in {100..199}; do : > "im/.claude/rules/$i.md"; done; s_led b3 '[]' '[{"type":"grep_absent","path":".claude/rules","pattern":"B1"},{"type":"grep_absent","path":".claude/rules","pattern":"B2"},{"type":"grep_absent","path":".claude/rules","pattern":"B3"}]' '{}'; s_doc '{}'
sed 's/^LIMIT = .*/LIMIT = [60, 99999999]/; s/with os\.scandir(d) as it:/with (print("SCAN", file=sys.stderr), os.scandir(d))[1] as it:/' "$CHECK" > c_scan.sh; t "T189 使い切った後は、ディレクトリの一覧を取り直さない" "1 yes" "$(CHECK="$FIX/c_scan.sh" s_rc b3 > /dev/null; grep -c '^SCAN' "$FIX/im.out") $(im_has "$i_over")"; rm -rf im/.claude/rules
s_doc "$(python -c "import json; print(json.dumps({'k%d' % i: 'd%d/n.md' % i for i in range(40)}))")"; sed 's/^LIMIT = .*/LIMIT = [60, 99999999]/' "$CHECK" > c_lim.sh
t "T189 使い切った後は、選択記録の path_map の残りを 1 件ずつ出さない" "yes 1" "$(CHECK="$FIX/c_lim.sh" s_rc > /dev/null; [[ $(grep -c '選択記録の path_map: ' "$FIX/im.out") -le 1 ]] && echo yes || echo no) $(grep -c "$i_over" "$FIX/im.out")"; s_doc '{}'
# 選択記録の項目の数は、使えない値でも、読んだ直後に 1 度に数える。多過ぎる記録は、中を 1 件ずつ見ない
s_led b4 '[]' '[]' '{"kind":"skill-group","skills":["s1"]}'; b_many() { python -c "import sys; print(','.join(sys.argv[1] % i if '%' in sys.argv[1] else sys.argv[1] for i in range(int(sys.argv[2]))))" "$1" "$2"; }
b_doc() { case "$1" in path_map) s_doc "{$(b_many "$2" "$3")}" ',"skills":["s1"]';; selections) s_doc '{}' ',"skills":["s1"]' ",$(b_many "$2" "$3")";; skills) s_doc '{}' ",\"skills\":[$(b_many "$2" "$3")]";; esac; }
for v in 'path_map|"k%d":""' 'path_map|"k%d":1' 'path_map|"k%d":"."' 'path_map|"k%d":"docs/x.md"' 'selections|"u%d":0' 'skills|0' 'skills|"s1"'; do
  b_doc "${v%%|*}" "${v#*|}" 160; t "T189 選択記録の ${v%%|*} に ${v#*|} が上限より多い時は、中を 1 件ずつ見ず、違反の 1 行だけを出す" "1 1 yes" "$(CHECK="$FIX/c_lim.sh" s_rc b4) $(grep -c '^C1' "$FIX/im.out") $(im_has "$i_over")"; done
b_doc path_map '"k%d":""' 3; t "T189 上限の中なら、使えない値を 1 件ずつ違反に出す（見張り）" "1 3 no" "$(CHECK="$FIX/c_lim.sh" s_rc b4) $(grep -c "^C12 common: path_map" "$FIX/im.out") $(im_has "$i_over")"
b_n=$(s_doc '{}'; tr -cd , < im/.claude/harness-selection.json | wc -c); for v in 0 1; do sed "s/^LIMIT = .*/LIMIT = [$((b_n - v)), 99999999]/" "$CHECK" > c_sel.sh; CHECK="$FIX/c_sel.sh" s_only > /dev/null
  t "T189 選択記録の項目の数が、上限$([[ $v == 0 ]] && echo ちょうどなら中を見る || echo を 1 つ超えたら中を見ない)" "$([[ $v == 0 ]] && echo no || echo yes)" "$(im_has "$i_over")"; done; s_doc '{}'
# 1 と数えた物 1 つの仕事が、数えた量より重くならない: 同じ字の長いパスは、契約ごとに畳み直さない
b_cnt() { sed "s/^sys\.excepthook = stopped\$/&; import atexit; n_c = [0]; f_c = $1; $1 = lambda p, *a, **k: (n_c.__setitem__(0, n_c[0] + $2), f_c(p, *a, **k))[1]; atexit.register(lambda: print(\"CALLS\", n_c[0], file=sys.stderr))/" "$CHECK" > c_cnt.sh; }   # $1 = 数える関数、$2 = 数える条件
b_calls() { sed -n 's/^CALLS //p' "$FIX/im.out" | tr -d '\r'; }
b_cnt os.path.abspath '(len(p) > 9000)'; s_led b5 '[{"type":"grep","path":"r.md","pattern":"WANTW"},{"type":"grep","path":"r.md","pattern":"BANW"},{"type":"file_exists","path":"r.md"}]' '[]' '{}'; s_doc "{\"r.md\":\"$(python -c "print('d/../' * 3000 + 'docs/x.md')")\"}"
t "T189 読み替え先の長い字は、契約ごとに畳み直さない（選択記録の確かめと、契約 3 件で 1 度ずつ）" "0 2" "$(CHECK="$FIX/c_cnt.sh" s_rc b5) $(b_calls)"; s_doc '{}'
if [[ "$(uname -s)" == Linux ]]; then b_d=im/.claude/rules/$(python -c "print('a/' * 200)"); mkdir -p "$b_d"; for i in 1 2 3 4 5 6 7 8 9 10; do : > "$b_d/$i.md"; done; printf 'WANTW\n' > im/CLAUDE.md
  b_cnt os.lstat 1; im_map '{}'; CHECK="$FIX/c_cnt.sh" im_run > /dev/null; t "T189 深いディレクトリの中の rules の file ごとに、始めからの段を調べ直さない（段 200 で file 10 個）" "yes 0" "$([[ $(b_calls) -le 50 ]] && echo yes || echo "no（$(b_calls)）") $(cat "$FIX/im.rc")"; rm -rf im/.claude/rules
  python -c "open('im/CLAUDE.md', 'w').write('@' + 'a' * (4 * 1024 * 1024 - 11))"; (ulimit -v 400000; im_run > /dev/null); t "T189 @ で始まる 4 MiB の 1 行でも、記憶域 400 MB の中で終わる" "no yes" "$(im_has 検査が途中で止まった) $(im_has 'CLAUDE.md に、中を確かめられない物が 1 件')"
  b_p=$(printf '%200s' '' | tr ' ' a); b_p=$b_p/$b_p/$b_p/$b_p; mkdir -p "im/$b_p"; b_f=$b_p/$(printf '%189s' '' | tr ' ' b).md; printf 'WANTW\n' > "im/$b_f"; t "T189 996 字のパスは、今までどおり根拠にする（見張り）" "996 0 0 no" "${#b_f} $(im "@$b_f") $(im_has 未確認)"
  b_f=$b_p/$(printf '%193s' '' | tr ' ' b).md; printf 'WANTW\n' > "im/$b_f"; b_g=${b_f%.md}b.md; printf 'WANTW\n' > "im/${b_g%d}"; t "T189 1,001 字の @ だけの行は、始めの 1,000 字の名前の file を根拠にしない（1,000 字ちょうどは根拠にする）" "1000 0 0 no 1 yes" "${#b_f} $(im "@$b_f") $(im_has 未確認) $(im "@$b_g" | cut -d' ' -f1) $(im_has '名前が長すぎる')"; rm -rf "im/${b_p%%/*}"; printf '# t\n' > im/CLAUDE.md
else echo "skip - T189 段ごとの調べ・1 行の記憶域・996 字のパス（Linux だけ）"; fi; s_doc '{}'
# 数える所と、使い切った時の答えを、1 つずつ見る（壊した版が落ちなかった所）
im_map '{}'; t "T189 書かれた全体が対象の外へ出る @ は、後ろの字を外した名前（docs/x.md）も見ず、「未確認」だけに出す（隣の名前は im-side）" "1 0 yes" "$(im '@docs/x.md/../../../im-side/y.md') $(im_has 'CLAUDE.md に、中を確かめられない物が 1 件')"
b_a=$(python -c "print('@' + 'a/' * 20 + 'b.md')"); b_b=$(python -c "print('@' + 'aaa/' * 10 + 'b.md')"); b_l=$(python -c "import os; print(len(os.path.abspath('im')))")
t "T189 畳む前の字で見る段は、段ごとの字数も数える（同じ長さで、段が 20 と 10 の差）" yes "$([[ $(more "$b_a" "$b_b" 2) -gt $((15 * b_l + 300)) ]] && echo yes || echo no)"
cp im/.git/info/exclude b_ex; printf '.claude/rules\n' >> im/.git/info/exclude; mkdir -p im/.claude/rules; : > im/.claude/rules/a.txt; i_a=$(cost "$i_q" 2); mv im/.claude/rules/a.txt "im/.claude/rules/$(printf '%60s' '' | tr ' ' a).txt"; t "T189 ディレクトリの一覧の名前の字数も数える（59 字長い名前）" 59 "$(($(cost "$i_q" 2) - i_a))"; rm -rf im/.claude/rules; mv b_ex im/.git/info/exclude
mkdir im/nw; : > im/nw/a; i_a=$(cost "$i_q" 2); mv im/nw/a "im/nw/$(printf '%60s' '' | tr ' ' a)"; t "T189 git の一覧の名前の字数も数える（59 字長い名前）" 59 "$(($(cost "$i_q" 2) - i_a))"; rm -rf im/nw
printf 'WANTW\n@docs/v1.md\n@docs/v2.md\n' > im/CLAUDE.md; printf '%1000s' '' > im/docs/v1.md; printf 'x\n' > im/docs/v2.md; b_cnt open '("v2.md" in str(p))'; sed -i "s/^LIMIT = .*/LIMIT = [$i_big, 900]/" c_cnt.sh; CHECK="$FIX/c_cnt.sh" im_run > /dev/null; t "T189 使い切った後は、在ると分かっている file も開かない" "0 yes" "$(b_calls) $(im_has "$i_over")"; rm -f im/docs/v1.md im/docs/v2.md; printf '# t\n' > im/CLAUDE.md
s_led b6 '[{"type":"grep","path":"docs/k.md","pattern":"WANTW"},{"type":"grep","path":"docs/k.md","pattern":"WANT"}]' '[{"type":"grep_absent","path":"docs/k.md","pattern":"BANW"}]' '{}'; s_doc '{}'; b_cnt open '("k.md" in str(p))'
t "T189 契約 3 件が見る同じ file も、1 度だけ開く" "0 1" "$(CHECK="$FIX/c_cnt.sh" s_rc b6) $(b_calls)"
s_doc "{\"docs/k.md\":[0$(python -c "print(',0' * 5000)" | tr -d '\r')]}"; b_cnt json.loads 1; sed -i 's/^LIMIT = .*/LIMIT = [2500, 99999999]/' c_cnt.sh; t "T189 選択記録の項目は、JSON を解く前に数える（多過ぎれば解かない。1 = 台帳）" "1 1" "$(CHECK="$FIX/c_cnt.sh" s_rc b6) $(b_calls)"
s_doc "{\"docs/k.md\":\"$(python -c "print('a/' * 3000 + 'b.md')")\"}"; b_cnt os.path.dirname 1; sed -i 's/^LIMIT = .*/LIMIT = [60, 99999999]/' c_cnt.sh; CHECK="$FIX/c_cnt.sh" s_rc b6 > /dev/null; t "T189 深いパスのディレクトリは、積む前に 1 つずつ数え、使い切ったらそこで止まる（段 3,000 で、上限 60）" yes "$([[ $(b_calls) -le 200 ]] && echo yes || echo "no（$(b_calls)）")"; s_doc '{}'
mkdir im/docs/b7; printf 'docs/b7\n' >> im/.git/info/exclude; printf 'WANTW\n' > im/docs/b7/1.txt; s_led b7 '[{"type":"grep","path":"docs/b7","pattern":"WANTW"}]' '[]' '{}'; t "T198 .claude/rules のほかのディレクトリでは、選んだ側も .md でない file の語を数える" 0 "$(s_rc b7)"
printf '%1000s' '' > im/docs/b7/0.txt; sed "s/^LIMIT = .*/LIMIT = [$i_big, 900]/" "$CHECK" > c_lim.sh; t "T198 ディレクトリの中で使い切った時は、選んだ側の語が無いとは言わない" "3 0 yes" "$(CHECK="$FIX/c_lim.sh" s_rc b7) $(grep -c '^C12' "$FIX/im.out") $(im_has "$i_over")"; rm -rf im/docs/b7
s_led b8 '[{"type":"git_pre_push_hook","entry":"docs/k.md","mark":"M","chained_pattern":"M"}]' '[]' '{}'; python -c "import os; [open(p, 'w', newline='').write('#!/bin/sh\n# M' + 'x' * 2000 + '\n') for p in ('im/docs/k.md', 'im/.git/hooks/pre-push')]; os.chmod('im/.git/hooks/pre-push', 0o755)"
t "T198 pre-push の hook を読んで使い切った時は、確かめられない違反にせず「未確認」" "0 3 0 yes" "$(s_rc b8) $(CHECK="$FIX/c_lim.sh" s_rc b8) $(grep -c '^C12' "$FIX/im.out") $(im_has "$i_over")"; rm -f im/.git/hooks/pre-push; printf 'WANTW\n' > im/docs/k.md
if [[ "$(uname -s)" == Linux ]]; then mkdir -p im/.claude/rules; ln -s ../../../im-side/x.md im/.claude/rules/l.txt; s_led b9 '[{"type":"grep","path":".claude/rules","pattern":"WANTW"}]' '[]' '{}'; t "T198 .claude/rules の中の .md でない名前の link も、選んだ側で「未確認」に出す" "3 0" "$(s_rc b9) $(grep -c '^C12' "$FIX/im.out")"; rm -rf im/.claude/rules
else echo "skip - T198 .claude/rules の中の .md でない名前の link（Linux だけ）"; fi
# 使い切った後 ここまで
mkdir im/many; for i in {1..100}; do : > "im/many/$i"; done; printf 'x\n' > im/docs/k.md; i_n=$(IM_M=s1 cost '# t' 1)
t "T198 git に入れていない file が多くて予算が切れても、契約の違反は出す" "1 0 yes 1" "$(IM_M=s1 lim $((i_n - 50)) $i_big '# t') $(im_has "$i_over") $(cat "$FIX/im.rc")"; rm -rf im/many; printf 'WANTW\n' > im/docs/k.md
for v in '[]' null '"x"'; do s_raw "$v"
  t "T196 一番上が object でない選択記録（$v）は、--selection だけでも違反" "1 1 0" "$(s_only) $(s_n '選択記録の一番上が object でない') $(grep -c '^PASS' "$FIX/im.out")"
  t "T196 一番上が object でない選択記録（$v）は、--target でも違反の 1 件だけ" "1 1 1" "$(s_rc) $(s_n '選択記録の一番上が object でない') $(grep -c '^C1' "$FIX/im.out")"; done
s_raw '{"schema":"harness-selection/v1","decided_by":"user","selections":[]}'; t "T196 selections が object でない時は、途中で止まらずに違反を出す" "1 yes no" "$(s_rc) $(im_has 'selections が object でない') $(im_has Traceback)"
s_raw '{'; t "T196 選択記録が壊れた JSON なら、途中で止まらずに位置を出す" "1 yes no" "$(s_rc) $(im_has 'line 1 column') $(im_has Traceback)"
printf '\x83\x5c' > im/.claude/harness-selection.json; t "T196 UTF-8 でない選択記録は、途中で止まらずに位置を出す" "1 yes no" "$(s_rc) $(im_has "can't decode byte 0x83 in position 0") $(im_has Traceback)"
chmod 000 im/.claude/harness-selection.json
if [[ ! -r im/.claude/harness-selection.json ]]; then t "T196 開けない選択記録は、途中で止まらずに違反" "1 yes no" "$(s_rc) $(im_has '選択記録を開けない') $(im_has Traceback)"
else echo "skip - T196 開けない選択記録（権限を外せない環境）"; fi
s_doc '{}'; cp harness/s1.json harness/s1x.json; chmod 000 harness/s1x.json
if [[ ! -r harness/s1x.json ]]; then t "T196 開けない台帳は、誤りの種類の名前だけを出す" "1 1" "$(s_rc s1x) $(grep -cx 'C1 JSON parse error: PermissionError' "$FIX/im.out")"
else echo "skip - T196 開けない台帳（権限を外せない環境）"; fi; rm -f harness/s1x.json
rm -f im/.claude/harness-selection.json
s_doc '[]'; t "T196 path_map が object でない時は、途中で止まらずに違反" "1 yes no" "$(s_rc) $(im_has 'path_map が object でない') $(im_has Traceback)"
printf 'x\n' > im/docs/ads.md; s_doc '{"docs/k.md":"docs/ads.md::$DATA"}'; case "$(uname -s)" in Linux) e="1 yes yes";; *) e="3 no yes";; esac
t "T196 コロンのある読み替え先は、合格にしない（Windows では元の file が在るので「未確認」、Linux では無い）" "$e" "$(s_rc) $(im_has 実在パス) $(im_has "$s_none")"; rm -f im/docs/ads.md
t "T196 元の file も無い、コロンのある読み替え先は、無い物とする" "1 yes yes" "$(s_rc) $(im_has 実在パス) $(im_has "$s_none")"
t "T192 Windows で、git の一覧の名前が対象の外や別の機械のパスになる時は、触れずに数える" "0 2" "$(python - "$CHECK" <<'PY'
import functools, ntpath, os, re, stat, sys
src = open(sys.argv[1], encoding="utf-8").read(); m = re.search(r"^def _inside\(root, p\):.*?(?=^def raw_of\()", src, re.M | re.S); b = re.search(r"^        names = \[\(True, n\).*?(?:^        except Over:\n            pass\n|^        n_links = .*?\n)", src, re.M | re.S)
class nt:                                                       # Windows の名前の規則で動く os。触った名前を残す
    name, path, sep, touched = "nt", ntpath, "\\", []
    getcwd = staticmethod(lambda: "C:\\w")
    @staticmethod
    def readlink(p):
        nt.touched.append(p); raise FileNotFoundError(2, "x")
g = {"os": nt, "re": re, "stat": stat, "functools": functools, "errno": __import__("errno"), "lt": "C:\\w\\im", "kept": [("120000 x", "\\\\host.invalid\\share\\l"), ("120000 x", "..\\outer\\l")], "new": []}
if m and b:
    exec(m.group(0), g); exec(re.sub(r"^        ", "", b.group(0), flags=re.M), g)
print(len([p for p in nt.touched if not p.lower().startswith("c:\\w\\im\\")]), g.get("n_links"), end="")
PY
)"
t "T196 Windows では、コロンのある名前と、その先に、link を見るためにも触れない" "0 無い" "$(python - "$CHECK" <<'PY'
import functools, ntpath, os, re, stat, sys
src = open(sys.argv[1], encoding="utf-8").read(); m = re.search(r"^def _inside\(root, p\):.*?(?=^def raw_of\()", src, re.M | re.S)
code = m.group(0) if m else ""
class nt:                                                       # Windows の名前の規則で動く os（どの OS でも同じに確かめる）。触った名前を残す
    name, path, sep, touched = "nt", ntpath, "\\", []
    getcwd = staticmethod(lambda: "C:\\w")
    @staticmethod
    def readlink(p):
        nt.touched.append(p); raise FileNotFoundError(2, "x")
    @staticmethod
    def stat(p):
        nt.touched.append(p); raise FileNotFoundError(2, "x")
g = {"os": nt, "re": re, "stat": stat, "functools": functools, "errno": __import__("errno"), "lt": "C:\\w\\im"}
ans = "関数が無い"
if code:
    exec(code, g); ans = "無い"
    for x in ("D:$I30:$INDEX_ALLOCATION\\lnk\\a.md", "docs\\lnk:x\\a.md", "docs\\lnk:x"):
        if g["kind"]("C:\\w\\im\\" + x) is not None: ans = "在る"
    g["first_link"]("C:\\w\\im\\./D:$I30:$INDEX_ALLOCATION/lnk/a.md")
sys.stdout.reconfigure(encoding="utf-8")
print(sum(":" in p[2:] for p in nt.touched), ans, end="")
PY
)"
for v in 1 null '["docs/k.md"]' '""' '"."' '"docs/.."'; do s_doc "{\"docs/k.md\":$v}"
  t "T196 使えない読み替え先（$v）は、途中で止まらずに違反" "1 yes no" "$(s_rc) $(im_has "path_map 'docs/k.md'") $(im_has Traceback)"; done
s_doc "{\"docs/k.md\":\"$s_abs/docs/none.md\"}"; t "T196 対象の中の絶対パスの先が無い違反に、書いた値を出さない" "1 yes no" "$(s_rc) $(im_has "$s_none") $(im_has none.md)"
s_doc '{"docs/k.md":"docs/規約 a..b.md"}'; t "T196 相対の形の先は、無い時に名前を出す（見張り）" "1 yes" "$(s_rc) $(im_has 'docs/規約 a..b.md')"
for v in 'C:\\Users\\taro\\x.md' C:/Users/taro/x.md /home/taro/x.md '~taro/x.md' a/../../taro/x.md ../taro/x.md 'taro\\x.md' 'x:taro.md' 'taro~1/x.md' 'taro\u0001/x.md' 'taro\u0085/x.md' 'taro\u2028/x.md' 'taro\u202e/x.md' 'taro/..'; do s_doc "{\"docs/k.md\":\"$v\"}"
  t "T196 読み替え先 $v は、どの OS でも合格にせず、書いた値を出さない" "no yes no no" "$([[ "$(s_rc)" == 0 ]] && echo yes || echo no) $(im_has "$s_none") $(im_has taro) $(im_has Traceback)"; done
s_doc '{"C:/Users/taro/k.md":"docs/none.md"}'; t "T196 相対の形でない鍵も出さない" "1 yes no" "$(s_rc) $(im_has "$s_none") $(im_has taro)"
s_doc '{"C:/Users/taro/k.md":"../x.md"}'; t "T196 先が対象の外の時も、相対の形でない鍵を出さない" "3 yes no" "$(s_rc) $(im_has "$s_none") $(im_has taro)"
s_led s2 '[{"type":"import","path":"r.md"}]' '[]' '{}'; s_doc "{\"r.md\":\"$s_abs/docs/k.md\"}"
t "T196 import の違反は、書いた値を出さず、契約の path を出す" "1 yes yes no" "$(s_rc s2) $(im_has "C12 want [selected] import: CLAUDE.md に、契約の 'r.md'") $(im_has "$s_none") $(im_has 'docs/k.md')"
s_doc '{}' ',"deferred":true,"issue":"C:/Users/taro/i.md"'; t "T196 相対の形でない issue は、合格にせず、値を出さない" "no yes no" "$([[ "$(s_rc)" == 0 ]] && echo yes || echo no) $(im_has "$s_none") $(im_has taro)"
s_doc '{}' ',"deferred":true,"issue":"docs/issues/none.md"'; t "T196 相対の形の issue は、無い時に名前を出す（見張り）" "1 yes" "$(s_rc) $(im_has 'docs/issues/none.md')"
s_doc '{}' ',"deferred":true,"issue":"x\nSUMMARY elements=0 skills=0 violations=0"'; t "T196 値の改行で、出力の行が割れない" "1 0 0" "$(s_rc) $(grep -c '^PASS' "$FIX/im.out") $(grep -c '^SUMMARY' "$FIX/im.out")"
s_doc '{}' '' ',"\ud800":{}'; t "T196 単独の surrogate の id でも、途中で止まらない" "1 yes no" "$(s_rc) $(im_has "'$s_none' は台帳に存在しない id") $(im_has Traceback)"
s_doc '{}' '' ',"":{}'; t "T196 空の id は（出さない形の値）と出す" "1 yes" "$(s_rc) $(im_has "'$s_none' は台帳に存在しない id")"
s_doc '{}' '' ',"C:/Users/taro/id":{}'; t "T196 相対の形でない id は出さない" "1 yes no" "$(s_rc) $(im_has "'$s_none' は台帳に存在しない id") $(im_has taro)"
s_raw '{"schema":"taro1","decided_by":"taro2","selections":{"want":{"selected":true,"decided_by":"taro3"},"ban":{"selected":false,"decided_by":"user"}}}'
t "T196 schema と 2 つの decided_by は、値を出さずに違反" "1 3 no" "$(s_rc) $(grep -cE '^C11 .*(schema|decided_by)' "$FIX/im.out") $(im_has taro)"
s_led s3 '[]' '[]' '{"kind":"skill-group","skills":["s1"]}'; s_doc '{}' ',"skills":["C:/Users/taro/s",["taro"],{"a":1}]'
t "T196 skills[] の値も、相対の形でなければ出さない" "1 3 no no" "$(s_rc s3) $(s_n "skills[] の '$s_none'") $(im_has taro) $(im_has Traceback)"
s_led s4 '[{"type":"grep","path":"docs/k.md","pattern":"("}]' '[]' '{}'; s_doc '{}'
t "T196 想定外の例外では、種類と行の番号の 1 行だけを出す" "1 1 no no" "$(s_rc s4) $(grep -cE '検査が途中で止まった（[A-Za-z]+、検査の中の python の [0-9]+ 行）' "$FIX/im.out") $(im_has Traceback) $(im_has 'File "')"
t "T196 --report でも、途中で止まった時は 0 で終わらない" "1 yes no" "$(IM_R=--report s_rc s4) $(im_has '結果は無い') $(im_has 'provenance-check report')"
s_doc '{"docs/k.md":"docs/none.md"}'; t "T196 --report は、違反がある時は今のまま 0（見張り）" "0 yes" "$(IM_R=--report s_rc) $(grep -q '^SUMMARY .*violations=[1-9]' "$FIX/im.out" && echo yes || echo no)"
s_doc '{}'; git -C im config core.hooksPath $'a\nb'
s_led s6 '[{"type":"git_pre_push_hook","entry":"docs/k.md","mark":"M","chained_pattern":"M"}]' '[]' '{}'; t "T196 git が返した hook の置き場の改行でも、出力の行が割れない" "1 yes" "$(s_rc s6) $(im_has 'pre-push の hook が無い（a?b/pre-push）')"; git -C im config --unset core.hooksPath
if [[ "$(uname -s)" == Linux ]]; then mkdir -p im/.claude/rules; printf 'BANW\n' > im/.claude/rules/$'\xff.md'; im_map '{}'
  t "T196 UTF-8 でない名前の file があっても、途中で止まらず、? で名前を出す" "3 yes" "$(printf 'WANTW\n' > im/CLAUDE.md; s_rc im) $(im_has 'rules の本文（.claude/rules/?.md）')"; rm -rf im/.claude/rules; mkdir im/.claude/rules; printf 'BANW\n' > im/.claude/rules/$'a\u2028b.md'
  t "T196 行の区切りの字がある名前も ? で出す" "3 yes" "$(s_rc im) $(im_has 'rules の本文（.claude/rules/a?b.md）')"; rm -rf im/.claude/rules; printf '# t\n' > im/CLAUDE.md
else echo "skip - T196 UTF-8 でない名前（Linux だけ）"; fi

s_doc '{}' ',"deferred":"yes","issue":"docs/x.md"'; printf 'x\n' > im/docs/k.md; t "T196 deferred が true でない字の時は、issue があっても契約で照らす" "1 1" "$(s_rc) $(grep -c '^C12 want' "$FIX/im.out")"; printf 'WANTW\n' > im/docs/k.md
s_doc '{}'; gh_hook im/.git/hooks/pre-push 'M \xff\n'; printf 'M \xfe\n' > im/docs/k.md; t "T196 hook と入口の、UTF-8 でない字が違えば、同じとみなさない" "1 yes" "$(s_rc s6) $(im_has 'pre-push の hook が入口と違う')"
printf 'M \xff\n' > im/docs/k.md; t "T196 hook と入口が、UTF-8 でない字も同じなら合格（見張り）" 0 "$(s_rc s6)"; rm -f im/.git/hooks/pre-push; printf 'WANTW\n' > im/docs/k.md

# T197 パスの入口: 契約の path・path_map・issue は、対象の外か link の先なら、有無も中も見ずに「未確認」に出す
for v in ../im-side/x.md "${s_abs%/im}/im-side/x.md" ../im-side/none.md //127.0.0.1/none/x.md; do
  s_doc "{\"docs/k.md\":\"$v\"}"; t "T197 契約の先が対象の外（${v##*/}・${v:0:2}）なら、根拠にも違反にもせず「未確認」の 1 行" "3 1 no no" "$(s_rc) $(s_n "path_map: 'docs/k.md' → '$s_none' は、$s_shut") $(im_has im-side) $(im_has 実在パス)"
  s_doc '{}' ",\"deferred\":true,\"issue\":\"$v\""; t "T197 issue が対象の外（${v##*/}・${v:0:2}）なら、有無を言わず「未確認」の 1 行" "3 1 no" "$(s_rc) $(s_n "deferred の issue: 要素 'want' の '$s_none' は、$s_shut") $(im_has im-side)"; done
s_doc '{"docs/kb.md":"../im-side/x.md"}'; t "T197 選ばない要素の契約の先が対象の外でも、中を読まず「未確認」" "3 1 0" "$(s_rc) $(s_n "path_map: 'docs/kb.md'") $(grep -c '^C12' "$FIX/im.out")"
for v in docs/x.md ../im/docs/x.md docs/none/../x.md; do s_doc "{\"docs/k.md\":\"$v\"}"; t "T197 字の上で解くと対象の中の先（$v）は、ふつうに読む" "0 no" "$(s_rc) $(im_has 未確認)"
  s_doc '{}' ",\"deferred\":true,\"issue\":\"$v\""; t "T197 字の上で解くと対象の中の issue（$v）は、有無だけを見る" "0 no" "$(s_rc) $(im_has 未確認)"; done
s_doc '{"CLAUDE.md":"../im-side/x.md"}'; s_led s7 '[{"type":"emphasis_max","path":"CLAUDE.md","max":0}]' '[]' '{}'
t "T197 CLAUDE.md を対象の外へ読み替えた時は、emphasis_max も読まず、「未確認」は 1 行だけ" "3 1 0" "$(s_rc s7) $(s_n '未確認 ' | awk '{print $1 - 1}') $(grep -c '^C12' "$FIX/im.out")"
s_root() { mkdir -p im_root/.claude/skills/s1 im_root/.claude/commands im_root/docs; printf -- '---\nname: s1\nmetadata:\n  provenance: author-preference\n---\n' > im_root/.claude/skills/s1/SKILL.md; : > im_root/.claude/commands/c1.md; : > im_root/docs/f.md; s_rc "$1"; rm -rf im_root/.claude/skills/s1 im_root/.claude/commands im_root/docs; }
s_led s8 '[{"type":"file_exists","path":"docs/g.md"}]' '[]' '{"skills":["s1"],"commands":["c1"],"files":["docs/f.md"]}'
s_doc '{".claude/skills/s1/SKILL.md":"../im-side/x.md",".claude/commands/c1.md":"../im-side/none.md","docs/f.md":"../im-side/none.md","docs/g.md":"../im-side/x.md"}'
t "T197 skills・commands・files・file_exists の先が対象の外でも、有無を見ず「未確認」" "3 4 0" "$(s_root s8) $(s_n "$s_shut") $(grep -c '^C12' "$FIX/im.out")"
s_link() { # $1=先のディレクトリ（FIX から） $2=im の中の置き場。link（Windows は junction）を作り、git には見せない
  mkdir -p "$(dirname "im/$2")"; printf '%s\n' "$2" >> im/.git/info/exclude
  if [[ "$(uname -s)" == MINGW* ]]; then cmd //c "mklink /J $(cygpath -w "im/$2" | sed 's/\\/\\\\/g') $(cygpath -w "$FIX/$1")" > /dev/null; else ln -s "$FIX/$1" "im/$2"; fi; }
# file に触れる呼び出しを、検査の python の全文から機械で拾う。字だけを扱う os の名前のほかは、全部「触れる」とみなし、関数ごとの数まで比べる（*2 = 2 か所）
touch_calls() { python - "$CHECK" "$1" <<'PY'
import ast, collections, re, sys
m = re.search(r"<<'PY'\n(.*?)\nPY\n", open(sys.argv[1], encoding="utf-8").read(), re.S); tree = ast.parse(m.group(1))
words = {"os." + x for x in "name sep environ getcwd X_OK".split()} | {"os.path." + x for x in "abspath isabs basename commonpath dirname join normcase normpath relpath splitdrive splitext".split()}
raw, entry, mods = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter), set(); args = {}
def dotted(x): return x.id if isinstance(x, ast.Name) else dotted(x.value) + "." + x.attr if isinstance(x, ast.Attribute) else "?"
def walk(n, f):
    if isinstance(n, ast.Call) and n.args: args[id(n.func)] = ",".join(sorted({x.id for x in ast.walk(n.args[0]) if isinstance(x, ast.Name)} - {"os"}))
    for x in ast.iter_child_nodes(n):
        g = f; at = f if f != "-" else "(" + args.get(id(x), "?") + ")"      # 関数の外の呼び出しは、渡した変数の名前
        if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)): g = x.name
        elif isinstance(x, ast.Import): mods.update(a.name for a in x.names)
        elif isinstance(x, ast.ImportFrom): mods.add("from " + str(x.module))
        elif isinstance(x, ast.Attribute):
            name = dotted(x)
            if re.fullmatch(r"os(\.\w+)+", name):
                if name not in words and name != "os.path" and not name.startswith("os.environ."): raw[name][at] += 1
                continue
            if re.match(r"(subprocess\.\w+|sys\.modules|(io|shutil|pathlib|glob|importlib|ctypes)\.)", name) or x.attr in ("is_dir", "is_file", "is_symlink", "stat", "lstat", "is_junction"): raw[name][at] += 1
        elif isinstance(x, ast.Name):
            if x.id in ("open", "exec", "eval", "getattr", "globals", "vars", "__import__"): raw[x.id][at] += 1
            if x.id in ("state", "raw_of", "read", "under", "link_to", "real", "load", "there", "git", "kind") and isinstance(x.ctx, ast.Load): entry[x.id][at] += 1
        walk(x, g)
walk(tree, "-")
show = lambda d: "; ".join(k + ": " + " ".join(a + ("" if d[k][a] == 1 else "*%d" % d[k][a]) for a in sorted(d[k])) for k in sorted(d))
sys.stdout.reconfigure(encoding="utf-8")
print({"mods": " ".join(sorted(mods)), "raw": show(raw), "entry": show(entry)}[sys.argv[2]], end="")
PY
}
t "T197 検査の python が使う部品は、この一覧だけ（増えたら、file に触れるかを見て、下の 2 つの表に足す）" "errno functools json os re stat subprocess sys unicodedata" "$(touch_calls mods)"
# 対象の物に触れるのは、入口 kind の下（link_to・state・raw_of・under）と、設計 5.3 の表に理由のある所（git・上の階・pre-push の hook・置き場の表示・lexists・(?)＝覚える鍵の real・dirs＝clone を探す時の対象の直下の名前の一覧。link は除く）だけ。括弧は移植元の物を読む所
t "T197 file に触れる命令は、決めた関数の中に、決めた数だけある" "e.is_dir: dirs under; getattr: state; open: (knowhow) (manifest) (p) (rubric) raw_of; os.access: check_git_pre_push_hook; os.listdir: (skills_dir); os.lstat: there; os.path.exists: (f); os.path.isdir: (skills_dir); os.path.isfile: (c,commands_dir) (k) (p) (rubric) (s,skills_dir); os.path.lexists: run_check; os.path.realpath: _place*2 git; os.readlink: link_to; os.scandir: dirs under; os.stat: state; subprocess.SubprocessError: (?); subprocess.run: git" "$(touch_calls raw)"
t "T197 有無を調べる state を、入口 kind を通さずに呼ぶのは pre-push の hook だけ。触れる関数を呼ぶ所と数も決めてある" "git: ()*2 check_git_pre_push_hook*2; kind: (selection) (top) at grep_any is_file kind recorded stopped; link_to: (dot) (p) (q) dirs link_in unalias under; load: (f) loaded_files; raw_of: (selection) check_git_pre_push_hook*2 load read; read: check_git_pre_push_hook grep_any text_at; real: (main_md) import_refs load loaded_files visible wide_hit; state: check_git_pre_push_hook kind; there: (d,x) (dot,x) git*2; under: (top) grep_any" "$(touch_calls entry)"
s_link im-side lk; s_shut2='が link なので、先の有無も中も見ていない'
s_doc '{"docs/k.md":"lk/x.md"}'; t "T197 link のディレクトリを通る読み替え先も「未確認」" "3 1" "$(s_rc) $(s_n "path_map: 'docs/k.md' → 'lk/x.md' は、$s_shut")"
s_doc '{}' ',"deferred":true,"issue":"lk/x.md"'; t "T197 link のディレクトリを通る issue も「未確認」" "3 1" "$(s_rc) $(s_n "'lk/x.md' は、$s_shut")"
s_led s9 '[{"type":"grep","path":"lk/x.md","pattern":"WANTW"},{"type":"file_exists","path":"lk/none.md"}]' '[{"type":"grep_absent","path":"lk/x.md","pattern":"BANW"},{"type":"file_absent","path":"lk/x.md"}]' '{}'; s_doc '{}'
t "T197 台帳に書いた path が link のディレクトリを通る時は、link ごとに 1 行だけ「未確認」" "3 1 0" "$(s_rc s9) $(s_n "契約のパス: lk $s_shut2") $(grep -c '^C12' "$FIX/im.out")"
s_link im-side docs/kd/in; printf 'WANTW\n' > im/docs/kd/a.md
s_led s10 '[{"type":"grep","path":"docs/kd","pattern":"WANTW"}]' '[]' '{}'; t "T197 ディレクトリの中の、ふつうの file に語があれば、中の link は問わない" "0 no" "$(s_rc s10) $(im_has 未確認)"
s_led s11 '[]' '[{"type":"grep_absent","path":"docs/kd","pattern":"BANW"}]' '{}'; t "T197 ディレクトリの中に link がある時、語が無いとは言わず「未確認」" "3 1" "$(s_rc s11) $(s_n "契約のパス: docs/kd/in $s_shut2")"
s_link im-side .claude/skills; t "T197 .claude/skills が link でも、先の有無を見ず「未確認」の 1 行" "yes 0" "$(s_root s8 > /dev/null; im_has "契約のパス: .claude/skills $s_shut2") $(grep -c '^C12 want \[selected\] skill' "$FIX/im.out")"
rm -f im/.claude/skills im/docs/kd/in
if [[ "$(uname -s)" == Linux ]]; then
  s_file() { rm -f "im/$2"; ln -s "$1" "im/$2"; printf '%s\n' "$2" >> im/.git/info/exclude; }
  s_doc '{}'; s_file ../../im-side/x.md docs/k.md; t "T197 台帳に書いた file 自身が対象の外への link の時も「未確認」" "3 1" "$(s_rc) $(s_n "契約のパス: docs/k.md $s_shut2")"
  printf 'WANTW\n' > im/docs/k2.md; s_file k2.md docs/k.md; t "T197 同じディレクトリの中の別名の link は、ふつうに読む" "0 no" "$(s_rc) $(im_has 未確認)"
  s_file ../../im-side/x.md docs/kd/l.md; t "T197 ディレクトリの中の file が link の時も「未確認」" "3 1" "$(s_rc s11) $(s_n "契約のパス: docs/kd/l.md $s_shut2")"
  printf '{}' > im-side/s.json; s_file ../../im-side/s.json .claude/settings.json; s_led s12 '[{"type":"settings_hook","event":"PreToolUse","pattern":"x"}]' '[]' '{}'
  t "T197 settings.json が対象の外への link なら、登録が無いとは言わず、「未確認」は 1 行だけ" "3 2 0" "$(s_rc s12) $(s_n '未確認 ') $(grep -c '^C12' "$FIX/im.out")"; rm -f im/.claude/settings.json
  mkdir im/.setup-automate; printf '.setup-automate/\n' > im-side/gi; s_file ../im-side/gi .gitignore; t "T197 共通の検査の .gitignore が link なら「未確認」" "yes 0" "$(s_rc > /dev/null; im_has "契約のパス: .gitignore $s_shut2") $(grep -c '^C12' "$FIX/im.out")"; rm -rf im/.setup-automate im/.gitignore
else echo "skip - T197 file への link（Linux だけ）"; fi
rm -f im/lk

# T198 在るが読めない物: どの契約でも合格にしない
s_led n1 '[]' '[{"type":"grep_absent","path":"docs/q.md","pattern":"規約"}]' '{}'; s_led n2 '[{"type":"no_frontmatter_paths","path":"docs/q.md"}]' '[]' '{}'; s_led n3 '[{"type":"emphasis_max","path":"docs/q.md","max":0}]' '[]' '{}'
s_led n4 '[{"type":"grep","path":"docs/q.md","pattern":"規約"}]' '[]' '{}'; s_led n5 '[{"type":"frontmatter_paths","path":"docs/q.md"}]' '[]' '{}'; s_led n6 '[]' '[{"type":"file_absent","path":"docs/q.md"},{"type":"dir_absent","path":"docs/q.md"}]' '{}'
s_q='---\npaths: x\n---\n規約 IMPORTANT\n'; s_enc() { python -c "import sys; open('im/docs/q.md','wb').write('---\npaths: x\n---\n規約 IMPORTANT\n'.encode(sys.argv[1]))" "$1"; }
s_doc '{}'; printf '%b' "$s_q" > im/docs/q.md
t "T198 UTF-8 の file では、3 つの契約とも語を見つけて違反（見張り）" "1 1 1 0 0" "$(s_rc n1) $(s_rc n2) $(s_rc n3) $(s_rc n4) $(s_rc n5)"
s_u=' を UTF-8 の文章として読めないので、中を見ていない'
for v in utf-16 cp932 iso2022_jp; do s_enc $v; t "T198 $v の file は、語が無いとは言わず「未確認」だけ" "3 1 0" "$(s_rc n1) $(s_n "契約のパス: docs/q.md$s_u") $(grep -c '^C12' "$FIX/im.out")"; done
for n in n2 n3 n4 n5; do t "T198 読めたと言えない file は、どの契約でも「未確認」だけ（$n）" "3 1 0" "$(s_rc $n) $(s_n "$s_u") $(grep -c '^C12' "$FIX/im.out")"; done
t "T198 読めたと言うのは、UTF-8 として正しく、タブ・LF・CR のほかの制御文字が無い物だけ" "0x9 0xa 0xd 0x20 0x7e 0xa0 / no no yes" "$(python - "$CHECK" <<'PY'
import re, sys
src = open(sys.argv[1], encoding="utf-8").read(); m = re.search(r"^def text_of\(p, raw\):.*?(?=^def )", src, re.M | re.S)
class Unsure(Exception): pass
exec(m.group(0) if m else "def text_of(p, raw): return raw.decode(errors='replace')")
def ok(b):
    try: text_of('p', b); return True
    except Unsure: return False
c = [hex(i) for i in range(0xa1) if ok(chr(i).encode()) and (i in (0x20, 0x7e, 0xa0) or not 0x20 <= i < 0x7f)]
print(*c, "/", *("yes" if ok(b) else "no" for b in (b"a\x83", "\u898f".encode("iso2022_jp"), b"\xef\xbb\xbfa")), end="")
PY
)"
s_doc '{"docs/q0.md":"docs/q.md"}'; s_led n7 '[]' '[{"type":"grep_absent","path":"docs/q0.md","pattern":"規約"}]' '{}'; t "T198 読み替えた先が読めたと言えない時も「未確認」" "3 1" "$(s_rc n7) $(s_n "契約のパス: docs/q.md$s_u")"; s_doc '{}'
mkdir -p im/docs/kn; printf 'docs/kn\n' >> im/.git/info/exclude; : > im/docs/kn/1; : > im/docs/kn/2; s_led n16 '[]' '[{"type":"grep_absent","path":"docs/kn","pattern":"BANW"}]' '{}'
s_lim() { sed "s/^LIMIT = .*/LIMIT = [$1, 99999999]/" "$CHECK" > c_lim.sh; CHECK="$FIX/c_lim.sh" s_rc n16; }; CHECK="$FIX/c_cost.sh" s_rc n16 > /dev/null; s_c=$(sed -n 's/^SPENT \([0-9]*\) .*/\1/p' "$FIX/im.out")
t "T198 path がディレクトリの契約も、同じ予算で数え、ちょうどまで見る" "0 no" "$(s_lim "$s_c") $(im_has 未確認)"
t "T198 path がディレクトリの契約が予算を超えたら、語が無いとは言わず「未確認」に出す" "3 1" "$(s_lim $((s_c-1))) $(s_n "$i_over")"; rm -rf im/docs/kn
mkdir -p im/docs/kq; printf 'IMPORTANT \x83\x5c\n' > im/docs/kq/a.md; printf 'IMPORTANT\n' > im/docs/kq/b.md; s_led n12 '[{"type":"grep","path":"docs/kq","pattern":"IMPORTANT"}]' '[]' '{}'; t "T198 全部読めた file に語があれば、ほかの読めない file は問わない" "0 no" "$(s_rc n12) $(im_has 未確認)"; rm -rf im/docs/kq
mkdir -p im/docs/kr; printf '規約\n' > im/docs/kr/a.mdc; s_led n17 '[]' '[{"type":"grep_absent","path":".claude/rules","pattern":"規約"}]' '{}'; s_doc '{".claude/rules":"docs/kr"}'
t "T198 .claude/rules を読み替えたディレクトリでは、拡張子によらず中を見る" 1 "$(s_rc n17)"; printf '規約 \x83\x5c\n' > im/docs/kr/a.mdc; t "T198 読み替えたディレクトリの、読めない file も「未確認」（拡張子によらない）" "3 1" "$(s_rc n17) $(s_n "契約のパス: docs/kr/a.mdc$s_u")"
s_doc '{}'; mkdir -p im/.claude/rules; : > im/.claude/rules/.gitkeep; t "T198 .claude/rules の空の file は、何も出さない（見張り）" "0 no" "$(s_rc n17) $(im_has 未確認)"
printf '規約\n' > im/.claude/rules/a.mdc; t "T198 .claude/rules でも、選ばない側は、拡張子によらず中を見る" 1 "$(s_rc n17)"; printf '規約 \x83\x5c\n' > im/.claude/rules/a.mdc; t "T198 .claude/rules の、読めない file も「未確認」（拡張子によらない）" "3 1" "$(s_rc n17) $(s_n "契約のパス: .claude/rules/a.mdc$s_u")"
s_led n18 '[{"type":"grep","path":".claude/rules","pattern":"規約"}]' '[]' '{}'; rm -f im/.claude/rules/a.mdc; printf '規約\n' > im/.claude/rules/a.txt; t "T198 .claude/rules では、読み込まれない file の語を、選んだ側の根拠にしない" 1 "$(s_rc n18)"
mv im/.claude/rules/a.txt im/.claude/rules/a.MD; t "T198 .claude/rules の .MD の語は、選んだ側の根拠にする（見張り）" 0 "$(s_rc n18)"; rm -rf im/docs/kr im/.claude/rules
if [[ "$(uname -s)" == Linux ]]; then mkdir -p im/.claude/rules; printf '規約\n' > im/.claude/rules/b.txt; ln -s b.txt im/.claude/rules/a.txt
  t "T198 .claude/rules の、読み込まれない名前の別名の先も、選んだ側の根拠にしない（Linux だけ）" 1 "$(s_rc n18)"; rm -rf im/.claude/rules
else echo "skip - T198 .claude/rules の別名（Linux だけ）"; fi
printf -- '\xef\xbb\xbf---\npaths: x\n---\n' > im/docs/q.md; t "T198 BOM つきの file の paths: を見落とさない" "1 0" "$(s_rc n2) $(s_rc n5)"
rm -f im/docs/q.md; t "T198 emphasis_max は、file が無い時に合格にしない" 1 "$(s_rc n3)"
s_big() { python -c "import sys; b='規約'.encode(); open('im/docs/q.md','wb').write(b'x'*(4*1024*1024+int(sys.argv[1])-len(b))+b)" "$1"; }
s_big 0; t "T198 4 MiB ちょうどの file は読む" "1 no" "$(s_rc n1) $(im_has 未確認)"; s_big 1; t "T198 4 MiB を超える file は、読まずに「未確認」" "3 1" "$(s_rc n1) $(s_n '契約のパス: docs/q.md が 4 MiB を超えるので')"
rm -f im/docs/q.md; mkdir -p im/docs/q.md; t "T198 file のはずの path がディレクトリなら、選んだ側は違反、file_absent も違反" "1 1 1 1" "$(s_rc n2) $(s_rc n4) $(s_rc n5) $(s_rc n6)"; t "T198 emphasis_max は、path がディレクトリの時に合格にしない" 1 "$(s_rc n3)"; rmdir im/docs/q.md
printf '# t\nIMPORTANT\n' > im/CLAUDE.md; s_doc '{"CLAUDE.md":"docs"}'; t "T198 CLAUDE.md をディレクトリへ読み替えたら違反" "1 1" "$(s_rc s7) $(s_n "C12 common: path_map 'CLAUDE.md'")"; printf '# t\n' > im/CLAUDE.md; s_doc '{}'
mkdir -p im/.claude/rules; printf 'BANW\n' > im/.claude/rules/r.MD; s_led n15 '[]' '[{"type":"grep_absent","path":".claude/rules","pattern":"BANW"}]' '{}'; t "T198 .claude/rules の下の大文字の .MD も、grep_absent が見る" 1 "$(s_rc n15)"; rm -rf im/.claude/rules
t "T198 無いと言えるのは、無い・途中がディレクトリでない・名前が長すぎる・使えない字の時だけ" "無い 無い 無い 無い 無い 分からない 分からない 分からない 分からない 分からない" "$(python - "$CHECK" <<'PY'
import errno, functools, os, re, stat, sys
src = re.search(r"^class Unsure\(Exception\):.*?(?=^def kind\()", open(sys.argv[1], encoding="utf-8").read(), re.M | re.S)
exec(src.group(0) if src else "class Unsure(Exception): pass\ndef state(p): raise NameError")
def ask(e, w):
    x = OSError(e, "x")
    if w: x.winerror = w
    def stat_(p): raise x
    os.stat, old = stat_, os.stat
    try: return "無い" if state("p") is None else "在る"
    except Unsure: return "分からない"
    except NameError: return "判定の関数が無い"
    finally: os.stat = old
# Windows の番号: 2・3 = 無い、123 = 名前に使えない字、1920 = 調べられない、1463 = link をたどれない、362 = クラウドの提供元が動いていない
sys.stdout.reconfigure(encoding="utf-8")
print(*[ask(e, w) for e, w in ((errno.ENOENT, 2), (errno.ENOENT, 3), (errno.EINVAL, 123), (errno.ENOTDIR, 0), (errno.ENAMETOOLONG, 0), (errno.EINVAL, 1920), (errno.EINVAL, 1463), (errno.EINVAL, 362), (errno.EACCES, 5), (errno.EIO, 0))], end="")
PY
)"
printf '%s' '{"hooks":{"PreToolUse":[{"hooks":[{"command":"x"}]}]}}' > im/.claude/settings.json; s_led n9 '[{"type":"settings_hook","event":"PreToolUse","pattern":"x"},{"type":"gitignore","pattern":"GI"}]' '[]' '{}'; printf 'GI\n' > im/.gitignore
t "T198 settings.json と .gitignore は、ふつうに読めれば合格（見張り）" 0 "$(s_rc n9)"
printf '{}' > im/docs/alt.json; s_doc '{".claude/settings.json":"docs/alt.json"}'; t "T198 settings_hook は、path_map の先でなく、決まった場所の settings.json を見る" 0 "$(s_rc n9)"; s_doc '{}'; rm -f im/docs/alt.json
mkdir -p im/.claude/rules; printf '<!-- id: a -->\n' > im/.claude/rules/m.md; t "T198 rules に残った id の印は違反" "1 1" "$(s_rc n9) $(s_n '.claude/rules に <!-- id: --> マーカーが残っている')"; rm -rf im/.claude/rules
s_doc '{"docs/k.md":"../x.md"}'; t "T198 対象の外への読み替えは、鍵の 1 行だけに出し、契約のパスの行を重ねない" "3 1 0" "$(s_rc s1) $(s_n '未確認 選択記録の path_map') $(s_n '契約のパス')"; s_doc '{}'
printf 'x\xe2\x80\xa8GI\n' > im/.gitignore; t "T198 .gitignore の行は、改行だけで分ける（U+2028 の後を 1 行と数えない）" "1 1" "$(s_rc n9) $(grep -c '^C12' "$FIX/im.out")"
printf 'GI\n\x83\x5c\n' > im/.gitignore; t "T198 .gitignore が UTF-8 の文章として読めない時も「未確認」" "3 1" "$(s_rc n9) $(s_n "契約のパス: .gitignore$s_u")"; printf 'GI\n' > im/.gitignore
s_set() { printf '%b' '{"hooks":{"PreToolUse":[{"hooks":[{"command":"'"$1"'"}]}]}}' > im/.claude/settings.json; }
s_set 'x \x83\x5c'; t "T198 settings.json が UTF-8 の文章として読めない時も「未確認」だけ" "3 0" "$(s_rc n9) $(grep -c '^C12' "$FIX/im.out")"
s_set '\\u0078'; t "T198 settings_hook は、JSON の escape を解いて探す（見張り）" 0 "$(s_rc n9)"; s_set x
for v in '\n' '\r\n' '\r'; do printf '%b' "---${v}paths: x${v}---${v}" > im/docs/q.md; t "T198 改行の 3 つの形（$v）を、同じ行の区切りとみなす（見張り）" 0 "$(s_rc n5)"; done; rm -f im/docs/q.md
printf 'M\n' > im/docs/k.md; git -C im config core.hooksPath docs/hk; printf 'docs/hk\n' >> im/.git/info/exclude; gh_hook im/docs/hk/pre-push 'M\n'; t "T198 core.hooksPath の先の hook が読めれば合格（見張り）" 0 "$(s_rc s6)"
gh_hook im/docs/hk/pre-push 'M\n\x83\x5c\n'; t "T198 core.hooksPath の先の hook が UTF-8 の文章として読めなければ、確かめられない違反" "1 yes" "$(s_rc s6) $(im_has 確かめられない)"; git -C im config --unset core.hooksPath; rm -rf im/docs/hk
gh_hook im/.git/hooks/pre-push 'M\n'; python -c "open('im/docs/k.md','wb').write(b'x'*(4*1024*1024+1))"; t "T198 4 MiB を超える pre-push の入口は「未確認」" "3 1 0" "$(s_rc s6) $(s_n '契約のパス: docs/k.md が 4 MiB を超えるので') $(grep -c '^C12' "$FIX/im.out")"
printf 'M\n' > im/docs/k.md; python -c "open('im/.git/hooks/pre-push','ab').write(b'x'*(4*1024*1024))"; t "T198 4 MiB を超える pre-push の hook は、確かめられない違反" "1 yes" "$(s_rc s6) $(im_has 確かめられない)"; rm -f im/.git/hooks/pre-push; printf 'WANTW\n' > im/docs/k.md
if [[ "$(uname -s)" == Linux ]] && ! { chmod 000 im/.gitignore; [[ -r im/.gitignore ]]; }; then
  t "T198 開けない .gitignore は、行が無いとは言わず「未確認」" "3 1 0" "$(s_rc n9) $(s_n '契約のパス: .gitignore を開けないので') $(grep -c '^C12' "$FIX/im.out")"; chmod 644 im/.gitignore
  chmod 000 im/.claude/settings.json; t "T198 開けない settings.json は「未確認」で、二重に出さない" "3 2 0" "$(s_rc n9) $(s_n '未確認 ') $(grep -c '^C12' "$FIX/im.out")"; chmod 644 im/.claude/settings.json
  printf '%b' "$s_q" > im/docs/q.md; chmod 000 im/docs/q.md; for n in n1 n2 n3 n4 n5; do t "T198 開けない file は、合格とも違反とも言わない（$n）" "3 1 0" "$(s_rc $n) $(s_n '契約のパス: docs/q.md を開けないので') $(grep -c '^C12' "$FIX/im.out")"; done; rm -f im/docs/q.md
  mkfifo im/docs/q.md; for n in n1 n6; do t "T198 FIFO は、待たずに「未確認」（$n）" "3 1" "$(IM_T=30 s_rc $n) $(s_n '契約のパス: docs/q.md が、ふつうの file でもディレクトリでもない')"; done; rm -f im/docs/q.md
  gh_hook im/.git/hooks/pre-push 'M\n'; printf 'M\n' > im/docs/k.md; chmod 000 im/docs/k.md; t "T198 開けない pre-push の入口は「未確認」" "3 1 0" "$(s_rc s6) $(s_n '契約のパス: docs/k.md を開けないので') $(grep -c '^C12' "$FIX/im.out")"; chmod 644 im/docs/k.md
  rm -f im/.git/hooks/pre-push; mkfifo im/.git/hooks/pre-push; t "T198 pre-push の hook が FIFO でも、待たずに違反" "1 yes" "$(IM_T=30 s_rc s6) $(im_has 確かめられない)"; rm -f im/.git/hooks/pre-push; printf 'WANTW\n' > im/docs/k.md
  rm -f im/docs/kd/l.md; s_file none docs/kd/in; t "T198 ディレクトリの中の、先の無い link も「未確認」" "3 1" "$(s_rc s11) $(s_n '契約のパス: docs/kd/in ')"; rm -f im/docs/kd/in
  s_file none.md docs/kd/n.md; t "T198 ディレクトリの中の、先の無い別名も「未確認」" "3 1" "$(s_rc s11) $(s_n '契約のパス: docs/kd/n.md を調べられない')"; rm -f im/docs/kd/n.md
  mkdir -p im/docs/sh/d; printf '規約\n' > im/docs/sh/d/q.md; printf 'x\n' > im/docs/sh/i.md; printf 'docs/sh\n' >> im/.git/info/exclude; chmod 000 im/docs/sh/d
  s_led n10 '[]' '[{"type":"file_absent","path":"docs/sh/d/q.md"}]' '{}'; t "T198 入れないディレクトリの下の物は、無いとは言わず「未確認」" "3 1" "$(s_rc n10) $(s_n '契約のパス: docs/sh/d/q.md を調べられない')"
  s_led n11 '[]' '[{"type":"grep_absent","path":"docs/sh","pattern":"規約"}]' '{}'; t "T198 ディレクトリの中に入れない所があれば、語が無いとは言わず「未確認」" "3 1" "$(s_rc n11) $(s_n '契約のパス: docs/sh/d を調べられない')"
  s_doc '{"docs/k.md":"docs/sh/d/q.md"}' ',"deferred":true,"issue":"docs/sh/d/q.md"'; t "T198 入れない所の下の読み替え先と issue も「未確認」" "3 2" "$(s_rc) $(s_n "$s_shut")"; chmod 755 im/docs/sh/d; rm -rf im/docs/sh
else echo "skip - T198 開けない物・FIFO（権限を外せない環境と Windows）"; fi
chmod 644 im/.gitignore; rm -f im/.gitignore im/.claude/settings.json
# T199 選択記録の file 自身
s_doc '{}'; python -c "s=open('im/.claude/harness-selection.json').read(); open('im/.claude/harness-selection.json','w').write(s+' '*(4*1024*1024))"; t "T199 4 MiB を超える選択記録は違反" "1 yes 1" "$(s_rc) $(im_has '選択記録が 4 MiB を超えるので') $(grep -c '^C1' "$FIX/im.out")"
s_doc '{}'; rm -rf im-side/cl; mv im/.claude im-side/cl; s_link im-side/cl .claude
t "T199 既定の置き場の途中が link なら、読まずに違反" "1 yes 1" "$(s_rc) $(im_has '選択記録が link なので') $(grep -c '^C1' "$FIX/im.out")"
t "T199 --selection で渡した物は、link の先でも読む（.claude が link なことは「未確認」に出る）" "3 no" "$(IM_S=im/.claude/harness-selection.json s_rc) $(im_has '選択記録が')"; rm -f im/.claude 2> /dev/null || rmdir im/.claude; mv im-side/cl im/.claude
if [[ "$(uname -s)" == Linux ]]; then mv im/.claude/harness-selection.json im-side/rec.json; s_file ../../im-side/rec.json .claude/harness-selection.json; t "T199 選択記録そのものが link なら、読まずに違反" "1 yes 1" "$(s_rc) $(im_has '選択記録が link なので') $(grep -c '^C1' "$FIX/im.out")"
  mv im-side/rec.json im/.claude/r.json; s_file r.json .claude/harness-selection.json; t "T199 同じディレクトリの中の別名の選択記録は読む" "0" "$(s_rc)"; rm -f im/.claude/r.json im/.claude/harness-selection.json
else echo "skip - T199 選択記録の link（Linux だけ）"; fi
if [[ "$(uname -s)" == Linux ]]; then mkdir -p tp/.claude tq/.claude tq/sub; ln -s ../tq/sub tp/lk; cp -R im/docs im/CLAUDE.md tp/; cp -R im/docs im/CLAUDE.md tq/; s_doc '{}'; cp im/.claude/harness-selection.json tq/.claude/; printf '{' > tp/.claude/harness-selection.json
  t "T199 --target が <link>/.. の形でも、選択記録と契約が同じディレクトリを見る" "1 yes" "$(IM_D=tp/lk/.. s_rc) $(im_has 'selection JSON parse error')"; rm -rf tp tq im/.claude/harness-selection.json
else echo "skip - T199 --target の途中の link（Linux だけ）"; fi

unset GIT_CONFIG_GLOBAL GIT_CONFIG_NOSYSTEM

echo "---"
echo "PASS=$PASS FAIL=$FAIL"
[[ $FAIL -eq 0 ]]
