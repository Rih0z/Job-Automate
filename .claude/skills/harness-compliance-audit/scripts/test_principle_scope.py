"""principle_scope.py の試験。置き場の定数を一時ディレクトリに差し替え、main の終了コードと出力を見る。"""
import contextlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import principle_scope  # noqa: E402

CATALOG, SCOPE = principle_scope.CATALOG, principle_scope.SCOPE
REAL_ROOT = principle_scope.ROOT
SETTINGS = principle_scope.ROOT / ".claude/settings.json"
ITEMS = {path.stem: json.loads(path.read_text(encoding="utf-8"))
         for path in CATALOG.glob("*.json") if path.stem != "index"}

KIND_OF = {
    "CLAUDE.md": "claude-md", "sub/CLAUDE.md": "claude-md", "AGENTS.md": "claude-md",
    ".claude/agent-separation.md": "claude-md", ".claude/skills/x/CLAUDE.md": "claude-md",
    ".claude/rules/a.md": "rules",
    ".claude/settings.json": "settings", ".claude/settings.local.json": "settings",
    ".claude/hooks/a.sh": "hooks", ".claude/agents/a.md": "agents",
    ".claude/skills/x/SKILL.md": "skills", ".claude/skills/x/references/a.md": "skills",
    ".claude/commands/a.md": "skills",
    ".claude/skills/_shared/x.json": None, ".codex/x.toml": None, ".claude/other.json": None,
    # 必要な時に読む決まりと、名前や置き場が似ているだけの file
    "REVIEW.md": "read-rules", ".claude/dispatch-brief.md": "read-rules", ".claude/request-intake.json": "read-rules",
    ".claude/model-selection.json": "read-rules", ".claude/model-selection.operator.json": "read-rules",
    "workflows/a/rules/規約.md": "read-rules", "workflows/a/b/rules/規約.md": "read-rules",
    "docs/REVIEW.md": None, "docs/rules/a.md": None, "workflows/rules.md": None, "workflows/a/review-a.md": None, ".claude/knowhow.json": None,
}
REVIEW = ["review.adversarial-subagent", "review.over-report-caution", "review.writer-reviewer-separate-sessions"]
FORBID = ["permissions.enforced-not-instructed", "permissions.never-rules-in-deny"]
TOLD = [*REVIEW, *FORBID, "verification.give-a-check-and-show-evidence", "context.clear-between-tasks",
        "context.subagents-for-investigation", "workflow.explore-plan-code"]
# 種類ごとに渡す原則の全部: (カタログの category, ID で足す物)。ID は台帳 compliance-status.json の evidence か check の文が指す種類に置く
CONTRA, OLDER = "claude-md.contradictions-picked-arbitrarily", "claude-md.drop-older-model-prompting"
GIVEN = {
    "CLAUDE.md": (["claude-md"], TOLD),
    ".claude/rules/a.md": (["rules"], [*TOLD, CONTRA, OLDER, "claude-md.emphasis-single-line",
                                     "claude-md.overspecified-prune-or-hook", "claude-md.compaction-root-survives"]),
    "REVIEW.md": ([], [*TOLD, CONTRA, OLDER, "claude-md.emphasis-single-line", "claude-md.overspecified-prune-or-hook"]),
    ".claude/settings.json": (["settings", "hooks", "permissions"],
                              ["verification.gate-strength", "plugins.enabled-plugin-costs-every-session"]),
    ".claude/hooks/a.sh": (["hooks"], [*FORBID, "verification.gate-strength"]),
    ".claude/agents/a.md": (["subagents"], [*REVIEW, CONTRA, OLDER, "context.subagents-for-investigation"]),
    ".claude/skills/x/SKILL.md": (["skills", "authoring"], [
        CONTRA, OLDER, *REVIEW, *FORBID, "permissions.deny-sensitive-reads", "verification.give-a-check-and-show-evidence",
        "verification.gate-strength", "context.clear-between-tasks", "context.subagents-for-investigation",
        "interview.askuserquestion-spec", "workflow.self-contained-spec", "workflow.fan-out-scope-allowed-tools",
        "workflow.unattended-run-checklist"]),
}
HOOK_SCRIPT = ".claude/skills/review-skill/scripts/hook-skill-review-gate.sh"
KIND_OF[HOOK_SCRIPT] = "hook-scripts"
KIND_OF[".claude/skills/agent-harness-bootstrap/scripts/handoff_lifecycle.py"] = "hook-scripts"
GIVEN[HOOK_SCRIPT] = (["hooks", *GIVEN[".claude/skills/x/SKILL.md"][0]], GIVEN[".claude/skills/x/SKILL.md"][1])

