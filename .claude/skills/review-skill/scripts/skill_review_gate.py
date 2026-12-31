#!/usr/bin/env python3
"""skill_review_gate.py — 全 skill について、現在の内容に対応する合格のレビュー記録があるかを検査する（D3）。

使い方:
  python skill_review_gate.py [--repo-root R] --strict          PASS と BASELINE_DEBT 以外が 1 件でもあれば exit 1
  python skill_review_gate.py [--repo-root R] --all             一覧と件数（常に exit 0）
  python skill_review_gate.py [--repo-root R] --json            機械可読（常に exit 0）
  python skill_review_gate.py [--repo-root R] --hash SKILL      content_hash だけを出す（未知の skill は exit 2）
  python skill_review_gate.py [--repo-root R] --verify-ledger   負債台帳の検証（0 = 問題なし / 1 = 改ざん / 2 = UNVERIFIABLE）
終了コード: 0 / 1（--strict で要レビュー、--verify-ledger で改ざん）/ 2（引数不備・UNVERIFIABLE）/ 3（内部エラー）。
判定表（上から順に最初に当たる行）: PASS / FAIL / INVALID / BASELINE_DEBT / STALE / UNREVIEWED。
読めない記録（どの内容の採点かを言えない記録）があると、それより古い合格と、負債台帳の免除は使わず、UNREVIEWED にして名前を出す（CR-254）。
標準ライブラリのみ。出力は UTF-8。環境変数 SKILL_REVIEW_REPO_ROOT・CLAUDE_PROJECT_DIR・SKILL_REVIEW_NOW でルート・現在日時を差し替えられる。
"""
import argparse
import json
import os
import re
import shutil
import sys
import time
import traceback
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import skill_review_lib as lib  # noqa: E402
import skill_review_source as src  # noqa: E402

NEEDS_REVIEW_STATES = ("FAIL", "INVALID", "STALE", "UNREVIEWED")


def decide(cur_hash, records, ledger_entry, crit_sha, axes, min_score, manifest=None, unreadable=()):
    """判定表を上から順に当てる純粋関数。records は [(ファイル名, オブジェクト)]、unreadable は読めない記録のファイル名。
    (state, notes, UNREVIEWED にした理由の読めない記録) を返す。"""
    applicable, invalid_match, any_record = [], False, False
    has_current_target_snapshot = False
    for fname, rec in records:
        any_record = True
        errs = lib.validate_record(rec, None, None)  # 形の検査（criteria に依らない）
        t = rec.get("target") if isinstance(rec, dict) else None
        th = t.get("content_hash") if isinstance(t, dict) else None
        snapshot_data = rec.get("best_practices_snapshot") if isinstance(rec, dict) else None
        has_snapshot = isinstance(snapshot_data, dict) and "principles" in snapshot_data
        c = rec.get("criteria") if isinstance(rec, dict) else None
        criteria_match = crit_sha is not None and isinstance(c, dict) and c.get("sha256") == crit_sha
        if th == cur_hash and criteria_match and has_snapshot:
            has_current_target_snapshot = True
        if not errs and crit_sha is not None and rec["criteria"]["sha256"] == crit_sha:
            # 現行 criteria の axes・min_score による整合検査は、criteria の sha256 が一致する記録だけに当てる。
            # sha256 が違う記録は旧 criteria で作られたものなので INVALID でなく行 5 の STALE にする。
            errs = lib.validate_record(rec, axes, min_score)
        if not errs:
            if th == cur_hash and crit_sha is not None and rec["criteria"]["sha256"] == crit_sha:
                if has_snapshot:
                    snapshot = snapshot_data["principles"]
                    if not isinstance(snapshot, list):
                        invalid_match = True
                        continue
                    if manifest is None or not lib.same_principles(snapshot, manifest["principles"]):
                        continue
                    evidence_paths = {entry["path"] for entry in rec["target"]["files"]}
                    if lib.principle_evidence_error(rec["result"], manifest, rec["skill"], evidence_paths):
                        invalid_match = True
                        continue
                applicable.append((rec["reviewed_at"], fname, rec))
        elif th == cur_hash:
            invalid_match = True
    notes = []
    if has_current_target_snapshot:
        applicable = [entry for entry in applicable if "principles" in entry[2]["best_practices_snapshot"]]
    if applicable:
        _, _, latest = max(applicable, key=lambda x: (x[0], x[1]))
        if latest["reviewer"]["agent_id"] == "unavailable":
            notes.append("agent_id_unavailable")
        if latest["result"]["verdict"] == "PASS":
            newer = not_older_than(latest["reviewed_at"], unreadable)
            if newer:
                return "UNREVIEWED", notes, newer
            if ledger_entry is not None:
                notes.append("ledger_removable")
            return "PASS", notes, []
        return "FAIL", notes, []
    if invalid_match:
        return "INVALID", notes, []
    if not has_current_target_snapshot and isinstance(ledger_entry, dict) and ledger_entry.get("content_hash") == cur_hash:
        if unreadable:
            return "UNREVIEWED", notes, list(unreadable)
        return "BASELINE_DEBT", notes, []
    if any_record:
        return "STALE", notes, []
    return "UNREVIEWED", notes, list(unreadable)


