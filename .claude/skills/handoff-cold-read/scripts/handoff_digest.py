#!/usr/bin/env python3
"""handoff_digest.py — 引継ぎ資料の要約値（冷読の PASS の 1 行と照らす値）を出す。

照合役・作者・受け取った側が同じ値を得るための唯一の式:
  1. UTF-8 で読み、先頭の BOM を除き、CRLF と CR を LF に揃える（PC ごとの改行の変換で値を変えない）
  2. 「## 得られた成果と証拠」の節の最後の行（空行を除く）が冷読の行
     （`冷読: PASS sha256=<64 桁> …`・`冷読: FAIL（…）`・`冷読: 未完了（…）`）の時だけ、その 1 行を外す。
     ほかの場所の `冷読: ` の行は外さない（本文の一部として値に入る）
  3. 空白だけの行が続く所を 1 行の空行に揃え、末尾の改行を 1 つにして、sha256 の 16 進を出す
     （冷読の行の前に空行を置いても置かなくても同じ値になる）
コードの囲み（``` で始まる行の間）の中の見出しと冷読の行は数えない。

使い方:
  python -I handoff_digest.py <ファイル>            要約値を 1 行で出す（exit 0）
  python -I handoff_digest.py <資料> --verify       PASS の行の sha256 と照らす
      exit 0 = 一致 / 1 = 不一致・冷読の行が 2 行以上・PASS の行が節の最後に無い / 2 = PASS の行が無い・引数の誤り
"""
from __future__ import annotations

import hashlib
import re
import sys

SECTION = "## 得られた成果と証拠"
MARK = "冷読: "
TAIL = re.compile(r"^冷読: (PASS sha256=[0-9a-f]{64} .*|FAIL（.*）|未完了（.*）)$")
PASS = re.compile(r"^冷読: PASS sha256=([0-9a-f]{64}) ")


def read_lines(path: str) -> list[str]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        text = f.read()
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def scan(lines: list[str]) -> tuple[int | None, list[int]]:
    """節の最後の冷読の行の位置（無ければ None）と、囲みの外の冷読の行の位置の一覧を返す。"""
    fence = False
    in_section = False
    last_content = None
    tail = None
    marks = []
    for i, ln in enumerate(lines):
        if ln.lstrip().startswith("```"):
            fence = not fence
            if in_section:
                last_content = i
            continue
        if fence:
            if in_section and ln.strip():
                last_content = i
            continue
        if ln.startswith(MARK):
            marks.append(i)
        if ln.startswith("## "):
            if in_section and last_content is not None and TAIL.match(lines[last_content]):
                tail = last_content
            in_section = ln.rstrip() == SECTION
            last_content = None
            continue
        if in_section and ln.strip():
            last_content = i
    if in_section and last_content is not None and TAIL.match(lines[last_content]):
        tail = last_content
    return tail, marks


def digest_lines(lines: list[str]) -> str:
    tail, _ = scan(lines)
    kept = [ln for i, ln in enumerate(lines) if i != tail]
    out: list[str] = []
    for ln in kept:
        if not ln.strip():
            if out and out[-1] == "":
                continue
            out.append("")
        else:
            out.append(ln)
    body = "\n".join(out).strip("\n") + "\n"
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in argv if a != "--verify"]
    verify = len(args) != len(argv)
    if len(args) != 1 or args[0].startswith("-"):
        print(__doc__)
        return 2
    try:
        lines = read_lines(args[0])
    except (OSError, UnicodeDecodeError) as e:
        print(f"読めない: {e}")
        return 2
    value = digest_lines(lines)
    if not verify:
        print(value)
        return 0
    tail, marks = scan(lines)
    passes = [i for i in marks if PASS.match(lines[i])]
    if not passes:
        print("PASS の行が無い")
        return 2
    if len(marks) >= 2:
        print(f"冷読の行が {len(marks)} 行ある（1 行だけにする。前の FAIL・未完了の行は PASS の行に置き換える）")
        return 1
    if tail != passes[0]:
        print(f"PASS の行が「{SECTION}」の節の最後に無い")
        return 1
    recorded = PASS.match(lines[passes[0]]).group(1)
    ok = recorded == value
    print(("一致 " if ok else "不一致 ") + value)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
