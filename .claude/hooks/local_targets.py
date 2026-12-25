#!/usr/bin/env python3
"""local_targets.py — 端末ローカルの監査・テスト対象（gitignore した .claude/local-targets.json）を扱う CLI（v4）。

規則の本体: CLAUDE.md の local-targets の段落（KH-0013）。設計: .tmp/plans/2026-11-29-local-audit-targets-v4.md。
公開リポジトリに業務リポジトリの名前を書かずに、この端末だけで監査・テストのループを回すための置き場で、
名前が push されるのを git の pre-push hook（.claude/hooks/git-pre-push-local-targets.sh → githook pre-push）で止める。
標準ライブラリだけで動く（Python 3.8+）。

サブコマンド（--root で repo のルートを指定できる。既定は CLAUDE_PROJECT_DIR > この script の 2 つ上。
設定ファイルは、git の repo なら common dir の親〈main の作業ツリーの root〉から読む）:
  ensure              .gitignore の行・雛形・git の pre-push hook を入れ、形と対象の実在を確かめる。0 / 3 利用者に聞く / 2 不正
  list [--role R]     実在する対象のパスを JSON 配列で出す（何も書かない。伏せ字にしない）。0 / 3 / 2
  githook pre-push    git の pre-push hook の本体。cwd（git が作業ツリーの root にする）から repo を決める。0 通す / 1 止める。
                      名前の照合に続けて、送る commit・tag の会社のアドレスも照らす（CR-198・KH-0025。下の「アドレスの照合」）
  hook-status         git の pre-push hook が local-targets を呼ぶかを見る。0 有効 / 3 無効 / 2 判定できない
  scan-unpushed       remote ごとの未 push の commit を照合する（補助の gate 用）。0 / 1 検出 / 2 評価できない
  hook session-start  SessionStart 用。ensure の結果を context 向けの文で出す。常に 0
  hook pre-git        PreToolUse(Bash) の補助の gate 用。止める時だけ deny の JSON を出す。判定できた時は 0、想定外は 2
外に出す文字列は、list の出力を除き、すべて mask() で語を伏せ字にする。資格情報は読まない。外部コマンドは git だけ。
試験の継ぎ目: LOCAL_TARGETS_TEST_RAISE=1 で githook の名前の照合の始めに例外を起こす（本番では設定しない）。

アドレスの照合: main の作業ツリーの .claude/commit-identity.local.json（gitignore。形は commit_identity.py）の会社のドメインと、
送る先にまだ無い commit・tag の作者・committer・tagger・文を照らす。設定が無ければ知らせて通し、評価できない時は止める。
見つけられない物: 平文の @ とドメインが続かない書き方（base64・%40・全角の ＠・ドメインの直後に . と語が続く形など）、署名の中身、設定に無いドメイン、file の中身と名前
（private_terms に @ドメイン を足した端末では名前の照合が見る）、--no-verify などで hook を飛ばした push。
"""
import argparse
import bz2
import io
import json
import lzma
import os
import re
import subprocess
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path

SCHEMA = "local-targets/v1"
REL = ".claude/local-targets.json"
IDENTITY_REL = ".claude/commit-identity.local.json"
ENTRY_REL = ".claude/hooks/git-pre-push-local-targets.sh"
MARK = "# local-targets pre-push v1"
ROLES = {"audit", "test"}
TOP_KEYS = {"schema", "targets", "private_terms"}
TARGET_KEYS = {"path", "roles"}
OK, HIT, BAD, ASK = 0, 1, 2, 3
ZERO = "0" * 40
PFX = "[local-targets] "
TEMPLATE = {"schema": SCHEMA, "targets": [], "private_terms": []}
SHORT_NAME = re.compile(r"[A-Za-z]{1,5}")
# hook を飛ばす形の部分一致（no-veri は git が受け付ける途中までの書き方 --no-veri・--no-verif も当てる）
BYPASS_WORDS = ("no-veri", "hookspath", "config-env", "send-pack", "local_targets_")
ENCODINGS = ("utf-8", "utf-16-le", "utf-16-be", "cp932")


class GitError(Exception):
    pass


class CannotEvaluate(Exception):
    """圧縮 file の中身を照合できない（展開できない形式・壊れている・暗号化・上限を超えた）。push は止める。"""


# 圧縮 file の展開の上限（push 全体）。変えるのはコードの変更（レビューを通す）だけにする。環境変数の継ぎ目は作らない。
MAX_EXPAND_BYTES = 64 * 1024 * 1024
MAX_ENTRIES = 10000
MAX_DEPTH = 3
IMAGE_FILTERS = {b"DCTDecode", b"JPXDecode", b"CCITTFaxDecode", b"JBIG2Decode"}


# ---------- 純粋関数 ----------
def is_abs(p):
    return bool(re.match(r"^[A-Za-z]:[\\/]", p) or p.startswith("/"))


def strip_sep(p):
    s = p.rstrip("\\/")
    return s if s else p


def _dedupe(items):
    seen, out = set(), []
    for x in items:
        k = x.casefold()
        if x and k not in seen:
            seen.add(k)
            out.append(x)
    return out


def path_variants(p):
    """パスの書き方の変種（そのまま・\\ 区切り・/ 区切り・JSON エスケープ・Git Bash 形式）。"""
    p = strip_sep(p)
    out = [p]
    m = re.match(r"^([A-Za-z]):[\\/]?(.*)$", p)
    g = re.match(r"^/([A-Za-z])(?:/(.*))?$", p)
    if m:
        drive, rest = m.group(1), m.group(2)
    elif g:
        drive, rest = g.group(1).upper(), g.group(2) or ""
    else:
        return out
    back = drive + ":\\" + rest.replace("/", "\\")
    fwd = drive + ":/" + rest.replace("\\", "/")
    out += [back, fwd, back.replace("\\", "\\\\"), "/" + drive.lower() + "/" + rest.replace("\\", "/")]
    return _dedupe(out)


def dirname_of(p):
    return re.split(r"[\\/]", strip_sep(p))[-1]


def name_is_term(name):
    return bool(name) and not SHORT_NAME.fullmatch(name)


def build_terms(cfg):
    terms = []
    for t in cfg.get("targets") or []:
        p = t.get("path") if isinstance(t, dict) else None
        if not isinstance(p, str) or not p:
            continue
        terms += path_variants(p)
        name = dirname_of(p)
        if name_is_term(name):
            terms.append(name)
    terms += [x for x in cfg.get("private_terms") or [] if isinstance(x, str) and x]
    return _dedupe(terms)


def raw_terms(obj):
    """形が不正な設定からも伏せ字の語を作る（キーと文字列の値の全部。決まった語は除く）。"""
    fixed = TOP_KEYS | TARGET_KEYS | ROLES | {SCHEMA}
    found = []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(k, str) and k not in fixed and len(k) >= 3:
                    found.append(k)
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and o not in fixed and len(o) >= 3:
            found.append(o)
            if is_abs(o):
                found.extend(path_variants(o))
                name = dirname_of(o)
                if name_is_term(name):
                    found.append(name)

    walk(obj)
    return _dedupe(found)


