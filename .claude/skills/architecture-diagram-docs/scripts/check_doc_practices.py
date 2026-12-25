#!/usr/bin/env python3
"""check_doc_practices.py — 文書整備の観点 JSON（schema doc-practices/v1）を検査し、出典を取り直す。

使い方:
  python check_doc_practices.py check <doc-practices.json> [--sources-dir D]
  python check_doc_practices.py fetch <doc-practices.json> --out D

check: 必須キー・値の種類・id の一意と書式・参照の解決・must_pass の根拠（verbatim の出典からの verbatim 引用）・
       引用の長さ（verbatim は 15 字以上、どれも 30 語以内）・repo-practice の決まり・全出典の license を見る。
       --sources-dir を付けると、D/<source id>.html の sha256 と、verbatim の引用が本文（タグ・script・style を除き、
       実体参照を展開し、空白を 1 つに詰めた文字列）に含まれることも見る。
fetch: JSON の各出典の url を取り直し、D に無い本文だけを D/<source id>.html に保存する（sha は check で照合する）。
       既にある本文は上書きせず、違う時は "WARN: <source id>: ..." で知らせる。取り直しの手順は SKILL.md の「観点 JSON を直す時」。

出力: 誤りは stderr に 1 件 1 行 "<位置>: <キー>: <内容>"。警告と案内は stdout に "WARN: ..."。
終了コード: 0 = 合格（警告は合否に影響しない）/ 1 = 誤りあり / 2 = 引数・ファイル・JSON の読み込みの誤りと、fetch の保存の失敗（途中で止まる）。
標準ライブラリだけを使う。
"""
import argparse
import hashlib
import html
import json
import os
import re
import sys
import urllib.request
from datetime import date
from pathlib import Path

SCHEMA = "doc-practices/v1"
TOP_KEYS = ("schema", "retrieved", "purpose", "method", "sources", "viewpoints", "vendor_skills",
            "not_found", "disagreements", "must_pass_rule")
NONEMPTY_TOP = ("sources", "viewpoints", "vendor_skills")
METHOD_KEYS = ("how_read", "origin_rule", "paraphrase_rule", "cache", "license_policy", "reverify")
SOURCE_KEYS = ("id", "title", "publisher", "url", "kind", "retrieved_on", "max_age_days", "method", "sha256",
               "read_status", "license")
VIEWPOINT_KEYS = ("id", "phase", "statement_ja", "check_ja", "check_method", "must_pass", "origin", "sources")
VP_SOURCE_KEYS = ("id", "quote", "quote_kind")
VENDOR_KEYS = ("vendor", "name", "url", "license", "adopted", "rejected")
REJECTED_KEYS = ("what", "why")
DISAGREEMENT_KEYS = ("topic", "positions_ja", "resolution_ja", "viewpoints")

ENUMS = {
    "kind": ("official-vendor", "vendor-skill", "standard", "community-standard", "style-guide"),
    "method": ("raw-http",),
    "read_status": ("verbatim", "partial"),
    "phase": ("plan", "structure", "writing", "diagram", "notation", "accessibility", "decision", "accuracy",
              "verification"),
    "check_method": ("machine", "agent", "human"),
    "origin": ("anthropic", "openai", "google", "standard", "community", "government", "repo-practice"),
    "quote_kind": ("verbatim", "paraphrase"),
    "vendor": ("anthropic", "openai", "google"),
}
# DOC- に続く 01〜99 の 2 桁か、先頭が 0 でない 3 桁（100〜999）。\d は ASCII 以外の数字にも当たるので [0-9] を使う。
# DOC-00 と先頭が 0 の 3 桁（DOC-010 は DOC-10 と同じ番号の別の綴り）は誤り。上限は DOC-999。超える時はこの正規表現を広げ、試験を先に足す。
VIEWPOINT_ID = re.compile(r"DOC-(?:0[1-9]|[1-9][0-9]|[1-9][0-9]{2})")
SOURCE_ID = re.compile(r"[a-z0-9-]+")
SHA256 = re.compile(r"[0-9a-f]{64}")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
PLACEHOLDER_SHA = "0" * 64  # 出典を足す時に仮に入れる値（SKILL.md の「出典を足す・取り直す手順」）
# 逐語の引用が短すぎると、出典の本文のどこにでも当たって照合の意味が無くなる。15 字は、1〜2 語の句を外し、短い 1 文を通す下限（運用の値）。
MIN_VERBATIM_CHARS = 15
# 引用の長さの上限。criteria/doc-practices.json の method.license_policy（短い逐語の目安 30 語以内）と同じ値にする。
MAX_QUOTE_WORDS = 30
# 観点がこれより少ない時は、観点 JSON を取り違えた・中身が欠けた疑いとして警告する（合否には影響しない。運用の値）。
WARN_MIN_VIEWPOINTS = 10

