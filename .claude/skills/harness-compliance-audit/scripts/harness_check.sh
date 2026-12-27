#!/usr/bin/env bash
# harness_check.sh — ハーネスファイルの変更分を Anthropic 公式ベストプラクティスに照らして機械検査する。
# 使い方:
#   bash harness_check.sh                 # 未 commit 変更 + 直近 1 commit
#   bash harness_check.sh HEAD~3          # その ref 以降の変更
#   bash harness_check.sh path/a path/b   # 指定ファイルのみ
# 出力: CHECK <id> <PASS|WARN|FAIL> <file> <detail>  （1 行 1 検査）
# 終了コード: FAIL が 1 件以上なら 1、無効な指定か、git の失敗で対象を集められない時は 2、それ以外 0。
# check id と公式原則（anthropic-best-practices.json の principle id）の対応は reference/checks.json（SoT）。数値の閾値は公式 docs 由来（SKILL.md の行数は原則の JSON から読む〈TD-17〉。description 1536 文字・CLAUDE.md 200 行・目次 100 行）。例外は C03 の 3 か所と R03 の 200 行（CLAUDE.md の目安を借りた物）で、このリポジトリの目安。
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
cd "$ROOT" || exit 2
FAILS=0; WARNS=0
emit() { # id status file detail
  printf 'CHECK\t%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4"
  [ "$2" = FAIL ] && FAILS=$((FAILS+1)); [ "$2" = WARN ] && WARNS=$((WARNS+1)); return 0
}
is_harness() { case "$1" in CLAUDE.md|*/CLAUDE.md|AGENTS.md|*/AGENTS.md|agents.md|*/agents.md|.claude/*|.codex/*|REVIEW.md|workflows/*/rules/*|issue/criteria/anthropic-best-practices-audit.json) return 0;; *) return 1;; esac; }

# ---- 対象ファイルの決定 ----
FILES=(); LIST=""
# git の出す名前を LIST に足す。git が失敗したら、対象 0 件と見せずに 2 で止める
names() {
  local out
  if ! out="$(git -c core.quotePath=false "$@" 2>/dev/null)"; then   # 日本語の名前を引用させない（引用された名前は file として見つからず、黙って落ちる）
    git "$@" 2>&1 >/dev/null | head -1 >&2
    echo "対象を集められない（git $1 の失敗）。対象の file をパスで渡す" >&2
    exit 2
  fi
  LIST+="$out"$'\n'
}
if [ $# -eq 0 ]; then
  names diff --name-only HEAD~1; names diff --name-only; names diff --name-only --cached; names ls-files --others --exclude-standard
elif [ $# -eq 1 ] && git rev-parse --verify "$1^{commit}" >/dev/null 2>&1; then
  names diff --name-only "$1"; names ls-files --others --exclude-standard
else
  for a in "$@"; do
    f="${a#./}"
    if ! is_harness "$f" || [ ! -f "$f" ]; then
      echo "監査対象のリポジトリ相対パスまたは git ref を指定してください: $a" >&2
      exit 2
    fi
    FILES+=("$f")
  done
fi
while IFS= read -r f; do [ -n "$f" ] && FILES+=("$f"); done < <(printf '%s' "$LIST" | sort -u)
TARGETS=()
for f in "${FILES[@]}"; do is_harness "$f" && [ -f "$f" ] && TARGETS+=("$f"); done
if [ ${#TARGETS[@]} -eq 0 ]; then echo "対象のハーネスファイル変更なし"; exit 0; fi

# python の解決（WindowsApps の実行エイリアス stub は起動がハングし得るので除外）。以下の python は全部 -I で起動し、監査の対象の module を読み込まない
PY=""
for c in python3 python py; do
  cp_=$(command -v "$c" 2>/dev/null) || continue
  case "$cp_" in */WindowsApps/*) continue;; esac
  "$c" -I -c 'print(1)' >/dev/null 2>&1 && { PY="$c"; break; }
done

# SKILL.md の行数の基準（TD-17）。監査の対象でなく、この script の側の集約 JSON から読む。1 以上の整数でなければ空のまま（S07 が WARN にする）
SKILL_LINES=$([ -n "$PY" ] && "$PY" -I -c 'import json, sys
with open(sys.argv[1], encoding="utf-8") as f:
    found = [p["threshold"]["below"] for p in json.load(f)["principles"] if p["id"] == "skills.body-length-guideline"]
if len(found) == 1 and type(found[0]) is int and found[0] >= 1:
    sys.stdout.buffer.write(b"%d" % found[0])' "$HERE/../../_shared/anthropic-best-practices.json" 2>/dev/null)

# ---- SoT（公式原則キャッシュ）の鮮度 ----
# 判定は _shared/scripts/anthropic_catalog.py の freshness（review-skill の gate と保存の script も同じ判定を使う）。監査の対象でなくこの script の側の物を使い、
# -I で対象のディレクトリの module を読み込まない。
SOT=.claude/skills/_shared/anthropic-best-practices.json
if [ ! -f "$SOT" ]; then
  emit BP01 FAIL "(repo)" "公式原則の構造化キャッシュ（$SOT）が無い"
else
  bp02=$([ -n "$PY" ] && "$PY" -I -c 'import sys
from datetime import date
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
from anthropic_catalog import freshness, read_json
found = freshness(read_json(Path(sys.argv[2])), date.fromisoformat(sys.argv[3]))
again = ", ".join(row["id"] for row in found["sources"] if row["refetch"])
again = "取り直す出典: %s。" % again if again else ""
text = {
    "fresh": "PASS\t期限内（{age_days} 日）。fetched={fetched}",
    "expired": "WARN\tmax_age_days={max_age_days} を超過（{age_days} 日）。fetched={fetched}。{again}refetch_when 手順を先に実行",
    "invalid": "WARN\t取得日・max_age_days・URL のどれかを読めないか、取得日が先の日付（手動で鮮度を確認）。{again}",
}[found["status"]].format(again=again, **found)
sys.stdout.buffer.write(text.encode("utf-8"))' "$HERE/../../_shared/scripts" "$SOT" "$(date -u +%Y-%m-%d)" 2>/dev/null) \
    || bp02=$'WARN\t鮮度を確認できない（python・anthropic_catalog.py・集約 JSON を見る）'
  emit BP02 "${bp02%%$'\t'*}" "$SOT" "${bp02#*$'\t'}"
fi

frontmatter() { awk 'NR==1{ if($0!="---") exit; next } /^---$/{ exit } { print }' "$1"; }
# key: の値を返す。単一行スカラー（例: name: foo, description: "text"）はそのまま返す。
# YAML block scalar（description: | / |- / |+ / > / >- / >+）は、次の桁0キー（^[A-Za-z_-]+:）
# または EOF まで続くインデント行を半角スペースで連結して1行文字列にする
# （非対応: `|2` 等の数字付きインデント指定子。本リポジトリに実例なし）。
fm_get() {
  frontmatter "$1" | awk -v k="$2" '
    inblock {
      if ($0 ~ /^[A-Za-z_-]+:/) { exit }
      line=$0; sub(/^[[:space:]]+/, "", line)
      out = (out=="" ? line : out" "line)
      next
    }
    $0 ~ "^"k":" {
      rest=$0; sub("^"k":[[:space:]]*","",rest)
      if (rest ~ /^[|>][+-]?[[:space:]]*$/) { inblock=1; next }
      print rest; exit
    }
    END { if (inblock) { sub(/ +$/, "", out); print out } }
  ' | sed -E '1 s/^"(.*)"$/\1/'
}
count_lines() { wc -l < "$1" | tr -d ' '; }
# UTF-16 の単位の数（skill_roster_check.py の u16 と同じ）。UTF-8 の先頭バイトの数 + 4 バイト文字の数で求め、ロケールに依らない
u16len() {
  local a b
  a=$(printf '%s' "$1" | LC_ALL=C tr -d '\200-\277' | wc -c)
  b=$(printf '%s' "$1" | LC_ALL=C tr -cd '\360-\367' | wc -c)
  echo $((a+b))
}

for f in "${TARGETS[@]}"; do
  case "$f" in
    CLAUDE.md|*/CLAUDE.md)
      n=$(count_lines "$f")
      if [ "$n" -ge 200 ]; then emit C01 WARN "$f" "$n 行（公式目標 200 行未満）"; else emit C01 PASS "$f" "$n 行"; fi
      while IFS= read -r imp; do
        p="${imp#@}"; bad=FAIL   # 相対パスは CLAUDE.md のあるディレクトリから見る。~/ は人ごとの file なので、無くても WARN
        case "$p" in "~/"*) at="${HOME:-}/${p#??}"; bad=WARN; [ -n "${HOME:-}" ] || at="";; /*|[A-Za-z]:*) at="$p";; *) at="$(dirname "$f")/$p";; esac
        [ -f "$at" ] && emit C02 PASS "$f" "@import $p 実在" || emit C02 "$bad" "$f" "@import 先 $p が無い"
      done < <(grep -oE '^@[^ ]+' "$f" | sort -u)
      em=$(grep -cE 'IMPORTANT|YOU MUST|MUST NOT' "$f")
      if [ "$em" -gt 3 ]; then emit C03 WARN "$f" "強調語 $em 箇所（多用すると何も目立たない。3 箇所は目安で、公式の数字ではない）"; else emit C03 PASS "$f" "強調語 $em 箇所"; fi
      grep -qE '^# ' "$f" && emit C04 PASS "$f" "見出しあり" || emit C04 WARN "$f" "Markdown 見出しが無い（構造化推奨）"
      ;;
    .claude/rules/*.md)
      if [ "$(head -1 "$f")" = "---" ]; then
        extra=$(frontmatter "$f" | grep -oE '^[A-Za-z_][A-Za-z0-9_-]*:' | tr -d ':' | grep -vx 'paths' | sort -u | tr '
' ' ')
        [ -z "$extra" ] && emit R01 PASS "$f" "frontmatter は paths のみ" || emit R01 WARN "$f" "frontmatter に paths 以外のキー（${extra% }）: Claude Code は paths 以外を無視する"
        if frontmatter "$f" | grep -qE '^paths:'; then emit R02 PASS "$f" "paths あり（path-scope）"; else emit R02 PASS "$f" "paths なし（常時 load）"; fi
      else
        emit R01 PASS "$f" "frontmatter なし（常時 load）"
      fi
      n=$(count_lines "$f"); [ "$n" -gt 200 ] && emit R03 WARN "$f" "$n 行（1 ファイル 1 トピックか確認。200 行は CLAUDE.md の目安を借りた物で、rules の公式の数字ではない）" || emit R03 PASS "$f" "$n 行"
      ;;
    .claude/skills/*/SKILL.md)
      dir=$(basename "$(dirname "$f")")
      if [ "$(head -1 "$f")" != "---" ]; then emit S01 PASS "$f" "任意の YAML frontmatter なし"; fi
      name=$(fm_get "$f" name)
      emit S02 PASS "$f" "name=${name:-$dir}（ディレクトリ名 $dir）"
      printf '%s\n' "${name:-$dir}" | grep -qE '^[a-z0-9]+(-[a-z0-9]+)*$' && emit S03 PASS "$f" "kebab-case" || emit S03 WARN "$f" "kebab-case は配布時の推奨"
      if printf '%s\n' "$dir" "$name" | grep -qE '^anthropic-skills(:|$)' || printf '%s\n' "$dir" | grep -qix 'synced'; then
        emit S04 FAIL "$f" "Claude Code の予約名と衝突"
      else emit S04 PASS "$f" "予約名なし"; fi
      d=$(fm_get "$f" description); w=$(fm_get "$f" when_to_use); [ "$w" != "''" ] || w=""
      if [ -z "$d" ]; then emit S05 WARN "$f" "description は推奨。省略時は本文の先頭行を使用"; else
        len=$(u16len "$d$w"); [ "$len" -le 1536 ] && emit S05 PASS "$f" "description+when_to_use ${len} 文字" || emit S05 WARN "$f" "description+when_to_use ${len} 文字（一覧の既定上限 1536、設定で変更可）"
        t="${d//使用しない/}"; t="${t//使用しません/}"
        { [ -n "$w" ] || echo "$t" | grep -qiE 'use when|とき|時に|場合|依頼|when |で使用|に使用|で発動'; } && emit S06 PASS "$f" "いつ使うかの記述あり" || emit S06 WARN "$f" "description と when_to_use に『いつ使うか』が読み取れない"
      fi
      n=$(count_lines "$f")
      if [ -z "$SKILL_LINES" ]; then emit S07 WARN "$f" "$n 行（基準を読めない。python と集約の JSON を見る）"
      elif [ "$n" -lt "$SKILL_LINES" ]; then emit S07 PASS "$f" "$n 行"; else emit S07 WARN "$f" "$n 行（$SKILL_LINES 行未満を推奨）"; fi
      body=$(awk 'NR==1 {if ($0=="---") {s=1;next} s=2} s==1&&/^---$/{s=2;next} s==2{print}' "$f")
      if echo "$body" | grep -qiE 'git (commit|push)|deploy([^m]|$)|rm -rf|Remove-Item|\.mcp\.json を(編集|登録)|上書き保存'; then
        frontmatter "$f" | grep -qE '^disable-model-invocation: *true' && emit S08 PASS "$f" "副作用あり・disable-model-invocation: true" || emit S08 WARN "$f" "副作用（commit/push/deploy 等）を含むが disable-model-invocation が無い（意図的なら根拠を記す）"
      else emit S08 PASS "$f" "副作用語なし"; fi
      if echo "$body" | grep -qE '\$ARGUMENTS|\$[0-9]'; then
        frontmatter "$f" | grep -qE '^argument-hint:' && emit S09 PASS "$f" "引数あり・argument-hint あり" || emit S09 WARN "$f" "\$ARGUMENTS を使うが argument-hint が無い"
      else emit S09 PASS "$f" "引数なし"; fi
      frontmatter "$f" | grep -qE '<[^>]+>' && emit S10 WARN "$f" "frontmatter に山括弧プレースホルダ（XML 風タグを拒否する配布経路がある）" || emit S10 PASS "$f" "山括弧なし"
      for ref in $(echo "$body" | grep -oE '\]\((references?|scripts|assets)/[^)]+\)' | sed -E 's/^\]\(//; s/\)$//; s/#.*//' | sort -u); do
        [ -e "$(dirname "$f")/$ref" ] && emit S11 PASS "$f" "$ref 実在" || emit S11 FAIL "$f" "リンク先 $ref が無い"
      done
      ;;
    .claude/skills/*.md)
      case "$(basename "$f")" in README*|readme*) emit X00 PASS "$f" "README は参照ファイルの目次検査の対象外"; continue;; esac
      n=$(count_lines "$f")
      if [ "$n" -le 100 ]; then emit S12 PASS "$f" "$n 行"
      else
        head30=$(head -30 "$f")
        if echo "$head30" | grep -qE '^#{1,4} *(目次|Contents|Table of Contents) *$|^(\*\*)?(目次|Contents)(\*\*)?(:|：)(\*\*)?[[:space:]]*[^[:space:]*]' || [ "$(echo "$head30" | grep -cE '^[[:space:]]*([-*]|[0-9]+\.)[[:space:]]*\[[^]]+\]\(#')" -ge 3 ]; then emit S12 PASS "$f" "$n 行・目次あり"
        else emit S12 WARN "$f" "$n 行で先頭 30 行に目次が無い（100 行超の参照ファイルは目次を置く）"; fi
      fi
      ;;
    .claude/commands/*.md)
      if [ "$(head -1 "$f")" = "---" ]; then
        d=$(fm_get "$f" description); [ -n "$d" ] && emit K01 PASS "$f" "description あり" || emit K01 WARN "$f" "description が無い"
        frontmatter "$f" | grep -qE '<[^>]+>' && emit K02 WARN "$f" "frontmatter に山括弧プレースホルダ" || emit K02 PASS "$f" "山括弧なし"
      else emit K01 WARN "$f" "frontmatter なし（description で発動条件を書くと自動発見される）"; fi
      ;;
    .claude/agents/*.md)
      [ "$(head -1 "$f")" = "---" ] || { emit A01 FAIL "$f" "frontmatter が無い"; continue; }
      an=$(fm_get "$f" name)
      [ -n "$an" ] && [ -n "$(fm_get "$f" description)" ] && emit A01 PASS "$f" "name/description あり" || emit A01 FAIL "$f" "name または description が無い"
      case "$an" in *:*) emit A02 FAIL "$f" "name '$an' に ':' がある（plugin 用に予約。読み込まれない）";; *) emit A02 PASS "$f" "name に ':' なし";; esac
      frontmatter "$f" | grep -qE '^(tools|disallowedTools):' && emit A03 PASS "$f" "tools / disallowedTools でツールを限定" || emit A03 WARN "$f" "tools も disallowedTools も無い（利用可能な全ツールを継承する）"
      ;;
    .claude/settings.json|.claude/settings.local.json)
      if [ -n "$PY" ]; then "$PY" -I -c "import json,sys; json.load(open(sys.argv[1], encoding='utf-8'))" "$f" >/dev/null 2>&1 && emit H01 PASS "$f" "JSON として妥当" || emit H01 FAIL "$f" "JSON parse エラー"; else emit H01 WARN "$f" "python 不在で JSON 検証をスキップ"; fi
      if [ -n "$PY" ]; then
        while IFS= read -r p; do
          p="${p%$'\r'}"; [ -z "$p" ] && continue
          [ -f "$p" ] && emit H02 PASS "$f" "hook script $p 実在" || emit H02 FAIL "$f" "hook script $p が無い"
        done < <("$PY" -I -X utf8 -c 'import json,os,re,sys
try: d=json.load(open(sys.argv[1],encoding="utf-8"))
except Exception: sys.exit()
# このリポジトリの .claude/ だけを拾う（~ や $HOME の下は外）。1 つの hook につき、飛ばさない最初の 1 つ
pat=re.compile(r"""(?:\$\{?CLAUDE_PROJECT_DIR\}?["\x27]?/|(?<![^\s"\x27=;&|(])(?:\./)?)(\.claude/[^\s"\x27;&|)<>]+)""")
# script でなく、hook が失敗する理由にもならないパス: 有るディレクトリへの cd と、親が有る出力の書き込み先。
# 展開や空白で途中までしか読み取れないパスは飛ばさない（途中までの有無で決めると、失敗する hook を見逃す）
def skip(text,m):
    path,head,tail=m[1],text[:m.start()],text[m.end():]
    if head[-1:] in ("\x22","\x27"):
        if head[-1] not in m[0]:   # 引用符がパスの後ろで閉じる形
            if tail[:1]!=head[-1]: return False
            tail=tail[1:]
        head=head[:-1]
    if not re.fullmatch(r"[\w./-]+",path) or not re.match(r"[\s;&|)]|\Z",tail): return False
    if re.search(r"(?<![\w./-])cd[ \t]+\Z",head): return os.path.isdir(path)
    return bool(re.search(r">[ \t]*\Z",head)) and os.path.isdir(os.path.dirname(path)) and not os.path.isdir(path)
def walk(o):
    if isinstance(o,dict):
        if isinstance(o.get("command"),str):
            text="\n".join([o["command"]]+[a for a in o.get("args") or [] if isinstance(a,str)])
            for m in pat.finditer(text):
                if not skip(text,m): print(m[1]); break
        for v in o.values(): walk(v)
    elif isinstance(o,list):
        for v in o: walk(v)
walk(d)' "$f" 2>/dev/null)
      else emit H02 WARN "$f" "python 不在で hook script の実在の検査をスキップ"; fi
      if [ "$(basename "$f")" = settings.json ]; then
        grep -q '"\$schema"' "$f" && emit H03 PASS "$f" "\$schema あり" || emit H03 WARN "$f" "\$schema が無い（エディタでの補完・検証が効かない）"
      fi
      if [ -n "$PY" ]; then
        miss=$("$PY" -I -c 'import json,sys
try: d=json.load(open(sys.argv[1],encoding="utf-8"))
except Exception: print("ERR"); sys.exit()
n=m=0
for ev,groups in (d.get("hooks") or {}).items():
    for g in groups or []:
        for h in g.get("hooks") or []:
            n+=1; m+=0 if "timeout" in h else 1
print(f"{m} {n}")' "$f" 2>/dev/null)
        case "$miss" in
          ERR|"") ;;
          "0 "*) emit H04 PASS "$f" "全 hook（${miss#0 } 件）に timeout あり";;
          *) emit H04 WARN "$f" "timeout の無い hook が ${miss% *} 件（全 ${miss#* } 件。既定 600 秒）";;
        esac
      else emit H04 WARN "$f" "python 不在で timeout 検査をスキップ"; fi
      ;;
    *) emit X00 PASS "$f" "検査対象外の種別（独立レビュアーの判定のみ）";;
  esac
done
echo "SUMMARY FAIL=$FAILS WARN=$WARNS targets=${#TARGETS[@]}"
[ "$FAILS" -gt 0 ] && exit 1 || exit 0
