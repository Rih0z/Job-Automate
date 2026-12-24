"""公式原則キャッシュ（anthropic-best-practices.json）と採用状況（compliance-status.json）の整合を機械検査する。

違反コード:
  V1 cache の principle id と status の principles のキーが全単射でない
  V2 status の値が enum 外
  V3 evidence のパスがリポジトリに実在しない、またはリポジトリ相対パスでない（絶対パス・.. でルート外を指す）
  V4 backlog / partial なのに cr が無い、または cr が findings の id でも、実在する課題の票（issue/<名前>.md）でもない
  V5 findings の id 重複、severity / status が enum 外
  V6 cache の principle が必須キーを欠く、source が sources に無い、または id が重複している
  V7 findings の requests（利用者の要望の記録）が [{"at": 文字列, "text": 文字列}] でない、
     または related（起票時に確かめた関連する課題。<パス>#<id> か md のパス。古い finding は id）が文字列の配列でない。どちらも任意のキー
  V8 棚卸しの欄（任意）の不正: priority が P1/P2/P3 でない、reviewed が YYYY-MM-DD でない、
     premise が [{"path": リポジトリ相対か ~/ 始まり, "contains"?: 文字列}] でない、status obsolete なのに
     resolution が空、superseded_by が obsolete 以外に付いている・実在しない・自分、principle の cr が
     obsolete の finding を指している（principle の status を問わない）、enums.finding_status /
     enums.finding_priority が定数と食い違う（enums かそのキーが無ければ比べない）
  V9 公式原則のカタログの名前（anthropic-best-practices・anthropic-principles）の近くに、原則の件数を固定して
     書いた行がある（原則が増えると古くなる。件数を書かず『同ファイルの principles』と書く）。
     見るのは git が追跡する *.md と docs/pages/*.json。日付つきの記録（issue/・review-history・changelog と history の file・『- YYYY-MM-DD』で始まる行）は見ない。
     見つけないもの: カタログの名前から 80 字より離れた件数、1 桁の数、漢数字、原則の後ろの単位の無い数（『原則 137』）、
     原則との間に上の式に無い語が入る書き方
  V10 review-conflict-policy.json の adopted_by（手書きの利用先の一覧）が、実際に参照する skill と食い違う。
     参照は、_shared を除く .claude/skills/<名前>/ の追跡ファイルに review-conflict-policy の文字列があること。
     履歴や台帳の行にある文字列も参照に数えるので、実際の参照が消えても、それらに残る skill（provenance.json を持つ物など）は見つけない。
     見ないもの: where の文、skill の外（CLAUDE.md・docs・workflows）の参照、ほかの手書きの一覧（カタログの used_by など）
違反が 1 件でもあれば exit 1、無ければ exit 0。

使い方:
  python .claude/skills/_shared/scripts/check_compliance_status.py \
      [--cache <anthropic-best-practices.json>] [--status <compliance-status.json>] [--root <repo root>]
"""
import argparse
import json
import os
import re
import subprocess
from datetime import date
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))

PRINCIPLE_STATUS = {"adopted", "partial", "not-applicable", "backlog"}
NEEDS_CR = {"partial", "backlog"}
FINDING_SEVERITY = {"High", "Medium", "Low"}
FINDING_STATUS = {"open", "backlog", "done", "false-positive", "obsolete"}
FINDING_PRIORITY = {"P1", "P2", "P3"}
ISSUE_FILE = re.compile(r"issue/[A-Za-z0-9][A-Za-z0-9._-]*\.md")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_CATALOG = r"anthropic-(?:best-practices|principles)"
_WORD = r"(?:原則|(?<!anthropic-)\bprinciples?\b)"
_NUMBER = r"(?<![\d-])\d{2,}\s*"  # 日付と CR-34 のような番号の数字は数えない
_JOIN = r"(?:数|は|が|全部で|全|計|約|時点|現在|で|\d{4}-\d{2}-\d{2}|[\s:：（(。])*"  # 原則と件数の間に来てよい語
_COUNT = (rf"(?:{_NUMBER}(?:件|個|項目)?\s*の?\s*(?:公式の?|official\s+)?{_WORD}"
          rf"|{_WORD}{_JOIN}{_NUMBER}(?:件|個|項目))")
