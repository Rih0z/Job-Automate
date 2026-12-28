"""会社のアドレスの commit を止める hook の本体（CR-168、CLAUDE.md の KH-0025）。

入口の pre-git-commit-identity-gate.sh が、PreToolUse の入力 JSON を標準入力に、リポジトリのルートを引数に渡して呼ぶ。
動き・設定の形・既知の限界は入口の先頭のコメントに書く。
終了コードは 0。結果は標準出力の JSON（止める・知らせる）か、出力なし（通す）。0 以外で終わった時は入口が扱いを決める。
アドレス・ドメイン・名前・パス・コマンドの本文は、どの文にも出さない。
"""
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True  # skill_review_narrow.py の読み込みで .pyc を作らない
CONFIG_REL = ".claude/commit-identity.local.json"
PFX = "[commit-identity] "
WHO = {("作者",): "作者", ("committer",): " committer", ("作者", "committer"): "作者と committer"}
DOMAIN = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+", re.ASCII)


class Unevaluable(Exception):
    """評価できない。文は固定で、パスやコマンドの本文を含めない。"""


# ---------------------------------------------------------------- git もファイルも触らない関数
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
# 上の印の間は pre-git-doc-hygiene-gate.sh の写し（向こうは heredoc の中で import できない）。同じ文であることを試験 T27 が見る。


# git の次が commit か、git の次がオプションで後ろのどこかの行に語 commit がある。オプションの値は読まない。
GIT_THEN_COMMIT = re.compile(r"git(?:\.exe)?\s+commit(?![\w./-])", re.ASCII)
GIT_THEN_OPTION = re.compile(r"git(?:\.exe)?\s+-", re.ASCII)


def mentions_commit(cmd):
    """この hook が見るコマンドか（1 行の中の照合か、行をまたぐ照合に当たる）。"""
    if is_target(cmd):
        return True
    text = re.sub(r"[\"'`^\\]", "", cmd.lower())
    if GIT_THEN_COMMIT.search(text):
        return True
    option = GIT_THEN_OPTION.search(text)  # 最初の 1 つの後ろに、ほかの物の後ろも全部入る。1 つずつ探すと長さの 2 乗の時間が掛かる
    return option is not None and COMMIT_WORD.search(text, option.end()) is not None


def parse_config(data):
    """設定の bytes から会社のドメインの一覧を返す。決まった形でなければ ValueError。"""
    conf = json.loads(data.decode("utf-8-sig"))
    values = conf.get("blocked_domains") if isinstance(conf, dict) else None
    if not isinstance(values, list) or not values:
        raise ValueError("blocked_domains")
    domains = []
    for value in values:
        if not isinstance(value, str):
            raise ValueError("blocked_domains")
        domain = re.sub(r"^@", "", value.strip()).lower()
        if not DOMAIN.fullmatch(domain):
            raise ValueError("blocked_domains")
        domains.append(domain)
    return domains


def native_path(path, windows):
    """git -C のパスを python から開ける形にする。Bash のツールと指す場所が違いうる物は None。"""
    if not windows or not path.startswith("/"):
        return path
    m = re.match(r"/([A-Za-z])(/.*)?$", path, re.DOTALL)
    return m.group(1) + ":" + (m.group(2) or "/") if m else None


def is_blocked(ident, domains):
    """git var の出力（名前 <アドレス> 時刻）のアドレスが会社のドメインか。<…> が無ければ ValueError。"""
    found = re.findall(r"<([^<>]*)>", ident)
    if not found:
        raise ValueError("ident")
    domain = found[-1].rsplit("@", 1)[-1].strip().lower()
    return any(domain == d or domain.endswith("." + d) for d in domains)


# 通す書き方の閉じた一覧（CR-199）。作者と committer を変えない物だけを置く。無い物は止める
HEAD_CHECK = re.compile(r"""test "\$\(git rev-parse HEAD\)" = '[0-9a-f]{40}' && """)
ENV_PREFIX = re.compile(r"(?:[A-Z][A-Z0-9_]*_GATE[A-Z0-9_]*|GIT_INDEX_FILE)=.*", re.ASCII | re.DOTALL)
FLAGS = {"-q", "--quiet", "-s", "--signoff", "-n", "--no-verify"}
WITH_VALUE = {"-m", "--message", "-F", "--file"}


