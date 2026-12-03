#!/usr/bin/env python3
"""local_propagation.py — 改善を端末ローカルの対象（gitignore した .claude/local-targets.json）へ反映したかを記録し、
記録の無いまま session を終えようとしたら止める（CR-102・KH-0021）。

命令:
  status [--json] [--root R]          対象ごとの基準の状態と未反映の commit を出す（書き換えない）
  record --target P --source C (--target-commit T | --not-applicable "理由") [--reset-baseline] [--root R]
                                    反映の記録を .claude/local-propagation.json（gitignore）に足す
  hook stop [--root R]                Stop の hook（stdin に hook の入力）。この session の開始後の移植できる要素の
                                    commit に記録が無ければ {"decision":"block"} を出す
  hook session-start [--root R]       SessionStart の hook。開始時刻を書き、前からある未反映を stdout で知らせる

--root を省いた時は CLAUDE_PROJECT_DIR、無ければこの script の 2 つ上（hook の案内する命令は --root を書かない）。
置き場: 設定（local-targets.json・local-propagation.json）は main の作業ツリー（main_root）、
開始時刻の file と git の HEAD は --root（worktree ならその worktree）。
終了コード: status・record は 0 = 成功、2 = 入力・設定の誤り（stderr の先頭に "local-propagation: "）、3 = 想定外の例外、または git の timeout。
hook は常に 0。
試験の継ぎ目: LOCAL_PROPAGATION_TEST_RAISE=1 で処理の始めに RuntimeError を起こす（本番では設定しない）。
モジュールの属性 GIT_CMD・GIT_TIMEOUT_SEC（git() が呼ぶたびに読む。試験は mock.patch.object で差し替える）。
Python 3.8 以上・標準ライブラリのみ。git 2.31 以上。対象のパスは伏せない（反映の作業の道具なので。出す先は端末ローカル）。
設計: .tmp/work/cr102/design.md（端末ローカル）。試験: .claude/hooks/test_local_propagation.py
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import local_targets as lt  # noqa: E402

SCHEMA = "local-propagation/v1"
REL = ".claude/local-propagation.json"
START_DIR = ".tmp/local-propagation"
PORTABLE = (".claude/skills/", ".claude/hooks/", ".claude/agents/")
STATUSES = ("applied", "not-applicable")
SID_RE = re.compile(r"[A-Za-z0-9_.-]{1,128}")
SHA_RE = re.compile(r"[0-9a-f]{40}")
BAD_CATEGORIES = ("Cc", "Cs", "Zl", "Zp")  # 表示の行を乱す文字（C0・C1 の制御文字・DEL・組になっていないサロゲート・行と段落の区切り）
PRUNE_SEC = 7 * 86400
GIT_CMD = ["git"]
GIT_TIMEOUT_SEC = 10  # PORTABLE の git log は 473 commit で 0.46 秒（2026-12-03）。その 20 倍の余裕
PREFIX = "local-propagation: "
RECORD_HINT = ('python .claude/hooks/local_propagation.py record --target "{path}" --source HEAD '
               '(--target-commit <対象の commit> | --not-applicable "<何を見て当てはまらないと判断したか>")')
RESET_HINT = ('python .claude/hooks/local_propagation.py record --target "{path}" --source HEAD '
              '--not-applicable "<理由>" --reset-baseline')


class UsageError(Exception):
    pass


class GitTimeout(Exception):
    pass


TIMEOUT_MSG = "git が {sec} 秒で応答しないので検査をしていない"


# ---------- git ----------
def git(cwd, *args):
    try:
        p = subprocess.run([*GIT_CMD, "-c", "core.quotepath=false", *args], cwd=str(cwd), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        raise GitTimeout(TIMEOUT_MSG.format(sec=GIT_TIMEOUT_SEC))
    except (OSError, ValueError):
        return 1, ""
    return p.returncode, p.stdout.strip()


def resolve(proj, rev):
    rc, out = git(proj, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{rev}^{{commit}}")
    return out if rc == 0 and SHA_RE.fullmatch(out) else None


def is_ancestor(proj, a, b):
    rc, _ = git(proj, "merge-base", "--is-ancestor", "--end-of-options", a, b)
    return rc == 0


def toplevel(path):
    if not os.path.isdir(path):
        return None
    rc, out = git(path, "rev-parse", "--show-toplevel")
    return out if rc == 0 and out else None


def target_key(path):
    top = toplevel(path)
    return lt.norm_key(top) if top else None


# ---------- 純粋な関数 ----------
def shown(text):
    """記録のファイル由来の文字列を誤りの文・表示に入れる前に、bad_text に当たる文字を「バックスラッシュ + u + 16 進 4 桁」に置き換える。"""
    return "".join("\\u%04x" % ord(ch) if unicodedata.category(ch) in BAD_CATEGORIES else ch for ch in str(text))


def bad_text(text):
    """表示の行を乱す文字（Unicode の分類 Cc・Cs・Zl・Zp）を含めば True。record の引数と記録の読み込みで使う。"""
    return any(unicodedata.category(ch) in BAD_CATEGORIES for ch in text)


def decide(commits, started_at):
    """commits: (sha, committer_epoch) の列。開始時刻以後の sha を返す。"""
    return [sha for sha, t in commits if t >= started_at]


# ---------- 記録 ----------
def empty_state():
    return {"schema": SCHEMA, "targets": {}}


def _check_state(raw):
    if not isinstance(raw, dict) or raw.get("schema") != SCHEMA:
        return [f"schema が {SCHEMA} でない"]
    targets = raw.get("targets")
    if not isinstance(targets, dict):
        return ["targets が object でない"]
    errs = []
    for k, e in targets.items():
        if not isinstance(e, dict):
            errs.append(f"{shown(k)}: object でない")
            continue
        if "synced" in e and not (isinstance(e["synced"], str) and SHA_RE.fullmatch(e["synced"])):
            errs.append(f"{shown(k)}: synced が 40 桁の sha でない")
        log = e.get("log", [])
        if not isinstance(log, list):
            errs.append(f"{shown(k)}: log が配列でない")
            continue
        for i, row in enumerate(log, 1):
            if not isinstance(row, dict) or set(row) != {"source", "status", "target_commit", "reason", "at"}:
                errs.append(f"{shown(k)}: log #{i} の欄が違う")
            elif row["status"] not in STATUSES:
                errs.append(f"{shown(k)}: log #{i} の status が未知")
            elif row["reason"] is not None and not (isinstance(row["reason"], str) and not bad_text(row["reason"])):
                errs.append(f"{shown(k)}: log #{i} の reason に表示の行を乱す文字がある")
    return errs


def load_state(conf):
    """(state, errors)。file が無ければ空の state。壊れていれば (None, [文])。"""
    path = Path(conf) / REL
    if not path.exists():
        return empty_state(), []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None, [f"{REL} の JSON が読めない"]
    errs = _check_state(raw)
    return (None, errs) if errs else (raw, [])


def base_state(proj, entry):
    """none / ok / broken。entry は記録の対象 1 件の dict。"""
    synced = entry.get("synced")
    if not synced:
        return "none"
    head = resolve(proj, "HEAD")
    sha = resolve(proj, synced)
    if not sha or not head or not is_ancestor(proj, sha, head):
        return "broken"
    log = entry.get("log") or []
    if not log or log[-1].get("source") != synced:
        return "broken"
    return "ok"


def portable_commits(proj, since=None):
    rng = f"{since}..HEAD" if since else "HEAD"
    rc, out = git(proj, "log", "--format=%H %ct", rng, "--", *PORTABLE)
    if rc != 0:
        return []
    res = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].isdigit():
            res.append((parts[0], int(parts[1])))
    return res


# ---------- 設定 ----------
def roots(root):
    """(作業の場所, 設定の場所)。設定の場所は lt.main_root と同じ求め方を git() で行う（timeout を効かせる）。"""
    proj = Path(root)
    rc, out = git(proj, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return proj, (Path(out).parent if rc == 0 and out else proj)


def load_targets(conf):
    """(targets, error)。targets は [(元のパス, キー or None)]（キーで重複を除く）。file が無ければ (None, None)。"""
    cfg, err, _raw = lt.load(conf)
    if err:
        return None, "local-targets.json が読めない（" + "; ".join(err) + "）"
    if cfg is None:
        return None, None
    seen, res = set(), []
    for t in cfg.get("targets", []):
        path = t["path"]
        key = target_key(path)
        if key is not None:
            if key in seen:
                continue
            seen.add(key)
        res.append((path, key))
    return res, None


def candidates(proj, entry, bs):
    if bs == "ok":
        return portable_commits(proj, entry["synced"])
    return portable_commits(proj)


def last_of(entry):
    log = entry.get("log") or []
    return {"status": log[-1]["status"], "reason": log[-1]["reason"]} if log else None


def maybe_raise():
    if os.environ.get("LOCAL_PROPAGATION_TEST_RAISE") == "1":
        raise RuntimeError("test")


# ---------- status ----------
def cmd_status(root, as_json):
    maybe_raise()
    proj, conf = roots(root)
    targets, err = load_targets(conf)
    if err:
        raise UsageError(err)
    state, serr = load_state(conf)
    if state is None:
        raise UsageError("; ".join(serr))
    rows = []
    for path, key in targets or []:
        if key is None:
            rows.append({"path": path, "key": None, "base": None, "synced": None, "pending": None,
                         "last": None, "error": "評価できない（存在しない・git のリポジトリでない）"})
            continue
        entry = state["targets"].get(key, {"log": []})
        bs = base_state(proj, entry)
        pending = [s for s, _ in portable_commits(proj, entry["synced"])] if bs == "ok" else None
        rows.append({"path": path, "key": key, "base": bs, "synced": entry.get("synced"), "pending": pending,
                     "last": last_of(entry), "error": None})
    if as_json:
        print(json.dumps({"targets": rows}, ensure_ascii=False))
        return 0
    if not rows:
        print("対象なし（.claude/local-targets.json が無いか、対象が 0 件）")
        return 0
    for r in rows:
        if r["error"]:
            line = f"- 対象: {r['path']}: {r['error']}"
        elif r["base"] == "none":
            line = f"- 対象: {r['path']}: 基準が無いので件数を出さない。記録: {RECORD_HINT.format(path=r['path'])}"
        elif r["base"] == "broken":
            line = f"- 対象: {r['path']}: 基準が壊れている。回復: {RESET_HINT.format(path=r['path'])}"
        else:
            short = " ".join(s[:8] for s in r["pending"])
            line = f"- 対象: {r['path']}: 未反映 {len(r['pending'])} 件" + (f"（{short}）" if short else "")
        if r["last"]:
            line += f" / 最後の記録: {r['last']['status']}" + (f"（{r['last']['reason']}）" if r["last"]["reason"] else "")
        print(line)
    return 0


# ---------- record ----------
def cmd_record(root, target, source, target_commit, reason, reset):
    maybe_raise()
    proj, conf = roots(root)
    targets, err = load_targets(conf)
    if err:
        raise UsageError(err)
    if targets is None:
        raise UsageError(".claude/local-targets.json が無い")
    key = target_key(target)
    if key is None or key not in {k for _, k in targets if k}:
        msg = f"対象が local-targets.json に無い（git のルートで照合した。受け取った --target: {shown(target)}）"
        if re.match(r"^[A-Za-z]:[^\\/]", target):
            msg += "。シェルが \\ を消した可能性。引用符で囲むか / で書く"
        raise UsageError(msg)
    head = resolve(proj, "HEAD")
    src = resolve(proj, source)
    if not src:
        raise UsageError("--source をこのリポジトリの commit に解決できない")
    if not head or not is_ancestor(proj, src, head):
        raise UsageError("--source が HEAD の祖先でない")
    if reason is not None and not reason.strip():
        raise UsageError("--not-applicable の理由が空")
    if reason is not None and bad_text(reason):
        raise UsageError("--not-applicable の理由に改行・制御文字がある（1 行で書く）")
    state, serr = load_state(conf)
    if state is None:
        raise UsageError("; ".join(serr) + "（上書きしない）")
    entry = state["targets"].get(key, {"log": []})
    bs = base_state(proj, entry)
    if bs == "ok":
        if reset:
            raise UsageError("--reset-baseline は基準が無い・壊れている時だけ使う")
        if src != entry["synced"] and not is_ancestor(proj, entry["synced"], src):
            raise UsageError("--source が今の基準の子孫でない")
    elif bs == "broken" and not reset:
        raise UsageError("基準が壊れている。回復: " + RESET_HINT.format(path=target))
    if target_commit is not None:
        top = toplevel(target)
        if not top or not resolve(top, target_commit):
            raise UsageError("--target-commit が対象のリポジトリに無い")
        target_commit = resolve(top, target_commit)
    entry.setdefault("log", []).append({
        "source": src, "status": "applied" if target_commit else "not-applicable",
        "target_commit": target_commit, "reason": reason,
        "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    entry["synced"] = src
    state["targets"][key] = entry
    lt.atomic_write(Path(conf) / REL, json.dumps(state, ensure_ascii=False, indent=2) + "\n")
    if reason is not None:
        sys.stderr.write(f"{PREFIX}当てはまらないと記録した: {reason}\n")
    return 0


# ---------- hook ----------
def read_event():
    try:
        ev = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return {}
    return ev if isinstance(ev, dict) else {}


def valid_sid(sid):
    return isinstance(sid, str) and SID_RE.fullmatch(sid) and ".." not in sid


def start_file(proj, sid):
    return Path(proj) / START_DIR / f"session-{sid}.json"


def read_started(proj, sid):
    if not valid_sid(sid):
        return None
    try:
        v = json.loads(start_file(proj, sid).read_text(encoding="utf-8")).get("started_at")
    except (OSError, UnicodeDecodeError, ValueError, AttributeError):
        return None
    return v if isinstance(v, int) else None


def hook_stop(root, ev):
    if ev.get("stop_hook_active") is True:
        return None
    try:
        maybe_raise()
        proj, conf = roots(root)
        targets, err = load_targets(conf)
        if err:
            return {"systemMessage": f"{PREFIX}local-targets.json を読めないので反映の検査をしていない"}
        evaluable = [(p, k) for p, k in targets or [] if k]
        if not evaluable:
            return None
        started = read_started(proj, ev.get("session_id"))
        state, _serr = load_state(conf)
        corrupt = state is None
        if started is None:
            n = 0
            for _path, key in evaluable:
                entry = {"log": []} if corrupt else state["targets"].get(key, {"log": []})
                n += len(candidates(proj, entry, "none" if corrupt else base_state(proj, entry)))
            if not n:
                return None
            return {"systemMessage": f"{PREFIX}開始時刻を確かめられないので、この session の commit を確かめていない"
                                     f"（未反映の候補 {n} 件）"}
        lines = []
        for path, key in evaluable:
            entry = {"log": []} if corrupt else state["targets"].get(key, {"log": []})
            bs = "none" if corrupt else base_state(proj, entry)
            hits = decide(candidates(proj, entry, bs), started)
            if not hits:
                continue
            if bs == "broken":
                lines.append(f"- 対象: {path}: この session の開始後の移植できる要素の commit {len(hits)} 件。"
                             f"基準が壊れている。回復: {RESET_HINT.format(path=path)}")
            else:
                lines.append(f"- 対象: {path}: この session の開始後の移植できる要素の commit {len(hits)} 件に反映の記録が無い。"
                             f"反映して対象で commit・push してから記録: {RECORD_HINT.format(path=path)}")
        if not lines:
            return None
        head = "反映の記録が無い（CLAUDE.md の KH-0021）。"
        if corrupt:
            head = f"{REL} の記録が壊れている（直してから記録する）。" + head
        return {"decision": "block", "reason": head + "\n" + "\n".join(lines)}
    except GitTimeout as ex:
        return {"systemMessage": f"{PREFIX}{ex}"}
    except Exception as ex:  # stop の hook で session を閉じ込めない
        return {"systemMessage": f"{PREFIX}反映の検査で想定外の誤り（{type(ex).__name__}）"}


def hook_session_start(root, ev):
    try:
        maybe_raise()
        proj = Path(root)
        sid = ev.get("session_id")
        if valid_sid(sid):
            d = Path(proj) / START_DIR
            f = start_file(proj, sid)
            if not f.exists():
                lt.atomic_write(f, json.dumps({"started_at": int(time.time())}) + "\n")
            now = time.time()
            for old in d.glob("session-*.json"):
                try:
                    if now - old.stat().st_mtime > PRUNE_SEC:
                        old.unlink()
                except OSError:
                    pass
        proj, conf = roots(root)
        targets, err = load_targets(conf)
        if err or not targets:
            return
        evaluable = [(p, k) for p, k in targets if k]
        if not evaluable:
            return
        state, _serr = load_state(conf)
        if state is None:
            print(f"{PREFIX}反映の記録が壊れている。直すまで基準を数えられない（{REL}）")
            return
        for path, key in evaluable:
            entry = state["targets"].get(key, {"log": []})
            bs = base_state(proj, entry)
            if bs == "none":
                print(f"- 対象: {path}: 反映の基準が無い。記録: {RECORD_HINT.format(path=path)}")
            elif bs == "broken":
                print(f"- 対象: {path}: 反映の基準が壊れている。回復: {RESET_HINT.format(path=path)}")
            else:
                n = len(portable_commits(proj, entry["synced"]))
                if n:
                    print(f"- 対象: {path}: 未反映の移植できる要素の commit {n} 件（KH-0021）。記録: {RECORD_HINT.format(path=path)}")
    except GitTimeout as ex:
        sys.stderr.write(f"{PREFIX}{ex}\n")
    except Exception as ex:
        sys.stderr.write(f"{PREFIX}想定外の誤り（{type(ex).__name__}）\n")


# ---------- CLI ----------
class Parser(argparse.ArgumentParser):
    def error(self, message):
        sys.stderr.write(f"{PREFIX}{message}\n")
        sys.exit(2)


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = Parser(prog="local_propagation.py", description="改善を端末ローカルの対象へ反映した記録")
    sub = ap.add_subparsers(dest="cmd", required=True, parser_class=Parser)
    st = sub.add_parser("status")
    st.add_argument("--json", action="store_true")
    st.add_argument("--root", default=None)
    rc = sub.add_parser("record")
    rc.add_argument("--target", required=True)
    rc.add_argument("--source", required=True)
    g = rc.add_mutually_exclusive_group(required=True)
    g.add_argument("--target-commit")
    g.add_argument("--not-applicable", dest="reason")
    rc.add_argument("--reset-baseline", action="store_true")
    rc.add_argument("--root", default=None)
    hk = sub.add_parser("hook")
    hk.add_argument("kind", choices=["stop", "session-start"])
    hk.add_argument("--root", default=None)
    a = ap.parse_args(argv)
    if a.root is None:
        a.root = os.environ.get("CLAUDE_PROJECT_DIR") or str(HERE.parent.parent)

    if a.cmd == "hook":
        ev = read_event()
        if a.kind == "stop":
            out = hook_stop(a.root, ev)
            if out:
                print(json.dumps(out, ensure_ascii=False))
        else:
            hook_session_start(a.root, ev)
        return 0
    try:
        if not os.path.isdir(a.root):
            raise UsageError("--root が無い")
        if a.cmd == "status":
            return cmd_status(a.root, a.json)
        return cmd_record(a.root, a.target, a.source, a.target_commit, a.reason, a.reset_baseline)
    except UsageError as e:
        sys.stderr.write(f"{PREFIX}{e}\n")
        return 2
    except GitTimeout as e:
        sys.stderr.write(f"{PREFIX}{e}\n")
        return 3
    except Exception as e:
        sys.stderr.write(f"{PREFIX}想定外の誤り（{type(e).__name__}）\n")
        return 3


if __name__ == "__main__":
    sys.exit(main())