_SKIP_BLOCKS = re.compile(r"(?is)<(script|style|noscript)\b[^>]*>.*?</\1\s*>")
_TAG = re.compile(r"(?s)<[^>]+>")
_SPACE = re.compile(r"\s+")


def normalize(raw):
    """生の本文（bytes）を、引用の照合用の文字列にする。"""
    text = raw.decode("utf-8", "replace")
    text = _SKIP_BLOCKS.sub(" ", text)
    text = _TAG.sub(" ", text)
    text = html.unescape(text)
    return _SPACE.sub(" ", text)


def _squash(s):
    return _SPACE.sub(" ", s).strip()


def _missing(obj, keys, where, prefix, errors):
    for k in keys:
        if not isinstance(obj, dict) or k not in obj:
            errors.append("%s: %s%s: missing" % (where, prefix, k))


def _enum(obj, key, where, errors, prefix=""):
    if key in obj and obj[key] not in ENUMS[key]:
        errors.append("%s: %s%s: invalid %r" % (where, prefix, key, obj[key]))


def _is_date(value):
    if not (isinstance(value, str) and DATE.fullmatch(value)):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _items(data, key, errors):
    """data[key] が配列ならその要素を、そうでなければ誤りを足して空を返す。"""
    value = data.get(key, [])
    if not isinstance(value, list):
        errors.append("top: %s: invalid (配列でない)" % key)
        return []
    return value


def _not_object(item, where, first_key, errors):
    if isinstance(item, dict):
        return False
    errors.append("%s: %s: invalid (object でない: %r)" % (where, first_key, item))
    return True


