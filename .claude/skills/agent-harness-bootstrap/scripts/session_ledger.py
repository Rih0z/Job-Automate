#!/usr/bin/env python3
"""session_ledger.py — session ごとに、利用者の指示（原文）と作業で作った一時ファイルを台帳に残し、使い終わったら消す。

由来: 運用者の好み（author-preference。CR-60）。台帳は .tmp/session-ledger/<session_id>.json（schema session-ledger/v1）。
設計: 指示は hook（UserPromptSubmit）が全件を原文で記録し、Claude が振り分け、session の区切りで close が
「全件消化済み」を確かめてから台帳と使い終わった一時ファイルを消す。消すのは台帳に done と記録されたものだけ。

使い方（--root の既定は CLAUDE_PROJECT_DIR、無ければ cwd）:
  capture                                     stdin の hook 入力（session_id・prompt）を untriaged で記録する。
                                              まだ終えていない前の指示があれば、2 行目で知らせる
  hook capture --session S --src F            入口（user-prompt-capture.sh）が <S>.spool/ に書いた原文を台帳に取り込み、F の番号を出す
  register --session S <path>...              .tmp/ の下の一時ファイルを in-use で台帳に足す（同じ path は 1 件）
  set --session S <U-id> --status X [--ref R] [--evidence E] [--reason T]
        X: untriaged / in-scope / satisfied（evidence に ':'・'$ '・'exit' のどれか）/ issued（ref CR-<n>）/
           knowhow（ref KH-<4桁>）/ requirement（ref R-<3桁>）/ no-action（reason）。ref は実在を確かめる。
           issued は、終えていない CR に長期計画の順位（plan_rank）があることも確かめる
  file --session S <path> --status done|keep [--reason T]   一時ファイルの状態を変える（keep は reason 必須）
  list --session S [--open]                   1 行 1 件（--open は未消化だけ。spool の分も数える）
  report --session S                          完了報告に貼る表
  close --session S                           全件消化済みなら done の一時ファイルと台帳を消す（未消化は exit 3）
  end --session S                             SessionEnd 用。ended を立ててから close を試す（常に 0）
  orphans --current S [--stale-hours 24]      他 session の孤児（ended か 24 時間更新なしの台帳と、退けて 24 時間を
                                              過ぎた台帳だけが残る物。spool に 24 時間以内の file がある物は除く）を
                                              close し、未消化と残った file を知らせる
  hook capture|register|stop|end|orphans      hook 用（stdin の hook 入力を読む）

指示は先に <session_id>.spool/ の file（入口が書く .raw は hook の入力、.json は {ts, text}）になり、台帳に保存した後で消える。
次の書き込み・Stop・孤児の検査が残りを取り込む。取り込めない物は消さずに残して知らせ、残る間は close しない（3）。

終了コード: 0 正常（close は、台帳を消せれば、消せない一時ファイルか全文の置き場が残っても 0。出力の「消せなかった」の行で見る） / 1 hook capture が読み直しに失敗した（入口が「記録を保留」を出す） / 2 引数・台帳が不正か、台帳を開けない（「台帳を読めない」と出る。待つか、続くなら原因を直す） / 3 未消化がある・使用中の一時ファイルか残った file がある・台帳を消せない（close）・ref が見つからない・長期計画の順位が無い / 4 lock が取れない
限界: Bash で作ったファイルは PostToolUse（Write）で拾えないので register する。crash で SessionEnd が走らない時は
      次の SessionStart の orphans が拾う。並行 session の生死は ended と last_seen（時刻）で見分ける。
"""
import argparse
import json
import os
import random
import re
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA = "session-ledger/v1"
SID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
STATUSES = ("untriaged", "in-scope", "satisfied", "issued", "knowhow", "requirement", "no-action")
OPEN = ("untriaged", "in-scope")
REF_RE = {"issued": re.compile(r"^CR-\d+$"), "knowhow": re.compile(r"^KH-\d{4}$"),
          "requirement": re.compile(r"^R-\d{3}$")}
EXCLUDED = (".tmp/session-ledger/", ".tmp/handoffs/", ".tmp/handoff-ledger.json", ".tmp/discovery-log.md",
            ".tmp/session-start/", ".tmp/archive/", ".tmp/harness-setup/", ".tmp/work/",
            ".tmp/skill-review-gate/", ".tmp/local-propagation/", ".tmp/push-queue/", ".tmp/handoff-ledger.lock")
TEXT_MAX = 20000  # 字。これより長い指示は全文を別の file に置き、台帳には先頭の TEXT_HEAD 字を残す（貼られた長い log で、毎回読み書きする台帳が膨らむのを防ぐ目安。実測で決めた値ではない）
TEXT_HEAD = 2000
REQ_MAX = 2000
SHOW = 60
SAVE_RETRIES = 10  # 台帳の保存の再試行（50 ミリ秒 × 最大 10 回。Windows で読み手と重なった時）
# 案内に出すこの script のパス（置き場に依らず、実際の場所を使う）
CLI_PATH = Path(__file__).resolve().as_posix()
CLI_ARG = f'"{CLI_PATH}"' if " " in CLI_PATH else CLI_PATH
# ref の照合先（repo のルートからの相対）。移植先で置き場が違う時はここだけを書き換える
REF_SOURCES = {
    "issued": (".claude/skills/_shared/compliance-status.json", "findings"),
    "knowhow": (".claude/knowhow.json", "entries"),
    "requirement": ("docs/requirements.json", "requirements"),
}
# 課題の終わった状態の値。.claude/issue-tracker.json の closed_values と同じ値にする。移植先ではここを合わせる
CLOSED_VALUES = ("done", "false-positive", "obsolete")
PENDING_MAX = 10  # 知らせる前の指示の数
NOTICE_PATH = ".claude/request-intake.json"  # 任意。hook_notice があれば 3 行目に出す
NOTICE_MAX = 200
KEPT_MAX = 3  # 孤児の案内に場所を並べる数
RENUMBERED = "[session-ledger] 前の台帳は退けてある。指示の番号は U-001 から付け直したので、前の番号で set しない"
COMPLETION_RE = re.compile(r"^\|\s*状態\s*\|\s*完了|^\|\s*U-id\s*\|", re.M)
# Claude Code が自動で始めた turn（バックグラウンドの終了通知・別エージェントの報告・別の session からの連絡）の開きタグと閉じタグ。
# prompt の全体がこのブロックの並びと空白だけの時に限り自動の turn とみなす（is_auto_turn。先頭から線形に読む）
AUTO_BLOCKS = (("<task-notification>", "</task-notification>"), ("<agent-message", "</agent-message>"),
               ("<cross-session-message", "</cross-session-message>"))
