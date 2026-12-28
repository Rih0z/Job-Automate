#!/usr/bin/env python3
"""file_issue.py — 課題の起票・順位の変更と、長期計画・順位の写しの更新を 1 回で行う（CR-190。このリポジトリ専用）。

使い方:
  file_issue.py add  <entry.json> [--rank N] [--dry-run] [--root DIR]
  file_issue.py move <CR-xx> [--rank N] [--dry-run] [--root DIR]
  file_issue.py check [--staged] [--strict] [--root DIR]

直すもの: .claude/skills/_shared/compliance-status.json（台帳）・docs/pages/roadmap.json（順位表とタブ）。
          HTML は、出力に出る build_portal.py の命令で作り直す。
置き場: 課題は台帳だけに置く（CR-77）。issue/ の直下に README.md（この綴りだけ）のほかの .md があれば、add と move は何も書かずに
        止まり、check は P2 を出す。見るのは直下の名前だけで、中身・下のディレクトリの中・.md で終わらない名前は見ない。
順位の既定: 順位表の先頭から、利用者の依頼の課題（requests が空でない CR）が続く間の直後。
          add で requests が空の時は --rank が必須。move は既定の位置より上にあれば何も変えない。
番号: 作業ツリーの台帳と、git の履歴（全部の branch。取得していない物は見えない）の台帳にある CR の番号の、大きい方の次。
      消した課題の番号も使い回さない（CR-57）。履歴を読むのに 20 秒ほど掛かる。
      限界: 別の作業ツリーで同時に起票した番号とは重なりうる（台帳の同じ所がぶつかるので、合流の時に分かる）。
排他: add と move は、issue_tracker.py の request・note・merge と同じロックを、読む前から書き終わるまで持つ（CR-93）。

entry.json のキー:
  必須 finding・content（順位表の「内容」）・owner（担当）: 空でない文字列
       acceptance: 空でない文字列の、空でない配列
       related: "<パス>#CR-<番号>" の配列（空でもよい）
  任意 requests: [{"at": "YYYY-MM-DD", "text": "<原文。公開される。伏せる物は request-intake.json の redact>"}]
       priority（P1〜P3。既定 P1）・severity（High / Medium / Low。既定 Medium）・state（未着手 / 進行中。既定 未着手）
       after（先にやる課題）・relation（関係）・note: 文字列（既定は空）
  content・owner・after・relation に使えるタグは <code>…</code> だけ。

check は何も書かず、順位表・課題のタブ・順位の写しの形と一致、課題の関連と計画のパスを確かめる（CR-187・CR-186。規則の正本はこの一覧）。
  読むのは作業ツリー。--staged では index。commit の前に pre-git-ledger-gate.sh が --staged で呼ぶ。
  VIOLATION <規則> <場所>: <説明>（1 件でもあれば終了コード 1）
    P1 台帳・長期計画を読めないか、形が違う（無い・衝突の印・JSON や UTF-8 の誤り・型の違い）。ほかの規則は見ない
    P2 順位表の行が 10 個の文字列でない、順位が通し番号でない、課題の重なり、台帳の順位の写しとの違い、
       issue/ の直下に README.md のほかの .md がある（上の「置き場」）
    P3 状態が 未着手・進行中・保留 のどれでもない
    P4 進行中・保留の行と課題のタブが 1 対 1 でないか、タブの形が違う
    P5 タブの 3 行が、順位表の 正本の docs・状態（と実在する日付）・内容 と同じでない
    P6 正本の docs のセルが、空（未着手だけ）・DOCS_TODO（進行中・保留だけ）・DOCS_NONE・リンクを「・」でつないだ物の
       どれでもない。リンクは DOCS_PAGES のページか、その #sec-<節の id>（page.json に節があること）
    P11 順位表の行の課題が、台帳で終えている。終えていない課題の plan が docs/pages/roadmap.json でない、
       related が配列でない（無い時も）か、番号だけの値・台帳に無い番号・台帳を別の書き方（./ や \\ など）で指す値がある（[] は通す）
       --staged では、HEAD の台帳に無い新しい課題の related は見ない（issue_tracker.py check-new が見る）。
       HEAD の台帳を読めない時は、どの課題の related も見ない
  REPORT <規則> <課題>: <説明>（終了コードには、--strict の時だけ数える。P7 だけは 1 行にまとめる）
    P7 DOCS_TODO の課題
    P8 正本の docs の最初のリンクの節に、課題の進み具合の欄（PROGRESS_RE の形の note）がちょうど 1 つ無いか、
       欄の始めの形が違う・状態が順位表と違う・日付が暦に無いかタブと違う（1 つの欄から出すのは最初の 1 つだけ）
    P9 最初のリンクに #sec- が無い（欄の場所が決まらない）
    P10 順位表に無い課題の欄が「終えた」でないか、課題の欄が最初のリンクの節でない所にある
    P8〜P10 は DOCS_PAGES のページの最上位の節だけを見る。P6 の出た課題には出さない
  最後に SUMMARY violations=<VIOLATION の行の数> reports=<REPORT の行の数>
  check の終了コード: 0 誤り無し / 1 VIOLATION がある / 2 引数の誤り / 3 git か読み込みの失敗・想定外の例外
  限界: 形と一致だけを見る。欄に書いた「済んだこと・残り」が本当かは見ない。状態と日付が本当か、リンク先が課題の本文の名指しに合うかは見ない。
        related が台帳でない file を指す時は、その file があるかを見ない。終えていない課題が、順位表にも順位の写しにも無い形は見つけない。
        別の worktree や merge で入った誤りは commit の時に見ないので、次に台帳か docs/pages を commit する人が P11 で止まる
        （worktree では、commit の前に check を打つ）。

add と move の終了コード: 0 正常 / 2 入力の誤り / 3 写しの食い違い・形の違い / 4 未 commit の変更・git で確かめられない・
          読んだ後の変更・ロックを取れない（ほかの session が
          書いている・設定 .claude/issue-tracker.json が無いなど） / 5 書き込みに失敗し、元に戻した / 6 元に戻せなかった
限界: 強制終了で書きかけが残った時は、次の実行が 3 で止まる。git diff で自分の分だけかを見てから git checkout で戻す。
"""
import argparse
import copy
import datetime
import importlib.util
import json
import os
import posixpath
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parents[4]
LEDGER = ".claude/skills/_shared/compliance-status.json"
ROADMAP = "docs/pages/roadmap.json"
CLOSED = ("done", "false-positive", "obsolete")  # .claude/issue-tracker.json の closed_values と同じ値
ENTRY_MAX = 1024 * 1024
RETRIES = 10
RETRY_WAIT = 0.05
DOCS_TODO = "まだ無い（置き場を確かめ中）"
DOCS_NONE = "人向けの docs を作らない課題（エージェント向けの文書だけ）"
DOCS_PAGES = ("architecture-doc-kit", "article-html-kit", "design-philosophy", "docs-portal-kit", "guide", "setup-guide",
              "slide-creation-kit")  # 仕組みの正本になり得るページ。変える時は長期計画の節「この計画の更新」の決まりに従う
