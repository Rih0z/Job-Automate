# ブラウザでの確かめ方（手順 8-2）

機械の検査（check_diagram_html.py）は見た目を見ない。図の HTML をブラウザ（Playwright 等）で開き、次を確かめる。

## 1. SVG の文字のはみ出し

各タブの panel を全部表示し、文字が図の枠（viewBox）や、文字を囲む最小の箱から出ていないかを、画面に出る位置（`transform` を当てた後）で測る。1 行に 1 つ、出ている文字を返す。

`none` が確かめたのは、「`viewBox` のある svg の `text` が、図の枠と、文字の中心を含む最小の `rect` から、文字の進む向きに出ていない」事だけ。次の物は測れないので、下の「3. 目で見る」で見る。

- 箱の上と下（縦書きなら左と右）へのはみ出し。行を詰めすぎた文字で起きる
- `rect` でない囲み（丸・ひし形など）から出る文字
- 中心が箱の外へ出るほど長い文字
- `use`・`foreignObject` で出した文字、CSS の `writing-mode` で縦に組んだ文字や `textPath` の文字と箱、`viewBox` の無い svg の文字

読み方の注意:

- 例外で止まった時は、測れていないので合格にしない。
- `display: none` で隠した図は、出ていても `none` になる。表示してから測る。
- 1 までのはみ出しは出さない（単位は、枠とは viewBox、箱とは箱の座標）。viewBox が小さい図（一辺が数十まで）と、大きく拡大した `g` の中の箱では、端の文字も目で見る。
- 描かれない `rect`（`clipPath`・`defs` の中、隠した物）も箱に数える。`box` と出ても、見える箱から出ていなければ直さなくてよい。
- Playwright 1.54.0 の Chromium で確かめた。式を直したら `scripts/test_browser_check.py` を通す。

```js
() => { document.querySelectorAll('[role=tabpanel]').forEach(p => p.hidden = false);
  const out = [];
  const CORNERS = [[0, 0], [1, 0], [0, 1], [1, 1]], MIDLINE = [[0, 0.5], [1, 0.5]];
  // getBBox は transform を当てる前の位置なので、文字の点を、比べる相手（svg か rect）の座標へ写し、点を囲む範囲を返す
  const range = (text, points, to) => { const q = text.getBBox(), m = to.getScreenCTM().inverse().multiply(text.getScreenCTM());
    const c = points.map(([x, y]) => new DOMPoint(q.x + x * q.width, q.y + y * q.height).matrixTransform(m));
    const xs = c.map(p => p.x), ys = c.map(p => p.y);
    return { l: Math.min(...xs), r: Math.max(...xs), t: Math.min(...ys), b: Math.max(...ys) }; };
  const over = (a, q) => a.l < q.x - 1 || a.r > q.x + q.width + 1 || a.t < q.y - 1 || a.b > q.y + q.height + 1;
  const centered = (a, q) => { const x = (a.l + a.r) / 2 - q.x, y = (a.t + a.b) / 2 - q.y;
    return x > 0 && x < q.width && y > 0 && y < q.height; };
  const area = r => { const q = r.getBBox(), m = r.getScreenCTM(); return q.width * q.height * Math.abs(m.a * m.d - m.b * m.c); };
  document.querySelectorAll('svg[viewBox]').forEach((s, i) => {
    const rects = [...s.querySelectorAll('rect')].filter(r => area(r) > 0).sort((a, b) => area(a) - area(b));
    s.querySelectorAll('text').forEach(t => {
      if (over(range(t, CORNERS, s), s.viewBox.baseVal)) out.push(i + ' viewBox: ' + t.textContent);
      const box = rects.find(r => centered(range(t, MIDLINE, r), r.getBBox()));
      if (box && over(range(t, MIDLINE, box), box.getBBox())) out.push(i + ' box: ' + t.textContent); }); });
  return out.join('\n') || 'none'; }
```

## 2. dark と狭い幅

- dark: `document.documentElement.dataset.theme = 'dark'` にして見る（雛形は `prefers-color-scheme` と `data-theme` の両方に対応）。線・枠と背景の差が 3:1 以上か（technical-documentation.doc-29）。
- 幅 390px: `document.documentElement.scrollWidth <= document.documentElement.clientWidth` が真か。図の枠の中だけ横に送り、page 全体は横にはみ出さない。

## 3. 目で見る

線と箱の重なり、矢印の向き、凡例と図の記号の対応、上の式で測れない文字のはみ出し（1. に挙げた物。箱の上と下は、箱に文字がある図の全部で見る）。スクリーンショットを repo の中に出した時は、終わったら消す。
