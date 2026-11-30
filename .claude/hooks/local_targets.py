#!/usr/bin/env python3
"""local_targets.py — 端末ローカルの監査・テスト対象（gitignore した .claude/local-targets.json）を扱う CLI。

規則の本体: CLAUDE.md の local-targets の段落（KH-0013）。設計: .tmp/plans/2026-11-28-local-audit-targets.md。
公開リポジトリに業務リポジトリの名前を書かずに、この端末だけで監査・テストのループを回すための置き場で、
名前が commit・push に入るのを止める検査も持つ。標準ライブラリだけで動く（Python 3.8+）。

サブコマンド（どれも --root で repo のルートを指定できる。既定は CLAUDE_PROJECT_DIR > この script の 2 つ上）:
  ensure          .gitignore の行と local ファイルの雛形を作り、形と対象の実在を確かめる。0 準備済み / 3 利用者に聞く / 2 不正
  list [--role R] 実在する対象のパスを JSON 配列で出す（何も書かない。伏せ字にしない）。0 / 3 未設定・該当なし / 2 不正
  scan-commit --command-file F   commit に入る差分・file 名・コマンド文字列を照合。0 なし / 1 検出 / 2 評価できない
  scan-push   --command-file F   まだ remote に無い commit の差分・file 名・メッセージとコマンド文字列を照合。同上
  hook session-start             SessionStart 用。ensure の結果を context 向けの文で出す。常に 0
  hook pre-git                   PreToolUse(Bash) 用。stdin の hook 入力を読み、止める時だけ deny の JSON を出す。
                                 判定できた時は 0、想定外の失敗は 2（呼び出し元の shell が fail-closed で止める）
外に出す文字列は、list の出力を除き、すべて mask() で語を伏せ字にする。資格情報は読まない。外部コマンドは git だけ。
"""
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

SCHEMA = "local-targets/v1"
REL = ".claude/local-targets.json"
ROLES = {"audit", "test"}
TOP_KEYS = {"schema", "targets", "private_terms"}
TARGET_KEYS = {"path", "roles"}
OK, HIT, BAD, ASK = 0, 1, 2, 3
PFX = "[local-targets] "
TEMPLATE = {"schema": SCHEMA, "targets": [], "private_terms": []}
SHORT_NAME = re.compile(r"[A-Za-z]{1,5}")
# commit の option のうち、値を次の引数に取るもの
COMMIT_ARG_SHORT = set("mFCct")
COMMIT_ARG_LONG = {"--message", "--file", "--author", "--date", "--template", "--reuse-message",
                   "--reedit-message", "--fixup", "--squash", "--cleanup", "--trailer", "--pathspec-from-file"}
SHELL_OPS = {"&&", "||", ";", "|", "&", "(", ")", ";;", "|&"}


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


def mask(text, terms):
    for term in sorted(terms, key=len, reverse=True):
        text = re.sub(re.escape(term), lambda m: m.group(0)[:2] + "***", text, flags=re.IGNORECASE)
    return text


def added_lines(diff_text):
    return [ln[1:] for ln in diff_text.splitlines() if ln.startswith("+") and not ln.startswith("+++ ")]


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


def to_native(p):
    g = re.match(r"^/([A-Za-z])(/.*)?$", p)
    if os.name == "nt" and g:
        return g.group(1).upper() + ":" + (g.group(2) or "/")
    return p


def norm_key(p):
    return os.path.normcase(os.path.realpath(to_native(strip_sep(p))))


# ---------- 入出力 ----------
def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def run_git(root, args, check=True):
    try:
        p = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=str(root),
                           capture_output=True)
    except (OSError, ValueError) as e:
        raise GitError(f"git を起動できない（{type(e).__name__}）")
    if check and p.returncode != 0:
        raise GitError(f"git {args[0]} が失敗（exit {p.returncode}）")
    return p.stdout.decode("utf-8", errors="replace"), p.returncode


def load(root):
    """(cfg, error)。ファイルが無ければ (None, None)。"""
    path = Path(root) / REL
    if not path.exists():
        return None, None
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None, [f"{REL} の JSON が読めない"]
    errs = validate(cfg)
    return (None, errs) if errs else (cfg, None)


def is_repo(root):
    try:
        out, _ = run_git(root, ["rev-parse", "--is-inside-work-tree"])
        return out.strip() == "true"
    except GitError:
        return False


