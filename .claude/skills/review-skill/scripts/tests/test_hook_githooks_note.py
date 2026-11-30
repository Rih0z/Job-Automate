"""SessionStart の、git の hook が入っていない時の 1 行の案内（CR-91・設計の D 節）。"""
import json
import unittest
from pathlib import Path

import helpers as h
from helpers import RepoTestCase

NOTE = "git の hook が入っていない"


class GithooksNote(RepoTestCase):
    def session_start(self, repo, env=None):
        r = h.run_hook(repo, {"hook_event_name": "SessionStart", "source": "startup"}, env=env)
        self.assertEqual(r.code, 0, r)
        return json.loads(r.out)["systemMessage"]

    def test_note_when_githooks_dir_exists_but_not_enabled(self):
        repo = self.mk(("alpha",), git=True)
        (Path(repo) / ".githooks").mkdir()
        (Path(repo) / ".githooks" / "pre-commit").write_text("#!/usr/bin/env bash\n", encoding="utf-8", newline="\n")
        msg = self.session_start(repo)
        self.assertIn(NOTE, msg)
        self.assertIn("git config core.hooksPath .githooks", msg)
        self.assertNotIn("\n", msg)
        self.assertEqual(h.git(repo, "config", "--get", "core.hooksPath", check=False).code, 1)  # 設定は変えない

    def test_no_note_without_githooks_dir(self):
        repo = self.mk(("alpha",), git=True)
        self.assertNotIn(NOTE, self.session_start(repo))

    def githooks_dir(self, repo):
        (Path(repo) / ".githooks").mkdir()
        (Path(repo) / ".githooks" / "pre-commit").write_text("#!/usr/bin/env bash\n", encoding="utf-8", newline="\n")

    def test_little_time_left_skips_status_and_keeps_summary(self):
        repo = self.mk(("alpha",), git=True)
        self.githooks_dir(repo)
        env = h.base_env(SKILL_REVIEW_TEST_DELAY_SEC="3.5", SKILL_REVIEW_TIMEOUT_SEC="6.5")
        r = h.run_hook(repo, {"hook_event_name": "SessionStart", "source": "startup"}, env=env)
        msg = json.loads(r.out)["systemMessage"]
        self.assertNotIn(NOTE, msg)  # 残り 3 秒未満なら status を呼ばない
        self.assertRegex(msg, r"PASS \d+|時間切れ")  # 要約（または今の時間切れの通知）は消えない

    def test_no_note_when_git_hooks_enabled(self):
        repo = self.mk(("alpha",), git=True)
        self.githooks_dir(repo)
        env = h.base_env(SKILL_REVIEW_TIMEOUT_SEC="60")
        self.assertIn(NOTE, self.session_start(repo, env))  # 対照: 入れる前は案内が出る（status を呼んでいることの確かめ）
        (Path(repo) / ".githooks" / "pre-push").write_text("#!/usr/bin/env bash\n", encoding="utf-8", newline="\n")
        scripts = Path(repo) / h.SKILLS_REL / "review-skill" / "scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        for n in ("skill_review_githook.py", "skill_review_scope.py", "skill_review_source.py", "skill_review_gate.py",
                  "skill_review_lib.py"):
            (scripts / n).write_text("# 試験用\n", encoding="utf-8", newline="\n")
        cat = Path(repo) / h.SKILLS_REL / "_shared" / "scripts"
        cat.mkdir(parents=True, exist_ok=True)
        (cat / "anthropic_catalog.py").write_text("# 試験用\n", encoding="utf-8", newline="\n")
        h.git(repo, "add", "-A")
        h.git(repo, "update-index", "--chmod=+x", ".githooks/pre-commit", ".githooks/pre-push")
        h.git(repo, "commit", "-q", "-m", "hooks")
        h.git(repo, "config", "core.hooksPath", ".githooks")
        self.assertNotIn(NOTE, self.session_start(repo, env))

    def test_no_note_outside_git(self):
        repo = self.mk(("alpha",), git=False)
        (Path(repo) / ".githooks").mkdir()
        (Path(repo) / ".githooks" / "pre-commit").write_text("#!/usr/bin/env bash\n", encoding="utf-8", newline="\n")
        self.assertNotIn(NOTE, self.session_start(repo))


if __name__ == "__main__":
    unittest.main()
