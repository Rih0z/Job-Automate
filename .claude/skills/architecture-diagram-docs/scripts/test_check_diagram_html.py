#!/usr/bin/env python3
"""check_diagram_html.py（図解 HTML の検査）の試験（標準ライブラリ unittest。Python 3.8 の構文で読める）。

実行: python -X utf8 -B .claude/skills/architecture-diagram-docs/scripts/test_check_diagram_html.py
     （repo の root から。pytest でも回る: python -m pytest <この file>）

正本 = .tmp/plans/2026-11-28-doc-writing-and-diagram-plan-v5.md の「段 A」（A1 の契約 C-xx・N-xx）と
「テスト戦略 / 段 A1」。互換化した script は、skill フォルダ（scripts/ の 1 つ上）の diagram-check.json で
置き場の値を受ける。この file の期待は、移植元の試験（別の repo の pytest。74 関数・parametrize を開いて 126 件）の
E コードと一般の語の文言の手がかりを写したものと、計画の条項から導いたもの。実装から導いた期待は無い。

置き場の値は合成の設定 SYN_CONFIG（path_regex・relocate・place_hint・exempt_prefixes）で表す。
in-process の試験は config= で、CLI の試験は tmp の skill フォルダに script と合成の設定を置いて渡す。

移植（126 件。同名のメソッドに移した。★ = 名前か期待を合成の値に合わせて変えたもの）:
  test_valid_page_has_no_errors, test_external_anchor_link_is_allowed,
  test_aria_hidden_svg_is_not_checked, test_data_uri_and_fragment_are_allowed,
  test_source_with_commit_suffix_is_accepted, test_source_path_with_at_sign_and_no_commit,
  test_template_passes_without_sources, test_template_copied_without_filling_fails,
  test_e1_rejects_loading_outside_the_file（19 件）, test_e1_rejects_base_and_meta_refresh（2 件）,
  test_e1_rejects_css_url_and_import（5 件）, test_e1_rejects_inline_style_attribute_url,
  test_e1_rejects_network_in_inline_script（12 件）, test_e2_missing_title, test_e2_missing_desc,
  test_e2_title_only_inside_a_child_is_not_enough, test_e2_title_or_desc_without_id（2 件）,
  test_e2_missing_role_img, test_e2_missing_aria_labelledby,
  test_e2_aria_labelledby_points_elsewhere, test_e3_missing_meta, test_e3_missing_path,
  test_e3_untracked_file, test_e3_untracked_allowed_by_prefix, test_e3_outside_root_and_directory,
  test_e3_disabled_by_no_sources, test_e4_tab_points_to_missing_panel,
  test_e4_tab_points_to_non_panel, test_e4_panel_not_pointed_by_any_tab, test_e4_panel_without_id,
  test_e5_missing_viewport, test_e5_dark_mode_only_in_comment, test_e6_missing_page_title,
  test_cli_exit_codes_and_messages, test_cli_no_sources_flag,
  test_e7_panel_with_svg_needs_a_question, test_e7_empty_question_is_not_enough,
  test_e7_question_outside_the_panel_does_not_count, test_e7_panel_without_svg_needs_no_question,
  test_e7_aria_hidden_svg_alone_needs_no_question, test_e8_page_without_impl_panel,
  test_e8_impl_panel_without_data_impl, test_e8_data_impl_outside_the_svg_does_not_count,
  test_e8_only_behavior_pages_need_impl_and_reader_check（3 件）,
  test_e8_file_name_index_does_not_exempt_a_behavior_page,
  test_e8_missing_or_unknown_kind_fails_closed（4 件）, test_e8_bad_data_impl（10 件）,
  test_e8_bad_data_impl_in_another_panel_is_reported, test_e8_data_impl_line_range_ok,
  test_e8_old_commit_line_count_is_used, test_e8_untracked_prefix_checks_working_file_lines,
  test_e8_no_sources_checks_only_the_shape, test_w1_vague_words_warn_but_do_not_fail,
  test_w1_not_raised_for_concrete_text, test_dump_text_prints_only_text_inside_the_svg,
  test_e8_data_impl_box_must_show_file_and_line, test_e8_file_line_only_in_caption_is_not_enough,
  test_e9_template_placeholder_left_in_the_figure（4 件）, test_e9_placeholder_path_and_zero_commit,
  test_e9_concrete_calculation_example_is_allowed, test_e10_behavior_page_needs_reader_check_record,
  test_e10_reader_check_record_must_be_tracked,
  test_e10_record_must_name_the_page_and_quote_every_question,
  test_e10_record_follows_issue_moved_to_close,
  test_w1_covers_non_impl_panels_and_w2_sources_without_commit,
  test_e8_label_split_by_tspan_is_accepted, test_e8_label_must_not_match_a_longer_line_number,
  test_e8_next_text_starting_with_a_digit_does_not_break_the_label,
  test_e8_label_needs_a_boundary_before_the_file_name, test_e8_label_after_a_directory_is_accepted,
  test_e9_long_number_with_zeros_is_not_a_placeholder,
  test_e8_label_after_a_number_and_space_is_accepted
  ★ 移植元の test_e10_record_must_be_under_issue_*（記録が置き場の dir の下にあることを求める 1 件）
    → test_e10_record_must_be_under_the_records_place
    （移植元は他 repo の置き場の dir 名を E10 の文言に求める。合成の place_hint「records の evidence に置く」の
      語 evidence を求める形に置き換えた。メソッド名も他 repo の dir 名を含むので変えた）
  ★ 移植元の test_e10_record_directly_under_*_without_issue_dir_fails（Issue の dir の無い直下の記録を落とす 1 件）
    → test_e10_record_directly_under_the_place_without_a_subdir_fails（同じ理由。期待は同じ）
  置き場の path だけを合成の records/{open,closed}/evidence に替えた物（期待の文言は同じ）:
    test_e10_* の全部と test_w1_covers_non_impl_panels_and_w2_sources_without_commit

今の試験（35 メソッド・69 件）のうち、移植した 126 件に含まれないもの: K = 0 件。
  今の 34 メソッド（件数の試験を除く）は、すべて移植元の 74 関数に同名であり、それらの 69 件は 126 件の一部。
  （今の試験の test_template_passes_without_sources は allow_placeholders を使わない旧い形だった。
   移植元の形〈allow_placeholders=True〉で置き換えたので、同じ名前の 1 件として数える。）

追加（計画の対応表の試験。件数は test_case_count_matches_origin の期待と一致）:
  1 件ずつ: test_unreadable_config_file, test_config_file_location_and_default, test_bom_config_is_read,
    test_json_syntax_error_reports_line_and_column_only, test_config_argument_overrides_default,
    test_check_file_raises_config_error_in_process, test_default_config_reloads,
    test_record_path_normalization, test_absolute_record_path_rejected, test_reason_precedence,
    test_dotdot_rejected_even_if_normalized_target_exists, test_path_regex_mismatch,
    test_relocate_order_and_found, test_relocate_candidate_outside_root_excluded,
    test_relocate_candidate_with_dotdot_is_dropped,
    test_tracking_unavailable, test_untracked_and_case_sensitive, test_missing_record,
    test_no_config_accepts_any_tracked_record, test_non_utf8_record_is_read_with_replace,
    test_w2_default, test_w2_exempt_prefix_normalization, test_w2_rule_hint, test_cli_exit_codes,
    test_missing_and_non_utf8_argument, test_argparse_error_exit2, test_root_not_directory_exit2,
    test_bad_config_exit2_check_and_dump, test_dump_text_contract, test_streams_are_utf8,
    test_result_line_shows_argument_as_given, test_crlf_same_result,
    test_symlinked_argument_is_followed, test_checker_writes_nothing, test_no_network,
    test_w1_japanese_only, test_no_repo_specific_words, test_script_parses_as_python38,
    test_bundled_template_is_clean（39 件）
  subTest（PARAMETRIZED に値の数で登録）: test_parse_config_errors（G-1・schema の表から導いた件数）,
    test_place_hint_on_every_reason（G-2・理由 6 × place_hint 2 = 12 件）,
    test_unexpected_exception_masks_root（G-3・綴り 3 × 区切り 2 × 大小 2 = 12 件）,
    test_symlink_loop（G-4・E10・E3・E8 の 3 件）
"""
import ast
import contextlib
import copy
import importlib.util
import io
import itertools
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SCRIPT = HERE / "check_diagram_html.py"
TEMPLATE = SKILL / "templates" / "concept_diagram.html"
REPO_ROOT = SKILL.parents[2]
THIS_FILE = Path(__file__).resolve()


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # dataclass など、sys.modules を引く処理のため
    spec.loader.exec_module(mod)
    return mod


cdh = _load(SCRIPT, "check_diagram_html")
_COUNTER = itertools.count(1)
# -S: 検査器は標準ライブラリだけで動く。site-packages の .pth が起動のたびに重い package を読む環境があるので、読まない
PYTHON = [sys.executable, "-S", "-B"]

# ---------- 合成の設定（置き場の値）----------
SYN_PATH_REGEX = r"records/(?:open|closed)/evidence/(?P<rest>[^/]+/[^/].*)"
SYN_HINT = "records の evidence に置く"
DEFAULT_HINT = "repo で追跡された file に置く"
SYN_CONFIG = {
    "schema": "diagram-check/v1",
    "reader_check": {
        "path_regex": SYN_PATH_REGEX,
        "relocate": {"template": "records/{state}/evidence/{rest}", "states": ["open", "closed"]},
        "place_hint": SYN_HINT,
    },
    "sources_commit": {"exempt_prefixes": ["docs/"]},
}
MIN_CONFIG = {"schema": "diagram-check/v1"}


def cfg_text(d):
    return json.dumps(d, ensure_ascii=False)


def variant(*ops):
    """SYN_CONFIG の写しに ("set", [キー...], 値) / ("del", [キー...]) を当てた設定を、JSON の文字列で返す。"""
    d = copy.deepcopy(SYN_CONFIG)
    for op in ops:
        path = op[1]
        target = d
        for k in path[:-1]:
            target = target[k]
        if op[0] == "set":
            target[path[-1]] = op[2]
        else:
            del target[path[-1]]
    return cfg_text(d)


# ---------- G-1: schema の表の各行から導く（C-03）----------
def _g1_cases():
    base = ["reader_check", "relocate"]
    tpl = base + ["template"]
    sts = base + ["states"]
    cases = [
        # (top)
        ("top 型の誤り", "[]", "(top)"),
        ("top 未知のキー", variant(("set", ["zzz"], 1)), "zzz"),
        # schema
        ("schema 型の誤り", variant(("set", ["schema"], 1)), "schema"),
        ("schema 欠け", variant(("del", ["schema"])), "schema"),
        ("schema 値の制約 (v1 と等しい)", variant(("set", ["schema"], "diagram-check/v2")), "schema"),
        # reader_check
        ("reader_check 型の誤り", variant(("set", ["reader_check"], "x")), "reader_check"),
        ("reader_check 未知のキー", variant(("set", ["reader_check", "zzz"], 1)), "reader_check.zzz"),
        # reader_check.path_regex
        ("path_regex 型の誤り", variant(("set", ["reader_check", "path_regex"], 1)), "reader_check.path_regex"),
        ("path_regex コンパイルできない", variant(("set", ["reader_check", "path_regex"], "(")),
         "reader_check.path_regex"),
        ("path_regex 依存 (relocate があるのに group rest が無い)",
         variant(("set", ["reader_check", "path_regex"], "records/(open|closed)/evidence/.+")),
         "reader_check.path_regex"),
        # reader_check.relocate
        ("relocate 型の誤り", variant(("set", base, "x")), "reader_check.relocate"),
        ("relocate 未知のキー", variant(("set", base + ["zzz"], 1)), "reader_check.relocate.zzz"),
        ("relocate 依存 (path_regex が無い)", variant(("del", ["reader_check", "path_regex"])),
         "reader_check.relocate"),
        # relocate.template
        ("template 型の誤り", variant(("set", tpl, [])), "reader_check.relocate.template"),
        ("template 欠け", variant(("del", tpl)), "reader_check.relocate.template"),
        ("template {state} が無い", variant(("set", tpl, "records/evidence/{rest}")),
         "reader_check.relocate.template"),
        ("template {rest} が無い", variant(("set", tpl, "records/{state}/evidence/x")),
         "reader_check.relocate.template"),
        ("template / で始まる", variant(("set", tpl, "/records/{state}/evidence/{rest}")),
         "reader_check.relocate.template"),
        ("template ドライブ名で始まる", variant(("set", tpl, "C:/records/{state}/evidence/{rest}")),
         "reader_check.relocate.template"),
        ("template { が残る", variant(("set", tpl, "records/{state}/{rest}/{")),
         "reader_check.relocate.template"),
        ("template } が残る", variant(("set", tpl, "records/{state}/{rest}/}")),
         "reader_check.relocate.template"),
        # relocate.states
        ("states 型の誤り", variant(("set", sts, "open")), "reader_check.relocate.states"),
        ("states 欠け", variant(("del", sts)), "reader_check.relocate.states"),
        ("states 空", variant(("set", sts, [])), "reader_check.relocate.states"),
        ("states 要素が文字列でない", variant(("set", sts, [1])), "reader_check.relocate.states"),
        ("states 要素が空", variant(("set", sts, [""])), "reader_check.relocate.states"),
        # place_hint
        ("place_hint 型の誤り", variant(("set", ["reader_check", "place_hint"], None)), "reader_check.place_hint"),
        ("place_hint 空", variant(("set", ["reader_check", "place_hint"], "")), "reader_check.place_hint"),
        # sources_commit
        ("sources_commit 型の誤り", variant(("set", ["sources_commit"], "x")), "sources_commit"),
        ("sources_commit 未知のキー", variant(("set", ["sources_commit", "zzz"], 1)), "sources_commit.zzz"),
        # sources_commit.exempt_prefixes
        ("exempt_prefixes 型の誤り", variant(("set", ["sources_commit", "exempt_prefixes"], "docs/")),
         "sources_commit.exempt_prefixes"),
        ("exempt_prefixes 要素が文字列でない", variant(("set", ["sources_commit", "exempt_prefixes"], [1])),
         "sources_commit.exempt_prefixes"),
        ("exempt_prefixes 要素が空", variant(("set", ["sources_commit", "exempt_prefixes"], [""])),
         "sources_commit.exempt_prefixes"),
        # sources_commit.rule_hint
        ("rule_hint 型の誤り", variant(("set", ["sources_commit", "rule_hint"], 1)), "sources_commit.rule_hint"),
        ("rule_hint 空", variant(("set", ["sources_commit", "rule_hint"], "")), "sources_commit.rule_hint"),
        # JSON の構文
        ("JSON の構文の誤り", '{"schema": ', "(JSON)"),
    ]
    return cases


