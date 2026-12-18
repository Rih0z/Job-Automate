#!/usr/bin/env python3
"""file_issue.py — 課題の起票・順位の変更と、長期計画・順位の写しの更新を 1 回で行う（CR-190。このリポジトリ専用）。

使い方:
  file_issue.py add  <entry.json> [--rank N] [--dry-run] [--root DIR]
  file_issue.py move <CR-xx か anthropic-NN> [--rank N] [--dry-run] [--root DIR]

直すもの: .claude/skills/_shared/compliance-status.json（台帳）・docs/pages/roadmap.json（順位表とタブ）・
          issue/anthropic-*.md（通し順位の写し）。HTML は、出力に出る build_portal.py の命令で作り直す。
順位の既定: 順位表の先頭から、利用者の依頼の課題（requests が空でない CR）が続く間の直後。
          add で requests が空の時は --rank が必須。move は既定の位置より上にあれば何も変えない。

entry.json のキー:
  必須 finding・content（順位表の「内容」）・owner（担当）: 空でない文字列
       acceptance: 空でない文字列の、空でない配列
       related: "<パス>#CR-<番号>" か "issue/anthropic-<番号>.md" の配列（空でもよい）
  任意 requests: [{"at": "YYYY-MM-DD", "text": "<原文。公開される。伏せる物は request-intake.json の redact>"}]
       priority（P1〜P3。既定 P1）・severity（High / Medium / Low。既定 Medium）・state（未着手 / 進行中。既定 未着手）
       after（先にやる課題）・relation（関係）・note: 文字列（既定は空）
  content・owner・after・relation に使えるタグは <code>…</code> だけ。

終了コード: 0 正常 / 2 入力の誤り / 3 写しの食い違い・形の違い / 4 未 commit の変更・git で確かめられない・
          読んだ後の変更 / 5 書き込みに失敗し、元に戻した / 6 元に戻せなかった
限界: 強制終了で書きかけが残った時は、次の実行が 3 で止まる。git diff で自分の分だけかを見てから git checkout で戻す。
"""
import argparse
import copy
import datetime
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parents[4]
LEDGER = ".claude/skills/_shared/compliance-status.json"
ROADMAP = "docs/pages/roadmap.json"
CLOSED = ("done", "false-positive", "obsolete")  # .claude/issue-tracker.json の closed_values と同じ値
ENTRY_MAX = 1024 * 1024
RETRIES = 10
RETRY_WAIT = 0.05
DOCS_TODO = "まだ無い（置き場を確かめ中）"
COLUMNS = ["順位", "課題", "内容", "優先度", "工程", "担当", "状態", "正本の docs", "先にやる課題", "関係"]
CELL_RE = re.compile(r"<code>(CR-[0-9]+)</code>|issue/(anthropic-[0-9]+)")
TICKET_RE = re.compile(r"^(長期計画: `docs/pages/roadmap\.json`（通し順位 )([0-9]+)(）)", re.M)
RELATED_RE = re.compile(r"[^\s#]+#CR-[0-9]+|issue/anthropic-[0-9]+\.md")
REQUIRED = ("finding", "content", "owner", "acceptance", "related")
CHOICES = {"priority": ("P1", "P2", "P3"), "severity": ("High", "Medium", "Low"), "state": ("未着手", "進行中")}
DEFAULTS = {"requests": [], "priority": "P1", "severity": "Medium", "state": "未着手",
            "after": "", "relation": "", "note": ""}


