#!/usr/bin/env python3
"""count_body_chars.py — 記事の JSON の、本文の字数を数える。

使い方:
  python -X utf8 -B count_body_chars.py <article.json> [--exclude <見出しか bid>]...

見出し・段落・箇条書き・注・囲み・引用・Q&A を本文に数え、表・コード・図・直書きの HTML・用語解説・参考文献は別に数える。
要約・目次・関連記事・差し込みは数えない。連載の案内と組織の定型文は形から分からないので、--exclude で名指しする。
字数の目安は criteria/blog-article-rules.json の length から読む。目安を超えても誤りにしない（助言）。
終了コード: 0 = 数えた（目安を超えた時も） / 2 = 引数・file の誤りか、数えられない形。標準ライブラリだけを使う。
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path

from check_essence import _line

RULES = Path(__file__).resolve().parent.parent / "criteria" / "blog-article-rules.json"
LIMITS = ("body_target_chars", "split_default_over_chars", "section_prose_max_chars")
# 数える物を直す時は、blog-article-rules.json の length.count_what も直す
BODY = "本文"
BODY_TYPES = {"heading", "p", "note", "list", "quote", "qa", "insight"}
SEPARATE = {"table": "表", "code": "コード", "image": "図", "raw_html": "直書きの HTML", "glossary": "用語解説", "references": "参考文献"}
NOT_COUNTED = {"summary", "toc", "related_articles", "include"}
NOT_COUNTED_SECTIONS = ("要約", "目次", "関連記事", "ほかの記事")
SEPARATE_SECTIONS = ("用語解説", "参考文献")
NOT_TEXT = {"bid", "type", "id", "level", "src", "language"}  # 読み手に見えない値
PLAIN = {"code", "alt"}  # HTML でない素の文字列
TAG = re.compile(r"</?[A-Za-z][A-Za-z0-9-]*(?=[\s/>])[^<>]*>")


class Stop(Exception):
    """数えずに止める理由。"""


def squeeze(s):
    return "".join(s.split())


def visible(s):
    """字数に数える文字。タグを除いてから文字参照を戻す（逆にすると、&lt;b&gt; と書いた字まで消える）。"""
    return squeeze(html.unescape(TAG.sub("", s)))


def size(block):
    total, rest = 0, [("", block)]
    while rest:
        key, v = rest.pop()
        if isinstance(v, dict):
            rest += [(k, x) for k, x in v.items() if k not in NOT_TEXT]
        elif isinstance(v, list):
            rest += [(key, x) for x in v]
        elif isinstance(v, str):
            total += len(squeeze(v) if key in PLAIN else visible(v))
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            total += len(str(v))
    return total


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def read_blocks(doc):
    """記事の形を確かめて、(ブロックの配列, summary_bids) を返す。"""
    keys = [k for k in ("blocks", "body") if isinstance(doc, dict) and isinstance(doc.get(k), list)]
    if len(keys) != 1:
        raise Stop("記事の形が違う。blocks か body の一方だけを配列で書く")
    blocks = doc[keys[0]]
    for i, b in enumerate(blocks):
        where = "%s[%d]" % (keys[0], i)
        if not isinstance(b, dict) or not isinstance(b.get("type"), str):
            raise Stop(where + " は、文字列の type を持つ object でない")
        if not isinstance(b.get("bid", ""), str):
            raise Stop(where + " の bid が文字列でない")
        if b["type"] == "heading" and not is_int(b.get("level")):
            raise Stop(where + " の見出しの level が整数でない")
    meta = doc.get("meta", {})
    if not isinstance(meta, dict):
        raise Stop("meta が object でない")
    bids = meta.get("summary_bids", [])
    if not isinstance(bids, list) or not all(isinstance(x, str) for x in bids):
        raise Stop("summary_bids は文字列の配列で書く")
    missing = set(bids) - {b.get("bid") for b in blocks}
    if missing:
        raise Stop("summary_bids に、記事に無い bid がある: " + "・".join(sorted(missing)))
    return blocks, bids


def count(doc, exclude):
    blocks, summary_bids = read_blocks(doc)
    chars = dict.fromkeys([BODY, *SEPARATE.values()], 0)
    parts = [["冒頭", 0]]  # 深さ 2 の見出しごとの、本文の字数
    left_out, unknown, matched = [], [], set()
    out_level = None  # 数えない節の見出しの深さ
    section = None  # (用語解説か参考文献, その見出しの深さ)
    for b in blocks:
        kind, bid, heading = b["type"], b.get("bid"), b["type"] == "heading"
        text = visible(b["html"]) if heading and isinstance(b.get("html"), str) else ""
        if heading:
            if out_level is not None and b["level"] <= out_level:
                out_level = None
            if section and b["level"] <= section[1]:
                section = None
            if b["level"] == 2:
                parts.append(["「%s」" % text, 0])
        named = {x for x in exclude if x == bid or (text and squeeze(x) == text)}
        matched |= named
        if out_level is not None:
            continue
        if heading and (named or (not section and text.endswith(NOT_COUNTED_SECTIONS))):
            out_level = b["level"]
            left_out.append("「%s」の節" % text)
            continue
        if heading and not section:
            section = next(((s, b["level"]) for s in SEPARATE_SECTIONS if text.endswith(s)), None)
        if named or bid in summary_bids or kind in NOT_COUNTED:
            left_out.append(bid or kind)
            continue
        area = section[0] if section else SEPARATE.get(kind, BODY)
        n = size(b)
        chars[area] += n
        if area == BODY:
            parts[-1][1] += n
            if kind not in BODY_TYPES and kind not in unknown:
                unknown.append(kind)
    unmatched = [x for x in exclude if x not in matched]
    if unmatched:
        raise Stop("--exclude に当たる物が無い: " + "・".join(unmatched))
    if not chars[BODY]:
        raise Stop("本文が 0 字。記事が空か、全部のブロックが本文の外")
    return {"chars": chars, "parts": parts, "left_out": left_out, "unknown": unknown}


def report(result, length):
    target, split, section_max = (length[k] for k in LIMITS)
    chars = result["chars"]
    body = chars[BODY]
    verdict = "分けるのが既定（BA-03）" if body > split else "目安を超えた（BA-02）" if body > target else "目安以内"
    lines = ["本文 %d 字（目安 %d 字、%d 字を超えたら分けるのが既定。計画に字数があれば計画に従う）: %s" % (body, target, split, verdict),
             "別に数えた字数: " + "・".join("%s %d" % (k, n) for k, n in chars.items() if k != BODY)]
    long_parts = ["%s%s%d 字" % (name, "" if name.endswith("」") else " ", n) for name, n in result["parts"] if n > section_max]
    for head, items in (("%d 字を超えた節（BA-31）: " % section_max, long_parts),
                        ("数えていない物: ", result["left_out"]), ("本文に入れた知らない型: ", result["unknown"])):
        if items:
            lines.append(head + "・".join(items))
    return lines


def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError) as e:
        # OSError の文はディレクトリを含むので、理由だけを出す
        raise Stop("%s を UTF-8 の JSON として読めない: %s" % (path.name, e.strerror if isinstance(e, OSError) else e))


def load_length():
    rules = load(RULES)
    length = rules.get("length") if isinstance(rules, dict) else None
    if not isinstance(length, dict):
        raise Stop(RULES.name + " に length の object が無い")
    for k in LIMITS:
        if not is_int(length.get(k)) or length[k] < 1:
            raise Stop("%s の length.%s が正の整数でない" % (RULES.name, k))
    return length


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="記事の JSON の、本文の字数を数える")
    ap.add_argument("article", type=Path, help="記事の JSON (最上位に blocks か body)")
    ap.add_argument("--exclude", action="append", default=[], metavar="見出しか bid",
                    help="数えない節の見出しの文字か、ブロックの bid。何度でも書ける")
    args = ap.parse_args()
    try:
        lines = report(count(load(args.article), args.exclude), load_length())
    except Stop as e:
        print(_line(str(e)), file=sys.stderr)
        return 2
    print("\n".join(_line(x) for x in lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
