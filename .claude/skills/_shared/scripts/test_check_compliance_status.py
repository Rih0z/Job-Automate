"""check_compliance_status.py の単体テスト。

一時ディレクトリに最小の cache（anthropic-best-practices.json 相当）/ status（compliance-status.json 相当）/
evidence 用の実在ファイルを作り、スクリプトを subprocess で実行して終了コードと出力を検証する。
C11 だけは本リポジトリの実データで走らせる（受け入れ）。
実行: python .claude/skills/_shared/scripts/test_check_compliance_status.py
検査は標準ライブラリだけを使うので、子の python は -S（site の読み込みを省く）で起動して速くする。
"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "check_compliance_status.py")
REPO = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))

# 呼び出し元の git の場所（hook から起動した時など）を引き継ぐと、一時の場所でなくそちらの index を触る
GIT_FREE_ENV = {k: v for k, v in os.environ.items()
                if k.upper() not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "PYTHONUTF8")}

BASE_CACHE = {
    "schema": "anthropic-best-practices/v1",
    "sources": {"best-practices": {"url": "https://example.invalid/bp", "fetched": "2026-09-25"}},
    "principles": [
        {"id": "a.one", "category": "a", "source": "best-practices", "section": "S", "statement": "s",
         "quote": "q", "check": "c", "verified": True, "used_by": ["x"]},
        {"id": "a.two", "category": "a", "source": "best-practices", "section": "S", "statement": "s",
         "quote": "q", "check": "c", "verified": True, "used_by": ["x"]},
        {"id": "a.three", "category": "a", "source": "best-practices", "section": "S", "statement": "s",
         "quote": "q", "check": "c", "verified": True, "used_by": ["x"]},
        {"id": "a.four", "category": "a", "source": "best-practices", "section": "S", "statement": "s",
         "quote": "q", "check": "c", "verified": True, "used_by": ["x"]},
    ],
}
BASE_STATUS = {
    "schema": "compliance-status/v1",
    "principles": {
        "a.one": {"status": "adopted", "evidence": ["ev.md"], "cr": None, "note": ""},
        "a.two": {"status": "backlog", "evidence": [], "cr": "CR-01", "note": ""},
        "a.three": {"status": "not-applicable", "evidence": [], "cr": None, "note": "reason"},
        "a.four": {"status": "partial", "evidence": ["ev.md"], "cr": "CR-01", "note": ""},
    },
    "findings": [
        {"id": "CR-01", "date": "2026-09-25", "finding": "f", "principles": ["a.two"],
         "severity": "Low", "status": "open", "note": ""},
    ],
    "audit_log": [],
}


class CheckComplianceStatusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        with open(os.path.join(self.root, "ev.md"), "w", encoding="utf-8") as f:
            f.write("x\n")
        # V9 は git の追跡ファイルを読むので、検査の root を git のリポジトリにする
        subprocess.run(["git", "init", "-q", self.root], check=True, env=GIT_FREE_ENV)
        self.cache = copy.deepcopy(BASE_CACHE)
        self.status = copy.deepcopy(BASE_STATUS)

    def tearDown(self):
        self.tmp.cleanup()

    def run_check(self, cache=None, status=None, root=None, **extra_env):
        cp = os.path.join(self.root, "cache.json")
        sp = os.path.join(self.root, "status.json")
        with open(cp, "w", encoding="utf-8") as f:
            json.dump(self.cache if cache is None else cache, f)
        with open(sp, "w", encoding="utf-8") as f:
            json.dump(self.status if status is None else status, f)
        env = dict(GIT_FREE_ENV, PYTHONUTF8="1", **extra_env)
        return subprocess.run([sys.executable, "-S", SCRIPT, "--cache", cp, "--status", sp, "--root", root or self.root],
                              capture_output=True, text=True, encoding="utf-8", env=env)

    def assertViolation(self, r, code, needle):
        """違反コード（V1〜V6）と、違反の対象（id・値・パス）の両方が出力に含まれることを確かめる。"""
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 1, out)
        self.assertIn(code, out)
        self.assertIn(needle, out)

    def test_c1_valid_minimal(self):
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_c2_cache_id_missing_in_status(self):
        del self.status["principles"]["a.one"]
        self.assertViolation(self.run_check(), "V1", "a.one")

    def test_c3_status_only_id(self):
        self.status["principles"]["ghost.id"] = {"status": "adopted", "evidence": [], "cr": None, "note": ""}
        self.assertViolation(self.run_check(), "V1", "ghost.id")

    def test_c4_status_enum(self):
        self.status["principles"]["a.one"]["status"] = "maybe"
        self.assertViolation(self.run_check(), "V2", "maybe")

    def test_c5_evidence_missing(self):
        self.status["principles"]["a.one"]["evidence"] = ["nope/missing.md"]
        self.assertViolation(self.run_check(), "V3", "nope/missing.md")

    def test_c6_backlog_without_cr(self):
        self.status["principles"]["a.two"]["cr"] = None
        self.assertViolation(self.run_check(), "V4", "a.two")

    def test_c7_cr_not_in_findings(self):
        self.status["principles"]["a.two"]["cr"] = "CR-99"
        self.assertViolation(self.run_check(), "V4", "CR-99")

    def test_c7b_cr_cannot_point_to_an_issue_file(self):
        """cr は台帳の課題だけを指せる。issue/ の下のファイルは、在っても指せない（CR-77）。"""
        os.makedirs(os.path.join(self.root, "issue", "sub"))
        for rel in ("issue/x-01.md", "issue/sub/y.md", "issue/x.json"):
            with open(os.path.join(self.root, *rel.split("/")), "w", encoding="utf-8") as f:
                f.write("x\n")
        for bad in ("issue/x-01.md", "issue/none.md", "issue/sub/y.md", "issue/../ev.md", "ev.md", "issue/x.json",
                    "issue\\x-01.md", "./issue/x-01.md", self.root.replace("\\", "/") + "/issue/x-01.md"):
            with self.subTest(cr=bad):
                self.status["principles"]["a.two"]["cr"] = bad
                r = self.run_check()
                self.assertViolation(r, "V4", "a.two")
                self.assertNotIn("票", r.stdout + r.stderr)

    def test_c8_duplicate_finding_id(self):
        self.status["findings"].append(copy.deepcopy(self.status["findings"][0]))
        self.assertViolation(self.run_check(), "V5", "CR-01")

    def test_c9_principle_missing_key(self):
        del self.cache["principles"][0]["quote"]
        self.assertViolation(self.run_check(), "V6", "quote")

    def test_c10_unknown_source(self):
        self.cache["principles"][0]["source"] = "nowhere"
        self.assertViolation(self.run_check(), "V6", "nowhere")

    def test_c10b_finding_enum(self):
        self.status["findings"][0]["severity"] = "Critical!"
        self.assertViolation(self.run_check(), "V5", "Critical!")
        self.status["findings"][0]["severity"] = "Low"
        self.status["findings"][0]["status"] = "whatever"
        self.assertViolation(self.run_check(), "V5", "whatever")

    def test_c10c_partial_without_cr(self):
        self.status["principles"]["a.four"]["cr"] = None
        self.assertViolation(self.run_check(), "V4", "a.four")

    def test_c12_duplicate_principle_id(self):
        self.cache["principles"].append(dict(self.cache["principles"][0]))
        self.assertViolation(self.run_check(), "V6", "a.one")

    def test_c13_absolute_evidence_path(self):
        abs_path = os.path.join(self.root, "ev.md")
        self.status["principles"]["a.one"]["evidence"] = [abs_path]
        self.assertViolation(self.run_check(), "V3", "ev.md")

    def test_c14_requests_and_related_valid(self):
        self.status["findings"][0]["requests"] = [{"at": "2026-11-11T12:00:00-08:00", "text": "利用者の要望"}]
        self.status["findings"][0]["related"] = ["CR-02"]
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.status["findings"][0]["related"] = []
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.status["findings"][0]["related"] = "CR-02"
        self.assertViolation(self.run_check(), "V7", "CR-01")  # 対の確認: 形が違えば違反

    def test_c15_requests_malformed(self):
        for bad in ("text", [{"at": "2026-11-11"}], [{"text": "x"}], [{"at": 1, "text": "x"}], ["x"]):
            self.status["findings"][0]["requests"] = bad
            self.assertViolation(self.run_check(), "V7", "CR-01")

    def test_c16_related_malformed(self):
        for bad in ("CR-02", [1], [{"id": "CR-02"}]):
            self.status["findings"][0]["related"] = bad
            self.assertViolation(self.run_check(), "V7", "CR-01")

    # ---------- V8（棚卸しの欄。計画 2026-11-12-issue-triage.md r3 の C17〜C23b） ----------

    def add_cr02(self, **kw):
        f = {"id": "CR-02", "date": "2026-09-25", "finding": "g", "principles": [],
             "severity": "Low", "status": "obsolete", "note": "", "resolution": "前提が変わった"}
        f.update(kw)
        self.status["findings"].append(f)
        return f

    def assertNoViolation(self, r):
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_c17_priority_enum(self):
        self.status["findings"][0]["priority"] = "P1"
        self.assertNoViolation(self.run_check())
        self.status["findings"][0]["priority"] = "P9"
        self.assertViolation(self.run_check(), "V8", "CR-01")

    def test_c18_reviewed_format(self):
        self.status["findings"][0]["reviewed"] = "2026-11-12"
        self.assertNoViolation(self.run_check())
        for bad in ("2026/11/12", "2026-13-01"):
            self.status["findings"][0]["reviewed"] = bad
            self.assertViolation(self.run_check(), "V8", "CR-01")

    def test_c19_premise_shape(self):
        for good in ([{"path": "ev.md"}], [{"path": "~/x.md", "contains": "a"}]):
            self.status["findings"][0]["premise"] = good
            self.assertNoViolation(self.run_check())
        abs_path = os.path.join(self.root, "ev.md")
        for bad in ("ev.md", [{"contains": "a"}], [{"path": ""}], [{"path": "ev.md", "contains": 1}],
                    [{"path": abs_path}], [{"path": "../x.md"}], ["ev.md"]):
            self.status["findings"][0]["premise"] = bad
            self.assertViolation(self.run_check(), "V8", "CR-01")

    def test_c20_obsolete_requires_resolution(self):
        f = self.add_cr02()
        self.assertNoViolation(self.run_check())
        del f["resolution"]
        self.assertViolation(self.run_check(), "V8", "CR-02")
        f["resolution"] = ""
        self.assertViolation(self.run_check(), "V8", "CR-02")

    def test_c21_superseded_by(self):
        f = self.add_cr02(superseded_by="CR-01")
        self.assertNoViolation(self.run_check())
        for bad in ("CR-99", "CR-02"):
            f["superseded_by"] = bad
            self.assertViolation(self.run_check(), "V8", "CR-02")
        f["superseded_by"] = "CR-01"
        self.status["findings"][0]["superseded_by"] = "CR-02"  # CR-01 は open（obsolete でない）
        self.assertViolation(self.run_check(), "V8", "CR-01")

    def test_c22_principle_cr_pointing_to_obsolete(self):
        self.status["findings"][0]["status"] = "obsolete"
        self.status["findings"][0]["resolution"] = "r"
        self.assertViolation(self.run_check(), "V8", "a.two")  # backlog の principle
        self.status["findings"][0]["status"] = "open"
        self.add_cr02()
        self.status["principles"]["a.one"]["cr"] = "CR-02"
        self.assertViolation(self.run_check(), "V8", "a.one")  # adopted の principle

    def test_c23_enums_match_constants(self):
        self.status["enums"] = {"finding_status": ["open", "backlog", "done", "false-positive", "obsolete"],
                                "finding_priority": ["P1", "P2", "P3"]}
        self.assertNoViolation(self.run_check())
        self.status["enums"]["finding_status"] = ["open", "backlog", "done", "false-positive"]
        self.assertViolation(self.run_check(), "V8", "finding_status")
        self.status["enums"]["finding_status"] = ["open", "backlog", "done", "false-positive", "obsolete"]
        self.status["enums"]["finding_priority"] = ["P1", "P2"]
        self.assertViolation(self.run_check(), "V8", "finding_priority")

    def test_c23b_missing_enums_is_not_compared(self):
        self.status.pop("enums", None)
        self.assertNoViolation(self.run_check())
        self.status["enums"] = {"finding_status": ["open", "backlog", "done", "false-positive", "obsolete"]}
        self.assertNoViolation(self.run_check())

    # 計画 2026-11-12-issue-bp-alignment.md r2 の A4・A5・m3
    def assertNoCrash(self, r):
        self.assertNotIn("Traceback", r.stdout + r.stderr)

    def test_c24_finding_not_object_is_violation(self):
        self.status["findings"].append("x")
        r = self.run_check()
        self.assertNoCrash(r)
        self.assertViolation(r, "V5", "findings[1]")

    def test_c25_principle_value_not_object_is_violation(self):
        self.status["principles"]["a.one"] = "adopted"
        r = self.run_check()
        self.assertNoCrash(r)
        self.assertViolation(r, "V2", "a.one")

    def test_c26_unhashable_values_are_violations(self):
        self.status["findings"][0]["severity"] = ["Low"]
        r = self.run_check()
        self.assertNoCrash(r)
        self.assertViolation(r, "V5", "CR-01")
        self.status["findings"][0]["severity"] = "Low"
        self.status["findings"][0]["priority"] = ["P1"]
        r = self.run_check()
        self.assertNoCrash(r)
        self.assertViolation(r, "V8", "CR-01")

    def test_c26b_finding_id_not_string_is_violation(self):
        self.status["findings"].append({"id": ["CR-02"], "date": "2026-09-25", "finding": "f",
                                        "severity": "Low", "status": "open", "note": ""})
        r = self.run_check()
        self.assertNoCrash(r)
        self.assertViolation(r, "V5", "id")

    def test_c26c_top_level_not_object_exits_2(self):
        r = self.run_check(status=[])
        self.assertNoCrash(r)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("object", r.stdout + r.stderr)

    def test_c26d_cache_principle_not_object_is_violation(self):
        self.cache["principles"].append("x")
        r = self.run_check()
        self.assertNoCrash(r)
        self.assertViolation(r, "V6", "principles[4]")

    def test_c26e_enum_list_with_unhashable_is_violation(self):
        self.status["enums"] = {"finding_status": [["open"]]}
        r = self.run_check()
        self.assertNoCrash(r)
        self.assertViolation(r, "V8", "finding_status")

    def test_c29_container_and_id_types_are_violations(self):
        cache = copy.deepcopy(self.cache)
        cache["principles"][0]["id"] = ["a.one"]
        r = self.run_check(cache=cache)
        self.assertNoCrash(r)
        self.assertViolation(r, "V6", "principles[0]")
        st = copy.deepcopy(self.status)
        st["findings"] = 3
        r = self.run_check(status=st)
        self.assertNoCrash(r)
        self.assertViolation(r, "V5", "findings")
        cache = copy.deepcopy(self.cache)
        cache["principles"] = 3
        r = self.run_check(cache=cache)
        self.assertNoCrash(r)
        self.assertViolation(r, "V6", "principles")
        st = copy.deepcopy(self.status)
        st["principles"]["a.one"]["evidence"] = 3
        r = self.run_check(status=st)
        self.assertNoCrash(r)
        self.assertViolation(r, "V3", "a.one")

    def test_c27_premise_home_path_with_dotdot_is_violation(self):
        self.status["findings"][0]["premise"] = [{"path": "~/../x.md"}]
        self.assertViolation(self.run_check(), "V8", "CR-01")

    def test_c28_bom_status_is_read(self):
        sp = os.path.join(self.root, "status_bom.json")
        cp = os.path.join(self.root, "cache_bom.json")
        with open(sp, "wb") as f:
            f.write(b"\xef\xbb\xbf" + json.dumps(self.status).encode("utf-8"))
        with open(cp, "wb") as f:
            f.write(b"\xef\xbb\xbf" + json.dumps(self.cache).encode("utf-8"))
        env = dict(GIT_FREE_ENV, PYTHONUTF8="1")
        r = subprocess.run([sys.executable, "-S", SCRIPT, "--cache", cp, "--status", sp, "--root", self.root],
                           capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    # --- V9: 公式原則の件数を文章に固定した行 ---

    def tracked(self, path, text):
        full = os.path.join(self.root, *path.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(text)
        subprocess.run(["git", "-C", self.root, "add", "--", path], check=True, capture_output=True,
                       env=GIT_FREE_ENV)

    # 2026-11-11 の直し（12e9e1a）の前に実際にあった 3 行から取った形と、件数が先に来る形
    FIXED_COUNT_LINES = (
        "> `.claude/skills/_shared/anthropic-best-practices.json`（公式原則。2026-09-25 時点 85 件）を SoT とする。",
        "取得日つきのデータ [anthropic-best-practices.json](../.claude/skills/_shared/anthropic-best-practices.json)（34原則）として保持",
        "データは [anthropic-best-practices.json](../x/anthropic-best-practices.json)（34原則・取得日と再取得条件付き）。",
        "公式原則85件を [項目別カタログ](../.claude/skills/_shared/anthropic-principles/index.json) に置く。",
        "The 137 principles in anthropic-best-practices.json are the source.",
        "`anthropic-best-practices.json` has 85 official principles.",
        "`anthropic-best-practices.json` の 85 件の公式原則を読む。",
        "`anthropic-best-practices.json` の原則は全 85 個。",
        "`anthropic-best-practices.json` の原則数: 10 項目。",
        "anthropic-best-practices" + "あ" * 80 + "34原則",
    )

    def test_c29_fixed_principle_count_is_violation(self):
        for n, line in enumerate(self.FIXED_COUNT_LINES):
            for path in (f"docs/a{n}.md", f"docs/pages/a{n}.json"):
                with self.subTest(path=path, line=line):
                    self.tracked(path, "1 行目\n" + line + "\n")
                    self.assertViolation(self.run_check(), "V9", f"{path}:2")

    def test_c30_unrelated_counts_are_not_violations(self):
        self.tracked("docs/ok.md", "\n".join((
            "`anthropic-best-practices.json`（原則は同ファイルの `principles`）を読む。",
            "`anthropic-best-practices.json` を読み、違反の一覧が 0 件なら終える。",
            "`anthropic-best-practices.json` の取り直しは 30 日ごとに行う。",
            "anthropic-principles/ の原則を 1 件直したら集約を作り直す。",
            "`anthropic-best-practices.json` の原則は 2026-09-25 に取得した。",
            "3つの原則を守る。",
            "2026-09-25 の原則を anthropic-best-practices.json に足した。",
            "CR-34 の原則を anthropic-principles/ に足す。",
            "`anthropic-best-practices.json` の原則を直し、試験 33 件が通る。",
            "`anthropic-best-practices.json` の原則のうち、違反は 12 件。",
            "anthropic-principles/ を読み、試験 24 件を通してから anthropic-best-practices.json を作り直す。",
            "`anthropic-best-practices.json` の原則は 9 件を先に読む。",
            "anthropic-best-practices" + "あ" * 81 + "34原則",
            "`anthropic-best-practices.json` を読む。",
            "公式の原則 85 件（カタログの名前が同じ行に無い）。",
        )) + "\n")
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_c31_dated_records_and_untracked_files_are_skipped(self):
        line = self.FIXED_COUNT_LINES[0] + "\n"
        for path in ("docs/pages/changelog.json", ".claude/review-history/r.md", "docs/a.html",
                     "x/CHANGELOG.md", "x/references/changelog.md", "x/references/history.md"):
            self.tracked(path, line)
        self.tracked("x/checklist.md", "- 2026-12-16 (1.8.33): anthropic-best-practices.json に公式の原則 12 件を足した\n")
        with open(os.path.join(self.root, "untracked.md"), "w", encoding="utf-8") as f:
            f.write(line)
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_c31b_markdown_under_issue_is_checked(self):
        self.tracked("issue/a.md", self.FIXED_COUNT_LINES[0] + "\n")
        self.assertViolation(self.run_check(), "V9", "issue/a.md:1")

    def test_c32_deleted_tracked_file_does_not_crash(self):
        self.tracked("docs/gone.md", self.FIXED_COUNT_LINES[0])
        os.remove(os.path.join(self.root, "docs", "gone.md"))
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_c33_root_without_git_is_violation_not_silent_pass(self):
        with tempfile.TemporaryDirectory() as plain:
            with open(os.path.join(plain, "ev.md"), "w", encoding="utf-8") as f:
                f.write("x\n")
            # 一時ディレクトリが別の作業ツリーの下にあっても、親の git を見つけさせない
            r = self.run_check(root=plain, GIT_CEILING_DIRECTORIES=os.path.dirname(os.path.realpath(plain)))
            self.assertViolation(r, "V9", "git ls-files")

    def test_c34_missing_git_is_violation_not_traceback(self):
        self.status["principles"]["a.one"]["status"] = "bogus"
        r = self.run_check(PATH=self.root)
        self.assertViolation(r, "V9", "git ls-files")
        self.assertViolation(r, "V2", "a.one")

    # --- V10: review-conflict-policy.json の adopted_by と、実際に参照する skill の食い違い ---

    def policy(self, adopted_by, *referrers):
        """adopted_by を持つ policy と、それを参照する skill を作る。"""
        self.tracked(".claude/skills/_shared/review-conflict-policy.json", json.dumps({"adopted_by": adopted_by}))
        for name in referrers:
            self.tracked(f".claude/skills/{name}/references/r.md", "`_shared/review-conflict-policy.json` の loop_policy\n")

    def test_c35_adopted_by_matching_references_passes(self):
        self.policy([{"skill": "a", "where": "w"}, {"skill": "b", "where": "w"}], "a", "b")
        self.tracked(".claude/skills/a/SKILL.md", "review-conflict-policy を 2 つ目の file でも参照\n")
        self.tracked(".claude/skills/_shared/note.md", "review-conflict-policy\n")
        self.tracked("docs/x.md", "review-conflict-policy\n")
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_c36_referring_skill_missing_from_adopted_by_is_violation(self):
        self.policy([{"skill": "a", "where": "w"}], "a", "b")
        r = self.run_check()
        self.assertViolation(r, "V10", " b ")
        self.assertIn("violations=1", r.stdout)

    def test_c37_adopted_by_skill_without_reference_is_violation(self):
        self.policy([{"skill": "a", "where": "w"}, {"skill": "gone", "where": "w"}], "a")
        r = self.run_check()
        self.assertViolation(r, "V10", " gone ")
        self.assertIn("violations=1", r.stdout)

    def test_c38_stale_entry_is_found_even_when_nothing_refers(self):
        self.policy([{"skill": "gone", "where": "w"}])
        self.assertViolation(self.run_check(), "V10", " gone ")

    def test_c39_malformed_adopted_by_is_violation_not_traceback(self):
        for bad in (None, "a", ["a"], [{"where": "w"}], [{"skill": 1}], [{"skill": 1}, {"skill": "x"}]):
            with self.subTest(adopted_by=bad):
                self.policy(bad, "a")
                r = self.run_check()
                self.assertNoCrash(r)
                self.assertViolation(r, "V10", "の形で読めない")

    def test_c40_unreadable_policy_is_violation_not_traceback(self):
        self.tracked(".claude/skills/_shared/review-conflict-policy.json", "{")
        r = self.run_check()
        self.assertNoCrash(r)
        self.assertViolation(r, "V10", "の形で読めない")

    def test_c41_missing_policy_with_references_is_violation(self):
        self.policy([{"skill": "a", "where": "w"}], "a")
        os.remove(os.path.join(self.root, ".claude", "skills", "_shared", "review-conflict-policy.json"))
        self.assertViolation(self.run_check(), "V10", "が無いのに")

    def test_c42_git_failure_is_violation_not_silent_pass(self):
        self.policy([{"skill": "a", "where": "w"}], "a")
        self.assertViolation(self.run_check(PATH=self.root), "V10", "git grep が失敗")
        with tempfile.TemporaryDirectory() as plain:
            with open(os.path.join(plain, "ev.md"), "w", encoding="utf-8") as f:
                f.write("x\n")
            r = self.run_check(root=plain, GIT_CEILING_DIRECTORIES=os.path.dirname(os.path.realpath(plain)))
            self.assertViolation(r, "V10", "git grep が失敗")

    def test_c43_duplicate_skill_is_violation(self):
        self.policy([{"skill": "a", "where": "w"}, {"skill": "a", "where": "x"}], "a")
        self.assertViolation(self.run_check(), "V10", "重複")

    def test_c44_untracked_file_is_not_a_reference(self):
        self.policy([{"skill": "a", "where": "w"}], "a")
        os.makedirs(os.path.join(self.root, ".claude", "skills", "draft"))
        with open(os.path.join(self.root, ".claude", "skills", "draft", "SKILL.md"), "w", encoding="utf-8") as f:
            f.write("review-conflict-policy\n")
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_c11_real_repository_data(self):
        cache = os.path.join(REPO, ".claude", "skills", "_shared", "anthropic-best-practices.json")
        status = os.path.join(REPO, ".claude", "skills", "_shared", "compliance-status.json")
        env = dict(GIT_FREE_ENV, PYTHONUTF8="1")
        r = subprocess.run([sys.executable, "-S", SCRIPT, "--cache", cache, "--status", status, "--root", REPO],
                           capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
