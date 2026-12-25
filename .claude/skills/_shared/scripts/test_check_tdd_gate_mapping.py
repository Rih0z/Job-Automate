"""check_tdd_gate_mapping.py の試験（設計: CR-148 の計画の段 2）。

作り物の小さな JSON を一時フォルダに置いて main() を呼ぶ。最後の 1 件だけは、この repo の本物の file を読む（書かない）。
実行: python .claude/skills/_shared/scripts/test_check_tdd_gate_mapping.py
"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_tdd_gate_mapping as target


def item(number, must=True, **ext):
    return {"id": f"testing.tdd-{number}", "statement": f"項目 {number}", "ext": {"must_pass": must, **ext}}


def criterion(cid, *numbers, must=True):
    return {"id": cid, "must_pass": must, "practices": [f"testing.tdd-{n}" for n in numbers]}


class MappingTest(unittest.TestCase):
    def run_main(self, items, *stages):
        """戻り値は (終了コード, 標準出力, 標準エラー)。stages は観点定義の辞書。"""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "tdd.json").write_text(json.dumps({"practices": items}), encoding="utf-8")
            (root / "criteria").mkdir()
            for n, stage in enumerate(stages):
                (root / "criteria" / f"s{n}.json").write_text(json.dumps({"stage": f"s{n}", **stage}), encoding="utf-8")
            return self.call("--tdd", root / "tdd.json", "--criteria-dir", root / "criteria")

    def call(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = target.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_必須の項目を必須の観点が引いていれば_0_で対応の表を出す(self):
        code, out, err = self.run_main([item("01")], {"criteria": [criterion("a", "01")]})
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out, r"testing\.tdd-01\ts0\.a")

    def test_観点が引く_ID_が無ければ_1_でその_ID_を出す(self):
        code, _, err = self.run_main([item("01")], {"criteria": [criterion("a", "01", "99")]})
        self.assertEqual((code, len(err.splitlines())), (1, 1))
        self.assertIn("testing.tdd-99", err)
        self.assertIn("s0.a", err)

    def test_必須の項目を引く観点が無ければ_1_になる(self):
        code, _, err = self.run_main([item("01"), item("02")], {"criteria": [criterion("a", "01")]})
        self.assertEqual((code, len(err.splitlines())), (1, 1))
        self.assertIn("testing.tdd-02", err)

    def test_引く観点が必須でなければ_1_になる(self):
        code, _, err = self.run_main([item("01")], {"criteria": [criterion("a", "01", must=False)]})
        self.assertEqual((code, len(err.splitlines())), (1, 1))
        self.assertIn("testing.tdd-01", err)

    def test_外す理由か判断待ちの文が空なら理由に数えず_1_になる(self):
        for blank in ("", "  "):
            for key in ("gate_exclusion", "gate_pending"):
                with self.subTest(key=key, blank=blank):
                    code, _, err = self.run_main([item("01", **{key: blank})], {"criteria": []})
                    self.assertEqual(code, 1)
                    self.assertIn("testing.tdd-01", err)

    def test_外す理由と判断待ちの両方があれば_1_になる(self):
        code, _, err = self.run_main([item("01", gate_exclusion="理由", gate_pending="待つ")], {"criteria": []})
        self.assertEqual((code, len(err.splitlines())), (1, 1))
        self.assertIn("testing.tdd-01", err)

    def test_引く観点が必須でなくても外す理由があれば_0_になる(self):
        self.assertEqual(self.run_main([item("01", gate_exclusion="理由")], {"criteria": [criterion("a", "01", must=False)]})[0], 0)

    def test_必須でない項目は引かれなくても_0_になる(self):
        self.assertEqual(self.run_main([item("01", must=False)], {"criteria": []})[0], 0)

    def test_判断待ちだけが残れば_3_で合格ではないと項目を出す(self):
        code, _, err = self.run_main([item("01", gate_pending="返事を待つ")], {"criteria": [criterion("a", "01", must=False)]})
        self.assertEqual(code, 3)
        for text in ("判断待ち 1 件（合格ではない）", "testing.tdd-01", "返事を待つ"):
            self.assertIn(text, err)

    def test_もう必須で判定していても判断待ちの印が残れば_3_になる(self):
        code, _, err = self.run_main([item("01", gate_pending="返事を待つ")], {"criteria": [criterion("a", "01")]})
        self.assertEqual(code, 3)
        self.assertIn("testing.tdd-01", err)

    def test_必須でなくした項目に判断待ちの印が残っても_3_になる(self):
        self.assertEqual(self.run_main([item("01", must=False, gate_pending="返事を待つ")], {"criteria": []})[0], 3)

    def test_判断待ちと違反が両方あれば_1_になる(self):
        code, _, err = self.run_main([item("01", gate_pending="返事を待つ"), item("02")], {"criteria": []})
        self.assertEqual(code, 1)
        self.assertIn("testing.tdd-02", err)

    def test_どれかの_profile_が採点しない観点は必須で判定すると数えない(self):
        stage = {"criteria": [criterion("a", "01")], "profiles": {"x": {"criteria": ["a"]}, "y": {"criteria": [], "excluded": {"a": {}}}}}
        code, _, err = self.run_main([item("01")], stage)
        self.assertEqual(code, 1)
        self.assertIn("testing.tdd-01", err)
        stage["profiles"]["y"] = {"criteria": ["a"]}
        self.assertEqual(self.run_main([item("01")], stage)[0], 0)

    def test_外す理由か判断待ちの値が文でなければ_必須で判定していても_2_でその_ID_を出す(self):
        for bad in (True, ["x"], None):
            for key in ("gate_exclusion", "gate_pending"):
                for must in (True, False):
                    with self.subTest(key=key, bad=bad, must=must):
                        code, _, err = self.run_main([item("01", must=must, **{key: bad})], {"criteria": [criterion("a", "01")]})
                        self.assertEqual(code, 2)
                        self.assertIn("testing.tdd-01", err)

    def test_必須かどうかの欄が無ければ_2_でその_ID_を出す(self):
        one, crit = item("01"), criterion("a", "01")
        del one["ext"]["must_pass"]
        self.assertRegex(self.run_main([one], {"criteria": []})[2], r"testing\.tdd-01")
        del crit["must_pass"]
        code, _, err = self.run_main([item("01")], {"criteria": [crit]})
        self.assertEqual(code, 2)
        self.assertIn("s0.a", err)

    def test_必須かどうかの値が真偽値でなければ_2_でその_ID_を出す(self):
        for bad in ("true", 1, None):
            with self.subTest(where="項目", bad=bad):
                code, _, err = self.run_main([item("01", must=bad)], {"criteria": []})
                self.assertEqual(code, 2)
                self.assertIn("testing.tdd-01", err)
            with self.subTest(where="観点", bad=bad):
                code, _, err = self.run_main([item("01")], {"criteria": [criterion("a", "01", must=bad)]})
                self.assertEqual(code, 2)
                self.assertIn("s0.a", err)

    def test_読めない_file_は_2_になる(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "criteria").mkdir()
            good, broken, shape = root / "good.json", root / "broken.json", root / "shape.json"
            good.write_text(json.dumps({"practices": [item("01", gate_exclusion="理由")]}), encoding="utf-8")
            broken.write_text("{", encoding="utf-8")
            shape.write_text('{"practices": [1]}', encoding="utf-8")
            for name, tdd, folder_ in [("項目の file が無い", root / "none.json", root / "criteria"), ("壊れた JSON", broken, root / "criteria"),
                                       ("形が違う", shape, root / "criteria"), ("観点の置き場が無い", good, root / "none"),
                                       ("観点の file が 1 つも無い", good, root / "criteria")]:
                with self.subTest(name):
                    code, _, err = self.call("--tdd", tdd, "--criteria-dir", folder_)
                    self.assertEqual((code, len(err.splitlines())), (2, 1))

    def test_本物の_file_は判断待ちの_2_件だけが残る(self):
        # 判断のページの 35・36 の返事を当てたら、期待を 0（判断待ち 0 件）に直し、run_checks.py の CHECKS へ移す
        code, _, err = self.call()
        self.assertEqual(code, 3, err)
        self.assertIn("判断待ち 2 件", err)
        self.assertIn("testing.tdd-14", err)
        self.assertIn("testing.tdd-17", err)


if __name__ == "__main__":
    unittest.main()