def commit_form(cmd, narrow):
    """(通す形か, -C のパスか None, 通さない理由)。理由は固定の文で、コマンドの本文を含めない。

    通す形: [HEAD の確かめ] [検査の口か GIT_INDEX_FILE の前置き…] git [-C <パス>] commit <一覧のオプション…> [-- <パス…>]
    """
    cmd = cmd.lstrip(" \t")
    check = HEAD_CHECK.match(cmd)
    words = narrow._words(cmd[check.end():] if check else cmd)
    if isinstance(words, str):
        return False, None, words
    i, path = 0, None
    while i < len(words) and not words[i][1] and ENV_PREFIX.fullmatch(words[i][0]):  # 引用符つきの語は代入と限らない
        i += 1
    if words[i:i + 1] != [("git", False)]:
        return False, None, "1 語目が git でないか、一覧に無い環境変数の前置きがある"
    i += 1
    if words[i:i + 1] == [("-C", False)] and i + 1 < len(words):
        path, i = words[i + 1][0], i + 2
    if words[i:i + 1] != [("commit", False)]:
        return False, None, "git か -C のパスの次が commit でない"
    i += 1
    while i < len(words) and words[i][0] != "--":  # -- の後ろはパスなので読まない
        word = words[i][0]
        if word in WITH_VALUE and i + 1 < len(words):
            i += 2
        elif word in FLAGS or word.startswith(("--message=", "--file=")):
            i += 1
        else:
            return False, None, "一覧に無いオプションか、値の無いオプションか、-- の前のパスがある"
    return True, path, None


# ---------------------------------------------------------------- 出力（標準出力に書くのは emit だけ）
def emit(result):
    """結果を書いて終わる。stop・stop_*・tell_no_config もここを通るので、呼び出し元には戻らない。"""
    print(json.dumps(result))
    sys.exit(0)


def stop(text):
    emit({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                 "permissionDecisionReason": PFX + text + "（設定と hook の登録を弱めるのは人だけ。決まり: CLAUDE.md の KH-0025）"}})


def tell_no_config():
    emit({"systemMessage": PFX + CONFIG_REL + " が無いので、commit の作者のアドレスを確かめていない（止めていません）。"})


def stop_unevaluable(why):
    stop("作者のアドレスを評価できないので止めます: " + why
         + "。機械の負荷による時間切れのことがあるので、まず同じコマンドを打ち直し、続く時は利用者に報告してください。")


def stop_form(why):
    stop("作者を確かめられるのは、Bash のツールで commit を単独で打つ形だけです（" + why + "）。"
         "通る形: git commit -m '…'（-q・-s・--no-verify・-F <file>、最後に -- <パス> を付けてよい）。"
         "git add は別の呼び出しにし、つなぐ・-a・--amend・--author・-c・作者を変える環境変数の前置きはやめて打ち直してください。"
         "日本語のパスは単一引用符で囲みます。別の repo は git -C '<C:/ から始まる完全パス>' commit -m '…'。"
         "この repo の決まりが狭い時はそちらに従ってください。"
         "commit を打つつもりが無く、git の後ろの別の行などに commit という語があるだけの時は、呼び出しを分けるか、"
         "Grep・Read・Write のツールを使ってください。")


def stop_place():
    stop("commit する repo の見る場所を決められないので止めます。git -C '<C:/ から始まる、ある directory の完全パス>' commit -m '…' "
         "の形で打ち直してください（/tmp/… などは Bash のツールと hook で指す場所が違います）。")


