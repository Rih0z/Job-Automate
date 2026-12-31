"""skill_review_gate.py の `--skills` `--source` `--githooks-status` の試験（CR-91・設計 2026-11-29-skill-review-gate-own-share.md のテスト戦略 A 節）。

被試験物が新しい引数を持たない間は、argparse の誤り（exit 2）や期待と違う終了コードで落ちる = Red。
"""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import helpers as h
sys.path.insert(0, str(h.GATE.parent))  # 変異体の置き場（SKILL_REVIEW_SCRIPTS_DIR）も指せる
from helpers import RepoTestCase

REVIEWED = "---\nname: alpha\ndescription: 試験用 skill\n---\n本文\n"
UNREVIEWED = "---\nname: alpha\ndescription: 試験用 skill\n---\n未レビューの変更\n"


def src_args(skills, source="INDEX"):
    return ["--strict", "--skills=%s" % skills, "--source=%s" % source]


class SourceTestCase(RepoTestCase):
    def fresh_repo(self, skills=("alpha", "beta")):
        """全 skill に PASS の記録を置いて commit した git の偽 repo。"""
        repo = self.mk(skills, git=True)
        h.pass_records(repo)
        h.git_commit_all(repo, "records")
        return repo

    def alpha_skill_md(self, repo):
        return Path(repo) / h.SKILLS_REL / "alpha" / "SKILL.md"

    def gate(self, repo, *args, env=None):
        return h.run_gate(repo, *args, env=env)


class ArgumentRules(SourceTestCase):
    def test_skills_and_source_must_come_together(self):
        repo = self.fresh_repo()
        for args in (["--strict", "--skills=alpha"],
                     ["--strict", "--source=INDEX"],
                     ["--skills=alpha", "--source=INDEX"],
                     src_args("alpha") + ["--all"],
                     src_args("alpha") + ["--json"],
                     ["--hash", "alpha", "--skills=alpha", "--source=INDEX"],
                     ["--verify-ledger"] + src_args("alpha"),
                     ["--githooks-status"] + src_args("alpha")):
            with self.subTest(args=args):
                self.assertEqual(self.gate(repo, *args).code, 2)

    def test_skills_names_validated_trimmed_deduplicated(self):
        repo = self.fresh_repo()
        r = self.gate(repo, *src_args(" alpha , alpha ,beta"))
        self.assertEqual(r.code, 0, r)
        self.assertEqual(self.gate(repo, *src_args("../x")).code, 2)
        self.assertEqual(self.gate(repo, *src_args("alpha,*")).code, 2)

    def test_source_bad_rev_is_input_error(self):
        repo = self.fresh_repo()
        self.assertEqual(self.gate(repo, *src_args("alpha", source="no-such-rev")).code, 2)
        self.assertEqual(self.gate(repo, *src_args("alpha", source="-x")).code, 2)


