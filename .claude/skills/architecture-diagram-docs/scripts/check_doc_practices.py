#!/usr/bin/env python3
"""check_doc_practices.py — 文書整備の観点 JSON（カタログの共通の形 best-practice-catalog/v1）を検査し、出典を取り直す。

欄・出典・引用・本文との照合は best_practices_catalog.py の validate_catalog に任せ、ここではこのカタログに固有の
決まり（id の番号の形・ext の欄・必須の観点の根拠・引用の長さ・採否の参照）だけを見る。

使い方:
  python check_doc_practices.py check <doc-practices.json> [--sources-dir D]
  python check_doc_practices.py fetch <doc-practices.json> --out D

check: 共通の検査に加えて、id の番号の形・ext の必須の欄と列挙・必須の観点の根拠（本文を読んだ出典からの verbatim 引用）と
       normativity の対応・引用の長さ（verbatim は 15 字以上、どれも 30 語以内）・repo-practice の決まり・全出典の sha256 を見る。
       --sources-dir を付けると、D/<source id>.html の sha256 と、verbatim の引用が本文（タグ・script・style を除き、
       実体参照を展開し、空白を 1 つに詰めた文字列）に含まれることも見る。
fetch: JSON の各出典の url を取り直し、D に無い本文だけを D/<source id>.html に保存する（sha は check で照合する）。
       既にある本文は上書きせず、違う時は "WARN: <source id>: ..." で知らせる。取り直しの手順は SKILL.md の「観点 JSON を直す時」。

出力: check の誤りは stderr に 1 件 1 行 "doc-practices:<位置>: <キー>: <内容>"（最上位は "doc-practices: top: ..."）。
      fetch の誤りは "<source id>: <段>: <内容>"。警告と案内は stdout に "WARN: ..."。
終了コード: 0 = 合格（警告は合否に影響しない）/ 1 = 誤りあり / 2 = 引数・ファイル・JSON の読み込みの誤りと、fetch の保存の失敗（途中で止まる）
         / 3 = 想定外の例外（"internal: <型>: <文>" の 1 行）。
標準ライブラリだけを使う。best_practices_catalog.py が要る（同じディレクトリか、../../_shared/scripts）。
"""
import argparse
import os
import re
import sys
import urllib.request
from pathlib import Path

# 共通の検査の script は、この file の実体と同じディレクトリ（commit の前の検査は 2 つを並べて置く）、次に skill の隣の
# _shared/scripts から探す。無くても import では落とさない（この module の定数だけを使う試験がある）。
_HERE = Path(__file__).resolve().parent
for _dir in (_HERE.parent.parent / "_shared" / "scripts", _HERE):
    if (_dir / "best_practices_catalog.py").is_file() and str(_dir) not in sys.path:
        sys.path.insert(0, str(_dir))
try:
    import best_practices_catalog as common
except ImportError:
    common = None

CATALOG_ID = "doc-practices"
TOP_EXT_KEYS = ("how_to_read", "retrieved", "purpose", "method", "must_pass_rule", "vendor_skills", "not_found",
                "disagreements")
TOP_EXT_OPTIONAL = ("situations", "uncited", "same_refs")  # best_practices_catalog.py が読む任意の欄
PRACTICE_EXT_KEYS = ("phase", "check_method", "must_pass", "origin")
SOURCE_EXT_KEYS = ("kind", "method")
METHOD_KEYS = ("how_read", "origin_rule", "paraphrase_rule", "cache", "license_policy", "reverify")
VENDOR_KEYS = ("vendor", "name", "url", "license", "adopted", "rejected")
REJECTED_KEYS = ("what", "why")
DISAGREEMENT_KEYS = ("topic", "positions_ja", "resolution_ja", "viewpoints")

ENUMS = {
    "kind": ("official-vendor", "vendor-skill", "standard", "community-standard", "style-guide"),
    "method": ("raw-http",),
    "phase": ("plan", "structure", "writing", "diagram", "notation", "accessibility", "decision", "accuracy",
              "verification"),
    "check_method": ("machine", "agent", "human"),
    "origin": ("anthropic", "openai", "google", "standard", "community", "government", "repo-practice"),
    "vendor": ("anthropic", "openai", "google"),
}
# technical-documentation.doc- に続く 01〜99 の 2 桁か、先頭が 0 でない 3 桁（100〜999）。\d は ASCII 以外の数字にも当たるので
# [0-9] を使う。00 と先頭が 0 の 3 桁（010 は 10 と同じ番号の別の綴り）は誤り。上限は 999。超える時は、試験を先に足して式を広げる。
PRACTICE_ID = re.compile(r"technical-documentation\.doc-(?:0[1-9]|[1-9][0-9]|[1-9][0-9]{2})")
SOURCE_ID = re.compile(r"[a-z0-9][a-z0-9-]*")  # fetch の保存名にもなる
PLACEHOLDER_SHA = "0" * 64  # 出典を足す時に仮に入れる値（SKILL.md の「出典を足す・取り直す手順」）
# 逐語の引用が短すぎると、出典の本文のどこにでも当たって照合の意味が無くなる。15 字は、1〜2 語の句を外し、短い 1 文を通す下限（運用の値）。
MIN_VERBATIM_CHARS = 15
# 引用の長さの上限。criteria/doc-practices.json の ext.method.license_policy（短い逐語の目安 30 語以内）と同じ値にする。
MAX_QUOTE_WORDS = 30
# 観点がこれより少ない時は、観点 JSON を取り違えた・中身が欠けた疑いとして警告する（合否には影響しない。運用の値）。
WARN_MIN_VIEWPOINTS = 10


