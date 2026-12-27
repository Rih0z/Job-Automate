"""review_target_snapshot.py の試験。実行: python .claude/skills/_shared/scripts/test_review_target_snapshot.py"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path

SCRIPT = Path(__file__).with_name("review_target_snapshot.py")
SPEC = importlib.util.spec_from_file_location("review_target_snapshot", SCRIPT)
snapshot = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(snapshot)


@unittest.skipUnless(os.name == "nt", "Windows の開き方の試験")
class LockWindowsPathTest(unittest.TestCase):
    """写し取る間、対象の file を書き換えられず、その上のフォルダを差し替えられない。"""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.repo = self.base / "repo"
        self.target = self.repo / "src" / "a.txt"
        self.target.parent.mkdir(parents=True)
        self.target.write_text("old", encoding="utf-8")

    def blocked_while_locked(self, change):
        with ExitStack() as handles:
            self.assertFalse(snapshot.lock_windows_path(self.repo, self.target, handles))
            with self.assertRaises(OSError):
                change()
            self.assertEqual(self.target.read_text(encoding="utf-8"), "old")
        change()  # 放した後は通る（止めたのが開き方だったことの確かめ）

    def test_file_cannot_be_written(self):
        self.blocked_while_locked(lambda: self.target.write_text("new", encoding="utf-8"))

    def test_file_cannot_be_renamed(self):
        # 行き先は固定していないフォルダ。止めるのは対象の file の開き方だけになる。
        self.blocked_while_locked(lambda: self.target.rename(self.base / "b.txt"))

    def test_file_cannot_be_deleted(self):
        self.blocked_while_locked(self.target.unlink)

    def test_parent_folder_cannot_be_renamed(self):
        self.blocked_while_locked(lambda: self.target.parent.rename(self.repo / "moved"))

    def test_repo_folder_cannot_be_renamed(self):
        self.blocked_while_locked(lambda: self.repo.rename(self.base / "moved"))

    def test_other_files_in_locked_folders_can_be_replaced(self):
        # ほかの session や編集の道具は、一時の file を作って改名する形で保存する。
        for folder in (self.repo, self.target.parent):
            with self.subTest(folder=folder.name), ExitStack() as handles:
                other, fresh = folder / "other.txt", folder / "other.tmp"
                other.write_text("old", encoding="utf-8")
                snapshot.lock_windows_path(self.repo, self.target, handles)
                fresh.write_text("new", encoding="utf-8")
                os.replace(fresh, other)
                self.assertEqual(other.read_text(encoding="utf-8"), "new")

    def test_file_open_for_writing_is_refused_with_its_name(self):
        with open(self.target, "a", encoding="utf-8"), ExitStack() as handles:
            with self.assertRaises(OSError) as caught:
                snapshot.lock_windows_path(self.repo, self.target, handles)
        self.assertEqual(caught.exception.winerror, 32)
        self.assertIn("a.txt", str(caught.exception))


class CaptureTest(unittest.TestCase):
    """repo をカレントにして script を動かす。"""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.repo, self.output = base / "repo", base / "out"
        self.target = self.repo / "a.txt"
        self.repo.mkdir()
        settings = base / "gitconfig"
        settings.write_text("", encoding="utf-8")
        # 端末の git の設定（署名・hook の置き場・改行）に左右されないようにする。
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": str(settings), "GIT_CONFIG_NOSYSTEM": "1",
                    "PYTHONUTF8": "1"}
        self.git("init", "-q")
        self.target.write_bytes(b"old\n")
        self.git("add", "a.txt")
        self.git("commit", "-q", "-m", "first")
        self.target.write_bytes(b"new\n")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=test-user",
                        "-c", "user.email=test-user@example.invalid", *args],
                       check=True, capture_output=True, env=self.env)

    def collect(self):
        # -S: site-packages の .pth を読まない（読むと起動が重い端末がある。CR-235）
        return subprocess.run([sys.executable, "-S", str(SCRIPT), "--output", str(self.output),
                               "--mode", "worktree"], cwd=self.repo, capture_output=True, env=self.env)

    def test_worktree_change_is_saved(self):
        run = self.collect()
        self.assertEqual(run.returncode, 0, run.stderr)
        saved = sorted(blob.read_bytes() for blob in (self.output / "blobs").iterdir())
        self.assertEqual(saved, [b"new\n", b"old\n"])

    @unittest.skipUnless(os.name == "nt", "Windows の開き方の試験")
    def test_file_open_for_writing_ends_as_incomplete_and_names_the_file(self):
        with open(self.target, "ab"):
            run = self.collect()
        self.assertEqual(run.returncode, 1)
        self.assertIn("a.txt", run.stderr.decode("utf-8"))
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
