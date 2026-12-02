"""SessionStart は git の hook の案内（core.hooksPath の設定を促す文）を出さない（CR-91・KH-0019）。"""
import json
import shutil
import unittest
from pathlib import Path

import helpers as h
from helpers import RepoTestCase

NOTES = ("git の hook が入っていない", "core.hooksPath")
SUMMARY = r"PASS \d+／未レビューの負債 \d+（台帳）／要レビュー \d+"
SESSION_START = {"hook_event_name": "SessionStart", "source": "startup"}


class GithooksNote(RepoTestCase):
    def env(self):
        return h.base_env(SKILL_REVIEW_TIMEOUT_SEC="60")  # 試験の側の打ち切り（SUBPROCESS_TIMEOUT、既定 30 秒）の方が短い

    def session_start(self, repo, hook=None):
        r = h.run_hook(repo, SESSION_START, env=self.env(), hook=hook)
        self.assertEqual(r.code, 0, r)
        return json.loads(r.out)["systemMessage"]

    def assert_no_note(self, msg):
        for n in NOTES:
            self.assertNotIn(n, msg)

    def githooks_dir(self, repo):
        (Path(repo) / ".githooks").mkdir()
        (Path(repo) / ".githooks" / "pre-commit").write_text("#!/usr/bin/env bash\n", encoding="utf-8", newline="\n")

    def test_no_note_when_githooks_dir_exists_but_not_enabled(self):
        repo = self.mk(("alpha",), git=True)
        self.githooks_dir(repo)
        msg = self.session_start(repo)
        self.assert_no_note(msg)
        self.assertRegex(msg, SUMMARY)
        self.assertNotIn("\n", msg)
        self.assertEqual(h.git(repo, "config", "--get", "core.hooksPath", check=False).code, 1)  # 設定は変えない

    def test_no_note_when_git_hooks_enabled(self):
        # core.hooksPath を設定しただけの状態（pre-push と実行権限が無いので --githooks-status の判定では 1）。
        # SessionStart は status を呼ばないので、設定の有無に関わらず案内を出さないことを確かめる
        repo = self.mk(("alpha",), git=True)
        self.githooks_dir(repo)
        h.git(repo, "config", "core.hooksPath", ".githooks")
        msg = self.session_start(repo)
        self.assert_no_note(msg)
        self.assertRegex(msg, SUMMARY)
        self.assertEqual(h.git(repo, "config", "--get", "core.hooksPath").out.strip(), ".githooks")

    def test_no_note_without_githooks_dir(self):
        repo = self.mk(("alpha",), git=True)
        msg = self.session_start(repo)
        self.assert_no_note(msg)
        self.assertRegex(msg, SUMMARY)

    def test_no_note_outside_git(self):
        repo = self.mk(("alpha",), git=False)
        self.githooks_dir(repo)
        self.assert_no_note(self.session_start(repo))

    def test_session_start_does_not_call_githooks_status(self):
        # T35（test_hook.py）と同じ形: hook を写し、引数を記録する偽の gate を隣に置く
        d = self.tmp / "hookcopy-status"
        d.mkdir()
        shutil.copy(h.HOOK_SH, d / "hook-skill-review-gate.sh")
        (d / "skill_review_gate.py").write_text(
            "import json, sys\nfrom pathlib import Path\n"
            "with open(Path(__file__).parent / 'calls.log', 'a', encoding='utf-8') as f:\n"
            "    f.write(' '.join(sys.argv[1:]) + '\\n')\n"  # どの引数でも最初に記録する
            "if '--json' in sys.argv:\n"
            "    print(json.dumps({'counts': {'PASS': 1, 'BASELINE_DEBT': 0, 'NEEDS_REVIEW': 0}}))\n"
            "sys.exit(0 if '--json' in sys.argv else 1)\n", encoding="utf-8", newline="\n")
        repo = self.mk(("alpha",), git=True)
        self.githooks_dir(repo)
        msg = self.session_start(repo, hook=d / "hook-skill-review-gate.sh")
        calls = (d / "calls.log").read_text(encoding="utf-8").splitlines()
        self.assertTrue(any("--json" in c for c in calls), calls)  # 対照: 偽の gate が呼ばれている
        self.assertFalse(any("--githooks-status" in c for c in calls), calls)
        self.assert_no_note(msg)
        self.assertIn("PASS 1／未レビューの負債 0（台帳）／要レビュー 0", msg)  # 整合検査は写していないので「評価不能」が続くが、期待値とは矛盾しない


if __name__ == "__main__":
    unittest.main()
