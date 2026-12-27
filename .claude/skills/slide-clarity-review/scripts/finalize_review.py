#!/usr/bin/env python3
"""finalize_review.py — reviewer の返却 JSON を検査し、ゲート判定と review-record を出す。

使い方（採点）:
  python finalize_review.py --deck <deck.pptx> --auto <auto-results.json> --review <reviewer.json> \
      --practices <slide-best-practices.json> --clarity <clarity.json> [--facts <deck-facts.json>] \
      [--reviewed-at ISO8601] [--write] [--history-root <dir>] [--score-mode min|derived|reviewer]
使い方（最終版の確認。採点の引数とは一緒に使えない）:
  python finalize_review.py --verify-latest <deck.pptx> [--history-root <dir>]
      同じハッシュ（sha256）の PASS の record があれば終了コード 0、無ければ 1。同じハッシュに PASS 以外の record が
      ある時、PASS でも合格を止めた理由（blocking_findings）がある時、置き場に読めない record がある時も 1。

reviewer.json: {"axes":[{id,score,citations}], "llm_results":[{practice_id,passed} | {practice_id,applicable:false,reason} | {practice_id,undetermined:true,reason}], "fixes":[...],
  "story_findings":[{slide,kind,problem,fix}], "limitations":["描画未確認"], "viewed_images":["slide-1.png"]}
  viewed_images（開いた画像）は、呼び出し側が渡した画像と見比べるための欄。この script は見ない。
  limitations（点検員が確かめられなかった事。任意。空でない文字列の配列）は、record の summary の limitations に足す。
  story_findings（話の流れの指摘。必須・空配列可。全ての --score-mode で検査）は点数・ゲートに入れず、record の
  story_findings と summary の末尾「話の流れの指摘 N 件」に出す。形は gate.validate_story_findings。
  applicable:false（対象外）にできるのは applies_when.deck を持つ practice だけ。auto_trigger を持つ practice を
  対象外にするには --facts が要り、機械の条件が成り立つ資料では対象外にできない。
  undetermined:true（画像が無くて判断できない）は、limitations に「描画未確認」がある時だけ使える。
  1 項目の全体が「描画未確認の箇所は無い」の時だけは、「描画未確認」に数えない（NOTHING_UNRENDERED）。
  citations の先頭に任意で [practice-id] を付けられる。対象外にした practice を接頭辞にした引用は不正。
手順: validate_axes → validate_llm_results → validate_not_applicable → validate_axis_citations → compute_gate → build_record。
  record には target.sha256（点検した .pptx のハッシュ。読めなければ null と limitations の "hash not computed"）と
  not_applicable（対象外にした practice と理由）を足す。
  --write: record を _shared/scripts/append_review_record.py の save_record で検査して保存する（不正なら保存しない）。
  保存先は <dir>/slide-clarity-review/。--history-root が無ければ <dir> はこのリポジトリの .claude/review-history/。
標準出力: record の JSON。終了コード: 0=PASS / 1=FAIL / 4=未完了（must の違反は無いが、画像が無くて判断できない観点がある。--write でも保存しない）/ 3=reviewer の出力が不正（再出力を依頼する）/ 2=読込エラー・引数の誤り・保存の拒否か失敗・想定外の例外。
"""
import argparse
import glob
import hashlib
import json
import os
import sys
import traceback
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
SHARED = os.path.join(HERE, "..", "..", "_shared", "scripts")
sys.path.insert(0, HERE)
sys.path.insert(0, SHARED)
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8")

try:
    import gate  # noqa: E402
    import slide_checks as sc  # noqa: E402
    from append_review_record import save_record, unique_keys  # noqa: E402
except Exception as e:  # _shared を写し忘れた時など。例外のまま落ちると終了コードが 1 になる
    print("ERROR: 部品を読み込めない: %s: %s" % (type(e).__name__, e), file=sys.stderr)
    sys.exit(2)

