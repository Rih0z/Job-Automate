"""送る commit の中身に、規則（正規表現と語）に当たる文字列が無いかを照合する。push_own_commits.py が子の process として起動する。

標準入力に、照合する物と規則の JSON（UTF-8。byte の列は 1 byte を 1 文字〈latin-1〉にして載せる）を受け、標準出力に
{"seen": <受けた commit の数>, "found": [{"kind", "sha", "at", "why", "path", "blob"}...]} を出す。当たった文字列は出さない。
kind は hit（当たり）・unreadable（照合できない）・excluded（path_exclude_regex に合うので止めない当たり）。
時間の上限は呼ぶ側が持つ（re は途中で止められないので、process ごと止める）。
"""
import base64
import json
import re
import sys

ROUNDS = 3          # 解いた綴りをさらに解く回数（JSON の中の JSON など）
ESCAPE = re.compile(r'\\(u[0-9a-fA-F]{4}|["\\/bfnrt])')
ESCAPED = {"n": "\n", "r": "\r", "t": "\t", "b": " ", "f": " "}
UTF7 = re.compile(r"\+(?:-|([A-Za-z0-9+/]+)-?)")
HZ = re.compile(r"~\{((?:[\x21-\x7e]{2})+?)~\}")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f]")
OTHER_FORM = re.compile(r"\A\s*(?:\{\\rtf|%PDF-|%!PS)"
                        r"|^[ \t]*Content-Transfer-Encoding:[ \t]*(?:base64|quoted-printable)[ \t]*(?:;[^\n]*)?\r?$", re.IGNORECASE | re.MULTILINE)
LFS = "version https://git-lfs.github.com/spec/"


def unjson(s: str) -> str:
    """JSON の文字列の escape を左から 1 回で解く。"""
    if "\\" not in s:
        return s
    out = ESCAPE.sub(lambda m: chr(int(m[1][1:], 16)) if len(m[1]) == 5 else ESCAPED.get(m[1], m[1]), s)
    out = out.encode("utf-16", "surrogatepass").decode("utf-16", "replace")     # surrogate の対を 1 字に戻す
    return re.sub(r"[\x00-\x08\x0b\x0e-\x1f\x7f\ufffd]", " ", out)


def unutf7(s: str) -> str:
    def one(m):
        if m[1] is None:
            return "+"
        body = m[1][:-1] if len(m[1]) % 4 == 1 else m[1]
        raw = base64.b64decode(body + "=" * (-len(body) % 4))
        return raw[:len(raw) // 2 * 2].decode("utf-16-be", "replace")
    return UTF7.sub(one, s) if "+" in s else s


def unhz(s: str) -> str:
    return HZ.sub(lambda m: bytes(ord(c) | 0x80 for c in m[1]).decode("gb2312", "replace"), s) if "~{" in s else s


def spellings(s: str) -> list:
    """そのままの綴りと、JSON の escape・UTF-7・HZ を解いた綴りの全部。"""
    found, new = [s], [s]
    for _ in range(ROUNDS):
        new = [t for t in dict.fromkeys(f(x) for x in new for f in (unjson, unutf7, unhz)) if t not in found]
        found += new
    return found


def unreadable(data: bytes, is_path: bool = False) -> tuple:
    """(文字列, 照合できない理由)。"""
    try:
        s = data.decode("utf-8")
    except UnicodeDecodeError:
        return "", "UTF-8 で読めない"
    if (re.search(r"[\x00-\x1f\x7f]", s) if is_path else CONTROL.search(s)):
        return s, "制御文字がある"
    if OTHER_FORM.search(s.lstrip("\ufeff")):
        return s, "別の形式の印がある"
    return s, ""


class Rules:
    def __init__(self, given: dict):
        self.patterns = [(p["id"], re.compile(p["regex"])) for p in given["patterns"]]
        self.allow = [re.compile(a) for a in given["allow_regex"]]
        self.exclude = [re.compile(x) for x in given["path_exclude_regex"]]
        self.terms = [t.lower() for t in given["terms"]]

    def hits(self, lines: list) -> tuple:
        """行の列に当たった (patterns の id の並び, 語に当たったか)。"""
        ids, term = set(), False
        # 行は \r でも分け、先頭の BOM を外す（同じ規則の file を使う pwsh の検査と、^ と $ の当たる所をそろえる）
        for s in (t for ln in lines for one in ln.split("\r") for t in spellings(one.lstrip("\ufeff"))):
            for name, regex in self.patterns:
                if name not in ids and any(not any(a.search(m[0]) for a in self.allow) for m in regex.finditer(s)):
                    ids.add(name)
            term = term or any(t in s.lower() for t in self.terms)
        return [n for n, _ in self.patterns if n in ids], term


def scan_commit(rules: Rules, commit: dict) -> list:
    """1 つの commit で見つけた物。"""
    found = []

    def add(kind: str, at: str, why: str, path: str = "", blob: str = "") -> None:
        found.append({"kind": kind, "sha": commit["sha"], "at": at, "why": why, "path": path, "blob": blob})

    def whole(at: str, data: bytes, is_path: bool = False) -> None:
        s, bad = unreadable(data, is_path)
        if bad:
            return add("unreadable", at, bad)
        ids, term = rules.hits(s.split("\n"))
        if ids or term:
            add("hit", at, "、".join(ids + ["LOCAL_TERM"] * term))

    for f in commit["files"]:
        path = f["name"]
        if f["binary"]:
            add("unreadable", path, "バイナリ", path, f["blob"])
        elif f["data"] is not None:
            data = f["data"].encode("latin-1")
            s, bad = unreadable(data)
            if s.startswith(LFS):
                add("unreadable", path, "LFS の pointer。LFS は扱わない", path, f["blob"])
            elif bad:
                add("unreadable", path, bad, path, f["blob"])
            else:
                lines = s.split("\n") if f["added"] is None else [a.encode("latin-1").decode("utf-8") for a in f["added"]]
                ids, term = rules.hits(lines)
                if term or ids and not any(x.search(path) for x in rules.exclude):
                    add("hit", path, "、".join(ids + ["LOCAL_TERM"] * term))
                elif ids:
                    add("excluded", path, "、".join(ids))
        if f["new"]:
            whole(path + " の名前", f["path"].encode("latin-1"), True)
    whole("commit メッセージ", commit["message"].encode("latin-1"))
    return found


def main() -> int:
    given = json.loads(sys.stdin.buffer.read())
    rules = Rules(given["rules"])
    found = [x for c in given["commits"] for x in scan_commit(rules, c)]
    sys.stdout.buffer.write(json.dumps({"seen": len(given["commits"]), "found": found}).encode())
    return 0


if __name__ == "__main__":
    sys.exit(main())