def not_older_than(reviewed_at, names):
    """names のうち、reviewed_at と同じ秒か、それより新しい記録。名前の先頭に時刻が無い物は、分からないので入れる。"""
    since = re.sub("[-:]", "", reviewed_at)
    return [n for n in names if not re.match(r"\d{8}T\d{6}Z-", n) or n[:len(since)] >= since]


def state_text(v):
    """状態の語。読めない記録で UNREVIEWED にした時は、その名前を付ける（空白を入れない。hook が行を語で区切って読む）。"""
    return v["state"] + ("（読めない記録:%s）" % "、".join(v["unreadable"]) if "unreadable" in v else "")


def evaluate(root):
    now = lib.now_utc()
    warnings = []
    crit_sha, crit_data, err = lib.criteria_info(root)
    if err:
        warnings.append("WARN: %s" % err)
    axes, min_score = lib.criteria_axes(crit_data) if crit_data is not None else (None, None)
    ledger, lw = lib.load_ledger(root)
    if lw:
        warnings.append(lw)
    _, _, expired, serr = lib.sot_status(root, now)
    if serr:
        warnings.append("WARN: %s" % serr)
    elif expired:
        warnings.append("WARN: best-practices SoT expired")
    try:
        manifest = lib.principle_manifest(root)
    except (OSError, ValueError, KeyError, TypeError) as e:
        manifest = None
        warnings.append("WARN: 公式原則カタログを確認できない: %s" % e)
    skills = {}
    for name in lib.skill_names(root):
        cur, _files, missing = lib.skill_content(root, name)
        records, unreadable = lib.load_records(root, name)
        warnings.extend("WARN: 記録ファイルを読めない（直し方は review-skill の SKILL.md の「gate と hook」）: %s/%s"
                        % (name, lib.printable_name(n)) for n in unreadable)
        state, notes, blocking = decide(cur, records, ledger.get(name), crit_sha, axes, min_score, manifest, unreadable)
        if missing:
            warnings.append("WARN: %s に読めないファイル %d 件（追跡済みで作業ツリーに無い、または読めない。hash から除外した）" % (name, missing))
        skills[name] = {"state": state, "notes": notes, "content_hash": cur}
        if blocking:
            skills[name]["unreadable"] = [lib.printable_name(n) for n in blocking]
    counts = {"PASS": 0, "BASELINE_DEBT": 0, "NEEDS_REVIEW": 0}
    for v in skills.values():
        counts[v["state"] if v["state"] in ("PASS", "BASELINE_DEBT") else "NEEDS_REVIEW"] += 1
    return {"skills": skills, "counts": counts, "warnings": warnings}


def counts_line(c):
    return "PASS=%d BASELINE_DEBT=%d NEEDS_REVIEW=%d" % (c["PASS"], c["BASELINE_DEBT"], c["NEEDS_REVIEW"])


def print_all(res):
    for name, v in res["skills"].items():
        extra = ""
        if "ledger_removable" in v["notes"]:
            extra += "（台帳から外せる）"
        if "agent_id_unavailable" in v["notes"]:
            extra += "（WARN: reviewer.agent_id unavailable）"
        print("%s: %s%s" % (name, state_text(v), extra))
    for w in res["warnings"]:
        print(w)
    print(counts_line(res["counts"]))