SKILL = "slide-clarity-review"
REPO_ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))  # .claude/skills/<skill>/scripts -> repo root
DEFAULT_HISTORY = os.path.join(REPO_ROOT, ".claude", "review-history")
# 画像を全部見た点検が書いてよい、ただ 1 つの文。言い方を見分けない（上限を掛けすぎた時は出し直しで気づけるが、掛け漏れは気づけない）
NOTHING_UNRENDERED = "描画未確認の箇所は無い"
SCORING_ARGS = ("deck", "auto", "review", "practices", "clarity", "facts", "reviewed_at")


def file_sha256(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def parse_review(text):
    """reviewer.json は点検員（AI）の出力。gate の検査に渡せない形は ValueError か RecursionError。"""
    review = json.loads(text, object_pairs_hook=unique_keys)
    if not isinstance(review, dict):
        raise ValueError("must be an object")
    for field, key in (("axes", "id"), ("llm_results", "practice_id")):
        items = review.get(field, [])
        if not isinstance(items, list) or not all(isinstance(x, dict) and isinstance(x.get(key), str) for x in items):
            raise ValueError("%s must be an array of objects with a string %s" % (field, key))
    notes = review.get("limitations", [])
    if not isinstance(notes, list) or not all(isinstance(x, str) and x.strip() for x in notes):
        raise ValueError("limitations must be an array of non-empty strings")
    json.dumps(review, ensure_ascii=False).encode("utf-8")  # UTF-8 にできない字は、記録を出す前に断る
    return review


# ---- 最終版の確認
def verify_latest(deck, history_root):
    digest = file_sha256(deck)
    if digest is None:
        print("ERROR: cannot read %s" % deck, file=sys.stderr)
        return 2
    folder = os.path.join(history_root or DEFAULT_HISTORY, SKILL)
    matched, unreadable = [], []
    for path in sorted(glob.glob(os.path.join(folder, "*.json"))):
        try:
            rec = sc.load_json(path)
            if not isinstance(rec, dict) or not isinstance(rec.get("target"), dict):
                raise ValueError("not a review record")
        except (OSError, ValueError):
            unreadable.append(path)
            continue
        if rec["target"].get("sha256") == digest:
            verdict = str(rec.get("verdict"))
            if verdict == "PASS" and rec.get("blocking_findings"):
                verdict = "PASS with blocking_findings"
            matched.append((str(rec.get("reviewed_at")), path, verdict))
    passed = [m for m in matched if m[2] == "PASS"]
    if unreadable:
        print("cannot read these records, so FAIL records may be hidden: %s" % ", ".join(unreadable), file=sys.stderr)
    elif matched and len(passed) == len(matched):
        print("PASS record found: %s" % max(passed)[1])
        return 0
    elif passed:
        print("this version has records that are not PASS: %s" % ", ".join("%s (%s)" % (m[1], m[2]) for m in matched if m not in passed),
              file=sys.stderr)
    elif matched:
        print("no PASS record for this version (only %s): %s" % (", ".join(sorted({m[2] for m in matched})), digest),
              file=sys.stderr)
    else:
        print("no record for this version (sha256 %s) in %s. Treat it as not reviewed." % (digest, folder), file=sys.stderr)
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--verify-latest", metavar="DECK")
    ap.add_argument("--deck")
    ap.add_argument("--auto")
    ap.add_argument("--review")
    ap.add_argument("--practices")
    ap.add_argument("--clarity")
    ap.add_argument("--facts", help="deck-facts.json（機械の適用条件 auto_trigger との照合に使う）")
    ap.add_argument("--reviewed-at")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--history-root", help="record の保存先・探し先（<dir>/slide-clarity-review/）。無ければこのリポジトリの .claude/review-history/")
    ap.add_argument("--score-mode", choices=("min", "derived", "reviewer"),
                    help="min（既定）: 軸の点数 = min(practice の合否から導いた点数, 点検員が付けた点数)。点検員は引用つきで下げられるが、上げられない。derived: 導出のみ。reviewer: 点検員の点数のみ（旧方式）")
    args = ap.parse_args(argv)
    if args.verify_latest:
        used = [a for a in SCORING_ARGS if getattr(args, a)] + (["write"] if args.write else []) + \
               (["score_mode"] if args.score_mode else [])
        if used:
            ap.error("--verify-latest cannot be combined with: %s" % ", ".join("--" + u.replace("_", "-") for u in used))
        return verify_latest(args.verify_latest, args.history_root)
    missing = [a for a in ("deck", "auto", "review", "practices", "clarity") if not getattr(args, a)]
    if missing:
        ap.error("the following arguments are required: %s" % ", ".join("--" + m for m in missing))
    score_mode = args.score_mode or "min"
    try:
        auto = sc.load_json(args.auto)
        if not isinstance(auto, dict) or not isinstance(auto.get("violations"), list):  # 違反 0 件と読むと PASS になりうる
            raise ValueError("%s: violations の配列が無い（別の file ではないか）" % args.auto)
        with open(args.review, encoding="utf-8") as f:
            review_text = f.read()
        doc = sc.load_json(args.practices)
        practices = {p["id"]: p for p in sc.practice_rules(doc)}
        unknown = sorted({str(v.get("practice_id")) for v in auto["violations"]} - set(practices))
        if unknown:  # 点から黙って抜ける
            raise ValueError("%s: カタログに無い項目の違反がある（前の版の結果ではないか。check_deck.py を動かし直す）: %s"
                             % (args.auto, "、".join(unknown)))
        clarity = sc.load_json(args.clarity)
        errors = sc.axis_basis_errors(clarity["axes"], set(practices))  # 参照する項目が 0 件と読むと、点検なしで PASS になる
        if errors:
            raise ValueError("%s: %s" % (args.clarity, "、".join(errors)))
        facts = sc.load_json(args.facts) if args.facts else None
        if args.facts and (not isinstance(facts, dict) or not isinstance(facts.get("slides"), list)):  # 0 件と読むと対象外の検査が通る
            raise ValueError("%s: slides の配列が無い（別の file ではないか）" % args.facts)
        totals = sc.deck_fact_totals(facts) if args.facts else None
    except (OSError, ValueError) as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 2
    try:
        review = parse_review(review_text)
    except (ValueError, RecursionError) as e:
        print("reviewer 出力が不正です。再出力を依頼してください: %s" % e, file=sys.stderr)
        return 3

    referenced = {pid for a in clarity["axes"] for pid in a.get("practices", [])}
    llm_practices = [p for pid, p in practices.items() if pid in referenced and p["check"].get("method") == "llm"]

    axes, llm_results = review.get("axes", []), review.get("llm_results", [])
    errors = gate.validate_axes(axes, clarity) + gate.validate_llm_results(llm_results, llm_practices)
    if not errors:
        errors = gate.validate_not_applicable(llm_results, llm_practices, totals) + \
            gate.validate_axis_citations(axes, llm_results, set(practices))
        unrendered = [x for x in review.get("limitations", []) if "描画未確認" in x and x.strip().rstrip("。") != NOTHING_UNRENDERED]
        if unrendered:
            over = gate.validate_unrendered_caps(axes, clarity)
            if over:
                over.append("limitations の「%s」を、見ていない画像があるという意味に読んだ。全部の画像を見た点検なら、点を下げずに、この項目を消すか「%s」だけにする"
                            % ("」「".join(unrendered), NOTHING_UNRENDERED))
            errors += over
        elif gate.undetermined(llm_results):
            errors.append("undetermined は、limitations に「描画未確認」がある時（画像を渡せない点検と、見ていないスライドがある点検）だけ使える")
    story = review.get("story_findings")
    errors += gate.validate_story_findings(story)
    if errors:
        print("reviewer 出力が不正です。再出力を依頼してください:", file=sys.stderr)
        for e in errors:
            print("  - " + e, file=sys.stderr)
        return 3

    violations = auto.get("violations", [])
    reviewer_axes = axes
    derived_axes = None
    if score_mode in ("derived", "min"):
        referenced_practices = [p for pid, p in practices.items() if pid in referenced]
        derived_axes = gate.derive_axes(violations, llm_results, referenced_practices, clarity)
        axes = derived_axes
        if score_mode == "min":
            rv = {a["id"]: a["score"] for a in reviewer_axes}
            axes = [{"id": d["id"], "score": min(d["score"], rv[d["id"]]), "basis": d["basis"]} for d in derived_axes]
    if unrendered:  # derived は点検員の点を使わないので、ここでも掛ける
        caps = gate.unrendered_caps(clarity)
        axes = [dict(a, score=min(a["score"], caps.get(a["id"], a["score"]))) for a in axes]
    result = gate.compute_gate(violations, llm_results, llm_practices, axes)

    # 違反に関係した practice の出典 URL を sources_cited に載せる（対象外は関係しない）
    sources = {s["id"]: s["url"] for s in doc["sources"]}
    involved = [v["practice_id"] for v in violations] + [r["practice_id"] for r in llm_results if gate.failed_llm(r)]
    urls = []
    for pid in involved:
        for ev in practices.get(pid, {}).get("evidence", []):
            url = sources.get(ev["source_id"])
            if url and url not in urls:
                urls.append(url)

    digest = file_sha256(args.deck)
    limitations = list(auto.get("limitations", [])) + review.get("limitations", [])
    if digest is None:
        limitations.append("hash not computed")
    reviewed_at = args.reviewed_at or datetime.now().astimezone().isoformat(timespec="seconds")
    record = gate.build_record(args.deck, axes, result, urls, limitations, reviewed_at)
    record["target"]["sha256"] = digest
    record["not_applicable"] = [{"practice_id": r["practice_id"], "reason": r["reason"]}
                                for r in llm_results if r.get("applicable") is False]
    record["undetermined"] = [{"practice_id": r["practice_id"], "reason": r["reason"]} for r in gate.undetermined(llm_results)]
    record["score_mode"] = score_mode
    record["reviewer_axis_scores"] = {a["id"]: a["score"] for a in reviewer_axes}
    if derived_axes is not None:
        record["axis_basis"] = {a["id"]: a["basis"] for a in derived_axes}
        record["derived_axis_scores"] = {a["id"]: a["score"] for a in derived_axes}
        raised = [a["id"] for a in reviewer_axes if a["score"] > {d["id"]: d["score"] for d in derived_axes}[a["id"]]]
        if raised and score_mode == "min":
            record["summary"] += " 点検員の点数が導出点より高い軸は、導出点を採用した: %s。" % ", ".join(raised)
    if record["not_applicable"]:
        record["summary"] += " 対象外: %s。" % ", ".join(n["practice_id"] for n in record["not_applicable"])
    record["story_findings"] = story
    record["summary"] += " 話の流れの指摘 %d 件" % len(story)
    print(json.dumps(record, ensure_ascii=False, indent=2))
    if result["verdict"] == gate.INCOMPLETE:  # 記録すると、同じ版を画像つきで点検し直した PASS が --verify-latest を通らない
        print("未完了（合格でも不合格でもない）なので記録しない。画像を用意し、同じ版を点検し直す", file=sys.stderr)
        return 4
    if args.write:
        try:
            path, rec_errors = save_record(record, args.history_root or DEFAULT_HISTORY)
        except (OSError, ValueError) as e:
            print("ERROR: not saved: %s" % e, file=sys.stderr)
            return 2
        if path is None:
            print("REJECTED: review-record/v1 validation failed:", file=sys.stderr)
            for e in rec_errors:
                print("  - " + e, file=sys.stderr)
            return 2
        print("saved: %s" % path, file=sys.stderr)
    return 0 if result["verdict"] == "PASS" else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # 例外で落ちると終了コードが 1 になり、FAIL と見分けられない
        traceback.print_exc()
        print("ERROR: 実行できなかった（判定ではない）: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        sys.exit(2)
