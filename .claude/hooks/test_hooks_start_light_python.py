#!/usr/bin/env python3
"""会話の始まりと終わりの hook などが、python を -S 付きで起動することと、WindowsApps の候補を起動しないことの試験（CR-245）。

実行: python -X utf8 -B .claude/hooks/test_hooks_start_light_python.py

-S の無い起動は site-packages の .pth を読む。起動のたびに重い package を読む端末では、hook の 1 回の起動に 2〜3 秒かかる。
判定の中身は、呼ばれる script の側の試験が見る。ここでは起動の形と、python の候補の選び方だけを見る。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOKS = Path(__file__).resolve().parent
BASH = shutil.which("bash")
if os.name == "nt" and shutil.which("git"):  # 素の bash は WSL のことがあるので、Git に付く物を使う
    BASH = next((str(p / "bin/bash.exe") for p in Path(shutil.which("git")).resolve().parents if (p / "bin/bash.exe").is_file()), BASH)

BOOTSTRAP = "../skills/agent-harness-bootstrap/scripts/"
# hook → その hook が最後に起動する物（-S の次の引数の file 名。- は標準入力から渡す本体）
LAUNCHES = {
    "session-start-ledger-orphans.sh": "session_ledger.py",
    "session-start-local-targets.sh": "local_targets.py",
    "session-start-catalog-gate.sh": "catalog_gate.py",
    "session-start-local-propagation.sh": "local_propagation.py",
    "stop-local-propagation-gate.sh": "local_propagation.py",
    "post-tool-local-propagation.sh": "local_propagation.py",
    "pre-handoff-discovery-gate.sh": "-c",
    BOOTSTRAP + "handoff-remind.sh": "handoff_lifecycle.py",
    BOOTSTRAP + "hook-session-start-setup.sh": "-",
    BOOTSTRAP + "hook-stop-setup-gate.sh": "-",
}
LOCAL_PROPAGATION = tuple(hook for hook, target in LAUNCHES.items() if target == "local_propagation.py")
# WindowsApps の候補を飛ばす hook
SKIPS_STORE = LOCAL_PROPAGATION + tuple(hook for hook in LAUNCHES if hook.startswith(BOOTSTRAP))
# python が無い時に、何も出さない hook（ほかは「python が見つからない」と知らせる）
SILENT = ("handoff-remind.sh", "hook-session-start-setup.sh")
# python の候補を、起動してみてから選ぶ hook
PROBING = SKIPS_STORE + ("session-start-ledger-orphans.sh", "pre-handoff-discovery-gate.sh")
# command -v が返す WindowsApps のパスの形。mixed は、PATH に \ 区切りの項目がある時に Git Bash が実際に返した形
STORE_PATHS = {
    "backslash": r"C:\Users\x\AppData\Local\Microsoft\WindowsApps\%s",
    "mixed": r"\Users\x\AppData\Local\Microsoft\WindowsApps/%s",
    "slash": "/c/Users/x/AppData/Local/Microsoft/WindowsApps/%s",
}


@unittest.skipUnless(BASH and shutil.which("git"), "bash か git が無い")
class LightPython(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.bin, self.log, self.site = self.top / "bin", self.top / "launches.txt", self.top / "site.txt"
        self.bin.mkdir()
        (self.top / "custom").mkdir()
        # site を読む起動だけが、これを import する。hook が呼ぶ script の、そのまた子の起動も見つける
        (self.top / "custom" / "sitecustomize.py").write_text(
            "import os\nopen(os.environ['SITE_MARK'], 'a').write('x\\n')\n", encoding="utf-8")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "LOCAL_PROPAGATION_PYTHON"}
        self.env.update(PATH=str(self.bin) + os.pathsep + os.environ["PATH"], PYTHONPATH=str(self.top / "custom"),
                        SITE_MARK=str(self.site), LAUNCH_LOG=self.log.as_posix(), GIT_CONFIG_GLOBAL=os.devnull)

    def put(self, name, broken=False):
        """候補の代わり。起動の形と終了コードを記録し、-S の無い起動は、site が壊れた python と同じように失敗する。

        hook は、呼んだ script が落ちても 0 で終わるので、終了コードもここで見る。
        """
        body = 'what=${2##*[/\\\\]}\n[ "$3" = "print(1)" ] && what=probe\nrc=1\n'
        if not broken:
            body += '[ "$1" = "-S" ] && { "%s" "$@"; rc=$?; }\n' % Path(sys.executable).as_posix()
        body += 'echo "%s $1 $what rc=$rc" >> "$LAUNCH_LOG"\nexit $rc\n' % name
        (self.bin / name).write_text("#!/bin/sh\n" + body, encoding="utf-8", newline="\n")
        (self.bin / name).chmod(0o755)

    def in_store(self, form, *names):
        """この名前の command -v が、WindowsApps のパスを返すようにする（bash の script は、始まる前に BASH_ENV の file を読む）。"""
        cases = "".join("    '-v %s') printf '%%s\\n' '%s' ;;\n" % (n, STORE_PATHS[form] % n) for n in names)
        fake = self.top / "fake-command.sh"
        fake.write_text('command() {\n  case "$1 $2" in\n%s    *) builtin command "$@" ;;\n  esac\n}\n' % cases,
                        encoding="utf-8", newline="\n")
        self.env["BASH_ENV"] = fake.as_posix()

    def launches(self, hook, config=False):
        """新しい repo で hook を 1 回動かし、起動の記録の行を返す。hook の出力は self.out に残す。"""
        for f in (self.log, self.site):
            f.unlink(missing_ok=True)
        root = Path(tempfile.mkdtemp(dir=self.top))
        subprocess.run(["git", "init", "-q", str(root)], check=True, env=self.env)
        (root / ".tmp/handoffs").mkdir(parents=True)   # 引継ぎの知らせが動く条件
        (root / ".tmp/harness-setup").mkdir()          # 移植の途中の知らせと検査が動く条件
        (root / ".tmp/harness-setup/state.json").write_text('{"phase": "generated", "target": "t"}', encoding="utf-8")
        if config:
            (root / ".claude").mkdir()
            (root / ".claude/handoff-lifecycle.json").write_text("{}", encoding="utf-8")
        event = {"session_id": "s1", "cwd": str(root), "stop_hook_active": False, "source": "startup", "tool_name": "Write",
                 "tool_input": {"file_path": str(root / ".tmp/handoffs/a.md"), "content": "x", "command": "git commit -m x"}}
        p = subprocess.run([BASH, (HOOKS / hook).as_posix()], input=json.dumps(event).encode(), capture_output=True, cwd=root,
                           env=dict(self.env, CLAUDE_PROJECT_DIR=str(root), PROVENANCE_ROOT=str(root),
                                    HARNESS_SETUP_STATE_DIR=str(root / ".tmp/harness-setup")), timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.out = p.stdout.decode("utf-8")
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    def test_every_start_is_without_site(self):
        for name in ("python3", "python", "py"):
            self.put(name)
        for hook, target in LAUNCHES.items():
            with self.subTest(hook):
                got = self.launches(hook)
                self.assertEqual([line for line in got if not line.startswith("python3 -S ")], [])
                self.assertEqual(got[-1:], ["python3 -S %s rc=0" % target])
                self.assertFalse(self.site.exists(), "site を読む python が起動された")

    def test_handoff_remind_with_config_is_without_site(self):
        self.put("python3")
        got = self.launches(BOOTSTRAP + "handoff-remind.sh", config=True)
        self.assertEqual(got, ["python3 -S probe rc=0", "python3 -S handoff_lifecycle.py rc=0"])
        self.assertFalse(self.site.exists(), "site を読む python が起動された")

    def test_broken_candidate_is_skipped(self):
        self.put("python3", broken=True)
        self.put("python")
        for hook in PROBING:
            with self.subTest(hook):
                got = self.launches(hook)
                self.assertEqual(got[0].split()[0], "python3")
                self.assertEqual(got[-1:], ["python -S %s rc=0" % LAUNCHES[hook]])

    def test_windowsapps_candidate_is_not_started(self):
        self.put("python3", broken=True)
        self.put("python")
        for form in STORE_PATHS:
            self.in_store(form, "python3")
            # mixed の形を見分けるのは、今は local-propagation の 3 本だけ
            for hook in LOCAL_PROPAGATION if form == "mixed" else SKIPS_STORE:
                with self.subTest(hook, form=form):
                    self.assertEqual(self.launches(hook), ["python -S probe rc=0", "python -S %s rc=0" % LAUNCHES[hook]])

    def test_only_windowsapps_candidates_means_no_python(self):
        for name in ("python3", "python", "py"):
            self.put(name)
        for hook in SKIPS_STORE:
            self.in_store("mixed" if hook in LOCAL_PROPAGATION else "slash", "python3", "python", "py")
            with self.subTest(hook):
                self.assertEqual(self.launches(hook), [])
                if hook.startswith("session-start") or hook.endswith(SILENT):
                    self.assertEqual(self.out, "")
                else:
                    self.assertIn("python が見つからない", json.loads(self.out)["systemMessage"])


if __name__ == "__main__":
    unittest.main()
