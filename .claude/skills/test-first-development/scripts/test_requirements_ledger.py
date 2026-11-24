"""requirements_ledger.py のテスト（標準ライブラリの unittest のみ）。

実行: python -m unittest discover -s .claude/skills/test-first-development/scripts -p "test_*.py"
期待値は計画（台帳スクリプトの仕様）から導いたもので、実装の出力を写したものではない。
"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import requirements_ledger as rl  # noqa: E402

SCRIPT = HERE / "requirements_ledger.py"
NOW = "2026-11-12T10:00:00Z"
LATER = "2026-11-12T11:00:00Z"
STATES = ["pending", "in-progress", "passing", "withdrawn"]


def entry(**kw):
    base = {
        "id": "R-001", "text": "ログインできる", "kind": "feature", "priority": "P2",
        "status": "pending", "added": NOW, "updated": NOW,
        "tests": [], "evidence": None, "reason": None,
    }
    base.update(kw)
    return base


def ledger(*entries):
    return {"schema": "requirements/v1", "requirements": list(entries)}


def always(_p):
    return True


def never(_p):
    return False


# ---------------------------------------------------------------- 関数のテスト

class NextIdTest(unittest.TestCase):
    def test_空の台帳の最初の_id_は_R_001(self):
        self.assertEqual(rl.next_id(ledger()), "R-001")

    def test_R_002_の次は_R_003(self):
        self.assertEqual(rl.next_id(ledger(entry(id="R-001"), entry(id="R-002"))), "R-003")

    def test_手で足した_R_007_があれば次は_R_008(self):
        self.assertEqual(rl.next_id(ledger(entry(id="R-001"), entry(id="R-007"))), "R-008")

    def test_R_999_の次は桁を伸ばして_R_1000(self):
        self.assertEqual(rl.next_id(ledger(entry(id="R-999"))), "R-1000")


class AllowedTest(unittest.TestCase):
    ALLOWED = {
        ("pending", "in-progress"), ("pending", "withdrawn"),
        ("in-progress", "pending"), ("in-progress", "in-progress"),
        ("in-progress", "passing"), ("in-progress", "withdrawn"),
        ("passing", "in-progress"),
    }

    def test_16_組が遷移表どおりに判定される(self):
        for a in STATES:
            for b in STATES:
                with self.subTest(a=a, b=b):
                    self.assertEqual(rl.allowed(a, b), (a, b) in self.ALLOWED)

    def test_可は_7_組で不可は_9_組(self):
        n = sum(rl.allowed(a, b) for a in STATES for b in STATES)
        self.assertEqual(n, 7)


class ReachableTest(unittest.TestCase):
    def test_withdrawn_から出る_3_組だけが到達できない(self):
        unreachable = {("withdrawn", "pending"), ("withdrawn", "in-progress"), ("withdrawn", "passing")}
        for a in STATES:
            for b in STATES:
                with self.subTest(a=a, b=b):
                    self.assertEqual(rl.reachable(a, b), (a, b) not in unreachable)


class NormalizeTestPathTest(unittest.TestCase):
    def test_バックスラッシュはスラッシュになる(self):
        self.assertEqual(rl.normalize_test_path("a\\b.py"), "a/b.py")

    def test_先頭の_ドットスラッシュは除く(self):
        self.assertEqual(rl.normalize_test_path("./a.py"), "a.py")

    def test_重なったスラッシュは_1_つになる(self):
        self.assertEqual(rl.normalize_test_path("a//b.py"), "a/b.py")

    def test_絶対パスとドライブ名と親への移動は拒否する(self):
        for p in [".", "./", "//", "/a.py", "C:\\a.py", "C:/a.py", "../a.py", "a/../../b.py"]:
            with self.subTest(p=p):
                with self.assertRaises(ValueError):
                    rl.normalize_test_path(p)


class TransitionTest(unittest.TestCase):
    def test_in_progress_から_passing_で_updated_が_now_になる(self):
        e = entry(status="in-progress", tests=["t/a.py"])
        out = rl.transition(e, "passing", evidence="pytest: 3 passed", now=LATER, exists=always)
        self.assertEqual(out["status"], "passing")
        self.assertEqual(out["updated"], LATER)
        self.assertEqual(out["evidence"], "pytest: 3 passed")

    def test_元の_entry_は書き換えない(self):
        e = entry(status="in-progress", tests=["t/a.py"])
        before = copy.deepcopy(e)
        rl.transition(e, "passing", evidence="ok", now=LATER, exists=always)
        self.assertEqual(e, before)

    def test_再オープンで_evidence_が_null_になり_tests_は残る(self):
        e = entry(status="passing", tests=["t/a.py"], evidence="ok")
        out = rl.transition(e, "in-progress", now=LATER, exists=always)
        self.assertIsNone(out["evidence"])
        self.assertEqual(out["tests"], ["t/a.py"])

    def test_再オープンに_evidence_を付けると拒否する(self):
        e = entry(status="passing", tests=["t/a.py"], evidence="ok")
        with self.assertRaises(rl.TransitionError):
            rl.transition(e, "in-progress", evidence="new", now=LATER, exists=always)

    def test_in_progress_から_pending_と_withdrawn_で_evidence_が_null_になる(self):
        e = entry(status="in-progress", evidence="途中")
        self.assertIsNone(rl.transition(e, "pending", now=LATER, exists=always)["evidence"])
        out = rl.transition(e, "withdrawn", reason="不要になった", now=LATER, exists=always)
        self.assertIsNone(out["evidence"])
        self.assertEqual(out["reason"], "不要になった")

    def test_tests_は追記で既存が残り重複は_1_つになる(self):
        e = entry(status="in-progress", tests=["t/a.py"])
        out = rl.transition(e, "in-progress", tests=["t\\b.py", "./t/a.py"], now=LATER, exists=always)
        self.assertEqual(out["tests"], ["t/a.py", "t/b.py"])

    def test_in_progress_のまま_evidence_を付けると_evidence_と_updated_が変わる(self):
        e = entry(status="in-progress", tests=["t/a.py"], evidence="x")
        out = rl.transition(e, "in-progress", evidence="y", now=LATER, exists=always)
        self.assertEqual((out["evidence"], out["updated"]), ("y", LATER))

    def test_空白だけの_evidence_と_reason_は拒否する(self):
        e = entry(status="in-progress", tests=["t/a.py"])
        with self.assertRaises(rl.TransitionError):
            rl.transition(e, "passing", evidence="  ", now=LATER, exists=always)
        with self.assertRaises(rl.TransitionError):
            rl.transition(entry(), "withdrawn", reason=" ", now=LATER, exists=always)
        with self.assertRaises(rl.TransitionError):
            rl.transition(e, "in-progress", evidence=" ", now=LATER, exists=always)

    def test_手で書いた_in_progress_の空白だけの_evidence_では_passing_にできない(self):
        e = entry(status="in-progress", tests=["t/a.py"], evidence="  ")
        with self.assertRaises(rl.TransitionError):
            rl.transition(e, "passing", now=LATER, exists=always)

    def test_in_progress_のまま引数なしなら何も変わらない(self):
        e = entry(status="in-progress", tests=["t/a.py"], evidence="x")
        out = rl.transition(e, "in-progress", now=LATER, exists=always)
        self.assertEqual(out, e)

    def test_passing_は_tests_が無いと拒否する(self):
        e = entry(status="in-progress")
        with self.assertRaises(rl.TransitionError):
            rl.transition(e, "passing", evidence="ok", now=LATER, exists=always)

    def test_passing_は_tests_が実在しないと拒否する(self):
        e = entry(status="in-progress", tests=["t/a.py"])
        with self.assertRaises(rl.TransitionError):
            rl.transition(e, "passing", evidence="ok", now=LATER, exists=never)

    def test_passing_は_evidence_が無いと拒否する(self):
        e = entry(status="in-progress", tests=["t/a.py"])
        with self.assertRaises(rl.TransitionError):
            rl.transition(e, "passing", now=LATER, exists=always)

    def test_withdrawn_は_reason_が無いと拒否する(self):
        with self.assertRaises(rl.TransitionError):
            rl.transition(entry(), "withdrawn", now=LATER, exists=always)

    def test_遷移表で不可の組は拒否する(self):
        for a, b in [("pending", "passing"), ("passing", "withdrawn"), ("withdrawn", "in-progress")]:
            with self.subTest(a=a, b=b):
                e = entry(status=a, reason="r" if a == "withdrawn" else None,
                          tests=["t/a.py"], evidence="ok" if a == "passing" else None)
                with self.assertRaises(rl.TransitionError):
                    rl.transition(e, b, evidence="ok" if b in ("in-progress", "passing") and a != "passing" else None,
                                  reason="r" if b == "withdrawn" else None,
                                  now=LATER, exists=always)


class AddRequirementTest(unittest.TestCase):
    def test_add_で_pending_P2_の要件が入り_added_と_updated_が_now(self):
        led, e, warnings = rl.add_requirement(ledger(), "検索できる", "feature", None, NOW)
        self.assertEqual(e, entry(id="R-001", text="検索できる"))
        self.assertEqual(led["requirements"], [e])
        self.assertEqual(warnings, [])

    def test_空白の違いだけの同じ原文が_open_にあれば警告して追加する(self):
        led0 = ledger(entry(text="検索 できる"))
        led, e, warnings = rl.add_requirement(led0, " 検索\nできる ", "feature", "P1", NOW)
        self.assertEqual(len(led["requirements"]), 2)
        self.assertEqual(e["priority"], "P1")
        self.assertEqual(len(warnings), 1)
        self.assertIn("R-001", warnings[0])

    def test_同じ原文でも_passing_と_withdrawn_だけなら警告しない(self):
        led0 = ledger(entry(status="passing", tests=["t/a.py"], evidence="ok", text="検索できる"),
                      entry(id="R-002", status="withdrawn", reason="r", text="検索できる"))
        _, _, warnings = rl.add_requirement(led0, "検索できる", "feature", None, NOW)
        self.assertEqual(warnings, [])

    def test_空白だけの原文は拒否する(self):
        with self.assertRaises(rl.LedgerError):
            rl.add_requirement(ledger(), " \n\t", "feature", None, NOW)


class ValidateTest(unittest.TestCase):
    def test_正しい台帳は違反_0(self):
        led = ledger(
            entry(),
            entry(id="R-002", status="in-progress", tests=["t/a.py"], evidence="途中"),
            entry(id="R-003", status="passing", tests=["t/a.py"], evidence="ok"),
            entry(id="R-004", status="withdrawn", reason="不要"),
        )
        self.assertEqual(rl.validate(led, always), [])

    def test_形の違反はそれぞれ_1_件で該当する検査の語を含む(self):
        cases = {
            "必須欄の欠け": (ledger({k: v for k, v in entry().items() if k != "kind"}), "必須欄が無い"),
            "型の違い": (ledger(entry(tests="t/a.py")), "tests が文字列の配列でない"),
            "enum 外の status": (ledger(entry(status="done")), "status が"),
            "id の形": (ledger(entry(id="R-1")), "id の形"),
            "text が空": (ledger(entry(text="  ")), "text が空"),
            "時刻の形式": (ledger(entry(added="2026-11-12 10:00:00")), "added が"),
            "時刻の末尾の改行": (ledger(entry(added=NOW + "\n")), "added が"),
            "id の末尾の改行": (ledger(entry(id="R-001\n")), "id の形"),
            "id の全角数字": (ledger(entry(id="R-００１")), "id の形"),
            "要件がオブジェクトでない": (ledger("R-001"), "オブジェクトでない"),
            "暦として正しくない時刻": (ledger(entry(updated="2026-13-45T99:99:99Z")), "updated が"),
            "空白だけの evidence の passing": (ledger(entry(status="passing", tests=["t/a.py"], evidence="  ")), "evidence が無い"),
            "空白だけの reason の withdrawn": (ledger(entry(status="withdrawn", reason=" ")), "reason が無い"),
            "空白だけの evidence の pending": (ledger(entry(evidence=" ")), "evidence がある"),
            "空白だけの evidence の withdrawn": (ledger(entry(status="withdrawn", reason="r", evidence=" ")), "evidence がある"),
            "tests の絶対パス": (ledger(entry(status="in-progress", tests=["/t/a.py"])), "相対パス"),
            "tests の親への移動": (ledger(entry(status="in-progress", tests=["../a.py"])), ".."),
            "pending の evidence": (ledger(entry(evidence="x")), "evidence がある"),
            "in-progress の reason": (ledger(entry(status="in-progress", reason="x")), "reason がある"),
            "tests の無い passing": (ledger(entry(status="passing", evidence="ok")), "tests が無い"),
            "evidence の無い passing": (ledger(entry(status="passing", tests=["t/a.py"])), "evidence が無い"),
            "reason の無い withdrawn": (ledger(entry(status="withdrawn")), "reason が無い"),
        }
        for name, (led, word) in cases.items():
            with self.subTest(name=name):
                v = rl.validate(led, always)
                self.assertEqual(len(v), 1, v)
                self.assertIn(word, v[0])

    def test_実在しない_tests_の_passing_は違反(self):
        led = ledger(entry(status="passing", tests=["t/a.py"], evidence="ok"))
        self.assertEqual(len(rl.validate(led, never)), 1)

    def test_id_の重複は違反(self):
        self.assertEqual(len(rl.validate(ledger(entry(), entry()), always)), 1)

    def test_schema_の値が違えば違反(self):
        led = {"schema": "requirements/v0", "requirements": []}
        self.assertEqual(len(rl.validate(led, always)), 1)


class ValidateAgainstOldTest(unittest.TestCase):
    def setUp(self):
        self.old = ledger(
            entry(),
            entry(id="R-002", status="passing", tests=["t/a.py"], evidence="ok"),
            entry(id="R-003", status="withdrawn", reason="不要"),
        )

    def test_同じ台帳は違反_0(self):
        self.assertEqual(rl.validate(copy.deepcopy(self.old), always, old=self.old), [])

    def test_複数ステップの変化は違反にしない(self):
        new = copy.deepcopy(self.old)
        new["requirements"][0].update(status="passing", tests=["t/b.py"], evidence="ok")
        new["requirements"][1].update(status="pending", evidence=None)
        self.assertEqual(rl.validate(new, always, old=self.old), [])

    def test_新規の追加と_priority_の変更は違反にしない(self):
        new = copy.deepcopy(self.old)
        new["requirements"][0]["priority"] = "P1"
        new["requirements"].append(entry(id="R-004", text="新しい要望"))
        self.assertEqual(rl.validate(new, always, old=self.old), [])

    def test_区切り文字の違うパスは同じ要素として扱う(self):
        new = copy.deepcopy(self.old)
        new["requirements"][1]["tests"] = ["t\\a.py"]
        self.assertEqual(rl.validate(new, always, old=self.old), [])

    def test_前の版の要件が壊れていれば違反として報告する(self):
        for name, broken in {"オブジェクトでない": "R-009",
                             "status が無い": {k: v for k, v in entry(id="R-009").items() if k != "status"},
                             "id が文字列でない": entry(id=9),
                             "status が 4 状態の外": entry(id="R-009", status="done")}.items():
            with self.subTest(name=name):
                old = copy.deepcopy(self.old)
                old["requirements"].append(broken)
                v = rl.validate(copy.deepcopy(self.old), always, old=old)
                self.assertEqual(len(v), 1, v)
                self.assertIn("前の版の要件の形が壊れている", v[0])

    def test_消したり書き換えたりすると違反(self):
        def mutate(f):
            new = copy.deepcopy(self.old)
            f(new["requirements"])
            return new
        cases = {
            "id の消失": (mutate(lambda rs: rs.pop(0)), "R-001", "消えている"),
            "text の変更": (mutate(lambda rs: rs[0].update(text="別の文")), "R-001", "原文"),
            "kind の変更": (mutate(lambda rs: rs[0].update(kind="bug")), "R-001", "kind"),
            "tests の要素の消失": (mutate(lambda rs: rs[1].update(tests=["t/b.py"])), "R-002", "tests の要素"),
            "withdrawn から出る変化": (mutate(lambda rs: rs[2].update(status="pending", reason=None)), "R-003", "到達できない"),
        }
        for name, (new, rid, word) in cases.items():
            with self.subTest(name=name):
                v = rl.validate(new, always, old=self.old)
                self.assertEqual(len(v), 1, v)
                self.assertIn(rid, v[0])
                self.assertIn(word, v[0])


# ---------------------------------------------------------------- CLI のテスト

class CliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.led = self.root / "docs" / "requirements.json"

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, *args, ledger_path=None, now=NOW):
        cmd = [sys.executable, str(SCRIPT), *args,
               "--ledger", str(ledger_path or self.led), "--root", str(self.root)]
        if now:
            cmd += ["--now", now]
        env = dict(os.environ, PYTHONIOENCODING="cp1252")  # 既定の符号化が UTF-8 でない環境を再現する
        p = subprocess.run(cmd, capture_output=True, env=env)
        err = p.stderr.decode("utf-8")
        # 終了コードの 1 は「検証の失敗」の意味。例外で落ちた exit 1 を合格と取り違えない
        self.assertNotIn("Traceback", err, f"{args}: 例外で終了した\n{err}")
        return p.returncode, p.stdout.decode("utf-8"), err

    def data(self, path=None):
        return json.loads((path or self.led).read_text(encoding="utf-8"))

    # init
    def test_init_で_docs_を作って空の台帳ができる(self):
        code, _, _ = self.run_cli("init")
        self.assertEqual(code, 0)
        self.assertEqual(self.data(), {"schema": "requirements/v1", "requirements": []})

    def test_台帳がある時の_init_は_exit_1_で内容が変わらない(self):
        self.run_cli("init")
        self.run_cli("add", "--text", "検索できる", "--kind", "feature")
        before = self.led.read_bytes()
        code, _, _ = self.run_cli("init")
        self.assertEqual(code, 1)
        self.assertEqual(self.led.read_bytes(), before)

    # add
    def test_add_で日本語の原文が往復し_added_と_updated_が_now(self):
        self.run_cli("init")
        text = "作業中に届いた要望も「忘れない」ようにする\n2 行目"
        code, _, _ = self.run_cli("add", "--text", text, "--kind", "improvement")
        self.assertEqual(code, 0)
        e = self.data()["requirements"][0]
        self.assertEqual((e["id"], e["status"], e["priority"], e["text"]), ("R-001", "pending", "P2", text))
        self.assertEqual((e["added"], e["updated"]), (NOW, NOW))

    def test_add_の_priority_と別の場所の_ledger(self):
        other = self.root / "x" / "req.json"
        self.run_cli("init", ledger_path=other)
        code, _, _ = self.run_cli("add", "--text", "a", "--kind", "bug", "--priority", "P1", ledger_path=other)
        self.assertEqual(code, 0)
        self.assertEqual(self.data(other)["requirements"][0]["priority"], "P1")
        self.assertFalse(self.led.exists())

    def test_同じ原文の_open_な要件があれば警告して_2_件になる(self):
        self.run_cli("init")
        self.run_cli("add", "--text", "検索 できる", "--kind", "feature")
        code, _, err = self.run_cli("add", "--text", "検索  できる", "--kind", "feature")
        self.assertEqual(code, 0)
        self.assertIn("R-001", err)
        self.assertEqual(len(self.data()["requirements"]), 2)

    def test_add_の異常(self):
        code, _, _ = self.run_cli("add", "--text", "a", "--kind", "feature")
        self.assertEqual(code, 1, "台帳が無い")
        self.run_cli("init")
        self.assertEqual(self.run_cli("add", "--text", "  ", "--kind", "feature")[0], 1)
        self.assertEqual(self.run_cli("add", "--text", "a", "--kind", "chore")[0], 2)
        self.assertEqual(self.run_cli("add", "--text", "a", "--kind", "bug", "--priority", "P9")[0], 2)
        self.assertEqual(self.run_cli("add", "--text", "a", "--kind", "bug", now="2026-11-12 10:00")[0], 2)
        self.assertEqual(self.run_cli("add", "--text", "a", "--kind", "bug", now="2026-13-45T99:99:99Z")[0], 2)
        self.assertEqual(self.data()["requirements"], [])

    # status
    def _prepare_test_file(self):
        (self.root / "tests").mkdir()
        (self.root / "tests" / "test_a.py").write_text("", encoding="utf-8")

    def test_pending_から_passing_まで進める(self):
        self._prepare_test_file()
        self.run_cli("init")
        self.run_cli("add", "--text", "a", "--kind", "feature")
        self.assertEqual(self.run_cli("status", "R-001", "in-progress", "--tests", "tests/test_a.py")[0], 0)
        code, _, _ = self.run_cli("status", "R-001", "passing", "--evidence", "pytest: 1 passed", now=LATER)
        self.assertEqual(code, 0)
        e = self.data()["requirements"][0]
        self.assertEqual((e["status"], e["updated"], e["tests"]), ("passing", LATER, ["tests/test_a.py"]))

    def test_pending_から_withdrawn_に_reason_を付ける(self):
        self.run_cli("init")
        self.run_cli("add", "--text", "a", "--kind", "feature")
        self.assertEqual(self.run_cli("status", "R-001", "withdrawn", "--reason", "不要")[0], 0)
        self.assertEqual(self.data()["requirements"][0]["reason"], "不要")

    def test_tests_を_2_回渡すと両方が残る(self):
        self.run_cli("init")
        self.run_cli("add", "--text", "a", "--kind", "feature")
        self.run_cli("status", "R-001", "in-progress", "--tests", "t/a.py")
        self.run_cli("status", "R-001", "in-progress", "--tests", "t/b.py")
        self.assertEqual(self.data()["requirements"][0]["tests"], ["t/a.py", "t/b.py"])

    def test_status_の異常(self):
        self.run_cli("init")
        self.run_cli("add", "--text", "a", "--kind", "feature")
        self.assertEqual(self.run_cli("status", "R-009", "in-progress")[0], 1, "存在しない id")
        self.assertEqual(self.run_cli("status", "R-001", "done")[0], 2, "enum 外")
        self.assertEqual(self.run_cli("status", "R-001", "in-progress", "--reason", "x")[0], 2)
        self.assertEqual(self.run_cli("status", "R-001", "pending", "--tests", "t/a.py")[0], 2)
        self.assertEqual(self.run_cli("status", "R-001", "pending", "--evidence", "x")[0], 2)
        self.assertEqual(self.run_cli("status", "R-001", "withdrawn", "--tests", "t/a.py", "--reason", "y")[0], 2)
        self.assertEqual(self.run_cli("status", "R-001", "withdrawn", "--evidence", "x", "--reason", "y")[0], 2)
        self.assertEqual(self.run_cli("status", "R-001", "passing", "--evidence", "x")[0], 1, "pending → passing")
        self.assertEqual(self.data()["requirements"][0]["status"], "pending")

    def test_passing_から_withdrawn_と_withdrawn_から戻すのは_exit_1(self):
        self._prepare_test_file()
        self.run_cli("init")
        self.run_cli("add", "--text", "a", "--kind", "feature")
        self.run_cli("add", "--text", "b", "--kind", "feature")
        self.run_cli("status", "R-001", "in-progress", "--tests", "tests/test_a.py")
        self.run_cli("status", "R-001", "passing", "--evidence", "ok")
        self.assertEqual(self.run_cli("status", "R-001", "withdrawn", "--reason", "x")[0], 1)
        self.run_cli("status", "R-002", "withdrawn", "--reason", "x")
        self.assertEqual(self.run_cli("status", "R-002", "in-progress")[0], 1)

    def test_tests_に不正なパスを渡すと_exit_1(self):
        self.run_cli("init")
        self.run_cli("add", "--text", "a", "--kind", "feature")
        for bad in ["../x.py", "C:/x.py", "/x.py", "."]:
            with self.subTest(bad=bad):
                self.assertEqual(self.run_cli("status", "R-001", "in-progress", "--tests", bad)[0], 1)
        self.assertEqual(self.data()["requirements"][0]["status"], "pending")

    def test_手で壊した要件があると_add_status_list_は_exit_1(self):
        cases = {
            "オブジェクトでない": ["R-001"],
            "text が null": [entry(text=None)],
            "status が無い": [{k: v for k, v in entry().items() if k != "status"}],
            "tests が文字列": [entry(status="in-progress", tests="t/a.py")],
            "tests が数の配列": [entry(status="in-progress", tests=[1])],
            "tests 欄が無い": [{k: v for k, v in entry().items() if k != "tests"}],
            "id の重複": [entry(), entry(text="別")],
        }
        for name, reqs in cases.items():
            self.led.parent.mkdir(parents=True, exist_ok=True)
            self.led.write_text(json.dumps({"schema": "requirements/v1", "requirements": reqs}), encoding="utf-8")
            before = self.led.read_bytes()
            for args in [("add", "--text", "b", "--kind", "bug"), ("status", "R-001", "in-progress", "--tests", "t/b.py"), ("list",)]:
                with self.subTest(name=name, args=args[0]):
                    self.assertEqual(self.run_cli(*args)[0], 1)
                    self.assertEqual(self.led.read_bytes(), before)
            with self.subTest(name=name, args="check"):
                code, out, _ = self.run_cli("check", now=None)
                self.assertEqual(code, 1)
                self.assertIn("(id 不明)" if name == "オブジェクトでない" else "R-001", out)

    # list
    def test_list_は全件と_open_だけを_1_行ずつ出す(self):
        self.run_cli("init")
        self.run_cli("add", "--text", "検索\nできる", "--kind", "feature")
        self.run_cli("add", "--text", "b", "--kind", "bug")
        self.run_cli("status", "R-002", "withdrawn", "--reason", "x")
        code, out, _ = self.run_cli("list", now=None)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), ["R-001\tpending\tP2\t検索 できる", "R-002\twithdrawn\tP2\tb"])
        _, out, _ = self.run_cli("list", "--open", now=None)
        self.assertEqual(out.splitlines(), ["R-001\tpending\tP2\t検索 できる"])

    # check
    def test_check_は正しい台帳で_exit_0_違反で_exit_1(self):
        self.run_cli("init")
        self.run_cli("add", "--text", "a", "--kind", "feature")
        self.assertEqual(self.run_cli("check", now=None)[0], 0)
        d = self.data()
        d["requirements"][0]["status"] = "passing"
        self.led.write_text(json.dumps(d), encoding="utf-8")
        code, out, _ = self.run_cli("check", now=None)
        self.assertEqual(code, 1)
        self.assertIn("R-001", out)

    def test_check_against_で消えた要件は_exit_1(self):
        self.run_cli("init")
        self.run_cli("add", "--text", "a", "--kind", "feature")
        old = self.root / "old.json"
        old.write_bytes(self.led.read_bytes())
        self.led.write_text(json.dumps(ledger()), encoding="utf-8")
        self.assertEqual(self.run_cli("check", "--against", str(old), now=None)[0], 1)

    def test_check_against_の_OLD_が無いか壊れていれば_exit_1(self):
        self.run_cli("init")
        self.assertEqual(self.run_cli("check", "--against", str(self.root / "none.json"), now=None)[0], 1)
        bad = self.root / "bad.json"
        bad.write_text("{", encoding="utf-8")
        self.assertEqual(self.run_cli("check", "--against", str(bad), now=None)[0], 1)

    def test_台帳が無い_壊れている_schema_が違う時は_exit_1(self):
        for args in [("status", "R-001", "in-progress"), ("list",), ("check",)]:
            with self.subTest(args=args, case="無い"):
                self.assertEqual(self.run_cli(*args, now=None)[0], 1)
        self.led.parent.mkdir(parents=True)
        for content in ["{", json.dumps({"schema": "x", "requirements": []})]:
            self.led.write_text(content, encoding="utf-8")
            for args in [("status", "R-001", "in-progress"), ("list",), ("check",)]:
                with self.subTest(args=args, content=content):
                    self.assertEqual(self.run_cli(*args, now=None)[0], 1)

    def test_check_against_は_id_がハッシュできない値でも違反を出して_exit_1(self):
        self.run_cli("init")
        self.run_cli("add", "--text", "a", "--kind", "feature")
        old = self.root / "old.json"
        old.write_bytes(self.led.read_bytes())
        d = self.data()
        d["requirements"][0]["id"] = [1]
        self.led.write_text(json.dumps(d), encoding="utf-8")
        code, out, _ = self.run_cli("check", "--against", str(old), now=None)
        self.assertEqual(code, 1)
        self.assertIn("id の形", out)

    def test_ledger_にディレクトリを渡すと_exit_1(self):
        d = self.root / "d"
        d.mkdir()
        for args in [("add", "--text", "a", "--kind", "bug"), ("status", "R-001", "in-progress"), ("list",), ("check",)]:
            with self.subTest(args=args[0]):
                self.assertEqual(self.run_cli(*args, ledger_path=d, now=None)[0], 1)
                self.assertEqual(list(d.iterdir()), [])

    def test_against_にディレクトリを渡すと_exit_1(self):
        self.run_cli("init")
        (self.root / "d").mkdir()
        self.assertEqual(self.run_cli("check", "--against", str(self.root / "d"), now=None)[0], 1)

    def test_書き込みの後に一時ファイルが残らない(self):
        self.run_cli("init")
        self.run_cli("add", "--text", "a", "--kind", "feature")
        self.assertEqual(sorted(p.name for p in self.led.parent.iterdir()), ["requirements.json"])


if __name__ == "__main__":
    unittest.main()
