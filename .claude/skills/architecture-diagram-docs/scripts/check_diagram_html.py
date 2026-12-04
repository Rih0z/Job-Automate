#!/usr/bin/env python3
"""check_diagram_html.py — 図解 HTML (1 概念 1 枚・インライン SVG) の、機械で判定できる決まりを検査する。

使い方:
  python check_diagram_html.py <file.html> [<file.html> ...] --root <repo の root>
         [--no-sources] [--allow-untracked-prefix <prefix> ...] [--template] [--dump-text]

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
  E7 表示する <svg> を含む各 tabpanel に、空でない data-decision-question の要素 (「この図から判断できること」の
     問い) が 1 つ以上ある。tabpanel の外の問いは数えない。
  E8 <meta name="diagram-kind" content="behavior|decision|deployment|index"> がある (無い・他の値は不合格 =
     fail-closed。file 名では決めない)。behavior の page には data-level="impl" の tabpanel (実装の段) があり、
     その中の表示する svg の中に data-impl の要素が 1 つ以上ある。page の全ての data-impl は
     "path:行[-行]@commit" の形で、--no-sources でなければ path は --root の下の追跡された file、commit で
     `git cat-file` で引け、行はその版の行数の中 (--allow-untracked-prefix に当たる path は作業ツリーの file の
     行数で見る = 版の照合はしない)。svg の中の data-impl の要素は、その中の <text> に "<file 名>:<行>" を表示する
     (属性だけで箱に出ない結びつけは不合格)。
  E9 雛形の置き場所の文字が残っていない: "(例)"・"（例"・"= (計算例)"・"0000000"・"path/to/" と、「（」で
     始まる問い。対象 = svg の中の文字・問い・data-impl・diagram-sources・diagram-reader-check。--template で外す
     (雛形そのものの検査用)。
  E10 behavior の page に <meta name="diagram-reader-check" content="<repo 相対 path>"> がある。--no-sources で
     なければ、path は repo 相対で ".." を含まず、設定 (reader_check) の path_regex があればそれに fullmatch し、
     追跡された file でなければならない。設定の relocate があれば、同じ記録が別の状態の dir へ移った場合も
     states の順に探す。使えない時の文言は設定の place_hint を括弧内に出す。記録の中に page の file 名と、
     page の全ての data-decision-question の文 (空白を詰めて照合) がある。答えが合っているかの判定は人と
     agent が行い、script は記録と page の対応だけを見る。
  W1 (警告。exit は変えない) 表示する svg を含む tabpanel の svg の文字に量の無い語 (近い・多い・少ない・一定・
     適宜・など・末尾の「等」。日本語の語だけ)。語の一覧で落とすと言い換えで通るので合否にしない。
  W2 (警告) diagram-sources の entry に "@commit" が無い (設定 sources_commit の exempt_prefixes の頭に一致する
     entry を除く。rule_hint があれば文言の末尾に出す)。
  E11〜E15 は data-diagram-type を持つ表示する <svg> (自分にも祖先にも aria-hidden="true" が無い物) だけに当てる
     (属性の無い図には当てない)。節点 = data-node と data-role を持つ要素、線 = data-edge と data-from・data-to・
     data-label を持つ要素 (両方を持つ要素は線)。値は前後の空白を除いて比べる。
  E11 data-diagram-type が flowchart|dataflow|state|sequence|structure のどれか。data-node が空でなく svg の中で
     一意。data-role が種類の値 (flowchart: start end process decision io / dataflow: external process store /
     state: initial state final / sequence: participant) のどれか (structure は問わない)。線の data-from・data-to が
     同じ svg の節点を指し、data-label が空でない。
  E12 flowchart: decision の節点から出る線が 2 本以上で、ラベル (空白を詰めた物) が互いに違う。
  E13 dataflow: 線の両端の少なくとも片方が process。
  E14 state: initial の節点 (開始の印か、開始の状態そのもの) が 1 つ以上ある。
  E15 sequence: 線の data-order が 1 以上の 10 進の整数 (ASCII の [1-9][0-9]*) で、svg の中で一意。
  W3 (警告) dataflow: process か store の節点に、入る線か出る線が無い (流れが別の図にある時があるので合否にしない)。
  W4 (警告) flowchart: start か end の節点が無い (流れの断片・終わりの無い流れがあるので合否にしない)。
  E9 は data-label の値 (表示する svg の中) も見る。E11〜E15・W3・W4 の文言に入る入力由来の断片は、制御文字を
     空白に替え空白を詰めて、svg の title は 30 字、data-* の値は 60 字までにする。
  --dump-text: 検査せず、tabpanel ごとに id・段・問い・svg の中の <text> の文字だけを出す (図の下の説明と
     <title>・<desc> は出さない)。読み手テストで「図だけ」を渡す時の補助。

設定: この file の 1 つ上 (skill フォルダ) の diagram-check.json (schema "diagram-check/v1")。無ければ既定で動く。
  reader_check.path_regex / reader_check.relocate{template,states} / reader_check.place_hint /
  sources_commit.exempt_prefixes / sources_commit.rule_hint。置き場の値は repo ごとの設定に置き、この script に書かない。

終了コード: 0 = 誤りなし / 1 = 検査の不合格・引数の file が無い・UTF-8 で読めない /
  2 = 引数の誤り (argparse・--root が directory でない)・設定の誤り・内部の誤り。

E7〜E10 は形の必要条件だけを見る。図から実装と判断の材料が読めるかは、skill の手順の読み手テストで決める。

出力: file ごとに "OK <path>" か "NG <path>" と外れた項目。標準ライブラリだけを使う。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import unicodedata
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath

SKILL_DIR = Path(__file__).resolve().parent.parent
CONFIG_NAME = "diagram-check.json"
CONFIG_SCHEMA = "diagram-check/v1"
DEFAULT_PLACE_HINT = "repo で追跡された file に置く"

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


# ---------------------------------------------------------------- 設定 (diagram-check.json)

class ConfigError(Exception):
    """設定の誤り。文は "<キー>: <内容>" の形 (キーは top からの点区切り。構文は (JSON)・top は (top)・file は (file))。"""


class Config:
    """検査に使う設定の値。parse_config が作る。属性は読むだけ。"""

    def __init__(self) -> None:
        self.path_regex = None            # コンパイル済みの正規表現か None
        self.relocate_template = None
        self.relocate_states: tuple[str, ...] = ()
        self.place_hint = DEFAULT_PLACE_HINT
        self.exempt_prefixes: tuple[str, ...] = ()
        self.rule_hint = None


def _err(key: str, msg: str) -> ConfigError:
    return ConfigError(f"{key}: {msg}")


def _check_object(value, key: str, allowed: tuple[str, ...]) -> None:
    if not isinstance(value, dict):
        raise _err(key, "object でない")
    for k in value:
        if k not in allowed:
            raise _err(f"{key}.{k}", "未知のキー")


def _opt_str(obj: dict, name: str, key: str):
    if name not in obj:
        return None
    v = obj[name]
    if not isinstance(v, str):
        raise _err(key, "文字列でない")
    if v == "":
        raise _err(key, "空にできない")
    return v


def parse_config(text: str) -> Config:
    """設定の文字列 (JSON) を検査して Config にする。誤りは ConfigError。file には触れない。"""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        # 元の例外の文は出さない (位置だけ)
        raise ConfigError(f"(JSON): 行 {e.lineno} 列 {e.colno} に構文の誤り")
    except (ValueError, RecursionError):
        raise ConfigError("(JSON): 構文の誤り")
    if not isinstance(data, dict):
        raise _err("(top)", "object でない")
    for k in data:
        if k not in ("schema", "reader_check", "sources_commit"):
            raise _err(k, "未知のキー")
    if "schema" not in data:
        raise _err("schema", "必須のキーが無い")
    if not isinstance(data["schema"], str):
        raise _err("schema", "文字列でない")
    if data["schema"] != CONFIG_SCHEMA:
        raise _err("schema", f"\"{CONFIG_SCHEMA}\" と等しくない")
    cfg = Config()

    if "reader_check" in data:
        rc = data["reader_check"]
        _check_object(rc, "reader_check", ("path_regex", "relocate", "place_hint"))
        if "path_regex" in rc:
            pr = rc["path_regex"]
            if not isinstance(pr, str):
                raise _err("reader_check.path_regex", "文字列でない")
            try:
                cfg.path_regex = re.compile(pr)
            except re.error as e:
                raise _err("reader_check.path_regex", f"正規表現にコンパイルできない ({e})")
        if "relocate" in rc:
            rl = rc["relocate"]
            _check_object(rl, "reader_check.relocate", ("template", "states"))
            if "template" not in rl:
                raise _err("reader_check.relocate.template", "必須のキーが無い")
            tpl = rl["template"]
            if not isinstance(tpl, str):
                raise _err("reader_check.relocate.template", "文字列でない")
            if "{state}" not in tpl or "{rest}" not in tpl:
                raise _err("reader_check.relocate.template", "{state} と {rest} を両方含む必要がある")
            if tpl.startswith("/") or re.match(r"[A-Za-z]:(?:[/\\]|$)", tpl):
                raise _err("reader_check.relocate.template", "/ やドライブ名で始まってはならない")
            stripped = tpl.replace("{state}", "").replace("{rest}", "")
            if "{" in stripped or "}" in stripped:
                raise _err("reader_check.relocate.template", "{state}・{rest} 以外に { や } を含めない")
            if "states" not in rl:
                raise _err("reader_check.relocate.states", "必須のキーが無い")
            sts = rl["states"]
            if not isinstance(sts, list):
                raise _err("reader_check.relocate.states", "配列でない")
            if not sts:
                raise _err("reader_check.relocate.states", "空にできない")
            for i, s in enumerate(sts):
                if not isinstance(s, str) or s == "":
                    raise _err("reader_check.relocate.states", f"要素 {i} が空でない文字列でない")
            cfg.relocate_template = tpl
            cfg.relocate_states = tuple(sts)
            # 依存: relocate には path_regex と、名前付きの group rest が要る
            if cfg.path_regex is None:
                raise _err("reader_check.relocate", "path_regex が要る")
            if "rest" not in cfg.path_regex.groupindex:
                raise _err("reader_check.path_regex", "relocate があるので名前付きの group rest が要る")
        hint = _opt_str(rc, "place_hint", "reader_check.place_hint")
        if hint is not None:
            cfg.place_hint = hint

    if "sources_commit" in data:
        sc = data["sources_commit"]
        _check_object(sc, "sources_commit", ("exempt_prefixes", "rule_hint"))
        if "exempt_prefixes" in sc:
            ex = sc["exempt_prefixes"]
            if not isinstance(ex, list):
                raise _err("sources_commit.exempt_prefixes", "配列でない")
            for i, s in enumerate(ex):
                if not isinstance(s, str) or s == "":
                    raise _err("sources_commit.exempt_prefixes", f"要素 {i} が空でない文字列でない")
            cfg.exempt_prefixes = tuple(ex)
        cfg.rule_hint = _opt_str(sc, "rule_hint", "sources_commit.rule_hint")
    return cfg


def load_config(skill_dir) -> Config:
    """skill フォルダの diagram-check.json を読む。無ければ既定の設定。読めない時は ConfigError ((file))。"""
    path = Path(skill_dir) / CONFIG_NAME
    if not os.path.lexists(str(path)):
        return parse_config(json.dumps({"schema": CONFIG_SCHEMA}))
    try:
        raw = path.read_bytes()
    except OSError:
        raise ConfigError("(file): 読めない")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ConfigError("(file): UTF-8 で読めない")
    return parse_config(text)


def default_config() -> Config:
    """呼ぶたびに skill フォルダの設定 file を読み直す。"""
    return load_config(SKILL_DIR)


# ---------------------------------------------------------------- HTML の収集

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
        # E7・E8・W1・--dump-text: tabpanel ごとの段・問い・svg の文字・data-impl
        self.tabpanels: list[dict] = []
        self._open_panels: list[dict] = []
        self._question: dict | None = None   # 読んでいる問い {"depth", "text", "panel"}
        self._text_depth: list[int] = []      # 開いている svg の <text> の深さ
        self.impl_refs: list[dict] = []       # {"raw", "panel", "in_svg", "depth", "shown"}
        self._open_impl: list[dict] = []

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
                    "depth": len(self._stack) + 1, "nodes": [], "edges": []}
            self._svg.append(info)
            info["visible"] = not any(x["hidden"] for x in self._svg)
            self.svgs.append(info)
        elif self._svg and tag in ("title", "desc") and len(self._stack) == self._svg[-1]["depth"]:
            info = self._svg[-1]
            if info[tag] is None:
                info[tag] = {"id": attrs.get("id", ""), "text": ""}
                self._capture = (info, tag)
        # 節点と線 (一番内側の開いている svg に属する。その svg か祖先が aria-hidden なら数えない)
        if tag != "svg" and self._svg and self._svg[-1]["visible"]:
            if "data-edge" in attrs:
                self._svg[-1]["edges"].append({"from": attrs.get("data-from"), "to": attrs.get("data-to"),
                                               "label": attrs.get("data-label"), "order": attrs.get("data-order")})
            elif "data-node" in attrs:
                self._svg[-1]["nodes"].append({"id": attrs["data-node"], "role": attrs.get("data-role")})
        role = attrs.get("role", "")
        if role == "tab":
            self.tab_controls.append(attrs.get("aria-controls", ""))
        if role == "tabpanel":
            self.panels.append(attrs.get("id", ""))
            panel = {"id": attrs.get("id", ""), "level": attrs.get("data-level", "").strip(),
                     "depth": len(self._stack) + 1, "has_svg": False, "questions": [], "texts": [],
                     "impl_in_svg": 0}
            self.tabpanels.append(panel)
            self._open_panels.append(panel)
        panel = self._open_panels[-1] if self._open_panels else None
        visible_svg = bool(self._svg) and not any(x["hidden"] for x in self._svg)
        if tag == "svg" and panel is not None and visible_svg:
            panel["has_svg"] = True
        if "data-decision-question" in attrs and self._question is None:
            self._question = {"depth": len(self._stack) + 1, "text": "", "panel": panel}
        if "data-impl" in attrs:
            in_svg = visible_svg
            ref = {"raw": attrs["data-impl"], "panel": panel, "in_svg": in_svg,
                   "depth": len(self._stack) + 1, "shown": []}
            self.impl_refs.append(ref)
            self._open_impl.append(ref)
            if panel is not None and in_svg:
                panel["impl_in_svg"] += 1
        if tag == "text" and visible_svg:
            self._text_depth.append(len(self._stack) + 1)
            for ref in self._open_impl:
                ref["shown"].append("")   # <text> ごとに分けて照合する (同じ <text> の中の <tspan> はつなぐ)
            if panel is not None:
                panel["texts"].append("")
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
        depth = len(self._stack)
        while self._open_panels and self._open_panels[-1]["depth"] > depth:
            self._open_panels.pop()
        while self._text_depth and self._text_depth[-1] > depth:
            self._text_depth.pop()
        while self._open_impl and self._open_impl[-1]["depth"] > depth:
            self._open_impl.pop()
        if self._question is not None and self._question["depth"] > depth:
            q = self._question
            if q["panel"] is not None:
                q["panel"]["questions"].append(q["text"].strip())
            self._question = None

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
        if self._question is not None:
            self._question["text"] += data
        if self._text_depth and self._open_panels and self._open_panels[-1]["texts"]:
            self._open_panels[-1]["texts"][-1] += data
        if self._text_depth:
            for ref in self._open_impl:
                if ref["shown"]:
                    ref["shown"][-1] += data


# ---------------------------------------------------------------- git・path の解決

def _tracked_files(root: Path) -> set[str] | None:
    """git で追跡されている file の一覧 (root からの相対 path)。取れなければ None。"""
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return {p for p in out.stdout.decode("utf-8", "replace").split("\0") if p}


VAGUE_WORDS = re.compile(r"近い|多い|少ない|一定|適宜|など|等\s*$")
PLACEHOLDER = re.compile(r"\(例\)|（例|=\s*\(計算例\)|(?<![0-9a-fA-F])0{7}(?![0-9a-fA-F])|path/to/")
DIAGRAM_KINDS = ("behavior", "decision", "deployment", "index")
IMPL_SHAPE = re.compile(r"(?P<a>\d+)(?:-(?P<b>\d+))?")
COMMIT_SHAPE = re.compile(r"[0-9a-fA-F]{7,40}")
LINK_LOOP = "link をたどれない"
# 図の種類 (data-diagram-type) ごとの data-role の値。structure は問わない (None)。
DIAGRAM_TYPES: dict[str, tuple[str, ...] | None] = {
    "flowchart": ("start", "end", "process", "decision", "io"),
    "dataflow": ("external", "process", "store"),
    "state": ("initial", "state", "final"),
    "sequence": ("participant",),
    "structure": None,
}
ORDER_SHAPE = re.compile(r"[1-9][0-9]*")


def _clean(text, limit: int) -> str:
    """文言に入れる入力由来の断片: 制御文字 (Unicode の Cc) を空白に替え、空白を詰めて strip し、limit 字までにする。"""
    s = "".join(" " if unicodedata.category(ch) == "Cc" else ch for ch in (text or ""))
    return " ".join(s.split())[:limit]


def _git_blob_lines(root: Path, commit: str, rel: str) -> int | None:
    """commit の版の rel の行数。引けなければ None。commit の形 (16 進 7〜40 桁) は呼ぶ側が確かめてから渡す。"""
    try:
        out = subprocess.run(["git", "-C", str(root), "cat-file", "-p", f"{commit}:{rel}"],
                             capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return len(out.stdout.decode("utf-8", "replace").splitlines())


def _resolve(p: Path):
    """link をたどって p を解決する。戻り値 (解決した Path か None, 状態)。状態は ok・missing・loop。

    Python の版に依らない判定: resolve(strict=True) が失敗し、かつ p 自身が link などとして在る
    (os.path.lexists) 時を「link をたどれない」(ループと切れた link の両方) とする。
    非 strict の resolve が例外を出すかには頼らない (3.13 から非 strict はループでも例外を出さない)。
    """
    try:
        return p.resolve(strict=True), "ok"
    except (OSError, RuntimeError):
        pass
    if os.path.lexists(str(p)):
        return None, "loop"
    try:
        return p.resolve(), "missing"
    except (OSError, RuntimeError):
        return None, "loop"


def _inside(target: Path, root_r: Path) -> bool:
    return target == root_r or root_r in target.parents


def _is_absolute_like(rel: str) -> bool:
    # ドライブ名は [A-Za-z]: の後が / か バックスラッシュ か末尾の時だけ ("a:b.md" は相対 path)
    return rel.startswith("/") or re.match(r"[A-Za-z]:(?:[/\\]|$)", rel) is not None


def _resolve_reader_check(root: Path, rc: str, tracked: set[str] | None, cfg: Config) -> tuple[str | None, str]:
    """記録の path を解決する。(見つけた repo 相対 path か None, 理由)。

    理由は、repo 相対でない → `..` を含む → 置き場の形に合わない の順に最初に当たったもの。
    候補は、指定された path、続いて relocate の states の順に差し込んだ path。最初に在る file を採る。
    root の外に出る候補 (外を指す link を通るものを含む) は採らない。
    """
    rel = str(PurePosixPath(rc.replace("\\", "/")))
    if _is_absolute_like(rel):
        return None, "repo 相対でない"
    if ".." in PurePosixPath(rel).parts:
        return None, "`..` を含む"
    cands = [rel]
    if cfg.path_regex is not None:
        m = cfg.path_regex.fullmatch(rel)
        if m is None or (cfg.relocate_template is not None and m.group("rest") is None):
            return None, "置き場の形に合わない"
        if cfg.relocate_template is not None:
            cands += [cfg.relocate_template.replace("{state}", st).replace("{rest}", m.group("rest"))
                      for st in cfg.relocate_states]
    root_r = root.resolve()
    seen = set()
    for raw_cand in cands:
        # 差し込んだ候補にも最初と同じ確かめ (区切りの正規化・絶対 path と .. は捨てる) を当てる
        cand = str(PurePosixPath(raw_cand.replace("\\", "/")))
        if cand in seen or _is_absolute_like(cand) or ".." in PurePosixPath(cand).parts:
            continue
        seen.add(cand)
        target, state = _resolve(root / cand)
        if state != "ok" or not _inside(target, root_r) or not target.is_file():
            continue
        if tracked is None:
            return None, "git の追跡を確かめられない"
        if cand not in tracked:
            return None, "git で追跡されていない"
        return cand, ""
    return None, "file が無い"


def _check_impl_ref(raw: str, root: Path, check_sources: bool, allow_untracked_prefixes: tuple[str, ...],
                    tracked: set[str] | None) -> list[str]:
    """data-impl="path:行[-行]@commit" を 1 つ検査する (E8)。"""
    head, sep, commit = raw.strip().rpartition("@")
    path_part, sep2, lines = head.rpartition(":")
    m = IMPL_SHAPE.fullmatch(lines)
    if not sep or not sep2 or not path_part or not m or not COMMIT_SHAPE.fullmatch(commit):
        return [f"E8 data-impl の形が違う (path:行[-行]@commit): {raw}"]
    a = int(m.group("a"))
    b = int(m.group("b") or a)
    if a < 1 or b < a:
        return [f"E8 data-impl の行の範囲が正しくない: {raw}"]
    if not check_sources:
        return []
    rel = str(PurePosixPath(path_part.strip().replace("\\", "/")))
    pp = PurePosixPath(rel)
    root_r = root.resolve()
    if pp.is_absolute() or ".." in pp.parts:
        return [f"E8 data-impl が repo の外を指す: {raw}"]
    target, state = _resolve(root / rel)
    if state == "loop":
        return [f"E8 data-impl の path が{LINK_LOOP} (link のループか切れた link): {raw}"]
    if target is None or not _inside(target, root_r) or target == root_r:
        return [f"E8 data-impl が repo の外を指す: {raw}"]
    if any(rel.startswith(p) for p in allow_untracked_prefixes):
        if not target.is_file():
            return [f"E8 data-impl の file が無い: {raw}"]
        n = len(target.read_text(encoding="utf-8", errors="replace").splitlines())
    else:
        if tracked is None or rel not in tracked:
            return [f"E8 data-impl の file が git で追跡されていない: {raw}"]
        n = _git_blob_lines(root, commit, rel)
        if n is None:
            return [f"E8 data-impl の commit で file を引けない: {raw}"]
    if b > n:
        return [f"E8 data-impl の行がその版の行数 ({n} 行) の外: {raw}"]
    return []


def _svg_name(s: dict, i: int) -> str:
    t = s["title"]
    name = _clean(t["text"], 30) if t else ""
    return name or f"{i} 番目の svg"


def _typed_svgs(c: _Collector) -> list[tuple[dict, str]]:
    """data-diagram-type を持つ表示する svg と、文言に使う名前 (祖先の aria-hidden も除いた、表示する svg の中の順番。E2 の番号とは違うことがある)。"""
    out = []
    shown = [s for s in c.svgs if s["visible"]]
    for i, s in enumerate(shown, 1):
        if "data-diagram-type" in s["attrs"]:
            out.append((s, _svg_name(s, i)))
    return out


def _strip(v):
    return v.strip() if isinstance(v, str) else None


def _typed_errors(s: dict, name: str) -> list[str]:
    """E11〜E15 (副作用の無い関数)。s は _Collector の svg の info。"""
    errs = []
    dtype = s["attrs"]["data-diagram-type"].strip()
    if dtype not in DIAGRAM_TYPES:
        return [f"E11 svg ({name}): data-diagram-type の値が違う ({'|'.join(DIAGRAM_TYPES)} のどれか): "
                f"「{_clean(dtype, 60)}」"]
    allowed = DIAGRAM_TYPES[dtype]
    roles: dict[str, str] = {}
    for n in s["nodes"]:
        nid = n["id"].strip()
        role = _strip(n["role"])
        if not nid:
            errs.append(f"E11 svg ({name}): data-node が空")
            continue
        if nid in roles:
            errs.append(f"E11 svg ({name}): data-node の id が重なる: 「{_clean(nid, 60)}」")
            continue
        roles[nid] = role or ""
        if allowed is not None and role not in allowed:
            errs.append(f"E11 svg ({name}): 節点「{_clean(nid, 60)}」の data-role が {dtype} の値でない "
                        f"({'|'.join(allowed)} のどれか): 「{_clean(role, 60)}」")
    edges = []
    for e in s["edges"]:
        src, dst, label = _strip(e["from"]), _strip(e["to"]), _strip(e["label"])
        if src is None or dst is None:
            errs.append(f"E11 svg ({name}): 線に data-from か data-to が無い (ラベル「{_clean(label, 60)}」)")
        else:
            for end in (src, dst):
                if end not in roles:
                    errs.append(f"E11 svg ({name}): 線の端「{_clean(end, 60)}」が、この svg の節点 (data-node) に無い")
        if not label:
            errs.append(f"E11 svg ({name}): 線「{_clean(src, 60)} → {_clean(dst, 60)}」の data-label が無いか空")
        edges.append((src, dst, label or "", _strip(e["order"])))
    if dtype == "flowchart":
        for nid, role in roles.items():
            if role != "decision":
                continue
            outs = [" ".join(lab.split()) for (src, _d, lab, _o) in edges if src == nid]
            if len(outs) < 2:
                errs.append(f"E12 svg ({name}): 判断「{_clean(nid, 60)}」から出る線が 2 本未満 ({len(outs)} 本)")
            for lab in sorted({x for x in outs if outs.count(x) > 1}):
                errs.append(f"E12 svg ({name}): 判断「{_clean(nid, 60)}」から出る線のラベルが重なる: 「{_clean(lab, 60)}」")
    elif dtype == "dataflow":
        for src, dst, lab, _o in edges:
            if src in roles and dst in roles and roles[src] != "process" and roles[dst] != "process":
                errs.append(f"E13 svg ({name}): 線「{_clean(src, 60)} → {_clean(dst, 60)}」の両端が処理 (process) でない")
    elif dtype == "state":
        if "initial" not in roles.values():
            errs.append(f"E14 svg ({name}): 開始の状態 (data-role=\"initial\") の節点が無い")
    elif dtype == "sequence":
        seen = set()
        for src, dst, lab, order in edges:
            if order is None or not ORDER_SHAPE.fullmatch(order):
                errs.append(f"E15 svg ({name}): メッセージ「{_clean(lab, 60)}」の data-order が 1 以上の整数でない: "
                            f"「{_clean(order, 60)}」")
            elif order in seen:
                errs.append(f"E15 svg ({name}): data-order が重なる: {order}")
            else:
                seen.add(order)
    return errs


def _typed_warnings(s: dict, name: str) -> list[str]:
    """W3・W4 (副作用の無い関数)。"""
    dtype = s["attrs"]["data-diagram-type"].strip()
    roles = {}
    for n in s["nodes"]:
        nid = n["id"].strip()
        if nid and nid not in roles:
            roles[nid] = _strip(n["role"]) or ""
    edges = [(_strip(e["from"]), _strip(e["to"])) for e in s["edges"]]
    out = []
    if dtype == "flowchart":
        for want in ("start", "end"):
            if want not in roles.values():
                out.append(f"W4 svg ({name}): {want} の節点が無い (流れの断片なら図の中で書く)")
    elif dtype == "dataflow":
        for nid, role in roles.items():
            if role not in ("process", "store"):
                continue
            has_in = any(d == nid for _s, d in edges)
            has_out = any(src == nid for src, _d in edges)
            if not (has_in and has_out):
                out.append(f"W3 svg ({name}): 節点 '{_clean(nid, 60)}' ({role}) に入る線か出る線が無い "
                           f"(流れが別の図にあるなら図の中で書く)")
    return out


def _collect(path: Path) -> _Collector:
    c = _Collector()
    c.feed(path.read_text(encoding="utf-8"))
    c.close()
    return c


def _is_hex_commit(tail: str) -> bool:
    """diagram-sources の "@" の後ろが commit (16 進 4〜40 桁) か。"""
    return re.fullmatch(r"[0-9a-fA-F]{4,40}", tail.strip()) is not None


def _has_commit(raw: str) -> bool:
    head, sep, tail = raw.rpartition("@")
    return bool(sep) and _is_hex_commit(tail)


def _exempt_source(raw: str, cfg: Config) -> bool:
    n = raw.replace("\\", "/")
    if n.startswith("./"):
        n = n[2:]   # 先頭の ./ は 1 回だけ外す (.docs/ の . は外さない)
    return any(n.startswith(p) for p in cfg.exempt_prefixes)


def warnings_of(path: Path, *, config: Config | None = None) -> list[str]:
    """W1: svg を含む tabpanel の図の文字の、量の無い語。W2: commit の無い sources (exit は変えない)。"""
    cfg = config if config is not None else default_config()
    out = []
    c = _collect(path)
    for raw in [x.strip() for x in c.meta.get("diagram-sources", "").split(";") if x.strip()]:
        if not _has_commit(raw) and not _exempt_source(raw, cfg):
            msg = f"W2 diagram-sources に読んだ commit が無い: {raw} (path@commit で書く)"
            if cfg.rule_hint:
                msg += f" {cfg.rule_hint}"
            out.append(msg)
    for p in c.tabpanels:
        if not p["has_svg"]:
            continue
        for t in p["texts"]:
            t = " ".join(t.split())
            if t and VAGUE_WORDS.search(t):
                out.append(f"W1 tabpanel '{p['id']}' の図の文字に量の無い語: 「{t}」 (式・値・回数・時点に置き換える)")
    for s, name in _typed_svgs(c):
        if s["attrs"]["data-diagram-type"].strip() in DIAGRAM_TYPES:
            out.extend(_typed_warnings(s, name))
    return list(dict.fromkeys(out))


def dump_text(path: Path) -> str:
    """tabpanel ごとに段・問い・svg の中の <text> の文字だけを返す (図の下の説明・title・desc を含めない)。"""
    lines = [f"# {path.name}"]
    for p in _collect(path).tabpanels:
        lines.append(f"## tabpanel {p['id'] or '(id 無し)'} (段: {p['level'] or '-'})")
        for q in p["questions"]:
            lines.append(f"問い: {q}")
        for t in p["texts"]:
            t = " ".join(t.split())
            if t:
                lines.append(t)
    return "\n".join(lines)


def check_file(path: Path, root: Path, check_sources: bool = True,
               allow_untracked_prefixes: tuple[str, ...] = (), allow_placeholders: bool = False,
               *, config: Config | None = None) -> list[str]:
    cfg = config if config is not None else default_config()
    c = _collect(path)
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
    tracked = _tracked_files(root) if check_sources else None
    # E3
    if check_sources:
        src = c.meta.get("diagram-sources", "").strip()
        if not src:
            errors.append("E3 <meta name=\"diagram-sources\"> が無いか空")
        else:
            root_r = root.resolve()
            for raw in [p.strip() for p in src.split(";") if p.strip()]:
                # "@commit" は最後の @ で外す (path 自体に @ を含む場合のため)。"./x" は "x" に正規化して照合する
                head, sep, tail = raw.rpartition("@")
                body = head if sep and _is_hex_commit(tail) else raw
                rel = str(PurePosixPath(body.strip().replace("\\", "/")))
                pp = PurePosixPath(rel)
                if pp.is_absolute() or ".." in pp.parts:
                    errors.append(f"E3 diagram-sources が repo の外を指す: {raw}")
                    continue
                target, state = _resolve(root / rel)
                if state == "loop":
                    errors.append(f"E3 diagram-sources の path が{LINK_LOOP} (link のループか切れた link): {raw}")
                    continue
                if target is None or not _inside(target, root_r):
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
    # E7
    for p in c.tabpanels:
        if p["has_svg"] and not any(q for q in p["questions"]):
            errors.append(f"E7 tabpanel '{p['id']}' に、この図から判断できる問い (data-decision-question) が無いか空")
    # E8
    kind = c.meta.get("diagram-kind")
    if kind not in DIAGRAM_KINDS:
        errors.append(f"E8 <meta name=\"diagram-kind\"> が無いか値が違う ({'|'.join(DIAGRAM_KINDS)} のどれか): "
                      f"{kind!r}")
    if kind == "behavior":
        impl_panels = [p for p in c.tabpanels if p["level"] == "impl"]
        if not impl_panels:
            errors.append("E8 実装の段 (data-level=\"impl\" の tabpanel) が無い")
        elif not any(p["impl_in_svg"] for p in impl_panels):
            errors.append("E8 実装の段の svg の中に data-impl (path:行@commit) の要素が無い")
    for ref in c.impl_refs:
        errs = _check_impl_ref(ref["raw"], root, check_sources, allow_untracked_prefixes, tracked)
        errors.extend(errs)
        if ref["in_svg"] and not errs:
            head = ref["raw"].strip().rpartition("@")[0]
            path_part, _, lines = head.rpartition(":")
            label = f"{PurePosixPath(path_part.replace(chr(92), '/')).name}:{lines}"
            pat = re.compile(r"(?<![A-Za-z0-9_.-])" + re.escape(re.sub(r"\s+", "", label)) + r"(?![0-9])")
            if not any(pat.search(" ".join(t.split())) for t in ref["shown"]):
                errors.append(f"E8 data-impl の箱に file:行 が表示されていない (図の中の文字に「{label}」を書く): "
                              f"{ref['raw']}")
    # E9
    if not allow_placeholders:
        texts = [t for p in c.tabpanels for t in p["texts"]] + [r["raw"] for r in c.impl_refs]
        texts += [c.meta.get("diagram-sources", ""), c.meta.get("diagram-reader-check", "")]
        texts += [_clean(e["label"], 10 ** 6) for s in c.svgs if s["visible"] for e in s["edges"] if e["label"]]
        questions = [q for p in c.tabpanels for q in p["questions"]]
        for t in texts + questions:
            m = PLACEHOLDER.search(t)
            if m:
                errors.append(f"E9 雛形の置き場所の文字が残っている: 「{' '.join(t.split())[:60]}」 ({m.group(0)})")
        for q in questions:
            if q.startswith("（"):
                errors.append(f"E9 問いが雛形の置き場所のまま (「（」で始まる): 「{q[:60]}」")
    # E10
    if kind == "behavior":
        rc = c.meta.get("diagram-reader-check", "").strip()
        if not rc:
            errors.append("E10 <meta name=\"diagram-reader-check\"> (読み手テストの記録の path) が無いか空")
        elif check_sources:
            found, why = _resolve_reader_check(root, rc, tracked, cfg)
            if found is None:
                errors.append(f"E10 diagram-reader-check の記録が使えない ({why}。{cfg.place_hint}): {rc}")
            else:
                record = re.sub(r"\s+", "", (root / found).read_text(encoding="utf-8", errors="replace"))
                if path.name not in record:
                    errors.append(f"E10 読み手テストの記録に、この page の file 名 ({path.name}) が無い: {found}")
                for q in [q for p in c.tabpanels for q in p["questions"] if q]:
                    if re.sub(r"\s+", "", q) not in record:
                        errors.append(f"E10 読み手テストの記録に、この page の問いの原文が無い: 「{q[:60]}」 ({found})")
    # E11〜E15
    for s, name in _typed_svgs(c):
        errors.extend(_typed_errors(s, name))
    return list(dict.fromkeys(errors))


# ---------------------------------------------------------------- CLI

def _mask_root(text: str, root_arg: str) -> str:
    """文の中の root の綴り (引数の値・resolve()・realpath × / 区切り・\\ 区切り) を <root> に置き換える。"""
    spells = set()
    bases = [root_arg]
    for fn in (lambda r: str(Path(r).resolve()), os.path.realpath):
        try:
            bases.append(fn(root_arg))
        except (OSError, RuntimeError, ValueError):
            pass
    for base in bases:
        b = base.rstrip("/\\") or base
        for v in (b, b.replace("\\", "/"), b.replace("/", "\\")):
            spells.add(v)
            spells.add(v.replace("\\", "\\\\"))   # repr に出る二重の \
    spells = {s for s in spells if s not in ("", ".", "..")}
    if not spells:
        return text
    flags = re.IGNORECASE if os.name == "nt" else 0
    pat = re.compile("|".join(re.escape(s) for s in sorted(spells, key=len, reverse=True)), flags)
    return pat.sub("<root>", text)


def _read_problem(p: Path) -> str | None:
    """引数の file の読めない理由 (表示の文)。読めれば None。"""
    try:
        if not p.is_file():
            return "file が無い"
    except OSError:
        return "file が無い"
    try:
        p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return "UTF-8 で読めない"
    except OSError:
        return "読めない"
    return None


def _run(args, root: Path, cfg: Config) -> int:
    bad = 0
    if args.dump_text:
        # 5c3e8342 と同じ順: 読めない file の NG の行を先に全部、続いて読めた file の出力
        problems = [(f, _read_problem(Path(f))) for f in args.files]
        for f, why in problems:
            if why:
                print(f"NG {f}: {why}")
                bad += 1
        for f, why in problems:
            if not why:
                print(dump_text(Path(f)))
        return 1 if bad else 0
    for f in args.files:
        p = Path(f)
        why = _read_problem(p)
        if why:
            print(f"NG {f}: {why}")
            bad += 1
            continue
        errs = check_file(p, root, not args.no_sources, tuple(args.allow_untracked_prefix), args.template,
                          config=cfg)
        if errs:
            bad += 1
            print(f"NG {f}")
            for e in errs:
                print(f"  - {e}")
        else:
            print(f"OK {f}")
        for w in warnings_of(p, config=cfg):
            print(f"  - {w}")
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if reconf is not None:
            try:
                reconf(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--root", required=True, help="repo の root (diagram-sources の path の基準)")
    ap.add_argument("--no-sources", action="store_true", help="E3 (diagram-sources) を検査しない")
    ap.add_argument("--allow-untracked-prefix", action="append", default=[],
                    help="git で追跡されていなくてよい path の頭 (例: .oss/)")
    ap.add_argument("--template", action="store_true",
                    help="雛形そのものの検査: E9 (置き場所の文字) を外す")
    ap.add_argument("--dump-text", action="store_true",
                    help="検査せず、tabpanel ごとに問いと svg の中の文字だけを出す (読み手テストの補助)")
    args = ap.parse_args(argv)
    root = Path(args.root)
    try:
        root_ok = root.is_dir()
    except OSError:
        root_ok = False
    if not root_ok:
        print("引数の誤り: --root が directory でない", file=sys.stderr)
        return 2
    try:
        cfg = default_config()   # 設定は 1 回だけ読み、check_file と warnings_of に渡す
    except ConfigError as e:
        print(f"設定の誤り: {CONFIG_NAME}: {e}", file=sys.stderr)
        return 2
    try:
        return _run(args, root, cfg)
    except Exception as e:  # noqa: BLE001 — 想定外の例外は traceback でなく 1 行にする
        print(f"内部の誤り: {type(e).__name__}: {_mask_root(str(e), args.root)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
