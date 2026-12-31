"""audit_plan.py のテスト（監査の記録から、元の事実ごとの計画の下書きを作る）。

実行: python -m unittest discover -s .claude/skills/skills-audit/scripts/tests -p test_audit_plan.py -v

- 一時ディレクトリに移植元と対象（どちらも架空）を置き、監査の記録は、本物の harness_audit.py と audit_records.py に
  書かせる。読む側と書く側の形がずれれば落ちる。
- 仕分け役と照らし役は、起動だけを Roles に替える。モデルは呼ばない。Roles が書く stream-json の行は、
  test_harness_audit.py の Runner（実物の CLI の出力から欄を残した物）と同じ形にしている。
- 期待値は、設計の決まりから手で書いた。script の値を写していない。
- 下書きの次の文言は、読む側の目印として、ここで固定する（変える時は、試験も直す）: 見出しの「段 <数字>」「利用者の判断」
  「直さない物」、段の表の 1 列目「順位」、引く表の 1 列目「監査の項目」、残りの行の始め（「使える記録の無い行」「未実施の原則」）、
  下の PARTIAL と NOTHING。作った時刻は、秒までの UTC で、終わりは Z。想定外の例外は「想定外（<種類>）」と出す。
- 次の作り方と書き方も、ここで固定する。動きを変えずに書き方だけを直して落ちた時は、試験の方を直す:
  - 取り込み方: `from datetime import datetime` と `datetime.now(tz)`、`audit_records.status(source, target)` を module 越しに呼ぶ事、
    定数 `NEEDED`（決め方 → 欄の名前の並び）。
  - 失敗の文: 「error: 」で始まる 1 行。理由の語は試験 3・15・16・25 の表。違反の文の場所は「N 番目」（数字の後に半角の空白）。
  - 課題の節: 小見出しを中に置かない。並びは 番号・何がいけないか・根拠の場所・どうあるべきか・合格の条件・段と順位・監査の項目。
    「段と順位」の行の数字は、段・順位の順の 2 つだけ。「未実施の原則」の行の数字は、未実施・替えた件数の順の 2 つだけ。
  - 表: 区切りの行は |---| の形。段の表の列は順位・題名・項目の順。引く表は「G1（課題にする）」の形で、決め方の語は
    「課題にする」「利用者の判断」「直さない」。項目の欄は items → also の順。3 種の表と節のどれにも、要素の番号を書く（段の表は除く）。
  - 2 役に渡す JSON: check-ids.json は答えの中の要素の順。problems.json と check-ids.json は、配列の始めと終わりのかっこを別の行に置く。
"""
from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_harness_audit as H  # noqa: E402  （移植元と対象を作る道具を、同じ物で使う）

SORT = f"{H.SKILL}/references/plan-sort-prompt.md"
CHECK = f"{H.SKILL}/references/plan-check-prompt.md"
BASIS = (f"{H.SKILL}/references/criteria.md", f"{H.SKILL}/references/audit-prompt.md", ".claude/agents/readonly-reviewer.md")
REC, REQ = H.REST[0], H.INSTRUCTIONS[1]  # 推奨の原則と、必須の原則
SECRET = "答えの中の文は画面に出さない"
NO_SUGGESTION = "直す提案の記録が無い"
PARTIAL = "この計画は、監査で確かめた所だけの物"
NOTHING = "課題にする物は無い"


def M():
    """テストごとに import する（script が無い間は各テストが個別に失敗する）。"""
    if str(H.SCRIPTS) not in sys.path:
        sys.path.insert(0, str(H.SCRIPTS))
    import audit_plan  # noqa: E402
    return audit_plan


def records():
    H.M()
    import audit_records  # noqa: E402
    return audit_records


def group(number, items=(), also=(), decision="fix", **values) -> dict:
    """決め方ごとに要る欄を全部書いた要素。"""
    base = {"id": f"G{number}", "title": f"題名{number}", "fact": f"事実{number} {SECRET}", "where": [f"CLAUDE.md:{number}"],
            "items": list(items), "also": list(also), "decision": decision}
    if decision == "fix":
        base.update(should=f"直し方{number}", acceptance=[f"条件{number}"], broken=False)
    else:
        base.update(reason=f"理由{number}")
    return {**base, **values}


def groups(*items) -> dict:
    return {"groups": list(items)}


def checks(**wrong):
    """渡された要素に答える照らし役。wrong は 要素の id → 理由。"""
    return lambda ids: {"checks": [{"id": i, "result": "wrong" if i in wrong else "ok", "reason": wrong.get(i, "")}
                                   for i in ids]}


class Roles:
    """2 役の起動の代わり。答えを順に返し、渡された物を控える。答えが尽きた後は、最後の答えを使わず失敗させる。"""

    def __init__(self, *answers, during=None, noise=False, init=None, code=0):
        self.answers, self.during, self.noise = list(answers), during, noise
        self.init, self.code, self.calls = init or {}, code, []

    def __call__(self, argv, cwd, stdin_path, stdout_path) -> int:
        cwd = Path(cwd)
        view = H.tree(cwd)
        self.calls.append({"argv": list(argv), "view": view, "prompt": Path(stdin_path).read_bytes(),
                           "role": "check" if "check-ids.json" in view else "sort"})
        if self.during and len(self.calls) == 1:
            self.during()
        if self.noise:
            print("部品の注意")
        if len(self.calls) > len(self.answers):
            raise AssertionError("決めた回数より多く起動した")
        given = self.answers[len(self.calls) - 1]
        if isinstance(given, BaseException):
            raise given
        if callable(given):
            given = given(self.given("check-ids.json"))
        text = given if isinstance(given, str) else json.dumps(given, ensure_ascii=False)
        last = len(self.calls) == len(self.answers)
        lines = [{"type": "system", "subtype": "init", "cwd": str(cwd), "tools": ["Read"], "mcp_servers": [],
                  "model": H.MODEL, **(self.init if last else {})},
                 {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}},
                 {"type": "result", "subtype": "success", "is_error": False, "result": text}]
        Path(stdout_path).write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8")
        return self.code if last else 0

    def given(self, name, call=-1):
        return json.loads(self.calls[call]["view"][name].decode("utf-8"))

    def roles(self) -> list:
        return [c["role"] for c in self.calls]

    def checked(self) -> list:
        """照らし役に渡した要素の id を、起動の順に。"""
        return [self.given("check-ids.json", n) for n, c in enumerate(self.calls) if c["role"] == "check"]


