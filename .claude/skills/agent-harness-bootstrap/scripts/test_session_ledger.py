"""session_ledger.py の試験（設計: .tmp/plans/2026-11-20-session-ledger-design.md。L01〜L42 と第 5〜8 版の追加）。
lock は OS の lock（第 8 版）。持たれた lock は、lock を取って kill されるまで待つ子プロセス（HOLDER）で作る。

CLI は subprocess で起動し、--root に一時ディレクトリを渡す。L06c〜L06f・L39・L40e・L42 は module を import して
関数を直接呼ぶ（割り込み点 `_replace` の差し替え・CLI の起動時間を含めない計測のため）。
lock の待ち時間は環境変数 SESSION_LEDGER_LOCK_WAIT（秒）で短くする（既定 5 秒。試験の時間を縮めるだけで判定は変えない）。
実行: python .claude/skills/agent-harness-bootstrap/scripts/test_session_ledger.py
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
CLI = HERE / "session_ledger.py"
LD = Path(".tmp") / "session-ledger"

# OS の lock を取り、ready を出して kill されるまで待つ子プロセス（Windows は msvcrt、POSIX は fcntl）
HOLDER = """
import os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT)
if os.name == "nt":
    import msvcrt
    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
else:
    import fcntl
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
print("ready", flush=True)
time.sleep(600)
"""
TRY_LOCK = """
import os, sys
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT)
try:
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    print("free")
except OSError:
    print("held")