AUTO_REASON = "自動の turn（利用者の入力ではない）"


class CliError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


class BrokenLedger(CliError):
    """台帳の中身が壊れている（開けないだけの時は CliError）。"""


def _replace(src, dst):
    """試験用の割り込み点（台帳の書き込みの最後の rename）。"""
    os.replace(src, dst)


def utcnow():
    return datetime.now(timezone.utc)


def fmt(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def short(text):
    return text.replace("\r", " ").replace("\n", " ")[:SHOW]


def _env_seconds(name, default):
    try:
        return float(os.environ[name])
    except (KeyError, ValueError):
        return default


def lock_wait():
    """書き込み操作の lock の待ち（秒）。既定 5。"""
    return _env_seconds("SESSION_LEDGER_LOCK_WAIT", 5.0)


def capture_wait():
    """capture の lock の待ち（秒）。既定 1.5（待ちきれなくても原文は spool に残るので長く待たない。hook の timeout の内に収める）。
    SESSION_LEDGER_CAPTURE_WAIT が優先し、無ければ SESSION_LEDGER_LOCK_WAIT（試験用）、どちらも無ければ 1.5。"""
    if "SESSION_LEDGER_CAPTURE_WAIT" in os.environ:
        return _env_seconds("SESSION_LEDGER_CAPTURE_WAIT", 1.5)
    return _env_seconds("SESSION_LEDGER_LOCK_WAIT", 1.5)


# ---------- lock ----------
# OS の lock（Windows は msvcrt.locking、POSIX は fcntl.flock）。持ち主が落ちれば OS が外すので、
# stale の判定も奪取もしない。lock の file は .tmp/session-ledger/.lock の 1 つで全 session が共有し、消さない
# （消すと、消された file を lock した待ち手と新しい file を lock した別のプロセスが同時に持ち主になるため）。

def _unlink(p):
    for _ in range(50):  # Windows で他のプロセスが開いている間は消せないので少し待つ
        try:
            os.remove(p)
            return
        except FileNotFoundError:
            return
        except PermissionError:
            time.sleep(0.02)
        except OSError:
            return


def _gone(p):
    """p が無いと分かった時だけ True。link はたどらない。"""
    try:
        os.lstat(p)
    except FileNotFoundError:
        return True
    except OSError:
        pass
    return False


def _os_trylock(fd):
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _os_unlock(fd):
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


class Lock:
    def __init__(self, path, wait):
        self.path = Path(path)
        self.wait = wait
        self.fd = None

    def acquire(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self.wait
        while True:
            fd = None
            try:
                fd = os.open(self.path, os.O_RDWR | os.O_CREAT)
                _os_trylock(fd)
                self.fd = fd
                return True
            except OSError:
                if fd is not None:
                    os.close(fd)
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)

    def release(self):
        if self.fd is None:
            return
        _os_unlock(self.fd)
        os.close(self.fd)
        self.fd = None


# ---------- 台帳 ----------

class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.dir = self.root / ".tmp" / "session-ledger"
        self.lock_path = self.dir / ".lock"
        self.why = None  # 読める file を取り込めなかった理由（「記録を保留」に出す）

    def ledger_path(self, sid):
        return self.dir / f"{sid}.json"

    def rel(self, p):
        return Path(os.path.relpath(p, self.root)).as_posix()

    def spool_dir(self, sid):
        return self.dir / f"{sid}.spool"

    def texts_dir(self, sid):
        return self.dir / f"{sid}.texts"

    def load(self, sid):
        p = self.ledger_path(sid)
        for _ in range(40):  # Windows では os.replace の最中に開くと PermissionError になるので少し待つ
            if not p.exists():
                return None
            try:
                raw = p.read_bytes()
                break
            except PermissionError:
                time.sleep(0.05)
            except FileNotFoundError:
                return None
            except OSError:
                pass
        else:
            raise CliError(2, f"台帳を読めない: {self.rel(p)}")
        try:
            d = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise BrokenLedger(2, f"台帳が壊れている: {self.rel(p)}")
        if not isinstance(d, dict) or d.get("schema") != SCHEMA or not isinstance(d.get("requests"), list):
            raise BrokenLedger(2, f"台帳の形が不正: {self.rel(p)}")
        d.setdefault("files", [])
        return d

    def aside(self, sid, kind):
        """退けた台帳（json）か、その全文の置き場（texts）の一覧。名前の順。"""
        return sorted(self.dir.glob(f"{sid}.{kind}.broken-*"))

    def aside_places(self, sid):
        """退けた台帳の場所。台帳の行の full_text は元の場所のままなので、移した全文の置き場を添える。"""
        full = f"（長い文の全文は {self.rel(self.dir)}/{sid}.texts.broken-*/）" if self.aside(sid, "texts") else ""
        return [self.rel(f) + full for f in self.aside(sid, "json")]

    def aside_ids(self, stale_hours):
        """退けた台帳が残る session の id。今の台帳があるかは見ない。退けてから stale_hours 以内の物は、持ち主が動いているかもしれないので除く。"""
        since = (utcnow() - timedelta(hours=stale_hours)).strftime("%Y%m%dT%H%M%SZ")
        newest = {}
        for p in self.dir.glob("*.json.broken-*"):
            sid, stamp = p.name.rsplit(".json.broken-", 1)
            newest[sid] = max(stamp, newest.get(sid, ""))
        return [sid for sid, stamp in newest.items() if stamp < since]

    def left_files(self, sid):
        """閉じるのを止める file の場所。退けた台帳と、spool の残り。"""
        return self.aside_places(sid) + [self.rel(f) for f in self.spool_files(sid)]

    def text_places(self, sid):
        """長い文の全文の置き場。今の物と、退けた物。"""
        return [d for d in (self.texts_dir(sid), *self.aside(sid, "texts")) if not _gone(d)]

    def set_aside(self, sid):
        """壊れた台帳を、全文の置き場と一緒に別名に退ける。lock の中で呼ぶ。前に退けた物は上書きしない。"""
        stamp = base = utcnow().strftime("%Y%m%dT%H%M%SZ")
        n = 1
        while any((self.dir / f"{sid}.{k}.broken-{stamp}").exists() for k in ("json", "texts")):
            n += 1
            stamp = f"{base}-{n}"
        # 置き場を先に動かす。台帳が先だと、途中で止まった時に置き場が残って上書きされる
        for kind, src in (("texts", self.texts_dir(sid)), ("json", self.ledger_path(sid))):
            if src.exists():
                _replace(src, self.dir / f"{sid}.{kind}.broken-{stamp}")

    def new(self, sid):
        t = fmt(utcnow())
        return {"schema": SCHEMA, "session_id": sid, "created": t, "last_seen": t, "ended": False,
                "requests": [], "files": []}

    def save(self, sid, d, touch=True):
        if touch:
            d["last_seen"] = fmt(utcnow())
        p = self.ledger_path(sid)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f"{p.name}.tmp-{os.getpid()}-{random.randrange(1 << 30):x}")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        for _ in range(SAVE_RETRIES):
            try:
                _replace(tmp, p)
                return
            except PermissionError:
                time.sleep(0.05)
        _unlink(tmp)
        raise CliError(4, f"台帳を書き換えられない: {self.rel(p)}")

    def spool_files(self, sid):
        d = self.spool_dir(sid)
        out = []
        for f in [*d.glob("*.json"), *d.glob("*.raw")]:
            try:
                out.append((f.stat().st_mtime_ns, f.name, f))
            except OSError:  # 消えたか、開けない。台帳に入った物は read_view が src で除く
                out.append((0, f.name, f))
        return [f for _, _, f in sorted(out)]

    def spool_items(self, sid):
        out = []
        for f in self.spool_files(sid):
            text, ts = None, fmt(utcnow())  # text が None の物は、取り込めない file（消さずに残して知らせる）
            try:
                ts = fmt(datetime.fromtimestamp(f.stat().st_mtime, timezone.utc))
                j = json.loads(f.read_bytes().decode("utf-8", "replace"))
                ts = j.get("ts") or ts
                text = j.get("prompt" if f.suffix == ".raw" else "text")
                text = writable(text) if isinstance(text, str) else None
            except Exception:  # 書きかけ・開けない・形が違う。種類によらず残す
                pass
            out.append((f, ts, text))
        return out

    def spool_is_fresh(self, sid, stale_hours):
        """届いたばかりの指示がある（動いている session が取り込む前かもしれない）。"""
        try:
            newest = max((f.stat().st_mtime for f in self.spool_files(sid)), default=0)
        except OSError:
            return True
        return time.time() - newest <= stale_hours * 3600

    def write_spool(self, sid, text):
        d = self.spool_dir(sid)
        d.mkdir(parents=True, exist_ok=True)
        now = utcnow()
        while True:
            f = d / f"{now.strftime('%Y%m%dT%H%M%S')}{now.microsecond:06d}Z-{os.getpid()}-{random.randrange(1 << 30):08x}.json"
            try:
                fd = os.open(f, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"ts": fmt(now), "text": text}, ensure_ascii=False))
            return f

    def add_request(self, sid, d, text, ts=None):
        n = max([int(r["id"][2:]) for r in d["requests"] if str(r.get("id", "")).startswith("U-")] or [0]) + 1
        rid = f"U-{n:03d}"
        auto = is_auto_turn(text)
        e = {"id": rid, "ts": ts or fmt(utcnow()), "text": text, "status": "no-action" if auto else "untriaged",
             "ref": None, "reason": AUTO_REASON if auto else None, "evidence": None}
        if len(text) > TEXT_MAX:
            td = self.texts_dir(sid)
            td.mkdir(parents=True, exist_ok=True)
            side = td / f"{rid}.txt"
            side.write_text(text, encoding="utf-8")
            e["text"] = text[:TEXT_HEAD]
            e["full_text"] = self.rel(side)
        d["requests"].append(e)
        return rid

    def merge_spool(self, sid, d):
        """spool を台帳 d に取り込み、取り込んだ file の一覧を返す（file は消さない。save の成功後に commit が消す）。"""
        merged = []
        seen = {r.get("src") for r in d["requests"]}
        for f, ts, text in self.spool_items(sid):
            if text is None:
                continue
            if f.name not in seen:
                if len(d["requests"]) >= REQ_MAX:
                    self.why = f"件数の上限 {REQ_MAX} 件"
                    break
                try:
                    self.add_request(sid, d, text, ts)
                except Exception as e:
                    self.why = type(e).__name__  # この 1 件は spool に残す
                    continue
                d["requests"][-1]["src"] = f.name
            merged.append(f)
        return merged

    def commit(self, sid, d, merged, touch=True):
        """台帳を保存してから、取り込んだ spool を消す（保存に失敗した時は spool を残す）。"""
        self.save(sid, d, touch=touch)
        for f in merged:
            _unlink(f)

    def ledger_ids(self):
        if not self.dir.exists():
            return []
        return sorted({p.name[:-5] for p in self.dir.glob("*.json")})

    # ---------- パスの判定 ----------

    @staticmethod
    def _norm(path_str):
        n = os.path.normcase(path_str)
        return n.rstrip("/\\") if len(n) > 1 else n

    def _excluded(self, rel):
        """rel（root からの相対。/ 区切り）が除外のパス自身か、その配下か。"""
        rn = self._norm(rel)
        for ex in EXCLUDED:
            base = self._norm(ex)
            if ex.endswith("/"):
                if rn == base or rn.startswith(base + os.sep):
                    return ex
            elif rn == base:
                return ex
        return None

    def key(self, rel):
        """他 session の in-use・重複の照合に使う鍵（normcase(realpath)）。"""
        return os.path.normcase(os.path.realpath(self.root / rel))

    def check_path(self, p, allow_dir=False):
        """(rel, None) か (None, 理由)。.tmp/ の下のファイルで、除外に当たらないものだけを通す。"""
        raw = Path(p)
        full = raw if raw.is_absolute() else self.root / raw
        tmp_real = self._norm(os.path.realpath(self.root / ".tmp"))
        real = self._norm(os.path.realpath(full))
        if not real.startswith(tmp_real + os.sep):
            return None, ".tmp/ の外"
        root_real = os.path.normcase(os.path.realpath(self.root))
        try:
            rel_real = Path(os.path.relpath(real, root_real)).as_posix()
            rel_given = Path(os.path.relpath(os.path.abspath(full), self.root)).as_posix()
        except ValueError:  # Windows で別ドライブ
            return None, ".tmp/ の外"
        if rel_given.startswith("../") or rel_given == "..":
            return None, ".tmp/ の外"
        for r in (rel_real, rel_given):
            ex = self._excluded(r)
            if ex:
                return None, f"除外（{ex}）"
        if not allow_dir and os.path.isdir(full):
            return None, "ディレクトリは扱わない"
        return rel_given, None

    def is_orphan(self, d, stale_hours=24):
        if d.get("ended"):
            return True
        try:
            return utcnow() - parse_ts(d["last_seen"]) > timedelta(hours=stale_hours)
        except (KeyError, ValueError, TypeError):
            return True


