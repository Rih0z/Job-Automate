"""lint_code.py の試験（CR-218）。実行: python .claude/skills/_shared/scripts/test_lint_code.py

前半は、道具と pip の起動（lint_code.launch）を差し替え、git だけを本物で動かす。
後半（RealTools）は本物の ruff と ShellCheck に、わざと入れた誤りを見つけさせる。道具が無い手元では飛ばし、CI では入れる。
"""
import hashlib
import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lint_code  # noqa: E402
import run_checks  # noqa: E402

EXE = ".exe" if os.name == "nt" else ""
TOOLS = ("ruff", "shellcheck")
GOOD_PY = "print(1)\n"
GOOD_SH = '#!/usr/bin/env bash\nset -u\necho "$1"\n'


def done(code=0, out=""):
    return subprocess.CompletedProcess([], code, out.encode("utf-8"))


def put_tools(home, names=TOOLS, mark=""):
    (home / "bin").mkdir(parents=True, exist_ok=True)
    for name in names:
        (home / "bin" / (name + EXE)).write_text(mark, encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.root = self.top / "repo"
        self.root.mkdir()
        self.git("init", "-q")

    def git(self, *args):
        subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=self.root, check=True, capture_output=True)

    def put(self, rel, text, track=True):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="")
        if track:
            self.git("add", "--", rel)

    def call(self, *argv, home, ci=None):
        env = {k: v for k, v in os.environ.items() if k != "GITHUB_ACTIONS"}
        if ci is not None:
            env["GITHUB_ACTIONS"] = ci
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out):
            code = lint_code.main(list(argv), root=self.root, home=home)
        return code, out.getvalue()