def mask(text, terms):
    """語を伏せる。残すのは先頭の 2 文字まで（3・4 文字の語は 1 文字、1・2 文字の語は 0 文字）。"""
    for term in sorted(terms, key=len, reverse=True):
        keep = min(2, (len(term) - 1) // 2)
        text = re.sub(re.escape(term), lambda m: m.group(0)[:keep] + "***", text, flags=re.IGNORECASE)
    return text


def _added(lines, diff_hdr, hunk_hdr, plus):
    out, in_hunk = [], False
    for ln in lines:
        if ln.startswith(diff_hdr):
            in_hunk = False
        elif ln.startswith(hunk_hdr):
            in_hunk = True
        elif in_hunk and ln.startswith(plus):
            out.append(ln[1:])
    return out


def added_lines(diff_text):
    """差分の追加行（hunk の中で + で始まる行。内容が ++ で始まる行を +++ のヘッダーと取り違えない）。"""
    return _added(diff_text.splitlines(), "diff --git ", "@@", "+")


def added_lines_bytes(diff_bytes):
    """バイト列の差分の追加行。git は \\n のバイトで行を切るので、\\n だけで分ける（\\r は内容として残す）。"""
    return _added(diff_bytes.split(b"\n"), b"diff --git ", b"@@", b"+")


def find_hits_bytes(added_line_bytes, terms):
    """追加行のバイト列を \\n でつなぎ直し、各語の UTF-8・UTF-16LE・UTF-16BE・cp932 のバイト列を探す。見つかった語の list。"""
    hay = b"\n".join(added_line_bytes)
    hay_low = hay.lower()               # bytes.lower() は ASCII の英字のバイトだけを小文字にする
    found = []
    for term in terms:
        for enc in ENCODINGS:
            try:
                needle = term.encode(enc)
            except UnicodeEncodeError:
                continue
            if enc == "cp932" and not term.isascii():
                hit = needle in hay     # cp932 の 2 バイト目に英字のバイトが入るので小文字にしない
            else:
                hit = needle.lower() in hay_low
            if hit:
                found.append(term)
                break
    return found


def find_hits(lines, terms):
    hits = []
    folded = [(t, t.casefold()) for t in terms]
    for i, ln in enumerate(lines, 1):
        low = ln.casefold()
        for t, tf in folded:
            if tf in low:
                hits.append((i, t))
    return hits


def blob_kind(data):
    """先頭のバイトで形式を決める。None は知らない形式（scan_blob では何もしない）。"""
    if data.startswith(b"PK\x03\x04"):
        return "zip"
    if data.startswith(b"\x1f\x8b\x08"):                 # 3 バイト目は deflate の 8
        return "gzip"
    if (data.startswith(b"BZh") and data[3:4] in (b"1", b"2", b"3", b"4", b"5", b"6", b"7", b"8", b"9")
            and data[4:10] in (b"\x31\x41\x59\x26\x53\x59", b"\x17\x72\x45\x38\x50\x90")):
        return "bz2"                                     # block の印か、空の stream の印まで見る
    if data.startswith(b"\xfd7zXZ\x00"):
        return "xz"
    if data.startswith(b"%PDF-"):
        return "pdf"
    if (data.startswith(b"7z\xbc\xaf\x27\x1c") or data.startswith(b"Rar!\x1a\x07")
            or data.startswith(b"\x28\xb5\x2f\xfd")):
        return "refuse"
    if (data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"\xff\xd8\xff")
            or data.startswith(b"GIF87a") or data.startswith(b"GIF89a")
            or (data[:4] == b"RIFF" and data[8:12] == b"WEBP") or data.startswith(b"BM")):
        return "image"
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return "utf16"
    return None


def _new_decompressor(kind):
    if kind == "gzip":
        return zlib.decompressobj(16 + zlib.MAX_WBITS)
    if kind == "bz2":
        return bz2.BZ2Decompressor()
    if kind == "xz":
        return lzma.LZMADecompressor()
    return zlib.decompressobj()


def _decompress(data, kind, limit, name):
    """塊ごとに、残りのバイト列が空になるまで展開する（塊をつないだ file の 2 つ目以降も読む）。
    最後に残るバイト列が全部 0 なら読み飛ばし、0 以外を含めば CannotEvaluate。
    合計が limit を 1 バイトでも超えたら CannotEvaluate。壊れていても CannotEvaluate。PDF の Flate は塊 1 つだけ。"""
    out = bytearray()
    buf = data
    while True:
        d = _new_decompressor(kind)
        try:
            chunk = d.decompress(buf, limit + 1 - len(out))
        except (zlib.error, OSError, EOFError, lzma.LZMAError, ValueError):
            raise CannotEvaluate(f"壊れた圧縮 file（{name}）")
        out += chunk
        if len(out) > limit:
            raise CannotEvaluate(f"展開の上限を超えた圧縮 file（{name}）")
        if not d.eof:
            if len(out) >= limit + 1 or getattr(d, "unconsumed_tail", b""):
                raise CannotEvaluate(f"展開の上限を超えた圧縮 file（{name}）")
            raise CannotEvaluate(f"壊れた圧縮 file（{name}）")
        rest = d.unused_data
        if kind == "flate" or not rest:
            return bytes(out)
        if rest.strip(b"\x00") == b"":
            return bytes(out)                         # 末尾の 0 埋めは読み飛ばす
        if blob_kind(rest) != kind:
            raise CannotEvaluate(f"読めない余りのある圧縮 file（{name}）")
        buf = rest


