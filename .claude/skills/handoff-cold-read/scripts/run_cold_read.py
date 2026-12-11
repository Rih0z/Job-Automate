#!/usr/bin/env python3
"""run_cold_read.py — 冷読の読み手と照合役を、決まった引数で 1 回ずつ起動して片付ける唯一の入口。

使い方（引数はこの形だけを受け、それ以外は exit 2）:
  python -I run_cold_read.py --handoff <資料の絶対パス> --records <記録の置き場の絶対パス>

行うこと:
  1. 資料の repo のルートを git で求める（資料が git の作業ツリーの中に無ければ exit 2）
  2. OS の一時フォルダの直下に handoff-cold-read- で始まる新しい読み手の置き場を作り、
     資料の repo の下でも git の作業ツリーの中でもないことを確かめる（外れたら消して exit 3）
  3. 置き場に資料の写し handoff.md と criteria/cold-read.json の写し cold-read.json だけを置く
  4. 依頼文のファイル <name>-reader-prompt.txt・<name>-judge-prompt.txt を記録の置き場に書き、
     cold-read.json の reader_launch.argv・judge_launch.argv のとおりに claude を起動する
     （shell を通さない。標準入力に依頼文、標準出力を <name>-reader.jsonl・<name>-judge.jsonl へ）
  5. 自分が作った読み手の置き場だけを消す（途中で失敗しても消す）
  6. 照合役の最後の返答の verdict と pass_line を出す
claude の引数・許可の一覧は cold-read.json だけが正本で、この script には書かない。
資料に PASS の行を置くのは作者（SKILL.md の手順）で、この script は資料を書き換えない。

終了コード: 0 = PASS / 1 = FAIL / 2 = 引数の誤り / 3 = 未完了（起動できない・置き場の検査に外れた・verdict を読めない・未完了）
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
CRITERIA = SKILL_DIR / "criteria" / "cold-read.json"
PREFIX = "handoff-cold-read-"
DROP_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR")


def posix(p: Path | str) -> str:
    return str(p).replace("\\", "/")


def git_toplevel(path: Path) -> Path | None:
    env = {k: v for k, v in os.environ.items() if k not in DROP_ENV}
    r = subprocess.run(["git", "--no-optional-locks", "-C", str(path), "rev-parse", "--show-toplevel"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    if r.returncode != 0 or not r.stdout.strip():
        return None
    return Path(r.stdout.strip()).resolve()


def is_under(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def make_workdir(repo_root: Path) -> Path:
    """OS の一時フォルダの直下に読み手の置き場を作る。repo の下・git の作業ツリーの中なら消して例外。"""
    work = Path(tempfile.mkdtemp(prefix=PREFIX, dir=tempfile.gettempdir())).resolve()
    if is_under(work, repo_root) or git_toplevel(work) is not None:
        remove_workdir(work, work)
        raise RuntimeError(f"読み手の置き場が repo・git の作業ツリーの中にできた: {work}")
    return work


def remove_workdir(path: Path, created: Path) -> None:
    """自分が作った読み手の置き場だけを消す。それ以外のパスは ValueError で拒む。"""
    p = Path(path).resolve()
    c = Path(created).resolve()
    tmp = Path(tempfile.gettempdir()).resolve()
    if p != c or p.parent != tmp or not p.name.startswith(PREFIX) or not p.is_dir() or p.is_symlink():
        raise ValueError(f"自分が作った読み手の置き場でないので消さない: {path}")
    shutil.rmtree(p)


def fill(items: list[str], values: dict[str, str], allowed: list[str]) -> list[str]:
    out: list[str] = []
    for a in items:
        if a == "{allowed_tools}":
            out.extend(allowed)
            continue
        for k, v in values.items():
            a = a.replace("{" + k + "}", v)
        out.append(a)
    return out


def default_runner(argv: list[str], cwd: Path, stdin_path: Path, stdout_path: Path) -> int:
    exe = shutil.which(argv[0])
    if exe is None:
        raise FileNotFoundError(f"{argv[0]} が見つからない")
    with open(stdin_path, "rb") as fin, open(stdout_path, "wb") as fout:
        return subprocess.run([exe] + argv[1:], cwd=str(cwd), stdin=fin, stdout=fout,
                              stderr=subprocess.PIPE).returncode


def last_result(path: Path) -> dict | None:
    """stream-json の最後の result の行の返答から、最後の JSON オブジェクトを取り出す。"""
    text = None
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if o.get("type") == "result":
                text = o.get("result")
    except OSError:
        return None
    if not text:
        return None
    blocks = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S) or [text[text.find("{"):text.rfind("}") + 1]]
    for b in reversed(blocks):
        try:
            return json.loads(b)
        except ValueError:
            continue
    return None


def parse(argv: list[str]) -> argparse.Namespace | None:
    p = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    p.add_argument("--handoff", required=True)
    p.add_argument("--records", required=True)
    try:
        a = p.parse_args(argv)
    except SystemExit:
        return None
    if not os.path.isabs(a.handoff) or not os.path.isfile(a.handoff):
        print("--handoff は存在するファイルの絶対パスで渡す")
        return None
    if not os.path.isabs(a.records):
        print("--records は絶対パスで渡す")
        return None
    return a


def main(argv: list[str], runner=default_runner) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    a = parse(argv)
    if a is None:
        print(__doc__)
        return 2
    handoff = Path(a.handoff).resolve()
    records = Path(a.records).resolve()
    repo_root = git_toplevel(handoff.parent)
    if repo_root is None:
        print("資料が git の作業ツリーの中に無い（照合役の cwd にする repo のルートが決まらない）")
        return 2
    try:
        c = json.loads(CRITERIA.read_text(encoding="utf-8"))
        rl, jl = c["reader_launch"], c["judge_launch"]
        records.mkdir(parents=True, exist_ok=True)
    except (OSError, ValueError, KeyError) as e:
        print(f"未完了: criteria を読めない・記録の置き場を作れない: {e}")
        return 3
    name = f"{handoff.name}-{datetime.datetime.now().strftime('%Y%m%dT%H%M%S')}"
    rprompt, rout = records / f"{name}-reader-prompt.txt", records / f"{name}-reader.jsonl"
    jprompt, jout = records / f"{name}-judge-prompt.txt", records / f"{name}-judge.jsonl"
    try:
        work = make_workdir(repo_root)
    except (RuntimeError, OSError) as e:
        print(f"未完了: {e}")
        return 3
    try:
        shutil.copyfile(handoff, work / "handoff.md")
        shutil.copyfile(CRITERIA, work / "cold-read.json")
        python = next((n for n in ("python", "python3") if shutil.which(n)), None)
        if python is None:
            print("未完了: PATH に python も python3 も無い（照合役が script を呼べない）")
            return 3
        values = {"workdir": posix(work), "records": posix(records), "skill_dir": posix(SKILL_DIR), "python": python}
        rprompt.write_text(rl["prompt"] + "\n", encoding="utf-8", newline="\n")
        reader_argv = fill(rl["argv"], values, [])
        rc = runner(reader_argv, work, rprompt, rout)
        if rc != 0:
            print(f"未完了: 読み手が exit {rc}（出力 {posix(rout)}）")
            return 3
        reader_command = f"cd {posix(work)} && {' '.join(reader_argv)} < {posix(rprompt)} > {posix(rout)}"
        allowed = fill(jl["allowed_tools"], values, [])
        lines = fill(jl["prompt_template"][:1], values, [])
        lines += [f"handoff={posix(handoff)}", f"reader_copy={posix(work / 'handoff.md')}",
                  f"reader_output={posix(rout)}", f"reader_prompt={posix(rprompt)}",
                  f"reader_command={reader_command}", f"python={python}", f"judge_prompt={posix(jprompt)}"]
        jprompt.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        rc = runner(fill(jl["argv"], values, allowed), repo_root, jprompt, jout)
        if rc != 0:
            print(f"未完了: 照合役が exit {rc}（出力 {posix(jout)}）")
            return 3
    except (OSError, KeyError) as e:
        print(f"未完了: {e}")
        return 3
    finally:
        remove_workdir(work, work)
    res = last_result(jout)
    verdict = (res or {}).get("verdict")
    print(f"verdict={verdict}")
    print(f"judge={posix(jout)}")
    if verdict == "PASS":
        print(f"pass_line={res.get('pass_line')}")
        return 0
    return 1 if verdict == "FAIL" else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
