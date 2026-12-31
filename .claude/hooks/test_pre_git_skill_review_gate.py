"""pre-git-skill-review-gate.sh の単体テスト（標準ライブラリの unittest）。

一時ディレクトリに git リポジトリと、終了コードを制御できる偽の gate を作り、hook を subprocess で実行する。
hook は stdin の PreToolUse JSON を読み、止める時だけ permissionDecision=deny の JSON を stdout に出す。
実行: python .claude/hooks/test_pre_git_skill_review_gate.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
from test_skill_review_narrow import MANY, hook_timeout, put_part, quickest, run_within, slow, unusable_parts  # noqa: E402

HOOK = os.environ.get("SKILL_REVIEW_HOOK_PATH") or ".claude/hooks/pre-git-skill-review-gate.sh"  # プロジェクトのルートからの相対パス（実際の登録と同じ呼び方）。試験の側の上書きで写しを指せる
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))


def find_bash():
    """Windows では PATH 上の bash が WSL のものになることがある（Linux の python を使い、Windows のパスも見えない）。
    実際の hook は Git の bash で動くので、テストでも Git の bash を優先して使う。
    パスは区切りをスラッシュで書き、normpath で OS の形にする（文字列中のバックスラッシュの解釈を避ける）。"""
    for cand in ("C:/Program Files/Git/bin/bash.exe", "C:/Program Files (x86)/Git/bin/bash.exe"):
        if os.path.exists(cand):
            return os.path.normpath(cand)
    return shutil.which("bash") or "bash"


BASH = find_bash()
GIT_USR_BIN = os.path.normpath(os.path.join(os.path.dirname(os.path.dirname(BASH)), "usr", "bin"))

FAKE_GATE = """import sys, time, pathlib
root = pathlib.Path(__file__).resolve().parents[4]
with open(root / "gate-args.txt", "a", encoding="utf-8") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
code = int((root / "gate-exit.txt").read_text().strip())


def wait():
    # gate-sleep.txt の秒だけ待つ。待っている間の時刻を beats.txt に残す（hook がいつまで待ったかを、起動の遅さと分けて見る）
    if (root / "gate-sleep.txt").exists():
        end = time.time() + float((root / "gate-sleep.txt").read_text().strip())
        with open(root / "beats.txt", "a", encoding="utf-8") as f:
            while time.time() < end:
                f.write("%.3f\\n" % time.time())
                f.flush()
                time.sleep(0.1)


if "--githooks-status" in sys.argv[1:]:
    st = root / "githooks-status.txt"
    wait()
    sys.exit(int(st.read_text().strip()) if st.exists() else 1)
wait()
if code == 1:
    print("WARN: criteria を読めない: [Errno 2] No such file: %s" % (root / "secret-dir" / "criteria.json"))
    print("NEEDS_REVIEW: slide-x STALE")
    print("PASS=3 BASELINE_DEBT=0 NEEDS_REVIEW=1")
else:
    print("ok")
