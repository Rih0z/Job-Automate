#!/usr/bin/env python3
"""references/browser-check.md の、SVG の文字のはみ出しを測る式の試験。

式は文書から取り出し、Playwright の Chromium で合成の svg に当てる（写しは作らない）。
実行（repo のルートで）: python -X utf8 -B .claude/skills/architecture-diagram-docs/scripts/test_browser_check.py
Playwright が無い環境では skip になる。外へ通信せず、file を書かない。
"""
import re
import unittest
from pathlib import Path

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None

DOC = Path(__file__).resolve().parents[1] / "references" / "browser-check.md"
WORD = "abcdefghijklmnopqrst"  # 16px の既定の字体で、幅は約 140
MONO = 'font-family="monospace" text-anchor="end"'  # 字の幅と getBBox の幅がそろうので、終わりの端の境目に使う
MID = 'text-anchor="middle"'


def text(x, y, attrs="", word=WORD):
    return '<text x="%s" y="%s" font-size="16" %s>%s</text>' % (x, y, attrs, word)


def turned(deg, x, y, attrs=""):
    return text(x, y, '%s transform="rotate(%s %s %s)"' % (attrs, deg, x, y))


def rect(x, y, w, h, attrs=""):
    return '<rect x="%s" y="%s" width="%s" height="%s" %s/>' % (x, y, w, h, attrs)


def svg(body, view="0 0 400 300"):
    return '<svg viewBox="%s" width="800">%s</svg>' % (view, body)


def panel(body):
    return '<div role="tabpanel" hidden>%s</div>' % body


INNER = '<svg x="%s" y="0" width="%s" height="100" viewBox="0 0 %s 100" overflow="visible">' + text(20, 40) + "</svg>"
SQUARE = rect(100, 50, 200, 200)
V, B = "0 viewBox: " + WORD, "0 box: " + WORD

