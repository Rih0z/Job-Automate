#!/usr/bin/env python3
"""local_diff.py — このリポジトリと、端末ローカルの対象（gitignore した .claude/local-targets.json）の、今の中身の差を
両方の向きで出し、差の 1 行ごとに決めを残す（CR-203・KH-0021）。

出力には対象の名前・パス・対象だけにある物の名前がそのまま出る。端末だけで見て、台帳・docs・commit の文・PR に貼らない。

命令:
  list [--target P]                 残っている行を出す。省くと全部の対象
  decide --target P --row R [--row R ...] --as 状態 --reason 文 [--ref 課題]
                                    行の決めを書く。書き直しも同じ命令。状態と、残り続けるか:
                                      入れる           どちらかへ写す・直す（向きは理由に書く）。中身がそろうまで出続ける。--ref が要る
                                      未定             決め直すまで出続ける。--ref が要る
                                      入れない         出さない。両側にある行は、どちらかの中身が変わると戻る
                                      合わせて変えた   出さない（両側にある行だけ）。どちらかの中身が変わると戻る
終了コード:
  0 = 全部の対象を比べ終え、残る行が無い（decide は書けた）
  1 = 全部の対象を比べ終え、残る行がある
  2 = 入力か設定の誤り（list では比べる前に決まる誤りだけ。decide では、--row がどの行にも当たらない時も）
  3 = 比べられない対象がある、git の失敗か時間切れ、想定外の例外。decide は何も書かない
「残り 0」と出すのは 0 の時だけ。

行の ID: both:<こちらのパス>（両側にあって中身が違う）・own:<パス>（こちらだけ）・target:<パス>（対象だけ）。
パスの代わりに KH-xxxx（knowhow の決まり）も入る。末尾が / の行はフォルダ（相手に無い skill と、_shared の下のフォルダ）。
比べる物: 両側の HEAD の、.claude/skills・hooks・agents・rules、.claude 直下の *.json（*.local.json は除く）、CLAUDE.md、AGENTS.md と、
下の pairs に書いた file。改行の違いは見ない。このリポジトリ専用の台帳（local_propagation.py の NOT_PORTABLE）は、こちらの側から除く。
決まりは、番号も文も同じなら同じ物とみなす。番号が同じで文の違う物は、pairs に書かなければ別の決まりとして 2 行で出す。

決めの file: .claude/local-diff.json（gitignore。main の作業ツリーに 1 つ。schema は local-diff/v1）。
targets.<git のルートの lt.norm_key> の下に、手で書く pairs（[{own, target, reason}]。名前や番号の違う file・決まりの組。
選択の記録の path_map の組も、自動では組にしないので、ここに手で書く）と ignore（[{row, reason}]。中身を repo ごとに決める
both: の行）、decide だけが書く decisions を持つ。decide は、その対象でもう行の無い古い決めを消す。
対象の選択の記録（.claude/harness-selection.json）で選んでいない要素の物は、決めなくても出さず、件数だけを出す。

見つけられない物:
  - 未 commit の変更（HEAD だけを見る）。3 の対象の中身。
  - 「入れない」と決めた片方だけの行（skill を含む）の中身の変化。有無しか見ないので、後で良くなっても出ない
    （_shared の下のフォルダだけは、file の増減で戻る）。
  - 根拠の列は、名前を変える前の版と、merge の commit だけにある版をたどらない。
  - 比べる範囲の外へ写した物の差。選択の記録の path_map にある組も、pairs に手で書くまで出ない。
  - 間に decide を挟まずに消えて戻った行。前の「入れない」などの決めがまだ残っていて、隠れることがある。
  - 2 つの session が同時に decide すると後の方だけが残る。消えた決めの行は次の list にまた出る。
対象の HEAD の中身は信頼しない: 実行せず、git の引数にせず、行を乱す文字を \\uXXXX に替えて出し、書く先は決めの file だけ。
Python 3.8 以上・標準ライブラリのみ。試験: .claude/hooks/test_local_diff.py
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict, namedtuple
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import local_targets as lt  # noqa: E402
from local_propagation import NOT_PORTABLE, shown  # noqa: E402

SCHEMA = "local-diff/v1"
REL = ".claude/local-diff.json"
SKILLS = ".claude/skills/"
SHARED = SKILLS + "_shared/"
SCOPE_DIRS = (SKILLS, ".claude/hooks/", ".claude/agents/", ".claude/rules/")
SCOPE_FILES = ("CLAUDE.md", "AGENTS.md")
PATHSPEC = (*SCOPE_DIRS, *SCOPE_FILES, ":(glob).claude/*.json")
KNOWHOW = ".claude/knowhow.json"
SELECTION = ".claude/harness-selection.json"
PROVENANCE = SKILLS + "agent-harness-bootstrap/provenance.json"
RULE_ID = re.compile(r"KH-[0-9]+")
GIT_TIMEOUT_SEC = 60  # 過去の版の読み出しは local_propagation.py の 10 秒では足りない
PREFIX = "local-diff: "
NOTICE = "この出力には対象の名前とパスが入る。端末だけで見て、台帳・docs・commit の文・PR に貼らない。"

UNDECIDED, PUT, OPEN, SKIP, ADAPTED = "決めていない", "入れる", "未定", "入れない", "合わせて変えた"
SETTLED, IGNORED = "記録で決定済み", "比べない一覧"
STATES = (PUT, OPEN, SKIP, ADAPTED)
CHANGED = "決めた後に変わった"
OWN_PAST, TARGET_PAST, NO_PAST = "こちらの過去の版と同じ", "対象の過去の版と同じ", "どちらでもない"

Row = namedtuple("Row", "id state own_hash target_hash basis reason ref changed", defaults=(None, None, "", "", "", False))


class UsageError(Exception):
    """入力か設定の誤り（終了コード 2）。"""


class CannotCompare(Exception):
    """比べられない（終了コード 3）。git の失敗と時間切れを含む。"""


# ---------- 純粋な関数 ----------
def digest(data):
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def in_scope(path):
    if path.startswith(SCOPE_DIRS) or path in SCOPE_FILES:
        return True
    return bool(re.fullmatch(r"\.claude/[^/]+\.json", path)) and not path.endswith(".local.json")


def parents(path):
    """path を含むフォルダ（末尾 /）を上から順に返す。"""
    parts = path.split("/")
    return ["/".join(parts[:i]) + "/" for i in range(1, len(parts))]


def folder_of(path, other_dirs):
    """片方だけの file を 1 行にまとめるフォルダ。まとめない file は None。"""
    if path.startswith(SHARED):
        return next((d for d in parents(path)[3:] if d not in other_dirs), None)
    if path.startswith(SKILLS):
        return next((d for d in parents(path)[2:3] if d not in other_dirs), None)
    return None


def single_rows(side, left, other, settled):
    """片方だけの物の行。left は相手の無い ID、other は相手の側の全部の ID。"""
    other_dirs = {d for p in other for d in parents(p)}
    groups = defaultdict(list)
    for p in left:
        groups[folder_of(p, other_dirs) or p].append(p)
    rows = []
    for name, members in groups.items():
        mark = None
        if name.startswith(SHARED) and name.endswith("/"):
            mark = digest("\n".join(sorted(members)).encode("utf-8"))
        state = SETTLED if settled.issuperset(members) else UNDECIDED
        rows.append(Row(f"{side}:{name}", state, *((mark, None) if side == "own" else (None, mark))))
    return rows


def judged(row, conf):
    """決めの file の中身を行に当てる。"""
    if row.id in {i["row"] for i in conf.get("ignore", [])}:
        return row._replace(state=IGNORED)
    d = conf.get("decisions", {}).get(row.id)
    if d is None:
        return row
    same = (d["own_hash"], d["target_hash"]) == (row.own_hash, row.target_hash)
    return row._replace(state=d["as"], reason=d["reason"], ref=d["ref"] or "",
                        changed=d["as"] in (SKIP, ADAPTED) and not same)


def compare(own, target, past, conf, settled):
    """own・target は {パスか KH-xxxx: hash}、past は (こちら, 対象) の {パス: 過去の版の hash の集合}、conf は決めの file の
    対象 1 件、settled は選択の記録で決定済みのこちらのパスの集合。消えている行も含めた全部の行を返す。"""
    mate = {p["own"]: p["target"] for p in conf.get("pairs", [])}
    taken = set(mate.values())
    for k in own:
        if k in target and k not in mate and k not in taken and (own[k] == target[k] or not RULE_ID.fullmatch(k)):
            mate[k] = k
    rows = []
    for o, t in mate.items():
        if own[o] == target[t]:
            continue
        basis = "・".join(text for text, hit in ((OWN_PAST, target[t] in past[0].get(o, ())),
                                                (TARGET_PAST, own[o] in past[1].get(t, ()))) if hit)
        rows.append(Row(f"both:{o}", UNDECIDED, own[o], target[t],
                        "" if RULE_ID.fullmatch(o) else basis or NO_PAST))
    rows += single_rows("own", set(own) - set(mate), target, settled)
    rows += single_rows("target", set(target) - set(mate.values()), own, frozenset())
    return [judged(r, conf) for r in sorted(rows)]


def is_left(row):
    return row.changed or row.state in (UNDECIDED, PUT, OPEN)


def decision(row, state, reason, ref, at):
    return {"as": state, "reason": reason, "ref": ref, "own_hash": row.own_hash, "target_hash": row.target_hash, "at": at}


def settled_paths(paths, elements, selections):
    """paths のうち、選択の記録で選んでいないと分かる要素だけが持つ物。選んだ要素と、記録に行の無い要素の物は入れない。"""
    out, keep = set(), set()
    for e in elements:
        sel = selections.get(e["id"])
        skills = set(e.get("skills") or [])
        if sel is None:
            chosen = skills
        else:
            chosen = set(sel.get("skills", skills)) if sel["selected"] else set()
        for s in skills:
            (keep if s in chosen else out).add(f"{SKILLS}{s}/")
        (out if sel is not None and not sel["selected"] else keep).update(e.get("files") or [])
    return {p for p in paths if out & {p, *parents(p)} and not keep & {p, *parents(p)}}


# ---------- HEAD の JSON の中身 ----------
def parse_json(data, what):
    try:
        return json.loads(data.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise CannotCompare(f"{what} の JSON が読めない")


def rules_of(data):
    """knowhow.json の中身から {KH-xxxx: 文の hash}（retired は除く）。"""
    raw = parse_json(data, KNOWHOW)
    entries = raw.get("entries") if isinstance(raw, dict) else None
    ok = isinstance(entries, list) and all(
        isinstance(e, dict) and isinstance(e.get("id"), str) and RULE_ID.fullmatch(e["id"])
        and isinstance(e.get("statement"), str) for e in entries)
    if not ok or len({e["id"] for e in entries}) != len(entries):
        raise CannotCompare(f"{KNOWHOW} の形が違う")
    return {e["id"]: digest(e["statement"].encode("utf-8", "surrogatepass"))
            for e in entries if e.get("status") != "retired"}


def selections_of(data):
    raw = parse_json(data, SELECTION)
    sel = raw.get("selections") if isinstance(raw, dict) else None
    if not isinstance(sel, dict) or not all(
            isinstance(x, dict) and isinstance(x.get("selected"), bool) and isinstance(x.get("skills", []), list)
            and all(isinstance(s, str) for s in x.get("skills", [])) for x in sel.values()):
        raise CannotCompare(f"選択の記録（{SELECTION}）の形が違う")
    return sel


# ---------- git の読み出し ----------
def git(cwd, *args, stdin=None, ok=(0,)):
    try:
        p = subprocess.run(["git", *args], cwd=str(cwd), input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
                           capture_output=True, timeout=GIT_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        raise CannotCompare(f"git {args[0]} が {GIT_TIMEOUT_SEC} 秒で終わらない")
    except (OSError, ValueError) as e:
        raise CannotCompare(f"git を起動できない（{type(e).__name__}）")
    if p.returncode not in ok:
        raise CannotCompare(f"git {args[0]} が失敗した（exit {p.returncode}）")
    return p


def name_of(raw):
    """git の出した file 名（バイト列）。行を乱す文字はここで替えるので、行の ID にも出力にも残らない。"""
    return shown(raw.decode("utf-8", "backslashreplace"))


def read_blobs(top, shas):
    """{blob の番号: 中身}。番号は標準入力で渡す。"""
    shas = sorted(set(shas))
    out = git(top, "cat-file", "--batch", stdin="".join(s + "\n" for s in shas).encode("ascii")).stdout
    res, pos = {}, 0
    for sha in shas:
        end = out.index(b"\n", pos)
        head = out[pos:end].split()
        if len(head) != 3 or head[1] != b"blob":
            raise CannotCompare("git cat-file が blob を返さない")
        size = int(head[2])
        res[sha] = out[end + 1:end + 1 + size]
        pos = end + 1 + size + 1
    return res


def read_head(top, extra):
    """HEAD の、比べる範囲と extra（組に書いたパス）の {パス: 中身}。"""
    ids = {}
    for item in git(top, "ls-tree", "-r", "-z", "--full-tree", "HEAD").stdout.split(b"\0")[:-1]:
        meta, raw = item.split(b"\t", 1)
        path = name_of(raw)
        if in_scope(path) or path in extra:
            kind, sha = meta.split()[1:3]
            if kind != b"blob":
                raise CannotCompare(f"file でない物（submodule）がある: {path}")
            ids[path] = sha.decode("ascii")
    blobs = read_blobs(top, ids.values())
    return {p: blobs[s] for p, s in ids.items()}


def tree_of(files):
    tree = {p: digest(b) for p, b in files.items()}
    if KNOWHOW in files:
        tree.update(rules_of(files[KNOWHOW]))
    return tree


def read_past(top, wanted, extra):
    """HEAD までの commit にある wanted のパスの {パス: 中身の hash の集合}。"""
    specs = [*PATHSPEC, *(f":(literal){p}" for p in sorted(extra))]
    out = git(top, "log", "--format=", "--raw", "--no-abbrev", "--no-renames", "-z", "HEAD", "--", *specs).stdout
    ids, meta = defaultdict(set), None
    for tok in out.split(b"\0"):
        if meta is None:
            m = re.fullmatch(rb"\s*:\d+ \d+ ([0-9a-f]+) ([0-9a-f]+) [A-Z]", tok)
            meta = m.groups() if m else None
            continue
        path = name_of(tok)
        if path in wanted:
            ids[path].update(s.decode("ascii") for s in meta if s.strip(b"0"))
        meta = None
    if not ids:
        return {}
    blobs = read_blobs(top, set().union(*ids.values()))
    return {p: {digest(blobs[s]) for s in shas} for p, shas in ids.items()}


# ---------- 対象 1 件 ----------
def target_top(path):
    """対象の git のルート。git が無視するフォルダなら None。それ以外でルートと違えば CannotCompare。"""
    here = lt.norm_key(path)
    if not Path(here).is_dir():
        raise CannotCompare("フォルダが無い")
    top = git(here, "rev-parse", "--show-toplevel").stdout.decode("utf-8", "replace").strip()
    if lt.norm_key(top) == here:
        return here
    if git(here, "check-ignore", "-q", ".", ok=(0, 1)).returncode == 0:
        return None
    raise CannotCompare("git のルートでない")


def rows_of(root, path, conf_all):
    """対象 1 件の (決めの file のキー, 全部の行)。git の管理の外なら None。"""
    top = target_top(path)
    if top is None:
        return None
    conf = conf_all["targets"].get(top, {})
    pairs = [p for p in conf.get("pairs", []) if not RULE_ID.fullmatch(p["own"])]
    extra = {p["own"] for p in pairs}, {p["target"] for p in pairs}
    files = read_head(root, extra[0]), read_head(top, extra[1])
    own, target = tree_of(files[0]), tree_of(files[1])
    for p in NOT_PORTABLE:
        own.pop(p, None)
    for p in conf.get("pairs", []):
        if p["own"] not in own or p["target"] not in target:
            raise CannotCompare(f"pairs の指す物が、比べる物の中に無い: {p['own']} と {p['target']}")
    settled = set()
    if SELECTION in files[1] and PROVENANCE in files[0]:
        settled = settled_paths(own, parse_json(files[0][PROVENANCE], PROVENANCE)["elements"],
                                selections_of(files[1][SELECTION]))
    past = {}, {}
    differ = [r.id[len("both:"):] for r in compare(own, target, past, conf, settled)
              if r.basis and r.state != IGNORED]
    if differ:
        mate = {p["own"]: p["target"] for p in pairs}
        past = (read_past(root, set(differ), extra[0]),
                read_past(top, {mate.get(p, p) for p in differ}, extra[1]))
    return top, compare(own, target, past, conf, settled)


# ---------- 決めの file ----------
def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _conf_error(raw):
    """形の誤りの場所（無ければ None）。"""
    if not isinstance(raw, dict) or raw.get("schema") != SCHEMA:
        return f"schema が {SCHEMA} でない"
    if not isinstance(raw.get("targets"), dict):
        return "targets が object でない"
    for key, entry in raw["targets"].items():
        at = f"targets[{key}]"
        if key != lt.norm_key(key):
            return f"{at}: キーの形が違う。正しいキー（JSON の \\ は 2 つ重ねる）: {lt.norm_key(key)}"
        if not isinstance(entry, dict) or not set(entry) <= {"pairs", "ignore", "decisions"}:
            return f"{at}: 使えるのは pairs・ignore・decisions だけ"
        pairs, ignore, decisions = entry.get("pairs", []), entry.get("ignore", []), entry.get("decisions", {})
        if not isinstance(pairs, list) or not isinstance(ignore, list) or not isinstance(decisions, dict):
            return f"{at}: pairs・ignore は配列、decisions は object"
        for i, p in enumerate(pairs):
            if not isinstance(p, dict) or set(p) != {"own", "target", "reason"} or not all(map(_text, p.values())):
                return f"{at}.pairs[{i}]: own・target・reason の 3 つの文が要る"
            if bool(RULE_ID.fullmatch(p["own"])) != bool(RULE_ID.fullmatch(p["target"])):
                return f"{at}.pairs[{i}]: パスと KH-xxxx は組にできない"
        for side in ("own", "target"):
            if len({p[side] for p in pairs}) != len(pairs):
                return f"{at}.pairs: 同じ {side} が 2 つの組にある"
        for i, x in enumerate(ignore):
            if not isinstance(x, dict) or set(x) != {"row", "reason"} or not all(map(_text, x.values())) \
                    or not x["row"].startswith("both:"):
                return f"{at}.ignore[{i}]: both: の row と reason が要る"
        for row, d in decisions.items():
            where = f"{at}.decisions[{row}]"
            if not isinstance(d, dict) or set(d) != {"as", "reason", "ref", "own_hash", "target_hash", "at"}:
                return f"{where}: 欄が違う"
            if d["as"] not in STATES:
                return f"{where}: 知らない状態"
            if not _text(d["reason"]) or not (d["ref"] is None or _text(d["ref"])):
                return f"{where}: reason か ref が空"
            why = decision_error(row, d["as"], d["ref"])
            if why:
                return f"{where}: {why}"
    return None


def decision_error(row, state, ref):
    if state in (PUT, OPEN) and not ref:
        return f"「{state}」には課題（ref）が要る"
    if state == ADAPTED and not row.startswith("both:"):
        return f"「{ADAPTED}」は両側にある行だけに使える"
    return None


def load_conf(path):
    if not path.exists():
        return {"schema": SCHEMA, "targets": {}}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        raise UsageError(f"{REL} の JSON が読めない")
    err = _conf_error(raw)
    if err:
        raise UsageError(f"{REL} の形が違う: {err}")
    return raw


def load_paths(main_root, wanted):
    """local-targets.json の対象のパス。wanted があればその 1 件だけ。"""
    cfg, errs, raw = lt.load(main_root)
    if errs:
        raise UsageError("; ".join(lt.masked_errors(errs, raw)))
    paths = [t["path"] for t in cfg["targets"]] if cfg else []
    if not paths:
        raise UsageError(f"{lt.REL} が無いか、対象が無い（対象は利用者に聞く）")
    if wanted is None:
        return paths
    hit = [p for p in paths if lt.norm_key(p) == lt.norm_key(wanted)]
    if not hit:
        raise UsageError(f"--target が {lt.REL} の対象に当たらない: {wanted}")
    return hit[:1]


# ---------- 命令 ----------
def line_of(row):
    state = f"{row.state}・{CHANGED}" if row.changed else row.state
    why = shown(row.reason) + (f"（{shown(row.ref)}）" if row.ref else "")
    return "\t".join((state, row.id, row.basis or "-", why or "-"))


def cmd_list(root, conf_path, paths):
    conf = load_conf(conf_path)
    left, failed = 0, False
    for path in paths:
        try:
            res = rows_of(root, path, conf)
        except CannotCompare as e:
            sys.stderr.write(f"比べられない: {shown(path)} {shown(e)}\n")
            failed = True
            continue
        if res is None:
            print(f"比べない: {shown(path)}（git の管理の外）")
            continue
        rows = res[1]
        out = [r for r in rows if is_left(r)]
        left += len(out)
        print(f"== {shown(path)}")
        for r in out:
            print(line_of(r))
        print(f"-- 出した行 {len(out)}・{SETTLED} {sum(r.state == SETTLED for r in rows)}"
              f"・{IGNORED} {sum(r.state == IGNORED for r in rows)}")
    if failed:
        print("比べられない対象がある（stderr）。残りは数え終えていない")
        return 3
    print(f"残り {left}")
    return 1 if left else 0


def cmd_decide(root, conf_path, path, ids, state, reason, ref):
    if not _text(reason) or not (ref is None or _text(ref)):
        raise UsageError("--reason と --ref は空にできない")
    ids = list(dict.fromkeys(ids))
    for i in ids:
        why = decision_error(i, state, ref)
        if why:
            raise UsageError(f"{i}: {why}")
    res = rows_of(root, path, load_conf(conf_path))
    if res is None:
        raise UsageError("この対象は git の管理の外なので比べない")
    key, rows = res[0], {r.id: r for r in res[1]}
    for i in ids:
        if i not in rows:
            raise UsageError(f"--row がどの行にも当たらない: {i}")
        if rows[i].state in (SETTLED, IGNORED):
            raise UsageError(f"{i} は「{rows[i].state}」なので、ここでは決めない")
    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conf = load_conf(conf_path)  # 比べる間に別の session が書いた決めを残すため、書く直前に読み直す
    entry = conf["targets"].setdefault(key, {})
    kept = {i: d for i, d in entry.get("decisions", {}).items() if i in rows}  # もう行の無い決めは消す
    entry["decisions"] = {**kept, **{i: decision(rows[i], state, reason, ref, at) for i in ids}}
    lt.atomic_write(conf_path, json.dumps(conf, ensure_ascii=False, indent=1) + "\n")
    print(f"{len(ids)} 行を「{state}」と書いた")
    return 0


class Parser(argparse.ArgumentParser):
    def error(self, message):
        sys.stderr.write(f"{PREFIX}{shown(message)}\n")
        sys.exit(2)


def main(argv=None, root=None):
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = Parser(prog="local_diff.py", description="端末ローカルの対象との差の一覧と、行ごとの決め")
    sub = ap.add_subparsers(dest="cmd", required=True, parser_class=Parser)
    ls = sub.add_parser("list")
    ls.add_argument("--target")
    de = sub.add_parser("decide")
    de.add_argument("--target", required=True)
    de.add_argument("--row", required=True, action="append")
    de.add_argument("--as", dest="state", required=True, choices=STATES)
    de.add_argument("--reason", required=True)
    de.add_argument("--ref")
    a = ap.parse_args(argv)
    root = Path(root) if root else HERE.parent.parent
    try:
        print(NOTICE)
        common = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.decode("utf-8", "replace")
        main_root = Path(common.strip()).parent
        paths = load_paths(main_root, a.target)
        if a.cmd == "list":
            return cmd_list(root, main_root / REL, paths)
        return cmd_decide(root, main_root / REL, paths[0], a.row, a.state, a.reason, a.ref)
    except UsageError as e:
        sys.stderr.write(f"{PREFIX}{shown(e)}\n")
        return 2
    except CannotCompare as e:
        sys.stderr.write(f"{PREFIX}{shown(e)}\n")
        return 3
    except Exception as e:
        sys.stderr.write(f"{PREFIX}想定外の誤り（{type(e).__name__}）\n")
        return 3


if __name__ == "__main__":
    sys.exit(main())