"""


def utc(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def now_minus(hours=0, seconds=0):
    return utc(datetime.now(timezone.utc) - timedelta(hours=hours, seconds=seconds))


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        # 後始末は LIFO。lock を持つ子プロセスの kill（hold_lock が後で登録）を、ディレクトリの削除より先に行う
        self.addCleanup(self._td.cleanup)
        self.root = Path(self._td.name).resolve()
        (self.root / ".tmp").mkdir()
        shared = self.root / ".claude" / "skills" / "_shared"
        shared.mkdir(parents=True)
        (shared / "compliance-status.json").write_text(json.dumps(
            {"schema": "compliance-status/v1", "findings": [{"id": "CR-60"}]}), encoding="utf-8")
        (self.root / ".claude" / "knowhow.json").write_text(json.dumps(
            {"schema": "knowhow/v1", "entries": [{"id": "KH-0001"}]}), encoding="utf-8")
        (self.root / "docs").mkdir()
        (self.root / "docs" / "requirements.json").write_text(json.dumps(
            {"schema": "requirements/v1", "requirements": [{"id": "R-001"}]}), encoding="utf-8")


    def run_cli(self, *args, stdin=None, env_extra=None, utf8_env=True):
        env = dict(os.environ, SESSION_LEDGER_LOCK_WAIT="1")
        for k in ("CLAUDE_PROJECT_DIR", "PYTHONUTF8", "PYTHONIOENCODING"):
            env.pop(k, None)
        if utf8_env:
            env["PYTHONUTF8"] = "1"
        if env_extra:
            env.update(env_extra)
        return subprocess.run([sys.executable, str(CLI), *args, "--root", str(self.root)],
                              input=stdin, capture_output=True, text=True, encoding="utf-8", env=env)

    def total_captured(self, sid):
        """台帳の requests と、まだ取り込まれていない spool の件数の和（記録が欠けていないかを見る）。"""
        n = len(self.ledger(sid)["requests"]) if self.ledger_path(sid).exists() else 0
        sd = self.root / LD / f"{sid}.spool"
        return n + (len(list(sd.glob("*.json"))) if sd.exists() else 0)

    def assert_unchanged_after(self, sid, *args, code):
        before = self.ledger_path(sid).read_bytes()
        r = self.run_cli(*args)
        self.assertEqual(r.returncode, code, (args, r.stdout, r.stderr))
        self.assertEqual(self.ledger_path(sid).read_bytes(), before, args)
        return r

    def capture(self, sid, prompt, **kw):
        return self.run_cli("capture", stdin=json.dumps(
            {"session_id": sid, "hook_event_name": "UserPromptSubmit", "prompt": prompt}), **kw)

    def ledger_path(self, sid):
        return self.root / LD / f"{sid}.json"

    def ledger(self, sid):
        return json.loads(self.ledger_path(sid).read_text(encoding="utf-8"))

    def write_ledger(self, sid, requests=(), files=(), ended=False, last_seen=None):
        p = self.ledger_path(sid)
        p.parent.mkdir(parents=True, exist_ok=True)
        t = last_seen or now_minus()
        reqs = []
        for i, r in enumerate(requests, 1):
            st = r if isinstance(r, str) else r[0]
            e = {"id": f"U-{i:03d}", "ts": t, "text": f"指示{i}", "status": st,
                 "ref": None, "reason": None, "evidence": None}
            if st == "satisfied":
                e["evidence"] = "cmd: exit 0"
            if st == "issued":
                e["ref"] = "CR-60"
            reqs.append(e)
        fl = [{"path": f, "registered": t, "status": s, "reason": "r" if s == "keep" else None}
              for f, s in files]
        p.write_text(json.dumps({"schema": "session-ledger/v1", "session_id": sid, "created": t,
                                 "last_seen": t, "ended": ended, "requests": reqs, "files": fl},
                                ensure_ascii=False), encoding="utf-8")
        return p

    def spool(self, sid, text, ts=None):
        d = self.root / LD / f"{sid}.spool"
        d.mkdir(parents=True, exist_ok=True)
        ts = ts or now_minus()
        f = d / f"{ts.replace(':', '')}-1-abcd.json"
        f.write_text(json.dumps({"ts": ts, "text": text}, ensure_ascii=False), encoding="utf-8")
        return f

    def hold_lock(self):
        """`.tmp/session-ledger/.lock` の OS の lock を持つ子プロセスを起こし、ready を待って返す（後始末で kill する）。"""
        lk = self.root / LD / ".lock"
        lk.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen([sys.executable, "-c", HOLDER, str(lk)], stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (proc.kill(), proc.wait()))
        self.assertEqual(proc.stdout.readline().strip(), "ready")
        return proc

    def lock_is_free(self):
        lk = self.root / LD / ".lock"
        r = subprocess.run([sys.executable, "-c", TRY_LOCK, str(lk)], capture_output=True, text=True)
        return r.stdout.strip() == "free"

    def tmpfile(self, rel, body="x"):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
        return p


class CaptureTests(Base):
    def test_L01_capture_creates_ledger_with_verbatim_text(self):
        text = "1 行目\nkakuzituni sakujo\n　全角の空白と \"引用\""
        r = self.capture("s1", text)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = self.ledger("s1")
        self.assertEqual(d["schema"], "session-ledger/v1")
        self.assertEqual(d["requests"][0]["id"], "U-001")
        self.assertEqual(d["requests"][0]["status"], "untriaged")
        self.assertEqual(d["requests"][0]["text"], text)
        self.assertEqual(r.stdout.strip(),
                         "[session-ledger] U-001 を記録: .tmp/session-ledger/s1.json（session s1）")

    def test_L01b_capture_keeps_utf8_without_python_utf8_mode(self):
        # 実際の hook は PYTHONUTF8 を付けずに起動するので、CLI 自身が UTF-8 に固定していることを確かめる
        text = "日本語の指示 — kakuzituni"
        r = self.capture("s1", text, utf8_env=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.ledger("s1")["requests"][0]["text"], text)
        self.assertEqual(r.stdout.strip(),
                         "[session-ledger] U-001 を記録: .tmp/session-ledger/s1.json（session s1）")

    def test_L38_broken_ledger_is_set_aside_by_capture_and_rejected_by_others(self):
        p = self.ledger_path("s1")
        p.parent.mkdir(parents=True)
        p.write_text("{壊れた", encoding="utf-8")
        for args in (("set", "--session", "s1", "U-001", "--status", "no-action", "--reason", "x"),
                     ("close", "--session", "s1"), ("list", "--session", "s1"),
                     ("register", "--session", "s1", ".tmp/a.json")):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 2, args)
            self.assertEqual(p.read_text(encoding="utf-8"), "{壊れた", args)
        r = self.capture("s1", "新しい指示")
        self.assertEqual(r.returncode, 0)
        broken = list(p.parent.glob("s1.json.broken-*"))
        self.assertEqual(len(broken), 1)
        self.assertEqual(broken[0].read_text(encoding="utf-8"), "{壊れた")
        self.assertIn(broken[0].name, r.stdout)
        self.assertNotIn("長い文の全文は", r.stdout)  # 退けた置き場が無い
        self.assertEqual([e["text"] for e in self.ledger("s1")["requests"]], ["新しい指示"])
        self.run_cli("set", "--session", "s1", "U-001", "--status", "no-action", "--reason", "x")
        r = self.run_cli("close", "--session", "s1")
        self.assertEqual(r.returncode, 3)
        self.assertIn(broken[0].name, r.stdout)
        self.assertNotIn("長い文の全文は", r.stdout)

    def test_L02_second_capture_appends_and_sessions_are_separate(self):
        self.capture("s1", "a")
        self.capture("s1", "b")
        self.capture("s2", "c")
        self.assertEqual([e["id"] for e in self.ledger("s1")["requests"]], ["U-001", "U-002"])
        self.assertEqual([e["text"] for e in self.ledger("s2")["requests"]], ["c"])

    def test_L03_unsafe_session_id_writes_nothing(self):
        for sid in ("../x", "", "a b", "a..b"):
            r = self.capture(sid, "p")
            self.assertEqual(r.returncode, 0)
            self.assertEqual(r.stdout, "")
        self.assertFalse((self.root / LD).exists())

    def test_L04_broken_or_promptless_input_writes_nothing(self):
        for raw in ("not json", json.dumps({"session_id": "s1"})):
            r = self.run_cli("capture", stdin=raw)
            self.assertEqual(r.returncode, 0)
            self.assertEqual(r.stdout, "")
        self.assertFalse((self.root / LD).exists())

    def test_L05b_text_of_exactly_20000_chars_is_kept_inline(self):
        text = "い" * 20000
        self.capture("s1", text)
        e = self.ledger("s1")["requests"][0]
        self.assertEqual(e["text"], text)
        self.assertNotIn("full_text", e)

    def test_L05_long_text_keeps_full_text_in_side_file(self):
        text = "あ" * 20001
        self.capture("s1", text)
        e = self.ledger("s1")["requests"][0]
        self.assertEqual(e["text"], "あ" * 2000)
        side = self.root / e["full_text"]
        self.assertEqual(side.read_text(encoding="utf-8"), text)
        self.run_cli("set", "--session", "s1", "U-001", "--status", "no-action", "--reason", "試験")
        r = self.run_cli("close", "--session", "s1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(side.exists())

    def test_L25_capture_over_2000_spools(self):
        self.write_ledger("s1", requests=["no-action"] * 2000)
        r = self.capture("s1", "2001 件目")
        self.assertEqual(r.returncode, 0)
        self.assertTrue(r.stdout.startswith("[session-ledger] 記録を保留"), r.stdout)
        self.assertEqual(len(self.ledger("s1")["requests"]), 2000)
        self.assertEqual(len(list((self.root / LD / "s1.spool").iterdir())), 1)
        self.assertIn("件数の上限", r.stdout)
        self.assertEqual(self.run_cli("close", "--session", "s1").returncode, 3)
        self.assertEqual(len(self.ledger("s1")["requests"]), 2000)

    def test_L25b_capture_that_reaches_2000_is_recorded(self):
        self.write_ledger("s1", requests=["no-action"] * 1999)
        self.assertIn("U-2000 を記録", self.capture("s1", "2000 件目").stdout)
        self.assertEqual(len(self.ledger("s1")["requests"]), 2000)

    def test_L28_capture_after_end_clears_ended(self):
        self.capture("s1", "a")
        self.run_cli("end", "--session", "s1")
        self.assertTrue(self.ledger("s1")["ended"])
        self.capture("s1", "b")
        d = self.ledger("s1")
        self.assertFalse(d["ended"])
        self.assertEqual(d["requests"][1]["id"], "U-002")
        r = self.run_cli("orphans", "--current", "other")
        self.assertNotIn("s1.json", r.stdout)

    def test_L29_spool_without_ledger_is_recovered(self):
        self.spool("s1", "保留の分", ts=now_minus(seconds=10))
        self.capture("s1", "新しい分")
        d = self.ledger("s1")
        self.assertEqual([(e["id"], e["text"]) for e in d["requests"]],
                         [("U-001", "保留の分"), ("U-002", "新しい分")])
        # 取り込んだ spool の file は消える（空のディレクトリが残るかは問わない）
        self.assertEqual(list((self.root / LD / "s1.spool").glob("*.json")), [])


class SetAndFileTests(Base):
    def setUp(self):
        super().setUp()
        self.capture("s1", "a")

    def test_L06_set_requires_evidence_or_reason(self):
        before = self.ledger_path("s1").read_bytes()
        cases = [("--status", "satisfied"), ("--status", "no-action"), ("--status", "foo")]
        for c in cases:
            r = self.run_cli("set", "--session", "s1", "U-001", *c)
            self.assertEqual(r.returncode, 2, c)
        r = self.run_cli("set", "--session", "s1", "U-099", "--status", "no-action", "--reason", "x")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.ledger_path("s1").read_bytes(), before)

    def test_L07_set_checks_ref_exists(self):
        for st, ref in (("issued", "CR-99"), ("knowhow", "KH-9999"), ("requirement", "R-999")):
            self.assert_unchanged_after("s1", "set", "--session", "s1", "U-001", "--status", st, "--ref", ref,
                                        code=3)
        for st, ref in (("issued", "CR-60"), ("knowhow", "KH-0001"), ("requirement", "R-001")):
            r = self.run_cli("set", "--session", "s1", "U-001", "--status", st, "--ref", ref)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(self.ledger("s1")["requests"][0]["ref"], ref)
            self.assertEqual(self.ledger("s1")["requests"][0]["status"], st)

    def test_L37_set_ref_file_broken_json_is_3(self):
        (self.root / ".claude" / "knowhow.json").write_text("{壊れた", encoding="utf-8")
        self.assert_unchanged_after("s1", "set", "--session", "s1", "U-001", "--status", "knowhow",
                                    "--ref", "KH-0001", code=3)

    def test_L08_set_same_value_twice_is_idempotent(self):
        args = ("set", "--session", "s1", "U-001", "--status", "no-action", "--reason", "挨拶")
        self.assertEqual(self.run_cli(*args).returncode, 0)
        a = self.ledger("s1")
        self.assertEqual(self.run_cli(*args).returncode, 0)
        b = self.ledger("s1")
        a.pop("last_seen"), b.pop("last_seen")
        self.assertEqual(a, b)

    def test_L24_satisfied_evidence_without_command_or_location_is_2(self):
        r = self.run_cli("set", "--session", "s1", "U-001", "--status", "satisfied", "--evidence", "done")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.ledger("s1")["requests"][0]["status"], "untriaged")
        r = self.run_cli("set", "--session", "s1", "U-001", "--status", "satisfied",
                         "--evidence", "pytest: 3 passed")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_L26_set_ref_file_missing_is_3(self):
        (self.root / "docs" / "requirements.json").unlink()
        before = self.ledger_path("s1").read_bytes()
        r = self.run_cli("set", "--session", "s1", "U-001", "--status", "requirement", "--ref", "R-001")
        self.assertEqual(r.returncode, 3)
        self.assertEqual(self.ledger_path("s1").read_bytes(), before)

    def test_L09_register_rejects_excluded_and_outside_paths(self):
        outside = Path(self._td.name).parent / "outside-session-ledger-test.txt"
        bad = ["../x", ".tmp/discovery-log.md", ".tmp/handoffs/a.md", ".tmp/session-ledger/x",
               ".tmp/archive/a", ".tmp/handoff-ledger.lock", "docs/x.md"]
        link = self.root / ".tmp" / "link.txt"
        try:
            link.symlink_to(outside)
            bad.append(".tmp/link.txt")
        except (OSError, NotImplementedError):
            pass
        for p in bad:
            r = self.run_cli("register", "--session", "s1", p)
            self.assertEqual(r.returncode, 2, p)
        self.assertEqual(self.ledger("s1")["files"], [])

    def test_L10_register_same_path_twice_is_idempotent(self):
        self.tmpfile(".tmp/a.json")
        for _ in range(2):
            self.assertEqual(self.run_cli("register", "--session", "s1", ".tmp/a.json").returncode, 0)
        self.assertEqual([f["path"] for f in self.ledger("s1")["files"]], [".tmp/a.json"])
        self.assertEqual(self.ledger("s1")["files"][0]["status"], "in-use")

    def test_L11_file_keep_requires_reason_and_unknown_path_is_2(self):
        self.tmpfile(".tmp/a.json")
        self.run_cli("register", "--session", "s1", ".tmp/a.json")
        self.assertEqual(self.run_cli("file", "--session", "s1", ".tmp/a.json", "--status", "keep").returncode, 2)
        self.assertEqual(self.run_cli("file", "--session", "s1", ".tmp/b.json", "--status", "done").returncode, 2)
        self.assertEqual(self.run_cli("file", "--session", "s1", ".tmp/a.json", "--status", "keep",
                                      "--reason", "成果物").returncode, 0)


class CloseTests(Base):
    def test_L12_close_refuses_when_open_requests_or_in_use_files(self):
        self.tmpfile(".tmp/a.json")
        for reqs, files, needle in ((["untriaged"], [], "U-001"), (["in-scope"], [], "U-001"),
                                    (["satisfied"], [(".tmp/a.json", "in-use")], ".tmp/a.json")):
            self.write_ledger("s1", requests=reqs, files=files)
            r = self.run_cli("close", "--session", "s1")
            self.assertEqual(r.returncode, 3)
            self.assertIn(needle, r.stdout)
            self.assertTrue(self.ledger_path("s1").exists())
            self.assertTrue((self.root / ".tmp/a.json").exists())

    def test_L13_close_deletes_done_files_and_ledger_keeps_keep(self):
        a = self.tmpfile(".tmp/a.json")
        b = self.tmpfile(".tmp/b.md")
        self.write_ledger("s1", requests=["satisfied", "issued"],
                          files=[(".tmp/a.json", "done"), (".tmp/b.md", "keep")])
        r = self.run_cli("close", "--session", "s1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(a.exists())
        self.assertTrue(b.exists())
        self.assertFalse(self.ledger_path("s1").exists())

    def test_L14_close_rechecks_paths_before_deleting(self):
        log = self.tmpfile(".tmp/discovery-log.md")
        outside = Path(self._td.name).parent / f"outside-{os.getpid()}.txt"
        outside.write_text("外", encoding="utf-8")
        files = [(".tmp/discovery-log.md", "done"), ("../" + outside.name, "done")]
        try:
            (self.root / ".tmp" / "link.txt").symlink_to(outside)
            files.append((".tmp/link.txt", "done"))
        except (OSError, NotImplementedError):
            pass
        try:
            self.write_ledger("s1", requests=["satisfied"], files=files)
            r = self.run_cli("close", "--session", "s1")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue(log.exists())
            self.assertTrue(outside.exists())
            kept = [l for l in r.stdout.splitlines() if l.startswith("残す:")]
            self.assertEqual(len(kept), len(files), r.stdout)
        finally:
            outside.unlink(missing_ok=True)

    def test_L15_close_skips_file_in_use_by_other_live_session(self):
        a = self.tmpfile(".tmp/a.json")
        self.write_ledger("s1", requests=["satisfied"], files=[(".tmp/a.json", "done")])
        self.write_ledger("s2", requests=["in-scope"], files=[(".tmp/a.json", "in-use")])
        r = self.run_cli("close", "--session", "s1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(a.exists())
        self.assertIn("残す:", r.stdout)

    def test_L16_close_without_ledger_is_idempotent(self):
        r = self.run_cli("close", "--session", "s1")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "close: 台帳なし")

    def test_L18_end_marks_ended_then_closes(self):
        self.write_ledger("s1", requests=["satisfied"])
        self.assertEqual(self.run_cli("end", "--session", "s1").returncode, 0)
        self.assertFalse(self.ledger_path("s1").exists())
        self.write_ledger("s2", requests=["untriaged"])
        self.assertEqual(self.run_cli("end", "--session", "s2").returncode, 0)
        self.assertTrue(self.ledger("s2")["ended"])


class ExcludedRowTests(Base):
    """道具が状態を書く置き場は登録できず、前からある行は台帳を閉じるのを妨げない（CR-154）。"""
    STATE = (".tmp/skill-review-gate/edits-s1/e-1.json", ".tmp/local-propagation/commits-s1.txt",
             ".tmp/push-queue/0123456789ab/a.txt")

    def old_rows(self):
        """除外の 4 か所の in-use と done、.tmp/ の外を指す in-use の行を返す（外の file は .tmp/ の隣に置く）。"""
        rows = []
        for rel in (*self.STATE, ".tmp/handoffs/a.md"):
            for status in ("in-use", "done"):
                path = f"{rel}.{status}"
                self.tmpfile(path)
                rows.append((path, status))
        self.tmpfile("outside.txt")
        return rows + [(".tmp/../outside.txt", "in-use")]

    def assert_files_remain(self, rows):
        for path, _ in rows:
            self.assertTrue((self.root / path).exists(), path)

    def test_register_refuses_tool_state(self):  # E1
        self.write_ledger("s1")
        for rel in self.STATE:
            with self.subTest(path=rel):
                self.tmpfile(rel)
                r = self.assert_unchanged_after("s1", "register", "--session", "s1", rel, code=2)
                self.assertIn("除外", r.stderr)

    def test_close_is_not_blocked_by_rows_that_became_excluded(self):  # E2
        rows = self.old_rows()
        self.write_ledger("s1", requests=["satisfied"], files=rows)
        r = self.run_cli("close", "--session", "s1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        kept = [l for l in r.stdout.splitlines() if l.startswith("残す: ")]
        self.assertEqual(len(kept), len(rows), r.stdout)
        self.assert_files_remain(rows)
        self.assertFalse(self.ledger_path("s1").exists())

    def test_close_still_waits_for_ordinary_in_use_files(self):  # E3（ディレクトリになった行も、ふつうの行として待つ）
        rows = self.old_rows()
        self.tmpfile(".tmp/a.json")
        (self.root / ".tmp" / "d").mkdir()
        self.write_ledger("s1", requests=["satisfied"], files=rows + [(".tmp/a.json", "in-use"), (".tmp/d", "in-use")])
        r = self.run_cli("close", "--session", "s1")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertEqual([l for l in r.stdout.splitlines() if l.startswith("使用中: ")],
                         ["使用中: .tmp/a.json", "使用中: .tmp/d"])
        self.assertTrue(self.ledger_path("s1").exists())

    def test_orphans_close_rows_that_became_excluded(self):  # E4
        rows = self.old_rows()
        self.tmpfile(".tmp/a.json")
        self.write_ledger("s2", requests=["satisfied"], files=rows, ended=True)
        self.write_ledger("s3", requests=["untriaged"], files=rows, ended=True)
        self.write_ledger("s4", requests=["untriaged"], files=rows + [(".tmp/a.json", "in-use")], ended=True)
        r = self.run_cli("orphans", "--current", "s1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.ledger_path("s2").exists())
        line = {n: next((l for l in r.stdout.splitlines() if f"{n}.json" in l), "") for n in ("s3", "s4")}
        self.assertIn("未消化 1 件", line["s3"])
        self.assertNotIn("使用中", line["s3"])
        self.assertIn("（使用中の一時ファイル 1 件）", line["s4"])
        self.assert_files_remain(rows)


class OrphanTests(Base):
    def test_L17_orphans_close_only_ended_or_stale(self):
        self.write_ledger("s1", requests=["untriaged"])
        self.write_ledger("s2", requests=["satisfied"], ended=True)
        self.write_ledger("s3", requests=["untriaged", "in-scope"], last_seen=now_minus(hours=25))
        self.write_ledger("s4", requests=["satisfied"])
        self.write_ledger("s7", requests=["satisfied"], last_seen=now_minus(hours=23))  # 24 時間の手前は生きている
        r = self.run_cli("orphans", "--current", "s1")
        self.assertTrue(self.ledger_path("s7").exists())
        self.assertNotIn("s7.json", r.stdout)
        self.assertEqual(r.returncode, 0)
        self.assertFalse(self.ledger_path("s2").exists())
        self.assertTrue(self.ledger_path("s3").exists())
        self.assertIn("孤児: .tmp/session-ledger/s3.json 未消化 2 件", r.stdout)
        self.assertTrue(self.ledger_path("s4").exists())
        self.assertTrue(self.ledger_path("s1").exists())

    def test_L27_orphans_closes_stale_consumed(self):
        self.write_ledger("s5", requests=["satisfied"], last_seen=now_minus(hours=25))
        self.run_cli("orphans", "--current", "s1")
        self.assertFalse(self.ledger_path("s5").exists())

    def test_L32_orphans_resets_ended_for_current_session(self):
        self.write_ledger("s1", requests=["untriaged"], ended=True)
        r = self.run_cli("orphans", "--current", "s1")
        self.assertFalse(self.ledger("s1")["ended"])
        self.assertNotIn("s1.json", r.stdout)

    def test_L32b_orphans_takes_in_the_left_request_of_the_current_session(self):
        self.write_ledger("s1", requests=["untriaged"], ended=True)
        d = self.root / LD / "s1.spool"
        d.mkdir()
        (d / "7-1-1.raw").write_text(json.dumps({"session_id": "s1", "prompt": "残っていた指示"}), encoding="utf-8")
        r = self.run_cli("orphans", "--current", "s1")
        self.assertFalse(self.ledger("s1")["ended"])
        self.assertEqual([e["text"] for e in self.ledger("s1")["requests"]], ["指示1", "残っていた指示"])
        self.assertEqual(list(d.iterdir()), [])
        self.assertNotIn("s1.json", r.stdout)

    def test_L33_orphans_recovers_spool_without_ledger(self):
        ts = now_minus(seconds=5)
        f = self.spool("s6", "close の後に届いた", ts=ts)
        old = datetime.now().timestamp() - 25 * 3600  # 新しい間は、動いている session かもしれないので触れない（A16）
        os.utime(f, (old, old))
        r = self.run_cli("orphans", "--current", "s1")
        d = self.ledger("s6")
        self.assertEqual([(e["id"], e["status"], e["text"]) for e in d["requests"]],
                         [("U-001", "untriaged", "close の後に届いた")])
        self.assertEqual(d["requests"][0]["ts"], ts)  # 中の ts があれば、更新時刻でなくそれを使う
        self.assertFalse(any((self.root / LD / "s6.spool").glob("*.json")))
        self.assertIn("孤児: .tmp/session-ledger/s6.json 未消化 1 件", r.stdout)


def load_module():
    spec = importlib.util.spec_from_file_location("session_ledger", CLI)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class V5V6Tests(Base):
    """設計 第 5 版・第 6 版の追加（S1・C1〜C4・A1・K1・K2・T4・T5）。"""

    def test_L09b_register_rejects_excluded_directories_themselves(self):
        self.capture("s1", "a")
        for d in (".tmp/handoffs", ".tmp/archive", ".tmp/session-ledger"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        for p in (".tmp/handoffs", ".tmp/archive/", ".tmp/session-ledger", ".tmp", ".tmp/HANDOFFS"):
            r = self.run_cli("register", "--session", "s1", p)
            self.assertEqual(r.returncode, 2, p)
        self.assertEqual(self.ledger("s1")["files"], [])

    def test_L09c_register_rejects_directory(self):
        self.capture("s1", "a")
        (self.root / ".tmp" / "d").mkdir()
        r = self.run_cli("register", "--session", "s1", ".tmp/d")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.ledger("s1")["files"], [])

    def test_L09d_name_prefix_of_excluded_file_is_not_excluded(self):
        self.capture("s1", "a")
        self.tmpfile(".tmp/discovery-log.md.bak-1")
        r = self.run_cli("register", "--session", "s1", ".tmp/discovery-log.md.bak-1")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_L14b_close_never_deletes_excluded_directory_written_into_ledger(self):
        a = self.tmpfile(".tmp/handoffs/a.md")
        self.write_ledger("s1", requests=["satisfied"], files=[(".tmp/handoffs", "done")])
        r = self.run_cli("close", "--session", "s1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(a.exists())
        self.assertEqual(len([l for l in r.stdout.splitlines() if l.startswith("残す:")]), 1, r.stdout)

    def test_L15c_close_never_deletes_directory(self):
        rep = self.tmpfile(".tmp/d/report.md")
        inuse = self.tmpfile(".tmp/d/inuse.json")
        self.write_ledger("s1", requests=["satisfied"], files=[(".tmp/d", "done")])
        self.write_ledger("s2", requests=["in-scope"], files=[(".tmp/d/inuse.json", "in-use")])
        r = self.run_cli("close", "--session", "s1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(rep.exists())
        self.assertTrue(inuse.exists())
        self.assertIn("残す: .tmp/d（ディレクトリは消さない）", r.stdout.splitlines())

    def test_L15b_close_skips_case_variant_of_other_sessions_in_use_file(self):
        a = self.tmpfile(".tmp/a.json")
        if not (self.root / ".tmp" / "A.json").exists():
            self.skipTest("大文字小文字を区別する FS")
        self.write_ledger("s1", requests=["satisfied"], files=[(".tmp/A.json", "done")])
        self.write_ledger("s2", requests=["in-scope"], files=[(".tmp/a.json", "in-use")])
        r = self.run_cli("close", "--session", "s1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(a.exists())
        self.assertIn("残す:", r.stdout)

    def test_L06b_failed_write_keeps_spooled_requests(self):
        self.capture("s1", "a")
        self.tmpfile(".tmp/x.json")
        self.run_cli("register", "--session", "s1", ".tmp/x.json")
        for args in (("set", "--session", "s1", "U-099", "--status", "no-action", "--reason", "x"),
                     ("file", "--session", "s1", ".tmp/none.json", "--status", "done")):
            f = self.spool("s1", "保留の指示")
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 2, args)
            self.assertTrue(f.exists(), args)
            lines = self.run_cli("list", "--session", "s1", "--open").stdout.splitlines()
            self.assertEqual([l for l in lines if l.startswith("(spool)")], ["(spool)\tuntriaged\t-\t保留の指示"], args)
            f.unlink()

    def test_L06c_save_failure_keeps_spool(self):
        self.capture("s1", "a")
        f = self.spool("s1", "保留の指示")
        before = self.ledger_path("s1").read_bytes()
        mod = load_module()

        def fail(src, dst):
            raise PermissionError("試験")
        mod._replace = fail
        from unittest import mock
        with mock.patch.dict(os.environ, {"SESSION_LEDGER_LOCK_WAIT": "1"}):
            store = mod.Store(self.root)
            import argparse
            with self.assertRaises(mod.CliError) as cm:
                mod.cmd_set(store, argparse.Namespace(session="s1", uid="U-001", status="no-action",
                                                      ref=None, evidence=None, reason="x"))
            self.assertEqual(cm.exception.code, 4)
        self.assertTrue(f.exists())
        self.assertEqual(self.ledger_path("s1").read_bytes(), before)

    def test_L18b_end_without_ledger_does_nothing(self):
        r = self.run_cli("end", "--session", "s1")
        self.assertEqual(r.returncode, 0)
        self.assertFalse((self.root / LD).exists())

    def test_L39_capture_spools_within_wait_while_lock_held(self):
        self.capture("s1", "a")
        self.hold_lock()
        mod = load_module()  # CLI の起動時間を含めないよう、テストの process の中から呼ぶ
        import time as _t
        from unittest import mock
        with mock.patch.dict(os.environ, {"SESSION_LEDGER_LOCK_WAIT": "0.5"}):
            t0 = _t.monotonic()
            msg = mod.do_capture(mod.Store(self.root), "s1", "持ち主がいる間の指示")
            took = _t.monotonic() - t0
        self.assertLess(took, 2.0)
        self.assertTrue(msg.startswith("[session-ledger] 記録を保留（lock 待ち）:"), msg)
        self.assertEqual(len(list((self.root / LD / "s1.spool").glob("*.json"))), 1)

    AUTO = "自動の turn（利用者の入力ではない）"

    def test_L40_auto_turns_are_recorded_as_no_action_without_output(self):
        cases = ["<task-notification>\n<task-id>x</task-id>\n</task-notification>",
                 '<agent-message from="x">\n報告\n</agent-message>\n']
        for c in cases:
            r = self.capture("s1", c)
            self.assertEqual(r.returncode, 0)
            self.assertEqual(r.stdout, "", c)
        r = self.capture("s1", "この文の途中に <task-notification> という語がある指示")
        self.assertEqual(r.stdout.strip(),
                         "[session-ledger] U-003 を記録: .tmp/session-ledger/s1.json（session s1）")
        reqs = self.ledger("s1")["requests"]
        self.assertEqual([(e["status"], e["reason"]) for e in reqs[:2]], [("no-action", self.AUTO)] * 2)
        self.assertEqual(reqs[0]["text"], cases[0])
        self.assertEqual(reqs[2]["status"], "untriaged")

    def test_L40b_auto_block_followed_by_user_text_is_untriaged(self):
        cases = ["<task-notification>\n<task-id>x</task-id>\n</task-notification>\nこれも直して",
                 '<agent-message from="x">報告</agent-message> 追加の指示',
                 "<task-notification>\n<task-id>x</task-id>\n"]
        for i, c in enumerate(cases, 1):
            r = self.capture("s1", c)
            self.assertEqual(r.stdout.splitlines()[0],
                             f"[session-ledger] U-{i:03d} を記録: .tmp/session-ledger/s1.json（session s1）", c)
        self.assertEqual([e["status"] for e in self.ledger("s1")["requests"]], ["untriaged"] * 3)

    def test_L40c_multiple_auto_blocks_only_is_no_action(self):
        c = "<task-notification>\n<task-id>x</task-id>\n</task-notification>\n\n<agent-message from=\"y\">r</agent-message>\n"
        r = self.capture("s1", c)
        self.assertEqual(r.stdout, "")
        self.assertEqual(self.ledger("s1")["requests"][0]["status"], "no-action")


class ListReportTests(Base):
    def test_L22_list_and_report_formats(self):
        long = "あ" * 59 + "いう"  # 61 字。先頭 60 字で切る
        self.capture("s1", "一つ目の指示")
        self.capture("s1", "二つ目の指示")
        self.capture("s1", long)
        self.run_cli("set", "--session", "s1", "U-002", "--status", "issued", "--ref", "CR-60")
        self.run_cli("set", "--session", "s1", "U-003", "--status", "satisfied", "--evidence", "test_x: exit 0")
        r = self.run_cli("list", "--session", "s1")
        self.assertEqual(r.stdout.splitlines(),
                         ["U-001\tuntriaged\t-\t一つ目の指示", "U-002\tissued\tCR-60\t二つ目の指示",
                          "U-003\tsatisfied\t-\t" + "あ" * 59 + "い"])
        r = self.run_cli("list", "--session", "s1", "--open")
        self.assertEqual(r.stdout.splitlines(), ["U-001\tuntriaged\t-\t一つ目の指示"])
        r = self.run_cli("report", "--session", "s1")
        self.assertEqual(r.stdout.splitlines(), [
            "| U-id | 原文（先頭 60 字） | 状態 | 参照 | 証跡 |",
            "|---|---|---|---|---|",
            "| U-001 | 一つ目の指示 | untriaged | - | - |",
            "| U-002 | 二つ目の指示 | issued | CR-60 | - |",
            "| U-003 | " + "あ" * 59 + "い" + " | satisfied | - | test_x: exit 0 |",
            "",
            "未消化: 1 件",
        ])

    def test_L30_list_counts_spooled_as_untriaged(self):
        self.write_ledger("s1", requests=["satisfied"])
        self.spool("s1", "保留中の指示")
        self.hold_lock()
        r = self.run_cli("list", "--session", "s1", "--open")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(len(r.stdout.splitlines()), 1)
        self.assertIn("(spool)", r.stdout)
        r = self.run_cli("report", "--session", "s1")
        self.assertEqual(r.stdout.splitlines()[-1], "未消化: 1 件")

    def test_L35_list_and_report_do_not_merge_spool(self):
        # list・report は読むだけ。spool の取り込みは lock を取る書き込み操作（capture・set・register・file・close・end・orphans）が行う
        self.write_ledger("s1", requests=["satisfied"])
        f = self.spool("s1", "保留中の指示")
        before = self.ledger_path("s1").read_bytes()
        r = self.run_cli("list", "--session", "s1", "--open")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("(spool)", r.stdout)
        r = self.run_cli("report", "--session", "s1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "未消化: 1 件")
        self.assertTrue(f.exists())
        self.assertEqual(self.ledger_path("s1").read_bytes(), before)


class LockTests(Base):
    """lock は OS の lock（設計 第 8 版）。stale の判定と奪取は無い（旧 L34 系・L36b は取り下げ）。"""

    def test_L19_concurrent_capture_and_set_lose_nothing(self):
        self.capture("s1", "最初")
        results = []

        def cap(i):
            results.append(self.capture("s1", f"並行 {i}", env_extra={"SESSION_LEDGER_LOCK_WAIT": "30"}).returncode)

        def st(_):
            results.append(self.run_cli("set", "--session", "s1", "U-001", "--status", "no-action",
                                        "--reason", "x", env_extra={"SESSION_LEDGER_LOCK_WAIT": "30"}).returncode)
        ts = [threading.Thread(target=cap, args=(i,)) for i in range(20)] + \
             [threading.Thread(target=st, args=(i,)) for i in range(20)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(results, [0] * 40)
        # 最初の 1 件 + 並行の 20 件。spool に落ちた分も記録として数える（欠けが無いことを見る）
        self.assertEqual(self.total_captured("s1"), 21)

    def test_L20_lock_left_by_killed_process_is_acquired_immediately(self):
        self.capture("s1", "a")  # U-001
        proc = self.hold_lock()
        proc.kill()
        proc.wait()
        r = self.capture("s1", "b", env_extra={"SESSION_LEDGER_LOCK_WAIT": "1"})
        self.assertEqual(r.stdout.splitlines()[0],
                         "[session-ledger] U-002 を記録: .tmp/session-ledger/s1.json（session s1）")

    def test_L21_capture_spools_when_lock_held_and_next_write_merges(self):
        self.capture("s1", "a")
        proc = self.hold_lock()
        r = self.capture("s1", "保留される")
        self.assertEqual(r.returncode, 0)
        self.assertTrue(r.stdout.startswith("[session-ledger] 記録を保留（lock 待ち）:"), r.stdout)
        self.assertEqual(len(r.stdout.splitlines()), 1, r.stdout)  # spool の時は未完の前の指示を出さない
        proc.kill()
        proc.wait()
        self.run_cli("set", "--session", "s1", "U-001", "--status", "no-action", "--reason", "x")
        self.assertEqual([e["text"] for e in self.ledger("s1")["requests"]], ["a", "保留される"])
        self.assertFalse(any((self.root / LD / "s1.spool").glob("*.json")))

    def test_L23_lock_timeout_is_exit_4_for_non_capture(self):
        self.capture("s1", "a")
        before = self.ledger_path("s1").read_bytes()
        self.hold_lock()
        r = self.run_cli("set", "--session", "s1", "U-001", "--status", "no-action", "--reason", "x")
        self.assertEqual(r.returncode, 4)
        self.assertEqual(self.ledger_path("s1").read_bytes(), before)

    def test_L31_concurrent_captures_after_holder_killed_lose_nothing(self):
        self.capture("s1", "a")
        proc = self.hold_lock()
        ts = [threading.Thread(target=self.capture, args=("s1", f"p{i}"),
                               kwargs={"env_extra": {"SESSION_LEDGER_LOCK_WAIT": "30"}}) for i in range(10)]
        for t in ts:
            t.start()
        import time as _t
        _t.sleep(1)
        proc.kill()
        proc.wait()
        for t in ts:
            t.join()
        # 最初の 1 件 + 並行の 10 件
        self.assertEqual(self.total_captured("s1"), 11)

    def test_L36_live_holder_lock_is_never_taken(self):
        self.capture("s1", "a")
        self.hold_lock()
        r = self.capture("s1", "b", env_extra={"SESSION_LEDGER_LOCK_WAIT": "1"})
        self.assertTrue(r.stdout.startswith("[session-ledger] 記録を保留（lock 待ち）:"), r.stdout)
        self.assertFalse(self.lock_is_free())  # 子はまだ lock を持つ

    def test_L43_capture_wait_env_precedence(self):
        self.capture("s1", "a")
        self.hold_lock()
        mod = load_module()
        import time as _t
        from unittest import mock
        for env in ({"SESSION_LEDGER_LOCK_WAIT": "3", "SESSION_LEDGER_CAPTURE_WAIT": "0.3"},
                    {"SESSION_LEDGER_LOCK_WAIT": "0.3"}):
            with mock.patch.dict(os.environ, env):
                if "SESSION_LEDGER_CAPTURE_WAIT" not in env:
                    os.environ.pop("SESSION_LEDGER_CAPTURE_WAIT", None)  # patch.dict が抜けた時に元へ戻す
                t0 = _t.monotonic()
                msg = mod.do_capture(mod.Store(self.root), "s1", "待ちの指示")
                took = _t.monotonic() - t0
            self.assertLess(took, 2.0, env)
            self.assertTrue(msg.startswith("[session-ledger] 記録を保留（lock 待ち）:"), (env, msg))
            name = next((self.root / LD / "s1.spool").iterdir()).name
            stop = json.dumps({"session_id": "s1", "stop_hook_active": False}).encode()
            for args, stdin in ((("capture", "--session", "s1", "--src", name), b""), (("stop",), stop)):
                out = io.StringIO()
                with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(io.StringIO()), \
                        mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin), encoding="utf-8")):
                    if "SESSION_LEDGER_CAPTURE_WAIT" not in env:
                        os.environ.pop("SESSION_LEDGER_CAPTURE_WAIT", None)
                    t0 = _t.monotonic()
                    mod.main(["hook", *args, "--root", str(self.root)])
                    took = _t.monotonic() - t0
                self.assertLess(took, 2.0, (env, args))
                self.assertIn("記録を保留（lock 待ち）", out.getvalue(), (env, args))

    def test_L41_lock_file_is_never_deleted(self):
        self.capture("s1", "a")
        lk = self.root / LD / ".lock"
        self.assertTrue(lk.exists())
        self.run_cli("set", "--session", "s1", "U-001", "--status", "no-action", "--reason", "x")
        self.assertTrue(lk.exists())
        self.run_cli("orphans", "--current", "s2")
        self.assertTrue(lk.exists())
        r = self.run_cli("close", "--session", "s1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(self.ledger_path("s1").exists())
        self.assertTrue(lk.exists())

    def test_L42_lock_file_is_not_a_ledger(self):
        self.capture("s1", "a")
        mod = load_module()
        self.assertEqual(mod.Store(self.root).ledger_ids(), ["s1"])
        r = self.run_cli("orphans", "--current", "s1")
        self.assertNotIn(".lock", r.stdout)


class FailureTests(Base):
    """書き込みの失敗で指示を失わない（設計 第 7・8 版の C1 の残り・T6・T8）。"""

    def _fail_replace(self, mod, times=None):
        calls = {"n": 0}
        real = os.replace

        def rep(src, dst):
            calls["n"] += 1
            if times is None or calls["n"] <= times:
                raise PermissionError("試験")
            real(src, dst)
        mod._replace = rep
        return calls

    def test_L06d_capture_save_failure_spools_the_request(self):
        self.capture("s1", "a")
        before = self.ledger_path("s1").read_bytes()
        mod = load_module()
        self._fail_replace(mod)
        msg = mod.do_capture(mod.Store(self.root), "s1", "失いたくない指示")
        self.assertTrue(re.match(r"\[session-ledger\] 記録を保留（.+）: \.tmp/session-ledger/s1\.spool/", msg), msg)
        items = [json.loads(f.read_text(encoding="utf-8"))["text"]
                 for f in (self.root / LD / "s1.spool").glob("*.json")]
        self.assertEqual(items, ["失いたくない指示"])
        self.assertEqual(self.ledger_path("s1").read_bytes(), before)

    def test_L06e_broken_ledger_backup_failure_spools(self):
        p = self.ledger_path("s1")
        p.parent.mkdir(parents=True)
        p.write_text("{壊れた", encoding="utf-8")
        mod = load_module()
        self._fail_replace(mod)
        msg = mod.do_capture(mod.Store(self.root), "s1", "壊れた台帳の時の指示")
        self.assertTrue(re.match(r"\[session-ledger\] 記録を保留（.+）: \.tmp/session-ledger/s1\.spool/", msg), msg)
        self.assertEqual(len(list((self.root / LD / "s1.spool").glob("*.json"))), 1)
        self.assertEqual(p.read_text(encoding="utf-8"), "{壊れた")

    def test_L06f_replace_retries_transient_permission_error(self):
        self.capture("s1", "a")
        mod = load_module()
        calls = self._fail_replace(mod, times=2)
        import argparse
        rc = mod.cmd_set(mod.Store(self.root), argparse.Namespace(session="s1", uid="U-001", status="no-action",
                                                                  ref=None, evidence=None, reason="再試行"))
        self.assertEqual(rc, 0)
        self.assertEqual(self.ledger("s1")["requests"][0]["reason"], "再試行")
        self.assertGreaterEqual(calls["n"], 3)

    def test_L40d_user_text_between_auto_blocks_is_untriaged(self):
        cases = ["<task-notification>a</task-notification>\nこれも直して\n<task-notification>b</task-notification>",
                 '<agent-message from="x">a</agent-message>\nこれも直して\n<agent-message from="y">b</agent-message>']
        for i, c in enumerate(cases, 1):
            r = self.capture("s1", c)
            self.assertIn(f"U-{i:03d}", r.stdout, c)
        self.assertEqual([e["status"] for e in self.ledger("s1")["requests"]], ["untriaged"] * 2)

    def test_L40e_many_auto_blocks_plus_one_char_is_fast(self):
        mod = load_module()
        text = "<task-notification>n</task-notification>\n" * 200 + "x"
        import time as _t
        t0 = _t.monotonic()
        self.assertFalse(mod.is_auto_turn(text))
        self.assertLess(_t.monotonic() - t0, 1.0)
        self.assertTrue(mod.is_auto_turn("<task-notification>n</task-notification>\n" * 200))


REC = "[session-ledger] U-{:03d} を記録: .tmp/session-ledger/s1.json（session s1）"
TAIL = "。新しい指示で置き換えず、両方を扱う"


class PendingNoticeTests(Base):
    """CR-190 の M1: 新しい指示が届いた時に、まだ終えていない前の指示を知らせる。"""

    def set_intake(self, body):
        (self.root / ".claude" / "request-intake.json").write_text(body, encoding="utf-8")

    def test_L44_capture_lists_open_earlier_requests_in_order(self):
        self.write_ledger("s1", requests=["in-scope", "satisfied", "untriaged"])
        r = self.capture("s1", "新しい指示")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [
            REC.format(4),
            "[session-ledger] まだ終えていない前の指示が 2 件: U-001（in-scope）「指示1」、U-003（untriaged）「指示3」" + TAIL])

    def test_L44b_earlier_requests_are_cut_at_sixty_characters(self):
        self.capture("s1", "あ" * 60)
        self.capture("s1", "い" * 60 + "X")
        line = self.capture("s1", "新しい指示").stdout.splitlines()[1]
        self.assertIn("「" + "あ" * 60 + "」", line)
        self.assertIn("「" + "い" * 60 + "」", line)
        self.assertNotIn("X", line)

    def test_L45_capture_prints_one_line_when_nothing_is_open(self):
        self.assertEqual(self.capture("s1", "最初の指示").stdout.splitlines(), [REC.format(1)])
        self.write_ledger("s1", requests=["satisfied", "issued", "no-action"])
        self.assertEqual(self.capture("s1", "次の指示").stdout.splitlines(), [REC.format(4)])

    def test_L46_capture_lists_at_most_ten(self):
        self.write_ledger("s1", requests=["in-scope"] * 10)
        line = self.capture("s1", "新しい指示").stdout.splitlines()[1]
        self.assertIn("前の指示が 10 件: ", line)
        self.assertIn("U-010（in-scope）「指示10」" + TAIL, line)
        self.assertNotIn("ほか", line)
        self.write_ledger("s1", requests=["in-scope"] * 11)
        line = self.capture("s1", "新しい指示").stdout.splitlines()[1]
        self.assertIn("前の指示が 11 件: U-001（in-scope）", line)
        self.assertIn("U-010（in-scope）「指示10」、ほか 1 件" + TAIL, line)
        self.assertNotIn("U-011", line)

    def test_L47_hook_notice_is_printed_only_when_configured(self):
        def lines():
            self.write_ledger("s1", requests=["in-scope"])
            r = self.capture("s1", "新しい指示")
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout.splitlines()
        base = lines()  # ファイルが無い
        self.assertEqual(len(base), 2)
        for body in ("{}", '{"hook_notice": ""}', '{"hook_notice": 3}', '{"hook_notice": ["x"]}', "[]", "{壊れた"):
            self.set_intake(body)
            self.assertEqual(lines(), base, body)
        (self.root / ".claude" / "request-intake.json").write_bytes(b'{"hook_notice": "\xff"}')
        self.assertEqual(lines(), base, "UTF-8 で読めない")
        self.set_intake(json.dumps({"hook_notice": "独立なら\n先に起票する"}, ensure_ascii=False))
        self.assertEqual(lines(), base + ["[session-ledger] 独立なら 先に起票する"])
        self.set_intake(json.dumps({"hook_notice": "あ" * 200}))
        self.assertEqual(lines()[2], "[session-ledger] " + "あ" * 200)
        self.set_intake(json.dumps({"hook_notice": "あ" * 200 + "い"}))
        self.assertEqual(lines()[2], "[session-ledger] " + "あ" * 200)
        self.write_ledger("s1", requests=["satisfied"])  # 未完が無ければ、設定があっても出さない
        self.assertEqual(self.capture("s1", "新しい指示").stdout.splitlines(), [REC.format(2)])

    def test_L48_cross_session_message_alone_is_an_auto_turn(self):
        msg = '<cross-session-message from="uds:x" from-name="別の session">\n違う。\n</cross-session-message>'
        r = self.capture("s1", msg)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertEqual(self.ledger("s1")["requests"][0]["status"], "no-action")
        for text in (msg + "\nこれも直して", "<cross-session-messages>\nx\n</cross-session-message>"):
            self.capture("s1", text)
            self.assertEqual(self.ledger("s1")["requests"][-1]["status"], "untriaged", text)

    def test_L52_newlines_in_an_earlier_request_do_not_add_lines(self):
        self.capture("s1", "一行目\n[session-ledger] 偽の行\n三行目")
        out = self.capture("s1", "新しい指示").stdout.splitlines()
        self.assertEqual(len(out), 2, out)
        self.assertTrue(out[1].startswith("[session-ledger] まだ終えていない前の指示が 1 件: U-001（untriaged）「一行目"), out)


    def test_L54_a_broken_notice_does_not_lose_the_first_line(self):
        self.write_ledger("s1", requests=["in-scope"])
        self.set_intake('{"hook_notice": "独立\\ud800なら"}')  # 単独のサロゲートは UTF-8 で出せない
        r = self.capture("s1", "新しい指示")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], REC.format(2))
        self.assertEqual(r.stdout.splitlines()[2], "[session-ledger] 独立?なら")
        d = self.ledger("s1")
        d["requests"][0]["text"] = None  # 手で壊した台帳
        (self.root / ".tmp" / "session-ledger" / "s1.json").write_text(json.dumps(d), encoding="utf-8")
        r = self.capture("s1", "その次")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], REC.format(3))
        self.assertIn("前の指示が 2 件: U-001（in-scope）「」、U-002（untriaged）「新しい指示」", r.stdout.splitlines()[1])

    def test_L56_a_lone_surrogate_in_a_request_is_replaced_not_lost(self):
        event = json.dumps({"session_id": "s1", "prompt": "直して\ud800ください 😀"})  # ASCII の JSON で渡す
        want = "直して?ください 😀"
        r = self.run_cli("capture", stdin=event)
        self.assertEqual((r.returncode, r.stdout.splitlines()), (0, [REC.format(1)]), r.stderr)
        self.assertEqual([(q["text"], q["status"]) for q in self.ledger("s1")["requests"]], [(want, "untriaged")])
        self.assertEqual(list((self.root / LD).glob("*.tmp*")), [])
        r = self.run_cli("capture", stdin=json.dumps({"session_id": "s1", "prompt": "あ" * 20000 + "\ud800"}))
        self.assertEqual(r.returncode, 0, r.stderr)
        full = self.ledger("s1")["requests"][1]["full_text"]  # 長い文は別ファイルにも書く
        self.assertEqual((self.root / full).read_text(encoding="utf-8"), "あ" * 20000 + "?")
        self.hold_lock()
        r = self.run_cli("capture", stdin=event, env_extra={"SESSION_LEDGER_CAPTURE_WAIT": "0.2"})
        self.assertEqual(r.returncode, 0, r.stderr)
        spooled = [json.loads(f.read_text(encoding="utf-8"))["text"] for f in (self.root / LD / "s1.spool").glob("*.json")]
        self.assertEqual(spooled, [want])

    def test_L57_a_failed_notice_is_reported_on_stderr(self):
        self.write_ledger("s1", requests=["in-scope"])
        mod, err = load_module(), io.StringIO()
        mod.pending_notice = mock.Mock(side_effect=ValueError("失敗"))
        with contextlib.redirect_stderr(err):
            msg = mod.do_capture(mod.Store(self.root), "s1", "新しい指示")
        self.assertEqual(msg, REC.format(2))
        self.assertEqual(len(err.getvalue().splitlines()), 1, err.getvalue())
        self.assertTrue(err.getvalue().startswith("[session-ledger] "), err.getvalue())

    def test_L55_other_line_separators_do_not_add_lines(self):
        self.set_intake(json.dumps({"hook_notice": "a\u2028b\x85c"}))
        self.capture("s1", "一\u2028二\x85三")
        out = self.capture("s1", "新しい指示").stdout.splitlines()
        self.assertEqual(len(out), 3, out)
        self.assertIn("「一 二 三」", out[1])
        self.assertEqual(out[2], "[session-ledger] a b c")


class PlannedIssueTests(Base):
    """CR-190 の M3: 長期計画の順位が無い課題への振り分けを拒む。"""

    def setUp(self):
        super().setUp()
        self.capture("s1", "a")

    def set_findings(self, *findings):
        (self.root / ".claude" / "skills" / "_shared" / "compliance-status.json").write_text(
            json.dumps({"schema": "compliance-status/v1", "findings": list(findings)}), encoding="utf-8")

    ARGS = ("set", "--session", "s1", "U-001", "--status", "issued", "--ref", "CR-7")

    def test_L49_issued_requires_a_plan_rank_unless_closed(self):
        for status in ("open", "backlog"):
            for rank in (None, 0, -1, True, "3"):
                self.set_findings({"id": "CR-7", "status": status, "plan_rank": rank})
                r = self.assert_unchanged_after("s1", *self.ARGS, code=3)
                self.assertIn("長期計画の順位が無い: CR-7", r.stderr)
            self.set_findings({"id": "CR-7", "status": status}, {"id": "CR-8", "plan_rank": 1})  # キーが無い
            self.assert_unchanged_after("s1", *self.ARGS, code=3)
            self.set_findings({"id": "CR-7", "status": status, "plan_rank": 1})
            self.assertEqual(self.run_cli(*self.ARGS).returncode, 0)
            self.run_cli("set", "--session", "s1", "U-001", "--status", "in-scope")
        for status in ("done", "obsolete", "false-positive"):
            self.set_findings({"id": "CR-7", "status": status, "plan_rank": None})
            r = self.run_cli(*self.ARGS)
            self.assertEqual(r.returncode, 0, (status, r.stderr))

    def test_L50_repo_without_plan_ranks_is_not_checked(self):
        self.set_findings({"id": "CR-7", "status": "open"}, {"id": "CR-8", "status": "done"})
        self.assertEqual(self.run_cli(*self.ARGS).returncode, 0)

    def test_L51_closed_values_match_the_issue_tracker_config(self):
        cfg = next((p / ".claude" / "issue-tracker.json" for p in HERE.parents
                    if (p / ".claude" / "issue-tracker.json").exists()), None)
        if cfg is None:
            self.skipTest("issue-tracker.json が無い環境")
        spec = importlib.util.spec_from_file_location("session_ledger_l51", CLI)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        src = json.loads(cfg.read_text(encoding="utf-8"))["sources"]
        values = next(s["closed_values"] for s in src if s["path"] == mod.REF_SOURCES["issued"][0])
        self.assertEqual(sorted(mod.CLOSED_VALUES), sorted(values))

    def test_L53_report_shows_the_reason_when_there_is_no_evidence(self):
        self.capture("s1", "b")
        self.capture("s1", "c")
        self.run_cli("set", "--session", "s1", "U-001", "--status", "no-action", "--reason", "質問への答え")
        self.run_cli("set", "--session", "s1", "U-002", "--status", "satisfied", "--evidence", "t: exit 0",
                     "--reason", "出ない")
        rows = self.run_cli("report", "--session", "s1").stdout.splitlines()[2:5]
        self.assertEqual([x.split(" | ")[-1] for x in rows], ["質問への答え |", "t: exit 0 |", "- |"])


class SpoolIntakeTests(Base):
    """入口が spool に書いた原文（.raw）を台帳に取り込む動き（CR-61 段 A の設計 A06・A09〜A19・A21）。"""

    # ---------- 部品 ----------

    def raw(self, sid, text, name="7-1-1.raw", hours=0.0, body=None):
        """入口が書く形（hook の入力そのまま）の file を置く。hours は更新からの時間。"""
        d = self.root / LD / f"{sid}.spool"
        d.mkdir(parents=True, exist_ok=True)
        f = d / name
        f.write_bytes(json.dumps({"session_id": sid, "hook_event_name": "UserPromptSubmit", "prompt": text},
                                 ensure_ascii=False).encode("utf-8") if body is None else body)
        at = datetime.now().timestamp() - hours * 3600
        os.utime(f, (at, at))
        return f

    def rel(self, f):
        return f.relative_to(self.root).as_posix()

    def call(self, *argv, stdin=b"", mod=None):
        """module の main を呼び、(終了コード, 標準出力, 標準エラー) を返す。"""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin), encoding="utf-8")), \
                mock.patch.dict(os.environ, {"SESSION_LEDGER_LOCK_WAIT": "0.3"}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = (mod or load_module()).main([*argv, "--root", str(self.root)])
        return rc, out.getvalue().strip(), err.getvalue()

    def take(self, sid, f, mod=None):
        return self.call("hook", "capture", "--session", sid, "--src", f.name, mod=mod)

    def stop(self, sid, mod=None, raw=None):
        """Stop の hook を呼び、(終了コード, 出した JSON か None, 標準エラー) を返す。"""
        ev = json.dumps({"session_id": sid, "stop_hook_active": False, "last_assistant_message": "途中"}).encode()
        rc, out, err = self.call("hook", "stop", stdin=ev if raw is None else raw, mod=mod)
        return rc, json.loads(out) if out else None, err

    def reason(self, sid, mod=None):
        """Stop が止めた理由。止めなければ空の文。"""
        rc, j, err = self.stop(sid, mod)
        self.assertEqual(rc, 0, err)
        return (j or {}).get("reason", "") if (j or {}).get("decision") == "block" else ""

    def rows(self, sid):
        rc, out, err = self.call("list", "--session", sid)
        self.assertEqual(rc, 0, err)
        return [x.split("\t") for x in out.splitlines()]

    def texts(self, sid):
        return [e["text"] for e in self.ledger(sid)["requests"]]

    def spoil_ids(self, sid):
        """手で書き換えた id（U-x）の行がある台帳にする。次の番号を決められないので、新しい指示を足せない。"""
        p = self.write_ledger(sid, requests=["no-action", "no-action"])
        d = self.ledger(sid)
        d["requests"][1]["id"] = "U-x"
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")

    def failing(self, name, only):
        """os の関数を、only が真を返すパスでだけ PermissionError にする。"""
        real = getattr(os, name)

        def f(p, *a, **k):
            if only(Path(p)):
                raise PermissionError("試験")
            return real(p, *a, **k)
        return mock.patch.object(os, name, f)

    # ---------- 取り込み ----------

    def test_A09_failed_intake_keeps_the_raw_file(self):
        def held():
            self.hold_lock()

        def replace_fails():
            self.write_ledger("s1", requests=["no-action"])
            FailureTests._fail_replace(self, self.mod)

        def side_file_fails():
            (self.root / LD / "s1.texts").write_text("通常の file", encoding="utf-8")
            self.raw("s1", "後の短い指示", "8-1-1.raw")

        def disk_is_full():
            real = Path.write_text

            def write(p, *a, **k):
                if ".json.tmp-" in p.name:
                    raise OSError(28, "試験: 容量不足")
                return real(p, *a, **k)
            patch = mock.patch.object(Path, "write_text", write)
            patch.start()
            self.addCleanup(patch.stop)
        cases = [("lock を持たれている", held, "短い指示", "1 件: "), ("台帳を書き換えられない", replace_fails, "短い指示", "1 件: "),
                 ("番号を決められない", lambda: self.spoil_ids("s1"), "短い指示", "1 件: "),
                 ("長い文の別 file を書けない", side_file_fails, "長" * 20001, "2 件: U-001「後の短い指示」、"),
                 ("台帳の一時 file を書けない", disk_is_full, "短い指示", "1 件: ")]
        for label, arrange, text, count in cases:
            with self.subTest(label):
                self.setUp()
                self.mod = load_module()
                f = self.raw("s1", text, hours=1)
                before = f.read_bytes()
                arrange()
                rc, out, err = self.take("s1", f, self.mod)
                self.assertEqual(rc, 0, err)
                self.assertRegex(out, r"\A\[session-ledger\] 記録を保留（.+）: " + re.escape(self.rel(f)) + r"\Z")
                why = self.reason("s1", self.mod)
                self.assertIn(f"振り分けていない指示が {count}(spool)「{text[:60]}」", why)
                self.assertIn(out, why)
                self.assertIn("次の指示か Stop で自動で入るので、入れ直さない", why)
                self.assertNotIn("もう一度 list を見て", why)
                self.assertEqual(f.read_bytes(), before)
                self.assertNotIn("Traceback", err)
                if arrange is side_file_fails:  # 1 件の失敗は、その 1 件を残すだけ
                    self.assertEqual(self.texts("s1"), ["後の短い指示"])

    def test_A09b_lock_wait_is_named_as_the_reason(self):
        f = self.raw("s1", "指示")
        self.hold_lock()
        self.assertEqual(self.take("s1", f)[1], f"[session-ledger] 記録を保留（lock 待ち）: {self.rel(f)}")

    def test_A10_other_commands_go_on_when_one_file_cannot_be_taken(self):
        self.spoil_ids("s1")
        f = self.raw("s1", "取り込めない指示")
        before = f.read_bytes()
        self.write_ledger("s2", requests=["untriaged"], ended=True)
        self.tmpfile(".tmp/a.txt")
        steps = [(("set", "--session", "s1", "U-001", "--status", "no-action", "--reason", "済んだ"), 0),
                 (("register", "--session", "s1", ".tmp/a.txt"), 0),
                 (("file", "--session", "s1", ".tmp/a.txt", "--status", "keep", "--reason", "残す"), 0),
                 (("close", "--session", "s1"), 3), (("end", "--session", "s1"), 0),
                 (("orphans", "--current", "s3"), 0)]
        got = {}
        for args, code in steps:
            rc, out, err = self.call(*args)
            self.assertEqual((args[0], rc), (args[0], code), err)
            self.assertEqual(f.read_bytes(), before, args[0])
            got[args[0]] = out
        d = self.ledger("s1")
        self.assertEqual(d["requests"][0]["reason"], "済んだ")
        self.assertEqual([(x["path"], x["status"], x["reason"]) for x in d["files"]], [(".tmp/a.txt", "keep", "残す")])
        self.assertTrue(d["ended"])
        self.assertIn(self.rel(f), got["close"])
        self.assertIn("孤児: .tmp/session-ledger/s2.json 未消化 1 件", got["orphans"])

    def test_A10b_close_end_and_file_take_in_the_left_request(self):
        self.tmpfile(".tmp/a.txt")
        for command in ("close", "end", "file"):
            for ledger in (True, False):
                with self.subTest(command=command, ledger=ledger):
                    sid = f"{command}-{ledger}"
                    if ledger:
                        self.write_ledger(sid, requests=["no-action"], files=[(".tmp/a.txt", "in-use")] if command == "file" else [])
                    f = self.raw(sid, "残っていた指示")
                    args = [".tmp/a.txt", "--status", "keep", "--reason", "残す"] if command == "file" else []
                    rc, out, err = self.call(command, "--session", sid, *args)
                    if command == "file" and not ledger:  # 登録の無い file は今と同じく 2。指示は残る
                        self.assertEqual(rc, 2, err)
                        self.assertTrue(f.exists() or self.texts(sid) == ["残っていた指示"])
                        continue
                    self.assertEqual(rc, 3 if command == "close" else 0, err)
                    self.assertTrue(self.ledger_path(sid).exists())
                    self.assertEqual([(e["text"], e["status"]) for e in self.ledger(sid)["requests"]][-1],
                                     ("残っていた指示", "untriaged"))
                    self.assertFalse(f.exists())
                    if command == "close":
                        self.assertIn(f"未消化: U-00{2 if ledger else 1}（untriaged）残っていた指示", out)
                    if command == "end":
                        self.assertTrue(self.ledger(sid)["ended"])

    def test_A11_undeletable_file_is_counted_once(self):
        f = self.raw("s1", "消せない file の指示")
        with self.failing("remove", lambda p: p.suffix == ".raw"):
            self.assertEqual(self.take("s1", f)[1],
                             "[session-ledger] U-001 を記録: .tmp/session-ledger/s1.json（session s1）")
            self.assertEqual(self.rows("s1"), [["U-001", "untriaged", "-", "消せない file の指示"]])
            self.assertTrue(self.call("report", "--session", "s1")[1].endswith("未消化: 1 件"))
            self.assertIn("振り分けていない指示が 1 件: U-001「消せない file の指示」", self.reason("s1"))
            self.assertEqual(self.call("set", "--session", "s1", "U-001", "--status", "no-action", "--reason", "r")[0], 0)
            self.assertEqual(self.reason("s1"), "")
            rc, out, _ = self.call("close", "--session", "s1")
            self.assertEqual(rc, 3)
            self.assertIn(f"残った file: {self.rel(f)}", out)  # 台帳に入っている物を「取り込めない」と言わない
            self.assertNotIn("取り込めない", out)
            self.assertIn("close しない: 未消化 0 件・使用中 0 件・残った file 1 件", out)
            self.assertTrue(self.ledger_path("s1").exists())
            other = self.raw("s2", "s2 の消せない指示")
            self.take("s2", other)
            d = self.ledger("s2")
            d["ended"] = True
            self.ledger_path("s2").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            at = datetime.now().timestamp() - 25 * 3600
            os.utime(other, (at, at))
            self.assertIn("孤児: .tmp/session-ledger/s2.json 未消化 1 件", self.call("orphans", "--current", "s1")[1])
        self.assertTrue(f.exists())
        self.assertEqual(self.call("set", "--session", "s1", "U-001", "--status", "no-action", "--reason", "r")[0], 0)
        self.assertFalse(f.exists())
        self.assertEqual(self.texts("s1"), ["消せない file の指示"])

    def test_A12_unreadable_files_stay_and_are_reported(self):
        whole = json.dumps({"session_id": "s1", "prompt": "書き終わった指示"}).encode()
        cut = json.dumps({"session_id": "s1", "prompt": "途中で切れた"}, ensure_ascii=False).encode()
        cut = cut[:cut.index("切".encode()) + 1]  # 日本語の 1 文字の途中で切れた形
        bad = [self.raw("s1", "", "1-1-1.raw", hours=4, body=whole[:30]),
               self.raw("s1", "", "5-1-1.raw", hours=3, body=cut),
               self.raw("s1", "", "3-1-1.raw", hours=2, body=b'{"session_id":"s1"}'),
               self.raw("s1", "", "2-1-1.raw", hours=1, body=b"")]
        good = self.raw("s1", "正しい指示", "4-1-1.raw")
        before = [f.read_bytes() for f in bad]
        out = self.take("s1", good)[1]
        self.assertIn("U-001 を記録", out)
        held = [x for x in out.splitlines() if "記録を保留" in x]
        self.assertEqual(len(held), 1)  # 残りが何件でも 1 行。パスは一番新しい file
        self.assertRegex(held[0], r"\A\[session-ledger\] 記録を保留（.+）: " + re.escape(self.rel(bad[-1])) + r" ほか 3 件\Z")
        listed = self.rows("s1")
        self.assertEqual(listed[0], ["U-001", "untriaged", "-", "正しい指示"])
        self.assertCountEqual([r[3] for r in listed[1:]], [f"取り込めない file {self.rel(f)}" for f in bad])
        why, closed = self.reason("s1"), self.call("close", "--session", "s1")
        self.assertEqual(closed[0], 3)
        for f in bad:
            self.assertIn(self.rel(f), closed[1])
        self.assertIn("取り込めない file", why)
        self.assertEqual([f.read_bytes() for f in bad], before)
        bad[0].write_bytes(whole)
        self.call("set", "--session", "s1", "U-001", "--status", "no-action", "--reason", "r")
        self.assertEqual(self.texts("s1"), ["正しい指示", "書き終わった指示"])
        self.assertFalse(bad[0].exists())

    def test_A12c_files_without_a_text_are_not_taken_in(self):
        for ext, key in ((".raw", "prompt"), (".json", "text")):
            bodies = [{}, {key: None}, {key: 5}, {key: ["文"]}, {key: {"a": 1}}, ["文"], "文", 5, None]
            for i, body in enumerate(bodies):
                with self.subTest(ext=ext, body=body):
                    sid = f"s{ext[1:]}{i}"
                    f = self.raw(sid, "", "7-1-1" + ext, body=json.dumps(body, ensure_ascii=False).encode("utf-8"))
                    before = f.read_bytes()
                    rc, out, err = self.take(sid, f)
                    self.assertEqual(rc, 0, err)
                    self.assertRegex(out, r"\A\[session-ledger\] 記録を保留（.+）: " + re.escape(self.rel(f)) + r"\Z")
                    self.assertEqual(self.rows(sid), [["(spool)", "untriaged", "-", f"取り込めない file {self.rel(f)}"]])
                    self.assertIn(self.rel(f), self.reason(sid))
                    self.assertEqual(f.read_bytes(), before)

    def test_A12d_empty_prompt_is_a_text(self):
        f = self.raw("s1", "")
        self.assertIn("U-001 を記録", self.take("s1", f)[1])
        self.assertEqual(self.texts("s1"), [""])
        self.assertFalse(f.exists())

    def test_A12e_spooled_json_without_ts_uses_the_file_time(self):
        f = self.raw("s1", "", "7-1-1.json", body=json.dumps({"text": "ts の無い指示"}, ensure_ascii=False).encode("utf-8"))
        os.utime(f, (1_700_000_000, 1_700_000_000))
        self.take("s1", f)
        self.assertTrue(self.ledger_path("s1").exists())
        self.assertEqual([(e["text"], e["ts"]) for e in self.ledger("s1")["requests"]],
                         [("ts の無い指示", "2023-11-14T22:13:20Z")])

    def test_A12b_file_that_is_listed_but_cannot_be_opened_is_reported(self):
        f = self.raw("s1", "開けない指示")
        real_stat, real_read = Path.stat, Path.read_bytes

        def stat(p, **k):
            if p.name == f.name:
                raise FileNotFoundError("試験")
            return real_stat(p, **k)

        def read(p):
            if p.name == f.name:
                raise FileNotFoundError("試験")
            return real_read(p)
        with mock.patch.object(Path, "stat", stat), mock.patch.object(Path, "read_bytes", read):
            self.assertRegex(self.take("s1", f)[1], r"^\[session-ledger\] 記録を保留（.+）: " + re.escape(self.rel(f)))
            self.assertEqual(self.rows("s1"), [["(spool)", "untriaged", "-", f"取り込めない file {self.rel(f)}"]])
            self.assertIn(self.rel(f), self.reason("s1"))
        self.assertTrue(f.exists())

    def test_A13_intake_between_two_reads_is_seen(self):
        self.hold_lock()  # Stop が自分で取り込まず、読むだけになる場
        for command in ("list", "report", "stop", "capture"):
            with self.subTest(command):
                self.write_ledger("s1")
                f = self.raw("s1", "間に取り込まれた指示")
                mod = load_module()
                state = {"done": False}

                def intake_after(real):
                    """spool か台帳の最初の読み取りの直後に、別の process が取り込んだ形にする。"""
                    def read(store, *a):
                        got = real(store, *a)
                        if not state["done"]:
                            state["done"] = True
                            self.write_ledger("s1", requests=["untriaged"])
                            d = self.ledger("s1")
                            d["requests"][0].update(text="間に取り込まれた指示", src=f.name)
                            self.ledger_path("s1").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
                            f.unlink()
                        return got
                    return read
                mod.Store.load = intake_after(mod.Store.load)
                mod.Store.spool_items = intake_after(mod.Store.spool_items)
                if command == "capture":
                    out = self.take("s1", f, mod)[1]
                    self.assertTrue(state["done"])
                    self.assertEqual(out, "[session-ledger] U-001 を記録: .tmp/session-ledger/s1.json（session s1）")
                    continue
                out = self.reason("s1", mod) if command == "stop" else self.call(command, "--session", "s1", mod=mod)[1]
                self.assertTrue(state["done"])
                self.assertEqual(out.count("間に取り込まれた指示"), 1, out)
                self.assertIn("U-001", out)
                self.assertNotIn("(spool)", out)

    def test_A13b_ledger_is_read_again_inside_the_lock(self):
        for command in ("capture", "stop"):
            with self.subTest(command):
                self.write_ledger("s1")
                other = self.raw("s1", "別の処理が先に保存した指示", "6-1-1.raw", hours=1)
                mine = self.raw("s1", "今の指示")
                mod = load_module()
                real, state = mod.Lock.acquire, {"done": False}

                def acquire(lock):
                    """lock を取る直前に、別の process が 1 件を保存して spool の file を消した形にする。"""
                    if not state["done"]:
                        state["done"] = True
                        self.write_ledger("s1", requests=["untriaged"])
                        d = self.ledger("s1")
                        d["requests"][0].update(text="別の処理が先に保存した指示", src=other.name)
                        self.ledger_path("s1").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
                        other.unlink()
                    return real(lock)
                mod.Lock.acquire = acquire
                self.take("s1", mine, mod) if command == "capture" else self.reason("s1", mod)
                self.assertTrue(state["done"])
                self.assertEqual([(e["id"], e["text"]) for e in self.ledger("s1")["requests"]],
                                 [("U-001", "別の処理が先に保存した指示"), ("U-002", "今の指示")])
                self.assertFalse(mine.exists())

    # ---------- 先に取り込まれた指示・ほかの session ----------

    def test_A14b_number_is_reported_when_another_command_took_it_first(self):
        f = self.raw("s1", "先に取り込まれた指示", hours=1)
        self.raw("s1", "後から届いた指示", "8-1-1.raw")
        self.tmpfile(".tmp/a.txt")
        self.call("register", "--session", "s1", ".tmp/a.txt")
        self.assertEqual(self.texts("s1"), ["先に取り込まれた指示", "後から届いた指示"])
        self.assertFalse(f.exists())
        d = self.ledger("s1")
        d["ended"] = True
        self.ledger_path("s1").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        said = "[session-ledger] U-001 を記録: .tmp/session-ledger/s1.json（session s1）"
        rc, out, err = self.take("s1", f)
        self.assertEqual((rc, out.splitlines()[:1]), (0, [said]), err)
        self.assertFalse(self.ledger("s1")["ended"])
        self.hold_lock()
        rc, out, err = self.take("s1", f)
        self.assertEqual((rc, out.splitlines()[:1]), (0, [said]), err)

    def test_A14c_nothing_is_made_when_the_ledger_was_closed(self):
        (self.root / LD).mkdir(parents=True)
        self.assertEqual(self.take("s1", Path("7-1-1.raw"))[:2], (0, ""))
        self.assertFalse(self.ledger_path("s1").exists())

    def test_A15_other_sessions_are_untouched(self):
        mine, other = self.raw("s1", "s1 の指示"), self.raw("s2", "s2 の指示")
        before = other.read_bytes()
        self.take("s1", mine)
        self.assertIn("U-001「s1 の指示」", self.reason("s1"))
        self.assertEqual(self.texts("s1"), ["s1 の指示"])
        self.assertEqual(other.read_bytes(), before)
        self.assertFalse(self.ledger_path("s2").exists())

    # ---------- 孤児と close ----------

    def test_A16_orphans_leave_a_session_with_a_recent_request(self):
        minute = 1 / 60
        kept = {}
        for kind in ("none", "stale", "ended", "unreadable"):
            for age, hours in (("new", 24 - minute), ("old", 24 + minute)):
                sid = f"{kind}-{age}"
                f = self.raw(sid, f"{sid} の指示", hours=hours, body=b"{" if kind == "unreadable" else None)
                if kind != "none":
                    self.write_ledger(sid, requests=["no-action"], ended=kind != "stale", last_seen=now_minus(hours=72))
                p = self.ledger_path(sid)
                files = [f] + ([self.raw(sid, "3 日前の指示", "6-1-1.raw", hours=72)] if age == "new" else [])
                kept[sid] = (files, [x.read_bytes() for x in files], p.read_bytes() if p.exists() else None)
        rc, out, err = self.call("orphans", "--current", "now")
        self.assertEqual(rc, 0, err)
        for sid, (files, bodies, ledger) in kept.items():
            with self.subTest(sid):
                p = self.ledger_path(sid)
                if sid.endswith("-new"):
                    self.assertNotIn(f"/{sid}.json", out)
                    self.assertEqual([x.read_bytes() for x in files], bodies)
                    self.assertEqual(p.read_bytes() if p.exists() else None, ledger)
                else:
                    self.assertIn(f"孤児: .tmp/session-ledger/{sid}.json 未消化 1 件", out)
                    self.assertEqual(files[0].exists(), sid.startswith("unreadable"))

    def test_A17_close_keeps_a_file_that_arrives_late(self):
        self.write_ledger("s1", requests=["no-action"])
        (self.root / LD / "s1.spool").mkdir()
        late = []

        def arrive_before(real):
            def remove(p, *a, **k):
                if Path(p).name == "s1.spool" and not late:
                    late.append(self.raw("s1", "閉じる間に届いた指示"))
                return real(p, *a, **k)
            return remove
        import shutil
        with mock.patch.object(os, "rmdir", arrive_before(os.rmdir)), \
                mock.patch.object(shutil, "rmtree", arrive_before(shutil.rmtree)):
            self.call("close", "--session", "s1")
        self.assertEqual(len(late), 1)
        self.assertTrue(late[0].exists())
        self.assertEqual(json.loads(late[0].read_bytes())["prompt"], "閉じる間に届いた指示")

    def test_A13c_request_that_arrives_after_the_intake_is_not_called_unreadable(self):
        f = self.raw("s1", "先の指示")
        mod = load_module()
        real = mod.Store.commit
        late = iter(("8-1-1.raw", "8-2-2.raw"))

        def commit(store, *a, **k):
            real(store, *a, **k)
            self.raw("s1", "直後に届いた指示", next(late))
        mod.Store.commit = commit
        out = self.take("s1", f, mod)[1]
        self.assertIn("U-001 を記録", out)
        self.assertIn("記録を保留（取り込み待ち）: .tmp/session-ledger/s1.spool/8-1-1.raw", out)
        self.raw("s1", "", "9-1-1.raw", hours=1, body=b"{")  # 前からある壊れた file が、添えるパスの理由にならない
        out = self.take("s1", self.raw("s1", "三つ目の指示", "7-2-2.raw"), mod)[1]
        self.assertIn("記録を保留（取り込み待ち）: .tmp/session-ledger/s1.spool/8-2-2.raw ほか 1 件", out)

    def test_A09d_failed_reread_is_left_to_the_hook(self):
        f = self.raw("s1", "読み直せない指示")
        mod = load_module()
        with mock.patch.object(mod, "read_view", side_effect=OSError(13, "試験: 読めない")):
            rc, out, _ = self.call("hook", "capture", "--session", "s1", "--src", f.name, mod=mod)
        self.assertEqual((rc, out), (1, ""))  # 0 以外なら、入口が「記録を保留」と原文の場所を出す

    def test_A16b_orphans_survive_a_ledger_that_becomes_unreadable(self):
        self.write_ledger("old", requests=["untriaged"], ended=True, last_seen=now_minus(hours=72))
        mod = load_module()
        real = mod._close

        def close(*a, **k):
            rc = real(*a, **k)
            mod.Store.load = mock.Mock(side_effect=mod.CliError(2, "試験: 読めない"))
            return rc
        mod._close = close
        rc, out, err = self.call("orphans", "--current", "now", mod=mod)
        self.assertEqual(rc, 0, err)
        self.assertIn("孤児: .tmp/session-ledger/old.json", out)

    # ---------- 標準入力の形・自動の turn・壊れた台帳 ----------

    def test_A06c_stdin_capture_reports_when_the_spool_cannot_be_written(self):
        (self.root / LD).write_text("通常の file", encoding="utf-8")
        ev = json.dumps({"session_id": "s1", "prompt": "書けない指示"}, ensure_ascii=False).encode("utf-8")
        for args in (("capture",), ("hook", "capture")):
            with self.subTest(args):
                rc, out, _ = self.call(*args, stdin=ev)
                self.assertEqual(rc, 0)
                self.assertRegex(out, r"\A\[session-ledger\] 記録できなかった: .*session-ledger.* に書けない（\w+）\Z")

    def test_A18b_stdin_form_of_the_old_hook_still_records(self):
        ev = json.dumps({"session_id": "s1", "prompt": "古い入口からの指示"}, ensure_ascii=False).encode("utf-8")
        self.assertEqual(self.call("hook", "capture", stdin=ev)[:2],
                         (0, "[session-ledger] U-001 を記録: .tmp/session-ledger/s1.json（session s1）"))
        self.assertEqual(self.texts("s1"), ["古い入口からの指示"])
        self.assertRegex(str(self.ledger("s1")["requests"][0].get("src")), r"\.json\Z")  # 先に spool に書いた物を取り込む
        self.assertEqual(list((self.root / LD / "s1.spool").glob("*")), [])

    def test_A19_auto_turn_is_recorded_quietly(self):
        self.write_ledger("s1", requests=["in-scope"])
        f = self.raw("s1", "<task-notification>終わった</task-notification>")
        self.assertEqual(self.take("s1", f)[:2], (0, ""))
        self.assertEqual([e["status"] for e in self.ledger("s1")["requests"]], ["in-scope", "no-action"])
        rc, j, err = self.stop("s1")
        self.assertEqual((rc, "decision" in j), (0, False), err)

    def broken_ledger(self):
        p = self.ledger_path("s1")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{壊れた", encoding="utf-8")
        return p

    def test_A21_stop_takes_in_with_a_broken_ledger(self):
        p = self.broken_ledger()
        self.raw("s1", "壊れた台帳の時の指示")
        self.assertIn("振り分けていない指示が 2 件: U-001「壊れた台帳の時の指示」、(spool)「", self.reason("s1"))
        self.assertEqual([x.read_text(encoding="utf-8") for x in p.parent.glob("s1.json.broken-*")], ["{壊れた"])

    def test_A21b_stop_lets_pass_a_broken_ledger_without_a_raw_file(self):
        p = self.broken_ledger()
        rc, j, err = self.stop("s1")
        self.assertEqual((rc, "decision" in j), (0, False), err)
        self.assertIn("台帳が壊れている", j["systemMessage"])
        self.assertEqual(p.read_text(encoding="utf-8"), "{壊れた")

    def test_A21c_stop_blocks_when_a_broken_ledger_cannot_be_set_aside(self):
        p, f, mod = self.broken_ledger(), self.raw("s1", "退けられない時の指示"), load_module()
        FailureTests._fail_replace(self, mod)
        why = self.reason("s1", mod)
        self.assertIn("(spool)「退けられない時の指示」", why)
        self.assertRegex(why, r"記録を保留（.+）: " + re.escape(self.rel(f)))
        self.assertTrue(f.exists())
        self.assertEqual(p.read_text(encoding="utf-8"), "{壊れた")

    def test_A21d_stop_that_cannot_judge_does_not_touch_the_raw_file(self):
        f = self.raw("s1", "残る指示")
        before = f.read_bytes()
        self.assertEqual(self.stop("s1", raw=b"{")[:2], (0, None))
        self.assertEqual(f.read_bytes(), before)
        p = self.write_ledger("s1")
        d = self.ledger("s1")
        d["requests"] = ["行が object でない"]
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        r = self.run_cli("hook", "stop", stdin=json.dumps({"session_id": "s1", "stop_hook_active": False}))
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("decision", r.stdout)
        self.assertEqual(f.read_bytes(), before)

    # ---------- 壊れた台帳を退ける時（段 B の設計 B01〜B10）----------

    AT = datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
    HINT = "もう一度 list を見て"

    def long_then_break(self, sid, mark, name, body="{壊れた"):
        """U-001 が長い文の台帳を作ってから、台帳を壊す。全文を返す。"""
        text = mark + "長" * 20000
        self.take(sid, self.raw(sid, text, name))
        self.ledger_path(sid).write_text(body, encoding="utf-8")
        return text

    def aside(self, sid, kind):
        return sorted((self.root / LD).glob(f"{sid}.{kind}.broken-*"))

    def full(self, d):
        return (d / "U-001.txt").read_text(encoding="utf-8")

    def full_at(self, sid):
        return f"（長い文の全文は {LD.as_posix()}/{sid}.texts.broken-*/）"

    def refuse(self, mod, name):
        """名前を変える所を、元の名前が name の物だけ失敗させる。戻り値を空にすると失敗しなくなる。"""
        names, real = [name], os.replace

        def rep(src, dst):
            if Path(src).name in names:
                raise PermissionError("試験")
            real(src, dst)
        mod._replace = rep
        return names

    def test_B01_full_text_of_the_set_aside_ledger_is_not_overwritten(self):
        old = self.long_then_break("s1", "前", "7-1-1.raw")
        new = "新" + "長" * 20000
        self.take("s1", self.raw("s1", new, "7-2-2.raw"))
        self.assertEqual([self.full(d) for d in self.aside("s1", "texts")], [old])
        self.assertEqual(self.full(self.root / LD / "s1.texts"), new)
        self.assertEqual(self.ledger("s1")["requests"][0]["full_text"], f"{LD.as_posix()}/s1.texts/U-001.txt")

    def test_B02_close_is_refused_while_the_set_aside_ledger_remains(self):
        old = self.long_then_break("s1", "前", "7-1-1.raw")
        self.take("s1", self.raw("s1", "次の指示", "7-2-2.raw"))
        self.call("set", "--session", "s1", "U-001", "--status", "no-action", "--reason", "r")
        rc, out, err = self.call("close", "--session", "s1")
        self.assertEqual(rc, 3, err)
        self.assertEqual(len(self.aside("s1", "json")), 1)
        self.assertIn(f"残った file: {self.rel(self.aside('s1', 'json')[0])}{self.full_at('s1')}", out.splitlines())
        self.assertNotIn("{壊れた", out + err)
        self.assertTrue(self.ledger_path("s1").exists())
        self.assertEqual([self.full(d) for d in self.aside("s1", "texts")], [old])

    def test_B03_close_removes_only_its_own_texts_after_the_ledger_is_dealt_with(self):
        for sid in ("s1", "s1x", "s10"):
            self.long_then_break(sid, sid, "7-1-1.raw")
            self.take(sid, self.raw(sid, "新" + "長" * 20000, "7-2-2.raw"))
            self.call("set", "--session", sid, "U-001", "--status", "no-action", "--reason", "r")
        self.aside("s1", "json")[0].unlink()
        self.assertEqual([x[0] for x in self.rows("s1")], ["U-001"])  # 別の session の退けた台帳は数えない
        rc, out, err = self.call("close", "--session", "s1")
        self.assertEqual(rc, 0, out + err)
        self.assertFalse(self.ledger_path("s1").exists())
        self.assertEqual(list((self.root / LD).glob("s1.*")), [])
        for sid in ("s1x", "s10"):
            self.assertEqual([len(self.aside(sid, k)) for k in ("json", "texts")], [1, 1])
            self.assertTrue(self.full(self.aside(sid, "texts")[0]).startswith(sid))
            self.assertTrue((self.root / LD / f"{sid}.texts" / "U-001.txt").exists())

    def test_B04_stop_between_the_two_renames_loses_nothing(self):
        old = self.long_then_break("s1", "前", "7-1-1.raw")
        f, mod = self.raw("s1", "次の指示", "7-2-2.raw"), load_module()
        mod.utcnow = lambda: self.AT
        before, names = f.read_bytes(), self.refuse(mod, "s1.json")
        self.assertRegex(self.take("s1", f, mod)[1], r"記録を保留（.+）: " + re.escape(self.rel(f)))
        self.assertEqual(f.read_bytes(), before)
        self.assertEqual(self.ledger_path("s1").read_text(encoding="utf-8"), "{壊れた")
        self.assertEqual([self.full(d) for d in self.aside("s1", "texts")], [old])
        names.clear()
        self.assertIn("U-001 を記録", self.take("s1", f, mod)[1])
        self.assertEqual(self.texts("s1"), ["次の指示"])
        self.assertEqual([p.read_text(encoding="utf-8") for p in self.aside("s1", "json")], ["{壊れた"])
        self.assertEqual([self.full(d) for d in self.aside("s1", "texts")], [old])
        self.assertEqual([p.name for k in ("json", "texts") for p in self.aside("s1", k)],
                         ["s1.json.broken-20261201T000000Z-2", "s1.texts.broken-20261201T000000Z"])

    def test_B04b_texts_that_cannot_be_moved_keep_everything_in_place(self):
        old = self.long_then_break("s1", "前", "7-1-1.raw")
        f, mod = self.raw("s1", "次の指示", "7-2-2.raw"), load_module()
        before = f.read_bytes()
        self.refuse(mod, "s1.texts")
        self.assertRegex(self.take("s1", f, mod)[1], r"記録を保留（.+）: " + re.escape(self.rel(f)))
        self.assertEqual(f.read_bytes(), before)
        self.assertEqual(self.ledger_path("s1").read_text(encoding="utf-8"), "{壊れた")
        self.assertEqual(self.full(self.root / LD / "s1.texts"), old)
        self.assertEqual(self.aside("s1", "json"), [])

    def test_B04c_failed_save_after_setting_aside_loses_nothing(self):
        old = self.long_then_break("s1", "前", "7-1-1.raw")
        f, mod, real = self.raw("s1", "次の指示", "7-2-2.raw"), load_module(), os.replace
        before = f.read_bytes()

        def rep(src, dst):
            if Path(dst).name == "s1.json":
                raise PermissionError("試験")
            real(src, dst)
        mod._replace = rep
        self.assertRegex(self.take("s1", f, mod)[1], r"記録を保留（.+）: " + re.escape(self.rel(f)))
        self.assertEqual(f.read_bytes(), before)
        self.assertEqual([p.read_text(encoding="utf-8") for p in self.aside("s1", "json")], ["{壊れた"])
        self.assertEqual([self.full(d) for d in self.aside("s1", "texts")], [old])
        self.assertIn(f"取り込めない file {self.rel(self.aside('s1', 'json')[0])}{self.full_at('s1')}", [x[3] for x in self.rows("s1")])
        self.assertIn("U-001 を記録", self.take("s1", f)[1])
        self.assertEqual(self.texts("s1"), ["次の指示"])
        self.assertEqual(len(self.aside("s1", "json")), 1)

    def test_B05_setting_aside_repeatedly_at_the_same_time_keeps_all(self):
        mod = load_module()
        mod.utcnow = lambda: self.AT
        texts = ["短い一", "二" + "長" * 20000, "三" + "長" * 20000, "短い四"]
        for i, text in enumerate(texts):
            if i:
                self.ledger_path("s1").write_text(f"{{{i} 回目", encoding="utf-8")
            self.take("s1", self.raw("s1", text, f"7-{i}-1.raw"), mod)
        at = "broken-20261201T000000Z"
        self.assertEqual({p.name: p.read_text(encoding="utf-8") for p in self.aside("s1", "json")},
                         {f"s1.json.{at}": "{1 回目", f"s1.json.{at}-2": "{2 回目", f"s1.json.{at}-3": "{3 回目"})
        self.assertEqual({d.name: self.full(d) for d in self.aside("s1", "texts")},
                         {f"s1.texts.{at}-2": texts[1], f"s1.texts.{at}-3": texts[2]})
        self.assertEqual(self.texts("s1"), ["短い四"])

    def test_B06_the_set_aside_ledger_is_reported_until_it_is_dealt_with(self):
        self.long_then_break("s1", "前", "7-1-1.raw", "{壊れた秘密の文")
        outs = [self.take("s1", self.raw("s1", "次の指示", "7-2-2.raw"))[1]]
        self.assertEqual(len(self.aside("s1", "json")), 1)
        where = self.rel(self.aside("s1", "json")[0])
        full = self.full_at("s1")
        self.assertIn("U-001 を記録", outs[0])
        self.assertIn(f"[session-ledger] 記録を保留（取り込めない file）: {where}{full}", outs[0].splitlines())
        self.call("set", "--session", "s1", "U-001", "--status", "no-action", "--reason", "r")
        outs.append(self.call("list", "--session", "s1")[1])
        self.assertIn(["(spool)", "untriaged", "-", f"取り込めない file {where}{full}"], self.rows("s1"))
        waiting = self.raw("s1", "待っている指示", "8-1-1.raw")
        self.assertEqual([x[3] for x in self.rows("s1") if x[0] == "(spool)"],
                         [f"取り込めない file {where}{full}", "待っている指示"])
        waiting.unlink()
        outs.append(self.call("report", "--session", "s1")[1])
        self.assertIn("未消化: 1 件", outs[-1])
        outs.append(self.reason("s1"))
        self.assertIn(where + full, outs[-1])
        self.assertIn(self.HINT, outs[-1])
        d = self.ledger("s1")
        d["ended"], d["last_seen"] = True, now_minus(hours=72)
        self.ledger_path("s1").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        outs.append(self.call("orphans", "--current", "s2")[1])
        self.assertIn(f"孤児: {LD.as_posix()}/s1.json 未消化 1 件", outs[-1])
        self.assertEqual([len(self.aside("s1", k)) for k in ("json", "texts")], [1, 1])
        for out in outs:
            self.assertNotIn("秘密の文", out)

    def opening(self, p, error, times=None):
        """台帳 p を開く所だけを、times 回（None はいつも）失敗させる。戻り値の n は失敗させた回数。"""
        calls, real = {"n": 0}, io.open

        def fails(q):
            if isinstance(q, (str, Path)) and Path(q).name == p.name and (times is None or calls["n"] < times):
                calls["n"] += 1
                raise error
        path_open = Path.open

        def opened(q, *a, **k):
            fails(q)
            return path_open(q, *a, **k)

        def io_opened(q, *a, **k):
            fails(q)
            return real(q, *a, **k)
        for target, new in ((Path, opened), (io, io_opened)):
            patch = mock.patch.object(target, "open", new)
            patch.start()
            self.addCleanup(patch.stop)
        return calls

    def test_B08_healthy_ledger_that_cannot_be_opened_is_not_set_aside(self):
        for error in (PermissionError("試験"), OSError(5, "試験")):
            with self.subTest(type(error).__name__):
                self.setUp()
                old = "前" + "長" * 20000
                self.take("s1", self.raw("s1", old, "7-1-1.raw"))
                self.write_ledger("z", requests=["untriaged"], ended=True, last_seen=now_minus(hours=72))
                p, f, mod = self.ledger_path("s1"), self.raw("s1", "次の指示", "7-2-2.raw"), load_module()
                mod.time = mock.Mock(wraps=mod.time, sleep=lambda s: None)
                before = p.read_bytes(), f.read_bytes()
                self.opening(p, error)
                took = self.take("s1", f, mod)
                listed = self.call("list", "--session", "s1", mod=mod)
                other = self.call("orphans", "--current", "other", mod=mod)
                mock.patch.stopall()
                self.assertEqual(list((self.root / LD).glob("s1.*broken-*")), [])
                self.assertEqual((p.read_bytes(), f.read_bytes()), before)
                self.assertEqual(took[:2], (0, f"[session-ledger] 記録を保留（台帳を読めない: {self.rel(p)}）: {self.rel(f)}"))
                self.assertEqual(listed[0], 2)
                self.assertIn("台帳を読めない", listed[2])
                self.assertEqual(other[0], 0, other)
                self.assertIn(f"読めない台帳: {self.rel(p)}", other[1])
                self.assertIn(f"孤児: {LD.as_posix()}/z.json 未消化 1 件", other[1])  # 次の session へ進む
                self.assertNotIn("壊れている", "".join(x for o in (took, listed, other) for x in o[1:]))
                calls = self.opening(p, PermissionError("試験"), times=1)
                self.assertIn("U-002 を記録", self.take("s1", f, mod)[1])
                mock.patch.stopall()
                self.assertEqual(calls["n"], 1)
                self.assertEqual((self.root / self.ledger("s1")["requests"][0]["full_text"]).read_text(encoding="utf-8"), old)

    def test_B08b_ledger_whose_content_is_broken_is_set_aside(self):
        bodies = (b"", b"\xff\xfe{", b"[]", b'{"requests": []}', b'{"schema": "session-ledger/v1"}',
                  b'{"schema": "other/v1", "requests": []}', b'{"schema": "session-ledger/v1", "requests": {}}')
        for i, body in enumerate(bodies):
            with self.subTest(body=body):
                sid = f"s{i}"
                p = self.ledger_path(sid)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(body)
                self.assertIn("U-001 を記録", self.take(sid, self.raw(sid, "次の指示"))[1])
                self.assertEqual([x.read_bytes() for x in self.aside(sid, "json")], [body])
                self.assertEqual(self.texts(sid), ["次の指示"])

    def test_B09_simultaneous_intakes_set_the_broken_ledger_aside_once(self):
        old = self.long_then_break("s1", "前", "7-1-1.raw")
        files = [self.raw("s1", f"指示{i}", f"8-{i}-1.raw") for i in range(6)]
        env = dict(os.environ, PYTHONUTF8="1", SESSION_LEDGER_LOCK_WAIT="30")
        procs = [subprocess.Popen([sys.executable, str(CLI), "hook", "capture", "--session", "s1", "--src", f.name,
                                   "--root", str(self.root)], env=env, stdout=subprocess.DEVNULL) for f in files]
        for p in procs:
            self.addCleanup(lambda p=p: (p.kill(), p.wait()))
        self.assertEqual([p.wait(60) for p in procs], [0] * 6)
        self.assertEqual([p.read_text(encoding="utf-8") for p in self.aside("s1", "json")], ["{壊れた"])
        self.assertEqual([self.full(d) for d in self.aside("s1", "texts")], [old])
        self.assertCountEqual(self.texts("s1"), [f"指示{i}" for i in range(6)])

    def test_B09b_ledger_is_judged_again_inside_the_lock(self):
        for command in ("capture", "stop"):
            with self.subTest(command):
                self.setUp()
                old, new = self.long_then_break("s1", "前", "7-1-1.raw"), "新" + "長" * 20000
                other, mine = self.raw("s1", new, "7-2-2.raw", hours=1), self.raw("s1", "今の指示", "7-3-3.raw")
                mod, state = load_module(), {"done": False}
                real = mod.Lock.acquire

                def acquire(lock):
                    """lock を取る直前に、別の process が台帳を退けて、1 件を新しい台帳に保存した形にする。"""
                    if not state["done"]:
                        state["done"] = True
                        body = mine.read_bytes()
                        mine.unlink()
                        self.take("s1", other)
                        mine.write_bytes(body)
                    return real(lock)
                mod.Lock.acquire = acquire
                self.take("s1", mine, mod) if command == "capture" else self.reason("s1", mod)
                self.assertTrue(state["done"])
                self.assertEqual([p.read_text(encoding="utf-8") for p in self.aside("s1", "json")], ["{壊れた"])
                self.assertEqual([self.full(d) for d in self.aside("s1", "texts")], [old])
                self.assertEqual(self.full(self.root / LD / "s1.texts"), new)
                self.assertEqual([(e["id"], e["text"][:4]) for e in self.ledger("s1")["requests"]],
                                 [("U-001", "新長長長"), ("U-002", "今の指示")])

    def test_B10_broken_ledger_stays_when_there_is_nothing_to_take_in(self):
        for body in ("{壊れた".encode("utf-8"), b"\xff\xfe{"):
            with self.subTest(body=body):
                self.setUp()
                self.write_ledger("z", requests=["untriaged"], ended=True, last_seen=now_minus(hours=72))
                p = self.ledger_path("s1")
                p.write_bytes(body)
                (self.root / LD / "s1.spool").mkdir()
                rc, _, err = self.call("hook", "capture", "--session", "s1", "--src", "7-1-1.raw")
                self.assertEqual(rc, 0, err)
                self.assertEqual(self.aside("s1", "json"), [])
                self.assertEqual(p.read_bytes(), body)
                self.assertEqual(self.call("close", "--session", "s1")[0], 2)
                rc, out, err = self.call("orphans", "--current", "s2")
                self.assertEqual(rc, 0, err)
                self.assertIn(f"読めない台帳: {self.rel(p)}", out)
                self.assertIn(f"孤児: {LD.as_posix()}/z.json 未消化 1 件", out)

    def test_B10b_broken_ledger_is_set_aside_even_if_only_a_cut_file_waits(self):
        self.broken_ledger()
        f = self.raw("s1", "", body=b'{"session_id":"s1"')
        before = f.read_bytes()
        self.take("s1", f)
        self.assertEqual([p.read_text(encoding="utf-8") for p in self.aside("s1", "json")], ["{壊れた"])
        self.assertEqual([x[3] for x in self.rows("s1")],
                         [f"取り込めない file {self.rel(p)}" for p in (self.aside("s1", "json")[0], f)])
        self.assertEqual(f.read_bytes(), before)

    def test_B10c_file_arriving_after_the_empty_check_does_not_overwrite_the_broken_ledger(self):
        p = self.broken_ledger()
        texts = self.root / LD / "s1.texts"
        texts.mkdir(exist_ok=True)
        (texts / "U-001.txt").write_text("前の全文", encoding="utf-8")
        before, mod, state = p.read_bytes(), load_module(), {"broken": False, "file": None}
        load, spool_files = mod.Store.load, mod.Store.spool_files

        def broken_load(store, sid):
            try:
                return load(store, sid)
            except mod.CliError:
                state["broken"] = True
                raise

        def then_arrives(store, sid):
            """台帳が壊れていると分かった後の、最初の読みの直後に、次の指示の原文が届いた形にする。"""
            found = spool_files(store, sid)
            if state["broken"] and state["file"] is None:
                state["file"] = self.raw("s1", "新" + "長" * 20000, "7-2-2.raw")
            return found
        mod.Store.load, mod.Store.spool_files = broken_load, then_arrives
        self.take("s1", self.root / LD / "s1.spool" / "7-1-1.raw", mod)
        self.assertIsNotNone(state["file"])
        self.assertEqual(p.read_bytes(), before)
        self.assertEqual(self.full(texts), "前の全文")
        self.assertTrue(state["file"].exists())
        self.take("s1", state["file"])
        self.assertEqual([x.read_bytes() for x in self.aside("s1", "json")], [before])
        self.assertEqual([self.full(d) for d in self.aside("s1", "texts")], ["前の全文"])

    def test_B07_hint_for_unreadable_files_only_when_there_is_one(self):
        self.raw("s1", "待っている指示")
        self.hold_lock()
        why = self.reason("s1")
        self.assertIn("入れ直さない", why)
        self.assertNotIn(self.HINT, why)
        self.raw("s1", "", "8-1-1.raw", body=b'{"session_id":"s1"')
        why = self.reason("s1")
        self.assertIn("入れ直さない", why)
        self.assertIn(self.HINT, why)


if __name__ == "__main__":
    unittest.main()
