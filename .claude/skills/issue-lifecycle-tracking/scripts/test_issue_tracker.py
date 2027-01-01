"""issue_tracker.py の試験（unittest、標準ライブラリだけ）。

実行: python .claude/skills/issue-lifecycle-tracking/scripts/test_issue_tracker.py
各試験は一時ディレクトリに .claude/issue-tracker.json と issues/ を作り、script を subprocess で呼ぶ。
対応: 計画 2026-11-11-issue-handoff-knowhow-redesign.md r3 の I1〜I13（r2・r3 の追加分を含む）。
"""
import contextlib
import datetime
import importlib.util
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

SCRIPT = Path(__file__).resolve().parent / "issue_tracker.py"
GIT = shutil.which("git")
NOW_S = "2026-11-11T12:00:00-08:00"


def md_source(**over):
    s = {"type": "md_dirs", "root": "issues",
         "active": ["open", "processing", "pending"], "closed": ["closed"],
         "merged_dir": "withdrawn", "merged_state": "withdrawn",
         "status_line": {"regex": "^status:\\s*\\S+", "template": "status: {state}"},
         "exclude": ["README.md", "_TEMPLATE*.md", "_evidence/**", "_generated/**"],
         "index_files": ["issues/README.md"]}
    s.update(over)
    return s


def json_source(**over):
    s = {"type": "json_findings", "path": "data/findings.json", "array": "findings",
         "id": "id", "title": "finding", "status": "status",
         "closed_values": ["done", "false-positive"]}
    s.update(over)
    return s


def issue_text(title, body="", status="open", extra_front=""):
    return f"---\nid: x\ntitle: {title}\nstatus: {status}\n{extra_front}---\n\n# {title}\n\n{body}\n"


def git(cwd, *args, check=True):
    p = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "core.autocrlf=false", *args],
                       cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if check and p.returncode != 0:
        raise AssertionError(f"git {args}: {p.stderr}")
    return p.stdout


def _force_remove(func, path, _exc):
    """Windows で git の object（読み取り専用）を消すために、属性を外してから消し直す。"""
    os.chmod(path, 0o666)
    func(path)


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.env = dict(os.environ, PYTHONUTF8="1", GIT_CEILING_DIRECTORIES=str(self.root.parent))
        self.write_config([md_source(), json_source()])

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def write_config(self, sources, base=None, **extra):
        base = base or self.root
        cfg = base / ".claude" / "issue-tracker.json"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(json.dumps(dict(sources=sources, related_field="関連:", **extra), ensure_ascii=False),
                       encoding="utf-8")
        self.cfg = cfg
        return cfg

    def put(self, rel, text, raw=None):
        f = self.root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        if raw is not None:
            f.write_bytes(raw)
        else:
            f.write_bytes(text.encode("utf-8"))
        return f

    def findings(self, items):
        return self.put("data/findings.json", json.dumps({"findings": items}, ensure_ascii=False, indent=2) + "\n")

    def run_cli(self, *args, cwd=None, config=True):
        cmd = [sys.executable, "-S", str(SCRIPT), *args]
        if config:
            cmd += ["--config", str(self.cfg)]
        p = subprocess.run(cmd, cwd=cwd or self.root, capture_output=True, text=True,
                           encoding="utf-8", env=self.env)
        return p.returncode, p.stdout, p.stderr

    def result_lines(self, out):
        return [l for l in out.splitlines() if l.strip() and l[0].isdigit()]

    def snapshot(self):
        return {str(p.relative_to(self.root)): p.read_bytes()
                for p in self.root.rglob("*") if p.is_file() and ".git" not in p.parts}


class TestRelated(Base):
    def test_I1_similar_title_ranks_first_unrelated_is_low_and_exit_is_zero(self):
        self.put("issues/open/0002-font.md", issue_text("Slide font color is wrong"))
        rc, out, err = self.run_cli("related", "--text", "login 500 error")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.result_lines(out), [], "無関係なものだけなら候補に出さない")
        self.assertIn("候補なし", out)
        self.put("issues/open/0001-login.md", issue_text("Login page returns 500 error"))
        rc, out, err = self.run_cli("related", "--text", "login 500 error")
        self.assertEqual(rc, 0, err)
        lines = self.result_lines(out)
        self.assertEqual(len(lines), 1, out)
        self.assertEqual(lines[0].split()[1:3], ["open", "issues/open/0001-login.md"])
        self.assertEqual(float(lines[0].split()[0]), 1.0)  # 題名 3/3 × 0.7 + 本文 3/3 × 0.3

    def test_I1b_empty_input_no_issues_and_default_limit(self):
        for text in ("", "あ"):
            rc, out, err = self.run_cli("related", "--text", text)
            self.assertEqual(rc, 0, err)
            self.assertIn("候補なし", out)
        rc, out, err = self.run_cli("related", "--text", "handoff release")
        self.assertEqual((rc, self.result_lines(out)), (0, []))
        for i in range(10):
            self.put(f"issues/open/{i:04d}.md", issue_text(f"handoff release {i}"))
        rc, out, err = self.run_cli("related", "--text", "handoff release")
        self.assertEqual(len(self.result_lines(out)), 8)

    def test_I2_japanese_bigrams_and_closed_only_with_flag(self):
        self.put("issues/open/0001.md", issue_text("ログイン画面で500エラーが出る"))
        self.put("issues/closed/0009.md", issue_text("ログイン画面のエラー（旧）", status="closed"))
        rc, out, err = self.run_cli("related", "--text", "ログイン画面のエラー")
        self.assertEqual(rc, 0, err)
        self.assertIn("issues/open/0001.md", out)
        self.assertNotIn("0009.md", out)
        rc, out, err = self.run_cli("related", "--text", "ログイン画面のエラー", "--include-closed")
        self.assertIn("issues/closed/0009.md", out)

    def test_I3_excluded_files_are_not_listed_and_non_utf8_is_skipped_with_warning(self):
        self.put("issues/open/0001.md", issue_text("handoff release command"))
        self.put("issues/open/README.md", issue_text("handoff release command"))
        self.put("issues/open/_TEMPLATE_issue.md", issue_text("handoff release command"))
        self.put("issues/open/_evidence/e.md", issue_text("handoff release command"))
        self.put("issues/README.md", issue_text("handoff release command"))
        self.put("issues/open/bad.md", None, raw=b"# handoff release \xff\xfe\x00\x81\n")
        rc, out, err = self.run_cli("related", "--text", "handoff release")
        self.assertEqual(rc, 0, err)
        self.assertIn("issues/open/0001.md", out)
        for name in ("README.md", "_TEMPLATE_issue.md", "_evidence", "bad.md"):
            self.assertNotIn(name, out)
        self.assertIn("bad.md", err)
        self.assertIn("警告", err)

    def test_I3b_multibyte_char_cut_at_8kb_boundary_is_still_read(self):
        for shift in range(3):  # 8KB の境目が 3 バイト文字の 1・2・3 バイト目に来るようにずらす
            head = "# 境目の試験\n" + "x" * shift
            self.put(f"issues/open/b{shift}.md", head + "あ" * 4000)
        rc, out, err = self.run_cli("related", "--text", "境目の試験")
        self.assertEqual(rc, 0, err)
        self.assertNotIn("UTF-8 で読めない", err)
        self.assertEqual(sorted(l.split()[2] for l in self.result_lines(out)),
                         [f"issues/open/b{i}.md" for i in range(3)])

    def test_I4_title_match_beats_long_body_match(self):
        self.put("issues/open/0001.md", issue_text("handoff release command", body="short"))
        long_body = ("handoff release " * 400) + ("lorem ipsum " * 500)
        self.put("issues/open/0002.md", issue_text("misc cleanup", body=long_body))
        rc, out, err = self.run_cli("related", "--text", "handoff release")
        self.assertEqual(rc, 0, err)
        lines = self.result_lines(out)
        self.assertIn("0001.md", lines[0])
        self.assertIn("0002.md", lines[1])
        self.assertGreater(float(lines[0].split()[0]), float(lines[1].split()[0]))

    def test_I5_deadline_gives_partial_result_and_warning_and_1500_issues_finish(self):
        self.put("issues/open/0000.md", issue_text("handoff zero"))  # 入力 3 語のうち 1 語だけが重なる
        for i in range(1, 1500):
            self.put(f"issues/open/{i:04d}.md", issue_text(f"topic number {i}", body="filler text " * 300))
        self.put("issues/open/9999.md", issue_text("handoff release target"))
        rc, out, err = self.run_cli("related", "--text", "handoff release target", "--deadline", "0")
        self.assertEqual(rc, 0, err)
        self.assertIn("時間上限", err)
        self.assertIn("途中まで", err)
        lines = self.result_lines(out)
        self.assertEqual([l.split()[2] for l in lines], ["issues/open/0000.md"], "途中までに読んだものだけを出す")
        rc, out, err = self.run_cli("related", "--text", "handoff release target", "--deadline", "600")
        self.assertEqual(rc, 0, err)
        self.assertNotIn("時間上限", err)
        self.assertEqual(self.result_lines(out)[0].split()[2], "issues/open/9999.md")

    def test_I6_json_findings_use_finding_as_title_and_hide_closed_values(self):
        self.findings([
            {"id": "CR-01", "finding": "handoff release の対象を絞る", "status": "backlog"},
            {"id": "CR-02", "finding": "handoff release の古い案", "status": "done"},
            {"id": "CR-03", "finding": "handoff release の誤検知", "status": "false-positive"},
        ])
        rc, out, err = self.run_cli("related", "--text", "handoff release")
        self.assertEqual(rc, 0, err)
        self.assertIn("CR-01", out)
        self.assertNotIn("CR-02", out)
        self.assertNotIn("CR-03", out)
        rc, out, err = self.run_cli("related", "--text", "handoff release", "--include-closed")
        self.assertIn("CR-02", out)
        self.assertIn("CR-03", out)


