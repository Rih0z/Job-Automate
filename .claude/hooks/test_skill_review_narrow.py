"""skill_review_narrow.plain_git（許可の形の照合。純粋な関数）と、narrow の時間切れの単体の試験（CR-91・設計 2026-12-02-pretooluse-own-share.md のテスト戦略 A）。

commit・push を見つける照合（find_commits・find_kinds・hit_only_in_value）の試験は CR-191。

実行: python .claude/hooks/test_skill_review_narrow.py
"""
import itertools
import json
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import skill_review_narrow as n  # noqa: E402


# ---- ほかの hook の試験も使う道具（CR-191）
def unusable_parts():
    """hook が読む部品 skill_review_narrow.py が使えない 4 通り。{名前: 置く中身（無い時は None）}"""
    with open(os.path.join(HERE, "skill_review_narrow.py"), encoding="utf-8") as f:
        body = f.read()
    return {"無い": None, "壊れている": "def (\n", "終わらせる": "raise SystemExit(3)\n",
            "古い版": re.sub(r"def (find_\w+|hit_only_in_value)\(", r"def _removed_\1(", body)}


def put_part(directory, body):
    path = os.path.join(str(directory), "skill_review_narrow.py")
    if os.path.exists(path):
        os.remove(path)
    if body is not None:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(body)


def hook_timeout(name):
    """settings.json に登録した、この hook の timeout（秒）。"""
    with open(os.path.join(HERE, "..", "settings.json"), encoding="utf-8") as f:
        found = [h["timeout"] for g in json.load(f)["hooks"]["PreToolUse"] for h in g["hooks"] if name in h.get("command", "")]
    assert len(found) == 1, found
    return found[0]


def run_within(args, payload, seconds, **kw):
    """args を動かした標準出力。seconds を過ぎたら、子のプロセスの木ごと止めて None。"""
    kw.setdefault("stderr", subprocess.DEVNULL)
    p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         start_new_session=os.name != "nt", **kw)
    try:
        return p.communicate(payload.encode("utf-8"), timeout=seconds)[0].decode("utf-8")
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            os.killpg(p.pid, 9)
        p.communicate()
        return None


MANY = ("",) + tuple("git " + "-c a=b " * count + "status; " for count in (40, 10000))  # 指数の式では 40 個でも終わらない


def slow(many):
    """時間切れの時の文。先頭の対照（オプション 0 個）でも終わらない時は、照合の遅さと読まない。"""
    return "timeout の中で終わらない（検査なしで通る）" if many else "オプション 0 個でも終わらない（機械の負荷。負荷の低い時に流し直す）"


def rmtree_force(path):
    def writable(func, p, _exc):   # Windows では git の object が読み取り専用
        try:
            os.chmod(p, 0o700)
            func(p)
        except OSError:
            pass
    shutil.rmtree(str(path), onerror=writable)


def quickest(test, attempt, limit, tries=6):
    """attempt を、limit 秒を切るまで最大 tries 回行う（負荷の高い時の試験）。切れなければ失敗にする。

    上限は緩めない: 負荷は時間を延ばすだけなので、毎回待ちすぎる hook は、何回行っても切れない。
    限界: 時々だけ待ちすぎる hook は見逃しうる（やり直した回の秒は標準エラーに出す）。
    attempt の中の確かめの失敗は、やり直さずにそのまま失敗にする。見たい所まで届かなかった回は、attempt が False を返す。
    """
    seen = []
    for _ in range(tries):
        start = time.monotonic()
        reached = attempt() is not False
        seen.append((round(time.monotonic() - start, 1), reached))
        if reached and seen[-1][0] < limit:
            if len(seen) > 1:
                print("負荷でやり直した（秒, 届いたか）: %s、上限 %s 秒: %s" % (seen, limit, test.id()), file=sys.stderr)
            return
    test.fail("%d 回とも、見たい所に届いて %s 秒を切ることが無い（秒, 届いたか）: %s" % (tries, limit, seen))


class RmtreeForce(unittest.TestCase):
    def test_removes_read_only_files(self):
        """git の object のような読み取り専用のファイルも消す（消せないと、試験の一時ディレクトリが残る。CR-206）"""
        d = tempfile.mkdtemp(prefix="srg-test-rm-")
        path = os.path.join(d, "a")
        with open(path, "w", encoding="utf-8"):
            pass
        os.chmod(path, 0o400)
        rmtree_force(d)
        self.assertFalse(os.path.exists(d))