def _unpredict_png(data, columns, colors, bpc, name):
    """PDF の PNG の predictor（行ごとの filter: None・Sub・Up・Average・Paeth）を戻す。"""
    rowlen = (columns * colors * bpc + 7) // 8
    bpp = max(1, (colors * bpc + 7) // 8)
    step = rowlen + 1
    if rowlen <= 0 or len(data) % step:
        raise CannotEvaluate(f"PNG の predictor の行の長さが合わない PDF の stream（{name}）")
    out, prev = bytearray(), bytearray(rowlen)
    for r in range(0, len(data), step):
        f, row = data[r], bytearray(data[r + 1:r + step])
        if f > 4:
            raise CannotEvaluate(f"PNG の predictor の filter が不正な PDF の stream（{name}）")
        for i in range(rowlen):
            a = row[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if f == 1:
                row[i] = (row[i] + a) % 256
            elif f == 2:
                row[i] = (row[i] + b) % 256
            elif f == 3:
                row[i] = (row[i] + (a + b) // 2) % 256
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                row[i] = (row[i] + (a if pa <= pb and pa <= pc else (b if pb <= pc else c))) % 256
        out += row
        prev = row
    return bytes(out)


_PDF_INT = {k: re.compile(rb"/" + k + rb"\s+(\d+)") for k in (b"Predictor", b"Columns", b"Colors", b"BitsPerComponent")}


def _pdf_int(dic, key, default):
    m = _PDF_INT[key].search(dic)
    return int(m.group(1)) if m else default


_PDF_WS = b"\x00\t\n\f\r "
# 字句の特別な字と、endstream（前後を問わない）と stream の語（前が空白・区切り・先頭、後ろが空白・区切り・終わり）
_PDF_TOKEN = re.compile(rb"[%()<>\\]|endstream|(?<![^\x00\t\n\f\r ()<>\[\]{}%])stream(?=[\x00\t\n\f\r ()<>\[\]{}/%]|\Z)")
_PDF_HEAD_WS = b" \t\r\n"                 # HEAD が辞書と stream の語の間で飛ばす空白
_PDF_HEAD_STREAM = re.compile(rb"(?<!end)stream\r?\n")    # HEAD が stream とみなした位置
_PDF_NAME_HEX = re.compile(rb"#[0-9A-Fa-f]{2}")
_PDF_NAME_WITH_HASH = re.compile(rb"/([^\x00\t\n\f\r ()<>\[\]{}/%]*#[^\x00\t\n\f\r ()<>\[\]{}/%]*)")
_PDF_IN_STRING = re.compile(rb"[()\\]")
_PDF_EOL = re.compile(rb"[\r\n]")
_PDF_HEX = re.compile(rb"[0-9A-Fa-f\x00\t\n\f\r ]*")
_PDF_ENCRYPT = re.compile(rb"/Encrypt(?=[\x00\t\n\f\r ()<>\[\]{}/%]|\Z)")


def _pdf_head_dict(data, close_end, floor):
    """HEAD（直す前）の後ろ向きの読み。data[close_end-2:close_end] の >> から << と >> を数えて遡る。
    辞書の読みの照合だけに使う（CR-118 の rev.10）。floor（字句で読んだ辞書の << の位置）より前に出たら None。"""
    depth, i = 0, close_end
    while True:                            # 1 バイトずつ戻る代わりに、手前で最も近い >> か << へ rfind で跳ぶ（結果は同じ）
        gt, lt_ = data.rfind(b">>", floor, i), data.rfind(b"<<", floor, i)
        if gt < 0 and lt_ < 0:
            return None
        if gt > lt_:
            depth += 1
            i = gt
        else:
            depth -= 1
            if depth == 0:
                return data[lt_ + 2:close_end - 2]
            i = lt_


_PDF_FILTER = re.compile(rb"/Filter\s*(\[[^\]]*\]|/\w+)")
_PDF_FILTER_NAME = re.compile(rb"/(\w+)")
_PDF_PARMS = re.compile(rb"/DecodeParms\s*(<<.*?>>|\[)", re.DOTALL)


def _pdf_filter_parms(dic):                # 正規表現は HEAD の scan_blob と同じ（前もって compile するだけ）
    filters = _PDF_FILTER_NAME.findall((_PDF_FILTER.search(dic) or [b"", b""])[1])
    return filters, _PDF_PARMS.search(dic)


def _pdf_decision(dic):
    """呼び出し側（scan_blob）が stream の中身をどう扱うか。HEAD の scan_blob と同じ正規表現・同じ順。"""
    filters, parms = _pdf_filter_parms(dic)
    if any(f in IMAGE_FILTERS for f in filters):
        return ("skip",)
    if not filters:
        return ("inflate",)                # zlib の保険（DecodeParms は見ない）
    if filters != [b"FlateDecode"]:
        return ("stop", "filter")
    if not parms:
        return ("inflate",)
    if parms.group(1) == b"[":
        return ("stop", "parms")
    p = parms.group(1)
    predictor = _pdf_int(p, b"Predictor", 1)
    if 10 <= predictor <= 15:
        return ("png", _pdf_int(p, b"Columns", 1), _pdf_int(p, b"Colors", 1), _pdf_int(p, b"BitsPerComponent", 8))
    if predictor == 1:
        return ("inflate",)
    return ("stop", "predictor", predictor)


def _pdf_lex(data):
    """PDF を前から字句として読み（ISO 32000-1 の 7.2.3・7.3.4・7.3.7・7.3.8）、(辞書のバイト列, stream の中身) を順に返す。
    辞書は外側の << >> を除き、文字列・16 進文字列・コメントの中身を空白にしたもの。見落としにつながる壊れ方は
    CannotEvaluate、状態を変えない字（文字列の外の ) とバックスラッシュ、単独の >）は読み流す（規則は CR-118 の設計）。"""
    san = bytearray(data)                  # 文字列・コメント・stream の中身を空白にした写し（辞書と暗号化の判定に使う）
    stack, last, pos = [], None, 0         # last = 直前の最上位の辞書（中身の始まり, >> の位置）
    keywords = set()                       # 字句として読んで返した stream の語の位置
    while True:
        m = _PDF_TOKEN.search(data, pos)
        if m is None:
            break
        i, c = m.start(), m.group(0)
        if c == b"%":
            e = _PDF_EOL.search(data, i)
            e = e.start() if e else len(data)
            san[i:e] = b" " * (e - i)
            pos = e
        elif c == b"(":
            depth, j = 1, i + 1
            while depth:
                k = _PDF_IN_STRING.search(data, j)
                if k is None:
                    raise CannotEvaluate("壊れた PDF（閉じない文字列）")
                ch, j = k.group(0), k.end()
                if ch == b"\\":
                    j += 1                 # \ の次の 1 バイトは数えない
                else:
                    depth += 1 if ch == b"(" else -1
            body = data[i + 1:j - 1]
            if b"endstream" in body or b"endobj" in body:
                raise CannotEvaluate("object をまたぐ文字列のある PDF")
            san[i + 1:j - 1] = b" " * len(body)
            pos = j
        elif c in (b")", b"\\"):
            pos = i + 1
        elif c == b"<":
            if data[i + 1:i + 2] == b"<":
                stack.append(i + 2)
                pos = i + 2
                continue
            e = data.find(b">", i + 1)
            if e == -1:
                raise CannotEvaluate("壊れた PDF（閉じない 16 進文字列）")
            if not _PDF_HEX.fullmatch(data, i + 1, e):
                raise CannotEvaluate("壊れた 16 進文字列のある PDF")
            san[i + 1:e] = b" " * (e - i - 1)
            pos = e + 1
        elif c == b">":
            if data[i + 1:i + 2] != b">":
                pos = i + 1
                continue
            if not stack:
                raise CannotEvaluate("壊れた PDF（>> に対応する << が無い）")
            begin = stack.pop()
            if not stack:
                last = (begin, i)
            pos = i + 2
        elif c == b"endstream":
            raise CannotEvaluate("object をまたぐ文字列のある PDF（stream の外の endstream）")
        else:                              # stream の語
            k = m.end()
            if data[k:k + 2] == b"\r\n":
                begin_payload = k + 2
            elif data[k:k + 1] == b"\n":
                begin_payload = k + 1
            else:
                raise CannotEvaluate("壊れた stream のある PDF（stream の語の後が改行でない）")
            if stack or last is None or data[last[1] + 2:i].strip(_PDF_HEAD_WS):
                raise CannotEvaluate("辞書を読めない stream のある PDF")
            end = data.find(b"endstream", begin_payload)
            if end == -1:
                raise CannotEvaluate("壊れた stream のある PDF（endstream が無い）")
            sdict = bytes(san[last[0]:last[1]])
            if b"#" in sdict and _PDF_NAME_HEX.search(sdict):
                raise CannotEvaluate("名前に #xx のある stream の辞書のある PDF")
            f = _PDF_FILTER.search(sdict)
            if f and sdict.count(b"<<", 0, f.start()) != sdict.count(b">>", 0, f.start()):
                raise CannotEvaluate("入れ子の辞書の /Filter のある stream の辞書のある PDF")
            pm = _PDF_PARMS.search(sdict)
            if pm and sdict.count(b"<<", 0, pm.start()) != sdict.count(b">>", 0, pm.start()):
                raise CannotEvaluate("入れ子の辞書の /DecodeParms のある stream の辞書のある PDF")
            if pm and b"<<" in pm.group(1)[2:]:
                raise CannotEvaluate("DecodeParms の値の中の辞書のある stream の辞書のある PDF")
            # すべての stream で HEAD の読みと比べる（近道を置かない。CR-118 の rev.10）。(a) 文字列などを空白にした写しの上の
            # HEAD の読みが字句の辞書と同じ（違いは文字列・コメントの中身だけから来る） (b) HEAD の生の読みが辞書の外へ出たら
            # 新しい判断が止める (c) HEAD の判断が展開なら同じ判断か止める
            floor = last[0] - 2
            if _pdf_head_dict(san, last[1] + 2, floor) != sdict:
                raise CannotEvaluate("辞書の読みが分かれる stream のある PDF")
            head = _pdf_head_dict(data, last[1] + 2, floor)   # None は HEAD の読みが辞書の外へ出た（判断を決められない）
            if head is None or _pdf_decision(head)[0] in ("inflate", "png"):
                ndec = _pdf_decision(sdict)
                if ndec[0] != "stop" and (head is None or ndec != _pdf_decision(head)):
                    raise CannotEvaluate("辞書の読みが分かれる stream のある PDF")
            keywords.add(i)
            yield sdict, data[begin_payload:end]
            san[begin_payload:end] = b" " * (end - begin_payload)
            last, pos = None, end + len(b"endstream")
    if stack:
        raise CannotEvaluate("壊れた PDF（閉じない辞書）")
    for m in _PDF_HEAD_STREAM.finditer(data):   # HEAD が stream とみなした位置は、すべて字句の stream の語であること
        if m.start() not in keywords:
            raise CannotEvaluate("字句と合わない stream の語のある PDF")
    if _PDF_ENCRYPT.search(san):
        raise CannotEvaluate("暗号化された PDF")
    if b"#" in san:                            # 名前の #xx は名前ごとに戻して比べる
        for m in _PDF_NAME_WITH_HASH.finditer(san):
            if _PDF_NAME_HEX.sub(lambda x: bytes([int(x.group(0)[1:], 16)]), m.group(1)) == b"Encrypt":
                raise CannotEvaluate("暗号化された PDF")


def _pdf_decoded_names(data):
    """名前の #xx を戻した形のうち、元と違うもの（対象の名前を #xx で書いた混入の照合に使う。CR-118 の rev.10）。"""
    if b"#" not in data:
        return []
    out = []
    for m in _PDF_NAME_WITH_HASH.finditer(data):
        d = _PDF_NAME_HEX.sub(lambda x: bytes([int(x.group(0)[1:], 16)]), m.group(1))
        if d != m.group(1):
            out.append(d)
    return out


def _pdf_streams(data):
    """_pdf_lex の結果を送る。CannotEvaluate 以外の例外（字句の読みの誤り）は止める側に包む。"""
    try:
        yield from _pdf_lex(data)
    except CannotEvaluate:
        raise
    except Exception as e:
        raise CannotEvaluate(f"PDF の字句を読めない（{type(e).__name__}）") from e


def scan_blob(data, name, terms, remaining_bytes, remaining_entries, depth=0):
    """圧縮 file などの中身を照合する。(見つかった場所の list, 展開したバイト数, entry 数)。照合できない時は CannotEvaluate。"""
    kind = blob_kind(data)
    if kind is None or kind == "image":
        return [], 0, 0
    if kind == "utf16":
        return [f"UTF-16 の file {name} の中に {t}" for t in find_hits_bytes([data], terms)], 0, 0
    if kind == "refuse":
        raise CannotEvaluate(f"中身を照合できない圧縮 file（{name}）")
    if depth >= MAX_DEPTH:
        raise CannotEvaluate(f"入れ子が深すぎる圧縮 file（{name}）")
    hits, used, count = [], 0, 0

    def add(found, where="の中に"):
        for t in found:
            h = f"圧縮 file {name} {where} {t}"
            if h not in hits:
                hits.append(h)

    def inner(content, inner_name):
        nonlocal used, count
        add(find_hits_bytes([content], terms))
        sub, sub_used, sub_count = scan_blob(content, inner_name, terms, remaining_bytes - used,
                                             remaining_entries - count, depth + 1)
        used += sub_used
        count += sub_count
        hits.extend(h for h in sub if h not in hits)

    if kind == "zip":
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
            infos = z.infolist()
        except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, ValueError, EOFError):
            raise CannotEvaluate(f"壊れた圧縮 file（{name}）")
        for info in infos:
            count += 1
            if count > remaining_entries:
                raise CannotEvaluate(f"展開の上限を超えた圧縮 file（{name}）")
            raw = info.filename.encode("utf-8" if info.flag_bits & 0x800 else "cp437", errors="replace")
            name_hits = [t for _, t in find_hits([info.filename], terms)] + find_hits_bytes([raw], terms)
            add(_dedupe(name_hits), "の entry 名に")
            if info.flag_bits & 0x1:
                raise CannotEvaluate(f"暗号化された圧縮 file（{name}）")
            if info.file_size > remaining_bytes - used:
                raise CannotEvaluate(f"展開の上限を超えた圧縮 file（{name}）")
            try:
                content = z.read(info)
            except (NotImplementedError, RuntimeError, zipfile.BadZipFile, zlib.error, EOFError, OSError):
                raise CannotEvaluate(f"中身を照合できない圧縮 file（{name}）")
            used += len(content)
            if used > remaining_bytes:
                raise CannotEvaluate(f"展開の上限を超えた圧縮 file（{name}）")
            inner(content, f"{name}/{info.filename}")
        return hits, used, count

    if kind in ("gzip", "bz2", "xz"):
        content = _decompress(data, kind, remaining_bytes - used, name)
        used += len(content)
        inner(content, name)
        return hits, used, count

    # pdf: 本体のバイト列と、stream を filter ごとに
    add(find_hits_bytes([data] + _pdf_decoded_names(data), terms))
    for dic, payload in _pdf_streams(data):
        decision = _pdf_decision(dic)                  # 判断の決め方は _pdf_lex の照合と共有する
        if decision[0] == "skip":
            continue                                   # 画像の符号化は受け入れる形（zlib の保険も当てない）
        try:                                           # 保険: 辞書の読み違えで FlateDecode を見落としても中身を照合する
            content = _decompress(payload, "flate", remaining_bytes - used, name)
        except CannotEvaluate:
            content = None
        if content is not None:
            used += len(content)                       # 1 回だけ数え、FlateDecode の規則でもこの結果を使う
        if not _pdf_filter_parms(dic)[0]:
            if content is not None:
                add(find_hits_bytes([content] + _pdf_decoded_names(content), terms))
            continue                                   # 圧縮されていない stream は本体の照合で見ている
        if decision == ("stop", "filter"):
            raise CannotEvaluate(f"中身を照合できない PDF の stream（{name}）")
        if content is None:
            content = _decompress(payload, "flate", remaining_bytes - used, name)   # 失敗の理由を CannotEvaluate で送る
        if decision == ("stop", "parms"):
            raise CannotEvaluate(f"中身を照合できない PDF の stream（{name}）")
        if decision[0] == "stop":
            raise CannotEvaluate(f"中身を照合できない PDF の stream（predictor {decision[2]}。{name}）")
        if decision[0] == "png":
            content = _unpredict_png(content, decision[1], decision[2], decision[3], name)
        add(find_hits_bytes([content] + _pdf_decoded_names(content), terms))
    return hits, used, count


def validate(cfg):
    if not isinstance(cfg, dict):
        return ["ルートが JSON の object でない"]
    errs = [f"未知のキー: {k}" for k in sorted(set(cfg) - TOP_KEYS)]
    if cfg.get("schema") != SCHEMA:
        errs.append(f"schema が {SCHEMA} でない")
    targets = cfg.get("targets")
    if not isinstance(targets, list):
        errs.append("targets が配列でない")
        targets = []
    for i, t in enumerate(targets, 1):
        if not isinstance(t, dict):
            errs.append(f"targets #{i}: object でない")
            continue
        errs += [f"targets #{i}: 未知のキー: {k}" for k in sorted(set(t) - TARGET_KEYS)]
        p = t.get("path")
        if not isinstance(p, str) or not is_abs(p):
            errs.append(f"targets #{i}: path が絶対パスでない")
        roles = t.get("roles")
        if not isinstance(roles, list) or not roles:
            errs.append(f"targets #{i}: roles が空（audit・test から 1 つ以上）")
        else:
            errs += [f"targets #{i}: 未知の role: {r}" for r in roles if r not in ROLES]
    pt = cfg.get("private_terms", [])
    if not isinstance(pt, list) or not all(isinstance(x, str) and x for x in pt):
        errs.append("private_terms が空でない文字列の配列でない")
    return errs


def ensure_gitignore_text(text):
    line = REL
    if any(ln.strip() in (line, "/" + line) for ln in text.splitlines()):
        return text, False
    nl = "\r\n" if "\r\n" in text else "\n"
    if text and not text.endswith("\n"):
        text += nl
    return text + line + nl, True


def parse_prepush(text):
    """git の pre-push の stdin（<local ref> <local sha> <remote ref> <remote sha> の行）を読む。"""
    out = []
    for ln in text.splitlines():
        if not ln.strip():
            continue
        parts = ln.split()
        if len(parts) != 4:
            raise ValueError("pre-push の入力の行の形が違う")
        out.append(tuple(parts))
    return out


def push_range(lsha, rsha, remote, remote_names, has_object):
    """照合する commit の範囲（git log の引数）。削除の push は None。"""
    if lsha == ZERO:
        return None
    if rsha != ZERO and has_object:
        return [f"{rsha}..{lsha}"]
    if remote in remote_names:
        return [lsha, "--not", f"--remotes={remote}"]
    return [lsha, "--not", "--remotes"]


def identity_range(lsha, exclude):
    """アドレスを照らす commit の範囲（git rev-list の引数）。exclude は送る先に既にある物。"""
    return [lsha, "--not", *exclude, "--"] if exclude else [lsha, "--"]


# ASCII の字を同じバイトで書く文字コードだけ。ほか（UTF-16 など）は、バイト列のままでは照らせない
IDENTITY_ENCODINGS = {b"utf-8", b"utf8", b"us-ascii", b"iso-8859-1", b"iso-8859-15", b"windows-1252", b"cp932",
                      b"windows-31j", b"shift_jis", b"sjis", b"euc-jp"}
IDENTITY_FIELDS = ((b"author ", "作者"), (b"committer ", "committer"), (b"tagger ", "tagger"))
IDENTITY_LISTED = 20


def identity_roles(body, is_blocked):
    """commit・tag の生の中身で、会社のアドレスがある所（作者・committer・tagger・文）の一覧。照らせない中身は ValueError。"""
    head, _, message = body.partition(b"\n\n")
    lines = head.split(b"\n")
    encodings = [ln[len(b"encoding "):].strip().lower() for ln in lines if ln.startswith(b"encoding ")]
    if b"\0" in body or any(e not in IDENTITY_ENCODINGS for e in encodings):
        raise ValueError("照らせない文字コード")
    parts = {"作者": [], "committer": [], "tagger": [], "文": [message]}
    for ln in lines:
        parts[next((role for prefix, role in IDENTITY_FIELDS if ln.startswith(prefix)), "文")].append(ln)
    return [role for role, texts in parts.items()
            if any(is_blocked("<x@" + d.decode("ascii").strip(".-") + ">")
                   for text in texts for d in re.findall(rb"@([a-z0-9.-]+)", text.lower()))]


def _lf(text):
    return text.replace("\r\n", "\n") if isinstance(text, str) else text


_SH_COMMENT = re.compile(r"(?m)(?:^|(?<=[\s;&|()]))#.*$")     # sh でコメントが始まりうる位置の # から行末まで


def _calls_check(text):
    """hook の本文（コメントを除く）に、この検査の呼び出しがあるか。字を見るだけで、実行されるかは見分けない。"""
    code = _SH_COMMENT.sub("", text)
    return "git-pre-push-local-targets.sh" in code or (
        "local_targets.py" in code and re.search(r"githook\s+pre-push", code) is not None)


def hook_install_decision(hooks_path_set, existing_text, entry_text):
    existing_text = _lf(existing_text)
    if hooks_path_set:
        return "chained" if existing_text and _calls_check(existing_text) else "not-chained"
    if existing_text is None:
        return "install"
    if MARK in existing_text:
        return "keep" if existing_text == _lf(entry_text) else "install"
    return "conflict"


def to_native(p):
    g = re.match(r"^/([A-Za-z])(/.*)?$", p)
    if os.name == "nt" and g:
        return g.group(1).upper() + ":" + (g.group(2) or "/")
    return p


def norm_key(p):
    return os.path.normcase(os.path.realpath(to_native(strip_sep(p))))


# ---------- 入出力 ----------
def atomic_write(path, text, mode=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def run_git_bytes(root, args, check=True):
    try:
        p = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=str(root), capture_output=True)
    except (OSError, ValueError) as e:
        raise GitError(f"git を起動できない（{type(e).__name__}）")
    if check and p.returncode != 0:
        raise GitError(f"git {next((a for a in args if a[:1] != '-'), '')} が失敗（exit {p.returncode}）")
    return p.stdout, p.returncode


def run_git(root, args, check=True):
    out, rc = run_git_bytes(root, args, check)
    return out.decode("utf-8", errors="replace"), rc


def common_dir(root):
    """common dir の絶対パス。git の repo でない・git が失敗した時は None。"""
    try:
        out, rc = run_git(root, ["rev-parse", "--path-format=absolute", "--git-common-dir"], check=False)
    except GitError:
        return None
    return Path(out.strip()) if rc == 0 and out.strip() else None


def main_root(root):
    """設定を読む場所（main の作業ツリーの root）。git の repo でなければ root そのもの。"""
    cd = common_dir(root)
    return cd.parent if cd is not None else Path(root)


def load(root):
    """(cfg, error, raw)。ファイルが無ければ (None, None, None)。error は伏せ字にする前の文の list。"""
    path = Path(root) / REL
    if not path.exists():
        return None, None, None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None, [f"{REL} が読めない"], None
    try:
        raw = json.loads(text)
    except ValueError:
        return None, [f"{REL} の JSON が読めない"], None
    errs = validate(raw)
    return (None, errs, raw) if errs else (raw, None, raw)


def masked_errors(errs, raw):
    terms = raw_terms(raw) if raw is not None else []
    return [mask(e, terms) for e in errs]


def _runnable(path):
    """git がこの hook を動かせるか。POSIX の git は実行の権限の無い hook を無視する（Windows の git は権限を見ない）。"""
    return os.name == "nt" or os.access(str(path), os.X_OK)


def _read_hook(path):
    return path.read_bytes().decode("utf-8", errors="replace") if path.exists() else None


def _hook_places(mroot, default):
    """(main に core.hooksPath があるか, git が使う pre-push の置き場の一覧)。git に聞けない時は GitError。
    相対の core.hooksPath と作業ツリーごとの設定は、作業ツリーによって置き場が違うので、1 つずつ git に聞く。"""
    out, rc = run_git(mroot, ["config", "--get-regexp", r"^(core\.hookspath|extensions\.worktreeconfig)$"], check=False)
    if rc == 1:
        return False, [default]
    if rc != 0:
        raise GitError(f"git config が失敗（exit {rc}）")
    places = {}
    for ln in run_git(mroot, ["worktree", "list", "--porcelain"])[0].splitlines():
        if ln.startswith("worktree ") and os.path.isdir(ln[len("worktree "):]):
            place, _ = run_git(ln[len("worktree "):], ["rev-parse", "--path-format=absolute", "--git-path", "hooks/pre-push"])
            places.setdefault(norm_key(place.strip()), Path(place.strip()))
    return "core.hookspath" in out.lower(), list(places.values())


def hooks_state(mroot):
    """(状態, 理由, 書く先, 入口の本文)。状態は install / keep / conflict / chained / not-chained / no-entry。"""
    entry = Path(mroot) / ENTRY_REL
    entry_text = _lf(entry.read_bytes().decode("utf-8", errors="replace")) if entry.exists() else None
    default = common_dir(mroot) / "hooks" / "pre-push"
    has_hooks_path, places = _hook_places(mroot, default)
    if not has_hooks_path:                     # main が使うのは .git/hooks。ここだけが ensure の書く先
        if entry_text is None:
            return "no-entry", f"入口 {ENTRY_REL} が見つからない", default, None
        st = hook_install_decision(False, _read_hook(default), entry_text)
        why = {"conflict": "別の pre-push がある（上書きしない）", "install": "pre-push が入っていないか古い"}.get(st, "")
        if st == "keep" and not _runnable(default):
            st, why = "install", "pre-push に実行の権限が無い"
        places = [p for p in places if norm_key(str(p)) != norm_key(str(default))]
        if st != "keep" or not places:
            return st, why, default, entry_text
    if not places or any(hook_install_decision(True, _read_hook(p), "") != "chained" for p in places):
        return "not-chained", "core.hooksPath の pre-push が local-targets を呼んでいない", default, entry_text
    if not all(_runnable(p) for p in places):
        return "not-chained", "core.hooksPath の pre-push に実行の権限が無い", default, entry_text
    return "chained", "", default, entry_text


def hook_status_core(root):
    """(code, 文)。"""
    cd = common_dir(root)
    if cd is None:
        return BAD, "git の pre-push hook の状態を判定できない（git の repo でない、または git が失敗した）"
    try:
        st, why, _, _ = hooks_state(cd.parent)
    except (GitError, OSError) as e:
        return BAD, f"git の pre-push hook の状態を判定できない（{type(e).__name__}）"
    if st in ("keep", "chained"):
        return OK, "git の pre-push hook は有効"
    return ASK, f"git の pre-push hook が無効: {why}"


def install_hook(mroot):
    """(有効か, 文)。core.hooksPath が未設定の時だけ書く。"""
    st, why, target, entry_text = hooks_state(mroot)
    if st == "install":
        atomic_write(target, entry_text, mode=0o755)
        return True, "git の pre-push hook を入れた"
    if st in ("keep", "chained"):
        return True, ""
    return False, f"git の pre-push hook が無効: {why}。push の前の照合が働かない"


def is_repo(root):
    return common_dir(root) is not None


def ensure_core(root):
    """(code, summary, notes)。notes は伏せ字済み。"""
    root = main_root(root)
    notes = []
    gi = root / ".gitignore"
    text = ""
    if gi.exists():
        with open(gi, encoding="utf-8", newline="") as f:
            text = f.read()
    new, changed = ensure_gitignore_text(text)
    if changed:
        atomic_write(gi, new)
        notes.append(f".gitignore に {REL} を足した")
    path = root / REL
    created = False
    if not path.exists():
        atomic_write(path, json.dumps(TEMPLATE, ensure_ascii=False, indent=2) + "\n")
        created = True
        notes.append(f"{REL} の雛形を作った")
    cfg, errs, raw = load(root)
    if errs:
        return BAD, f"{REL} の形が不正", masked_errors(errs, raw)
    terms = build_terms(cfg)
    hook_ok = True
    if is_repo(root):
        _, rc = run_git(root, ["ls-files", "--error-unmatch", REL], check=False)
        if rc == 0:
            return BAD, f"{REL} が git に追跡されている（git rm --cached で外す）", notes
        _, rc = run_git(root, ["check-ignore", "-q", REL], check=False)
        if rc != 0:
            return BAD, f"{REL} が .gitignore で無視されていない", notes
        hook_ok, msg = install_hook(root)
        if msg:
            notes.append(msg)
    else:
        notes.append("git の repo でないため、gitignore・追跡・git の hook の確認を飛ばした")
    targets = cfg["targets"]
    missing = [i for i, t in enumerate(targets, 1) if not os.path.isdir(to_native(t["path"]))]
    for i in missing:
        notes.append(f"targets #{i}: path が見つからない")
    for i, t in enumerate(targets, 1):
        if not name_is_term(dirname_of(t["path"])):
            notes.append(f"targets #{i}: 名前が一般語に近いため完全パスでしか照合していない。"
                         f"名前でも止めたい時は private_terms に足す")
    notes = [mask(n, terms) for n in notes]
    summary = f"監査・テスト対象 {len(targets)} 件（{REL}）"
    if created or not targets or missing or not hook_ok:
        return ASK, summary, notes
    return OK, summary, notes


# ---------- 照合 ----------
def _split_names(out):
    return [n for n in re.split(r"[\0\n]", out) if n]


DIFF_LABEL = "差分の追加行"


def _range_sources(root, rng):
    """[(label, list[str] か list[bytes])]。差分の追加行はバイト列のまま（文字コードごとに照合するため）。"""
    msgs, _ = run_git(root, ["log", "--format=%B", *rng])
    diff, _ = run_git_bytes(root, ["log", "-m", "-p", "--text", "--no-textconv", "--format=", "--no-color",
                                   "--no-ext-diff", *rng])
    names, _ = run_git(root, ["log", "-m", "--name-only", "--format=", "-z", *rng])
    return [("commit メッセージ", msgs.splitlines()), (DIFF_LABEL, added_lines_bytes(diff)),
            ("file 名", _split_names(names))]


def _collect(terms, sources):
    hits = []
    for label, lines in sources:
        if label == DIFF_LABEL:
            hits += [f"{label}に {term}" for term in find_hits_bytes(lines, terms)]   # 行番号は出さない
            continue
        for lineno, term in find_hits(lines, terms):
            hits.append(f"{label}:{lineno} に {term}")
    return [mask(h, terms) for h in hits]


def _remote_names(root):
    out, _ = run_git(root, ["remote"])
    return [r for r in out.split() if r]


def _range_blobs(root, rng):
    """範囲の commit で追加・変更された blob の (sha, path)。削除と submodule（mode 160000）は飛ばす。"""
    out, _ = run_git_bytes(root, ["log", "-m", "--raw", "--no-abbrev", "--no-renames", "-z", "--format=", *rng])
    tokens = [t.lstrip(b"\n") for t in out.split(b"\0")]
    blobs, i = [], 0
    while i < len(tokens):
        meta = tokens[i]
        if meta.startswith(b":") and i + 1 < len(tokens):
            fields = meta[1:].split()
            path = tokens[i + 1].decode("utf-8", errors="replace")
            i += 2
            if len(fields) >= 4:
                new_mode, new_sha = fields[1].decode(), fields[3].decode()
                if new_sha != ZERO and new_mode != "160000":
                    blobs.append((new_sha, path))
            continue
        i += 1
    return blobs


def githook_core(cwd, remote, stdin_text, limits=(MAX_EXPAND_BYTES, MAX_ENTRIES)):
    """(code, msgs)。limits は (展開の合計バイト数, entry の合計数) の push 全体の上限。"""
    if os.environ.get("LOCAL_TARGETS_TEST_RAISE") == "1":
        raise RuntimeError("試験の継ぎ目で起こした例外")
    mroot = main_root(cwd)
    cfg, errs, raw = load(mroot)
    if errs:
        return BAD, [f"{REL} の形が不正"] + masked_errors(errs, raw)
    if cfg is None:
        return OK, []
    terms = build_terms(cfg)
    try:
        lines = parse_prepush(stdin_text)
    except ValueError as e:
        return BAD, [str(e)]
    names = _remote_names(cwd)
    sources = []
    blob_hits = []
    state = list(limits)
    seen_blobs = set()
    for lref, lsha, rref, rsha in lines:
        has = False
        if rsha != ZERO:
            _, rc = run_git(cwd, ["cat-file", "-e", rsha], check=False)
            has = rc == 0
        rng = push_range(lsha, rsha, remote, names, has)
        if rng is None:
            continue
        sources += _range_sources(cwd, rng)
        sources.append(("送る ref の名前", [lref, rref]))
        try:
            blob_hits += _scan_blobs(cwd, rng, terms, state, seen_blobs)   # 補助の gate と同じ芯
        except CannotEvaluate as e:
            return BAD, [mask(str(e), terms)]
        kind, _ = run_git(cwd, ["cat-file", "-t", lsha], check=False)
        if kind.strip() == "tag":
            body, _ = run_git(cwd, ["cat-file", "-p", lsha])
            sources.append(("tag の本文", body.splitlines()))
    hits = _collect(terms, sources) + [mask(h, terms) for h in blob_hits]
    return (HIT, hits) if hits else (OK, [])


def _cat_blobs(root, items):
    """[(sha, path)] の blob の中身を、git cat-file --batch の 1 つの process で 1 件ずつ読んで (sha, path, data) を返す。
    1 件書いて 1 件読むので、pipe が詰まらない。読めない blob は CannotEvaluate。"""
    if not items:
        return
    try:
        p = subprocess.Popen(["git", "-c", "core.quotepath=false", "cat-file", "--batch"], cwd=str(root),
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except (OSError, ValueError) as e:
        raise GitError(f"git を起動できない（{type(e).__name__}）")
    try:
        for sha, path in items:
            p.stdin.write(sha.encode("ascii") + b"\n")
            p.stdin.flush()
            header = p.stdout.readline().split()
            if len(header) != 3 or header[1] != b"blob":
                raise CannotEvaluate(f"blob を読めない（{path}）")
            size = int(header[2])
            data = p.stdout.read(size)
            p.stdout.read(1)                                   # 中身の後の改行
            if len(data) != size:
                raise CannotEvaluate(f"blob を読めない（{path}）")
            yield sha, path, data
    finally:
        try:
            p.stdin.close()
        except OSError:
            pass
        p.stdout.close()
        p.wait()


def _scan_blobs(root, rng, terms, state, seen):
    """範囲の blob を scan_blob で照合する。state は [残りのバイト数, 残りの entry 数]。CannotEvaluate はそのまま送る。"""
    found = []
    todo = []
    for sha, path in _range_blobs(root, rng):
        if sha in seen:
            continue
        seen.add(sha)
        todo.append((sha, path))
    for sha, path, data in _cat_blobs(root, todo):
        if blob_kind(data) is None:
            continue
        hits, used, count = scan_blob(data, path, terms, state[0], state[1])
        state[0] -= used
        state[1] -= count
        found += hits
    return found


def _cat_objects(root, shas):
    """object の (sha, 種類, 生の中身) の一覧。replace の ref は使わない。読めない物が 1 つでもあれば GitError。"""
    try:
        p = subprocess.run(["git", "--no-replace-objects", "cat-file", "--batch"], cwd=str(root),
                           input="".join(s + "\n" for s in shas).encode("ascii"), capture_output=True)
    except (OSError, ValueError) as e:
        raise GitError(f"git を起動できない（{type(e).__name__}）")
    out, pos, found = p.stdout, 0, []
    for sha in shas:
        end = out.find(b"\n", pos)
        header = out[pos:end].split() if end >= 0 else []
        if len(header) != 3 or not header[2].isdigit():
            raise GitError("git の object を読めない")
        start, size = end + 1, int(header[2])
        if out[start + size:start + size + 1] != b"\n":
            raise GitError("git の object を読めない")
        found.append((sha, header[1].decode("ascii"), out[start:start + size]))
        pos = start + size + 1
    if p.returncode != 0:
        raise GitError(f"git cat-file が失敗（exit {p.returncode}）")
    return found


def _identity_objects(cwd, url, lines):
    """push で新しく送る commit と tag の (sha, 種類, 生の中身)。"""
    # 取得元が送り先と同じ remote の追跡 ref だけを、送る先に既にある物とみなす
    known = [f"--remotes={n}" for n in _remote_names(cwd) if run_git(cwd, ["remote", "get-url", n])[0].strip() == url]
    commits, tags = {}, {}
    for _lref, lsha, _rref, rsha in lines:
        if lsha == ZERO:
            continue
        exclude = list(known)
        if rsha != ZERO and run_git(cwd, ["cat-file", "-e", rsha], check=False)[1] == 0:
            exclude.append(rsha)
        out, _ = run_git(cwd, ["--no-replace-objects", "rev-list", *identity_range(lsha, exclude)])
        commits.update(dict.fromkeys(out.split()))
        sha = lsha
        while sha:                                             # 入れ子の tag を 1 段ずつたどる
            _, kind, body = _cat_objects(cwd, [sha])[0]
            if kind != "tag":
                break
            tags[sha] = body
            target = re.match(rb"object ([0-9a-f]+)\ntype tag\n", body)
            sha = target.group(1).decode("ascii") if target else None
    return _cat_objects(cwd, list(commits)) + [(sha, "tag", body) for sha, body in tags.items()]


def identity_core(cwd, url, stdin_text):
    """(code, 文)。送る commit・tag に会社のアドレスがあれば HIT、評価できなければ BAD。アドレスもドメインも文に出さない。"""
    common = common_dir(cwd)
    if common is None:
        return BAD, ["main の作業ツリーを決められない"]
    if not os.path.lexists(common.parent / IDENTITY_REL):
        return OK, [f"{IDENTITY_REL} が無いので、commit のアドレスを確かめていない（止めていません）"]
    try:
        sys.dont_write_bytecode = True
        import commit_identity                                 # 設定がある時だけ要る（この file だけを写した所の push を止めない）
        domains = commit_identity.read_config(str(common.parent))
    except ImportError:
        return BAD, ["commit_identity.py を読めない"]
    except ValueError:
        return BAD, [f"{IDENTITY_REL} の形が不正"]
    if domains is None:
        return BAD, [f"{IDENTITY_REL} を読めない"]
    hits = []
    try:
        for sha, kind, body in _identity_objects(cwd, url, parse_prepush(stdin_text)):
            try:
                roles = identity_roles(body, lambda ident: commit_identity.is_blocked(ident, domains))
            except ValueError as e:
                return BAD, [f"{kind} {sha[:12]} は{e}（自分の commit なら UTF-8 で打ち直す。他人の commit なら利用者に聞く）"]
            if roles:
                hits.append(f"{kind} {sha[:12]}（{'・'.join(roles)}）")
    except (GitError, ValueError) as e:
        return BAD, [str(e)]
    if len(hits) > IDENTITY_LISTED:
        hits[IDENTITY_LISTED:] = [f"ほか {len(hits) - IDENTITY_LISTED} 件"]
    return (HIT, hits) if hits else (OK, [])


def scan_unpushed_core(root, command="", limits=(MAX_EXPAND_BYTES, MAX_ENTRIES)):
    """補助の gate の照合。git の hook と同じ芯（_range_sources・_scan_blobs）で、送られうるものを多く見る側で照合する。
    中身: refs/remotes/ を除く全部の local の ref の、remote ごとの未 push の範囲（(a)〜(c)・(f)）。
    名前: tag と branch 以外の ref は常に、branch は remote を追う ref が無いもの。注釈付き tag の本文は常に。
    command はコマンド文字列（打った送り先の ref の名前を含む）。"""
    mroot = main_root(root)
    cfg, errs, raw = load(mroot)
    if errs:
        return BAD, [f"{REL} の形が不正"] + masked_errors(errs, raw)
    if cfg is None:
        return OK, []
    if not is_repo(mroot):
        return BAD, ["git の repo でない"]
    terms = build_terms(cfg)
    remotes = _remote_names(mroot)
    out, _ = run_git(mroot, ["for-each-ref", "--format=%(refname)%00%(objectname)%00%(objecttype)"])
    refs = []
    for line in out.splitlines():
        parts = line.split("\0")
        if len(parts) == 3 and not parts[0].startswith("refs/remotes/"):
            refs.append(tuple(parts))
    tracked = set()
    for line in run_git(mroot, ["for-each-ref", "--format=%(refname)", "refs/remotes/"])[0].splitlines():
        tracked.add(line.strip())
    names, bodies = [], []
    for name, sha, kind in refs:
        if name.startswith("refs/heads/"):
            branch = name[len("refs/heads/"):]
            if not remotes or any(f"refs/remotes/{r}/{branch}" not in tracked for r in remotes):
                names.append(name)
        else:
            names.append(name)
        if name.startswith("refs/tags/") and kind == "tag":
            body, _ = run_git(mroot, ["cat-file", "-p", sha])
            bodies += body.splitlines()
    sources = [("ref の名前", names), ("tag の本文", bodies), ("コマンド", command.splitlines())]
    state = list(limits)
    seen = set()
    blob_hits = []
    if refs:
        # sha を並べず、refs/remotes/ を除く全部の local の ref を指す（ref の数が多くてもコマンド行が伸びない）
        every = ["--exclude=refs/remotes/*", "--all"]
        ranges = [[*every, "--not", f"--remotes={r}"] for r in remotes] or [every]
        try:
            for rng in ranges:
                sources += _range_sources(mroot, rng)
                blob_hits += _scan_blobs(mroot, rng, terms, state, seen)
        except CannotEvaluate as e:
            return BAD, [mask(str(e), terms)]
    hits = _dedupe(_collect(terms, sources) + [mask(h, terms) for h in blob_hits])
    return (HIT, hits) if hits else (OK, [])


# ---------- hook ----------
def deny_json(reason):
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                              "permissionDecisionReason": reason}}, ensure_ascii=False)


