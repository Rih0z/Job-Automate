"""push_own_commits.py の試験（標準ライブラリの unittest）。

bare の origin と clone を OS の一時フォルダに作り、道具を process として起動して、origin・手元・結果の記録を見る。
commit は git fast-import で作る（process が 1 つで済む。作業ツリーと index は動かないので、道具が触らないことも確かめられる）。
実行: python .claude/skills/parallel-push-queue/scripts/test_push_own_commits.py
"""
import errno
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
TOOL = HERE / "push_own_commits.py"
REPO = HERE.parents[3]
HOOKS = REPO / ".claude" / "hooks"
SID = "s1"
WHO = "author <author@example.com> 1700000000 +0000"
CFG = ".claude/push-queue.json"
SKILL = ".claude/skills/foo/SKILL.md"
SHARED = ".claude/skills/_shared/x.json"
SENT = "送り済み"
ENV = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PUSH_QUEUE_", "CLAUDE_CODE_SESSION"))}
ENV.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")


def text(**lines):
    """12 行の本文。text(l1="x") は 1 行目だけを変えた物（離れた行の変更はぶつからない）。"""
    return "".join(lines.get("l%d" % i, "line %d" % i) + "\n" for i in range(1, 13))


def rmtree(path):
    shutil.rmtree(path, onerror=lambda f, p, e: (os.chmod(p, stat.S_IWRITE), f(p)))


def git(cwd, *args, ok=True, stdin=None, env=None):
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, input=stdin, env=env or ENV)
    if ok and p.returncode:
        raise AssertionError("git %s: %s" % (args, p.stderr.decode("utf-8", "replace")))
    return p.stdout.decode("utf-8", "replace").strip() if ok else p


def stream(files, parent, ref="refs/heads/main", merge=None, msg="m"):
    """1 つの commit を作る fast-import の入力。files の値は 文字列・bytes・(mode, 中身)・None（消す）。"""
    body = msg.encode()
    out = [b"commit %s\nmark :1\nauthor %s\ncommitter %s\ndata %d\n%s\n" % (ref.encode(), WHO.encode(), WHO.encode(), len(body), body)]
    if parent:
        out.append(b"from %s\n" % parent.encode())
    if merge:
        out.append(b"merge %s\n" % merge.encode())
    for path, v in files.items():
        if v is None:
            out.append(b"D %s\n" % path.encode())
            continue
        mode, data = v if isinstance(v, tuple) else ("100644", v)
        data = data.encode() if isinstance(data, str) else data
        out.append(b"M %s inline %s\ndata %d\n%s\n" % (mode.encode(), path.encode(), len(data), data))
    return b"".join(out)


