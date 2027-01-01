"""local_propagation.py と 2 つの入口（Stop・SessionStart）の試験。

改善を端末ローカルの対象（gitignore した .claude/local-targets.json）へ反映したかを記録し、
記録の無いまま session を終えようとしたら止める仕組みを確かめる。パスはすべて一時ディレクトリの架空のもの。
対応: 設計 .tmp/work/cr102/design.md rev.5 のテスト戦略（CR-102）と、
.tmp/work/cr102/stage2/record-v2/design-rev6.md rev.6〜rev.6.5 のテスト戦略（record を commit ごとの判断にする）と、
.tmp/work/cr102/stage2/stop-attribution/design.md rev.7 のテスト戦略（PostToolUse の入口でこの session の commit を
記録し、Stop はその commit だけで止める。試験 A*）と、.tmp/work/cr102/stage2/register-hooks/plan.md §3 rev.7.4 の
テスト戦略（帰属を確かめられない commit の知らせと止める時の文。試験 A27・A28）。入口は 3 本（Stop・SessionStart・PostToolUse）。
さらに .tmp/work/cr102/stage2/transcript-recovery/design.md rev.7.5 のテスト戦略（中断された PostToolUse の記録を
Stop で transcript から拾い直す。試験 P1〜P11・T1〜T16。transcript は試験の中で合成した物だけ）。
CR-117 の設計（.tmp/work/CR-117/design.md、rev.8）のテスト戦略（status の明細の行に要素の名前を出す・「ほか n 件」と
同じ秒の注記の条件。TestStatus の T14〜T27・R34・TestStopMoreHint の H31〜H34）。
CR-247 の設計（.tmp/work/CR-247/d456/design.md）のテスト戦略（1 回止めた後の 2 回目の知らせ・会話の始まりに検査できなかった時の
知らせ・transcript のパスの確かめ。N1〜N12・E3・E3b・S9・S13・U9・P12・P13 と TestTranscriptRecovery の T17）。
CR-203 の設計（.tmp/work/CR-203x/design-v4.md、rev.9）のテスト戦略（既にある記録で止めると決まっている回は拾い直さない。
TestStopKnownBlock の K1〜K10、場面を直した T5・T8・T9・T11・T13・N5・P11、P14〜P16・A29・A30）。
実行: python .claude/hooks/test_local_propagation.py
"""
import atexit
import contextlib
import io
import json
import os
import shlex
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
POST_ENTRY = HERE / "post-tool-local-propagation.sh"
START_ENTRY = HERE / "session-start-local-propagation.sh"
sys.path.insert(0, str(HERE))

SID = "sess-1"
T0 = 1_700_000_000          # 開始時刻の前の commit の時刻
START = T0 + 1000           # session の開始時刻
T1 = T0 + 2000              # 開始時刻の後の commit の時刻
BASE_AT = "2026-12-02T00:00:00Z"  # write_state の基準の行の at（rev.6.3 M-H）
AUTO = object()                    # write_state の floor_at の既定の番兵（rev.6.4 L-J）

# 設計の逐語（design-rev6.md）。rev.6.1 M-4・rev.6.3・rev.6.2 M-A・rev.6.5 L-K・rev.6.1 H-1・L-1・L-2
RECORD_HINT_V = ('python .claude/hooks/local_propagation.py record --target "{path}" --source <未反映の commit> '
                 '[--source <未反映の commit> ...] '
                 '(--target-commit <対象の commit> | --not-applicable "<何を見て当てはまらないと判断したか>")')
BASELINE_HINT_V = ('python .claude/hooks/local_propagation.py record --target "{path}" --source HEAD '
                   '(--target-commit <対象の commit> | --not-applicable "<何を見て当てはまらないと判断したか>")')
RESET_HINT_V = ('python .claude/hooks/local_propagation.py record --target "{path}" --source HEAD '
                '--not-applicable "<理由>" --reset-baseline')
RESET_KEEP_HINT_V = ('python .claude/hooks/local_propagation.py record --target "{path}" --source {synced} '
                     '--not-applicable "<理由>" --reset-baseline')
TARGET_CHOICE_V = '(--target-commit <対象の commit> | --not-applicable "<何を見て当てはまらないと判断したか>")'
# rev.7.4（.tmp/work/cr102/stage2/register-hooks/plan.md §3）の逐語
OWN_ONLY_V = ("この session が作ったと確かめた commit だけで止める。確かめられない commit は、この session が作った物なら"
              "反映して record し、別の session の物は代わりに record しない"
              "（その session が record する。誰も判断しない時は運用者に判断を求める）")
UNSURE_V = ("確かめられないのは、コマンドに commit の語が無い・出力に commit の行が出ない commit"
            "（-q・出力を捨てたもの・スクリプトや別名の中・rebase・merge など）")
OTHERS_NOTICE_V = ("この session が作ったと確かめられない移植できる要素の commit に反映の記録が無い"
                   "（止めない。この session が作った物なら反映して record する。別の session の物は代わりに record せず、"
                   "その session が record する。誰も判断しない時は運用者に判断を求める）")
OTHER_LINE_V = "  - この session が作ったと確かめられない commit（止めない。この session が作った物なら record する）: {path}: {n} 件（{shas}）"
NOTICE_HEAD_V = OTHERS_NOTICE_V + "。" + UNSURE_V + "。\n"
BLOCK_HEAD_V = "反映の記録が無い（CLAUDE.md の KH-0021）。" + OWN_ONLY_V + "。" + UNSURE_V + "。\n"
MORE_V = "ほか {n} 件（status で全件）"
MORE_PLAIN_V = "ほか {n} 件"                 # rev.8 B: 基準が ok でない時
NAMES_FAILED_V = "local-propagation: 対象: {path}: 変えた要素の名前を取れなかったので sha だけを出す"   # rev.8 A の規則 8
SAME_SEC_V = "床の行を 1 つに決められない（同じ秒の記録）"
ONE_SOURCE_V = "基準を作る record は --source を 1 つにする"
NOT_PORTABLE_V = (".claude/skills/_shared/compliance-status.json",
                  ".claude/skills/_shared/scripts/check_compliance_status.py",
                  ".claude/skills/_shared/scripts/test_check_compliance_status.py",
                  ".claude/skills/_shared/compliance-roadmap.md")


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


def commit_files(repo, rels, when, text="x"):
    """複数の file を 1 つの commit で変える（T13。CR-117 へ移した T15 も使う）。"""
    for rel in rels:
        f = Path(repo) / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f"{text}{when}\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", f"c {len(rels)} files {when}", when=when)
    return git(repo, "rev-parse", "HEAD")


def commit_index(repo, paths, when):
    """path のバイト列を index に直に入れて commit する（file 名に使えない字の試験。rev.8）。作業ツリーに file は作らない。"""
    conf = ["-c", "core.protectNTFS=false", "-c", "core.protectHFS=false"]
    blob = git(repo, "rev-parse", "HEAD:README.md")   # 中身は見ないので、ある blob を使い回す
    data = b"".join(b"100644 " + blob.encode() + b"\t" + x + b"\0" for x in paths)
    p = subprocess.run(["git", *conf, "update-index", "-z", "--index-info"], cwd=str(repo), input=data,
                       capture_output=True, env=base_env())
    if p.returncode != 0:
        raise AssertionError(p.stderr)
    git(repo, *conf, "commit", "-q", "-m", f"index {when}", when=when)
    return git(repo, "rev-parse", "HEAD")