def spool_text(path, text):
    return f"取り込めない file {path}" if text is None else short(text)


def read_view(store, sid):
    """lock なしで読む。(台帳, 退けた台帳と spool の残りの (パス, 文) の一覧, 台帳を読めない時の CliError)。取り込めない file の文は None。
    spool を先に、台帳を後に読み、台帳に入った物を src で除く（逆の順だと、間に取り込まれた指示がどちらにも見えない）。"""
    items = store.spool_items(sid)
    err = None
    try:
        d = store.load(sid)
    except CliError as e:
        d, err = None, e
    seen = {r.get("src") for r in (d or {}).get("requests", [])}
    aside = [(p, None) for p in store.aside_places(sid)]
    return d, aside + [(store.rel(f), t) for f, _, t in items if f.name not in seen], err


def open_count(d, left):
    return sum(1 for r in (d or {}).get("requests", []) if r.get("status") in OPEN) + len(left)


def check_sid(sid):
    if not isinstance(sid, str) or not SID_RE.match(sid) or ".." in sid:
        raise CliError(2, f"session_id が不正: {sid!r}")
    return sid


def load_refs(root, status):
    """ref の照合先の一覧。読めない時は空（どの ref も見つからない）。"""
    rel, key = REF_SOURCES[status]
    try:
        d = json.loads((Path(root) / rel).read_text(encoding="utf-8"))
        return [e for e in d.get(key, []) if isinstance(e, dict)]
    except (OSError, ValueError, AttributeError, TypeError):
        return []