class Refuse(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def read_bytes(path):
    return Path(path).read_bytes()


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
        raise Refuse(2, f"entry を読めない: {x}")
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
         "related は <パス>#CR-<番号> か issue/anthropic-<番号>.md の配列")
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
    """3 種のファイルを読み、形と、順位の写しの一致（両方向）を確かめる。"""
    raw = {}
    try:
        tickets = sorted((root / "issue").glob("anthropic-*.md"))
        for p in [root / LEDGER, root / ROADMAP, *tickets]:
            raw[p.relative_to(root).as_posix()] = read_bytes(p)
        texts = {rel: b.decode("utf-8") for rel, b in raw.items()}
        ledger, plan = (parse_json(rel, texts[rel]) for rel in (LEDGER, ROADMAP))
        rows = find_rows(plan)
        ids = [f["id"] for f in ledger["findings"]]
        twice = sorted({i for i in ids if ids.count(i) > 1})
        if twice:
            raise Refuse(3, f"台帳に同じ番号が 2 件以上ある: {twice}")
        ranks = {f["id"]: f["plan_rank"] for f in ledger["findings"] if f.get("plan_rank") is not None}
        if not isinstance(plan["extra_tabs"], list):
            raise Refuse(3, "extra_tabs が配列でない")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as x:
        raise Refuse(3, f"台帳か長期計画を読めない: {type(x).__name__}: {x}")
    for rel, t in texts.items():
        if rel in (LEDGER, ROADMAP):
            continue
        hits = TICKET_RE.findall(t)
        if len(hits) > 1:
            raise Refuse(3, f"{rel}: 通し順位の行が 2 つ以上ある")
        if hits:
            ranks[Path(rel).stem] = int(hits[0][1])
    check_copies(rows, ranks)
    return {"raw": raw, "texts": texts, "ledger": ledger, "plan": plan}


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
    return (m.group(1) or m.group(2)) if m else None


def check_copies(rows, ranks):
    bad, table = [], {}
    for i, r in enumerate(rows, 1):
        if len(r) != len(COLUMNS) or not all(isinstance(c, str) for c in r):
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
    if bad:
        raise Refuse(3, "順位の写しが食い違う:\n  " + "\n  ".join(bad))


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


def plan_add(state, entry, rank, today):
    ledger, plan = copy.deepcopy(state["ledger"]), copy.deepcopy(state["plan"])
    rows = find_rows(plan)
    if rank is None:
        if not entry["requests"]:
            raise Refuse(2, "requests が空の（利用者の依頼でない）課題には --rank が要る")
        rank = default_rank(state)
    check_rank(rank, len(rows) + 1)
    number = 1 + max((int(m.group(1)) for f in ledger["findings"]
                      if (m := re.fullmatch(r"CR-([0-9]+)", str(f.get("id"))))), default=0)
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
            {"id": f"{tab}-s", "heading": "この課題の要約", "blocks": [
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
    for rel, old in state["texts"].items():
        if rel in (LEDGER, ROADMAP):
            new = to_json(ledger if rel == LEDGER else plan)
            new = new.replace("\n", "\r\n") if "\r\n" in old else new
        else:
            rank = ranks.get(Path(rel).stem)
            new = TICKET_RE.sub(lambda m: f"{m.group(1)}{rank}{m.group(3)}", old)
        if new != old:
            out[rel] = new.encode("utf-8")
    return out


# ---------- 書く ----------

def check_committed(root, rels):
    try:
        r = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--", *rels],
                           capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as x:
        raise Refuse(4, f"git で確かめられない: {x}")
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
        why = f"{type(x).__name__}: {x}"
        if lost:
            raise Refuse(6, f"書き込みに失敗し、元に戻せなかった（{why}）:\n  " + "\n  ".join(lost))
        raise Refuse(5, f"書き込みに失敗し、元に戻した（{why}）")


def run(a):
    root = Path(a.root or DEFAULT_ROOT).resolve()
    entry = load_entry(a.entry) if a.cmd == "add" else None
    state = load_state(root)
    if entry:
        name, rank, files = plan_add(state, entry, a.rank, datetime.date.today().isoformat())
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
        print(f"{name}: 長期計画の {rank} 位（書いていない）")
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
    a = ap.parse_args(argv)
    try:
        return run(a)
    except Refuse as e:
        print(f"エラー: {e}", file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
