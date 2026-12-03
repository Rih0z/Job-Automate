"""local_propagation.py と 2 つの入口（Stop・SessionStart）の試験。

改善を端末ローカルの対象（gitignore した .claude/local-targets.json）へ反映したかを記録し、
記録の無いまま session を終えようとしたら止める仕組みを確かめる。パスはすべて一時ディレクトリの架空のもの。
対応: 設計 .tmp/work/cr102/design.md rev.5 のテスト戦略（CR-102）。
実行: python .claude/hooks/test_local_propagation.py
"""
import atexit
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "local_propagation.py"
STOP_ENTRY = HERE / "stop-local-propagation-gate.sh"
START_ENTRY = HERE / "session-start-local-propagation.sh"
sys.path.insert(0, str(HERE))

SID = "sess-1"
T0 = 1_700_000_000          # 開始時刻の前の commit の時刻
START = T0 + 1000           # session の開始時刻
T1 = T0 + 2000              # 開始時刻の後の commit の時刻


def find_bash():
    for cand in ("C:/Program Files/Git/bin/bash.exe", "C:/Program Files (x86)/Git/bin/bash.exe"):
        if os.path.exists(cand):
            return os.path.normpath(cand)
    return shutil.which("bash") or "bash"


BASH = find_bash()
_GLOBAL_DIR = tempfile.mkdtemp()
atexit.register(shutil.rmtree, _GLOBAL_DIR, True)
GIT_GLOBAL_EMPTY = Path(_GLOBAL_DIR) / "gitconfig-empty"
GIT_GLOBAL_EMPTY.write_text("", encoding="utf-8")


def base_env(extra=None):
    e = dict(os.environ, GIT_CONFIG_GLOBAL=str(GIT_GLOBAL_EMPTY), GIT_CONFIG_NOSYSTEM="1", PYTHONUTF8="1",
             GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
             GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
             LOCAL_PROPAGATION_PYTHON=sys.executable)
    for k in ("CLAUDE_PROJECT_DIR", "LOCAL_PROPAGATION_TEST_RAISE", "GIT_DIR", "GIT_WORK_TREE"):
        e.pop(k, None)
    if extra:
        e.update(extra)
    return e


def git(cwd, *args, check=True, when=None):
    extra = {"GIT_AUTHOR_DATE": f"@{when} +0000", "GIT_COMMITTER_DATE": f"@{when} +0000"} if when else None
    p = subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=str(cwd), capture_output=True,
                       text=True, encoding="utf-8", errors="replace", env=base_env(extra))
    if check and p.returncode != 0:
        raise AssertionError(f"git {args}: {p.stderr}")
    return p.stdout.strip()


def commit(repo, rel, when, text="x"):
    f = Path(repo) / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"{text}{when}\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", f"c {rel} {when}", when=when)
    return git(repo, "rev-parse", "HEAD")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.src = self.tmp / "src"
        self.tgt = self.tmp / "tgt"
        for r in (self.src, self.tgt):
            r.mkdir()
            git(r, "init", "-q", "-b", "main")
        self.base_commit = commit(self.src, "README.md", T0 - 10)
        self.tgt_commit = commit(self.tgt, "a.txt", T0 - 10)

    # --- 設定 ---
    def write_targets(self, paths=None, raw=None):
        p = self.src / ".claude" / "local-targets.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        if raw is not None:
            p.write_text(raw, encoding="utf-8")
            return
        paths = [str(self.tgt)] if paths is None else paths
        p.write_text(json.dumps({"schema": "local-targets/v1",
                                 "targets": [{"path": x, "roles": ["audit"]} for x in paths],
                                 "private_terms": []}), encoding="utf-8")

    def state_path(self, root=None):
        return Path(root or self.src) / ".claude" / "local-propagation.json"

    def write_state(self, synced=None, log=None, raw=None, key=None, root=None):
        p = self.state_path(root)
        p.parent.mkdir(parents=True, exist_ok=True)
        if raw is not None:
            p.write_text(raw, encoding="utf-8")
            return
        import local_propagation as lp
        k = key or lp.target_key(str(self.tgt))
        if log is None:
            log = [{"source": synced, "status": "not-applicable", "target_commit": None,
                    "reason": "基準", "at": "2026-12-02T00:00:00Z"}] if synced else []
        entry = {"log": log}
        if synced:
            entry["synced"] = synced
        p.write_text(json.dumps({"schema": "local-propagation/v1", "targets": {k: entry}}), encoding="utf-8")

    def read_state(self, root=None):
        return json.loads(self.state_path(root).read_text(encoding="utf-8"))

    def write_start(self, started=START, root=None, sid=SID, raw=None):
        p = Path(root or self.src) / ".tmp" / "local-propagation" / f"session-{sid}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(raw if raw is not None else json.dumps({"started_at": started}), encoding="utf-8")
        return p

    # --- 実行 ---
    def run_cli(self, *args, root=None, stdin=None, env=None):
        p = subprocess.run([sys.executable, str(SCRIPT), *args, "--root", str(root or self.src)],
                           input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=base_env(env))
        return p

    def hook(self, kind="stop", root=None, sid=SID, active=False, env=None):
        ev = {"session_id": sid, "hook_event_name": "Stop" if kind == "stop" else "SessionStart"}
        if kind == "stop":
            ev["stop_hook_active"] = active
        return self.run_cli("hook", kind, root=root, stdin=json.dumps(ev), env=env)

    def assertExit2(self, p):
        """exit 2 と、この道具の誤りの文（stderr の印）の両方を確かめる（python がスクリプトを見つけられない exit 2 と区別する）。"""
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("local-propagation:", p.stderr)

    def out_json(self, p):
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout) if p.stdout.strip() else None

    def record(self, *extra, source="HEAD", target=None, root=None):
        return self.run_cli("record", "--target", target or str(self.tgt), "--source", source, *extra, root=root)


