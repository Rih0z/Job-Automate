"""handoff_lifecycle.py の試験（unittest、標準ライブラリだけ）。

実行: python .claude/skills/agent-harness-bootstrap/scripts/test_handoff_lifecycle.py
各試験は一時ディレクトリに .tmp/handoffs/ を作り、そこを cwd にして script を subprocess で呼ぶ。
時刻は --now と os.utime で固定する。本文には印 BODY-MARKER-XYZ を入れ、出力に本文が出ないことを確かめる。
"""
import base64
import contextlib
import errno
import functools
import hashlib
import html
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
import urllib.parse
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from stat import S_IFIFO
from unittest import mock

SCRIPT = Path(__file__).resolve().parent / "handoff_lifecycle.py"
NOW = datetime(2026, 11, 11, 12, 0, 0, tzinfo=timezone(timedelta(hours=-8)))
NOW_S = NOW.isoformat()
MARK = "BODY-MARKER-XYZ"
SID_ENV = "CLAUDE_CODE_SESSION_ID"
# 台帳の lock を取って、止められるまで持ち続ける子プロセス（引数: lock の file）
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
# script をふつうに動かし、台帳の lock を初めて取れなかった時に 1 行だけ合図を出す子プロセス（引数: script、script の引数）
WAITER = """
import importlib.util, sys
spec = importlib.util.spec_from_file_location("hl", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
trylock = getattr(m, "_os_trylock", None)
told = []
def wrapped(fd):
    try:
        trylock(fd)
    except OSError:
        if not told:
            told.append(1)
            print("waiting", flush=True)
        raise
m._os_trylock = wrapped
m.LEDGER_LOCK_WAIT = 60
sys.exit(m.main(sys.argv[2:]))
"""


def base_env(sid=None, **extra):
    """親（Claude の中で流した時）の会話の ID を消した環境変数。sid を渡した時だけ入れる。"""
    env = dict(os.environ, PYTHONUTF8="1", **extra)
    env.pop(SID_ENV, None)
    if sid is not None:
        env[SID_ENV] = sid
    return env


def body(title="引継ぎ: テスト用", extra=""):
    return f"# {title}\n\nこのファイル: x\n\n{MARK}\n{extra}"


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.hd = self.root / ".tmp" / "handoffs"
        self.hd.mkdir(parents=True)
        self.ledger = self.root / ".tmp" / "handoff-ledger.json"

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def run_cli(self, *args, sid=None):
        env = base_env(sid)
        p = subprocess.run([sys.executable, "-S", str(SCRIPT), *args], cwd=self.root,
                           capture_output=True, text=True, encoding="utf-8", env=env)
        return p.returncode, p.stdout, p.stderr

    def mk(self, name, text=None, age_days=None, newline="\n", bom=False):
        f = self.hd / name
        data = (text if text is not None else body()).replace("\n", newline)
        raw = data.encode("utf-8")
        if bom:
            raw = b"\xef\xbb\xbf" + raw
        f.write_bytes(raw)
        if age_days is not None:
            t = (NOW - timedelta(days=age_days)).timestamp()
            os.utime(f, (t, t))
        return f

    def load_ledger(self):
        return json.loads(self.ledger.read_text(encoding="utf-8"))

    def receive_at(self, f, hours_ago, sid=None):
        now = (NOW - timedelta(hours=hours_ago)).isoformat()
        rc, out, err = self.run_cli("receive", str(f), "--now", now, sid=sid)
        self.assertEqual(rc, 0, err)


