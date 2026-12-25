#!/usr/bin/env python
"""シェルと Python の書き方の誤りを、ShellCheck と ruff で見つける（CR-218）。run_checks.py の CHECKS から呼ぶ。

使い方: python .claude/skills/_shared/scripts/lint_code.py [--install]
  引数なし   git が追跡する .py と .sh を調べる。わざと壊した物（fixtures・mutants の下）は見ない
  --install  道具を .tmp/lint-tools/ に入れるだけで、検査はしない
終了コード: 0 = 指摘なし、または道具が無いので飛ばした / 1 = 指摘がある、または道具を入れられない / 2 = 確かめられない

道具が無い時、手元では何も取得せず、飛ばしたと出す。CI（GITHUB_ACTIONS=true）では入れてから調べる。
版と hash は lint-requirements.txt で固定する。規則の一覧はこの file だけに書く。
誤検出は、その行に「# noqa: 規則 — 理由」、.sh は前の行に「# shellcheck disable=規則 # 理由」を書いて外す。
見つけられない物: 広い except Exception、長い文を grep -q へ渡す pipefail の競合、.sh の heredoc の中の Python、md の中の command、
拡張子の無い script（.githooks/）。
確かめられない時の文も標準出力に出す。人が読む検査の結果で、ほかの道具に渡すデータが無いため。
"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
REQUIREMENTS = Path(__file__).with_name("lint-requirements.txt")
INSTALL_SECONDS = 300
NOT_CHECKED_DIRS = {"fixtures", "mutants"}
EXE = ".exe" if os.name == "nt" else ""

# 当たれば、ふつう動きの誤りになる規則だけを選ぶ。今 0 件でも、これから入る誤りを止めるために入れる
RUFF_RULES = ["E9", "E722", "F", "PLE", "W605",
              "B002", "B005", "B006", "B008", "B012", "B015", "B021", "B025", "B029", "B032"]
RUFF_IGNORED = {  # 規則 → 除く理由
    "F401": "使わない import。今の指摘は全部、動きの正しい消し忘れ",
    "F841": "使わない変数。F401 と同じ",
    "PLE2515": "見えない字。試験でわざと入れている",
}
# 構文の誤りの規則を落とさないため、ShellCheck は既定の全部から除く。版を固定しているので、規則は勝手に増えない
SHELLCHECK_IGNORED = {
    "SC1007": "`HOME= cmd` は、空にして渡す書き方",
    "SC1010": "引数の done を、予約語と読み違える",
    "SC2015": "`A && emit … || emit …` の emit は、いつも 0 を返す",
    "SC2016": "単一引用符の中の `$` は、そのまま渡したい物",
    "SC2088": "`~/` で始まるかを見る case の型",
    "SC2119": "引数を省ける関数",
    "SC2120": "SC2119 と同じ",
    "SC2126": "`grep | wc -l` は好みの違い",
    "SC2155": "一時的に除く。残る 3 件は harness-compliance-audit の試験にあり、CR-115 で直した後に戻す（CR-218）",
    "SC2181": "heredoc の後の `$?`。形の好み",
    "SC2337": "短い文を `grep -q` へ渡す所だけにある。長い文の時の誤りは見逃す",
}


def launch(command, cwd, timeout=None):
    """外部のコマンドの起動は、全部ここを通す（試験で差し替える）。"""
    return subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=timeout)


def text_of(result):
    return result.stdout.decode("utf-8", "replace").strip()


def git(root, *args):
    result = launch(["git", *args], root)
    if result.returncode != 0:
        raise OSError(f"git {args[0]} が失敗した: {text_of(result)}")
    return result.stdout.decode("utf-8")


def targets(root):
    """調べる .py の一覧と .sh の一覧。"""
    files = [f for f in git(root, "ls-files", "-z").split("\0") if f and not NOT_CHECKED_DIRS & set(f.split("/")[:-1])]
    return [f for f in files if f.endswith(".py")], [f for f in files if f.endswith(".sh")]


def tool_home(repo, requirements):
    """道具の置き場。作業ツリーを分けても同じで、requirements を変えると別の場所になる。"""
    shared = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()).parent
    digest = hashlib.sha256(requirements.read_text(encoding="utf-8").encode("utf-8")).hexdigest()  # 改行の違いは同じ物とみなす
    return shared / ".tmp" / "lint-tools" / digest[:12]


def tool(home, name):
    return home / "bin" / (name + EXE)


def has_tools(home):
    return tool(home, "ruff").is_file() and tool(home, "shellcheck").is_file()


def install(home):
    """道具を入れる。一時の場所で揃ってから置くので、途中で失敗しても残骸が無い。入れられなければ理由を返す。"""
    if has_tools(home):
        return None
    home.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="installing-", dir=home.parent))
    try:
        result = launch([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-deps",
                         "--only-binary", ":all:", "--require-hashes", "--target", str(work),
                         "-r", str(REQUIREMENTS)], home.parent, INSTALL_SECONDS)
        if result.returncode != 0 or not has_tools(work):
            return f"pip の終了コード {result.returncode}\n{text_of(result)}"
        try:
            work.rename(home)
        except OSError as error:
            if not has_tools(home):  # 揃っていれば、同時に入れた別の起動が先に置いた物なので、それを使う
                first = f"{home} を消してから、" if home.exists() else ""
                return f"道具を置けない（{error}）。{first}やり直す"
        return None
    except subprocess.TimeoutExpired:
        return f"pip が {INSTALL_SECONDS} 秒で終わらない"
    except OSError as error:
        return f"pip を起動できない: {error}"
    finally:
        shutil.rmtree(work, ignore_errors=True)


def check(root, name, command):
    """道具を 1 つ流す。0 = 指摘なし / 1 = 指摘あり / 2 = 確かめられない。"""
    try:
        result = launch(command, root)
    except OSError as error:
        print(f"{name} を起動できない: {error}")
        return 2
    if text_of(result):
        print(text_of(result))
    if result.returncode not in (0, 1):
        print(f"{name} が確かめられずに終わった（終了コード {result.returncode}）")
        return 2
    return result.returncode


def main(argv, root=ROOT, home=None):
    parser = argparse.ArgumentParser(description="シェルと Python の書き方の誤りを見つける")
    parser.add_argument("--install", action="store_true", help="道具を入れるだけで、検査はしない")
    args = parser.parse_args(argv)
    try:
        home = home or tool_home(root, REQUIREMENTS)
        if args.install or (not has_tools(home) and os.environ.get("GITHUB_ACTIONS") == "true"):
            problem = install(home)
            if problem:
                print(f"道具を入れられない: {problem}")
                return 1
            if args.install:
                print(f"道具がある: {home}")
                return 0
        if not has_tools(home):
            print("OK (skipped=1)\n道具が無いので、シェルと Python の書き方は確かめていない。"
                  "入れる命令: python .claude/skills/_shared/scripts/lint_code.py --install")
            return 0
        python_files, shell_files = targets(root)
    except OSError as error:
        print(f"確かめられない: {error}")
        return 2
    if not python_files or not shell_files:
        print("調べる .py か .sh が 1 本も無いので、確かめた事にしない")
        return 2
    return max(
        check(root, "ruff", [str(tool(home, "ruff")), "check", "--isolated", "--no-cache", "--quiet",
                             "--target-version", "py310", "--output-format", "concise",
                             "--select", ",".join(RUFF_RULES), "--ignore", ",".join(RUFF_IGNORED), "--", *python_files]),
        check(root, "shellcheck", [str(tool(home, "shellcheck")), "--norc", "-f", "gcc",
                                   "--exclude=" + ",".join(SHELLCHECK_IGNORED), "--", *shell_files]))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