def _mentions_push(low):
    """push しうるコマンドか（小文字にした文字列）。送る道具の中の push は文字列に出ないので、名前で拾う（CR-173）。"""
    return "push_own_commits" in low or ("git" in low and ("push" in low or "send-pack" in low))


# 補助の gate が止めた時の文の終わり。pre-git-local-targets-gate.sh の deny にも同じ文がある
NOT_A_PUSH = "。push するつもりが無く、文に語があるだけの時は、文の書き込みに Write のツールを使う"


def hook_pre_git(root, raw):
    try:
        ev = json.loads(raw) if raw.strip() else {}
    except ValueError:
        low = raw.casefold()
        if _mentions_push(low) and (main_root(root) / REL).exists():
            print(deny_json("ローカル専用の対象名の検査を評価できない（hook の入力が読めない）。"
                            f"{REL} を直すか、人が hook の登録を外す" + NOT_A_PUSH))
        return OK
    if not isinstance(ev, dict) or ev.get("tool_name") != "Bash":
        return OK
    ti = ev.get("tool_input")
    cmd = ti.get("command") if isinstance(ti, dict) else None
    if not isinstance(cmd, str):
        return OK
    low = cmd.casefold()
    if not _mentions_push(low):
        return OK
    mroot = main_root(root)
    if not (mroot / REL).exists():
        return OK
    bypass = any(w in low for w in BYPASS_WORDS)
    if not bypass:
        st, _ = hook_status_core(mroot)
        if st == OK:
            return OK          # git の hook が照合する（二重に照合しない）
    try:
        code, msgs = scan_unpushed_core(mroot, command=cmd)
    except GitError as e:
        code, msgs = BAD, [str(e)]
    if code == HIT:
        print(deny_json("ローカル専用の対象名が含まれる（push）: " + " / ".join(msgs[:5])
                        + f"。{REL} にある名前を公開側に push しない（KH-0013）。commit を直してから push する" + NOT_A_PUSH))
    elif code != OK:
        print(deny_json("ローカル専用の対象名の検査を評価できない（" + " / ".join(msgs[:3])
                        + f"）。{REL} を直すか、人が hook の登録を外す" + NOT_A_PUSH))
    return OK


