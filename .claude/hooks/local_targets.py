#!/usr/bin/env python3
"""local_targets.py — 端末ローカルの監査・テスト対象（gitignore した .claude/local-targets.json）を扱う CLI（v4）。

規則の本体: CLAUDE.md の local-targets の段落（KH-0013）。設計: .tmp/plans/2026-11-29-local-audit-targets-v4.md。
公開リポジトリに業務リポジトリの名前を書かずに、この端末だけで監査・テストのループを回すための置き場で、
名前が push されるのを git の pre-push hook（.claude/hooks/git-pre-push-local-targets.sh → githook pre-push）で止める。
標準ライブラリだけで動く（Python 3.8+）。

サブコマンド（--root で repo のルートを指定できる。既定は CLAUDE_PROJECT_DIR > この script の 2 つ上。
設定ファイルは、git の repo なら common dir の親〈main の作業ツリーの root〉から読む）:
  ensure              .gitignore の行・雛形・git の pre-push hook を入れ、形と対象の実在を確かめる。0 / 3 利用者に聞く / 2 不正
  list [--role R]     実在する対象のパスを JSON 配列で出す（何も書かない。伏せ字にしない）。0 / 3 / 2
  githook pre-push    git の pre-push hook の本体。cwd（git が作業ツリーの root にする）から repo を決める。0 通す / 1 止める
  hook-status         git の pre-push hook が local-targets を呼ぶかを見る。0 有効 / 3 無効 / 2 判定できない
  scan-unpushed       remote ごとの未 push の commit を照合する（補助の gate 用）。0 / 1 検出 / 2 評価できない
  hook session-start  SessionStart 用。ensure の結果を context 向けの文で出す。常に 0
  hook pre-git        PreToolUse(Bash) の補助の gate 用。止める時だけ deny の JSON を出す。判定できた時は 0、想定外は 2
外に出す文字列は、list の出力を除き、すべて mask() で語を伏せ字にする。資格情報は読まない。外部コマンドは git だけ。
試験の継ぎ目: LOCAL_TARGETS_TEST_RAISE=1 で githook の照合の始めに例外を起こす（本番では設定しない）。
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SCHEMA = "local-targets/v1"
REL = ".claude/local-targets.json"
ENTRY_REL = ".claude/hooks/git-pre-push-local-targets.sh"
MARK = "# local-targets pre-push v1"
ROLES = {"audit", "test"}
TOP_KEYS = {"schema", "targets", "private_terms"}
TARGET_KEYS = {"path", "roles"}
OK, HIT, BAD, ASK = 0, 1, 2, 3
ZERO = "0" * 40
PFX = "[local-targets] "
TEMPLATE = {"schema": SCHEMA, "targets": [], "private_terms": []}
SHORT_NAME = re.compile(r"[A-Za-z]{1,5}")
# hook を飛ばす形の部分一致（no-veri は git が受け付ける途中までの書き方 --no-veri・--no-verif も当てる）
BYPASS_WORDS = ("no-veri", "hookspath", "config-env", "send-pack", "local_targets_")
ENCODINGS = ("utf-8", "utf-16-le", "utf-16-be", "cp932")


class GitError(Exception):
    pass


# ---------- 純粋関数 ----------
def is_abs(p):
    return bool(re.match(r"^[A-Za-z]:[\\/]", p) or p.startswith("/"))


def strip_sep(p):
    s = p.rstrip("\\/")
    return s if s else p


def _dedupe(items):
    seen, out = set(), []
    for x in items:
        k = x.casefold()
        if x and k not in seen:
            seen.add(k)
            out.append(x)
    return out


def path_variants(p):
    """パスの書き方の変種（そのまま・\\ 区切り・/ 区切り・JSON エスケープ・Git Bash 形式）。"""
    p = strip_sep(p)
    out = [p]
    m = re.match(r"^([A-Za-z]):[\\/]?(.*)$", p)
    g = re.match(r"^/([A-Za-z])(?:/(.*))?$", p)
    if m:
        drive, rest = m.group(1), m.group(2)
    elif g:
        drive, rest = g.group(1).upper(), g.group(2) or ""
    else:
        return out
    back = drive + ":\\" + rest.replace("/", "\\")
    fwd = drive + ":/" + rest.replace("\\", "/")
    out += [back, fwd, back.replace("\\", "\\\\"), "/" + drive.lower() + "/" + rest.replace("\\", "/")]
    return _dedupe(out)


def dirname_of(p):
    return re.split(r"[\\/]", strip_sep(p))[-1]


def name_is_term(name):
    return bool(name) and not SHORT_NAME.fullmatch(name)


def build_terms(cfg):
    terms = []
    for t in cfg.get("targets") or []:
        p = t.get("path") if isinstance(t, dict) else None
        if not isinstance(p, str) or not p:
            continue
        terms += path_variants(p)
        name = dirname_of(p)
        if name_is_term(name):
            terms.append(name)
    terms += [x for x in cfg.get("private_terms") or [] if isinstance(x, str) and x]
    return _dedupe(terms)


def raw_terms(obj):
    """形が不正な設定からも伏せ字の語を作る（キーと文字列の値の全部。決まった語は除く）。"""
    fixed = TOP_KEYS | TARGET_KEYS | ROLES | {SCHEMA}
    found = []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(k, str) and k not in fixed and len(k) >= 3:
                    found.append(k)
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and o not in fixed and len(o) >= 3:
            found.append(o)
            if is_abs(o):
                found.extend(path_variants(o))
                name = dirname_of(o)
                if name_is_term(name):
                    found.append(name)

    walk(obj)
    return _dedupe(found)


def mask(text, terms):
    for term in sorted(terms, key=len, reverse=True):
        text = re.sub(re.escape(term), lambda m: m.group(0)[:2] + "***", text, flags=re.IGNORECASE)
    return text


def _added(lines, diff_hdr, hunk_hdr, plus):
    out, in_hunk = [], False
    for ln in lines:
        if ln.startswith(diff_hdr):
            in_hunk = False
        elif ln.startswith(hunk_hdr):
            in_hunk = True
        elif in_hunk and ln.startswith(plus):
            out.append(ln[1:])
    return out


def added_lines(diff_text):
    """差分の追加行（hunk の中で + で始まる行。内容が ++ で始まる行を +++ のヘッダーと取り違えない）。"""
    return _added(diff_text.splitlines(), "diff --git ", "@@", "+")


def added_lines_bytes(diff_bytes):
    """バイト列の差分の追加行。git は \\n のバイトで行を切るので、\\n だけで分ける（\\r は内容として残す）。"""
    return _added(diff_bytes.split(b"\n"), b"diff --git ", b"@@", b"+")


def find_hits_bytes(added_line_bytes, terms):
    """追加行のバイト列を \\n でつなぎ直し、各語の UTF-8・UTF-16LE・UTF-16BE・cp932 のバイト列を探す。見つかった語の list。"""
    hay = b"\n".join(added_line_bytes)
    hay_low = hay.lower()               # bytes.lower() は ASCII の英字のバイトだけを小文字にする
    found = []
    for term in terms:
        for enc in ENCODINGS:
            try:
                needle = term.encode(enc)
            except UnicodeEncodeError:
                continue
            if enc == "cp932" and not term.isascii():
                hit = needle in hay     # cp932 の 2 バイト目に英字のバイトが入るので小文字にしない
            else:
                hit = needle.lower() in hay_low
            if hit:
                found.append(term)
                break
    return found


def find_hits(lines, terms):
    hits = []
    folded = [(t, t.casefold()) for t in terms]
    for i, ln in enumerate(lines, 1):
        low = ln.casefold()
        for t, tf in folded:
            if tf in low:
                hits.append((i, t))
    return hits


def validate(cfg):
    if not isinstance(cfg, dict):
        return ["ルートが JSON の object でない"]
    errs = [f"未知のキー: {k}" for k in sorted(set(cfg) - TOP_KEYS)]
    if cfg.get("schema") != SCHEMA:
        errs.append(f"schema が {SCHEMA} でない")
    targets = cfg.get("targets")
    if not isinstance(targets, list):
        errs.append("targets が配列でない")
        targets = []
    for i, t in enumerate(targets, 1):
        if not isinstance(t, dict):
            errs.append(f"targets #{i}: object でない")
            continue
        errs += [f"targets #{i}: 未知のキー: {k}" for k in sorted(set(t) - TARGET_KEYS)]
        p = t.get("path")
        if not isinstance(p, str) or not is_abs(p):
            errs.append(f"targets #{i}: path が絶対パスでない")
        roles = t.get("roles")
        if not isinstance(roles, list) or not roles:
            errs.append(f"targets #{i}: roles が空（audit・test から 1 つ以上）")
        else:
            errs += [f"targets #{i}: 未知の role: {r}" for r in roles if r not in ROLES]
    pt = cfg.get("private_terms", [])
    if not isinstance(pt, list) or not all(isinstance(x, str) and x for x in pt):
        errs.append("private_terms が空でない文字列の配列でない")
    return errs


def ensure_gitignore_text(text):
    line = REL
    if any(ln.strip() in (line, "/" + line) for ln in text.splitlines()):
        return text, False
    nl = "\r\n" if "\r\n" in text else "\n"
    if text and not text.endswith("\n"):
        text += nl
    return text + line + nl, True


def parse_prepush(text):
    """git の pre-push の stdin（<local ref> <local sha> <remote ref> <remote sha> の行）を読む。"""
    out = []
    for ln in text.splitlines():
        if not ln.strip():
            continue
        parts = ln.split()
        if len(parts) != 4:
            raise ValueError("pre-push の入力の行の形が違う")
        out.append(tuple(parts))
    return out


def push_range(lsha, rsha, remote, remote_names, has_object):
    """照合する commit の範囲（git log の引数）。削除の push は None。"""
    if lsha == ZERO:
        return None
    if rsha != ZERO and has_object:
        return [f"{rsha}..{lsha}"]
    if remote in remote_names:
        return [lsha, "--not", f"--remotes={remote}"]
    return [lsha, "--not", "--remotes"]


def _lf(text):
    return text.replace("\r\n", "\n") if isinstance(text, str) else text


def hook_install_decision(hooks_path_set, existing_text, entry_text):
    existing_text = _lf(existing_text)
    if hooks_path_set:
        return "chained" if existing_text and "local_targets.py" in existing_text else "not-chained"
    if existing_text is None:
        return "install"
    if MARK in existing_text:
        return "keep" if existing_text == _lf(entry_text) else "install"
    return "conflict"


def to_native(p):
    g = re.match(r"^/([A-Za-z])(/.*)?$", p)
    if os.name == "nt" and g:
        return g.group(1).upper() + ":" + (g.group(2) or "/")
    return p


def norm_key(p):
    return os.path.normcase(os.path.realpath(to_native(strip_sep(p))))


# ---------- 入出力 ----------
def atomic_write(path, text, mode=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def run_git_bytes(root, args, check=True):
    try:
        p = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=str(root), capture_output=True)
    except (OSError, ValueError) as e:
        raise GitError(f"git を起動できない（{type(e).__name__}）")
    if check and p.returncode != 0:
        raise GitError(f"git {args[0]} が失敗（exit {p.returncode}）")
    return p.stdout, p.returncode


def run_git(root, args, check=True):
    out, rc = run_git_bytes(root, args, check)
    return out.decode("utf-8", errors="replace"), rc


def common_dir(root):
    """common dir の絶対パス。git の repo でない・git が失敗した時は None。"""
    try:
        out, rc = run_git(root, ["rev-parse", "--path-format=absolute", "--git-common-dir"], check=False)
    except GitError:
        return None
    return Path(out.strip()) if rc == 0 and out.strip() else None


def main_root(root):
    """設定を読む場所（main の作業ツリーの root）。git の repo でなければ root そのもの。"""
    cd = common_dir(root)
    return cd.parent if cd is not None else Path(root)


def load(root):
    """(cfg, error, raw)。ファイルが無ければ (None, None, None)。error は伏せ字にする前の文の list。"""
    path = Path(root) / REL
    if not path.exists():
        return None, None, None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None, [f"{REL} が読めない"], None
    try:
        raw = json.loads(text)
    except ValueError:
        return None, [f"{REL} の JSON が読めない"], None
    errs = validate(raw)
    return (None, errs, raw) if errs else (raw, None, raw)


def masked_errors(errs, raw):
    terms = raw_terms(raw) if raw is not None else []
    return [mask(e, terms) for e in errs]


def hooks_state(mroot):
    """(状態, 理由, 書く先, 入口の本文)。状態は install / keep / conflict / chained / not-chained / no-entry。"""
    entry = Path(mroot) / ENTRY_REL
    entry_text = _lf(entry.read_bytes().decode("utf-8", errors="replace")) if entry.exists() else None
    hp_out, rc = run_git(mroot, ["config", "--get", "core.hooksPath"], check=False)
    hp = hp_out.strip()
    if rc == 0 and hp:
        hdir = Path(hp) if os.path.isabs(hp) else Path(mroot) / hp
        target = hdir / "pre-push"
        existing = target.read_bytes().decode("utf-8", errors="replace") if target.exists() else None
        st = hook_install_decision(True, existing, entry_text or "")
        why = "" if st == "chained" else "core.hooksPath の pre-push が local-targets を呼んでいない"
        return st, why, target, entry_text
    cd = common_dir(mroot)
    target = cd / "hooks" / "pre-push"
    existing = target.read_bytes().decode("utf-8", errors="replace") if target.exists() else None
    if entry_text is None:
        return "no-entry", f"入口 {ENTRY_REL} が見つからない", target, None
    st = hook_install_decision(False, existing, entry_text)
    why = {"conflict": "別の pre-push がある（上書きしない）", "install": "pre-push が入っていないか古い"}.get(st, "")
    return st, why, target, entry_text


def hook_status_core(root):
    """(code, 文)。"""
    cd = common_dir(root)
    if cd is None:
        return BAD, "git の pre-push hook の状態を判定できない（git の repo でない、または git が失敗した）"
    try:
        st, why, _, _ = hooks_state(cd.parent)
    except (GitError, OSError) as e:
        return BAD, f"git の pre-push hook の状態を判定できない（{type(e).__name__}）"
    if st in ("keep", "chained"):
        return OK, "git の pre-push hook は有効"
    return ASK, f"git の pre-push hook が無効: {why}"


def install_hook(mroot):
    """(有効か, 文)。core.hooksPath が未設定の時だけ書く。"""
    st, why, target, entry_text = hooks_state(mroot)
    if st == "install":
        atomic_write(target, entry_text, mode=0o755)
        return True, "git の pre-push hook を入れた"
    if st in ("keep", "chained"):
        return True, ""
    return False, f"git の pre-push hook が無効: {why}。push の前の照合が働かない"


def is_repo(root):
    return common_dir(root) is not None


def ensure_core(root):
    """(code, summary, notes)。notes は伏せ字済み。"""
    root = main_root(root)
    notes = []
    gi = root / ".gitignore"
    text = ""
    if gi.exists():
        with open(gi, encoding="utf-8", newline="") as f:
            text = f.read()
    new, changed = ensure_gitignore_text(text)
    if changed:
        atomic_write(gi, new)
        notes.append(f".gitignore に {REL} を足した")
    path = root / REL
    created = False
    if not path.exists():
        atomic_write(path, json.dumps(TEMPLATE, ensure_ascii=False, indent=2) + "\n")
        created = True
        notes.append(f"{REL} の雛形を作った")
    cfg, errs, raw = load(root)
    if errs:
        return BAD, f"{REL} の形が不正", masked_errors(errs, raw)
    terms = build_terms(cfg)
    hook_ok = True
    if is_repo(root):
        _, rc = run_git(root, ["ls-files", "--error-unmatch", REL], check=False)
        if rc == 0:
            return BAD, f"{REL} が git に追跡されている（git rm --cached で外す）", notes
        _, rc = run_git(root, ["check-ignore", "-q", REL], check=False)
        if rc != 0:
            return BAD, f"{REL} が .gitignore で無視されていない", notes
        hook_ok, msg = install_hook(root)
        if msg:
            notes.append(msg)
    else:
        notes.append("git の repo でないため、gitignore・追跡・git の hook の確認を飛ばした")
    targets = cfg["targets"]
    missing = [i for i, t in enumerate(targets, 1) if not os.path.isdir(to_native(t["path"]))]
    for i in missing:
        notes.append(f"targets #{i}: path が見つからない")
    for i, t in enumerate(targets, 1):
        if not name_is_term(dirname_of(t["path"])):
            notes.append(f"targets #{i}: 名前が一般語に近いため完全パスでしか照合していない。"
                         f"名前でも止めたい時は private_terms に足す")
    notes = [mask(n, terms) for n in notes]
    summary = f"監査・テスト対象 {len(targets)} 件（{REL}）"
    if created or not targets or missing or not hook_ok:
        return ASK, summary, notes
    return OK, summary, notes


# ---------- 照合 ----------
def _split_names(out):
    return [n for n in re.split(r"[\0\n]", out) if n]


DIFF_LABEL = "差分の追加行"


def _range_sources(root, rng):
    """[(label, list[str] か list[bytes])]。差分の追加行はバイト列のまま（文字コードごとに照合するため）。"""
    msgs, _ = run_git(root, ["log", "--format=%B", *rng])
    diff, _ = run_git_bytes(root, ["log", "-m", "-p", "--text", "--no-textconv", "--format=", "--no-color",
                                   "--no-ext-diff", *rng])
    names, _ = run_git(root, ["log", "-m", "--name-only", "--format=", "-z", *rng])
    return [("commit メッセージ", msgs.splitlines()), (DIFF_LABEL, added_lines_bytes(diff)),
            ("file 名", _split_names(names))]


def _collect(terms, sources):
    hits = []
    for label, lines in sources:
        if label == DIFF_LABEL:
            hits += [f"{label}に {term}" for term in find_hits_bytes(lines, terms)]   # 行番号は出さない
            continue
        for lineno, term in find_hits(lines, terms):
            hits.append(f"{label}:{lineno} に {term}")
    return [mask(h, terms) for h in hits]


def _remote_names(root):
    out, _ = run_git(root, ["remote"])
    return [r for r in out.split() if r]


def githook_core(cwd, remote, stdin_text):
    """(code, msgs)。"""
    if os.environ.get("LOCAL_TARGETS_TEST_RAISE") == "1":
        raise RuntimeError("試験の継ぎ目で起こした例外")
    mroot = main_root(cwd)
    cfg, errs, raw = load(mroot)
    if errs:
        return BAD, [f"{REL} の形が不正"] + masked_errors(errs, raw)
    if cfg is None:
        return OK, []
    terms = build_terms(cfg)
    try:
        lines = parse_prepush(stdin_text)
    except ValueError as e:
        return BAD, [str(e)]
    names = _remote_names(cwd)
    sources = []
    for lref, lsha, rref, rsha in lines:
        has = False
        if rsha != ZERO:
            _, rc = run_git(cwd, ["cat-file", "-e", rsha], check=False)
            has = rc == 0
        rng = push_range(lsha, rsha, remote, names, has)
        if rng is None:
            continue
        sources += _range_sources(cwd, rng)
        sources.append(("送る ref の名前", [lref, rref]))
        kind, _ = run_git(cwd, ["cat-file", "-t", lsha], check=False)
        if kind.strip() == "tag":
            body, _ = run_git(cwd, ["cat-file", "-p", lsha])
            sources.append(("tag の本文", body.splitlines()))
    hits = _collect(terms, sources)
    return (HIT, hits) if hits else (OK, [])


def scan_unpushed_core(root):
    mroot = main_root(root)
    cfg, errs, raw = load(mroot)
    if errs:
        return BAD, [f"{REL} の形が不正"] + masked_errors(errs, raw)
    if cfg is None:
        return OK, []
    if not is_repo(mroot):
        return BAD, ["git の repo でない"]
    terms = build_terms(cfg)
    remotes = _remote_names(mroot)
    ranges = ([["--branches", "--tags", "--not", f"--remotes={r}"] for r in remotes]
              or [["--branches", "--tags"]])
    sources = []
    for rng in ranges:
        sources += _range_sources(mroot, rng)
    hits = _dedupe(_collect(terms, sources))
    return (HIT, hits) if hits else (OK, [])


# ---------- hook ----------
def deny_json(reason):
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                              "permissionDecisionReason": reason}}, ensure_ascii=False)


def hook_pre_git(root, raw):
    try:
        ev = json.loads(raw) if raw.strip() else {}
    except ValueError:
        low = raw.casefold()
        if "git" in low and ("push" in low or "send-pack" in low) and (main_root(root) / REL).exists():
            print(deny_json("ローカル専用の対象名の検査を評価できない（hook の入力が読めない）。"
                            f"{REL} を直すか、人が hook の登録を外す"))
        return OK
    if not isinstance(ev, dict) or ev.get("tool_name") != "Bash":
        return OK
    ti = ev.get("tool_input")
    cmd = ti.get("command") if isinstance(ti, dict) else None
    if not isinstance(cmd, str):
        return OK
    low = cmd.casefold()
    if "git" not in low or not ("push" in low or "send-pack" in low):
        return OK
    mroot = main_root(root)
    if not (mroot / REL).exists():
        return OK
    bypass = any(w in low for w in BYPASS_WORDS)
    if not bypass:
        st, _ = hook_status_core(mroot)
        if st == OK:
            return OK          # git の hook が照合する（二重に照合しない）
    try:
        code, msgs = scan_unpushed_core(mroot)
    except GitError as e:
        code, msgs = BAD, [str(e)]
    if code == HIT:
        print(deny_json("ローカル専用の対象名が含まれる（push）: " + " / ".join(msgs[:5])
                        + f"。{REL} にある名前を公開側に push しない（KH-0013）。commit を直してから push する"))
    elif code != OK:
        print(deny_json("ローカル専用の対象名の検査を評価できない（" + " / ".join(msgs[:3])
                        + f"）。{REL} を直すか、人が hook の登録を外す"))
    return OK


def hook_session_start(root):
    try:
        code, summary, notes = ensure_core(root)
    except Exception as e:  # session の開始は止めない
        print(PFX + f"local-targets の確認を評価できない（{type(e).__name__}）")
        return OK
    if code == BAD:
        print(PFX + f"{summary}: " + " / ".join(notes))
        return OK
    if code == ASK:
        print(PFX + f"ローカルの監査・テスト対象か git の pre-push hook に、確かめることがある（{summary}）。"
              f"対象が未設定・一部が見つからない時は、推測で決めず、利用者に対象ディレクトリの絶対パスと、"
              f"push に入れてはいけない語を聞いて {REL} に書くこと。")
    else:
        print(PFX + summary)
    for n in notes:
        print(PFX + n)
    return OK


# ---------- CLI ----------
def default_root():
    return os.environ.get("CLAUDE_PROJECT_DIR") or str(Path(__file__).resolve().parents[2])


def _utf8_stdio():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv=None):
    _utf8_stdio()
    ap = argparse.ArgumentParser(description="端末ローカルの監査・テスト対象（gitignore した local-targets.json）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("ensure", "list", "hook-status", "scan-unpushed"):
        sp = sub.add_parser(name)
        sp.add_argument("--root", default=None)
        if name == "list":
            sp.add_argument("--role", choices=sorted(ROLES))
    gp = sub.add_parser("githook")
    gp.add_argument("event", choices=["pre-push"])
    gp.add_argument("remote", nargs="?", default="")
    gp.add_argument("url", nargs="?", default="")
    hp = sub.add_parser("hook")
    hp.add_argument("event", choices=["session-start", "pre-git"])
    hp.add_argument("--root", default=None)
    a = ap.parse_args(argv)

    if a.cmd == "githook":
        try:
            code, msgs = githook_core(Path.cwd(), a.remote, sys.stdin.read())
        except Exception as e:  # 想定外でも止める（fail-closed）
            code, msgs = BAD, [f"想定外のエラー（{type(e).__name__}）"]
        if code == HIT:
            for m in msgs:
                print(PFX + "検出: " + m, file=sys.stderr)
            print(PFX + f"ローカル専用の対象名が含まれるため push を止めた。{REL} にある名前を公開側に push しない"
                  "（KH-0013）。commit を直してから push する", file=sys.stderr)
            return 1
        if code != OK:
            print(PFX + "評価できないため push を止めた: " + " / ".join(msgs), file=sys.stderr)
            return 1
        return 0

    root = Path(a.root or default_root())
    if a.cmd == "hook":
        if a.event == "session-start":
            return hook_session_start(root)
        return hook_pre_git(root, sys.stdin.read())

    if a.cmd == "hook-status":
        code, msg = hook_status_core(root)
        print(PFX + msg, file=sys.stdout if code == OK else sys.stderr)
        return code

    if a.cmd == "ensure":
        code, summary, notes = ensure_core(root)
        print(PFX + summary)
        for n in notes:
            print(PFX + n, file=sys.stderr)
        if code == ASK:
            print(PFX + f"対象が未設定・一部が見つからない、または git の hook が無効。利用者に聞いて {REL} を直す",
                  file=sys.stderr)
        return code

    if a.cmd == "list":
        mroot = main_root(root)
        cfg, errs, raw = load(mroot)
        if errs:
            for e in masked_errors(errs, raw):
                print(PFX + e, file=sys.stderr)
            return BAD
        if cfg is None:
            print(PFX + f"{REL} が無い。利用者に対象を聞く（ensure で雛形を作れる）", file=sys.stderr)
            return ASK
        seen, out = set(), []
        for t in cfg["targets"]:
            if a.role and a.role not in t["roles"]:
                continue
            if not os.path.isdir(to_native(t["path"])):
                continue
            k = norm_key(t["path"])
            if k in seen:
                continue
            seen.add(k)
            out.append(t["path"])
        if not out:
            print(PFX + "該当する対象が無い。利用者に聞く", file=sys.stderr)
            return ASK
        print(json.dumps(out, ensure_ascii=False))
        return OK

    # scan-unpushed
    try:
        code, msgs = scan_unpushed_core(root)
    except GitError as e:
        code, msgs = BAD, [str(e)]
    for m in msgs:
        print(PFX + ("検出: " if code == HIT else "") + m, file=sys.stderr)
    return code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as e:  # 中身は出さない（語を含みうる）
        print(PFX + f"想定外のエラー（{type(e).__name__}）", file=sys.stderr)
        sys.exit(BAD)