class TestRequest(Base):
    def test_I7_md_request_creates_section_dedupes_and_keeps_bom_crlf(self):
        f = self.put("issues/open/0001.md", issue_text("A", body="本文"))
        rc, out, err = self.run_cli("request", "issues/open/0001.md", "--text", "要望A", "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        t = f.read_text(encoding="utf-8")
        self.assertIn("## 利用者の要望", t)
        self.assertIn(f"- {NOW_S} 要望A", t)
        before = f.read_bytes()
        rc, out, err = self.run_cli("request", "issues/open/0001.md", "--text", "要望A", "--now", "2026-11-12T00:00:00-08:00")
        self.assertEqual(rc, 0, err)
        self.assertIn("already", out)
        self.assertEqual(f.read_bytes(), before)
        rc, out, err = self.run_cli("request", "issues/open/0001.md", "--text", "要望B", "--now", NOW_S)
        t = f.read_text(encoding="utf-8")
        self.assertEqual(t.count("## 利用者の要望"), 1)
        self.assertLess(t.index("要望A"), t.index("要望B"))
        g = self.put("issues/open/0002.md", None,
                     raw=b"\xef\xbb\xbf" + issue_text("B", body="x").replace("\n", "\r\n").encode("utf-8"))
        rc, out, err = self.run_cli("request", "issues/open/0002.md", "--text", "要望C", "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        raw = g.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        self.assertIn("要望C".encode("utf-8"), raw)

    def test_I8_json_request_appends_to_requests(self):
        f = self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"}])
        rc, out, err = self.run_cli("request", "CR-01", "--text", "要望D", "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        item = json.loads(f.read_text(encoding="utf-8"))["findings"][0]
        self.assertEqual(item["requests"], [{"at": NOW_S, "text": "要望D"}])
        rc, out, err = self.run_cli("request", "CR-01", "--text", "要望D", "--now", NOW_S)
        self.assertIn("already", out)
        item = json.loads(f.read_text(encoding="utf-8"))["findings"][0]
        self.assertEqual(len(item["requests"]), 1)
        rc, out, err = self.run_cli("request", "CR-99", "--text", "x", "--now", NOW_S)
        self.assertEqual(rc, 2)
        rc, out, err = self.run_cli("request", "issues/open/nope.md", "--text", "x", "--now", NOW_S)
        self.assertEqual(rc, 2)

    def test_RC1_request_refuses_closed_finding_without_writing(self):
        self.findings([{"id": "CR-01", "finding": "x", "status": "done", "requests": [{"at": "x", "text": "前の要望"}]},
                       {"id": "CR-02", "finding": "y", "status": "false-positive"}])
        before = self.snapshot()
        # 同じ原文がもうある時も、終えた課題なら断る（merge が終えた統合先を断るのと同じ）
        for ident, text in (("CR-01", "要望"), ("data/findings.json#CR-01", "要望"), ("CR-02", "要望"), ("CR-01", "前の要望")):
            with self.subTest((ident, text)):
                rc, out, err = self.run_cli("request", ident, "--text", text, "--now", NOW_S)
                self.assertEqual((rc, out), (2, ""), err)
                self.assertIn("終えた課題", err)
                self.assertIn("新規に起票", err)
                self.assertIn("data/findings.json#" + ident[-5:], err)  # 関連に書く形をそのまま示す
                self.assertEqual(self.snapshot(), before)

    def test_RC2_request_refuses_closed_and_merged_md_without_writing(self):
        # 場所で決める（status の欄が open のままでも、closed・merged_dir にあれば終えている）
        rels = ("issues/closed/0001.md", "issues/withdrawn/0002.md", f"issues/closed/{'長い名前' * 15}{'a' * 60}.md")
        for rel in rels:
            self.put(rel, issue_text("A"))
        rels += ("issues/closed/0003.md",)  # 同じ原文がもうある時も断る
        self.put(rels[-1], issue_text("A", body=f"## 利用者の要望\n\n- {NOW_S} 要望"))
        before = self.snapshot()
        for rel in rels:
            with self.subTest(rel):
                rc, out, err = self.run_cli("request", rel, "--text", "要望", "--now", NOW_S)
                self.assertEqual((rc, out), (2, ""), err)
                self.assertIn("新規に起票", err)
                self.assertIn(rel, err)
                self.assertEqual(self.snapshot(), before)

    def test_RQB1_request_on_bom_crlf_ledger_keeps_bom_and_crlf(self):
        text = json.dumps({"findings": [{"id": "CR-01", "finding": "x", "status": "backlog"}]},
                          ensure_ascii=False, indent=2).replace("\n", "\r\n") + "\r\n"
        f = self.put("data/findings.json", None, raw=b"\xef\xbb\xbf" + text.encode("utf-8"))
        rc, out, err = self.run_cli("request", "CR-01", "--text", "要望E", "--now", NOW_S)
        self.assertEqual(rc, 0, out + err)
        raw = f.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        self.assertIn("要望E".encode("utf-8"), raw)

    def test_RQB3_request_on_undecodable_ledger_exits_2_with_reason(self):
        self.put("data/findings.json", None, raw=b'{"findings": [{"id": "CR-01", "finding": "\xff"}]}')
        rc, out, err = self.run_cli("request", "CR-01", "--text", "x", "--now", NOW_S)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("data/findings.json", err)
        self.assertNotIn("想定外のエラー", err)

    def test_RQB2_request_on_broken_ledger_exits_2_with_reason(self):
        """回帰（今も exit 2）。理由が「見つからない」でなく JSON が読めないことだと出す。"""
        self.put("data/findings.json", '{"findings": [{"id": "CR-01"},]}\n')
        rc, out, err = self.run_cli("request", "CR-01", "--text", "x", "--now", NOW_S)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("JSON", err)
        self.assertIn("data/findings.json", err)
        self.assertNotIn("見つからない", err)
        self.assertNotIn("Traceback", err)


class TestMainCatchAll(Base):
    def test_unexpected_exception_exits_2_not_1(self):
        import contextlib
        import importlib.util
        import io
        spec = importlib.util.spec_from_file_location("issue_tracker_under_test", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        def boom(a):
            raise RuntimeError("想定外")

        mod.cmd_triage = boom
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            rc = mod.main(["triage", "--config", str(self.cfg)])
        self.assertEqual(rc, 2)
        self.assertIn("RuntimeError", buf.getvalue())


SRC_BODY = "\n".join(f"本文の行 {i} は統合元の内容" for i in range(40))


class TestMerge(Base):
    def mk_pair(self):
        dst = self.put("issues/open/0001-main.md", issue_text("本命の issue", body="本命の本文"))
        src = self.put("issues/open/0002-dup.md",
                       issue_text("重複した issue", body=SRC_BODY + f"\n\n## 利用者の要望\n\n- {NOW_S} 要望E\n"))
        return src, dst

    def test_I9_merge_appends_section_marks_src_rewrites_status_and_moves(self):
        src, dst = self.mk_pair()
        self.put(".tmp/handoffs/ho-src.md", "---\nissue: issues/open/0002-dup.md\n---\n# h\n")
        self.put(".tmp/handoffs/ho-other.md", "---\nissue: issues/open/0001-main.md\n---\n# h\n")
        rc, out, err = self.run_cli("merge", "issues/open/0002-dup.md", "--into", "issues/open/0001-main.md")
        self.assertEqual(rc, 0, err)
        self.assertFalse(src.exists())
        moved = self.root / "issues" / "withdrawn" / "0002-dup.md"
        self.assertTrue(moved.exists())
        mt = moved.read_text(encoding="utf-8")
        self.assertIn("統合先: issues/open/0001-main.md", mt)
        self.assertRegex(mt, r"(?m)^status: withdrawn$")
        self.assertTrue(mt.startswith("---\n"))
        dt = dst.read_text(encoding="utf-8")
        self.assertIn("## 統合: 重複した issue", dt)
        self.assertIn("issues/withdrawn/0002-dup.md", dt)
        self.assertIn("要望E", dt)
        self.assertIn("issues/README.md", out)
        self.assertIn("ho-src.md", out, "src を指す handoff を一覧に出す")
        self.assertNotIn("ho-other.md", out)

    def test_I9b_merged_state_is_written_to_status_line(self):
        self.write_config([md_source(merged_dir="closed", merged_state="closed（統合）"), json_source()])
        self.mk_pair()
        rc, out, err = self.run_cli("merge", "issues/open/0002-dup.md", "--into", "issues/open/0001-main.md")
        self.assertEqual(rc, 0, err)
        mt = (self.root / "issues" / "closed" / "0002-dup.md").read_text(encoding="utf-8")
        self.assertRegex(mt, r"(?m)^status: closed（統合）$")

    @unittest.skipUnless(GIT, "git が無い")
    def test_I9c_git_tracked_merge_is_staged_as_rename(self):
        self.mk_pair()
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")
        rc, out, err = self.run_cli("merge", "issues/open/0002-dup.md", "--into", "issues/open/0001-main.md")
        self.assertEqual(rc, 0, err)
        st = git(self.root, "status", "--porcelain")
        self.assertRegex(st, r"(?m)^R. issues/open/0002-dup.md -> issues/withdrawn/0002-dup.md$")

    def test_I10_merge_rejections_change_nothing(self):
        self.mk_pair()
        self.put("issues/closed/0003-done.md", issue_text("終わった issue", status="closed"))
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"},
                       {"id": "CR-02", "finding": "y", "status": "backlog"}])
        cases = [
            ("issues/open/0002-dup.md", "issues/open/0002-dup.md"),
            ("issues/open/0002-dup.md", "issues/closed/0003-done.md"),
            ("CR-01", "CR-02"),
        ]
        before = self.snapshot()
        for s, d in cases:
            rc, out, err = self.run_cli("merge", s, "--into", d)
            self.assertEqual(rc, 2, (s, d, out, err))
            self.assertEqual(self.snapshot(), before, (s, d))
        self.put("issues/withdrawn/0002-dup.md", issue_text("先にあった", status="withdrawn"))
        before = self.snapshot()
        rc, out, err = self.run_cli("merge", "issues/open/0002-dup.md", "--into", "issues/open/0001-main.md")
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(self.snapshot(), before)
        src = md_source(); del src["merged_dir"]
        self.write_config([src, json_source()])
        before = self.snapshot()
        rc, out, err = self.run_cli("merge", "issues/open/0002-dup.md", "--into", "issues/open/0001-main.md")
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(self.snapshot(), before)

    def test_I9d_merge_lists_handoffs_from_config_handoffs_dir(self):
        self.mk_pair()
        (self.root / ".claude" / "handoff-lifecycle.json").write_text(
            json.dumps({"handoffs_dir": "work/.tmp/handoffs"}), encoding="utf-8")
        self.put("work/.tmp/handoffs/ho-cfg.md", "---\nissue: issues/open/0002-dup.md\n---\n# h\n")
        self.put(".tmp/handoffs/ho-default.md", "---\nissue: issues/open/0002-dup.md\n---\n# h\n")
        rc, out, err = self.run_cli("merge", "issues/open/0002-dup.md", "--into", "issues/open/0001-main.md")
        self.assertEqual(rc, 0, err)
        self.assertIn("ho-cfg.md", out)
        self.assertNotIn("ho-default.md", out)

    @unittest.skipUnless(os.name == "nt", "読み取り専用の file を置き換えられないのは Windows だけ")
    def test_I10b_merge_dst_write_failure_changes_nothing(self):
        src, dst = self.mk_pair()
        before = self.snapshot()
        os.chmod(dst, 0o444)
        try:
            rc, out, err = self.run_cli("merge", "issues/open/0002-dup.md", "--into", "issues/open/0001-main.md")
        finally:
            os.chmod(dst, 0o666)
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(self.snapshot(), before)

    @unittest.skipUnless(os.name == "nt", "読み取り専用の file を消せないのは Windows だけ")
    def test_I10c_merge_src_unlink_failure_reports_leftover(self):
        src, dst = self.mk_pair()
        os.chmod(src, 0o444)
        try:
            rc, out, err = self.run_cli("merge", "issues/open/0002-dup.md", "--into", "issues/open/0001-main.md")
        finally:
            os.chmod(src, 0o666)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("統合元が残った", err)
        self.assertIn("## 統合: 重複した issue", dst.read_text(encoding="utf-8"))
        self.assertTrue((self.root / "issues" / "withdrawn" / "0002-dup.md").exists())

    def test_I11_merge_outside_git_is_plain_move(self):
        self.mk_pair()
        rc, out, err = self.run_cli("merge", "issues/open/0002-dup.md", "--into", "issues/open/0001-main.md")
        self.assertEqual(rc, 0, err)
        self.assertNotIn("staged:", out)
        self.assertTrue((self.root / "issues" / "withdrawn" / "0002-dup.md").exists())


@unittest.skipUnless(GIT, "git が無い")
class TestCheckNew(Base):
    def setUp(self):
        super().setUp()
        self.put("issues/open/0001.md", issue_text("古い issue（関連欄なし）"))
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"}])
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")

    def stage(self, *paths):
        git(self.root, "add", "-A", "--", *paths)

    def test_I12_new_md_needs_related_line(self):
        self.put("issues/open/0002.md", issue_text("新しい issue", body=ACC))
        self.stage("issues")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 1, out + err)
        self.assertIn("issues/open/0002.md", out)
        self.assertTrue([l for l in report_lines(out) if "関連" in l], out)
        self.assertFalse([l for l in report_lines(out) if "合格の条件" in l], out)
        self.put("issues/open/0002.md", issue_text("新しい issue", body="関連:" + ACC))
        self.stage("issues")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 1, "空の関連欄は欠けている扱い")
        self.assertTrue([l for l in report_lines(out) if "関連" in l], out)
        self.assertFalse([l for l in report_lines(out) if "合格の条件" in l], out)
        self.put("issues/open/0002.md", issue_text("新しい issue", body="関連: 適当" + ACC))
        self.stage("issues")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 1, "パスでも『なし（related 確認済み）』でもない値は欠けている扱い")
        self.assertTrue([l for l in report_lines(out) if "関連" in l], out)
        self.assertFalse([l for l in report_lines(out) if "合格の条件" in l], out)
        self.put("issues/open/0002.md", issue_text("新しい issue", body="関連: なし（related 確認済み）" + ACC))
        self.stage("issues")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 0, out + err)
        self.put("issues/open/0002.md", issue_text("新しい issue", body="関連: issues/open/0001.md（別の症状なので分けた）" + ACC))
        self.stage("issues")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 0, out + err)

    def test_I12b_existing_and_moved_files_are_not_new(self):
        self.put("issues/open/0001.md", issue_text("古い issue（関連欄なし）", body="追記"))
        self.stage("issues")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 0, out + err)
        (self.root / "issues" / "processing").mkdir(parents=True, exist_ok=True)
        git(self.root, "mv", "issues/open/0001.md", "issues/processing/0001.md")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 0, out + err)

    def test_I12c_heavily_rewritten_move_is_not_new(self):
        (self.root / "issues" / "open" / "0001.md").unlink()
        self.put("issues/processing/0001.md", "# 全く違う本文\n" + "\n".join(f"新しい行 {i}" for i in range(50)))
        self.stage("issues")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 0, out + err)

    def test_I12d_new_template_and_evidence_are_out_of_scope(self):
        self.put("issues/open/_TEMPLATE_new.md", "# テンプレート\n")
        self.put("issues/open/_evidence/e.md", "# 証跡\n")
        self.put("issues/_evidence/f.md", "# 証跡\n")
        self.put("issues/notes.md", "# 状態ディレクトリの外\n")
        self.stage("issues")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 0, out + err)

    def test_I12e_json_new_finding_needs_related_key_by_id_difference(self):
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"},
                       {"id": "CR-02", "finding": "y", "status": "backlog", "acceptance": ["試験で確かめる"]}])
        self.stage("data")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 1, out + err)
        self.assertIn("CR-02", out)
        self.assertTrue([l for l in report_lines(out) if "related" in l], out)
        self.assertFalse([l for l in report_lines(out) if "合格の条件" in l], out)
        self.assertNotIn("CR-01", out)
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"},
                       {"id": "CR-02", "finding": "y", "status": "backlog", "related": [],
                        "acceptance": ["試験で確かめる"]}])
        self.stage("data")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 0, out + err)


    def test_I12f_base_ref_and_git_errors(self):
        self.put("issues/open/0002.md", issue_text("二つ目", body="関連: なし（related 確認済み）" + ACC))
        self.stage("issues"); git(self.root, "commit", "-qm", "second")
        self.put("issues/open/0003.md", issue_text("三つ目", body=ACC))
        self.stage("issues")
        rc, out, err = self.run_cli("check-new", "--base", "HEAD~1")
        self.assertEqual(rc, 1, out + err)
        self.assertIn("0003.md", out)
        self.assertTrue([l for l in report_lines(out) if "関連" in l], out)
        self.assertFalse([l for l in report_lines(out) if "合格の条件" in l], out)
        self.assertNotIn("0002.md", out)
        rc, out, err = self.run_cli("check-new", "--base", "no-such-ref")
        self.assertEqual(rc, 2, out + err)
        shutil.rmtree(self.root / ".git", onerror=_force_remove)
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 2, out + err)

    # 計画 2026-11-12-issue-bp-alignment.md r2 の CN-B1〜B6（B4 は取り下げ）
    def findings_raw(self, items, bom=False, crlf=False):
        text = json.dumps({"findings": items}, ensure_ascii=False, indent=2) + "\n"
        if crlf:
            text = text.replace("\n", "\r\n")
        return self.put("data/findings.json", None, raw=(b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))

    def test_CNB1_bom_staged_json_new_finding_without_related_is_missing(self):
        self.findings_raw([{"id": "CR-01", "finding": "x", "status": "backlog"},
                           {"id": "CR-02", "finding": "y", "status": "backlog",
                            "acceptance": ["試験で確かめる"]}], bom=True)
        self.stage("data")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 1, out + err)
        self.assertIn("CR-02", out)
        self.assertTrue([l for l in report_lines(out) if "related" in l], out)
        self.assertFalse([l for l in report_lines(out) if "合格の条件" in l], out)

    def test_CNB2_unparsable_staged_json_exits_2(self):
        self.put("data/findings.json", '{"findings": [{"id": "CR-01"},]}\n')
        self.stage("data")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("data/findings.json", err)

    def test_CNB3_staged_json_without_array_exits_2(self):
        self.put("data/findings.json", '{"x": []}\n')
        self.stage("data")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 2, out + err)

    def test_CNB5_bom_in_base_and_index_compares_ids(self):
        """回帰: base（HEAD）も BOM 付きの時、既存の finding を新規と数えない。"""
        self.findings_raw([{"id": "CR-01", "finding": "x", "status": "backlog"}], bom=True)
        self.stage("data"); git(self.root, "commit", "-qm", "bom")
        self.findings_raw([{"id": "CR-01", "finding": "x", "status": "backlog"},
                           {"id": "CR-02", "finding": "y", "status": "backlog", "related": [],
                            "acceptance": ["試験で確かめる"]}], bom=True)
        self.stage("data")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 0, out + err)

    def test_CNB6_unparsable_base_json_exits_2(self):
        self.put("data/findings.json", '{"findings": [,]}\n')
        self.stage("data"); git(self.root, "commit", "-qm", "broken")
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"}])
        self.stage("data")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 2, out + err)


