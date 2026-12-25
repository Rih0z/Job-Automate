"""pre-git-ledger-gate.sh（git commit の前の、起票の「関連:」欄と knowhow 台帳の検査）の結合試験。

一時ディレクトリに git repo・.claude/issue-tracker.json・.claude/knowhow.json を作り、PreToolUse の入力 JSON を
stdin で hook に渡す。script（issue_tracker.py・knowhow_check.py）はこのリポジトリの実物を使う。
対応: 計画 2026-11-11-issue-handoff-knowhow-redesign.md r3 の J3。長期計画の検査（L01〜L17、J3m）は CR-187 の段 B の B4。commit を見つける照合の
一致は test_skill_review_narrow.py（CR-191）。
実行: python .claude/hooks/test_pre_git_ledger_gate.py
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
HOOK = HERE / "pre-git-ledger-gate.sh"
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
from test_skill_review_narrow import put_part, unusable_parts  # noqa: E402

GIT = shutil.which("git")


def find_bash():
    for cand in ("C:/Program Files/Git/bin/bash.exe", "C:/Program Files (x86)/Git/bin/bash.exe"):
        if os.path.exists(cand):
            return os.path.normpath(cand)
    return shutil.which("bash") or "bash"


BASH = find_bash()


def git(cwd, *args):
    p = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                       cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if p.returncode != 0:
        raise AssertionError(f"git {args}: {p.stderr}")


def kh(status):
    return {"id": "KH-0001", "added": "2026-11-11", "source": "user", "statement": "s", "why": "w",
            "reflect_to": [{"path": "CLAUDE.md"}], "status": status, "retired_reason": None}


def python_probe(top):
    """hook が起動する python を見分ける場を作る（CR-154。3 つの hook の試験の file に同じ物がある）。

    PYTHONPATH に置いた sitecustomize.py は、site を読む起動（-S の無い起動）だけが import し、site.txt に 1 行足す。
    候補の代わりは PATH の先頭の bin に置く。返すのは (環境変数, site.txt の行を読む関数, 候補を置く関数, 壊れた候補が起動されたかを見る関数)。
    """
    top = Path(top)
    custom, bin_, site, broken = top / "custom", top / "bin", top / "site.txt", top / "broken.txt"
    for d in (custom, bin_):
        d.mkdir()
    (custom / "sitecustomize.py").write_text(
        "import os, sys\nwith open(os.environ['SITE_MARK'], 'a', encoding='utf-8') as f:\n    f.write(' '.join(sys.argv[:1]) + '\\n')\n",
        encoding="utf-8")
    real = f'exec "{Path(sys.executable).as_posix()}" "$@"'
    bodies = {"real": real, "broken": 'echo x >> "$BROKEN_MARK"\nexit 1',
              "broken only in site": f'[ "$1" = "-S" ] || exit 1\n{real}',
              "broken only without site": f'[ "$1" != "-S" ] || exit 1\n{real}'}

    def put(python3, python, py):
        for name, kind in (("python3", python3), ("python", python), ("py", py)):
            (bin_ / name).write_text("#!/bin/sh\n" + bodies[kind] + "\n", encoding="utf-8", newline="\n")
            (bin_ / name).chmod(0o755)

    env = {"PYTHONPATH": str(custom), "SITE_MARK": str(site), "BROKEN_MARK": str(broken),
           "PATH": str(bin_) + os.pathsep + os.environ["PATH"]}
    return env, lambda: site.read_text(encoding="utf-8").splitlines() if site.exists() else [], put, broken.exists


@unittest.skipUnless(GIT, "git が無い")
class TestLedgerGate(unittest.TestCase):
    def setUp(self):
        self.top = Path(tempfile.mkdtemp())
        self.root = self.top / "proj"
        (self.root / ".claude").mkdir(parents=True)
        (self.root / "issues" / "open").mkdir(parents=True)
        (self.root / ".claude" / "issue-tracker.json").write_text(json.dumps({
            "sources": [{"type": "md_dirs", "root": "issues", "active": ["open"], "closed": ["closed"]}],
            "related_field": "関連:"}, ensure_ascii=False), encoding="utf-8")
        (self.root / "CLAUDE.md").write_text("<!-- KH-0001 -->\n", encoding="utf-8")
        self.ledger("reflected")
        (self.root / "issues" / "open" / "0001.md").write_text("# 既存\n", encoding="utf-8")
        git(self.root, "init", "-q"); git(self.root, "add", "-A"); git(self.root, "commit", "-qm", "base")
        self.env = dict(os.environ, PYTHONUTF8="1", CLAUDE_PROJECT_DIR=str(self.root),
                        GIT_CEILING_DIRECTORIES=str(self.top))

    def tearDown(self):
        shutil.rmtree(self.top, ignore_errors=True)

    def ledger(self, status):
        (self.root / ".claude" / "knowhow.json").write_text(
            json.dumps({"schema": "knowhow/v1", "entries": [kh(status)]}, ensure_ascii=False), encoding="utf-8")

    def run_hook(self, command):
        payload = {"tool_name": "Bash", "tool_input": {"command": command}, "hook_event_name": "PreToolUse"}
        p = subprocess.run([BASH, str(HOOK)], input=json.dumps(payload), cwd=self.root, capture_output=True,
                           text=True, encoding="utf-8", env=self.env, timeout=60)
        out = p.stdout.strip()
        return p.returncode, (json.loads(out) if out else None), p.stderr

    def denied(self, out):
        return bool(out) and out.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"

    def test_J3_passes_when_both_checks_pass(self):
        rc, out, err = self.run_hook("git commit -m x")
        self.assertEqual(rc, 0, err)
        self.assertIsNone(out, out)
        self.ledger("queued")
        rc, out, err = self.run_hook("git commit -m x")
        self.assertTrue(self.denied(out), f"検査が失敗すれば止める（対の確認）: {out}")

    def test_J3b_denies_new_issue_without_related_line(self):
        (self.root / "issues" / "open" / "0002.md").write_text("# 新規\n", encoding="utf-8")
        git(self.root, "add", "-A")
        rc, out, err = self.run_hook("git commit -m x")
        self.assertEqual(rc, 0, err)
        self.assertTrue(self.denied(out), out)
        reason = out["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("issues/open/0002.md", reason)
        self.assertIn("related", reason)
        (self.root / "issues" / "open" / "0002.md").write_text("# 新規\n\n関連: なし（related 確認済み）\n\n## 合格の条件\n\n- 試験で確かめる\n",
                                                             encoding="utf-8")
        git(self.root, "add", "-A")
        rc, out, err = self.run_hook("git commit -m x")
        self.assertIsNone(out, out)

    def test_J3l_denies_new_issue_without_acceptance_section(self):
        """CR-96: 関連欄があっても合格の条件の節が無い新しい md は止める。"""
        (self.root / "issues" / "open" / "0002.md").write_text("# 新規\n\n関連: なし（related 確認済み）\n",
                                                             encoding="utf-8")
        git(self.root, "add", "-A")
        rc, out, err = self.run_hook("git commit -m x")
        self.assertEqual(rc, 0, err)
        self.assertTrue(self.denied(out), out)
        reason = out["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("issues/open/0002.md", reason)
        self.assertIn("合格の条件", reason)

    def test_J3c_denies_queued_knowhow(self):
        self.ledger("queued")
        rc, out, err = self.run_hook('git add -A && git commit -m "x"')
        self.assertTrue(self.denied(out), out)
        self.assertIn("KH-0001", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_J3d_other_commands_are_ignored(self):
        self.ledger("queued")
        for cmd in ("git status", "ls -la", "echo commit", "git push origin main"):
            rc, out, err = self.run_hook(cmd)
            self.assertIsNone(out, cmd)
        rc, out, err = self.run_hook("git commit -m x")
        self.assertTrue(self.denied(out), "同じ状態で git commit なら止める")

    def test_J3m_option_forms_before_the_subcommand(self):
        """commit を見つける式は、全部の検査の入口。オプションの形ごとに、読む・読まないを確かめる。"""
        self.ledger("queued")
        cases = {"git --no-pager commit": True, "git -p commit -m x": True, "git --git-dir=.git commit": True,
                 "git --git-dir .git --work-tree . commit": True, "git --namespace 'a b' commit": True,
                 "git -C '.' -c a=b --no-pager commit": True, 'cd . && git  -C "."/x commit': True, "(git commit)": True,
                 # オプションの値が commit なだけの命令は止めない（CR-191）。命令の語を決められない物は、今までどおり止める
                 "git -C commit status": False, "git -C commit -p": False, "git -C -C a=b commit": True,
                 "git -c a=b commit-tree x": False, "git log commit": False}
        for cmd, read in cases.items():
            with self.subTest(case=cmd):
                rc, out, err = self.run_hook(cmd)
                self.assertTrue(self.denied(out) if read else out is None, (out, err))

    def test_J3e_broken_ledger_is_denied(self):
        (self.root / ".claude" / "knowhow.json").write_text("{broken", encoding="utf-8")
        rc, out, err = self.run_hook("git commit -m x")
        self.assertEqual(rc, 0, err)
        self.assertTrue(self.denied(out), out)
        self.assertIn("knowhow", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_git_failure_in_check_new_is_denied(self):  # G1（CR-154。終了コード 2 は、台帳の不正だけでなく git の失敗でも止まる）
        (self.root / ".git" / "index").write_bytes(b"broken")
        rc, out, err = self.run_hook("git commit -m x")
        self.assertEqual(rc, 0, err)
        self.assertTrue(self.denied(out), out)
        reason = out["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("git ls-files に失敗", reason)
        self.assertNotIn("related キーが無い", reason)

    def test_J3g_timeout_passes_with_system_message(self):
        self.ledger("queued")
        self.env["LEDGER_GATE_TIMEOUT_SEC"] = "0.001"
        rc, out, err = self.run_hook("git commit -m x")
        self.assertEqual(rc, 0, err)
        self.assertFalse(self.denied(out), out)
        self.assertIn("評価できない", (out or {}).get("systemMessage", ""))

    def test_J3h_missing_scripts_pass_with_system_message(self):
        self.ledger("queued")
        hooks = self.root / ".claude" / "hooks"
        hooks.mkdir()
        copy = hooks / "pre-git-ledger-gate.sh"
        shutil.copy(HOOK, copy)  # 隣に .claude/skills/ が無い場所で動かす
        payload = {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}, "hook_event_name": "PreToolUse"}
        p = subprocess.run([BASH, str(copy)], input=json.dumps(payload), cwd=self.root, capture_output=True,
                           text=True, encoding="utf-8", env=self.env, timeout=60)
        out = json.loads(p.stdout) if p.stdout.strip() else None
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse(self.denied(out), out)
        self.assertIn("評価できない", (out or {}).get("systemMessage", ""))

    # 計画 2026-11-12-issue-bp-alignment.md r2 の J3i〜J3k
    def use_json_source(self, bom=False):
        """fixture に json_findings の source を足し、related の無い CR-01 を base に commit する。"""
        (self.root / ".claude" / "issue-tracker.json").write_text(json.dumps({
            "sources": [{"type": "md_dirs", "root": "issues", "active": ["open"], "closed": ["closed"]},
                        {"type": "json_findings", "path": "data/findings.json", "array": "findings",
                         "id": "id", "title": "finding", "status": "status", "closed_values": ["done"]}],
            "related_field": "関連:"}, ensure_ascii=False), encoding="utf-8")
        self.write_findings([{"id": "CR-01", "finding": "x", "status": "backlog"}], bom)
        git(self.root, "add", "-A"); git(self.root, "commit", "-qm", "json")

    def write_findings(self, items, bom=False):
        f = self.root / "data" / "findings.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes((b"\xef\xbb\xbf" if bom else b"")
                      + json.dumps({"findings": items}, ensure_ascii=False).encode("utf-8"))

    def test_J3i_long_command_is_still_checked(self):
        self.use_json_source()
        self.write_findings([{"id": "CR-01", "finding": "x", "status": "backlog"},
                             {"id": "CR-02", "finding": "y", "status": "backlog"}])
        git(self.root, "add", "-A")
        rc, out, err = self.run_hook("git commit -m x " + "a" * 200000)
        self.assertEqual(rc, 0, err)
        self.assertTrue(self.denied(out), (out, err[-500:]))
        self.assertIn("CR-02", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_J3j_bom_ledger_new_finding_is_denied(self):
        self.use_json_source(bom=True)
        self.write_findings([{"id": "CR-01", "finding": "x", "status": "backlog"},
                             {"id": "CR-02", "finding": "y", "status": "backlog"}], bom=True)
        git(self.root, "add", "-A")
        rc, out, err = self.run_hook("git commit -m x")
        self.assertTrue(self.denied(out), out)
        self.assertIn("CR-02", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_J3k_python_crash_passes_with_system_message(self):
        self.ledger("queued")
        bad = self.top / "badpy"
        bad.mkdir()
        (bad / "json.py").write_text("raise RuntimeError('壊れた json')\n", encoding="utf-8")
        self.env["PYTHONPATH"] = str(bad)
        payload = {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}, "hook_event_name": "PreToolUse"}
        p = subprocess.run([BASH, str(HOOK)], input=json.dumps(payload), cwd=self.root, capture_output=True,
                           text=True, encoding="utf-8", env=self.env, timeout=60)
        rc, err = p.returncode, p.stderr
        out = json.loads(p.stdout) if p.stdout.strip() else None  # python は -S で起動するので .pth の出力は混ざらない
        self.assertEqual(rc, 0, err)
        self.assertFalse(self.denied(out), out)
        self.assertIn("評価できない", (out or {}).get("systemMessage", ""))
        self.assertIn("終了コード", (out or {}).get("systemMessage", ""))

    def test_J3f_repo_without_ledgers_is_ignored(self):
        (self.root / ".claude" / "knowhow.json").unlink()
        (self.root / ".claude" / "issue-tracker.json").unlink()
        (self.root / "issues" / "open" / "0002.md").write_text("# 新規\n", encoding="utf-8")
        git(self.root, "add", "-A")
        rc, out, err = self.run_hook("git commit -m x")
        self.assertEqual(rc, 0, err)
        self.assertIsNone(out, out)
        self.ledger("queued")
        rc, out, err = self.run_hook("git commit -m x")
        self.assertTrue(self.denied(out), "台帳を置けば検査する（対の確認）")

    # hook が起動する python のすべてに -S を付ける（CR-154。site を読む時間が、負荷の高い時に起動 1 回で 5 秒を超える）
    def gate_with(self, *pythons):
        """python3・python・py の順に候補を置き、未反映の knowhow がある commit を渡す。"""
        env, self.with_site, put_pythons, self.broken_was_run = python_probe(self.top)
        self.env.update(env, LEDGER_GATE_TIMEOUT_SEC="50")  # 上限を見ない試験が、機械の負荷で落ちないようにする
        put_pythons(*pythons)
        self.ledger("queued")
        rc, out, err = self.run_hook("git commit -m x")
        self.assertEqual(rc, 0, err)
        return out

    def assert_found_queued(self, out):
        self.assertTrue(self.denied(out), out)
        self.assertIn("KH-0001", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_marker_catches_a_python_started_with_site(self):  # L1（見つけ方そのもの）
        env, with_site, _, _ = python_probe(self.top)
        for flags in ([], ["-S"]):
            subprocess.run([sys.executable, *flags, "-c", "pass"], env=dict(self.env, **env), check=True)
        self.assertEqual(with_site(), ["-c"])

    def test_broken_candidate_is_skipped(self):  # L3
        self.assert_found_queued(self.gate_with("broken", "real", "real"))
        self.assertTrue(self.broken_was_run())

    def test_all_candidates_broken_passes_with_message(self):  # L4
        self.assertEqual(self.gate_with("broken", "broken", "broken"), {
            "systemMessage": "[ledger-gate] python が見つからないため、git commit の前の「関連:」欄・合格の条件と"
                             " knowhow 台帳の確認を評価できない（止めていません）。"})
        self.assertTrue(self.broken_was_run())

    def test_candidate_broken_only_in_site_is_used(self):  # L5（最後の候補まで進むことも見る）
        self.assert_found_queued(self.gate_with("broken", "broken", "broken only in site"))

    def test_candidate_broken_only_without_site_is_skipped(self):  # L6
        self.assert_found_queued(self.gate_with("broken only without site", "real", "real"))


PLAN_TESTS = HERE.parent / "skills" / "_shared" / "scripts" / "test_file_issue.py"
CHECK = "file_issue.py check"


def msys(path):
    p = Path(path).as_posix()
    return f"/{p[0].lower()}{p[2:]}" if p[1:2] == ":" else p


@unittest.skipUnless(GIT and PLAN_TESTS.is_file(), "長期計画の検査が無い（この repo 専用）")
class TestPlanGate(unittest.TestCase):
    """長期計画の形の検査（CR-187 の段 B の B4）。fixture は file_issue.py の試験と同じ作り物。"""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("plan_fixture", PLAN_TESTS)
        cls.fx = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.fx)
        cls.tpl = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.tpl, True)
        root = cls.tpl / "proj"
        fx = cls.fx
        files = {".claude/issue-tracker.json": fx.dump({
                     "sources": [{"type": "md_dirs", "root": "issues", "active": ["open"], "closed": ["closed"]}],
                     "related_field": "関連:"}),
                 ".claude/knowhow.json": fx.dump({"schema": "knowhow/v1", "entries": [kh("reflected")]}),
                 ".claude/request-intake.json": b"{}\n", "CLAUDE.md": "<!-- KH-0001 -->\n".encode(),
                 "issues/open/0001.md": "# 既存\n".encode(), "sub/other.txt": b"x\n",
                 fx.LEDGER: fx.dump(fx.ledger()), fx.ROADMAP: fx.dump(fx.good_plan()), fx.GUIDE: fx.dump(fx.guide())}
        for rel, body in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(body)
        cls.init(root)

    @staticmethod
    def init(root):
        root.mkdir(parents=True, exist_ok=True)
        git(root, "init", "-q")
        git(root, "config", "core.autocrlf", "false")
        git(root, "add", "-A")
        git(root, "commit", "-q", "--allow-empty", "-m", "base")
        git(root, "tag", "base")

    def setUp(self):
        self.top = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.top, True)
        self.root = self.top / "proj"
        shutil.copytree(self.tpl / "proj", self.root)
        self.env = dict(os.environ, PYTHONUTF8="1", CLAUDE_PROJECT_DIR=str(self.root),
                        GIT_CEILING_DIRECTORIES=str(self.top))
        self.hook = HOOK

    def run_hook(self, command, cwd=None):
        payload = {"tool_name": "Bash", "tool_input": {"command": command}, "hook_event_name": "PreToolUse",
                   "cwd": str(cwd or self.root)}
        if cwd is False:
            del payload["cwd"]
        p = subprocess.run([BASH, str(self.hook)], input=json.dumps(payload), cwd=self.root, capture_output=True,
                           text=True, encoding="utf-8", env=self.env, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout) if p.stdout.strip() else None

    def put(self, rel, body, stage=True):
        (self.root / rel).write_bytes(body)
        if stage:
            git(self.root, "add", "--", rel)

    def break_plan(self):
        self.put(self.fx.ROADMAP, b"{")

    def assert_denied(self, out, *words):
        h = (out or {}).get("hookSpecificOutput", {})
        self.assertEqual(h.get("permissionDecision"), "deny", out)
        for w in (CHECK, *words):
            self.assertIn(f"VIOLATION {w} " if w in ("P1", "P2", "P4", "P6") else w, h["permissionDecisionReason"])

    def assert_notified(self, out):
        self.assertNotIn("hookSpecificOutput", out or {}, out)
        self.assertIn(CHECK, (out or {}).get("systemMessage", ""), out)

    def other_repo(self, name="other"):
        self.init(self.top / name)
        return self.top / name

    def copy_hook(self, body):
        """hook を別の場所へ写し、ほかの 2 つの検査はすぐ 0 で終わる物に、3 つ目は body（None なら置かない）にする。"""
        base = self.top / "copy" / ".claude"
        shutil.rmtree(base, ignore_errors=True)
        (base / "hooks").mkdir(parents=True)
        self.hook = base / "hooks" / HOOK.name
        shutil.copy(HOOK, self.hook)
        shutil.copy(HERE / "skill_review_narrow.py", self.hook.parent)
        for rel, text in (("issue-lifecycle-tracking/scripts/issue_tracker.py", ""),
                          ("agent-harness-bootstrap/scripts/knowhow_check.py", ""), ("_shared/scripts/file_issue.py", body)):
            if text is not None:
                p = base / "skills" / rel
                p.parent.mkdir(parents=True)
                p.write_text(text, encoding="utf-8")

    def test_L01_good_roadmap_commits(self):
        d = self.fx.good_plan()
        d["sections"][2]["blocks"][0]["html"] = "直した文"
        self.put(self.fx.ROADMAP, self.fx.dump(d))
        self.assertIsNone(self.run_hook("git commit -m x"))

    def test_L02_broken_plan_is_denied(self):
        def plan(change):
            d = self.fx.good_plan()
            change(d, d["sections"][1]["blocks"][0])
            return self.fx.dump(d)
        for name, rule, body in (
                ("conflict", "P1", b"<<<<<<< HEAD\n{}\n"), ("broken", "P1", b"{"),
                ("column-name", "P1", plan(lambda d, t: t["columns"].__setitem__(6, "x"))),
                ("rows-is-int", "P1", plan(lambda d, t: t.update(rows=5))),
                ("no-tab", "P4", plan(lambda d, t: d["extra_tabs"].pop(0)))):
            with self.subTest(case=name):
                self.put(self.fx.ROADMAP, body)
                self.assert_denied(self.run_hook("git commit -m x"), rule, "長期計画は file_issue.py check")

    def test_L03_unrelated_commit_is_not_checked(self):
        self.break_plan()
        git(self.root, "commit", "-q", "-m", "broken")
        self.put("sub/other.txt", b"y\n")
        self.assertIsNone(self.run_hook("git commit -m x"))

    def test_L04_worktree_only_breakage_is_ignored(self):
        self.put(self.fx.ROADMAP, b"{", stage=False)
        d = self.fx.ledger()
        d["findings"][1]["note"] = "直した"
        self.put(self.fx.LEDGER, self.fx.dump(d))
        self.assertIsNone(self.run_hook("git commit -m x"))

    def test_L05_dash_C_inside_the_message_still_checks(self):
        self.break_plan()
        self.assert_denied(self.run_hook("git commit -m 'git -C の扱いを直した'"), "P1")

    def test_L16_many_options_do_not_use_up_the_time(self):
        """オプションの並びの読み方が 1 通りに決まらない式だと、個数の指数で遅くなり、hook の時間切れで素通りする。"""
        self.break_plan()
        for name, pad, n in (("value", "-c a=b ", 26), ("same-letter", "-c -c ", 13), ("quoted", '-c "a" ', 17),  # ここまでは、前の式で 17〜33 秒
                             ("same-letter-more", "-c -c ", 16), ("quoted-more", '-c "a" ', 22)):  # 調べた位置を覚えないと 14〜17 秒
            with self.subTest(case=name):
                self.assert_denied(self.run_hook(f"git {pad * n}status; git commit -m x"), "P1")

    def test_L17_value_named_commit_is_not_a_commit(self):
        self.break_plan()
        self.assertIsNone(self.run_hook("git -C commit status"))
        self.assert_notified(self.run_hook("git -C commit commit -m x"))  # commit という木が無いので、木を決められない

    def test_J3o_unusable_matcher_still_checks(self):
        """照合の部品が使えない時も検査し、別の命令の -C で長期計画の検査を飛ばさない。"""
        self.break_plan()
        other = self.other_repo()
        for name, body in unusable_parts().items():
            self.copy_hook("import sys\nprint('SUMMARY violations=1 reports=0')\nsys.exit(1)\n")
            put_part(self.hook.parent, body)
            for cmd in ("git commit -m x", f"git -C '{other.as_posix()}' log && git commit -m x"):
                with self.subTest(name, cmd=cmd):
                    out = self.run_hook(cmd)
                    self.assert_denied(out)
                    for hidden in ("Traceback", self.top.name):
                        self.assertNotIn(hidden, json.dumps(out))

    def test_L06_dash_C_to_the_main_tree_checks(self):
        self.break_plan()
        other = self.other_repo()
        main = self.root.as_posix()
        cases = {"full": (f"git -C '{main}' commit -m x", other), "nested": (f"git -C '{self.top.as_posix()}' -C proj commit -m x", other),
                 "sub-directory": (f"git -C '{main}/sub' commit -m x", other), "config": ("git -c user.name=x commit -m x", self.root),
                 "double-quote": (f'git -C "{main}" commit -m x', other), "no-quote": (f"git -C {main} commit -m x", other),
                 "quote-then-rest": (f'git -C "{self.top.as_posix()}"/proj commit -m x', other),
                 "rest-then-quote": (f"git -C {self.top.as_posix()}/'proj' commit -m x", other),
                 "no-cwd": ("git commit -m x", False), "cwd-does-not-exist": ("git commit -m x", self.top / "none")}
        if os.name == "nt":
            cases.update({"msys": (f"git -C '{msys(main)}' commit -m x", other), "case": (f"git -C '{main.upper()}' commit -m x", other),
                          "msys-cwd": ("git commit -m x", msys(main))})
        if " " in main:
            # 引用符が無いとシェルでも別の引数になる。引用符の後ろに続きがある形は hook の既知の限界
            del cases["no-quote"], cases["rest-then-quote"], cases["quote-then-rest"]
        for name, (cmd, cwd) in cases.items():
            with self.subTest(case=name):
                self.assert_denied(self.run_hook(cmd, cwd), "P1")

    def test_L07_other_trees_are_not_checked(self):
        other = self.other_repo()
        wt = self.top / "wt"
        git(self.root, "worktree", "add", "-q", str(wt))
        self.break_plan()
        cases = {"dash-C": (f"git -C '{other.as_posix()}' commit -m x", self.root), "cwd": ("git commit -m x", other),
                 "worktree": ("git commit -m x", wt), "config": ("git -c C=x commit -m x", other)}
        if os.name == "nt":
            cases["msys"] = (f"git -C '{msys(other)}' commit -m x", self.root)
            cases["msys-cwd"] = ("git commit -m x", msys(other))
        for name, (cmd, cwd) in cases.items():
            with self.subTest(case=name):
                self.assertIsNone(self.run_hook(cmd, cwd))

    def test_L08_repo_without_the_marker_is_silent(self):
        git(self.root, "rm", "-q", ".claude/request-intake.json")
        self.break_plan()
        self.assertIsNone(self.run_hook("git commit -m x"))

    def test_L09_missing_script_notifies(self):
        self.break_plan()
        self.copy_hook(None)
        out = self.run_hook("git commit -m x")
        self.assert_notified(out)
        self.assertIn(".claude/skills/_shared/scripts/file_issue.py", out["systemMessage"])
        self.assertNotIn(self.top.name, out["systemMessage"])

    def test_L10_check_failure_notifies(self):
        self.break_plan()
        for name, body in (("exit-3", "import sys\nprint('SUMMARY violations=1 reports=0')\nsys.exit(3)\n"),
                           ("syntax-error", "def (\n"), ("exit-1-without-summary", "import sys\nsys.exit(1)\n"),
                           ("exit-2", "import sys\nprint('SUMMARY violations=1 reports=0')\nsys.exit(2)\n"), ("sleep", "import time\ntime.sleep(30)\n")):
            with self.subTest(case=name):
                if name == "sleep":
                    self.env["LEDGER_GATE_TIMEOUT_SEC"] = "2"
                self.copy_hook(body)
                out = self.run_hook("git commit -m x")
                self.assert_notified(out)
                self.assertEqual("TimeoutExpired" in out["systemMessage"], name == "sleep", out)
                self.assertNotIn("確かめられない", out["systemMessage"])  # commit する木を求められない時（L12）の文

    def test_L11_deleting_and_renaming_are_checked(self):
        fx = self.fx
        linked = fx.good_plan()
        linked["sections"][1]["blocks"][0]["rows"][1][7] = '<a href="guide.html#sec-keep">文</a>'

        def rename():
            (self.root / "other").mkdir()
            git(self.root, "mv", fx.ROADMAP, "other/roadmap.json")

        def ledger_rank():
            d = fx.ledger()
            d["findings"][1]["plan_rank"] = 2
            self.put(fx.LEDGER, fx.dump(d))

        def new_ticket(name):  # 課題の置き場は台帳だけ（CR-77）
            (self.root / "issue").mkdir()
            self.put(f"issue/{name}", b"x\n")

        def drop_section():
            self.put(fx.ROADMAP, fx.dump(linked))
            git(self.root, "commit", "-q", "-m", "linked")
            self.put(fx.GUIDE, b'{"sections": []}\n')
        for name, rule, change in (
                ("delete", "P1", lambda: git(self.root, "rm", "-q", fx.ROADMAP)), ("rename", "P1", rename),
                ("old-name-ticket", "P2", lambda: new_ticket("anthropic-90.md")), ("new-ticket", "P2", lambda: new_ticket("new.md")),
                ("upper-ticket", "P2", lambda: new_ticket("NEW.MD")),
                ("ledger-rank", "P2", ledger_rank), ("section", "P6", drop_section)):
            with self.subTest(case=name):
                git(self.root, "reset", "-q", "--hard", "base")
                git(self.root, "clean", "-fdq")
                change()
                self.assert_denied(self.run_hook("git commit -m x"), rule)

    def test_L12_unresolvable_tree_notifies(self):
        self.break_plan()
        out = self.run_hook(f"git -C '{self.top.as_posix()}/none' commit -m x")
        self.assert_notified(out)
        self.assertIn("commit する木か stage した物を確かめられない", out["systemMessage"])  # 検査の時間切れと見分けられる

    def test_L13_one_of_several_commits_hits_the_main_tree(self):
        other = self.other_repo()
        self.break_plan()
        a, b = f"git -C '{other.as_posix()}' commit -m x", f"git -C '{self.root.as_posix()}' commit -m x"
        for name, cmd in (("main-last", f"{a}; {b}"), ("main-first", f"{b}; {a}")):
            with self.subTest(case=name):
                self.assert_denied(self.run_hook(cmd, other), "P1")

    def test_L14_git_failure_notifies(self):
        self.copy_hook("print('SUMMARY violations=0 reports=0')\n")
        with self.subTest(case="broken-index"):
            (self.root / ".git" / "index").write_bytes(b"broken")
            self.assert_notified(self.run_hook("git commit -m x"))
        with self.subTest(case="not-a-repo"):
            (self.root / ".git").rename(self.root / "moved")
            self.assert_notified(self.run_hook("git commit -m x"))

    def test_L15_outer_git_env_is_ignored(self):
        good = self.top / "good-index"
        shutil.copy(self.root / ".git" / "index", good)
        self.break_plan()
        other = self.other_repo()
        self.copy_hook((PLAN_TESTS.parent / "file_issue.py").read_text(encoding="utf-8"))  # ほかの検査は環境変数の影響を受ける
        for name, value in (("GIT_INDEX_FILE", good), ("GIT_DIR", other / ".git"), ("GIT_WORK_TREE", other)):
            with self.subTest(case=name), mock.patch.dict(self.env, {name: str(value)}):
                self.assert_denied(self.run_hook("git commit -m x"), "P1")

    def test_three_checks_start_no_python_with_site(self):  # L2（CR-154。検査が出した中身を見て、3 つとも動いたことを確かめる）
        env, with_site, put_pythons, _ = python_probe(self.top)
        self.env.update(env, LEDGER_GATE_TIMEOUT_SEC="50")  # 上限を見ない試験が、機械の負荷で落ちないようにする
        put_pythons("real", "real", "real")
        self.put(".claude/knowhow.json", self.fx.dump({"schema": "knowhow/v1", "entries": [kh("queued")]}))
        self.put("issues/open/0002.md", "# 新規\n".encode())
        self.break_plan()
        self.assert_denied(self.run_hook("git commit -m x"), "issues/open/0002.md", "KH-0001", "P1")
        self.assertEqual(with_site(), [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
