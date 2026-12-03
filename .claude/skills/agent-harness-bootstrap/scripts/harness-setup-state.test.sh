#!/usr/bin/env bash
# harness-setup-state.test.sh — harness-setup-state.sh の verify の回帰テスト（CR-81 の段 3）
#
# カバー範囲（仕様: 不合格は回数で止めない。fail_count は記録と表示だけに使う）:
#   S1   verify が 3 回 FAIL しても、毎回の出力に「中断」を含まず「回数で止めない」を含む。終了コード 2、fail_count=3、phase は変えない
#   S2   3 回 FAIL の後も両方 PASS なら verified から done へ進める
#   S2b  試験は移植元の実物の state（<repo>/.tmp/harness-setup/state.json）に触れない
# 実行: bash .claude/skills/agent-harness-bootstrap/scripts/harness-setup-state.test.sh
# state の置き場と対象は mktemp -d の中だけを使う（HARNESS_SETUP_STATE_DIR）。この repo の中でだけ実行する。

set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$HERE/harness-setup-state.sh"
REPO="${PROVENANCE_ROOT:-$(cd "$HERE/../../../.." && pwd)}"   # harness-setup-state.sh:21 と同じ既定の置き場
REAL_STATE="$REPO/.tmp/harness-setup/state.json"
PASS=0; FAIL=0
PY=""
for c in python3 python py; do
  p="$(command -v "$c" 2>/dev/null)" || continue
  case "$p" in */WindowsApps/*|*\\WindowsApps\\*) continue ;; esac
  "$c" -c "print(1)" >/dev/null 2>&1 && { PY="$c"; break; }
done
[ -n "$PY" ] || { echo "FATAL: テスト実行に python が必要"; exit 2; }
export PYTHONUTF8=1

real_sig() { if [ -f "$REAL_STATE" ]; then "$PY" -c "import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" "$REAL_STATE"; else echo "absent"; fi; }
BEFORE="$(real_sig)"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
export HARNESS_SETUP_STATE_DIR="$TMP/state"
mkdir -p "$HARNESS_SETUP_STATE_DIR" "$TMP/tgt"
STATE="$HARNESS_SETUP_STATE_DIR/state.json"

ok() { PASS=$((PASS+1)); echo "ok - $1"; }
ng() { FAIL=$((FAIL+1)); echo "NG - $1"; [ -n "${2:-}" ] && printf '    %s\n' "$2"; }
field() { "$PY" -c "import json,sys;print(json.load(open(sys.argv[1],encoding='utf-8')).get(sys.argv[2]))" "$STATE" "$1"; }

bash "$SCRIPT" start "$TMP/tgt" >/dev/null 2>&1 || { echo "FATAL: 準備の start が失敗"; exit 2; }
bash "$SCRIPT" phase generated >/dev/null 2>&1 || { echo "FATAL: 準備の phase generated が失敗"; exit 2; }

s1_ok=1; s1_detail=""
for i in 1 2 3; do
  out="$(bash "$SCRIPT" verify --machine FAIL --review PASS 2>&1)"; rc=$?
  [ "$rc" = 2 ] || { s1_ok=0; s1_detail="$s1_detail [$i 回目 rc=$rc]"; }
  case "$out" in *中断*) s1_ok=0; s1_detail="$s1_detail [$i 回目に「中断」: $out]" ;; esac
  case "$out" in *回数で止めない*) : ;; *) s1_ok=0; s1_detail="$s1_detail [$i 回目に「回数で止めない」が無い: $out]" ;; esac
done
[ "$(field fail_count)" = 3 ] || { s1_ok=0; s1_detail="$s1_detail [fail_count=$(field fail_count)]"; }
[ "$(field phase)" = generated ] || { s1_ok=0; s1_detail="$s1_detail [phase=$(field phase)]"; }
if [ "$s1_ok" = 1 ]; then ok "S1 verify が 3 回 FAIL しても中断の文を出さず、回数で止めないと出す"
else ng "S1 verify が 3 回 FAIL しても中断の文を出さず、回数で止めないと出す" "$s1_detail"; fi

bash "$SCRIPT" verify --machine PASS --review PASS >/dev/null 2>&1; rc1=$?
p1="$(field phase)"
bash "$SCRIPT" done >/dev/null 2>&1; rc2=$?
p2="$(field phase)"
if [ "$rc1" = 0 ] && [ "$p1" = verified ] && [ "$rc2" = 0 ] && [ "$p2" = done ]; then
  ok "S2 3 回 FAIL の後も両方 PASS なら verified から done へ進める"
else ng "S2 3 回 FAIL の後も両方 PASS なら verified から done へ進める" "verify rc=$rc1 phase=$p1 / done rc=$rc2 phase=$p2"; fi

AFTER="$(real_sig)"
if [ "$BEFORE" = "$AFTER" ]; then ok "S2b 試験は移植元の実物の state に触れない"
else ng "S2b 試験は移植元の実物の state に触れない" "before=$BEFORE after=$AFTER"; fi

echo "---"
echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
