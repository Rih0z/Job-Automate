#!/usr/bin/env python3
"""進捗報告データ（既定は progress-report/v1。criteria の data_schema で変わる）を検証し、criteria の形式で整形して出力する。

使い方: python render_report.py <report.json> [--spec <report-format.json>] [-o <out.txt>]
終了コード: 0=出力した / 1=データか整形した行が形式に合わない（理由は stderr、stdout は空） / 2=読み込み・書き込み・引数・criteria の欄の誤り / 3=想定外の例外
"""
import argparse
import json
import os
import re
import string
import sys
import unicodedata
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SPEC = os.path.join(os.path.dirname(HERE), "criteria", "report-format.json")
ISO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
MAX_BYTES = 5 * 1024 * 1024  # 読む file の大きさの上限
LEADING_MARKS = ("・", "■", "-", "*", "•")


def _parse_date(s):
    if not isinstance(s, str) or not ISO.fullmatch(s):
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


# 通す字の閉じた表（日本語・英語〈Latin-1〉・韓国語の音節）。U+0020・U+3000 と、次の範囲の中で区分の頭が L・N・P・S の字だけを通し、
# 他は全部止める（未割り当て・結合文字・制御文字・書式の文字・表の外の文字体系を含む。Unicode の版で増えた字も止まる側に倒れる）。
_ALLOW_RANGES = ((0x0021, 0x007E), (0x00A1, 0x00AC), (0x00AE, 0x00FF), (0x2010, 0x2027), (0x2030, 0x205E),
                 (0x20A0, 0x20CF), (0x2100, 0x214F), (0x2150, 0x218F), (0x2190, 0x23FF), (0x2460, 0x24FF),
                 (0x2500, 0x27BF), (0x2B00, 0x2BFF), (0x3001, 0x303E), (0x3041, 0x3096), (0x309B, 0x30FF),
                 (0x3200, 0x33FF), (0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xAC00, 0xD7A3), (0xF900, 0xFAFF),
                 (0xFF01, 0xFF5E), (0xFF61, 0xFF9F), (0xFFE0, 0xFFE6), (0x1F300, 0x1FAFF), (0x20000, 0x2FA1F))


def _allowed(c):
    """通す字の表に入る字か。"""
    if c in (" ", "\u3000"):
        return True
    o = ord(c)
    return any(lo <= o <= hi for lo, hi in _ALLOW_RANGES) and unicodedata.category(c)[0] in "LNPS"


def _first_bad_char(v):
    """通す字の表の外の最初の字（無ければ None）。"""
    return next((c for c in v if not _allowed(c)), None)


def _walk(v, path=""):
    """JSON の値を順に見て、(経路, 文字列, 鍵か) を返す。表の外の字を含む鍵は名前を出さず、その鍵を持つ object の経路に「（鍵）」を付ける。"""
    if isinstance(v, str):
        yield path, v, False
    elif isinstance(v, list):
        for n, x in enumerate(v):
            yield from _walk(x, "%s[%d]" % (path, n))
    elif isinstance(v, dict):
        for k, x in v.items():
            if _first_bad_char(k) is not None:
                sub = (path or "criteria") + "（鍵）"
            else:
                sub = "%s.%s" % (path, k) if path else k
            yield sub, k, True
            yield from _walk(x, sub)


def _bad_in_json(v):
    """JSON の値の文字列と鍵のうち、通す字の表の外の最初の字を (経路, 字) で返す（無ければ None）。"""
    for path, text, _ in _walk(v):
        c = _first_bad_char(text)
        if c is not None:
            return path, c
    return None


def _safe(text):
    """端末に出す文の、通す字の表の外の字を U+XXXX の表記に置き換える（制御の列や bidi の字を出さない）。"""
    return "".join(c if _allowed(c) else "U+%04X" % ord(c) for c in text)


