"""local_diff.py の試験（台帳の CR-203）。

期待の行は、行の単位と状態の表の決めから手で書いた物で、実装の出力を写していない。パスも名前もすべて一時ディレクトリの架空の物。
main() には必ず root を渡し、この端末の本物の設定（.claude/local-targets.json）を読まない・書かない。
実行: python .claude/hooks/test_local_diff.py
"""
import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import local_diff as ld  # noqa: E402

SK = ".claude/skills/"
SH = SK + "_shared/"
CONF = ".claude/local-diff.json"
PROV = SK + "agent-harness-bootstrap/provenance.json"
SELECTION = ".claude/harness-selection.json"
GIT_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def tree(files):
    return {p: ld.digest(t if isinstance(t, bytes) else t.encode("utf-8")) for p, t in files.items()}


def git(cwd, *args):
    return subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=str(cwd), env=GIT_ENV, check=True,
                          capture_output=True).stdout.decode("utf-8")


class PureCase(unittest.TestCase):
    """compare() だけを見る。git は使わない。"""

    def setUp(self):
        self.conf = {}

    def rows(self, own, target):
        return ld.compare(tree(own), tree(target), ({}, {}), self.conf, frozenset())

    def left(self, own, target):
        """既定の list に出る行の ID。"""
        return [r.id for r in self.rows(own, target) if ld.is_left(r)]

    def changed(self, own, target):
        return [r.id for r in self.rows(own, target) if r.changed]

    def decide(self, own, target, states):
        """states は {行の ID: 状態}。"""
        rows = {r.id: r for r in self.rows(own, target)}
        for row, state in states.items():
            self.assertIn(row, rows)
            ref = "CR-1" if state in ("入れる", "未定") else None
            self.conf.setdefault("decisions", {})[row] = ld.decision(rows[row], state, "理由", ref, "2026-12-24T00:00:00Z")

    def test_01_改行だけ違うfileは出ず_1字違うfileは1行で出る(self):
        own = {SK + "alpha/a.md": b"x\r\ny\r\n", SK + "alpha/b.md": "abc"}
        target = {SK + "alpha/a.md": b"x\ny\n", SK + "alpha/b.md": "abd"}
        self.assertEqual(self.left(own, target), [f"both:{SK}alpha/b.md"])

    def test_02_相手に無いskillはフォルダで1行_両側にあるskillの片方だけのfileはfileで1行(self):
        own = {SK + "alpha/SKILL.md": "a", SK + "alpha/ref/b.md": "b", SK + "beta/SKILL.md": "c"}
        target = {SK + "beta/SKILL.md": "c", SK + "beta/x.md": "d"}
        self.assertEqual(self.left(own, target), [f"own:{SK}alpha/", f"target:{SK}beta/x.md"])

    def test_03_hookとエージェントの定義と_shared直下と_claude直下のJSONも行になる(self):
        files = {".claude/hooks/h.sh": "a", ".claude/agents/g.md": "b", SH + "s.json": "c", ".claude/m.json": "d",
                 "docs/z.md": "e", ".claude/a.local.json": "f"}
        self.assertEqual(self.left({p: t for p, t in files.items() if ld.in_scope(p)}, {}),
                         ["own:.claude/agents/g.md", "own:.claude/hooks/h.sh", "own:.claude/m.json", f"own:{SH}s.json"])

    def test_04_対象だけの決まりを入れないと決めた後に足された決まりは出る(self):
        own, target = {"AGENTS.md": "a"}, {"AGENTS.md": "a", ".claude/rules/a.md": "x"}
        self.decide(own, target, {"target:.claude/rules/a.md": "入れない"})
        target[".claude/rules/b.md"] = "y"
        self.assertEqual(self.left(own, target), ["target:.claude/rules/b.md"])

    def test_05_sharedの片方だけのフォルダは1行で_入れないの後はfileが増えた時だけ戻る(self):
        own = {SH + "p/1.json": "a", SH + "p/2.json": "b", SH + "q/1.json": "a", SH + "q/2.json": "b"}
        self.assertEqual(self.left(own, {}), [f"own:{SH}p/", f"own:{SH}q/"])
        self.decide(own, {}, {f"own:{SH}p/": "入れない", f"own:{SH}q/": "入れない"})
        self.assertEqual(self.left(own, {}), [])
        own[SH + "p/1.json"] = "直した"
        own[SH + "q/3.json"] = "c"
        self.assertEqual(self.left(own, {}), [f"own:{SH}q/"])
        self.assertEqual(self.changed(own, {}), [f"own:{SH}q/"])

    def test_07_入れるの行は中身がそろうまで出続け_合わせて変えたに書き直すと消える(self):
        p = [SK + f"alpha/{n}.md" for n in "abc"]
        own, target = {x: "1" for x in p}, {x: "2" for x in p}
        self.decide(own, target, {f"both:{x}": "入れる" for x in p})
        self.assertEqual(self.left(own, target), [f"both:{x}" for x in p])
        target[p[0]] = "1"
        self.decide(own, target, {f"both:{p[1]}": "合わせて変えた"})
        self.assertEqual(self.left(own, target), [f"both:{p[2]}"])

    def test_08_未定の行は出続け_入れないの行は消える(self):
        own, target = {"AGENTS.md": "1", "CLAUDE.md": "1"}, {"AGENTS.md": "2", "CLAUDE.md": "2"}
        self.decide(own, target, {"both:AGENTS.md": "未定", "both:CLAUDE.md": "入れない"})
        self.assertEqual(self.left(own, target), ["both:AGENTS.md"])

    def test_09_両側にある行の合わせて変えたと入れないは_片側が変わると戻る(self):
        p = [f".claude/hooks/{n}.sh" for n in "abcd"]
        own, target = {x: "1" for x in p}, {x: "2" for x in p}
        self.decide(own, target, {f"both:{p[0]}": "合わせて変えた", f"both:{p[1]}": "合わせて変えた",
                                  f"both:{p[2]}": "入れない", f"both:{p[3]}": "入れない"})
        target[p[0]] = target[p[2]] = "3"
        self.assertEqual(self.left(own, target), [f"both:{p[0]}", f"both:{p[2]}"])
        self.assertEqual(self.changed(own, target), [f"both:{p[0]}", f"both:{p[2]}"])

    def test_10_片方だけのskillの入れないは_中身を直しても戻らない(self):
        own = {SK + "alpha/SKILL.md": "1", SK + "gamma/SKILL.md": "1"}
        self.decide(own, {}, {f"own:{SK}alpha/": "入れない"})
        own[SK + "alpha/SKILL.md"] = "2"
        self.assertEqual(self.left(own, {}), [f"own:{SK}gamma/"])

    def test_13_比べない一覧のfileは出ない(self):
        self.conf = {"ignore": [{"row": "both:CLAUDE.md", "reason": "repo ごとに決める"}]}
        own, target = {"AGENTS.md": "1", "CLAUDE.md": "1"}, {"AGENTS.md": "2", "CLAUDE.md": "2"}
        self.assertEqual(self.left(own, target), ["both:AGENTS.md"])
        self.assertEqual([r.id for r in self.rows(own, target) if r.state == "比べない一覧"], ["both:CLAUDE.md"])

    def test_14_組にした決まりは番号が違っても1行_組の無い決まりは片方だけの行_retiredは出ない(self):
        def knowhow(*items):
            return json.dumps({"entries": [{"id": i, "statement": s, "status": st} for i, s, st in items]}).encode()
        self.conf = {"pairs": [{"own": "KH-0001", "target": "KH-0009", "reason": "同じ決まり"}]}
        own = ld.rules_of(knowhow(("KH-0001", "文", "reflected"), ("KH-0002", "別", "reflected"),
                                  ("KH-0003", "古", "retired")))
        target = ld.rules_of(knowhow(("KH-0009", "文を読み替えた", "reflected")))
        self.assertEqual([r.id for r in ld.compare(own, target, ({}, {}), self.conf, frozenset())],
                         ["both:KH-0001", "own:KH-0002"])

    def test_15_組にした名前の違うfileは1行になる(self):
        own = {SK + "alpha/a.json": "1", "AGENTS.md": "1"}
        target = {".claude/hooks/b.json": "2", "AGENTS.md": "1"}
        self.conf = {"pairs": [{"own": SK + "alpha/a.json", "target": ".claude/hooks/b.json", "reason": "写し"}]}
        self.assertEqual(self.left(own, target), [f"both:{SK}alpha/a.json"])


    def test_26_同じ番号で文も同じ決まりは組を書かなくても出ず_文が違えば片方だけの行になる(self):
        own, target = {"KH-0001": "同じ", "KH-0002": "こちら"}, {"KH-0001": "同じ", "KH-0002": "対象"}
        self.assertEqual(self.left(own, target), ["own:KH-0002", "target:KH-0002"])