def lacks_plan_rank(found, issue):
    """終えていない CR に長期計画の順位が無いか。順位を使わない repo（どの finding にもキーが無い）では確かめない。"""
    if not any("plan_rank" in f for f in found):
        return False
    rank = issue.get("plan_rank")
    return issue.get("status") not in CLOSED_VALUES and not (type(rank) is int and rank >= 1)


# ---------- 書き込み操作 ----------

def locked(store):
    """全 session で共有する lock を取る（操作の入口で 1 回だけ。内部の関数は取り直さない）。"""
    lk = Lock(store.lock_path, lock_wait())
    if not lk.acquire():
        raise CliError(4, f"lock が取れない: {store.rel(lk.path)}")
    return lk


def do_capture(store, sid, text):
    try:
        f = store.write_spool(sid, writable(text))
    except OSError as e:
        return f"[session-ledger] 記録できなかった: {e.filename or store.spool_dir(sid)} に書けない（{type(e).__name__}）"
    return take_in(store, sid, f.name)


def take_in(store, sid, src=None):
    """spool を台帳に取り込み、成否によらず読み直して、src の指示の番号か、残った原文の場所を返す。"""
    try:
        lk = Lock(store.lock_path, capture_wait())
        if not lk.acquire():
            raise CliError(4, "lock 待ち")
        try:
            _take_in_locked(store, sid)
        finally:
            lk.release()
        why = store.why
    except Exception as e:
        why = str(e) if isinstance(e, CliError) else type(e).__name__
    d, left, _ = read_view(store, sid)
    reqs = (d or {}).get("requests", [])
    own = next((r for r in reqs if src and r.get("src") == src), None)
    lines = [RENUMBERED] if d is not None and store.aside(sid, "json") else []
    if own is not None and own.get("reason") != AUTO_REASON:
        lines.append(f"[session-ledger] {own['id']} を記録: .tmp/session-ledger/{sid}.json（session {sid}）")
        try:
            lines += pending_notice(store.root, [r for r in reqs if r.get("status") in OPEN and r is not own])
        except Exception as e:
            print(f"[session-ledger] 前の指示の知らせを作れなかった: {type(e).__name__}", file=sys.stderr)
    if left:
        if not why:
            why = "取り込めない file" if left[-1][1] is None else "取り込み待ち"
        more = f" ほか {len(left) - 1} 件" if len(left) > 1 else ""
        lines.append(f"[session-ledger] 記録を保留（{why}）: {left[-1][0]}{more}")
    return "\n".join(lines)


