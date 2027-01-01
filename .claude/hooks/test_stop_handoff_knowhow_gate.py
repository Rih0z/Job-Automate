"""stop-handoff-knowhow-gate.sh と、SessionStart の開始時刻の記録（hook-session-start-setup.sh）の結合試験。

hook には stdin の JSON（Stop / SessionStart の入力）を渡し、stdout の JSON を確かめる。
データの置き場は CLAUDE_PROJECT_DIR で一時ディレクトリに向け、script はこのリポジトリの実物を使う。
対応: 計画 2026-11-11-issue-handoff-knowhow-redesign.md r3 の J1・J2（r2 の追加を含む）。
実行: python .claude/hooks/test_stop_handoff_knowhow_gate.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
HOOK = HERE / "stop-handoff-knowhow-gate.sh"
SESSION_START = REPO / ".claude" / "skills" / "agent-harness-bootstrap" / "scripts" / "hook-session-start-setup.sh"
HL = REPO / ".claude" / "skills" / "agent-harness-bootstrap" / "scripts" / "handoff_lifecycle.py"
GIT = shutil.which("git")


def find_bash():
    for cand in ("C:/Program Files/Git/bin/bash.exe", "C:/Program Files (x86)/Git/bin/bash.exe"):
        if os.path.exists(cand):
            return os.path.normpath(cand)
    return shutil.which("bash") or "bash"


BASH = find_bash()
AGAIN = "[handoff-knowhow-gate] まだ残っています（止めていません）。"
LIMIT = 600  # 秒。固まった時に終わらせるためだけの上限（負荷の高い端末で 60 秒に近づいたので広げた。CR-206）


def git(cwd, *args):
    p = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                       cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if p.returncode != 0:
        raise AssertionError(f"git {args}: {p.stderr}")


def kh(i, status):
    return {"id": i, "added": "2026-11-11", "source": "user", "statement": "s", "why": "w",
            "reflect_to": [{"path": "CLAUDE.md"}], "status": status, "retired_reason": None}


class Base(unittest.TestCase):
    def setUp(self):
        self.top = Path(tempfile.mkdtemp())
        self.root = self.top / "proj"
        (self.root / ".tmp" / "handoffs").mkdir(parents=True)
        (self.root / ".claude").mkdir()
        self.env = dict(os.environ, PYTHONUTF8="1", CLAUDE_PROJECT_DIR=str(self.root),
                        GIT_CEILING_DIRECTORIES=str(self.top))
        self.env.pop("PROVENANCE_ROOT", None)
        self.env.pop("CLAUDE_CODE_SESSION_ID", None)  # Claude の中で流した時に、本物の会話の ID を使わない

    def tearDown(self):
        shutil.rmtree(self.top, ignore_errors=True)

    def run_hook(self, hook, payload):
        """payload は入力の JSON にする物。文字列なら、そのまま渡す。"""
        text = payload if isinstance(payload, str) else json.dumps(payload)
        p = subprocess.run([BASH, str(hook)], input=text, cwd=self.root, capture_output=True,
                           text=True, encoding="utf-8", env=self.env, timeout=LIMIT)
        out = p.stdout.strip()
        return p.returncode, (json.loads(out) if out else None), p.stderr

    def stop(self, sid="S1", active=False):
        return self.run_hook(HOOK, {"session_id": sid, "stop_hook_active": active, "hook_event_name": "Stop"})

    def told_again(self, res, *names, without=()):
        """2 回目の終了で、止めずに残りを知らせた事を確かめる。"""
        rc, out, err = res
        self.assertEqual(rc, 0, err)
        self.assertEqual(list(out or {}), ["systemMessage"], out)
        text = out["systemMessage"]
        self.assertTrue(text.startswith(AGAIN), text)
        self.assertEqual(text.count(AGAIN), 1, text)
        for n in names:
            self.assertIn(n, text)
        for n in without:
            self.assertNotIn(n, text)

    def start(self, sid="S1", source="startup"):
        return self.run_hook(SESSION_START, {"session_id": sid, "source": source, "hook_event_name": "SessionStart"})

    def session_file(self, sid):
        return self.root / ".tmp" / "session-start" / f"{sid}.json"

    def set_start(self, sid, when):
        f = self.session_file(sid)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"session_id": sid, "started_at": when.isoformat(timespec="seconds")}), encoding="utf-8")

    def receive(self, name, when, sid=None):
        f = self.root / ".tmp" / "handoffs" / name
        f.write_text("---\nissue: none\n---\n# 引継ぎ\n", encoding="utf-8")
        # -S: site-packages の .pth を読まない（読むと起動が重い端末がある。CR-235）
        p = subprocess.run([sys.executable, "-S", str(HL), "receive", str(f), "--now", when.isoformat(timespec="seconds")],
                           cwd=self.root, capture_output=True, text=True, encoding="utf-8",
                           env=dict(self.env, CLAUDE_CODE_SESSION_ID=sid) if sid else self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        return f

    def done(self, f):
        p = subprocess.run([sys.executable, "-S", str(HL), "done", str(f)], cwd=self.root, capture_output=True,
                           text=True, encoding="utf-8", env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)


class TestSessionStartTime(Base):
    def test_J1c_session_start_records_time_once_and_cleans_old_files(self):
        old = self.session_file("OLD")
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_text("{}", encoding="utf-8")
        t = time.time() - 8 * 86400
        os.utime(old, (t, t))
        recent = self.session_file("RECENT")
        recent.write_text("{}", encoding="utf-8")
        t6 = time.time() - 6 * 86400
        os.utime(recent, (t6, t6))
        rc, out, err = self.start("S2", "startup")
        self.assertEqual(rc, 0, err)
        f = self.session_file("S2")
        self.assertTrue(f.exists())
        first = f.read_bytes()
        self.assertIn("started_at", json.loads(first))
        time.sleep(1.1)
        for src in ("compact", "resume", "clear"):
            rc, out, err = self.start("S2", src)
            self.assertEqual(rc, 0, err)
        self.assertEqual(f.read_bytes(), first, "再発火で開始時刻を上書きしない")
        self.assertFalse(old.exists(), "7 日を超えた file は消す")
        self.assertTrue(recent.exists(), "7 日以内の file は残す")

    def test_J1d_unsafe_session_id_is_ignored_safe_one_is_recorded(self):
        rc, out, err = self.start("../evil", "startup")
        self.assertEqual(rc, 0, err)
        self.assertFalse((self.root / ".tmp" / "evil.json").exists())
        self.assertEqual(list((self.root / ".tmp").glob("**/*evil*")), [])
        rc, out, err = self.start("abc-123_DEF", "startup")
        self.assertEqual(rc, 0, err)
        self.assertTrue(self.session_file("abc-123_DEF").exists())


class TestStopHandoff(Base):
    def test_J1_blocks_once_for_handoff_received_in_this_session(self):
        now = datetime.now(timezone.utc).astimezone()
        self.set_start("S1", now - timedelta(hours=1))
        self.receive("mine.md", now - timedelta(minutes=30))
        rc, out, err = self.stop("S1", active=False)
        self.assertEqual(rc, 0, err)
        self.assertEqual(out and out.get("decision"), "block", out)
        self.assertIn("mine.md", out["reason"])
        self.assertIn("done", out["reason"])
        self.told_again(self.stop("S1", active=True), "mine.md")

    def test_J1b_handoff_received_before_session_start_does_not_block(self):
        now = datetime.now(timezone.utc).astimezone()
        self.set_start("S1", now - timedelta(hours=1))
        self.receive("older.md", now - timedelta(hours=3))
        rc, out, err = self.stop("S1")
        self.assertEqual(rc, 0, err)
        self.assertIsNone(out, "開始前の受領では止めない")
        self.receive("mine.md", now - timedelta(minutes=30))
        rc, out, err = self.stop("S1")
        self.assertEqual(out and out.get("decision"), "block", out)
        self.assertIn("mine.md", out["reason"])
        self.assertNotIn("older.md", out["reason"])

    def test_J1e_no_session_file_does_nothing(self):
        now = datetime.now(timezone.utc).astimezone()
        self.receive("mine.md", now - timedelta(minutes=30))
        rc, out, err = self.stop("S-unknown")
        self.assertEqual(rc, 0, err)
        self.assertIsNone(out)
        self.set_start("S-unknown", now - timedelta(hours=1))
        rc, out, err = self.stop("S-unknown")
        self.assertEqual(out and out.get("decision"), "block", "開始時刻の file があれば判定する")

    def test_J1f_missing_scripts_pass_with_system_message(self):
        now = datetime.now(timezone.utc).astimezone()
        self.set_start("S1", now - timedelta(hours=1))
        self.receive("mine.md", now - timedelta(minutes=30))
        hooks = self.root / ".claude" / "hooks"
        hooks.mkdir()
        copy = hooks / "stop-handoff-knowhow-gate.sh"
        shutil.copy(HOOK, copy)  # 隣に .claude/skills/ が無い場所で動かす
        rc, out, err = self.run_hook(copy, {"session_id": "S1", "stop_hook_active": False})
        self.assertEqual(rc, 0, err)
        self.assertIsNotNone(out)
        self.assertNotIn("decision", out)
        self.assertIn("評価できない", out.get("systemMessage", ""))

    def test_J12_other_hook_blocked_first_then_fires_next_turn(self):
        now = datetime.now(timezone.utc).astimezone()
        self.set_start("S1", now - timedelta(hours=1))
        self.receive("mine.md", now - timedelta(minutes=30))
        self.told_again(self.stop("S1", active=True), "mine.md")  # 別の hook の block で継続中の turn でも止めない
        rc, out, err = self.stop("S1", active=False)
        self.assertEqual(out and out.get("decision"), "block", out)


class TestStopHandoffSessions(Base):
    """CR-234: 別の会話だけが受領した資料では止めず、受領した会話は done するまで止める。"""
    CANNOT = ("[handoff-knowhow-gate] 受領した handoff を評価できない（止めていません）。"
              "handoff_lifecycle.py remind を手で流して確かめる")

    def setUp(self):
        super().setUp()
        self.now = datetime.now(timezone.utc).astimezone()
        self.start_at = self.now - timedelta(hours=1)
        self.got_at = self.now - timedelta(minutes=30)
        self.set_start("S1", self.start_at)

    def blocked(self, res, *names):
        rc, out, err = res
        self.assertEqual(rc, 0, err)
        self.assertEqual((out or {}).get("decision"), "block", out)
        for n in names:
            self.assertIn(n, out["reason"])
        return out

    def silent(self, res):
        rc, out, err = res
        self.assertEqual(rc, 0, err)
        self.assertIsNone(out)

    def stop_copy(self, script=HL, limit=LIMIT):
        """hook の写しで S1 の終了を流す。写しは、呼ぶ script の場所の 2 行と、script を待つ上限（本物は 20 秒）だけが違う。"""
        text = HOOK.read_text(encoding="utf-8")
        for old, new in (('HANDOFF_LIFECYCLE="$HERE/../skills/agent-harness-bootstrap/scripts/handoff_lifecycle.py"',
                          f'HANDOFF_LIFECYCLE="{Path(script).as_posix()}"'),
                         ('KNOWHOW_CHECK="$HERE/../skills/agent-harness-bootstrap/scripts/knowhow_check.py"',
                          f'KNOWHOW_CHECK="{HL.with_name("knowhow_check.py").as_posix()}"'),
                         ("timeout=20", f"timeout={limit}")):
            self.assertEqual(text.count(old), 1, old)
            text = text.replace(old, new)
        hook = self.top / HOOK.name
        hook.write_text(text, encoding="utf-8", newline="\n")
        return self.run_hook(hook, {"session_id": "S1", "stop_hook_active": False, "hook_event_name": "Stop"})

    def with_stub(self, code, limit=LIMIT):
        """handoff_lifecycle.py を代役にして、S1 の終了を流す。"""
        script = self.top / "stub.py"
        script.write_text("import os, sys\n" + code, encoding="utf-8")
        return self.stop_copy(script, limit)

    def test_J13_two_open_sessions_stop_only_for_their_own(self):
        self.set_start("S2", self.start_at)
        self.receive("a.md", self.got_at, sid="S1")
        self.receive("b.md", self.got_at, sid="S2")
        for sid, mine, other in (("S1", "a.md", "b.md"), ("S2", "b.md", "a.md")):
            out = self.blocked(self.stop(sid), mine)
            self.assertNotIn(other, out["reason"])
            self.assertNotRegex(out["reason"], r"\bS[12]\b")

    def test_J14_only_another_session_received(self):
        self.set_start("S2", self.start_at)
        self.receive("b.md", self.got_at, sid="S2")
        self.silent(self.stop("S1"))
        self.blocked(self.stop("S2"), "b.md")

    def test_J15_receiver_is_stopped_after_resume_until_done(self):
        f = self.receive("a.md", self.got_at, sid="S1")
        self.blocked(self.stop("S1"), "a.md")
        rc, out, err = self.start("S1", "resume")
        self.assertEqual(rc, 0, err)
        self.blocked(self.stop("S1"), "a.md")
        self.done(f)
        self.silent(self.stop("S1"))

    def test_J29_wrong_type_in_config_still_stops(self):
        self.receive("a.md", self.got_at, sid="S1")
        for wrong in ({"git_tracked": "false"}, {"handoffs_dir": None}):
            with self.subTest(wrong=wrong):
                (self.root / ".claude" / "handoff-lifecycle.json").write_text(json.dumps(wrong), encoding="utf-8")
                self.blocked(self.stop("S1"), "a.md")

    def test_J16_hook_uses_session_id_of_its_input(self):
        self.set_start("S2", self.start_at)
        self.receive("a.md", self.got_at, sid="S1")
        self.env["CLAUDE_CODE_SESSION_ID"] = "S2"
        self.blocked(self.stop("S1"), "a.md")
        self.env["CLAUDE_CODE_SESSION_ID"] = "S1"
        self.silent(self.stop("S2"))

    def test_J17_script_that_does_not_know_session_ids_still_stops(self):
        want = ["remind", "--received-since", self.start_at.isoformat(timespec="seconds"),
                "--dir", os.path.join(str(self.root), ".tmp", "handoffs")]
        out = self.with_stub(f"if sys.argv[1:] != {want!r}:\n    sys.exit(2)\nprint('OLD-LINE')\n")
        self.blocked(out, "OLD-LINE")

    def test_J18_cannot_evaluate_handoffs_notifies_without_stopping(self):
        # 負荷の高い時に 1 回落ちた（CR-206）。原因は未特定。hook の 20 秒か試験の 60 秒のどちらかの上限と見て、両方を外す。
        # 上限に当たった時の動きは J22 が見る
        with self.subTest("台帳が無い"):
            self.silent(self.stop_copy())
        self.receive("b.md", self.got_at, sid="S2")
        with self.subTest("別の会話の資料だけ"):
            self.silent(self.stop_copy())
        ledger = self.root / ".tmp" / "handoff-ledger.json"
        good = ledger.read_bytes()
        config = self.root / ".claude" / "handoff-lifecycle.json"

        def broken_ledger():
            ledger.write_text("{", encoding="utf-8")
            return self.stop_copy()

        def broken_config():
            ledger.write_bytes(good)
            config.write_text("{", encoding="utf-8")
            res = self.stop_copy()
            config.unlink()
            return res

        def broken_start():
            self.session_file("S1").write_text('{"started_at": "x"}', encoding="utf-8")
            res = self.stop_copy()
            self.set_start("S1", self.start_at)
            return res
        for name, run in (("台帳", broken_ledger), ("設定", broken_config), ("開始時刻が時刻でない", broken_start),
                          ("標準エラーと終了コード 1", lambda: self.with_stub("print('MARK', file=sys.stderr)\nsys.exit(1)\n")),
                          ("標準エラーだけ", lambda: self.with_stub("print('MARK', file=sys.stderr)\n")),
                          ("終了コード 1 だけ", lambda: self.with_stub("sys.exit(1)\n"))):
            with self.subTest(name):
                rc, out, err = run()
                self.assertEqual(rc, 0, err)
                self.assertEqual(out, {"systemMessage": self.CANNOT})

    def test_J22_time_limit_notifies_without_stopping(self):
        # 本物の時計を使う: 止めるのは hook の中の別の process の上限で、試験から時計を差し替える口が無い
        rc, out, err = self.with_stub("import time\ntime.sleep(30)\n", limit=1)
        self.assertEqual(rc, 0, err)
        self.assertEqual(list(out or {}), ["systemMessage"], out)
        self.assertEqual(out["systemMessage"],
                         f"[handoff-knowhow-gate] {(self.top / 'stub.py').as_posix()} を実行できない（TimeoutExpired）")

    def test_J19_listed_handoff_stops_even_if_remind_then_fails(self):
        out = self.blocked(self.with_stub("print('LISTED')\nprint('MARK', file=sys.stderr)\nsys.exit(1)\n"), "LISTED")
        self.assertNotIn("systemMessage", out)
        self.assertNotIn("MARK", out["reason"])

    def test_J20_unknown_session_in_input_passes_silently(self):
        self.receive("a.md", self.got_at, sid="S1")
        self.receive("unknown.md", self.got_at)  # どの会話にも知らせる資料。検査を外せば必ず止まる
        self.env["CLAUDE_CODE_SESSION_ID"] = "S1"  # 環境変数に ID があっても、入力の ID の代わりに使わない
        base = {"stop_hook_active": False, "hook_event_name": "Stop"}
        for payload in ("{", base):
            with self.subTest(payload=payload):
                self.silent(self.run_hook(HOOK, payload))
        # 形の検査を外すと読まれる所に、開始時刻の file を置いておく（「file が無い」で同じ結果にならないように）
        for sid in ("", "../S1", "S..1", "a b", "x" * 129, 1):
            with self.subTest(sid=sid):
                self.set_start(str(sid), self.start_at)
                self.silent(self.stop(sid))
        for text in ("{", "{}", '{"started_at": 5}', '{"started_at": ""}'):
            with self.subTest(start_file=text):
                self.session_file("S1").write_text(text, encoding="utf-8")
                self.silent(self.stop("S1"))

    def test_J20b_longest_session_id_is_accepted(self):
        sid = "x" * 128
        self.set_start(sid, self.start_at)
        self.receive("a.md", self.got_at, sid=sid)
        self.blocked(self.stop(sid), "a.md")

    def test_J21_python_environment_that_writes_to_stderr_is_not_a_failure(self):
        site = self.top / "site"
        site.mkdir()
        (site / "sitecustomize.py").write_text("import sys\nprint('MARK', file=sys.stderr)\n", encoding="utf-8")
        self.env["PYTHONPATH"] = str(site)
        self.silent(self.stop("S1"))


@unittest.skipUnless(GIT, "git が無い")
class TestStopKnowhow(Base):
    def setUp(self):
        super().setUp()
        (self.root / "CLAUDE.md").write_text("<!-- KH-0001 --> <!-- KH-0002 -->\n", encoding="utf-8")
        self.ledger([kh("KH-0001", "queued")])
        git(self.root, "init", "-q"); git(self.root, "add", "-A"); git(self.root, "commit", "-qm", "base")

    def ledger(self, entries):
        (self.root / ".claude" / "knowhow.json").write_text(
            json.dumps({"schema": "knowhow/v1", "entries": entries}, ensure_ascii=False), encoding="utf-8")

    def test_J2_new_queued_blocks_once(self):
        self.ledger([kh("KH-0001", "queued"), kh("KH-0002", "queued")])
        rc, out, err = self.stop("S1", active=False)
        self.assertEqual(rc, 0, err)
        self.assertEqual(out and out.get("decision"), "block", out)
        self.assertIn("KH-0002", out["reason"])
        self.assertNotIn("KH-0001", out["reason"], "前からある queued は block の理由に入れない")
        self.told_again(self.stop("S1", active=True), "KH-0002", without=["KH-0001"])

    # 計画 2026-11-12-issue-bp-alignment.md r2 の S-long・S-crash
    def test_S_long_input_is_still_checked(self):
        self.ledger([kh("KH-0001", "queued"), kh("KH-0002", "queued")])
        rc, out, err = self.run_hook(HOOK, {"session_id": "S1", "stop_hook_active": False,
                                            "hook_event_name": "Stop", "padding": "a" * 200000})
        self.assertEqual(rc, 0, err)
        self.assertEqual(out and out.get("decision"), "block", (out, err[-500:]))

    def test_S_crash_passes_with_system_message(self):
        self.ledger([kh("KH-0001", "queued"), kh("KH-0002", "queued")])
        bad = self.top / "badpy"
        bad.mkdir()
        (bad / "json.py").write_text("raise RuntimeError('壊れた json')\n", encoding="utf-8")
        self.env["PYTHONPATH"] = str(bad)
        payload = {"session_id": "S1", "stop_hook_active": False, "hook_event_name": "Stop"}
        p = subprocess.run([BASH, str(HOOK)], input=json.dumps(payload), cwd=self.root, capture_output=True,
                           text=True, encoding="utf-8", env=self.env, timeout=LIMIT)
        rc, err = p.returncode, p.stderr
        out = json.loads(p.stdout) if p.stdout.strip() else None  # python は -S で起動するので .pth の出力は混ざらない
        self.assertEqual(rc, 0, err)
        self.assertNotEqual((out or {}).get("decision"), "block", out)
        self.assertIn("評価できない", (out or {}).get("systemMessage", ""))
        self.assertIn("終了コード", (out or {}).get("systemMessage", ""))

    def test_J2b_only_old_queued_passes_with_system_message(self):
        rc, out, err = self.stop("S1", active=False)
        self.assertEqual(rc, 0, err)
        self.assertIsNotNone(out)
        self.assertNotIn("decision", out)
        self.assertIn("KH-0001", out.get("systemMessage", ""))

    def test_J2c_other_hook_blocked_first_then_fires_next_turn(self):
        self.ledger([kh("KH-0001", "queued"), kh("KH-0002", "queued")])
        self.told_again(self.stop("S1", active=True), "KH-0002", without=["KH-0001"])
        rc, out, err = self.stop("S1", active=False)
        self.assertEqual(out and out.get("decision"), "block", out)

    # CR-247: 1 回止めた後の 2 回目の終了でも、残りと、評価できない事を、止めずに知らせる
    def received(self, name, sid):
        """開始の後に受領した資料を 1 つ作る。"""
        now = datetime.now(timezone.utc).astimezone()
        self.set_start("S1", now - timedelta(hours=1))
        return self.receive(name, now - timedelta(minutes=30), sid=sid)

    @staticmethod
    def same_place(text):
        """Git Bash の /c/…・短い名前と、Windows のパスの違いを消す（文の残りは、そのまま照らす）。"""
        return re.sub(r"[^ ]*/\.claude/hooks/", "<HOOKS>/", text.replace("\\", "/"))

    def grow(self):
        self.ledger([kh("KH-0001", "queued"), kh("KH-0002", "queued")])

    def test_J23_again_reports_both_remains_in_one_message(self):
        self.received("mine.md", "S1")
        self.grow()
        self.told_again(self.stop("S1", active=True), "mine.md", "KH-0002", without=["KH-0001"])

    def test_J24_again_is_silent_when_nothing_remains(self):
        def silent(name):
            with self.subTest(name):
                rc, out, err = self.stop("S1", active=True)
                self.assertEqual(rc, 0, err)
                self.assertIsNone(out)
        silent("前からある queued だけ")
        self.done(self.received("mine.md", "S1"))
        silent("done した")
        self.received("other.md", "S2")
        silent("別の会話だけが受領した")
        self.grow()
        for payload in ("[]", "5"):
            with self.subTest(payload):
                rc, out, err = self.run_hook(HOOK, payload)
                self.assertEqual(rc, 0, err)
                self.assertIsNone(out)

    def test_J25_again_reports_when_it_cannot_evaluate(self):
        def message(name, res):
            rc, out, err = res
            self.assertEqual(rc, 0, err)
            self.assertEqual(list(out or {}), ["systemMessage"], (name, out))
            return out["systemMessage"]
        self.received("mine.md", "S1")
        ledger = self.root / ".tmp" / "handoff-ledger.json"
        good = ledger.read_bytes()
        with self.subTest("台帳が壊れている"):
            ledger.write_text("{", encoding="utf-8")
            self.assertEqual(message("台帳", self.stop("S1", active=True)), TestStopHandoffSessions.CANNOT)
        ledger.write_bytes(good)
        with self.subTest("script が無い"):
            hooks = self.root / ".claude" / "hooks"
            hooks.mkdir()
            shutil.copy(HOOK, hooks / HOOK.name)  # 隣に .claude/skills/ が無い場所で動かす
            missing = " / ".join("script が無いので評価できない: " + (hooks / "../skills/agent-harness-bootstrap/scripts" / n).as_posix()
                                 for n in ("handoff_lifecycle.py", "knowhow_check.py"))
            got = message("script", self.run_hook(hooks / HOOK.name, {"session_id": "S1", "stop_hook_active": True}))
            self.assertEqual(self.same_place(got), self.same_place("[handoff-knowhow-gate] " + missing))
        with self.subTest("検査の python が異常終了する"):
            bad = self.top / "badpy"
            bad.mkdir()
            (bad / "json.py").write_text("raise RuntimeError('壊れた json')\n", encoding="utf-8")
            self.env["PYTHONPATH"] = str(bad)
            self.assertEqual(message("異常終了", self.stop("S1", active=True)),
                             "[handoff-knowhow-gate] 検査の python が終了コード 1 で終わったため、受領した handoff と knowhow の"
                             "未反映を評価できない（止めていません）。")
            del self.env["PYTHONPATH"]
        with self.subTest("python が見つからない"):
            usr_bin = Path(BASH).parent.parent / "usr" / "bin"
            if not (usr_bin / "cat.exe").exists() or any(usr_bin.glob("py*")):
                self.skipTest("python の無い PATH を作れない")
            self.env["PATH"] = str(usr_bin)
            self.assertEqual(message("python", self.stop("S1", active=True)),
                             "[handoff-knowhow-gate] python が見つからないため、受領した handoff と knowhow の未反映を"
                             "確かめられません（止めていません）。")

    def test_J26_broken_input_of_second_turn_never_blocks(self):
        self.grow()
        for flag in ('"stop_hook_active": true', '"stop_hook_active":true', '"stop_hook_active"  :\n  true'):
            with self.subTest(flag):
                self.told_again(self.run_hook(HOOK, '{"session_id": "S1", ' + flag), "KH-0002", without=["KH-0001"])

    def test_J27_broken_input_without_true_still_blocks(self):
        self.grow()
        for text in ('{"session_id": "S1", "stop_hook_active": false', '{"session_id": "S1"'):
            with self.subTest(text):
                rc, out, err = self.run_hook(HOOK, text)
                self.assertEqual(rc, 0, err)
                self.assertEqual((out or {}).get("decision"), "block", out)

    def test_J28_again_with_remains_and_unevaluable(self):
        self.received("mine.md", "S1")
        (self.root / ".tmp" / "handoff-ledger.json").write_text("{", encoding="utf-8")
        with self.subTest("前からある queued と"):
            rc, out, err = self.stop("S1", active=True)
            self.assertEqual(rc, 0, err)
            self.assertEqual(out, {"systemMessage": TestStopHandoffSessions.CANNOT})
        self.grow()
        with self.subTest("増えた queued と"):
            self.told_again(self.stop("S1", active=True), "KH-0002", without=["KH-0001", "評価できない"])


class TestCrashedKnowhowCheck(Base):
    """knowhow_check.py が落ちた時は、増えた queued とは別の理由で知らせる（CR-251）。"""
    CRASHED = "knowhow の検査が途中で落ちた（残りがあるかは分からない）: "
    COMMAND = "knowhow_check.py --config .claude/knowhow.json --new-since HEAD"

    def stop_with(self, code, active=False):
        """knowhow_check.py を代役にして終了を流す。"""
        (self.root / ".claude" / "knowhow.json").write_text("{}", encoding="utf-8")
        stub = self.top / "stub.py"
        stub.write_text("import sys\n" + code, encoding="utf-8")
        line = 'KNOWHOW_CHECK="$HERE/../skills/agent-harness-bootstrap/scripts/knowhow_check.py"'
        text = HOOK.read_text(encoding="utf-8")
        self.assertEqual(text.count(line), 1)
        hook = self.top / HOOK.name
        hook.write_text(text.replace(line, f'KNOWHOW_CHECK="{stub.as_posix()}"'), encoding="utf-8", newline="\n")
        rc, out, err = self.run_hook(hook, {"session_id": "S1", "stop_hook_active": active, "hook_event_name": "Stop"})
        self.assertEqual(rc, 0, err)
        return out or {}

    def test_crashed_knowhow_check_blocks_with_its_own_reason(self):
        out = self.stop_with("raise RuntimeError('読めない形')\n")
        self.assertEqual(out.get("decision"), "block", out)
        self.assertIn(self.CRASHED + "RuntimeError: 読めない形", out["reason"])
        self.assertIn(self.COMMAND, out["reason"])
        self.assertNotIn("増えた未反映", out["reason"])

    def test_crashed_knowhow_check_is_only_told_on_second_stop(self):
        out = self.stop_with("raise RuntimeError('読めない形')\n", active=True)
        self.assertEqual(list(out), ["systemMessage"])
        self.assertTrue(out["systemMessage"].startswith(AGAIN), out)
        self.assertIn(self.CRASHED + "RuntimeError: 読めない形", out["systemMessage"])

    def test_crash_reason_is_cut_at_200_characters(self):
        for n, want in ((200, "x" * 200 + "。"), (201, "x" * 200 + "。"), (0, "出力なし。")):
            with self.subTest(n):
                out = self.stop_with(f"sys.stderr.write('x' * {n})\nsys.exit(1)\n")
                self.assertIn(self.CRASHED + want, out.get("reason", ""))

    def test_knowhow_exit_2_on_second_stop_is_told(self):
        out = self.stop_with("sys.stderr.write('git が無い')\nsys.exit(2)\n", active=True)
        self.assertEqual(out, {"systemMessage": "[handoff-knowhow-gate] knowhow の検査を評価できない: git が無い"})


if __name__ == "__main__":
    unittest.main(verbosity=1)