sys.exit(code)
"""


class Hook(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        gate_dir = os.path.join(self.root, ".claude", "skills", "review-skill", "scripts")
        os.makedirs(gate_dir)
        with open(os.path.join(gate_dir, "skill_review_gate.py"), "w", encoding="utf-8") as f:
            f.write(FAKE_GATE)
        self.git("init", "-q")
        self.git("config", "user.email", "t@example.invalid")
        self.git("config", "user.name", "t")
        self.write("README.md", "base\n")
        self.write(".claude/skills/foo/SKILL.md", "base\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.set_gate(0)

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

    def write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def set_gate(self, code, sleep=None):
        self.write("gate-exit.txt", str(code))
        sleep_path = os.path.join(self.root, "gate-sleep.txt")
        if sleep is None:
            if os.path.exists(sleep_path):
                os.remove(sleep_path)
        else:
            self.write("gate-sleep.txt", str(sleep))

    def run_hook(self, command, tool="Bash", raw=None, timeout_sec="120"):  # 負荷で時間切れに変わらないよう長くする（既定の 20 秒は test_status_call_time_budget が見る）
        payload = raw if raw is not None else json.dumps(
            {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {"command": command}})
        env = dict(os.environ, SKILL_REVIEW_REPO_ROOT=self.root, SKILL_REVIEW_TIMEOUT_SEC=timeout_sec)
        p = subprocess.run([BASH, HOOK], input=payload, capture_output=True, text=True, encoding="utf-8",
                           env=env, cwd=REPO)  # hook はプロジェクトのルートから起動される。検査対象のリポジトリは SKILL_REVIEW_REPO_ROOT で渡す
        return p.returncode, p.stdout.strip(), p.stderr.strip()

    def assert_allow(self, out, note=None):
        if note is None:
            self.assertEqual(out, "")
        else:
            data = json.loads(out)
            self.assertNotIn("hookSpecificOutput", data)
            self.assertIn(note, data["systemMessage"])

    def assert_deny(self, out):
        data = json.loads(out)
        hso = data["hookSpecificOutput"]
        self.assertEqual((hso["hookEventName"], hso["permissionDecision"]), ("PreToolUse", "deny"))
        self.assertIn("review-skill", hso["permissionDecisionReason"])
        return hso["permissionDecisionReason"]

    def test_H1_non_bash_tool_is_ignored(self):
        self.set_gate(1)
        code, out, _ = self.run_hook("git push", tool="Edit")
        self.assertEqual((code, out), (0, ""))

    def test_H2_unrelated_command_is_ignored(self):
        self.set_gate(1)
        code, out, _ = self.run_hook("ls -la && git status")
        self.assertEqual((code, out), (0, ""))

    def test_H3_push_denied_when_gate_fails(self):
        self.set_gate(1)
        code, out, _ = self.run_hook("git push origin main")
        self.assertEqual(code, 0)
        reason = self.assert_deny(out)
        self.assertIn("NEEDS_REVIEW: slide-x STALE", reason)  # gate が挙げた未レビューの skill を理由に載せる
        self.assertIn("--all --strict", " ".join(self.gate_args()))  # git の hook が無い間は全件

    def test_H4_push_allowed_when_gate_passes(self):
        self.set_gate(0)
        code, out, _ = self.run_hook("git push origin main")
        self.assertEqual((code, out), (0, ""))

    def test_H5_compound_and_option_forms_are_caught(self):
        self.set_gate(1)
        forms = (
            "cd sub && git push", "git -C . push -u origin x", "git add -A; git push", "(git push)",
            "git commit -m x && git push",                    # commit が前にあっても、後ろの push を見る
            "git add -A && git commit -am x && git push origin main",
            'bash -c "git push"', "echo `git push`", "sh -c 'git push'",   # 引用符・バッククォートの中
            'git -C "a b" push', "git --git-dir x push", "git -c core.x=y push",  # 値に空白がある・空白で分ける形
        )
        for cmd in forms:
            with self.subTest(cmd=cmd):
                code, out, _ = self.run_hook(cmd)
                self.assert_deny(out)

    def test_H6_commit_without_skill_changes_is_full_checked_while_git_hooks_are_off(self):
        # git の hook が入っていない間は、commit・push をすべて全件で検査する（CR-91。同じコマンドの中で stage する形を見落とさないため）
        self.write("README.md", "changed\n")
        self.git("add", "README.md")
        self.set_gate(0)
        code, out, _ = self.run_hook('git commit -m "docs"')
        self.assertEqual((code, out), (0, ""))
        self.set_gate(1)
        code, out, _ = self.run_hook('git commit -m "docs"')
        self.assert_deny(out)

    def test_H7_commit_with_staged_skill_change_is_denied(self):
        self.set_gate(1)
        self.write(".claude/skills/foo/SKILL.md", "changed\n")
        self.git("add", ".claude/skills/foo/SKILL.md")
        code, out, _ = self.run_hook('git commit -m "skill"')
        self.assert_deny(out)
        self.assertIn("--all --strict", " ".join(self.gate_args()))

    def test_H8_commit_a_flag_sees_unstaged_skill_change(self):
        self.set_gate(1)
        self.write(".claude/skills/foo/SKILL.md", "changed\n")  # add していない
        code, out, _ = self.run_hook('git commit -m "skill"')
        self.assert_deny(out)                         # git の hook が入っていない間は、-a が無くても全件で検査する
        code, out, _ = self.run_hook('git commit -am "skill"')
        self.assert_deny(out)                         # -a なら未ステージの変更も対象

    def test_H9_unevaluable_gate_passes_with_notice(self):
        self.set_gate(2)
        code, out, _ = self.run_hook("git push")
        self.assertEqual(code, 0)
        self.assert_allow(out, "評価不能")

    def test_H10_timeout_passes_with_notice(self):
        self.set_gate(0, sleep=5)
        code, out, _ = self.run_hook("git push", timeout_sec="1")
        self.assertEqual(code, 0)
        self.assert_allow(out, "評価不能")

    def test_H11_bad_input_passes_silently(self):
        for raw in ("", "not json", "[]", json.dumps({"tool_name": "Bash"})):
            code, out, _ = self.run_hook("", raw=raw)
            self.assertEqual((code, out), (0, ""), raw)

    def test_H12_quoted_mention_is_treated_as_git_command_but_similar_words_are_not(self):
        """gate が失敗している間は、引用符の中の `git push` も止める（bash -c 経由の抜けを塞ぐ代わりの割り切り）。
        別のサブコマンド（commit-tree など）や、語の一部は対象外。"""
        self.set_gate(1)
        code, out, _ = self.run_hook('grep "git push" README.md')
        self.assert_deny(out)
        for cmd in ("git commit-tree abc", "git commit-graph write", "git pushd", "mygit push"):
            with self.subTest(cmd=cmd):
                code, out, _ = self.run_hook(cmd)
                self.assertEqual((code, out), (0, ""))

    def run_hook_without_python(self, command):
        """PATH から python を除いて hook を起動する（Git の bash の標準コマンドだけを見せる）。"""
        payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}})
        git_usr_bin = GIT_USR_BIN
        assert os.path.isdir(git_usr_bin), "Git の usr/bin が見つからない: %s" % git_usr_bin  # 試験の前提（cat・dirname を見せる）
        env = dict(os.environ, SKILL_REVIEW_REPO_ROOT=self.root, PATH=git_usr_bin)
        p = subprocess.run([BASH, HOOK], input=payload, capture_output=True, text=True, encoding="utf-8",
                           env=env, cwd=REPO)
        return p.returncode, p.stdout.strip()

    def test_H14_unrelated_commands_never_start_python(self):
        """無関係なコマンドは python を起動せずに通す（全 Bash 呼び出しの前に動くので、起動の遅い環境でも遅延させない）。"""
        for cmd in ("ls -la", "git status", "git log --oneline", "echo hello"):
            code, out = self.run_hook_without_python(cmd)
            self.assertEqual((code, out), (0, ""), cmd)

    def test_H15_python_missing_passes_with_notice_for_push(self):
        code, out = self.run_hook_without_python("git push origin main")
        self.assertEqual(code, 0)
        self.assertIn("python が見つからない", json.loads(out)["systemMessage"])

    def test_H16_commit_then_push_is_stopped_even_without_skill_changes(self):
        self.set_gate(1)
        self.write("README.md", "changed\n")
        self.git("add", "README.md")
        code, out, _ = self.run_hook('git commit -m "docs" && git push')
        reason = self.assert_deny(out)
        self.assertIn("git push", reason)  # commit ではなく push として止める

    def test_H17_commit_forms_that_include_skill_changes(self):
        self.set_gate(1)
        self.write(".claude/skills/foo/SKILL.md", "changed\n")  # add していない
        for cmd in ("git commit .claude/skills/foo/SKILL.md -m x",   # パス指定は未ステージの変更をコミットする
                    "git commit --amend --no-edit",                  # amend は直前の内容を含む（常に確かめる）
                    "git commit --all -m x"):
            with self.subTest(cmd=cmd):
                code, out, _ = self.run_hook(cmd)
                self.assert_deny(out)
        code, out, _ = self.run_hook("git commit -m x")  # 何もステージしていない・-a なし（git の hook が無い間は全件）
        self.assert_deny(out)

    def test_many_options_do_not_use_up_the_time(self):
        """S1（CR-191）: オプションを多く並べても、登録した timeout の中で push を止める。"""
        self.set_gate(1)
        env = dict(os.environ, SKILL_REVIEW_REPO_ROOT=self.root)
        for many in MANY:
            with self.subTest(length=len(many)):
                payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": many + "git push"}})
                out = run_within([BASH, HOOK], payload, hook_timeout("pre-git-skill-review-gate.sh"), env=env, cwd=REPO)
                self.assertIsNotNone(out, slow(many))
                self.assertIn("git push", self.assert_deny(out))

    def test_value_named_commit_or_push_is_silent(self):
        """S2（CR-191）: オプションの値が commit・push なだけの命令は止めない。"""
        self.set_gate(1)
        for cmd in ("git -C commit status", "git -C commit -p", "git -C push status"):
            with self.subTest(cmd):
                self.assertEqual(self.run_hook(cmd)[1], "")
        for cmd, tool in (("git -C commit commit -m x", "Bash"), ("git -C commit status; git commit -m x", "Bash"),
                          ("git -C commit status", "PowerShell")):
            with self.subTest(cmd, tool=tool):
                self.assert_deny(self.run_hook(cmd, tool=tool)[1])

    def test_H18_non_ascii_command(self):
        self.set_gate(1)
        self.write(".claude/skills/foo/SKILL.md", "changed\n")
        self.git("add", ".claude/skills/foo/SKILL.md")
        code, out, _ = self.run_hook('git commit -m "日本語のメッセージ 🚀"')
        self.assert_deny(out)

    def test_H20_real_gate_contract(self):
        """本物の gate の終了コードと hook の判定が一致する（偽の gate だけでは契約の誤りを見逃すため）。
        本物のリポジトリで git の hook が有効なら、PreToolUse は何もしない（中身の検査は git の hook が行う。CR-91）。"""
        gate = os.path.join(REPO, ".claude", "skills", "review-skill", "scripts", "skill_review_gate.py")
        st = subprocess.run([sys.executable, "-S", gate, "--repo-root", REPO, "--githooks-status"], capture_output=True)
        if st.returncode == 0:
            payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "git push"}})
            env = dict(os.environ, SKILL_REVIEW_REPO_ROOT=REPO, SKILL_REVIEW_TIMEOUT_SEC="120")
            p = subprocess.run([BASH, HOOK], input=payload, capture_output=True, text=True, encoding="utf-8", env=env, cwd=REPO)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, ""))
            return
        g = subprocess.run([sys.executable, "-S", gate, "--repo-root", REPO, "--all", "--strict"], capture_output=True)
        payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "git push"}})
        env = dict(os.environ, SKILL_REVIEW_REPO_ROOT=REPO, SKILL_REVIEW_TIMEOUT_SEC="120")
        p = subprocess.run([BASH, HOOK], input=payload, capture_output=True, text=True, encoding="utf-8", env=env, cwd=REPO)
        self.assertEqual(p.returncode, 0)
        if g.returncode == 0:
            self.assertEqual(p.stdout.strip(), "")
        elif g.returncode == 1:
            self.assert_deny(p.stdout.strip())

    # ---- CR-91: git の hook が有効な時と、Bash・PowerShell の両方のツール
    def set_status(self, code):
        self.write("githooks-status.txt", str(code))

    def gate_args(self):
        p = os.path.join(self.root, "gate-args.txt")
        if not os.path.exists(p):
            return []
        with open(p, encoding="utf-8") as f:
            return f.read().splitlines()

    def test_hooks_enabled_is_silent_for_bash_and_powershell(self):
        self.set_gate(1)
        self.set_status(0)
        for tool in ("Bash", "PowerShell"):
            for cmd in ("git commit -m x", "git push", "git add a; git commit -m x; git push"):
                with self.subTest(tool=tool, cmd=cmd):
                    code, out, _ = self.run_hook(cmd, tool=tool)
                    self.assertEqual((code, out), (0, ""))
        self.assertTrue(self.gate_args())  # status を聞いた
        self.assertTrue(all("--githooks-status" in a for a in self.gate_args()))  # status だけを聞いた（全件の検査はしない）

    def test_hooks_disabled_full_check_for_powershell(self):
        self.set_gate(1)
        for status in (1, 3):
            self.set_status(status)
            for cmd in ("git push", "Git push", "git.exe commit -m x", '& "C:\\Program Files\\Git\\cmd\\git.exe" commit -m x x',
                        "git add .claude/skills/foo/SKILL.md; git commit -m x"):
                with self.subTest(status=status, cmd=cmd):
                    code, out, _ = self.run_hook(cmd, tool="PowerShell")
                    self.assert_deny(out)
        self.assertIn("--all --strict", " ".join(self.gate_args()))

    def test_hooks_disabled_add_then_commit_is_full_checked(self):
        self.set_gate(1)
        self.set_status(1)
        code, out, _ = self.run_hook("git add .claude/skills/foo/SKILL.md && git commit -m x")
        self.assert_deny(out)

    def test_fast_path_is_case_insensitive(self):
        self.set_gate(1)
        self.set_status(1)
        code, out, _ = self.run_hook("GIT PUSH")
        self.assert_deny(out)

    def test_status_call_time_budget(self):
        self.set_gate(0, sleep=30)  # status も全件の検査も 30 秒かかる偽の gate
        self.set_status(0)

        with open(os.path.join(REPO, HOOK), encoding="utf-8") as f:
            self.assertEqual(re.findall(r'"SKILL_REVIEW_TIMEOUT_SEC"\) or (\d+)\)', f.read()), ["20"])  # 本番の期限。下の試験と同じ
        waited = []

        def attempt():
            for name in ("gate-args.txt", "beats.txt"):
                if os.path.exists(os.path.join(self.root, name)):
                    os.remove(os.path.join(self.root, name))  # 前の回の記録で合格にしない
            code, out, _ = self.run_hook("git push", timeout_sec="20")
            self.assertEqual(code, 0)
            self.assert_allow(out, "評価不能")  # 全件の検査も時間切れ → 通知して通す
            args = " ".join(self.gate_args())
            if "--githooks-status" not in args or "--all --strict" not in args:
                return False  # status の打ち切りの後に全件の検査へ進むところまで届いていない
            with open(os.path.join(self.root, "beats.txt"), encoding="utf-8") as f:
                beats = [float(line) for line in f if line.endswith("\n")]
            waited.append(beats[-1] - beats[0])
            return True
        quickest(self, attempt, hook_timeout("pre-git-skill-review-gate.sh"))  # 起動から終わりまでが、登録の timeout 30 秒の中
        # 偽の gate が動き始めてから止められるまでは、合計 20 秒（status は 5 秒、全件の検査は残り）を超えない。
        # 別々に数える実装は 25 秒から最初の gate の起動の時間を引いた秒になる
        self.assertLess(waited[-1], 21, waited)

    def test_hooks_off_every_form_is_full_checked(self):
        self.set_gate(1)
        for status in ("2", "3"):
            self.set_status(status)
            for cmd in ("git commit -am x", "cd .claude/skills/foo && git commit -m x SKILL.md",
                        "Set-Location .claude/skills/foo; git commit -m x SKILL.md"):
                with self.subTest(status=status, cmd=cmd):
                    code, out, _ = self.run_hook(cmd, tool="PowerShell" if "Set-Location" in cmd else "Bash")
                    self.assert_deny(out)
        self.set_gate(0)
        self.set_status(1)
        code, out, _ = self.run_hook("git commit -m x")
        self.assertEqual((code, out), (0, ""))

    def test_status_timeout_falls_back_to_full_check(self):
        self.set_gate(0, sleep=8)
        self.set_status(0)
        code, out, _ = self.run_hook("git push")
        self.assertEqual((code, out), (0, ""))  # 全件の検査が 0 → 無音
        args = " ".join(self.gate_args())
        self.assertIn("--githooks-status", args)  # まず status を聞き
        self.assertIn("--all --strict", args)  # 5 秒で打ち切られて、全件の検査に進んだ

    def test_deny_reason_carries_only_skill_states(self):
        # 設計 §4・情報の扱い「deny の理由は skill 名と状態の行だけ」: WARN の行（OSError の文に絶対パスを含みうる）は理由に載せない
        self.set_gate(1)
        self.set_status(1)
        code, out, _ = self.run_hook("git push")
        reason = self.assert_deny(out)
        self.assertIn("NEEDS_REVIEW: slide-x STALE", reason)
        self.assertIn("PASS=3 BASELINE_DEBT=0 NEEDS_REVIEW=1", reason)
        self.assertNotIn("WARN", reason)
        self.assertNotIn("secret-dir", reason)
        for form in {self.root, os.path.realpath(self.root)}:
            self.assertNotIn(form, reason)
            self.assertNotIn(form.replace("\\", "/"), reason)

    def test_missing_gate_notice_has_no_absolute_path(self):
        os.remove(os.path.join(self.root, ".claude", "skills", "review-skill", "scripts", "skill_review_gate.py"))
        code, out, _ = self.run_hook("git push")
        self.assertEqual(code, 0)
        self.assert_allow(out, "gate が見つからない")
        msg = json.loads(out)["systemMessage"]
        for form in {self.root, os.path.realpath(self.root)}:
            self.assertNotIn(form, msg)
            self.assertNotIn(form.replace("\\", "/"), msg)

    def test_registered_for_bash_and_powershell(self):
        with open(os.path.join(REPO, ".claude", "settings.json"), encoding="utf-8") as f:
            pre = json.load(f)["hooks"]["PreToolUse"]
        groups = [g for g in pre if any("pre-git-skill-review-gate.sh" in h["command"] for h in g["hooks"])]
        self.assertTrue(groups)
        self.assertTrue(all(g.get("matcher") == "Bash|PowerShell" for g in groups))
        for other in ("pre-git-ledger-gate.sh", "pre-git-local-targets-gate.sh"):
            og = [g for g in pre if any(other in h["command"] for h in g["hooks"])]
            self.assertTrue(all(g.get("matcher") == "Bash" for g in og), other)

    def test_H13_registered_in_settings(self):
        with open(os.path.join(REPO, ".claude", "settings.json"), encoding="utf-8") as f:
            pre = json.load(f)["hooks"]["PreToolUse"]
        entries = [h for group in pre for h in group["hooks"]]
        self.assertTrue(any("pre-git-skill-review-gate.sh" in h["command"] for h in entries))
        self.assertTrue(all(group.get("matcher") == "Bash|PowerShell" for group in pre
                            if any("pre-git-skill-review-gate.sh" in h["command"] for h in group["hooks"])))
        mine = [h for h in entries if "pre-git-skill-review-gate.sh" in h["command"]]
        self.assertTrue(all(h.get("type") == "command" and h.get("timeout") == 30 for h in mine))
        with open(os.path.join(REPO, ".claude", "settings.json"), encoding="utf-8") as f:
            hooks = json.load(f)["hooks"]
        for event in ("SessionStart", "Stop"):  # 既存の登録を壊していない
            cmds = [h["command"] for g in hooks[event] for h in g["hooks"]]
            self.assertTrue(any("hook-skill-review-gate.sh" in c for c in cmds), event)


# ---- CR-91 (c): 単独の commit・push を担当分に絞る（設計 .tmp/plans/2026-12-02-pretooluse-own-share.md のテスト戦略 B・C）
FAKE_NARROW_GATE = """import sys, time, pathlib
root = pathlib.Path(__file__).resolve().parents[4]
with open(root / "gate-args.txt", "a", encoding="utf-8") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
if "--githooks-status" in sys.argv[1:]:
    st = root / "githooks-status.txt"
    sys.exit(int(st.read_text().strip()) if st.exists() else 1)