class Quickest(unittest.TestCase):
    """負荷の高い時の試験のやり直しが、上限を緩めないこと（CR-206）"""

    def run_waits(self, waits, reached=True):
        """1 回ごとに waits の秒が掛かったことにして（時計を差し替える）、行った回数を返す。"""
        left, now = list(waits), [0.0]

        def attempt():
            now[0] += left.pop(0)
            return reached
        with mock.patch.object(time, "monotonic", lambda: now[0]), mock.patch.object(sys, "stderr"):
            quickest(self, attempt, 25, tries=3)
        return len(waits) - len(left)

    def test_retries_until_one_is_within_the_limit(self):
        self.assertEqual(self.run_waits([24, 0]), 1)
        self.assertEqual(self.run_waits([25, 24, 0]), 2)

    def test_always_over_the_limit_fails(self):
        with self.assertRaisesRegex(AssertionError, "3 回とも"):
            self.run_waits([25, 60, 26, 0])

    def test_never_reached_fails(self):
        with self.assertRaisesRegex(AssertionError, "3 回とも"):
            self.run_waits([0, 0, 0, 0], reached=False)

    def test_failed_check_is_not_retried(self):
        calls = []

        def attempt():
            calls.append(1)
            self.fail("中の確かめ")
        with self.assertRaisesRegex(AssertionError, "中の確かめ"):
            quickest(self, attempt, 60)
        self.assertEqual(len(calls), 1)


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


class CommitElsewhereFailures(unittest.TestCase):
    """別の repo への commit かを決める git（-C の場所と root の 2 回の rev-parse）が失敗した時は、別の repo とみなさない（CR-91）。"""

    def judge(self, deadline, run):
        event = {"tool_name": "Bash", "tool_input": {"command": "git -C '%s' commit -m 'x'" % HERE.replace(os.sep, "/")}, "cwd": HERE}
        with mock.patch("subprocess.run", side_effect=run) as called:
            return n.narrow(event, os.path.dirname(os.path.dirname(HERE)), set(["slide-x"]), deadline, regex_kinds=["commit"]), called

    @staticmethod
    def done(code, out):
        return subprocess.CompletedProcess([], code, out, b"")

    def two_places(self):
        return [self.done(0, b"C:/a\nC:/a/.git\n"), self.done(0, b"C:/b\nC:/b/.git\n")]

    def test_two_different_repos_pass(self):  # 次の試験の対照（失敗だけを変えて比べる）
        self.assertEqual(self.judge(time.time() + 20, self.two_places())[0][0], "allow")

    def test_git_failure_while_finding_the_place_denies(self):
        by_form = "作業ディレクトリがこのリポジトリでない"  # 場所が git の作業ツリーでない時は、同じ repo への commit の判定に進む
        bad = ((subprocess.TimeoutExpired("git", 1), "git rev-parse が時間切れ"), (OSError("x"), "git rev-parse を起動できない"),
               (self.done(1, b""), "評価不能（git rev-parse）"), (self.done(128, b""), by_form), (self.done(0, b"C:/a\n"), by_form))
        for failure, why in bad:
            for at in (0, 1):
                with self.subTest(why=why, at=at):
                    replies = self.two_places()
                    replies[at] = failure
                    replies.append(self.done(128, b""))  # 同じ repo への commit の判定が、場所をもう一度聞く
                    (decision, reason), _run = self.judge(time.time() + 20, replies)
                    self.assertEqual(decision, "deny")
                    self.assertIn(why, reason)

    def test_command_that_is_not_a_string_denies(self):
        for tool_input in ({"command": None}, {"command": 7}, {}, None):
            with self.subTest(tool_input=tool_input):
                decision, reason = n.narrow({"tool_name": "Bash", "tool_input": tool_input, "cwd": HERE}, os.path.dirname(os.path.dirname(HERE)),
                                            set(["slide-x"]), time.time() + 20, regex_kinds=["commit"])
                self.assertEqual(decision, "deny")
                self.assertIn("文字列でない", reason)

    def test_commit_elsewhere_past_deadline_denies(self):
        (decision, reason), run = self.judge(time.time() - 1, AssertionError("git を呼んではならない"))
        self.assertEqual(decision, "deny")
        self.assertIn("時間切れ", reason)
        run.assert_not_called()