def _take_in_locked(store, sid):
    """lock の中で台帳を読み直し、spool を取り込んで保存する。壊れた台帳は別名に退ける。
    取り込む file が無ければ退けない（入れる指示が無いのに退けると、新しい台帳ができず、退けた物だけが残る）。
    その時はすぐ戻る。先へ進むと、直後に届いた file で新しい台帳を作り、壊れた台帳を上書きする。"""
    try:
        d = store.load(sid)
    except BrokenLedger:
        if not store.spool_files(sid):
            return
        store.set_aside(sid)
        d = None
    if d is None and not store.spool_files(sid):
        return
    d = d or store.new(sid)
    merged = store.merge_spool(sid, d)
    d["ended"] = False
    store.commit(sid, d, merged)


def writable(text):
    """UTF-8 で書けない文字（対になっていないサロゲート）を ? にする。"""
    return text.encode("utf-8", "replace").decode("utf-8")


def one_line(text):
    """改行と見なされる文字をすべて空白にする。文字列でない物（手で壊した台帳）は空にする。"""
    return writable(" ".join(text.splitlines())) if isinstance(text, str) else ""


def pending_notice(root, pending):
    """まだ終えていない前の指示を知らせる行。新しい指示が届いた時に、前の指示を忘れないため（CR-190）。"""
    if not pending:
        return []
    items = "、".join(f"{r.get('id')}（{r.get('status')}）「{one_line(r.get('text'))[:SHOW]}」" for r in pending[:PENDING_MAX])
    more = f"、ほか {len(pending) - PENDING_MAX} 件" if len(pending) > PENDING_MAX else ""
    lines = [f"[session-ledger] まだ終えていない前の指示が {len(pending)} 件: {items}{more}。"
             "新しい指示で置き換えず、両方を扱う"]
    try:
        notice = json.loads((Path(root) / NOTICE_PATH).read_text(encoding="utf-8"))["hook_notice"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        notice = None
    if isinstance(notice, str) and notice.strip():
        lines.append("[session-ledger] " + one_line(notice)[:NOTICE_MAX])
    return lines


def is_auto_turn(text):
    """prompt の全体が自動のブロック（開きタグから最初の対応する閉じタグまで）の並びと空白だけか。線形に読む。"""
    text = text or ""
    i, n, seen = 0, len(text), False
    while True:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            return seen
        for opener, closer in AUTO_BLOCKS:
            if text.startswith(opener, i):
                gt = text.find(">", i + len(opener) - 1)
                if gt < 0 or (not opener.endswith(">") and gt != i + len(opener)
                              and not text[i + len(opener)].isspace()):
                    return False
                end = text.find(closer, gt + 1)
                if end < 0:
                    return False
                i = end + len(closer)
                seen = True
                break
        else:
            return False


def load_for_write(store, sid, create=False):
    """(台帳, 取り込んだ spool の一覧)。台帳も spool も無く create でなければ (None, [])。"""
    d = store.load(sid)
    if d is None:
        if not create and not store.spool_files(sid):
            return None, []
        d = store.new(sid)
    return d, store.merge_spool(sid, d)


def cmd_register(store, a):
    sid = check_sid(a.session)
    rels = []
    for p in a.paths:
        rel, why = store.check_path(p)
        if rel is None:
            raise CliError(2, f"register できない（{why}）: {p}")
        rels.append(rel)
    lk = locked(store)
    try:
        d, merged = load_for_write(store, sid, create=True)
        have = {store.key(f["path"]) for f in d["files"]}
        for rel in rels:
            if store.key(rel) not in have:
                d["files"].append({"path": rel, "registered": fmt(utcnow()), "status": "in-use", "reason": None})
                have.add(store.key(rel))
        store.commit(sid, d, merged)
    finally:
        lk.release()
    return 0


def cmd_set(store, a):
    sid = check_sid(a.session)
    st = a.status
    if st not in STATUSES:
        raise CliError(2, f"status が不正: {st}")
    if st == "satisfied" and not (a.evidence and (":" in a.evidence or "$ " in a.evidence or "exit" in a.evidence)):
        raise CliError(2, "satisfied には実行したコマンドと結果か file:行 を含む --evidence が要る")
    if st == "no-action" and not a.reason:
        raise CliError(2, "no-action には --reason が要る")
    if st in REF_RE:
        if not a.ref or not REF_RE[st].match(a.ref):
            raise CliError(2, f"{st} には --ref（{REF_RE[st].pattern}）が要る")
        found = load_refs(store.root, st)
        issue = next((e for e in found if e.get("id") == a.ref), None)
        if issue is None:
            raise CliError(3, f"ref が見つからない: {a.ref}")
        if st == "issued" and lacks_plan_rank(found, issue):
            raise CliError(3, f"長期計画の順位が無い: {a.ref}")
    if not store.ledger_path(sid).exists() and not store.spool_files(sid):
        raise CliError(2, f"台帳が無い: .tmp/session-ledger/{sid}.json")
    lk = locked(store)
    try:
        d, merged = load_for_write(store, sid)
        if d is None:
            raise CliError(2, f"台帳が無い: .tmp/session-ledger/{sid}.json")
        hit = [r for r in d["requests"] if r.get("id") == a.uid]
        if not hit:
            raise CliError(2, f"指示が無い: {a.uid}")
        r = hit[0]
        r["status"], r["ref"], r["evidence"], r["reason"] = st, a.ref, a.evidence, a.reason
        store.commit(sid, d, merged)
    finally:
        lk.release()
    if store.aside(sid, "json"):
        print(RENUMBERED, file=sys.stderr)
    return 0


def cmd_file(store, a):
    sid = check_sid(a.session)
    if a.status not in ("done", "keep", "in-use"):
        raise CliError(2, f"status が不正: {a.status}")
    if a.status == "keep" and not a.reason:
        raise CliError(2, "keep には --reason が要る")
    rel, why = store.check_path(a.path, allow_dir=True)
    if rel is None:
        raise CliError(2, f"対象外（{why}）: {a.path}")
    if not store.ledger_path(sid).exists() and not store.spool_files(sid):
        raise CliError(2, f"台帳が無い: .tmp/session-ledger/{sid}.json")
    lk = locked(store)
    try:
        d, merged = load_for_write(store, sid)
        if d is None:
            raise CliError(2, f"台帳が無い: .tmp/session-ledger/{sid}.json")
        hit = [f for f in d["files"] if store.key(f["path"]) == store.key(rel)]
        if not hit:
            raise CliError(2, f"台帳に無い path: {rel}")
        hit[0]["status"], hit[0]["reason"] = a.status, a.reason
        store.commit(sid, d, merged)
    finally:
        lk.release()
    return 0


def _in_use(store, d):
    """閉じる前に片付けを待つ file の行。check_path が断る行（除外・.tmp/ の外）は、消すことも状態を変えることもできないので待たない。"""
    return [f for f in d.get("files", [])
            if f.get("status") == "in-use" and store.check_path(f["path"], allow_dir=True)[0] is not None]


def _live_in_use(store, sid):
    """他の生きている session の台帳で in-use の path の集合（path → session）。"""
    out = {}
    for other in store.ledger_ids():
        if other == sid:
            continue
        try:
            d = store.load(other)
        except CliError:
            continue
        if d is None or store.is_orphan(d):
            continue
        for f in d.get("files", []):
            if f.get("status") == "in-use":
                out[store.key(f["path"])] = other
    return out


def _next_step(store, d, kept):
    """閉じられない理由に合う案内。残っている物の分だけを並べる。kept は left_files。"""
    steps = (
        (any(r.get("status") in OPEN for r in d["requests"]), "未消化の指示は set で振り分ける（引き継ぐ物は CR 等へ移す）"),
        (_in_use(store, d), "一時ファイルは done か keep にする"),
        (kept, "残った file は、もう一度 close を打っても残る時だけ中を見て、まだ要る利用者の指示だけを、自分の session の capture に標準入力（session_id と prompt を持つ JSON）で入れ直してから消す"))
    return "。".join(text for hit, text in steps if hit)


def _close(store, sid, out, touch=True):
    """lock の中で呼ぶ。0（消した・台帳なし）/ 3（未消化・使用中・残った file がある・台帳を消せない）。touch=False は他 session の台帳を触る時（last_seen を変えない）。"""
    d, merged = load_for_write(store, sid)
    if d is None:
        if not store.aside(sid, "json") and not store.text_places(sid):
            out.append("close: 台帳なし")
            return 0
        d = store.new(sid)  # 退けた物だけが残っている。保存はしない
    else:
        store.commit(sid, d, merged, touch=touch)
    opens = [r for r in d["requests"] if r.get("status") in OPEN]
    in_use = _in_use(store, d)
    kept = store.left_files(sid)
    if opens or in_use or kept:
        waiting = read_view(store, sid)[1]  # 台帳に入ったのに消せない file は、未消化に数えない
        for r in opens:
            out.append(f"未消化: {r['id']}（{r['status']}）{short(r.get('text', ''))}")
        for f in in_use:
            out.append(f"使用中: {f['path']}")
        out += [f"残った file: {f}" for f in kept]
        rest = f"・残った file {len(kept)} 件" if kept else ""
        out.append(f"close しない: 未消化 {len(opens) + len(waiting)} 件・使用中 {len(in_use)} 件{rest}。{_next_step(store, d, kept)}。その後で再実行する")
        return 3
    others = _live_in_use(store, sid)
    stuck = []

    def remove(p, kind):
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p, ignore_errors=True)
        else:
            _unlink(p)
        if _gone(p):
            out.append(f"削除（{kind}）: {store.rel(p)}")
        else:
            stuck.append(p)
            out.append(f"消せなかった（{kind}）: {store.rel(p)}")

    for f in d["files"]:
        path = f["path"]
        if f.get("status") == "keep":
            out.append(f"保持: {path}（{f.get('reason')}）")
            continue
        rel, why = store.check_path(path, allow_dir=True)
        if rel is None:
            out.append(f"残す: {path}（{why}）")
            continue
        if store.key(rel) in others:
            out.append(f"残す: {path}（session {others[store.key(rel)]} が使用中）")
            continue
        full = store.root / rel
        if full.is_dir():
            out.append(f"残す: {path}（ディレクトリは消さない）")
            continue
        if full.exists() or full.is_symlink():
            remove(full, "一時ファイル")
    for td in store.text_places(sid):
        remove(td, "全文の置き場")
    sd = store.spool_dir(sid)
    try:
        sd.rmdir()  # 空の時だけ消える（close の間に届いた指示の file を消さない）
    except OSError:
        pass
    if not _gone(store.ledger_path(sid)):
        remove(store.ledger_path(sid), "台帳")
    if stuck:
        out.append(f"消せなかった物は、使っている process が終わるのを待って、close --session {sid} を打ち直す。一時ファイルだけは、別の session が作り直した物でない事を見てから、手で消す")
    return 3 if store.ledger_path(sid) in stuck else 0


