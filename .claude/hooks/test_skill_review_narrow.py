"""skill_review_narrow.plain_git（許可の形の照合。純粋な関数）と、narrow の時間切れの単体の試験（CR-91・設計 2026-12-02-pretooluse-own-share.md のテスト戦略 A）。

実行: python .claude/hooks/test_skill_review_narrow.py
"""
import os
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import skill_review_narrow as n  # noqa: E402


class PlainGit(unittest.TestCase):
    def kind(self, cmd):
        r = n.plain_git(cmd)
        self.assertIsInstance(r, tuple, cmd)
        self.assertEqual(len(r), 2, cmd)
        return r

    def assert_commit(self, cmd):
        self.assertEqual(self.kind(cmd), ("commit", []), cmd)

    def assert_none(self, cmd):
        k, reason = self.kind(cmd)
        self.assertIsNone(k, cmd)
        self.assertIsInstance(reason, str, cmd)
        self.assertTrue(reason, cmd)

    def test_accepts_plain_commit_forms(self):
        for cmd in ("git commit -m 'x'", 'git commit -m "x y"', "git commit -q -m 'a' -m 'b'",
                    "git commit --message='a b'", "git commit --message 'a'", "git commit",
                    "git commit -m 'line1\nline2'", "git commit -m 'Co-Authored-By: A <a@example.invalid>'",
                    'git commit -m "a <b>"', "git commit -m 'a\\b\"c$d'", "git commit -m '日本語'",
                    "git commit -m -x", "  git commit -m 'x'  ", "git commit --quiet -m x"):
            with self.subTest(cmd=cmd):
                self.assert_commit(cmd)

    def test_accepts_plain_push_forms(self):
        for cmd, pos in (("git push", []), ("git push -q", []), ("git push origin", ["origin"]),
                         ("git push -u origin main", ["origin", "main"]), ("git push origin feature/x", ["origin", "feature/x"]),
                         ("git push --set-upstream origin main", ["origin", "main"]), ("git push --quiet", [])):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.kind(cmd), ("push", pos))

    def test_rejects_shell_expansion_forms(self):
        for cmd in ('git commit -m "$(git add -A; echo m)"', 'git commit -m "$X"', "git commit -m x$(id)",
                    'git commit -m "`id`"', "git commit -F - <<'EOF'\nm\nEOF", "git commit -m x#;git push",
                    "git commit -m {a,b}", "git commit -m ~", "git commit -m a\\ b", 'git commit -m "a\\"b"',
                    'git commit -m "a!b"', "git commit -m x*", "git commit -m x,y", "git commit -m a^b",
                    "git commit -m x?", "git commit -m [x]", "git commit -m %x", "git commit -m +x"):
            with self.subTest(cmd=cmd):
                self.assert_none(cmd)

    def test_rejects_compound_forms(self):
        for cmd in ("git add -A && git commit -m x", "git add -A; git commit -m x", "git commit -m x | cat",
                    "(git commit -m x)", "git commit -m x\ngit push", "git commit -m x\r", "cd a && git commit -m x",
                    "git commit -m 'x' > f", "git commit -m x &"):
            with self.subTest(cmd=cmd):
                self.assert_none(cmd)

    def test_rejects_staging_and_scope_changing_options(self):
        for opts in ("-a", "-am x", "--all", "-i x", "-o x", "--only x", "--amend", "--amend --no-edit", "-F f",
                     "--no-verify", "-mfoo", "-m", "-m x README.md", "-m x -- .claude", "-n -m x", "-v -m x"):
            cmd = "git commit " + opts
            with self.subTest(cmd=cmd):
                self.assert_none(cmd)

    def test_rejects_global_options_and_prefixes(self):
        for cmd in ("git -C . commit -m x", "git -c a=b commit -m x", "git --git-dir=x push", "GIT_DIR=x git push",
                    "/usr/bin/git push", '"git" push', "git.exe push", "env git push", 'git "push"', "'git' commit -m x",
                    "git status", "git commit-tree x", "gitx push"):
            with self.subTest(cmd=cmd):
                self.assert_none(cmd)

    def test_rejects_push_variants(self):
        for cmd in ("git push --force", "git push -f", "git push --all", "git push --tags", "git push --mirror",
                    "git push origin a:b", "git push origin +main", "git push origin main other", "git push --delete origin x",
                    "git push origin HEAD~1", "git push --no-verify", "git push --follow-tags", "git push 'origin'x:y"):
            with self.subTest(cmd=cmd):
                self.assert_none(cmd)

    def test_rejects_unclosed_quotes_and_non_ascii_outside_quotes(self):
        for cmd in ("git commit -m 'x", 'git commit -m "x', "git commit -m 日本語", "git commit -m x　y"):
            with self.subTest(cmd=cmd):
                self.assert_none(cmd)

    def test_quotes_join_adjacent_word_characters(self):
        # bash と同じく、引用符と語の文字が隣り合えば 1 語。値として 1 語に収まるので commit の形のまま
        self.assert_commit("git commit -m a'b c'd")
        # 位置引数が 1 語として残る形は pathspec なので当たらない
        self.assert_none("git commit -m x 'a b'")

    def test_reason_does_not_echo_command(self):
        for cmd in ("git commit -m x secret-token-xyz", "git commit -m secret-token-xyz; git push",
                    'git commit -m "$secret-token-xyz"', "secret-token-xyz git push"):
            with self.subTest(cmd=cmd):
                k, reason = self.kind(cmd)
                self.assertIsNone(k)
                self.assertNotIn("secret-token-xyz", reason)