# ---------------------------------------------------------------- git とファイル
def git(cwd, *args):
    """(終了コード, 標準出力)。時間切れの時は起動した git だけを止め、出力の口が閉じるのを待たない（孫が持ち続けうるため）。"""
    try:
        p = subprocess.Popen([os.environ.get("COMMIT_IDENTITY_GIT") or "git", *args], cwd=cwd,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        raise Unevaluable("git を起動できない")
    try:
        out, _ = p.communicate(timeout=float(os.environ.get("COMMIT_IDENTITY_GIT_TIMEOUT_SEC") or 5))
    except subprocess.TimeoutExpired:
        p.kill()
        raise Unevaluable("git が時間切れ")
    return p.returncode, out.decode("utf-8", "replace").strip()


def read_config(place):
    """place の設定の会社のドメインの一覧。設定が無ければ None。開けない・形でない時は ValueError。"""
    try:
        with open(os.path.join(place, CONFIG_REL), "rb") as f:
            return parse_config(f.read())
    except FileNotFoundError:
        return None
    except OSError:
        raise ValueError("開けない")


def read_domains(root):
    """会社のドメインの一覧。設定が無ければ None。ルートが worktree なら、主の作業ツリーの設定も見る。"""
    domains = read_config(root)
    if domains is None and os.path.isfile(os.path.join(root, ".git")):
        code, common = git(root, "rev-parse", "--git-common-dir")
        if code != 0 or not common:
            raise Unevaluable("主の作業ツリーを決められない")
        domains = read_config(os.path.dirname(os.path.abspath(os.path.join(root, common))))
    return domains


def load_narrow():
    try:
        import skill_review_narrow as narrow
        narrow._words, narrow.hit_only_in_value
        return narrow
    except (Exception, SystemExit):
        raise Unevaluable("書き方の部品（skill_review_narrow.py）を読めない")


def find_place(cwd, path):
    """commit するディレクトリ。決められなければ None。"""
    if not isinstance(cwd, str) or not os.path.isdir(cwd):
        return None
    if path is not None:
        path = native_path(path, os.name == "nt")
        if path is None:
            return None
        cwd = os.path.join(cwd, path)
    return cwd if os.path.isdir(cwd) else None


def blocked_roles(place, domains):
    """会社のドメインに当たった役（作者・committer）。repo の外や、git がアドレスを決められない時は、commit も失敗するので空。"""
    roles = []
    for role, args in ((None, ("rev-parse", "--git-dir")), ("作者", ("var", "GIT_AUTHOR_IDENT")),
                       ("committer", ("var", "GIT_COMMITTER_IDENT"))):
        code, out = git(place, *args)
        if code == 128:
            return []
        if code != 0:
            raise Unevaluable("git が想定外の終了コードで終わった")
        try:
            if role and is_blocked(out, domains):
                roles.append(role)
        except ValueError:
            raise Unevaluable("git var の出力を読めない")
    return roles


def judge(raw, root):
    try:
        event = json.loads(raw.decode("utf-8"))
    except ValueError:
        event = None
    if isinstance(event, dict):
        tool, tool_input = event.get("tool_name"), event.get("tool_input")
        cmd = tool_input.get("command") if isinstance(tool_input, dict) else None
        if tool not in ("Bash", "PowerShell") or not isinstance(cmd, str) or not mentions_commit(cmd):
            return
    domains = read_domains(root)
    if domains is None:
        tell_no_config()
    if not isinstance(event, dict):
        raise Unevaluable("hook の入力を読めない")
    if tool == "PowerShell":
        stop_form("PowerShell のツールで打っている")
    narrow = load_narrow()
    if narrow.hit_only_in_value(cmd, mentions_commit):
        return
    ok, path, why = commit_form(cmd, narrow)
    if not ok:
        stop_form(why)
    place = find_place(event.get("cwd"), path)
    if place is None:
        stop_place()
    roles = blocked_roles(place, domains)
    if roles:
        stop("会社のアドレスの commit を止めました。当たったのは" + WHO[tuple(roles)] + "。commit する repo で git config user.email <個人用>・git config user.name <名前>・"
             "git config user.useConfigOnly true を設定し、同じ commit を打ち直してください。"
             "環境変数 GIT_AUTHOR_EMAIL・GIT_COMMITTER_EMAIL と global の設定も見てください。")


def main():
    if os.environ.get("COMMIT_IDENTITY_TEST_CRASH"):
        sys.exit(7)  # 試験用: 異常終了を模す
    try:
        judge(sys.stdin.buffer.read(), sys.argv[1])
    except Unevaluable as e:
        stop_unevaluable(str(e))
    except ValueError:
        stop(CONFIG_REL + " が決まった形でないので止めます。形は {\"blocked_domains\": [\"example.com\"]} で、"
             "値はドメインだけ（アドレスや URL は書かない）。")


if __name__ == "__main__":
    main()
