"""git の hook（.githooks/pre-commit・pre-push と review-skill/scripts/skill_review_githook.py・skill_review_scope.py）の試験（CR-91・設計の B 節）。

一時の git リポジトリと bare の remote を作り、このリポジトリの作業ツリーの入口と本体を写して commit し、core.hooksPath を設定して
本物の git の commit・push で動かす。偽の gate を使う試験は、試験のリポジトリの HEAD に偽の gate を commit する（hook は HEAD の gate を使う）。
被試験物が無い間は、写すファイルが無くて落ちる = Red。
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(os.environ.get("SRG_TEST_SRC_REPO") or Path(__file__).resolve().parents[2])  # 変異体の試験で写しを指す継ぎ目
SCRIPTS = REPO / ".claude" / "skills" / "review-skill" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_skill_review_narrow import rmtree_force  # noqa: E402

FAKE_GATE = r'''import os, sys
from pathlib import Path
root = [a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--repo-root=")]
log = Path(root[0] if root else ".") / "gate-args.txt"
with open(log, "a", encoding="utf-8") as f:
    f.write(" ".join(a for a in sys.argv[1:]) + "\n")
code_file = Path(root[0] if root else ".") / "gate-exit.txt"
sleep_file = Path(root[0] if root else ".") / "gate-sleep.txt"
if sleep_file.exists():
    import time
    time.sleep(float(sleep_file.read_text().strip()))
sys.exit(int(code_file.read_text().strip()) if code_file.exists() else 0)
'''

BODY_FILES = ("skill_review_githook.py", "skill_review_scope.py", "skill_review_gate.py", "skill_review_lib.py",
              "skill_review_source.py")


def run(cmd, cwd, env=None, input_text=None, timeout=300):
    return subprocess.run(cmd, cwd=str(cwd), env=env, input=input_text, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


class GitHookCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="srg-test-githook-"))
        self.addCleanup(rmtree_force, self.tmp)
        self.remote = self.tmp / "remote.git"
        run(["git", "init", "-q", "--bare", str(self.remote)], self.tmp)
        self.root = self.tmp / "work"
        self.root.mkdir()
        self.git("init", "-q", "-b", "main")
        for k, v in (("user.email", "t@example.invalid"), ("user.name", "t"), ("commit.gpgsign", "false"),
                     ("core.autocrlf", "false")):
            self.git("config", k, v)
        self.write(".claude/skills/review-skill/SKILL.md", "---\nname: review-skill\ndescription: x\n---\n")
        self.write(".claude/skills/alpha/SKILL.md", "---\nname: alpha\ndescription: x\n---\n本文\n")
        self.write(".claude/skills/beta/SKILL.md", "---\nname: beta\ndescription: x\n---\n本文\n")
        self.write("README.md", "x\n")
        hooks = self.root / ".githooks"
        hooks.mkdir()
        for n in ("pre-commit", "pre-push"):
            shutil.copy2(REPO / ".githooks" / n, hooks / n)
        dst = self.root / ".claude" / "skills" / "review-skill" / "scripts"
        dst.mkdir(parents=True)
        for n in BODY_FILES:
            shutil.copy2(SCRIPTS / n, dst / n)
        (dst / "skill_review_gate.py").write_text(FAKE_GATE, encoding="utf-8", newline="\n")
        shared = self.root / ".claude" / "skills" / "_shared" / "scripts"
        shared.mkdir(parents=True)
        shutil.copy2(REPO / ".claude" / "skills" / "_shared" / "scripts" / "anthropic_catalog.py", shared)
        self.write(".gitignore", "gate-args.txt\ngate-exit.txt\ngate-sleep.txt\n")
        self.git("add", "-A")
        self.git("update-index", "--chmod=+x", ".githooks/pre-commit", ".githooks/pre-push")
        self.git("commit", "-q", "--no-verify", "-m", "base")
        self.git("remote", "add", "origin", str(self.remote))
        self.git("push", "-q", "--no-verify", "-u", "origin", "main")
        self.git("config", "core.hooksPath", ".githooks")

    def git(self, *args, env=None, check=True, input_text=None):
        r = run(["git"] + list(args), self.root, env=env, input_text=input_text)
        if check and r.returncode != 0:
            raise AssertionError("git %s: %s %s" % (" ".join(args), r.stdout, r.stderr))
        return r

    def write(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")

    def gate_exit(self, code):
        (self.root / "gate-exit.txt").write_text(str(code), encoding="utf-8")

    def gate_calls(self):
        p = self.root / "gate-args.txt"
        return p.read_text(encoding="utf-8").splitlines() if p.exists() else []

    def commit(self, *extra, env=None):
        return self.git("commit", "-q", "-m", "x", *extra, env=env, check=False)


class PreCommit(GitHookCase):
    def test_pre_commit_checks_only_staged_skills(self):
        self.write(".claude/skills/alpha/SKILL.md", "変更\n")
        self.write(".claude/skills/beta/SKILL.md", "未ステージの変更\n")
        self.git("add", ".claude/skills/alpha/SKILL.md")
        r = self.commit()
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = self.gate_calls()
        self.assertEqual(len(calls), 1)
        root_arg, rest = calls[0].split(" ", 1)
        self.assertTrue(root_arg.startswith("--repo-root="))
        self.assertEqual(os.path.normcase(os.path.realpath(root_arg.split("=", 1)[1])),
                         os.path.normcase(os.path.realpath(str(self.root))))  # root を独立に照合する
        self.assertEqual(rest, "--strict --skills=alpha --source=INDEX")

    def test_pre_commit_without_skill_changes_does_not_call_gate(self):
        for rel in ("README.md", ".claude/skills/_shared/x.md", ".claude/skills/README.md"):
            with self.subTest(rel=rel):
                self.write(rel, "変更 %s\n" % rel)
                self.git("add", rel)
                self.assertEqual(self.commit().returncode, 0)
        self.assertEqual(self.gate_calls(), [])

    def test_pre_commit_records_only_change_checks_that_skill(self):
        self.write(".claude/review-history/skill-review/alpha/r.json", "{}\n")
        self.git("add", "-A")
        self.commit()
        self.assertIn("--skills=alpha ", self.gate_calls()[0] + " ")

    def test_pre_commit_global_inputs_use_star(self):
        for rel in (".claude/skills/review-skill/criteria/skill-quality.json",
                    ".claude/skills/_shared/anthropic-principles/x.json",
                    ".claude/review-history/skill-review/baseline-unreviewed.json"):
            with self.subTest(rel=rel):
                (self.root / "gate-args.txt").unlink(missing_ok=True)
                self.write(rel, "{}\n")
                self.git("add", rel)
                self.commit()
                self.assertIn("--skills=* ", self.gate_calls()[0] + " ")

    def test_githooks_dir_change_adds_review_skill_to_scope(self):
        self.write(".gitattributes", "*.md text\n")
        self.git("add", ".gitattributes")
        self.commit()
        self.assertIn("--skills=review-skill ", self.gate_calls()[0] + " ")

    def test_pre_commit_blocks_when_gate_fails(self):
        self.gate_exit(1)
        self.write(".claude/skills/alpha/SKILL.md", "変更\n")
        self.git("add", "-A")
        r = self.commit()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("review-skill で別エージェントのレビューを通し、記録も commit してから実行してください", r.stderr)

    def test_pre_commit_rename_includes_both_skills(self):
        self.write(".claude/skills/alpha/r.md", "x\n")
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "r")
        self.git("mv", ".claude/skills/alpha/r.md", ".claude/skills/beta/r.md")
        self.commit()
        self.assertIn("--skills=alpha,beta ", self.gate_calls()[0] + " ")

    def test_commit_forms_are_checked_by_content(self):
        self.gate_exit(1)
        bash = shutil.which("bash")
        forms = ("git add .claude/skills/alpha/x.md && git commit -q -m x",
                 "git commit -q -a -m x",
                 "git commit -q -m x -- .claude/skills/alpha/SKILL.md",
                 "git commit -q -F - <<'EOF'\nmsg\nEOF",
                 "git commit -q -m \"$(printf 'm')\"",
                 "cd .claude/skills/alpha && git commit -q -m x SKILL.md")
        for i, form in enumerate(forms):
            with self.subTest(form=form):
                self.write(".claude/skills/alpha/SKILL.md", "変更 %d\n" % i)
                self.write(".claude/skills/alpha/x.md", "変更 %d\n" % i)
                if "git add" not in form and "-a" not in form and "--" not in form and "SKILL.md" not in form:
                    self.git("add", ".claude/skills/alpha/SKILL.md")
                r = run([bash, "-c", form], self.root)
                self.assertNotEqual(r.returncode, 0, form)
                self.assertIn("[skill-review-githook] レビューの記録が PASS でない skill があります", r.stderr, form)  # hook が止めた
                self.git("reset", "-q")

    def test_non_ascii_skill_path(self):
        self.write(".claude/skills/alpha/日本語.md", "x\n")
        self.git("add", "-A")
        self.commit()
        self.assertIn("--skills=alpha ", self.gate_calls()[0] + " ")

    def test_hook_unevaluable_blocks(self):
        for code in (2, 3):
            with self.subTest(code=code):
                self.gate_exit(code)
                self.write(".claude/skills/alpha/SKILL.md", "変更 %d\n" % code)
                self.git("add", "-A")
                r = self.commit()
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("評価不能", r.stderr)

    def test_hook_uses_gate_from_head(self):
        self.gate_exit(1)
        gate = self.root / ".claude" / "skills" / "review-skill" / "scripts" / "skill_review_gate.py"
        gate.write_text("import sys\nsys.exit(0)\n", encoding="utf-8")  # 作業ツリーの gate を常に通す形に書き換える
        self.write(".claude/skills/alpha/SKILL.md", "変更\n")
        self.git("add", ".claude/skills/alpha/SKILL.md")
        self.assertNotEqual(self.commit().returncode, 0)  # HEAD の（偽の）gate が 1 で止める

    def test_hooks_ignore_env_repo_root(self):
        env = dict(os.environ, SKILL_REVIEW_REPO_ROOT=str(self.tmp), CLAUDE_PROJECT_DIR=str(self.tmp))
        self.write(".claude/skills/alpha/SKILL.md", "変更\n")
        self.git("add", "-A")
        self.commit(env=env)
        root_arg = self.gate_calls()[0].split(" ", 1)[0]
        self.assertTrue(root_arg.startswith("--repo-root="))
        self.assertEqual(os.path.normcase(os.path.realpath(root_arg.split("=", 1)[1])),
                         os.path.normcase(os.path.realpath(str(self.root))))  # env の値でなく、リポジトリの root


class PrePush(GitHookCase):
    def push(self, *args):
        return self.git("push", "-q", *args, check=False)

    def test_pre_push_checks_only_pushed_range(self):
        self.write(".claude/skills/alpha/SKILL.md", "変更\n")
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "a")
        self.write(".claude/skills/beta/SKILL.md", "未 commit\n")
        r = self.push("origin", "main")
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = self.gate_calls()
        self.assertEqual(len(calls), 1)
        self.assertIn("--skills=alpha ", calls[0] + " ")
        local = self.git("rev-parse", "HEAD").stdout.strip()
        self.assertIn("--source=%s" % local, calls[0])  # 送る local sha で判定する

    def test_pre_push_without_skill_changes_does_not_call_gate(self):
        self.write("README.md", "y\n")
        self.git("commit", "-q", "--no-verify", "-am", "r")
        self.assertEqual(self.push("origin", "main").returncode, 0)
        self.assertEqual(self.gate_calls(), [])

    def test_pre_push_stops_when_gate_fails(self):
        self.gate_exit(1)
        self.write(".claude/skills/alpha/SKILL.md", "変更\n")
        self.git("commit", "-q", "--no-verify", "-am", "a")
        self.assertNotEqual(self.push("origin", "main").returncode, 0)
        self.gate_exit(3)  # 評価不能も push を止める
        r = self.push("origin", "main")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("評価不能", r.stderr)

    def test_pre_push_new_branch(self):
        self.git("checkout", "-q", "-b", "topic")
        self.write(".claude/skills/beta/SKILL.md", "変更\n")
        self.git("commit", "-q", "--no-verify", "-am", "b")
        self.assertEqual(self.push("origin", "topic").returncode, 0)
        self.assertIn("--skills=beta ", self.gate_calls()[0] + " ")

    def test_pre_push_delete_is_ignored(self):
        self.git("push", "-q", "--no-verify", "origin", "main:gone")
        self.assertEqual(self.push("origin", ":gone").returncode, 0)
        self.assertEqual(self.gate_calls(), [])


class Entries(unittest.TestCase):
    def test_hook_entries_are_executable_lf_with_shebang(self):
        for n in ("pre-commit", "pre-push"):
            rel = ".githooks/" + n
            r = run(["git", "ls-files", "-s", rel], REPO)
            if r.stdout.strip():
                self.assertTrue(r.stdout.startswith("100755"), r.stdout)
            data = (REPO / rel).read_bytes()
            self.assertTrue(data.startswith(b"#!/usr/bin/env bash\n"))
            self.assertNotIn(b"\r", data)
        attrs = (REPO / ".gitattributes").read_text(encoding="utf-8") if (REPO / ".gitattributes").exists() else ""
        self.assertIn(".githooks/* text eol=lf", attrs)


class ScopeTable(unittest.TestCase):
    def test_scope_from_paths_table(self):
        import skill_review_scope as s
        cases = [
            (["README.md"], set()),
            ([".claude/skills/_shared/x"], set()),
            ([".claude/skills/README.md"], set()),
            ([".claude/skills/a/SKILL.md"], {"a"}),
            ([".claude/review-history/skill-review/a/r.json"], {"a"}),
            ([".claude/skills/a/x", ".claude/skills/b/y"], {"a", "b"}),
            ([".claude/skills/review-skill/criteria/skill-quality.json"], "*"),
            ([".claude/skills/_shared/anthropic-principles/x.json"], "*"),
            ([".claude/skills/_shared/anthropic-best-practices.json"], "*"),
            ([".claude/review-history/skill-review/baseline-unreviewed.json"], "*"),
            ([".claude/skills/日本語/SKILL.md"], "*"),
            ([".githooks/pre-commit"], {"review-skill"}),
            ([".gitattributes"], {"review-skill"}),
            ([".claude/review-history/skill-review/README.md"], set()),
        ]
        for paths, want in cases:
            with self.subTest(paths=paths):
                self.assertEqual(s.scope_from_paths(paths), want)


class PushRangesTable(unittest.TestCase):
    def test_push_ranges_table(self):
        import skill_review_scope as s
        Z = "0" * 40
        known = {"r1"}
        cases = [
            ("refs/heads/main L1 refs/heads/main %s" % Z, [("L1", ["L1", "--not", "--remotes"])]),
            ("refs/heads/main L1 refs/heads/main r1", [("L1", ["r1..L1"])]),
            ("refs/heads/main L1 refs/heads/main r9", [("L1", ["L1", "--not", "--remotes"])]),
            ("(delete) %s refs/heads/gone r1" % Z, []),
            ("refs/tags/v1 T1 refs/tags/v1 %s" % Z, [("T1", ["T1", "--not", "--remotes"])]),
            ("(delete) %s refs/heads/gone r1" % ("0" * 64), []),  # SHA-256 のリポジトリの全 0（64 文字）も削除
            ("refs/heads/main L1 refs/heads/main %s" % ("0" * 64), [("L1", ["L1", "--not", "--remotes"])]),
        ]
        for line, want in cases:
            with self.subTest(line=line):
                self.assertEqual(s.push_ranges([line], lambda sha: sha in known), want)
        with self.assertRaises(ValueError):
            s.push_ranges(["broken line"], lambda sha: True)


class PreCommitMore(GitHookCase):
    def test_amend_and_heredoc_forms_are_checked(self):
        self.gate_exit(1)
        bash = shutil.which("bash")
        for i, form in enumerate(("git commit -q --amend --no-edit",
                                  "git commit -q -m \"$(cat <<'EOF'\nline\nEOF\n)\"")):
            with self.subTest(form=form):
                self.write(".claude/skills/alpha/SKILL.md", "変更 %d\n" % i)
                self.git("add", ".claude/skills/alpha/SKILL.md")
                r = run([bash, "-c", form], self.root)
                self.assertNotEqual(r.returncode, 0, form)
                self.assertIn("skill-review-githook", r.stderr)
                self.git("reset", "-q")

    def test_hook_unevaluable_on_git_failure(self):
        d = self.tmp / "fakebin"
        d.mkdir()
        real = shutil.which("git")
        fake = d / "fake_git.py"
        fake.write_text("import subprocess, sys\nif sys.argv[1:2] == ['diff'] and '--cached' in sys.argv:\n    sys.exit(1)\n"
                        "sys.exit(subprocess.call([%r] + sys.argv[1:]))\n" % real, encoding="utf-8")
        if os.name == "nt":
            (d / "git.cmd").write_text('@"%s" -S "%s" %%*\r\n' % (sys.executable, fake), encoding="utf-8")
        sh = d / "git"
        sh.write_text('#!/bin/sh\nexec "%s" -S "%s" "$@"\n' % (sys.executable.replace("\\", "/"), str(fake).replace("\\", "/")),
                      encoding="utf-8", newline="\n")
        sh.chmod(0o755)
        env = dict(os.environ, PATH=str(d) + os.pathsep + os.environ.get("PATH", ""))
        self.write(".claude/skills/alpha/SKILL.md", "変更\n")
        self.git("add", "-A")
        # git for Windows は hook を動かす時に自分の bin を PATH の先頭に足すので、本体を直接、偽の git の PATH で動かす
        body = self.root / ".claude" / "skills" / "review-skill" / "scripts" / "skill_review_githook.py"
        r = run([sys.executable, "-S", str(body), "--kind=pre-commit", "--root=%s" % self.root], self.root, env=env)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("評価不能", r.stderr)

    def test_hook_deadline_is_unevaluable(self):
        # gate の呼び出しの締め切り（SKILL_REVIEW_GITHOOK_TIMEOUT_SEC）を過ぎたら評価不能で止める（R4 の止める側）
        (self.root / "gate-sleep.txt").write_text("5", encoding="utf-8")
        self.write(".claude/skills/alpha/SKILL.md", "変更\n")
        self.git("add", "-A")
        env = dict(os.environ, SKILL_REVIEW_GITHOOK_TIMEOUT_SEC="1")
        r = self.commit(env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("評価不能", r.stderr)

    def test_head_body_is_required_when_head_exists(self):
        self.git("rm", "-q", "--cached", ".claude/skills/review-skill/scripts/skill_review_scope.py")
        self.git("commit", "-q", "--no-verify", "-m", "drop scope from head")
        self.git("add", ".claude/skills/review-skill/scripts/skill_review_scope.py")  # index にはある
        self.write(".claude/skills/alpha/SKILL.md", "変更\n")
        self.git("add", ".claude/skills/alpha/SKILL.md")
        r = self.commit()
        self.assertNotEqual(r.returncode, 0)  # HEAD があるのに HEAD に本体が無い → index に逃げず評価不能
        self.assertIn("評価不能", r.stderr)

    def test_githook_cleans_stale_tempdirs(self):
        import uuid
        base = Path(tempfile.gettempdir())
        tag = uuid.uuid4().hex[:8]
        old = base / ("skill-review-githook-old-%s" % tag)
        new = base / ("skill-review-githook-new-%s" % tag)
        for d in (old, new):
            d.mkdir(exist_ok=True)
        self.addCleanup(rmtree_force, new)
        self.addCleanup(rmtree_force, old)
        past = time.time() - 3 * 86400
        os.utime(old, (past, past))
        self.write(".claude/skills/alpha/SKILL.md", "変更\n")
        self.git("add", "-A")
        self.commit()
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())

    def test_mutant_pre_commit_judges_head_is_killed(self):
        """本体が --source=HEAD を渡す写しでは、試験が引数の違いで落ちる（=変異を殺す）。"""
        body = self.root / ".claude" / "skills" / "review-skill" / "scripts" / "skill_review_githook.py"
        t = body.read_text(encoding="utf-8")
        self.assertIn('"INDEX", deadline)', t)
        body.write_text(t.replace('"INDEX", deadline)', '"HEAD", deadline)'), encoding="utf-8", newline="\n")
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "mutant")
        self.write(".claude/skills/alpha/SKILL.md", "変更\n")
        self.git("add", ".claude/skills/alpha/SKILL.md")
        self.commit()
        self.assertNotIn("--source=INDEX", self.gate_calls()[0])  # 本物なら --source=INDEX

    def test_mutant_unevaluable_passes_is_killed(self):
        body = self.root / ".claude" / "skills" / "review-skill" / "scripts" / "skill_review_githook.py"
        t = body.read_text(encoding="utf-8")
        anchor = "        return 1\n    if bad:"
        self.assertIn(anchor, t)
        body.write_text(t.replace(anchor, "        return 0\n    if bad:", 1), encoding="utf-8", newline="\n")
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "mutant")
        self.gate_exit(3)
        self.write(".claude/skills/alpha/SKILL.md", "変更\n")
        self.git("add", ".claude/skills/alpha/SKILL.md")
        self.assertEqual(self.commit().returncode, 0)  # 変異体は通してしまう。本物は test_hook_unevaluable_blocks で止める


class FirstCommit(unittest.TestCase):
    def test_first_commit_without_head(self):
        tmp = Path(tempfile.mkdtemp(prefix="srg-test-githook-first-"))
        self.addCleanup(rmtree_force, tmp)
        run(["git", "init", "-q", "-b", "main"], tmp)
        for k, v in (("user.email", "t@example.invalid"), ("user.name", "t"), ("commit.gpgsign", "false")):
            run(["git", "config", k, v], tmp)
        (tmp / ".githooks").mkdir()
        for n in ("pre-commit", "pre-push"):
            shutil.copy2(REPO / ".githooks" / n, tmp / ".githooks" / n)
        dst = tmp / ".claude" / "skills" / "review-skill" / "scripts"
        dst.mkdir(parents=True)
        for n in BODY_FILES:
            shutil.copy2(SCRIPTS / n, dst / n)
        (dst / "skill_review_gate.py").write_text(FAKE_GATE, encoding="utf-8", newline="\n")
        (tmp / ".claude" / "skills" / "_shared" / "scripts").mkdir(parents=True)
        shutil.copy2(REPO / ".claude" / "skills" / "_shared" / "scripts" / "anthropic_catalog.py",
                     tmp / ".claude" / "skills" / "_shared" / "scripts")
        (tmp / ".claude" / "skills" / "alpha").mkdir(parents=True)
        (tmp / ".claude" / "skills" / "alpha" / "SKILL.md").write_text("x\n", encoding="utf-8")
        (tmp / ".gitignore").write_text("gate-args.txt\ngate-exit.txt\n", encoding="utf-8")
        (tmp / "gate-exit.txt").write_text("1", encoding="utf-8")
        run(["git", "config", "core.hooksPath", ".githooks"], tmp)
        run(["git", "add", "-A"], tmp)
        r = run(["git", "commit", "-q", "-m", "first"], tmp)
        self.assertNotEqual(r.returncode, 0)
        args = (tmp / "gate-args.txt").read_text(encoding="utf-8")
        self.assertIn("--source=INDEX", args)
        self.assertIn("--skills=alpha,review-skill ", args + " ")  # HEAD の無い時は index の全ファイルで範囲を決める


class PrePushMore(GitHookCase):
    def push(self, *args):
        return self.git("push", "-q", *args, check=False)

    def test_pre_push_judges_each_line_by_its_sha(self):
        self.write(".claude/skills/alpha/SKILL.md", "変更\n")
        self.git("commit", "-q", "--no-verify", "-am", "a")
        self.git("branch", "other")
        self.write(".claude/skills/beta/SKILL.md", "変更\n")
        self.git("commit", "-q", "--no-verify", "-am", "b")
        self.push("origin", "main", "other")
        sources = sorted(a.split("--source=")[1].split(" ")[0] for a in self.gate_calls())
        want = sorted([self.git("rev-parse", "main").stdout.strip(), self.git("rev-parse", "other").stdout.strip()])
        self.assertEqual(sources, want)  # 行ごとに、その行の local sha で判定する

    def test_pre_push_merge_commit_includes_merged_skills(self):
        # merge の commit の中でだけ skill を変える（両方の親に無い変更）。-m が無い git log は merge の差分を出さないので見落とす
        self.git("checkout", "-q", "-b", "side")
        self.write("README.md", "side\n")
        self.git("commit", "-q", "--no-verify", "-am", "side")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "--no-commit", "side")
        self.write(".claude/skills/beta/SKILL.md", "merge の中でだけの変更\n")
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "merge")
        r = self.push("origin", "main")
        self.assertEqual(r.returncode, 0, r.stderr)
        skills = self.gate_calls()[0].split("--skills=")[1].split(" ")[0].split(",")
        self.assertIn("beta", skills)

    def test_pre_push_without_remotes_uses_all_history(self):
        self.git("remote", "remove", "origin")
        other = self.tmp / "other.git"
        run(["git", "init", "-q", "--bare", str(other)], self.tmp)
        self.push(str(other), "main")
        skills = self.gate_calls()[0].split("--skills=")[1].split(" ")[0].split(",")
        self.assertTrue({"alpha", "beta", "review-skill"} <= set(skills), skills)  # base の commit の skill も範囲（全履歴）


class WithoutPython(GitHookCase):
    def no_python_env(self):
        git_dir = Path(shutil.which("git")).resolve().parent
        if os.name == "nt":
            git_root = git_dir.parent  # C:/Program Files/Git（cmd・mingw64/bin のどちらから見ても 1 つ上）
            if not (git_root / "usr" / "bin").is_dir():
                git_root = git_root.parent
            dirs = [git_dir, git_root / "usr" / "bin"]
        else:
            dirs = [git_dir, Path("/usr/bin"), Path("/bin")]  # python3 が /usr/bin にある環境では使えない（下で skip）
        env = dict(os.environ, PATH=os.pathsep.join(str(d) for d in dirs))
        if any(shutil.which(c, path=env["PATH"]) for c in ("python3", "python", "py")):
            self.skipTest("python を PATH から外せない環境")
        return env

    def test_hook_without_python(self):
        env = self.no_python_env()
        self.write("README.md", "変更\n")
        self.git("add", "README.md")
        self.assertEqual(self.commit(env=env).returncode, 0)
        for rel in (".claude/skills/alpha/日本語.md", ".claude/skills/_shared/x.md"):
            with self.subTest(rel=rel):
                self.write(rel, "変更\n")
                self.git("add", rel)
                r = self.commit(env=env)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("python が無い", r.stderr)
                self.git("reset", "-q")

    def test_without_python_large_change_list_still_blocks(self):
        # 変更のパスの一覧が pipe の容量（約 64KB）を超えても黙って通らないこと（SIGPIPE で素通りした不具合の回帰）
        for i in range(1500):
            self.write("docs/%04d-%s.md" % (i, "x" * 40), "x\n")
        self.write(".claude/skills/alpha/SKILL.md", "変更\n")
        self.git("add", "-A")
        r = self.commit(env=self.no_python_env())
        self.assertNotEqual(r.returncode, 0)

    def test_pre_push_without_python(self):
        env = self.no_python_env()
        self.write(".claude/skills/alpha/SKILL.md", "変更\n")
        self.git("commit", "-q", "--no-verify", "-am", "a")
        r = self.git("push", "-q", "origin", "main", env=env, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("python が無い", r.stderr)


class RealGate(unittest.TestCase):
    """本物の gate で、確定する内容と記録で判定することを確かめる（R1 の受け入れ）。"""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS / "tests"))
        import helpers as h
        self.h = h
        self.tmp = Path(tempfile.mkdtemp(prefix="srg-test-githook-real-"))
        self.addCleanup(rmtree_force, self.tmp)
        self.remote = self.tmp / "remote.git"
        run(["git", "init", "-q", "--bare", str(self.remote)], self.tmp)
        self.root = h.make_repo(self.tmp / "work", skills=("alpha", "beta"), git=True)
        (self.root / ".githooks").mkdir()
        for n in ("pre-commit", "pre-push"):
            shutil.copy2(REPO / ".githooks" / n, self.root / ".githooks" / n)
        dst = self.root / ".claude" / "skills" / "review-skill" / "scripts"
        dst.mkdir(parents=True, exist_ok=True)
        for n in BODY_FILES:
            shutil.copy2(SCRIPTS / n, dst / n)
        shared = self.root / ".claude" / "skills" / "_shared" / "scripts"
        shared.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / ".claude" / "skills" / "_shared" / "scripts" / "anthropic_catalog.py", shared)
        h.pass_records(self.root)
        h.git(self.root, "add", "-A")
        h.git(self.root, "update-index", "--chmod=+x", ".githooks/pre-commit", ".githooks/pre-push")
        h.git(self.root, "commit", "-q", "--no-verify", "-m", "base")
        h.git(self.root, "remote", "add", "origin", str(self.remote))
        h.git(self.root, "push", "-q", "--no-verify", "-u", "origin", "HEAD")
        h.git(self.root, "config", "core.hooksPath", ".githooks")

    def skill(self, name):
        return self.root / ".claude" / "skills" / name / "SKILL.md"

    def test_pre_commit_blocks_unreviewed_staged_content(self):
        self.skill("alpha").write_text("未レビュー\n", encoding="utf-8")
        self.h.git(self.root, "add", "-A")
        r = run(["git", "commit", "-q", "-m", "x"], self.root)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("NEEDS_REVIEW: alpha", r.stderr)

    def test_pre_commit_passes_reviewed_skill_with_other_unreviewed_worktree(self):
        self.skill("beta").write_text("別の session の未レビューの編集\n", encoding="utf-8")
        self.skill("alpha").write_text("レビュー済みの変更\n", encoding="utf-8")
        self.h.write_record(self.root, "alpha")
        self.h.git(self.root, "add", ".claude/skills/alpha", ".claude/review-history")
        r = run(["git", "commit", "-q", "-m", "x"], self.root)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_pre_push_annotated_tag_with_follow_tags(self):
        self.skill("alpha").write_text("レビュー済みの変更\n", encoding="utf-8")
        self.h.write_record(self.root, "alpha")
        self.h.git(self.root, "add", "-A")
        self.h.git(self.root, "commit", "-q", "--no-verify", "-m", "a")
        self.h.git(self.root, "tag", "-a", "v1", "-m", "t")
        r = run(["git", "push", "-q", "--follow-tags", "origin", "HEAD"], self.root)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_pre_push_passes_when_same_skill_edited_uncommitted(self):
        self.skill("alpha").write_text("レビュー済みの変更\n", encoding="utf-8")
        self.h.write_record(self.root, "alpha")
        self.h.git(self.root, "add", "-A")
        self.h.git(self.root, "commit", "-q", "--no-verify", "-m", "a")
        self.skill("alpha").write_text("未 commit の別の編集\n", encoding="utf-8")
        r = run(["git", "push", "-q", "origin", "HEAD"], self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        # 止める側: 記録の無い変更を commit して push すると止まる（送る commit の内容で判定）
        self.h.git(self.root, "add", "-A")
        self.h.git(self.root, "commit", "-q", "--no-verify", "-m", "unreviewed")
        r = run(["git", "push", "-q", "origin", "HEAD"], self.root)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("NEEDS_REVIEW: alpha", r.stderr)

if __name__ == "__main__":
    unittest.main()
