"""anthropic_catalog.py の鮮度の判定（freshness・--freshness）の試験。どの OS でも同じ結果になることを、固定の日付で見る。

期待値は暦から手で出した。使い方: リポジトリのルートで python .claude/skills/_shared/scripts/test_anthropic_catalog_freshness.py
"""
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
SCRIPT = HERE / "anthropic_catalog.py"
REAL = HERE.parent / "anthropic-best-practices.json"
sys.path.insert(0, str(SKILLS / "review-skill" / "scripts"))
sys.path.insert(0, str(HERE))
import anthropic_catalog as catalog  # noqa: E402
import run_checks  # noqa: E402
import skill_review_lib  # noqa: E402

TODAY = date(2026, 12, 24)
BAD_DATES = ("2026-02-29", "2026-13-01", "20261201", "2026-1-1", "２０２６-12-01", None, 20261201)


def data(top="2026-12-01", max_age=30, **sources):
    """見る出典を sources（ID → 取得日か、欄の dict）で持つ集約。"""
    rows = {}
    for key, value in sources.items():
        rows[key] = {"url": "https://example.com/" + key, **(value if isinstance(value, dict) else {"fetched": value})}
    return {"fetched": top, "max_age_days": max_age, "refetch_when": ["期限を超えた"], "sources": rows,
            "principles": [{"id": "x." + key, "source": key} for key in rows]}


def judge(value, unavailable=None, today=TODAY):
    return catalog.freshness(value, today, unavailable or {})


def picked(result, *keys):
    return tuple(result[key] for key in keys)