G1_CASES = _g1_cases()

# ---------- G-2: 理由の集合 R × place_hint ----------
G2_REASONS = ["repo 相対でない", "..を含む", "置き場の形に合わない", "git の追跡を確かめられない",
              "git で追跡されていない", "file が無い"]
G2_CASES = [(r, m) for r in G2_REASONS for m in ("既定の place_hint", "設定した place_hint")]
REASON_PATTERN = {
    "repo 相対でない": r"repo 相対でない",
    "..を含む": r"\.\.\W{0,3}を含む",
    "置き場の形に合わない": r"置き場の形に合わない",
    "git の追跡を確かめられない": r"git の追跡を確かめられない",
    "git で追跡されていない": r"git で追跡されていない",
    "file が無い": r"file が無い",
}

# ---------- G-3: 綴りの集合 S（引数の値・resolve()・realpath × 区切り × 大小）----------
G3_CASES = [(src, sep, case) for src in ("引数の値", "resolve", "realpath")
            for sep in ("/", "\\") for case in ("そのまま", "大小を替えた")]

# ---------- G-4: 所の集合 P ----------
G4_CASES = ["E10 の記録の候補", "E3 の diagram-sources", "E8 の data-impl"]

SVG_OK = ('<svg viewBox="0 0 100 50" role="img" aria-labelledby="t1 d1">'
          '<title id="t1">図の題</title><desc id="d1">図の説明</desc>'
          '<defs><marker id="ah"><path d="M0 0L10 5L0 10z"/></marker></defs>'
          '<path d="M0 0H10" style="marker-end:url(#ah)"/></svg>')

# 実装の段 (L3) の svg。data-impl の commit は fixture の repo の HEAD ("{SHA}" を fill() で置き換える)
SVG_IMPL = ('<svg viewBox="0 0 100 50" role="img" aria-labelledby="t9 d9">'
            '<title id="t9">実装の図</title><desc id="d9">実装の説明</desc>'
            '<g data-impl="src/a.py:1@{SHA}"><rect width="10" height="10"/>'
            '<text>should_run() x &gt;= 1</text><text>a.py:1</text></g></svg>')

TABS_OK = ('<div role="tablist"><button role="tab" id="ta" aria-controls="pa">A</button></div>'
           '<section role="tabpanel" id="pa" aria-labelledby="ta" data-level="impl">'
           '<ul><li data-decision-question>いつ動くか</li></ul>' + SVG_IMPL + '</section>')

# 読み手テストの記録: page の file 名と、page の全ての問いの原文を含む (E10)
READER_RECORD = ("対象: fig.html index.html w.html vague.html concrete.html dump.html good.html bad.html nosrc.html\n"
                 "問い: いつ動くか / q\n固定した答え・読み手の答え\n")

DEFAULT_READER = "records/open/evidence/20261125_x/check.md"

E1_LOADING = [
    '<script src="https://cdn.example.com/x.js"></script>',
    '<script src="local.js"></script>',
    '<link rel="stylesheet" href="x.css">',
    '<link rel="stylesheet" href="//cdn.example.com/x.css">',
    '<img src="pic.png" alt="">',
    '<img src="data:image/png;base64,AA" srcset="big.png 2x" alt="">',
    '<picture><source srcset="a.webp"></picture>',
    '<iframe src="https://example.com"></iframe>',
    '<object data="x.svg"></object>',
    '<embed src="x.svg">',
    '<video src="file:///C:/x.mp4"></video>',
    '<video poster="p.png"></video>',
    '<audio><track src="t.vtt"></audio>',
    '<svg viewBox="0 0 1 1" role="img" aria-labelledby="t3 d3"><title id="t3">t</title><desc id="d3">d</desc><use href="other.svg#a"/></svg>',
    '<svg viewBox="0 0 1 1" role="img" aria-labelledby="t4 d4"><title id="t4">t</title><desc id="d4">d</desc><image xlink:href="https://x/y.png"/></svg>',
    '<svg viewBox="0 0 1 1" role="img" aria-labelledby="t5 d5"><title id="t5">t</title><desc id="d5">d</desc><filter><feImage href="x.png"/></filter></svg>',
    '<svg viewBox="0 0 1 1" role="img" aria-labelledby="t6 d6"><title id="t6">t</title><desc id="d6">d</desc><script href="x.js"></script></svg>',
    '<form action="https://example.com/post"></form>',
    '<a href="https://example.com/" ping="https://example.com/track">x</a>',
]
E1_HEAD = ['<base href="https://example.com/">',
           '<meta http-equiv="refresh" content="0; url=https://example.com">']
E1_CSS = ["body{background:url(bg.png)}", "body{background:url('https://x/y.png')}",
          "body{background-image:image-set('http://x/a.png' 1x)}",
          "@import url(https://fonts.example.com/a.css);", '@import "x.css";']
E1_JS = ['fetch("data.json")', "new XMLHttpRequest()", 'import("./m.js")',
         'import x from "https://cdn/x.js"', 'new Worker("w.js")', 'new WebSocket("ws://x")',
         'new EventSource("/s")', 'navigator.sendBeacon("/b")',
         'import "https://evil.example/x.js";',
         'import {\n  a,\n  b\n} from "https://evil.example/m.js";',
         'new Image().src = "http://x/a.png"', 'document.createElement("script")']
E2_NO_ID = [
    '<svg viewBox="0 0 1 1" role="img" aria-labelledby="d9"><title>t</title><desc id="d9">d</desc></svg>',
    '<svg viewBox="0 0 1 1" role="img" aria-labelledby="t9"><title id="t9">t</title><desc>d</desc></svg>',
]
E8_OTHER_KINDS = ["index", "decision", "deployment"]
E8_UNKNOWN_KINDS = [None, "", "concept", "Behavior "]
E8_BAD_IMPL = [
    ("src/a.py@{SHA}", "形"),             # 行番号が無い
    ("src/a.py:1", "形"),                 # commit が無い
    ("src/a.py:x@{SHA}", "形"),           # 行が数でない
    ("src/a.py:0@{SHA}", "行の範囲"),           # 0 行目
    ("src/a.py:2@{SHA}", "行数"),          # その版は 1 行しかない
    ("src/a.py:1-3@{SHA}", "行数"),        # 範囲の終わりが行数を超える
    ("src/a.py:3-2@{SHA}", "行の範囲"),         # 範囲が逆
    ("untracked.py:1@{SHA}", "追跡"),     # 追跡されていない
    ("src/a.py:1@deadbeef", "commit"),    # commit で引けない
    ("../x.py:1@{SHA}", "repo の外"),
]
E9_PLACEHOLDERS = [
    ("should_run() x &gt;= 1", "閾値 = (例)"),
    ("should_run() x &gt;= 1", "閾値 = max(A, B) = (計算例) token"),
    ("いつ動くか", "（例: いつ動くか）"),
    ("いつ動くか", "（この図だけで答えられる問い）"),
]

PARAMETRIZED = {
    # 移植（parametrize の各値）
    "test_e1_rejects_loading_outside_the_file": E1_LOADING,
    "test_e1_rejects_base_and_meta_refresh": E1_HEAD,
    "test_e1_rejects_css_url_and_import": E1_CSS,
    "test_e1_rejects_network_in_inline_script": E1_JS,
    "test_e2_title_or_desc_without_id": E2_NO_ID,
    "test_e8_only_behavior_pages_need_impl_and_reader_check": E8_OTHER_KINDS,
    "test_e8_missing_or_unknown_kind_fails_closed": E8_UNKNOWN_KINDS,
    "test_e8_bad_data_impl": E8_BAD_IMPL,
    "test_e9_template_placeholder_left_in_the_figure": E9_PLACEHOLDERS,
    # 追加（生成規則）
    "test_parse_config_errors": G1_CASES,
    "test_place_hint_on_every_reason": G2_CASES,
    "test_unexpected_exception_masks_root": G3_CASES,
    "test_symlink_loop": G4_CASES,
}
ORIGIN_CASE_COUNT = 126   # 移植元で pytest --collect-only を実行した件数（74 関数・parametrize を開いて 126 件）
K_KEPT_FROM_CURRENT = 0   # 今の 69 件のうち 126 件に含まれない件数（上の docstring）
ADDED_PLAIN_METHODS = 39  # 追加した subTest の無いメソッド（各 1 件）
G1_COUNT = 36             # schema の表から導いた G-1 の件数（行ごとの内訳は _g1_cases）
G2_COUNT = 12
G3_COUNT = 12
G4_COUNT = 3
ADDED_CASES = ADDED_PLAIN_METHODS + G1_COUNT + G2_COUNT + G3_COUNT + G4_COUNT
EXPECTED_TOTAL = ORIGIN_CASE_COUNT + K_KEPT_FROM_CURRENT + ADDED_CASES
EXPECTED_METHODS = 74 + ADDED_PLAIN_METHODS + 4  # 移植 74 関数（2 つは名前を変えたが数は同じ）+ 追加 + 生成規則の 4


def page(body=SVG_OK + TABS_OK, head_extra="", sources="src/a.py@abc123",
         style=":root{--a:#fff}@media (prefers-color-scheme: dark){:root{--a:#000}}",
         title="図の page", viewport=True, script="", kind="behavior", reader=DEFAULT_READER):
    meta_src = '<meta name="diagram-sources" content="%s">' % sources if sources is not None else ""
    if kind is not None:
        meta_src += '<meta name="diagram-kind" content="%s">' % kind
    if reader is not None:
        meta_src += '<meta name="diagram-reader-check" content="%s">' % reader
    vp = '<meta name="viewport" content="width=device-width">' if viewport else ""
    return ('<!doctype html><html><head><meta charset="utf-8">%s<title>%s</title>%s'
            '<style>%s</style>%s</head><body>%s<script>%s</script></body></html>'
            % (vp, title, meta_src, style, head_extra, body, script))


def _panel(inner, level="impl", pid="pb"):
    lv = ' data-level="%s"' % level if level else ""
    return ('<div role="tablist"><button role="tab" id="t%s" aria-controls="%s">B</button></div>'
            '<section role="tabpanel" id="%s" aria-labelledby="t%s"%s>%s</section>'
            % (pid, pid, pid, pid, lv, inner))


def codes(errs):
    return {e.split(" ", 1)[0] for e in errs}


def isolate_skill_dir(test, base):
    """この process の中で回す検査（config= を渡さない check_file・warnings_of・main）が読む skill フォルダを、
    設定 file の無い tmp の dir に差し替える。試験を、その repo の skill フォルダに置いた diagram-check.json に依らせない
    （設定を置いた repo へ写すと、合成の置き場の試験が実物の設定で落ちるため）。"""
    empty = Path(base) / "skill_without_config"
    empty.mkdir()
    patcher = mock.patch.object(cdh, "SKILL_DIR", empty)
    patcher.start()
    test.addCleanup(patcher.stop)


def make_skill(base, name, config=None):
    """base に skill フォルダ（scripts/ に script の写し、1 つ上に diagram-check.json）を作り、script の path を返す。
    config は None（file 無し）・"DIR"（directory）・bytes・str。"""
    skill = Path(base) / name
    (skill / "scripts").mkdir(parents=True)
    script = skill / "scripts" / "check_diagram_html.py"
    shutil.copyfile(str(SCRIPT), str(script))
    cfg = skill / "diagram-check.json"
    if config is None:
        pass
    elif config == "DIR":
        cfg.mkdir()
    elif isinstance(config, bytes):
        cfg.write_bytes(config)
    else:
        cfg.write_text(config, encoding="utf-8")
    return script


def clean_env():
    """GIT_ で始まる変数を除いた環境（hook の中から走らされても外側の index に書かない）。"""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def git_run(repo, *args):
    return subprocess.run(["git"] + list(args), cwd=str(repo), check=True, env=clean_env(), capture_output=True)


def git_commit(repo, msg, *extra):
    """maintenance.auto=false: commit のたびに git が起動する `git maintenance run --auto` を止める（process を減らす）。"""
    git_run(repo, "-c", "user.name=t", "-c", "user.email=test-user", "-c", "commit.gpgsign=false",
            "-c", "maintenance.auto=false", "commit", "-q", "-m", msg, *extra)


def git_head(repo):
    return git_run(repo, "rev-parse", "HEAD").stdout.decode("utf-8").strip()


C46_PATTERNS = (r"第\d+条", r"(?m)(^|/)\d\d_[a-z]")  # C46-DEF この行だけは試験の対象から外す
_SYN = object()