def validate(data, bodies=None):
    """data（dict）を検査して誤りの list を返す。bodies（source id → 生の bytes）があれば sha と逐語も見る。"""
    errors = []
    if not isinstance(data, dict):
        return ["top: schema: invalid (JSON の object でない)"]
    _missing(data, TOP_KEYS, "top", "", errors)
    if "schema" in data and data["schema"] != SCHEMA:
        errors.append("top: schema: invalid %r" % data["schema"])
    for k in NONEMPTY_TOP:
        if k in data and isinstance(data[k], list) and not data[k]:
            errors.append("top: %s: missing (空の配列)" % k)
    if "method" in data:
        if isinstance(data["method"], dict):
            _missing(data["method"], METHOD_KEYS, "method", "", errors)
        else:
            errors.append("top: method: invalid (object でない)")

    # sources
    sources = {}
    for i, s in enumerate(_items(data, "sources", errors)):
        if _not_object(s, "sources[%d]" % i, "id", errors):
            continue
        sid = s.get("id") if isinstance(s.get("id"), str) else None
        where = sid or "sources[%d]" % i
        _missing(s, SOURCE_KEYS, where, "", errors)
        if "id" in s and not (sid and SOURCE_ID.fullmatch(sid)):
            errors.append("%s: id: invalid %r（[a-z0-9-]+ に限る）" % (where, s["id"]))
        if sid and sid in sources:
            errors.append("%s: id: duplicate" % where)
        if "retrieved_on" in s and not _is_date(s["retrieved_on"]):
            errors.append("%s: retrieved_on: invalid %r（YYYY-MM-DD の日付）" % (where, s["retrieved_on"]))
        if "max_age_days" in s:
            age = s["max_age_days"]
            if isinstance(age, bool) or not isinstance(age, int) or age < 1:
                errors.append("%s: max_age_days: invalid %r（1 以上の整数）" % (where, age))
        for k in ("kind", "method", "read_status"):
            _enum(s, k, where, errors)
        if "sha256" in s and not (isinstance(s["sha256"], str) and SHA256.fullmatch(s["sha256"])):
            errors.append("%s: sha256: invalid %r" % (where, s["sha256"]))
        elif s.get("sha256") == PLACEHOLDER_SHA:
            errors.append("%s: sha256: invalid (仮の値のまま)" % where)
        if sid:
            sources[sid] = s

    # viewpoints
    vids = set()
    for i, v in enumerate(_items(data, "viewpoints", errors)):
        if _not_object(v, "viewpoints[%d]" % i, "id", errors):
            continue
        vid = v.get("id") if isinstance(v.get("id"), str) else None
        where = vid or "viewpoints[%d]" % i
        _missing(v, VIEWPOINT_KEYS, where, "", errors)
        if "id" in v:
            if not (vid and VIEWPOINT_ID.fullmatch(vid)):
                errors.append("%s: id: invalid %r" % (where, v["id"]))
            if vid and vid in vids:
                errors.append("%s: id: duplicate" % where)
            if vid:
                vids.add(vid)
        for k in ("phase", "check_method", "origin"):
            _enum(v, k, where, errors)
        must = v.get("must_pass")
        if "must_pass" in v and not isinstance(must, bool):
            errors.append("%s: must_pass: invalid %r" % (where, must))
            must = False
        origin = v.get("origin")
        if origin == "repo-practice":
            if must is True:
                errors.append("%s: must_pass: repo-practice は must_pass にできない" % where)
            if not v.get("rationale_ja"):
                errors.append("%s: rationale_ja: missing (repo-practice には理由が要る)" % where)
        elif "sources" in v and not v["sources"]:
            errors.append("%s: sources: missing (出典が 1 件以上要る)" % where)
        strong = False
        vsrc = v.get("sources") or []
        if not isinstance(vsrc, list):
            errors.append("%s: sources: invalid (配列でない)" % where)
            vsrc = []
        for j, q in enumerate(vsrc):
            pre = "sources[%d]." % j
            if _not_object(q, where, pre + "id", errors):
                continue
            _missing(q, VP_SOURCE_KEYS, where, pre, errors)
            _enum(q, "quote_kind", where, errors, pre)
            sid, quote, kind = q.get("id"), q.get("quote", ""), q.get("quote_kind")
            if "id" in q and not isinstance(sid, str):
                errors.append("%s: %sid: invalid %r" % (where, pre, sid))
                sid = None
            elif "id" in q and sid not in sources:
                errors.append("%s: %sid: unknown source %s" % (where, pre, sid))
            if isinstance(quote, str):
                if kind == "verbatim" and len(quote.strip()) < MIN_VERBATIM_CHARS:
                    errors.append("%s: %squote: verbatim の引用は %d 字以上" % (where, pre, MIN_VERBATIM_CHARS))
                if len(quote.split()) > MAX_QUOTE_WORDS:
                    errors.append("%s: %squote: 引用は %d 語以内" % (where, pre, MAX_QUOTE_WORDS))
            src = sources.get(sid)
            if kind == "verbatim" and src and src.get("read_status") == "verbatim":
                strong = True
            if bodies is not None and kind == "verbatim" and src and sid in bodies and isinstance(quote, str):
                if _squash(quote) not in normalize(bodies[sid]):
                    errors.append("%s: %squote: not found in body of %s" % (where, pre, sid))
        if must is True and origin != "repo-practice" and not strong:
            errors.append("%s: must_pass: verbatim の出典（read_status verbatim）からの verbatim の引用が要る" % where)

    # vendor_skills
    for i, vs in enumerate(_items(data, "vendor_skills", errors)):
        where = "vendor_skills[%d]" % i
        if _not_object(vs, where, "vendor", errors):
            continue
        _missing(vs, VENDOR_KEYS, where, "", errors)
        _enum(vs, "vendor", where, errors)
        for a in vs.get("adopted") or []:
            if not isinstance(a, str):
                errors.append("%s: adopted: invalid %r" % (where, a))
            elif a not in vids:
                errors.append("%s: adopted: unknown viewpoint %s" % (where, a))
        for j, r in enumerate(vs.get("rejected") or []):
            if _not_object(r, where, "rejected[%d].what" % j, errors):
                continue
            _missing(r, REJECTED_KEYS, where, "rejected[%d]." % j, errors)

    # disagreements
    for i, dg in enumerate(_items(data, "disagreements", errors)):
        where = "disagreements[%d]" % i
        if _not_object(dg, where, "topic", errors):
            continue
        _missing(dg, DISAGREEMENT_KEYS, where, "", errors)
        for a in dg.get("viewpoints") or []:
            if not isinstance(a, str):
                errors.append("%s: viewpoints: invalid %r" % (where, a))
            elif a not in vids:
                errors.append("%s: viewpoints: unknown viewpoint %s" % (where, a))

    # bodies
    if bodies is not None:
        for sid, s in sources.items():
            if sid not in bodies:
                errors.append("%s: body: missing (%s.html が無い)" % (sid, sid))
            elif s.get("sha256"):
                actual = hashlib.sha256(bodies[sid]).hexdigest()
                if actual != s["sha256"]:
                    errors.append("%s: sha256: mismatch (取得時の本文と違う。今の本文は %s)" % (sid, actual))
    return errors


def warnings(data, errors=()):
    out = []
    vps = data.get("viewpoints") if isinstance(data, dict) else None
    n = len(vps) if isinstance(vps, list) else 0
    if n < WARN_MIN_VIEWPOINTS:
        out.append("WARN: viewpoints が %d 件（%d 件未満）" % (n, WARN_MIN_VIEWPOINTS))
    if any(": sha256: mismatch" in e for e in errors):
        out.append("WARN: sha256 が合わない出典がある。直し方（引用の差し替えと、retrieved_on と sha256 の更新）は、"
                   "SKILL.md の「観点 JSON を直す時」の「出典を足す・取り直す手順」")
    return out


