#!/usr/bin/env python3
"""article.json（記事 HTML の正本）から HTML を決定的に生成する。修正は指摘台帳（fix-ledger.json）つきで JSON に反映してから再生成する。

標準ライブラリのみ。外部通信なし。ブロック定義・インライン HTML の許可タグ・台帳の条件は
../criteria/article-schema.json が正本で、この script はそれを読んで検査する。

使い方（どこから実行してもよい。パスは実行時の作業ディレクトリ基準）:
  render_article.py check       <article.json>                        JSON と台帳の検査（書込なし）
  render_article.py render      <article.json> [--year YYYY] [--out PATH]
                                                                     台帳ゲート → 生成 → 検査 → meta.output へ書込 → 台帳に記録
                                                                     （--out に別の名前を渡すと試し出力。台帳に記録しない）
  render_article.py verify      <article.json> [--html PATH] [--year YYYY]
                                                                     再生成した結果と既存 HTML のバイト一致（手編集・未再生成の検出）
  render_article.py compare     <a.html> <b.html>                     空白差を無視した比較
  render_article.py init-ledger <article.json>                        空の台帳を作る（出力 HTML が既にあれば拒否）

関門（台帳の旗。init-ledger の台帳は全部 true。旗の無い既存の台帳には課さない）:
  writing_gate           本文に ../stop-ai-slop-jp/scripts/check_concision.py を掛け、指摘が残れば止める（writing_waivers で個別に外す）
  essence_required       essence.json を ../readable-tech-docs/scripts/check_essence.py で本文と突き合わせ、誤りが残れば止める
  related_links_required meta.articles_index のある記事で、関連記事に選ばれた記事への本文リンクが無ければ止める
本文の {{article:N}} は meta.articles_index の登録簿から <a href="url">題</a> に置き換え、related_articles（select auto）は
render が登録簿から選ぶ。check・render・verify が止める条件は ../criteria/article-schema.json。

終了コード: 0 = 成功 / 1 = 検査で問題あり（理由は stderr）/ 2 = 使い方の誤り
"""
import datetime
import hashlib
import html as htmllib
import json
import re
import sys
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path

CRITERIA = Path(__file__).resolve().parent.parent / "criteria" / "article-schema.json"
EMOJI_RX = re.compile("[☀-➿⭐⭕\U0001F000-\U0001FAFF]")
VOID = {"br"}
YEAR_TOKEN = "{{YEAR}}"


def load_criteria():
    return json.loads(CRITERIA.read_text(encoding="utf-8"))


C = load_criteria()
ART, LED = C["article"], C["ledger"]
BLOCKS = ART["block_types"]
ALLOWED = {t: set(a) for t, a in ART["inline_html"]["allowed_tags"].items()}
BID_RX = re.compile(ART["bid_pattern"])
LEDGER_GATES = tuple(LED["gates"])
TOKEN_RX = re.compile(ART["article_token"]["pattern"])
TOKEN_PLACE_MSG = "{{article:N}} は見える本文の文字の中にだけ書く（属性・コメント・raw_html・画像・コード・リンクの中は不可）"
SEL_KEYS = ("related_heading", "related_max", "popular_heading", "popular_max", "guarantee_genre", "guarantee_latest_genre", "all_link")
SKILLS_DIR = Path(__file__).resolve().parents[2]  # 隣の skill（stop-ai-slop-jp・readable-tech-docs）の置き場
WRITING_NOTE = "文章の検査（stop-ai-slop-jp）:"
ESSENCE_NOTE = "本質の検査（essence.json）:"
RELATED_NOTE = "記事リンク・関連記事:"