class CommitRoot(unittest.TestCase):
    """hook が全件で検査する作業ツリー（commit_root）。決められない時は、渡した root のまま（CR-91）。"""
    ROOT = "C:/root"

    def find(self, replies, seconds=20, **change):
        event = dict({"tool_name": "Bash", "tool_input": {"command": "git commit -m 'x'"}, "cwd": HERE}, **change)
        with mock.patch("subprocess.run", side_effect=replies) as run:
            return n.commit_root(event, self.ROOT, time.time() + seconds), run

    def places(self, common=b"C:/root/.git"):
        done = CommitElsewhereFailures.done
        return [done(0, b"C:/wt\n" + common + b"\n"), done(0, b"C:/root\nC:/root/.git\n")]

    def test_worktree_of_the_same_repo_is_the_root(self):
        self.assertEqual(self.find(self.places())[0], "C:/wt")
        command = {"command": "git -C '%s' commit -q -m 'git push'" % HERE.replace(os.sep, "/")}
        self.assertEqual(self.find(self.places(), tool_input=command, cwd=None)[0], "C:/wt")

    def test_undecided_place_keeps_the_root(self):
        self.assertEqual(self.find(self.places(b"C:/other/.git"))[0], self.ROOT)
        self.assertEqual(self.find([self.places()[0], CommitElsewhereFailures.done(0, b"C:/\nC:/root/.git\n")])[0], self.ROOT)  # root が一番上でない配置
        done = CommitElsewhereFailures.done
        for failure in (subprocess.TimeoutExpired("git", 1), OSError("x"), done(1, b""), done(128, b""), done(0, b"C:/a\n")):
            for at in (0, 1):
                with self.subTest(failure=str(failure)[:40], at=at):
                    replies = self.places()
                    replies[at] = failure
                    self.assertEqual(self.find(replies)[0], self.ROOT)

    def test_git_place_in_the_environment_keeps_the_root(self):
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR"):
            for change in ({}, {"tool_input": {"command": "git -C '%s' commit -m 'x'" % HERE.replace(os.sep, "/")}}):
                with self.subTest(name=name, change=bool(change)), mock.patch.dict(os.environ, {name: "C:/root/.git"}):
                    self.assertEqual(self.find(self.places(), **change)[0], self.ROOT)

    def test_unusable_input_or_no_time_keeps_the_root_without_git(self):
        stop = AssertionError("git を呼んではならない")
        cases = [{"tool_input": t} for t in (None, [], {}, {"command": None}, {"command": 7})]
        cases += [{"cwd": c} for c in (None, 7, "", HERE + "/none")] + [{"tool_name": "PowerShell"}, {"seconds": -1}]
        for change in cases:
            with self.subTest(change=change):
                found, run = self.find(stop, **change)
                self.assertEqual(found, self.ROOT)
                run.assert_not_called()


class StagedMismatch(unittest.TestCase):
    """全件が PASS の後の、stage した中身の確かめ（staged_mismatch）は、git を確かめられない時に、同じとも違うとも答えない（CR-91）。"""
    TREE = os.path.dirname(os.path.dirname(HERE))
    CHANGED = [subprocess.CompletedProcess([], 0, out, b"") for out in (b".claude/skills/foo/SKILL.md\0", b"", b"", b"")]  # diff・status 2 回・ls-files

    def test_same_content_and_no_skill_have_no_reason(self):  # 次の試験の対照
        for replies in (self.CHANGED, [subprocess.CompletedProcess([], 0, b"README.md\0", b"")]):
            with mock.patch("subprocess.run", side_effect=list(replies)) as run:
                self.assertIsNone(n.staged_mismatch(self.TREE, time.time() + 20))
                self.assertEqual(run.call_count, len(replies))

    def test_each_git_failure_is_unevaluable(self):
        for at in range(len(self.CHANGED)):
            with self.subTest(at=at):
                replies = list(self.CHANGED)
                replies[at] = subprocess.TimeoutExpired("git", 1)
                with mock.patch("subprocess.run", side_effect=replies), self.assertRaises(n.Unevaluable):
                    n.staged_mismatch(self.TREE, time.time() + 20)

    def test_past_deadline_is_unevaluable(self):
        with self.assertRaises(n.Unevaluable):
            n.staged_mismatch(self.TREE, time.time() - 1)


class BadHits(unittest.TestCase):
    def test_narrow_compares_names_casefolded(self):
        # 設計 §3: 範囲（index のパス）と BAD（作業ツリーのディレクトリ名）を casefold してから比べる
        self.assertEqual(n.bad_hits({"Foo"}, {"foo"}), {"Foo"})
        self.assertEqual(n.bad_hits({"foo", "bar"}, {"FOO"}), {"foo"})
        self.assertEqual(n.bad_hits({"foo"}, {"slide-x"}), set())
        self.assertEqual(n.bad_hits(set(), {"foo"}), set())


