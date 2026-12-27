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
needs_hooks = unittest.skipUnless(any(HOOKS.glob("pre-git-*.sh")), "この repo に .claude/hooks/pre-git-*.sh が無い")
SID = "s1"
CFG = ".claude/push-queue.json"
SKILL = ".claude/skills/foo/SKILL.md"
SHARED = ".claude/skills/_shared/x.json"
SENT = "送り済み"
NONE = {"unscanned": [], "sensitive": [], "reason": ""}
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


def who(mail, name=b"author"):
    return b"%s <%s> 1700000000 +0000" % (name, mail.encode())


AUTHOR = who("author@example.com")


def stream(files, parent, ref="refs/heads/main", merge=None, msg="m", author=AUTHOR, committer=AUTHOR):
    """1 つの commit を作る fast-import の入力。files の値は 文字列・bytes・(mode, 中身)・None（消す）。"""
    body = msg if isinstance(msg, bytes) else msg.encode()
    out = [b"commit %s\nmark :1\nauthor %s\ncommitter %s\ndata %d\n%s\n" % (ref.encode(), author, committer, len(body), body)]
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
        if mode == "160000":        # submodule の参照。中身は commit の sha
            out.append(b"M 160000 %s %s\n" % (data, path.encode()))
            continue
        out.append(b"M %s inline %s\ndata %d\n%s\n" % (mode.encode(), path.encode("utf-8", "surrogateescape"), len(data), data))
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
    accepted = NONE         # 結果の記録に入るはずの名指し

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
    def commit(self, files=None, parent=None, merge=None, ref="refs/heads/main", msg="m", repo=None, **people):
        repo = repo or self.r
        if parent is None and ref == "refs/heads/main":
            parent = "refs/heads/main^0"
        marks = self.tmp / "marks"
        git(repo, "fast-import", "--quiet", "--force", "--export-marks=" + marks.as_posix(),
            stdin=stream(files or {}, parent, ref, merge, msg, **people))
        return marks.read_text(encoding="utf-8").split()[1]

    def advance(self, files=None, msg="upstream"):
        """別の session が origin を先へ進める。"""
        return self.commit(files if files is not None else {"up": "%s\n" % time.time_ns()}, msg=msg, repo=self.o)

    def sync(self):
        """手元の main を origin の先頭に揃える。"""
        git(self.r, "fetch", "-q", "origin")
        git(self.r, "update-ref", "refs/heads/main", "refs/remotes/origin/main")

    def config(self, data, root=None):
        p = (root or self.r) / CFG
        p.parent.mkdir(exist_ok=True, parents=True)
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
        p = subprocess.run([sys.executable, "-S", str(TOOL), *map(str, args)], capture_output=True, env={**ENV, **(env or {})},
                           cwd=str(self.tmp), timeout=300)
        p.out, p.err = p.stdout.decode("utf-8"), p.stderr.decode("utf-8")
        return p

    def send(self, *shas, extra=(), src=None, env=None):
        return self.run_tool("--from", (src or self.r).as_posix(), "--session", SID, "--sha", *shas, *extra, env=env)

    def send_patched(self, change, *shas):
        """別の process で道具を読み込み（名前は m）、change で一部を差し替えてから送る。"""
        code = ("import sys\nsys.path.insert(0, sys.argv[1])\nimport push_own_commits as m\n%s\nsys.exit(m.main(sys.argv[2:]))" % change)
        p = subprocess.run([sys.executable, "-S", "-c", code, str(TOOL.parent), "--from", self.r.as_posix(), "--session", SID, "--sha", *shas],
                           capture_output=True, env=ENV, cwd=str(self.tmp), timeout=300)
        p.out, p.err, self.stamp = p.stdout.decode("utf-8"), p.stderr.decode("utf-8"), None
        return p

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
        self.assertEqual(r["accepted"], self.accepted)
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

    def test_warns_when_sensitive_check_absent(self):
        a = self.commit({"F": text(l1="a")})
        p = self.send(a)
        r = self.assertPushed(p, a)
        self.assertEqual(r["warnings"], ["機微情報の検査は掛けていない（設定に sensitive_check が無い）"])
        self.assertIn(r["warnings"][0], p.out)


IP, WORD = "192.0.2.3", "みほん商事"          # 文書用の IP と、架空の語
RULES = {"_meta": {"purpose": "見本"},
         "patterns": [{"id": "IPV4", "regex": r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "reason": "見本"},
                      {"id": "MAIL", "regex": r"[\w.+-]+@example\.com"}],
         "allow_regex": [r"^127\."], "path_exclude_regex": [r"^rules/"]}
CHECK = {"sensitive_check": {"patterns": "rules/p.json", "local_terms": "rules/terms.local.json"}}
UNSEEN = "中身を見ずに通した"