FIXED_COUNT = re.compile(rf"{_CATALOG}[^\n]{{0,80}}?{_COUNT}|{_COUNT}[^\n]{{0,80}}?{_CATALOG}", re.I)
POLICY = ".claude/skills/_shared/review-conflict-policy.json"
DATED_RECORDS = ("issue/", ".claude/review-history/")
HISTORY_FILE = re.compile(r"(?:^|/)(?:changelog|history)\.(?:md|json)$", re.I)
DATED_ENTRY = re.compile(r"\s*[-*] \d{4}-\d{2}-\d{2}")
REQUIRED_KEYS = ("id", "category", "source", "section", "statement", "quote", "check", "verified", "used_by")


def _enum_ok(value, allowed):
    """値が文字列で、allowed に入っているか（リスト等の unhashable な値で落ちないように型を先に見る）。"""
    return isinstance(value, str) and value in allowed


def check(cache, status, root):
    v = []
    sources = cache.get("sources") or {}
    principles = cache.get("principles") or []
    if not isinstance(principles, list):
        v.append("V6 cache の principles が配列でない")
        principles = []
    if not isinstance(sources, dict):
        v.append("V6 cache の sources が object でない")
        sources = {}
    seen_p = set()
    for i, p in enumerate(principles):
        if not isinstance(p, dict):
            v.append(f"V6 cache の principles[{i}] が object でない")
            continue
        pid = p.get("id", "<id なし>")
        if not isinstance(pid, str):
            v.append(f"V6 cache の principles[{i}] の id {pid!r} が文字列でない")
            continue
        if pid in seen_p:
            v.append(f"V6 principle id {pid} が重複している")
        seen_p.add(pid)
        for k in REQUIRED_KEYS:
            if k not in p:
                v.append(f"V6 principle {pid} に必須キー {k} が無い")
        if "source" in p and (not isinstance(p["source"], str) or p["source"] not in sources):
            v.append(f"V6 principle {pid} の source {p['source']} が sources に無い")

    cache_ids = {p.get("id") for p in principles if isinstance(p, dict) and isinstance(p.get("id"), str)}
    st = status.get("principles") or {}
    if not isinstance(st, dict):
        v.append("V2 status の principles が object でない")
        st = {}
    for pid in sorted(k for k, e in st.items() if not isinstance(e, dict)):
        v.append(f"V2 {pid} が object でない")
    st = {k: e for k, e in st.items() if isinstance(e, dict)}
    for pid in sorted(cache_ids - set(st)):
        v.append(f"V1 cache の principle {pid} が status に無い")
    for pid in sorted(set(st) - cache_ids):
        v.append(f"V1 status の {pid} が cache に無い")

    raw_findings = status.get("findings") or []
    if not isinstance(raw_findings, list):
        v.append("V5 status の findings が配列でない")
        raw_findings = []
    findings = []
    for i, f in enumerate(raw_findings):
        if not isinstance(f, dict):
            v.append(f"V5 findings[{i}] が object でない")
        elif not isinstance(f.get("id"), str):
            v.append(f"V5 findings[{i}] の id {f.get('id')!r} が文字列でない")
        else:
            findings.append(f)
    seen, finding_ids = set(), set()
    for f in findings:
        fid = f.get("id")
        if fid in seen:
            v.append(f"V5 findings の id {fid} が重複している")
        seen.add(fid)
        finding_ids.add(fid)
        if not _enum_ok(f.get("severity"), FINDING_SEVERITY):
            v.append(f"V5 finding {fid} の severity {f.get('severity')} が enum 外（{sorted(FINDING_SEVERITY)}）")
        if not _enum_ok(f.get("status"), FINDING_STATUS):
            v.append(f"V5 finding {fid} の status {f.get('status')} が enum 外（{sorted(FINDING_STATUS)}）")
        if "requests" in f:
            reqs = f["requests"]
            if not isinstance(reqs, list) or not all(
                    isinstance(r, dict) and isinstance(r.get("at"), str) and isinstance(r.get("text"), str) for r in reqs):
                v.append(f"V7 finding {fid} の requests が [{{\"at\": 文字列, \"text\": 文字列}}] の形でない")
        if "related" in f:
            rel = f["related"]
            if not isinstance(rel, list) or not all(isinstance(x, str) for x in rel):
                v.append(f"V7 finding {fid} の related が文字列の配列でない")

    by_id = {f.get("id"): f for f in findings}
    for f in findings:
        v.extend(_check_triage_fields(f, finding_ids, root))
    enums = status.get("enums")
    if isinstance(enums, dict):
        for key, const in (("finding_status", FINDING_STATUS), ("finding_priority", FINDING_PRIORITY)):
            val = enums.get(key)
            if key in enums and (not isinstance(val, list) or not all(isinstance(x, str) for x in val)
                                 or set(val) != const):
                v.append(f"V8 enums.{key} {enums[key]} が検査の定数 {sorted(const)} と食い違う")

    for pid, e in sorted(st.items()):
        s = e.get("status")
        cr_f = by_id.get(e["cr"]) if isinstance(e.get("cr"), str) else None
        if cr_f is not None and cr_f.get("status") == "obsolete":
            v.append(f"V8 {pid} の cr {e.get('cr')} が obsolete の finding を指している（principle の status と cr を見直す）")
        if not _enum_ok(s, PRINCIPLE_STATUS):
            v.append(f"V2 {pid} の status {s} が enum 外（{sorted(PRINCIPLE_STATUS)}）")
        evidence = e.get("evidence") or []
        if not isinstance(evidence, list):
            v.append(f"V3 {pid} の evidence が配列でない")
            evidence = []
        for path in evidence:
            if not isinstance(path, str):
                v.append(f"V3 {pid} の evidence {path!r} が文字列でない")
                continue
            full = os.path.normpath(os.path.join(root, path))
            try:
                inside = os.path.commonpath([os.path.abspath(root), os.path.abspath(full)]) == os.path.abspath(root)
            except ValueError:  # Windows で別ドライブのパス
                inside = False
            if os.path.isabs(path) or not inside:
                v.append(f"V3 {pid} の evidence {path} はリポジトリ相対パスでない")
            elif not os.path.exists(full):
                v.append(f"V3 {pid} の evidence {path} が実在しない")
        cr = e.get("cr")
        if cr is not None and not isinstance(cr, str):
            v.append(f"V4 {pid} の cr {cr!r} が文字列でない")
            continue
        if isinstance(s, str) and s in NEEDS_CR and not cr:
            v.append(f"V4 {pid} は {s} なのに cr が無い")
        if cr and cr not in finding_ids and not (ISSUE_FILE.fullmatch(cr) and os.path.isfile(os.path.join(root, cr))):
            v.append(f"V4 {pid} の cr {cr} が findings にも、issue/ の票にも無い")
    return v