def main_source(a):
    """`--strict --skills --source`: 確定する内容（index か commit）とその中の記録で判定する（CR-91）。
    負債台帳の改ざん（項目の追加）はここでは見ない（Stop の hook の --verify-ledger が見る。意図的な回避は規則で禁じる）。"""
    if not a.strict or a.all or a.json or a.hash is not None or a.verify_ledger \
            or a.skills is None or a.source is None:
        print("入力の誤り: --skills と --source は 2 つ一緒に --strict と使う（--all・--json・--hash・--verify-ledger とは併用しない）",
              file=sys.stderr)
        return 2
    root = lib.resolve_root(a.repo_root, __file__)
    tmp = None
    try:
        names = src.parse_skills(a.skills)
        source = src.check_rev_value(a.source)
        if source != "INDEX":
            source = src.resolve_commit(root, source)
        tmp = src.export(root, source, names)
        res = evaluate(Path(tmp))
    except src.InputError as e:
        print("入力の誤り: %s" % e, file=sys.stderr)
        return 2
    except src.Unevaluable as e:
        msg = src.hide_tmp(str(e), tmp) if tmp else str(e)
        print("評価不能: %s" % msg, file=sys.stderr)
        return 3
    except Exception as e:  # 内部の例外は型の名前だけ（一時ディレクトリのパスを出さない）
        print("評価不能: 内部エラー（%s）" % type(e).__name__, file=sys.stderr)
        return 3
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    wanted = sorted(res["skills"]) if names == "*" else sorted(names)
    bad = []
    for n in wanted:
        v = res["skills"].get(n)
        if v is None:
            print("WARN: skill が SRC に無い: %s" % n)
        elif v["state"] in NEEDS_REVIEW_STATES:
            bad.append((n, state_text(v)))
    counts = {"PASS": 0, "BASELINE_DEBT": 0, "NEEDS_REVIEW": 0}
    for n in wanted:
        v = res["skills"].get(n)
        if v is not None:
            counts[v["state"] if v["state"] in ("PASS", "BASELINE_DEBT") else "NEEDS_REVIEW"] += 1
    for n, s in bad:
        print("NEEDS_REVIEW: %s %s" % (n, s))
    for w in res["warnings"]:
        print(src.hide_tmp(w, tmp))
    print(counts_line(counts))
    return 1 if bad else 0


def main(argv):
    lib.reconfigure_stdio()
    ap = argparse.ArgumentParser(description="skill のレビュー記録の gate")
    ap.add_argument("--repo-root")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--hash", metavar="SKILL")
    ap.add_argument("--verify-ledger", action="store_true")
    ap.add_argument("--skills", help="（--source と一緒に）判定する skill。, 区切り、* は SRC の全 skill")
    ap.add_argument("--source", help="（--skills と一緒に）INDEX か commit の rev。確定する内容で判定する")
    ap.add_argument("--githooks-status", action="store_true", help="git の hook が有効か（0 有効・1 無効・3 判定できない）")
    a = ap.parse_args(argv)
    if a.githooks_status:
        if a.strict or a.all or a.json or a.hash is not None or a.verify_ledger or a.skills is not None \
                or a.source is not None:
            print("入力の誤り: --githooks-status は --repo-root とだけ一緒に使える", file=sys.stderr)
            return 2
        return src.githooks_status(lib.resolve_root(a.repo_root, __file__))
    if a.skills is not None or a.source is not None:
        return main_source(a)

    # 試験用の継ぎ目（T30）: 起動直後に sleep する。本番では未設定（0）。
    delay = float(os.environ.get("SKILL_REVIEW_TEST_DELAY_SEC") or 0)
    if delay > 0:
        mark = os.environ.get("SKILL_REVIEW_TEST_MARK_DIR")
        if mark:
            Path(mark).mkdir(parents=True, exist_ok=True)
            (Path(mark) / "started").write_text("1", encoding="utf-8")
        time.sleep(delay)
        if mark:
            (Path(mark) / "finished").write_text("1", encoding="utf-8")

    root = lib.resolve_root(a.repo_root, __file__)
    if a.hash is not None:
        if a.hash not in lib.skill_names(root):
            print("skill が見つからない: %s" % a.hash, file=sys.stderr)
            return 2
        print(lib.skill_content(root, a.hash)[0])
        return 0
    if a.verify_ledger:
        code, lines = lib.verify_ledger(root)
        for ln in lines:
            print(ln)
        return code
    res = evaluate(root)
    if a.json:
        print(json.dumps(res, ensure_ascii=False))
        return 0
    if a.strict:
        bad = [(n, state_text(v)) for n, v in res["skills"].items() if v["state"] in NEEDS_REVIEW_STATES]
        for n, s in bad:
            print("NEEDS_REVIEW: %s %s" % (n, s))
        for w in res["warnings"]:
            print(w)
        print(counts_line(res["counts"]))
        return 1 if bad else 0
    print_all(res)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:  # 内部エラーは exit 3（hook は評価不能として通知して通す）
        sys.stderr.write("skill_review_gate: 内部エラー\n" + traceback.format_exc())
        sys.exit(3)
