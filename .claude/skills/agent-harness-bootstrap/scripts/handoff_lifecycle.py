#!/usr/bin/env python3
"""handoff_lifecycle.py — handoff の受領を記録し、使い終わったら消し、古い残りを知らせる。

handoff の本体は書き換えない。受領の記録は .tmp/handoff-ledger.json（台帳）に持つ。
対象は、resolve 後に「.tmp/handoffs/ 直下の .md の通常ファイル」であるものだけ。

Python 3.9 以上（標準ライブラリだけ）。使い方（cwd 基準の相対パスも可）:
  receive <path> [--now ISO]                  受領を台帳に記録する（sha256 も記録）
  receive --title T [--dir DIR] [--now ISO]   最初の見出しが T と一致する 1 件を受領する
  done <path> [--force] [--confirmed]         受領済みのものを削除し、台帳から外す
  done <path> --config CFG                    config が git_tracked の時、追跡中なら削除を stage する（staged: 行）
  remind [--dir DIR] [--hours 4] [--days 30] [--now ISO] [--config CFG] [--keep-referenced DIR]...
         [--only-main-worktree]               受領済みの残りと、未受領で古いものをファイル名だけで出す
                                              （設定や台帳を確かめられない時は「確かめられなかった」の 1 行も出す）
         [--received-since ISO]               --received-since を付けると、その時刻以降に受領して done していない
                                              ものだけを出す（Stop hook 用。未受領の古いものは見ない）。
                                              別の会話だけが受領したと分かるものは出さない。会話の ID は環境変数
                                              CLAUDE_CODE_SESSION_ID で、分からない時は今までどおり出す（CR-234）
  sweep [--dir DIR] [--days 30] [--now ISO] [--apply] [--config CFG] [--keep-referenced DIR]...
                                              未受領で古いものを一覧する。--apply で、handoffs_dir の親の archive/handoffs/
                                              （既定では .tmp/archive/handoffs/）へ退避する
                                              （退避は標準動作で確認は要らない。移動なので archive から戻せる）。
                                              台帳の lock の中で、受領・更新時刻・work_status を見直してから移す
  release --issue <path> [--config CFG] [--dry-run]
                                              close・取り下げ・統合した issue の handoff を片付ける。片付けてよいかは
                                              handoff 自身の frontmatter の issue: だけで決める: (A) パスがその issue、または
                                              (B) .claude/issue-tracker.json がある repo で、file 名が同じで、状態だけを移した前の
                                              パスか file 名だけの値で、同じ名前の別の file が置き場に無い（CR-50）。issue の handoff
                                              欄（release.handoff_field_regex）にあるだけの物は、理由を出して残す。相対パスはこの
                                              repo の物と読むので、別の repo の issue は絶対パスで書く。
                                              handoffs_dir の直下に無いもの（別 repo 等）は触らない。別の active な
                                              issue からの参照・work_status: in_progress・受領済みで未 done のものは理由を出して
                                              残す。close した issue の handoff は、既定では使い終わったものとして削除する（CR-60）。
                                              git_tracked: true で追跡中なら削除を stage する。config の release_untracked が
                                              archive なら、追跡中として stage しないもの（追跡外・git を呼べない）は削除せず
                                              handoffs_dir の親の archive/handoffs/released/（既定では
                                              .tmp/archive/handoffs/released/）へ移す（既定 delete）。issue が closed の状態になければ exit 2 で何もしない。状態は、
                                              .claude/issue-tracker.json があれば、issue を含むいちばん深い状態ディレクトリで
                                              決める（その下のサブフォルダも扱う）。無ければ、親ディレクトリの名前が config の
                                              release.closed_dirs にあるかで決める（サブフォルダは扱わない）。参照先に読めない物が
                                              ある時も exit 2 で何もしない（参照された handoff を消さないため。sweep も同じ）。
                                              --dry-run は、同じ検査をして、消す物を「消す予定」（移すなら「移す予定」）と
                                              出すだけで、何も変えない。
                                              --config が無ければ、cwd の git の作業ツリーの root（git の外なら cwd）の
                                              .claude/handoff-lifecycle.json を自動で読む（親へは辿らない。1.8.36）。見つからなければ
                                              exit 2 で何もしない（--keep-referenced だけの呼び出しも同じ）。自動で読んだ config の時は、
                                              config の link を解いた先の .claude/ の親が探した作業ツリーの root と違うか、
                                              handoffs_dir（--dir を含む）が作業ツリーの外なら exit 2。
receive は frontmatter に issue: <path> か issue: none が無ければ警告を出し、remind は「issue 未記載」と付ける。

除外: --keep-referenced（または config の keep_referenced）の配下（再帰、.md .json .yaml .yml .txt）の本文に
      ファイル名か拡張子なしの名前が出てくるもの（大文字・小文字は区別しない）、先頭 60 行に
      work_status: in_progress があるもの（2 つの語がそろえば当たり、書き方は問わない）、UTF-8 の文章として読めないもの（remind は除かない）、
      受領済みのもの。release と sweep は、
      拡張子を問わず全部の file のバイト列を照らし、中を調べられない物（圧縮された物・実行用の物・読めない物）が
      あれば exit 2、画像があれば警告を出す。空白・記号・日本語を含む名前は、書く道具ごとに形が変わる（%20 など）
      ので、調べずに残す（CR-255）。
config（.claude/handoff-lifecycle.json）: script / source / source_sha256 / handoffs_dir /
      keep_referenced [{"path", "required"}] / days / git_tracked / release_untracked（archive / delete）/
      release {"closed_dirs": [...], "handoff_field_regex": [...]}。相対パスは config のある .claude/ の親が基準。
git_tracked: true の時、sweep --apply・done・release は追跡中のファイルをその場で stage し（rename / 削除）、
      staged: 行にパスを出す。commit と push はしない（そのパスだけを利用者側で commit する）。

終了コード: 0 正常 / 2 パス・引数が不正 / 3 未受領 / 4 見出しの一致なし / 5 見出しの一致が複数
            / 6 見出しで受領したものは --confirmed が要る / 7 受領した後に本体が変わった
            / 8 台帳の lock が取れない（何も変えていない。receive・done・release・sweep --apply）
            / 9 一部が済んでいない（出た文のとおりに直す）: file を読めない・消せない・移せない・書けない
              （ほかの program が開いている時など。remind は除く。release と sweep --apply が台帳を読めない時は 2）、git_tracked: true なのに stage できたか分からない
--force は利用者が指示した時だけ使う（未受領・変更・確認の検査を飛ばして削除する）。
"""
import argparse
import contextlib
import functools
import hashlib
import itertools
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

REMIND_LIMIT = 5  # remind が 1 行に並べる名前の数。会話の始まりの知らせを短く保つ目安（実測で決めた値ではない）
# receive・done・release・sweep --apply が台帳の lock を待つ長さ（秒）。session_ledger.py の既定と同じ値
# （1 回の読み書きはミリ秒なので、ふつうは待たない。CR-234）
LEDGER_LOCK_WAIT = 5.0
NOT_FINISHED = 9  # 終了コード: 頼まれた事の一部が済んでいない
DEFAULT_DAYS = 30  # remind と sweep で同じ日数を使う（未受領で古いものの退避は確認なしの標準動作）


class CliError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def parse_now(s):
    if not s:
        return datetime.now().astimezone()
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        raise CliError(2, f"--now の値が不正: {s}")
    return d if d.tzinfo else d.astimezone()


def _abs(p):
    p = Path(p)
    return p if p.is_absolute() else Path.cwd() / p


def _is_handoffs_dir(d):
    return d.name.casefold() == "handoffs" and d.parent.name.casefold() == ".tmp"


def check_file(p, must_exist=True):
    """対象の handoff ファイルを検証して resolve 後のパスを返す。外れたら CliError(2)。"""
    path = _abs(p)
    try:
        r = path.resolve(strict=must_exist)
    except (FileNotFoundError, OSError):
        raise CliError(2, f"ファイルが無い: {p}")
    if must_exist and not r.is_file():
        raise CliError(2, f"通常のファイルではない: {p}")
    if r.suffix.casefold() != ".md" or not _is_handoffs_dir(r.parent):
        raise CliError(2, f".tmp/handoffs/ 直下の .md ではない: {p}")
    return r


def check_dir(d):
    r = _abs(d).resolve(strict=False)
    if not _is_handoffs_dir(r):
        raise CliError(2, f"--dir は .tmp/handoffs でなければならない: {d}")
    return r


def key_of(path):
    return os.path.normcase(str(path))


def ledger_path(handoffs_dir):
    return handoffs_dir.parent / "handoff-ledger.json"