def setup_stdio():
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_json(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


# ------------------------------------------------------------ 検査

class _Inline(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.problems, self.stack = [], []

    def handle_starttag(self, tag, attrs):
        if tag not in ALLOWED:
            self.problems.append("許可外のタグ <%s>" % tag)
            return
        bad = [k for k, _ in attrs if k not in ALLOWED[tag]]
        if bad:
            self.problems.append("<%s> に許可外の属性 %s" % (tag, ",".join(bad)))
        for k, v in attrs:
            if TOKEN_RX.search(v or ""):
                self.problems.append(TOKEN_PLACE_MSG + "（属性 %s の中）" % k)
            sc = url_scheme(v) if k == "href" else ""
            if sc and sc not in LINK_SCHEMES:
                self.problems.append("<a> の href の scheme %s: は使えない（http・https・mailto・相対だけ）" % sc)
        if tag not in VOID:
            self.stack.append(tag)

    def handle_data(self, data):
        if ("a" in self.stack or "code" in self.stack) and TOKEN_RX.search(data):
            self.problems.append(TOKEN_PLACE_MSG + "（リンク・コードの中）")

    def handle_startendtag(self, tag, attrs):
        if tag not in VOID:
            self.problems.append("<%s/> は使えない" % tag)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack or self.stack[-1] != tag:
            self.problems.append("閉じタグ </%s> の対応が取れない" % tag)
        else:
            self.stack.pop()

    def handle_comment(self, data):
        self.problems.append("インラインに HTML コメントは書けない")


LINK_SCHEMES = ("http", "https", "mailto")
_URL_ATTRS = {"href", "src", "action", "formaction", "poster", "xlink:href", "background", "cite", "data", "values", "to", "from", "by"}
# raw_html でも止めるタグ: 別の文書を読み込む・ページを移す・属性を後から書き換える要素と、
# 中身を Python とブラウザで違う読み方をする要素（noscript など: ブラウザは中身を文字として読み、Python はタグとして読む。
# style: Python は中身を常に文字として読むが、ブラウザは svg・math・select などの文脈でタグとして読む。見た目は記事の CSS で付ける）
_RAW_BAD_TAGS = {"script", "iframe", "frame", "frameset", "object", "embed", "applet", "portal", "meta", "base", "form",
                 "animate", "set", "animatemotion", "animatetransform", "handler", "listener",
                 "noscript", "xmp", "textarea", "title", "noembed", "noframes", "plaintext", "style"}


def url_scheme(v):
    """ブラウザの URL の解析と同じく、タブ・改行を除き、前後の制御文字と空白を落としてから読んだ scheme（小文字）。無ければ ""。"""
    v = re.sub(r"[\t\n\r]", "", v or "").strip("".join(chr(i) for i in range(0x21)) + "　")
    m = re.match(r"([A-Za-z][A-Za-z0-9+.-]*):", v)
    return m.group(1).lower() if m else ""


class _RawSafety(HTMLParser):
    """raw_html の中の、読む人に害の出る書き方（止めるタグ・on で始まる属性・危険な scheme の URL）を集める。
    Python とブラウザで読み方の違う書き方は、先に strict_syntax_problems が止める（この検査はその上で Python の読み方を見る）。"""
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.problems = []

    def handle_starttag(self, tag, attrs):
        if tag in _RAW_BAD_TAGS:
            self.problems.append("<%s> は使えない" % tag)
        for k, v in attrs:
            if k.startswith("on"):  # srcdoc は iframe にしか効かず、iframe は上で止める
                self.problems.append("<%s> の属性 %s は使えない" % (tag, k))
                continue
            urls = [c.strip().split()[0] for c in (v or "").split(",") if c.strip()] if k == "srcset" else [v] if k in _URL_ATTRS else []
            for u in urls:
                sc = url_scheme(u)
                img = sc == "data" and tag == "img" and k in ("src", "srcset") and re.sub(r"\s", "", u or "").lower().startswith("data:image/")
                if sc and sc not in LINK_SCHEMES and not img:
                    self.problems.append("<%s> の %s の scheme %s: は使えない" % (tag, k, sc))

    handle_startendtag = handle_starttag


# Python の HTMLParser とブラウザが同じに読む、厳密な書き方。字句をここで全部読めない HTML は止める。
# 空白は HTML の空白（半角空白・タブ・改行・FF）だけ。Python の \s は NBSP・全角空白なども空白と読むので、
# 引用符の無い属性の値からは Python の \s も外す（どちらの読み方でも値が同じ所で終わる）。閉じタグに属性は書けない。
_HWS = "[ \t\n\f\r]"
# 属性の値に < > は書かせない（&lt; &gt; で書く）。後処理（用語リンクなど）は < … > でタグを分けるので、値の中の > で
# タグが切れて値から抜け出す口になる。こう揃えると、ここで読めた字句の境目と後処理の境目が同じになる
_ATTR = r"""[A-Za-z_:][-A-Za-z0-9_:.]*(?:%s*=%s*(?:"[^"<>]*"|'[^'<>]*'|[^\s"'=<>`]+))?""" % (_HWS, _HWS)
_STRICT_TOKEN = re.compile(r"[^<]+|<!--(?!-?>)[^<>]*?-->|<[A-Za-z][A-Za-z0-9-]*(?:%s+%s)*%s*/?>|</[A-Za-z][A-Za-z0-9-]*%s*>"
                           % (_HWS, _ATTR, _HWS, _HWS))


def strict_syntax_problems(s):
    """厳密な書き方で読めない所（最初の 1 か所）。Python とブラウザで字句の読み方が違う HTML を、検査の前に止める。
    要素の入れ子の組み立て方の差（foreign の中の合わない閉じタグなど）はここでは見ない（raw_html は _RawSafety が受ける）。"""
    pos = 0
    while pos < len(s):
        m = _STRICT_TOKEN.match(s, pos)
        if not m:
            return ["%d 文字目からの %r は Python とブラウザで読み方が違いうる書き方（タグの中の空白は半角空白・タブ・改行だけ、"
                    "属性の値に < > を書かない、閉じタグに属性を書かない、宣言・CDATA・閉じていないタグ・< や > を含むコメントは不可、文字の < は &lt; と書く）"
                    % (pos + 1, s[pos:pos + 24])]
        pos = m.end()
    return []


def check_inline(s, where):
    if not isinstance(s, str):
        return ["%s: 文字列でない" % where]
    p = _Inline()
    p.feed(s)
    p.close()
    probs = strict_syntax_problems(s) + p.problems + (["閉じていないタグ " + ",".join(p.stack)] if p.stack else [])
    if EMOJI_RX.search(s):
        probs.append("絵文字・記号アイコン")
    return ["%s: %s" % (where, x) for x in probs]


def inline_fields(b):
    """(場所, 文字列) — 限定インライン HTML として検査する項目。"""
    t = b.get("type")
    out = []
    if t in ("heading", "p", "note"):
        out.append(("html", b.get("html")))
    elif t == "list":
        def walk(items, w):
            for i, it in enumerate(items or []):
                if isinstance(it, dict):
                    out.append(("%s[%d].html" % (w, i), it.get("html")))
                    walk(it.get("list", {}).get("items"), "%s[%d].list.items" % (w, i))
                else:
                    out.append(("%s[%d]" % (w, i), it))
        walk(b.get("items"), "items")
    elif t == "table":
        out += [("columns[%d]" % i, c) for i, c in enumerate(b.get("columns") or [])]
        out += [("rows[%d][%d]" % (r, c), v) for r, row in enumerate(b.get("rows") or []) for c, v in enumerate(row)]
        if "caption" in b:
            out.append(("caption", b["caption"]))
    elif t == "quote":
        out += [("paragraphs[%d]" % i, p) for i, p in enumerate(b.get("paragraphs") or [])]
        if "cite" in b:
            out.append(("cite", b["cite"]))
    elif t == "qa":
        for i, qa in enumerate(b.get("items") or []):
            out += [("items[%d].q" % i, qa.get("q")), ("items[%d].a" % i, qa.get("a"))]
    elif t == "glossary":
        for i, tm in enumerate(b.get("terms") or []):
            out += [("terms[%d].term" % i, tm.get("term")), ("terms[%d].desc" % i, tm.get("desc"))]
    elif t == "references":
        out += [("items[%d].html" % i, it.get("html")) for i, it in enumerate(b.get("items") or [])]
    elif t == "image" and "caption" in b:
        out.append(("caption", b["caption"]))
    return out


def validate_article(doc):
    out = []
    if doc.get("schema") != ART["schema_id"]:
        out.append("schema が %s でない" % ART["schema_id"])
    meta = doc.get("meta") or {}
    for k in ("title", "output"):
        if not meta.get(k):
            out.append("meta.%s が無い" % k)
    if meta.get("template", "fragment") not in ("fragment", "page"):
        out.append("meta.template は fragment か page")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", meta.get("partials_dir", "partials")):
        out.append("meta.partials_dir は記事フォルダ直下の名前だけ")
    # 生のまま HTML に出す meta の値（lang は属性、labels は見出しの中）
    if not re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8})*", str(meta.get("lang", "ja"))):
        out.append("meta.lang は言語の札（例 ja・en-US）")
    labels = meta.get("labels") or {}
    for k, v in (labels.items() if isinstance(labels, dict) else []):
        out += check_inline(v, "meta.labels.%s" % k)
    blocks = doc.get("blocks")
    if not isinstance(blocks, list):
        return out + ["blocks が配列でない"]
    bids, ids = [], []
    for i, b in enumerate(blocks):
        w = "blocks[%d]" % i
        if not isinstance(b, dict) or b.get("type") not in BLOCKS:
            out.append("%s: 不明な type %r" % (w, b.get("type") if isinstance(b, dict) else b))
            continue
        if not isinstance(b.get("bid"), str) or not BID_RX.fullmatch(b["bid"]):
            out.append("%s: bid が無いか不正" % w)
        bids.append(b.get("bid"))
        for k in BLOCKS[b["type"]]["required"]:
            if k not in b:
                out.append("%s(%s): %s が無い" % (w, b["type"], k))
        for where, s in inline_fields(b):
            out += check_inline(s, "%s.%s" % (w, where))
        t = b["type"]
        if t == "heading":
            if b.get("level") not in (2, 3, 4):
                out.append("%s: level は 2〜4" % w)
            if "id" in b:
                if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", b["id"]):
                    out.append("%s: id が不正" % w)
                ids.append(b["id"])
        elif t == "references":
            for i, it in enumerate(b.get("items") or []):
                if isinstance(it, dict) and "id" in it and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", str(it["id"])):
                    out.append("%s: items[%d].id が不正（英字で始まる英数字・_・-）" % (w, i))
        elif t == "table":
            n = len(b.get("columns") or [])
            for r, row in enumerate(b.get("rows") or []):
                if len(row) != n:
                    out.append("%s: rows[%d] の列数 %d が columns の %d と違う" % (w, r, len(row), n))
        elif t == "code":
            if not re.fullmatch(r"[a-z0-9+-]+", str(b.get("language", ""))):
                out.append("%s: language が不正" % w)
            if EMOJI_RX.search(b.get("code", "")):
                out.append("%s: 絵文字・記号アイコン" % w)
        elif t == "image":
            if not str(b.get("alt", "")).strip():
                out.append("%s: alt が空" % w)
        elif t == "include":
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", str(b.get("name", ""))):
                out.append("%s: include の name は英小文字・数字・-" % w)
        elif t == "raw_html":
            h = b.get("html", "")
            if "<script" in h.lower() or EMOJI_RX.search(h):
                out.append("%s: raw_html に script・絵文字は書けない" % w)
            rs = _RawSafety()
            rs.feed(h if isinstance(h, str) else "")
            rs.close()
            out += ["%s: raw_html の %s" % (w, p) for p in strict_syntax_problems(h if isinstance(h, str) else "") + rs.problems]
        elif t == "related_articles":
            if b.get("select") != "auto":
                out.append("%s: select は auto だけ（一覧は書かず render が登録簿から選ぶ）" % w)
            spec = BLOCKS[t]
            extra = sorted(k for k in b if k not in set(spec["required"]) | set(spec["optional"]) | {"bid", "type"})
            if extra:
                out.append("%s: related_articles に使えない項目 %s（groups などの一覧は書かない）" % (w, ",".join(extra)))
            if "genre" in b and not (isinstance(b["genre"], str) and b["genre"].strip()):
                out.append("%s: genre は空でない文字列" % w)
            out += ["%s: %s" % (w, p) for p in selection_problems({k: b[k] for k in SEL_KEYS if k in b}, partial=True)]
        if t == "heading":
            if TOKEN_RX.search(str(b.get("html", ""))):
                out.append("%s: 見出しに {{article:N}} は置かない（目次の中でリンクが入れ子になる）" % w)
        elif len(_tokens_in(_all_strings(b))) > len(_tokens_in(s for _, s in inline_fields(b) if isinstance(s, str))):
            out.append("%s: %s" % (w, TOKEN_PLACE_MSG))  # 限定インラインの欄の外（raw_html・画像・コードなど）にある
    for t in ("toc", "glossary", "related_articles"):
        if sum(1 for b in blocks if isinstance(b, dict) and b.get("type") == t) > 1:
            out.append("%s は 1 つまで" % t)
    for name, seq in (("bid", bids), ("見出し id", ids)):
        dup = sorted({str(x) for x in seq if seq.count(x) > 1})
        if dup:
            out.append("%s の重複: %s" % (name, ",".join(dup)))
    types = [b.get("type") for b in blocks if isinstance(b, dict)]
    if "glossary" in types and "references" in types and types.index("glossary") > types.index("references"):
        out.append("glossary は references より前に置く")
    if EMOJI_RX.search(json.dumps(meta, ensure_ascii=False)):
        out.append("meta: 絵文字・記号アイコン")
    ai = meta.get("articles_index")
    if ai is not None and not (isinstance(ai, str) and ai.endswith(".json") and not re.match(r"^(?:[A-Za-z]:|[/\\])", ai)):
        out.append("meta.articles_index は記事フォルダからの相対パスの .json（絶対パスは不可）")
    if "self_id" in meta and (not isinstance(meta["self_id"], int) or isinstance(meta["self_id"], bool)):
        out.append("meta.self_id は登録簿の整数の id")
    sb = meta.get("summary_bids")
    if sb is not None and not (isinstance(sb, list) and sb and all(isinstance(x, str) and x in bids for x in sb)):
        out.append("meta.summary_bids は記事にある bid の配列（essence.json の場所 summary にあたるブロック）")
    if not ai:
        if "related_articles" in types:
            out.append("related_articles には meta.articles_index（記事の登録簿）が要る")
        if doc_tokens(doc):
            out.append("{{article:N}} を使うには meta.articles_index（記事の登録簿）が要る")
    return out