class JudgesConfirmedContent(SourceTestCase):
    def test_source_index_judges_staged_content(self):
        repo = self.fresh_repo()
        p = self.alpha_skill_md(repo)
        p.write_text(UNREVIEWED, encoding="utf-8", newline="\n")
        h.git(repo, "add", str(p))
        p.write_text(REVIEWED, encoding="utf-8", newline="\n")  # 作業ツリーは PASS 済みの内容
        r = self.gate(repo, *src_args("alpha"))
        self.assertEqual(r.code, 1, r)
        self.assertIn("NEEDS_REVIEW: alpha", r.out)
        h.git(repo, "add", str(p))  # 戻した内容を stage
        p.write_text(UNREVIEWED, encoding="utf-8", newline="\n")  # 作業ツリーは未レビュー
        self.assertEqual(self.gate(repo, *src_args("alpha")).code, 0)

    def test_only_named_skills_are_judged(self):
        repo = self.fresh_repo()
        beta = Path(repo) / h.SKILLS_REL / "beta" / "SKILL.md"
        beta.write_text(beta.read_text(encoding="utf-8") + "未レビュー\n", encoding="utf-8", newline="\n")
        h.git(repo, "add", str(beta))
        self.assertEqual(self.gate(repo, *src_args("alpha")).code, 0)  # 範囲の外の beta が未レビューでも、alpha だけを判定する
        r = self.gate(repo, *src_args("beta"))
        self.assertEqual(r.code, 1)
        self.assertIn("NEEDS_REVIEW: beta", r.out)

    def test_source_index_hash_matches_worktree_review_with_crlf(self):
        repo = self.mk(("alpha",), git=True)
        h.git(repo, "config", "core.autocrlf", "true")
        p = self.alpha_skill_md(repo)
        p.write_bytes(REVIEWED.replace("\n", "\r\n").encode("utf-8"))
        h.pass_records(repo)  # 作業ツリー（CRLF）の hash で記録
        h.git_commit_all(repo, "crlf")
        self.assertEqual(self.gate(repo, *src_args("alpha")).code, 0)

    def test_source_index_ignores_untracked_files(self):
        repo = self.fresh_repo()
        p = self.alpha_skill_md(repo)
        p.write_text(UNREVIEWED, encoding="utf-8", newline="\n")
        h.git(repo, "add", str(p))
        extra = Path(repo) / h.SKILLS_REL / "alpha" / "untracked.md"
        extra.write_text("未追跡\n", encoding="utf-8", newline="\n")
        h.write_record(repo, "alpha")  # 未追跡のファイルを含む作業ツリーの hash で記録
        h.git(repo, "add", str(Path(repo) / h.HISTORY_REL / "alpha"))
        self.assertEqual(self.gate(repo, *src_args("alpha")).code, 1)
        h.git(repo, "add", str(extra))
        self.assertEqual(self.gate(repo, *src_args("alpha")).code, 0)

    def test_source_index_ignores_assume_unchanged(self):
        repo = self.fresh_repo()
        p = self.alpha_skill_md(repo)
        p.write_text(UNREVIEWED, encoding="utf-8", newline="\n")
        h.git(repo, "add", str(p))
        h.git(repo, "update-index", "--assume-unchanged", str(p))
        p.write_text(REVIEWED, encoding="utf-8", newline="\n")
        self.assertEqual(self.gate(repo, *src_args("alpha")).code, 1)

    def test_source_reads_records_from_source(self):
        repo = self.mk(("alpha",), git=True)
        h.pass_records(repo)  # 記録は作業ツリーにだけある
        self.assertEqual(self.gate(repo, *src_args("alpha")).code, 1)
        h.git(repo, "add", "-A")
        self.assertEqual(self.gate(repo, *src_args("alpha")).code, 0)

    def test_source_rev_uses_commit_content(self):
        repo = self.fresh_repo()
        sha = h.git(repo, "rev-parse", "HEAD").out.strip()
        self.alpha_skill_md(repo).write_text(UNREVIEWED, encoding="utf-8", newline="\n")
        r = self.gate(repo, *src_args("alpha", source=sha))  # 作業ツリーが未レビューでも、commit の内容（記録つき）で通る
        self.assertEqual(r.code, 0, r)
        self.assertNotIn("WARN: skill が SRC に無い", r.out)  # skill を読めた上での通過（中身を読まずに通す経路でない）
        self.assertIn("PASS=1", r.out)
        h.git(repo, "add", "-A")
        h.git(repo, "commit", "-q", "-m", "unreviewed")  # 未レビューの内容を commit した rev は止める
        bad = h.git(repo, "rev-parse", "HEAD").out.strip()
        r = self.gate(repo, *src_args("alpha", source=bad))
        self.assertEqual(r.code, 1, r)
        self.assertIn("NEEDS_REVIEW: alpha", r.out)

    def test_source_reads_criteria_from_source(self):
        repo = self.fresh_repo()
        crit = Path(repo) / h.CRITERIA_REL
        crit.write_text(crit.read_text(encoding="utf-8") + "\n", encoding="utf-8", newline="\n")  # commit していない変更
        self.assertEqual(self.gate(repo, *src_args("alpha")).code, 0)

    def test_source_requires_skill_md(self):
        repo = self.fresh_repo()
        h.git(repo, "rm", "-q", str(self.alpha_skill_md(repo)))
        r = self.gate(repo, *src_args("alpha"))
        self.assertEqual(r.code, 0, r)
        self.assertIn("WARN: skill が SRC に無い: alpha", r.out)

    def test_source_all_skills_star(self):
        repo = self.fresh_repo()
        beta = Path(repo) / h.SKILLS_REL / "beta" / "SKILL.md"
        beta.write_text(beta.read_text(encoding="utf-8") + "未レビュー\n", encoding="utf-8", newline="\n")
        h.git(repo, "add", str(beta))
        r = self.gate(repo, *src_args("*"))
        self.assertEqual(r.code, 1)
        self.assertIn("NEEDS_REVIEW: beta", r.out)

    def test_source_intent_to_add_excluded(self):
        repo = self.fresh_repo()
        new = Path(repo) / h.SKILLS_REL / "alpha" / "new.md"
        new.write_text("まだ add していない\n", encoding="utf-8", newline="\n")
        h.git(repo, "add", "-N", str(new))
        new.unlink()
        self.assertEqual(self.gate(repo, *src_args("alpha")).code, 0)