if (root / "gate-sleep.txt").exists():
    time.sleep(float((root / "gate-sleep.txt").read_text().strip()))
tree = pathlib.Path([a for a in sys.argv if a.startswith("--repo-root=")][0].split("=", 1)[1])
tree = tree if (tree / "gate-exit.txt").exists() else root  # 答えの file がある作業ツリーは、その答えを返す
code = int((tree / "gate-exit.txt").read_text().strip())
if code == 1:
    bad = tree / "gate-bad.txt"
    names = bad.read_text(encoding="utf-8").split() if bad.exists() else ["slide-x"]
    for n in names:
        print("NEEDS_REVIEW: %s STALE" % n)
    print("PASS=3 BASELINE_DEBT=0 NEEDS_REVIEW=%d" % len(names))
sys.exit(code)
"""
SCRIPTS_REL = os.path.join(".claude", "skills", "review-skill", "scripts")
REAL_SCRIPTS = os.path.join(REPO, SCRIPTS_REL)


def hook_source():
    """被試験の hook。SKILL_REVIEW_HOOK_PATH（写し）があればそれ、無ければ本物。"""
    return os.path.join(REPO, HOOK) if not os.path.isabs(HOOK) else HOOK


class NarrowBase(unittest.TestCase):
    """hook の写しと skill_review_narrow.py を一時ディレクトリに並べ、偽の gate と本物の skill_review_scope.py を持つ一時リポジトリで動かす。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = self.tmp.name
        self.root = os.path.join(base, "repo")
        self.hookdir = os.path.join(base, "hooks")
        os.makedirs(self.hookdir)
        shutil.copy(hook_source(), os.path.join(self.hookdir, "pre-git-skill-review-gate.sh"))
        shutil.copy(os.path.join(HERE, "skill_review_narrow.py"), os.path.join(self.hookdir, "skill_review_narrow.py"))
        self.make_repo()

    def tearDown(self):
        self.tmp.cleanup()

    def make_repo(self):
        os.makedirs(os.path.join(self.root, SCRIPTS_REL))
        self.write(os.path.join(SCRIPTS_REL, "skill_review_gate.py"), FAKE_NARROW_GATE)
        shutil.copy(os.path.join(REAL_SCRIPTS, "skill_review_scope.py"), os.path.join(self.root, SCRIPTS_REL, "skill_review_scope.py"))
        self.git("init", "-q")
        self.git("config", "user.email", "t@example.invalid")
        self.git("config", "user.name", "t")
        self.git("config", "core.autocrlf", "false")
        self.write(".gitignore", "gate-*.txt\ngithooks-status.txt\n")
        self.write("README.md", "base\n")
        self.write(".claude/skills/foo/SKILL.md", "base\n")
        self.write(".claude/skills/slide-x/SKILL.md", "base\n")
        self.write(".claude/skills/_shared/anthropic-best-practices.json", "{}\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.set_full(1)

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.root, check=True, capture_output=True)

    def write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def set_full(self, code, bad=None, sleep=None):
        self.write("gate-exit.txt", str(code))
        if bad is not None:
            self.write("gate-bad.txt", " ".join(bad))
        sp = os.path.join(self.root, "gate-sleep.txt")
        if sleep is None:
            if os.path.exists(sp):
                os.remove(sp)
        else:
            self.write("gate-sleep.txt", str(sleep))

    def gate_calls(self):
        p = os.path.join(self.root, "gate-args.txt")
        if not os.path.exists(p):
            return []
        with open(p, encoding="utf-8") as f:
            return [l for l in f.read().splitlines() if "--githooks-status" not in l]

    def run_hook(self, command, tool="Bash", cwd="ROOT", timeout_sec="60", env_extra=None, session=None, start=REPO):  # 設計 B: 負荷で時間切れに変わらないよう 60 秒
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {"command": command}}
        if session is not None:
            payload["session_id"] = session
        if cwd == "ROOT":
            payload["cwd"] = self.root
        elif cwd is not None:
            payload["cwd"] = cwd
        env = dict(os.environ, SKILL_REVIEW_REPO_ROOT=self.root, SKILL_REVIEW_TIMEOUT_SEC=timeout_sec)
        env.update(env_extra or {})
        p = subprocess.run([BASH, os.path.join(self.hookdir, "pre-git-skill-review-gate.sh")], input=json.dumps(payload),
                           capture_output=True, text=True, encoding="utf-8", env=env, cwd=start)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        return p.stdout.strip()

    def allow_note(self, out):
        self.assertTrue(out, "通知が無い（無音）")
        data = json.loads(out)
        self.assertNotIn("hookSpecificOutput", data, out)
        return data["systemMessage"]

    def deny_reason(self, out):
        self.assertTrue(out, "deny が無い（無音）")
        hso = json.loads(out).get("hookSpecificOutput")
        self.assertIsNotNone(hso, out)
        self.assertEqual(hso["permissionDecision"], "deny")
        return hso["permissionDecisionReason"]

    def stage_foo(self, text="changed\n"):
        self.write(".claude/skills/foo/SKILL.md", text)
        self.git("add", ".claude/skills/foo/SKILL.md")