# 規則 A: 記法でリンクや HTML を作る閉じた 5 つの形（CommonMark 0.31.2 の 6.3・4.7・6.5・6.6・4.6・2.5・2.4）。この順に照らす。
_FORMS_A = (re.compile(r"\]\("), re.compile(r"\]:"), re.compile(r"<[A-Za-z/!?]"),
            re.compile(r"&#|&[A-Za-z][A-Za-z0-9]*;"), re.compile(r"\\"))
# 規則 B: http・https・mailto の URL を 1 字の x に置き換えてから、残りの scheme の形を全部止める。
# 置き換えは始まり（直前が scheme の字でない）も終わり（RFC 3986 の ASCII の URL の字から引用符・括弧を除いた集合で切る）も狭く、候補は広くとる（どちらも止める側に倒す）。
_URL_OK = re.compile(r"(?<![A-Za-z0-9+.\-])(?:https?://|mailto:)[A-Za-z0-9\-._~:/?#@!$&*+,;=%]*", re.I)
_SCHEME = re.compile(r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9+.\-]*):(?![ 0-9]|$)")


def _bad_form(v):
    """規則 A・B に当たる最初の理由を返す（当たらなければ None）。1 つの文字列の誤りは 1 件。"""
    for rx in _FORMS_A:
        m = rx.search(v)
        if m:
            return "記法でリンクを作る形 %s を含む" % m.group(0)
    rest = _URL_OK.sub("x", v)
    m = _SCHEME.search(rest)
    if not m:
        return None
    name = m.group(1)
    if name.lower() in ("http", "https") and not rest.startswith("//", m.end()):
        return "URL %s: の後に `//` を付けて書く" % name
    if name.lower() in ("http", "https", "mailto"):
        return "URL %s: の前に空白を置く（直前の字で URL と読めない）" % name
    return "使えない URL の scheme %s: を含む" % name


def _bad_form_in_json(v):
    """JSON の値の文字列のうち、規則 A・B に当たる最初の経路を返す（無ければ None）。鍵は出力に出ないので見ない。"""
    for path, text, is_key in _walk(v):
        if not is_key and _bad_form(text):
            return path
    return None


def check_output(text):
    """整形した出力の各行に規則 A・B を当てる（型でつないだ行に初めてできる形を見る）。行の番号は題の行を 1 とする。"""
    errs = []
    for n, line in enumerate(text.split("\n"), 1):
        why = _bad_form(line)
        if why:
            errs.append("出力の %d 行目: %s" % (n, why))
    return errs


def _bad_text(v):
    """1 行の文字列として使えない理由を返す。使えるなら None。"""
    if not isinstance(v, str) or not v.strip():
        return "空、または文字列でない"
    if "\n" in v or "\r" in v:
        return "改行を含む"
    c = _first_bad_char(v)
    if c is not None:
        return "使えない字 U+%04X を含む（通す字の表の外）" % ord(c)
    why = _bad_form(v)
    if why:
        return why
    if v.lstrip().startswith(LEADING_MARKS):
        return "先頭に記号がある（記号は整形で付く）"
    return None


INITIATIVE_KEYS = ("stages", "progress_phrases", "note_wrap", "initiative_line")
REQUEST_KEYS = ("group_prefix", "note_prefix", "empty_text", "detail_prefix")


SPEC_ERR_REASON = {
    "kind": "章の kind は bullets・initiatives・requests のどれか",
    "groups": "requests の章の groups は ongoing と done の 2 つの鍵に文字列の値を持つ object",
    "parts": "requests の章の parts は文字列の {id, heading} の 1 件以上の配列で、id は title・notes・details 以外",
    "object": "criteria は JSON の object にする",
    "max_line_chars": "正の整数にする",
}


def _part_ok(p):
    """parts の 1 件が {id, heading} で、id が依頼の要素の固定の鍵とぶつからないか。"""
    return isinstance(p, dict) and isinstance(p.get("id"), str) and isinstance(p.get("heading"), str) and p["id"] not in ("title", "notes", "details")


