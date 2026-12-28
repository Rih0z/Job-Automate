#!/usr/bin/env python3
"""check_concision.py（冗長の機械の検査）の試験（標準ライブラリ unittest。Python 3.8 の構文で読める）。

実行: python -X utf8 -B .claude/skills/stop-ai-slop-jp/scripts/test_check_concision.py（repo のルートから）
期待は concision.json の例文と SKILL.md の「採点」の節の決まりから手で決めた。basis の確かめ（basis_problems）は本番の検査が使わないので、この file に置く。
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SCRIPT = HERE / "check_concision.py"
RULES = SKILL / "criteria" / "concision.json"
REPO_ROOT = SKILL.parents[2]
DOC_CHECK = REPO_ROOT / ".claude" / "skills" / "architecture-diagram-docs" / "scripts" / "check_doc_practices.py"


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


PRACTICE_ID = _load(DOC_CHECK, "check_doc_practices_for_concision").PRACTICE_ID if DOC_CHECK.is_file() else None


def basis_problems(rules, repo_root):
    """concision.json の basis の形と実在を確かめる。(errors, skip_reason) を返す（設計 6 節）。"""
    errors, ids, jw_ids = [], [], []
    entries = list(rules.get("patterns", [])) + [rules.get("length_rule", {})]
    for key in ("comma_rule", "density_rule", "repeat_rule", "ending_rule", "notation_rule"):
        if rules.get(key):
            entries.append(rules[key])
    for e in entries:
        basis = e.get("basis") or []
        if not basis:
            errors.append("%s: basis が空" % e.get("id"))
        for b in basis:
            (jw_ids if isinstance(b, str) and b.startswith("japanese-writing.") else ids).append((e.get("id"), b))
    # japanese-writing.* の根拠は、skill が持つカタログ（criteria/japanese-writing.json）にあるかを確かめる（repo の外へ移しても有効）
    if jw_ids:
        cat = SKILL / "criteria" / "japanese-writing.json"
        if not cat.is_file():
            errors.append("criteria/japanese-writing.json が無い")
        else:
            have_jw = {x["id"] for x in json.loads(cat.read_text(encoding="utf-8")).get("practices", [])}
            for eid, b in jw_ids:
                if b not in have_jw:
                    errors.append("%s: basis の項目がカタログに無い: %s" % (eid, b))
    if PRACTICE_ID is None:
        return errors, "check_doc_practices.py が無いので形と実在を確かめない"
    for eid, b in ids:
        if not (isinstance(b, str) and PRACTICE_ID.fullmatch(b)):
            errors.append("%s: basis の形が違う: %r" % (eid, b))
    root = Path(repo_root)
    index = root / ".claude" / "skills" / "_shared" / "best-practices" / "index.json"
    target = None
    if index.is_file():
        for c in json.loads(index.read_text(encoding="utf-8")).get("catalogs", []):
            if c.get("id") == "doc-practices":
                target = root / c["path"]
                if not target.is_file():
                    errors.append("登録簿の doc-practices の path に file が無い: %s" % c["path"])
                    return errors, None
    if target is None:
        skill_dir = root / ".claude" / "skills" / "architecture-diagram-docs"
        if not skill_dir.is_dir():
            return errors, "architecture-diagram-docs が無い repo なので実在を確かめない"
        target = skill_dir / "criteria" / "doc-practices.json"
        if not target.is_file():
            errors.append("architecture-diagram-docs があるのに criteria/doc-practices.json が無い")
            return errors, None
    have = {v["id"] for v in json.loads(target.read_text(encoding="utf-8")).get("practices", [])}
    for eid, b in ids:
        if isinstance(b, str) and PRACTICE_ID.fullmatch(b) and b not in have:
            errors.append("%s: basis の観点が無い: %s" % (eid, b))
    return errors, None


def clean_env():
    return {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}


class ConcisionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.n = 0

    # ---------- 部品 ----------
    def need_script(self):
        if not SCRIPT.is_file():
            self.fail("check_concision.py が無い")

    def need_rules(self):
        if not RULES.is_file():
            self.fail("criteria/concision.json が無い")
        return json.loads(RULES.read_text(encoding="utf-8"))

    def module(self):
        self.need_script()
        return _load(SCRIPT, "check_concision_under_test")

    def write(self, text, name=None, raw=None, where=None):
        self.n += 1
        p = (where or self.tmp) / (name or "f%d.md" % self.n)
        p.parent.mkdir(parents=True, exist_ok=True)
        if raw is not None:
            p.write_bytes(raw)
        else:
            p.write_bytes(text.encode("utf-8"))
        return p

    def run_cli(self, *args, cwd=None, script=None):
        self.need_script()
        r = subprocess.run([sys.executable, "-B", str(script or SCRIPT)] + [str(a) for a in args],
                           capture_output=True, cwd=str(cwd or self.tmp), env=clean_env())
        return r.returncode, r.stdout.decode("utf-8"), r.stderr.decode("utf-8")

    def ids(self, text, mode="tech"):
        rc, out, err = self.run_cli(self.write(text), "--mode", mode)
        self.assertIn(rc, (0, 1), err)
        return set(re.findall(r": ((?:CN|LN|CM|PN|SP|NV|EN)-\d\d) ", out))

    # ---------- 型の例文 ----------
    def test_each_pattern_hits_its_example(self):
        rules = self.need_rules()
        for p in rules["patterns"]:
            with self.subTest(id=p["id"]):
                for h in p["hits"]:
                    self.assertIn(p["id"], self.ids(h), h)

    def test_each_pattern_misses_its_counter_example(self):
        rules = self.need_rules()
        for p in rules["patterns"]:
            with self.subTest(id=p["id"]):
                for m in p["misses"]:
                    self.assertNotIn(p["id"], self.ids(m), m)

    def test_cn05_single_negation_is_not_flagged(self):
        self.assertNotIn("CN-05", self.ids("危なくはない。\n変更しないことはなぜ必要か。\n"))

    # ---------- 短い文・箇条・長さ ----------
    def test_short_sentences_and_bullets_never_flagged(self):
        para = "短い文です。" * 10 + "\n"
        bullets = "".join("- 短い箇条%d\n" % i for i in range(10))
        for mode in ("tech", "prose"):
            with self.subTest(mode=mode):
                rc, out, err = self.run_cli(self.write(para + bullets), "--mode", mode)
                self.assertEqual(rc, 0, out + err)

    def test_length_rule_only_in_tech_mode(self):
        text = "あ" * 120 + "。\n"
        with self.subTest(mode="tech"):
            self.assertIn("LN-01", self.ids(text, "tech"))
        with self.subTest(mode="prose"):
            self.assertNotIn("LN-01", self.ids(text, "prose"))

    def test_length_boundary(self):
        with self.subTest(n=100):
            self.assertNotIn("LN-01", self.ids("あ" * 100 + "。\n"))
        with self.subTest(n=101):
            self.assertIn("LN-01", self.ids("あ" * 101 + "。\n"))

    def test_sentence_split_marks(self):
        for mark in ("。", "！", "？", "!", "?"):
            with self.subTest(mark=mark):
                self.assertNotIn("LN-01", self.ids("あ" * 60 + mark + "い" * 60 + "。\n"))

    def test_inline_code_counted_by_content(self):
        with self.subTest(case="中身 99 字"):
            self.assertNotIn("LN-01", self.ids("あ" * 89 + "`" + "b" * 10 + "`。\n"))
        with self.subTest(case="中身 101 字"):
            self.assertIn("LN-01", self.ids("あ" * 91 + "`" + "b" * 10 + "`。\n"))
        with self.subTest(case="二重の囲い 99 字"):
            self.assertNotIn("LN-01", self.ids("あ" * 89 + "`` " + "b" * 10 + " ``。\n"))
        with self.subTest(case="二重の囲い 101 字"):
            self.assertIn("LN-01", self.ids("あ" * 91 + "`` " + "b" * 10 + " ``。\n"))

    def test_long_bullet_hits_length(self):
        for mark in ("- ", "* ", "1. "):
            with self.subTest(mark=mark):
                rc, out, err = self.run_cli(self.write(mark + "あ" * 110 + "\n"), "--mode", "tech")
                self.assertIn("LN-01", out)
                self.assertIn("(110 字)", out)

    def test_code_blocks_and_quotes_ignored(self):
        hit = "設定を確認することができる。"
        cases = (
            "```\n%s\n```\n" % hit,
            "~~~\n%s\n~~~\n" % hit,
            "> %s\n" % hit,
            "値は `%s` と書く。\n" % hit,
            "```\n%s\n" % hit,
            "  ```\n  %s\n  ```\n" % hit,
            "```\n~~~\n%s\n```\n" % hit,
            "値は ``%s`` と書く。\n" % hit,
        )
        for text in cases:
            with self.subTest(text=text[:20]):
                rc, out, err = self.run_cli(self.write(text), "--mode", "tech")
                self.assertEqual(rc, 0, out + err)

    def test_english_lines_skip_length(self):
        cases = (("a" * 10 + " ") * 14 + "\n", "python run.py " + "--option value " * 8 + "\n")
        for text in cases:
            with self.subTest(text=text[:20]):
                self.assertNotIn("LN-01", self.ids(text))

    def test_cr_only_newlines(self):
        rc, out, err = self.run_cli(self.write(None, raw="一行目。\r設定を確認することができる。\r".encode("utf-8")), "--mode", "tech")
        self.assertEqual(len(re.findall(r":2: CN-01 ", out)), 1, out + err)

    def test_table_and_heading_skip_length_only(self):
        text = "| " + "あ" * 120 + " |\n# " + "あ" * 120 + "\n| 設定を確認することができる。 |\n"
        ids = self.ids(text)
        self.assertNotIn("LN-01", ids)
        self.assertIn("CN-01", ids)

    def test_bom_and_crlf(self):
        raw = b"\xef\xbb\xbf" + "一行目。\r\n設定を確認することができる。\r\n".encode("utf-8")
        rc, out, err = self.run_cli(self.write(None, raw=raw), "--mode", "tech")
        self.assertEqual(len(re.findall(r":2: CN-01 ", out)), 1, out + err)

    def test_cf_is_removed_before_matching(self):
        self.assertIn("CN-01", self.ids("設定を確認することが\u200bできる。\n"))

    def test_invisible_and_nfd_are_normalized(self):
        import unicodedata
        cases = (
            ("NFD", unicodedata.normalize("NFD", "設定を確認することができる。"), "CN-01"),
            ("FE00", "設定を確認することが\ufe00できる。", "CN-01"),
            ("3164", "設定を確認することが\u3164できる。", "CN-01"),
            ("E0100", "設定を確認することが\U000e0100できる。", "CN-01"),
            ("034F", "設定を確認することが\u034fできる。", "CN-01"),
            ("ZWSP+濁点", "設定を確認することか\u200b\u3099できる。", "CN-01"),
            ("康熙部首", "設定の確認を\u2f8fう。", "CN-02"),
        )
        for name, text, want in cases:
            with self.subTest(case=name):
                self.assertIn(want, self.ids(text + "\n"))

    def test_cn02_is_fast_on_long_kanji_run(self):
        """CPU の時間で測る（実時間は、端末の負荷と python の起動で延びる）。"""
        mod = self.module()
        rules = mod.load_rules(RULES)
        t = time.process_time()
        found = mod.find("漢" * 100000 + "\n", rules, "prose")
        self.assertLess(time.process_time() - t, 5.0)
        self.assertEqual(found, [])

    # ---------- 終了コード・出力 ----------
    def test_exit_codes(self):
        clean = self.write("短い文です。\n")
        hit = self.write("設定を確認することができる。\n")
        bad = self.write(None, raw=b"\xff\xfe\x00bad")
        cases = (
            ((clean, "--mode", "tech"), 0),
            ((hit, "--mode", "tech"), 1),
            ((self.tmp / "nothing.md", "--mode", "tech"), 2),
            ((bad, "--mode", "tech"), 2),
            ((clean,), 2),
            ((clean, "--mode", "x"), 2),
            (("--mode", "tech"), 2),
        )
        for args, want in cases:
            with self.subTest(args=[str(a)[-12:] for a in args]):
                rc, out, err = self.run_cli(*args)
                self.assertEqual(rc, want, out + err)
                if want == 2:
                    self.assertEqual(len(err.strip().splitlines()), 1, err)
                    self.assertTrue(err.startswith("check_concision: "), err)
                    self.assertNotIn("Traceback", err)

    def test_broken_rules_exit2(self):
        good = self.need_rules()
        broken_regex = json.loads(json.dumps(good)); broken_regex["patterns"][0]["regex"] = "(unclosed"
        bad_mode = json.loads(json.dumps(good)); bad_mode["patterns"][0]["modes"] = ["blog"]
        bodies = (None, "{not json", json.dumps({"schema": "concision/v1"}), json.dumps(broken_regex), json.dumps(bad_mode))
        doc = self.write("設定を確認することができる。\n")
        for i, body in enumerate(bodies):
            with self.subTest(case=i):
                skill = self.tmp / ("skill%d" % i)
                (skill / "scripts").mkdir(parents=True)
                (skill / "criteria").mkdir()
                self.need_script()
                shutil.copy(str(SCRIPT), str(skill / "scripts" / "check_concision.py"))
                if body is not None:
                    (skill / "criteria" / "concision.json").write_text(body, encoding="utf-8")
                rc, out, err = self.run_cli(doc, "--mode", "tech", script=skill / "scripts" / "check_concision.py")
                self.assertEqual(rc, 2, out + err)
                self.assertEqual(len(err.strip().splitlines()), 1, err)
                self.assertNotIn("Traceback", err)

    def test_unexpected_exception_exit2(self):
        mod = self.module()
        doc = self.write("設定を確認することができる。\n")

        def boom(*a, **k):
            raise RuntimeError("想定外")
        mod.find = boom
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            try:
                rc = mod.main([str(doc), "--mode", "tech"])
            except SystemExit as e:
                rc = e.code
        self.assertEqual(rc, 2)
        self.assertEqual(len(err.getvalue().strip().splitlines()), 1, err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())

    def test_stderr_path_is_display_path(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        missing = Path(other.name) / "missing_file.md"
        rc, out, err = self.run_cli(missing, "--mode", "tech")
        self.assertEqual(rc, 2)
        self.assertNotIn(str(Path(other.name)), err)
        self.assertNotIn(other.name.replace("\\", "/"), err)
        self.assertIn("missing_file.md", err)

    def test_output_is_utf8(self):
        doc = self.write("設定を確認することができる。\n")
        with self.subTest(stream="stdout"):
            rc, out, err = self.run_cli(doc, "--mode", "tech")
            self.assertEqual(rc, 1, err)
            self.assertIn("することができ", out)
        with self.subTest(stream="stderr"):
            rc, out, err = self.run_cli(doc, "--mode", "x")
            self.assertEqual(rc, 2)
            self.assertIn("引数の誤り", err)

    def test_multiple_files_and_silent_clean_file(self):
        a = self.write("設定を確認することができる。\n")
        b = self.write("短い文です。\n")
        c = self.write("設定を確認することができる。\n処理を行う。\n")
        rc, out, err = self.run_cli(a, b, c, "--mode", "tech")
        self.assertEqual(rc, 1, err)
        self.assertNotIn(b.name, out)
        self.assertEqual(out.strip().splitlines()[-1], "指摘 3 件")

    def test_unreadable_among_many_stops_before_output(self):
        hit = self.write("設定を確認することができる。\n")
        bad = self.write(None, raw=b"\xff\xfe\x00bad")
        for other in (self.tmp / "nothing.md", bad):
            with self.subTest(other=other.name):
                rc, out, err = self.run_cli(hit, other, "--mode", "tech")
                self.assertEqual(rc, 2)
                self.assertNotIn("CN-01", out)

    def test_output_line_format(self):
        with self.subTest(case="CN-01"):
            p = self.write("設定を確認することができる。\n", name="fmt.md")
            rc, out, err = self.run_cli(p, "--mode", "tech")
            self.assertIn("fmt.md:1: CN-01 「設定を確認することができる。」 → できる（根拠 technical-documentation.doc-65）", out.splitlines())
            self.assertEqual(out.strip().splitlines()[-1], "指摘 1 件")
        with self.subTest(case="LN-01"):
            p = self.write("あ" * 120 + "。\n", name="len.md")
            rc, out, err = self.run_cli(p, "--mode", "tech")
            self.assertRegex(out, r"len\.md:1: LN-01 「%s…」\(120 字\) → .+（根拠 technical-documentation.doc-57" % ("あ" * 20))

    def test_display_path_is_relative(self):
        with self.subTest(case="中"):
            p = self.write("設定を確認することができる。\n", name="sub/in.md")
            rc, out, err = self.run_cli(p, "--mode", "tech", cwd=self.tmp)
            self.assertTrue(out.startswith("sub/in.md:1:"), out)
        with self.subTest(case="外"):
            other = tempfile.TemporaryDirectory()
            self.addCleanup(other.cleanup)
            p = self.write("設定を確認することができる。\n", name="out.md", where=Path(other.name))
            rc, out, err = self.run_cli(p, "--mode", "tech", cwd=self.tmp)
            self.assertTrue(out.startswith("out.md:1:"), out)
            self.assertNotIn(other.name, out)

    def test_control_chars_are_cleaned(self):
        for ch in ("\x1b", "\u202e", "\u2028"):
            with self.subTest(ch=repr(ch)):
                rc, out, err = self.run_cli(self.write("設定を%sすることができる。\n" % ch), "--mode", "tech")
                self.assertIn("CN-01", out)
                self.assertNotIn(ch, out)

    # ---------- 表記ゆれ（NV-01） ----------
    def test_notation_rule_hits_and_misses_its_examples(self):
        nr = self.need_rules()["notation_rule"]
        for mode in nr["modes"]:
            for h in nr["hits"]:
                with self.subTest(mode=mode, hit=h):
                    self.assertIn("NV-01", self.ids(h + "\n", mode))
            for m in nr["misses"]:
                with self.subTest(mode=mode, miss=m):
                    self.assertNotIn("NV-01", self.ids(m + "\n", mode))

    def test_notation_rule_skips_paths_urls_quotes_and_english_sentences(self):
        for text in ("vLLM を入れる。設定は vllm/config.py にある。\n",
                     "vLLM を入れる。手順は https://docs.vllm.ai/en にある。\n",
                     "Token を使う。原文は「the token is used」です。\n",
                     "Token を使う。\nThe server can use the token for many users at once.\n",
                     "Token を使う。原文は The server can use token at once と書く。\n",
                     "```\ntoken\n```\nToken を使う。\n"):
            with self.subTest(text=text[:20]):
                self.assertNotIn("NV-01", self.ids(text))

    def test_notation_rule_reports_once_per_group_at_minority_line(self):
        mod = self.module()
        text = "Token Factory を使う。\ntoken factory は仕組み。\ntoken factory の手順。\n"
        found = [f for f in mod.find(text, mod.load_rules(RULES), "tech") if f[1] == "NV-01"]
        self.assertEqual(1, len(found), found)
        self.assertEqual(1, found[0][0])
        self.assertIn("「token factory」(2 回)", found[0][2])
        self.assertIn("「Token Factory」(1 回)", found[0][2])

    def test_notation_rule_katakana_long_vowel(self):
        self.assertIn("NV-01", self.ids("メモリを足す。\nメモリーは 8 GB。\n"))
        self.assertNotIn("NV-01", self.ids("ユーザーとサーバーを分ける。\n"))

    # ---------- 読点の数（CM-01） ----------
    def test_comma_rule_hits_and_misses_its_examples(self):
        cr = self.need_rules()["comma_rule"]
        for mode in cr["modes"]:
            for h in cr["hits"]:
                with self.subTest(mode=mode, hit=h):
                    self.assertIn(cr["id"], self.ids(h + "\n", mode))
            for m in cr["misses"]:
                with self.subTest(mode=mode, miss=m):
                    self.assertNotIn(cr["id"], self.ids(m + "\n", mode))

    def test_comma_boundary(self):
        three = "あ、い、う、えおかき。\n"
        four = "あ、い、う、え、おかき。\n"
        with self.subTest(n=3):
            self.assertNotIn("CM-01", self.ids(three))
        with self.subTest(n=4):
            self.assertIn("CM-01", self.ids(four))

    def test_density_rule_hits_and_misses_its_examples(self):
        dr = self.need_rules()["density_rule"]
        for t in dr["hits"]:
            self.assertIn("CM-02", self.ids(t + "\n"), t)
        for t in dr["misses"]:
            self.assertNotIn("CM-02", self.ids(t + "\n"), t)
        four = "設定を開き、値を確かめ、変更し、保存し、閉じる。\n"
        self.assertIn("CM-01", self.ids(four))
        self.assertNotIn("CM-02", self.ids(four))  # 4 個以上は CM-01 だけが出す
        self.assertNotIn("CM-02", self.ids("あ、い、う。か、き、く。\n"))  # 2 文の段落は平均を見ない
        self.assertNotIn("CM-02", self.ids("あ、い、う。か、き。さ、し。\n", mode="prose"))  # 技術文書だけ

    DENSE = ("あ、い、う。", "か、き。", "さ、し。")
    PAST = ("確かめました。", "解析しました。", "使いました。")

    def test_tech_paragraph_spans_lines(self):
        """技術文書は一文ごとに改行するので、続いた行を 1 つの段落として CM-02 と EN-01 を見る。"""
        for rid, sents in (("CM-02", self.DENSE), ("EN-01", self.PAST)):
            for name, text in (("一文一改行", "\n".join(sents)), ("箇条書きの 1 項目の続きの行", "- " + "\n  ".join(sents))):
                with self.subTest(rid=rid, case=name):
                    self.assertIn(rid, self.ids(text + "\n"))

    def test_tech_paragraph_breaks(self):
        """どちらの型も、1 行なら出る文を使い、区切りの 1 つずつで出なくなることを見る。"""
        breaks = (("空行", "\n\n"), ("箇条書き", "\n- "), ("番号", "\n1. "), ("丸括弧の番号", "\n（1）"), ("丸数字", "\n① "),
                  ("中黒の箇条書き", "\n・"), ("記号の箇条書き", "\n● "), ("全角の番号", "\n１．"), ("脚注の定義", "\n[^a]: "), ("見出し", "\n# 見出し\n"), ("表", "\n| 表 |\n"),
                  ("引用", "\n> 引用\n"), ("コード", "\n```\nx\n```\n"), ("日本語の無い行", "\nEnglish only.\n"))
        for rid, sents in (("CM-02", self.DENSE), ("EN-01", self.PAST)):
            self.assertIn(rid, self.ids("".join(sents) + "\n"))
            for name, sep in breaks:
                with self.subTest(rid=rid, case=name):
                    self.assertNotIn(rid, self.ids(sep.join(sents) + "\n"))

    def test_tech_paragraph_ignores_marks_after_period(self):
        """句点の後の脚注の印と太字の閉じは、文に数えず、段落も切らない。"""
        for name, text in (("脚注", "確かめました。[^1]\n解析しました。\n使いました。\n"),
                           ("太字", "確かめました。\n**解析しました。**\n使いました。\n")):
            with self.subTest(case=name):
                self.assertIn("EN-01", self.ids(text))
        self.assertNotIn("CM-02", self.ids("設定を開き、値を見て、直す。[^1]\n次に、表を開き、保存する。\n"))  # 2 文なので平均を見ない

    def test_tech_sentence_without_japanese_is_still_a_sentence(self):
        """「OK。」のような日本語の無い文は、文末の連続を切り、読点の平均の分母にも入る。印と、「。」「！」「？」で終わらない切れ端は入らない。"""
        for name, mark in (("英字の文", "OK。"), ("太字の英字の文", "**OK。**"), ("数字の文", "100%。"), ("改行した英字の文", "OK。\n"),
                           ("全角の感嘆符", "OK！"), ("全角の疑問符", "OK？")):
            with self.subTest(case=name):
                self.assertNotIn("EN-01", self.ids("確かめました。" + mark + "解析しました。使いました。\n"))
                self.assertNotIn("CM-02", self.ids("あ、い、う。か、き。" + mark + "さ、し。\n"))  # 読点 4 個 / 4 文 = 1.0
        for name, mark in (("脚注の印", "[^note1]"), ("脚注の印が 2 つ", "[^1][^2]"), ("太字の閉じ", "**"), ("絵文字", "🎉"),
                           ("句点で終わらない切れ端", "CR-1）"), ("HTML のコメント", "<!-- KH-1 -->"), ("半角の ! で始まる命令", "!analyze -v "),
                           ("半角の感嘆符", "OK!"), ("句点の付いた脚注の印", "[^note1]。"), ("句点の付いた絵文字", "🎉。")):
            with self.subTest(case=name):
                self.assertIn("EN-01", self.ids("確かめました。解析しました。" + mark + "使いました。" + mark + "\n"))
                self.assertIn("CM-02", self.ids("あ、い、う。か、き。さ、し。" + mark + "\n"))  # 4 個 / 3 文

    def test_tech_half_width_mark_inside_a_sentence_does_not_add_a_sentence(self):
        """URL や名前の中の半角の ? と ! の後ろの切れ端は、句点で終わっていても、別の文に数えない。"""
        for name, tail in (("URL", "https://example.com/?id=3。"), ("名前", "Yahoo! JAPAN。")):
            with self.subTest(case=name):
                self.assertNotIn("CM-02", self.ids("あ、い、う。か、き、参照は " + tail + "\n"))  # 2 文なので平均を見ない

    def test_tech_paragraph_does_not_join_other_lines(self):
        """文の途中の改行・frontmatter・引用だけの行をはさむ所は、つながない。"""
        for name, text in (("文の途中の改行", "この手順では、設定の画面を開き、値を\n確かめたうえで、担当の人に、結果を\n知らせてから、作業を終える。\n"),
                           ("frontmatter", "---\ntitle: あ、い、う\ndescription: か、き、く\nsummary: さ、し\n---\n"),
                           ("発言だけの行", "確かめました。\n「はい、使えます。」\n解析しました。\n使いました。\n")):
            with self.subTest(case=name):
                self.assertEqual(self.ids(text) & {"CM-02", "EN-01"}, set())

    def test_prose_and_find_default_keep_one_line_per_paragraph(self):
        """散文は 1 行を 1 段落と数える。find を直接呼ぶ側（欄を 1 行ずつ渡す）も同じ。"""
        text = "\n".join(self.PAST) + "\n"
        self.assertNotIn("EN-01", self.ids(text, mode="prose"))
        mod = self.module()
        found = mod.find(text + "\n" + "\n".join(self.DENSE), mod.load_rules(RULES), "tech")
        self.assertEqual([f for f in found if f[1] in ("EN-01", "CM-02")], [])

    def test_tech_paragraph_reports_position(self):
        rc, out, _err = self.run_cli(self.write("前の段落です。\n\n" + "\n".join(self.DENSE) + "\n\n" + "\n".join(self.PAST) + "\n"),
                                     "--mode", "tech")
        self.assertEqual(rc, 1)
        self.assertEqual(re.findall(r":(\d+): (CM-02|EN-01) ", out), [("3", "CM-02"), ("9", "EN-01")])  # 平均は段落の最初の行、文末は 3 文目の行

    def test_comma_rule_skips_tables_headings_and_code(self):
        sent = "あ、い、う、え、おかき。"
        for text in ("| " + sent + " |\n", "# " + sent + "\n", "```\n" + sent + "\n```\n", "> " + sent + "\n"):
            with self.subTest(text=text[:6]):
                self.assertNotIn("CM-01", self.ids(text))

    def test_comma_rule_counts_per_sentence_not_per_line(self):
        self.assertNotIn("CM-01", self.ids("あ、い、うえ。か、き、くけ。さ、し、すせ。\n"))

    def test_broken_comma_rule_raises(self):
        mod = self.module()
        base = self.need_rules()
        cr = base["comma_rule"]
        bads = (("キー欠け", {k: v for k, v in cr.items() if k != "max_commas"}),
                ("max_commas が文字", dict(cr, max_commas="3")),
                ("max_commas が負", dict(cr, max_commas=-1)),
                ("modes が空", dict(cr, modes=[])))
        er = base["ending_rule"]
        bads += (("ending の modes が空", "ending_rule", dict(er, modes=[])),
                 ("ending の hits が空", "ending_rule", dict(er, hits=[])),
                 ("ending の max_run が 0", "ending_rule", dict(er, groups=[dict(er["groups"][0], max_run=0)])))
        bads = tuple(b if len(b) == 3 else (b[0], "comma_rule", b[1]) for b in bads)
        for i, (name, key, bad) in enumerate(bads):
            with self.subTest(case=name):
                d = dict(base)
                d[key] = bad
                p = self.tmp / ("bad_%d.json" % i)
                p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
                with self.assertRaises(mod.RulesError):
                    mod.load_rules(p)

    # ---------- 日本語の基準のカタログ（japanese-writing.json）と採点の対応表 ----------
    def test_scoring_evidence_catalog_ids_exist(self):
        scoring = json.loads((SKILL / "criteria" / "scoring.json").read_text(encoding="utf-8"))
        cat = json.loads((SKILL / "criteria" / "japanese-writing.json").read_text(encoding="utf-8"))
        have = {p["id"] for p in cat["practices"]}
        ec = scoring["evidence_catalog"]
        ids = []
        for group in ("by_criterion", "by_blocker", "other_uses"):
            for k, v in ec[group].items():
                ids += [(group + "." + k, i) for i in v]
        self.assertTrue(ids)
        self.assertEqual([x for x in ids if x[1] not in have], [])
        criteria = {c["id"] for c in scoring["criteria"]}
        blockers = {b["id"] for b in scoring["blocker_checks"]["items"]}
        self.assertEqual(set(ec["by_criterion"]) - criteria, set())
        self.assertEqual(set(ec["by_blocker"]) - blockers, set())

    def test_every_catalog_item_is_mapped_or_has_a_reason(self):
        scoring = json.loads((SKILL / "criteria" / "scoring.json").read_text(encoding="utf-8"))
        cat = json.loads((SKILL / "criteria" / "japanese-writing.json").read_text(encoding="utf-8"))
        ec = scoring["evidence_catalog"]
        mapped = {i for g in ("by_criterion", "by_blocker", "other_uses") for v in ec[g].values() for i in v}
        unmapped = ec["unmapped"]
        rules = (SKILL / "criteria" / "concision.json").read_text(encoding="utf-8")
        self.assertEqual([i for i in unmapped if '"%s"' % i not in rules], [])  # 理由に書いた機械の検査が今も引いているか
        self.assertTrue(all(isinstance(r, str) and r.strip() for r in unmapped.values()))
        self.assertEqual(mapped & set(unmapped), set())
        self.assertEqual({p["id"] for p in cat["practices"]}, mapped | set(unmapped))

    def test_catalog_has_sources_and_verbatim_evidence(self):
        cat = json.loads((SKILL / "criteria" / "japanese-writing.json").read_text(encoding="utf-8"))
        sids = {s["id"] for s in cat["sources"]}
        self.assertEqual(sids, {"bunka-koyoubun", "jtf-style-guide", "bunka-keigo", "bunka-yasashii", "nakamura-gendai-2023"})
        for s in cat["sources"]:
            self.assertTrue(s["url"].startswith("https://") and len(s["sha256"]) == 64, s["id"])
        for p in cat["practices"]:
            with self.subTest(id=p["id"]):
                self.assertTrue(p["evidence"])
                self.assertIn(p["ext"]["category"], cat["ext"]["categories"])
                for e in p["evidence"]:
                    self.assertIn(e["source_id"], sids)
                    self.assertEqual(e["quote_kind"], "verbatim")
                    self.assertLessEqual(len(e["quote"]), 150)

    # ---------- concision.json と basis ----------
    def test_basis_ids_exist(self):
        errors, skip = basis_problems(self.need_rules(), REPO_ROOT)
        self.assertEqual(errors, [])
        if skip:
            self.skipTest(skip)  # architecture-diagram-docs の無いリポジトリへ移した時（分岐は次の試験で確かめる）

    def test_basis_problems_branches(self):
        good = {"patterns": [{"id": "CN-01", "basis": ["technical-documentation.doc-65"]}], "length_rule": {"id": "LN-01", "basis": ["technical-documentation.doc-57"]}}
        vp = json.dumps({"practices": [{"id": "technical-documentation.doc-65"}, {"id": "technical-documentation.doc-57"}]})

        def root(name, skill_json=None, skill_dir=False, registry=None):
            r = self.tmp / name
            r.mkdir()
            if skill_dir or skill_json is not None:
                d = r / ".claude" / "skills" / "architecture-diagram-docs" / "criteria"
                d.mkdir(parents=True)
                if skill_json is not None:
                    (d / "doc-practices.json").write_text(skill_json, encoding="utf-8")
            if registry is not None:
                d = r / ".claude" / "skills" / "_shared" / "best-practices"
                d.mkdir(parents=True)
                (d / "index.json").write_text(json.dumps({"catalogs": registry}), encoding="utf-8")
            return r

        def with_basis(b):
            return {"patterns": [{"id": "CN-01", "basis": b}], "length_rule": {"id": "LN-01", "basis": ["technical-documentation.doc-57"]}}

        cases = (
            ("無し", good, root("r1"), "skip"),
            ("json 無し", good, root("r2", skill_dir=True), "criteria/doc-practices.json が無い"),
            ("登録簿の path 無し", good, root("r3", registry=[{"id": "doc-practices", "path": "x/doc-practices.json"}]), "path に file が無い"),
            ("登録簿に無く skill に有り", good, root("r4", skill_json=vp, registry=[{"id": "other", "path": "y.json"}]), "ok"),
            ("空の basis", with_basis([]), root("r5", skill_json=vp), "basis が空"),
            ("形の誤り", with_basis(["DOC44"]), root("r6", skill_json=vp), "basis の形が違う"),
            ("無い id", with_basis(["technical-documentation.doc-999"]), root("r7", skill_json=vp), "basis の観点が無い"),
        )
        if PRACTICE_ID is None:
            self.skipTest("check_doc_practices.py が無い")
        for name, rules, r, want in cases:
            with self.subTest(case=name):
                errors, skip = basis_problems(rules, r)
                if want == "skip":
                    self.assertEqual(errors, [])
                    self.assertTrue(skip)
                elif want == "ok":
                    self.assertEqual(errors, [])
                    self.assertIsNone(skip)
                else:
                    self.assertTrue(any(want in e for e in errors), (name, errors))

    def test_concision_json_schema(self):
        rules = self.need_rules()
        mod = self.module()
        mod.load_rules(RULES)
        # 設計 3 節の表から書いた期待（型の集合・mode・根拠・長さの値）
        want = {"CN-01": ["technical-documentation.doc-65"], "CN-02": ["technical-documentation.doc-65"], "CN-03": ["technical-documentation.doc-65"], "CN-04": ["technical-documentation.doc-65"], "CN-05": ["technical-documentation.doc-60"], "PN-01": ["technical-documentation.doc-66"], "SP-01": ["technical-documentation.doc-48"]}
        self.assertEqual({p["id"]: p["basis"] for p in rules["patterns"]}, want)
        for p in rules["patterns"]:
            self.assertEqual(sorted(p["modes"]), ["prose", "tech"], p["id"])
        lr = rules["length_rule"]
        self.assertEqual((lr["id"], lr["max_chars"], lr["modes"], lr["basis"]), ("LN-01", 100, ["tech"], ["technical-documentation.doc-57", "technical-documentation.doc-63"]))

    def test_repeated_caveat_is_reported_once_per_extra_sentence(self):
        mod = self.module()
        rules = mod.load_rules(RULES)
        rr = rules["repeat_rule"]
        for text in rr["hits"]:
            self.assertEqual([f[1] for f in mod.find(text, rules, "tech") if f[1] == "RC-01"], ["RC-01"], text)
        for text in rr["misses"]:
            self.assertEqual([f for f in mod.find(text, rules, "tech") if f[1] == "RC-01"], [], text)

    def test_repeated_endings_reported_once_per_run(self):
        mod = self.module()
        rules = mod.load_rules(RULES)
        er = rules["ending_rule"]
        for join in (False, True):  # 例は、1 行 1 段落の時も、続く行をつなぐ時（--mode tech）も同じ結果になる物だけを置く
            for text in er["hits"]:
                self.assertEqual([f[1] for f in mod.find(text, rules, "tech", join_lines=join) if f[1] == "EN-01"], ["EN-01"], text)
            for text in er["misses"]:
                self.assertEqual([f for f in mod.find(text, rules, "tech", join_lines=join) if f[1] == "EN-01"], [], text)
        five = "確かめました。解析させました。使わせました。作らせました。行いました。"
        self.assertEqual(len([f for f in mod.find(five, rules, "tech") if f[1] == "EN-01"]), 1)


if __name__ == "__main__":
    unittest.main()