def ensure_core(root):
    """(code, summary, notes)。notes は伏せ字済み。"""
    root = Path(root)
    notes = []
    gi = root / ".gitignore"
    text = gi.read_text(encoding="utf-8") if gi.exists() else ""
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
    cfg, errs = load(root)
    if errs:
        return BAD, f"{REL} の形が不正", errs
    terms = build_terms(cfg)
    if is_repo(root):
        _, rc = run_git(root, ["ls-files", "--error-unmatch", REL], check=False)
        if rc == 0:
            return BAD, f"{REL} が git に追跡されている（git rm --cached で外す）", notes
        _, rc = run_git(root, ["check-ignore", "-q", REL], check=False)
        if rc != 0:
            return BAD, f"{REL} が .gitignore で無視されていない", notes
    else:
        notes.append("git の repo でないため、gitignore と追跡の確認を飛ばした")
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
    if created or not targets or missing:
        return ASK, summary, notes
    return OK, summary, notes


# ---------- commit / push の照合 ----------
def commit_includes_worktree(command):
    """commit に -a / --all / pathspec があるか。読めない時は True（多く見る側）。"""
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        toks = list(lex)
    except ValueError:
        return True
    for idx, tok in enumerate(toks):
        if tok != "commit" or idx == 0:
            continue
        if "git" not in toks[:idx]:
            continue
        j = idx + 1
        after_dd = False
        while j < len(toks) and toks[j] not in SHELL_OPS:
            a = toks[j]
            if after_dd:
                return True
            if a == "--":
                after_dd = True
            elif a in ("-a", "--all"):
                return True
            elif a.startswith("--"):
                if "=" not in a and a in COMMIT_ARG_LONG:
                    j += 1
            elif a.startswith("-") and len(a) > 1:
                for k, ch in enumerate(a[1:]):
                    if ch == "a":
                        return True
                    if ch in COMMIT_ARG_SHORT:
                        if k == len(a) - 2:
                            j += 1
                        break
            else:
                return True  # pathspec
            j += 1
    return False


def _collect(root, terms, sources):
    hits = []
    for label, lines in sources:
        for lineno, term in find_hits(lines, terms):
            hits.append(f"{label}:{lineno} に {term}")
    return [mask(h, terms) for h in hits]


def _split_names(out):
    return [n for n in re.split(r"[\0\n]", out) if n]


def scan_commit_core(root, command):
    cfg, errs = load(root)
    if errs:
        return BAD, errs
    if cfg is None:
        return OK, []
    terms = build_terms(cfg)
    if not is_repo(root):
        return BAD, ["git の repo でない"]
    staged, _ = run_git(root, ["diff", "--cached", "-U0", "--no-color", "--no-ext-diff"])
    names, _ = run_git(root, ["diff", "--cached", "--name-only", "-z"])
    sources = [("staged の差分", added_lines(staged)), ("staged の file 名", _split_names(names)),
               ("コマンド", command.splitlines())]
    if commit_includes_worktree(command):
        wt, _ = run_git(root, ["diff", "-U0", "--no-color", "--no-ext-diff"])
        wn, _ = run_git(root, ["diff", "--name-only", "-z"])
        sources += [("作業ツリーの差分", added_lines(wt)), ("作業ツリーの file 名", _split_names(wn))]
    hits = _collect(root, terms, sources)
    return (HIT, hits) if hits else (OK, [])


def scan_push_core(root, command):
    cfg, errs = load(root)
    if errs:
        return BAD, errs
    if cfg is None:
        return OK, []
    terms = build_terms(cfg)
    if not is_repo(root):
        return BAD, ["git の repo でない"]
    rng = ["--all", "--not", "--remotes"]
    msgs, _ = run_git(root, ["log", *rng, "--format=%B"])
    diff, _ = run_git(root, ["log", *rng, "-m", "-p", "--format=", "--no-color", "--no-ext-diff"])
    names, _ = run_git(root, ["log", *rng, "-m", "--name-only", "--format=", "-z"])
    sources = [("未 push の commit メッセージ", msgs.splitlines()),
               ("未 push の差分", added_lines(diff)), ("未 push の file 名", _split_names(names)),
               ("コマンド", command.splitlines())]
    hits = _collect(root, terms, sources)
    return (HIT, hits) if hits else (OK, [])