def row_of(source, at, status="applied"):
    return {"source": source, "status": status, "target_commit": None, "reason": None, "at": at}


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

    def write_state(self, synced=None, log=None, raw=None, key=None, root=None, floor_at=AUTO):
        """floor_at（rev.6.4 L-J）: 既定の AUTO は synced がある時に基準の行の at（BASE_AT）を書く。
        None なら書かない。文字列ならその値を書く。"""
        p = self.state_path(root)
        p.parent.mkdir(parents=True, exist_ok=True)
        if raw is not None:
            p.write_text(raw, encoding="utf-8")
            return
        import local_propagation as lp
        k = key or lp.target_key(str(self.tgt))
        if log is None:
            log = [{"source": synced, "status": "not-applicable", "target_commit": None,
                    "reason": "基準", "at": BASE_AT}] if synced else []
        entry = {"log": log}
        if synced:
            entry["synced"] = synced
        if floor_at is AUTO:
            floor_at = BASE_AT if synced else None
        if floor_at is not None:
            entry["floor_at"] = floor_at
        p.write_text(json.dumps({"schema": "local-propagation/v1", "targets": {k: entry}}), encoding="utf-8")

    def read_state(self, root=None):
        return json.loads(self.state_path(root).read_text(encoding="utf-8"))

    def entry(self, root=None):
        return list(self.read_state(root)["targets"].values())[0]

    def status_json(self):
        p = self.run_cli("status", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)["targets"][0]

    def run_hint(self, cmd):
        """案内の命令を --root なしで動かす（CLAUDE_PROJECT_DIR = src。相対の script は SCRIPT に差し替える）。"""
        toks = [t[1:-1] if len(t) >= 2 and t[0] == t[-1] == '"' else t for t in shlex.split(cmd, posix=False)]
        self.assertEqual(toks[:3], ["python", ".claude/hooks/local_propagation.py", "record"], cmd)
        # -S: site-packages の .pth を読まない（読むと起動が重い端末がある。CR-235）
        return subprocess.run([sys.executable, "-S", str(SCRIPT), *toks[2:]], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=base_env({"CLAUDE_PROJECT_DIR": str(self.src)}))

    def run_record(self, *args):
        """--source を繰り返す record（R24〜R27）。"""
        return self.run_cli("record", "--target", str(self.tgt), *args)

    def write_start(self, started=START, root=None, sid=SID, raw=None):
        p = Path(root or self.src) / ".tmp" / "local-propagation" / f"session-{sid}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(raw if raw is not None else json.dumps({"started_at": started}), encoding="utf-8")
        return p

    # --- この session の commit の記録（rev.7 D1 の 5 と同じ形） ---
    def commits_file(self, sid=SID, root=None):
        return Path(root or self.src) / ".tmp" / "local-propagation" / f"commits-{sid}.txt"

    def own(self, *shas, sid=SID, root=None):
        f = self.commits_file(sid, root)
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(f, "a", encoding="utf-8") as fh:
            for sha in shas:
                fh.write(sha + "\n")

    def own_lines(self, sid=SID, root=None):
        return self.commits_file(sid, root).read_text(encoding="utf-8").splitlines()

    def post_tool(self, command, response, sid=SID, tool="Bash", event="PostToolUse", env=None, error=None):
        ev = {"session_id": sid, "hook_event_name": event, "tool_name": tool, "tool_input": {"command": command}}
        if response is not None:
            ev["tool_response"] = response
        if error is not None:
            ev["error"] = error
        return self.run_cli("hook", "post-tool", stdin=json.dumps(ev, ensure_ascii=False), env=env)

    # --- 実行 ---
    def run_cli(self, *args, root=None, stdin=None, env=None):
        p = subprocess.run([sys.executable, "-S", str(SCRIPT), *args, "--root", str(root or self.src)],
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

    def test_load_state_rejects_non_sha_source_and_hook_blocks(self):  # U14
        """rev.6.6 M-1: 行の source が 40 桁の sha の文字列でない記録は壊れた記録。hook stop は H10 と同じく止める。"""
        import local_propagation as lp
        self.write_targets()
        c = commit(self.src, ".claude/skills/x.md", T1)
        self.write_start()
        self.own(c)                                  # rev.7: この session の commit
        for src in ([], {}, "abc"):
            row = {"source": src, "status": "applied", "target_commit": None, "reason": None, "at": BASE_AT}
            self.write_state(synced=self.base_commit, log=[row], floor_at=BASE_AT)
            st, err = lp.load_state(self.src)
            self.assertIsNone(st, src)
            self.assertTrue(any("source" in e for e in err), err)
            d = self.out_json(self.hook())
            self.assertEqual(d["decision"], "block", src)
            self.assertIn("記録が壊れている", d["reason"])
        self.assertTrue(c)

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
        """rev.6（rev.6.1 M-1・rev.6.2・rev.6.5 M-J）: floor_at があり、source == synced かつ at == floor_at の行があれば ok。
        最後の行が基準と違っても ok。synced だけを別の行の source に書き換えると broken。
        entry は手で作り、行ごとに別の ISO8601 の at を書く。"""
        import local_propagation as lp
        head = commit(self.src, ".claude/skills/x.md", T0)
        c2 = commit(self.src, ".claude/skills/y.md", T0 + 1)
        git(self.src, "checkout", "-q", "-b", "side")
        side = commit(self.src, "side.txt", T0 + 2)
        git(self.src, "checkout", "-q", "main")
        at0, at1 = "2026-12-02T00:00:00Z", "2026-12-02T00:00:01Z"
        log_for = lambda s: [row_of(s, at0)]
        two = [row_of(head, at0), row_of(c2, at1)]
        self.assertEqual(lp.base_state(self.src, {"log": []}), "none")
        self.assertEqual(lp.base_state(self.src, {"synced": head, "floor_at": at0, "log": log_for(head)}), "ok")
        self.assertEqual(lp.base_state(self.src, {"synced": head, "floor_at": at0, "log": two}), "ok")
        self.assertEqual(lp.base_state(self.src, {"synced": c2, "floor_at": at0, "log": two}), "broken")
        self.assertEqual(lp.base_state(self.src, {"synced": "f" * 40, "floor_at": at0, "log": log_for("f" * 40)}),
                         "broken")
        self.assertEqual(lp.base_state(self.src, {"synced": side, "floor_at": at0, "log": log_for(side)}), "broken")
        self.assertEqual(lp.base_state(self.src, {"synced": head, "floor_at": at0, "log": []}), "broken")

    def test_load_state_rejects_bad_floor_at(self):  # U12
        """rev.6.1 M-1: floor_at があれば ISO8601（YYYY-MM-DDTHH:MM:SSZ）の文字列であることを読み込みで確かめる。"""
        import local_propagation as lp

        def st(fa):
            return {"schema": "local-propagation/v1", "targets": {"k": {
                "synced": "a" * 40, "floor_at": fa, "log": [row_of("a" * 40, BASE_AT)]}}}
        self.state_path().parent.mkdir(parents=True, exist_ok=True)
        for bad in (123, "z", "2026-12-02"):
            self.state_path().write_text(json.dumps(st(bad)), encoding="utf-8")
            got, err = lp.load_state(self.src)
            self.assertIsNone(got, bad)
            self.assertTrue(err, bad)
        self.state_path().write_text(json.dumps(st(BASE_AT)), encoding="utf-8")
        got, err = lp.load_state(self.src)
        self.assertIsNotNone(got, err)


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
        self.assertIn(RESET_HINT_V.format(path=str(self.tgt)), p.stdout)   # rev.6.4: 解決できない synced は --source HEAD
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

    def test_status_and_hook_ignore_not_portable_ledger(self):  # T12
        """rev.6 D3・rev.6.1 L-1: NOT_PORTABLE の file だけを変えた commit は status・hook とも数えない（4 つのうち 2 つ）。"""
        self.write_targets()
        self.write_state(synced=self.base_commit)
        self.write_start()
        commit(self.src, NOT_PORTABLE_V[0], T1)
        commit(self.src, NOT_PORTABLE_V[2], T1 + 1)
        self.assertEqual(self.status_json()["pending"], [])
        self.assertIsNone(self.out_json(self.hook()))

    def test_status_counts_commit_with_ledger_and_skill(self):  # T13
        """rev.6 D3: 台帳と skill を両方変えた commit は数える。"""
        self.write_targets()
        self.write_state(synced=self.base_commit)
        self.write_start()
        c = commit_files(self.src, [NOT_PORTABLE_V[0], ".claude/skills/x/SKILL.md"], T1)
        self.own(c)                                  # rev.7: この session の commit
        self.assertEqual(self.status_json()["pending"], [c])
        self.assertEqual(self.out_json(self.hook())["decision"], "block")

    def test_status_missing_floor_at_is_broken_with_keep_hint(self):  # U13
        """rev.6.2・rev.6.4 M-I の分岐 2: floor_at の無い記録（rev.5）は broken。案内は今の synced の 40 桁で置き直す。"""
        import local_propagation as lp
        self.write_targets()
        self.write_state(synced=self.base_commit, floor_at=None)
        self.assertEqual(lp.base_state(self.src, self.entry()), "broken")
        self.assertIn(RESET_KEEP_HINT_V.format(path=str(self.tgt), synced=self.base_commit),
                      self.run_cli("status").stdout)


    # --- rev.8（CR-117）: 明細の行の要素の名前 ---
    def ok_state(self):
        self.write_targets()
        self.write_state(synced=self.base_commit)

    def detail(self, out=None):
        """文の status の明細の行（"  - " で始まる行）。行は改行文字だけで割る。"""
        if out is None:
            p = self.run_cli("status")
            self.assertEqual((p.returncode, p.stderr), (0, ""))
            out = p.stdout
        return [x for x in out.split("\n") if x.startswith("  - ")]

    @contextlib.contextmanager
    def names_log(self, fake):
        """名前の git log（引数に --name-only がある呼び出し）だけを fake(cwd, 本物を呼ぶ関数) に替える。"""
        import local_propagation as lp
        real = lp.git

        def git_(cwd, *args):
            return fake(cwd, lambda: real(cwd, *args)) if "--name-only" in args else real(cwd, *args)

        with mock.patch.object(lp, "git", git_):
            yield lp

    def status_text(self, lp):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = lp.main(["status", "--root", str(self.src)])
        return rc, out.getvalue(), err.getvalue()

    def test_status_shows_element_names(self):  # T14
        self.ok_state()
        c = commit(self.src, ".claude/skills/foo-skill/SKILL.md", T0)
        lines = self.run_cli("status").stdout.split("\n")
        i = next(i for i, x in enumerate(lines) if c[:8] in x)
        self.assertEqual(lines[i], f"  - {c[:8]} .claude/skills/foo-skill")
        self.assertEqual(lines[i + 1], "  記録: " + RECORD_HINT_V.format(path=str(self.tgt)))

    def test_status_element_names_capped_at_three(self):  # T15
        self.ok_state()
        names = [".claude/hooks/delta.sh"] + [f".claude/skills/{x}/SKILL.md" for x in
                                              ("alpha", "bravo", "charlie", "echo", "foxtrot")]
        shas = [commit_files(self.src, names[:n], T0 + n) for n in (3, 4, 6)]
        three = ".claude/hooks/delta.sh .claude/skills/alpha .claude/skills/bravo"
        self.assertEqual(self.detail(), [f"  - {shas[2][:8]} {three} ほか 3", f"  - {shas[1][:8]} {three} ほか 1",
                                         f"  - {shas[0][:8]} {three}"])

    def test_status_element_name_with_line_separator(self):  # T16
        self.ok_state()
        c = commit_index(self.src, [".claude/skills/we\u2028@ird/SKILL.md".encode()], T0)
        self.assertEqual(self.detail(), [f"  - {c[:8]} .claude/skills/we\\u2028@ird"])

    def test_status_element_names_are_per_commit_and_deduped(self):  # T17
        self.ok_state()
        c1 = commit_files(self.src, [".claude/skills/x/SKILL.md", ".claude/skills/x/ref/a.md"], T0)
        c2 = commit_files(self.src, [".claude/agents/a.md", NOT_PORTABLE_V[0]], T0 + 1)
        self.assertEqual(self.detail(), [f"  - {c2[:8]} .claude/agents/a.md", f"  - {c1[:8]} .claude/skills/x"])

    def test_status_rename_shows_both_names(self):  # T18
        commit(self.src, ".claude/skills/old/SKILL.md", T0)
        self.write_targets()
        self.write_state(synced=git(self.src, "rev-parse", "HEAD"))
        git(self.src, "mv", ".claude/skills/old", ".claude/skills/new")
        git(self.src, "commit", "-q", "-m", "mv", when=T0 + 1)
        c = git(self.src, "rev-parse", "HEAD")
        self.assertEqual(self.detail(), [f"  - {c[:8]} .claude/skills/new .claude/skills/old"])

    def test_status_quoted_file_name_is_shown_escaped(self):  # T19
        self.ok_state()
        c = commit_index(self.src, [b".claude/hooks/a\tb.sh", '.claude/skills/q"\u2028b/SKILL.md'.encode()], T0)
        self.assertEqual(self.detail(), [f"  - {c[:8]} .claude/hooks/a\\tb.sh .claude/skills/q\\\"\\u2028b"])

    def test_status_merge_commit_shows_sha_only(self):  # T20（merge の行は直す前から同じ形）
        self.ok_state()
        rel = ".claude/skills/x/SKILL.md"
        git(self.src, "checkout", "-q", "-b", "side")
        commit_files(self.src, [rel], T0, text="side")
        git(self.src, "checkout", "-q", "main")
        self.ok_state()   # side の commit が設定の file を持ち去るので書き直す
        commit_files(self.src, [rel], T0 + 1, text="main")
        git(self.src, "merge", "-q", "side", check=False)   # 衝突で止まる
        (self.src / rel).write_text("both\n", encoding="utf-8")
        git(self.src, "add", rel)
        git(self.src, "commit", "-q", "-m", "merge", when=T0 + 2)
        c = git(self.src, "rev-parse", "HEAD")
        self.assertEqual(len(git(self.src, "log", "-1", "--format=%P").split()), 2)
        self.ok_state()
        lines = self.detail()
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0], f"  - {c[:8]}")

    def test_status_names_failure_falls_back_to_sha(self):  # T21
        tgt2 = self.tmp / "tgt2"
        tgt2.mkdir()
        git(tgt2, "init", "-q", "-b", "main")
        self.ok_state()
        d = self.read_state()
        import local_propagation as lp
        d["targets"][lp.target_key(str(tgt2))] = self.entry()
        self.write_state(raw=json.dumps(d))
        self.write_targets([str(self.tgt), str(tgt2)])
        c1 = commit_index(self.src, [b".claude/skills/x/SKILL.md"], T0)
        c2 = commit_index(self.src, [b".claude/agents/a.md"], T0 + 1)
        plain = [f"  - {c2[:8]}", f"  - {c1[:8]}"]
        named = [f"  - {c2[:8]} .claude/agents/a.md", f"  - {c1[:8]} .claude/skills/x"]
        note = [NAMES_FAILED_V.format(path=str(x)) + "\n" for x in (self.tgt, tgt2)]

        def timeout():
            raise lp.GitTimeout("test")

        for label, fail, n_fail, lines, errs in (("rc", lambda: (1, ""), 1, plain + named, note[0]),
                                                 ("timeout", timeout, 1, plain + named, note[0]),
                                                 ("2 つとも", timeout, 2, plain + plain, note[0] + note[1])):
            calls = []

            def fake(cwd, real):
                calls.append(1)
                return fail() if len(calls) <= n_fail else real()

            with self.subTest(label), self.names_log(fake):
                rc, out, err = self.status_text(lp)
                self.assertEqual(rc, 0, err)
                self.assertEqual(self.detail(out), lines)
                self.assertEqual(err, errs)

    def test_names_are_not_read_outside_text_status(self):  # T22（直す前から通る守り）
        self.write_start()
        self.ok_state()
        c = commit_index(self.src, [b".claude/skills/x/SKILL.md"], T1)
        self.own(c)
        calls = []

        def fake(cwd, real):
            calls.append(1)
            return real()

        with self.names_log(fake) as lp:
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(lp.main(["status", "--json", "--root", str(self.src)]), 0)
                self.assertEqual(json.loads(out.getvalue())["targets"][0]["pending"], [c])
                self.assertEqual(lp.hook_stop(str(self.src), {"session_id": SID})["decision"], "block")
                lp.hook_session_start(str(self.src), {"session_id": "s2"})
                self.assertIn(c[:8], out.getvalue().split("\n", 1)[1])
                self.assertEqual(lp.main(["record", "--target", str(self.tgt), "--source", c, "--not-applicable", "x",
                                          "--root", str(self.src)]), 0)
            for label, setup, word in (("0 件", lambda: None, "未反映 0 件"),
                                       ("none", lambda: self.state_path().unlink(), "基準が無い"),
                                       ("broken", lambda: self.write_state(synced="f" * 40), "基準が壊れている")):
                setup()
                rc, text, _err = self.status_text(lp)
                self.assertEqual(rc, 0, label)
                self.assertIn(word, text)
        self.assertEqual(calls, [])

    def test_status_element_name_escapes_format_and_space_chars(self):  # T23
        self.ok_state()
        names = ("a\u202eb", "b ほか 9", "c\U000e0001")
        c = commit_index(self.src, [f".claude/skills/{n}/SKILL.md".encode() for n in names], T0)
        self.assertEqual(self.detail(), [f"  - {c[:8]} .claude/skills/a\\u202eb .claude/skills/b\\u0020ほか\\u00209 "
                                         ".claude/skills/c\\U000e0001"])

    def test_status_element_name_escapes_each_listed_char(self):  # T27
        """設計が挙げた残りの字: 引用される \\・改行・末尾の "、引用されない U+0085・U+2029。"""
        self.ok_state()
        c1 = commit_index(self.src, [b'.claude/agents/a"', b".claude/skills/b\\c/SKILL.md",
                                     b".claude/skills/d\ne/SKILL.md"], T0)
        c2 = commit_index(self.src, [f".claude/skills/{n}/SKILL.md".encode() for n in ("f\u0085g", "h\u2029i")], T0 + 1)
        self.assertEqual(self.detail(), [
            f"  - {c2[:8]} .claude/skills/f\\u0085g .claude/skills/h\\u2029i",
            f"  - {c1[:8]} .claude/agents/a\\\" .claude/skills/b\\\\c .claude/skills/d\\ne"])

    def test_status_last_file_name_keeps_trailing_separator(self):  # T24
        self.ok_state()
        c = commit_index(self.src, [".claude/agents/a.md\u2028".encode()], T0)
        self.assertEqual(self.detail(), [f"  - {c[:8]} .claude/agents/a.md\\u2028"])

    def test_status_element_name_with_invalid_utf8(self):  # T25
        self.ok_state()
        c = commit_index(self.src, [b".claude/skills/a\xffb/SKILL.md"], T0)
        self.assertEqual(self.detail(), [f"  - {c[:8]} .claude/skills/a\ufffdb"])

    def test_status_tolerates_broken_name_log(self):  # T26（期待が sha だけの行は直す前から通る守り）
        self.ok_state()
        c = commit_index(self.src, [b".claude/skills/x/SKILL.md"], T0)
        for label, text, tail in (("空", "", ""),
                                  ("見出しの前の path", f".claude/skills/x/SKILL.md\n@{c}", ""),
                                  ("知らない sha", "@" + "a" * 40 + "\n\n.claude/skills/x/SKILL.md", ""),
                                  ("PORTABLE の外", f"@{c}\n\ndocs/a.md", ""),
                                  ("空の行だけ", f"@{c}\n\n\n", ""),
                                  ("閉じない引用符", f'@{c}\n\n".claude/skills/abc/SKILL.md', " .claude/skills/abc")):
            with self.subTest(label), self.names_log(lambda cwd, real: (0, text)) as lp:
                rc, out, err = self.status_text(lp)
                self.assertEqual((rc, err), (0, ""))
                self.assertEqual(self.detail(out), [f"  - {c[:8]}{tail}"])