class FakeTools(Base):
    def setUp(self):
        super().setUp()
        self.put("a.py", GOOD_PY)
        self.put("b.sh", GOOD_SH)
        self.home = self.top / "tools" / "0123"
        self.calls = []            # (道具か pip の名前, 引数の並び, 時間の上限)
        self.answers = {}          # 道具の名前 → 返す物か、出す例外
        self.pip = self.pip_puts_all
        real = lint_code.launch

        def launch(command, cwd, timeout=None):
            command = [str(c) for c in command]
            name = "pip" if command[1:3] == ["-m", "pip"] else Path(command[0]).name.removesuffix(".exe")
            if name == "git":
                return real(command, cwd, timeout)
            self.calls.append((name, command, timeout))
            if name == "pip":
                return self.pip(Path(command[command.index("--target") + 1]))
            answer = self.answers.get(name, done())
            if isinstance(answer, Exception):
                raise answer
            return answer

        patcher = mock.patch.object(lint_code, "launch", launch)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def pip_puts_all(target):
        put_tools(target, mark="pip")
        return done(0, "Successfully installed")

    def names(self):
        return [name for name, _, _ in self.calls]

    def files_given_to(self, tool):
        command = next(c for name, c, _ in self.calls if name == tool)
        return sorted(command[command.index("--") + 1:])

    def assert_nothing_left(self):
        left = list(self.home.parent.iterdir()) if self.home.parent.exists() else []
        self.assertEqual(left, [])

    def assert_only_home(self):
        self.assertEqual(list(self.home.parent.iterdir()), [self.home])

    def assert_skipped(self, code, out):
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines()[0], "OK (skipped=1)")
        self.assertIn("lint_code.py --install", out)
        self.assertEqual(run_checks.skipped(out), 1)
        self.assertEqual(self.names(), [])

    def test_道具が無い手元では飛ばしたと出し何も取得しない(self):  # L1
        for ci in (None, "false", "1", ""):
            with self.subTest(GITHUB_ACTIONS=ci):
                self.assert_skipped(*self.call(home=self.home, ci=ci))
                self.assert_nothing_left()

    def test_片方の道具だけでは確かめた事にしない(self):  # L2
        for only in TOOLS:
            with self.subTest(only=only):
                home = self.top / only / "0123"
                put_tools(home, [only])
                self.assert_skipped(*self.call(home=home))

    def test_PATHにある道具は使わない(self):  # L3
        put_tools(self.top / "elsewhere")
        path = str(self.top / "elsewhere" / "bin") + os.pathsep + os.environ["PATH"]
        with mock.patch.dict(os.environ, {"PATH": path}):
            self.assert_skipped(*self.call(home=self.home))

    def test_CIでは道具を入れてから流す(self):  # L4
        code, out = self.call(home=self.home, ci="true")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.names()[0], "pip")
        self.assertEqual(sorted(self.names()[1:]), sorted(TOOLS))
        _, command, timeout = self.calls[0]
        for flag in ("--require-hashes", "--no-deps", "--only-binary", "--target"):
            self.assertIn(flag, command)
        self.assertEqual(command[command.index("--only-binary") + 1], ":all:")
        self.assertEqual(command[command.index("-r") + 1], str(lint_code.REQUIREMENTS))
        self.assertEqual(timeout, 300)
        for _, command, _ in self.calls[1:]:
            self.assertEqual(Path(command[0]).parent, self.home / "bin")
        self.assert_only_home()

    def test_CIでも道具が揃っていれば取得しない(self):  # L5
        put_tools(self.home)
        code, out = self.call(home=self.home, ci="true")
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(self.names()), sorted(TOOLS))

    def test_入れられなければ失敗し何も残さない(self):  # L6
        def fails(target):
            put_tools(target, ["ruff"])
            return done(1, "hash が合わない所")

        def half(target):
            put_tools(target, ["ruff"])
            return done(0, "片方だけ入れた所")

        def slow(target):
            put_tools(target, ["ruff"])
            raise subprocess.TimeoutExpired("pip", 300)

        def missing(_target):
            raise FileNotFoundError("python")

        cases = [(fails, "hash が合わない所"), (half, "片方だけ入れた所"), (slow, "300"), (missing, "起動")]
        for pip, said in cases:
            for argv, ci in ((), "true"), (("--install",), None):
                with self.subTest(pip=pip.__name__, argv=argv):
                    self.pip, self.calls = pip, []
                    code, out = self.call(*argv, home=self.home, ci=ci)
                    self.assertEqual(code, 1, out)
                    self.assertIn(said, out)
                    self.assertEqual(self.names(), ["pip"])
                    self.assert_nothing_left()

    def test_同時に入れて先に置かれたらそれを使う(self):  # L7
        def other_first(target):
            put_tools(self.home, mark="先")
            return self.pip_puts_all(target)

        self.pip = other_first
        code, out = self.call(home=self.home, ci="true")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.home / "bin" / ("ruff" + EXE)).read_text(encoding="utf-8"), "先")
        self.assert_only_home()

    def test_先に置かれた物が片方だけなら変えずに消すよう案内して失敗する(self):  # L7
        def other_half(target):
            put_tools(self.home, ["ruff"], mark="先")
            return self.pip_puts_all(target)

        for before in (False, True):  # pip の間に置かれた時と、始める前から残っていた時
            with self.subTest(before=before):
                self.home = self.top / f"tools-{before}" / "0123"
                self.pip = self.pip_puts_all if before else other_half
                if before:
                    put_tools(self.home, ["ruff"], mark="先")
                code, out = self.call("--install", home=self.home)
                self.assertEqual(code, 1, out)
                self.assertIn(str(self.home), out)
                self.assertIn("消して", out)
                self.assertEqual({p.name: p.read_text(encoding="utf-8") for p in (self.home / "bin").iterdir()}, {"ruff" + EXE: "先"})
                self.assert_only_home()

    def test_置き場が無いのに置けなければ消す案内でなくやり直しを案内する(self):  # L7
        with mock.patch.object(Path, "rename", side_effect=PermissionError("使用中")):
            code, out = self.call("--install", home=self.home)
        self.assertEqual(code, 1, out)
        self.assertIn("使用中", out)
        self.assertIn("やり直す", out)
        self.assertNotIn("消して", out)
        self.assert_nothing_left()

    def test_installは揃っていれば何もしない(self):  # L8
        put_tools(self.home)
        code, out = self.call("--install", home=self.home)
        self.assertEqual((code, self.names()), (0, []), out)

    def test_installは手元でも入れ検査は流さない(self):  # L9
        code, out = self.call("--install", home=self.home)
        self.assertEqual((code, self.names()), (0, ["pip"]), out)
        self.assert_only_home()

    def test_知らない引数は2で終わり何も起動しない(self):
        put_tools(self.home)
        with self.assertRaises(SystemExit) as caught, contextlib.redirect_stderr(io.StringIO()):
            self.call("--unknown", home=self.home)
        self.assertEqual((caught.exception.code, self.names()), (2, []))

    def test_指摘は1で確かめられない時は2を優先して返す(self):  # L10
        put_tools(self.home)
        for ruff, shellcheck, want in ((0, 0, 0), (1, 0, 1), (0, 1, 1), (2, 0, 2), (1, 2, 2), (0, 3, 2)):
            with self.subTest(ruff=ruff, shellcheck=shellcheck):
                self.calls, self.answers = [], {"ruff": done(ruff, "R の文"), "shellcheck": done(shellcheck, "S の文")}
                code, out = self.call(home=self.home)
                self.assertEqual(code, want, out)
                self.assertEqual(sorted(self.names()), sorted(TOOLS))
                self.assertIn("R の文", out)
                self.assertIn("S の文", out)

    def test_道具を起動できなければ2で終わる(self):  # L11
        put_tools(self.home)
        for tool in TOOLS:
            with self.subTest(tool=tool):
                self.calls, self.answers = [], {tool: OSError("長すぎる")}
                code, out = self.call(home=self.home)
                self.assertEqual(code, 2, out)
                self.assertIn(tool, out)
                self.assertEqual(sorted(self.names()), sorted(TOOLS))

    def test_想定外の例外は隠さない(self):  # L12
        put_tools(self.home)
        self.answers = {"ruff": RuntimeError("想定外")}
        with self.assertRaisesRegex(RuntimeError, "想定外"):
            self.call(home=self.home)

    def test_追跡したfileのうちわざと壊した物を除いて渡す(self):  # L13
        put_tools(self.home)
        for rel in ("x/fixtures/c.py", "fixtures/c.py", "x/mutants/y/c.py", "my_fixtures/f.py", "日本 語.py"):
            self.put(rel, GOOD_PY)
        for rel in ("x/mutants/d.sh", "mutants/d.sh", "x/fixtures/d.sh"):
            self.put(rel, GOOD_SH)
        self.put("e.py", GOOD_PY, track=False)
        code, out = self.call(home=self.home)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.files_given_to("ruff"), ["a.py", "my_fixtures/f.py", "日本 語.py"])
        self.assertEqual(self.files_given_to("shellcheck"), ["b.sh"])

    def test_対象が無ければ確かめた事にせず2で終わる(self):  # L14
        put_tools(self.home)
        for gone, kept in (("a.py", "b.sh"), ("b.sh", "a.py")):
            with self.subTest(gone=gone):
                self.git("add", "--", kept)
                self.git("rm", "-q", "--cached", "--ignore-unmatch", gone)
                code, out = self.call(home=self.home)
                self.assertEqual((code, self.names()), (2, []), out)
                self.assertIn("1 本も無い", out)

    def test_gitが失敗したら一覧が返っていても2で終わる(self):  # L14
        put_tools(self.home)
        inner = lint_code.launch
        listed = subprocess.CompletedProcess([], 128, b"a.py\0b.sh\0")
        for answer in (listed, FileNotFoundError("git が無い")):
            def launch(command, cwd, timeout=None, answer=answer):
                if command[0] != "git":
                    return inner(command, cwd, timeout)
                if isinstance(answer, Exception):
                    raise answer
                return answer

            with self.subTest(answer=answer), mock.patch.object(lint_code, "launch", launch):
                code, out = self.call(home=self.home)
                self.assertEqual((code, self.names()), (2, []), out)
                self.assertIn("git", out)


