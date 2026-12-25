#!/usr/bin/env python3
"""check_message_plan.py — 「伝えたいこと」から逆算した文の計画 (message-plan/v1) の検査と、書いた文との突き合わせ。

使い方:
  python .claude/skills/readable-tech-docs/scripts/check_message_plan.py <plan.json> [--brief <doc-brief.json>] [--text-file <file>]

計画だけの検査（--text-file なし）:
  1. 形: schema・purpose（何の記事か・読み手の判断・持ち帰る 1 文）・chain の各段（role・subject・predicate_stem・claim）
  2. 逆算の筋: 全ての段の serves をたどると、必ず purpose.takeaway に着く（行き先の無い段・循環は誤り）
  3. 役割の順: role_order の順に並ぶ。result と meaning の段が必須
  4. 結果の段は数字を持つ（must_include に数字を含む語が 1 つ以上。値の無い文書は、計画の no_numbers_reason に理由を書けば求めない）
  5. --brief があれば、doc-brief の key_points を全て、いずれかの段の covers か out_of_summary に置いてある
  5b. 前提の順: 段の uses に書いた語は、同じ段か前の段の defines か、plan の reader_knows に無いと誤り（説明より先に使わない）
文との突き合わせ（--text-file あり。1 行 = 1 段落、句点で文に分ける）:
  6. 文の数 = chain の段の数（1 文 = 1 段 = 1 主張）
  7. 各文に、その段の must_include が全て入り、subject が predicate_stem より前にある
  8. 1 文の読点・字数が constraints を超えない
  9. gloss_where が inline の用語は、説明 (gloss) が文として本文にあり、用語の直後に丸括弧を付けない
  10. 計画に無い数字が文に入っていたら警告（詰め込みの検出）
出力: `<ERROR|WARN> <段の id または all>: <内容>`、最後に `誤り <n> 件・警告 <m> 件`。
終了コード: 0 = 誤りなし / 1 = 誤りあり / 2 = 引数・file・JSON の誤り（読めない・形が違う）。
file を書かず、ネットワーク・外部コマンドを使わない。標準ライブラリだけ（Python 3.8 以上）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

# lead = 要約の冒頭で本質 (最も驚いたこと・前回から何が変わったか) を先に言い切る段。使うなら最初に置く
# 方法 (method) は結果の後ろ (DOC-153: 問い → 数字つきの結論 → 何をどう調べたか → 意味)
ROLES = ("lead", "question", "result", "method", "contrast", "meaning", "limit", "next")
DEFAULTS = {"max_sentences": 5, "max_commas_per_sentence": 3, "max_chars_per_sentence": 120}
SPLIT = re.compile(r"(?<=[。！？])")
NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
# 英字に続く数字（Qwen4・Qwen3.6 などの名前の一部）は「計画に無い数字」に数えない
NUM_FREE = re.compile(r"(?<![A-Za-z0-9.,])\d[\d,]*(?:\.\d+)?")


class _Usage(Exception):
    pass


def _line(s):
    """出力の 1 行。値の改行・制御の字・行の区切り・孤立サロゲートを \\x0a や \\u2028 の形にする（偽の行や端末の制御を出さない）。"""
    return "".join(c if unicodedata.category(c) not in ("Cc", "Cf", "Zl", "Zp", "Cs")
                   else ("\\x%02x" if ord(c) < 0x100 else "\\u%04x" if ord(c) < 0x10000 else "\\U%08x") % ord(c) for c in s)


def _load(path, what):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        raise _Usage("%s を読めない: %s (%s)" % (what, path, e))


def _s(x):
    return x if isinstance(x, str) else ""


def _squash(t):
    return re.sub(r"\s+", "", t)


def _need_lists(where, d, keys):
    """リストの欄が文字列だと 1 字ずつ照合され、空の語や文字列でない値はどの文にも当たるので、足りない文を合格にする。"""
    for k in keys:
        v = d.get(k)
        if v is not None and not (isinstance(v, list) and all(_s(x).strip() for x in v)):
            raise ValueError("%s の %s は、空でない文字列のリストで書く" % (where, k))


def check_plan(plan, brief=None):
    out = []  # (level, id, msg)
    _need_lists("計画", plan, ("reader_knows", "role_order"))
    for c in plan["chain"] if isinstance(plan.get("chain"), list) else ():
        _need_lists(c.get("id", "?"), c, ("must_include", "defines", "uses", "covers"))

    def err(i, m):
        out.append(("ERROR", i, m))

    def warn(i, m):
        out.append(("WARN", i, m))

    if plan.get("schema") != "message-plan/v1":
        err("all", "schema が message-plan/v1 でない")
    p = plan.get("purpose") or {}
    for k in ("article_is", "reader_decision", "takeaway"):
        if not _s(p.get(k)).strip():
            err("purpose", "%s が空" % k)
    chain = plan.get("chain")
    if not isinstance(chain, list) or not chain:
        err("all", "chain が無い")
        return out
    cons = dict(DEFAULTS)
    cons.update(plan.get("constraints") or {})
    ids = [c.get("id") for c in chain]
    if len(set(ids)) != len(ids) or not all(isinstance(i, str) and i for i in ids):
        err("all", "段の id が空か重複している")
    if len(chain) > cons["max_sentences"]:
        err("all", "段が %d 個ある（上限 %d。文 = 段）" % (len(chain), cons["max_sentences"]))
    order = plan.get("role_order") or list(ROLES)
    last = -1
    for c in chain:
        cid = c.get("id", "?")
        role = c.get("role")
        if role not in ROLES:
            err(cid, "role が不正: %r（%s）" % (role, "・".join(ROLES)))
            continue
        pos = order.index(role) if role in order else -1
        if pos < last:
            err(cid, "役割の順が逆（role_order: %s）" % "→".join(order))
        last = max(last, pos)
        for k in ("subject", "predicate_stem", "claim"):
            if not _s(c.get(k)).strip():
                err(cid, "%s が空（主語と述語を先に決める）" % k)
        if len(_s(c.get("claim"))) > 120:
            err(cid, "claim が 120 字を超える（1 段 = 1 主張）")
        if role == "result" and not _s(plan.get("no_numbers_reason")).strip():
            mi = c.get("must_include") or []
            if not any(NUM.search(_s(x)) for x in mi):
                err(cid, "result の段に数字つきの must_include が無い（値の無い文書なら、計画に no_numbers_reason を書く）")
    known = {_s(x) for x in (plan.get("reader_knows") or [])}
    for c in chain:  # 前提の順: 説明より先に語を使わない
        known.update(_s(x) for x in (c.get("defines") or []))
        for t in c.get("uses") or []:
            if _s(t) not in known:
                err(c.get("id", "?"), "前提の説明より先に使っている: %s（前の段の defines に入れるか、reader_knows に足す）" % t)
    roles = {c.get("role") for c in chain}
    for need in ("result", "meaning"):
        if need not in roles:
            err("all", "%s の段が無い" % need)
    # 逆算の筋: serves をたどると takeaway に着く
    by_id = {c.get("id"): c for c in chain}
    for c in chain:
        cid, seen, cur = c.get("id", "?"), set(), c
        while True:
            s = cur.get("serves")
            if s == "takeaway":
                break
            if s not in by_id or s in seen or s == cur.get("id"):
                err(cid, "serves をたどっても takeaway に着かない（行き先: %r）" % s)
                break
            seen.add(cur.get("id"))
            cur = by_id[s]
    if not any(c.get("serves") == "takeaway" for c in chain):
        err("purpose", "takeaway を直接支える段が無い")
    if brief is not None:
        covered = set()
        for c in chain:
            covered.update(_s(x) for x in (c.get("covers") or []))
        covered.update(_s(x.get("point")) for x in (plan.get("out_of_summary") or []) if isinstance(x, dict))
        for kp in brief.get("key_points") or []:
            pt = _s(kp.get("point"))
            if pt and pt not in covered:
                err("brief", "doc-brief の要点が計画に無い（covers か out_of_summary に置く）: %s" % pt[:40])
    return out


def sentences(text):
    res = []
    for para in text.splitlines():
        para = para.strip()
        if not para:
            continue
        res.extend(s.strip() for s in SPLIT.split(para) if s.strip())
    return res


def check_text(plan, text):
    out = []
    chain = plan.get("chain") or []
    cons = dict(DEFAULTS)
    cons.update(plan.get("constraints") or {})
    sents = sentences(text)
    if len(sents) != len(chain):
        out.append(("ERROR", "all", "文が %d 個、計画の段が %d 個（1 文 = 1 段）" % (len(sents), len(chain))))
    planned_nums = set()
    for c in chain:
        for x in c.get("must_include") or []:
            planned_nums.update(n.replace(",", "") for n in NUM_FREE.findall(_s(x)))
    for c, s in zip(chain, sents):
        cid = c.get("id", "?")
        sq = _squash(s)
        for x in c.get("must_include") or []:
            if _squash(_s(x)) not in sq:
                out.append(("ERROR", cid, "must_include の語が文に無い: %s" % x))
        for x in (c.get("defines") or []) + (c.get("uses") or []):
            if _squash(_s(x)) not in sq:
                out.append(("ERROR", cid, "defines・uses の語が文に無い: %s" % x))
        subj, pred = _squash(_s(c.get("subject"))), _squash(_s(c.get("predicate_stem")))
        if subj and pred:
            i, j = sq.find(subj), sq.rfind(pred)
            if i < 0:
                out.append(("ERROR", cid, "主語が文に無い: %s" % c.get("subject")))
            elif j < 0:
                out.append(("ERROR", cid, "述語の語幹が文に無い: %s" % c.get("predicate_stem")))
            elif j < i:
                out.append(("ERROR", cid, "述語が主語より前にある"))
        n = s.count("、")
        if n > cons["max_commas_per_sentence"]:
            out.append(("ERROR", cid, "読点が %d 個（上限 %d）" % (n, cons["max_commas_per_sentence"])))
        if len(s) > cons["max_chars_per_sentence"]:
            out.append(("ERROR", cid, "%d 字（上限 %d）" % (len(s), cons["max_chars_per_sentence"])))
        extra = sorted({x.replace(",", "") for x in NUM_FREE.findall(s)} - planned_nums)
        if extra:
            out.append(("WARN", cid, "計画に無い数字が入っている（本文へ回すか、計画に足す）: %s" % "・".join(extra)))
    body = _squash("".join(sents))
    for g in plan.get("glossary_needed") or []:
        term = _s(g.get("term"))
        if not term or g.get("gloss_where") != "inline":
            continue
        k = body.find(term)
        if k < 0:
            continue
        after = body[k + len(term):k + len(term) + 1]
        if after in ("(", "（"):
            out.append(("ERROR", "all", "用語の説明を丸括弧で足している（文にする）: %s" % term))
        elif not _s(g.get("gloss")) or _squash(g["gloss"]) not in body:
            out.append(("ERROR", "all", "用語の説明の文が無い: %s（%s）" % (term, g.get("gloss", ""))))
    return out


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):  # python -I では PYTHONUTF8 が効かず、日本語が出せないため
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("plan")
    ap.add_argument("--brief")
    ap.add_argument("--text-file")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    try:
        plan = _load(a.plan, "計画")
        brief = _load(a.brief, "doc-brief") if a.brief else None
        text = Path(a.text_file).read_text(encoding="utf-8") if a.text_file else None
    except _Usage as e:
        print(_line(str(e)), file=sys.stderr)
        return 2
    except (OSError, ValueError) as e:
        print(_line("文の file を読めない（UTF-8 で書く）: %s" % e), file=sys.stderr)
        return 2
    try:
        res = check_plan(plan, brief)
        if text is not None and isinstance(plan.get("chain"), list):
            res += check_text(plan, text)
    except (AttributeError, TypeError, ValueError) as e:
        print(_line("計画か doc-brief の形が違う（templates/ の雛形と見比べる）: %s: %s" % (type(e).__name__, e)), file=sys.stderr)
        return 2
    for lv, i, m in res:
        print(_line("%s %s: %s" % (lv, i, m)))
    ne = sum(1 for r in res if r[0] == "ERROR")
    print("誤り %d 件・警告 %d 件" % (ne, len(res) - ne))
    return 1 if ne else 0


if __name__ == "__main__":
    sys.exit(main())