def load_bodies(directory, ids):
    bodies = {}
    for sid in ids:
        p = Path(directory) / ("%s.html" % sid)
        if p.is_file():
            bodies[sid] = p.read_bytes()
    return bodies


def fetch(data, out_dir, opener=None, errors=None):
    """各出典を取って out_dir に保存し、誤りの list（errors を渡せばその list）を返す。保存に失敗したら OSError で止まる。既にある本文は上書きせず、違えば stdout に WARN を出す。"""
    opener = opener or urllib.request.urlopen
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    errors = [] if errors is None else errors
    if not isinstance(data, dict):
        errors.append("top: schema: invalid (JSON の object でない)")
        return errors
    for s in data.get("sources") or []:
        if not isinstance(s, dict):
            continue
        sid, url = s.get("id"), s.get("url")
        if not sid or not url:
            continue
        if not (isinstance(sid, str) and SOURCE_ID.fullmatch(sid)):
            errors.append("%s: id: invalid（保存名にできない。[a-z0-9-]+ に限る）" % sid)
            continue
        if not str(url).lower().startswith("https://"):
            errors.append("%s: url: https 以外は取りに行かない (%s)" % (sid, url))
            continue
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (doc-practices fetch)"})
        try:
            # 60 秒は、遅い公開の頁でも 1 頁の取得が収まり、応答の無い頁で全体が止まり続けない上限（運用の値）。
            with opener(req, timeout=60) as resp:
                body = resp.read()
        except Exception as e:  # noqa: BLE001 - 取得の失敗はどれも報告して続ける
            errors.append("%s: fetch: %s" % (sid, e))
            continue
        path = out_dir / ("%s.html" % sid)
        # 途中で落ちて欠けた本文が残ると、次の fetch が上書きせずに守ってしまうので、書き終えてから名前を付ける。
        # 同時に動く別の fetch とぶつからないよう、書きかけの名前に process の番号を入れる。
        part = out_dir / ("%s.%d.part" % (sid, os.getpid()))
        try:
            if not path.exists():
                part.write_bytes(body)
                part.replace(path)
            elif path.read_bytes() != body:
                print("WARN: %s: 今の本文が %s と違う（上書きしていない）" % (sid, path.name))
        except OSError as e:
            errors.append("%s: save: %s" % (sid, e.strerror or type(e).__name__))  # 例外の文には絶対 path が入る
            raise
        finally:
            part.unlink(missing_ok=True)
    return errors


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write("%s: error: %s\n" % (self.prog, message))
        raise _UsageError()


class _UsageError(Exception):
    pass


def main(argv=None, opener=None):
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            try:
                st.reconfigure(encoding="utf-8")
            except (ValueError, AttributeError):
                pass
    ap = _Parser(prog="check_doc_practices.py", description=(__doc__ or "").splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", parser_class=_Parser)
    pc = sub.add_parser("check")
    pc.add_argument("json")
    pc.add_argument("--sources-dir")
    pf = sub.add_parser("fetch")
    pf.add_argument("json")
    pf.add_argument("--out", required=True)
    try:
        args = ap.parse_args(argv)
    except _UsageError:
        return 2
    if not args.cmd:
        ap.print_usage(sys.stderr)
        return 2
    try:
        data = json.loads(Path(args.json).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        sys.stderr.write("top: file: %s\n" % e)
        return 2
    if args.cmd == "fetch":
        errs, stopped = [], False
        try:
            fetch(data, args.out, opener=opener, errors=errs)
        except OSError as e:
            stopped = True
            if not any(": save: " in x for x in errs):  # --out のディレクトリを作れない
                errs.append("top: save: %s" % (e.strerror or type(e).__name__))
        for e in errs:
            sys.stderr.write(e + "\n")
        return 2 if stopped else 1 if errs else 0
    bodies = None
    if args.sources_dir:
        srcs = data.get("sources") if isinstance(data, dict) and isinstance(data.get("sources"), list) else []
        ids = [s.get("id") for s in srcs if isinstance(s, dict) and isinstance(s.get("id"), str)
               and SOURCE_ID.fullmatch(s["id"])]
        bodies = load_bodies(args.sources_dir, ids)
    errs = validate(data, bodies)
    for w in warnings(data, errs):
        print(w)
    for e in errs:
        sys.stderr.write(e + "\n")
    if not errs:
        print("OK %s" % args.json)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