class Entry(Base):
    """script を別のプロセスで起動した時の、出力と終了コード（run_checks.py が見る物）。"""

    def start(self):
        rel = ".claude/skills/_shared/scripts/"
        (self.root / rel).mkdir(parents=True, exist_ok=True)
        for name in ("lint_code.py", "lint-requirements.txt"):
            shutil.copy(HERE / name, self.root / rel / name)
        env = {k: v for k, v in os.environ.items() if k not in ("GITHUB_ACTIONS", "PYTHONUTF8", "PYTHONIOENCODING")}
        # -S: site-packages の .pth を読まない（読むと起動が重い端末がある。CR-235）
        r = subprocess.run([sys.executable, "-S", "-B", str(self.root / rel / "lint_code.py")], cwd=self.top, env=env, capture_output=True)
        return r.returncode, (r.stdout + r.stderr).decode("utf-8")

    def test_道具が無ければ飛ばしたと出して0で終わる(self):
        code, out = self.start()
        self.assertEqual((code, run_checks.skipped(out)), (0, 1), out)

    def test_確かめられなければ終了コードは2になる(self):
        self.put("a.py", GOOD_PY)
        self.put("b.sh", GOOD_SH)
        put_tools(lint_code.tool_home(self.root, lint_code.REQUIREMENTS), mark="実行できない中身")
        code, out = self.start()
        self.assertEqual(code, 2, out)

    def test_run_checksの一覧に登録してある(self):
        self.assertIn([".claude/skills/_shared/scripts/lint_code.py"], run_checks.CHECKS)


