"""hook-skill-review-gate.sh の CR-91 (d)（Stop を session の編集に絞る）の試験: O1〜O13・S1〜S14。

設計: .tmp/plans/2026-12-05-stop-own-share.md（版 6）の「テスト戦略」。O13・S14 と、S13 を偽の gate で組んだことは、
design ゲート 6 回目（PASS 92）の low の処置として足した（設計の本文は変えていない。経過は .tmp/work/stop-own-share/rounds.json）。
実物の hook を Git Bash で起動する（helpers.run_hook。hook の場所は helpers.HOOK_SH で、環境変数 SKILL_REVIEW_SCRIPTS_DIR に写しがあれば写し）。
偽の repo は一時ディレクトリに作り、skill 名は alpha・bravo・charlie・delta だけを使う。
記録の置き場: <repo>/.tmp/skill-review-gate/edits-<sid>/（start.json と e-*.json）。
"""
import json
import shutil
import unittest
from pathlib import Path

import helpers as h
from helpers import RepoTestCase

RECORD = ".tmp/skill-review-gate"
NOT_STOPPED = "この session が編集していないので止めない skill"
NO_RECORD = "レビュー記録が無い"
REVIEW_STEP = "readonly-reviewer に review-skill を実行させ"


def session_start(sid="s1"):
    return {"hook_event_name": "SessionStart", "session_id": sid, "source": "startup"}


def stop(sid="s1", active=False):
    ev = {"hook_event_name": "Stop", "stop_hook_active": active}
    if sid is not None:
        ev["session_id"] = sid
    return ev


class OwnShareBase(RepoTestCase):
    def repo3(self, git=False, skills=("alpha", "bravo", "charlie")):
        repo = self.mk(skills, git=git)
        h.pass_records(repo, names=["review-skill", "charlie"])
        return repo

    def post(self, repo, tool, path, sid="s1", key="file_path", cwd=None, hook=None):
        ev = {"hook_event_name": "PostToolUse", "tool_name": tool, "tool_input": {key: str(path)}, "cwd": str(cwd or repo)}
        if sid is not None:
            ev["session_id"] = sid
        return h.run_hook(repo, ev, hook=hook)

    def skill_file(self, repo, name, rel="SKILL.md"):
        return Path(repo) / h.SKILLS_REL / name / rel

    def rec_dir(self, repo, sid="s1"):
        return Path(repo) / RECORD / ("edits-%s" % sid)

    def entries(self, repo, sid="s1"):
        d = self.rec_dir(repo, sid)
        if not d.is_dir():
            return None
        return sorted(json.dumps(json.loads(p.read_text(encoding="utf-8")), sort_keys=True) for p in d.glob("e-*.json"))

    def put(self, repo, obj_or_text, name, sid="s1"):
        d = self.rec_dir(repo, sid)
        d.mkdir(parents=True, exist_ok=True)
        text = obj_or_text if isinstance(obj_or_text, str) else json.dumps(obj_or_text)
        (d / name).write_text(text, encoding="utf-8", newline="\n")

    def start_and_record(self, repo, names, sid="s1"):
        """SessionStart と PostToolUse を実物で起動して記録を作る（出力は見ない。記録の動きそのものは O の試験が見る。
        今の hook でも S4〜S7 が今の全件の動きを確かめられるように、ここでは出力を assert しない）。"""
        h.run_hook(repo, session_start(sid))
        for n in names:
            self.post(repo, "Edit", self.skill_file(repo, n), sid=sid)

    def assertQuiet(self, r, allow_message=False):
        self.assertEqual(r.code, 0, r)
        self.assertNotEqual(r.data, "__PARSE_ERROR__", r)
        if r.data is not None:
            self.assertNotIn("decision", r.data, r)
            if not allow_message:
                self.fail("出力なしのはず: %r" % (r.data,))

    def assertBlocks(self, r, *names):
        self.assertEqual(r.code, 0, r)
        self.assertIsInstance(r.data, dict, r)
        self.assertEqual(r.data.get("decision"), "block", r)
        for n in names:
            self.assertIn(n, r.data["reason"], r)
        return r.data["reason"]

    def message(self, r):
        self.assertEqual(r.code, 0, r)
        self.assertIsInstance(r.data, dict, r)
        self.assertNotIn("decision", r.data, r)
        self.assertIn("systemMessage", r.data, r)
        return r.data["systemMessage"]

    def blocked_part(self, reason):
        """reason のうち「レビュー記録が無い…」の部分（止めない skill の文の前まで）。"""
        head = reason.split(NOT_STOPPED)[0]
        return head

    def scripts_copy(self, drop=None, fake_gate=None):
        """被試験物の scripts と _shared/scripts を、実物と同じ深さの形で一時ディレクトリに複製する。hook のパスを返す。"""
        src = Path(h.HOOK_SH).parent
        base = self.tmp / "copy" / "skills"
        dst = base / "review-skill" / "scripts"
        shutil.copytree(str(src), str(dst), ignore=shutil.ignore_patterns("__pycache__", "tests"))
        shared = src.parents[1] / "_shared" / "scripts"
        if shared.is_dir():
            shutil.copytree(str(shared), str(base / "_shared" / "scripts"), ignore=shutil.ignore_patterns("__pycache__"))
        if drop:
            (dst / drop).unlink()
        if fake_gate is not None:
            (dst / "skill_review_gate.py").write_text(fake_gate, encoding="utf-8", newline="\n")
        return dst / "hook-skill-review-gate.sh"