# ---------- record ----------
class TestRecord(Base):
    def setUp(self):
        super().setUp()
        self.write_targets()

    def test_record_applied_keeps_baseline_and_clears_pending(self):  # R1
        """rev.6（D1）: record は行を 1 つ足し、基準（ok）を動かさない。その commit は status の未反映から消える。"""
        self.write_state(synced=self.base_commit)
        head = commit(self.src, ".claude/skills/x.md", T0)
        p = self.record("--target-commit", self.tgt_commit, source=head)
        self.assertEqual(p.returncode, 0, p.stderr)
        e = self.entry()
        self.assertEqual(e["synced"], self.base_commit)
        self.assertEqual(len(e["log"]), 2)
        self.assertEqual(self.status_json()["pending"], [])
        row = e["log"][-1]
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
        e = self.entry()
        self.assertEqual(e["synced"], self.base_commit)
        self.assertEqual(e.get("floor_at"), e["log"][-1]["at"])   # rev.6.2 M-B

    def test_record_same_source_twice(self):  # R4
        """rev.6: 同じ source を 2 回 record しても誤りにならず 2 行残る。基準は動かず、未反映は増えない。"""
        self.write_state(synced=self.base_commit)
        c = commit(self.src, ".claude/skills/x.md", T0)
        before = self.status_json()["pending"]
        self.assertEqual(self.record("--not-applicable", "a", source=c).returncode, 0)
        self.assertEqual(self.record("--not-applicable", "b", source=c).returncode, 0)
        e = self.entry()
        self.assertEqual([r["source"] for r in e["log"][1:]], [c, c])
        self.assertEqual(e["synced"], self.base_commit)
        after = self.status_json()["pending"]
        self.assertEqual(before, [c])
        self.assertEqual(after, [])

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

    def test_record_accepts_late_source_below_baseline(self):  # R8
        """rev.6（D1 遅れた record）: 基準の祖先の source を受け付けて行を足す。基準は動かず、未反映は変わらない。"""
        old = self.base_commit
        new = commit(self.src, ".claude/skills/x.md", T0)
        self.write_state(synced=new)
        commit(self.src, ".claude/skills/y.md", T0 + 1)
        before = self.status_json()["pending"]
        p = self.record("--not-applicable", "x", source=old)
        self.assertEqual(p.returncode, 0, p.stderr)
        e = self.entry()
        self.assertEqual(e["synced"], new)
        self.assertEqual([r["source"] for r in e["log"]], [new, old])
        self.assertEqual(self.status_json()["pending"], before)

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
        e = self.entry()
        self.assertEqual(e["synced"], self.base_commit)
        self.assertEqual(e.get("floor_at"), e["log"][-1]["at"])   # rev.6.2 M-B
        self.assertEqual(self.status_json()["base"], "ok")

    def test_record_ok_rejects_reset(self):  # R13
        self.write_state(synced=self.base_commit)
        self.assertExit2(self.record("--not-applicable", "x", "--reset-baseline"))

    def test_record_unexpected_error_exit3(self):  # R14
        p = self.run_cli("record", "--target", str(self.tgt), "--source", "HEAD", "--not-applicable", "x",
                         env={"LOCAL_PROPAGATION_TEST_RAISE": "1"})
        self.assertEqual(p.returncode, 3)

    def test_record_none_accepts_reset(self):  # R15
        self.assertEqual(self.record("--not-applicable", "x", "--reset-baseline").returncode, 0)
        e = self.entry()
        self.assertEqual(e["synced"], self.base_commit)
        self.assertEqual(e.get("floor_at"), e["log"][-1]["at"])   # rev.6.2 M-B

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
        """rev.6.1 M-4: RECORD_HINT は設計の逐語。<未反映の commit> を実在の sha に、[--source …] を消し、
        <対象の commit> を実在の対象の commit にした命令が（--root なしで）exit 0。"""
        import local_propagation as lp
        self.write_state(synced=self.base_commit)
        c = commit(self.src, ".claude/skills/x.md", T0)
        self.assertEqual(getattr(lp, "RECORD_HINT", None), RECORD_HINT_V)
        cmd = (RECORD_HINT_V.format(path=str(self.tgt)).replace(" [--source <未反映の commit> ...]", "")
               .replace("<未反映の commit>", c).replace(TARGET_CHOICE_V, f"--target-commit {self.tgt_commit}"))
        p = self.run_hint(cmd)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.entry()["synced"], self.base_commit)
        self.assertEqual(self.status_json()["pending"], [])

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

    def test_record_one_of_two_keeps_other_pending(self):  # R23
        """rev.6 問題 1 の回帰: 2 つの未反映 c1・c2 のうち c2 だけを record すると、c1 は未反映に残る。"""
        self.write_state(synced=self.base_commit)
        c1 = commit(self.src, ".claude/skills/a.md", T0)
        c2 = commit(self.src, ".claude/skills/b.md", T0 + 1)
        p = self.record("--target-commit", self.tgt_commit, source=c2)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.status_json()["pending"], [c1])

    def test_record_multiple_sources(self):  # R24
        """rev.6 D4: --source c1 --source c2 で 2 行（同じ status・target_commit・at）。両方が未反映から消える。"""
        self.write_state(synced=self.base_commit)
        c1 = commit(self.src, ".claude/skills/a.md", T0)
        c2 = commit(self.src, ".claude/skills/b.md", T0 + 1)
        p = self.run_record("--source", c1, "--source", c2, "--target-commit", self.tgt_commit)
        self.assertEqual(p.returncode, 0, p.stderr)
        e = self.entry()
        rows = e["log"][1:]
        self.assertEqual(sorted(r["source"] for r in rows), sorted([c1, c2]))
        self.assertEqual({(r["status"], r["target_commit"], r["reason"], r["at"]) for r in rows},
                         {("applied", self.tgt_commit, None, rows[0]["at"])})
        self.assertEqual(e["synced"], self.base_commit)
        self.assertEqual(self.status_json()["pending"], [])

    def test_record_multiple_sources_all_or_nothing(self):  # R25
        """rev.6 D4: 1 つでも解決できない source があれば exit 2 で何も書かない（順序を問わない）。"""
        self.write_state(synced=self.base_commit)
        c1 = commit(self.src, ".claude/skills/a.md", T0)
        before = self.state_path().read_bytes()
        for srcs in ((c1, "nosuch"), ("nosuch", c1)):
            p = self.run_record("--source", srcs[0], "--source", srcs[1], "--not-applicable", "x")
            self.assertExit2(p)
            self.assertEqual(self.state_path().read_bytes(), before, srcs)

    def test_record_baseline_none_requires_single_source(self):  # R26
        """rev.6.1 H-1: 基準が none の時に --source が 2 つ以上なら exit 2 で何も書かない。"""
        self.write_state(raw=json.dumps({"schema": "local-propagation/v1", "targets": {}}))
        c1 = commit(self.src, ".claude/skills/a.md", T0)
        c2 = commit(self.src, ".claude/skills/b.md", T0 + 1)
        before = self.state_path().read_bytes()
        p = self.run_record("--source", c1, "--source", c2, "--not-applicable", "x")
        self.assertExit2(p)
        self.assertIn(ONE_SOURCE_V, p.stderr)
        self.assertEqual(self.state_path().read_bytes(), before)

    def test_record_reset_requires_single_source(self):  # R27
        """rev.6.1 H-1: broken で --reset-baseline の時に --source が 2 つ以上なら exit 2 で何も書かない。"""
        self.write_state(synced="f" * 40)
        c1 = commit(self.src, ".claude/skills/a.md", T0)
        c2 = commit(self.src, ".claude/skills/b.md", T0 + 1)
        before = self.state_path().read_bytes()
        p = self.run_record("--source", c1, "--source", c2, "--not-applicable", "x", "--reset-baseline")
        self.assertExit2(p)
        self.assertIn(ONE_SOURCE_V, p.stderr)
        self.assertEqual(self.state_path().read_bytes(), before)

    def test_record_baseline_hint_runs(self):  # R29
        """rev.6.1 M-4: 基準が none の時の案内は BASELINE_HINT（逐語）。<対象の commit> を実在の対象の commit にした
        命令が exit 0 で、床（synced = HEAD・floor_at = その行の at）を作る。"""
        import local_propagation as lp
        c = commit(self.src, ".claude/skills/x.md", T0)
        self.assertEqual(getattr(lp, "BASELINE_HINT", None), BASELINE_HINT_V)
        self.assertIn(BASELINE_HINT_V.format(path=str(self.tgt)), self.run_cli("status").stdout)
        cmd = BASELINE_HINT_V.format(path=str(self.tgt)).replace(TARGET_CHOICE_V, f"--target-commit {self.tgt_commit}")
        p = self.run_hint(cmd)
        self.assertEqual(p.returncode, 0, p.stderr)
        e = self.entry()
        self.assertEqual(e["synced"], c)
        self.assertEqual(e.get("floor_at"), e["log"][-1]["at"])

    def test_record_reset_replaces_old_floor_at(self):  # R30
        """rev.6.2 M-B: floor_at のある記録を、synced を祖先でない commit にして broken にし --reset-baseline →
        floor_at が新しい床の行の at になり（古い floor_at が残らない）、base_state が ok。"""
        git(self.src, "checkout", "-q", "-b", "side")
        side = commit(self.src, "side.txt", T0)
        git(self.src, "checkout", "-q", "main")
        self.write_targets()   # side の commit が local-targets.json を持ち去るので main で書き直す
        self.write_state(synced=side)
        self.assertEqual(self.status_json()["base"], "broken")
        p = self.record("--not-applicable", "置き直し", "--reset-baseline")
        self.assertEqual(p.returncode, 0, p.stderr)
        e = self.entry()
        self.assertEqual(e["synced"], self.base_commit)
        self.assertEqual(e.get("floor_at"), e["log"][-1]["at"])
        self.assertNotEqual(e.get("floor_at"), BASE_AT)
        self.assertEqual(self.status_json()["base"], "ok")

    def test_record_keep_hint_reset_keeps_floor(self):  # R31
        """rev.6.3: floor_at の無い記録に、案内どおり --source <今の synced> --reset-baseline で record → ok。
        床（synced）は変わらず、床より後の未反映の件数も変わらない。"""
        self.write_state(synced=self.base_commit, floor_at=None)
        c = commit(self.src, ".claude/skills/x.md", T0)
        p = self.record("--not-applicable", "rev.6 の移行", "--reset-baseline", source=self.base_commit)
        self.assertEqual(p.returncode, 0, p.stderr)
        e = self.entry()
        self.assertEqual(e["synced"], self.base_commit)
        self.assertEqual(e.get("floor_at"), e["log"][-1]["at"])
        t = self.status_json()
        self.assertEqual((t["base"], t["pending"]), ("ok", [c]))

    def test_record_hint_head_when_floor_row_not_ancestor(self):  # R32
        """rev.6.4 M-I: 分岐 1 で元の床（at == floor_at の行の source）が HEAD の祖先でない → 案内は --source HEAD。"""
        git(self.src, "checkout", "-q", "-b", "side")
        side = commit(self.src, "side.txt", T0)
        git(self.src, "checkout", "-q", "main")
        self.write_targets()   # side の commit が local-targets.json を持ち去るので main で書き直す
        mid = commit(self.src, ".claude/skills/a.md", T0 + 1)
        self.write_state(synced=mid, log=[row_of(side, BASE_AT)], floor_at=BASE_AT)
        out = self.run_cli("status").stdout
        self.assertIn(RESET_HINT_V.format(path=str(self.tgt)), out)
        self.assertNotIn(f"--source {side}", out)
        self.assertNotIn(f"--source {mid}", out)

    def test_record_hint_head_when_floor_row_ambiguous(self):  # R33
        """rev.6.5 L-K: floor_at に合う行が 2 つ（source が違う）ある記録で synced を 3 つ目の commit に書き換える →
        案内は --source HEAD と「床の行を 1 つに決められない（同じ秒の記録）」。"""
        c1 = commit(self.src, ".claude/skills/a.md", T0)
        c2 = commit(self.src, ".claude/skills/b.md", T0 + 1)
        self.write_state(synced=c2, log=[row_of(self.base_commit, BASE_AT), row_of(c1, BASE_AT)], floor_at=BASE_AT)
        out = self.run_cli("status").stdout
        self.assertIn(RESET_HINT_V.format(path=str(self.tgt)), out)
        self.assertIn(SAME_SEC_V, out)


    def test_record_hint_no_same_sec_note_when_synced_is_floor_row(self):  # R34
        """rev.8 C: 床の行が 2 つで synced がその 1 つの source だが HEAD の祖先でない → 壊れの理由は同じ秒でないので注記を付けない。"""
        git(self.src, "checkout", "-q", "-b", "side")
        side = commit(self.src, "side.txt", T0)
        git(self.src, "checkout", "-q", "main")
        self.write_targets()   # side の commit が local-targets.json を持ち去るので main で書き直す
        rows = [row_of(self.base_commit, BASE_AT), row_of(side, BASE_AT)]
        for label, log in (("後の行", rows), ("前の行", rows[::-1])):
            with self.subTest(label):
                self.write_state(synced=side, log=log, floor_at=BASE_AT)
                out = self.run_cli("status").stdout
                self.assertIn(RESET_HINT_V.format(path=str(self.tgt)), out)
                self.assertNotIn(SAME_SEC_V, out)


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
        c = commit(self.src, ".claude/skills/x.md", T1)
        self.own(c)
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        self.assertIn(f"- 対象: {self.tgt}", d["reason"])
        self.assertIn("1 件", d["reason"])
        self.assertIn("local_propagation.py record", d["reason"])
        self.assertIn(c[:8], d["reason"])   # rev.6.1 M-4: 記録の無い commit の短い sha

    def test_hook_blocks_without_baseline(self):  # H5
        self.write_targets()
        self.own(commit(self.src, ".claude/skills/x.md", T1))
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

    def test_hook_passes_after_recording_that_commit(self):  # H8
        """rev.6: この session の commit を --source <その commit> で record した後は止めない。基準は動かない（D1）。"""
        self.write_targets()
        self.write_state(synced=self.base_commit)
        c = commit(self.src, ".claude/skills/x.md", T1)
        self.own(c)
        self.assertEqual(self.record("--target-commit", self.tgt_commit, source=c).returncode, 0)
        self.assertIsNone(self.out_json(self.hook()))
        self.assertEqual(self.entry()["synced"], self.base_commit)

    def test_hook_blocks_on_remaining_unrecorded_commit(self):  # H28
        """rev.6: この session の commit が 2 つ、1 つだけ record → 残りの 1 件で止める。"""
        self.write_targets()
        self.write_state(synced=self.base_commit)
        c1 = commit(self.src, ".claude/skills/a.md", T1)
        c2 = commit(self.src, ".claude/skills/b.md", T1 + 1)
        self.own(c1, c2)
        self.assertEqual(self.record("--target-commit", self.tgt_commit, source=c2).returncode, 0)
        d = self.out_json(self.hook())
        self.assertIsNotNone(d)
        self.assertEqual(d["decision"], "block")
        self.assertIn("1 件", d["reason"])
        self.assertIn(c1[:8], d["reason"])
        self.assertNotIn(c2[:8], d["reason"])

    def test_hook_other_session_commit_until_recorded(self):  # H29
        """rev.7: 開始後の別の session 役の commit では止めずに知らせる（OTHERS_NOTICE の逐語と短い sha）。
        別の session 役が --source <その commit> で record した後は何も出さない。"""
        self.write_targets()
        self.write_state(synced=self.base_commit)
        clone = self.tmp / "clone"
        git(self.tmp, "clone", "-q", str(self.src), str(clone))
        c_other = commit(clone, ".claude/agents/a.md", T1)
        git(self.src, "pull", "-q", "--ff-only", str(clone), "main")
        d = self.out_json(self.hook())
        self.assertNotIn("decision", d)                       # rev.7 D2 の 3
        self.assertIn(NOTICE_HEAD_V, d["systemMessage"])
        self.assertIn(c_other[:8], d["systemMessage"])
        self.assertEqual(self.record("--not-applicable", "別の session 役の判断", source=c_other).returncode, 0)
        self.assertIsNone(self.out_json(self.hook()))

    def test_hook_lists_ten_short_shas(self):  # H30
        """rev.6.2 M-B: この session の開始後の記録の無い commit が 11 件 → reason に短い sha が 10 個と
        「ほか 1 件（status で全件）」。どの 10 個かは設計に無いので数で見る。"""
        self.write_targets()
        self.write_state(synced=self.base_commit)
        shas = [commit(self.src, f".claude/skills/s{i:02d}.md", T1 + i) for i in range(11)]
        self.own(*shas)
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        self.assertEqual(sum(s[:8] in d["reason"] for s in shas), 10, d["reason"])
        self.assertIn(MORE_V.format(n=1), d["reason"])

    def test_hook_passes_without_session_start_file(self):  # H9
        self.write_targets()
        commit(self.src, ".claude/skills/x.md", T1)
        self.assertNoStartNotice(self.out_json(self.hook(sid="other")))

    def test_hook_blocks_on_corrupt_state(self):  # H10
        self.write_targets()
        self.write_state(raw="{bad")
        self.own(commit(self.src, ".claude/skills/x.md", T1))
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
        self.own(commit(self.src, ".claude/skills/x.md", T1))
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        self.assertEqual(d["reason"].count("- 対象: "), 1)
        self.assertIn(f"- 対象: {self.tgt}", d["reason"])

    def test_hook_blocks_on_broken_baseline(self):  # H15
        self.write_targets()
        self.write_state(synced="f" * 40)
        c = commit(self.src, ".claude/skills/x.md", T1)
        self.own(c)
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        self.assertIn(f"- 対象: {self.tgt}: この session が作った移植できる要素の commit 1 件（{c[:8]}）。"
                      "基準が壊れている。回復: ", d["reason"])   # rev.7 D2 の broken の行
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
        self.own(git(self.src, "rev-parse", "HEAD"), sid=ok)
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
        log = [{"source": self.base_commit, "status": "applied", "target_commit": None, "reason": None,
                "at": "2026-12-02T00:00:00Z"}]
        self.write_state(synced=mid, log=log, floor_at="2026-12-02T00:00:00Z")
        self.own(commit(self.src, ".claude/skills/x.md", T1))
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        self.assertIn("--reset-baseline", d["reason"])
        # rev.6.4 M-I の分岐 1: 元の床（基準の行の source）で置き直す案内
        self.assertIn(RESET_KEEP_HINT_V.format(path=str(self.tgt), synced=self.base_commit), d["reason"])
        self.assertNotIn(f"--source {mid}", d["reason"])
        self.assertNotIn("--source HEAD", d["reason"])

    def test_hook_main_after_branch_record(self):  # H22
        self.write_targets()
        wt = self.tmp / "wt"
        git(self.src, "worktree", "add", "-q", "-b", "side", str(wt))
        commit(wt, "side.txt", T0)
        self.assertEqual(self.record("--not-applicable", "x", root=wt).returncode, 0)
        self.assertIsNone(self.out_json(self.hook()))
        self.own(commit(self.src, ".claude/skills/x.md", T1))
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        self.assertIn("--reset-baseline", d["reason"])
        self.assertIn(RESET_HINT_V.format(path=str(self.tgt)), d["reason"])   # rev.6.4: 祖先でない床は --source HEAD

    def test_hook_notifies_on_other_session_commit(self):  # H23（rev.7 D2 の 3: 止めずに知らせる）
        self.write_targets()
        self.write_state(synced=self.base_commit)
        clone = self.tmp / "clone"
        git(self.tmp, "clone", "-q", str(self.src), str(clone))
        commit(clone, ".claude/agents/a.md", T1)
        git(self.src, "pull", "-q", "--ff-only", str(clone), "main")
        d = self.out_json(self.hook())
        self.assertNotIn("decision", d)
        self.assertIn(NOTICE_HEAD_V, d["systemMessage"])

    def test_hook_worktree_uses_project_dir(self):  # H17
        self.write_targets()
        self.write_state(synced=self.base_commit)
        wt = self.tmp / "wt"
        git(self.src, "worktree", "add", "-q", "-b", "wtb", str(wt))
        self.write_start(root=wt)
        self.write_start(started=T1 + 100)                       # main 側の開始時刻は commit より後
        self.own(commit(wt, ".claude/skills/x.md", T1), root=wt)
        self.assertIsNone(self.out_json(self.hook()))           # main の HEAD には無い
        self.assertEqual(self.out_json(self.hook(root=wt))["decision"], "block")


