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
  6. 照合役の最後の返答の verdict を、同じ返答の項目ごとの判定と照らして結果を決め（decide）、結果と pass_line を出す
claude の引数・許可の一覧は cold-read.json だけが正本で、この script には書かない。
資料に PASS の行を置くのは作者（SKILL.md の手順）で、この script は資料を書き換えない。

終了コード: 0 = PASS / 1 = FAIL（verdict が PASS でも、問いか照合に fail があれば FAIL）/ 2 = 引数の誤り
  / 3 = 未完了（git か claude を起動できない・claude が時間の上限で終わらない・置き場の検査に外れた・返答を読めない・答えの漏れ・理由の無い FAIL。
  PASS でも、読み手の置き場を消せなければ 3。FAIL は 1 のまま）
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
import time
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
CRITERIA = SKILL_DIR / "criteria" / "cold-read.json"
PREFIX = "handoff-cold-read-"
MAX_TEXT = 200  # 照合役の文字を出す時の上限。実際の pass_line は 100〜121 字
# 読み手と照合役の、1 回の起動ごとの時間の上限（秒）。2026-12-26 までの記録では、読み手 75 回の最長が 81 秒、
# 照合役 71 回の中央値が 100 秒・最長が 425 秒。最長の 4 倍あまりを取った
CLAUDE_TIMEOUT = 1800
STOP_TIMEOUT = 30  # taskkill を待つ上限（秒）。混んだ端末の実測では、止め始めてから戻るまで長くて 10 秒ほどだった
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
    for left in range(9, -1, -1):  # 止めた claude の本体が終わりきるまで、Windows では消せないことがある
        try:
            return shutil.rmtree(p)
        except OSError:
            if not left:
                raise
            time.sleep(1)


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


def stop_tree(p: subprocess.Popen) -> None:
    """自分が起動した p を止める。Windows の claude は .cmd の下で動き、p だけを止めると本体が残るので、下のプロセスも止める。"""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=STOP_TIMEOUT, check=True)
    except (OSError, subprocess.SubprocessError):
        print(f"注意: claude の本体が残っているかもしれない（taskkill の失敗。番号 {p.pid} を親に持つプロセスを確かめる）")
    finally:
        p.kill()
        p.wait()