class DiagramHtmlTest(unittest.TestCase):
    # ---------- 準備 ----------
    @classmethod
    def setUpClass(cls):
        """commit 済みの repo の雛形を 1 回だけ作る。試験ごとに git を起動せず、setUp が写しを作る。"""
        if shutil.which("git") is None:
            raise unittest.SkipTest("git が使えない環境（試験は git の repo を作る）")
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.seed = repo = Path(tmp.name) / "repo"
        (repo / "src").mkdir(parents=True)
        (repo / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
        (repo / "untracked.py").write_text("y = 2\n", encoding="utf-8")
        ev = repo / "records" / "open" / "evidence" / "20261125_x"
        ev.mkdir(parents=True)
        (ev / "check.md").write_text(READER_RECORD, encoding="utf-8")
        (repo / "docs").mkdir()
        (repo / "docs" / "check.md").write_text(READER_RECORD, encoding="utf-8")
        try:
            git_run(repo, "init", "-q", "--template=")  # 雛形の hook を写さない
        except (OSError, subprocess.CalledProcessError) as e:
            raise unittest.SkipTest("git init に失敗: %s" % e)
        git_run(repo, "add", "src/a.py", "records/open/evidence/20261125_x/check.md", "docs/check.md")
        git_commit(repo, "init")
        cls.seed_head = git_head(repo)

    def setUp(self):
        saved_git = {k: v for k, v in os.environ.items() if k.startswith("GIT_")}
        for k in saved_git:
            del os.environ[k]
        self.addCleanup(os.environ.update, saved_git)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        isolate_skill_dir(self, self.base)
        self.repo = self.base / "repo"
        shutil.copytree(str(self.seed), str(self.repo))
        self._head = self.seed_head
        self._syn = None
        self.skill_script = self.make_skill("skill", cfg_text(SYN_CONFIG))

    def git(self, *args):
        return git_run(self.repo, *args)

    def commit(self, msg, *extra):
        git_commit(self.repo, msg, *extra)
        self._head = git_head(self.repo)

    def head(self):
        return self._head

    def fill(self, html):
        return html.replace("{SHA}", self.head())

    @property
    def syn(self):
        """合成の設定（lazy。parse_config が無い旧版では、使った試験だけが落ちる）。"""
        if self._syn is None:
            self._syn = cdh.parse_config(cfg_text(SYN_CONFIG))
        return self._syn

    def cfg(self, d):
        return cdh.parse_config(cfg_text(d) if isinstance(d, dict) else d)

    def make_skill(self, name, config=None):
        return make_skill(self.base, name, config)

    def load_module(self, script):
        name = "cdh_copy_%d" % next(_COUNTER)
        mod = _load(script, name)
        self.addCleanup(sys.modules.pop, name, None)
        return mod

    def write_page(self, html, name="fig.html"):
        f = self.repo / name
        f.write_text(self.fill(html), encoding="utf-8")
        return f

    def errors_of(self, html, name="fig.html", check_sources=True, allow_untracked_prefixes=(), config=_SYN):
        f = self.write_page(html, name)
        cfg = self.syn if config is _SYN else config
        return cdh.check_file(f, self.repo, check_sources, allow_untracked_prefixes, config=cfg)

    def e10(self, errs):
        return [e for e in errs if e.startswith("E10")]

    def track(self, rel, text=READER_RECORD, add=True):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            p.write_bytes(text)
        else:
            p.write_text(text, encoding="utf-8")
        if add:
            self.git("add", rel)
        return p

    def run_cli(self, *args, **kw):
        script = kw.get("script") or self.skill_script
        cmd = PYTHON + [str(script)] + list(args)
        env = kw.get("env") or clean_env()
        if kw.get("raw"):
            return subprocess.run(cmd, capture_output=True, env=env, cwd=kw.get("cwd"))
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env=env, cwd=kw.get("cwd"))

    def run_main(self, argv):
        """main をこの process の中で回す。(戻り値または SystemExit の code, stdout, stderr)。"""
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", write_through=True)
        err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", write_through=True)
        rc = None
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = cdh.main(argv)
            except SystemExit as e:
                rc = e.code
        out.flush()
        err.flush()
        return rc, out.buffer.getvalue().decode("utf-8", "replace"), err.buffer.getvalue().decode("utf-8", "replace")

    def symlink_or_skip(self, link, target, directory=False):
        try:
            os.symlink(str(target), str(link), target_is_directory=directory)
        except (OSError, NotImplementedError, AttributeError) as e:
            self.skipTest("symlink を作れない環境: %s" % e)

    # ---------- positive ----------
    def test_valid_page_has_no_errors(self):
        self.assertEqual(self.errors_of(page()), [])

    def test_external_anchor_link_is_allowed(self):
        self.assertEqual(self.errors_of(page(body=SVG_OK + TABS_OK + '<a href="https://example.com/">出典</a>')), [])

    def test_aria_hidden_svg_is_not_checked(self):
        hidden = '<svg width="0" height="0" aria-hidden="true"><defs><marker id="m"/></defs></svg>'
        self.assertEqual(self.errors_of(page(body=hidden + SVG_OK + TABS_OK)), [])

    def test_data_uri_and_fragment_are_allowed(self):
        body = SVG_OK + TABS_OK + '<img src="data:image/png;base64,AAAA" alt="">' + \
            '<svg viewBox="0 0 1 1" role="img" aria-labelledby="t2 d2"><title id="t2">t</title><desc id="d2">d</desc><use href="#ah"/></svg>'
        self.assertEqual(self.errors_of(page(body=body)), [])

    def test_source_with_commit_suffix_is_accepted(self):
        self.assertEqual(self.errors_of(page(sources="src/a.py@0123abc;src/a.py;./src/a.py@abc1234")), [])

    def test_source_path_with_at_sign_and_no_commit(self):
        """path 自体に @ を含む (例 cpython3.11-win-x86@2) 時、commit でない後ろを切らない。"""
        d = self.repo / "x@2"
        d.mkdir()
        (d / "a.py").write_text("q = 1\n", encoding="utf-8")
        self.git("add", "x@2/a.py")
        self.assertEqual(self.errors_of(page(sources="x@2/a.py;x@2/a.py@abc1234")), [])

    def test_template_passes_without_sources(self):
        errs = cdh.check_file(TEMPLATE, REPO_ROOT, False, (), allow_placeholders=True)
        self.assertEqual(errs, [])

    def test_template_copied_without_filling_fails(self):
        """雛形を値を入れずに写しただけの page は E9 (置き場所の文字が残る) で NG。"""
        errs = cdh.check_file(TEMPLATE, REPO_ROOT, False, ())
        self.assertTrue(any(e.startswith("E9") for e in errs), errs)

    # ---------- E1 読み込み ----------
    def test_e1_rejects_loading_outside_the_file(self):
        for snippet in E1_LOADING:
            with self.subTest(snippet=snippet):
                self.assertIn("E1", codes(self.errors_of(page(body=SVG_OK + TABS_OK + snippet))))

    def test_e1_rejects_base_and_meta_refresh(self):
        for head in E1_HEAD:
            with self.subTest(head=head):
                self.assertIn("E1", codes(self.errors_of(page(head_extra=head))))

    def test_e1_rejects_css_url_and_import(self):
        for css in E1_CSS:
            with self.subTest(css=css):
                self.assertIn("E1", codes(self.errors_of(page(style=css + "@media (prefers-color-scheme: dark){}"))))

    def test_e1_rejects_inline_style_attribute_url(self):
        self.assertIn("E1", codes(self.errors_of(
            page(body=SVG_OK + TABS_OK + '<div style="background:url(x.png)"></div>'))))

    def test_e1_rejects_network_in_inline_script(self):
        for js in E1_JS:
            with self.subTest(js=js):
                self.assertIn("E1", codes(self.errors_of(page(script=js))))

    # ---------- E2 svg の title・desc ----------
    def test_e2_missing_title(self):
        svg = '<svg viewBox="0 0 1 1" role="img" aria-labelledby="d9"><desc id="d9">d</desc></svg>'
        self.assertIn("E2", codes(self.errors_of(page(body=svg + TABS_OK))))

    def test_e2_missing_desc(self):
        svg = '<svg viewBox="0 0 1 1" role="img" aria-labelledby="t9"><title id="t9">t</title></svg>'
        self.assertIn("E2", codes(self.errors_of(page(body=svg + TABS_OK))))

    def test_e2_title_only_inside_a_child_is_not_enough(self):
        svg = ('<svg viewBox="0 0 1 1" role="img" aria-labelledby="t9 d9"><g><title id="t9">t</title>'
               '<desc id="d9">d</desc></g></svg>')
        self.assertIn("E2", codes(self.errors_of(page(body=svg + TABS_OK))))

    def test_e2_title_or_desc_without_id(self):
        for svg in E2_NO_ID:
            with self.subTest(svg=svg):
                errs = self.errors_of(page(body=svg + TABS_OK))
                self.assertTrue(any(e.startswith("E2") and "id が無い" in e for e in errs), errs)

    def test_e2_missing_role_img(self):
        svg = '<svg viewBox="0 0 1 1" aria-labelledby="t9 d9"><title id="t9">t</title><desc id="d9">d</desc></svg>'
        self.assertIn("E2", codes(self.errors_of(page(body=svg + TABS_OK))))

    def test_e2_missing_aria_labelledby(self):
        svg = '<svg viewBox="0 0 1 1" role="img"><title id="t9">t</title><desc id="d9">d</desc></svg>'
        errs = self.errors_of(page(body=svg + TABS_OK))
        self.assertTrue(any(e.startswith("E2") and "aria-labelledby が無い" in e for e in errs), errs)

    def test_e2_aria_labelledby_points_elsewhere(self):
        svg = ('<p id="other">x</p><svg viewBox="0 0 1 1" role="img" aria-labelledby="other">'
               '<title id="t9">t</title><desc id="d9">d</desc></svg>')
        self.assertIn("E2", codes(self.errors_of(page(body=svg + TABS_OK))))

    # ---------- E3 diagram-sources ----------
    def test_e3_missing_meta(self):
        self.assertIn("E3", codes(self.errors_of(page(sources=None))))

    def test_e3_missing_path(self):
        self.assertIn("E3", codes(self.errors_of(page(sources="src/nope.py"))))

    def test_e3_untracked_file(self):
        self.assertIn("E3", codes(self.errors_of(page(sources="untracked.py"))))

    def test_e3_untracked_allowed_by_prefix(self):
        self.assertEqual(self.errors_of(page(sources="untracked.py"), allow_untracked_prefixes=("untracked",)), [])

    def test_e3_outside_root_and_directory(self):
        (self.base / "outside_x.py").write_text("z = 3\n", encoding="utf-8")  # 在る file でも root の外は不合格
        errs = self.errors_of(page(sources="../outside_x.py"))
        self.assertTrue(any(e.startswith("E3") and "repo の外" in e for e in errs), errs)
        errs = self.errors_of(page(sources="src"))
        self.assertTrue(any(e.startswith("E3") and "directory" in e for e in errs), errs)

    def test_e3_disabled_by_no_sources(self):
        self.assertEqual(self.errors_of(page(sources=None), check_sources=False), [])

    # ---------- E4 タブ ----------
    def test_e4_tab_points_to_missing_panel(self):
        body = SVG_OK + '<div role="tablist"><button role="tab" aria-controls="nope">A</button></div>'
        errs = self.errors_of(page(body=body))
        self.assertTrue(any(e.startswith("E4") and "指す id が無い" in e for e in errs), errs)

    def test_e4_tab_points_to_non_panel(self):
        body = SVG_OK + '<div role="tablist"><button role="tab" aria-controls="x">A</button></div><div id="x"></div>'
        self.assertIn("E4", codes(self.errors_of(page(body=body))))

    def test_e4_panel_not_pointed_by_any_tab(self):
        body = SVG_OK + TABS_OK + '<section role="tabpanel" id="lonely">y</section>'
        self.assertIn("E4", codes(self.errors_of(page(body=body))))

    def test_e4_panel_without_id(self):
        body = SVG_OK + TABS_OK + '<section role="tabpanel">y</section>'
        errs = self.errors_of(page(body=body))
        self.assertTrue(any(e.startswith("E4") and "id の無い tabpanel" in e for e in errs), errs)

    # ---------- E5・E6 ----------
    def test_e5_missing_viewport(self):
        self.assertIn("E5", codes(self.errors_of(page(viewport=False))))

    def test_e5_dark_mode_only_in_comment(self):
        self.assertIn("E5", codes(self.errors_of(page(style="/* prefers-color-scheme */ body{color:#000}"))))

    def test_e6_missing_page_title(self):
        self.assertIn("E6", codes(self.errors_of(page(title=""))))

    # ---------- CLI（移植）----------
    def test_cli_exit_codes_and_messages(self):
        good = self.write_page(page(), "good.html")
        bad = self.write_page(page(title=""), "bad.html")
        ok = self.run_cli(str(good), "--root", str(self.repo))
        self.assertTrue(ok.returncode == 0 and ok.stdout.startswith("OK "), ok.stdout + ok.stderr)
        ng = self.run_cli(str(good), str(bad), "--root", str(self.repo))
        self.assertTrue(ng.returncode == 1 and "NG " in ng.stdout and "E6" in ng.stdout, ng.stdout)
        missing = self.run_cli(str(self.repo / "none.html"), "--root", str(self.repo))
        self.assertTrue(missing.returncode == 1 and "file が無い" in missing.stdout, missing.stdout)

    def test_cli_no_sources_flag(self):
        f = self.write_page(page(sources=None), "nosrc.html")
        self.assertEqual(self.run_cli(str(f), "--root", str(self.repo)).returncode, 1)
        self.assertEqual(self.run_cli(str(f), "--root", str(self.repo), "--no-sources").returncode, 0)

    # ---------- E7 図ごとの問い ----------
    def test_e7_panel_with_svg_needs_a_question(self):
        errs = self.errors_of(page(body=SVG_OK + TABS_OK + _panel(SVG_IMPL, pid="pq")))
        self.assertTrue(any(e.startswith("E7") and "pq" in e for e in errs), errs)

    def test_e7_empty_question_is_not_enough(self):
        inner = '<ul><li data-decision-question>  </li></ul>' + SVG_IMPL
        errs = self.errors_of(page(body=SVG_OK + TABS_OK + _panel(inner, pid="pe")))
        self.assertTrue(any(e.startswith("E7") and "pe" in e for e in errs), errs)

    def test_e7_question_outside_the_panel_does_not_count(self):
        body = SVG_OK + TABS_OK + '<p data-decision-question>外の問い</p>' + _panel(SVG_IMPL, pid="po")
        errs = self.errors_of(page(body=body))
        self.assertTrue(any(e.startswith("E7") and "po" in e for e in errs), errs)

    def test_e7_panel_without_svg_needs_no_question(self):
        """決定の欄など svg の無い panel は問いを求めない。"""
        self.assertEqual(self.errors_of(page(body=SVG_OK + TABS_OK + _panel("<p>決定の表</p>", level="", pid="pd"))), [])

    def test_e7_aria_hidden_svg_alone_needs_no_question(self):
        hidden = '<svg width="0" height="0" aria-hidden="true"><defs><marker id="m"/></defs></svg>'
        self.assertEqual(self.errors_of(page(body=SVG_OK + TABS_OK + _panel(hidden, level="", pid="ph"))), [])

    # ---------- E8 実装の段 ----------
    def test_e8_page_without_impl_panel(self):
        body = SVG_OK + TABS_OK.replace(' data-level="impl"', '')
        errs = self.errors_of(page(body=body))
        self.assertTrue(any(e.startswith("E8") and "実装の段" in e for e in errs), errs)

    def test_e8_impl_panel_without_data_impl(self):
        body = SVG_OK + TABS_OK.replace('data-impl="src/a.py:1@{SHA}"', 'data-x="1"')
        errs = self.errors_of(page(body=body))
        self.assertTrue(any(e.startswith("E8") and "data-impl" in e for e in errs), errs)

    def test_e8_data_impl_outside_the_svg_does_not_count(self):
        body = SVG_OK + TABS_OK.replace('data-impl="src/a.py:1@{SHA}"', 'data-x="1"').replace(
            '<ul>', '<p data-impl="src/a.py:1@{SHA}">外</p><ul>')
        errs = self.errors_of(page(body=body))
        self.assertTrue(any(e.startswith("E8") and "data-impl" in e for e in errs), errs)

    def test_e8_only_behavior_pages_need_impl_and_reader_check(self):
        body = SVG_OK + TABS_OK.replace(' data-level="impl"', '')
        for kind in E8_OTHER_KINDS:
            with self.subTest(kind=kind):
                self.assertEqual(self.errors_of(page(body=body, kind=kind, reader=None)), [])

    def test_e8_file_name_index_does_not_exempt_a_behavior_page(self):
        body = SVG_OK + TABS_OK.replace(' data-level="impl"', '')
        errs = self.errors_of(page(body=body), name="index.html")
        self.assertTrue(any(e.startswith("E8") and "実装の段" in e for e in errs), errs)

    def test_e8_missing_or_unknown_kind_fails_closed(self):
        for kind in E8_UNKNOWN_KINDS:
            with self.subTest(kind=kind):
                errs = self.errors_of(page(kind=kind))
                self.assertTrue(any(e.startswith("E8") and "diagram-kind" in e for e in errs), errs)

    def test_e8_bad_data_impl(self):
        for ref, needle in E8_BAD_IMPL:
            with self.subTest(ref=ref):
                body = SVG_OK + TABS_OK.replace('src/a.py:1@{SHA}', ref)
                errs = self.errors_of(page(body=body))
                self.assertTrue(any(e.startswith("E8") and needle in e for e in errs), errs)

    def test_e8_bad_data_impl_in_another_panel_is_reported(self):
        inner = ('<ul><li data-decision-question>q</li></ul>'
                 + SVG_IMPL.replace('src/a.py:1@{SHA}', 'src/a.py:9@{SHA}'))
        errs = self.errors_of(page(body=SVG_OK + TABS_OK + _panel(inner, level="", pid="pz")))
        self.assertTrue(any(e.startswith("E8") and "行数" in e for e in errs), errs)

    def test_e8_data_impl_line_range_ok(self):
        (self.repo / "src" / "a.py").write_text("x = 1\ny = 2\nz = 3\n", encoding="utf-8")
        self.commit("b", "-a")
        body = SVG_OK + TABS_OK.replace('src/a.py:1@{SHA}', 'src/a.py:2-3@{SHA}').replace('>a.py:1<', '>a.py:2-3<')
        self.assertEqual(self.errors_of(page(body=body)), [])

    def test_e8_old_commit_line_count_is_used(self):
        """行は data-impl の commit の版で数える (作業ツリーの今の行数ではない)。"""
        old = self.head()
        (self.repo / "src" / "a.py").write_text("x = 1\ny = 2\nz = 3\n", encoding="utf-8")
        self.commit("b", "-a")
        body = SVG_OK + TABS_OK.replace('src/a.py:1@{SHA}', 'src/a.py:3@%s' % old)
        errs = self.errors_of(page(body=body))
        self.assertTrue(any(e.startswith("E8") and "行数" in e for e in errs), errs)

    def test_e8_untracked_prefix_checks_working_file_lines(self):
        body = SVG_OK + TABS_OK.replace('src/a.py:1@{SHA}', 'untracked.py:1@abc1234').replace('>a.py:1<', '>untracked.py:1<')
        self.assertEqual(self.errors_of(page(body=body), allow_untracked_prefixes=("untracked",)), [])
        body2 = SVG_OK + TABS_OK.replace('src/a.py:1@{SHA}', 'untracked.py:5@abc1234')
        errs = self.errors_of(page(body=body2), allow_untracked_prefixes=("untracked",))
        self.assertTrue(any(e.startswith("E8") and "行数" in e for e in errs), errs)

    def test_e8_no_sources_checks_only_the_shape(self):
        body = SVG_OK + TABS_OK.replace('src/a.py:1@{SHA}', 'nowhere.py:9@abc1234').replace('>a.py:1<', '>nowhere.py:9<')
        self.assertEqual(self.errors_of(page(body=body, sources=None), check_sources=False), [])
        body2 = SVG_OK + TABS_OK.replace('src/a.py:1@{SHA}', 'nowhere.py')
        errs = self.errors_of(page(body=body2, sources=None), check_sources=False)
        self.assertTrue(any(e.startswith("E8") and "形" in e for e in errs), errs)

    # ---------- W1・--dump-text ----------
    def test_w1_vague_words_warn_but_do_not_fail(self):
        body = SVG_OK + TABS_OK.replace("should_run() x &gt;= 1", "上限に近い時")
        f = self.write_page(page(body=body), "vague.html")
        r = self.run_cli(str(f), "--root", str(self.repo))
        self.assertTrue(r.returncode == 0 and r.stdout.startswith("OK "), r.stdout)
        self.assertTrue("W1" in r.stdout and "近い" in r.stdout, r.stdout)

    def test_w1_not_raised_for_concrete_text(self):
        f = self.write_page(page(), "concrete.html")
        r = self.run_cli(str(f), "--root", str(self.repo))
        self.assertTrue(r.returncode == 0 and "W1" not in r.stdout, r.stdout)

    def test_dump_text_prints_only_text_inside_the_svg(self):
        body = SVG_OK + TABS_OK.replace('</section>', '<p class="cap">図の下の説明 caption-only</p></section>')
        f = self.write_page(page(body=body), "dump.html")
        r = self.run_cli(str(f), "--root", str(self.repo), "--dump-text")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue("should_run() x >= 1" in r.stdout and "いつ動くか" in r.stdout and "impl" in r.stdout, r.stdout)
        self.assertTrue("caption-only" not in r.stdout and "実装の説明" not in r.stdout, r.stdout)

    # ---------- E8 箱に file:line を表示する・E9 雛形の置き場所・E10 読み手テストの記録・W2 ----------
    def test_e8_data_impl_box_must_show_file_and_line(self):
        body = SVG_OK + TABS_OK.replace('<text>a.py:1</text>', '')
        errs = self.errors_of(page(body=body))
        self.assertTrue(any(e.startswith("E8") and "表示" in e and "a.py:1" in e for e in errs), errs)

    def test_e8_file_line_only_in_caption_is_not_enough(self):
        body = SVG_OK + TABS_OK.replace('<text>a.py:1</text>', '').replace('</section>', '<p>a.py:1</p></section>')
        errs = self.errors_of(page(body=body))
        self.assertTrue(any(e.startswith("E8") and "表示" in e for e in errs), errs)

    def test_e9_template_placeholder_left_in_the_figure(self):
        for old, new in E9_PLACEHOLDERS:
            with self.subTest(new=new):
                body = SVG_OK + TABS_OK.replace(old, new)
                errs = self.errors_of(page(body=body))
                self.assertTrue(any(e.startswith("E9") for e in errs), errs)

    def test_e9_placeholder_path_and_zero_commit(self):
        errs = self.errors_of(page(sources="path/to/source.py@0000000"), check_sources=False)
        self.assertTrue(any(e.startswith("E9") for e in errs), errs)

    def test_e9_concrete_calculation_example_is_allowed(self):
        body = SVG_OK + TABS_OK.replace("should_run() x &gt;= 1", "閾値 = 23552 token (計算例・実測ではない)")
        self.assertEqual(self.errors_of(page(body=body)), [])

    def test_e10_behavior_page_needs_reader_check_record(self):
        errs = self.errors_of(page(reader=None))
        self.assertTrue(any(e.startswith("E10") for e in errs), errs)

    def test_e10_reader_check_record_must_be_tracked(self):
        self.track("records/open/evidence/20261125_x/untracked.md", add=False)
        errs = self.errors_of(page(reader="records/open/evidence/20261125_x/untracked.md"))
        self.assertTrue(any(e.startswith("E10") and "追跡" in e for e in errs), errs)
        errs2 = self.errors_of(page(reader="records/open/evidence/20261125_x/none.md"))
        self.assertTrue(any(e.startswith("E10") for e in errs2), errs2)

    def test_e10_record_must_be_under_the_records_place(self):
        """追跡されている file なら何でも通る抜け道を塞ぐ (README 等を指しても通らない)。
        ★ 移植元は他 repo の置き場の dir 名を文言に求める。ここは合成の place_hint の語 evidence を求める。"""
        errs = self.errors_of(page(reader="docs/check.md"))
        self.assertTrue(any(e.startswith("E10") and "evidence" in e for e in errs), errs)

    def test_e10_record_must_name_the_page_and_quote_every_question(self):
        self.track("records/open/evidence/20261125_x/other.md", "別の page の記録。問い: いつ動くか\n")
        self.track("records/open/evidence/20261125_x/noq.md", "対象: fig.html\n問いは書いていない\n")
        errs = self.errors_of(page(reader="records/open/evidence/20261125_x/other.md"))
        self.assertTrue(any(e.startswith("E10") and "fig.html" in e for e in errs), errs)
        errs2 = self.errors_of(page(reader="records/open/evidence/20261125_x/noq.md"))
        self.assertTrue(any(e.startswith("E10") and "いつ動くか" in e for e in errs2), errs2)

    def test_e10_record_follows_issue_moved_to_close(self):
        """記録の置き場が別の状態の dir へ git mv されても、relocate の states を探して OK のまま。"""
        (self.repo / "records" / "closed").mkdir()
        self.git("mv", "records/open/evidence", "records/closed/evidence")
        self.assertEqual(self.errors_of(page()), [])

    def test_w1_covers_non_impl_panels_and_w2_sources_without_commit(self):
        body = SVG_OK + TABS_OK + _panel('<ul><li data-decision-question>q</li></ul>' + SVG_OK.replace(
            '<title id="t1">', '<text>上限に近い</text><title id="t1">'), level="component", pid="pw")
        f = self.write_page(page(body=body, sources="src/a.py;docs/check.md"), "w.html")
        r = self.run_cli(str(f), "--root", str(self.repo))
        self.assertTrue(r.returncode == 0 and r.stdout.startswith("OK "), r.stdout)
        self.assertTrue("W1" in r.stdout and "近い" in r.stdout, r.stdout)
        self.assertTrue("W2" in r.stdout and "src/a.py" in r.stdout, r.stdout)
        self.assertNotIn("docs/check.md", r.stdout.split("W2", 1)[1])

    # ---------- 箱の表示の照合 (tspan で分けた文字・数字の境界) ----------
    def test_e8_label_split_by_tspan_is_accepted(self):
        body = SVG_OK + TABS_OK.replace('<text>a.py:1</text>', '<text><tspan>a.py</tspan>:1</text>')
        self.assertEqual(self.errors_of(page(body=body)), [])

    def test_e8_label_must_not_match_a_longer_line_number(self):
        body = SVG_OK + TABS_OK.replace('<text>a.py:1</text>', '<text>a.py:19</text>')
        errs = self.errors_of(page(body=body))
        self.assertTrue(any(e.startswith("E8") and "表示" in e for e in errs), errs)

    def test_e8_next_text_starting_with_a_digit_does_not_break_the_label(self):
        body = SVG_OK + TABS_OK.replace('<text>a.py:1</text>', '<text>a.py:1</text><text>2 回目以降</text>')
        self.assertEqual(self.errors_of(page(body=body)), [])

    def test_e8_label_needs_a_boundary_before_the_file_name(self):
        body = SVG_OK + TABS_OK.replace('<text>a.py:1</text>', '<text>ba.py:1</text>')
        errs = self.errors_of(page(body=body))
        self.assertTrue(any(e.startswith("E8") and "表示" in e for e in errs), errs)

    def test_e8_label_after_a_directory_is_accepted(self):
        body = SVG_OK + TABS_OK.replace('<text>a.py:1</text>', '<text>src/a.py:1</text>')
        self.assertEqual(self.errors_of(page(body=body)), [])

    def test_e10_record_directly_under_the_place_without_a_subdir_fails(self):
        """★ 移植元は Issue の dir の無い直下の記録を落とす。合成では rest が「<dir>/<file>」でないもの。"""
        self.track("records/open/evidence/loose.md")
        errs = self.errors_of(page(reader="records/open/evidence/loose.md"))
        self.assertTrue(any(e.startswith("E10") and "evidence" in e for e in errs), errs)

    def test_e9_long_number_with_zeros_is_not_a_placeholder(self):
        body = SVG_OK + TABS_OK.replace("should_run() x &gt;= 1", "上限 10000000 byte")
        self.assertEqual(self.errors_of(page(body=body)), [])

    def test_e8_label_after_a_number_and_space_is_accepted(self):
        body = SVG_OK + TABS_OK.replace('<text>a.py:1</text>', '<text>閾値 = 27648 a.py:1</text>')
        self.assertEqual(self.errors_of(page(body=body)), [])

    # =====================================================================
    # ここから追加（計画の対応表）
    # =====================================================================

    # ---------- 設定の置き場と読み込み（C-01〜C-08）----------
    def test_unreadable_config_file(self):
        """C-08: UTF-8 で読めない設定・directory の設定は、設定の誤り（キーは (file)）で exit 2。"""
        f = self.write_page(page(), "good.html")
        bad_utf8 = cfg_text({"schema": "diagram-check/v1", "reader_check": {"place_hint": "置き場"}}).encode("cp932")
        for label, content, needle in (("cp932", bad_utf8, "UTF-8 で読めない"), ("directory", "DIR", "読めない")):
            script = self.make_skill("unreadable_" + label, content)
            r = self.run_cli(str(f), "--root", str(self.repo), script=script)
            self.assertEqual(r.returncode, 2, (label, r.stdout, r.stderr))
            self.assertTrue(r.stderr.startswith("設定の誤り: diagram-check.json: (file):"), (label, r.stderr))
            rest = r.stderr.split("(file):", 1)[1].lstrip()
            self.assertTrue(rest.startswith(needle), (label, rest))   # directory は「UTF-8」を含まない「読めない」

    def test_config_file_location_and_default(self):
        """C-01: script の 1 つ上の diagram-check.json を読む。無ければ既定。--config は無い。"""
        f = self.write_page(page(reader="records/open/evidence/zz/none.md"), "fig.html")
        nocfg = self.make_skill("nocfg")
        r = self.run_cli(str(f), "--root", str(self.repo), script=nocfg)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("E10", r.stdout)
        self.assertIn(DEFAULT_HINT, r.stdout)
        withcfg = self.make_skill("withcfg", cfg_text(
            {"schema": "diagram-check/v1", "reader_check": {"place_hint": "別の置き場に置く"}}))
        r2 = self.run_cli(str(f), "--root", str(self.repo), script=withcfg)
        self.assertIn("別の置き場に置く", r2.stdout)
        self.assertNotIn(DEFAULT_HINT, r2.stdout)
        r3 = self.run_cli(str(f), "--root", str(self.repo), "--config", "x.json", script=nocfg)
        self.assertEqual(r3.returncode, 2, r3.stdout + r3.stderr)

    def test_bom_config_is_read(self):
        """C-02: BOM つきの正しい設定を読める。"""
        text = cfg_text({"schema": "diagram-check/v1", "reader_check": {"place_hint": "BOM の置き場"}})
        script = self.make_skill("bom", b"\xef\xbb\xbf" + text.encode("utf-8"))
        f = self.write_page(page(reader="records/open/evidence/zz/none.md"), "fig.html")
        r = self.run_cli(str(f), "--root", str(self.repo), script=script)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("BOM の置き場", r.stdout)

    def test_parse_config_errors(self):
        """C-03: G-1。schema の表の各行から導いた誤りで、parse_config が ConfigError を投げ、キーの名前を含む。"""
        self.assertIsNotNone(self.syn)           # 正しい設定は通る
        self.assertIsNotNone(self.cfg(MIN_CONFIG))
        for label, text, key in G1_CASES:
            with self.subTest(case=label):
                with self.assertRaises(cdh.ConfigError) as cm:
                    cdh.parse_config(text)
                # キーは完全一致: 親のキーの期待は、子のキーを報告した文では通らない
                self.assertRegex(str(cm.exception), r"(?<![\w.])" + re.escape(key) + r"(?!\.|\w)")

    def test_json_syntax_error_reports_line_and_column_only(self):
        """C-04: JSON の構文の誤りは「行 L 列 C」だけを示し、元の例外の文を出さない。"""
        text = '{\n"schema": "diagram-check/v1",\n"reader_check": ,\n}'
        with self.assertRaises(cdh.ConfigError) as cm:
            cdh.parse_config(text)
        msg = str(cm.exception)
        self.assertRegex(msg, r"行\s*3\s*列")
        self.assertIn("(JSON)", msg)
        for original in ("Expecting", "line 3", "char "):
            self.assertNotIn(original, msg)

    def test_config_argument_overrides_default(self):
        """C-05: config を渡せばそれを、None なら skill フォルダの設定を使う。"""
        f = self.write_page(page(reader="records/open/evidence/zz/none.md"))
        broken = self.load_module(self.make_skill("broken", "{"))
        syn = broken.parse_config(cfg_text(SYN_CONFIG))
        errs = broken.check_file(f, self.repo, config=syn)   # 壊れた設定の skill フォルダでも動く
        self.assertTrue(any(e.startswith("E10") and SYN_HINT in e for e in errs), errs)
        # warnings_of でも config= が効く: docs/ を除く合成の設定では W2 が無く、既定の設定では W2 が出る
        f2 = self.write_page(page(sources="docs/a.md"), "good.html")
        self.assertFalse([w for w in broken.warnings_of(f2, config=syn) if w.startswith("W2")])
        dflt = broken.parse_config(cfg_text(MIN_CONFIG))
        self.assertTrue([w for w in broken.warnings_of(f2, config=dflt) if w.startswith("W2")])
        good = self.load_module(self.make_skill("good", cfg_text(
            {"schema": "diagram-check/v1", "reader_check": {"place_hint": "good の置き場"}})))
        by_none = good.check_file(f, self.repo, config=None)
        self.assertTrue(any(e.startswith("E10") and "good の置き場" in e for e in by_none), by_none)
        self.assertEqual(good.check_file(f, self.repo), by_none)   # 省略は None と同じ（C-01 の結果と同じ）
        self.assertIsInstance(good.warnings_of(f, config=None), list)
        self.assertTrue([w for w in good.warnings_of(f2, config=None) if w.startswith("W2")])   # None は skill フォルダ（既定）の設定

    def test_check_file_raises_config_error_in_process(self):
        """C-06: 壊れた設定の skill フォルダで check_file を位置引数で呼ぶと ConfigError。"""
        broken = self.load_module(self.make_skill("broken", "{"))
        f = self.write_page(page())
        with self.assertRaises(broken.ConfigError):
            broken.check_file(f, self.repo, True, (), False)

    def test_default_config_reloads(self):
        """C-07: default_config() は呼ぶたびに file を読み直す。load_config(skill フォルダ) も同じ file を読む。"""
        script = self.make_skill("reload", cfg_text(
            {"schema": "diagram-check/v1", "reader_check": {"place_hint": "最初の置き場"}}))
        mod = self.load_module(script)
        f = self.write_page(page(reader="records/open/evidence/zz/none.md"))
        first = mod.check_file(f, self.repo, config=mod.default_config())
        self.assertTrue(any("最初の置き場" in e for e in first), first)
        self.assertTrue(any("最初の置き場" in e for e in mod.check_file(
            f, self.repo, config=mod.load_config(script.parent.parent))))
        (script.parent.parent / "diagram-check.json").write_text(cfg_text(
            {"schema": "diagram-check/v1", "reader_check": {"place_hint": "書き換えた置き場"}}), encoding="utf-8")
        second = mod.check_file(f, self.repo, config=mod.default_config())
        self.assertTrue(any("書き換えた置き場" in e for e in second), second)
        self.assertFalse(any("最初の置き場" in e for e in second), second)

    # ---------- E10 の記録の解決（C-10〜C-22）----------
    def test_record_path_normalization(self):
        """C-10: \\ を / に替え PurePosixPath で畳む（合成の path_regex・relocate を置く）。"""
        self.track("records/open/evidence/x/check.md")
        for rec in ("records\\open\\evidence\\x\\check.md", "./records/open/evidence/x/check.md",
                    "records//open/evidence/x/check.md"):
            errs = self.errors_of(page(reader=rec))
            self.assertEqual(self.e10(errs), [], rec)

    def test_absolute_record_path_rejected(self):
        """C-11: 絶対 path（/ で始まる・ドライブ名で始まる）は「repo 相対でない」で不採用。"""
        for rec in ("/tmp/x.md", "C:/x.md", "C:\\x.md", "C:"):
            errs = self.errors_of(page(reader=rec), config=self.cfg(MIN_CONFIG))
            self.assertTrue(any(e.startswith("E10") and "repo 相対でない" in e for e in errs), (rec, errs))
        # ドライブ名の形でない "a:b.md" は相対 path: この理由にならない
        errs = self.errors_of(page(reader="a:b.md"), config=self.cfg(MIN_CONFIG))
        self.assertFalse(any("repo 相対でない" in e for e in errs), errs)

    def test_reason_precedence(self):
        """C-13（理由の順）: 絶対 path → .. → 形の順に当て、最初に当たったものにする。"""
        def reasons_of(rec):
            lines = self.e10(self.errors_of(page(reader=rec)))
            self.assertEqual(len(lines), 1, (rec, lines))      # E10 の行は 1 本だけ
            return [r for r in ("repo 相対でない", "..を含む", "置き場の形に合わない")
                    if re.search(REASON_PATTERN[r], lines[0])]

        self.assertEqual(reasons_of("/records/open/evidence/../x.md"), ["repo 相対でない"])
        self.assertEqual(reasons_of("notes/../x.md"), ["..を含む"])

    def test_dotdot_rejected_even_if_normalized_target_exists(self):
        """C-12: 正規化すれば在る file でも、.. を含む path は不採用。"""
        self.track("records/open/evidence/y/check.md")
        errs = self.errors_of(page(reader="records/open/evidence/x/../y/check.md"))
        self.assertTrue(any(e.startswith("E10") and re.search(REASON_PATTERN["..を含む"], e) for e in errs), errs)

    def test_path_regex_mismatch(self):
        """C-13: 形に合わない path は不採用。fullmatch（部分一致では採らない）。rest が None の一致も同じ。"""
        cfg = self.cfg({"schema": "diagram-check/v1", "reader_check": {
            "path_regex": r"records/(?:open|closed)/evidence/(?P<rest>.+)", "place_hint": SYN_HINT}})
        self.track("notes/check.md")
        self.track("x/records/open/evidence/a/check.md")
        for rec in ("notes/check.md", "x/records/open/evidence/a/check.md"):
            errs = self.errors_of(page(reader=rec), config=cfg)
            self.assertTrue(any(e.startswith("E10") and "置き場の形に合わない" in e for e in errs), (rec, errs))
        none_rest = self.cfg({"schema": "diagram-check/v1", "reader_check": {
            "path_regex": r"records/(?:open|closed)/(?:evidence|(?P<rest>.+))",
            "relocate": {"template": "records/{state}/evidence/{rest}", "states": ["open", "closed"]}}})
        errs = self.errors_of(page(reader="records/open/evidence"), config=none_rest)
        self.assertTrue(any(e.startswith("E10") and "置き場の形に合わない" in e for e in errs), errs)

    def test_relocate_order_and_found(self):
        """C-14: 候補は、指定された path、続いて states の順。最初に在る file を採る。"""
        self.track("records/closed/evidence/x/check.md")          # closed にだけ在る
        self.assertEqual(self.e10(self.errors_of(page(reader="records/open/evidence/x/check.md"))), [])
        self.track("records/open/evidence/y/check.md")            # open は追跡
        self.track("records/closed/evidence/y/check.md", add=False)  # closed は在るが追跡しない
        self.assertEqual(self.e10(self.errors_of(page(reader="records/open/evidence/y/check.md"))), [])
        # 指定された path が先: closed を指定すると、在るが追跡されていない closed を最初に採る
        errs = self.errors_of(page(reader="records/closed/evidence/y/check.md"))
        self.assertTrue(any(e.startswith("E10") and "git で追跡されていない" in e for e in errs), errs)

    def test_relocate_candidate_outside_root_excluded(self):
        """C-15: resolve() すると root の外になる候補（root の外を指す symlink を通るもの）は採らない。"""
        outside = self.base / "outside_dir"
        outside.mkdir()
        (outside / "check.md").write_text(READER_RECORD, encoding="utf-8")
        (self.repo / "records" / "closed").mkdir()
        self.symlink_or_skip(self.repo / "records" / "closed" / "link", outside, directory=True)
        cfg = self.cfg({"schema": "diagram-check/v1", "reader_check": {
            "path_regex": r"records/(?:open|closed)/(?P<rest>.+)",
            "relocate": {"template": "records/{state}/{rest}", "states": ["open", "closed"]}}})
        errs = self.errors_of(page(reader="records/open/link/check.md"), config=cfg)
        self.assertTrue(any(e.startswith("E10") and "file が無い" in e for e in errs), errs)

    def test_relocate_candidate_with_dotdot_is_dropped(self):
        """C-14・C-15: 差し込んだ候補が .. を含むなら捨てる（正規化した追跡済みの path があっても採らず、
        「git で追跡されていない」という紛らわしい理由も出さない）。"""
        (self.repo / "open").mkdir()
        self.track("x/check.md")
        cfg = self.cfg({"schema": "diagram-check/v1", "reader_check": {
            "path_regex": r"records/(?P<rest>.+)",
            "relocate": {"template": "{state}/../{rest}", "states": ["open"]}}})
        errs = self.errors_of(page(reader="records/x/check.md"), config=cfg)
        lines = self.e10(errs)
        self.assertTrue(lines and all("file が無い" in e for e in lines), errs)
        self.assertFalse(any("git で追跡されていない" in e for e in lines), errs)

    def test_symlink_loop(self):
        """C-16・C-32: G-4。自分を指す symlink を P の各所に使っても例外にならない。"""
        self.symlink_or_skip(self.repo / "loop", "loop")
        for place in G4_CASES:
            with self.subTest(place=place):
                if place == G4_CASES[0]:
                    errs = self.errors_of(page(reader="loop"), config=self.cfg(MIN_CONFIG))
                    self.assertTrue(any(e.startswith("E10") and "file が無い" in e for e in errs), errs)
                elif place == G4_CASES[1]:
                    errs = self.errors_of(page(sources="loop"))
                    self.assertTrue(any(e.startswith("E3") and "link をたどれない" in e for e in errs), errs)
                else:
                    body = SVG_OK + TABS_OK.replace('src/a.py:1@{SHA}', 'loop:1@{SHA}')
                    errs = self.errors_of(page(body=body))
                    self.assertTrue(any(e.startswith("E8") and "link をたどれない" in e for e in errs), errs)
        r = self.run_cli(str(self.repo / "loop"), "--root", str(self.repo))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("NG %s: file が無い" % (self.repo / "loop"), r.stdout)

    def test_tracking_unavailable(self):
        """C-17: git の追跡の一覧が取れない時は「git の追跡を確かめられない」。"""
        self.track("records/open/evidence/t/check.md", add=False)
        with mock.patch.object(cdh, "_tracked_files", return_value=None):
            errs = self.errors_of(page(reader="records/open/evidence/t/check.md"))
        self.assertTrue(any(e.startswith("E10") and "git の追跡を確かめられない" in e for e in errs), errs)

    def test_untracked_and_case_sensitive(self):
        """C-18: 在るが追跡されていない file。照合は大文字と小文字を区別する。"""
        cfg = self.cfg(MIN_CONFIG)
        self.track("notes/untracked.md", add=False)
        errs = self.errors_of(page(reader="notes/untracked.md"), config=cfg)
        self.assertTrue(any(e.startswith("E10") and "git で追跡されていない" in e for e in errs), errs)
        self.track("records/a.md")
        errs = self.errors_of(page(reader="Records/a.md"), config=cfg)
        insensitive = (self.repo / "Records" / "a.md").exists()
        want = "git で追跡されていない" if insensitive else "file が無い"
        self.assertTrue(any(e.startswith("E10") and want in e for e in errs), (want, errs))

    def test_missing_record(self):
        """C-19: どの候補にも無ければ「file が無い」。"""
        errs = self.errors_of(page(reader="records/open/evidence/zz/none.md"))
        self.assertTrue(any(e.startswith("E10") and "file が無い" in e for e in errs), errs)

    def test_place_hint_on_every_reason(self):
        """C-20: G-2。理由の集合 R のどれでも、E10 の文言に place_hint（既定か設定の値）を含む。"""
        rels = {"repo 相対でない": "/abs/x.md",
                "..を含む": "records/open/evidence/g2/../h/check.md",
                "置き場の形に合わない": "notes/g2.md",
                "git の追跡を確かめられない": "records/open/evidence/g2a/check.md",
                "git で追跡されていない": "records/open/evidence/g2b/check.md",
                "file が無い": "records/open/evidence/g2c/check.md"}
        self.track(rels["git の追跡を確かめられない"], add=False)
        self.track(rels["git で追跡されていない"], add=False)
        for reason, mode in G2_CASES:
            with self.subTest(reason=reason, hint=mode):
                d = copy.deepcopy(SYN_CONFIG)
                if mode == "既定の place_hint":
                    del d["reader_check"]["place_hint"]
                    hint = DEFAULT_HINT
                else:
                    hint = "G2 の置き場の案内"
                    d["reader_check"]["place_hint"] = hint
                cfg = self.cfg(d)
                if reason == "git の追跡を確かめられない":
                    with mock.patch.object(cdh, "_tracked_files", return_value=None):
                        errs = self.errors_of(page(reader=rels[reason]), config=cfg)
                else:
                    errs = self.errors_of(page(reader=rels[reason]), config=cfg)
                lines = [e for e in self.e10(errs) if re.search(REASON_PATTERN[reason], e)]
                self.assertTrue(lines, (reason, errs))
                self.assertTrue(all(hint in e for e in lines), (reason, hint, lines))

    def test_no_config_accepts_any_tracked_record(self):
        """C-21: path_regex が無い時は、追跡された file ならどの path でも採る。"""
        self.track("notes/check.md")
        errs = self.errors_of(page(reader="notes/check.md"), config=self.cfg(MIN_CONFIG))
        self.assertEqual(self.e10(errs), [])

    def test_non_utf8_record_is_read_with_replace(self):
        """C-22: UTF-8 でない記録でも例外にせず照合を続ける（page の file 名と問いは ASCII）。"""
        body = SVG_OK + TABS_OK.replace("いつ動くか", "when")
        self.track("records/open/evidence/cp/check.md", b"fig.html when \x82\xa0\n")
        errs = self.errors_of(page(body=body, reader="records/open/evidence/cp/check.md"))
        self.assertEqual(self.e10(errs), [])

    # ---------- W2（C-25〜C-27）----------
    def test_w2_default(self):
        """C-25: 既定では、commit の無い diagram-sources の entry のすべてに W2 を出す。"""
        f = self.write_page(page(sources="docs/a.md"))
        ws = cdh.warnings_of(f, config=self.cfg(MIN_CONFIG))
        self.assertTrue(any(w.startswith("W2") and "docs/a.md" in w for w in ws), ws)
        # commit のある entry と無い entry が混ざる一覧: 無い entry にだけ W2
        mixed = self.write_page(page(sources="src/a.py@abc1234;docs/a.md;x/b.py@0123abc;y/c.py"))
        w2 = [w for w in cdh.warnings_of(mixed, config=self.cfg(MIN_CONFIG)) if w.startswith("W2")]
        self.assertEqual(len(w2), 2, w2)
        self.assertTrue(any("docs/a.md" in w for w in w2) and any("y/c.py" in w for w in w2), w2)
        self.assertFalse(any("src/a.py" in w or "x/b.py" in w for w in w2), w2)

    def test_w2_exempt_prefix_normalization(self):
        """C-26: exempt_prefixes の頭に一致する entry には出さない。\\ → /・先頭の ./ は 1 回だけ外す。"""
        for src in ("docs/a.md", "./docs/a.md", "docs\\a.md"):
            f = self.write_page(page(sources=src))
            ws = cdh.warnings_of(f, config=self.syn)
            self.assertFalse(any(w.startswith("W2") for w in ws), (src, ws))
        for src in (".docs/a.md", "././docs/a.md"):
            f = self.write_page(page(sources=src))
            ws = cdh.warnings_of(f, config=self.syn)
            self.assertTrue(any(w.startswith("W2") for w in ws), (src, ws))

    def test_w2_rule_hint(self):
        """C-27: rule_hint があれば W2 の文言の末尾に出す。"""
        d = copy.deepcopy(SYN_CONFIG)
        d["sources_commit"]["rule_hint"] = "規則 X"
        f = self.write_page(page(sources="src/a.py"))
        ws = [w for w in cdh.warnings_of(f, config=self.cfg(d)) if w.startswith("W2")]
        self.assertTrue(ws and all(w.rstrip().endswith("規則 X") for w in ws), ws)
        ws2 = [w for w in cdh.warnings_of(f, config=self.syn) if w.startswith("W2")]
        self.assertTrue(ws2 and not any("規則 X" in w for w in ws2), ws2)

    # ---------- CLI（C-30〜C-44）----------
    def test_cli_exit_codes(self):
        """C-30・C-31: 誤りが無ければ exit 0（W は合否に影響しない）。誤りがあれば exit 1 で「NG <引数>」。
        W1 の page の部分は、W1 が出ることを前提にして、そのうえで exit 0 を確かめる（W1 の有無そのものは C-45）。"""
        good = self.write_page(page(), "good.html")
        r = self.run_cli(str(good), "--root", str(self.repo))
        self.assertTrue(r.returncode == 0 and r.stdout.startswith("OK "), r.stdout + r.stderr)
        vague = self.write_page(page(body=SVG_OK + TABS_OK.replace("should_run() x &gt;= 1", "上限に近い時")),
                                "vague.html")
        r = self.run_cli(str(vague), "--root", str(self.repo))
        self.assertTrue(r.returncode == 0 and "W1" in r.stdout, r.stdout + r.stderr)
        bad = self.write_page(page(body=SVG_OK + TABS_OK + '<script src="x.js"></script>'), "bad.html")
        r = self.run_cli(str(bad), "--root", str(self.repo))
        self.assertTrue(r.returncode == 1 and ("NG %s" % bad) in r.stdout and "E1" in r.stdout, r.stdout + r.stderr)

    def test_missing_and_non_utf8_argument(self):
        """C-32・C-33: 無い file は「file が無い」、UTF-8 で読めない page は「UTF-8 で読めない」（どちらも exit 1）。"""
        missing = self.repo / "none.html"
        r = self.run_cli(str(missing), "--root", str(self.repo))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("NG %s: file が無い" % missing, r.stdout)
        cp = self.repo / "cp932.html"
        cp.write_bytes(self.fill(page()).encode("cp932"))
        r = self.run_cli(str(cp), "--root", str(self.repo))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("NG %s: UTF-8 で読めない" % cp, r.stdout)

    def test_argparse_error_exit2(self):
        """C-34: argparse の誤り（--root が無い）は exit 2。"""
        good = self.write_page(page(), "good.html")
        r = self.run_cli(str(good))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_root_not_directory_exit2(self):
        """C-35: --root が在る directory でなければ、検査でも --dump-text でも、始めずに「引数の誤り」で exit 2。"""
        good = self.write_page(page(), "good.html")
        for root in (self.base / "no_such_dir", self.repo / "src" / "a.py"):
            for extra in ([], ["--dump-text"]):
                r = self.run_cli(str(good), "--root", str(root), *extra)
                self.assertEqual(r.returncode, 2, (root, extra, r.stdout, r.stderr))
                self.assertTrue(r.stderr.startswith("引数の誤り"), (root, extra, r.stderr))
                self.assertNotIn("OK ", r.stdout)

    def test_bad_config_exit2_check_and_dump(self):
        """C-36: 設定の誤りは、検査でも --dump-text でも、始めずに「設定の誤り」で exit 2。stdout に結果の行が無い。"""
        script = self.make_skill("badcfg", cfg_text({"schema": "diagram-check/v2"}))
        good = self.write_page(page(), "good.html")
        for extra in ([], ["--dump-text"]):
            r = self.run_cli(str(good), "--root", str(self.repo), *extra, script=script)
            self.assertEqual(r.returncode, 2, (extra, r.stdout, r.stderr))
            self.assertTrue(r.stderr.startswith("設定の誤り: diagram-check.json:"), (extra, r.stderr))
            self.assertEqual(r.stdout.strip(), "", extra)

    def test_unexpected_exception_masks_root(self):
        """C-37: G-3。想定外の例外の文の root の綴り（S の全要素）を <root> に置き換え、exit 2。"""
        f = self.write_page(page(), "good.html")
        root_arg = str(self.repo)
        spell = {"引数の値": root_arg, "resolve": str(Path(root_arg).resolve()), "realpath": os.path.realpath(root_arg)}
        for label in G3_CASES:
            src, sep, case = label
            with self.subTest(label=label):
                elem = spell[src]
                elem = elem.replace("\\", "/") if sep == "/" else elem.replace("/", "\\")
                if case == "大小を替えた":
                    if os.name != "nt":
                        self.skipTest("大小を区別しない file system（Windows）だけの要素")
                    elem = elem.swapcase()
                boom = RuntimeError("boom at %s%sx" % (elem, "/" if sep == "/" else "\\"))
                with mock.patch.object(cdh, "check_file", side_effect=boom):
                    rc, out, err = self.run_main([str(f), "--root", root_arg])
                self.assertEqual(rc, 2, (label, out, err))
                self.assertTrue(err.startswith("内部の誤り: RuntimeError: "), (label, err))
                self.assertNotIn(elem, err, label)
                self.assertIn("<root>", err, label)
        # 複数の file の途中で想定外の例外が出たら、そこで止める
        first = self.write_page(page(), "good.html")
        second = self.write_page(page(), "bad.html")
        real = cdh.check_file

        def flaky(path, *a, **kw):
            if Path(path).name == "bad.html":
                raise RuntimeError("boom")
            return real(path, *a, **kw)

        with mock.patch.object(cdh, "check_file", side_effect=flaky):
            rc, out, err = self.run_main([str(first), str(second), "--root", root_arg])
        self.assertEqual(rc, 2, (out, err))
        self.assertIn("OK %s" % first, out)
        self.assertNotIn(str(second), out)

    def test_dump_text_contract(self):
        """C-38: 検査せずに問いと図の文字を出し、無い・UTF-8 でない file は C-32・C-33 と同じ表示で exit 1。"""
        good = self.write_page(page(), "dump.html")
        r = self.run_cli(str(good), "--root", str(self.repo), "--dump-text")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("いつ動くか", r.stdout)
        missing = self.repo / "none.html"
        r = self.run_cli(str(missing), "--root", str(self.repo), "--dump-text")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("NG %s: file が無い" % missing, r.stdout)
        cp = self.repo / "cp932.html"
        cp.write_bytes(self.fill(page()).encode("cp932"))
        r = self.run_cli(str(cp), "--root", str(self.repo), "--dump-text")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("NG %s: UTF-8 で読めない" % cp, r.stdout)
        # 順は 5c3e8342 と同じ: 読めない file の NG の行を先に全部、続いて読めた file の出力
        r = self.run_cli(str(good), str(missing), "--root", str(self.repo), "--dump-text")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertLess(r.stdout.index("NG %s" % missing), r.stdout.index("# dump.html"), r.stdout)

    def test_streams_are_utf8(self):
        """C-39: 既定の文字コードが UTF-8 でない状態でも、stdout と stderr は UTF-8 で出る。"""
        env = clean_env()
        env.pop("PYTHONIOENCODING", None)
        env["PYTHONUTF8"] = "0"
        f = self.write_page(page(reader="records/open/evidence/zz/none.md"), "fig.html")
        r = self.run_cli(str(f), "--root", str(self.repo), env=env, raw=True)
        self.assertEqual(r.returncode, 1, (r.stdout, r.stderr))
        self.assertIn(SYN_HINT.encode("utf-8"), r.stdout)
        r.stdout.decode("utf-8")
        script = self.make_skill("badcfg_utf8", "{")
        r = self.run_cli(str(f), "--root", str(self.repo), env=env, raw=True, script=script)
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        self.assertIn("設定の誤り".encode("utf-8"), r.stderr)
        r.stderr.decode("utf-8")

    def test_result_line_shows_argument_as_given(self):
        """C-40: 結果の行の file は引数をそのまま出す（相対 path も絶対 path も）。"""
        self.write_page(page(), "good.html")
        self.write_page(page(title=""), "bad.html")
        r = self.run_cli("good.html", "--root", ".", cwd=str(self.repo))
        self.assertTrue(r.stdout.startswith("OK good.html"), r.stdout + r.stderr)
        r = self.run_cli("bad.html", "--root", ".", cwd=str(self.repo))
        self.assertIn("NG bad.html", r.stdout)
        absolute = str(self.repo / "good.html")
        r = self.run_cli(absolute, "--root", str(self.repo))
        self.assertTrue(r.stdout.startswith("OK " + absolute), r.stdout + r.stderr)

    def test_crlf_same_result(self):
        """C-41: CRLF の HTML と LF の HTML で結果が同じ。"""
        html = self.fill(page(body=SVG_OK + TABS_OK + '<script src="x.js"></script>', title="")).replace("><", ">\n<")
        f = self.repo / "fig.html"
        f.write_bytes(html.replace("\r\n", "\n").encode("utf-8"))
        lf = cdh.check_file(f, self.repo, True, (), config=self.syn)
        f.write_bytes(html.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))
        crlf = cdh.check_file(f, self.repo, True, (), config=self.syn)
        self.assertTrue(lf)
        self.assertEqual(lf, crlf)

    def test_symlinked_argument_is_followed(self):
        """C-42: 引数で明示した symlink の file はたどって検査する。"""
        self.write_page(page(), "fig.html")
        self.symlink_or_skip(self.repo / "good.html", self.repo / "fig.html")
        r = self.run_cli(str(self.repo / "good.html"), "--root", str(self.repo))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_checker_writes_nothing(self):
        """C-43: 検査は file を書かない（repo の file の一覧と各 file の mtime が前後で同じ）。"""
        good = self.write_page(page(), "good.html")
        bad = self.write_page(page(title=""), "bad.html")

        def snapshot():
            return {str(p.relative_to(self.repo)): p.stat().st_mtime_ns
                    for p in self.repo.rglob("*") if p.is_file()}

        before = snapshot()
        self.run_cli(str(good), str(bad), "--root", str(self.repo))
        self.run_cli(str(good), "--root", str(self.repo), "--dump-text")
        self.assertEqual(snapshot(), before)

    def test_no_network(self):
        """C-44: 外へのネットワークを使わない（socket を使うと失敗する状態で正しい page が通る）。"""
        good = self.write_page(page(), "good.html")
        boom = OSError("network is not allowed")
        with mock.patch.object(socket, "socket", side_effect=boom), \
                mock.patch.object(socket, "create_connection", side_effect=boom):
            rc, out, err = self.run_main([str(good), "--root", str(self.repo)])
        self.assertEqual(rc, 0, (out, err))

    def test_w1_japanese_only(self):
        """C-45: W1（量の無い語）の一覧は日本語の語だけで、英語の page には W1 が出ない。"""
        en = self.write_page(page(body=SVG_OK + TABS_OK.replace("should_run() x &gt;= 1", "etc. some many near")))
        self.assertFalse([w for w in cdh.warnings_of(en, config=self.syn) if w.startswith("W1")])
        ja = self.write_page(page(body=SVG_OK + TABS_OK.replace("should_run() x &gt;= 1", "対象 等")))
        self.assertTrue([w for w in cdh.warnings_of(ja, config=self.syn) if w.startswith("W1")])

    # ---------- 変える file の性質（C-46〜C-48）----------
    def test_no_repo_specific_words(self):
        """C-46: script・雛形・試験に、規則の条番号と 2 桁の番号で始まる dir 名の形の文字が無い（正規表現の定義の行は除く）。

        SKILL.md は見ない: 写し先の repo は、SKILL.md を自分の決まり（条番号を含む）に合わせて直して使う。
        """
        for path in (SCRIPT, TEMPLATE, TYPES_TEMPLATE, THIS_FILE):
            text = path.read_text(encoding="utf-8")
            if path == THIS_FILE:
                text = "\n".join(ln for ln in text.splitlines() if "C46-DEF" not in ln)
            for pat in C46_PATTERNS:
                m = re.search(pat, text)
                self.assertIsNone(m, "%s に %r の形がある: %r" % (path.name, pat, m and m.group(0)))

    def test_script_parses_as_python38(self):
        """C-47: script は Python 3.8 の構文で読める（best-effort。N-07）。"""
        ast.parse(SCRIPT.read_text(encoding="utf-8"), filename=str(SCRIPT), feature_version=(3, 8))

    def test_bundled_template_is_clean(self):
        """C-48: 同梱の雛形は、既定の設定で --template --no-sources を付けて検査すると、誤りも W も 0 件。"""
        script = self.make_skill("tpl_default")   # 設定 file 無し = 既定
        tpl = self.repo / "concept_diagram.html"
        shutil.copyfile(str(TEMPLATE), str(tpl))
        r = self.run_cli(str(tpl), "--root", str(self.repo), "--template", "--no-sources", script=script)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("OK "), r.stdout)
        self.assertEqual([ln for ln in r.stdout.splitlines() if ln.strip().startswith("- ")], [], r.stdout)