def cmd_close(store, a):
    sid = check_sid(a.session)
    if store.load(sid) is None and not store.left_files(sid) and not store.text_places(sid):
        print("close: 台帳なし")
        return 0
    lk = locked(store)
    out = []
    try:
        rc = _close(store, sid, out)
    finally:
        lk.release()
    print("\n".join(out))
    return rc


def cmd_end(store, a):
    try:
        sid = check_sid(a.session)
        if store.load(sid) is None and not store.spool_files(sid):
            return 0
        lk = locked(store)
        try:
            d, merged = load_for_write(store, sid)
            if d is not None:
                d["ended"] = True
                store.commit(sid, d, merged)
                _close(store, sid, [])
        finally:
            lk.release()
    except CliError:
        pass
    return 0


def cmd_orphans(store, a):
    cur = check_sid(a.current)
    if not store.dir.exists():
        return 0
    try:
        lk = locked(store)
    except CliError:
        return 0
    out = []
    try:
        _orphans_locked(store, cur, a.stale_hours, out)
    finally:  # 途中で落ちても、集めた知らせは出す
        lk.release()
        if out:
            print("[session-ledger] " + "\n".join(out) if len(out) == 1 else "[session-ledger]\n" + "\n".join(out))
    return 0  # 飛ばした session があっても 0。片付けを試すだけの操作で、残りは「飛ばした」の行と次の session の開始が受け持つ