def hook_session_start(root):
    try:
        code, summary, notes = ensure_core(root)
    except Exception as e:  # session の開始は止めない
        print(PFX + f"local-targets の確認を評価できない（{type(e).__name__}）")
        return OK
    if code == BAD:
        print(PFX + f"{summary}: " + " / ".join(notes))
        return OK
    if code == ASK:
        print(PFX + f"ローカルの監査・テスト対象か git の pre-push hook に、確かめることがある（{summary}）。"
              f"対象が未設定・一部が見つからない時は、推測で決めず、利用者に対象ディレクトリの絶対パスと、"
              f"push に入れてはいけない語を聞いて {REL} に書くこと。")
    else:
        print(PFX + summary)
    for n in notes:
        print(PFX + n)
    return OK


# ---------- CLI ----------
def default_root():
    return os.environ.get("CLAUDE_PROJECT_DIR") or str(Path(__file__).resolve().parents[2])


def _utf8_stdio():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def print_identity(url, stdin_text):
    """アドレスの照合の結果を stderr に書き、止めるなら 1、通すなら 0 を返す。"""
    try:
        code, msgs = identity_core(Path.cwd(), url, stdin_text)
    except Exception as e:  # 想定外でも止める（fail-closed）
        code, msgs = BAD, [f"想定外のエラー（{type(e).__name__}）"]
    if code == OK:
        for m in msgs:
            print(PFX + m, file=sys.stderr)
        return 0
    if code == HIT:
        for m in msgs:
            print(PFX + "検出: 会社のアドレス: " + m, file=sys.stderr)
        print(PFX + "会社のアドレスが含まれるため push を止めた（KH-0025）。未公開の自分の commit は、作者・committer なら"
              " .claude/knowhow.json の KH-0025 の手順で付け直し、文なら同じ手順でアドレスを除いて打ち直す。tag は個人用の"
              "設定で作り直す。merge や他人の commit は直さず利用者に聞く。送る先に既にある commit だけなら、登録した remote へ"
              " git fetch <名前> をし、その名前で push し直す。--no-verify で飛ばさない", file=sys.stderr)
        return 1
    print(PFX + "commit のアドレスを評価できないため push を止めた: " + " / ".join(msgs), file=sys.stderr)
    return 1