class ToolHome(Base):
    def test_作業ツリーを分けても道具の場所は同じ(self):  # L15
        self.git("-c", "user.name=x", "-c", "user.email=x@example.invalid", "commit", "-q", "--allow-empty", "-m", "x")
        self.git("worktree", "add", "-q", "--detach", str(self.top / "other"))
        home = lint_code.tool_home(self.root, lint_code.REQUIREMENTS)
        self.assertEqual(home, lint_code.tool_home(self.top / "other", lint_code.REQUIREMENTS))
        self.assertEqual(home.parent.resolve(), self.root / ".tmp" / "lint-tools")

    def test_requirementsが変われば道具の場所も変わる(self):  # L16
        homes = set()
        for text in ("ruff==1\n", "ruff==2\n"):
            (self.top / "r.txt").write_text(text, encoding="utf-8")
            homes.add(lint_code.tool_home(self.root, self.top / "r.txt"))
        self.assertEqual(len(homes), 2)

    def test_改行だけが違うrequirementsは同じ場所になる(self):  # L16
        expected = hashlib.sha256(b"ruff==1\n").hexdigest()[:12]
        for text in ("ruff==1\n", "ruff==1\r\n"):
            with self.subTest(text=text):
                (self.top / "r.txt").write_text(text, encoding="utf-8", newline="")
                self.assertEqual(Path(lint_code.tool_home(self.root, self.top / "r.txt") or "").name, expected)

    def test_requirementsは全部のpackageの版と2つ以上のhashを固定する(self):  # L17
        text = re.sub(r"\\\n", " ", re.sub(r"(?m)^#.*\n", "", lint_code.REQUIREMENTS.read_text(encoding="utf-8")))
        lines = [line for line in text.splitlines() if line.strip()]
        self.assertEqual([line.split("==")[0] for line in lines], ["ruff", "shellcheck-py"])
        for line in lines:
            self.assertRegex(line, r"^[a-z-]+==[0-9.]+ ")
            self.assertGreaterEqual(len(set(re.findall(r"--hash=sha256:[0-9a-f]{64}\b", line))), 2, line)


BAD_PY = {
    "E722": "try:\n    print(1)\nexcept:\n    print(2)\n",
    "F821": "print(nothing_here)\n",
    "W605": 'print("\\ ")\n',
    "PLE0101": "class A:\n    def __init__(self):\n        return 1\n",
    "B002": "n = 1\nprint(++n)\n",
    "B005": 'print("abc".strip("aab"))\n',
    "B006": "def f(a=[]):\n    return a\n",
    "B008": "def g():\n    return 1\n\n\ndef f(a=g()):\n    return a\n",
    "B012": "def f():\n    try:\n        print(1)\n    finally:\n        return 1\n",
    "B015": "a = 1\na == 2\n",
    "B021": 'def f(a):\n    f"""{a}"""\n',
    "B025": "try:\n    print(1)\nexcept ValueError:\n    print(2)\nexcept ValueError:\n    print(3)\n",
    "B029": "try:\n    print(1)\nexcept ():\n    print(2)\n",
    "B032": "d = {}\nd['a']: 1\n",
    "bad.py": "def f(:\n",
}
HEAD = "#!/usr/bin/env bash\n"
BAD_SH = {
    "SC2086": HEAD + "ls $1\n",
    "SC2031": HEAD + "n=0\nprintf 'a\\n' | while read -r l; do n=$l; done\necho \"$n\"\n",
    "SC1001": HEAD + 'case "$1" in *\\Work\\*) echo 1 ;; esac\n',
    "bad.sh": HEAD + "if true; then\n",
    "SC2155": HEAD + 'export A="$(ls)"\n',
}