class TestStopAgain(Base):
    """1 回止めた後の 2 回目（stop_hook_active が真）は、止めずに、残りがある時だけ知らせる（CR-247）。"""
    HEAD = ("local-propagation: この session が作った移植できる要素の commit に反映の記録が無いまま終わる"
            "（1 回止めた後なので、もう止めない）。状態と直し方は次の命令で確かめる: "
            "python .claude/hooks/local_propagation.py status")

    def setUp(self):
        super().setUp()
        self.write_start()
        self.write_targets()
        self.write_state(synced=self.base_commit)

    def mine(self, rel=".claude/skills/x.md", when=T1):
        c = commit(self.src, rel, when)
        self.own(c)
        return c

    def recorded_and_unsure(self):
        """自分の commit は record 済み（記録の file は空でない）で、確かめられない commit が 1 件残る形。"""
        self.assertEqual(self.run_record("--source", self.mine(), "--not-applicable", "x").returncode, 0)
        commit(self.src, ".claude/skills/y.md", T1 + 1)

    def again(self):
        return self.out_json(self.hook(active=True))

    def line(self, shas, path=None):
        return f"\n- 対象: {path or self.tgt}: {shas}"

    def test_stop_again_notifies_when_own_commit_remains(self):  # N1
        c = self.mine()
        self.assertEqual(self.out_json(self.hook())["decision"], "block")   # 1 回目は止める（今のまま）
        self.assertEqual(self.again(), {"systemMessage": self.HEAD + self.line(f"1 件（{c[:8]}）")})

    def test_stop_again_is_silent_after_record(self):  # N2
        c = self.mine()
        self.assertEqual(self.out_json(self.hook())["decision"], "block")
        self.assertEqual(self.run_record("--source", c, "--not-applicable", "x").returncode, 0)
        self.assertIsNone(self.again())

    def test_stop_again_is_silent_for_unsure_commits(self):  # N3
        self.recorded_and_unsure()
        self.assertIn("systemMessage", self.out_json(self.hook()))   # 1 回目は知らせる（今のまま）
        self.assertIsNone(self.again())

    def test_stop_again_is_silent_without_start_file(self):  # N4
        self.recorded_and_unsure()
        (self.src / ".tmp" / "local-propagation" / f"session-{SID}.json").unlink()
        self.assertIn("開始時刻", self.out_json(self.hook())["systemMessage"])
        self.assertIsNone(self.again())

    def test_stop_again_does_not_read_transcript(self):  # N5
        own = self.mine()
        # own は反映済み（残っていると、それだけで拾い直さない。rev.9）。2 回目である事だけで拾い直さないのを見る
        self.assertEqual(self.run_record("--source", own, "--not-applicable", "x").returncode, 0)
        c = commit(self.src, ".claude/skills/y.md", T1 + 1)
        f = self.tmp / "tx.jsonl"
        f.write_text("\n".join(tx_commit("u1", [c[:7]])) + "\n", encoding="utf-8")
        ev = {"session_id": SID, "hook_event_name": "Stop", "stop_hook_active": True, "transcript_path": str(f)}
        import local_propagation as lp
        with mock.patch.object(lp, "transcript_hexes", side_effect=lp.transcript_hexes) as read:
            self.assertIsNone(lp.hook_stop(str(self.src), ev))
        self.assertEqual(read.call_count, 0)
        self.assertEqual(self.own_lines(), [own])

    def test_stop_again_reports_when_it_cannot_evaluate(self):  # N6
        import local_propagation as lp
        self.mine()
        with self.subTest("想定外の誤り"):
            raised = self.out_json(self.hook(active=True, env={"LOCAL_PROPAGATION_TEST_RAISE": "1"}))
            self.assertEqual(raised, {"systemMessage": "local-propagation: 反映の検査で想定外の誤り（RuntimeError）"})
        with self.subTest("git の時間切れ"):   # 子プロセスの timeout は時計を差し替えられないので、5 秒眠る子を 0.5 秒で打ち切る
            with mock.patch.object(lp, "GIT_CMD", SLEEPER), mock.patch.object(lp, "GIT_TIMEOUT_SEC", 0.5):
                slow = lp.hook_stop(str(self.src), {"session_id": SID, "stop_hook_active": True})
            self.assertEqual(slow, {"systemMessage": "local-propagation: git が 0.5 秒で応答しないので検査をしていない"})
        with self.subTest("local-targets.json が壊れている"):
            self.write_targets(raw="{bad")
            self.assertEqual(self.again(),
                             {"systemMessage": "local-propagation: local-targets.json を読めないので反映の検査をしていない"})

    def test_stop_again_notifies_with_broken_baseline_or_state(self):  # N7
        shas = [self.mine()]
        cases = {"基準が壊れている": lambda: self.write_state(synced="f" * 40),
                 "記録の file が壊れている": lambda: self.write_state(raw="{bad"),
                 "基準が無い": lambda: self.state_path().unlink()}
        def check(want):
            for name, prepare in cases.items():
                with self.subTest(name, n=len(shas)):
                    prepare()
                    self.assertEqual(self.again(), {"systemMessage": self.HEAD + self.line(want)})
                    self.write_state(synced=self.base_commit)
        check(f"1 件（{shas[0][:8]}）")
        shas += [self.mine(f".claude/skills/n{i}.md", T1 + i) for i in range(1, 11)]
        newest = " ".join(x[:8] for x in reversed(shas[1:]))
        check(f"11 件（{newest} ほか 1 件）")   # status が sha を並べない状態では「status で全件」と言わない

    def test_stop_again_lists_only_targets_with_own_commits(self):  # N8
        other = self.tmp / "tgt2"
        other.mkdir()
        git(other, "init", "-q", "-b", "main")
        commit(other, "a.txt", T0 - 10)
        self.write_targets([str(self.tgt), str(other)])
        c = self.mine()
        one = f"1 件（{c[:8]}）"
        with self.subTest("両方に残りがある"):
            self.assertEqual(self.again(), {"systemMessage": self.HEAD + self.line(one) + self.line(one, other)})
        with self.subTest("片方だけに残りがある"):
            self.assertEqual(self.run_record("--source", c, "--not-applicable", "x").returncode, 0)
            self.assertEqual(self.again(), {"systemMessage": self.HEAD + self.line(one, other)})

    def test_stop_again_ten_shas_and_more(self):  # N9
        shas = [self.mine(f".claude/skills/n{i}.md", T1 + i) for i in range(10)]
        ten = " ".join(x[:8] for x in reversed(shas))
        with self.subTest("10 件"):
            self.assertEqual(self.again(), {"systemMessage": self.HEAD + self.line(f"10 件（{ten}）")})
        shas.append(self.mine(".claude/skills/n10.md", T1 + 10))
        newest = " ".join(x[:8] for x in reversed(shas[1:]))
        with self.subTest("11 件"):
            self.assertEqual(self.again(),
                             {"systemMessage": self.HEAD + self.line(f"11 件（{newest} ほか 1 件（status で全件））")})

    def test_stop_again_lists_own_commits_only_when_mixed(self):  # N10
        c = self.mine()
        other = commit(self.src, ".claude/skills/y.md", T1 + 1)
        self.assertIn(other[:8], self.out_json(self.hook())["reason"])   # 1 回目は両方を出す（今のまま）
        self.assertEqual(self.again(), {"systemMessage": self.HEAD + self.line(f"1 件（{c[:8]}）")})

    def test_stop_again_calls_no_git_without_own_commits(self):  # N11
        import local_propagation as lp
        commit(self.src, ".claude/skills/x.md", T1)   # 未反映の候補はある
        ev = {"session_id": SID, "stop_hook_active": True}
        record = lp.commits_file(self.src, SID)

        def as_folder():
            record.unlink()
            record.mkdir()

        for name, prepare in {"記録が無い": lambda: None, "記録が空": self.own,
                              "記録が UTF-8 でない": lambda: record.write_bytes(b"\xff\xfe\n"),
                              "記録を開けない（同じ名前のフォルダ）": as_folder,
                              "記録を開けず設定も壊れている": lambda: self.write_targets(raw="{bad")}.items():
            with self.subTest(name):
                prepare()
                with mock.patch.object(lp, "git", side_effect=lp.git) as called:
                    self.assertIsNone(lp.hook_stop(str(self.src), ev))
                self.assertEqual(called.call_count, 0)

    def test_stop_again_notifies_without_start_file_when_own_commit_remains(self):  # N12
        c = self.mine()
        (self.src / ".tmp" / "local-propagation" / f"session-{SID}.json").unlink()
        self.assertEqual(self.again(), {"systemMessage": self.HEAD + self.line(f"1 件（{c[:8]}）")})