class CaseCountTest(unittest.TestCase):
    def test_case_count_matches_origin(self):
        """件数の内訳: 移植元 126 件 + 今の試験から残す K（0 件）+ 追加のケース。

        追加のケース = subTest の無い追加メソッド 39 + G-1（schema の表から導いた 36）+ G-2（12）+ G-3（12）+ G-4（3）。
        = 102。合計 = 126 + 0 + 102 = 228。subTest の無いメソッドは 1 件、subTest は値の数で数える。
        """
        methods = [m for m in dir(DiagramHtmlTest) if m.startswith("test_")]
        for name in PARAMETRIZED:
            self.assertIn(name, methods)
        plain = len(methods) - len(PARAMETRIZED)
        total = plain + sum(len(v) for v in PARAMETRIZED.values())
        self.assertEqual(len(PARAMETRIZED["test_parse_config_errors"]), G1_COUNT)
        self.assertEqual(len(PARAMETRIZED["test_place_hint_on_every_reason"]), G2_COUNT)
        self.assertEqual(len(PARAMETRIZED["test_unexpected_exception_masks_root"]), G3_COUNT)
        self.assertEqual(len(PARAMETRIZED["test_symlink_loop"]), G4_COUNT)
        self.assertEqual(len(methods), EXPECTED_METHODS)
        self.assertEqual(total, EXPECTED_TOTAL)