def _orphans_locked(store, cur, stale_hours, out):
    skipped = set()

    def skip(sid, e):
        """保存か後始末に失敗した session だけを飛ばし、1 行で知らせる。"""
        skipped.add(sid)
        why = str(e) if isinstance(e, CliError) else type(e).__name__
        out.append(f"飛ばした: .tmp/session-ledger/{sid}（{why}）。次の session の開始でまた試す")

    # current の ended を戻す（resume した session を孤児と誤認しない）
    try:
        d = store.load(cur)
        if d is not None and d.get("ended"):
            d, merged = load_for_write(store, cur)
            d["ended"] = False
            store.commit(cur, d, merged)
    except (CliError, OSError):  # 今の session は孤児に数えない。次の指示の取り込みが ended を書き直す
        pass
    # 台帳が無く spool だけある session は台帳を作り直し、下で孤児として扱う（stale_hours 以内の file がある物は、動いているかもしれないので触れない）
    for sd in sorted(store.dir.glob("*.spool")):
        sid = sd.name[:-6]
        if sid == cur or not SID_RE.match(sid) or store.ledger_path(sid).exists() or not store.spool_files(sid):
            continue
        if store.spool_is_fresh(sid, stale_hours):
            continue
        d = store.new(sid)
        d["ended"] = True
        try:
            store.commit(sid, d, store.merge_spool(sid, d), touch=False)
        except (CliError, OSError) as e:
            skip(sid, e)
    aside = store.aside_ids(stale_hours)
    for sid in sorted({*store.ledger_ids(), *aside}):
        if sid == cur or sid in skipped or not SID_RE.match(sid):
            continue
        try:
            d = store.load(sid)
        except CliError as e:
            out.append(f"読めない台帳: .tmp/session-ledger/{sid}.json（{e}）")
            continue
        if (sid not in aside if d is None else not store.is_orphan(d, stale_hours)) or store.spool_is_fresh(sid, stale_hours):
            continue
        told = []
        try:
            rc = _close(store, sid, told, touch=False)
        except (CliError, OSError) as e:
            out += [x for x in told if x.startswith("消せなかった")]
            skip(sid, e)
            continue
        failed = [x for x in told if x.startswith("消せなかった")]
        out += failed
        if failed and rc == 3:
            continue
        if rc == 3:
            d, left, _ = read_view(store, sid)
            n = open_count(d, left)
            busy = len(_in_use(store, d or {}))
            line = f"孤児: .tmp/session-ledger/{sid}.json 未消化 {n} 件"
            if busy:
                line += f"（使用中の一時ファイル {busy} 件）"
            kept = store.left_files(sid)
            if kept:
                line += f"・残った file {len(kept)} 件（{'、'.join(kept[:KEPT_MAX])}{' ほか' if len(kept) > KEPT_MAX else ''}）"
            out.append(line + f"。{_next_step(store, d or store.new(sid), kept)}。その後で python {CLI_ARG} close --session {sid}")
        else:
            out.append(f"孤児を close: .tmp/session-ledger/{sid}.json")


# ---------- 読むだけの操作 ----------

def _rows(store, sid, only_open=False):
    d, left, err = read_view(store, sid)
    if err:
        raise err
    rows = []
    for r in (d or {}).get("requests", []):
        if only_open and r.get("status") not in OPEN:
            continue
        rows.append((r["id"], r.get("status"), r.get("ref") or "-", short(r.get("text", "")),
                     r.get("evidence") or r.get("reason") or "-"))
    for path, text in left:
        rows.append(("(spool)", "untriaged", "-", spool_text(path, text), "-"))
    return d, left, rows


def cmd_list(store, a):
    sid = check_sid(a.session)
    _, _, rows = _rows(store, sid, a.open)
    for rid, st, ref, text, _ in rows:
        print(f"{rid}\t{st}\t{ref}\t{text}")
    return 0


def cmd_report(store, a):
    sid = check_sid(a.session)
    d, left, rows = _rows(store, sid)
    print("| U-id | 原文（先頭 60 字） | 状態 | 参照 | 証跡 |")
    print("|---|---|---|---|---|")
    for rid, st, ref, text, ev in rows:
        cell = lambda s: str(s).replace("|", "\\|")
        print(f"| {rid} | {cell(text)} | {st} | {cell(ref)} | {cell(ev)} |")
    print("")
    print(f"未消化: {open_count(d, left)} 件")
    return 0


# ---------- hook ----------

def read_hook_input():
    raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    try:
        ev = json.loads(raw) if raw.strip() else None
    except ValueError:
        return None
    return ev if isinstance(ev, dict) else None


def valid_sid(ev):
    sid = (ev or {}).get("session_id")
    return sid if isinstance(sid, str) and SID_RE.match(sid) and ".." not in sid else None


def hook_capture(store, sid=None, src=None):
    try:
        if sid is None:  # 標準入力の hook 入力（手で打つ時と、入口だけが古い間）
            ev = read_hook_input()
            sid = valid_sid(ev)
            if not sid or not isinstance(ev.get("prompt"), str):
                return 0
            msg = do_capture(store, sid, ev["prompt"])
        else:
            msg = take_in(store, check_sid(sid), src)
    except OSError as e:
        print(f"[session-ledger] 記録できなかった: {e}", file=sys.stderr)
        return 1 if src else 0  # 入口は 0 以外なら「記録を保留」と原文の場所を出す
    if msg:
        print(msg)
    return 0