class TestStopMoreHint(Base):
    """rev.8 B: 「（status で全件）」は、status が sha を並べる時（基準が ok）だけ付ける。"""

    def setUp(self):
        super().setUp()
        self.write_start()
        self.write_targets()

    def state(self, label):
        """基準の状態を作る。"""
        if label == "none":
            self.state_path().unlink(missing_ok=True)
        elif label == "corrupt":
            self.write_state(raw="{bad")
        else:
            self.write_state(synced=self.base_commit if label == "ok" else "f" * 40)

    def commits(self, n, first=T1):
        return [commit_index(self.src, [f".claude/skills/s{first + i}.md".encode()], first + i) for i in range(n)]

    def line(self, text, start):
        found = [x for x in text.split("\n") if x.startswith(start)]
        self.assertEqual(len(found), 1, text)
        return found[0]

    def assertMore(self, line, label):
        """11 件の列の終わり。ok だけ status の案内が付く。"""
        self.assertIn(f" {(MORE_V if label == 'ok' else MORE_PLAIN_V).format(n=1)}）", line)

    def test_hook_more_without_status_hint_when_none_or_broken(self):  # H31
        self.own(*self.commits(11))
        for label in ("none", "broken", "corrupt"):
            with self.subTest(label):
                self.state(label)
                d = self.out_json(self.hook())
                self.assertEqual(d["decision"], "block")
                self.assertMore(self.line(d["reason"], "- 対象: "), label)
                self.assertNotIn("status で全件", d["reason"])

    def test_hook_more_hint_in_others_lines(self):  # H32（ok は直す前から通る守り）
        self.commits(11)
        self.own(*self.commits(1, T1 + 100))
        for label in ("none", "broken", "corrupt", "ok"):
            with self.subTest(label):
                self.state(label)
                d = self.out_json(self.hook())
                self.assertEqual(d["decision"], "block")
                self.assertMore(self.line(d["reason"], "  - この session が作ったと確かめられない commit"), label)

    def test_hook_more_hint_in_notice(self):  # H33（ok は直す前から通る守り）
        self.commits(11)
        for label in ("none", "broken", "corrupt", "ok"):
            with self.subTest(label):
                self.state(label)
                d = self.out_json(self.hook())
                self.assertNotIn("decision", d)
                self.assertMore(self.line(d["systemMessage"], "- 対象: "), label)

    def test_hook_ten_shas_have_no_more_text(self):  # H34（直す前から通る守り）
        shas = self.commits(10)
        self.own(*shas)
        for label in ("none", "ok"):
            with self.subTest(label):
                self.state(label)
                line = self.line(self.out_json(self.hook())["reason"], "- 対象: ")
                self.assertIn("（" + " ".join(x[:8] for x in reversed(shas)) + "）", line)


# ---------- rev.7: この session の commit の記録（hook post-tool）と、それによる Stop の判定 ----------
class TestPostTool(Base):
    def setUp(self):
        super().setUp()
        self.write_start()

    def test_post_tool_records_full_sha_from_bash_commit_output(self):  # A1
        c = commit(self.src, ".claude/skills/x.md", T1)
        p = self.post_tool("git commit -m x", {"stdout": f"[main {c[:7]}] x\n 1 file changed"})
        self.assertEqual((p.returncode, p.stdout.strip()), (0, ""), p.stderr)
        self.assertEqual(self.own_lines(), [c])

    def test_post_tool_ignores_command_without_commit(self):  # A2
        c = commit(self.src, ".claude/skills/x.md", T1)
        p = self.post_tool("git log -1", {"stdout": f"[main {c[:7]}] x"})
        self.assertEqual((p.returncode, p.stdout.strip()), (0, ""), p.stderr)
        self.assertFalse(self.commits_file().exists())

    def test_post_tool_ignores_unresolvable_sha(self):  # A3
        p = self.post_tool("git -C other commit -m x", {"stdout": "[main 1234567] x"})
        self.assertEqual((p.returncode, p.stdout.strip()), (0, ""), p.stderr)
        self.assertFalse(self.commits_file().exists())

    def test_post_tool_records_each_line_once(self):  # A4
        c1 = commit(self.src, ".claude/skills/a.md", T1)
        c2 = commit(self.src, ".claude/skills/b.md", T1 + 1)
        out = {"stdout": f"[main {c1[:7]}] a\n 1 file changed\n[main {c2[:7]}] b\n"}
        for _ in range(2):
            self.assertEqual(self.post_tool("git commit -m a && git commit -m b", out).returncode, 0)
        self.assertEqual(self.own_lines(), [c1, c2])

    def test_post_tool_reads_string_response(self):  # A5
        c = commit(self.src, ".claude/skills/x.md", T1)
        self.assertEqual(self.post_tool("git commit -m x", f"[main {c[:7]}] x", tool="PowerShell").returncode, 0)
        self.assertEqual(self.own_lines(), [c])

    def test_post_tool_root_commit_and_detached_forms(self):  # A6
        self.write_start(started=T0 - 100)   # 基の commit（T0 - 10）も開始後にする
        c = commit(self.src, ".claude/skills/x.md", T1)
        out = {"stdout": f"[main (root-commit) {self.base_commit[:7]}] a\n[detached HEAD {c[:7]}] b"}
        self.assertEqual(self.post_tool("git commit -m a", out).returncode, 0)
        self.assertEqual(self.own_lines(), [self.base_commit, c])

    def test_post_tool_invalid_session_id_writes_nothing(self):  # A7
        c = commit(self.src, ".claude/skills/x.md", T1)
        p = self.post_tool("git commit -m x", {"stdout": f"[main {c[:7]}] x"}, sid="../x")
        self.assertEqual((p.returncode, p.stdout.strip()), (0, ""), p.stderr)
        d = self.src / ".tmp" / "local-propagation"
        self.assertEqual(sorted(x.name for x in d.glob("commits-*")), [])

    def test_post_tool_unexpected_error_notice(self):  # A8
        p = self.post_tool("git commit -m x", {"stdout": "[main 1234567] x"},
                           env={"LOCAL_PROPAGATION_TEST_RAISE": "1"})
        d = self.out_json(p)
        self.assertNotIn("decision", d)
        self.assertIn("この session の commit を記録できなかった", d["systemMessage"])

    def test_post_tool_failure_event_records_from_error(self):  # A19
        c = commit(self.src, ".claude/skills/x.md", T1)
        p = self.post_tool("git commit -m x && git push", None, event="PostToolUseFailure",
                           error=f"[main {c[:7]}] x\nerror: failed to push some refs")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.own_lines(), [c])

    def test_post_tool_ignores_commit_before_session_start(self):  # A20
        c0 = commit(self.src, ".claude/skills/x.md", T0)
        p = self.post_tool("git commit --dry-run; cat log", {"stdout": f"[main {c0[:7]}] x"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse(self.commits_file().exists())

    def test_post_tool_records_cherry_pick(self):  # A21
        c = commit(self.src, ".claude/skills/x.md", T1)
        self.assertEqual(self.post_tool("git cherry-pick abc", {"stdout": f"[main {c[:7]}] x"}).returncode, 0)
        self.assertEqual(self.own_lines(), [c])

    def test_post_tool_git_timeout_notice(self):  # A22
        import local_propagation as lp
        for attr, value in (("GIT_CMD", SLEEPER), ("GIT_TIMEOUT_SEC", 0.5)):
            pt = mock.patch.object(lp, attr, value)
            pt.start()
            self.addCleanup(pt.stop)
        ev = {"session_id": SID, "tool_name": "Bash", "tool_input": {"command": "git commit -m x"},
              "tool_response": {"stdout": "[main 1234567] x"}}
        d = lp.hook_post_tool(str(self.src), ev)
        self.assertNotIn("decision", d)
        self.assertIn("この session の commit を記録できなかった", d["systemMessage"])
        self.assertIn("応答しない", d["systemMessage"])

    def test_commit_hexes_pure(self):  # A25
        import local_propagation as lp
        ev = {"tool_response": {"stdout": "[main abc1234] a\n  x [main 9999999] not at line start",
                                "nested": [["[x (root-commit) def5678] b"], {"k": "[main abc1234] again"}]},
              "error": "[detached HEAD 0123456789abcdef] c",
              "tool_input": {"command": "[main 7777777] in command"}}
        self.assertEqual(lp.commit_hexes(ev), ["abc1234", "def5678", "0123456789abcdef"])

    def test_commit_hexes_length_bounds(self):  # P16
        import local_propagation as lp
        lines = [f"[main {'a' * n}] x" for n in (6, 7, 40, 41)]
        self.assertEqual(lp.commit_hexes({"tool_response": "\n".join(lines)}), ["a" * 7, "a" * 40])

    def test_post_tool_ignores_non_string_command(self):  # A29
        c = commit(self.src, ".claude/skills/x.md", T1)
        response = {"stdout": f"[main {c[:7]}] x"}
        for name, tool_input in {"数": {"command": 3}, "配列": {"command": ["git", "commit"]}, "null": {"command": None},
                                 "無い": {}, "入力が文字列": "commit"}.items():
            with self.subTest(name):
                ev = {"session_id": SID, "hook_event_name": "PostToolUse", "tool_name": "Bash",
                      "tool_input": tool_input, "tool_response": response}
                p = self.run_cli("hook", "post-tool", stdin=json.dumps(ev))
                self.assertEqual((p.returncode, p.stdout.strip()), (0, ""), p.stderr)
                self.assertFalse(self.commits_file().exists())

    def test_post_tool_without_start_file_keeps_old_commit(self):  # A26
        c0 = commit(self.src, ".claude/skills/x.md", T0)
        self.assertEqual(self.post_tool("git commit -m x", {"stdout": f"[main {c0[:7]}] x"},
                                        sid="nostart").returncode, 0)
        self.assertEqual(self.own_lines(sid="nostart"), [c0])


class TestStopAttribution(Base):
    def setUp(self):
        super().setUp()
        self.write_start()
        self.write_targets()

    def other_commit(self, rel=".claude/agents/a.md", when=T1):
        clone = self.tmp / f"clone{when}"
        git(self.tmp, "clone", "-q", str(self.src), str(clone))
        c = commit(clone, rel, when)
        git(self.src, "pull", "-q", "--ff-only", str(clone), "main")
        return c

    def test_stop_blocks_on_own_commit_only(self):  # A10
        self.write_state(synced=self.base_commit)
        c = commit(self.src, ".claude/skills/x.md", T1)
        self.own(c)
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        expected = (BLOCK_HEAD_V +
                    f"- 対象: {self.tgt}: この session が作った移植できる要素の commit 1 件（{c[:8]}）に反映の記録が無い。"
                    "反映して対象で commit・push してから記録: " + RECORD_HINT_V.format(path=str(self.tgt)))
        self.assertEqual(d["reason"], expected)   # 逐語（D2）。旧い文（別の session の commit を含みうる…）も残らない

    def test_stop_ignores_broken_lines_in_commits_file(self):  # A30
        import local_propagation as lp
        self.write_state(synced=self.base_commit)
        c = commit(self.src, ".claude/skills/x.md", T1)
        broken = [c[:39], "z" * 40, "", c + "0"]
        self.own(*broken, f"  {c} ")
        self.assertEqual(lp.read_own(self.src, SID), {c})
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        self.assertIn(f"この session が作った移植できる要素の commit 1 件（{c[:8]}）", d["reason"])
        self.commits_file().write_text("\n".join(broken) + "\n", encoding="utf-8")
        with mock.patch.object(lp, "git", side_effect=lp.git) as called:
            self.assertIsNone(lp.hook_stop(str(self.src), {"session_id": SID, "stop_hook_active": True}))
        self.assertEqual(called.call_count, 0)

    def test_stop_notifies_on_other_session_commit(self):  # A11
        self.write_state(synced=self.base_commit)
        c = self.other_commit()
        d = self.out_json(self.hook())
        self.assertNotIn("decision", d)
        self.assertIn(NOTICE_HEAD_V, d["systemMessage"])
        self.assertIn(f"- 対象: {self.tgt}: 1 件（{c[:8]}）", d["systemMessage"])

    def test_stop_mixed_blocks_own_and_lists_other(self):  # A12
        self.write_state(synced=self.base_commit)
        c2 = self.other_commit()
        c1 = commit(self.src, ".claude/skills/x.md", T1 + 5)
        self.own(c1)
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        own_line = next(x for x in d["reason"].splitlines() if x.startswith(f"- 対象: {self.tgt}:"))
        self.assertIn(f"この session が作った移植できる要素の commit 1 件（{c1[:8]}）", own_line)
        self.assertNotIn(c2[:8], own_line)
        self.assertIn(OTHER_LINE_V.format(path=self.tgt, n=1, shas=c2[:8]), d["reason"])

    def test_stop_own_commit_without_start_file_blocks(self):  # A13
        self.write_state(synced=self.base_commit)
        c = commit(self.src, ".claude/skills/x.md", T1)
        self.own(c, sid="nostart")
        d = self.out_json(self.hook(sid="nostart"))
        self.assertEqual(d["decision"], "block")
        self.assertIn(c[:8], d["reason"])

    def test_stop_broken_baseline_other_only_notifies(self):  # A14
        self.write_state(synced="f" * 40)
        self.other_commit()
        d = self.out_json(self.hook())
        self.assertNotIn("decision", d)
        self.assertIn(NOTICE_HEAD_V, d["systemMessage"])
        self.assertIn("基準が壊れている。回復:", d["systemMessage"])
        self.assertIn("--reset-baseline", d["systemMessage"])

    def test_stop_corrupt_state_other_only_notifies(self):  # A15
        self.write_state(raw="{bad")
        commit(self.src, ".claude/skills/x.md", T1)
        d = self.out_json(self.hook())
        self.assertNotIn("decision", d)
        self.assertTrue(d["systemMessage"].startswith(
            "local-propagation: .claude/local-propagation.json の記録が壊れている。" + NOTICE_HEAD_V), d)

    def test_stop_own_entry_not_portable_or_recorded_passes(self):  # A16
        self.write_state(synced=self.base_commit)
        n = commit(self.src, "docs/a.md", T1)
        c = commit(self.src, ".claude/skills/x.md", T1 + 1)
        self.own(n, c)
        self.assertEqual(self.record("--target-commit", self.tgt_commit, source=c).returncode, 0)
        self.assertIsNone(self.out_json(self.hook()))

    def test_stop_cross_target_others_line_in_block(self):  # A24
        tgt2 = self.tmp / "tgt2"
        tgt2.mkdir()
        git(tgt2, "init", "-q", "-b", "main")
        t2c = commit(tgt2, "a.txt", T0 - 10)
        self.write_targets([str(self.tgt), str(tgt2)])
        self.write_state(synced=self.base_commit)
        p = self.run_cli("record", "--target", str(tgt2), "--source", self.base_commit, "--not-applicable", "基準")
        self.assertEqual(p.returncode, 0, p.stderr)
        c1 = commit(self.src, ".claude/skills/x.md", T1)
        self.own(c1)
        c2 = self.other_commit(when=T1 + 5)
        p = self.run_cli("record", "--target", str(tgt2), "--source", c1, "--target-commit", t2c)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.record("--not-applicable", "別の session 役", source=c2).returncode, 0)
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        self.assertIn(f"- 対象: {self.tgt}:", d["reason"])
        self.assertNotIn(f"- 対象: {tgt2}:", d["reason"])
        self.assertIn(OTHER_LINE_V.format(path=tgt2, n=1, shas=c2[:8]), d["reason"])

    def test_stop_notifies_unsure_on_own_quiet_commit(self):  # A27
        """rev.7.4: この session の -q の commit（出力に [<branch> <sha>] の行が無い）は記録されず、Stop は止めずに
        「確かめられない」と知らせる（振る舞いは rev.7 のまま。新しいのは文）。"""
        self.write_state(synced=self.base_commit)
        c = commit(self.src, ".claude/skills/x.md", T1)
        self.assertEqual(self.post_tool("git commit -q -m x", {"stdout": "", "stderr": ""}).returncode, 0)
        self.assertFalse(self.commits_file().exists())
        d = self.out_json(self.hook())
        self.assertNotIn("decision", d)
        self.assertTrue(d["systemMessage"].startswith("local-propagation: " + NOTICE_HEAD_V), d)
        self.assertIn(f"- 対象: {self.tgt}: 1 件（{c[:8]}）", d["systemMessage"])

    def test_stop_mixed_reason_says_how_to_handle_unsure(self):  # A28
        """rev.7.4: 帰属した commit と確かめられない commit が混ざった時の reason は、先頭で確かめられない commit の
        扱いと理由を言い、自分の行、確かめられない commit の行の順に並ぶ（逐語の完全一致）。"""
        self.write_state(synced=self.base_commit)
        c2 = self.other_commit()
        c1 = commit(self.src, ".claude/skills/x.md", T1 + 5)
        self.own(c1)
        d = self.out_json(self.hook())
        self.assertEqual(d["decision"], "block")
        expected = (BLOCK_HEAD_V
                    + f"- 対象: {self.tgt}: この session が作った移植できる要素の commit 1 件（{c1[:8]}）に反映の記録が無い。"
                    "反映して対象で commit・push してから記録: " + RECORD_HINT_V.format(path=str(self.tgt)) + "\n"
                    + OTHER_LINE_V.format(path=self.tgt, n=1, shas=c2[:8]))
        self.assertEqual(d["reason"], expected)


class TestPostToolEntry(Base):
    def run_post_entry(self, ev, env=None, drop=()):
        e = base_env(dict(env or {}, CLAUDE_PROJECT_DIR=str(self.src)))
        for k in drop:
            e.pop(k, None)
        return subprocess.run([BASH, str(POST_ENTRY)], input=json.dumps(ev, ensure_ascii=False).encode("utf-8"),
                              capture_output=True, env=e)

    def test_post_tool_entry_python_missing_notice(self):  # A9
        p = self.run_post_entry({"session_id": SID, "tool_input": {"command": "git commit -m x"}},
                                env={"LOCAL_PROPAGATION_PYTHON": str(self.tmp / "no-python")})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout.decode("utf-8"))["systemMessage"],
                         "local-propagation: python が見つからないので、この session の commit を記録していない")

    def test_post_tool_entry_skips_without_commit(self):  # A9
        self.assertTrue(POST_ENTRY.exists())
        p = self.run_post_entry({"session_id": SID, "tool_input": {"command": "ls"}},
                                env={"LOCAL_PROPAGATION_PYTHON": str(self.tmp / "no-python")})
        self.assertEqual((p.returncode, p.stdout.strip()), (0, b""))

    def test_post_tool_entry_python_nonzero_notice(self):  # A23
        fake = self.tmp / "fakepy"
        fake.write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
        fake.chmod(0o755)
        p = self.run_post_entry({"session_id": SID, "tool_input": {"command": "git commit -m x"}},
                                env={"LOCAL_PROPAGATION_PYTHON": str(fake)})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout.decode("utf-8"))["systemMessage"],
                         "local-propagation: commit の記録が異常終了した（exit 3）")

    def test_post_tool_entry_records_real_git_output_with_japanese_subject(self):  # A18
        self.write_start(started=T0)
        git(self.src, "checkout", "-q", "-b", "feature/長い-名前")
        f = self.src / ".claude" / "skills" / "j.md"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("j\n", encoding="utf-8")
        git(self.src, "add", "-A")
        out = git(self.src, "commit", "-m", "日本語の件名")
        head = git(self.src, "rev-parse", "HEAD")
        ev = {"session_id": SID, "hook_event_name": "PostToolUse", "tool_name": "Bash",
              "tool_input": {"command": 'git commit -m "日本語の件名"'}, "tool_response": {"stdout": out}}
        p = self.run_post_entry(ev, drop=("PYTHONUTF8",))
        self.assertEqual((p.returncode, p.stdout.strip()), (0, b""), p.stderr)
        self.assertEqual(self.own_lines(), [head])