NAMED = [name for row in json.loads(SCOPE.read_text(encoding="utf-8"))["kinds"] for name in row["files"]
         if name.startswith(".claude/skills/") and not set(name) & set("*[")]


class PrincipleScopeTest(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name).resolve()
        for name in KIND_OF:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        for name in NAMED:   # 対応表が名指しする script は、--check が実在を見る
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        self.scope = self.root / "scope.json"
        shutil.copy(SCOPE, self.scope)
        self.replace("ROOT", self.root)
        self.replace("SCOPE", self.scope)

    def replace(self, name, value):
        patcher = mock.patch.object(principle_scope, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = principle_scope.main(list(argv))
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def resolve(self, *files):
        code, out, err = self.call(*files)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def test_実データの原則は全部どこかに分類されている(self):
        code, out, _ = self.call("--check")
        self.assertEqual(code, 0, out)
        self.assertIn(f"{len(ITEMS)} 件", out)
        left_out = len(json.loads(SCOPE.read_text(encoding="utf-8"))["not_covered"])
        self.assertIn(f"適用外 {left_out}", out)
        self.assertIn(f"区分で届く {len(ITEMS) - left_out}", out)
        self.assertIn("未分類 0", out)

    def test_分類から外れる原則を足すと1でIDと直す先が出る(self):
        folder = self.root / "catalog"
        shutil.copytree(CATALOG, folder)
        self.replace("CATALOG", folder)
        extra = {**ITEMS["context.btw-and-checkpoints"], "id": "context.brand-new"}
        (folder / "context.brand-new.json").write_text(json.dumps(extra, ensure_ascii=False), encoding="utf-8")
        index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
        index["order"].append("context.brand-new")
        index["by_kind"]["context"].append("context.brand-new")
        (folder / "index.json").write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
        code, out, _ = self.call("--check")
        self.assertEqual(code, 1)
        self.assertIn("未分類 1", out)
        self.assertIn("context.brand-new", out)
        self.assertIn("not_covered", out)

    def test_対応表の誤りは1つずつで1になる(self):
        extra = {"id": "permissions.never-rules-in-deny", "reason": "r", "when": "w"}
        first = "placement.one-problem-per-extension"
        cases = {
            "区分と適用外の両方": (lambda v: v["not_covered"].append(extra), extra["id"]),
            "適用外に無い ID": (lambda v: v["not_covered"].append({**extra, "id": "no.such"}), "no.such"),
            "区分に無い ID": (lambda v: v["kinds"][0]["principles"].append("no.such"), "no.such"),
            "無い区分の名前": (lambda v: v["kinds"][0]["principles"].append("nosuch"), "nosuch"),
            "空の理由": (lambda v: v["not_covered"][0].update(reason=" "), first),
            "空の when": (lambda v: v["not_covered"][0].update(when=""), first),
            "適用外の重複": (lambda v: v["not_covered"].append(v["not_covered"][0]), first),
        }
        for name, (change, expected) in cases.items():
            with self.subTest(name):
                value = json.loads(SCOPE.read_text(encoding="utf-8"))
                self.assertEqual(value["not_covered"][0]["id"], first)
                change(value)
                self.scope.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
                code, out, _ = self.call("--check")
                self.assertEqual(code, 1)
                self.assertIn("未分類 0", out)
                self.assertEqual([expected in line for line in out.splitlines()[1:]], [True], out)

    def test_区分に名指しした無いscriptは1で名前が出る(self):
        value = json.loads(SCOPE.read_text(encoding="utf-8"))
        gone = ".claude/skills/agent-harness-bootstrap/scripts/no-such.sh"
        next(row for row in value["kinds"] if row["kind"] == "hook-scripts")["files"].append(gone)
        self.scope.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        code, out, _ = self.call("--check")
        self.assertEqual(code, 1)
        self.assertEqual([gone in line for line in out.splitlines()[1:]], [True], out)

    def test_本物のリポジトリの対応表は漏れなし(self):
        self.replace("ROOT", REAL_ROOT)
        code, out, _ = self.call("--check")
        self.assertEqual(code, 0, out)

    def test_settingsのpermissionsを変えるとpermissionsの原則が全部渡る(self):
        found = {Path(path).stem for path in self.resolve(".claude/settings.json")["principles"]["settings"]}
        wanted = {name for name, item in ITEMS.items() if item["category"] == "permissions"}
        self.assertTrue(wanted)
        self.assertEqual(wanted - found, set())

    def test_種類ごとに決めた原則だけが過不足なく渡る(self):
        for name, (categories, extra) in GIVEN.items():
            with self.subTest(name):
                found = {Path(path).stem for path in self.resolve(name)["principles"][KIND_OF[name]]}
                wanted = {key for key, item in ITEMS.items() if item["category"] in categories}
                self.assertEqual(found, wanted | set(extra))

    def test_skillの下でhookの答えを書くscriptは全部hookの区分に入っている(self):
        # 終了コードか、ただの標準出力だけで答える script は語では見つからない（例: handoff_lifecycle.py の remind。KIND_OF で固定する）
        words = re.compile(r"hookEventName|permissionDecision|systemMessage|stop_hook_active|additionalContext"
                           r"""|["']decision["']\s*:\s*["']block""")
        answers = set()
        for path in (SETTINGS.parent / "skills").rglob("*"):
            name = path.relative_to(SETTINGS.parent.parent).as_posix()
            if path.suffix in (".py", ".sh", ".js", ".ps1") and not re.search(r"/tests/|/test_|[.]test[.]", name):
                if words.search(path.read_text(encoding="utf-8", errors="replace")):
                    answers.add(name)
        self.assertTrue(answers)
        rows = {row["kind"]: row["files"] for row in json.loads(SCOPE.read_text(encoding="utf-8"))["kinds"]}
        self.assertEqual(answers - set(rows.get("hook-scripts", [])), set())

    def test_settingsのhookが呼ぶscriptにはhookの原則が渡る(self):
        text = json.dumps(json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"])
        called = set(re.findall(r"[.]claude/[A-Za-z0-9_./-]+[.](?:py|sh)", text))
        self.assertTrue(called)
        for name in called:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        found = self.resolve(*called)["files"]
        self.assertEqual({name: kind for name, kind in found.items() if kind not in ("hooks", "hook-scripts")}, {})

    def test_代表のfileと境目のfileの区分(self):
        self.assertEqual(self.resolve(*KIND_OF)["files"], KIND_OF)

    def test_区切りが逆でも同じ区分になる(self):
        self.assertEqual(self.resolve(".claude\\skills\\x\\SKILL.md")["files"], {".claude/skills/x/SKILL.md": "skills"})

    def test_遠回りの書き方のパスも同じ区分になる(self):
        for name in ("./.claude/settings.json", ".claude/skills/../settings.json"):
            with self.subTest(name):
                self.assertEqual(self.resolve(name)["files"], {".claude/settings.json": "settings"})

    def test_出るパスは絶対で実在し現れない区分は出ない(self):
        result = self.resolve(".claude/hooks/a.sh", ".codex/x.toml")
        self.assertEqual(list(result["principles"]), ["hooks"])
        for path in result["principles"]["hooks"]:
            self.assertTrue(Path(path).is_absolute() and Path(path).is_file(), path)

    def test_使い方の誤りは2(self):
        for argv in ([], ["--check", "CLAUDE.md"], [str(self.root / "CLAUDE.md")], ["no-such.md"], [f"../{self.root.name}/CLAUDE.md"]):
            with self.subTest(argv):
                code, out, err = self.call(*argv)
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err.strip())

    def test_対応表かカタログを読めない時は2(self):
        for text in ("{", "[]", '{"kinds": [], "not_covered": 3}', '{"kinds": [{}], "not_covered": []}'):
            self.scope.write_text(text, encoding="utf-8")
            with self.subTest(text):
                code, out, err = self.call("--check")
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err.strip())
        self.scope.unlink()
        self.assertEqual(self.call("--check")[:2], (2, ""))
        shutil.copy(SCOPE, self.scope)
        broken = self.root / "broken"
        broken.mkdir()
        for index in (None, "{", "{}"):
            if index is not None:
                (broken / "index.json").write_text(index, encoding="utf-8")
            self.replace("CATALOG", broken)
            for argv in ("--check", "CLAUDE.md"):
                with self.subTest(index=index, argv=argv):
                    code, out, err = self.call(argv)
                    self.assertEqual((code, out), (2, ""))
                    self.assertTrue(err.strip())


if __name__ == "__main__":
    unittest.main()