def hook_register(store):
    ev = read_hook_input()
    sid = valid_sid(ev)
    fp = ((ev or {}).get("tool_input") or {}).get("file_path")
    if not sid or not isinstance(fp, str):
        return 0
    rel, _ = store.check_path(fp)
    if rel is None:
        return 0
    try:
        cmd_register(store, argparse.Namespace(session=sid, paths=[rel]))
    except (CliError, OSError):
        pass
    return 0


def hook_stop(store):
    ev = read_hook_input()
    if not ev:
        return 0
    again = bool(ev.get("stop_hook_active"))  # どれかの Stop の hook が 1 度止めた後の turn。止めずに、残りだけを知らせる
    sid = valid_sid(ev)
    if not sid:
        return 0
    held = take_in(store, sid) if store.spool_files(sid) else ""
    d, left, err = read_view(store, sid)
    if err and not left:
        print(json.dumps({"systemMessage": f"[session-ledger] {err}（指示の台帳を確かめられない）"}, ensure_ascii=False))
        return 0
    reqs = (d or {}).get("requests", [])
    untriaged = [(r["id"], short(r.get("text", ""))) for r in reqs if r.get("status") == "untriaged"]
    untriaged += [("(spool)", spool_text(p, t)) for p, t in left]
    in_scope = [(r["id"], r.get("text", "")) for r in reqs if r.get("status") == "in-scope"]
    msg = ev.get("last_assistant_message") or ""
    reasons = []
    if untriaged:
        items = "、".join(f"{i}「{t}」" for i, t in untriaged)
        reasons.append(f"[session-ledger] 振り分けていない指示が {len(untriaged)} 件: {items}。"
                       f"python {CLI_ARG} set --session {sid} U-xxx --status ... で振り分ける")
        if left:
            reasons.append((held + "。" if held else "") + "(spool) は、次の指示か Stop で自動で入るので、入れ直さない。")
        if isinstance(err, BrokenLedger):
            reasons.append(f"[session-ledger] {err}。次の指示の取り込みが退けるので、手で直さず消さない")
        elif err:
            reasons.append(f"[session-ledger] {err}。待つか、続くなら原因を直す。それまで set は使えない")
        if any(t is None for _, t in left):
            reasons.append("「取り込めない file」だけは、書いている途中かもしれないので、もう一度 list を見て、"
                           "残っていれば中を見て、指示なら capture に標準入力（session_id と prompt を持つ JSON）で入れ直してから消す")
    if in_scope and COMPLETION_RE.search(msg):
        items = "、".join(f"{i}「{short(t)}」" for i, t in in_scope)
        reasons.append(f"[session-ledger] 完了と報告したが満たしていない指示が {len(in_scope)} 件: {items}。"
                       f"satisfied（evidence 付き）か issued にする")
    if reasons and again:
        text = "[session-ledger] まだ残っています（止めていません）。\n" + "\n".join(reasons)
        print(json.dumps({"systemMessage": text}, ensure_ascii=False))
    elif reasons:
        print(json.dumps({"decision": "block", "reason": "\n".join(reasons)}, ensure_ascii=False))
    elif in_scope and not again:
        print(json.dumps({"systemMessage": f"[session-ledger] 作業中の指示が {len(in_scope)} 件（in-scope）"},
                         ensure_ascii=False))
    return 0


def hook_end(store):
    sid = valid_sid(read_hook_input())
    if sid:
        cmd_end(store, argparse.Namespace(session=sid))
    return 0


def hook_orphans(store):
    sid = valid_sid(read_hook_input())
    if sid:
        try:
            cmd_orphans(store, argparse.Namespace(current=sid, stale_hours=24))
        except (CliError, OSError):
            pass
    return 0


# ---------- main ----------

def build_parser():
    ap = argparse.ArgumentParser(description="session ごとの指示と一時ファイルの台帳")
    ap.add_argument("--root", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name):
        p = sub.add_parser(name)
        p.add_argument("--root", default=argparse.SUPPRESS)
        return p
    add("capture")
    p = add("register"); p.add_argument("--session", required=True); p.add_argument("paths", nargs="+")
    p = add("set"); p.add_argument("--session", required=True); p.add_argument("uid")
    p.add_argument("--status", required=True); p.add_argument("--ref"); p.add_argument("--evidence")
    p.add_argument("--reason")
    p = add("file"); p.add_argument("--session", required=True); p.add_argument("path")
    p.add_argument("--status", required=True); p.add_argument("--reason")
    p = add("list"); p.add_argument("--session", required=True); p.add_argument("--open", action="store_true")
    p = add("report"); p.add_argument("--session", required=True)
    p = add("close"); p.add_argument("--session", required=True)
    p = add("end"); p.add_argument("--session", required=True)
    p = add("orphans"); p.add_argument("--current", required=True)
    p.add_argument("--stale-hours", type=float, default=24)
    p = add("hook"); p.add_argument("event", choices=["capture", "register", "stop", "end", "orphans"])
    p.add_argument("--session"); p.add_argument("--src")  # capture だけが使う
    return ap


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = build_parser()
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    store = Store(a.root or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    try:
        if a.cmd == "capture":
            return hook_capture(store)
        if a.cmd == "hook" and a.event == "capture":
            return hook_capture(store, a.session, a.src)
        if a.cmd == "hook":
            return {"register": hook_register, "stop": hook_stop,
                    "end": hook_end, "orphans": hook_orphans}[a.event](store)
        return {"register": cmd_register, "set": cmd_set, "file": cmd_file, "list": cmd_list,
                "report": cmd_report, "close": cmd_close, "end": cmd_end, "orphans": cmd_orphans}[a.cmd](store, a)
    except CliError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
