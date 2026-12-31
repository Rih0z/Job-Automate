#!/usr/bin/env python3
"""SKILL.md の行数の基準（TD-17）の写しが、正本と同じかを確かめる（CR-225）。

正本は原則 skills.body-length-guideline の threshold。このリポジトリの実物を読む。
使い方: python .claude/skills/_shared/scripts/test_length_rule.py
"""
import json
from pathlib import Path
import re
import unittest

SKILLS = Path(__file__).resolve().parents[2]
SHARED = SKILLS / "_shared"
PRINCIPLE = "skills.body-length-guideline"
# TD-17 を添えて行数を写した file と、その行の数（履歴など、行数を写していない行には TD-17 と書かない）
COPIES = {
    "harness-compliance-audit/reference/checks.json": 1,
    "skills-audit/references/criteria.md": 2,
    "harness-placement-review/criteria/placement-matrix.json": 1,
    "skill-authoring-guide/SKILL.md": 1,
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def numbers(pattern, text):
    return [int(found.replace(",", "")) for found in re.findall(pattern, text)]


def only(items, identifier):
    found = [item for item in items if item["id"] == identifier]
    assert len(found) == 1, f"{identifier}: {len(found)} 件"
    return found[0]


class LengthRule(unittest.TestCase):
    def setUp(self):
        self.threshold = read(SHARED / "anthropic-principles" / f"{PRINCIPLE}.json")["ext"].get("threshold")

    def test_t6_copied_line_counts_match_the_principle(self):
        self.assertIsNotNone(self.threshold, "原則に threshold が無い")
        for name, count in COPIES.items():
            with self.subTest(name):
                lines = [line for line in (SKILLS / name).read_text(encoding="utf-8").splitlines() if "TD-17" in line]
                self.assertEqual(len(lines), count)
                for line in lines:
                    self.assertEqual(set(numbers(r"([0-9,]+) ?行", line)), {self.threshold["below"]}, line)
                    # 500 行ちょうどの扱いが分かれないように、境目の向きも見る
                    self.assertNotRegex(line, r"[0-9] ?行(?!未満|以上)")

    def test_t7_s3_word_count_matches_the_declared_override(self):
        axes = read(SKILLS / "review-skill/criteria/skill-quality.json")["axes"]
        checks = only([item for axis in axes for item in axis["criteria"]], "S3")["checks"]
        words = numbers(r"([0-9,]+) ?語", "\n".join(checks))
        rule = only(read(SHARED / "tool-and-description-rules.json")["rules"], "TD-17")
        self.assertEqual(rule["threshold_from"], PRINCIPLE)
        declared = [item["max"] for item in rule["overrides"] if item["where"] == "review-skill S3"]
        self.assertEqual(len(words), 1)
        self.assertEqual(words, declared)

    def test_t8_aggregate_carries_the_threshold(self):
        self.assertEqual(self.threshold, {"below": 500, "unit": "lines"})
        aggregate = only(read(SHARED / "anthropic-best-practices.json")["principles"], PRINCIPLE)
        self.assertEqual(aggregate.get("threshold"), self.threshold)


if __name__ == "__main__":
    unittest.main()
