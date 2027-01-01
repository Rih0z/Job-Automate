#!/usr/bin/env python3
"""local_propagation.py — 改善を端末ローカルの対象（gitignore した .claude/local-targets.json）へ反映したかを記録し、
記録の無いまま session を終えようとしたら止める（CR-102・KH-0021）。

命令:
  status [--json] [--root R]          対象ごとの基準の状態と未反映の commit を出す（書き換えない）。文の時は commit ごとに、変えた
                                    要素の名前（.claude/skills/<名前> など）を 3 個まで添える（rev.8。取れない時は sha だけ）
  record --target P --source C [--source C2 ...] (--target-commit T | --not-applicable "理由") [--reset-baseline] [--root R]
                                    反映の記録を .claude/local-propagation.json（gitignore）に足す。1 行は source の
                                    commit 1 つだけを判断した記録（rev.6）。基準（床）は動かさない。基準が無い時と
                                    --reset-baseline の時だけ、source（1 つだけ）を床に置き、floor_at を書く
  hook stop [--root R]                Stop の hook（stdin に hook の入力）。この session が作った移植できる要素の
                                    commit に記録が無ければ {"decision":"block"} を出す。この session が作ったと確かめられない
                                    commit（開始後のもの）は止めずに systemMessage で知らせる（rev.7・rev.7.4）。既にある記録だけで
                                    止めると決まらない時は、入力の transcript_path の transcript から commit の出力の行を
                                    拾い直して commits file に足してから決める（rev.7.5・rev.9。負荷で PostToolUse の hook が
                                    時間切れで中断され、記録が落ちた物を戻す）。
                                    1 回止めた後（stop_hook_active が真）は、もう止めない。この session の commit に記録が
                                    無いままなら systemMessage で知らせ、残りが無ければ何も出さない。commits file が無いか
                                    空の時は、調べずに終わる（CR-247）
  hook session-start [--root R]       SessionStart の hook。開始時刻を書き、前からある未反映を stdout で知らせる。
                                    git の時間切れ・想定外の誤りで検査できなかった時も stdout の 1 行で知らせる
                                    （終了コード 0 の hook の stderr は Claude に見えない。CR-247）
  hook post-tool [--root R]           PostToolUse・PostToolUseFailure の hook。この session のツールが実行した commit の
                                    出力（[<branch> <sha>] の行）から sha を取り、.tmp/local-propagation/commits-<id>.txt
                                    に足す（rev.7。Stop はここにある commit だけで止める）

--root を省いた時は CLAUDE_PROJECT_DIR、無ければこの script の 2 つ上（hook の案内する命令は --root を書かない）。
置き場: 設定（local-targets.json・local-propagation.json）は main の作業ツリー（main_root）、
開始時刻の file と git の HEAD は --root（worktree ならその worktree）。
終了コード: status・record は 0 = 成功、2 = 入力・設定の誤り（stderr の先頭に "local-propagation: "）、3 = 想定外の例外、または git の timeout
（status の要素の名前を取る git の timeout・失敗だけは 0 のままで、stderr に 1 行出して sha だけを出す）。
hook は常に 0。
試験の継ぎ目: LOCAL_PROPAGATION_TEST_RAISE=1 で処理の始めに RuntimeError を起こす（本番では設定しない）。
モジュールの属性 GIT_CMD・GIT_TIMEOUT_SEC（git() が呼ぶたびに読む。試験は mock.patch.object で差し替える）。
Python 3.8 以上・標準ライブラリのみ。git 2.31 以上。対象のパスは伏せない（反映の作業の道具なので。出す先は端末ローカル）。
移植できる要素の範囲: 定数 PORTABLE の下で、NOT_PORTABLE（このリポジトリ専用の台帳など）を除く。移植先で範囲が
違う時は、この 2 つの定数を書き換える。
未反映 = 床（synced）より後の範囲の commit のうち、記録の行（source）が無いもの。別の session の commit も数える。
Stop が止めるのは、そのうち commits-<id>.txt にある（この session が作った）もの。限界（rev.7）: 帰属するのは
Bash・PowerShell のツールで、コマンドに commit・cherry-pick・revert の語があり、出力に [<branch> <sha>] の行が出た
commit だけ（コマンドに commit の語が無い・出力に commit の行が出ない commit〈-q・出力を捨てたもの・スクリプトや
別名の中・rebase・merge〉は帰属せず、開始後のものは知らせになる）。開始時刻の file が読める時は、開始時刻より前の
committer の時刻の commit を記録しない（GIT_COMMITTER_DATE を過去にした commit や時計のずれでは自分の commit も
記録されず、開始時刻より前なので Stop は止めも知らせもしない）。別の session の sha が commits-<id>.txt に入ると、その session が record するか
運用者が判断する（その行を消すか、担当として record する）まで止まる。PostToolUse の入口を登録しない時は、帰属は
Stop の拾い直し（下）だけになり、それが空・失敗・予算切れの時は Stop は知らせるだけになる。
拾い直し（rev.7.5・rev.9）: 既にある記録だけで止めると決まらない回に、Stop は transcript の Bash・PowerShell の
tool_use（コマンドに commit の語）の結果から [<branch> <hex>] の hex を拾い、post-tool と同じ確かめを通った物を commits file に足す。transcript から取り出すのは hex だけで、
ほかの中身はどこにも出さない。時間の予算は RECOVER_BUDGET_SEC（20 秒。期限の前に始めた git の 1 回を足して最大 30 秒）で、
新しい hex から調べる。拾い直しの失敗・予算切れは黙って先へ進む。既にある記録で止めると決まっている回は拾い直さない
（rev.9、CR-203。拾い直しの時間で hook が登録の timeout を超えると、止まるはずの物も通るため）。その回に記録の落ちていた
自分の commit は、確かめられない commit の行に出るだけで、止めた原因の commit を記録した後の、次の応答の終わりの Stop が
拾い直して止める。拾い直しの間に別の所でできた commit と足された反映の記録は、次の Stop で見る。判定の git だけで
timeout を超えた時と、止めると決まっていない回に拾い直しの途中で超えた時は、中断されて通る（次の Stop がもう一度調べる）。
限界（全部の並びは hooks-reference.md）:
transcript の形は Claude Code の内部の形で公式の契約ではない（変わると拾い直しは黙って空になる）。最後の turn の Stop の hook
も中断されると戻らない。subagent の transcript は読まない。開始時刻の file が無い session では拾い直さない。
transcript のパスは、絶対パスで .. の段が無く .jsonl で終わる物だけを開く（usable_transcript。CR-247）。
1 回止めた後の 2 回目の限界（CR-247）: 待ちを増やさないため拾い直さない。1 回目に拾えなかった commit と、1 回目の後に作って
PostToolUse の記録も落ちた commit は、2 回目の知らせに出ない（基準があれば、次の session の始まりの一覧に出る）。
commits file を読めない時も空と同じに扱い、2 回目は何も出さない（1 回目に、確かめられない commit として知らせている）。
設計: .tmp/work/cr102/design.md（rev.5）と .tmp/work/cr102/stage2/record-v2/design-rev6.md（rev.6〜6.5）と
.tmp/work/cr102/stage2/stop-attribution/design.md（rev.7）と .tmp/work/cr102/stage2/register-hooks/plan.md §3
（rev.7.4）と .tmp/work/cr102/stage2/transcript-recovery/design.md（rev.7.5）と .tmp/work/CR-117/design.md（rev.8）と
.tmp/work/CR-247/d456/design.md（2 回目の知らせ・会話の始まりの知らせ・transcript のパス）と
.tmp/work/CR-203x/design-v4.md（rev.9。どれも端末ローカル）。
試験: .claude/hooks/test_local_propagation.py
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
NOT_PORTABLE = (".claude/skills/_shared/compliance-status.json",  # provenance.json で repo-specific・portable: false
                ".claude/skills/_shared/scripts/check_compliance_status.py",
                ".claude/skills/_shared/scripts/test_check_compliance_status.py",
                ".claude/skills/_shared/compliance-roadmap.md")
STATUS_CMD = "python .claude/hooks/local_propagation.py status"
AGAIN_NOTICE = ("この session が作った移植できる要素の commit に反映の記録が無いまま終わる（1 回止めた後なので、もう止めない）。"
                f"状態と直し方は次の命令で確かめる: {STATUS_CMD}")
CHECK_LATER = f"後で確かめる: {STATUS_CMD}"
ISO_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
SHOW_SHAS = 10
STATUSES = ("applied", "not-applicable")
SID_RE = re.compile(r"[A-Za-z0-9_.-]{1,128}")
SHA_RE = re.compile(r"[0-9a-f]{40}")
BAD_CATEGORIES = ("Cc", "Cs", "Zl", "Zp")  # 表示の行を乱す文字（C0・C1 の制御文字・DEL・組になっていないサロゲート・行と段落の区切り）
NAME_CATEGORIES = (*BAD_CATEGORIES, "Cf", "Zs")  # 要素の名前では、字の向きを変える書式の文字と、名前の区切りに見える空白も置き換える
PRUNE_SEC = 7 * 86400
GIT_CMD = ["git"]
GIT_TIMEOUT_SEC = 10  # PORTABLE の git log は 473 commit で 0.46 秒（2026-12-03）。その 20 倍の余裕
# rev.7.5: Stop で transcript から拾い直す時間の予算。期限の前に始めた git の 1 回（GIT_TIMEOUT_SEC）を足して最大 30 秒。
# 負荷の無い時の実測（50MB の transcript の読みで 3.6 秒）の 5 倍余りで、Stop の timeout 60 秒のうち 30 秒を、
# 先に済ませる対象ごとの調べなどに残す。止めると決まっている回は拾い直さないので 0 秒（rev.9）
RECOVER_BUDGET_SEC = 20
SHELL_TOOLS = ("Bash", "PowerShell")
PREFIX = "local-propagation: "
_CHOICE = '(--target-commit <対象の commit> | --not-applicable "<何を見て当てはまらないと判断したか>")'
RECORD_HINT = ('python .claude/hooks/local_propagation.py record --target "{path}" --source <未反映の commit> '
               '[--source <未反映の commit> ...] ' + _CHOICE)
BASELINE_HINT = 'python .claude/hooks/local_propagation.py record --target "{path}" --source HEAD ' + _CHOICE
RESET_HINT = ('python .claude/hooks/local_propagation.py record --target "{path}" --source HEAD '
              '--not-applicable "<理由>" --reset-baseline')
RESET_KEEP_HINT = ('python .claude/hooks/local_propagation.py record --target "{path}" --source {synced} '
                   '--not-applicable "<理由>" --reset-baseline')
OWN_ONLY = ("この session が作ったと確かめた commit だけで止める。確かめられない commit は、この session が作った物なら"
            "反映して record し、別の session の物は代わりに record しない"
            "（その session が record する。誰も判断しない時は運用者に判断を求める）")
UNSURE = ("確かめられないのは、コマンドに commit の語が無い・出力に commit の行が出ない commit"
          "（-q・出力を捨てたもの・スクリプトや別名の中・rebase・merge など）")
OTHERS_NOTICE = ("この session が作ったと確かめられない移植できる要素の commit に反映の記録が無い"
                 "（止めない。この session が作った物なら反映して record する。別の session の物は代わりに record せず、"
                 "その session が record する。誰も判断しない時は運用者に判断を求める）")
OTHER_LINE = ("  - この session が作ったと確かめられない commit（止めない。この session が作った物なら record する）: "
              "{path}: {n} 件（{shas}）")
COMMIT_WORD_RE = re.compile(r"\b(commit|cherry-pick|revert)\b")
COMMIT_LINE_RE = re.compile(r"^\[[^\]\n]* ([0-9a-f]{7,40})\]", re.M)
NOT_RECORDED = "この session の commit を記録できなかった（{why}）。Stop はその commit で止めず、知らせるだけになる"
MORE = "ほか {n} 件（status で全件）"
MORE_PLAIN = "ほか {n} 件"  # 基準が ok でない時（status は sha を並べない）
SHOW_ELEMS = 3  # 2026-12-25 の実データで、181 commit の 77% は要素が 3 個以下
ELEM_MORE = "ほか {n}"
NAMES_FAILED = "対象: {path}: 変えた要素の名前を取れなかったので sha だけを出す"
SAME_SEC = "床の行を 1 つに決められない（同じ秒の記録）"
ONE_SOURCE = "基準を作る record は --source を 1 つにする"


class UsageError(Exception):
    pass


class BudgetOver(Exception):
    """拾い直しの時間の予算を使い切った（rev.7.5）。"""


def _now():
    return time.monotonic()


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
    return p.returncode, p.stdout.strip("\n")  # 空白の類は落とさない（file 名の末尾の字かもしれない）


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
def shown(text, categories=BAD_CATEGORIES):
    """外から来た文字列（記録のファイル・git の file 名）を誤りの文・表示に入れる前に、categories に当たる文字を
    「バックスラッシュ + u + 16 進 4 桁」（U+FFFF より上は「バックスラッシュ + U + 16 進 8 桁」）に置き換える。"""
    return "".join(ch if unicodedata.category(ch) not in categories
                   else ("\\u%04x" if ord(ch) <= 0xffff else "\\U%08x") % ord(ch) for ch in str(text))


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
        if "floor_at" in e and not (isinstance(e["floor_at"], str) and ISO_RE.fullmatch(e["floor_at"])):
            errs.append(f"{shown(k)}: floor_at が ISO8601（YYYY-MM-DDTHH:MM:SSZ）でない")
        log = e.get("log", [])
        if not isinstance(log, list):
            errs.append(f"{shown(k)}: log が配列でない")
            continue
        for i, row in enumerate(log, 1):
            if not isinstance(row, dict) or set(row) != {"source", "status", "target_commit", "reason", "at"}:
                errs.append(f"{shown(k)}: log #{i} の欄が違う")
            elif not (isinstance(row["source"], str) and SHA_RE.fullmatch(row["source"])):
                errs.append(f"{shown(k)}: log #{i} の source が 40 桁の sha でない")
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


def usable(proj, rev):
    """rev を 40 桁に解決でき、HEAD の祖先か HEAD 自身なら 40 桁を、そうでなければ None を返す。"""
    head = resolve(proj, "HEAD")
    sha = resolve(proj, rev) if rev else None
    return sha if sha and head and is_ancestor(proj, sha, head) else None


def floor_rows(entry):
    fa = entry.get("floor_at")
    return [r for r in entry.get("log") or [] if fa and r.get("at") == fa]


def base_state(proj, entry):
    """none / ok / broken。entry は記録の対象 1 件の dict。
    ok = synced が HEAD の祖先か自身で、floor_at があり、source == synced かつ at == floor_at の行が 1 つ以上ある（rev.6.2）。"""
    synced = entry.get("synced")
    if not synced:
        return "none"
    if not usable(proj, synced):
        return "broken"
    if not any(r.get("source") == synced for r in floor_rows(entry)):
        return "broken"
    return "ok"


def reset_hint(proj, entry, path):
    """broken の時の回復の案内（rev.6.4）。1 床の行が 1 つ残る（synced の書き換え）→ 元の床、2 floor_at が無い（rev.5 の記録）
    → 今の synced、3 それ以外 → --source HEAD。床の行が同じ秒で 2 つ以上あり、
    synced がそのどの source とも違うなら、3 に注記を添える（同じなら、壊れの理由は synced が HEAD の祖先でないこと）。"""
    if entry.get("floor_at"):
        rows = floor_rows(entry)
        if len(rows) == 1:
            src = usable(proj, rows[0].get("source"))
            if src:
                return RESET_KEEP_HINT.format(path=path, synced=src)
        elif len(rows) >= 2:
            note = "" if any(r.get("source") == entry.get("synced") for r in rows) else f"（{SAME_SEC}）"
            return RESET_HINT.format(path=path) + note
    else:
        src = usable(proj, entry.get("synced"))
        if src:
            return RESET_KEEP_HINT.format(path=path, synced=src)
    return RESET_HINT.format(path=path)


def _pathspec():
    return ["--", *PORTABLE, *(f":(exclude){p}" for p in NOT_PORTABLE)]


def portable_commits(proj, since=None):
    rng = f"{since}..HEAD" if since else "HEAD"
    rc, out = git(proj, "log", "--format=%H %ct", rng, *_pathspec())
    if rc != 0:
        return []
    res = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].isdigit():
            res.append((parts[0], int(parts[1])))
    return res


def judged(entry):
    return {r.get("source") for r in entry.get("log") or []}


def elements_from_log(text):
    """git log --format=@%H --name-only の出力から {sha: [要素の名前]}。名前は PORTABLE の接頭辞の次の 1 階層。
    U+2028 などの入った file 名で行を割らないよう、改行文字だけで割る。git が " で囲んだ名前は、中のエスケープを残す。"""
    res, names = {}, None
    for line in text.split("\n"):
        if line.startswith("@"):
            names = res.setdefault(line[1:], [])
            continue
        if line.startswith('"'):
            line = line[1:-1]
        for pre in PORTABLE:
            if names is not None and line.startswith(pre):
                name = pre + line[len(pre):].split("/", 1)[0]
                if name not in names:
                    names.append(name)
    return res