def selection_problems(s, partial=False):
    """選び方の値の形の誤り。partial はブロックの上書き（必須を求めず、null は「使わない」）。"""
    out = []
    for k in ("related_heading", "popular_heading", "guarantee_genre", "guarantee_latest_genre"):
        v = s.get(k)
        if v is not None and not (isinstance(v, str) and v.strip()):
            out.append("%s は空でない文字列" % k)
    for k in ("related_max", "popular_max"):
        v = s.get(k)
        if v is not None and (not isinstance(v, int) or isinstance(v, bool) or v < 1):
            out.append("%s は 1 以上の整数" % k)
    al = s.get("all_link")
    if al is not None and not (isinstance(al, dict) and all(isinstance(al.get(x), str) and al[x].strip() for x in ("text", "url"))):
        out.append("all_link は {text, url}（どちらも空でない文字列）")
    elif al is not None and not is_http(al["url"]):
        out.append("all_link の url は http・https だけ")
    if not partial:
        if s.get("related_heading") is None or s.get("related_max") is None:
            out.append("related_heading と related_max が無い（登録簿の selection かブロックに書く）")
        if s.get("popular_heading") is not None and s.get("popular_max") is None:
            out.append("popular_heading があるのに popular_max が無い")
    return out


# ------------------------------------------------------------ 台帳

def ledger_path(article):
    return Path(article).with_name(LED["file_name"])


