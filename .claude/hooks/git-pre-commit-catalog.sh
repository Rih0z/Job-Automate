#!/usr/bin/env bash
# catalog-gate pre-commit v1
# git-pre-commit-catalog.sh — git の pre-commit hook の入口（CR-143）。
#
# 設計: .tmp/work/cr143/design.md（rev.20）の 3.2。`python .claude/hooks/catalog_gate.py ensure`（SessionStart の hook が実行する）が、
# core.hooksPath が未設定の時にこの file を common dir の hooks/pre-commit へ写す（改行は LF）。core.hooksPath を使う repo では、
# その置き場の pre-commit からこの file を呼ぶ。
# 動作: 本体 catalog_gate.py は、main の作業ツリーの HEAD → refs/heads/main → refs/heads/master の順に catalog_gate.py を持つ
#   最初の commit の版を一時ディレクトリへ書き出して使う（共有の作業ツリーの書きかけの本体で判定しない。linked worktree の hook は
#   GIT_DIR を受け継ぐので `git -C <main> show HEAD:` は使わず、sha から読む）。検査するのは commit する作業ツリーの、commit される
#   index の写し。評価できない時は止める（fail-closed）。
# python は command -v で探すだけで、起動して確かめない（WindowsApps のスタブは除外する）。
# 試験の継ぎ目: CATALOG_GATE_PYTHON（使う python。file 名が python・python3・python3.N・py の時だけ受け付ける）。
# 意図的な回避は AGENTS.md・KH-0013 で禁じる。止めた時の文は回避を案内しない。

set -uo pipefail
GATE_REL=".claude/hooks/catalog_gate.py"
fail() {
  echo "[catalog-gate] $1 ので、カタログの検査を評価できない。止めた${2:+。次の操作: $2}" >&2
  exit 1
}
export GIT_OPTIONAL_LOCKS=0

# 1. commit する作業ツリーの root
TOP="$(git rev-parse --show-toplevel 2>/dev/null)" || fail "作業ツリーの root が分からない（git rev-parse が失敗した）"
[[ -n "$TOP" ]] || fail "作業ツリーの root が分からない"

# 外から中断された時の残りを片づける（1 日より古いもの。.githooks/pre-commit と同じ）
TMPBASE="${TMPDIR:-${TEMP:-/tmp}}"
find "$TMPBASE" -maxdepth 1 \( -name 'catalog-gate-body-*' -o -name 'catalog-gate-*' \) -mtime +0 -exec rm -rf {} + 2>/dev/null || true

# 2. 本体を読む commit を選ぶ（main の作業ツリーの HEAD → main → master の branch）
PORC="$(git worktree list --porcelain 2>/dev/null)" || fail "git worktree list が失敗した"
SHA="$(printf '%s\n' "$PORC" | awk 'NF==0{exit} /^HEAD /{print $2; exit}')"
BODY_SHA=""
for cand in "$SHA" "$(git rev-parse --verify -q 'refs/heads/main^{commit}' 2>/dev/null)" \
            "$(git rev-parse --verify -q 'refs/heads/master^{commit}' 2>/dev/null)"; do
  [[ -z "$cand" || "$cand" =~ ^0+$ ]] && continue
  if git cat-file -e "$cand:$GATE_REL" 2>/dev/null; then BODY_SHA="$cand"; break; fi
done
if [[ -z "$BODY_SHA" ]]; then
  if [[ -f "$TOP/.claude/skills/_shared/best-practices/index.json" || -d "$TOP/.claude/skills/_shared/anthropic-principles" ]]; then
    fail "main の作業ツリーの HEAD にも main・master の branch にも catalog_gate.py が無い" \
      "main の作業ツリーに移植元の .claude/hooks/catalog_gate.py を置いて main で commit する（HEAD の版を使うので、置くだけでは変わらない）"
  fi
  exit 0
fi

B="$(mktemp -d "$TMPBASE/catalog-gate-body-XXXXXX")" || fail "一時ディレクトリを作れない（mktemp が失敗した）"
trap 'rm -rf "$B"' EXIT
git show "$BODY_SHA:$GATE_REL" > "$B/catalog_gate.py" 2>/dev/null \
  || fail "commit ${BODY_SHA:0:12} の catalog_gate.py が読めない"

# 3. python を探す
PY="${CATALOG_GATE_PYTHON:-}"
if [[ -n "$PY" ]]; then
  PY_U="$(cygpath -u "$PY" 2>/dev/null || printf '%s' "$PY")"
  if [[ ! -f "$PY_U" ]] && ! command -v "$PY" >/dev/null 2>&1; then
    fail "python が無い（CATALOG_GATE_PYTHON の指定先が無い）" "CATALOG_GATE_PYTHON に python の場所を指定して commit をやり直す"
  fi
  # 試験の継ぎ目が hook を外す道にならないよう、python の file 名だけを受け付ける（例: true を拒む）
  NAME="$(basename "$PY_U")"
  NAME="${NAME%.exe}"
  case "$NAME" in
    python|python3|python3.[0-9]*|py) ;;
    *) fail "CATALOG_GATE_PYTHON が python でない" "CATALOG_GATE_PYTHON に python の場所を指定して commit をやり直す" ;;
  esac
  [[ -f "$PY_U" ]] && PY="$PY_U"
else
  for cand in python3 python py; do
    p="$(command -v "$cand" 2>/dev/null)" || continue
    case "$p" in
      */WindowsApps/*|*\\WindowsApps\\*) continue ;;
    esac
    PY="$cand"; break
  done
  [[ -n "$PY" ]] || fail "python が無い" "python を PATH に入れるか、CATALOG_GATE_PYTHON に python の場所を指定して commit をやり直す"
fi

# 4. 本体を起動する（trap で B を消すため exec しない）。本体と検査の script は標準ライブラリだけを使うので、-S で site の
#    読み込みを飛ばす（site-packages の .pth が多い端末では起動に 1 秒以上かかり、待ち時間の予算を使うため。.githooks/pre-commit と同じ）
export PYTHONUTF8=1
"$PY" -S "$B/catalog_gate.py" githook pre-commit --root "$TOP" --main-sha "$BODY_SHA" --body-dir "$B"
exit $?