def load_tool():
    spec = importlib.util.spec_from_file_location("push_own_commits", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def expire_after(mark, limit):
    """Popen.wait の代わり。上限が limit の待ちだけを、mark ができた時点で時間切れにする（PC の速さに頼らないため）。"""
    real = subprocess.Popen.wait

    def wait(self, timeout=None):
        if timeout != limit:
            return real(self, timeout)
        end = time.monotonic() + 250
        while not mark.exists() and time.monotonic() < end:
            time.sleep(0.1)
        raise subprocess.TimeoutExpired(self.args, timeout)
    return wait


class Base(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        """origin と clone の元を 1 度だけ作る。試験ごとに写しを使う（状態を共有しない）。"""
        cls.seed = Path(tempfile.mkdtemp(prefix="pq-seed-"))
        cls.addClassCleanup(rmtree, cls.seed)
        origin = cls.seed / "origin.git"
        subprocess.run(["git", "init", "-q", "--template=", "--bare", "-b", "main", str(origin)], check=True, env=ENV)
        files = {"F": text(), "G": text(), "sub/H": text(), ".gitignore": ".tmp/\n", SKILL: text(),
                 ".claude/skills/foo/a.txt": "a\n", SHARED: text()}
        git(origin, "fast-import", "--quiet", "--force", stdin=stream(files, None, msg="base"))
        subprocess.run(["git", "clone", "-q", "--template=", "-c", "core.autocrlf=false", str(origin), str(cls.seed / "repo")], check=True, env=ENV)
        git(cls.seed / "repo", "config", "user.name", "me")
        git(cls.seed / "repo", "config", "user.email", "me@example.com")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pq-")).resolve()
        self.addCleanup(rmtree, self.tmp)
        shutil.copytree(self.seed, self.tmp, dirs_exist_ok=True)
        self.o, self.r = self.tmp / "origin.git", self.tmp / "repo"
        git(self.r, "remote", "set-url", "origin", self.o.as_posix())
        self.base = git(self.r, "rev-parse", "HEAD")
        self.result_file = self.r / ".git" / ("push-queue-result-%s.json" % SID)

    # ---- 作る
    def commit(self, files=None, parent=None, merge=None, ref="refs/heads/main", msg="m", repo=None):
        repo = repo or self.r
        if parent is None and ref == "refs/heads/main":
            parent = "refs/heads/main^0"
        marks = self.tmp / "marks"
        git(repo, "fast-import", "--quiet", "--force", "--export-marks=" + marks.as_posix(),
            stdin=stream(files or {}, parent, ref, merge, msg))
        return marks.read_text(encoding="utf-8").split()[1]

    def advance(self, files=None, msg="upstream"):
        """別の session が origin を先へ進める。"""
        return self.commit(files if files is not None else {"up": "%s\n" % time.time_ns()}, msg=msg, repo=self.o)

    def sync(self):
        """手元の main を origin の先頭に揃える。"""
        git(self.r, "fetch", "-q", "origin")
        git(self.r, "update-ref", "refs/heads/main", "refs/remotes/origin/main")

    def config(self, data):
        p = self.r / CFG
        p.parent.mkdir(exist_ok=True)
        p.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")

    def pre_push(self, *streams, then=""):
        """git の pre-push hook。n 回目に n 番目の入力で origin を進める（送信の途中で先を越される場面）。"""
        for i, s in enumerate(streams, 1):
            (self.tmp / ("s%d" % i)).write_bytes(s)
        t = self.tmp.as_posix()
        hook = self.r / ".git" / "hooks" / "pre-push"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\nunset GIT_DIR\necho x >> '%s/count'\nn=$(grep -c x '%s/count')\n"
                        "if [ -f '%s/s'$n ]; then git --git-dir='%s/origin.git' fast-import --quiet < '%s/s'$n; fi\n%s\nexit 0\n"
                        % (t, t, t, t, t, then), encoding="utf-8", newline="\n")
        hook.chmod(0o755)

    def pushes(self):
        p = self.tmp / "count"
        return len(p.read_text(encoding="utf-8").split()) if p.exists() else 0

    # ---- 動かす
    def run_tool(self, *args, env=None):
        self.stamp = self.result_file.stat().st_mtime_ns if self.result_file.exists() else None
        p = subprocess.run([sys.executable, str(TOOL), *map(str, args)], capture_output=True, env={**ENV, **(env or {})},
                           cwd=str(self.tmp), timeout=300)
        p.out, p.err = p.stdout.decode("utf-8"), p.stderr.decode("utf-8")
        return p

    def send(self, *shas, extra=(), src=None, env=None):
        return self.run_tool("--from", (src or self.r).as_posix(), "--session", SID, "--sha", *shas, *extra, env=env)

    # ---- 見る
    def origin(self):
        return git(self.o, "rev-parse", "main")

    def show(self, path, rev="main"):
        return subprocess.run(["git", "-C", str(self.o), "cat-file", "blob", "%s:%s" % (rev, path)], capture_output=True, env=ENV,
                              check=True).stdout

    def body(self, rev="main"):
        return git(self.o, "log", "-1", "--format=%B", rev)

    def result(self):
        """直前の起動が書いた記録。形（設計書 4 節）も確かめる。"""
        self.assertTrue(self.result_file.exists(), "結果の記録が無い")
        self.assertNotEqual(self.result_file.stat().st_mtime_ns, self.stamp, "結果の記録が前のまま")
        r = json.loads(self.result_file.read_text(encoding="utf-8"))
        self.assertEqual(sorted(r), ["accepted", "candidates", "dropped_shas", "finished_at", "origin_sha", "pushed_shas", "reason",
                                     "status", "warnings"])
        self.assertEqual(r["accepted"], {"unscanned": [], "sensitive": [], "reason": ""})
        self.assertRegex(r["finished_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertLessEqual(len(r["reason"]), 2000)
        return r

    def assertPushed(self, p, *sources):
        self.assertEqual((p.returncode, p.err), (0, ""), p.out)
        r = self.result()
        self.assertEqual((r["status"], r["candidates"]), ("pushed", list(sources)))
        self.assertEqual((r["pushed_shas"][-1], r["origin_sha"], r["reason"]), (self.origin(), self.origin(), ""))
        return r

    def assertFailed(self, p, *needles, tip=None, seen=True):
        """送らずに失敗し、origin が動かず、理由に needles が全部ある。seen=False は、一度も fetch していない時。"""
        self.assertEqual(p.returncode, 1, p.out + p.err)
        self.assertEqual(self.origin(), tip or self.base)
        r = self.result()
        self.assertEqual((r["status"], r["pushed_shas"], r["origin_sha"]), ("failed", [], (tip or self.base) if seen else ""))
        for n in needles:
            self.assertIn(n, r["reason"])
        return r["reason"]

    def assertNothing(self, p, tip):
        self.assertEqual((p.returncode, p.err), (0, ""), p.out)
        self.assertEqual(self.origin(), tip)
        self.assertEqual((self.result()["status"], self.result()["pushed_shas"], self.result()["origin_sha"]), ("nothing", [], tip))

    def place(self, reason):
        """理由に出た作り直しの置き場。"""
        m = re.search(r"git worktree add --detach '([^']+)'", reason)
        self.assertIsNotNone(m, reason)
        return m.group(1)


class SendingWay(Base):
    """送り方: 元の sha のまま送るか、作り直すか。"""

    def test_sends_original_sha_when_origin_unmoved(self):
        a, b = self.commit({"F": text(l1="a")}), self.commit({"G": text(l1="b")})
        r = self.assertPushed(self.send(a, b), a, b)
        self.assertEqual((self.origin(), r["pushed_shas"]), (b, [a, b]))
        self.assertNotIn("cherry picked", self.body())
        self.assertEqual(git(self.r, "rev-list", "--left-right", "--count", "HEAD...origin/main").split(), ["0", "0"])

    def test_rebases_onto_advanced_origin(self):
        (self.r / "wip.txt").write_text("書きかけ", encoding="utf-8")
        (self.r / "G").write_text("手元の変更\n", encoding="utf-8")
        git(self.r, "add", "G")
        a = self.commit({"F": text(l1="a")})
        up = self.advance({"up": "u\n"})
        before = (git(self.r, "rev-parse", "HEAD"), git(self.r, "status", "--porcelain"), git(self.r, "ls-files", "-s"))
        self.assertPushed(self.send(a), a)
        self.assertEqual(git(self.o, "rev-parse", "main^"), up)
        self.assertEqual((self.show("F"), self.show("up")), (text(l1="a").encode(), b"u\n"))
        self.assertEqual(self.body(), "m\n\n(cherry picked from commit %s)" % a)
        self.assertEqual((git(self.r, "rev-parse", "HEAD"), git(self.r, "status", "--porcelain"), git(self.r, "ls-files", "-s")), before)
        self.assertEqual((self.r / "wip.txt").read_text(encoding="utf-8"), "書きかけ")

    def test_rebuilt_message_keeps_trailers(self):
        who = "A B <ab@example.com>"
        git(self.r, "config", "trailer.separators", "#")        # 利用者の設定で判定が変わらない
        for msg, gap, kept in (("題\n\n本文\n\nCo-Authored-By: %s\n" % who, "\n", who), ("題\n\nCo-Authored-By: %s" % who, "\n", who),
                               ("題\n\n---\n本文\n\nCo-Authored-By: %s" % who, "\n", who),
                               ("題\n\n本文の終わり", "\n\n", ""), ("fix: 題だけ", "\n\n", ""),
                               ("題\n\n(cherry picked from commit %s)" % ("0" * 40), "\n\n", "")):
            with self.subTest(msg=msg):
                self.sync()
                a = self.commit({"F": text(l1=msg.encode().hex())}, msg=msg)
                self.advance()
                self.assertPushed(self.send(a), a)
                self.assertEqual(git(self.o, "log", "-1", "--format=%(trailers:key=Co-Authored-By,valueonly)", "main"), kept)
                self.assertEqual(self.body(), "%s%s(cherry picked from commit %s)" % (msg.strip(), gap, a))
                self.assertNothing(self.send(a), self.origin())

    def test_rebuilds_when_foreign_commit_below(self):
        foreign, mine = self.commit({"G": text(l1="x")}), self.commit({"F": text(l1="a")})
        self.assertPushed(self.send(mine), mine)
        self.assertNotIn(self.origin(), (foreign, mine))
        self.assertEqual(git(self.o, "rev-parse", "main^"), self.base)
        self.assertEqual((self.show("F"), self.show("G")), (text(l1="a").encode(), text().encode()))
        self.assertIn("(cherry picked from commit %s)" % mine, self.body())

    def test_original_sha_when_foreign_commit_above(self):
        mine, foreign = self.commit({"F": text(l1="a")}), self.commit({"G": text(l1="x")})
        p = self.send(mine)
        self.assertPushed(p, mine)
        self.assertEqual(self.origin(), mine)
        self.assertIn(foreign[:12], p.out)

    def test_original_sha_rejected_then_rebuilt(self):
        a = self.commit({"F": text(l1="a")})
        self.pre_push(stream({"up": "u\n"}, "refs/heads/main^0", msg="先に入った"))
        self.assertPushed(self.send(a), a)
        self.assertEqual(self.pushes(), 2)
        self.assertEqual((self.show("F"), self.show("up")), (text(l1="a").encode(), b"u\n"))
        self.assertEqual(self.body("main^"), "先に入った")
        self.assertIn("(cherry picked from commit %s)" % a, self.body())

    def test_original_sha_keeps_empty_commit(self):
        a, empty = self.commit({"F": text(l1="a")}), self.commit(msg="空")
        r = self.assertPushed(self.send(a, empty), a, empty)
        self.assertEqual((self.origin(), r["dropped_shas"]), (empty, []))

    def test_sends_only_named(self):
        a, b = self.commit({"F": text(l1="a")}), self.commit({"G": text(l1="b")})
        p = self.send(b)
        self.assertPushed(p, b)
        self.assertEqual((self.show("F"), self.show("G")), (text().encode(), text(l1="b").encode()))
        self.assertIn(a[:12], p.out)

    def test_non_default_branch_needs_sha(self):
        a = self.commit({"F": text(l1="a")}, parent=self.base, ref="refs/heads/topic")
        git(self.r, "symbolic-ref", "HEAD", "refs/heads/topic")
        self.assertEqual(self.run_tool("--from", self.r.as_posix(), "--session", SID).returncode, 2)
        self.assertEqual(self.origin(), self.base)
        self.assertPushed(self.send(a), a)
        self.assertEqual(self.origin(), a)
        self.assertEqual(git(self.o, "for-each-ref", "--format=%(refname)"), "refs/heads/main")

    def test_rebuilt_commit_identity_from_config(self):
        a = self.commit({"F": text(l1="a")})
        self.advance()
        self.assertPushed(self.send(a), a)
        self.assertEqual(git(self.o, "log", "-1", "--format=%an %ae %at|%cn %ce", "main"),
                         "author author@example.com 1700000000|me me@example.com")
        b = self.commit({"G": text(l1="b")})
        git(self.r, "config", "--unset", "user.email")
        git(self.r, "config", "user.useConfigOnly", "true")
        self.assertFailed(self.send(b), "名義", "user.email", tip=self.origin())


class Names(Base):
    """名指しの扱い。"""

    def test_nothing_to_push(self):
        self.assertNothing(self.send(self.base), self.base)

    def test_no_sha_exit2_in_order1(self):
        self.commit({"F": text(l1="a")})
        p = self.run_tool("--from", self.r.as_posix(), "--session", SID)
        self.assertEqual((p.returncode, self.origin()), (2, self.base))
        self.assertIn("--sha で名指しする", p.err)

    def test_sha_not_ancestor_exit2(self):
        mine = self.commit({"F": text(l1="a")})
        side = self.commit({"G": text(l1="s")}, parent=self.base, ref="refs/heads/side")
        for bad in (side, "f" * 40, "no-such-name", git(self.r, "rev-parse", "HEAD:F")):
            with self.subTest(bad=bad):
                p = self.send(mine, bad)
                self.assertEqual((p.returncode, self.origin()), (2, self.base))
                self.assertIn(bad[:12], p.err)

    def test_bad_from_or_origin_exit2(self):
        a = self.commit({"F": text(l1="a")})
        plain = self.tmp / "plain"
        plain.mkdir()
        for src in (plain, self.tmp / "none"):
            with self.subTest(src=src.name):
                p = self.send(a, src=src, env={"GIT_CEILING_DIRECTORIES": str(self.tmp)})
                self.assertEqual((p.returncode, self.origin()), (2, self.base))
                self.assertIn("--from", p.err)
        self.assertEqual(self.run_tool("--session", SID, "--sha", a).returncode, 2)
        git(self.r, "remote", "rename", "origin", "other")
        p = self.send(a)
        self.assertEqual((p.returncode, self.origin(), self.result_file.exists()), (2, self.base, False))
        self.assertIn("origin", p.err)

    def test_default_branch_asked_or_exit2(self):
        a = self.commit({"F": text(l1="a")})
        git(self.r, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
        self.assertPushed(self.send(a), a)
        b = self.commit({"G": text(l1="b")})
        git(self.o, "symbolic-ref", "HEAD", "refs/heads/none")
        git(self.r, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD", ok=False)    # git 2.48 からは fetch が作り直しうる
        self.assertNotEqual(git(self.r, "symbolic-ref", "-q", "refs/remotes/origin/HEAD", ok=False).returncode, 0)
        p = self.send(b)
        self.assertEqual((p.returncode, self.origin()), (2, a))
        self.assertIn("既定の branch", p.err)
        git(self.r, "remote", "set-url", "origin", (self.tmp / "gone.git").as_posix())
        p = self.send(b)
        self.assertEqual(p.returncode, 2)
        self.assertIn("git ls-remote", p.err)       # 問い合わせの失敗と、決まっていないことを分ける
        self.assertNotIn("set-head", p.err)

    def test_bad_numbers_exit2(self):
        a = self.commit({"F": text(l1="a")})
        for opt, bad in (("--max-attempts", ("0", "-1", "x")), ("--wait-minutes", ("-1", "x", "nan")),
                         ("--deadline-minutes", ("0", "-1", "nan"))):
            for v in bad:
                with self.subTest(opt=opt, v=v):
                    self.assertEqual(self.send(a, extra=("%s=%s" % (opt, v),)).returncode, 2)
        self.assertEqual((self.origin(), self.result_file.exists()), (self.base, False))

    def test_session_name_missing_or_malformed_is_unknown(self):
        self.result_file = self.r / ".git" / "push-queue-result-_unknown.json"
        for i, (args, env) in enumerate(((("--session", "../x"), {}), ((), {}), ((), {"CLAUDE_CODE_SESSION_ID": "_x"}))):
            with self.subTest(args=args, env=env):
                a = self.commit({"F": text(l1="a%d" % i)})
                self.assertPushed(self.run_tool("--from", self.r.as_posix(), *args, "--sha", a, env=env), a)
        self.assertEqual([p.name for p in self.r.rglob("*push-queue-result*")], [self.result_file.name])
        self.result_file = self.r / ".git" / "push-queue-result-env1.json"
        a = self.commit({"G": text(l1="g")})
        self.assertPushed(self.run_tool("--from", self.r.as_posix(), "--sha", a, env={"CLAUDE_CODE_SESSION_ID": "env1"}), a)

    def test_exit2_writes_no_result(self):
        self.result_file.write_text("前の記録", encoding="utf-8")
        self.assertEqual(self.send("f" * 40).returncode, 2)
        self.assertEqual(self.run_tool("--from", self.r.as_posix(), "--session", SID).returncode, 2)
        self.assertEqual(self.result_file.read_text(encoding="utf-8"), "前の記録")

    def test_named_in_origin_treated_as_sent(self):
        a = self.commit({"F": text(l1="a")})
        self.assertPushed(self.send(a), a)
        p = self.send(a)
        self.assertNothing(p, a)
        self.assertRegex(p.out, "%s.*%s" % (SENT, a[:12]))
        b = self.commit({"G": text(l1="b")})
        p = self.send(a, b)
        self.assertPushed(p, b)
        self.assertEqual(self.origin(), b)
        self.assertRegex(p.out, "%s.*%s" % (SENT, a[:12]))

    def test_named_already_sent_skipped(self):
        a = self.commit({"F": text(l1="a")})
        up = self.advance({"F": text(l1="直した a")}, msg="m\n\n(cherry picked from commit %s)" % a)
        p = self.send(a)
        self.assertNothing(p, up)
        self.assertRegex(p.out, "%s.*%s" % (SENT, a[:12]))
        b = self.commit({"G": text(l1="b")})
        self.assertPushed(self.send(a, b), b)
        self.assertEqual((self.show("F"), self.show("G")), (text(l1="直した a").encode(), text(l1="b").encode()))

    def test_named_whitespace_only_change_is_sent(self):
        cases = {"字下げ": ({"F": text(l1="    a")}, {"F": text(l1="  a")}, "F"),
                 "改行の形": ({"N": b"a\r\nb\r\n"}, {"N": b"a\nb\n"}, "N")}
        for name, (mine, theirs, path) in cases.items():
            with self.subTest(name=name):
                git(self.r, "update-ref", "refs/heads/main", self.base)
                git(self.o, "update-ref", "refs/heads/main", self.base)
                a, up = self.commit(mine), self.advance(theirs)
                git(self.r, "fetch", "-q", "origin", "+main:refs/remotes/origin/main")
                self.assertEqual(git(self.r, "cherry", "origin/main", "HEAD"), "- " + a)  # 前提: git cherry だけでは見分けない
                p = self.send(a)
                self.assertFailed(p, "ぶつか", path, tip=up)
                self.assertNotIn(SENT, p.out)
        git(self.r, "update-ref", "refs/heads/main", self.base)
        git(self.o, "update-ref", "refs/heads/main", self.base)
        a, up = self.commit({"F": text(l1="same")}), self.advance({"F": text(l1="same")}, msg="別の題")
        p = self.send(a)
        self.assertNothing(p, up)
        self.assertRegex(p.out, "%s.*%s" % (SENT, a[:12]))

    def split_in_origin(self):
        """自分の 1 commit と同じ変更が、origin には 2 つの commit に分かれて入った形。"""
        a = self.commit({"F": text(l1="a", l12="z")})
        self.advance({"F": text(l1="a")})
        return a, self.advance({"F": text(l1="a", l12="z")})

    def test_already_in_origin_dropped(self):
        a, up = self.split_in_origin()
        p = self.send(a)
        self.assertNothing(p, up)
        self.assertEqual((self.result()["candidates"], self.result()["dropped_shas"]), ([a], [a]))
        self.assertNotIn(SENT, p.out)

    def test_dropped_shas_carried_over(self):
        a, up = self.split_in_origin()
        self.send(a)
        rec = self.result()
        rec["dropped_shas"].append(self.base)     # origin に入っている sha
        self.result_file.write_text(json.dumps(rec), encoding="utf-8")
        bad = self.commit({"F": text(l1="ぶつかる", l12="z")}, parent=self.base)
        git(self.r, "update-ref", "refs/heads/main", self.commit({"G": text(l2="k")}, parent=a, merge=bad))
        self.assertFailed(self.send(bad), "ぶつか", "F", tip=up)
        self.assertEqual(self.result()["dropped_shas"], [a])
        good = self.commit({"sub/H": text(l1="h")})
        self.assertPushed(self.send(good), good)
        self.assertEqual(self.result()["dropped_shas"], [a])

    def test_dropped_and_response_lost_is_nothing(self):
        o, more = self.o.as_posix(), self.tmp / "more"
        more.write_bytes(stream({"up": "u\n"}, "refs/heads/main^0", "refs/heads/main", None, "upstream"))
        for after, added in (("", 1), ("git --git-dir='%s' fast-import --quiet < '%s'; " % (o, more.as_posix()), 2)):
            with self.subTest(added=added):
                self.sync()
                a, _ = self.split_in_origin()
                b = self.commit({"G": text(l1="b%d" % added)})
                n = int(git(self.o, "rev-list", "--count", "main"))
                (self.tmp / "count").unlink(missing_ok=True)
                # hook の中で同じ sha を先に届けてから（2 回目は、別の session が続けて origin を進めてから）、push を失敗させる
                self.pre_push(then="while read x sha b c; do git push -q --no-verify '%s' \"$sha:refs/heads/main\" </dev/null; done; %sexit 1" % (o, after))
                p = self.send(a, b)
                self.assertEqual((int(git(self.o, "rev-list", "--count", "main")), self.pushes()), (n + added, 1))
                self.assertNothing(p, self.origin())
                self.assertEqual(self.result()["dropped_shas"], [a])
                self.advance({"F": text()})

    def test_dropped_and_push_refused_fails(self):
        a, up = self.split_in_origin()
        b = self.commit({"G": text(l1="b")})
        self.pre_push(then="echo 'hook の拒否' >&2; exit 1")
        self.assertFailed(self.send(a, b), "git push", "hook の拒否", tip=up)
        self.assertEqual((self.pushes(), self.result()["dropped_shas"]), (1, [a]))

    def test_push_response_lost_not_sent_twice(self):
        for way in ("元の sha", "作り直し"):
            with self.subTest(way=way):
                a = self.commit({"F": text(l1=way)}, parent=self.origin() if way == "作り直し" else None)
                if way == "作り直し":
                    self.advance()
                (self.tmp / "count").unlink(missing_ok=True)
                # hook の中で同じ sha を先に届ける。後に続く本物の push は、origin の位置が変わったので失敗を返す
                self.pre_push(then="while read a sha b c; do git push -q --no-verify '%s' \"$sha:refs/heads/main\" </dev/null; done" % self.o.as_posix())
                n = int(git(self.o, "rev-list", "--count", "main"))
                p = self.send(a)
                self.assertNothing(p, self.origin())
                self.assertEqual(int(git(self.o, "rev-list", "--count", "main")), n + 1)
                self.assertEqual(self.show("F"), text(l1=way).encode())
                self.assertEqual(self.pushes(), 1)
                git(self.r, "fetch", "-q", "origin")


class Merges(Base):
    """merge commit・root commit。"""

    def merged(self, edit=None, x="x"):
        """自分の x と origin の先頭を merge した HEAD。edit は merge の中で手で直した file。"""
        sha = self.commit({"F": text(l1=x)}, msg="ふつうの題")
        self.up = self.advance({"G": text(l1="up " + x)})
        git(self.r, "fetch", "-q", "origin")
        return sha, self.commit({"G": text(l1="up " + x), **(edit or {})}, parent=sha, merge=self.up, msg="取り込みの題")

    def test_merge_in_target_stops(self):
        for name, line, edit in (("自動の merge のまま", "x1", None), ("手で直した merge", "x2", {"F": text(l1="x2", l12="手")})):
            with self.subTest(name=name):
                self.sync()
                x, m = self.merged(edit, line)
                before = (git(self.r, "for-each-ref", "refs/heads"), git(self.r, "status", "--porcelain"))
                p = self.send(x, m)
                reason = self.assertFailed(p, m, "取り込みの題", "人に聞", tip=self.up)
                self.assertTrue(reason.startswith("merge で止まった"), reason)
                self.assertEqual((git(self.r, "for-each-ref", "refs/heads"), git(self.r, "status", "--porcelain")), before)
                cmd = re.search(r"--sha ([0-9a-f ]+)", reason).group(1).split()
                self.assertEqual(cmd, [x])
                self.assertPushed(self.send(*cmd), x)
                self.assertEqual(self.show("F"), text(l1=line).encode())
                self.assertEqual(git(self.o, "rev-list", "--merges", "--count", "main"), "0")

    def test_merge_only_target_offers_no_command(self):
        _, m = self.merged()
        reason = self.assertFailed(self.send(m), "merge で止まった", "送れるふつうの commit は残っていない", tip=self.up)
        self.assertNotIn("--sha", reason)

    def test_merge_already_sent_not_target(self):
        _, m = self.merged()
        git(self.r, "push", "-q", "origin", "main")
        b = self.commit({"sub/H": text(l1="b")})
        p = self.send(m, b)
        self.assertPushed(p, b)
        self.assertEqual(self.origin(), b)
        self.assertRegex(p.out, "%s.*%s" % (SENT, m[:12]))

    def test_both_sides_of_merge_all_sent(self):
        a1 = self.commit({"F": text(l1="a1")})
        b1 = self.commit({"G": text(l1="b1")}, parent=self.base, ref="refs/heads/side")
        self.commit({"G": text(l1="b1")}, parent=a1, merge=b1)
        r = self.assertPushed(self.send(a1, b1), *[c for c in reversed(git(self.r, "rev-list", "--topo-order", "HEAD").split()) if c in (a1, b1)])
        self.assertEqual((self.show("F"), self.show("G")), (text(l1="a1").encode(), text(l1="b1").encode()))
        self.assertEqual(len(r["pushed_shas"]), 2)

    def test_both_sides_of_merge_all_or_nothing(self):
        a1 = self.commit({"F": text(l1="a1")})
        b1 = self.commit({"G": text(l1="b1")}, parent=self.base, ref="refs/heads/side")
        self.commit({"G": text(l1="b1")}, parent=a1, merge=b1)
        up = self.advance({"G": text(l1="先")})
        self.assertFailed(self.send(a1, b1), "ぶつか", "G", tip=up)

    def test_unnamed_merge_in_range_is_listed(self):
        x, m = self.merged({"F": text(l1="手で直した")})
        c = self.commit({"F": text(l1="手で直した", l12="c")})
        p = self.send(x, c)
        self.assertPushed(p, x, c)
        self.assertEqual(self.show("F"), text(l1="x", l12="c").encode())
        self.assertRegex(p.out, "送らない commit.*%s.*重なりを見ていない" % m[:12])

    def test_subject_masked_before_cut(self):
        url = "https://user:secret@example.com/x"
        for kept in (13, 16, 20):       # 題の終わりの 80 字目が、URL の "user:secret@" の中に来る
            with self.subTest(kept=kept):
                self.sync()
                side = self.commit({"G": text(l1=str(kept))}, ref="refs/heads/side", parent=self.base)
                m = self.commit({"F": text(l1=str(kept))}, merge=side, msg="x" * (80 - kept - 1) + " " + url)
                p = self.send(m)
                self.assertNotIn("user", self.assertFailed(p, "merge で止まった") + p.out + p.err)

    def test_subjects_masked_in_output(self):
        at = "https://user:secret@example.com/x"
        a = self.commit({"F": text(l1="a")})
        b = self.commit({"G": text(l1="b")}, msg="残す " + at)
        p = self.send(a)
        self.assertPushed(p, a)
        self.assertIn("送らない commit: %s 残す" % b, p.out)
        self.assertNotIn("secret", p.out + p.err)

    def test_mask_takes_password_with_at_sign(self):
        self.assertEqual(load_tool().mask("x https://user:p@ss@example.com/a@b y"), "x https://***@example.com/a@b y")

    def test_root_commit_refused(self):
        root = self.commit({"R": "r\n"}, ref="refs/heads/orphan", parent=None, msg="根")
        a = self.commit({"F": text(l1="a")})
        self.commit({"R": "r\n"}, parent=a, merge=root)
        reason = self.assertFailed(self.send(a, root), "root commit", root, "--sha " + a)
        self.assertNotIn("merge で止まった", reason)


class Overlap(Base):
    """送らない他の担当の commit との重なり。"""

    def check(self, path, old, new, src=None):
        """他の担当が path を new にし、自分がそれを old へ戻した → 送らない。"""
        if old != text():
            self.advance({path: old})
            self.sync()
        tip = self.origin()
        foreign = self.commit({path: new})
        mine = self.commit({path: old, "other": "o\n"})
        return self.assertFailed(self.send(mine, src=src), foreign, "--sha", path, tip=tip)

    def test_foreign_overlap_text_fails(self):
        self.check("F", text(), text(l1="他の担当"))

    def test_foreign_overlap_dashdash_line_fails(self):
        self.check("F", text(l1="-- a"), text(l1="-- b"))

    def test_foreign_overlap_binary_fails(self):
        self.check("bin", b"\0\1\2", b"\0\3\4")

    def test_foreign_overlap_exec_mode_fails(self):
        self.check("run.sh", ("100644", "x\n"), ("100755", "x\n"))

    def test_foreign_overlap_japanese_name_fails(self):
        self.check("日本語 の名前.txt", text(l2="元"), text(l2="他"))

    def test_foreign_overlap_from_subdir_fails(self):
        self.check("F", text(), text(l1="他の担当"), src=self.r / "sub")

    def test_foreign_overlap_distant_lines_sent(self):
        self.commit({"F": text(l1="他の担当")})
        mine = self.commit({"F": text(l1="他の担当", l12="自分")})
        self.assertPushed(self.send(mine), mine)
        self.assertEqual(self.show("F"), text(l12="自分").encode())

    def test_sha_names_foreign(self):
        foreign, mine = self.commit({"F": text(l1="x")}), self.commit({"F": text()})
        self.assertFailed(self.send(mine), "--sha %s %s" % (foreign, mine))
        self.assertPushed(self.send(mine, foreign), foreign, mine)
        self.assertEqual(self.origin(), mine)

    def test_diff_ignores_user_config(self):
        for k, v in (("diff.external", "false"), ("diff.noprefix", "true"), ("diff.mnemonicPrefix", "true"),
                     ("diff.renames", "copies"), ("color.ui", "always")):
            git(self.r, "config", k, v)
        foreign = self.commit({"F": text(l1="x")})
        self.assertFailed(self.send(self.commit({"F": text(), "G": text(l1="g")})), foreign)
        git(self.r, "update-ref", "refs/heads/main", foreign)
        mine = self.commit({"F": text(l1="x", l12="自分")})
        self.assertPushed(self.send(mine), mine)
        self.assertEqual(self.show("F"), text(l12="自分").encode())


class SameContent(Base):
    """same_content_paths。"""

    def setUp(self):
        super().setUp()
        self.config({"same_content_paths": [".claude/skills/"]})

    def test_same_content_paths_diverged_fails(self):
        a = self.commit({SKILL: text(l1="a")})
        up = self.advance({"G": text(l1="関係ない")})
        self.assertPushed(self.send(a), a)
        b = self.commit({SKILL: text(l1="a", l12="b")})
        up = self.advance({".claude/skills/foo/a.txt": "origin で進んだ\n"})
        self.assertFailed(self.send(b), ".claude/skills/foo/", tip=up)

    def test_same_content_paths_diverged_during_attempt_fails(self):
        a = self.commit({SKILL: text(l1="a")})
        self.pre_push(stream({".claude/skills/foo/a.txt": "途中で進んだ\n"}, "refs/heads/main^0"))
        p = self.send(a)
        self.assertEqual((p.returncode, self.pushes()), (1, 1))
        self.assertEqual(self.result()["status"], "failed")
        self.assertIn(".claude/skills/foo/", self.result()["reason"])
        self.assertEqual(self.show(SKILL), text().encode())

    def test_same_content_paths_reason_split(self):
        a = self.commit({SKILL: text(l1="a")})
        up = self.advance({".claude/skills/foo/a.txt": "origin\n"})
        reason = self.assertFailed(self.send(a), "origin で", "git worktree add --detach", "レビュー", tip=up)
        self.assertNotIn("一緒に名指し", reason)
        git(self.o, "update-ref", "refs/heads/main", self.base)
        foreign = self.commit({".claude/skills/foo/a.txt": "他の担当\n"})
        reason = self.assertFailed(self.send(a), "一緒に名指し", "--sha %s %s" % (a, foreign))
        self.assertNotIn("origin で", reason)

    def test_same_content_paths_changed_by_merge_is_not_named(self):
        a = self.commit({SKILL: text(l1="a")})
        up = self.advance()
        git(self.r, "fetch", "-q", "origin")
        m = self.commit({".claude/skills/foo/a.txt": "merge の中の直し\n"}, parent=a, merge=up)
        reason = self.assertFailed(self.send(a), m, "git worktree add --detach", tip=up)
        self.assertNotIn("--sha %s %s" % (a, m), reason)

    def test_original_sha_still_checked(self):
        a = self.commit({SKILL: text(l1="a")})
        above = self.commit({SKILL: text(l1="a", l12="上の commit")})
        self.assertFailed(self.send(a), ".claude/skills/foo/", above)

    def test_same_content_paths_from_origin_config(self):
        (self.r / CFG).unlink()
        a = self.commit({SKILL: text(l1="a")})
        up = self.advance({CFG: json.dumps({"same_content_paths": [".claude/skills/"]}), ".claude/skills/foo/a.txt": "origin\n"})
        self.assertFailed(self.send(a), ".claude/skills/foo/", tip=up)
        self.config({"same_content_paths": []})         # 両方にあれば origin の版
        self.assertFailed(self.send(a), ".claude/skills/foo/", tip=up)

    def test_shared_dir_not_compared(self):
        a = self.commit({SHARED: text(l12="自分")})
        self.advance({SHARED: text(l1="origin")})
        self.commit({SHARED: text(l6="他の担当", l12="自分")})
        self.assertPushed(self.send(a), a)
        self.assertEqual(self.show(SHARED), text(l1="origin", l12="自分").encode())
        git(self.r, "update-ref", "refs/heads/main", self.base)
        b, up = self.commit({SKILL: text(l12="自分")}), self.advance({SKILL: text(l1="origin")})
        self.assertFailed(self.send(b), ".claude/skills/foo/", tip=up)


class Config(Base):
    """設定 .claude/push-queue.json。"""

    def both_sides(self, data, *needles):
        """設定を作業ツリーだけ・origin だけに置いた時、どちらも送らない。"""
        a = self.commit({"F": text(l1="a")})
        self.config(data)
        self.assertFailed(self.send(a), *needles)
        (self.r / CFG).unlink()
        up = self.advance({CFG: data if isinstance(data, str) else json.dumps(data)})
        self.assertFailed(self.send(a), *needles, tip=up)

    def test_config_json_broken_fails(self):
        self.both_sides("{", CFG)

    def test_config_schema_strict(self):
        a = self.commit({"F": text(l1="a")})
        for data, key in (({"sensitive_chek": {}}, "sensitive_chek"), ({"same_content_paths": "x/"}, "same_content_paths"),
                          ({"same_content_paths": [1]}, "same_content_paths"), ({"same_content_paths": ["x"]}, "same_content_paths"),
                          ({"same_content_paths": ["../x/"]}, "same_content_paths"), ({"same_content_paths": ["/x/"]}, "same_content_paths"),
                          ({"same_content_paths": ["C:/x/"]}, "same_content_paths"), ([], CFG)):
            with self.subTest(data=data):
                self.config(data)
                self.assertFailed(self.send(a), key)
        self.config({})
        self.assertPushed(self.send(a), a)

    def test_config_schema_error_precedes_unsupported_in_order1(self):
        a = self.commit({"F": text(l1="a")})
        self.config({"sensitive_check": {}, "zzz": 1})
        self.assertNotIn("機微情報の検査を持たない", self.assertFailed(self.send(a), "zzz"))
        self.config({"sensitive_check": 5})
        self.assertFailed(self.send(a), "この版は機微情報の検査を持たない")

    def test_sensitive_check_unsupported_in_order1(self):
        self.both_sides({"sensitive_check": {"patterns": "p.json"}}, "この版は機微情報の検査を持たない")

    def test_warns_when_sensitive_check_absent(self):
        a = self.commit({"F": text(l1="a")})
        p = self.send(a)
        r = self.assertPushed(p, a)
        self.assertEqual(r["warnings"], ["機微情報の検査は掛けていない（設定に sensitive_check が無い）"])
        self.assertIn(r["warnings"][0], p.out)


class Failures(Base):
    """失敗・時間の上限・記録。"""

    def test_conflict_fails(self):
        a, up = self.commit({"F": text(l1="a")}), self.advance({"F": text(l1="先")})
        self.assertFailed(self.send(a), "ぶつか", a, "F", "git worktree add --detach", tip=up)

    def test_fetch_failure_fails(self):
        a = self.commit({"F": text(l1="a")})
        git(self.r, "remote", "set-url", "origin", (self.tmp / "gone.git").as_posix())
        p = self.send(a)
        self.assertEqual((p.returncode, self.origin()), (1, self.base), p.err)
        r = self.result()
        self.assertEqual((r["status"], r["candidates"], r["pushed_shas"], r["origin_sha"]), ("failed", [], [], ""))
        self.assertIn("git fetch", r["reason"])

    def test_pre_push_hook_failure_fails(self):
        a = self.commit({"F": text(l1="a")})
        self.pre_push(then="for i in $(seq 300); do echo 0123456789; done; echo 'だめ https://user:secret@example.com/x' >&2; exit 1")
        p = self.send(a)
        reason = self.assertFailed(p, "だめ", "https://***@example.com/x")
        self.assertNotIn("secret", reason + p.out + p.err)
        self.assertEqual(self.pushes(), 1)      # hook の拒否はやり直さない

    def test_credentials_masked_before_cut(self):
        a = self.commit({"F": text(l1="a")})
        after = "error: failed to push some refs to '%s'" % self.o.as_posix()     # git が最後に足す行
        for kept in (23, 26, 29):       # 終わりの 1500 字の頭が、URL の "//user:secret@" の中に来る
            pad = 1500 - kept - len(after) - 1
            with self.subTest(kept=kept):
                self.pre_push(then="echo https://user:secret@example.com/x >&2; printf '%%0%dd\\n' 0 >&2; exit 1" % pad)
                p = self.send(a)
                self.assertNotIn("secret", self.assertFailed(p) + p.out + p.err)

    def test_server_rule_rejection_not_retried(self):
        a = self.commit({"F": text(l1="a")})
        self.pre_push()
        hook = self.o / "hooks" / "pre-receive"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho 'server の規則で断る'\nexit 1\n", encoding="utf-8", newline="\n")
        hook.chmod(0o755)
        reason = self.assertFailed(self.send(a), "server の規則で断る")
        self.assertNotIn("回試した", reason)
        self.assertEqual(self.pushes(), 1)

    def test_hook_output_words_not_taken_as_rejection(self):
        a = self.commit({"F": text(l1="a")})
        for said in ("echo '[rejected] fetch first, cannot lock ref' >&2", "echo '! [rejected] fetch first'",
                     "printf '!\\tnot a ref line\\t[rejected] (fetch first)\\n'"):
            with self.subTest(said=said):
                (self.tmp / "count").unlink(missing_ok=True)
                self.pre_push(then=said + "; exit 1")
                self.assertFailed(self.send(a), "fetch first")
                self.assertEqual(self.pushes(), 1)

    def send_patched(self, change, *shas):
        """別の process で道具を読み込み（名前は m）、change で一部を差し替えてから送る。"""
        code = ("import sys\nsys.path.insert(0, sys.argv[1])\nimport push_own_commits as m\n%s\nsys.exit(m.main(sys.argv[2:]))" % change)
        p = subprocess.run([sys.executable, "-c", code, str(TOOL.parent), "--from", self.r.as_posix(), "--session", SID, "--sha", *shas],
                           capture_output=True, env=ENV, cwd=str(self.tmp), timeout=300)
        p.out, p.err, self.stamp = p.stdout.decode("utf-8"), p.stderr.decode("utf-8"), None
        return p

    def test_push_timeout_after_delivery_is_sent(self):
        a = self.commit({"F": text(l1="a")})
        self.pre_push(then="while read x sha b c; do git push -q --no-verify '%s' \"$sha:refs/heads/main\" </dev/null; done; touch '%s'; sleep 90"
                      % (self.o.as_posix(), (self.tmp / "sent").as_posix()))
        p = self.send_patched("import subprocess, pathlib, test_push_own_commits as t\n"
                              "subprocess.Popen.wait = t.expire_after(pathlib.Path(%r), m.PUSH_SEC)" % str(self.tmp / "sent"), a)
        self.assertNothing(p, a)

    def test_push_failure_reason_kept_when_fetch_fails(self):
        a = self.commit({"F": text(l1="a")})
        self.pre_push(then="git -C '%s' remote set-url origin '%s'; echo 'push の失敗の文' >&2; exit 1"
                      % (self.r.as_posix(), (self.tmp / "gone.git").as_posix()))
        p = self.send(a)
        self.assertEqual(p.returncode, 1, p.err)
        for word in ("push の失敗の文", "git fetch", "届いたかを確かめられない"):
            self.assertIn(word, self.result()["reason"])

    def test_push_failure_reason_kept_when_ancestor_check_fails(self):
        a = self.commit({"F": text(l1="a")})
        self.pre_push(then="echo 'push の失敗の文' >&2; exit 1")
        for how, said in (("return 128, b'', 'fatal: 壊れた'", "壊れた"),
                          ("raise m.Failed('git merge-base が 600 秒で終わらなかった')", "終わらなかった")):
            with self.subTest(how=how):
                p = self.send_patched("run, seen = m.Git.run, []\n"
                                      "def f(self, *a, **k):\n    seen.extend(a[:1])\n"
                                      "    if a[:2] == ('merge-base', '--is-ancestor') and 'push' in seen:\n        " + how + "\n"
                                      "    return run(self, *a, **k)\n"
                                      "m.Git.run = f", a)
                self.assertEqual((p.returncode, self.origin()), (1, self.base), p.err)
                for word in ("push の失敗の文", "届いたかを確かめられない", said):
                    self.assertIn(word, self.result()["reason"])

    def test_failure_reason_on_stderr(self):
        a = self.commit({"F": text(l1="a")})
        self.advance({"F": text(l1="先")})
        for extra in ((), ("--dry-run",)):
            with self.subTest(extra=extra):
                p = self.send(a, extra=extra)
                self.assertEqual(p.returncode, 1)
                self.assertIn("ぶつか", p.err)

    def test_guide_quotes_path_with_apostrophe(self):
        a = self.commit({"F": text(l1="a")})
        up = self.advance({"F": text(l1="先")})
        moved = self.tmp / "it's"
        self.r.rename(moved)
        self.r, self.result_file = moved, moved / ".git" / self.result_file.name
        quoted = "'%s'" % (moved.as_posix() + "/.tmp/push-queue/" + a[:12]).replace("'", "'\"'\"'")
        self.assertFailed(self.send(a), "git worktree add --detach " + quoted, "git worktree remove " + quoted, tip=up)

    def test_max_attempts_fails(self):
        a = self.commit({"F": text(l1="a")})
        self.pre_push(*[stream({"up%d" % i: "u\n"}, "refs/heads/main^0") for i in range(4)])
        p = self.send(a, extra=("--max-attempts", "2"))
        self.assertEqual((p.returncode, self.pushes()), (1, 2))
        self.assertEqual(self.result()["status"], "failed")
        self.assertIn("2 回", self.result()["reason"])
        self.assertRegex(self.result()["reason"], r"! .*refs/heads/main.*rejected\]")      # 最後に拒まれた文を残す
        self.assertEqual(self.show("F"), text().encode())

    def test_deadline(self):
        a = self.commit({"F": text(l1="a")})
        self.pre_push()
        for m in ("85", "90"):
            self.assertFailed(self.send(a, extra=("--deadline-minutes", m)), m + " 分", seen=False)
        self.assertEqual(self.pushes(), 0)
        self.assertPushed(self.send(a, extra=("--deadline-minutes", "95")), a)

    def test_git_version_too_old_exit2(self):
        a = self.commit({"F": text(l1="a")})
        fake = lambda v: {"PUSH_QUEUE_TEST": "1", "PUSH_QUEUE_TEST_GIT_VERSION": "git version " + v}  # noqa: E731
        p = self.send(a, env=fake("2.39.5.windows.1"))
        self.assertEqual((p.returncode, self.origin(), self.result_file.exists()), (2, self.base, False))
        self.assertIn("2.40", p.err)
        self.assertPushed(self.send(a, env=fake("2.40.0")), a)

    def boom(self, where):
        return {"PUSH_QUEUE_TEST": "1", "PUSH_QUEUE_TEST_RAISE": where}

    def test_unexpected_exception_exit4(self):
        a = self.commit({"F": text(l1="a")})
        p = self.send(a, env=self.boom("after_lock"))
        self.assertEqual((p.returncode, self.origin()), (4, self.base))
        r = self.result()
        self.assertEqual((r["status"], r["reason"]), ("failed", "想定外の例外: RuntimeError"))
        logs = list((self.r / ".git").glob("push-queue-log-%s-*.txt" % SID))
        self.assertEqual(len(logs), 1)
        log = logs[0].read_text(encoding="utf-8")
        self.assertIn("https://***@example.com", log)
        self.assertNotIn("secret", log + p.out + p.err)
        self.assertIn(logs[0].name, p.err)

    def test_pushed_kept_when_write_fails_once(self):
        a = self.commit({"F": text(l1="a")})
        # 記録の 1 度目の書き込みだけが失敗する（置き換えを拒まれ続けた時など）
        fail_once = ("w, n = m.write_result, []\n"
                     "def once(*a):\n    n.append(1)\n    if len(n) == 1:\n        raise PermissionError(13, 'x')\n    w(*a)\n"
                     "m.write_result = once")
        for status, pushed in (("pushed", [a]), ("nothing", [])):       # 2 回目は送り済み
            with self.subTest(status=status):
                p = self.send_patched(fail_once, a)
                self.assertEqual((p.returncode, self.origin()), (4, a), p.err)
                r = self.result()
                self.assertEqual((r["status"], r["pushed_shas"], r["reason"]), (status, pushed, "想定外の例外: PermissionError"))

    def test_result_written_atomically(self):
        a = self.commit({"F": text(l1="a")})
        self.result_file.write_text('{"status": "pushed", "dropped_shas": []}', encoding="utf-8")
        before = sorted(p.name for p in (self.r / ".git").iterdir())
        self.assertEqual(self.send(a, env=self.boom("during_write")).returncode, 4)
        left = [p.name for p in (self.r / ".git").iterdir() if not p.name.startswith("push-queue-log-") and p.name != "push-queue.lock"]
        self.assertEqual(sorted(left), before)
        self.assertEqual(self.result_file.read_text(encoding="utf-8"), '{"status": "pushed", "dropped_shas": []}')

    def test_dry_run_does_not_push(self):
        a = self.commit({"F": text(l1="a")})
        self.result_file.write_text("前の記録", encoding="utf-8")
        p = self.send(a, extra=("--dry-run",))
        self.assertEqual((p.returncode, self.origin()), (0, self.base), p.err)
        r = json.loads(p.out.splitlines()[-1])
        self.assertEqual((r["status"], r["candidates"], r["pushed_shas"]), ("dry_run", [a], []))
        self.assertEqual(self.result_file.read_text(encoding="utf-8"), "前の記録")

    def test_dry_run_nothing_to_send(self):
        p = self.send(self.base, extra=("--dry-run",))
        self.assertEqual(p.returncode, 0, p.err)
        r = json.loads(p.out.splitlines()[-1])
        self.assertEqual((r["status"], r["candidates"], r["reason"]), ("dry_run", [], ""))
        self.assertFalse(self.result_file.exists())

    def test_dry_run_reports_expected_failure(self):
        self.config({"same_content_paths": [".claude/skills/"]})
        up = self.advance({"F": text(l1="先"), ".claude/skills/foo/a.txt": "origin\n"})
        for files in ({"F": text(l1="a")}, {SKILL: text(l1="a")}):
            with self.subTest(files=list(files)):
                git(self.r, "update-ref", "refs/heads/main", self.base)
                a = self.commit(files)
                reason = self.assertFailed(self.send(a), tip=up)
                before = self.result_file.read_bytes()
                p = self.send(a, extra=("--dry-run",))
                r = json.loads(p.out.splitlines()[-1])
                self.assertEqual((p.returncode, r["status"], r["reason"]), (1, "dry_run", reason))
                self.assertEqual((self.result_file.read_bytes(), self.origin()), (before, up))


class Lock(Base):
    """順番待ち。"""

    def hold(self, exits=False):
        """別の process に lock を持たせる（標準入力を閉じると離す）。exits なら、持ったまま落とす。"""
        code = ("import importlib.util, os, sys, time\nfrom pathlib import Path\n"
                "s = importlib.util.spec_from_file_location('t', sys.argv[1]); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
                "k = m.QueueLock(Path(sys.argv[2])); k.acquire('other', 0); print('held', flush=True)\nsys.stdin.read(); k.release()\n")
        p = subprocess.Popen([sys.executable, "-c", code, str(TOOL), str(self.r / ".git" / "push-queue.lock")], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=ENV)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdin.close(), p.stdout.close(), p.stderr.close()))
        line = p.stdout.readline().strip()
        self.assertEqual(line, b"held", b"" if line else p.stderr.read())
        if exits:
            p.kill()
            p.wait()
        return p

    def test_lock_held_waits(self):
        a = self.commit({"F": text(l1="a")})
        self.hold()
        start = time.monotonic()
        p = self.send(a, extra=("--wait-minutes", "0.05"))
        self.assertEqual((p.returncode, self.origin()), (3, self.base), p.err)
        self.assertGreaterEqual(time.monotonic() - start, 3)

    def test_lock_released_while_waiting(self):
        a = self.commit({"F": text(l1="a")})
        other = self.hold()
        p = subprocess.Popen([sys.executable, str(TOOL), "--from", self.r.as_posix(), "--session", SID, "--sha", a, "--wait-minutes", "4"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=ENV, cwd=str(self.tmp))
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close(), p.stderr.close()))
        self.stamp, p.out = None, ""
        for line in p.stdout:           # 待っていると言うまで読んでから、lock を離させる
            p.out += line.decode("utf-8")
            if "順番待ち" in p.out:
                break
        self.assertIn("順番待ち", p.out)
        self.assertEqual(self.origin(), self.base)
        other.stdin.close()
        out, err = p.communicate(timeout=300)
        p.out, p.err = p.out + out.decode("utf-8"), err.decode("utf-8")
        self.assertPushed(p, a)

    def test_lock_from_dead_process_free(self):
        a = self.commit({"F": text(l1="a")})
        self.hold(exits=True)
        self.assertPushed(self.send(a, extra=("--wait-minutes", "0")), a)

    def test_no_lock_no_record(self):
        a = self.commit({"F": text(l1="a")})
        self.hold()
        self.result_file.write_text("持っている process の記録", encoding="utf-8")
        self.assertEqual(self.send(a, extra=("--wait-minutes", "0")).returncode, 3)
        self.assertEqual(self.send(a, env={"PUSH_QUEUE_TEST": "1", "PUSH_QUEUE_TEST_RAISE": "before_lock"}).returncode, 4)
        self.assertEqual(self.result_file.read_text(encoding="utf-8"), "持っている process の記録")

    def test_dry_run_does_not_wait(self):
        a = self.commit({"F": text(l1="a")})
        self.hold()
        p = self.send(a, extra=("--dry-run", "--wait-minutes", "0"))
        self.assertEqual((p.returncode, self.result_file.exists()), (0, False), p.err)


class Bounded(unittest.TestCase):
    def test_lock_error_other_than_held_is_not_waited(self):
        lock = "msvcrt.locking" if os.name == "nt" else "fcntl.lockf"
        with tempfile.TemporaryDirectory() as d, mock.patch(lock, side_effect=OSError(errno.ENOSYS, "x")), \
                mock.patch("time.sleep", side_effect=AssertionError("待った")):
            with self.assertRaises(OSError):
                load_tool().QueueLock(Path(d) / "lock").acquire("s", 0.05)

    def test_run_bounded_kills_tree(self):
        with tempfile.TemporaryDirectory() as d:
            mark = Path(d) / "beat"
            child = "import time, pathlib\nwhile True:\n    pathlib.Path(%r).write_text(str(time.time()), encoding='utf-8')\n    time.sleep(0.1)\n" % str(mark)
            parent = "import subprocess, sys\nsubprocess.run([sys.executable, '-c', %r])\n" % child
            with self.assertRaises(TimeoutError), mock.patch.object(subprocess.Popen, "wait", expire_after(mark, 7777)):
                load_tool().run_bounded([sys.executable, "-c", parent], Path(d), dict(os.environ), 7777)
            self.assertTrue(mark.exists())      # 孫が動いていた
            time.sleep(0.5)
            last = mark.read_text(encoding="utf-8")
            time.sleep(1)
            self.assertEqual(mark.read_text(encoding="utf-8"), last)


class Recovery(Base):
    """作り直しの手順（設計書 6 節）。"""

    def conflict(self):
        a, up = self.commit({"F": text(l1="a")}), self.advance({"F": text(l1="先")})
        return a, up, self.assertFailed(self.send(a), tip=up)

    def rebuild(self, a, place, *more):
        """理由に出た手順 1〜4 をそのまま行い、新しい sha を返す。"""
        git(self.r, "worktree", "add", "-q", "--detach", place, "origin/main")
        self.assertEqual(git(place, "cherry-pick", "--no-commit", a, ok=False).returncode, 1)
        Path(place, "F").write_bytes(text(l1="先と a").encode())
        git(place, "add", "--", "F")
        git(place, "commit", "-q", "-m", "直した", "-m", "(cherry picked from commit %s)" % a, *more)
        return git(place, "rev-parse", "HEAD")

    def test_recovery_rebuilt_counts_as_pushed(self):
        a, _, reason = self.conflict()
        place = self.place(reason)
        new = self.rebuild(a, place)
        self.assertPushed(self.send(new, src=Path(place)), new)
        self.assertEqual((self.origin(), self.show("F")), (new, text(l1="先と a").encode()))
        p = self.send(a)
        self.assertNothing(p, new)
        self.assertRegex(p.out, "%s.*%s" % (SENT, a[:12]))

    def test_guide_places_trailers_last(self):
        a, _, reason = self.conflict()
        self.assertRegex(reason, "Co-Authored-By.*最後に -m をもう 1 つ")
        place = self.place(reason)
        new = self.rebuild(a, place, "-m", "Co-Authored-By: A B <ab@example.com>")
        self.assertEqual(git(self.r, "log", "-1", "--format=%(trailers:key=Co-Authored-By,valueonly)", new), "A B <ab@example.com>")
        self.assertPushed(self.send(new, src=Path(place)), new)
        self.assertNothing(self.send(a), new)

    def test_rebuild_place_removed_after_push(self):
        a, _, reason = self.conflict()
        place = self.place(reason)
        self.assertIn("git worktree remove '%s'" % place, reason)
        new = self.rebuild(a, place)
        self.assertPushed(self.send(new, src=Path(place)), new)
        Path(place, "F").write_text("書きかけ", encoding="utf-8")
        self.assertNotEqual(git(self.r, "worktree", "remove", place, ok=False).returncode, 0)
        self.assertEqual(Path(place, "F").read_text(encoding="utf-8"), "書きかけ")
        git(place, "checkout", "-q", "--", "F")
        self.assertEqual(git(place, "status", "--porcelain"), "")
        git(self.r, "worktree", "remove", place)
        self.assertFalse(os.path.exists(place))

    def test_rebuild_place_is_absolute_and_untracked(self):
        a, up, reason = self.conflict()
        place = self.place(reason)
        self.assertRegex(place, r"^([A-Za-z]:/|/)")
        self.assertEqual(place, "%s/.tmp/push-queue/%s" % (self.r.as_posix(), a[:12]))
        self.assertEqual(git(self.r, "check-ignore", place), place)
        os.makedirs(place)
        reason = self.assertFailed(self.send(a), place, "残っている", "git worktree remove", tip=up)
        self.assertNotIn("git worktree add", reason)
        os.rmdir(place)
        (self.r / ".gitignore").unlink()
        reason = self.assertFailed(self.send(a), "無視されない", tip=up)
        self.assertNotIn("git worktree add", reason)

    # ---- repo の commit の前の hook
    def hygiene_env(self):
        """文書の検査の中身（この repo の index の中身と機械の速さで変わる）を外し、command の形だけを見る。"""
        fake = self.tmp / "fake_checker.py"
        fake.write_text("print('SUMMARY unregistered=0')\n", encoding="utf-8")
        return {"DOC_HYGIENE_CHECKER": str(fake), "DOC_HYGIENE_TIMEOUT_SEC": "100", "DOC_HYGIENE_DEADLINE_SEC": "200"}

    def hook(self, name, command, cwd=REPO, env=None):
        bash = next((c for c in ("C:/Program Files/Git/bin/bash.exe",) if os.path.exists(c)), shutil.which("bash"))
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": command}}
        p = subprocess.run([bash, (HOOKS / name).as_posix()], input=json.dumps(payload).encode(), capture_output=True, cwd=str(REPO),
                           env={**os.environ, "CLAUDE_PROJECT_DIR": str(REPO), **(env or {})}, timeout=300)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        out = p.stdout.decode("utf-8").strip()
        return (json.loads(out).get("hookSpecificOutput") or {}).get("permissionDecisionReason", "") if out else ""

    def fake_gate(self, code):
        """全件の検査が code を返す一時 repo（1 = 未レビューの skill が 1 つある）。"""
        root = self.tmp / "gate"
        d = root / ".claude" / "skills" / "review-skill" / "scripts"
        d.mkdir(parents=True)
        (d / "skill_review_gate.py").write_text(
            "import sys\nif '--githooks-status' in sys.argv: sys.exit(1)\nprint('NEEDS_REVIEW: other STALE')\nsys.exit(%d)\n" % code,
            encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(root)], check=True, env=ENV)
        return {"SKILL_REVIEW_REPO_ROOT": str(root), "SKILL_REVIEW_TIMEOUT_SEC": "60"}

    COMMIT = "git -C '%s' commit -m '直した' -m '(cherry picked from commit 0123456789012345678901234567890123456789)'"

    def test_recovery_commands_pass_repo_hooks(self):
        place, env = REPO.as_posix(), {**self.fake_gate(0), **self.hygiene_env()}
        commands = ("git worktree add --detach '%s' origin/main" % place, "git -C '%s' cherry-pick --no-commit 0123456789" % place,
                    "git -C '%s' add -- F" % place, self.COMMIT % place, "git worktree remove '%s'" % place)
        names = sorted(p.name for p in HOOKS.glob("pre-git-*.sh"))
        self.assertIn("pre-git-commit-identity-gate.sh", names)
        for name in names:
            for command in commands:
                with self.subTest(hook=name, command=command[:40]):
                    self.assertEqual(self.hook(name, command, env=env), "")

    def test_recovery_commit_blocked_by_unreviewed_skill(self):
        env, gate = self.fake_gate(1), "pre-git-skill-review-gate.sh"
        self.assertIn("other", self.hook(gate, self.COMMIT % REPO.as_posix(), env=env))
        self.assertIn("other", self.hook(gate, "git commit -m '直した'", cwd=self.r, env=env))
        # 道具の案内: この hook のある repo では、止まった時の 3 つの順を出す
        a, up, reason = self.conflict()
        self.assertNotIn("未レビューの skill", reason)
        (self.r / ".claude" / "hooks").mkdir()
        (self.r / ".claude" / "hooks" / gate).write_text("", encoding="utf-8")
        reason = self.assertFailed(self.send(a), "未レビューの skill", tip=up)
        order = [reason.index(w) for w in ("自分が変えた skill なら", "担当を尋ね", "1 時間以上")]
        self.assertEqual(order, sorted(order))


if __name__ == "__main__":
    unittest.main()