class Record(OwnShareBase):
    def test_post_edit_of_skill_file_records_the_skill_name(self):  # O1
        repo = self.repo3()
        self.assertQuiet(h.run_hook(repo, session_start()), allow_message=True)
        self.assertQuiet(self.post(repo, "Edit", self.skill_file(repo, "alpha")))
        files = sorted(p.name for p in self.rec_dir(repo).iterdir())
        self.assertEqual(len(files), 2, files)
        self.assertEqual(files[1], "start.json")
        self.assertRegex(files[0], r"^e-[0-9]+-[0-9]+-[0-9a-f]{8}\.json$")
        self.assertEqual(json.loads((self.rec_dir(repo) / "start.json").read_text(encoding="utf-8")), {"start": True})
        self.assertEqual(self.entries(repo), ['{"names": ["alpha"]}'])

    def test_post_write_and_multiedit_record_skill_names(self):  # O2
        repo = self.repo3()
        h.run_hook(repo, session_start())
        self.assertQuiet(self.post(repo, "Write", self.skill_file(repo, "bravo", "new.md")))
        self.assertQuiet(self.post(repo, "MultiEdit", self.skill_file(repo, "charlie")))
        self.assertEqual(self.entries(repo), ['{"names": ["bravo"]}', '{"names": ["charlie"]}'])

    def test_post_notebook_edit_uses_notebook_path(self):  # O3
        repo = self.repo3()
        h.run_hook(repo, session_start())
        self.assertQuiet(self.post(repo, "NotebookEdit", self.skill_file(repo, "charlie", "n.ipynb"), key="notebook_path"))
        self.assertEqual(self.entries(repo), ['{"names": ["charlie"]}'])

    def test_post_edit_relative_path_uses_cwd(self):  # O4
        repo = self.repo3()
        h.run_hook(repo, session_start())
        self.assertQuiet(self.post(repo, "Edit", ".claude\\skills\\bravo\\a.md", cwd=repo))
        self.assertQuiet(self.post(repo, "Edit", "skills\\charlie\\a.md", cwd=Path(repo) / ".claude"))  # cwd が root の下位
        self.assertEqual(self.entries(repo), ['{"names": ["bravo"]}', '{"names": ["charlie"]}'])

    def test_post_edit_of_global_input_records_all(self):  # O5
        repo = self.repo3()
        h.run_hook(repo, session_start())
        self.assertQuiet(self.post(repo, "Edit", Path(repo) / h.SKILLS_REL / "review-skill" / "criteria" / "x.json"))
        self.assertEqual(self.entries(repo), ['{"all": true}'])

    def test_post_edit_of_history_and_githooks_record_name_or_review_skill(self):  # O6
        repo = self.repo3()
        h.run_hook(repo, session_start())
        self.assertQuiet(self.post(repo, "Write", Path(repo) / h.HISTORY_REL / "bravo" / "x.json"))
        self.assertQuiet(self.post(repo, "Edit", Path(repo) / ".githooks" / "pre-push"))
        self.assertEqual(self.entries(repo), ['{"names": ["bravo"]}', '{"names": ["review-skill"]}'])

    def test_post_edits_outside_skills_record_nothing_and_print_nothing(self):  # O7
        repo = self.repo3()
        h.run_hook(repo, session_start())
        cases = (("README", "Edit", Path(repo) / "README.md", "s1"),
                 ("_shared", "Edit", Path(repo) / h.SKILLS_REL / "_shared" / "x.json", "s1"),
                 ("root の外", "Edit", self.tmp / "other" / ".claude" / "skills" / "alpha" / "x.md", "s1"),
                 ("Read", "Read", self.skill_file(repo, "alpha"), "s1"),
                 ("session_id なし", "Edit", self.skill_file(repo, "alpha"), None))
        for label, tool, path, sid in cases:
            with self.subTest(case=label):
                self.assertQuiet(self.post(repo, tool, path, sid=sid))
        self.assertEqual(self.entries(repo), [])
        self.assertEqual(sorted(p.name for p in (Path(repo) / RECORD).glob("edits-*")), ["edits-s1"])

    def test_post_reports_and_stop_checks_all_when_the_record_cannot_be_written(self):  # O8
        repo = self.repo3()
        h.run_hook(repo, session_start())
        d = self.rec_dir(repo)
        shutil.rmtree(str(d), ignore_errors=True)
        d.parent.mkdir(parents=True, exist_ok=True)
        d.write_text("x", encoding="utf-8")  # 記録のディレクトリと同名のファイル
        msg = self.message(self.post(repo, "Edit", self.skill_file(repo, "alpha")))
        self.assertIn("記録できませんでした", msg)
        reason = self.assertBlocks(h.run_hook(repo, stop()), "alpha", "bravo")
        self.assertNotIn(NOT_STOPPED, reason)

    def test_post_records_fail_and_stop_checks_all_when_own_cannot_be_imported(self):  # O9
        repo = self.repo3()
        hook = self.scripts_copy(drop="skill_review_own.py") if (Path(h.HOOK_SH).parent / "skill_review_own.py").exists() \
            else self.scripts_copy()
        self.assertFalse((hook.parent / "skill_review_own.py").exists())
        msg = self.message(h.run_hook(repo, session_start(), hook=hook))
        self.assertIn("PASS", msg)
        self.assertTrue((self.rec_dir(repo) / "start.json").is_file())
        msg = self.message(self.post(repo, "Edit", self.skill_file(repo, "alpha"), hook=hook))
        self.assertIn("記録できませんでした", msg)
        self.assertIn("ModuleNotFoundError", msg)
        self.assertEqual(self.entries(repo), ['{"fail": "ModuleNotFoundError"}'])
        reason = self.assertBlocks(h.run_hook(repo, stop(), hook=hook), "alpha", "bravo", NO_RECORD)
        self.assertNotIn("内部エラー", reason)

    def test_session_start_starts_the_record_once(self):  # O10
        repo = self.repo3()
        self.assertIn("PASS", self.message(h.run_hook(repo, session_start())))
        self.assertQuiet(self.post(repo, "Edit", self.skill_file(repo, "alpha")))
        self.assertIn("PASS", self.message(h.run_hook(repo, dict(session_start(), source="compact"))))
        self.assertEqual(sorted(p.name for p in self.rec_dir(repo).glob("start*")), ["start.json"])
        self.assertEqual(self.entries(repo), ['{"names": ["alpha"]}'])

    def test_session_start_without_session_id_creates_no_record(self):  # O11
        repo = self.repo3()
        self.assertIn("PASS", self.message(h.run_hook(repo, h.SESSION_START)))
        self.assertEqual(list((Path(repo) / RECORD).glob("edits-*")) if (Path(repo) / RECORD).is_dir() else [], [])

    def test_session_start_reports_when_the_record_cannot_be_started(self):  # O12
        repo = self.repo3()
        p = Path(repo) / RECORD
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="utf-8")  # 記録の置き場と同名のファイル
        msg = self.message(h.run_hook(repo, session_start()))
        self.assertIn("PASS", msg)
        self.assertIn("記録を始められませんでした", msg)

    def test_session_start_reports_record_failure_on_the_unevaluable_path_too(self):  # O13（design ゲート 6 回目の low）
        repo = self.repo3()
        hook = self.scripts_copy(fake_gate="import sys\nsys.stderr.write('internal error')\nsys.exit(3)\n")
        p = Path(repo) / RECORD
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="utf-8")
        msg = self.message(h.run_hook(repo, session_start(), hook=hook))
        self.assertIn("評価不能", msg)
        self.assertIn("記録を始められませんでした", msg)

    def test_session_id_cannot_move_the_record_outside_its_directory(self):  # O14（試験のゲートの指摘）
        repo = self.repo3()
        for sid in ("../../evil", "a/b\\c", "x" * 100, "../.."):
            with self.subTest(sid=sid):
                h.run_hook(repo, session_start(sid))
                self.post(repo, "Edit", self.skill_file(repo, "alpha"), sid=sid)
        tmp = Path(repo) / ".tmp"
        outside = [p for p in tmp.rglob("*") if RECORD not in p.relative_to(repo).as_posix()]
        self.assertEqual(outside, [])
        names = sorted(p.name for p in (Path(repo) / RECORD).glob("edits-*"))
        self.assertEqual(names, sorted({"edits-evil", "edits-abc", "edits-" + "x" * 64}))  # 記号を除き 64 文字まで。全部が記号なら作らない

    def test_post_without_a_path_is_quiet_and_broken_input_records_fail(self):  # O15（試験のゲートの指摘）
        repo = self.repo3()
        h.run_hook(repo, session_start())
        ev = {"hook_event_name": "PostToolUse", "session_id": "s1", "tool_name": "Edit", "tool_input": {}, "cwd": str(repo)}
        self.assertQuiet(h.run_hook(repo, ev))
        self.assertEqual(self.entries(repo), [])
        ev["tool_input"] = ["not", "a", "dict"]
        msg = self.message(h.run_hook(repo, ev))
        self.assertIn("記録できませんでした", msg)
        self.assertEqual(len(self.entries(repo)), 1)
        self.assertIn('"fail"', self.entries(repo)[0])


