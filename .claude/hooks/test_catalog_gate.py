"""catalog_gate.py と git の pre-commit hook の入口（git-pre-commit-catalog.sh）の試験（CR-143）。

設計: .tmp/work/cr143/design.md（rev.20）の 4 節「テスト戦略」。各 test の名前に設計の ID（U6・R1・E1・I1 など）を入れる。
  - U 系: 純粋な関数と run_stage の単体の試験（4.1）
  - R 系: 実物の検査の script を使う結合の試験（4.2。fixture K-real）
  - E 系: stub の検査の script を使う結合の試験（4.3。fixture K-stub）
  - I 系: 入口を入れる ensure・hook-status・SessionStart の試験（4.4）
結合の試験は一時ディレクトリに repo を作り、`catalog_gate.py ensure --root <一時 repo>` で入口を入れてから本物の git の
commit を打つ。作業ツリーの本物の .git/hooks には触れない。名前・データは一般のものだけを使う。
実行: python .claude/hooks/test_catalog_gate.py
"""
import atexit
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SCRIPT = HERE / "catalog_gate.py"
ENTRY = HERE / "git-pre-commit-catalog.sh"
SETTINGS = REPO / ".claude" / "settings.json"
LEDGER_GATE_TEST = HERE / "test_pre_git_ledger_gate.py"
sys.path.insert(0, str(HERE))

MARK = "# catalog-gate pre-commit v1"
ZERO = "0" * 40
GATE_REL = ".claude/hooks/catalog_gate.py"
ENTRY_REL = ".claude/hooks/git-pre-commit-catalog.sh"
BP_DIR = ".claude/skills/_shared/best-practices"
INDEX = BP_DIR + "/index.json"
SCHEMA = BP_DIR + "/catalog.schema.json"
GENERAL_X = BP_DIR + "/general/x.json"
VC = BP_DIR + "/general/version-control.json"
AP_DIR = ".claude/skills/_shared/anthropic-principles"
AP_INDEX = AP_DIR + "/index.json"
AP_A = AP_DIR + "/a.json"
AGG = ".claude/skills/_shared/anthropic-best-practices.json"
LEDGER = ".claude/skills/_shared/compliance-status.json"
DOC = "docs/x/doc-practices.json"
JA = "docs/日本語/カタログ.json"
SCRIPTS = {
    "best_practices": ".claude/skills/_shared/scripts/best_practices_catalog.py",
    "anthropic": ".claude/skills/_shared/scripts/anthropic_catalog.py",
    "doc_practices": ".claude/skills/architecture-diagram-docs/scripts/check_doc_practices.py",
}
ALL = frozenset({INDEX, AP_INDEX, AGG})   # 3.4 の「検査に要る入力」の全部
AUTHOR = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
FORBIDDEN = ("--no-verify", "hooksPath", "削除", "消す")


def find_bash():
    for cand in ("C:/Program Files/Git/bin/bash.exe", "C:/Program Files (x86)/Git/bin/bash.exe"):
        if os.path.exists(cand):
            return os.path.normpath(cand)
    return shutil.which("bash") or "bash"


BASH = find_bash()


def rmtree_force(path):
    def writable(func, p, _exc):   # Windows では git の object が読み取り専用
        try:
            os.chmod(p, 0o700)
            func(p)
        except OSError:
            pass
    shutil.rmtree(str(path), onerror=writable)


# ---------- 一時ディレクトリと git の呼び出し（一時ディレクトリの外では git を走らせない） ----------
_SAFE_ROOTS = []


def new_tmp():
    d = tempfile.mkdtemp(prefix="cgtest-")
    _SAFE_ROOTS.append(os.path.normcase(os.path.realpath(d)))
    return Path(os.path.realpath(d))


_GLOBAL = new_tmp()
atexit.register(rmtree_force, _GLOBAL)
GIT_GLOBAL_EMPTY = _GLOBAL / "gitconfig-empty"
GIT_GLOBAL_EMPTY.write_text("", encoding="utf-8")
NO_HOOKS = _GLOBAL / "no-hooks"     # hook を一時的に外して commit を作る時の core.hooksPath（空のディレクトリ）
NO_HOOKS.mkdir()
REPO_REAL = os.path.normcase(os.path.realpath(str(REPO)))


def inside_safe(cwd):
    r = os.path.normcase(os.path.realpath(str(cwd)))
    if r == REPO_REAL or r.startswith(REPO_REAL + os.sep):
        return False
    return any(r == s or r.startswith(s + os.sep) for s in _SAFE_ROOTS)


def base_env(extra=None):
    e = dict(os.environ)
    for k in list(e):
        if k.startswith(("GIT_", "CATALOG_GATE_", "STUB_")) or k == "CLAUDE_PROJECT_DIR":
            e.pop(k)
    e.update(GIT_CONFIG_GLOBAL=str(GIT_GLOBAL_EMPTY), GIT_CONFIG_NOSYSTEM="1", PYTHONUTF8="1",
             PYTHONIOENCODING="utf-8", CATALOG_GATE_PYTHON=sys.executable, CATALOG_GATE_TIMEOUT_SEC="90")
    for k, v in (extra or {}).items():
        if v is None:
            e.pop(k, None)
        else:
            e[k] = v
    return e


def git(cwd, *args, check=True, env=None, binary=False):
    if not inside_safe(cwd):
        raise AssertionError(f"試験の一時ディレクトリの外では git を走らせない: {cwd}")
    p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True,
                       env=base_env(env) if env is not None else base_env())
    if not binary:
        p = subprocess.CompletedProcess(p.args, p.returncode, p.stdout.decode("utf-8", "replace"),
                                        p.stderr.decode("utf-8", "replace"))
    if check and p.returncode != 0:
        raise AssertionError(f"git {args}: {p.stderr}")
    return p


def git_commit(cwd, *args, env=None):
    """hook が動く本物の git commit（作者は試験用の名前）。"""
    return git(cwd, *AUTHOR, "commit", *args, check=False, env=env)


def commit_nohook(cwd, *args):
    """hook を一時的に外して commit を作る（試験の repo の中だけ。--no-verify は使わない）。"""
    return git(cwd, *AUTHOR, "-c", "core.hooksPath=" + NO_HOOKS.as_posix(), "commit", "-q", *args)


def head(cwd):
    p = git(cwd, "rev-parse", "--verify", "-q", "HEAD", check=False)
    return p.stdout.strip() if p.returncode == 0 else None


def write(root, rel, data):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    p.write_bytes(data)
    return p


def read_json(root, rel):
    return json.loads((Path(root) / rel).read_bytes().decode("utf-8-sig"))