class TestPostToolEntryPythonWithoutSite(Base):
    """post-tool の入口が起動する python のすべてに -S を付ける（CR-154。site を読む時間が、負荷の高い時に起動 1 回で 5 秒を超える）。"""

    run_post_entry = TestPostToolEntry.run_post_entry

    def setUp(self):
        super().setUp()
        self.write_start()
        self.env, self.with_site, self.put_pythons, self.broken_was_run = python_probe(self.tmp)
        self.sha = commit(self.src, ".claude/skills/x.md", T1)
        self.ev = {"session_id": SID, "hook_event_name": "PostToolUse", "tool_name": "Bash",
                   "tool_input": {"command": CMT}, "tool_response": {"stdout": f"[main {self.sha[:7]}] x\n 1 file changed"}}

    def entry(self, drop=("LOCAL_PROPAGATION_PYTHON",)):
        p = self.run_post_entry(self.ev, env=self.env, drop=drop)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.decode("utf-8").strip()

    def assert_recorded(self, out):
        self.assertEqual((out, self.own_lines() if self.commits_file().exists() else []), ("", [self.sha]))

    def test_post_tool_entry_starts_no_python_with_site(self):  # T1
        self.put_pythons("real", "real", "real")
        for drop in ((), ("LOCAL_PROPAGATION_PYTHON",)):  # 使う python を環境変数で決めた時と、候補を探す時
            with self.subTest(drop):
                for f in (self.commits_file(), Path(self.env["SITE_MARK"])):
                    f.unlink(missing_ok=True)
                self.assert_recorded(self.entry(drop))
                self.assertEqual(self.with_site(), [])

    def test_post_tool_entry_skips_a_broken_candidate(self):  # T2
        self.put_pythons("broken", "real", "real")
        self.assert_recorded(self.entry())
        self.assertTrue(self.broken_was_run())

    def test_post_tool_entry_uses_a_candidate_broken_only_in_site(self):  # T3（最後の候補まで進むことも見る）
        self.put_pythons("broken", "broken", "broken only in site")
        self.assert_recorded(self.entry())

    def test_post_tool_entry_all_candidates_broken_notice(self):  # T4
        self.put_pythons("broken", "broken", "broken")
        self.assertEqual(json.loads(self.entry())["systemMessage"],
                         "local-propagation: python が見つからないので、この session の commit を記録していない")
        self.assertFalse(self.commits_file().exists())
        self.assertTrue(self.broken_was_run())

    def test_post_tool_entry_skips_a_candidate_broken_only_without_site(self):  # T5
        self.put_pythons("broken only without site", "real", "real")
        self.assert_recorded(self.entry())
        self.assertEqual(self.with_site(), [])


# ---------- git の timeout（rev.5 F3） ----------
SLEEPER = [sys.executable, "-S", "-c", "import time; time.sleep(5)"]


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
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            lp.hook_session_start(str(self.src), {"session_id": "s2"})
        self.assertEqual(out.getvalue(), "local-propagation: git が 0.5 秒で応答しないので検査をしていない"
                                         "。後で確かめる: python .claude/hooks/local_propagation.py status\n")
        self.assertEqual(err.getvalue(), "")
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
        c1 = commit(self.src, ".claude/skills/x.md", T0)
        c2 = commit(self.src, ".claude/hooks/y.sh", T0 + 1)
        p = self.hook("session-start")
        self.assertIn(str(self.tgt), p.stdout)
        self.assertIn("2 件", p.stdout)
        for c in (c1, c2):   # rev.6.1 M-4: 記録の無い commit の短い sha
            self.assertIn(c[:8], p.stdout)
        self.assertIn(RECORD_HINT_V.format(path=str(self.tgt)), p.stdout)  # 表示される案内が逐語どおり（試験の審査 MEDIUM）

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

    def test_session_start_prunes_old_commit_records(self):  # A17（rev.7 D4）
        d = self.src / ".tmp" / "local-propagation"
        d.mkdir(parents=True)
        old, new = d / "commits-old.txt", d / "commits-new.txt"
        for f in (old, new):
            f.write_text("f" * 40 + "\n", encoding="utf-8")
        now = time.time()
        os.utime(old, (now - 8 * 86400, now - 8 * 86400))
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
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(p.stdout, "local-propagation: 想定外の誤り（RuntimeError）"
                                   "。後で確かめる: python .claude/hooks/local_propagation.py status\n")

    def test_session_start_tampered_is_broken(self):  # S10
        self.write_targets()
        mid = commit(self.src, ".claude/skills/a.md", T0)
        log = [{"source": self.base_commit, "status": "applied", "target_commit": None, "reason": None,
                "at": "2026-12-02T00:00:00Z"}]
        self.write_state(synced=mid, log=log, floor_at="2026-12-02T00:00:00Z")
        out = self.hook("session-start").stdout
        self.assertIn("--reset-baseline", out)
        # rev.6.4 M-I の分岐 1: 元の床（基準の行の source）で置き直す案内
        self.assertIn(RESET_KEEP_HINT_V.format(path=str(self.tgt), synced=self.base_commit), out)
        self.assertNotIn(f"--source {mid}", out)
        self.assertNotIn("--source HEAD", out)

    def test_session_start_lists_ten_short_shas(self):  # S12
        """rev.6.2 M-B: session-start で未反映が 11 件 → 行に短い sha が 10 個と「ほか 1 件（status で全件）」。"""
        self.write_targets()
        self.write_state(synced=self.base_commit)
        shas = [commit(self.src, f".claude/skills/s{i:02d}.md", T0 + i) for i in range(11)]
        out = self.hook("session-start").stdout
        self.assertEqual(sum(s[:8] in out for s in shas), 10, out)
        self.assertIn(MORE_V.format(n=1), out)

    def test_session_start_skips_clean_and_unevaluable(self):  # S11
        self.write_targets([str(self.tgt), str(self.tmp / "missing")])
        self.write_state(synced=self.base_commit)
        self.assertEqual(self.hook("session-start").stdout.strip(), "")