PAGE_FILES = {p: f"docs/pages/{p}.json" for p in DOCS_PAGES}
ACTIVE = ("進行中", "保留")
STATES = ("未着手", *ACTIVE)
TAB_HEADING = "この課題の要約"
LINK_RE = re.compile(r'<a href="([^"#<>]*)\.html(?:#sec-([^"<>]+))?">')
DONE = "終えた"  # 進み具合の欄だけに書く状態（順位表では行ごと消す）
# 課題の進み具合の欄の始まり。.claude/hooks/doc_hygiene.py の PROGRESS_RE と同じ式
PROGRESS_RE = re.compile(r"^<strong><code>([^<]+)</code>（(?:[^<]|</?code>)*）の進み具合</strong>")
PROGRESS_STATE_RE = re.compile(r"　状態: ([^　。]*)　日付: ([^　。]*)。")
TEXT_MAX = 60  # 出力に出す場所とセルの文の長さ
LINE_MAX = 300  # 出力の 1 行に出す説明の長さ
GIT_TIMEOUT = 10
HISTORY_TIMEOUT = 120  # 履歴の全部の差分を読む。-m は、合流の時だけに書いた番号も見るため。今の履歴で 20 秒ほど
COLUMNS = ["順位", "課題", "内容", "優先度", "工程", "担当", "状態", "正本の docs", "先にやる課題", "関係"]
CELL_RE = re.compile(r"<code>(CR-[0-9]+)</code>")
RELATED_RE = re.compile(r"[^\s#]+#CR-[0-9]+")
NO_TICKETS = "issue/ に課題の票を置かない（課題は台帳だけに置く。file_issue.py add で起票する）"
REQUIRED = ("finding", "content", "owner", "acceptance", "related")
CHOICES = {"priority": ("P1", "P2", "P3"), "severity": ("High", "Medium", "Low"), "state": ("未着手", "進行中")}
DEFAULTS = {"requests": [], "priority": "P1", "severity": "Medium", "state": "未着手",
            "after": "", "relation": "", "note": ""}


