"""skill_roster_check.py のテスト（設計: 一覧全体の検査 1 段目 の「テスト戦略」。版は設計書の冒頭を見る）。

実行: python -m unittest discover -s .claude/skills/skills-audit/scripts/tests -v

- 一時ディレクトリに target（project）・home・移植元（source）を作り、main を直接呼ぶ。
- main(argv, source_root=None): source_root はテストから移植元を差し替えるための引数。省略時は
  script の場所から parents[4]（設計「処理系・自然言語・他の環境」）。
- 規則はテストの中で最小の規則 JSON（実物と同じ形）を作って渡す。最後の群だけ実物を読む。
- 識別子の例は架空の値。
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1]
SCRIPT = SCRIPTS / "skill_roster_check.py"
REPO = Path(__file__).resolve().parents[5]
REAL_RULES = REPO / ".claude" / "skills" / "_shared" / "tool-and-description-rules.json"
PROVENANCE = REPO / ".claude" / "skills" / "agent-harness-bootstrap" / "provenance.json"


def M():
    """テストごとに import する（script が無い間は各テストが個別に失敗する）。"""
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    import skill_roster_check  # noqa: E402
    return skill_roster_check


CONDITIONS = {
    "R01": {"missing": "warn", "over_limit": "warn", "angle_brackets": "warn", "unclosed": "warn",
            "yaml_suspect": "warn", "name_format": "warn"},
    "R02": {"over_limit": "error"},
    "R03": {"differs": "error", "same": "warn", "linked": "info"},
    "R04": {"internal_id": "warn"},
    "R07": {"total": "info", "over_budget": "error", "over_budget_possible": "info"},
    "R08": {"hidden_but_listed": "info"},
    "R09": {"total": "info"},
    "R10": {"copy": "warn", "skill_copy": "warn", "copy_same": "info", "source_missing": "info"},
    "R11": {"missing": "error"},
    "R12": {"encoding": "warn", "unreadable": "warn", "too_large": "warn"},
}
RULE_OF = {"R01": "TD-01", "R02": "TD-02", "R03": "TD-13", "R04": "TD-14", "R07": "TD-06", "R08": "TD-06",
           "R09": "TD-08", "R10": "TD-16", "R11": "TD-08", "R12": "TD-01"}
R04_PARAMS = {
    "patterns": ["第[0-9０-９]+(?:[・、,][0-9０-９]+)*条",
                 "(?<![0-9A-Za-z#])#[0-9]{3,5}(?![0-9A-Za-z])",
                 "(?<![A-Za-z0-9])[A-Z]{2,5}-[0-9]{2,}(?![0-9])"],
    "exclude_prefixes": ["ISO", "RFC", "UTF", "JIS", "SHA", "IEC", "CP", "AES", "IEEE", "CVE", "PEP", "ES",
                         "HTTP", "TLS"],
}
R10_PARAMS = {"catalog_basenames": ["anthropic-best-practices.json", "anthropic-best-practices.yaml",
                                    "tool-and-description-rules.json"]}


def make_rules() -> dict:
    checks = []
    for rid, sev in CONDITIONS.items():
        params = {}
        if rid == "R04":
            params = copy.deepcopy(R04_PARAMS)
        if rid == "R10":
            params = copy.deepcopy(R10_PARAMS)
        checks.append({"id": rid, "rule": RULE_OF[rid], "severity": dict(sev), "params": params})
    return {
        "schema": "tool-and-description-rules/v1",
        "rules": [{"id": t} for t in sorted(set(RULE_OF.values()))],
        "roster_checks": checks,
        "roster_scopes": {"external": ["synced"]},
    }


def check_of(rules: dict, rid: str) -> dict:
    return next(c for c in rules["roster_checks"] if c["id"] == rid)


def write(path: Path, text: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_bytes(text.encode("utf-8"))
    return path


def fm(desc=None, when=None, extra="", name=None) -> str:
    lines = ["---"]
    if name is not None:
        lines.append(f"name: {name}")
    if desc is not None:
        lines.append(f"description: {desc}")
    if when is not None:
        lines.append(f"when_to_use: {when}")
    if extra:
        lines.append(extra.rstrip("\n"))
    lines.append("---")
    return "\n".join(lines) + "\n"


def skill(root: Path, name: str, desc="d", when=None, extra="", body="body\n", raw=None) -> Path:
    p = root / name / "SKILL.md"
    write(p, raw if raw is not None else fm(desc, when, extra) + body)
    return p.parent


def command(root: Path, name: str, desc="d", raw=None) -> Path:
    return write(root / f"{name}.md", raw if raw is not None else fm(desc) + "body\n")


def agent(root: Path, fname: str, desc="d", name=None, raw=None) -> Path:
    return write(root / f"{fname}.md", raw if raw is not None else fm(desc, name=name) + "body\n")


def make_link(link: Path, target: Path) -> bool:
    """symlink、作れなければ junction。どちらも作れなければ False。"""
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(str(target), str(link), target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, timeout=30)
        return r.returncode == 0
    return False


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name).resolve()
        self.tgt = self.base / "tgt"
        self.home = self.base / "home"
        self.src = self.base / "src"
        self.outdir = self.base / "out"
        for d in (self.tgt, self.home, self.src, self.outdir):
            d.mkdir()
        self.rules = make_rules()

    def tearDown(self):
        self._tmp.cleanup()

    # 置き場
    @property
    def pskills(self):
        return self.tgt / ".claude" / "skills"

    @property
    def pcommands(self):
        return self.tgt / ".claude" / "commands"

    @property
    def pagents(self):
        return self.tgt / ".claude" / "agents"

    @property
    def hskills(self):
        return self.home / "skills"

    def synced(self, bundle: str) -> Path:
        return self.home / "skills" / "synced" / bundle

    def rules_file(self, rules=None) -> Path:
        p = self.base / "rules.json"
        p.write_text(json.dumps(rules if rules is not None else self.rules, ensure_ascii=False), encoding="utf-8")
        return p

    def run_main(self, argv, source_root=None):
        out, err = io.StringIO(), io.StringIO()
        code = None
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = M().main(argv, source_root=str(source_root or self.src))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def report(self, home=False, extra=(), rules=None, source_root=None, target=None):
        outp = self.outdir / "r.json"
        if outp.exists():
            outp.unlink()
        argv = ["--target", str(target or self.tgt), "--rules", str(self.rules_file(rules)), "--out", str(outp)]
        if home:
            argv += ["--home", str(self.home)]
        argv += list(extra)
        code, out, err = self.run_main(argv, source_root=source_root)
        data = json.loads(outp.read_text(encoding="utf-8")) if outp.exists() else None
        return code, data, err

    @staticmethod
    def findings(data, rid=None, cond=None):
        return [f for f in data["findings"]
                if (rid is None or f["id"] == rid) and (cond is None or f["condition"] == cond)]

    def items(self, data, rid, cond=None):
        return [i for f in self.findings(data, rid, cond) for i in f["items"]]

    def names(self, data, rid, cond=None):
        return sorted(i["name"] for i in self.items(data, rid, cond))

    @staticmethod
    def entry(data, name, kind="skill", scope=None):
        es = [e for e in data["entries"] if e["name"] == name and e["kind"] == kind
              and (scope is None or e["scope"] == scope)]
        assert len(es) == 1, (name, kind, scope, es)
        return es[0]


# ---------------------------------------------------------------- parse_frontmatter
class TestParseFrontmatter(unittest.TestCase):
    def p(self, body: str):
        return M().parse_frontmatter("---\n" + body + "---\nbody\n")

    def test_parse_double_quoted_unescapes(self):
        f, s, y = self.p('description: "a: \\"b\\""\n')
        self.assertEqual(f["description"], 'a: "b"')
        self.assertEqual(len(f["description"]), 6)
        self.assertEqual(s, "ok")

    def test_parse_single_quoted_doubled_quote(self):
        f, _, _ = self.p("description: 'it''s'\n")
        self.assertEqual(f["description"], "it's")

    def test_parse_double_quoted_continues_next_line(self):
        f, _, _ = self.p('description: "ab\n  cd"\n')
        self.assertEqual(f["description"], "ab cd")

    def test_parse_folded_variants_same_length(self):
        for ind in (">", ">-", ">+"):
            f, _, _ = self.p(f"description: {ind}\n  ab\n  cd\n")
            self.assertEqual(f["description"], "ab cd", ind)
            self.assertEqual(len(f["description"]), 5, ind)

    def test_parse_literal_variants_keep_newline(self):
        for ind in ("|", "|-", "|+"):
            f, _, _ = self.p(f"description: {ind}\n  ab\n  cd\n")
            self.assertEqual(f["description"], "ab\ncd", ind)
            self.assertEqual(len(f["description"]), 5, ind)

    def test_parse_literal_keeps_relative_indent(self):
        f, _, _ = self.p("description: |\n  ab\n    cd\n")
        self.assertEqual(f["description"], "ab\n  cd")

    def test_parse_unclosed_quote_is_linear_time(self):
        import time
        body = 'description: "abc\n' + "  xxxxxxxxxx\n" * 20000
        start = time.monotonic()
        M().parse_frontmatter("---\n" + body + "---\nbody\n")
        self.assertLess(time.monotonic() - start, 5.0)

    def test_parse_plain_strips_comment(self):
        f, _, _ = self.p("description: abc # x\n")
        self.assertEqual(f["description"], "abc")

    def test_parse_plain_continuation_joins(self):
        f, _, _ = self.p("description: ab\n  cd\n")
        self.assertEqual(f["description"], "ab cd")

    def test_parse_plain_colon_kept_and_flagged(self):
        f, _, y = self.p("description: 用途: 点検\n")
        self.assertEqual(f["description"], "用途: 点検")
        self.assertIn("description", y)

    def test_parse_quoted_colon_not_flagged(self):
        f, _, y = self.p('description: "用途: 点検"\n')
        self.assertEqual(f["description"], "用途: 点検")
        self.assertEqual(y, [])

    def test_parse_nested_keys_ignored(self):
        f, _, _ = self.p("metadata:\n  version: 1\ndescription: x\n")
        self.assertNotIn("version", f)
        self.assertEqual(f["description"], "x")

    def test_parse_bool_case_insensitive(self):
        f, _, _ = self.p("disable-model-invocation: True\n")
        self.assertIs(f["disable-model-invocation"], True)

    def test_parse_flow_kept_as_string(self):
        f, _, _ = self.p("tools: [a, b]\n")
        self.assertEqual(f["tools"], "[a, b]")

    def test_parse_unclosed_status(self):
        _, s, _ = M().parse_frontmatter("---\ndescription: x\nbody\n")
        self.assertEqual(s, "unclosed")

    def test_parse_crlf_and_bom_same_result(self):
        text = "---\ndescription: >\n  ab\n  cd\nname: n\n---\nbody\n"
        base = M().parse_frontmatter(text)
        self.assertEqual(M().parse_frontmatter(text.replace("\n", "\r\n")), base)
        self.assertEqual(M().parse_frontmatter("﻿" + text), base)

    def test_parse_double_quoted_newline_tab_unescaped(self):
        f, _, _ = self.p('description: "a\\nb\\tc"\n')
        self.assertEqual(f["description"], "a\nb\tc")
        self.assertEqual(len(f["description"]), 5)

    def test_parse_folded_blank_line_is_newline(self):
        f, _, _ = self.p("description: >\n  ab\n\n  cd\n")
        self.assertEqual(f["description"], "ab\ncd")


# ---------------------------------------------------------------- scan
class TestScan(Base):
    def test_scan_skips_underscore_dot_and_no_skill_dirs(self):
        skill(self.pskills, "_shared")
        skill(self.pskills, ".trash")
        (self.pskills / "nodir").mkdir(parents=True)
        write(self.pskills / "nodir" / "README.md", "x")
        skill(self.pskills, "ok")
        _, data, _ = self.report()
        self.assertEqual([e["name"] for e in data["entries"] if e["kind"] == "skill"], ["ok"])

    def test_scan_home_only_when_given(self):
        skill(self.hskills, "pers")
        command(self.home / "commands", "hcmd")
        agent(self.home / "agents", "hag")
        skill(self.synced("bundleA"), "syn")
        _, data, _ = self.report()
        self.assertEqual(data["entries"], [])
        _, data, _ = self.report(home=True)
        self.assertEqual(self.entry(data, "pers")["scope"], "personal")
        self.assertEqual(self.entry(data, "hcmd", "command")["scope"], "personal")
        self.assertEqual(self.entry(data, "hag", "agent")["scope"], "personal")
        e = self.entry(data, "syn")
        self.assertEqual(e["scope"], "synced")
        self.assertEqual(e["bundle"], "bundleA")

    def test_scan_home_skips_underscore_and_dot(self):
        command(self.home / "commands", "_hidden")
        skill(self.hskills, ".trash")
        skill(self.hskills, "_x")
        _, data, _ = self.report(home=True)
        self.assertEqual(data["entries"], [])

    def test_scan_command_without_frontmatter_uses_first_line(self):
        command(self.pcommands, "c", raw="\nFirst line\nmore\n")
        _, data, _ = self.report()
        e = self.entry(data, "c", "command")
        self.assertEqual(e["description"], "First line")
        self.assertEqual(e["description_source"], "first_line")

    def test_scan_unclosed_frontmatter_first_line_skips_dashes(self):
        skill(self.pskills, "s", raw="---\n\nHello world\nmore\n")
        _, data, _ = self.report()
        e = self.entry(data, "s")
        self.assertEqual(e["frontmatter_status"], "unclosed")
        self.assertEqual(e["description"], "Hello world")

    def test_scan_names_from_dir_and_file(self):
        skill(self.pskills, "dir-name")
        command(self.pcommands, "file-name")
        agent(self.pagents, "x", name="y")
        agent(self.pagents, "z")
        _, data, _ = self.report()
        got = sorted((e["kind"], e["name"]) for e in data["entries"])
        self.assertEqual(got, [("agent", "y"), ("agent", "z"), ("command", "file-name"), ("skill", "dir-name")])

    def test_scan_invalid_utf8_continues_with_r12(self):
        skill(self.pskills, "bad", raw=fm("d").encode() + b"body \xff\xfe\n")
        skill(self.pskills, "good")
        _, data, _ = self.report()
        self.assertEqual(self.names(data, "R12", "encoding"), ["bad"])
        self.assertEqual(self.findings(data, "R12", "encoding")[0]["severity"], "warn")
        self.entry(data, "good")

    def test_scan_binary_hash_ignores_crlf(self):
        a = skill(self.pskills, "a")
        write(a / "data.bin", b"\x00\x01\r\n")
        b = skill(self.hskills, "a")
        write(b / "data.bin", b"\x00\x01\n")
        _, data, _ = self.report(home=True)
        self.assertEqual(self.entry(data, "a", scope="project")["sha256"],
                         self.entry(data, "a", scope="personal")["sha256"])

    def test_scan_hash_crlf_across_chunk_boundary(self):
        a = skill(self.pskills, "a")
        write(a / "data.bin", b"x" * 65535 + b"\r\n" + b"y")
        b = skill(self.hskills, "a")
        write(b / "data.bin", b"x" * 65535 + b"\n" + b"y")
        _, data, _ = self.report(home=True)
        self.assertEqual(self.entry(data, "a", scope="project")["sha256"],
                         self.entry(data, "a", scope="personal")["sha256"])

    def test_scan_link_loop_via_junction_or_symlink_in_catalog(self):
        d = self.tgt / ".claude" / "docs"
        d.mkdir(parents=True)
        if not make_link(d / "loop", self.tgt / ".claude"):
            self.skipTest("link を作れない環境")
        write(self.src / ".claude" / "skills" / "_shared" / "k.json", "{}")
        code, data, _ = self.report()
        self.assertIn(code, (0, 1))

    def test_scan_hash_independent_of_link_order(self):
        a = skill(self.pskills, "s", desc="x")
        write(a / "refs" / "r.md", "ref")
        write(a / "z.md", "zz")
        b = skill(self.hskills, "s", desc="x")
        write(b / "z.md", "zz")
        real_refs = self.base / "refs_real"
        write(real_refs / "r.md", "ref")
        if not make_link(b / "refs", real_refs):
            self.skipTest("link を作れない環境")
        code, data, _ = self.report(home=True)
        f = self.findings(data, "R03")
        self.assertEqual([(x["condition"], x["severity"]) for x in f], [("same", "warn")])
        self.assertEqual(code, 0)

    def test_scan_undecodable_file_name_does_not_stop(self):
        d = skill(self.pskills, "s")
        try:
            write(d / "f\ud800.md", "x")
        except (OSError, UnicodeError, ValueError):
            self.skipTest("lone surrogate の名前を作れない環境")
        code, data, _ = self.report()
        self.assertIn(code, (0, 1))
        self.assertTrue(self.entry(data, "s")["sha256"])

    def test_scan_catalog_excludes_worktrees(self):
        write(self.tgt / ".claude" / "worktrees" / "w" / "anthropic-best-practices.json", "{}")
        write(self.src / ".claude" / "skills" / "_shared" / "other.json", "{}")
        _, data, _ = self.report()
        self.assertEqual(self.findings(data, "R10", "copy"), [])

    @unittest.skipUnless(os.name == "nt", "Windows のみ")
    def test_scan_linked_false_for_case_variant_target(self):
        skill(self.pskills, "s")
        variant = str(self.tgt).swapcase()
        _, data, _ = self.report(target=variant)
        self.assertFalse(self.entry(data, "s")["linked"])

    def test_scan_linked_false_for_short_name_target(self):
        if os.name != "nt":
            self.skipTest("Windows のみ")
        import ctypes
        long_dir = self.base / "long directory name for short"
        long_dir.mkdir()
        skill(long_dir / ".claude" / "skills", "s")
        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetShortPathNameW(str(long_dir), buf, 1024)
        if n == 0 or buf.value.lower() == str(long_dir).lower():
            self.skipTest("短い名前が得られない環境")
        _, data, _ = self.report(target=buf.value)
        self.assertFalse(self.entry(data, "s")["linked"])

    def test_scan_utf16_counts_supplementary(self):
        skill(self.pskills, "s", desc="\U0001F600")
        _, data, _ = self.report()
        e = self.entry(data, "s")
        self.assertEqual(e["description_chars"], 1)
        self.assertEqual(e["description_utf16"], 2)

    def test_scan_unreadable_file_r12_continues(self):
        if os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0):
            self.skipTest("POSIX の非 root でのみ権限を外せる")
        d = skill(self.pskills, "locked")
        skill(self.pskills, "open")
        os.chmod(d / "SKILL.md", 0)
        try:
            _, data, _ = self.report()
        finally:
            os.chmod(d / "SKILL.md", 0o644)
        self.assertIn("locked", self.names(data, "R12", "unreadable"))
        self.entry(data, "open")

    def test_scan_too_large_r12(self):
        skill(self.pskills, "big", desc="x", body="y" * (1024 * 1024 + 10))
        _, data, _ = self.report()
        self.assertEqual(self.names(data, "R12", "too_large"), ["big"])
        self.assertEqual(self.entry(data, "big")["description"], "x")

    def test_scan_link_loop_terminates(self):
        d = skill(self.pskills, "loopy")
        if not make_link(d / "loop", d):
            self.skipTest("link を作れない環境")
        code, data, _ = self.report()
        self.assertIn(code, (0, 1))
        self.assertTrue(self.entry(data, "loopy")["sha256"])

    def test_scan_non_candidates_not_in_output(self):
        write(self.tgt / ".claude" / "settings.local.json", '{"token": "TOKEN-XYZ"}')
        write(self.src / ".claude" / "skills" / "_shared" / "settings.local.json", "{}")
        skill(self.pskills, "s")
        _, data, _ = self.report(extra=["--absolute-paths"])
        self.assertNotIn("TOKEN-XYZ", json.dumps(data, ensure_ascii=False))
        self.assertEqual(self.findings(data, "R10", "source_missing"), [])
        self.assertEqual(self.findings(data, "R10", "copy"), [])

    def test_scan_source_missing(self):
        skill(self.pskills, "s")
        _, data, _ = self.report()
        r10 = self.findings(data, "R10")
        self.assertEqual([(f["condition"], f["severity"]) for f in r10], [("source_missing", "info")])


# ---------------------------------------------------------------- R01・R02・R11・R12
class TestLimits(Base):
    def test_r01_over_limit_1024_ok_1025_warns(self):
        skill(self.pskills, "ok", desc="a" * 1024)
        skill(self.pskills, "ng", desc="a" * 1025)
        code, data, _ = self.report()
        self.assertEqual(self.names(data, "R01", "over_limit"), ["ng"])
        self.assertEqual(self.findings(data, "R01", "over_limit")[0]["severity"], "warn")
        self.assertEqual(code, 0)

    def test_r01_over_limit_counts_utf16(self):
        skill(self.pskills, "s", desc="a" * 1023 + "\U0001F600")
        _, data, _ = self.report()
        self.assertEqual(self.names(data, "R01", "over_limit"), ["s"])

    def test_r01_severity_from_rules_json(self):
        check_of(self.rules, "R01")["severity"]["over_limit"] = "error"
        skill(self.pskills, "s", desc="a" * 1025)
        code, data, _ = self.report()
        self.assertEqual(self.findings(data, "R01", "over_limit")[0]["severity"], "error")
        self.assertEqual(code, 1)

    def test_r01_angle_brackets_warns(self):
        skill(self.pskills, "s", desc='"use <x> here"')
        _, data, _ = self.report()
        self.assertEqual(self.names(data, "R01", "angle_brackets"), ["s"])

    def test_r01_missing_warns(self):
        skill(self.pskills, "s", raw=fm(None, extra="name: s") + "body\n")
        _, data, _ = self.report()
        self.assertEqual(self.names(data, "R01", "missing"), ["s"])

    def test_r01_unclosed_warns(self):
        skill(self.pskills, "s", raw="---\ndescription: x\nbody\n")
        _, data, _ = self.report()
        self.assertEqual(self.names(data, "R01", "unclosed"), ["s"])

    def test_r01_yaml_suspect_warns(self):
        skill(self.pskills, "s", desc="用途: 点検")
        _, data, _ = self.report()
        self.assertEqual(self.names(data, "R01", "yaml_suspect"), ["s"])

    def test_r01_yaml_suspect_when_to_use_only(self):
        skill(self.pskills, "s", desc='"用途: 点検"', when="時: 監査")
        _, data, _ = self.report()
        self.assertEqual(self.names(data, "R01", "yaml_suspect"), ["s"])

    def test_r01_name_format_warns(self):
        skill(self.pskills, "Bad_Name")
        skill(self.pskills, "a" * 65)
        skill(self.pskills, "b" * 64)
        _, data, _ = self.report()
        self.assertEqual(self.names(data, "R01", "name_format"), sorted(["Bad_Name", "a" * 65]))

    def test_r02_1536_ok_1537_errors(self):
        skill(self.pskills, "s", desc="a" * 1000, when="b" * 536)
        code, data, _ = self.report()
        self.assertEqual(self.findings(data, "R02"), [])
        self.assertEqual(code, 0)
        skill(self.pskills, "s", desc="a" * 1000, when="b" * 537)
        code, data, _ = self.report()
        self.assertEqual(self.names(data, "R02", "over_limit"), ["s"])
        self.assertEqual(self.findings(data, "R02")[0]["severity"], "error")
        self.assertEqual(code, 1)

    def test_r11_agent_without_description_errors(self):
        agent(self.pagents, "a", raw=fm(None, name="a") + "body\n")
        code, data, _ = self.report()
        self.assertEqual(self.names(data, "R11", "missing"), ["a"])
        self.assertEqual(self.findings(data, "R11")[0]["severity"], "error")
        self.assertEqual(code, 1)


# ---------------------------------------------------------------- R03
class TestDuplicates(Base):
    def r03(self, data):
        f = self.findings(data, "R03")
        self.assertEqual(len(f), 1, f)
        return f[0]

    def test_r03_project_vs_synced_differs_error(self):
        skill(self.pskills, "s", desc="x")
        skill(self.synced("B"), "s", desc="y")
        _, data, _ = self.report(home=True)
        f = self.r03(data)
        self.assertEqual((f["condition"], f["severity"]), ("differs", "error"))
        self.assertEqual(len(f["items"]), 2)

    def test_r03_skill_vs_command_same_name(self):
        skill(self.pskills, "a")
        command(self.pcommands, "a")
        _, data, _ = self.report()
        f = self.r03(data)
        self.assertEqual(sorted(i["kind"] for i in f["items"]), ["command", "skill"])

    def test_r03_case_insensitive_key(self):
        skill(self.pskills, "Alpha-A")
        skill(self.hskills, "alpha-a", desc="other")
        _, data, _ = self.report(home=True)
        self.assertEqual(sorted(i["name"] for i in self.r03(data)["items"]), ["Alpha-A", "alpha-a"])

    def test_r03_synced_bundles_differ_downgraded_to_warn(self):
        skill(self.synced("A"), "s", desc="x")
        skill(self.synced("B"), "s", desc="y")
        _, data, _ = self.report(home=True)
        f = self.r03(data)
        self.assertEqual((f["condition"], f["severity"]), ("differs", "warn"))

    def test_r03_synced_bundles_same_downgraded_to_info(self):
        skill(self.synced("A"), "s", desc="x")
        skill(self.synced("B"), "s", desc="x")
        _, data, _ = self.report(home=True)
        f = self.r03(data)
        self.assertEqual((f["condition"], f["severity"]), ("same", "info"))

    def test_r03_crlf_only_difference_is_same_warn(self):
        skill(self.pskills, "s", raw=fm("x") + "body\n")
        skill(self.hskills, "s", raw=(fm("x") + "body\n").replace("\n", "\r\n"))
        _, data, _ = self.report(home=True)
        f = self.r03(data)
        self.assertEqual((f["condition"], f["severity"]), ("same", "warn"))

    def test_r03_reference_file_difference_is_differs(self):
        a = skill(self.pskills, "s", desc="x")
        b = skill(self.hskills, "s", desc="x")
        write(a / "references" / "r.md", "one")
        write(b / "references" / "r.md", "two")
        _, data, _ = self.report(home=True)
        f = self.r03(data)
        self.assertEqual((f["condition"], f["severity"]), ("differs", "error"))

    def test_r03_link_is_linked_info(self):
        a = skill(self.pskills, "s")
        if not make_link(self.hskills / "s", a):
            self.skipTest("symlink も junction も作れない環境")
        _, data, _ = self.report(home=True)
        f = self.r03(data)
        self.assertEqual((f["condition"], f["severity"]), ("linked", "info"))

    def test_r03_three_way_with_link_and_differing_copy_error(self):
        a = skill(self.pskills, "s", desc="x")
        if not make_link(self.hskills / "s", a):
            self.skipTest("symlink も junction も作れない環境")
        skill(self.synced("B"), "s", desc="y")
        _, data, _ = self.report(home=True)
        f = self.r03(data)
        self.assertEqual((f["condition"], f["severity"]), ("differs", "error"))
        self.assertEqual(len(f["items"]), 3)

    def test_r03_different_names_or_agent_not_reported(self):
        skill(self.pskills, "a")
        skill(self.pskills, "b")
        agent(self.pagents, "a")
        agent(self.home / "agents", "x", name="x")
        agent(self.pagents, "x2", name="x")
        _, data, _ = self.report(home=True)
        self.assertEqual(self.findings(data, "R03"), [])

    def test_r03_key_ignores_space_and_invisible(self):
        skill(self.pskills, "alpha-a")
        skill(self.hskills, "alpha​-a", desc="p")
        command(self.pcommands, "alpha -a")
        _, data, _ = self.report(home=True)
        self.assertEqual(len(self.r03(data)["items"]), 3)

    def test_r03_key_nfkc_fullwidth_and_dash(self):
        skill(self.pskills, "alpha-a")
        skill(self.hskills, "ａｌｐｈａ-a", desc="p")
        command(self.pcommands, "alpha‐a")
        _, data, _ = self.report(home=True)
        self.assertEqual(len(self.r03(data)["items"]), 3)

    def test_apply_external_downgrades_r01_for_synced(self):
        skill(self.synced("A"), "syn", desc='"a <b>"')
        skill(self.pskills, "proj", desc='"a <b>"')
        _, data, _ = self.report(home=True)
        sev = {f["items"][0]["name"]: f["severity"] for f in self.findings(data, "R01", "angle_brackets")}
        self.assertEqual(sev, {"syn": "info", "proj": "warn"})


# ---------------------------------------------------------------- R04
class TestInternalIds(Base):
    def test_r04_hits(self):
        for i, s in enumerate(["第3条", "第2・5条", "#0123", "規則AB-12の", "CD-0001を"]):
            skill(self.pskills, f"s{i}", desc=f'"x {s} y"')
        _, data, _ = self.report()
        self.assertEqual(self.names(data, "R04", "internal_id"), [f"s{i}" for i in range(5)])
        self.assertTrue(all(f["severity"] == "warn" for f in self.findings(data, "R04")))

    def test_r04_non_hits(self):
        non = ["#12", "#333333", "#a1b2c3", "1,024 文字", "ISO-8601", "RFC-2119", "SHA-256", "CP-932", "AES-256",
               "IEEE-754", "CVE-2024", "PEP-484", "HTTP-200"]
        for i, s in enumerate(non):
            skill(self.pskills, f"n{i}", desc=f'"x {s} y"')
        _, data, _ = self.report()
        self.assertEqual(self.findings(data, "R04"), [])

    def test_r04_known_false_positive_three_digit_color(self):
        skill(self.pskills, "c", desc='"color #333 here"')
        _, data, _ = self.report()
        self.assertEqual(self.names(data, "R04", "internal_id"), ["c"])

    def test_r04_checks_when_to_use_command_agent(self):
        skill(self.pskills, "s", desc="plain", when='"see 第3条"')
        command(self.pcommands, "c", desc='"see #0123"')
        agent(self.pagents, "g", desc='"see 第4条"')
        _, data, _ = self.report()
        got = sorted((i["kind"], i["name"]) for i in self.items(data, "R04"))
        self.assertEqual(got, [("agent", "g"), ("command", "c"), ("skill", "s")])

    def test_r04_fullwidth_digits_hit(self):
        skill(self.pskills, "s", desc='"x 第３条 y"')
        _, data, _ = self.report()
        self.assertEqual(self.names(data, "R04"), ["s"])


# ---------------------------------------------------------------- R07
class TestListing(Base):
    def totals(self, data):
        return data["totals"]

    def test_r07_excludes_disabled(self):
        skill(self.pskills, "a", desc="a" * 10)
        skill(self.pskills, "b", desc="b" * 20)
        skill(self.pskills, "c", desc="c" * 50, extra="disable-model-invocation: true")
        _, data, _ = self.report()
        self.assertEqual(self.totals(data)["listed_chars_all_min"], 30)
        self.assertEqual(self.totals(data)["listed_chars_all_max"], 30)

    def test_r07_caps_at_1536(self):
        skill(self.pskills, "a", desc="a" * 1500, when="b" * 100)
        _, data, _ = self.report()
        self.assertEqual(self.entry(data, "a")["listed_chars"], 1536)

    def test_r07_personal_overrides_project(self):
        skill(self.pskills, "a", desc="a" * 10)
        skill(self.hskills, "a", desc="b" * 8)
        _, data, _ = self.report(home=True)
        self.assertEqual(self.totals(data)["listed_chars_all_min"], 8)

    def test_r07_same_realpath_counted_once(self):
        a = skill(self.pskills, "a", desc="a" * 10)
        if not make_link(self.hskills / "b", a):
            self.skipTest("symlink も junction も作れない環境")
        _, data, _ = self.report(home=True)
        self.assertEqual(self.totals(data)["listed_chars_all_min"], 10)

    def test_r07_skill_wins_over_command(self):
        skill(self.pskills, "a", desc="a" * 7)
        command(self.pcommands, "a", desc="b" * 10)
        _, data, _ = self.report()
        self.assertEqual(self.totals(data)["listed_chars_all_min"], 7)

    def test_r07_kind_priority_before_scope(self):
        skill(self.pskills, "a", desc="a" * 10)
        command(self.home / "commands", "a", desc="b" * 12)
        _, data, _ = self.report(home=True)
        self.assertEqual(self.totals(data)["listed_chars_all_min"], 10)

    def test_r07_winner_disabled_counts_zero(self):
        skill(self.hskills, "a", desc="a" * 10, extra="disable-model-invocation: true")
        skill(self.pskills, "a", desc="b" * 10)
        _, data, _ = self.report(home=True)
        self.assertEqual(self.totals(data)["listed_chars_all_min"], 0)

    def test_r07_synced_bundles_min_max(self):
        skill(self.synced("A"), "s", desc="a" * 20)
        skill(self.synced("B"), "s", desc="b" * 30)
        _, data, _ = self.report(home=True)
        t = self.totals(data)
        self.assertEqual((t["listed_chars_all_max"], t["listed_chars_all_min"]), (50, 20))
        self.assertEqual(t["listed_chars_by_bundle"], {"A": 20, "B": 30})
        skill(self.synced("B"), "s", desc="b" * 20)
        _, data, _ = self.report(home=True)
        t = self.totals(data)
        self.assertEqual((t["listed_chars_all_max"], t["listed_chars_all_min"]), (40, 20))

    def test_r07_budget_error_and_exit(self):
        skill(self.pskills, "a", desc="a" * 10)
        skill(self.pskills, "b", desc="b" * 20)
        code, data, _ = self.report(extra=["--budget-chars", "29"])
        self.assertEqual(self.findings(data, "R07", "over_budget")[0]["severity"], "error")
        self.assertEqual(code, 1)
        code, data, _ = self.report(extra=["--budget-chars", "30"])
        self.assertEqual(self.findings(data, "R07", "over_budget"), [])
        self.assertEqual(code, 0)

    def test_r07_budget_possible_info(self):
        skill(self.pskills, "p", desc="p" * 10)
        skill(self.synced("A"), "s", desc="a" * 20)
        skill(self.synced("B"), "s", desc="b" * 20)
        code, data, _ = self.report(home=True, extra=["--budget-chars", "40"])
        self.assertEqual(self.findings(data, "R07", "over_budget"), [])
        self.assertEqual(self.findings(data, "R07", "over_budget_possible")[0]["severity"], "info")
        self.assertEqual(code, 0)

    def test_r07_listed_chars_by_scope(self):
        skill(self.pskills, "p", desc="p" * 10)
        skill(self.hskills, "q", desc="q" * 12)
        skill(self.synced("A"), "s", desc="s" * 20)
        _, data, _ = self.report(home=True)
        self.assertEqual(self.totals(data)["listed_chars_by_scope"], {"project": 10, "personal": 12, "synced": 20})


# ---------------------------------------------------------------- R08・R09・R10
class TestOthers(Base):
    def test_r08_hidden_but_listed(self):
        skill(self.pskills, "h", extra="user-invocable: false")
        skill(self.pskills, "both", extra="user-invocable: false\ndisable-model-invocation: true")
        _, data, _ = self.report()
        self.assertEqual(self.names(data, "R08", "hidden_but_listed"), ["h"])

    def test_r09_agent_total_not_in_listing(self):
        agent(self.pagents, "a", desc="a" * 10)
        agent(self.pagents, "b", desc="b" * 15)
        _, data, _ = self.report()
        self.assertEqual(data["totals"]["agent_description_chars"], 25)
        self.assertEqual(data["totals"]["listed_chars_all_max"], 0)
        r09 = self.findings(data, "R09", "total")
        self.assertEqual([f["severity"] for f in r09], ["info"])

    def shared_src(self, rel, text):
        return write(self.src / ".claude" / "skills" / "_shared" / rel, text)

    def shared_tgt(self, rel, text):
        return write(self.tgt / ".claude" / "skills" / "_shared" / rel, text)

    def test_r10_catalog_basename_copy(self):
        self.shared_src("keep.json", "{}")
        self.shared_tgt("anthropic-best-practices.yaml", "x: 1")
        _, data, _ = self.report()
        f = self.findings(data, "R10", "copy")
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0]["severity"], "warn")

    def test_r10_shared_relpath_hash_diff_and_same(self):
        self.shared_src("x.json", '{"a": 1}')
        self.shared_tgt("x.json", '{"a": 2}')
        _, data, _ = self.report()
        f = self.findings(data, "R10", "copy")
        self.assertEqual(len(f), 1)
        self.assertIn("hash が違う", f[0]["message"])
        self.shared_tgt("x.json", '{"a": 1}')
        _, data, _ = self.report()
        self.assertEqual(self.findings(data, "R10", "copy"), [])
        same = self.findings(data, "R10", "copy_same")
        self.assertEqual(len(same), 1)
        self.assertIn("hash が同じ", same[0]["message"])

    def test_r10_shared_nested_relpath(self):
        self.shared_src("scripts/y.py", "print(1)\n")
        self.shared_tgt("scripts/y.py", "print(2)\n")
        _, data, _ = self.report()
        self.assertEqual(len(self.findings(data, "R10", "copy")), 1)

    def test_r10_skill_copy_hash_diff(self):
        self.shared_src("keep.json", "{}")
        skill(self.src / ".claude" / "skills", "gamma", desc="x")
        skill(self.pskills, "gamma", desc="y")
        _, data, _ = self.report()
        f = self.findings(data, "R10", "skill_copy")
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0]["severity"], "warn")
        self.assertIn("hash が違う", f[0]["message"])

    def test_r10_same_hash_is_info(self):
        self.shared_src("x.json", "{}")
        self.shared_tgt("x.json", "{}")
        skill(self.src / ".claude" / "skills", "gamma", desc="x")
        skill(self.pskills, "gamma", desc="x")
        _, data, _ = self.report()
        r10 = self.findings(data, "R10")
        self.assertTrue(r10)
        self.assertEqual({f["condition"] for f in r10}, {"copy_same"})
        self.assertEqual({f["severity"] for f in r10}, {"info"})

    def test_r10_linked_and_worktrees_not_reported(self):
        self.shared_src("x.json", '{"a": 1}')
        write(self.tgt / ".claude" / "worktrees" / "w" / ".claude" / "skills" / "_shared" / "x.json", '{"a": 9}')
        elsewhere = self.base / "elsewhere"
        write(elsewhere / "x.json", '{"a": 2}')
        linked_ok = make_link(self.tgt / ".claude" / "skills" / "_shared", elsewhere)
        _, data, _ = self.report()
        self.assertEqual(self.findings(data, "R10", "copy"), [])
        if not linked_ok:
            self.skipTest("link を作れない環境（worktrees の除外だけ確かめた）")

    def test_r10_link_first_does_not_hide_real_path(self):
        self.shared_src("x.json", '{"a": 1}')
        self.shared_tgt("x.json", '{"a": 2}')
        if not make_link(self.tgt / ".claude" / "aaa", self.tgt / ".claude" / "skills" / "_shared"):
            self.skipTest("link を作れない環境")
        _, data, _ = self.report()
        f = self.findings(data, "R10", "copy")
        self.assertEqual([i["name"] for x in f for i in x["items"]], [".claude/skills/_shared/x.json"])

    def test_r10_unreadable_candidate_is_r12_not_copy(self):
        self.shared_src("x.json", '{"a": 1}')
        self.shared_tgt("x.json", '{"a": 1}')
        real = M().hash_file

        def flaky(path):
            if str(path).replace("\\", "/").endswith("tgt/.claude/skills/_shared/x.json"):
                raise PermissionError("denied")
            return real(path)
        with mock.patch.object(M(), "hash_file", side_effect=flaky):
            _, data, _ = self.report()
        self.assertEqual(self.findings(data, "R10", "copy"), [])
        self.assertEqual(self.names(data, "R12", "unreadable"), [".claude/skills/_shared/x.json"])

    def test_r10_same_repo_skipped(self):
        write(self.tgt / ".claude" / "skills" / "_shared" / "anthropic-best-practices.json", "{}")
        skill(self.pskills, "gamma")
        _, data, _ = self.report(source_root=self.tgt)
        self.assertEqual(self.findings(data, "R10"), [])


# ---------------------------------------------------------------- 規則 JSON の検証と CLI
class TestCli(Base):
    def code_of(self, argv):
        return self.run_main(argv)[0]

    def test_cli_exit2_missing_target(self):
        self.assertEqual(self.code_of(["--target", str(self.base / "nope"), "--rules", str(self.rules_file())]), 2)

    def test_cli_exit2_bad_rules(self):
        args = ["--target", str(self.tgt), "--rules"]
        self.assertEqual(self.code_of(args + [str(self.base / "none.json")]), 2)
        broken = write(self.base / "broken.json", "{not json")
        self.assertEqual(self.code_of(args + [str(broken)]), 2)
        for key in ("roster_checks", "roster_scopes"):
            r = make_rules()
            del r[key]
            self.assertEqual(self.code_of(args + [str(self.rules_file(r))]), 2, key)

    def test_cli_exit2_missing_condition_key(self):
        del check_of(self.rules, "R01")["severity"]["unclosed"]
        self.assertEqual(self.code_of(["--target", str(self.tgt), "--rules", str(self.rules_file())]), 2)

    def test_cli_exit2_bad_severity_value(self):
        check_of(self.rules, "R02")["severity"]["over_limit"] = "fatal"
        self.assertEqual(self.code_of(["--target", str(self.tgt), "--rules", str(self.rules_file())]), 2)

    def test_cli_exit2_params_not_array(self):
        check_of(self.rules, "R04")["params"]["patterns"] = "第[0-9]+条"
        self.assertEqual(self.code_of(["--target", str(self.tgt), "--rules", str(self.rules_file())]), 2)

    def test_cli_exit2_params_element_not_string(self):
        check_of(self.rules, "R04")["params"]["patterns"] = [123]
        self.assertEqual(self.code_of(["--target", str(self.tgt), "--rules", str(self.rules_file())]), 2)

    def test_cli_exit2_rules_wrong_types(self):
        r = make_rules()
        r["roster_scopes"]["external"] = [{"x": 1}]
        code, _, err = self.run_main(["--target", str(self.tgt), "--rules", str(self.rules_file(r))])
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)
        r = make_rules()
        r["roster_checks"][0]["id"] = ["R01"]
        code, _, err = self.run_main(["--target", str(self.tgt), "--rules", str(self.rules_file(r))])
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)

    def test_cli_out_refuses_rules_and_home(self):
        rp = self.rules_file()
        self.assertEqual(self.code_of(["--target", str(self.tgt), "--rules", str(rp), "--out", str(rp)]), 2)
        self.assertEqual(self.code_of(["--target", str(self.tgt), "--rules", str(rp), "--home", str(self.home),
                                       "--out", str(self.home / "r.json")]), 2)
        self.assertFalse((self.home / "r.json").exists())

    def test_cli_out_refuses_existing_path(self):
        outp = self.outdir / "keep.txt"
        outp.write_text("old", encoding="utf-8")
        sub = self.outdir / "sub"
        sub.mkdir()
        for path in (outp, sub):
            code, _, err = self.run_main(["--target", str(self.tgt), "--rules", str(self.rules_file()), "--out", str(path)])
            self.assertEqual(code, 2)
            self.assertIn("--out", err)
        self.assertEqual(outp.read_text(encoding="utf-8"), "old")
        self.assertEqual(sorted(p.name for p in self.outdir.iterdir()), ["keep.txt", "sub"])

    def test_cli_out_refuses_dangling_link(self):
        link = self.outdir / "link.json"
        try:
            link.symlink_to(self.outdir / "missing.json")
        except OSError:
            self.skipTest("symlink を作れない環境")
        self.assertEqual(self.code_of(["--target", str(self.tgt), "--rules", str(self.rules_file()), "--out", str(link)]), 2)
        self.assertTrue(link.is_symlink())

    def test_cli_out_refuses_default_rules(self):
        root = self.base / "copyroot2"
        scripts = root / ".claude" / "skills" / "skills-audit" / "scripts"
        scripts.mkdir(parents=True)
        shutil.copy2(SCRIPT, scripts / SCRIPT.name)
        rules = write(root / ".claude" / "skills" / "_shared" / "tool-and-description-rules.json",
                      json.dumps(make_rules(), ensure_ascii=False))
        before = rules.read_bytes()
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, "-I", str(scripts / SCRIPT.name), "--target", str(self.tgt),
                            "--out", str(rules)], capture_output=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(rules.read_bytes(), before)

    def test_cli_exit2_deeply_nested_rules(self):
        p = write(self.base / "deep.json", "[" * 100000 + "]" * 100000)
        code, _, err = self.run_main(["--target", str(self.tgt), "--rules", str(p)])
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)

    def test_cli_help_on_cp1252_stdout(self):
        env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
        r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--help"], capture_output=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertNotIn(b"Traceback", r.stderr)
        self.assertIn(b"--target", r.stdout)

    def test_cli_exit3_startup_exception(self):
        with mock.patch.object(M(), "load_rules", side_effect=RuntimeError("boom")):
            code, _, err = self.run_main(["--target", str(self.tgt), "--rules", str(self.rules_file())])
        self.assertEqual(code, 3)
        self.assertTrue(err.strip().startswith("internal error: "))
        self.assertNotIn("Traceback", err)

    def test_cli_script_copied_shallow_reports_source_missing(self):
        shallow = self.base / "shallow"
        shallow.mkdir()
        shutil.copy2(SCRIPT, shallow / SCRIPT.name)
        outp = self.outdir / "shallow.json"
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, "-I", str(shallow / SCRIPT.name), "--target", str(self.tgt),
                            "--rules", str(self.rules_file()), "--out", str(outp)],
                           capture_output=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(outp.read_text(encoding="utf-8"))
        self.assertEqual([f["condition"] for f in data["findings"] if f["id"] == "R10"], ["source_missing"])

    def test_cli_out_with_undecodable_skill_name(self):
        try:
            skill(self.pskills, "s\ud800")
        except (OSError, UnicodeError, ValueError):
            self.skipTest("lone surrogate の名前を作れない環境")
        code, data, err = self.report()
        self.assertIn(code, (0, 1), err)
        self.assertIsNotNone(data)

    def test_cli_relative_rules_label(self):
        _, data, _ = self.report()
        self.assertEqual(data["rules"], "rules-file")

    def test_cli_exit2_bad_regex(self):
        check_of(self.rules, "R04")["params"]["patterns"] = ["("]
        code, _, err = self.run_main(["--target", str(self.tgt), "--rules", str(self.rules_file())])
        self.assertEqual(code, 2)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_cli_exit2_budget_not_integer(self):
        for v in ("abc", "0"):
            self.assertEqual(self.code_of(["--target", str(self.tgt), "--rules", str(self.rules_file()),
                                           "--budget-chars", v]), 2, v)

    def test_cli_exit2_bad_paths(self):
        f = write(self.base / "afile.txt", "x")
        r = str(self.rules_file())
        self.assertEqual(self.code_of(["--target", str(f), "--rules", r]), 2)
        self.assertEqual(self.code_of(["--target", str(self.tgt), "--rules", r, "--home", str(self.base / "nohome")]), 2)
        self.assertEqual(self.code_of(["--target", str(self.tgt), "--rules", r,
                                       "--out", str(self.base / "noparent" / "r.json")]), 2)

    def test_cli_out_inside_target_refused(self):
        inside = self.tgt / "r.json"
        self.assertEqual(self.code_of(["--target", str(self.tgt), "--rules", str(self.rules_file()),
                                       "--out", str(inside)]), 2)
        self.assertFalse(inside.exists())
        if os.name == "nt":
            variant = Path(str(self.tgt).swapcase()) / "r2.json"
            self.assertEqual(self.code_of(["--target", str(self.tgt), "--rules", str(self.rules_file()),
                                           "--out", str(variant)]), 2)
            self.assertFalse((self.tgt / "r2.json").exists())
        outside = self.outdir / "ok.json"
        self.assertEqual(self.code_of(["--target", str(self.tgt), "--rules", str(self.rules_file()),
                                       "--out", str(outside)]), 0)
        self.assertTrue(outside.exists())

    def test_cli_default_rules_path(self):
        root = self.base / "copyroot"
        scripts = root / ".claude" / "skills" / "skills-audit" / "scripts"
        scripts.mkdir(parents=True)
        shutil.copy2(SCRIPT, scripts / SCRIPT.name)
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        cmd = [sys.executable, "-I", str(scripts / SCRIPT.name), "--target", str(self.tgt)]
        r = subprocess.run(cmd, capture_output=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 2, r.stderr)
        write(root / ".claude" / "skills" / "_shared" / "tool-and-description-rules.json",
              json.dumps(make_rules(), ensure_ascii=False))
        r = subprocess.run(cmd, capture_output=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_cli_text_format_lists_ids(self):
        skill(self.pskills, "s", desc='"a <b>"')
        code, out, _ = self.run_main(["--target", str(self.tgt), "--rules", str(self.rules_file()),
                                      "--format", "text"])
        self.assertEqual(code, 0)
        self.assertIn("R01", out)
        self.assertIn("warn=1", out)
        self.assertIn("error=0", out)

    def test_cli_stdout_non_utf8_console(self):
        skill(self.pskills, "s", desc='"see 第3条"')
        env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
        r = subprocess.run([sys.executable, str(SCRIPT), "--target", str(self.tgt), "--rules",
                            str(self.rules_file()), "--format", "text"], capture_output=True, env=env, timeout=60)
        self.assertIn(r.returncode, (0, 1), r.stderr)
        self.assertNotIn(b"UnicodeEncodeError", r.stderr)

    def test_cli_report_fields(self):
        skill(self.pskills, "s", desc="用途: x")
        _, data, _ = self.report()
        self.assertEqual(data["schema"], "skill-roster-check/v1")
        for k in ("chars", "utf16", "limits_judged_by", "listed_chars"):
            self.assertIn(k, data["counting"])
        self.assertIn("scope_note", data["totals"])
        e = self.entry(data, "s")
        self.assertEqual(e["description"], "用途: x")
        self.assertIn("description", e["yaml_suspect"])
        self.assertIn("key", e)

    def test_cli_relative_paths_by_default(self):
        skill(self.pskills, "s")
        _, data, _ = self.report()
        text = json.dumps(data, ensure_ascii=False)
        self.assertNotIn(str(self.tgt), text)
        self.assertNotIn(str(self.tgt).replace("\\", "\\\\"), text)
        self.assertEqual(data["paths"], "relative")
        self.assertEqual(set(self.entry(data, "s")["path"].keys()), {"root", "relpath"})
        _, data, _ = self.report(extra=["--absolute-paths"])
        self.assertEqual(data["paths"], "absolute")
        self.assertIn(os.path.normcase(str(self.tgt)), os.path.normcase(json.dumps(data, ensure_ascii=False)
                                                                        .replace("\\\\", "\\")))

    def test_cli_exit3_unexpected_exception(self):
        with mock.patch.object(M(), "scan", side_effect=RuntimeError("boom")):
            code, _, err = self.run_main(["--target", str(self.tgt), "--rules", str(self.rules_file())])
        self.assertEqual(code, 3)
        lines = err.strip().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("internal error: "))
        self.assertNotIn("Traceback", err)

    def test_cli_out_atomic_no_partial_file(self):
        outp = self.outdir / "r.json"
        with mock.patch.object(M().os, "replace", side_effect=OSError("disk")):
            code, _, _ = self.run_main(["--target", str(self.tgt), "--rules", str(self.rules_file()),
                                        "--out", str(outp)])
        self.assertEqual(code, 3)
        self.assertEqual(sorted(p.name for p in self.outdir.iterdir()), [])

    def test_script_has_no_network_or_subprocess_imports(self):
        src = SCRIPT.read_text(encoding="utf-8")
        for bad in ("import subprocess", "urllib", "import socket", "http.client"):
            self.assertNotIn(bad, src)

    def test_long_description_regex_input_capped(self):
        skill(self.pskills, "far", desc="a" * 4096 + "第3条" + "a" * 95000)
        skill(self.pskills, "near", desc="a" * 4090 + "第3条")
        _, data, _ = self.report()
        self.assertEqual(self.names(data, "R04"), ["near"])


# ---------------------------------------------------------------- 規則 JSON（実物）
class TestRealRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = json.loads(REAL_RULES.read_text(encoding="utf-8"))

    def test_rules_json_roster_checks_complete(self):
        rc = self.rules["roster_checks"]
        ids = [c["id"] for c in rc]
        self.assertEqual(sorted(ids), sorted(CONDITIONS))
        rule_ids = {r["id"] for r in self.rules["rules"]}
        for c in rc:
            self.assertIn(c["rule"], rule_ids, c["id"])
            self.assertEqual(set(c["severity"]), set(CONDITIONS[c["id"]]), c["id"])
            self.assertTrue(set(c["severity"].values()) <= {"error", "warn", "info"}, c["id"])
            self.assertIsInstance(c["params"], dict)
        for rid, keys in (("R04", ("patterns", "exclude_prefixes")), ("R10", ("catalog_basenames",))):
            params = next(c for c in rc if c["id"] == rid)["params"]
            for k in keys:
                self.assertIsInstance(params[k], list)
                self.assertTrue(all(isinstance(x, str) for x in params[k]))

    def test_rules_json_failure_modes_complete(self):
        fms = self.rules["failure_modes"]
        self.assertEqual([f["id"] for f in fms], [f"FM-{i}" for i in range(1, 7)])
        rule_ids = {r["id"] for r in self.rules["rules"]}
        check_ids = {c["id"] for c in self.rules["roster_checks"]}
        for f in fms:
            self.assertTrue(set(f["rules"]) <= rule_ids, f["id"])
            self.assertTrue(set(f["checks"]) <= check_ids, f["id"])
            self.assertTrue(f["checks"] or f.get("review"), f["id"])
        self.assertIn("external", self.rules["roster_scopes"])

    def test_rules_json_new_rules_fields(self):
        ids = [r["id"] for r in self.rules["rules"]]
        self.assertEqual(ids[:12], [f"TD-{i:02d}" for i in range(1, 13)])
        need = {"id", "target", "aspect", "rule", "threshold", "normativity", "principles", "check",
                "applies_to", "basis"}
        for tid in ("TD-13", "TD-14", "TD-15", "TD-16"):
            r = next(x for x in self.rules["rules"] if x["id"] == tid)
            self.assertTrue(need <= set(r), (tid, need - set(r)))
            self.assertIsInstance(r["applies_to"], list)

    def test_provenance_lists_rules_json(self):
        prov = json.loads(PROVENANCE.read_text(encoding="utf-8"))
        elems = {e["id"]: e for e in prov["elements"]}
        e = elems["shared-tool-and-description-rules"]
        self.assertIn(".claude/skills/_shared/tool-and-description-rules.json", json.dumps(e, ensure_ascii=False))
        self.assertIn("shared-tool-and-description-rules", elems["skill-skills-audit"]["depends_on"])

    def test_rules_json_has_no_private_terms(self):
        f = os.environ.get("ROSTER_PRIVATE_TERMS_FILE")
        if not f or not os.path.exists(f):
            self.skipTest("ROSTER_PRIVATE_TERMS_FILE が無い（固有名の語の一覧は repo の外に置く）")
        text = REAL_RULES.read_text(encoding="utf-8")
        for w in Path(f).read_text(encoding="utf-8").splitlines():
            if w.strip():
                self.assertNotIn(w.strip(), text)


if __name__ == "__main__":
    unittest.main()