@unittest.skipUnless(GIT, "git が無い")
class TestCheckNewFirstCommit(Base):
    def test_I12g_before_first_commit_compares_with_empty_tree(self):
        git(self.root, "init", "-q")
        self.put("issues/open/0001.md", issue_text("最初の issue", body=ACC))
        git(self.root, "add", "-A")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 1, out + err)
        self.assertIn("issues/open/0001.md", out)
        self.assertTrue([l for l in report_lines(out) if "関連" in l], out)
        self.assertFalse([l for l in report_lines(out) if "合格の条件" in l], out)


class TestConfig(Base):
    def test_I13_relative_paths_are_from_parent_of_dot_claude(self):
        base = self.root / "repo" / "sub"
        cfg = self.write_config([md_source()], base=base)
        f = base / "issues" / "open" / "0001.md"
        f.parent.mkdir(parents=True)
        f.write_text(issue_text("handoff release command"), encoding="utf-8")
        rc, out, err = self.run_cli("related", "--text", "handoff release", cwd=self.root)
        self.assertEqual(rc, 0, err)
        self.assertIn("issues/open/0001.md", out)

    def test_I13b_invalid_config_is_exit_2(self):
        bad = [
            "{broken",
            json.dumps({"sources": "x"}),
            json.dumps({"sources": []}),
            json.dumps({"sources": [{"type": "unknown"}]}),
            json.dumps({"sources": [{"type": "md_dirs", "root": "issues"}]}),
            json.dumps({"sources": [{"type": "json_findings", "path": "a.json"}]}),
        ]
        for text in bad:
            self.cfg.write_text(text, encoding="utf-8")
            rc, out, err = self.run_cli("related", "--text", "x")
            self.assertEqual(rc, 2, text)

    def test_I13c_missing_source_root_warns_and_is_skipped(self):
        self.write_config([md_source(root="nope"), json_source()])
        self.findings([{"id": "CR-01", "finding": "handoff release", "status": "backlog"}])
        rc, out, err = self.run_cli("related", "--text", "handoff release")
        self.assertEqual(rc, 0, err)
        self.assertIn("nope", err)
        self.assertIn("CR-01", out)

    @unittest.skipUnless(GIT, "git が無い")
    def test_I13d_check_new_missing_source_warns_and_keeps_exit(self):
        self.write_config([md_source(root="nope"), json_source()])
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"}])
        git(self.root, "init", "-q"); git(self.root, "add", "-A"); git(self.root, "commit", "-qm", "b")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("nope", err)


SECTIONS = ["優先度順", "前提が崩れた候補", "確認が古い", "欄の欠け", "重複の候補"]


# ---------- CR-96: 合格の条件と関連の相対パス（設計 .tmp/work/cr-issue-form/design.md rev.2.3 の 5.1） ----------

ACC = "\n\n## 合格の条件\n\n- 試験で確かめる\n"


def report_lines(out):
    """check-new の出力のうち、欠けを報告する行だけ（最後の案内の文〈「起票の前に」で始まる〉を除く。設計 3.3）。"""
    return [l for l in out.splitlines() if l.strip() and not l.startswith("起票の前に")]


def md_new(title, related="関連: なし（related 確認済み）", acc=ACC):
    return issue_text(title, body=f"{related}{acc}")


def ok_finding(fid, **kw):
    f = {"id": fid, "finding": "y", "status": "backlog", "related": [], "acceptance": ["試験で確かめる"]}
    f.update(kw)
    return {k: v for k, v in f.items() if v is not None}


def _import_tracker():
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        import issue_tracker  # noqa: E402
    finally:
        sys.path.pop(0)
    return issue_tracker


def fnd(fid, title="t", **kw):
    """triage 用の finding。既定は欄がそろっていて、どの節にも引っかからない。None を渡したキーは消す。"""
    f = {"id": fid, "finding": title, "status": "backlog", "severity": "Low", "date": "2026-11-01",
         "priority": "P2", "related": [], "reviewed": "2026-11-10",
         "acceptance": ["試験で確かめる"]}
    f.update(kw)
    return {k: v for k, v in f.items() if v is not None}


