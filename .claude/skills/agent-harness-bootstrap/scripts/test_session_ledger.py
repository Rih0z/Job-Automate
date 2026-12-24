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
        self.assertEqual([e["text"] for e in self.ledger("s1")["requests"]], ["新しい指示"])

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
               ".tmp/archive/a", "docs/x.md"]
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

    def test_L33_orphans_recovers_spool_without_ledger(self):
        self.spool("s6", "close の後に届いた", ts=now_minus(seconds=5))
        r = self.run_cli("orphans", "--current", "s1")
        d = self.ledger("s6")
        self.assertEqual([(e["id"], e["status"], e["text"]) for e in d["requests"]],
                         [("U-001", "untriaged", "close の後に届いた")])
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
            self.assertLess(took, 1.0, env)
            self.assertTrue(msg.startswith("[session-ledger] 記録を保留（lock 待ち）:"), (env, msg))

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
        self.assertTrue(msg.startswith("[session-ledger] 記録を保留（書き込みの失敗）:"), msg)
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
        self.assertTrue(msg.startswith("[session-ledger] 記録を保留（書き込みの失敗）:"), msg)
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


if __name__ == "__main__":
    unittest.main()