class Sensitive(Base):
    """機微情報の検査。"""

    def setUp(self):
        super().setUp()
        git(self.r, "config", "core.protectNTFS", "false")      # \ を含む path の commit を作るため
        self.config(CHECK)
        self.rules()
        self.terms({"terms": [WORD, "AcmeCo"]})

    def rules(self, data=RULES, root=None):
        p = (root or self.r) / "rules" / "p.json"
        p.parent.mkdir(exist_ok=True)
        p.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")

    def terms(self, data):
        (self.r / "rules" / "terms.local.json").write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def blob(self, path, rev="HEAD"):
        return git(self.r, "rev-parse", "%s:%s" % (rev, path))

    def scan(self, files, *needles, msg="m", extra=(), env=None):
        """origin の先頭の上に 1 つの commit を作って送る。needles があれば、それを全部含む理由で止まる。無ければ送れる。"""
        self.sync()
        a, tip = self.commit(files, msg=msg), self.origin()
        p = self.send(a, extra=extra, env=env)
        self.said = p.out
        if needles:
            return self.assertFailed(p, *needles, tip=tip)
        return self.assertPushed(p, a)

    # ---- 当たり
    def test_sensitive_hit_fails(self):
        reason = self.scan({"a.txt": "x %s\n" % IP, "b.txt": "x ACMEco\n", "ok.txt": "ふつう\n"}, "a.txt: IPV4", "b.txt: LOCAL_TERM",
                           "--accept-sensitive", "git worktree add --detach")
        self.assertIn(git(self.r, "rev-parse", "main"), reason)
        for word in (IP, "ACME", "ok.txt"):
            self.assertNotIn(word, reason)
        (self.r / "rules" / "terms.local.json").unlink()
        self.scan({"a.txt": "127.0.0.1\n", "b.txt": "x ACMEco\n"})

    def test_sensitive_allow_per_match(self):
        self.scan({"a.txt": "127.0.0.1 と %s\n" % IP}, "a.txt: IPV4")
        self.scan({"a.txt": "127.0.0.1 と 127.0.0.2\n"})

    def test_sensitive_hits_all_listed(self):
        a = self.commit({"a%02d.txt" % i: IP + "\n" for i in range(15)} | {"z.bin": b"\0"})
        b = self.commit({"b%02d.txt" % i: "x %s\n" % WORD for i in range(15)})
        p = self.send(a, b)
        reason = self.assertFailed(p, a, "a00.txt: IPV4", "当たり 30 件", "照合できない物 1 件")
        self.assertEqual((len(reason), reason[-1:]), (2000, "）"))
        self.assertIn("続きは標準エラー", reason)
        lines = [ln for ln in p.err.splitlines() if ln.startswith("- ")]
        self.assertEqual(lines, ["- %s a%02d.txt: IPV4" % (a, i) for i in range(15)]
                         + ["- %s z.bin: 照合できない（バイナリ）。blob %s" % (a, self.blob("z.bin"))] + ["- %s b%02d.txt: LOCAL_TERM" % (b, i) for i in range(15)])
        self.assertNotIn(WORD, p.err + p.out + self.result()["reason"])

    def test_only_new_text_is_scanned(self):
        """新しい文字を足さない変化では止まらない。"""
        old = {WORD + ".md": "x\n", "a.txt": "%s\n%s\n" % (IP, text()), "gone.txt": WORD + "\n", "b.bin": b"\0", "x.sh": WORD + "\n"}
        self.advance(old)
        self.scan({"a.txt": "%s\n%s\n" % (IP, text(l1="別の行")), WORD + ".md": "y\n"})
        self.scan({"a.txt": text(), "gone.txt": None, "b.bin": None, "x.sh": ("100755", old["x.sh"])})
        for n in "12":
            self.scan({"sub": ("160000", n * 40)})

    def test_literal_matches_in_each_place(self):
        self.scan({"a.txt": "x\n+++ %s\n" % WORD, "%s.md" % WORD: "x\n"}, "a.txt: LOCAL_TERM", "%s.md の名前: LOCAL_TERM" % WORD,
                  "commit メッセージ: LOCAL_TERM", msg="題\n\n%s\n" % WORD)

    def test_unicode_escape_matches(self):
        self.terms({"terms": [WORD, "\U0001f363屋"]})
        esc = lambda s: json.dumps(s)[1:-1]  # noqa: E731
        self.scan({"a.txt": esc(WORD) + "\n", "b.txt": esc("\U0001f363屋") + "\n"},
                  "a.txt: LOCAL_TERM", "b.txt: LOCAL_TERM", "commit メッセージ: LOCAL_TERM", msg="題 " + esc(WORD))
        # \ を含む path は fast-import が拒む OS があるので、git mktree で作る
        blob = self.blob("F")
        tree = git(self.r, "mktree", "-z", stdin=("100644 blob %s\t%s.md\0" % (blob, esc(WORD))).encode())
        a = git(self.r, "commit-tree", tree, "-p", "origin/main", "-m", "m", env={**ENV, "GIT_AUTHOR_DATE": "1700000000 +0000"})
        git(self.r, "update-ref", "refs/heads/main", a)
        self.assertFailed(self.send(a), ".md の名前: LOCAL_TERM")

    def test_json_escape_boundary_matches(self):
        self.scan({"a.txt": '"server\\n%s"\n' % IP, "b.txt": '"x\\t%s"\n' % IP}, "a.txt: IPV4", "b.txt: IPV4")
        self.rules({"patterns": [{"id": "UNC", "regex": r"\\\\[a-z]+\\[a-z]+"}, {"id": "Q", "regex": 'q"/z'}, {"id": "GAP", "regex": "u v w x"}]})
        self.scan({"u": '"\\\\\\\\srv\\\\share"\n', "q": 'q\\"\\/z\n', "gg": "u\\bv\\fw\\u0007x\n", "s": "u\\ud800v w x\n"},
                  "u: UNC", "q: Q", "gg: GAP", "s: GAP")
        self.rules()
        self.terms({"terms": ["a\nb"]})
        self.scan({"a.txt": '"a\\nb"\n'}, "a.txt: LOCAL_TERM")
        self.scan({"b.txt": "a\\\\\\\\\\\\\\\\nb\n"})                  # 左から解くので、\\ は \ になり改行にならない

    def test_json_escape_nested_matches(self):
        files = {}
        for n in range(2, 6):
            word, ip = WORD, "server\n" + IP
            for _ in range(n):
                word, ip = json.dumps(word), json.dumps(ip)
            files["w%d" % n], files["i%d" % n] = word + "\n", ip + "\n"
        reason = self.scan(files, "w2: LOCAL_TERM", "w3: LOCAL_TERM", "i2: IPV4", "i3: IPV4")
        self.assertNotRegex(reason, r"[wi][45]: ")
        self.scan({k: v for k, v in files.items() if k[1] in "45"})     # 限界（R-2）

    def test_known_limit_rewording_passes(self):
        import base64
        self.scan({"a.txt": base64.b64encode(WORD.encode()).decode() + "\n", "b.txt": "みほん\n商事 みほん 商事\n", "c.txt": "192.0. 2.3\n"})

    def test_utf7_hz_decoded_and_matched(self):
        body = "一行目、「%s」: a+b\n%s\n次は%s。\n" % (WORD, WORD, WORD)
        self.scan({"u7": body.encode("utf-7"), "hz": body.encode("hz"), "j7": json.dumps(WORD.encode("utf-7").decode()) + "\n"},
                  "u7: LOCAL_TERM", "hz: LOCAL_TERM", "j7: LOCAL_TERM")
        in7 = WORD.encode("utf-7").decode()
        self.scan({in7 + ".md": "x\n", WORD.encode("hz").decode() + ".txt": "x\n"}, in7 + ".md の名前: LOCAL_TERM", ".txt の名前: LOCAL_TERM",
                  "commit メッセージ: LOCAL_TERM", msg="題\n\n" + in7)
        self.scan({"ok": "a + b\n+\n+-\n+abcd1234\n@@ -1 +1 @@\n+++ b/x\n~{ ~} C++\n+/+/+\n"})

    def test_utf7_plus_before_word(self):
        self.scan({"p%d" % i: (s % WORD).encode("utf-7") + b"\n" for i, s in enumerate(("C++%s", "a+%s", "TEL+81%s", "+%s", "+-%s"))},
                  *("p%d: LOCAL_TERM" % i for i in range(5)))

    def test_nested_spellings_matched(self):
        self.scan({"a": json.dumps("x\n" + IP).encode("utf-7") + b"\n", "b": json.dumps(WORD).encode("utf-7") + b"\n",
                   "c": json.dumps((WORD + "。").encode("utf-7").decode()) + "\n"}, "a: IPV4", "b: LOCAL_TERM", "c: LOCAL_TERM")

    def test_symlink_target_and_type_change_scanned(self):
        self.scan({"new": ("120000", "/x/" + WORD), "F": ("120000", IP)}, "new: LOCAL_TERM", "F: IPV4")
        self.scan({"new": ("120000", "G"), "F": ("120000", "G")})

    def test_line_ends_and_bom_match(self):
        """利用者全体の gate と同じ所で行に分ける。"""
        self.rules({"patterns": [{"id": "END", "regex": r"KEY-\d+$"}, {"id": "TOP", "regex": "^PASS="}]})
        self.scan({"crlf": "a KEY-1\r\nb\r\n", "cr": "a KEY-1\rb", "bom": "\ufeffPASS=1\n", "crtop": "a\rPASS=1\r"},
                  "crlf: END", "cr: END", "bom: TOP", "crtop: TOP", "commit メッセージ: END", msg="題\r\n\r\na KEY-1\r\nb")
        self.scan({"ok": "KEY-1 b\r\na PASS=1\r\n"})

    # ---- 照合できない形
    def test_sensitive_binary_and_message_and_path(self):
        bins = {"a.png": b"\x89PNG\r\n\x1a\n\0\0", "b.zip": b"PK\x03\x04\0\0", "c.txt": "x".encode("utf-16")}
        reason = self.scan(bins, "--accept-unscanned", *("%s: 照合できない" % p for p in bins))
        shas = [self.blob(p) for p in bins]
        for s in shas:
            self.assertIn(s, reason)
        self.accepted = {"unscanned": ["1" * 40], "sensitive": [], "reason": "見た"}
        self.scan(bins, "a.png: 照合できない", extra=("--accept-unscanned", "1" * 40, "--accept-reason", "見た"))
        self.accepted = {"unscanned": shas, "sensitive": [], "reason": "見た"}
        r = self.scan(bins, extra=("--accept-unscanned", *shas, "--accept-reason", "見た"))
        self.assertEqual(sum(UNSEEN in w for w in r["warnings"]), 3)
        self.accepted = NONE
        self.scan({"ok": "x\n"}, "commit メッセージ: IPV4", msg="題\n\n" + IP)
        self.scan({IP + ".txt": "x\n"}, "%s.txt の名前: IPV4" % IP)
        self.sync()
        a, b, tip = self.commit({"t": IP + "\n"}), self.commit({"t": "x\n"}), self.origin()
        self.assertNotIn(b, self.assertFailed(self.send(a, b), a, "t: IPV4", tip=tip).split("作り直しの手順")[0])
        self.scan({"ok": "author@example.com でない\n"}, "ok: MAIL")
        self.scan({"ok": "作者の mail は見ない\n"})

    def test_non_utf8_text_fails(self):
        files = {"cp932": WORD.encode("cp932") + b"\n", "euc": WORD.encode("euc-jp") + b"\n", "latin": "é\n".encode("latin-1")}
        self.scan(files, *("%s: 照合できない（UTF-8 で読めない）" % p for p in files), "blob ")
        shas = [self.blob(p) for p in files]
        self.accepted = {"unscanned": shas, "sensitive": [], "reason": "x"}
        self.scan(files, extra=("--accept-unscanned", *shas, "--accept-reason", "x"))

    def test_seven_bit_encodings_fail(self):
        files = {"iso": WORD.encode("iso-2022-jp") + b"\n", "rtf": "{\\rtf1 x}\n", "pdf": "%PDF-1.4\n", "bom": "\ufeff\n%PDF-1.4\n", "ps": "%!PS\n",
                 "mime": "a\nContent-Transfer-Encoding: base64\n\nAAAA\n"}
        self.scan(files, "iso: 照合できない（制御文字", *("%s: 照合できない（別の形式の印" % p for p in ("rtf", "pdf", "bom", "ps", "mime")))
        shas = [self.blob(p) for p in files]
        self.accepted = {"unscanned": shas, "sensitive": [], "reason": "x"}
        self.scan(files, extra=("--accept-unscanned", *shas, "--accept-reason", "x"))

    def test_mime_header_variants(self):
        head = "Content-Transfer-Encoding: "
        self.scan({"a": "  " + head + "base64\n", "b": head.lower() + "BASE64\n", "c": head + "Quoted-Printable; x=y\r\n"},
                  *("%s: 照合できない（別の形式の印" % p for p in "abc"))
        self.scan({"ok": "文の中の %sbase64 は通す\n%s7bit\n" % (head, head)})

    def test_non_utf8_path_or_message_fails(self):
        self.scan({"é.txt".encode("latin-1").decode("utf-8", "surrogateescape"): "x\n"}, "の名前: 照合できない（UTF-8 で読めない）")
        self.scan({"ok": "x\n"}, "commit メッセージ: 照合できない（UTF-8 で読めない）", msg=WORD.encode("cp932"))
        # encoding の header があると、git show は UTF-8 に直して返す。見るのは実際に送る byte
        self.sync()
        a = git(self.r, "-c", "i18n.commitEncoding=cp932", "commit-tree", "main^{tree}", "-p", "main", "-F", "-", stdin="ふつうの題".encode("cp932"))
        git(self.r, "update-ref", "refs/heads/main", a)
        self.assertFailed(self.send(a), "commit メッセージ: 照合できない（UTF-8 で読めない）")

    def test_control_char_in_path_or_message_fails(self):
        self.scan({"ok": "a\tb\fc\r\n"}, msg="題\n\n\ta\fb\r\nc")           # 通すのは、この 4 文字だけ
        bad = [*range(1, 9), 0x0b, *range(0x0e, 0x20), 0x7f]
        for some in (bad[:9], bad[9:18], bad[18:]):                 # 記録の理由は 2,000 文字で切れるので、分けて見る
            self.scan({"c%02x" % c: "a%cb\n" % c for c in some}, *("c%02x: 照合できない（制御文字" % c for c in some))
        self.scan({'"a\\nb"': "x\n"}, "a?b の名前: 照合できない（制御文字")
        self.scan({"ok": "x\n"}, "commit メッセージ: 照合できない（制御文字", msg="題 \x1b[0m")

    def test_lfs_pointer_fails(self):
        self.scan({"sub/.gitattributes": "*.bin filter=lfs diff=lfs\n"}, "LFS")
        self.scan({"ok": "x\n", ".gitattributes": "*.txt text\n"})
        self.advance({"sub/.gitattributes": "*.bin filter=lfs\n"})
        self.scan({"ok": "y\n"}, "sub/.gitattributes")                      # 前から origin にある指定でも止まる

    def test_lfs_pointer_by_blob(self):
        self.scan({"a.bin": "version https://git-lfs.github.com/spec/v1\noid sha256:%s\nsize 1\n" % ("0" * 64)}, "a.bin", "LFS")

    def test_unknown_form_fails(self):
        for change in ("out.replace(b'@@ -0,0 +1 @@', b'@@ x @@')", "out.replace(b'diff --git ', b'diff ')", "out + b'+x\\n'"):
            with self.subTest(change=change):
                a = self.commit({"n%d" % len(change): "x\n"})
                p = self.send_patched("run = m.Git.run\ndef f(self, *a, **k):\n    code, out, err = run(self, *a, **k)\n"
                                      "    return code, (%s if '--unified=0' in a else out), err\nm.Git.run = f" % change, a)
                self.assertFailed(p, "差分を読めない")

    # ---- 規則と設定の読み方
    def test_path_exclude_scope(self):
        r = self.scan({"rules/a.txt": IP + "\n"})
        self.assertEqual([w for w in r["warnings"] if "rules/a.txt" in w and "IPV4" in w and IP not in w], r["warnings"])
        self.assertEqual(len(r["warnings"]), 1)
        self.assertIn(r["warnings"][0], self.said)
        self.scan({"rules/b.txt": WORD + "\n", "rules/c.bin": b"\0", "rules/d.txt": WORD.encode("cp932"), "rules/%s.txt" % IP: "x\n"},
                  "rules/b.txt: LOCAL_TERM", "rules/c.bin: 照合できない", "rules/d.txt: 照合できない", "rules/%s.txt の名前: IPV4" % IP)

    def test_no_warning_when_sensitive_check_present(self):
        self.assertEqual(self.scan({"ok": "x\n"})["warnings"], [])

    def test_config_schema_sensitive_check_strict(self):
        a = self.commit({"F": text(l1="a")})
        for data, key in ((5, "sensitive_check"), ({}, "patterns"), ({"local_terms": "x"}, "patterns"), ({"patterns": 1}, "patterns"),
                          ({"patterns": "../p.json"}, "patterns"), ({"patterns": "/p.json"}, "patterns"), ({"patterns": "C:/p.json"}, "patterns"),
                          ({"patterns": "rules/p.json", "local_terms": ["x"]}, "local_terms"),
                          ({"patterns": "rules/p.json", "local_terms": "../t.json"}, "local_terms"), ({"patterns": "rules/p.json", "zzz": 1}, "zzz")):
            with self.subTest(data=data):
                self.config({"sensitive_check": data})
                self.assertNotIn("検査を持たない", self.assertFailed(self.send(a), key))

    def test_missing_local_terms_warned(self):
        (self.r / "rules" / "terms.local.json").unlink()
        warned = self.scan({"a": WORD + "\n"})["warnings"]
        self.assertEqual(len(warned), 1, "語の file が無いことを知らせていない")
        said = warned[0]
        self.assertRegex(said, "語の照合はしていない.*rules/terms.local.json")
        self.assertIn(said, self.said)

    def test_broken_config_names_side(self):
        fix = "git push origin HEAD:"
        for data in ("{", {"patterns": [{"id": "X", "regex": "("}]}, None):         # 作業ツリーの規則の file。None は無い
            with self.subTest(data=data, side="作業ツリー"):
                self.rules(data or "")
                if data is None:
                    (self.r / "rules" / "p.json").unlink()
                self.sync()
                a = self.commit({"F": text(l1="a")})
                self.assertNotIn(fix, self.assertFailed(self.send(a), "rules/p.json", "作業ツリー"))
        good, bad = json.dumps(CHECK), json.dumps({"sensitive_check": {"zzz": 1}})
        for files in ({CFG: good}, {CFG: good, "rules/p.json": "{"}, {CFG: bad}):
            with self.subTest(files=files, side="origin"):
                up = self.advance(files)
                self.sync()
                a = self.commit({"F": text(l1="a")})
                self.assertFailed(self.send(a), "origin", fix, tip=up)

    def broken(self, *needles):
        self.sync()
        a = self.commit({"F": text(l1="a")})
        self.assertNotIn("検査を持たない", self.assertFailed(self.send(a), *needles))

    def test_sensitive_config_broken_fails(self):
        for data in ("{", {**RULES, "patterns": [{"id": "X", "regex": "("}]}):
            self.rules(data)
            self.broken("rules/p.json")
        (self.r / "rules" / "p.json").unlink()
        self.broken("rules/p.json")
        self.rules()
        self.terms("{")
        self.broken("rules/terms.local.json", "main の作業ツリー")

    def test_patterns_file_shape(self):
        for data in ({}, [], {"patterns": []}, {"patterns": [{"id": "X"}]}, {"patterns": [{"id": 1, "regex": "x"}]},
                     {**RULES, "allow_regex": "x"}, {**RULES, "path_exclude_regex": [1]}):
            with self.subTest(data=data):
                self.rules(data)
                self.broken("rules/p.json")
        self.rules({"patterns": RULES["patterns"], "zzz": 1})
        self.scan({"ok": "x\n"})

    def test_local_terms_shape(self):
        for data in ([WORD], {}, {"terms": WORD}, {"terms": [1]}, {"terms": [""]}):
            with self.subTest(data=data):
                self.terms(data)
                self.broken("rules/terms.local.json")
        self.terms({"terms": ["ふつう"]})
        self.scan({"a": "ふつう\n"}, "a: LOCAL_TERM")

    def test_sensitive_config_from_origin_when_worktree_lacks(self):
        self.config({})
        up = self.advance({CFG: json.dumps(CHECK), "rules/p.json": json.dumps(RULES)})
        a = self.commit({"a": IP + "\n"})
        self.assertFailed(self.send(a), "a: IPV4", tip=up)

    def test_sensitive_origin_preferred_when_both(self):
        self.rules({"patterns": [{"id": "HERE", "regex": "zzz"}]})
        up = self.advance({CFG: json.dumps(CHECK), "rules/p.json": json.dumps(RULES)})
        a = self.commit({"a": IP + " zzz\n"})
        self.assertNotIn("HERE", self.assertFailed(self.send(a), "a: IPV4", tip=up))

    def worktree(self, place):
        git(self.r, "worktree", "add", "-q", "--detach", place.as_posix(), "main")
        self.config(CHECK, root=place)
        self.rules(root=place)
        return place

    def from_worktree(self, place):
        """語の file は main の作業ツリーにだけある。"""
        a = self.commit({"a": IP + "\n", "b": WORD + "\n"})
        self.assertFailed(self.send(a, src=self.worktree(place)), "a: IPV4", "b: LOCAL_TERM")

    def test_sensitive_check_from_linked_worktree(self):
        self.from_worktree(self.r / ".tmp" / "wt")

    def test_sensitive_check_from_outside_repo_worktree(self):
        self.from_worktree(self.tmp / "out")

    def test_sensitive_local_terms_from_main_in_linked_worktree(self):
        place = self.worktree(self.r / ".tmp" / "wt")
        (place / "rules" / "terms.local.json").write_text('{"terms": ["zzz"]}', encoding="utf-8")
        a = self.commit({"a": "zzz\n", "b": WORD + "\n"})
        git(place, "checkout", "-q", "--detach", "main")
        self.assertNotIn("a: ", self.assertFailed(self.send(a, src=place), "b: LOCAL_TERM"))

    def test_sensitive_check_from_detached_head(self):
        a = self.commit({"a": IP + "\n"})
        git(self.r, "update-ref", "--no-deref", "HEAD", a)
        self.assertFailed(self.send(a), "a: IPV4")

    def test_common_dir_not_dot_git_fails(self):
        a = self.commit({"F": text(l1="a")})
        sep = self.tmp / "sep.git"
        (self.r / ".git").rename(sep)
        (self.r / ".git").write_text("gitdir: %s\n" % sep.as_posix(), encoding="utf-8")
        self.result_file = sep / self.result_file.name
        self.assertFailed(self.send(a), "local_terms", ".git")

    # ---- 送り方・試行ごと
    def test_original_sha_sensitive_checked(self):
        a, b = self.commit({"a": IP + "\n"}), self.commit({"a": "x\n"})
        self.assertFailed(self.send(a, b), a, "a: IPV4")
        self.scan({}, "commit メッセージ: LOCAL_TERM", msg=WORD)      # 中身の変化の無い commit も、文は見る

    def test_sensitive_recheck_after_retry(self):
        self.rules({"patterns": [{"id": "HERE", "regex": "zzz"}]})
        a = self.commit({"a": IP + "\n"})
        self.pre_push(stream({CFG: json.dumps(CHECK), "rules/p.json": json.dumps(RULES)}, "refs/heads/main^0"))
        p = self.send(a)
        self.assertEqual(self.pushes(), 1)
        self.assertFailed(p, a, "a: IPV4", tip=self.origin())
        self.assertNotIn("cherry picked", self.body())
        # 2 回試しても、通した当たりは warnings に 1 回だけ
        (self.tmp / "count").unlink()
        self.pre_push(stream({"up": "u\n"}, "refs/heads/main^0"))
        self.accepted = {"unscanned": [], "sensitive": [a], "reason": "x"}
        r = self.assertPushed(self.send(a, extra=("--accept-sensitive", a, "--accept-reason", "x")), a)
        self.assertEqual((self.pushes(), len(r["warnings"])), (2, 1))

    def test_warnings_reset_each_try(self):
        a = self.commit({"F": text(l1=IP)})
        self.pre_push(stream({"F": text(l1="先")}, "refs/heads/main^0"))
        self.accepted = {"unscanned": [], "sensitive": [a], "reason": "x"}
        p = self.send(a, extra=("--accept-sensitive", a, "--accept-reason", "x"))
        self.assertEqual(self.pushes(), 1)
        self.assertFailed(p, "ぶつかる", tip=self.origin())
        self.assertIn("当たりを通した", p.out)
        self.assertEqual(self.result()["warnings"], [])

    def test_recovery_sensitive_rebuild(self):
        a, b = self.commit({"a": IP + "\n"}), self.commit({"a": "x\n"})
        place = self.place(self.assertFailed(self.send(a, b), "a: IPV4"))
        git(self.r, "worktree", "add", "-q", "--detach", place, "origin/main")
        for s in (a, b):
            git(place, "cherry-pick", "--no-commit", s, ok=False)
        (Path(place) / "a").write_text("x\n", encoding="utf-8")
        git(place, "add", "--", "a")
        git(place, "commit", "-q", "-m", "直した", *(x for s in (a, b) for x in ("-m", "(cherry picked from commit %s)" % s)))
        new = git(place, "rev-parse", "HEAD")
        self.config(CHECK, root=Path(place))
        self.rules(root=Path(place))
        self.assertPushed(self.send(new, src=Path(place)), new)
        self.assertNothing(self.send(a, b), new)

    # ---- 名指し
    def test_sensitive_accept_by_sha(self):
        a = self.commit({"a": IP + "\n", IP + ".txt": "x\n"}, msg="題 " + IP)
        self.advance()
        self.accepted = {"unscanned": [], "sensitive": ["1" * 40], "reason": "見本"}
        self.assertFailed(self.send(a, extra=("--accept-sensitive", "1" * 40, "--accept-reason", "見本"),
                                    env={"SENSITIVE_GATE": "skip", "PUSH_QUEUE_ACCEPT_SENSITIVE": a}), "a: IPV4", tip=self.origin())
        self.accepted = NONE
        said = self.assertFailed(self.send(a), "a: IPV4", tip=self.origin())
        named = re.search(r"--accept-sensitive ([0-9a-f]{40})", said)[1]
        self.assertEqual(named, a)                                  # 載せ直した後の sha でなく、手元の sha
        p = self.send(a, extra=("--dry-run",))
        self.assertEqual((p.returncode, json.loads(p.out.splitlines()[-1])["reason"]), (1, said))
        self.accepted = {"unscanned": [], "sensitive": [a], "reason": "見本"}
        p = self.send(a, extra=("--accept-sensitive", a, "--accept-reason", "見本"))
        warned = self.assertPushed(p, a)["warnings"]
        self.assertEqual([w.split(": ", 1)[1] for w in warned], ["%s %s.txt の名前: IPV4" % (a, IP), "%s a: IPV4" % a, "%s commit メッセージ: IPV4" % a])
        for w in warned:
            self.assertIn(w, p.out)
        self.sync()
        b, tip = self.commit({"b": IP + "\n", "b.bin": b"\0"}), self.origin()
        self.accepted = {"unscanned": [], "sensitive": [b], "reason": "見本"}
        reason = self.assertFailed(self.send(b, extra=("--accept-sensitive", b, "--accept-reason", "見本")), "b.bin: 照合できない", tip=tip)
        self.assertNotIn("b: IPV4", reason)

    def test_accept_requires_reason(self):
        a = self.commit({"a": "x\n"})
        for name in ("--accept-unscanned", "--accept-sensitive"):
            for more in ((), ("--accept-reason", " ")):
                p = self.send(a, extra=(name, a, *more))
                self.assertEqual((p.returncode, self.origin()), (2, self.base))
                self.assertIn("--accept-reason に理由を書く", p.err)

    def test_accept_sha_must_be_full(self):
        a = self.commit({"a": "x\n"})
        for name in ("--accept-unscanned", "--accept-sensitive"):
            for bad in (a[:12], "HEAD", "Z" * 40):
                p = self.send(a, extra=(name, bad, "--accept-reason", "x"))
                self.assertEqual((p.returncode, self.origin()), (2, self.base))
                self.assertIn("省略なし", p.err)

    def named(self, *blobs):
        """blob を名指しする引数。記録に残るはずの値も決める。"""
        self.accepted = {"unscanned": list(blobs), "sensitive": [], "reason": "x"}
        return ("--accept-unscanned", *blobs, "--accept-reason", "x")

    def test_accept_unscanned_keeps_other_checks(self):
        lfs = "version https://git-lfs.github.com/spec/v1\noid sha256:%s\nsize 1\n" % ("0" * 64)
        files = {"b.bin": b"\0", "p.bin": lfs, "rules/t.txt": "x" + WORD + "\n", "t.txt": WORD + "\n"}
        self.scan(files, "b.bin", "t.txt", "rules/t.txt", "p.bin")
        blobs = [self.blob(p) for p in files]
        extra = self.named(*blobs)
        self.scan({IP + ".bin": b"\0"}, "%s.bin の名前: IPV4" % IP, extra=extra)
        self.scan({"b.bin": b"\0"}, "commit メッセージ: LOCAL_TERM", msg=WORD, extra=extra)
        self.scan({"p.bin": lfs, "sub/.gitattributes": "*.bin filter=lfs\n"}, "filter=lfs", extra=extra)
        r = self.scan(files, extra=extra)
        self.assertEqual(len(r["warnings"]), 4)
        for w in r["warnings"]:
            self.assertIn(w, self.said)
        for (path, blob), said in zip(zip(files, blobs), r["warnings"]):
            for word in (UNSEEN, path, blob):
                self.assertIn(word, said)
        self.scan({"ok": "x\n"}, extra=extra)       # 送る範囲に無い blob の名指しは、記録に残るだけ
        self.config({})
        self.assertIn("掛けていない", self.scan({"t.txt": WORD + "2\n"}, extra=extra)["warnings"][0])

    # ---- 上限と子 process
    def test_sensitive_limits(self):
        small = {"PUSH_QUEUE_TEST": "1", "PUSH_QUEUE_TEST_SCAN_MB": "0.01"}
        big = "".join("行 %d\n" % i for i in range(3000))
        self.scan({"big": big})
        self.scan({"big": big + "足した行\n"}, "big", "大きさ", "--accept-unscanned", env=small)
        blob = self.blob("big")
        self.sync()
        a, b, tip = self.commit({"b1": "x" * 6000}), self.commit({"b2": "x" * 6000}), self.origin()
        self.assertFailed(self.send(a, b, env=small), "大きさ", tip=tip)
        self.accepted = {"unscanned": [blob], "sensitive": [], "reason": "x"}
        self.scan({"big": big + "足した行\n"}, extra=("--accept-unscanned", blob, "--accept-reason", "x"), env=small)
        self.accepted = NONE
        esc = json.dumps(WORD)[1:-1]
        self.scan({"i": "x" * 19994 + " " + IP + " y\n", "w": "x" * 19994 + esc + "y\n"}, "i: IPV4", "w: LOCAL_TERM")

    def test_sensitive_scan_timeout_kills_child(self):
        self.rules({"patterns": [{"id": "SLOW", "regex": "(a+)+$"}]})
        short = {"PUSH_QUEUE_TEST": "1", "PUSH_QUEUE_TEST_SCAN_SEC": "2"}
        self.scan({"slow": "a" * 60 + "b\n"}, "終わらなかった", "slow", "--accept-unscanned", env=short)
        blob = self.blob("slow")
        self.assertIn(blob, self.result()["reason"])
        self.accepted = {"unscanned": [blob], "sensitive": [], "reason": "x"}
        self.scan({"slow": "a" * 60 + "b\n"}, extra=("--accept-unscanned", blob, "--accept-reason", "x"))

    def test_sensitive_scan_child_failure_fails(self):
        a = self.commit({"a": "x\n"})
        for got in ("(1, b'{}', '%s'.encode())" % WORD, "(0, b'', b'')", "(0, b'x', b'')", "(0, b'[]', b'')", "(0, b'{\"seen\": 0, \"found\": []}', b'')"):
            with self.subTest(got=got):
                p = self.send_patched("run = m.run_bounded\ndef f(args, *a, **k):\n    return %s if '-I' in args else run(args, *a, **k)\n"
                                      "m.run_bounded = f" % got, a)
                self.assertFailed(p, "照合の process")
                self.assertNotIn(WORD, p.out + p.err + self.result()["reason"])

    def test_regex_parity_with_dotnet(self):
        """利用者全体の gate（.NET）と、この道具（Python）で、同じ規則の当たりが同じ。"""
        pwsh = shutil.which("pwsh")
        if not pwsh:
            self.skipTest("pwsh が無い")
        given = os.environ.get("PUSH_QUEUE_PARITY_PATTERNS")
        rules = json.loads(Path(given).read_text(encoding="utf-8")) if given else {"patterns": [
            *RULES["patterns"], {"id": "UNC", "regex": r"\\\\[A-Za-z0-9][\w.-]+\\[\w$.-]+"}, {"id": "CASE", "regex": r"(?i)\bacme[-_ ]?\d{3,}\b"}]}
        lines = ["a %s b" % IP, "1%s.4" % IP, "あ192.0.2.3い", "v1.2.3.4-x", "a@example.com、b+c@example.com", "x@example.commerce", r"\\srv01\share$ と \\a\b",
                 r"C:\\x\\y", "ACME-0123 acme99 xacme_123", "\t%s\r" % IP, "１９２.0.2.3", "", "+++ " + IP]
        script = ("[Console]::InputEncoding=[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);"
                  "$d=[Console]::In.ReadToEnd()|ConvertFrom-Json;"
                  "foreach($p in $d.patterns){$r=[regex]$p.regex;for($i=0;$i -lt $d.lines.Count;$i++){"
                  "foreach($m in $r.Matches($d.lines[$i])){[Console]::Out.WriteLine($p.id+' '+$i+' '+$m.Index+' '+$m.Length)}}}")
        out = subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, timeout=120,
                             input=json.dumps({"patterns": rules["patterns"], "lines": lines}, ensure_ascii=False).encode("utf-8"), check=True).stdout
        mine = ["%s %d %d %d" % (p["id"], i, m.start(), m.end() - m.start())
                for p in rules["patterns"] for i, ln in enumerate(lines) for m in re.finditer(p["regex"], ln)]
        self.assertTrue(mine)
        self.assertEqual(out.decode("utf-8").split("\r\n" if b"\r\n" in out else "\n")[:-1], mine)