def _missing(obj, keys, where, prefix, errors):
    for k in keys:
        if not isinstance(obj, dict) or k not in obj:
            errors.append("%s: %s%s: missing" % (where, prefix, k))


def _enum(obj, key, where, errors, prefix=""):
    if key in obj and not (isinstance(obj[key], str) and obj[key] in ENUMS[key]):
        errors.append("%s: %s%s: invalid %r" % (where, prefix, key, obj[key]))


def _not_object(item, where, first_key, errors):
    if isinstance(item, dict):
        return False
    errors.append("%s: %s: invalid (object でない: %r)" % (where, first_key, item))
    return True


def _members(obj, key, where, errors):
    """obj[key] が配列ならその要素を、そうでなければ誤りを足して空を返す（欄が無い時は _missing が知らせる）。"""
    value = obj.get(key, [])
    if not isinstance(value, list):
        errors.append("%s: %s: invalid (配列でない)" % (where, key))
        return []
    return value


def _listed(ext, key):
    """配列でない時は空を返す（誤りは validate が知らせる）。"""
    return ext[key] if isinstance(ext.get(key), list) else []


def _validate_adoption(ext, vids, errors):
    """vendor_skills と disagreements の形と、観点の参照を見る。"""
    # vendor_skills
    for i, vs in enumerate(_listed(ext, "vendor_skills")):
        where = "vendor_skills[%d]" % i
        if _not_object(vs, where, "vendor", errors):
            continue
        _missing(vs, VENDOR_KEYS, where, "", errors)
        _enum(vs, "vendor", where, errors)
        for a in _members(vs, "adopted", where, errors):
            if not isinstance(a, str):
                errors.append("%s: adopted: invalid %r" % (where, a))
            elif a not in vids:
                errors.append("%s: adopted: unknown viewpoint %s" % (where, a))
        for j, r in enumerate(_members(vs, "rejected", where, errors)):
            if _not_object(r, where, "rejected[%d].what" % j, errors):
                continue
            _missing(r, REJECTED_KEYS, where, "rejected[%d]." % j, errors)

    # disagreements
    for i, dg in enumerate(_listed(ext, "disagreements")):
        where = "disagreements[%d]" % i
        if _not_object(dg, where, "topic", errors):
            continue
        _missing(dg, DISAGREEMENT_KEYS, where, "", errors)
        for a in _members(dg, "viewpoints", where, errors):
            if not isinstance(a, str):
                errors.append("%s: viewpoints: invalid %r" % (where, a))
            elif a not in vids:
                errors.append("%s: viewpoints: unknown viewpoint %s" % (where, a))


def _ext_of(obj, keys, where, errors, optional=()):
    """obj["ext"] を返す。欠けた欄と、知らない欄（書き損じ）を誤りにする。"""
    ext = obj.get("ext")
    if not isinstance(ext, dict):
        errors.append("%s: ext: missing" % where)
        return {}
    _missing(ext, keys, where, "ext.", errors)
    for k in ext:
        if k not in keys and k not in optional:
            errors.append("%s: ext.%s: unknown" % (where, k))
    return ext