def elements(proj, since):
    """since より後の commit の {sha: [要素の名前]}。git の失敗・時間切れは None（名前は添え物なので status を止めない）。"""
    try:
        rc, out = git(proj, "log", "--no-renames", "--format=@%H", "--name-only", f"{since}..HEAD", *_pathspec())
    except GitTimeout:
        return None
    return elements_from_log(out) if rc == 0 else None


def detail_line(sha, names):
    parts = [f"  - {sha[:8]}", *(shown(n, NAME_CATEGORIES) for n in names[:SHOW_ELEMS])]
    if len(names) > SHOW_ELEMS:
        parts.append(ELEM_MORE.format(n=len(names) - SHOW_ELEMS))
    return " ".join(parts)


def short_list(shas, bs="ok"):
    """短い sha の列。基準の状態 bs が ok の時だけ、残りを status で見られると案内する。"""
    s = " ".join(x[:8] for x in shas[:SHOW_SHAS])
    more = MORE if bs == "ok" else MORE_PLAIN
    return s + (f" {more.format(n=len(shas) - SHOW_SHAS)}" if len(shas) > SHOW_SHAS else "")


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
    """記録の行の無い範囲の commit（(sha, epoch) の列）。ok なら床より後だけ。"""
    done = judged(entry)
    commits = portable_commits(proj, entry["synced"]) if bs == "ok" else portable_commits(proj)
    return [(s, t) for s, t in commits if s not in done]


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
        pending = [s for s, _ in candidates(proj, entry, bs)] if bs == "ok" else None
        rows.append({"path": path, "key": key, "base": bs, "synced": entry.get("synced"), "pending": pending,
                     "last": last_of(entry), "error": None, "_entry": entry})
    entries = [r.pop("_entry", None) for r in rows]
    if as_json:
        print(json.dumps({"targets": rows}, ensure_ascii=False))
        return 0
    if not rows:
        print("対象なし（.claude/local-targets.json が無いか、対象が 0 件）")
        return 0
    for r, entry in zip(rows, entries):
        detail = []
        if r["error"]:
            line = f"- 対象: {r['path']}: {r['error']}"
        elif r["base"] == "none":
            line = f"- 対象: {r['path']}: 基準が無いので件数を出さない。記録: {BASELINE_HINT.format(path=r['path'])}"
        elif r["base"] == "broken":
            line = f"- 対象: {r['path']}: 基準が壊れている。回復: {reset_hint(proj, entry, r['path'])}"
        else:
            line = f"- 対象: {r['path']}: 未反映 {len(r['pending'])} 件"
            if r["pending"]:
                names = elements(proj, r["synced"])
                if names is None:
                    sys.stderr.write(PREFIX + NAMES_FAILED.format(path=r["path"]) + "\n")
                detail = [detail_line(s, (names or {}).get(s, [])) for s in r["pending"]]
                detail.append(f"  記録: {RECORD_HINT.format(path=r['path'])}")
        if r["last"]:
            line += f" / 最後の記録: {r['last']['status']}" + (f"（{r['last']['reason']}）" if r["last"]["reason"] else "")
        print(line)
        for d in detail:
            print(d)
    return 0


