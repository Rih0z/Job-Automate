"""local_targets.py・git の pre-push hook の入口・2 つの Claude Code の hook の試験（local-targets v4）。

端末ローカルの監査・テスト対象（gitignore した .claude/local-targets.json）の名前が push されるのを、
git の pre-push hook で止める仕組みを確かめる。名前・パスはすべて架空のものだけを使う。
対応: 計画 .tmp/plans/2026-11-29-local-audit-targets-v4.md のテスト戦略（計 84 件）、.tmp/work/CR-198/plan.md（push の前の会社のアドレスの照合）、
.tmp/work/CR-118/design.md（hook が働いているかの見分け）。
実行: python .claude/hooks/test_local_targets.py
"""
import atexit
import bz2
import gzip
import io
import json
import lzma
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "local_targets.py"
ENTRY = HERE / "git-pre-push-local-targets.sh"
GATE = HERE / "pre-git-local-targets-gate.sh"
GITHOOKS_PRE_PUSH = HERE.parents[1] / ".githooks" / "pre-push"
SESSION = HERE / "session-start-local-targets.sh"
sys.path.insert(0, str(HERE))

FAKE = "Proj_x1"          # 架空の対象名（6 文字以上・数字と _ を含む → 既定の語）
SHORT = "zfoo"            # 英字だけで 5 文字以下 → 名前は語にしない
TERM = "SecretWord9"      # private_terms の架空の語
JA = "架空案件"            # 非 ASCII の語
ZERO = "0" * 40
MARK = "# local-targets pre-push v1"


def find_bash():
    for cand in ("C:/Program Files/Git/bin/bash.exe", "C:/Program Files (x86)/Git/bin/bash.exe"):
        if os.path.exists(cand):
            return os.path.normpath(cand)
    return shutil.which("bash") or "bash"


BASH = find_bash()


_GLOBAL_DIR = tempfile.mkdtemp()
atexit.register(shutil.rmtree, _GLOBAL_DIR, True)
GIT_GLOBAL_EMPTY = Path(_GLOBAL_DIR) / "gitconfig-empty"
GIT_GLOBAL_EMPTY.write_text("", encoding="utf-8")


def base_env(extra=None):
    e = dict(os.environ, GIT_CONFIG_GLOBAL=str(GIT_GLOBAL_EMPTY), GIT_CONFIG_NOSYSTEM="1", PYTHONUTF8="1", LOCAL_TARGETS_PYTHON=sys.executable,
             LOCAL_TARGETS_GATE_TIMEOUT_SEC="120", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
             GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    for k in ("CLAUDE_PROJECT_DIR", "LOCAL_TARGETS_TEST_RAISE", "LOCAL_TARGETS_SCRIPT", "GIT_DIR", "GIT_WORK_TREE"):
        e.pop(k, None)
    if extra:
        e.update(extra)
    return e


def git(cwd, *args, check=True, env=None):
    p = subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=str(cwd), capture_output=True,
                       text=True, encoding="utf-8", errors="replace", env=env or base_env())
    if check and p.returncode != 0:
        raise AssertionError(f"git {args}: {p.stderr}")
    return p


def lt():
    import local_targets  # noqa: 遅延 import（Red の段階では個々の試験が失敗する）
    return local_targets