class TestReceive(Base):
    def test_U1_receive_records_without_touching_file(self):
        f = self.mk("a.md", age_days=1)
        before = f.read_bytes(); mt = f.stat().st_mtime
        rc, out, err = self.run_cli("receive", str(f), "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertIn("received:", out)
        led = self.load_ledger()["received"]
        self.assertEqual(list(led), [os.path.normcase(str(f.resolve()))])
        e = list(led.values())[0]
        self.assertEqual(e["sha256"], hashlib.sha256(before).hexdigest())
        self.assertEqual(e["matched_by"], "path")
        self.assertTrue(e["received_at"].startswith("2026-11-11T12:00:00"))
        self.assertEqual(f.read_bytes(), before)
        self.assertEqual(f.stat().st_mtime, mt)

    def test_U2_receive_twice_keeps_one_entry_and_updates_time(self):
        f = self.mk("a.md")
        self.receive_at(f, 5)
        self.receive_at(f, 0)
        led = self.load_ledger()["received"]
        self.assertEqual(len(led), 1)
        self.assertTrue(list(led.values())[0]["received_at"].startswith("2026-11-11T12:00:00"))

    def test_U3_receive_rejects_paths_outside_handoffs(self):
        (self.root / "docs").mkdir()
        outside = self.root / "docs" / "x.md"; outside.write_text("x", encoding="utf-8")
        txt = self.hd / "x.txt"; txt.write_text("x", encoding="utf-8")
        (self.hd / "sub").mkdir(); sub = self.hd / "sub" / "x.md"; sub.write_text("x", encoding="utf-8")
        up = self.root / ".tmp" / "x.md"; up.write_text("x", encoding="utf-8")
        dotdot = str(self.hd) + os.sep + ".." + os.sep + "x.md"
        mddir = self.hd / "d.md"; mddir.mkdir()
        for p in [str(outside), str(txt), str(sub), dotdot, str(mddir)]:
            rc, out, err = self.run_cli("receive", p, "--now", NOW_S)
            self.assertEqual(rc, 2, p)
        self.assertFalse(self.ledger.exists())

    def test_U4_receive_rejects_symlink_to_outside(self):
        (self.root / "docs").mkdir()
        target = self.root / "docs" / "t.md"; target.write_text("x", encoding="utf-8")
        link = self.hd / "link.md"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("シンボリックリンクを作れない環境")
        rc, out, err = self.run_cli("receive", str(link), "--now", NOW_S)
        self.assertEqual(rc, 2)

    def test_U5_receive_by_title(self):
        self.mk("a.md", body("引継ぎ: A"))
        self.mk("b.md", body("引継ぎ: B"))
        self.mk("b2.md", body("引継ぎ: B"))
        rc, out, err = self.run_cli("receive", "--title", "引継ぎ: A", "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        e = list(self.load_ledger()["received"].values())[0]
        self.assertEqual(e["matched_by"], "title")
        rc, out, err = self.run_cli("receive", "--title", "引継ぎ: Z", "--now", NOW_S)
        self.assertEqual(rc, 4)
        rc, out, err = self.run_cli("receive", "--title", "引継ぎ: B", "--now", NOW_S)
        self.assertEqual(rc, 5)
        self.assertIn("b.md", out + err); self.assertIn("b2.md", out + err)

    def test_U6_title_in_body_only_does_not_match(self):
        self.mk("a.md", body("別の見出し", extra="# 本文の中\n引継ぎ: A\n"))
        rc, out, err = self.run_cli("receive", "--title", "引継ぎ: A", "--now", NOW_S)
        self.assertEqual(rc, 4)

    def test_U18_bom_crlf_japanese_title_and_frontmatter(self):
        f = self.mk("a.md", "---\ncreated_at: 2026-11-01\n---\n" + body("引継ぎ: 日本語"),
                    newline="\r\n", bom=True)
        before = f.read_bytes()
        rc, out, err = self.run_cli("receive", "--title", "引継ぎ: 日本語", "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertEqual(f.read_bytes(), before)

    def test_U19_invalid_now(self):
        f = self.mk("a.md")
        rc, out, err = self.run_cli("receive", str(f), "--now", "not-a-date")
        self.assertEqual(rc, 2)


class TestDone(Base):
    def test_U7_done_deletes_received(self):
        f = self.mk("a.md"); self.receive_at(f, 1)
        rc, out, err = self.run_cli("done", str(f))
        self.assertEqual(rc, 0, err)
        self.assertFalse(f.exists())
        self.assertIn("deleted:", out); self.assertIn(str(f.resolve()), out)
        self.assertEqual(self.load_ledger()["received"], {})

    def test_U8_done_refuses_unreceived(self):
        f = self.mk("a.md")
        rc, out, err = self.run_cli("done", str(f))
        self.assertEqual(rc, 3)
        self.assertTrue(f.exists())

    def test_U9_done_force_deletes_unreceived(self):
        f = self.mk("a.md")
        rc, out, err = self.run_cli("done", str(f), "--force")
        self.assertEqual(rc, 0, err)
        self.assertFalse(f.exists())

    def test_U10_done_missing_path(self):
        for p in (self.hd / "nope.md", self.root / "nowhere" / ".tmp" / "handoffs" / "nope.md"):
            rc, out, err = self.run_cli("done", str(p))
            self.assertEqual(rc, 2, p)
        self.assertFalse((self.root / "nowhere").exists())
        f = self.mk("gone.md"); self.receive_at(f, 1); f.unlink()
        rc, out, err = self.run_cli("done", str(f))
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.load_ledger()["received"], {})

    def test_U20_done_refuses_changed_after_receipt(self):
        f = self.mk("a.md"); self.receive_at(f, 1)
        f.write_text(body(extra="追記\n"), encoding="utf-8")
        rc, out, err = self.run_cli("done", str(f))
        self.assertEqual(rc, 7)
        self.assertTrue(f.exists())
        self.assertIn("receive", err)

    def test_U20b_done_ok_when_only_mtime_changed(self):
        f = self.mk("a.md"); self.receive_at(f, 1)
        t = time.time() + 100; os.utime(f, (t, t))
        rc, out, err = self.run_cli("done", str(f))
        self.assertEqual(rc, 0, err)

    def test_U21_done_title_matched_needs_confirmed(self):
        f = self.mk("a.md", body("引継ぎ: A"))
        rc, out, err = self.run_cli("receive", "--title", "引継ぎ: A", "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        rc, out, err = self.run_cli("done", str(f))
        self.assertEqual(rc, 6)
        self.assertTrue(f.exists())
        rc, out, err = self.run_cli("done", str(f), "--confirmed")
        self.assertEqual(rc, 0, err)
        self.assertFalse(f.exists())

    @unittest.skipUnless(os.name == "nt", "大文字小文字を区別しない Windows だけ")
    def test_U23_done_case_insensitive_path(self):
        f = self.mk("a.md"); self.receive_at(f, 1)
        rc, out, err = self.run_cli("done", str(f).upper())
        self.assertEqual(rc, 0, err)
        self.assertFalse(f.exists())


class TestRemindSweep(Base):
    def test_U11_remind_received_suspected_interruption_without_body(self):
        a = self.mk("old-received.md"); self.receive_at(a, 5)
        b = self.mk("new-received.md"); self.receive_at(b, 1)
        rc, out, err = self.run_cli("remind", "--now", NOW_S)
        self.assertEqual(rc, 0)
        lines = out.splitlines()
        la = [l for l in lines if "old-received.md" in l]
        lb = [l for l in lines if "new-received.md" in l]
        self.assertTrue(la and "中断の疑い" in la[0], out)
        self.assertTrue(lb and "中断の疑い" not in lb[0], out)
        self.assertNotIn(MARK, out)

    def test_U12_remind_unreceived_old_only(self):
        self.mk("d40.md", age_days=40)
        self.mk("d10.md", age_days=10)
        r = self.mk("r40.md", age_days=40); self.receive_at(r, 1)
        rc, out, err = self.run_cli("remind", "--now", NOW_S)
        self.assertEqual(rc, 0)
        self.assertIn("d40.md", out)
        self.assertNotIn("d10.md", out)
        unrec = [l for l in out.splitlines() if "未受領" in l]
        self.assertTrue(unrec)
        self.assertFalse(any("r40.md" in l for l in unrec), out)

    def test_U13_remind_caps_names(self):
        for i in range(7):
            self.mk(f"old{i}.md", age_days=40)
        rc, out, err = self.run_cli("remind", "--now", NOW_S)
        self.assertIn("7 件", out)
        self.assertEqual(sum(out.count(f"old{i}.md") for i in range(7)), 5)

    def test_U14_remind_silent_cases(self):
        rc, out, err = self.run_cli("remind", "--now", NOW_S)
        self.assertEqual((rc, out), (0, ""))
        shutil.rmtree(self.hd)
        rc, out, err = self.run_cli("remind", "--now", NOW_S)
        self.assertEqual((rc, out), (0, ""))
        self.hd.mkdir()
        self.ledger.write_text("{broken", encoding="utf-8")
        rc, out, err = self.run_cli("remind", "--now", NOW_S)
        self.assertEqual((rc, len(out.splitlines())), (0, 1), out)
        self.assertIn("確かめられなかった", out)
        self.assertTrue(err)

    def test_U15_dir_must_be_tmp_handoffs(self):
        (self.root / "docs").mkdir()
        (self.root / "docs" / "x.md").write_text("x", encoding="utf-8")
        for cmd in (["remind"], ["sweep"], ["sweep", "--apply"]):
            rc, out, err = self.run_cli(*cmd, "--dir", str(self.root / "docs"), "--now", NOW_S)
            self.assertEqual(rc, 2, cmd)
        self.assertTrue((self.root / "docs" / "x.md").exists())

    def test_U16_sweep_default_lists_only(self):
        f = self.mk("d100.md", age_days=100)
        self.mk("d40.md", age_days=40)
        self.mk("d10.md", age_days=10)
        rc, out, err = self.run_cli("sweep", "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertIn("d100.md", out)
        self.assertIn("d40.md", out)  # 既定は remind と同じ 30 日
        self.assertNotIn("d10.md", out)
        self.assertTrue(f.exists())

    def test_U17_sweep_apply_archives_only_old_unreceived(self):
        old = self.mk("d100.md", age_days=100)
        new = self.mk("d10.md", age_days=10)
        rec = self.mk("r100.md", age_days=100); self.receive_at(rec, 1)
        arch = self.root / ".tmp" / "archive" / "handoffs"
        arch.mkdir(parents=True); (arch / "d100.md").write_text("先にあった", encoding="utf-8")
        rc, out, err = self.run_cli("sweep", "--apply", "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists()); self.assertTrue(rec.exists())
        self.assertEqual((arch / "d100.md").read_text(encoding="utf-8"), "先にあった")
        self.assertEqual((arch / "d100-1.md").read_text(encoding="utf-8"), body())

    def test_U17b_sweep_days_option(self):
        self.mk("d40.md", age_days=40)
        rc, out, err = self.run_cli("sweep", "--days", "30", "--now", NOW_S)
        self.assertIn("d40.md", out)

    def test_U22_corrupt_ledger_backed_up_on_write(self):
        self.ledger.write_text("{broken", encoding="utf-8")
        f = self.mk("a.md")
        rc, out, err = self.run_cli("receive", str(f), "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        baks = list((self.root / ".tmp").glob("handoff-ledger.json.bak-*"))
        self.assertEqual(len(baks), 1)
        self.assertEqual(baks[0].read_text(encoding="utf-8"), "{broken")
        self.assertEqual(len(self.load_ledger()["received"]), 1)

    def test_U22b_sweep_apply_refuses_with_corrupt_ledger(self):
        old = self.mk("d100.md", age_days=100)
        self.ledger.write_text("{broken", encoding="utf-8")
        rc, out, err = self.run_cli("sweep", "--apply", "--now", NOW_S)
        self.assertEqual(rc, 2)
        self.assertTrue(old.exists())

    def test_U24_remind_names_sweep_days_that_matches(self):
        self.mk("d40.md", age_days=40)
        rc, out, err = self.run_cli("remind", "--now", NOW_S)
        self.assertIn("sweep --apply", out)
        self.assertNotIn("利用者の指示", out)
        rc, out2, err = self.run_cli("sweep", "--now", NOW_S)
        self.assertIn("d40.md", out2)

    def test_U29_remind_nondefault_days_names_same_days(self):
        self.mk("d70.md", age_days=70)
        rc, out, err = self.run_cli("remind", "--days", "60", "--now", NOW_S)
        self.assertIn("sweep --days 60 --apply", out)

    def test_U25_remind_skips_received_entry_whose_file_is_gone(self):
        f = self.mk("gone.md"); self.receive_at(f, 5); f.unlink()
        rc, out, err = self.run_cli("remind", "--now", NOW_S)
        self.assertEqual((rc, out), (0, ""))

    def test_U26_receive_title_rejects_bad_dir(self):
        (self.root / "docs").mkdir()
        rc, out, err = self.run_cli("receive", "--title", "x", "--dir", str(self.root / "docs"), "--now", NOW_S)
        self.assertEqual(rc, 2)

    def test_U27_ledger_entry_not_dict_is_treated_as_corrupt(self):
        f = self.mk("a.md")
        key = os.path.normcase(str(f.resolve()))
        self.ledger.write_text(json.dumps({"received": {key: "oops"}}), encoding="utf-8")
        rc, out, err = self.run_cli("done", str(f))
        self.assertEqual(rc, 3)
        self.assertTrue(f.exists())
        rc, out, err = self.run_cli("remind", "--now", NOW_S)
        self.assertEqual(rc, 0)

    def test_U28_naive_received_at_still_reminds(self):
        f = self.mk("a.md")
        key = os.path.normcase(str(f.resolve()))
        e = {"path": str(f.resolve()), "received_at": "2026-11-10T06:00:00", "sha256": "x", "mtime": 0, "matched_by": "path"}
        self.ledger.write_text(json.dumps({"received": {key: e}}), encoding="utf-8")
        rc, out, err = self.run_cli("remind", "--now", NOW_S)
        self.assertIn("a.md", out)
        self.assertIn("中断の疑い", out)


GIT = shutil.which("git")


def git(cwd, *args, check=True):
    p = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                       cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if check and p.returncode != 0:
        raise AssertionError(f"git {args}: {p.stderr}")
    return p.stdout


class TestReferencedAndConfig(Base):
    """V: issue から参照されている handoff を退避しない・repo ごとの config・案内文。"""

    def issue(self, rel, text):
        f = self.root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
        return f

    def test_V1_referenced_by_full_path_is_kept(self):
        kept = self.mk("2026-09-01-a.md", age_days=60)
        gone = self.mk("2026-09-01-b.md", age_days=60)
        self.issue("issues/open/0001.md", f"最新 handoff: {kept}\n")
        rc, out, err = self.run_cli("sweep", "--apply", "--keep-referenced", "issues", "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertTrue(kept.exists())
        self.assertFalse(gone.exists())

    def test_V2_name_stem_case_and_nested_references_are_kept(self):
        a = self.mk("20260901_handoff_alpha.md", age_days=60)
        b = self.mk("20260901_handoff_beta.md", age_days=60)
        c = self.mk("20260901_handoff_gamma.md", age_days=60)
        d = self.mk("20260901_handoff_delta.md", age_days=60)
        self.issue("issues/open/x.md", "see 20260901_handoff_alpha.md.\n")
        self.issue("issues/open/sub/fromX/y.yaml", "latest_handoff: .tmp\\handoffs\\20260901_handoff_beta\n")
        self.issue("issues/open/z.json", '{"h": "20260901_HANDOFF_GAMMA.MD"}')
        rc, out, err = self.run_cli("sweep", "--apply", "--keep-referenced", "issues", "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertTrue(a.exists()); self.assertTrue(b.exists()); self.assertTrue(c.exists())
        self.assertFalse(d.exists())

    def test_V3_missing_keep_dir(self):
        f = self.mk("a.md", age_days=60)
        rc, out, err = self.run_cli("sweep", "--apply", "--keep-referenced", "nope", "--now", NOW_S)
        self.assertEqual(rc, 2)
        self.assertTrue(f.exists())
        rc, out, err = self.run_cli("remind", "--keep-referenced", "nope", "--now", NOW_S)
        self.assertEqual(rc, 0)
        self.assertIn("nope", err)

    def mk_config(self, base, **kw):
        cfg = base / ".claude" / "handoff-lifecycle.json"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(json.dumps(kw), encoding="utf-8")
        return cfg

    def test_V4_config_paths_are_relative_to_parent_of_dot_claude(self):
        base = self.root / "repo" / "docs" / "sub"
        hd = base / ".tmp" / "handoffs"; hd.mkdir(parents=True)
        kept = hd / "k.md"; kept.write_text(body(), encoding="utf-8")
        gone = hd / "g.md"; gone.write_text(body(), encoding="utf-8")
        t = (NOW - timedelta(days=60)).timestamp()
        for p in (kept, gone):
            os.utime(p, (t, t))
        (base / "1_issue").mkdir(); (base / "1_issue" / "i.md").write_text("k.md", encoding="utf-8")
        cfg = self.mk_config(base, handoffs_dir=".tmp/handoffs",
                             keep_referenced=[{"path": "1_issue", "required": True}])
        rc, out, err = self.run_cli("sweep", "--apply", "--config", str(cfg), "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertTrue(kept.exists()); self.assertFalse(gone.exists())

    def test_V5_optional_missing_warns_and_string_means_required(self):
        f = self.mk("a.md", age_days=60)
        cfg = self.mk_config(self.root, handoffs_dir=".tmp/handoffs",
                             keep_referenced=[{"path": "other/1_issue", "required": False}])
        rc, out, err = self.run_cli("sweep", "--config", str(cfg), "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertIn("other", err)
        cfg2 = self.mk_config(self.root, handoffs_dir=".tmp/handoffs", keep_referenced=["nope"])
        rc, out, err = self.run_cli("sweep", "--apply", "--config", str(cfg2), "--now", NOW_S)
        self.assertEqual(rc, 2)
        self.assertTrue(f.exists())

    def test_V6_cli_days_overrides_config(self):
        self.mk("d40.md", age_days=40)
        cfg = self.mk_config(self.root, handoffs_dir=".tmp/handoffs", days=60)
        rc, out, err = self.run_cli("sweep", "--config", str(cfg), "--now", NOW_S)
        self.assertNotIn("d40.md", out)
        rc, out, err = self.run_cli("sweep", "--config", str(cfg), "--days", "30", "--now", NOW_S)
        self.assertIn("d40.md", out)

    def test_V7_remind_with_config_names_config_and_excludes_referenced(self):
        self.mk("ref.md", age_days=60); self.mk("free.md", age_days=60)
        self.issue("issues/open/i.md", "ref.md")
        cfg = self.mk_config(self.root, handoffs_dir=".tmp/handoffs", keep_referenced=["issues"])
        rc, out, err = self.run_cli("remind", "--config", str(cfg), "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertIn(f"sweep --config {cfg} --apply", out)
        self.assertIn(": 1 件", out)
        self.assertNotIn("ref.md", out)

    def test_V8_remind_without_config_repeats_keep_referenced(self):
        self.mk("free.md", age_days=60)
        self.issue("issues/open/i.md", "x")
        rc, out, err = self.run_cli("remind", "--keep-referenced", "issues", "--now", NOW_S)
        self.assertIn("sweep --keep-referenced issues --apply", out)

    def test_V9_in_progress_is_kept(self):
        f = self.mk("w.md", text="---\nwork_status: in_progress\n---\n" + body(), age_days=60)
        rc, out, err = self.run_cli("sweep", "--apply", "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertTrue(f.exists())

    def test_V10_lock(self):
        f = self.mk("a.md", age_days=60)
        lock = self.root / ".tmp" / "handoff-sweep.lock"
        lock.write_text("x", encoding="utf-8")
        rc, out, err = self.run_cli("sweep", "--apply", "--now", NOW_S)
        self.assertEqual(rc, 2)
        self.assertTrue(f.exists())
        old = time.time() - 20 * 60
        os.utime(lock, (old, old))
        rc, out, err = self.run_cli("sweep", "--apply", "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertFalse(f.exists())
        self.assertFalse(lock.exists())

    def test_V15_remind_reference_timeout_message(self):
        self.mk("a.md", age_days=60)
        self.issue("issues/open/i.md", "x")
        rc, out, err = self.run_cli("remind", "--keep-referenced", "issues", "--ref-timeout", "0", "--now", NOW_S)
        self.assertEqual(rc, 0)
        self.assertIn("時間内に終わらなかった", out)

    def test_V16_scans_do_not_grow_with_names(self):
        """参照の検査が本文を調べる回数が、名前の数で変わらない（名前の数だけ本文を探す作りに戻らない）。

        時計で測ると、端末が混んだ時に、変更が無くても落ちた（CR-206）。そのため回数を数える。数えるのは、本文への in と、
        正規表現と str の C の処理の呼び出し（CPython の sys.setprofile）。待ち時間だけが延びる遅さ（file を読む回数が
        増えるなど）と、1 回の調べ方が何倍か遅くなる事は見なくなる。
        """
        import importlib.util
        spec = importlib.util.spec_from_file_location("hl", SCRIPT)
        hl = importlib.util.module_from_spec(spec); spec.loader.exec_module(hl)
        calls = []

        class Text(str):
            def __contains__(self, x):
                calls.append("in")
                return super().__contains__(x)

            def casefold(self):
                return Text(super().casefold())

            def lower(self):
                return Text(super().lower())

        def prof(frame, event, arg):
            if event == "c_call" and isinstance(getattr(arg, "__self__", None), (Text, re.Pattern)):
                calls.append(arg.__name__)

        real = Path.read_text
        for label, text in (("名前を含む本文", "lorem ipsum 20260801_handoff_n001.md " * 20), ("含まない本文", "名前なし " * 20)):
            for i in range(3):
                self.issue(f"issues/open/{i}.md", text)
            for n in (40, 500):
                names = hl._names_of([Path(f"20260801_handoff_n{i:03d}.md") for i in range(n)])
                calls.clear()
                with mock.patch.object(Path, "read_text", lambda p, *a, **k: Text(real(p, *a, **k))):
                    before = sys.getprofile()
                    sys.setprofile(prof)
                    try:
                        hl._referenced_tokens([self.root / "issues"], names=names)
                    finally:
                        sys.setprofile(before)
                with self.subTest(label, names=n):
                    self.assertEqual(len(calls), 6, calls[:12])  # 3 file を、2 つの式で 1 回ずつ

    def test_V16b_large_issue_text_counts_all(self):
        """500 件の名前と 30 MB の本文でも、数え漏らさない。上限の 600 秒は、止まらなくなった時のためで、速さは見ない。"""
        for i in range(500):
            self.mk(f"20260801_handoff_n{i:03d}.md", age_days=60)
        chunk = ("lorem ipsum 20260801_handoff_n001.md " * 30000)[:1000000]
        for j in range(30):
            self.issue(f"issues/open/big{j}.md", chunk)
        p = subprocess.run([sys.executable, "-S", str(SCRIPT), "remind", "--keep-referenced", "issues", "--ref-timeout",
                            "600", "--now", NOW_S], cwd=self.root, capture_output=True, text=True, encoding="utf-8",
                           env=base_env(), timeout=600)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(": 499 件", p.stdout)

    def test_V17_sweep_reads_large_files_remind_skips(self):
        f = self.mk("big-ref.md", age_days=60)
        self.issue("issues/open/huge.log.txt", "x" * (3 * 1024 * 1024) + " big-ref.md")
        rc, out, err = self.run_cli("remind", "--keep-referenced", "issues", "--now", NOW_S)
        self.assertIn("huge.log.txt", err)
        rc, out, err = self.run_cli("sweep", "--apply", "--keep-referenced", "issues", "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertTrue(f.exists())


class TestReviewFixes(Base):
    """W: 成果物レビュー・review-skill の指摘への対応。"""

    def issue(self, rel, text):
        f = self.root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
        return f

    def test_W1_reference_adjacent_to_japanese_is_kept(self):
        a = self.mk("2026-09-01-a.md", age_days=60)
        b = self.mk("20260901_handoff_beta.md", age_days=60)
        c = self.mk("2026-09-01-c.md", age_days=60)
        self.issue("issues/open/i.md", "最新は2026-09-01-a.mdを参照。20260901_handoff_betaの続き\n")
        rc, out, err = self.run_cli("sweep", "--apply", "--keep-referenced", "issues", "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertTrue(a.exists()); self.assertTrue(b.exists()); self.assertFalse(c.exists())

    def test_W2_candidate_vanishing_before_lock_is_skipped(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("hl", SCRIPT)
        hl = importlib.util.module_from_spec(spec); spec.loader.exec_module(hl)
        gone = self.mk("a.md", age_days=60); other = self.mk("b.md", age_days=60)
        real = hl._acquire_lock

        def racing(lock):
            gone.unlink()  # 別の sweep が先に動かした状況
            real(lock)
        hl._acquire_lock = racing
        cwd = os.getcwd(); os.chdir(self.root)
        try:
            rc = hl.main(["sweep", "--apply", "--now", NOW_S])
        finally:
            os.chdir(cwd)
        self.assertEqual(rc, 0)
        self.assertFalse(other.exists())
        self.assertTrue((self.root / ".tmp" / "archive" / "handoffs" / "b.md").exists())

    def test_W3_paths_with_spaces_are_quoted_in_message(self):
        self.mk("a.md", age_days=60)
        base = self.root
        cfgdir = base / ".claude"; cfgdir.mkdir()
        cfg = cfgdir / "handoff lifecycle.json"
        cfg.write_text(json.dumps({"handoffs_dir": ".tmp/handoffs"}), encoding="utf-8")
        rc, out, err = self.run_cli("remind", "--config", str(cfg), "--now", NOW_S)
        self.assertIn(f'sweep --config "{cfg}" --apply', out)

    def test_W4_config_and_cli_keep_both_in_message(self):
        self.mk("a.md", age_days=60)
        self.issue("issues/open/i.md", "x"); self.issue("more/i.md", "x")
        cfgdir = self.root / ".claude"; cfgdir.mkdir()
        cfg = cfgdir / "handoff-lifecycle.json"
        cfg.write_text(json.dumps({"handoffs_dir": ".tmp/handoffs", "keep_referenced": ["issues"]}), encoding="utf-8")
        rc, out, err = self.run_cli("remind", "--config", str(cfg), "--keep-referenced", "more", "--now", NOW_S)
        self.assertIn(f"sweep --config {cfg} --keep-referenced more --apply", out)

    def test_W5_receive_title_uses_config_handoffs_dir(self):
        base = self.root / "sub"
        hd = base / ".tmp" / "handoffs"; hd.mkdir(parents=True)
        (hd / "t.md").write_text(body("見出しW5"), encoding="utf-8")
        cfgdir = base / ".claude"; cfgdir.mkdir()
        cfg = cfgdir / "handoff-lifecycle.json"
        cfg.write_text(json.dumps({"handoffs_dir": ".tmp/handoffs"}), encoding="utf-8")
        rc, out, err = self.run_cli("receive", "--title", "見出しW5", "--config", str(cfg), "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertIn("t.md", out)

    def test_W6_bool_days_in_config_is_ignored(self):
        self.mk("d40.md", age_days=40)
        cfgdir = self.root / ".claude"; cfgdir.mkdir()
        cfg = cfgdir / "handoff-lifecycle.json"
        cfg.write_text(json.dumps({"handoffs_dir": ".tmp/handoffs", "days": True}), encoding="utf-8")
        rc, out, err = self.run_cli("sweep", "--config", str(cfg), "--now", NOW_S)
        self.assertIn("30 日超", out)
        self.assertIn("d40.md", out)

    def test_W7_in_progress_after_line_60_is_not_excluded(self):
        f = self.mk("late.md", text=body() + "\n" * 70 + "work_status: in_progress\n", age_days=60)
        rc, out, err = self.run_cli("sweep", "--apply", "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertFalse(f.exists())


class TestRemindTellsWhatItCannotCheck(Base):
    """確かめられない事を、Claude に届く標準出力にも 1 行出す（CR-251）。"""
    CANNOT = "[handoff] 確かめられなかった: "

    def cfg(self, text):
        c = self.root / ".claude" / "handoff-lifecycle.json"
        c.parent.mkdir(exist_ok=True)
        c.write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8")
        return str(c)

    def told(self, out, *needles):
        lines = [x for x in out.splitlines() if x.startswith(self.CANNOT)]
        self.assertEqual(len(lines), 1, out)
        for n in needles:
            self.assertIn(n, lines[0])

    def test_remind_tells_a_config_it_cannot_read(self):
        for config, why in (("{", "config を読めない"), ({"keep_referenced": {}}, "keep_referenced が不正"),
                            ({"release_untracked": "move"}, "release_untracked が archive / delete でない")):
            with self.subTest(why):
                rc, out, err = self.run_cli("remind", "--config", self.cfg(config), "--now", NOW_S)
                self.assertEqual(rc, 0, err)
                self.told(out, why)
                self.assertIn("警告", err)

    def test_remind_tells_a_config_value_of_a_wrong_type(self):
        rc, out, err = self.run_cli("remind", "--config", self.cfg({"handoffs_dir": 5}), "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.told(out, "config の handoffs_dir が不正: 5")

    def test_remind_tells_an_unexpected_failure_while_reading_the_config(self):
        hl, out, err = _load_module(), io.StringIO(), io.StringIO()
        with mock.patch.object(hl, "load_config", side_effect=RuntimeError("試験")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = hl.main(["remind", "--config", self.cfg({}), "--now", NOW_S])
        self.assertEqual(rc, 0)
        self.told(out.getvalue(), "設定を読む途中で落ちた（RuntimeError）")

    def test_remind_tells_a_refused_directory(self):
        rc, out, err = self.run_cli("remind", "--config", self.cfg({"handoffs_dir": "docs/handoffs"}), "--now", NOW_S)
        self.assertEqual(rc, 2, err)
        self.told(out, ".tmp/handoffs でなければならない")
        self.assertIn(".tmp/handoffs でなければならない", err)

    def test_remind_tells_a_broken_ledger_and_still_lists_old_ones(self):
        self.mk("old.md", age_days=60)
        self.ledger.write_text("{broken", encoding="utf-8")
        rc, out, err = self.run_cli("remind", "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.told(out, "受領の台帳を読めない")
        self.assertIn("未受領で 30 日を超えたもの: 1 件（old.md）", out)
        self.assertTrue(err)

    def test_remind_tells_an_unexpected_failure_by_its_kind(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("hl_cr251", SCRIPT)
        hl = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hl)

        def broken(*a, **k):
            raise RuntimeError("試験")
        hl._old_unreceived = broken
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = hl.main(["remind", "--dir", str(self.hd), "--now", NOW_S])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue(), self.CANNOT + "RuntimeError\n")
        self.assertIn("remind に失敗", err.getvalue())

    @unittest.skipUnless(GIT, "git が無い")
    def test_remind_is_silent_in_a_linked_worktree_even_if_the_config_is_broken(self):
        git(self.root, "init", "-q")
        (self.root / "f").write_text("x", encoding="utf-8")
        git(self.root, "add", "f")
        git(self.root, "commit", "-qm", "x")
        wt = self.root / "wt"
        git(self.root, "worktree", "add", "-q", str(wt))
        c = self.cfg("{")
        for cwd, silent in ((self.root, False), (wt, True)):
            p = subprocess.run([sys.executable, "-S", str(SCRIPT), "remind", "--config", c, "--only-main-worktree",
                                "--now", NOW_S], cwd=cwd, capture_output=True, text=True, encoding="utf-8", env=base_env())
            self.assertEqual((p.returncode, p.stdout == ""), (0, silent), (cwd, p.stdout, p.stderr))

    def test_received_since_keeps_its_stdout_and_exit_code(self):
        for name, config, want in (("設定が壊れている", "{", 0), ("置き場を断る", {"handoffs_dir": "docs/handoffs"}, 2),
                                   ("型が違う", {"handoffs_dir": 5}, 0), ("台帳が壊れている", {}, 0)):
            with self.subTest(name):
                self.ledger.write_text("{broken", encoding="utf-8")
                rc, out, err = self.run_cli("remind", "--received-since", NOW_S, "--config", self.cfg(config), "--now", NOW_S)
                self.assertEqual((rc, out), (want, ""))
                self.assertTrue(err)

    def test_remind_adds_nothing_when_it_can_check(self):
        self.mk("old.md", age_days=60)
        rc, out, err = self.run_cli("remind", "--config", self.cfg({}), "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertIn("old.md", out)
        self.assertNotIn("確かめられなかった", out)


@unittest.skipUnless(GIT, "git が無い")
class TestGit(Base):
    def setUp(self):
        super().setUp()
        git(self.root, "init", "-q")
        (self.root / ".gitignore").write_text(".tmp/\n", encoding="utf-8")

    def cfg(self, **kw):
        c = self.root / ".claude" / "handoff-lifecycle.json"
        c.parent.mkdir(exist_ok=True)
        c.write_text(json.dumps(dict(handoffs_dir=".tmp/handoffs", git_tracked=True, **kw)), encoding="utf-8")
        return c

    def test_V11_only_main_worktree(self):
        self.mk("a.md", age_days=60)
        git(self.root, "add", "-f", ".gitignore", ".tmp/handoffs/a.md"); git(self.root, "commit", "-qm", "x")
        rc, out, err = self.run_cli("remind", "--only-main-worktree", "--now", NOW_S)
        self.assertIn("a.md", out)
        sub = self.root / "docs" / "sub"; (sub / ".tmp" / "handoffs").mkdir(parents=True)
        f = sub / ".tmp" / "handoffs" / "s.md"; f.write_text(body(), encoding="utf-8")
        t = (NOW - timedelta(days=60)).timestamp(); os.utime(f, (t, t))
        env = dict(os.environ, PYTHONUTF8="1")
        p = subprocess.run([sys.executable, "-S", str(SCRIPT), "remind", "--only-main-worktree", "--now", NOW_S],
                           cwd=sub, capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertIn("s.md", p.stdout)
        wt = Path(tempfile.mkdtemp()) / "wt"
        git(self.root, "worktree", "add", "-q", str(wt))
        try:
            (wt / ".tmp" / "handoffs").mkdir(parents=True, exist_ok=True)
            g = wt / ".tmp" / "handoffs" / "w.md"; g.write_text(body(), encoding="utf-8"); os.utime(g, (t, t))
            p = subprocess.run([sys.executable, "-S", str(SCRIPT), "remind", "--only-main-worktree", "--now", NOW_S],
                               cwd=wt, capture_output=True, text=True, encoding="utf-8", env=env)
            self.assertEqual(p.stdout, "")
        finally:
            git(self.root, "worktree", "remove", "--force", str(wt), check=False)
        outside = Path(tempfile.mkdtemp())
        try:
            (outside / ".tmp" / "handoffs").mkdir(parents=True)
            h = outside / ".tmp" / "handoffs" / "o.md"; h.write_text(body(), encoding="utf-8"); os.utime(h, (t, t))
            p = subprocess.run([sys.executable, "-S", str(SCRIPT), "remind", "--only-main-worktree", "--now", NOW_S],
                               cwd=outside, capture_output=True, text=True, encoding="utf-8",
                               env=dict(env, GIT_CEILING_DIRECTORIES=str(outside.parent)))
            self.assertIn("o.md", p.stdout)
        finally:
            shutil.rmtree(outside, ignore_errors=True)

    def test_V12_sweep_stages_tracked_as_rename_and_commit_works(self):
        tr = self.mk("tracked.md", age_days=60)
        un = self.mk("untracked.md", age_days=60)
        git(self.root, "add", "-f", ".gitignore", ".tmp/handoffs/tracked.md"); git(self.root, "commit", "-qm", "x")
        c = self.cfg()
        rc, out, err = self.run_cli("sweep", "--apply", "--config", str(c), "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        staged = [l.split(" ", 1)[1] for l in out.splitlines() if l.startswith("staged: ")]
        self.assertEqual(len(staged), 2, out)
        st = git(self.root, "status", "--porcelain")
        self.assertRegex(st, r"(?m)^R  .tmp/handoffs/tracked.md -> .tmp/archive/handoffs/tracked.md$")
        self.assertNotIn("untracked.md", st)
        git(self.root, "commit", "-qm", "sweep", "--", *staged)
        self.assertIn(".tmp/archive/handoffs/tracked.md", git(self.root, "ls-files"))

    def test_V13_done_stages_deletion_of_tracked(self):
        f = self.mk("a.md")
        git(self.root, "add", "-f", ".gitignore", ".tmp/handoffs/a.md"); git(self.root, "commit", "-qm", "x")
        c = self.cfg()
        self.receive_at(f, 1)
        rc, out, err = self.run_cli("done", str(f), "--config", str(c))
        self.assertEqual(rc, 0, err)
        self.assertIn("staged: ", out)
        self.assertRegex(git(self.root, "status", "--porcelain"), r"(?m)^D  .tmp/handoffs/a.md$")

    def test_V14_git_failure_still_moves(self):
        shutil.rmtree(self.root / ".git")
        f = self.mk("a.md", age_days=60)
        c = self.cfg()
        rc, out, err = self.run_cli("sweep", "--apply", "--config", str(c), "--now", NOW_S)
        self.assertEqual(rc, 9, err)
        self.assertFalse(f.exists())
        self.assertIn("警告: git を呼べないので stage しない", err)


def hbody(issue=None, title="引継ぎ: テスト用", extra=""):
    fm = f"---\nissue: {issue}\n---\n" if issue is not None else ""
    return fm + body(title, extra)


class ReleaseBase(Base):
    """H: release --issue（1.6.0）。計画 2026-11-11-issue-handoff-knowhow-redesign.md r3 の D2.2。"""

    def setUp(self):
        super().setUp()
        self.env_extra = {"GIT_CEILING_DIRECTORIES": str(self.root.parent)}
        self.cfg = self.mk_cfg()

    def run_cli(self, *args, cwd=None, sid=None):
        env = base_env(sid, **self.env_extra)
        p = subprocess.run([sys.executable, "-S", str(SCRIPT), *args], cwd=cwd or self.root,
                           capture_output=True, text=True, encoding="utf-8", env=env)
        return p.returncode, p.stdout, p.stderr

    def mk_cfg(self, base=None, **kw):
        base = base or self.root
        d = dict(handoffs_dir=".tmp/handoffs", keep_referenced=[{"path": "issues/open", "required": False}],
                 release={"closed_dirs": ["closed", "withdrawn"]})
        d.update(kw)
        c = base / ".claude" / "handoff-lifecycle.json"
        c.parent.mkdir(parents=True, exist_ok=True)
        c.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        return c

    def issue(self, rel, text):
        f = self.root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
        return f

    def release(self, issue_rel, *extra):
        return self.run_cli("release", "--issue", issue_rel, "--config", str(self.cfg), *extra)

    def write_tracker(self, sources):
        t = self.root / ".claude" / "issue-tracker.json"
        t.write_text(json.dumps({"sources": sources}, ensure_ascii=False), encoding="utf-8")

    @property
    def released_dir(self):
        return self.root / ".tmp" / "archive" / "handoffs" / "released"


class TestReleaseCandidates(ReleaseBase):
    def test_H1_candidates_from_handoff_field_and_issue_frontmatter_only(self):
        self.write_tracker([{"type": "md_dirs", "root": "issues", "active": ["open"], "closed": ["closed"]}])
        a = self.mk("a.md")
        b = self.mk("b.md")
        c = self.mk("c.md", hbody(issue="issues/closed/0001.md"))
        d = self.mk("d.md", hbody(issue="0001.md"))
        e = self.mk("e.md", body(extra="issue 0001 の続き。0001.md を参照\n"))
        self.issue("issues/closed/0001.md",
                   f"---\nlatest_handoff: .tmp/handoffs/b.md\n---\n# Issue 0001\n\n"
                   f"**最新 handoff**: {a}\n\n本文で e.md に触れる\n")
        rc, out, err = self.release("issues/closed/0001.md")
        self.assertEqual(rc, 0, err)
        for f in (c, d):
            self.assertFalse(f.exists(), f.name)
        # CR-50: 課題の handoff 欄だけでは消さず、理由を出して残す
        for f in (a, b):
            self.assertTrue(f.exists(), f.name)
            self.assertRegex(out, r"(?m)^残す（課題の handoff 欄にあるが.*: " + re.escape(f.name) + "$")
        # CR-60: close した issue の handoff は使い終わったものとして退避せず削除する
        self.assertFalse(self.released_dir.exists())
        self.assertTrue(e.exists())
        self.assertNotIn("e.md", out)

    def test_H1b_other_repo_path_is_not_candidate_and_quoted_paths_are_parsed(self):
        other = Path(tempfile.mkdtemp())
        try:
            ohd = other / ".tmp" / "handoffs"; ohd.mkdir(parents=True)
            ox = ohd / "x.md"; ox.write_text(body(), encoding="utf-8")
            sp = self.mk("with space.md")
            bt = self.mk("bt.md")
            qt = self.mk("qt.md")
            self.issue("issues/closed/0002.md",
                       f"# Issue 0002\n\n最新 handoff: {ox}\n最新 handoff（前回）: <.tmp/handoffs/with space.md>\n"
                       f"最新 handoff: `.tmp/handoffs/bt.md`\n最新 handoff: \".tmp/handoffs/qt.md\"\n")
            rc, out, err = self.release("issues/closed/0002.md")
            self.assertEqual(rc, 0, err)
            self.assertTrue(ox.exists())
            self.assertIn("別 repo", out)
            # CR-50: 欄だけでは消さない。欄のパスを読めた事は「残す」の行に名前が出る事で見る
            for f in (sp, bt, qt):
                self.assertTrue(f.exists(), f.name)
                self.assertRegex(out, r"(?m)^残す（課題の handoff 欄にあるが.*: " + re.escape(f.name) + "$")
            self.assertFalse(self.released_dir.exists())
        finally:
            shutil.rmtree(other, ignore_errors=True)

    def test_H1c_bare_file_name_in_handoff_field_is_resolved_in_handoffs_dir(self):
        h = self.mk("2026-11-01-x.md")
        self.issue("issues/closed/0012.md", "# x\n\n最新 handoff: 2026-11-01-x.md\n")
        rc, out, err = self.release("issues/closed/0012.md")
        self.assertEqual(rc, 0, err)
        self.assertTrue(h.exists())
        self.assertRegex(out, r"(?m)^残す（課題の handoff 欄にあるが.*: 2026-11-01-x\.md$")
        self.assertNotIn("対象外", out)

    def test_H2_referenced_in_progress_and_received_are_kept_with_reason(self):
        r = self.mk("ref.md", hbody(issue="issues/closed/0003.md"))
        w = self.mk("wip.md", "---\nissue: issues/closed/0003.md\nwork_status: in_progress\n---\n" + body())
        g = self.mk("got.md", hbody(issue="issues/closed/0003.md"))
        self.receive_at(g, 1)
        self.issue("issues/open/0005.md", "# 別の active な issue\n\n最新 handoff: .tmp/handoffs/ref.md\n")
        self.issue("issues/closed/0003.md",
                   "# Issue 0003\n\n最新 handoff: .tmp/handoffs/ref.md\n最新 handoff: .tmp/handoffs/wip.md\n"
                   "最新 handoff: .tmp/handoffs/got.md\n")
        rc, out, err = self.release("issues/closed/0003.md")
        self.assertEqual(rc, 0, err)
        for f in (r, w, g):
            self.assertTrue(f.exists(), f.name)
        kept = {n: [l for l in out.splitlines() if l.startswith("残す") and l.endswith(": " + n)]
                for n in ("ref.md", "wip.md", "got.md")}
        self.assertEqual(kept["ref.md"], ["残す（別の active な issue から参照されている）: ref.md"], out)
        self.assertEqual(kept["wip.md"], ["残す（work_status: in_progress）: wip.md"], out)
        self.assertEqual(kept["got.md"], [f"残す（受領済みで done していない。使い終わったなら done {g.resolve()} を実行する）: got.md"], out)
        self.assertFalse(self.released_dir.exists())

    def test_H3_issue_must_be_in_closed_dirs(self):
        h = self.mk("a.md", hbody(issue="issues/open/0004.md"))
        self.issue("issues/open/0004.md", "# open\n\n最新 handoff: .tmp/handoffs/a.md\n")
        rc, out, err = self.release("issues/open/0004.md")
        self.assertEqual(rc, 2)
        self.assertTrue(h.exists())
        self.assertFalse(self.released_dir.exists())

    def test_H3b_closed_dir_name_comes_from_config(self):
        self.cfg = self.mk_cfg(release={"closed_dirs": ["finished"]})
        h = self.mk("a.md", hbody(issue="issues/finished/0006.md"))
        self.issue("issues/closed/0006.md", "# x\n\n最新 handoff: .tmp/handoffs/a.md\n")
        rc, out, err = self.release("issues/closed/0006.md")
        self.assertEqual(rc, 2)
        self.assertTrue(h.exists())
        self.issue("issues/finished/0006.md", "# x\n\n最新 handoff: .tmp/handoffs/a.md\n")
        rc, out, err = self.release("issues/finished/0006.md")
        self.assertEqual(rc, 0, err)
        self.assertFalse(h.exists())

    def test_H4_untracked_is_deleted_and_released_is_untouched(self):
        h = self.mk("a.md", hbody(issue="issues/closed/0007.md"))
        self.released_dir.mkdir(parents=True)
        (self.released_dir / "a.md").write_text("先にあった", encoding="utf-8")
        self.issue("issues/closed/0007.md", "# x\n\n最新 handoff: .tmp/handoffs/a.md\n")
        rc, out, err = self.release("issues/closed/0007.md")
        self.assertEqual(rc, 0, err)
        self.assertFalse(h.exists())
        self.assertEqual((self.released_dir / "a.md").read_text(encoding="utf-8"), "先にあった")
        self.assertFalse((self.released_dir / "a-1.md").exists())

    @unittest.skipUnless(GIT, "git が無い")
    def test_H4b_git_tracked_is_deleted_and_staged(self):
        self.cfg = self.mk_cfg(git_tracked=True)
        git(self.root, "init", "-q")
        (self.root / ".gitignore").write_text(".tmp/handoff-ledger.json\n", encoding="utf-8")
        h = self.mk("a.md", hbody(issue="issues/closed/0008.md"))
        self.issue("issues/closed/0008.md", "# x\n\n最新 handoff: .tmp/handoffs/a.md\n")
        git(self.root, "add", "-A"); git(self.root, "commit", "-qm", "x")
        rc, out, err = self.release("issues/closed/0008.md")
        self.assertEqual(rc, 0, err)
        self.assertFalse(h.exists())
        self.assertRegex(git(self.root, "status", "--porcelain"), r"(?m)^D  .tmp/handoffs/a.md$")
        self.assertIn("staged:", out)

    def test_H4c_git_unavailable_with_git_tracked_still_deletes(self):
        self.cfg = self.mk_cfg(git_tracked=True)
        h = self.mk("a.md", hbody(issue="issues/closed/0009.md"))
        self.issue("issues/closed/0009.md", "# x\n\n最新 handoff: .tmp/handoffs/a.md\n")
        rc, out, err = self.release("issues/closed/0009.md")
        self.assertEqual(rc, 9, err)
        self.assertFalse(h.exists())
        self.assertFalse(self.released_dir.exists())
        self.assertIn("警告: git を呼べないので stage しない", err)

    def test_H3c_missing_issue_is_exit_2(self):
        rc, out, err = self.release("issues/closed/nope.md")
        self.assertEqual(rc, 2)

    def test_H7_closed_names_come_from_issue_tracker_when_present(self):
        self.cfg = self.mk_cfg(release={"closed_dirs": ["closed"]})
        self.write_tracker([{"type": "md_dirs", "root": "issues", "active": ["open"], "closed": ["close"],
                             "merged_dir": "withdrawn"}])
        h = self.mk("a.md", hbody(issue="issues/closed/0010.md"))
        self.issue("issues/closed/0010.md", "# x\n\n最新 handoff: .tmp/handoffs/a.md\n")
        rc, out, err = self.release("issues/closed/0010.md")
        self.assertEqual(rc, 2, "issue-tracker.json があれば release.closed_dirs は使わない")
        self.assertTrue(h.exists())
        self.mk("a.md", hbody(issue="issues/withdrawn/0011.md"))
        self.issue("issues/withdrawn/0011.md", "# x\n\n最新 handoff: .tmp/handoffs/a.md\n")
        rc, out, err = self.release("issues/withdrawn/0011.md")
        self.assertEqual(rc, 0, err)
        self.assertFalse(h.exists())

    def test_H7b_two_sources_are_judged_by_the_owning_source(self):
        self.write_tracker([
            {"type": "md_dirs", "root": "issuesA", "active": ["open"], "closed": ["closed"]},
            {"type": "md_dirs", "root": "issuesB", "active": ["open"], "closed": ["done"]},
        ])
        h = self.hd / "a.md"
        for rel in ("issuesB/closed/x.md", "issuesA/done/z.md"):
            self.mk("a.md", hbody(issue=rel))
            self.issue(rel, "# x\n\n最新 handoff: .tmp/handoffs/a.md\n")
            rc, out, err = self.release(rel)
            self.assertEqual(rc, 2, rel)
            self.assertTrue(h.exists(), rel)
        self.mk("a.md", hbody(issue="issuesB/done/y.md"))
        self.issue("issuesB/done/y.md", "# y\n\n最新 handoff: .tmp/handoffs/a.md\n")
        rc, out, err = self.release("issuesB/done/y.md")
        self.assertEqual(rc, 0, err)
        self.assertFalse(h.exists())


WIN = os.name == "nt"


class TestReleaseNestedState(ReleaseBase):
    """N: 状態ディレクトリの深さと、資料を消してよい条件（CR-50）。"""

    LISTED = "残す（課題の handoff 欄にあるが"
    OTHER = "残す（issue: が別の課題を指す"
    SHAPE = "残す（issue: が、この課題の移る前のパスの形でない"
    SAME_NAME = "残す（同じ名前の別の file がある"
    UNSURE = "残す（同じ名前の別の file が無い事を確かめられない"
    NO_TRACKER = "残す（issue-tracker.json が無いので"

    def setUp(self):
        super().setUp()
        self.tracker()
        self.rel = "issues/closed/x.md"  # 片付ける課題。「残す」の行が案内する相対パス

    def src(self, active=("open",), closed=("closed",), root="issues", **kw):
        return dict({"type": "md_dirs", "root": root, "active": list(active), "closed": list(closed)}, **kw)

    def tracker(self, *sources):
        self.write_tracker(list(sources) or [self.src()])

    def no_tracker(self):
        (self.root / ".claude" / "issue-tracker.json").unlink()

    def issues(self, *rels):
        for rel in rels:
            self.issue(rel, "# x\n")

    def h(self, name, issue=None):
        return self.mk(name, hbody(issue=issue))

    def assertReleased(self, rel, *files):
        self.rel = rel
        rc, out, err = self.release(rel)
        self.assertEqual(rc, 0, out + err)
        for f in files:
            self.assertFalse(f.exists(), f.name + "\n" + out)
        return out

    def assertRefused(self, rel, *files):
        rc, out, err = self.release(rel)
        self.assertEqual(rc, 2, out + err)
        for f in files:
            self.assertTrue(f.exists(), f.name + "\n" + out)
        return err

    def assertKept(self, out, f, start, detail=""):
        self.assertTrue(f.exists(), f.name + "\n" + out)
        lines = [l for l in out.splitlines() if l.endswith(": " + f.name)]
        self.assertEqual(len(lines), 1, out)
        self.assertTrue(lines[0].startswith(start), lines[0])
        self.assertIn(f"この課題の物なら、資料の issue: に {self.rel} を書いて release を打ち直す", lines[0])
        self.assertIn(detail, lines[0])

    @contextlib.contextmanager
    def failing(self, path, exc, after=0, stat=False):
        """path を開くか一覧する時（stat=True なら、あるかを調べる時も）に、after 回の後から exc を出す（同じプロセスで動かす時だけ使う）。通った回の list を渡す。"""
        # 一時フォルダは短い名前（8.3 形式）のことがあり、script は解く前と後の両方のパスで開く
        want, seen = {os.path.normcase(str(p)) for p in (Path(path), Path(path).resolve())}, []
        real_open, real_scan, real_stat = Path.open, os.scandir, os.stat

        def hit(p):
            if isinstance(p, int) or os.path.normcase(os.path.abspath(str(p))) not in want:
                return
            seen.append(1)
            if len(seen) > after:
                raise exc(errno.ENOENT if exc is FileNotFoundError else errno.EACCES, "試験で出した誤り", str(p))

        def fake_open(p, *a, **k):
            hit(p)
            return real_open(p, *a, **k)

        def fake_read(p, encoding=None, errors=None):
            with fake_open(p, encoding=encoding, errors=errors) as f:
                return f.read()

        def fake_scan(p="."):
            hit(p)
            return real_scan(p)

        def fake_stat(p, *a, **k):
            if stat:
                hit(p)
            return real_stat(p, *a, **k)
        with mock.patch.object(Path, "open", fake_open), mock.patch.object(Path, "read_text", fake_read), \
                mock.patch("os.scandir", fake_scan), mock.patch("os.stat", fake_stat):
            yield seen

    def path_of(self, rel):
        """文に出るパス（script は config の親を解いた物を基準にする。最後の段の link は解かない）。"""
        return str(self.root.resolve() / rel)

    def outside(self):
        d = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        return d

    @contextlib.contextmanager
    def fresh(self, **params):
        """subTest を、別の一時 repo で動かす（前の形の残りが、後の形の結果を変えないように）。"""
        with self.subTest(**params):
            self.tearDown()
            self.setUp()
            yield

    @contextlib.contextmanager
    def junction(self, rel, target):
        import _winapi
        link = self.root / rel
        link.parent.mkdir(parents=True, exist_ok=True)
        _winapi.CreateJunction(str(target), str(link))
        try:
            yield link
        finally:
            os.rmdir(link)

    @contextlib.contextmanager
    def symlink(self, rel, target):
        link = self.root / rel
        link.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(str(target), str(link), target_is_directory=True)
        except OSError as ex:
            self.skipTest(f"symlink を作れない: {ex}")
        try:
            yield link
        finally:
            os.rmdir(link) if WIN else os.unlink(link)

    def in_process(self, *args):
        m, out, err = _load_module(), io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = m.main([*args, "--config", str(self.cfg)])
        return rc, out.getvalue(), err.getvalue()

    def refusedWhile(self, path, exc, *files, stat=False):
        """path が exc を出す間に release を打つと、2 で止まり何も消えない。標準エラーを返す。"""
        with self.failing(path, exc, stat=stat) as seen:
            rc, out, err = self.in_process("release", "--issue", self.rel)
        self.assertEqual(rc, 2, out + err)
        for f in files:
            self.assertTrue(f.exists(), f.name + "\n" + out)
        self.assertTrue(seen, "誤りを出す所を通っていない")
        return err

    def assertCannotCheck(self, err, rel):
        self.assertIn(f"{self.path_of(rel)} を確かめられない。何も消していない。", err)
        self.assertIn("release を打ち直す", err)

    # ---- 状態の判定（設計 2.1）

    def test_N1_closed_issue_in_subfolders_is_released_and_rerun_is_harmless(self):
        for i, rel in enumerate(("issues/closed/cat/x.md", "issues/closed/a/b/y.md")):
            with self.subTest(rel=rel):
                self.issues(rel)
                self.assertReleased(rel, self.h(f"h{i}.md", rel))
                self.assertReleased(rel)

    def test_N2_two_segment_state_names_work_in_any_source_order(self):
        two = [self.src(), self.src(["open/sub"], ["closed/sub"])]
        for order in (two, two[::-1]):
            with self.subTest(first=order[0]["closed"]):
                self.tracker(*order)
                self.issues("issues/closed/sub/x.md")
                self.assertReleased("issues/closed/sub/x.md", self.h("a.md", "issues/closed/sub/x.md"),
                                    self.h("moved.md", "issues/open/sub/x.md"), self.h("up.md", "issues/open/x.md"))

    def test_N3_open_subfolder_is_refused_in_any_source_order(self):
        two = [self.src(), self.src(["open/sub"], ["closed/sub"])]
        for order in (two, two[::-1]):
            with self.subTest(first=order[0]["closed"]):
                self.tracker(*order)
                self.issues("issues/open/sub/x.md")
                self.assertRefused("issues/open/sub/x.md", self.h("a.md", "issues/open/sub/x.md"))

    def test_N4_active_dir_inside_closed_is_refused(self):
        self.tracker(self.src(["open", "closed/reopened"]))
        self.issues("issues/closed/reopened/x.md")
        self.assertRefused("issues/closed/reopened/x.md", self.h("a.md", "issues/closed/reopened/x.md"))

    def test_N4b_active_dir_of_another_source_inside_closed_is_refused(self):
        two = [self.src(), self.src(["closed/reopened"], ["done"])]
        for order in (two, two[::-1]):
            with self.subTest(first=order[0]["closed"]):
                self.tracker(*order)
                self.issues("issues/closed/reopened/x.md")
                self.assertRefused("issues/closed/reopened/x.md", self.h("a.md", "issues/closed/reopened/x.md"))

    def test_N5_folder_named_closed_inside_open_is_refused(self):
        self.issues("issues/open/closed/x.md")
        self.assertRefused("issues/open/closed/x.md", self.h("a.md", "issues/open/closed/x.md"))

    def test_N6_state_name_pointing_at_or_above_root_is_ignored(self):
        for name, rel in ((".", "issues/other/x.md"), ("..", "issues/other/x.md"),
                          (str(self.root / "issues"), "issues/other/x.md"), ("../archive", "archive/x.md"),
                          (str(self.root / "archive"), "archive/x.md")):
            for field, source in (("closed", self.src(closed=[name])), ("merged_dir", self.src(merged_dir=name))):
                with self.subTest(field=field, name=name):
                    self.tracker(source)
                    self.issues(rel)
                    self.assertRefused(rel, self.h("a.md", rel))

    def test_N6b_absolute_state_name_under_root_is_used(self):
        root = self.root / "issues"
        self.tracker(self.src([str(root / "closed" / "reopened")]))
        self.issues("issues/closed/reopened/x.md")
        self.assertRefused("issues/closed/reopened/x.md", self.h("a.md", "issues/closed/reopened/x.md"))
        for source, rel in ((self.src(closed=[str(root / "closed")]), "issues/closed/x.md"),
                            (self.src(merged_dir=str(root / "merged")), "issues/merged/x.md")):
            with self.subTest(rel=rel):
                self.tracker(source)
                self.issues(rel)
                self.assertReleased(rel, self.h("a.md", rel))

    def test_N6c_active_resolving_to_or_outside_its_root_is_counted(self):
        for root, active in (("issues/closed/reopened", ["."]), ("issues/other", ["../closed/reopened"]),
                             ("issues/other", [str(self.root / "issues" / "closed" / "reopened")])):
            two = [self.src(), self.src(active, ["done"], root=root)]
            for order in (two, two[::-1]):
                with self.subTest(active=active, first=order[0]["root"]):
                    self.tracker(*order)
                    self.issues("issues/closed/reopened/x.md")
                    self.assertRefused("issues/closed/reopened/x.md", self.h("a.md", "issues/closed/reopened/x.md"))

    def test_N6d_state_dir_that_cannot_be_checked_is_refused(self):
        if WIN:
            with self.fresh(case="先の切れた junction"):
                self.tracker(self.src(["open", "reopened"]))
                self.issues("issues/closed/x.md")
                a, gone = self.h("a.md", "issues/closed/x.md"), self.outside()
                with self.junction("issues/reopened", gone):
                    gone.rmdir()
                    err = self.assertRefused("issues/closed/x.md", a)
                self.assertCannotCheck(err, "issues/reopened")
        with self.fresh(case="在るのに無いと言われる root"):
            self.tracker(self.src(), self.src(root="other"))
            self.issues("issues/closed/x.md")
            (self.root / "other").mkdir()
            err = self.refusedWhile(self.root / "other", FileNotFoundError, self.h("a.md", "issues/closed/x.md"), stat=True)
            self.assertCannotCheck(err, "other/open")

    def test_N7_dir_listed_as_both_active_and_closed_is_refused(self):
        a, c = self.src(["closed"], ["done"]), self.src(["open"], ["closed"])
        for name, order in (("1 つの source", [self.src(["open", "closed"])]),
                            ("merged_dir", [self.src(["open", "closed"], ["done"], merged_dir="closed")]),
                            ("closed が先", [c, a]), ("active が先", [a, c])):
            with self.subTest(order=name):
                self.tracker(*order)
                self.issues("issues/closed/x.md")
                self.assertRefused("issues/closed/x.md", self.h("a.md", "issues/closed/x.md"))

    def test_N13_without_tracker_subfolder_is_refused_with_next_step(self):
        self.no_tracker()
        self.issues("issues/closed/cat/x.md")
        err = self.assertRefused("issues/closed/cat/x.md", self.h("a.md", "issues/closed/cat/x.md"))
        self.assertIn(".claude/issue-tracker.json", err)
        self.assertIn("source", err)

    def test_N18_malformed_sources_are_refused(self):
        def without(key):
            s = self.src()
            del s[key]
            return s
        cases = [("active が無い", [without("active")], "sources[0].active"),
                 ("closed が無い", [without("closed")], "sources[0].closed"),
                 ("active が文字列", [dict(self.src(), active="open")], "sources[0].active"),
                 ("active に空文字", [self.src(["open", ""])], "sources[0].active"),
                 ("closed に数", [self.src(closed=["closed", 1])], "sources[0].closed"),
                 ("merged_dir が数", [self.src(merged_dir=1)], "sources[0].merged_dir"),
                 ("root が無い", [self.src(), without("root")], "sources[1].root"),
                 ("object でない", [self.src(), "x"], "sources[1]"),
                 ("知らない type", [self.src(), dict(self.src(), type="other")], "sources[1].type"),
                 ("root が数", [self.src(root=1)], "sources[0].root"),
                 ("closed が文字列", [dict(self.src(), closed="closed")], "sources[0].closed"),
                 ("closed に空文字", [self.src(closed=["closed", ""])], "sources[0].closed"),
                 ("merged_dir が空文字", [self.src(merged_dir="")], "sources[0].merged_dir"),
                 ("type が無い", [without("type")], "sources[0].type")]
        for name, sources, where in cases:
            with self.subTest(case=name):
                self.tracker(*sources)
                self.issues("issues/closed/x.md")
                err = self.assertRefused("issues/closed/x.md", self.h("a.md", "issues/closed/x.md"))
                self.assertIn(where, err)
                self.assertIn("正しい形: type は md_dirs か json_findings", err)

    def test_N18b_valid_tracker_shapes_are_accepted(self):
        findings = {"type": "json_findings", "path": "f.json", "array": "findings", "id": "id",
                    "title": "t", "status": "status", "closed_values": ["done"]}
        for name, sources, enc in (("json_findings が後ろ", [self.src(), findings], "utf-8"),
                                   ("BOM つき", [self.src()], "utf-8-sig"),
                                   ("active が空の配列", [self.src([])], "utf-8"),
                                   ("closed が空の配列", [self.src(closed=[], merged_dir="closed")], "utf-8")):
            with self.subTest(case=name):
                (self.root / ".claude" / "issue-tracker.json").write_text(json.dumps({"sources": sources}), encoding=enc)
                self.issues("issues/closed/x.md")
                self.assertReleased("issues/closed/x.md", self.h("a.md", "issues/closed/x.md"))

    @unittest.skipUnless(WIN, "大文字と小文字を区別しない Windows だけの試験")
    def test_N19_case_difference_of_state_dir_is_ignored_on_windows(self):
        with self.fresh(state="closed"):
            self.tracker(self.src(closed=["Closed"]))
            self.issues("issues/closed/x.md")
            self.assertReleased("issues/closed/x.md", self.h("a.md", "issues/closed/x.md"))
        with self.fresh(state="active"):
            self.tracker(self.src(["open", "closed/Reopened"]))
            self.issues("issues/closed/reopened/x.md")
            self.assertRefused("issues/closed/reopened/x.md", self.h("a.md", "issues/closed/reopened/x.md"))

    def test_N20_merged_dir_subfolder_is_released(self):
        self.tracker(self.src(merged_dir="merged"))
        self.issues("issues/merged/cat/x.md")
        self.assertReleased("issues/merged/cat/x.md", self.h("a.md", "issues/merged/cat/x.md"))

    def test_N22_closed_dir_inside_active_is_released(self):
        self.tracker(self.src(closed=["open/done"]))
        self.issues("issues/open/done/x.md", "issues/open/y.md")
        with self.subTest(issue="x"):
            self.assertReleased("issues/open/done/x.md", self.h("a.md", "issues/open/done/x.md"))
        with self.subTest(issue="y"):
            self.assertRefused("issues/open/y.md", self.h("b.md", "issues/open/y.md"))

    # ---- 資料を消してよい条件（設計 2.2）

    def test_N8_same_name_issue_in_another_subfolder_keeps_its_handoff(self):
        self.issues("issues/closed/a/x.md", "issues/closed/b/x.md")
        a, b, n = self.h("a.md", "issues/closed/a/x.md"), self.h("b.md", "issues/closed/b/x.md"), self.h("n.md", "x.md")
        out = self.assertReleased("issues/closed/a/x.md", a)
        self.assertKept(out, b, self.OTHER)
        self.assertKept(out, n, self.SAME_NAME)

    def test_N9_same_name_open_issue_keeps_its_handoff(self):
        self.issues("issues/open/x.md", "issues/closed/x.md")
        a = self.h("a.md", "issues/open/x.md")
        self.assertKept(self.assertReleased("issues/closed/x.md"), a, self.OTHER,
                        self.path_of("issues/open/x.md"))

    def test_N10_same_name_in_another_source_root_is_found(self):
        self.tracker(self.src(root="issuesA"), self.src(root="issuesB"))
        self.issues("issuesA/closed/x.md", "issuesB/closed/x.md")
        a = self.h("a.md", "issuesA/open/x.md")
        self.assertKept(self.assertReleased("issuesA/closed/x.md"), a, self.SAME_NAME)

    def test_N11_moved_issue_is_still_matched_by_unique_name(self):
        self.tracker(self.src(), self.src(root="not-yet"))
        self.issues("issues/closed/cat/x.md")
        self.assertReleased("issues/closed/cat/x.md", self.h("a.md", "issues/open/cat/x.md"))

    def test_N11b_issue_moved_between_closed_and_merged_is_released(self):
        self.tracker(self.src(merged_dir="merged"))
        for rel, old in (("issues/closed/x.md", "issues/merged/x.md"), ("issues/merged/y.md", "issues/closed/y.md")):
            with self.subTest(rel=rel, old=old):
                self.issues(rel)
                self.assertReleased(rel, self.h("a.md", old))

    def test_N12_listed_handoff_is_judged_only_by_its_issue_field(self):
        self.issues("issues/closed/b/x.md")
        self.issue("issues/closed/a/x.md", "# x\n\n最新 handoff: .tmp/handoffs/a.md\n最新 handoff: .tmp/handoffs/old.md\n")
        a, old = self.h("a.md", "issues/closed/a/x.md"), self.h("old.md", "issues/open/a/x.md")
        self.assertKept(self.assertReleased("issues/closed/a/x.md", a), old, self.SAME_NAME)

    def test_N12b_listed_handoff_owned_by_another_issue_is_kept(self):
        self.issues("issues/closed/y.md")
        self.issue("issues/closed/x.md", "# x\n\n最新 handoff: .tmp/handoffs/y.md\n最新 handoff: .tmp/handoffs/z.md\n")
        y, z = self.h("y.md", "issues/closed/y.md"), self.h("z.md", "issues/open/z.md")
        out = self.assertReleased("issues/closed/x.md")
        self.assertKept(out, y, self.LISTED, "issues/closed/y.md")
        self.assertKept(out, z, self.LISTED, "issues/open/z.md")

    def test_N24_listed_handoff_without_usable_issue_field_is_kept(self):
        self.issue("issues/closed/x.md", "# x\n\n最新 handoff: .tmp/handoffs/no.md\n最新 handoff: .tmp/handoffs/none.md\n"
                                         "最新 handoff: .tmp/handoffs/empty.md\n\n"
                                         "貼った文:\n\n> 最新 handoff: .tmp/handoffs/locked.md\n")
        no, none, locked = self.h("no.md"), self.h("none.md", "none"), self.h("locked.md", "issues/closed/x.md")
        empty = self.h("empty.md", "")
        with self.failing(locked, PermissionError):
            rc, out, err = self.in_process("release", "--issue", "issues/closed/x.md")
        self.assertEqual(rc, 0, out + err)
        for f, detail in ((no, "無いか読めない"), (none, "指していない: none"), (empty, "無いか読めない")):
            self.assertKept(out, f, self.LISTED, detail)
        self.assertKept(out, locked, "残す（work_status を読めない。")

    def test_N25_release_that_keeps_handoffs_succeeds_and_adds_nothing_to_remind(self):
        self.issues("issues/closed/y.md")
        self.issue("issues/closed/x.md", "# x\n\n最新 handoff: .tmp/handoffs/no.md\n最新 handoff: .tmp/handoffs/y.md\n")
        no, y = self.h("no.md"), self.h("y.md", "issues/closed/y.md")
        out = self.assertReleased("issues/closed/x.md")
        self.assertKept(out, no, self.LISTED)
        self.assertKept(out, y, self.LISTED)
        since = (NOW - timedelta(hours=2)).isoformat()
        rc, out, err = self.run_cli("remind", "--received-since", since, "--now", NOW_S, "--config", str(self.cfg))
        self.assertEqual((rc, out.strip()), (0, ""), err)

    def test_N14_issue_value_that_is_not_the_former_path_is_kept(self):
        other = self.outside()
        (other / "x.md").write_text("# x\n", encoding="utf-8")
        self.issues("issues/closed/x.md")
        exists = self.h("exists.md", str(other / "x.md"))
        rest = [(self.h(f"v{i}.md", v), v) for i, v in enumerate((
            str(other / "open" / "x.md"), "~/other/issues/open/x.md", "https://example.invalid/r/issues/open/x.md",
            "docs/x.md", "issues/open/a.md, issues/open/x.md", "issues/open/0012, issues/open/x.md"))]
        out = self.assertReleased("issues/closed/x.md")
        for f, start, detail in [(exists, self.OTHER, str(other / "x.md"))] + [(f, self.SHAPE, v) for f, v in rest]:
            with self.subTest(file=f.name):
                self.assertKept(out, f, start, detail)

    def test_N14b_root_equal_to_repo_accepts_only_bare_name(self):
        for root in (".", ""):
            with self.subTest(root=root):
                self.tracker(self.src(root=root))
                self.issues("closed/x.md")
                home, bare = self.h("home.md", "~/other/open/x.md"), self.h("bare.md", "x.md")
                self.assertKept(self.assertReleased("closed/x.md", bare), home, self.SHAPE)

    def test_N14c_issue_moved_into_a_new_subfolder_keeps_old_path_matches(self):
        for others in ((), ("issues/closed/b/x.md",)):  # 同じ名前の別の file があっても、行は 1 つで、値の形が先
            with self.subTest(others=others):
                self.issues("issues/closed/cat/x.md", *others)
                a = self.h("a.md", "issues/open/x.md")
                self.assertKept(self.assertReleased("issues/closed/cat/x.md"), a, self.SHAPE)

    def test_N15_without_tracker_only_exact_path_is_released(self):
        self.no_tracker()
        self.issues("issues/closed/x.md")
        for open_exists in (False, True):
            with self.subTest(open_exists=open_exists):
                if open_exists:
                    self.issues("issues/open/x.md")
                exact, old, bare = (self.h("exact.md", "issues/closed/x.md"), self.h("old.md", "issues/open/x.md"),
                                    self.h("bare.md", "x.md"))
                out = self.assertReleased("issues/closed/x.md", exact)
                start, detail = ((self.OTHER, self.path_of("issues/open/x.md")) if open_exists
                                 else (self.NO_TRACKER, "見分けられない: issues/open/x.md"))
                self.assertKept(out, old, start, detail)
                self.assertKept(out, bare, self.NO_TRACKER, "見分けられない: x.md")

    def test_N15b_without_tracker_same_name_in_another_group_is_kept(self):
        self.no_tracker()
        self.issues("issues/a/closed/x.md", "issues/b/open/x.md")
        a = self.h("a.md", "x.md")
        self.assertKept(self.assertReleased("issues/a/closed/x.md"), a, self.NO_TRACKER)

    def test_N16_same_name_outside_state_dirs_is_found(self):
        self.issues("issues/closed/x.md", "issues/notes/deep/x.md")
        a = self.h("a.md", "issues/open/x.md")
        self.assertKept(self.assertReleased("issues/closed/x.md"), a, self.SAME_NAME,
                        self.path_of("issues/notes/deep/x.md"))

    @unittest.skipUnless(WIN, "大文字と小文字を区別しない Windows だけの試験")
    def test_N16b_same_name_with_other_case_is_found_on_windows(self):
        self.issues("issues/closed/x.md", "issues/notes/deep/X.md")
        a = self.h("a.md", "issues/open/x.md")
        self.assertKept(self.assertReleased("issues/closed/x.md"), a, self.SAME_NAME)

    def assertNameOnlyIsKeptWhile(self, rel, exc, stat=False):
        self.issues("issues/closed/x.md")
        exact, old = self.h("exact.md", "issues/closed/x.md"), self.h("old.md", "issues/open/x.md")
        with self.failing(self.root / rel, exc, stat=stat) as seen:
            rc, out, err = self.in_process("release", "--issue", "issues/closed/x.md")
        self.assertEqual(rc, 0, out + err)
        self.assertFalse(exact.exists(), out)
        self.assertKept(out, old, self.UNSURE, self.path_of(rel))
        self.assertTrue(seen, "誤りを出す所を通っていない")

    def test_N17_unreadable_folder_keeps_name_only_matches(self):
        with self.fresh(case="置き場の下のフォルダ"):
            self.issues("issues/locked/z.md")
            self.assertNameOnlyIsKeptWhile("issues/locked", PermissionError)
        for exc in (PermissionError, FileNotFoundError):
            with self.fresh(case="もう 1 つの source の root", exc=exc.__name__):
                self.tracker(self.src(), self.src(root="other"))
                self.issues("other/open/z.md", "other/closed/z.md")
                self.assertNameOnlyIsKeptWhile("other", exc, stat=exc is FileNotFoundError)

    def test_N17b_folder_that_fails_as_not_found_keeps_name_only_matches(self):
        self.issues("issues/locked/z.md")
        self.assertNameOnlyIsKeptWhile("issues/locked", FileNotFoundError, stat=True)

    @unittest.skipUnless(WIN, "junction は Windows だけ")
    def test_N21_links_under_the_root_are_searched_once(self):
        with self.fresh(case="自分の親を指す junction"):
            self.issues("issues/closed/cat/x.md")
            with self.junction("issues/loop", self.root / "issues"):
                self.assertReleased("issues/closed/cat/x.md", self.h("a.md", "issues/open/cat/x.md"))
        with self.fresh(case="外を指す junction"):
            self.issues("issues/closed/cat/x.md")
            ext, a = self.outside(), self.h("a.md", "issues/open/cat/x.md")
            (ext / "x.md").write_text("# x\n", encoding="utf-8")
            with self.junction("issues/ext", ext):
                self.assertKept(self.assertReleased("issues/closed/cat/x.md"), a, self.SAME_NAME)
        with self.fresh(case="root そのものが junction"):
            ext, a = self.outside(), self.h("a.md", "issues/open/cat/x.md")
            with self.junction("issues", ext):
                self.issues("issues/closed/cat/x.md", "issues/notes/x.md")
                out = self.assertReleased("issues/closed/cat/x.md")
            self.rel = str(ext / "closed" / "cat" / "x.md")  # 課題が repo の外に解けるので、案内は絶対パス
            self.assertKept(out, a, self.SAME_NAME, str(ext / "notes" / "x.md"))

    def test_N28_issue_name_is_compared_with_case(self):
        self.issues("issues/closed/x.md")
        a = self.h("a.md", "issues/open/X.md")
        out = self.assertReleased("issues/closed/x.md")
        self.assertTrue(a.exists(), out)
        self.assertNotIn("a.md", out)

    # ---- 読めない時と、途中の失敗

    def test_N23_failure_midway_leaves_the_rest_and_rerun_finishes(self):
        self.issues("issues/closed/x.md")
        files = [self.h("a.md", "issues/closed/x.md"), self.h("b.md", "issues/closed/x.md")]
        before, real, calls = files[0].read_bytes(), Path.unlink, []

        def fake(p, *a, **k):
            calls.append(p)
            if len(calls) == 2:
                raise PermissionError(13, "試験で出した誤り", str(p))
            return real(p, *a, **k)
        with mock.patch.object(Path, "unlink", fake):
            rc, out, err = self.in_process("release", "--issue", "issues/closed/x.md")
        self.assertEqual((rc, out.count("released: ")), (9, 1), out + err)
        self.assertRegex(err, "途中で止まった: .*試験で出した誤り.*release を打ち直す")
        left = [f for f in files if f.exists()]
        self.assertEqual(len(left), 1)
        self.assertEqual(left[0].read_bytes(), before)
        self.assertReleased("issues/closed/x.md", *files)

    def test_N26_unreadable_reference_stops_release_without_deleting(self):
        for name, rel, exc, stat in (("読めない file", "issues/open/y.md", PermissionError, False),
                                     ("一覧できないディレクトリ", "issues/open/sub", PermissionError, False),
                                     ("開くと無いと言われる file", "issues/open/y.md", FileNotFoundError, False),
                                     ("在るのに無いと言われるディレクトリ", "issues/open/sub", FileNotFoundError, True),
                                     ("参照先そのもの", "issues/open", PermissionError, False)):
            with self.fresh(case=name):
                self.issues("issues/closed/x.md", "issues/open/y.md", "issues/open/sub/z.md")
                a = self.h("a.md", "issues/closed/x.md")
                self.assertCannotCheck(self.refusedWhile(self.root / rel, exc, a, stat=stat), rel)
        if WIN:
            with self.fresh(case="先の切れた junction"):
                self.issues("issues/closed/x.md")
                a, gone = self.h("a.md", "issues/closed/x.md"), self.outside()
                with self.junction("issues/open/link", gone):
                    gone.rmdir()
                    err = self.assertRefused("issues/closed/x.md", a)
                self.assertCannotCheck(err, "issues/open/link")

    def test_N26b_what_remind_and_sweep_do_not_stop_on(self):
        """読めない参照先では、remind は止まらない（sweep は止まる。U1）。資料の側は、sweep も止まらない
        （work_status を読めない資料は、理由を出して残す）。台帳が在るかを確かめられない時の sweep は S23。"""
        optional = [{"path": "refs", "required": False}]
        for name, rel, exc, stat, keep in (
                ("参照先の file を読めない", "issues/open/y.md", PermissionError, False, None),
                ("work_status を読めない", ".tmp/handoffs/old.md", PermissionError, False, None),
                ("任意の参照先が通常の file", None, None, False, optional),
                ("台帳が在るのに無いと言われる", ".tmp/handoff-ledger.json", FileNotFoundError, True, None)):
            with self.fresh(case=name):
                self.issues("issues/open/y.md")
                self.issue("refs", "old.md\n")
                self.ledger.write_text('{"received": {}}', encoding="utf-8")
                if keep is not None:
                    self.cfg = self.mk_cfg(keep_referenced=keep)
                old = self.mk("old.md", age_days=40)
                sweeps = "参照先" not in name and "台帳" not in name
                for args in (("remind",), ("sweep", "--apply"))[:1 + sweeps]:
                    with (self.failing(self.root / rel, exc, stat=stat) if rel else contextlib.nullcontext()) as seen:
                        rc, out, err = self.in_process(*args, "--now", NOW_S)
                    if exc is PermissionError:
                        self.assertTrue(seen, "誤りを出す所を通っていない")
                    self.assertEqual(rc, 0, out + err)
                    self.assertIn("old.md", out)
                moved = sweeps and rel is None
                self.assertEqual(old.exists(), not moved, out)
                self.assertEqual((self.root / ".tmp" / "archive" / "handoffs" / "old.md").is_file(), moved, out)

    @unittest.skipUnless(WIN, "junction は Windows だけ")
    def test_N26c_reference_search_reads_each_real_directory_once(self):
        self.issues("issues/closed/x.md", "issues/open/y.md")
        a, real, listed = self.h("a.md", "issues/closed/x.md"), os.scandir, []

        def fake(p="."):
            listed.append(os.path.normcase(str(p)))
            return real(p)
        with self.junction("issues/open/loop", self.root / "issues" / "open"), mock.patch("os.scandir", fake):
            rc, out, err = self.in_process("release", "--issue", "issues/closed/x.md")
        self.assertEqual(rc, 0, out + err)
        self.assertFalse(a.exists(), out)
        self.assertTrue([p for p in listed if p.endswith(os.path.join("issues", "open"))], "参照先を見ていない")
        self.assertEqual([p for p in listed if p.endswith(os.path.join("loop", "loop"))], [])

    def test_N26d_reference_behind_a_link_is_read(self):
        kinds = [("symlink", self.symlink)] + ([("junction", self.junction)] if WIN else [])
        for name, link in kinds:
            with self.fresh(kind=name):
                self.issues("issues/closed/x.md")
                ext, a = self.outside(), self.h("a.md", "issues/open/x.md")
                (ext / "y.md").write_text("続きは a.md を見る\n", encoding="utf-8")
                with link("issues/open/ext", ext):
                    out = self.assertReleased("issues/closed/x.md")
                self.assertTrue(a.exists(), out)
                self.assertIn("残す（別の active な issue から参照されている）: a.md", out)

    def test_N27_unreadable_work_status_keeps_the_handoff(self):
        self.issues("issues/closed/x.md")
        a = self.h("a.md", "issues/closed/x.md")
        with self.failing(a, PermissionError, after=1):
            rc, out, err = self.in_process("release", "--issue", "issues/closed/x.md")
        self.assertEqual(rc, 0, out + err)
        self.assertKept(out, a, "残す（work_status を読めない")

    def test_N29_unreadable_issue_target_keeps_only_that_handoff(self):
        for exc in (PermissionError, FileNotFoundError):
            with self.fresh(exc=exc.__name__):
                self.cfg = self.mk_cfg(keep_referenced=[])  # 既定の issues/open のままだと、参照の検査で先に止まる
                self.issues("issues/open/x.md")
                self.assertNameOnlyIsKeptWhile("issues/open/x.md", exc, stat=True)

    def test_N30_broken_tracker_file_is_refused(self):
        tracker = self.root / ".claude" / "issue-tracker.json"
        self.issues("issues/closed/x.md")
        a = self.h("a.md", "issues/closed/x.md")
        for text in ("{", "[]", "{}", '{"sources": []}', '{"sources": {}}'):
            with self.subTest(text=text):
                tracker.write_text(text, encoding="utf-8")
                err = self.assertRefused("issues/closed/x.md", a)
                self.assertIn("issue-tracker.json", err)
                if text not in ("{", "[]"):
                    self.assertIn("正しい形: sources は、source の object を 1 つ以上並べた配列で書く", err)
        with self.subTest(case="読めない"):
            self.tracker()
            self.assertIn("issue-tracker.json", self.refusedWhile(tracker, PermissionError, a))
        with self.subTest(case="在るのに無いと言われる"):
            a = self.h("a.md", "issues/closed/x.md")
            self.assertCannotCheck(self.refusedWhile(tracker, FileNotFoundError, a, stat=True), ".claude/issue-tracker.json")
        with self.subTest(case="ディレクトリ"):
            a = self.h("a.md", "issues/closed/x.md")
            tracker.unlink()
            tracker.mkdir()
            self.assertIn("issue-tracker.json", self.assertRefused("issues/closed/x.md", a))

    def test_N31_issue_that_is_not_a_readable_file_deletes_nothing(self):
        a = self.h("a.md", "issues/closed/x.md")
        d = self.root / "issues" / "closed" / "x.md"
        d.mkdir(parents=True)
        self.assertRefused("issues/closed/x.md", a)
        d.rmdir()
        self.issues("issues/closed/x.md")
        with self.failing(d, PermissionError):
            rc, out, err = self.in_process("release", "--issue", "issues/closed/x.md")
        self.assertEqual((rc, out, a.exists()), (9, "", True), err)
        self.assertRegex(err, "途中で止まった: .*x.md.*release を打ち直す")

    def test_N32_missing_required_reference_dir_is_refused(self):
        self.issues("issues/closed/x.md", "plain")  # plain は通常の file
        for entry in ({"path": "nope", "required": True}, {"path": "nope"}, {"path": "plain"}):
            with self.subTest(entry=entry):
                self.cfg = self.mk_cfg(keep_referenced=[entry])
                err = self.assertRefused("issues/closed/x.md", self.h("a.md", "issues/closed/x.md"))
                self.assertIn("参照を確かめるディレクトリが無い: " + entry["path"], err)

    def test_N32b_optional_reference_is_skipped_only_when_absent(self):
        def put(path):
            self.cfg = self.mk_cfg(keep_referenced=[{"path": path, "required": False}])
            self.issues("issues/closed/x.md")
            return self.h("a.md", "issues/closed/x.md")
        with self.fresh(case="無い"):
            a = put("refs")
            rc, out, err = self.release("issues/closed/x.md")
            self.assertEqual((rc, a.exists()), (0, False), out + err)
            self.assertIn("警告: 参照を確かめるディレクトリが無いので飛ばす: refs", err)
        with self.fresh(case="通常の file"):
            a = put("refs")
            self.issue("refs", "a.md\n")
            self.assertCannotCheck(self.assertRefused("issues/closed/x.md", a), "refs")
        with self.fresh(case="在るのに無いと言われる"):
            name = "Refs" if WIN else "refs"  # Windows では、設定と実物の大文字と小文字が違っても同じ物
            a = put(name)
            (self.root / "refs").mkdir()
            self.assertCannotCheck(self.refusedWhile(self.root / "refs", FileNotFoundError, a, stat=True), name)

    def test_N33_broken_receipt_ledger_is_refused(self):
        self.issues("issues/closed/x.md")
        a = self.h("a.md", "issues/closed/x.md")
        for text in ("{", "{}", '{"received": []}'):
            with self.subTest(text=text):
                self.ledger.write_text(text, encoding="utf-8")
                self.assertRefused("issues/closed/x.md", a)
        self.ledger.unlink()
        self.receive_at(a, 1)
        with self.subTest(case="読めない"):
            self.refusedWhile(self.ledger, PermissionError, a)
        with self.subTest(case="在るのに無いと言われる"):
            self.assertCannotCheck(self.refusedWhile(self.ledger, FileNotFoundError, a, stat=True), ".tmp/handoff-ledger.json")

    def test_N34_broken_config_is_refused(self):
        self.issues("issues/closed/x.md")
        good = json.loads(self.cfg.read_text(encoding="utf-8"))
        name = self.cfg.name

        def refused(case, cfg, *want, enc="utf-8"):
            with self.subTest(case=case):
                self.cfg.write_text(json.dumps(cfg), encoding=enc)
                err = self.assertRefused("issues/closed/x.md", self.h("a.md", "issues/closed/x.md"))
                for w in want:
                    self.assertIn(w, err)
        refused("object でない", [], name)
        refused("BOM つき", good, name, enc="utf-8-sig")
        with self.subTest(case="読めない"):
            self.cfg.write_text(json.dumps(good), encoding="utf-8")
            self.assertIn(name, self.refusedWhile(self.cfg, PermissionError, self.h("a.md", "issues/closed/x.md")))
        for keep in ({}, "", "issues/open", 1, None,
                     [1], [{}], [{"path": 1}], [{"path": ""}], [""], [{"path": "nope", "required": None}]):
            refused(f"keep_referenced={keep!r}", dict(good, keep_referenced=keep), "keep_referenced",
                    "正しい形: 参照先のディレクトリを、文字列か、path（と required）を持つ object の配列で書く")
        self.no_tracker()
        without = {k: v for k, v in good.items() if k != "release"}
        for rel in (None, [], {}, {"closed_dirs": "closed"}, {"closed_dirs": ["closed", 1]}, {"closed_dirs": []}):
            refused(f"release={rel!r}", without if rel is None else dict(good, release=rel),
                    "closed の名前が分からない", "正しい形: 閉じた状態のディレクトリ名を、空でない文字列の配列で書く")

    def test_N34b_config_without_references_still_releases(self):
        self.issues("issues/closed/x.md", "issues/open/y.md")
        good = json.loads(self.cfg.read_text(encoding="utf-8"))
        without = {k: v for k, v in good.items() if k != "keep_referenced"}
        for name, cfg in (("欄が無い", without), ("空の配列", dict(good, keep_referenced=[])),
                          ("required を省く", dict(good, keep_referenced=[{"path": "issues/open"}]))):
            with self.subTest(case=name):
                self.cfg.write_text(json.dumps(cfg), encoding="utf-8")
                self.assertReleased("issues/closed/x.md", self.h("a.md", "issues/closed/x.md"))

    def test_N35_broken_keep_referenced_stops_every_command_without_changes(self):
        def snapshot():
            return {str(p.relative_to(self.root)): p.read_bytes()
                    for p in (self.root / ".tmp").rglob("*") if p.is_file() and p.suffix != ".lock"}
        for cmd, want in (("receive", 2), ("done", 2), ("sweep", 2), ("remind", 0)):
            with self.fresh(cmd=cmd):
                old, got = self.mk("old.md", age_days=40), self.mk("got.md")
                self.receive_at(got, 1)
                self.cfg = self.mk_cfg(keep_referenced={})
                before = snapshot()
                args = {"receive": [str(old)], "done": [str(got)], "sweep": ["--apply", "--now", NOW_S],
                        "remind": ["--now", NOW_S]}[cmd]
                rc, out, err = self.run_cli(cmd, *args, "--config", str(self.cfg))
                self.assertEqual(rc, want, out + err)
                self.assertIn("keep_referenced", err)
                self.assertEqual("警告" in err, cmd == "remind", err)
                self.assertEqual(snapshot(), before)


class TestSessionAndIssueField(ReleaseBase):
    def test_H5_remind_received_since_lists_only_received_after_and_not_done(self):
        a = self.mk("before.md", hbody(issue="none")); self.receive_at(a, 5)
        b = self.mk("after.md", hbody(issue="none")); self.receive_at(b, 1)
        self.mk("old-unreceived.md", age_days=40)
        since = (NOW - timedelta(hours=2)).isoformat()
        rc, out, err = self.run_cli("remind", "--received-since", since, "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        lines = [l for l in out.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("after.md", lines[0])
        self.assertIn("done", lines[0])
        rc, out, err = self.run_cli("done", str(b))
        rc, out, err = self.run_cli("remind", "--received-since", since, "--now", NOW_S)
        self.assertEqual(out.strip(), "")

    def test_H5b_received_since_boundary_and_timezone(self):
        a = self.mk("same.md", hbody(issue="none")); self.receive_at(a, 2)
        since_same = (NOW - timedelta(hours=2)).isoformat()
        since_other_tz = (NOW - timedelta(hours=2)).astimezone(timezone(timedelta(hours=9))).isoformat()
        since_after = (NOW - timedelta(hours=2) + timedelta(seconds=1)).isoformat()
        for since, expect in ((since_same, 1), (since_other_tz, 1), (since_after, 0)):
            rc, out, err = self.run_cli("remind", "--received-since", since, "--now", NOW_S)
            self.assertEqual(rc, 0, err)
            self.assertEqual(len([l for l in out.splitlines() if "same.md" in l]), expect, since)

    def test_H6_receive_warns_without_issue_field_and_remind_marks_it(self):
        n = self.mk("noissue.md")
        rc, out, err = self.run_cli("receive", str(n), "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertIn("issue:", err)
        y = self.mk("hasissue.md", hbody(issue="none"))
        rc, out, err = self.run_cli("receive", str(y), "--now", NOW_S)
        self.assertEqual(rc, 0, err)
        self.assertNotIn("issue:", err)
        rc, out, err = self.run_cli("remind", "--now", NOW_S)
        ln = [l for l in out.splitlines() if "noissue.md" in l]
        ly = [l for l in out.splitlines() if "hasissue.md" in l]
        self.assertTrue(ln and "issue 未記載" in ln[0], out)
        self.assertTrue(ly and "issue 未記載" not in ly[0], out)


class TestReferenceIndexCost(Base):
    """V18: 大きな repo で remind の参照検査が時間切れになる問題（discovery-log 2026-11-11T20:30）。
    handoff 名を含まない file は語に分けない（読むだけ）ことを、語に分けた回数で確かめる。"""

    def test_V18_files_without_candidate_names_are_not_tokenized(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("hl18", SCRIPT)
        hl = importlib.util.module_from_spec(spec); spec.loader.exec_module(hl)
        d = self.root / "issues" / "open"; d.mkdir(parents=True)
        for i in range(200):
            (d / f"{i:04d}.md").write_text("無関係な本文 lorem ipsum\n" * 50, encoding="utf-8")
        (d / "hit.md").write_text("最新 handoff: .tmp/handoffs/20261101_handoff_x.md\n", encoding="utf-8")
        calls = []

        class Counting:
            def __init__(self, pat):
                self.pat = pat

            def findall(self, text):
                calls.append(1)
                return self.pat.findall(text)
        hl._TOKEN = Counting(hl._TOKEN)
        hl._TOKEN_ASCII = Counting(hl._TOKEN_ASCII)
        tokens = hl._referenced_tokens([d], names={"20261101_handoff_x.md", "20261101_handoff_x"})
        self.assertTrue(hl._is_referenced(Path("20261101_handoff_x.md"), tokens))
        self.assertLessEqual(len(calls), 2, "語に分けるのは名前を含む file だけ")

    def test_V18d_prefilter_applies_up_to_32_names(self):
        d = self.root / "issues" / "open"; d.mkdir(parents=True)
        for i in range(5):
            (d / f"{i}.md").write_text("無関係な本文\n", encoding="utf-8")
        for n, expect_calls in ((32, 0), (33, 10)):
            hl = self._load()
            calls = []

            class Counting:
                def __init__(self, pat):
                    self.pat = pat

                def findall(self, text):
                    calls.append(1)
                    return self.pat.findall(text)
            hl._TOKEN = Counting(hl._TOKEN)
            hl._TOKEN_ASCII = Counting(hl._TOKEN_ASCII)
            names = hl._names_of([Path(f"h{i:03d}.md") for i in range(n)])
            hl._referenced_tokens([d], names=names)
            self.assertEqual(len(calls), expect_calls, n)

    def _load(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("hl18b", SCRIPT)
        hl = importlib.util.module_from_spec(spec); spec.loader.exec_module(hl)
        return hl

    def _remind_calls(self, hl):
        calls = []
        real = hl._referenced_tokens

        def spy(dirs, *args, **kw):
            calls.append(kw.get("names"))
            return real(dirs, *args, **kw)
        hl._referenced_tokens = spy
        cwd = os.getcwd(); os.chdir(self.root)
        try:
            rc = hl.main(["remind", "--keep-referenced", "issues", "--now", NOW_S])
        finally:
            os.chdir(cwd)
        return rc, calls

    def test_V18b_remind_without_old_candidates_does_not_read_references(self):
        d = self.root / "issues" / "open"; d.mkdir(parents=True)
        (d / "i.md").write_text("x", encoding="utf-8")
        self.mk("new.md", age_days=1)
        hl = self._load()
        rc, calls = self._remind_calls(hl)
        self.assertEqual((rc, calls), (0, []))

    def test_V18c_remind_looks_up_only_candidate_names(self):
        d = self.root / "issues" / "open"; d.mkdir(parents=True)
        (d / "i.md").write_text("old.md を参照", encoding="utf-8")
        self.mk("old.md", age_days=60); self.mk("free.md", age_days=60); self.mk("new.md", age_days=1)
        hl = self._load()
        rc, calls = self._remind_calls(hl)
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [{"old.md", "old", "free.md", "free"}])


class TestReleaseUntracked(ReleaseBase):
    """RU: config の release_untracked（1.8.12。CR-102 段 2 の 1-2、設計 rev.2.3）。"""

    def mk(self, name, text=None, **kw):
        # CR-50: 消す根拠は資料の issue: だけなので、既定でこの class の課題のパスを書く
        return super().mk(name, text if text is not None else hbody(issue="issues/closed/0101.md"), **kw)

    def closed_issue(self, n="0101"):
        rel = f"issues/closed/{n}.md"
        self.issue(rel, "# x\n\n最新 handoff: .tmp/handoffs/a.md\n")
        return rel

    def test_RU1_archive_moves_untracked_to_released(self):
        self.cfg = self.mk_cfg(release_untracked="archive")
        h = self.mk("a.md")
        before = h.read_bytes()
        rc, out, err = self.release(self.closed_issue())
        self.assertEqual(rc, 0, err)
        self.assertFalse(h.exists())
        dest = self.released_dir / "a.md"
        self.assertTrue(dest.exists(), out + err)
        self.assertEqual(dest.read_bytes(), before)
        self.assertIn("released:", out)
        self.assertIn("->", out)

    def test_RU2_archive_uses_unique_name_when_exists(self):
        self.cfg = self.mk_cfg(release_untracked="archive")
        self.released_dir.mkdir(parents=True)
        (self.released_dir / "a.md").write_text("先にあった", encoding="utf-8")
        h = self.mk("a.md")
        before = h.read_bytes()
        rc, out, err = self.release(self.closed_issue())
        self.assertEqual(rc, 0, err)
        self.assertFalse(h.exists())
        self.assertEqual((self.released_dir / "a.md").read_text(encoding="utf-8"), "先にあった")
        self.assertTrue((self.released_dir / "a-1.md").exists(), out + err)
        self.assertEqual((self.released_dir / "a-1.md").read_bytes(), before)

    def test_RU3_delete_value_deletes(self):
        self.cfg = self.mk_cfg(release_untracked="delete")
        h = self.mk("a.md")
        rc, out, err = self.release(self.closed_issue())
        self.assertEqual(rc, 0, err)
        self.assertFalse(h.exists())
        self.assertFalse(self.released_dir.exists())
        self.assertIn("（削除）", out)

    def test_RU4_absent_key_deletes(self):
        h = self.mk("a.md")
        rc, out, err = self.release(self.closed_issue())
        self.assertEqual(rc, 0, err)
        self.assertFalse(h.exists())
        self.assertFalse(self.released_dir.exists())
        self.assertIn("（削除）", out)

    @unittest.skipUnless(GIT, "git が無い")
    def test_RU5_archive_git_tracked_still_deleted_and_staged(self):
        self.cfg = self.mk_cfg(git_tracked=True, release_untracked="archive")
        git(self.root, "init", "-q")
        (self.root / ".gitignore").write_text(".tmp/handoff-ledger.json\n", encoding="utf-8")
        h = self.mk("a.md")
        rel = self.closed_issue()
        git(self.root, "add", "-A"); git(self.root, "commit", "-qm", "x")
        rc, out, err = self.release(rel)
        self.assertEqual(rc, 0, err)
        self.assertFalse(h.exists())
        self.assertRegex(git(self.root, "status", "--porcelain"), r"(?m)^D  .tmp/handoffs/a.md$")
        self.assertFalse((self.released_dir / "a.md").exists())

    @unittest.skipUnless(GIT, "git が無い")
    def test_RU6_archive_untracked_in_git_repo_moves(self):
        self.cfg = self.mk_cfg(git_tracked=True, release_untracked="archive")
        git(self.root, "init", "-q")
        (self.root / ".gitignore").write_text(".tmp/\n", encoding="utf-8")
        rel = self.closed_issue()
        git(self.root, "add", "-A"); git(self.root, "commit", "-qm", "x")
        h = self.mk("a.md")
        rc, out, err = self.release(rel)
        self.assertEqual(rc, 0, err)
        self.assertFalse(h.exists())
        self.assertTrue((self.released_dir / "a.md").exists(), out + err)
        self.assertNotIn("staged:", out)

    def test_RU7_archive_git_unavailable_moves_with_warning(self):
        self.cfg = self.mk_cfg(git_tracked=True, release_untracked="archive")
        h = self.mk("a.md")
        rc, out, err = self.release(self.closed_issue())
        self.assertEqual(rc, 9, err)
        self.assertFalse(h.exists())
        self.assertTrue((self.released_dir / "a.md").exists(), out + err)
        self.assertIn("警告: git を呼べないので stage しない", err)

    def test_RU8_invalid_value_is_exit_2_and_no_change(self):
        for bad in ("move", "", True, None):
            with self.subTest(value=bad):
                self.cfg = self.mk_cfg(release_untracked=bad)
                h = self.mk("a.md")
                rc, out, err = self.release(self.closed_issue())
                self.assertEqual(rc, 2, out + err)
                self.assertTrue(h.exists())
                self.assertFalse(self.released_dir.exists())
                self.assertIn("release_untracked", err)
                rc, out, err = self.run_cli("remind", "--config", str(self.cfg), "--now", NOW_S)
                self.assertEqual(rc, 0, out + err)
                self.assertIn("警告:", err)
                self.assertIn("release_untracked", err)
                old = self.mk("old.md", age_days=60)
                rc, out, err = self.run_cli("sweep", "--apply", "--config", str(self.cfg), "--now", NOW_S)
                self.assertEqual(rc, 2, out + err)
                self.assertTrue(old.exists())
                old.unlink()

    def test_RU9_kept_candidates_unaffected_by_archive(self):
        self.cfg = self.mk_cfg(release_untracked="archive")
        w = self.mk("a.md", text="---\nissue: issues/closed/0101.md\nwork_status: in_progress\n---\n" + body())
        rc, out, err = self.release(self.closed_issue())
        self.assertEqual(rc, 0, err)
        self.assertTrue(w.exists())
        self.assertIn("残す（work_status: in_progress）", out)
        self.assertFalse(self.released_dir.exists())
        w.unlink()
        r = self.mk("a.md", text=hbody(issue="issues/closed/0102.md"))
        self.receive_at(r, 1)
        rc, out, err = self.release(self.closed_issue("0102"))
        self.assertEqual(rc, 0, err)
        self.assertTrue(r.exists())
        self.assertIn("残す（受領済みで done していない", out)
        self.assertFalse(self.released_dir.exists())

    def test_RU10_archive_move_failure_keeps_handoff(self):
        self.cfg = self.mk_cfg(release_untracked="archive")
        self.released_dir.parent.mkdir(parents=True)
        self.released_dir.write_text("ディレクトリでない", encoding="utf-8")
        h = self.mk("a.md")
        rc, out, err = self.release(self.closed_issue())
        self.assertEqual(rc, 9, out + err)
        self.assertRegex(err, "途中で止まった: .*released.*release を打ち直す")
        self.assertNotIn("Traceback", err)
        self.assertTrue(h.exists())

    def test_SRC1_repo_has_no_release_untracked(self):
        here = Path(__file__).resolve().parent
        names = [here.name, here.parent.name, here.parent.parent.name, here.parent.parent.parent.name]
        if names != ["scripts", "agent-harness-bootstrap", "skills", ".claude"]:
            self.skipTest("移植元の skill の置き場でないので移植元の config を見ない")
        cfg = here.parents[3] / ".claude" / "handoff-lifecycle.json"
        if not cfg.exists():
            return
        data = json.loads(cfg.read_text(encoding="utf-8"))
        if "source" in data or "source_sha256" in data:
            self.skipTest("写した複製の config（source・source_sha256 がある）なので移植元の検査をしない")
        self.assertIn(data.get("release_untracked", "delete"), ("delete",))


def _load_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("handoff_lifecycle_under_test", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class TestReleaseConfigDiscovery(ReleaseBase):
    """RC: --config 無しの release が repo の config を自動で探す（1.8.36）。設計は変更計画の 4 節のテスト戦略。"""

    REF = "最新 handoff: .tmp/handoffs/a.md\n"
    AUTO = "config を自動で読んだ"
    NEED = "release は config が要る"

    def setUp(self):
        super().setUp()
        self.cfg_path = self.root / ".claude" / "handoff-lifecycle.json"
        (self.root / ".claude" / "issue-tracker.json").write_text(json.dumps(
            {"sources": [{"type": "md_dirs", "root": "issues", "active": ["open"], "closed": ["closed"]}]}), encoding="utf-8")
        self.cfg_path.unlink()
        self.extra_dirs = []

    def tearDown(self):
        for d in self.extra_dirs:
            shutil.rmtree(d, ignore_errors=True)
        super().tearDown()

    def write_cfg(self, **kw):
        d = dict(handoffs_dir=".tmp/handoffs", keep_referenced=[{"path": "issues/open", "required": False}])
        d.update(kw)
        self.cfg_path.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        return self.cfg_path

    def mk(self, name, text=None, **kw):
        # CR-50: 消す根拠は資料の issue: だけなので、既定でこの class の課題のパスを書く
        return super().mk(name, text if text is not None else hbody(issue="issues/closed/0201.md"), **kw)

    def closed(self, text=None):
        return self.issue("issues/closed/0201.md", "# Issue 0201\n\n" + (text or self.REF))

    def open_ref(self):
        return self.issue("issues/open/0202.md", "# Issue 0202\n\n" + self.REF)

    def rel(self, issue, *extra, cwd=None):
        return self.run_cli("release", "--issue", str(issue), *extra, cwd=cwd)

    def outside_handoff(self):
        other = Path(tempfile.mkdtemp())
        self.extra_dirs.append(other)
        hd = other / ".tmp" / "handoffs"
        hd.mkdir(parents=True)
        h = hd / "a.md"
        h.write_text(hbody(issue="issues/closed/0201.md"), encoding="utf-8")
        return h

    def test_RC1_autodiscovered_config_keeps_referenced_handoff(self):
        self.write_cfg()
        a = self.mk("a.md")
        i = self.closed(); self.open_ref()
        rc, out, err = self.rel(i)
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(a.exists(), out + err)
        self.assertIn("残す（別の active な issue から参照されている）: a.md", out)
        self.assertIn(f"{self.AUTO}: {self.cfg_path.resolve()}", err)

    def test_RC2_no_config_is_exit_2_and_keeps_handoff(self):
        a = self.mk("a.md")
        i = self.closed()
        rc, out, err = self.rel(i)
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(a.exists())
        self.assertFalse(self.released_dir.exists())
        self.assertIn(self.NEED, err)
        self.assertIn(str((self.root / ".claude" / "handoff-lifecycle.json").resolve()), err)

    def test_RC3_autodiscovered_release_untracked_archive_moves(self):
        self.write_cfg(release_untracked="archive")
        a = self.mk("a.md"); before = a.read_bytes()
        i = self.closed()
        rc, out, err = self.rel(i)
        self.assertEqual(rc, 0, out + err)
        self.assertFalse(a.exists())
        dest = self.released_dir / "a.md"
        self.assertTrue(dest.exists(), out + err)
        self.assertEqual(dest.read_bytes(), before)

    @unittest.skipUnless(GIT, "git が無い")
    def test_RC4_subdir_of_worktree_reads_root_config(self):
        git(self.root, "init", "-q")
        self.write_cfg()
        a = self.mk("a.md")
        i = self.closed(); self.open_ref()
        rc, out, err = self.rel(i, cwd=self.root / "issues")
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(a.exists(), out + err)
        self.assertIn(f"{self.AUTO}: {self.cfg_path.resolve()}", err)

    def test_RC5_outside_git_parent_config_is_not_read(self):
        self.write_cfg()
        a = self.mk("a.md")
        i = self.closed()
        sub = self.root / "sub"; sub.mkdir()
        rc, out, err = self.rel(i, cwd=sub)
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(a.exists())
        self.assertIn(self.NEED, err)
        self.assertIn(str((sub / ".claude" / "handoff-lifecycle.json").resolve()), err)

    def test_RC6_explicit_config_does_not_autodiscover(self):
        self.write_cfg()
        a = self.mk("a.md")
        i = self.closed(); self.open_ref()
        rc, out, err = self.rel(i, "--config", str(self.cfg_path))
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(a.exists())
        self.assertNotIn(self.AUTO, err)

    def test_RC7_keep_referenced_only_without_config_is_exit_2(self):
        a = self.mk("a.md")
        i = self.closed()
        self.issue("issues/open/0202.md", "# Issue 0202\n\n参照なし\n")
        rc, out, err = self.rel(i, "--keep-referenced", "issues/open")
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(a.exists())
        self.assertIn(self.NEED, err)

    def test_RC8_config_path_is_directory_is_exit_2(self):
        self.cfg_path.mkdir()
        a = self.mk("a.md")
        i = self.closed()
        rc, out, err = self.rel(i)
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(a.exists())
        self.assertIn(self.NEED, err)

    def test_RC9_broken_config_is_exit_2(self):
        self.cfg_path.write_text("{", encoding="utf-8")
        a = self.mk("a.md")
        i = self.closed()
        rc, out, err = self.rel(i)
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(a.exists())
        self.assertIn("config を読めない", err)

    def test_RC10_git_unavailable_reads_cwd_config(self):
        probe = subprocess.run([sys.executable, "-S", "-c",
                                "import subprocess,sys\ntry:\n subprocess.run(['git','--version'],capture_output=True)\n"
                                "except FileNotFoundError:\n sys.exit(3)\nsys.exit(0)"],
                               env=dict(os.environ, PATH=""), capture_output=True)
        if probe.returncode != 3:
            self.skipTest("PATH を空にしても git が見つかる環境")
        self.write_cfg()
        a = self.mk("a.md")
        i = self.closed(); self.open_ref()
        self.env_extra = dict(self.env_extra, PATH="")
        rc, out, err = self.rel(i)
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(a.exists(), out + err)
        self.assertIn(self.AUTO, err)

    @unittest.skipUnless(GIT, "git が無い")
    def test_RC11_config_only_in_subdir_of_worktree_is_exit_2(self):
        git(self.root, "init", "-q")
        sub = self.root / "sub"
        (sub / ".claude").mkdir(parents=True)
        (sub / ".claude" / "handoff-lifecycle.json").write_text(json.dumps({"handoffs_dir": ".tmp/handoffs"}),
                                                               encoding="utf-8")
        a = self.mk("a.md")
        i = self.closed()
        rc, out, err = self.rel(i, cwd=sub)
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(a.exists())
        self.assertIn(self.NEED, err)
        self.assertIn(str((self.root / ".claude" / "handoff-lifecycle.json").resolve()), err)
        self.assertNotIn(str((sub / ".claude" / "handoff-lifecycle.json").resolve()), err)

    def test_RC12_autodiscovered_handoffs_dir_outside_repo_is_exit_2(self):
        h = self.outside_handoff()
        self.write_cfg(handoffs_dir=str(h.parent))
        i = self.closed("最新 handoff: " + str(h) + "\n")
        rc, out, err = self.rel(i)
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(h.exists())
        self.assertIn("repo の外", err)
        self.assertNotIn("released:", out)

    def test_RC13_config_symlink_loop_is_exit_2(self):
        try:
            os.symlink(str(self.cfg_path), str(self.cfg_path))
        except (OSError, NotImplementedError):
            self.skipTest("symlink を作れない環境")
        a = self.mk("a.md")
        i = self.closed()
        rc, out, err = self.rel(i)
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(a.exists())
        self.assertIn(self.NEED, err)

    def test_RC14_explicit_config_outside_handoffs_dir_unchanged(self):
        h = self.outside_handoff()
        self.write_cfg(handoffs_dir=str(h.parent))
        i = self.closed("最新 handoff: " + str(h) + "\n")
        rc, out, err = self.rel(i, "--config", str(self.cfg_path))
        self.assertEqual(rc, 0, out + err)
        self.assertFalse(h.exists(), out + err)
        self.assertIn("released:", out)
        self.assertNotIn("repo の外", err)

    def test_RC15_autodiscovered_config_with_outside_dir_is_exit_2(self):
        h = self.outside_handoff()
        self.write_cfg()
        i = self.closed("最新 handoff: " + str(h) + "\n")
        rc, out, err = self.rel(i, "--dir", str(h.parent))
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(h.exists())
        self.assertIn("repo の外", err)
        self.assertNotIn("released:", out)

    def test_RC16_config_link_outside_worktree_is_exit_2(self):
        h = self.outside_handoff()
        other = h.parent.parent.parent
        real = other / ".claude" / "real.json"
        real.parent.mkdir(parents=True)
        real.write_text(json.dumps({"handoffs_dir": ".tmp/handoffs", "release": {"closed_dirs": ["closed"]}}),
                        encoding="utf-8")
        try:
            os.symlink(str(real), str(self.cfg_path))
        except (OSError, NotImplementedError):
            self.skipTest("symlink を作れない環境")
        i = self.closed("最新 handoff: " + str(h) + "\n")
        rc, out, err = self.rel(i)
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(h.exists(), out + err)
        self.assertIn("作業ツリーの外", err)
        self.assertNotIn("released:", out)

    def test_RC17_config_link_inside_worktree_is_read(self):
        real = self.root / "conf" / "real.json"
        real.parent.mkdir()
        real.write_text(json.dumps({"handoffs_dir": ".tmp/handoffs",
                                    "keep_referenced": [{"path": "issues/open", "required": False}]}), encoding="utf-8")
        try:
            os.symlink(str(real), str(self.cfg_path))
        except (OSError, NotImplementedError):
            self.skipTest("symlink を作れない環境")
        # 解いた先は root/conf/real.json。基準（.claude の親にあたる dir）は root なので、handoffs_dir は root/.tmp/handoffs
        a = self.mk("a.md")
        i = self.closed(); self.open_ref()
        rc, out, err = self.rel(i)
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(a.exists(), out + err)
        self.assertIn("残す（別の active な issue から参照されている）: a.md", out)
        self.assertIn(f"{self.AUTO}: {real.resolve()}", err)

    def test_RC18_config_link_to_worktree_top_file_is_exit_2(self):
        real = self.root / "real.json"
        # handoffs_dir は作業ツリーの中の絶対パス。相対パスの基準（root の親）では keep_referenced が空振りする置き方
        real.write_text(json.dumps({"handoffs_dir": str(self.hd),
                                    "keep_referenced": [{"path": "issues/open", "required": False}],
                                    "release": {"closed_dirs": ["closed"]}}), encoding="utf-8")
        try:
            os.symlink(str(real), str(self.cfg_path))
        except (OSError, NotImplementedError):
            self.skipTest("symlink を作れない環境")
        # 解いた先の基準（.claude の親にあたる dir）は root の親で、作業ツリーの外。handoff 欄は絶対パス
        a = self.mk("a.md")
        i = self.closed("最新 handoff: " + str(a) + "\n"); self.open_ref()
        rc, out, err = self.rel(i)
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(a.exists(), out + err)
        self.assertIn("作業ツリーの外", err)
        self.assertNotIn("released:", out)

    def test_RC19_config_link_with_base_below_worktree_is_exit_2(self):
        deep = self.root / "a" / "b"
        deep.mkdir(parents=True)
        real = deep / "real.json"
        # 相対パスの基準は root/a（作業ツリーの中だが作業ツリーの root と違う）。keep_referenced が空振りする置き方
        real.write_text(json.dumps({"handoffs_dir": str(self.hd),
                                    "keep_referenced": [{"path": "issues/open", "required": False}],
                                    "release": {"closed_dirs": ["closed"]}}), encoding="utf-8")
        try:
            os.symlink(str(real), str(self.cfg_path))
        except (OSError, NotImplementedError):
            self.skipTest("symlink を作れない環境")
        a = self.mk("a.md")
        i = self.closed("最新 handoff: " + str(a) + "\n"); self.open_ref()
        rc, out, err = self.rel(i)
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(a.exists(), out + err)
        self.assertIn("作業ツリーの外", err)
        self.assertNotIn("released:", out)

    def test_RCU1_config_candidates(self):
        m = _load_module()
        self.assertEqual(m._config_candidates(Path("/a/b"), Path("/a")),
                         [Path("/a/.claude/handoff-lifecycle.json")])
        self.assertEqual(m._config_candidates(Path("/a/b"), None),
                         [Path("/a/b/.claude/handoff-lifecycle.json")])

    def test_RCU2_git_toplevel(self):
        m = _load_module()

        class R:
            def __init__(self, rc, out):
                self.returncode, self.stdout, self.stderr = rc, out, ""

        def raise_os(*a):
            raise FileNotFoundError("git")
        cases = [(raise_os, None),
                 (lambda *a: R(128, ""), None),
                 (lambda *a: R(0, "  \n"), None),
                 (lambda *a: R(0, "C:/x/r\n"), Path("C:/x/r"))]
        for fake, want in cases:
            with self.subTest(want=want):
                m._git = fake
                self.assertEqual(m._git_toplevel(Path(".")), want)

    def test_RCU3_is_under(self):
        m = _load_module()
        self.assertTrue(m._is_under(Path("/a/r/x"), Path("/a/r")))
        self.assertTrue(m._is_under(Path("/a/r"), Path("/a/r")))
        self.assertFalse(m._is_under(Path("/a/r-x/y"), Path("/a/r")))
        self.assertFalse(m._is_under(Path("/b/y"), Path("/a/r")))
        if os.name == "nt":
            self.assertTrue(m._is_under(Path("C:\\x"), Path("C:\\")))
            self.assertTrue(m._is_under(Path("c:\\A\\R\\x"), Path("C:\\a\\r")))


class SessionBase(ReleaseBase):
    """CR-234: 受領した会話の ID（session_ids）と、台帳の lock。"""
    SINCE = (NOW - timedelta(hours=1)).isoformat()

    def setUp(self):
        super().setUp()
        self.lock = self.root / ".tmp" / "handoff-ledger.lock"

    def doc(self, name):
        return self.mk(name, hbody(issue="none"))

    def entries(self):
        return {Path(e["path"]).name: e for e in self.load_ledger()["received"].values()}

    def ids(self, name="a.md"):
        return self.entries()[name].get("session_ids")

    def edit(self, change):
        """台帳を、script を通さずに書き換える。change は received の dict を受け取る。"""
        led = self.load_ledger()
        change(led["received"])
        self.ledger.write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")

    def since(self, sid=None, since=None):
        rc, out, err = self.run_cli("remind", "--received-since", since or self.SINCE, "--now", NOW_S, sid=sid)
        self.assertEqual((rc, err), (0, ""))
        return out

    def hold_lock(self):
        """別のプロセスに台帳の lock を持たせる。返した物を free に渡すと外れる。"""
        p = subprocess.Popen([sys.executable, "-S", "-c", HOLDER, str(self.lock)], stdout=subprocess.PIPE,
                             text=True, encoding="utf-8")
        self.addCleanup(self.free, p)
        self.assertEqual(p.stdout.readline().strip(), "ready")
        return p

    def free(self, p):
        p.kill()
        p.wait()
        p.stdout.close()

    def start_waiting(self, *args, sid=None):
        """script を別のプロセスで始め、台帳の lock を待ち始めた合図が届くまで待つ（最長 60 秒）。"""
        p = subprocess.Popen([sys.executable, "-S", "-c", WAITER, str(SCRIPT), *args], cwd=self.root,
                             env=base_env(sid, **self.env_extra), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, encoding="utf-8")

        def cleanup():
            p.kill()
            p.wait()
            p.stdout.close()
            p.stderr.close()
        self.addCleanup(cleanup)
        got = []
        t = threading.Thread(target=lambda: got.append(p.stdout.readline().strip()), daemon=True)
        t.start()
        t.join(60)
        self.assertEqual(got, ["waiting"], "台帳の lock を待たなかった")
        return p

    def finish(self, p):
        out, err = p.communicate(timeout=60)
        return p.returncode, out, err

    def call(self, m, *args, sid=None):
        """読み込んだ script の main を、この試験のプロセスの中で呼ぶ。"""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            os.environ.pop(SID_ENV, None)
            if sid is not None:
                os.environ[SID_ENV] = sid
            rc = m.main(list(args))
        return rc, out.getvalue(), err.getvalue()


class TestSessionIds(SessionBase):
    def test_H8_receive_records_session_id(self):
        f = self.doc("a.md")
        self.receive_at(f, 0, sid="S1")
        e = self.entries()["a.md"]
        self.assertEqual(e.get("session_ids"), ["S1"])
        self.assertEqual(set(e), {"path", "received_at", "sha256", "mtime", "matched_by", "session_ids"})

    def test_H9_unusable_id_is_recorded_as_unknown(self):
        for sid, want in ((None, None), ("", None), ("a b", None), ("x" * 129, None), ("x", "x"), ("x" * 128, "x" * 128)):
            with self.subTest(sid=sid):
                self.ledger.unlink(missing_ok=True)
                self.receive_at(self.doc("a.md"), 0, sid=sid)
                self.assertEqual(self.ids(), [want])

    def test_H10_receiving_again_adds_session_and_keeps_earlier_ones(self):
        f = self.doc("a.md")
        for second, want in (("S1", ["S1"]), ("S2", ["S1", "S2"]), (None, ["S1", None])):
            with self.subTest(second=second):
                self.ledger.unlink(missing_ok=True)
                self.receive_at(f, 1, sid="S1")
                self.receive_at(f, 0, sid=second)
                self.assertEqual(self.ids(), want)
                self.assertEqual(len(self.entries()), 1)
        for name, change in (("欄なし", lambda e: e.pop("session_ids", None)),
                             ("文字列", lambda e: e.update(session_ids="S2")),
                             ("空の一覧", lambda e: e.update(session_ids=[]))):
            with self.subTest(old=name):
                self.edit(lambda rec: [change(e) for e in rec.values()])
                self.receive_at(f, 0, sid="S1")
                self.assertEqual(self.ids(), [None, "S1"])

    def test_H11_only_entries_received_by_others_are_dropped(self):
        others = _load_module()._received_only_by_others
        rows = [["S1"], ["S2"], ["S1", "S2"], ["S2", None], ["S2", 3], ["S2", ""], [], "S2"]
        for sid in ("S1", None):
            for ids in rows:
                with self.subTest(sid=sid, ids=ids):
                    self.assertIs(others({"session_ids": ids}, sid), sid == "S1" and ids == ["S2"])
            self.assertIs(others({}, sid), False)
        self.receive_at(self.doc("a.md"), 0, sid="S2")
        for sid in (None, "a b"):
            self.assertIn("a.md", self.since(sid=sid))

    def test_H12_two_receivers_are_reminded_and_a_third_is_not(self):
        f = self.doc("a.md")
        self.receive_at(f, 0.5, sid="S1")
        self.receive_at(f, 0, sid="S2")
        self.assertIn("a.md", self.since(sid="S1"))
        self.assertIn("a.md", self.since(sid="S2"))
        self.assertEqual(self.since(sid="S3"), "")

    def test_H13_own_receipt_before_start_is_not_listed(self):
        self.receive_at(self.doc("a.md"), 3, sid="S1")
        self.assertEqual(self.since(sid="S1"), "")

    def test_H14_plain_remind_and_done_ignore_session(self):
        f = self.doc("a.md")
        self.receive_at(f, 0, sid="S1")
        rc, out, err = self.run_cli("remind", "--now", NOW_S, sid="S2")
        self.assertEqual(rc, 0, err)
        self.assertIn("受領済みで残っている: a.md", out)
        rc, out, err = self.run_cli("done", str(f), sid="S2")
        self.assertEqual(rc, 0, err)
        self.assertFalse(f.exists())

    def test_H17_entries_without_readable_time_are_skipped(self):
        bad = {"no-time.md": None, "bad-time.md": "x", "empty-time.md": "", "number-time.md": 5}
        for n in (*bad, "ok.md"):
            self.receive_at(self.doc(n), 0, sid="S1")

        def change(rec):
            for e in rec.values():
                n = Path(e["path"]).name
                if n in bad:
                    e["received_at"] = bad[n]
                if n == "no-time.md":
                    del e["received_at"]
        self.edit(change)
        lines = self.since(sid="S1").splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("ok.md", lines[0])


class TestLedgerLock(SessionBase):
    def test_H15_two_sessions_receiving_same_file_are_both_recorded(self):
        f = self.doc("a.md")
        holder = self.hold_lock()
        ps = [self.start_waiting("receive", str(f), "--now", NOW_S, sid=s) for s in ("S1", "S2")]
        self.free(holder)
        for p in ps:
            rc, out, err = self.finish(p)
            self.assertEqual(rc, 0, err)
        self.assertEqual(list(self.entries()), ["a.md"])
        self.assertEqual(sorted(self.ids()), ["S1", "S2"])

    def test_H16_without_lock_nothing_changes_and_it_is_reported(self):
        f = self.doc("a.md")
        self.receive_at(f, 1, sid="S1")
        before = self.ledger.read_bytes()
        m = _load_module()
        self.assertEqual(getattr(m, "LEDGER_LOCK_WAIT", 5), 5, "待ちの既定は 5 秒")
        m.LEDGER_LOCK_WAIT = 0.2

        def check():
            for args, word in ((("receive", str(f), "--now", NOW_S), "受領を記録していない"),
                               (("done", str(f)), "消していない")):
                self.ledger.write_bytes(before)
                self.doc("a.md")
                with self.subTest(args[0]):
                    rc, out, err = self.call(m, *args, sid="S2")
                    self.assertEqual(rc, 8, args)
                    self.assertIn("台帳の lock が取れない", err)
                    self.assertIn(word, err)
                    self.assertEqual(self.ledger.read_bytes(), before)
                    self.assertTrue(f.exists())
        with self.subTest("持たれている"):
            holder = self.hold_lock()
            try:
                check()
            finally:
                self.free(holder)
        with self.subTest("開けない"):
            self.lock.unlink(missing_ok=True)
            self.lock.mkdir()
            check()

    def test_H18_parallel_receives_and_done_of_different_files_all_survive(self):
        a, b, c = (self.doc(n) for n in ("a.md", "b.md", "c.md"))
        self.receive_at(c, 1, sid="S3")
        holder = self.hold_lock()
        ps = [self.start_waiting("receive", str(a), "--now", NOW_S, sid="S1"),
              self.start_waiting("receive", str(b), "--now", NOW_S, sid="S2"),
              self.start_waiting("done", str(c), sid="S3")]
        self.free(holder)
        for p in ps:
            rc, out, err = self.finish(p)
            self.assertEqual(rc, 0, err)
        self.assertEqual({n: e["session_ids"] for n, e in self.entries().items()}, {"a.md": ["S1"], "b.md": ["S2"]})
        self.assertFalse(c.exists())

    def test_H19_lock_of_dead_process_does_not_block(self):
        f = self.doc("a.md")
        self.free(self.hold_lock())
        self.assertTrue(self.lock.exists())
        m = _load_module()
        m.LEDGER_LOCK_WAIT = 1  # 落ちたプロセスの lock を OS が外すまでの、わずかな間を見込む
        for args in (("receive", str(f), "--now", NOW_S), ("done", str(f))):
            rc, out, err = self.call(m, *args, sid="S1")
            self.assertEqual(rc, 0, err)
            self.assertTrue(self.lock.exists(), "lock の file は消さない")

    def test_H20_read_only_commands_do_not_wait_for_lock(self):
        self.receive_at(self.doc("a.md"), 0, sid="S1")
        self.mk("old.md", age_days=40)
        holder = self.hold_lock()
        m = _load_module()
        m.LEDGER_LOCK_WAIT = 0
        d = ("--dir", str(self.hd))
        for args, want in ((("remind", *d, "--received-since", self.SINCE, "--now", NOW_S), "a.md"),
                           (("remind", *d, "--now", NOW_S), "a.md"),
                           (("sweep", *d, "--now", NOW_S), "old.md")):
            with self.subTest(args=args[:1]):
                rc, out, err = self.call(m, *args, sid="S1")
                self.assertEqual(rc, 0, err)
                self.assertIn(want, out)
        self.assertIsNone(holder.poll(), "lock は持たれたまま")

    def test_H21_file_gone_while_waiting_is_exit_2(self):
        a, c = self.doc("a.md"), self.doc("c.md")
        self.receive_at(c, 1, sid="S1")
        for args, gone in ((("receive", str(a), "--now", NOW_S), a), (("done", str(c)), c)):
            with self.subTest(args[0]):
                holder = self.hold_lock()
                try:
                    p = self.start_waiting(*args, sid="S1")
                    gone.unlink()
                    if gone == c:
                        self.edit(lambda rec: rec.clear())
                    before = self.ledger.read_bytes()
                finally:
                    self.free(holder)
                rc, out, err = self.finish(p)
                self.assertEqual(rc, 2, err)
                self.assertEqual(self.ledger.read_bytes(), before)

    def test_H22_failed_replace_keeps_ledger_and_retry_works(self):
        f = self.doc("a.md")
        self.receive_at(f, 1, sid="S1")
        m = _load_module()
        m.LEDGER_LOCK_WAIT = 0
        for args, left in ((("receive", str(f), "--now", NOW_S), ["a.md"]), (("done", str(f)), [])):
            before = self.ledger.read_bytes()
            with mock.patch.object(m.os, "replace", side_effect=PermissionError("使用中")):
                rc, out, err = self.call(m, *args, sid="S1")
            self.assertEqual(rc, 9, out + err)
            self.assertRegex(err, f"途中で止まった: .*使用中.*{args[0]} を打ち直す")
            self.assertEqual("deleted: " in out, args[0] == "done", out)
            self.assertEqual(self.ledger.read_bytes(), before)
            self.assertEqual(f.exists(), bool(left))
            rc, out, err = self.call(m, *args, sid="S1")
            self.assertEqual(rc, 0, err)
            self.assertEqual(list(self.entries()), left)
        self.assertEqual(self.load_ledger()["received"], {})

    def test_H23_done_keeps_entry_added_while_waiting(self):
        c = self.doc("c.md")
        self.receive_at(c, 1, sid="S1")
        holder = self.hold_lock()
        p = self.start_waiting("done", str(c), sid="S1")
        self.edit(lambda rec: rec.update(d=dict(next(iter(rec.values())), path=str(self.hd / "d.md"))))
        self.free(holder)
        rc, out, err = self.finish(p)
        self.assertEqual(rc, 0, err)
        self.assertEqual(list(self.entries()), ["d.md"])

    def test_H24_done_asks_git_before_taking_lock(self):
        f = self.doc("a.md")
        self.receive_at(f, 1, sid="S1")
        cfg = self.mk_cfg(git_tracked=True)
        m = _load_module()
        m.LEDGER_LOCK_WAIT = 0
        asked = []

        def tracked(path):
            with m.ledger_lock(self.ledger, "取れない"):  # git を待つ間も、ほかの会話は lock を取れる
                asked.append(path.name)
            return False
        with mock.patch.object(m, "_git_tracked", tracked):
            rc, out, err = self.call(m, "done", str(f), "--config", str(cfg), sid="S1")
        self.assertEqual((rc, asked), (0, ["a.md"]), err)
        self.assertFalse(f.exists())

    def test_H25_failed_delete_keeps_ledger_and_retry_works(self):
        f = self.doc("a.md")
        self.receive_at(f, 1, sid="S1")
        before = self.ledger.read_bytes()
        m = _load_module()
        m.LEDGER_LOCK_WAIT = 0
        with mock.patch.object(m.Path, "unlink", side_effect=PermissionError("使用中")):
            rc, out, err = self.call(m, "done", str(f), sid="S1")
        self.assertEqual((rc, out), (9, ""), err)
        self.assertRegex(err, "途中で止まった: .*使用中.*done を打ち直す")
        self.assertEqual(self.ledger.read_bytes(), before)
        self.assertTrue(f.exists())
        rc, out, err = self.call(m, "done", str(f), sid="S1")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.load_ledger()["received"], {})


class CleanupBase(SessionBase):
    """CR-255: 片付けの弱い所。課題は issues/closed/x.md、参照先は issues/open。"""
    X = "issues/closed/x.md"
    REFERENCED = "残す（別の active な issue から参照されている）: "

    failing = TestReleaseNestedState.failing
    symlink = TestReleaseNestedState.symlink
    junction = TestReleaseNestedState.junction
    in_process = TestReleaseNestedState.in_process
    outside = TestReleaseNestedState.outside
    fresh = TestReleaseNestedState.fresh
    path_of = TestReleaseNestedState.path_of

    def setUp(self):
        super().setUp()
        self.write_tracker([{"type": "md_dirs", "root": "issues", "active": ["open"], "closed": ["closed"]}])
        self.issue(self.X, "# x\n")
        self.ref("# y\n")

    def h(self, name, **kw):
        """release の対象にも sweep の対象にもなる資料。"""
        return self.mk(name, hbody(issue=self.X), **{"age_days": 40, **kw})

    def ref(self, text, rel="issues/open/y.md", enc="utf-8"):
        f = self.root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(text.encode(enc))
        return f

    def go(self, *args, rc=0):
        got, out, err = self.run_cli(*args, "--config", str(self.cfg))
        self.assertEqual(got, rc, out + err)
        return out if rc == 0 else err

    def go_release(self, *extra, rc=0):
        return self.go("release", "--issue", self.X, *extra, rc=rc)

    def go_sweep(self, *extra, rc=0):
        return self.go("sweep", "--now", NOW_S, *extra, rc=rc)

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() if p.is_file() else None
                for p in (self.root / ".tmp").rglob("*")}


class TestReleaseAndReceiveOverlap(CleanupBase):
    RECEIVED = "残す（受領済みで done していない"

    def test_P1_handoff_received_while_references_are_read_is_kept(self):
        a, m = self.h("a.md"), _load_module()
        real = m._walk_files

        def slow(*args):
            self.receive_at(a, 0, sid="S2")
            return real(*args)
        with mock.patch.object(m, "_walk_files", slow):
            rc, out, err = self.call(m, "release", "--issue", str(self.root / self.X), "--config", str(self.cfg))
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(a.exists(), out)
        self.assertIn(self.RECEIVED, out)
        self.assertEqual(self.ids(), ["S2"])

    def test_P2_handoff_received_while_waiting_for_the_lock_is_kept(self):
        a, b = self.h("a.md"), self.h("b.md")
        self.receive_at(a, 1, sid="S2")
        got = self.load_ledger()
        self.edit(lambda rec: rec.clear())
        holder = self.hold_lock()
        p = self.start_waiting("release", "--issue", self.X, "--config", str(self.cfg))
        self.ledger.write_text(json.dumps(got), encoding="utf-8")
        self.free(holder)
        rc, out, err = self.finish(p)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual((a.exists(), b.exists()), (True, False), out)
        self.assertIn(self.RECEIVED, out)
        self.assertEqual(self.load_ledger(), got)

    def test_P3_without_the_lock_nothing_is_deleted(self):
        a, m = self.h("a.md"), _load_module()
        self.receive_at(self.doc("other.md"), 1)
        before = self.ledger.read_bytes()
        m.LEDGER_LOCK_WAIT = 0.2

        def check():
            rc, out, err = self.call(m, "release", "--issue", str(self.root / self.X), "--config", str(self.cfg))
            self.assertEqual(rc, 8, out + err)
            self.assertIn("台帳の lock が取れないので、消していない。もう一度 release する", err)
            self.assertTrue(a.exists())
            self.assertEqual(self.ledger.read_bytes(), before)
        with self.subTest("持たれている"):
            holder = self.hold_lock()
            try:
                check()
            finally:
                self.free(holder)
        with self.subTest("開けない"):
            self.lock.unlink(missing_ok=True)
            self.lock.mkdir()
            check()

    def test_P4_release_asks_git_before_taking_the_lock(self):
        a, m = self.h("a.md"), _load_module()
        self.cfg = self.mk_cfg(git_tracked=True)
        m.LEDGER_LOCK_WAIT, asked = 0, []

        def tracked(path):
            with m.ledger_lock(self.ledger, "取れない"):
                asked.append(path.name)
            return False
        with mock.patch.object(m, "_git_tracked", tracked):
            rc, out, err = self.call(m, "release", "--issue", str(self.root / self.X), "--config", str(self.cfg))
        self.assertEqual((rc, asked, a.exists()), (0, ["a.md"], False), out + err)

    @unittest.skipUnless(GIT, "git が無い")
    def test_P5_already_deleted_handoffs_are_staged_when_a_later_one_fails(self):
        self.cfg = self.mk_cfg(git_tracked=True)
        a, b = self.h("a.md"), self.h("b.md")
        git(self.root, "init", "-q")
        git(self.root, "add", "-f", ".tmp/handoffs")
        git(self.root, "commit", "-qm", "x")
        real, calls = Path.unlink, []

        def second_fails(p, *args, **kw):
            calls.append(p)
            if len(calls) == 2:
                raise PermissionError(13, "試験で出した誤り", str(p))
            return real(p, *args, **kw)
        with mock.patch.object(Path, "unlink", second_fails):
            rc, out, err = self.in_process("release", "--issue", str(self.root / self.X))
        self.assertEqual(rc, 9, out + err)
        self.assertRegex(err, "途中で止まった: .*試験で出した誤り.*b.md.*release を打ち直す")
        self.assertEqual((a.exists(), b.exists()), (False, True))
        self.assertEqual(git(self.root, "status", "--porcelain", ".tmp/handoffs"), "D  .tmp/handoffs/a.md\n")

    def during_check(self, change, rc=0):
        """参照の検査の途中で change を 1 回動かして release を打つ。"""
        m = _load_module()
        real = m._walk_files

        def slow(*args):
            change()
            return real(*args)
        with mock.patch.object(m, "_walk_files", slow):
            got, out, err = self.call(m, "release", "--issue", str(self.root / self.X), "--config", str(self.cfg))
        self.assertEqual(got, rc, out + err)
        return out + err

    def test_P10_issue_that_moves_while_references_are_read_stops(self):
        with self.fresh(how="移した"):
            a, issue = self.h("a.md"), self.root / self.X
            (self.root / "issues/open").mkdir(exist_ok=True)
            out = self.during_check(lambda: issue.rename(self.root / "issues/open/x.md"), rc=2)
            self.assertIn("課題の file が動いた", out)
            self.assertTrue(a.exists())
        with self.fresh(how="有無を調べられない"):
            a, issue, m = self.h("a.md"), self.root / self.X, _load_module()
            walk, real, checking = m._walk_files, os.stat, []

            def walked(*args):
                checking.append(1)
                return walk(*args)

            def denied(p, *args, **kw):
                if checking and Path(os.fsdecode(p)).name == "x.md":
                    raise PermissionError(13, "DENIED", str(p))
                return real(p, *args, **kw)
            with mock.patch.object(m, "_walk_files", walked), mock.patch.object(os, "stat", denied):
                rc, out, err = self.call(m, "release", "--issue", str(issue), "--config", str(self.cfg))
            self.assertEqual((rc, a.exists()), (2, True), out + err)
            self.assertIn(f"{self.path_of(self.X)} を確かめられない。何も消していない。", err)

    def test_P11_lock_is_free_while_staging(self):
        self.cfg = self.mk_cfg(git_tracked=True)
        self.h("a.md")
        m, asked = _load_module(), []
        m.LEDGER_LOCK_WAIT = 0

        def staged(*args):
            with m.ledger_lock(self.ledger, "取れない"):
                asked.append(args[1:3])
            return subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(m, "_git_tracked", return_value=True), mock.patch.object(m, "_git", staged):
            rc, out, err = self.call(m, "release", "--issue", str(self.root / self.X), "--config", str(self.cfg))
        self.assertEqual((rc, asked), (0, [("rm", "--cached")]), out + err)

    def test_P7_handoff_rewritten_while_references_are_read_is_kept(self):
        for text, why in ((hbody(issue="issues/open/y.md"), "資料の issue: が変わった"),
                          (hbody(issue="none"), "資料の issue: が変わった"),
                          (hbody(issue=self.X, extra="work_status: in_progress\n"), "work_status: in_progress")):
            with self.fresh(why=text):
                a, b = self.h("a.md"), self.h("b.md")
                out = self.during_check(lambda: a.write_text(text, encoding="utf-8"))
                self.assertEqual((a.exists(), b.exists()), (True, False), out)
                self.assertRegex(out, rf"残す（.*{re.escape(why)}.*: a\.md")

    def test_P7b_handoff_whose_issue_field_becomes_unreadable_is_kept(self):
        a = self.h("a.md")
        with self.failing(a, PermissionError, after=2) as seen:
            rc, out, err = self.in_process("release", "--issue", str(self.root / self.X))
        self.assertEqual((rc, len(seen)), (0, 3), out + err)
        self.assertTrue(a.exists())
        self.assertIn("資料の issue: が変わったか読めなくなった", out)

    GONE = "対象外（もう無い）: a.md"

    def test_P8_handoff_that_disappears_does_not_stop_the_rest(self):
        with self.fresh(when="検査の途中"):
            a, b = self.h("a.md"), self.h("b.md")
            out = self.during_check(a.unlink)
            self.assertIn(self.GONE, out)
            self.assertFalse(b.exists())
        for mode, owner, name in (("delete", Path, "unlink"), ("archive", os, "rename")):
            with self.fresh(when="見直しの後", mode=mode):
                self.cfg = self.mk_cfg(release_untracked=mode)
                a, b = self.h("a.md"), self.h("b.md")
                real = getattr(owner, name)

                def raced(p, *args, **kw):
                    if Path(p).name == "a.md" and Path(p).exists():
                        os.remove(p)
                    return real(p, *args, **kw)
                with mock.patch.object(owner, name, raced):
                    rc, out, err = self.in_process("release", "--issue", str(self.root / self.X))
                self.assertEqual(rc, 0, out + err)
                self.assertIn(self.GONE, out)
                self.assertFalse(b.exists())

    def test_P9_failure_to_stage_does_not_stop_the_rest(self):
        failed = subprocess.CompletedProcess([], 1, "", "MARK")
        for name, how in (("終了コード 1", {"return_value": failed}), ("起動できない", {"side_effect": OSError("MARK")})):
            with self.fresh(how=name):
                self.cfg = self.mk_cfg(git_tracked=True)
                a, b, m = self.h("a.md"), self.h("b.md"), _load_module()
                with mock.patch.object(m, "_git_tracked", return_value=True), mock.patch.object(m, "_git", **how):
                    rc, out, err = self.call(m, "release", "--issue", str(self.root / self.X), "--config", str(self.cfg))
                self.assertEqual((rc, a.exists(), b.exists()), (9, False, False), out + err)
                self.assertEqual(len(re.findall(r"stage できなかった: .*MARK", err)), 2, err)

    def test_P5b_failure_to_stage_does_not_hide_the_failed_deletion(self):
        self.cfg = self.mk_cfg(git_tracked=True)
        self.h("a.md")
        b, m, real = self.h("b.md"), _load_module(), Path.unlink

        def second_fails(p, *args, **kw):
            if p.name == b.name:
                raise PermissionError(13, "DELETE", str(p))
            return real(p, *args, **kw)
        with mock.patch.object(m, "_git_tracked", return_value=True), mock.patch.object(m, "_git", side_effect=OSError("STAGE")), \
                mock.patch.object(Path, "unlink", second_fails):
            rc, out, err = self.call(m, "release", "--issue", str(self.root / self.X), "--config", str(self.cfg))
        self.assertEqual(rc, 9, out + err)
        self.assertRegex(err, "途中で止まった: .*DELETE.*b.md.*release を打ち直す")
        self.assertRegex(err, "警告: git で stage できなかった: .*a.md: STAGE")

    def test_P6_release_with_nothing_to_delete_does_not_wait_for_the_lock(self):
        self.doc("a.md")
        self.hold_lock()
        m = _load_module()
        m.LEDGER_LOCK_WAIT = 0
        rc, out, err = self.call(m, "release", "--issue", str(self.root / self.X), "--config", str(self.cfg))
        self.assertEqual(rc, 0, err)
        self.assertIn("片付ける handoff は無い", out)


class TestReferenceNames(CleanupBase):
    ODD = ("a (1).md", "my plan.md", "[x]y.md", "a&b.md", "ガイド.md", "--.md")

    def test_Q1_release_keeps_names_it_cannot_check(self):
        for name in self.ODD:
            for text in (f"続きは {name}\n", "無関係\n"):
                for extra in (("--dry-run",), ()):
                    with self.fresh(name=name, text=text, extra=extra):
                        f = self.h(name)
                        self.ref(text)
                        out = self.go_release(*extra)
                        self.assertTrue(f.exists(), out)
                        self.assertRegex(out, "残す（.*確かめきれない.*receive して done する）: " + re.escape(name))

    def test_Q8_only_special_names_need_no_check(self):
        f, m = self.h("my plan.md"), _load_module()
        self.ref("PK\x03\x04", "issues/open/note.zip")
        self.hold_lock()
        m.LEDGER_LOCK_WAIT = 0
        for args in (("release", "--issue", str(self.root / self.X)), ("sweep", "--apply", "--now", NOW_S)):
            rc, out, err = self.call(m, *args, "--config", str(self.cfg))
            self.assertEqual((rc, f.exists()), (0, True), out + err)

    def test_Q2_plain_name_that_is_not_referenced_is_released(self):
        for gap, kept in ((100, True), (101, False)):
            with self.fresh(gap=gap):
                f = self.h("old-1.md")
                self.ref("1-old.md C:\\new % &amp; old-2.md old" + "." * gap + "1\n")
                self.go_release()
                self.assertEqual(f.exists(), kept)

    def test_Q3_sweep_keeps_special_names(self):
        for extra in ((), ("--apply",)):
            with self.fresh(extra=extra):
                odd, plain = [self.h(n) for n in ("my plan.md", "ガイド.md")], self.h("a.md")
                out = self.go_sweep(*extra)
                self.assertEqual([p.exists() for p in odd], [True, True])
                for p in odd:
                    self.assertRegex(out, "残す（.*確かめきれない.*receive して done する）: " + re.escape(p.name))
                self.assertEqual(plain.exists(), not extra)
                self.assertIn("moved: " if extra else "30 日超）: 1 件", out)

    def test_Q4_remind_lists_special_names_separately(self):
        for names, moved in ((("my plan.md", "ガイド.md", "a.md"), 1), (("my plan.md", "ガイド.md"), 0)):
            with self.fresh(names=names):
                for n in names:
                    self.h(n)
                self.ref("続きは my plan.md\n")  # 参照中でも知らせる
                self.h("new plan.md", age_days=1)
                self.go("receive", str(self.h("got plan.md")), "--now", NOW_S)
                lines = [x for x in self.go("remind", "--now", NOW_S).splitlines() if "受領済み" not in x]
                odd = [x for x in lines if "sweep では動かないもの: 2 件" in x]
                self.assertEqual(len(odd), 1, lines)
                self.assertTrue("my plan.md" in odd[0] and "ガイド.md" in odd[0] and "a.md" not in odd[0], odd)
                old = [x for x in lines if "30 日を超えたもの: 1 件（a.md）" in x]
                self.assertEqual((len(old), len(lines)), (moved, 1 + moved), lines)

    def test_Q6_plain_name_is_found_however_it_is_written(self):
        for text in ('{"note": "続き:\\nold_x.md"}', json.dumps("続きはold_x.md"), "?f=handoffs%2Fold_x.md",
                     '"\\343\\203\\242old_x.md"', "_old_x.md_", r"old\_x.md", "OLD_X.MD", "続きは old_x を見る",
                     '{"note": "続き:\\nold_x"}'):
            for go in (self.go_release, lambda: self.go_sweep("--apply")):
                with self.fresh(text=text):
                    f = self.h("old_x.md")
                    self.ref(text + "\n")
                    out = go()
                    self.assertTrue(f.exists(), out)

    NAMES = ("new-release-plan-of-july", "handoff_cleanup_notes_for_july")  # \ の後で \n や \h に見える名前
    AROUND = ("%s", "/c/repo/.tmp/handoffs/%s", r"C:\repo\.tmp\handoffs\%s", "<%s>", '"%s"')
    HYPHENS, UNDERS = "2026-01-02-issue-7-ledger-lock-fix", "20260102_handoff_compare_engines_and_rerun"

    def finds(self, name, data):
        return self.m._named_in(data, {name}) == {name}

    def shapes(self, name, form):
        """名前を含む文の、折り方と飾り。"""
        said = f"see the file {form % (name + '.md')} for details"
        yield "そのまま", said
        yield "大文字", said.upper()
        yield "Markdown", said.replace("_", r"\_").replace("-", r"\-")
        cut = name.rindex("e")  # 語の途中で色が変わる
        yield "色", said.replace(name, name[:cut] + "\x1b[38;2;249;38;114;48;2;39;40;34m" + name[cut:] + "\x1b[0m")
        yield "タグ", said.replace(name, name[:cut] + '<span class="k" style="color:#f92672">' + name[cut:] + "</span>")
        for width in (24, 10):
            lines = textwrap.wrap(said, width)
            self.assertNotIn(name, "\n".join(lines))
            for mark in ("", " " * 30, "> ", "- ", "-", "... ", "[INFO] 2026-01-02 10:11:12 ", "12: "):
                yield f"幅 {width}・{mark!r}", "\n".join(mark + x for x in lines)

    WRITERS = {
        "そのまま": str.encode, "json": lambda t: json.dumps(t).encode(), "json を 2 重": lambda t: json.dumps(json.dumps(t)).encode(),
        "CRLF の json": lambda t: json.dumps(t.replace("\n", "\r\n")).encode(), "repr": lambda t: repr(t).encode(),
        "url": lambda t: urllib.parse.quote(t).encode(), "html": lambda t: html.escape(t).encode(), "shell": lambda t: shlex.quote(t).encode(),
        "UTF-16": lambda t: t.encode("utf-16"), "cp932": lambda t: ("続き" + t).encode("cp932"), "ISO-2022-JP": lambda t: ("続き" + t).encode("iso2022_jp")}

    def test_Q6b_plain_name_is_found_in_what_other_tools_write(self):
        self.m = _load_module()
        for name in (self.HYPHENS, self.UNDERS, *self.NAMES):
            missed = [(form, shape, tool) for form in self.AROUND for shape, text in self.shapes(name, form)
                      for tool, write in self.WRITERS.items() if not self.finds(name, write(text))]
            self.assertEqual(missed, [], name)

    def test_Q6c_folded_name_inside_json_is_found_by_both_commands(self):
        text = json.dumps({"log": textwrap.fill(rf"see C:\repo\{self.UNDERS}.md for details", 24)})
        for go in (self.go_release, lambda: self.go_sweep("--apply")):
            with self.fresh():
                f = self.h(self.UNDERS + ".md")
                self.ref(text, "issues/open/log.jsonl")
                out = go()
                self.assertTrue(f.exists(), out)

    def test_Q11_how_far_and_how_often_a_name_may_be_broken(self):
        self.m = _load_module()
        for gap, found in ((1, True), (100, True), (101, False)):
            for cut in ("ledger", "-ledger", "ger", "r-lock"):  # 語の前と区切りの前（区切りの 1 字も数える）・語の途中の 2 か所
                with self.subTest(gap=gap, cut=cut):
                    at = self.HYPHENS.index(cut)
                    self.assertEqual(self.finds(self.HYPHENS, (self.HYPHENS[:at] + "~" * (gap - cut.endswith("ledger")) + self.HYPHENS[at:]).encode()), found)
        for cut in ("-ledger", "ger"):
            with self.subTest(cut=cut, gap="空白の続き"):  # 1 つに縮めて数える
                self.assertTrue(self.finds(self.HYPHENS, self.HYPHENS.replace(cut, "\n" + " \t" * 60 + cut).encode()))
        for cuts, found in ((("led~ger", "lo~ck"), True), (("l~edg~er",), False)):  # 語ごとに 1 か所まで
            with self.subTest(cuts=cuts):
                text = self.HYPHENS
                for c in cuts:
                    text = text.replace(c.replace("~", ""), c)
                self.assertEqual(self.finds(self.HYPHENS, text.encode()), found)
        self.assertFalse(self.finds(self.HYPHENS, b"2026-01-02-issue-7-lock-ledger-fix"))  # 語の順が違う

    def test_Q12_time_grows_with_the_length_only(self):
        m = self.m = _load_module()
        for name, unit, rest in (("1-1-1-1-1-1-1-1-x", b"1 ", b"x"), ("ttttx-b", rb"\t", b"xb"), ("2026-10-01-cr-1-2-3-x", b"2026-10-01 cr 1 2 3 1 2 3 ", b"x")):
            steps = []
            for n in (2000, 4000):
                looked, real = [], m._word_ends
                with mock.patch.object(m, "_word_ends", lambda *a: looked.append(1) or real(*a)):
                    text = unit * (n // len(unit)) + b"~" * 101 + rest
                    self.assertFalse(m._in_order(text, [w.encode() for w in name.split("-")]))
                steps.append(len(looked))
            with self.subTest(name=name, steps=steps):
                self.assertGreater(steps[0], 100)
                self.assertLessEqual(steps[1], 2.2 * steps[0])

    def test_Q10_ways_of_writing_that_are_not_found(self):
        self.m = _load_module()
        painted = self.UNDERS.replace("compare", "co\x1b[31mmpa\x1b[mre")
        for name, data in (("語の真ん中だけの色", painted.encode()), ("base64", base64.b64encode(self.UNDERS.encode())),
                           ("1 字ずつの符号化", "".join(f"%{ord(c):x}" for c in self.UNDERS).encode())):
            with self.subTest(name):
                self.assertFalse(self.finds(self.UNDERS, data))

    def test_Q9_special_and_plain_names_together(self):
        special, plain = self.h("my plan.md"), self.h("a.md")
        out = self.go_release()
        self.assertEqual((special.exists(), plain.exists()), (True, False), out)

    def test_Q7_name_that_begins_another_name_is_kept(self):
        for name, said in (("old-1.md", "old-10"), ("old-1.md", "old1"), ("memo.md", "memos")):
            with self.fresh(name=name, said=said):
                f = self.h(name)
                self.ref(f"続きは {said}\n")
                self.assertIn(self.REFERENCED + name, self.go_release())
                self.assertTrue(f.exists())


class TestUnreadableReferences(CleanupBase):
    def stopped(self, err, rel, cmd, more=0):
        did = {"release": "消していない", "sweep": "退避していない"}[cmd]
        self.assertIn(f"{self.path_of(rel)} を確かめられない。何も{did}。", err)
        if rel != "refs":  # 参照先の設定の誤りは、今の文のまま
            for part in ("中を開いて資料の名前が無い事を確かめてから", "参照先の外へ移し", "done で消せる"):
                self.assertIn(part, err)
            self.assertEqual(f"同じ物がほかに {more} 件ある" in err, bool(more), err)
        self.assertIn(f"{cmd} を打ち直す", err)

    def both(self, rc=0, dry=False):
        """release と sweep（dry なら、変えない形も）を 1 つずつ返す。"""
        for extra in ((), ("--dry-run",)) if dry else ((),):
            yield "release", functools.partial(self.go_release, *extra, rc=rc)
        for extra in (("--apply",), ()) if dry else (("--apply",),):
            yield "sweep", functools.partial(self.go_sweep, *extra, rc=rc)

    def test_U1_sweep_stops_on_a_reference_it_cannot_read(self):
        cases = (("file", "issues/open/y.md", PermissionError), ("ディレクトリ", "issues/open/sub", PermissionError),
                 ("開くと無いと言われる file", "issues/open/y.md", FileNotFoundError), ("任意の参照先が通常の file", "refs", None))
        for name, rel, exc in cases:
            for extra in ((), ("--apply",)):
                with self.fresh(case=name, extra=extra):
                    self.ref("z\n", "issues/open/sub/z.md")
                    if exc is None:
                        self.ref("a.md\n", "refs")
                        self.cfg = self.mk_cfg(keep_referenced=[{"path": "refs", "required": False}])
                    self.h("a.md")
                    before = self.snapshot()
                    with (self.failing(self.root / rel, exc) if exc else contextlib.nullcontext([1])) as seen:
                        rc, out, err = self.in_process("sweep", "--now", NOW_S, *extra)
                    self.assertTrue(seen, "誤りを出す所を通っていない")
                    self.assertEqual(rc, 2, out + err)
                    self.assertEqual(self.snapshot(), before)
                    self.stopped(err, rel, "sweep")

    def raw(self, data, rel):
        f = self.root / rel
        f.write_bytes(data)
        return f

    def test_U2_references_are_read_in_any_encoding(self):
        pyc = b"\xa7\x0d\r\n" + b"\x01\x02" * 8
        texts = {"cp932": lambda t: f"続きは、{t}。".encode("cp932"), "UTF-16": lambda t: f"続きは、{t}。".encode("utf-16"),
                 "UTF-16 の BE": lambda t: f"\ufeff続きは、{t}。".encode("utf-16-be"),
                 "BOM の無い UTF-16": lambda t: f"続き {t} を見る".encode("utf-16-le"), "BOM の無い UTF-16 の英文": lambda t: f"see {t}".encode("utf-16-be"),
                 "ISO-2022-JP": lambda t: f"続きは、{t}。".encode("iso2022_jp"), "混ざった物": lambda t: "続き\n".encode() + f"続き {t}".encode("cp932"),
                 "NUL の混ざったログ": lambda t: f"続き\0\0{t}\0".encode(), "pyc": lambda t: pyc + t.encode(),
                 **{f"制御文字 {c!r}": lambda t, c=c: f"続き{c}x {t}{c}".encode() for c in "\a\b\t\v\f\r\x1b"}}
        for name, enc in texts.items():
            for said, kept in (("a-1.md", True), ("b-2.md", False)):
                for cmd, go in self.both():
                    with self.fresh(enc=name, said=said, cmd=cmd):
                        f = self.h("a-1.md")
                        self.raw(enc(said), "issues/open/note" + (".pyc" if name == "pyc" else ".log"))
                        out = go()
                        self.assertEqual(f.exists(), kept, out)

    @staticmethod
    def png(*chunks):
        body = b"".join(len(d).to_bytes(4, "big") + k + d + b"CRC_" for k, d in (*chunks, (b"IDAT", b"\1\2\3"), (b"IEND", b"")))
        return b"\x89PNG\r\n\x1a\n" + body

    def test_U7_file_that_cannot_be_searched_stops(self):
        bmp = b"BM" + b"\1\0\2\0\3\0" * 4
        cases = {"z.zip": b"PK\3\4" + b"x" * 9, "z.gz": b"\x1f\x8b\x08\0x", "z.pdf": b"%PDF-1.7\n", "z.gif": b"GIF89a\1\2", "z.bmp": bmp,
                 "z.txt": "続きは、a.md。".encode("utf-16-le"), "zTXt.png": self.png((b"zTXt", b"k\0\0x")),
                 "iCCP.png": self.png((b"iCCP", b"k\0\0x")), "iTXt.png": self.png((b"iTXt", b"k\0\1\0\0\0x")), "cut.png": self.png()[:20], "long.png": b"\x89PNG\r\n\x1a\n\xff\xff\xff\xffIDATx",
                 "z.pyc": b"\1\2\3\4", **{f"{c:02x}.log": b"log" + bytes([c]) for c in (0x06, 0x0e, 0x1a, 0x1c)}}  # 文章に出る字のすぐ外
        for name, data in cases.items():
            for cmd, go in self.both(rc=2, dry=True):
                with self.fresh(name=name, cmd=cmd):
                    self.h("a.md")
                    self.raw(data, "issues/open/" + name)
                    before = self.snapshot()
                    self.stopped(go(), "issues/open/" + name, cmd)
                    self.assertEqual(self.snapshot(), before)
        with self.fresh(name="2 件"):
            self.h("a.md")
            self.raw(b"%PDF", "issues/open/1.pdf")
            self.raw(b"%PDF", "issues/open/2.pdf")
            self.stopped(self.go_release(rc=2), "issues/open/1.pdf", "release", more=1)

    def test_U8_image_is_searched_and_warned(self):
        itxt = (b"iTXt", b"k\0\0\0\0\0a-1.md")
        images = {"1.png": (self.png(), self.png(itxt)), "2.jpg": (b"\xff\xd8\xff\1\2", b"\xff\xd8\xff\1\2a-1.md"),
                  "3.webp": (b"RIFF\1\2\3\4WEBPx", b"RIFF\1\2\3\4WEBPx a-1.md")}
        for named in (None, *images):
            for cmd, args in (("release", ("release", "--issue", self.X)), ("sweep", ("sweep", "--apply", "--now", NOW_S))):
                with self.fresh(named=named, cmd=cmd):
                    f = self.h("a-1.md")
                    (self.root / "issues/open/sub").mkdir(parents=True)
                    self.raw(images["1.png"][0], "issues/open/sub/4.png")
                    for name, data in images.items():
                        self.raw(data[name == named], "issues/open/" + name)
                    rc, out, err = self.run_cli(*args, "--config", str(self.cfg))
                    self.assertEqual((rc, f.exists()), (0, named is not None), out + err)
                    told = [x for x in err.splitlines() if "画像に描かれた字は照らしていない" in x]
                    self.assertEqual(len(told), 1, err)
                    self.assertIn(f"{self.path_of('issues/open')}: 1.png、2.jpg、3.webp", told[0])
                    self.assertIn(f"{self.path_of('issues/open/sub')}: 4.png", told[0])
        with self.fresh(named="画像なし"):
            self.h("a-1.md")
            self.assertNotIn("画像", self.run_cli("release", "--issue", self.X, "--config", str(self.cfg))[2])

    def test_U9_memory_error_stops(self):
        self.h("a.md")
        m, real = _load_module(), Path.read_bytes

        def read(p):
            if p.name == "y.md":
                raise MemoryError
            return real(p)
        with mock.patch.object(Path, "read_bytes", read):
            rc, out, err = self.call(m, "release", "--issue", str(self.root / self.X), "--config", str(self.cfg))
        self.assertEqual(rc, 2, out + err)
        self.stopped(err, "issues/open/y.md", "release")

    def test_U9b_named_pipe_stops_without_being_opened(self):
        """Windows では名前付きパイプを file の置き場に作れないので、種類の答えだけを代役にする。"""
        self.h("a.md")
        pipe, m, real, read = self.raw(b"x", "issues/open/pipe"), _load_module(), os.stat, Path.read_bytes
        opened = []

        def kind(p, *args, **kw):
            st = real(p, *args, **kw)
            return os.stat_result((S_IFIFO | 0o600, *st[1:])) if Path(os.fsdecode(p)).name == "pipe" else st
        with mock.patch.object(os, "stat", kind), \
                mock.patch.object(Path, "read_bytes", lambda p: opened.append(p.name) or read(p)):
            rc, out, err = self.call(m, "release", "--issue", str(self.root / self.X), "--config", str(self.cfg))
        self.assertEqual(rc, 2, out + err)
        self.assertNotIn(pipe.name, opened)
        self.stopped(err, "issues/open/pipe", "release")

    def test_U3_every_suffix_is_read(self):
        for rel, enc in (("note.txt", "utf-8-sig"), ("note.log", "utf-8"), ("note.jsonl", "utf-8"), ("note.csv", "utf-8"), ("note.html", "utf-8"), ("note", "utf-8")):
            for cmd, go in self.both():
                with self.fresh(rel=rel, cmd=cmd):
                    a, b = self.h("a-1.md"), self.h("b-2.md")
                    self.ref("続きは a-1.md\r\n", "issues/open/" + rel, enc)
                    out = go()
                    self.assertEqual((a.exists(), b.exists()), (True, False), out)

    def test_U4_sweep_without_candidates_checks_only_the_setting(self):
        self.ref("%PDF", "issues/open/z.pdf")
        self.h("a.md", age_days=1)
        self.assertIn("退避の候補（未受領で 30 日超）: 0 件", self.go_sweep())
        self.go_sweep("--apply")
        with self.fresh(case="通常の file"):
            self.h("a.md", age_days=1)
            self.ref("x", "refs")
            self.cfg = self.mk_cfg(keep_referenced=[{"path": "refs", "required": False}])
            self.stopped(self.go_sweep(rc=2), "refs", "sweep")
        with self.fresh(case="在るのに無いと言われる"):
            (self.root / "refs").mkdir()
            self.h("a.md", age_days=1)
            self.cfg = self.mk_cfg(keep_referenced=[{"path": "refs", "required": False}])
            with self.failing(self.root / "refs", FileNotFoundError, stat=True) as seen:
                rc, out, err = self.in_process("sweep", "--now", NOW_S)
            self.assertTrue(seen, "誤りを出す所を通っていない")
            self.assertEqual(rc, 2, out + err)
            self.stopped(err, "refs", "sweep")

    def test_U5_remind_still_lists_when_references_cannot_be_read(self):
        self.h("a.md")
        self.ref("本文\n", "issues/open/note.txt", "cp932")
        self.ref("%PDF", "issues/open/z.pdf")
        with self.failing(self.root / "issues/open/y.md", PermissionError) as seen:
            rc, out, err = self.in_process("remind", "--now", NOW_S)
        self.assertTrue(seen, "誤りを出す所を通っていない")
        self.assertEqual(rc, 0, err)
        self.assertIn("未受領で 30 日を超えたもの: 1 件（a.md）", out)

    def test_U6_sweep_reads_references_behind_a_link(self):
        for name, link in [("symlink", self.symlink)] + ([("junction", self.junction)] if WIN else []):
            with self.fresh(kind=name):
                a, ext = self.h("a.md"), self.outside()
                (ext / "z.md").write_text("続きは a.md\n", encoding="utf-8")
                with link("issues/open/ext", ext):
                    self.go_sweep("--apply")
                self.assertTrue(a.exists())


@unittest.skipUnless(WIN, "長さの上限は Windows だけ")
class TestLongReferencePaths(CleanupBase):
    def put(self, text, length, long_dir=False, enc="utf-8"):
        """参照先の下に、全体で length 字のパスの file を置く。long_dir なら、親のディレクトリも 260 字を超える。"""
        d = (self.root / "issues" / "open").resolve()
        while len(str(d)) < (270 if long_dir else 170):
            d = d / ("d" * 40)
        name = "n" * (length - len(str(d)) - 1 - 4) + ".txt"
        f = d / name
        self.assertEqual(len(str(f)), length)
        os.makedirs("\\\\?\\" + str(d), exist_ok=True)
        with open("\\\\?\\" + str(f), "w", encoding=enc) as fh:
            fh.write(text)
        return f

    def tearDown(self):
        shutil.rmtree("\\\\?\\" + str(self.root.resolve()), ignore_errors=True)
        super().tearDown()

    def test_L1_references_in_long_paths_are_read(self):
        for length, long_dir in ((239, False), (240, False), (259, False), (260, False), (300, False), (330, True)):
            for text, kept in (("続きは a.md\n", True), ("無関係\n", False)):
                for go in (self.go_release, lambda: self.go_sweep("--apply")):
                    with self.fresh(length=length, kept=kept):
                        a = self.h("a.md")
                        self.put(text, length, long_dir)
                        out = go()
                        self.assertEqual(a.exists(), kept, out)

    def test_L2_shared_path_gets_its_own_prefix(self):
        m, tail = _load_module(), "\\share\\" + "x" * 240
        self.assertEqual(str(m._openable(Path("\\\\server" + tail))), "\\\\?\\UNC\\server" + tail)

    def test_L3_message_names_the_path_as_written(self):
        self.h("a.md")
        f = self.put("%PDF", 300)
        err = self.go_release(rc=2)
        self.assertIn(f"{f} を確かめられない", err)
        self.assertNotIn("\\\\?\\", err)

    def test_L4_loop_below_a_long_directory_and_dotdot(self):
        import _winapi
        for text, kept in (("続きは a.md\n", True), ("無関係\n", False)):
            with self.fresh(kept=kept):
                a = self.h("a.md")
                self.cfg = self.mk_cfg(keep_referenced=["issues/closed/../open"])
                link = "\\\\?\\" + str(self.put(text, 330, True).parent / "loop")
                _winapi.CreateJunction(str((self.root / "issues" / "open").resolve()), link)
                try:
                    out = self.go_release()
                finally:
                    os.rmdir(link)
                self.assertEqual(a.exists(), kept, out)


class TestConfigTypes(CleanupBase):
    DIRS = (5, 0, False, None, "", [], {}, [1])
    USABLE_DIRS = (0, False, None, "", [], {})  # remind が、今は既定の置き場で一覧を出せている値
    TRACKED = ("false", "true", "", 0, 1, None, [])
    SHAPE = {"handoffs_dir": "正しい形: .tmp/handoffs で終わるパスを、空でない文字列で書く",
             "git_tracked": "正しい形: 引用符を付けずに true か false を書く"}

    def bad(self):
        yield from (("handoffs_dir", v) for v in self.DIRS)
        yield from (("git_tracked", v) for v in self.TRACKED)

    def test_C1_wrong_types_stop_with_a_reason_and_change_nothing(self):
        for key, value in self.bad():
            with self.fresh(key=key, value=value):
                old, got = self.h("old.md"), self.doc("got.md")
                self.receive_at(got, 1)
                self.cfg = self.mk_cfg(**{key: value})
                before = self.snapshot()
                for args in (("receive", str(old)), ("done", str(got)), ("sweep", "--apply", "--now", NOW_S),
                             ("release", "--issue", self.X)):
                    err = self.go(*args, rc=2)
                    self.assertIn(f"config の {key} が不正: {json.dumps(value, ensure_ascii=False)}。{self.SHAPE[key]}", err, args)
                    self.assertNotIn("Traceback", err)
                    self.assertEqual(self.snapshot(), before, args)

    def test_C1b_wrong_type_stops_even_with_a_directory(self):
        self.h("old.md")
        self.cfg = self.mk_cfg(handoffs_dir=5)
        self.assertIn("config の handoffs_dir が不正: 5", self.go_sweep("--apply", "--dir", str(self.hd), rc=2))

    def usable(self):
        yield from (("handoffs_dir", v) for v in self.USABLE_DIRS)
        yield from (("git_tracked", v) for v in self.TRACKED)

    def remind_warned(self, *keys, args=()):
        """remind の標準出力。標準エラーにも欄ごとの警告がある事（Stop の hook が見る）を確かめる。"""
        rc, out, err = self.run_cli("remind", "--now", NOW_S, *args, "--config", str(self.cfg))
        self.assertEqual(rc, 0, err)
        for key in keys:
            self.assertIn(f"警告: config の {key} が不正", err)
        return out

    def test_C2_remind_keeps_listing_and_tells_the_wrong_value(self):
        self.h("old.md")
        self.receive_at(self.doc("got.md"), 1)
        good = self.go("remind", "--now", NOW_S).splitlines()
        self.assertEqual(len(good), 2, good)
        for key, value in self.usable():
            with self.subTest(key=key, value=value):
                self.cfg = self.mk_cfg(**{key: value})
                lines = self.remind_warned(key).splitlines()
                told = [x for x in lines if x.startswith("[handoff] 確かめられなかった: ")]
                self.assertEqual(len(told), 1, lines)
                self.assertIn(f"config の {key} が不正", told[0])
                self.assertEqual([x for x in lines if x not in told], good)

    def test_C6_remind_with_a_directory_or_two_wrong_values(self):
        self.h("old.md")
        good = self.go("remind", "--now", NOW_S).splitlines()
        self.assertEqual(len(good), 1, good)
        for wrong, extra in (({"handoffs_dir": 5}, ("--dir", str(self.hd))), ({"handoffs_dir": None, "git_tracked": "false"}, ())):
            with self.subTest(wrong=wrong):
                self.cfg = self.mk_cfg(**wrong)
                lines = self.remind_warned(*wrong, args=extra).splitlines()
                told = [x for x in lines if x.startswith("[handoff] 確かめられなかった: ")]
                self.assertEqual([k for k in wrong for x in told if f"config の {k} が不正" in x], list(wrong), lines)
                self.assertEqual(len(told), len(wrong), lines)
                self.assertTrue(any("old.md" in x for x in lines), lines)

    def test_C3_remind_tells_a_value_it_cannot_use(self):
        self.h("old.md")
        for value in (5, [1]):
            with self.subTest(value=value):
                self.cfg = self.mk_cfg(handoffs_dir=value)
                rc, out, err = self.run_cli("remind", "--now", NOW_S, "--config", str(self.cfg))
                self.assertEqual(rc, 0, err)
                self.assertEqual(len(out.splitlines()), 1, out)
                self.assertTrue(out.startswith("[handoff] 確かめられなかった: config の handoffs_dir が不正"), out)
                self.assertIn("警告", err)

    def test_C4_received_since_prints_the_same_list(self):
        self.receive_at(self.doc("got.md"), 0)
        args = ("remind", "--received-since", self.SINCE, "--now", NOW_S, "--config", str(self.cfg))
        good = self.run_cli(*args)
        self.assertEqual((good[0], good[2]), (0, ""))
        self.assertIn("got.md", good[1])
        for key, value in (("handoffs_dir", None), ("git_tracked", "false")):
            with self.subTest(key=key):
                self.mk_cfg(**{key: value})
                rc, out, err = self.run_cli(*args)
                self.assertEqual((rc, out), (0, good[1]))
                self.assertIn(f"config の {key} が不正", err)


class TestLeftoverWeakPoints(CleanupBase):
    """CR-219: 1.8.66 の後に残った弱い所（作業中の見分け・sweep と受領の重なり・終了コード 9）。"""
    STOPPED = "途中で止まった: "
    MOVED_ON = "残す（確かめている間に、受領されたか、書き換えられたか、読めなくなった）: "

    UNREADABLE = "残す（work_status を読めない。開いている .*UTF-8 の文章として保存し直して.*receive して done する.*）: a.md"

    def archived(self):
        return sorted(p.name for p in (self.root / ".tmp/archive").rglob("*.md"))

    def sweep_in(self, m, *extra):
        return self.call(m, "sweep", "--now", NOW_S, "--apply", "--config", str(self.cfg), *extra)

    def release_in(self, m, *extra):
        return self.call(m, "release", "--issue", str(self.root / self.X), "--config", str(self.cfg), *extra)

    def sweep_while(self, change, rc=0):
        """参照の検査の途中で change を 1 回動かして sweep --apply を打つ。"""
        m = _load_module()
        real = m._walk_files

        def slow(*args):
            change()
            return real(*args)
        with mock.patch.object(m, "_walk_files", slow):
            got, out, err = self.sweep_in(m)
        self.assertEqual(got, rc, out + err)
        return out + err

    def tracked(self, *names):
        """資料を git で追跡している一時の repo にする。"""
        self.cfg = self.mk_cfg(git_tracked=True)
        files = [self.h(n) for n in names]
        git(self.root, "init", "-q")
        git(self.root, "add", "-f", ".tmp/handoffs")
        git(self.root, "commit", "-qm", "x")
        return files

    def staged(self):
        return sorted(git(self.root, "status", "--porcelain", "--untracked-files=no").splitlines())

    # ---- 作業中の見分け

    IN_PROGRESS = ("work_status: in_progress", 'work_status: "in_progress"', "work_status: 'in_progress'",
                   "work_status: `in_progress`", '"work_status": "in_progress"', "WORK_STATUS: In_Progress",
                   "work_status : in_progress", "work_status:in_progress", "work_status:   in_progress  ",
                   "  work_status: in_progress", "- work_status: in_progress", "work_status:" + " " * 99 + "in_progress", "work_status：in_progress",
                   "work_status: in-progress", 'work_status: "In Progress"', "work_status: inprogress",
                   "work_status: in_progress（続きは次の会話）", "work_status: in_progress続き",
                   'work_status: "in_progress"  # 途中', "work_status: >-\n  in_progress", "work_status: _in_progress_",
                   "- **work_status**: __in_progress__", "| work_status | `in_progress` |", "・work_status: 「in_progress」",
                   "work\\_status: in\\_progress", "work-status: in_progress", "work&#95;status: in&#95;progress", "note: 次は work_status: in_progress にする",
                   "<b>work_status</b>: <code>in_progress</code>", "work_status: done  # not in progress",
                   "| topic | work_status | next_step |\n|---|---|---|\n| x | in_progress | y |",
                   "work_status: in\nprogress", "work\n_status: in_progress", "work_status: 段 2 の実装と試験がまだ終わっていないので、値は in_progress",
                   "work_status:\n  - 段 1: done（試験と審査と公開まで全部済み）\n  - 段 2: in_progress",
                   "in_progress（work_status）", "ｗｏｒｋ＿ｓｔａｔｕｓ：　ｉｎ＿ｐｒｏｇｒｅｓｓ", "- work_status: done\n- 別の段は in progress")

    def test_S1_work_in_progress_is_kept_however_it_is_written(self):
        forms = [(line, "\n", False) for line in self.IN_PROGRESS] + [('work_status: "in_progress"', "\r\n", True)]
        m = _load_module()
        for line, newline, bom in forms:
            with self.fresh(line=line, newline=newline, bom=bom):
                a = self.mk("a.md", hbody(issue=self.X).replace("\n---\n", f"\n{line}\n---\n", 1), age_days=40,
                            newline=newline, bom=bom)
                rc, out, err = self.release_in(m)
                self.assertEqual((rc, a.exists()), (0, True), out + err)
                self.assertIn("残す（work_status: in_progress）: a.md", out)
                rc, out, err = self.sweep_in(m)
                self.assertEqual((rc, a.exists(), out), (0, True, ""), out + err)
                rc, out, err = self.call(m, "remind", "--now", NOW_S, "--config", str(self.cfg))
                self.assertEqual((rc, out), (0, ""), err)

    def test_S1b_file_that_is_not_utf8_text_is_kept(self):
        m = _load_module()
        old = (NOW - timedelta(days=40)).timestamp()
        done, doing = (hbody(issue=self.X, extra=f"work_status: {v}\n") for v in ("done", "in_progress"))
        for name, data in (("cp932", done.encode("cp932")), ("UTF-16", done.encode("utf-16")),
                           ("BOM の無い UTF-16", done.encode("utf-16-le")), ("EBCDIC", "work_status: in_progress".encode("cp037")),
                           ("圧縮", zlib.compress(doing.encode() * 9)),
                           *((f"制御文字 {c!r}", (done + c).encode()) for c in "\x00\x08\x0e\x1b\x1f\x7f")):
            with self.fresh(how=name):
                a, b = self.h("a.md"), self.h("b.md")
                a.write_bytes(data)
                os.utime(a, (old, old))
                for go in (self.sweep_in, self.release_in):
                    rc, out, err = go(m)
                    self.assertEqual((rc, a.exists(), b.exists()), (0, True, False), out + err)
                    self.assertRegex(out, self.UNREADABLE)
        with self.fresh(how="cp932 の作業中"):
            a = self.h("a.md")
            a.write_bytes(doing.encode("cp932"))
            rc, out, err = self.release_in(m)
            self.assertEqual((rc, a.exists()), (0, True), out + err)
            self.assertIn("残す（work_status: in_progress）: a.md", out)

    def test_S1c_how_far_each_word_may_be_broken(self):
        m = _load_module()
        for gaps, kept in (((0, 0), True), ((8, 8), True), ((9, 8), False), ((8, 9), False)):
            with self.fresh(gaps=gaps):
                a = self.mk("a.md", hbody(issue=self.X, extra="work{}status: in{}progress\n".format(*("." * n for n in gaps))))
                rc, out, err = self.release_in(m)
                self.assertEqual((rc, a.exists()), (0, kept), out + err)

    def test_S2_work_that_is_not_in_progress_is_released_as_before(self):
        m = _load_module()
        for line in ("work_status: done", "work_status: in_review", "work_status: 進行中", "work_status: wip",
                     "work_status:\tdone\x0b\x0c", "status: in_progress", "topic: in progress", "work_status: done\nnote: progress.md", "topic: x"):
            with self.fresh(line=line):
                a = self.h("a.md")
                a.write_text(hbody(issue=self.X).replace("\n---\n", f"\n{line}\n---\n", 1), encoding="utf-8")
                rc, out, err = self.release_in(m)
                self.assertEqual((rc, a.exists()), (0, False), out + err)

    def test_S3_only_the_first_60_lines_are_looked_at(self):
        m = _load_module()
        for at, kept, last in ((60, True, 'work_status: "in_progress"'), (61, False, 'work_status: "in_progress"'),
                               (60, True, "\x1b"), (61, False, "\x1b")):
            with self.fresh(line=at, last=last):
                lines = hbody(issue=self.X).splitlines()
                lines += ["x"] * (at - 1 - len(lines)) + [last]
                self.assertEqual(len(lines), at)
                a = self.mk("a.md", "\n".join(lines) + "\n")
                rc, out, err = self.release_in(m)
                self.assertEqual((rc, a.exists()), (0, kept), out + err)

    # ---- sweep と受領の重なり

    def test_S4_handoff_received_while_references_are_read_is_not_swept(self):
        a, b = self.h("a.md"), self.h("b.md")
        out = self.sweep_while(lambda: self.receive_at(a, 0, sid="S2"))
        self.assertEqual((a.exists(), b.exists(), self.archived()), (True, False, ["b.md"]), out)
        self.assertIn(self.MOVED_ON + "a.md", out)
        self.assertIn("deleted: ", self.go("done", str(a)))

    def test_S5_handoff_received_while_waiting_for_the_lock_is_not_swept(self):
        a, b = self.h("a.md"), self.h("b.md")
        self.receive_at(a, 1, sid="S2")
        got = self.load_ledger()
        self.edit(lambda rec: rec.clear())
        holder = self.hold_lock()
        p = self.start_waiting("sweep", "--apply", "--now", NOW_S, "--config", str(self.cfg))
        self.ledger.write_text(json.dumps(got), encoding="utf-8")
        self.free(holder)
        rc, out, err = self.finish(p)
        self.assertEqual((rc, a.exists(), b.exists()), (0, True, False), out + err)
        self.assertEqual(self.load_ledger(), got)

    def test_S6_handoff_that_changes_while_references_are_read_is_not_swept(self):
        old = (NOW - timedelta(days=40)).timestamp()

        def work(p):
            p.write_text(hbody(issue=self.X, extra='work_status: "in_progress"\n'), encoding="utf-8")
            os.utime(p, (old, old))
        for name, change, why in (("更新された", lambda p: os.utime(p, (NOW.timestamp(),) * 2), self.MOVED_ON + "a.md"),
                                  ("作業中になった", work, self.MOVED_ON + "a.md"),
                                  ("無くなった", Path.unlink, "警告: もう無いので飛ばす: ")):
            with self.fresh(how=name):
                a, b = self.h("a.md"), self.h("b.md")
                out = self.sweep_while(lambda: change(a))
                self.assertIn(why, out)
                self.assertEqual((a.exists(), b.exists(), self.archived()), (name != "無くなった", False, ["b.md"]), out)
        with self.fresh(how="台帳が壊れた"):
            a = self.h("a.md")
            out = self.sweep_while(lambda: self.ledger.write_text("{", encoding="utf-8"), rc=2)
            self.assertIn("台帳が壊れているか読めないので退避しない", out)
            self.assertEqual((a.exists(), self.archived()), (True, []))
        for name, exc, stat, why in (("台帳を読めなくなった", PermissionError, False, "台帳が壊れているか読めないので退避しない"),
                                     ("台帳が在るかを確かめられなくなった", FileNotFoundError, True, "を確かめられない。何も退避していない")):
            with self.fresh(how=name):
                a = self.h("a.md")
                self.receive_at(a, 1)
                got = self.load_ledger()
                self.edit(lambda rec: rec.clear())  # 1 度目の読みでは未受領で、候補になる
                fails = self.failing(self.ledger, exc, stat=stat)

                def change():
                    self.ledger.write_text(json.dumps(got), encoding="utf-8")
                    fails.__enter__()
                try:
                    out = self.sweep_while(change, rc=2)
                finally:
                    fails.__exit__(None, None, None)
                self.assertIn(why, out)
                self.assertEqual((a.exists(), self.archived()), (True, []))

    def test_S7_without_the_lock_nothing_is_swept(self):
        m = _load_module()
        m.LEDGER_LOCK_WAIT = 0.2
        for how in ("持たれている", "開けない"):
            with self.fresh(how=how):
                a = self.h("a.md")
                self.receive_at(self.doc("other.md"), 1)
                before, holder = self.ledger.read_bytes(), None
                self.lock.unlink(missing_ok=True)
                if how == "開けない":
                    self.lock.mkdir()
                else:
                    holder = self.hold_lock()
                try:
                    rc, out, err = self.sweep_in(m)
                finally:
                    self.free(holder) if holder else None
                self.assertEqual(rc, 8, out + err)
                self.assertIn("台帳の lock が取れないので、退避していない。もう一度 sweep する", err)
                self.assertEqual((a.exists(), self.archived(), self.ledger.read_bytes()), (True, [], before))
                self.assertFalse((self.root / ".tmp/handoff-sweep.lock").exists())

    def test_S8_sweep_holds_the_lock_only_while_moving(self):
        m = _load_module()
        m.LEDGER_LOCK_WAIT = 0
        with self.fresh(how="候補が無い"):
            self.doc("new.md")
            holder = self.hold_lock()
            rc, out, err = self.sweep_in(m)
            self.assertEqual(rc, 0, out + err)
            self.free(holder)
        with self.fresh(how="git に尋ねる間と stage の間"):
            a, asked = self.h("a.md"), []
            self.cfg = self.mk_cfg(git_tracked=True)

            def tracked(path):
                with m.ledger_lock(self.ledger, "取れない"):
                    asked.append("ls-files")
                return True

            def staged(cwd, *args):
                with m.ledger_lock(self.ledger, "取れない"):
                    asked.append(args[0])
                return subprocess.CompletedProcess([], 0, "", "")
            with mock.patch.object(m, "_git_tracked", tracked), mock.patch.object(m, "_git", staged):
                rc, out, err = self.sweep_in(m)
            self.assertEqual((rc, asked, a.exists()), (0, ["ls-files", "rm", "add"], False), out + err)

    def test_S13_sweep_keeps_a_handoff_whose_work_status_it_cannot_read(self):
        for extra in ((), ("--apply",)):
            with self.fresh(extra=extra):
                a, b = self.h("a.md"), self.h("b.md")
                with self.failing(a, PermissionError) as seen:
                    rc, out, err = self.in_process("sweep", "--now", NOW_S, *extra)
                self.assertTrue(seen)
                self.assertEqual((rc, a.exists(), b.exists()), (0, True, not extra), out + err)
                self.assertRegex(out, self.UNREADABLE)
                self.assertNotIn("  a.md", out)
        with self.fresh(how="見直しの時だけ読めない"):
            a, b = self.h("a.md"), self.h("b.md")
            fails = self.failing(a, PermissionError)
            try:
                out = self.sweep_while(fails.__enter__)
            finally:
                fails.__exit__(None, None, None)
            self.assertEqual((a.exists(), b.exists()), (True, False), out)
            self.assertIn(self.MOVED_ON + "a.md", out)

    # ---- 終了コード 9: stage できない

    def commands(self):
        """stage が要る 3 つの命令。(名前, 引数) を返す。"""
        return (("done", ("done", ".tmp/handoffs/a.md", "--config", str(self.cfg))),
                ("release", ("release", "--issue", self.X, "--config", str(self.cfg))),
                ("sweep", ("sweep", "--now", NOW_S, "--apply", "--config", str(self.cfg))))

    def assertTellsHowToStage(self, name, err, p):
        """標準エラーに出た命令の行（sweep は 2 つ）を、Bash の決まりで引数に分けて返す。"""
        found = [shlex.split(c) for c in re.findall(r"git -C .*", err)]
        want = [["git", "-C", p.parent.resolve().as_posix(), "rm", "--cached", "--", p.name]]
        if name == "sweep":
            want.append(["git", "-C", (self.root / ".tmp/archive/handoffs").resolve().as_posix(), "add", "-f", "--", p.name])
        self.assertEqual(found, want, err)
        return found

    @unittest.skipUnless(GIT, "git が無い")
    def test_S9_failure_to_stage_is_exit_9_and_tells_what_to_run(self):
        for i, name in enumerate(("done", "release", "sweep")):
            with self.fresh(command=name):
                a, = self.tracked("a.md")
                if name == "done":
                    self.receive_at(a, 1)
                index_lock = self.root / ".git/index.lock"
                index_lock.write_text("", encoding="utf-8")
                rc, out, err = self.run_cli(*self.commands()[i][1])
                self.assertEqual((rc, a.exists()), (9, False), out + err)
                self.assertNotIn("staged: ", out)
                index_lock.unlink()
                self.assertEqual(self.staged(), [" D .tmp/handoffs/a.md"])
                for args in self.assertTellsHowToStage(name, err, a):
                    subprocess.run(args, cwd=self.root.parent, check=True, capture_output=True)  # どこから打っても動く
                self.assertEqual(self.staged(), ["R  .tmp/handoffs/a.md -> .tmp/archive/handoffs/a.md"]
                                 if name == "sweep" else ["D  .tmp/handoffs/a.md"])

    def test_S9c_git_that_cannot_start_is_exit_9_too(self):
        m = _load_module()
        for i, name in enumerate(("done", "release", "sweep")):
            with self.fresh(command=name):
                self.cfg = self.mk_cfg(git_tracked=True)
                a = self.h("a.md")
                self.receive_at(a, 1) if name == "done" else None
                args = [str(a) if x.endswith("a.md") else str(self.root / x) if x == self.X else x
                        for x in self.commands()[i][1]]
                with mock.patch.object(m, "_git_tracked", return_value=True), \
                        mock.patch.object(m, "_git", side_effect=OSError("MARK")):
                    rc, out, err = self.call(m, *args)
                self.assertEqual((rc, a.exists()), (9, False), out + err)
                self.assertIn("MARK", err)
                self.assertTellsHowToStage(name, err, a)

    @unittest.skipUnless(GIT, "git が無い")
    def test_S9d_one_failure_to_stage_does_not_stop_the_next(self):
        a, b = self.tracked("a.md", "b.md")
        m = _load_module()
        real = m._git

        def first_fails(cwd, *args):
            if args[:2] == ("rm", "--cached") and args[-1] == "a.md":
                return subprocess.CompletedProcess([], 1, "", "MARK")
            return real(cwd, *args)
        with mock.patch.object(m, "_git", first_fails):
            rc, out, err = self.sweep_in(m)
        self.assertEqual((rc, a.exists(), b.exists()), (9, False, False), out + err)
        self.assertEqual(self.staged(), [" D .tmp/handoffs/a.md", "R  .tmp/handoffs/b.md -> .tmp/archive/handoffs/b.md"])
        with self.fresh(command="release"):
            a, b = self.tracked("a.md", "b.md")
            with mock.patch.object(m, "_git", first_fails):
                rc, out, err = self.release_in(m)
            self.assertEqual((rc, a.exists(), b.exists()), (9, False, False), out + err)
            self.assertEqual(self.staged(), [" D .tmp/handoffs/a.md", "D  .tmp/handoffs/b.md"])

    @unittest.skipUnless(GIT, "git が無い")
    def test_S9e_half_staged_move_is_put_back_and_the_shown_commands_finish_it(self):
        a, = self.tracked("a.md")
        m = _load_module()
        real = m._git

        def add_fails(cwd, *args):
            return subprocess.CompletedProcess([], 1, "", "MARK") if args[0] == "add" else real(cwd, *args)
        with mock.patch.object(m, "_git", add_fails):
            rc, out, err = self.sweep_in(m)
        self.assertEqual((rc, self.staged()), (9, [" D .tmp/handoffs/a.md"]), out + err)
        for args in self.assertTellsHowToStage("sweep", err, a):
            subprocess.run(args, cwd=self.root.parent, check=True, capture_output=True)
        self.assertEqual(self.staged(), ["R  .tmp/handoffs/a.md -> .tmp/archive/handoffs/a.md"])

    def test_S9f_git_that_does_not_answer_is_exit_9_when_the_config_says_tracked(self):
        m = _load_module()
        for i, name in enumerate(("done", "release", "sweep", "release-archive")):
            for says, want in ((True, 9), (False, 0)):
                with self.fresh(command=name, git_tracked=says):
                    mode = "archive" if name == "release-archive" else "delete"
                    self.cfg = self.mk_cfg(git_tracked=says, release_untracked=mode)
                    a = self.h("a.md")
                    self.receive_at(a, 1) if name == "done" else None
                    args = [str(a) if x.endswith("a.md") else str(self.root / x) if x == self.X else x
                            for x in self.commands()[i if i < 3 else 1][1]]
                    with mock.patch.object(m, "_git_tracked", return_value=None):
                        rc, out, err = self.call(m, *args)
                    self.assertEqual((rc, a.exists()), (want, False), out + err)
                    self.assertEqual(err.count("警告: git を呼べないので stage しない"), int(says), err)
                    self.assertEqual(len(re.findall(r"git -C '.*' rm --cached -- 'a.md'", err)), int(says), err)
                    self.assertEqual(len(re.findall(r"git -C '.*/archive/handoffs' add -f -- 'a.md'", err)),
                                     int(says and name == "sweep"), err)

    def test_S9g_command_to_run_quotes_the_path(self):
        show = _load_module()._git_command
        self.assertEqual(show(Path("r s/h/a b.md"), "rm", "--cached"), "git -C 'r s/h' rm --cached -- 'a b.md'")
        self.assertEqual(show(Path("o'x/h/a.md"), "add", "-f"), "git -C \"o'x/h\" add -f -- 'a.md'")

    # ---- 終了コード 9: 消せない・移せない・読めない

    def test_S15_unreadable_ledger_is_not_taken_for_a_broken_one(self):
        a, b = self.h("a.md"), self.h("b.md")
        self.receive_at(a, 1)
        before = self.ledger.read_bytes()
        for args in (("receive", str(b), "--now", NOW_S), ("done", str(a))):
            with self.subTest(args[0]):
                with self.failing(self.ledger, PermissionError) as seen:
                    rc, out, err = self.in_process(*args)
                self.assertTrue(seen)
                self.assertEqual((rc, out, a.exists(), self.ledger.read_bytes()), (9, "", True, before), err)
                self.assertRegex(err, f"{self.STOPPED}.*handoff-ledger.json.*{args[0]} を打ち直す")
                self.assertEqual(list((self.root / ".tmp").glob("*.bak-*")), [])

    def test_S18_release_names_the_handoff_it_cannot_read(self):
        a, b = self.h("a.md"), self.h("b.md")
        with self.failing(a, PermissionError) as seen:
            rc, out, err = self.in_process("release", "--issue", str(self.root / self.X))
        self.assertTrue(seen)
        self.assertEqual((rc, a.exists(), b.exists()), (0, True, False), out + err)
        self.assertRegex(out, self.UNREADABLE)

    def test_S19_release_and_sweep_do_not_call_an_unreadable_ledger_broken(self):
        a = self.h("a.md")
        self.receive_at(self.doc("other.md"), 1)
        for args in (("release", "--issue", str(self.root / self.X)), ("sweep", "--now", NOW_S, "--apply")):
            with self.subTest(args[0]):
                with self.failing(self.ledger, PermissionError):
                    rc, out, err = self.in_process(*args)
                self.assertEqual((rc, a.exists()), (2, True), out + err)
                self.assertRegex(err, "警告: 台帳を読めない: .*試験で出した誤り.*開いていれば閉じる")
                self.assertNotIn("台帳が壊れている: ", err)

    def test_S19b_remind_and_the_list_of_sweep_go_on_without_the_ledger(self):
        a = self.h("a.md")
        self.receive_at(self.doc("other.md"), 1)
        since = (NOW - timedelta(hours=2)).isoformat()
        for args, shown in ((("remind",), "未受領で 30 日を超えたもの: 1 件（a.md）"), (("sweep",), "退避の候補（未受領で 30 日超）: 1 件"),
                            (("remind", "--received-since", since), "")):
            with self.subTest(args[0], how="読めない", n=len(args)):
                with self.failing(self.ledger, PermissionError):
                    rc, out, err = self.in_process(*args, "--now", NOW_S)
                self.assertEqual((rc, a.exists()), (0, True), out + err)
                self.assertIn(shown, out)
                self.assertEqual(bool(out), bool(shown), out)
                self.assertRegex(err, "警告: 台帳を読めない: .*試験で出した誤り.*開いていれば閉じる")
        self.ledger.write_text("{", encoding="utf-8")
        with self.subTest("sweep", how="壊れている"):
            rc, out, err = self.in_process("sweep", "--now", NOW_S)
            self.assertEqual((rc, a.exists()), (0, True), out + err)
            self.assertIn("退避の候補（未受領で 30 日超）: 1 件", out)
            self.assertIn("警告: 台帳が壊れている: ", err)

    def test_S23_sweep_stops_when_it_cannot_tell_whether_the_ledger_exists(self):
        a = self.h("a.md")
        self.receive_at(self.doc("other.md"), 1)
        with self.failing(self.ledger, FileNotFoundError, stat=True):
            rc, out, err = self.in_process("sweep", "--now", NOW_S, "--apply")
        self.assertEqual((rc, a.exists(), self.archived()), (2, True, []), out + err)
        self.assertIn("handoff-ledger.json を確かめられない。何も退避していない", err)

    @unittest.skipUnless(GIT, "git が無い")
    def test_S20_done_again_stages_what_the_first_one_could_not(self):
        m = _load_module()
        for again, want, state in (("stage できる", 0, "D "), ("index.lock が残る", 9, " D"), ("git が答えない", 9, " D")):
            with self.fresh(again=again):
                a, = self.tracked("a.md")
                self.receive_at(a, 1)
                args = ("done", str(a), "--config", str(self.cfg))
                index_lock = self.root / ".git/index.lock"
                index_lock.write_text("", encoding="utf-8")
                with mock.patch.object(m.os, "replace", side_effect=PermissionError("使用中")):
                    rc, out, err = self.call(m, *args)
                self.assertEqual((rc, a.exists()), (9, False), out + err)
                silent = mock.patch.object(m, "_git_tracked", return_value=None) if want and "git" in again else contextlib.nullcontext()
                index_lock.unlink() if "index.lock" not in again else None
                with silent:
                    rc, out, err = self.call(m, *args)
                index_lock.unlink(missing_ok=True)
                self.assertEqual((rc, self.staged()), (want, [state + " .tmp/handoffs/a.md"]), out + err)
                self.assertIn("台帳から外した（本体は既に無い）", out)
                self.assertEqual(len(re.findall(r"git -C '.*' rm --cached -- 'a.md'", err)), int(want == 9), err)

    def test_S21_handoff_that_vanishes_just_before_the_move_does_not_stop_sweep(self):
        a, b = self.h("a.md"), self.h("b.md")
        real = os.rename

        def raced(src, dst, *args, **kw):
            if Path(src).name == "a.md":
                os.remove(src)
            return real(src, dst, *args, **kw)
        with mock.patch.object(os, "rename", raced):
            rc, out, err = self.sweep_in(_load_module())
        self.assertEqual((rc, a.exists(), b.exists(), self.archived()), (0, False, False, ["b.md"]), out + err)
        self.assertIn("警告: もう無いので飛ばす: ", err)

    def test_S22_remind_tells_what_to_do_on_exit_codes_8_and_9(self):
        self.h("a.md")
        rc, out, err = self.run_cli("remind", "--now", NOW_S, "--config", str(self.cfg))
        self.assertEqual(rc, 0, err)
        self.assertIn("8 と 9 なら出た文のとおりに直す", out)

    def test_S16_move_that_fails_on_the_other_side_is_not_called_gone(self):
        self.cfg = self.mk_cfg(release_untracked="archive")
        for name, exc, why in (("移す先が無い", FileNotFoundError(errno.ENOENT, "長すぎる"), "長すぎる.*パスの長さ"),
                               ("別の drive", OSError(errno.EXDEV, "別の drive"), "同じ drive にある事")):
            for go in (self.release_in, self.sweep_in):
                with self.fresh(how=name, go=go.__name__):
                    self.cfg = self.mk_cfg(release_untracked="archive")
                    a = self.h("a.md")
                    with mock.patch.object(os, "rename", side_effect=exc):
                        rc, out, err = go(_load_module())
                    self.assertEqual((rc, out, a.exists()), (9, "", True), err)
                    self.assertRegex(err, f"{self.STOPPED}.*{why}")

    def test_S17_other_unexpected_errors_are_not_hidden(self):
        a, m = self.h("a.md"), _load_module()
        self.receive_at(a, 1)
        with mock.patch.object(m, "sha256_of", side_effect=RuntimeError("試験")), self.assertRaisesRegex(RuntimeError, "試験"):
            self.call(m, "done", str(a))
        self.assertTrue(a.exists())

    @unittest.skipUnless(WIN, "開いている file を消せないのは Windows だけ")
    def test_S10_file_opened_by_another_program_is_told_in_words(self):
        for name, mode in (("done", "delete"), ("release", "delete"), ("release", "archive"), ("sweep", "delete")):
            with self.fresh(command=name, mode=mode):
                self.cfg = self.mk_cfg(release_untracked=mode)
                a = self.h("a.md")
                if name == "done":
                    self.receive_at(a, 1)
                args, before = dict(self.commands())[name], a.read_bytes()
                ledger = self.ledger.read_bytes() if self.ledger.exists() else None
                with a.open(encoding="utf-8"):
                    rc, out, err = self.run_cli(*args)
                self.assertEqual(rc, 9, out + err)
                self.assertIn(self.STOPPED, err)
                self.assertIn("a.md", err)
                self.assertIn(f"{name} を打ち直す", err)
                self.assertNotIn("Traceback", err)
                self.assertEqual((a.read_bytes(), self.archived()), (before, []))
                self.assertEqual(self.ledger.read_bytes() if self.ledger.exists() else None, ledger)
                rc, out, err = self.run_cli(*args)
                self.assertEqual((rc, a.exists()), (0, False), out + err)

    def refuse(self, name):
        """os.rename が、この名前の資料だけを断る。"""
        real = os.rename

        def rename(src, dst, *args, **kw):
            if Path(src).name == name:
                raise PermissionError(13, "使用中", str(src))
            return real(src, dst, *args, **kw)
        return mock.patch.object(os, "rename", rename)

    def test_S11_failure_to_read_or_move_is_told_in_words_and_changes_nothing_more(self):
        with self.fresh(how="done が中身を読めない"):
            a, m = self.h("a.md"), _load_module()
            self.receive_at(a, 1)
            before = self.ledger.read_bytes()
            with mock.patch.object(m, "sha256_of", side_effect=PermissionError(13, "使用中", str(a))):
                rc, out, err = self.call(m, "done", str(a))
            self.assertEqual((rc, out, a.exists(), self.ledger.read_bytes()), (9, "", True, before), err)
            self.assertRegex(err, f"{self.STOPPED}.*a.md.*done を打ち直す")
        with self.fresh(how="release が移せない"):
            self.cfg = self.mk_cfg(release_untracked="archive")
            a = self.h("a.md")
            self.receive_at(self.doc("other.md"), 1)
            before = self.ledger.read_bytes()
            with self.refuse("a.md"):
                rc, out, err = self.release_in(_load_module())
            self.assertEqual((rc, out, a.exists(), self.archived(), self.ledger.read_bytes()), (9, "", True, [], before), err)
            self.assertRegex(err, f"{self.STOPPED}.*a.md.*release を打ち直す")

    @unittest.skipUnless(GIT, "git が無い")
    def test_S11b_what_sweep_already_moved_is_staged_when_a_later_one_fails(self):
        a, b = self.tracked("a.md", "b.md")
        with self.refuse("b.md"):
            rc, out, err = self.sweep_in(_load_module())
        self.assertEqual((rc, a.exists(), b.exists(), self.archived()), (9, False, True, ["a.md"]), out + err)
        self.assertRegex(err, f"{self.STOPPED}.*b.md.*sweep を打ち直す")
        self.assertEqual(self.staged(), ["R  .tmp/handoffs/a.md -> .tmp/archive/handoffs/a.md"])

    def test_S11c_git_did_not_answer_and_a_later_one_fails(self):
        for name in ("release", "sweep"):
            with self.fresh(command=name):
                self.cfg = self.mk_cfg(git_tracked=True, release_untracked="archive")
                a, b, m = self.h("a.md"), self.h("b.md"), _load_module()
                with self.refuse("b.md"), mock.patch.object(m, "_git_tracked", return_value=None):
                    rc, out, err = (self.release_in if name == "release" else self.sweep_in)(m)
                self.assertEqual((rc, a.exists(), b.exists()), (9, False, True), out + err)
                self.assertEqual(len(re.findall(r"git -C '.*' rm --cached -- 'a.md'", err)), 1, err)
                self.assertNotIn("-- 'b.md'", err)
                self.assertRegex(err, f"{self.STOPPED}.*b.md")

    @unittest.skipUnless(GIT, "git が無い")
    def test_S12_done_that_cannot_write_the_ledger_still_tells_and_stages_the_deletion(self):
        a, = self.tracked("a.md")
        self.receive_at(a, 1)
        m = _load_module()
        args = ("done", str(a), "--config", str(self.cfg))
        with mock.patch.object(m.os, "replace", side_effect=PermissionError("使用中")):
            rc, out, err = self.call(m, *args)
        self.assertEqual((rc, a.exists()), (9, False), out + err)
        self.assertIn("deleted: ", out)
        self.assertIn("staged: ", out)
        self.assertEqual(self.staged(), ["D  .tmp/handoffs/a.md"])
        rc, out, err = self.call(m, *args)
        self.assertEqual(rc, 0, err)
        self.assertIn("台帳から外した（本体は既に無い）", out)

    def test_S12b_done_tells_that_git_did_not_answer_even_if_the_ledger_cannot_be_written(self):
        self.cfg = self.mk_cfg(git_tracked=True)
        a, m = self.h("a.md"), _load_module()
        self.receive_at(a, 1)
        with mock.patch.object(m, "_git_tracked", return_value=None), \
                mock.patch.object(m.os, "replace", side_effect=PermissionError("使用中")):
            rc, out, err = self.call(m, "done", str(a), "--config", str(self.cfg))
        self.assertEqual((rc, a.exists()), (9, False), out + err)
        self.assertIn("警告: git を呼べないので stage しない", err)
        self.assertIn("途中で止まった: ", err)

    def test_S14_remind_still_ends_with_the_error_itself(self):
        m = _load_module()
        with mock.patch.object(m, "load_ledger", side_effect=PermissionError("使用中")), \
                self.assertRaisesRegex(PermissionError, "使用中"):
            self.call(m, "remind", "--received-since", self.SINCE, "--now", NOW_S, "--config", str(self.cfg))


class TestReleaseDryRun(CleanupBase):
    def test_D1_dry_run_names_the_same_files_and_changes_nothing(self):
        for mode, word in (("delete", "消す予定: "), ("archive", "移す予定: ")):
            with self.fresh(mode=mode):
                self.cfg = self.mk_cfg(release_untracked=mode)
                gone, named, got = self.h("gone.md"), self.h("named.md"), self.h("got.md")
                self.ref("続きは named.md\n")
                self.receive_at(got, 1)
                self.lock.unlink()
                before = self.snapshot()
                dry = self.go_release("--dry-run").splitlines()
                self.assertEqual(self.snapshot(), before)
                self.assertEqual([x for x in dry if x.startswith(word)], [word + str(gone.resolve())])
                kept = [x for x in dry if x.startswith("残す（")]
                self.assertEqual(len(kept), 2, dry)
                self.assertEqual(len(dry), 3, dry)
                real = self.go_release().splitlines()
                self.assertEqual([x for x in real if x.startswith("残す（")], kept)
                self.assertEqual((gone.exists(), named.exists(), got.exists()), (False, True, True))

    def test_D3_dry_run_tells_tracked_files_will_be_deleted_even_with_archive(self):
        self.cfg = self.mk_cfg(git_tracked=True, release_untracked="archive")
        for name in ("in.md", "out.md", "unknown.md"):
            self.h(name)
        m = _load_module()
        with mock.patch.object(m, "_git_tracked", lambda p: {"in.md": True, "out.md": False}.get(p.name)):
            rc, out, err = self.call(m, "release", "--issue", str(self.root / self.X), "--config", str(self.cfg), "--dry-run")
        self.assertEqual(rc, 0, err)
        self.assertEqual(sorted((x.split(": ")[0], Path(x.split(": ", 1)[1]).name) for x in out.splitlines()),
                         [("消す予定", "in.md"), ("移す予定", "out.md"), ("移す予定", "unknown.md")])

    def test_D2_dry_run_stops_when_it_cannot_check(self):
        self.h("gone.md")
        self.ref("%PDF", "issues/open/z.pdf")
        self.assertIn("を確かめられない", self.go_release("--dry-run", rc=2))

    def test_D4_dry_run_does_not_wait_for_the_lock(self):
        self.h("gone.md")
        self.hold_lock()
        m = _load_module()
        m.LEDGER_LOCK_WAIT = 0
        rc, out, err = self.call(m, "release", "--issue", str(self.root / self.X), "--config", str(self.cfg), "--dry-run")
        self.assertEqual(rc, 0, err)
        self.assertIn("消す予定: ", out)


if __name__ == "__main__":
    unittest.main(verbosity=1)