# ---------- 入口 ----------
class TestEntries(Base):
    def run_entry(self, entry, ev, env=None):
        e = base_env(dict(env or {}, CLAUDE_PROJECT_DIR=str(self.src)))
        p = subprocess.run([BASH, str(entry)], input=ev if isinstance(ev, str) else json.dumps(ev), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", env=e)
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

    def test_stop_entry_active_runs_check(self):  # E3（CR-247: 2 回目も調べ、残りがあれば知らせる）
        self.write_start()
        self.write_targets()
        self.write_state(synced=self.base_commit)
        c = commit(self.src, ".claude/skills/x.md", T1)
        self.own(c)
        ev = {"session_id": SID, "stop_hook_active": True}
        for name, text in (("空白のある JSON", json.dumps(ev)), ("空白のない JSON", json.dumps(ev, separators=(",", ":")))):
            with self.subTest(name):
                p = self.run_entry(STOP_ENTRY, text)
                self.assertEqual(p.returncode, 0, p.stderr)
                d = self.out_json(p)
                self.assertIsNotNone(d, "入口が何も出さない")
                self.assertEqual(d, self.out_json(self.hook(active=True)))
                self.assertEqual(list(d), ["systemMessage"])
                self.assertIn(c[:8], d["systemMessage"])
        with self.subTest("python が無い"):
            p = self.run_entry(STOP_ENTRY, ev, env={"LOCAL_PROPAGATION_PYTHON": str(self.tmp / "no-python")})
            self.assertEqual(p.returncode, 0)
            self.assertIn("python が見つからない", (self.out_json(p) or {}).get("systemMessage", ""))

    def test_session_start_entry_passes_through(self):  # E4
        self.write_targets()
        self.write_state(synced=self.base_commit)
        commit(self.src, ".claude/skills/x.md", T0)
        direct = self.hook("session-start", sid="direct").stdout
        p = self.run_entry(START_ENTRY, {"session_id": SID, "hook_event_name": "SessionStart"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("1 件", p.stdout)
        self.assertEqual(p.stdout, direct)

    def test_session_start_entry_shows_failed_check(self):  # S13
        self.write_targets()
        p = self.run_entry(START_ENTRY, {"session_id": SID, "hook_event_name": "SessionStart"},
                           env={"LOCAL_PROPAGATION_TEST_RAISE": "1"})
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, "local-propagation: 想定外の誤り（RuntimeError）"
                                   "。後で確かめる: python .claude/hooks/local_propagation.py status\n")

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

    def test_stop_entry_active_reports_crash(self):  # E3b
        _, f = self.fake("crashpy", 3)
        p = self.run_entry(STOP_ENTRY, {"session_id": SID, "stop_hook_active": True},
                           env={"LOCAL_PROPAGATION_PYTHON": str(f)})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("異常終了", json.loads(p.stdout)["systemMessage"])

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
        self.own(commit(self.src, ".claude/skills/x.md", T1))   # rev.7: この session の commit
        p = self.run_entry_nopy(STOP_ENTRY, {"session_id": SID, "stop_hook_active": False},
                                self.fake_path_env())
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["decision"], "block")


# ---------- rev.7.5: Stop で transcript から拾い直す ----------
CMT = "git " + "commit -m x"   # 試験の中のコマンドの文字（PreToolUse の hook がこのファイルを書く時の文字を拾わないよう分けて書く）


def tx_pair(uid, name, command, content, is_error=False):
    """合成した transcript の 2 行（tool_use の行と tool_result の行）。"""
    use = {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": uid, "name": name, "input": {"command": command}}]}}
    res = {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": uid, "content": content, "is_error": is_error}]}}
    return [json.dumps(use, ensure_ascii=False), json.dumps(res, ensure_ascii=False)]


def tx_commit(uid, hexes, subject="x", name="Bash", command=CMT):
    return tx_pair(uid, name, command, "".join(f"[main {h}] {subject}\n 1 file changed\n" for h in hexes))


class TestTranscriptHexes(unittest.TestCase):
    def setUp(self):
        import local_propagation as lp
        self.lp = lp
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_lines_pick_hex_from_bash_commit_result(self):  # P1
        self.assertEqual(self.lp.transcript_hexes_from_lines(tx_commit("u1", ["abc1234"])), ["abc1234"])

    def test_lines_pick_from_list_content_and_powershell(self):  # P2
        lines = tx_pair("u1", "PowerShell", CMT, [{"type": "text", "text": "[main abc1234] x"}])
        self.assertEqual(self.lp.transcript_hexes_from_lines(lines), ["abc1234"])

    def test_lines_pick_from_error_result(self):  # P3
        lines = tx_pair("u1", "Bash", CMT + " && git push",
                        "Exit code 1\n[main abc1234] x\n 1 file changed\nerror: failed to push", is_error=True)
        self.assertEqual(self.lp.transcript_hexes_from_lines(lines), ["abc1234"])

    def test_lines_ignore_non_shell_tool(self):  # P4
        lines = tx_pair("u1", "Read", CMT, "[main abc1234] x")
        self.assertEqual(self.lp.transcript_hexes_from_lines(lines), [])

    def test_lines_ignore_command_without_commit_word(self):  # P5
        lines = tx_pair("u1", "Bash", "cat log.txt", "[main abc1234] x")
        self.assertEqual(self.lp.transcript_hexes_from_lines(lines), [])

    def test_lines_ignore_tool_use_after_its_result(self):  # P14
        use, res = tx_commit("u1", ["abc1234"])
        self.assertEqual(self.lp.transcript_hexes_from_lines([res, use]), [])

    def test_lines_read_rows_of_any_type(self):  # P15
        lines = [json.dumps(dict(json.loads(x), type="api-request-blob")) for x in tx_commit("u1", ["abc1234"])]
        self.assertEqual(self.lp.transcript_hexes_from_lines(lines), ["abc1234"])

    def test_lines_skip_broken_and_foreign_lines(self):  # P6
        use, res = tx_commit("u1", ["abc1234"])
        foreign = json.dumps({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "zz", "content": "[main def5678] y"}]}})
        # どの壊れた行も "tool_use" か "tool_result" の印を含み、解析の前の絞り込みを通って解析・形の確かめまで届く
        lines = [use, '{"type": "tool_use",', '["tool_use"]', json.dumps({"message": {"content": {"type": "tool_result"}}}),
                 json.dumps({"type": "tool_use"}), json.dumps({"message": {"content": ["tool_use", 3]}}), foreign, res]
        self.assertEqual(self.lp.transcript_hexes_from_lines(lines), ["abc1234"])

    def test_lines_dedupe_by_last_occurrence(self):  # P7
        lines = tx_commit("u1", ["aaaaaaa"]) + tx_commit("u2", ["bbbbbbb"]) + tx_commit("u3", ["aaaaaaa"])
        self.assertEqual(self.lp.transcript_hexes_from_lines(lines), ["bbbbbbb", "aaaaaaa"])

    def test_reader_tolerates_invalid_utf8(self):  # P8
        f = self.tmp / "t.jsonl"
        body = "\n".join(tx_commit("u1", ["abc1234"], subject="日本語の件名")) + "\n"
        f.write_bytes(b'\xff\xfe{"type": "tool_use"}\xff\n' + body.encode("utf-8"))   # 印を含む不正なバイト列の行
        self.assertEqual(self.lp.transcript_hexes(str(f), self.lp._now() + 60), ["abc1234"])

    def test_reader_returns_partial_on_oserror(self):  # P9
        lines = [x + "\n" for x in tx_commit("u1", ["abc1234"])]

        class Broken:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def __iter__(self):
                yield from lines
                raise OSError("disk")

        f = self.tmp / "t.jsonl"
        f.write_text("x", encoding="utf-8")
        with mock.patch.object(self.lp, "open", return_value=Broken(), create=True):
            got = self.lp.transcript_hexes(str(f), self.lp._now() + 60)
        self.assertEqual(got, ["abc1234"])

    def test_reader_missing_path_or_non_string(self):  # P10
        for path in (str(self.tmp / "none.jsonl"), None, 3):
            with self.subTest(path=path):
                self.assertEqual(self.lp.transcript_hexes(path, self.lp._now() + 60), [])

    def test_usable_transcript_forms(self):  # P12
        top = str(self.tmp)
        good = (os.path.join(top, "t.jsonl"), os.path.join(top, "T.JSONL"), os.path.join(top, "a..b.jsonl"))
        bad = ("t.jsonl", "./t.jsonl", top + "/x/../t.jsonl", top + "\\x\\..\\t.jsonl", os.path.join(top, "t.json"),
               os.path.join(top, "t"), os.path.join(top, "t.jsonl.txt"), "", None, 3)
        for path in good:
            with self.subTest(path=path):
                self.assertIs(self.lp.usable_transcript(path), True)
        for path in bad:
            with self.subTest(path=path):
                self.assertIs(self.lp.usable_transcript(path), False)

    def test_reader_does_not_open_unusable_path(self):  # P13
        body = "\n".join(tx_commit("u1", ["abc1234"])) + "\n"
        (self.tmp / "x").mkdir()
        for name in ("t.jsonl", "t.txt"):
            (self.tmp / name).write_text(body, encoding="utf-8")
        for path in (str(self.tmp) + "/x/../t.jsonl", str(self.tmp / "t.txt"),
                     "t.jsonl"):
            with self.subTest(path=path), mock.patch.object(self.lp, "open", create=True, side_effect=AssertionError("開いた")):
                self.assertEqual(self.lp.transcript_hexes(path, self.lp._now() + 60), [])

    def test_reader_stops_at_deadline(self):  # P11
        f = self.tmp / "t.jsonl"
        f.write_text("\n".join(tx_commit("u1", ["abc1234"])) + "\n", encoding="utf-8")
        with mock.patch.object(self.lp, "_now", lambda: 100.0):   # 期限 = 今 は、もう過ぎている
            self.assertEqual(self.lp.transcript_hexes(str(f), 100.0), [])
            self.assertEqual(self.lp.transcript_hexes(str(f), 100.5), ["abc1234"])


class RecoveryBase(Base):
    """transcript からの拾い直しの試験の補助（試験は持たない）。"""

    def setUp(self):
        super().setUp()
        import local_propagation as lp
        self.lp = lp
        self.write_start()
        self.write_targets()
        self.write_state(synced=self.base_commit)

    def transcript(self, lines):
        f = self.tmp / f"tx-{uuid.uuid4().hex}.jsonl"
        f.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return str(f)

    def stop(self, transcript=AUTO):
        ev = {"session_id": SID, "hook_event_name": "Stop", "stop_hook_active": False}
        if transcript is not AUTO:
            ev["transcript_path"] = transcript
        return self.run_cli("hook", "stop", stdin=json.dumps(ev, ensure_ascii=False))

    def stop_inproc(self, transcript):
        return self.lp.hook_stop(str(self.src), {"session_id": SID, "stop_hook_active": False,
                                                  "transcript_path": transcript})

    def expected_block(self, c):
        return (BLOCK_HEAD_V +
                f"- 対象: {self.tgt}: この session が作った移植できる要素の commit 1 件（{c[:8]}）に反映の記録が無い。"
                "反映して対象で commit・push してから記録: " + RECORD_HINT_V.format(path=str(self.tgt)))

    def expected_block_with_other(self, own, other):
        return self.expected_block(own) + "\n" + OTHER_LINE_V.format(path=self.tgt, n=1, shas=other[:8])

    def reflect(self, *shas):
        """基準と、shas を反映したという記録を書く（shas は候補から外れる）。"""
        rows = [{"source": self.base_commit, "status": "not-applicable", "target_commit": None, "reason": "基準", "at": BASE_AT}]
        self.write_state(synced=self.base_commit, log=rows + [row_of(x, "2026-12-02T00:00:01Z") for x in shas])

    def spy_transcript(self, during=None):
        """transcript を読んだ回数を数える。during があれば、読んだ後に 1 回だけ呼ぶ（読む間に起きた事の代わり）。"""
        orig, calls = self.lp.transcript_hexes, []

        def spy(path, deadline):
            out = orig(path, deadline)
            calls.append(path)
            if during is not None and len(calls) == 1:
                during()
            return out
        self.patch(self.lp, "transcript_hexes", spy)
        return calls

    def expected_notice(self, c):
        return f"local-propagation: {NOTICE_HEAD_V}- 対象: {self.tgt}: 1 件（{c[:8]}）"

    def patch(self, target, attr, new):
        pt = mock.patch.object(target, attr, new)
        pt.start()
        self.addCleanup(pt.stop)

    def spy_resolve(self, prefix, fail=None):
        """引数が prefix で始まる resolve の呼び出しだけを数え（fail があればその例外を起こし）、他は元の関数に通す。"""
        orig, calls = self.lp.resolve, []

        def spy(proj, rev):
            if isinstance(rev, str) and rev.startswith(prefix):
                calls.append(rev)
                if fail is not None:
                    raise fail
            return orig(proj, rev)
        self.patch(self.lp, "resolve", spy)
        return calls

    def fake_clock(self):
        clock = [1000.0]
        self.patch(self.lp, "_now", lambda: clock[0])
        return clock

    def wrap_git(self, after):
        orig = self.lp.git

        def wrapped(cwd, *args):
            out = orig(cwd, *args)
            after(args)
            return out
        self.patch(self.lp, "git", wrapped)


