#!/usr/bin/env python3
"""監査の記録から、直す課題の計画の下書きを作る（skills-audit のステップ 6）。

使い方（移植元のルートで動かす）:
  python audit_plan.py --target DIR

- 今の対象と基準に合う監査の記録だけを使い、未達を項目として集める。仕分け役が元の事実ごとにまとめ、照らし役が実物と
  照らし、食い違いが無くなった時だけ、<移植元>/.tmp/skills-audit/<対象>/plan-draft.md を 1 つ書く。対象には何も書かない。
- 2 役は、harness_audit.py と同じ制限付きの別の claude（道具は Read だけ）。対象の写しは、始めに 1 回だけ読む。
- 終了コード: 0 = できた、1 = できなかった、2 = 引数の誤り、3 = 起動の上限までに終わらない。0 以外では標準出力に何も出さず、
  標準エラーに理由の 1 行を出す。
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import audit_records  # noqa: E402
import harness_audit as harness  # noqa: E402
from harness_audit import Failed, _cell  # noqa: E402
from skill_roster_check import _utf8_stream, default_source_root  # noqa: E402

SORT_PROMPT = ".claude/skills/skills-audit/references/plan-sort-prompt.md"
CHECK_PROMPT = ".claude/skills/skills-audit/references/plan-check-prompt.md"
LIMIT = 8  # 仕分けと照らしの起動の合計。3 往復と、形の直しの 2 回。測って決めた値ではない
UNSEEN = "見ていない"  # criteria.md の 2-c の語

COMMON = ("id", "title", "fact", "where", "items", "also", "decision")
# 決め方ごとに要る欄。依頼文（references/plan-sort-prompt.md）の表と同じにする（試験 19 が比べる）
NEEDED = {"fix": (*COMMON, "should", "acceptance", "broken"), "ask": (*COMMON, "reason"), "drop": (*COMMON, "reason")}
LABELS = {"fix": "課題にする", "ask": "利用者の判断", "drop": "直さない"}
STAGES = {1: "書いてある守り・検査・設定が、今、働いていない", 2: "公式が必須とする原則の未達", 3: "残り"}


class Unfinished(Exception):
    """起動の上限までに終わらない。"""


# ---- 項目と残り
def _suggestions(value) -> str:
    texts = [x.strip() for x in value if isinstance(x, str) and x.strip()] if isinstance(value, list) else []
    return " ".join(texts) or "直す提案の記録が無い"


def _present(target: str) -> list:
    """対象にある skill と command の項目名。status と同じ決まりで、名前だけを見る。"""
    out = []
    for kind, folder in (("skill", "skills"), ("command", "commands")):
        path = os.path.join(target, ".claude", folder)
        for name in sorted(os.listdir(path)) if os.path.isdir(path) else ():
            if name.startswith((".", "_")):
                continue
            if kind == "skill" and os.path.isfile(os.path.join(path, name, "SKILL.md")):
                out.append(f"skill:{name}")
            elif kind == "command" and name.endswith(".md") and os.path.isfile(os.path.join(path, name)):
                out.append(f"command:{name[:-3]}")
    return out


def _skill_results(source: Path, target: str) -> dict:
    """使える記録のある skill と command。項目名 →（場所, 監査の答え）。"""
    try:
        with contextlib.redirect_stderr(io.StringIO()):  # 警告は、対象の作者が付けた path を含む
            rows = audit_records.status(source, target)
    except Exception:
        raise Failed("skill の記録を確かめられない") from None
    out = {}
    for row in rows:
        record = audit_records.load_record(source / row["record"]) if row["done"] else None
        if record:
            kind = "command" if row["kind"] == "command" else "skill"
            out[f"{kind}:{row['name']}"] = (row["path"], record["result"])
    return out


def _saw_all(result: dict) -> bool:
    checks = result.get("checks")
    second = checks.get("2") if isinstance(checks, dict) else None
    return isinstance(second, str) and UNSEEN not in second


def collect(source: Path, target: str, scope: dict, basis: dict) -> tuple:
    """(項目, 残り)。今の対象と基準に合う記録だけを使う。"""
    rows, skills = harness.load_records(source, target, scope, basis), _skill_results(source, target)
    if not rows and not skills:
        raise Failed("今の対象に合う監査の記録が無い。先に監査する")
    answers = {p["id"]: p for record in rows.values() for p in record["principles"]}
    items = []
    for identifier in basis["order"]:
        answer = answers.get(identifier)
        if answer and answer["result"] == "gap":
            principle = basis["items"][identifier]
            items.append({"id": identifier, "normativity": principle["normativity"],
                          **{k: answer[k] for k in harness.FIELDS},
                          **{k: principle[k] for k in ("check", "quote", "section_url")}})
    for name, (path, result) in skills.items():
        if result["verdict"] != "GOOD":
            items.append({"id": name, "verdict": result["verdict"], "location": path,
                          "note": str(result.get("evidence", "")), "should": _suggestions(result.get("suggestions"))})
    seen = {name for name, (_, result) in skills.items() if _saw_all(result)}
    return items, {
        "rows": [row for row in harness.ROWS if row not in rows],
        "unseen": sum(1 for i in basis["order"] if i not in answers or answers[i]["result"] == "unseen"),
        "skills": [name for name in _present(target) if name not in seen],
        "replaced": sum(record["replaced"] for record in rows.values())}


# ---- 仕分けの答えの形
def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _texts(value, empty: bool) -> bool:
    return isinstance(value, list) and (empty or bool(value)) and all(_text(x) for x in value)


FORMS = {
    "id": (lambda v: isinstance(v, str) and bool(re.fullmatch(r"G[0-9]{1,3}", v)), "G と 1〜3 桁の数字でない"),
    **dict.fromkeys(("title", "fact", "should", "reason"), (_text, "空でない文字列でない")),
    **dict.fromkeys(("where", "acceptance"), (lambda v: _texts(v, False), "空でない文字列が 1 つ以上ある配列でない")),
    **dict.fromkeys(("items", "also"), (lambda v: _texts(v, True), "項目の id の配列でない")),
    "decision": (lambda v: isinstance(v, str) and v in NEEDED, "決め方の表に無い"),
    "broken": (lambda v: isinstance(v, bool), "真か偽でない"),
}


def check_groups(given: list, known: list) -> tuple:
    """(表の欄だけにした要素, 違反の文)。答えの中の値は、違反の文に書かない（項目の id のほか）。"""
    groups, errors, ids, taken = [], [], [], {i: 0 for i in known}
    for number, group in enumerate(given, 1):
        where = f"{number} 番目の要素"
        if not isinstance(group, dict):
            errors.append(f"{where}が object でない")
            continue
        decision = group.get("decision")
        names = NEEDED[decision] if FORMS["decision"][0](decision) else COMMON
        bad = [name for name in names if not FORMS[name][0](group.get(name))]
        errors += [f"{where}の {name} が無いか、{FORMS[name][1]}" for name in bad]
        if "id" not in bad:
            if group["id"] in ids:
                errors.append(f"{where}の id が、前の要素と重なっている")
            ids.append(group["id"])
        items, also = ([] if name in bad else group[name] for name in ("items", "also"))
        if not items and not also and not {"items", "also"} & set(bad):
            errors.append(f"{where}の items と also が、両方とも空")
        for name, values in (("items", items), ("also", also)):
            for place, item in enumerate(values, 1):
                if item not in taken:
                    errors.append(f"{where}の {name} の {place} 番目が、items.json に無い")
                elif name == "items":
                    taken[item] += 1
                elif item in items:
                    errors.append(f"{where}の also の {place} 番目が、自分の items にもある")
        errors += [f"{where}の also に、同じ項目が 2 回以上ある: {i}" for i in dict.fromkeys(also)
                   if i in taken and also.count(i) > 1]
        groups.append({name: group[name] for name in names if name not in bad})
    errors += [f"どの要素の items にも無い項目: {i}" for i, n in taken.items() if n == 0]
    errors += [f"items に 2 回以上ある項目（別の要素の事実にも当たる時は、also に書く）: {i}" for i, n in taken.items() if n > 1]
    return groups, errors


# ---- 仕分けと照らしの往復
def to_check(groups: list, passed: set, last) -> list:
    """この回に照らす要素の id。last は、最後に照らした答え（初めは None）。"""
    if last is None:
        return [g["id"] for g in groups]
    old, new = ({g["id"]: g for g in side} for side in (last, groups))
    touched = {item for i in {*old, *new} if old.get(i) != new.get(i)
               for group in (old.get(i), new.get(i)) if group for item in group["items"] + group["also"]}
    return [g["id"] for g in groups if g["id"] not in passed or touched & {*g["items"], *g["also"]}]


def read_checks(answer: dict, asked: list) -> dict:
    """照らしの答え。要素の id → wrong の理由（ok なら None）。"""
    if not isinstance(answer.get("checks"), list):
        raise Failed("答えの形が違う（checks の配列を持つ JSON の object 1 つでない）")
    out = {}
    for identifier in asked:
        given = [c for c in answer["checks"] if isinstance(c, dict) and c.get("id") == identifier]
        result = given[0].get("result") if len(given) == 1 else None
        if result == "ok":
            out[identifier] = None
        elif result == "wrong":
            out[identifier] = given[0]["reason"] if _text(given[0].get("reason")) else "理由が書かれていない"
        else:
            out[identifier] = "照らしの答えが無い"
    return out


def sort_out(launch, items: list) -> tuple:
    """食い違いが 0 件になるまで、仕分けと照らしを繰り返す。(要素, 起動の回数)。

    launch(依頼文の名前, 渡す file) が、制限付きの起動を 1 回して、答えの object を返す。
    """
    known = [i["id"] for i in items]
    groups, problems, passed, last, count, left = [], [], set(), None, 0, ""
    while count + 2 <= LIMIT:  # 仕分けた物を照らせない起動はしない
        answer = launch("sort", {"items.json": items, "groups.json": groups, "problems.json": problems})
        count += 1
        given = answer.get("groups")
        if not isinstance(given, list):
            groups, problems = [], ["groups の配列が無い"]
        else:
            groups, problems = check_groups(given, known)
        if problems:
            groups = given if isinstance(given, list) else []  # 形の違う所も、書いたまま返す
            left = f"形の誤り {len(problems)} 件"
            continue
        asked = to_check(groups, passed, last)
        if asked:
            found = read_checks(launch("check", {"items.json": items, "groups.json": groups, "check-ids.json": asked}), asked)
            count += 1
            passed = {g["id"] for g in groups} & (passed - set(asked) | {i for i, reason in found.items() if reason is None})
            problems = [f"{i}: {reason}" for i, reason in found.items() if reason is not None]
        last = groups
        if not problems:
            return groups, count
        left = f"最後の照らしの結果が ok でない要素 {len(groups) - len(passed)} 件"
    raise Unfinished(f"直す所が残ったまま、起動の上限（{LIMIT} 回）までに終わらない（{left}）。下書きは作っていない")


# ---- 段と順位
def rank(groups: list, items: list) -> list:
    """課題にする要素を (段, 要素) にして、順位の順に並べる。"""
    required = {i["id"] for i in items if i.get("normativity") == "requirement"}
    staged = [(1 if g["broken"] else 2 if required & {*g["items"], *g["also"]} else 3, g)
              for g in groups if g["decision"] == "fix"]
    return sorted(staged, key=lambda x: (x[0], -len(x[1]["items"] + x[1]["also"])))


# ---- 下書きの文
def _names(values: list) -> str:
    return "、".join(_cell(v) for v in values) or "無し"


def _table(head: tuple, rows: list) -> list:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(r) + " |" for r in rows), ""]


def _remaining_lines(remaining: dict) -> list:
    rows, unseen, skills, replaced = (remaining[k] for k in ("rows", "unseen", "skills", "replaced"))
    lines = ["## 残り（監査で確かめていない物）", "",
             f"- 使える記録の無い行: {_names(rows)}",
             f"- 未実施の原則: {unseen} 件（うち、審査役の答えを使えず未実施に替えた物 {replaced} 件）",
             f"- 使える記録が無いか、見ていない項目がある skill と command: {len(skills)} 件（{_names(skills)}）", ""]
    if rows or unseen or skills:
        lines += ["この計画は、監査で確かめた所だけの物。", ""]
    return lines


def _issue(place: int, stage: int, group: dict) -> list:
    return [f"### 順位 {place}: {_cell(group['title'])}", "",
            f"- 番号: {group['id']}",
            f"- 何がいけないか: {_cell(group['fact'])}",
            f"- 根拠の場所: {_names(group['where'])}",
            f"- どうあるべきか: {_cell(group['should'])}",
            "- 合格の条件:", *(f"  - {_cell(x)}" for x in group["acceptance"]),
            f"- 段と順位: 段 {stage}、順位 {place}",
            f"- 監査の項目: {_names(group['items'] + group['also'])}", ""]


def render(items: list, remaining: dict, groups: list, made_at: str) -> str:
    ranked = list(enumerate(rank(groups, items), 1))
    lines = ["# 改善計画の下書き", "", f"- 作った時刻: {made_at}", "- 下書き。対象には何も書いていない",
             "- 対象に既にある課題との重なりは確かめていない。登録する前に見比べる", "", *_remaining_lines(remaining),
             "## 課題にする物", ""]
    if not ranked:
        lines += ["課題にする物は無い。", ""]
    for stage, text in STAGES.items():
        rows = [(str(n), _cell(g["title"]), _names(g["items"] + g["also"])) for n, (s, g) in ranked if s == stage]
        if rows:
            lines += [f"### 段 {stage}: {text}", "", *_table(("順位", "課題の題名", "項目"), rows)]
    if ranked:
        lines += ["次の段へ進むのは、前の段の課題が終わった時。", "", "## 課題ごとの中身", ""]
    for place, (stage, group) in ranked:
        lines += _issue(place, stage, group)
    for decision, title in (("ask", "利用者の判断が要る物"), ("drop", "直さない物")):
        rows = [(g["id"], _cell(g["title"]), _cell(g["fact"]), _names(g["where"]), _cell(g["reason"]),
                 _names(g["items"] + g["also"])) for g in groups if g["decision"] == decision]
        lines += [f"## {title}", "", *(_table(("番号", "題名", "何がいけないか", "根拠の場所", "理由", "項目"), rows)
                                       if rows else ["無し", ""])]
    lines += ["## 監査の項目から引く表", ""]
    lines += _table(("監査の項目", "受け持つ要素"), [
        (_cell(item["id"]), "、".join(f"{g['id']}（{LABELS[g['decision']]}）" for side in ("items", "also")
                                     for g in groups if item["id"] in g[side])) for item in items]) if items else ["無し", ""]
    return "\n".join(lines)


# ---- 命令
def _prompts(source: Path) -> dict:
    try:
        return {"sort": (source / SORT_PROMPT).read_bytes(), "check": (source / CHECK_PROMPT).read_bytes()}
    except OSError as e:
        raise Failed(f"依頼文を読めない（{type(e).__name__}）") from None


def plan(source: Path, target: str, runner) -> dict:
    scope, basis = harness.read_target(target), harness.read_basis(source)
    items, remaining = collect(source, target, scope, basis)
    groups, launches = [], 0
    if items:
        prompts, parts = _prompts(source), harness.load_parts(source)

        def launch(role: str, files: dict) -> dict:
            # 1 つの欄を 1 行にする。長い 1 行は、Read が途中で切るため
            extra = {name: json.dumps(body, ensure_ascii=False, indent=1) + "\n" for name, body in files.items()}
            with contextlib.redirect_stdout(sys.stderr):  # 部品の注意を、結果の JSON に混ぜない
                return harness.launch(parts, runner, target, scope, prompts[role], extra)[0]
        groups, launches = sort_out(launch, items)
    rel = audit_records.record_path(target, {"kind": "", "name": ""}).rsplit("/", 1)[0] + "/plan-draft.md"
    harness._write(source, rel, render(items, remaining, groups, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
    return {"plan": rel, "items": len(items),
            "counts": {d: sum(1 for g in groups if g["decision"] == d) for d in NEEDED}, "launches": launches,
            "remaining": {**remaining, "skills": len(remaining["skills"])}}  # 名前は、対象の作者が付けるので出さない


def main(argv=None, source_root=None, runner=None) -> int:
    _utf8_stream(sys.stderr)
    _utf8_stream(sys.stdout)
    p = argparse.ArgumentParser(description="監査の記録から、直す課題の計画の下書きを作る")
    p.add_argument("--target", required=True)
    args = p.parse_args(argv)
    try:
        text = json.dumps(plan(Path(source_root or default_source_root()), args.target, runner), ensure_ascii=False, indent=2)
    except (Failed, Unfinished) as e:
        print(f"error: {e}", file=sys.stderr)
        return 3 if isinstance(e, Unfinished) else 1
    except Exception as e:  # 例外の文には、パスや答えの文が入りうるので、種類だけを出す
        print(f"error: 想定外（{type(e).__name__}）", file=sys.stderr)
        return 1
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
