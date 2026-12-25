"""SKILL.md の事前承認（allowed-tools）が、手順で使う形だけかを見る。test_new_checks.sh の B23 が起動する。

  python -X utf8 test_preapproval.py    終了コード 0 = 合う / 1 = 合わない（理由を出す）
"""
from pathlib import Path
import re
import sys

SHARED = "python .claude/skills/_shared/scripts/anthropic_catalog.py .claude/skills/_shared/"
WANTED = [
    'bash "${CLAUDE_SKILL_DIR}/scripts/harness_check.sh" *',
    'python "${CLAUDE_SKILL_DIR}/scripts/principle_scope.py" *',
    SHARED + "anthropic-best-practices.json --freshness",
    SHARED + "anthropic-principles --resolve *",
    "python .claude/skills/review-skill/scripts/check_skill_review_consistency.py",
    "git log -1 --format='%h %ci'",
    "git status --short",
]
text = (Path(__file__).resolve().parents[1] / "SKILL.md").read_text(encoding="utf-8")
line = re.search(r"^allowed-tools: (.*)$", text, re.M)[1]
found = re.findall(r"Bash\((.*?)\)(?=,|$)", line)
errors = []
if sorted(found) != sorted(WANTED) or re.search(r"\bBash\b(?!\()", line):
    errors.append(f"事前承認の形が違う: {line}")
body = text.split("\n---\n", 1)[1]
spans = re.findall(r"```bash\n(.*?)\n```", body, re.S) + re.findall(r"`([^`\n]+)`", body)
# script の名前で始まる省いた綴り（例: x.py --check）も、手順のコマンドとして拾う
commands = [s for s in spans if re.match(r"(bash|python|git) \S|\S+\.(py|sh) \S", s)]
for command in commands:
    if not any(command == w or w.endswith("*") and command.startswith(w[:-1]) for w in WANTED):
        errors.append(f"事前承認に当たらないコマンド: {command}")
for wanted in WANTED:
    if not any(command.startswith(wanted.rstrip("* ")) for command in commands):
        errors.append(f"手順に無い事前承認: {wanted}")
print("\n".join(errors) or "合う")
sys.exit(1 if errors else 0)