# ---------- record ----------
def cmd_record(root, target, sources, target_commit, reason, reset):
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
    srcs = []
    for source in sources:
        src = resolve(proj, source)
        if not src:
            raise UsageError("--source をこのリポジトリの commit に解決できない")
        if not head or not is_ancestor(proj, src, head):
            raise UsageError("--source が HEAD の祖先でない")
        srcs.append(src)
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
    elif bs == "broken" and not reset:
        raise UsageError("基準が壊れている。回復: " + reset_hint(proj, entry, target))
    new_floor = bs != "ok"   # none、または broken で --reset-baseline
    if new_floor and len(srcs) > 1:
        raise UsageError(ONE_SOURCE)
    if target_commit is not None:
        top = toplevel(target)
        if not top or not resolve(top, target_commit):
            raise UsageError("--target-commit が対象のリポジトリに無い")
        target_commit = resolve(top, target_commit)
    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for src in srcs:
        entry.setdefault("log", []).append({
            "source": src, "status": "applied" if target_commit else "not-applicable",
            "target_commit": target_commit, "reason": reason, "at": at})
    if new_floor:
        entry["synced"] = srcs[0]
        entry["floor_at"] = at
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


def commits_file(proj, sid):
    return Path(proj) / START_DIR / f"commits-{sid}.txt"


