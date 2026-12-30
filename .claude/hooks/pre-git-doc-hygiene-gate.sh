#!/usr/bin/env bash
# pre-git-doc-hygiene-gate.sh — git commit の前に、文書の読み手の分類と古い文書の残りを確かめる（PreToolUse, Bash と PowerShell）
#
# 規則の本体: .claude/doc-audience.json（人向けは docs/ の HTML・JSON、エージェント向けは md か JSON）と、
#   課題 CR-111・CR-187（実装と docs の対応表 .claude/doc-coverage.json）。検査は隣の doc_hygiene.py。
# 2 つの動き: この repo（ROOT）の HEAD か index の doc-audience.json に対応表の鍵 "coverage_config": があるかで分かれる。
#
# 鍵がある時（.git が壊れていて決められない時も）:
#   - 対象は、Bash か PowerShell のツールのコマンドで、1 行の中に語 git、その後ろに語 commit がある物（引用符などを外した写しでも見る）。
#     大文字・git.exe・引用符やパスや \ の付いた git・間のどのオプションとリダイレクト・引用符で割った語・\ と改行の継続も、これで見つけて止める。
#     git -C commit status のように、オプションの値だけが commit で、命令が status か無しの、Bash の単独のコマンドは対象にしない。
#   - Bash のツールで単独で打った `git commit -m '…'`（-q と -m だけ。別の木は `git -C '<完全パス>' commit -m '…'`）だけを検査して通し、
#     ほかの対象（-a・--amend・path の指定・つないだ書き方・PowerShell など）は検査せずに止める。形の判定は skill_review_narrow.py と同じ物を使う。
#   - 検査するのは commit する木（-C か cwd）の index。この repo の別の worktree はその木を見る。別の repo は通す。
#   - 検査の script は index の版を一時ディレクトリに出して動かす（他の session の編集の途中の版で止まらず、壊れた版の commit は止まる）。
#   - 評価できない時（python が無い・doc_hygiene.py の exit 2・3・時間切れ・全体の期限 45 秒・この python の異常終了など）は止める。
#   - docs/ の変更があり docs/site.json があれば build_portal.py inventory も呼び、leftover・unlisted・missing で止める。index に無い
#     ファイルの leftover・unlisted は知らせるだけ。棚卸しは作業ツリーを読むので、他の session が site.json を書きかけにした時や、
#     links・lead の指すファイルを作業ツリーで消した時に、docs/ を変える自分の commit が止まることがある。棚卸しが評価できない時は知らせて通す。
#   範囲の外（事故を防ぐもので、意図した回避は防がない）: (1) 1 行の中に語 git・語 commit の順で字のまま並ばない物（変数・glob・別名・
#     スクリプトの中・文字コードの引用・`echo commit | xargs git`・複数行に分けた引数の配列・値の中の改行・PowerShell の ` と改行の継続・
#     git の設定で起動するプログラムの中など）と、git merge・revert・cherry-pick・rebase・am・pull。
#     (2) 人の端末と Codex。(3) この判定から commit までの間に別の session が index を変えること。(4) Bash のツールの環境だけに入った
#     GIT_INDEX_FILE・GIT_DIR・GIT_WORK_TREE。ここに当たる commit は、課題を終えた時と引継ぎの前の `doc_hygiene.py check --all` で後から見る。
#     ただし --all は、消した path への参照（H-3）を知らせるだけで違反に数えず、範囲を狭める変更（H-5e）と実装だけを直した変更（H-6）を見ない。
#     この 3 つは `doc_hygiene.py check --staged --base <前の commit>` で見る（検査ごとの条件は doc_hygiene.py の先頭の説明）。棚卸しは
#     `build_portal.py inventory docs/site.json` で見る。一覧の作り直し漏れ（H-7）と読めない docs の JSON（H-8）は、push の後の CI の verify が
#     受け持つ。この sh と、棚卸しの build_portal.py は作業ツリーの版で動く（H-7 の build_portal.py は index の版）。
#     文字列に git と commit が並ぶだけの読むコマンド（`rg "git commit"` など）も止まるので、Grep・Read・Write のツールを使う。
#
# 鍵が無い時（評価できない時は知らせて通す。--staged と --all の検査は、設定も作業ツリーでなく index の版を読む）:
#   - Bash ツール以外、git commit を含まないコマンドでは何もしない。見つける書き方（照合は隣の skill_review_narrow.py の find_commits。大文字と
#     小文字を区別する）: git と commit が空白でつながる物。間に、-C・-c・--git-dir・--work-tree・--namespace と値（引用符なし・'…'・"…"）、
#     = の付いたオプション、値の無いオプションが並んでよい。git の前に ; & | ( ` 引用符 改行 があってよく、値の中に改行があってもよい。
#     git -C commit status のように、オプションの値だけが commit で、命令が status か無しの単独のコマンドは対象にしない。
#   - 照合の部品が使えない時は、commit とみなし、--staged と --worktree の両方を見て知らせる（--amend の文字列があれば、基準は HEAD^）。
#     その間の限界: 入力に git と commit の文字列がある、読むだけのコマンドも見る。docs/ の変更が stage にだけある時は棚卸しをしない。
#     文に --amend とあるだけの commit では、HEAD で足した file を消す時の古い参照を見つけない。
#   - commit のコマンドからモードを選ぶ: -a・--all は --worktree、
#     path の指定・-o・-i は --staged（知らせる）、それ以外は --staged。--amend は差分の基準を HEAD^ にする。読めないコマンドは --staged にして知らせる。
#   - doc_hygiene.py check が exit 1 なら止める。docs の棚卸しも同じ。評価できない時は止めず、systemMessage で知らせて通す。
#   - 限界: 同じ Bash の呼び出しの中で git rm・git add をしてから commit すると、hook の時点では変更が無く見逃す。`git -C <別の repo> commit` でも ROOT を検査する。
#     上に無い言い換えは全部見ない。例: git.exe・"git"・パスや \ の付いた git・大文字、引用符の付いた命令の語（git 'commit'）、引用符などで割った語、
#     引用符の中に空白があり外にも続きのある値（-c user.name="A B"、-C "C:/a b"/c）、空白を \ で逃がした値、git と commit の間の行の継続と
#     リダイレクト、--config-env のような上の 5 つのほかの値つきオプション、{git … や )git …、変数や展開・文字コードで組み立てた語、
#     -c alias.x=… で作った別名。コマンドの文字列に出ない物（スクリプトの中身・git の設定にある別名・git の設定で起動するプログラムの中の
#     commit）と、merge・revert・cherry-pick・rebase・am・pull が作る commit も見ない。
# doc-audience.json が作業ツリー・index・HEAD のどこにも無い repo では何もしない。
# 試験用の継ぎ目（本番では設定しない）: DOC_HYGIENE_TODAY（inventory の日付）、DOC_HYGIENE_TIMEOUT_SEC（検査 1 つを待つ秒数。既定 20）、
#   DOC_HYGIENE_DEADLINE_SEC（鍵がある時の全体の期限。既定 45。settings.json の timeout 60 より短くする）、DOC_HYGIENE_INVENTORY（inventory の代わり）、
#   DOC_HYGIENE_CHECKER（doc_hygiene.py の代わり）、DOC_HYGIENE_PYTHONS（探す python の名前）、DOC_HYGIENE_TEST_GATE_CRASH（この python を 7 で終わらせる）、
#   DOC_HYGIENE_TEST_GIT_FAIL（git の副コマンド名。棚卸しの前後のその git を失敗と扱う）。検査の側の DOC_HYGIENE_TEST_RAISE は doc_hygiene.py の先頭のコメント。
# python は全部 -S（site を読まない）で起動する。負荷の高い時に site を読むだけで 5 秒を超え、時間切れになるため（CR-154）。検査と棚卸しの script は
#   標準ライブラリだけを使う。外の module を import すると、検査は止まり（鍵がある時）、棚卸しは評価できないと知らせる。
# リポジトリのルート: CLAUDE_PROJECT_DIR > この script の位置（.claude/hooks/ の 2 つ上）。
# hook の外で通る時: bash が起動できない時、settings.json の timeout 60 秒を超えた時、この sh が壊れて 2 でない終了コードで終わった時（bash の構文の
#   誤りは 2 で終わるので、逆に全 session の commit が止まる）。通った commit を後から見る方法は、上の「範囲の外」に書いた。
# 登録に onFailure: "block" を付けない理由: matcher が Bash と PowerShell の全部なので、bash や hook の起動の失敗だけで、直すためのコマンドも含めて
#   全 session のコマンドが止まるのを避ける。
# 緊急時に外すのは人（リポジトリの管理者）が行う: .claude/settings.json の PreToolUse にある本 hook の登録を外す。