# (何を確かめるか, page の中身, 出る行)。出る行は、図の座標から決める（式の出力を写さない）
CASES = [
    # transform の無い文字と、図の枠
    ("横の文字が枠の中", svg(text(20, 40)), []),
    ("横の文字が左へ出る", svg(text(-20, 40)), [V]),
    ("横の文字が右へ出る", svg(text(320, 40)), [V]),
    ("横の文字が上へ出る", svg(text(20, 5)), [V]),
    ("横の文字が下へ出る", svg(text(20, 310)), [V]),
    # 規則 1: 文字か親の transform を当てた後の位置で、枠と比べる
    ("右端の縦書きが枠の中", svg(turned(90, 385, 150, MID)), []),
    ("実際の図にあった、右端の縦書きが枠の中", svg(turned(90, 1276, 420, MID), "0 0 1290 760"), []),
    ("縦書きが枠の下へ出る", svg(turned(90, 200, 250)), [V]),
    ("上向きの縦書きが枠の上へ出る", svg(turned(-90, 200, 60)), [V]),
    ("斜めの文字が枠の中", svg(turned(45, 150, 80)), []),
    ("斜めの文字の右の角だけが出る", svg(turned(45, 295, 100)), [V]),
    ("斜めの文字の左の角だけが出る", svg(turned(45, 0, 100)), [V]),
    ("斜めの文字の上の角だけが出る", svg(turned(45, 150, 5)), [V]),
    ("斜めの文字の下の角だけが出る", svg(turned(45, 150, 205)), [V]),
    ("親の g が回した文字が枠の中",
     svg('<g transform="translate(385 150) rotate(90)">%s</g>' % text(0, 0, MID)), []),
    ("入れ子の g の移動で枠の外へ出る",
     svg('<g transform="translate(200 0)"><g transform="translate(120 0)">%s</g></g>' % text(0, 40)), [V]),
    ("入れ子の g の移動と縮小で枠の中へ戻る",
     svg('<g transform="translate(-300 0)"><g transform="scale(0.5)">%s</g></g>' % text(700, 80)), []),
    ("g の拡大で枠の外へ出る", svg('<g transform="scale(3)">%s</g>' % text(20, 40)), [V]),
    ("入れ子の svg の文字が枠の中",
     svg('<svg x="200" y="100" width="200" height="100">%s</svg>' % text(10, 40)), []),
    ("入れ子の svg の文字が枠の外へ出る",
     svg('<svg x="300" y="100" width="100" height="100" overflow="visible">%s</svg>' % text(10, 40)), [V]),
    # 規則 1: 箱の transform も当てる
    ("g で動かした箱の中の文字",
     svg('<g transform="translate(150 100)">%s%s</g>' % (rect(0, 0, 200, 50), text(10, 30))), []),
    ("g で動かした箱から、g の外に書いた文字が出る",
     svg('<g transform="translate(100 100)">%s</g>%s' % (rect(0, 0, 100, 40), text(90, 125))), [B]),
    ("g で動かした文字が、g の外に書いた箱から出る",
     svg(rect(100, 100, 120, 50) + '<g transform="translate(100 100)">%s</g>' % text(0, 30)), [B]),
    ("90 度回した箱から文字が出る",
     svg(rect(100, 0, 40, 100, 'transform="rotate(90 100 100)"') + text(120, 125)), [B]),
    ("箱と文字を一緒に斜めに回しても、箱から出る文字を見つける",
     svg('<g transform="rotate(45 200 150)">%s%s</g>' % (rect(150, 130, 100, 40), text(200, 155, MID))), [B]),
    ("箱と文字を一緒に斜めに回して、文字が箱の中",
     svg('<g transform="rotate(45 200 150)">%s%s</g>' % (rect(110, 130, 180, 40), text(200, 155, MID))), []),
    # 規則 2: 枠も箱も、4 辺とも 1 までは、出ていないとみなす
    ("枠の左へ 0.9", svg(text(-0.9, 40)), []),
    ("枠の左へ 1.1", svg(text(-1.1, 40)), [V]),
    ("枠の右へ 0.9", svg(text(400.9, 40, MONO)), []),
    ("枠の右へ 1.1", svg(text(401.1, 40, MONO)), [V]),
    ("枠の上へ 0.9", svg(turned(90, 200, -0.9)), []),
    ("枠の上へ 1.1", svg(turned(90, 200, -1.1)), [V]),
    ("枠の下へ 0.9", svg(turned(90, 200, 300.9, MONO)), []),
    ("枠の下へ 1.1", svg(turned(90, 200, 301.1, MONO)), [V]),
    ("箱の左へ 0.9", svg(SQUARE + text(99.1, 150)), []),
    ("箱の左へ 1.1", svg(SQUARE + text(98.9, 150)), [B]),
    ("箱の右へ 0.9", svg(SQUARE + text(300.9, 150, MONO)), []),
    ("箱の右へ 1.1", svg(SQUARE + text(301.1, 150, MONO)), [B]),
    ("箱の上へ 0.9", svg(SQUARE + turned(90, 200, 49.1)), []),
    ("箱の上へ 1.1", svg(SQUARE + turned(90, 200, 48.9)), [B]),
    ("箱の下へ 0.9", svg(SQUARE + turned(90, 200, 250.9, MONO)), []),
    ("箱の下へ 1.1", svg(SQUARE + turned(90, 200, 251.1, MONO)), [B]),
    # 規則 3: 箱とは、文字の行の真ん中を通る線（始まりと終わりの 2 点）で比べる
    ("縦書きが縦の箱の中", svg(rect(180, 20, 40, 200) + turned(90, 195, 30)), []),
    ("縦書きが箱の下へ出る", svg(rect(180, 20, 40, 120) + turned(90, 195, 30)), [B]),
    ("上向きの縦書きが箱の上へ出る", svg(rect(180, 80, 40, 120) + turned(-90, 205, 190)), [B]),
    ("斜めの文字が箱の中", svg(rect(120, 70, 160, 160) + turned(45, 200, 150, MID)), []),
    ("斜めの文字が箱の左右へ出る", svg(rect(170, 10, 60, 280) + turned(45, 200, 150, MID)), [B]),
    ("斜めの文字が箱の上下へ出る", svg(rect(10, 120, 380, 60) + turned(45, 200, 150, MID)), [B]),
    ("逆さの文字が箱の左右へ出る", svg(rect(150, 130, 100, 50) + turned(180, 200, 150, MID)), [B]),
    ("横の文字の、行の高さが箱より大きいだけ", svg(rect(10, 28, 200, 14) + text(20, 40)), []),
    ("行の高さより低い箱から、横の文字が出る", svg(rect(40, 28, 80, 14) + text(20, 40)), [B]),
    ("縦書きの、行の高さが箱の幅より大きいだけ", svg(rect(198, 20, 14, 200) + turned(90, 200, 30)), []),
    # 退行の例: 式を書き直しても、前と同じに動く所
    ("二重の箱は、内側の小さい箱と比べる",
     svg(rect(10, 10, 380, 280) + rect(100, 100, 80, 50) + text(90, 130)), [B]),
    ("二重の箱は、書いた順によらない",
     svg(rect(100, 100, 80, 50) + rect(10, 10, 380, 280) + text(90, 130)), [B]),
    ("重なる箱は、幅でなく面積の小さい方と比べる",
     svg(rect(150, 20, 60, 250) + rect(50, 130, 300, 30) + text(110, 150)), []),
    ("重なる箱は、高さでなく面積の小さい方と比べる",
     svg(rect(50, 20, 300, 30) + rect(120, 5, 100, 60) + text(100, 40)), [B]),
    ("重なる箱の面積は、縮小を当てた後の大きさで比べる",
     svg('<g transform="scale(0.1)">%s</g>' % rect(100, 1200, 1000, 400) + rect(5, 110, 300, 60) + text(20, 145)), [B]),
    ("大きさが 0 に縮んだ箱とは比べない", svg(rect(0, 0, 9, 9, 'transform="scale(0)"') + text(20, 40)), []),
    ("左にある箱とは比べない", svg(rect(10, 25, 40, 25) + text(100, 40)), []),
    ("右にある箱とは比べない", svg(rect(350, 25, 40, 25) + text(100, 40)), []),
    ("上にある箱とは比べない", svg(rect(120, 20, 100, 50) + text(100, 150)), []),
    ("下にある箱とは比べない", svg(rect(120, 200, 100, 50) + text(100, 150)), []),
    ("始まりが負の枠の中", svg(text(-90, -60), "-100 -100 400 300"), []),
    ("始まりが負の枠の右へ出る", svg(text(200, 0), "-100 -100 400 300"), [V]),
    ("始まりが負の枠の下へ出る", svg(text(0, 250), "-100 -100 400 300"), [V]),
    ("始まりが正の枠の左へ出る", svg(text(50, 200), "100 100 400 300"), [V]),
    ("始まりが正の枠の上へ出る", svg(text(150, 50), "100 100 400 300"), [V]),
    ("display: none の図は、出ていても見つけない", '<div style="display:none">%s</div>' % svg(text(900, 40)), []),
    ("viewBox の無い svg は測らない", '<svg width="400">%s</svg>' % text(900, 40), []),
    ("閉じたタブは、2 つ目も開いて測る",
     panel(svg(text(20, 40))) + panel(svg(text(900, 40))), ["1 viewBox: " + WORD]),
    ("2 つ目の図の箱から出る",
     svg(text(20, 40)) + svg(rect(100, 20, 100, 40) + text(80, 40)), ["1 box: " + WORD]),
    ("出た文字を全部、1 行ずつ出す",
     svg(text(900, 40, word="one") + text(900, 80, word="two")), ["0 viewBox: one", "0 viewBox: two"]),
    ("箱と枠の両方から出る文字は 2 行", svg(rect(290, 20, 100, 40) + text(300, 40)), [V, B]),
    ("viewBox のある入れ子の svg は、内の枠とも比べる", svg(INNER % (0, 100, 100)), ["1 viewBox: " + WORD]),
    ("viewBox のある入れ子の svg は、外の枠とも比べる", svg(INNER % (380, 200, 200)), [V]),
]