def write_json(root, rel, obj):
    write(root, rel, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def init_repo(path, branch="main"):
    """fixture の共通の決まり: -b と init.defaultBranch・core.autocrlf=false を固定し、core.hooksPath を外す。"""
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", branch)
    git(path, "config", "init.defaultBranch", branch)
    git(path, "config", "core.autocrlf", "false")
    git(path, "config", "--unset-all", "core.hooksPath", check=False)
    return path


def cli(*args, root, env=None, cwd=None):
    # -S: site-packages の .pth を読まない（読むと起動が重い端末がある。CR-235）
    return subprocess.run([sys.executable, "-S", str(SCRIPT), *args, "--root", str(root)], capture_output=True,
                          text=True, encoding="utf-8", errors="replace", env=base_env(env),
                          cwd=str(cwd or root))


def ensure(root):
    return cli("ensure", root=root)


def git_version():
    out = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout
    m = re.search(r"(\d+)\.(\d+)", out)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def cg():
    import catalog_gate  # noqa: 遅延 import（Red の段では個々の試験が失敗する）
    return catalog_gate


def entry_head_bytes(root, rev="HEAD"):
    return git(root, "show", f"{rev}:{ENTRY_REL}", binary=True).stdout.replace(b"\r\n", b"\n")


# ---------- stub の検査の script（K-stub） ----------
STUB_SRC = '''import itertools
import json
import os
import sys
import time

CTL = {ctl!r}
NAME = {name!r}
SEQ = itertools.count(1)


def log(line):
    # 1 行 1 ファイル。同時に動く stub が 1 つのファイルへ追記すると、Windows では互いに上書きして行が欠ける。
    # 名前の順が記録の順。ただし別の stub どうしの 16 ms ほどより近い前後は決まらない（時計の刻み）
    name = "call-%020d-%08d-%d" % (time.monotonic_ns(), os.getpid(), next(SEQ))
    with open(os.path.join(CTL, name), "w", encoding="utf-8") as f:
        f.write(line)


def read_all():
    for f in os.listdir(CTL):
        if f.startswith("call-"):
            with open(os.path.join(CTL, f), encoding="utf-8") as h:
                yield h.read()


def main():
    log(NAME + " start " + json.dumps(sys.argv[1:], ensure_ascii=False))
    mode = "ok"
    p = os.path.join(CTL, "STUB_" + NAME)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            mode = f.read().strip() or "ok"
    elif os.environ.get("STUB_" + NAME):
        mode = os.environ["STUB_" + NAME]
    code = 0
    if mode == "fail":
        sys.stderr.write("stub " + NAME + " failed\\n")
        code = 1
    elif mode == "crash":
        code = 3
    elif mode == "hang":  # 上限のどれよりも長く動く。終わらせたかは、試験が pid で見る。試験が pid のファイルを消せば、自分で終わる
        pid = os.path.join(CTL, "pid")
        with open(pid, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
        for _ in range(3000):
            if not os.path.exists(pid):
                break
            time.sleep(0.1)
    elif mode.startswith("meet"):  # 決まった数の stub が動き始めるまで待つ。1 つずつ動かすと、そろわずに 4 で終わる
        code = 4
        for _ in range(600):
            if sum(" start " in x for x in read_all()) >= int(mode[4:]):
                code = 0
                break
            time.sleep(0.1)
    elif mode == "big":
        sys.stdout.write("Z" * (200 * 1024))
        sys.stdout.flush()
        code = 1
    elif mode == "leak":
        root = sys.argv[sys.argv.index("--root") + 1] if "--root" in sys.argv else ""
        real = os.path.realpath(root)
        forms = [root.replace("\\\\", "/"), root.replace("/", "\\\\"), real.replace("\\\\", "/"), real.replace("/", "\\\\")]
        with open(os.path.join(CTL, "leak.json"), "w", encoding="utf-8") as f:
            json.dump(forms, f)
        for x in forms:
            sys.stderr.write("root=" + x + "\\n")
        code = 1
    log(NAME + " end")
    sys.exit(code)


main()
'''


def read_calls(ctl):
    """stub が残した記録を、書いた順の行の並びで返す。"""
    return [f.read_text(encoding="utf-8") for f in sorted(Path(ctl).glob("call-*"))]


def alive(pid):
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True
    out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH", "/FO", "CSV"], capture_output=True, check=True).stdout
    return b'"%d"' % pid in out


class StubLog(unittest.TestCase):
    def test_alive_sees_running_and_ended(self):
        """E9 の見分けの確かめ: 動いている子と、終わった子を見分ける。"""
        p = subprocess.Popen([sys.executable, "-S", "-c", "import time; time.sleep(300)"])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.assertTrue(alive(p.pid))
        p.kill()
        p.wait()
        self.assertFalse(alive(p.pid))

    def test_K1_concurrent_stubs_lose_no_line(self):
        """K1 stub を同時に動かしても、記録の行が欠けない（CR-206。CI で E3・E12 が時々落ちた）。"""
        tmp = Path(tempfile.mkdtemp(prefix="catalog-gate-stublog-"))
        self.addCleanup(rmtree_force, tmp)
        names = ["s%02d" % i for i in range(8)]
        for n in names:
            (tmp / (n + ".py")).write_text(STUB_SRC.format(ctl=str(tmp), name=n), encoding="utf-8")
            (tmp / ("STUB_" + n)).write_text("meet%d" % len(names), encoding="utf-8")  # 全部が動いている間に end を書く
        procs = [subprocess.Popen([sys.executable, "-S", str(tmp / (n + ".py"))]) for n in names]
        self.assertEqual([p.wait(timeout=120) for p in procs], [0] * len(names))
        self.assertEqual(len(list(tmp.glob("call-*"))), 2 * len(names))  # 1 行 1 ファイル。欠ける書き方（1 つのファイルへの追記）は偶然に頼らず落ちる
        self.assertEqual(sorted(read_calls(tmp)), sorted([n + " start []" for n in names] + [n + " end" for n in names]))


def kstub_files(ctl):
    """K-stub の base の commit に入れるファイル（入口・catalog_gate.py・stub の検査の script も含む）。"""
    index = {
        "schema": "best-practices-index/v1",
        "ledger": LEDGER,
        "catalogs": [
            {"id": "doc-practices", "path": DOC, "domain": "doc", "owner_skill": None,
             "conformance": "migrating", "cr": None},
            {"id": "ja", "path": JA, "domain": "ja", "owner_skill": None, "conformance": "conformant", "cr": None},
        ],
    }
    files = {
        INDEX: json.dumps(index, ensure_ascii=False, indent=2) + "\n",
        GENERAL_X: '{"v": 1}\n',
        AP_INDEX: '{"order": ["a"]}\n',
        AP_A: '{"id": "a"}\n',
        AGG: '{"principles": []}\n',
        LEDGER: '{"items": []}\n',
        DOC: '{"d": 1}\n',
        JA: '{"j": 1}\n',
        "README.md": "hello\n",
        GATE_REL: SCRIPT.read_bytes(),
        ENTRY_REL: ENTRY.read_bytes(),
    }
    for name, rel in SCRIPTS.items():
        files[rel] = STUB_SRC.format(ctl=str(ctl), name=name)
    return files


def build_repo(root, files, branch="main", msg="base"):
    init_repo(root, branch)
    for rel, data in files.items():
        write(root, rel, data)
    git(root, "add", "--", ".")
    commit_nohook(root, "-m", msg)
    return head(root)


def stage_result(r):
    """run_stage の結果 (終了コード, 文...) を (code, text) にする（形は catalog_gate.py の docstring）。"""
    if isinstance(r, tuple) and r and isinstance(r[0], int) and not isinstance(r[0], bool):
        return r[0], " ".join(str(x) for x in r[1:])
    raise AssertionError(f"run_stage の結果の形が (終了コード, 文) でない: {r!r}")


def is_fingerprint_call(args):
    """3.3 の 1b・8 の指紋（pathspec の無い `git ls-files -s -z`）の呼び出しか。"""
    a = [str(x) for x in args]
    if "ls-files" not in a or not ("-s" in a or "--stage" in a):
        return False
    return "--" not in a or a.index("--") == len(a) - 1


def in_copy(path):
    """写しのディレクトリ（catalog-gate-*。本体の書き出し先 catalog-gate-body-* を除く）の下のパスか。"""
    return any(part.startswith("catalog-gate-") and not part.startswith("catalog-gate-body-")
               for part in Path(path).parts)


# =====================================================================================
# 4.1 単体の試験（U 系）— 純粋な関数
# =====================================================================================
class UnitPure(unittest.TestCase):
    def test_U6_unreadable_index_uses_fixed_prefixes_only(self):
        """U6 index.json はあるが読めない時は、固定の接頭辞だけで割り当てる。"""
        self.assertEqual(set(cg().assign_checks({"docs/x/doc-practices.json"}, None, ALL)), set())
        self.assertEqual(set(cg().assign_checks({GENERAL_X.replace("x.json", "a.json")}, None, ALL)),
                         {"best_practices"})

    def test_U7_invalid_catalog_paths_are_not_used(self):
        """U7 catalogs[].path の不正な値は使わない。"""
        bad = ["../x.json", "/abs.json", "C:/x.json", "a\\b.json", 5]
        idx = {"ledger": LEDGER, "catalogs": [{"id": f"c{i}", "path": v} for i, v in enumerate(bad)]}
        got = {str(p).rstrip("/") for p in cg().catalog_paths(idx)}
        for v in bad:
            self.assertNotIn(str(v), got)
        self.assertEqual(got - {p.rstrip("/") for p in cg().CATALOG_PREFIXES}, set(),
                         "不正な値だけの登録簿で、固定の接頭辞のほかに path が入った")

    def test_U8_directory_path_matches_files_under_it(self):
        """U8 ディレクトリの path はその下のファイルに当たる。"""
        idx = {"ledger": LEDGER, "catalogs": [{"id": "c", "path": "docs/cat"}]}
        self.assertEqual(set(cg().assign_checks({"docs/cat/a.json"}, idx, ALL)), {"best_practices"})
        self.assertEqual(set(cg().assign_checks({"docs/category.json"}, idx, ALL)), set())

    def test_U9_ledger_only_does_not_start_checks(self):
        """U9 課題台帳だけに触れた時は検査を起動しない（A2）。"""
        idx = {"ledger": LEDGER, "catalogs": [{"id": "c", "path": DOC}]}
        self.assertEqual(set(cg().assign_checks({LEDGER, "README.md"}, idx, ALL)), set())

    def test_U10_aggregate_starts_anthropic_and_best_practices(self):
        """U10 集約は anthropic と best_practices を起動する。"""
        self.assertEqual(set(cg().assign_checks({AGG}, {"ledger": LEDGER, "catalogs": []}, ALL)),
                         {"best_practices", "anthropic"})

    def test_U11_doc_practices_also_starts_doc_practices(self):
        """U11 doc-practices は doc_practices も起動する。"""
        idx = {"ledger": LEDGER, "catalogs": [{"id": "doc-practices", "path": DOC}]}
        self.assertEqual(set(cg().assign_checks({DOC}, idx, ALL | {DOC})), {"best_practices", "doc_practices"})

    def test_U12_invalid_timeout_uses_default(self):
        """U12 待ち時間の値が不正な時は既定を使う（3.3 の 7）。"""
        for v in ("abc", "0", "-1", "inf", "nan", None):
            with self.subTest(v=v):
                self.assertEqual(cg().timeout_from_env(v), 40)
        self.assertEqual(cg().timeout_from_env("5"), 5.0)
        self.assertEqual(cg().timeout_from_env("1000"), 90.0)
        self.assertEqual(cg().TIMEOUT_CAP_SEC, 90)

    def test_U14_fixed_paths_and_path_rule_match_best_practices_catalog(self):
        """U14 固定のパスと path の検証が best_practices_catalog.py と一致する。"""
        spec = importlib.util.spec_from_file_location("bpc_for_test", str(REPO / SCRIPTS["best_practices"]))
        bpc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bpc)
        prefixes = cg().CATALOG_PREFIXES
        self.assertTrue(any(bpc.INDEX_REL.startswith(p) for p in prefixes), bpc.INDEX_REL)
        self.assertTrue(any((bpc.GENERAL_REL + "/").startswith(p) for p in prefixes), bpc.GENERAL_REL)
        for v in ["../x.json", "/abs.json", "C:/x.json", "a\\b.json", 5, "docs/a.json", "docs/cat"]:
            with self.subTest(v=v):
                got = {str(p).rstrip("/") for p in cg().catalog_paths({"ledger": LEDGER,
                                                                        "catalogs": [{"id": "z", "path": v}]})}
                self.assertEqual(isinstance(v, str) and v.rstrip("/") in got, bpc._rel_path_ok(v))

    def test_U15_index_json_strips_bom_and_rejects_broken_input(self):
        """U15 index.json の BOM を外して読み、壊れた入力は None にする。"""
        good = json.dumps({"catalogs": []}).encode("utf-8")
        self.assertIsInstance(cg().parse_index_json(b"\xef\xbb\xbf" + good), dict)
        self.assertIsInstance(cg().parse_index_json(good), dict)
        for raw in (b"{broken", b"[]", b"\xff\xfe\x00{"):
            with self.subTest(raw=raw):
                self.assertIsNone(cg().parse_index_json(raw))

    def test_U17_checks_without_inputs_are_not_assigned(self):
        """U17 検査に要る入力が無い検査は割り当てない。"""
        paths = {AP_A, GENERAL_X}
        idx = {"ledger": LEDGER, "catalogs": []}
        self.assertEqual(set(cg().assign_checks(paths, idx, ALL)), {"best_practices", "anthropic"})
        self.assertEqual(set(cg().assign_checks(paths, idx, ALL - {INDEX})), {"anthropic"})
        self.assertEqual(set(cg().assign_checks(paths, idx, ALL - {AGG})), {"best_practices"})
        self.assertEqual(set(cg().assign_checks(paths, idx, ALL - {INDEX, AGG})), set())

    def test_U23_git_env_adds_optional_locks_and_keeps_others(self):
        """U23 git の環境は GIT_OPTIONAL_LOCKS=0 を足し、ほかを残す。"""
        src = {"GIT_INDEX_FILE": "/r/.git/index.lock", "PATH": "p"}
        got = cg().git_env(src)
        self.assertEqual(got, {"GIT_INDEX_FILE": "/r/.git/index.lock", "PATH": "p",
                               "GIT_OPTIONAL_LOCKS": "0", "GIT_LITERAL_PATHSPECS": "1"})
        self.assertEqual(src, {"GIT_INDEX_FILE": "/r/.git/index.lock", "PATH": "p"})
        src2 = {"GIT_OPTIONAL_LOCKS": "1"}
        self.assertEqual(cg().git_env(src2)["GIT_OPTIONAL_LOCKS"], "0")
        self.assertEqual(src2, {"GIT_OPTIONAL_LOCKS": "1"})

    def test_U25_symlink_paths_returns_mode_120000_only(self):
        """U25 symlink のカタログは評価できないとして止める（symlink_paths は mode 120000 の path だけを返す）。"""
        sha = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
        out = (f"100644 {sha} 0\t{GENERAL_X}\x00120000 {sha} 0\t{BP_DIR}/general/link.json\x00"
               f"100755 {sha} 0\tdocs/日本語/a.json\x00").encode("utf-8")
        self.assertEqual({str(p) for p in cg().symlink_paths(out)}, {f"{BP_DIR}/general/link.json"})

    def test_U27_format_output_joins_and_truncates(self):
        """U27 出力は空行を除いて ' / ' でつなぎ、700 字で切る。"""
        self.assertEqual(cg().format_output(b"a\n\nb\r\n", b"c\n", tmp="T"), "a / b / c")
        self.assertEqual(len(cg().format_output(b"x" * 1000, b"", tmp="T")), 700)

    def test_U29_main_head_sha_from_porcelain(self):
        """U29 main の HEAD の commit を porcelain から決める。"""
        a, b = "a" * 40, "b" * 40
        self.assertEqual(cg().main_head_sha(
            f"worktree /r\nHEAD {a}\nbranch refs/heads/main\n\nworktree /w\nHEAD {b}\n".encode()), a)
        self.assertIsNone(cg().main_head_sha(
            f"worktree /r\nHEAD {ZERO}\nbranch refs/heads/main\n\nworktree /w\nHEAD {b}\n".encode()))
        self.assertIsNone(cg().main_head_sha(
            f"worktree /r\nbare\n\nworktree /w\nHEAD {b}\n".encode()))

    def test_U30_pick_body_sha_in_candidate_order(self):
        """U30 本体を読む commit を候補の順に決める。"""
        a, b, c = "a" * 40, "b" * 40, "c" * 40
        self.assertEqual(cg().pick_body_sha([("HEAD", a, False), ("refs/heads/main", b, True),
                                             ("refs/heads/master", None, False)]), b)
        self.assertIsNone(cg().pick_body_sha([("HEAD", a, False), ("refs/heads/main", b, False),
                                              ("refs/heads/master", c, False)]))
        self.assertEqual(cg().pick_body_sha([("HEAD", a, True), ("refs/heads/main", b, True)]), a)
        self.assertEqual(cg().pick_body_sha([("HEAD", None, True), ("refs/heads/main", ZERO, True),
                                             ("refs/heads/master", c, True)]), c)

    def test_U22_hook_install_decision(self):
        """U22 入口を入れるかの判定（3.6）。"""
        e = f"#!/usr/bin/env bash\n{MARK}\necho new\n"
        old = f"#!/usr/bin/env bash\n{MARK}\necho old\n"
        cases = [
            ((False, None, e), "install"),
            ((False, e, e), "keep"),
            ((False, old, e), "install"),
            ((False, "#!/bin/sh\necho x", e), "conflict"),
            ((False, e.replace("\n", "\r\n"), e), "keep"),
            ((True, "#!/bin/sh\nbash .claude/hooks/git-pre-commit-catalog.sh\n", e), "chained"),
            ((True, "#!/bin/sh\npython .claude/hooks/catalog_gate.py githook pre-commit\n", e), "not-chained"),
            ((True, "#!/bin/sh", e), "not-chained"),
        ]
        for args, want in cases:
            with self.subTest(args=args[:2]):
                self.assertEqual(cg().hook_install_decision(*args), want)


