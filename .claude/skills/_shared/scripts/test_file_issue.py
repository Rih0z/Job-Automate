"""file_issue.py の試験（設計: CR-190 の計画 rev.5 の M2 と 5 節の F01〜F18）。

一時ディレクトリに、作り物の小さな台帳・順位表・票を置いて git の repo にし、main() を同じプロセスで呼ぶ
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
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent / "file_issue.py"
LEDGER = ".claude/skills/_shared/compliance-status.json"
ROADMAP = "docs/pages/roadmap.json"
TICKET = "issue/anthropic-02.md"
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
    cell = name if name.startswith("issue/") else f"<code>{name}</code>"
    return [str(rank), cell, f"内容{name}", "<code>P2</code>", stage, "<code>docs</code>", "未着手", "", "", ""]


def ledger():
    """順位 1・2 は利用者の依頼、3 は違う、4 は票、5 は利用者の依頼。CR-9 は終えた課題で、番号が最大。"""
    return {"schema": "compliance-status/v1", "findings": [
        cr(1, None, REQ, "done"), cr(2, 1, REQ), cr(3, 2, REQ), cr(4, 3), cr(5, 5, REQ, "backlog"),
        cr(9, None, None, "done", finding="終えた問題")]}


def roadmap():
    rows = [row(1, "CR-2", "1"), row(2, "CR-3", "1"), row(3, "CR-4", "1"),
            row(4, "issue/anthropic-02", "2"), row(5, "CR-5", "2")]
    return {"id": "roadmap", "sections": [
        {"id": "s3", "heading": "工程", "blocks": [{"type": "table", "columns": ["工程", "目的"], "rows": [["1", "x"]]}]},
        {"id": "s4", "heading": "順位表", "blocks": [{"type": "table", "columns": [
            "順位", "課題", "内容", "優先度", "工程", "担当", "状態", "正本の docs", "先にやる課題", "関係"],
            "rows": rows}]},
        {"id": "s6", "heading": "この計画の更新", "blocks": [{"type": "p", "html": "残る文"}]}],
        "extra_tabs": [copy.deepcopy(OLD_TAB)], "glossary": [{"term": "x", "def": "残る語"}]}


ENTRY = {"finding": "新しい問題", "content": "<code>x.py</code> を直す", "owner": "<code>docs</code>",
         "acceptance": ["試験が通る"], "related": [LEDGER + "#CR-2", TICKET], "requests": REQ}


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
                          (TICKET, "# 票\r\n\r\n優先度 P1\r\n長期計画: `docs/pages/roadmap.json`（通し順位 4）\r\n本文\r\n"
                           .encode("utf-8")),
                          ("issue/anthropic-01.md", "# 終えた票\n長期計画: `docs/pages/roadmap.json`（完了。順位なし）\n"
                           .encode("utf-8")), ("other.txt", b"x\n")):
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
        dst.parent.mkdir(parents=True)
        shutil.copyfile(SCRIPT, dst)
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
        """台帳の順位と票の順位。"""
        r = {c["id"]: c["plan_rank"] for c in self.data(LEDGER)["findings"]}
        t = self.path(TICKET).read_text(encoding="utf-8")
        r["issue/anthropic-02"] = int(t.split("（通し順位 ")[1].split("）")[0])
        return r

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
        self.assert_order("CR-2", "CR-3", "CR-10", "CR-4", "issue/anthropic-02", "CR-5")

    def test_F01b_default_rank_is_first_when_the_top_is_not_a_user_request(self):
        d = ledger()
        d["findings"][1]["requests"] = []
        self.put(LEDGER, dump(d))
        self.assertEqual(self.add(), 0, self.err)
        self.assertEqual(self.order()[0], "CR-10")

    def test_F01c_a_ticket_at_the_top_ends_the_run(self):
        self.assertEqual(self.run_main("move", "anthropic-02", "--rank", "1"), 0, self.err)
        git(self.root, "commit", "-q", "-am", "t")
        self.assertEqual(self.add(), 0, self.err)
        self.assertEqual(self.order()[:2], ["CR-10", "issue/anthropic-02"])

    def test_F01d_default_rank_is_last_when_everything_is_a_user_request(self):
        d, m = ledger(), roadmap()
        d["findings"][3]["requests"] = REQ
        d["findings"][4]["plan_rank"] = 4
        rows = m["sections"][1]["blocks"][0]["rows"]
        del rows[3]
        rows[3][0] = "4"
        self.path(TICKET).write_bytes("# 票\n長期計画: `docs/pages/roadmap.json`（完了。順位なし）\n".encode("utf-8"))
        self.path(LEDGER).write_bytes(dump(d))
        self.put(ROADMAP, dump(m, crlf=True))
        self.assertEqual(self.add(), 0, self.err)
        self.assertEqual(self.order(), ["CR-2", "CR-3", "CR-4", "CR-5", "CR-10"])

    def test_F02_insertion_shifts_every_copy_and_keeps_the_rest(self):
        before = self.files()
        self.assertEqual(self.add(None, "--rank", "2"), 0, self.err)
        self.assert_order("CR-2", "CR-10", "CR-3", "CR-4", "issue/anthropic-02", "CR-5")
        want = ledger()  # 順位と追加分のほかは、どのファイルも 1 字も変わらない
        for f in want["findings"]:
            f["plan_rank"] = {"CR-2": 1, "CR-3": 3, "CR-4": 4, "CR-5": 6}.get(f["id"])
        want["findings"].append(self.finding("CR-10"))
        self.assertEqual(self.data(LEDGER), want)
        plan = roadmap()
        rows = plan["sections"][1]["blocks"][0]["rows"]
        rows.insert(1, self.rows()[1])
        for i, r in enumerate(rows, 1):
            r[0] = str(i)
        self.assertEqual(self.data(ROADMAP), plan)
        after = self.files()
        self.assertEqual(after[TICKET], before[TICKET].replace("通し順位 4".encode(), "通し順位 5".encode()))
        for rel in (LEDGER, ROADMAP, TICKET):
            before.pop(rel), after.pop(rel)
        self.assertEqual(after, before)  # 終えた票・関係の無いファイル・一時ファイル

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
        for rel in (ROADMAP, TICKET):
            b = self.path(rel).read_bytes()
            self.assertEqual(b.count(b"\n"), b.count(b"\r\n"), rel)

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
        self.assert_order("CR-2", "CR-3", "CR-5", "CR-4", "issue/anthropic-02")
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
        self.assert_order("CR-3", "CR-4", "issue/anthropic-02", "CR-5", "CR-2")
        self.assertEqual(self.rows()[4][4], "2")

    def test_F13d_move_accepts_a_ticket(self):
        self.assertEqual(self.run_main("move", "anthropic-02"), 0, self.err)
        self.assert_order("CR-2", "CR-3", "issue/anthropic-02", "CR-4", "CR-5")

    def test_F14b_move_to_the_top_copies_the_stage_of_the_next_row(self):
        self.assertEqual(self.run_main("move", "CR-5", "--rank", "1"), 0, self.err)
        self.assert_order("CR-5", "CR-2", "CR-3", "CR-4", "issue/anthropic-02")
        self.assertEqual([r[4] for r in self.rows()], ["1", "1", "1", "1", "2"])

    def test_F13e_move_refuses_unknown_or_unranked_issues_and_bad_ranks(self):
        for target in ("CR-9", "CR-77", "anthropic-01", "anthropic-99", "x"):
            self.assert_refused(2, lambda: self.run_main("move", target), target)
        for rank in ("0", "6"):
            self.assert_refused(2, lambda: self.run_main("move", "CR-2", "--rank", rank), rank)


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
            "票の順位が違う": (TICKET, "長期計画: `docs/pages/roadmap.json`（通し順位 3）\n".encode("utf-8")),
            "票が完了": (TICKET, "長期計画: `docs/pages/roadmap.json`（完了。順位なし）\n".encode("utf-8")),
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
        # 順位を持つ票が表に無い
        self.put("issue/anthropic-01.md", "長期計画: `docs/pages/roadmap.json`（通し順位 6）\n".encode("utf-8"))
        self.assert_refused(3, self.add, "票だけにある")

    def test_F09_a_file_changed_after_reading_is_not_overwritten(self):
        real = self.mod.read_bytes
        for rel in (LEDGER, ROADMAP, TICKET):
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
        self.assert_order("CR-2", "CR-3", "CR-10", "CR-4", "issue/anthropic-02", "CR-5")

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
        # 書く順は 台帳 → 順位表 → 票。順位表の置き換えに失敗し続ける間に、ほかの書き手が書く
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
        for rel in (LEDGER, ROADMAP, TICKET):
            git(self.root, "checkout", "-q", "--", ".")
            self.put(rel, self.path(rel).read_bytes().replace("問題4".encode(), "問題四".encode())
                     .replace("内容CR-4".encode(), "内容四".encode()).replace("本文".encode(), "本文 2".encode()),
                     commit=False)
            self.assert_refused(4, self.add, rel)
        # 最後の周で票に未 commit の変更が残っている。順位が変わらない票なら止まらない
        changed = self.path(TICKET).read_bytes()
        self.assertEqual(self.add(None, "--rank", "5"), 0, self.err)
        self.assertEqual(self.path(TICKET).read_bytes(), changed)

    def test_F11d_missing_git_is_refused(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.root)}):
            self.assert_refused(4, self.add)
            self.assertEqual(self.add(None, "--dry-run"), 0, self.err)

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
        self.assertEqual(self.add(None, "--dry-run"), 0, self.err)

    def test_F15_works_without_utf8_environment(self):
        self.entry_path.write_bytes(dump(ENTRY))
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
        r = subprocess.run([sys.executable, str(self.copied_script(self.root.parent / "decoy")), "add",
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
        r = subprocess.run([sys.executable, str(self.copied_script(self.root)), "add", str(self.entry_path)],
                           capture_output=True, cwd=self.entry_path.parent)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.order()[2], "CR-10")
        out = r.stdout.decode("utf-8")
        for needle in ("CR-10", "3 位", "build_portal.py render docs/site.json",
                       "build_portal.py verify docs/site.json", "commit"):
            self.assertIn(needle, out)


if __name__ == "__main__":
    unittest.main()
