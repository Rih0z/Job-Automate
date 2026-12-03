#!/usr/bin/env bash
# source-phrases.test.sh — 移植先へ写す文の正本が、由来台帳の契約の語を持つことの検査（CR-81 の段 3。読むだけ）
#
# カバー範囲（S9）:
#   (a) operational-knowhow.md の「進まない時」の項に「進まない兆候」が在る
#   (b) template.md の起動時手順 3 の行（「3. 作業 → 自検証」で始まる行）に「進まない時の扱い」が在り「3 回 FAIL」が無い
#   (c) step8-step9-output-and-verify.md の review.md の行に「括弧書きを削る」が在る
#   (d) operational-knowhow.md と template.md に「3 回 FAIL」「最大 3 回」「ループ上限」が無い
#   (e) operational-knowhow.md の「進まない時」の項と、図の下の参照行に「収束」が無い
#   (f) operational-knowhow.md に、選ばない時に参照を削り「不合格なら修正して再レビュー」に置き換える規則の文が在り、
#       template.md の置換表の review-cycle-parameters の行の置換元（2 列目）が「進まない時の扱い」を含み、置換後（4 列目）が「不合格なら修正して再レビュー」
# 実行: bash .claude/skills/agent-harness-bootstrap/scripts/source-phrases.test.sh

set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL="$(cd "$HERE/.." && pwd)"
PY=""
for c in python3 python py; do
  p="$(command -v "$c" 2>/dev/null)" || continue
  case "$p" in */WindowsApps/*|*\\WindowsApps\\*) continue ;; esac
  "$c" -c "print(1)" >/dev/null 2>&1 && { PY="$c"; break; }
done
[ -n "$PY" ] || { echo "FATAL: テスト実行に python が必要"; exit 2; }
export PYTHONUTF8=1

"$PY" - "$SKILL" <<'PY'
import os, re, sys
skill = sys.argv[1]
def read(n):
    return open(os.path.join(skill, n), encoding="utf-8").read()
okh, tpl, s89 = read("operational-knowhow.md"), read("template.md"), read("step8-step9-output-and-verify.md")
res = []
def t(name, cond, detail=""):
    res.append(cond)
    print(("ok - " if cond else "NG - ") + name + ("" if cond or not detail else f"\n    {detail}"))

# 「進まない時」の項: 「進まない時」を含む見出しか太字の項目の行から、次の項目（- **）・見出しまで
m = re.search(r"^(?:#+ .*進まない時.*|- \*\*進まない時\*\*.*)$", okh, re.M)
item = ""
if m:
    rest = okh[m.start():]
    nxt = re.search(r"\n(?:- \*\*|#+ )", rest[1:])
    item = rest[: nxt.start() + 1] if nxt else rest
t("S9(a) 正本が契約の語を持つ: operational-knowhow.md の「進まない時」の項に「進まない兆候」が在る", bool(item) and "進まない兆候" in item,
  "項が見つからない" if not item else item[:200])

step3 = [l for l in tpl.splitlines() if l.startswith("3. 作業 → 自検証")]
t("S9(b) 正本が契約の語を持つ: template.md の起動時手順 3 に「進まない時の扱い」が在り「3 回 FAIL」が無い",
  len(step3) == 1 and "進まない時の扱い" in step3[0] and "3 回 FAIL" not in step3[0], str(step3)[:300])

rv = [l for l in s89.splitlines() if l.startswith("| `review.md` |")]
t("S9(c) 正本が契約の語を持つ: step8-step9-output-and-verify.md の review.md の行に括弧書きを削る規則が在る",
  len(rv) == 1 and "括弧書きを削る" in rv[0], str(rv)[:300])

bad = [(n, w) for n, s in (("operational-knowhow.md", okh), ("template.md", tpl))
       for w in ("3 回 FAIL", "最大 3 回", "ループ上限") if w in s]
t("S9(d) 正本が契約の語を持つ: operational-knowhow.md と template.md に旧い語（3 回 FAIL・最大 3 回・ループ上限）が無い", not bad, str(bad))

ref = [l for l in okh.splitlines() if "不合格が続く時の扱い" in l]
t("S9(e) 正本が契約の語を持つ: 「進まない時」の項と図の下の参照行に「収束」が無い",
  bool(item) and "収束" not in item and bool(ref) and all("収束" not in l for l in ref),
  f"item={'有' if item else '無'} ref={ref[:2]}")

ref_rule = any("選ばない時" in l and "参照行" in l and "削" in l for l in okh.splitlines())
p308_rule = any("選ばない時" in l and "削" in l and "不合格なら修正して再レビュー" in l for l in okh.splitlines())
rows = []
for l in tpl.splitlines():
    if l.startswith("|") and "review-cycle-parameters" in l:
        cols = [c.strip() for c in l.strip().strip("|").split("|")]
        if len(cols) >= 4 and "進まない時の扱い" in cols[1] and "不合格なら修正して再レビュー" in cols[3]:
            rows.append(l)
t("S9(f) 正本が契約の語を持つ: 選ばない時に図の下の参照行を削る規則と、:308 の文を削り中立の文に置き換える規則が在り、template.md の置換表の置換元が新しい句で置換後が中立の文",
  ref_rule and p308_rule and bool(rows), f"ref_rule={ref_rule} p308_rule={p308_rule} rows={len(rows)}")

print("---")
print(f"PASS={sum(res)} FAIL={len(res) - sum(res)}")
sys.exit(0 if all(res) else 1)
PY
