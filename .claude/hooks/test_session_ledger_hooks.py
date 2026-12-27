"""session-ledger の hook 5 本の結合試験（設計: .tmp/plans/2026-11-20-session-ledger-design.md 第 4 版 H01〜H13）。

hook は bash で起動し、stdin に hook の入力 JSON を渡す。データの置き場は CLAUDE_PROJECT_DIR で一時ディレクトリに向け、
script はこのリポジトリの実物を使う。
実行: python .claude/hooks/test_session_ledger_hooks.py
"""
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

HERE = Path(__file__).resolve().parent
LD = Path(".tmp") / "session-ledger"


def find_bash():
    for cand in ("C:/Program Files/Git/bin/bash.exe", "C:/Program Files (x86)/Git/bin/bash.exe"):
        if os.path.exists(cand):
            return os.path.normpath(cand)
    return shutil.which("bash") or "bash"


BASH = find_bash()


def utcnow():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def python_probe(top):
    """hook が起動する python を見分ける場を作る（CR-154。3 つの hook の試験の file に同じ物がある）。

    PYTHONPATH に置いた sitecustomize.py は、site を読む起動（-S の無い起動）だけが import し、site.txt に 1 行足す。
    候補の代わりは PATH の先頭の bin に置く。返すのは (環境変数, site.txt の行を読む関数, 候補を置く関数, 壊れた候補が起動されたかを見る関数)。
    """
    top = Path(top)
    custom, bin_, site, broken = top / "custom", top / "bin", top / "site.txt", top / "broken.txt"
    for d in (custom, bin_):
        d.mkdir()
    (custom / "sitecustomize.py").write_text(
        "import os, sys\nwith open(os.environ['SITE_MARK'], 'a', encoding='utf-8') as f:\n    f.write(' '.join(sys.argv[:1]) + '\\n')\n",
        encoding="utf-8")
    real = f'exec "{Path(sys.executable).as_posix()}" "$@"'
    bodies = {"real": real, "broken": 'echo x >> "$BROKEN_MARK"\nexit 1',
              "broken only in site": f'[ "$1" = "-S" ] || exit 1\n{real}',
              "broken only without site": f'[ "$1" != "-S" ] || exit 1\n{real}'}

    def put(python3, python, py):
        for name, kind in (("python3", python3), ("python", python), ("py", py)):
            (bin_ / name).write_text("#!/bin/sh\n" + bodies[kind] + "\n", encoding="utf-8", newline="\n")
            (bin_ / name).chmod(0o755)

    env = {"PYTHONPATH": str(custom), "SITE_MARK": str(site), "BROKEN_MARK": str(broken),
           "PATH": str(bin_) + os.pathsep + os.environ["PATH"]}
    return env, lambda: site.read_text(encoding="utf-8").splitlines() if site.exists() else [], put, broken.exists


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        # 後始末は LIFO。lock を持つ子プロセスの kill（テストが後で登録）を、ディレクトリの削除より先に行う
        self.addCleanup(self._td.cleanup)
        self.root = Path(self._td.name).resolve()
        (self.root / ".tmp").mkdir()

    def hook(self, name, payload, path_override=None, utf8_env=True):
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(self.root), SESSION_LEDGER_LOCK_WAIT="1")
        for k in ("PYTHONUTF8", "PYTHONIOENCODING"):
            env.pop(k, None)
        if utf8_env:
            env["PYTHONUTF8"] = "1"
        if path_override is not None:
            env["PATH"] = path_override
        return subprocess.run([BASH, str(HERE / name)], input=json.dumps(payload, ensure_ascii=False),
                              capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)

    def ledger_path(self, sid):
        return self.root / LD / f"{sid}.json"

    def ledger(self, sid):
        return json.loads(self.ledger_path(sid).read_text(encoding="utf-8"))

    def write_ledger(self, sid, statuses, ended=False):
        p = self.ledger_path(sid)
        p.parent.mkdir(parents=True, exist_ok=True)
        t = utcnow()
        reqs = [{"id": f"U-{i:03d}", "ts": t, "text": f"指示その{i}", "status": s, "ref": None,
                 "reason": None, "evidence": "x: exit 0" if s == "satisfied" else None}
                for i, s in enumerate(statuses, 1)]
        p.write_text(json.dumps({"schema": "session-ledger/v1", "session_id": sid, "created": t, "last_seen": t,
                                 "ended": ended, "requests": reqs, "files": []}, ensure_ascii=False),
                     encoding="utf-8")

    def stop(self, sid, msg="途中です", active=False, **kw):
        return self.hook("stop-session-ledger-gate.sh",
                         {"session_id": sid, "hook_event_name": "Stop", "stop_hook_active": active,
                          "last_assistant_message": msg}, **kw)

    @staticmethod
    def parsed(r):
        out = r.stdout.strip()
        return json.loads(out) if out else None


