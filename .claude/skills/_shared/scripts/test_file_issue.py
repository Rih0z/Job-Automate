"""file_issue.py の試験（設計: CR-190 の計画 rev.5 の M2 と 5 節の F01〜F18。check は CR-187 の段 B の B4 の K01〜K23 と K12b。
課題の票を置かせないことは CR-77 の段 C の C01〜C08。課題の関連と計画のパスは CR-186 の Q01〜Q14）。

一時ディレクトリに、作り物の小さな台帳・順位表を置いて git の repo にし、main() を同じプロセスで呼ぶ
（F15・F18 だけは子プロセスで起動する）。実物の台帳と長期計画には触れない。
実行: python .claude/skills/_shared/scripts/test_file_issue.py
"""
import contextlib
import copy
import datetime
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent / "file_issue.py"
TRACKER = SCRIPT.parents[2] / "issue-lifecycle-tracking" / "scripts" / "issue_tracker.py"  # ロックはここの物を使う
CONFIG = ".claude/issue-tracker.json"
LEDGER = ".claude/skills/_shared/compliance-status.json"
ROADMAP = "docs/pages/roadmap.json"
DOCS_TODO = "まだ無い（置き場を確かめ中）"
OLD_TAB = {"id": "issue-cr-4", "label": "CR-4", "sections": [{"id": "issue-cr-4-s", "heading": "この課題の要約", "blocks": [
    {"type": "p", "html": "前からあるタブ"}]}]}
REQ = [{"at": "2026-01-01", "text": "作り物の依頼"}]


def load():
    spec = importlib.util.spec_from_file_location("file_issue_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def dump(d, crlf=False):
    t = json.dumps(d, ensure_ascii=False, indent=2) + "\n"
    return (t.replace("\n", "\r\n") if crlf else t).encode("utf-8")


def cr(n, rank, requests=None, status="open", finding=None):
    return {"id": f"CR-{n}", "date": "2026-01-01", "finding": finding or f"問題{n}", "principles": [],
            "severity": "Low", "status": status, "priority": "P2", "acceptance": ["確かめる"], "related": [],
            "requests": requests or [], "plan": ROADMAP, "plan_rank": rank, "note": "n"}


def row(rank, name, stage):
    return [str(rank), f"<code>{name}</code>", f"内容{name}", "<code>P2</code>", stage, "<code>docs</code>", "未着手", "", "", ""]


def ledger():
    """順位 1・2 は利用者の依頼、3・4 は違う、5 は利用者の依頼。CR-9 は終えた課題で、番号が最大。"""
    return {"schema": "compliance-status/v1", "findings": [
        cr(1, None, REQ, "done"), cr(2, 1, REQ), cr(3, 2, REQ), cr(4, 3), cr(5, 5, REQ, "backlog"),
        cr(9, None, None, "done", finding="終えた問題"), cr(6, 4)]}


def roadmap():
    rows = [row(1, "CR-2", "1"), row(2, "CR-3", "1"), row(3, "CR-4", "1"),
            row(4, "CR-6", "2"), row(5, "CR-5", "2")]
    return {"id": "roadmap", "sections": [
        {"id": "s3", "heading": "工程", "blocks": [{"type": "table", "columns": ["工程", "目的"], "rows": [["1", "x"]]}]},
        {"id": "s4", "heading": "順位表", "blocks": [{"type": "table", "columns": [
            "順位", "課題", "内容", "優先度", "工程", "担当", "状態", "正本の docs", "先にやる課題", "関係"],
            "rows": rows}]},
        {"id": "s6", "heading": "この計画の更新", "blocks": [{"type": "p", "html": "残る文"}]}],
        "extra_tabs": [copy.deepcopy(OLD_TAB)], "glossary": [{"term": "x", "def": "残る語"}]}


ENTRY = {"finding": "新しい問題", "content": "<code>x.py</code> を直す", "owner": "<code>docs</code>",
         "acceptance": ["試験が通る"], "related": [LEDGER + "#CR-2"], "requests": REQ}


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                           "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *args],
                          capture_output=True, text=True, encoding="utf-8", check=True).stdout


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tpl = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tpl.cleanup)
        root = Path(cls._tpl.name) / "repo"
        for rel, body in ((LEDGER, dump(ledger())), (ROADMAP, dump(roadmap(), crlf=True)),
                          ("issue/README.md", b"x\n"), ("issue/criteria/a.json", b"{}\n"),
                          ("issue/criteria/b.md", b"x\n"), ("other.txt", b"x\n"), (CONFIG, dump(
                              {"sources": [{"type": "json_findings", "path": LEDGER, "array": "findings", "id": "id",
                                            "title": "finding", "status": "status", "closed_values": ["done"]}]}))):
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(body)
        git(root, "init", "-q")
        git(root, "config", "core.autocrlf", "false")
        git(root, "add", ".")
        git(root, "commit", "-q", "-m", "init")
        cls.template = root

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name).resolve() / "repo"
        shutil.copytree(self.template, self.root)
        self.entry_path = Path(td.name) / "entry.json"
        self.mod = self.load_safely()

    def load_safely(self):
        """既定の root を、--root とは別の空の場所にする。--root を無視する誤りは、本物に書かずに試験が落ちる。"""
        mod = load()
        mod.DEFAULT_ROOT = self.root.parent / "decoy"
        return mod

    def copied_script(self, root):
        """子プロセスで動かす script。一時の場所 root の同じ位置へ写すので、誤った実装でも本物には届かない。"""
        dst = root / ".claude/skills/_shared/scripts/file_issue.py"
        tracker = dst.parents[2] / "issue-lifecycle-tracking" / "scripts" / TRACKER.name
        for src, to in ((SCRIPT, dst), (TRACKER, tracker)):
            to.parent.mkdir(parents=True)
            shutil.copyfile(src, to)
        return dst

    def path(self, rel):
        return self.root / rel

    def data(self, rel):
        return json.loads(self.path(rel).read_bytes())

    def put(self, rel, body, commit=True):
        self.path(rel).write_bytes(body)
        if commit:
            git(self.root, "commit", "-q", "-am", "t")

    def files(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*")
                if p.is_file() and ".git" not in p.relative_to(self.root).parts}

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = self.mod.main([*args, "--root", str(self.root)])
            except SystemExit as e:  # argparse の引数の誤り
                code = e.code
            except KeyboardInterrupt:  # 漏れると unittest の実行全体が止まるので、ふつうの失敗にする
                self.fail("KeyboardInterrupt が main の外に漏れた")
        self.out, self.err = out.getvalue(), err.getvalue()
        return code

    def add(self, entry=None, *args, **over):
        e = dict(ENTRY if entry is None else entry, **over)
        self.entry_path.write_bytes(dump(e))
        return self.run_main("add", str(self.entry_path), *args)

    def assert_refused(self, code, call, msg=None):
        before = self.files()
        self.assertEqual(call(), code, (msg, self.out, self.err))
        self.assertEqual(self.files(), before, msg)

    def rows(self):
        return next(b for s in self.data(ROADMAP)["sections"] for b in s["blocks"]
                    if b["type"] == "table" and b["columns"][0] == "順位")["rows"]

    def order(self):
        rows = self.rows()
        self.assertEqual([r[0] for r in rows], [str(i) for i in range(1, len(rows) + 1)])
        return [r[1].replace("<code>", "").replace("</code>", "") for r in rows]

    def ranks(self):
        return {c["id"]: c["plan_rank"] for c in self.data(LEDGER)["findings"]}

    def assert_order(self, *names):
        self.assertEqual(self.order(), list(names))
        ranks = self.ranks()
        self.assertEqual({k: v for k, v in ranks.items() if v is not None},
                         {n: i for i, n in enumerate(names, 1)})

    def finding(self, cid):
        return next(c for c in self.data(LEDGER)["findings"] if c["id"] == cid)