def read_own(proj, sid):
    """この session が作った commit の集合（40 桁の行だけ。書きかけ・壊れた行は捨てる）。無い・読めなければ空。"""
    if not valid_sid(sid):
        return set()
    try:
        text = commits_file(proj, sid).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return set()
    return {x.strip() for x in text.splitlines() if SHA_RE.fullmatch(x.strip())}


def commit_hexes(ev):
    """ev の tool_response と error の中の文字列から、行頭の [<branch> <hex>] の hex を出た順・重複なしで返す。"""
    found, seen = [], set()

    def walk(o):
        if isinstance(o, str):
            for m in COMMIT_LINE_RE.finditer(o):
                if m.group(1) not in seen:
                    seen.add(m.group(1))
                    found.append(m.group(1))
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    for key in ("tool_response", "error"):
        if key in ev:
            walk(ev[key])
    return found


def attribute(proj, sid, started, hexes, deadline=None):
    """hex ごとに、この repo で解決でき、started 以後（None なら確かめない）の commit を commits file に足す。
    deadline が None でない時は、git を呼ぶ前ごとに _now() >= deadline を確かめ、過ぎていたら BudgetOver を起こす。"""
    def check():
        if deadline is not None and _now() >= deadline:
            raise BudgetOver()

    proj = Path(proj)
    found = []
    for h in hexes:
        check()
        sha = resolve(proj, h)
        if sha is None:
            continue
        if started is not None:
            check()
            rc, t = git(proj, "log", "-1", "--format=%ct", sha)
            if rc != 0 or not t.isdigit() or int(t) < started:
                continue
        found.append(sha)
    have = read_own(proj, sid)
    new = [x for x in found if x not in have]
    if new:
        f = commits_file(proj, sid)
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(f, "a", encoding="utf-8", newline="\n") as fh:
            fh.write("".join(x + "\n" for x in new))