def load_ledger(lp, backup=False):
    """台帳を読む。(entries, ok) を返す。壊れていれば ok=False。backup=True なら .bak-<時刻> へ移す。"""
    if not lp.exists():
        return {}, True
    try:
        data = json.loads(lp.read_text(encoding="utf-8"))
        rec = data["received"]
        if not isinstance(rec, dict) or not all(isinstance(v, dict) for v in rec.values()):
            raise ValueError
        return rec, True
    except (ValueError, KeyError, TypeError, OSError) as ex:
        if backup and isinstance(ex, OSError):  # 読めないだけで、中身は無事かもしれない。退避すると受領の記録を失う
            raise
        print(f"警告: 台帳を読めない: {lp}（{ex}）。ほかの program が開いていれば閉じる" if isinstance(ex, OSError)
              else f"警告: 台帳が壊れている: {lp}", file=sys.stderr)
        if backup:
            bak = lp.with_name(lp.name + ".bak-" + datetime.now().strftime("%Y%m%d%H%M%S%f"))
            os.replace(lp, bak)
            print(f"警告: 壊れた台帳を退避した: {bak}", file=sys.stderr)
        return {}, False


def save_ledger(lp, rec):
    lp.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".handoff-ledger-", dir=str(lp.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"received": rec}, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, lp)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


# 台帳の lock。OS の lock（Windows は msvcrt.locking、ほかは fcntl.flock）なので、持ち主が落ちれば OS が外す。
# lock の file は消さない（消すと、消えた file を持つ会話と新しい file を持つ会話が、同時に持ち主になる）。
# session_ledger.py と同じ形の写し（対象へ 1 つずつ写して使う script なので、共通の部品にしない）。

def _os_trylock(fd):
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _os_unlock(fd):
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextlib.contextmanager
def ledger_lock(lp, failed):
    """台帳を読んで書き終わるまでの lock。取れなければ CliError(8)。failed は、していない事を言う文。"""
    path = lp.with_suffix(".lock")
    deadline = time.monotonic() + LEDGER_LOCK_WAIT
    while True:
        fd = None
        try:
            fd = os.open(path, os.O_RDWR | os.O_CREAT)
            _os_trylock(fd)
            break
        except OSError:
            if fd is not None:
                os.close(fd)
        if time.monotonic() >= deadline:
            raise CliError(8, f"台帳の lock が取れないので、{failed}")
        time.sleep(0.05)
    try:
        yield
    finally:
        try:
            _os_unlock(fd)
        except OSError:
            pass  # 閉じれば外れる
        os.close(fd)


def session_id():
    """この会話の ID（Claude Code が渡す環境変数）。無い・使えない形なら None（分からない）。"""
    v = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    return v if re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", v) else None


def _add_session(entry, sid):
    """受領した会話の一覧に sid を足して返す。前の項目に一覧が無ければ、前の受領は「分からない」（None）と読む。"""
    if entry is None:
        return [sid]
    ids = entry.get("session_ids")
    if not isinstance(ids, list) or not ids:
        ids = [None]
    return ids if sid in ids else [*ids, sid]


def _received_only_by_others(entry, sid):
    """sid でない会話だけが受領したと分かる時だけ True。どちらかが分からなければ False。"""
    ids = entry.get("session_ids")
    return (sid is not None and isinstance(ids, list) and bool(ids)
            and all(isinstance(i, str) and i for i in ids) and sid not in ids)