class Judge(OwnShareBase):
    def test_stop_blocks_only_on_skills_this_session_edited(self):  # S1
        repo = self.repo3()
        self.start_and_record(repo, ["alpha"])
        reason = self.assertBlocks(h.run_hook(repo, stop()), "alpha", NOT_STOPPED, REVIEW_STEP)
        self.assertNotIn("bravo", self.blocked_part(reason))
        self.assertIn("bravo", reason.split(NOT_STOPPED)[1])

    def test_stop_passes_with_notice_when_only_other_sessions_skills_need_review(self):  # S2
        repo = self.repo3()
        self.start_and_record(repo, ["charlie"])
        r = h.run_hook(repo, stop())
        msg = self.message(r)
        self.assertIn("この session が編集していない未レビューの skill（止めません", msg)
        self.assertIn("alpha", msg)
        self.assertIn("bravo", msg)
        state = json.loads((Path(repo) / RECORD / "state-s1.json").read_text(encoding="utf-8"))
        self.assertEqual(state.get("stop_blocks"), 0)

    def test_stop_passes_with_notice_when_the_session_edited_nothing(self):  # S3
        repo = self.repo3()
        self.start_and_record(repo, [])
        msg = self.message(h.run_hook(repo, stop()))
        self.assertIn("この session が編集していない未レビューの skill（止めません", msg)
        self.assertIn("alpha", msg)
        self.assertIn("bravo", msg)

    def test_stop_without_session_id_checks_all_skills(self):  # S4
        repo = self.repo3()
        self.start_and_record(repo, ["charlie"])
        reason = self.assertBlocks(h.run_hook(repo, stop(sid=None)), "alpha", "bravo")
        self.assertNotIn(NOT_STOPPED, reason)

    def test_stop_without_a_record_checks_all_skills(self):  # S5
        repo = self.repo3()
        reason = self.assertBlocks(h.run_hook(repo, stop("s9")), "alpha", "bravo")
        self.assertNotIn(NOT_STOPPED, reason)

    def test_stop_with_post_only_record_dir_checks_all_skills(self):  # S5b
        repo = self.repo3()
        self.post(repo, "Edit", self.skill_file(repo, "charlie"))  # SessionStart なし: start の無い記録のディレクトリ
        self.assertTrue(self.rec_dir(repo).is_dir())  # 前提: ディレクトリはある
        self.assertFalse((self.rec_dir(repo) / "start.json").exists())  # 前提: start は無い
        reason = self.assertBlocks(h.run_hook(repo, stop()), "alpha", "bravo")
        self.assertNotIn(NOT_STOPPED, reason)

    def test_stop_without_post_tool_use_registration_checks_all_skills(self):  # S6
        for n, label in enumerate(("登録なし", "settings.json が読めない")):
            with self.subTest(case=label):
                repo = h.make_repo(self.tmp / ("s6-%d" % n), skills=("alpha", "bravo", "charlie"))
                h.pass_records(repo, names=["review-skill", "charlie"])
                self.start_and_record(repo, ["charlie"])
                if n == 0:
                    h.write_settings(repo, post=False)
                else:
                    (Path(repo) / h.SETTINGS_REL).write_text("{", encoding="utf-8")
                reason = self.assertBlocks(h.run_hook(repo, stop()), "alpha", "bravo")
                self.assertNotIn(NOT_STOPPED, reason)

    def test_stop_with_broken_all_or_fail_record_checks_all_skills(self):  # S7
        for n, bad in enumerate(("{", {"all": True}, {"names": "alpha"}, {"fail": "OSError"})):
            with self.subTest(bad=bad):
                repo = h.make_repo(self.tmp / ("s7-%d" % n), skills=("alpha", "bravo", "charlie"))
                h.pass_records(repo, names=["review-skill", "charlie"])
                self.start_and_record(repo, ["charlie"])
                self.put(repo, bad, "e-0-0-bad.json")
                reason = self.assertBlocks(h.run_hook(repo, stop()), "alpha", "bravo")
                self.assertNotIn(NOT_STOPPED, reason)

    def test_stop_still_blocks_on_ledger_tampering_without_own_skills(self):  # S8
        repo = self.mk(("alpha", "bravo", "charlie", "delta"), git=True)
        h.pass_records(repo, names=["review-skill"])
        h.write_ledger(repo, {"charlie": None})
        h.git_commit_paths(repo, [h.LEDGER_REL], "ledger anchor")
        led = h.read_ledger(repo)
        led["skills"]["delta"] = {"content_hash": h.skill_hash(repo, "delta"), "registered": "2026-10-28", "reason": "後から足した"}
        h.write_json(repo / h.LEDGER_REL, led)
        self.assertEqual(h.run_gate(repo, "--strict").code, 1)
        self.assertEqual(h.run_gate(repo, "--verify-ledger").code, 1)
        self.start_and_record(repo, [])
        reason = self.assertBlocks(h.run_hook(repo, stop()), "delta", NOT_STOPPED)
        tail = reason.split(NOT_STOPPED)[1]
        self.assertIn("alpha", tail)
        self.assertIn("bravo", tail)
        self.assertNotIn("charlie", tail)  # ちょうど alpha と bravo（PASS の charlie・BASELINE_DEBT の delta は入らない）
        self.assertNotIn("delta", tail)
        self.assertNotIn(NO_RECORD, reason)
        self.assertNotIn(REVIEW_STEP, reason)

    def test_stop_matches_names_case_insensitively(self):  # S9
        repo = self.repo3()
        self.start_and_record(repo, [])
        self.put(repo, {"names": ["ALPHA"]}, "e-0-0-up.json")
        reason = self.assertBlocks(h.run_hook(repo, stop()), "alpha", NOT_STOPPED)
        self.assertNotIn("bravo", self.blocked_part(reason))
        self.assertIn("bravo", reason.split(NOT_STOPPED)[1])

    def test_stop_cap_counts_only_own_blocks(self):  # S10
        repo = self.repo3()
        self.start_and_record(repo, ["alpha"])
        self.assertBlocks(h.run_hook(repo, stop()), "alpha")
        self.assertBlocks(h.run_hook(repo, stop(active=True)), "alpha")
        self.assertBlocks(h.run_hook(repo, stop(active=True)), "alpha")
        msg = self.message(h.run_hook(repo, stop(active=True)))
        self.assertIn("alpha", msg)
        self.assertIn(NOT_STOPPED, msg)
        self.assertNotIn("bravo", msg.split(NOT_STOPPED)[0])
        self.assertTrue((Path(repo) / RECORD / "state-s1.json").is_file())

    def test_two_sessions_each_block_on_their_own_skill(self):  # S11
        repo = self.repo3()
        self.start_and_record(repo, ["alpha"], sid="s1")
        self.start_and_record(repo, ["bravo"], sid="s2")
        r1 = self.assertBlocks(h.run_hook(repo, stop("s1")), "alpha")
        self.assertNotIn("bravo", self.blocked_part(r1))
        r2 = self.assertBlocks(h.run_hook(repo, stop("s2")), "bravo")
        self.assertNotIn("alpha", self.blocked_part(r2))

    def test_stop_passes_silently_when_all_reviewed(self):  # S12
        repo = self.repo3()
        h.pass_records(repo)
        self.start_and_record(repo, ["alpha"])
        r = h.run_hook(repo, stop())
        self.assertEqual(r.code, 0, r)
        self.assertTrue(r.data is None or ("decision" not in r.data and "systemMessage" not in r.data), r)

    def test_stop_notice_keeps_the_ledger_timeout_warning(self):  # S13（偽の gate で、strict は速く・台帳の検証は打ち切りより遅く）
        repo = self.repo3()
        fake = ("import sys, time\n"
                "if '--verify-ledger' in sys.argv:\n    time.sleep(90)\n    sys.exit(0)\n"
                "if '--json' in sys.argv:\n"
                "    sys.stdout.write('{\"counts\": {\"PASS\": 1, \"BASELINE_DEBT\": 0, \"NEEDS_REVIEW\": 2}}')\n    sys.exit(0)\n"
                "sys.stdout.write('NEEDS_REVIEW: alpha UNREVIEWED\\nNEEDS_REVIEW: bravo UNREVIEWED\\n')\nsys.exit(1)\n")
        hook = self.scripts_copy(fake_gate=fake)
        self.addCleanup(h.kill_leftovers, str(self.tmp))
        h.run_hook(repo, session_start(), hook=hook)
        env = h.base_env(SKILL_REVIEW_TIMEOUT_SEC="20")  # 起動に数秒かかる負荷でも、strict は間に合い、台帳（90 秒）は間に合わない
        r = h.run_hook(repo, stop(), env=env, hook=hook, timeout=80)
        msg = self.message(r)
        self.assertIn("alpha", msg)
        self.assertIn("bravo", msg)
        self.assertIn("時間切れ", msg)

    def test_stop_with_no_needs_lines_blocks_on_all_even_with_an_own_record(self):  # S14（design ゲート 6 回目の low）
        repo = self.repo3()
        hook = self.scripts_copy(fake_gate="import sys\nif '--verify-ledger' in sys.argv:\n    sys.exit(0)\nsys.exit(1)\n")
        self.put(repo, {"start": True}, "start.json")
        self.put(repo, {"names": ["charlie"]}, "e-0-0-c.json")
        reason = self.assertBlocks(h.run_hook(repo, stop(), hook=hook), "gate の出力を参照", REVIEW_STEP)
        self.assertNotIn(NOT_STOPPED, reason)


if __name__ == "__main__":
    unittest.main()