def block_hashes(doc):
    h = lambda o: hashlib.sha256(json.dumps(o, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]  # noqa: E731
    out = {"meta": h(doc.get("meta", {}))}
    for b in doc.get("blocks", []):
        if isinstance(b, dict) and isinstance(b.get("bid"), str):
            out[b["bid"]] = h(b)
    return out


def new_ledger(doc, kind="draft"):
    """kind = draft（新規。最初の render までは執筆中として変更を照合しない）/ baseline（既存の記事を取り込んだ時点）。"""
    led = {"schema": LED["schema_id"], "article": doc["meta"].get("output", ""), "fixes": [],
           "renders": [{"at": now_iso(), "kind": kind, "block_hashes": block_hashes(doc), "fixes": []}]}
    if kind == "draft":  # 新しい台帳は全部の関門を持ち、作った時点の旗を記録に残す（取り込んだ既存の台帳には課さない）
        for g in LEDGER_GATES:
            led[g] = True
        led["renders"][0]["gates"] = list(LEDGER_GATES)
    return led


def recorded_gates(led):
    """台帳のどれかの記録（renders の gates）に残った関門の旗。記録が 2 つ以上あれば、1 つ書き換えてもほかの記録から分かる。"""
    return sorted({g for r in (led or {}).get("renders", []) if isinstance(r, dict)
                   for g in (r.get("gates") or []) if g in LEDGER_GATES})


def validate_ledger(led, doc):
    if led is None:
        return ["%s が無い（init-ledger で作る）" % LED["file_name"]]
    out = []
    if led.get("schema") != LED["schema_id"]:
        out.append("台帳の schema が %s でない" % LED["schema_id"])
    # true でなければならない旗 = 記録（renders の gates）に残った旗。init-ledger と毎回の render が記録するので、
    # 旗を外すには全部の記録の書き換えが要る。記録の無い台帳（前の版で作った台帳）には課さない（互換）
    for g in recorded_gates(led):
        if led.get(g) is not True:
            out.append("台帳の記録（renders の gates）にある関門の旗 %s が true でない（消して関門を避けない）" % g)
    renders = led.get("renders", [])
    done = {f for r in renders for f in r.get("fixes", [])}
    last = renders[-1].get("block_hashes") if renders and renders[-1].get("kind") != "draft" else None
    cur = block_hashes(doc)
    covered, seen = set(), set()
    for i, f in enumerate(led.get("fixes", [])):
        fid = f.get("id")
        w = "fixes[%d](%s)" % (i, fid)
        if not fid or fid in seen:
            out.append("%s: id が無いか重複" % w)
        seen.add(fid)
        if not f.get("request"):
            out.append("%s: request（依頼者の原文）が空" % w)
        st = f.get("status")
        if st == "open":
            out.append("%s: 未反映（open）が残っている" % w)
        elif st == "applied":
            for k in ("targets", "change", "applied"):
                if not f.get(k):
                    out.append("%s: applied なのに %s が無い" % (w, k))
            if f.get("source_sync") not in ("done", "not-needed"):
                out.append("%s: source_sync が done / not-needed でない" % w)
            tg = f.get("targets") or []
            if led.get("skill_reflection_required") and fid not in done and not str(f.get("skill_reflection") or "").strip():
                out.append("%s: skill_reflection が無い（同じ誤りを防ぐ決まりを入れた skill・検査の場所か、決まりにしない理由を 1 文で書く）" % w)
            if fid not in done:
                covered |= set(tg)
                bad = [t for t in tg if t not in set(cur) | set(last or {})]
                if bad:
                    out.append("%s: targets に存在しない bid: %s" % (w, ",".join(bad)))
                elif last is not None and tg and not any(cur.get(t) != last.get(t) for t in tg):
                    out.append("%s: applied だが targets のブロックが前回の記録から変わっていない" % w)
        elif st == "rejected":
            if not f.get("reason"):
                out.append("%s: rejected の理由（reason）が無い" % w)
        else:
            out.append("%s: status は open / applied / rejected" % w)
    if last is not None:
        stray = sorted(k for k in set(cur) | set(last) if cur.get(k) != last.get(k) and k not in covered)
        if stray:
            out.append("台帳の指摘に紐づかない変更がある（前回の記録から変わったブロック: %s）" % ",".join(stray))
    return out


# ------------------------------------------------------------ 関門: 文章（stop-ai-slop-jp）と本質（readable-tech-docs）

# waiver の contains の下限。出典のある基準ではなく運用の値（移植元の運用と同じ）。短い断片は多くの指摘に当たるので、1 件に絞れる長さを求める
WAIVER_MIN_CHARS = 8
# 読者が読まない欄。これ以外の文字列の欄は全部読む（新しい欄が増えても取りこぼさない側に倒す）
_WRITING_SKIP_KEYS = {"bid", "type", "id", "src", "language", "name", "select"}
# 書き手が直せない・文章でないブロック（コード・出典・逐語の部品・他の記事の題と紹介文）
_WRITING_SKIP_TYPES = {"code", "references", "include", "related_articles"}
_BREAK_RX = re.compile(r"<(?:br\s*/?|/(?:p|li|td|th|tr|div|h[1-6]|caption|figcaption|dt|dd|blockquote)\s*)>", re.I)
_DROP_RX = re.compile(r"<(svg|iframe|pre|code|style|script)\b.*?</\1\s*>", re.I | re.S)


def _writing_lines(h):
    """HTML の断片を、読者が読む文の行に分ける。図・埋め込み・コード・出典の番号は除く。"""
    h = _DROP_RX.sub("", h)
    h = re.sub(r"<sup\b.*?</sup\s*>", "", h, flags=re.I | re.S)
    h = _BREAK_RX.sub("\n", h)
    return [htmllib.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in h.split("\n")]


def article_plain_lines(doc):
    """文章の検査に渡す行。meta.title と、各ブロックの読者に見える文字列の欄（1 つの欄の段落が 1 行）。"""
    out = []

    def walk(v, key=None):
        if isinstance(v, str):
            if key not in _WRITING_SKIP_KEYS:
                out.extend(_writing_lines(v))
        elif isinstance(v, list):
            for x in v:
                walk(x, key)
        elif isinstance(v, dict):
            for k, x in v.items():
                walk(x, k)
    title = (doc.get("meta") or {}).get("title")
    if isinstance(title, str):
        out.extend(_writing_lines(title))
    for b in doc.get("blocks") or []:
        if isinstance(b, dict) and b.get("type") not in _WRITING_SKIP_TYPES:
            walk(b)
    return [x for x in out if x]


def _import_sibling(skill, module):
    path = str(SKILLS_DIR / skill / "scripts")
    sys.path.insert(0, path)
    try:
        return __import__(module)
    finally:
        sys.path.remove(path)


def writing_problems(doc, led):
    """台帳の writing_gate が true の記事で、残っている文章の指摘（当たる waiver のあるものを除く）。"""
    if not led or led.get("writing_gate") is not True:
        return []
    try:
        cc = _import_sibling("stop-ai-slop-jp", "check_concision")
        found = cc.find("\n".join(article_plain_lines(doc)), cc.load_rules(cc.RULES_PATH), "tech")
    except (ImportError, OSError, ValueError, KeyError, AttributeError, TypeError) as e:
        return ["文章の検査を実行できない（../stop-ai-slop-jp が要る）: %s" % e.__class__.__name__]
    out, waived = [], set()
    for w in led.get("writing_waivers") or []:
        ok = (isinstance(w, dict) and isinstance(w.get("rule"), str) and isinstance(w.get("contains"), str)
              and len(w["contains"].strip()) >= WAIVER_MIN_CHARS and str(w.get("reason") or "").strip())
        if not ok:
            out.append("writing_waivers の項目に rule・reason が無いか、contains が %d 字未満: %s" % (WAIVER_MIN_CHARS, w))
            continue
        hits = [k for k, f in enumerate(found) if f[1] == w["rule"] and w["contains"] in f[2]]
        if len(hits) != 1:
            out.append("writing_waivers の項目が当たる指摘が %d 件（1 件だけに当たる contains を書く。当たらない古い項目は消す）: %s" % (len(hits), w))
            continue
        waived.update(hits)
    return out + ["%s %s → %s" % (f[1], f[2], f[3]) for k, f in enumerate(found) if k not in waived]


ESSENCE_NAME = "essence.json"


def essence_problems(path, doc, led):
    """台帳の essence_required が true の記事で、essence.json が無い・本文と合わない時の誤り。"""
    if not led or led.get("essence_required") is not True:
        return []
    f = Path(path).with_name(ESSENCE_NAME)
    if not f.is_file():
        return ["%s が無い。本文より先に伝えたいことを書く（雛形は ../readable-tech-docs/templates/essence.json）" % ESSENCE_NAME]
    try:
        ce = _import_sibling("readable-tech-docs", "check_essence")
        essence = json.loads(f.read_text(encoding="utf-8"))
        sb = set((doc.get("meta") or {}).get("summary_bids") or [])
        # check_essence は type summary のブロックを場所 summary として読む。meta.summary_bids のブロックをそれとして渡す。
        # {{article:N}} は記事へのリンクで主張ではないので、番号を数値の主張に数えないよう外して渡す
        body = json.loads(TOKEN_RX.sub("", json.dumps(doc.get("blocks") or [], ensure_ascii=False)))
        body = [dict(b, type="summary") if isinstance(b, dict) and b.get("bid") in sb else b for b in body]
        return ce.check(essence, {"meta": doc.get("meta") or {}, "body": body}, led, f.parent)
    except (ImportError, OSError, ValueError, KeyError, AttributeError, TypeError) as e:
        return ["%s を検査できない（../readable-tech-docs が要る）: %s" % (ESSENCE_NAME, e.__class__.__name__)]


# ------------------------------------------------------------ 記事の登録簿・本文の記事リンク・関連記事

HREF_RX = re.compile(r"""\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'<>=`]+))""", re.I)


def hrefs_in(s):
    """文字列の中の href の値（"・'・引用符なしの 3 つの書き方）。"""
    return [htmllib.unescape(a or b or c) for a, b, c in HREF_RX.findall(s)]
# 理由の下限。出典のある基準ではなく運用の値（移植元の運用と同じ）。「なし」「不要」のような空の理由を止めるため
RELATED_WAIVER_MIN_CHARS = 15
# 本文のリンクとして数えないブロック（導線・出典・用語解説・コード・逐語の部品）
_LINK_SKIP_TYPES = {"related_articles", "references", "glossary", "toc", "code", "include"}


def _all_strings(v):
    """ブロックの全部の文字列（欄を問わない）。見えない場所の {{article:N}} を見つけるため。"""
    if isinstance(v, str):
        yield v
    elif isinstance(v, list):
        for x in v:
            yield from _all_strings(x)
    elif isinstance(v, dict):
        for x in v.values():
            yield from _all_strings(x)


def _tokens_in(strings):
    return [int(m.group(1)) for s in strings for m in TOKEN_RX.finditer(s)]


def doc_tokens(doc):
    return _tokens_in(s for b in doc.get("blocks") or [] if isinstance(b, dict) for s in _all_strings(b))


def visible_tokens(b):
    """読み手に見える本文の文字の中の {{article:N}}（限定インラインの欄だけ。属性・リンクの中は validate_article が止める）。"""
    return _tokens_in(s for _, s in inline_fields(b) if isinstance(s, str))


def is_http(u):
    return isinstance(u, str) and urllib.parse.urlsplit(u.strip()).scheme.lower() in ("http", "https")


def _url_key(u):
    """URL の直書きの照合の鍵。scheme（http・https・scheme なしの //host は同じ扱い）と host の大小文字・既定のポート・
    末尾の /・fragment の差を無視する。"""
    p = urllib.parse.urlsplit(htmllib.unescape(str(u)).strip())
    sc = p.scheme.lower()
    web = sc in ("http", "https") or (not sc and p.netloc)
    try:
        port = p.port
    except ValueError:
        port = None
    host = (p.hostname or "") + (":%d" % port if port and not (web and port in (80, 443)) else "")
    return urllib.parse.urlunsplit(("https" if web else sc, host, p.path.rstrip("/"), p.query, ""))


def load_index(path, doc):
    """meta.articles_index の登録簿。(index か None, 問題)。登録簿を使わない記事は (None, [])。"""
    rel = (doc.get("meta") or {}).get("articles_index")
    if not rel:
        return None, []
    p = Path(path).resolve().parent / rel
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return None, ["記事の登録簿 %s を読めない: %s" % (rel, e.__class__.__name__)]
    if not isinstance(data, dict) or not isinstance(data.get("articles"), list):
        return None, ["記事の登録簿 %s に articles の配列が無い" % rel]
    arts, probs = {}, []
    for i, a in enumerate(data["articles"]):
        aid = a.get("id") if isinstance(a, dict) else None
        if not isinstance(aid, int) or isinstance(aid, bool):
            probs.append("登録簿の articles[%d]: id が整数でない" % i)
        elif aid in arts:
            probs.append("登録簿の id %d が重なる" % aid)
        else:
            arts[aid] = a
    sel = data.get("selection") or {}
    if not isinstance(sel, dict):
        probs.append("登録簿の selection が object でない")
        sel = {}
    probs += ["登録簿の selection: %s" % x for x in selection_problems(sel, partial=True)]
    urls = {}
    for aid, a in sorted(arts.items()):
        if isinstance(a.get("url"), str) and a["url"].strip():
            if not is_http(a["url"]):  # 出力は公開する記事なので、javascript: などの scheme を通さない
                probs.append("登録簿の id %d の url は http・https だけ" % aid)
            urls.setdefault(_url_key(a["url"]), aid)
    return ({"articles": arts, "selection": sel, "urls": urls} if not probs else None), probs


def article_ref(idx, aid):
    """{id, title, url, blurb}。登録簿に無い・url が空なら None。"""
    a = idx["articles"].get(aid)
    url = a.get("url") if a else None
    if not isinstance(url, str) or not url.strip():
        return None
    blurb = a.get("blurb")
    return {"id": aid, "title": str(a.get("title") or ""), "url": url.strip(), "blurb": blurb if isinstance(blurb, str) and blurb.strip() else None}


def select_related(idx, block, doc):
    """select auto の関連記事を選ぶ。(groups, trailing_links, 問題)。groups = [{kind, heading, items}]（空の群は出さない）。"""
    arts = idx["articles"]
    s = dict(idx["selection"])
    s.update({k: block[k] for k in SEL_KEYS if k in block})
    probs = selection_problems(s)
    sid = (doc.get("meta") or {}).get("self_id")
    if sid is not None and sid not in arts:
        probs.append("self_id %s が登録簿に無い" % sid)
        sid = None
    genre = arts[sid].get("genre") if sid is not None else None
    if block.get("genre") and genre and block["genre"] != genre:
        probs.append("genre %s が登録簿の自記事の genre %s と違う" % (block["genre"], genre))
    genre = genre or block.get("genre")
    if not genre:
        probs.append("自記事の genre が分からない（登録簿に載せて meta.self_id を書くか、ブロックに genre を書く）")
    if probs:
        return [], [], probs
    cands = [r for r in (article_ref(idx, i) for i in sorted(arts)) if r and r["id"] != sid]

    def pv(r):
        v = arts[r["id"]].get("pv")
        return v if isinstance(v, int) and not isinstance(v, bool) else 0

    def g(r):
        return arts[r["id"]].get("genre")
    by_pv = sorted(cands, key=lambda r: (-pv(r), r["id"]))
    by_id = {r["id"]: r for r in cands}
    pins = []
    for i in (arts[sid].get("pinned_related_ids") or []) if sid is not None else []:
        if i in by_id and by_id[i] not in pins:  # 無効な pin は無視して PV 順で埋める
            pins.append(by_id[i])
    related = pins[:s["related_max"]]
    related += [r for r in by_pv if g(r) == genre and r not in related][:s["related_max"] - len(related)]
    groups = [("related", s["related_heading"], related)]
    if s.get("popular_heading") is not None:
        rest = [r for r in by_pv if r not in related]
        popular = rest[:s["popular_max"]]
        gg = s.get("guarantee_genre")
        if gg is not None and not any(g(r) == gg for r in popular):
            extra = next((r for r in rest if g(r) == gg), None)
            if extra:
                popular.append(extra)
        lg = s.get("guarantee_latest_genre")
        if lg is not None:
            dated = [r for r in rest if g(r) == lg and isinstance(arts[r["id"]].get("date"), str) and arts[r["id"]]["date"]]
            recent = max(dated, key=lambda r: (arts[r["id"]]["date"], r["id"]), default=None)
            if recent and recent not in popular:
                popular.append(recent)
        groups.append(("popular", s["popular_heading"], popular))
    out = [{"kind": k, "heading": h, "items": items} for k, h, items in groups if items]
    al = s.get("all_link")
    return out, ([{"text": al["text"], "url": al["url"]}] if al else []), []


def token_problems(doc, idx):
    sid = (doc.get("meta") or {}).get("self_id")
    out = []
    for aid in sorted(set(doc_tokens(doc))):
        if article_ref(idx, aid) is None:
            out.append("{{article:%d}}: 登録簿に無いか url が空（公開前の記事にはリンクできない）" % aid)
        elif aid == sid:
            out.append("{{article:%d}}: 自記事へのリンク" % aid)
    return out


def related_problems(path, doc, led, idx=None):
    """登録簿を使う記事の誤り: 登録簿・{{article:N}}・関連記事の選定・本文の URL の直書き・（旗があれば）関連記事への本文リンク。
    形の検査（validate_article）を通った doc に使う。"""
    if not (doc.get("meta") or {}).get("articles_index"):
        return []
    if idx is None:
        idx, ip = load_index(path, doc)
        if ip:
            return ip
    errs = token_problems(doc, idx)
    blocks = [b for b in doc["blocks"] if b.get("type") == "related_articles"]
    cands = []
    for b in blocks:
        groups, _, p = select_related(idx, b, doc)
        errs += ["%s: %s" % (b.get("bid"), x) for x in p]
        cands += [it for grp in groups if grp["kind"] == "related" for it in grp["items"]]
    linked = set()
    for b in doc["blocks"]:
        if b.get("type") not in _LINK_SKIP_TYPES:
            linked |= set(visible_tokens(b))
        if b.get("type") in ("references", "related_articles"):  # 出典の URL と自動の一覧は直書きの対象の外
            continue
        for s in _all_strings(b):
            for h in hrefs_in(s):
                aid = idx["urls"].get(_url_key(h))
                if aid is not None:
                    errs.append("%s: 本文の %s は登録簿の id %d の記事。URL と題を書き写さず {{article:%d}} で書く" % (b.get("bid"), h, aid, aid))
    if not led or led.get("related_links_required") is not True:
        return errs
    if not blocks:
        return errs + ["related_articles が無い（台帳の related_links_required が true で meta.articles_index のある記事）"]
    hit = sorted({it["title"] for it in cands if it["id"] in linked})
    waiver = led.get("related_links_waiver")
    if waiver is not None:
        if not (isinstance(waiver, dict) and isinstance(waiver.get("reason"), str) and len(waiver["reason"].strip()) >= RELATED_WAIVER_MIN_CHARS):
            errs.append("台帳の related_links_waiver は {\"reason\": 理由（%d 字以上）} の形で書く" % RELATED_WAIVER_MIN_CHARS)
        elif hit:
            errs.append("台帳の related_links_waiver は要らない（本文に関連記事のリンクがある: %s）。消す" % " / ".join(hit))
    elif not hit:
        names = " / ".join(it["title"] for it in cands[:8]) or "（選ばれた記事が 0 件）"
        errs.append("関連記事に選ばれた記事が本文に 1 本もリンクされていない: %s。内容の合う段落に {{article:N}} を置く"
                    "（題材の合う記事が無い時は台帳の related_links_waiver に理由を書く）" % names)
    return errs


def gate_problems(path, doc, led, idx=None):
    """関門と記事リンクの誤り（表示の接頭辞つき）。形の検査を通った doc に使う。"""
    return ([ESSENCE_NOTE + " " + p for p in essence_problems(path, doc, led)]
            + [WRITING_NOTE + " " + p for p in writing_problems(doc, led)]
            + [RELATED_NOTE + " " + p for p in related_problems(path, doc, led, idx)])


# ------------------------------------------------------------ 生成

def strip_tags(s):
    return htmllib.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def ext_links(s):
    """http(s) のリンクに target / rel を付ける（決定的）。"""
    return re.sub(r'<a href="(https?://[^"]*)"((?: title="[^"]*")?)>', r'<a href="\1"\2 target="_blank" rel="noopener">', s)


def label(doc, key):
    return (doc["meta"].get("labels") or {}).get(key) or ART["label_defaults"][key]


def render_list(b, ind):
    tag = "ol" if b.get("ordered") else "ul"
    L = ["%s<%s>" % (ind, tag)]
    for it in b.get("items", []):
        if isinstance(it, dict):
            L.append("%s  <li>%s" % (ind, it.get("html", "")))
            if "list" in it:
                L += render_list(it["list"], ind + "    ")
            L.append("%s  </li>" % ind)
        else:
            L.append("%s  <li>%s</li>" % (ind, it))
    return L + ["%s</%s>" % (ind, tag)]


def toc_entries(doc):
    out = []
    for b in doc["blocks"]:
        if b["type"] == "heading" and b["level"] == 2 and b.get("id") and b.get("toc", True):
            out.append((b["id"], strip_tags(b["html"])))
        elif b["type"] == "glossary":
            out.append(("glossary", label(doc, "glossary")))
        elif b["type"] == "references":
            out.append(("references", label(doc, "references")))
        elif b["type"] == "related_articles":
            out.append(("related", label(doc, "related")))
    return out


def render_related(doc, selected):
    groups, links = selected
    L = ['<section class="related-articles">', '  <h2 id="related">%s</h2>' % label(doc, "related")]
    for g in groups:
        L += ["  <h3>%s</h3>" % htmllib.escape(g["heading"], quote=False), "  <ul>"]
        for it in g["items"]:
            blurb = "<br>" + htmllib.escape(it["blurb"], quote=False) if it["blurb"] else ""
            L.append('    <li><a href="%s">%s</a>%s</li>' % (htmllib.escape(it["url"]), htmllib.escape(it["title"], quote=False), blurb))
        L.append("  </ul>")
    if links:
        L.append("  <p>%s</p>" % " ".join('<a href="%s">%s</a>' % (htmllib.escape(x["url"]), htmllib.escape(x["text"], quote=False)) for x in links))
    return L + ["</section>"]


def render_block(b, doc, partials, year, selected=None):
    t = b["type"]
    if t == "related_articles":
        if selected is None:
            raise ValueError("related_articles %s: 登録簿から選んでいない" % b["bid"])
        return render_related(doc, selected)
    if t == "heading":
        idattr = ' id="%s"' % b["id"] if b.get("id") else ""
        return ["<h%d%s>%s</h%d>" % (b["level"], idattr, b["html"], b["level"])]
    if t == "p":
        return ["<p>%s</p>" % b["html"]]
    if t == "note":
        return ['<p class="note">%s</p>' % b["html"]]
    if t == "list":
        return render_list(b, "")
    if t == "table":
        L = ["<table>"]
        if b.get("caption"):
            L.append("  <caption>%s</caption>" % b["caption"])
        L += ["  <thead>", "    <tr>"] + ['      <th scope="col">%s</th>' % c for c in b["columns"]] + ["    </tr>", "  </thead>", "  <tbody>"]
        for row in b["rows"]:
            L.append("    <tr>")
            for j, cell in enumerate(row):
                L.append('      <th scope="row">%s</th>' % cell if b.get("row_header") and j == 0 else "      <td>%s</td>" % cell)
            L.append("    </tr>")
        return L + ["  </tbody>", "</table>"]
    if t == "quote":
        L = ["<blockquote>"] + ["  <p>%s</p>" % p for p in b["paragraphs"]]
        if b.get("cite"):
            L.append("  <footer>%s</footer>" % b["cite"])
        return L + ["</blockquote>"]
    if t == "code":
        return ['<pre><code class="language-%s">%s</code></pre>' % (b["language"], htmllib.escape(b["code"], quote=False))]
    if t == "qa":
        L = ['<dl class="qa">']
        for qa in b["items"]:
            L += ["  <dt>%s</dt>" % qa["q"], "  <dd>%s</dd>" % qa["a"]]
        return L + ["</dl>"]
    if t == "image":
        img = '<img src="%s" alt="%s">' % (htmllib.escape(b["src"]), htmllib.escape(b["alt"]))
        if b.get("caption"):
            return ["<figure>", "  " + img, "  <figcaption>%s</figcaption>" % b["caption"], "</figure>"]
        return [img]
    if t == "toc":
        L = ['<nav class="toc">', "  <h2>%s</h2>" % label(doc, "toc"), "  <ol>"]
        L += ['    <li><a href="#%s">%s</a></li>' % (a, htmllib.escape(x, quote=False)) for a, x in toc_entries(doc)]
        return L + ["  </ol>", "</nav>"]
    if t == "glossary":
        L = ['<h2 id="glossary">%s</h2>' % label(doc, "glossary"), '<dl class="glossary">']
        for n, tm in enumerate(b["terms"], 1):
            L += ['  <dt id="term-%d">%s</dt>' % (n, tm["term"]), "  <dd>%s</dd>" % tm["desc"]]
        return L + ["</dl>"]
    if t == "references":
        L = ['<h2 id="references">%s</h2>' % label(doc, "references"), "<ol>"]
        for it in b["items"]:
            L.append("  <li%s>%s</li>" % (' id="%s"' % it["id"] if it.get("id") else "", it["html"]))
        return L + ["</ol>"]
    if t == "include":
        if b["name"] not in partials:
            raise ValueError("include %s: partials に %s.html が無い" % (b["bid"], b["name"]))
        h = partials[b["name"]].rstrip("\n").replace(YEAR_TOKEN, str(year))
        if "{{" in h:
            raise ValueError("include %s: 置換されないプレースホルダが残る" % b["name"])
        return ["<!-- include:%s -->" % b["name"], h, "<!-- /include:%s -->" % b["name"]]
    if t == "raw_html":
        return [b["html"]]
    raise ValueError("未対応の type: %s" % t)


SKIP = {"a", "h1", "h2", "h3", "h4", "h5", "h6", "code", "pre", "th", "caption", "dt", "nav"}
TAG_RX = re.compile(r"(<!--.*?-->|<[^>]+>)", re.S)


def link_terms(html, terms):
    """用語解説より前の本文で、用語の全出現を #term-N へのリンクにする（長い語を優先。見出し・コード・既存リンク・include は除く）。"""
    if not terms:
        return html
    names = sorted(((tm, i + 1) for i, t in enumerate(terms) for tm in {strip_tags(t["term"])} if len(tm) >= 2), key=lambda x: -len(x[0]))
    mp = {n.casefold(): i for n, i in names}
    pats = []
    for n, _ in names:
        p = re.escape(n)
        if re.match(r"\w", n[0], re.A):
            p = r"(?<![A-Za-z0-9])" + p
        if re.match(r"\w", n[-1], re.A):
            p += r"(?![A-Za-z0-9])"
        pats.append(p)
    rx = re.compile("|".join(pats), re.I)
    end = html.find('<h2 id="glossary">')
    head, tail = (html[:end], html[end:]) if end >= 0 else (html, "")
    out, depth, in_inc = [], {}, 0
    for tok in TAG_RX.split(head):
        if not tok:
            continue
        if tok.startswith("<!--"):
            in_inc += 1 if tok.startswith("<!-- include:") else (-1 if tok.startswith("<!-- /include:") else 0)
            out.append(tok)
        elif tok.startswith("<"):
            m = re.match(r"</?\s*([A-Za-z0-9]+)", tok)
            n = m.group(1).lower() if m else ""
            if n in SKIP and not tok.endswith("/>"):
                depth[n] = depth.get(n, 0) + (-1 if tok.startswith("</") else 1)
            out.append(tok)
        elif in_inc or any(v > 0 for v in depth.values()):
            out.append(tok)
        else:
            out.append(rx.sub(lambda m: '<a class="term" href="#term-%d">%s</a>' % (mp[m.group(0).casefold()], m.group(0)), tok))
    return "".join(out) + tail


PAGE_CSS = ("body{font-family:system-ui,sans-serif;line-height:1.7;max-width:46rem;margin:2rem auto;padding:0 1rem;color:#1f2328;background:#fff}"
            "table{border-collapse:collapse}th,td{border:1px solid #d0d7de;padding:.4rem .6rem;text-align:left}"
            ".note{font-size:.9em;color:#57606a;border-left:3px solid #d0d7de;padding-left:.8rem}"
            "pre{background:#f6f8fa;padding:.8rem;overflow:auto}a.term{text-decoration:underline dotted}")


def load_partials(article_path, doc):
    d = Path(article_path).resolve().parent / doc["meta"].get("partials_dir", "partials")
    return {p.stem: p.read_text(encoding="utf-8") for p in sorted(d.glob("*.html"))} if d.is_dir() else {}


def render_doc(doc, partials, year, index=None):
    """(HTML, 問題)。{{article:N}} か related_articles がある記事は index（load_index の登録簿）が要る。"""
    probs = validate_article(doc)
    if probs:
        return None, probs
    uses_index = bool(doc_tokens(doc)) or any(b["type"] == "related_articles" for b in doc["blocks"])
    if uses_index and index is None:
        return None, ["記事の登録簿（meta.articles_index）を読み込んでいない"]
    selected = {}
    if uses_index:
        probs = token_problems(doc, index)
        for b in doc["blocks"]:
            if b["type"] == "related_articles":
                groups, links, p = select_related(index, b, doc)
                probs += ["%s: %s" % (b["bid"], x) for x in p]
                selected[b["bid"]] = (groups, links)
        if probs:
            return None, probs
    def link(m):
        r = article_ref(index, int(m.group(1)))
        if r is None:  # token_problems が先に止める。残れば final_checks が {{ を止める
            return m.group(0)
        return '<a href="%s">%s</a>' % (htmllib.escape(r["url"]), htmllib.escape(r["title"], quote=False))
    try:
        body = []
        for b in doc["blocks"]:
            lines = render_block(b, doc, partials, year, selected.get(b["bid"]))
            # 置ける場所の外（コード・属性・部品など）の {{article:N}} は validate_article と部品の読み込みが先に止める
            if uses_index:
                lines = [TOKEN_RX.sub(link, x) for x in lines]
            body += lines
    except ValueError as e:
        return None, [str(e)]
    html = ext_links("\n".join(body) + "\n")
    if doc["meta"].get("glossary_links", True):
        terms = next((b["terms"] for b in doc["blocks"] if b["type"] == "glossary"), [])
        html = link_terms(html, terms)
    if doc["meta"].get("template", "fragment") == "page":
        html = ('<!doctype html>\n<html lang="%s">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n'
                "<title>%s</title>\n<style>%s</style>\n</head>\n<body>\n<article>\n<h1>%s</h1>\n%s</article>\n</body>\n</html>\n") % (
            doc["meta"].get("lang", "ja"), htmllib.escape(doc["meta"]["title"]), PAGE_CSS, htmllib.escape(doc["meta"]["title"]), html)
    return html, final_checks(html)


def final_checks(html):
    out = []
    if EMOJI_RX.search(html):
        out.append("絵文字・記号アイコンを検出")
    ids = set(re.findall(r'\sid="([^"]+)"', html))
    for a in sorted(set(re.findall(r'href="#([^"]+)"', html))):
        if a not in ids:
            out.append("アンカー #%s の行き先が無い" % a)
    if "{{" in html:
        out.append("置換されないプレースホルダが残っている")
    return out


def normalize(html):
    s = re.sub(r"\s+", " ", html)
    s = re.sub(r"\s*(</?(?:div|p|ul|ol|li|table|thead|tbody|tr|th|td|caption|h[1-6]|blockquote|pre|nav|dl|dt|dd|figure|figcaption|footer|header|section|article)(?:\s[^>]*)?>)\s*", r"\1", s, flags=re.I)
    return s.strip()


# ------------------------------------------------------------ CLI

def opt(argv, name):
    if name in argv:
        i = argv.index(name)
        if i + 1 < len(argv):
            return argv[i + 1]
        raise SystemExit(2)
    return None


def fail(probs):
    for p in probs:
        print("NG:", p, file=sys.stderr)
    return 1


def main(argv):
    setup_stdio()
    cmds = ("check", "render", "verify", "compare", "init-ledger")
    if len(argv) < 3 or argv[1] not in cmds:
        print(__doc__)
        return 2
    cmd, path = argv[1], argv[2]
    if cmd == "compare":
        if len(argv) < 4:
            print(__doc__)
            return 2
        a, b = (normalize(Path(p).read_text(encoding="utf-8")) for p in (path, argv[3]))
        if a == b:
            print("一致（空白差を除く）")
            return 0
        i = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
        print("不一致（正規化後 %d 文字目）\n  A: %s\n  B: %s" % (i, a[max(0, i - 60):i + 80], b[max(0, i - 60):i + 80]))
        return 1
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    lp = ledger_path(path)
    led = json.loads(lp.read_text(encoding="utf-8")) if lp.is_file() else None
    probs = validate_article(doc)
    out_default = Path(path).resolve().parent / (doc.get("meta") or {}).get("output", "")
    if cmd == "init-ledger":
        if led is not None:
            return fail(["%s は既にある" % LED["file_name"]])
        if probs:
            return fail(probs)
        if out_default.is_file():
            return fail(["%s が既にある記事には init-ledger を使わない（台帳を作り直してゲートを避けられないように）" % out_default.name])
        write_json(lp, new_ledger(doc))
        print("作成 %s（関門: %s。essence.json を記事フォルダに置く）" % (lp.name, ", ".join(LEDGER_GATES)))
        return 0
    idx, iprobs = load_index(path, doc) if not probs else (None, [])
    if cmd == "check":
        if not probs:
            probs += validate_ledger(led, doc)
            probs += [RELATED_NOTE + " " + p for p in iprobs] if iprobs else gate_problems(path, doc, led, idx)
        if probs:
            return fail(probs)
        print("OK（raw_html %d 個）" % sum(1 for b in doc["blocks"] if b["type"] == "raw_html"))
        return 0
    if iprobs:
        return fail([RELATED_NOTE + " " + p for p in iprobs])
    y = opt(argv, "--year")
    year = int(y) if y else datetime.date.today().year
    if cmd == "verify" and not y and led:
        year = next((r["year"] for r in reversed(led.get("renders", [])) if r.get("year")), year)
    if cmd == "render":
        if probs:
            return fail(probs)
        gate = validate_ledger(led, doc)
        if gate:
            return fail(["台帳: " + g for g in gate] + ["全件を applied か理由つき rejected にしてから render する"])
        gate = gate_problems(path, doc, led, idx)
        if gate:
            return fail(gate + ["関門の指摘を直してから render する（直さない文章の指摘は台帳の writing_waivers に rule・contains・reason を書く）"])
    html, probs = render_doc(doc, load_partials(path, doc), year, idx)
    if probs:
        return fail(probs)
    if cmd == "verify":
        target = Path(opt(argv, "--html") or out_default)
        cur = target.read_text(encoding="utf-8") if target.is_file() else None
        if cur == html:
            print("一致: %s は article.json から生成したものと同じ" % target.name)
            gate = gate_problems(path, doc, led, idx)
            return fail(gate) if gate else 0
        return fail(["不一致: %s（手編集か、article.json 更新後の未再生成。差分は compare で確認）" % target.name])
    out = Path(opt(argv, "--out") or out_default)
    out.write_text(html, encoding="utf-8", newline="\n")
    if out.resolve() == out_default.resolve():
        raw = Path(path).read_bytes().replace(b"\r\n", b"\n")
        led.setdefault("renders", []).append({
            "at": now_iso(), "kind": "render", "year": year, "json_sha256": hashlib.sha256(raw).hexdigest(),
            "output": out.name, "block_hashes": block_hashes(doc),
            "fixes": [f["id"] for f in led.get("fixes", []) if f.get("status") in ("applied", "rejected")],
            "gates": [g for g in LEDGER_GATES if led.get(g) is True]})
        write_json(lp, led)
    print("生成 %s: %d 文字" % (out.name, len(html)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