def default_runner(argv: list[str], cwd: Path, stdin_path: Path, stdout_path: Path) -> int:
    exe = shutil.which(argv[0])
    if exe is None:
        raise FileNotFoundError(f"{argv[0]} が見つからない")
    # stderr をパイプで受けない（止めた後も、下のプロセスがパイプを持つ間は待たされるため）
    with open(stdin_path, "rb") as fin, open(stdout_path, "wb") as fout, tempfile.TemporaryFile() as err:
        p = subprocess.Popen([exe] + argv[1:], cwd=str(cwd), stdin=fin, stdout=fout, stderr=err)
        try:
            code = p.wait(CLAUDE_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise TimeoutError(f"claude が {CLAUDE_TIMEOUT} 秒で終わらないので止めた（出力 {posix(stdout_path)}）") from None
        finally:
            if p.returncode is None:
                stop_tree(p)
        err.seek(0)
        text = err.read().decode("utf-8", "replace")
    if code != 0:
        print("claude の stderr の末尾: " + one_line(text.strip()[-MAX_TEXT:]))
    return code


def last_text(path: Path) -> str:
    """stream-json の result の行の返答の原文。読めない行がある・result の行が 1 つでない・エラーで終わった・文字列でない時は空。"""
    try:
        lines = [json.loads(ln) for ln in path.read_text(encoding="utf-8", errors="replace").split("\n") if ln.strip()]
    except (OSError, ValueError, RecursionError):
        return ""
    found = [o for o in lines if isinstance(o, dict) and o.get("type") == "result"]
    if len(found) != 1 or found[0].get("is_error") or not isinstance(found[0].get("result"), str):
        return ""
    return found[0]["result"]


def no_duplicates(pairs: list[tuple]) -> dict:
    if len(dict(pairs)) != len(pairs):
        raise ValueError("同じ欄が 2 回ある")
    return dict(pairs)


def last_result(text: str) -> dict | None:
    """返答の全体が JSON のオブジェクト 1 つ（か、それを ``` か ```json で囲んだ物）の時だけ読む。ほかは None。
    返答の中から JSON を探して拾わない（前に書いた fail が、後の PASS に隠れるため）。"""
    text = text.strip()
    fence = re.fullmatch(r"```(?:json)?\s*\n(.*)\n```", text, re.S)
    try:
        res = json.loads(fence.group(1) if fence else text, object_pairs_hook=no_duplicates)
    except (ValueError, RecursionError):
        return None
    return res if isinstance(res, dict) else None


def fits(value: object, sample: object) -> bool:
    """value が record_format の見本の形に収まるか。欄の欠けは見ない。"""
    if isinstance(sample, dict):
        return isinstance(value, dict) and all(k in sample and fits(v, sample[k]) for k, v in value.items())
    if isinstance(sample, list):
        return isinstance(value, list) and all(fits(v, sample[0]) for v in value)
    return not isinstance(value, (dict, list))


def has_failed_item(text: str) -> bool:
    """返答の原文に、q と、fail の result を持つ項目があるか。読めない返答だけに使う。"""
    return any('"q"' in s and re.search(r'"result"\s*:\s*"fail"', s) for s in re.findall(r"\{[^{}]*\}", text))


def one_line(text: object) -> str:
    """照合役から来た文字を 1 行にして切る（偽の verdict=・pass_line= の行を作らせない）。"""
    return "".join(ch if ch.isprintable() else " " for ch in str(text)[:MAX_TEXT])


def decide(res: dict | None, text: str, c: dict) -> tuple[int, str]:
    """照合役の返答を項目ごとの判定と照らし、(終了コード, 理由) を返す。上から当てる。c は cold-read.json の中身。"""
    if not isinstance(res, dict):
        if has_failed_item(text):
            return 1, "返答は 1 つの JSON として読めないが、中に fail の項目がある"
        return 3, "照合役の返答の全体が、1 つの JSON のオブジェクトでない（前後の文・2 つ以上の JSON・同じ欄の重なりも）"

    def results(key: str) -> list[tuple]:
        """項目ごとの (欄と q, result)。オブジェクトでない項目の result は None。配列でなければ空。"""
        v = res.get(key)
        return [(f"{key} の {i.get('q')}", i.get("result")) if isinstance(i, dict) else (key, None)
                for i in (v if isinstance(v, list) else [])]

    verdict, pass_line = res.get("verdict"), res.get("pass_line")
    items, launch = results("answers") + results("fact_check"), results("launch_check")
    failed = [name for name, x in items if x == "fail"]
    not_pass = [name for name, x in items if x != "pass"]
    if verdict == "未完了" or any(x != "pass" for _, x in launch):
        return 3, "照合役が未完了と判定したか、起動の検査に外れた"
    if failed:
        return 1, "fail の項目がある: " + "、".join(failed)
    if verdict == "FAIL":
        if not_pass or res.get("excess") or res.get("missing_heading"):
            return 1, ""
        return 3, "FAIL の理由になる項目が無い"
    if verdict != "PASS":
        return 3, "verdict が PASS でも FAIL でもない"
    if not fits(res, c["record_format"]):
        return 3, "決まりに無い欄か、型の違う欄がある"
    kinds = {i["item"] for i in res.get("launch_check", []) if "item" in i}
    checks = (
        (sorted(name for name, _ in results("answers")) != sorted(f"answers の {q['id']}" for q in c["questions"]),
         "answers に、問いの答えが 1 つずつ無い"),
        (not_pass, "pass でない項目がある: " + "、".join(not_pass)),
        ("fact_check" not in res, "fact_check が無い"),
        (len(kinds) < len(c["launch_check"]), "起動の検査の項目が足りない"),
        (res.get("missing_heading"), "PASS なのに missing_heading に項目がある"),
        (any(f.get("missing") for f in res.get("fact_check", [])), "PASS なのに fact_check の missing に項目がある"),
        (not (isinstance(pass_line, str) and pass_line.startswith("冷読: PASS ") and pass_line.isprintable()
              and len(pass_line) <= MAX_TEXT), "pass_line の形が違う"),
    )
    return next(((3, why) for bad, why in checks if bad), (0, ""))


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
    try:
        repo_root = git_toplevel(handoff.parent)
    except OSError as e:
        print(f"未完了: git を起動できない: {e}")
        return 3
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
    except (RuntimeError, OSError, ValueError) as e:
        print(f"未完了: {e}")
        return 3
    removed = True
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
        try:
            remove_workdir(work, work)
        except (OSError, ValueError) as e:
            removed = False
            print(f"注意: 読み手の置き場を消せなかった（手で消す）: {posix(work)}: {e}")
    text = last_text(jout)
    res = last_result(text)
    code, why = decide(res, text, c)
    if code == 0 and not removed:
        code, why = 3, "読み手の置き場を消せなかった"
    print("verdict=" + {0: "PASS", 1: "FAIL", 3: "未完了"}[code])
    if why:
        print(f"理由: {one_line(why)}（照合役の verdict: {one_line((res or {}).get('verdict'))}）")
    print(f"judge={posix(jout)}")
    if code == 0:
        if not {"Q2", "Q3"} <= {f.get("q") for f in res["fact_check"]}:
            print("注意: fact_check に Q2 か Q3 が無い（照らす commit の無い資料か、照合の漏れかを確かめる）")
        if res.get("excess"):
            print(f"注意: excess に項目が {len(res['excess'])} 件ある（pass_line を置く前に judge の出力で where と reason を読む）")
        print(f"pass_line={res['pass_line']}")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