class AddTests(Base):
    def test_F01_default_rank_is_right_after_the_leading_user_requests(self):
        self.assertEqual(self.add(), 0, self.err)
        self.assert_order("CR-2", "CR-3", "CR-10", "CR-4", "CR-6", "CR-5")

    def test_F01b_default_rank_is_first_when_the_top_is_not_a_user_request(self):
        d = ledger()
        d["findings"][1]["requests"] = []
        self.put(LEDGER, dump(d))
        self.assertEqual(self.add(), 0, self.err)
        self.assertEqual(self.order()[0], "CR-10")

    def test_F01c_an_unrequested_issue_at_the_top_ends_the_run(self):
        self.assertEqual(self.run_main("move", "CR-6", "--rank", "1"), 0, self.err)
        git(self.root, "commit", "-q", "-am", "t")
        self.assertEqual(self.add(), 0, self.err)
        self.assertEqual(self.order()[:2], ["CR-10", "CR-6"])

    def test_F01d_default_rank_is_last_when_everything_is_a_user_request(self):
        d, m = ledger(), roadmap()
        d["findings"][3]["requests"] = REQ
        d["findings"][4]["plan_rank"], d["findings"][6]["plan_rank"] = 4, None
        rows = m["sections"][1]["blocks"][0]["rows"]
        del rows[3]
        rows[3][0] = "4"
        self.path(LEDGER).write_bytes(dump(d))
        self.put(ROADMAP, dump(m, crlf=True))
        self.assertEqual(self.add(), 0, self.err)
        self.assertEqual(self.order(), ["CR-2", "CR-3", "CR-4", "CR-5", "CR-10"])

    def test_F02_insertion_shifts_every_copy_and_keeps_the_rest(self):
        before = self.files()
        self.assertEqual(self.add(None, "--rank", "2"), 0, self.err)
        self.assert_order("CR-2", "CR-10", "CR-3", "CR-4", "CR-6", "CR-5")
        want = ledger()  # 順位と追加分のほかは、どのファイルも 1 字も変わらない
        for f in want["findings"]:
            f["plan_rank"] = {"CR-2": 1, "CR-3": 3, "CR-4": 4, "CR-6": 5, "CR-5": 6}.get(f["id"])
        want["findings"].append(self.finding("CR-10"))
        self.assertEqual(self.data(LEDGER), want)
        plan = roadmap()
        rows = plan["sections"][1]["blocks"][0]["rows"]
        rows.insert(1, self.rows()[1])
        for i, r in enumerate(rows, 1):
            r[0] = str(i)
        self.assertEqual(self.data(ROADMAP), plan)
        after = self.files()
        for rel in (LEDGER, ROADMAP):
            before.pop(rel), after.pop(rel)
        self.assertEqual(after, before)  # 書くのは台帳と順位表だけ。一時ファイルも残らない

    def test_F03_rank_bounds(self):
        self.assert_refused(2, lambda: self.add(None, "--rank", "0"))
        self.assert_refused(2, lambda: self.add(None, "--rank", "7"))
        self.assert_refused(2, lambda: self.add(requests=[]), "依頼でないのに --rank が無い")
        no_requests = {k: v for k, v in ENTRY.items() if k != "requests"}
        self.assert_refused(2, lambda: self.add(no_requests), "requests のキーが無い")
        self.assertEqual(self.add(no_requests, "--rank", "1", "--dry-run"), 0, self.err)
        self.assertEqual(self.add(None, "--rank", "6"), 0, self.err)
        self.assertEqual(self.order()[-1], "CR-10")
        git(self.root, "commit", "-q", "-am", "t")
        self.assertEqual(self.add(None, "--rank", "1", finding="別の問題", requests=[]), 0, self.err)
        self.assertEqual(self.order()[0], "CR-11")

    def test_F05_invalid_entries_are_refused(self):
        for key in ("finding", "content", "owner", "acceptance", "related"):
            e = copy.deepcopy(ENTRY)
            del e[key]
            self.assert_refused(2, lambda: self.add(e), f"欠け {key}")
        bad = [("unknown", "x"), ("finding", ""), ("finding", 3), ("content", ""), ("owner", ""),
               ("acceptance", []), ("acceptance", [""]), ("acceptance", "x"), ("acceptance", [1]),
               ("related", "CR-2"), ("related", ["CR-2"]), ("related", ["issue/other.md"]), ("related", [1]),
               ("requests", "x"), ("requests", ["x"]), ("requests", [{"at": "2026-01-01"}]),
               ("requests", [{"at": "1/1", "text": "x"}]), ("requests", [{"at": "2026-01-01", "text": ""}]),
               ("requests", [{"at": "2026-01-01", "text": "x", "by": "y"}]),
               ("priority", "P4"), ("priority", 1), ("severity", "high"), ("state", "保留"), ("state", "完了"),
               ("note", 1)]
        for field in ("content", "owner", "after", "relation"):
            bad += [(field, v) for v in ("<script>x</script>", "<code>x", "x</code>", "</code>x<code>",
                                         "<code><code>x</code></code>", "a > b", 1)]
        for key, value in bad:
            self.assert_refused(2, lambda: self.add(**{key: value}), (key, value))
        surrogate = json.dumps(dict(ENTRY, finding="x\ud800")).encode("ascii")
        for body in (surrogate, b"[]", b"{", b"\xff\xfe"):
            self.entry_path.write_bytes(body)
            self.assert_refused(2, lambda: self.run_main("add", str(self.entry_path)), body[:5])
        self.assert_refused(2, lambda: self.run_main("add", str(self.entry_path) + ".none"), "entry が無い")
        self.assertEqual(self.add(None, "--dry-run", related=[]), 0, self.err)  # 関連が無いことは書ける
        body = dump(ENTRY)
        limit = 1024 * 1024
        for size, code in ((limit, 0), (limit + 1, 2)):
            self.entry_path.write_bytes(body + b" " * (size - len(body)))
            self.assert_refused(code, lambda: self.run_main("add", str(self.entry_path), "--dry-run"), size)

    def test_F06_line_endings_are_kept(self):
        self.assertEqual(self.add(), 0, self.err)
        self.assertNotIn(b"\r\n", self.path(LEDGER).read_bytes())
        b = self.path(ROADMAP).read_bytes()
        self.assertEqual(b.count(b"\n"), b.count(b"\r\n"))

    def test_F06b_unexpected_json_layout_is_refused(self):
        for rel, body in ((LEDGER, json.dumps(ledger(), ensure_ascii=False, indent=1).encode("utf-8") + b"\n"),
                          (ROADMAP, b"\xef\xbb\xbf" + dump(roadmap())), (LEDGER, dump(ledger())[:-1])):
            good = self.path(rel).read_bytes()
            self.put(rel, body)
            self.assert_refused(3, self.add, rel)
            self.put(rel, good)

    def test_F07_written_values(self):
        today = datetime.date.today().isoformat()
        self.assertEqual(self.add(), 0, self.err)
        got = self.finding("CR-10")
        self.assertIn(got["date"], (today, datetime.date.today().isoformat()))
        self.assertEqual({k: got[k] for k in got if k != "date"}, {
            "id": "CR-10", "finding": "新しい問題", "principles": [], "severity": "Medium", "status": "open",
            "priority": "P1", "acceptance": ["試験が通る"], "related": ENTRY["related"], "requests": REQ,
            "plan": ROADMAP, "plan_rank": 3, "note": ""})
        self.assertEqual(self.rows()[2], ["3", "<code>CR-10</code>", ENTRY["content"], "<code>P1</code>", "1",
                                          "<code>docs</code>", "未着手", "", "", ""])
        self.assertEqual(self.data(ROADMAP)["extra_tabs"], [OLD_TAB])

    def test_F07b_in_progress_adds_the_tab(self):
        self.assertEqual(self.add(state="進行中", priority="P2", severity="High", after="<code>CR-2</code>",
                                  relation="<code>CR-3</code>", note="メモ"), 0, self.err)
        day = self.finding("CR-10")["date"]
        self.assertEqual(self.rows()[2], ["3", "<code>CR-10</code>", ENTRY["content"], "<code>P2</code>", "1",
                                          "<code>docs</code>", "進行中", DOCS_TODO, "<code>CR-2</code>",
                                          "<code>CR-3</code>"])
        self.assertEqual((self.finding("CR-10")["severity"], self.finding("CR-10")["note"]), ("High", "メモ"))
        self.assertEqual(self.data(ROADMAP)["extra_tabs"], [OLD_TAB,
            {"id": "issue-cr-10", "label": "CR-10", "sections": [
                {"id": "issue-cr-10-s", "heading": "この課題の要約", "blocks": [
                    {"type": "p", "html": "正本の docs: " + DOCS_TODO},
                    {"type": "p", "html": f"状態: 進行中　日付: {day}"},
                    {"type": "p", "html": ENTRY["content"]}]}]}])

    def test_F08_dry_run_writes_nothing(self):
        self.assert_refused(0, lambda: self.add(None, "--dry-run"))
        self.assertIn("CR-10", self.out)
        self.assertIn("3 位", self.out)
        self.assertNotIn("build_portal", self.out)  # 書いていないので、次の命令は出さない
        self.assert_refused(0, lambda: self.run_main("move", "CR-5", "--dry-run"))
        self.assertIn("3 位", self.out)

    def test_F12_id_is_max_plus_one_and_same_finding_is_refused(self):
        self.assert_refused(2, lambda: self.add(finding="問題4"))
        self.assert_refused(2, lambda: self.add(finding="問題5"), "backlog も終えていない")
        for status in ("false-positive", "obsolete"):
            d = ledger()
            d["findings"][5]["status"] = status
            self.put(LEDGER, dump(d))
            self.assertEqual(self.add(None, "--dry-run", finding="終えた問題"), 0, self.err)
        self.assertEqual(self.add(finding="終えた問題"), 0, self.err)  # 終えた CR と同じ文は通る
        self.assertEqual(self.data(LEDGER)["findings"][-1]["id"], "CR-10")
        git(self.root, "commit", "-q", "-am", "t")
        self.assert_refused(2, lambda: self.add(finding="終えた問題"), "もう一度同じ entry")

    def test_F12c_a_number_used_only_in_the_history_is_not_reused(self):
        used = dict(ledger(), findings=ledger()["findings"] + [cr(30, None, None, "done", "本文の CR-99 は数えない")])
        with self.subTest(case="消した課題"):
            self.put(LEDGER, dump(used))
            self.put(LEDGER, dump(ledger()))
            self.assertEqual(self.add(), 0, self.err)
            self.assertEqual(self.data(LEDGER)["findings"][-1]["id"], "CR-31")
        with self.subTest(case="別の branch"):
            git(self.root, "checkout", "-q", "--", ".")
            here = git(self.root, "branch", "--show-current").strip()
            git(self.root, "checkout", "-q", "-b", "other")
            used["findings"][-1]["id"] = "CR-40"
            self.put(LEDGER, dump(used))
            git(self.root, "checkout", "-q", here)
            self.assertEqual(self.add(), 0, self.err)
            self.assertEqual(self.data(LEDGER)["findings"][-1]["id"], "CR-41")
        with self.subTest(case="合流の commit だけ"):
            git(self.root, "checkout", "-q", "--", ".")
            git(self.root, "checkout", "-q", "-b", "side")
            git(self.root, "commit", "-q", "--allow-empty", "-m", "side")
            git(self.root, "merge", "-q", "--no-commit", "--no-ff", "-s", "ours", "other")
            used["findings"][-1]["id"] = "CR-60"
            self.put(LEDGER, dump(used))
            git(self.root, "checkout", "-q", here)
            self.assertEqual(self.add(), 0, self.err)
            self.assertEqual(self.data(LEDGER)["findings"][-1]["id"], "CR-61")

    def test_F12e_an_unreadable_history_is_refused(self):
        real = subprocess.run
        for case, late in (("時間切れ", True), ("失敗", False)):
            def run(cmd, *args, **kw):
                if "log" not in cmd:
                    return real(cmd, *args, **kw)
                if late:
                    raise subprocess.TimeoutExpired("git", 1)
                return subprocess.CompletedProcess(cmd, 128, b"", b"fatal: x")
            with self.subTest(case), mock.patch.object(self.mod.subprocess, "run", run):
                self.assert_refused(4, self.add)
                self.assertIn("履歴で使った番号を確かめられない", self.err)

    def test_F12d_the_working_tree_wins_when_it_has_the_larger_number(self):
        self.put(LEDGER, dump(dict(ledger(), findings=[cr(7, None, None, "done"), *ledger()["findings"]])))
        self.put(LEDGER, dump(ledger()))
        self.assertEqual(self.add(), 0, self.err)
        self.assertEqual(self.data(LEDGER)["findings"][-1]["id"], "CR-10")

    def test_F12b_closed_values_match_the_issue_tracker_config(self):
        cfg = json.loads((SCRIPT.parents[4] / ".claude" / "issue-tracker.json").read_text(encoding="utf-8"))
        values = next(s["closed_values"] for s in cfg["sources"] if s["path"] == LEDGER)
        self.assertEqual(sorted(self.mod.CLOSED), sorted(values))

    def test_F14_stage_is_copied_from_the_row_above(self):
        for rank, stage in (("1", "1"), ("5", "2"), ("4", "1"), ("6", "2")):
            with self.subTest(rank=rank):
                git(self.root, "checkout", "-q", "--", ".")
                self.assertEqual(self.add(None, "--rank", rank), 0, self.err)
                self.assertEqual(self.rows()[int(rank) - 1][4], stage)


class MoveTests(Base):
    def test_F13_move_raises_to_the_default_rank(self):
        before = {r[1]: r for r in self.rows()}
        self.assertEqual(self.run_main("move", "CR-5"), 0, self.err)
        self.assert_order("CR-2", "CR-3", "CR-5", "CR-4", "CR-6")
        for r in self.rows():
            old = before[r[1]]
            self.assertEqual(r[1:4] + r[5:], old[1:4] + old[5:])
            self.assertEqual(r[4], "1" if r[1] == "<code>CR-5</code>" else old[4])  # F14: 動かした行だけ工程を写す
        got, want = self.data(ROADMAP), roadmap()
        got["sections"][1]["blocks"][0]["rows"] = want["sections"][1]["blocks"][0]["rows"] = []
        self.assertEqual(got, want)  # タブとほかの節は変わらない

    def test_F13b_move_does_not_lower_without_rank(self):
        self.assert_refused(0, lambda: self.run_main("move", "CR-2"))
        self.assert_refused(0, lambda: self.run_main("move", "CR-4"), "既定の位置にある")

    def test_F13c_move_with_rank_can_lower(self):
        self.assertEqual(self.run_main("move", "CR-2", "--rank", "5"), 0, self.err)
        self.assert_order("CR-3", "CR-4", "CR-6", "CR-5", "CR-2")
        self.assertEqual(self.rows()[4][4], "2")

    def test_F14b_move_to_the_top_copies_the_stage_of_the_next_row(self):
        self.assertEqual(self.run_main("move", "CR-5", "--rank", "1"), 0, self.err)
        self.assert_order("CR-5", "CR-2", "CR-3", "CR-4", "CR-6")
        self.assertEqual([r[4] for r in self.rows()], ["1", "1", "1", "1", "2"])

    def test_F13e_move_refuses_unknown_or_unranked_issues_and_bad_ranks(self):
        for target in ("CR-9", "CR-77", "anthropic-99", "x"):
            self.assert_refused(2, lambda: self.run_main("move", target), target)
        for rank in ("0", "6"):
            self.assert_refused(2, lambda: self.run_main("move", "CR-2", "--rank", rank), rank)