set -uo pipefail
SECONDS=0
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHECKER="${DOC_HYGIENE_CHECKER:-$HERE/doc_hygiene.py}"
INVENTORY="${DOC_HYGIENE_INVENTORY:-$HERE/../skills/docs-portal-html/scripts/build_portal.py}"
ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$HERE/../.." && pwd)}"
DEADLINE="${DOC_HYGIENE_DEADLINE_SEC:-45}"
AUD=".claude/doc-audience.json"
INPUT="$(cat)"
# 前段: 引用符などを消して小文字にした写しに git と commit が無ければ、何も起動せずに終わる
LOW="${INPUT,,}"
for ch in '"' "'" '`' '^' "\\"; do LOW="${LOW//"$ch"/}"; done
case "$LOW" in *git*) ;; *) exit 0 ;; esac
case "$LOW" in *commit*) ;; *) exit 0 ;; esac

# hook の環境の GIT_INDEX_FILE などに左右されずに ROOT を見る
root_git() { (unset GIT_INDEX_FILE GIT_DIR GIT_WORK_TREE; git -C "$ROOT" "$@" 2>/dev/null); }
KEYED=""
KEY_RE='"coverage_config"[[:space:]]*:'  # 値の文に鍵の名前が出るだけの時は当たらない
if root_git rev-parse --git-dir >/dev/null; then
  [[ -f "$ROOT/$AUD" ]] || root_git cat-file -e ":$AUD" || root_git cat-file -e "HEAD:$AUD" || exit 0
  for spec in "HEAD:$AUD" ":$AUD"; do
    [[ "$(root_git show "$spec")" =~ $KEY_RE ]] && KEYED=1
  done