class Failures(SourceTestCase):
    def fake_git_env(self, fail_on):
        d = Path(tempfile.mkdtemp(prefix="srg-test-fakegit-"))
        self.addCleanup(shutil.rmtree, d, True)
        real = shutil.which("git")
        fake = d / "fake_git.py"
        fake.write_text("import subprocess, sys\nif %r in sys.argv[1:]:\n    sys.exit(1)\n"
                        "sys.exit(subprocess.call([%r] + sys.argv[1:]))\n" % (fail_on, real), encoding="utf-8")
        if os.name == "nt":
            (d / "git.cmd").write_text('@"%s" "%s" %%*\r\n' % (sys.executable, fake), encoding="utf-8")
        else:
            sh = d / "git"
            sh.write_text('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, fake), encoding="utf-8")
            sh.chmod(0o755)
        return dict(os.environ, PATH=str(d) + os.pathsep + os.environ.get("PATH", ""))

    def test_source_git_failure_is_unevaluable(self):
        repo = self.fresh_repo()
        for sub in ("ls-files", "--batch"):
            with self.subTest(sub=sub):
                r = self.gate(repo, *src_args("alpha"), env=self.fake_git_env(sub))
                self.assertEqual(r.code, 3, r)

    def test_source_path_containment(self):
        repo = self.fresh_repo()
        blob = h.run_proc(["git", "-C", str(repo), "hash-object", "-w", "--stdin"], input_text="x\n").out.strip()
        h.git(repo, "-c", "core.protectNTFS=false", "update-index", "--add", "--cacheinfo", "100644,%s,.claude/skills/alpha/CON.md" % blob)
        self.assertEqual(self.gate(repo, *src_args("alpha")).code, 3)

class GithooksStatus(SourceTestCase):
    def install(self, repo):
        hooks = Path(repo) / ".githooks"
        hooks.mkdir()
        for n in ("pre-commit", "pre-push"):
            (hooks / n).write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8", newline="\n")
        scripts = Path(repo) / h.SKILLS_REL / "review-skill" / "scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        for n in ("skill_review_githook.py", "skill_review_scope.py", "skill_review_source.py", "skill_review_gate.py",
                  "skill_review_lib.py"):
            (scripts / n).write_text("# 試験用\n", encoding="utf-8", newline="\n")
        cat = Path(repo) / h.SKILLS_REL / "_shared" / "scripts"
        cat.mkdir(parents=True, exist_ok=True)
        (cat / "anthropic_catalog.py").write_text("# 試験用\n", encoding="utf-8", newline="\n")
        h.git(repo, "add", "-A")
        for n in ("pre-commit", "pre-push"):
            h.git(repo, "update-index", "--chmod=+x", ".githooks/" + n)
        h.git(repo, "commit", "-q", "-m", "hooks")
        h.git(repo, "config", "core.hooksPath", ".githooks")

    def test_githooks_status(self):
        repo = self.fresh_repo()
        self.assertEqual(self.gate(repo, "--githooks-status").code, 1)
        self.install(repo)
        self.assertEqual(self.gate(repo, "--githooks-status").code, 0)
        (Path(repo) / ".githooks" / "pre-push").write_text("#!/usr/bin/env bash\nexit 0 # 変更\n", encoding="utf-8")
        self.assertEqual(self.gate(repo, "--githooks-status").code, 1)
        self.assertEqual(self.gate(repo, "--githooks-status", "--all").code, 2)

    def test_githooks_status_unknown_outside_git(self):
        repo = self.mk(("alpha",), git=False)
        self.assertEqual(self.gate(repo, "--githooks-status").code, 3)

    def test_githooks_status_variants(self):
        repo = self.fresh_repo()
        self.install(repo)
        h.git(repo, "update-index", "--chmod=-x", ".githooks/pre-commit")
        h.git(repo, "commit", "-q", "-m", "644")
        self.assertEqual(self.gate(repo, "--githooks-status").code, 1)  # 100644
        h.git(repo, "update-index", "--chmod=+x", ".githooks/pre-commit")
        h.git(repo, "rm", "-q", "--cached", ".claude/skills/review-skill/scripts/skill_review_source.py")
        h.git(repo, "commit", "-q", "-m", "body gone")
        self.assertEqual(self.gate(repo, "--githooks-status").code, 1)  # HEAD に本体が無い
        h.git(repo, "reset", "-q", "--hard", "HEAD~2")  # install した直後（有効 = 0）に戻し、入口だけを消す
        self.assertEqual(self.gate(repo, "--githooks-status").code, 0)
        (Path(repo) / ".githooks" / "pre-commit").unlink()
        self.assertEqual(self.gate(repo, "--githooks-status").code, 1)  # 作業ツリーで消す

    def test_githooks_status_no_head_is_unknown(self):
        repo = self.mk(("alpha",), git=False)
        h.git_init(repo)
        h.git(repo, "config", "core.hooksPath", ".githooks")
        self.assertEqual(self.gate(repo, "--githooks-status").code, 3)