class Judgment(unittest.TestCase):
    def check(self, fetched, age, status, following, today=TODAY):
        self.assertEqual(picked(judge(data(top=fetched), today=today), "fetched", "age_days", "status", "next"),
                         (fetched, age, status, following))

    def test_F1_期限ちょうどの日は期限内(self):
        self.check("2026-11-24", 30, "fresh", "USE")

    def test_F2_期限を1日過ぎると期限切れで取り直す(self):
        self.check("2026-11-23", 31, "expired", "REFETCH")

    def test_F3_無い日と形の違う日付は無効(self):
        for bad in BAD_DATES:
            with self.subTest(where="上位", fetched=bad):
                self.check(bad, None, "invalid", "REFETCH")
            with self.subTest(where="出典", fetched=bad):
                result = judge(data(a=bad))
                self.assertEqual(picked(result, "status", "next", "age_days"), ("invalid", "REFETCH", 23))
                self.assertEqual(picked(result["sources"][0], "fetched", "age_days", "status", "refetch"),
                                 (bad, None, "invalid", True))
        mixed = judge(data(a="2026-02-29", b="2026-11-01"))
        self.assertEqual(picked(mixed, "status", "age_days"), ("invalid", 53))

    def test_F4_期限の日数が1以上の整数でなければ無効(self):
        for bad in ("30", True, 0, -1, None):
            with self.subTest(max_age=bad):
                self.assertEqual(picked(judge(data(max_age=bad, a="2026-12-01")), "status", "next"), ("invalid", "REFETCH"))
        self.assertEqual(picked(judge(data(top="2026-12-23", max_age=1)), "age_days", "status", "next"), (1, "fresh", "USE"))

    def test_F5_2日以上先の取得日は無効で1日先は期限内(self):
        self.check("2026-12-26", -2, "invalid", "REFETCH")
        self.check("2026-12-25", -1, "fresh", "USE")

    def test_F6_うるう日と年またぎを数える(self):
        self.check("2024-02-29", 1, "fresh", "USE", today=date(2024, 3, 1))
        self.check("2026-12-09", 30, "fresh", "USE", today=date(2027, 1, 8))

    def test_F7_取得できず期限内なら対象と古さと理由を残して未突合で進む(self):
        result = judge(data(a="2026-12-01"), {"a": "http-503"})
        self.assertEqual(picked(result, "status", "next"), ("fresh", "UNVERIFIED"))
        self.assertEqual(result["sources"], [
            {"id": "a", "url": "https://example.com/a", "fetched": "2026-12-01", "age_days": 23,
             "status": "fresh", "refetch": False, "unavailable": "http-503"}])

    def test_F8_取得できず期限切れか無効なら判定を保留する(self):
        for name, value in (("期限切れ", data(a="2026-11-01")), ("無効", data(a="2026-02-29")),
                            ("上位だけ期限切れ", data(top="2026-11-01", a="2026-12-01"))):
            with self.subTest(case=name):
                self.assertEqual(judge(value, {"a": "timeout"})["next"], "HOLD")

    def test_F9_取得できないのが期限内の別の出典なら取り直しが先(self):
        self.assertEqual(judge(data(a="2026-12-01", b="2026-11-01"), {"a": "timeout"})["next"], "REFETCH")

    def test_F10_1つだけ期限切れならその出典だけを上位が期限切れなら全部を取り直す(self):
        one = judge(data(b="2026-11-01", a="2026-12-01"))
        self.assertEqual(picked(one, "status", "age_days", "next"), ("expired", 53, "REFETCH"))
        self.assertEqual([(s["id"], s["status"], s["refetch"]) for s in one["sources"]],
                         [("a", "fresh", False), ("b", "expired", True)])
        top = judge(data(top="2026-11-01", a="2026-12-01", b="2026-12-01"))
        self.assertEqual(picked(top, "status", "age_days", "next"), ("expired", 53, "REFETCH"))
        self.assertEqual([(s["status"], s["refetch"]) for s in top["sources"]], [("fresh", True)] * 2)

    def test_F11_どの原則も指さない出典は見ず欄が無くても上位だけで決まる(self):
        no_principles = data(a="2026-11-01")
        del no_principles["principles"]
        unused = data(a="2026-12-01", b={})
        unused["principles"] = unused["principles"][:1]
        for name, value, seen in (("principles 無し", no_principles, []),
                                  ("sources も無し", {"fetched": "2026-12-01", "max_age_days": 30}, []),
                                  ("source の無い原則", {**data(a="2026-11-01"), "principles": [{"id": "x.a"}]}, []),
                                  ("指されない出典", unused, ["a"])):
            with self.subTest(case=name):
                result = judge(value)
                self.assertEqual(picked(result, "status", "next"), ("fresh", "USE"))
                self.assertEqual([s["id"] for s in result["sources"]], seen)

    def test_F12_原則が指すのに無い出典とhttpsでないURLは無効(self):
        missing = {**data(), "principles": [{"id": "x.a", "source": "a"}]}
        self.assertEqual(judge(missing)["sources"], [
            {"id": "a", "url": None, "fetched": None, "age_days": None, "status": "invalid", "refetch": True, "unavailable": None}])
        for url in ("http://example.com/a", "https://", "", None, 1):
            with self.subTest(url=url):
                result = judge(data(a={"fetched": "2026-12-01", "url": url}))
                self.assertEqual(picked(result, "status", "next"), ("invalid", "REFETCH"))

    def test_F20_next_textはnextごとに決まった求めを書く(self):
        old, new = data(a="2026-11-01"), data(a="2026-12-01")
        for value, unavailable, following, phrases in (
            (old, {"a": "timeout"}, "HOLD", ["判定を確定しない"]),
            (old, {}, "REFETCH", ["--render", "取得日を進めず"]),
            (new, {"a": "timeout"}, "UNVERIFIED", ["保存版で判定してよい", "公式現行版との突合未実施"]),
            (new, {}, "USE", ["保存版で判定してよい", "refetch_when"]),
        ):
            with self.subTest(next=following):
                result = judge(value, unavailable)
                self.assertEqual(result["next"], following)
                for phrase in phrases:
                    self.assertIn(phrase, result["next_text"])


class Temporary(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def write(self, value, relative="catalog.json", newline=b"\n"):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=1)
        path.write_bytes(text.encode("utf-8").replace(b"\n", newline))
        return path


