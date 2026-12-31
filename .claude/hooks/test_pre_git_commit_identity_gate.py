"""pre-git-commit-identity-gate.sh と commit_identity.py（会社のアドレスの commit を止める PreToolUse の hook）の試験。

U は commit_identity.py の関数を直接呼ぶ単体、T は入口の sh に PreToolUse の入力 JSON を渡す結合の試験。
結合の試験は一時ディレクトリに repo と設定を作り、端末の git の設定から切り離す。会社のドメインの代わりに予約ドメイン
corp.example を使い、実在の名前を書かない。
要る物: git 2.32 以上（GIT_CONFIG_GLOBAL）、bash。課題は compliance-status.json の CR-168 と CR-199。
N は CR-199（通す書き方を、対象の正式な手順まで広げる）の試験。「守り」と書いた物は、広げる前の版でも通る
（止め続けることか、変えないことを固定する。効くことは、本体をわざと壊して確かめる）。
実行: python .claude/hooks/test_pre_git_commit_identity_gate.py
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
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ENTRY = "pre-git-commit-identity-gate.sh"
# 部品は、この file と同じ場所か隣の scripts/ にある。ルートは、この file から上へたどって最初の .claude の親
HOOKS = HERE if (HERE / ENTRY).exists() else HERE.parent / "scripts"
REPO = next(p.parent for p in HERE.parents if p.name == ".claude")
CORP = "a@corp.example"
ME = "me@personal.example"
NAME = "Namae Taro"
OK = "git commit -m 'x'"
CONFIG = '{"blocked_domains": ["other.example", "corp.example"]}'  # 当たるのは 2 つ目
WEAKEN = "設定と hook の登録を弱めるのは人だけ"
BOTH = "作者と committer"
SHA = "0123456789abcdef0123456789abcdef01234567"


def head_check(sha=SHA):
    return "test \"$(git rev-parse HEAD)\" = '" + sha + "' && "


# 対象の正式な手順の書き方のうち、CR-199 で新しく通す物（前から通る -m だけの形は T01・T04 が見る）
OFFICIAL = (
    "git commit -m 'x' -- a.md b.md", "git commit -q -m 'x' -- a.md", "git commit -- a.md",
    "git commit -F m.txt", "git commit -F m.txt -- a.md", "git commit -s -m 'x'", "git commit --no-verify -m 'x'",
    "git commit -n -m 'x'", "git commit --signoff -m 'x'", "git commit --file m.txt", "git commit --file=m.txt",
    "X_GATE_ALLOW_REVERT=1 git commit -m 'x'", "X_GATE_ALLOW_UNTRACK=1 git commit -m 'x'",
    "X_SENSITIVE_GATE=skip git commit -m 'x'",
    head_check() + "GIT_INDEX_FILE=C:/w/idx git commit -F 'C:/w/m.txt'",
)
# 別の repo に打つ形。{} に repo の完全パスが入る
OFFICIAL_ELSEWHERE = ("git -C '{}' commit -m 'x' -- a.md", "git -C '{}' commit -s -m 'x'",
                      "X_GATE_A=1 git -C '{}' commit -m 'x'", head_check() + "git -C '{}' commit -m 'x'")
# 守り: 前から通る長い綴り（plain_git も通すので、N07 には入れない）
LONG_FORMS = ("git commit --quiet -m 'x'", "git commit --message 'x'", "git commit --message='x'")


def find_bash():
    for cand in ("C:/Program Files/Git/bin/bash.exe", "C:/Program Files (x86)/Git/bin/bash.exe"):
        if os.path.exists(cand):
            return os.path.normpath(cand)
    return shutil.which("bash") or "bash"


BASH = find_bash()


def core():
    """本体。まだ無い時は、読み込みの時でなく各試験を失敗にする。"""
    if str(HOOKS) not in sys.path:
        sys.path.insert(0, str(HOOKS))
    import commit_identity
    return commit_identity


class TestUnit(unittest.TestCase):
    def test_u01_case_subdomain_space_and_at_are_normalized(self):
        """大文字・下位のドメイン・前後の空白・先頭の @ をそろえて会社のドメインとみなす"""
        c = core()
        domains = c.parse_config(b'{"blocked_domains": [" @Corp.Example "]}')
        for ident in ("N <A@CORP.EXAMPLE> 1 +0900", "N <a@mail.corp.example> 1 +0900", "N <x@y@corp.example> 1 +0900"):
            with self.subTest(ident):
                self.assertTrue(c.is_blocked(ident, domains))

    def test_u02_lookalike_domains_do_not_match(self):
        """似た名前の別のドメインは会社のドメインとみなさない"""
        c = core()
        for ident in ("N <a@notcorp.example> 1 +0900", "N <a@corp.example.test> 1 +0900",
                      "N <corp.example@personal.example> 1 +0900", "x <x@corp.example> <me@personal.example> 1 +0900"):
            with self.subTest(ident):
                self.assertFalse(c.is_blocked(ident, ["corp.example"]))

    def test_u03_wrong_config_shape_is_an_error(self):
        """設定の形が決まりと違えば誤りにする"""
        c = core()
        bad = [b"[]", b"{}", b'{"blocked_domains": "corp.example"}', b'{"blocked_domains": ["corp.example"], "note": "\xff"}']
        for values in ([], [""], ["@"], [1], ["a@corp.example"], ["https://corp.example"], ["corp .example"], ["corp"],
                       ["corp.example", "a@corp.example"]):
            bad.append(json.dumps({"blocked_domains": values}).encode())
        self.assertEqual(len(bad), 13)
        for data in bad:
            with self.subTest(data):
                self.assertRaises(ValueError, c.parse_config, data)

    def test_u04_only_drive_form_is_translated_on_windows(self):
        """Windows では /c/ の形だけを直し、ほかの / で始まるパスは決められないとする"""
        c = core()
        for path, want in (("/c/a", "c:/a"), ("/D", "D:/"), ("C:/a", "C:/a"), ("sub", "sub"), ("/tmp/a", None), ("//srv/a", None)):
            with self.subTest(path):
                self.assertEqual(c.native_path(path, windows=True), want)
        self.assertEqual(c.native_path("/tmp/a", windows=False), "/tmp/a")

    def test_u05_lines_after_an_option_are_searched(self):
        """git の次がオプションなら、後ろの行の commit まで見て対象とする"""
        c = core()
        for cmd in ("git -C 'a\nb' commit -m x", "cd x && git --git-dir='a\nb' commit", 'git -c "a\\"\nb" commit',
                    "git -C \\\n'a\nb' commit", "C:\\bin\\git.exe -C 'a\nb' commit", "git `\ncommit -m x",
                    "git -C a status\necho commit", "git -C a status\necho commit\ngit -C b status"):
            with self.subTest(cmd):
                self.assertTrue(c.mentions_commit(cmd))
        for cmd in ("git status\necho commit", "git tag -m 'a\ncommit'", "git -C a status\necho done",
                    "git -C a log -- x/commit.md"):
            with self.subTest(cmd):
                self.assertFalse(c.mentions_commit(cmd))

    def test_u06_address_without_at_and_without_brackets(self):
        """@ の無いアドレスは全体をドメインとして比べ、<…> が無ければ評価できないとする"""
        c = core()
        self.assertTrue(c.is_blocked("N <corp.example> 1 +0900", ["corp.example"]))
        self.assertFalse(c.is_blocked("N <host> 1 +0900", ["corp.example"]))
        self.assertRaises(ValueError, c.is_blocked, "N 1 +0900", ["corp.example"])

    def test_u07_repeated_git_words_do_not_slow_the_search(self):
        """git の語が何千回も並んでも、照合の時間が長さの 2 乗で延びない。CPU の時間で測る（実時間は負荷で延びる）"""
        c = core()
        for cmd in ("git - " * 15000, "git -a\n" * 15000 + "commits", "git -c x-commit " * 8000):
            with self.subTest(cmd[:9]):
                t = time.process_time()
                self.assertFalse(c.mentions_commit(cmd))
                self.assertLess(time.process_time() - t, 2.0)
        self.assertTrue(c.mentions_commit("git - " * 15000 + "\ncommit"))

    def test_shared_plain_git_is_not_widened(self):
        """N07 守り: ほかの hook と共用の plain_git は、新しく通す書き方を commit と読まない"""
        core()
        import skill_review_narrow
        for cmd in OFFICIAL + tuple(c.format("C:/r") for c in OFFICIAL_ELSEWHERE):
            with self.subTest(cmd):
                self.assertIsNone(skill_review_narrow.plain_git(cmd)[0])


class TestGate(unittest.TestCase):
    def setUp(self):
        self.top = Path(os.path.realpath(tempfile.mkdtemp(prefix="cid-")))
        from test_skill_review_narrow import rmtree_force
        self.addCleanup(rmtree_force, self.top)
        (self.top / "empty.cfg").write_text("", encoding="utf-8")
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("GIT_", "COMMIT_IDENTITY_")) and k != "EMAIL"}
        self.root = self.top / "root"
        self.env.update(GIT_CONFIG_GLOBAL=str(self.top / "empty.cfg"), GIT_CONFIG_NOSYSTEM="1",
                        GIT_CEILING_DIRECTORIES=str(self.top), CLAUDE_PROJECT_DIR=str(self.root))
        (self.root / ".claude").mkdir(parents=True)
        self.config = self.root / ".claude" / "commit-identity.local.json"
        self.config.write_text(CONFIG, encoding="utf-8")

    # ---- 道具
    def git(self, cwd, *args):
        subprocess.run(["git", *args], cwd=str(cwd), env=self.env, check=True, capture_output=True)

    def repo(self, name, email):
        path = self.top / name
        path.mkdir()
        self.git(path, "init", "-q")
        self.git(path, "config", "user.name", NAME)
        self.git(path, "config", "user.useConfigOnly", "true")
        if email:
            self.git(path, "config", "user.email", email)
        return path

    def raw(self, stdin, env=None, hook=None, drop=()):
        e = dict(self.env, **(env or {}))
        for k in drop:
            e.pop(k, None)
        p = subprocess.run([BASH, str(hook or HOOKS / ENTRY)], input=stdin.encode("utf-8"), capture_output=True,
                           env=e, cwd=str(self.top))
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        self.assertTrue(p.stdout.isascii(), "出力の JSON は ASCII だけ")
        return p.stdout.decode("ascii").strip()

    def run_hook(self, command, cwd, tool="Bash", ascii_input=True, **kw):
        ev = {"tool_name": tool, "tool_input": {"command": command}}
        if cwd is not None:
            ev["cwd"] = str(cwd) if isinstance(cwd, Path) else cwd
        return self.raw(json.dumps(ev, ensure_ascii=ascii_input), **kw)

    def stopped(self, out, *parts):
        """止めたことと、共通の文・渡した文が理由にあることを確かめ、理由を返す。"""
        self.assertTrue(out, "止めるはずが無音で通った")
        got = json.loads(out).get("hookSpecificOutput", {})
        self.assertEqual((got.get("hookEventName"), got.get("permissionDecision")), ("PreToolUse", "deny"), out)
        reason = got["permissionDecisionReason"]
        for part in (WEAKEN, *parts):
            self.assertIn(part, reason)
        return reason

    def told(self, out):
        self.assertTrue(out, "知らせるはずが無音だった")
        got = json.loads(out)
        self.assertEqual(list(got), ["systemMessage"])
        for part in ("commit-identity.local.json", "確かめていない"):
            self.assertIn(part, got["systemMessage"])

    def fake_git(self, repo, **scripts):
        """COMMIT_IDENTITY_GIT を python にすると、git の副コマンドの名前の script が cwd から動く。"""
        for name, body in scripts.items():
            (repo / name.replace("_", "-")).write_text(body, encoding="utf-8")
        return {"COMMIT_IDENTITY_GIT": sys.executable}

    def silent(self, out):
        self.assertEqual(out, "")

    # ---- 照合
    def test_t01_both_corporate_is_stopped(self):
        """作者も committer も会社のドメインなら止める"""
        self.stopped(self.run_hook(OK, self.repo("r", CORP)), BOTH, "KH-0025", "git config user.email")

    def test_t02_author_only(self):
        """作者だけが会社のドメインなら止める"""
        why = self.stopped(self.run_hook(OK, self.repo("r", ME), env={"GIT_AUTHOR_EMAIL": CORP}), "当たったのは作者。")
        self.assertNotIn(BOTH, why)

    def test_t03_committer_only(self):
        """committer だけが会社のドメインなら止める"""
        why = self.stopped(self.run_hook(OK, self.repo("r", ME), env={"GIT_COMMITTER_EMAIL": CORP}), "当たったのは committer。")
        self.assertNotIn(BOTH, why)

    def test_t04_personal_is_silent(self):
        """個人用のアドレスなら何も出さずに通す"""
        r = self.repo("r", ME)
        for cmd in (OK, "git commit -q -m 'x'", "git commit -m 'x' -m 'y'"):
            with self.subTest(cmd):
                self.silent(self.run_hook(cmd, r))

    # ---- 設定
    def test_t05_no_config_only_tells(self):
        """設定が無ければ止めずに知らせる"""
        self.config.unlink()
        self.told(self.run_hook(OK, self.repo("r", CORP)))

    def test_t06_broken_config_is_stopped(self):
        """設定が壊れていたら止める"""
        r = self.repo("r", ME)
        for text in ("{", '{"blocked_domains": []}'):
            with self.subTest(text):
                self.config.write_text(text, encoding="utf-8")
                self.stopped(self.run_hook(OK, r), "commit-identity.local.json")
        self.config.unlink()
        self.config.mkdir()
        self.stopped(self.run_hook(OK, r), "commit-identity.local.json")

    def test_t07_bom_crlf_and_other_keys(self):
        """BOM・CRLF・ほかの鍵のある設定も読む"""
        r = self.repo("r", CORP)
        for data in (b"\xef\xbb\xbf" + CONFIG.encode(), b'{\r\n"blocked_domains":\r\n["corp.example"]\r\n}\r\n',
                     b'{"note": 1, "blocked_domains": ["corp.example"]}'):
            with self.subTest(data):
                self.config.write_bytes(data)
                self.stopped(self.run_hook(OK, r), BOTH)

    def test_t19_no_config_does_not_stop_by_form(self):
        """設定が無い時は書き方でも止めない"""
        self.config.unlink()
        self.told(self.run_hook("git add a && git commit -m x", self.repo("r", ME)))

    def test_t20_worktree_uses_main_config(self):
        """別の worktree をルートにしても主の作業ツリーの設定を使う"""
        wt = self.worktree(CORP)
        self.stopped(self.run_hook(OK, wt, env={"CLAUDE_PROJECT_DIR": str(wt)}), BOTH)

    def worktree(self, email):
        main = self.repo("main", ME)
        self.git(main, "commit", "-q", "--allow-empty", "-m", "base")
        (main / ".claude").mkdir()
        (main / ".claude" / "commit-identity.local.json").write_text(CONFIG, encoding="utf-8")
        wt = self.top / "wt"
        self.git(main, "worktree", "add", "-q", str(wt), "-b", "side")
        self.git(main, "config", "user.email", email)
        return wt

    # ---- 見る場所
    def test_t08_outside_repo_is_silent(self):
        """repo の外では何も出さずに通す"""
        d = self.top / "plain"
        d.mkdir()
        self.silent(self.run_hook(OK, d, env={"GIT_AUTHOR_EMAIL": CORP, "GIT_AUTHOR_NAME": NAME}))

    def test_t09_undecided_address_is_silent(self):
        """アドレスを決められない時は何も出さずに通す"""
        self.silent(self.run_hook(OK, self.repo("r", None)))

    def test_t10_dash_c_target_is_checked(self):
        """-C の先の repo の作者を見る"""
        (self.top / "deep").mkdir()  # ルートと違う深さ。ルートから解いた相対パスは無い場所になる
        mine, corp = self.repo("deep/mine", ME), self.repo("corp", CORP)
        self.stopped(self.run_hook(f"git -C '{corp.as_posix()}' commit -m 'x'", mine), BOTH)
        self.stopped(self.run_hook("git -C ../../corp commit -m 'x'", mine), BOTH)
        self.silent(self.run_hook(f"git -C '{mine.as_posix()}' commit -m 'x'", corp))

    @unittest.skipUnless(os.name == "nt", "Windows だけ")
    def test_t11_git_bash_drive_path(self):
        """Git Bash の /c/ の形のパスも読む"""
        corp = self.repo("corp", CORP).as_posix()
        self.stopped(self.run_hook(f"git -C '/{corp[0].lower()}{corp[2:]}' commit -m 'x'", self.repo("mine", ME)), BOTH)

    def test_t12_unresolvable_path_is_stopped(self):
        """場所を決められないパスは止める"""
        mine = self.repo("mine", ME)
        paths = [(self.top / "none").as_posix()] + (["/tmp/x"] if os.name == "nt" else [])
        for path in paths:
            with self.subTest(path):
                self.stopped(self.run_hook(f"git -C '{path}' commit -m 'x'", mine), "見る場所を決められない", "C:/")

    def test_t13_unusable_cwd_is_stopped(self):
        """cwd が使えない入力は止める"""
        for cwd in (None, 3, str(self.top / "none")):
            with self.subTest(cwd):
                self.stopped(self.run_hook(OK, cwd), "見る場所を決められない")

    # ---- 書き方
    def test_t14_other_forms_are_stopped(self):
        """確かめられない書き方は止める"""
        r = self.repo("r", ME)
        for cmd in ("git commit --author='A <a@corp.example>' -m x", "git -c user.email=a@corp.example commit -m x",
                    "GIT_AUTHOR_EMAIL=a@corp.example git commit -m x", "git add a && git commit -m x", "git commit --amend",
                    "git commit -am x", "cd x && git commit -m x", "git -C x status commit",
                    "git push origin commit"):
            with self.subTest(cmd):
                self.stopped(self.run_hook(cmd, r), "単独", "git commit -m")

    def corporate_stops_personal_passes(self, cmd, corp_cwd, my_cwd, corp_cmd=None):
        """会社のアドレスなら作者の理由で止まり、個人用なら無音で通る"""
        with self.subTest(corp_cmd or cmd, who="会社"):
            self.stopped(self.run_hook(corp_cmd or cmd, corp_cwd), "当たったのは" + BOTH)
        with self.subTest(cmd, who="個人用"):
            out = self.run_hook(cmd, my_cwd)
            self.assertEqual(out, "", "通すはずが出力があった: " + json.dumps(json.loads(out or "{}"), ensure_ascii=False))

    def test_official_forms_stop_corporate_and_pass_personal(self):
        """N01: 対象の正式な書き方は、会社のアドレスなら止まり、個人用なら通る"""
        corp, mine = self.repo("corp", CORP), self.repo("mine", ME)
        for cmd in OFFICIAL + LONG_FORMS:
            self.corporate_stops_personal_passes(cmd, corp, mine)
        for form in OFFICIAL_ELSEWHERE:  # 打つ場所は反対の repo。cwd を見る実装なら両方とも外れる
            self.corporate_stops_personal_passes(form.format(mine.as_posix()), mine, corp, form.format(corp.as_posix()))

    def test_forms_that_change_or_reuse_author_are_stopped(self):
        """N02 守り: 作者を変える・元の commit から引き継ぐ書き方は、個人用の設定でも止める"""
        r = self.repo("r", ME)
        options = ("--author='A <a@corp.example>' -m x", "--auth='A <a@corp.example>' -m x", "--reset-author -m x",
                   "--amend", "-c HEAD", "-C HEAD", "--reuse-message=HEAD", "--reedit-message=HEAD", "--fixup=HEAD",
                   "--squash=HEAD -m x", "-n --author='A <a@corp.example>' -m x", "--signoff --author='A <a@corp.example>' -m x",
                   "-m -- --author='A <a@corp.example>'")
        names = ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_COUNT", "EMAIL", "HOME", "GIT_DIR")
        for place in ("git", f"git -C '{r.as_posix()}'"):
            for cmd in ([f"{place} commit {o}" for o in options] + [f"{place} -c user.email=a@corp.example commit -m x"]
                        + [f"{n}=a@corp.example {place} commit -m x" for n in names]):
                with self.subTest(cmd):
                    self.stopped(self.run_hook(cmd, r), "単独", "git commit -m")

    def test_unlisted_forms_are_stopped(self):
        """N03 守り: 通す一覧のすぐ外の書き方は止める"""
        r = self.repo("r", ME)
        for cmd in ("git commit a.md -m x", "git commit -qm x", "git commit -F", "git commit -m x -- 資料.md",
                    "X_GATE_A=1 GIT_AUTHOR_NAME=a git commit -m x", "'X_GATE_A=1' git commit -m x",
                    "X_GATE_A='1' git commit -m x", "x_gate=1 git commit -m x",
                    "GIT_AUTHOR_EMAIL=a_GATE_b@corp.example git commit -m x"):
            with self.subTest(cmd):
                self.stopped(self.run_hook(cmd, r), "単独", "git commit -m")

    def test_values_and_paths_are_not_read_as_options(self):
        """N04: -- の後ろと -m の値は、オプションに見えても読まない"""
        corp, mine = self.repo("corp", CORP), self.repo("mine", ME)
        for cmd in ("git commit -m 'x' -- '資料.md'", "git commit -m 'x' -- --author=x", "git commit -m 'x' --",
                    "X_GATE_A=1 X_GATE_B=1 git commit -m 'x'",
                    "git commit -m '--author=x'"):  # 最後の 1 つは守り
            self.corporate_stops_personal_passes(cmd, corp, mine)

    def test_only_exact_head_check_may_precede(self):
        """N05 守り: 前に置けるのは、決まった字の HEAD の確かめ 1 つだけ"""
        r = self.repo("r", ME)
        ok = head_check()
        for cmd in (head_check(SHA[:39]) + OK, 'test "$(git rev-parse HEAD)" = "$BASE" && ' + OK, ok.replace("&&", ";") + OK,
                    ok + ok + OK, ok.replace("=", "!=") + OK, ok + OK + " && git push",
                    ok + "git commit --author='A <a@corp.example>' -m x", ok + "GIT_AUTHOR_EMAIL=a@corp.example " + OK):
            with self.subTest(cmd):
                self.stopped(self.run_hook(cmd, r), "単独", "git commit -m")

    def test_t15_split_words_are_still_targets(self):
        """字を割った書き方と、語と語の間の行の継続も対象とみなして止める"""
        r = self.repo("r", ME)
        for cmd in ('g"i"t commit -m x', "g'i't commit -m x", "g`i`t commit -m x", "g^it commit -m x", "g\\it commit -m x",
                    "C:\\bin\\git.exe commit -m x", "git \\\ncommit -m x", "GIT Commit -m x"):
            with self.subTest(cmd):
                self.stopped(self.run_hook(cmd, r), "単独")

    def test_t16_powershell_is_stopped(self):
        """PowerShell のツールの commit も書き方で止める"""
        self.stopped(self.run_hook(OK, self.repo("r", ME), tool="PowerShell"), "単独", "PowerShell")

    def test_t17_non_commit_is_silent(self):
        """commit でないコマンドは何も出さずに通す"""
        r = self.repo("r", CORP)
        for cmd in ("git status", "git log -1", "echo commit", "git push", "echo commit; git status"):
            with self.subTest(cmd):
                self.silent(self.run_hook(cmd, r))
        self.config.unlink()
        self.silent(self.run_hook("echo commit; git status", r))

    def test_value_named_commit_is_silent(self):
        """I1（CR-191）: オプションの値が commit なだけの命令は止めない。命令の語を決められない物は止める"""
        r = self.repo("r", CORP)
        for cmd in ("git -C commit status", "git -C commit -p"):
            with self.subTest(cmd):
                self.silent(self.run_hook(cmd, r))
        self.stopped(self.run_hook("git -C commit commit -m x", r), "見る場所を決められない")
        self.stopped(self.run_hook("git -C commit -c a.b=c status", r), "単独")

    def test_commits_next_to_value_named_commit_stay_stopped(self):
        """commit を作る・作りうる命令は、オプションの値が commit の物と並んでも、前の版と同じく止める"""
        r = self.repo("r", CORP)
        (r / "commit").mkdir()
        for cmd in ("git -c alias.x=commit x", "git -C commit -c alias.status=commit status", "git -C commit x",
                    "git -C commit status && git commit", "git -C commit status; git commit", "git -C commit status\ngit commit -m x",
                    "git -C commit status $(git commit -m x)", "git -C $(git commit -m x) status", "echo $(git commit -m x)",
                    'git -C "$(git commit -m x)" status', 'git -C "`git commit`" status',
                    "git -C commit status `git commit`", "A=b git -C commit status", "env git -C commit status",
                    "git -C commit commit-tree x", "git -C commit merge x", "git -C commit cherry-pick x", "git -C commit rebase x",
                    "git -C commit revert x", "git -C commit am x", "git -C commit pull", "git -C commit stash", "git -C commit notes add",
                    "git -C commit status commit", "git -C commit status > commit", "git -C commit --exec-path=x status"):
            with self.subTest(cmd):
                self.stopped(self.run_hook(cmd, r), "単独")
        for cmd in ("git -C commit commit", "git -C commit commit -m x"):  # 通す形なので、作者を照らして止める
            with self.subTest(cmd):
                self.stopped(self.run_hook(cmd, r), BOTH)
        self.stopped(self.run_hook("git -C commit status", r, tool="PowerShell"), "PowerShell")

    def test_corporate_address_elsewhere_stays_stopped(self):
        """session のルートが個人用の repo でも、別の repo と、ルートの repo の別の作業ツリーへの commit は、会社のアドレスなら止める"""
        side, other = self.worktree(ME), self.repo("other", CORP)
        main = self.top / "main"
        self.git(main, "config", "extensions.worktreeConfig", "true")
        self.git(side, "config", "--worktree", "user.email", CORP)
        env = {"CLAUDE_PROJECT_DIR": str(main)}  # git の repo にする。そうでないと「別の repo か」の判定がいつも「違う」になる
        self.silent(self.run_hook(OK, main, env=env))
        for place in (other, side):
            for cmd, cwd in (("git -C '%s' commit -m 'x'" % place.as_posix(), main), (OK, place)):
                with self.subTest(place=place.name, cwd=cwd.name):
                    self.stopped(self.run_hook(cmd, cwd, env=env), BOTH)

    def test_unusable_matcher_is_stopped(self):
        """I2（CR-191）: 照合の部品が使えない時は、古い版で関数が足りない時も、止める"""
        from test_skill_review_narrow import put_part, unusable_parts
        r = self.repo("r", ME)
        for name in (ENTRY, "commit_identity.py"):
            shutil.copy(HOOKS / name, self.top / name)
        for name, body in unusable_parts().items():
            put_part(self.top, body)
            with self.subTest(name):
                self.stopped(self.run_hook(OK, r, hook=self.top / ENTRY), "書き方の部品（skill_review_narrow.py）を読めない")

    def test_t18_other_tools_and_non_string_are_silent(self):
        """ほかのツールと、文字列でない command は何も出さずに通す"""
        r = self.repo("r", CORP)
        self.silent(self.run_hook(OK, r, tool="Write"))
        self.silent(self.run_hook(["git commit"], r))

    # ---- 評価できない時
    def test_t21_no_python(self):
        """python が無い時は、設定があれば止め、無ければ知らせる"""
        self.stop_then_tell(lambda: self.run_hook(OK, self.top, env={"COMMIT_IDENTITY_PYTHONS": "no-such-python"}))

    def test_t22_core_crash(self):
        """本体が異常終了した時は、設定があれば止め、無ければ知らせる"""
        self.stop_then_tell(lambda: self.run_hook(OK, self.top, env={"COMMIT_IDENTITY_TEST_CRASH": "1"}))

    def test_t23_unreadable_input(self):
        """入力の JSON が読めない時は、設定があれば止め、無ければ知らせる"""
        self.stop_then_tell(lambda: self.raw("git commit {"))

    def stop_then_tell(self, call):
        self.stopped(call(), "評価できない")
        self.config.unlink()
        self.told(call())

    def test_t24_git_timeout_and_missing_git(self):
        """git の時間切れと起動の失敗は止める"""
        r = self.repo("r", ME)
        for env in ({"COMMIT_IDENTITY_GIT_TIMEOUT_SEC": "0.0001"}, {"COMMIT_IDENTITY_GIT": "no-such-git"}):
            with self.subTest(env):
                self.stopped(self.run_hook(OK, r, env=env), "評価できない")

    def test_t25_missing_parser_is_stopped(self):
        """書き方の部品を読めない時は止める（ルートは入口のある .claude の親の既定）"""
        hooks = self.root / ".claude" / "hooks"
        hooks.mkdir()
        for name in (ENTRY, "commit_identity.py"):
            shutil.copy(HOOKS / name, hooks / name)
        out = self.run_hook(OK, self.repo("r", ME), hook=hooks / ENTRY, drop=("CLAUDE_PROJECT_DIR",))
        self.stopped(out, "評価できない")

    def test_default_root_is_nearest_dot_claude_parent(self):
        """N06: CLAUDE_PROJECT_DIR が無い時のルートは、入口から上へたどって最初の .claude の親"""
        corp = self.repo("corp", CORP)
        for i, (label, root, place) in enumerate((("守り: hooks", "", ".claude/hooks"),
                                                  ("skill の中", "", ".claude/skills/x/scripts"),
                                                  ("守り: worktree の入れ子", ".claude/worktrees/x", ".claude/hooks"))):
            with self.subTest(label):
                root = self.top / f"n{i}" / root
                (root / place).mkdir(parents=True)
                for name in (ENTRY, "commit_identity.py", "skill_review_narrow.py"):
                    shutil.copy(HOOKS / name, root / place / name)
                (root / ".claude" / "commit-identity.local.json").write_text(CONFIG, encoding="utf-8")
                self.stopped(self.run_hook(OK, corp, hook=root / place / ENTRY, drop=("CLAUDE_PROJECT_DIR",)), BOTH)

    def test_t30_undecidable_main_worktree_is_stopped(self):
        """worktree で主の作業ツリーを決められない時は止める"""
        wt = self.worktree(ME)
        for key, value in (("COMMIT_IDENTITY_GIT", "no-such-name"), ("COMMIT_IDENTITY_PYTHONS", "no-such-name"),
                           ("COMMIT_IDENTITY_GIT", sys.executable)):
            with self.subTest(key, value=value):
                self.stopped(self.run_hook(OK, wt, env={"CLAUDE_PROJECT_DIR": str(wt), key: value}), "評価できない")

    def test_t31_unexpected_git_result_is_stopped(self):
        """git が 0 と 128 以外で終わるか、読めない出力を返したら止める"""
        r = self.repo("r", ME)
        for step, scripts in (("rev-parse が 2", {}), ("var が 2", {"rev_parse": ""}),
                              ("<…> が無い", {"rev_parse": "", "var": "print('N 1 +0900')\n"})):
            with self.subTest(step):
                self.stopped(self.run_hook(OK, r, env=self.fake_git(r, **scripts)), "評価できない")

    def test_t32_grandchild_holding_the_pipe(self):
        """git の子孫が出力の口を持ち続けても、時間内に止めて終わる"""
        from test_skill_review_narrow import quickest
        r = self.repo("r", ME)
        env = self.fake_git(r, rev_parse=(
            "import os, subprocess, sys, time\n"
            "open('started', 'w').close()\n"
            "subprocess.Popen([sys.executable, '-S', '-c', 'import time; time.sleep(60)'], stdout=sys.stdout,"
            " cwd=os.path.dirname(sys.executable))\n"
            "time.sleep(60)\n"))

        def attempt():
            (r / "started").unlink(missing_ok=True)
            self.stopped(self.run_hook(OK, r, env=env), "評価できない")
            return (r / "started").exists()  # 偽の git が動く前に時間切れになった回は、見たい所に届いていない
        quickest(self, attempt, 25)  # git を待つのは 5 秒。残りは負荷の余裕で、孫を待つ実装は 60 秒かかる

    # ---- 配線と入力の形
    def test_t33_unrelated_command_without_python(self):
        """git と commit の語が無いコマンドは、python が無くても何も出さずに通す"""
        self.silent(self.run_hook("ls", self.repo("r", ME), env={"COMMIT_IDENTITY_PYTHONS": "no-such-python"}))

    def test_t34_multi_line_match_is_wired(self):
        """行をまたぐ照合に当たる commit を、hook として止める"""
        self.stopped(self.run_hook("git -C 'a\nb' commit -m x", self.repo("r", ME)), "見る場所を決められない")

    def test_t35_japanese_and_undecodable_bytes(self):
        """日本語の commit の文と名前でも、ふつうに照合する。読めないバイトは置き換えて続ける"""
        mine, corp = self.repo("mine", ME), self.repo("corp", CORP)
        for r in (mine, corp):
            self.git(r, "config", "user.name", "名前")
        cmd = "git commit -m '直した'"
        # 見るのは文字の扱い。既定の 5 秒だと、負荷の高い時に python で作った偽の git が時間切れになる（上限そのものは T24 が見る）
        slow = {"COMMIT_IDENTITY_GIT_TIMEOUT_SEC": "60"}
        self.silent(self.run_hook(cmd, mine, ascii_input=False, env=slow))
        self.stopped(self.run_hook(cmd, corp, ascii_input=False, env=slow), BOTH)
        env = self.fake_git(mine, rev_parse="", var="import sys\nsys.stdout.buffer.write(b'\\xff <a@corp.example> 1 +0900')\n")
        self.stopped(self.run_hook(cmd, mine, env={**env, **slow}), BOTH)

    # ---- 出力・写し・登録
    def test_t26_output_has_no_private_values(self):
        """出力にアドレスもドメインもパスも名前も出さない"""
        corp, mine = self.repo("corp", CORP), self.repo("mine", ME)
        marked = "git commit -m 'MEJIRUSHI'"
        outs = [self.run_hook(marked, corp),
                self.run_hook(f"git -C '{(self.top / 'none').as_posix()}' commit -m 'MEJIRUSHI'", mine),
                self.run_hook("git commit --author='A <a@corp.example>' -m MEJIRUSHI", mine),
                self.run_hook(marked, mine, env={"COMMIT_IDENTITY_GIT_TIMEOUT_SEC": "0.0001"})]
        self.config.write_text("{", encoding="utf-8")
        outs.append(self.run_hook(marked, mine))
        self.config.unlink()
        outs.append(self.run_hook(marked, corp))
        for out in outs:
            self.assertTrue(out)
            text = json.dumps(json.loads(out), ensure_ascii=False)
            for secret in ("corp.example", "personal.example", self.top.name, NAME, "MEJIRUSHI"):
                with self.subTest(secret):
                    self.assertNotIn(secret, text)

    def test_t27_is_target_is_the_same_text(self):
        """対象の判定が文書の検査の hook と同じ文である"""
        other = HOOKS / "pre-git-doc-hygiene-gate.sh"
        if not other.exists():
            self.skipTest("文書の検査の hook が無い")

        def body(path):
            m = re.search(r"# >>> is_target\n(.*?)# <<< is_target", path.read_text(encoding="utf-8"), re.S)
            self.assertIsNotNone(m, path.name)
            return m.group(1)
        mine = body(HOOKS / "commit_identity.py")
        self.assertIn("def is_target", mine)
        self.assertEqual(mine, body(other))

    def test_t28_registered_once(self):
        """settings.json に Bash と PowerShell の PreToolUse として timeout 30 で登録してある"""
        settings = json.loads((REPO / ".claude" / "settings.json").read_text(encoding="utf-8"))
        found = [(g.get("matcher"), h.get("timeout"), "onFailure" in h or "onFailure" in g) for g in settings["hooks"]["PreToolUse"] for h in g["hooks"]
                 if ENTRY in h.get("command", "")]
        self.assertEqual(found, [("Bash|PowerShell", 30, False)])

    def test_t29_config_is_ignored(self):
        """端末ローカルの設定は git に入らない"""
        p = subprocess.run(["git", "check-ignore", "-q", ".claude/commit-identity.local.json"], cwd=str(REPO),
                           env=self.env)
        self.assertEqual(p.returncode, 0)


if __name__ == "__main__":
    unittest.main()
