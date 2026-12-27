"""run_checks.py の試験。一時の git repo に小さな検査と試験を置き、束ね方と終了コードを確かめる。

実行: python .claude/skills/_shared/scripts/test_run_checks.py
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_checks  # noqa: E402

MAIN = '\nif __name__ == "__main__":\n    main()\n'
OK = "def main():\n    print('fine')\n" + MAIN


class RunChecksTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q")
        self.put("test_ok.py", OK)

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

    def put(self, rel, text, track=True):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        if track:
            self.git("add", "--", rel)

    def call(self, *argv, checks=(), serial=()):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = run_checks.main(list(argv), root=self.root, checks=list(checks), serial=dict.fromkeys(serial, "理由"))
        return code, out.getvalue()

    def test_全部通れば0で件数が合う(self):
        self.put("check.py", OK)
        code, out = self.call(checks=[["check.py"]])
        self.assertEqual(code, 0, out)
        self.assertIn("SUMMARY PASS=2 FAIL=0", out)

    def test_1本でも落ちれば1で名前と出力の終わりが出る(self):
        self.put("check.py", "import sys\nprint('壊れた所はここ')\nsys.exit(3)\n")
        code, out = self.call(checks=[["check.py", "--strict"]])
        self.assertEqual(code, 1, out)
        self.assertIn("SUMMARY PASS=1 FAIL=1", out)
        self.assertRegex(out, r"FAIL .*check\.py --strict")
        self.assertIn("壊れた所はここ", out)

    def test_時間の上限を超えたら子の出力の口が開いていてもFAILで終わる(self):
        self.put("slow.py", "import subprocess, sys\n"
                            "subprocess.run([sys.executable, '-S', '-c', 'import time; time.sleep(60)'])\n")
        begin = time.monotonic()
        code, out = self.call("--timeout", "2", checks=[["slow.py"]])
        self.assertEqual(code, 1, out)
        self.assertIn("時間の上限", out)
        self.assertLess(time.monotonic() - begin, 50)

    def test_shの検査はWSLでないbashで動く(self):
        self.put("check.sh", "test -f check.sh && uname -s\nexit 1\n")   # わざと落として出力を見る
        code, out = self.call(checks=[["check.sh"]])
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"\| (MINGW|MSYS)" if os.name == "nt" else r"\| \w+")

    def test_試験は4つの形を拾い追跡外とfixtureとrun_testsの下は拾わない(self):
        self.put("a/x.test.sh", "exit 0\n")
        self.put("a/test_y.sh", "exit 0\n")
        self.put("b/scripts/tests/run_tests.py", OK)
        self.put("b/scripts/tests/test_inner.py", OK)
        self.put("c/scripts/tests/test_alone.py", OK)
        self.put("d/fixtures/test_fixture.py", OK)
        self.put("test_untracked.py", OK, track=False)
        self.put("data/test-run-gating.json", "{}")
        self.assertEqual(run_checks.find_tests(self.root), [
            "a/test_y.sh", "a/x.test.sh", "b/scripts/tests/run_tests.py", "c/scripts/tests/test_alone.py", "test_ok.py"])

    def test_入口の無い試験は何も走らずに通るのでFAILにする(self):
        self.put("test_silent.py", "import unittest\nclass T(unittest.TestCase):\n    def test_a(self): self.fail()\n")
        code, out = self.call()
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"FAIL .*test_silent\.py")
        self.assertIn("__main__", out)

    def test_unittestを使わず上から確かめる試験は入口が無くても回す(self):
        self.put("test_plain.py", "assert 1 + 1 == 2\n")
        self.assertEqual(self.call()[0], 0)
        self.put("test_plain.py", "assert 1 + 1 == 3\n")
        code, out = self.call()
        self.assertEqual(code, 1)
        self.assertIn("AssertionError", out)

    def test_試験が1本も見つからなければ2(self):
        self.git("rm", "-q", "--cached", "test_ok.py")
        code, _ = self.call()
        self.assertEqual(code, 2)

    def test_直列の指定の試験は並列の物が全部終わった後に始まる(self):
        self.put("test_a_solo.py", "import pathlib, sys\nsys.exit(0 if pathlib.Path('done').exists() else 1)\n")
        self.put("test_z.py", "import pathlib, time\ntime.sleep(1.5)\npathlib.Path('done').write_text('')\n")
        code, out = self.call("--jobs", "3", serial=["test_a_solo.py"])
        self.assertEqual(code, 0, out)

    def test_作業ツリーから消えた試験は異常終了せずFAILにして残りも回す(self):
        self.put("test_a_gone.py", OK)
        (self.root / "test_a_gone.py").unlink()
        code, out = self.call()
        self.assertEqual(code, 1, out)
        self.assertIn("SUMMARY PASS=1 FAIL=1", out)

    def test_通った試験の中で飛ばした件数を見せる(self):
        self.put("test_skip.py", "import unittest\nclass T(unittest.TestCase):\n"
                                 "    @unittest.skip('道具が無い')\n    def test_a(self): pass\n"
                                 "    def test_b(self): pass\n"
                                 "if __name__ == '__main__': unittest.main()\n")
        code, out = self.call()
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"PASS .*test_skip\.py（中で飛ばした試験 1 件）")
        self.assertRegex(out, r"(?m)test_ok\.py$")

    def test_harnessのfileは種別に当たる物だけを組に分けて漏れなく渡す(self):
        self.put("check.sh", "exit 0\n")
        self.put(".claude/skills/a/criteria.json", "{}")
        self.put("docs/note.md", "x")
        for count in (0, 12, 13):
            for i in range(count):
                self.put(f".claude/skills/s{i:02}/SKILL.md", "x")
            jobs = run_checks.build_jobs(self.root, [["check.sh", run_checks.HARNESS]])
            groups = [args[1:] for _, args, is_test in jobs if not is_test]
            with self.subTest(count):
                self.assertEqual([len(g) for g in groups], {0: [], 12: [12], 13: [12, 1]}[count])
                self.assertEqual(sum(groups, []), [f".claude/skills/s{i:02}/SKILL.md" for i in range(count)])

    def test_使い方の誤りは2(self):
        for argv in (["--shard", "0/3"], ["--shard", "4/3"], ["--shard", "abc"], ["--jobs", "0"], ["--jobs", "-1"]):
            with self.subTest(argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                self.call(*argv)
            self.assertEqual(caught.exception.code, 2)
        self.assertEqual(self.call("--shard", "3/3")[0], 2)   # 回す物は 1 本だけ

    def test_onlyは名前で絞り当たらなければ2(self):
        self.put("check.py", "raise SystemExit(1)\n")
        self.assertEqual(self.call("--only", "test_ok", checks=[["check.py"]])[0], 0)
        self.assertEqual(self.call("--only", "nothing-like-this")[0], 2)

    def test_shardは重ならず漏れずに分ける(self):
        for i in range(5):
            self.put(f"test_{i}.py", OK)
        whole = self.call("--list")[1].splitlines()
        parts = [self.call("--list", "--shard", f"{i}/3")[1].splitlines() for i in (1, 2, 3)]
        self.assertEqual(sorted(sum(parts, [])), sorted(whole))
        self.assertEqual(len(whole), 6)

    def test_実データの一覧の検査と除外と直列は実在する(self):
        repo = HERE.parents[3]
        for rel in [c[0] for c in run_checks.CHECKS] + list(run_checks.EXCLUDED) + list(run_checks.SERIAL):
            self.assertTrue((repo / rel.split()[0]).is_file(), rel)


if __name__ == "__main__":
    unittest.main()