def main(argv=None):
    _utf8_stdio()
    ap = argparse.ArgumentParser(description="端末ローカルの監査・テスト対象（gitignore した local-targets.json）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("ensure", "list", "hook-status", "scan-unpushed"):
        sp = sub.add_parser(name)
        sp.add_argument("--root", default=None)
        if name == "list":
            sp.add_argument("--role", choices=sorted(ROLES))
    gp = sub.add_parser("githook")
    gp.add_argument("event", choices=["pre-push"])
    gp.add_argument("remote", nargs="?", default="")
    gp.add_argument("url", nargs="?", default="")
    hp = sub.add_parser("hook")
    hp.add_argument("event", choices=["session-start", "pre-git"])
    hp.add_argument("--root", default=None)
    a = ap.parse_args(argv)

    if a.cmd == "githook":
        text = sys.stdin.read()
        try:
            code, msgs = githook_core(Path.cwd(), a.remote, text)
        except Exception as e:  # 想定外でも止める（fail-closed）
            code, msgs = BAD, [f"想定外のエラー（{type(e).__name__}）"]
        stopped = print_identity(a.url, text)   # 名前の照合の結果によらず、両方の結果を 1 回で見せる
        if code == HIT:
            for m in msgs:
                print(PFX + "検出: " + m, file=sys.stderr)
            print(PFX + f"ローカル専用の対象名が含まれるため push を止めた。{REL} にある名前を公開側に push しない"
                  "（KH-0013）。commit を直してから push する", file=sys.stderr)
            return 1
        if code != OK:
            print(PFX + "評価できないため push を止めた: " + " / ".join(msgs), file=sys.stderr)
            return 1
        return stopped

    root = Path(a.root or default_root())
    if a.cmd == "hook":
        if a.event == "session-start":
            return hook_session_start(root)
        return hook_pre_git(root, sys.stdin.read())

    if a.cmd == "hook-status":
        code, msg = hook_status_core(root)
        print(PFX + msg, file=sys.stdout if code == OK else sys.stderr)
        return code

    if a.cmd == "ensure":
        code, summary, notes = ensure_core(root)
        print(PFX + summary)
        for n in notes:
            print(PFX + n, file=sys.stderr)
        if code == ASK:
            print(PFX + f"対象が未設定・一部が見つからない、または git の hook が無効。利用者に聞いて {REL} を直す",
                  file=sys.stderr)
        return code

    if a.cmd == "list":
        mroot = main_root(root)
        cfg, errs, raw = load(mroot)
        if errs:
            for e in masked_errors(errs, raw):
                print(PFX + e, file=sys.stderr)
            return BAD
        if cfg is None:
            print(PFX + f"{REL} が無い。利用者に対象を聞く（ensure で雛形を作れる）", file=sys.stderr)
            return ASK
        seen, out = set(), []
        for t in cfg["targets"]:
            if a.role and a.role not in t["roles"]:
                continue
            if not os.path.isdir(to_native(t["path"])):
                continue
            k = norm_key(t["path"])
            if k in seen:
                continue
            seen.add(k)
            out.append(t["path"])
        if not out:
            print(PFX + "該当する対象が無い。利用者に聞く", file=sys.stderr)
            return ASK
        print(json.dumps(out, ensure_ascii=False))
        return OK

    # scan-unpushed
    try:
        code, msgs = scan_unpushed_core(root)
    except GitError as e:
        code, msgs = BAD, [str(e)]
    for m in msgs:
        print(PFX + ("検出: " if code == HIT else "") + m, file=sys.stderr)
    return code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as e:  # 中身は出さない（語を含みうる）
        print(PFX + f"想定外のエラー（{type(e).__name__}）", file=sys.stderr)
        sys.exit(BAD)
