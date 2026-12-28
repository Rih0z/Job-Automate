#!/usr/bin/env bash
# pre-git-commit-identity-gate.sh — 会社のアドレスが作者か committer になる git commit を止める（PreToolUse, Bash と PowerShell）
#
# 決まり: CLAUDE.md の KH-0025。課題は CR-168。判定の本体は隣の commit_identity.py、試験は test_pre_git_commit_identity_gate.py。
# 設定: .claude/commit-identity.local.json（gitignore する。端末ごとに作る）。形は {"blocked_domains": ["example.com"]}。
#   会社のドメインを 1 つ以上書く。下位のドメインにも当たる。ルートに無い worktree では、主の作業ツリーの物を使う。
#   無い時は止めずに知らせる。形が違う時は止める。設定を消す・ドメインを減らすのは、hook の登録を外すのと同じく人が決める。
# 動き:
#   - 対象は、1 行の中に語 git とその後ろの語 commit がある物と、git の次がオプションで後ろの行に語 commit がある物。
#     大文字・git.exe・引用符やパスや \ の付いた git・間のどのオプションとリダイレクト・引用符で割った語・\ や PowerShell の ` と改行の継続・
#     値の中の改行も、これで見つける（本体の mentions_commit）。
#     git -C commit status のように、オプションの値だけが commit で、命令が status か無しの、Bash の単独のコマンドは対象にしない。
#   - Bash のツールで単独で打った git commit は、その repo の git var の作者と committer を設定と照らす。別の repo は
#     git -C '<完全パス>' commit …。付けてよいのは -q・-s・-n（--no-verify）・-m・-F と長い綴り、-- の後ろのパス、前置きの
#     <大文字の名前>_GATE…= と GIT_INDEX_FILE=、先頭の test "$(git rev-parse HEAD)" = '<40 桁>' && だけ（一覧は本体の commit_form）。
#     ほかの書き方は、作者を確かめられないので止める。
#   - 評価できない時（git の時間切れ・想定外の終了・本体の異常終了など）は、設定があれば止める。公開した履歴は書き換えないので、
#     通した後では直せないため。repo の外と、git がアドレスを決められない時は、commit も失敗するので何も出さない。
#   - アドレス・ドメイン・名前・パス・コマンドの本文は出力に出さない。ファイルは書かない。
# 既知の限界（事故を防ぐもので、意図した回避は防がない）:
#   1. コマンドの文字列に語 git と commit がそのまま現れない書き方（変数や展開・文字コードの引用・git の設定にある別名・script の中の commit・git の設定で起動するプログラムの中の commit、語の途中の行の継続、
#      git の直後にオプションでない物を置いて行を分ける書き方など）。
#   2. commit を作るほかの命令（merge・revert・cherry-pick・rebase・am・pull・commit-tree）と、元の作者を引き継ぐ commit。
#   3. 人の端末、Codex、ほかのリポジトリから起動した session。
#   4. Bash のツールの環境だけに入った GIT_AUTHOR_EMAIL など。
#   5. この判定から commit までの間に設定が変わること。
#   6. この hook が起動しない時と、settings.json の timeout 30 秒を超えた時（git は最大 4 回・1 回 5 秒）。
#   なので、repo ごとの git config（user.email・user.useConfigOnly=true）は省かない。
# 登録に onFailure: "block" を付けない理由: matcher が Bash と PowerShell の全部なので、bash の起動の失敗だけで、直すためのコマンドも止まる。
# 試験用の継ぎ目（本番では設定しない）: COMMIT_IDENTITY_PYTHONS（探す python の名前）、COMMIT_IDENTITY_GIT（呼ぶ git）、
#   COMMIT_IDENTITY_GIT_TIMEOUT_SEC（git 1 回を待つ秒数。既定 5）、COMMIT_IDENTITY_TEST_CRASH（本体を 7 で終わらせる）。