class TestTranscriptRecovery(RecoveryBase):
    def test_stop_recovers_commit_missing_from_commits_file(self):  # T1
        c = commit(self.src, ".claude/skills/x.md", T1)
        d = self.out_json(self.stop(self.transcript(tx_commit("u1", [c[:7]]))))
        self.assertEqual(d["decision"], "block")
        self.assertEqual(d["reason"], self.expected_block(c))
        self.assertEqual(self.own_lines(), [c])

    def test_stop_recovers_japanese_subject_utf8(self):  # T2
        c = commit(self.src, ".claude/skills/x.md", T1)
        d = self.out_json(self.stop(self.transcript(tx_commit("u1", [c[:7]], subject="日本語の件名"))))
        self.assertEqual(d["decision"], "block")
        self.assertEqual(d["reason"], self.expected_block(c))
        self.assertEqual(self.own_lines(), [c])

    def test_stop_ignores_commit_before_start(self):  # T3
        c = commit(self.src, ".claude/skills/x.md", T0 - 5)
        d = self.out_json(self.stop(self.transcript(tx_commit("u1", [c[:7]]))))
        self.assertIsNone(d)
        self.assertFalse(self.commits_file().exists())

    def test_stop_ignores_unresolvable_hex(self):  # T4
        p = self.stop(self.transcript(tx_commit("u1", ["deadbee"])))
        self.assertEqual((p.returncode, p.stdout.strip()), (0, ""), p.stderr)
        self.assertFalse(self.commits_file().exists())

    def test_stop_no_duplicate_when_already_recorded(self):  # T5
        c1 = commit(self.src, ".claude/skills/a.md", T1)
        c2 = commit(self.src, ".claude/skills/b.md", T1 + 1)
        self.own(c1)
        self.reflect(c1)   # c1 では止まらないので、拾い直しまで進む
        d = self.out_json(self.stop(self.transcript(tx_commit("u1", [c1[:7], c2[:7]]))))
        self.assertEqual(d, {"decision": "block", "reason": self.expected_block(c2)})
        self.assertEqual(self.own_lines(), [c1, c2])

    def check_only_notifies(self, tx):
        c = commit(self.src, ".claude/skills/x.md", T1)
        d = self.out_json(self.stop(tx))
        self.assertNotIn("decision", d)
        self.assertIn(NOTICE_HEAD_V, d["systemMessage"])
        self.assertIn(f"- 対象: {self.tgt}: 1 件（{c[:8]}）", d["systemMessage"])
        self.assertNotIn("想定外の誤り", d["systemMessage"])
        self.assertFalse(self.commits_file().exists())

    def test_stop_missing_transcript_only_notifies(self):  # T6a
        self.check_only_notifies(str(self.tmp / "none.jsonl"))

    def test_stop_broken_transcript_only_notifies(self):  # T6b
        self.check_only_notifies(self.transcript(['{"type": "tool_use",', '["tool_result"]']))

    def test_stop_without_transcript_path_only_notifies(self):  # T6c
        self.check_only_notifies(AUTO)

    def test_stop_with_unusable_transcript_keeps_judging(self):  # T17
        c = commit(self.src, ".claude/skills/x.md", T1)
        f = self.tmp / "tx.txt"
        f.write_text("\n".join(tx_commit("u1", [c[:7]])) + "\n", encoding="utf-8")
        d = self.out_json(self.stop(str(f)))
        self.assertNotIn("decision", d)
        self.assertIn(NOTICE_HEAD_V, d["systemMessage"])
        self.assertIn(f"- 対象: {self.tgt}: 1 件（{c[:8]}）", d["systemMessage"])
        self.assertNotIn("想定外の誤り", d["systemMessage"])
        self.assertFalse(self.commits_file().exists())

    def test_stop_no_recovery_without_start_file(self):  # T7
        c = commit(self.src, ".claude/skills/x.md", T1)
        (self.src / ".tmp" / "local-propagation" / f"session-{SID}.json").unlink()
        d = self.out_json(self.stop(self.transcript(tx_commit("u1", [c[:7]]))))
        self.assertNotIn("decision", d)
        self.assertIn("開始時刻を確かめられないので", d["systemMessage"])
        self.assertFalse(self.commits_file().exists())

    def test_stop_recovery_git_timeout_keeps_judging(self):  # T8
        c1 = commit(self.src, ".claude/skills/a.md", T1)
        c2 = commit(self.src, ".claude/skills/b.md", T1 + 1)
        self.own(c1)
        self.reflect(c1)
        calls = self.spy_resolve(c2[:7], fail=self.lp.GitTimeout("t"))
        d = self.stop_inproc(self.transcript(tx_commit("u1", [c2[:7]])))
        self.assertEqual(calls, [c2[:7]])   # 失敗の経路を通った
        self.assertEqual(d, {"systemMessage": self.expected_notice(c2)})   # 時間切れの知らせに替わらず、判定を終える
        self.assertEqual(self.own_lines(), [c1])

    def test_stop_skips_git_for_recorded_prefix(self):  # T9
        c = commit(self.src, ".claude/skills/x.md", T1)
        self.own(c)
        self.reflect(c)
        reads = self.spy_transcript()
        calls = self.spy_resolve(c[:7])
        self.stop_inproc(self.transcript(tx_commit("u1", [c[:7]])))
        self.assertEqual(len(reads), 1)   # 拾い直しまで進んだ
        self.assertEqual(calls, [])

    def test_post_tool_records_commit_from_bash_output(self):  # T10
        c = commit(self.src, ".claude/skills/x.md", T1)
        p = self.post_tool(CMT, {"stdout": f"[main {c[:7]}] x\n 1 file changed"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.own_lines(), [c])

    def test_stop_recovery_other_exception_keeps_recovered_block(self):  # T11
        c2 = commit(self.src, ".claude/skills/b.md", T1)
        c1 = commit(self.src, ".claude/skills/a.md", T1 + 1)
        calls = self.spy_resolve(c2[:7], fail=RuntimeError("x"))
        d = self.stop_inproc(self.transcript(tx_commit("u1", [c2[:7]]) + tx_commit("u2", [c1[:7]])))
        self.assertEqual(calls, [c2[:7]])   # c1 を拾った後に c2 で失敗した
        self.assertEqual(d, {"decision": "block", "reason": self.expected_block_with_other(c1, c2)})
        self.assertEqual(self.own_lines(), [c1])

    def test_stop_keeps_shas_added_before_failure(self):  # T12
        c2 = commit(self.src, ".claude/skills/b.md", T1)
        c1 = commit(self.src, ".claude/skills/a.md", T1 + 1)
        calls = self.spy_resolve(c2[:7], fail=self.lp.GitTimeout("t"))
        d = self.stop_inproc(self.transcript(tx_commit("u1", [c2[:7]]) + tx_commit("u2", [c1[:7]])))
        self.assertEqual(calls, [c2[:7]])   # c1 の後に c2 で失敗した
        self.assertEqual(self.own_lines(), [c1])
        self.assertEqual(d["decision"], "block")
        self.assertEqual(d["reason"], self.expected_block_with_other(c1, c2))

    def test_stop_recovery_stops_at_budget(self):  # T13
        c = commit(self.src, ".claude/skills/x.md", T1)
        self.patch(self.lp, "RECOVER_BUDGET_SEC", 0)
        self.fake_clock()   # 時計を止める: 期限 = 今
        calls = self.spy_resolve(c[:7])
        d = self.stop_inproc(self.transcript(tx_commit("u1", [c[:7]])))
        self.assertEqual(calls, [])
        self.assertEqual(d, {"systemMessage": self.expected_notice(c)})
        self.assertFalse(self.commits_file().exists())

    def test_attribute_checks_deadline_before_git(self):  # T14
        c = commit(self.src, ".claude/skills/x.md", T1)
        clock = self.fake_clock()   # 期限 = 今。transcript を読む側の境目は P11 が見る
        calls = self.spy_resolve(c[:7])
        with self.assertRaises(self.lp.BudgetOver):
            self.lp.attribute(self.src, SID, START, [c[:7]], deadline=clock[0])
        self.assertEqual(calls, [])
        self.assertFalse(self.commits_file().exists())

    def test_stop_recovery_prefers_newest_when_budget_runs_out(self):  # T15
        c2 = commit(self.src, ".claude/skills/b.md", T1)
        c1 = commit(self.src, ".claude/skills/a.md", T1 + 1)
        clock = self.fake_clock()
        self.wrap_git(lambda args: clock.__setitem__(0, 1e9) if args and args[0] == "log" and c1 in args else None)
        calls = self.spy_resolve(c2[:7])
        self.stop_inproc(self.transcript(tx_commit("u1", [c2[:7]]) + tx_commit("u2", [c1[:7]])))
        self.assertEqual(self.own_lines(), [c1])
        self.assertEqual(calls, [])

    def test_attribute_checks_deadline_between_resolve_and_log(self):  # T16
        c = commit(self.src, ".claude/skills/x.md", T1)
        clock = self.fake_clock()
        logs = []

        def after(args):
            if args and args[0] == "rev-parse" and any(str(a).startswith(c[:7]) for a in args):
                clock[0] = 1e9
            if args and args[0] == "log":
                logs.append(args)
        self.wrap_git(after)
        with self.assertRaises(self.lp.BudgetOver):
            self.lp.attribute(self.src, SID, START, [c[:7]], deadline=clock[0] + 10)
        self.assertEqual(logs, [])
        self.assertFalse(self.commits_file().exists())


class TestStopKnownBlock(RecoveryBase):
    """rev.9: 既にある記録だけで止めると決まっている回は、拾い直さない（拾い直しの時間で hook が時間切れになると、
    止まるはずの物も通るため）。c1 = commits file にある commit、c2 = transcript にだけある commit。"""

    def setUp(self):
        super().setUp()
        self.c1 = commit(self.src, ".claude/skills/a.md", T1)
        self.c2 = commit(self.src, ".claude/skills/b.md", T1 + 1)
        self.tx = self.transcript(tx_commit("u1", [self.c2[:7]]))

    def own_line(self, path, *shas, broken=False):
        """この session が作った commit の行（shas は新しい順）。"""
        what = (f"- 対象: {path}: この session が作った移植できる要素の commit {len(shas)} 件"
                f"（{' '.join(x[:8] for x in shas)}）")
        if broken:
            return f"{what}。基準が壊れている。回復: {RESET_HINT_V.format(path=path)}"
        return (f"{what}に反映の記録が無い。反映して対象で commit・push してから記録: "
                + RECORD_HINT_V.format(path=path))

    def assertBlock(self, d, *lines):
        self.assertEqual(d, {"decision": "block", "reason": BLOCK_HEAD_V + "\n".join(lines)})

    def other_line(self, path, sha):
        return OTHER_LINE_V.format(path=path, n=1, shas=sha[:8])

    def two_targets(self, first, second, second_synced=None):
        """対象を 2 つにし、それぞれに反映済みの commit を記録する。second_synced は 2 番目の基準（既定は正しい基準）。"""
        tgt2 = self.tmp / "tgt2"
        tgt2.mkdir()
        git(tgt2, "init", "-q", "-b", "main")
        commit(tgt2, "a.txt", T0 - 10)
        self.write_targets([str(self.tgt), str(tgt2)])
        self.write_entries({self.tgt: (self.base_commit, first), tgt2: (second_synced or self.base_commit, second)})
        return tgt2

    def write_entries(self, entries):
        data = {}
        for path, (synced, shas) in entries.items():
            rows = [{"source": synced, "status": "not-applicable", "target_commit": None, "reason": "基準", "at": BASE_AT}]
            data[self.lp.target_key(str(path))] = {"synced": synced, "floor_at": BASE_AT,
                                                   "log": rows + [row_of(x, "2026-12-02T00:00:01Z") for x in shas]}
        self.state_path().write_text(json.dumps({"schema": "local-propagation/v1", "targets": data}), encoding="utf-8")

    def timeout_once(self, attr):
        """attr の最初の 1 回だけ GitTimeout を起こし、次からは元の関数に通す。"""
        orig, calls = getattr(self.lp, attr), []

        def fake(*args):
            calls.append(args)
            if len(calls) == 1:
                raise self.lp.GitTimeout("git が 10 秒で応答しないので検査をしていない")
            return orig(*args)
        self.patch(self.lp, attr, fake)
        return calls

    def assertNoAnswer(self, d):
        self.assertEqual(d, {"systemMessage": "local-propagation: git が 10 秒で応答しないので検査をしていない"})

    def test_stop_skips_recovery_when_block_is_known(self):  # K1
        self.own(self.c1)
        reads, calls = self.spy_transcript(), self.spy_resolve(self.c2[:7])
        d = self.stop_inproc(self.tx)
        self.assertBlock(d, self.own_line(self.tgt, self.c1), self.other_line(self.tgt, self.c2))
        self.assertEqual((reads, calls), ([], []))
        self.assertEqual(self.own_lines(), [self.c1])

    def test_stop_known_block_on_second_target_skips_recovery(self):  # K2
        tgt2 = self.two_targets([self.c1], [])
        self.own(self.c1)
        reads = self.spy_transcript()
        d = self.stop_inproc(self.tx)
        self.assertBlock(d, self.other_line(self.tgt, self.c2), self.own_line(tgt2, self.c1), self.other_line(tgt2, self.c2))
        self.assertEqual(reads, [])

    def test_stop_recovers_when_own_commit_is_already_reflected(self):  # K3
        self.own(self.c1)
        self.reflect(self.c1)
        self.assertBlock(self.stop_inproc(self.tx), self.own_line(self.tgt, self.c2))
        self.assertEqual(self.own_lines(), [self.c1, self.c2])

    def check_judging_timeout(self, attr):
        self.reflect(self.c1)
        calls = self.timeout_once(attr)
        self.assertNoAnswer(self.stop_inproc(self.tx))
        self.assertEqual(len(calls), 1)
        self.assertFalse(self.commits_file().exists())
        self.assertBlock(self.stop_inproc(self.tx), self.own_line(self.tgt, self.c2))

    def test_stop_judging_timeout_recovers_at_next_stop(self):  # K4
        self.check_judging_timeout("portable_commits")

    def test_stop_base_state_timeout_recovers_at_next_stop(self):  # K4b
        self.check_judging_timeout("base_state")

    def test_stop_commit_made_during_recovery_is_judged_next_time(self):  # K5
        self.reflect(self.c1)
        made = []

        def during():
            made.append(commit(self.src, ".claude/skills/d.md", T1 + 2))
            self.own(made[0])
        self.spy_transcript(during)
        self.assertBlock(self.stop_inproc(self.tx), self.own_line(self.tgt, self.c2))
        self.assertEqual(self.own_lines(), [made[0], self.c2])
        self.assertBlock(self.stop_inproc(self.tx), self.own_line(self.tgt, made[0], self.c2))

    def test_stop_hint_timeout_with_known_block_recovers_later(self):  # K6
        self.write_entries({self.tgt: ("f" * 40, [])})
        self.own(self.c1)
        self.timeout_once("reset_hint")
        self.assertNoAnswer(self.stop_inproc(self.tx))
        self.assertEqual(self.own_lines(), [self.c1])
        self.assertBlock(self.stop_inproc(self.tx), self.own_line(self.tgt, self.c1, broken=True),
                         self.other_line(self.tgt, self.c2))

    def test_stop_hint_timeout_after_recovery_keeps_sha(self):  # K7
        self.write_entries({self.tgt: ("f" * 40, [self.c1])})
        self.timeout_once("reset_hint")
        self.assertNoAnswer(self.stop_inproc(self.tx))
        self.assertEqual(self.own_lines(), [self.c2])
        self.assertBlock(self.stop_inproc(self.tx), self.own_line(self.tgt, self.c2, broken=True))

    def test_stop_hint_timeout_of_notice_keeps_sha(self):  # K7b
        self.write_entries({self.tgt: ("f" * 40, [self.c1])})
        self.timeout_once("reset_hint")
        tx = self.transcript(tx_commit("u1", [self.c1[:7]]))
        self.assertNoAnswer(self.stop_inproc(tx))
        self.assertEqual(self.own_lines(), [self.c1])
        self.assertEqual(self.stop_inproc(tx), {"systemMessage": self.expected_notice(self.c2)
                                                + f"。基準が壊れている。回復: {RESET_HINT_V.format(path=self.tgt)}"})

    def test_stop_recovers_missed_commit_after_reflecting_known_one(self):  # K8
        self.own(self.c1)
        self.stop_inproc(self.tx)
        self.reflect(self.c1)
        self.assertBlock(self.stop_inproc(self.tx), self.own_line(self.tgt, self.c2))

    def test_stop_missed_commit_is_not_in_second_stop_notice(self):  # K9
        self.own(self.c1)
        self.stop_inproc(self.tx)
        d = self.lp.hook_stop(str(self.src), {"session_id": SID, "stop_hook_active": True, "transcript_path": self.tx})
        self.assertEqual(list(d), ["systemMessage"])
        self.assertTrue(d["systemMessage"].endswith(f"\n- 対象: {self.tgt}: 1 件（{self.c1[:8]}）"), d)
        self.assertNotIn(self.c2[:8], d["systemMessage"])

    def test_stop_broken_target_hint_waits_for_next_stop(self):  # K10
        tgt2 = self.two_targets([], [self.c1], second_synced="f" * 40)
        self.own(self.c1)
        self.assertBlock(self.stop_inproc(self.tx), self.own_line(self.tgt, self.c1), self.other_line(self.tgt, self.c2),
                         self.other_line(tgt2, self.c2))
        self.write_entries({self.tgt: (self.base_commit, [self.c1]), tgt2: ("f" * 40, [self.c1])})
        self.assertBlock(self.stop_inproc(self.tx), self.own_line(self.tgt, self.c2),
                         self.own_line(tgt2, self.c2, broken=True))


if __name__ == "__main__":
    unittest.main()
