"""HTML のページの文字の量を数え、多すぎる所を知らせる（入口・説明・報告のページ用）。

使い方: python -X utf8 -B check_page_density.py {html ...} [--kind page|record]
  page（既定）= 読み通すページ。record = 引くだけの記録（変更の履歴・票の一覧など）で、段落の長さだけを見る
終了コード: 0 = 上限の中 / 1 = 上限を超えた所がある（NG の行） / 2 = 引数の誤りか、読めない file がある

字数は空白を除いた文字の数。見出しは数えない。タブと折りたたみの中も数える（移して隠しても減らない）。
本文 = 図（figure・svg）・表・コード（pre）の外の文。用語解説と記録の情報のタブは、本文に入れず別に出す。
上限は運用の値で、出典は無い。利用者が選んだ見本 2 枚の最大は、
段落 91・節 199・1 画面目 379（図の外の文）で、これに余裕を持たせた。
本文の合計は criteria/blog-article-rules.json の、記事を分ける目安と同じ値。
"""
import argparse
import re
import sys
from html.parser import HTMLParser

BLOCK_MAX = 200    # 段落・箇条・表のセル 1 つ
SECTION_MAX = 400  # 図も表も無い節（h2・h3 で区切る）の本文
FIRST_MAX = 400    # 1 画面目（まとめのタブ。無ければ最初の h2・h3 まで）の本文
PAGE_MAX = 3000    # ページの本文の合計

VOID = set("area base br col embed hr img input link meta source track wbr".split())
SKIP = set("head style script template noscript nav".split())
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
PICTURES = {"table", "figure", "svg", "img", "canvas", "object"}
BLOCKS = set("#page p li dt dd td th figcaption caption blockquote summary details div section article aside main header footer body form fieldset address".split())
APART = {"tab-glossary", "tab-info"}  # docs-portal-html が作る、引くだけのタブ
# 終わりのタグを省ける要素: 右の要素が始まると閉じる。左の集合の要素より外までは探さない
CLOSES = {"li": ({"li"}, {"ul", "ol", "menu"}), "dt": ({"dt", "dd"}, {"dl"}), "dd": ({"dt", "dd"}, {"dl"}),
          "td": ({"td", "th"}, {"tr", "table"}), "th": ({"td", "th"}, {"tr", "table"}), "tr": ({"tr"}, {"table"})}
P_ENDS = (BLOCKS - {"body"}) | HEADINGS | {"ul", "ol", "menu", "dl", "table", "figure", "pre", "hr"}