def check_fixed_counts(root):
    """V9。文章の行に固定された公式原則の件数を返す。"""
    try:
        r = subprocess.run(["git", "-C", root, "ls-files", "-z", "--", "*.md", "docs/pages/*.json"], capture_output=True)
        error = (r.stderr.decode("utf-8", "replace").strip() or f"exit {r.returncode}") if r.returncode else ""
    except OSError as ex:  # git が無い
        error = str(ex)
    if error:
        return [f"V9 git ls-files が失敗し、文章を調べられない: {error}"]
    v = []
    for path in r.stdout.decode("utf-8", "replace").split("\0"):
        if not path or path.startswith(DATED_RECORDS) or HISTORY_FILE.search(path):
            continue
        try:
            with open(os.path.join(root, path), encoding="utf-8", errors="replace") as f:
                lines = f.read().split("\n")
        except FileNotFoundError:  # 追跡しているが、作業ツリーで消した file
            continue
        for n, line in enumerate(lines, 1):
            m = None if DATED_ENTRY.match(line) else FIXED_COUNT.search(line)
            if m:
                v.append(f"V9 {path}:{n} に公式原則の件数が固定で書かれている（件数を書かず principles を参照する）: {m.group()}")
    return v


def check_policy_adopters(root):
    """V10。adopted_by と、実際に参照する skill の差を両方の向きで返す。"""
    try:
        r = subprocess.run(["git", "-C", root, "grep", "-l", "-z", "-F", "review-conflict-policy", "--",
                            ".claude/skills/*/*", ":!.claude/skills/_shared"], capture_output=True)
        # 終了コード 1 は「一致なし」で、失敗ではない
        error = (r.stderr.decode("utf-8", "replace").strip() or f"exit {r.returncode}") if r.returncode not in (0, 1) else ""
    except OSError as ex:  # git が無い
        error = str(ex)
    if error:
        return [f"V10 git grep が失敗し、参照を調べられない: {error}"]
    actual = {path.split("/")[2] for path in r.stdout.decode("utf-8", "replace").split("\0") if path}
    try:
        with open(os.path.join(root, POLICY), encoding="utf-8-sig") as f:
            listed = [e["skill"] for e in json.load(f)["adopted_by"]]
        if not all(isinstance(name, str) for name in listed):
            raise TypeError("skill が文字列でない")
    except FileNotFoundError:
        return [f"V10 {POLICY} が無いのに、参照する skill がある: {', '.join(sorted(actual))}"] if actual else []
    except (OSError, ValueError, KeyError, TypeError) as ex:
        return [f"V10 {POLICY} の adopted_by を [{{\"skill\": 文字列}}] の形で読めない: {ex!r}"]
    return ([f"V10 skill {name} は review-conflict-policy を参照しているのに adopted_by に無い（skill と where を足す）"
             for name in sorted(actual - set(listed))]
            + [f"V10 adopted_by の {name} は review-conflict-policy を参照していない（行を消す）"
               for name in sorted(set(listed) - actual)]
            + [f"V10 adopted_by に {name} が重複している" for name in sorted(set(listed)) if listed.count(name) > 1])