class Refuse(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def reason(x):
    """例外の説明。OS と子プロセスの例外の文は絶対パスを含みうるので、型と OS の説明だけにする。"""
    if isinstance(x, OSError):
        return f"{type(x).__name__}: {x.strerror}" if x.strerror else type(x).__name__
    if isinstance(x, subprocess.SubprocessError):
        return type(x).__name__
    return f"{type(x).__name__}: {x}"


def read_bytes(path):
    return Path(path).read_bytes()


def issue_tracker():
    """台帳のロックを、もう 1 つの書き手の issue_tracker.py と共有する。check は使わないので、要る時だけ読み込む。"""
    path = Path(__file__).resolve().parents[2] / "issue-lifecycle-tracking" / "scripts" / "issue_tracker.py"
    spec = importlib.util.spec_from_file_location("issue_tracker", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _replace(src, dst):
    os.replace(src, dst)


# ---------- 入力 ----------

def load_entry(path):
    try:
        with open(path, "rb") as f:
            raw = f.read(ENTRY_MAX + 1)
        if len(raw) > ENTRY_MAX:
            raise Refuse(2, "entry が 1 MB を超えている")
        e = json.loads(raw.decode("utf-8"))
        json.dumps(e, ensure_ascii=False).encode("utf-8")  # 単独のサロゲートは UTF-8 で書けない
    except (OSError, ValueError, RecursionError) as x:
        raise Refuse(2, f"entry を読めない: {reason(x)}")
    if not isinstance(e, dict):
        raise Refuse(2, "entry が object でない")
    check_entry(e)
    return {**copy.deepcopy(DEFAULTS), **e}


def check_entry(e):
    def need(ok, msg):
        if not ok:
            raise Refuse(2, msg)

    def text(v):
        return isinstance(v, str) and bool(v.strip())
    unknown = [k for k in e if k not in REQUIRED and k not in DEFAULTS]
    need(not unknown, f"知らないキー: {unknown}")
    need(all(k in e for k in REQUIRED), f"必須のキーが無い: {[k for k in REQUIRED if k not in e]}")
    for k in ("finding", "content", "owner"):
        need(text(e[k]), f"{k} は空でない文字列")
    for k in ("after", "relation", "note"):
        need(isinstance(e.get(k, ""), str), f"{k} は文字列")
    for k, values in CHOICES.items():
        need(k not in e or (isinstance(e[k], str) and e[k] in values), f"{k} は {' / '.join(values)}")
    for k in ("content", "owner", "after", "relation"):
        tags = re.findall(r"</?code>|[<>]", e.get(k, ""))
        need(tags == ["<code>", "</code>"] * (len(tags) // 2), f"{k} に <code>…</code> の対でない < か > がある")
    a, r, q = e["acceptance"], e["related"], e.get("requests", [])
    need(isinstance(a, list) and a and all(text(x) for x in a), "acceptance は空でない文字列の、空でない配列")
    need(isinstance(r, list) and all(isinstance(x, str) and RELATED_RE.fullmatch(x) for x in r),
         "related は <パス>#CR-<番号> の配列")
    need(isinstance(q, list) and all(isinstance(x, dict) and set(x) == {"at", "text"} and is_date(x["at"])
                                     and text(x["text"]) for x in q),
         'requests は {"at": "YYYY-MM-DD", "text": 原文} の配列')


def is_date(s):
    if not isinstance(s, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", s):
        return False
    try:
        datetime.date.fromisoformat(s)
    except ValueError:
        return False
    return True


# ---------- 読む・確かめる ----------

def load_state(root):
    """台帳と長期計画を読み、形と、順位の写しの一致（両方向）と、課題がほかに置かれていないことを確かめる。"""
    raw = {}
    try:
        for rel in (LEDGER, ROADMAP):
            raw[rel] = read_bytes(root / rel)
        texts = {rel: b.decode("utf-8") for rel, b in raw.items()}
        ledger, plan = (parse_json(rel, texts[rel]) for rel in (LEDGER, ROADMAP))
        rows, ranks = read_rows(ledger, plan)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as x:
        raise Refuse(3, f"台帳か長期計画を読めない: {reason(x)}")
    check_copies(rows, ranks)
    try:
        tickets = list_tickets(root, False)
    except ToolError as x:
        raise Refuse(3, str(x))
    if tickets:
        raise Refuse(3, f"{NO_TICKETS}:\n  " + "\n  ".join(clip(t) for t in tickets))
    return {"raw": raw, "texts": texts, "ledger": ledger, "plan": plan}


def read_rows(ledger, plan):
    """順位表の行と、台帳が持つ順位の写し。"""
    rows = find_rows(plan)
    ids = [f["id"] for f in ledger["findings"]]
    twice = sorted({i for i in ids if ids.count(i) > 1})
    if twice:
        raise Refuse(3, f"台帳に同じ番号が 2 件以上ある: {twice}")
    ranks = {f["id"]: f["plan_rank"] for f in ledger["findings"] if f.get("plan_rank") is not None}
    if not isinstance(plan["extra_tabs"], list):
        raise Refuse(3, "extra_tabs が配列でない")
    return rows, ranks


def parse_json(rel, text):
    if "\r" in text.replace("\r\n", "") or (text.count("\r\n") not in (0, text.count("\n"))):
        raise Refuse(3, f"{rel}: 改行が混ざっている")
    d = json.loads(text)
    if to_json(d) != text.replace("\r\n", "\n"):
        raise Refuse(3, f"{rel}: JSON の形（indent=2・末尾の改行）が違うので、書くと全体が書き換わる")
    return d


def to_json(d):
    return json.dumps(d, ensure_ascii=False, indent=2) + "\n"


def find_rows(plan):
    tables = [b for s in plan["sections"] for b in s["blocks"]
              if b.get("type") == "table" and b.get("columns") == COLUMNS]
    if len(tables) != 1 or not tables[0]["rows"]:
        raise Refuse(3, "順位表が 1 つに決まらないか、空になっている")
    return tables[0]["rows"]


def row_name(row):
    m = CELL_RE.fullmatch(row[1])
    return m.group(1) if m else None


def check_copies(rows, ranks):
    bad = copy_errors(rows, ranks)
    if bad:
        raise Refuse(3, "順位の写しが食い違う:\n  " + "\n  ".join(bad))


def copy_errors(rows, ranks):
    bad, table = [], {}
    for i, r in enumerate(rows, 1):
        if not isinstance(r, list) or len(r) != len(COLUMNS) or not all(isinstance(c, str) for c in r):
            bad.append(f"順位表の {i} 行目が {len(COLUMNS)} 列の文字列でない")
            continue
        name = row_name(r)
        if r[0] != str(i):
            bad.append(f"順位表の {i} 行目の順位が {r[0]}")
        if name is None:
            bad.append(f"順位表の {i} 行目の課題を読めない: {r[1]}")
        elif name in table:
            bad.append(f"順位表に {name} が 2 行ある")
        else:
            table[name] = i
    for name in sorted(set(table) | set(ranks)):
        a, b = table.get(name), ranks.get(name)
        if type(b) is not int or a != b:
            bad.append(f"{name}: 順位表 {a} / 写し {b!r}")
    return bad


# ---------- 新しい内容を作る（書かない） ----------

def default_rank(state):
    asked = {f["id"] for f in state["ledger"]["findings"] if f.get("requests")}
    rank = 1
    for r in find_rows(state["plan"]):
        if row_name(r) not in asked:
            break
        rank += 1
    return rank


def check_rank(rank, last):
    if not 1 <= rank <= last:
        raise Refuse(2, f"--rank は 1〜{last}")


def place(rows, row, rank):
    """row を rank 位に入れる。工程は直前の行（1 位なら直後の行）から写し、全行の順位を振り直す。"""
    row[4] = rows[rank - 2 if rank > 1 else 0][4]
    rows.insert(rank - 1, row)
    for i, r in enumerate(rows, 1):
        r[0] = str(i)


def last_number_in_history(root):
    """git の履歴の台帳に現れた CR の番号の最大値。無ければ 0。"""
    try:
        r = subprocess.run(["git", "-C", str(root), "log", "--all", "-p", "-m", "-U0", "--no-color", "--no-ext-diff",
                            "--format=", "--", LEDGER], capture_output=True, timeout=HISTORY_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as x:
        raise Refuse(4, f"git の履歴で使った番号を確かめられない: {reason(x)}")
    if r.returncode != 0:
        raise Refuse(4, "git の履歴で使った番号を確かめられない: " + r.stderr.decode("utf-8", "replace").strip())
    return max((int(n) for n in re.findall(rb'^[+-]\s*"id": "CR-([0-9]+)"', r.stdout, re.M)), default=0)


def plan_add(state, entry, rank, today, used):
    ledger, plan = copy.deepcopy(state["ledger"]), copy.deepcopy(state["plan"])
    rows = find_rows(plan)
    if rank is None:
        if not entry["requests"]:
            raise Refuse(2, "requests が空の（利用者の依頼でない）課題には --rank が要る")
        rank = default_rank(state)
    check_rank(rank, len(rows) + 1)
    number = 1 + max((int(m.group(1)) for f in ledger["findings"]
                      if (m := re.fullmatch(r"CR-([0-9]+)", str(f.get("id"))))), default=0)
    number = max(number, used + 1)
    name, active = f"CR-{number}", entry["state"] == "進行中"
    ledger["findings"].append({
        "id": name, "date": today, "finding": entry["finding"], "principles": [], "severity": entry["severity"],
        "status": "open", "priority": entry["priority"], "acceptance": entry["acceptance"],
        "related": entry["related"], "requests": entry["requests"], "plan": ROADMAP, "plan_rank": rank,
        "note": entry["note"]})
    place(rows, ["", f"<code>{name}</code>", entry["content"], f"<code>{entry['priority']}</code>", "",
                 entry["owner"], entry["state"], DOCS_TODO if active else "", entry["after"], entry["relation"]], rank)
    if active:
        tab = f"issue-cr-{number}"
        plan["extra_tabs"].append({"id": tab, "label": name, "sections": [
            {"id": f"{tab}-s", "heading": TAB_HEADING, "blocks": [
                {"type": "p", "html": f"正本の docs: {DOCS_TODO}"},
                {"type": "p", "html": f"状態: 進行中　日付: {today}"},
                {"type": "p", "html": entry["content"]}]}]})
    return name, rank, new_files(state, ledger, plan)


def plan_move(state, name, rank):
    ledger, plan = copy.deepcopy(state["ledger"]), copy.deepcopy(state["plan"])
    rows = find_rows(plan)
    now = next((i for i, r in enumerate(rows, 1) if row_name(r) == name), None)
    if now is None:
        raise Refuse(2, f"順位表に無い課題: {name}")
    if rank is None:
        rank = min(now, default_rank(state))
    check_rank(rank, len(rows))
    if rank == now:
        return name, now, {}
    place(rows, rows.pop(now - 1), rank)
    return name, rank, new_files(state, ledger, plan)


def new_files(state, ledger, plan):
    """順位の写しを順位表に合わせ、中身が変わるファイルだけを {相対パス: bytes} で返す。"""
    ranks = {row_name(r): i for i, r in enumerate(find_rows(plan), 1)}
    for f in ledger["findings"]:
        if f["id"] in ranks:
            f["plan_rank"] = ranks[f["id"]]
    out = {}
    for rel, data in ((LEDGER, ledger), (ROADMAP, plan)):
        old, new = state["texts"][rel], to_json(data)
        new = new.replace("\n", "\r\n") if "\r\n" in old else new
        if new != old:
            out[rel] = new.encode("utf-8")
    return out


# ---------- 書く ----------

def check_committed(root, rels):
    try:
        r = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--", *rels],
                           capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as x:
        raise Refuse(4, f"git で確かめられない: {reason(x)}")
    if r.returncode != 0:
        raise Refuse(4, "git で確かめられない: " + r.stderr.decode("utf-8", "replace").strip())
    if r.stdout.strip():
        raise Refuse(4, "未 commit の変更がある（先に commit する。ほかの session の変更なら、その session に頼む）:\n"
                     + r.stdout.decode("utf-8", "replace").rstrip())


def retry(action):
    """Windows で、ほかのプロセスがファイルを開いている間の PermissionError をやり直す。"""
    for left in range(RETRIES - 1, -1, -1):
        try:
            return action()
        except PermissionError:
            if not left:
                raise
            time.sleep(RETRY_WAIT)


def write_file(path, body):
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(body)
        retry(lambda: _replace(tmp, path))
    finally:
        try:
            retry(lambda: tmp.unlink(missing_ok=True))
        except BaseException as x:  # 待つ間の Ctrl+C でも、残った物の名前は出す
            print(f"一時ファイルを消せなかった（手で消す）: {tmp}", file=sys.stderr)
            if not isinstance(x, OSError):
                raise


def restore(path, old, new, finished):
    """自分が書いた中身の時だけ元に戻す。ほかの書き手の中身は消さない。元に戻っていなければ False。"""
    now = path.read_bytes()
    if now == new:
        write_file(path, old)
        return True
    return now == old or not finished  # 書き終えていないファイルは、自分の変更が入っていない


def write_all(root, raw, files):
    for rel in files:
        try:
            same = read_bytes(root / rel) == raw[rel]
        except OSError:
            same = False
        if not same:
            raise Refuse(4, f"読んだ後に変わった: {rel}")
    started = []
    try:
        for rel, body in files.items():
            started.append(rel)
            write_file(root / rel, body)
    except BaseException as x:  # Ctrl+C でも、書いた分を元に戻す
        lost = []
        for rel in started:
            try:
                if not restore(root / rel, raw[rel], files[rel], rel != started[-1]):
                    lost.append(rel)
            except BaseException:
                lost.append(rel)
        why = reason(x)
        if lost:
            raise Refuse(6, f"書き込みに失敗し、元に戻せなかった（{why}）:\n  " + "\n  ".join(lost))
        raise Refuse(5, f"書き込みに失敗し、元に戻した（{why}）")


# ---------- 形と一致の検査（check。何も書かない） ----------

class ToolError(Exception):
    """中身の誤りでなく、読む道具の失敗。文に絶対パスを入れない。"""


def run_git(root, what, *args, **kw):
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, timeout=GIT_TIMEOUT, **kw)
    if r.returncode != 0:
        raise ToolError(f"git {what} が失敗した")
    return r.stdout


def ticket_names(names):
    """issue/ の直下の名前のうち、課題の票とみなす物（名前の順）。"""
    return sorted(n for n in names if n.lower().endswith(".md") and n != "README.md")


def list_tickets(root, staged):
    """issue/ に置かれた課題の票の相対パス。中身は開かない。"""
    if staged:
        paths = run_git(root, "ls-files", "ls-files", "-z", "--", "issue/").decode("utf-8", "replace").split("\0")
        names = {p[len("issue/"):].split("/")[0] for p in paths}
    else:
        try:
            names = [os.fsencode(n).decode("utf-8", "replace") for n in os.listdir(root / "issue")]
        except (FileNotFoundError, NotADirectoryError):
            names = []
        except OSError as x:
            raise ToolError(f"issue/ を読めない: {type(x).__name__}")
    return [f"issue/{n}" for n in ticket_names(names)]


def read_tree(root, staged, rels, rev=""):
    """相対パス → bytes。無いファイルと、衝突中で決まった版の無いファイルは入れない。staged で読むのは rev の版（"" は index）。"""
    raw = {}
    if not staged:
        for rel in rels:
            try:
                raw[rel] = read_bytes(root / rel)
            except (FileNotFoundError, NotADirectoryError):
                pass
        return raw
    out = run_git(root, "cat-file", "cat-file", "--batch", input="".join(f"{rev}:{r}\n" for r in rels).encode("utf-8"))
    at = 0
    for rel in rels:
        end = out.index(b"\n", at)
        head = out[at:end].split(b" ")
        at = end + 1
        if head[-1].isdigit():  # 中身がある。ファイルでない物（gitlink）も、その分だけ読み飛ばす
            size = int(head[-1])
            if head[-2] == b"blob":
                raw[rel] = out[at:at + size]
            at += size + 1
    return raw


def shape_errors(ledger, plan):
    """P1 のうち型の確かめ。この後の処理が型を気にせず読めるようにする。"""
    def dicts(v):
        return isinstance(v, list) and all(isinstance(x, dict) for x in v)
    if not isinstance(ledger, dict) or not dicts(ledger.get("findings")):
        return [(LEDGER, "findings が object の配列でない")]
    if not all(isinstance(f.get("id"), str) and f["id"] for f in ledger["findings"]):
        return [(LEDGER, "id が空でない文字列でない課題がある")]
    if not isinstance(plan, dict) or not dicts(plan.get("sections")) \
            or not all(dicts(s.get("blocks")) for s in plan["sections"]):
        return [(ROADMAP, "sections か blocks が object の配列でない")]
    if not all(isinstance(b.get("rows"), list) for s in plan["sections"] for b in s["blocks"]
               if b.get("type") == "table" and b.get("columns") == COLUMNS):
        return [(ROADMAP, "順位表の rows が配列でない")]
    if not dicts(plan.get("extra_tabs")):
        return [(ROADMAP, "extra_tabs が object の配列でない")]
    return []


def tab_error(tab):
    """タブの形（P4）。誤りの文か None。"""
    label, sections = tab.get("label"), tab.get("sections")
    if not isinstance(label, str) or not isinstance(tab.get("id"), str):
        return "id か label が文字列でない"
    tid = "issue-" + label.lower()
    if tab["id"] != tid:
        return f"id が {tid} でない"
    if not isinstance(sections, list) or len(sections) != 1 or not isinstance(sections[0], dict):
        return "節が 1 つでない"
    if sections[0].get("id") != tid + "-s" or sections[0].get("heading") != TAB_HEADING:
        return f"節の id が {tid}-s でないか、見出しが「{TAB_HEADING}」でない"
    blocks = sections[0].get("blocks")
    if not isinstance(blocks, list) or len(blocks) != 3 or not all(
            isinstance(b, dict) and set(b) == {"type", "html"} and b["type"] == "p" and isinstance(b["html"], str)
            for b in blocks):
        return "中身が p の 3 行でない"
    return None


def tab_line_errors(tab, row):
    """タブの 3 行と、順位表の行の一致（P5）。状態の値が決まっていない行では、2 行目の状態は比べない。"""
    first, second, third = (b["html"] for b in tab["sections"][0]["blocks"])
    out = []
    if first != f"正本の docs: {row[7]}":
        out.append(f"1 行目が「正本の docs: 」と順位表のセルでない: {clip(first)}")
    m = re.fullmatch(r"状態: (.*)　日付: ([0-9-]+)", second)
    if not m or not is_date(m.group(2)) or (row[6] in STATES and m.group(1) != row[6]):
        out.append(f"2 行目が「状態: {clip(row[6])}　日付: YYYY-MM-DD」でない: {clip(second)}")
    if third != row[2]:
        out.append(f"3 行目が順位表の「内容」と違う: {clip(third)}")
    return out


def docs_error(cell, state, sections_of):
    """正本の docs のセル（P6）。誤りの文か None。状態の値が決まっていない行では、状態の条件を見ない。"""
    if cell == "":
        return "空にできるのは未着手だけ" if state in ACTIVE else None
    if cell == DOCS_TODO:
        return "この値は進行中・保留だけ" if state == "未着手" else None
    if cell == DOCS_NONE:
        return None
    at = 0
    while True:  # リンクを 1 つ読む → 「・」を 1 つ読む、を繰り返す
        m = LINK_RE.match(cell, at)
        end = cell.find("</a>", m.end()) if m else -1
        if end < 0:
            return f"決まった文かリンクでない: {clip(cell[at:at + TEXT_MAX])}"
        text = cell[m.end():end]
        tags = re.findall(r"</?code>|[<>]", text)
        if not text.strip() or tags != ["<code>", "</code>"] * (len(tags) // 2):
            return f"リンクの文が空か、<code>…</code> の対でない < か > がある: {clip(text)}"
        page, section = m.group(1), m.group(2)
        if page not in DOCS_PAGES:
            return f"正本にできるページの一覧（DOCS_PAGES）に無い: {clip(page)}"
        ids = sections_of(page)
        if ids is None:
            return f"docs/pages/{page}.json が無いか、読めない"
        if section is not None and section not in ids:
            return f"docs/pages/{page}.json に節 {clip(section)} が無い"
        at = end + len("</a>")
        if at == len(cell):
            return None
        if cell[at] != "・":
            return f"リンクの後ろが「・」でない: {clip(cell[at:at + TEXT_MAX])}"
        at += 1


def plan_errors(rows, tabs, sections_of):
    """P3〜P6 の誤り (規則, 場所, 説明) と、P7 の課題の一覧を返す。"""
    bad, todo, by_label, broken = [], [], {}, set()
    for tab in tabs:
        label = tab.get("label")
        place = f"タブ {clip(label)}" if isinstance(label, str) else "タブ"
        why = tab_error(tab)
        if why:
            bad.append(("P4", place, why))
        if isinstance(label, str):
            if label in by_label:
                bad.append(("P4", place, "同じ label のタブが 2 つある"))
            by_label.setdefault(label, tab)
            if why:
                broken.add(label)
    names, unread = set(), False
    for r in rows:
        name = row_name(r) if isinstance(r, list) and len(r) > 1 and isinstance(r[1], str) else None
        if name is None:
            unread = True
            continue
        names.add(name)
        if len(r) != len(COLUMNS) or not all(isinstance(c, str) for c in r):
            continue  # P2 で出している
        state, tab = r[6], by_label.get(name)
        if state not in STATES:
            bad.append(("P3", name, f"状態が {' / '.join(STATES)} のどれでもない: {clip(state)}"))
        elif state in ACTIVE and tab is None:
            bad.append(("P4", name, f"{state}なのにタブが無い"))
        elif state not in ACTIVE and tab is not None:
            bad.append(("P4", name, "未着手なのにタブがある"))
        if tab is not None and name not in broken and state != "未着手":
            bad += [("P5", f"タブ {name}", why) for why in tab_line_errors(tab, r)]
        why = docs_error(r[7], state, sections_of)
        if why:
            bad.append(("P6", name, why))
        if r[7] == DOCS_TODO:
            todo.append(name)
    if not unread:
        bad += [("P4", f"タブ {clip(n)}", "順位表に無い課題のタブ") for n in by_label if n not in names]
    return bad, todo


def clip(text, size=TEXT_MAX):
    """出力を 1 行に収める: 先に切ってから、制御文字と改行を空白にする（長い値でも時間がかからない）。"""
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+", " ", text[:size])


def progress_blocks(page, body):
    """ページの最上位の節にある進み具合の欄を [(課題, (ページ, 節), 見出しの後の文)] にする。読めない物・形の違う物は飛ばす。"""
    try:
        sections = json.loads(body.decode("utf-8"))["sections"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return []
    out = []
    for s in sections if isinstance(sections, list) else []:
        for b in s["blocks"] if isinstance(s, dict) and isinstance(s.get("blocks"), list) else []:
            if isinstance(b, dict) and b.get("type") == "note" and isinstance(b.get("html"), str):
                m = PROGRESS_RE.match(b["html"])
                if m:
                    out.append((m.group(1), (page, s.get("id")), b["html"][m.end():]))
    return out


def progress_error(rest, state, date):
    """進み具合の欄の、見出しの後の文の誤りか None（P8）。date はタブの日付。タブが無ければ None。"""
    m = PROGRESS_STATE_RE.match(rest)
    if not m:
        return "欄の始めが「状態: …　日付: YYYY-MM-DD。」でない"
    if m.group(1) != state:
        return f"欄の状態が順位表と違う: {clip(m.group(1))}"
    if not is_date(m.group(2)):
        return f"欄の日付が暦に無い: {clip(m.group(2))}"
    if date is not None and m.group(2) != date:
        return f"欄の日付がタブと違う: {m.group(2)}"
    return None


def tab_dates(tabs):
    """{課題: タブの 2 行目の日付}。形の違うタブは P4・P5 が出すので飛ばす。"""
    found = ((t["label"], re.search(r"　日付: ([0-9-]+)$", t["sections"][0]["blocks"][1]["html"]))
             for t in tabs if tab_error(t) is None)
    return {name: m.group(1) for name, m in found if m}


def progress_notes(rows, tabs, blocks, skip):
    """P8〜P10 の知らせ (規則, 課題, 説明)。skip は、正本の docs のセルが誤りの課題。"""
    out, homes, dates, unread = [], {}, tab_dates(tabs), False
    for r in rows:
        name = row_name(r) if isinstance(r, list) and len(r) > 1 and isinstance(r[1], str) else None
        if name is None:
            unread = True
            continue
        homes[name] = None
        if name in skip or len(r) != len(COLUMNS) or not all(isinstance(c, str) for c in r):
            skip = skip | {name}
            continue
        link = LINK_RE.match(r[7])
        if link and link.group(2) is None:
            out.append(("P9", name, "最初のリンクに #sec- が無い"))
        elif link:
            homes[name] = home = link.groups()
            here = [rest for who, at, rest in blocks if who == name and at == home]
            place = f"{home[0]}#{home[1]} に進み具合の欄が"
            if len(here) == 1:
                why = progress_error(here[0], r[6], dates.get(name))
            else:
                why = f"{place} {len(here)} 個ある" if here else f"{place}無い"
            if why:
                out.append(("P8", name, why))
    for name, at, rest in blocks:
        if name in homes:
            if name not in skip and at != homes[name]:
                out.append(("P10", name, f"{at[0]}#{at[1]} の欄は、最初のリンクの節でない"))
        elif not unread:
            m = PROGRESS_STATE_RE.match(rest)
            if not m or m.group(1) != DONE:
                out.append(("P10", name, f"順位表に無い課題の欄が「{DONE}」でない: {clip(m.group(1) if m else rest)}"))
    return out


def section_ids(body):
    try:
        return {s["id"] for s in json.loads(body.decode("utf-8"))["sections"]}
    except (ValueError, KeyError, TypeError, RecursionError):
        return None


def unreadable(x, rel):
    """例外を P1 の行にする。Refuse の文は「<相対パス>: 」で始まることがあるので、場所と重ねない。"""
    why = str(x)[len(rel) + 2:] if str(x).startswith(f"{rel}: ") else str(x)
    return "P1", rel, why if isinstance(x, Refuse) else f"読めない（{type(x).__name__}: {why}）"


def head_ids(body):
    """HEAD の台帳にある課題の番号。読めない時は空。書き方の違いは問わない（check-new と同じ読み方）。"""
    try:
        return {f["id"] for f in json.loads(body.decode("utf-8-sig"))["findings"]
                if isinstance(f, dict) and isinstance(f.get("id"), str)}
    except (ValueError, KeyError, TypeError, RecursionError):
        return set()


def plain_path(path):
    """このリポジトリからの相対パスを / 区切りで書き、余分な . と .. と // が無い物だけ真。

    拒む書き方は issue_tracker.py の _ref_problem に合わせてある。どちらかを変える時は、もう片方も見る。
    """
    return bool(path) and posixpath.normpath(path) == path and not re.match(r"[/~]|\.\.(/|$)|[A-Za-z]:", path) and "\\" not in path


def related_error(items, ids):
    """related の値の誤りの文。無ければ None。issue_tracker.py check-new が通す値は、ここでも通す。"""
    if not isinstance(items, list):
        return f"related が無いか、配列でない（関連する課題の「{LEDGER}#CR-<番号>」の配列にする。無ければ []）"
    for v in items:
        path, sep, name = v.partition("#") if isinstance(v, str) else ("", "", "")
        if path == LEDGER:
            ok = name in ids
        elif path.strip().casefold() == LEDGER.casefold() or not plain_path(path):  # 台帳の別の書き方か、check-new が拒む書き方
            ok = False
        else:
            ok = name if sep else path.endswith(".md")
        if not ok:
            return f"related の値が、台帳にある課題の「{LEDGER}#CR-<番号>」でない: {clip(str(v))}"
    return None


def ledger_errors(ledger, rows, old):
    """P11。old は HEAD の台帳の番号で、None なら全部の課題の related を見る。"""
    bad, ids = [], {f["id"] for f in ledger["findings"]}
    listed = {row_name(r) for r in rows if isinstance(r, list) and len(r) > 1 and isinstance(r[1], str)}
    for f in ledger["findings"]:
        name = f["id"]
        if f.get("status") in CLOSED:
            if name in listed:
                bad.append((name, "台帳で終えた課題の行が残っている（行を消して順位を詰め、台帳の plan_rank を null にする）"))
            continue
        if f.get("plan") != ROADMAP:
            bad.append((name, f"plan が {ROADMAP} でない: {clip(str(f.get('plan')))}"))
        why = related_error(f.get("related"), ids) if old is None or name in old else None
        if why:
            bad.append((name, why))
    return [("P11", name, why) for name, why in bad]


def check_tree(raw, old=None):
    """読んだ物から、誤りと知らせの一覧 (規則, 課題, 説明) を作る。読めない・形が違う時は P1 だけを返す。old は ledger_errors に渡す。"""
    missing = [("P1", rel, "無いか、衝突中で決まった版が無い") for rel in (LEDGER, ROADMAP) if rel not in raw]
    if missing:
        return missing, []
    data, wrong = {}, []
    for rel in (LEDGER, ROADMAP):
        try:
            data[rel] = parse_json(rel, raw[rel].decode("utf-8"))
        except (Refuse, ValueError, RecursionError) as x:
            wrong.append(unreadable(x, rel))
    if wrong:
        return wrong, []
    ledger, plan = data[LEDGER], data[ROADMAP]
    wrong = shape_errors(ledger, plan)
    if wrong:
        return [("P1", rel, why) for rel, why in wrong], []
    try:
        rows, ranks = read_rows(ledger, plan)
    except Refuse as x:
        return [unreadable(x, "台帳と長期計画")], []
    cache = {}

    def sections_of(page):
        if page not in cache:
            body = raw.get(PAGE_FILES[page])
            cache[page] = None if body is None else section_ids(body)
        return cache[page]
    bad, todo = plan_errors(rows, plan["extra_tabs"], sections_of)
    notes = [("P7", DOCS_TODO, f"{len(todo)} 件: {'・'.join(todo)}")] if todo else []
    blocks = [b for page, rel in PAGE_FILES.items() if rel in raw for b in progress_blocks(page, raw[rel])]
    notes += progress_notes(rows, plan["extra_tabs"], blocks, {name for rule, name, _ in bad if rule == "P6"})
    return [("P2", "順位", why) for why in copy_errors(rows, ranks)] + bad + ledger_errors(ledger, rows, old), notes


def cmd_check(a):
    root = Path(a.root or DEFAULT_ROOT).resolve()
    tickets = list_tickets(root, a.staged)
    old = head_ids(read_tree(root, True, [LEDGER], "HEAD").get(LEDGER, b"")) if a.staged else None
    bad, notes = check_tree(read_tree(root, a.staged, [LEDGER, ROADMAP, *PAGE_FILES.values()]), old)
    if not any(rule == "P1" for rule, _, _ in bad):  # 読めない時は P1 だけを出す
        bad = [("P2", rel, NO_TICKETS) for rel in tickets] + bad
    for rule, place, why in bad:
        print(f"VIOLATION {rule} {clip(place)}: {clip(why, LINE_MAX)}")  # 値の長さと制御文字は、ここで必ず抑える
    for rule, place, why in notes:
        print(f"REPORT {rule} {place} {why}" if rule == "P7" else f"REPORT {rule} {clip(place)}: {clip(why, LINE_MAX)}")
    print(f"SUMMARY violations={len(bad)} reports={len(notes)}")
    return 1 if bad or (a.strict and notes) else 0


def run_check(a):
    """中身と関係の無い失敗は 3。例外の文は絶対パスを含みうるので、型と行だけを出す。"""
    try:
        return cmd_check(a)
    except Exception as x:
        line = [f.lineno for f in traceback.extract_tb(x.__traceback__) if f.filename == __file__][-1:]
        why = str(x) if isinstance(x, ToolError) else type(x).__name__
        print(f"エラー: 想定外: {why}（file_issue.py の {line[0] if line else '?'} 行）", file=sys.stderr)
        return 3


def run(a):
    root = Path(a.root or DEFAULT_ROOT).resolve()
    entry = load_entry(a.entry) if a.cmd == "add" else None
    if a.dry_run:
        return place_issue(a, root, entry, 0)
    used = last_number_in_history(root) if entry else 0  # 時間が掛かるので、ロックを取る前に読む
    tracker = issue_tracker()
    try:
        with tracker.write_lock(root / ".claude" / "issue-tracker.json"):
            return place_issue(a, root, entry, used)
    except tracker.CliError as x:
        raise Refuse(4, str(x))


def place_issue(a, root, entry, used):
    state = load_state(root)
    if entry:
        name, rank, files = plan_add(state, entry, a.rank, datetime.date.today().isoformat(), used)
    else:
        name, rank, files = plan_move(state, a.issue, a.rank)
    if files and not a.dry_run:
        check_committed(root, list(files))
    if entry:
        same = [f["id"] for f in state["ledger"]["findings"]
                if f.get("finding") == entry["finding"] and f.get("status") not in CLOSED]
        if same:
            raise Refuse(2, f"同じ finding の終えていない課題がある: {same[0]}")
    if a.dry_run:
        print(f"{name}: 長期計画の {rank} 位（書いていない{'。番号は、書く時に git の履歴も見て決める' if entry else ''}）")
        return 0
    if not files:
        print(f"{name}: 長期計画の {rank} 位のまま（変更なし）")
        return 0
    write_all(root, state["raw"], files)
    print(f"{name}: 長期計画の {rank} 位に置いた")
    print("次に打つ命令:")
    for sub in ("render", "verify"):
        print(f"  python .claude/skills/docs-portal-html/scripts/build_portal.py {sub} docs/site.json")
    print("  その後、自分が変えたパスだけを git add し、別のコマンドで commit する（続けて起票する時も 1 件ごとに）")
    return 0


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd, arg, text in (("add", "entry", "起票する"), ("move", "issue", "既にある課題の順位を変える")):
        p = sub.add_parser(cmd, help=text)
        p.add_argument(arg)
        p.add_argument("--rank", type=int)
        p.add_argument("--dry-run", action="store_true")
        p.add_argument("--root")
    p = sub.add_parser("check", help="順位表・タブ・順位の写しの形と一致、課題の関連と計画のパスを確かめる（書かない）")
    p.add_argument("--staged", action="store_true", help="作業ツリーでなく index を読む")
    p.add_argument("--strict", action="store_true", help="REPORT も終了コードに数える")
    p.add_argument("--root")
    a = ap.parse_args(argv)
    if a.cmd == "check":
        return run_check(a)
    try:
        return run(a)
    except Refuse as e:
        print(f"エラー: {e}", file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