class Narrow(NarrowBase):
    def test_N1_plain_commit_reviewed_skill_passes_with_notice(self):
        self.stage_foo()
        self.write(".claude/skills/slide-x/SKILL.md", "other session\n")  # 範囲の外の未 stage の変更は判定に効かない
        note = self.allow_note(self.run_hook("git commit -m 'x'"))
        self.assertIn("foo", note)
        self.assertIn("slide-x", note)
        self.assertEqual(len(self.gate_calls()), 1)  # 全件の 1 回だけ（担当分の判定で gate を呼ばない）
        self.assertIn("--all --strict", self.gate_calls()[0])

    def test_N2_plain_commit_bad_staged_skill_is_denied(self):
        self.set_full(1, bad=["foo"])
        self.stage_foo()
        reason = self.deny_reason(self.run_hook("git commit -m 'x'"))
        self.assertIn("PASS でない", reason)
        self.assertIn("foo", reason)

    def test_N3_commit_without_skill_changes_passes(self):
        self.write("README.md", "changed\n")
        self.git("add", "README.md")
        self.assertIn("skill の変更が無い", self.allow_note(self.run_hook("git commit -m 'docs'")))
        self.write(".claude/skills/_shared/anthropic-best-practices.json", '{"x": 1}\n')  # 全体に効く入力が未 stage で汚れていても
        self.assertIn("skill の変更が無い", self.allow_note(self.run_hook("git commit -m 'docs'")))

    def test_N4_global_input_keeps_full_deny(self):
        self.write(".claude/skills/_shared/anthropic-best-practices.json", '{"x": 1}\n')
        self.git("add", "-A")
        self.assertIn("全体に効く", self.deny_reason(self.run_hook("git commit -m 'x'")))

    def test_N5_unstaged_or_untracked_in_scope_denies(self):
        self.stage_foo()
        self.write(".claude/skills/foo/SKILL.md", "changed again\n")
        self.assertIn("stage していない変更", self.deny_reason(self.run_hook("git commit -m 'x'")))
        self.git("add", "-A")
        self.write(".claude/skills/foo/new.md", "new\n")
        self.assertIn("未追跡", self.deny_reason(self.run_hook("git commit -m 'x'")))
        os.remove(os.path.join(self.root, ".claude/skills/foo/new.md"))
        self.write(".claude/review-history/skill-review/foo/x.json", "{}\n")
        self.assertIn("未追跡", self.deny_reason(self.run_hook("git commit -m 'x'")))
        os.remove(os.path.join(self.root, ".claude/review-history/skill-review/foo/x.json"))
        self.write(".claude/skills/_shared/anthropic-best-practices.json", '{"x": 1}\n')
        reason = self.deny_reason(self.run_hook("git commit -m 'x'"))
        self.assertIn("stage していない変更", reason)
        self.assertIn("全体に効く入力", reason)

    def test_N6_non_plain_forms_keep_full_deny(self):
        self.stage_foo()
        for cmd in ("git add -A && git commit -m x", "git commit -am x", "git commit -m x README.md",
                    'git commit -m "$(echo m)"', "git commit -m 'git push'"):
            with self.subTest(cmd=cmd):
                self.assertIn("単独", self.deny_reason(self.run_hook(cmd)))

    def test_N7_cwd_mismatch_or_missing_keeps_full_deny(self):
        self.stage_foo()
        other = os.path.join(self.tmp.name, "other")
        os.makedirs(other)
        self.git("init", "-q", cwd=other)
        outside = os.path.join(self.tmp.name, "plain")
        os.makedirs(outside)
        for cwd in (None, other, outside):
            with self.subTest(cwd=cwd):
                self.deny_reason(self.run_hook("git commit -m 'x'", cwd=cwd))
        self.allow_note(self.run_hook("git commit -m 'x'", cwd=os.path.join(self.root, ".claude")))

    def test_N8_rename_across_skills_includes_both(self):
        os.makedirs(os.path.join(self.root, ".claude", "skills", "bar"))
        self.git("mv", ".claude/skills/foo/SKILL.md", ".claude/skills/bar/SKILL.md")
        self.set_full(1, bad=["foo"])
        reason = self.deny_reason(self.run_hook("git commit -m 'x'"))
        self.assertIn("PASS でない", reason)  # 移動元の foo も範囲（D に必ず入る名前だけでなく、担当分の判定の文で確かめる）
        self.assertIn("foo", reason)
        self.set_full(1, bad=["slide-x"])
        note = self.allow_note(self.run_hook("git commit -m 'x'"))
        self.assertIn("bar", note)
        self.assertIn("foo", note)

    def add_remote(self, name="origin"):
        bare = os.path.join(self.tmp.name, name + ".git")
        subprocess.run(["git", "init", "-q", "--bare", bare], check=True, capture_output=True)
        self.git("remote", "add", name, bare)
        branch = self.git("symbolic-ref", "--short", "HEAD").stdout.decode().strip()
        self.git("push", "-q", name, branch)
        return branch

    def test_N9_plain_push_checks_unpushed_commits(self):
        branch = self.add_remote()
        self.stage_foo()
        self.git("commit", "-q", "-m", "foo")
        self.set_full(1, bad=["slide-x"])
        self.assertIn("foo", self.allow_note(self.run_hook("git push")))
        self.allow_note(self.run_hook("git push -u origin %s" % branch))
        self.set_full(1, bad=["foo"])
        self.assertIn("PASS でない", self.deny_reason(self.run_hook("git push")))
        self.git("push", "-q", "origin", branch)
        self.write("README.md", "changed\n")
        self.git("commit", "-q", "-am", "readme")
        self.assertIn("skill の変更が無い", self.allow_note(self.run_hook("git push")))

    def test_N10_push_requires_clean_scope(self):
        self.add_remote()
        self.stage_foo()
        self.git("commit", "-q", "-m", "foo")
        self.write(".claude/skills/foo/SKILL.md", "dirty\n")
        self.assertIn("stage していない変更", self.deny_reason(self.run_hook("git push")))
        self.git("add", "-A")
        self.assertIn("push に入らない stage 済み", self.deny_reason(self.run_hook("git push")))
        self.git("reset", "-q", "--hard")
        self.write(".claude/skills/foo/new.md", "new\n")  # 未追跡は「未追跡」の文（stage 済みの文にならない。設計 §3 の判定の順）
        reason = self.deny_reason(self.run_hook("git push"))
        self.assertIn("未追跡", reason)
        self.assertNotIn("stage 済み", reason)

    def test_N11b_push_destination_settings_keep_full_deny(self):
        branch = self.add_remote()
        self.stage_foo()
        self.git("commit", "-q", "-m", "foo")
        for key, value in (("remote.origin.pushurl", "file:///nowhere"), ("branch.%s.pushRemote" % branch, "origin"),
                           ("remote.pushDefault", "origin"), ("url.file:///x/.pushInsteadOf", "file:///y/")):
            with self.subTest(key=key):
                self.git("config", key, value)
                self.assertIn("送り先や送る ref を変える設定", self.deny_reason(self.run_hook("git push")))
                self.git("config", "--unset", key)
        self.allow_note(self.run_hook("git push"))  # 対照: 設定を戻すと通る

    def test_N11_push_config_and_ref_variants_keep_full_deny(self):
        branch = self.add_remote()
        self.stage_foo()
        self.git("commit", "-q", "-m", "foo")
        cases = (
            (("config", "remote.origin.push", "refs/heads/*:refs/heads/*"), ("config", "--unset", "remote.origin.push"), "git push"),
            (("config", "remote.origin.mirror", "true"), ("config", "--unset", "remote.origin.mirror"), "git push"),
            (("config", "push.default", "matching"), ("config", "--unset", "push.default"), "git push"),
            (("config", "push.followTags", "yes"), ("config", "--unset", "push.followTags"), "git push"),
            (None, None, "git push origin other"),
            (None, None, "git push nosuch"),
        )
        for setup, undo, cmd in cases:
            with self.subTest(setup=setup, cmd=cmd):
                if setup:
                    self.git(*setup)
                self.deny_reason(self.run_hook(cmd))
                if undo:
                    self.git(*undo)
        self.allow_note(self.run_hook("git push"))  # 対照: 設定を戻すと通る
        bare2 = os.path.join(self.tmp.name, "second.git")
        subprocess.run(["git", "init", "-q", "--bare", bare2], check=True, capture_output=True)
        self.git("remote", "add", "second", bare2)
        self.deny_reason(self.run_hook("git push"))  # remote が 2 つ
        self.git("remote", "remove", "second")
        self.git("checkout", "-q", "--detach")
        self.deny_reason(self.run_hook("git push"))  # detached HEAD
        self.git("checkout", "-q", branch)
        self.write(".claude/skills/_shared/anthropic-best-practices.json", '{"y": 1}\n')
        self.git("commit", "-q", "-am", "global")
        self.assertIn("全体に効く", self.deny_reason(self.run_hook("git push")))

    def test_N12_full_pass_stays_silent(self):
        self.set_full(0)
        self.stage_foo()
        self.assertEqual(self.run_hook("git commit -m 'x'"), "")

    def test_N13_powershell_is_never_narrowed(self):
        self.stage_foo()
        self.assertIn("Bash", self.deny_reason(self.run_hook("git commit -m 'x'", tool="PowerShell")))

    def test_N14_missing_module_or_head_or_bad_gate_output_denies(self):
        self.stage_foo()
        os.remove(os.path.join(self.root, SCRIPTS_REL, "skill_review_scope.py"))
        self.assertIn("評価不能", self.deny_reason(self.run_hook("git commit -m 'x'")))
        shutil.copy(os.path.join(REAL_SCRIPTS, "skill_review_scope.py"), os.path.join(self.root, SCRIPTS_REL, "skill_review_scope.py"))
        os.remove(os.path.join(self.hookdir, "skill_review_narrow.py"))
        self.assertIn("評価不能", self.deny_reason(self.run_hook("git commit -m 'x'")))
        shutil.copy(os.path.join(HERE, "skill_review_narrow.py"), os.path.join(self.hookdir, "skill_review_narrow.py"))
        self.set_full(1, bad=[])
        self.assertIn("skill 名が無い", self.deny_reason(self.run_hook("git commit -m 'x'")))

    def test_unusable_matcher_does_not_let_commit_or_push_through(self):
        """S5（CR-191）: 照合の部品が無い・壊れている・古い版の時も、commit・push を見落とさない。"""
        self.stage_foo()  # 古い版は、この commit に入る skill だけを見る機能を持つので、入る skill を不合格にする
        for name, body in unusable_parts().items():
            put_part(self.hookdir, body)
            if name != "古い版":  # 古い版には、送る道具の判定が残っている
                with self.subTest(name, cmd="送る道具"):
                    self.assertIn("送る道具の呼び出しかを評価できない",
                                  self.deny_reason(self.run_hook("python push_own_commits.py --from 'C:/x'")))
            for cmd, kind in (("git push", "git push"), ("git commit -m x", "git commit")):
                with self.subTest(name, cmd=cmd):
                    self.set_full(1, bad=["foo"])
                    out = self.run_hook(cmd)
                    self.assertIn(kind + " の前に", self.deny_reason(out))
                    for hidden in ("Traceback", os.path.basename(self.tmp.name)):
                        self.assertNotIn(hidden, out)
                    self.set_full(0)
                    self.assertEqual(self.run_hook(cmd), "")

    def test_N14b_no_head_denies(self):
        fresh = os.path.join(self.tmp.name, "fresh")
        os.makedirs(os.path.join(fresh, SCRIPTS_REL))
        shutil.copy(os.path.join(self.root, SCRIPTS_REL, "skill_review_gate.py"), os.path.join(fresh, SCRIPTS_REL, "skill_review_gate.py"))
        shutil.copy(os.path.join(REAL_SCRIPTS, "skill_review_scope.py"), os.path.join(fresh, SCRIPTS_REL, "skill_review_scope.py"))
        self.git("init", "-q", cwd=fresh)
        self.root = fresh
        self.set_full(1)
        self.write(".claude/skills/foo/SKILL.md", "x\n")
        self.git("add", "-A")
        self.deny_reason(self.run_hook("git commit -m 'x'"))

    def test_N15_git_failure_denies(self):
        self.stage_foo()
        with open(os.path.join(self.root, ".git", "index"), "wb") as f:
            f.write(b"broken index bytes")
        self.assertIn("評価不能（git", self.deny_reason(self.run_hook("git commit -m 'x'")))

    def test_N16_output_has_no_absolute_paths_or_command_text(self):
        self.stage_foo()
        outs = [self.run_hook("git commit -m 'x'"), self.run_hook("git commit -m x secret-token-xyz"),
                self.run_hook("git commit -m 'x'", cwd=os.path.join(self.root, ".claude"))]
        for out in outs:
            data = json.loads(out)
            text = data.get("systemMessage") or data["hookSpecificOutput"]["permissionDecisionReason"]
            self.assertNotIn("secret-token-xyz", text)
            for form in {self.root, os.path.realpath(self.root), self.tmp.name}:
                self.assertNotIn(form, text)
                self.assertNotIn(form.replace("\\", "/"), text)

    def test_N18_ignored_record_or_catalog_denies(self):
        self.stage_foo()
        with open(os.path.join(self.root, ".git", "info", "exclude"), "a", encoding="utf-8") as f:
            f.write("ignored.json\n__pycache__/\n")
        self.write(".claude/review-history/skill-review/foo/ignored.json", "{}\n")
        self.assertIn("無視する", self.deny_reason(self.run_hook("git commit -m 'x'")))
        os.remove(os.path.join(self.root, ".claude/review-history/skill-review/foo/ignored.json"))
        self.write(".claude/skills/_shared/anthropic-principles/ignored.json", "{}\n")
        self.assertIn("無視する", self.deny_reason(self.run_hook("git commit -m 'x'")))
        os.remove(os.path.join(self.root, ".claude/skills/_shared/anthropic-principles/ignored.json"))
        self.write(".claude/skills/foo/__pycache__/a.pyc", "x")  # gate の材料でない無視されたファイルは通す
        self.allow_note(self.run_hook("git commit -m 'x'"))

    def test_N19_skip_worktree_or_assume_unchanged_denies(self):
        self.stage_foo()
        for flag in ("--assume-unchanged", "--skip-worktree"):
            with self.subTest(flag=flag):
                self.git("update-index", flag, ".claude/skills/foo/SKILL.md")
                self.assertIn("印", self.deny_reason(self.run_hook("git commit -m 'x'")))
                self.git("update-index", flag.replace("--", "--no-"), ".claude/skills/foo/SKILL.md")