STRING_KEYS = ("title_template", "heading_prefix", "bullet_prefix", "initiative_line", "group_prefix", "note_prefix",
               "empty_text", "detail_prefix", "data_schema")
TITLE_MARKS = ("start", "end", "start_md", "end_md")
REQUEST_HEADING_MARKS = ("total", "done", "ongoing")


def _strings(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _bad_mark(v, names):
    """置き場所の印のうち、許す名前だけの形（変換・書式指定・属性・添字なし）でない最初の物の理由を返す（無ければ None）。"""
    try:
        for _, name, fmt, conv in string.Formatter().parse(v):
            if name is not None and (name not in names or fmt or conv):
                mark = "{%s%s%s}" % (name, "!" + conv if conv else "", ":" + fmt if fmt else "")
                return "使えない置き場所の印 %s。使えるのは %s" % (mark, "・".join("{%s}" % n for n in names))
    except ValueError:
        return "置き場所の印の括弧が対になっていない"
    return None


def _type_errors(spec):
    """書いてある欄の型と置き場所の印の誤りを `欄（理由）` の一覧で返す。空なら、validate を通ったデータの render は例外を出さない。"""
    errs = []

    def text(where, v, marks=None):
        why = "文字列にする" if not isinstance(v, str) else _bad_mark(v, marks) if marks else None
        if why:
            errs.append("%s（%s）" % (where, why))

    marks = {"title_template": TITLE_MARKS, "initiative_line": ("name", "phrase", "note")}
    for key in STRING_KEYS:
        if key in spec:
            text(key, spec[key], marks.get(key))
    if "sections" in spec:
        sections = spec["sections"]
        if not (isinstance(sections, list) and sections and all(isinstance(s, dict) for s in sections)):
            errs.append("sections（object の 1 件以上の配列にする）")
        else:
            seen = set()
            for n, s in enumerate(sections):
                sid = s.get("id")
                text("sections[%d].id" % n, sid)
                if isinstance(sid, str):
                    if sid in seen:
                        errs.append("sections[%d].id（前の章と同じ）" % n)
                    seen.add(sid)
                text("sections[%d].heading" % n, s.get("heading"),
                     REQUEST_HEADING_MARKS if s.get("kind") == "requests" else ("stages",))
    if "stages" in spec and not _strings(spec["stages"]):
        errs.append("stages（文字列の配列にする）")
    if "progress_phrases" in spec:
        phrases = spec["progress_phrases"]
        if not (isinstance(phrases, dict) and _strings(list(phrases.values()))):
            errs.append("progress_phrases（値が文字列の object にする）")
        else:
            for k, v in phrases.items():
                text("progress_phrases.%s" % k, v, ("stage",))
    if "note_wrap" in spec and not (_strings(spec["note_wrap"]) and len(spec["note_wrap"]) == 2):
        errs.append("note_wrap（文字列 2 つの配列にする）")
    return errs


def check_spec(spec):
    """criteria の欄の要否・型・置き場所の印を見て、誤りの一覧を返す（空なら合格）。"""
    errs = []
    for key in ("title_template", "heading_prefix", "bullet_prefix", "sections"):
        if key not in spec:
            errs.append(key)
    sections = spec.get("sections") if isinstance(spec.get("sections"), list) else []
    raw = [s.get("kind") for s in sections if isinstance(s, dict)]
    kinds = {k for k in raw if isinstance(k, str)}
    if any(not isinstance(k, str) for k in raw) or kinds - {"bullets", "initiatives", "requests"}:
        errs.append("kind")
    if "initiatives" in kinds:
        errs += [k for k in INITIATIVE_KEYS if k not in spec]
    if "requests" in kinds:
        errs += [k for k in REQUEST_KEYS if k not in spec]
        for s in sections:
            if not isinstance(s, dict) or s.get("kind") != "requests":
                continue
            g = s.get("groups")
            if not (isinstance(g, dict) and isinstance(g.get("ongoing"), str) and isinstance(g.get("done"), str)):
                errs.append("groups")
            parts = s.get("parts")
            if not (isinstance(parts, list) and parts and all(_part_ok(p) for p in parts)):
                errs.append("parts")
    hit = _bad_in_json(spec)
    if hit:
        errs.append("文字（%s の U+%04X）" % (hit[0], ord(hit[1])))
    form = _bad_form_in_json(spec)
    if form is not None:
        errs.append("記法（%s）" % (form or "criteria"))
    m = spec.get("max_line_chars")
    if m is not None and not (isinstance(m, int) and not isinstance(m, bool) and m > 0):
        errs.append("max_line_chars")
    return errs + _type_errors(spec)


def _too_long(spec, line):
    limit = spec.get("max_line_chars")
    return limit is not None and len(line) > limit


def _line(errs, spec, where, v, prefix):
    """1 行の文字列を調べ、整形した 1 行の字数も上限と比べる。"""
    why = _bad_text(v)
    if why:
        errs.append("%s: %s" % (where, why))
    elif _too_long(spec, prefix + v.strip()):
        errs.append("%s: 1 行が %d 文字を超える（補足の行に分ける）" % (where, spec["max_line_chars"]))


def _check_item(errs, spec, where, it):
    """箇条の 1 項目（文字列か、detail_prefix がある時は {text, details}）を調べる。"""
    if isinstance(it, dict):
        if "detail_prefix" not in spec:
            errs.append("%s: 文字列にする（criteria に detail_prefix が無い）" % where)
            return
        extra = set(it) - {"text", "details"}
        if extra:
            errs.append("%s: 未定義のキー %s" % (where, ", ".join(sorted(extra))))
        _line(errs, spec, where + ".text", it.get("text"), spec["bullet_prefix"])
        details = it.get("details", [])
        if not isinstance(details, list):
            errs.append("%s.details: 文字列の配列にする" % where)
            return
        for j, d in enumerate(details):
            _line(errs, spec, "%s.details[%d]" % (where, j), d, spec["detail_prefix"])
    else:
        _line(errs, spec, where, it, spec["bullet_prefix"])


def _check_items(errs, spec, where, items):
    if not isinstance(items, list) or not items:
        errs.append("%s: 1 件以上の配列にする（無い時は「なし」と書く）" % where)
        return
    for i, it in enumerate(items):
        _check_item(errs, spec, "%s[%d]" % (where, i), it)


def _check_strings(errs, spec, where, v, prefix):
    if not isinstance(v, list):
        errs.append("%s: 文字列の配列にする" % where)
        return
    for j, s in enumerate(v):
        _line(errs, spec, "%s[%d]" % (where, j), s, prefix)


def _check_requests(errs, spec, sec, sid, data):
    if not isinstance(data, dict):
        errs.append("%s: オブジェクトにする（ongoing と done）" % sid)
        return
    extra = set(data) - {"ongoing", "done"}
    if extra:
        errs.append("%s: 未定義の組 %s" % (sid, ", ".join(sorted(extra))))
    part_ids = [p["id"] for p in sec["parts"]]
    for group in ("ongoing", "done"):
        where = "%s.%s" % (sid, group)
        items = data.get(group)
        if not isinstance(items, list):
            errs.append("%s: 配列にする（無い時は空の配列）" % where)
            continue
        allowed = {"title"} | ({"notes"} | set(part_ids) if group == "ongoing" else {"details"})
        for i, it in enumerate(items):
            w = "%s[%d]" % (where, i)
            if not isinstance(it, dict):
                errs.append("%s: オブジェクトにする" % w)
                continue
            extra = set(it) - allowed
            if extra:
                errs.append("%s: 未定義のキー %s" % (w, ", ".join(sorted(extra))))
            _line(errs, spec, w + ".title", it.get("title"), "99. ")
            if group == "ongoing":
                for pid in part_ids:
                    _check_items(errs, spec, "%s.%s" % (w, pid), it.get(pid))
                if "notes" in it:
                    _check_strings(errs, spec, w + ".notes", it["notes"], spec["note_prefix"])
            elif "details" in it:
                _check_strings(errs, spec, w + ".details", it["details"], spec["detail_prefix"])


def _initiative_line(spec, it):
    left, right = spec["note_wrap"]
    phrase = spec["progress_phrases"][it["progress"]].format(stage=it["stage"])
    note = (left + it["note"].strip() + right) if it.get("note") else ""
    return spec["bullet_prefix"] + spec["initiative_line"].format(name=it["name"].strip(), phrase=phrase, note=note)


NO_FACTS = (["なし"], ["記録なし（要記入）"])  # 事実が無い章の書き方。取り組みの章でも、この 1 件だけは文字列で受ける


def _check_initiatives(errs, spec, sid, items):
    if items in NO_FACTS:
        return
    if not isinstance(items, list) or not items:
        errs.append("%s: 1 件以上の配列にする（無い時は「なし」と書く）" % sid)
        return
    for i, it in enumerate(items):
        where = "%s[%d]" % (sid, i)
        if not isinstance(it, dict):
            errs.append("%s: オブジェクトにする" % where)
            continue
        n = len(errs)
        extra = set(it) - {"name", "stage", "progress", "note"}
        if extra:
            errs.append("%s: 未定義のキー %s" % (where, ", ".join(sorted(extra))))
        why = _bad_text(it.get("name"))
        if why:
            errs.append("%s.name: %s" % (where, why))
        if it.get("stage") not in spec["stages"]:
            errs.append("%s.stage は %s のいずれか" % (where, "・".join(spec["stages"])))
        if not isinstance(it.get("progress"), str) or it["progress"] not in spec["progress_phrases"]:
            errs.append("%s.progress は %s のいずれか" % (where, "・".join(spec["progress_phrases"])))
        if "note" in it and it["note"] is not None:
            why = _bad_text(it["note"])
            if why:
                errs.append("%s.note: %s" % (where, why))
        if len(errs) == n and _too_long(spec, _initiative_line(spec, it)):
            errs.append("%s: 1 行が %d 文字を超える（補足の行に分ける）" % (where, spec["max_line_chars"]))


def validate(report, spec):
    errs = []
    schema = spec.get("data_schema", "progress-report/v1")
    if not isinstance(report, dict) or report.get("schema") != schema:
        return ["schema は %s にする" % schema]
    period = report.get("period")
    start = _parse_date(period.get("start")) if isinstance(period, dict) else None
    end = _parse_date(period.get("end")) if isinstance(period, dict) else None
    if start is None or end is None:
        errs.append("period.start / period.end は YYYY-MM-DD の実在する日付にする")
    elif end < start:
        errs.append("period.end は period.start 以降にする")

    sections = report.get("sections")
    if not isinstance(sections, dict):
        return errs + ["sections がオブジェクトでない"]
    ids = [s["id"] for s in spec["sections"]]
    for sid in sections:
        if sid not in ids:
            errs.append("未定義の章: %s（定義: %s）" % (sid, ", ".join(ids)))
    for sec in spec["sections"]:
        sid = sec["id"]
        items = sections.get(sid)
        if items is None:
            if sec.get("required"):
                errs.append("必須の章がない: %s" % sid)
            continue
        if sec["kind"] == "requests":
            _check_requests(errs, spec, sec, sid, items)
        elif sec["kind"] == "initiatives":
            _check_initiatives(errs, spec, sid, items)
        else:
            _check_items(errs, spec, sid, items)
    return errs


def _render_items(out, spec, items):
    for it in items:
        if isinstance(it, dict):
            out.append(spec["bullet_prefix"] + it["text"].strip())
            out.extend(spec["detail_prefix"] + d.strip() for d in it.get("details", []))
        else:
            out.append(spec["bullet_prefix"] + it.strip())


def _render_requests(out, spec, sec, data):
    ongoing, done = data["ongoing"], data["done"]
    n = len(ongoing) + len(done)
    out.append(spec["heading_prefix"] + sec["heading"].format(total=n, done=len(done), ongoing=len(ongoing)))
    out.append("")
    empty = spec["bullet_prefix"] + spec["empty_text"]
    out.append(spec["group_prefix"] + sec["groups"]["ongoing"])
    if not ongoing:
        out.extend([empty, ""])
    num = 0
    for it in ongoing:
        num += 1
        out.extend(["%d. %s" % (num, it["title"].strip()), ""])
        for part in sec["parts"]:
            out.append(part["heading"])
            _render_items(out, spec, it[part["id"]])
            out.append("")
        if it.get("notes"):
            out.extend(spec["note_prefix"] + s.strip() for s in it["notes"])
            out.append("")
    out.append(spec["group_prefix"] + sec["groups"]["done"])
    if not done:
        out.append(empty)
    for it in done:
        num += 1
        out.append("%d. %s" % (num, it["title"].strip()))
        out.extend(spec["detail_prefix"] + d.strip() for d in it.get("details", []))


def _md(s):
    d = date.fromisoformat(s)
    return "%d/%d" % (d.month, d.day)


def render(report, spec):
    p = report["period"]
    out = [spec["title_template"].format(start=p["start"], end=p["end"], start_md=_md(p["start"]), end_md=_md(p["end"])), ""]
    stages = "→".join(spec["stages"]) if "stages" in spec else ""
    for sec in spec["sections"]:
        data = report["sections"].get(sec["id"])
        if data is None:
            continue
        if sec["kind"] == "requests":
            _render_requests(out, spec, sec, data)
        else:
            out.append(spec["heading_prefix"] + sec["heading"].format(stages=stages))
            if sec["kind"] == "initiatives":
                if data in NO_FACTS:
                    _render_items(out, spec, data)
                else:
                    out.extend(_initiative_line(spec, it) for it in data)
            else:
                _render_items(out, spec, data)
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def _read_json(path):
    """UTF-8 の JSON を読む。大きすぎる file と深すぎる入れ子は ValueError にする。"""
    with open(path, "rb") as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("%s: 5 MB を超える" % path)
    try:
        return json.loads(raw.decode("utf-8"))
    except RecursionError:
        raise ValueError("%s: 入れ子が深すぎる" % path)


def main(argv=None):
    """終了コードを返す。想定外の例外は型の名前だけを出して 3（1 のデータの誤りと区別する）。"""
    try:
        return _run(argv)
    except Exception as e:
        print("想定外の例外: %s" % type(e).__name__, file=sys.stderr)
        return 3


def _run(argv):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("report")
    ap.add_argument("--spec", default=DEFAULT_SPEC)
    ap.add_argument("-o", "--output")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    try:
        spec = _read_json(args.spec)
        report = _read_json(args.report)
    except (OSError, ValueError) as e:
        print(_safe("読み込めない: %s" % e), file=sys.stderr)
        return 2
    bad = check_spec(spec) if isinstance(spec, dict) else ["object"]
    if bad:
        for k in bad:
            if "（" in k:  # 名前が理由を含む誤り
                print(_safe("criteria の誤り: %s" % k), file=sys.stderr)
            else:
                print(_safe("criteria の誤り: %s（%s）" % (k, SPEC_ERR_REASON.get(k, "含む章の kind に要る欄が無い"))), file=sys.stderr)
        return 2
    errs = validate(report, spec)
    if errs:
        for e in errs:
            print(_safe("形式に合わない: " + e), file=sys.stderr)
        return 1
    text = render(report, spec)
    errs = check_output(text)
    if errs:
        for e in errs:
            print(_safe("形式に合わない: " + e), file=sys.stderr)
        return 1
    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        except OSError as e:
            print(_safe("書き込めない: %s" % e), file=sys.stderr)
            return 2
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