class MoreSource(SourceTestCase):
    def test_source_catalog_missing_or_unreadable(self):
        repo = self.fresh_repo()
        r = self.gate(repo, *src_args("alpha"))  # カタログのディレクトリが無い: WARN なし、principles の無い記録は PASS
        self.assertEqual(r.code, 0, r)
        self.assertNotIn("原則カタログ", r.out)
        cat = Path(repo) / h.SKILLS_REL / "_shared" / "anthropic-principles"
        cat.mkdir(parents=True)
        (cat / "index.json").write_text("{壊れた", encoding="utf-8")
        h.git(repo, "add", "-A")
        r = self.gate(repo, *src_args("alpha"))  # 壊れている: WARN を出し、principles の無い記録は PASS のまま
        self.assertEqual(r.code, 0, r)
        self.assertIn("WARN: 公式原則カタログを確認できない", r.out)

    def test_source_size_limits(self):
        import skill_review_source as s
        repo = self.fresh_repo()
        big = Path(repo) / h.SKILLS_REL / "alpha" / "big.bin"
        big.write_bytes(b"x" * s.MAX_BLOB)  # 上限ちょうどは書き出せる（判定は記録と合わず STALE で 1）
        h.git(repo, "add", "-A")
        self.assertEqual(self.gate(repo, *src_args("alpha")).code, 1)
        big.write_bytes(b"x" * (s.MAX_BLOB + 1))  # 上限を 1 バイト超える → 評価不能
        h.git(repo, "add", "-A")
        self.assertEqual(self.gate(repo, *src_args("alpha")).code, 3)

    def test_source_skips_symlink_and_gitlink(self):
        repo = self.fresh_repo()
        blob = h.run_proc(["git", "-C", str(repo), "hash-object", "-w", "--stdin"], input_text="target").out.strip()
        head = h.git(repo, "rev-parse", "HEAD").out.strip()
        h.git(repo, "update-index", "--add", "--cacheinfo", "120000,%s,.claude/skills/alpha/link" % blob)
        h.git(repo, "update-index", "--add", "--cacheinfo", "160000,%s,.claude/skills/alpha/sub" % head)
        self.assertEqual(self.gate(repo, *src_args("alpha")).code, 0)

    def test_source_tempdir_is_removed(self):
        repo = self.fresh_repo()
        tmp = Path(tempfile.mkdtemp(prefix="srg-test-tmpdir-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        env = dict(os.environ, TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp))
        self.assertEqual(self.gate(repo, *src_args("alpha"), env=env).code, 0)
        self.assertEqual(list(tmp.iterdir()), [])

    def test_repo_root_argument_wins_over_env(self):
        repo = self.fresh_repo()
        other = h.make_repo(self.tmp / "other", skills=("alpha",), git=True)  # 記録の無い別のリポジトリ
        env = dict(os.environ, SKILL_REVIEW_REPO_ROOT=str(other), CLAUDE_PROJECT_DIR=str(other))
        self.assertEqual(self.gate(repo, *src_args("alpha"), env=env).code, 0)

    def test_source_path_containment_variants(self):
        import skill_review_source as s
        for rel in ("a/../x", "a\\x", "a:x", "a/CON.md", "a/nul.txt", "a//x", "/a/x", "x" * (s.MAX_REL + 1)):
            with self.subTest(rel=rel):
                with self.assertRaises(s.Unevaluable):
                    s._check_rel(rel)
        s._check_rel("x" * s.MAX_REL)

    def test_source_case_collision_is_unevaluable(self):
        repo = self.fresh_repo()
        blob = h.run_proc(["git", "-C", str(repo), "hash-object", "-w", "--stdin"], input_text="x").out.strip()
        for name in ("Doc.md", "doc.md"):
            h.git(repo, "-c", "core.ignorecase=false", "update-index", "--add", "--cacheinfo",
                  "100644,%s,.claude/skills/alpha/%s" % (blob, name))
        self.assertEqual(self.gate(repo, *src_args("alpha")).code, 3)

    def test_source_output_hides_tempdir_in_oserror_text(self):
        repo = self.fresh_repo()
        h.git(repo, "rm", "-q", "--cached", str(Path(repo) / h.CRITERIA_REL))  # criteria が SRC に無い → WARN に OSError の文面
        tmp = tempfile.gettempdir()
        r = self.gate(repo, *src_args("alpha"))
        self.assertIn("WARN: criteria", r.out)  # パスを含みうる WARN が実際に出る場面である
        text = r.out + r.err
        for form in {tmp, os.path.realpath(tmp)}:
            for f in (form, form.replace("\\", "\\\\"), form.replace("\\", "/")):
                self.assertNotIn(f, text)
        self.assertNotIn("skill-review-githook-", text)

    def test_source_annotated_tag_is_peeled(self):
        repo = self.fresh_repo()
        h.git(repo, "tag", "-a", "v1", "-m", "t")
        tag = h.git(repo, "rev-parse", "v1").out.strip()
        r = self.gate(repo, *src_args("alpha", source=tag))
        self.assertEqual(r.code, 0, r)
        self.assertNotIn("WARN: skill が SRC に無い", r.out)
        self.assertIn("PASS=1", r.out)

    def test_source_file_count_and_abs_path_limits(self):
        import skill_review_source as s
        repo = self.fresh_repo()
        old_files, old_abs = s.MAX_FILES, s.MAX_ABS
        try:
            tmp = s.export(repo, "INDEX", {"alpha"})
            n = sum(len(fs) for _, _, fs in os.walk(tmp))
            shutil.rmtree(tmp, ignore_errors=True)
            s.MAX_FILES = n  # ちょうど上限 → 書き出せる
            shutil.rmtree(s.export(repo, "INDEX", {"alpha"}), ignore_errors=True)
            s.MAX_FILES = n - 1  # 上限を 1 超える → 評価不能
            with self.assertRaises(s.Unevaluable):
                s.export(repo, "INDEX", {"alpha"})
            s.MAX_FILES = old_files
            s.MAX_ABS = 10  # 書き出し先の絶対パスの上限を超える → 評価不能
            with self.assertRaises(s.Unevaluable):
                s.export(repo, "INDEX", {"alpha"})
        finally:
            s.MAX_FILES, s.MAX_ABS = old_files, old_abs

    def test_git_timeout_is_unevaluable(self):
        import subprocess as sp
        from unittest import mock
        import skill_review_source as s
        repo = self.fresh_repo()
        with mock.patch.object(s.subprocess, "run", side_effect=sp.TimeoutExpired(cmd="git", timeout=60)):
            with self.assertRaises(s.Unevaluable):
                s.export(repo, "INDEX", {"alpha"})


class MutantRecordsFromWorktree(SourceTestCase):
    def test_mutant_records_from_worktree_is_killed(self):
        """SRC の記録の代わりに作業ツリーの記録を読む写しの gate では、記録を stage していない commit が通ってしまう（=変異を殺す）。"""
        tmp = Path(tempfile.mkdtemp(prefix="srg-test-mutant-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        dst = tmp / ".claude" / "skills" / "review-skill" / "scripts"
        dst.mkdir(parents=True)
        for n in ("skill_review_gate.py", "skill_review_lib.py", "skill_review_source.py", "skill_review_scope.py"):
            shutil.copy2(h.SCRIPTS / n, dst / n)
        shared = tmp / ".claude" / "skills" / "_shared" / "scripts"
        shared.mkdir(parents=True)
        shutil.copy2(h.SCRIPTS.parents[1] / "_shared" / "scripts" / "anthropic_catalog.py", shared)
        gate_py = dst / "skill_review_gate.py"
        t = gate_py.read_text(encoding="utf-8")
        anchor = "        tmp = src.export(root, source, names)\n"
        self.assertIn(anchor, t)
        t = t.replace(anchor, anchor + "        shutil.copytree(str(Path(root) / lib.HISTORY_REL), str(Path(tmp) / lib.HISTORY_REL), dirs_exist_ok=True)\n", 1)
        gate_py.write_text(t, encoding="utf-8")
        repo = self.mk(("alpha",), git=True)
        h.pass_records(repo)  # 記録は作業ツリーにだけある
        self.assertEqual(self.gate(repo, *src_args("alpha")).code, 1)  # 本物は止める
        mutant = h.run_proc([sys.executable, "-S", str(gate_py), "--repo-root", str(repo)] + src_args("alpha"))
        self.assertEqual(mutant.code, 0, "変異体（作業ツリーの記録を読む）は通してしまう。同じ場面で本物が止めるので、この試験は変異を殺す")


class UnreadableRecordAtEveryEntry(SourceTestCase):
    def test_every_entry_prints_the_same_line_for_an_unreadable_record(self):
        repo = self.mk(("alpha",), git=True)
        h.pass_records(repo, reviewed_at="2026-10-10T00:00:00Z")
        failed = h.write_record(repo, "alpha", reviewed_at="2026-10-18T00:00:00Z", result=h.make_result("FAIL"))
        failed.write_bytes(b"{")
        h.git_commit_all(repo, "a broken record")
        word = "alpha%s UNREVIEWED（読めない記録:" + failed.name + "）"
        for args in (["--strict"], src_args("alpha"), src_args("alpha", "HEAD"), src_args("*", "HEAD")):
            with self.subTest(args=args):
                r = self.gate(repo, *args)
                self.assertEqual(r.code, 1, r)
                self.assertEqual([x for x in r.out.splitlines() if x.startswith("NEEDS_REVIEW: ")], ["NEEDS_REVIEW: " + word % ""])
        with self.subTest(args="--all"):
            self.assertIn(word % ":", self.gate(repo, "--all").out.splitlines())

    def test_a_record_without_a_well_formed_content_hash_is_unreadable(self):
        import skill_review_lib as lib
        good = "0123456789abcdef" * 4
        bad = {"target が無い": {}, "target が null": {"target": None}, "target が文字列": {"target": good}, "target が配列": {"target": [good]},
               "hash が無い": {"target": {}}, "hash が null": {"target": {"content_hash": None}}, "hash が数": {"target": {"content_hash": 1}},
               "hash が配列": {"target": {"content_hash": [good]}}, "hash が空": {"target": {"content_hash": ""}},
               "63 桁": {"target": {"content_hash": good[:-1]}}, "65 桁": {"target": {"content_hash": good + "0"}},
               "末尾に改行": {"target": {"content_hash": good + "\n"}},
               "大文字": {"target": {"content_hash": good.upper()}}, "16 進でない": {"target": {"content_hash": good[:-1] + "g"}}}
        for n, (label, record) in enumerate(bad.items()):
            with self.subTest(record=label):
                h.write_json(self.tmp / str(n) / h.HISTORY_REL / "alpha" / "bad.json", record)
                h.write_json(self.tmp / str(n) / h.HISTORY_REL / "alpha" / "good.json", {"target": {"content_hash": good}})
                readable, unreadable = lib.load_records(self.tmp / str(n), "alpha")
                self.assertEqual(([name for name, _ in readable], unreadable), (["good.json"], ["bad.json"]))

    def test_record_names_are_made_printable_as_one_word(self):
        import skill_review_lib as lib
        self.assertEqual(lib.printable_name("a b\tc\u3000d\ne\x1bf\udcffg採点.json"), "a_b_c_d_e_f_g採点.json")


if __name__ == "__main__":
    unittest.main()