# 公開済みの版（CR-191 の前）の式。skill レビューの hook と、台帳の hook・文書の検査の hook（鍵なし）
_VAL = r"""(?:"[^"]*"|'[^']*'|\S+)"""
_OPTIONS = r"(?:\s+(?:-[Cc]\s+" + _VAL + r"|-c\s+\S+|--(?:git-dir|work-tree|namespace)\s+" + _VAL + r"|--?[\w-]+(?:=\S+)?))*"
PUBLISHED_KINDS = re.compile(r"(?:^|[\s;&|(`\"'\\/])git(?:\.exe)?[\"']?" + _OPTIONS + r"\s+(push|commit)(?![\w-])", re.IGNORECASE)
PUBLISHED_COMMITS = re.compile(r"(?:^|[\s;&|(`\"'])git" + _OPTIONS + r"\s+commit(?![\w-])")

# 設計の「表記の表」。行の名前: (例, skill, 文書の鍵なしと台帳, 文書の鍵あり, アドレス)
NOTATIONS = {
    "R1 続けて": ("git commit -m x", 1, 1, 1, 1),
    "R1 値つきのオプション": ("git -C a -c 'b c' --git-dir \"d e\" --work-tree f --namespace g commit", 1, 1, 1, 1),
    "R1 = と値の無いオプション": ("git --git-dir=x --no-pager -p commit", 1, 1, 1, 1),
    **{"R2 " + repr(ch): ("x" + ch + "git commit -m x", 1, 1, 1, 1) for ch in ";&|(`\"\n"},
    "R2b 波括弧": ("{git commit -m x}", 0, 0, 1, 1),
    "R2b 閉じ括弧": ("(x)git commit -m x", 0, 0, 1, 1),
    "R3 パス": ("/usr/bin/git commit", 1, 0, 1, 1),
    "R3 Windows のパス": ("C:\\b\\git.exe commit", 1, 0, 1, 1),
    "R3 逆斜線": ("\\git commit", 1, 0, 1, 1),
    "R4": ("git.exe commit", 1, 0, 1, 1),
    "R5 二重": ('"git" commit', 1, 0, 1, 1),
    "R5 単一": ("'git' commit", 1, 0, 1, 1),
    "R6 git": ("GIT commit", 1, 0, 1, 1),
    "R6 命令の語": ("git COMMIT", 1, 0, 1, 1),
    "R7 単一": ("git 'commit'", 0, 0, 1, 1),
    "R7 二重": ('git "commit"', 0, 0, 1, 1),
    "R8": ("git \\\ncommit -m x", 0, 0, 1, 1),
    "R9 途中で始まる": ('git -c user.name="A B" commit', 0, 0, 1, 1),
    "R9 = の後ろ": ('git --git-dir="C:/a b/.git" commit', 0, 0, 1, 1),
    "R9 途中で終わる": ('git -C "C:/a b"/c commit', 0, 0, 1, 1),
    "R10": ("git -C /c/a\\ b commit", 0, 0, 1, 1),
    **{"R11 " + s: (s + " commit", 0, 0, 1, 1) for s in ('g"i"t', "g'i't", "g\\it", "g^it", "g`i`t")},
    "R12": ("git --config-env a=B commit", 0, 0, 1, 1),
    "R12b": ("git 2>/dev/null commit -m x", 0, 0, 1, 1),
    "R13": ("git -C 'a\nb' commit", 1, 1, 0, 1),
    "R14": ("git `\ncommit -m x", 0, 0, 0, 1),
}