class NarrowRealGate(NarrowBase):
    """C: 本物の gate 一式を写した一時リポジトリでの受け入れ（N17）。"""

    def make_repo(self):
        sys.path.insert(0, os.path.join(REAL_SCRIPTS, "tests"))
        import helpers as hp  # review-skill の試験の fixture の部品（一時リポジトリだけを作る）
        self.hp = hp
        hp.make_repo(self.root, skills=("alpha",), git=False)
        os.makedirs(os.path.join(self.root, SCRIPTS_REL), exist_ok=True)
        for name in ("skill_review_gate.py", "skill_review_lib.py", "skill_review_source.py", "skill_review_scope.py"):
            shutil.copy(os.path.join(REAL_SCRIPTS, name), os.path.join(self.root, SCRIPTS_REL, name))
        cat_dir = os.path.join(self.root, ".claude", "skills", "_shared", "scripts")
        os.makedirs(cat_dir, exist_ok=True)
        shutil.copy(os.path.join(REPO, ".claude", "skills", "_shared", "scripts", "anthropic_catalog.py"), cat_dir)
        hp.pass_records(self.root)
        hp.git_init(self.root)
        hp.git_commit_all(self.root, "base")

    def test_N17_real_gate_reviewed_staged_skill_passes_while_other_unreviewed(self):
        hp = self.hp
        hp.write_skill(self.root, "other", {"SKILL.md": "---\nname: other\ndescription: 試験用\n---\n未レビュー\n"})
        hp.write_skill(self.root, "alpha", {"SKILL.md": "---\nname: alpha\ndescription: 試験用 skill\n---\n直した本文\n"})
        hp.write_record(self.root, "alpha")
        self.git("add", ".claude/skills/alpha", ".claude/review-history/skill-review/alpha")
        note = self.allow_note(self.run_hook("git commit -m 'x'", timeout_sec="120"))
        self.assertIn("alpha", note)
        self.assertIn("other", note)
        self.git("add", ".claude/skills/other")
        reason = self.deny_reason(self.run_hook("git commit -m 'x'", timeout_sec="120"))
        self.assertIn("PASS でない", reason)
        self.assertIn("other", reason)

    def test_commit_is_denied_even_when_the_edit_was_not_recorded(self):  # K1（CR-154。記録の hook が時間切れで落ちた形）
        hp = self.hp
        hp.write_skill(self.root, "other", {"SKILL.md": "---\nname: other\ndescription: 試験用\n---\n未レビュー\n"})
        self.git("add", ".claude/skills/other")
        self.write(".tmp/skill-review-gate/edits-s1/start.json", '{"started_at": 0}\n')
        reason = self.deny_reason(self.run_hook("git commit -m 'x'", timeout_sec="120", session="s1"))
        self.assertIn("PASS でない", reason)
        self.assertIn("other", reason)


    def test_unreviewed_skill_in_a_worktree_is_denied(self):
        wt = os.path.join(self.tmp.name, "wt")
        self.git("worktree", "add", "-q", "--detach", wt)
        self.hp.write_skill(wt, "other", {"SKILL.md": "---\nname: other\ndescription: 試験用\n---\n未レビュー\n"})
        self.git("add", ".claude/skills/other", cwd=wt)
        commands = (("git commit -m 'x'", wt), ("git -C '%s' commit -m 'x'" % wt.replace(os.sep, "/"), "ROOT"))
        for command, cwd in commands:
            self.assertIn("PASS でない: other", self.deny_reason(self.run_hook(command, cwd=cwd, timeout_sec="120")))
        self.git("rm", "-q", "--cached", ".claude/skills/other/SKILL.md", cwd=wt)  # 未レビューの skill は残るが、commit には入らない
        self.write(os.path.join(wt, "README.md"), "changed\n")
        self.git("add", "README.md", cwd=wt)
        for command, cwd in commands:
            self.assertIn("skill の変更が無い", self.allow_note(self.run_hook(command, cwd=cwd, timeout_sec="120")))