class NarrowDeadline(unittest.TestCase):
    def test_narrow_past_deadline_denies(self):
        event = {"tool_name": "Bash", "tool_input": {"command": "git commit -m 'x'"}, "cwd": HERE}
        boom = AssertionError("git を呼んではならない")
        with mock.patch("subprocess.run", side_effect=boom) as run, mock.patch("subprocess.Popen", side_effect=boom) as popen:
            r = n.narrow(event, os.path.dirname(os.path.dirname(HERE)), set(["slide-x"]), time.time() - 1, regex_kinds=["commit"])
        self.assertEqual(r[0], "deny")
        self.assertIn("評価不能", r[1])
        run.assert_not_called()
        popen.assert_not_called()

    def test_narrow_non_bash_tool_denies(self):
        event = {"tool_name": "PowerShell", "tool_input": {"command": "git commit -m 'x'"}, "cwd": HERE}
        r = n.narrow(event, os.path.dirname(os.path.dirname(HERE)), set(["slide-x"]), time.time() + 20, regex_kinds=["commit"])
        self.assertEqual(r[0], "deny")
        self.assertIn("Bash", r[1])

    def test_narrow_regex_kind_mismatch_denies(self):
        # 設計 §2: hook の正規表現が見つけた commit・push が 1 つで、plain_git の種類と同じ時だけ当たる
        event = {"tool_name": "Bash", "tool_input": {"command": "git commit -m 'x'"}, "cwd": HERE}
        boom = AssertionError("git を呼んではならない")
        for kinds in (["commit", "push"], ["push"], []):
            with self.subTest(kinds=kinds):
                with mock.patch("subprocess.run", side_effect=boom), mock.patch("subprocess.Popen", side_effect=boom):
                    r = n.narrow(event, os.path.dirname(os.path.dirname(HERE)), set(["slide-x"]), time.time() + 20,
                                 regex_kinds=kinds)
                self.assertEqual(r[0], "deny")
                self.assertIn("単独", r[1])

    def test_narrow_requires_regex_kinds(self):
        # 設計 §2: regex_kinds は既定を持たない必須の引数
        event = {"tool_name": "Bash", "tool_input": {"command": "git commit -m 'x'"}, "cwd": HERE}
        with self.assertRaises(TypeError):
            n.narrow(event, os.path.dirname(os.path.dirname(HERE)), set(["slide-x"]), time.time() + 20)


class BadHits(unittest.TestCase):
    def test_narrow_compares_names_casefolded(self):
        # 設計 §3: 範囲（index のパス）と BAD（作業ツリーのディレクトリ名）を casefold してから比べる
        self.assertEqual(n.bad_hits({"Foo"}, {"foo"}), {"Foo"})
        self.assertEqual(n.bad_hits({"foo", "bar"}, {"FOO"}), {"foo"})
        self.assertEqual(n.bad_hits({"foo"}, {"slide-x"}), set())
        self.assertEqual(n.bad_hits(set(), {"foo"}), set())


if __name__ == "__main__":
    unittest.main()