class Triage(Base):
    """計画 2026-11-12-issue-triage.md r3 の T1〜T13。"""

    def setUp(self):
        super().setUp()
        self.write_config([md_source(), json_source(created="date",
                                                    closed_values=["done", "false-positive", "obsolete"])])
        (self.root / "issues" / "open").mkdir(parents=True, exist_ok=True)

    def md(self, state, iid, title="md issue", front="", body="関連: なし（related 確認済み）" + ACC):
        text = f"---\nid: {iid}\ntitle: {title}\nstatus: {state}\n{front}---\n\n# {title}\n\n{body}\n"
        return self.put(f"issues/{state}/{iid}.md", text)

    def triage(self, *args, now="2026-11-12"):
        return self.run_cli("triage", "--now", now, *args)

    def sections(self, out):
        cur, sec = None, {}
        for line in out.splitlines():
            if line.startswith("## "):
                cur = line[3:].strip()
                sec[cur] = []
            elif cur and line.strip():
                sec[cur].append(line)
        return sec

    def ok(self, *args, **kw):
        rc, out, err = self.triage(*args, **kw)
        self.assertEqual(rc, 0, out + err)
        return self.sections(out)

    def line_with(self, lines, *needles):
        hits = [l for l in lines if all(n in l for n in needles)]
        self.assertTrue(hits, f"{needles} を含む行が無い: {lines}")
        return hits[0]

    def test_T1_premise_path_missing_is_listed_as_broken(self):
        self.findings([fnd("CR-1", premise=[{"path": "docs/none.md"}])])
        s = self.ok()
        self.line_with(s["前提が崩れた候補"], "CR-1", "前提のファイルが無い", "docs/none.md")

    def test_T2_premise_contains_absent_is_broken_and_present_is_not(self):
        self.put("docs/a.md", "hello world\n")
        self.findings([fnd("CR-1", premise=[{"path": "docs/a.md", "contains": "hello"}]),
                       fnd("CR-2", premise=[{"path": "docs/a.md", "contains": "goodbye"}])])
        s = self.ok()
        self.line_with(s["前提が崩れた候補"], "CR-2", "前提の文言が無い")
        self.assertFalse([l for l in s["前提が崩れた候補"] if "CR-1" in l], s)

    def test_T2b_premise_home_path_expands_to_home(self):
        home = self.root / "home"
        home.mkdir()
        (home / "x.md").write_text("x\n", encoding="utf-8")
        self.env.update(HOME=str(home), USERPROFILE=str(home))
        self.findings([fnd("CR-1", premise=[{"path": "~/x.md"}]),
                       fnd("CR-2", premise=[{"path": "~/none.md"}])])
        s = self.ok()
        self.line_with(s["前提が崩れた候補"], "CR-2", "前提のファイルが無い")
        self.assertFalse([l for l in s["前提が崩れた候補"] if "CR-1" in l], s)

    def test_T3_body_path_under_existing_top_dir_missing_is_broken(self):
        self.put(".claude/x.md", "x\n")
        self.findings([fnd("CR-1", "`.claude/none.md` が古い"),
                       fnd("CR-2", "`.claude/x.md:12` と `.claude/x.md:12-30` を直す"),
                       fnd("CR-3", "`references/y.md` を直す")])
        s = self.ok()
        self.line_with(s["前提が崩れた候補"], "CR-1", "本文のパスが無い", ".claude/none.md")
        self.assertEqual(len(s["前提が崩れた候補"]), 1, s)

    def test_T3b_body_path_with_placeholder_glob_space_home_or_absolute_is_ignored(self):
        self.findings([fnd("CR-1", "`.claude/<name>.md` `.claude/*.md` `.claude/a b.md` "
                                   "`~/none.md` `/abs/none.md` `C:/x/none.md`")])
        s = self.ok()
        self.assertEqual(s["前提が崩れた候補"], ["（なし）"])

    def test_T4_stale_uses_reviewed_then_created_and_boundary_is_exclusive(self):
        self.findings([fnd("CR-1", reviewed="2026-10-12"),
                       fnd("CR-2", reviewed="2026-10-13"),
                       fnd("CR-3", reviewed=None, date="2026-10-12")])
        s = self.ok("--stale-days", "30")
        self.line_with(s["確認が古い"], "CR-1", "確認から 31 日")
        self.line_with(s["確認が古い"], "CR-3", "確認から 31 日")
        self.assertFalse([l for l in s["確認が古い"] if "CR-2" in l], s)

    def test_T4b_missing_or_unreadable_date_is_listed(self):
        self.findings([fnd("CR-1", reviewed=None, date=None),
                       fnd("CR-2", reviewed="2026/11/12")])
        s = self.ok()
        self.line_with(s["確認が古い"], "CR-1", "日付なし")
        self.line_with(s["確認が古い"], "CR-2", "日付が読めない", "2026/11/12")

    def test_T5_missing_priority_and_related_are_listed(self):
        self.findings([fnd("CR-1", priority=None), fnd("CR-2", related=None)])
        self.md("open", "md-1", front="priority: P2\nreviewed: 2026-11-10\n", body="本文だけ")
        self.md("open", "md-2", front="priority: P2\nreviewed: 2026-11-10\n", body="関連: <related の結果を書く>")
        self.md("open", "md-3", front="priority: P2\nreviewed: 2026-11-10\n")
        s = self.ok()
        miss = s["欄の欠け"]
        self.line_with(miss, "CR-1", "priority")
        self.line_with(miss, "CR-2", "関連")
        self.line_with(miss, "md-1", "関連")
        self.line_with(miss, "md-2", "関連")
        self.assertFalse([l for l in miss if "md-3" in l], miss)
        self.assertFalse([l for l in miss if "CR-1" in l and "関連" in l], miss)

    def test_T6_duplicate_pair_is_listed_once_smaller_id_first(self):
        self.findings([fnd("CR-10", "login page returns 500 error now"),
                       fnd("CR-9", "login page returns 500 error"),
                       fnd("CR-3", "slide font color")])
        s = self.ok()
        self.assertEqual(s["重複の候補"], ["0.83  CR-9  CR-10"])

    def test_T6b_jaccard_equal_to_threshold_is_listed(self):
        self.findings([fnd("CR-1", "alpha beta gamma delta"), fnd("CR-2", "alpha beta gamma epsilon")])
        s = self.ok("--dup-threshold", "0.6")
        self.assertEqual(s["重複の候補"], ["0.60  CR-1  CR-2"])

    def test_T7_order_is_priority_then_case_insensitive_severity_then_created_then_natural_id(self):
        rows = [("CR-1", "P2", "High", "10-01"), ("CR-2", "P1", "low", "10-01"), ("CR-3", None, "High", "10-01"),
                ("CR-4", "P1", "High", "10-01"), ("CR-5", "P1", "Medium", "10-01"), ("CR-6", "P1", "other", "10-01"),
                ("CR-7", "P1", "High", "10-05"), ("CR-10", "P1", "High", "10-05"), ("CR-9", "P1", "High", "10-05")]
        self.findings([fnd(i, f"題 {i}", priority=p, severity=sv, date=f"2026-{d}") for i, p, sv, d in rows])
        s = self.ok()
        got = [l.split("  ")[3] for l in s["優先度順"]]
        self.assertEqual(got, ["CR-4", "CR-7", "CR-9", "CR-10", "CR-5", "CR-2", "CR-6", "CR-1", "CR-3"])

    def test_T7b_text_line_format(self):
        self.findings([fnd("CR-1", "題名", priority="P1", severity="High", date="2026-10-01"),
                       fnd("CR-2", "x", priority=None, severity=None, date="2026-10-02")])
        s = self.ok()
        self.assertEqual(s["優先度順"], ["P1  High  2026-10-01  CR-1  題名", "-  -  2026-10-02  CR-2  x"])

    def test_T8_closed_and_obsolete_and_withdrawn_are_excluded(self):
        self.findings([fnd("ZZ-1", "dup words here", status="done", priority=None),
                       fnd("ZZ-2", "dup words here", status="obsolete", priority=None, premise=[{"path": "no.md"}])])
        self.md("closed", "ZZ-3", body="x")
        self.md("withdrawn", "ZZ-4", body="x")
        rc, out, err = self.triage()
        self.assertEqual(rc, 0, err)
        self.assertNotIn("ZZ-", out)

    def test_T9_json_output_has_documented_shape(self):
        self.findings([fnd("CR-1", "same title words", priority=None, premise=[{"path": "no.md"}], reviewed="2020-01-01"),
                       fnd("CR-2", "same title words")])
        rc, out, err = self.triage("--json")
        self.assertEqual(rc, 0, err)
        d = json.loads(out)
        self.assertEqual(set(d), {"now", "order", "premise_broken", "stale", "missing", "duplicates"})
        self.assertEqual(d["now"], "2026-11-12")
        self.assertEqual(set(d["order"][0]), {"id", "path", "priority", "severity", "created", "title"})
        for k in ("premise_broken", "stale"):
            self.assertEqual(set(d[k][0]), {"id", "path", "reason"}, k)
        self.assertEqual(set(d["missing"][0]), {"id", "path", "fields"})
        self.assertEqual(set(d["duplicates"][0]), {"a", "b", "score"})
        self.assertEqual(d["missing"][0]["fields"], ["priority"])

    def test_T10_invalid_arguments_exit_2(self):
        self.findings([fnd("CR-1")])
        for args in (["--now", "2026-13-01"], ["--stale-days", "-1"], ["--stale-days", "x"],
                     ["--dup-threshold", "0"], ["--dup-threshold", "1.5"], ["--dup-threshold", "x"]):
            rc, out, err = self.run_cli("triage", *args)
            self.assertEqual(rc, 2, f"{args}: {out}{err}")
            self.assertNotIn("invalid choice", err, "triage が未実装の時の exit 2 と区別する")
        self.write_config([md_source(), json_source(created=1)])
        rc, out, err = self.triage()
        self.assertEqual(rc, 2, out + err)

    def test_T10b_boundary_arguments_are_accepted(self):
        self.findings([fnd("CR-1", reviewed="2026-11-11"), fnd("CR-2", reviewed="2026-11-12")])
        s = self.ok("--stale-days", "0")
        self.line_with(s["確認が古い"], "CR-1")
        self.assertFalse([l for l in s["確認が古い"] if "CR-2" in l], s)
        self.ok("--dup-threshold", "1")

    def test_T11_triage_does_not_modify_files(self):
        self.findings([fnd("CR-1", priority=None, premise=[{"path": "no.md"}])])
        self.md("open", "md-1", body="x")
        before = self.snapshot()
        self.ok()
        self.ok("--json")
        self.assertEqual(self.snapshot(), before)

    def test_T12_md_frontmatter_values_strip_comment_and_quotes(self):
        self.md("open", "md-1", title="md one",
                front='priority: P1   # P1/P2/P3\ncreated: "2026-10-01"\n')
        s = self.ok()
        self.line_with(s["優先度順"], "P1", "2026-10-01", "md-1")
        self.line_with(s["確認が古い"], "md-1", "確認から 42 日")
        self.assertFalse([l for l in s["欄の欠け"] if "md-1" in l and "priority" in l], s)

    def test_T13_no_active_issue_prints_none_in_each_section(self):
        self.write_config([md_source()])
        rc, out, err = self.triage()
        self.assertEqual(rc, 0, err)
        s = self.sections(out)
        self.assertEqual(list(s), SECTIONS)
        for k in SECTIONS:
            self.assertEqual(s[k], ["（なし）"], k)

    def test_T14_premise_with_dotdot_is_invalid(self):
        self.findings([fnd("CR-1", premise=[{"path": "~/../x.md"}]),
                       fnd("CR-2", premise=[{"path": "../x.md"}])])
        s = self.ok()
        self.line_with(s["前提が崩れた候補"], "CR-1", "前提のパスが不正")
        self.line_with(s["前提が崩れた候補"], "CR-2", "前提のパスが不正")


    # CR-96: triage の合格の条件（設計 3.4）
    def test_TA6_triage_and_related_escape_titles(self):
        self.findings([fnd("CR-1", "login " + chr(0x1b) + "[31m error" + chr(0x202e))])
        for args in (("triage", "--now", "2026-11-12"), ("related", "--text", "login error")):
            rc, out, err = self.run_cli(*args)
            self.assertEqual(rc, 0, out + err)
            self.assertNotIn(chr(0x1b), out + err, args)
            self.assertNotIn(chr(0x202e), out + err, args)
            self.assertIn("\\x1b", out, args)

    def test_TA8_triage_json_with_del_and_c1_parses(self):
        title = "del" + chr(0x7f) + " c1" + chr(0x85) + " esc" + chr(0x1b)
        self.findings([fnd("CR-1", title)])
        rc, out, err = self.triage("--json")
        self.assertEqual(rc, 0, out + err)
        rep = json.loads(out)
        self.assertEqual([o["title"] for o in rep["order"] if o["id"] == "CR-1"], [title])

    def test_TA7_triage_empty_related_line_is_missing(self):
        self.md("open", "md-1", front="priority: P2\nreviewed: 2026-11-10\n", body="関連:" + ACC)
        s = self.ok()
        self.line_with(s["欄の欠け"], "md-1", "関連")

    def test_TA1_triage_lists_missing_acceptance(self):
        self.findings([fnd("CR-1", acceptance=None), fnd("CR-2")])
        self.md("open", "md-1", front="priority: P2\nreviewed: 2026-11-10\n", body="関連: なし（related 確認済み）")
        self.md("open", "md-2", front="priority: P2\nreviewed: 2026-11-10\n")
        s = self.ok()
        miss = s["欄の欠け"]
        self.line_with(miss, "CR-1", "合格の条件")
        self.line_with(miss, "md-1", "合格の条件")
        self.assertFalse([l for l in miss if "CR-2" in l or "md-2" in l], miss)
        rc, out, err = self.triage("--json")
        rep = json.loads(out)
        fields = {m["id"]: m["fields"] for m in rep["missing"]}
        self.assertIn("合格の条件", fields["CR-1"])
        self.assertIn("合格の条件", fields["md-1"])

    def test_TA2_triage_exit_zero_and_no_write(self):
        self.findings([fnd("CR-1", acceptance=None)])
        self.md("open", "md-1", front="priority: P2\nreviewed: 2026-11-10\n", body="関連: なし（related 確認済み）")
        before = self.snapshot()
        rc, out, err = self.triage()
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.snapshot(), before)

    def test_TA3_triage_reads_acceptance_beyond_8kb(self):
        body = "関連: なし（related 確認済み）\n\n## 経緯\n" + ("あ" * 100 + "\n") * 40 + ACC
        self.md("open", "md-1", front="priority: P2\nreviewed: 2026-11-10\n", body=body)
        s = self.ok()
        self.assertFalse([l for l in s["欄の欠け"] if "md-1" in l], s["欄の欠け"])

    def test_TA4_triage_over_1mib_warns(self):
        body = "関連: なし（related 確認済み）" + ACC + "\n## 記録\n" + ("x" * 1023 + "\n") * 1100
        self.md("open", "md-1", front="priority: P2\nreviewed: 2026-11-10\n", body=body)
        rc, out, err = self.triage()
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(len([l for l in err.splitlines() if "md-1" in l]), 1, err)
        self.assertFalse([l for l in self.sections(out)["欄の欠け"] if "md-1" in l])

    def test_TA5_triage_exactly_1mib_does_not_warn(self):
        f = self.md("open", "md-1", front="priority: P2\nreviewed: 2026-11-10\n",
                    body="関連: なし（related 確認済み）" + ACC + "\n## 記録\n")
        pad = 1024 * 1024 - len(f.read_bytes())
        f.write_bytes(f.read_bytes() + b"x" * (pad - 1) + b"\n")
        self.assertEqual(len(f.read_bytes()), 1024 * 1024)
        rc, out, err = self.triage()
        self.assertEqual(rc, 0, out + err)
        self.assertFalse([l for l in err.splitlines() if "md-1" in l], err)