class CommitElsewhere(NarrowBase):
    """別の repo への git -C '<絶対パス>' commit は、この repo の skill が入らないので止めない（CR-91）。この repo に届く書き方・決められない書き方は今までどおり止める。"""

    def setUp(self):
        super().setUp()
        self.other = self.repo_at("other")

    def repo_at(self, name):
        path = os.path.join(self.tmp.name, name)
        os.makedirs(path)
        self.git("init", "-q", cwd=path)
        return path

    def fwd(self, *parts):
        return os.path.join(*parts).replace(os.sep, "/")

    def denied_by_form(self, out):
        """形か場所が当たらずに止まった（判定の途中の失敗で止まったのではない）。"""
        self.assertIn("当たらなかった理由", self.deny_reason(out))

    def test_commit_to_another_repo_passes_with_notice(self):
        other = self.fwd(self.other)
        cmds = ["git -C '%s' commit %s" % (other, rest) for rest in ("-m 'note-abc'", "-q -m 'note-abc' -m 'y'", "-am 'x'", "-m 'x' -- a.txt", "-m 'git push'")]
        cmds += ["'git' -C '%s' commit -m 'x'" % other, "git -C '%s' commit -m 'x'" % self.fwd(self.repo_at("別の場所"))]
        if os.name == "nt":  # Git Bash の書き方
            cmds.append("git -C '/%s%s' commit -m 'x'" % (other[0].lower(), other[2:]))
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                note = self.allow_note(self.run_hook(cmd))
                self.assertIn("別の repo への commit で、この repo の skill は入らない", note)
                self.assertNotIn(os.path.basename(self.tmp.name), note)
                self.assertNotIn("note-abc", note)

    def test_commit_to_another_repo_with_an_unquoted_path_passes(self):
        other = self.fwd(os.path.realpath(self.other))  # Windows の短い名前（RUNNER~1 など）を長い名前に直す
        if not re.fullmatch(r"[A-Za-z0-9._/:-]+", other):
            self.skipTest("一時ディレクトリのパスに、引用符なしで書けない字がある")
        self.assertIn("別の repo", self.allow_note(self.run_hook("git -C %s commit -m 'x'" % other)))

    def clone(self):
        path = os.path.join(self.tmp.name, "clone")
        self.git("clone", "-q", self.root, path)
        return path

    def test_commit_to_a_clone_is_treated_as_another_repo(self):  # 受け入れる限界（hook の先頭のコメント）
        self.assertIn("別の repo", self.allow_note(self.run_hook("git -C '%s' commit -m 'x'" % self.fwd(self.clone()))))

    def test_git_dir_in_the_environment_is_not_another_repo(self):
        cmd = "git -C '%s' commit -m 'x'" % self.fwd(self.other)
        self.denied_by_form(self.run_hook(cmd, env_extra={"GIT_DIR": self.fwd(self.root, ".git")}))

    def test_link_to_this_repo_is_not_another_repo(self):
        wt = os.path.join(self.tmp.name, "wt")
        self.git("worktree", "add", "-q", "--detach", wt)
        places = [self.root.upper()] if os.name == "nt" else []
        for target in (self.root, wt):
            link = target + "-link"
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", link, target], check=True, capture_output=True)
                self.addCleanup(lambda at=link: os.path.lexists(at) and os.rmdir(at))
            else:
                os.symlink(target, link)
            places.append(link)
        for place in places:
            with self.subTest(place=os.path.basename(place)):
                self.assertIn("skill の変更が無い", self.allow_note(self.run_hook("git -C '%s' commit -m 'x'" % self.fwd(place))))
        self.set_full(1, bad=["foo"])
        for tree in (self.root, wt):
            self.write(os.path.join(tree, ".claude/skills/foo/SKILL.md"), "changed\n")
            self.git("add", ".claude/skills/foo/SKILL.md", cwd=tree)
        for place in places:
            with self.subTest(place=os.path.basename(place), staged="foo"):
                self.assertIn("PASS でない: foo", self.deny_reason(self.run_hook("git -C '%s' commit -m 'x'" % self.fwd(place))))

    def test_commit_that_can_reach_this_repo_stays_denied(self):
        root, other = self.fwd(self.root), self.fwd(self.other)
        there = "git -C '%s' commit -m 'x'" % other
        for cmd in ("git -C . commit -m 'x'",
                    "git -C '%s' -C '%s' commit -m 'x'" % (other, root),
                    "git -C '%s' --git-dir='%s/.git' commit -m 'x'" % (other, root),
                    "git --git-dir='%s/.git' -C '%s' commit -m 'x'" % (root, other),
                    "GIT_DIR='%s/.git' %s" % (root, there),
                    there + " && git commit -m y", there + "; git -C . commit -m y"):
            with self.subTest(cmd=cmd):
                self.denied_by_form(self.run_hook(cmd))
        self.assertIn("PowerShell", self.deny_reason(self.run_hook(there, tool="PowerShell")))

    def test_commit_elsewhere_needs_a_decidable_place(self):
        base = self.fwd(self.tmp.name)
        os.makedirs(os.path.join(self.tmp.name, "plain"))
        self.git("init", "-q", "--bare", os.path.join(self.tmp.name, "bare"))
        for place in ("''", "'../other'", "'%s/none'" % base, "'%s/plain'" % base, "'%s/bare'" % base, '"$OTHER"'):
            with self.subTest(place=place):
                self.denied_by_form(self.run_hook("git -C %s commit -m 'x'" % place, start=self.root))  # ../other が hook から見える所で動かす

    def test_push_to_another_repo_is_unchanged(self):
        for place in (self.other, self.clone()):
            with self.subTest(place=os.path.basename(place)):
                self.denied_by_form(self.run_hook("git -C '%s' push" % self.fwd(place)))

    def test_full_check_result_still_decides_first(self):
        cmd = "git -C '%s' commit -m 'x'" % self.fwd(self.other)
        self.set_full(0)
        self.assertEqual(self.run_hook(cmd), "")
        self.set_full(3)
        self.assertIn("評価不能", self.allow_note(self.run_hook(cmd)))
        self.set_full(1, sleep=8)  # hook は別のプロセスなので、時計を差し替えられない
        self.assertIn("時間切れ", self.allow_note(self.run_hook(cmd, timeout_sec="4")))


