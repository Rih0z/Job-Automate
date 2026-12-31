# ブラウザでの確かめ方（手順 8-2）

機械の検査（check_diagram_html.py）は見た目を見ない。図の HTML をブラウザ（Playwright 等）で開き、次を確かめる。

## 1. SVG の文字のはみ出し

各タブの panel を全部表示し、文字が viewBox や、文字を囲む最小の箱から出ていないかを測る。結果が `none` なら合格。

```js
() => { document.querySelectorAll('[role=tabpanel]').forEach(p => p.hidden = false);
  const out = [];
  document.querySelectorAll('svg[viewBox]').forEach((s, i) => {
    const vb = s.viewBox.baseVal;
    const rects = [...s.querySelectorAll('rect')].map(r => r.getBBox());
    s.querySelectorAll('text').forEach(t => { const b = t.getBBox();
      if (b.x < vb.x || b.y < vb.y || b.x + b.width > vb.x + vb.width + 1 || b.y + b.height > vb.y + vb.height + 1) out.push(i + ' viewBox: ' + t.textContent);
      const cx = b.x + b.width / 2, cy = b.y + b.height / 2;
      const inside = rects.filter(r => cx > r.x && cx < r.x + r.width && cy > r.y && cy < r.y + r.height);
      if (inside.length) { const r = inside.reduce((a, c) => a.width * a.height < c.width * c.height ? a : c);
        if (b.x < r.x - 1 || b.x + b.width > r.x + r.width + 1) out.push(i + ' box: ' + t.textContent); } }); });
  return out.join('\n') || 'none'; }
```

## 2. dark と狭い幅

- dark: `document.documentElement.dataset.theme = 'dark'` にして見る（雛形は `prefers-color-scheme` と `data-theme` の両方に対応）。線・枠と背景の差が 3:1 以上か（technical-documentation.doc-29）。
- 幅 390px: `document.documentElement.scrollWidth <= document.documentElement.clientWidth` が真か。図の枠の中だけ横に送り、page 全体は横にはみ出さない。

## 3. 目で見る

線と箱の重なり、矢印の向き、凡例と図の記号の対応。スクリーンショットを repo の中に出した時は、終わったら消す。