def sha256_of(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def first_heading(path):
    lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    i = 0
    if lines and lines[0].strip() == "---":
        for j in range(1, len(lines)):
            if lines[j].strip() == "---":
                i = j + 1
                break
    for line in lines[i:]:
        if line.startswith("# "):
            return line[2:].strip()
    return None


def md_files(d):
    return sorted(p for p in d.iterdir() if p.is_file() and p.suffix.casefold() == ".md")


def frontmatter_field(path, key):
    """先頭の --- で囲んだ frontmatter（60 行まで）から key: の値を返す。無ければ None。"""
    try:
        with path.open(encoding="utf-8-sig", errors="replace") as f:
            head = [l.rstrip("\r\n") for _, l in zip(range(60), f)]
    except OSError:
        return None
    if not head or head[0].strip() != "---":
        return None
    pat = re.compile(r"^" + re.escape(key) + r":\s*(.*)$")
    for line in head[1:]:
        if line.strip() == "---":
            return None
        m = pat.match(line)
        if m:
            return _clean_value(m.group(1))
    return None


def _clean_value(v):
    """行末までの値から、囲みのバッククォート・山括弧・引用符を外す（空白を含むパスは切らない）。"""
    v = v.strip()
    while len(v) >= 2 and (v[0], v[-1]) in {("`", "`"), ("<", ">"), ('"', '"'), ("'", "'")}:
        v = v[1:-1].strip()
    return v


def cmd_receive(a):
    load_config(a)  # --dir が無ければ config の handoffs_dir、それも無ければ .tmp/handoffs
    now = parse_now(a.now)
    if a.title is not None:
        d = check_dir(a.dir)
        if not d.is_dir():
            raise CliError(4, "見出しの一致なし（ディレクトリが無い）")
        hits = [p for p in md_files(d) if first_heading(p) == a.title.strip()]
        if not hits:
            raise CliError(4, f"見出しの一致なし: {a.title}")
        if len(hits) > 1:
            print("見出しの一致が複数ある。利用者に対象を確かめる:")
            for p in hits:
                print(f"  {p.name}")
            raise CliError(5, "見出しの一致が複数")
        target, how = check_file(hits[0]), "title"
    elif a.path:
        target, how = check_file(a.path), "path"
    else:
        raise CliError(2, "receive には <path> か --title が要る")
    if frontmatter_field(target, "issue") in (None, ""):
        print("警告: frontmatter に issue: が無い（作成者は issue: <issue のパス> か issue: none を書く。"
              "remind では「issue 未記載」と出る）", file=sys.stderr)
    lp = ledger_path(target.parent)
    with ledger_lock(lp, "受領を記録していない。もう一度 receive する"):
        target = check_file(target)  # 待つ間に、別の会話が done して消えていることがある
        rec, _ = load_ledger(lp, backup=True)
        k = key_of(target)
        rec[k] = {
            "path": str(target),
            "received_at": now.isoformat(timespec="seconds"),
            "sha256": sha256_of(target),
            "mtime": target.stat().st_mtime,
            "matched_by": how,
            "session_ids": _add_session(rec.get(k), session_id()),
        }
        save_ledger(lp, rec)
    print(f"received: {target}" + ("（見出しで特定。done の前に利用者に確かめる）" if how == "title" else ""))
    return 0


def cmd_done(a):
    load_config(a)
    target = check_file(a.path, must_exist=False)
    lp = ledger_path(target.parent)
    if not lp.parent.is_dir():
        raise CliError(2, f"ファイルが無い: {a.path}")
    tracked = _git_tracked(target) if a.git_tracked else False  # git は遅いことがあるので、lock の前に済ませる
    deleted, staged = False, True
    try:
        with ledger_lock(lp, "消していない。もう一度 done する"):
            rec, _ = load_ledger(lp, backup=True)
            k = key_of(target)
            entry = rec.get(k)
            there = target.exists()
            if there:
                target = check_file(a.path)
                if not a.force:
                    if entry is None:
                        raise CliError(3, "未受領の handoff は消さない（利用者の指示がある時だけ --force）")
                    if entry.get("sha256") != sha256_of(target):
                        raise CliError(7, "受領した後に本体が変わった。自分で更新したなら receive をやり直してから done する")
                    if entry.get("matched_by") == "title" and not a.confirmed:
                        raise CliError(6, "見出しで特定して受領したもの。利用者に確かめてから --confirmed を付ける")
                target.unlink()
                deleted = True
                print(f"deleted: {target}")
            elif entry is not None:
                deleted = True  # 前の done が途中で止まっていれば、stage が残っている
            else:
                raise CliError(2, f"ファイルが無い: {a.path}")
            if entry is not None:
                del rec[k]
                save_ledger(lp, rec)
                if not there:
                    print(f"台帳から外した（本体は既に無い）: {target}")
    finally:  # 台帳を書けなくても、もう消した物は stage する
        if deleted and tracked:
            staged = _stage_deleted(target)
        elif deleted and tracked is None:
            staged = _untold(target)
    return 0 if staged else NOT_FINISHED


REF_SUFFIXES = {".md", ".json", ".yaml", ".yml", ".txt"}
REF_MAX_BYTES = 2 * 1024 * 1024  # remind ではこれより大きいファイルを読まない（sweep は全部読む）
LOCK_STALE_SECONDS = 600  # 10 分。これより古いロックは、落ちた process の残りとみなす（目安。実測で決めた値ではない）
# 参照の検査で、部分文字列による事前の絞り込みを使う名前の数の上限。多いと、名前の数だけ本文を探すより、本文を 1 回
# 語に分ける方が速い。境目は目安で、実測で決めた値ではない（どちらの道でも判定は同じ）
PREFILTER_MAX_NAMES = 32
_TOKEN = re.compile(r"[\w.\-]+")
_TOKEN_ASCII = re.compile(r"[\w.\-]+", re.ASCII)  # 日本語が直に続く「a.mdを参照」も拾う
# 作業中の印は、先頭 60 行のどこかに 2 つの語がそろうかだけで見る（書き方・順・離れ方を並べると、漏れた形の資料が消える）。
# 8 字は、語の間に入る区切りと、Markdown・HTML の書き方（\_ や &#95;）が収まる目安
_WORK_STATUS = re.compile(r"work.{0,8}?status", re.I | re.S)
_IN_PROGRESS = re.compile(r"in.{0,8}?progress", re.I | re.S)
_NOT_UTF8_TEXT = re.compile(r"[\x00-\x08\x0e-\x1f\x7f\udc80-\udcff]")  # 制御文字と、UTF-8 として読めなかったバイト
CANNOT_READ = ("work_status を読めない。開いている program を閉じるか、UTF-8 の文章として保存し直してから打ち直す。"
               "使い終わった物なら receive して done する")


class _Timeout(Exception):
    pass


CONFIG_TYPES = (  # (欄, 正しい値か, 正しい形)
    ("handoffs_dir", lambda v: isinstance(v, str) and bool(v), ".tmp/handoffs で終わるパスを、空でない文字列で書く"),
    ("git_tracked", lambda v: isinstance(v, bool), "引用符を付けずに true か false を書く"),
)


def _check_config_types(a, cfg):
    """欄の型の誤りは exit 2。remind だけは、既定の値で一覧を出せる時に、知らせて続ける
    （止めると、受領した資料が残る時に終了を止める Stop の hook が、知らせるだけに弱まる）。"""
    for key, ok, shape in CONFIG_TYPES:
        if key not in cfg or ok(cfg[key]):
            continue
        why = f"config の {key} が不正: {json.dumps(cfg[key], ensure_ascii=False)}。正しい形: {shape}"
        if a.cmd != "remind" or (key == "handoffs_dir" and cfg[key] and a.dir is None):
            raise CliError(2, why)
        print(f"警告: {why}", file=sys.stderr)
        _tell_unchecked(a, why)


def load_config(a):
    """--config を読み、未指定の引数を埋める。相対パスの基準は config が置かれた .claude/ の親。"""
    a.keep = []  # [(Path, required, 表示名)]
    a.git_tracked = False
    a.release_untracked = "delete"
    cfg = {}
    if getattr(a, "config", None):
        cp = _abs(a.config)
        try:
            cfg = json.loads(cp.read_text(encoding="utf-8"))
            if not isinstance(cfg, dict):
                raise ValueError
        except (OSError, ValueError) as ex:
            raise CliError(2, f"config を読めない: {a.config}（{ex}）")
        _check_config_types(a, cfg)
        base = cp.resolve().parent.parent
        if getattr(a, "dir", None) is None and cfg.get("handoffs_dir"):
            a.dir = str(base / cfg["handoffs_dir"])
        if getattr(a, "days", "absent") is None and isinstance(cfg.get("days"), int) and not isinstance(cfg.get("days"), bool):
            a.days = cfg["days"]
        keep = cfg.get("keep_referenced", [])
        for e in keep if isinstance(keep, list) else [None]:  # 配列でない時も、下の検査で止める
            e = {"path": e} if isinstance(e, str) else e
            if not (isinstance(e, dict) and isinstance(e.get("path"), str) and e["path"]
                    and isinstance(e.get("required", True), bool)):
                raise CliError(2, f"config の keep_referenced が不正: {json.dumps(keep, ensure_ascii=False)}。"
                                  "正しい形: 参照先のディレクトリを、文字列か、path（と required）を持つ object の配列で書く")
            a.keep.append((base / e["path"], e.get("required", True), e["path"]))
        a.git_tracked = bool(cfg.get("git_tracked", False))
        if "release_untracked" in cfg:
            v = cfg["release_untracked"]
            if not isinstance(v, str) or v not in ("archive", "delete"):
                raise CliError(2, f"config の release_untracked が archive / delete でない: {v!r}")
            a.release_untracked = v
    for k in getattr(a, "keep_referenced", None) or []:
        a.keep.append((_abs(k), True, k))
    if hasattr(a, "dir") and a.dir is None:
        a.dir = ".tmp/handoffs"
    if hasattr(a, "days") and a.days is None:
        a.days = DEFAULT_DAYS
    return cfg


def _openable(p):
    """Windows の 260 字の上限を超える所も開ける形にしたパス（開く・一覧する・種類を調べる時だけ使う）。
    240 は、file の上限 260 とディレクトリの上限 248 の手前。早めに直しても、開ける物は変わらない。"""
    if os.name != "nt" or len(str(p)) < 240 or str(p).startswith("\\\\?\\"):
        return p
    s = os.path.abspath(p)
    return Path("\\\\?\\UNC" + s[1:] if s.startswith("\\\\") else "\\\\?\\" + s)


def _plain(s):
    """_openable で付けた接頭辞を外す（同じ場所を、同じ文字列で比べるため）。"""
    return "\\" + s[7:] if s.startswith("\\\\?\\UNC\\") else s[4:] if s.startswith("\\\\?\\") else s


def _presence(p):
    """p が在れば True、無いと確かめられた時だけ False、どちらとも言えなければ None（release と sweep が使う）。

    誤りの種類では分けない。長いパスを許していない Windows では、在る物でも FileNotFoundError になるため。
    調べられない時は、一覧できる所まで上へ上がり、そこに名前が無い時だけ「無い」とする。"""
    p = Path(p)
    try:
        os.stat(_openable(p))
        return True
    except (OSError, ValueError):
        pass
    while p.parent != p:
        try:
            with os.scandir(_openable(p.parent)) as it:
                names = {os.path.normcase(e.name) for e in it}
        except (OSError, ValueError):
            p = p.parent
            continue
        return None if os.path.normcase(p.name) in names else False
    return None


def _cannot_check(p, cmd="release"):
    did = "消していない" if cmd == "release" else "退避していない"
    return CliError(2, f"{p} を確かめられない。何も{did}。読めるようにするか、切れた link を直してから {cmd} を打ち直す")


def _cannot_read_refs(bad, cmd):
    did = "消していない" if cmd == "release" else "退避していない"
    more = f"同じ物がほかに {len(bad) - 1} 件ある。" if len(bad) > 1 else ""
    return CliError(2, f"{bad[0]} を確かめられない。何も{did}。{more}読めるようにするか（権限・切れた link）、"
                       "圧縮された物・実行用の物なら、中を開いて資料の名前が無い事を確かめてから（あれば、参照先の文章の file に"
                       f"名前を写す）参照先の外へ移し、{cmd} を打ち直す。作り直せる物は消してよい。使い終わった資料は done で消せる")


def _ledger_or_stop(lp, cmd):
    """release と sweep が使う台帳の読み。受領を見落としうる時は、何も動かさずに止まる。"""
    if _presence(lp) is None:
        raise _cannot_check(lp, cmd)
    rec, ok = load_ledger(lp)
    if not ok:
        did, risk = ("片付けない", "消す") if cmd == "release" else ("退避しない", "動かす")
        raise CliError(2, f"台帳が壊れているか読めないので{did}（受領済みのものを{risk}おそれがある）")
    return rec


def _exists_or_stop(p):
    found = _presence(p)
    if found is None:
        raise _cannot_check(p)
    return found


def _walk_files(tops, failed):
    """tops の下の file を順に返す。link の先も読み、もう通った実の場所には入らない（release と sweep が使う）。
    一覧できないディレクトリと、種類を確かめられない物は failed に足す。"""
    seen, stack = set(), list(reversed(tops))
    while stack:
        d = stack.pop()
        real = os.path.normcase(_plain(os.path.realpath(_openable(d))))
        if real in seen:
            continue
        seen.add(real)
        try:
            with os.scandir(_openable(d)) as it:
                names = sorted(e.name for e in it)
        except OSError:
            failed.append(d)
            continue
        for name in names:
            p = d / name
            try:
                is_dir = stat.S_ISDIR(os.stat(_openable(p)).st_mode)
            except OSError:
                failed.append(p)
                continue
            if is_dir:
                stack.append(p)
            else:
                yield p


def _check_keep_dirs(a, strict):
    """参照先のディレクトリを確かめ、使えるものだけを返す。strict（release と sweep）なら、required の欠落で exit 2 にし、
    任意の参照先も、無いと確かめられた時だけ飛ばす。"""
    dirs = []
    for p, required, label in a.keep:
        try:
            is_dir = stat.S_ISDIR(os.stat(_openable(p)).st_mode)
        except (OSError, ValueError):
            is_dir = False
        if is_dir:
            dirs.append(p)
        elif required and strict:
            raise CliError(2, f"参照を確かめるディレクトリが無い: {label}（退避しない）")
        elif strict and _presence(p) is not False:
            raise _cannot_check(p, a.cmd)
        else:
            print(f"警告: 参照を確かめるディレクトリが無いので飛ばす: {label}", file=sys.stderr)
    return dirs


# ---- release と sweep の参照の検査（CR-255）。見つける書き方と限界の一覧は operational-knowhow.md の handoff の節にある
# 100 は、24 ビットの色の符号・HTML のタグ・行頭の日時が収まり、実際の置き場で余分に残る資料が数件で済んだ長さ
_GAP = 100  # 語と語の間と、1 つの語の切れ目に、はさまってよいバイト数（空白の続きは 1 つに縮めて数える）
_NOT_IN_TEXT = bytes(set(range(0x20)) - set(b"\0\a\b\t\n\v\f\r\x1b"))  # 文章に出ない制御文字


def _is_plain(p):
    """どの道具が本文に書いても形が変わらない字だけの名前か（空白・記号・日本語は、%20 などの別の形になる）。"""
    return re.fullmatch(r"[A-Za-z0-9_.\-]*[A-Za-z0-9][A-Za-z0-9_.\-]*", p.stem) is not None


def _keep_odd_names(paths):
    """名前に空白などがある handoff を、理由を出して除く。"""
    plain = []
    for p in paths:
        if _is_plain(p):
            plain.append(p)
        else:
            print("残す（名前に空白・記号・日本語があり、ほかの課題から参照されていない事を確かめきれない。"
                  f"使い終わったなら receive して done する）: {p.name}")
    return plain


def _starts(text, part, lo, hi):
    """lo 以上 hi 以下の、part が始まる位置。"""
    at = text.find(part, lo, hi + len(part))
    while at >= 0:
        yield at
        at = text.find(part, at + 1, hi + len(part))


def _word_ends(text, at, word):
    """at から word が、そのままか、途中の 1 か所で _GAP バイトまで切れて並ぶ時の、終わりの位置の集合。"""
    n = 0
    while n < len(word) and text[at + n:at + n + 1] == word[n:n + 1]:
        n += 1
    ends = {at + n} if n == len(word) else set()
    for i in range(1, min(n, len(word) - 1) + 1):
        ends.update(s + len(word) - i for s in _starts(text, word[i:], at + i + 1, at + i + _GAP))
    return ends


def _in_order(text, words):
    """words が、間が _GAP バイトまでで順に並ぶ所があるか。同じ所は 2 度見ない。"""
    seen, todo = set(), []  # どちらも（何番目の語か, 位置）。todo は語の終わり

    def look(k, lo, hi):
        for at in _starts(text, words[k][:1], lo, hi):
            if (k, at) not in seen:
                seen.add((k, at))
                todo.extend((k, end) for end in _word_ends(text, at, words[k]))
    for first in _starts(text, words[0][:1], 0, len(text)):
        look(0, first, first)
        while todo:
            k, end = todo.pop()
            if k + 1 == len(words):
                return True
            look(k + 1, end, end + _GAP)
    return False


def _spoken(text, words):
    """text のどこかに words が順に並ぶか。遅い _in_order は、全部の語のかけらが近くにある所だけに当てる。"""
    # 語を半分に分けると、1 か所で切れても、どちらかは切れずに残る。長い語ほど本文に少ないので、長い語から見る
    halves = sorted(({w[:len(w) // 2] or w, w[len(w) // 2:]} for w in words), key=lambda ps: -max(map(len, ps)))
    reach, done = sum(len(w) + 2 * _GAP for w in words), -1
    for at in sorted(s for p in halves[0] for s in _starts(text, p, 0, len(text))):
        if at > done:
            near, done = text[max(0, at - reach):at + 2 * reach], at + reach  # done までの始まりは、near の中で足りる
            if all(any(p in near for p in ps) for ps in halves) and _in_order(near, words):
                return True
    return False


def _named_in(data, stems):
    """data（file のバイト列）に出てくる、拡張子なしの名前の集合。"""
    text = re.sub(rb"\s{2,}", b" ", data.lower().replace(b"\0", b""))
    return {s for s in stems if s.lower().encode() in text
            or _spoken(text, [w.encode() for w in re.findall(r"[a-z0-9]+", s.lower())])}


def _png_hides_text(data):
    """PNG が、文を圧縮して持つ所を含むか（壊れていて分からない時も True）。"""
    at = 8
    while at + 8 <= len(data):
        kind, end = data[at + 4:at + 8], at + 8 + int.from_bytes(data[at:at + 4], "big")
        if kind in (b"zTXt", b"iCCP") or (kind == b"iTXt" and data[at + 8:end].partition(b"\0")[2][:1] != b"\0"):
            return True
        if kind == b"IEND":
            return False
        at = end + 4
    return True


def _looks_like(p, data):
    """text（照らせる）・image（画素の字は照らせない）・closed（中を調べられない）のどれか。"""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "closed" if _png_hides_text(data) else "image"
    if data.startswith(b"\xff\xd8\xff") or (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        return "image"
    if data.startswith((b"\xff\xfe", b"\xfe\xff")) or (p.suffix == ".pyc" and data[2:4] == b"\r\n"):
        return "text"  # UTF-16 と python の .pyc は、制御文字のバイトがあっても名前をそのまま持つ
    return "closed" if data.startswith(b"%PDF") or len(data.translate(None, _NOT_IN_TEXT)) != len(data) else "text"


def _mentioned(dirs, paths, cmd, exclude=None):
    """paths のうち、dirs の下のどれかの file に名前が出てくる物の集合。exclude（key_of の値）の file にある名前は数えない。

    中を調べられない file があれば exit 2（参照を見落として消さないため）。画像は警告だけを出す。"""
    found, bad, images = set(), [], {}
    stems = {p.stem for p in paths}
    for f in _walk_files(dirs, bad) if stems else ():
        try:
            if not stat.S_ISREG(os.stat(_openable(f)).st_mode):  # 名前付きパイプなどは、開くと待ち続ける
                raise OSError
            data = _openable(f).read_bytes()
            kind = _looks_like(f, data)
            hits = _named_in(data, stems)
        except (OSError, MemoryError):
            bad.append(f)
            continue
        if kind == "closed":
            bad.append(f)
        elif kind == "image":
            images.setdefault(f.parent, []).append(f.name)
        if hits and key_of(f.resolve()) != exclude:
            found |= hits
    if bad:
        raise _cannot_read_refs(bad, cmd)
    if images:
        print("警告: 画像に描かれた字は照らしていない（参照があっても見つけられない）: "
              + " / ".join(f"{d}: {'、'.join(names)}" for d, names in images.items()), file=sys.stderr)
    return {p for p in paths if p.stem in found}


def _names_of(paths):
    """handoff の file 名と拡張子なしの名前（小文字）の集合。"""
    out = set()
    for p in paths:
        out.add(p.name.casefold())
        out.add(p.stem.casefold())
    return out


def _referenced_tokens(dirs, max_bytes=None, deadline=None, names=None):
    """参照先の本文から、handoff 名の形の語を集める（小文字、末尾の . を除く）。remind だけが使い、読めない物は飛ばす。

    names（handoff 名の集合）を渡すと、そのどれも部分文字列として含まない file は語に分けずに飛ばし、
    返す語も names に入るものだけにする（大きな repo で remind が時間切れになるのを避ける。1.6.0）。
    語は本文の部分文字列なので、部分文字列に無い名前が語として一致することはなく、判定は変わらない。"""
    tokens = set()
    wanted = {n.casefold() for n in names} if names is not None else None
    if wanted is not None and not wanted:
        return tokens
    # 部分文字列での事前の絞り込みは名前が少ない時だけ行う（名前が多いと、語に分ける方が速い）
    search = None
    if wanted is not None:
        search = sorted({n for n in wanted if not (n.endswith(".md") and n[:-3] in wanted)})
        if len(search) > PREFILTER_MAX_NAMES:
            search = None
    for p in (Path(root) / name for d in dirs for root, _, files in os.walk(d) for name in files):
        if deadline is not None and time.monotonic() >= deadline:
            raise _Timeout()
        if p.suffix.casefold() not in REF_SUFFIXES:
            continue
        try:
            if max_bytes is not None and p.stat().st_size > max_bytes:
                print(f"警告: 大きいので参照の検査で読まない: {p}", file=sys.stderr)
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if search is not None:
            low = text.casefold()
            if not any(n in low for n in search):
                continue
        for pat in (_TOKEN, _TOKEN_ASCII):
            for t in pat.findall(text):
                t = t.rstrip(".").casefold()
                if wanted is None or t in wanted:
                    tokens.add(t)
    return tokens


def _is_referenced(p, tokens):
    return p.name.casefold() in tokens or p.stem.casefold() in tokens


def _in_progress(p, unreadable=False):
    """先頭 60 行に work_status と in_progress があれば True。開けないか UTF-8 の文章でなければ unreadable の値を返す。"""
    try:
        with p.open(encoding="utf-8-sig", errors="surrogateescape") as f:
            head = unicodedata.normalize("NFKC", "".join(itertools.islice(f, 60)))  # 全角の英数字をそろえる
    except OSError:
        return unreadable
    if _WORK_STATUS.search(head) and _IN_PROGRESS.search(head):
        return True
    return unreadable if _NOT_UTF8_TEXT.search(head) else False


def _old_unreceived(d, rec, now, days, tokens=None):
    limit = now - timedelta(days=days)
    out = []
    for p in md_files(d):
        if key_of(p.resolve()) in rec:
            continue
        mt = datetime.fromtimestamp(p.stat().st_mtime, tz=now.tzinfo)
        if mt >= limit:
            continue
        if tokens is not None and _is_referenced(p, tokens):
            continue
        if _in_progress(p):
            continue
        out.append(p)
    return out


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def _is_linked_worktree(cwd):
    """git の worktree（main 以外）の中なら True。git の外・git が無い時は False（main として扱う）。"""
    try:
        p = _git(cwd, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    except OSError:
        return False
    if p.returncode != 0:
        return False
    lines = [l for l in p.stdout.splitlines() if l.strip()]
    if len(lines) != 2:
        return False
    a, b = (os.path.normcase(str(Path(x).resolve())) for x in lines)
    return a != b


def _git_tracked(path):
    try:
        p = _git(path.parent, "ls-files", "--error-unmatch", "--", path.name)
    except OSError:
        return None
    if p.returncode == 0:
        return True
    if p.returncode == 1:  # repo の中だが追跡されていない
        return False
    return None  # git repo ではない等


def _git_command(p, *args):
    """利用者が打つ命令。Git Bash と PowerShell のどちらに貼っても、どのディレクトリからでも動く形にする
    （パスに曲がった引用符か、' と $ かバッククォートの両方がある時だけは、手で直す）。"""
    quoted = [f'"{x}"' if "'" in x else f"'{x}'" for x in (p.parent.as_posix(), p.name)]
    return f"git -C {quoted[0]} {' '.join(args)} -- {quoted[1]}"


def _untold(p, new=None):
    """git_tracked: true なのに、追跡中かを git が答えなかった p（new は移した先）の警告を出し、False を返す。"""
    todo = [_git_command(p, "rm", "--cached")] + ([_git_command(new, "add", "-f")] if new else [])
    print(f"警告: git を呼べないので stage しない: {p}\n  git が使えるようにしてから、追跡中だったなら次を打つ:\n  "
          + "\n  ".join(todo), file=sys.stderr)
    return False


def _stage_deleted(p):
    """消した p を、削除として stage する。できなければ、理由と次にする事を出して False を返す。"""
    try:
        r = _git(p.parent, "rm", "--cached", "-q", "--", p.name)
        why = r.stderr.strip() if r.returncode else None
    except OSError as ex:
        why = ex
    if why is None:
        print(f"staged: {p}")
        return True
    print(f"警告: git で stage できなかった: {p}: {why}\n  file はもう無い。原因を直してから、次を打つ: {_git_command(p, 'rm', '--cached')}",
          file=sys.stderr)
    return False


def _stage_move(old, new):
    """移した物を rename として stage する。できなければ、移動は取り消さず、理由と次にする事を出して False を返す。"""
    todo = f"\n  file はもう移した。原因を直してから、次の 2 つを打つ:\n  {_git_command(old, 'rm', '--cached')}\n  {_git_command(new, 'add', '-f')}"
    try:
        r1 = _git(old.parent, "rm", "--cached", "-q", "--", old.name)
        r2 = _git(new.parent, "add", "-f", "--", new.name)
    except OSError as ex:
        print(f"警告: git で stage できなかった: {ex}{todo}", file=sys.stderr)
        return False
    if r1.returncode or r2.returncode:
        try:  # 片方だけ index に残らないよう戻す
            _git(old.parent, "reset", "-q", "--", old.name)
            _git(new.parent, "reset", "-q", "--", new.name)
        except OSError:
            pass
        print(f"警告: git で stage できなかった（index は戻した）: {(r1.stderr + r2.stderr).strip()}{todo}", file=sys.stderr)
        return False
    print(f"staged: {old}")
    print(f"staged: {new}")
    return True


def _q(s):
    s = str(s)
    return f'"{s}"' if any(c in s for c in " \t\"'") else s


def _sweep_cmd(a, days_given):
    parts = ["sweep"]
    if getattr(a, "config", None):
        parts += ["--config", _q(a.config)]
    for k in a.keep_referenced or []:
        parts += ["--keep-referenced", _q(k)]
    if days_given:
        parts += ["--days", str(a.days)]
    parts.append("--apply")
    return " ".join(parts)


def _remind_since(a, d, since_s):
    """--received-since: その時刻以降に受領し、まだ done していないものだけを出す（Stop hook 用）。
    別の会話だけが受領したと分かるものは外す。"""
    try:
        since = parse_now(since_s)
    except CliError as e:
        print(str(e), file=sys.stderr)
        return 2
    rec, _ = load_ledger(ledger_path(d))
    sid = session_id()
    for e in rec.values():
        p = Path(e.get("path", ""))
        if not p.is_file() or _received_only_by_others(e, sid):
            continue
        try:
            ra = datetime.fromisoformat(e["received_at"])
        except (KeyError, ValueError, TypeError):
            continue
        if ra.tzinfo is None:
            ra = ra.astimezone()
        if ra < since:
            continue
        print(f"[handoff] この session で受領して done していない: {p.name}（使い終わったなら done {p}、"
              "続くなら issue の次の一手に書いてから done する）")
    return 0


def _tell_unchecked(a, why):
    """確かめられない事を標準出力にも 1 行出す（SessionStart の hook の標準エラーは Claude に届かない）。
    --received-since の標準出力は、Stop の hook が「残っている handoff」と読むので、出さない。"""
    if not a.received_since:
        print(f"[handoff] 確かめられなかった: {why}")


def cmd_remind(a):
    started = time.monotonic()
    days_given = a.days is not None and not getattr(a, "config", None) and a.days != DEFAULT_DAYS
    if getattr(a, "config", None) and a.days is not None:
        days_given = True
    if a.only_main_worktree and _is_linked_worktree(Path.cwd()):
        return 0
    try:
        load_config(a)
    except CliError as e:
        print(f"警告: {e}", file=sys.stderr)
        _tell_unchecked(a, e)
        return 0
    except Exception as ex:  # 値の型が違う時など
        if a.received_since:
            raise
        print(f"警告: 設定を読む途中で落ちた: {ex}", file=sys.stderr)
        _tell_unchecked(a, f"設定を読む途中で落ちた（{type(ex).__name__}）")
        return 0
    now = parse_now(a.now)
    try:
        d = check_dir(a.dir)
    except CliError as e:
        print(str(e), file=sys.stderr)
        _tell_unchecked(a, e)
        return 2
    if not d.is_dir():
        return 0
    if a.received_since:
        return _remind_since(a, d, a.received_since)
    try:
        rec, ok = load_ledger(ledger_path(d))
        lines = []
        if not ok:
            _tell_unchecked(a, "受領の台帳を読めない（受領済みで残る物は、ここに出ない）")
        for e in rec.values():
            p = Path(e.get("path", ""))
            if not p.is_file():
                continue
            try:
                ra = datetime.fromisoformat(e["received_at"])
            except (KeyError, ValueError, TypeError):
                continue
            if ra.tzinfo is None:
                ra = ra.astimezone()
            hours = (now - ra).total_seconds() / 3600
            note = "・中断の疑い（作業が終わっていれば done で消す）" if hours > a.hours else ""
            if frontmatter_field(p, "issue") in (None, ""):
                note += "・issue 未記載"
            lines.append(f"[handoff] 受領済みで残っている: {p.name}（受領 {hours:.1f} 時間前{note}）")
        tokens = None
        timed_out = False
        dirs = _check_keep_dirs(a, strict=False)
        # 参照の検査は、退避の候補（未受領で古いもの）がある時だけ、その名前に絞って行う（1.6.0）
        pre = [p for p in _old_unreceived(d, rec, now, a.days) if _is_plain(p)] if dirs else []
        if dirs and pre:
            try:
                tokens = _referenced_tokens(dirs, max_bytes=REF_MAX_BYTES,
                                            deadline=started + a.ref_timeout, names=_names_of(pre))
            except _Timeout:
                timed_out = True
        cmd = _sweep_cmd(a, days_given)
        if timed_out:
            lines.append(f"[handoff] 参照の検査が時間内に終わらなかった。{cmd.replace(' --apply', '')} で一覧を確かめてから --apply する")
        else:
            left = _old_unreceived(d, rec, now, a.days, tokens)
            old, odd = [p for p in left if _is_plain(p)], [p for p in left if not _is_plain(p)]
            if odd:
                lines.append(f"[handoff] 未受領で {a.days} 日を超え、名前に空白・記号・日本語があるので sweep では動かないもの: "
                             f"{len(odd)} 件（{', '.join(p.name for p in odd[:REMIND_LIMIT])}"
                             f"{' ほか' if len(odd) > REMIND_LIMIT else ''}）。使い終わったなら receive して done する")
            if old:
                names = ", ".join(p.name for p in old[:REMIND_LIMIT])
                more = " ほか" if len(old) > REMIND_LIMIT else ""
                lines.append(f"[handoff] 未受領で {a.days} 日を超えたもの: {len(old)} 件（{names}{more}）。"
                             f"本文は読まない。確認なしで {cmd} を実行して .tmp/archive/handoffs/ へ退避する"
                             f"（archive から戻せる。exit 2 なら退避せず報告し、8 と 9 なら出た文のとおりに直す。staged: が出たらそのパスだけを commit・push する）")
        for l in lines:
            print(l)
    except Exception as ex:  # 通知は失敗しても session を止めない
        print(f"警告: remind に失敗: {ex}", file=sys.stderr)
        _tell_unchecked(a, type(ex).__name__)
    return 0


def _rename(src, dest):
    """改名で移す（写しを作らない）。src が本当に無くなっていれば False。移す先の側の理由（長すぎるパスなど）なら誤りを上げる。"""
    try:
        os.rename(src, dest)
        return True
    except FileNotFoundError:
        if _presence(src) is not False:
            raise
        return False


def _unique_dest(dest_dir, name):
    dest = dest_dir / name
    stem, suf = Path(name).stem, Path(name).suffix
    n = 1
    while dest.exists():
        dest = dest_dir / f"{stem}-{n}{suf}"
        n += 1
    return dest


def _acquire_lock(lock):
    lock.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return
        except FileExistsError:
            try:
                age = time.time() - lock.stat().st_mtime
            except OSError:
                continue
            if age > LOCK_STALE_SECONDS:
                print(f"警告: 古いロックを外した: {lock}", file=sys.stderr)
                try:
                    lock.unlink()
                except OSError:
                    pass
                continue
            raise CliError(2, f"別の sweep が実行中（ロック: {lock}）。終わってからやり直す")
    raise CliError(2, f"ロックを取れない: {lock}")


def _sweep_candidates(d, rec, now, days, dirs):
    """未受領で古いものから、名前に空白などがあるもの・参照されているもの・作業中のものを除く。
    参照は候補の名前に絞って調べる。中を調べられない参照先があれば exit 2。"""
    pre = []
    for p in _keep_odd_names(_old_unreceived(d, rec, now, days)):
        if _in_progress(p, unreadable=None) is None:
            print(f"残す（{CANNOT_READ}）: {p.name}")
        else:
            pre.append(p)
    found = _mentioned(dirs, pre, "sweep")
    return [p for p in pre if p not in found]


def cmd_sweep(a):
    load_config(a)
    now = parse_now(a.now)
    d = check_dir(a.dir)
    if not d.is_dir():
        return 0
    dirs = _check_keep_dirs(a, strict=True)
    if not a.apply:
        rec, _ = load_ledger(ledger_path(d))
        old = _sweep_candidates(d, rec, now, a.days, dirs)
        print(f"退避の候補（未受領で {a.days} 日超）: {len(old)} 件")
        for p in old:
            print(f"  {p.name}")
        return 0
    lock = d.parent / "handoff-sweep.lock"
    _acquire_lock(lock)
    lp, moved, staged = ledger_path(d), [], []
    try:
        old = _sweep_candidates(d, _ledger_or_stop(lp, "sweep"), now, a.days, dirs)
        arch = d.parent / "archive" / "handoffs"
        arch.mkdir(parents=True, exist_ok=True)
        todo = [(p, _git_tracked(p) if a.git_tracked else False) for p in old]  # git は遅いことがあるので、lock の前に済ませる
        try:
            # 参照を調べる間に受領された物や書き換わった物を動かさないよう、台帳の lock の中で見直してから動かす
            with ledger_lock(lp, "退避していない。もう一度 sweep する") if todo else contextlib.nullcontext():
                still = _old_unreceived(d, _ledger_or_stop(lp, "sweep"), now, a.days)
                for p, tracked in todo:
                    dest = _unique_dest(arch, p.name)
                    if p.exists() and (p not in still or _in_progress(p, unreadable=True)):
                        print(f"残す（確かめている間に、受領されたか、書き換えられたか、読めなくなった）: {p.name}")
                    elif _rename(p, dest):
                        print(f"moved: {p} -> {dest}")
                        moved.append((p, dest, tracked))
                    else:
                        print(f"警告: もう無いので飛ばす: {p}", file=sys.stderr)
        finally:  # 途中で失敗しても、もう移した物は stage する
            for p, dest, tracked in moved:
                if tracked is None:
                    staged.append(_untold(p, dest))
                elif tracked:
                    staged.append(_stage_move(p, dest))
    finally:
        try:
            lock.unlink()
        except OSError:
            pass
    return 0 if all(staged) else NOT_FINISHED


DEFAULT_HANDOFF_FIELDS = [r"最新\s*handoff[^:：\n]*[:：]\s*(.+)$", r"^latest_handoff:\s*(.+)$"]


SOURCE_SHAPE = ("正しい形: type は md_dirs か json_findings。md_dirs には root（文字列）と active・closed（空でない文字列の配列）を書き、"
                "merged_dir を書く時は空でない文字列にする")


def _bad_source_field(s):
    """source の誤っている欄を「.名前」で返す。object でなければ空文字、誤りが無ければ None。"""
    def names(v):
        return isinstance(v, list) and all(isinstance(x, str) and x for x in v)
    if not isinstance(s, dict):
        return ""
    if s.get("type") not in ("md_dirs", "json_findings"):
        return ".type"
    if s["type"] == "md_dirs":
        if not isinstance(s.get("root"), str):
            return ".root"
        for k in ("active", "closed"):
            if not names(s.get(k)):
                return "." + k
        if "merged_dir" in s and not names([s["merged_dir"]]):
            return ".merged_dir"
    return None


def _load_sources(base):
    """.claude/issue-tracker.json の md_dirs の source の一覧。file が無い時だけ None。誤りは exit 2（active を見落とすと消す側に倒れる）。"""
    tracker = base / ".claude" / "issue-tracker.json"
    if not _exists_or_stop(tracker):
        return None
    try:
        t = json.loads(tracker.read_text(encoding="utf-8-sig"))
        if not isinstance(t, dict):
            raise ValueError("object でない")
    except (OSError, ValueError) as ex:
        raise CliError(2, f"issue-tracker.json を読めない: {tracker}（{ex}）")
    sources = t.get("sources")
    if not isinstance(sources, list) or not sources:
        raise CliError(2, f"issue-tracker.json の sources が不正: {tracker}。"
                          "正しい形: sources は、source の object を 1 つ以上並べた配列で書く")
    for i, s in enumerate(sources):
        bad = _bad_source_field(s)
        if bad is not None:
            raise CliError(2, f"issue-tracker.json の sources[{i}]{bad} が不正: {tracker}。{SOURCE_SHAPE}")
    return [s for s in sources if s["type"] == "md_dirs"]


def _issue_state(path, base, sources):
    """path の状態を、それを含むいちばん深い状態ディレクトリで決める。(状態, そのディレクトリ, closed の名前) を返す。
    状態は closed / active / None（どれにも含まれない）/ unknown（有無を確かめられない状態ディレクトリがある）。
    同じディレクトリが両方に書かれていれば active。root 自身か root の外に解ける closed と merged_dir は数えない。"""
    best, closed_names = (None, None), []
    for s in sources:
        root = (base / s["root"]).resolve()
        closed = s["closed"] + ([s["merged_dir"]] if "merged_dir" in s else [])
        closed_names += [n for n in closed if n not in closed_names]
        for state, names in (("active", s["active"]), ("closed", closed)):
            for n in names:
                if _presence(root / n) is None:
                    return "unknown", root / n, closed_names
                d = (root / n).resolve()
                if state == "closed" and (key_of(d) == key_of(root) or not _is_under(d, root)):
                    continue
                if not _is_under(path, d):
                    continue
                deeper = best[1] is None or len(d.parts) > len(best[1].parts)
                if deeper or (len(d.parts) == len(best[1].parts) and state == "active"):
                    best = (state, d)
    return (*best, closed_names)


def _closed_dirs_for(issue, base, cfg):
    """issue が closed（close・取り下げ・統合）の状態になければ exit 2。(source の一覧, 状態ディレクトリ) を返す。
    名前の正本は .claude/issue-tracker.json で、状態ディレクトリの下のサブフォルダにある issue も扱う。
    issue-tracker.json が無い repo だけ config の release.closed_dirs（親ディレクトリ名）を使い、(None, None) を返す。"""
    sources = _load_sources(base)
    if sources is not None:
        state, d, names = _issue_state(issue, base, sources)
        if state == "unknown":
            raise _cannot_check(d)
        if state != "closed":
            raise CliError(2, f"issue が closed の状態ディレクトリ（{', '.join(names) or 'なし'}）に無い: {issue}"
                              f"（{'active の ' + str(d) + ' にある' if d else 'どの状態ディレクトリの下にも無い'}）。"
                              "close・取り下げ・統合の後に実行する")
        return sources, d
    rel_cfg = cfg.get("release") if isinstance(cfg.get("release"), dict) else {}
    names = rel_cfg.get("closed_dirs")
    if not (isinstance(names, list) and names and all(isinstance(x, str) for x in names)):
        raise CliError(2, "closed の名前が分からない（.claude/issue-tracker.json も config の release.closed_dirs も使えない）。"
                          "正しい形: 閉じた状態のディレクトリ名を、空でない文字列の配列で書く")
    if issue.parent.name not in names:
        raise CliError(2, f"issue の親ディレクトリ（{issue.parent.name}）が release.closed_dirs（{', '.join(names)}）に無い: {issue}。"
                          "状態ディレクトリの下にサブフォルダを作る repo は、.claude/issue-tracker.json に source を書く")
    return None, None


def _same_name_elsewhere(issue, base, sources):
    """issue と同じ名前の別の file を、全部の source の root の下で探す。(見つけたパス, 確かめられなかったパス) を返す。"""
    failed, tops = [], []
    for s in sources:
        root = (base / s["root"]).resolve()
        found = _presence(root)
        if found is None:
            failed.append(root)
        elif found:
            tops.append(root)
    for p in _walk_files(tops, failed):
        if os.path.normcase(p.name) == os.path.normcase(issue.name) and key_of(p.resolve()) != key_of(issue):
            return p, None
    return None, failed[0] if failed else None


def _why_not_ours(v, issue, base, sources, state_dir, same_name):
    """handoff の issue: の値 v が、この issue を指すなら空文字、指すとは言い切れなければ残す理由を返す。結び付かなければ None。"""
    if not v or v.casefold() == "none":
        return None
    target = _resolve_under(base, v)
    if key_of(target) == key_of(issue):
        return ""
    if Path(v.replace("\\", "/")).name != issue.name:
        return None
    # ここからは file 名だけの一致。状態を移した issue の、移す前のパスと言える時だけ片付ける
    unsure = "同じ名前の別の file が無い事を確かめられない: "
    found = _presence(target)
    if found:
        return f"issue: が別の課題を指す: {target}"
    if found is None:
        return unsure + str(target)
    if sources is None:
        return f"issue-tracker.json が無いので、同じ名前の別の課題と見分けられない: {v}"
    if v != issue.name:
        _, d, _ = _issue_state(target, base, sources)
        if d is None or [os.path.normcase(x) for x in target.parts[len(d.parts):]] != \
                [os.path.normcase(x) for x in issue.parts[len(state_dir.parts):]]:
            return f"issue: が、この課題の移る前のパスの形でない: {v}"
    other, failed = same_name()
    if other:
        return f"同じ名前の別の file がある: {other}"
    return unsure + str(failed) if failed else ""


def _field_patterns(cfg):
    rel_cfg = cfg.get("release") if isinstance(cfg.get("release"), dict) else {}
    pats = rel_cfg.get("handoff_field_regex") or DEFAULT_HANDOFF_FIELDS
    out = []
    for p in pats:
        try:
            out.append(re.compile(p, re.M | re.I))
        except (re.error, TypeError) as ex:
            raise CliError(2, f"release.handoff_field_regex が不正: {p}（{ex}）")
    return out


def _resolve_under(base, value, handoffs_dir=None):
    """handoff 欄の値をパスにする。区切りの無い file 名だけの値は handoffs_dir を基準にする。"""
    v = value.replace("\\", "/") if os.sep == "/" else value
    p = Path(v)
    if not p.is_absolute() and handoffs_dir is not None and "/" not in value and "\\" not in value:
        return (handoffs_dir / p).resolve(strict=False)
    return (p if p.is_absolute() else base / p).resolve(strict=False)


CONFIG_REL = Path(".claude") / "handoff-lifecycle.json"


def _git_toplevel(start):
    """start が属する git の作業ツリーの root。git が無い・git の外・出力が空なら None。"""
    try:
        p = _git(start, "rev-parse", "--show-toplevel")
    except OSError:
        return None
    if p.returncode != 0 or not p.stdout.strip():
        return None
    return Path(p.stdout.strip())


def _config_candidates(start, toplevel):
    """自動で探す config の候補。作業ツリーの中ならその root だけ、git の外なら start だけ（親へ辿らない）。"""
    return [(toplevel if toplevel is not None else start) / CONFIG_REL]


def _discover_config(start):
    """--config が無い release のために repo の config を探す。(見つけたパス または None, 候補) を返す。"""
    cands = _config_candidates(start, _git_toplevel(start))
    for c in cands:
        try:  # link のループ・権限の誤り（PermissionError）・3.12 までの resolve の RuntimeError は見つからない扱い
            if c.is_file():
                return c.resolve(), cands
        except (OSError, RuntimeError):
            continue
    return None, cands


def _safe_resolve(p):
    """resolve する。link のループなどで解けなければ絶対パスのまま返す（表示と、作業ツリーの dir の正規化に使う）。"""
    try:
        return p.resolve(strict=False)
    except (OSError, RuntimeError):
        return Path(os.path.abspath(p))


def _is_under(child, base):
    """child が base と同じか配下なら True（どちらも resolve 済み。大文字・小文字と区切りは normcase でそろえる）。"""
    c, b = os.path.normcase(str(child)), os.path.normcase(str(base))
    return c == b or c.startswith(b if b.endswith(os.sep) else b + os.sep)


def cmd_release(a):
    a.config_discovered = False
    if not getattr(a, "config", None):
        found, cands = _discover_config(Path.cwd())
        if found is None:
            raise CliError(2, "release は config が要る: --config で渡すか、repo の .claude/handoff-lifecycle.json を置く"
                              "（参照中の handoff を消さないため。見た所: "
                              + ", ".join(str(_safe_resolve(c)) for c in cands) + "）")
        worktree = _safe_resolve(cands[0].parent.parent)  # 候補を見つけた dir（作業ツリーの root か cwd）
        # 相対パスの基準（解いた先の .claude/ の親にあたる dir）が作業ツリーの root と同じであることを確かめる
        # （root より下でも、keep_referenced と issue の相対パスが別の dir で解かれて参照の検査が空振りする）
        if os.path.normcase(str(found.parent.parent)) != os.path.normcase(str(worktree)):
            raise CliError(2, f"自動で見つけた config の link の先の相対パスの基準 {found.parent.parent} が作業ツリーの root と違う"
                              f"（作業ツリーの外か、root より下）:"
                              f" {found}（作業ツリー: {worktree}）")
        a.config = str(found)
        a.config_discovered = True
        print(f"config を自動で読んだ: {found}", file=sys.stderr)
    cfg = load_config(a)
    base = _abs(a.config).resolve().parent.parent
    d = check_dir(a.dir)
    if a.config_discovered and not _is_under(d.resolve(), worktree):
        raise CliError(2, f"handoffs_dir が repo の外（作業ツリーの外）を指している（自動で読んだ config の時は作業ツリーの中だけを"
                          f"片付ける）: {d}（作業ツリー: {worktree}）")
    ip = _abs(a.issue)
    if not ip.is_absolute() or not ip.exists():
        ip = base / a.issue
    try:
        issue = ip.resolve(strict=True)
    except (FileNotFoundError, OSError):
        raise CliError(2, f"issue のファイルが無い: {a.issue}")
    if not issue.is_file():
        raise CliError(2, f"issue が通常のファイルではない: {a.issue}")
    sources, state_dir = _closed_dirs_for(issue, base, cfg)
    try:
        shown = issue.relative_to(base).as_posix()
    except ValueError:
        shown = str(issue)
    next_step = f"。この課題の物なら、資料の issue: に {shown} を書いて release を打ち直す"
    text = issue.read_text(encoding="utf-8-sig", errors="replace")
    found = []  # (表示用の値, resolve したパス)
    for pat in _field_patterns(cfg):
        for m in pat.finditer(text):
            v = _clean_value(m.group(1) if m.groups() else m.group(0))
            if v:
                found.append((v, _resolve_under(base, v, d)))
    # 片付けてよいかは、handoff 自身の issue: だけで決める。issue の handoff 欄は、残した物を知らせるためだけに読む
    kept_why = {}  # handoff -> 残す理由（空文字なら片付けてよい）
    # 置き場の探しは、file 名だけで結び付く handoff が出た時に、1 回だけ行う
    same_name = functools.lru_cache(maxsize=None)(lambda: _same_name_elsewhere(issue, base, sources))
    if d.is_dir():
        for p in md_files(d):
            value = frontmatter_field(p, "issue")
            why = _why_not_ours(value, issue, base, sources, state_dir, same_name)
            if value is None and _in_progress(p, unreadable=None) is None:  # この課題の物かが分からない
                why = CANNOT_READ
            if why is not None:
                kept_why[key_of(p.resolve())] = why
                found.append((str(p), p.resolve()))
    cands, seen = [], set()
    dkey = key_of(d.resolve())
    for v, p in found:
        k = key_of(p)
        if k in seen:
            continue
        seen.add(k)
        if key_of(p.parent) != dkey or p.suffix.casefold() != ".md":
            print(f"対象外（この repo の {d} 直下に無い。別 repo など）: {v}")
            continue
        if not p.is_file():
            print(f"対象外（もう無い）: {v}")
            continue
        why = kept_why.get(k)
        if why is None:
            why = ("課題の handoff 欄にあるが、資料の issue: がこの課題を指していない: "
                   + (frontmatter_field(p, "issue") or "無いか読めない"))
        if why:
            print(f"残す（{why}{next_step}）: {p.name}")
            continue
        cands.append(p)
    if not cands:
        print(f"片付ける handoff は無い: {issue}")
        return 0
    sure = _keep_odd_names(cands)
    if not sure:
        return 0
    found = _mentioned(_check_keep_dirs(a, strict=True), sure, "release", exclude=key_of(issue))
    todo = []
    for p in sure:
        if p in found:
            print(f"残す（別の active な issue から参照されている）: {p.name}")
        else:
            todo.append((p, _git_tracked(p) if a.git_tracked else False))  # git は遅いことがあるので、lock の前に済ませる
    if todo:
        def ours(p):
            return _why_not_ours(frontmatter_field(p, "issue"), issue, base, sources, state_dir, same_name) == ""
        return _release_files(a, d, issue, todo, next_step, ours)
    return 0


def _release_files(a, d, issue, todo, next_step, ours):
    """todo の (handoff, 追跡中か) を片付ける。参照を調べる間に受領された物や書き換わった物を消さないよう、台帳の lock の中で見直してから消す。終了コードを返す。"""
    lp, deleted, staged, untold = ledger_path(d), [], [], []
    archive = a.release_untracked == "archive"
    lock = contextlib.nullcontext() if a.dry_run else ledger_lock(lp, "消していない。もう一度 release する")
    try:
        with lock:
            rec = _ledger_or_stop(lp, "release")
            there = _presence(issue)
            if there is None:
                raise _cannot_check(issue)
            if not there:
                raise CliError(2, f"確かめている間に、課題の file が動いた: {issue}。何も消していない。課題の今の場所を確かめる")
            for p, tracked in todo:
                gone = f"対象外（もう無い）: {p.name}"
                if _presence(p) is False:
                    print(gone)
                    continue
                working = _in_progress(p, unreadable=None)
                if working is None:
                    print(f"残す（{CANNOT_READ}{next_step}）: {p.name}")
                    continue
                if working:
                    print(f"残す（work_status: in_progress）: {p.name}")
                    continue
                if not ours(p):
                    print(f"残す（確かめている間に、資料の issue: が変わったか読めなくなった{next_step}）: {p.name}")
                    continue
                if key_of(p) in rec:
                    print(f"残す（受領済みで done していない。使い終わったなら done {p} を実行する）: {p.name}")
                    continue
                move = archive and not tracked
                if a.dry_run:
                    print(f"{'移す' if move else '消す'}予定: {p}")
                    continue
                if move:
                    released_dir = d.parent / "archive" / "handoffs" / "released"
                    released_dir.mkdir(parents=True, exist_ok=True)
                    dest = _unique_dest(released_dir, p.name)
                    if not _rename(p, dest):
                        print(gone)
                        continue
                    print(f"released: {p} -> {dest}")
                    untold += [p] if tracked is None else []
                    continue
                try:
                    p.unlink()
                except FileNotFoundError:
                    print(gone)
                    continue
                if tracked:
                    deleted.append(p)
                    print(f"released: {p}（削除。commit 前なら git restore --staged --worktree で戻せる）")
                else:
                    print(f"released: {p}（削除）")
                    untold += [p] if tracked is None else []
    finally:  # 途中で失敗しても、もう消した物は stage する
        for p in deleted:
            staged.append(_stage_deleted(p))
        for p in untold:
            _untold(p)
    return 0 if all(staged) and not untold else NOT_FINISHED


def build_parser():
    ap = argparse.ArgumentParser(description="handoff の受領・削除・通知")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("receive")
    r.add_argument("path", nargs="?")
    r.add_argument("--title")
    r.add_argument("--dir", default=None)
    r.add_argument("--now")
    r.add_argument("--config")
    dn = sub.add_parser("done")
    dn.add_argument("path")
    dn.add_argument("--force", action="store_true")
    dn.add_argument("--confirmed", action="store_true")
    dn.add_argument("--config")
    rm = sub.add_parser("remind")
    rm.add_argument("--dir", default=None)
    rm.add_argument("--hours", type=float, default=4)
    rm.add_argument("--days", type=int, default=None)
    rm.add_argument("--now")
    rm.add_argument("--config")
    rm.add_argument("--keep-referenced", action="append")
    rm.add_argument("--only-main-worktree", action="store_true")
    rm.add_argument("--ref-timeout", type=float, default=10.0, help=argparse.SUPPRESS)
    rm.add_argument("--received-since")
    sw = sub.add_parser("sweep")
    sw.add_argument("--dir", default=None)
    sw.add_argument("--days", type=int, default=None)
    sw.add_argument("--now")
    sw.add_argument("--apply", action="store_true")
    sw.add_argument("--config")
    sw.add_argument("--keep-referenced", action="append")
    rl = sub.add_parser("release")
    rl.add_argument("--issue", required=True)
    rl.add_argument("--dir", default=None)
    rl.add_argument("--config")
    rl.add_argument("--keep-referenced", action="append")
    rl.add_argument("--dry-run", action="store_true")
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    fn = {"receive": cmd_receive, "done": cmd_done, "remind": cmd_remind, "sweep": cmd_sweep,
          "release": cmd_release}[a.cmd]
    try:
        return fn(a)
    except CliError as e:
        print(str(e), file=sys.stderr)
        return e.code
    except OSError as ex:
        if a.cmd == "remind":  # Stop の hook が読むので、終わり方を変えない
            raise
        print(f"途中で止まった: {ex}。上に出た行の物は済み、残りは変えていない。ほかの program がその file を開いていれば閉じ、"
              f"読み書きの権限、パスの長さ、移す先（.tmp/archive）が同じ drive にある事を確かめてから、{a.cmd} を打ち直す", file=sys.stderr)
        return NOT_FINISHED


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