def validate(data, bodies=None):
    """data を検査して誤りの list を返す。bodies（source id → 生の bytes）があれば sha と逐語も見る。"""
    errors = common.validate_catalog(data, CATALOG_ID, bodies=bodies)
    if not isinstance(data, dict):
        return errors
    top = "%s: top" % CATALOG_ID
    at = lambda name: "%s:%s" % (CATALOG_ID, name)
    dicts = lambda value: [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []

    sources = {}
    for s in dicts(data.get("sources")):
        sid = s.get("id")
        if not isinstance(sid, str):
            continue
        sources.setdefault(sid, s)
        _missing(s, ("url", "sha256"), at(sid), "", errors)
        if s.get("sha256") == PLACEHOLDER_SHA:
            errors.append("%s: sha256: invalid (仮の値のまま)" % at(sid))
        ext = _ext_of(s, SOURCE_EXT_KEYS, at(sid), errors, optional=("read_status",))
        for k in ("kind", "method"):
            _enum(ext, k, at(sid), errors, "ext.")

    ids = set()
    for i, p in enumerate(dicts(data.get("practices"))):
        pid = p.get("id")
        where = at(pid if isinstance(pid, str) else "practices[%d]" % i)
        if isinstance(pid, str):
            ids.add(pid)
            if not PRACTICE_ID.fullmatch(pid):
                errors.append("%s: id: invalid（technical-documentation.doc- に、01〜99 か 100〜999 を続ける）" % where)
        ext = _ext_of(p, PRACTICE_EXT_KEYS, where, errors)
        for k in ("phase", "check_method", "origin"):
            _enum(ext, k, where, errors, "ext.")
        must = ext.get("must_pass")
        if "must_pass" in ext and not isinstance(must, bool):
            errors.append("%s: ext.must_pass: invalid %r" % (where, must))
        if ext.get("origin") == "repo-practice":
            if must is True:
                errors.append("%s: ext.must_pass: repo-practice は必須にできない" % where)
            if not p.get("rationale"):
                errors.append("%s: rationale: missing (repo-practice には理由が要る)" % where)
        strong = False
        cited = []
        for j, e in enumerate(dicts(p.get("evidence"))):
            src = sources.get(e.get("source_id")) if isinstance(e.get("source_id"), str) else None
            cited.append(src)
            quote, verbatim = e.get("quote"), e.get("quote_kind") == "verbatim"
            if isinstance(quote, str):
                if verbatim and len(quote.strip()) < MIN_VERBATIM_CHARS:
                    errors.append("%s: evidence[%d].quote: verbatim の引用は %d 字以上" % (where, j, MIN_VERBATIM_CHARS))
                if len(quote.split()) > MAX_QUOTE_WORDS:
                    errors.append("%s: evidence[%d].quote: 引用は %d 語以内" % (where, j, MAX_QUOTE_WORDS))
            strong = strong or bool(verbatim and src and src.get("read_status") == "verbatim")
        if must is True and not strong:
            errors.append("%s: ext.must_pass: 本文を読んだ出典（read_status verbatim）からの verbatim の引用が要る" % where)
        # 合否は ext.must_pass で決まる。normativity はその写しで、利用条件を確かめられない出典だけの時だけ should に下がる
        weak = bool(cited) and all(s is not None and s.get("license") == common.UNCONFIRMED for s in cited)
        want = "must" if must is True and not weak else "should"
        if isinstance(must, bool) and p.get("normativity") != want:
            errors.append("%s: normativity: ext.must_pass と合わない（%s にする）" % (where, want))

    ext = _ext_of(data, TOP_EXT_KEYS, top, errors, optional=TOP_EXT_OPTIONAL)
    if "method" in ext:
        if isinstance(ext["method"], dict):
            _missing(ext["method"], METHOD_KEYS, top, "ext.method.", errors)
        else:
            errors.append("%s: ext.method: invalid (object でない)" % top)
    for k in ("how_to_read", "must_pass_rule"):
        if k in ext and not (isinstance(ext[k], str) and ext[k].strip()):
            errors.append("%s: ext.%s: invalid (空でない文字列にする)" % (top, k))
    for k in ("vendor_skills", "not_found", "disagreements"):
        if k in ext and not isinstance(ext[k], list):
            errors.append("%s: ext.%s: invalid (配列でない)" % (top, k))
    if ext.get("vendor_skills") == []:
        errors.append("%s: ext.vendor_skills: missing (空の配列)" % top)
    found = []
    _validate_adoption(ext, ids, found)
    errors += ["%s: ext.%s" % (top, e) for e in found]

    if bodies is not None:
        for sid, s in sources.items():
            if sid not in bodies:
                errors.append("%s: body: missing (%s.html が無い)" % (at(sid), sid))
            elif bodies[sid].startswith(common.PDF_MAGIC):
                errors.append("%s: body: PDF は引用を照らせない（文字で読める頁を出典にする）" % at(sid))
    return errors


def warnings(data, errors=()):
    out = []
    vps = data.get("practices") if isinstance(data, dict) else None
    n = len(vps) if isinstance(vps, list) else 0
    if n < WARN_MIN_VIEWPOINTS:
        out.append("WARN: 観点が %d 件（%d 件未満）" % (n, WARN_MIN_VIEWPOINTS))
    if any(": sha256: 本文と合わない" in e for e in errors):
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
    try:
        return _main(argv, opener)
    except Exception as e:  # noqa: BLE001 - 想定外の例外は 1 行で出して 3 で終える（best_practices_catalog.py と同じ）
        sys.stderr.write("internal: %s: %s\n" % (type(e).__name__, " ".join(str(e).split())))
        return 3


def _main(argv, opener):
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
    if common is None:
        sys.stderr.write("top: module: best_practices_catalog.py が無い（同じディレクトリか ../../_shared/scripts に置く）\n")
        return 2
    try:
        data = common.read_json(args.json)
    except common.InputError as e:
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
