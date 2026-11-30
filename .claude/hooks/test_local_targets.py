"""local_targets.py と 2 つの hook（pre-git-local-targets-gate.sh・session-start-local-targets.sh）の試験。

端末ローカルの監査・テスト対象（gitignore した .claude/local-targets.json）を読み、対象の名前が
commit・push に入るのを止める仕組みを確かめる。名前・パスはすべて架空のものだけを使う。
対応: 計画 .tmp/plans/2026-11-28-local-audit-targets.md（v2.6）のテスト戦略と改訂の節（計 56 件）。
実行: python .claude/hooks/test_local_targets.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "local_targets.py"
GATE = HERE / "pre-git-local-targets-gate.sh"
SESSION = HERE / "session-start-local-targets.sh"
sys.path.insert(0, str(HERE))

FAKE = "Proj_x1"          # 架空の対象名（6 文字以上・数字と _ を含む → 既定の語）
SHORT = "dump"            # 英字だけで 5 文字以下 → 名前は語にしない
TERM = "SecretWord9"      # private_terms の架空の語
JA = "架空案件"            # 非 ASCII の語


def find_bash():
    for cand in ("C:/Program Files/Git/bin/bash.exe", "C:/Program Files (x86)/Git/bin/bash.exe"):
        if os.path.exists(cand):
            return os.path.normpath(cand)
    return shutil.which("bash") or "bash"


BASH = find_bash()


def git(cwd, *args, check=True):
    p = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "core.autocrlf=false", *args],
                       cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if check and p.returncode != 0:
        raise AssertionError(f"git {args}: {p.stderr}")
    return p.stdout


def lt():
    import local_targets  # noqa: 遅延 import（Red の段階では個々の試験が失敗する）
    return local_targets


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.root = self.tmp / "repo"
        self.root.mkdir()
        git(self.root, "init", "-q", "-b", "main")
        (self.root / ".claude").mkdir()
        (self.root / "README.md").write_text("hello\n", encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "init")
        # 対象ディレクトリ（実在させる）
        self.t1 = self.tmp / "work" / FAKE
        self.t1.mkdir(parents=True)
        self.t2 = self.tmp / "work" / SHORT
        self.t2.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    @property
    def cfg_path(self):
        return self.root / ".claude" / "local-targets.json"

    def write_cfg(self, targets=None, terms=None, raw=None):
        if raw is not None:
            self.cfg_path.write_text(raw, encoding="utf-8")
            return
        if targets is None:
            targets = [{"path": str(self.t1), "roles": ["audit", "test"]}]
        self.cfg_path.write_text(json.dumps({"schema": "local-targets/v1", "targets": targets,
                                             "private_terms": terms or []}), encoding="utf-8")
        self.ignore()

    def ignore(self):
        gi = self.root / ".gitignore"
        text = gi.read_text(encoding="utf-8") if gi.exists() else ""
        if ".claude/local-targets.json" not in text:
            gi.write_text(text + ".claude/local-targets.json\n", encoding="utf-8")

    def cli(self, *args, env=None):
        e = dict(os.environ, PYTHONUTF8="1")
        e.pop("CLAUDE_PROJECT_DIR", None)
        if env:
            e.update(env)
        return subprocess.run([sys.executable, str(SCRIPT), *args, "--root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", env=e)

    def scan_commit(self, command):
        f = self.tmp / "cmd.txt"
        f.write_text(command, encoding="utf-8")
        return self.cli("scan-commit", "--command-file", str(f))

    def scan_push(self, command="git push"):
        f = self.tmp / "cmd.txt"
        f.write_text(command, encoding="utf-8")
        return self.cli("scan-push", "--command-file", str(f))

    def hook(self, script, payload, env=None):
        e = dict(os.environ, PYTHONUTF8="1", CLAUDE_PROJECT_DIR=str(self.root))
        if env:
            e.update(env)
        return subprocess.run([BASH, str(script)], input=json.dumps(payload), capture_output=True,
                              text=True, encoding="utf-8", env=e, cwd=str(self.root))

    def bash_payload(self, command):
        return {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(self.root)}

    def assertNoTerm(self, text, *terms):
        low = text.casefold()
        for t in terms or (FAKE, TERM, str(self.t1)):
            self.assertNotIn(t.casefold(), low, f"伏せ字にしていない: {t!r} in {text!r}")


# ---------- 純粋関数 ----------
class PureFunctions(unittest.TestCase):
    def test_build_terms_includes_all_path_spellings_including_git_bash(self):
        cfg = {"schema": "local-targets/v1", "targets": [{"path": "C:\\a\\Proj_x1", "roles": ["audit"]}],
               "private_terms": []}
        self.assertEqual(set(lt().build_terms(cfg)),
                         {"C:\\a\\Proj_x1", "C:/a/Proj_x1", "C:\\\\a\\\\Proj_x1", "/c/a/Proj_x1", "Proj_x1"})

    def test_build_terms_skips_short_alpha_only_dirname(self):
        cfg = {"schema": "local-targets/v1", "targets": [{"path": "C:\\a\\dump\\", "roles": ["test"]}],
               "private_terms": ["Extra7"]}
        terms = set(lt().build_terms(cfg))
        self.assertNotIn("dump", terms)
        self.assertIn("C:\\a\\dump", terms)       # 末尾の区切りは落とす
        self.assertIn("/c/a/dump", terms)
        self.assertIn("Extra7", terms)

    def test_build_terms_dirname_boundary_five_alpha_skipped_six_included(self):
        cfg = {"schema": "local-targets/v1", "targets": [{"path": "C:\\a\\abcde", "roles": ["audit"]},
                                                          {"path": "C:\\a\\abcdef", "roles": ["audit"]}],
               "private_terms": []}
        terms = set(lt().build_terms(cfg))
        self.assertNotIn("abcde", terms)
        self.assertIn("abcdef", terms)

    def test_mask_replaces_every_term_occurrence_case_insensitively(self):
        out = lt().mask("x proj_X1 y PROJ_x1 z", ["Proj_x1"])
        self.assertEqual(out, "x pr*** y PR*** z")

    def test_added_lines_ignores_removed_and_header_lines(self):
        diff = "diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -1 +1 @@\n-old Proj_x1\n+new line\n"
        self.assertEqual(lt().added_lines(diff), ["new line"])

    def test_validate_rejects_relative_path_empty_roles_unknown_role_unknown_key(self):
        cfg = {"schema": "local-targets/v1",
               "targets": [{"path": "rel/dir", "roles": ["audit"]},
                           {"path": "C:\\a\\b", "roles": []},
                           {"path": "C:\\a\\c", "roles": ["deploy"]}],
               "private_terms": [], "extra": 1}
        errs = lt().validate(cfg)
        self.assertEqual(len(errs), 4, errs)
        joined = "\n".join(errs)
        for needle in ("#1", "#2", "#3", "deploy", "extra"):
            self.assertIn(needle, joined)

    def test_ensure_gitignore_text_preserves_crlf_and_is_idempotent(self):
        new, changed = lt().ensure_gitignore_text(".tmp/\r\n*.pyc\r\n")
        self.assertTrue(changed)
        self.assertEqual(new, ".tmp/\r\n*.pyc\r\n.claude/local-targets.json\r\n")
        again, changed2 = lt().ensure_gitignore_text(new)
        self.assertFalse(changed2)
        self.assertEqual(again, new)
        new3, _ = lt().ensure_gitignore_text("a")      # 末尾改行が無い
        self.assertEqual(new3, "a\n.claude/local-targets.json\n")


# ---------- ensure ----------
class Ensure(Base):
    def test_ensure_adds_gitignore_line_and_template_then_asks_user(self):
        (self.root / ".gitignore").write_text("x/\n", encoding="utf-8")
        p = self.cli("ensure")
        self.assertEqual(p.returncode, 3, p.stderr)
        self.assertIn(".claude/local-targets.json", (self.root / ".gitignore").read_text(encoding="utf-8"))
        cfg = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(cfg, {"schema": "local-targets/v1", "targets": [], "private_terms": []})

    def test_ensure_creates_gitignore_when_absent(self):
        self.cli("ensure")
        self.assertEqual((self.root / ".gitignore").read_text(encoding="utf-8"), ".claude/local-targets.json\n")

    def test_ensure_ready_when_all_targets_exist_and_does_not_rewrite(self):
        self.write_cfg()
        before = self.cfg_path.read_bytes()
        p = self.cli("ensure")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.cfg_path.read_bytes(), before)

    def test_ensure_asks_user_when_targets_empty(self):
        self.write_cfg(targets=[])
        self.assertEqual(self.cli("ensure").returncode, 3)

    def test_ensure_reports_missing_target_by_index_masked(self):
        gone = self.tmp / "work" / "Gone_dir2"
        self.write_cfg(targets=[{"path": str(self.t1), "roles": ["audit"]},
                                {"path": str(gone), "roles": ["test"]}])
        p = self.cli("ensure")
        self.assertEqual(p.returncode, 3)
        self.assertIn("#2", p.stdout + p.stderr)
        self.assertNoTerm(p.stdout + p.stderr, "Gone_dir2", str(gone))

    def test_ensure_rejects_broken_json_without_overwriting(self):
        self.ignore()
        self.write_cfg(raw="{broken")
        p = self.cli("ensure")
        self.assertEqual(p.returncode, 2)
        self.assertEqual(self.cfg_path.read_text(encoding="utf-8"), "{broken")

    def test_ensure_rejects_tracked_local_file(self):
        self.write_cfg()
        git(self.root, "add", "-f", ".claude/local-targets.json")
        self.assertEqual(self.cli("ensure").returncode, 2)

    def test_cli_output_works_without_utf8_mode(self):
        self.write_cfg(targets=[{"path": str(self.t2), "roles": ["test"]}])   # 日本語の注記が出る
        e = dict(os.environ, PYTHONUTF8="0", PYTHONIOENCODING="cp1252")
        e.pop("CLAUDE_PROJECT_DIR", None)
        p = subprocess.run([sys.executable, str(SCRIPT), "ensure", "--root", str(self.root)],
                           capture_output=True, env=e)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = (p.stdout + p.stderr).decode("utf-8")   # UTF-8 で出す
        self.assertIn("private_terms", out)
        self.assertIn("一般語", out)

    def test_ensure_explains_short_dirname_is_path_only_masked(self):
        self.write_cfg(targets=[{"path": str(self.t2), "roles": ["test"]}])
        p = self.cli("ensure")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("private_terms", p.stdout + p.stderr)
        self.assertIn("#1", p.stdout + p.stderr)
        self.assertNoTerm(p.stdout + p.stderr, str(self.t2), SHORT)


# ---------- list ----------
class ListCmd(Base):
    def test_list_filters_by_role_and_existing_paths(self):
        gone = self.tmp / "work" / "Gone_dir2"
        self.write_cfg(targets=[{"path": str(self.t1), "roles": ["audit"]},
                                {"path": str(self.t2), "roles": ["test"]},
                                {"path": str(gone), "roles": ["test"]}])
        self.assertEqual(json.loads(self.cli("list", "--role", "test").stdout), [str(self.t2)])
        self.assertEqual(json.loads(self.cli("list", "--role", "audit").stdout), [str(self.t1)])
        self.assertEqual(json.loads(self.cli("list").stdout), [str(self.t1), str(self.t2)])

    def test_list_without_file_asks_user_and_writes_nothing(self):
        p = self.cli("list")
        self.assertEqual(p.returncode, 3)
        self.assertFalse(self.cfg_path.exists())
        self.assertFalse((self.root / ".gitignore").exists())

    def test_list_with_no_matching_role_asks_user(self):
        self.write_cfg(targets=[{"path": str(self.t1), "roles": ["audit"]}])
        self.assertEqual(self.cli("list", "--role", "test").returncode, 3)

    def test_list_dedupes_normalized_duplicate_paths(self):
        self.write_cfg(targets=[{"path": str(self.t1), "roles": ["audit"]},
                                {"path": str(self.t1).replace("\\", "/") + "/", "roles": ["test"]}])
        self.assertEqual(len(json.loads(self.cli("list").stdout)), 1)

    def test_list_rejects_invalid_config(self):
        self.write_cfg(raw='{"schema": "local-targets/v1", "targets": [{"path": "rel", "roles": ["x"]}]}')
        self.assertEqual(self.cli("list").returncode, 2)


# ---------- scan-commit ----------
class ScanCommit(Base):
    def stage(self, name, text):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        git(self.root, "add", name)

    def test_scan_commit_detects_backslash_path_in_added_line_masked(self):
        self.write_cfg(targets=[{"path": str(self.t2), "roles": ["test"]}])   # 名前は語にならない → パスだけで検出
        self.stage("doc.md", f"see {self.t2}\n")
        p = self.scan_commit('git commit -m "docs"')
        self.assertEqual(p.returncode, 1)
        self.assertIn("***", p.stdout + p.stderr)
        self.assertNoTerm(p.stdout + p.stderr, str(self.t2))

    def test_scan_commit_detects_slash_case_json_escape_and_git_bash_spellings(self):
        self.write_cfg(targets=[{"path": str(self.t2), "roles": ["test"]}])   # 名前は語にならない → パスの変種だけで検出
        p1 = str(self.t2)
        drive = p1[0].lower()
        variants = [p1.replace("\\", "/"), p1.upper(), p1.replace("\\", "\\\\"),
                    "/" + drive + p1[2:].replace("\\", "/")]
        for i, v in enumerate(variants):
            with self.subTest(v=i):
                self.stage(f"v{i}.md", f"x {v}\n")
                self.assertEqual(self.scan_commit("git commit -m x").returncode, 1)
                git(self.root, "rm", "-q", "--cached", f"v{i}.md")

    def test_scan_commit_detects_private_term_and_dirname(self):
        self.write_cfg(terms=[TERM])
        self.stage("a.md", f"word {TERM.lower()}\n")
        self.assertEqual(self.scan_commit("git commit -m x").returncode, 1)
        git(self.root, "rm", "-q", "--cached", "a.md")
        self.stage("b.md", f"name {FAKE}\n")
        self.assertEqual(self.scan_commit("git commit -m x").returncode, 1)

    def test_scan_commit_detects_term_in_commit_message(self):
        self.write_cfg()
        self.stage("c.md", "clean\n")
        p = self.scan_commit(f'git commit -m "update {FAKE} docs"')
        self.assertEqual(p.returncode, 1)
        self.assertNoTerm(p.stdout + p.stderr)

    def test_scan_commit_detects_term_in_non_ascii_staged_filename(self):
        self.write_cfg(terms=[JA])
        self.stage(f"notes/{JA}メモ.md", "clean\n")
        p = self.scan_commit("git commit -m x")
        self.assertEqual(p.returncode, 1)
        self.assertNoTerm(p.stdout + p.stderr, JA)

    def test_scan_commit_with_all_flag_checks_unstaged_tracked_changes(self):
        self.write_cfg()
        (self.root / "README.md").write_text(f"hello {FAKE}\n", encoding="utf-8")
        self.assertEqual(self.scan_commit("git commit -m x").returncode, 0)   # index には無い
        self.assertEqual(self.scan_commit("git commit -a -m x").returncode, 1)

    def test_scan_commit_detects_combined_am_flag(self):
        self.write_cfg()
        (self.root / "README.md").write_text(f"hello {FAKE}\n", encoding="utf-8")
        self.assertEqual(self.scan_commit('git commit -am "x"').returncode, 1)

    def test_scan_commit_passes_clean_change_and_removed_only_lines(self):
        (self.root / "old.md").write_text(f"legacy {FAKE}\n", encoding="utf-8")
        git(self.root, "add", "old.md")
        git(self.root, "commit", "-q", "-m", "legacy")
        self.write_cfg()
        git(self.root, "rm", "-q", "old.md")
        self.stage("new.md", "clean\n")
        self.assertEqual(self.scan_commit("git commit -m clean").returncode, 0)

    def test_scan_commit_passes_when_local_file_absent(self):
        self.stage("d.md", f"x {FAKE}\n")
        self.assertEqual(self.scan_commit("git commit -m x").returncode, 0)

    def test_scan_commit_with_pathspec_checks_unstaged_tracked_changes(self):
        self.write_cfg()
        (self.root / "README.md").write_text(f"hello {FAKE}\n", encoding="utf-8")
        self.assertEqual(self.scan_commit("git commit README.md -m x").returncode, 1)

    def test_scan_commit_refuses_index_change_and_commit_in_one_command(self):
        self.write_cfg()   # 語の無い状態でも、commit の前に中身を照合できないので止める
        for cmd in ("git commit -m x", 'git commit -m "add feature"', "git status && git commit -m x",
                    "git commit -m x && git add y"):   # 対照: 断らない
            with self.subTest(ok=cmd):
                self.assertEqual(self.scan_commit(cmd).returncode, 0)
        for cmd in ("git add -u && git commit -m x", "git add -A && git commit -m x",
                    "git add . && git commit -m x", "git stage new.md && git commit -m x",
                    "git rm -q --cached README.md; git commit -m x", "git mv README.md R.md && git commit -m x",
                    "git add -f .claude/local-targets.json && git commit -m x",
                    "git apply --cached p.diff && git commit -m x", "git restore --staged a && git commit -m x"):
            with self.subTest(refuse=cmd):
                p = self.scan_commit(cmd)
                self.assertEqual(p.returncode, 4)
                self.assertIn("分けて", p.stdout + p.stderr)

    def test_scan_commit_rejects_when_not_a_git_repo(self):
        self.write_cfg()
        def writable(func, path, _exc):   # Windows では git の object が読み取り専用
            os.chmod(path, 0o700)
            func(path)
        shutil.rmtree(self.root / ".git", onerror=writable)
        self.assertEqual(self.scan_commit("git commit -m x").returncode, 2)

    def test_scan_commit_rejects_invalid_config(self):
        self.ignore()
        self.write_cfg(raw="{broken")
        self.assertEqual(self.scan_commit("git commit -m x").returncode, 2)


# ---------- scan-push ----------
class ScanPush(Base):
    def setUp(self):
        super().setUp()
        self.remote = self.tmp / "remote.git"
        git(self.tmp, "init", "-q", "--bare", str(self.remote))
        git(self.root, "remote", "add", "origin", str(self.remote))
        git(self.root, "push", "-q", "origin", "main")
        self.write_cfg()

    def commit(self, name, text, msg="c"):
        (self.root / name).write_text(text, encoding="utf-8")
        git(self.root, "add", name)
        git(self.root, "commit", "-q", "-m", msg)

    def test_scan_push_detects_term_in_unpushed_commit_diff_and_message(self):
        self.commit("a.md", f"x {FAKE}\n")
        self.assertEqual(self.scan_push().returncode, 1)
        git(self.root, "reset", "-q", "--hard", "HEAD~1")
        self.commit("b.md", "clean\n", msg=f"about {FAKE}")
        p = self.scan_push()
        self.assertEqual(p.returncode, 1)
        self.assertNoTerm(p.stdout + p.stderr)

    def test_scan_push_passes_when_all_commits_are_on_remote(self):
        self.commit("a.md", "clean\n")
        git(self.root, "push", "-q", "origin", "main")
        self.assertEqual(self.scan_push().returncode, 0)

    def test_scan_push_checks_other_branches(self):
        git(self.root, "checkout", "-q", "-b", "side")
        self.commit("s.md", f"x {FAKE}\n")
        git(self.root, "checkout", "-q", "main")
        self.assertEqual(self.scan_push("git push origin side").returncode, 1)

    def test_scan_push_refuses_commit_and_push_in_one_command(self):
        for cmd in ("git push origin main", "git push origin feature/commit-x"):   # 対照
            with self.subTest(ok=cmd):
                self.assertEqual(self.scan_push(cmd).returncode, 0)
        for cmd in ("git commit -m x && git push origin main", "git cherry-pick abc && git push",
                    "git am p.mbox && git push"):
            with self.subTest(refuse=cmd):
                p = self.scan_push(cmd)
                self.assertEqual(p.returncode, 4)
                self.assertIn("分けて", p.stdout + p.stderr)


# ---------- gate hook ----------
class Gate(Base):
    def stage_term(self):
        (self.root / "g.md").write_text(f"x {FAKE}\n", encoding="utf-8")
        git(self.root, "add", "g.md")

    def decision(self, p):
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(p.stdout.strip(), "deny が出ていない（gate が通した）")
        out = json.loads(p.stdout)
        return out["hookSpecificOutput"]["permissionDecision"], out["hookSpecificOutput"]["permissionDecisionReason"]

    def test_gate_denies_commit_with_term(self):
        self.write_cfg()
        self.stage_term()
        d, reason = self.decision(self.hook(GATE, self.bash_payload('git commit -m "x"')))
        self.assertEqual(d, "deny")
        self.assertIn("含まれる", reason)
        self.assertIn("***", reason)
        self.assertNoTerm(reason)

    def test_gate_denies_push_with_term(self):
        self.write_cfg()
        self.stage_term()
        git(self.root, "commit", "-q", "-m", "x")
        d, _ = self.decision(self.hook(GATE, self.bash_payload("git push origin main")))
        self.assertEqual(d, "deny")

    def test_gate_denies_when_scan_cannot_evaluate(self):
        self.ignore()
        self.write_cfg(raw="{broken")
        d, reason = self.decision(self.hook(GATE, self.bash_payload("git commit -m x")))
        self.assertEqual(d, "deny")
        self.assertIn("評価できない", reason)

    def test_gate_still_checks_commit_with_dash_C_pointing_to_root(self):
        self.write_cfg()
        self.stage_term()
        d, _ = self.decision(self.hook(GATE, self.bash_payload(f'git -C "{self.root.as_posix()}" commit -m x')))
        self.assertEqual(d, "deny")

    def test_gate_denies_add_and_commit_in_one_command(self):
        self.write_cfg()
        (self.root / "new.md").write_text("clean\n", encoding="utf-8")
        d, reason = self.decision(self.hook(GATE, self.bash_payload("git add -A && git commit -m x")))
        self.assertEqual(d, "deny")
        self.assertIn("分けて", reason)
        self.assertNotIn("hook", reason)   # 回避（hook を外す）を案内しない

    def test_gate_denies_commit_and_push_in_one_command(self):
        self.write_cfg()
        d, reason = self.decision(self.hook(GATE, self.bash_payload("git commit -m x && git push origin main")))
        self.assertEqual(d, "deny")
        self.assertIn("分けて", reason)
        self.assertNotIn("hook", reason)

    def test_gate_ignores_commit_in_other_git_repo(self):
        self.write_cfg()
        self.stage_term()                 # root には語が staged
        git(self.t1, "init", "-q")       # t1 は別の実在 repo
        p = self.hook(GATE, self.bash_payload(f'git -C "{self.t1.as_posix()}" commit -m x'))
        self.assertEqual((p.returncode, p.stdout.strip()), (0, ""))

    def test_gate_checks_commit_from_subdirectory(self):
        self.write_cfg()
        self.stage_term()
        (self.root / "sub").mkdir()
        payload = self.bash_payload("git commit -m x")
        payload["cwd"] = str(self.root / "sub")
        for p in (payload, self.bash_payload("cd sub && git commit -m x")):
            d, reason = self.decision(self.hook(GATE, p))
            self.assertEqual(d, "deny")
            self.assertIn("含まれる", reason)
            self.assertIn("***", reason)

    def test_gate_checks_commit_after_cd_to_missing_dir(self):
        self.write_cfg()
        missing = (self.tmp / "no-such-dir").as_posix()
        cmd = f'cd "{missing}" && git commit -m x'
        p = self.hook(GATE, self.bash_payload(cmd))   # 対照: 語が無ければ通る（常に止める実装ではない）
        self.assertEqual((p.returncode, p.stdout.strip()), (0, ""))
        self.stage_term()
        d, reason = self.decision(self.hook(GATE, self.bash_payload(cmd)))   # この repo として照合する
        self.assertEqual(d, "deny")
        self.assertIn("含まれる", reason)
        self.assertIn("***", reason)

    def test_gate_ignores_non_git_and_non_bash(self):
        self.write_cfg()
        self.stage_term()
        p = self.hook(GATE, self.bash_payload("ls -la"))
        self.assertEqual((p.returncode, p.stdout.strip()), (0, ""))
        p = self.hook(GATE, {"tool_name": "Edit", "tool_input": {"file_path": "git commit"}})
        self.assertEqual((p.returncode, p.stdout.strip()), (0, ""))

    def test_gate_does_nothing_without_local_file(self):
        self.stage_term()
        p = self.hook(GATE, self.bash_payload("git commit -m x"))
        self.assertEqual((p.returncode, p.stdout.strip()), (0, ""))

    def test_gate_ignores_commit_in_other_repo_via_dash_C_or_cd(self):
        self.write_cfg()
        self.stage_term()
        other = self.t1.as_posix()
        for cmd in (f'git -C "{other}" commit -m x', f'cd "{other}" && git commit -m x'):
            with self.subTest(cmd=cmd[:6]):
                p = self.hook(GATE, self.bash_payload(cmd))
                self.assertEqual((p.returncode, p.stdout.strip()), (0, ""))

    def fake_script(self, body):
        s = self.tmp / "fake_lt.py"
        s.write_text(body, encoding="utf-8")
        return str(s)

    def test_gate_denies_on_timeout(self):
        self.write_cfg()
        s = self.fake_script("import time\ntime.sleep(10)\n")
        d, _ = self.decision(self.hook(GATE, self.bash_payload("git commit -m x"),
                                       env={"LOCAL_TARGETS_SCRIPT": s, "LOCAL_TARGETS_GATE_TIMEOUT_SEC": "1"}))
        self.assertEqual(d, "deny")

    def test_gate_denies_on_unexpected_exit_code(self):
        self.write_cfg()
        s = self.fake_script("import sys\nsys.exit(5)\n")
        d, _ = self.decision(self.hook(GATE, self.bash_payload("git commit -m x"),
                                       env={"LOCAL_TARGETS_SCRIPT": s}))
        self.assertEqual(d, "deny")


# ---------- session-start hook ----------
class SessionStart(Base):
    def test_session_start_creates_file_and_asks_user(self):
        p = self.hook(SESSION, {"hook_event_name": "SessionStart"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(self.cfg_path.exists())
        self.assertIn(".claude/local-targets.json", (self.root / ".gitignore").read_text(encoding="utf-8"))
        self.assertIn("利用者", p.stdout)

    def test_session_start_reports_count_only_when_ready(self):
        self.write_cfg(targets=[{"path": str(self.t1), "roles": ["audit"]},
                                {"path": str(self.t2), "roles": ["test"]}])
        p = self.hook(SESSION, {"hook_event_name": "SessionStart"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertRegex(p.stdout, r"対象 2 件")
        self.assertNoTerm(p.stdout, FAKE, str(self.t1), str(self.t2))

    def test_validation_errors_are_masked(self):
        self.ignore()
        self.write_cfg(raw=json.dumps({"schema": "local-targets/v1",
                                       "targets": [{"path": str(self.t1), "roles": ["audit"], FAKE: 1}],
                                       "private_terms": []}))
        p = self.hook(SESSION, {"hook_event_name": "SessionStart"})
        self.assertEqual(p.returncode, 0)
        self.assertIn("不正", p.stdout)
        self.assertIn("#1", p.stdout)        # どの target の誤りかは出す
        self.assertIn("***", p.stdout)       # 誤りの中の語は伏せ字
        self.assertNoTerm(p.stdout, FAKE)
        c = self.cli("list")                 # CLI の stderr の経路でも同じ
        self.assertEqual(c.returncode, 2)
        self.assertNoTerm(c.stdout + c.stderr, FAKE)

    def test_session_start_reports_invalid_config_masked_exit0(self):
        self.ignore()
        self.write_cfg(raw="{broken")
        p = self.hook(SESSION, {"hook_event_name": "SessionStart"})
        self.assertEqual(p.returncode, 0)
        self.assertIn("不正", p.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=1)