class CommitWorktree(NarrowBase):
    """この repo の別の作業ツリーへの単独の commit は、その作業ツリーの状態で、入る skill だけを判定する（CR-91）。"""
    FOO = ".claude/skills/foo/SKILL.md"

    def setUp(self):
        super().setUp()
        self.wt = os.path.join(self.tmp.name, "wt")
        self.git("worktree", "add", "-q", "--detach", self.wt)
        self.at_wt = (("git commit -m 'x'", self.wt), ("git commit -m 'x'", os.path.join(self.wt, ".claude")),
                      (self.c(self.wt), "ROOT"), (self.c(self.wt, ".claude"), "ROOT"), (self.c(self.wt), None))
        self.ways = self.at_wt[0], self.at_wt[2]  # 場所の書き方の代表（cwd と -C）。全部の書き方は最初の試験が見る

    def c(self, *parts, rest="-m 'x'"):
        return "git -C '%s' commit %s" % (os.path.join(*parts).replace(os.sep, "/"), rest)

    def full(self, tree, code, bad=()):
        """tree を全件で検査した時の答えを決める。"""
        self.write(os.path.join(tree, "gate-exit.txt"), str(code))
        self.write(os.path.join(tree, "gate-bad.txt"), " ".join(bad))

    def stage(self, tree, rel, text="changed\n"):
        self.write(os.path.join(tree, rel), text)
        self.git("add", rel, cwd=tree)

    def judged(self, command, cwd="ROOT", **more):
        """(hook の出力, 全件で検査した木の名前の一覧)。"""
        before = len(self.gate_calls())
        out = self.run_hook(command, cwd=cwd, **more)
        return out, [os.path.basename(c.split("--repo-root=")[1].split(" --all")[0]) for c in self.gate_calls()[before:]]

    def test_unreviewed_skill_in_the_worktree_is_denied_while_the_root_passes(self):
        self.full(self.root, 0)
        self.full(self.wt, 1, ["foo"])
        self.stage(self.wt, self.FOO)
        for command, cwd in self.at_wt:
            with self.subTest(command=command[:8], cwd=cwd and os.path.basename(cwd)):
                out, trees = self.judged(command, cwd)
                self.assertIn("担当分の skill が PASS でない: foo", self.deny_reason(out))
                self.assertEqual(trees, ["wt"])

    def test_index_must_match_the_reviewed_content_even_when_all_pass(self):
        self.full(self.root, 0)
        self.full(self.wt, 0)
        catalog = ".claude/skills/_shared/anthropic-best-practices.json"
        self.stage(self.wt, catalog, "{ }\n")
        self.write(os.path.join(self.wt, catalog), "{  }\n")
        for command, cwd in self.ways:
            with self.subTest("skill が入らない", command=command[:8], cwd=cwd and os.path.basename(cwd)):
                self.assertEqual(self.run_hook(command, cwd=cwd), "")
        self.git("checkout", "-q", "HEAD", "--", catalog, cwd=self.wt)
        self.stage(self.wt, self.FOO)
        said = [(command.replace("'x'", "'git push'"), cwd) for command, cwd in self.ways]
        for command, cwd in self.ways + tuple(said):  # 入る skill の中身が、検査した中身と同じ
            with self.subTest("同じ中身", command=command[-16:], cwd=cwd and os.path.basename(cwd)):
                self.assertEqual(self.run_hook(command, cwd=cwd), "")
        self.write(os.path.join(self.wt, self.FOO), "reviewed\n")
        for rel in (None, catalog):
            if rel:
                self.stage(self.wt, rel, "{ }\n")
            for command, cwd in self.ways:
                with self.subTest("違う中身", rel=rel, command=command[:8], cwd=cwd and os.path.basename(cwd)):
                    reason = self.deny_reason(self.run_hook(command, cwd=cwd))
                    self.assertIn("stage していない変更がある: foo", reason)
                    self.assertIn("git add し直す", reason)
                    self.assertNotIn("未レビューまたは要再レビュー", reason)

    def test_failure_after_all_pass_passes_with_notice(self):
        self.full(self.root, 0)
        self.full(self.wt, 0)
        self.stage(self.wt, self.FOO)
        index = os.path.join(self.git("rev-parse", "--absolute-git-dir", cwd=self.wt).stdout.decode().strip(), "index")
        scope = os.path.join(self.wt, SCRIPTS_REL, "skill_review_scope.py")
        for broken, body in ((scope, None), (scope, "def (\n"), (index, "broken index bytes")):
            with open(broken, "rb") as f:
                kept = f.read()
            os.remove(broken)
            if body:
                self.write(broken, body)
            for command, cwd in self.ways:
                with self.subTest(broken=os.path.basename(broken), body=body, command=command[:8], cwd=cwd and os.path.basename(cwd)):
                    self.assertIn("stage した中身を確かめられない", self.allow_note(self.run_hook(command, cwd=cwd)))
            with open(broken, "wb") as f:
                f.write(kept)

    def test_worktree_without_the_scope_part_is_denied_when_unreviewed(self):
        self.full(self.root, 1, ["slide-x"])
        self.full(self.wt, 1, ["slide-x"])
        self.stage(self.wt, "README.md")
        os.remove(os.path.join(self.wt, SCRIPTS_REL, "skill_review_scope.py"))
        for command, cwd in self.ways:
            with self.subTest(command=command[:8], cwd=cwd and os.path.basename(cwd)):
                self.assertIn("skill_review_scope.py が無い", self.deny_reason(self.run_hook(command, cwd=cwd)))

    def test_worktree_output_has_no_absolute_paths(self):
        self.full(self.root, 1, ["slide-x"])
        self.stage(self.wt, self.FOO)
        outs = [(self.run_hook("git -C ../wt commit -m 'note-abc'", start=self.root), "-C が絶対パスでない")]
        for code, bad, said in ((1, ["slide-x"], "入る skill（foo）"), (1, ["foo"], "PASS でない: foo"), (0, [], "検査した中身と違います")):
            self.full(self.wt, code, bad)
            if code == 0:
                self.write(os.path.join(self.wt, self.FOO), "reviewed\n")
            outs += [(self.run_hook(command.replace("'x'", "'note-abc'"), cwd=cwd), said) for command, cwd in self.ways]
        for out, said in outs:
            text = json.loads(out)
            text = text.get("systemMessage") or text["hookSpecificOutput"]["permissionDecisionReason"]
            with self.subTest(said=said):
                self.assertIn(said, text)  # 確かめる文が出ている
                for hidden in (os.path.basename(self.tmp.name), "note-abc"):
                    self.assertNotIn(hidden, text)

    def test_moved_skill_and_record_are_part_of_the_commit(self):
        self.full(self.root, 0)
        self.full(self.wt, 0)
        record = ".claude/review-history/skill-review/slide-x/a.json"
        self.stage(self.wt, record, "{}\n")
        self.write(os.path.join(self.wt, record), "{ }\n")
        self.assertIn("stage していない変更がある: slide-x", self.deny_reason(self.run_hook(self.c(self.wt))))
        self.git("rm", "-q", "-f", "--cached", record, cwd=self.wt)
        os.remove(os.path.join(self.wt, record))
        os.makedirs(os.path.join(self.wt, ".claude", "skills", "bar"))
        self.git("mv", self.FOO, ".claude/skills/bar/SKILL.md", cwd=self.wt)
        self.assertEqual(self.run_hook(self.c(self.wt)), "")
        self.write(os.path.join(self.wt, self.FOO), "base\n")  # 移動元の foo に、commit に入らない file が残る
        self.assertIn("未追跡のファイルがある: foo", self.deny_reason(self.run_hook(self.c(self.wt))))

    def test_same_tree_with_all_pass_stays_silent(self):  # 今からある限界（hook の先頭のコメント）
        self.full(self.root, 0)
        self.stage(self.root, self.FOO)
        self.write(os.path.join(self.root, self.FOO), "reviewed\n")
        for command in ("git commit -m 'x'", self.c(self.root)):
            self.assertEqual(self.run_hook(command), "")

    def test_message_with_another_command_is_still_one_commit(self):
        self.full(self.root, 0)
        self.full(self.wt, 1, ["foo"])
        for command, cwd in self.ways:
            with self.subTest(command=command[:8], cwd=cwd and os.path.basename(cwd)):
                out, trees = self.judged(command.replace("'x'", "'git push'"), cwd)
                self.assertIn("1 つでない", self.deny_reason(out))
                self.assertEqual(trees, ["wt"])

    def test_part_without_commit_root_keeps_the_root(self):
        self.full(self.root, 0)
        self.full(self.wt, 1, ["foo"])
        with open(os.path.join(HERE, "skill_review_narrow.py"), encoding="utf-8") as f:
            put_part(self.hookdir, f.read().replace("def commit_root(", "def _removed("))
        for command, cwd in self.ways:
            self.assertEqual(self.judged(command, cwd), ("", ["repo"]))

    def test_unrelated_unreviewed_skill_in_the_root_does_not_stop_the_worktree(self):
        self.full(self.root, 1, ["slide-x"])
        self.stage(self.wt, "README.md")
        for code, rel, note in ((0, None, None), (1, None, "skill の変更が無い"), (1, self.FOO, "入る skill（foo）")):
            self.full(self.wt, code, ["slide-x"])
            if rel:
                self.stage(self.wt, rel)
            for command, cwd in self.ways:
                with self.subTest(note=note, command=command[:8], cwd=cwd and os.path.basename(cwd)):
                    out, trees = self.judged(command, cwd)
                    self.assertIn(note, self.allow_note(out)) if note else self.assertEqual(out, "")
                    self.assertEqual(trees, ["wt"])

    def test_worktree_uses_its_own_index(self):
        for tree in (self.root, self.wt):
            self.full(tree, 1, ["foo"])
        self.stage(self.root, self.FOO)
        self.stage(self.wt, "README.md")
        for command, cwd in self.ways:
            with self.subTest(command=command[:8], cwd=cwd and os.path.basename(cwd)):
                self.assertIn("skill の変更が無い", self.allow_note(self.run_hook(command, cwd=cwd)))
        self.assertIn("PASS でない: foo", self.deny_reason(self.run_hook("git commit -m 'x'")))

    def test_worktree_material_must_match_the_index(self):
        for tree in (self.root, self.wt):
            self.full(tree, 1, ["slide-x"])
        self.stage(self.wt, self.FOO)
        self.write(os.path.join(self.wt, self.FOO), "changed again\n")
        for command, cwd in self.ways:
            with self.subTest(command=command[:8], cwd=cwd and os.path.basename(cwd)):
                self.assertIn("stage していない変更", self.deny_reason(self.run_hook(command, cwd=cwd)))

    def test_same_tree_by_absolute_path_is_judged_like_cwd(self):
        self.full(self.root, 1, ["foo"])
        self.stage(self.root, "README.md")
        commands = self.c(self.root), self.c(self.root, ".claude")
        for command in commands:
            self.assertIn("skill の変更が無い", self.allow_note(self.run_hook(command)))
        self.stage(self.root, self.FOO)
        for command in commands:
            self.assertIn("PASS でない: foo", self.deny_reason(self.run_hook(command)))

    def test_undecidable_forms_keep_the_full_check_of_the_root(self):
        self.stage(self.wt, self.FOO)
        root, wt = (p.replace(os.sep, "/") for p in (self.root, self.wt))
        cases = [(command, "Bash", None, "ROOT") for command in (
            self.c(self.wt, rest="-am 'x'"), self.c(self.wt, rest="-m 'x' -- README.md"), "git add -A && " + self.c(self.wt),
            "git -C '%s' -C '%s' commit -m 'x'" % (root, wt), "git --git-dir='%s/.git' commit -m 'x'" % wt,
            "git -C ../wt commit -m 'x'", "git -C . commit -m 'x'", "git -C '%s' push" % wt)]
        cases += [(self.c(self.wt), "PowerShell", None, "ROOT"), ("git commit -m 'x'", "PowerShell", None, self.wt), ("git push", "Bash", None, self.wt),
                  ("git -C . commit -m 'x'", "Bash", None, self.wt)]
        cases += [(self.c(self.wt), "Bash", {name: root + tail}, "ROOT")
                  for name, tail in (("GIT_DIR", "/.git"), ("GIT_WORK_TREE", ""), ("GIT_COMMON_DIR", "/.git"))]
        for code, other in ((1, 0), (0, 1)):  # wt の答えは逆にして、どちらの木で決まったかを見分ける
            self.full(self.root, code, ["slide-x"])
            self.full(self.wt, other, ["foo"])
            for command, tool, env, cwd in cases:
                with self.subTest(root=code, command=command.replace(self.tmp.name.replace(os.sep, "/"), "~"), tool=tool, env=env and sorted(env)):
                    out, trees = self.judged(command, cwd, tool=tool, env_extra=env, start=self.root)
                    self.deny_reason(out) if code else self.assertEqual(out, "")
                    self.assertEqual(trees, ["repo"])

    def test_worktree_unevaluable_full_check_passes_with_notice(self):
        self.full(self.root, 0)
        self.full(self.wt, 3)
        for command, cwd in self.ways:
            with self.subTest(command=command[:8], cwd=cwd and os.path.basename(cwd)):
                self.assertIn("評価不能", self.allow_note(self.run_hook(command, cwd=cwd)))

    def test_relative_place_says_to_use_an_absolute_path(self):
        for place in (".", "../wt", "'%s/none'" % self.tmp.name.replace(os.sep, "/")):
            with self.subTest(place=place):
                reason = self.deny_reason(self.run_hook("git -C %s commit -m 'x'" % place, start=self.root))
                self.assertIn("当たらなかった理由: -C が絶対パスでない", reason)
                self.assertIn("絶対パス（Windows は C:/ から）を単一引用符で書けば", reason)

    # ---- commit の文に、送る道具の名前がある時（CR-206）
    CALL = "python C:/work/push_own_commits.py --from C:/work"
    NAMING = ("-q -m 'fix: push_own_commits.py の --from を直す'", "-m 'python push_own_commits.py の使い方'", '-m "%s"' % CALL)

    def guided(self, command, **more):
        """道具の起動とみなして止まった（ほかの理由で止まったのではない）。"""
        self.assertIn("送る道具は、Bash のツールで単独に", self.deny_reason(self.run_hook(command, **more)))

    def test_commit_message_naming_the_tool_is_judged_as_a_commit(self):
        """文に道具の名前がある git -C '<場所>' commit は、名前の無い同じ commit と同じ答えになる。"""
        other = os.path.join(self.tmp.name, "other")
        os.makedirs(other)
        self.git("init", "-q", cwd=other)
        self.stage(self.wt, self.FOO)
        self.full(self.root, 0)
        self.full(self.wt, 0)
        for rest in self.NAMING:
            with self.subTest("全部 PASS", rest=rest):
                self.assertEqual(self.judged(self.c(self.wt, rest=rest)), ("", ["wt"]))
        bare = os.path.realpath(self.wt).replace(os.sep, "/")  # Windows の短い名前（RUNNER~1 など）を長い名前に直す
        if re.fullmatch(r"[A-Za-z0-9._/:-]+", bare):  # 一時ディレクトリのパスに、引用符なしで書けない字がある環境では見ない
            with self.subTest("引用符なしの場所"):
                self.assertEqual(self.judged("git -C %s commit %s" % (bare, self.NAMING[0])), ("", ["wt"]))
        self.full(self.wt, 1, ["foo"])
        for rest in self.NAMING:
            with self.subTest("未レビューが入る", rest=rest):
                out, trees = self.judged(self.c(self.wt, rest=rest))
                self.assertIn("担当分の skill が PASS でない: foo", self.deny_reason(out))
                self.assertEqual(trees, ["wt"])
        self.full(self.root, 1, ["foo"])
        for rest in self.NAMING:
            with self.subTest("別の repo", rest=rest):
                self.assertIn("別の repo への commit", self.allow_note(self.run_hook(self.c(other, rest=rest))))

    def test_real_tool_calls_next_to_a_commit_stay_denied(self):
        """本物の起動・決められない書き方・PowerShell は、今までどおり道具の起動として止まる。"""
        self.full(self.root, 0)
        self.full(self.wt, 0)
        there, named = self.c(self.wt), self.c(self.wt, rest=self.NAMING[0])
        base = self.tmp.name.replace(os.sep, "/")
        for command in (there + " && " + self.CALL, there + "; " + self.CALL, there + "\n" + self.CALL, self.CALL + " && " + there,
                        self.c(self.wt, rest='-m "$(%s)"' % self.CALL), self.c(self.wt, rest='-m "`%s`"' % self.CALL),
                        "git -c alias.x='!%s' -C '%s' commit -m 'x'" % (self.CALL, base),
                        self.c(self.wt, rest="--amend " + self.NAMING[0]), named + " -- README.md",
                        "git -C '%s/a b'/c commit %s" % (base, self.NAMING[0]),      # この 2 つは、commit を見つける式に当たらない。
                        "git '-C' '%s/a b' commit %s" % (base, self.NAMING[0])):     # 起動でないとすると、何も検査せずに通る
            with self.subTest(command=command.replace(base, "~")):
                self.guided(command)
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR"):  # 場所が、書いた場所と違いうる
            with self.subTest(env=name):
                self.guided(named, env_extra={name: base + "/repo/.git"}, start=self.root)
        for command in (named, self.c(self.wt, rest='-m "a\u201d; %s; echo \u201cb"' % self.CALL)):  # PowerShell は曲がった引用符でも文が閉じる
            with self.subTest("PowerShell", command=command.replace(base, "~")):
                self.guided(command, tool="PowerShell")

    def test_part_and_hook_of_different_versions_stay_denied(self):
        """hook と部品の片方だけが新しい時も、通る側に倒れない。"""
        import skill_review_narrow
        named = self.c(self.wt, rest=self.NAMING[0])
        self.assertTrue(skill_review_narrow.tool_called(named))  # 前の hook は、引数を 1 つだけ渡す
        with open(os.path.join(HERE, "skill_review_narrow.py"), encoding="utf-8") as f:
            put_part(self.hookdir, re.sub(r"def tool_called\(.*\):", "def tool_called(command):", f.read()))
        self.assertIn("送る道具の呼び出しかを評価できない", self.deny_reason(self.run_hook(named)))