class HookTests(Base):
    def test_H01_prompt_hook_captures_and_prints_id(self):
        r = self.hook("user-prompt-capture.sh",
                      {"session_id": "s1", "hook_event_name": "UserPromptSubmit", "prompt": "指示です"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.ledger("s1")["requests"][0]["text"], "指示です")
        self.assertEqual(r.stdout.strip(),
                         "[session-ledger] U-001 を記録: .tmp/session-ledger/s1.json（session s1）")

    def test_H01b_prompt_hook_keeps_utf8_without_python_utf8_mode(self):
        text = "日本語の指示 — 全角"
        r = self.hook("user-prompt-capture.sh",
                      {"session_id": "s1", "hook_event_name": "UserPromptSubmit", "prompt": text}, utf8_env=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.ledger("s1")["requests"][0]["text"], text)
        self.assertEqual(r.stdout.strip(),
                         "[session-ledger] U-001 を記録: .tmp/session-ledger/s1.json（session s1）")

    def test_H02_write_hook_registers_only_tmp_non_excluded(self):
        self.write_ledger("s1", [])
        for fp in (".tmp/r.json", "docs/x.md", ".tmp/discovery-log.md"):
            full = str(self.root / fp)
            r = self.hook("post-write-tmp-register.sh",
                          {"session_id": "s1", "hook_event_name": "PostToolUse", "tool_name": "Write",
                           "tool_input": {"file_path": full}})
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "")
        self.assertEqual([f["path"] for f in self.ledger("s1")["files"]], [".tmp/r.json"])

    def test_H03_stop_blocks_on_untriaged(self):
        self.write_ledger("s1", ["untriaged"])
        long = "長" * 60 + "切れる部分"
        d = self.ledger("s1")
        d["requests"][0]["text"] = long
        self.ledger_path("s1").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        j = self.parsed(self.stop("s1"))
        self.assertEqual(j["decision"], "block")
        for needle in ("U-001", "長" * 60, "session_ledger.py set --session s1"):
            self.assertIn(needle, j["reason"])
        self.assertNotIn("切れる部分", j["reason"])

    def test_H04_stop_passes_when_stop_hook_active(self):
        self.write_ledger("s1", ["untriaged"])
        r = self.stop("s1", active=True)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "")

    def test_H05_stop_blocks_completion_report_with_in_scope(self):
        self.write_ledger("s1", ["in-scope"])
        msg = "報告\n\n| 項目 | 内容 |\n|---|---|\n| 状態 | 完了 |\n"
        j = self.parsed(self.stop("s1", msg))
        self.assertEqual(j["decision"], "block")
        self.assertIn("完了と報告したが満たしていない指示が 1 件", j["reason"])

    def test_H06_stop_notifies_but_passes_mid_work_in_scope(self):
        self.write_ledger("s1", ["in-scope"])
        j = self.parsed(self.stop("s1", "| 状態 | 設計中 |"))
        self.assertNotIn("decision", j)
        self.assertIn("1 件", j["systemMessage"])

    def test_H07_stop_passes_when_nothing_open(self):
        self.write_ledger("s1", ["satisfied", "no-action"])
        r = self.stop("s1", "| 状態 | 完了 |")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "")

    def test_H08_session_end_hook_closes_when_done(self):
        self.write_ledger("s1", ["satisfied"])
        r = self.hook("session-end-ledger.sh", {"session_id": "s1", "hook_event_name": "SessionEnd", "reason": "other"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.ledger_path("s1").exists())
        self.write_ledger("s2", ["untriaged"])
        r = self.hook("session-end-ledger.sh", {"session_id": "s2", "hook_event_name": "SessionEnd", "reason": "other"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.ledger_path("s2").exists())

    def test_H09_session_start_hook_reports_orphans(self):
        self.write_ledger("s9", ["untriaged"], ended=True)
        r = self.hook("session-start-ledger-orphans.sh",
                      {"session_id": "s1", "hook_event_name": "SessionStart", "source": "startup"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("孤児: .tmp/session-ledger/s9.json 未消化 1 件", r.stdout)

    def test_H10_hooks_pass_without_python(self):
        self.write_ledger("s1", ["untriaged"])
        bash_dir = os.path.dirname(BASH)
        no_py = os.pathsep.join([bash_dir, "/usr/bin", "/bin"])
        # Git for Windows の /usr/bin に python は無い。PATH から python を外した環境で hook を起動する
        r = self.stop("s1", path_override=no_py)
        self.assertEqual(r.returncode, 0)
        j = self.parsed(r)
        self.assertNotIn("decision", j)
        self.assertIn("python", j["systemMessage"])
        for name, payload in (("user-prompt-capture.sh", {"session_id": "s1", "prompt": "p"}),
                              ("post-write-tmp-register.sh", {"session_id": "s1", "tool_input": {"file_path": "x"}}),
                              ("session-end-ledger.sh", {"session_id": "s1"}),
                              ("session-start-ledger-orphans.sh", {"session_id": "s1"})):
            self.assertEqual(self.hook(name, payload, path_override=no_py).returncode, 0, name)

    def test_H14_hooks_pass_when_ledger_script_is_missing(self):
        hd = self.root / ".claude" / "hooks"
        hd.mkdir(parents=True)
        self.write_ledger("s1", ["untriaged"])
        names = ("user-prompt-capture.sh", "post-write-tmp-register.sh", "stop-session-ledger-gate.sh",
                 "session-end-ledger.sh", "session-start-ledger-orphans.sh")
        for n in names:
            shutil.copy(HERE / n, hd / n)
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(self.root), PYTHONUTF8="1")
        for n in names:
            payload = {"session_id": "s1", "prompt": "p", "stop_hook_active": False,
                       "tool_input": {"file_path": str(self.root / ".tmp" / "a.json")}}
            r = subprocess.run([BASH, str(hd / n)], input=json.dumps(payload), capture_output=True,
                               text=True, encoding="utf-8", env=env, timeout=60)
            self.assertEqual(r.returncode, 0, (n, r.stderr))
            if n == "stop-session-ledger-gate.sh":
                self.assertIn("session_ledger.py", json.loads(r.stdout)["systemMessage"])

    def test_H15_capture_hook_returns_well_within_timeout_while_lock_held(self):
        lk = self.root / LD / ".lock"
        lk.parent.mkdir(parents=True, exist_ok=True)
        holder = ("import os,sys,time\nfd=os.open(sys.argv[1],os.O_RDWR|os.O_CREAT)\n"
                  "if os.name=='nt':\n import msvcrt; msvcrt.locking(fd,msvcrt.LK_NBLCK,1)\n"
                  "else:\n import fcntl; fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)\n"
                  "print('ready',flush=True); time.sleep(600)\n")
        import sys as _sys
        # -S: site-packages の .pth を読まない（読むと起動が重い端末がある。CR-235）
        proc = subprocess.Popen([_sys.executable, "-S", "-c", holder, str(lk)], stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (proc.kill(), proc.wait(), proc.stdout.close()))
        self.assertEqual(proc.stdout.readline().strip(), "ready")
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(self.root))
        for k in ("SESSION_LEDGER_LOCK_WAIT", "SESSION_LEDGER_CAPTURE_WAIT", "PYTHONUTF8", "PYTHONIOENCODING"):
            env.pop(k, None)
        import time as _t
        t0 = _t.monotonic()
        r = subprocess.run([BASH, str(HERE / "user-prompt-capture.sh")],
                           input=json.dumps({"session_id": "s1", "prompt": "持ち主がいる間の指示"}, ensure_ascii=False),
                           capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
        took = _t.monotonic() - t0
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertLess(took, 8.0)
        self.assertTrue(r.stdout.startswith("[session-ledger] 記録を保留（lock 待ち）:"), r.stdout)
        self.assertEqual(len(list((self.root / LD / "s1.spool").glob("*.json"))), 1)

    def test_H11_stop_merges_untriaged_and_completion_reasons(self):
        self.write_ledger("s1", ["untriaged", "in-scope"])
        r = self.stop("s1", "| 状態 | 完了 |")
        j = self.parsed(r)
        self.assertEqual(j["decision"], "block")
        self.assertIn("振り分けていない指示が 1 件", j["reason"])
        self.assertIn("完了と報告したが満たしていない指示が 1 件", j["reason"])

    def test_H12_stop_counts_spooled_requests(self):
        self.write_ledger("s1", ["satisfied"])
        d = self.root / LD / "s1.spool"
        d.mkdir(parents=True)
        (d / "20261120T000000Z-1-abcd.json").write_text(json.dumps({"ts": utcnow(), "text": "保留"}),
                                                       encoding="utf-8")
        j = self.parsed(self.stop("s1"))
        self.assertEqual(j["decision"], "block")
        self.assertIn("振り分けていない指示が 1 件", j["reason"])

    def test_H13_stop_completion_marker_report_table(self):
        self.write_ledger("s1", ["in-scope"])
        j = self.parsed(self.stop("s1", "| U-id | 原文（先頭 60 字） | 状態 | 参照 | 証跡 |\n|---|"))
        self.assertEqual(j["decision"], "block")


    def test_H16_prompt_hook_lists_open_earlier_requests(self):
        self.write_ledger("s1", ["in-scope", "satisfied"])
        r = self.hook("user-prompt-capture.sh",
                      {"session_id": "s1", "hook_event_name": "UserPromptSubmit", "prompt": "新しい指示"},
                      utf8_env=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[1:], [
            "[session-ledger] まだ終えていない前の指示が 1 件: U-001（in-scope）「指示その1」"
            "。新しい指示で置き換えず、両方を扱う"])


class WriteHookPythonWithoutSite(Base):
    """post-write が起動する python のすべてに -S を付ける（CR-154。site を読む時間が、負荷の高い時に起動 1 回で 5 秒を超える）。"""

    def setUp(self):
        super().setUp()
        self.write_ledger("s1", [])
        env, self.with_site, self.put_pythons, self.broken_was_run = python_probe(self.root)
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def register(self):
        """本番と同じく PYTHONUTF8 を置かずに入口を起動し、台帳に載った file を返す。"""
        r = self.hook("post-write-tmp-register.sh",
                      {"session_id": "s1", "hook_event_name": "PostToolUse", "tool_name": "Write",
                       "tool_input": {"file_path": str(self.root / ".tmp" / "日本語.json")}}, utf8_env=False)
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        return [f["path"] for f in self.ledger("s1")["files"]]

    def test_write_hook_starts_no_python_with_site(self):  # W1
        self.put_pythons("real", "real", "real")
        self.assertEqual(self.register(), [".tmp/日本語.json"])
        self.assertEqual(self.with_site(), [])

    def test_write_hook_skips_a_broken_candidate(self):  # W2
        self.put_pythons("broken", "real", "real")
        self.assertEqual(self.register(), [".tmp/日本語.json"])
        self.assertTrue(self.broken_was_run())

    def test_write_hook_passes_quietly_when_all_candidates_are_broken(self):  # W3
        self.put_pythons("broken", "broken", "broken")
        self.assertEqual(self.register(), [])
        self.assertTrue(self.broken_was_run())

    def test_write_hook_uses_a_candidate_broken_only_in_site(self):  # W4（最後の候補まで進むことも見る）
        self.put_pythons("broken", "broken", "broken only in site")
        self.assertEqual(self.register(), [".tmp/日本語.json"])

    def test_write_hook_skips_a_candidate_broken_only_without_site(self):  # W5
        self.put_pythons("broken only without site", "real", "real")
        self.assertEqual(self.register(), [".tmp/日本語.json"])
        self.assertEqual(self.with_site(), [])


class LedgerHooksBase(Base):
    """指示の記録・Stop・SessionEnd の hook を、偽の python の候補を置いた場で動かす部品。"""
    HOOKS = ("user-prompt-capture.sh", "stop-session-ledger-gate.sh", "session-end-ledger.sh")

    def setUp(self):
        super().setUp()
        env, self.with_site, self.put_pythons, self.broken_was_run = python_probe(self.root)
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_one(self, name):
        """台帳を「未振り分け 1 件」（SessionEnd は「消化ずみ 1 件」）にし、本番と同じく PYTHONUTF8 を置かずに起動する。"""
        self.write_ledger("s1", ["satisfied" if name == "session-end-ledger.sh" else "untriaged"])
        r = self.hook(name, {"session_id": "s1", "prompt": "日本語の指示 — 全角", "stop_hook_active": False,
                             "last_assistant_message": "途中です"}, utf8_env=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def assert_works(self, name):
        r = self.run_one(name)
        if name == "user-prompt-capture.sh":
            self.assertEqual([q["text"] for q in self.ledger("s1")["requests"]], ["指示その1", "日本語の指示 — 全角"])
            self.assertIn("U-002 を記録", r.stdout)
        elif name == "stop-session-ledger-gate.sh":
            j = self.parsed(r)
            self.assertEqual(j.get("decision"), "block")
            self.assertIn("指示その1", j["reason"])
        else:
            self.assertFalse(self.ledger_path("s1").exists())


class LedgerHooksPythonWithoutSite(LedgerHooksBase):
    """指示の記録・Stop・SessionEnd の hook が起動する python のすべてに -S を付ける（CR-154。中断されると利用者の指示が台帳から抜ける）。"""

    def test_ledger_hooks_start_no_python_with_site(self):  # S1
        self.put_pythons("real", "real", "real")
        for name in self.HOOKS:
            with self.subTest(hook=name):
                before = len(self.with_site())
                self.assert_works(name)
                self.assertEqual(self.with_site()[before:], [])

    def test_ledger_hooks_skip_a_broken_candidate(self):  # S2
        self.put_pythons("broken", "real", "real")
        for name in self.HOOKS:
            with self.subTest(hook=name):
                (self.root / "broken.txt").unlink(missing_ok=True)
                self.assert_works(name)
                self.assertTrue(self.broken_was_run())

    def test_ledger_hooks_pass_when_all_candidates_are_broken(self):  # S3
        self.put_pythons("broken", "broken", "broken")
        for name in self.HOOKS:
            with self.subTest(hook=name):
                (self.root / "broken.txt").unlink(missing_ok=True)
                r = self.run_one(name)
                self.assertTrue(self.broken_was_run())
                self.assertEqual(len(self.ledger("s1")["requests"]), 1)
                if name == "stop-session-ledger-gate.sh":
                    self.assertNotIn("decision", self.parsed(r))
                    self.assertIn("python が見つからない", self.parsed(r)["systemMessage"])
                else:
                    self.assertEqual(r.stdout, "")

    def test_ledger_hooks_use_a_candidate_broken_only_in_site(self):  # S4
        self.put_pythons("broken", "broken", "broken only in site")
        for name in self.HOOKS:
            with self.subTest(hook=name):
                self.assert_works(name)

    def test_ledger_hooks_skip_a_candidate_broken_only_without_site(self):  # S5
        self.put_pythons("broken only without site", "real", "real")
        for name in self.HOOKS:
            with self.subTest(hook=name):
                before = len(self.with_site())
                self.assert_works(name)
                self.assertEqual(self.with_site()[before:], [])


class WindowsAppsPathWithBackslashes(LedgerHooksBase):
    """command -v が \\ 区切りの WindowsApps のパスを返した候補を、起動せずに次へ進む（CR-218）。Store を開くだけの置き換えは、起動すると止まることがある。"""
    HOOKS = LedgerHooksBase.HOOKS + ("post-write-tmp-register.sh", "session-start-ledger-orphans.sh")

    def setUp(self):
        super().setUp()
        self.put_pythons("broken", "real", "real")
        fake = self.root / "fake-command.sh"     # bash の script は、始まる前に BASH_ENV の file を読む
        fake.write_text("command() {\n  if [ \"$1 $2\" = \"-v python3\" ]; then\n"
                        "    printf '%s\\n' 'C:\\Users\\x\\AppData\\Local\\Microsoft\\WindowsApps\\python3'\n"
                        "  else\n    builtin command \"$@\"\n  fi\n}\n", encoding="utf-8", newline="\n")
        patcher = mock.patch.dict(os.environ, {"BASH_ENV": fake.as_posix()})
        patcher.start()
        self.addCleanup(patcher.stop)

    def assert_works(self, name):
        if name == "post-write-tmp-register.sh":
            r = self.hook(name, {"session_id": "s1", "hook_event_name": "PostToolUse", "tool_name": "Write",
                                 "tool_input": {"file_path": str(self.root / ".tmp" / "a.json")}})
            self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
            self.assertEqual([f["path"] for f in self.ledger("s1")["files"]], [".tmp/a.json"])
        elif name == "session-start-ledger-orphans.sh":
            self.write_ledger("old", ["in-scope"], ended=True)
            r = self.hook(name, {"session_id": "s1", "hook_event_name": "SessionStart"})
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("孤児: .tmp/session-ledger/old.json 未消化 1 件", r.stdout)
        else:
            super().assert_works(name)

    def test_backslash_windowsapps_candidate_is_not_started(self):  # B1・B2
        for name in self.HOOKS:
            with self.subTest(hook=name):
                (self.root / "broken.txt").unlink(missing_ok=True)
                self.assert_works(name)
                self.assertFalse(self.broken_was_run())


if __name__ == "__main__":
    unittest.main()
