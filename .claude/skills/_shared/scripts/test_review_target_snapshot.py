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


def link_folder(path, target):
    """フォルダへの link を作る（Windows は権限の要らない junction）。"""
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(path))
    else:
        path.symlink_to(target, target_is_directory=True)


class OutputPathTest(unittest.TestCase):
    """出力先は、実際のパスで見て、対象の repo の .tmp/ の下だけ。"""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.repo, self.outside = self.base / "repo", self.base / "outside"
        self.tmp = self.repo / ".tmp"
        (self.tmp / "work").mkdir(parents=True)
        self.outside.mkdir()
        self.addCleanup(os.chdir, os.getcwd())  # 一時フォルダを消す前に、元の場所へ戻る
        os.chdir(self.repo)

    def assert_refused(self, *values):
        for value in values:
            with self.subTest(output=value), self.assertRaisesRegex(snapshot.SnapshotError, "must be under"):
                snapshot.output_path(self.repo, Path(value))

    def assert_resolved(self, cases):
        for value, expected in cases.items():
            with self.subTest(output=value):
                self.assertEqual(snapshot.output_path(self.repo, Path(value)), self.tmp / expected)

    def test_outside_tmp_is_refused(self):
        self.assert_refused("out", "../out", self.base / "out", ".tmp-other", ".tmp-other/out", "src/.tmp/out",
                            "../.tmp/out")

    def test_tmp_itself_is_refused(self):
        self.assert_refused(".tmp", ".tmp/", ".tmp/work/..", self.tmp)

    def test_parent_parts_that_leave_tmp_are_refused(self):
        self.assert_refused(".tmp/../out", ".tmp/work/../../out", ".tmp/work/../../../out", ".tmp/missing/../../out")

    def test_links_that_leave_tmp_are_refused(self):
        link_folder(self.tmp / "away", self.outside)
        link_folder(self.tmp / "back", self.repo)
        self.assert_refused(".tmp/away/out", ".tmp/away", ".tmp/back/out")

    def test_tmp_that_is_a_link_is_refused(self):
        (self.tmp / "work").rmdir()
        self.tmp.rmdir()
        link_folder(self.tmp, self.outside)
        self.assert_refused(".tmp/out")

    def test_forms_that_stay_under_tmp_are_resolved(self):
        link_folder(self.tmp / "same", self.tmp / "work")
        self.assert_resolved({".tmp/n": "n", "./.tmp/work/n": "work/n", ".tmp/work/../n": "n",
                              "src/../.tmp/n": "n", self.tmp / "work" / "n": "work/n", ".tmp/same/n": "work/n"})

    @unittest.skipUnless(os.name == "nt", "区切りの \\ と、大文字小文字を分けないパスの試験")
    def test_windows_separators_and_case(self):
        self.assert_refused(".tmp\\work\\..\\..\\out", ".tmp/work\\..\\../out", ".TMP/work/../../out")
        self.assert_resolved({".tmp\\work\\n": "work/n", ".tmp\\work/n": "work/n", ".TMP/Work/n": "work/n",
                              str(self.tmp / "n").swapcase(): "n"})


class CaptureTest(unittest.TestCase):
    """repo をカレントにして script を動かす。"""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.repo = base / "repo"
        self.output = self.repo / ".tmp" / "work" / "out"
        self.target = self.repo / "a.txt"
        self.output.parent.mkdir(parents=True)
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

    def collect(self, *args, cwd=None):
        # -S: site-packages の .pth を読まない（読むと起動が重い端末がある。CR-235）
        return subprocess.run([sys.executable, "-S", str(SCRIPT), "--output", str(self.output),
                               "--mode", "worktree", *args], cwd=cwd or self.repo, capture_output=True, env=self.env)

    def test_worktree_change_is_saved(self):
        saved_at, self.output = self.output, ".tmp/work/out"  # 手順と同じ、相対の書き方
        run = self.collect()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.output = saved_at
        self.assertEqual(run.stdout.decode("utf-8").strip(), str(self.output / "manifest.json"))
        self.assertTrue((self.output / "manifest.json").is_file())
        saved = sorted(blob.read_bytes() for blob in (self.output / "blobs").iterdir())
        self.assertEqual(saved, [b"new\n", b"old\n"])

    def test_output_outside_tmp_ends_without_writing(self):
        for self.output in (self.repo / "out", self.repo / ".tmp" / "work" / ".." / ".." / "out"):
            with self.subTest(output=self.output):
                run = self.collect()
                self.assertEqual(run.returncode, 1, run.stdout)
                self.assertIn(b"must be under", run.stderr)
                self.assertEqual(sorted(path.name for path in self.repo.iterdir()), [".git", ".tmp", "a.txt"])

    def test_output_is_checked_against_the_reviewed_repo(self):
        other = self.repo.parent / "other"
        (other / ".tmp").mkdir(parents=True)
        self.output = other / ".tmp" / "out"
        run = self.collect("--repo", str(self.repo), cwd=other)
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn(b"must be under", run.stderr)
        self.assertEqual(list((other / ".tmp").iterdir()), [])

    @unittest.skipUnless(os.name == "nt", "Windows の開き方の試験")
    def test_file_open_for_writing_ends_as_incomplete_and_names_the_file(self):
        with open(self.target, "ab"):
            run = self.collect()
        self.assertEqual(run.returncode, 1)
        self.assertIn("a.txt", run.stderr.decode("utf-8"))
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