# 記録の 1 度目の書き込みだけが失敗する（置き換えを拒まれ続けた時など）
FAIL_ONCE = ("w, n = m.write_result, []\n"
             "def once(*a):\n    n.append(1)\n    if len(n) == 1:\n        raise PermissionError(13, 'x')\n    w(*a)\n"
             "m.write_result = once")


CORP, BAD = "corp.example.net", "x@corp.example.net"       # 架空の会社のドメイン
DOMAINS = ".claude/commit-identity.local.json"
# (アドレス, 会社のアドレスか)
ADDRESSES = (("X@CORP.Example.NET", True), ("x@sub.corp.example.net", True), ("x@notcorp.example.net", False),
             ("corp.example.net@example.com", False), ("x@corp.example.net.example.com", False))
BROKEN = ("{", "[]", "{}", '{"blocked_domains": "%s"}' % CORP, '{"blocked_domains": []}', '{"blocked_domains": [1]}',
          '{"blocked_domains": ["a b"]}', '{"blocked_domains": ["localhost"]}', '{"blocked_domains": ["%s", "%s x"]}' % (CORP, CORP),
          b'{"blocked_domains": ["corp.example.net"], "x": "\xff"}')


class Identity(Base):
    """送る直前の、作者と committer の確かめ。"""

    def setUp(self):
        super().setUp()
        self.config({"identity_check": DOMAINS})
        self.domains({"blocked_domains": [CORP]})

    def domains(self, data, root=None):
        data = data if isinstance(data, (str, bytes)) else json.dumps(data)
        ((root or self.r) / DOMAINS).write_bytes(data if isinstance(data, bytes) else data.encode())

    def by(self, author="author@example.com", committer="author@example.com", files=None, **kw):
        """作者と committer を決めた commit。"""
        self.n = getattr(self, "n", 0) + 1
        return self.commit(files or {"n%d" % self.n: "x\n"}, author=who(author), committer=who(committer), **kw)

    def hits(self, reason):
        return [ln for ln in reason.splitlines() if ln.startswith("- ")]

    # ---- 当たり
    def test_identity_author_fails(self):
        a = self.by(author=BAD)
        reason = self.assertFailed(self.send(a), "会社のアドレス", "git worktree add --detach", "author.email", DOMAINS)
        self.assertEqual(self.hits(reason), ["- %s 作者" % a])

    def test_identity_committer_fails(self):
        a = self.by(committer=BAD)
        reason = self.assertFailed(self.send(a), "会社のアドレス", "git worktree add --detach")
        self.assertEqual(self.hits(reason), ["- %s committer" % a])

    def test_identity_rebuilt_committer_fails_until_config_fixed(self):
        for key in ("user.email", "committer.email"):
            with self.subTest(key=key):
                self.sync()
                a, up = self.by(), self.advance()
                git(self.r, "config", key, BAD)
                reason = self.assertFailed(self.send(a), "var GIT_COMMITTER_IDENT", "committer.email", "user.email", "環境変数 EMAIL",
                                           "GIT_COMMITTER_EMAIL", "打ち直す", tip=up)
                self.assertEqual(self.hits(reason), ["- %s committer" % a])
                self.assertNotIn("git worktree add", reason)
                git(self.r, "config", key, "me@example.com")
                self.assertPushed(self.send(a), a)
                self.assertEqual(git(self.o, "log", "-1", "--format=%ce", "main"), "me@example.com")

    def test_identity_rebuilt_author_fails(self):
        a, up = self.by(author=BAD), self.advance()
        reason = self.assertFailed(self.send(a), "git worktree add --detach", tip=up)
        self.assertEqual(self.hits(reason), ["- %s 作者" % a])

    def test_identity_rechecked_after_retry_fails(self):
        a = self.by()
        git(self.r, "config", "user.email", BAD)
        self.pre_push(stream({"up": "u\n"}, "refs/heads/main^0", msg="先に入った"))
        p = self.send(a)
        self.assertEqual((self.pushes(), self.body()), (1, "先に入った"))
        self.assertEqual(self.hits(self.assertFailed(p, tip=self.origin())), ["- %s committer" % a])

    def test_identity_several_hits_all_listed(self):
        a, b, c = self.by(author=BAD), self.by(), self.by(committer=BAD)
        self.assertEqual(self.hits(self.assertFailed(self.send(a, b, c))), ["- %s 作者" % a, "- %s committer" % c])

    def test_identity_mixed_hits_guide_only_author(self):
        a, b, up = self.by(author=BAD), self.by(), self.advance()
        git(self.r, "config", "user.email", BAD)
        reason = self.assertFailed(self.send(a, b), tip=up)
        self.assertEqual(self.hits(reason), ["- %s 作者・committer" % a, "- %s committer" % b])
        self.assertEqual(re.findall(r"cherry-pick --no-commit (\w+)", reason), [a])
        self.assertNotIn("打ち直す", reason)
        self.assertIn("--from '%s' --sha %s" % (self.r.as_posix(), b), reason)      # 残りの名指しも、送り忘れないように出す

    def test_identity_domain_and_subdomain_match_only(self):
        for conf in (CORP, " @Corp.Example.net "):
            self.domains({"blocked_domains": [conf]})
            for address, bad in ADDRESSES:
                with self.subTest(conf=conf, address=address):
                    self.sync()
                    a, tip = self.by(author=address), self.origin()
                    p = self.send(a)
                    self.assertFailed(p, "会社のアドレス", tip=tip) if bad else self.assertPushed(p, a)

    def test_identity_mailmap_and_replace_do_not_hide(self):
        (self.r / ".mailmap").write_text("me <me@example.com> <%s>\n" % BAD, encoding="utf-8")
        a = self.by(author=BAD)
        self.assertEqual(git(self.r, "log", "-1", "--format=%aE", a), "me@example.com")         # 前提: 読み替えが効いている
        self.assertFailed(self.send(a), a, "会社のアドレス")
        good = self.by(parent=self.base)
        git(self.r, "update-ref", "refs/heads/main", a)
        git(self.r, "replace", a, good)
        self.assertEqual(git(self.r, "log", "-1", "--format=%ae", a), "author@example.com")     # 前提: 差し替えが効いている
        self.assertFailed(self.send(a), a, "会社のアドレス")

    def test_identity_latin1_name_is_read(self):
        for name in ("é".encode("latin-1"), "元".encode()):     # 「元」の 2 byte 目 0x85 は、latin-1 では改行の仲間
            for mail in ("author@example.com", BAD):
                with self.subTest(name=name, mail=mail):
                    self.sync()
                    a, tip = self.commit({"n": name + mail.encode()}, author=who(mail, name)), self.origin()
                    p = self.send(a)
                    self.assertFailed(p, "会社のアドレス", tip=tip) if mail == BAD else self.assertPushed(p, a)

    def test_identity_dry_run_fails(self):
        a = self.by(author=BAD)
        p = self.send(a, extra=("--dry-run",))
        self.assertEqual((p.returncode, self.origin()), (1, self.base))
        self.assertEqual(self.hits(json.loads(p.out.splitlines()[-1])["reason"]), ["- %s 作者" % a])

    def test_identity_accept_sensitive_does_not_pass(self):
        a = self.by(author=BAD)
        self.accepted = {"unscanned": [], "sensitive": [a], "reason": "x"}
        self.assertFailed(self.send(a, extra=("--accept-sensitive", a, "--accept-reason", "x")), "会社のアドレス")

    def quiet(self, p, *needles, tip=None):
        self.assertFailed(p, *needles, tip=tip)
        self.assertNotIn("corp.example", (p.out + p.err + self.result_file.read_text(encoding="utf-8")).lower())

    def test_identity_address_never_in_output(self):
        a = self.by(author=BAD)
        self.quiet(self.send(a), "会社のアドレス")
        self.domains(BROKEN[8])
        self.quiet(self.send(a), DOMAINS)
        self.domains({"blocked_domains": [CORP]})
        git(self.r, "update-ref", "refs/heads/main", self.base)
        b, up = self.by(), self.advance()
        git(self.r, "config", "user.email", BAD)
        self.quiet(self.send(b), "会社のアドレス", tip=up)

    # ---- 見る範囲
    def test_identity_without_setting_sends_as_before(self):
        self.config({})
        a = self.by(author=BAD, committer=BAD)
        self.assertEqual(len(self.assertPushed(self.send(a), a)["warnings"]), 1)

    def test_identity_unsent_commits_do_not_stop(self):
        self.by(author=BAD)
        b = self.by()
        self.assertPushed(self.send(b), b)
        self.sync()
        a = self.by(author=BAD, files={"F": text(l1="a", l12="z")})
        self.advance({"F": text(l1="a")})
        self.advance({"F": text(l1="a", l12="z")})          # 2 つに分かれて入ったので、送り済みでなく、載せ直しで省かれる
        c = self.by()
        self.assertEqual(self.assertPushed(self.send(a, c), a, c)["dropped_shas"], [a])

    def test_identity_both_checks_apply(self):
        self.config({"identity_check": DOMAINS, "sensitive_check": {"patterns": "p.json"}})
        (self.r / "p.json").write_text(json.dumps(RULES), encoding="utf-8")
        for author, body, there, absent in (("author@example.com", IP, "a: IPV4", "会社のアドレス"), (BAD, "x", "会社のアドレス", "IPV4"),
                                            (BAD, IP, "会社のアドレス", "IPV4")):      # 両方に当たる時は、会社のアドレスが先
            with self.subTest(author=author, body=body):
                git(self.r, "update-ref", "refs/heads/main", self.base)
                self.assertNotIn(absent, self.assertFailed(self.send(self.by(author=author, files={"a": body + "\n"})), there))

    def test_identity_recovery_steps_change_author(self):
        up = self.advance({CFG: json.dumps({"identity_check": DOMAINS})})
        self.sync()
        a = self.by(author=BAD, committer=BAD)
        reason = self.assertFailed(self.send(a), "GIT_AUTHOR_IDENT", tip=up)
        self.assertNotIn("まだ origin に無い", reason)
        self.assertNotIn("残りの名指し", reason)
        place = self.place(reason)
        git(self.r, "worktree", "add", "-q", "--detach", place, "origin/main")
        git(place, "cherry-pick", "--no-commit", a)
        git(place, "commit", "-q", "-m", "直した", "-m", "(cherry picked from commit %s)" % a)
        new = git(place, "rev-parse", "HEAD")
        self.assertPushed(self.send(new, src=Path(place)), new)
        self.assertEqual(git(self.o, "log", "-1", "--format=%ae %ce", "main"), "me@example.com me@example.com")
        self.assertNothing(self.send(a), new)

    def test_identity_setting_not_in_origin_tells_to_copy(self):
        """作り直しの作業ツリーは origin の版なので、設定が手元にしか無いと、確かめが掛からないまま送ってしまう。"""
        reason = self.assertFailed(self.send(self.by(author=BAD)), "まだ origin に無い")
        self.assertIn("'%s/%s'" % (self.place(reason), CFG), reason)

    # ---- 設定と端末の file
    def test_identity_missing_file_fails_until_made(self):
        (self.r / DOMAINS).unlink()
        a = self.by()
        self.assertFailed(self.send(a), DOMAINS, "blocked_domains", "main の作業ツリー")
        self.domains({"blocked_domains": [CORP]})
        self.assertPushed(self.send(a), a)

    def test_identity_broken_file_fails(self):
        a = self.by()
        for data in BROKEN:
            with self.subTest(data=data):
                self.domains(data)
                self.assertFailed(self.send(a), DOMAINS, "blocked_domains", "main の作業ツリー")
        (self.r / DOMAINS).unlink()
        (self.r / DOMAINS).mkdir()
        self.assertFailed(self.send(a), DOMAINS, "main の作業ツリー")
        (self.r / DOMAINS).rmdir()
        self.domains(b"\xef\xbb\xbf" + json.dumps({"blocked_domains": [CORP], "zzz": 1}).encode())
        self.assertPushed(self.send(a), a)

    def test_identity_bad_setting_fails(self):
        a = self.by()
        for value in (1, None, "", "../x", "/x", "C:/x"):
            with self.subTest(value=value):
                self.config({"identity_check": value})
                self.assertFailed(self.send(a), "identity_check は、repo からの相対 path")

    def test_identity_unreadable_header_fails(self):
        raw = "tree %s\nparent %s\nauthor a <a@example.com> 1700000000 +0000\ncommitter nobody 1700000000 +0000\n\nm\n" % (
            git(self.r, "rev-parse", "main^{tree}"), self.base)
        a = git(self.r, "hash-object", "-t", "commit", "-w", "--literally", "--stdin", stdin=raw.encode())
        git(self.r, "update-ref", "refs/heads/main", a)
        self.assertFailed(self.send(a), a, "読めない")

    def test_identity_main_worktree_unknown_fails(self):
        a = self.by()
        sep = self.tmp / "sep.git"
        (self.r / ".git").rename(sep)
        (self.r / ".git").write_text("gitdir: %s\n" % sep.as_posix(), encoding="utf-8")
        self.result_file = sep / self.result_file.name
        self.assertFailed(self.send(a), "identity_check", "main の作業ツリーが決まらない")

    def test_identity_setting_only_in_origin_applies(self):
        up = self.advance({CFG: json.dumps({"identity_check": DOMAINS})})
        self.sync()
        (self.r / CFG).unlink()
        self.assertFailed(self.send(self.by(author=BAD)), "会社のアドレス", tip=up)

    def test_identity_file_read_from_main_worktree(self):
        a = self.by(author=BAD)
        place = self.r / ".tmp" / "wt"
        git(self.r, "worktree", "add", "-q", "--detach", place.as_posix(), "main")
        self.config({"identity_check": DOMAINS}, root=place)
        self.domains({"blocked_domains": ["other.example.net"]}, root=place)
        self.assertFailed(self.send(a, src=place), "会社のアドレス")

    @unittest.skipUnless((HOOKS / "commit_identity.py").exists(), "この repo に .claude/hooks/commit_identity.py が無い")
    def test_identity_same_answers_as_hook(self):
        """commit の前の hook と同じ file を読むので、読み方と当たりの決め方がずれていないかを見る。"""
        spec = importlib.util.spec_from_file_location("commit_identity", HOOKS / "commit_identity.py")
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)
        tool = load_tool()
        for address, bad in (*ADDRESSES, ("corp.example.net", True), ("", False), ("x@corp.example.net ", True)):
            with self.subTest(address=address):
                self.assertEqual((hook.is_blocked("a <%s> 1 +0000" % address, [CORP]), tool.is_company(address, [CORP])), (bad, bad))
        good = json.dumps({"blocked_domains": [" @Corp.Example.net ", "a-b.example"], "zzz": 1}).encode()
        self.assertEqual((hook.parse_config(good), tool.parse_domains(good, "x")), ([CORP, "a-b.example"],) * 2)
        for data in BROKEN:
            data = data if isinstance(data, bytes) else data.encode()
            with self.subTest(data=data):
                self.assertRaises(ValueError, hook.parse_config, data)
                self.assertRaises(tool.Failed, tool.parse_domains, data, "x")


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
        fail_once = FAIL_ONCE
        for status, pushed in (("pushed", [a]), ("nothing", [])):       # 2 回目は送り済み
            with self.subTest(status=status):
                p = self.send_patched(fail_once, a)
                self.assertEqual((p.returncode, self.origin()), (4, a), p.err)
                r = self.result()
                self.assertEqual((r["status"], r["pushed_shas"], r["reason"]), (status, pushed, "想定外の例外: PermissionError"))

    def test_failed_reason_kept_when_write_fails_once(self):
        a, up = self.commit({"F": text(l1="a")}), self.advance({"F": text(l1="先")})
        p = self.send_patched(FAIL_ONCE, a)
        self.assertEqual((p.returncode, self.origin()), (4, up), p.err)
        r = self.result()
        self.assertEqual((r["status"], r["pushed_shas"]), ("failed", []))
        for word in ("想定外の例外: PermissionError", "ぶつか", "git worktree add --detach"):
            self.assertIn(word, r["reason"])

    def test_ancestor_check_error_is_not_no(self):
        a = self.commit({"F": text(l1="a")})
        change = ("run = m.Git.run\ndef f(self, *a, **k):\n    if a[:2] == ('merge-base', '--is-ancestor') and a[2] == %r:\n        %s\n"
                  "    return run(self, *a, **k)\nm.Git.run = f")
        for how in ("return 128, b'', 'fatal: 壊れた'", "raise m.Failed('git merge-base が壊れた')"):
            with self.subTest(how=how, where="--sha"):
                git(self.o, "update-ref", "refs/heads/main", self.base)
                p = self.send_patched(change % (a, how), a)
                self.assertEqual((p.returncode, self.origin()), (2, self.base), p.err)
                self.assertIn("壊れた", p.err)
                self.assertNotIn("辿れる", p.err)
            with self.subTest(how=how, where="送り方"):
                git(self.o, "update-ref", "refs/heads/main", self.base)
                self.assertFailed(self.send_patched(change % (self.base, how), a), "壊れた")

    def test_fetch_ref_contention_retried_once(self):
        a = self.commit({"F": text(l1="a")})
        change = ("run, n = m.Git.run, []\ndef f(self, *a, **k):\n    if a[0] == 'fetch':\n        n.append(1)\n        if len(n) <= %d:\n"
                  "            return 1, b'', 'error: cannot lock ref x'\n    return run(self, *a, **k)\nm.Git.run = f")
        self.assertFailed(self.send_patched(change % 2, a), "cannot lock ref", seen=False)
        p = self.send_patched(change % 1, a, "--dry-run")
        self.assertEqual((p.returncode, json.loads(p.out.splitlines()[-1])["status"]), (0, "dry_run"), p.err)
        self.assertPushed(self.send_patched(change % 1, a), a)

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
        p = subprocess.Popen([sys.executable, "-S", "-c", code, str(TOOL), str(self.r / ".git" / "push-queue.lock")], stdin=subprocess.PIPE,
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
        p = subprocess.Popen([sys.executable, "-S", str(TOOL), "--from", self.r.as_posix(), "--session", SID, "--sha", a, "--wait-minutes", "4"],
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

    # ---- repo の commit の前の hook（この skill だけを写した、hook の無い repo では飛ばす）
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

    @needs_hooks
    def test_recovery_commands_pass_repo_hooks(self):
        place, env = REPO.as_posix(), {**self.fake_gate(0), **self.hygiene_env()}
        commands = ("git worktree add --detach '%s' origin/main" % place, "git -C '%s' cherry-pick --no-commit 0123456789" % place,
                    "git -C '%s' add -- F" % place, self.COMMIT % place, self.COMMIT % place + " -m 'Co-Authored-By: A B <ab@example.com>'",
                    "git worktree remove '%s'" % place)
        names = sorted(p.name for p in HOOKS.glob("pre-git-*.sh"))
        self.assertIn("pre-git-commit-identity-gate.sh", names)
        for name in names:
            for command in commands:
                with self.subTest(hook=name, command=command[:40]):
                    self.assertEqual(self.hook(name, command, env=env), "")

    @needs_hooks
    def test_recovery_commit_blocked_by_unreviewed_skill(self):
        env, gate = self.fake_gate(1), "pre-git-skill-review-gate.sh"
        self.assertIn("other", self.hook(gate, self.COMMIT % Path(env["SKILL_REVIEW_REPO_ROOT"]).as_posix(), env=env))  # 作り直しの場所は同じ repo
        self.assertIn("other", self.hook(gate, "git commit -m '直した'", cwd=self.r, env=env))

    def test_guide_tells_unreviewed_skill_steps(self):
        """道具の案内: skill レビューの hook のある repo では、止まった時の 3 つの順を出す。"""
        a, up, reason = self.conflict()
        self.assertNotIn("未レビューの skill", reason)
        (self.r / ".claude" / "hooks").mkdir()
        (self.r / ".claude" / "hooks" / "pre-git-skill-review-gate.sh").write_text("", encoding="utf-8")
        reason = self.assertFailed(self.send(a), "未レビューの skill", tip=up)
        order = [reason.index(w) for w in ("自分が変えた skill なら", "担当を尋ね", "1 時間以上")]
        self.assertEqual(order, sorted(order))


if __name__ == "__main__":
    unittest.main()