# ---------- 純粋な関数 ----------
class TestPure(Base):
    def test_decide_counts_only_after_start(self):  # U1
        import local_propagation as lp
        self.assertEqual(lp.decide([("a", 100), ("b", 200)], 150), ["b"])

    def test_decide_boundary_equal_is_after(self):  # U2
        import local_propagation as lp
        self.assertEqual(lp.decide([("a", 150)], 150), ["a"])

    def test_load_state_rejects_bad_schema(self):  # U3
        import local_propagation as lp
        bad = [
            {"schema": "x", "targets": {}},
            {"schema": "local-propagation/v1", "targets": {"k": {"synced": "abc", "log": []}}},
            {"schema": "local-propagation/v1", "targets": {"k": {"log": [
                {"source": "a" * 40, "status": "weird", "target_commit": None, "reason": None, "at": "x"}]}}},
            {"schema": "local-propagation/v1", "targets": []},
            {"schema": "local-propagation/v1", "targets": {"k": {"log": [{"source": "a" * 40, "status": "applied"}]}}},
            {"schema": "local-propagation/v1", "targets": {"k": {"log": [
                {"source": "a" * 40, "status": "not-applicable", "target_commit": None,
                 "reason": "ok" + chr(10) + "- 対象: x", "at": "x"}]}}},
        ]
        for b in bad:
            self.state_path().parent.mkdir(parents=True, exist_ok=True)
            self.state_path().write_text(json.dumps(b), encoding="utf-8")
            st, err = lp.load_state(self.src)
            self.assertIsNone(st, b)
            self.assertTrue(err, b)

    def test_bad_text_surrogate(self):  # U10
        import local_propagation as lp
        self.assertTrue(lp.bad_text("a" + chr(0xD800)))
        self.assertEqual(lp.shown("a" + chr(0xD800)), "a" + chr(92) + "ud800")

    def test_bad_text_categories(self):  # U5
        import local_propagation as lp
        for bad in (chr(10), chr(0x85), chr(0x2028), chr(0x2029), chr(0x7F)):
            self.assertTrue(lp.bad_text("a" + bad + "b"), hex(ord(bad)))
        for ok in ("全角" + chr(0x3000) + "空白", "対象に skill が無い", "plain text 123"):
            self.assertFalse(lp.bad_text(ok), ok)

    def test_shown_escapes_bad_text_only(self):  # U7
        import local_propagation as lp
        BS = chr(92)
        self.assertEqual(lp.shown("a" + chr(10) + "b" + chr(0x85) + "c" + chr(0x2028)),
                         "a" + BS + "u000ab" + BS + "u0085c" + BS + "u2028")
        ok = "日本語" + chr(0x3000) + "空白"
        self.assertEqual(lp.shown(ok), ok)

    def test_state_key_escaped_in_errors(self):  # U6
        BS = chr(92)
        key = "x" + chr(10) + "- 対象: FAKE: 未反映 0 件" + chr(0x85) + chr(0x2028)
        self.write_targets()
        self.write_state(raw=json.dumps({"schema": "local-propagation/v1", "targets": {key: "not-a-dict"}}))
        for p in (self.run_cli("status"), self.record("--not-applicable", "x")):
            self.assertExit2(p)
            lines = p.stderr.rstrip(chr(10)).split(chr(10))
            self.assertEqual(len(lines), 1, p.stderr)
            for code in ("u000a", "u0085", "u2028"):
                self.assertIn(BS + code, p.stderr)
            self.assertNotIn(chr(0x85), p.stderr)
            self.assertNotIn(chr(0x2028), p.stderr)

    def test_base_state_none_ok_broken(self):  # U4
        import local_propagation as lp
        head = commit(self.src, ".claude/skills/x.md", T0)
        git(self.src, "checkout", "-q", "-b", "side")
        side = commit(self.src, "side.txt", T0 + 1)
        git(self.src, "checkout", "-q", "main")
        log_for = lambda s: [{"source": s, "status": "applied", "target_commit": None, "reason": None, "at": "z"}]
        self.assertEqual(lp.base_state(self.src, {"log": []}), "none")
        self.assertEqual(lp.base_state(self.src, {"synced": head, "log": log_for(head)}), "ok")
        self.assertEqual(lp.base_state(self.src, {"synced": "f" * 40, "log": log_for("f" * 40)}), "broken")
        self.assertEqual(lp.base_state(self.src, {"synced": side, "log": log_for(side)}), "broken")
        self.assertEqual(lp.base_state(self.src, {"synced": head, "log": []}), "broken")