class Node:
    """開いている要素 1 つ。block は、その要素に直に入った文の字数と頭の文字。"""

    def __init__(self, tag, attrs):
        self.tag, self.attrs = tag, attrs
        self.chars, self.head = 0, ""


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.blocks = [Node("#page", {})], []
        self.chars = {"本文": 0, "表": 0, "図": 0, "コード": 0, "用語解説と記録": 0}
        self.first = {"name": "", "chars": 0, "form": False}
        self.section, self.sections = self.first, []
        self.heading = None

    def inside(self, *tags):
        return any(n.tag in tags for n in self.stack)

    def unseen(self):
        return any(n.tag in SKIP or n.attrs.get("role") == "tablist" for n in self.stack) or (
            self.inside("title") and not self.inside("svg"))

    def panel(self):
        return next((n.attrs.get("id") or "" for n in reversed(self.stack) if "data-portal-panel" in n.attrs), None)

    def close(self):
        super().close()
        self.pop_to(0)

    def pop_to(self, depth):
        while len(self.stack) > depth:
            node = self.stack.pop()
            if node is self.heading:
                self.heading = None
            if node.attrs.get("id") == "tab-summary" and self.section is self.first:
                self.start_section()
            if node.chars > BLOCK_MAX:
                self.blocks.append((node.chars, node.head))

    def close_omitted(self, tag):
        if tag == "body" and self.inside("head"):
            self.pop_to([n.tag for n in self.stack].index("head"))
        if tag in P_ENDS:
            last = max(i for i, n in enumerate(self.stack) if n.tag in ("p", "svg", "#page"))
            if self.stack[last].tag == "p":
                self.pop_to(last)
        ends, limit = CLOSES.get(tag, ((), ()))
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i].tag in limit:
                break
            if self.stack[i].tag in ends:
                self.pop_to(i)
                break

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.close_omitted(tag)
        if (tag in PICTURES and attrs.get("aria-hidden") != "true" and attrs.get("alt") != ""
                and not self.heading and not self.unseen()):
            self.section["form"] = True
        if tag in VOID:
            return
        node = Node(tag, attrs)
        self.stack.append(node)
        if "data-portal-panel" in attrs:
            if attrs.get("id") == "tab-summary":
                self.section = self.first
            else:
                self.start_section()
        if tag in HEADINGS and not self.inside("figure", "svg", "table"):
            self.heading = node
            if (tag in ("h2", "h3") or (tag == "h1" and self.section is not self.first)) and self.panel() != "tab-summary":
                self.start_section()
                self.section["title"] = node

    def start_section(self):
        self.section = {"name": "", "chars": 0, "form": False}
        self.sections.append(self.section)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        depth = [i for i, n in enumerate(self.stack) if n.tag == tag and i]
        if depth:
            self.pop_to(depth[-1])

    def handle_data(self, data):
        text = re.sub("[\\s\u200b\u00ad\ufeff]", "", data)  # 折り返しの印などの、見えない字も除く
        if not text or self.unseen():
            return
        if self.heading:
            if self.section.get("title") is self.heading:
                self.section["name"] += text
            return
        if self.inside("svg"):
            if not self.inside("title", "desc"):
                self.chars["図"] += len(text)
            return
        if self.inside("pre"):
            self.chars["コード"] += len(text)
            return
        node = next(n for n in reversed(self.stack) if n.tag in BLOCKS)
        node.chars += len(text)
        node.head = (node.head + text)[:20]
        if self.panel() in APART:
            self.chars["用語解説と記録"] += len(text)
        elif self.inside("table"):
            self.chars["表"] += len(text)
        elif self.inside("figure"):
            self.chars["図"] += len(text)
        else:
            self.chars["本文"] += len(text)
            self.section["chars"] += len(text)


def findings(page, kind):
    out = [f"段落 1 つが {n} 字（上限 {BLOCK_MAX}）: {head}…" for n, head in page.blocks]
    if kind == "record":
        return out
    if page.first["chars"] > FIRST_MAX:
        out.append(f"1 画面目の本文が {page.first['chars']} 字（上限 {FIRST_MAX}）")
    out += [f"図表の無い節が {s['chars']} 字（上限 {SECTION_MAX}）: {s['name'][:40]}"
            for s in page.sections if s["chars"] > SECTION_MAX and not s["form"]]
    if page.chars["本文"] > PAGE_MAX:
        out.append(f"本文の合計が {page.chars['本文']} 字（上限 {PAGE_MAX}）")
    return out


def load(path):
    with open(path, encoding="utf-8") as f:
        page = Page()
        try:
            page.feed(f.read())
            page.close()
        except AssertionError as e:  # 壊れた <![…]> を読んだ時に、html.parser が出す
            raise ValueError(e)
    if not any(page.chars.values()):
        raise ValueError("表示する文字が無い")
    return page


def clean(text):
    """値に入った改行と制御の字で、偽の行を作らせない。"""
    return "".join(c if c.isprintable() or c == "\u3000" else f"\\x{ord(c):02x}" for c in text)


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="HTML のページの文字の量を数え、多すぎる所を知らせる")
    ap.add_argument("html", nargs="+")
    ap.add_argument("--kind", choices=("page", "record"), default="page")
    args = ap.parse_args()
    lines, bad, unread = [], False, False
    for path in args.html:
        try:
            page = load(path)
        except (OSError, ValueError) as e:
            print(clean(f"{path}: 読めない（{e}）"), file=sys.stderr)
            unread = True
            continue
        c = page.chars
        lines.append(f"{path}: 本文 {c['本文']} 字（別に 表 {c['表']}・図 {c['図']}・コード {c['コード']}・用語解説と記録 {c['用語解説と記録']}）")
        for x in findings(page, args.kind):
            bad = True
            lines.append(f"NG {path}: {x}")
    for x in lines:
        print(clean(x))
    return 2 if unread else 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