# ---------- 段 C の C2: 図の種類の属性と E11〜E15・W3・W4 ----------
# 正本 = .tmp/plans/2026-12-04-doc-c2-diagram-types-check-design.md の 2〜4 節と「テスト戦略」。期待はその表から導く。
TYPES_TEMPLATE = SKILL / "templates" / "diagram_types.html"
TYPED_CODES = {"E11", "E12", "E13", "E14", "E15"}


def N(nid, role=None, extra=""):
    """節点（data-node と data-role）。role が None なら data-role を書かない。"""
    r = ' data-role="%s"' % role if role is not None else ""
    return '<g data-node="%s"%s%s><rect width="10" height="10"/><text>%s</text></g>' % (nid, r, extra, nid)


def E(src, dst, label="送る", extra=""):
    """線（data-edge・data-from・data-to・data-label）。label が None なら data-label を書かない。"""
    lab = ' data-label="%s"' % label if label is not None else ""
    return ('<g data-edge="1" data-from="%s" data-to="%s"%s%s><path d="M0 0H10"/><text>%s</text></g>'
            % (src, dst, lab, extra, label or ""))


def typed_svg(dtype, inner, title="種類の図", hidden=False):
    h = ' aria-hidden="true"' if hidden else ""
    return ('<svg viewBox="0 0 100 50" role="img" aria-labelledby="tt td" data-diagram-type="%s"%s>'
            '<title id="tt">%s</title><desc id="td">説明</desc>%s</svg>' % (dtype, h, title, inner))


