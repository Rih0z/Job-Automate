#!/usr/bin/env python3
"""handoff_facts.py — 冷読の照合役が commit と作業ツリーを読むための、読み取り専用の入口。

照合役には git を直に許さない（`git log`・`git show` は `--output=<file>` で任意のファイルを書け、
`git -C` の前方一致の許可は `reset --hard` なども通すため）。この script は決まった読み取りの git だけを、
決まった引数で実行する。内部の git は `--no-optional-locks`（index.lock を取らない）で呼ぶ。

使い方（引数はこの 3 つの形だけを受け、それ以外は exit 2 で拒む）:
  python -I handoff_facts.py --repo <repo の絶対パス> show <sha>    その commit で変わったファイルの一覧（--name-status）
  python -I handoff_facts.py --repo <repo の絶対パス> exists <sha>  commit が実在するか（exit 0 = ある / 1 = 無い）
  python -I handoff_facts.py --repo <repo の絶対パス> status        未 commit のファイル（porcelain v1、追跡外を含む）
sha は 7〜40 桁の小文字の 16 進。repo は存在するディレクトリの絶対パス。
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

SHA = re.compile(r"^[0-9a-f]{7,40}$")
BASE = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "core.quotepath=false"]
DROP_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR")


def run(repo: str, args: list[str]) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in DROP_ENV}
    return subprocess.run(BASE + ["-C", repo] + args, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env)


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    p.add_argument("--repo", required=True)
    p.add_argument("op", choices=["show", "exists", "status"])
    p.add_argument("sha", nargs="?")
    try:
        a = p.parse_args(argv)
    except SystemExit:
        print("引数は --repo <絶対パス> show|exists <sha> か --repo <絶対パス> status だけ")
        return 2
    if not os.path.isabs(a.repo) or not os.path.isdir(a.repo):
        print("repo は存在するディレクトリの絶対パスで渡す")
        return 2
    if a.op in ("show", "exists"):
        if not a.sha or not SHA.match(a.sha):
            print("sha は 7〜40 桁の小文字の 16 進")
            return 2
    elif a.sha is not None:
        print("status は sha を取らない")
        return 2
    if a.op == "exists":
        r = run(a.repo, ["cat-file", "-e", a.sha + "^{commit}"])
        print("ある" if r.returncode == 0 else "無い")
        return 0 if r.returncode == 0 else 1
    if a.op == "show":
        r = run(a.repo, ["show", "--no-color", "--no-ext-diff", "--no-textconv", "--name-status",
                         "--format=commit %H%n%s", a.sha, "--"])
    else:
        r = run(a.repo, ["status", "--porcelain=v1", "--untracked-files=all"])
    sys.stdout.write(r.stdout)
    if r.returncode != 0:
        sys.stdout.write(r.stderr)
    return r.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