elif [[ ! -e "$ROOT/.git" && ! -f "$ROOT/$AUD" ]]; then
  exit 0  # git の repo でなく、設定も無い所
else
  KEYED=1  # .git が壊れているなど、確かめられない時は、鍵があるとみなす
fi

stop_json() {  # 鍵がある時に止める。$1 は固定の文（引用符と \\ を含めない）
  printf '%s\n' "{\"hookSpecificOutput\": {\"hookEventName\": \"PreToolUse\", \"permissionDecision\": \"deny\", \"permissionDecisionReason\": \"[doc-hygiene] 対応表の鍵が有効なので、評価できない commit を止めます: $1。python .claude/hooks/doc_hygiene.py check --staged を手で走らせて原因を直し、commit し直してください。原因が分からない時は利用者に報告してください（hook の登録を外すのは人だけです）。\"}}"
}

PYTHON=""
for cand in ${DOC_HYGIENE_PYTHONS:-python3 python py}; do
  p="$(command -v "$cand" 2>/dev/null)" || continue
  case "$p" in
    */WindowsApps/*|*\\WindowsApps\\*) continue ;;
  esac
  if "$cand" -S -c "print(1)" >/dev/null 2>&1; then
    PYTHON="$cand"; break
  fi
done
if [[ -z "$PYTHON" ]]; then
  if [[ -n "$KEYED" ]]; then
    stop_json "python が無い"
  else
    echo '{"systemMessage": "[doc-hygiene] python が見つからないため、git commit の前の文書の検査を評価できない（止めていません）。"}'
  fi
  exit 0
fi
export PYTHONUTF8=1

IFS= read -r -d '' PYSCRIPT <<'PY'
import datetime, json, os, posixpath, re, shlex, shutil, signal, subprocess, sys, tempfile, time, unicodedata
T0 = time.monotonic()
root, checker, inventory, keyed, total, used, here = sys.argv[1:8]
sys.dont_write_bytecode = True
if os.environ.get("DOC_HYGIENE_TEST_GATE_CRASH"):
    sys.exit(7)  # 試験用: 異常終了を模す
PFX = "[doc-hygiene] "
AUD = ".claude/doc-audience.json"
try:
    TIMEOUT = float(os.environ.get("DOC_HYGIENE_TIMEOUT_SEC") or 20)
except ValueError:
    TIMEOUT = 20.0


def deny(reason):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}, ensure_ascii=False))
    sys.exit(0)


def emit(denies, notes, notice=None):
    if denies:
        shown = denies[:10] + ([f"ほか {len(denies) - 10} 件"] if len(denies) > 10 else [])
        deny(PFX + "git commit の前に直すものがあります。\n" + "\n".join(shown)
             + "\n直し方: 各行に手当てが書いてあればそのとおりにする。参照（H-3）は、直すか消す。検査を弱める変更（H-5e）は、元に戻すか、利用者の判断の項目にする。規則が合わない時は .claude/doc-audience.json を理由つきで直す（hook の登録を外すのは人）。"
             + ("\n" + notice if notice else ""))
    msgs = notes + ([notice] if notice else [])
    if msgs:
        print(json.dumps({"systemMessage": PFX + " / ".join(msgs) + "（止めていません）"}, ensure_ascii=False))
    sys.exit(0)


def stop(why):
    if why.endswith(("（TimeoutExpired）", "秒を過ぎた")):
        why += "（機械の負荷による時間切れのことがあるので、まず同じ commit を打ち直す。続く時だけ次のとおりにする）"
    deny(PFX + "対応表の鍵が有効なので、評価できない commit を止めます: " + why
         + "。python .claude/hooks/doc_hygiene.py check --staged を手で走らせて原因を直し、commit し直してください。"
         "原因が分からない時は利用者に報告してください（hook の登録を外すのは人だけです）。")


def stop_form(why):
    deny(PFX + "この repo の commit は、Bash のツールで git commit -m '…' を単独で打つ形だけを検査して通します（" + why + "）。"
         "git add は別の呼び出しにし、つなぐ・-a・--amend・path の指定・包む書き方はやめて打ち直してください。"
         "別の repo と別の worktree は git -C '<C:/ から始まる完全パス>' commit -m '…'。"
         "index の全部が commit されるので、先に git diff --cached --name-only で自分の物だけかを確かめてください"
         "（他の session の物がある時の手順は AGENTS.md）。commit を打つつもりが無く、文字列に git と commit が並んだだけの時は、"
         "Grep・Read・Write のツールを使ってください。")


# >>> is_target
GIT_WORD = re.compile(r"(?<![\w.-])git(?:\.exe)?(?![\w./-])", re.ASCII)
COMMIT_WORD = re.compile(r"(?<![\w./-])commit(?![\w./-])", re.ASCII)


def is_target(cmd):
    """1 行の中に語 git、その後ろに語 commit があるか。引用符などを消した・空白に替えた・\\ を / に替えた写しの 3 つで見る。"""
    s = cmd.replace("\\\r\n", " ").replace("\\\n", " ").lower()
    copies = (re.sub(r"[\"'`^\\]", "", s), re.sub(r"[\"'`^\\]", " ", s), re.sub(r"[\"'`^]", "", s.replace("\\", "/")))
    for line in "\n".join(copies).split("\n"):
        m = GIT_WORD.search(line)
        if m and COMMIT_WORD.search(line, m.end()):
            return True
    return False
# <<< is_target


def keyed_main(ev):
    """鍵がある時の判定。止める・知らせる・何も出さないのどれかで終わる。"""
    tool = ev.get("tool_name") if isinstance(ev, dict) else None
    if ev is None or (tool in ("Bash", "PowerShell") and not isinstance((ev.get("tool_input") or {}).get("command"), str)):
        stop("hook の入力を読めない")
    if tool not in ("Bash", "PowerShell"):
        sys.exit(0)
    cmd = ev["tool_input"]["command"]
    if not is_target(cmd):
        sys.exit(0)
    if tool == "PowerShell":
        stop_form("PowerShell のツールで打っている")
    for k in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE"):
        if os.environ.get(k):
            stop(f"hook の環境に {k} がある")

    deadline = T0 + float(total) - float(used)

    def run(args, cwd, most):
        """(stdout の bytes, 終了コード)。most 秒か全体の期限を過ぎたら、子のプロセスの木ごと止めて TimeoutExpired。"""
        left = deadline - time.monotonic()
        if left <= 0:
            raise subprocess.TimeoutExpired(args[0], 0)
        p = subprocess.Popen(args, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"), start_new_session=os.name != "nt")
        try:
            return p.communicate(timeout=min(most, left))[0], p.returncode
        except subprocess.TimeoutExpired:
            kill_tree(p)
            raise

    def timeout_why(what):
        late = deadline - time.monotonic() <= 0
        return f"全体の期限 {float(total):g} 秒を過ぎた" if late else what + " を評価できない（TimeoutExpired）"

    def git(cwd, *a):
        out, rc = run(["git", "-C", cwd, "-c", "diff.autoRefreshIndex=false", "-c", "core.quotepath=off", *a], None, 5.0)
        return rc, out

    def index_text(tree, rel):
        """index の版の bytes。index に無い時は None。衝突中・読めない時は stop。"""
        rc, out = git(tree, "ls-files", "-s", "-z", "--", rel)
        rows = [r.split(b"\t", 1)[0].split(b" ") for r in out.split(b"\0") if r]
        if rc == 0 and not rows:
            return None
        if rc == 0 and [r[2] for r in rows] == [b"0"]:
            rc, out = git(tree, "cat-file", "blob", rows[0][1].decode("ascii"))
            if rc == 0:
                return out
        stop(f"検査の script を読めない（{posixpath.basename(rel)}）")

    def script(rel, trees, td):
        """trees の index の版を順に探し、無ければその木の作業ツリーの版を使う。一時ディレクトリに写したパスを返す。"""
        for t in trees:
            data = index_text(t, rel)
            if data is not None:
                break
        else:
            try:
                with open(os.path.join(trees[0], rel), "rb") as f:
                    data = f.read()
            except OSError:
                stop(f"検査の script を読めない（{posixpath.basename(rel)}）")
        path = os.path.join(td, posixpath.basename(rel))
        with open(path, "wb") as f:
            f.write(data)
        return path

    td = tempfile.mkdtemp(prefix="doc-hygiene-")
    try:
        narrow = load_narrow(script(".claude/hooks/skill_review_narrow.py", [root], td))
        if narrow.hit_only_in_value(cmd, is_target):
            sys.exit(0)
        where = commit_place(cmd, narrow)
        tree = find_tree(where, ev.get("cwd"), git)
        if tree is None:
            sys.exit(0)  # 別の repo
        texts = [git(tree, "show", spec + AUD) for spec in ("HEAD:", ":")]
        tree_key = any(rc == 0 and re.search(rb'"coverage_config"\s*:', out) for rc, out in texts)
        if all(rc != 0 for rc, _ in texts) and not os.path.isfile(os.path.join(tree, AUD)):
            sys.exit(0)
        chk = os.environ.get("DOC_HYGIENE_CHECKER") or script(".claude/hooks/doc_hygiene.py", [tree, root], td)
        denies, notes = check_staged(chk, tree, tree_key, lambda args: run(args, tree, TIMEOUT), timeout_why)
        take_inventory(tree, tree_key, git, lambda args: run(args, tree, TIMEOUT),
                       lambda: deadline - time.monotonic(), denies, notes)
    except subprocess.TimeoutExpired:
        stop(timeout_why("git"))
    finally:
        shutil.rmtree(td, ignore_errors=True)
    emit(denies, notes)


def kill_tree(p):
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        else:
            os.killpg(p.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        p.kill()
    try:
        p.communicate(timeout=1)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass


def load_narrow(path):
    import importlib.util
    try:
        spec = importlib.util.spec_from_file_location("skill_review_narrow", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod._words, mod.plain_git, mod.hit_only_in_value
        return mod
    except (Exception, SystemExit):
        stop("検査の script を読めない（skill_review_narrow.py）")


def commit_place(cmd, narrow):
    """決まった形なら -C のパス（無ければ None）を返す。ほかは止める。"""
    words, path = narrow._words(cmd), None
    if isinstance(words, str):
        stop_form(words)
    if words[:1] == [("git", False)] and words[1:2] == [("-C", False)] and len(words) > 2:
        if words[3:4] != [("commit", False)]:
            stop_form("-C のパスの後ろが commit でない")
        path = words[2][0]
        cmd = "git commit " + " ".join("'" + w.replace("'", "'\"'\"'") + "'" for w, _quoted in words[4:])
    kind, why = narrow.plain_git(cmd)
    if kind != "commit":
        stop_form(why or "commit でない")
    return path


def find_tree(path, cwd, git):
    """commit する木の一番上。別の repo なら None。決められない時は止める。"""
    def top_and_common(at):
        rc, out = git(at, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir")
        rows = out.decode("utf-8", "replace").splitlines()
        if rc != 0 or len(rows) != 2:
            stop("木を決められない")
        return rows[0], os.path.normcase(os.path.realpath(rows[1]))
    if not isinstance(cwd, str) or not os.path.isdir(cwd):
        stop("木を決められない")
    if path is not None and os.name == "nt":
        path = re.sub(r"^/([A-Za-z])(?=/|$)", r"\1:", path)
        path += "/" if path.endswith(":") else ""
    top, common = top_and_common(cwd if path is None else os.path.join(cwd, path))
    return top if common == top_and_common(root)[1] else None


def check_staged(chk, tree, tree_key, run, timeout_why):
    """(止める行, 知らせる文)。木に鍵がある時、評価できなければここで止める。"""
    try:
        out, rc = run([sys.executable, "-S", chk, "check", "--staged", "--root", tree])
    except subprocess.TimeoutExpired:
        why = timeout_why("doc_hygiene.py")
    else:
        lines = out.decode("utf-8", "replace").splitlines()
        found = [x for x in lines if x.startswith("VIOLATION ")]
        if rc == 1 and found:
            return found, []
        if rc == 1:
            why = "doc_hygiene.py が違反の行を出さずに終了コード 1 で終わった"
        elif rc != 0:
            why = f"doc_hygiene.py が終了コード {rc} で終わった"
        elif tree_key and not any(x.startswith("SUMMARY ") and " unregistered=" in x for x in lines):
            why = "doc_hygiene.py が対応表を検査していない（古い版の可能性）"
        else:
            return [], []
    if tree_key:
        stop(why)
    return [], [why + "ので評価できない"]


def take_inventory(tree, tree_key, git, run, left, denies, notes):
    """docs の棚卸し。denies と notes に足す。評価できない時は知らせるだけ。"""
    def seam_git(*a):
        if os.environ.get("DOC_HYGIENE_TEST_GIT_FAIL") == a[0]:
            return 1, b""  # 試験用: 失敗を模す
        try:
            return git(tree, *a)
        except subprocess.TimeoutExpired:
            return 1, b""

    def key(p):
        p = unicodedata.normalize("NFC", p)
        return p.lower() if os.name == "nt" else p
    if not os.path.isfile(os.path.join(tree, "docs", "site.json")):
        return
    if left() <= 0:
        notes.append("時間が足りないので、docs の棚卸しをしていない")
        return
    base = "HEAD" if seam_git("rev-parse", "--verify", "-q", "HEAD^{commit}")[0] == 0 else "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
    rc, out = seam_git("diff", "--name-only", "-z", "--cached", base)
    if rc != 0:
        notes.append("docs の棚卸しの前の git diff を評価できない（時間切れか失敗）ので、棚卸しをしていない")
        return
    if not any(x.startswith(b"docs/") for x in out.split(b"\0")):
        return
    today = os.environ.get("DOC_HYGIENE_TODAY") or datetime.date.today().isoformat()
    if left() <= 0:
        notes.append("時間が足りないので、docs の棚卸しをしていない")
        return
    try:
        out, rc = run([sys.executable, "-S", inventory, "inventory", "docs/site.json", "--today", today])
    except subprocess.TimeoutExpired:
        notes.append("docs の棚卸しを評価できない（TimeoutExpired）")
        return
    lines = out.decode("utf-8", "replace").splitlines()
    found = [x for x in lines if re.match(r"CANDIDATE (leftover|unlisted|missing) ", x)]
    if rc not in (0, 1) or (rc == 1 and not any(x.startswith("CANDIDATE ") for x in lines)):
        notes.append(f"docs の棚卸し（build_portal.py inventory）が終了コード {rc} で終わったので評価できない")
        return
    tracked = None
    if found and tree_key:
        rc, out = seam_git("ls-files", "-z")
        tracked = {key(x) for x in out.decode("utf-8", "replace").split("\0") if x} if rc == 0 else None
    for x in found:
        m = re.match(r"CANDIDATE (?:leftover|unlisted) (.+): ", x)
        loose = (tracked is not None and m and "\\" not in m.group(1)
                 and key(posixpath.normpath("docs/" + m.group(1))) not in tracked)
        (notes if loose else denies).append("docs の棚卸し: " + x + ("（index に無いファイル）" if loose else ""))


raw = sys.stdin.read()
try:
    ev = json.loads(raw) if raw.strip() else {}
except ValueError:
    ev = None
if keyed:
    keyed_main(ev)
if not isinstance(ev, dict) or ev.get("tool_name") != "Bash":
    sys.exit(0)
ti = ev.get("tool_input")
cmd = ti.get("command") if isinstance(ti, dict) else None
if not isinstance(cmd, str):
    sys.exit(0)


# ---------------------------------------------------------------- 鍵が無い時（今までどおり）
sys.path.insert(0, here)
try:
    import skill_review_narrow as narrow
    commits = [] if narrow.hit_only_in_value(cmd, narrow.find_commits) else narrow.find_commits(cmd)
except (Exception, SystemExit):  # 部品が無い・壊れている・古い時は、commit とみなして検査する（見逃さない）
    commits = None
if commits == []:
    sys.exit(0)

VALUE_LONG = {"--message", "--file", "--author", "--date", "--trailer", "--reuse-message", "--reedit-message",
              "--fixup", "--squash", "--template", "--cleanup", "--pathspec-from-file"}
VALUE_SHORT = set("mFcCt")
END = {";", "&&", "||", "|", "&", ")", ";;", "|&"}
REDIRECT = {">", ">>", "<", ">&", "<&", "&>", "&>>", ">|"}
MSG_UNPARSED = "commit のコマンドを読めなかったので stage 済みの変更だけを見た"
MSG_PATHSPEC = "path を指定した commit なので、stage 済みの変更だけを見た"


def first_line(rest):
    """引用符の外の最初の改行までを返す。引用符が閉じない時は None。"""
    q, i = None, 0
    while i < len(rest):
        ch = rest[i]
        if q:
            if ch == "\\" and q == '"':
                i += 2  # 二重引用符の中のエスケープは次の 1 文字ごと飛ばす（\" で引用符を閉じない）
                continue
            if ch == q:
                q = None
        elif ch in "'\"":
            q = ch
        elif ch == "\n":
            return rest[:i]
        i += 1
    return None if q else rest


def choose(rest):
    """(mode, amend, notice) を返す。"""
    if "<<" in rest:
        return "staged", False, MSG_UNPARSED
    line = first_line(rest)
    if line is None:
        return "staged", False, MSG_UNPARSED
    try:
        lx = shlex.shlex(line, posix=True, punctuation_chars=True)
        lx.whitespace_split = True
        toks = list(lx)
    except ValueError:
        return "staged", False, MSG_UNPARSED
    args = []
    for t in toks:
        if t in END:
            break
        args.append(t)
    # リダイレクト: 引用符の外の記号のトークン（shlex が記号だけで返した物）と、直前の数字だけのトークン、
    # 直後の 1 トークンを捨てる。引用符の中の > < はメッセージの一部なので見ない
    kept, i = [], 0
    while i < len(args):
        t = args[i]
        if t in REDIRECT:
            if kept and kept[-1].isdigit():
                kept.pop()
            i += 2
            continue
        kept.append(t); i += 1
    all_, amend, paths, i = False, False, False, 0
    while i < len(kept):
        t = kept[i]
        if t == "--":
            paths = paths or i + 1 < len(kept)
            break
        if t.startswith("--"):
            name = t.split("=", 1)[0]
            if name == "--all":
                all_ = True
            elif name in ("--only", "--include"):
                paths = True
            elif name == "--amend":
                amend = True
            elif name in VALUE_LONG and "=" not in t:
                i += 1
        elif re.fullmatch(r"-[A-Za-z]+", t):
            body = t[1:]
            for j, ch in enumerate(body):
                if ch == "a":
                    all_ = True
                elif ch in "oi":
                    paths = True
                elif ch in VALUE_SHORT:
                    if j == len(body) - 1:
                        i += 1
                    break
        elif not t.startswith("-"):
            paths = True
        i += 1
    if paths:
        return "staged", amend, MSG_PATHSPEC
    return ("worktree" if all_ else "staged"), amend, None


if commits is None:  # コマンドを読めないので、どのモードの変更も見る
    modes, amend, notice = ("staged", "worktree"), "--amend" in cmd, MSG_UNPARSED
else:
    mode, amend, notice = choose(cmd[commits[0][1]:])
    modes = (mode,)
denies, notes = [], []


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=TIMEOUT)


GIT_ENV = dict(os.environ, GIT_OPTIONAL_LOCKS="0")


def git_ok(*a):
    # 読むだけ: index の stat を更新しない（diff.autoRefreshIndex=false）・index.lock を取らない（GIT_OPTIONAL_LOCKS=0）
    if a and os.environ.get("DOC_HYGIENE_TEST_GIT_FAIL") == a[0]:
        return 1, ""  # 試験用: 時間切れ・失敗を模す
    try:
        p = subprocess.run(["git", "-C", root, "-c", "diff.autoRefreshIndex=false", *a], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=GIT_ENV, timeout=min(TIMEOUT, 5.0))
    except Exception:
        return 1, ""
    return p.returncode, p.stdout


base = "HEAD^" if amend else "HEAD"
if git_ok("rev-parse", "--verify", "-q", base + "^{commit}")[0] != 0:
    base = None
for mode in modes:
    args = [sys.executable, "-S", checker, "check", "--" + mode, "--root", root]
    if amend:
        args += ["--base", "HEAD^"]  # HEAD^ が無い（root の commit の amend）時は、検査の側が空の木にする
    try:
        p = run(args, root)
        found = [l for l in p.stdout.splitlines() if l.startswith("VIOLATION ")]
        if p.returncode == 1 and found:
            denies += found
            break  # 2 つとも回すと、settings.json の timeout を超えて、見つけた違反を出せないことがある
        elif p.returncode == 1:
            notes.append("doc_hygiene.py が違反の行を出さずに終了コード 1 で終わったので評価できない")
        elif p.returncode != 0:
            notes.append(f"doc_hygiene.py が終了コード {p.returncode} で終わったので評価できない")
    except Exception as ex:
        notes.append(f"doc_hygiene.py を評価できない（{type(ex).__name__}）")

site = os.path.join(root, "docs", "site.json")
if os.path.isfile(site) and not (denies and commits is None):
    dargs = ["diff", "--name-only", "-z"] + (["--cached"] if mode == "staged" else []) + \
        [base or "4b825dc642cb6eb9a060e54bf8d69288fbee4904"]
    rc, out = git_ok(*dargs)
    if rc != 0:
        notes.append("docs の棚卸しの前の git diff を評価できない（時間切れか失敗）ので、棚卸しをしていない")
    elif any(x.startswith("docs/") for x in out.split("\0")):
        today = os.environ.get("DOC_HYGIENE_TODAY") or datetime.date.today().isoformat()
        try:
            q = run([sys.executable, "-S", inventory, "inventory", "docs/site.json", "--today", today], root)
            lines = q.stdout.splitlines()
            kind = [l for l in lines if re.match(r"^CANDIDATE (leftover|unlisted|missing) ", l)]
            if kind and q.returncode in (0, 1):
                denies += [f"docs の棚卸し: {l}" for l in kind]
            elif q.returncode == 1 and not any(l.startswith("CANDIDATE ") for l in lines):
                notes.append("docs の棚卸し（build_portal.py inventory）が終了コード 1 で候補の行が無いので評価できない")
            elif q.returncode not in (0, 1):
                notes.append(f"docs の棚卸し（build_portal.py inventory）が終了コード {q.returncode} で終わったので評価できない")
        except Exception as ex:
            notes.append(f"docs の棚卸しを評価できない（{type(ex).__name__}）")

emit(denies, notes, notice)
PY
OUT="$("$PYTHON" -S -c "$PYSCRIPT" "$ROOT" "$CHECKER" "$INVENTORY" "$KEYED" "$DEADLINE" "$SECONDS" "$HERE" <<<"$INPUT")"
rc=$?
if [[ $rc -ne 0 ]] || [[ -n "$OUT" && "$OUT" != "{"* ]]; then
  if [[ -n "$KEYED" ]]; then
    stop_json "gate の python が終了コード $rc で終わった"
  else
    echo "{\"systemMessage\": \"[doc-hygiene] 検査の python が終了コード $rc で終わったため、git commit の前の文書の検査を評価できない（止めていません）。\"}"
  fi
elif [[ -n "$OUT" ]]; then
  printf '%s\n' "$OUT"
fi
exit 0