set -uo pipefail
INPUT="$(cat)"
# 前段: 引用符などを消した写しに git と commit が（大文字と小文字を区別せずに）無ければ終わる。
# 全部のコマンドで動くので、ここまでは cat のほかにプロセスを起動しない
LOW="$INPUT"
for ch in '"' "'" '`' '^' "\\"; do LOW="${LOW//"$ch"/}"; done
shopt -s nocasematch
case "$LOW" in *git*) ;; *) exit 0 ;; esac
case "$LOW" in *commit*) ;; *) exit 0 ;; esac
shopt -u nocasematch
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${CLAUDE_PROJECT_DIR:-${HERE%/.claude/*}}"  # この file が .claude/ の下の directory の中なら、一番近い .claude の親

# 本体が動かない時。設定があるか、worktree（主の作業ツリーの設定の有無を確かめられない）なら止め、ほかは知らせる。
# 文は ASCII の JSON。訳 1（止める）: 「[commit-identity] 作者のアドレスを評価できないので止めます: python が見つからないか、commit_identity.py が異常終了した。同じコマンドを打ち直し、続く時は利用者に報告してください。（設定と hook の登録を弱めるのは人だけ。決まり: CLAUDE.md の KH-0025）」 訳 2（知らせる）: 「[commit-identity] .claude/commit-identity.local.json が無く、python も動かないので、commit の作者のアドレスを確かめていない（止めていません）。」
fallback() {
  if [[ -e "$ROOT/.claude/commit-identity.local.json" || -f "$ROOT/.git" ]]; then
    printf '%s\n' '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "[commit-identity] \u4f5c\u8005\u306e\u30a2\u30c9\u30ec\u30b9\u3092\u8a55\u4fa1\u3067\u304d\u306a\u3044\u306e\u3067\u6b62\u3081\u307e\u3059: python \u304c\u898b\u3064\u304b\u3089\u306a\u3044\u304b\u3001commit_identity.py \u304c\u7570\u5e38\u7d42\u4e86\u3057\u305f\u3002\u540c\u3058\u30b3\u30de\u30f3\u30c9\u3092\u6253\u3061\u76f4\u3057\u3001\u7d9a\u304f\u6642\u306f\u5229\u7528\u8005\u306b\u5831\u544a\u3057\u3066\u304f\u3060\u3055\u3044\u3002\uff08\u8a2d\u5b9a\u3068 hook \u306e\u767b\u9332\u3092\u5f31\u3081\u308b\u306e\u306f\u4eba\u3060\u3051\u3002\u6c7a\u307e\u308a: CLAUDE.md \u306e KH-0025\uff09"}}'
  else
    printf '%s\n' '{"systemMessage": "[commit-identity] .claude/commit-identity.local.json \u304c\u7121\u304f\u3001python \u3082\u52d5\u304b\u306a\u3044\u306e\u3067\u3001commit \u306e\u4f5c\u8005\u306e\u30a2\u30c9\u30ec\u30b9\u3092\u78ba\u304b\u3081\u3066\u3044\u306a\u3044\uff08\u6b62\u3081\u3066\u3044\u307e\u305b\u3093\uff09\u3002"}'
  fi
  exit 0
}

# -S: 本体は標準ライブラリだけを使うので、site-packages の .pth を読まない（読むと、起動 1 回に約 1 秒かかる環境がある）
PYTHON=""
for cand in ${COMMIT_IDENTITY_PYTHONS:-python3 python py}; do
  p="$(command -v "$cand" 2>/dev/null)" || continue
  case "$p" in
    */WindowsApps/*|*\\WindowsApps\\*) continue ;;  # Windows の Store を開くだけの置き換え
  esac
  if "$cand" -S -c "print(1)" >/dev/null 2>&1; then
    PYTHON="$cand"; break
  fi
done
[[ -n "$PYTHON" ]] || fallback
export PYTHONUTF8=1
OUT="$(printf '%s' "$INPUT" | "$PYTHON" -S "$HERE/commit_identity.py" "$ROOT" 2>/dev/null)" || fallback
[[ -z "$OUT" ]] || printf '%s\n' "$OUT"
exit 0
