#!/usr/bin/env python3
"""check_essence.py — 記事の本質 (essence.json: 伝えることと、その事実の根拠) と本文を突き合わせる。

使い方:
  python check_essence.py <essence.json> [--article <article.json>] [--ledger <fix-ledger.json>]
  python check_essence.py <essence.json> --review-sheet   # レビュー担当へ渡す確認票を出す

essence.json は、記事で伝えたいことの正本。要約の言い回しを直しても、この file の概念は残る。
見るもの:
  1. 形: 持ち帰る 1 文と概念がある。概念の id が重ならない。外した概念には、誰がどの指示で外したかがある。
  2. 本文: 使う概念 (active) の must_include が、places に書いた場所すべてにある。
     places は "summary" (type が summary のブロック)・ブロックの bid・"any" (本文全体)。
  3. 見直し: 台帳に reviewed_through より後の指摘があれば誤り。本文を直すたびに本質を見直す。
  4. 重複: 要約 (type summary) の外で、claim_words を全部含む文が max_statements (既定 2 = 本文の 1 か所とまとめ)
     を超えたら誤り。要約の外で、ほぼ同じ文が 2 つあれば警告。
  5. 事実: 使う概念は facts (事実の id) か basis "author" (筆者の見解・方針。source に指示の番号) を持つ。
     事実は basis ごとの根拠を持つ。measured = 記録の file と、その中の文字列。source = 本文に載せた URL・引用・確認日。
     estimate = 計算の方法と、本文の「概算」。要約と fact_check_places の数値は、どれかの事実の values に載っている。
根拠の文字列があることは機械で見る。根拠が主張を支えるかと、意味が伝わるかは、別の読み手が判定する。
意味が伝わるかは機械で判定しない。--review-sheet の票で、別の読み手が概念ごとに判定する。
終了コード: 0 = 誤りなし / 1 = 誤りあり / 2 = 引数・file の誤り（読めない・形が違う。リストの欄を文字列で書いた時を含む）。標準ライブラリだけを使う。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

SCHEMA = "article-essence/v1"
PROSE_TYPES = ("p", "list", "insight")


def _line(s):
    """出力の 1 行。値の改行・制御の字・行の区切り・孤立サロゲートを \\x0a や \\u2028 の形にする（偽の行や端末の制御を出さない）。"""
    return "".join(c if unicodedata.category(c) not in ("Cc", "Cf", "Zl", "Zp", "Cs")
                   else ("\\x%02x" if ord(c) < 0x100 else "\\u%04x" if ord(c) < 0x10000 else "\\U%08x") % ord(c) for c in s)


def _squash(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(s)))


def _strings(x):
    if isinstance(x, str):
        # 図と埋め込みの中の文字は、本文として数えない
        if "<svg" not in x and "<iframe" not in x:
            yield re.sub(r"<[^>]+>", "", x)
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)
    elif isinstance(x, dict):
        for k, v in x.items():
            if k not in ("bid", "type", "id", "append_html"):
                yield from _strings(v)


def place_texts(article):
    """場所の名前 → つないだ本文。"""
    out = {"any": ""}
    for b in article.get("body") or []:
        if not isinstance(b, dict):
            continue
        text = _squash("".join(_strings(b)))
        out["any"] += text
        names = {b.get("bid"), "summary" if b.get("type") == "summary" else None}
        for name in names - {None}:
            out[name] = out.get(name, "") + text
    return out


def sentences(article):
    """要約の外の地の文を (ブロック名, 文) で返す。見出し・表・図・参考文献・URL は数えない。"""
    out = []
    for i, b in enumerate(article.get("body") or []):
        if not isinstance(b, dict) or b.get("type") not in PROSE_TYPES:
            continue
        for text in _strings(b):
            text = re.sub(r"https?://[^\s」)]+", "", text)
            for s in re.split(r"(?<=。)|\n", text):
                if _squash(s):
                    out.append((b.get("bid") or "#%d" % i, _squash(s)))
    return out


def repeated_claims(essence, article):
    errors, sents = [], sentences(article)
    for c in essence.get("concepts") or []:
        words = c.get("claim_words")
        if not words or c.get("status", "active") == "retired":
            continue
        hits = [bid for bid, s in sents if all(_squash(w) in s for w in words)]
        limit = c.get("max_statements", 2)
        if len(hits) > limit:
            errors.append("%s: 「%s」を要約の外で %d 回述べている（上限 %d。場所: %s）"
                          % (c.get("id"), c.get("concept"), len(hits), limit, "・".join(hits)))
    return errors


def near_duplicates(article, threshold=0.6, min_len=25):
    grams = [(bid, s, {s[i:i + 2] for i in range(len(s) - 1)}) for bid, s in sentences(article) if len(s) >= min_len]
    out = []
    for i, (b1, s1, g1) in enumerate(grams):
        for b2, s2, g2 in grams[i + 1:]:
            if len(g1 & g2) / len(g1 | g2) >= threshold:
                out.append("ほぼ同じ文: %s「%s」と %s「%s」" % (b1, s1[:40], b2, s2[:40]))
    return out


BASES = ("measured", "source", "estimate", "author")


def _numbers(text):
    # 製品名の版番号 (Qwen4・Sonnet 5.5) は数値の主張に数えない
    text = re.sub(r"[A-Za-z]+[- ]?\d+(?:\.\d+)?", " ", unicodedata.normalize("NFKC", str(text)))
    return {n.replace(",", "").strip(".") for n in re.findall(r"\d[\d,.]*", text)}


def check_evidence(fact, base):
    errors, fid = [], fact.get("id", "?")
    for e in fact.get("evidence") or []:
        name, want = str(e.get("file") or ""), str(e.get("contains") or "")
        if not name or not want:
            errors.append("%s: evidence に file か contains が無い" % fid)
        elif base is not None:
            f = Path(base) / name
            if not f.is_file():
                errors.append("%s: 根拠の file が無い: %s" % (fid, name))
            elif _squash(want) not in _squash(f.read_text(encoding="utf-8", errors="replace")):
                errors.append("%s: 根拠の file に引用した文字列が無い: %s「%s」" % (fid, name, want))
    return errors


def check_facts(essence, article=None, base=None):
    if not isinstance(essence.get("facts"), list):
        return ["facts が無い（本文の事実と根拠を書く）"]
    errors, ids = [], set()
    raw = json.dumps(article, ensure_ascii=False) if article is not None else None
    for f in essence["facts"]:
        fid, basis = f.get("id", "?"), f.get("basis")
        if fid in ids:
            errors.append("%s: 事実の id が重なる" % fid)
        ids.add(fid)
        if not f.get("claim") or basis not in BASES:
            errors.append("%s: claim が空か、basis が %s のどれでもない" % (fid, "/".join(BASES)))
            continue
        if basis == "measured" and not f.get("evidence"):
            errors.append("%s: 実測の事実に根拠の記録 (evidence) が無い" % fid)
        if basis == "source":
            if not (f.get("url") and f.get("quote") and f.get("checked")):
                errors.append("%s: 出典の事実に url・quote・checked のどれかが無い" % fid)
            elif raw is not None and f["url"] not in raw:
                errors.append("%s: 出典の URL が本文に載っていない: %s" % (fid, f["url"]))
        if basis == "estimate":
            if not f.get("method"):
                errors.append("%s: 概算の事実に計算の方法 (method) が無い" % fid)
            if raw is not None and "概算" not in raw:
                errors.append("%s: 概算の値なのに、本文に「概算」が無い" % fid)
        if basis == "author" and not f.get("source"):
            errors.append("%s: 筆者の見解に指示の番号 (source) が無い" % fid)
        errors += check_evidence(f, base)
    for c in essence.get("concepts") or []:
        if c.get("status", "active") == "retired":
            continue
        refs = c.get("facts") or []
        if not refs and not (c.get("basis") == "author" and c.get("source")):
            errors.append("%s: 伝える内容に事実の裏付けが無い（facts か、basis \"author\" と source）" % c.get("id"))
        errors += ["%s: 無い事実を参照している: %s" % (c.get("id"), r) for r in refs if r not in ids]
    if article is not None:
        known = set()
        for f in essence["facts"]:
            for v in f.get("values") or []:
                known |= _numbers(v)
        places = ["summary"] + list(essence.get("fact_check_places") or [])
        for i, b in enumerate(article.get("body") or []):
            if isinstance(b, dict) and (b.get("type") == "summary" or b.get("bid") in places):
                # 読者向けの案内 (対象読者・読了時間) は事実の主張に数えない
                body = {k: v for k, v in b.items() if k != "audience_html"}
                extra = sorted(_numbers(" ".join(_strings(body))) - known)
                if extra:
                    errors.append("%s: 根拠の無い数値がある（facts の values に載せる）: %s" % (b.get("bid") or "#%d" % i, "・".join(extra)))
    return errors


def _num(fix_id):
    m = re.search(r"(\d+)$", str(fix_id))
    return int(m.group(1)) if m else -1


PREVIOUS_AXES = ("hardware", "performance", "cost")  # 題の語 (title_terms) と前の記事からの違い (since_previous)


def check_title_and_previous(essence, article=None):
    """題が本質を言い切っているか (title_terms) と、前の記事から何が変わったか (since_previous) を見る。"""
    errors = []
    terms = essence.get("title_terms")
    if not isinstance(terms, list) or not [t for t in terms if str(t).strip()]:
        errors.append("title_terms が空（題に入れる本質の語。題は何を試したかでなく、何が分かったかを短く言い切る）")
    elif article is not None:
        title = _squash((article.get("meta") or {}).get("title") or "")
        missing = [t for t in terms if _squash(t) not in title]
        if missing:
            errors.append("題に本質の語が無い（欠けた語: %s）" % "・".join(map(str, missing)))
    sp = essence.get("since_previous")
    if not isinstance(sp, dict) or not isinstance(sp.get("articles"), list):
        errors.append("since_previous が無い（前の記事から何が変わったか。前の記事が無ければ articles を空の list にする）")
        return errors
    if not sp["articles"]:
        return errors
    summary = place_texts(article).get("summary", "") if article is not None else None
    for axis in PREVIOUS_AXES:
        a = sp.get(axis)
        if not isinstance(a, dict) or not str(a.get("change") or "").strip() or not a.get("must_include"):
            errors.append("since_previous.%s に change か must_include が無い（前の記事から%sの面で何が変わったか）"
                          % (axis, {"hardware": "ハードウェア", "performance": "性能", "cost": "費用"}[axis]))
            continue
        if summary is not None:
            missing = [w for w in a["must_include"] if _squash(w) not in summary]
            if missing:
                errors.append("since_previous.%s が要約に伝わっていない（欠けた語: %s）" % (axis, "・".join(map(str, missing))))
    return errors


def _need_lists(where, d, keys):
    """リストの欄が文字列だと 1 字ずつ照合され、空の語はどの本文にも当たるので、どちらも足りない本文を合格にする。"""
    for k in keys:
        v = d.get(k)
        if v is not None and not (isinstance(v, list) and all(str(x).strip() for x in v)):
            raise ValueError("%s の %s は、空でない語のリストで書く" % (where, k))


def check_shape(essence):
    _need_lists("essence", essence, ("title_terms", "fact_check_places"))
    for c in essence.get("concepts") or []:
        _need_lists(c.get("id", "?"), c, ("must_include", "places", "claim_words", "facts"))
    for f in essence.get("facts") or []:
        _need_lists(f.get("id", "?"), f, ("values",))
    sp = essence.get("since_previous")
    for axis in PREVIOUS_AXES if isinstance(sp, dict) else ():
        if isinstance(sp.get(axis), dict):
            _need_lists("since_previous.%s" % axis, sp[axis], ("must_include",))


def check(essence, article=None, ledger=None, base=None):
    try:
        check_shape(essence)
    except ValueError as e:  # 記事の変換器は check() を直に呼ぶ。例外にすると、どの欄が悪いかが伝わらない
        return [str(e)]
    errors = []
    if essence.get("schema") != SCHEMA:
        errors.append("schema が %s でない" % SCHEMA)
    for k in ("takeaway", "reader", "reader_decision"):
        if not str(essence.get(k) or "").strip():
            errors.append("%s が空" % k)
    concepts = essence.get("concepts") or []
    if not concepts:
        errors.append("concepts が空")
    seen = set()
    texts = place_texts(article) if article is not None else None
    for c in concepts:
        cid = c.get("id", "?")
        if cid in seen:
            errors.append("%s: id が重なる" % cid)
        seen.add(cid)
        if not str(c.get("concept") or "").strip():
            errors.append("%s: concept が空" % cid)
        if c.get("status", "active") == "retired":
            r = c.get("retired") or {}
            if not (r.get("by") and r.get("source")):
                errors.append("%s: 外した概念に retired.by と retired.source が無い（黙って外さない）" % cid)
            continue
        if not c.get("places") or not c.get("must_include"):
            errors.append("%s: places か must_include が空" % cid)
            continue
        if texts is None:
            continue
        for place in c["places"]:
            if place not in texts:
                errors.append("%s: 場所が記事に無い: %s" % (cid, place))
                continue
            missing = [w for w in c["must_include"] if _squash(w) not in texts[place]]
            if missing:
                errors.append("%s: 「%s」が %s に伝わっていない（欠けた語: %s）" % (cid, c.get("concept"), place, "・".join(missing)))
    if article is not None:
        errors += repeated_claims(essence, article)
    errors += check_title_and_previous(essence, article)
    errors += check_facts(essence, article, base)
    if ledger is not None:
        done = _num(essence.get("reviewed_through"))
        newer = [f.get("id") for f in ledger.get("fixes") or [] if _num(f.get("id")) > done]
        if newer:
            errors.append("本質の見直しが済んでいない指摘がある: %s（concepts を見直して reviewed_through を直す）" % "・".join(newer))
    return errors


def review_sheet(essence):
    lines = ["# 伝わるかの確認票", "", "持ち帰る 1 文: %s" % essence.get("takeaway", ""),
             "読み手: %s" % essence.get("reader", ""), "読み手が判断すること: %s" % essence.get("reader_decision", ""), "",
             "記事を読み、概念ごとに「伝わる / 弱い / 伝わらない」を、根拠の逐語引用つきで判定する。",
             "要約の外で同じ主張を言い直している箇所と、削っても伝わる内容が変わらない文も、逐語引用で挙げる。",
             "概念に無いが記事で最も伝わってしまう内容があれば、挙げる。", ""]
    for c in essence.get("concepts") or []:
        if c.get("status", "active") != "retired":
            lines.append("- %s [%s] %s（読み手にとっての意味: %s。置き場所: %s）"
                         % (c.get("id"), c.get("kind", ""), c.get("concept"), c.get("why", ""), "・".join(c.get("places") or [])))
    lines += ["", "## 事実の確認", "",
              "事実ごとに根拠を開き、「合う / 合わない / 確かめられない」を判定する。本文の言い方が根拠より強い場合も指摘する。", ""]
    for f in essence.get("facts") or []:
        where = [e.get("file", "") + "「" + e.get("contains", "") + "」" for e in f.get("evidence") or []]
        where += [x for x in (f.get("url"), f.get("method")) if x]
        lines.append("- %s [%s] %s（根拠: %s）" % (f.get("id"), f.get("basis"), f.get("claim"), " / ".join(where) or "筆者の指示"))
    return "\n".join(map(_line, lines)) + "\n"


class _Unreadable(Exception):
    pass


def _load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        raise _Unreadable("%s（%s）" % (path, e.__class__.__name__))


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("essence")
    ap.add_argument("--article")
    ap.add_argument("--ledger")
    ap.add_argument("--review-sheet", action="store_true")
    a = ap.parse_args(argv)
    try:
        essence = _load(a.essence)
        if a.review_sheet:
            sys.stdout.write(review_sheet(essence))
            return 0
        check_shape(essence)
        article = _load(a.article) if a.article else None
        body = article.get("body") if isinstance(article, dict) else None
        if a.article and not (isinstance(body, list) and all(isinstance(b, dict) for b in body)):
            hint = ("blocks の形の記事は、article-html-from-json の変換器が同じ検査を当てる（台帳の essence_required を true にする）"
                    if isinstance(article, dict) and "blocks" in article else "--article に渡した file と、body の形を確かめる")
            print(_line("body が、object の配列でない: %s。%s" % (a.article, hint)), file=sys.stderr)
            return 2
        errors = check(essence, article, _load(a.ledger) if a.ledger else None, Path(a.essence).resolve().parent)
        for w in near_duplicates(article) if article else []:
            print(_line("WARN %s" % w))
    except _Unreadable as e:
        print(_line("読めない: %s" % e), file=sys.stderr)
        return 2
    except (OSError, ValueError, AttributeError, TypeError, RecursionError) as e:
        names = "・".join(x for x in (a.essence, a.article, a.ledger) if x)
        print(_line("形が違う（templates/essence.json の雛形と見比べる）: %s: %s: %s" % (names, e.__class__.__name__, e)), file=sys.stderr)
        return 2
    for e in errors:
        print(_line("ERROR %s" % e))
    print("誤り %d 件" % len(errors))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