# =====================================================================================
# 4.1 単体の試験（U 系）— run_stage（一時 repo。hook は入れない）
# =====================================================================================
class UnitStage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = new_tmp()
        cls.ctl = cls.tmp / "ctl"
        cls.ctl.mkdir()
        cls.root = cls.tmp / "repo"
        cls.base = build_repo(cls.root, kstub_files(cls.ctl))
        cls.plain = cls.tmp / "plain"            # U26: 検査の入力が 1 つも無い repo
        cls.plain_base = build_repo(cls.plain, {"README.md": "hello\n"})

    @classmethod
    def tearDownClass(cls):
        rmtree_force(cls.tmp)

    def setUp(self):
        for r, b in ((self.root, self.base), (self.plain, self.plain_base)):
            git(r, "reset", "-q", "--hard", b)
            git(r, "clean", "-fdq")
        for f in self.ctl.iterdir():
            f.unlink()
        self.body = Path(tempfile.mkdtemp(dir=str(self.tmp), prefix="body-"))
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)

    def stage(self, root, rel, text):
        write(root, rel, text)
        git(root, "add", "--", rel)

    def run_stage(self, root, runner, main_sha=None):
        os.chdir(str(root))
        main_sha = main_sha or head(root)
        return stage_result(cg().run_stage(str(root), time.monotonic() + 60, runner,
                                           main_sha=main_sha, body_dir=str(self.body)))

    @staticmethod
    def recording(rec, real=None):
        def runner(*a, **kw):
            rec.append([str(x) for x in a[0]])
            return (real or cg().run_git)(*a, **kw)
        return runner

    def test_U24a_all_git_calls_go_through_runner(self):
        """U24 (a) git の呼び出しは全部 runner を通す（runner の外で git を起動しない）。"""
        self.stage(self.root, GENERAL_X, '{"v": 2}\n')
        rec, launches = [], []
        flag = threading.local()
        real_popen = subprocess.Popen

        class Counting(real_popen):
            def __init__(self, args, *a, **kw):
                argv = [str(x) for x in args] if isinstance(args, (list, tuple)) else [str(args)]
                launches.append((argv, getattr(flag, "in_runner", False)))
                super().__init__(args, *a, **kw)

        def runner(*a, **kw):
            rec.append([str(x) for x in a[0]])
            flag.in_runner = True
            try:
                return cg().run_git(*a, **kw)
            finally:
                flag.in_runner = False

        sha = head(self.root)  # runner の外の git の起動を数えに入れないため、patch の前に決める
        with mock.patch("subprocess.Popen", Counting):
            self.run_stage(self.root, runner, main_sha=sha)
        joined = [" ".join(r) for r in rec]
        self.assertTrue(any("diff" in r and "--cached" in r for r in rec), joined)
        self.assertTrue(any("ls-files" in r for r in rec), joined)
        self.assertTrue(any("checkout-index" in r for r in rec), joined)
        git_launches = [(argv, inr) for argv, inr in launches
                        if Path(argv[0]).name.lower() in ("git", "git.exe")]
        self.assertTrue(git_launches, "git の起動が数えられていない")
        self.assertEqual([argv for argv, inr in git_launches if not inr], [], "runner の外で git を起動した")

    def test_U24b_copy_failure_is_not_evaluable(self):
        """U24 (b) 写し（checkout-index）に失敗したら評価できないとして止める。"""
        self.stage(self.root, GENERAL_X, '{"v": 2}\n')

        def runner(*a, **kw):
            if "checkout-index" in [str(x) for x in a[0]]:
                return subprocess.CompletedProcess(a[0], 128, b"", b"fatal: test failure")
            return cg().run_git(*a, **kw)

        code, text = self.run_stage(self.root, runner)
        self.assertNotEqual(code, 0)
        self.assertIn("評価できない", text)
        self.assertIn("写し", text)

    def test_U25b_run_stage_stops_on_symlink_catalog(self):
        """U25b run_stage は symlink のカタログを見つけたら止め、検査を起動しない。"""
        self.stage(self.root, GENERAL_X, '{"v": 2}\n')
        rec = []

        def runner(*a, **kw):
            args = [str(x) for x in a[0]]
            rec.append(args)
            p = cg().run_git(*a, **kw)
            if "ls-files" in args and ("-s" in args or "--stage" in args):
                return subprocess.CompletedProcess(p.args, p.returncode, p.stdout.replace(b"100644 ", b"120000 "),
                                                   p.stderr)
            return p

        code, text = self.run_stage(self.root, runner)
        self.assertNotEqual(code, 0)
        self.assertIn("symlink", text)
        self.assertIn("評価できない", text)
        self.assertFalse(any("checkout-index" in r for r in rec), rec)
        self.assertEqual(read_calls(self.ctl), [], "検査を起動した")

    def test_U26_repo_without_inputs_passes_without_work(self):
        """U26 検査の入力が 1 つも無い repo では何も起動せず通す。"""
        self.stage(self.plain, "README.md", "changed\n")
        rec = []
        code, _text = self.run_stage(self.plain, self.recording(rec))
        self.assertEqual(code, 0)
        self.assertFalse(any("checkout-index" in r for r in rec), rec)
        self.assertFalse(any("diff" in r for r in rec), "3.3 の 1 の確かめの後の段まで進んだ: %r" % rec)

    def fingerprint_runner(self, change):
        state = {"n": 0}

        def runner(*a, **kw):
            p = cg().run_git(*a, **kw)
            if change and is_fingerprint_call(a[0]):
                state["n"] += 1
                if state["n"] == 2:
                    extra = b"100644 e69de29bb2d1d6434b8b29ae775ad8c2e48c5391 0\tlate.txt\0"
                    return subprocess.CompletedProcess(p.args, p.returncode, p.stdout + extra, p.stderr)
            return p
        return runner

    def test_U28a_index_changed_during_checks_is_stopped(self):
        """U28 (a) 検査の間に index が変わったら止める（割り当てがある時）。"""
        self.stage(self.root, GENERAL_X, '{"v": 2}\n')
        code, text = self.run_stage(self.root, self.fingerprint_runner(True))
        self.assertNotEqual(code, 0)
        self.assertIn("index が変わった", text)
        self.assertIn("評価できない", text)

    def test_U28b_index_changed_with_empty_assignment_is_stopped(self):
        """U28 (b) 割り当てが空の時も、index が変わったら止める。"""
        self.stage(self.root, "README.md", "changed\n")
        code, text = self.run_stage(self.root, self.fingerprint_runner(True))
        self.assertNotEqual(code, 0)
        self.assertIn("index が変わった", text)
        self.assertIn("評価できない", text)

    def test_U28c_unchanged_index_passes(self):
        """U28 ls-files -s を変えない runner では (a)(b) とも通す。"""
        for rel in (GENERAL_X, "README.md"):
            with self.subTest(rel=rel):
                git(self.root, "reset", "-q", "--hard", self.base)
                self.stage(self.root, rel, "changed\n" if rel == "README.md" else '{"v": 3}\n')
                code, text = self.run_stage(self.root, self.fingerprint_runner(False))
                self.assertEqual(code, 0, text)