def make_zip(entries):
    """entries: {name: bytes}。名前は ASCII で書く（cp932 の名前は patch_zip_name で後から差し替える）。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return buf.getvalue()


def patch_zip_name(data, placeholder, raw_name):
    """UTF-8 の印を付けずに、entry 名のバイト列を差し替える（同じ長さ。cp932 の日本語の entry 名を作るため）。"""
    assert len(placeholder) == len(raw_name)
    return data.replace(placeholder, raw_name)


def encrypt_flag(data):
    """zip の local header と central directory の暗号化の印（flag の bit 0）を立てる。"""
    b = bytearray(data)
    for sig, off in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        i = b.find(sig)
        while i != -1:
            b[i + off] |= 1
            i = b.find(sig, i + 4)
    return bytes(b)


def pdf_with_stream(filt, payload, extra=""):
    head = f"%PDF-1.4\n1 0 obj\n<< /Length {len(payload)} /Filter /{filt} {extra}>>\nstream\n".encode()
    return head + payload + b"\nendstream\nendobj\n%%EOF\n"


def png_predict(data, rowlen, bpp, filters):
    """PNG の predictor で符号化する（filters は行ごとの 0〜4 の列。足りなければ最後のものを繰り返す）。"""
    assert len(data) % rowlen == 0
    out, prev = bytearray(), bytes(rowlen)
    for r in range(len(data) // rowlen):
        row = data[r * rowlen:(r + 1) * rowlen]
        f = filters[min(r, len(filters) - 1)]
        enc = bytearray()
        for i, x in enumerate(row):
            a = row[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if f == 0:
                pred = 0
            elif f == 1:
                pred = a
            elif f == 2:
                pred = b
            elif f == 3:
                pred = (a + b) // 2
            else:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
            enc.append((x - pred) % 256)
        out.append(f)
        out += enc
        prev = row
    return bytes(out)


def rmtree_force(path):
    def writable(func, p, _exc):   # Windows では git の object が読み取り専用
        os.chmod(p, 0o700)
        func(p)
    shutil.rmtree(path, onerror=writable)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.root = self.tmp / "repo"
        self.root.mkdir()
        git(self.root, "init", "-q", "-b", "main")
        (self.root / ".claude" / "hooks").mkdir(parents=True)
        for src in (SCRIPT, ENTRY):           # 入口は common dir の親の script を使うので、一時 repo に写す
            if src.exists():
                shutil.copy2(src, self.root / ".claude" / "hooks" / src.name)
        (self.root / "README.md").write_text("hello\n", encoding="utf-8")
        git(self.root, "add", "README.md")
        git(self.root, "commit", "-q", "-m", "init")
        self.remote = self.tmp / "remote.git"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(self.remote))
        git(self.root, "remote", "add", "origin", str(self.remote))
        git(self.root, "push", "-q", "--no-verify", "origin", "main")
        self.t1 = self.tmp / "work" / FAKE
        self.t1.mkdir(parents=True)
        self.t2 = self.tmp / "work" / SHORT
        self.t2.mkdir(parents=True)

    def tearDown(self):
        rmtree_force(self.tmp)

    @property
    def cfg_path(self):
        return self.root / ".claude" / "local-targets.json"

    @property
    def hook_path(self):
        return self.root / ".git" / "hooks" / "pre-push"

    def ignore(self):
        gi = self.root / ".gitignore"
        text = gi.read_text(encoding="utf-8") if gi.exists() else ""
        if ".claude/local-targets.json" not in text:
            gi.write_text(text + ".claude/local-targets.json\n", encoding="utf-8")

    def write_cfg(self, targets=None, terms=None, raw=None):
        self.ignore()
        if raw is not None:
            self.cfg_path.write_text(raw, encoding="utf-8")
            return
        if targets is None:
            targets = [{"path": str(self.t1), "roles": ["audit", "test"]}]
        self.cfg_path.write_text(json.dumps({"schema": "local-targets/v1", "targets": targets,
                                             "private_terms": terms or []}), encoding="utf-8")

    def cli(self, *args, env=None, root=None):
        # -S: site-packages の .pth を読まない（読むと起動が重い端末がある。CR-235）
        return subprocess.run([sys.executable, "-S", str(SCRIPT), *args, "--root", str(root or self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env=base_env(env), cwd=str(root or self.root))

    def ready(self, **kw):
        """設定を書き、ensure で hook を入れる（exit 0 を確かめる）。"""
        self.write_cfg(**kw)
        p = self.cli("ensure")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def commit(self, name, text, msg="c", cwd=None):
        cwd = cwd or self.root
        p = Path(cwd) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        git(cwd, "add", "--", name)
        git(cwd, "commit", "-q", "-m", msg)

    def push(self, *args, cwd=None, env=None):
        return subprocess.run(["git", "push", *args], cwd=str(cwd or self.root), capture_output=True,
                              text=True, encoding="utf-8", errors="replace", env=base_env(env))

    def remote_ref(self, ref, remote=None):
        p = git(self.tmp, "--git-dir", str(remote or self.remote), "rev-parse", "--verify", "-q", ref, check=False)
        return p.stdout.strip() if p.returncode == 0 else None

    def assertBlocked(self, p, before, ref="refs/heads/main", remote=None):
        self.assertNotEqual(p.returncode, 0, "push が通った: " + p.stderr)
        self.assertEqual(self.remote_ref(ref, remote), before, "remote が変わった")

    def assertBlockedByTerm(self, p, before, ref="refs/heads/main"):
        """対象名で止まったこと（評価できずに止まったのではないこと）まで確かめる。"""
        self.assertBlocked(p, before, ref)
        self.assertIn("含まれる", p.stderr)
        self.assertIn("***", p.stderr)
        self.assertNotIn("評価できない", p.stderr)
        self.assertNoTerm(p.stderr)

    def assertNoTerm(self, text, *terms):
        low = text.casefold()
        for t in terms or (FAKE, TERM, JA, str(self.t1)):
            self.assertNotIn(t.casefold(), low, f"伏せ字にしていない: {t!r} in {text!r}")

    def hook(self, script, payload, env=None):
        return subprocess.run([BASH, str(script)], input=json.dumps(payload), capture_output=True,
                              text=True, encoding="utf-8", errors="replace",
                              env=base_env(dict({"CLAUDE_PROJECT_DIR": str(self.root)}, **(env or {}))),
                              cwd=str(self.root))

    def bash_payload(self, command):
        return {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(self.root)}


# ---------- 純粋関数 ----------
class PureFunctions(unittest.TestCase):
    def cfg(self, *paths, terms=()):
        return {"schema": "local-targets/v1", "targets": [{"path": p, "roles": ["audit"]} for p in paths],
                "private_terms": list(terms)}

    def test_build_terms_includes_all_path_spellings_including_git_bash(self):
        self.assertEqual(set(lt().build_terms(self.cfg("C:\\a\\Proj_x1"))),
                         {"C:\\a\\Proj_x1", "C:/a/Proj_x1", "C:\\\\a\\\\Proj_x1", "/c/a/Proj_x1", "Proj_x1"})

    def test_build_terms_skips_short_alpha_only_dirname(self):
        terms = set(lt().build_terms(self.cfg("C:\\a\\zfoo\\", terms=["Extra7"])))
        self.assertNotIn("zfoo", terms)
        self.assertIn("C:\\a\\zfoo", terms)
        self.assertIn("/c/a/zfoo", terms)
        self.assertIn("Extra7", terms)

    def test_build_terms_dirname_boundary_five_alpha_skipped_six_included(self):
        terms = set(lt().build_terms(self.cfg("C:\\a\\abcde", "C:\\a\\abcdef")))
        self.assertNotIn("abcde", terms)
        self.assertIn("abcdef", terms)

    def test_mask_replaces_every_term_occurrence_case_insensitively(self):
        self.assertEqual(lt().mask("x proj_X1 y PROJ_x1 z", ["Proj_x1"]), "x pr*** y PR*** z")

    def test_mask_keeps_at_most_one_char_for_short_terms(self):
        for term, shown in (("a", "***"), ("ab", "***"), ("abc", "a***"), ("abcd", "a***"), ("abcde", "ab***"),
                            (JA, JA[0] + "***")):
            with self.subTest(term=term):
                self.assertEqual(lt().mask(f"1 {term} 2", [term]), f"1 {shown} 2")

    def test_added_lines_ignores_removed_and_header_lines(self):
        diff = "diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -1 +1 @@\n-old Proj_x1\n+new line\n"
        self.assertEqual(lt().added_lines(diff), ["new line"])
        hunk = "diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -0,0 +1,2 @@\n+++ Proj_x1 hidden\n+ok\n"
        self.assertEqual(lt().added_lines(hunk), ["++ Proj_x1 hidden", "ok"])   # 内容が ++ で始まる追加行を残す

    def scan(self, data, name="f.bin", remaining=64 * 1024 * 1024, entries=10000):
        return lt().scan_blob(data, name, ["Proj_x1", "架空案件", "上流案件"], remaining, entries)

    def test_scan_blob_expands_zip_gzip_bz2_xz_and_pdf_streams(self):
        doc = make_zip({"word/document.xml": b"<w:t>see Proj_x1</w:t>"})
        cases = {
            "docx の中身": doc,
            "entry 名": make_zip({"notes/Proj_x1.txt": b"clean"}),
            "zip の中の gzip": make_zip({"a.gz": gzip.compress(b"x Proj_x1")}),
            "bz2": bz2.compress(b"x Proj_x1"),
            "xz": lzma.compress(b"x Proj_x1"),
            "PDF の Flate の stream": pdf_with_stream("FlateDecode", zlib.compress(b"BT (Proj_x1) Tj ET")),
        }
        for label, data in cases.items():
            with self.subTest(label):
                hits, _, _ = self.scan(data, "report.docx")
                self.assertTrue(hits, label)
                self.assertTrue(all("圧縮 file" in h for h in hits), hits)
        self.assertEqual(self.scan(make_zip({"a.txt": b"clean"}))[0], [])
        self.assertEqual(self.scan(doc, "report.docx")[0], ["圧縮 file report.docx の中に Proj_x1"])   # 場所の書式

    def test_scan_blob_refuses_unreadable_or_oversized_archives(self):
        CE = lt().CannotEvaluate
        nested4 = make_zip({"a.gz": gzip.compress(bz2.compress(lzma.compress(b"x Proj_x1")))})
        refuse = {
            "7z": b"7z\xbc\xaf\x27\x1c" + b"\x00" * 32,
            "rar": b"Rar!\x1a\x07\x00" + b"\x00" * 32,
            "zstd": b"\x28\xb5\x2f\xfd" + b"\x00" * 32,
            "壊れた zip": b"PK\x03\x04" + b"\x00\x01garbage" * 4,
            "暗号化": encrypt_flag(make_zip({"a.txt": b"x Proj_x1"})),
            "4 段の入れ子": nested4,
        }
        for label, data in refuse.items():
            with self.subTest(label):
                with self.assertRaises(CE):
                    self.scan(data)
        with self.assertRaises(CE):
            self.scan(make_zip({"big.txt": b"a" * 2000}), remaining=1024)
        with self.assertRaises(CE):
            self.scan(make_zip({f"{i}.txt": b"a" for i in range(4)}), entries=3)
        nested3 = make_zip({"a.gz": gzip.compress(bz2.compress(b"x Proj_x1"))})
        self.assertTrue(self.scan(nested3)[0])                  # 3 段（zip・gzip・bz2）までは照合する

    def test_scan_blob_pdf_streams_by_filter_and_cp932_entry_names(self):
        CE = lt().CannotEvaluate
        self.assertTrue(self.scan(pdf_with_stream("FlateDecode", zlib.compress(b"(Proj_x1)")))[0])
        form = pdf_with_stream("FlateDecode", zlib.compress(b"BT (Proj_x1) Tj ET"),
                               "/Type /XObject /Subtype /Form /Resources << /Font << /F1 5 0 R >> >> ")
        self.assertEqual(self.scan(form, "a.pdf")[0], ["圧縮 file a.pdf の中に Proj_x1"])   # 2 段の入れ子の辞書
        with self.assertRaises(CE):                              # 辞書の << が閉じない（>> に対応する << が無い）
            self.scan(b"%PDF-1.4\n1 0 obj\n /Length 9 /Filter /FlateDecode >>\nstream\n"
                      + zlib.compress(b"(Proj_x1)") + b"\nendstream\nendobj\n")
        payload = zlib.compress(b"BT (Proj_x1) Tj ET")
        misread = (f"%PDF-1.4\n1 0 obj\n<< /Filter /FlateDecode /Title (a << b) /Length {len(payload)} >>\nstream\n"
                   .encode() + payload + b"\nendstream\nendobj\n")
        self.assertEqual(self.scan(misread, "m.pdf")[0], ["圧縮 file m.pdf の中に Proj_x1"])   # zlib の保険
        hits, _, _ = self.scan(pdf_with_stream("DCTDecode", zlib.compress(b"Proj_x1")))
        self.assertEqual(hits, [])                              # 画像の filter は受け入れる（止めず、検出もしない）
        for label, data in {"ASCII85": pdf_with_stream("ASCII85Decode", b"<~abc~>"),
                            "展開できない Flate": pdf_with_stream("FlateDecode", b"not zlib")}.items():
            with self.subTest(label):
                with self.assertRaises(CE):
                    self.scan(data)
        raw = "架空案件.txt".encode("cp932")
        z = patch_zip_name(make_zip({"X" * (len(raw) - 4) + ".txt": b"clean"}), ("X" * (len(raw) - 4) + ".txt").encode(), raw)
        self.assertTrue(self.scan(z)[0])                        # UTF-8 の印の無い cp932 の entry 名
        self.assertTrue(self.scan(b"\xff\xfe" + "上流案件のメモ".encode("utf-16-le"), "u16.txt")[0])

    def test_scan_blob_returns_usage_for_push_wide_limits(self):
        z = make_zip({"a.txt": b"a" * 100, "b.txt": b"b" * 100})
        hits, used, n = self.scan(z)
        self.assertEqual((hits, used, n), ([], 200, 2))
        self.assertEqual(self.scan(z, remaining=200, entries=2)[1:], (200, 2))   # ちょうど上限は照合を続ける
        with self.assertRaises(lt().CannotEvaluate):
            self.scan(z, remaining=150)
        with self.assertRaises(lt().CannotEvaluate):
            self.scan(z, entries=1)

    def test_scan_blob_reads_every_member_of_concatenated_streams(self):
        for label, comp in {"gzip": gzip.compress, "bz2": bz2.compress, "xz": lzma.compress}.items():
            with self.subTest(label):
                hits, used, _ = self.scan(comp(b"clean") + comp(b"x Proj_x1"))
                self.assertEqual(hits, ["圧縮 file f.bin の中に Proj_x1"])
                self.assertEqual(used, len(b"clean") + len(b"x Proj_x1"))
        self.assertTrue(self.scan(gzip.compress(b"x Proj_x1") + b"\x00" * 8)[0])   # 0 だけの余りは読み飛ばす
        with self.assertRaises(lt().CannotEvaluate):
            self.scan(gzip.compress(b"clean") + b"\x00junk")

    def test_scan_blob_undoes_png_predictor_in_pdf_streams(self):
        CE = lt().CannotEvaluate
        a = b"see Proj_x1 here"                                  # 16 バイト = 4 列 x 4 行
        sa = pdf_with_stream("FlateDecode", zlib.compress(png_predict(a, 4, 1, [2])),
                             "/DecodeParms << /Predictor 12 /Columns 4 >> ")
        self.assertTrue(self.scan(sa)[0])
        b = b"Proj_x1 hidden!!xx"                                # 18 バイト = 2 列 x 3 色 x 3 行
        sb = pdf_with_stream("FlateDecode", zlib.compress(png_predict(b, 6, 3, [1, 4, 0])),
                             "/DecodeParms << /Predictor 15 /Colors 3 /Columns 2 >> ")
        self.assertTrue(self.scan(sb)[0])
        sd = pdf_with_stream("FlateDecode", zlib.compress(png_predict(a, 4, 1, [3, 3, 0, 3])),
                             "/DecodeParms << /Predictor 13 /Columns 4 >> ")   # Average と None
        self.assertTrue(self.scan(sd)[0])
        sc = pdf_with_stream("FlateDecode", zlib.compress(b"(Proj_x1)"), "/DecodeParms << /Predictor 1 >> ")
        self.assertTrue(self.scan(sc)[0])
        for label, data in {
            "TIFF": pdf_with_stream("FlateDecode", zlib.compress(b"abcd"), "/DecodeParms << /Predictor 2 /Columns 4 >> "),
            "filter 5": pdf_with_stream("FlateDecode", zlib.compress(b"\x05abcd"),
                                        "/DecodeParms << /Predictor 12 /Columns 4 >> "),
        }.items():
            with self.subTest(label):
                with self.assertRaises(CE):
                    self.scan(data)

    def test_blob_kind_requires_full_magic(self):
        k = lt().blob_kind
        for data in (b"BZh is a word", b"BZh9 later", b"\x1f\x8bx"):
            with self.subTest(data=data):
                self.assertIsNone(k(data))
        self.assertEqual(k(bz2.compress(b"x")), "bz2")
        self.assertEqual(k(bz2.compress(b"")), "bz2")
        self.assertEqual(k(gzip.compress(b"x")), "gzip")
        self.assertEqual(self.scan(b"BZh9 later")[0], [])        # 止めない

    def test_scan_blob_accepts_image_formats_by_magic(self):
        payload = zlib.compress(b"Proj_x1 hidden")
        for label, magic in {"PNG": b"\x89PNG\r\n\x1a\n", "JPEG": b"\xff\xd8\xff\xe0", "GIF": b"GIF89a",
                             "WebP": b"RIFF\x00\x00\x00\x00WEBP", "BMP": b"BM"}.items():
            with self.subTest(label):
                self.assertEqual(self.scan(magic + payload, "img")[0], [])
        self.assertEqual(self.scan(b"\x00\x01DATA" + payload)[0], [])   # 知らない形式は scan_blob では何もしない

    def test_find_hits_bytes_across_encodings(self):
        f = lt().find_hits_bytes
        terms = ["Proj_x1", "架空案件", "上流案件"]
        self.assertEqual(f([b"see Proj_x1 here"], terms), ["Proj_x1"])
        self.assertEqual(f(["see pROJ_X1".encode("utf-16-le")], terms), ["Proj_x1"])
        self.assertEqual(f(["Proj_x1".encode("utf-16-be")], terms), ["Proj_x1"])
        self.assertEqual(f(["メモ架空案件です".encode("cp932")], terms), ["架空案件"])
        self.assertEqual(f(["see pRoJ_X1".encode("cp932")], terms), ["Proj_x1"])   # cp932 でも ASCII だけの語は大文字小文字を無視
        whole = "\ufeff上流案件のメモ\n".encode("utf-16-le")    # 「上」の下位バイト 0x0A で git が行を切る
        lines = whole.split(b"\n")
        self.assertGreater(len(lines), 2)
        self.assertEqual(f(lines, terms), ["上流案件"])
        self.assertEqual(f([b"nothing here", "無関係".encode("cp932")], terms), [])

    def test_validate_rejects_relative_path_empty_roles_unknown_role_unknown_key(self):
        cfg = {"schema": "local-targets/v1",
               "targets": [{"path": "rel/dir", "roles": ["audit"]},
                           {"path": "C:\\a\\b", "roles": []},
                           {"path": "C:\\a\\c", "roles": ["deploy"]}],
               "private_terms": [], "extra": 1}
        errs = lt().validate(cfg)
        self.assertEqual(len(errs), 4, errs)
        joined = "\n".join(errs)
        for needle in ("#1", "#2", "#3", "deploy", "extra"):
            self.assertIn(needle, joined)
        bad = lt().validate({"schema": "local-targets/v2", "targets": [], "private_terms": [""]})
        self.assertEqual(len(bad), 2, bad)
        self.assertTrue(any("schema" in e for e in bad))
        self.assertTrue(any("private_terms" in e for e in bad))

    def test_ensure_gitignore_text_preserves_crlf_and_is_idempotent(self):
        new, changed = lt().ensure_gitignore_text(".tmp/\r\n*.pyc\r\n")
        self.assertTrue(changed)
        self.assertEqual(new, ".tmp/\r\n*.pyc\r\n.claude/local-targets.json\r\n")
        again, changed2 = lt().ensure_gitignore_text(new)
        self.assertFalse(changed2)
        self.assertEqual(again, new)
        self.assertEqual(lt().ensure_gitignore_text("a")[0], "a\n.claude/local-targets.json\n")

    def test_parse_prepush_reads_lines_and_rejects_malformed(self):
        a, b = "1" * 40, "2" * 40
        text = f"refs/heads/main {a} refs/heads/main {b}\nrefs/tags/v1 {b} refs/tags/v1 {ZERO}\n"
        self.assertEqual(lt().parse_prepush(text), [("refs/heads/main", a, "refs/heads/main", b),
                                                    ("refs/tags/v1", b, "refs/tags/v1", ZERO)])
        self.assertEqual(lt().parse_prepush(""), [])
        with self.assertRaises(ValueError):
            lt().parse_prepush(f"refs/heads/main {a} refs/heads/main\n")

    def test_push_range_handles_delete_new_existing_missing_and_url(self):
        pr = lt().push_range
        l, r = "1" * 40, "2" * 40
        self.assertIsNone(pr(ZERO, r, "origin", ["origin"], True))
        self.assertEqual(pr(l, ZERO, "origin", ["origin"], False), [l, "--not", "--remotes=origin"])
        self.assertEqual(pr(l, r, "origin", ["origin"], True), [f"{r}..{l}"])
        self.assertEqual(pr(l, r, "origin", ["origin"], False), [l, "--not", "--remotes=origin"])
        self.assertEqual(pr(l, ZERO, "file:///x/remote.git", ["origin"], False), [l, "--not", "--remotes"])
        self.assertEqual(pr(l, r, "file:///x/remote.git", ["origin"], True), [f"{r}..{l}"])   # URL でも sha が手元にあれば r..l

    def test_hook_install_decision(self):
        d = lt().hook_install_decision
        entry = f"#!/usr/bin/env bash\n{MARK}\necho a\n"
        self.assertEqual(d(False, None, entry), "install")
        self.assertEqual(d(False, entry, entry), "keep")
        self.assertEqual(d(False, entry.replace("echo a", "echo b"), entry), "install")
        self.assertEqual(d(False, "#!/bin/sh\necho other\n", entry), "conflict")
        self.assertEqual(d(True, "#!/bin/sh\npython x/local_targets.py githook pre-push \"$@\"\n", entry), "chained")
        self.assertEqual(d(True, "#!/bin/sh\necho other\n", entry), "not-chained")
        self.assertEqual(d(True, None, entry), "not-chained")
        self.assertEqual(d(True, '#!/bin/sh\nbash "$X/.claude/hooks/git-pre-push-local-targets.sh" "$@"\n', entry), "chained")

    def test_hook_install_decision_ignores_comments(self):
        d = lambda body: lt().hook_install_decision(True, "#!/bin/sh\n" + body, "x")      # noqa: E731
        name = "git-pre-push-local-targets.sh"
        for label, body in (("行頭のコメント", f"# {name} を呼ぶ\nexit 0\n"),
                            ("空白の後のコメント", f"exit 0 # {name}\n"),
                            ("; の直後のコメント", f"exit 0;# {name}\n"),
                            ("& の直後のコメント", f"true &# {name}\n"),
                            ("| の直後のコメント", f"true |# {name}\ncat\n"),
                            ("( の直後のコメント", f"(# {name}\ntrue)\n"),
                            (") の直後のコメント", f"(exit 0)# {name}\n"),
                            ("コメントの中の直の呼び出し", "# python x/local_targets.py githook pre-push\nexit 0\n"),
                            ("別のサブコマンド", "python x/local_targets.py hook-status\n"),
                            ("script の名前が無い", "echo githook pre-push\n")):
            with self.subTest(label):
                self.assertEqual(d(body), "not-chained")
        with self.subTest("変数に入れて別の行で呼ぶ"):
            self.assertEqual(d('S="$X/local_targets.py"  # 本体\npython "$S" githook pre-push "$@"\n'), "chained")
        for label, body in (("$# はコメントでない", f'[ $# -gt 0 ] && bash "$X/{name}" "$@"\n'),
                            ("${v#x} はコメントでない", f'bash "${{X#y}}/{name}" "$@"\n')):
            with self.subTest(label):
                self.assertEqual(d(body), "chained")
        with self.subTest("この repo の .githooks/pre-push"):
            self.assertEqual(lt().hook_install_decision(True, GITHOOKS_PRE_PUSH.read_text(encoding="utf-8"), "x"), "chained")


# ---------- ensure ----------
class Ensure(Base):
    def test_ensure_adds_gitignore_line_and_template_then_asks_user(self):
        (self.root / ".gitignore").write_text("x/\n", encoding="utf-8")
        p = self.cli("ensure")
        self.assertEqual(p.returncode, 3, p.stderr)
        self.assertIn(".claude/local-targets.json", (self.root / ".gitignore").read_text(encoding="utf-8"))
        self.assertEqual(json.loads(self.cfg_path.read_text(encoding="utf-8")),
                         {"schema": "local-targets/v1", "targets": [], "private_terms": []})

    def test_ensure_creates_gitignore_when_absent(self):
        self.cli("ensure")
        self.assertEqual((self.root / ".gitignore").read_text(encoding="utf-8"), ".claude/local-targets.json\n")

    def test_ensure_ready_when_all_targets_exist_and_hook_installed(self):
        entry = self.root / ".claude" / "hooks" / ENTRY.name
        entry.write_bytes(entry.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))   # CRLF の入口
        self.write_cfg()
        before = self.cfg_path.read_bytes()
        p = self.cli("ensure")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.cfg_path.read_bytes(), before)
        installed = self.hook_path.read_bytes()
        self.assertNotIn(b"\r", installed)
        self.assertEqual(installed, entry.read_bytes().replace(b"\r\n", b"\n"))
        self.assertIn(MARK.encode(), installed)
        if os.name != "nt":   # Windows の os.access は実行ビットを見ない（実際に動くことは P 系で確かめる）
            self.assertTrue(self.hook_path.stat().st_mode & 0o111)

    def test_ensure_asks_user_when_targets_empty(self):
        self.write_cfg(targets=[])
        self.assertEqual(self.cli("ensure").returncode, 3)

    def test_ensure_reports_missing_target_by_index_masked(self):
        gone = self.tmp / "work" / "Gone_dir2"
        self.write_cfg(targets=[{"path": str(self.t1), "roles": ["audit"]},
                                {"path": str(gone), "roles": ["test"]}])
        p = self.cli("ensure")
        self.assertEqual(p.returncode, 3)
        self.assertIn("#2", p.stdout + p.stderr)
        self.assertNoTerm(p.stdout + p.stderr, "Gone_dir2", str(gone), FAKE, str(self.t1))

    def test_ensure_rejects_broken_json_without_overwriting(self):
        self.write_cfg(raw="{broken")
        p = self.cli("ensure")
        self.assertEqual(p.returncode, 2)
        self.assertIn("JSON が読めない", p.stdout + p.stderr)   # 想定外の例外の exit 2 と区別する
        self.assertNotIn("想定外", p.stdout + p.stderr)
        self.assertEqual(self.cfg_path.read_text(encoding="utf-8"), "{broken")

    def test_ensure_rejects_tracked_local_file(self):
        self.write_cfg()
        git(self.root, "add", "-f", ".claude/local-targets.json")
        p = self.cli("ensure")
        self.assertEqual(p.returncode, 2)
        self.assertIn("追跡", p.stdout + p.stderr)

    def test_ensure_explains_short_dirname_is_path_only_masked(self):
        self.write_cfg(targets=[{"path": str(self.t2), "roles": ["test"]}])
        p = self.cli("ensure")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("private_terms", p.stdout + p.stderr)
        self.assertIn("#1", p.stdout + p.stderr)
        self.assertNoTerm(p.stdout + p.stderr, str(self.t2), SHORT)

    def test_cli_output_works_without_utf8_mode(self):
        self.write_cfg(targets=[{"path": str(self.t2), "roles": ["test"]}])   # 日本語の注記が出る
        e = base_env({"PYTHONUTF8": "0", "PYTHONIOENCODING": "cp1252"})
        p = subprocess.run([sys.executable, "-S", str(SCRIPT), "ensure", "--root", str(self.root)],
                           capture_output=True, env=e, cwd=str(self.root))
        self.assertEqual(p.returncode, 0, p.stderr)
        out = (p.stdout + p.stderr).decode("utf-8")
        self.assertIn("private_terms", out)
        self.assertIn("一般語", out)

    def test_ensure_does_not_overwrite_foreign_pre_push(self):
        self.write_cfg()
        self.hook_path.parent.mkdir(parents=True, exist_ok=True)
        self.hook_path.write_text("#!/bin/sh\necho other\n", encoding="utf-8")
        p = self.cli("ensure")
        self.assertEqual(p.returncode, 3)
        self.assertIn("別の pre-push", p.stdout + p.stderr)
        self.assertEqual(self.hook_path.read_text(encoding="utf-8"), "#!/bin/sh\necho other\n")

    def test_ensure_reports_not_chained_when_hooks_path_lacks_local_targets(self):
        self.write_cfg()
        hp = self.root / "myhooks"
        hp.mkdir()
        (hp / "pre-push").write_text("#!/bin/sh\necho other\n", encoding="utf-8")
        git(self.root, "config", "core.hooksPath", "myhooks")
        p = self.cli("ensure")
        self.assertEqual(p.returncode, 3)
        self.assertIn("core.hooksPath", p.stdout + p.stderr)


# ---------- list ----------
class ListCmd(Base):
    def test_list_filters_by_role_and_existing_paths(self):
        gone = self.tmp / "work" / "Gone_dir2"
        self.write_cfg(targets=[{"path": str(self.t1), "roles": ["audit"]},
                                {"path": str(self.t2), "roles": ["test"]},
                                {"path": str(gone), "roles": ["test"]}])
        self.assertEqual(json.loads(self.cli("list", "--role", "test").stdout), [str(self.t2)])
        self.assertEqual(json.loads(self.cli("list", "--role", "audit").stdout), [str(self.t1)])
        self.assertEqual(json.loads(self.cli("list").stdout), [str(self.t1), str(self.t2)])

    def test_list_without_file_asks_user_and_writes_nothing(self):
        p = self.cli("list")
        self.assertEqual(p.returncode, 3)
        self.assertFalse(self.cfg_path.exists())
        self.assertFalse((self.root / ".gitignore").exists())

    def test_list_rejects_invalid_config(self):
        self.write_cfg(raw='{"schema": "local-targets/v1", "targets": [{"path": "rel", "roles": ["x"]}]}')
        p = self.cli("list")
        self.assertEqual(p.returncode, 2)
        self.assertIn("#1", p.stdout + p.stderr)            # どの target の誤りかを出す（想定外の例外と区別する）

    def test_list_with_no_matching_role_asks_user(self):
        self.write_cfg(targets=[{"path": str(self.t1), "roles": ["audit"]}])
        self.assertEqual(self.cli("list", "--role", "test").returncode, 3)

    def test_list_dedupes_normalized_duplicate_paths(self):
        self.write_cfg(targets=[{"path": str(self.t1), "roles": ["audit"]},
                                {"path": str(self.t1).replace("\\", "/") + "/", "roles": ["test"]}])
        self.assertEqual(len(json.loads(self.cli("list").stdout)), 1)


# ---------- git の pre-push hook（本物の git push） ----------
class Push(Base):
    def setUp(self):
        super().setUp()
        self.ready(terms=[TERM, JA])
        self.before = self.remote_ref("refs/heads/main")

    def assertBlockedMasked(self, p):
        self.assertBlockedByTerm(p, self.before)

    def test_push_blocked_when_new_commit_diff_has_term_masked(self):
        self.commit("a.md", f"see {self.t1}\n")
        self.assertBlockedMasked(self.push("origin", "main"))

    def test_push_blocked_when_only_message_has_term(self):
        self.commit("a.md", "clean\n", msg=f"about {FAKE.lower()}")   # 大文字小文字を無視して照合する
        self.assertBlockedMasked(self.push("origin", "main"))

    def test_push_blocked_when_only_file_name_has_term(self):
        self.commit(f"{FAKE}-notes.md", "clean\n")
        self.assertBlockedMasked(self.push("origin", "main"))
        git(self.root, "reset", "-q", "--hard", "HEAD~1")
        self.commit(f"{JA}メモ.md", "clean\n")
        self.assertBlockedMasked(self.push("origin", "main"))

    def test_push_blocked_for_commit_and_push_in_one_shell_line(self):
        (self.root / "a.md").write_text(f"x {FAKE}\n", encoding="utf-8")
        git(self.root, "add", "a.md")
        head_before = git(self.root, "rev-parse", "HEAD").stdout.strip()
        p = subprocess.run([BASH, "-c", "git commit -qm x && git push origin main"], cwd=str(self.root),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=base_env())
        self.assertNotEqual(git(self.root, "rev-parse", "HEAD").stdout.strip(), head_before, "commit ができていない")
        self.assertBlockedByTerm(p, self.before)

    def test_push_allowed_when_clean(self):
        self.commit("a.md", "clean\n")
        p = self.push("origin", "main")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.remote_ref("refs/heads/main"), git(self.root, "rev-parse", "HEAD").stdout.strip())

    def test_push_allowed_when_term_only_in_commits_already_on_remote(self):
        self.commit("a.md", f"x {FAKE}\n")
        git(self.root, "push", "-q", "--no-verify", "origin", "main")
        self.commit("b.md", "clean\n")
        p = self.push("origin", "main")
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_push_blocked_when_term_commit_is_only_on_other_remote(self):
        private = self.tmp / "private.git"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(private))
        git(self.root, "remote", "add", "private", str(private))
        git(self.root, "checkout", "-q", "-b", "pv")     # origin に無い新しい branch → 範囲は <l> --not --remotes=origin
        self.commit("a.md", f"x {FAKE}\n")
        git(self.root, "push", "-q", "--no-verify", "private", "pv")
        self.assertBlockedByTerm(self.push("origin", "pv"), None, ref="refs/heads/pv")

    def test_push_new_branch_blocked_and_branch_delete_allowed(self):
        git(self.root, "checkout", "-q", "-b", "side")
        self.commit("s.md", f"x {FAKE}\n")
        self.assertBlockedByTerm(self.push("origin", "side"), None, ref="refs/heads/side")
        git(self.root, "checkout", "-q", "main")
        git(self.root, "checkout", "-q", "-b", "clean-b")
        self.commit("c.md", "clean\n")
        self.assertEqual(self.push("origin", "clean-b").returncode, 0)
        p = self.push("origin", "--delete", "clean-b")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIsNone(self.remote_ref("refs/heads/clean-b"))

    def test_push_blocked_for_annotated_tag_message_and_branch_name(self):
        git(self.root, "tag", "-a", "v1", "-m", f"release for {FAKE}")
        self.assertBlockedByTerm(self.push("origin", "v1"), None, ref="refs/tags/v1")
        git(self.root, "branch", f"{FAKE}-b")
        self.assertBlockedByTerm(self.push("origin", f"{FAKE}-b"), None, ref=f"refs/heads/{FAKE}-b")

    def test_push_blocked_from_linked_worktree_with_config_only_in_main(self):
        wt = self.tmp / "wt"
        git(self.root, "worktree", "add", "-q", str(wt), "-b", "wtb")
        self.assertFalse((wt / ".claude" / "local-targets.json").exists())
        self.commit("w.md", f"x {FAKE}\n", cwd=wt)
        self.assertBlockedByTerm(self.push("origin", "wtb", cwd=wt), None, ref="refs/heads/wtb")

    def test_push_blocked_when_config_invalid_and_allowed_when_absent(self):
        self.commit("a.md", "clean\n")
        self.cfg_path.write_text("{broken", encoding="utf-8")
        p = self.push("origin", "main")
        self.assertBlocked(p, self.before)
        self.assertIn("評価できない", p.stderr)
        self.cfg_path.unlink()
        self.assertEqual(self.push("origin", "main").returncode, 0)

    def test_push_blocked_when_python_missing(self):
        self.commit("a.md", "clean\n")
        p = self.push("origin", "main", env={"LOCAL_TARGETS_PYTHON": str(self.tmp / "no-such-python")})
        self.assertBlocked(p, self.before)
        self.assertIn("python が無い", p.stderr)

    def test_push_blocked_when_remote_ref_name_has_term(self):
        p = self.push("origin", f"HEAD:refs/heads/{FAKE}-fix")
        self.assertBlockedByTerm(p, None, ref=f"refs/heads/{FAKE}-fix")

    def test_push_blocked_on_unexpected_exception(self):
        self.commit("a.md", "clean\n")
        p = self.push("origin", "main", env={"LOCAL_TARGETS_TEST_RAISE": "1"})
        self.assertBlocked(p, self.before)
        self.assertIn("評価できない", p.stderr)

    def test_push_blocked_when_local_targets_script_missing_in_main_worktree(self):
        (self.root / ".claude" / "hooks" / "local_targets.py").unlink()
        self.commit("a.md", "clean\n")
        p = self.push("origin", "main")
        self.assertBlocked(p, self.before)
        self.assertIn("見つからない", p.stderr)

    def commit_bytes(self, name, data):
        (self.root / name).write_bytes(data)
        git(self.root, "add", "--", name)
        git(self.root, "commit", "-q", "-m", "c")

    def test_push_blocked_when_binary_file_has_term(self):
        self.commit_bytes("bin.dat", b"\x00\x01 " + FAKE.encode() + b"\n")
        p = self.push("origin", "main")
        self.assertBlockedMasked(p)
        self.assertIn("差分の追加行に", p.stderr)

    def test_push_blocked_when_utf16_file_has_term(self):
        self.commit_bytes("u16.txt", ("\ufeffsee " + FAKE + "\n").encode("utf-16-le"))
        p = self.push("origin", "main")
        self.assertBlockedMasked(p)
        self.assertIn("差分の追加行に", p.stderr)
        self.assertNotRegex(p.stderr, r"差分の追加行:\d")

    def test_push_blocked_when_cp932_file_has_japanese_term(self):
        self.commit_bytes("sj.txt", ("メモ " + JA + "\n").encode("cp932"))
        p = self.push("origin", "main")
        self.assertBlockedMasked(p)
        self.assertIn("差分の追加行に", p.stderr)

    def test_push_blocked_when_python_override_is_not_python(self):
        self.commit("a.md", f"x {FAKE}\n")
        p = self.push("origin", "main", env={"LOCAL_TARGETS_PYTHON": "true"})
        self.assertBlocked(p, self.before)
        self.assertIn("python でない", p.stderr)

    def test_push_blocked_when_docx_like_zip_has_term(self):
        self.commit_bytes("report.docx", make_zip({"word/document.xml": f"<w:t>{FAKE}</w:t>".encode()}))
        p = self.push("origin", "main")
        self.assertBlockedMasked(p)
        self.assertIn("圧縮 file", p.stderr)

    def test_push_blocked_when_gzip_file_has_term(self):
        self.commit_bytes("notes.txt.gz", gzip.compress(f"x {FAKE}\n".encode()))
        p = self.push("origin", "main")
        self.assertBlockedMasked(p)
        self.assertIn("圧縮 file", p.stderr)

    def test_push_blocked_when_archive_cannot_be_read(self):
        self.commit_bytes("data.7z", b"7z\xbc\xaf\x27\x1c" + b"\x00" * 64)
        p = self.push("origin", "main")
        self.assertBlocked(p, self.before)
        self.assertIn("評価できない", p.stderr)
        self.assertIn("圧縮 file", p.stderr)

    def test_push_limits_are_push_wide_across_blobs(self):
        self.commit_bytes("a.zip", make_zip({"a.txt": b"a" * 600}))
        self.commit_bytes("b.zip", make_zip({"b.txt": b"b" * 600}))
        head = git(self.root, "rev-parse", "HEAD").stdout.strip()
        line = f"refs/heads/main {head} refs/heads/main {self.before}\n"
        code, _ = lt().githook_core(self.root, "origin", line, limits=(1000, 10000))
        self.assertEqual(code, lt().BAD)                         # 2 つの blob の合計で上限を超える
        code, _ = lt().githook_core(self.root, "origin", line)
        self.assertEqual(code, lt().OK)

    def test_push_allowed_with_image_and_submodule_update(self):
        self.commit_bytes("pic.png", b"\x89PNG\r\n\x1a\n" + zlib.compress(b"clean image"))
        head = git(self.root, "rev-parse", "HEAD").stdout.strip()
        git(self.root, "update-index", "--add", "--cacheinfo", f"160000,{head},sub")
        git(self.root, "commit", "-q", "-m", "submodule")
        p = self.push("origin", "main")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.remote_ref("refs/heads/main"), git(self.root, "rev-parse", "HEAD").stdout.strip())


# ---------- hook-status ----------
class HookStatus(Base):
    def test_hook_status_reports_installed_foreign_and_not_chained(self):
        self.ready()
        self.assertEqual(self.cli("hook-status").returncode, 0)
        self.hook_path.write_text("#!/bin/sh\necho other\n", encoding="utf-8")
        p = self.cli("hook-status")
        self.assertEqual(p.returncode, 3)
        self.assertIn("別の pre-push", p.stdout + p.stderr)
        self.assertNoTerm(p.stdout + p.stderr)
        hp = self.root / "myhooks"
        hp.mkdir()
        (hp / "pre-push").write_text("#!/bin/sh\necho other\n", encoding="utf-8")
        git(self.root, "config", "core.hooksPath", "myhooks")
        p = self.cli("hook-status")
        self.assertEqual(p.returncode, 3)
        self.assertIn("core.hooksPath", p.stdout + p.stderr)
        self.assertNoTerm(p.stdout + p.stderr)

    def test_hook_status_cannot_judge_outside_repo(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        p = self.cli("hook-status", root=plain)
        self.assertEqual(p.returncode, 2)
        self.assertIn("判定できない", p.stdout + p.stderr)   # 引数の誤り（argparse の exit 2）と区別する

    def test_hook_status_and_push_with_chained_hooks_path(self):
        self.write_cfg()
        hp = self.root / "myhooks"
        hp.mkdir()
        script = (self.root / ".claude" / "hooks" / "local_targets.py").as_posix()
        (hp / "pre-push").write_text(
            f'#!/usr/bin/env bash\n"$LOCAL_TARGETS_PYTHON" "{script}" githook pre-push "$@"\n', encoding="utf-8",
            newline="\n")
        os.chmod(hp / "pre-push", 0o755)
        git(self.root, "config", "core.hooksPath", "myhooks")
        self.assertEqual(self.cli("hook-status").returncode, 0)
        before = self.remote_ref("refs/heads/main")
        self.commit("a.md", f"x {FAKE}\n")
        self.assertBlockedByTerm(self.push("origin", "main"), before)


    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, base_env(), clear=True)     # 直に呼ぶ関数の git も、実行する人の設定から離す
        env.start()
        self.addCleanup(env.stop)

    CALLS = '#!/bin/sh\nexec bash "$X/.claude/hooks/git-pre-push-local-targets.sh" "$@"\n'
    SILENT = "#!/bin/sh\nexit 0\n"

    def place(self, directory, body):
        """hook の置き場を作って pre-push を置く。"""
        directory.mkdir(parents=True, exist_ok=True)
        f = directory / "pre-push"
        f.write_text(body, encoding="utf-8", newline="\n")
        os.chmod(f, 0o755)
        return f

    def worktree(self):
        wt = self.tmp / "wt"
        git(self.root, "worktree", "add", "-q", "--detach", str(wt))
        return wt

    def assertStatus(self, rc, *words):
        p = self.cli("hook-status")
        out = p.stdout + p.stderr
        self.assertEqual(p.returncode, rc, out)
        for w in words:
            self.assertIn(w, out)
        self.assertNotIn(str(self.tmp), out)
        self.assertNotIn(self.tmp.as_posix(), out)

    def assertGateDenies(self, stdout):
        out = json.loads(stdout or "{}").get("hookSpecificOutput", {})
        self.assertEqual(out.get("permissionDecision"), "deny", "gate が通した")
        self.assertIn("含まれる", out["permissionDecisionReason"])

    def test_hook_status_empty_hooks_path_is_inactive(self):
        self.ready()
        self.assertStatus(0)
        before = self.hook_path.read_bytes()
        git(self.root, "config", "core.hooksPath", "")
        with self.subTest("hook-status"):
            self.assertStatus(3, "無効")
        with self.subTest("ensure"):
            self.assertEqual(self.cli("ensure").returncode, 3)
            self.assertEqual(self.hook_path.read_bytes(), before)
        self.commit("a.md", f"x {FAKE}\n")
        with self.subTest("補助の gate"):
            self.assertGateDenies(self.hook(GATE, self.bash_payload("git push origin main")).stdout)

    def test_hook_status_relative_hooks_path_checks_every_worktree(self):
        self.write_cfg()
        wt = self.worktree()
        git(self.root, "config", "core.hooksPath", "myhooks")
        in_main = self.place(self.root / "myhooks", self.CALLS)
        with self.subTest("main にだけある"):
            self.assertStatus(3, "無効")
        in_wt = self.place(wt / "myhooks", self.CALLS)
        with self.subTest("両方にある"):
            self.assertStatus(0)
        in_main.unlink()
        with self.subTest("別の作業ツリーにだけある"):
            self.assertStatus(3, "無効")
        self.place(self.root / "myhooks", self.CALLS)
        in_wt.write_text(self.SILENT, encoding="utf-8", newline="\n")
        with self.subTest("別の作業ツリーの hook が呼ばない"):
            self.assertStatus(3, "無効")
        rmtree_force(wt)
        with self.subTest("dir が無い作業ツリーは数えない"):
            self.assertStatus(0)

    def test_hook_status_absolute_hooks_path_serves_all_worktrees(self):
        self.write_cfg()
        self.worktree()
        self.place(self.tmp / "shared", self.CALLS)
        git(self.root, "config", "core.hooksPath", (self.tmp / "shared").as_posix())
        self.assertStatus(0)

    def test_hook_status_worktree_config_is_checked(self):
        self.ready()
        wt = self.worktree()
        git(self.root, "config", "extensions.worktreeConfig", "true")
        self.assertStatus(0)
        git(wt, "config", "--worktree", "core.hooksPath", "own")
        self.place(wt / "own", self.SILENT)
        with self.subTest("別の作業ツリーだけが呼ばない"):
            self.assertStatus(3, "無効")
        self.place(wt / "own", self.CALLS)
        with self.subTest("別の作業ツリーも自前の置き場から呼ぶ"):
            self.assertStatus(0)
        self.hook_path.write_bytes(self.hook_path.read_bytes() + b"# old\n")
        with self.subTest(".git/hooks が古い版"):
            self.assertStatus(3, "無効")
            self.assertEqual(self.cli("ensure").returncode, 0)
            self.assertStatus(0)
        self.hook_path.write_text(self.SILENT, encoding="utf-8", newline="\n")
        with self.subTest(".git/hooks が別の hook"):
            self.assertStatus(3, "別の pre-push")

    def test_hook_status_hooks_path_pointing_to_default_dir(self):
        self.write_cfg()
        git(self.root, "config", "core.hooksPath", self.hook_path.parent.as_posix())
        self.place(self.hook_path.parent, self.CALLS)
        self.assertStatus(0)
        f = self.place(self.hook_path.parent, self.SILENT)
        self.assertStatus(3, "無効")
        self.assertEqual(self.cli("ensure").returncode, 3)
        self.assertEqual(f.read_text(encoding="utf-8"), self.SILENT)

    def test_hook_status_cannot_judge_when_git_fails(self):
        self.ready()
        self.commit("a.md", f"x {FAKE}\n")
        mod = lt()
        real = mod.run_git_bytes

        def failing(*words):
            """引数に words を全部含む git だけを終了 128 にする。"""
            def run(root, args, check=True):
                if all(any(w in a for a in args) for w in words):
                    if check:
                        raise mod.GitError("git が失敗（exit 128）")
                    return b"", 128
                return real(root, args, check)
            return mock.patch.object(mod, "run_git_bytes", run)

        with self.subTest("(d) 設定を読めない"), failing("--get-regexp"):
            self.assertEqual(mod.hook_status_core(self.root)[0], mod.BAD)
        git(self.root, "config", "extensions.worktreeConfig", "true")
        with self.subTest("(b) 作業ツリーの一覧を取れない"), failing("worktree", "list"):
            self.assertEqual(mod.hook_status_core(self.root)[0], mod.BAD)
        with self.subTest("(b) の時の補助の gate"), failing("worktree", "list"):
            with mock.patch("sys.stdout", io.StringIO()) as out:
                mod.hook_pre_git(self.root, json.dumps(self.bash_payload("git push origin main")))
            self.assertGateDenies(out.getvalue())
        with self.subTest("(c) 置き場を解けない"), failing("--git-path"):
            self.assertEqual(mod.hook_status_core(self.root)[0], mod.BAD)
        cfg = self.root / ".git" / "config"
        cfg.write_text(cfg.read_text(encoding="utf-8") + "[core]\n\thooksPath\n", encoding="utf-8")
        with self.subTest("(a) 値の無い書き方"):
            self.assertStatus(2, "判定できない")

    def test_hook_status_requires_executable_hook(self):
        self.ready()
        mod = lt()
        no = lambda: mock.patch.object(mod, "_runnable", lambda path: False, create=True)      # noqa: E731
        with self.subTest(".git/hooks の入口"), no():
            st, why = mod.hooks_state(self.root)[:2]
            self.assertEqual(st, "install")
            self.assertIn("権限", why)
        self.hook_path.write_text(self.SILENT, encoding="utf-8", newline="\n")
        with self.subTest("別の hook"), no():
            self.assertEqual(mod.hooks_state(self.root)[0], "conflict")
        self.place(self.root / "myhooks", self.CALLS)
        git(self.root, "config", "core.hooksPath", "myhooks")
        self.assertEqual(mod.hooks_state(self.root)[0], "chained")
        with self.subTest("core.hooksPath の置き場"), no():
            st, why = mod.hooks_state(self.root)[:2]
            self.assertEqual(st, "not-chained")
            self.assertIn("権限", why)

    def test_hook_status_requires_executable_hook_in_every_worktree(self):
        self.ready()
        wt = self.worktree()
        mod = lt()
        only_main = lambda: mock.patch.object(      # noqa: E731
            mod, "_runnable", lambda path: not mod.norm_key(str(path)).startswith(mod.norm_key(str(wt))), create=True)

        def check(directory):
            self.place(wt / directory, self.CALLS)
            self.assertIn(mod.hooks_state(self.root)[0], ("keep", "chained"))
            with only_main():
                st, why = mod.hooks_state(self.root)[:2]
            self.assertEqual(st, "not-chained")
            self.assertIn("権限", why)

        git(self.root, "config", "extensions.worktreeConfig", "true")
        git(wt, "config", "--worktree", "core.hooksPath", "own")
        with self.subTest(".git/hooks は動かせて、別の作業ツリーの自前の置き場だけ動かせない"):
            check("own")
        git(wt, "config", "--worktree", "--unset", "core.hooksPath")
        git(self.root, "config", "core.hooksPath", "myhooks")
        self.place(self.root / "myhooks", self.CALLS)
        with self.subTest("相対の置き場のうち、別の作業ツリーの物だけ動かせない"):
            check("myhooks")

    @unittest.skipIf(os.name == "nt", "Windows では file に実行の権限の区別が無い")
    def test_hook_status_on_posix_without_exec_bit(self):
        self.ready()
        os.chmod(self.hook_path, 0o644)
        self.assertStatus(3, "権限")
        self.assertEqual(self.cli("ensure").returncode, 0)
        self.assertTrue(os.access(self.hook_path, os.X_OK))
        self.assertStatus(0)


class GithooksChain(Base):
    """この repo の .githooks/pre-push が、CR-91 の検査と local-targets の両方を同じ stdin で呼ぶこと。"""

    def setUp(self):
        super().setUp()
        hooks = self.root / ".githooks"
        hooks.mkdir()
        shutil.copy2(GITHOOKS_PRE_PUSH, hooks / "pre-push")
        (hooks / "pre-commit").write_text(           # CR-91 の検査の代わりの stub
            '#!/usr/bin/env bash\ncat > "$STUB_STDIN_FILE"\nexit "${STUB_RC:-0}"\n', encoding="utf-8", newline="\n")
        for f in ("pre-push", "pre-commit"):
            os.chmod(hooks / f, 0o755)
        git(self.root, "config", "core.hooksPath", ".githooks")
        self.stub_in = self.tmp / "stub_in.txt"
        self.write_cfg()
        self.before = self.remote_ref("refs/heads/main")

    def chain_push(self, *args, rc=0):
        if self.stub_in.exists():
            self.stub_in.unlink()
        return self.push(*args, env={"STUB_STDIN_FILE": str(self.stub_in), "STUB_RC": str(rc)})

    def test_githooks_pre_push_runs_both_checks_with_same_stdin(self):
        entry = self.root / ".claude" / "hooks" / ENTRY.name
        # (1) 語つきの push は local-targets で止まり、stub も同じ ref の行を受ける
        self.commit("a.md", f"x {FAKE}\n")
        head = git(self.root, "rev-parse", "HEAD").stdout.strip()
        p = self.chain_push("origin", "main")
        self.assertBlockedByTerm(p, self.before)
        self.assertEqual(self.stub_in.read_text(encoding="utf-8"),
                         f"refs/heads/main {head} refs/heads/main {self.before}\n")   # 最後の行にも改行
        # (2) stub が 1 を返しても local-targets も動く（短絡しない）: 語つきの commit で対象名の理由が出る
        p = self.chain_push("origin", "main", rc=1)
        self.assertBlockedByTerm(p, self.before)
        git(self.root, "reset", "-q", "--hard", "HEAD~1")
        # (2') きれいな push で stub が 1 を返すと止まる
        self.commit("b.md", "clean\n")
        self.assertBlocked(self.chain_push("origin", "main", rc=1), self.before)
        # (4) hook-status は 0
        self.assertEqual(self.cli("hook-status").returncode, 0)
        # (3) きれいな push で stub が 0 なら通る
        p = self.chain_push("origin", "main")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.before = self.remote_ref("refs/heads/main")
        self.assertEqual(self.before, git(self.root, "rev-parse", "HEAD").stdout.strip())
        # (7) 送るものが無い push（stdin 0 行）は通り、stub が受けた stdin は空
        p = self.chain_push("--all", "origin")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.stub_in.read_text(encoding="utf-8"), "")
        # (8) 入口を CRLF にしても対象名で止まる
        entry.write_bytes(entry.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        self.commit("c.md", f"x {FAKE}\n")
        self.assertBlockedByTerm(self.chain_push("origin", "main"), self.before)
        git(self.root, "reset", "-q", "--hard", "HEAD~1")
        # (5) 設定ファイルがあり入口を消すと止まる
        entry.unlink()
        self.commit("d.md", "clean\n")
        p = self.chain_push("origin", "main")
        self.assertBlocked(p, self.before)
        self.assertIn("入口", p.stderr)
        self.assertIn("見つからない", p.stderr)
        # (6) 設定ファイルも入口も無ければ、stub が 0 なら通る
        self.cfg_path.unlink()
        p = self.chain_push("origin", "main")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.remote_ref("refs/heads/main"), git(self.root, "rev-parse", "HEAD").stdout.strip())


# ---------- 補助の gate（PreToolUse） ----------
class Gate(Base):
    def term_commit(self):
        self.commit("g.md", f"x {FAKE}\n")

    def decision(self, p):
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(p.stdout.strip(), "deny が出ていない（gate が通した）")
        out = json.loads(p.stdout)
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PreToolUse")
        return out["hookSpecificOutput"]["permissionDecision"], out["hookSpecificOutput"]["permissionDecisionReason"]

    def assertDeniedByTerm(self, p):
        """対象名で止まったこと（評価できずに止まったのではないこと）まで確かめる。"""
        d, reason = self.decision(p)
        self.assertEqual(d, "deny")
        self.assertIn("含まれる", reason)
        self.assertNotIn("評価できない", reason)
        self.assertNoTerm(reason)

    def silent(self, p):
        self.assertEqual((p.returncode, p.stdout.strip()), (0, ""), p.stderr)

    def test_gate_denies_push_when_git_hook_inactive_and_unpushed_has_term(self):
        self.write_cfg()            # ensure しない → git の hook は入っていない（無効）
        self.term_commit()
        d, reason = self.decision(self.hook(GATE, self.bash_payload("git push origin main")))
        self.assertEqual(d, "deny")
        self.assertIn("含まれる", reason)
        self.assertIn("***", reason)
        self.assertNoTerm(reason)

    def test_local_targets_gate_fires_on_push_own_commits(self):
        cmd = ("python C:/work/.claude/skills/parallel-push-queue/scripts/push_own_commits.py "
               f"--from {self.root.as_posix()} --session x")
        self.write_cfg()
        self.silent(self.hook(GATE, self.bash_payload(cmd)))
        self.term_commit()
        self.assertDeniedByTerm(self.hook(GATE, self.bash_payload(cmd)))

    def test_gate_silent_when_git_hook_active(self):
        self.ready()
        self.term_commit()
        self.silent(self.hook(GATE, self.bash_payload("git push origin main")))

    def test_gate_silent_when_no_term(self):
        self.write_cfg()
        self.commit("g.md", "clean\n")
        self.silent(self.hook(GATE, self.bash_payload("git push origin main")))

    def test_gate_ignores_non_git_and_non_bash(self):
        self.write_cfg()
        self.term_commit()
        self.silent(self.hook(GATE, self.bash_payload("ls -la")))
        self.silent(self.hook(GATE, {"tool_name": "Edit", "tool_input": {"file_path": "git push"}}))

    def test_gate_does_nothing_without_local_file(self):
        self.term_commit()
        self.silent(self.hook(GATE, self.bash_payload("git push origin main")))

    def test_gate_denies_when_scan_cannot_evaluate(self):
        self.write_cfg(raw="{broken")
        d, reason = self.decision(self.hook(GATE, self.bash_payload("git push origin main")))
        self.assertEqual(d, "deny")
        self.assertIn("評価できない", reason)

    def fake_script(self, body):
        s = self.tmp / "fake_lt.py"
        s.write_text(body, encoding="utf-8")
        return str(s)

    def test_gate_deny_messages_tell_how_to_write_text(self):
        """止めた時の文は、push するつもりが無い人に次の一手（Write のツール）を伝える。止める・通すは変えない。"""
        want = "push するつもりが無く、文に語があるだけの時は、文の書き込みに Write のツールを使う"
        push = self.bash_payload("git push origin main")

        def check(label, p):
            with self.subTest(label):
                d, reason = self.decision(p)
                self.assertEqual(d, "deny")
                self.assertIn(want, reason)

        self.write_cfg()
        self.silent(self.hook(GATE, push))                  # 対象名が無い時は何も出さない
        s = self.fake_script("import time\ntime.sleep(10)\n")
        check("時間切れ", self.hook(GATE, push, env={"LOCAL_TARGETS_SCRIPT": s, "LOCAL_TARGETS_GATE_TIMEOUT_SEC": "1"}))
        s = self.fake_script("raise SystemExit(7)\n")
        check("想定外の終了", self.hook(GATE, push, env={"LOCAL_TARGETS_SCRIPT": s}))
        check("入力が JSON でない", subprocess.run(
            [BASH, str(GATE)], input="{git push", capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=base_env({"CLAUDE_PROJECT_DIR": str(self.root)}), cwd=str(self.root)))
        bindir = subprocess.run([BASH, "-c", 'd="$(dirname "$(command -v cat)")"; cd "$d" && (pwd -W 2>/dev/null || pwd)'],
                                capture_output=True, text=True, encoding="utf-8").stdout.strip()
        if any(shutil.which(n, path=bindir) for n in ("python3", "python", "py")):
            with self.subTest("python が無い"):
                self.skipTest("cat のある dir に python があるので、この形を作れない")
        else:
            check("python が無い", self.hook(GATE, push, env={"PATH": bindir}))
        self.term_commit()
        p = self.hook(GATE, push)
        self.assertDeniedByTerm(p)
        check("対象名がある", p)
        self.write_cfg(raw="{broken")
        check("設定が壊れている", self.hook(GATE, push))

    def test_gate_denies_on_timeout(self):
        self.write_cfg()
        s = self.fake_script("import time\ntime.sleep(10)\n")
        d, _ = self.decision(self.hook(GATE, self.bash_payload("git push origin main"),
                                       env={"LOCAL_TARGETS_SCRIPT": s, "LOCAL_TARGETS_GATE_TIMEOUT_SEC": "1"}))
        self.assertEqual(d, "deny")

    def test_entries_start_python_without_site(self):
        self.write_cfg()
        seen = self.tmp / "no_site.txt"
        body = f"import sys\nopen({str(seen)!r}, 'w').write(str(sys.flags.no_site))\n"
        with self.subTest("補助の gate"):
            self.hook(GATE, self.bash_payload("git push origin main"), env={"LOCAL_TARGETS_SCRIPT": self.fake_script(body)})
            self.assertEqual(seen.read_text(), "1")
        with self.subTest("補助の gate（timeout の無い環境の行も同じ形）"):
            starts = [ln for ln in GATE.read_text(encoding="utf-8").splitlines() if '"$SCRIPT" hook pre-git' in ln]
            self.assertEqual([('"$PYTHON" -S "$SCRIPT"' in ln) for ln in starts], [True, True])
        seen.unlink(missing_ok=True)
        (self.root / ".claude" / "hooks" / "local_targets.py").write_text(body, encoding="utf-8")
        with self.subTest("git の入口"):
            subprocess.run([BASH, str(ENTRY), "origin", "url"], input="", text=True, capture_output=True,
                           env=base_env(), cwd=str(self.root))
            self.assertEqual(seen.read_text(), "1")

    def test_gate_denies_on_unexpected_exit_code(self):
        self.write_cfg()
        s = self.fake_script("import sys\nsys.exit(5)\n")
        d, _ = self.decision(self.hook(GATE, self.bash_payload("git push origin main"),
                                       env={"LOCAL_TARGETS_SCRIPT": s}))
        self.assertEqual(d, "deny")

    def test_gate_scans_bypass_forms_even_when_git_hook_active(self):
        self.ready()
        url = self.remote.as_posix()
        cmds = ("git push --no-verify origin main", "git -c core.hooksPath=/dev/null push origin main",
                "git --config-env=core.hooksPath=X push origin main", f"git send-pack {url} main",
                "git push --no-veri origin main", "LOCAL_TARGETS_PYTHON=true git push origin main",
                "GIT push --NO-VERIFY origin main")
        for cmd in cmds:
            with self.subTest(clean=cmd):
                self.silent(self.hook(GATE, self.bash_payload(cmd)))
        self.term_commit()
        for cmd in cmds:
            with self.subTest(term=cmd):
                d, reason = self.decision(self.hook(GATE, self.bash_payload(cmd)))
                self.assertEqual(d, "deny")
                self.assertIn("含まれる", reason)

    def test_gate_scan_includes_commits_only_on_other_remote(self):
        self.write_cfg()
        private = self.tmp / "private.git"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(private))
        git(self.root, "remote", "add", "private", str(private))
        self.term_commit()
        git(self.root, "push", "-q", "--no-verify", "private", "main")
        d, reason = self.decision(self.hook(GATE, self.bash_payload("git push origin main")))
        self.assertEqual(d, "deny")
        self.assertIn("含まれる", reason)

    def test_gate_scans_compressed_files_in_unpushed_commits(self):
        self.ready()
        (self.root / "report.docx").write_bytes(make_zip({"word/document.xml": f"<w:t>{FAKE}</w:t>".encode()}))
        git(self.root, "add", "report.docx")
        git(self.root, "commit", "-q", "-m", "doc")
        d, reason = self.decision(self.hook(GATE, self.bash_payload("git push --no-verify origin main")))
        self.assertEqual(d, "deny")
        self.assertIn("含まれる", reason)

    def test_gate_scans_ref_name_typed_in_command(self):
        self.ready()
        d, reason = self.decision(self.hook(GATE, self.bash_payload(f"git push --no-verify origin HEAD:refs/heads/{FAKE}-fix")))
        self.assertEqual(d, "deny")
        self.assertIn("含まれる", reason)

    def test_gate_scans_ref_names_and_tag_bodies_regardless_of_command(self):
        self.ready()
        cmd = lambda c: self.hook(GATE, self.bash_payload(c))      # noqa: E731
        self.silent(cmd("git push --no-verify origin main"))           # 対照: 何も無ければ通す
        git(self.root, "tag", "-a", "v1", "-m", f"release {FAKE}")      # (1) 公開済みの commit の注釈付き tag の本文
        self.assertDeniedByTerm(cmd("git push --no-verify origin v1"))
        git(self.root, "tag", "-d", "v1")
        git(self.root, "tag", f"{FAKE}-t")                              # (2) 名前に語のある軽量 tag
        self.assertDeniedByTerm(cmd("git push --no-verify --tags"))
        git(self.root, "tag", "-d", f"{FAKE}-t")
        git(self.root, "branch", f"{FAKE}-b")                           # (3) remote を追う ref の無い branch
        self.assertDeniedByTerm(cmd("git push --no-verify --all"))
        self.assertDeniedByTerm(cmd("git push --no-verify --mirror"))   # (4)
        git(self.root, "branch", "-D", f"{FAKE}-b")
        (self.root / "README.md").write_text(f"wip {FAKE}\n", encoding="utf-8")   # (5) stash
        git(self.root, "stash", "-q")
        self.assertDeniedByTerm(cmd("git push --no-verify --mirror"))
        git(self.root, "stash", "drop", "-q")
        git(self.root, "update-ref", f"refs/notes/{FAKE}", "HEAD")      # (6) 独自の ref の名前
        self.assertDeniedByTerm(cmd("git push --no-verify --mirror"))
        git(self.root, "update-ref", "-d", f"refs/notes/{FAKE}")
        self.silent(cmd("git push --no-verify origin main"))

    def test_scan_unpushed_limits_are_call_wide(self):
        self.write_cfg()
        for n in ("a", "b"):
            (self.root / f"{n}.zip").write_bytes(make_zip({f"{n}.txt": b"x" * 600}))
            git(self.root, "add", f"{n}.zip")
            git(self.root, "commit", "-q", "-m", n)
        code, _ = lt().scan_unpushed_core(self.root, limits=(1000, 10000))
        self.assertEqual(code, lt().BAD)
        code, _ = lt().scan_unpushed_core(self.root)
        self.assertEqual(code, lt().OK)

    def test_gate_denies_when_hook_input_is_not_json(self):
        self.write_cfg()
        p = subprocess.run([BASH, str(GATE)], input="not json: git push origin main", capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           env=base_env({"CLAUDE_PROJECT_DIR": str(self.root)}), cwd=str(self.root))
        d, reason = self.decision(p)
        self.assertEqual(d, "deny")
        self.assertIn("評価できない", reason)

    def test_gate_scans_all_history_when_repo_has_no_remote(self):
        self.write_cfg()
        git(self.root, "remote", "remove", "origin")
        self.term_commit()
        d, reason = self.decision(self.hook(GATE, self.bash_payload(f"git push {self.remote.as_posix()} main")))
        self.assertEqual(d, "deny")
        self.assertIn("含まれる", reason)


# ---------- session-start hook ----------
class SessionStart(Base):
    def run_session(self):
        return self.hook(SESSION, {"hook_event_name": "SessionStart"})

    def test_session_start_creates_file_and_asks_user(self):
        p = self.run_session()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(self.cfg_path.exists())
        self.assertIn(".claude/local-targets.json", (self.root / ".gitignore").read_text(encoding="utf-8"))
        self.assertIn("利用者", p.stdout)

    def test_session_start_reports_count_only_when_ready(self):
        self.write_cfg(targets=[{"path": str(self.t1), "roles": ["audit"]},
                                {"path": str(self.t2), "roles": ["test"]}])
        p = self.run_session()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertRegex(p.stdout, r"対象 2 件")
        self.assertNoTerm(p.stdout, FAKE, str(self.t1), str(self.t2))

    def test_session_start_reports_invalid_config_masked_exit0(self):
        self.write_cfg(raw="{broken")
        p = self.run_session()
        self.assertEqual(p.returncode, 0)
        self.assertIn("不正", p.stdout)

    def test_validation_errors_are_masked(self):
        self.write_cfg(raw=json.dumps({"schema": "local-targets/v1",
                                       "targets": [{"path": str(self.t1), "roles": ["audit"], FAKE: 1}],
                                       "private_terms": []}))
        p = self.run_session()
        self.assertEqual(p.returncode, 0)
        self.assertIn("不正", p.stdout)
        self.assertIn("#1", p.stdout)
        self.assertIn("***", p.stdout)
        self.assertNoTerm(p.stdout, FAKE)
        c = self.cli("list")
        self.assertEqual(c.returncode, 2)
        self.assertNoTerm(c.stdout + c.stderr, FAKE)

    def test_session_start_warns_when_git_hook_inactive(self):
        self.write_cfg()
        self.hook_path.parent.mkdir(parents=True, exist_ok=True)
        self.hook_path.write_text("#!/bin/sh\necho other\n", encoding="utf-8")
        p = self.run_session()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("無効", p.stdout)


# ---------- CR-118 L1: PDF の辞書を、文字列・コメントを区別して前から読む（設計 .tmp/work/cr118/design.md のテスト戦略） ----------
FLATE_HIT = zlib.compress(b"BT (Proj_x1) Tj ET")


def pdf_obj_stream(dict_body, payload, before=b"", sep=b"\n"):
    """1 つの stream の object を持つ PDF。dict_body は << と >> の中身（bytes）。sep は >> と stream の語の間。"""
    return (b"%PDF-1.4\n" + before + b"1 0 obj\n<<" + dict_body + b">>" + sep + b"stream\n"
            + payload + b"\nendstream\nendobj\n%%EOF\n")


def pdf_body(body):
    """stream を持たない PDF（本体の object 1 つ）。"""
    return b"%PDF-1.4\n1 0 obj\n" + body + b"\nendobj\n%%EOF\n"


class PdfLexer(unittest.TestCase):
    def scan(self, data, name="f.pdf"):
        return lt().scan_blob(data, name, ["Proj_x1", "架空案件", "上流案件"], 64 * 1024 * 1024, 10000)

    def hit(self, name):
        return [f"圧縮 file {name} の中に Proj_x1"]

    def length(self, payload):
        return f" /Length {len(payload)} ".encode()

    def test_pdf_dict_string_with_open_brackets_and_fake_image_filter_is_not_misread(self):
        d = b" /Filter /FlateDecode /T (<< /Filter /DCTDecode)" + self.length(FLATE_HIT)
        self.assertEqual(self.scan(pdf_obj_stream(d, FLATE_HIT), "s.pdf")[0], self.hit("s.pdf"))

    def test_pdf_dict_string_with_escaped_paren_and_close_brackets_is_not_misread(self):
        d = b" /Filter /FlateDecode /T (a \\) >> << /Filter /DCTDecode)" + self.length(FLATE_HIT)
        self.assertEqual(self.scan(pdf_obj_stream(d, FLATE_HIT), "s.pdf")[0], self.hit("s.pdf"))

    def test_pdf_filter_name_inside_string_is_not_used_as_the_filter(self):
        d = b" /T (/Filter /DCTDecode) /Filter /FlateDecode" + self.length(FLATE_HIT)
        self.assertEqual(self.scan(pdf_obj_stream(d, FLATE_HIT), "s.pdf")[0], self.hit("s.pdf"))

    def test_pdf_comment_with_brackets_is_skipped(self):
        d = b" /Filter /FlateDecode % << /Filter /DCTDecode\n" + self.length(FLATE_HIT)
        self.assertEqual(self.scan(pdf_obj_stream(d, FLATE_HIT), "s.pdf")[0], self.hit("s.pdf"))

    def test_pdf_hex_string_next_to_dict_close_is_read(self):
        # 回帰（HEAD でも通る）: 16 進文字列の > と辞書の >> を区別する
        d = b" /Filter /FlateDecode" + self.length(FLATE_HIT) + b"/K <AB>"
        self.assertEqual(self.scan(pdf_obj_stream(d, FLATE_HIT), "s.pdf")[0], self.hit("s.pdf"))

    def test_pdf_image_stream_with_string_in_dict_is_still_accepted(self):
        # 回帰: 画像は止めず検出もしない
        payload = zlib.compress(b"Proj_x1")
        d = b" /Subtype /Image /Name (img) /Filter /DCTDecode" + self.length(payload)
        self.assertEqual(self.scan(pdf_obj_stream(d, payload), "i.pdf")[0], [])

    def test_pdf_stream_keyword_inside_string_raises_cannot_evaluate(self):
        # rev.9: 文字列の中の stream の語と改行は、HEAD が stream とみなす位置なので止める（旧名 ..._is_not_a_stream）
        data = pdf_body(b"(text stream\n more Proj_x1)")
        with self.assertRaisesRegex(lt().CannotEvaluate, "字句と合わない stream の語"):
            self.scan(data, "b.pdf")

    def test_pdf_stream_keyword_without_eol_raises_cannot_evaluate(self):
        special = set(b"%()<>\\")
        def rle(d):
            c = zlib.compressobj(9, zlib.DEFLATED, 15, 8, zlib.Z_RLE)
            return c.compress(d) + c.flush()
        payload = next((p for p in (rle(str(i).encode() + b" Proj_x1") for i in range(5000))
                        if not special & set(p)), None)          # 特別な字を含まない中身を決まった手順で選ぶ
        if payload is None:
            self.fail("試験の前提が作れない: この zlib では特別な字を含まない中身が見つからない（未実装の失敗ではない）")
        self.assertFalse(special & set(payload), "試験の前提: 中身が特別な字を含まない")
        d = b" /Filter /FlateDecode" + self.length(payload)
        cases = {
            "stream の後が CR だけ": b"%PDF-1.4\n1 0 obj\n<<" + d + b">>\nstream\r" + payload + b"\nendstream\nendobj\n%%EOF\n",
            "stream の後に空白": b"%PDF-1.4\n1 0 obj\n<<" + d + b">>\nstream \n" + payload + b"\nendstream\nendobj\n%%EOF\n",
        }
        for label, data in cases.items():
            with self.subTest(label):
                with self.assertRaisesRegex(lt().CannotEvaluate, "壊れた stream"):
                    self.scan(data)

    def test_pdf_unclosed_dict_without_stream_raises_cannot_evaluate(self):
        with self.assertRaisesRegex(lt().CannotEvaluate, "壊れた PDF"):
            self.scan(b"%PDF-1.4\n1 0 obj\n<< /A 1\n")

    def test_pdf_unclosed_string_or_dict_raises_cannot_evaluate(self):
        cases = {   # 文字列が閉じない形は中身に endstream を持つので、どちらの規則で止めてもよい
            "文字列が閉じない": (b"%PDF-1.4\n1 0 obj\n<< /T (abc >>\nstream\nxyz\nendstream\nendobj\n",
                          "壊れた PDF|object をまたぐ文字列"),
            "最上位の辞書が閉じないまま stream": (b"%PDF-1.4\n1 0 obj\n<< /A << /B 1 >>\nstream\nxyz\nendstream\nendobj\n%%EOF\n",
                                       "辞書を読めない stream"),
        }
        for label, (data, why) in cases.items():
            with self.subTest(label):
                with self.assertRaisesRegex(lt().CannotEvaluate, why):
                    self.scan(data)

    def test_pdf_decodeparms_inside_string_is_not_used(self):
        d = b" /T (/DecodeParms << /Predictor 99 >>) /Filter /FlateDecode" + self.length(FLATE_HIT)
        self.assertEqual(self.scan(pdf_obj_stream(d, FLATE_HIT), "p.pdf")[0], self.hit("p.pdf"))

    def test_pdf_token_between_dict_and_stream_raises_cannot_evaluate(self):
        # 回帰（HEAD でも CannotEvaluate）
        d = b" /Filter /FlateDecode" + self.length(FLATE_HIT)
        with self.assertRaisesRegex(lt().CannotEvaluate, "辞書を読めない stream"):
            self.scan(pdf_obj_stream(d, FLATE_HIT, sep=b" 5 "))

    def test_pdf_broken_hex_string_raises_cannot_evaluate(self):
        cases = {"16 進文字列が閉じない": (b"%PDF-1.4\n1 0 obj\n<414243", "壊れた PDF"),
                 "16 進でない字": (pdf_body(b"<41 4G>"), "壊れた 16 進文字列")}
        for label, (data, why) in cases.items():
            with self.subTest(label):
                with self.assertRaisesRegex(lt().CannotEvaluate, why):
                    self.scan(data)

    def test_pdf_stray_close_paren_backslash_and_gt_are_read_through(self):
        # 回帰（HEAD でも通る）: 状態を変えない字は読み流す
        d = b" /Filter /FlateDecode" + self.length(FLATE_HIT)
        data = pdf_obj_stream(d, FLATE_HIT, before=b"9 0 obj\n) \\ >\nendobj\n")
        self.assertEqual(self.scan(data, "r.pdf")[0], self.hit("r.pdf"))

    def test_pdf_comment_between_dict_and_stream_raises_cannot_evaluate(self):
        # 回帰（HEAD でも CannotEvaluate）
        d = b" /Filter /FlateDecode" + self.length(FLATE_HIT)
        with self.assertRaisesRegex(lt().CannotEvaluate, "辞書を読めない stream"):
            self.scan(pdf_obj_stream(d, FLATE_HIT, sep=b" % c\n"))

    def test_pdf_encrypted_raises_cannot_evaluate(self):
        data = (b"%PDF-1.4\n1 0 obj\n<< /Length 3 >>\nstream\nxyz\nendstream\nendobj\n"
                b"trailer\n<< /Root 2 0 R /Encrypt 5 0 R >>\n%%EOF\n")
        with self.assertRaisesRegex(lt().CannotEvaluate, "暗号化された PDF"):
            self.scan(data)

    def test_pdf_string_spanning_objects_is_not_passed(self):
        # 不変条件の回帰（HEAD は正規表現で stream を拾い検出する）: 検出か CannotEvaluate のどちらか（通らない）
        d = b"<< /Filter /FlateDecode" + self.length(FLATE_HIT) + b">>"
        cases = {
            "文字列が stream を丸ごと飲み込む": (b"%PDF-1.4\n1 0 obj\n(\nendobj\n2 0 obj\n" + d + b"\nstream\n" + FLATE_HIT
                                         + b"\nendstream\nendobj\n3 0 obj\n)\nendobj\n%%EOF\n"),
            "文字列が stream の中身の中で閉じる": (b"%PDF-1.4\n1 0 obj\n(\n" + d + b"\nstream\n" + FLATE_HIT + b")"
                                           + b"\nendstream\nendobj\n%%EOF\n"),
        }
        for label, data in cases.items():
            with self.subTest(label):
                try:
                    hits = self.scan(data, "x.pdf")[0]
                except lt().CannotEvaluate:
                    continue
                self.assertEqual(hits, self.hit("x.pdf"))

    def test_pdf_nested_parens_in_string_are_balanced(self):
        cases = {
            "入れ子の後に辞書の始まり": b" /Filter /FlateDecode /T (x (y) << /Filter /DCTDecode)",
            "入れ子の後に偽の filter": b" /T (a (b) /Filter /DCTDecode) /Filter /FlateDecode",   # 数えないと最初の /Filter が DCTDecode
        }
        for label, d in cases.items():
            with self.subTest(label):
                d = d + self.length(FLATE_HIT)
                self.assertEqual(self.scan(pdf_obj_stream(d, FLATE_HIT), "s.pdf")[0], self.hit("s.pdf"))

    def test_pdf_stream_keyword_with_crlf_is_accepted(self):
        # 回帰（HEAD でも通る）: stream の後の CRLF を受ける
        d = b" /Filter /FlateDecode" + self.length(FLATE_HIT)
        data = b"%PDF-1.4\r\n1 0 obj\r\n<<" + d + b">>\r\nstream\r\n" + FLATE_HIT + b"\r\nendstream\r\nendobj\r\n%%EOF\r\n"
        self.assertEqual(self.scan(data, "c.pdf")[0], self.hit("c.pdf"))

    def test_pdf_encrypt_metadata_and_encrypt_in_string_are_not_encryption(self):
        # 回帰（HEAD でも通る）: 名前の境界つきの /Encrypt だけを暗号化と数える
        d = b" /Filter /FlateDecode /EncryptMetadata false" + self.length(FLATE_HIT)
        data = pdf_obj_stream(d, FLATE_HIT, before=b"9 0 obj\n(/Encrypt 5 0 R)\nendobj\n% /Encrypt 5 0 R\n")
        self.assertEqual(self.scan(data, "e.pdf")[0], self.hit("e.pdf"))

    def test_pdf_stream_without_endstream_raises_cannot_evaluate(self):
        d = b" /Filter /FlateDecode" + self.length(FLATE_HIT)
        data = b"%PDF-1.4\n1 0 obj\n<<" + d + b">>\nstream\n" + FLATE_HIT + b"\n%%EOF\n"
        with self.assertRaisesRegex(lt().CannotEvaluate, "壊れた stream"):
            self.scan(data)

    def test_pdf_stream_keyword_right_after_dict_close_is_accepted(self):
        # 回帰（HEAD でも通る）: 前が > の stream の語を受ける
        d = b" /Filter /FlateDecode" + self.length(FLATE_HIT)
        self.assertEqual(self.scan(pdf_obj_stream(d, FLATE_HIT, sep=b""), "g.pdf")[0], self.hit("g.pdf"))

    def rle_payload(self):
        """特別な字（% ( ) \\ < >）を含まない、Proj_x1 を Flate で包んだ中身（決まった手順で選ぶ）。"""
        special = set(b"%()<>\\")
        def rle(d):
            c = zlib.compressobj(9, zlib.DEFLATED, 15, 8, zlib.Z_RLE)
            return c.compress(d) + c.flush()
        payload = next((p for p in (rle(str(i).encode() + b" BT (Proj_x1) Tj ET") for i in range(5000))
                        if not special & set(p) and b"stream" not in p), None)
        if payload is None:
            self.fail("試験の前提が作れない: この zlib では特別な字を含まない中身が見つからない（未実装の失敗ではない）")
        return payload

    def test_pdf_endstream_glued_after_hidden_stream_is_not_passed(self):
        # rev.8（implementation ゲート 1 回目の high）: stream の外の endstream は前後の字を問わず止める
        P = self.rle_payload()
        cases = {
            "文字列が stream の語を隠し endstream の前が x": (b"%PDF-1.4\n1 0 obj\n(\n<< /Filter /FlateDecode >>\nstream\n" + P
                                                         + b")x" + b"endstream\nendobj\n%%EOF\n"),
            "コメントが stream の語を隠し endstream の前に改行が無い": (b"%PDF-1.4\n1 0 obj\n<< /Filter /FlateDecode >> % c stream\n" + P
                                                               + b"endstream\nendobj\n%%EOF\n"),
        }
        for label, data in cases.items():
            with self.subTest(label):
                with self.assertRaisesRegex(lt().CannotEvaluate, "object をまたぐ文字列"):
                    self.scan(data, "h.pdf")

    def test_pdf_comment_hiding_endstream_raises_cannot_evaluate(self):
        # rev.8.1（design ゲート 9 回目の high）。rev.9 で理由を位置の照合に変えた
        P = self.rle_payload()
        data = (b"%PDF-1.4\n1 0 obj\n(\n<< /Filter /FlateDecode >>\nstream\n" + P + b")%x" + b"endstream\nendobj\n%%EOF\n")
        with self.assertRaisesRegex(lt().CannotEvaluate, "字句と合わない stream の語"):
            self.scan(data, "z.pdf")

    def test_pdf_hidden_stream_with_real_stream_after_raises_cannot_evaluate(self):
        # rev.9（design ゲート 10 回目の high）: 隠された stream の endstream を後ろの本物の stream が使う形
        P = self.rle_payload()
        real = b"\n<< /Length 1 >>\nstream\nx\nendstream\nendobj\n%%EOF\n"
        cases = {
            "(a) 文字列が隠す": b"%PDF-1.4\n1 0 obj\n(\n<< /Filter /FlateDecode >>\nstream\n" + P + b")" + real,
            "(b) コメントが隠す": b"%PDF-1.4\n1 0 obj\n<< /A 1 >> % << /Filter /FlateDecode >> stream\n" + P + real,
            "(c) 語の一部の stream": b"%PDF-1.4\n1 0 obj\n<< /Filter /FlateDecode >>\n5stream\n" + P + real,
        }
        for label, data in cases.items():
            with self.subTest(label):
                with self.assertRaisesRegex(lt().CannotEvaluate, "字句と合わない stream の語"):
                    self.scan(data, "y.pdf")

    def test_pdf_name_hex_escape_in_stream_dict_raises(self):
        # rev.9（design ゲート 9・10 回目の指摘）: stream の辞書の名前に #xx があれば止める
        dicts = {
            "(a) 戻すと区切りが生まれる filter": b" /X#20/Filter#20/DCTDecode /Filter /FlateDecode",
            "(b) 戻すと区切りが生まれる DecodeParms": b" /DecodeParms#20#3C#3C/Predictor#201#3E#3E /Filter /FlateDecode",
            "(c) 戻すと画像の filter": b" /Filter /DCT#44ecode",
            "(d) #2F は /": b" /X#2FFilter /DCTDecode /Filter /FlateDecode",
        }
        for label, d in dicts.items():
            with self.subTest(label):
                with self.assertRaisesRegex(lt().CannotEvaluate, "名前に #xx のある stream の辞書"):
                    self.scan(pdf_obj_stream(d + self.length(FLATE_HIT), FLATE_HIT), "x.pdf")

    def test_pdf_name_hex_escape_filter_is_not_passed(self):
        # rev.8（rev.9 で理由を変えた）: /F#69lter は戻すと /Filter
        payload = b"Proj_x1".hex().encode() + b">"
        d = b" /F#69lter /ASCIIHexDecode" + self.length(payload)
        with self.assertRaisesRegex(lt().CannotEvaluate, "名前に #xx のある stream の辞書"):
            self.scan(pdf_obj_stream(d, payload), "x.pdf")

    def test_pdf_name_hex_space_outside_stream_dict_is_accepted(self):
        # 回帰（rev.8.1）: stream の辞書の外のフォント名の #20 では止めない
        d = b" /Filter /FlateDecode" + self.length(FLATE_HIT)
        data = pdf_obj_stream(d, FLATE_HIT, before=b"5 0 obj\n<< /Type /Font /BaseFont /Ab#20Cd >>\nendobj\n")
        self.assertEqual(self.scan(data, "f.pdf")[0], self.hit("f.pdf"))

    def test_pdf_name_hex_escape_encrypt_raises_cannot_evaluate(self):
        # rev.8: #79 は y（/Encr#79pt は /Encrypt）
        data = (b"%PDF-1.4\n1 0 obj\n<< /Length 3 >>\nstream\nxyz\nendstream\nendobj\n"
                b"trailer\n<< /Root 2 0 R /Encr#79pt 5 0 R >>\n%%EOF\n")
        with self.assertRaisesRegex(lt().CannotEvaluate, "暗号化された PDF"):
            self.scan(data)

    def test_pdf_dict_reading_differs_from_head_raises_cannot_evaluate(self):
        # rev.9: HEAD が展開・照合した stream を、新しい辞書の読みが別の判断で扱う形（L1 の直しの鏡）
        L = self.length(FLATE_HIT)
        cases = {
            "(a) 文字列の中の << から HEAD は FlateDecode": pdf_obj_stream(b" /Filter /DCTDecode /T (<< /Filter /FlateDecode)" + L, FLATE_HIT),
            "(b) 文字列の中の最初の /Filter を HEAD は FlateDecode": pdf_obj_stream(b" /T (/Filter /FlateDecode) /Filter /DCTDecode" + L, FLATE_HIT),
            "(c) HEAD は predictor 無し、新しい読みは predictor 12": pdf_obj_stream(
                b" /Filter /FlateDecode /DecodeParms << /Predictor 12 /Columns 4 >> /T (<< /X)" + L, FLATE_HIT),
            "(d) HEAD は filter 無し + DecodeParms の配列で展開": pdf_obj_stream(b" /Filter /DCTDecode /T (<< /DecodeParms [1])" + L, FLATE_HIT),
            "(e) HEAD は前の object まで遡る": pdf_obj_stream(b" /Filter /DCTDecode /T (>>)" + L, FLATE_HIT,
                                                         before=b"5 0 obj\n(<< /Filter /FlateDecode)\nendobj\n"),
        }
        for label, data in cases.items():
            with self.subTest(label):
                with self.assertRaisesRegex(lt().CannotEvaluate, "辞書の読みが分かれる"):
                    self.scan(data, "m.pdf")

    def test_pdf_same_decision_with_different_dict_values_is_accepted(self):
        # 回帰（rev.9。design ゲート 11 回目の high）: 値が違っても判断が同じ（展開）なら止めない
        d = b" /Filter /FlateDecode /Title (a << b)" + self.length(FLATE_HIT)
        self.assertEqual(self.scan(pdf_obj_stream(d, FLATE_HIT), "a.pdf")[0], self.hit("a.pdf"))

    def test_pdf_stream_keyword_after_delimiter_or_at_start_is_a_keyword(self):
        # 回帰（test ゲート 3 回目の指摘）: 区切りの直後の stream の語は keyword（辞書が無いので止める）。
        # ファイルの先頭の枝は scan_blob が %PDF- で始まる入力だけを PDF とするので届かない
        cases = {
            "(a) ] の直後": b"%PDF-1.4\n1 0 obj\n[1]stream\nxyz\nendstream\nendobj\n%%EOF\n",
            "(b) ) の直後": b"%PDF-1.4\n1 0 obj\n(a)stream\nxyz\nendstream\nendobj\n%%EOF\n",
        }
        for label, data in cases.items():
            with self.subTest(label):
                with self.assertRaisesRegex(lt().CannotEvaluate, "辞書を読めない stream"):
                    self.scan(data)

    def test_pdf_lone_gt_after_empty_hex_raises_cannot_evaluate(self):
        # rev.10（implementation ゲート 2 回目の high と medium）: 空の 16 進文字列の直後の単独の > で HEAD の読みが辞書の外へ出る
        L = self.length(FLATE_HIT)
        prev = b"5 0 obj\n(<< /Filter /FlateDecode)\nendobj\n"
        cases = {
            "(a) <>> と前の object": pdf_obj_stream(b" /Filter /DCTDecode" + L + b"/A <>> ", FLATE_HIT, before=prev),
            "(b) < >> と前の object": pdf_obj_stream(b" /Filter /DCTDecode" + L + b"/A < >> ", FLATE_HIT, before=prev),
            "(c) <>> だけ": pdf_obj_stream(b" /Filter /DCTDecode" + L + b"/A <>> ", FLATE_HIT),
        }
        for label, data in cases.items():
            with self.subTest(label):
                with self.assertRaisesRegex(lt().CannotEvaluate, "辞書の読みが分かれる"):
                    self.scan(data, "g.pdf")

    def test_pdf_string_with_unpaired_close_brackets_raises_cannot_evaluate(self):
        # rev.10（照合 (b)）: 文字列の中の対にならない >> で HEAD の読みが辞書の外へ出る
        d = b" /Filter /DCTDecode /T (>>)" + self.length(FLATE_HIT)
        with self.assertRaisesRegex(lt().CannotEvaluate, "辞書の読みが分かれる"):
            self.scan(pdf_obj_stream(d, FLATE_HIT), "u.pdf")

    def test_pdf_out_of_dict_head_reading_with_stop_decision_is_stopped_by_caller(self):
        # 回帰（rev.10。照合 (b) の新しい判断が止める枝）: 字句の側は止めず、呼び出し側が filter で止める
        d = b" /Filter /LZWDecode /T (>>)" + self.length(FLATE_HIT)
        with self.assertRaisesRegex(lt().CannotEvaluate, "中身を照合できない PDF の stream"):
            self.scan(pdf_obj_stream(d, FLATE_HIT), "w.pdf")

    def test_pdf_nested_or_valued_decodeparms_raises_cannot_evaluate(self):
        # rev.10（design ゲート 15 回目の medium）: 入れ子の辞書の /DecodeParms と、DecodeParms の値の中の辞書
        L = self.length(FLATE_HIT)
        cases = {
            "(a) 入れ子の辞書の /DecodeParms": (pdf_obj_stream(
                b" /X << /DecodeParms << /Predictor 1 >> >> /Filter /FlateDecode /DecodeParms << /Predictor 12 /Columns 4 >>" + L,
                FLATE_HIT), "入れ子の辞書の /DecodeParms"),
            "(b) DecodeParms の値の中の辞書": (pdf_obj_stream(
                b" /Filter /FlateDecode /DecodeParms << /X << /Y 1 >> /Predictor 12 /Columns 4 >>" + L, FLATE_HIT),
                "DecodeParms の値の中の辞書"),
        }
        for label, (data, why) in cases.items():
            with self.subTest(label):
                with self.assertRaisesRegex(lt().CannotEvaluate, why):
                    self.scan(data, "d.pdf")

    def test_pdf_nested_dict_filter_raises_cannot_evaluate(self):
        # rev.10（implementation ゲート 2 回目の medium）: 入れ子の辞書の /Filter が本来の /Filter より前にある
        hexed = b"50726f6a5f7831>"
        cases = {
            "(a) 入れ子の DCTDecode と本来の ASCIIHexDecode": pdf_obj_stream(
                b" /DP << /Filter /DCTDecode >> /Filter /ASCIIHexDecode" + self.length(hexed), hexed),
            "(b) 入れ子の DCTDecode だけ": pdf_obj_stream(b" /DP << /Filter /DCTDecode >>" + self.length(FLATE_HIT), FLATE_HIT),
            "(c) 入れ子の FlateDecode と本来の DCTDecode": pdf_obj_stream(
                b" /DP << /Filter /FlateDecode >> /Filter /DCTDecode" + self.length(FLATE_HIT), FLATE_HIT),
        }
        for label, data in cases.items():
            with self.subTest(label):
                with self.assertRaisesRegex(lt().CannotEvaluate, "入れ子の辞書の /Filter"):
                    self.scan(data, "e.pdf")

    def test_pdf_decodeparms_dict_before_filter_is_accepted(self):
        # 回帰（rev.10）: /Filter より前の /DecodeParms の << >> は対になるので入れ子と扱わない
        d = b" /DecodeParms << /Predictor 1 >> /Filter /FlateDecode" + self.length(FLATE_HIT)
        self.assertEqual(self.scan(pdf_obj_stream(d, FLATE_HIT), "q.pdf")[0], self.hit("q.pdf"))

    def test_pdf_term_written_with_name_hex_escape_is_detected(self):
        # rev.10（implementation ゲート 2 回目の medium）: 名前の #xx を戻した形も照合にかける
        text = b"BT /Proj#5Fx1 1 Tf ET"
        flate_name = zlib.compress(text)
        png_name = zlib.compress(b"\x00" + text)         # PNG の predictor（行の先頭の filter 0、列は text の長さ）
        cases = {
            "(a) 本体の名前": pdf_obj_stream(b" /Length 3 ", b"xyz", before=b"5 0 obj\n<< /Type /X /N /Proj#5Fx1 >>\nendobj\n"),
            "(b) 展開した stream の中身の名前": pdf_obj_stream(b" /Filter /FlateDecode" + self.length(flate_name), flate_name),
            "(c) filter の無い stream の zlib の保険で展開した中身の名前": pdf_obj_stream(self.length(flate_name), flate_name),
            "(d) PNG の predictor を戻した中身の名前": pdf_obj_stream(
                b" /Filter /FlateDecode /DecodeParms << /Predictor 12 /Columns %d >>" % len(text) + self.length(png_name), png_name),
            "(e) 文字列の中の名前": pdf_obj_stream(b" /Length 3 ", b"xyz", before=b"5 0 obj\n(see /Proj#5Fx1)\nendobj\n"),
        }
        for label, data in cases.items():
            with self.subTest(label):
                self.assertEqual(self.scan(data, "n.pdf")[0], self.hit("n.pdf"))

    def test_pdf_name_hex_escape_not_matching_a_term_is_accepted(self):
        # 回帰（rev.10。test ゲート 4 回目の low）: 照合に当たらない #xx の名前は止めずに通す
        d = b" /Filter /FlateDecode" + self.length(FLATE_HIT)
        data = pdf_obj_stream(d, FLATE_HIT, before=b"5 0 obj\n<< /Type /Font /BaseFont /A#42 >>\nendobj\n")
        self.assertEqual(self.scan(data, "k.pdf")[0], self.hit("k.pdf"))

    def test_pdf_nul_or_ff_between_dict_and_stream_raises_cannot_evaluate(self):
        # 回帰（implementation ゲート 2 回目の low）: HEAD の飛ばす空白に NUL と FF は入らない
        d = b" /Filter /FlateDecode" + self.length(FLATE_HIT)
        for label, sep in {"(a) NUL": b"\x00", "(b) FF": b"\x0c"}.items():
            with self.subTest(label):
                with self.assertRaisesRegex(lt().CannotEvaluate, "辞書を読めない stream"):
                    self.scan(pdf_obj_stream(d, FLATE_HIT, sep=sep))

    def test_pdf_lexer_unexpected_error_becomes_cannot_evaluate(self):
        from unittest import mock
        mod = lt()
        d = b" /Filter /FlateDecode" + self.length(FLATE_HIT)

        def boom(data):
            raise IndexError("x")
            yield  # generator にする

        with mock.patch.object(mod, "_pdf_lex", boom):
            with self.assertRaisesRegex(mod.CannotEvaluate, "PDF の字句を読めない"):
                self.scan(pdf_obj_stream(d, FLATE_HIT))


# ---------- push の前の会社のアドレスの照合（CR-198・KH-0025） ----------
CORP = "corp.example"                       # 架空の会社のドメイン
CORP_ADDR = "taro@" + CORP
HOME_ADDR = "me@home.example"
IDENTITY = HERE / "commit_identity.py"
IDENTITY_REL = ".claude/commit-identity.local.json"
WHEN = "1700000000 +0000"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def commit_body(author=HOME_ADDR, committer=HOME_ADDR, msg=b"m\n", parents=(), extra=b""):
    """commit object の生の中身。欄の形を試験が決められるよう、git に作らせず自分で書く。"""
    head = [f"tree {EMPTY_TREE}"] + [f"parent {p}" for p in parents]
    head += [f"author Taro Yamada <{author}> {WHEN}", f"committer Taro Yamada <{committer}> {WHEN}"]
    return "\n".join(head).encode() + b"\n" + extra + b"\n" + msg


def tag_body(obj, kind="commit", tagger=HOME_ADDR, name="v1", msg=b"t\n"):
    return f"object {obj}\ntype {kind}\ntag {name}\ntagger Taro Yamada <{tagger}> {WHEN}\n\n".encode() + msg


def corp_blocked(ident):
    import commit_identity
    return commit_identity.is_blocked(ident, [CORP])


class IdentityPure(unittest.TestCase):
    def roles(self, body):
        return lt().identity_roles(body, corp_blocked)

    def test_identity_range_with_and_without_exclusions(self):
        left, right = "a" * 40, "b" * 40
        self.assertEqual(lt().identity_range(left, []), [left, "--"])
        self.assertEqual(lt().identity_range(left, [right, "--remotes=origin"]),
                         [left, "--not", right, "--remotes=origin", "--"])

    def test_identity_roles_by_field(self):
        trailer = f"m\n\nCo-Authored-By: Taro <{CORP_ADDR}>\n".encode()
        cases = {
            "作者だけ": (commit_body(author=CORP_ADDR), ["作者"]),
            "committer だけ": (commit_body(committer=CORP_ADDR), ["committer"]),
            "作者と committer": (commit_body(author=CORP_ADDR, committer=CORP_ADDR), ["作者", "committer"]),
            "tagger": (tag_body("c" * 40, tagger=CORP_ADDR), ["tagger"]),
            "文": (commit_body(msg=trailer), ["文"]),
            "個人用だけ": (commit_body(), []),
        }
        for label, (body, want) in cases.items():
            with self.subTest(label):
                self.assertEqual(self.roles(body), want)

    def test_identity_roles_domain_boundaries(self):
        hit = ["a@sub.corp.example", "A@CORP.EXAMPLE", "see a@corp.example.", "a@corp.example-"]
        miss = ["a@notcorp.example", "a@corp.example.evil.test", "corp.example", "a@corp.example.Next",
                "a%40corp.example", "a＠corp.example"]
        for text in hit:
            with self.subTest(hit=text):
                self.assertEqual(self.roles(commit_body(msg=(text + "\n").encode("utf-8"))), ["文"])
        for text in miss:
            with self.subTest(miss=text):
                self.assertEqual(self.roles(commit_body(msg=(text + "\n").encode("utf-8"))), [])

    def test_identity_roles_crafted_author_line_and_non_utf8(self):
        crafted = commit_body(author=f"y@home.example> <z@{CORP}")
        self.assertIn(b"<y@home.example> <z@corp.example>", crafted)
        self.assertEqual(self.roles(crafted), ["作者"])
        self.assertEqual(self.roles(commit_body(msg=f"架空案件 {CORP_ADDR} です\n".encode("cp932"),
                                                extra=b"encoding CP932\n")), ["文"])
        mergetag = f"mergetag object {'d' * 40}\n type commit\n tagger T <{CORP_ADDR}> {WHEN}\n".encode()
        self.assertEqual(self.roles(commit_body(extra=mergetag)), ["文"])

    def test_identity_roles_refuses_unreadable_encoding(self):
        for label, body in {"NUL": commit_body(msg=b"a\0b\n"),
                            "UTF-16LE": commit_body(extra=b"encoding UTF-16LE\n"),
                            "UTF-7": commit_body(extra=b"encoding UTF-7\n")}.items():
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    self.roles(body)
        with self.subTest("文の中の欄に似た行は、欄として読まない"):
            text = f"encoding UTF-16\nauthor T <{CORP_ADDR}> {WHEN}\n".encode()
            self.assertEqual(self.roles(commit_body(msg=text)), ["文"])
        for extra in (b"encoding CP932\n", b"encoding ISO-8859-1\n", b""):
            with self.subTest(extra):
                self.assertEqual(self.roles(commit_body(author=CORP_ADDR, extra=extra)), ["作者"])


class IdentityCore(unittest.TestCase):
    """identity_core を直接呼ぶ。repo は class に 1 つで、試験ごとに違う object と ref を使う。"""
    ORIGIN = "https://git.invalid/origin.git"
    OTHER = "https://git.invalid/other.git"
    UNKNOWN = "https://git.invalid/unknown.git"

    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp())
        git(cls.root, "init", "-q", "-b", "main")
        git(cls.root, "remote", "add", "origin", cls.ORIGIN)
        git(cls.root, "remote", "add", "other", cls.OTHER)
        git(cls.root, "hash-object", "-t", "tree", "-w", os.devnull)
        (cls.root / ".claude").mkdir()

    @classmethod
    def tearDownClass(cls):
        rmtree_force(cls.root)

    def setUp(self):
        self.cfg = self.root / IDENTITY_REL
        self.cfg.write_text(json.dumps({"blocked_domains": [CORP]}), encoding="utf-8")
        for ref in git(self.root, "for-each-ref", "--format=%(refname)").stdout.split():
            git(self.root, "update-ref", "-d", ref)

    def write(self, kind, body):
        p = subprocess.run(["git", "hash-object", "-t", kind, "-w", "--stdin"], cwd=str(self.root), input=body,
                           capture_output=True, env=base_env())
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.decode().strip()

    def make(self, label, **kw):
        """commit を作る。label を文に入れ、試験ごとに違う object にする。"""
        kw.setdefault("msg", f"{self.id()} {label}\n".encode())
        return self.write("commit", commit_body(**kw))

    def ref(self, name, sha):
        git(self.root, "update-ref", name, sha)

    def core(self, *lines, url=None):
        """lines は (送る sha, 送る先の今の sha)。"""
        text = "".join(f"refs/heads/x {left} refs/heads/x {right}\n" for left, right in lines)
        code, msgs = lt().identity_core(self.root, self.ORIGIN if url is None else url, text)
        self.assertNoAddress("\n".join(msgs))
        return code, "\n".join(msgs)

    def assertNoAddress(self, text):
        for word in (CORP, "taro@", "home.example", "Yamada"):
            self.assertNotIn(word.casefold(), text.casefold())

    def test_core_hit_reports_short_sha_and_role_without_address(self):
        c = self.make("title-words", author=CORP_ADDR)
        code, out = self.core((c, ZERO))
        self.assertEqual(code, 1)
        self.assertIn(f"commit {c[:12]}（作者）", out)
        self.assertNotIn(c[:13], out)
        self.assertNotIn("title-words", out)

    def test_core_hit_below_personal_head(self):
        bad = self.make("bad", committer=CORP_ADDR)
        head = self.make("head", parents=[bad])
        code, out = self.core((head, ZERO))
        self.assertEqual(code, 1)
        self.assertIn(f"commit {bad[:12]}（committer）", out)
        self.assertNotIn(head[:12], out)

    def test_core_passes_commits_already_on_destination(self):
        old = self.make("old", author=CORP_ADDR)
        new = self.make("new", parents=[old])
        with self.subTest("(a) 送る先の今の先頭"):       # 取得元が一致する remote が無いので、rsha だけが証拠
            self.assertEqual(self.core((new, old), url=self.UNKNOWN)[0], 0)
        self.ref("refs/remotes/origin/main", old)
        side = self.make("side")
        merged = self.make("merged", parents=[side, old])
        with self.subTest("(b) origin/main を取り込んだ merge"):
            self.assertEqual(self.core((merged, side))[0], 0)
        with self.subTest("(c) 名前でなく同じ URL で送る"):   # hook の第 2 引数は (b) と同じ URL になる
            self.assertEqual(self.core((merged, ZERO), url=self.ORIGIN)[0], 0)

    def test_core_hits_when_commit_is_only_on_other_place(self):
        bad = self.make("bad", author=CORP_ADDR)
        with self.subTest("(a) 別の remote の追跡 ref だけ"):
            self.ref("refs/remotes/other/main", bad)
            self.assertEqual(self.core((bad, ZERO), url=self.ORIGIN)[0], 1)
        self.ref("refs/remotes/origin/main", bad)
        with self.subTest("(b) 送り先が取得元と違う"):
            self.assertEqual(self.core((bad, ZERO), url="https://git.invalid/push-only.git")[0], 1)
        with self.subTest("(c) 登録していない URL"):
            self.assertEqual(self.core((bad, ZERO), url=self.UNKNOWN)[0], 1)

    def test_core_delete_and_blob_tag_pass(self):
        self.assertEqual(self.core((ZERO, "a" * 40))[0], 0)
        blob = self.write("blob", b"hi\n")
        self.assertEqual(self.core((blob, ZERO))[0], 0)

    def test_core_tag_objects_including_nested(self):
        c = self.make("c")
        inner = self.write("tag", tag_body(c, tagger=CORP_ADDR, name="inner"))
        code, out = self.core((inner, ZERO))
        self.assertEqual(code, 1)
        self.assertIn(f"tag {inner[:12]}（tagger）", out)
        outer = self.write("tag", tag_body(inner, kind="tag", name="outer"))
        code, out = self.core((outer, ZERO))
        self.assertEqual(code, 1)
        self.assertIn(f"tag {inner[:12]}（tagger）", out)
        self.assertNotIn(outer[:12], out)

    def test_core_ignores_replace_refs(self):
        bad = self.make("bad", author=CORP_ADDR)
        good = self.make("good")
        self.ref(f"refs/replace/{bad}", good)
        with self.subTest("中身の読み取り"):
            self.assertEqual(self.core((bad, ZERO))[0], 1)
        parent = self.make("parent", author=CORP_ADDR)
        head = self.make("head", parents=[parent])
        self.ref(f"refs/replace/{head}", good)          # good に親は無いので、範囲の列挙から parent が消える
        with self.subTest("範囲の列挙"):
            code, out = self.core((head, ZERO))
            self.assertEqual(code, 1)
            self.assertIn(f"commit {parent[:12]}（作者）", out)

    def test_core_hit_only_in_message_of_commit_and_tag(self):
        c = self.make("c", msg=f"{self.id()}\n\nCo-Authored-By: Taro <{CORP_ADDR}>\n".encode())
        code, out = self.core((c, ZERO))
        self.assertEqual(code, 1)
        self.assertIn(f"commit {c[:12]}（文）", out)
        good = self.make("good")
        t = self.write("tag", tag_body(good, name="msg", msg=f"by {CORP_ADDR}\n".encode()))
        code, out = self.core((t, ZERO))
        self.assertEqual(code, 1)
        self.assertIn(f"tag {t[:12]}（文）", out)

    def test_core_destination_sha_missing_locally(self):
        missing = "2" * 40
        self.assertEqual(self.core((self.make("good"), missing))[0], 0)
        self.assertEqual(self.core((self.make("bad", author=CORP_ADDR), missing))[0], 1)

    def test_core_same_commit_on_two_refs_listed_once(self):
        bad = self.make("bad", author=CORP_ADDR)
        code, out = self.core((bad, ZERO), (bad, ZERO))
        self.assertEqual(code, 1)
        self.assertEqual(out.count(bad[:12]), 1)

    def test_core_lists_at_most_20(self):
        shas = []
        for i in range(21):
            shas.append(self.make(f"n{i}", author=CORP_ADDR, parents=shas[-1:]))
        code, out = self.core((shas[-1], ZERO))
        self.assertEqual((code, out.count("（作者）")), (1, 20))
        self.assertIn("ほか 1 件", out)
        code, out = self.core((shas[-2], ZERO))
        self.assertEqual((code, out.count("（作者）")), (1, 20))
        self.assertNotRegex(out, r"ほか \d+ 件")

    def test_core_cannot_evaluate(self):
        from unittest import mock
        import commit_identity
        good = self.make("good")
        run = lambda: self.core((good, ZERO))
        self.assertEqual(run()[0], 0)                       # この commit 自体は通る
        for label, text in {"(a) 壊れた JSON": "{broken", "(b) 空の一覧": '{"blocked_domains": []}'}.items():
            with self.subTest(label):
                self.cfg.write_text(text, encoding="utf-8")
                self.assertEqual(run()[0], 2)
        self.cfg.write_text(json.dumps({"blocked_domains": [CORP]}), encoding="utf-8")
        with self.subTest("(c) 読む間に設定が消えた"), mock.patch.object(commit_identity, "read_config", return_value=None):
            self.assertEqual(run()[0], 2)
        with self.subTest("(d) commit_identity を読めない"), mock.patch.dict(sys.modules, {"commit_identity": None}):
            self.assertEqual(run()[0], 2)
        with self.subTest("(e) 主の作業ツリーを決められない"), mock.patch.object(lt(), "common_dir", return_value=None):
            self.assertEqual(run()[0], 2)
        with self.subTest("(f) stdin の欄が 3 つ"):
            self.assertEqual(lt().identity_core(self.root, self.ORIGIN, f"refs/heads/x {good} refs/heads/x\n")[0], 2)
        with self.subTest("(g) 無い lsha"):
            self.assertEqual(self.core(("1" * 40, ZERO))[0], 2)
        with self.subTest("(h) 照らせない encoding"):
            odd = self.make("odd", extra=b"encoding UTF-7\n")
            code, out = self.core((odd, ZERO))
            self.assertEqual(code, 2)
            self.assertIn(odd[:12], out)

    def test_core_without_config_tells_and_does_not_import(self):
        from unittest import mock
        bad = self.make("bad", author=CORP_ADDR)
        self.cfg.unlink()
        with mock.patch.dict(sys.modules, {"commit_identity": None}):
            code, out = self.core((bad, ZERO))
        self.assertEqual(code, 0)
        self.assertIn(IDENTITY_REL, out)
        self.assertIn("確かめていない", out)


class PushIdentity(Base):
    """git push から hook を通って identity_core に届くこと。"""

    def setUp(self):
        super().setUp()
        self.hooks = self.root / ".claude" / "hooks"
        shutil.copy2(IDENTITY, self.hooks / IDENTITY.name)
        (self.root / IDENTITY_REL).write_text(json.dumps({"blocked_domains": [CORP]}), encoding="utf-8")
        self.hook_path.parent.mkdir(exist_ok=True)
        self.hook_path.write_bytes(ENTRY.read_bytes().replace(b"\r\n", b"\n"))
        os.chmod(self.hook_path, 0o755)
        self.before = self.remote_ref("refs/heads/main")

    def add(self, name, text="x\n", addr=HOME_ADDR, cwd=None):
        cwd = cwd or self.root
        (Path(cwd) / name).write_text(text, encoding="utf-8")
        git(cwd, "add", "--", name)
        git(cwd, "commit", "-q", "-m", "c", env=base_env({"GIT_AUTHOR_EMAIL": addr, "GIT_COMMITTER_EMAIL": addr}))

    def assertBlockedByAddress(self, p, ref="refs/heads/main", before=None):
        self.assertBlocked(p, before, ref)
        self.assertIn("会社のアドレス", p.stderr)
        self.assertNotIn(CORP, p.stderr)

    def test_push_blocked_then_allowed_by_identity(self):
        self.add("a.md", addr=CORP_ADDR)
        p = self.push("origin", "main")
        self.assertBlockedByAddress(p, before=self.before)
        for word in ("KH-0025", "git fetch", "--no-verify", "利用者に聞く"):
            self.assertIn(word, p.stderr)
        git(self.root, "push", "-q", "--no-verify", "origin", "main")
        self.add("b.md")
        p = self.push("origin", "main")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.remote_ref("refs/heads/main"), git(self.root, "rev-parse", "HEAD").stdout.strip())
        git(self.root, "checkout", "-q", "-b", "next")      # 新しい branch は、追跡 ref の除外だけで通る
        self.add("c.md")
        p = self.push("origin", "next")
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_push_without_identity_config_and_module_passes_with_notice(self):
        (self.root / IDENTITY_REL).unlink()
        (self.hooks / IDENTITY.name).unlink()
        self.add("a.md", addr=CORP_ADDR)
        p = self.push("origin", "main")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("確かめていない", p.stderr)

    def test_push_runs_both_checks_and_reports_both(self):
        self.write_cfg()
        self.add("a.md", text=f"x {FAKE}\n", addr=CORP_ADDR)
        p = self.push("origin", "main")
        self.assertBlockedByAddress(p, before=self.before)
        self.assertIn("ローカル専用の対象名が含まれる", p.stderr)
        self.assertNoTerm(p.stderr)
        p = self.push("origin", "main", env={"LOCAL_TARGETS_TEST_RAISE": "1"})
        self.assertBlockedByAddress(p, before=self.before)
        self.assertIn("評価できない", p.stderr)

    def test_push_blocked_when_identity_config_broken_even_if_names_pass(self):
        (self.root / IDENTITY_REL).write_text("{broken", encoding="utf-8")
        self.add("a.md")
        p = self.push("origin", "main")
        self.assertBlocked(p, self.before)
        self.assertIn("評価できない", p.stderr)
        self.assertFalse((self.hooks / "__pycache__").exists())

    def test_push_blocked_from_linked_worktree_with_identity_config_only_in_main(self):
        wt = self.tmp / "wt"
        git(self.root, "worktree", "add", "-q", str(wt), "-b", "wtb")
        self.assertFalse((wt / IDENTITY_REL).exists())
        self.add("w.md", addr=CORP_ADDR, cwd=wt)
        self.assertBlockedByAddress(self.push("origin", "wtb", cwd=wt), ref="refs/heads/wtb")


if __name__ == "__main__":
    unittest.main(verbosity=1)
