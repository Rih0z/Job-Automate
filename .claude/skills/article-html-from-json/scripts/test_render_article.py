#!/usr/bin/env python3
"""render_article.py の試験（標準ライブラリ unittest。一時ディレクトリの合成データだけを使う）。

実行: python -X utf8 -B .claude/skills/article-html-from-json/scripts/test_render_article.py
"""
import copy
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import render_article as R  # noqa: E402

EXAMPLES = HERE.parent / "examples"


def doc():
    return {
        "schema": "article-json/v1",
        "meta": {"title": "試験の記事", "output": "out.html"},
        "blocks": [
            {"bid": "a", "type": "p", "html": "前置き。ワークフローを使う。"},
            {"bid": "toc", "type": "toc"},
            {"bid": "h1", "type": "heading", "level": 2, "id": "one", "html": "一つ目"},
            {"bid": "h1s", "type": "heading", "level": 3, "id": "one-a", "html": "小見出し"},
            {"bid": "p1", "type": "p", "html": '本文の<a href="https://example.com/x">外部リンク</a>と<code>ワークフロー</code>。'},
            {"bid": "t1", "type": "table", "columns": ["名前", "値"], "rows": [["ワークフロー", "ワークフロー"]], "row_header": True},
            {"bid": "h2", "type": "heading", "level": 2, "id": "hidden", "html": "目次に出さない", "toc": False},
            {"bid": "g", "type": "glossary", "terms": [{"term": "ワークフロー", "desc": "手順のつながり"}]},
            {"bid": "r", "type": "references", "items": [{"id": "ref-1", "html": "資料"}]},
            {"bid": "inc", "type": "include", "name": "footer"},
        ],
    }


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "partials").mkdir()
        (self.dir / "partials" / "footer.html").write_text("<footer>\n  <p>&copy; {{YEAR}} 例 ワークフロー</p>\n</footer>\n", encoding="utf-8")
        self.path = self.dir / "article.json"

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, d, ledger="new", with_essence=True):
        """記事と台帳を置く。新しい台帳は本質の関門を持つので、既定で合格する essence.json も置く。"""
        R.write_json(self.path, d)
        if with_essence:
            (self.dir / "essence.json").write_text(json.dumps(essence(), ensure_ascii=False), encoding="utf-8")
        lp = self.dir / "fix-ledger.json"
        if ledger == "new":
            R.write_json(lp, R.new_ledger(d))
        elif ledger is None:
            if lp.exists():
                lp.unlink()
        else:
            R.write_json(lp, ledger)

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = R.main(["render_article.py"] + [str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def render(self, d, year=2040):
        return R.render_doc(d, R.load_partials(self.path, d), year)


class TestRender(Base):
    def test_deterministic_and_formats(self):
        h1, p1 = self.render(doc())
        h2, _ = self.render(doc())
        self.assertEqual(p1, [])
        self.assertEqual(h1, h2)
        self.assertIn('<th scope="row">ワークフロー</th>', h1)  # 見出しセルはリンクにしない
        self.assertIn('<td><a class="term" href="#term-1">ワークフロー</a></td>', h1)
        self.assertIn('<a href="https://example.com/x" target="_blank" rel="noopener">外部リンク</a>', h1)
        self.assertIn("<code>ワークフロー</code>", h1)  # コードはリンクにしない
        self.assertIn("&copy; 2040 例 ワークフロー", h1)  # include は逐語（リンクにしない）
        self.assertIn('<dt id="term-1">ワークフロー</dt>', h1)

    def test_toc(self):
        h, _ = self.render(doc())
        toc = h[h.index('<nav class="toc">'):h.index("</nav>")]
        self.assertEqual([x for x in ("#one", "#glossary", "#references") if x in toc], ["#one", "#glossary", "#references"])
        self.assertNotIn("#one-a", toc)
        self.assertNotIn("#hidden", toc)

    def test_page_template(self):
        d = doc()
        d["meta"]["template"] = "page"
        h, p = self.render(d)
        self.assertEqual(p, [])
        self.assertTrue(h.startswith("<!doctype html>"))
        self.assertIn("<title>試験の記事</title>", h)

    def test_link_schemes(self):
        bad = ("javascript:alert(1)", "JavaScript:x", "data:text/html,x", "vbscript:x",
               "java&#x09;script:alert(1)", "jav&#x0A;ascript:x", "java&#x0D;script:x", "java\tscript:x",
               "&#x01; javascript:x", " javascript:x")  # ブラウザはタブ・改行を除き、前後の制御文字と空白を落としてから scheme を読む
        for href in bad:
            d = doc()
            d["blocks"][0]["html"] = '<a href="%s">x</a>' % href
            self.assertTrue(any("href" in p for p in R.validate_article(d)), href)
        for href in ("https://a.example/", "http://a.example/", "mailto:a@example.com", "#one", "other.html", "../x/y.html"):
            d = doc()
            d["blocks"][0]["html"] = '<a href="%s">x</a>' % href
            self.assertFalse(any("href" in p for p in R.validate_article(d)), href)

    def test_raw_html_event_handlers_and_schemes(self):
        for h in ('<img src="a.png" onerror="alert(1)">', '<a href="java&#x09;script:x">x</a>', '<div ONCLICK="x">y</div>',
                  '<iframe src="javascript:x"></iframe>', '<img src="data:text/html,x">',
                  '<![CDATA[x><img src=x onerror=alert(1)>]]>', '<!DOCTYPE x>', '<?x y?>',
                  '<iframe srcdoc="&lt;script&gt;alert(1)&lt;/script&gt;"></iframe>', '<img srcset="javascript:x 1x">',
                  '<svg><a><animate attributeName="href" values="javascript:x"/></a></svg>',
                  '<meta http-equiv="refresh" content="0;url=javascript:x">', '<embed src="data:image/svg+xml,x">',
                  '<object data="x.svg"></object>', '<base href="https://a.example/">', '<form action="https://a.example/"></form>',
                  # Python とブラウザで読み方が違う書き方（コメントの閉じ方・中身を文字として読む要素・svg の style・閉じていないタグ）
                  '<!--><img src=x onerror=alert(1)>-->', '<!---><img src=x onerror=alert(1)>-->',
                  '<!-- --!><img src=x onerror=alert(1)>-->',
                  '<noscript><p title="</noscript><img src=x onerror=alert(1)>"></p></noscript>',
                  '<xmp><p title="</xmp><img src=x onerror=alert(1)>"></p></xmp>', '<textarea>x</textarea>',
                  '<title>x</title>', '<noembed>x</noembed>', '<noframes>x</noframes>', '<plaintext>x',
                  '<svg><style><img src=x onerror=alert(1)></style></svg>', '<math><style>x</style></math>',
                  '<img src=x onerror=alert(1)//', '<div>x</div><img src="a.png" alt="a"'):
            d = doc()
            d["blocks"].insert(1, {"bid": "raw", "type": "raw_html", "html": h})
            self.assertTrue(any("raw_html" in p for p in R.validate_article(d)), h)

    def test_markup_must_follow_the_strict_syntax(self):
        # Python の \s は NBSP・全角空白・\x0b・\x1c も空白と読むが、ブラウザは空白と読まない。終了タグの属性も読み方が違う
        for ws in (" ", "\x0b", "　", "\x1c"):
            a = '<a href="https://example.com" title=%s"x><img src=x onerror=alert(1)>">t</a>' % ws
            d = doc()
            d["blocks"][0]["html"] = a
            self.assertTrue(R.validate_article(d), repr(ws))
            d = doc()
            d["blocks"].insert(1, {"bid": "raw", "type": "raw_html", "html": "<div>%s</div>" % a})
            self.assertTrue(any("raw_html" in p for p in R.validate_article(d)), repr(ws))
        for h in ("<style></style foo><img src=x onerror=alert(2)>", "<style></style/><img src=x onerror=alert(2)>",
                  # 閉じタグの交差（ブラウザは foreign の中の合わない閉じタグを無視し、svg・math は開いたまま）
                  "<svg></math><style><img src=x onerror=alert(1)></style></svg>",
                  "<math></svg><style><img src=x onerror=alert(1)></style></math>",
                  "<svg></svg></svg><style>x</style>",
                  # Python は style の中身を常に文字として読むが、ブラウザは文脈（svg・math・select など）でタグとして読む
                  "<style>a > b { color: red }</style>", "<select><style><select><img src=x onerror=alert(1)></style>",
                  "<select><style><input onfocus=alert(1) autofocus></style></select>",
                  "<select><style></select><img src=x onerror=alert(1)></style>",
                  "<div></div x>", "<div title=a b>x</div>"):
            d = doc()
            d["blocks"].insert(1, {"bid": "raw", "type": "raw_html", "html": h})
            self.assertTrue(any("raw_html" in p for p in R.validate_article(d)), h)
        for first in ("<svg>", "<math>", '<svg viewBox="0 0 2 2"></svg>', "<select>"):  # ブロックをまたいで開いたままの svg・math
            d = doc()
            d["blocks"].insert(1, {"bid": "raw1", "type": "raw_html", "html": first})
            d["blocks"].insert(3, {"bid": "raw2", "type": "raw_html", "html": "<style><img src=x onerror=alert(1)></style>"})
            self.assertTrue(any("style" in p for p in R.validate_article(d)), first)
        for h in ('<div class="a b" data-x=\'1\' hidden>x y　z</div>', '<p>a &gt; b</p>\n<br/>',
                  '<svg viewBox="0 0 2 2"><rect width="1" height="1"/></svg>'):
            d = doc()
            d["blocks"].insert(1, {"bid": "raw", "type": "raw_html", "html": h})
            self.assertEqual(R.validate_article(d), [], h)

    def test_angle_brackets_in_attribute_values_stop(self):
        # 用語リンクなどの後処理は < … > でタグを分けるので、属性の値の < > は後処理で値から抜け出す口になる
        for h in ('<span lang="x> TERMX <img src=x onerror=alert(3)>">t</span>', "<span lang='a>b'>t</span>",
                  '<a href="https://a.example/" title="a<b">t</a>'):
            d = doc()
            d["blocks"][0]["html"] = h
            self.assertTrue(R.validate_article(d), h)
        h = '<span title="> TERMX <img src=x onerror=alert(2)>">t</span>'
        d = doc()
        d["blocks"].insert(1, {"bid": "raw", "type": "raw_html", "html": h})
        self.assertTrue(any("raw_html" in p for p in R.validate_article(d)), h)

    def test_unescaped_output_fields_are_checked(self):
        d = doc()
        d["meta"]["lang"] = 'ja"><img src=x onerror=alert(4)>'
        self.assertTrue(any("lang" in p for p in R.validate_article(d)))
        d = doc()
        d["meta"]["labels"] = {"references": '<img src=x onerror=alert(5)>'}
        self.assertTrue(R.validate_article(d))
        d = doc()
        d["blocks"].append({"bid": "refs9", "type": "references", "items": [{"id": 'r1" onmouseover="alert(3)', "html": "x"}]})
        self.assertTrue(any("id" in p for p in R.validate_article(d)))
        d = doc()
        d["meta"]["lang"] = "en-US"
        d["meta"]["labels"] = {"references": "出典 &amp; 参考"}
        self.assertEqual(R.validate_article(d), [])

    def test_markup_declarations_in_inline_html_stop(self):
        # Python の HTMLParser は CDATA の節を読み飛ばすが、ブラウザは最初の > で閉じた注釈として読み、残りをタグにする
        for h in ("本文<![CDATA[x><img src=x onerror=alert(1)>]]>", "本文<!DOCTYPE x>", "本文<?x y?>", "x<![CDATA[{{article:3}}]]>",
                  "x<img src=x onerror=alert(1)//", "x <b>y</b> <i"):  # 閉じていないタグは Python では文字、ブラウザではタグ
            d = doc()
            d["blocks"][0]["html"] = h
            self.assertTrue(R.validate_article(d), h)
        d = doc()
        d["blocks"][0]["html"] = "a &lt; b、c &gt; d"
        self.assertEqual(R.validate_article(d), [])
        for h in ('<div class="box"><a href="https://a.example/">x</a></div>', '<img src="data:image/png;base64,AAAA" alt="図">',
                  '<img src="figs/a.png" alt="図">', '<!-- 説明のコメント --><p>a &lt; b</p>'):
            d = doc()
            d["blocks"].insert(1, {"bid": "raw", "type": "raw_html", "html": h})
            self.assertEqual(R.validate_article(d), [], h)

    def test_validation_failures(self):
        cases = [
            (lambda d: d["blocks"][0].update(html="<div>x</div>"), "許可外のタグ"),
            (lambda d: d["blocks"][0].update(html='<a href="#x" onclick="y">x</a>'), "許可外の属性"),
            (lambda d: d["blocks"][0].update(html="<strong>x"), "閉じていない"),
            (lambda d: d["blocks"][0].update(html="ok ✅"), "絵文字"),
            (lambda d: d["blocks"][0].pop("bid"), "bid"),
            (lambda d: d["blocks"][1].update(bid="a"), "bid の重複"),
            (lambda d: d["blocks"][5]["rows"].append(["1"]), "列数"),
            (lambda d: d["blocks"].append({"bid": "x", "type": "toc"}), "toc は 1 つまで"),
            (lambda d: d["blocks"].append({"bid": "y", "type": "nope"}), "不明な type"),
            (lambda d: d["blocks"].insert(0, d["blocks"].pop(8)), "references より前"),
        ]
        for mutate, msg in cases:
            d = doc()
            mutate(d)
            probs = R.validate_article(d)
            self.assertTrue(any(msg in p for p in probs), (msg, probs))

    def test_include_before_glossary_is_not_linked(self):
        d = doc()
        d["blocks"].insert(0, {"bid": "top", "type": "include", "name": "footer"})
        d["blocks"].pop()
        h, p = self.render(d)
        self.assertEqual(p, [])
        self.assertIn("&copy; 2040 例 ワークフロー</p>", h)
        self.assertIn('前置き。<a class="term" href="#term-1">ワークフロー</a>', h)

    def test_include_failures(self):
        d = doc()
        d["blocks"][-1]["name"] = "missing"
        h, p = self.render(d)
        self.assertIsNone(h)
        self.assertTrue(any("missing.html が無い" in x for x in p), p)
        (self.dir / "partials" / "bad.html").write_text("<p>{{NAME}}</p>", encoding="utf-8")
        d["blocks"][-1]["name"] = "bad"
        h, p = self.render(d)
        self.assertTrue(any("プレースホルダ" in x for x in p), p)

    def test_anchor_check(self):
        d = doc()
        d["blocks"][0]["html"] = '<a href="#nowhere">x</a>'
        h, p = self.render(d)
        self.assertTrue(any("#nowhere" in x for x in p), p)


class TestLedger(Base):
    def fix(self, **kw):
        f = {"id": "F-001", "received": "2040-01-01", "request": "直して", "status": "applied", "targets": ["p1"],
             "change": "文言", "applied": "2040-01-01", "source_sync": "done"}
        f.update(kw)
        return f

    def test_gate_conditions(self):
        d = doc()
        base = R.new_ledger(d, kind="baseline")
        cases = [({"status": "open"}, "open"), ({"source_sync": "pending"}, "source_sync"), ({"targets": []}, "targets"),
                 ({"status": "rejected"}, "reason"), ({"targets": ["zz"]}, "存在しない bid"), ({}, "変わっていない"),
                 ({"request": ""}, "request")]
        for kw, msg in cases:
            led = copy.deepcopy(base)
            led["fixes"] = [self.fix(**kw)]
            self.assertTrue(any(msg in p for p in R.validate_ledger(led, d)), (msg, R.validate_ledger(led, d)))
        self.assertTrue(any("無い" in p for p in R.validate_ledger(None, d)))

    def test_skill_reflection_required_on_new_ledgers(self):
        d = doc()
        led = R.new_ledger(d)
        self.assertTrue(led["skill_reflection_required"])
        led["renders"][0]["kind"] = "baseline"
        d["blocks"][4]["html"] = "直した本文。"
        led["fixes"] = [self.fix()]
        self.assertTrue(any("skill_reflection" in p for p in R.validate_ledger(led, d)))
        led["fixes"] = [self.fix(skill_reflection="  ")]
        self.assertTrue(any("skill_reflection" in p for p in R.validate_ledger(led, d)))  # 空白だけは不可
        led["fixes"] = [self.fix(skill_reflection="stop-ai-slop-jp SKILL.md 規則 23 (EN-01)")]
        self.assertFalse(any("skill_reflection" in p for p in R.validate_ledger(led, d)))
        led["fixes"] = [self.fix()]
        led["renders"][0]["fixes"] = ["F-001"]  # 生成済みの指摘には求めない
        self.assertFalse(any("skill_reflection" in p for p in R.validate_ledger(led, d)))
        self.assertNotIn("skill_reflection_required", R.new_ledger(d, kind="baseline"))

    def test_render_with_applied_fix_and_record(self):
        d = doc()
        led = R.new_ledger(d, kind="baseline")
        d["blocks"][4]["html"] = "直した本文。"
        led["fixes"] = [self.fix(), {"id": "F-002", "received": "2040-01-01", "request": "消して", "status": "rejected", "reason": "要る"}]
        self.put(d, led)
        code, _, err = self.cli("render", self.path, "--year", 2040)
        self.assertEqual(code, 0, err)
        rec = json.loads((self.dir / "fix-ledger.json").read_text(encoding="utf-8"))["renders"][-1]
        self.assertEqual((rec["year"], rec["fixes"]), (2040, ["F-001", "F-002"]))
        self.assertIn("直した本文", (self.dir / "out.html").read_text(encoding="utf-8"))
        self.assertEqual(self.cli("render", self.path, "--year", 2040)[0], 0)  # 記録済みの指摘は再検査しない

    def test_missing_ledger_and_open_block_render(self):
        self.put(doc(), ledger=None)
        code, _, err = self.cli("render", self.path)
        self.assertEqual(code, 1)
        self.assertIn("台帳", err)
        led = R.new_ledger(doc())
        led["fixes"] = [self.fix(status="open")]
        self.put(doc(), led)
        self.assertEqual(self.cli("render", self.path)[0], 1)
        self.assertFalse((self.dir / "out.html").exists())

    def test_init_ledger_refused_when_output_exists(self):
        self.put(doc())
        self.assertEqual(self.cli("render", self.path, "--year", 2040)[0], 0)
        (self.dir / "fix-ledger.json").unlink()
        code, _, err = self.cli("init-ledger", self.path)
        self.assertEqual(code, 1)
        self.assertIn("init-ledger を使わない", err)

    def test_unrecorded_change_blocks_render(self):
        d = doc()
        self.put(d)
        self.assertEqual(self.cli("render", self.path, "--year", 2040)[0], 0)  # draft は照合しない
        led = json.loads((self.dir / "fix-ledger.json").read_text(encoding="utf-8"))
        d["blocks"][0]["html"] = "台帳に書かずに変えた。"
        self.put(d, led)
        code, _, err = self.cli("render", self.path, "--year", 2040)
        self.assertEqual(code, 1)
        self.assertIn("紐づかない変更", err)

    def test_preview_out_does_not_record(self):
        self.put(doc())
        self.assertEqual(self.cli("render", self.path, "--out", self.dir / "preview.html")[0], 0)
        self.assertEqual(len(json.loads((self.dir / "fix-ledger.json").read_text(encoding="utf-8"))["renders"]), 1)


class TestVerifyCompareExamples(Base):
    def test_verify_detects_hand_edit(self):
        self.put(doc())
        self.assertEqual(self.cli("render", self.path, "--year", 2040)[0], 0)
        self.assertEqual(self.cli("verify", self.path)[0], 0)  # 記録の年を使う
        p = self.dir / "out.html"
        p.write_text(p.read_text(encoding="utf-8").replace("前置き。", "前置き!"), encoding="utf-8", newline="\n")
        code, _, err = self.cli("verify", self.path)
        self.assertEqual(code, 1)
        self.assertIn("不一致", err)

    def test_compare_whitespace_only(self):
        h, _ = self.render(doc())
        a, b = self.dir / "a.html", self.dir / "b.html"
        a.write_text(h, encoding="utf-8")
        b.write_text(h.replace("\n  <li>", "\n<li>"), encoding="utf-8")
        self.assertEqual(self.cli("compare", a, b)[0], 0)
        b.write_text(h.replace("前置き。", "前置き!"), encoding="utf-8")
        self.assertEqual(self.cli("compare", a, b)[0], 1)

    def test_bundled_example_passes_check_and_renders(self):
        work = self.dir / "ex"
        shutil.copytree(EXAMPLES, work)
        self.assertEqual(self.cli("check", work / "article.example.json")[0], 0)
        code, _, err = self.cli("render", work / "article.example.json", "--year", 2040, "--out", work / "preview.html")
        self.assertEqual(code, 0, err)

    def test_bundled_examples_check_render_verify(self):
        """旗の無い既存の見本（互換）と、関門の旗・登録簿・本質を持つ見本の両方で check → render → verify が通る。"""
        work = self.dir / "ex"
        shutil.copytree(EXAMPLES, work)
        for art in (work / "article.example.json", work / "series" / "article.json"):
            for cmd in ("check", "render", "verify"):
                code, out, err = self.cli(cmd, art, "--year", 2040)
                self.assertEqual(code, 0, (art.name, cmd, out, err))
        series = json.loads((work / "series" / "fix-ledger.json").read_text(encoding="utf-8"))
        self.assertEqual(R.recorded_gates(series), sorted(R.LEDGER_GATES))  # 見本は新しい台帳（旗を全部持つ）
        html = (work / "series" / json.loads((work / "series" / "article.json").read_text(encoding="utf-8"))["meta"]["output"]).read_text(encoding="utf-8")
        self.assertIn('class="related-articles"', html)
        self.assertNotIn("{{", html)


# ---------------------------------------------------------------- 関門の旗（台帳）

EN01 = "確かめました。解析しました。使いました。"  # EN-01（同じ文末が 3 文続く）に当たる


class TestGateFlags(Base):
    def test_new_ledger_sets_and_records_all_gates(self):
        led = R.new_ledger(doc())
        for g in R.LEDGER_GATES:
            self.assertIs(led[g], True, g)
        self.assertEqual(led["renders"][0]["gates"], list(R.LEDGER_GATES))
        base = R.new_ledger(doc(), kind="baseline")
        self.assertFalse(any(g in base for g in R.LEDGER_GATES))
        self.assertNotIn("gates", base["renders"][0])

    def test_recorded_flag_cannot_be_removed(self):
        d = doc()
        self.assertFalse(any("関門の旗" in p for p in R.validate_ledger(R.new_ledger(d), d)))
        for flag in R.LEDGER_GATES:
            led = R.new_ledger(d)
            led[flag] = False
            self.assertTrue(any(flag in p and "関門の旗" in p for p in R.validate_ledger(led, d)), flag)
            led["renders"][0]["kind"] = "baseline"  # kind を書き換えても記録の gates で止まる
            self.assertTrue(any(flag in p for p in R.validate_ledger(led, d)), flag)
            led["renders"].append({"at": "x", "kind": "render", "block_hashes": {}, "fixes": [], "gates": list(R.LEDGER_GATES)})
            led["renders"][0].pop("gates")  # 最初の記録を消しても後の記録から分かる
            self.assertTrue(any(flag in p for p in R.validate_ledger(led, d)), flag)

    def test_ledger_without_flags_or_record_is_not_gated(self):
        """旗も gates の記録も無い台帳（前の版の init-ledger で作った台帳）には、作った日に関わらず新しい関門を課さない。"""
        d = doc()
        led = R.new_ledger(d)
        for g in R.LEDGER_GATES:
            if g != "skill_reflection_required":
                led.pop(g)
        led["renders"][0].pop("gates")
        self.assertFalse(any("関門の旗" in p for p in R.validate_ledger(led, d)))
        self.assertEqual(R.writing_problems(dict(d, blocks=[{"bid": "a", "type": "p", "html": EN01}]), led), [])
        self.assertEqual(R.essence_problems(self.path, d, led), [])

    def test_render_records_gates(self):
        self.put(doc())
        code, _, err = self.cli("render", self.path, "--year", 2040)
        self.assertEqual(code, 0, err)
        led = json.loads((self.dir / "fix-ledger.json").read_text(encoding="utf-8"))
        self.assertEqual(led["renders"][-1]["gates"], list(R.LEDGER_GATES))
        led["renders"][0].pop("gates")
        led["writing_gate"] = False
        self.assertTrue(any("writing_gate" in p for p in R.validate_ledger(led, doc())))


# ---------------------------------------------------------------- 文章の関門（stop-ai-slop-jp の check_concision）

class TestWritingGate(Base):
    def test_blocks_until_fixed_or_waived(self):
        d = doc()
        d["blocks"][4]["html"] = EN01
        led = R.new_ledger(d)
        self.assertTrue(any(p.startswith("EN-01") for p in R.writing_problems(d, led)))
        for bad in ({"rule": "EN-01", "contains": "使いました", "reason": "x"},         # 短すぎる
                    {"rule": "EN-01", "contains": "使いました…」(過去", "reason": " "},  # 理由が無い
                    {"rule": "EN-01", "contains": "た", "reason": "x"},                  # 短すぎる
                    {"rule": "E", "contains": "使いました…」(過去", "reason": "x"},      # rule は完全一致
                    {"rule": "EN-01", "contains": "存在しない文ですよね", "reason": "x"},  # 当たらない
                    "EN-01"):                                                           # 形が違う
            led["writing_waivers"] = [bad]
            probs = R.writing_problems(d, led)
            self.assertTrue(any(p.startswith("EN-01") for p in probs), bad)
            self.assertTrue(any("writing_waivers" in p for p in probs), bad)
        led["writing_waivers"] = [{"rule": "EN-01", "contains": "使いました…」(過去", "reason": "引用した原文のまま"}]
        self.assertEqual(R.writing_problems(d, led), [])
        d2 = copy.deepcopy(d)
        d2["blocks"].insert(5, {"bid": "dup", "type": "p", "html": EN01})
        probs = R.writing_problems(d2, led)  # 同じ断片が 2 件ある時、1 件の waiver では消さない
        self.assertTrue(any("当たる指摘が 2 件" in p for p in probs), probs)
        self.assertEqual(len([p for p in probs if p.startswith("EN-01")]), 2, probs)
        led.pop("writing_waivers")
        d["blocks"][4]["html"] = "確かめました。解析させています。使いました。"
        self.assertEqual(R.writing_problems(d, led), [])
        d["blocks"][4]["html"] = EN01
        self.assertEqual(R.writing_problems(d, R.new_ledger(d, kind="baseline")), [])  # 旗の無い台帳には課さない
        self.assertEqual(R.writing_problems(d, None), [])

    def test_stops_render_check_and_verify(self):
        d = doc()
        self.put(d)
        self.assertEqual(self.cli("render", self.path, "--year", 2040)[0], 0)
        led = json.loads((self.dir / "fix-ledger.json").read_text(encoding="utf-8"))
        d["blocks"][4]["html"] = EN01
        led["fixes"] = [{"id": "F-001", "received": "2040-01-01", "request": "直して", "status": "applied", "targets": ["p1"],
                         "change": "文言", "applied": "2040-01-01", "source_sync": "done", "skill_reflection": "決まりにしない: 試験"}]
        self.put(d, led)
        html, _ = self.render(d)  # verify は HTML が一致した時に関門を見るので、一致する HTML を置く
        (self.dir / "out.html").write_text(html, encoding="utf-8", newline="\n")
        for cmd in ("render", "check", "verify"):
            code, out, err = self.cli(cmd, self.path, "--year", 2040)
            self.assertEqual(code, 1, cmd)
            self.assertIn("EN-01", out + err, cmd)
            self.assertIn(R.WRITING_NOTE, out + err, cmd)
        self.assertEqual((self.dir / "out.html").read_text(encoding="utf-8"), html)  # render は書かない

    def test_comma_density_and_title(self):
        d = doc()
        d["blocks"][4]["html"] = "設定を開き、値を確かめ、保存します。画面を閉じ、確かめます。手順を見て、進みます。"
        self.assertTrue(any(p.startswith("CM-02") for p in R.writing_problems(d, R.new_ledger(d))))
        d = doc()
        d["meta"]["title"] = "設定を開き、値を確かめ、変更し、保存する話"
        probs = R.writing_problems(d, R.new_ledger(d))
        self.assertTrue(any("設定を開き、値を確かめ、変更" in p for p in probs), probs)  # 記事の題も読む

    def test_plain_lines_read_reader_fields_only(self):
        four = "設定を開き、値を確かめ、変更し、保存して閉じます。"
        read = [
            {"type": "p", "html": four}, {"type": "note", "html": four}, {"type": "heading", "level": 2, "html": four},
            {"type": "list", "items": [{"html": "a", "list": {"items": [four]}}]},
            {"type": "table", "columns": [four, "b"], "rows": [["x", "y"]]},
            {"type": "table", "caption": four, "columns": ["a"], "rows": [["x"]]},
            {"type": "table", "columns": ["a"], "rows": [[four]]},
            {"type": "quote", "paragraphs": [four]}, {"type": "qa", "items": [{"q": "問い", "a": four}]},
            {"type": "glossary", "terms": [{"term": "T", "desc": four}]},
            {"type": "image", "src": "a.png", "alt": "図", "caption": four},
            {"type": "raw_html", "html": "<div><p>" + four + "</p><svg><text>図、の、中、です</text></svg></div>"},
        ]
        for b in read:
            lines = R.article_plain_lines({"meta": {"title": "t"}, "blocks": [dict(b, bid="x")]})
            self.assertIn(four, lines, b["type"])
        skipped = [
            {"type": "code", "language": "text", "code": four}, {"type": "references", "items": [{"html": four}]},
            {"type": "include", "name": "footer"}, {"type": "related_articles", "select": "auto", "related_heading": four},
        ]
        for b in skipped:
            self.assertNotIn(four, R.article_plain_lines({"meta": {"title": "t"}, "blocks": [dict(b, bid="x")]}), b["type"])
        lines = R.article_plain_lines({"meta": {"title": "t"}, "blocks": [read[-1]]})
        self.assertFalse(any("図、の" in x for x in lines))  # 図の中の文字は読まない
        self.assertEqual(R.article_plain_lines({"meta": {"title": "A&amp;B"}, "blocks": []}), ["A&B"])


# ---------------------------------------------------------------- 本質の関門（readable-tech-docs の check_essence）

def essence(must="前置き"):
    return {"schema": "article-essence/v1", "takeaway": "t", "reader": "r", "reader_decision": "d", "reviewed_through": "F-000",
            "title_terms": ["試験"], "since_previous": {"articles": []},
            "concepts": [{"id": "C1", "concept": "前置きを書く", "places": ["a"], "must_include": [must], "basis": "author", "source": ["U-1"]}],
            "facts": []}


class TestEssenceGate(Base):
    def put_essence(self, e):
        (self.dir / "essence.json").write_text(json.dumps(e, ensure_ascii=False), encoding="utf-8")

    def test_required_when_flagged(self):
        d = doc()
        probs = R.essence_problems(self.path, d, R.new_ledger(d))
        self.assertTrue(any("essence.json が無い" in p for p in probs), probs)
        self.assertEqual(R.essence_problems(self.path, d, R.new_ledger(d, kind="baseline")), [])  # 旗の無い台帳には課さない
        self.put_essence(essence(must="無い語"))
        self.assertEqual(R.essence_problems(self.path, d, R.new_ledger(d, kind="baseline")), [])  # file があっても旗が無ければ見ない
        probs = R.essence_problems(self.path, d, R.new_ledger(d))
        self.assertTrue(any("無い語" in p for p in probs), probs)
        self.put_essence(essence())
        self.assertEqual(R.essence_problems(self.path, d, R.new_ledger(d)), [])
        (self.dir / "essence.json").write_text("{壊れた", encoding="utf-8")
        self.assertTrue(any("検査できない" in p for p in R.essence_problems(self.path, d, R.new_ledger(d))))

    def test_summary_bids_map_to_the_essence_summary_place(self):
        d = doc()
        e = essence()
        e["concepts"][0]["places"] = ["summary"]
        self.put_essence(e)
        self.assertTrue(any("summary" in p for p in R.essence_problems(self.path, d, R.new_ledger(d))))  # 要約の場所が無い
        d["meta"]["summary_bids"] = ["a"]
        self.assertEqual(R.essence_problems(self.path, d, R.new_ledger(d)), [])
        d["blocks"][0]["html"] = "前置き。詳しくは{{article:12}}を見る。"  # 記事リンクの番号は数値の主張に数えない
        self.assertEqual(R.essence_problems(self.path, d, R.new_ledger(d)), [])
        d["blocks"][0]["html"] = "前置き。12 件を見る。"
        self.assertTrue(any("12" in p for p in R.essence_problems(self.path, d, R.new_ledger(d))))
        d["meta"]["summary_bids"] = ["nope"]
        self.assertTrue(any("summary_bids" in p for p in R.validate_article(d)))

    def test_stops_render_and_check(self):
        self.put(doc(), with_essence=False)
        for cmd in ("render", "check"):
            code, out, err = self.cli(cmd, self.path, "--year", 2040)
            self.assertEqual(code, 1, cmd)
            self.assertIn("essence.json が無い", out + err, cmd)
        self.assertFalse((self.dir / "out.html").exists())
        self.put_essence(essence(must="無い語"))
        code, out, err = self.cli("render", self.path, "--year", 2040)
        self.assertEqual(code, 1)
        self.assertIn(R.ESSENCE_NOTE, err)
        self.put_essence(essence())
        self.assertEqual(self.cli("render", self.path, "--year", 2040)[0], 0)


# ---------------------------------------------------------------- 記事の登録簿・本文の記事リンク・関連記事の自動選定

def index_data():
    rows = [(1, "A", 100, "2026-01-01"), (2, "A", 500, "2026-02-01"), (3, "A", 400, "2026-11-01"), (4, "A", 300, "2026-03-01"),
            (5, "A", 200, "2026-04-01"), (6, "A", 150, "2026-05-01"), (7, "A", 120, "2026-06-01"),
            (8, "B", 9000, "2026-01-02"), (9, "B", 8000, "2026-01-03"), (10, "C", 7000, "2026-01-04"),
            (11, "C", 6000, "2026-01-05"), (13, "F", 50, "2026-01-07"), (14, "F", 40, "2026-01-08"), (31, "A", 88888, "2026-12-02")]
    arts = [{"id": i, "genre": g, "pv": pv, "date": dt, "url": "https://example.com/a/%d" % i, "title": "題%d" % i, "blurb": "紹介%d" % i}
            for i, g, pv, dt in rows]
    arts[1]["title"] = "題2 & 続き"
    arts[-1]["url"] = ""  # 公開前の記事（url が空）は選ばない・リンクできない
    return {"schema": "article-index/v1",
            "selection": {"related_heading": "関連記事", "related_max": 3, "popular_heading": "人気記事", "popular_max": 3,
                          "guarantee_genre": "F", "guarantee_latest_genre": "A",
                          "all_link": {"text": "全部の記事", "url": "https://example.com/all"}},
            "articles": arts}


def rel_doc(link="詳しくは{{article:2}}を見てください。", block=None, self_id=1):
    d = doc()
    d["meta"]["articles_index"] = "../index/articles.json"
    if self_id is not None:
        d["meta"]["self_id"] = self_id
    d["blocks"][4]["html"] = ("本文。" + link) if link else "本文。"
    d["blocks"].insert(8, dict({"bid": "rel", "type": "related_articles", "select": "auto"}, **(block or {})))
    return d


def ids(groups):
    return [(g["heading"], [it["id"] for it in g["items"]]) for g in groups]


class RelBase(Base):
    def setUp(self):
        super().setUp()
        self.root = Path(self.tmp.name)
        self.adir = self.root / "a"
        (self.adir / "partials").mkdir(parents=True)
        (self.adir / "partials" / "footer.html").write_text((self.dir / "partials" / "footer.html").read_text(encoding="utf-8"), encoding="utf-8")
        (self.root / "index").mkdir()
        self.dir, self.path = self.adir, self.adir / "article.json"
        self.set_index(index_data())

    def set_index(self, data):
        (self.root / "index" / "articles.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def idx(self, d):
        idx, probs = R.load_index(self.path, d)
        self.assertEqual(probs, [])
        return idx

    def select(self, d):
        return R.select_related(self.idx(d), next(b for b in d["blocks"] if b["type"] == "related_articles"), d)

    def render(self, d, year=2040):
        idx, probs = R.load_index(self.path, d)
        self.assertEqual(probs, [])
        return R.render_doc(d, R.load_partials(self.path, d), year, idx)

    def check(self, d, ledger="new"):
        self.put(d, ledger)
        return self.cli("check", self.path)


class TestRelatedSelection(RelBase):
    def test_related_by_genre_and_pv_and_popular_with_guarantees(self):
        groups, links, probs = self.select(rel_doc())
        self.assertEqual(probs, [])
        # 関連 = 自記事と同じ genre A の PV 順（自記事 1・url の空の 31 は除く）
        # 人気 = 関連を除く全 genre の PV 順 3 件 + genre F の最上位 13 + genre A の直近 7
        self.assertEqual(ids(groups), [("関連記事", [2, 3, 4]), ("人気記事", [8, 9, 10, 13, 7])])
        self.assertEqual([g["kind"] for g in groups], ["related", "popular"])
        self.assertEqual(links, [{"text": "全部の記事", "url": "https://example.com/all"}])
        self.assertEqual({k: groups[0]["items"][0][k] for k in ("title", "url", "blurb")},
                         {"title": "題2 & 続き", "url": "https://example.com/a/2", "blurb": "紹介2"})

    def test_guarantees_not_added_when_already_present(self):
        data = index_data()
        for a in data["articles"]:
            if a["id"] == 13:
                a["pv"] = 9500  # genre F が PV 順の枠内にある
            if a["id"] == 7:
                a["pv"] = 9600  # 関連記事（上限 1）に入る
            if a["id"] == 3:
                a["pv"] = 9550  # genre A の直近の記事が PV 順の枠内にある
        self.set_index(data)
        groups = self.select(rel_doc(block={"related_max": 1}))[0]
        self.assertEqual(ids(groups), [("関連記事", [7]), ("人気記事", [3, 13, 8])])

    def test_pins_first_and_invalid_pins_ignored(self):
        data = index_data()
        data["articles"][0]["pinned_related_ids"] = [11, 999, 31, 1, 11]  # 有効なのは 11 だけ
        self.set_index(data)
        groups, _, probs = self.select(rel_doc())
        self.assertEqual(probs, [])
        self.assertEqual(ids(groups)[0], ("関連記事", [11, 2, 3]))
        self.assertNotIn(11, ids(groups)[1][1])

    def test_block_overrides_index_settings(self):
        groups, links, probs = self.select(rel_doc(block={"related_max": 2, "popular_heading": "よく読まれる記事", "popular_max": 1,
                                                          "guarantee_genre": None, "guarantee_latest_genre": None, "all_link": None}))
        self.assertEqual(probs, [])
        self.assertEqual(ids(groups), [("関連記事", [2, 3]), ("よく読まれる記事", [8])])
        self.assertEqual(links, [])
        data = index_data()
        data.pop("selection")
        self.set_index(data)
        self.assertTrue(any("related_heading" in p for p in self.select(rel_doc())[2]))  # 見出しと上限はどこかに要る

    def test_self_and_genre(self):
        d = rel_doc(self_id=None)
        self.assertTrue(any("genre が分からない" in p for p in self.select(d)[2]))
        d = rel_doc(self_id=None, block={"genre": "A"})
        groups, _, probs = self.select(d)
        self.assertEqual((probs, ids(groups)[0]), ([], ("関連記事", [2, 3, 4])))
        self.assertTrue(any("genre B が" in p for p in self.select(rel_doc(block={"genre": "B"}))[2]))
        self.assertTrue(any("self_id 77" in p for p in R.load_index(self.path, rel_doc(self_id=77))[1] + self.select(rel_doc(self_id=77))[2]))

    def test_block_and_meta_shape(self):
        cases = [({"select": "manual"}, "select は auto"), ({"groups": []}, "groups"), ({"related_max": "3"}, "related_max"),
                 ({"related_max": 0}, "related_max"), ({"genre": 1}, "genre"), ({"all_link": {"text": "x"}}, "all_link"),
                 ({"unknown": 1}, "unknown")]
        for extra, msg in cases:
            self.assertTrue(any(msg in p for p in R.validate_article(rel_doc(block=extra))), msg)
        d = rel_doc()
        d["blocks"].append({"bid": "rel2", "type": "related_articles", "select": "auto"})
        self.assertTrue(any("related_articles は 1 つまで" in p for p in R.validate_article(d)))
        for meta, msg in (({"articles_index": "C:/x/articles.json"}, "articles_index"), ({"articles_index": "/x.json"}, "articles_index"),
                          ({"self_id": "1"}, "self_id"), ({"self_id": True}, "self_id")):
            d = rel_doc()
            d["meta"].update(meta)
            self.assertTrue(any(msg in p for p in R.validate_article(d)), meta)
        d = rel_doc()
        d["meta"].pop("articles_index")
        self.assertTrue(any("articles_index" in p for p in R.validate_article(d)))  # 関連記事のブロックには登録簿が要る
        d = rel_doc()
        d["blocks"][2]["html"] = "見出し{{article:2}}"
        self.assertTrue(any("{{article:N}}" in p for p in R.validate_article(d)))  # 見出しには置かない（目次の中でリンクが入れ子になる）

    def test_index_problems(self):
        (self.root / "index" / "articles.json").unlink()
        self.assertTrue(any("登録簿" in p for p in R.load_index(self.path, rel_doc())[1]))
        data = index_data()
        data["articles"].append(dict(data["articles"][0]))
        self.set_index(data)
        self.assertTrue(any("id 1" in p and "重" in p for p in R.load_index(self.path, rel_doc())[1]))
        self.assertEqual(R.load_index(self.path, doc()), (None, []))  # 登録簿を使わない記事


class TestArticleTokensAndRender(RelBase):
    def test_render_tokens_and_related_section(self):
        d = rel_doc(link="詳しくは{{article:2}}と{{article:8}}を見てください。")
        h, p = self.render(d)
        self.assertEqual(p, [])
        self.assertIn('詳しくは<a href="https://example.com/a/2" target="_blank" rel="noopener">題2 &amp; 続き</a>と'
                      '<a href="https://example.com/a/8" target="_blank" rel="noopener">題8</a>を見てください。', h)
        self.assertIn('<section class="related-articles">', h)
        self.assertIn("<h3>関連記事</h3>", h)
        self.assertIn('<li><a href="https://example.com/a/3" target="_blank" rel="noopener">題3</a><br>紹介3</li>', h)
        self.assertIn('<a href="https://example.com/all" target="_blank" rel="noopener">全部の記事</a>', h)
        self.assertNotIn("{{", h)
        self.assertEqual(self.render(d)[0], h)  # 決定的
        toc = h[h.index('<nav class="toc">'):h.index("</nav>")]
        self.assertIn('href="#related"', toc)

    def test_include_partial_is_verbatim_and_not_substituted(self):
        (self.adir / "partials" / "tok.html").write_text("<p>{{article:2}}</p>\n", encoding="utf-8")
        d = rel_doc(link="詳しくは{{article:2}}を見てください。")
        d["blocks"].insert(1, {"bid": "inctok", "type": "include", "name": "tok"})
        h, p = self.render(d)
        self.assertIsNone(h)  # 部品の中の {{article:N}} は置き換えず、残った {{ で止まる
        self.assertTrue(any("include tok" in x and "プレースホルダ" in x for x in p), p)

    def test_bad_tokens_stop(self):
        for tok, msg in (("{{article:999}}", "登録簿に無いか url が空"), ("{{article:31}}", "登録簿に無いか url が空"),
                         ("{{article:1}}", "自記事へのリンク")):
            h, p = self.render(rel_doc(link="詳しくは%sを見てください。" % tok))
            self.assertIsNone(h)
            self.assertTrue(any(msg in x for x in p), (tok, p))
        d = doc()
        d["blocks"][0]["html"] = "前置き{{article:2}}。"
        h, p = R.render_doc(d, R.load_partials(self.path, d), 2040)
        self.assertIsNone(h)
        self.assertTrue(any("articles_index" in x for x in p), p)  # 登録簿の無い記事の {{article:N}}

    def test_literal_url_of_registered_article_is_an_error(self):
        d = rel_doc(link='詳しくは<a href="https://example.com/a/2/">題2</a>を見てください。')
        self.put(d, R.new_ledger(d, kind="baseline"))
        code, out, err = self.cli("check", self.path)
        self.assertEqual(code, 1, out + err)
        self.assertIn("{{article:2}} で書く", err)
        d = rel_doc()
        d["blocks"][-2]["items"].append({"html": '<a href="https://example.com/a/2">題2</a>'})  # 参考文献の URL は許す
        self.put(d, R.new_ledger(d, kind="baseline"))
        self.assertEqual(self.cli("check", self.path)[0], 0)

    def test_tokens_only_in_visible_text(self):
        """読み手に見えない場所（コメント・属性・raw_html・画像・既存のリンクの中）の {{article:N}} は止める（関門の抜け道を塞ぐ）。"""
        hidden = [
            {"bid": "x", "type": "raw_html", "html": "<!-- {{article:2}} -->"},
            {"bid": "x", "type": "raw_html", "html": "<p>{{article:2}}</p>"},
            {"bid": "x", "type": "image", "src": "a.png", "alt": "{{article:2}}"},
            {"bid": "x", "type": "image", "src": "{{article:99}}.png", "alt": "図"},
            {"bid": "x", "type": "p", "html": '<a href="https://x.example/" title="{{article:2}}">x</a>'},
            {"bid": "x", "type": "p", "html": '<a href="https://x.example/">読む{{article:2}}</a>'},
            {"bid": "x", "type": "p", "html": "<code>{{article:2}}</code>"},
        ]
        for b in hidden:
            d = rel_doc()
            d["blocks"].insert(5, b)
            self.assertTrue(any("見える本文" in p for p in R.validate_article(d)), b)
        d = rel_doc(link="")
        d["blocks"].insert(5, {"bid": "x", "type": "raw_html", "html": "<!-- {{article:2}} -->"})
        code, _, err = self.check(d)
        self.assertEqual(code, 1)
        self.assertFalse((self.dir / "out.html").exists())
        d = rel_doc(link="")  # 見える本文の中（表のセル）は数える
        d["blocks"][5]["rows"][0][1] = "{{article:2}}"
        self.assertEqual(self.check(d)[0], 0)

    def test_index_urls_must_be_http(self):
        for bad in ("javascript:alert(1)", "data:text/html,x", "ftp://example.com/x"):
            data = index_data()
            data["articles"][1]["url"] = bad
            self.set_index(data)
            self.assertTrue(any("http" in p for p in R.load_index(self.path, rel_doc())[1]), bad)
            data = index_data()
            data["selection"]["all_link"]["url"] = bad
            self.set_index(data)
            self.assertTrue(any("http" in p for p in R.load_index(self.path, rel_doc())[1]), bad)
        d = rel_doc(block={"all_link": {"text": "x", "url": "javascript:alert(1)"}})
        self.assertTrue(any("http" in p for p in R.validate_article(d)))

    def test_literal_url_variants_and_glossary_are_caught(self):
        for a in ('<a href="https://example.com/a/2#top">題2</a>', '<a href="http://EXAMPLE.com/a/2/">題2</a>',
                  '<a href="https://example.com/a/2/">題2</a>', "<a href=https://example.com/a/2>題2</a>",
                  "<a title='t' href = 'https://example.com/a/2'>題2</a>", '<a href="//example.com/a/2">題2</a>',
                  '<a href="https://example.com:443/a/2">題2</a>', '<a href="http://example.com:80/a/2">題2</a>'):
            href = a
            d = rel_doc(link=a)
            self.put(d, R.new_ledger(d, kind="baseline"))
            code, _, err = self.cli("check", self.path)
            self.assertEqual(code, 1, href)
            self.assertIn("{{article:2}} で書く", err, href)
        d = rel_doc()
        d["blocks"][7]["terms"][0]["desc"] = '<a href="https://example.com/a/3">題3</a>'  # 用語解説も本文
        self.put(d, R.new_ledger(d, kind="baseline"))
        self.assertIn("{{article:3}} で書く", self.cli("check", self.path)[2])
        d = rel_doc(link='<a href="https://example.com/a/2?page=2">別</a>')  # query が違えば別の URL
        self.put(d, R.new_ledger(d, kind="baseline"))
        self.assertEqual(self.cli("check", self.path)[0], 0)

    def test_check_and_render_stop_on_bad_token_without_flags(self):
        d = rel_doc(link="{{article:999}}")
        self.put(d, R.new_ledger(d, kind="baseline"))
        for cmd in ("check", "render"):
            code, out, err = self.cli(cmd, self.path, "--year", 2040)
            self.assertEqual(code, 1, cmd)
            self.assertIn("{{article:999}}", err, cmd)


class TestRelatedLinksGate(RelBase):
    def test_requires_a_body_link_to_a_related_article(self):
        code, out, err = self.check(rel_doc(link=""))
        self.assertEqual(code, 1, out + err)
        self.assertIn("関連記事に選ばれた記事が本文に 1 本もリンクされていない: 題2 & 続き / 題3 / 題4", err)
        code, out, err = self.check(rel_doc(link="人気の{{article:8}}を見てください。"))  # 人気記事だけでは足りない
        self.assertEqual(code, 1, out + err)
        code, out, err = self.check(rel_doc())
        self.assertEqual(code, 0, out + err)

    def test_links_in_excluded_blocks_do_not_count_and_render_stops(self):
        d = rel_doc(link="")
        d["blocks"][-2]["items"].append({"html": "{{article:2}}"})  # 参考文献は数えない
        code, out, err = self.check(d)
        self.assertEqual(code, 1, out + err)
        code, _, err = self.cli("render", self.path, "--year", 2040)
        self.assertEqual(code, 1)
        self.assertIn("本文に 1 本もリンクされていない", err)
        self.assertFalse((self.dir / "out.html").exists())

    def test_waiver(self):
        led = R.new_ledger(rel_doc(link=""))
        led["related_links_waiver"] = {"reason": "題材の合う関連記事がまだ無い単発の告知のため"}
        self.assertEqual(self.check(rel_doc(link=""), led)[0], 0)
        led["related_links_waiver"] = {"reason": "合わない"}
        code, _, err = self.check(rel_doc(link=""), led)
        self.assertEqual(code, 1)
        self.assertIn("related_links_waiver は", err)
        led = R.new_ledger(rel_doc())
        led["related_links_waiver"] = {"reason": "題材の合う関連記事がまだ無い単発の告知のため"}
        code, _, err = self.check(rel_doc(), led)
        self.assertEqual(code, 1)
        self.assertIn("要らない", err)

    def test_missing_block_and_unflagged_or_unregistered_articles(self):
        d = rel_doc()
        d["blocks"] = [b for b in d["blocks"] if b["type"] != "related_articles"]
        code, _, err = self.check(d)
        self.assertEqual(code, 1)
        self.assertIn("related_articles", err)
        self.assertEqual(self.check(rel_doc(link=""), R.new_ledger(rel_doc(link=""), kind="baseline"))[0], 0)  # 旗の無い台帳
        d = doc()  # 登録簿を使わない記事には関連記事の検査を課さない
        d["blocks"][0]["html"] = "前置きです。"
        self.assertEqual(R.related_problems(self.path, d, R.new_ledger(d)), [])

    def test_verify_reports_gate(self):
        d = rel_doc(link="")
        led = R.new_ledger(d)
        led["related_links_waiver"] = {"reason": "題材の合う関連記事がまだ無い単発の告知のため"}
        self.check(d, led)
        self.assertEqual(self.cli("render", self.path, "--year", 2040)[0], 0)
        led = json.loads((self.dir / "fix-ledger.json").read_text(encoding="utf-8"))
        led.pop("related_links_waiver")
        R.write_json(self.dir / "fix-ledger.json", led)
        code, out, err = self.cli("verify", self.path)
        self.assertEqual(code, 1)
        self.assertIn("1 本もリンクされていない", out + err)


if __name__ == "__main__":
    unittest.main(verbosity=1)