def _inside(root, path):
    full = os.path.normpath(os.path.join(root, path))
    try:
        return os.path.commonpath([os.path.abspath(root), os.path.abspath(full)]) == os.path.abspath(root)
    except ValueError:  # Windows で別ドライブのパス
        return False


def _premise_path_ok(root, path):
    if not isinstance(path, str) or not path:
        return False
    if ".." in path.replace("\\", "/").split("/"):
        return False
    if path.startswith("~/"):
        return True
    if os.path.isabs(path) or path.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", path):
        return False
    return _inside(root, path)


def _check_triage_fields(f, finding_ids, root):
    v = []
    fid = f.get("id")
    if "priority" in f and not _enum_ok(f["priority"], FINDING_PRIORITY):
        v.append(f"V8 finding {fid} の priority {f['priority']} が enum 外（{sorted(FINDING_PRIORITY)}）")
    if "reviewed" in f:
        r = f["reviewed"]
        ok = isinstance(r, str) and _DATE.fullmatch(r) is not None
        if ok:
            try:
                date.fromisoformat(r)
            except ValueError:
                ok = False
        if not ok:
            v.append(f"V8 finding {fid} の reviewed {r} が YYYY-MM-DD の日付でない")
    if "premise" in f:
        pr = f["premise"]
        good = isinstance(pr, list) and all(
            isinstance(x, dict) and _premise_path_ok(root, x.get("path"))
            and ("contains" not in x or isinstance(x["contains"], str)) for x in pr)
        if not good:
            v.append(f"V8 finding {fid} の premise が [{{\"path\": リポジトリ相対か ~/ 始まり, \"contains\"?: 文字列}}] の形でない")
    if f.get("status") == "obsolete":
        res = f.get("resolution")
        if not isinstance(res, str) or not res.strip():
            v.append(f"V8 finding {fid} は obsolete なのに resolution（何が変わって不要になったか）が無い")
    if "superseded_by" in f:
        sb = f["superseded_by"]
        if f.get("status") != "obsolete":
            v.append(f"V8 finding {fid} の superseded_by は status が obsolete の時だけ書ける")
        elif not isinstance(sb, str) or sb == fid or sb not in finding_ids:
            v.append(f"V8 finding {fid} の superseded_by {sb} が自分か、findings に無い")
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default=os.path.join(DEFAULT_ROOT, ".claude", "skills", "_shared", "anthropic-best-practices.json"))
    ap.add_argument("--status", default=os.path.join(DEFAULT_ROOT, ".claude", "skills", "_shared", "compliance-status.json"))
    ap.add_argument("--root", default=DEFAULT_ROOT)
    a = ap.parse_args()
    try:
        with open(a.cache, encoding="utf-8-sig") as fc:
            cache = json.load(fc)
        with open(a.status, encoding="utf-8-sig") as fs:
            status = json.load(fs)
    except (OSError, ValueError) as ex:
        print(f"ERROR 入力を読めない: {ex}")
        return 2
    if not isinstance(cache, dict) or not isinstance(status, dict):
        print("ERROR cache と status の最上位は object でなければならない")
        return 2
    v = check(cache, status, a.root) + check_fixed_counts(a.root) + check_policy_adopters(a.root)
    for line in v:
        print(line)
    def count(x):
        return len(x) if isinstance(x, list) else 0

    print(f"SUMMARY principles={count(cache.get('principles'))} findings={count(status.get('findings'))} violations={len(v)}")
    return 1 if v else 0


if __name__ == "__main__":
    sys.exit(main())