class PushTool(NarrowBase):
    """送る道具（parallel-push-queue の push_own_commits.py）の呼び出しを push として見る（CR-173）。"""
    TOOL = "python C:/work/.claude/skills/parallel-push-queue/scripts/push_own_commits.py"

    def setUp(self):
        super().setUp()
        self.branch = self.add_remote()
        self.git("remote", "set-head", "origin", self.branch)

    def add_remote(self, name="origin"):
        return Narrow.add_remote(self, name)

    def call(self, *args, src=None):
        return "%s --from '%s' --session x%s" % (self.TOOL, (src or self.root).replace(os.sep, "/"), "".join(" " + a for a in args))

    def change(self, rel, cwd=None):
        """rel を変えて commit し、その sha を返す。"""
        base = cwd or self.root
        self.write(os.path.join(base, rel), "changed\n")
        self.git("add", rel, cwd=base)
        self.git("commit", "-q", "-m", "x", cwd=base)
        return self.git("rev-parse", "HEAD", cwd=base).stdout.decode().strip()

    def worktree(self):
        wt = os.path.join(self.tmp.name, "wt")
        self.git("worktree", "add", "-q", "--detach", wt)
        return wt

    def assert_guided(self, command, tool="Bash"):
        reason = self.deny_reason(self.run_hook(command, tool=tool))
        self.assertIn("絶対パス", reason)
        self.assertIn("単独", reason)

    def test_skill_review_gate_fires_on_push_own_commits(self):
        self.set_full(1, bad=["foo"])
        self.change(".claude/skills/foo/SKILL.md")
        self.assertIn("担当分の skill が PASS でない: foo", self.deny_reason(self.run_hook(self.call())))
        self.assertIn("担当分の skill が PASS でない: foo", self.deny_reason(self.run_hook("git push")))  # git push と同じ判定
        self.set_full(0)
        self.assertEqual(self.run_hook(self.call()), "")

    def test_skill_review_gate_ignores_mentions_of_the_tool(self):
        self.set_full(1, bad=["foo"])
        for cmd in ("cat .claude/skills/parallel-push-queue/scripts/push_own_commits.py", "git add -- a/push_own_commits.py",
                    "python a/test_push_own_commits.py"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.run_hook(cmd), "")

    def test_tool_place_past_deadline_denies(self):  # K2（CR-154。場所を決められないまま通さない。期限は、必ず過ぎている長さ）
        self.set_full(0)
        self.assertEqual(self.run_hook(self.call()), "")  # 期限の中なら通る（対の確認）
        self.assertIn("送る道具の範囲は評価不能", self.deny_reason(self.run_hook(self.call(), timeout_sec="0.001")))

    def test_skill_review_gate_uses_from_worktree(self):
        self.set_full(1, bad=["foo"])
        wt = self.worktree()
        shutil.copy(os.path.join(self.root, "gate-exit.txt"), wt)
        shutil.copy(os.path.join(self.root, "gate-bad.txt"), wt)
        self.change(".claude/skills/foo/SKILL.md", cwd=wt)          # 未レビューの skill は wt（detached）の範囲だけにある
        self.assertIn("PASS でない: foo", self.deny_reason(self.run_hook(self.call(src=wt))))
        self.assertIn("skill の変更が無い", self.allow_note(self.run_hook(self.call())))
        self.assert_guided(self.call(src=os.path.join(self.tmp.name, "no-such-dir")))
        other = os.path.join(self.tmp.name, "other")
        os.makedirs(other)
        self.git("init", "-q", cwd=other)
        self.assertEqual(self.run_hook(self.call(src=other)), "")   # 別の repo は、この検査の対象外

    def test_skill_review_gate_relative_or_compound_from_denied(self):
        self.set_full(0)                                              # 全件が PASS でも、場所が決まらなければ止める
        tail = self.call()[len(self.TOOL):]
        for cmd in (self.TOOL + " --from . --session x", "cd x && " + self.call(), self.call() + "; ls", self.call() + " | cat",
                    self.TOOL + ' --from "$ROOT"', self.TOOL + " --session x", self.call() + " --from C:/x", self.call("--zzz"),
                    "python -X utf8 C:/work/push_own_commits.py --from .", "C:/work/push_own_commits.py --from .",
                    "python C:/work/PUSH_OWN_COMMITS.PY --from .",
                    "T=C:/work/push_own_commits.py; python $T" + tail):
            with self.subTest(cmd=cmd[:120]):
                self.assert_guided(cmd)
        self.assert_guided(self.call(), tool="PowerShell")

    def test_skill_review_gate_narrows_to_sha(self):
        self.set_full(1, bad=["foo"])
        self.change(".claude/skills/foo/SKILL.md")
        mine = self.change(".claude/skills/slide-x/SKILL.md")
        note = self.allow_note(self.run_hook(self.call("--sha", mine)))
        self.assertIn("slide-x", note)
        self.set_full(1, bad=["foo", "slide-x"])
        self.assertIn("PASS でない: slide-x", self.deny_reason(self.run_hook(self.call("--sha", mine))))
        self.assertIn("評価不能", self.deny_reason(self.run_hook(self.call("--sha", "f" * 40))))

    def test_accept_args_pass_skill_review_gate(self):
        self.set_full(1, bad=["foo"])
        foo = self.change(".claude/skills/foo/SKILL.md")
        mine = self.change(".claude/skills/slide-x/SKILL.md")
        extra = "--accept-unscanned %s %s --accept-sensitive %s --accept-reason '差分を読んで、見本と確かめた'" % ("a" * 40, "b" * 40, foo)
        for args in ("--sha %s %s" % (mine, extra), "%s --sha %s" % (extra, mine)):
            with self.subTest(args=args[:20]):
                self.assertIn("slide-x", self.allow_note(self.run_hook(self.call(args))))
        self.assertIn("PASS でない: foo", self.deny_reason(self.run_hook(self.call("--sha", foo, extra))))


if __name__ == "__main__":
    unittest.main()