@unittest.skipUnless(GIT, "git が無い")
class TestAcceptanceAndRelatedPaths(Base):
    def setUp(self):
        super().setUp()
        self.put("issues/open/0001.md", md_new("既存の issue"))
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"}])
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")

    def stage(self, *paths):
        git(self.root, "add", "-A", "--", *(paths or (".",)))

    def check(self):
        return self.run_cli("check-new")

    def new_md(self, text, name="0002.md"):
        self.put(f"issues/open/{name}", text)
        self.stage("issues")
        return self.check()

    def new_finding(self, **kw):
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"}, ok_finding("CR-02", **kw)])
        self.stage("data")
        return self.check()

    # --- 合格の条件 ---
    def test_AC1_new_md_without_acceptance_section_is_missing(self):
        rc, out, err = self.new_md(md_new("新しい issue", acc=""))
        self.assertEqual(rc, 1, out + err)
        self.assertIn("issues/open/0002.md", out)
        self.assertTrue([l for l in report_lines(out) if "合格の条件" in l], out)

    def test_AC2_new_md_with_empty_or_comment_only_acceptance_is_missing(self):
        for acc in ("\n\n## 合格の条件\n\n\n", "\n\n## 合格の条件\n<!-- 書き方の例 -->\n",
                    "\n\n## 合格の条件\n<!--\n複数行の\nコメント\n-->\n\n## 症状\n- x\n"):
            rc, out, err = self.new_md(md_new("新しい issue", acc=acc))
            self.assertEqual(rc, 1, repr(acc) + out + err)
            self.assertTrue([l for l in report_lines(out) if "合格の条件" in l], out)

    def test_AC3_new_md_with_acceptance_line_passes(self):
        rc, out, err = self.new_md(md_new("新しい issue"))
        self.assertEqual(rc, 0, out + err)

    def test_AC4_new_json_finding_without_acceptance_is_missing(self):
        for acc in (None, [], "文", ["  "]):
            rc, out, err = self.new_finding(acceptance=acc)
            self.assertEqual(rc, 1, repr(acc) + out + err)
            self.assertIn("CR-02", out)
            self.assertTrue([l for l in report_lines(out) if "合格の条件" in l], out)

    def test_AC5_new_json_finding_with_acceptance_passes(self):
        rc, out, err = self.new_finding()
        self.assertEqual(rc, 0, out + err)

    def test_AC6_custom_acceptance_heading_and_key(self):
        self.write_config([md_source(), json_source(acceptance="done_when")], acceptance_heading="完了条件")
        self.stage(".claude")
        rc, out, err = self.new_md(md_new("新しい issue", acc="\n\n## 完了条件\n\n- 確かめる\n"))
        self.assertEqual(rc, 0, out + err)
        rc, out, err = self.new_md(md_new("新しい issue"))
        self.assertEqual(rc, 1, "既定の見出しだけでは足りない: " + out + err)
        self.put("issues/open/0002.md", md_new("新しい issue", acc="\n\n## 完了条件\n\n- 確かめる\n"))
        self.stage("issues")
        rc, out, err = self.new_finding(acceptance=None, done_when=["確かめる"])
        self.assertEqual(rc, 0, out + err)
        rc, out, err = self.new_finding()
        self.assertEqual(rc, 1, "既定のキーだけでは足りない: " + out + err)

    def test_AC7_invalid_acceptance_config_is_exit_2(self):
        self.write_config([md_source(), json_source()], acceptance_heading=1)
        rc, out, err = self.check()
        self.assertEqual(rc, 2, out + err)
        self.write_config([md_source(), json_source(acceptance=[])])
        rc, out, err = self.check()
        self.assertEqual(rc, 2, out + err)

    def test_AC8_md_acceptance_with_bom_and_crlf_passes(self):
        text = md_new("新しい issue").replace("\n", "\r\n")
        self.put("issues/open/0002.md", None, raw=b"\xef\xbb\xbf" + text.encode("utf-8"))
        self.stage("issues")
        rc, out, err = self.check()
        self.assertEqual(rc, 0, out + err)

    # --- 関連の相対パス（JSON） ---
    def test_RP1_new_json_related_id_only_is_missing(self):
        rc, out, err = self.new_finding(related=["CR-01"])
        self.assertEqual(rc, 1, out + err)
        self.assertIn("課題のパスでない", out)

    def test_RP2_new_json_related_path_with_id_passes(self):
        rc, out, err = self.new_finding(related=["data/findings.json#CR-01"])
        self.assertEqual(rc, 0, out + err)

    def test_RP3_new_json_related_bad_paths_are_missing(self):
        cases = [("/abs/x.json#CR-01", "リポジトリ相対パスでない"), ("../x.json#CR-01", "リポジトリ相対パスでない"),
                 ("data/none.json#CR-01", "index に無い"), ("data/findings.json#CR-99", "id が無い")]
        for value, reason in cases:
            rc, out, err = self.new_finding(related=[value])
            self.assertEqual(rc, 1, value + out + err)
            self.assertIn(reason, out, value)

    def test_RP4_new_json_related_same_commit_cross_reference_passes(self):
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"},
                       ok_finding("CR-02", related=["data/findings.json#CR-03"]),
                       ok_finding("CR-03", related=["data/findings.json#CR-02"])])
        self.stage("data")
        rc, out, err = self.check()
        self.assertEqual(rc, 0, out + err)

    def test_RP5_new_json_related_md_path_passes(self):
        rc, out, err = self.new_finding(related=["issues/open/0001.md"])
        self.assertEqual(rc, 0, out + err)

    def test_RP9_related_entry_not_string_is_missing(self):
        rc, out, err = self.new_finding(related=[1])
        self.assertEqual(rc, 1, out + err)
        self.assertIn("文字列でない", out)

    def test_RP10_related_url_drive_relative_backslash_are_missing(self):
        for value in ("https://x/y.md", "C:foo.json#CR-01", "data\\findings.json#CR-01"):
            rc, out, err = self.new_finding(related=[value])
            self.assertEqual(rc, 1, value + out + err)
            self.assertIn("リポジトリ相対パスでない", out, value)
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"}])
        self.stage("data")
        rc, out, err = self.new_md(md_new("新しい issue", related="関連: https://x/y.md"))
        self.assertEqual(rc, 1, out + err)
        self.assertIn("リポジトリ相対パスでない", out)

    def test_RP12_related_to_unstaged_file_is_missing(self):
        self.put("issues/open/0009.md", md_new("stage していない"))
        self.put("issues/open/0002.md", md_new("新しい issue", related="関連: issues/open/0009.md（別件）"))
        git(self.root, "add", "--", "issues/open/0002.md")
        rc, out, err = self.check()
        self.assertEqual(rc, 1, out + err)
        self.assertIn("index に無い", out)

    def test_RP14_output_has_no_absolute_repo_path(self):
        rc, out, err = self.new_finding(related=["data/none.json#CR-01"])
        self.assertEqual(rc, 1, out + err)
        for form in (str(self.root), self.root.as_posix(), str(self.root.resolve()), self.root.resolve().as_posix()):
            self.assertNotIn(form, out + err)

    def test_RP15_long_rejected_value_is_truncated(self):
        value = "x/" + "a" * 300
        rc, out, err = self.new_finding(related=[value])
        self.assertEqual(rc, 1, out + err)
        self.assertIn("x/" + "a" * 115 + "...", out)
        self.assertNotIn("a" * 116, out)

    def test_RP19_json_related_empty_id_is_missing(self):
        rc, out, err = self.new_finding(related=["data/findings.json#"])
        self.assertEqual(rc, 1, out + err)
        self.assertIn("id が空", out)

    def test_RP20_control_chars_in_rejected_value_are_escaped(self):
        value = chr(0x1b) + "[31mx" + chr(0x202e) + "#CR-01"
        rc, out, err = self.new_finding(related=[value])
        self.assertEqual(rc, 1, out + err)
        self.assertNotIn(chr(0x1b), out + err)
        self.assertNotIn(chr(0x202e), out + err)
        self.assertIn("\\x1b", out)
        self.assertIn("\\u202e", out)

    def test_RP22_ls_files_failure_is_exit_2(self):
        self.write_config([json_source()])
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"}, ok_finding("CR-02")])
        self.stage("data", ".claude")
        broken = self.root / "broken-index"
        broken.write_bytes(b"not an index")
        env = dict(self.env, GIT_INDEX_FILE=str(broken))
        p = subprocess.run([sys.executable, "-S", str(SCRIPT), "check-new", "--config", str(self.cfg)], cwd=self.root,
                           capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("ls-files", p.stdout + p.stderr)

    def test_RP25_config_values_with_control_chars_are_escaped(self):
        bad = "k" + chr(0x1b) + "[31m" + chr(0x202e)
        self.write_config([md_source(), json_source(acceptance=bad)], acceptance_heading="合格" + chr(0x1b) + "[0m")
        self.stage(".claude")
        self.put("issues/open/0002.md", md_new("新しい issue", acc=""))
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"}, ok_finding("CR-02", acceptance=None)])
        self.stage("issues", "data")
        rc, out, err = self.check()
        self.assertEqual(rc, 1, out + err)
        self.assertNotIn(chr(0x1b), out + err)
        self.assertNotIn(chr(0x202e), out + err)
        self.assertIn("\\x1b", out)

    def test_RP26_git_error_has_no_absolute_paths(self):
        self.write_config([json_source()])
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"}, ok_finding("CR-02")])
        self.stage("data", ".claude")
        broken = self.root / "broken-index"
        broken.write_bytes(b"not an index")
        env = dict(self.env, GIT_INDEX_FILE=str(broken))
        p = subprocess.run([sys.executable, "-S", str(SCRIPT), "check-new", "--config", str(self.cfg)], cwd=self.root,
                           capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        both = p.stdout + p.stderr
        home = Path.home()
        for form in {str(self.root), self.root.as_posix(), str(self.root.resolve()), self.root.resolve().as_posix(),
                     str(home), home.as_posix()}:
            self.assertNotIn(form, both)

    def abs_forms(self, *paths):
        forms = set()
        for p in paths:
            for q in (p, p.resolve()):
                forms |= {str(q), q.as_posix()}
        return forms

    def test_RP27_outside_git_message_has_no_absolute_paths(self):
        other = Path(tempfile.mkdtemp())
        try:
            cfg = self.write_config([json_source()], base=other)
            p = subprocess.run([sys.executable, "-S", str(SCRIPT), "check-new", "--config", str(cfg)], cwd=other,
                               capture_output=True, text=True, encoding="utf-8",
                               env=dict(self.env, GIT_CEILING_DIRECTORIES=str(other.parent)))
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
            for form in self.abs_forms(other, Path.home()):
                self.assertNotIn(form, p.stdout + p.stderr)
        finally:
            shutil.rmtree(other, ignore_errors=True)

    def test_RP28_broken_config_message_has_no_absolute_paths(self):
        self.cfg.write_text("{broken", encoding="utf-8")
        rc, out, err = self.check()
        self.assertEqual(rc, 2, out + err)
        for form in self.abs_forms(self.root, Path.home()):
            self.assertNotIn(form, out + err)
        self.assertIn("<repo>", out + err)

    def test_RP29_base_path_with_space_is_scrubbed(self):
        base = self.root / "dir with space" / "repo"
        cfg = self.write_config([json_source()], base=base)
        cfg.write_text("{broken", encoding="utf-8")
        rc, out, err = self.run_cli("check-new", cwd=self.root)
        self.assertEqual(rc, 2, out + err)
        self.assertNotIn("dir with space", out + err)

    def test_AC9_heading_inside_multiline_comment_is_not_counted(self):
        acc = "\n\n<!--\n## 合格の条件\n\n- 例の行\n-->\n"
        rc, out, err = self.new_md(md_new("新しい issue", acc=acc))
        self.assertEqual(rc, 1, out + err)
        self.assertTrue([l for l in report_lines(out) if "合格の条件" in l], out)

    # --- 関連の相対パス（md） ---
    def test_RP6_new_md_related_id_only_is_missing(self):
        for rel in ("関連: CR-01", "関連: #12"):
            rc, out, err = self.new_md(md_new("新しい issue", related=rel))
            self.assertEqual(rc, 1, rel + out + err)
            self.assertIn("パスでない", out, rel)

    def test_RP7_new_md_related_absolute_or_dotdot_is_missing(self):
        for rel in ("関連: /abs/x.md", "関連: ../x.md", "関連: C:/x.md"):
            rc, out, err = self.new_md(md_new("新しい issue", related=rel))
            self.assertEqual(rc, 1, rel + out + err)
            self.assertIn("リポジトリ相対パスでない", out, rel)

    def test_RP8_new_md_related_json_path_with_id_passes(self):
        rc, out, err = self.new_md(md_new("新しい issue", related="関連: data/findings.json#CR-01（別の症状）"))
        self.assertEqual(rc, 0, out + err)

    def test_RP11_md_related_slash_word_not_in_index_is_missing(self):
        for rel in ("関連: CR-1/CR-2", "関連: and/or"):
            rc, out, err = self.new_md(md_new("新しい issue", related=rel))
            self.assertEqual(rc, 1, rel + out + err)
            self.assertTrue([l for l in report_lines(out) if "課題のパスでない" in l], rel + out)

    def test_RP13_md_nashi_without_kakunin_is_missing(self):
        rc, out, err = self.new_md(md_new("新しい issue", related="関連: なし"))
        self.assertEqual(rc, 1, out + err)
        self.assertIn("パスでない", out)

    def test_RP16_md_related_reason_in_parentheses_with_slash_passes(self):
        rc, out, err = self.new_md(md_new("新しい issue", related="関連: issues/open/0001.md（入出力 / 表示の件）"))
        self.assertEqual(rc, 0, out + err)

    def test_RP17_md_related_slash_word_outside_parentheses_is_missing(self):
        rc, out, err = self.new_md(md_new("新しい issue", related="関連: issues/open/0001.md A/B テストの件"))
        self.assertEqual(rc, 1, out + err)
        self.assertTrue([l for l in report_lines(out) if "A/B" in l and "課題のパスでない" in l], out)
        guide = [l for l in out.splitlines() if l.startswith("起票の前に")]
        self.assertTrue(guide and "括弧" in guide[0], out)

    def test_RP25_guide_searches_closed_issues_too(self):
        rc, out, err = self.new_md(md_new("新しい issue", related="本文"))
        self.assertEqual(rc, 1, out + err)
        self.assertIn('related --text "<題名>" --include-closed --limit 16', guide_line(out))

    def test_RP18_md_related_lines_in_comment_are_ignored_and_any_line_passes(self):
        body = "<!-- 関連: CR-01 -->\n関連: issues/open/0001.md（別件）"
        rc, out, err = self.new_md(md_new("新しい issue", related=body))
        self.assertEqual(rc, 0, out + err)
        body = "<!-- 関連: issues/open/0001.md -->\n本文"
        rc, out, err = self.new_md(md_new("新しい issue", related=body))
        self.assertEqual(rc, 1, out + err)
        self.assertIn("「関連:」欄", out)

    def test_RP24_parentheses_nested_unclosed_and_mixed(self):
        for rel in ("関連: issues/open/0001.md（理由（入れ子 a/b））", "関連: issues/open/0001.md（閉じない a/b",
                    "関連: issues/open/0001.md（全角で開き a/b)"):
            rc, out, err = self.new_md(md_new("新しい issue", related=rel))
            self.assertEqual(rc, 0, rel + out + err)

    # --- request ---
    def test_RQ1_request_accepts_path_hash_id(self):
        rc, out, err = self.run_cli("request", "data/findings.json#CR-01", "--text", "要望", "--now", NOW_S)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("requested: data/findings.json#CR-01", out)
        item = json.loads((self.root / "data" / "findings.json").read_text(encoding="utf-8"))["findings"][0]
        self.assertEqual(item["requests"], [{"at": NOW_S, "text": "要望"}])

    def test_RQ2_request_path_hash_unknown_id_or_non_source_is_exit_2(self):
        self.put("other.json", '{"findings": [{"id": "CR-01"}]}\n')
        before = self.snapshot()
        for arg in ("data/findings.json#CR-99", "other.json#CR-01"):
            rc, out, err = self.run_cli("request", arg, "--text", "要望", "--now", NOW_S)
            self.assertEqual(rc, 2, arg + out + err)
        self.assertEqual(self.snapshot(), before)

    def test_RQ3_request_path_hash_from_subdirectory(self):
        sub = self.root / "issues" / "open"
        rc, out, err = self.run_cli("request", "data/findings.json#CR-01", "--text", "要望", "--now", NOW_S, cwd=sub)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("requested: data/findings.json#CR-01", out)
        item = json.loads((self.root / "data" / "findings.json").read_text(encoding="utf-8"))["findings"][0]
        self.assertEqual(item["requests"], [{"at": NOW_S, "text": "要望"}])


@unittest.skipUnless(GIT, "git が無い")
class TestBaseBelowGitTop(Base):
    def test_RP21_base_below_git_top_uses_paths_from_base(self):
        base = self.root / "sub"
        cfg = self.write_config([json_source()], base=base)
        data = base / "data" / "findings.json"
        data.parent.mkdir(parents=True)
        data.write_text(json.dumps({"findings": [{"id": "CR-01", "finding": "x", "status": "backlog"}]}),
                        encoding="utf-8")
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")
        data.write_text(json.dumps({"findings": [{"id": "CR-01", "finding": "x", "status": "backlog"},
                                                 ok_finding("CR-02", related=["data/findings.json#CR-01"])]}),
                        encoding="utf-8")
        git(self.root, "add", "-A")
        rc, out, err = self.run_cli("check-new")
        self.assertEqual(rc, 0, out + err)


class TestRefProblemUnit(unittest.TestCase):
    """関数の境界で git を差し替えられること（設計 3.2）。"""

    @classmethod
    def setUpClass(cls):
        cls.it = _import_tracker()

    def problem(self, value, files=("issues/open/0001.md", "data/findings.json"), ids=None):
        ids = {"data/findings.json": {"CR-01"}} if ids is None else ids
        return self.it._ref_problem(value, lambda p: p in files, lambda p: ids.get(p))

    def test_UN1_ref_problem_unit(self):
        self.assertIn("文字列でない", self.problem(1))
        self.assertIn("id が空", self.problem("data/findings.json#"))
        for v in ("", "/a.md", "\\a.md", "~/a.md", "C:a.md", "a\\b.md", "https://x/a.md", "a/../b.md"):
            self.assertIn("リポジトリ相対パスでない", self.problem(v), v)
        self.assertIn("index に無い", self.problem("issues/open/9.md"))
        self.assertIn("id が無い", self.problem("data/findings.json#CR-99"))
        self.assertIn("課題のパスでない", self.problem("data/findings.json"))
        self.assertIn("課題のパスでない", self.problem("CR-01"))
        self.assertIsNone(self.problem("data/findings.json#CR-01"))
        self.assertIsNone(self.problem("issues/open/0001.md"))
        self.assertIsNone(self.problem("issues/open/0001.md#x", ids={}))

    def test_UN2_show_strips_controls_and_truncates(self):
        s = self.it._show(chr(0x1b) + "a" + chr(0x202e) + "b" * 300)
        self.assertNotIn(chr(0x1b), s)
        self.assertIn("\\x1b", s)
        self.assertIn("\\u202e", s)
        self.assertLessEqual(len(s), 120)
        self.assertTrue(s.endswith("..."))
        self.assertEqual(self.it._show(5), "5")

    def test_UN5_scrub_both_separators_and_element_boundary(self):
        saved = list(self.it._KNOWN_PATHS)
        try:
            self.it._KNOWN_PATHS[:] = []
            self.it._register_path("C:/dir with space/my-repo", "<repo>")
            s = self.it._scrub
            self.assertEqual(s("a C:\\dir with space\\my-repo\\x.md b"), "a <repo>\\x.md b")
            self.assertEqual(s("C:/dir with space/my-repo/x.md"), "<repo>/x.md")
            self.assertEqual(s("C:/dir with space/my-repo"), "<repo>")
            self.assertEqual(s("C:/dir with space/my-repo2/x"), "C:/dir with space/my-repo2/x")
        finally:
            self.it._KNOWN_PATHS[:] = saved

    def test_UN3_show_boundary_120_kept_121_truncated(self):
        self.assertEqual(self.it._show("a" * 120), "a" * 120)
        self.assertEqual(self.it._show("a" * 121), "a" * 117 + "...")


@unittest.skipUnless(GIT, "git が無い")
class TestShowFailureUnit(Base):
    def test_RP23_show_failure_for_listed_source_is_exit_2(self):
        self.write_config([json_source()])
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"}])
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"}, ok_finding("CR-02")])
        git(self.root, "add", "-A")
        it = _import_tracker()
        real = it._git

        def fake(cwd, *args):
            if args and args[0] == "show" and args[-1] == ":data/findings.json":
                return subprocess.CompletedProcess(["git", *args], 128, "", "fatal: broken")
            return real(cwd, *args)

        it._git = fake
        buf = io.StringIO()
        try:
            with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(io.StringIO()):
                rc = it.main(["check-new", "--config", str(self.cfg)])
        finally:
            it._git = real
        self.assertEqual(rc, 2)
        lines = [l for l in buf.getvalue().splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("data/findings.json", lines[0])


def _src_config_or_none(here):
    """移植元の skill の置き場にあり、移植元の config（写した複製の印 source・source_sha256 が無い）がある時だけパスを返す。"""
    here = Path(here)
    names = [here.name, here.parent.name, here.parent.parent.name, here.parent.parent.parent.name]
    if names != ["scripts", "issue-lifecycle-tracking", "skills", ".claude"]:
        return None
    cfg = here.parents[3] / ".claude" / "issue-tracker.json"
    if not cfg.is_file():
        return None
    data = json.loads(cfg.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "source" in data or "source_sha256" in data:
        return None
    return cfg


def guide_line(out):
    lines = [l for l in out.splitlines() if l.startswith("起票の前に")]
    return lines[0] if lines else ""


class TestOptOutKeys(Base):
    """OK: 1.8.0 の check-new の検査を外す設定（1.9.0。CR-102 段 2 の 1-1、設計 rev.3.1）。"""

    def setUp(self):
        super().setUp()
        self.put("issues/open/0001.md", md_new("既存の issue"))
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"}])
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")

    stage = TestAcceptanceAndRelatedPaths.stage
    check = TestAcceptanceAndRelatedPaths.check
    new_md = TestAcceptanceAndRelatedPaths.new_md
    new_finding = TestAcceptanceAndRelatedPaths.new_finding

    def cfg_with(self, **extra):
        self.write_config([md_source(), json_source()], **extra)

    def new_both(self, md_text, **finding_kw):
        self.put("issues/open/0002.md", md_text)
        self.findings([{"id": "CR-01", "finding": "x", "status": "backlog"}, ok_finding("CR-02", **finding_kw)])
        self.stage("issues", "data")
        return self.check()

    def one_line(self, out, *words):
        lines = report_lines(out)
        self.assertEqual(len(lines), 1, out)
        for w in words:
            self.assertIn(w, lines[0], out)
        return lines[0]

    def test_OK1_heading_null_skips_md_acceptance(self):
        self.cfg_with(acceptance_heading=None)
        rc, out, err = self.new_md(md_new("新しい issue", acc=""))
        self.assertEqual(rc, 0, out + err)
        self.assertIn("check-new: OK", out)

    def test_OK2_heading_null_still_reports_missing_related_field(self):
        self.cfg_with(acceptance_heading=None)
        rc, out, err = self.new_md(md_new("新しい issue", related="", acc=""))
        self.assertEqual(rc, 1, out + err)
        self.one_line(out, "「関連:」欄が無い新規 issue")
        self.assertNotIn("「## ", guide_line(out))

    def test_OK3_related_shape_false_skips_json_ref_problem(self):
        self.cfg_with(check_related_shape=False)
        for rel in (["CR-01"], ["/abs/x.md"]):
            rc, out, err = self.new_finding(related=rel)
            self.assertEqual(rc, 0, repr(rel) + out + err)

    def test_OK4_related_shape_false_still_requires_related_key(self):
        self.cfg_with(check_related_shape=False)
        rc, out, err = self.new_finding(related=None)
        self.assertEqual(rc, 1, out + err)
        self.one_line(out, "related キーが無い新規 finding")

    def test_OK5_related_shape_false_skips_md_bad_value(self):
        self.cfg_with(check_related_shape=False)
        for rel in ("関連: CR-01", "関連: ../x.md", "関連: docs/none.md"):
            rc, out, err = self.new_md(md_new("新しい issue", related=rel))
            self.assertEqual(rc, 0, rel + out + err)

    def test_OK5b_related_shape_false_keeps_pre_180_value_check(self):
        self.cfg_with(check_related_shape=False)
        for rel in ("関連:", "関連: なし", "関連: TBD"):
            rc, out, err = self.new_md(md_new("新しい issue", related=rel))
            self.assertEqual(rc, 1, rel + out + err)
            self.one_line(out, "「関連:」欄が無い新規 issue")

    def test_OK6_related_shape_false_still_reports_missing_md_field(self):
        self.cfg_with(check_related_shape=False)
        rc, out, err = self.new_md(md_new("新しい issue", related=""))
        self.assertEqual(rc, 1, out + err)
        self.one_line(out, "「関連:」欄が無い新規 issue")

    def test_OK7_json_acceptance_false_skips_json_acceptance(self):
        self.cfg_with(check_json_acceptance=False)
        rc, out, err = self.new_finding(acceptance=None, related=[])
        self.assertEqual(rc, 0, out + err)

    def test_OK8_all_three_off_matches_pre_180_behavior(self):
        self.cfg_with(acceptance_heading=None, check_related_shape=False, check_json_acceptance=False)
        rc, out, err = self.new_both(md_new("新しい issue", related="関連: CR-01", acc=""),
                                     related=["CR-01"], acceptance=None)
        self.assertEqual(rc, 0, out + err)
        rc, out, err = self.new_md(md_new("新しい issue", related="", acc=""))
        self.assertEqual(rc, 1, out + err)
        self.one_line(out, "「関連:」欄が無い新規 issue")
        self.assertNotIn("合格の条件", guide_line(out))

    def lines_for_default_input(self):
        rc, out, err = self.new_both(md_new("新しい issue", related="関連: CR-01", acc=""),
                                     related=["CR-01"], acceptance=None)
        self.assertEqual(rc, 1, out + err)
        lines = report_lines(out)
        self.assertTrue([l for l in lines if "合格の条件" in l and "issues/open/0002.md" in l], out)
        self.assertTrue([l for l in lines if "合格の条件" in l and "CR-02" in l], out)
        self.assertTrue([l for l in lines if "関連の値に問題がある新規 issue" in l], out)
        self.assertTrue([l for l in lines if "関連の値に問題がある新規 finding" in l], out)
        return lines

    def test_OK9_keys_absent_keep_current_checks(self):
        self.lines_for_default_input()

    def test_OK10_explicit_true_and_string_same_as_default(self):
        default = self.lines_for_default_input()
        self.cfg_with(acceptance_heading="合格の条件", check_related_shape=True, check_json_acceptance=True)
        self.assertEqual(self.lines_for_default_input(), default)

    def test_OK11_invalid_types_are_exit_2(self):
        cases = [("check_related_shape", "false"), ("check_related_shape", 0), ("check_related_shape", None),
                 ("check_json_acceptance", "no"), ("acceptance_heading", ""), ("acceptance_heading", "  "),
                 ("acceptance_heading", 1)]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                self.cfg_with(**{key: value})
                before = self.snapshot()
                rc, out, err = self.check()
                self.assertEqual(rc, 2, out + err)
                self.assertIn(key, err)
                self.assertEqual(self.snapshot(), before)

    def test_OK16_only_json_acceptance_off_keeps_md_acceptance(self):
        self.cfg_with(check_json_acceptance=False)
        rc, out, err = self.new_both(md_new("新しい issue", acc=""), acceptance=None, related=[])
        self.assertEqual(rc, 1, out + err)
        self.one_line(out, "合格の条件", "issues/open/0002.md")
        g = guide_line(out)
        self.assertIn("## 合格の条件", g)
        self.assertNotIn("acceptance（", g)

    def test_OK17_only_heading_null_keeps_json_acceptance(self):
        self.cfg_with(acceptance_heading=None)
        rc, out, err = self.new_both(md_new("新しい issue", acc=""), acceptance=None, related=[])
        self.assertEqual(rc, 1, out + err)
        self.one_line(out, "合格の条件", "CR-02")
        g = guide_line(out)
        self.assertIn("acceptance", g)
        self.assertNotIn("「## ", g)

    def test_OK18_only_related_shape_off_keeps_acceptance_checks(self):
        self.cfg_with(check_related_shape=False)
        rc, out, err = self.new_both(md_new("新しい issue", related="関連: CR-01", acc=""),
                                     related=["CR-01"], acceptance=None)
        self.assertEqual(rc, 1, out + err)
        lines = report_lines(out)
        self.assertEqual(len(lines), 2, out)
        self.assertTrue(all("合格の条件" in l for l in lines), out)

    def test_SRC1_repo_config_does_not_opt_out(self):
        cfg = _src_config_or_none(Path(__file__).resolve().parent)
        if cfg is None:
            self.skipTest("移植元の skill の置き場でない、または写した複製の config")
        data = json.loads(cfg.read_text(encoding="utf-8"))
        self.assertIsInstance(data.get("acceptance_heading", "合格の条件"), str)
        self.assertIs(data.get("check_related_shape", True), True)
        self.assertIs(data.get("check_json_acceptance", True), True)

    def test_SRC2_copy_marker_skips(self):
        here = self.root / ".claude" / "skills" / "issue-lifecycle-tracking" / "scripts"
        here.mkdir(parents=True)
        cfg = self.root / ".claude" / "issue-tracker.json"
        original = cfg.read_text(encoding="utf-8")
        self.assertEqual(_src_config_or_none(here), cfg)
        data = json.loads(original)
        data.update(source_sha256="0" * 64, acceptance_heading=None)
        cfg.write_text(json.dumps(data), encoding="utf-8")
        self.assertIsNone(_src_config_or_none(here))
        self.assertIsNone(_src_config_or_none(self.root / "elsewhere" / "scripts"))


class TestOptOutTriage(Base):
    """OK12〜OK14: 外した側の合格の条件を triage の「欄の欠け」に数えない。"""

    def setup_cfg(self, **extra):
        self.write_config([md_source(), json_source(created="date",
                                                    closed_values=["done", "false-positive", "obsolete"])], **extra)

    def md_no_acc(self, iid="md-1"):
        text = (f"---\nid: {iid}\ntitle: t\nstatus: open\npriority: P2\nreviewed: 2026-11-10\n---\n\n# t\n\n"
                "関連: なし（related 確認済み）\n")
        return self.put(f"issues/open/{iid}.md", text)

    def missing(self):
        rc, out, err = self.run_cli("triage", "--now", "2026-11-12", "--json")
        self.assertEqual(rc, 0, out + err)
        return {m["id"]: m["fields"] for m in json.loads(out)["missing"]}

    def test_OK12_triage_heading_null_omits_md_acceptance(self):
        self.setup_cfg(acceptance_heading=None)
        self.findings([fnd("CR-1")])
        self.md_no_acc()
        self.assertNotIn("md-1", self.missing())
        rc, out, err = self.run_cli("triage", "--now", "2026-11-12")
        self.assertFalse([l for l in out.splitlines() if "md-1" in l and "合格の条件" in l], out)

    def test_OK13_triage_json_acceptance_false_omits_json_acceptance(self):
        self.setup_cfg(check_json_acceptance=False)
        self.findings([fnd("CR-1", acceptance=None)])
        (self.root / "issues" / "open").mkdir(parents=True, exist_ok=True)
        self.assertNotIn("CR-1", self.missing())

    def test_OK14_triage_other_fields_still_reported_when_off(self):
        self.setup_cfg(acceptance_heading=None, check_related_shape=False, check_json_acceptance=False)
        self.findings([fnd("CR-1", priority=None, acceptance=None)])
        self.md_no_acc()
        miss = self.missing()
        self.assertEqual(miss.get("CR-1"), ["priority"])
        self.assertNotIn("md-1", miss)


class TestNoteAndLock(Base):
    """CR-93: 課題へ書く命令（request・note・merge）は、設定のファイルに OS のロックを掛けてから読み、書き終えて外す。"""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("issue_tracker_cr93", SCRIPT)
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    def hold(self):
        """ほかの書き手の代わりに、別に開いた設定のファイルへロックを掛ける。"""
        fd = os.open(self.cfg, os.O_RDONLY)
        self.assertTrue(self.mod._try_lock(fd))
        return fd

    def let_go(self, fd):
        self.mod._unlock(fd)
        os.close(fd)

    def call(self, *args):
        """同じ process で main を呼ぶ（待ち時間や失敗を差し替えるため）。"""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = self.mod.main([*args, "--config", str(self.cfg)])
        return rc, out.getvalue(), err.getvalue()

    def item(self, ident="CR-1"):
        doc = json.loads((self.root / "data/findings.json").read_text(encoding="utf-8"))
        return next(x for x in doc["findings"] if x["id"] == ident)

    def run_together(self, commands):
        procs = [subprocess.Popen([sys.executable, "-S", str(SCRIPT), *c, "--config", str(self.cfg)], cwd=self.root,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=self.env) for c in commands]
        outs = [p.communicate(timeout=60)[0].decode("utf-8", "replace") for p in procs]
        self.assertEqual([p.returncode for p in procs], [0] * len(procs), outs)

    def test_LK1_requests_written_at_the_same_time_all_remain(self):
        # 実物の台帳（約 1 MB）と同じ大きさにして、読んでから書くまでの間を実物に近づける
        self.findings([{"id": f"CR-{i}", "finding": "x" * 5000, "status": "open"} for i in range(200)])
        for turn in range(3):
            self.run_together([["request", f"CR-{i}", "--text", f"要望{turn}"] for i in range(6)])
            kept = [i for i in range(6) if f"要望{turn}" in [r["text"] for r in self.item(f"CR-{i}").get("requests", [])]]
            self.assertEqual(kept, list(range(6)), "同時に書いた追記が消えた")

    def test_LK2_note_and_request_on_the_same_finding_at_the_same_time_all_remain(self):
        self.findings([{"id": "CR-1", "finding": "x", "status": "open", "note": "前の記録"},
                       {"id": "CR-2", "finding": "x" * 1000000, "status": "open"}])
        self.run_together([["note", "CR-1", "--text", f"記録{i}"] for i in range(3)]
                          + [["request", "CR-1", "--text", f"要望{i}"] for i in range(3)])
        got = self.item()
        self.assertTrue(got["note"].startswith("前の記録 "))
        for i in range(3):
            self.assertIn(f"記録{i}", got["note"])
        self.assertEqual(sorted(r["text"] for r in got["requests"]), ["要望0", "要望1", "要望2"])

    def test_LK3_writing_commands_give_up_unchanged_while_another_holds_the_lock(self):
        self.findings([{"id": "CR-1", "finding": "x", "status": "open"}])
        self.put("issues/open/0001.md", issue_text("A"))
        self.put("issues/open/0002.md", issue_text("B"))
        before = self.snapshot()
        merge = ["merge", str(self.root / "issues/open/0001.md"), "--into", str(self.root / "issues/open/0002.md")]
        fd = self.hold()
        try:
            with mock.patch.object(self.mod, "LOCK_WAIT", 0):
                for args in (["request", "CR-1", "--text", "x"], ["note", "CR-1", "--text", "x"], merge,
                             ["request", str(self.root / "issues/open/0001.md"), "--text", "x"]):
                    with self.subTest(args[0]):
                        rc, out, err = self.call(*args)
                        self.assertEqual(rc, 2, out + err)
                        self.assertIn("ほかの session が書いている", err)
                        self.assertEqual(self.snapshot(), before)
                for args in (["related", "--text", "x"], ["triage"]):  # 読むだけの命令は待たない
                    self.assertEqual(self.call(*args)[0], 0)
        finally:
            self.let_go(fd)
        self.assertEqual(self.call(*merge)[0], 0)

    def test_LK4_lock_is_released_after_success_refusal_and_crash(self):
        self.findings([{"id": "CR-1", "finding": "x", "status": "open"}])
        self.assertEqual(self.call("note", "CR-1", "--text", "x")[0], 0)
        self.let_go(self.hold())
        self.assertEqual(self.call("note", "CR-9", "--text", "x")[0], 2)
        self.let_go(self.hold())
        with mock.patch.object(self.mod, "cmd_note", side_effect=RuntimeError("x")):
            self.assertEqual(self.call("note", "CR-1", "--text", "x")[0], 2)
        self.let_go(self.hold())

    def test_LK5_waiting_command_reads_what_the_holder_wrote(self):
        self.findings([{"id": "CR-1", "finding": "x", "status": "open"}])
        fd, waits = self.hold(), []

        def holder_finishes(_):  # 待ちに入ったところで、先の書き手が課題を足してロックを外す
            waits.append(1)
            self.findings([{"id": "CR-1", "finding": "x", "status": "open"},
                           {"id": "CR-2", "finding": "先に足した", "status": "open"}])
            self.let_go(fd)
        with mock.patch.object(self.mod.time, "sleep", holder_finishes):
            rc, out, err = self.call("note", "CR-1", "--text", "後の記録")
        self.assertEqual((rc, waits), (0, [1]), err)
        self.assertEqual(self.item("CR-2")["finding"], "先に足した")
        self.assertIn("後の記録", self.item()["note"])

    def test_LK6_killed_holder_does_not_block_the_next_command(self):
        self.findings([{"id": "CR-1", "finding": "x", "status": "open"}])
        code = ("import importlib.util, os, sys\n"
                "s = importlib.util.spec_from_file_location('m', sys.argv[1]); m = importlib.util.module_from_spec(s)\n"
                "s.loader.exec_module(m); print(m._try_lock(os.open(sys.argv[2], os.O_RDONLY)), flush=True); sys.stdin.read()")
        p = subprocess.Popen([sys.executable, "-S", "-c", code, str(SCRIPT), str(self.cfg)], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, env=self.env)
        try:
            self.assertEqual(p.stdout.readline().strip(), b"True")
            with mock.patch.object(self.mod, "LOCK_WAIT", 0):
                self.assertEqual(self.call("note", "CR-1", "--text", "x")[0], 2)
        finally:
            p.kill()
            p.communicate()
        self.assertEqual(self.call("note", "CR-1", "--text", "x")[0], 0)

    def test_LK7_replace_is_retried_and_gives_up_without_leftovers(self):
        self.findings([{"id": "CR-1", "finding": "x", "status": "open"}])
        real, before = os.replace, self.snapshot()
        with mock.patch.object(self.mod.time, "sleep"):
            with mock.patch.object(self.mod.os, "replace", side_effect=PermissionError("x")):
                self.assertEqual(self.call("note", "CR-1", "--text", "x")[0], 2)
            self.assertEqual(self.snapshot(), before)
            fails = [PermissionError("x"), PermissionError("x")]
            with mock.patch.object(self.mod.os, "replace", lambda a, b: real(a, b) if not fails else self.fail_with(fails)):
                self.assertEqual(self.call("note", "CR-1", "--text", "x")[0], 0)
        self.assertIn(": x", self.item()["note"])

    @staticmethod
    def fail_with(fails):
        raise fails.pop()

    def test_LK8_missing_config_is_reported_as_config(self):
        self.cfg = self.root / "typo" / "issue-tracker.json"
        rc, out, err = self.call("note", "CR-1", "--text", "x")
        self.assertEqual(rc, 2)
        self.assertIn("設定を読めない", err)
        self.assertNotIn(self.root.name, err)  # 絶対パスは出さない

    def test_RQ1_repeated_request_does_not_reformat_the_ledger(self):
        f = self.put("data/findings.json", json.dumps({"findings": [
            {"id": "CR-1", "finding": "x", "status": "open", "requests": [{"at": "x", "text": "同じ"}]}]}, indent=4))
        before = f.read_bytes()
        rc, out, err = self.call("request", "CR-1", "--text", "同じ")
        self.assertEqual((rc, f.read_bytes()), (0, before), err)
        self.assertIn("already", out)

    def test_NT1_note_is_appended_once_with_the_date(self):
        self.findings([{"id": "CR-1", "finding": "x", "status": "open"}])
        rc, out, err = self.run_cli("note", "CR-1", "--text", "段 1 を\n終えた", "--now", "2026-12-24")
        self.assertEqual(rc, 0, err)
        self.assertIn("noted: data/findings.json#CR-1", out)
        self.assertEqual(self.item()["note"], "2026-12-24: 段 1 を 終えた")
        self.run_cli("note", "data/findings.json#CR-1", "--text", "段 2", "--now", "2026-12-25")
        self.assertEqual(self.item()["note"], "2026-12-24: 段 1 を 終えた 2026-12-25: 段 2")
        before = self.snapshot()
        rc, out, err = self.run_cli("note", "CR-1", "--text", "段 2", "--now", "2026-12-25")
        self.assertEqual(rc, 0, err)
        self.assertIn("already", out)
        self.assertEqual(self.snapshot(), before)
        self.run_cli("note", "CR-1", "--text", "段", "--now", "2026-12-25")  # 途中まで同じだけの別の記録は足す
        self.assertTrue(self.item()["note"].endswith("2026-12-25: 段 2 2026-12-25: 段"))

    def test_NT4_note_is_still_added_to_a_closed_finding(self):
        """回帰: 「効き目の結果:」「訂正:」は終えた課題の note に足す（SKILL.md の例外）。"""
        self.findings([{"id": "CR-1", "finding": "x", "status": "done"}])
        rc, out, err = self.run_cli("note", "CR-1", "--text", "効き目の結果: 記録なし", "--now", "2026-12-24")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.item()["note"], "2026-12-24: 効き目の結果: 記録なし")

    def test_NT3_note_uses_today_without_now(self):
        self.findings([{"id": "CR-1", "finding": "x", "status": "open"}])
        with mock.patch.object(self.mod, "date", mock.Mock(today=lambda: datetime.date(2026, 1, 2))):
            self.assertEqual(self.call("note", "CR-1", "--text", "x")[0], 0)
        self.assertEqual(self.item()["note"], "2026-01-02: x")

    def test_NT2_note_refuses_bad_input_without_writing(self):
        self.findings([{"id": "CR-1", "finding": "x", "status": "open"},
                       {"id": "CR-2", "finding": "x", "status": "open", "note": ["配列"]}])
        self.put("issues/open/0001.md", issue_text("A"))
        before = self.snapshot()
        for args, why in ((["CR-9", "--text", "x"], "見つからない"), (["CR-1", "--text", " \n"], "--text が空"),
                          (["CR-2", "--text", "x"], "note が文字列でない"),
                          ([str(self.root / "issues/open/0001.md"), "--text", "x"], "JSON の課題だけ"),
                          (["CR-1", "--text", "x", "--now", "昨日"], "YYYY-MM-DD")):
            with self.subTest(args):
                rc, out, err = self.call("note", *args)
                self.assertEqual(rc, 2, out + err)
                self.assertIn(why, err)
                self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main(verbosity=1)