# ---------- hook ----------
def git_actions(command, root, cwd):
    """この repo を対象にした commit / push の集合。読めない時は語の有無で決める（多く見る側）。"""
    root_key = norm_key(str(root))
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        toks = list(lex)
    except ValueError:
        return {a for a in ("commit", "push") if a in command}
    acts = set()
    cur = cwd
    i = 0
    while i < len(toks):
        tok = toks[i]
        if tok == "cd" and i + 1 < len(toks) and toks[i + 1] not in SHELL_OPS:
            nxt = to_native(toks[i + 1])
            cur = nxt if is_abs(toks[i + 1]) else os.path.join(cur, nxt)
            i += 2
            continue
        if tok == "git" or tok.endswith("/git") or tok.endswith("git.exe"):
            d = cur
            j = i + 1
            while j < len(toks) and toks[j].startswith("-"):
                o = toks[j]
                if o == "-C" and j + 1 < len(toks):
                    nxt = to_native(toks[j + 1])
                    d = nxt if is_abs(toks[j + 1]) else os.path.join(d, nxt)
                    j += 2
                    continue
                if o in ("-c", "--git-dir", "--work-tree", "--namespace") and j + 1 < len(toks):
                    j += 2
                    continue
                j += 1
            if j < len(toks) and toks[j] in ("commit", "push"):
                try:
                    same = norm_key(d) == root_key
                except (OSError, ValueError):
                    same = True
                if same:
                    acts.add(toks[j])
            i = j + 1
            continue
        i += 1
    return acts


def deny_json(reason):
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                              "permissionDecisionReason": reason}}, ensure_ascii=False)


def hook_pre_git(root, raw):
    try:
        ev = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return OK
    if not isinstance(ev, dict) or ev.get("tool_name") != "Bash":
        return OK
    ti = ev.get("tool_input")
    cmd = ti.get("command") if isinstance(ti, dict) else None
    if not isinstance(cmd, str):
        return OK
    if not (Path(root) / REL).exists():
        return OK
    cwd = ev.get("cwd") or str(root)
    acts = git_actions(cmd, root, cwd)
    for act in ("commit", "push"):
        if act not in acts:
            continue
        try:
            code, msgs = (scan_commit_core if act == "commit" else scan_push_core)(root, cmd)
        except GitError as e:
            code, msgs = BAD, [str(e)]
        if code == HIT:
            print(deny_json(f"ローカル専用の対象名が含まれる（{act}）: " + " / ".join(msgs[:5])
                            + f"。{REL} にある名前を公開側の commit・push に入れない（KH-0013）"))
            return OK
        if code != OK:
            print(deny_json(f"ローカル専用の対象名の検査を評価できない（{act}: " + " / ".join(msgs[:3])
                            + f"）。{REL} を直すか、人が hook の登録を外す"))
            return OK
    return OK


def hook_session_start(root):
    try:
        code, summary, notes = ensure_core(root)
    except Exception as e:  # session の開始は止めない
        print(PFX + f"local-targets の確認を評価できない（{type(e).__name__}）")
        return OK
    if code == ASK:
        print(PFX + f"ローカルの監査・テスト対象が未設定、または一部が見つからない（{summary}）。"
              f"推測で決めず、利用者に対象ディレクトリの絶対パスと、commit に入れてはいけない語を聞いて {REL} に書くこと。")
    elif code == BAD:
        print(PFX + f"{summary}: " + " / ".join(notes))
        return OK
    else:
        print(PFX + summary)
    for n in notes:
        print(PFX + n)
    return OK


# ---------- CLI ----------
def default_root():
    return os.environ.get("CLAUDE_PROJECT_DIR") or str(Path(__file__).resolve().parents[2])


def main(argv=None):
    ap = argparse.ArgumentParser(description="端末ローカルの監査・テスト対象（gitignore した local-targets.json）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("ensure", "list", "scan-commit", "scan-push"):
        sp = sub.add_parser(name)
        sp.add_argument("--root", default=None)
        if name == "list":
            sp.add_argument("--role", choices=sorted(ROLES))
        if name.startswith("scan-"):
            sp.add_argument("--command-file", default=None, help="照合するコマンド文字列（commit メッセージを含む）のファイル")
    hp = sub.add_parser("hook")
    hp.add_argument("event", choices=["session-start", "pre-git"])
    hp.add_argument("--root", default=None)
    a = ap.parse_args(argv)
    root = Path(a.root or default_root())

    if a.cmd == "hook":
        if a.event == "session-start":
            return hook_session_start(root)
        return hook_pre_git(root, sys.stdin.read())

    if a.cmd == "ensure":
        code, summary, notes = ensure_core(root)
        print(PFX + summary)
        for n in notes:
            print(PFX + n, file=sys.stderr)
        if code == ASK:
            print(PFX + f"対象が未設定か一部が見つからない。利用者に聞いて {REL} に書く", file=sys.stderr)
        return code

    if a.cmd == "list":
        cfg, errs = load(root)
        if errs:
            for e in errs:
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

    command = ""
    if a.command_file:
        command = Path(a.command_file).read_text(encoding="utf-8")
    try:
        code, msgs = (scan_commit_core if a.cmd == "scan-commit" else scan_push_core)(root, command)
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
