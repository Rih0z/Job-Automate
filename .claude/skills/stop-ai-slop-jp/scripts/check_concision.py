#!/usr/bin/env python3
"""check_concision.py — 日本語の原稿の、機械で見つけられる冗長の候補を出す（stop-ai-slop-jp の採点の証拠）。

使い方:
  python .claude/skills/stop-ai-slop-jp/scripts/check_concision.py <file> [<file> ...] --mode tech|prose

型は skill フォルダの criteria/concision.json（言い回しの型 CN-xx・丸括弧の補足 PN-01・話し言葉 SP-01・文書全体で数える注意書きの繰り返し RC-01・段落の中の同じ文末の連続 EN-01・文書全体の表記ゆれ NV-01 と、1 文の読点の数 CM-01、技術文書だけの文の長さ LN-01・読点の密度 CM-02）。
出力は候補の一覧で、合否を決めない。短い文の連続と箇条は候補に出さない。
  <表示のパス>:<行>: <id> 「<断片>」 → <直し方>（根拠 <technical-documentation.* か japanese-writing.xx>）
  最後に「指摘 <n> 件」。表示のパスは作業 directory からの相対（外の file は file 名だけ）。
段落で見る型（CM-02 の平均・EN-01）は、tech では文の終わりで終わる行に次の行をつないで（一文一改行）1 段落とし、prose では 1 行を 1 段落とする。
見ない所: 囲いのコード（``` か ~~~ から同じ印まで。閉じなければ file の終わりまで）・行頭が > の引用・インラインコード。
表の行（|）と見出し（#）と、仮名も漢字も含まない行は文の長さを見ない。照合の前に書式の制御文字（Unicode の Cf）を除く。
終了コード: 0 = 指摘なし / 1 = 指摘あり / 2 = 引数・file・設定の誤り・想定外の例外（stderr に 1 行）。
file を書かず、ネットワーク・外部コマンド・環境変数を使わない。標準ライブラリだけを使う（Python 3.8 以上）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

RULES_PATH = Path(__file__).resolve().parent.parent / "criteria" / "concision.json"
MODES = ("tech", "prose")
JA = re.compile(r"[ぁ-んァ-ヶ一-龥々]")
SPLIT = re.compile(r"([。！？!?])")
INLINE = re.compile(r"(`+)(.+?)(?<!`)\1(?!`)")
# Unicode 15.1 の DerivedCoreProperties.txt の Default_Ignorable_Code_Point（既定で無視する字）。照合の前に除く。
DEFAULT_IGNORABLE = (
    (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5),
    (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164),
    (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF),
)
BULLET = re.compile(r"^\s*(?:[-*]|[0-9]+\.)\s+")
# 項目の始まり（箇条書き・番号・丸括弧の番号・丸数字・脚注の定義）。ここから新しい段落とみなす
ITEM_START = re.compile(r"^\s*(?:[-*+]\s|[・•●○◎◆◇■□▪▶※]|[0-9]+[.)]\s|[0-9０-９]+[．）]|[(（][0-9０-９]+[)）]|[①-⑳]|\[\^[^\]]+\]:)")
# 文の終わりで終わる行（後ろの脚注の印・太字の閉じ・閉じ括弧は許す）
SENTENCE_END = re.compile(r"[。！？!?](?:\[\^[^\]]+\]|[*_」』）)\]”\"]|\s)*$")
FOOTNOTE = re.compile(r"\[\^[^\]]+\]")
WORD = re.compile(r"[^\W_]")  # 字か数字
PATTERN_KEYS = ("id", "regex", "fix", "basis", "modes", "hits", "misses")
LENGTH_KEYS = ("id", "max_chars", "fix", "modes", "basis")
REPEAT_KEYS = ("id", "max_sentences", "groups", "fix", "modes", "basis", "hits", "misses")
QUOTED = re.compile(r"「[^「」\n]*」")  # 鉤括弧の中の発言は、文末の連続に数えない
ENDING_KEYS = ("id", "groups", "fix", "modes", "basis", "hits", "misses")
COMMA_KEYS = ("id", "max_commas", "fix", "modes", "basis", "hits", "misses")
DENSITY_KEYS = ("id", "max_sentence_commas", "max_avg", "min_sentences", "fix", "modes", "basis", "hits", "misses")
NOTATION_KEYS = ("id", "fix", "modes", "basis", "hits", "misses")
URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S+")
# 英字の語句: 空白で区切った 1〜3 語。前後に英数字・記号 (_ . / \\ : @ # -) が続くもの (パス・識別子・版) は数えない。
# 4 語以上は英語の文の引用とみなして数えない (文の頭の大文字を表記ゆれと取り違えないため)
ASCII_PHRASE = re.compile(r"(?<![A-Za-z0-9_./\\:@#-])[A-Za-z][A-Za-z0-9]*(?: [A-Za-z][A-Za-z0-9]*)*(?![A-Za-z0-9_/\\:@#-]|\.[A-Za-z0-9])")
QUOTES = re.compile(r"「[^「」\n]*」|『[^『』\n]*』|\"[^\"\n]*\"|“[^”\n]*”")
KATAKANA_RUN = re.compile(r"[ァ-ヴー]+")


class RulesError(Exception):
    """concision.json の誤り。"""


class _Usage(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _Usage(message)


def load_rules(path) -> dict:
    """concision.json を読み、設計の形を確かめる。正規表現はコンパイルして `_re` に持つ。"""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError:
        raise RulesError("concision.json が読めない")
    except ValueError as e:
        raise RulesError("concision.json が JSON でない (%s)" % e.__class__.__name__)
    if not isinstance(data, dict) or data.get("schema") != "concision/v1":
        raise RulesError("concision.json の schema が concision/v1 でない")
    pats = data.get("patterns")
    if not isinstance(pats, list) or not pats:
        raise RulesError("concision.json の patterns が無いか空")
    for p in pats:
        if not isinstance(p, dict) or any(k not in p for k in PATTERN_KEYS):
            raise RulesError("concision.json の型に必須のキーが無い (%s)" % ", ".join(PATTERN_KEYS))
        try:
            p["_re"] = re.compile(p["regex"])
        except re.error:
            raise RulesError("concision.json の %s の正規表現がコンパイルできない" % p["id"])
        if not p["modes"] or any(m not in MODES for m in p["modes"]):
            raise RulesError("concision.json の %s の modes が tech・prose でない" % p["id"])
        if not p["hits"] or not p["misses"]:
            raise RulesError("concision.json の %s の hits か misses が空" % p["id"])
    lr = data.get("length_rule")
    if not isinstance(lr, dict) or any(k not in lr for k in LENGTH_KEYS):
        raise RulesError("concision.json の length_rule に必須のキーが無い (%s)" % ", ".join(LENGTH_KEYS))
    if not isinstance(lr["max_chars"], int) or any(m not in MODES for m in lr["modes"]):
        raise RulesError("concision.json の length_rule の max_chars か modes が違う")
    dr = data.get("density_rule")
    if dr is not None:
        if not isinstance(dr, dict) or any(k not in dr for k in DENSITY_KEYS):
            raise RulesError("concision.json の density_rule に必須のキーが無い (%s)" % ", ".join(DENSITY_KEYS))
        if not dr["modes"] or any(m not in MODES for m in dr["modes"]) or not dr["hits"] or not dr["misses"]                 or not isinstance(dr["max_sentence_commas"], int) or not isinstance(dr["min_sentences"], int)                 or not isinstance(dr["max_avg"], (int, float)) or dr["min_sentences"] < 2:
            raise RulesError("concision.json の density_rule の値が違う")
    cr = data.get("comma_rule")
    if cr is not None:
        if not isinstance(cr, dict) or any(k not in cr for k in COMMA_KEYS):
            raise RulesError("concision.json の comma_rule に必須のキーが無い (%s)" % ", ".join(COMMA_KEYS))
        if not isinstance(cr["max_commas"], int) or isinstance(cr["max_commas"], bool) or cr["max_commas"] < 0                 or not cr["modes"] or any(m not in MODES for m in cr["modes"]):
            raise RulesError("concision.json の comma_rule の max_commas か modes が違う")
    rr = data.get("repeat_rule")
    if rr is not None:
        if not isinstance(rr, dict) or any(k not in rr for k in REPEAT_KEYS) or not rr["groups"]                 or any(m not in MODES for m in rr["modes"]) or not isinstance(rr["max_sentences"], int):
            raise RulesError("concision.json の repeat_rule の形が違う (%s)" % ", ".join(REPEAT_KEYS))
        for g in rr["groups"]:
            try:
                g["_re"] = re.compile(g["regex"])
            except (re.error, KeyError):
                raise RulesError("concision.json の repeat_rule の正規表現がコンパイルできない")
    er = data.get("ending_rule")
    if er is not None:
        if not isinstance(er, dict) or any(k not in er for k in ENDING_KEYS) or not er["groups"] \
                or not er["modes"] or any(m not in MODES for m in er["modes"]) or not er["hits"] or not er["misses"]:
            raise RulesError("concision.json の ending_rule の形が違う (%s)" % ", ".join(ENDING_KEYS))
        for g in er["groups"]:
            try:
                g["_re"] = re.compile(g["regex"])
            except (re.error, KeyError):
                raise RulesError("concision.json の ending_rule の正規表現がコンパイルできない")
            if not isinstance(g.get("max_run"), int) or isinstance(g.get("max_run"), bool) or g["max_run"] < 1:
                raise RulesError("concision.json の ending_rule の max_run が 1 以上の整数でない")
    nr = data.get("notation_rule")
    if nr is not None:
        if not isinstance(nr, dict) or any(k not in nr for k in NOTATION_KEYS) or not nr["modes"] \
                or any(m not in MODES for m in nr["modes"]) or not nr["hits"] or not nr["misses"]:
            raise RulesError("concision.json の notation_rule の形が違う (%s)" % ", ".join(NOTATION_KEYS))
    return data


def notation_variants(text: str):
    """文書全体の表記ゆれ: [(行番号, 断片)]。英字の語句 (1〜3 語) の大文字・小文字の違いと、カタカナの語尾の長音の有無を見る。仮名・漢字を含む行だけを見る。"""
    groups = {}
    for no, s, _l in lines_to_check(text):
        if not JA.search(s):
            continue  # 英語だけの行 (引用・コード片) は見ない
        s = QUOTES.sub(" ", URL.sub(" ", s))  # URL と、括弧・引用符の中の引用は見ない
        for m in ASCII_PHRASE.finditer(s):
            w = m.group(0)
            if len(w) >= 2 and w.count(" ") <= 2:
                groups.setdefault(("a", w.lower()), {}).setdefault(w, []).append(no)
        for m in KATAKANA_RUN.finditer(s):
            w = m.group(0)
            key = w.rstrip("ー")
            if len(key) >= 2 and not key.endswith("ー"):
                groups.setdefault(("k", key), {}).setdefault(w, []).append(no)
    out = []
    for (_kind, _key), forms in groups.items():
        if len(forms) < 2:
            continue
        ranked = sorted(forms.items(), key=lambda kv: (-len(kv[1]), kv[1][0]))
        minority = ranked[-1]
        frag = " と ".join("「%s」(%d 回)" % (w, len(nos)) for w, nos in ranked)
        out.append((minority[1][0], "%s が混在" % _clean(frag)))
    return out


def _clean(text: str, limit: int | None = None) -> str:
    """出力の断片: 制御文字（Cc）・書式の制御文字（Cf）・行と段落の区切り（Zl・Zp）を空白に替え、空白を詰める。"""
    s = "".join(" " if unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp") else ch for ch in text)
    s = " ".join(s.split())
    return s[:limit] if limit else s


def _ignorable(ch: str) -> bool:
    cp = ord(ch)
    return unicodedata.category(ch) == "Cf" or any(a <= cp <= b for a, b in DEFAULT_IGNORABLE)


def normalize(text: str) -> str:
    """照合の前の整え（設計 4 節）: 既定で無視する字と Cf を除いてから NFC にする（改行は残す）。"""
    return unicodedata.normalize("NFC", "".join(ch for ch in text if not _ignorable(ch)))


def _code_content(m) -> str:
    body = m.group(2)
    if len(body) >= 2 and body[0] == " " and body[-1] == " " and body.strip():
        body = body[1:-1]
    return body


def lines_to_check(text: str):
    """(行番号, 型を見る文字列, 長さを見る文字列 or None) を返す。コードのかたまりと引用は返さない。"""
    out = []
    fence = None
    for no, line in enumerate(text.split("\n"), 1):
        st = line.lstrip()
        mark = st[:3] if st[:3] in ("```", "~~~") else None
        if fence is not None:
            if mark == fence:
                fence = None
            continue
        if mark is not None:
            fence = mark
            continue
        if st.startswith(">"):
            continue
        for_patterns = unicodedata.normalize("NFKC", INLINE.sub("", line))
        for_length = None
        if not st.startswith(("|", "#")) and JA.search(line):
            for_length = BULLET.sub("", INLINE.sub(_code_content, line), count=1)
        out.append((no, for_patterns, for_length))
    return out


def _split(text: str):
    """(行番号, 文, 全角の記号で終わる文か) を返す（長さを見る行だけ）。半角の ! ? の後ろは、URL や名前の途中のことがあるので偽にする。"""
    out = []
    for no, _p, s in lines_to_check(text):
        if s is None:
            continue
        parts = [""] + SPLIT.split(s) + [""]  # 前の記号, 文, 終わりの記号, 文, …
        for before, sent, end in zip(parts[::2], parts[1::2], parts[2::2]):
            sent = sent.strip()
            if sent:
                out.append((no, sent, end in ("。", "！", "？") and before not in ("!", "?")))
    return out


def sentences(text: str):
    """(行番号, 文) を返す（長さを見る行だけ）。区切りの記号は字数に含めない。"""
    return [(no, sent) for no, sent, _closed in _split(text)]


def paragraph_starts(text: str, join_lines: bool) -> dict:
    """{行番号: その行の段落の最初の行番号}（長さを見る行だけ）。join_lines が偽なら 1 行を 1 段落とする。

    真なら、文の終わりで終わる行に次の行をつなぐ（一文一改行）。長さを見ない行（空行・見出し・表・日本語の無い行）・飛ばした行（コード・引用）・項目の始まりで切る。
    文の途中で改行した行と frontmatter の行は、文の終わりで終わらないので、つながない。
    """
    raw = text.split("\n")
    out = {}
    for no, _p, s in lines_to_check(text):
        if s is not None:
            joins = join_lines and no - 1 in out and SENTENCE_END.search(raw[no - 2]) and not ITEM_START.match(raw[no - 1])
            out[no] = out[no - 1] if joins else no
    return out


def paragraph_sentences(text: str, join_lines: bool):
    """(行番号, 段落の最初の行番号, 文) を返す。join_lines が真なら、日本語の無い断片は、全角の記号で終わり、脚注の印を除いても字か数字が残る時（「OK。」など）だけ文に数える。"""
    para = paragraph_starts(text, join_lines)
    return [(no, para[no], sent) for no, sent, closed in _split(text)
            if not join_lines or JA.search(sent) or (closed and WORD.search(FOOTNOTE.sub("", sent)))]


def find(text: str, rules: dict, mode: str, join_lines: bool = False):
    """指摘の一覧 [(行番号, id, 断片, 直し方, 根拠)]。text は照合の前に整える（normalize）。

    join_lines は、段落で見る型（CM-02 の平均・EN-01）で、続いた行を 1 つの段落とみなすか。既定は 1 行 1 段落（欄を 1 行ずつ渡す側が使う）。
    """
    text = normalize(text)
    found = []
    for no, s, _l in lines_to_check(text):
        for p in rules["patterns"]:
            if mode not in p["modes"]:
                continue
            for m in p["_re"].finditer(s):
                frag = _clean(s[max(0, m.start() - 10): m.end() + 10])
                found.append((no, p["id"], "「%s」" % frag, p["fix"], p["basis"]))
    lr = rules["length_rule"]
    if mode in lr["modes"]:
        for no, sent in sentences(text):
            if len(sent) > lr["max_chars"]:
                found.append((no, lr["id"], "「%s…」(%d 字)" % (_clean(sent, 20), len(sent)), lr["fix"], lr["basis"]))
    cr = rules.get("comma_rule")
    if cr and mode in cr["modes"]:
        for no, sent in sentences(text):
            n = sent.count("、")
            if n > cr["max_commas"]:
                found.append((no, cr["id"], "「%s…」(読点 %d 個)" % (_clean(sent, 20), n), cr["fix"], cr["basis"]))
    dr = rules.get("density_rule")
    if dr and mode in dr["modes"]:
        by_para = {}
        for no, start, sent in paragraph_sentences(text, join_lines):
            by_para.setdefault(start, []).append(sent)
            n = sent.count("、")
            if n > dr["max_sentence_commas"] and not (cr and mode in cr["modes"] and n > cr["max_commas"]):
                found.append((no, dr["id"], "「%s…」(読点 %d 個)" % (_clean(sent, 20), n), dr["fix"], dr["basis"]))
        for no, sents in by_para.items():
            if len(sents) >= dr["min_sentences"]:
                avg = sum(x.count("、") for x in sents) / len(sents)
                if avg > dr["max_avg"]:
                    found.append((no, dr["id"], "「%s…」の段落 (1 文あたり読点 %.2f 個)" % (_clean(sents[0], 20), avg), dr["fix"], dr["basis"]))
    rr = rules.get("repeat_rule")
    if rr and mode in rr["modes"]:
        all_sentences = sentences(text)
        for g in rr["groups"]:
            hits = [(no, s) for no, s in all_sentences if g["_re"].search(s)]
            for no, sent in hits[rr["max_sentences"]:]:
                frag = "「%s…」(注意書き「%s」が %d 行目と重なる)" % (_clean(sent, 20), g["name"], hits[0][0])
                found.append((no, rr["id"], frag, rr["fix"], rr["basis"]))
    er = rules.get("ending_rule")
    if er and mode in er["modes"]:
        for g in er["groups"]:
            run, prev = 0, None
            for no, start, sent in paragraph_sentences(QUOTED.sub("「」", text), join_lines):
                tail = re.sub(r"(?:[（(][^（）()]*[）)]\s*)+$", "", sent.strip())
                tail = re.sub(r"[」』）)\]…―\s]+$", "", tail)
                if g["_re"].search(tail):
                    run = run + 1 if prev == start else 1
                    if run == g["max_run"] + 1:
                        frag = "「%s…」(%sが %d 文続く)" % (_clean(sent, 20), g["name"], run)
                        found.append((no, er["id"], frag, er["fix"], er["basis"]))
                else:
                    run = 0
                prev = start
    nr = rules.get("notation_rule")
    if nr and mode in nr["modes"]:
        for no, frag in notation_variants(text):
            found.append((no, nr["id"], frag, nr["fix"], nr["basis"]))
    found.sort(key=lambda f: f[0])
    return found


def display_path(arg: str) -> str:
    p = Path(arg)
    try:
        rel = os.path.relpath(str(p.resolve()), str(Path.cwd().resolve()))
    except ValueError:
        return p.name
    if rel == ".." or rel.startswith(".." + os.sep) or os.path.isabs(rel):
        return p.name
    return rel.replace(os.sep, "/")


def _read(arg: str) -> str:
    try:
        raw = Path(arg).read_bytes()
    except FileNotFoundError:
        raise RulesError("file が無い: %s" % display_path(arg))
    except OSError:
        raise RulesError("file が読めない: %s" % display_path(arg))
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise RulesError("UTF-8 で読めない: %s" % display_path(arg))
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def main(argv=None) -> int:
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            try:
                st.reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass
    try:
        ap = _Parser(prog="check_concision.py", add_help=True)
        ap.add_argument("files", nargs="+")
        ap.add_argument("--mode", required=True, choices=MODES)
        try:
            args = ap.parse_args(argv)
        except _Usage as e:
            sys.stderr.write("check_concision: 引数の誤り: %s\n" % _clean(str(e)))
            return 2
        rules = load_rules(RULES_PATH)
        texts = [(f, _read(f)) for f in args.files]
        total = 0
        for f, text in texts:
            name = _clean(display_path(f))
            for no, rid, frag, fix, basis in find(text, rules, args.mode, join_lines=args.mode == "tech"):
                print("%s:%d: %s %s → %s（根拠 %s）" % (name, no, rid, frag, fix, "・".join(basis)))
                total += 1
        print("指摘 %d 件" % total)
        return 1 if total else 0
    except RulesError as e:
        sys.stderr.write("check_concision: %s\n" % _clean(str(e)))
        return 2
    except Exception as e:  # noqa: BLE001 - 想定外の例外も 1 行で exit 2（traceback を出さない）
        sys.stderr.write("check_concision: 内部の誤り (%s)\n" % e.__class__.__name__)
        return 2


if __name__ == "__main__":
    sys.exit(main())