# =====================================================================================
# 4.2 実物の検査を使う結合の試験（R 系。fixture K-real）
# =====================================================================================
class RealChecks(unittest.TestCase):
    """判別の決まり: 「通らない」で止まる期待の試験は「通らない」があり「評価できない」が無いこと、理由の語も確かめる。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = new_tmp()
        cls.root = cls.tmp / "repo"
        files = {}
        for rel in [SCHEMA, VC, AGG, *SCRIPTS.values()]:
            files[rel] = (REPO / rel).read_bytes()
        for p in sorted((REPO / AP_DIR).glob("*.json")):
            files[f"{AP_DIR}/{p.name}"] = p.read_bytes()
        index = json.loads((REPO / INDEX).read_bytes().decode("utf-8-sig"))
        index["catalogs"] = [c for c in index["catalogs"] if c.get("id") in ("version-control", "anthropic-principles")]
        cls.index = index
        files[INDEX] = json.dumps(index, ensure_ascii=False, indent=2) + "\n"
        files[index["ledger"]] = json.dumps({"findings": [{"id": "CR-82", "status": "open"}]}) + "\n"
        files["README.md"] = "hello\n"
        files[GATE_REL] = SCRIPT.read_bytes()
        files[ENTRY_REL] = ENTRY.read_bytes()
        cls.files = files
        cls.base = build_repo(cls.root, files)
        # 前提の確認: 2 つの検査を直接実行して exit 0
        for argv in ([sys.executable, "-S", str(cls.root / SCRIPTS["best_practices"]), "check", "--root", str(cls.root)],
                     [sys.executable, "-S", str(cls.root / SCRIPTS["anthropic"]), str(cls.root / AP_DIR),
                      "--check", str(cls.root / AGG)]):
            p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               env=base_env(), cwd=str(cls.root))
            assert p.returncode == 0, f"K-real の前提の検査が通らない: {argv}: {p.stdout}{p.stderr}"
        cls.ensure_result = ensure(cls.root)   # Red では入らない（合否は I1 で見る）

    @classmethod
    def tearDownClass(cls):
        rmtree_force(cls.tmp)

    def setUp(self):
        git(self.root, "worktree", "prune")
        git(self.root, "reset", "-q", "--hard", self.base)
        git(self.root, "clean", "-fdq")

    # --- 道具 ---
    def drop_evidence(self, root=None):
        root = root or self.root
        data = read_json(root, VC)
        del data["practices"][0]["evidence"]
        write_json(root, VC, data)

    def first_principle(self):
        return f"{AP_DIR}/{read_json(self.root, AP_INDEX)['practices'][0]}.json"

    def touch_principle(self):
        rel = self.first_principle()
        item = read_json(self.root, rel)
        item["check"] += "（試験）"  # 集約にも出る欄
        write_json(self.root, rel, item)
        return rel

    def assertBlocked(self, p, cwd=None, before=None):
        self.assertNotEqual(p.returncode, 0, "commit が通った: " + p.stdout + p.stderr)
        self.assertEqual(head(cwd or self.root), before or self.base, "HEAD が変わった")

    def assertCommitted(self, p, cwd=None, before=None):
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotEqual(head(cwd or self.root), before or self.base, "commit が作られていない")

    def assertFailedCheck(self, p, name, word):
        self.assertIn(name, p.stderr)
        self.assertIn("通らない", p.stderr)
        self.assertNotIn("評価できない", p.stderr)
        self.assertIn(word, p.stderr)

    # --- 試験 ---
    def test_R1a_evidence_removed_from_general_catalog_is_blocked(self):
        """R1 general のカタログから evidence を消した commit を止める。"""
        self.drop_evidence()
        git(self.root, "add", "--", VC)
        p = git_commit(self.root, "-m", "x")
        self.assertBlocked(p)
        self.assertFailedCheck(p, "best_practices_catalog", "evidence")

    def test_R1b_correct_change_to_general_catalog_is_committed(self):
        """R1 正しく直せば（evidence を戻し statement を直す）通す。"""
        data = read_json(self.root, VC)
        data["practices"][0]["statement"] += "（試験）"
        write_json(self.root, VC, data)
        git(self.root, "add", "--", VC)
        self.assertCommitted(git_commit(self.root, "-m", "x"))

    def test_R2a_principle_without_regenerated_aggregate_is_blocked(self):
        """R2 anthropic-principles の項目 1 件だけを直して集約を再生成しない commit を止める（A3）。"""
        rel = self.touch_principle()
        git(self.root, "add", "--", rel)
        p = git_commit(self.root, "-m", "x")
        self.assertBlocked(p)
        self.assertFailedCheck(p, "anthropic_catalog", "generated values differ")

    def test_R2b_principle_with_regenerated_aggregate_is_committed(self):
        """R2 集約も作り直すと通す。"""
        rel = self.touch_principle()
        r = subprocess.run([sys.executable, "-S", str(self.root / SCRIPTS["anthropic"]), str(self.root / AP_DIR),
                            "--render", str(self.root / AGG)], capture_output=True, text=True, env=base_env())
        self.assertEqual(r.returncode, 0, r.stderr)
        git(self.root, "add", "--", rel, AGG)
        self.assertCommitted(git_commit(self.root, "-m", "x"))

    def test_R3_unstaged_catalog_change_is_not_checked(self):
        """R3 作業ツリーにある未 stage のカタログの変更は検査に入らない。"""
        self.drop_evidence()
        with open(self.root / SCHEMA, "ab") as f:
            f.write(b"\n")
        git(self.root, "add", "--", SCHEMA)
        self.assertCommitted(git_commit(self.root, "-m", "x"))

    def test_R4_commit_all_checks_worktree_changes(self):
        """R4 git commit -a は作業ツリーの変更を含む index を検査する。"""
        self.drop_evidence()
        p = git_commit(self.root, "-am", "x")
        self.assertBlocked(p)
        self.assertFailedCheck(p, "best_practices_catalog", "evidence")

    def test_R4b_commit_with_path_checks_that_path(self):
        """R4b path を指定した commit は、その path の作業ツリーの内容を検査する。"""
        self.drop_evidence()
        p = git_commit(self.root, "-m", "x", "--", VC)
        self.assertBlocked(p)
        self.assertFailedCheck(p, "best_practices_catalog", "evidence")

    def test_R4c_commit_include_checks_index_and_path(self):
        """R4c -i の commit は index に加えて path の作業ツリーの内容を検査する。"""
        self.drop_evidence()
        write(self.root, "README.md", "changed\n")
        git(self.root, "add", "--", "README.md")
        p = git_commit(self.root, "-i", "-m", "x", VC)
        self.assertBlocked(p)
        self.assertFailedCheck(p, "best_practices_catalog", "evidence")

    def test_R7a_invalid_ledger_path_is_blocked(self):
        """R7 検証に外れた ledger の path は写さず、best_practices が止める。"""
        idx = read_json(self.root, INDEX)
        idx["ledger"] = "../x.json"
        write_json(self.root, INDEX, idx)
        git(self.root, "add", "--", INDEX)
        p = git_commit(self.root, "-m", "x")
        self.assertBlocked(p)
        self.assertFailedCheck(p, "best_practices_catalog", "ledger")

    def test_R7b_valid_ledger_path_is_committed(self):
        """R7 の対: ledger を正しい path にした index.json の変更は commit される。"""
        idx = read_json(self.root, INDEX)
        idx["ledger"] = LEDGER
        idx["note"] = "試験"
        write_json(self.root, INDEX, idx)
        git(self.root, "add", "--", INDEX)
        self.assertCommitted(git_commit(self.root, "-m", "x"))

    @unittest.skipIf(git_version() < (2, 42), "git worktree add --orphan は git 2.42 以上の機能（R9 は skip）")
    def test_R9_first_commit_without_head_is_checked_against_empty_tree(self):
        """R9 HEAD の無い最初の commit でも、空の木と比べて検査する。"""
        wt = Path(tempfile.mkdtemp(dir=str(self.tmp), prefix="wt-")) / "wt"
        git(self.root, "worktree", "add", "-q", "--orphan", "-b", "fresh", str(wt))

        def cleanup():
            git(self.root, "worktree", "remove", "--force", str(wt), check=False)
            git(self.root, "worktree", "prune", check=False)
            git(self.root, "branch", "-D", "fresh", check=False)
        self.addCleanup(cleanup)
        idx = json.loads(json.dumps(self.index))
        for c in idx["catalogs"]:
            if c["id"] == "version-control":
                c["path"] = GENERAL_X
        write_json(wt, INDEX, idx)
        write(wt, idx["ledger"], self.files[idx["ledger"]])
        write(wt, AGG, self.files[AGG])
        for rel, data in self.files.items():
            if rel.startswith(AP_DIR + "/"):
                write(wt, rel, data)
        data = json.loads(self.files[VC].decode("utf-8-sig"))
        del data["practices"][0]["evidence"]
        write_json(wt, GENERAL_X, data)
        git(wt, "add", "--", ".")
        p = git_commit(wt, "-m", "x")
        self.assertNotEqual(p.returncode, 0, "commit が通った: " + p.stdout + p.stderr)
        self.assertIsNone(head(wt), "wt に commit が作られた")
        self.assertFailedCheck(p, "best_practices_catalog", "evidence")

    def test_R5a_index_json_removed_from_index_is_blocked(self):
        """R5 index.json を index から消した commit は止まる（作業ツリーには残る）。"""
        git(self.root, "rm", "-q", "--cached", "--", INDEX)
        p = git_commit(self.root, "-m", "x")
        self.assertBlocked(p)
        self.assertFailedCheck(p, "best_practices_catalog", "index.json")

    def test_R5b_index_json_restored_is_committed(self):
        """R5 の対: index.json を index に戻す（正しい内容で直す）と commit される。"""
        git(self.root, "rm", "-q", "--cached", "--", INDEX)
        idx = read_json(self.root, INDEX)
        idx["note"] = "試験"
        write_json(self.root, INDEX, idx)
        git(self.root, "add", "--", INDEX)
        self.assertCommitted(git_commit(self.root, "-m", "x"))

    def test_R6_anthropic_check_reads_the_copy(self):
        """R6 anthropic の検査は写しを読む（作業ツリーの壊れた集約を読まない）。"""
        rel = self.touch_principle()
        other = Path(tempfile.mkdtemp(dir=str(self.tmp), prefix="agg-"))
        r = subprocess.run([sys.executable, "-S", str(self.root / SCRIPTS["anthropic"]), str(self.root / AP_DIR),
                            "--render", str(other / "agg.json")], capture_output=True, text=True, env=base_env())
        self.assertEqual(r.returncode, 0, r.stderr)
        sha = git(self.root, "hash-object", "-w", str(other / "agg.json")).stdout.strip()
        git(self.root, "update-index", "--cacheinfo", f"100644,{sha},{AGG}")
        git(self.root, "add", "--", rel)
        with open(self.root / AGG, "ab") as f:
            f.write(b"x")
        self.assertCommitted(git_commit(self.root, "-m", "x"))


# =====================================================================================
# 4.3 stub の検査を使う結合の試験（E 系。fixture K-stub）
# =====================================================================================
class StubBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = new_tmp()
        cls.ctl = cls.tmp / "ctl"
        cls.ctl.mkdir()
        cls.root = cls.tmp / "repo"
        cls.base = build_repo(cls.root, kstub_files(cls.ctl))
        cls.ensure_result = ensure(cls.root)   # Red では入らない（合否は I1 で見る）

    @classmethod
    def tearDownClass(cls):
        rmtree_force(cls.tmp)

    def setUp(self):
        self.reset()
        self.addCleanup((self.ctl / "pid").unlink, True)  # gate が止め損ねた hang の stub を、試験の後まで残さない

    def reset(self):
        git(self.root, "worktree", "prune")
        git(self.root, "reset", "-q", "--hard", self.base)
        git(self.root, "clean", "-fdq")
        for f in self.ctl.iterdir():
            f.unlink()

    # --- 道具 ---
    def mode(self, name, m):
        (self.ctl / ("STUB_" + name)).write_text(m, encoding="utf-8")

    def calls(self):
        return read_calls(self.ctl)

    def starts(self, name):
        return [json.loads(line.split(" start ", 1)[1]) for line in self.calls() if line.startswith(name + " start ")]

    def timed_out_while_running(self, commit):
        """検査が動いている間に時間切れになるまで、上限を延ばしてやり直し、その commit の結果を返す。

        負荷が高いと、git の呼び出しと python の起動だけで上限を使い切り、検査が動く前に時間切れになる。commit は上限の秒を受け取る。
        """
        for sec in ("8", "30", "90"):
            self.reset()
            self.mode("best_practices", "hang")
            got = commit(sec)
            pid = self.ctl / "pid"
            if pid.exists() and pid.read_text(encoding="utf-8"):
                return got
        self.fail("上限 90 秒でも、検査が動く前に時間切れになった")

    def change(self, rel, cwd=None, text=None):
        cwd = cwd or self.root
        p = Path(cwd) / rel
        old = p.read_text(encoding="utf-8") if p.exists() else ""
        write(cwd, rel, text if text is not None else (old.rstrip("\n").rstrip("}") + ', "t": %d}\n' % time.time_ns()
                                                       if old.strip().endswith("}") else old + "changed\n"))
        git(cwd, "add", "--", rel)

    def worktree(self, branch, start=None):
        wt = Path(tempfile.mkdtemp(dir=str(self.tmp), prefix="wt-")) / "wt"
        git(self.root, "worktree", "add", "-q", "-b", branch, str(wt), start or self.base)

        def cleanup():
            git(self.root, "worktree", "remove", "--force", str(wt), check=False)
            git(self.root, "worktree", "prune", check=False)
            git(self.root, "branch", "-D", branch, check=False)
        self.addCleanup(cleanup)
        return wt

    def assertBlocked(self, p, before, cwd=None):
        self.assertNotEqual(p.returncode, 0, "commit が通った: " + p.stdout + p.stderr)
        self.assertEqual(head(cwd or self.root), before, "HEAD が変わった")

    def assertCommitted(self, p, before, cwd=None):
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotEqual(head(cwd or self.root), before, "commit が作られていない")

    def assertFailedCheck(self, p, name):
        self.assertIn(name, p.stderr)
        self.assertIn("通らない", p.stderr)
        self.assertNotIn("評価できない", p.stderr)


class StubChecks(StubBase):
    # --- 手順（E11 でも使う） ---
    def proc_e5(self):
        self.mode("best_practices", "fail")
        self.change(GENERAL_X)
        return git_commit(self.root, "-m", "x"), self.base

    def proc_e6(self, kind, timeout="8"):
        before = self.base
        env = None
        if kind == "a":
            self.mode("best_practices", "crash")
        elif kind == "b":
            self.mode("best_practices", "hang")
            env = {"CATALOG_GATE_TIMEOUT_SEC": timeout}
        elif kind == "c":
            git(self.root, "rm", "-q", "--", SCRIPTS["best_practices"])
            commit_nohook(self.root, "-m", "rm script")
            before = head(self.root)
        elif kind == "d":
            src = (self.root / GATE_REL).read_text(encoding="utf-8")
            patch = '\n\ndef assign_checks(*_a, **_k):\n    raise RuntimeError("boom")\n\n\n'
            marker = '\nif __name__ == "__main__":'
            src = src.replace(marker, patch + marker.lstrip("\n"), 1) if marker in src else src + patch
            write(self.root, GATE_REL, src)
            git(self.root, "add", "--", GATE_REL)
            commit_nohook(self.root, "-m", "boom")
            before = head(self.root)
        self.change(GENERAL_X)
        return git_commit(self.root, "-m", "x", env=env), before

    def proc_e7(self):
        self.change("README.md")
        return git_commit(self.root, "-m", "x", env={"CATALOG_GATE_PYTHON": str(self.tmp / "nopy" / "python9")}), \
            self.base

    def proc_e7b(self):
        self.change("README.md")
        return git_commit(self.root, "-m", "x", env={"CATALOG_GATE_PYTHON": "true"}), self.base

    def proc_e7c(self):
        d = Path(tempfile.mkdtemp(dir=str(self.tmp), prefix="py-"))
        wrapper = d / "python3.11"
        wrapper.write_bytes(('#!/bin/sh\nexec "%s" "$@"\n' % Path(sys.executable).as_posix()).encode("utf-8"))
        os.chmod(wrapper, 0o755)
        self.mode("best_practices", "fail")
        self.change(GENERAL_X)
        return git_commit(self.root, "-m", "x", env={"CATALOG_GATE_PYTHON": str(wrapper)}), self.base

    def proc_e8a(self):
        git(self.root, "rm", "-q", "--", GATE_REL)
        commit_nohook(self.root, "-m", "rm gate")
        before = head(self.root)
        self.change("README.md")
        return git_commit(self.root, "-m", "x"), before

    # --- 試験 ---
    def test_E1_non_catalog_commit_starts_no_check(self):
        """E1 カタログに触れない commit では、どの検査も起動しない（A2）。"""
        for n in SCRIPTS:
            self.mode(n, "fail")
        self.change("README.md")
        self.change(LEDGER, text='{"items": [1]}\n')
        self.assertCommitted(git_commit(self.root, "-m", "x"), self.base)
        self.assertEqual(self.calls(), [])

    def test_E2_general_starts_best_practices_on_copy(self):
        """E2 general の下を stage した時は best_practices だけを写しに対して起動する。"""
        self.change(GENERAL_X)
        git_commit(self.root, "-m", "x")
        bp = self.starts("best_practices")
        self.assertEqual(len(bp), 1, self.calls())
        self.assertEqual(self.starts("anthropic"), [])
        self.assertEqual(self.starts("doc_practices"), [])
        argv = bp[0]
        self.assertIn("--root", argv)
        r = argv[argv.index("--root") + 1]
        self.assertNotEqual(os.path.normcase(os.path.realpath(r)), os.path.normcase(os.path.realpath(self.root)))
        self.assertTrue(Path(r).name.startswith("catalog-gate-") and not Path(r).name.startswith("catalog-gate-body-"),
                        r)

    def test_E3_principles_start_anthropic_and_best_practices_on_copy(self):
        """E3 anthropic-principles を stage した時は anthropic と best_practices を写しのパスで起動する。"""
        self.change(AP_A)
        git_commit(self.root, "-m", "x")
        self.assertEqual(len(self.starts("best_practices")), 1, self.calls())
        an = self.starts("anthropic")
        self.assertEqual(len(an), 1, self.calls())
        paths = [a for a in an[0] if not a.startswith("--")]
        self.assertTrue(paths, an[0])
        for a in paths:
            self.assertTrue(in_copy(a), a)

    def test_E4_registered_path_outside_shared_starts_doc_practices(self):
        """E4 catalogs[].path が指す _shared の外のファイルでも起動し、doc-practices なら doc_practices も写しのパスで起動する。"""
        self.change(DOC)
        git_commit(self.root, "-m", "x")
        self.assertEqual(len(self.starts("best_practices")), 1, self.calls())
        dp = self.starts("doc_practices")
        self.assertEqual(len(dp), 1, self.calls())
        paths = [a for a in dp[0] if a != "check" and not a.startswith("--")]
        self.assertTrue(paths, dp[0])
        for a in paths:
            self.assertTrue(in_copy(a), a)

    def test_E5_failed_check_blocks_and_names_command(self):
        """E5 検査が失敗すると止め、次の操作のコマンドを書く。"""
        p, before = self.proc_e5()
        self.assertBlocked(p, before)
        self.assertIn("[catalog-gate]", p.stderr)
        self.assertIn("best_practices_catalog.py check", p.stderr)
        self.assertFailedCheck(p, "best_practices_catalog")

    def test_E6a_crash_is_not_evaluable(self):
        """E6 (a) 検査が exit 3 で落ちると評価できないとして止める（A4）。"""
        p, before = self.proc_e6("a")
        self.assertBlocked(p, before)
        self.assertIn("評価できない", p.stderr)
        self.assertIn("終了コード 3", p.stderr)

    def test_E6b_timeout_is_not_evaluable(self):
        """E6 (b) 検査が動いている間の時間切れは止める（A4）。"""
        p, before = self.timed_out_while_running(lambda sec: self.proc_e6("b", sec))
        self.assertBlocked(p, before)
        self.assertIn("時間切れ", p.stderr)

    def test_E6c_missing_check_script_is_not_evaluable(self):
        """E6 (c) HEAD に検査の script が無い時は止め、script のパスを書く（A4）。"""
        p, before = self.proc_e6("c")
        self.assertBlocked(p, before)
        self.assertIn(SCRIPTS["best_practices"], p.stderr)
        self.assertIn("評価できない", p.stderr)

    def test_E6d_unexpected_exception_in_body_is_not_evaluable(self):
        """E6 (d) 本体の予期しない例外は評価できないとして止める（A4）。"""
        p, before = self.proc_e6("d")
        self.assertBlocked(p, before)
        self.assertIn("評価できない", p.stderr)
        self.assertIn("RuntimeError", p.stderr)

    def test_E21_entry_stops_when_rev_parse_fails(self):
        """E21 入口は git rev-parse に失敗したら止める（git の repo でないディレクトリで直接起動）。"""
        d = Path(tempfile.mkdtemp(dir=str(self.tmp), prefix="nogit-"))
        p = subprocess.run([BASH, str(ENTRY)], cwd=str(d), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=base_env({"GIT_CEILING_DIRECTORIES": str(self.tmp)}))
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("[catalog-gate]", p.stderr)
        self.assertIn("評価できない", p.stderr)

    def test_E7_missing_python_blocks_even_non_catalog_commit(self):
        """E7 python が無い時は止める（カタログに触れない commit も。限界 17）。"""
        p, before = self.proc_e7()
        self.assertBlocked(p, before)
        self.assertIn("python が無い", p.stderr)

    def test_E7b_seam_rejects_non_python_name(self):
        """E7b 継ぎ目は python でない名前を受け付けない（継ぎ目が hook を外す道にならない）。"""
        p, before = self.proc_e7b()
        self.assertBlocked(p, before)
        self.assertIn("[catalog-gate]", p.stderr)
        self.assertIn("python", p.stderr)
        self.assertIn("評価できない", p.stderr)

    def test_E7c_seam_accepts_python3_N_name(self):
        """E7c 継ぎ目は python3.N の名前を受け付ける。"""
        p, before = self.proc_e7c()
        self.assertBlocked(p, before)
        self.assertFailedCheck(p, "best_practices_catalog")

    def test_E22_uncommitted_body_in_worktree_is_not_used(self):
        """E22 作業ツリーの本体が書きかけでも HEAD の版で判定する。"""
        write(self.root, GATE_REL, "import sys\nsys.exit(0)\n")
        self.mode("best_practices", "fail")
        self.change(GENERAL_X)
        p = git_commit(self.root, "-m", "x")
        self.assertBlocked(p, self.base)
        self.assertTrue(self.starts("best_practices"), "best_practices が起動していない")
        self.assertFailedCheck(p, "best_practices_catalog")

    def test_E8a_missing_body_blocks_where_registry_exists(self):
        """E8 (a) main の HEAD に catalog_gate.py が無い時、登録簿のある作業ツリーでは止める。"""
        p, before = self.proc_e8a()
        self.assertBlocked(p, before)
        self.assertIn("catalog_gate.py", p.stderr)
        self.assertIn("main で commit", p.stderr)

    def test_E8_b_missing_body_passes_without_registry(self):
        """E8 (b) main の HEAD に catalog_gate.py が無く、登録簿も無い作業ツリーでは通す。"""
        git(self.root, "rm", "-q", "--", GATE_REL)
        commit_nohook(self.root, "-m", "rm gate")
        git(self.root, "rm", "-q", "-r", "--", INDEX, AP_DIR)
        commit_nohook(self.root, "-m", "rm registry")
        before = head(self.root)
        self.change("README.md")
        self.assertCommitted(git_commit(self.root, "-m", "x"), before)

    def old_branch_worktree(self):
        wt = self.worktree("old")
        git(wt, "rm", "-q", "--", GATE_REL)
        commit_nohook(wt, "-m", "rm gate")
        return wt, head(wt)

    def test_E8b_a_old_branch_worktree_non_catalog_commit_passes(self):
        """E8b (a) catalog_gate.py を持たない古い branch の worktree でも、カタログに触れない commit は通す。"""
        wt, before = self.old_branch_worktree()
        self.change("README.md", cwd=wt)
        self.assertCommitted(git_commit(wt, "-m", "x"), before, cwd=wt)
        self.assertEqual(self.calls(), [])

    def test_E8b_b_old_branch_worktree_catalog_commit_uses_main_body(self):
        """E8b (b) 古い branch の worktree のカタログの commit は、main の本体が worktree の index の写しを検査して止める。"""
        wt, before = self.old_branch_worktree()
        self.mode("best_practices", "fail")
        self.change(GENERAL_X, cwd=wt)
        p = git_commit(wt, "-m", "x")
        self.assertBlocked(p, before, cwd=wt)
        self.assertTrue(self.starts("best_practices"), "best_practices が起動していない")
        self.assertFailedCheck(p, "best_practices_catalog")

    def test_E9_timed_out_child_is_killed_and_temp_dirs_removed(self):
        """E9 時間切れの子のプロセスを終わらせ、一時ディレクトリを消す（E2・E5 も同じ置き場で確かめる）。"""
        d = Path(tempfile.mkdtemp(dir=str(self.tmp), prefix="tmpd-"))
        env = {"TMP": d.as_posix(), "TEMP": d.as_posix(), "TMPDIR": d.as_posix()}

        def commit(sec):
            self.change(GENERAL_X)
            return git_commit(self.root, "-m", "x", env=dict(env, CATALOG_GATE_TIMEOUT_SEC=sec))
        p = self.timed_out_while_running(commit)
        self.assertFalse(alive(int((self.ctl / "pid").read_text(encoding="utf-8"))), "時間切れの子が残っている")
        self.assertBlocked(p, self.base)
        self.assertEqual(list(d.glob("catalog-gate-*")), [])
        # E2 と同じ手順
        self.reset()
        self.change(GENERAL_X)
        git_commit(self.root, "-m", "x", env=env)
        self.assertEqual(len(self.starts("best_practices")), 1, self.calls())
        self.assertEqual(list(d.glob("catalog-gate-*")), [])
        # E5 と同じ手順
        self.reset()
        self.mode("best_practices", "fail")
        self.change(GENERAL_X)
        self.assertBlocked(git_commit(self.root, "-m", "x", env=env), self.base)
        self.assertEqual(list(d.glob("catalog-gate-*")), [])

    def test_E10_partial_layout_without_inputs_passes(self):
        """E10 検査に要る入力が無い部分的な構成では、検査を起動せず止めない。"""
        git(self.root, "rm", "-q", "--", INDEX, AGG)
        commit_nohook(self.root, "-m", "partial")
        before = head(self.root)
        self.change(AP_A)
        self.change(GENERAL_X)
        self.assertCommitted(git_commit(self.root, "-m", "x"), before)
        self.assertEqual(self.calls(), [])

    def test_E11_block_messages_do_not_suggest_bypass(self):
        """E11 止めた時の文は回避を案内しない（E5〜E8 の手順）。"""
        procs = [("E5", self.proc_e5)] + [(f"E6{k}", (lambda k=k: self.proc_e6(k))) for k in "abcd"] + \
            [("E7", self.proc_e7), ("E7b", self.proc_e7b), ("E7c", self.proc_e7c), ("E8a", self.proc_e8a)]
        for name, proc in procs:
            with self.subTest(proc=name):
                self.reset()
                p, before = proc()
                self.assertBlocked(p, before)
                self.assertIn("[catalog-gate]", p.stderr)
                for w in FORBIDDEN:
                    self.assertNotIn(w, p.stderr)

    def test_E12_checks_run_concurrently(self):
        """E12 検査を同時に起動する。"""
        self.mode("best_practices", "meet2")  # 両方が動き始めるまで、どちらも終わらない
        self.mode("anthropic", "meet2")
        self.change(AP_A)
        p = git_commit(self.root, "-m", "x", env={"CATALOG_GATE_TIMEOUT_SEC": "90"})
        self.assertCommitted(p, self.base)
        self.assertEqual([len(self.starts(n)) for n in ("best_practices", "anthropic")], [1, 1], self.calls())

    def test_E13_non_ascii_catalog_name_starts_check(self):
        """E13 非 ASCII の名前のカタログでも起動する。"""
        self.change(JA)
        git_commit(self.root, "-m", "x")
        self.assertEqual(len(self.starts("best_practices")), 1, self.calls())

    def test_E14_moving_catalog_out_of_prefix_starts_check(self):
        """E14 カタログを接頭辞の外へ移す commit でも起動する。"""
        git(self.root, "mv", GENERAL_X, "docs/moved.json")
        git_commit(self.root, "-m", "x")
        self.assertEqual(len(self.starts("best_practices")), 1, self.calls())

    def test_E16_big_output_does_not_hang_and_is_failure(self):
        """E16 検査の出力が大きくても詰まらず、失敗として止める。"""
        self.mode("best_practices", "big")
        self.change(GENERAL_X)
        p = git_commit(self.root, "-m", "x", env={"CATALOG_GATE_TIMEOUT_SEC": "90"})  # 詰まれば、上限で切られて「時間切れ」になる
        self.assertBlocked(p, self.base)
        self.assertIn("通らない", p.stderr)
        self.assertNotIn("時間切れ", p.stderr)
        runs = re.findall(r"Z+", p.stderr)
        self.assertLessEqual(max((len(r) for r in runs), default=0), 700)

    def test_E17_copy_dir_absolute_path_is_masked(self):
        """E17 写しのディレクトリの絶対パスを出さない。"""
        self.mode("best_practices", "leak")
        self.change(GENERAL_X)
        p = git_commit(self.root, "-m", "x")
        self.assertBlocked(p, self.base)
        leak = self.ctl / "leak.json"
        self.assertTrue(leak.exists(), "stub が起動されていない")
        for form in json.loads(leak.read_text(encoding="utf-8")):
            self.assertNotIn(form, p.stderr)
        self.assertIn("<写し>", p.stderr)

    def test_E18_worktree_commit_is_checked(self):
        """E18 worktree の commit にも効く（common dir の hooks/pre-commit が動く）。"""
        wt = self.worktree("wt18")
        self.mode("best_practices", "fail")
        self.change(GENERAL_X, cwd=wt)
        p = git_commit(wt, "-m", "x")
        self.assertBlocked(p, self.base, cwd=wt)
        self.assertTrue(self.starts("best_practices"), "best_practices が起動していない")
        self.assertFailedCheck(p, "best_practices_catalog")

    def test_E19_amend_is_checked(self):
        """E19 --amend の commit も検査する。"""
        self.mode("best_practices", "fail")
        self.change(GENERAL_X)
        p = git_commit(self.root, "--amend", "-m", "x")
        self.assertBlocked(p, self.base)
        self.assertTrue(self.starts("best_practices"), "best_practices が起動していない")
        self.assertFailedCheck(p, "best_practices_catalog")

    def test_E19b_amend_without_staged_changes_starts_no_check(self):
        """E19b stage した物の無い --amend は検査を起動しない。"""
        self.mode("best_practices", "fail")
        self.assertCommitted(git_commit(self.root, "--amend", "-m", "y"), self.base)
        self.assertEqual(self.calls(), [])


class StubOldMainCommit(unittest.TestCase):
    """E23・E23b: main の作業ツリーが catalog_gate.py の無い古い commit を指す間（K-stub と別の一時 repo）。"""

    def make(self, branch):
        tmp = new_tmp()
        self.addCleanup(rmtree_force, tmp)
        ctl = tmp / "ctl"
        ctl.mkdir()
        self.ctl = ctl
        root = tmp / "repo"
        init_repo(root, branch)
        write(root, "README.md", "old\n")
        git(root, "add", "--", "README.md")
        commit_nohook(root, "-m", "old")
        old = head(root)
        for rel, data in kstub_files(ctl).items():
            write(root, rel, data)
        git(root, "add", "--", ".")
        commit_nohook(root, "-m", "base")
        base = head(root)
        ensure(root)
        git(root, "checkout", "-q", "--detach", old)
        wt = tmp / "wtb"
        git(root, "worktree", "add", "-q", "-b", "wtb", str(wt), base)

        def cleanup():
            git(root, "worktree", "remove", "--force", str(wt), check=False)
            git(root, "worktree", "prune", check=False)
        self.addCleanup(cleanup)
        return root, wt, base

    def first(self, branch):
        _root, wt, base = self.make(branch)
        write(wt, "README.md", "changed\n")
        git(wt, "add", "--", "README.md")
        p = git_commit(wt, "-m", "x")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotEqual(head(wt), base)

    def second(self, branch):
        _root, wt, base = self.make(branch)
        (self.ctl / "STUB_best_practices").write_text("fail", encoding="utf-8")
        write(wt, GENERAL_X, '{"v": 2}\n')
        git(wt, "add", "--", GENERAL_X)
        p = git_commit(wt, "-m", "x")
        self.assertNotEqual(p.returncode, 0, "commit が通った: " + p.stdout + p.stderr)
        self.assertEqual(head(wt), base)
        self.assertIn("best_practices_catalog", p.stderr)
        self.assertIn("通らない", p.stderr)
        self.assertNotIn("評価できない", p.stderr)

    def test_E23_1_non_catalog_commit_passes_with_main_branch_body(self):
        """E23 1 つ目: main の作業ツリーが古い commit を指す間も、カタログに触れない commit は通る。"""
        self.first("main")

    def test_E23_2_catalog_commit_uses_main_branch_body(self):
        """E23 2 つ目: main の branch の本体で動き、失敗する検査で止める。"""
        self.second("main")

    def test_E23b_1_non_catalog_commit_passes_with_master_branch_body(self):
        """E23b 1 つ目: main の作業ツリーの HEAD にも main の branch にも無い時（master の branch）も通る。"""
        self.first("master")

    def test_E23b_2_catalog_commit_uses_master_branch_body(self):
        """E23b 2 つ目: master の branch の本体で動き、失敗する検査で止める。"""
        self.second("master")


class ExistingHooks(unittest.TestCase):
    def test_E20_existing_pretooluse_ledger_gate_tests_still_pass(self):
        """E20 既存の PreToolUse の hook は変わらない（test_pre_git_ledger_gate.py の J3〜J3l が全部 PASS）。"""
        names = re.findall(r"def (test_J3\w*)", LEDGER_GATE_TEST.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(names), 12, names)
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        p = subprocess.run([sys.executable, "-S", str(LEDGER_GATE_TEST), "-v", "-k", "test_J3"], cwd=str(REPO),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        m = re.search(r"Ran (\d+) test", p.stderr)
        self.assertIsNotNone(m, p.stderr)
        self.assertEqual(int(m.group(1)), len(names), p.stderr)


# =====================================================================================
# 4.4 入れ方の試験（I 系）
# =====================================================================================
class Install(unittest.TestCase):
    def setUp(self):
        self.tmp = new_tmp()
        self.addCleanup(rmtree_force, self.tmp)
        self.ctl = self.tmp / "ctl"
        self.ctl.mkdir()
        self.root = self.tmp / "repo"
        self.base = build_repo(self.root, kstub_files(self.ctl))

    @property
    def hook(self):
        return self.root / ".git" / "hooks" / "pre-commit"

    def nongit(self):
        d = Path(tempfile.mkdtemp(dir=str(self.tmp), prefix="nogit-"))
        return d, {"GIT_CEILING_DIRECTORIES": str(self.tmp)}

    def test_I1_ensure_installs_entry_and_second_run_keeps_it(self):
        """I1 ensure は入口を入れ、2 回目は何もしない。"""
        p = ensure(self.root)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        want = entry_head_bytes(self.root)
        self.assertTrue(self.hook.exists())
        got = self.hook.read_bytes()
        self.assertEqual(got, want)
        self.assertNotIn(b"\r\n", got)
        if os.name != "nt":   # NTFS では Python の st_mode に実行の属性が出ない
            self.assertTrue(self.hook.stat().st_mode & 0o111)
        p2 = ensure(self.root)
        self.assertEqual(p2.returncode, 0, p2.stdout + p2.stderr)
        self.assertEqual(self.hook.read_bytes(), want)

    def test_I2_foreign_pre_commit_is_not_overwritten(self):
        """I2 別の pre-commit は上書きしない。"""
        foreign = b"#!/bin/sh\necho foreign\n"
        self.hook.parent.mkdir(parents=True, exist_ok=True)
        self.hook.write_bytes(foreign)
        p = ensure(self.root)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertEqual(self.hook.read_bytes(), foreign)
        s = cli("hook-status", root=self.root)
        self.assertEqual(s.returncode, 3, s.stdout + s.stderr)
        self.assertIn("別の pre-commit", s.stdout + s.stderr)

    def test_I3_core_hooks_path_repo_is_not_written(self):
        """I3 core.hooksPath を使う repo では書き込まない。"""
        git(self.root, "config", "core.hooksPath", "h")
        p = ensure(self.root)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertFalse((self.root / "h" / "pre-commit").exists())

    def test_I4a_session_start_silent_without_registry(self):
        """I4 (a) SessionStart は登録簿の無い repo では何も出さず 0 で終わる。"""
        plain = self.tmp / "plain"
        build_repo(plain, {"README.md": "hello\n"})
        p = cli("hook", "session-start", root=plain)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), "")

    def test_I4b_session_start_reports_disabled_hook(self):
        """I4 (b) 無効な時（別の pre-commit がある）は 1 行知らせ、0 で終わる。"""
        self.hook.parent.mkdir(parents=True, exist_ok=True)
        self.hook.write_bytes(b"#!/bin/sh\necho foreign\n")
        p = cli("hook", "session-start", root=self.root)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("pre-commit hook が無効", p.stdout)

    def test_I4c_session_start_outside_git_ends_with_zero(self):
        """I4 (c) git の repo でないディレクトリでも 0 で終わる。"""
        d, env = self.nongit()
        p = cli("hook", "session-start", root=d, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_I6a_hook_status_is_zero_after_ensure(self):
        """I6 (a) I1 の後に hook-status は 0。"""
        ensure(self.root)
        p = cli("hook-status", root=self.root)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_I6b_outside_git_hook_status_and_ensure_return_2(self):
        """I6 (b) git の repo でないディレクトリで hook-status と ensure はどちらも 2。"""
        d, env = self.nongit()
        self.assertEqual(cli("hook-status", root=d, env=env).returncode, 2)
        self.assertEqual(cli("ensure", root=d, env=env).returncode, 2)

    def test_I6c_ensure_from_worktree_copies_main_head_entry(self):
        """I6 (c) worktree を ROOT にした ensure は、main の HEAD の版の入口を写す。"""
        wt = Path(tempfile.mkdtemp(dir=str(self.tmp), prefix="wt-")) / "wt"
        git(self.root, "worktree", "add", "-q", "-b", "wtc", str(wt))
        self.addCleanup(lambda: (git(self.root, "worktree", "remove", "--force", str(wt), check=False),
                                 git(self.root, "worktree", "prune", check=False)))
        write(wt, ENTRY_REL, f"#!/usr/bin/env bash\n{MARK}\necho worktree-edit\n")
        write(self.root, ENTRY_REL, f"#!/usr/bin/env bash\n{MARK}\necho main-edit\n")
        p = ensure(wt)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.hook.read_bytes(), entry_head_bytes(self.root, self.base))

    def test_I6d_ensure_without_entry_in_head_returns_3(self):
        """I6 (d) HEAD に入口が無い repo では ensure は 3 で書かない。"""
        git(self.root, "rm", "-q", "--", ENTRY_REL)
        commit_nohook(self.root, "-m", "rm entry")
        p = ensure(self.root)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertFalse(self.hook.exists())

    def detached_old(self):
        """main の作業ツリーを catalog_gate.py の無い古い commit（入口は古い版）に detach した repo を作る。"""
        root = self.tmp / "old-repo"
        init_repo(root)
        write(root, "README.md", "old\n")
        write(root, ENTRY_REL, f"#!/usr/bin/env bash\n{MARK}\necho old-entry\n")
        git(root, "add", "--", ".")
        commit_nohook(root, "-m", "old")
        old = head(root)
        for rel, data in kstub_files(self.ctl).items():
            write(root, rel, data)
        git(root, "add", "--", ".")
        commit_nohook(root, "-m", "base")
        main_sha = head(root)
        git(root, "checkout", "-q", "--detach", old)
        return root, main_sha

    def test_I6f_hook_status_names_main_branch_commit(self):
        """I6 (f) main の作業ツリーが古い commit を指す時、hook-status は main の branch の commit の短い sha を出す。"""
        root, main_sha = self.detached_old()
        p = cli("hook-status", root=root)
        self.assertIn(main_sha[:7], p.stdout + p.stderr)

    def test_I6f_ensure_copies_main_branch_entry(self):
        """I6 (f) 同じ状態で ensure は main の branch の版の入口を写す。"""
        root, main_sha = self.detached_old()
        p = ensure(root)
        hook = root / ".git" / "hooks" / "pre-commit"
        self.assertTrue(hook.exists(), p.stdout + p.stderr)
        self.assertEqual(hook.read_bytes(), entry_head_bytes(root, main_sha))

    def test_I6e_chained_hooks_path_status_is_zero(self):
        """I6 (e) 別の pre-commit の中に入口を呼ぶ行を書いた状態（chained）で hook-status は 0。"""
        git(self.root, "config", "core.hooksPath", "h")
        write(self.root, "h/pre-commit", '#!/bin/sh\nbash .claude/hooks/git-pre-commit-catalog.sh "$@" || exit 1\n')
        p = cli("hook-status", root=self.root)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    # ---- git の設定で hook の置き場が変わる時（CR-119 の 2 回目）----
    CALLS = '#!/bin/sh\nbash .claude/hooks/git-pre-commit-catalog.sh "$@" || exit 1\n'
    OTHER = "#!/bin/sh\nexit 0\n"
    WHY = "無効: git の設定で決まる hook の置き場の一部で"

    def linked(self, name="w"):
        """別の作業ツリーを足す。"""
        wt = self.tmp / name
        git(self.root, "worktree", "add", "-q", "--detach", str(wt))
        return wt

    def assertStatus(self, want, root=None):
        p = cli("hook-status", root=root or self.root)
        self.assertEqual(p.returncode, want, p.stdout + p.stderr)

    def assertEnsure(self, want, root=None):
        p = ensure(root or self.root)
        self.assertEqual(p.returncode, want, p.stdout + p.stderr)

    def test_I7_empty_hooks_path_is_inactive(self):
        """I7 core.hooksPath が空だと git は .git/hooks を使わないので、有効と答えない。"""
        self.assertEnsure(0)
        installed = self.hook.read_bytes()
        git(self.root, "config", "core.hooksPath", "")
        self.assertStatus(3)
        self.assertEnsure(3)
        self.assertEqual(self.hook.read_bytes(), installed)
        s = cli("hook", "session-start", root=self.root)
        self.assertEqual(s.returncode, 0, s.stderr)
        self.assertIn(self.WHY, s.stdout)
        self.assertIn(self.WHY, cli("hook-status", root=self.root).stdout)
        self.hook.unlink()
        self.assertEnsure(3)
        self.assertEqual(self.hook.read_bytes(), installed)   # 書くことは今と同じ

    def test_I8_relative_hooks_path_checks_every_worktree(self):
        """I8 相対の core.hooksPath は、作業ツリーの全部で呼ぶ時だけ有効。"""
        wt = self.linked()
        git(self.root, "config", "core.hooksPath", "h")
        write(self.root, "h/pre-commit", self.CALLS)
        with self.subTest("main にだけある"):
            self.assertStatus(3)
            self.assertEnsure(3)
        write(wt, "h/pre-commit", self.CALLS)
        with self.subTest("両方にある"):
            self.assertStatus(0)
            self.assertEnsure(0)
        write(wt, "h/pre-commit", self.OTHER)
        with self.subTest("別の作業ツリーの hook が呼ばない"):
            self.assertStatus(3)
        write(wt, "h/pre-commit", self.CALLS)
        (self.root / "h" / "pre-commit").unlink()
        with self.subTest("別の作業ツリーにだけある"):
            self.assertStatus(3)
            self.assertEnsure(3)
            self.assertFalse(self.hook.exists())
        write(self.root, "h/pre-commit", self.CALLS)
        (wt / "h" / "pre-commit").unlink()
        with self.subTest("別の作業ツリーから消した"):
            self.assertStatus(3)
        rmtree_force(wt)
        with self.subTest("消した作業ツリーは見ない"):
            self.assertStatus(0)

    def test_I9_worktree_config_is_checked(self):
        """I9 別の作業ツリーだけが持つ置き場も見る。"""
        wt = self.linked()
        hooks = self.tmp / "own"
        git(self.root, "config", "extensions.worktreeConfig", "true")
        git(wt, "config", "--worktree", "core.hooksPath", hooks.as_posix())
        write(hooks, "pre-commit", self.OTHER)
        with self.subTest("呼ばない・入口が無い・root は別の作業ツリー"):
            self.assertEnsure(3, wt)
            self.assertFalse(self.hook.exists())
        with self.subTest("呼ばない・入口が無い・root は main"):
            self.assertEnsure(3)
            self.assertEqual(self.hook.read_bytes(), entry_head_bytes(self.root))   # 書くことは今と同じ
        for label, root in (("main", self.root), ("別の作業ツリー", wt)):
            with self.subTest("呼ばない・入口がある", root=label):
                self.hook.write_bytes(entry_head_bytes(self.root))
                self.assertStatus(3, root)
        write(hooks, "pre-commit", self.CALLS)
        self.hook.unlink()
        with self.subTest("呼ぶ・入口が無い・root は別の作業ツリー"):
            self.assertEnsure(3, wt)
            self.assertFalse(self.hook.exists())
        with self.subTest("呼ぶ・入口が無い・root は main"):
            self.assertEnsure(0)
            self.assertStatus(0, wt)
        self.hook.write_bytes(self.OTHER.encode())
        for label, root in (("main", self.root), ("別の作業ツリー", wt)):
            with self.subTest("呼ぶ・.git/hooks は別の hook", root=label):
                self.assertStatus(3, root)

    def test_I10_git_failure_is_not_judged(self):
        """I10 置き場を git に聞けない時は、有効とも無効とも答えない。"""
        m = cg()
        real = m._git_plain
        env = mock.patch.dict(os.environ, base_env(), clear=True)   # 端末の git の設定を読ませない
        env.start()
        self.addCleanup(env.stop)
        self.assertEnsure(0)
        wt = self.linked()
        write(self.root, "h/pre-commit", self.CALLS)
        write(wt, "h/pre-commit", self.CALLS)

        def failing(kind):
            seen = []

            def fake(root, args, check=True):
                if "--get-regexp" in args:
                    seen.append(1)
                    if kind == "config":
                        return b"", 128
                hit = (kind == "place" and "--git-path" in args) or \
                      (kind == "one place" and "--git-path" in args and Path(root).name == wt.name) or (kind == "list" and args[0] == "worktree" and seen)
                if hit:
                    if check:
                        raise m._GitError("git が失敗（終了コード 128）")
                    return b"", 128
                return real(root, args, check)
            return fake

        for kind in ("config", "place", "one place", "list"):
            if kind == "place":
                git(self.root, "config", "core.hooksPath", "h")
            for core in (m.hook_status_core, m.ensure_core):
                with self.subTest(kind, core=core.__name__), mock.patch.object(m, "_git_plain", failing(kind)):
                    code, msg = core(self.root)
                    self.assertEqual(code, 2, msg)
        self.assertEqual(m.hook_status_core(self.root)[0], 0)   # 差し替えなければ有効
        with self.subTest("hook の本文を読めない"):
            hook = wt / "h" / "pre-commit"
            read = Path.read_bytes

            def unreadable(p):
                if os.path.realpath(p) == os.path.realpath(hook):
                    raise PermissionError("読めない")
                return read(p)
            with mock.patch.object(Path, "read_bytes", unreadable):
                for core in (m.hook_status_core, m.ensure_core):
                    code, msg = core(self.root)
                    self.assertEqual(code, 2, msg)
        with self.subTest("入口を入れた後に聞けない"):
            git(self.root, "config", "--unset", "core.hooksPath")
            self.hook.unlink()
            with mock.patch.object(m, "_git_plain", failing("config")):
                code, msg = m.ensure_core(self.root)
            self.assertEqual(code, 2, msg)
            self.assertTrue(self.hook.exists())

    def test_I11_working_setups_stay_active_and_unread_ones_stay_inactive(self):
        """I11 全部で呼ぶ設定は有効のまま。今 無効と答える形は無効のまま。"""
        wt = self.linked()
        hooks = self.tmp / "shared"
        write(hooks, "pre-commit", self.CALLS)
        with self.subTest("作業ツリーごとの設定の仕組みだけがある"):
            self.assertEnsure(0)
            git(self.root, "config", "extensions.worktreeConfig", "true")
            self.assertStatus(0)
            self.assertStatus(0, wt)
        with self.subTest("絶対パスの置き場 1 つを全部で使う"):
            git(self.root, "config", "core.hooksPath", hooks.as_posix())
            self.assertStatus(0)
            self.assertStatus(0, wt)
        with self.subTest("~/ で始まる"):
            home = self.tmp / "home"
            write(home, "hk/pre-commit", self.CALLS)
            env = {"HOME": str(home), "USERPROFILE": str(home)}
            git(self.root, "config", "core.hooksPath", "~/hk")
            place = git(self.root, "rev-parse", "--path-format=absolute", "--git-path", "hooks/pre-commit", env=env)
            self.assertTrue(Path(place.stdout.strip()).is_file(), place.stdout)   # git は展開する
            p = cli("hook-status", root=self.root, env=env)
            self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        with self.subTest("値の無い書き方"):
            git(self.root, "config", "--unset", "core.hooksPath")
            with open(self.root / ".git" / "config", "a", encoding="utf-8") as f:
                f.write("[core]\n\thooksPath\n")
            self.assertStatus(3)

    def test_I11b_submodule_with_absolute_hooks_path(self):
        """I11 submodule でも、絶対パスの置き場が呼ぶかで決まる。"""
        up = self.tmp / "up"
        build_repo(up, {"README.md": "up\n"})
        git(up, "-c", "protocol.file.allow=always", "submodule", "add", "-q", self.root.as_posix(), "sub")
        sub, hooks = up / "sub", self.tmp / "shared"
        git(sub, "config", "core.hooksPath", hooks.as_posix())
        write(hooks, "pre-commit", self.CALLS)
        self.assertStatus(0, sub)
        write(hooks, "pre-commit", self.OTHER)
        self.assertStatus(3, sub)
        self.assertEnsure(3, sub)
        self.assertFalse((up / ".git" / "modules" / "sub" / "hooks" / "pre-commit").exists())

    def test_I12_moved_worktree_is_asked_from_root(self):
        """I12 手で動かした作業ツリー（git の一覧のパスが古い）でも、そこを root にすればその置き場を見る。"""
        wt = self.linked()
        git(self.root, "config", "core.hooksPath", "h")
        write(self.root, "h/pre-commit", self.CALLS)
        moved = self.tmp / "moved"
        os.rename(wt, moved)
        with self.subTest("root は main"):
            self.assertStatus(0)
        with self.subTest("root は動かした先"):
            self.assertStatus(3, moved)

    def test_I5_settings_registers_session_start_hook(self):
        """I5 settings.json の SessionStart に登録がある。"""
        data = json.loads(SETTINGS.read_text(encoding="utf-8"))
        commands = [h.get("command", "") for grp in data.get("hooks", {}).get("SessionStart", [])
                    for h in grp.get("hooks", [])]
        self.assertTrue(any("session-start-catalog-gate.sh" in c for c in commands), commands)


if __name__ == "__main__":
    unittest.main()
