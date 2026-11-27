#!/usr/bin/env python3
"""check_diagram_html.py — 図解 HTML (1 概念 1 枚・インライン SVG) の、機械で判定できる決まりを検査する。

使い方:
  python check_diagram_html.py <file.html> [<file.html> ...] --root <repo の root>
         [--no-sources] [--allow-untracked-prefix <prefix> ...]

検査 (どれか 1 つでも外れれば exit 1):
  E1 読み込みは同じ file の中だけ (allow-list)。読み込み系の属性の値は "#..." か "data:" だけを許す
     (相対 path・http(s)・file: 等は不合格)。<base> と <meta http-equiv="refresh"> は不合格。
     CSS の url() は "#" と "data:" だけ、@import は不合格。inline の script の fetch / XMLHttpRequest /
     import() / import ... from / new Worker / WebSocket は不合格。<a href> の外部 link は読み込みでないので許す。
  E2 表示する各 <svg> (aria-hidden="true" でない物) の直下の子に空でない <title> と <desc> があり、
     role="img" で、aria-labelledby がその title と desc の id を指す。
  E3 <meta name="diagram-sources" content="path;path@commit;..."> があり、各 path ("@commit" を外す) が
     --root の下の git で追跡された file (root の外・directory・未追跡は不合格。--allow-untracked-prefix に
     当たる path は在ることだけを見る)。--no-sources で E3 を外す (雛形の検査用)。
  E4 role="tab" の aria-controls が role="tabpanel" の id を指す。id の無い tabpanel と、どの tab からも
     指されない tabpanel は不合格。
  E5 <meta name="viewport"> があり、CSS のコメントを除いた本文に prefers-color-scheme がある。
  E6 page の <title> がある。

出力: file ごとに "OK <path>" か "NG <path>" と外れた項目。標準ライブラリだけを使う。
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath

# 読み込み系の属性 (tag → 属性)。svg の要素名は html.parser が小文字にする。
LOAD_ATTRS: dict[str, tuple[str, ...]] = {
    "script": ("src", "href", "xlink:href"),
    "link": ("href",),
    "img": ("src", "srcset"),
    "source": ("src", "srcset"),
    "image": ("href", "xlink:href"),
    "use": ("href", "xlink:href"),
    "feimage": ("href", "xlink:href"),
    "iframe": ("src",),
    "frame": ("src",),
    "object": ("data",),
    "embed": ("src",),
    "track": ("src",),
    "video": ("src", "poster"),
    "audio": ("src",),
    "input": ("src",),
    "form": ("action",),
}
CSS_URL = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.IGNORECASE | re.DOTALL)
CSS_IMPORT = re.compile(r"@import\b", re.IGNORECASE)
CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
JS_NETWORK = re.compile(
    r"\bfetch\s*\(|\bXMLHttpRequest\b|\bimport\s*\(|\bimport\s*['\"]|\bimport\b[^;]*?\bfrom\s*['\"]|\bnew\s+Worker\s*\("
    r"|\bWebSocket\s*\(|\bEventSource\s*\(|\bimportScripts\s*\(|\bnavigator\.sendBeacon\s*\("
    r"|\.src\s*=|createElement\s*\(\s*['\"](?:script|img|iframe|link)['\"]", re.DOTALL)
CSS_IMAGE_SET = re.compile(r"image-set\(\s*(['\"])(.*?)\1", re.IGNORECASE | re.DOTALL)


def _allowed_ref(value: str) -> bool:
    v = value.strip()
    return v.startswith("#") or v.lower().startswith("data:")


class _Collector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.errors: list[str] = []
        self.elements: dict[str, str] = {}  # id → tag
        self.roles: dict[str, str] = {}     # id → role
        self.tab_controls: list[str] = []
        self.panels: list[str] = []         # tabpanel の id ("" = id 無し)
        self.meta: dict[str, str] = {}
        self.head_title = ""
        self.style_text = ""
        self.script_text = ""
        self._stack: list[str] = []
        self._svg: list[dict] = []          # 開いている svg (内側が末尾)
        self.svgs: list[dict] = []
        self._capture: tuple[dict, str] | None = None
        self._in_page_title = False

    # -- helpers
    def _check_css(self, css: str, where: str) -> None:
        body = CSS_COMMENT.sub("", css)
        for m in CSS_URL.finditer(body):
            if not _allowed_ref(m.group(2)):
                self.errors.append(f"E1 読み込み: {where} url({m.group(2).strip()})")
        for m in CSS_IMAGE_SET.finditer(body):
            if not _allowed_ref(m.group(2)):
                self.errors.append(f"E1 読み込み: {where} image-set({m.group(2).strip()})")
        if CSS_IMPORT.search(body):
            self.errors.append(f"E1 読み込み: {where} @import")

    def handle_starttag(self, tag: str, attrs_list) -> None:
        attrs = {k.lower(): (v or "") for k, v in attrs_list}
        if "id" in attrs:
            self.elements[attrs["id"]] = tag
            self.roles[attrs["id"]] = attrs.get("role", "")
        for key in LOAD_ATTRS.get(tag, ()):
            val = attrs.get(key)
            if val is None:
                continue
            if key == "srcset":
                self.errors.append(f"E1 読み込み: <{tag} srcset>")
            elif not _allowed_ref(val):
                self.errors.append(f"E1 読み込み: <{tag} {key}=\"{val}\">")
        if tag == "a" and attrs.get("ping"):
            self.errors.append("E1 読み込み: <a ping>")
        if tag == "base":
            self.errors.append("E1 読み込み: <base>")
        if tag == "meta" and attrs.get("http-equiv", "").lower() == "refresh":
            self.errors.append("E1 読み込み: <meta http-equiv=\"refresh\">")
        if "style" in attrs:
            self._check_css(attrs["style"], f"<{tag} style>")
        if tag == "meta" and "name" in attrs:
            self.meta[attrs["name"].lower()] = attrs.get("content", "")
        if tag == "title" and not self._svg:
            self._in_page_title = True
        # svg
        if tag == "svg":
            info = {"attrs": attrs, "title": None, "desc": None, "hidden": attrs.get("aria-hidden") == "true",
                    "depth": len(self._stack) + 1}
            self._svg.append(info)
            self.svgs.append(info)
        elif self._svg and tag in ("title", "desc") and len(self._stack) == self._svg[-1]["depth"]:
            info = self._svg[-1]
            if info[tag] is None:
                info[tag] = {"id": attrs.get("id", ""), "text": ""}
                self._capture = (info, tag)
        role = attrs.get("role", "")
        if role == "tab":
            self.tab_controls.append(attrs.get("aria-controls", ""))
        if role == "tabpanel":
            self.panels.append(attrs.get("id", ""))
        if tag not in ("meta", "link", "img", "br", "hr", "input", "source", "track", "embed", "base", "col", "wbr",
                       "area", "param"):
            self._stack.append(tag)

    def handle_startendtag(self, tag: str, attrs_list) -> None:
        self.handle_starttag(tag, attrs_list)
        if self._stack and self._stack[-1] == tag:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("title", "desc"):
            self._capture = None
        if tag == "title":
            self._in_page_title = False
        if tag in self._stack:
            while self._stack:
                t = self._stack.pop()
                if t == "svg" and self._svg:
                    self._svg.pop()
                if t == tag:
                    break

    def handle_data(self, data: str) -> None:
        top = self._stack[-1] if self._stack else ""
        if top == "style":
            self.style_text += data
        elif top == "script":
            self.script_text += data
        if self._capture:
            info, key = self._capture
            info[key]["text"] += data
        elif self._in_page_title:
            self.head_title += data


def _tracked_files(root: Path) -> set[str] | None:
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return {p for p in out.stdout.decode("utf-8", "replace").split("\0") if p}


def check_file(path: Path, root: Path, check_sources: bool = True,
               allow_untracked_prefixes: tuple[str, ...] = ()) -> list[str]:
    text = path.read_text(encoding="utf-8")
    c = _Collector()
    c.feed(text)
    c.close()
    c._check_css(c.style_text, "<style>")
    errors = list(c.errors)
    if JS_NETWORK.search(c.script_text):
        errors.append("E1 読み込み: inline の script が外から読む (fetch / import / Worker / WebSocket 等)")
    # E2
    for i, s in enumerate([s for s in c.svgs if not s["hidden"]], 1):
        t, d = s["title"], s["desc"]
        name = (t["text"].strip()[:30] if t and t["text"].strip() else f"{i} 番目の svg")
        if not t or not t["text"].strip():
            errors.append(f"E2 svg ({name}): 直下の <title> が無いか空")
        if not d or not d["text"].strip():
            errors.append(f"E2 svg ({name}): 直下の <desc> が無いか空")
        if s["attrs"].get("role") != "img":
            errors.append(f"E2 svg ({name}): role=\"img\" が無い")
        refs = s["attrs"].get("aria-labelledby", "").split()
        want = {x["id"] for x in (t, d) if x and x["id"]}
        for key, x in (("title", t), ("desc", d)):
            if x and x["text"].strip() and not x["id"]:
                errors.append(f"E2 svg ({name}): 直下の <{key}> に id が無い (aria-labelledby で指せない)")
        if not refs:
            errors.append(f"E2 svg ({name}): aria-labelledby が無い")
        elif not want or not want.issubset(set(refs)):
            errors.append(f"E2 svg ({name}): aria-labelledby がこの svg の title と desc の id を指していない")
    # E3
    if check_sources:
        src = c.meta.get("diagram-sources", "").strip()
        if not src:
            errors.append("E3 <meta name=\"diagram-sources\"> が無いか空")
        else:
            tracked = _tracked_files(root)
            root_r = root.resolve()
            for raw in [p.strip() for p in src.split(";") if p.strip()]:
                # "@commit" は最後の @ で外す (path 自体に @ を含む場合のため)。"./x" は "x" に正規化して照合する
                head, sep, tail = raw.rpartition("@")
                body = head if sep and re.fullmatch(r"[0-9a-fA-F]{4,40}", tail.strip()) else raw
                rel = str(PurePosixPath(body.strip().replace("\\", "/")))
                pp = PurePosixPath(rel)
                target = (root / rel).resolve()
                if pp.is_absolute() or ".." in pp.parts or (root_r not in target.parents and target != root_r):
                    errors.append(f"E3 diagram-sources が repo の外を指す: {raw}")
                    continue
                if not target.is_file():
                    errors.append(f"E3 diagram-sources の file が無い (directory も不可): {raw}")
                    continue
                if any(rel.startswith(p) for p in allow_untracked_prefixes):
                    continue
                if tracked is None or rel not in tracked:
                    errors.append(f"E3 diagram-sources の file が git で追跡されていない: {raw}")
    # E4
    for ctl in c.tab_controls:
        if not ctl or c.elements.get(ctl) is None:
            errors.append(f"E4 tab の aria-controls '{ctl}' が指す id が無い")
        elif c.roles.get(ctl) != "tabpanel":
            errors.append(f"E4 tab の aria-controls '{ctl}' が role=\"tabpanel\" でない要素を指す")
    controlled = set(c.tab_controls)
    for pid in c.panels:
        if not pid:
            errors.append("E4 id の無い tabpanel がある")
        elif pid not in controlled:
            errors.append(f"E4 tabpanel '{pid}' を指す tab が無い")
    # E5
    if "viewport" not in c.meta:
        errors.append("E5 <meta name=\"viewport\"> が無い")
    if "prefers-color-scheme" not in CSS_COMMENT.sub("", c.style_text):
        errors.append("E5 dark mode (prefers-color-scheme) の指定が無い")
    # E6
    if not c.head_title.strip():
        errors.append("E6 page の <title> が無いか空")
    return list(dict.fromkeys(errors))


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--root", required=True, help="repo の root (diagram-sources の path の基準)")
    ap.add_argument("--no-sources", action="store_true", help="E3 (diagram-sources) を検査しない")
    ap.add_argument("--allow-untracked-prefix", action="append", default=[],
                    help="git で追跡されていなくてよい path の頭 (例: vendor/)")
    args = ap.parse_args(argv)
    root = Path(args.root)
    bad = 0
    for f in args.files:
        p = Path(f)
        if not p.is_file():
            print(f"NG {f}: file が無い")
            bad += 1
            continue
        errs = check_file(p, root, not args.no_sources, tuple(args.allow_untracked_prefix))
        if errs:
            bad += 1
            print(f"NG {f}")
            for e in errs:
                print(f"  - {e}")
        else:
            print(f"OK {f}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
