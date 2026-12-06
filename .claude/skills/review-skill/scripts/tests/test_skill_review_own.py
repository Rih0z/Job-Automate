"""skill_review_own.py（CR-91 の (d)。Stop を session の編集に絞る判定の純粋な関数）の単体の試験: U1〜U5。

設計: .tmp/plans/2026-12-05-stop-own-share.md（版 6）の「テスト戦略」。被試験物は helpers.script_path の置き場
（環境変数 SKILL_REVIEW_SCRIPTS_DIR に写しがあれば写し、無ければ本物の scripts/）から読み込む。標準ライブラリの unittest。
"""
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

import helpers as h


def load_own():
    path = h.script_path("skill_review_own.py")
    h.require_exists(path)
    d = str(path.parent)
    if d not in sys.path:
        sys.path.insert(0, d)  # own は同じ置き場の skill_review_scope を import する
    spec = importlib.util.spec_from_file_location("skill_review_own_under_test", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


REG = {"hooks": {"PostToolUse": [{"matcher": "Write|Edit|MultiEdit|NotebookEdit",
                                  "hooks": [{"type": "command", "command": 'bash "$CLAUDE_PROJECT_DIR"/.claude/skills/review-skill/scripts/hook-skill-review-gate.sh'}]}]}}


def with_matcher(m):
    blk = {"hooks": REG["hooks"]["PostToolUse"][0]["hooks"]}
    if m is not None:
        blk["matcher"] = m
    return {"hooks": {"PostToolUse": [blk]}}


class Own(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.own = load_own()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="srg-own-")).resolve()
        self.addCleanup(h.rmtree_force, self.tmp)
        self.root = self.tmp / "repo"
        (self.root / ".claude" / "skills" / "alpha").mkdir(parents=True)

    def test_rel_in_root_returns_slash_relative_path_inside_root_and_none_outside(self):  # U1
        own, root = self.own, str(self.root)
        absp = str(self.root / ".claude" / "skills" / "alpha" / "SKILL.md")
        self.assertEqual(own.rel_in_root(root, absp, None), ".claude/skills/alpha/SKILL.md")
        self.assertEqual(own.rel_in_root(root, ".claude/skills/alpha/SKILL.md", root), ".claude/skills/alpha/SKILL.md")
        self.assertEqual(own.rel_in_root(root, ".claude\\skills\\alpha\\SKILL.md", root), ".claude/skills/alpha/SKILL.md")
        self.assertEqual(own.rel_in_root(root, ".claude/skills/alpha/SKILL.md", None), ".claude/skills/alpha/SKILL.md")  # cwd が無ければ root
        sub = str(self.root / ".claude")
        self.assertEqual(own.rel_in_root(root, "skills/alpha/SKILL.md", sub), ".claude/skills/alpha/SKILL.md")  # cwd を基にする
        outside = self.tmp / "other" / ".claude" / "skills" / "alpha" / "x.md"
        self.assertIsNone(own.rel_in_root(root, str(outside), None))
        sibling = self.tmp / "repo2" / ".claude" / "skills" / "alpha" / "x.md"  # 前方一致だけでは root の下に見える
        self.assertIsNone(own.rel_in_root(root, str(sibling), None))

    def test_record_obj_maps_paths_to_names_all_or_none(self):  # U2
        own = self.own
        self.assertEqual(own.record_obj(".claude/skills/alpha/SKILL.md"), {"names": ["alpha"]})
        self.assertEqual(own.record_obj(".claude/skills/review-skill/criteria/x.json"), {"all": True})
        self.assertIsNone(own.record_obj(".claude/skills/_shared/x.json"))
        self.assertEqual(own.record_obj(".claude/review-history/skill-review/bravo/x.json"), {"names": ["bravo"]})
        self.assertEqual(own.record_obj(".githooks/pre-push"), {"names": ["review-skill"]})
        self.assertIsNone(own.record_obj("README.md"))

    def test_registered_requires_a_post_tool_use_entry_matching_write_and_edit(self):  # U3
        own = self.own
        self.assertTrue(own.registered(REG))
        self.assertFalse(own.registered(with_matcher("Write")))
        self.assertTrue(own.registered(with_matcher(None)))
        self.assertTrue(own.registered(with_matcher("")))
        self.assertTrue(own.registered(with_matcher("*")))
        other = {"hooks": {"PostToolUse": [{"matcher": "Write|Edit", "hooks": [{"type": "command", "command": "bash other.sh"}]}]}}
        self.assertFalse(own.registered(other))
        self.assertFalse(own.registered({"hooks": {"Stop": REG["hooks"]["PostToolUse"]}}))
        self.assertFalse(own.registered({}))
        self.assertFalse(own.registered(with_matcher("(")))

    def test_read_own_returns_names_or_star_for_missing_start_all_fail_and_broken(self):  # U4
        own = self.own
        start = '{"start": true}'
        self.assertEqual(own.read_own([start, '{"names": ["ALPHA"]}', '{"names": ["bravo"]}']), {"alpha", "bravo"})
        self.assertEqual(own.read_own([start]), set())
        self.assertEqual(own.read_own(['{"names": ["alpha"]}']), "*")
        self.assertEqual(own.read_own([]), "*")
        for bad in ('{"all": true}', '{"fail": "OSError"}', "{", '{"names": "alpha"}', "[]", '{"other": 1}', '{"names": [1]}'):
            with self.subTest(bad=bad):
                self.assertEqual(own.read_own([start, '{"names": ["alpha"]}', bad]), "*")
        # start は値まで True に限る（1 は start と認めない。実装のゲート 2 回目の指摘）
        self.assertEqual(own.read_own(['{"start": 1}', '{"names": ["alpha"]}']), "*")

    def test_split_separates_own_and_other_skills_case_insensitively(self):  # U5
        own = self.own
        needs = [("Alpha", "UNREVIEWED"), ("bravo", "STALE")]
        mine, others = own.split(needs, {"alpha"})
        self.assertEqual(list(mine), [("Alpha", "UNREVIEWED")])
        self.assertEqual(list(others), [("bravo", "STALE")])
        mine, others = own.split(needs, "*")
        self.assertEqual((list(mine), list(others)), (needs, []))
        mine, others = own.split(needs, set())
        self.assertEqual((list(mine), list(others)), ([], needs))


if __name__ == "__main__":
    unittest.main()