# ---------- status ----------
class TestStatus(Base):
    def test_status_no_targets_file(self):  # T1
        p = self.run_cli("status")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("対象なし", p.stdout)

    def test_status_dedupes_by_git_root(self):  # T2
        (self.tgt / "sub").mkdir()
        self.write_targets([str(self.tgt), str(self.tgt / "sub")])
        d = json.loads(self.run_cli("status", "--json").stdout)
        self.assertEqual(len(d["targets"]), 1)

    def test_status_lists_portable_commits_since_synced(self):  # T3
        self.write_targets()
        self.write_state(synced=self.base_commit)
        c = commit(self.src, ".claude/skills/x/SKILL.md", T0)
        commit(self.src, "docs/a.md", T0 + 1)
        d = json.loads(self.run_cli("status", "--json").stdout)
        self.assertEqual(d["targets"][0]["pending"], [c])

    def test_status_no_baseline_reports_without_count(self):  # T4
        self.write_targets()
        commit(self.src, ".claude/skills/x.md", T0)
        d = json.loads(self.run_cli("status", "--json").stdout)
        self.assertEqual(d["targets"][0]["base"], "none")
        self.assertIsNone(d["targets"][0]["pending"])
        self.assertIn("基準が無い", self.run_cli("status").stdout)

    def test_status_json_shape(self):  # T5
        self.write_targets()
        self.write_state(synced=self.base_commit)
        c = commit(self.src, ".claude/hooks/h.sh", T0)
        import local_propagation as lp
        t = json.loads(self.run_cli("status", "--json").stdout)["targets"][0]
        self.assertEqual(t["path"], str(self.tgt))
        self.assertEqual(t["key"], lp.target_key(str(self.tgt)))
        self.assertEqual(t["base"], "ok")
        self.assertEqual(t["synced"], self.base_commit)
        self.assertEqual(t["pending"], [c])
        self.assertEqual(t["last"], {"status": "not-applicable", "reason": "基準"})
        self.assertIsNone(t["error"])

    def test_status_non_git_target(self):  # T6
        nongit = self.tmp / "plain"
        nongit.mkdir()
        self.write_targets([str(self.tmp / "missing"), str(nongit)])
        p = self.run_cli("status", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        errs = [t["error"] for t in json.loads(p.stdout)["targets"]]
        self.assertEqual(len(errs), 2)
        self.assertTrue(all(e and "評価できない" in e for e in errs))

    def test_status_corrupt_state_exit2(self):  # T7
        self.write_targets()
        self.write_state(raw="{not json")
        self.assertExit2(self.run_cli("status"))

    def test_status_broken_baseline(self):  # T8
        self.write_targets()
        self.write_state(synced="f" * 40)
        p = self.run_cli("status")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("--reset-baseline", p.stdout)
        self.assertEqual(json.loads(self.run_cli("status", "--json").stdout)["targets"][0]["base"], "broken")

    def test_status_unexpected_error_exit3(self):  # T9
        self.write_targets()
        self.assertEqual(self.run_cli("status", env={"LOCAL_PROPAGATION_TEST_RAISE": "1"}).returncode, 3)

    def test_status_corrupt_targets_or_missing_root_exit2(self):  # T10
        self.write_targets(raw="{bad")
        self.assertExit2(self.run_cli("status"))
        self.assertExit2(self.run_cli("status", root=self.tmp / "nope"))

    def test_status_shows_last_record(self):  # T11
        self.write_targets()
        self.assertEqual(self.record("--not-applicable", "対象に skill が無い").returncode, 0)
        self.assertIn("対象に skill が無い", self.run_cli("status").stdout)
        last = json.loads(self.run_cli("status", "--json").stdout)["targets"][0]["last"]
        self.assertEqual(last, {"status": "not-applicable", "reason": "対象に skill が無い"})


# ---------- record ----------
class TestRecord(Base):
    def setUp(self):
        super().setUp()
        self.write_targets()

    def test_record_applied_advances_synced(self):  # R1
        head = commit(self.src, ".claude/skills/x.md", T0)
        p = self.record("--target-commit", self.tgt_commit)
        self.assertEqual(p.returncode, 0, p.stderr)
        e = list(self.read_state()["targets"].values())[0]
        self.assertEqual(e["synced"], head)
        self.assertEqual(len(e["log"]), 1)
        row = e["log"][0]
        self.assertEqual((row["source"], row["status"], row["target_commit"], row["reason"]),
                         (head, "applied", self.tgt_commit, None))
        self.assertRegex(row["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_record_not_applicable(self):  # R2
        p = self.record("--not-applicable", "対象に skill が無い")
        self.assertEqual(p.returncode, 0, p.stderr)
        row = list(self.read_state()["targets"].values())[0]["log"][0]
        self.assertEqual((row["status"], row["target_commit"], row["reason"]),
                         ("not-applicable", None, "対象に skill が無い"))

    def test_record_first_sets_baseline(self):  # R3
        self.assertFalse(self.state_path().exists())
        self.assertEqual(self.record("--not-applicable", "基準").returncode, 0)
        self.assertEqual(list(self.read_state()["targets"].values())[0]["synced"], self.base_commit)

    def test_record_same_source_twice(self):  # R4
        self.assertEqual(self.record("--not-applicable", "a").returncode, 0)
        self.assertEqual(self.record("--not-applicable", "b").returncode, 0)
        e = list(self.read_state()["targets"].values())[0]
        self.assertEqual(len(e["log"]), 2)
        self.assertEqual(e["synced"], self.base_commit)

    def test_record_rejects_unknown_target(self):  # R5
        other = self.tmp / "other"
        other.mkdir()
        git(other, "init", "-q")
        self.assertExit2(self.record("--not-applicable", "x", target=str(other)))
        self.assertFalse(self.state_path().exists())

    def test_record_rejects_unresolvable_source(self):  # R6
        for s in ("nosuch", "-h"):
            self.assertExit2(self.record("--not-applicable", "x", source=s))
        self.assertFalse(self.state_path().exists())

    def test_record_rejects_missing_target_commit(self):  # R7
        self.assertExit2(self.record("--target-commit", "e" * 40))
        self.assertFalse(self.state_path().exists())

    def test_record_rejects_non_descendant_source(self):  # R8
        old = self.base_commit
        new = commit(self.src, ".claude/skills/x.md", T0)
        self.write_state(synced=new)
        self.assertExit2(self.record("--not-applicable", "x", source=old))

    def test_record_unknown_target_shows_given_path(self):  # R21
        self.write_targets()
        other = self.tmp / "unregistered"
        other.mkdir()
        git(other, "init", "-q")
        p = self.record("--not-applicable", "x", target=str(other))
        self.assertExit2(p)
        self.assertIn(str(other), p.stderr)

    def test_record_hints_eaten_backslash(self):  # R22
        self.write_targets()
        p = self.record("--not-applicable", "x", target="C:" + "nx" + uuid.uuid4().hex)
        self.assertExit2(p)
        self.assertIn("引用符", p.stderr)

    def test_record_rejects_blank_reason(self):  # R9
        self.assertExit2(self.record("--not-applicable", "   "))

    def test_record_matches_target_case_and_sep(self):  # R10
        t = str(self.tgt)
        t = t.replace("\\", "/") if os.name == "nt" else t + "/"
        if os.name == "nt":
            t = t.upper()
        p = self.record("--not-applicable", "x", target=t)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_record_rejects_corrupt_state(self):  # R11
        self.write_state(raw="{bad")
        self.assertExit2(self.record("--not-applicable", "x"))
        self.assertEqual(self.state_path().read_text(encoding="utf-8"), "{bad")

    def test_record_broken_requires_reset(self):  # R12
        self.write_state(synced="f" * 40)
        self.assertExit2(self.record("--not-applicable", "x"))
        p = self.record("--not-applicable", "置き直し", "--reset-baseline")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(list(self.read_state()["targets"].values())[0]["synced"], self.base_commit)

    def test_record_ok_rejects_reset(self):  # R13
        self.write_state(synced=self.base_commit)
        self.assertExit2(self.record("--not-applicable", "x", "--reset-baseline"))

    def test_record_unexpected_error_exit3(self):  # R14
        p = self.run_cli("record", "--target", str(self.tgt), "--source", "HEAD", "--not-applicable", "x",
                         env={"LOCAL_PROPAGATION_TEST_RAISE": "1"})
        self.assertEqual(p.returncode, 3)

    def test_record_none_accepts_reset(self):  # R15
        self.assertEqual(self.record("--not-applicable", "x", "--reset-baseline").returncode, 0)
        self.assertEqual(list(self.read_state()["targets"].values())[0]["synced"], self.base_commit)

    def test_record_rejects_source_not_in_head(self):  # R16
        git(self.src, "checkout", "-q", "-b", "side")
        side = commit(self.src, "side.txt", T0)
        git(self.src, "checkout", "-q", "main")
        self.assertExit2(self.record("--not-applicable", "x", source=side))

    def test_record_not_applicable_echoes_reason(self):  # R17
        p = self.record("--not-applicable", "対象に skill が無い")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(len([x for x in p.stderr.splitlines() if "対象に skill が無い" in x]), 1)

    def test_record_hint_runs_without_root(self):  # R19
        p = subprocess.run([sys.executable, str(SCRIPT), "record", "--target", str(self.tgt), "--source", "HEAD",
                            "--not-applicable", "x"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=base_env({"CLAUDE_PROJECT_DIR": str(self.src)}))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(list(self.read_state()["targets"].values())[0]["synced"], self.base_commit)

    def test_record_rejects_control_chars_in_reason(self):  # R20
        for r in ("a" + chr(10) + "- 対象: x", "a" + chr(13) + "b", "a" + chr(27) + "[2Kb", "a" + chr(0x7F) + "b",
                  "a" + chr(0x85) + "b", "a" + chr(0x2028) + "b", "a" + chr(0x2029) + "b"):
            self.assertExit2(self.record("--not-applicable", r))
        self.assertFalse(self.state_path().exists())

    def test_record_without_targets_file_or_root(self):  # R18
        (self.src / ".claude" / "local-targets.json").unlink()
        self.assertExit2(self.record("--not-applicable", "x"))
        self.write_targets()
        self.assertExit2(self.record("--not-applicable", "x", root=self.tmp / "nope"))


# ---------- hook stop ----------
class TestHookStop(Base):
    def setUp(self):
        super().setUp()
        self.write_start()

    def assertNoStartNotice(self, d):
        """rev.5 F1: 開始時刻を確かめられない時は止めず、候補の件数を systemMessage で知らせる。"""
        self.assertIsNotNone(d)
        self.assertNotIn("decision", d)
        self.assertIn("開始時刻", d["systemMessage"])
        self.assertIn("1 件", d["systemMessage"])

    def test_hook_no_start_file_silent_without_candidates(self):  # H25
        self.write_targets()
        commit(self.src, ".claude/skills/x.md", T1)
        self.write_state(synced=git(self.src, "rev-parse", "HEAD"))
        self.assertIsNone(self.out_json(self.hook(sid="other")))

    def test_hook_no_start_file_corrupt_state(self):  # H26
        self.write_targets()
        self.write_state(raw="{bad")
        commit(self.src, ".claude/skills/x.md", T1)
        self.assertNoStartNotice(self.out_json(self.hook(sid="other")))

    def test_hook_no_start_file_broken_baseline(self):  # H27
        self.write_targets()
        self.write_state(synced="f" * 40)
        commit(self.src, ".claude/skills/x.md", T1)
        self.assertNoStartNotice(self.out_json(self.hook(sid="other")))

    def test_hook_passes_when_stop_hook_active(self):  # H1
        self.write_targets()
        commit(self.src, ".claude/skills/x.md", T1)
        self.assertIsNone(self.out_json(self.hook(active=True)))

    def test_hook_passes_without_targets_file(self):  # H2
        commit(self.src, ".claude/skills/x.md", T1)
        self.assertIsNone(self.out_json(self.hook()))

    def test_hook_warns_on_corrupt_targets_file(self):  # H3
        self.write_targets(raw="{bad")
        d = self.out_json(self.hook())
        self.assertIn("systemMessage", d)
        self.assertNotIn("decision", d)

    def test_hook_blocks_on_portable_commit_after_session_start(self):  # H4
        self.write_targets()
        self.write_state(synced=self.base_commit)
        commit(self.src, ".claude/skills/x.md", T1)
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        self.assertIn(f"- 対象: {self.tgt}", d["reason"])
        self.assertIn("1 件", d["reason"])
        self.assertIn("local_propagation.py record", d["reason"])

    def test_hook_blocks_without_baseline(self):  # H5
        self.write_targets()
        commit(self.src, ".claude/skills/x.md", T1)
        self.assertEqual(self.out_json(self.hook())["decision"], "block")

    def test_hook_ignores_commits_before_session_start(self):  # H6
        self.write_targets()
        self.write_state(synced=self.base_commit)
        commit(self.src, ".claude/skills/x.md", T0)
        self.assertIsNone(self.out_json(self.hook()))

    def test_hook_ignores_non_portable_commit(self):  # H7
        self.write_targets()
        self.write_state(synced=self.base_commit)
        commit(self.src, "docs/a.md", T1)
        self.assertIsNone(self.out_json(self.hook()))

    def test_hook_passes_after_record(self):  # H8
        self.write_targets()
        self.write_state(synced=self.base_commit)
        commit(self.src, ".claude/skills/x.md", T1)
        self.assertEqual(self.record("--target-commit", self.tgt_commit).returncode, 0)
        self.assertIsNone(self.out_json(self.hook()))

    def test_hook_passes_without_session_start_file(self):  # H9
        self.write_targets()
        commit(self.src, ".claude/skills/x.md", T1)
        self.assertNoStartNotice(self.out_json(self.hook(sid="other")))

    def test_hook_blocks_on_corrupt_state(self):  # H10
        self.write_targets()
        self.write_state(raw="{bad")
        commit(self.src, ".claude/skills/x.md", T1)
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        self.assertIn("記録が壊れている", d["reason"])

    def test_hook_unexpected_error_passes(self):  # H11
        self.write_targets()
        d = self.out_json(self.hook(env={"LOCAL_PROPAGATION_TEST_RAISE": "1"}))
        self.assertIn("systemMessage", d)
        self.assertNotIn("decision", d)

    def test_hook_ignores_unevaluable_targets(self):  # H12
        plain = self.tmp / "plain"
        plain.mkdir()
        self.write_targets([str(self.tmp / "missing"), str(plain)])
        commit(self.src, ".claude/skills/x.md", T1)
        self.assertIsNone(self.out_json(self.hook()))

    def test_hook_passes_with_zero_targets(self):  # H13
        self.write_targets([])
        commit(self.src, ".claude/skills/x.md", T1)
        self.assertIsNone(self.out_json(self.hook()))

    def test_hook_dedupes_targets(self):  # H14
        (self.tgt / "sub").mkdir()
        self.write_targets([str(self.tgt), str(self.tgt / "sub")])
        self.write_state(synced=self.base_commit)
        commit(self.src, ".claude/skills/x.md", T1)
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        self.assertEqual(d["reason"].count("- 対象: "), 1)
        self.assertIn(f"- 対象: {self.tgt}", d["reason"])

    def test_hook_blocks_on_broken_baseline(self):  # H15
        self.write_targets()
        self.write_state(synced="f" * 40)
        commit(self.src, ".claude/skills/x.md", T1)
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        self.assertIn("--reset-baseline", d["reason"])

    def test_hook_invalid_session_id_passes(self):  # H16
        self.write_targets()
        commit(self.src, ".claude/skills/x.md", T1)
        self.assertNoStartNotice(self.out_json(self.hook(sid="../x")))

    def test_hook_session_id_length_limit(self):  # H24
        self.write_targets()
        self.write_state(synced=self.base_commit)
        commit(self.src, ".claude/skills/x.md", T1)
        ok, ng = "a" * 128, "a" * 129
        self.write_start(sid=ok)
        self.assertEqual(self.out_json(self.hook(sid=ok))["decision"], "block")
        self.assertNoStartNotice(self.out_json(self.hook(sid=ng)))

    def test_hook_broken_without_session_commit_passes(self):  # H18
        self.write_targets()
        self.write_state(synced="f" * 40)
        self.assertIsNone(self.out_json(self.hook()))

    def test_hook_corrupt_state_without_session_commit_passes(self):  # H19
        self.write_targets()
        self.write_state(raw="{bad")
        self.assertIsNone(self.out_json(self.hook()))

    def test_hook_unreadable_session_start_passes(self):  # H20
        self.write_targets()
        self.write_start(raw="{bad")
        commit(self.src, ".claude/skills/x.md", T1)
        self.assertNoStartNotice(self.out_json(self.hook()))

    def test_hook_tampered_synced_is_broken(self):  # H21
        self.write_targets()
        mid = commit(self.src, ".claude/skills/a.md", T0)
        log = [{"source": self.base_commit, "status": "applied", "target_commit": None, "reason": None, "at": "z"}]
        self.write_state(synced=mid, log=log)
        commit(self.src, ".claude/skills/x.md", T1)
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        self.assertIn("--reset-baseline", d["reason"])

    def test_hook_main_after_branch_record(self):  # H22
        self.write_targets()
        wt = self.tmp / "wt"
        git(self.src, "worktree", "add", "-q", "-b", "side", str(wt))
        commit(wt, "side.txt", T0)
        self.assertEqual(self.record("--not-applicable", "x", root=wt).returncode, 0)
        self.assertIsNone(self.out_json(self.hook()))
        commit(self.src, ".claude/skills/x.md", T1)
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        self.assertIn("--reset-baseline", d["reason"])

    def test_hook_blocks_on_other_session_commit(self):  # H23
        self.write_targets()
        self.write_state(synced=self.base_commit)
        clone = self.tmp / "clone"
        git(self.tmp, "clone", "-q", str(self.src), str(clone))
        commit(clone, ".claude/agents/a.md", T1)
        git(self.src, "pull", "-q", "--ff-only", str(clone), "main")
        self.assertEqual(self.out_json(self.hook())["decision"], "block")

    def test_hook_worktree_uses_project_dir(self):  # H17
        self.write_targets()
        self.write_state(synced=self.base_commit)
        wt = self.tmp / "wt"
        git(self.src, "worktree", "add", "-q", "-b", "wtb", str(wt))
        self.write_start(root=wt)
        self.write_start(started=T1 + 100)                       # main 側の開始時刻は commit より後
        commit(wt, ".claude/skills/x.md", T1)
        self.assertIsNone(self.out_json(self.hook()))           # main の HEAD には無い
        self.assertEqual(self.out_json(self.hook(root=wt))["decision"], "block")


# ---------- git の timeout（rev.5 F3） ----------
SLEEPER = [sys.executable, "-c", "import time; time.sleep(5)"]


class TestGitTimeout(Base):
    def slow_git(self):
        import local_propagation as lp
        for target, attr, value in ((lp, "GIT_CMD", SLEEPER), (lp, "GIT_TIMEOUT_SEC", 0.5)):
            pt = mock.patch.object(target, attr, value, create=True)
            pt.start()
            self.addCleanup(pt.stop)
        return lp

    def test_git_timeout_raises(self):  # U8
        lp = self.slow_git()
        t = time.monotonic()
        with self.assertRaises(lp.GitTimeout):
            lp.git(self.src, "rev-parse", "HEAD")
        self.assertLess(time.monotonic() - t, 4)

    def test_git_timeout_reported(self):  # U9
        self.write_targets()
        self.write_start()
        lp = self.slow_git()
        d = lp.hook_stop(str(self.src), {"session_id": SID, "stop_hook_active": False})
        self.assertNotIn("decision", d)
        self.assertIn("応答しない", d["systemMessage"])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            lp.hook_session_start(str(self.src), {"session_id": "s2"})
        self.assertIn("応答しない", err.getvalue())
        self.assertTrue((self.src / ".tmp" / "local-propagation" / "session-s2.json").exists())
        for argv in (["status", "--root", str(self.src)],
                     ["record", "--target", str(self.tgt), "--source", "HEAD", "--not-applicable", "x",
                      "--root", str(self.src)]):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                rc = lp.main(argv)
            self.assertEqual(rc, 3, argv)
            self.assertIn("応答しない", err.getvalue())

    def test_roots_uses_git_wrapper(self):  # U11
        import local_propagation as lp
        import local_targets as lt
        wt = self.tmp / "wt"
        git(self.src, "worktree", "add", "-q", "-b", "u11", str(wt))
        plain = self.tmp / "plain"
        plain.mkdir()
        for d in (self.src, wt, plain):
            self.assertEqual(Path(lp.roots(str(d))[1]).resolve(), Path(lt.main_root(str(d))).resolve(), d)
        lp = self.slow_git()
        with self.assertRaises(lp.GitTimeout):
            lp.roots(str(self.src))


# ---------- hook session-start ----------
class TestHookSessionStart(Base):
    def start_file(self, root=None, sid=SID):
        return Path(root or self.src) / ".tmp" / "local-propagation" / f"session-{sid}.json"

    def test_session_start_writes_started_at_once(self):  # S1
        self.assertEqual(self.hook("session-start").returncode, 0)
        first = json.loads(self.start_file().read_text(encoding="utf-8"))["started_at"]
        time.sleep(1.1)
        self.hook("session-start")
        self.assertEqual(json.loads(self.start_file().read_text(encoding="utf-8"))["started_at"], first)
        self.assertEqual(len(list(self.start_file().parent.iterdir())), 1)

    def test_session_start_reports_pending(self):  # S2
        self.write_targets()
        self.write_state(synced=self.base_commit)
        commit(self.src, ".claude/skills/x.md", T0)
        commit(self.src, ".claude/hooks/y.sh", T0 + 1)
        p = self.hook("session-start")
        self.assertIn(str(self.tgt), p.stdout)
        self.assertIn("2 件", p.stdout)

    def test_session_start_reports_none_and_broken(self):  # S3
        other = self.tmp / "tgt2"
        other.mkdir()
        git(other, "init", "-q")
        commit(other, "b.txt", T0)
        self.write_targets([str(self.tgt), str(other)])
        import local_propagation as lp
        self.write_state(synced="f" * 40, key=lp.target_key(str(other)))
        out = self.hook("session-start").stdout
        lines = [x for x in out.splitlines() if x.startswith("- 対象: ")]
        self.assertEqual(len(lines), 2)
        self.assertIn("基準が無い", out)
        self.assertIn("--reset-baseline", out)

    def test_session_start_silent_without_targets(self):  # S4
        p = self.hook("session-start")
        self.assertEqual(p.stdout.strip(), "")
        self.assertTrue(self.start_file().exists())

    def test_session_start_invalid_session_id(self):  # S5
        p = self.hook("session-start", sid="a/b")
        self.assertEqual(p.returncode, 0)
        d = self.src / ".tmp" / "local-propagation"
        self.assertFalse(d.exists() and any(d.iterdir()))

    def test_session_start_prunes_old_files(self):  # S6
        d = self.src / ".tmp" / "local-propagation"
        d.mkdir(parents=True)
        old, new = d / "session-old.json", d / "session-new.json"
        for f in (old, new):
            f.write_text('{"started_at": 1}', encoding="utf-8")
        now = time.time()
        os.utime(old, (now - 8 * 86400, now - 8 * 86400))
        os.utime(new, (now - 1 * 86400, now - 1 * 86400))
        self.hook("session-start")
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())

    def test_session_start_corrupt_targets_or_zero(self):  # S7
        self.write_targets(raw="{bad")
        p = self.hook("session-start")
        self.assertEqual((p.returncode, p.stdout.strip()), (0, ""))
        self.write_targets([])
        p = self.hook("session-start")
        self.assertEqual((p.returncode, p.stdout.strip()), (0, ""))

    def test_session_start_corrupt_state(self):  # S8
        self.write_targets()
        self.write_state(raw="{bad")
        self.assertIn("反映の記録が壊れている", self.hook("session-start").stdout)

    def test_session_start_unexpected_error(self):  # S9
        self.write_targets()
        p = self.hook("session-start", env={"LOCAL_PROPAGATION_TEST_RAISE": "1"})
        self.assertEqual(p.returncode, 0)
        self.assertIn("RuntimeError", p.stderr)

    def test_session_start_tampered_is_broken(self):  # S10
        self.write_targets()
        mid = commit(self.src, ".claude/skills/a.md", T0)
        log = [{"source": self.base_commit, "status": "applied", "target_commit": None, "reason": None, "at": "z"}]
        self.write_state(synced=mid, log=log)
        self.assertIn("--reset-baseline", self.hook("session-start").stdout)

    def test_session_start_skips_clean_and_unevaluable(self):  # S11
        self.write_targets([str(self.tgt), str(self.tmp / "missing")])
        self.write_state(synced=self.base_commit)
        self.assertEqual(self.hook("session-start").stdout.strip(), "")


# ---------- 入口 ----------
class TestEntries(Base):
    def run_entry(self, entry, ev, env=None):
        e = base_env(dict(env or {}, CLAUDE_PROJECT_DIR=str(self.src)))
        p = subprocess.run([BASH, str(entry)], input=json.dumps(ev), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=e)
        return p

    def test_stop_entry_passes_through(self):  # E1
        self.write_start()
        self.write_targets()
        self.write_state(synced=self.base_commit)
        commit(self.src, ".claude/skills/x.md", T1)
        direct = self.out_json(self.hook())
        p = self.run_entry(STOP_ENTRY, {"session_id": SID, "stop_hook_active": False})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), direct)

    def test_stop_entry_without_python(self):  # E2
        p = self.run_entry(STOP_ENTRY, {"session_id": SID, "stop_hook_active": False},
                           env={"LOCAL_PROPAGATION_PYTHON": str(self.tmp / "no-python")})
        self.assertEqual(p.returncode, 0)
        self.assertIn("systemMessage", json.loads(p.stdout))

    def test_stop_entry_active_skips_python(self):  # E3
        p = self.run_entry(STOP_ENTRY, {"session_id": SID, "stop_hook_active": True},
                           env={"LOCAL_PROPAGATION_PYTHON": str(self.tmp / "no-python")})
        self.assertEqual((p.returncode, p.stdout.strip()), (0, ""))

    def test_session_start_entry_passes_through(self):  # E4
        self.write_targets()
        self.write_state(synced=self.base_commit)
        commit(self.src, ".claude/skills/x.md", T0)
        direct = self.hook("session-start", sid="direct").stdout
        p = self.run_entry(START_ENTRY, {"session_id": SID, "hook_event_name": "SessionStart"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("1 件", p.stdout)
        self.assertEqual(p.stdout, direct)

    def test_session_start_entry_without_python(self):  # E5
        p = self.run_entry(START_ENTRY, {"session_id": SID},
                           env={"LOCAL_PROPAGATION_PYTHON": str(self.tmp / "no-python")})
        self.assertEqual((p.returncode, p.stdout.strip()), (0, ""))


def startable_python_after_fake():
    """偽の python3 を先頭に置いた時、入口が次に選べる python・py（WindowsApps の外で起動できる）があるか。"""
    for cand in ("python", "py"):
        w = shutil.which(cand)
        if not w or "WindowsApps" in w:
            continue
        if subprocess.run([w, "-c", "print(1)"], capture_output=True).returncode == 0:
            return True
    return False


class TestEntriesRev5(Base):
    run_entry = TestEntries.run_entry

    def fake(self, name, code):
        d = self.tmp / ("bin-" + name)
        d.mkdir(exist_ok=True)
        f = d / name
        f.write_text("#!/bin/sh\nexit %d\n" % code, encoding="utf-8", newline="\n")
        os.chmod(f, 0o755)
        return d, f

    def fake_path_env(self):
        d, _ = self.fake("python3", 1)
        return {"PATH": str(d) + os.pathsep + os.environ.get("PATH", "")}

    def run_entry_nopy(self, entry, ev, env):
        e = base_env(dict(env, CLAUDE_PROJECT_DIR=str(self.src)))
        e.pop("LOCAL_PROPAGATION_PYTHON", None)
        return subprocess.run([BASH, str(entry)], input=json.dumps(ev), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=e)

    def test_stop_entry_reports_crash(self):  # E6
        _, f = self.fake("crashpy", 3)
        p = self.run_entry(STOP_ENTRY, {"session_id": SID, "stop_hook_active": False},
                           env={"LOCAL_PROPAGATION_PYTHON": str(f)})
        self.assertEqual(p.returncode, 0, p.stderr)
        d = json.loads(p.stdout)
        self.assertIn("異常終了", d["systemMessage"])
        self.assertIn("exit 3", d["systemMessage"])

    @unittest.skipUnless(startable_python_after_fake(), "WindowsApps の外で起動できる python・py が PATH に無い")
    def test_session_start_entry_skips_unstartable_python(self):  # E7
        self.write_targets()
        self.write_state(synced=self.base_commit)
        commit(self.src, ".claude/skills/x.md", T0)
        p = self.run_entry_nopy(START_ENTRY, {"session_id": SID, "hook_event_name": "SessionStart"},
                                self.fake_path_env())
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("1 件", p.stdout)

    @unittest.skipUnless(startable_python_after_fake(), "WindowsApps の外で起動できる python・py が PATH に無い")
    def test_stop_entry_skips_unstartable_python(self):  # E8
        self.write_start()
        self.write_targets()
        self.write_state(synced=self.base_commit)
        commit(self.src, ".claude/skills/x.md", T1)
        p = self.run_entry_nopy(STOP_ENTRY, {"session_id": SID, "stop_hook_active": False},
                                self.fake_path_env())
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["decision"], "block")


if __name__ == "__main__":
    unittest.main()