def _force(func, path, _exc):
    os.chmod(path, stat.S_IWRITE)
    func(path)


class RepoCase(unittest.TestCase):
    """一時の repo と main() で見る。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="local-diff-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), onerror=_force)
        self.own = self.tmp / "own"

    def save(self, repo, files, remove=()):
        """files を書き、remove を消して、1 つの版として残す。"""
        repo.mkdir(exist_ok=True)
        if not (repo / ".git").exists():
            git(repo, "init", "-q")
        for p in remove:
            (repo / p).unlink()
        for p, text in files.items():
            (repo / p).parent.mkdir(parents=True, exist_ok=True)
            (repo / p).write_bytes(text.encode("utf-8"))
        git(repo, "add", "-A", ".")
        git(repo, "commit", "-q", "-m", "c")

    def setup_repos(self, own, **targets):
        """own と対象の repo を作り、local-targets.json に対象を並べた順で書く。"""
        self.save(self.own, {".gitignore": ".claude/local-diff.json\n.claude/local-targets.json\n", **own})
        for name, files in targets.items():
            self.save(self.tmp / name, {"README.md": "r", **files})
        self.write_targets(*targets)

    def write_targets(self, *names):
        f = self.own / ".claude/local-targets.json"
        f.parent.mkdir(exist_ok=True)
        targets = [{"path": str(self.tmp / n), "roles": ["audit"]} for n in names]
        f.write_text(json.dumps({"schema": "local-targets/v1", "private_terms": [], "targets": targets}), encoding="utf-8")

    def write_conf(self, name, **entry):
        conf = {"schema": "local-diff/v1", "targets": {ld.lt.norm_key(str(self.tmp / name)): entry}}
        (self.own / CONF).write_text(json.dumps(conf), encoding="utf-8")

    def run_main(self, *args, root=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = ld.main([str(a) for a in args], root=root or self.own)
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue(), err.getvalue()

    def ids(self, out):
        """出力の行にある行の ID。"""
        return [w for line in out.splitlines() for w in line.split("\t") if w.startswith(("both:", "own:", "target:"))]

    def test_06_根拠の列は_こちらの過去の版と対象の過去の版とどちらでもないを分ける(self):
        a, b, c = (SK + f"alpha/{n}.md" for n in "abc")
        self.setup_repos({a: "1", b: "1", c: "p"}, alpha={a: "1", b: "1", c: "r"})
        self.save(self.own, {a: "2", c: "q"})
        self.save(self.tmp / "alpha", {b: "2", c: "s"})
        _, out, _ = self.run_main("list")
        found = {i: line for line in out.splitlines() for i in self.ids(line)}
        self.assertEqual(sorted(found), [f"both:{a}", f"both:{b}", f"both:{c}"])
        self.assertIn("こちらの過去の版と同じ", found[f"both:{a}"])
        self.assertIn("対象の過去の版と同じ", found[f"both:{b}"])
        self.assertIn("どちらでもない", found[f"both:{c}"])

    def selection_repos(self, target=None):
        """要素 off は非選択、on は選択、new と newskill は記録に行が無い。group は skill 2 つのうち beta だけを選んだ。"""
        h = ".claude/hooks/"
        prov = json.dumps({"elements": [
            {"id": "off", "files": [h + "off.sh", h + "shared.sh"]}, {"id": "on", "files": [h + "on.sh", h + "shared.sh"]},
            {"id": "new", "files": [h + "new.sh"]}, {"id": "group", "skills": ["beta", "gamma"]},
            {"id": "newskill", "skills": ["delta"]}]})
        sel = json.dumps({"selections": {"off": {"selected": False}, "on": {"selected": True},
                                         "group": {"selected": True, "skills": ["beta"]}}})
        self.setup_repos({PROV: prov, SELECTION: sel, h + "off.sh": "1", h + "on.sh": "1", h + "shared.sh": "1",
                          h + "new.sh": "1", SK + "beta/SKILL.md": "1", SK + "gamma/SKILL.md": "1", SK + "delta/SKILL.md": "1"},
                         alpha={PROV: prov, SELECTION: sel, **(target or {})})

    def test_11_非選択の要素は決めなくても出ず_選んだ要素と共有のfileは出る_記録が無ければ全部出る(self):
        self.selection_repos()
        h, sk = "own:.claude/hooks/", "own:" + SK
        _, out, _ = self.run_main("list")
        # new と delta（選択の記録に行の無い要素の物）は、誰も決めていないので出る
        self.assertEqual(self.ids(out), [h + "new.sh", h + "on.sh", h + "shared.sh", sk + "beta/", sk + "delta/"])
        self.assertIn("記録で決定済み 2", out)
        self.save(self.tmp / "alpha", {}, remove=[SELECTION])
        _, out, _ = self.run_main("list")
        self.assertEqual(self.ids(out), ["own:" + SELECTION, h + "new.sh", h + "off.sh", h + "on.sh", h + "shared.sh",
                                         sk + "beta/", sk + "delta/", sk + "gamma/"])
        self.assertIn("記録で決定済み 0", out)

    def test_12_非選択なのに対象に実体があり_中身が違えば出る(self):
        self.selection_repos({".claude/hooks/off.sh": "2"})
        _, out, _ = self.run_main("list")
        self.assertIn("both:.claude/hooks/off.sh", self.ids(out))

    def test_16_gitが無視するフォルダの対象は比べないと1行出し_終了コードを変えない(self):
        self.setup_repos({"AGENTS.md": "1"}, alpha={"AGENTS.md": "1", ".gitignore": "inner/\n"})
        (self.tmp / "alpha/inner").mkdir()
        self.write_targets("alpha", "alpha/inner")
        rc, out, _ = self.run_main("list")
        self.assertEqual(len([line for line in out.splitlines() if line.startswith("比べない:")]), 1)
        self.assertEqual(rc, 0)

    def test_17_比べられない対象があれば3で終わり_ほかの対象の行は出し_残り0と書かない(self):
        self.setup_repos({"AGENTS.md": "1", PROV: '{"elements": []}'}, beta={"AGENTS.md": "2"},
                         tracked={"sub/a.md": "1"}, selection={"AGENTS.md": "1", SELECTION: "{"}, pairs={"AGENTS.md": "1"})
        pairs = [{"own": "AGENTS.md", "target": "docs/none.md", "reason": "写し"}]
        for bad, why, entry in (("missing", "フォルダが無い", {}), ("tracked/sub", "ルートでない", {}),
                                ("selection", "harness-selection.json", {}), ("pairs", "docs/none.md", {"pairs": pairs})):
            with self.subTest(bad):
                self.write_targets(bad, "beta")
                self.write_conf(bad, **entry)
                before = (self.own / CONF).read_bytes()
                rc, out, err = self.run_main("list")
                self.assertIn("both:AGENTS.md", self.ids(out))
                self.assertIn("比べられない:", err)
                self.assertIn(why, err)
                self.assertNotIn("残り 0", out)
                self.assertEqual(rc, 3)
                # 比べられない対象には decide も 3 で終わり、何も書かない
                rc, _, err = self.run_main("decide", "--target", self.tmp / bad, "--row", "both:AGENTS.md",
                                           "--as", "入れない", "--reason", "理由")
                self.assertEqual(rc, 3)
                self.assertIn(why, err)
                self.assertEqual((self.own / CONF).read_bytes(), before)

    def test_18_gitの失敗と時間切れは3で終わり_残り0と書かない(self):
        self.setup_repos({"AGENTS.md": "1"}, alpha={"AGENTS.md": "2"})
        real = subprocess.run

        def fail(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 128, b"", b"")

        def slow_log(cmd, **kw):
            if "log" in cmd:
                raise subprocess.TimeoutExpired(cmd, kw["timeout"])
            return real(cmd, **kw)

        for fake, why in ((fail, "失敗"), (slow_log, "60 秒で終わらない")):
            with self.subTest(why), mock.patch.object(ld.subprocess, "run", fake):
                rc, out, err = self.run_main("list")
                self.assertEqual(rc, 3)
                self.assertIn(why, err)
                self.assertNotIn("残り 0", out)

    def test_19_残る行の有無で終了コードが1と0に分かれ_先頭は必ず貼らないの1行になる(self):
        self.setup_repos({"AGENTS.md": "1"}, alpha={"AGENTS.md": "2"})
        rc, out, _ = self.run_main("list")
        first = out.splitlines()[:1]
        self.assertEqual((rc, "残り 0" in out), (1, False))
        self.save(self.tmp / "alpha", {"AGENTS.md": "1"})
        rc, out, _ = self.run_main("list")
        self.assertEqual((rc, "残り 0" in out), (0, True))
        self.assertEqual(out.splitlines()[:1], first)
        self.assertIn("貼らない", first[0])

    def test_20_設定が無いか決めのfileが壊れている時は2で終わり_fileを書き換えない(self):
        self.setup_repos({"AGENTS.md": "1"}, alpha={"AGENTS.md": "2"})
        decide = ("decide", "--target", self.tmp / "alpha", "--row", "both:AGENTS.md", "--as", "入れない", "--reason", "理由")
        key = ld.lt.norm_key(str(self.tmp / "alpha"))
        bad = {"as": "たぶん", "reason": "r", "ref": None, "own_hash": None, "target_hash": None, "at": "2026-12-24T00:00:00Z"}
        for text in ("{", json.dumps({"schema": "local-diff/v9", "targets": {}}),
                     json.dumps({"schema": "local-diff/v1", "targets": {key: {"decisions": {"both:AGENTS.md": bad}}}})):
            (self.own / CONF).write_text(text, encoding="utf-8")
            before = (self.own / CONF).read_bytes()
            for args in (("list",), decide):
                with self.subTest(text[:40], cmd=args[0]):
                    rc, _, err = self.run_main(*args)
                    self.assertEqual(rc, 2)
                    self.assertIn("local-diff.json", err)
                    self.assertEqual((self.own / CONF).read_bytes(), before)
        (self.own / CONF).unlink()
        (self.own / ".claude/local-targets.json").unlink()
        for args in (("list",), decide):
            with self.subTest("設定が無い", cmd=args[0]):
                rc, _, err = self.run_main(*args)
                self.assertEqual(rc, 2)
                self.assertIn("local-targets.json", err)
                self.assertFalse((self.own / CONF).exists())

    def test_21_誤ったdecideは2で終わり_何も書かない(self):
        self.setup_repos({"AGENTS.md": "1", ".claude/hooks/a.sh": "1"}, alpha={"AGENTS.md": "2"})
        both, own = "both:AGENTS.md", "own:.claude/hooks/a.sh"
        for row, state, reason in (("both:none.md", "入れない", "理由"), (both, "入れる", "理由"), (both, "未定", "理由"),
                                   (both, "入れない", " "), (own, "合わせて変えた", "理由")):
            with self.subTest(row=row, state=state):
                rc, _, _ = self.run_main("decide", "--target", self.tmp / "alpha", "--row", both, "--row", row,
                                         "--as", state, "--reason", reason)
                self.assertEqual(rc, 2)
                self.assertFalse((self.own / CONF).exists())

    def test_22_別の作業ツリーから決めてもmainの側にだけ書き_どのrepoのstatusも空のまま(self):
        self.setup_repos({"AGENTS.md": "1"}, alpha={"AGENTS.md": "2"})
        wt = self.tmp / "wt"
        git(self.own, "worktree", "add", "-q", "--detach", str(wt))
        self.assertEqual(self.run_main("list", root=wt)[0], 1)
        rc, _, err = self.run_main("decide", "--target", self.tmp / "alpha", "--row", "both:AGENTS.md", "--as", "入れない",
                                   "--reason", "理由", root=wt)
        self.assertEqual((rc, err), (0, ""))
        conf = json.loads((self.own / CONF).read_text(encoding="utf-8"))
        self.assertEqual([list(e["decisions"]) for e in conf["targets"].values()], [["both:AGENTS.md"]])
        self.assertFalse((wt / CONF).exists())
        for repo in (self.own, wt, self.tmp / "alpha"):
            self.assertEqual(git(repo, "status", "--porcelain"), "")
        self.assertEqual(self.run_main("list", root=wt)[0], 0)

    def test_23_targetを付けると_その対象の行だけを出し_終了コードもその対象だけで決まる(self):
        self.setup_repos({"AGENTS.md": "1"}, alpha={"AGENTS.md": "2"}, beta={"AGENTS.md": "1"})
        rc, out, _ = self.run_main("list", "--target", self.tmp / "alpha")
        self.assertEqual((rc, self.ids(out)), (1, ["both:AGENTS.md"]))
        rc, out, _ = self.run_main("list", "--target", self.tmp / "beta")
        self.assertEqual((rc, self.ids(out)), (0, []))

    def test_24_理由の中の改行は替わり_1件が1行のまま出る(self):
        self.setup_repos({"AGENTS.md": "1"}, alpha={"AGENTS.md": "2"})
        self.write_conf("alpha", decisions={"both:AGENTS.md": {
            "as": "入れる", "reason": "一行目\n二行目", "ref": "CR-1", "own_hash": None, "target_hash": None,
            "at": "2026-12-24T00:00:00Z"}})
        _, out, _ = self.run_main("list")
        lines = [line for line in out.splitlines() if "both:AGENTS.md" in line or "二行目" in line]
        self.assertEqual(len(lines), 1)
        self.assertIn("一行目\\u000a二行目", lines[0])

    def test_25_日本語のfile名は_出力を別のプロセスへ渡しても化けない(self):
        self.setup_repos({".claude/hooks/あ.md": "1"}, alpha={})
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import local_diff; "
                "sys.exit(local_diff.main(['list'], root=sys.argv[2]))")
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
        # -S: site-packages の .pth を読まない（読むと起動が重い端末がある。CR-235）
        p = subprocess.run([sys.executable, "-S", "-c", code, str(HERE), str(self.own)], capture_output=True, env=env)
        self.assertIn("own:.claude/hooks/あ.md".encode("utf-8"), p.stdout)

    def decide(self, row, state="入れない", *extra, name="alpha"):
        rows = [a for r in ([row] if isinstance(row, str) else row) for a in ("--row", r)]
        return self.run_main("decide", "--target", self.tmp / name, *rows, "--as", state, "--reason", "理由", *extra)

    def decisions(self, name="alpha"):
        conf = json.loads((self.own / CONF).read_text(encoding="utf-8"))
        return conf["targets"][ld.lt.norm_key(str(self.tmp / name))]["decisions"]

    def test_27_決めのfileの形の誤りは2で終わり_場所を出し_書き換えない(self):
        self.setup_repos({"AGENTS.md": "1"}, alpha={"AGENTS.md": "2"})
        key = ld.lt.norm_key(str(self.tmp / "alpha"))
        pair = {"own": "a", "target": "b", "reason": "写し"}
        for name, k, entry, where in (
                ("正しい形でないキー", key + "/", {}, key), ("知らない欄", key, {"pair": []}, "pairs・ignore・decisions"),
                ("理由の無い組", key, {"pairs": [{**pair, "reason": ""}]}, "pairs[0]"),
                ("パスと決まりの組", key, {"pairs": [{**pair, "own": "KH-0001"}]}, "pairs[0]"),
                ("重なった組", key, {"pairs": [pair, {**pair, "own": "c"}]}, "同じ target"),
                ("both でない ignore", key, {"ignore": [{"row": "own:a", "reason": "r"}]}, "ignore[0]")):
            with self.subTest(name):
                (self.own / CONF).write_text(json.dumps({"schema": "local-diff/v1", "targets": {k: entry}}), encoding="utf-8")
                before = (self.own / CONF).read_bytes()
                rc, _, err = self.run_main("list")
                self.assertEqual(rc, 2)
                self.assertIn(where, err)
                self.assertEqual(self.decide("both:AGENTS.md")[0], 2)
                self.assertEqual((self.own / CONF).read_bytes(), before)

    def test_28_decideは_その対象で行の無くなった決めだけを消し_listは書かない(self):
        self.setup_repos({"AGENTS.md": "1", "CLAUDE.md": "1"}, alpha={"AGENTS.md": "2", "CLAUDE.md": "2"},
                         beta={"AGENTS.md": "2", "CLAUDE.md": "2"})
        for name in ("alpha", "beta"):
            self.assertEqual(self.decide("both:AGENTS.md", name=name)[0], 0)
            self.save(self.tmp / name, {"AGENTS.md": "1"})
        before = (self.own / CONF).read_bytes()
        self.run_main("list")
        self.assertEqual((self.own / CONF).read_bytes(), before)
        self.assertEqual(self.decide("both:CLAUDE.md")[0], 0)
        self.assertEqual(list(self.decisions("alpha")), ["both:CLAUDE.md"])
        self.assertEqual(list(self.decisions("beta")), ["both:AGENTS.md"])

    def test_29_入れるは課題を付けて書け_同じ行を重ねて書いても1行と数え_listに理由と課題が出る(self):
        self.setup_repos({"AGENTS.md": "1"}, alpha={"AGENTS.md": "2"})
        rc, out, _ = self.decide(["both:AGENTS.md", "both:AGENTS.md"], "入れる", "--ref", "CR-1")
        self.assertEqual(rc, 0)
        self.assertIn("1 行を「入れる」と書いた", out)
        d = self.decisions()["both:AGENTS.md"]
        self.assertEqual((d["as"], d["reason"], d["ref"]), ("入れる", "理由", "CR-1"))
        rc, out, _ = self.run_main("list")
        self.assertEqual(rc, 1)
        self.assertIn("入れる\tboth:AGENTS.md\tどちらでもない\t理由（CR-1）", out)

    def test_30_このリポジトリ専用の台帳は_こちらの側から除く(self):
        self.setup_repos({**{p: "1" for p in ld.NOT_PORTABLE}, SH + "other.json": "1"}, alpha={})
        _, out, _ = self.run_main("list")
        self.assertEqual(self.ids(out), [f"own:{SH}other.json"])

    def test_31_決められない行と対象へのdecideは2で終わり_何も書かない(self):
        self.selection_repos({"CLAUDE.md": "2", ".gitignore": "inner/\n"})
        self.save(self.own, {"CLAUDE.md": "1"})
        (self.tmp / "alpha/inner").mkdir()
        self.write_targets("alpha", "alpha/inner")
        self.write_conf("alpha", ignore=[{"row": "both:CLAUDE.md", "reason": "repo ごとに決める"}])
        before = (self.own / CONF).read_bytes()
        for row, name, why in (("own:.claude/hooks/off.sh", "alpha", "記録で決定済み"), ("both:CLAUDE.md", "alpha", "比べない一覧"),
                               ("both:CLAUDE.md", "alpha/inner", "git の管理の外"), ("both:CLAUDE.md", "gamma", "対象に当たらない")):
            with self.subTest(why):
                rc, _, err = self.decide(row, name=name)
                self.assertEqual(rc, 2)
                self.assertIn(why, err)
                self.assertEqual((self.own / CONF).read_bytes(), before)
        self.assertEqual(self.run_main("list", "--target", self.tmp / "gamma")[0], 2)

    def test_32_対象のHEADの中身が読めない形なら3で終わり_理由を出す(self):
        rule = {"id": "KH-0001", "statement": "文", "status": "reflected"}
        self.setup_repos({"AGENTS.md": "1", PROV: '{"elements": []}'},
                         broken={".claude/knowhow.json": "{"},
                         twice={".claude/knowhow.json": json.dumps({"entries": [rule, rule]})},
                         shape={SELECTION: json.dumps({"selections": {"on": {}}})}, module={})
        sub = git(self.tmp / "module", "rev-parse", "HEAD").strip()
        git(self.tmp / "module", "update-index", "--add", "--cacheinfo", f"160000,{sub},.claude/hooks/sub")
        git(self.tmp / "module", "commit", "-q", "-m", "c")
        for name, why in (("broken", "knowhow.json の JSON が読めない"), ("twice", "knowhow.json の形が違う"),
                          ("shape", "harness-selection.json"), ("module", "submodule")):
            with self.subTest(name):
                rc, out, err = self.run_main("list", "--target", self.tmp / name)
                self.assertEqual(rc, 3)
                self.assertIn(why, err)
                self.assertNotIn("残り 0", out)

    def test_33_比べる範囲の外の組にも根拠の列が付く(self):
        own, target = SK + "alpha/a.py", "tools/a.py"
        self.setup_repos({own: "1"}, alpha={target: "1"})
        self.save(self.own, {own: "2"})
        self.write_conf("alpha", pairs=[{"own": own, "target": target, "reason": "写し"}])
        self.assertIn(f"both:{own}\tこちらの過去の版と同じ", self.run_main("list")[1])
        self.save(self.own, {own: "1"})
        self.save(self.tmp / "alpha", {target: "3"})
        self.assertIn(f"both:{own}\t対象の過去の版と同じ", self.run_main("list")[1])

    def test_34_file名の制御文字は替わり_1件が1行のまま出る(self):
        self.setup_repos({}, alpha={"a": "1"})
        blob = git(self.tmp / "alpha", "rev-parse", "HEAD:a").strip()
        loose = ("-c", "core.protectNTFS=false")  # Windows の git が index に入れるのを断る名前なので、この 2 回だけ緩める
        git(self.tmp / "alpha", *loose, "update-index", "--add", "--cacheinfo", f"100644,{blob},.claude/hooks/x\n残り 0\x1b.sh")
        git(self.tmp / "alpha", *loose, "commit", "-q", "-m", "c")
        _, out, _ = self.run_main("list")
        self.assertIn("target:.claude/hooks/x\\u000a残り 0\\u001b.sh\t", out)
        self.assertNotIn("\x1b", out)

    def test_35_想定外の例外は3で終わり_残り0と書かない(self):
        self.setup_repos({"AGENTS.md": "1"}, alpha={"AGENTS.md": "2"})
        with mock.patch.object(ld, "compare", side_effect=RuntimeError("x")):
            rc, out, err = self.run_main("list")
        self.assertEqual(rc, 3)
        self.assertIn("想定外の誤り（RuntimeError）", err)
        self.assertNotIn("残り 0", out)

    def test_36_まだある他の行の決めは_続けて決めても_比べる間に書かれても残る(self):
        rows = ["both:AGENTS.md", "both:CLAUDE.md"]
        files = {"AGENTS.md": "1", "CLAUDE.md": "1"}
        self.setup_repos(files, alpha={p: "2" for p in files})
        for row in rows:
            self.assertEqual(self.decide(row)[0], 0)
        self.assertEqual(sorted(self.decisions()), rows)
        written = self.decisions()
        (self.own / CONF).unlink()
        real = ld.rows_of

        def slow(*args):
            res = real(*args)
            self.write_conf("alpha", decisions={rows[1]: written[rows[1]]})  # 比べる間に、別の session が書いた
            return res

        with mock.patch.object(ld, "rows_of", slow):
            self.assertEqual(self.decide(rows[0])[0], 0)
        self.assertEqual(sorted(self.decisions()), rows)


if __name__ == "__main__":
    unittest.main()