def hook_post_tool(root, ev):
    try:
        maybe_raise()
        ti = ev.get("tool_input")
        cmd = ti.get("command") if isinstance(ti, dict) else None
        if not isinstance(cmd, str) or not COMMIT_WORD_RE.search(cmd):
            return None
        sid = ev.get("session_id")
        if not valid_sid(sid):
            return None
        hexes = commit_hexes(ev)
        if not hexes:
            return None
        proj = Path(root)
        attribute(proj, sid, read_started(proj, sid), hexes)
        return None
    except GitTimeout as ex:
        return {"systemMessage": PREFIX + NOT_RECORDED.format(why=ex)}
    except Exception as ex:  # PostToolUse の hook でツールの結果を壊さない
        return {"systemMessage": PREFIX + NOT_RECORDED.format(why=type(ex).__name__)}


def _walk_strings(o, out):
    if isinstance(o, str):
        out.append(o)
    elif isinstance(o, dict):
        for v in o.values():
            _walk_strings(v, out)
    elif isinstance(o, list):
        for v in o:
            _walk_strings(v, out)


def transcript_hexes_from_lines(lines):
    """transcript の行の列から、Bash・PowerShell の commit の語のある tool_use の結果に出た [<branch> <hex>] の hex を、
    重複なしで各 hex の最後に出た位置の順に返す（rev.7.5 §4.1。ファイルにも git にも触れない）。"""
    ids, order = set(), {}
    for line in lines:
        if '"tool_use"' not in line and '"tool_result"' not in line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        msg = o.get("message") if isinstance(o, dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        for c in content:
            if not isinstance(c, dict):
                continue
            if c.get("type") == "tool_use":
                inp = c.get("input")
                cmd = inp.get("command") if isinstance(inp, dict) else None
                if (c.get("name") in SHELL_TOOLS and isinstance(cmd, str) and COMMIT_WORD_RE.search(cmd)
                        and isinstance(c.get("id"), str)):
                    ids.add(c["id"])
            elif c.get("type") == "tool_result" and c.get("tool_use_id") in ids:
                texts = []
                _walk_strings(c.get("content"), texts)
                for text in texts:
                    for m in COMMIT_LINE_RE.finditer(text):
                        order.pop(m.group(1), None)   # 後ろでもう一度出たら後ろの位置に移す
                        order[m.group(1)] = None
    return list(order)


def usable_transcript(path):
    """開いてよい transcript のパスか。絶対パスで、.. の段が無く、拡張子が .jsonl（大文字小文字は問わない）。"""
    return (isinstance(path, str) and os.path.isabs(path) and ".." not in re.split(r"[\\/]", path)
            and path.lower().endswith(".jsonl"))


def transcript_hexes(path, deadline):
    """transcript の file を読む（読み取りだけ）。パスの形が合わない時（usable_transcript）と読めない時は空、
    途中の OSError・期限切れはそこまでに拾った分を返す。期限は行ごとに _now() >= deadline で確かめる。"""
    if not usable_transcript(path):
        return []

    def lines(fh):
        it = iter(fh)
        while _now() < deadline:
            try:
                line = next(it)
            except (StopIteration, OSError):   # 途中の OSError はそこまでの行で終える（解き直さない）
                return
            yield line

    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return transcript_hexes_from_lines(lines(fh))
    except OSError:
        return []


def recover(proj, sid, started, path):
    """Stop の時に transcript から帰属を拾い直す（rev.7.5）。失敗・予算切れは黙って止め、判定は呼び出し元が続ける。"""
    try:
        deadline = _now() + RECOVER_BUDGET_SEC
        hexes = transcript_hexes(path, deadline)
        own = read_own(proj, sid)
        for h in reversed(hexes):
            if any(x.startswith(h) for x in own):
                continue
            attribute(proj, sid, started, [h], deadline)
    except Exception:  # 拾い直しの失敗で既存の判定を巻き込まない（transcript の中身は出さない）
        return


def hook_stop(root, ev):
    again = ev.get("stop_hook_active") is True   # 1 回止めた後。もう止めず、残りがある時だけ知らせる（CR-247）
    try:
        maybe_raise()
        if again and not read_own(Path(root), ev.get("session_id")):
            return None   # この session の記録が空なら残りは無い。対象ごとに数秒掛かる調べを省く
        proj, conf = roots(root)
        targets, err = load_targets(conf)
        if err:
            return {"systemMessage": f"{PREFIX}local-targets.json を読めないので反映の検査をしていない"}
        evaluable = [(p, k) for p, k in targets or [] if k]
        if not evaluable:
            return None
        sid = ev.get("session_id")
        started = read_started(proj, sid)
        state, _serr = load_state(conf)
        corrupt = state is None
        found = []
        for path, key in evaluable:
            entry = {"log": []} if corrupt else state["targets"].get(key, {"log": []})
            bs = "none" if corrupt else base_state(proj, entry)
            found.append((path, entry, bs, candidates(proj, entry, bs)))
        own = read_own(proj, sid)
        # 既にある記録で止めると決まっていれば拾い直さない（拾い直しの時間で hook が時間切れになると、その物も通る。rev.9）
        known = any(x in own for _p, _e, _b, cands in found for x, _t in cands)
        if not known and not again and started is not None and valid_sid(sid):
            recover(proj, sid, started, ev.get("transcript_path"))
            own = read_own(proj, sid)
        rows, n_all = [], 0
        for path, entry, bs, cands in found:
            n_all += len(cands)
            mine = [x for x, _t in cands if x in own]
            others = [x for x in decide(cands, started) if x not in own] if started is not None else []
            rows.append((path, entry, bs, mine, others))
        if again:
            left = [f"\n- 対象: {path}: {len(mine)} 件（{short_list(mine, bs)}）" for path, _e, bs, mine, _o in rows if mine]
            return {"systemMessage": PREFIX + AGAIN_NOTICE + "".join(left)} if left else None
        if not any(r[3] for r in rows):
            if started is None:
                if not n_all:
                    return None
                return {"systemMessage": f"{PREFIX}開始時刻を確かめられないので、この session の commit を確かめていない"
                                         f"（未反映の候補 {n_all} 件）"}
            notes = []
            for path, entry, bs, _mine, others in rows:
                if others:
                    note = f"- 対象: {path}: {len(others)} 件（{short_list(others, bs)}）"
                    if bs == "broken":
                        note += f"。基準が壊れている。回復: {reset_hint(proj, entry, path)}"
                    notes.append(note)
            if not notes:
                return None
            head = PREFIX + (f"{REL} の記録が壊れている。" if corrupt else "") + OTHERS_NOTICE + "。" + UNSURE + "。"
            return {"systemMessage": head + "\n" + "\n".join(notes)}
        lines = []
        for path, entry, bs, mine, others in rows:
            if mine:
                what = f"- 対象: {path}: この session が作った移植できる要素の commit {len(mine)} 件（{short_list(mine, bs)}）"
                if bs == "broken":
                    lines.append(f"{what}。基準が壊れている。回復: {reset_hint(proj, entry, path)}")
                else:
                    hint = BASELINE_HINT if bs == "none" else RECORD_HINT
                    lines.append(f"{what}に反映の記録が無い。反映して対象で commit・push してから記録: "
                                 f"{hint.format(path=path)}")
            if others:
                lines.append(OTHER_LINE.format(path=path, n=len(others), shas=short_list(others, bs)))
        head = "反映の記録が無い（CLAUDE.md の KH-0021）。" + OWN_ONLY + "。" + UNSURE + "。"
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
            for old in [*d.glob("session-*.json"), *d.glob("commits-*.txt")]:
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
                print(f"- 対象: {path}: 反映の基準が無い。記録: {BASELINE_HINT.format(path=path)}")
            elif bs == "broken":
                print(f"- 対象: {path}: 反映の基準が壊れている。回復: {reset_hint(proj, entry, path)}")
            else:
                shas = [s for s, _ in candidates(proj, entry, bs)]
                if shas:
                    print(f"- 対象: {path}: 未反映の移植できる要素の commit {len(shas)} 件（{short_list(shas)}。KH-0021）。"
                          f"記録: {RECORD_HINT.format(path=path)}")
    except GitTimeout as ex:
        print(f"{PREFIX}{ex}。{CHECK_LATER}")
    except Exception as ex:
        print(f"{PREFIX}想定外の誤り（{type(ex).__name__}）。{CHECK_LATER}")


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
    rc.add_argument("--source", required=True, action="append")
    g = rc.add_mutually_exclusive_group(required=True)
    g.add_argument("--target-commit")
    g.add_argument("--not-applicable", dest="reason")
    rc.add_argument("--reset-baseline", action="store_true")
    rc.add_argument("--root", default=None)
    hk = sub.add_parser("hook")
    hk.add_argument("kind", choices=["stop", "session-start", "post-tool"])
    hk.add_argument("--root", default=None)
    a = ap.parse_args(argv)
    if a.root is None:
        a.root = os.environ.get("CLAUDE_PROJECT_DIR") or str(HERE.parent.parent)

    if a.cmd == "hook":
        ev = read_event()
        if a.kind in ("stop", "post-tool"):
            out = (hook_stop if a.kind == "stop" else hook_post_tool)(a.root, ev)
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