def typed_page(svg):
    """E1〜E10 が通る形の page（diagram-kind は index、svg は tabpanel の外で E7 に当たらない）。"""
    return page(body=svg, sources=None, kind="index", reader=None)


FLOW_OK = (N("s", "start") + N("p", "process") + N("d", "decision") + N("e", "end")
           + E("s", "p") + E("p", "d") + E("d", "e", "はい") + E("d", "p", "いいえ"))
DFD_OK = (N("x", "external") + N("p1", "process") + N("db", "store") + N("p2", "process") + N("y", "external")
          + E("x", "p1", "注文") + E("p1", "db", "注文の記録") + E("db", "p2", "注文の記録") + E("p2", "y", "請求"))
STATE_OK = (N("i", "initial") + N("a", "state") + N("f", "final")
            + E("i", "a", "開始") + E("a", "f", "閉じる"))
SEQ_OK = (N("u", "participant") + N("s", "participant")
          + E("u", "s", "要求", ' data-order="1"') + E("s", "u", "応答", ' data-order="2"'))


class TypedDiagramTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        isolate_skill_dir(self, self.root)

    def write(self, html, name=None):
        p = self.root / (name or "t%d.html" % next(_COUNTER))
        p.write_text(html, encoding="utf-8")
        return p

    def check(self, html, allow_placeholders=False):
        return cdh.check_file(self.write(html), self.root, False, (), allow_placeholders)

    def warns(self, html):
        return cdh.warnings_of(self.write(html))

    def typed(self, errs):
        return [e for e in errs if e.split(" ", 1)[0] in TYPED_CODES]

    def assertCode(self, errs, code):
        self.assertIn(code, codes(errs), errs)

    # ---------- 後方互換と雛形 ----------
    def test_untyped_svg_gets_no_typed_checks(self):
        p = self.write(typed_page(SVG_OK))
        self.assertEqual(self.typed(cdh.check_file(p, self.root, False, (), False)), [])
        self.assertEqual([w for w in cdh.warnings_of(p) if w[:2] in ("W3", "W4")], [])

    def test_concept_template_has_no_typed_errors(self):
        self.assertEqual(cdh.check_file(TEMPLATE, REPO_ROOT, False, (), True), [])

    def test_types_template_passes(self):
        self.assertTrue(TYPES_TEMPLATE.is_file(), "templates/diagram_types.html が無い")
        self.assertEqual(cdh.check_file(TYPES_TEMPLATE, REPO_ROOT, False, (), True), [])
        self.assertEqual([w for w in cdh.warnings_of(TYPES_TEMPLATE) if w[:2] in ("W3", "W4")], [])

    def test_types_template_has_four_typed_svgs(self):
        self.assertTrue(TYPES_TEMPLATE.is_file(), "templates/diagram_types.html が無い")
        c = cdh._collect(TYPES_TEMPLATE)
        kinds = sorted(s["attrs"].get("data-diagram-type", "") for s in c.svgs if s["attrs"].get("data-diagram-type"))
        self.assertEqual(kinds, ["dataflow", "flowchart", "sequence", "state"])

    # ---------- E11 ----------
    def test_e11_unknown_type(self):
        errs = self.typed(self.check(typed_page(typed_svg("mindmap", N("a", "x")))))
        self.assertEqual(len([e for e in errs if e.startswith("E11")]), 1, errs)
        self.assertIn("data-diagram-type", errs[0])

    def test_e11_node_id_empty_or_duplicate(self):
        for inner in (N("", "start") + N("e", "end"), N("a", "start") + N("a", "end")):
            with self.subTest(inner=inner[:40]):
                self.assertCode(self.check(typed_page(typed_svg("flowchart", inner))), "E11")

    def test_e11_role_not_in_type(self):
        self.assertCode(self.check(typed_page(typed_svg("flowchart", N("s", "start") + N("x", "store")))), "E11")

    def test_e11_missing_role(self):
        for dtype in ("flowchart", "dataflow", "state", "sequence"):
            with self.subTest(dtype=dtype):
                self.assertCode(self.check(typed_page(typed_svg(dtype, N("a")))), "E11")

    def test_structure_roles_are_free(self):
        inner = N("a", "anything") + N("b") + E("a", "b")
        self.assertNotIn("E11", codes(self.check(typed_page(typed_svg("structure", inner)))))

    def test_e11_edge_to_missing_node(self):
        self.assertCode(self.check(typed_page(typed_svg("structure", N("a") + E("a", "zz")))), "E11")

    def test_e11_edge_without_from_or_to(self):
        cases = ('<g data-edge="1" data-to="a" data-label="x"></g>', '<g data-edge="1" data-from="a" data-label="x"></g>')
        for edge in cases:
            with self.subTest(edge=edge):
                self.assertCode(self.check(typed_page(typed_svg("structure", N("a") + edge))), "E11")

    def test_e11_edge_label_empty(self):
        for label in ("", None):
            with self.subTest(label=label):
                inner = N("a") + N("b") + E("a", "b", label)
                self.assertCode(self.check(typed_page(typed_svg("structure", inner))), "E11")

    def test_node_and_edge_on_one_element_is_an_edge(self):
        both = '<g data-node="b" data-edge="1" data-from="a" data-to="a" data-label="x"></g>'
        inner = N("a") + both + E("a", "b")
        self.assertCode(self.check(typed_page(typed_svg("structure", inner))), "E11")

    # ---------- E12・W4 ----------
    def test_w4_flowchart_without_start_or_end_warns(self):
        cases = (N("p", "process") + N("e", "end") + E("p", "e"), N("s", "start") + N("p", "process") + E("s", "p"))
        for inner in cases:
            with self.subTest(inner=inner[:40]):
                html = typed_page(typed_svg("flowchart", inner))
                self.assertTrue(any(w.startswith("W4") for w in self.warns(html)), self.warns(html))
                self.assertNotIn("E12", codes(self.check(html)))

    def test_e12_decision_needs_two_labeled_edges(self):
        inner = N("s", "start") + N("d", "decision") + N("e", "end") + E("s", "d") + E("d", "e", "はい")
        self.assertCode(self.check(typed_page(typed_svg("flowchart", inner))), "E12")

    def test_e12_decision_edges_need_distinct_labels(self):
        for a, b in (("はい", "はい"), ("はい", " はい "), ("は い", "は  い")):
            with self.subTest(a=a, b=b):
                inner = (N("s", "start") + N("d", "decision") + N("e", "end") + N("f", "end")
                         + E("s", "d") + E("d", "e", a) + E("d", "f", b))
                self.assertCode(self.check(typed_page(typed_svg("flowchart", inner))), "E12")

    def test_e12_labels_differing_in_case_are_distinct(self):
        inner = (N("s", "start") + N("d", "decision") + N("e", "end") + N("f", "end")
                 + E("s", "d") + E("d", "e", "Yes") + E("d", "f", "yes"))
        self.assertNotIn("E12", codes(self.check(typed_page(typed_svg("flowchart", inner)))))

    def test_e12_valid_flowchart(self):
        self.assertEqual(self.typed(self.check(typed_page(typed_svg("flowchart", FLOW_OK)))), [])

    # ---------- E13・W3 ----------
    def test_e13_edge_between_non_process(self):
        inner = N("x", "external") + N("db", "store") + E("x", "db", "記録")
        self.assertCode(self.check(typed_page(typed_svg("dataflow", inner))), "E13")

    def test_w3_process_or_store_without_in_or_out_warns(self):
        cases = (
            ("p", N("x", "external") + N("p", "process") + E("x", "p", "入力")),                # 入るだけの process
            ("p", N("p", "process") + N("y", "external") + E("p", "y", "出力")),                # 出るだけの process
            ("db", N("p", "process") + N("db", "store") + E("p", "db", "記録")),                # 入るだけの store
            ("db", N("db", "store") + N("p", "process") + E("db", "p", "読む")),                # 出るだけの store
        )
        for target, inner in cases:
            with self.subTest(target=target, inner=inner[:50]):
                html = typed_page(typed_svg("dataflow", inner))
                ws = self.warns(html)
                self.assertTrue(any(w.startswith("W3") and "'%s'" % target in w for w in ws), ws)
                self.assertNotIn("E13", codes(self.check(html)))

    def test_e13_valid_dataflow(self):
        html = typed_page(typed_svg("dataflow", DFD_OK))
        self.assertEqual(self.typed(self.check(html)), [])
        self.assertEqual([w for w in self.warns(html) if w.startswith("W3")], [])

    # ---------- E14 ----------
    def test_e14_state_needs_initial(self):
        inner = N("a", "state") + N("b", "state") + E("a", "b", "押す")
        self.assertCode(self.check(typed_page(typed_svg("state", inner))), "E14")

    def test_e14_initial_on_the_state_itself(self):
        inner = N("a", "initial") + N("b", "state") + E("a", "b", "押す") + E("b", "a", "戻す")
        self.assertNotIn("E14", codes(self.check(typed_page(typed_svg("state", inner)))))

    def test_e14_state_without_final_is_ok(self):
        inner = N("i", "initial") + N("a", "state") + E("i", "a", "開始") + E("a", "a", "繰り返す")
        self.assertEqual(self.typed(self.check(typed_page(typed_svg("state", inner)))), [])

    def test_e14_two_initials_are_ok(self):
        inner = (N("i", "initial") + N("a", "state") + N("j", "initial") + N("b", "state")
                 + E("i", "a", "開始") + E("j", "b", "開始") + E("a", "b", "入る"))
        self.assertNotIn("E14", codes(self.check(typed_page(typed_svg("state", inner)))))

    # ---------- E15 ----------
    def test_e15_sequence_messages_need_order(self):
        cases = ("", ' data-order="0"', ' data-order="a"', "dup", ' data-order="１"', ' data-order="+1"')
        for extra in cases:
            with self.subTest(extra=extra):
                if extra == "dup":
                    msgs = E("u", "s", "要求", ' data-order="1"') + E("s", "u", "応答", ' data-order="1"')
                else:
                    msgs = E("u", "s", "要求", extra)
                inner = N("u", "participant") + N("s", "participant") + msgs
                self.assertCode(self.check(typed_page(typed_svg("sequence", inner))), "E15")

    def test_e15_order_with_spaces_is_accepted(self):
        inner = N("u", "participant") + N("s", "participant") + E("u", "s", "要求", ' data-order=" 2 "')
        self.assertNotIn("E15", codes(self.check(typed_page(typed_svg("sequence", inner)))))

    def test_e15_valid_sequence(self):
        self.assertEqual(self.typed(self.check(typed_page(typed_svg("sequence", SEQ_OK)))), [])

    # ---------- 入れ子・hidden・値 ----------
    def test_hidden_typed_svg_is_not_checked(self):
        broken = typed_svg("flowchart", N("a", "store") + E("a", "zz", ""), hidden=True)
        wrapped = ('<svg aria-hidden="true" viewBox="0 0 1 1">'
                   + typed_svg("flowchart", N("a", "store") + E("a", "zz", "")) + "</svg>")
        for body in (broken, wrapped):
            with self.subTest(body=body[:40]):
                self.assertEqual(self.typed(self.check(typed_page(body))), [])

    def test_nested_svg_nodes_belong_to_inner_svg(self):
        inner_svg = typed_svg("structure", N("b"), title="内の図").replace('"tt td"', '"it id"').replace(
            'id="tt"', 'id="it"').replace('id="td"', 'id="id"')
        outer = typed_svg("structure", N("a") + inner_svg + E("a", "b"), title="外の図")
        errs = [e for e in self.check(typed_page(outer)) if e.startswith("E11")]
        self.assertTrue(any("外の図" in e for e in errs), errs)
        self.assertFalse(any("内の図" in e for e in errs), errs)

    def test_values_are_stripped(self):
        cases = (
            ("structure", N("a") + N("b") + E(" a ", "b")),
            (" flowchart ", FLOW_OK),
            ("flowchart", FLOW_OK.replace('data-role="start"', 'data-role=" start "')),
            ("structure", N("　a　") + N("b") + E("a", "b")),
        )
        for dtype, inner in cases:
            with self.subTest(dtype=dtype, inner=inner[:40]):
                self.assertNotIn("E11", codes(self.check(typed_page(typed_svg(dtype, inner)))))

    def test_edge_attrs_without_data_edge_are_ignored(self):
        stray = '<g data-from="zz" data-to="yy" data-label=""></g>'
        self.assertNotIn("E11", codes(self.check(typed_page(typed_svg("structure", N("a") + stray)))))

    def test_e9_placeholder_in_data_label(self):
        inner = N("a") + N("b") + E("a", "b", "(例) 送る")
        html = typed_page(typed_svg("structure", inner))
        with self.subTest(case="template なし"):
            self.assertIn("E9", codes(self.check(html)))
        with self.subTest(case="template あり"):
            self.assertNotIn("E9", codes(self.check(html, allow_placeholders=True)))
        with self.subTest(case="hidden の svg"):
            hidden = typed_page(typed_svg("structure", N("a") + N("b") + E("a", "b", "(例)"), hidden=True))
            self.assertNotIn("E9", codes(self.check(hidden)))

    # ---------- 文言 ----------
    def test_control_chars_in_values_are_replaced(self):
        bad = "x\n\x1by"
        inner = N(bad) + N(bad)
        errs = [e for e in self.check(typed_page(typed_svg("structure", inner))) if e.startswith("E11")]
        self.assertTrue(errs, "重複の id で E11 が出ない")
        for e in errs:
            self.assertNotIn("\n", e)
            self.assertNotIn("\x1b", e)
        self.assertTrue(any("x y" in e for e in errs), errs)

    def test_title_fragment_is_cleaned_and_cut_to_30(self):
        title = "あいうえお\nかきくけこ\x1bさしすせそたちつてとなにぬねのはひふへほまみむめも"   # 40 字に改行と ESC
        cleaned = " ".join(title.replace("\n", " ").replace("\x1b", " ").split())[:30]
        errs = [e for e in self.check(typed_page(typed_svg("mindmap", N("a"), title=title))) if e.startswith("E11")]
        self.assertTrue(errs, "E11 が出ない")
        self.assertIn("E11 svg (%s)" % cleaned, errs[0])
        self.assertNotIn("\n", errs[0])
        self.assertNotIn("\x1b", errs[0])

    def test_long_value_is_cut_to_60(self):
        label = "あ" * 100
        inner = (N("s", "start") + N("d", "decision") + N("e", "end") + N("f", "end")
                 + E("s", "d") + E("d", "e", label) + E("d", "f", label))
        errs = [e for e in self.check(typed_page(typed_svg("flowchart", inner))) if e.startswith("E12")]
        self.assertTrue(errs, "ラベルの重複で E12 が出ない")
        self.assertIn("あ" * 60, errs[0])
        self.assertNotIn("あ" * 61, errs[0])

    def test_cli_typed_error_exit1_warning_exit0(self):
        script = make_skill(self.root, "skill")  # 別の process には isolate_skill_dir が届かないので、設定の無い写しを起動する
        bad = self.write(typed_page(typed_svg("flowchart", N("s", "start") + N("d", "decision") + E("s", "d"))))
        warn_only = self.write(typed_page(typed_svg("dataflow", N("x", "external") + N("p", "process") + E("x", "p", "入力"))))
        r1 = subprocess.run(PYTHON + [str(script), str(bad), "--root", str(self.root), "--no-sources"],
                            capture_output=True, text=True, encoding="utf-8", env=clean_env())
        self.assertEqual(r1.returncode, 1, r1.stdout + r1.stderr)
        self.assertIn("E12", r1.stdout)
        r2 = subprocess.run(PYTHON + [str(script), str(warn_only), "--root", str(self.root), "--no-sources"],
                            capture_output=True, text=True, encoding="utf-8", env=clean_env())
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertIn("W3", r2.stdout)


