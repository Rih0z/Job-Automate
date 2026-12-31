"""harness_audit.py のテスト（対象の harness の全体を、公式原則の 3 行に分けて監査し、原則ごとの表にする）。

実行: python -m unittest discover -s .claude/skills/skills-audit/scripts/tests -p test_harness_audit.py -v

- 一時ディレクトリに、移植元（本物の部品と script の写し。原則は 6 件）と、対象（架空の harness）を置き、
  main(argv, source_root=移植元, runner=作り物の起動) を直接呼ぶ。モデルは呼ばない。
- 作り物の起動が書く stream-json は、実物の CLI（Claude Code 2.1.358）を合成の file で 2026-12-27 に 1 回動かした
  出力から、使う欄だけを残し、パスを替えた物（下の Runner）。起動の引数を変えた時は、取り直す。
- 期待値は、設計の決まり（場所の表・判定の表・理由の表）から手で書いた。script の値を写していない。
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[5]
SKILL = ".claude/skills/skills-audit"
PROMPT = f"{SKILL}/references/harness-prompt.md"
PARTS = ".claude/skills/handoff-cold-read/scripts/run_cold_read.py"
PRINCIPLES = ".claude/skills/_shared/anthropic-principles"
INSTRUCTIONS = ("claude-md.emphasis-single-line", "rules.paths-only-frontmatter")
ENFORCEMENT = ("hooks.deterministic-zero-exceptions", "settings.strict-json")
REST = ("skills.body-length-guideline", "authoring.concise")
# カタログの順。本物と同じに 3 行の原則を入り交じらせ、行の順と区別できるようにする
IDS = (REST[0], INSTRUCTIONS[0], ENFORCEMENT[0], INSTRUCTIONS[1], REST[1], ENFORCEMENT[1])
BY_ROW = {"instructions": INSTRUCTIONS, "enforcement": ENFORCEMENT, "rest": REST}
ROW_FIELDS = {"name", "done", "record", "model", "counts", "replaced", "gaps", "read"}
MODEL = "claude-test-model"
ANSWER_TEXT = "答えの文は標準出力に出さない"
MASKED = "<伏せた値>"
ARGV = ["claude", "-p", "--model", "opus", "--restricted", "--safe-mode", "--strict-mcp-config", "--tools", "Read",
        "--no-session-persistence", "--output-format", "stream-json", "--verbose"]
REQUIRED = {"ok": ("location",), "gap": ("location", "note", "should"), "na": ("note",), "unseen": ("note",)}
DROP = object()  # この欄を書かない、の印
JUDGED = {"ok": ("達成", "100"), "gap": ("未達", "0"), "na": ("対象なし", "-"), "unseen": ("未実施", "-")}


def M():
    """テストごとに import する（script が無い間は各テストが個別に失敗する）。"""
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    import harness_audit  # noqa: E402
    return harness_audit


def write(path: Path, body) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))


def read_bytes(path: Path, real_open=io.open) -> bytes:
    with real_open(path, "rb") as fh:  # failing_open の間も、試験の側は読める
        return fh.read()


def tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): read_bytes(p) for p in sorted(root.rglob("*")) if p.is_file()}


@contextlib.contextmanager
def failing_open(bad):
    """bad(パス, mode) が真の file だけを、開けないことにする（本物の権限の変更は、環境で効き方が違うため）。"""
    real = io.open

    def fake(path, mode="r", *args, **kwargs):
        if not isinstance(path, int) and bad(str(path).replace("\\", "/"), mode):
            raise PermissionError(13, "開けない", str(path))
        return real(path, mode, *args, **kwargs)

    with mock.patch("builtins.open", fake), mock.patch("io.open", fake):
        yield


def without(name: str):
    """name の命令だけが見つからない環境。"""
    real = shutil.which
    return mock.patch("shutil.which", lambda cmd, *a, **k: None if cmd == name else real(cmd, *a, **k))


def full(identifier: str, **values) -> dict:
    """5 つの欄を全部書いた答え。"""
    return {"id": identifier, "result": "ok", "location": "CLAUDE.md:1", "note": ANSWER_TEXT, "should": ANSWER_TEXT,
            **values}


def answer(identifier: str, result="ok", **values) -> dict:
    """その result に要る欄だけを書いた答え（審査役は、要らない欄を省いてよい）。"""
    needed = {k: v for k, v in full(identifier).items() if k in ("id", *REQUIRED[result])}
    return {**needed, "result": result, **values}


def saved_form(given: dict) -> dict:
    """記録に残る形。省いた欄は空、知らない欄は無い。"""
    return {"location": "", "note": "", "should": "", **given}


def escaped(text: str) -> str:
    """設計 B の 2-3 の決まり（改行と制御文字は空白、記号の前に \\）を、試験の側で手で書いた物。"""
    flat = re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", " ", text)
    return " ".join(re.sub(r"([\\`*_\[\]<>|!&~#])", r"\\\1", flat).split())


class Runner:
    """起動の代わり。渡された物を覚え、決めた stream-json を書く。"""

    def __init__(self, change=None, opened=("CLAUDE.md",), init=None, text=None, code=0, error=None, during=None,
                 no_init=False, result=None):
        self.change, self.opened, self.init, self.text = change or {}, opened, init or {}, text
        self.code, self.error, self.during, self.no_init = code, error, during, no_init
        self.result = {} if result is None else result
        self.calls: list = []

    def __call__(self, argv, cwd, stdin_path, stdout_path) -> int:
        cwd = Path(cwd)
        principles = json.loads((cwd / "principles.json").read_text(encoding="utf-8"))
        self.calls.append({"argv": list(argv), "cwd": cwd, "stdin": Path(stdin_path).read_bytes(),
                           "view": tree(cwd), "top": sorted(p.name for p in cwd.iterdir()), "principles": principles,
                           "outside": [Path(p).resolve().is_relative_to(cwd.resolve())
                                       for p in (stdin_path, stdout_path)]})
        if self.during:
            self.during()
        if self.error:
            raise self.error
        ids = [p["id"] for p in principles]
        text = self.text
        if text is None:
            answers = [answer(i, **self.change.get(i, {})) for i in ids]
            text = json.dumps({"principles": answers}, ensure_ascii=False)
        elif callable(text):
            text = text(ids)
        first = {"type": "system", "subtype": "init", "cwd": str(cwd), "tools": ["Read"], "mcp_servers": [],
                 "model": MODEL, **self.init}
        lines = [] if self.no_init else [{k: v for k, v in first.items() if v is not DROP}]
        # 審査役は必ず一覧と原則を読み、長い file は分けて読むので、どちらも「開いた file の数」に入らない形で出す
        reads = [str(cwd / "files.json"), str(cwd / "principles.json"), *self.opened, *self.opened[:1]]
        for n, item in enumerate(reads):
            path, failed = item if isinstance(item, tuple) else (item, False)
            absolute = path if n < 2 or path.startswith("target/") else str(cwd / "target" / path)
            lines.append({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": f"toolu_{n}", "name": "Read", "input": {"file_path": absolute}}]}})
            lines.append({"type": "user", "message": {"content": [
                {"tool_use_id": f"toolu_{n}", "type": "tool_result", "content": "1\t",
                 **({"is_error": True} if failed else {})}]}})
            lines.append({"type": "rate_limit_event"})
        # 呼び出しの欄はモデルが書くので、誤る事がある（エラーの結果が返る）
        lines.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "toolu_x", "name": "Read", "input": {}}]}})
        lines.append({"type": "user", "message": {"content": [
            {"tool_use_id": "toolu_x", "type": "tool_result", "content": "InputValidationError", "is_error": True}]}})
        # 実物には、Read のほかに、答えの文だけの行と、message の無い種類の行が必ず出る
        lines.append({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}})
        if self.result is not DROP:
            lines.append({"type": "result", "subtype": "success", "is_error": False, "result": text, **self.result})
        Path(stdout_path).write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n",
                                     encoding="utf-8")
        return self.code


class HarnessAudit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.source = self.tmp / "source"
        for rel in (PARTS, ".claude/skills/handoff-cold-read/criteria/cold-read.json"):
            write(self.source / rel, (REPO / rel).read_bytes())
        write(self.source / PROMPT, "作り物の依頼文\n")
        for identifier in IDS:
            write(self.source / PRINCIPLES / f"{identifier}.json",
                  (REPO / PRINCIPLES / f"{identifier}.json").read_bytes())
        self.write_index(IDS)
        self.target = self.tmp / "target"
        write(self.target / "CLAUDE.md", "一行目\n二行目\n")
        write(self.target / ".claude/settings.json", '{"env": {"A": "x"}}\n')
        self.workroot = self.tmp / "os-temp"  # OS の一時ディレクトリの代わり（残り物を数えるため）
        self.workroot.mkdir()
        patch = mock.patch.object(tempfile, "tempdir", str(self.workroot))
        patch.start()
        self.addCleanup(patch.stop)

    def write_index(self, ids):
        index = json.loads((REPO / PRINCIPLES / "index.json").read_text(encoding="utf-8"))
        index["practices"] = list(ids)
        write(self.source / PRINCIPLES / "index.json", json.dumps(index, ensure_ascii=False))

    # ---- 道具
    def call(self, *argv, runner=None, target=None):
        before = tree(self.target)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = M().main([str(a) for a in argv], source_root=str(self.source), runner=runner)
            except SystemExit as e:
                code = e.code
        out, err = out.getvalue(), err.getvalue()
        flat = (out + err).replace("\\\\", "/").replace("\\", "/")
        self.assertNotIn(self.tmp.as_posix(), flat, "絶対パスを出さない")
        self.assertNotIn(self.tmp.resolve().as_posix(), flat, "絶対パスを出さない")
        self.assertNotIn(ANSWER_TEXT, out + err, "答えの文を出さない")
        self.assertNotIn("一行目", out + err, "対象の中身を出さない")
        if not getattr(self, "target_changes", False):
            self.assertEqual(tree(self.target), before, "対象を変えない")
        return code, out, err

    def run_row(self, row="instructions", runner=None, **kwargs):
        runner = runner or Runner(**kwargs)
        code, out, err = self.call("run", "--target", self.target, "--row", row, runner=runner)
        self.assertEqual(code, 0, err)
        self.last = runner
        return json.loads(out)

    def run_all(self, **kwargs):
        return {row: self.run_row(row, **kwargs) for row in BY_ROW}

    def status(self) -> dict:
        code, out, err = self.call("status", "--target", self.target, runner=self.never)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def done(self) -> set:
        return {r["name"] for r in self.status()["rows"] if r["done"]}

    def skipped(self) -> dict:
        items = self.status()["skipped"]
        self.assertEqual(len({i["path"] for i in items}), len(items), "同じ物を 2 回出さない")
        return {i["path"].rstrip("/"): i["reason"] for i in items}

    def never(self, *_):
        self.fail("審査役を起動した")

    def view(self) -> dict:
        """審査役に渡った写し（対象からの相対パス → 中身）。"""
        self.run_row()
        return {k[len("target/"):]: v for k, v in self.last.calls[0]["view"].items() if k.startswith("target/")}

    def files_json(self) -> dict:
        return json.loads(self.last.calls[0]["view"]["files.json"].decode("utf-8"))

    def record(self, row="instructions") -> Path:
        return self.source / next(r["record"] for r in self.status()["rows"] if r["name"] == row)

    def assert_failed(self, got, reason) -> None:
        code, out, err = got
        self.assertNotEqual(code, 0)
        self.assertEqual(out, "")
        lines = [x for x in err.splitlines() if x.startswith("error: ")]
        self.assertEqual(len(lines), 1, err)
        self.assertIn(reason, lines[0])

    def assert_no_leftover(self):
        self.assertEqual(list(self.workroot.iterdir()), [])

    # 1
    def test_01_原則の全件が_どれか1つの行だけに入る(self):
        real, _ = M().load_catalog(REPO / PRINCIPLES)
        rows = M().split_rows(real)
        self.assertEqual(list(rows), ["instructions", "enforcement", "rest"])
        flat = [i for ids in rows.values() for i in ids]
        self.assertEqual(sorted(flat), sorted(real["order"]))
        kinds = real["by_kind"]
        self.assertEqual(set(rows["instructions"]), set(kinds["claude-md"] + kinds["rules"]))
        self.assertEqual(set(rows["enforcement"]), set(kinds["settings"] + kinds["hooks"] + kinds["permissions"]))
        with self.subTest("どの区分にも無い原則は rest"):
            rows = M().split_rows({**real, "order": real["order"] + ["newkind.example"]})
            self.assertEqual([k for k, v in rows.items() if "newkind.example" in v], ["rest"])

    # 2
    def test_02_決めた場所の決めた物だけが写しに入り_見ない物が決めた理由で出る(self):
        both = lambda *names: [p + n for p in ("", "packages/a/") for n in names]  # noqa: E731  ルートと下位
        kinds = ("skills", "agents", "rules", "hooks", "commands", "output-styles", "workflows")
        # 場所ごとに、入る物と、入らない規則（clone・unlisted・.local.・どこにも出さない）の全部の組を置く
        inside = both("CLAUDE.md", "AGENTS.md", ".mcp.json", ".claude/settings.json", ".claude/.gitignore",
                      ".claude/notes.md") + [".gitignore", "README.md", "REVIEW.md"]
        inside += both(*[f".claude/{d}/{deep}f{e}" for d in kinds for deep in ("", "x/", "x/y/")
                         for e in (".md", ".py", ".sh", ".ps1", ".js", ".mjs", ".cjs", ".ts")])
        unlisted = both("CLAUDE.local.md", ".claude/.env", ".claude/settings.local.json", ".claude/other.json",
                        ".claude/run.py", ".claude/notes.local.md", ".claude/skills/x/.mcp.json",
                        *[f".claude/{d}/{deep}{name}" for d in kinds for deep in ("", "x/")
                          for name in ("data.json", "key.pem", ".gitignore", "a.local.md", "a.local.py")])
        folders = both(".claude/docs", ".claude-plugin", ".claude/skills/a.local.d")
        clones = both("vendor/lib", *[f".claude/{d}/c" for d in kinds])
        worktrees = both("vendor/worktree", ".claude/skills/w")
        silent = ["packages/a/README.md", "packages/a/.gitignore", "packages/a/REVIEW.md", ".env", "src/app.py",
                  "src/app.local.ts", ".git/CLAUDE.md"]
        silent += both(*[f"{name}/CLAUDE.md" for name in ("node_modules", ".tmp", "__pycache__")],
                       *[f".claude/{d}/{deep}{name}/f.md" for d in kinds for deep in ("", "x/")
                         for name in ("node_modules", ".tmp", "__pycache__")])
        for rel in inside + unlisted + silent:
            write(self.target / rel, "{}\n" if rel.endswith(".json") else f"{rel}\n")
        for rel in folders:
            write(self.target / rel / "CLAUDE.md", "中に入らない\n")
        for rel in clones:
            write(self.target / rel / ".git/HEAD", "ref\n")
        for rel in worktrees:
            write(self.target / rel / ".git", "gitdir: x\n")
        for rel in clones + worktrees:
            write(self.target / rel / "CLAUDE.md", "別のリポジトリの中\n")
        nested = ".claude/skills/x/.claude/settings.json"
        write(self.target / nested, "{}\n")
        raw = {"CLAUDE.md": b"a\r\nb\r\n", ".claude/hooks/x/f.py": b"\xff\xfe\x80 not utf-8"}
        for rel, body in raw.items():
            write(self.target / rel, body)

        view = self.view()
        self.assertEqual(set(view), set(inside))
        for rel, body in raw.items():
            self.assertEqual(view[rel], body)
        self.assertEqual(self.skipped(), {**{x: "unlisted" for x in unlisted + folders + [nested]},
                                          **{x: "clone" for x in clones + worktrees}})
        self.assertEqual({(i["path"].rstrip("/"), i["reason"]) for i in self.files_json()["skipped"]},
                         set(self.skipped().items()))

    # 3
    def test_03_linkの先は写さず_linkで出る(self):
        outside = self.tmp / "outside"
        write(outside / "CLAUDE.md", "外の中身\n")
        write(outside / "d/CLAUDE.md", "外の中身\n")
        write(self.target / "real/CLAUDE.md", "中の中身\n")

        def link(name, to, folder):
            path = self.target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.symlink(to, path, target_is_directory=folder)
                return True
            except (OSError, NotImplementedError):
                return False

        def junction(name, to):
            if os.name != "nt":
                return False
            path = self.target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            return subprocess.run(["cmd", "/c", "mklink", "/J", str(path), str(to)], capture_output=True).returncode == 0

        cases = {}
        for place, base in (("外", outside), ("中", self.target / "real")):
            key = "out" if place == "外" else "in"
            cases[f"file・{place}"] = (f"{key}-file/CLAUDE.md", link(f"{key}-file/CLAUDE.md", base / "CLAUDE.md", False))
            cases[f"directory・{place}"] = (f"{key}-dir", link(f"{key}-dir", base, True))
            cases[f"junction・{place}"] = (f"{key}-junction", junction(f"{key}-junction", base))
            for name in (".claude/rules/{}.md", ".claude/{}.md", "packages/{}/.claude/hooks/x.md"):
                name = name.format(key)
                cases[f"{name}・file"] = (name, link(name, base / "CLAUDE.md", False))
            for name in (".claude/skills/{}-{}", ".claude/rules/x/{}-{}", "packages/{}-{}/.claude"):
                cases[f"{name}・directory・{place}"] = (name.format(key, "d"), link(name.format(key, "d"), base, True))
                cases[f"{name}・junction・{place}"] = (name.format(key, "j"), junction(name.format(key, "j"), base))
        made = {name for name, ok in cases.values() if ok}
        self.assertTrue(made or os.name != "nt", "junction は Windows で必ず作れる")
        view, skipped = self.view(), self.skipped()
        for label, (name, ok) in cases.items():
            with self.subTest(label):
                if not ok:
                    self.skipTest("この環境では作れない")
                self.assertEqual(skipped.get(name), "link")
                self.assertFalse([k for k in view if k == name or k.startswith(name + "/")])
        self.assertIn("real/CLAUDE.md", view)

        alias = self.tmp / "alias"  # 対象そのものを link で指しても、中の物は link と見ない
        if link("../alias", self.target, True) or junction("../alias", self.target):
            with self.subTest("対象が link"):
                code, out, err = self.call("status", "--target", alias, runner=self.never)
                self.assertEqual((code, json.loads(out or "null")), (0, self.status()), err)

    # 4
    def test_04_伏せる欄の値は_どれも写しに入らない(self):
        def check(rel, text, secrets, expected):
            write(self.target / rel, text)
            body = self.view()[rel]
            for s in secrets:
                self.assertNotIn(s.encode("utf-8"), body)
            self.assertEqual(body, expected if isinstance(expected, bytes) else expected.encode("utf-8"))
            entry = next(f for f in self.files_json()["files"] if f["path"] == rel)
            self.assertEqual(entry["masked"], body.count(MASKED.encode("utf-8")))

        m = json.dumps(MASKED, ensure_ascii=False)
        cases = {
            "settings の env と headers": (
                ".claude/settings.json", '{"env": {"A": "s1"},\n "hooks": {"H": [{"headers": {"X": "s2"}}]}}\n',
                ("s1", "s2"), f'{{"env": {{"A": {m}}},\n "hooks": {{"H": [{{"headers": {{"X": {m}}}}}]}}}}\n'),
            ".mcp.json の 4 つの欄": (
                ".mcp.json", '{"mcpServers": {"s": {"command": "npx", "args": ["-k", "s1"], "url": "s2",'
                             ' "env": {"A": "s3"}, "headers": {"B": "s4"}}}}',
                ("-k", "s1", "s2", "s3", "s4"),
                f'{{"mcpServers": {{"s": {{"command": "npx", "args": [{m}, {m}], "url": {m},'
                f' "env": {{"A": {m}}}, "headers": {{"B": {m}}}}}}}}}'),
            "入れ子・数・真偽・null": (
                ".claude/settings.json", '{"env": {"A": {"b": ["s1", {"c": 70707}]}, "D": true, "E": null}, "k": "v"}',
                ("s1", "70707", "true", "null"),
                f'{{"env": {{"A": {{"b": [{m}, {{"c": {m}}}]}}, "D": {m}, "E": {m}}}, "k": "v"}}'),
            "エスケープで書いた欄の名前と値": (
                ".claude/settings.json", '{"\\u0065nv": {"A": "s\\u0031\\"q"}}', ("s\\u0031",),
                f'{{"\\u0065nv": {{"A": {m}}}}}'),
            "重なった欄の両方": (
                ".claude/settings.json", '{"env": {"A": "s1"}, "env": {"A": "s2"}}', ("s1", "s2"),
                f'{{"env": {{"A": {m}}}, "env": {{"A": {m}}}}}'),
            "欄の値そのものが文字列": (".claude/settings.json", '{"env": "s1", "k": 1}', ("s1",), f'{{"env": {m}, "k": 1}}'),
            "下位の settings.json": (
                "packages/a/.claude/settings.json", '{"env": {"A": "s1"}}', ("s1",), f'{{"env": {{"A": {m}}}}}'),
            "下位の .mcp.json の 4 つの欄": (
                "packages/a/.mcp.json", '{"mcpServers": {"s": {"args": ["s1"], "url": "s2", "env": {"A": "s3"},'
                                        ' "headers": {"B": "s4"}}}}', ("s1", "s2", "s3", "s4"),
                f'{{"mcpServers": {{"s": {{"args": [{m}], "url": {m}, "env": {{"A": {m}}},'
                f' "headers": {{"B": {m}}}}}}}}}'),
            ".mcp.json の入れ子・数・真偽・null": (
                ".mcp.json", '{"mcpServers": {"s": {"args": [70707, true, null, {"a": ["s1"]}], "url": null,'
                             ' "env": {"A": 80808, "B": {"c": false}}, "headers": 90909}}}',
                ("s1", "70707", "80808", "90909", "true", "false", "null"),
                f'{{"mcpServers": {{"s": {{"args": [{m}, {m}, {m}, {{"a": [{m}]}}], "url": {m},'
                f' "env": {{"A": {m}, "B": {{"c": {m}}}}}, "headers": {m}}}}}}}'),
            ".mcp.json のエスケープで書いた欄の名前と値": (
                ".mcp.json", '{"mcpServers": {"s": {"\\u0061rgs": ["s\\u0031"], "\\u0075rl": "s\\u0032",'
                             ' "\\u0065nv": {"A": "s\\u0033"}}}}', ("s\\u0031", "s\\u0032", "s\\u0033"),
                f'{{"mcpServers": {{"s": {{"\\u0061rgs": [{m}], "\\u0075rl": {m}, "\\u0065nv": {{"A": {m}}}}}}}}}'),
            ".mcp.json の重なった欄の両方": (
                ".mcp.json", '{"mcpServers": {"s": {"args": ["s1"], "args": ["s2"], "url": "s3", "url": "s4",'
                             ' "env": {"A": "s5"}, "env": {"A": "s6"}}}}', ("s1", "s2", "s3", "s4", "s5", "s6"),
                f'{{"mcpServers": {{"s": {{"args": [{m}], "args": [{m}], "url": {m}, "url": {m},'
                f' "env": {{"A": {m}}}, "env": {{"A": {m}}}}}}}}}'),
            ".mcp.json の BOM は残る": (
                ".mcp.json", "\ufeff" + '{"mcpServers": {"s": {"args": ["s1"], "url": "s2", "env": {"A": "s3"}}}}\r\n',
                ("s1", "s2", "s3"),
                "\ufeff" + f'{{"mcpServers": {{"s": {{"args": [{m}], "url": {m}, "env": {{"A": {m}}}}}}}}}\r\n'),
            "BOM は残る": (".claude/settings.json", "\ufeff" + '{"env": {"A": "s1"}}\r\n', ("s1",),
                         "\ufeff" + f'{{"env": {{"A": {m}}}}}\r\n'),
            "ほかの欄の同じ文字列は残る": (
                ".claude/settings.json", '{"env": {"A": "command"}, "hooks": {"H": [{"type": "command", "url": "u"}]}}',
                (), f'{{"env": {{"A": {m}}}, "hooks": {{"H": [{{"type": "command", "url": "u"}}]}}}}'),
            "settings の args と url は残る": (
                ".claude/settings.json", '{"args": ["a"], "url": "u"}', (), '{"args": ["a"], "url": "u"}'),
        }
        for label, case in cases.items():
            with self.subTest(label):
                check(*case)

        broken = {"空の file": "", "途中で切れた": '{"env": {"A": "s1"', "余分なコンマ": '{"env": {"A": "s1"},}',
                  "深すぎる入れ子": '{"env": ' + "[" * 200000 + "]" * 200000 + "}", "UTF-8 でない": b'{"env": "\xff"}'}
        for rel in (".claude/settings.json", ".mcp.json", "packages/a/.claude/settings.json", "packages/a/.mcp.json"):
            for label, body in broken.items():
                with self.subTest(f"{rel}・{label}"):
                    write(self.target / rel, body)
                    self.assertNotIn(rel, self.view())
                    self.assertEqual(self.skipped()[rel], "broken-json")

    # 5
    def test_05_写す物_見ない物_基準が変わった行だけが未実施になる(self):
        everything = set(BY_ROW)
        principle = self.source / PRINCIPLES / f"{ENFORCEMENT[0]}.json"

        def edit(path, keys, value):
            data = json.loads(path.read_text(encoding="utf-8"))
            holder = data
            for key in keys[:-1]:
                holder = holder[key]
            holder[keys[-1]] = value
            write(path, json.dumps(data, ensure_ascii=False))

        def redate():
            index = self.source / PRINCIPLES / "index.json"
            sources = json.loads(index.read_text(encoding="utf-8"))["sources"]
            edit(index, ("sources",), [{**source, "retrieved_on": "2026-01-01"} for source in sources])

        def rename(old, new):
            path = self.target / old
            path.rename(path.with_name(new))

        write(self.target / "sub/CLAUDE.md", "名前を替える\n")
        write(self.target / ".claude/run.log", "名前を替える\n")
        # 基準の hash は、審査役に渡す原則の欄の全部から作る。1 つずつ変えて見る
        fields = {("statement",): "変えた文", ("ext", "applies_to"): ["agent-skills"],
                  ("ext", "official_normativity"): "requirement", ("ext", "normativity_note"): "足した注記",
                  ("evidence", 0, "locator"): "https://example.invalid/a",
                  ("ext", "additional_section_urls"): ["https://example.invalid/b"], ("check",): "変えた check",
                  ("evidence", 0, "quote"): "変えた引用"}
        cases = {
            **{f"enforcement の原則の {k[-1]}": (lambda k=k, v=v: edit(principle, k, v), everything - {"enforcement"})
               for k, v in fields.items()},
            "写す file の名前だけ": (lambda: rename("sub/CLAUDE.md", "AGENTS.md"), set()),
            "見ない物の名前だけ": (lambda: rename(".claude/run.log", "run2.log"), set()),
            "伏せる値だけ": (lambda: write(self.target / ".claude/settings.json", '{"env": {"A": "y"}}\n'), everything),
            "写す file の中身": (lambda: write(self.target / "CLAUDE.md", "変えた\n"), set()),
            "写す file が増えた": (lambda: write(self.target / "AGENTS.md", "足した\n"), set()),
            "見ない物が増えた": (lambda: write(self.target / ".claude/data.json", "{}"), set()),
            "依頼文": (lambda: write(self.source / PROMPT, "変えた依頼文\n"), set()),
            "原則の取得日": (redate, everything),
            "対象のほかの file": (lambda: write(self.target / "src/app.py", "x = 1\n"), everything),
        }
        for label, (change, expected) in cases.items():
            with self.subTest(label):
                self.run_all()
                self.assertEqual(self.done(), everything)
                change()
                self.assertEqual(self.done(), expected)
                for row in self.status()["rows"]:
                    if not row["done"]:  # 古い記録の値を、今の結果として出さない
                        self.assertEqual(row, {**dict.fromkeys(ROW_FIELDS), "name": row["name"], "done": False})
        for label, change in {
            "監査の途中で対象が変わる": lambda: write(self.target / "CLAUDE.md", "途中で変えた\n"),
            "監査の途中で基準が変わる": lambda: write(self.source / PROMPT, "途中で変えた依頼文\n"),
        }.items():
            with self.subTest(label):
                self.target_changes = True
                self.run_row(runner=Runner(during=change))
                self.target_changes = False
                self.assertNotIn("instructions", self.done())
                self.run_row()
                self.assertIn("instructions", self.done())

    # 6
    def test_06_起動の前の失敗では_起動せずに断る(self):
        outer = self

        def sized(limit):
            return mock.patch.object(M(), "MAX_BYTES", limit)

        with self.subTest("上限の値"):
            self.assertIn(M().MAX_BYTES, (100 * 1000 ** 2, 100 * 1024 ** 2), "100 MB")
        source_sizes = sum((self.target / k).stat().st_size for k in ("CLAUDE.md", ".claude/settings.json"))
        write(self.target / "src/app.py", "x" * 1000)  # 写さない物は、大きさに数えない
        write(self.target / ".claude/data.json", "x" * 1000)
        with self.subTest("ちょうどの大きさは通る"), sized(source_sizes):
            self.run_row()

        def moved(rel):
            @contextlib.contextmanager
            def cm():
                path = outer.source / rel
                body = path.read_bytes()
                path.unlink()
                try:
                    yield
                finally:
                    write(path, body)
            return cm()

        def rewritten(rel, body):
            @contextlib.contextmanager
            def cm():
                path = outer.source / rel
                old = path.read_bytes()
                write(path, body)
                try:
                    yield
                finally:
                    write(path, old)
            return cm()

        @contextlib.contextmanager
        def no_git():  # 調べ方（which か、動かしてみるか）は設計が決めていないので、どちらでも見つからなくする
            with without("git"), mock.patch.dict(os.environ, {"PATH": str(outer.workroot)}):
                yield

        def temp_at(path):
            path.mkdir(parents=True, exist_ok=True)
            return mock.patch.object(tempfile, "tempdir", str(path))

        @contextlib.contextmanager
        def locked_folder():  # 一覧の取り方（scandir か listdir か）は設計が決めていないので、両方を失敗させる
            def failing(real):
                def fake(path=".", *a):
                    if str(path).replace("\\", "/").endswith("target/locked"):
                        raise PermissionError(13, "開けない", str(path))
                    return real(path, *a)
                return fake

            with mock.patch("os.scandir", failing(os.scandir)), mock.patch("os.listdir", failing(os.listdir)):
                yield

        worktree = self.tmp / "worktree"
        worktree.mkdir()
        subprocess.run(["git", "init", "-q", str(worktree)], check=True, capture_output=True)
        write(self.target / "locked/keep.txt", "x\n")
        index = f"{PRINCIPLES}/index.json"
        first = f"{PRINCIPLES}/{IDS[0]}.json"
        nothing = contextlib.nullcontext
        both = {  # status と run の両方で断る
            "無い対象": (nothing(), "対象を読めない", self.tmp / "none"),
            "file を指す対象": (nothing(), "対象を読めない", self.target / "CLAUDE.md"),
            "空の対象": (nothing(), "対象を読めない", ""),
            "読めない file": (failing_open(lambda p, m: p.endswith("target/CLAUDE.md") and "r" in m), "対象を読めない", None),
            "読めないディレクトリ": (locked_folder(), "対象を読めない", None),
            "1 バイト超える": (sized(source_sizes - 1), "対象が大きすぎる", None),
            "依頼文が無い": (moved(PROMPT), "基準を読めない", None),
            "index が無い": (moved(index), "基準を読めない", None),
            "原則が無い": (moved(first), "基準を読めない", None),
            "index が壊れている": (rewritten(index, "{"), "基準を読めない", None),
            "原則が壊れている": (rewritten(first, "{"), "基準を読めない", None),
            "index の欄が無い": (rewritten(index, "{}"), "基準を読めない", None),
            "原則の欄が無い": (rewritten(first, "{}"), "基準を読めない", None),
        }
        only_run = {
            "部品の file が無い": (moved(PARTS), "起動の部品が無い", None),
            "部品の名前が無い": (rewritten(PARTS, "PREFIX = 'x-'\n"), "起動の部品が無い", None),
            "git が無い": (no_git(), "起動の部品が無い", None),
            "置き場が対象の下": (temp_at(self.target / "locked"), "置き場を作れない", None),
            "置き場が git の作業ツリーの中": (temp_at(worktree / "t"), "置き場を作れない", None),
            "写しを書けない": (failing_open(lambda p, m: "/view/" in p and "r" not in m), "置き場を作れない", None),
            "置き場を作る所で失敗": (mock.patch("tempfile.mkdtemp", side_effect=PermissionError(13, "x", str(self.workroot))),
                           "置き場を作れない", None),
            "想定外": (mock.patch("tempfile.mkdtemp", side_effect=ZeroDivisionError), "想定外（ZeroDivisionError）", None),
        }
        for label, (condition, reason, target) in {**both, **only_run}.items():
            commands = [["run", "--row", "instructions"]] + ([["status"]] if label in both else [])
            with condition:
                for command in commands:
                    with self.subTest(f"{label}・{command[0]}"):
                        got = self.call(*command, "--target", self.target if target is None else target, runner=self.never)
                        self.assert_failed(got, reason)
                if reason == "起動の部品が無い":
                    with self.subTest(f"{label}・status と summary は動く"):
                        self.assertEqual(set(self.summary()[0]["not_run"]), set(BY_ROW) - self.done())
            self.assert_no_leftover()
            self.assertEqual(list(worktree.rglob("skills-audit-*")) + list(self.target.rglob("skills-audit-*")), [])
        for label, argv in {"知らない行": ["run", "--target", self.target, "--row", "other"],
                            "行の抜け": ["run", "--target", self.target], "対象の抜け": ["status"]}.items():
            with self.subTest(label):
                code, out, err = self.call(*argv, runner=self.never)
                self.assertNotEqual(code, 0)
                self.assertEqual(out, "")
                self.assertIn("usage:", err)

    def test_06b_起動の部品が無い環境では_3行とも合格に数えず_要る物の名前を知らせる(self):
        (self.source / PARTS).unlink()
        for row in BY_ROW:
            code, out, err = self.call("run", "--target", self.target, "--row", row, runner=self.never)
            self.assert_failed((code, out, err), "起動の部品が無い")
            self.assertIn("handoff-cold-read", err)
            self.assertIn("未実施", err)
        got, text = self.summary()
        self.assertEqual((got["complete"], got["not_run"]), (False, list(BY_ROW)))
        rows = self.assert_table(got, text, dict.fromkeys(IDS, "unseen"), None)
        for row, members in BY_ROW.items():
            for i in members:
                self.assertIn(f"監査していない（{row}）", rows[i][3])

    # 7
    def test_07_起動の後の失敗では_前の記録が残り_写しが残らない(self):
        self.run_row()
        path = self.record()
        before = path.read_bytes()
        one = lambda ids: json.dumps({"principles": [full(i) for i in ids]}, ensure_ascii=False)  # noqa: E731
        nothing = contextlib.nullcontext
        # 例外の文には、出力の絶対パスや答えの文が入りうる（call() が、どちらも出ない事を見る）
        leak = f"{ANSWER_TEXT} {self.tmp.as_posix()}/out.jsonl"
        cases = {
            "0 以外で終わる": (Runner(code=1), "起動できない", nothing()),
            "claude が無い": (None, "起動できない", without("claude")),
            "時間切れ": (Runner(error=TimeoutError(leak)), "時間切れ", nothing()),
            "起動の OSError": (Runner(error=PermissionError(13, ANSWER_TEXT, str(self.tmp / "claude"))), "起動できない",
                            nothing()),
            "道具が多い": (Runner(init={"tools": ["Read", "Bash"]}), "制限が効いていない", nothing()),
            "MCP がある": (Runner(init={"mcp_servers": [{"name": "x"}]}), "制限が効いていない", nothing()),
            "cwd が違う": (Runner(init={"cwd": str(self.tmp)}), "制限が効いていない", nothing()),
            "init の行が無い": (Runner(no_init=True), "制限が効いていない", nothing()),
            **{f"init の {label}": (Runner(init=init), "制限が効いていない", nothing()) for label, init in {
                "tools が無い": {"tools": DROP}, "tools が空": {"tools": []}, "tools が文字列": {"tools": "Read"},
                "tools が別の 1 つ": {"tools": ["Bash"]}, "tools が null": {"tools": None},
                "model が null": {"model": None}, "model が数": {"model": 1}, "model が空": {"model": ""},
                "cwd が null": {"cwd": None}, "cwd が数": {"cwd": 1},
                "mcp_servers が無い": {"mcp_servers": DROP}, "mcp_servers が null": {"mcp_servers": None},
                "cwd が無い": {"cwd": DROP}, "model が無い": {"model": DROP}}.items()},
            "result の行が無い": (Runner(result=DROP), "答えの形", nothing()),
            "result がエラー": (Runner(result={"is_error": True}), "答えの形", nothing()),
            "principles が無い": (Runner(text="{}"), "答えの形", nothing()),
            "JSON でない": (Runner(text="答え"), "答えの形", nothing()),
            "前に文がある": (Runner(text=lambda ids: "答えです。" + one(ids)), "答えの形", nothing()),
            "object でない": (Runner(text="[]"), "答えの形", nothing()),
            "principles が配列でない": (Runner(text='{"principles": {}}'), "答えの形", nothing()),
            "欄の重なり": (Runner(text='{"principles": [], "principles": []}'), "答えの形", nothing()),
            "記録を書けない": (Runner(), "記録を書けない", mock.patch("os.replace", side_effect=PermissionError(13, "x"))),
            "想定外": (Runner(error=KeyError(leak)), "想定外（KeyError）", nothing()),
        }
        for label, (runner, reason, condition) in cases.items():
            with self.subTest(label):
                with condition:
                    self.assert_failed(
                        self.call("run", "--target", self.target, "--row", "instructions", runner=runner), reason)
                self.assertEqual(path.read_bytes(), before)
                self.assert_no_leftover()

    # 8
    def test_08_一時ディレクトリを消せない時は_名前が標準エラーに出る(self):
        for label, runner, ok in (("成功", Runner(), True), ("失敗", Runner(code=1), False)):
            with self.subTest(label), mock.patch("shutil.rmtree", side_effect=PermissionError(13, "x")), \
                    mock.patch("time.sleep"):
                before = set(self.workroot.iterdir())
                code, _, err = self.call("run", "--target", self.target, "--row", "instructions", runner=runner)
                self.assertEqual(code == 0, ok)
                left = [p.name for p in set(self.workroot.iterdir()) - before]
                self.assertEqual(len(left), 1)
                self.assertRegex(left[0], r"^skills-audit-")
                self.assertIn(left[0], err)
        self.assertEqual(self.done(), {"instructions"})

    # 9
    def test_09_審査役は_決めた引数で_写しだけの場所で起動される(self):
        write(self.target / ".claude/data.json", "{}")
        # 省いてよい欄（注記・追加の節）は、持つ原則と持たない原則の両方を渡す
        path = self.source / PRINCIPLES / f"{ENFORCEMENT[1]}.json"
        extra = {"normativity_note": "注記", "additional_section_urls": ["https://example.invalid/a", "https://example.invalid/b"]}
        data = json.loads(path.read_text(encoding="utf-8"))
        data["ext"].update(extra)
        write(path, json.dumps(data, ensure_ascii=False))
        self.run_row("enforcement")
        self.assertEqual(len(self.last.calls), 1)
        call = self.last.calls[0]
        self.assertEqual(call["argv"], ARGV)
        self.assertEqual(call["cwd"].name, "view")
        self.assertRegex(call["cwd"].parent.name, r"^skills-audit-")
        self.assertEqual(call["cwd"].parent.parent.resolve(), self.workroot.resolve())
        self.assertEqual(call["top"], ["files.json", "principles.json", "target"])
        self.assertEqual(call["outside"], [False, False], "依頼文と出力は写しの外")
        self.assertEqual(call["stdin"], (self.source / PROMPT).read_bytes())
        files = self.files_json()
        self.assertEqual({f["path"]: (f["lines"], f["masked"]) for f in files["files"]},
                         {"CLAUDE.md": (2, 0), ".claude/settings.json": (1, 1)})
        self.assertEqual([(s["path"], s["reason"]) for s in files["skipped"]], [(".claude/data.json", "unlisted")])
        self.assertEqual({frozenset(f) for f in files["files"]}, {frozenset({"path", "lines", "masked"})})
        lines = call["view"]["files.json"].decode("utf-8").splitlines()
        self.assertGreaterEqual(len(lines), 3, "要素ごとに改行する")
        self.assertEqual([p["id"] for p in call["principles"]], list(ENFORCEMENT))
        self.assertGreaterEqual(len(call["view"]["principles.json"].decode("utf-8").splitlines()), len(ENFORCEMENT))
        for given in call["principles"]:
            real = json.loads((self.source / PRINCIPLES / f"{given['id']}.json").read_text(encoding="utf-8"))
            ext, evidence = real["ext"], real["evidence"][0]
            self.assertEqual(given, {
                "id": real["id"], "statement": real["statement"],
                "applies_to": sorted(ext["applies_to"]), "normativity": ext["official_normativity"],
                "normativity_note": ext.get("normativity_note", ""), "section_url": evidence["locator"],
                "additional_section_urls": ext.get("additional_section_urls", []), "check": real["check"],
                "quote": evidence["quote"]})

    def test_09b_依頼文の場所の表が_scriptの定数と同じ(self):
        self.assertTrue((REPO / PROMPT).is_file(), "依頼文がある")
        text = (REPO / PROMPT).read_text(encoding="utf-8")
        table = re.search(r"\| 場所 \| 入れる物 \|\n\|[-| ]+\|\n((?:\|.*\|\n)+)", text).group(1)
        cells = [[set(re.findall(r"`([^`]+)`", c)) for c in line.strip("|").split("|")]
                 for line in table.splitlines()]
        self.assertEqual(len(cells), 4)
        places = {k: set(v) for k, v in M().PLACES.items()}
        self.assertEqual(cells[0][1], places["anywhere"])
        self.assertEqual(cells[1][1], places["root"])
        self.assertEqual({x for x in cells[2][1] if x != "*.md"}, places["dot_claude"])
        self.assertEqual(cells[3][0] - {".claude/"}, places["folders"])
        self.assertEqual({e for x in cells[3][1] for e in x.split()}, places["extensions"])

    # 10
    def test_10_本物の起動の部品を_名前を替えて使える(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("own_cold_read", self.source / PARTS)
        own = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(own)
        parts = M().load_parts(self.source)
        for name in ("make_workdir", "remove_workdir", "default_runner", "last_text", "last_result"):
            self.assertTrue(callable(getattr(parts, name, None)), name)
        self.assertEqual(parts.PREFIX, "skills-audit-")
        self.assertEqual(own.PREFIX, "handoff-cold-read-")
        work = parts.make_workdir(self.target)
        self.assertRegex(work.name, r"^skills-audit-")
        parts.remove_workdir(work, work)
        self.assertFalse(work.exists())

        with self.subTest("起動の関数を渡さない時は、部品の起動を使う"):
            old = (self.source / PARTS).read_bytes()
            write(self.source / PARTS, old + b"\n\ndef default_runner(*args, **kwargs):\n    raise TimeoutError\n")
            real = shutil.which  # claude が入っていない環境（CI）でも、起動の所まで進める
            with mock.patch("shutil.which", lambda cmd, *a, **k: cmd if cmd == "claude" else real(cmd, *a, **k)):
                self.assert_failed(self.call("run", "--target", self.target, "--row", "instructions"), "時間切れ")
            write(self.source / PARTS, old)

        with self.subTest("部品の注意は標準エラーに出る"):
            runner = Runner(during=lambda: print("部品の注意"))
            code, out, err = self.call("run", "--target", self.target, "--row", "instructions", runner=runner)
            self.assertEqual(code, 0, err)
            self.assertNotIn("部品の注意", out)
            self.assertIn("部品の注意", err)

    # 11
    def test_11_形の違う答えは_その原則だけが未実施になる(self):
        bad, good = INSTRUCTIONS

        def text(*items):
            return json.dumps({"principles": list(items)}, ensure_ascii=False)

        def check(items, replaced, expected=None):
            row = self.run_row(runner=Runner(text=text(*items, answer(good), answer("unknown.id"))))
            self.assertEqual((row["done"], row["replaced"]), (not replaced, int(replaced)))
            saved = json.loads((self.source / row["record"]).read_text(encoding="utf-8"))
            by_id = {p["id"]: p for p in saved["principles"]}
            self.assertEqual(sorted(p["id"] for p in saved["principles"]), sorted(INSTRUCTIONS))
            self.assertEqual(by_id[good], saved_form(answer(good)))
            self.assertEqual({type(v) for v in by_id[bad].values()}, {str}, "替えても、文字列でない値を残さない")
            if replaced:
                self.assertEqual(row["counts"], {"ok": 1, "gap": 0, "na": 0, "unseen": 1})
                self.assertEqual(by_id[bad]["result"], "unseen")
                self.assertTrue(by_id[bad]["note"].strip())
                self.assertNotEqual(by_id[bad]["note"].strip(), ANSWER_TEXT, "使えない答えの文でなく、理由を書く")
                self.assertEqual(self.status()["rows"][0], row, "替えた物のある記録の値も出す")
                self.assertNotIn("instructions", self.done())
            else:
                # 要らない欄の前後の空白と、na・unseen の location を残すかは、設計が決めていない
                loose = {"location"} if expected["result"] in ("na", "unseen") else set()
                shape = lambda p: {k: v.strip() for k, v in p.items() if k not in loose}  # noqa: E731
                self.assertEqual(set(by_id[bad]), {"id", "result", "location", "note", "should"})
                self.assertEqual(shape(by_id[bad]), shape(expected))

        cases = {
            "抜け": [], "重なり": [full(bad), full(bad)],
            "知らない result": [full(bad, result="pass")],
            "result が無い": [{k: v for k, v in full(bad).items() if k != "result"}],
            **{f"result が文字列でない・{value!r}": [full(bad, result=value)] for value in (1, ["ok"], {}, None)},
            "id が無い": [{k: v for k, v in full(bad).items() if k != "id"}],
            **{f"id が文字列でない・{value!r}": [full(bad, id=value)] for value in (1, [bad], {}, None)},
        }
        for label, items in cases.items():
            with self.subTest(label):
                check(items, True)
        # result ごと・欄ごと・値ごとの全部の組。文字列でない値はどの欄でも断り、欠けと空は要る欄の時だけ断る
        for result, needed in REQUIRED.items():
            for name in ("location", "note", "should"):
                for value in (DROP, "", " ", 1, ["x"], {}, None):
                    label = "欠け" if value is DROP else repr(value)
                    with self.subTest(f"{result} の {name} が {label}"):
                        given = {k: v for k, v in full(bad, result=result, **{name: value}).items() if v is not DROP}
                        replaced = name in needed if value is DROP or isinstance(value, str) else True
                        check([given], replaced, saved_form(given))
        for result in REQUIRED:
            with self.subTest(f"{result} の要る欄だけ"):
                check([answer(bad, result)], False, saved_form(answer(bad, result)))
        with self.subTest("知らない欄は捨てる"):
            check([full(bad, extra="x")], False, full(bad))
        with self.subTest("object でない要素は捨てる"):
            row = self.run_row(runner=Runner(text=text("x", answer(bad), answer(good))))
            self.assertEqual((row["done"], row["replaced"]), (True, 0))

    # 12
    def test_12_根拠の場所は_開いたfileの中の行だけが通る(self):
        write(self.target / "CLAUDE.md", "一行目\n二行目\n")
        write(self.target / "AGENTS.md", "一行目\n二行目")
        write(self.target / "sub/CLAUDE.md", "")
        write(self.target / "README.md", "開いていない\n")
        write(self.target / "REVIEW.md", "Read がエラーになる\n")
        opened = ("CLAUDE.md", "target/AGENTS.md", "sub/CLAUDE.md", ("REVIEW.md", True))
        cases = {
            "1 行目": ("ok", "CLAUDE.md:1", True), "最後の行": ("ok", "CLAUDE.md:2", True),
            "相対パスで開いた file": ("ok", "AGENTS.md:2", True),
            "gap の行": ("gap", "CLAUDE.md:2", True), "gap の行なし・ある file": ("gap", "CLAUDE.md", True),
            "gap の行なし・無い file": ("gap", ".claude/rules/x.md", True),
            "gap の行なし・開いていない file": ("gap", "README.md", True),
            "gap の行なし・空の file": ("gap", "sub/CLAUDE.md", True),
            "0 行目": ("ok", "CLAUDE.md:0", False), "行数 + 1": ("ok", "CLAUDE.md:3", False),
            "末尾の LF が無い file の行数 + 1": ("ok", "AGENTS.md:3", False),
            "空の file の 1 行目": ("ok", "sub/CLAUDE.md:1", False),
            "絶対パス": ("ok", (self.target / "CLAUDE.md").as_posix() + ":1", False),
            "gap の絶対パス": ("gap", "/etc/x", False), "gap のドライブのパス": ("gap", "C:/x", False),
            "親をたどる": ("ok", "sub/../CLAUDE.md:1", False), "gap で親をたどる": ("gap", "../x", False),
            "写しに無い file": ("ok", "src/app.py:1", False), "開いていない file": ("ok", "README.md:1", False),
            "Read がエラーの file": ("ok", "REVIEW.md:1", False), "行の無い ok": ("ok", "CLAUDE.md", False),
            "行が数でない": ("ok", "CLAUDE.md:x", False), "行が範囲": ("ok", "CLAUDE.md:1-2", False),
            "行が負": ("ok", "CLAUDE.md:-1", False), "行が空": ("ok", "CLAUDE.md:", False),
            "file が空": ("ok", ":1", False),
            **{f"gap・{label}": ("gap", location, False) for label, location in {
                "0 行目": "CLAUDE.md:0", "行数 + 1": "CLAUDE.md:3", "空の file の 1 行目": "sub/CLAUDE.md:1",
                "開いていない file の行": "README.md:1", "Read がエラーの file の行": "REVIEW.md:1",
                "写しに無い file の行": "src/app.py:1"}.items()},
        }
        for label, (result, location, passes) in cases.items():
            with self.subTest(label):
                row = self.run_row(opened=opened, change={INSTRUCTIONS[0]: {"result": result, "location": location}})
                self.assertEqual(row["replaced"], 0 if passes else 1)
                self.assertEqual(row["read"], [3, 6])

    # 13
    def test_13_記録を書いて読み戻すと_行の全部の欄が合い_残りの行だけが未実施になる(self):
        got = self.status()
        self.assertEqual([r["name"] for r in got["rows"]], list(BY_ROW))
        for row in got["rows"]:
            self.assertEqual(row, {**dict.fromkeys(ROW_FIELDS), "name": row["name"], "done": False})
        self.assertFalse((self.source / ".tmp").exists(), "status は何も作らない")

        order = []
        real = os.replace
        start = datetime.now(timezone.utc).replace(microsecond=0)
        with mock.patch("os.replace", lambda a, b: (order.append(Path(b).name), real(a, b))[1]):
            row = self.run_row(change={INSTRUCTIONS[0]: {"result": "gap"}, INSTRUCTIONS[1]: {"result": "unseen"}})
        end = datetime.now(timezone.utc)
        self.assertEqual(set(row), ROW_FIELDS)
        self.assertEqual({k: row[k] for k in ROW_FIELDS - {"record"}}, {
            "name": "instructions", "done": True, "model": MODEL, "replaced": 0, "gaps": [INSTRUCTIONS[0]],
            "counts": {"ok": 0, "gap": 1, "na": 0, "unseen": 1}, "read": [1, 2]})
        self.assertRegex(row["record"], r"^\.tmp/skills-audit/[0-9a-f]{12}/harness-instructions\.json$")
        rows = {r["name"]: r for r in self.status()["rows"]}
        self.assertEqual(rows["instructions"], row)
        self.assertEqual(self.done(), {"instructions"})
        self.assertEqual((self.source / ".tmp/skills-audit/.gitignore").read_text(encoding="utf-8").strip(), "*")
        self.assertEqual(order, [".gitignore", "harness-instructions.json"])
        self.assert_no_leftover()
        saved = json.loads((self.source / row["record"]).read_text(encoding="utf-8"))
        self.assertEqual(set(saved), {"target_sha256", "basis_sha256", "saved_at", "model", "read", "replaced",
                                      "principles"})
        when = datetime.strptime(saved["saved_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        self.assertTrue(start <= when <= end)

        with self.subTest("モデルだけが違う記録も済み"):
            saved["model"] = "another-model"
            write(self.source / row["record"], json.dumps(saved, ensure_ascii=False))
            self.assertIn("instructions", self.done())
        with self.subTest("答えが囲まれていても読める"):
            fenced = lambda ids: "```json\n" + json.dumps({"principles": [full(i) for i in ids]}) + "\n```"  # noqa: E731
            self.assertTrue(self.run_row(runner=Runner(text=fenced))["done"])
        with self.subTest("未達が 2 件"):
            row = self.run_row(change={i: {"result": "gap"} for i in INSTRUCTIONS})
            self.assertEqual((sorted(row["gaps"]), row["counts"]["gap"]), (sorted(INSTRUCTIONS), 2))
        with self.subTest("相対パスでも同じ対象"):
            self.run_row()
            same, old = self.status(), os.getcwd()
            os.chdir(self.target / ".claude")
            try:
                code, out, err = self.call("status", "--target", "..", runner=self.never)
                self.assertEqual((code, json.loads(out or "null")), (0, same), err)
                code, out, err = self.call("run", "--target", "..", "--row", "enforcement", runner=Runner())
                self.assertEqual(code, 0, err)
            finally:
                os.chdir(old)
            self.assertEqual(self.done(), {"instructions", "enforcement"})
        with self.subTest("空の対象"):
            self.target = self.tmp / "empty"
            self.target.mkdir()
            row = self.run_row(opened=(), change={i: {"result": "na"} for i in INSTRUCTIONS})
            self.assertEqual((row["done"], row["read"]), (True, [0, 0]))

    # 14
    def test_14_壊れた記録は未実施になり_監査で直る(self):
        self.run_row()
        path = self.record()
        good = json.loads(path.read_text(encoding="utf-8"))
        first, second = good["principles"]
        cases = {
            "JSON でない": "{", "object でない": "[]", "深すぎる入れ子": "[" * 200000,
            "ID の不足": {**good, "principles": [first]},
            "ID の過剰": {**good, "principles": [first, second, answer("unknown.id")]},
            "ID の重なり": {**good, "principles": [first, first]},
            "result が知らない値": {**good, "principles": [first, {**second, "result": "x"}]},
            **{f"{k} の型違い・{v!r}": {**good, k: v} for k, v in (
                ("principles", {}), ("principles", ["x", "y"]), ("read", "x"), ("read", [1]), ("read", ["1", "2"]),
                ("replaced", "0"), ("model", 1), ("saved_at", 1), ("target_sha256", 1), ("basis_sha256", None))},
            **{f"{k} の欠け": {x: v for x, v in good.items() if x != k} for k in good},
            **{f"要素の {k} の欠け": {**good, "principles": [first, {x: v for x, v in second.items() if x != k}]}
               for k in ("id", "result", "location", "note", "should")},
            **{f"要素の {k} の型違い・{v!r}": {**good, "principles": [first, {**second, k: v}]}
               for k in ("id", "result", "location", "note", "should") for v in (1, None, ["ok"])},
        }
        for label, body in cases.items():
            with self.subTest(label):
                write(path, body if isinstance(body, str) else json.dumps(body, ensure_ascii=False))
                self.assertEqual(self.status()["rows"][0], {**dict.fromkeys(ROW_FIELDS), "name": "instructions",
                                                            "done": False})
                self.run_row()
                self.assertIn("instructions", self.done())

    # 15
    def test_15_同時に動かしても_写しが混ざらない(self):
        inner = Runner(change={INSTRUCTIONS[0]: {"note": "内側"}})
        outer = Runner(change={INSTRUCTIONS[0]: {"note": "外側"}}, during=lambda: self.run_row(runner=inner))
        row = self.run_row(runner=outer)
        self.assertNotEqual(inner.calls[0]["cwd"], outer.calls[0]["cwd"])
        self.assertEqual(inner.calls[0]["view"], outer.calls[0]["view"])
        saved = json.loads((self.source / row["record"]).read_text(encoding="utf-8"))
        self.assertEqual(saved["principles"][0]["note"], "外側", "後に終わった方の記録が残る")
        self.assert_no_leftover()

    # ---- 原則ごとの表（summary）
    def summary(self):
        code, out, err = self.call("summary", "--target", self.target, runner=self.never)
        self.assertEqual(code, 0, err)
        got = json.loads(out)
        self.assertEqual(set(got), {"table", "complete", "counts", "score", "gaps", "not_run"})
        self.assertRegex(got["table"], r"^\.tmp/skills-audit/[0-9a-f]{12}/principles\.md$")
        return got, (self.source / got["table"]).read_text(encoding="utf-8")

    def rows_of(self, text) -> list:
        """原則の表の行を、エスケープされていない縦棒で分ける。"""
        lines = text.split("\n")
        start = next(n for n, x in enumerate(lines) if x.startswith("| 原則 |"))
        rows = []
        for line in lines[start + 2:]:
            if not line.startswith("|"):
                break
            rows.append([c.strip() for c in re.split(r"(?<!\\)(?:\\\\)*\|", line)[1:-1]])
        return rows

    def head(self, text) -> list:
        """原則の表より前の行（記号の前の \\ を外した物）。"""
        return self.plain(text[:text.index("| 原則 |")]).split("\n")

    def tail(self, text) -> list:
        """原則の表より後の行（記号の前の \\ を外した物）。"""
        lines = text.split("\n")
        start = next(n for n, x in enumerate(lines) if x.startswith("| 原則 |"))
        end = next((n for n in range(start, len(lines)) if not lines[n].startswith("|")), len(lines))
        return [self.plain(x) for x in lines[end:]]

    def assert_table(self, got, text, judged, score):
        """judged（ID → 判定）のとおりの判定・点数・件数が、標準出力と、表の先頭と、表の行に出ている。"""
        counts = {k: list(judged.values()).count(k) for k in JUDGED}
        self.assertEqual((got["counts"], got["score"]), (counts, score))
        self.assertEqual(sorted(got["gaps"]), sorted(i for i, k in judged.items() if k == "gap"))
        head = self.head(text)
        line = next(x for x in head if ("全体の点数" if got["complete"] else "途中の点数") in x)
        self.assertRegex(line, "点数なし" if score is None else rf"(?:全体|途中)の点数\D*{score}(?!\d)")
        for kind, (name, _) in JUDGED.items():
            self.assertRegex("\n".join(head), rf"{name} {counts[kind]}(?!\d)", "件数は、点数と一緒に表の先頭に書く")
        rows = {next(i for i in IDS if self.plain(r[0]).startswith(i)): r for r in self.rows_of(text)}
        self.assertEqual(sorted(rows), sorted(IDS))
        for identifier, kind in judged.items():
            cell, (name, points) = self.plain(rows[identifier][1]), JUDGED[kind]
            self.assertEqual([n for n, _ in JUDGED.values() if n in cell], [name], identifier)
            self.assertRegex(cell, rf"(?<!\d){re.escape(points)}(?!\d)")
            if kind == "unseen":
                self.assertNotRegex(cell, r"\d")
        return rows

    @staticmethod
    def plain(cell: str) -> str:
        return re.sub(r"\\(.)", r"\1", cell)

    # 16
    def test_16_原則の全件が_記録のとおりの判定で1回ずつ表に出る(self):
        skipped = {".claude/data.json": "unlisted", ".claude/other.json": "unlisted", ".claude/docs": "unlisted",
                   "vendor/a": "clone", "vendor/b": "clone", ".mcp.json": "broken-json"}
        for rel in (".claude/data.json", ".claude/other.json", ".claude/docs/x.md", "vendor/a/.git/HEAD", "vendor/b/.git"):
            write(self.target / rel, "{}")
        write(self.target / ".mcp.json", "{")
        try:
            os.symlink(self.target / "CLAUDE.md", self.target / "AGENTS.md")
            skipped["AGENTS.md"] = "link"
        except OSError:
            pass  # 作れない環境では、link だけを見ない（写しに入らないことは試験 3 が junction で見る）
        self.assertEqual(self.skipped(), skipped)
        # 6 件とも違う文にし、どの判定でも 3 つの欄が自分の行に出る事を見る
        change = {i: {"result": result, "location": location, "note": f"文その{n}", "should": f"直しその{n}"}
                  for n, (i, result, location) in enumerate((
                      (INSTRUCTIONS[0], "ok", "CLAUDE.md:2"), (INSTRUCTIONS[1], "na", ""),
                      (ENFORCEMENT[0], "gap", ".claude/hooks/x.py"), (ENFORCEMENT[1], "unseen", ""),
                      (REST[0], "ok", ".claude/settings.json:1"), (REST[1], "ok", "CLAUDE.md:1")))}
        # 行ごとの日時・モデル・file の数も、3 行とも違う値にする
        ran = {"instructions": ("model-a", ("CLAUDE.md",), "2026-01-02T03:04:05Z", 1),
               "enforcement": ("model-b", (), "2026-02-03T04:05:06Z", 0),
               "rest": ("model-c", ("CLAUDE.md", ".claude/settings.json"), "2026-03-04T05:06:07Z", 2)}
        for row, (model, opened, saved_at, _) in ran.items():
            self.run_row(row, change=change, opened=opened, init={"model": model})
            path = self.record(row)
            write(path, json.dumps({**json.loads(path.read_text(encoding="utf-8")), "saved_at": saved_at},
                                   ensure_ascii=False))
        got, text = self.summary()
        self.assertEqual({k: got[k] for k in ("complete", "counts", "score", "gaps", "not_run")}, {
            "complete": True, "counts": {"ok": 3, "gap": 1, "unseen": 1, "na": 1}, "score": 75,
            "gaps": [ENFORCEMENT[0]], "not_run": []})
        self.assertNotIn("途中の結果", text)
        rows = self.rows_of(text)
        self.assertEqual({len(r) for r in rows}, {6})
        expected = {i: change[i]["result"] for i in IDS}
        ranked = [i for kind in ("gap", "unseen", "ok", "na") for i in IDS if expected[i] == kind]
        shown = [next(i for i in IDS if self.plain(r[0]).startswith(i)) for r in rows]
        self.assertEqual(shown, ranked, "未達・未実施・達成・対象なし。その中はカタログの順")
        by_id = dict(zip(shown, rows))
        for identifier in IDS:
            with self.subTest(identifier):
                row = [self.plain(c) for c in by_id[identifier]]
                item = json.loads((REPO / PRINCIPLES / f"{identifier}.json").read_text(encoding="utf-8"))
                self.assertIn({"requirement": "必須", "recommendation": "推奨"}[item["ext"]["official_normativity"]], row[0])
                for part in (item["check"], item["evidence"][0]["quote"]):
                    self.assertIn(escaped(part), " ".join(by_id[identifier][5].split()), "原則の文も記号の前に \\")
                self.assertIn(item["evidence"][0]["locator"], by_id[identifier][5])
                self.assertEqual(row[3:5], [change[identifier]["note"], change[identifier]["should"]])
                if expected[identifier] in ("ok", "gap"):
                    self.assertEqual(row[2], change[identifier]["location"])
        self.assert_table(got, text, expected, 75)
        for row, (model, _, saved_at, count) in ran.items():
            lines = [x for x in self.head(text) if row in x and saved_at in x]
            self.assertEqual(len(lines), 1, row)
            line = lines[0]
            self.assertIn(model, line)
            self.assertRegex(line.replace(saved_at, ""), rf"(?<!\d){count}\D+2(?!\d)", "開いた file / 写しの file")
        # 見ない物は、同じ行か、その上の一番近い行の理由と組にする
        tail, found, reason = self.tail(text), [], None
        for line in tail[:next((n for n, x in enumerate(tail) if "見ていない場所" in x), len(tail))]:
            path = next((p for p in sorted(skipped, key=len, reverse=True) if p in line), None)
            words = [w for w in ("unlisted", "clone", "broken-json", "link") if w in line.replace(path or "\0", "")]
            reason = words[0] if words else reason
            if path:
                found.append((path, reason))
        self.assertEqual(sorted(found), sorted(skipped.items()), "見ない物の全件が、理由と一緒に 1 回ずつ出る")
        for place in ("見ていない場所", "利用者のホーム", "組織の管理設定", "表の場所のほか"):
            self.assertIn(place, "\n".join(tail))

    # 17
    def test_17_使える記録の無い行は_その行の原則だけが未実施になる(self):
        def fill():
            self.run_all()

        def unusable(row, change):
            fill()
            change()
            return {row} if row else set(BY_ROW)

        record = lambda: self.record("enforcement")  # noqa: E731

        def broken():
            write(record(), "{")

        def short():
            data = json.loads(record().read_text(encoding="utf-8"))
            write(record(), json.dumps({**data, "principles": data["principles"][:1]}))

        def number():
            data = json.loads(record().read_text(encoding="utf-8"))
            data["principles"][0]["note"] = 1
            write(record(), json.dumps(data))

        def basis():
            path = self.source / PRINCIPLES / f"{ENFORCEMENT[0]}.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            write(path, json.dumps({**data, "check": data["check"] + "。変えた"}, ensure_ascii=False))

        cases = {"記録が無い": ("enforcement", lambda: record().unlink()), "壊れた": ("enforcement", broken),
                 "ID の不足": ("enforcement", short), "要素の note が数": ("enforcement", number),
                 "基準が変わった": ("enforcement", basis),
                 "対象が変わった": (None, lambda: write(self.target / "CLAUDE.md", "変えた\n"))}
        for label, (row, change) in cases.items():
            with self.subTest(label):
                missing = unusable(row, change)
                got, text = self.summary()
                self.assertEqual((got["complete"], set(got["not_run"])), (False, missing))
                ids = {i for r in missing for i in BY_ROW[r]}
                judged = {i: "unseen" if i in ids else "ok" for i in IDS}
                rows = self.assert_table(got, text, judged, None if len(ids) == 6 else 100)
                line = next(x for x in self.head(text) if "途中の結果" in x)
                self.assertEqual({r for r in BY_ROW if r in line}, missing)
                for row_, members in BY_ROW.items():
                    for i in members:
                        self.assertEqual(f"監査していない（{row_}）" in rows[i][3], i in ids)
                        if i not in ids:
                            self.assertEqual(self.plain(rows[i][2]), "CLAUDE.md:1")
        for label, change in {"location が空": {"location": ""}, "note が数": {"note": 1}, "should が null": {"should": None}}.items():
            with self.subTest(f"替えた原則のある記録は使う・{label}"):
                fill()
                self.run_row(change={INSTRUCTIONS[0]: change})
                got, text = self.summary()
                self.assertEqual((got["complete"], got["not_run"]), (False, []))
                rows = self.assert_table(got, text, {i: "unseen" if i == INSTRUCTIONS[0] else "ok" for i in IDS}, 100)
                for i in IDS:
                    if i != INSTRUCTIONS[0]:
                        self.assertEqual(self.plain(rows[i][2]), "CLAUDE.md:1")
                line = next(x for x in self.head(text) if "途中の結果" in x)
                self.assertEqual({r for r in BY_ROW if r in line}, set())
                self.assertRegex(line, r"替えた原則\D*1(?!\d)")
        with self.subTest("使える記録の無い行と、替えた原則が一緒にある"):
            fill()
            self.run_row(change={i: {"location": ""} for i in INSTRUCTIONS})
            self.run_row("rest", change={REST[1]: {"location": ""}})
            record().unlink()
            got, text = self.summary()
            self.assertEqual((got["complete"], got["not_run"]), (False, ["enforcement"]))
            self.assert_table(got, text, {i: "ok" if i == REST[0] else "unseen" for i in IDS}, 100)
            line = next(x for x in self.head(text) if "途中の結果" in x)
            self.assertEqual({r for r in BY_ROW if r in line}, {"enforcement"})
            self.assertRegex(line, r"替えた原則\D*3(?!\d)")
        with self.subTest("置き場もまだ無い対象"):
            shutil.rmtree(self.source / ".tmp", ignore_errors=True)
            order = []
            real = os.replace
            with mock.patch("os.replace", lambda a, b: (order.append(Path(b).name), real(a, b))[1]):
                got, text = self.summary()
            self.assertEqual(order, [".gitignore", "principles.md"])
            self.assertEqual((got["complete"], set(got["not_run"])), (False, set(BY_ROW)))
            self.assert_table(got, text, dict.fromkeys(IDS, "unseen"), None)

    # 18
    def test_18_点数は_達成と未達だけから出る(self):
        for label, counts, expected in (
                ("達成だけ", {"ok": 7, "gap": 0}, 100), ("199 対 1", {"ok": 199, "gap": 1}, 99),
                ("未達だけ", {"ok": 0, "gap": 3}, 0), ("どちらも 0 件", {"ok": 0, "gap": 0}, None)):
            for others in ({"unseen": 0, "na": 0}, {"unseen": 50, "na": 9}):
                with self.subTest(f"{label}・{others}"):
                    self.assertEqual(M().score({**counts, **others}), expected)
        two = {INSTRUCTIONS[0]: "gap", ENFORCEMENT[0]: "gap"}  # 別の行の 2 件。66.6… は切り捨て
        for label, judged, expected in (("4 対 2", two, 66), ("未達だけ", dict.fromkeys(IDS, "gap"), 0),
                                        ("どちらも 0 件", dict.fromkeys(IDS, "na"), None)):
            with self.subTest(f"標準出力と表が同じ・{label}"):
                self.run_all(change={i: {"result": k} for i, k in judged.items()})
                got, text = self.summary()
                self.assert_table(got, text, {**dict.fromkeys(IDS, "ok"), **judged}, expected)

    # 19
    def test_19_答えと名前に何が書いてあっても_表が崩れない(self):
        hostile = ("a\r\nb\u2028c\x07\x85| x | ![i](https://example.invalid/p.png) <img src=x> `code` \\| \\ [l](u) "
                   "*b* _u_ & ~~s~~ # h")
        name = ".claude/![i](x)&`#.json"
        write(self.target / name, "{}")
        odd = ".claude/a\n|<b>\\.json"  # Windows では作れない名前なので、作れる環境だけで見る
        if os.name != "nt":
            write(self.target / odd, "{}")
        place = "x|y![z](w)\r\n<img>`c`*_&~#\x07"  # `\\` はパスの区切りとして直されうるので、場所には入れない
        long_text = "長い文。" * 2000
        gap = ENFORCEMENT[0]
        self.run_all(change={gap: {"result": "gap", "location": place, "note": hostile + long_text,
                                   "should": hostile + long_text}})
        _, text = self.summary()
        rows = self.rows_of(text)
        self.assertEqual(len(rows), 6)
        self.assertEqual({len(r) for r in rows}, {6})
        cells = next(r for r in rows if self.plain(r[0]).startswith(gap))
        # 記号の前の \\ を外すと、改行と制御文字のほかは元の文のまま（消さない・切らない）
        whole = " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", " ", hostile + long_text).split())
        self.assertEqual(" ".join(self.plain(cells[2]).split()), "x|y![z](w) <img>`c`*_&~#")
        if os.name != "nt":
            self.assertIn(escaped(odd), text)
        for cell in cells[3:5]:
            self.assertEqual(" ".join(self.plain(cell).split()), whole)
        shown = next(line for line in text.split("\n") if "data" not in line and "(x)" in line)
        self.assertIn(name, self.plain(shown))
        for body in (cells[2], cells[3], cells[4], shown[shown.index(".claude/"):].split(" ")[0]):
            bare = re.sub(r"\\.", "", body)
            self.assertFalse(re.search(r"[\\`*_\[\]<>|!&~#]", bare), "記号の前に \\ がある")
        self.assertFalse(re.search(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029]", text))

    # 20
    def test_20_表を書けない時は_前の表が残る(self):
        self.run_all()
        got, _ = self.summary()
        path = self.source / got["table"]
        before = path.read_bytes()
        prompt = (self.source / PROMPT).read_bytes()
        with self.subTest("書き込みの失敗"), mock.patch("os.replace", side_effect=PermissionError(13, "x")):
            self.assert_failed(self.call("summary", "--target", self.target, runner=self.never), "記録を書けない")
        self.assertEqual(path.read_bytes(), before)
        with self.subTest("無い対象"):
            self.assert_failed(self.call("summary", "--target", self.tmp / "none", runner=self.never), "対象を読めない")
        with self.subTest("壊れた基準"):
            (self.source / PROMPT).unlink()
            self.assert_failed(self.call("summary", "--target", self.target, runner=self.never), "基準を読めない")
            write(self.source / PROMPT, prompt)
        self.assertEqual(path.read_bytes(), before)

    # 21
    def test_21_summaryは審査役を起動せず_記録も変えない(self):
        self.run_all()
        records = {row: self.record(row).read_bytes() for row in BY_ROW}
        first = self.summary()
        self.assertEqual(self.summary(), first, "続けて動かすと同じ表")
        self.assertEqual({row: self.record(row).read_bytes() for row in BY_ROW}, records)
        self.assertEqual(self.done(), set(BY_ROW))
        self.assert_no_leftover()

    # 22
    def test_22_途中の表は_全体の点数と書かず_何行と何件からの点かを同じ行に書く(self):
        def gone(row):
            return lambda: self.record(row).unlink()

        def broken():
            write(self.record("enforcement"), "{")

        def short():
            path = self.record("enforcement")
            data = json.loads(path.read_text(encoding="utf-8"))
            write(path, json.dumps({**data, "principles": data["principles"][:1]}))

        def number():
            path = self.record("enforcement")
            data = json.loads(path.read_text(encoding="utf-8"))
            data["principles"][0]["note"] = 1
            write(path, json.dumps(data))

        def basis():
            path = self.source / PRINCIPLES / f"{ENFORCEMENT[0]}.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            write(path, json.dumps({**data, "check": data["check"] + "。変えた"}, ensure_ascii=False))

        def everything():
            shutil.rmtree(self.source / ".tmp", ignore_errors=True)

        def no_parts():
            everything()
            (self.source / PARTS).unlink()

        parts = (self.source / PARTS).read_bytes()
        bad = {"location": ""}  # 形に合わない答え。その原則だけが未実施に替わる
        gap, na = {"result": "gap"}, {"result": "na"}
        # 答えの変え方、その後の変化、使える記録のある行の数、達成と未達の件数の和、点、4 つの件数（達成・未達・未実施・対象なし）
        cases = {
            "1 行の記録が無い": ({}, gone("enforcement"), 2, 4, 100, (4, 0, 2, 0)),
            "1 行の記録が壊れた": ({}, broken, 2, 4, 100, (4, 0, 2, 0)),
            "1 行の記録に ID が足りない": ({}, short, 2, 4, 100, (4, 0, 2, 0)),
            "1 行の記録の note が数": ({}, number, 2, 4, 100, (4, 0, 2, 0)),
            "1 行の基準が変わった": ({}, basis, 2, 4, 100, (4, 0, 2, 0)),
            "未達と対象なしがある": ({INSTRUCTIONS[0]: gap, REST[0]: na}, gone("enforcement"), 2, 3, 66, (2, 1, 2, 1)),
            "替えた答えだけがある": ({INSTRUCTIONS[0]: bad}, lambda: None, 3, 5, 100, (5, 0, 1, 0)),
            "答えの note が数": ({INSTRUCTIONS[0]: {"note": 1}}, lambda: None, 3, 5, 100, (5, 0, 1, 0)),
            "答えの should が null": ({INSTRUCTIONS[0]: {"should": None}}, lambda: None, 3, 5, 100, (5, 0, 1, 0)),
            "1 行の答えが全部替えられた": ({i: bad for i in INSTRUCTIONS}, lambda: None, 3, 4, 100, (4, 0, 2, 0)),
            "記録の無い行と替えた答え": ({**{i: bad for i in INSTRUCTIONS}, REST[1]: bad}, gone("enforcement"), 2, 1, 100,
                            (1, 0, 5, 0)),
            "済んだ行に未達だけがある": ({i: gap for i in IDS}, gone("enforcement"), 2, 4, 0, (0, 4, 2, 0)),
            "済んだ行に達成も未達も無い": ({i: na for i in IDS}, gone("enforcement"), 2, 0, None, (0, 0, 2, 4)),
            "対象が変わった": ({}, lambda: write(self.target / "CLAUDE.md", "変えた\n"), 0, 0, None, (0, 0, 6, 0)),
            "まだ 1 行も無い": ({}, everything, 0, 0, None, (0, 0, 6, 0)),
            "起動の部品が無い": ({}, no_parts, 0, 0, None, (0, 0, 6, 0)),
        }
        names = ("達成", "未達", "未実施", "対象なし")
        for label, (change, after, rows, judged, score, counts) in cases.items():
            with self.subTest(label):
                everything()
                self.run_all(change=change)
                after()
                got, text = self.summary()
                self.assertFalse(got["complete"])
                self.assertNotIn("全体の点数", self.plain(text))
                line = next(x for x in self.head(text) if "点数" in x)
                self.assertRegex(line, "途中の点数: 点数なし" if score is None else rf"途中の点数: {score}(?!\d)")
                self.assertIn(f"3 行のうち {rows} 行", line)
                self.assertIn(f"達成と未達の {judged} 件から", line)
                for name, count in zip(names, counts):
                    self.assertRegex(line, rf"{name} {count}(?!\d)")
        write(self.source / PARTS, parts)
        with self.subTest("3 行とも済んだ"):
            everything()
            self.run_all(change={INSTRUCTIONS[0]: gap})
            got, text = self.summary()
            self.assertTrue(got["complete"])
            self.assertIn("全体の点数: 83（達成 5 / 未達 1 / 未実施 0 / 対象なし 0）", self.head(text), "この行は変えない")
            self.assertNotIn("途中", "\n".join(self.head(text)))

    # 23
    def test_23_壊れた設定は_読めなくなった行を_statusと表に出し_審査役には渡さない(self):
        path, other = self.target / ".claude/settings.json", self.target / ".mcp.json"
        write(other, "")  # 空の file は、1 行目で読めなくなる。壊れる行の違う 2 つを置き、行と file の組も見る
        text = '{\n  "env": {},\n  "hooks": [}\n}\n'  # 3 行目で読めなくなる
        for label, body, line in (("LF", text.encode(), 3),
                                  ("BOM と CRLF", b"\xef\xbb\xbf" + text.replace("\n", "\r\n").encode(), 3),
                                  ("UTF-8 でない", b'{\n"a": "\xff"}\n', None), ("深すぎる入れ子", b"[" * 200000, None)):
            with self.subTest(label):
                write(path, body)
                expected = [{"path": ".claude/settings.json", "reason": "broken-json"},
                            {"path": ".mcp.json", "reason": "broken-json"}]
                self.assertEqual(self.status()["skipped"], [{**expected[0], **({"line": line} if line else {})},
                                                            {**expected[1], "line": 1}])
                self.run_row()
                self.assertEqual(self.files_json()["skipped"], expected, "審査役に渡す一覧の形は変えない")
                tail = self.tail(self.summary()[1])
                note = "行目で読めなくなった。直す所は、その前の行のこともある"
                self.assertIn(f"1 {note}", next(x for x in tail if ".mcp.json" in x))
                shown = next(x for x in tail if ".claude/settings.json" in x)
                if line:
                    self.assertIn(f"{line} {note}", shown)
                else:
                    self.assertNotIn("行目", shown)

    # 24
    def test_24_壊れた行の番号が変わっても_済みの行は済みのまま(self):
        path = self.target / ".claude/settings.json"
        write(path, '{\n  "hooks": [}\n}\n')
        self.run_all()
        write(path, '{\n\n  "hooks": [}\n}\n')
        self.assertEqual(self.done(), set(BY_ROW))

    # 25
    def test_25_足りない物の名前が_標準エラーに出る(self):
        functions = ["make_workdir", "remove_workdir", "default_runner", "last_text", "last_result"]
        parts, prompt = self.source / PARTS, self.source / PROMPT
        principles = self.source / PRINCIPLES
        good = parts.read_bytes()
        git, script = "git が見つからない", "run_cold_read.py が無い"
        unreadable, lacking = "run_cold_read.py を読み込めない", "run_cold_read.py に"
        cases = {  # 部品の中身（None は file が無い）、git があるか、出る文
            "git が無い": (good, False, [git]),
            "部品の file が無い": (None, True, [script]),
            "両方が無い": (None, False, [git, script]),
            "git が無く_部品に文法の誤りがある": (b"def (", False, [git, unreadable]),
            "git が無く_名前も足りない": (b"PREFIX = 'x-'\n", False, [git, lacking, *functions]),
            "部品に文法の誤りがある": (b"def (", True, [unreadable]),
            "名前だけが足りない": (b"PREFIX = 'x-'\n", True, [lacking, *functions]),
            "名前が 1 つだけ足りない": (good + b"\ndel last_text\n", True, [lacking, "last_text"]),
            "読み込みの途中で例外が出る": (f"raise RuntimeError({f'{ANSWER_TEXT} {self.tmp.as_posix()}'!r})\n".encode(), True,
                             [unreadable]),  # 例外の文とパスを出さない事は call() が見る
            "名前が 1 つも無い": (b"\n", True, [lacking, "PREFIX", *functions]),
        }
        for label, (body, has_git, shown) in cases.items():
            with self.subTest(label):
                parts.unlink(missing_ok=True)
                if body is not None:
                    write(parts, body)
                with contextlib.nullcontext() if has_git else without("git"):
                    got = self.call("run", "--target", self.target, "--row", "rest", runner=self.never)
                self.assert_failed(got, "起動の部品が無い")
                for word in (git, script, unreadable, lacking, "PREFIX", *functions):
                    self.assertEqual(word in got[2], word in shown, word)
                self.assertEqual([got[2].index(word) for word in shown], sorted(got[2].index(word) for word in shown),
                                 "調べる順に並ぶ")
                names = "・".join(word for word in shown if word in ("PREFIX", *functions))
                self.assertIn("・".join(word for word in shown if word not in ("PREFIX", *functions)), got[2])
                self.assertIn(names, got[2])
        write(parts, good)
        index, first = principles / "index.json", principles / f"{IDS[0]}.json"
        names = ("harness-prompt.md", "anthropic-principles")
        for label, path, broken, (shown, other) in (
                ("依頼文が無い", prompt, None, names), ("原則が無い", first, None, names[::-1]),
                ("原則の一覧が無い", index, None, names[::-1]), ("原則の欄が無い", first, "{}", names[::-1]),
                ("原則の一覧の欄が無い", index, "{}", names[::-1]), ("原則が壊れている", first, "{", names[::-1])):
            with self.subTest(label):
                body = path.read_bytes()
                path.unlink()
                if broken is not None:
                    write(path, broken)
                got = self.call("status", "--target", self.target, runner=self.never)
                write(path, body)
                self.assert_failed(got, "基準を読めない")
                self.assertIn(shown, got[2])
                self.assertNotIn(other, got[2])


if __name__ == "__main__":
    unittest.main()