class AuditPlan(unittest.TestCase):
    write_index = H.HarnessAudit.write_index

    def setUp(self):
        H.HarnessAudit.setUp(self)
        for rel in BASIS:
            H.write(self.source / rel, (H.REPO / rel).read_bytes())
        H.write(self.source / SORT, "仕分けの作り物の依頼文\n")
        H.write(self.source / CHECK, "照らしの作り物の依頼文\n")

    # ---- 監査の記録を作る道具
    def quiet(self, main, *argv, **kwargs) -> None:
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = main([str(a) for a in argv], source_root=str(self.source), **kwargs)
        self.assertEqual(code, 0, err.getvalue())

    def skill(self, *names) -> None:
        for name in names:
            H.write(self.target / f".claude/skills/{name}/SKILL.md", f"---\nname: x\ndescription: 例\n---\n{name}\n")

    def command(self, *names) -> None:
        for name in names:
            H.write(self.target / f".claude/commands/{name}.md", "例の command\n")

    def audit(self, change=None, rows=tuple(H.BY_ROW)) -> None:
        """harness の行を監査する。change は 原則の id → 答えの違う所。"""
        for row in rows:
            self.quiet(H.M().main, "run", "--target", self.target, "--row", row, runner=H.Runner(change=change))

    def save(self, name, verdict="IMPROVE", kind="SKILL.md", **values) -> Path:
        audit = records()
        row = next(r for r in audit.status(self.source, str(self.target)) if (r["name"], r["kind"]) == (name, kind))
        result = {"name": name, "format": kind, "lines": 5, "verdict": verdict, "evidence": f"根拠 {name}",
                  "suggestions": [f"提案 {name}"], "checks": {"1": "達成", "2": "達成", "3": "達成", "4": "達成"}, **values}
        path = self.tmp / "result.json"
        H.write(path, json.dumps({k: v for k, v in result.items() if v is not H.DROP}, ensure_ascii=False))
        self.quiet(audit.main, "save", "--target", self.target, "--target-sha256", row["target_sha256"],
                   "--basis-sha256", row["basis_sha256"], "--result-file", path)
        return self.source / audit.record_path(str(self.target), row)

    def improve(self, *names) -> list:
        """IMPROVE の skill を並べる。項目の id を返す。"""
        self.skill(*names)
        for name in names:
            self.save(name)
        return [f"skill:{name}" for name in names]

    # ---- 命令を動かす道具
    def call(self, runner=None, target=None, argv=None):
        before = H.tree(self.target)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = M().main(argv or ["--target", str(target or self.target)], source_root=str(self.source),
                                runner=runner)
            except SystemExit as e:
                code = e.code
        out, err = out.getvalue(), err.getvalue()
        flat = (out + err).replace("\\\\", "/").replace("\\", "/")
        for hidden in (self.tmp.as_posix(), self.tmp.resolve().as_posix(), SECRET, "根拠 ", "skill:", H.ANSWER_TEXT):
            self.assertNotIn(hidden, flat, "絶対パス・記録の文・対象の名前・答えの文を、画面に出さない")
        if not getattr(self, "target_changes", False):
            self.assertEqual(H.tree(self.target), before, "対象を変えない")
        self.assertEqual(list(self.workroot.iterdir()), [], "写しを残さない")
        return code, out, err

    def plan(self, *answers, **kwargs):
        """下書きができる時。標準出力の値を返し、runner と下書きの文を self に置く。"""
        self.runner = Roles(*answers, **kwargs)
        code, out, self.err = self.call(self.runner)
        self.assertEqual(code, 0, self.err)
        self.assertEqual(len(self.runner.calls), len(answers))
        self.assertTrue(out.strip(), "標準出力に結果の JSON が無い")
        got = json.loads(out)
        for n in range(len(answers)):  # どの役にも、どの回にも、同じ項目の全部を渡す
            given = self.runner.given("items.json", n)
            self.assertEqual((given, len(given)), (self.runner.given("items.json", 0), got["items"]))
        self.text = (self.source / got["plan"]).read_text(encoding="utf-8")
        return got

    def assert_failed(self, got, code, reason="") -> str:
        self.assertEqual(got[0], code, got[2])
        self.assertEqual(got[1], "")
        lines = [x for x in got[2].splitlines() if x.startswith("error: ")]
        self.assertEqual(len(lines), 1, got[2])
        self.assertIn(reason, lines[0])
        return lines[0]

    def draft(self) -> Path:
        return next(iter(self.source.glob(".tmp/skills-audit/*/plan-draft.md")), self.source / "none")

    def items(self) -> dict:
        """仕分け役に渡る項目（id → 項目）。"""
        runner = Roles(TimeoutError("ここで終える"))
        self.call(runner)
        self.assertEqual(len(runner.calls), 1)
        given = runner.given("items.json")
        self.assertEqual(len({i["id"] for i in given}), len(given))
        return {i["id"]: i for i in given}

    def problems(self, answer) -> list:
        """仕分けの答えの違反。次の仕分け役に渡る problems.json で見る。違反が無ければ、照らし役が起動される。"""
        runner = Roles(answer, TimeoutError("ここで終える"))
        self.call(runner)
        if runner.roles() == ["sort", "check"]:
            return []
        self.assertEqual(runner.roles(), ["sort", "sort"])
        found = runner.given("problems.json")
        self.assertTrue(found and all(isinstance(x, str) for x in found), found)
        return found

    # ---- 下書きを読む道具
    @staticmethod
    def cells(line) -> list:
        return [H.HarnessAudit.plain(c.strip()) for c in re.split(r"(?<!\\)(?:\\\\)*\|", line)[1:-1]]

    def tables(self) -> list:
        """下書きの表を全部。(その前の見出し, 見出しの行, 中の行) の並び。"""
        out, heading, now = [], "", None
        for line in self.text.split("\n"):
            if line.startswith("#"):
                heading = line.lstrip("# ")
            if not line.startswith("|"):
                now = None
            elif now is None:
                now = (heading, self.cells(line), [])
                out.append(now)
            elif not re.fullmatch(r"\|(?:-+\|)+", line):
                now[2].append(self.cells(line))
        return out

    def ranking(self) -> list:
        """段ごとの表から (段, 順位, 題名) を、書かれた順に。"""
        return [(int(re.search(r"段 (\d)", heading).group(1)), int(row[0]), row[1])
                for heading, head, rows in self.tables() if head[0] == "順位" for row in rows]

    def unseen_line(self) -> list:
        """残りの「未実施の原則」の行の数字（未実施の件数と、そのうち替えた件数）。"""
        return re.findall(r"\d+", next(x for x in self.text.split("\n") if "未実施の原則" in x))

    def by_item(self) -> dict:
        """項目から引く表（項目の id → 受け持つ要素の欄）。"""
        found = [rows for _, head, rows in self.tables() if head[0] == "監査の項目"]
        self.assertEqual(len(found), 1)
        self.assertEqual(len({r[0] for r in found[0]}), len(found[0]))
        return {r[0]: r[1] for r in found[0]}

    # 1
    def test_01_未達の原則と_GOODでない物だけが項目になる(self):
        unseen = {"1": "達成", "2": "見ていない（2-c。x.md を見れば決まる）", "3": "達成", "4": "達成"}
        self.skill("good", "migrate", "improve", "split", "good-unseen", "good-text", "good-quote", "improve-unseen",
                   "good-none", "good-lack", "good-null", "good-list")
        self.command("old", "fine", "unseen-cmd")
        gap = {"result": "gap", "location": "CLAUDE.md:2", "note": "未達の根拠", "should": "未達の直し方"}
        self.audit({REC: gap, REQ: {"result": "na", "note": "無い"}, H.ENFORCEMENT[0]: {"result": "unseen", "note": "見えない"}})
        self.save("good", "GOOD")
        self.save("migrate", "MIGRATE")
        self.save("improve", suggestions=["1 つ目の提案", "2 つ目の提案"])
        self.save("split", "SPLIT")
        self.save("good-unseen", "GOOD", checks=unseen)
        self.save("good-text", "GOOD", checks="達成")
        self.save("good-quote", "GOOD", checks={**unseen, "2": "達成", "3": "達成（引用「見ていない」）"})
        self.save("improve-unseen", checks=unseen)
        self.save("good-none", "GOOD", checks=H.DROP)
        self.save("good-lack", "GOOD", checks={"1": "達成", "3": "達成", "4": "達成"})
        self.save("good-null", "GOOD", checks={**unseen, "2": None})
        self.save("good-list", "GOOD", checks={**unseen, "2": ["達成"]})
        self.save("old", kind="command")
        self.save("fine", "GOOD", kind="command")
        self.save("unseen-cmd", "GOOD", kind="command", checks=unseen)
        found = self.items()
        improved = ["skill:migrate", "skill:improve", "skill:split", "skill:improve-unseen", "command:old"]
        self.assertEqual(sorted(found), sorted([REC, *improved]))
        principle = json.loads((H.REPO / H.PRINCIPLES / f"{REC}.json").read_text(encoding="utf-8"))
        self.assertEqual(found[REC], {
            "id": REC, "normativity": "recommendation", "location": "CLAUDE.md:2", "note": "未達の根拠",
            "should": "未達の直し方", "check": principle["check"],
            "quote": principle["evidence"][0]["quote"], "section_url": principle["evidence"][0]["locator"]})
        self.assertEqual(found["skill:split"], {
            "id": "skill:split", "verdict": "SPLIT", "location": ".claude/skills/split", "note": "根拠 split",
            "should": "提案 split"})
        self.assertEqual(found["command:old"], {
            "id": "command:old", "verdict": "IMPROVE", "location": ".claude/commands/old.md", "note": "根拠 old",
            "should": "提案 old"})
        for text in ("1 つ目の提案", "2 つ目の提案"):
            self.assertIn(text, found["skill:improve"]["should"])

        got = self.plan(groups(group(1, sorted(found))), checks())
        self.assertEqual(got["remaining"], {"rows": [], "unseen": 1, "skills": 8, "replaced": 0})
        plain = H.HarnessAudit.plain(self.text)
        for name in ("good-unseen", "good-text", "improve-unseen", "good-none", "good-lack", "good-null", "good-list"):
            self.assertIn(f"skill:{name}", plain)
        self.assertIn("command:unseen-cmd", plain)
        for name in ("good-quote", "skill:good、", "command:fine", REQ, H.ENFORCEMENT[0], H.REST[1]):
            self.assertNotIn(name, plain)
        self.assertNotRegex(plain, r"skill:good(?!-)")

    # 2
    def test_02_見ていない物が残りに出る(self):
        self.skill("alpha", "stale", "fresh", "_x", ".x")
        self.command("todo", "_y", ".y")
        H.write(self.target / ".claude/commands/notes.txt", "command でない\n")
        H.write(self.target / ".claude/skills/empty/notes.md", "SKILL.md が無い\n")
        self.audit({REQ: {"result": "unseen", "note": "見えない"}}, rows=("instructions", "enforcement"))
        for path in (next(self.source.glob(".tmp/skills-audit/*/harness-enforcement.json")), self.save("stale")):
            old = json.loads(path.read_text(encoding="utf-8"))
            H.write(path, json.dumps({**old, "basis_sha256": "0" * 64}, ensure_ascii=False))
        self.save("alpha", "GOOD")
        got = self.plan()
        self.assertEqual(got["remaining"], {"rows": ["enforcement", "rest"], "unseen": 1 + 2 + 2, "skills": 3, "replaced": 0})
        self.assertEqual((got["items"], got["launches"]), (0, 0))
        plain = H.HarnessAudit.plain(self.text)
        for name in ("enforcement", "rest", "skill:stale", "skill:fresh", "command:todo"):
            self.assertIn(name, plain)
        for name in ("_x", ".x", "_y", ".y", "notes", "empty", "alpha"):
            self.assertNotIn(f":{name}", plain)

    # 3
    def test_03_使える記録が無ければ作らず_一部なら作る(self):
        nothing = "監査の記録が無い"
        never = Roles()
        with self.subTest("a 記録なし"):
            self.assert_failed(self.call(never), 1, nothing)
        for label, wrong in {"無い対象": self.tmp / "none", "file を指す対象": self.target / "CLAUDE.md"}.items():
            with self.subTest(label):
                self.assert_failed(self.call(never, target=wrong), 1, "対象を読めない")
        self.improve("alpha")
        with self.subTest("c skill の記録 1 件だけ"):
            got = self.plan(groups(group(1, ["skill:alpha"])), checks())
            self.assertEqual((got["items"], got["remaining"]["rows"]), (1, ["instructions", "enforcement", "rest"]))
            self.draft().unlink()
        self.audit({REC: {"location": ""}})
        with self.subTest("d 使えず替えた答え"):
            got = self.plan(groups(group(1, ["skill:alpha"])), checks())
            self.assertEqual(got["remaining"], {"rows": [], "unseen": 1, "skills": 0, "replaced": 1})
            self.draft().unlink()
        with self.subTest("e 読めない SKILL.md"), H.failing_open(lambda p, _: p.endswith("alpha/SKILL.md")):
            self.assert_failed(self.call(never), 1, "対象を読めない")
        with self.subTest("g 一覧から落ちた物"):
            self.command("old")
            self.audit()

            def fake(source, target):
                print(f"warning: 読めない: {self.tmp.as_posix()}/secret", file=sys.stderr)
                return []
            with mock.patch.object(records(), "status", fake):
                got = self.plan()
            self.assertEqual(got["remaining"]["skills"], 2)
            for name in ("skill:alpha", "command:old"):
                self.assertIn(name, H.HarnessAudit.plain(self.text))
            self.draft().unlink()
        with self.subTest("f status が例外で終わる"):
            path = self.source / BASIS[2]
            body = path.read_bytes()
            path.unlink()
            self.assert_failed(self.call(never), 1, "skill の記録を確かめられない")
            H.write(path, body)
        with self.subTest("b 監査の後に対象が変わった"):
            for rel in ("CLAUDE.md", ".claude/skills/alpha/SKILL.md"):
                H.write(self.target / rel, "変えた\n")
            self.assert_failed(self.call(never), 1, nothing)
        self.assertFalse(self.draft().exists())
        self.assertEqual(never.calls, [])

    # 4
    def test_04_未達0件では_起動しない(self):
        self.audit()
        (self.source / H.PARTS).unlink()
        got = self.plan()
        self.assertEqual((got["items"], got["launches"], got["counts"]), (0, 0, {"fix": 0, "ask": 0, "drop": 0}))
        self.assertIn(NOTHING, self.text)

    # 5a
    def test_05a_抜けだけ_重なりだけでも違反になる(self):
        a, b, c = self.improve("a", "b", "c")
        self.assertEqual(self.problems(groups(group(1, [a, b]), group(2, [c], also=[a]))), [])
        for label, answer, wrong in (
                ("抜け", groups(group(1, [a]), group(2, [c])), b),
                ("2 つの要素の items", groups(group(1, [a, b]), group(2, [c, a])), a),
                ("also だけ", groups(group(1, [a]), group(2, [c], also=[b])), b),
                ("also の中の重なり", groups(group(1, [a, b]), group(2, [c], also=[a, a])), a)):
            with self.subTest(label):
                found = self.problems(answer)
                self.assertEqual(len(found), 1, found)
                self.assertIn(wrong, found[0])

    # 5
    def test_05_違反を全部挙げる(self):
        a, b, c, d, e = self.improve("a", "b", "c", "d", "e")
        found = self.problems(groups(group(1, [a, b]), group(2, [a, c, c]), group(3, ["skill:nowhere"])))
        for item in (a, c, d, e):
            self.assertEqual(sum(item in x for x in found), 1, (item, found))
        self.assertEqual(len(found), 5, found)
        self.assertNotIn("nowhere", "".join(found))
        self.assertTrue(any("3 番目" in x and "items" in x for x in found), found)

        found = self.problems(groups(group(1, [a, b, c], also=["skill:nowhere"]), group(2, [d, e], also=[d])))
        self.assertEqual(len(found), 2, found)
        self.assertNotIn("nowhere", "".join(found))
        for number in (1, 2):
            self.assertTrue(any(f"{number} 番目" in x and "also" in x for x in found), found)

    # 5b
    def test_05b_1つの項目の_別々の事実を分けられる(self):
        (a,) = self.improve("a")
        self.plan(groups(group(1, [a]), group(2, also=[a]), group(3, also=[a], decision="ask")), checks())
        self.assertEqual(list(self.by_item()), [a])
        for number in (1, 2, 3):
            self.assertIn(f"G{number}", self.by_item()[a])

    # 6
    def test_06_番号の形と重なり(self):
        items = self.improve("a", "b", "c", "d", "e", "f")
        ids = ("G1", "G999", "G", "G1000", "g1", "G1")
        found = self.problems(groups(*(group(1, [item], id=i) for item, i in zip(items, ids))))
        self.assertEqual(len(found), 4, found)
        for number in (3, 4, 5, 6):
            self.assertEqual(sum(f"{number} 番目" in x for x in found), 1, found)
        self.assertNotRegex("".join(found), r"[Gg]\d|1000|999")

    # 7
    def test_07_決め方ごとに_要る欄が決まる(self):
        (a,) = self.improve("a")
        common = ("id", "title", "fact", "where", "items", "also", "decision")
        needed = {"fix": (*common, "should", "acceptance", "broken"), "ask": (*common, "reason"), "drop": (*common, "reason")}
        cases = {}
        for decision, names in needed.items():
            whole = group(1, [a], decision=decision)
            self.assertEqual(self.problems(groups(whole)), [])
            for name in names:
                cases[f"{decision} に {name} が無い"] = ({k: v for k, v in whole.items() if k != name}, name)
        for name, value in (("title", 5), ("title", "  "), ("fact", ""), ("fact", ["x"]), ("where", "x"), ("where", []),
                            ("where", [""]), ("where", [5]), ("acceptance", "x"), ("acceptance", [1]), ("acceptance", []),
                            ("acceptance", [""]), ("broken", "true"), ("broken", 1), ("should", ""), ("should", {"a": "x"}),
                            ("decision", "existing"), ("decision", []), ("items", a), ("items", [[a]]), ("also", None), ("also", a),
                            ("also", [[a]]), ("also", [5]),
                            ("id", 1)):
            cases[f"{name} が {value!r}"] = ({**group(1, [a]), name: value}, name)
        for decision in ("ask", "drop"):
            for value in ("", " ", 5, ["x"]):
                cases[f"{decision} の reason が {value!r}"] = (group(1, [a], decision=decision, reason=value), "reason")
        cases["要素が object でない"] = ("x", "")
        for label, (item, name) in cases.items():
            with self.subTest(label):
                found = self.problems(groups(item))
                self.assertTrue(any("1 番目" in x and name in x for x in found), found)
        with self.subTest("items と also が両方とも空"):
            found = self.problems(groups(group(1, [a]), group(2)))
            self.assertEqual(len(found), 1, found)
            self.assertIn("2 番目", found[0])
        for label, answer in {"groups が無い": {}, "groups が配列でない": {"groups": {"id": "G1"}}}.items():
            with self.subTest(label):
                self.assertTrue(any("groups" in x for x in self.problems(answer)))
        with self.subTest("表に無い欄は捨てる"):
            self.plan(groups(group(1, [a], extra="足した欄の文", reason="fix には要らない文")), checks())
            for text in ("足した欄の文", "fix には要らない文"):
                self.assertNotIn(text, self.text)

    # 9
    def test_09_段は上から当て_その要素だけで決まる(self):
        self.skill("a")
        gap = {"result": "gap", "location": "CLAUDE.md:2", "note": "x", "should": "y"}
        self.audit({i: gap for i in H.IDS})
        self.save("a")
        strict = H.ENFORCEMENT[1]  # もう 1 つの必須
        given = [group(1, [REC], broken=True), group(2, [REQ, H.REST[1]]), group(3, [H.INSTRUCTIONS[0]]),
                 group(4, ["skill:a"]), group(5, [H.ENFORCEMENT[0]], also=[REQ]), group(6, [strict], broken=True)]
        self.plan(groups(*given), checks())
        self.assertEqual({title: stage for stage, _, title in self.ranking()},
                         {"題名1": 1, "題名2": 2, "題名3": 3, "題名4": 3, "題名5": 2, "題名6": 1})
        rest = group(7, [REC, H.INSTRUCTIONS[0], H.ENFORCEMENT[0], strict], decision="drop")
        self.plan(groups(given[1], given[3], rest), checks())
        self.assertEqual({title: stage for stage, _, title in self.ranking()}, {"題名2": 2, "題名4": 3})

    # 10
    def test_10_段の中は項目の多い順で_順位は通し番号(self):
        a, b, c, d, e, f = self.improve("a", "b", "c", "d", "e", "f")
        self.plan(groups(group(1, [a], id="G9"), group(2, [b], also=[a, c]), group(3, [c, d]), group(4, [e]),
                         group(5, [f], broken=True)), checks())
        self.assertEqual(self.ranking(), [(1, 1, "題名5"), (3, 2, "題名2"), (3, 3, "題名3"), (3, 4, "題名1"), (3, 5, "題名4")])

    # 12
    def test_12_下書きの中身(self):
        self.skill("a", "b", "c", "d", "e")
        self.audit({REC: {"result": "gap", "location": "CLAUDE.md:2", "note": "未達の根拠", "should": "未達の直し方"}})
        a, b, c, d, e = self.improve("a", "b", "c", "d", "e")
        names = [REC, a, b, c, d, e]
        given = [group(1, [a], also=[c], where=["CLAUDE.md:1", "別の場所:9"], acceptance=["条件1", "二つ目の条件"]),
                 group(2, [b], broken=True), group(3, [c], decision="ask"),
                 *(group(n, [i], decision="drop") for n, i in ((4, d), (5, e), (6, REC)))]

        class Clock(datetime):  # 端末の時刻が UTC でない環境
            @classmethod
            def now(cls, tz=None):
                fixed = datetime(2020, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
                return fixed.astimezone(tz) if tz else (fixed + timedelta(hours=9)).replace(tzinfo=None)
        with mock.patch.object(M(), "datetime", Clock):
            got = self.plan(groups(*given), checks())
        self.assertEqual({k: got[k] for k in ("items", "counts", "launches")},
                         {"items": 6, "counts": {"fix": 2, "ask": 1, "drop": 3}, "launches": 2})
        self.assertEqual(set(got), {"plan", "items", "counts", "launches", "remaining"})
        self.assertEqual(re.findall(r"\d{4}-\d\d-\d\dT[\d:]+\S*", self.text), ["2020-01-02T03:04:05Z"])

        plain = H.HarnessAudit.plain(self.text)
        order = [plain.index(x) for x in ("作った時刻", "対象には何も書いていない", "重なりは確かめていない", "使える記録の無い行",
                                          "段 1", "段 3", "何がいけないか", "利用者の判断", "直さない物", "監査の項目 |")]
        self.assertEqual(order, sorted(order))
        tops = {row[1]: row[2] for _, head, rows in self.tables() if head[0] == "順位" for row in rows}
        self.assertEqual({k: re.findall(r"skill:\w", v) for k, v in tops.items()}, {"題名1": [a, c], "題名2": [b]})
        sections = {n: next(x for x in re.split(r"\n(?=#+ )", plain) if f"事実{n}" in x and "合格の条件" in x) for n in (1, 2)}
        for n, stage, place, items, more in ((1, 3, 2, (a, c), ("別の場所:9", "二つ目の条件")), (2, 1, 1, (b,), ())):
            for text in ("何がいけないか", "根拠の場所", "どうあるべきか", "合格の条件", "監査の項目", f"G{n}", f"題名{n}", f"CLAUDE.md:{n}",
                         f"直し方{n}", f"条件{n}", *items, *more):
                self.assertIn(text, sections[n])
            order = [sections[n].index(x) for x in (  # 項目名の次に、その値
                "何がいけないか", f"事実{n}", "根拠の場所", f"CLAUDE.md:{n}", "どうあるべきか", f"直し方{n}", "合格の条件", f"条件{n}",
                "段と順位", "監査の項目")]
            self.assertEqual(order, sorted(order))
            line = next(x for x in sections[n].split("\n") if "段と順位" in x)
            self.assertEqual(re.findall(r"\d+", line), [str(stage), str(place)])
        for title, numbers in (("利用者の判断", (3,)), ("直さない物", (4, 5, 6))):
            rows = next(rows for heading, _, rows in self.tables() if title in heading)
            self.assertEqual(len(rows), len(numbers))
            for n, row in zip(numbers, rows):
                self.assertLessEqual({f"G{n}", f"題名{n}", f"理由{n}"}, set(row))
        self.assertNotIn(NOTHING, self.text)
        found = self.by_item()
        self.assertEqual(set(found), set(names))
        for item, owners in ((a, {"G1": "課題にする"}), (b, {"G2": "課題にする"}), (c, {"G3": "利用者の判断", "G1": "課題にする"}),
                             (d, {"G4": "直さない"}), (e, {"G5": "直さない"}), (REC, {"G6": "直さない"})):
            self.assertEqual(dict(re.findall(r"(G\d)（([^、）]+)", found[item])), owners)
        quote = json.loads((H.REPO / H.PRINCIPLES / f"{REC}.json").read_text(encoding="utf-8"))["evidence"][0]["quote"]
        for text in ("根拠 ", "提案 ", "未達の根拠", "未達の直し方", quote, "点数"):
            self.assertNotIn(text, plain)

        with self.subTest("課題が 0 件"):
            self.plan(groups(group(1, names[:3], decision="drop"), group(2, names[3:], decision="ask")), checks())
            self.assertIn(NOTHING, self.text)
            self.assertEqual(self.ranking(), [])

    # 13
    def test_13_残りがあれば断りを出す(self):
        self.audit()
        self.plan()
        self.assertNotIn(PARTIAL, self.text)
        self.audit({REC: {"result": "unseen", "note": "見えない"}})
        got = self.plan()
        self.assertEqual((got["remaining"]["rows"], got["remaining"]["unseen"]), ([], 1))
        self.assertIn(PARTIAL, self.text)
        self.assertEqual(self.unseen_line(), ["1", "0"])
        self.audit({i: {"location": ""} for i in (REC, REQ)})  # 答えを使えず、未実施に替わる
        self.plan()
        self.assertEqual(self.unseen_line(), ["2", "2"])
        self.skill("a")
        self.audit()
        got = self.plan()
        self.assertEqual(got["remaining"], {"rows": [], "unseen": 0, "skills": 1, "replaced": 0})
        self.assertIn(PARTIAL, self.text)
        self.assertIn("skill:a", self.text)
        next(self.source.glob(".tmp/skills-audit/*/harness-rest.json")).unlink()
        self.save("a", "GOOD")
        got = self.plan()
        self.assertEqual((got["remaining"]["rows"], got["remaining"]["skills"]), (["rest"], 0))
        self.assertIn(PARTIAL, self.text)

    # 14
    def test_14_記号が_表と見出しを崩さない(self):
        nasty = "縦棒 | 改行\n# 見出し\r\n| a | b |\n![画像](http://example.invalid/x.png) <img src=x> `code` \\"

        def shape():
            lines = self.text.split("\n")
            return len(lines), [n for n, x in enumerate(lines) if x.startswith("#")], [n for n, x in enumerate(lines) if x.startswith("|")]

        def answer(ids, text):
            values = {"title": text, "fact": text, "where": [text]}
            return groups(group(1, ids[:1], also=ids[1:2], should=text, acceptance=[text], **values),
                          group(2, ids[1:2], decision="ask", reason=text, **values),
                          group(3, ids[2:], decision="drop", reason=text, **values))
        ids = self.improve(*(f"{n}![x](y)_z&#" for n in "abc"))
        self.skill("d![x](y)_z&#")
        self.plan(answer(ids, "ふつうの文"), checks())
        clean = shape()
        self.plan(answer(ids, nasty), checks())
        self.assertEqual(shape(), clean)
        for _, head, rows in self.tables():
            for row in rows:
                self.assertEqual(len(row), len(head))
        self.assertNotRegex(self.text, r"(?<!\\)(?:\\\\)*!\\?\[")
        self.assertNotRegex(self.text, r"(?<!\\)(?:\\\\)*<")
        self.assertIn(ids[2], self.by_item())

    # 15
    def test_15_できない時は1で_起動をやり直さない(self):
        (a,) = self.improve("a")
        good = groups(group(1, [a]))
        self.plan(good, checks())
        before = self.draft().read_bytes()
        leak = f"{SECRET} {self.tmp.as_posix()}/out"

        @contextlib.contextmanager
        def gone(rel):
            path = self.source / rel
            body = path.read_bytes()
            path.unlink()
            try:
                yield
            finally:
                H.write(path, body)
        nothing = contextlib.nullcontext
        big = lambda: mock.patch.object(H.M(), "MAX_BYTES", 1)  # noqa: E731
        cases = {
            "部品が無い": (Roles(good), 0, "起動の部品が無い", gone(H.PARTS)),
            "仕分けの依頼文が無い": (Roles(good), 0, "依頼文を読めない", gone(SORT)),
            "照らしの依頼文が無い": (Roles(good), 0, "依頼文を読めない", gone(CHECK)),
            "基準を読めない": (Roles(good), 0, "基準を読めない", gone(H.PROMPT)),
            "対象が大きすぎる": (Roles(good), 0, "大きすぎる", big()),
            "claude が無い": (None, 0, "起動できない", H.without("claude")),
            **{f"{role}・{label}": (Roles(*first, *answer, **options), len(first) + 1, reason, nothing())
               for role, first in (("仕分け", ()), ("照らし", (good,)))
               for label, answer, options, reason in (
                   ("時間切れ", (TimeoutError(leak),), {}, "時間切れ"),
                   ("0 以外の終わり", (good,), {"code": 1}, "起動できない"),
                   ("道具が多い", (good,), {"init": {"tools": ["Read", "Bash"]}}, "制限が効いていない"),
                   ("答えが object でない", ("[]",), {}, "答えの形が違う"),
                   ("答えが JSON でない", (SECRET,), {}, "答えの形が違う"),
                   ("想定外の例外", (KeyError(leak),), {}, "想定外（KeyError）"))},
            "照らしに checks が無い": (Roles(good, {"answer": []}), 2, "答えの形が違う", nothing()),
            "照らしの checks が配列でない": (Roles(good, {"checks": {}}), 2, "答えの形が違う", nothing()),
        }
        for label, (runner, launched, reason, condition) in cases.items():
            with self.subTest(label), condition:
                self.assert_failed(self.call(runner), 1, reason)
                self.assertEqual(len(runner.calls) if runner else 0, launched)
                self.assertEqual(self.draft().read_bytes(), before)
        with self.subTest("引数の誤り"):
            code, out, _ = self.call(Roles(), argv=["--row", "x"])
            self.assertEqual((code, out), (2, ""))

    # 16
    def test_16_書けない時は_前の下書きが残り_やり直せる(self):
        (a,) = self.improve("a")
        self.plan(groups(group(1, [a])), checks())
        before = H.tree(self.source)
        with mock.patch("os.replace", side_effect=PermissionError(13, "x")):
            self.assert_failed(self.call(Roles(groups(group(2, [a])), checks())), 1, "書けない")
        self.assertEqual(H.tree(self.source), before)
        self.plan(groups(group(2, [a])), checks())
        self.assertIn("題名2", self.text)
        self.assertNotIn("題名1", self.text)

    # 17
    def test_17_増えるのは下書きだけ(self):
        (a,) = self.improve("a")
        source, target = H.tree(self.source), H.tree(self.target)
        got = self.plan(groups(group(1, [a])), checks())
        after = H.tree(self.source)
        self.assertRegex(got["plan"], r"^\.tmp/skills-audit/[0-9a-f]{12}/plan-draft\.md$")
        self.assertEqual(set(after) - set(source), {got["plan"]})
        self.assertEqual({k: after[k] for k in source}, source)
        self.assertEqual(H.tree(self.target), target)

    # 18
    def test_18_命令として動き_対象の名前を画面に出さない(self):
        self.source = self.source.rename(self.tmp / "移植 元")
        self.target = self.target.rename(self.tmp / "対象 の木")
        self.skill("secret-name")
        self.audit()
        skip = shutil.ignore_patterns("tests", "__pycache__")
        shutil.copytree(H.SCRIPTS, self.source / H.SKILL / "scripts", ignore=skip)
        shared = ".claude/skills/_shared/scripts"
        shutil.copytree(H.REPO / shared, self.source / shared, ignore=skip)
        got = subprocess.run([sys.executable, "-S", str(self.source / H.SKILL / "scripts/audit_plan.py"), "--target",
                              str(self.target)], capture_output=True, timeout=600)
        err = got.stderr.decode("utf-8", "replace")
        self.assertEqual(got.returncode, 0, err)
        self.assertTrue(got.stdout.strip(), "標準出力に結果の JSON が無い")
        out = json.loads(got.stdout.decode("utf-8"))
        self.assertEqual(out["remaining"]["skills"], 1)
        self.assertNotIn("secret-name", got.stdout.decode("utf-8") + err)
        self.assertRegex(out["plan"], r"^\.tmp/skills-audit/")
        body = (self.source / out["plan"]).read_bytes()
        self.assertIn(b"secret-name", body)
        self.assertNotIn(b"\r", body)

    # 19
    def test_19_依頼文の表が_定数と同じ(self):
        text = (H.REPO / SORT).read_text(encoding="utf-8")
        rows = [self.cells(x) for x in text.split("\n") if re.match(r"\| `", x)]
        decisions = re.findall(r"`(\w+)`", next(r[2] for r in rows if r[0] == "`decision`"))
        needed = {d: {r[0].strip("`") for r in rows if r[1] == "全部" or f"`{d}`" in r[1]} for d in decisions}
        self.assertEqual(needed, {k: set(v) for k, v in M().NEEDED.items()})

    # 20
    def test_20_直す提案の形が違う記録(self):
        cases = {"none": (H.DROP, NO_SUGGESTION), "text": ("文字列", NO_SUGGESTION), "empty": ([], NO_SUGGESTION),
                 "numbers": ([1, None], NO_SUGGESTION)}
        self.skill(*cases, "mixed")
        for name, (value, _) in cases.items():
            self.save(name, suggestions=value)
        self.save("mixed", suggestions=["残る提案", 70707])
        self.command("lack")
        self.save("lack", kind="command", suggestions=H.DROP)
        found = self.items()
        for name, (_, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(found[f"skill:{name}"]["should"], expected)
        self.assertEqual(found["skill:mixed"]["should"], "残る提案")
        self.assertEqual(found["command:lack"]["should"], NO_SUGGESTION)

    # 21
    def test_21_2役は_決めた引数で_写しだけの場所で起動される(self):
        secrets = {".env": "s-env", ".claude/settings.local.json": "s-local", "issue/x.md": "s-issue"}
        for rel, value in secrets.items():
            H.write(self.target / rel, value)
        H.write(self.target / ".claude/settings.json", '{"env": {"A": "s-value"}}\n')
        (a,) = self.improve("a")
        self.target_changes = True
        self.plan(groups(group(1, [a])), checks(),
                  during=lambda: H.write(self.target / "CLAUDE.md", "起動の間に変えた\n"))
        sort, check = self.runner.calls
        shared = ["files.json", "groups.json", "items.json"]
        for call, prompt, own in ((sort, SORT, "problems.json"), (check, CHECK, "check-ids.json")):
            self.assertEqual(call["argv"], H.ARGV)
            self.assertEqual(call["prompt"], (self.source / prompt).read_bytes())
            self.assertEqual(sorted(k for k in call["view"] if not k.startswith("target/")), sorted([*shared, own]))
            whole = b"\n".join(call["view"].values()).decode("utf-8")
            for value in (*secrets.values(), "s-value"):
                self.assertNotIn(value, whole)
            for name in ("items.json", "groups.json"):
                for line in call["view"][name].decode("utf-8").split("\n"):
                    self.assertLessEqual(len(re.findall(r'"\w+": ', line)), 1, line)
        copies = [{k: v for k, v in c["view"].items() if k.startswith("target/")} for c in (sort, check)]
        self.assertEqual(copies[0], copies[1])
        self.assertEqual(copies[0]["target/CLAUDE.md"], "一行目\n二行目\n".encode("utf-8"))
        self.assertEqual((self.runner.given("groups.json", 0), self.runner.given("problems.json", 0)), ([], []))
        self.assertEqual([g["id"] for g in self.runner.given("groups.json", 1)], ["G1"])

    # 22
    def test_22_違反は_照らしに進まず仕分けへ返す(self):
        a, b = self.improve("a", "b")
        bad = groups(group(1, [a]))
        self.plan(bad, groups(group(1, [a, b])), checks(), noise=True)
        self.assertEqual(self.runner.roles(), ["sort", "sort", "check"])
        self.assertIn(b, self.runner.given("problems.json", 1)[0])
        self.assertEqual(self.runner.given("groups.json", 1), bad["groups"])
        self.assertIn("部品の注意", self.err)
        broken = groups({**group(1, [a]), "fact": 5, "should": ""}, "object でない")
        self.plan({"groups": "x"}, broken, groups(group(1, [a, b])), checks())
        self.assertEqual(self.runner.given("groups.json", 1), [])
        self.assertEqual(self.runner.given("groups.json", 2), broken["groups"], "形の違う所も、答えのまま返す")
        found = self.runner.given("problems.json", 2)
        for words in (("1 番目", "fact"), ("1 番目", "should"), ("2 番目",), (b,)):
            self.assertTrue(any(all(w in x for w in words) for x in found), (words, found))

    # 23
    def test_23_照らす要素の決まり(self):
        a, b, c, d = self.improve("a", "b", "c", "d")
        g1, g2, g3, g4 = first = [group(1, [a]), group(2, [b], also=[a]), group(3, [c]), group(4, [d])]
        moved = [g1, group(3, [c, b]), g4]
        dropped = [g1, group(2, [b]), g3, g4]
        cases = {
            "a 変えない": ([groups(*first)], ["G2"]),
            "b also を外す": ([groups(*dropped)], ["G1", "G2"]),
            "c 別の要素も変える": ([groups(g1, g2, {**g3, "fact": "別の文"}, g4)], ["G2", "G3"]),
            "d 消して移す": ([groups(*moved)], ["G1", "G3"]),
            "e 間に違反を挟む": ([groups(g1, g3, g4), groups(*moved)], ["G1", "G3"]),
            "f 分ける": ([groups(g1, {**g2, "fact": "半分の文"}, g3, g4, group(5, also=[b]))], ["G1", "G2", "G5"]),
        }
        for label, (answers, expected) in cases.items():
            with self.subTest(label):
                self.plan(groups(*first), checks(G2="直す所"), *answers, checks())
                self.assertEqual(self.runner.checked(), [["G1", "G2", "G3", "G4"], expected])
                for n, role in enumerate(self.runner.roles()):
                    if role == "check":
                        self.assertEqual(self.runner.given("groups.json", n), self.runner.answers[n - 1]["groups"])
        with self.subTest("g 前に ok だった要素が wrong になる"):
            self.plan(groups(*first), checks(G2="直す所"), groups(*dropped), checks(G1="後から"), groups(*dropped), checks())
            self.assertEqual(self.runner.checked(), [["G1", "G2", "G3", "G4"], ["G1", "G2"], ["G1"]])
            found = self.runner.given("problems.json", 4)
            self.assertEqual(len(found), 1, found)
            self.assertIn("G1", found[0])
            self.assertIn("後から", found[0])
        with self.subTest("h 今の also と、受ける側の also"):
            now = [g1, g2, g3, {**g4, "also": [c]}]
            self.plan(groups(*first), checks(G2="直す所"), groups(*now), checks(G2="直す所"),
                      groups(g1, g2, {**g3, "broken": True}, now[3]), checks())
            self.assertEqual(self.runner.checked(), [["G1", "G2", "G3", "G4"], ["G2", "G3", "G4"], ["G2", "G3", "G4"]])

    # 24
    def test_24_照らしの答えの欠けは_wrongになる(self):
        lost, blank = "照らしの答えが無い", "理由が書かれていない"
        replies = [  # 要素ごとの答えと、次の仕分け役に渡る理由（None は、渡らない）
            ([], lost), ([{"result": "ok", "reason": ""}] * 2, lost), ([{"result": "たぶん", "reason": "x"}], lost),
            ([{"reason": "x"}], lost), ([{"result": None, "reason": "x"}], lost), ([{"result": True, "reason": "x"}], lost),
            ([{"result": ["ok"], "reason": "x"}], lost), ([{"result": "wrong", "reason": " "}], blank),
            ([{"result": "wrong"}], blank), ([{"result": "wrong", "reason": 70707}], blank),
            ([{"result": "wrong", "reason": ["x"]}], blank), ([{"result": "ok"}], None)]
        items = self.improve(*"abcdefghijkl")
        given = groups(*(group(n, [i]) for n, i in enumerate(items, 1)))
        reply = [{"id": f"G{n}", **x} for n, (answers, _) in enumerate(replies, 1) for x in answers]
        self.plan(given, {"checks": [*reply, {"id": "G77", "result": "wrong", "reason": "知らない"}, "object でない",
                                      {"result": "ok", "reason": ""}, {"id": ["G1"], "result": "ok", "reason": ""}]},
                  given, checks())
        found = self.runner.given("problems.json", 2)
        wrong = {f"G{n}": reason for n, (_, reason) in enumerate(replies, 1) if reason}
        self.assertEqual(len(found), len(wrong), found)
        for number, reason in wrong.items():
            self.assertEqual(sum(bool(re.search(rf"{number}(?!\d)", x)) and reason in x for x in found), 1, (number, found))
        self.assertNotIn("70707", "".join(found))
        self.assertEqual(self.runner.given("groups.json", 2), given["groups"])
        self.assertEqual(self.runner.checked()[1], list(wrong))
        for call, name, size in ((2, "problems.json", len(wrong)), (3, "check-ids.json", len(wrong))):
            lines = self.runner.calls[call]["view"][name].decode("utf-8").strip().split("\n")
            self.assertEqual(len(lines), size + 2, "1 行に 1 要素（長い 1 行は Read が切る）")

    # 25
    def test_25_起動は合わせて8回まで(self):
        a, b = self.improve("a", "b")
        good, bad = groups(group(1, [a]), group(2, [b])), groups(group(1, [a]))
        wrong, half = checks(G1=f"{SECRET} 直す所", G2="直す所"), checks(G1=f"{SECRET} 直す所")
        self.assertEqual(self.plan(*[good, wrong] * 3, good, checks())["launches"], 8)
        before = self.draft().read_bytes()
        for label, answers, reason in (
                ("b wrong が残る", [good, half] * 4, r"ok.*1 件"),
                ("c 違反が続く", [bad] * 7, r"形の誤り 1 件"),
                ("d 違反の後に 3 往復", [bad, *[good, wrong] * 3], r"ok.*2 件"),
                ("e 往復の後に違反", [*[good, wrong] * 3, bad], r"形の誤り 1 件")):
            with self.subTest(label):
                runner = Roles(*answers)
                self.assertRegex(self.assert_failed(self.call(runner), 3, "起動の上限（8 回）"), reason)
                self.assertEqual(len(runner.calls), len(answers))
                self.assertEqual(self.draft().read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
