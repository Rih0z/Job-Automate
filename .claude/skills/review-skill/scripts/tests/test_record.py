"""append_skill_review_record.py（D2）と記録の検査の試験: T7〜T10・T17・T31 と補足 1 件。標準ライブラリの unittest。

仕様の補完は helpers.py の冒頭コメントに集約（CLI 引数・終了コード・SAVED / ALREADY_RECORDED の出力・記録 JSON の形）。
決めた点の要約: 保存 script は --repo-root / --skill / --expected-hash（必須）/ --result-file / --agent-id / --subagent-type /
--model / --reviewer-kind（既定 subagent）を取り、--reviewed-at と --content-hash は持たない。拒否は exit 1 で記録ファイルを作らない。
"""
import json
import re
import shutil
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import helpers as h
from helpers import RepoTestCase

sys.path.insert(0, str(h.script_path("skill_review_lib.py").parent))  # 変異体の置き場に無い時は既定の scripts/
import skill_review_lib as lib  # noqa: E402

NOW_SAVE = "2026-10-27T12:34:56Z"


class SaveBase(RepoTestCase):
    def setUp(self):
        super().setUp()
        self.mk(("alpha",))
        self.env = h.base_env(SKILL_REVIEW_NOW=NOW_SAVE)

    def save(self, result=None, expected=None, **kw):
        rf = self.result_file(result if result is not None else h.make_result("PASS"))
        exp = expected if expected is not None else h.skill_hash(self.repo, "alpha")
        return h.run_append(self.repo, "alpha", exp, rf, env=kw.pop("env", self.env), **kw)

    def files(self, skill="alpha"):
        return h.record_files(self.repo, skill)

    def copied(self, name, loader):
        """review-skill の script の写しを、ローダーの無い（loader=None）・中身を差し替えた置き場に作り、その dir を返す。"""
        scripts = self.repo.parent / name / "review-skill" / "scripts"
        shutil.copytree(h.SCRIPTS, scripts, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        if loader is not None:
            shared = self.repo.parent / name / "_shared" / "scripts"
            shared.mkdir(parents=True)
            (shared / "anthropic_catalog.py").write_text(loader, encoding="utf-8")
        return scripts


class RecordSaving(SaveBase):
    def test_record_without_subagent_kind_is_rejected_on_save_and_invalid_in_gate(self):  # T7
        # 偽の kind を書いた記録は検出できない（D7 B）。この試験は kind の「欠落・不正」だけを扱う。
        for kind in ("human", "", "main"):
            with self.subTest(save_kind=kind):
                r = self.save(extra=["--reviewer-kind", kind])
                self.assertEqual(r.code, 1, r)
                self.assertEqual(self.files(), [])
        h.pass_records(self.repo, names=["review-skill"])
        h.write_record(self.repo, "alpha", kind=None)  # 手で置いた記録（kind 欠落）
        self.assertSkillState(self.repo, "alpha", "INVALID")
        self.assertEqual(h.run_gate(self.repo, "--strict").code, 1)
        h.write_record(self.repo, "alpha", kind="human", reviewed_at="2026-10-21T00:00:00Z")  # kind 不正
        self.assertSkillState(self.repo, "alpha", "INVALID")

    def test_save_rejects_when_hash_changed_during_review(self):  # T8
        before = h.skill_hash(self.repo, "alpha")
        with self.subTest(case="expected-hash が違う"):
            r = self.save(expected="0" * 64)
            self.assertEqual(r.code, 1, r)
            self.assertTrue(r.err.strip())
            self.assertEqual(self.files(), [])
        with self.subTest(case="レビュー開始後に編集された"):
            p = self.repo / h.SKILLS_REL / "alpha" / "SKILL.md"
            p.write_bytes(p.read_bytes() + "レビュー中の編集\n".encode("utf-8"))
            r = self.save(expected=before)
            self.assertEqual(r.code, 1, r)
            self.assertEqual(self.files(), [])
        with self.subTest(case="一致すれば保存される（対照）"):
            r = self.save(expected=h.skill_hash(self.repo, "alpha"))
            self.assertEqual(r.code, 0, r)
            self.assertEqual(len(self.files()), 1)

    def test_saved_hash_and_reviewed_at_are_computed_by_the_script(self):  # T9
        r = self.save(extra=[])
        self.assertEqual(r.code, 0, r)
        self.assertTrue(r.out.splitlines()[0].startswith("SAVED "), r)
        files = self.files()
        self.assertEqual(len(files), 1)
        self.assertRegex(files[0].name, r"^20261027T123456Z-[0-9a-f]{8}\.json$")  # UTC 日時 + 同一性キーの sha256 先頭 8 桁
        rec = json.loads(files[0].read_text(encoding="utf-8"))
        self.assertEqual(rec["schema"], "skill-review-record/v1")
        self.assertEqual(rec["skill"], "alpha")
        self.assertEqual(rec["reviewed_at"], NOW_SAVE)  # script が付けた現在の UTC
        self.assertEqual(rec["target"]["content_hash"], h.skill_hash(self.repo, "alpha"))  # script が実ファイルから計算
        self.assertEqual([f["path"] for f in rec["target"]["files"]], h.ref_files(self.repo / h.SKILLS_REL / "alpha"))
        d = self.repo / h.SKILLS_REL / "alpha"
        for f in rec["target"]["files"]:  # 各ファイルの sha256 = 実ファイルの（CRLF を LF に正規化した後の）sha256
            self.assertEqual(f["sha256"], h.sha256_hex(h.normalize_bytes((d / f["path"]).read_bytes())), f["path"])
        self.assertEqual(rec["criteria"]["sha256"], h.criteria_sha(self.repo))
        self.assertEqual(rec["best_practices_snapshot"], {"fetched": h.SOT_FETCHED, "max_age_days": h.SOT_MAX_AGE})
        self.assertEqual(rec["reviewer"], {"kind": "subagent", "subagent_type": "readonly-reviewer", "agent_id": "agent-1", "model": "test-model"})
        self.assertEqual(rec["result"], h.make_result("PASS"))  # result はそのまま
        for k in h.REQUIRED_TOP:
            self.assertIn(k, rec)
        # 呼び出し元は reviewed_at・content_hash を渡せない
        for flag, val in (("--reviewed-at", "2099-01-01T00:00:00Z"), ("--content-hash", "a" * 64)):
            with self.subTest(flag=flag):
                self.assertEqual(self.save(extra=[flag, val], env=h.base_env(SKILL_REVIEW_NOW="2026-10-28T00:00:00Z")).code, 2)
                self.assertEqual(len(self.files()), 1)
        # 保存した記録を gate が適用する（往復）
        h.pass_records(self.repo, names=["review-skill"])
        self.assertSkillState(self.repo, "alpha", "PASS", env=self.env)

    def test_inconsistent_result_is_rejected_on_save(self):  # T10
        # 各ケースは「その 1 点だけ」が拒否の原因になるように、他の条件を整合させてある（helpers.inconsistent_results。gate の INVALID 判定の試験と共通）
        for name, res in h.inconsistent_results().items():
            with self.subTest(case=name):
                r = self.save(result=res)
                self.assertEqual(r.code, 1, r)
                self.assertTrue(r.err.strip())
                self.assertEqual(self.files(), [])
        with self.subTest(case="整合した PASS は保存できる（対照）"):
            self.assertEqual(self.save(result=h.make_result("PASS")).code, 0)
        with self.subTest(case="整合した FAIL も保存できる"):
            self.assertEqual(self.save(result=h.make_result("FAIL"), agent_id="agent-2").code, 0)

    def test_duplicate_save_is_idempotent_by_identity_key(self):  # T17
        r1 = self.save()
        self.assertEqual(r1.code, 0, r1)
        self.assertTrue(r1.out.startswith("SAVED "))
        later = h.base_env(SKILL_REVIEW_NOW="2026-10-27T13:00:00Z")  # 時刻が違っても同一性キーは同じ
        r2 = self.save(env=later)
        self.assertEqual(r2.code, 0, r2)
        self.assertTrue(r2.out.startswith("ALREADY_RECORDED "), r2)
        self.assertEqual(len(self.files()), 1)
        r3 = self.save(agent_id="agent-2", env=later)  # agent_id が違えば別記録
        self.assertEqual(r3.code, 0, r3)
        self.assertTrue(r3.out.startswith("SAVED "))
        self.assertEqual(len(self.files()), 2)
        r4 = self.save(result=h.make_result("PASS", score=90, axes=[{"id": a, "score": 18} for a in h.AXIS_IDS]), env=later)  # result が違えば別記録
        self.assertEqual(r4.code, 0, r4)
        self.assertEqual(len(self.files()), 3)
        with self.subTest(case="skill の内容 hash が変われば別記録"):
            p = self.repo / h.SKILLS_REL / "alpha" / "SKILL.md"
            p.write_bytes(p.read_bytes() + b"edit\n")
            r = self.save(env=later)
            self.assertTrue(r.out.startswith("SAVED "), r)
            self.assertEqual(len(self.files()), 4)
        with self.subTest(case="criteria の sha256 が変われば別記録"):
            crit = self.repo / h.CRITERIA_REL
            crit.write_text(crit.read_text(encoding="utf-8").replace("基準1", "基準1改"), encoding="utf-8", newline="\n")
            r = self.save(env=later)
            self.assertTrue(r.out.startswith("SAVED "), r)
            self.assertEqual(len(self.files()), 5)
        with self.subTest(case="同一性キーは既存ファイルの中身で探す（ファイル名が違っても記録済み）"):
            newest = max(self.files(), key=lambda f: f.stat().st_mtime_ns)
            renamed = newest.with_name("renamed-by-hand.json")
            newest.rename(renamed)
            r = self.save(env=later)
            self.assertEqual(r.code, 0, r)
            self.assertTrue(r.out.startswith("ALREADY_RECORDED "), r)
            self.assertEqual(len(self.files()), 5)

    def test_save_without_expected_hash_is_rejected(self):  # T31
        rf = self.result_file(h.make_result("PASS"))
        r = h.run_append(self.repo, "alpha", "unused", rf, env=self.env, omit=("expected-hash",))
        self.assertNotEqual(r.code, 0, r)
        self.assertIn("expected-hash", r.err)  # 欠落した引数名を示す（script 不在の失敗と区別する）
        self.assertEqual(self.files(), [])

    def test_unavailable_agent_id_is_accepted_and_warned_in_all(self):  # 補足（D2: 取得できなければ unavailable を許し --all に WARN）
        r = self.save(agent_id="unavailable")
        self.assertEqual(r.code, 0, r)
        h.pass_records(self.repo, names=["review-skill"])
        self.assertSkillState(self.repo, "alpha", "PASS", env=self.env)
        allr = h.run_gate(self.repo, "--all", env=self.env)
        self.assertEqual(allr.code, 0)
        self.assertIn("unavailable", allr.out)
        self.assertIn("agent_id_unavailable", h.gate_json(self.repo, self.env)["skills"]["alpha"]["notes"])


class UnavailableSource(SaveBase):
    """公式の出典を取得できなかった時の記録。保存の日は 2026-10-27（UTC）。"""

    def catalog(self, fetched="2026-10-20", source="2026-10-20", b=None):
        h.write_json(self.repo / h.SOT_REL, {
            "schema": "anthropic-best-practices/v1", "fetched": fetched, "max_age_days": 30,
            "sources": {s: {"url": "https://example.com/" + s, "fetched": b if b and s == "b" else source} for s in ("a", "b")},
            "principles": [{"id": i, "statement": "試験用", "source": s} for i, s in zip(h.PRINCIPLE_IDS, ("a", "b", "a"))]})

    def test_unavailable_source_is_recorded_with_url_and_age(self):  # R1
        self.catalog()
        r = self.save(extra=["--unavailable", "b=timeout", "--unavailable", "a=http-503"])
        self.assertEqual(r.code, 0, r)
        rec = json.loads(self.files()[0].read_text(encoding="utf-8"))
        self.assertEqual(rec["best_practices_snapshot"], {
            "fetched": "2026-10-20", "max_age_days": 30,
            "unavailable": [{"id": s, "url": "https://example.com/" + s, "fetched": "2026-10-20", "age_days": 7,
                             "status": "fresh", "refetch": False, "unavailable": reason}
                            for s, reason in (("a", "http-503"), ("b", "timeout"))]})
        h.pass_records(self.repo, names=["review-skill"])
        self.assertSkillState(self.repo, "alpha", "PASS", env=self.env)

    def test_save_is_rejected_when_expired_source_is_unavailable_or_argument_is_wrong(self):  # R2
        for case, source, b, value in (("期限切れ", "2026-09-01", None, "a=timeout"),
                                       ("ほかの出典が期限切れ", "2026-10-20", "2026-09-01", "a=timeout"),
                                       ("知らない出典", "2026-10-20", None, "zzz-unknown=timeout"),
                                       ("決まった語でない理由", "2026-10-20", None, "a=HTTP 503")):
            with self.subTest(case=case):
                for path in self.files():  # 前の場面の残り
                    path.unlink()
                self.catalog(source=source, b=b)
                r = self.save(extra=["--unavailable", value])
                self.assertEqual(r.code, 1, r)
                self.assertTrue(r.err.startswith("拒否: "), r)
                self.assertNotRegex(r.err, "zzz-unknown|HTTP 503")
                self.assertEqual(self.files(), [])

    def test_unavailable_added_later_makes_another_record_and_repeating_it_does_not(self):  # R3
        self.catalog()
        same = ["--unavailable", "a=timeout"]
        next_day = h.base_env(SKILL_REVIEW_NOW="2026-10-28T12:00:00Z")
        for extra, env, word, count in (([], self.env, "SAVED ", 1), (same, self.env, "SAVED ", 2),
                                        (same, self.env, "ALREADY_RECORDED ", 2), (same, next_day, "ALREADY_RECORDED ", 2),
                                        ([], next_day, "ALREADY_RECORDED ", 2),
                                        (["--unavailable", "a=http-503"], next_day, "SAVED ", 3)):
            with self.subTest(extra=extra, count=count, word=word):
                r = self.save(extra=extra, env=env)
                self.assertEqual(r.code, 0, r)
                self.assertTrue(r.out.startswith(word), r)
                self.assertEqual(len(self.files()), count)

    def test_unavailable_with_unusable_loader_or_catalog_is_rejected_in_one_line(self):  # R5
        name = Path(h.APPEND).name
        for case, broken, script in (("出典の値が数", {"sources": {"a": 3, "b": 3}}, h.APPEND),
                                     ("原則の要素が数", {"principles": [3]}, h.APPEND),
                                     ("ローダーが無い", None, self.copied("none", None) / name),
                                     ("関数が無い", None, self.copied("empty", "") / name)):
            with self.subTest(case=case), mock.patch.object(h, "APPEND", script):
                self.catalog()
                if broken:
                    catalog = json.loads((self.repo / h.SOT_REL).read_text(encoding="utf-8"))
                    h.write_json(self.repo / h.SOT_REL, {**catalog, **broken})
                r = self.save(extra=["--unavailable", "a=timeout"])
                self.assertEqual((r.code, len(r.err.splitlines())), (1, 1), r)
                self.assertTrue(r.err.startswith("拒否: "), r)
                self.assertEqual(self.files(), [])


class FreshnessByTheSharedLoader(SaveBase):
    """集約の期限の判定（lib.sot_status）が、共通のローダーの判定と同じになること。"""

    def catalog(self, fetched="2026-12-01", max_age=30, a="2026-12-01", **changed):
        source = a if not isinstance(a, str) else {"url": "https://example.com/a", "fetched": a}
        h.write_json(self.repo / h.SOT_REL, {
            "schema": "anthropic-best-practices/v1", "fetched": fetched, "max_age_days": max_age, "sources": {"a": source},
            "principles": [{"id": i, "statement": "試験用", "source": "a"} for i in h.PRINCIPLE_IDS], **changed})

    def test_status_follows_the_shared_judgment(self):  # S1
        now = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
        for case, changed, expected in (
            ("期限ちょうど（対照）", {"fetched": "2026-11-24"}, False),
            ("1 日超過（対照）", {"fetched": "2026-11-23"}, True),
            ("無い日（対照）", {"fetched": "2026-02-29"}, None),
            ("短い形", {"fetched": "20261201"}, None),
            ("先の日付", {"fetched": "2027-01-31"}, None),
            ("日数が文字列", {"max_age": "30"}, None),
            ("出典だけ超過", {"a": "2026-11-01"}, True),
            ("出典だけ無い日", {"a": "2026-02-29"}, None),
            ("出典の URL が http", {"a": {"url": "http://example.com/a", "fetched": "2026-12-01"}}, None),
            ("出典の値が数", {"a": 3}, None),
            ("原則の要素が数", {"principles": [3]}, None),
            ("原則が object", {"principles": {}}, None),
        ):
            with self.subTest(case=case):
                self.catalog(**changed)
                self.check(lib.sot_status(self.repo, now), expected, changed.get("fetched", "2026-12-01"))
        for case, content in (("壊れた JSON（対照）", b"{"), ("深過ぎる入れ子", b"[" * 100000 + b"]" * 100000),
                              ("集約が無い（対照）", None)):
            with self.subTest(case=case):
                path = self.repo / h.SOT_REL
                path.unlink()
                if content is not None:
                    path.write_bytes(content)
                self.check(lib.sot_status(self.repo, now), None)
                path.write_bytes(b"{")  # 次の場面が消す

    def check(self, status, expired, fetched=None):
        """4 つ組の全部を見る。判定できない時は 3 つが None で、誤りは「読めない」。"""
        self.assertEqual(status[:3], (None, None, None) if expired is None else (fetched, 30, expired), status[3])
        if expired is None:
            self.assertIn("best-practices SoT を読めない", status[3])
        else:
            self.assertIsNone(status[3])

    def test_missing_loader_makes_the_freshness_unreadable(self):  # R4
        now = datetime(2026, 10, 20, tzinfo=timezone.utc)
        self.assertEqual(lib.sot_status(self.repo, now)[2:], (False, None))  # 対照
        for case, patch in (("読み込めない", {"side_effect": ImportError("x")}), ("関数が無い", {"return_value": object()})):
            with self.subTest(case=case), mock.patch.object(lib, "catalog_module", **patch):
                fetched, age, expired, error = lib.sot_status(self.repo, now)
                self.check((fetched, age, expired, error), None)

    def unreadable(self):
        """鮮度を判定できない 3 つの場面: (名前, 取得日, script の置き場)。今日は 2026-10-27。"""
        return (("形の違う取得日", "20261020", Path(h.APPEND).parent), ("関数が無い", "2026-10-20", self.copied("empty", "")),
                ("ローダーが無い", "2026-10-20", self.copied("none", None)))

    def test_save_without_unavailable_is_also_rejected_when_the_freshness_is_unreadable(self):  # S2
        for case, fetched, scripts in self.unreadable():
            with self.subTest(case=case), mock.patch.object(h, "APPEND", scripts / Path(h.APPEND).name):
                for path in self.files():  # 前の場面の残り
                    path.unlink()
                self.catalog(fetched=fetched, a="2026-10-20")
                r = self.save()
                self.assertEqual((r.code, len(r.err.splitlines())), (1, 1), r)
                self.assertTrue(r.err.startswith("拒否: "), r)
                self.assertIn("best-practices SoT を読めない", r.err)
                self.assertEqual(self.files(), [])

    def test_gate_warns_once_and_keeps_the_verdict_when_the_freshness_is_unreadable(self):  # S3
        h.pass_records(self.repo)
        for case, fetched, scripts in self.unreadable():
            with self.subTest(case=case), mock.patch.object(h, "GATE", scripts / Path(h.GATE).name):
                self.catalog(fetched=fetched, a="2026-10-20")
                self.assertEqual(h.run_gate(self.repo, "--strict", env=self.env).code, 0)
                data = h.gate_json(self.repo, self.env)
                self.assertEqual({n: s["state"] for n, s in data["skills"].items()}, {"alpha": "PASS", "review-skill": "PASS"})
                self.assertEqual(len([w for w in data["warnings"] if w.startswith("WARN: best-practices SoT を読めない")]), 1, data["warnings"])


class SaveErrorsTests(SaveBase):
    """保存の時だけ断る物: 理由の無い不合格と、決まりに無い欄。合格点は試験の criteria の 90。"""

    AT_90 = [{"id": a, "score": 18} for a in h.AXIS_IDS]
    FULL = [{"id": a, "score": 20} for a in h.AXIS_IDS]

    @staticmethod
    def finding(severity="low", **kw):
        return {"criterion_id": "C1", "severity": severity, "location": "SKILL.md:1", "comment": "x", **kw}

    def check(self, cases, code):
        for name, res in cases.items():
            with self.subTest(case=name):
                before = self.files()
                r = self.save(result=res)
                self.assertEqual(r.code, code, r)
                self.assertEqual(len(self.files()) - len(before), 1 if code == 0 else 0)
                if code:
                    self.assertTrue(r.err.startswith("拒否: "), r)

    def test_fail_without_any_reason_is_rejected(self):
        self.check({"合格点ちょうど・指摘なし": h.make_result("FAIL", score=90, axes=self.AT_90),
                    "満点・medium と low の指摘だけ": h.make_result(
                        "FAIL", score=100, axes=self.FULL, findings=[self.finding("medium"), self.finding()])}, 1)

    def test_fail_with_one_reason_is_saved(self):
        self.check({"89 点": h.make_result("FAIL", score=89, axes=[{**self.AT_90[0], "score": 17}] + self.AT_90[1:]),
                    "high が 1 件": h.make_result("FAIL", score=100, axes=self.FULL, findings=[self.finding("high")]),
                    "must_pass の不合格が 1 件": h.make_result("FAIL", score=100, axes=self.FULL, must_pass_failures=["C1"])}, 0)

    def test_unknown_field_is_rejected_anywhere(self):
        ok = h.make_result("PASS")
        self.check({"result": {**ok, "critical_issues": ["x"]},
                    "axes": {**ok, "axes": ok["axes"][:-1] + [{**ok["axes"][-1], "note": "x"}]},
                    "findings": {**ok, "findings": [self.finding(), self.finding(blocker=True)]},
                    "principle_evidence": {**ok, "principle_evidence": [{"id": "p", "source_url": "u", "location": "l", "gap": "x"}]},
                    "principle_evidence の要素が文字列": {**ok, "principle_evidence": ["x"]},
                    "principle_evidence の要素が配列": {**ok, "principle_evidence": [["id"]]},
                    "principle_evidence が文字列": {**ok, "principle_evidence": "x"},
                    "principle_evidence がオブジェクト": {**ok, "principle_evidence": {}}}, 1)

    def test_malformed_result_is_rejected_without_a_traceback(self):  # 直す前から通る。save_errors を足しても例外にしない
        ok = h.make_result("PASS")
        cases = {"result が配列": [ok], "result が文字列": "x", "axes の要素が文字列": {**ok, "axes": ["x"]},
                 "findings の要素が文字列": {**ok, "findings": ["x"]}, "verdict が一覧に無い語": {**ok, "verdict": "合格"}}
        for key in ok:
            cases[key + " が無い"] = {k: v for k, v in ok.items() if k != key}
            cases[key + " が null"] = {**ok, key: None}
            cases[key + " の型が違う"] = {**ok, key: "x"}
        self.check(cases, 1)

    def test_unknown_field_name_cannot_forge_output_lines(self):
        ok, bad = h.make_result("PASS"), {"x\nSAVED 偽\x1b[2K": 1}
        for name, res in {"result": {**ok, **bad}, "axes": {**ok, "axes": [{**a, **bad} for a in ok["axes"]]},
                          "findings": {**ok, "findings": [self.finding(**bad)]},
                          "principle_evidence": {**ok, "principle_evidence": [bad]}}.items():
            with self.subTest(case=name):
                r = self.save(result=res)
                self.assertEqual((r.code, len(r.err.splitlines()), r.out), (1, 1, ""), r)
                self.assertNotIn("\x1b", r.err)

    def test_evidence_and_recurs_are_saved(self):
        ok = h.make_result("PASS", findings=[self.finding("medium", recurs=False)])
        self.check({"axes の evidence・findings の recurs": {**ok, "axes": [{**a, "evidence": "SKILL.md:1"} for a in ok["axes"]]},
                    "principle_evidence": {**ok, "principle_evidence": [{"id": "p", "source_url": "u", "location": "SKILL.md:1"}]},
                    "空の principle_evidence": {**ok, "principle_evidence": []}}, 0)

    def test_old_record_with_unknown_field_stays_pass(self):
        h.pass_records(self.repo, names=["review-skill"])
        h.write_record(self.repo, "alpha", result={**h.make_result("PASS"), "note": "前からある記録"})
        self.assertSkillState(self.repo, "alpha", "PASS")


if __name__ == "__main__":
    unittest.main()
