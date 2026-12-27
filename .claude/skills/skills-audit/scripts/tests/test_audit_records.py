"""audit_records.py のテスト（一括監査の記録と再開）。

実行: python -m unittest discover -s .claude/skills/skills-audit/scripts/tests -p test_audit_records.py -v

- 一時ディレクトリに、移植元（本物の基準と script の写し。原則は 3 件）と、対象（架空の skill alpha・bravo と
  command charlie）を置き、main(argv, source_root=移植元) を直接呼ぶ。
- 期待値は、結果の決まり（hash が両方一致した時だけ済み）から手で書いた。script の値を写していない。
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[5]
SKILL = ".claude/skills/skills-audit"
CRITERIA = f"{SKILL}/references/criteria.md"
PROMPT = f"{SKILL}/references/audit-prompt.md"
REVIEWER = ".claude/agents/readonly-reviewer.md"
PRINCIPLES = ".claude/skills/_shared/anthropic-principles"
# 原則は 3 件だけを写す（全件を写すと、ファイルの多さで試験が数分かかる）
IDS = ("skills.body-length-guideline", "authoring.concise", "claude-md.emphasis-single-line")
PRINCIPLE = f"{PRINCIPLES}/{IDS[0]}.json"
OTHER_KIND_PRINCIPLE = f"{PRINCIPLES}/{IDS[2]}.json"
CATALOG_SCRIPT = ".claude/skills/_shared/scripts/anthropic_catalog.py"
ALL = {"alpha", "bravo", "charlie"}


def M():
    """テストごとに import する（script が無い間は各テストが個別に失敗する）。"""
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    import audit_records  # noqa: E402
    return audit_records


def unreadable(suffix: str):
    """パスの終わりが合う file だけを、開けないことにする（本物の権限の変更は、環境で効き方が違うため）。"""
    real = open

    def fake(path, *args, **kwargs):
        if str(path).replace(os.sep, "/").endswith(suffix):
            raise PermissionError("読めない")
        return real(path, *args, **kwargs)

    return mock.patch("builtins.open", fake)


def append(path: Path, text: str) -> None:
    path.write_bytes(path.read_bytes() + text.encode("utf-8"))


def edit_json(path: Path, **values) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(values)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class AuditRecords(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.source = self.tmp / "source"
        for rel in (CRITERIA, PROMPT, REVIEWER, CATALOG_SCRIPT):
            (self.source / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / rel, self.source / rel)
        (self.source / PRINCIPLES).mkdir(parents=True)
        for identifier in IDS:
            shutil.copyfile(REPO / PRINCIPLES / f"{identifier}.json", self.source / PRINCIPLES / f"{identifier}.json")
        index = json.loads((REPO / PRINCIPLES / "index.json").read_text(encoding="utf-8"))
        kept = {kind: [i for i in ids if i in IDS] for kind, ids in index["by_kind"].items()}
        index.update(order=[i for i in index["order"] if i in IDS], by_kind={k: v for k, v in kept.items() if v})
        (self.source / PRINCIPLES / "index.json").write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
        shutil.copytree(SCRIPTS, self.source / SKILL / "scripts",
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
        self.target = self.make_target("target")

    def make_target(self, name: str) -> Path:
        root = self.tmp / name
        for skill in ("alpha", "bravo"):
            d = root / ".claude" / "skills" / skill
            (d / "scripts").mkdir(parents=True)
            (d / "SKILL.md").write_text(f"---\nname: {skill}\ndescription: 例\n---\n本文\n", encoding="utf-8")
            (d / "scripts" / "_helper.py").write_text("X = 1\n", encoding="utf-8")
        (root / ".claude" / "commands").mkdir()
        (root / ".claude" / "commands" / "charlie.md").write_text("例の command\n", encoding="utf-8")
        return root

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = M().main([str(a) for a in argv], source_root=str(self.source))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def status(self, target=None) -> dict:
        code, out, err = self.run_main("status", "--target", target or self.target)
        self.assertEqual(code, 0, err)
        rows = json.loads(out)
        by_name = {r["name"]: r for r in rows}
        self.assertEqual(len(by_name), len(rows))
        return by_name

    def done(self) -> set:
        return {name for name, row in self.status().items() if row["done"]}

    def result(self, row: dict, verdict="GOOD", **values) -> dict:
        return {"name": row["name"], "format": row["kind"], "lines": 5, "verdict": verdict,
                "evidence": "SKILL.md:4 「本文」", "suggestions": [], **values}

    def save_args(self, row: dict, body, target=None) -> list:
        f = self.tmp / "result.json"
        f.write_text(body if isinstance(body, str) else json.dumps(body, ensure_ascii=False), encoding="utf-8")
        return ["save", "--target", target or self.target,
                "--target-sha256", row["target_sha256"] or "", "--basis-sha256", row["basis_sha256"], "--result-file", f]

    def save(self, name: str, verdict="GOOD", target=None) -> dict:
        row = self.status(target)[name]
        code, out, err = self.run_main(*self.save_args(row, self.result(row, verdict), target))
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def save_all(self) -> None:
        for name in sorted(ALL):
            self.save(name)
        self.assertEqual(self.done(), ALL)

    def record_path(self, name: str) -> Path:
        return self.source / self.status()[name]["record"]

    def assert_failed(self, got) -> None:
        code, out, err = got
        self.assertNotEqual(code, 0)
        self.assertEqual(out, "")
        self.assertTrue(err.strip())

    # 1
    def test_途中で止めた後は_済んだ物を選ばない(self):
        first = self.status()
        self.assertEqual({n: (r["kind"], r["path"], r["done"]) for n, r in first.items()}, {
            "alpha": ("SKILL.md", ".claude/skills/alpha", False),
            "bravo": ("SKILL.md", ".claude/skills/bravo", False),
            "charlie": ("command", ".claude/commands/charlie.md", False)})
        self.assertFalse((self.source / ".tmp").exists(), "status は何も書かない")

        start = datetime.now(timezone.utc).replace(microsecond=0)
        saved = self.save("alpha")
        end = datetime.now(timezone.utc)

        self.assertEqual(self.done(), {"alpha"})
        row = self.status()["alpha"]
        self.assertEqual(saved, {"record": row["record"], "previous": None})
        self.assertRegex(row["record"], r"^\.tmp/skills-audit/[0-9a-f]{12}/SKILL\.md-alpha\.json$")
        record = json.loads((self.source / row["record"]).read_text(encoding="utf-8"))
        self.assertEqual(record["result"], self.result(first["alpha"]))
        self.assertEqual(record["target_sha256"], first["alpha"]["target_sha256"])
        self.assertEqual(record["basis_sha256"], first["alpha"]["basis_sha256"])
        saved_at = datetime.strptime(record["saved_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        self.assertTrue(start <= saved_at <= end, (start, saved_at, end))
        self.assertEqual((self.source / ".tmp/skills-audit/.gitignore").read_text(encoding="utf-8").strip(), "*")

        # 同じ名前の skill を持つ別のルートとは混ざらない
        before = (self.source / row["record"]).read_bytes()
        other = self.make_target("other")
        self.assertFalse(self.status(other)["alpha"]["done"])
        self.assertIsNone(self.save("alpha", "IMPROVE", other)["previous"])
        self.assertEqual((self.source / row["record"]).read_bytes(), before)

    def test_対象が無いルートでは_空の一覧を返す(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        self.assertEqual(self.status(empty), {})

    # 2
    def test_対象を変えると_それだけが未実施になる(self):
        alpha = self.target / ".claude/skills/alpha"
        changes = {
            "SKILL.md": (lambda: append(alpha / "SKILL.md", "x"), "alpha"),
            "_helper.py": (lambda: append(alpha / "scripts/_helper.py", "#"), "alpha"),
            ". で始まる file を足す": (lambda: (alpha / ".config.json").write_text("{}", encoding="utf-8"), "alpha"),
            ". で始まる file": (lambda: append(alpha / ".config.json", " "), "alpha"),
            "名前だけを変える": (lambda: (alpha / ".config.json").rename(alpha / ".renamed.json"), "alpha"),
            "file を消す": (lambda: (alpha / ".renamed.json").unlink(), "alpha"),
            "file を足す": (lambda: (alpha / "new.txt").write_text("x", encoding="utf-8"), "alpha"),
            "command": (lambda: append(self.target / ".claude/commands/charlie.md", "x"), "charlie"),
        }
        for label, (change, name) in changes.items():
            with self.subTest(label):
                self.save_all()
                change()
                self.assertEqual(self.done(), ALL - {name})

    def test_link_の先を変えると_それだけが未実施になる(self):
        shared = self.tmp / "shared"
        shared.mkdir()
        (shared / "note.md").write_text("例\n", encoding="utf-8")
        link = self.target / ".claude/skills/alpha/references"
        if os.name == "nt":  # junction は権限が要らない
            made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(shared)], capture_output=True)
            if made.returncode != 0:
                self.skipTest("junction を作れない環境")
        else:
            os.symlink(shared, link, target_is_directory=True)
        self.save_all()
        append(shared / "note.md", "x")
        self.assertEqual(self.done(), ALL - {"alpha"})

    def test_読めない対象は_それだけが未実施になる(self):
        self.save_all()
        path = self.record_path("alpha")
        before = path.read_bytes()
        with unreadable("alpha/scripts/_helper.py"):
            rows = self.status()
            self.assertEqual({n for n, r in rows.items() if r["done"]}, ALL - {"alpha"})
            self.assertIsNone(rows["alpha"]["target_sha256"])
            self.assert_failed(self.run_main(*self.save_args(rows["alpha"], self.result(rows["alpha"]))))
        self.assertEqual(path.read_bytes(), before)
        with unreadable("commands/charlie.md"):  # 一覧の部品が読めない file を飛ばすので、行ごと出ない
            code, out, err = self.run_main("status", "--target", self.target)
        self.assertEqual(code, 0)
        self.assertEqual({r["name"] for r in json.loads(out) if r["done"]}, ALL - {"charlie"})
        self.assertIn("charlie", err)

    # 3
    def test_基準を変えると_全部が未実施になる(self):
        changes = {
            "criteria.md": lambda: append(self.source / CRITERIA, "x"),
            "audit-prompt.md": lambda: append(self.source / PROMPT, "x"),
            "readonly-reviewer.md": lambda: append(self.source / REVIEWER, "x"),
            "原則の文（分類 skills）": lambda: edit_json(self.source / PRINCIPLE, current_statement="変えた文"),
            "原則の文（分類 authoring）": lambda: edit_json(self.source / PRINCIPLES / f"{IDS[1]}.json",
                                                      current_statement="変えた文"),
        }
        for label, change in changes.items():
            with self.subTest(label):
                self.save_all()
                change()
                self.assertEqual(self.done(), set())

    def test_判定に使わない物を変えても_済みのまま(self):
        self.save_all()
        edit_json(self.source / PRINCIPLE, fetched="2020-01-02")
        edit_json(self.source / OTHER_KIND_PRINCIPLE, current_statement="skill の監査に渡さない種類の原則")
        alpha = self.target / ".claude/skills/alpha"
        (alpha / "__pycache__").mkdir()
        for rel in ("__pycache__/a.txt", "scripts/b.pyc", ".DS_Store"):
            (alpha / rel).write_bytes(b"x")
        self.assertEqual(self.done(), ALL)

    # 4
    def test_壊れた記録は未実施になり_保存で直る(self):
        def broken_verdict(text):
            data = json.loads(text)
            data["result"]["verdict"] = "OK"
            return json.dumps(data, ensure_ascii=False)

        def broken_result(text):
            return json.dumps({**json.loads(text), "result": ["x"]}, ensure_ascii=False)

        for label, breaks in {"途中で切れた": lambda t: t[:len(t) // 2], "空の file": lambda t: "",
                              "空の object": lambda t: "{}", "object でない": lambda t: "[]",
                              "result が object でない": broken_result, "4 区分でない": broken_verdict}.items():
            with self.subTest(label):
                self.save_all()
                path = self.record_path("alpha")
                path.write_text(breaks(path.read_text(encoding="utf-8")), encoding="utf-8")
                self.assertEqual(self.done(), ALL - {"alpha"})
                self.assertIsNone(self.save("alpha")["previous"])
                self.assertEqual(self.done(), ALL)

    def test_開けない記録は_それだけが未実施になる(self):
        self.save_all()
        path = self.record_path("alpha")
        path.unlink()
        path.mkdir()
        self.assertEqual(self.done(), ALL - {"alpha"})

    # 5
    def test_直した前後の判定を比べられる(self):
        self.save("alpha", "IMPROVE")
        improved_at = "2025-01-02T03:04:05Z"
        edit_json(self.record_path("alpha"), saved_at=improved_at)
        append(self.target / ".claude/skills/alpha/SKILL.md", "直した\n")
        want = {"verdict": "IMPROVE", "saved_at": improved_at, "same_basis": True}
        for attempt in ("1 回目", "打ち直し"):
            with self.subTest(attempt):
                self.assertEqual(self.save("alpha", "GOOD")["previous"], want)
                record = json.loads(self.record_path("alpha").read_text(encoding="utf-8"))
                self.assertEqual(record["previous"], want)
                self.assertEqual(record["result"]["verdict"], "GOOD")
        append(self.source / CRITERIA, "x")
        previous = self.save("alpha", "GOOD")["previous"]
        self.assertEqual((previous["verdict"], previous["same_basis"]), ("GOOD", False))

    # 6
    def test_済みと誤る保存を断る(self):
        self.save_all()
        path = self.record_path("alpha")
        before = path.read_bytes()
        row = self.status()["alpha"]
        good = self.result(row)
        wrong = {f"{field} が{label}": {**good, field: value}
                 for field in ("name", "format", "verdict", "evidence")
                 for label, value in (("数", 1), ("配列", ["x"]), ("空", ""), ("null", None))}
        wrong.update({f"{field} が無い": {k: v for k, v in good.items() if k != field}
                      for field in ("name", "format", "verdict", "evidence")})
        for label, body in {
                **wrong, "name が別": {**good, "name": "bravo"}, "format が別": {**good, "format": "command"},
                "verdict が 4 区分でない": {**good, "verdict": "OK"}, "evidence が空白だけ": {**good, "evidence": " "},
                "object でない": [good], "JSON でない": "GOOD です"}.items():
            with self.subTest(label):
                self.assert_failed(self.run_main(*self.save_args(row, body)))
                self.assertEqual(path.read_bytes(), before)

        for label, change in {"対象の hash が空": {"target_sha256": ""}, "基準の hash が空": {"basis_sha256": ""},
                              "親をたどる名前": {"name": "../skills/alpha"}, "形式が別": {"kind": "command"},
                              "一覧に無い形式": {"kind": "skill"}}.items():
            with self.subTest(label):
                other = {**row, **change}
                got = self.run_main(*self.save_args(other, self.result(other)))
                self.assert_failed(got)
                if label == "親をたどる名前":  # 置き場を作れない等の、別の失敗で隠れないように理由も見る
                    self.assertIn("対象が見つからない", got[2])
                self.assertEqual(path.read_bytes(), before)

        skill = self.target / ".claude/skills/alpha"
        principle = self.source / PRINCIPLE
        original = principle.read_bytes()
        with self.subTest("監査の間に原則が変わった"):
            edit_json(principle, current_statement="変えた文")
            self.assert_failed(self.run_main(*self.save_args(row, good)))
            self.assertEqual(path.read_bytes(), before)
        principle.write_bytes(original)
        with self.subTest("監査の間に対象が変わった"):
            append(skill / "SKILL.md", "x")
            self.assert_failed(self.run_main(*self.save_args(row, good)))
            self.assertEqual(path.read_bytes(), before)
        with self.subTest("対象が無くなった"):
            shutil.rmtree(skill)
            self.assert_failed(self.run_main(*self.save_args(row, good)))
            self.assertEqual(path.read_bytes(), before)

    # 7
    def test_できなかった時は_0_で終わらない(self):
        self.save_all()
        path = self.record_path("alpha")
        before = path.read_bytes()
        row = self.status()["alpha"]
        args = self.save_args(row, self.result(row, "IMPROVE"))
        with self.subTest("記録の置き換えの失敗"):
            with mock.patch("os.replace", side_effect=OSError("書けない")):
                self.assert_failed(self.run_main(*args))
            self.assertEqual(path.read_bytes(), before)
        pairs = [args[i:i + 2] for i in range(1, len(args), 2)]
        wrong = {f"{flag} が無い": [a for p in pairs if p[0] != flag for a in p] for flag, _ in pairs}
        for flag, label, value in (("--target", "空", ""),
                                   ("--target", "file", self.target / ".claude/commands/charlie.md")):
            wrong[f"{flag} が{label}"] = [a for p in pairs for a in (p if p[0] != flag else [flag, value])]
        for label, argv in wrong.items():
            with self.subTest(label):
                self.assert_failed(self.run_main("save", *argv))
                self.assertEqual(path.read_bytes(), before)
        with self.subTest("status に --target が無い"):
            self.assert_failed(self.run_main("status"))
        with self.subTest("結果の file が無い"):
            self.assert_failed(self.run_main(*args[:-1], self.tmp / "none.json"))
        for label, root in (("無い", self.tmp / "none"), ("空", ""),
                            ("file", self.target / ".claude/commands/charlie.md")):
            with self.subTest("対象のルートがディレクトリでない", value=label):
                self.assert_failed(self.run_main("status", "--target", root))
        for rel in (CRITERIA, PROMPT, REVIEWER, PRINCIPLE):
            with self.subTest("基準が無い", file=rel):
                kept = (self.source / rel).read_bytes()
                (self.source / rel).unlink()
                self.assert_failed(self.run_main("status", "--target", self.target))
                (self.source / rel).write_bytes(kept)

    def test_失敗の理由に_絶対パスを出さない(self):
        row = self.status()["alpha"]
        (self.source / CRITERIA).unlink()
        got = self.run_main(*self.save_args(row, self.result(row)))
        self.assert_failed(got)
        self.assertIn("criteria.md", got[2])
        self.assertNotIn(self.tmp.name, got[2])

    def test_保存では_ほかの対象を読まない(self):
        row = self.status()["alpha"]
        args = self.save_args(row, self.result(row))
        real, opened = open, []

        def spy(path, *a, **kw):
            opened.append(str(path).replace(os.sep, "/"))
            return real(path, *a, **kw)

        with mock.patch("builtins.open", spy):
            code, _, err = self.run_main(*args)
        self.assertEqual(code, 0, err)
        self.assertTrue([p for p in opened if "/skills/alpha/" in p])
        self.assertEqual([p for p in opened if "/skills/bravo/" in p or p.endswith("charlie.md")], [])

    def test_記録の置き場を作れない時は_記録を残さない(self):
        row = self.status()["alpha"]
        (self.source / ".tmp").mkdir()
        (self.source / ".tmp/skills-audit").write_text("x", encoding="utf-8")
        self.assert_failed(self.run_main(*self.save_args(row, self.result(row))))
        self.assertEqual(self.done(), set())

    def test_記録より先に_gitignore_を置く(self):
        real, seen = os.replace, []

        def replace(src, dst):
            if str(dst).endswith("alpha.json"):
                seen.append((self.source / ".tmp/skills-audit/.gitignore").is_file())
            return real(src, dst)

        with mock.patch("os.replace", replace):
            self.save("alpha")
        self.assertEqual(seen, [True])

    # 8
    def test_cp1252_の端末でも動く(self):
        script = self.source / SKILL / "scripts/audit_records.py"
        env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}

        def run(*argv):
            done = subprocess.run([sys.executable, str(script), *map(str, argv)], capture_output=True, env=env)
            self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
            return json.loads(done.stdout.decode("utf-8"))

        shutil.copytree(self.target / ".claude/skills/bravo", self.target / ".claude/skills/日本語の例")
        rows = run("status", "--target", self.target)
        self.assertIn("日本語の例", {r["name"] for r in rows})
        row = next(r for r in rows if r["name"] == "alpha")
        body = self.result(row, "IMPROVE", evidence="SKILL.md:4 「日本語の根拠」")
        run(*self.save_args(row, body))
        row = next(r for r in run("status", "--target", self.target) if r["name"] == "alpha")
        self.assertTrue(row["done"])
        self.assertEqual(json.loads((self.source / row["record"]).read_text(encoding="utf-8"))["result"], body)
        failed = subprocess.run([sys.executable, str(script), "status", "--target", str(self.tmp / "none")],
                                capture_output=True, env=env)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("ディレクトリ", failed.stderr.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