class LockTests(Base):
    """CR-93: 書く時は、issue_tracker.py の書く命令と同じロックを、読む前から書き終わるまで持つ。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        spec = importlib.util.spec_from_file_location("issue_tracker_for_file_issue", TRACKER)
        cls.tracker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.tracker)

    def setUp(self):
        super().setUp()
        self.mod.issue_tracker = lambda: self.tracker

    def test_L01_add_and_move_give_up_while_another_writer_holds_the_lock(self):
        with self.tracker.write_lock(self.path(CONFIG)), mock.patch.object(self.tracker, "LOCK_WAIT", 0):
            for call in (self.add, lambda: self.run_main("move", "CR-5")):
                self.assert_refused(4, call)
                self.assertIn("ほかの session が書いている", self.err)
            self.assertEqual(self.add(None, "--dry-run"), 0, self.err)  # 書かない時は待たない
        self.assertEqual(self.add(), 0, self.err)
        with self.tracker.write_lock(self.path(CONFIG)):  # 終えたら放している
            pass

    def test_L02_add_reads_after_the_other_writer_finished(self):
        held = self.tracker.write_lock(self.path(CONFIG))
        held.__enter__()

        def other_writer_finishes(_):
            self.put(LEDGER, dump(dict(ledger(), findings=ledger()["findings"] + [cr(50, None, None, "done")])))
            held.__exit__(None, None, None)
        with mock.patch.object(self.tracker.time, "sleep", side_effect=other_writer_finishes) as waited:
            self.assertEqual(self.add(), 0, self.err)
        waited.assert_called_once()
        self.assertEqual([f["id"] for f in self.data(LEDGER)["findings"]][-2:], ["CR-50", "CR-51"])

    def test_L03_an_issue_added_while_a_note_is_being_written_is_not_lost(self):
        real, codes = self.tracker._atomic_write, []

        def add_in_between(path, data):  # note が台帳を読んだ後、書く直前に、別の session が起票する
            with mock.patch.object(self.tracker, "LOCK_WAIT", 0):
                codes.append(self.add())
            real(path, data)
        with mock.patch.object(self.tracker, "_atomic_write", add_in_between), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.tracker.main(["note", "CR-2", "--text", "記録", "--config", str(self.path(CONFIG))]), 0)
        ids = [f["id"] for f in self.data(LEDGER)["findings"]]
        self.assertEqual((codes, "CR-10" in ids), ([4], False), "起票が成功と出たのに、課題が消えた")
        self.assertIn("記録", self.finding("CR-2")["note"])

    def test_L04_a_missing_config_or_an_unsupported_lock_is_refused(self):
        with mock.patch.object(self.tracker, "_try_lock", side_effect=OSError("使えない")):
            self.assert_refused(4, self.add)
            self.assertIn("ロックを掛けられない", self.err)
        self.path(CONFIG).unlink()
        self.assert_refused(4, lambda: self.run_main("move", "CR-5"))
        self.assertIn("設定を読めない", self.err)


class SafetyTests(Base):
    def test_F04_inconsistent_copies_are_refused(self):
        def ledger_rank(i, v):
            d = ledger()
            d["findings"][i]["plan_rank"] = v
            return LEDGER, dump(d)

        def table(f):
            m = roadmap()
            f(m["sections"][1]["blocks"][0]["rows"])
            return ROADMAP, dump(m, crlf=True)
        cases = {
            "台帳の順位が違う": ledger_rank(1, 2), "表だけにある": ledger_rank(3, None),
            "台帳だけにある": ledger_rank(5, 6), "順位が整数でない": ledger_rank(1, "1"),
            "台帳に同じ番号が 2 件": (LEDGER, dump(dict(ledger(), findings=ledger()["findings"] + [cr(4, 3)]))),
            "同じ番号の片方に順位が無い": (LEDGER, dump(dict(ledger(), findings=ledger()["findings"] + [cr(4, None)]))),
            "9 列の行": table(lambda r: r[1].pop()), "連番でない": table(lambda r: r[4].__setitem__(0, "6")),
            "同じ課題が 2 行": table(lambda r: r[4].__setitem__(1, "<code>CR-2</code>")),
            "読めない課題の名前": table(lambda r: r[4].__setitem__(1, "CR-5 ほか")),
            "順位表が無い": (ROADMAP, dump({"id": "roadmap", "sections": [], "extra_tabs": []})),
        }
        for name, (rel, body) in cases.items():
            good = self.path(rel).read_bytes()
            self.put(rel, body)
            self.assert_refused(3, self.add, name)
            self.assert_refused(3, lambda: self.run_main("move", "CR-5"), name)
            self.put(rel, good)
        # 写しは一致するが連番でない（1,2,3,4,6）
        rel, body = ledger_rank(4, 6)
        self.put(rel, body)
        self.put(*table(lambda r: r[4].__setitem__(0, "6")))
        self.assert_refused(3, self.add, "表と台帳がそろって連番でない")
        git(self.root, "checkout", "-q", "HEAD~2", "--", ".")
        git(self.root, "commit", "-q", "-am", "t")

    def test_F09_a_file_changed_after_reading_is_not_overwritten(self):
        real = self.mod.read_bytes
        for rel in (LEDGER, ROADMAP):
            seen = []

            def changed(p):
                b = real(p)
                seen.append(Path(p).name)
                return b + b" " if Path(p).name == Path(rel).name and seen.count(Path(rel).name) > 1 else b
            self.mod.read_bytes = changed
            self.assert_refused(4, self.add, rel)

    def test_F10_a_failed_write_is_rolled_back(self):
        before, real, calls = self.files(), self.mod._replace, []

        def fail_second(src, dst):
            calls.append(Path(dst).name)
            if len(set(calls)) == 2 and not self.restoring(calls):
                raise PermissionError("使用中")
            return real(src, dst)
        self.mod._replace = fail_second
        self.mod.RETRY_WAIT = 0
        self.assertEqual(self.add(), 5, (self.out, self.err))
        self.assertEqual(self.files(), before)  # 一時ファイルも残らない

    @staticmethod
    def restoring(calls):
        return calls[-1] == calls[0] and len(calls) > 1

    def test_F10b_a_transient_permission_error_is_retried(self):
        real, left = self.mod._replace, []

        def flaky(src, dst):
            if left:
                left.pop()
                raise PermissionError("使用中")
            return real(src, dst)
        self.mod._replace = flaky
        self.mod.RETRY_WAIT = 0
        left[:] = [1] * 10  # 10 回とも失敗したら、あきらめる
        self.assert_refused(5, self.add)
        left[:] = [1] * 9  # 10 回目で書ける
        self.assertEqual(self.add(), 0, self.err)
        self.assert_order("CR-2", "CR-3", "CR-10", "CR-4", "CR-6", "CR-5")

    def test_F10c_a_failed_rollback_names_the_files(self):
        real, done = self.mod._replace, []

        def only_first(src, dst):
            if done:
                raise PermissionError("使用中")
            done.append(Path(dst).name)
            return real(src, dst)
        self.mod._replace = only_first
        self.mod.RETRY_WAIT = 0
        self.assertEqual(self.add(), 6, (self.out, self.err))
        self.assertIn(done[0], self.err)
        self.assertFalse([p for p in self.files() if p.endswith(".tmp")])

    def test_F10e_changes_by_another_writer_survive_the_rollback(self):
        # 書く順は 台帳 → 順位表。順位表の置き換えに失敗し続ける間に、ほかの書き手が書く
        for victim, code in ((ROADMAP, 5), (LEDGER, 6)):  # まだ書いていない物 / 自分が書いた後の物
            with self.subTest(victim=victim):
                git(self.root, "checkout", "-q", "--", ".")
                self.mod = self.load_safely()
                self.mod.RETRY_WAIT = 0
                real = self.mod._replace

                def failing(src, dst):
                    if Path(dst).name != "roadmap.json":
                        return real(src, dst)
                    self.path(victim).write_bytes(b"other")
                    raise PermissionError("使用中")
                self.mod._replace = failing
                self.assertEqual(self.add(), code, (self.out, self.err))
                self.assertEqual(self.path(victim).read_bytes(), b"other", "ほかの書き手の内容が消えた")
                if code == 6:
                    self.assertIn(victim, self.err)
                else:
                    self.assertEqual(self.data(LEDGER), ledger())  # 自分が書いた台帳は戻る

    def test_F10f_a_locked_temporary_file_is_retried_then_named(self):
        real, left = Path.unlink, []

        def locked(p, *a, **k):
            if p.suffix == ".tmp" and left:
                left.pop()
                raise PermissionError("使用中")
            return real(p, *a, **k)
        self.mod.RETRY_WAIT = 0
        self.mod._replace = mock.Mock(side_effect=PermissionError("使用中"))
        with mock.patch.object(Path, "unlink", locked):
            left[:] = [1] * 9
            self.assert_refused(5, self.add)  # 消し直して残らない
            left[:] = [1] * 1000
            self.assertEqual(self.add(), 5, self.err)
        self.assertIn(".tmp", self.err)

    def test_F10g_an_interrupt_while_removing_the_temporary_file_still_names_it(self):
        def locked(p, *a, **k):
            raise PermissionError("使用中")
        self.mod._replace = mock.Mock(side_effect=ValueError("失敗"))
        self.mod.time = mock.Mock(sleep=mock.Mock(side_effect=KeyboardInterrupt))
        with mock.patch.object(Path, "unlink", locked):
            self.assertEqual(self.add(), 5, self.err)
        self.assertIn(".tmp", self.err)

    def test_F10h_an_interrupt_during_the_rollback_names_the_file(self):
        real, calls = self.mod._replace, []

        def interrupt(src, dst):
            calls.append(1)
            if len(calls) > 1:  # 2 つ目を書く時と、1 つ目を書き戻す時
                raise KeyboardInterrupt
            return real(src, dst)
        self.mod._replace = interrupt
        self.assertEqual(self.add(), 6, (self.out, self.err))
        self.assertIn(LEDGER, self.err)

    def test_F10d_keyboard_interrupt_is_rolled_back(self):
        before, real, calls = self.files(), self.mod._replace, []

        def interrupt(src, dst):
            calls.append(1)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return real(src, dst)
        self.mod._replace = interrupt
        self.assertEqual(self.add(), 5, (self.out, self.err))
        self.assertEqual(self.files(), before)

    def test_F11_uncommitted_changes_are_refused(self):
        self.put("other.txt", b"changed\n", commit=False)
        self.assertEqual(self.add(), 0, self.err)  # 関係の無いファイルでは止まらない
        self.assert_refused(4, self.add, "commit の前にもう一度")
        self.assertEqual(self.add(None, "--dry-run", finding="別"), 0, self.err)
        self.assertIn("CR-11", self.out)
        self.assertIn("4 位", self.out)
        for rel in (LEDGER, ROADMAP):
            git(self.root, "checkout", "-q", "--", ".")
            self.put(rel, self.path(rel).read_bytes().replace("問題4".encode(), "問題四".encode())
                     .replace("内容CR-4".encode(), "内容四".encode()),
                     commit=False)
            self.assert_refused(4, self.add, rel)

    def test_F11d_missing_git_is_refused(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.root)}):
            self.assert_refused(4, self.add)
            self.assert_refused(4, lambda: self.run_main("move", "CR-5"))  # move は履歴を読まないので、別の所で止まる
            self.assertIn("エラー: git で確かめられない", self.err)
            self.assertEqual(self.add(None, "--dry-run"), 0, self.err)

    def test_failures_do_not_show_absolute_paths(self):
        """add・move の失敗の文は画面と CI のログに残るので、例外の文にある場所を出さない（CR-206）。"""
        def fails(x):
            def f(*a, **kw):
                raise x
            return f
        ledger = str(self.path(LEDGER))
        late = subprocess.TimeoutExpired(["git", "-C", str(self.root), "log"], 60)
        cases = [
            ("台帳を読めない", 3, "台帳か長期計画を読めない: PermissionError", self.mod, "read_bytes", PermissionError(13, "Permission denied", ledger)),
            ("git が無い", 4, "確かめられない: FileNotFoundError", self.mod.subprocess, "run", FileNotFoundError(2, "not found", str(self.root))),
            ("git の時間切れ", 4, "確かめられない: TimeoutExpired", self.mod.subprocess, "run", late),
            ("書けない", 5, "PermissionError", self.mod, "write_file", PermissionError(13, "Permission denied", ledger)),
        ]
        for case, code, text, where, name, x in cases:
            for call in (self.add, lambda: self.run_main("move", "CR-5", "--rank", "1")):
                with self.subTest(case=case), mock.patch.object(where, name, fails(x)):
                    self.assert_refused(code, call)
                    self.assertIn(text, self.err)
                    for path in (str(self.root), self.root.as_posix(), repr(str(self.root))[1:-1]):
                        self.assertNotIn(path, self.out + self.err)
        with self.subTest(case="entry が無い"):
            missing = self.root / "none.json"
            self.assert_refused(2, lambda: self.run_main("add", str(missing)))
            self.assertIn("entry を読めない: FileNotFoundError", self.err)
            self.assertNotIn(repr(str(self.root))[1:-1], self.err)

    def test_F11b_staged_changes_are_refused(self):
        self.put(LEDGER, dump(dict(ledger(), note="x")), commit=False)
        git(self.root, "add", LEDGER)
        self.assert_refused(4, self.add)

    def test_F11c_outside_git_is_refused(self):
        def rm(func, path, _):
            os.chmod(path, 0o700)
            func(path)
        shutil.rmtree(self.root / ".git", onerror=rm)
        old = os.environ.get("GIT_CEILING_DIRECTORIES")
        os.environ["GIT_CEILING_DIRECTORIES"] = str(self.root.parent)
        self.addCleanup(lambda: os.environ.pop("GIT_CEILING_DIRECTORIES") if old is None
                        else os.environ.__setitem__("GIT_CEILING_DIRECTORIES", old))
        self.assert_refused(4, self.add)
        self.assert_refused(4, lambda: self.run_main("move", "CR-5"))
        self.assertIn("エラー: git で確かめられない", self.err)
        self.assertEqual(self.add(None, "--dry-run"), 0, self.err)

    def test_F15_works_without_utf8_environment(self):
        self.entry_path.write_bytes(dump(ENTRY))
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
        # -S: site-packages の .pth を読まない（読むと起動が重い端末がある。CR-235）
        r = subprocess.run([sys.executable, "-S", str(self.copied_script(self.root.parent / "decoy")), "add",
                            str(self.entry_path), "--root", str(self.root)],
                           capture_output=True, env=env, cwd=self.entry_path.parent)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("CR-10", r.stdout.decode("utf-8"))
        self.assertIn("3 位", r.stdout.decode("utf-8"))
        self.assertEqual(self.order()[2], "CR-10")  # script の置き場でなく、--root の repo が変わる

    def test_F16_a_half_written_state_is_detected(self):
        before = self.path(ROADMAP).read_bytes()
        for rank in (None, "6"):  # 6 は末尾。表の既存の行だけを見る照合では見つからない
            with self.subTest(rank=rank):
                git(self.root, "checkout", "-q", "--", ".")
                self.assertEqual(self.add(None, *(("--rank", rank) if rank else ())), 0, self.err)
                new_ledger = self.path(LEDGER).read_bytes()
                git(self.root, "checkout", "-q", "--", ".")
                self.assertEqual(self.path(ROADMAP).read_bytes(), before)
                self.path(LEDGER).write_bytes(new_ledger)
                self.assert_refused(3, lambda: self.add(finding="別の問題"))

    def test_F18_default_root_and_next_commands(self):
        self.entry_path.write_bytes(dump(ENTRY))
        r = subprocess.run([sys.executable, "-S", str(self.copied_script(self.root)), "add", str(self.entry_path)],
                           capture_output=True, cwd=self.entry_path.parent)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.order()[2], "CR-10")
        out = r.stdout.decode("utf-8")
        for needle in ("CR-10", "3 位", "build_portal.py render docs/site.json",
                       "build_portal.py verify docs/site.json", "commit"):
            self.assertIn(needle, out)


def tab(name, docs, state, content, date="2026-01-02"):
    tid = "issue-" + name.lower()
    return {"id": tid, "label": name, "sections": [{"id": tid + "-s", "heading": "この課題の要約", "blocks": [
        {"type": "p", "html": f"正本の docs: {docs}"}, {"type": "p", "html": f"状態: {state}　日付: {date}"},
        {"type": "p", "html": content}]}]}


LINK = '<a href="guide.html#sec-keep">手引き</a>'
NO_DOCS = "人向けの docs を作らない課題（エージェント向けの文書だけ）"
GUIDE = "docs/pages/guide.json"


def good_plan():
    """順位 2 は未着手でリンクあり、3・4 は進行中、5 は保留。"""
    d = roadmap()
    rows = d["sections"][1]["blocks"][0]["rows"]
    rows[1][7] = LINK
    d["extra_tabs"] = []
    for i, name, state in ((2, "CR-4", "進行中"), (3, "CR-6", "進行中"), (4, "CR-5", "保留")):
        rows[i][6], rows[i][7] = state, LINK
        d["extra_tabs"].append(tab(name, LINK, state, rows[i][2]))
    return d


def progress(name, state="進行中", date="2026-01-02", type="note"):
    """進み具合の欄（CR-187 の B5a の設計 2 節の形）。"""
    return {"type": type, "html": f"<strong><code>{name}</code>（題名と <code>B5</code>）の進み具合</strong>　状態: {state}　日付: {date}。残り: x。"}


def guide():
    """good_plan の 4 つのリンクの先に、課題ごとの欄を置く。"""
    return {"id": "guide", "sections": [{"id": "keep", "heading": "h", "blocks": [
        {"type": "p", "html": "本文"}, progress("CR-3", "未着手"), progress("CR-4", "進行中"),
        progress("CR-6", "進行中"), progress("CR-5", "保留")]}]}


class CheckTests(Base):
    """check（CR-187 の段 B の B4。設計: 長期計画の形の検査）。"""

    def setUp(self):
        super().setUp()
        self.write(good_plan())
        self.path(GUIDE).write_bytes(dump(guide()))
        self.stage()
        git(self.root, "commit", "-q", "-m", "good")

    def write(self, plan):
        self.path(ROADMAP).write_bytes(dump(plan))

    def stage(self):
        git(self.root, "add", "-A")

    def check(self, *args):
        code = self.run_main("check", *args)
        self.assertNotIn("Traceback", self.out + self.err)
        return code, sorted(set(re.findall(r"^VIOLATION (P[0-9]+) ", self.out, re.M)))

    def both(self, want_code, want_rules):
        """作業ツリーと index の両方で、終了コードと規則が同じになる。"""
        self.stage()
        for args in ((), ("--staged",)):
            self.assertEqual(self.check(*args), (want_code, want_rules), (args, self.out, self.err))
            n = len(re.findall(r"(?m)^VIOLATION ", self.out))
            self.assertRegex(self.out, rf"(?m)^SUMMARY violations={n} reports=[0-9]+$")

    def reset(self):
        git(self.root, "reset", "-q", "--hard")

    def plans(self, rules, cases, code=1, names=None):
        """正しい計画から 1 か所だけを変えた場面を順に見る。names は、誤りの行に出るはずの課題。"""
        for name, change in cases.items():
            with self.subTest(case=name):
                self.reset()
                d = good_plan()
                rows = d["sections"][1]["blocks"][0]["rows"]
                change(d, rows, d["extra_tabs"])
                self.write(d)
                self.both(code, rules)
                if name in (names or {}):
                    self.assertRegex(self.out, rf"(?m)^VIOLATION .*{names[name]}(?![0-9])")

    def test_K01_good_tree_passes(self):
        self.both(0, [])
        self.assertIn("SUMMARY violations=0 reports=0", self.out)

    def test_K02_unreadable_files_are_p1(self):
        def body(rel):
            return self.path(rel).read_bytes()
        cases = {
            "conflict": lambda b: b"<<<<<<< HEAD\n" + b + b"=======\n>>>>>>> x\n",
            "cut": lambda b: b[:len(b) // 2], "not-utf8": lambda b: b.replace(b"CR-2", b"\xff\xfe"),
            "mixed-newlines": lambda b: b.replace(b"\n", b"\r\n", 1),
            "indent": lambda b: json.dumps(json.loads(b), ensure_ascii=False, indent=1).encode("utf-8"),
            "deep": lambda b: b"[" * 100000 + b"]" * 100000, "missing": None}
        for rel in (ROADMAP, LEDGER):
            for name, change in cases.items():
                with self.subTest(file=rel, case=name):
                    self.reset()
                    if change:
                        self.path(rel).write_bytes(change(body(rel)))
                    else:
                        self.path(rel).unlink()
                    self.both(1, ["P1"])
                    self.assertIn(f"VIOLATION P1 {rel}: ", self.out)
        with self.subTest(case="both-broken"):  # 壊れたファイルごとに 1 行
            self.reset()
            for rel in (ROADMAP, LEDGER):
                self.path(rel).write_bytes(b"{")
            self.both(1, ["P1"])
            for rel in (ROADMAP, LEDGER):
                self.assertIn(f"VIOLATION P1 {rel}: ", self.out)
            self.assertIn("SUMMARY violations=2 ", self.out)

    def test_K03_wrong_shapes_are_p1(self):
        def table(d):
            return d["sections"][1]["blocks"][0]
        self.plans(["P1"], {
            "column-name": lambda d, r, t: table(d)["columns"].__setitem__(6, "状態の値"),
            "two-tables": lambda d, r, t: d["sections"][1]["blocks"].append(copy.deepcopy(table(d))),
            "empty-table": lambda d, r, t: table(d).update(rows=[]),
            "rows-is-int": lambda d, r, t: table(d).update(rows=5),
            "extra-tabs-is-object": lambda d, r, t: d.update(extra_tabs={}),
            "extra-tabs-has-int": lambda d, r, t: t.append(5),
            "section-is-null": lambda d, r, t: d["sections"].append(None),
            "block-is-int": lambda d, r, t: d["sections"][0]["blocks"].append(5),
            "blocks-is-null": lambda d, r, t: d["sections"][0].update(blocks=None)})
        bad_id = cr(2, 1, REQ)
        bad_id["id"] = 2
        cases = {"no-findings": {"schema": "x"}, "finding-is-int": {"findings": [5]}, "top-is-array": [1],
                 "id-is-int": {"findings": [bad_id]}, "findings-is-object": {"findings": {}},
                 "same-id-twice": {"findings": ledger()["findings"] + [cr(2, 1, REQ)]}}
        for name, d in cases.items():
            with self.subTest(case=name):
                self.reset()
                self.path(LEDGER).write_bytes(dump(d))
                self.both(1, ["P1"])
        with self.subTest(case="plan-is-array"):
            self.reset()
            self.write([1])
            self.both(1, ["P1"])

    def test_K04_unmerged_roadmap_is_p1(self):
        sha = git(self.root, "hash-object", ROADMAP).strip()
        git(self.root, "rm", "-q", "--cached", ROADMAP)
        subprocess.run(["git", "-C", str(self.root), "update-index", "--index-info"], check=True, input="".join(
            f"100644 {sha} {n}\t{ROADMAP}\n" for n in (1, 2, 3)).encode("utf-8"))
        self.assertEqual(self.check("--staged"), (1, ["P1"]), (self.out, self.err))

    def test_K05_bad_row_does_not_hide_other_rows(self):
        def bad(i, value):
            def change(d, r, t):
                r[1][6] = "完了"
                r[i] = value(r[i])
            return change
        self.plans(["P2", "P3"], {
            "nine": bad(2, lambda r: r[:9]), "eleven": bad(2, lambda r: r + [""]), "int": bad(2, lambda r: 5),
            "null": bad(2, lambda r: None), "ten-letters": bad(2, lambda r: "0123456789"),
            "cell-is-int": bad(2, lambda r: r[:9] + [5])})

    def test_K06_ranks_and_copies_are_p2(self):
        self.plans(["P2"], {
            "gap": lambda d, r, t: r[4].__setitem__(0, "6"),
            "same-issue-twice": lambda d, r, t: r.append(["6", *r[0][1:]]),
            "unreadable-issue": lambda d, r, t: r[0].__setitem__(1, "CR-2"),
            "ledger-copy": lambda d, r, t: (r[0].__setitem__(0, "2"), r[1].__setitem__(0, "1"),
                                            r.insert(0, r.pop(1)))},
            names={"same-issue-twice": "CR-2", "ledger-copy": "CR-3"})
        with self.subTest(case="only-in-ledger"):
            self.reset()
            d = ledger()
            d["findings"].append(cr(10, 6))
            self.path(LEDGER).write_bytes(dump(d))
            self.both(1, ["P2"])

    def test_K07_unknown_state_is_p3(self):
        def state(i, value):
            return lambda d, r, t: r[i].__setitem__(6, value)

        def with_tab(d, r, t):
            r[2][6] = "完了"
            t[0]["sections"][0]["blocks"][1]["html"] = "状態: 完了　日付: 2026-01-02"

        def unknown_docs(d, r, t):
            r[1][6], r[1][7] = "完了", "あとで決める"

        def wrong_content(d, r, t):
            r[2][6], r[2][2] = "完了", "違う内容"
        self.plans(["P3"], {"done": state(1, "完了"), "empty": state(1, ""), "trailing-space": state(1, "進行中 "),
                            "empty-docs": state(0, "完了"), "tab-says-active": state(2, "完了"), "tab-says-done": with_tab})
        self.plans(["P3", "P6"], {"unknown-docs": unknown_docs})
        self.plans(["P3", "P5"], {"tab-content-differs": wrong_content})

    def test_K08_rows_and_tabs_are_one_to_one(self):
        self.plans(["P4"], {
            "active-without-tab": lambda d, r, t: t.pop(0), "second-active-without-tab": lambda d, r, t: t.pop(1),
            "held-without-tab": lambda d, r, t: t.pop(2),
            "tab-of-not-started": lambda d, r, t: t.append(tab("CR-3", LINK, "未着手", r[1][2])),
            "tab-of-unknown-issue": lambda d, r, t: t.append(tab("CR-9", LINK, "進行中", "x")),
            "same-label-twice": lambda d, r, t: t.append(copy.deepcopy(t[0]))},
            names={"active-without-tab": "CR-4", "second-active-without-tab": "CR-6", "held-without-tab": "CR-5",
                   "tab-of-not-started": "CR-3", "tab-of-unknown-issue": "CR-9", "same-label-twice": "CR-4"})

    def test_K09_tab_shape_is_p4(self):
        def sec(t):
            return t[0]["sections"][0]
        self.plans(["P4"], {
            "tab-id": lambda d, r, t: t[0].update(id="issue-CR-4"),
            "section-id": lambda d, r, t: sec(t).update(id="issue-cr-4"),
            "heading": lambda d, r, t: sec(t).update(heading="要約"),
            "two-sections": lambda d, r, t: t[0]["sections"].append(copy.deepcopy(sec(t))),
            "four-blocks": lambda d, r, t: sec(t)["blocks"].append({"type": "p", "html": "x"}),
            "two-blocks": lambda d, r, t: sec(t)["blocks"].pop(),
            "block-type": lambda d, r, t: sec(t)["blocks"][0].update(type="note"),
            "block-key": lambda d, r, t: sec(t)["blocks"][0].update(x="y"),
            "label-is-array": lambda d, r, t: t[0].update(label=["CR-4"]),
            "no-label": lambda d, r, t: t[0].pop("label"),
            "sections-is-object": lambda d, r, t: t[0].update(sections={}),
            "blocks-is-null": lambda d, r, t: sec(t).update(blocks=None),
            "html-is-int": lambda d, r, t: sec(t)["blocks"][2].update(html=5)})

    def test_K10_tab_lines_must_match_the_row(self):
        def line(n, text):
            return lambda d, r, t: t[0]["sections"][0]["blocks"][n].update(html=text)
        self.plans(["P5"], {
            "docs": line(0, "正本の docs: x"), "state": line(1, "状態: 保留　日付: 2026-01-02"),
            "no-date": line(1, "状態: 進行中"), "no-such-day": line(1, "状態: 進行中　日付: 2026-02-30"),
            "after-date": line(1, "状態: 進行中　日付: 2026-01-02 ごろ"), "content": line(2, "違う内容"),
            "held-state": lambda d, r, t: t[2]["sections"][0]["blocks"][1].update(html="状態: 進行中　日付: 2026-01-02")},
            names={"docs": "CR-4", "content": "CR-4", "held-state": "CR-5"})

    def set_docs(self, i, cell):
        """行 i の正本の docs のセルと、あればタブの 1 行目を同じ値にする。"""
        def change(d, r, t):
            r[i][7] = cell
            if i >= 2:
                t[i - 2]["sections"][0]["blocks"][0]["html"] = f"正本の docs: {cell}"
        return change

    def test_K11_invalid_docs_cells_are_p6(self):
        a = '<a href="{}">文</a>'
        self.plans(["P6"], {
            "active-empty": self.set_docs(2, ""), "held-empty": self.set_docs(4, ""),
            "not-started-todo": self.set_docs(0, DOCS_TODO), "unknown-text": self.set_docs(2, "あとで決める"),
            "page-not-listed": self.set_docs(2, a.format("roadmap.html")),
            "page-file-missing": self.set_docs(2, a.format("setup-guide.html")),
            "no-such-section": self.set_docs(2, a.format("guide.html#sec-none")),
            "other-anchor": self.set_docs(2, a.format("guide.html#keep")), "only-hash": self.set_docs(2, a.format("#")),
            "absolute": self.set_docs(2, a.format("/docs/guide.html")), "parent": self.set_docs(2, a.format("../guide.html")),
            "trailing-text": self.set_docs(2, LINK + " など"), "other-separator": self.set_docs(2, f"{LINK}、{LINK}"),
            "ends-with-dot": self.set_docs(2, LINK + "・"), "empty-text": self.set_docs(2, '<a href="guide.html"></a>'),
            "bold": self.set_docs(2, '<a href="guide.html"><b>x</b></a>'),
            "nested-code": self.set_docs(2, '<a href="guide.html"><code><code>x</code></code></a>'),
            "open-code": self.set_docs(2, '<a href="guide.html"><code>x</a>')})
        with self.subTest(case="long"):
            for text in ("<a" * 50000, '<a href="guide.html">' + "x・" * 50000, LINK + "・" + "<code>" * 20000):
                d = good_plan()
                self.set_docs(2, text)(d, d["sections"][1]["blocks"][0]["rows"], d["extra_tabs"])
                self.write(d)
                start = time.monotonic()
                self.assertEqual(self.check(), (1, ["P6"]))
                self.assertLess(time.monotonic() - start, 2)

    def test_K12_valid_docs_cells_pass(self):
        code = '<a href="guide.html#sec-keep">A・<code>b</code>・C</a>'
        self.plans([], {
            "section": self.set_docs(2, '<a href="guide.html#sec-keep">文</a>'), "two": self.set_docs(2, f"{LINK}・{code}"),
            "dot-in-text": self.set_docs(2, code), "no-docs-not-started": self.set_docs(0, NO_DOCS),
            "no-docs-active": self.set_docs(2, NO_DOCS)}, code=0)

    def test_K12b_listed_pages_are_the_seven_of_the_plan(self):
        self.assertEqual(sorted(self.mod.DOCS_PAGES), [
            "architecture-doc-kit", "article-html-kit", "design-philosophy", "docs-portal-kit", "guide", "setup-guide",
            "slide-creation-kit"])

    def test_K13_broken_linked_page_is_p6(self):
        for name, b in (("broken", b"{"), ("no-sections", b"{}"), ("array", b"[]"), ("sections-int", b'{"sections": [5]}'),
                        ("deep", b"[" * 100000)):
            with self.subTest(case=name):
                self.reset()
                self.path(GUIDE).write_bytes(b)
                self.both(1, ["P6"])

    def test_K14_todo_is_reported_and_fails_only_with_strict(self):
        d = good_plan()
        self.set_docs(2, DOCS_TODO)(d, d["sections"][1]["blocks"][0]["rows"], d["extra_tabs"])
        self.write(d)
        g = guide()
        g["sections"][0]["blocks"] = [b for b in g["sections"][0]["blocks"] if "CR-4" not in b["html"]]
        self.path(GUIDE).write_bytes(dump(g))
        self.both(0, [])
        self.assertRegex(self.out, r"(?m)^REPORT P7 .*1 件: CR-4$")
        self.assertIn("SUMMARY violations=0 reports=1", self.out)
        self.assertEqual(self.check("--strict")[0], 1)
        self.reset()
        self.assertEqual(self.check("--strict")[0], 0)

    def test_K15_staged_reads_the_index(self):
        good = self.path(ROADMAP).read_bytes()
        self.path(ROADMAP).write_bytes(b"{")
        self.assertEqual(self.check("--staged"), (0, []), self.err)
        self.assertEqual(self.check(), (1, ["P1"]))
        self.stage()
        self.path(ROADMAP).write_bytes(good)
        self.assertEqual(self.check("--staged"), (1, ["P1"]))
        self.assertEqual(self.check(), (0, []))

    def test_K16_filing_tool_output_passes(self):
        for name, call, reports in (("add", lambda: self.add(), 0), ("add-active", lambda: self.add(state="進行中"), 1),
                                    ("move", lambda: self.run_main("move", "CR-5", "--rank", "1"), 0)):
            with self.subTest(case=name):
                self.reset()
                self.assertEqual(call(), 0, self.err)
                self.both(0, [])
                self.assertIn(f"reports={reports}", self.out)

    def test_K17_tool_failures_exit_3_without_paths(self):
        def quiet():
            for s in (str(self.root), self.root.as_posix(), self.root.parent.name):
                self.assertNotIn(s, self.out + self.err)
        boom = PermissionError(13, "denied", str(self.root / ROADMAP))
        with self.subTest(case="permission"), mock.patch.object(self.mod, "read_bytes", side_effect=boom):
            self.assertEqual(self.check()[0], 3)
            quiet()
        with self.subTest(case="bug"), mock.patch.object(self.mod, "plan_errors", side_effect=RuntimeError(str(self.root))):
            self.assertEqual(self.check()[0], 3)
            self.assertIn("RuntimeError", self.err)
            quiet()
        with self.subTest(case="no-git"), mock.patch.object(self.mod.subprocess, "run", side_effect=FileNotFoundError(2, str(self.root))):
            self.assertEqual(self.check("--staged")[0], 3)
            quiet()
        late = subprocess.TimeoutExpired(["git", str(self.root)], 10)
        with self.subTest(case="git-timeout"), mock.patch.object(self.mod.subprocess, "run", side_effect=late):
            self.assertEqual(self.check("--staged")[0], 3)
            quiet()
        with self.subTest(case="not-a-repo"), mock.patch.dict(
                os.environ, GIT_CEILING_DIRECTORIES=str(self.root.parent)):
            (self.root / ".git").rename(self.root / "moved")
            self.assertEqual(self.check("--staged")[0], 3)
            self.assertIn("git ls-files が失敗した", self.err)
            quiet()

    def test_K18_unknown_option_is_2(self):
        self.assertEqual(self.run_main("check", "--rank", "1"), 2)

    def test_K19_unlinked_page_is_not_checked(self):
        self.path("docs/pages/setup-guide.json").write_bytes(b"{")
        self.both(0, [])

    def test_K20_output_is_bounded(self):
        d = good_plan()
        d["extra_tabs"][0]["sections"][0]["blocks"][2]["html"] = "あ\nい\r\t\x1b" + "う" * 1000  # 誤りの行に出る側
        self.write(d)
        self.assertEqual(self.check(), (1, ["P5"]))
        lines = [x for x in self.out.split("\n") if x.startswith("VIOLATION")]
        self.assertEqual(len(lines), 1)
        self.assertEqual(len(self.out.strip().split("\n")), 2, self.out)
        self.assertNotRegex(self.out, "[\r\t\x1b]")
        self.assertIn("う" * 40, self.out)
        self.assertNotIn("う" * 61, self.out)

    def test_K22_every_rule_bounds_its_values(self):
        long = "あ\n\x1b[31m\u2028" + "う" * 2000

        def first_row(d):
            return d["sections"][1]["blocks"][0]["rows"][0]
        cases = {
            "rank-cell": (["P2"], lambda d, g: first_row(d).__setitem__(0, long)),
            "name-cell": (["P2"], lambda d, g: first_row(d).__setitem__(1, long)),
            "ledger-rank": (["P2"], lambda d, g: next(f for f in g["findings"] if f.get("plan_rank")).update(plan_rank=long)),
            "same-ids": (["P1"], lambda d, g: g["findings"].extend({"id": long} for _ in range(2))),
            "tab-label": (["P4"], lambda d, g: d["extra_tabs"][0].update(label=long)),
            "state": (["P3"], lambda d, g: first_row(d).__setitem__(6, long)),
            "docs-cell": (["P6"], lambda d, g: first_row(d).__setitem__(7, long))}
        for name, (rules, change) in cases.items():
            with self.subTest(case=name):
                self.reset()
                d, g = good_plan(), json.loads(self.path(LEDGER).read_text(encoding="utf-8"))
                change(d, g)
                self.write(d)
                self.put(LEDGER, dump(g), commit=False)
                self.assertEqual(self.check(), (1, rules), self.out)
                lines = self.out.rstrip("\n").split("\n")
                self.assertLessEqual(max(map(len, lines)), 400)
                self.assertNotRegex(self.out, "[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029]")
                self.assertTrue(all(x.startswith(("VIOLATION P", "REPORT P7 ", "REPORT P8 ", "REPORT P9 ", "REPORT P10 ", "SUMMARY ")) for x in lines), lines)
        with self.subTest(case="blanks"):  # 改行の無い長い空白でも、hook の待ち時間を使い切らない
            self.reset()
            d = good_plan()
            first_row(d)[1] = " " * 60000 + "x"
            self.write(d)
            start = time.monotonic()
            self.assertEqual(self.check(), (1, ["P2"]))
            self.assertLess(time.monotonic() - start, 2)

    def test_K23_gitlink_does_not_shift_other_files(self):
        head = subprocess.run(["git", "-C", str(self.root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        # guide より先に読むページに置く。読み飛ばしを誤ると、guide の中身がずれて P6 が出る
        git(self.root, "update-index", "--add", "--cacheinfo", f"160000,{head},docs/pages/design-philosophy.json")
        self.assertEqual(self.check("--staged"), (0, []), self.out + self.err)
        git(self.root, "rm", "-q", "--cached", ROADMAP)
        git(self.root, "update-index", "--add", "--cacheinfo", f"160000,{head},{ROADMAP}")
        self.assertEqual(self.check("--staged"), (1, ["P1"]), self.out + self.err)
        self.assertIn(f"VIOLATION P1 {ROADMAP}: ", self.out)

    def test_K21_add_and_move_refuse_a_row_that_is_not_an_array(self):
        d = good_plan()
        d["sections"][1]["blocks"][0]["rows"][2] = 5
        self.put(ROADMAP, dump(d))
        self.assert_refused(3, self.add)
        self.assert_refused(3, lambda: self.run_main("move", "CR-5", "--rank", "1"))

    # ---- P11: 課題の関連・計画のパス・終えた課題の行（CR-186 の段 3）----
    def ledgers(self, want, change, name=None):
        """正しい台帳から 1 か所だけを変え、作業ツリーと index の両方を見る。want は出るはずの規則で、空なら通る。"""
        self.reset()
        d = ledger()
        change({f["id"]: f for f in d["findings"]})
        self.path(LEDGER).write_bytes(dump(d))
        self.both(1 if want else 0, want)
        if name:
            self.assertRegex(self.out, rf"(?m)^VIOLATION P11 {name}: ")

    def back(self):
        """最初の木に戻す。前の場面が途中で落ちても、次の場面に残らない。"""
        if not hasattr(self, "first"):
            self.first = git(self.root, "rev-parse", "HEAD").strip()
        git(self.root, "reset", "-q", "--hard", self.first)

    def stage_broken_ledger(self):
        """CR-3 の related だけが悪い台帳を、作業ツリーと index に置く。"""
        d = ledger()
        d["findings"][2]["related"] = ["CR-2"]
        self.path(LEDGER).parent.mkdir(parents=True, exist_ok=True)
        self.path(LEDGER).write_bytes(dump(d))
        self.stage()

    def head_ledger(self, body):
        """HEAD の台帳だけを body にする（None なら無くす）。"""
        self.back()
        if body is None:
            git(self.root, "rm", "-q", LEDGER)
        else:
            self.path(LEDGER).write_bytes(body)
            self.stage()
        git(self.root, "commit", "-q", "-m", "head")
        self.stage_broken_ledger()

    def add_by_hand(self, **over):
        """行と順位の正しい新しい課題 CR-10 を、台帳と順位表に手で足す。値が None の欄は消す。"""
        self.back()
        d, plan = ledger(), good_plan()
        d["findings"].append({k: v for k, v in dict(cr(10, 6), **over).items() if v is not None})
        plan["sections"][1]["blocks"][0]["rows"].append(row(6, "CR-10", "2"))
        self.path(LEDGER).write_bytes(dump(d))
        self.write(plan)
        self.stage()

    def test_Q01_valid_related_values_pass(self):
        for name, value in {
                "none": [], "one": [f"{LEDGER}#CR-2"], "finished": [f"{LEDGER}#CR-9"],
                "two": [f"{LEDGER}#CR-2", f"{LEDGER}#CR-4"], "md": ["issue/README.md"], "root-md": ["AGENTS.md"],
                "missing-md": ["docs/none.md"], "dot-dir-md": [".claude/x.md"], "dots-in-name": ["docs/a..b.md", "..x.md"],
                "other-json": ["issue/criteria/a.json#x"], "missing-json": ["docs/none.json#x"]}.items():
            with self.subTest(case=name):
                self.ledgers([], lambda f, v=value: f["CR-3"].update(related=v))

    def test_Q02_bad_related_of_an_existing_issue_is_p11(self):
        with self.subTest(case="missing"):
            self.ledgers(["P11"], lambda f: f["CR-3"].pop("related"), "CR-3")
        for name, value in {
                "null": None, "string": f"{LEDGER}#CR-2", "object": {}, "number-only": ["CR-2"], "no-path": ["#CR-2"],
                "int": [5], "ledger-only": [LEDGER], "empty-id": [f"{LEDGER}#"], "unknown": [f"{LEDGER}#CR-99"],
                "second-is-bad": [f"{LEDGER}#CR-2", "CR-2"], "empty": [""], "json-without-id": ["docs/none.json"],
                "json-empty-id": ["docs/none.json#"], "md-empty-id": ["AGENTS.md#"],
                # 台帳を別の書き方で指す値と、check-new が拒む書き方のパス
                "ledger-dot": [f"./{LEDGER}#CR-99"], "ledger-dot-known": [f"./{LEDGER}#CR-2"],
                "ledger-case": [f"{LEDGER.replace('_shared', '_Shared')}#CR-99"], "ledger-space": [f" {LEDGER}#CR-99"],
                "ledger-space-after": [f"{LEDGER} #CR-99"], "ledger-double-slash": [f"{LEDGER.replace('/', '//', 1)}#CR-99"],
                "ledger-inner-dots": [f"docs/../{LEDGER}#CR-99"], "backslash": [LEDGER.replace("/", "\\") + "#CR-99"],
                "root": [f"/{LEDGER}#CR-99"], "drive": [f"C:/repo/{LEDGER}#CR-99"], "url": [f"https://x/{LEDGER}#CR-99"],
                "home": ["~/x.md"], "parent": ["../x.md"], "backslash-md": ["docs\\x.md"]}.items():
            with self.subTest(case=name):
                self.ledgers(["P11"], lambda f, v=value: f["CR-3"].update(related=v), "CR-3")
                self.assertIn(f"{LEDGER}#CR-<番号>", self.out)
        with self.subTest(case="backlog"):
            self.ledgers(["P11"], lambda f: f["CR-5"].update(related=["CR-2"]), "CR-5")
        with self.subTest(case="no-row"):  # 順位表に行の無い課題。前からある課題にするため、HEAD にも入れる
            self.reset()
            d = ledger()
            d["findings"].append(dict(cr(10, None), related=["CR-2"], plan="x"))
            self.put(LEDGER, dump(d))
            self.both(1, ["P11"])
            self.assertEqual(len(re.findall(r"(?m)^VIOLATION P11 CR-10: ", self.out)), 2, self.out)

    def test_Q03_wrong_plan_is_p11(self):
        with self.subTest(case="missing"):
            self.ledgers(["P11"], lambda f: f["CR-3"].pop("plan"), "CR-3")
        for name, value in {"null": None, "empty": "", "other-file": "docs/roadmap.html", "int": 5}.items():
            with self.subTest(case=name):
                self.ledgers(["P11"], lambda f, v=value: f["CR-3"].update(plan=v), "CR-3")
                self.assertIn(ROADMAP, self.out)
        with self.subTest(case="backlog"):
            self.ledgers(["P11"], lambda f: f["CR-5"].update(plan="x"), "CR-5")

    def test_Q04_row_of_a_finished_issue_is_p11(self):
        for status in ("done", "false-positive", "obsolete"):
            with self.subTest(status=status):
                self.ledgers(["P11"], lambda f, s=status: f["CR-4"].update(status=s), "CR-4")
                self.assertIn("plan_rank", self.out)

    def test_Q05_finished_issues_need_no_plan_or_related(self):
        for status in ("done", "false-positive", "obsolete"):
            with self.subTest(status=status):
                self.ledgers([], lambda f, s=status: (f["CR-9"].pop("plan"), f["CR-9"].pop("related"), f["CR-9"].update(status=s)))

    def test_Q06_related_of_a_new_issue_is_left_to_check_new_until_committed(self):
        for name, value in {"number-only": ["CR-2"], "missing": None}.items():
            with self.subTest(case=name):
                self.add_by_hand(related=value)
                self.assertEqual(self.check("--staged"), (0, []), self.out)
                self.assertEqual(self.check(), (1, ["P11"]), self.out)
                git(self.root, "commit", "-q", "-m", "new")
                self.both(1, ["P11"])
                self.assertIn("VIOLATION P11 CR-10: ", self.out)

    def test_Q07_wrong_plan_of_a_new_issue_is_p11(self):
        self.add_by_hand(plan=None)
        self.both(1, ["P11"])
        self.assertIn("VIOLATION P11 CR-10: ", self.out)

    def test_Q08_related_to_a_deleted_issue_is_p11(self):
        d = ledger()
        d["findings"][2]["related"] = [f"{LEDGER}#CR-9"]
        self.put(LEDGER, dump(d))
        self.both(0, [])
        d["findings"] = [f for f in d["findings"] if f["id"] != "CR-9"]
        self.path(LEDGER).write_bytes(dump(d))
        self.both(1, ["P11"])
        self.assertIn("VIOLATION P11 CR-3: ", self.out)

    def test_Q09_each_problem_gets_its_own_line(self):
        self.ledgers(["P11"], lambda f: (f["CR-3"].update(plan="x", related=["CR-2", "CR-4"]), f["CR-4"].update(status="done")))
        self.assertEqual(len(re.findall(r"(?m)^VIOLATION P11 CR-3: ", self.out)), 2, self.out)
        self.assertEqual(len(re.findall(r"(?m)^VIOLATION P11 CR-4: ", self.out)), 1, self.out)
        self.assertIn("SUMMARY violations=3 ", self.out)

    def test_Q10_unusable_head_ledger_skips_related(self):
        def passes_only_staged():
            self.assertEqual(self.check("--staged"), (0, []), self.out + self.err)
            self.assertEqual(self.check(), (1, ["P11"]), self.out)
        for name, body in {"not-in-head": None, "cut": b"{", "array": b"[1]", "findings-is-int": b'{"findings": 5}',
                           "no-findings": b"{}", "not-utf8": dump(ledger()).replace("問題".encode("utf-8"), b"\xff\xfe")}.items():
            with self.subTest(case=name):
                self.head_ledger(body)
                passes_only_staged()
        with self.subTest(case="no-head"):
            self.stage_broken_ledger()
            git(self.root, "update-ref", "-d", "HEAD")
            passes_only_staged()

    def test_Q10b_head_ledger_layout_does_not_matter(self):
        odd = ledger()
        odd["findings"] += [5, {"x": 1}, {"id": 5}]
        for name, body in {"indent": json.dumps(ledger(), ensure_ascii=False, indent=1).encode("utf-8"),
                           "mixed-newlines": dump(ledger()).replace(b"\n", b"\r\n", 1), "odd-elements": dump(odd),
                           "bom": b"\xef\xbb\xbf" + dump(ledger())}.items():
            with self.subTest(case=name):
                self.head_ledger(body)
                self.assertEqual(self.check("--staged"), (1, ["P11"]), self.out + self.err)

    def test_Q11_values_are_bounded(self):
        long = "あ\n\x1b[31m\u2028" + "う" * 2000
        for key, value in (("related", [long]), ("plan", long)):
            with self.subTest(key=key):
                self.ledgers(["P11"], lambda f, k=key, v=value: f["CR-3"].update({k: v}), "CR-3")
                lines = self.out.rstrip("\n").split("\n")
                self.assertEqual(len(lines), 2, lines)
                self.assertLessEqual(max(map(len, lines)), 400)
                self.assertNotRegex(self.out, "[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029]")
                self.assertIn("う" * 40, self.out)
                self.assertNotIn("う" * 61, self.out)

    def test_Q12_a_row_without_an_issue_stays_p2(self):
        self.plans(["P2"], {"unknown": lambda d, r, t: r.append(row(6, "CR-99", "2"))}, names={"unknown": "CR-99"})

    def test_Q13_add_and_move_work_while_an_existing_issue_is_broken(self):
        self.stage_broken_ledger()
        git(self.root, "commit", "-q", "-m", "broken")
        self.assertEqual(self.add(), 0, self.err)
        self.back()
        self.assertEqual(self.run_main("move", "CR-5", "--rank", "1"), 0, self.err)

    def test_Q14_failing_head_read_exits_3(self):
        real, where = subprocess.run, str(self.root)

        def fail_head(result):
            def run(cmd, *args, **kw):
                if b"HEAD:" not in (kw.get("input") or b"") and not any("HEAD:" in str(c) for c in cmd):
                    return real(cmd, *args, **kw)
                if isinstance(result, Exception):
                    raise result
                return result
            return run
        for name, result in (("exit-1", subprocess.CompletedProcess(["git", where], 1, b"", where.encode("utf-8"))),
                             ("timeout", subprocess.TimeoutExpired(["git", where], 10))):
            with self.subTest(case=name), mock.patch.object(self.mod.subprocess, "run", side_effect=fail_head(result)):
                self.assertEqual(self.check("--staged"), (3, []), self.out)
                self.assertNotIn("SUMMARY", self.out)
                for s in (where, self.root.as_posix()):
                    self.assertNotIn(s, self.out + self.err)

    # ---- 課題の票を置かせない（CR-77 の段 C。課題の置き場は台帳だけ）----
    def stray(self, rel, body=b"x\n"):
        self.path(rel).parent.mkdir(parents=True, exist_ok=True)
        self.path(rel).write_bytes(body)

    def violations(self):
        return [x for x in self.out.splitlines() if x.startswith("VIOLATION ")]

    def strays(self, *names):
        """作業ツリーと index のどちらでも、P2 の行が names の順に 1 行ずつだけ出る。"""
        self.stage()
        for args in ((), ("--staged",)):
            self.assertEqual(self.check(*args), (1, ["P2"]), (args, self.out, self.err))
            self.assertEqual([x.split(": ")[0] for x in self.violations()], [f"VIOLATION P2 issue/{n}" for n in names], args)

    def ticket_cell(self):
        """順位表の 4 行目を票の名前にし、台帳の CR-6 の順位を外した木。"""
        d, g = good_plan(), ledger()
        d["sections"][1]["blocks"][0]["rows"][3][1] = "issue/anthropic-90"
        g["findings"][6]["plan_rank"] = None
        self.write(d)
        self.path(LEDGER).write_bytes(dump(g))

    def test_C01_a_ticket_path_in_related_is_refused(self):
        self.assert_refused(2, lambda: self.add(related=["issue/anthropic-90.md"]))
        self.assertIn("related", self.err)
        self.assertNotIn("anthropic", self.err)  # 断った書き方を、正しい形として案内しない

    def test_C02_a_ticket_cell_in_the_table_is_p2(self):
        self.ticket_cell()
        self.stage()
        for args in ((), ("--staged",)):
            self.assertEqual(self.check(*args), (1, ["P2"]), (args, self.out, self.err))
            self.assertEqual(self.violations(), ["VIOLATION P2 順位: 順位表の 4 行目の課題を読めない: issue/anthropic-90"], args)

    def test_C02b_add_and_move_refuse_a_ticket_cell(self):
        self.ticket_cell()
        for call in (self.add, lambda: self.run_main("move", "CR-5", "--rank", "1")):
            self.assert_refused(3, call)
            self.assertIn("順位表の 4 行目の課題を読めない: issue/anthropic-90", self.err)

    def test_C03_any_markdown_directly_under_issue_is_p2(self):
        head = "# 票\n長期計画: `docs/pages/roadmap.json`"
        for name, body in (("anthropic-90.md", f"{head}（完了。順位なし）\n".encode("utf-8")),
                           ("anthropic-91.md", f"{head}（通し順位 4）\n".encode("utf-8")),  # 中身は読まないので、写しの違いは出ない
                           ("new.md", b"x\n"), ("NEW.MD", b"x\n"), ("x.md", b"\xff\xfe")):
            with self.subTest(name=name):
                self.reset()
                self.stray(f"issue/{name}", body)
                self.strays(name)

    def test_C03b_each_stray_ticket_gets_its_own_line(self):
        for name in ("b.md", "a.md"):
            self.stray(f"issue/{name}")
        real = os.listdir
        with mock.patch.object(os, "listdir", lambda path=".": sorted(real(path), reverse=True)):  # 返る順番は決まっていない
            self.strays("a.md", "b.md")

    def test_C03c_index_and_working_tree_are_read_separately(self):
        self.stray("issue/new.md")
        self.assertEqual((self.check(), self.check("--staged")), ((1, ["P2"]), (0, [])))
        self.stage()
        self.path("issue/new.md").unlink()
        self.assertEqual((self.check(), self.check("--staged")), ((0, []), (1, ["P2"])))

    def test_C03d_a_directory_named_like_markdown_is_p2(self):
        self.stray("issue/d.md/x.txt")
        self.strays("d.md")

    def test_C03e_only_the_exact_readme_name_is_allowed(self):
        sha = git(self.root, "rev-parse", ":issue/README.md").strip()
        git(self.root, "rm", "-q", "--cached", "issue/README.md")
        git(self.root, "update-index", "--add", "--cacheinfo", f"100644,{sha},issue/readme.md")
        self.assertEqual(self.check("--staged"), (1, ["P2"]), self.out + self.err)
        self.assertIn("VIOLATION P2 issue/readme.md: ", self.out)
        self.path("issue/README.md").unlink()
        self.stray("issue/readme.md")
        self.assertEqual(self.check(), (1, ["P2"]), self.out + self.err)
        self.assertIn("VIOLATION P2 issue/readme.md: ", self.out)

    def test_C03f_a_gitlink_named_like_a_ticket_is_p2(self):
        head = git(self.root, "rev-parse", "HEAD").strip()
        git(self.root, "update-index", "--add", "--cacheinfo", f"160000,{head},issue/anthropic-000.md")
        self.assertEqual(self.check("--staged"), (1, ["P2"]), self.out + self.err)
        self.assertEqual([x.split(": ")[0] for x in self.violations()], ["VIOLATION P2 issue/anthropic-000.md"])

    def test_C03g_a_name_that_is_not_utf8_is_reported(self):
        """Linux の UTF-8 でない名前は、単独のサロゲートで届く。そのまま出すと、出力の UTF-8 への書き出しで落ちる。"""
        with mock.patch.object(os, "listdir", lambda path=".": ["README.md", "x\udc80.md"]):
            self.assertEqual(self.check(), (1, ["P2"]), self.err)
            self.assertRegex(self.out.encode("utf-8").decode("utf-8"), "VIOLATION P2 issue/x\ufffd+[.]md: ")
            self.assert_refused(3, self.add)
            self.assertRegex(self.err.encode("utf-8").decode("utf-8"), "issue/x\ufffd+[.]md")

    def test_C04_readme_and_subdirectories_are_allowed(self):
        for rel in ("issue/README.md", "issue/criteria/a.json", "issue/criteria/b.md"):
            self.assertTrue(self.path(rel).is_file(), rel)  # 足場にあることが、この試験の入力
        self.both(0, [])
        self.assertEqual(self.add(), 0, self.err)

    def test_C04c_names_not_ending_in_md_are_allowed(self):
        for name in ("new.txt", "new.md.bak", "newmd", "md"):
            self.stray(f"issue/{name}")
        self.both(0, [])
        self.assertEqual(self.add(), 0, self.err)

    def test_C04b_a_tree_without_issue_is_allowed(self):
        shutil.rmtree(self.root / "issue")
        for name in ("absent", "plain-file"):
            with self.subTest(case=name):
                if name == "plain-file":
                    self.path("issue").write_bytes(b"x\n")
                self.both(0, [])
                self.assertEqual(self.add(None, "--dry-run"), 0, self.err)
        self.assertEqual(self.add(), 0, self.err)

    def test_C05_add_and_move_refuse_while_a_ticket_exists(self):
        move = ("move", "CR-5", "--rank", "1")
        calls = {"add": self.add, "add-dry": lambda: self.add(None, "--dry-run"),
                 "move": lambda: self.run_main(*move), "move-dry": lambda: self.run_main(*move, "--dry-run")}
        self.stray("issue/new.md")
        for name in ("untracked", "committed"):  # 見るのは作業ツリーの名前
            if name == "committed":
                self.reset()
                self.stage()
                git(self.root, "commit", "-q", "-m", "t")
            for how, call in calls.items():
                with self.subTest(case=name, call=how):
                    self.reset()  # 前の呼び出しが誤って書いても、次の結果に残さない（追跡しない new.md は残る）
                    self.assert_refused(3, call)
                    self.assertIn("issue/new.md", self.err)

    def test_C05b_a_long_ticket_name_is_cut_in_every_output(self):
        self.stray("issue/" + "う" * 70 + ".md")
        self.assertEqual(self.check(), (1, ["P2"]))
        self.assertIn("issue/" + "う" * 40, self.out)
        self.assertNotIn("う" * 61, self.out)
        self.assert_refused(3, self.add)
        self.assertIn("issue/" + "う" * 40, self.err)
        self.assertNotIn("う" * 61, self.err)

    def test_C06_an_unreadable_ledger_or_plan_hides_stray_tickets(self):
        for rel in (LEDGER, ROADMAP):
            with self.subTest(rel=rel):
                self.reset()
                self.stray("issue/new.md")
                self.path(rel).write_bytes(b"{")
                self.both(1, ["P1"])

    def test_C07_a_ticket_name_cannot_be_moved(self):
        self.assert_refused(2, lambda: self.run_main("move", "anthropic-90"))
        self.assertIn("順位表に無い課題: anthropic-90", self.err)

    def test_C08_an_unreadable_issue_directory_stops_everything(self):
        real = os.listdir

        def denied(path="."):
            if Path(path).name == "issue":
                raise PermissionError(13, "Permission denied", str(path))
            return real(path)
        with mock.patch.object(os, "listdir", denied):
            for call in (lambda: self.run_main("check"), self.add, lambda: self.run_main("move", "CR-5", "--rank", "1")):
                self.assert_refused(3, call)
                self.assertIn("issue/ を読めない: PermissionError", self.err)
                for path in (str(self.root), self.root.as_posix(), repr(str(self.root))[1:-1]):
                    self.assertNotIn(path, self.out + self.err)
            self.assertEqual(self.check("--staged"), (0, []))  # index は作業ツリーの権限に関係しない

    # ---- 進み具合の欄（CR-187 の B5a）----
    def reports(self, want, **kw):
        """guide の節 keep の欄と順位表を変え、REPORT の行の全部を見る。"""
        with self.subTest(want=want):
            self.see(want, **kw)

    def see(self, want, blocks=None, plan=None, pages=None, code=0, rules=()):
        self.reset()
        g, d = guide(), good_plan()
        if blocks:
            blocks(g["sections"][0]["blocks"])
        if pages:
            pages(g)
        if plan:
            plan(d, d["sections"][1]["blocks"][0]["rows"], d["extra_tabs"])
        self.path(GUIDE).write_bytes(dump(g))
        self.write(d)
        self.both(code, list(rules))
        got = [x for x in self.out.splitlines() if x.startswith("REPORT ")]
        self.assertEqual(sorted(got), sorted(want))
        self.assertIn(f"reports={len(want)}", self.out)

    def swap(self, name, *new):
        """課題 name の欄を new に替える。"""
        def change(b):
            i = next(i for i, x in enumerate(b) if f"<code>{name}</code>" in x["html"])
            b[i:i + 1] = new
        return change

    def test_R01_matching_blocks_and_finished_issue_pass(self):
        self.reports([], blocks=lambda b: b.append(progress("CR-1", "終えた", "2025-12-31")))
        self.assertEqual(self.check("--strict")[0], 0)

    def test_R02_missing_and_twice(self):
        at = "guide#keep に進み具合の欄が"
        self.reports([f"REPORT P8 CR-4: {at}無い"], blocks=self.swap("CR-4"))
        self.reports([f"REPORT P8 CR-4: {at} 2 個ある"],
                     blocks=self.swap("CR-4", progress("CR-4", "進行中"), progress("CR-4", "保留", "x")))

    def test_R03_mismatch(self):
        shape = "欄の始めが「状態: …　日付: YYYY-MM-DD。」でない"
        for name, new, why in (
                ("CR-4", dict(progress("CR-4"), html=progress("CR-4")["html"].replace("状態: ", "状態 ")), shape),
                ("CR-4", dict(progress("CR-4"), html=progress("CR-4")["html"].split("　")[0]), shape),
                ("CR-4", progress("CR-4", "保留"), "欄の状態が順位表と違う: 保留"),
                ("CR-3", progress("CR-3", "終えた"), "欄の状態が順位表と違う: 終えた"),
                ("CR-3", progress("CR-3", "未着手", "2026-02-30"), "欄の日付が暦に無い: 2026-02-30"),
                ("CR-5", progress("CR-5", "保留", "2026-01-03"), "欄の日付がタブと違う: 2026-01-03"),
                ("CR-5", progress("CR-5", "進行中", "2026-01-03"), "欄の状態が順位表と違う: 進行中"),  # 出すのは先の 1 つだけ
                ("CR-5", progress("CR-5", "保留", "2026-02-30"), "欄の日付が暦に無い: 2026-02-30")):
            with self.subTest(why=why, name=name):
                self.reports([f"REPORT P8 {name}: {why}"], blocks=self.swap(name, new))

    def test_R04_link_without_section(self):
        bare = '<a href="guide.html">手引き</a>'
        self.reports(["REPORT P9 CR-4: 最初のリンクに #sec- が無い"], blocks=self.swap("CR-4"), plan=self.set_docs(2, bare))
        self.reports([], plan=self.set_docs(2, f"{LINK}・{bare}"))

    def test_R05_misplaced(self):
        away = "guide#{} の欄は、最初のリンクの節でない"

        def other_section(g):
            g["sections"].append({"id": "add", "heading": "h", "blocks": [progress("CR-4", "進行中")]})
        self.reports([f"REPORT P10 CR-4: {away.format('add')}"], pages=other_section)

        def moved(g):  # 欄が 2 つ目のリンクの節にだけある
            other_section(g)
            self.swap("CR-4")(g["sections"][0]["blocks"])
        self.reports(["REPORT P8 CR-4: guide#keep に進み具合の欄が無い", f"REPORT P10 CR-4: {away.format('add')}"],
                     pages=moved, plan=self.set_docs(2, f"{LINK}・{LINK.replace('keep', 'add')}"))
        stay = f"REPORT P10 {{}}: {away.format('keep')}"
        self.reports([stay.format("CR-3")], plan=self.set_docs(1, ""))
        self.reports([stay.format("CR-4")], plan=self.set_docs(2, NO_DOCS))
        self.reports([f"REPORT P7 {DOCS_TODO} 1 件: CR-4", stay.format("CR-4")], plan=self.set_docs(2, DOCS_TODO))
        self.reports(["REPORT P9 CR-4: 最初のリンクに #sec- が無い", stay.format("CR-4")],
                     plan=self.set_docs(2, '<a href="guide.html">手引き</a>'))
        with self.subTest(case="other-page"):
            self.reset()
            self.path("docs/pages/setup-guide.json").write_bytes(dump(
                {"id": "setup-guide", "sections": [{"id": "s1", "heading": "h", "blocks": [progress("CR-4", "進行中")]}]}))
            self.both(0, [])
            self.assertIn("REPORT P10 CR-4: setup-guide#s1 の欄は、最初のリンクの節でない\n", self.out)
            self.assertIn("reports=1", self.out)

    def test_R06_leftover(self):
        why = "REPORT P10 CR-1: 順位表に無い課題の欄が「終えた」でない: "
        self.reports([why + "進行中"], blocks=lambda b: b.append(progress("CR-1", "進行中")))
        cut = dict(progress("CR-1"), html=progress("CR-1")["html"].split("　")[0] + "おわり")
        self.reports([why + "おわり"], blocks=lambda b: b.append(cut))

    def test_R07_only_strict_counts_reports(self):
        self.reports(["REPORT P8 CR-4: guide#keep に進み具合の欄が無い"], blocks=self.swap("CR-4"))
        for args in ((), ("--staged",)):
            self.assertEqual(self.check(*args)[0], 0)
            self.assertEqual(self.check("--strict", *args)[0], 1)

    def test_R08_unreadable_pages_and_shapes(self):
        with self.subTest(case="broken"):
            self.reset()
            self.path(GUIDE).write_bytes(b"{")
            self.both(1, ["P6"])
            self.assertNotIn("REPORT", self.out)
        with self.subTest(case="no-section"):
            self.reports([], plan=self.set_docs(2, LINK.replace("keep", "none")), code=1, rules=["P6"])

        def odd(g):
            g["sections"][0]["blocks"] += [5, {"type": "note"}, {"type": "note", "html": 5}, progress("CR-1", "進行中", type="p")]
            g["sections"] += [{"id": "s1"}, {"id": "s2", "blocks": 5}]
            g["extra_tabs"] = [{"id": "t", "label": "t", "sections": [{"id": "s3", "blocks": [progress("CR-1", "進行中")]}]}]
        with self.subTest(case="odd"):
            self.reports([], pages=odd)

    def test_R09_values_are_bounded(self):
        long = "あ\n\x1b[31m\u2028" + "う" * 2000
        cut = "あ [31m " + "う" * 52  # 始めの 60 字。続く制御文字は 1 つの空白になる
        for want, name, block in (
                (f"REPORT P10 {cut}: 順位表に無い課題の欄が「終えた」でない: 進行中", None, progress(long, "進行中")),
                (f"REPORT P10 CR-1: 順位表に無い課題の欄が「終えた」でない: {cut}", None, progress("CR-1", long)),
                (f"REPORT P8 CR-4: 欄の状態が順位表と違う: {cut}", "CR-4", progress("CR-4", long)),
                (f"REPORT P8 CR-3: 欄の日付が暦に無い: {cut}", "CR-3", progress("CR-3", "未着手", long))):
            with self.subTest(want=want[:30]):
                self.reset()
                g = guide()
                (self.swap(name, block) if name else lambda b: b.append(block))(g["sections"][0]["blocks"])
                self.path(GUIDE).write_bytes(dump(g))
                self.assertEqual(self.check()[0], 0)
                self.assertEqual(self.out.rstrip("\n").split("\n"), [want, "SUMMARY violations=0 reports=1"])

    def test_R10_unread_row_does_not_call_its_block_a_leftover(self):
        def broken(d, rows, tabs):
            rows[2] = 5
        self.reports([], plan=broken, code=1, rules=["P2"])

    def test_R11_both_scripts_share_the_pattern(self):
        hook = SCRIPT.parents[3] / "hooks" / "doc_hygiene.py"
        spec = importlib.util.spec_from_file_location("doc_hygiene_for_r11", hook)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        self.assertEqual(m.PROGRESS_RE.pattern, self.mod.PROGRESS_RE.pattern)
        self.assertEqual(m.PROGRESS_RE.flags, self.mod.PROGRESS_RE.flags)


if __name__ == "__main__":
    unittest.main()