# ---------- 雛形の script: # の先を含むタブを開く（C-49）、キーと click でのタブの切替 ----------
def _inline_script(path):
    found = re.findall(r"<script>(.*?)</script>", path.read_text(encoding="utf-8").replace("\r\n", "\n"), re.DOTALL)
    return found[0] if len(found) == 1 else None


def _chromium():
    """(playwright, browser)。無い環境では (None, 理由)。"""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None, "Playwright が無い"
    pw = sync_playwright().start()
    try:
        return pw, pw.chromium.launch()
    except Exception as x:  # ブラウザの実体が無い
        pw.stop()
        return None, "chromium を起動できない（%s）" % type(x).__name__


class TemplateTabHashTest(unittest.TestCase):
    TEMPLATES = (TEMPLATE, TYPES_TEMPLATE)

    def test_both_templates_share_the_same_script(self):
        a, b = (_inline_script(p) for p in self.TEMPLATES)
        self.assertIsNotNone(a)
        self.assertEqual(a, b)

    def open_browser(self):
        pw, browser = _chromium()
        if pw is None:
            self.skipTest(browser)
        self.addCleanup(pw.stop)
        self.addCleanup(browser.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return browser.new_page(), Path(tmp.name)

    def page_copy(self, src, dst):
        """雛形の写しの、2 つ目の panel の末尾に行き先の要素を、全 panel の外に要素を 1 つ足す。(写し, タブの id の一覧) を返す。"""
        text = src.read_text(encoding="utf-8")
        tabs = re.findall(r'<button role="tab" id="([^"]+)" aria-controls="([^"]+)"', text)
        at = text.index("</section>", text.index('id="%s" aria-labelledby' % tabs[1][1]))
        text = text[:at] + '<div style="height:3000px"></div><p id="inner">先</p><p id="図の先">先</p>' + text[at:]
        text = text.replace("</main>", '<p id="outside">外</p></main>', 1)
        p = dst / src.name
        p.write_text(text, encoding="utf-8")
        return p, [t for t, _ in tabs]

    def test_hash_opens_the_tab_that_contains_the_target(self):
        page, tmp = self.open_browser()
        for src in self.TEMPLATES:
            p, tabs = self.page_copy(src, tmp)
            cases = [("", 0), ("#" + tabs[1], 1), ("#none", 0), ("#%E0%A4%A", 0), ("#outside", 0),
                     ("#inner", 1), ("#" + quote("図の先"), 1)]
            for frag, want in cases:
                with self.subTest(template=src.name, frag=frag):
                    page.goto("about:blank")  # # だけの違いでは読み直さないので、毎回別の頁から開く
                    page.goto(p.as_uri() + frag)
                    got = page.eval_on_selector_all('[role="tab"][aria-selected="true"]', "a => a.map(t => t.id)")
                    shown = page.eval_on_selector_all('[role="tabpanel"]:not([hidden])', "a => a.map(t => t.getAttribute('aria-labelledby'))")
                    self.assertEqual((got, shown), ([tabs[want]], [tabs[want]]))

    def test_hash_target_is_scrolled_into_view(self):
        """見える結果だけを見る（ブラウザ自身の送りと scrollIntoView のどちらで届いたかは分けない）。"""
        page, tmp = self.open_browser()
        for src in self.TEMPLATES:
            with self.subTest(template=src.name):
                p, _ = self.page_copy(src, tmp)
                page.goto(p.as_uri() + "#inner")
                box = page.evaluate("() => { const r = document.getElementById('inner').getBoundingClientRect(); return [r.height, r.top, r.bottom, innerHeight]; }")
                self.assertGreater(box[0], 0)
                self.assertTrue(0 <= box[1] and box[2] <= box[3] + 1, box)

    def test_hash_change_in_the_same_page_opens_the_tab(self):
        """同じ page の中の link で # が変わった時も、行き先を含むタブを開く。行き先が無い時は今のタブのまま（CR-195）。"""
        page, tmp = self.open_browser()
        for src in self.TEMPLATES:
            p, tabs = self.page_copy(src, tmp)
            page.goto("about:blank")
            page.goto(p.as_uri())
            for frag, want in (("#inner", 1), ("#" + tabs[0], 0), ("#" + quote("図の先"), 1), ("#none", 1), ("#outside", 1), ("#%E0%A4%A", 1)):
                with self.subTest(template=src.name, frag=frag):
                    page.evaluate("""f => new Promise(done => {
                        addEventListener('hashchange', () => setTimeout(done, 0), {once: true}); location.hash = f; })""", frag)
                    got = page.eval_on_selector_all('[role="tab"][aria-selected="true"]', "a => a.map(t => t.id)")
                    shown = page.eval_on_selector_all('[role="tabpanel"]:not([hidden])', "a => a.map(t => t.getAttribute('aria-labelledby'))")
                    self.assertEqual((got, shown), ([tabs[want]], [tabs[want]]))
                    if frag == "#inner":
                        top = page.evaluate("document.getElementById('inner').getBoundingClientRect().top")
                        self.assertTrue(0 <= top <= page.evaluate("innerHeight"), top)
            with self.subTest(template=src.name, case="同じ link をもう一度押す"):  # # が変わらず hashchange が起きない
                page.evaluate("""() => { const a = document.createElement('a'); a.href = '#inner'; a.id = 'again'; a.textContent = 'x';
                    document.body.prepend(a); }""")
                for _ in range(2):
                    page.click("#again")
                    page.wait_for_function("t => document.getElementById(t).getAttribute('aria-selected') === 'true'", arg=tabs[1], timeout=5000)
                    page.click("#" + tabs[0])
            for key in ("Control", "Meta", "Shift", "Alt"):  # 別のタブや窓で開く click では、元の page のタブを替えない
                with self.subTest(template=src.name, case="修飾キー付きの click", key=key):
                    page.click("#" + tabs[0])
                    page.click("#again", modifiers=[key])
                    page.evaluate("() => new Promise(done => setTimeout(done, 0))")  # 雛形の setTimeout(…, 0) より後に並ぶ
                    self.assertEqual(page.get_attribute("#" + tabs[0], "aria-selected"), "true")

    TAB_STATE = """() => [[...document.querySelectorAll('[role="tab"][aria-selected="true"]')].map(t => t.id),
        [...document.querySelectorAll('[role="tabpanel"]:not([hidden])')].map(p => p.getAttribute('aria-labelledby')), document.activeElement.id]"""

    def test_plain_keys_move_tabs(self):
        """修飾キーの無い矢印・Home・End は、端で反対側へ回り、選んだタブへフォーカスを移す。"""
        page, tmp = self.open_browser()
        for src in self.TEMPLATES:
            p, tabs = self.page_copy(src, tmp)
            page.goto(p.as_uri())
            page.focus("#" + tabs[0])
            for key, want in (("ArrowRight", 1), ("ArrowLeft", 0), ("ArrowLeft", -1), ("ArrowRight", 0), ("End", -1), ("Home", 0)):
                with self.subTest(template=src.name, key=key, want=want):
                    page.keyboard.press(key)
                    self.assertEqual(page.evaluate(self.TAB_STATE), [[tabs[want]], [tabs[want]], tabs[want]])

    def test_modified_keys_are_left_to_the_browser(self):
        """修飾キー付きの矢印・Home・End では、タブを替えず、既定の動き（戻る・進むなど）も止めない（CR-249）。"""
        page, tmp = self.open_browser()
        for src in self.TEMPLATES:
            p, tabs = self.page_copy(src, tmp)
            page.goto(p.as_uri())
            # 雛形の script が止めたかを記録してから、ブラウザ自身の動きを止める（page が移ると続きを試せない）
            page.evaluate("addEventListener('keydown', e => { window.last = [e.key, e.defaultPrevented]; e.preventDefault(); })")
            for mod in ("Control", "Meta", "Shift", "Alt"):
                for key in ("ArrowLeft", "ArrowRight", "Home", "End"):
                    with self.subTest(template=src.name, mod=mod, key=key):
                        page.click("#" + tabs[1])
                        page.keyboard.press("%s+%s" % (mod, key))
                        self.assertEqual(page.evaluate(self.TAB_STATE), [[tabs[1]], [tabs[1]], tabs[1]])
                        self.assertEqual(page.evaluate("window.last"), [key, False])  # 修飾キー自身の keydown と取り違えない


if __name__ == "__main__":
    unittest.main()