class Finders(unittest.TestCase):
    """find_commits・find_kinds（CR-191 の設計 5.1 の F）。"""

    def test_finders_match_the_published_patterns(self):  # F1
        words = ["git", "commit", "-C", "-c", "a=b", '"a b"', "'a b'", '"a"/b', "x/'a b'", "--no-pager", "-p", "--git-dir",
                 "--git-dir=x", "--work-tree", "--namespace", "status", ";", "(git", '"git', '"', "'", "commit-tree", "commit;", "--",
                 "-C=x", "\n", "-Cx", "\\", "git -C", "git -c", "push", "PUSH", "GIT", "git.exe", '"git"', "/git", "--GIT-DIR",
                 '"a b"/c', "|", "&", "`"]
        rnd, hits = random.Random(191), [0, 0]
        for _ in range(50000):
            text = "".join(rnd.choice(words) + rnd.choice((" ", " ", " ", "  ", "\t", "")) for _ in range(rnd.randint(2, 9)))
            commits = [m.span() for m in PUBLISHED_COMMITS.finditer(text)]
            kinds = [m.group(1).lower() for m in PUBLISHED_KINDS.finditer(text)]
            hits[0] += bool(commits)
            hits[1] += bool(kinds)
            self.assertEqual(n.find_commits(text), commits, repr(text))
            self.assertEqual(n.find_kinds(text), kinds, repr(text))
        self.assertGreater(min(hits), 1000)

    def test_each_listed_notation(self):  # F2
        from commit_identity import is_target, mentions_commit
        for name, (cmd, *want) in NOTATIONS.items():
            with self.subTest(name):
                self.assertEqual([bool(f(cmd)) for f in (n.find_kinds, n.find_commits, is_target, mentions_commit)],
                                 [bool(w) for w in want])
                push = re.sub("commit", "push", cmd, flags=re.IGNORECASE)
                self.assertEqual(n.find_kinds(push), ["push"] if want[0] else [])

    def test_many_options_are_read_in_linear_time(self):  # F3
        code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]); import skill_review_narrow as n\n"
                "for pad in ('-c a=b ', '-c -c ', '-c \"a\" ', '-C \"a\"b ', '-c \"x ', '-c \\\\\"\" '):\n"
                "    for end in ('commit', 'status'):\n"
                "        text = 'git ' + pad * 20000 + end\n"
                "        print(n.find_commits(text) == ([(0, len(text))] if end == 'commit' else []),\n"
                "              n.find_kinds(text) == (['commit'] if end == 'commit' else []))\n")
        out = run_within([sys.executable, "-S", "-c", code, HERE], "", 60, stderr=subprocess.STDOUT)
        self.assertIsNotNone(out, "60 秒で終わらない")
        self.assertEqual(out.split(), ["True"] * 24)


def names_commit_or_push(text):
    return re.search(r"(?<![\w-])(commit|push)(?![\w-])", text)


class OnlyInValue(unittest.TestCase):
    """hit_only_in_value（CR-191 の設計 5.1 の V）。"""

    def test_value_named_like_the_subcommand_is_not_a_hit(self):  # V1
        for cmd in ("git -C commit status", "git -C commit -p", "git -C commit", "git -C commit -p status", "git -C push status -s",
                    "git -C 'commit' status", "\"git\" -C commit 'status'", "git --git-dir commit --work-tree commit status",
                    "git --git-dir=commit status"):
            with self.subTest(cmd):
                self.assertTrue(names_commit_or_push(cmd))
                self.assertIs(n.hit_only_in_value(cmd, names_commit_or_push), True)

    def test_real_commits_and_unknown_forms_stay_hits(self):  # V2
        for cmd in ("git -C commit commit -m x", "git commit -m x", "git -C '' commit", "git -C status commit", "git -C commit push",
                    "git -C commit ci", "git -c alias.s=commit -C commit s", "git -C commit -c a.b=c status",
                    "git -C commit --exec-path=x status", "git -C commit log", "git -C commit status; git commit -m x",
                    "git -C commit status && git push", "git -C commit status\ngit commit -m x", "git -C commit $x", 'git -C commit "$x"',
                    "git -C commit 'status", "cd x && git -C commit status", "A=b git -C commit status", "git -C commit status commit",
                    "git -C", "git -C commit -C", ""):
            with self.subTest(cmd):
                self.assertIs(n.hit_only_in_value(cmd, names_commit_or_push), False)

    def test_exempted_commands_never_commit(self):  # V3
        words = ("git", "-C", "commit", "push", "status", "-p", "--git-dir", "--git-dir=commit", "-c", "alias.s=commit", "s", "''", ";")
        exempted = 0
        for size in range(1, 6):
            for combo in itertools.product(words, repeat=size):
                cmd = " ".join(combo)
                if not n.hit_only_in_value(cmd, names_commit_or_push):
                    continue
                exempted += 1
                args = iter(shlex.split(cmd))
                self.assertEqual(next(args), "git", cmd)
                self.assertNotIn(";", combo, cmd)
                sub = None
                for a in args:  # git の文法: 値をとるオプションは次の語を必ず食べる
                    if a in ("-C", "-c", "--git-dir"):
                        next(args)
                    elif not a.startswith("-"):
                        sub = a
                        break
                self.assertIn(sub, (None, "status"), cmd)
        self.assertGreater(exempted, 0)


if __name__ == "__main__":
    unittest.main()