class CommandLine(Temporary):
    def run_cli(self, path, *args, env=None):
        # -S: site-packages の .pth を読まない（読むと起動が重い端末がある。CR-235）
        done = subprocess.run([sys.executable, "-S", str(SCRIPT), str(path), *args], capture_output=True,
                              env={**os.environ, **(env or {})})
        return done.returncode, done.stdout, done.stderr.decode("utf-8", "replace")

    def current(self, **extra):
        """CLI は実際の今日で動くので、今日取得した集約を使う。"""
        today = datetime.now(timezone.utc).date().isoformat()
        return {**data(top=today, a=today), **extra}

    def test_F13_指定の誤りと読めない集約は終了コード1で標準出力は空(self):
        good = self.write(self.current())
        for value in ("zzz-unknown=timeout", "a", "a=", "a=http-99", "a=http-600", "a=HTTP 503", "a=timeout\n", "a=secret-token"):
            with self.subTest(unavailable=value):
                code, out, err = self.run_cli(good, "--freshness", "--unavailable", value)
                self.assertEqual((code, out, len(err.splitlines())), (1, b"", 1), err)
                self.assertNotRegex(err, "zzz-unknown|http-99|http-600|HTTP 503|secret-token")
        with self.subTest(unavailable="同じ ID を 2 回"):
            code, out, err = self.run_cli(good, "--freshness", "--unavailable", "a=timeout", "--unavailable", "a=network")
            self.assertEqual((code, out, len(err.splitlines())), (1, b"", 1), err)
        today = datetime.now(timezone.utc).date().isoformat()
        for identifier in ("a\n", "a\tb", "Ab", "a_b"):
            with self.subTest(identifier=identifier):
                code, out, err = self.run_cli(self.write(data(top=today, **{identifier: today}), "id.json"), "--freshness")
                self.assertEqual((code, out, len(err.splitlines())), (1, b"", 1), err)
        for name, path in (("壊れた JSON", self.write("{", "broken.json")), ("配列", self.write([], "list.json")),
                           ("principles が object", self.write(self.current(principles={}), "principles.json")),
                           ("sources が配列", self.write(self.current(sources=[]), "sources.json")),
                           ("出典の値が数", self.write(self.current(sources={"a": 3}), "source.json")),
                           ("無い file", self.root / "none.json"), ("ディレクトリ", self.root)):
            with self.subTest(catalog=name):
                code, out, err = self.run_cli(path, "--freshness")
                self.assertEqual((code, out, len(err.splitlines())), (1, b"", 1), err)

    def test_F14_freshnessの外のunavailableは使い方の誤り(self):
        code, out, _ = self.run_cli(self.write(self.current()), "--resolve", "--unavailable", "a=timeout")
        self.assertEqual((code, out), (2, b""))

    def test_F15_動かしても集約は1バイトも変わらない(self):
        path = self.write(self.current())
        before = path.read_bytes()
        code, out, err = self.run_cli(path, "--freshness", "--unavailable", "a=timeout")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["next"], "UNVERIFIED")
        self.assertEqual([(p.name, p.read_bytes()) for p in self.root.iterdir()], [("catalog.json", before)])

    def test_F16_実物の集約で判定できURLは集約のsourcesと一致する(self):
        code, out, err = self.run_cli(REAL, "--freshness")
        self.assertEqual(code, 0, err)
        real = json.loads(REAL.read_text(encoding="utf-8"))
        expected = {p["source"]: real["sources"][p["source"]]["url"] for p in real["principles"]}
        self.assertEqual({s["id"]: s["url"] for s in json.loads(out)["sources"]}, expected)

    def test_F17_出力は端末の文字コードと集約の改行に依らない(self):
        value = self.current()
        lf, crlf = self.write(value), self.write(value, "crlf.json", b"\r\n")
        for _ in range(2):  # 2 回の起動の間に UTC の日付が変わった時だけ、やり直す
            plain = self.run_cli(lf, "--freshness", env={"PYTHONIOENCODING": "utf-8"})
            other = self.run_cli(crlf, "--freshness", env={"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"})
            self.assertEqual((plain[0], other[0]), (0, 0), (plain[2], other[2]))
            if json.loads(plain[1])["today"] == json.loads(other[1])["today"]:
                break
        self.assertEqual(plain[1], other[1])
        text = plain[1].decode("utf-8")  # \u の形でなく、そのまま読める
        self.assertIn("期限を超えた", text)
        self.assertIn("保存版で判定してよい", text)
        code, _, err = self.run_cli(lf, "--freshness", "--unavailable", "a", env={"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"})
        self.assertEqual(code, 1, err)
        self.assertIn("理由", err)

    def test_F18_今日は端末の地方時でなくUTC(self):
        path = self.write(self.current())
        for zone in ("AAA-14", "BBB+12"):  # UTC+14 と UTC-12。どの時刻でも、どちらかは UTC と日付が違う
            with self.subTest(TZ=zone):
                before = datetime.now(timezone.utc).date().isoformat()
                code, out, err = self.run_cli(path, "--freshness", env={"TZ": zone})
                after = datetime.now(timezone.utc).date().isoformat()
                self.assertEqual(code, 0, err)
                self.assertIn(json.loads(out)["today"], (before, after))

    def test_F21_取得できない出典は何度でも指定でき決まった語は全部使える(self):
        words = {"a": "http-100", "b": "http-599", "c": "http-503", "d": "timeout", "e": "network", "f": "blocked"}
        today = datetime.now(timezone.utc).date().isoformat()
        args = [arg for key, word in words.items() for arg in ("--unavailable", key + "=" + word)]
        code, out, err = self.run_cli(self.write(data(top=today, **dict.fromkeys(words, today))), "--freshness", *args)
        self.assertEqual(code, 0, err)
        self.assertEqual({s["id"]: s["unavailable"] for s in json.loads(out)["sources"]}, words)
        self.assertEqual(json.loads(out)["next"], "UNVERIFIED")