def formula(doc):
    """文書の ```js の塊を返す。1 つでない時は、どれを試すのか決まらないので止める。"""
    blocks = re.findall(r"^```js\n(.*?)^```", doc, re.S | re.M)
    if len(blocks) != 1:
        raise ValueError("```js の塊が %d 個ある（1 つのはず）" % len(blocks))
    return blocks[0]


class DocumentTest(unittest.TestCase):
    def test_document_has_exactly_one_formula(self):
        self.assertTrue(formula(DOC.read_text(encoding="utf-8")).startswith("() =>"))
        for doc in ("式の無い文書\n", "```js\n1\n```\n\n```js\n2\n```\n"):
            with self.subTest(doc), self.assertRaises(ValueError):
                formula(doc)


@unittest.skipIf(sync_playwright is None, "Playwright が無い")
class OverflowFormulaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = formula(DOC.read_text(encoding="utf-8"))
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        browser = pw.chromium.launch()
        cls.addClassCleanup(browser.close)
        cls.page = browser.new_page(viewport={"width": 1400, "height": 900})

    def test_formula_reports_the_text_that_leaves_its_frame_or_box(self):
        for name, body, lines in CASES:
            with self.subTest(name):
                self.page.set_content(body)
                self.assertEqual("\n".join(lines) or "none", self.page.evaluate(self.js))

    def test_formula_stops_instead_of_passing_a_diagram_it_cannot_measure(self):
        self.page.set_content('<div style="transform:scale(0)">%s</div>' % svg(text(900, 40)))
        with self.assertRaisesRegex(Error, "InvalidStateError"):
            self.page.evaluate(self.js)


if __name__ == "__main__":
    unittest.main()