IGNORED_PY = {
    "F401": "import os\n",
    "F841": "def f():\n    a = 1\n",
    "PLE2515": 'print("a\u200b")\n',
}
IGNORED_SH = {
    "SC1007": HEAD + "HOME= ls\n",
    "SC1010": HEAD + "echo done; ls done\n",
    "SC2015": HEAD + '[ -n "$1" ] && ls a || ls b\n',
    "SC2016": HEAD + "echo '$x'\n",
    "SC2088": HEAD + 'case "$1" in "~/"*) echo 1 ;; esac\n',
    "SC2119": HEAD + 'f() { echo "$1"; }\nf\n',
    "SC2120": HEAD + 'f() { echo "$1"; }\nf\n',
    "SC2126": HEAD + "grep a b.txt | wc -l\n",
    "SC2181": HEAD + "ls\nif [ $? -eq 0 ]; then echo 1; fi\n",
    "SC2337": HEAD + "set -o pipefail\nprintf 'a' | grep -q a\necho $?\n",
}


class RealTools(Base):
    @classmethod
    def setUpClass(cls):
        cls.home = lint_code.tool_home(lint_code.ROOT, lint_code.REQUIREMENTS)
        if all((cls.home / "bin" / (t + EXE)).is_file() for t in TOOLS):
            return
        if os.environ.get("GITHUB_ACTIONS") != "true":
            raise unittest.SkipTest("道具が無い（入れる: lint_code.py --install）")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = lint_code.main(["--install"])
        if code != 0:
            raise AssertionError("CI で道具を入れられない:\n" + out.getvalue())

    def setUp(self):
        super().setUp()
        self.put("a.py", GOOD_PY)
        self.put("b.sh", GOOD_SH)

    def test_良いfileだけなら通る(self):  # R1
        self.put("crlf.py", "def f():\r\n    return 1\r\n")
        code, out = self.call(home=self.home)
        self.assertEqual(code, 0, out)

    def test_誤りを1つ入れると失敗し規則の名前が出る(self):  # R2
        for rel, bodies in (("bad.py", BAD_PY), ("bad.sh", BAD_SH)):
            for rule, body in bodies.items():
                with self.subTest(rule=rule):
                    self.put(rel, body)
                    code, out = self.call(home=self.home)
                    self.assertEqual(code, 1, out)
                    self.assertIn(rule, out)
            self.put(rel, GOOD_PY if rel == "bad.py" else GOOD_SH)

    def test_除いた規則では落ちず除くのをやめると落ちる(self):  # R3
        for rel, ignored, bodies in (("c.py", "RUFF_IGNORED", IGNORED_PY), ("d.sh", "SHELLCHECK_IGNORED", IGNORED_SH)):
            self.assertEqual(set(getattr(lint_code, ignored)), set(bodies))
            for rule, body in bodies.items():
                with self.subTest(rule=rule):
                    self.put(rel, body)
                    code, out = self.call(home=self.home)
                    self.assertEqual(code, 0, out)
                    kept = {k: v for k, v in getattr(lint_code, ignored).items() if k != rule}
                    with mock.patch.object(lint_code, ignored, kept):
                        code, out = self.call(home=self.home)
                    self.assertEqual(code, 1, out)
                    self.assertIn(rule, out)
            self.put(rel, GOOD_PY if rel == "c.py" else GOOD_SH)

    def test_理由つきの行ごとの除外が効く(self):  # R4
        self.put("c.py", BAD_PY["E722"].replace("except:", "except:  # noqa: E722 — 理由"))
        self.put("d.sh", HEAD + "# 前の行\n# shellcheck disable=SC2086 # 理由\nls $1\n")
        code, out = self.call(home=self.home)
        self.assertEqual(code, 0, out)

    def test_repoに置かれた設定で結果が変わらない(self):  # R5
        self.put("ruff.toml", '[lint.per-file-ignores]\n"**" = ["ALL"]\n')
        self.put(".shellcheckrc", "disable=all\n")
        self.put("c.py", BAD_PY["E722"])
        self.put("d.sh", BAD_SH["SC2086"])
        code, out = self.call(home=self.home)
        self.assertEqual(code, 1, out)
        self.assertIn("E722", out)
        self.assertIn("SC2086", out)


if __name__ == "__main__":
    unittest.main()