class Routes(Temporary):
    def bp02(self):
        fake = self.root / "bin" / "date"
        self.write('#!/bin/sh\n[ "$*" = "-u +%Y-%m-%d" ] && { echo 2026-12-24; exit 0; }\nexit 1\n', "bin/date")
        fake.chmod(0o755)
        self.write("x\n", ".claude/note.txt")
        check = (SKILLS / "harness-compliance-audit" / "scripts" / "harness_check.sh").as_posix()
        done = subprocess.run(
            [run_checks.find_bash(), "-c", 'PATH="$PWD/bin:$PATH" exec bash "$1" .claude/note.txt', "_", check],
            cwd=self.root, capture_output=True, env={**os.environ, "GIT_CEILING_DIRECTORIES": str(self.root.parent)})
        lines = [line.split("\t") for line in done.stdout.decode("utf-8").splitlines()]
        found = [(line[2], line[4]) for line in lines if line[:2] == ["CHECK", "BP02"]]
        self.assertEqual(len(found), 1, done)
        return found[0]

    def test_F19_ローダーとsot_statusとBP02は同じ入力に同じ結果を返す(self):
        fresh, expired, invalid = (("fresh", "PASS", "期限内"), ("expired", "WARN", "超過"), ("invalid", "WARN", "読めないか"))
        for name, value, expected in (
            ("ちょうど", data(top="2026-11-24"), fresh),
            ("超過", data(top="2026-11-23"), expired),
            ("無い日", data(top="2026-02-29"), invalid),
            ("短い形", data(top="20261201"), invalid),
            ("将来", data(top="2027-01-31"), invalid),
            ("日数が文字列", data(max_age="30"), invalid),
            ("出典だけ超過", data(a="2026-11-01"), expired),
            ("出典だけ無い日", data(a="2026-02-29"), invalid),
            ("出典の URL が http", data(a={"fetched": "2026-12-01", "url": "http://example.com/a"}), invalid),
        ):
            with self.subTest(case=name):
                self.write(value, ".claude/skills/_shared/anthropic-best-practices.json")
                _, _, late, error = skill_review_lib.sot_status(self.root, datetime(2026, 12, 24, 12, tzinfo=timezone.utc))
                self.assertEqual((late, error is not None), {"fresh": (False, False), "expired": (True, False),
                                                             "invalid": (None, True)}[expected[0]])
                result, detail = self.bp02()
                self.assertEqual((judge(value)["status"], result), expected[:2])
                self.assertIn(expected[2], detail)


if __name__ == "__main__":
    unittest.main()
