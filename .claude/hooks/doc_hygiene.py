#!/usr/bin/env python3
"""doc_hygiene.py — 文書の読み手の分類（人向けは HTML、エージェント向けは md か JSON）と、古い文書の残りを検査する。

検査（課題 CR-111。設計は .tmp/work/cr-111/design.md 第 7 版）:
  H-1 分類の外の文書: .claude/doc-audience.json の rules に当たらない、または formats に無い拡張子の文書。
  H-2 退避用のディレクトリ: archive・old・backup・退避 などの名前のディレクトリ（消した物は git の履歴から読む）。
  H-3 消した・移した path への参照: この変更で消した path（と、空になったディレクトリ）を指す参照が残っている。
      --all では代わりに、実在しない path への参照を REPORT として出す（終了コードに数えない）。
  H-4 どこからも参照されない文書: orphan_scope の .md で、他のファイルのどこからも参照されない物。
  実装と docs の対応表（課題 CR-187 段 B の B1。設計 .tmp/work/CR-187/ja/b1-design.md）。doc-audience.json に
  鍵 coverage_config（表のリポジトリ相対のパス）がある時だけ当てる:
  H-5  未登録: 表の kinds に当たる追跡中のファイルで entries に無い物（--staged・--worktree は、この変更で足した
       ファイルと、この変更で表から消した項目のうち実装が残る物。--all は全件。SUMMARY に unregistered=<件数>）。
  H-5b 項目の形: status ごとの必須（reflected は docs/pages/<id>.json#<節>、pending は docs か issue、agent-doc は
       名前の出るエージェント向けの文書と reason、exempt は reason）・欄の型・実在・kinds の外・verified の形と件数（1 件まで）。
       --staged・--worktree は、この変更で足した・変えた項目と消した実装の項目だけ。--all は全件。
  H-5c 表を読めない: 無い・JSON でない・同じキーが 2 回ある（この変更の後の表だけ）・最上位の形が違う・
       鍵の値が文字列でないかリポジトリ相対でない・対応表の検査の中の想定外の例外と git の失敗。exit 2・3 にせず違反に数える（gate が評価できないとして通さないため）。
       この時も H-1〜H-4 は走る。
  H-5e 検査を弱める変更: 基準に鍵があるのに、doc-audience.json を消した・読めなくした・鍵を消した・鍵の値を変えた、
       または表の kind を消した・当たるファイルを減らした（基準の木とこの変更の後の木のファイルで、kind ごとの集合の差で
       見る）。--all では、鍵が無いのに表 .claude/doc-coverage.json がある時。範囲を狭める変更が要る時は、利用者の判断の
       項目にする。
  H-6  反映先の直し忘れ（CR-187）: 基準の表で reflected の実装を変えたのに、反映先の page
       （基準の表の docs と、新しい表でも reflected ならその docs）をどれも変えず、新しい verified も無い。
       page の違いが、課題の進み具合の欄（PROGRESS_RE の形の note）だけの時は「変えた」に数えない。
       skill は、scripts/ の外のどのファイルを変えても SKILL.md の行として見る。消した物と kinds の外へ移した物は除く。
       同じ変更で状態を倒しても当たる。--staged・--worktree だけ。
       通し方: docs を直すか、表の項目に "verified": [{"date": "YYYY-MM-DD", "commit_scope": "<キー>", "why": "<何を見て、
       なぜ docs を変えないか>"}] を書く（改名した物は新しいパスのキーに）。verified は最新の 1 件に置き換える（前の記録と
       date・why が同じ物は数えない。古い記録は git の履歴から読む）。why に組織・案件・個人の名前を書かない。
  H-6d reflected から別の状態へ倒した項目の知らせ（REPORT。違反に数えない。H-6 の出た項目には出さない）。
  H-6 の限界: 進み具合の欄のほかは、page のどこを直したかを見ない（無関係な直し・整形・改名でも通る。page の形を壊した
       時も通り、項目を変えなければ H-5b にも出ない。--all と生成器の check が見つける。JSON として読めない物は H-8 が止める）。
       大きく書き直して改名すると git が改名と見なさず当たらない。1 つの実装を kinds の中と外の 2 つに同時に分けると、git が外の方を改名の先と見なすことが
       あり、その時も当たらない。先の commit で状態を倒せば次の commit では当たらない。--worktree は、中身が同じで
       更新時刻だけが変わったファイルも変わったと数える（git add で stat をそろえる）。この検査を通らない commit は後から --all でも拾えない
       （--staged --base <前の commit> で見られる）。
  H-7  一覧の作り直し漏れ（CR-206）: 対応表を変えたのに、対応表から作る docs/impl-docs-status.html がこの変更に無く、
       作り直すと違う物になる。--staged だけ。一覧の HTML・docs/site.json・生成器 build_portal.py のどれかが無い repo、
       site.json の pages に一覧のページが無い repo では動かない。ほかの違反が 1 件でもあれば動かさない（時間を足さない）。
       index の docs/ などを一時の場所に写し、一覧と、対応表の docs が指すページだけに絞って、生成器の verify で比べる
       （一覧は、指すページの題と節の見出しを出すので、一覧の 1 ページだけには絞れない）。確かめられない時（写しや起動の
       失敗・site.json の形の誤り・比べる前に verify が終わった）も違反にする。
       見ない物: 一覧の HTML も入れたが中身が違う時（add していない他の行が混ざった時など）、指すページの題だけを変えた時、
       一覧の HTML を同じ変更で消した時。CI の verify が見つける。
  H-8  読めない docs の JSON（CR-206）: この変更で足した・変えた docs/ の下の .json が JSON として読めない（先頭の BOM は
       読み飛ばす）か、中身を取れない。--staged・--worktree だけ。UTF-8 でないバイトと、生成器の形の決まりは見ない。
  限界: --staged の H-5b は変えた項目しか見ないので、page の節を消す・agent-doc の文書から名前を消すと、既存の
  項目が壊れても commit は止まらない（page ごと消した時は H-3 が拾う。課題を終えた時の --all が拾う）。
  設定（規則・鍵）と表の読み元: --staged と --all は index、--worktree は作業ツリー、--config はそのパス。index にも
  基準の木にも設定が無い時だけ作業ツリーから読み、その時は鍵を無いものとして扱う（書きかけの鍵で止めない）。
  --config を指定した時は H-5e を当てない（無い時 0、読めない時 2）。表は reference_exclude の json_fields で
  kinds を H-3 の入力から外す（glob は参照でない。entries のキーは値でないので H-3 の入力にならない）。

使い方:
  python doc_hygiene.py check (--staged | --worktree | --all) [--base REV] [--root R] [--config C]
    --staged   index（commit される状態）と基準（既定 HEAD）の差分で見る。H-1・H-2 は足すファイルだけ、
               H-4 はこの変更で孤立した物だけ（既存の違反で無関係な変更を止めない）。新しい孤立が生まれないと、変わった
               ファイルだけで言える時は、全文を検索しない（答えは同じ。CR-206）。
    --worktree 作業ツリーと基準の差分で見る（git commit -a 用）。
    --all      追跡中の全部を見る（課題を終えた時と引継ぎの前）。
    --base     差分の基準。既定 HEAD。無い時（最初の commit）は空の木。
終了コード: 0 違反なし、1 違反あり、2 入力の誤り（設定・git でない）、3 想定外の例外。
作業ツリーも index も書かない。書くのは H-7 の一時の場所（OS の一時フォルダの doc-hygiene-*）だけで、終わる時に消す
（途中で強制的に止められると残りうる。中身は docs・対応表・生成器の写し）。index を書かないのは、GIT_OPTIONAL_LOCKS=0 と
diff.autoRefreshIndex=false で、stat の更新も index.lock も行わないため。
出力に出すのはリポジトリ相対の path・行番号・規則の ID だけ（絶対パスや行の中身は出さない）。
試験用の継ぎ目（本番では設定しない）: DOC_HYGIENE_TEST_RAISE=1 で想定外の例外（exit 3）、=exit1 で何も出さずに exit 1 で終わる
（hook が「違反の行の無い exit 1」を評価できないと扱うかの試験用）。=coverage・=coverage-git は、対応表の検査で鍵の値を
読んだ後に RuntimeError・InputError を起こす（H-5c になることの試験用）。
Python 3.8 以上・標準ライブラリだけ。
"""
import argparse
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
from collections import namedtuple

# 課題の進み具合の欄の始まり。file_issue.py の PROGRESS_RE と同じ式（同じことは test_file_issue.py が確かめる）
PROGRESS_RE = re.compile(r"^<strong><code>([^<]+)</code>（(?:[^<]|</?code>)*）の進み具合</strong>")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
AUDIENCES = {"human", "ai", "exempt"}
SEP_RE = re.compile(r"[^\s`'\"()\[\]|,;:=→<>{}、。，：・（）〈〉「」『』【】]+")
REV_BEFORE_RE = re.compile(r"[0-9A-Za-z_^~.@/-]+:$")
EXT_CUT_RE = re.compile(r"^(.*?\.(?:md|html|json|py|sh))(?=[^\x00-\x7f])")
EXT_END_RE = re.compile(r"\.[A-Za-z0-9]+$")
REPORT_PREFIX = ("docs/", "workflows/", "issue/", ".claude/")
CTRL_RE = re.compile("[\u0000-\u001f\u007f-\u009f\u2028\u2029\u202a-\u202e\u2066-\u2069]")
MSG_H1 = "VIOLATION H-1 {p}: 分類の外（doc-audience.json の rules）"
MSG_H2 = "VIOLATION H-2 {d}/: 退避用のディレクトリ。消した物は git の履歴から読む"
MSG_H3 = "VIOLATION H-3 {g}: 消した {p} を参照している"
MSG_H3R = "REPORT H-3 {g}: 実在しない {c}"
MSG_H4 = "VIOLATION H-4 {p}: どこからも参照されない（消すか、入口から案内する）"
MSG_H5 = "VIOLATION H-5 {p}: 実装と docs の対応表（doc-coverage.json）に無い。pending と issue を足せば通る"
MSG_H5B = "VIOLATION H-5b {p}: {r}"
MSG_H5C = "VIOLATION H-5c {k}: 対応表を読めない（{r}）"
MSG_H5C_EXC = "VIOLATION H-5c {k}: 対応表の検査で想定外の例外（{e}）"
MSG_H5E = "VIOLATION H-5e {a}: {r}"
WHY_TABLE_ONLY = "対応表があるのに coverage_config が無い"
MSG_H5E_NARROW = "VIOLATION H-5e {k}: 対象の範囲を狭めた（{i}）"
MSG_H6 = ("VIOLATION H-6 {p}: 反映先 {d} を直していない"
          "（直すか、doc-coverage.json の {w} の verified を、前の記録と違う新しい確かめの記録 1 件に置き換える）")
MSG_H6D = "REPORT H-6d {p}: reflected から {s} へ"
# H-7。対応表から作る一覧のページ。設定の鍵にしない（使う repo が 1 つで、鍵にすると、消して外すのを止める規則まで要る）
LIST_HTML, LIST_PAGE, SITE = "docs/impl-docs-status.html", "docs/pages/impl-docs-status.json", "docs/site.json"
PORTAL = ".claude/skills/docs-portal-html/scripts/build_portal.py"
STALE = "stale"
MSG_H7 = (f"VIOLATION H-7 {LIST_HTML}: 対応表を変えたのに作り直していない。先に git status で docs と対応表を見て、"
          "add していない変更があれば、自分の物は add し、ほかの session の物なら、origin/main から作った別の作業ツリーで直すか、"
          "その担当に先に入れてもらう（残したまま作ると HTML に混ざる）。その後、この作業ツリーで次の 2 つを順に打つ: "
          f"python {PORTAL} render {SITE} ／ git add -- {LIST_HTML}")
MSG_H7_UNKNOWN = (f"VIOLATION H-7 {LIST_HTML}: 対応表に合っているかを確かめられない（{{r}}）。この作業ツリーで verify を打って"
                  f"原因を直す: python {PORTAL} verify {SITE}")
MSG_H8 = "VIOLATION H-8 {p}: JSON として読めない（{n} 行目）。直して add し直す"
MSG_H8_NONE = "VIOLATION H-8 {p}: 中身を取れないので、JSON として読めるかを確かめられない"
COV_KEY = "coverage_config"
COV_DEFAULT = ".claude/doc-coverage.json"  # --all で、鍵が無いのに表があるかを見るパス
COV_SCHEMA = "doc-coverage/v1"
STATUSES = ("reflected", "pending", "agent-doc", "exempt")
ENTRY_FIELDS = ("status", "docs", "issue", "reason", "verified")
VERIFIED_FIELDS = {"date", "commit_scope", "why"}
PAGE_SEC_RE = re.compile(r"docs/pages/[A-Za-z0-9_-]+\.json#[A-Za-z0-9_-]+")
PAGE_RE = re.compile(r"docs/pages/[A-Za-z0-9_-]+\.json(#[A-Za-z0-9_-]+)?")
ISSUE_RE = re.compile(r"CR-[0-9]+|issue/[A-Za-z0-9_.-]+\.md")
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
SKILL_MD_RE = re.compile(r"\.claude/skills/([^/]+)/SKILL\.md")
SKILL_PART_RE = re.compile(r"(\.claude/skills/[^/]+/)(?!scripts/).+")
# git の差分。changed は変わった全部のパス（R は古い方と新しい方、C は新しい方）、renamed は {古いパス: 新しいパス}、
# retyped は種類（ふつうのファイル・シンボリックリンクなど）の変わったパス
DiffResult = namedtuple("DiffResult", "added deleted changed renamed retyped")


class ConfigError(ValueError):
    pass


class InputError(Exception):
    pass


class NotARepoError(InputError):
    """git のリポジトリの外。"""


class CoverageError(ValueError):
    pass


# ------------------------------------------------------------------ 純粋な関数
def glob_to_regex(glob):
    """リポジトリ相対の path に対する完全一致の glob。**/ は 0 個以上のディレクトリ、末尾の ** は残り全部、* は / を越えない。"""
    out, i = [], 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:[^/]*/)*"); i += 3
        elif glob.startswith("**", i):
            out.append(".*"); i += 2
        elif glob[i] == "*":
            out.append("[^/]*"); i += 1
        else:
            out.append(re.escape(glob[i])); i += 1
    return re.compile("".join(out))


def _str_list(v, label, allow_none=False):
    if v is None and allow_none:
        return None
    if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
        raise ConfigError(f"{label} は空でない文字列の配列にする")
    return list(v)


def _reasoned(items, label, extra=None):
    if not isinstance(items, list):
        raise ConfigError(f"{label} は配列にする")
    out = []
    for n, it in enumerate(items):
        if not isinstance(it, dict) or not isinstance(it.get("glob"), str) or not it["glob"]:
            raise ConfigError(f"{label}[{n}] の glob が文字列でない")
        if not isinstance(it.get("reason"), str) or not it["reason"].strip():
            raise ConfigError(f"{label}[{n}] の reason が空")
        e = dict(it, re=glob_to_regex(it["glob"]))
        if extra:
            extra(e, f"{label}[{n}]")
        out.append(e)
    return out


def load_config(d):
    """doc-audience/v1 の辞書を確かめ、glob を正規表現にした辞書を返す。誤りは ConfigError（ValueError）。"""
    if not isinstance(d, dict):
        raise ConfigError("最上位が JSON のオブジェクトでない")
    for k in ("extensions", "rules", "retired_dir_names", "reference_exclude", "orphan_scope", "orphan_exclude"):
        if k not in d:
            raise ConfigError(f"必須の欄 {k} が無い")

    def rule_extra(e, lab):
        if e.get("audience") not in AUDIENCES:
            raise ConfigError(f"{lab} の audience は human・ai・exempt のどれかにする")
        e["formats"] = _str_list(e.get("formats"), f"{lab} の formats", allow_none=True)

    def excl_extra(e, lab):
        if "json_fields" in e:
            e["json_fields"] = _str_list(e["json_fields"], f"{lab} の json_fields")

    return {
        "extensions": tuple(x.lower() for x in _str_list(d["extensions"], "extensions")),
        "rules": _reasoned(d["rules"], "rules", rule_extra),
        "retired_dir_names": _str_list(d["retired_dir_names"], "retired_dir_names"),
        "reference_exclude": _reasoned(d["reference_exclude"], "reference_exclude", excl_extra),
        "orphan_scope": [glob_to_regex(g) for g in _str_list(d["orphan_scope"], "orphan_scope")],
        "orphan_exclude": _reasoned(d["orphan_exclude"], "orphan_exclude"),
    }


# ------------------------------------------------------------------ 対応表の純粋な関数
def _is_str_list(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def load_coverage(d):
    """doc-coverage/v1 の辞書の最上位の形を確かめ、{'kinds': [...], 'entries': {...}} を返す。誤りは CoverageError。"""
    if not isinstance(d, dict):
        raise CoverageError("最上位が object でない")
    if d.get("schema") != COV_SCHEMA:
        raise CoverageError("schema が doc-coverage/v1 でない")
    if not isinstance(d.get("kinds"), list):
        raise CoverageError("kinds が配列でない")
    kinds, seen = [], set()
    for i, k in enumerate(d["kinds"]):
        if not (isinstance(k, dict) and isinstance(k.get("id"), str) and k["id"].strip()
                and _is_str_list(k.get("include")) and _is_str_list(k.get("exclude"))):
            raise CoverageError(f"kinds の {i} 番目の形が違う")
        if k["id"] in seen:
            raise CoverageError(f"kinds の id {k['id']} が重なる")
        seen.add(k["id"])
        kinds.append({"id": k["id"], "include": [glob_to_regex(g) for g in k["include"]],
                      "exclude": [glob_to_regex(g) for g in k["exclude"]]})
    note = d.get("excluded_kinds_note")
    if not (isinstance(note, str) and note.strip()):
        raise CoverageError("excluded_kinds_note が空")
    if not isinstance(d.get("entries"), dict):
        raise CoverageError("entries が object でない")
    for key, v in d["entries"].items():
        if not isinstance(v, dict):
            raise CoverageError(f"entries の {key} が object でない")
    return {"kinds": kinds, "entries": d["entries"]}


def _kind_hits(path, k):
    return any(r.fullmatch(path) for r in k["include"]) and not any(r.fullmatch(path) for r in k["exclude"])


def kind_of(path, kinds):
    for k in kinds:
        if _kind_hits(path, k):
            return k["id"]
    return None


def _impl_name(path):
    m = SKILL_MD_RE.fullmatch(path)
    return m.group(1) if m else posixpath.basename(path)


def verified_ok(v, path):
    """verified の 1 項目の形が正しいか。"""
    return bool(isinstance(v, dict) and set(v) == VERIFIED_FIELDS
                and isinstance(v["date"], str) and DATE_RE.fullmatch(v["date"])
                and v["commit_scope"] == path
                and isinstance(v["why"], str) and v["why"].strip())


def entry_problems(path, e, ctx):
    """表の 1 項目の誤りの理由の並び（b1-design.md 3 節の順）。ctx: tree・kinds・sections(page)・text(path)。"""
    out = [f"知らない欄 {f}" for f in e if f not in ENTRY_FIELDS]
    docs = e.get("docs", [])
    if not _is_str_list(docs):
        out.append("docs が文字列の配列でない")
        docs = []
    issue = e.get("issue")
    if "issue" in e and not isinstance(issue, str):
        out.append("issue が文字列でない")
        issue = None
    reason = e.get("reason", "")
    if not isinstance(reason, str):
        out.append("reason が文字列でない")
        reason = ""
    verified = e.get("verified", [])
    if not isinstance(verified, list):
        out.append("verified が配列でない")
        verified = []
    status = e.get("status")
    valid = isinstance(status, str) and status in STATUSES
    if not valid:
        out.append("status が reflected・pending・agent-doc・exempt のどれでもない")
    tree = ctx["tree"]
    if path not in tree:
        out.append("実在しないパス")
    elif kind_of(path, ctx["kinds"]) is None:
        out.append("対象の種類（kinds）の外のパス")
    if valid and status == "reflected":
        if not docs:
            out.append("docs が無い")
        for d in docs:
            if not PAGE_SEC_RE.fullmatch(d):
                out.append(f"docs の {d} の形が docs/pages/<id>.json#<節の id> でない")
                continue
            page, sid = d.split("#", 1)
            secs = ctx["sections"](page) if page in tree else None
            if secs is None:
                out.append(f"docs の {d} が実在しない")
            elif sid not in secs:
                out.append(f"docs の {d} の節が無い")
    elif valid and status == "pending":
        if not docs and not issue:
            out.append("docs も issue も無い")
        for d in docs:
            if not PAGE_RE.fullmatch(d):
                out.append(f"docs の {d} の形が docs/pages/<id>.json でない")
        if issue and not ISSUE_RE.fullmatch(issue):
            out.append("issue の形が CR-<番号> か issue/<名前>.md でない")
    elif valid and status == "agent-doc":
        outside = [d for d in docs if not d.startswith("docs/") and d != path]
        if not outside:
            out.append("docs/ の外の文書が無い")
        if path in docs:
            out.append("docs にキー自身がある")
        name = _impl_name(path)
        for d in outside:
            body = ctx["text"](d) if d in tree else None
            if body is None:
                out.append(f"docs の {d} が実在しない")
            elif name not in body:
                out.append(f"docs の {d} に {name} が出ない")
        if not reason.strip():
            out.append("reason が空")
    elif valid and status == "exempt":
        if not reason.strip():
            out.append("reason が空")
    if len(verified) > 1:
        out.append(f"verified が {len(verified)} 件ある（最新の 1 件だけを残す。前の記録は git の履歴で読む）")
    for i, v in enumerate(verified):
        if not verified_ok(v, path):
            out.append(f"verified の {i} 番目の形が違う")
    return out


def narrowed(base_cov, new_cov, files):
    """基準の kind のうち、新しい表で消えたか、当たるファイルが減った物の id の並び。"""
    new = {k["id"]: k for k in new_cov["kinds"]}
    out = []
    for k in base_cov["kinds"]:
        nk = new.get(k["id"])
        if nk is None or any(_kind_hits(f, k) and not _kind_hits(f, nk) for f in files):
            out.append(k["id"])
    return out


def rows_changed(changed, gone, keys):
    """変わったパスから、変わった表の行（キー）の集合。skill は scripts/ の外の全部を SKILL.md の行で代表する。"""
    rows = set(changed)
    for p in changed:
        m = SKILL_PART_RE.fullmatch(p)
        if m:
            rows.add(m.group(1) + "SKILL.md")
    return (rows & set(keys)) - set(gone)


def pages_of(entry):
    """docs の page（# の前）を、順を保って重なりを除く。"""
    docs = entry.get("docs")
    return list(dict.fromkeys(d.split("#", 1)[0] for d in docs if isinstance(d, str))) if isinstance(docs, list) else []


def new_verified(path, entry, old_entry):
    """entry に、形が正しく、old_entry のどの記録とも date・why の組が違う verified があるか。"""
    def items(e):
        v = (e or {}).get("verified")
        return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []
    old = [(x.get("date"), x.get("why")) for x in items(old_entry)]
    return any(verified_ok(v, path) and (v["date"], v["why"]) not in old for v in items(entry))


def is_repo_relative(v):
    return (isinstance(v, str) and v != "" and not v.startswith("/") and "\\" not in v
            and not re.match(r"^[A-Za-z]:", v) and ".." not in v.split("/"))


def _json_or_none(text):
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def _unique_pairs(pairs):
    """json は同じキーの後の物だけを残すので、並行の session が同じ行を足しても気づかない。"""
    if len({k for k, _ in pairs}) != len(pairs):
        raise CoverageError("同じキーが 2 回ある")
    return dict(pairs)


def _is_progress(block):
    return (isinstance(block, dict) and block.get("type") == "note" and isinstance(block.get("html"), str)
            and PROGRESS_RE.match(block["html"]) is not None)


def _without_progress(page):
    """page から、最上位の節の進み具合の欄を除く。形の違う節と block はそのまま残す。"""
    if not isinstance(page.get("sections"), list):
        return page
    return dict(page, sections=[
        dict(s, blocks=[b for b in s["blocks"] if not _is_progress(b)])
        if isinstance(s, dict) and isinstance(s.get("blocks"), list) else s for s in page["sections"]])


def only_progress_changed(old, new):
    """page の本文 2 つの違いが、進み具合の欄だけか。どちらかを読めない時と、値が同じ時は False。"""
    old, new = _json_or_none(old), _json_or_none(new)
    return (isinstance(old, dict) and isinstance(new, dict) and old != new
            and _without_progress(old) == _without_progress(new))


def _load_json(text):
    """docs の JSON を、生成器（build_portal.py）と同じく先頭の BOM を読み飛ばして読む。"""
    return json.loads(text[1:] if text.startswith("\ufeff") else text)


def only_pages(site, entries):
    """site.json の pages を、一覧のページと、対応表の docs が指すページだけに減らした写し。一覧のページが無ければ None。"""
    pages = site.get("pages") if isinstance(site, dict) else None
    if not _is_str_list(pages):
        raise ValueError("site.json の pages が文字列の配列でない")
    want = {LIST_PAGE} | {p for e in entries.values() for p in pages_of(e)}
    path = {p: posixpath.normpath(posixpath.join(posixpath.dirname(SITE), p)) for p in pages}
    return dict(site, pages=[p for p in pages if path[p] in want]) if LIST_PAGE in path.values() else None


def page_state(code, out):
    """生成器の verify の終了コードと出力から、一覧が古ければ STALE、合っていれば None、比べ終えていなければその理由。"""
    found = [x for x in out.splitlines() if ": DP-31 " in x]
    if any("/" + posixpath.basename(LIST_HTML) + ": DP-31 " in x for x in found):
        return STALE
    return None if found or code == 0 else f"終了コード {code}"


def _has_key(aud):
    return isinstance(aud, dict) and COV_KEY in aud


def _section_ids(page):
    """page の JSON の節の id（タブの中の節を含む）。page がオブジェクトでない時は None。"""
    if not isinstance(page, dict):
        return None
    groups = [page] + [t for t in page.get("extra_tabs") or [] if isinstance(t, dict)]
    return {sec["id"] for g in groups for sec in g.get("sections") or []
            if isinstance(sec, dict) and isinstance(sec.get("id"), str)}


def classify(path, rules):
    for r in rules:
        if r["re"].fullmatch(path):
            return r
    return None


def retired_dirs(paths, names):
    want = {n.casefold() for n in names}
    out = set()
    for p in paths:
        parts = p.split("/")[:-1]
        for i, part in enumerate(parts):
            if part.casefold() in want:
                out.add("/".join(parts[:i + 1]))
    return sorted(out)


def _clean(tok):
    tok = tok.strip("*")
    if not tok or "*" in tok or "…" in tok or "\\" in tok or tok.startswith("//"):
        return None
    m = EXT_CUT_RE.match(tok)
    if m:
        tok = m.group(1)
    tok = tok.split("#", 1)[0].split("?", 1)[0]
    if not tok.endswith("/"):
        tok = tok.rstrip(".")
    if not tok or "://" in tok:
        return None
    if "/" not in tok and not EXT_END_RE.search(tok):
        return None
    return tok


def extract_refs(text):
    """文書の中の path の候補を (候補, 行番号) の並びで返す。"""
    out = []
    for n, line in enumerate(text.split("\n"), 1):
        for m in SEP_RE.finditer(line):
            if m.start() > 0 and line[m.start() - 1] == ":" and REV_BEFORE_RE.search(line[:m.start()]):
                continue  # git show <rev>:<path> の形、C:/... の絶対パス、URL の // 以降
            c = _clean(m.group(0))
            if c:
                out.append((c, n))
    return out


def _norm(p):
    p = posixpath.normpath(p)
    if p in (".", "") or p == ".." or p.startswith("../") or p.startswith("/"):
        return None
    return p


def resolve(cand, src, toplevel=None):
    """候補を (a) リポジトリ相対と (b) 参照元からの相対に正規化した path の集合にする。"""
    out = set()
    c = cand
    while c.startswith("./"):
        c = c[2:]
    if c.startswith("/"):
        rest = c.lstrip("/")
        first = rest.split("/", 1)[0]
        if toplevel is None or first in toplevel:
            a = _norm(rest)
            if a:
                out.add(a)
    else:
        a = _norm(c)
        if a:
            out.add(a)
        b = _norm(posixpath.join(posixpath.dirname(src), c))
        if b:
            out.add(b)
    return out


def sanitize(s):
    return CTRL_RE.sub(lambda m: "\\u%04x" % ord(m.group(0)), s)


def _ancestors(p):
    parts = p.split("/")[:-1]
    return ["/".join(parts[:i + 1]) for i in range(len(parts))]


def _dirs_of(files):
    out = set()
    for f in files:
        out.update(_ancestors(f))
    return out


def json_strings(obj, skip_keys, path=""):
    """JSON の文字列の値を (鍵の path, 値) で返す。名前が skip_keys に入る鍵の下は飛ばす。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in skip_keys:
                continue
            yield from json_strings(v, skip_keys, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from json_strings(v, skip_keys, f"{path}[{i}]")
    elif isinstance(obj, str):
        yield path, obj


# ------------------------------------------------------------------ git の境界
class GitView:
    def __init__(self, root):
        self.root = root
        self.env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
        # 得られた答え。負荷の高い時は git の起動 1 回ごとに遅れ、gate の時間の上限を超えるので、同じ事を 2 回聞かない
        # （CR-154）。「無い」は、git の一時的な失敗（128）と見分けられないので覚えない
        self.known_revs, self.known_texts = set(), {}

    def run(self, *args, ok=(0,), stdin=None):
        try:
            p = subprocess.run(["git", "-c", "core.quotepath=off", "-c", "diff.autoRefreshIndex=false", *args],
                               cwd=self.root, input=stdin,
                               capture_output=True, env=self.env)
        except FileNotFoundError:
            raise InputError("git が見つからない")
        if p.returncode not in ok:
            raise InputError(f"git {args[0]} が失敗した（終了コード {p.returncode}）")
        return p.returncode, p.stdout.decode("utf-8", "replace")

    def check_repo(self):
        code, out = self.run("rev-parse", "--is-inside-work-tree", ok=(0, 128))
        if code != 0 or out.strip() != "true":
            raise NotARepoError("git のリポジトリでない")

    def has_rev(self, rev):
        if rev in self.known_revs:
            return True
        code, _ = self.run("rev-parse", "--verify", "-q", rev + "^{commit}", ok=(0, 1, 128))
        if code == 0:
            self.known_revs.add(rev)
        return code == 0

    def ls_files(self):
        return [p for p in self.run("ls-files", "-z")[1].split("\0") if p]

    def tree_files(self, rev):
        if rev is None:
            return []
        return [p for p in self.run("ls-tree", "-r", "-z", "--name-only", rev)[1].split("\0") if p]

    def diff(self, base, cached):
        args = ["diff", "--name-status", "-M", "-C", "-z"]
        if cached:
            args.append("--cached")
        args.append(base)
        toks = self.run(*args)[1].split("\0")
        added, deleted, changed, renamed, retyped, i = set(), set(), set(), {}, set(), 0
        while i < len(toks) and toks[i]:
            st = toks[i]
            if st[0] in "RC":
                old, new = toks[i + 1], toks[i + 2]
                added.add(new)
                changed.add(new)
                if st[0] == "R":
                    deleted.add(old)
                    changed.add(old)
                    renamed[old] = new
                i += 3
            else:
                path = toks[i + 1]
                changed.add(path)
                if st[0] == "A":
                    added.add(path)
                elif st[0] == "D":
                    deleted.add(path)
                elif st[0] == "T":
                    retyped.add(path)
                i += 2
        return DiffResult(added, deleted, changed, renamed, retyped)

    def grep(self, words, where, fixed=True):
        """where: 'cached' | 'worktree' | rev。[(path, 行番号, 行)] を返す。"""
        if not words:
            return []
        args = ["grep", "-z", "-n", "-I", "-F" if fixed else "-E", "-f", "-"]
        if where == "cached":
            args.append("--cached")
        elif where != "worktree":
            args.append(where)
        _, out = self.run(*args, ok=(0, 1), stdin=("\n".join(words) + "\n").encode("utf-8"))
        hits = []
        for line in out.split("\n"):
            if not line:
                continue
            parts = line.split("\0", 2)
            if len(parts) != 3:
                continue
            path = parts[0]
            if where not in ("cached", "worktree") and path.startswith(where + ":"):
                path = path[len(where) + 1:]
            try:
                hits.append((path, int(parts[1]), parts[2]))
            except ValueError:
                continue
        return hits

    def read(self, path, where):
        if where == "worktree":
            try:
                with open(os.path.join(self.root, path), encoding="utf-8", errors="replace") as f:
                    return f.read()
            except OSError:
                return None
        spec = ":" + path if where == "cached" else f"{where}:{path}"
        if spec not in self.known_texts:
            code, out = self.run("show", spec, ok=(0, 128))
            if code != 0:
                return None
            self.known_texts[spec] = out
        return self.known_texts[spec]

    def at_top(self):
        """root が作業ツリーの一番上か（.git は、git worktree の作業ツリーではファイル）。"""
        return os.path.lexists(os.path.join(self.root, ".git"))

    def read_many(self, paths, where):
        """複数の path を 1 回の git cat-file --batch で読む（{path: 本文 か None}）。表の項目ごとに git を呼ぶと、
        実物の規模で gate の時間の上限（20 秒）を超えて検査が外れるため（CR-187 B1 の実装の審査 rev.1）。"""
        if where == "worktree":
            return {p: self.read(p, "worktree") for p in paths}
        prefix = ":" if where == "cached" else f"{where}:"
        texts = self.batch([prefix + p for p in paths])
        self.known_texts.update((x, t) for x, t in texts.items() if t is not None)
        return {p: texts[prefix + p] for p in paths}

    def batch(self, specs):
        """:<path> と <rev>:<path> を混ぜて 1 回で読む。無い物・blob でない物は None。"""
        out = {x: None for x in specs}
        ok = [x for x in out if "\n" not in x and "\r" not in x]
        if not ok:
            return out
        stdin = "".join(x + "\n" for x in ok).encode("utf-8")
        try:
            r = subprocess.run(["git", "-c", "core.quotepath=off", "cat-file", "--batch"], cwd=self.root, input=stdin,
                               capture_output=True, env=self.env)
        except FileNotFoundError:
            raise InputError("git が見つからない")
        if r.returncode != 0:
            raise InputError(f"git cat-file が失敗した（終了コード {r.returncode}）")
        buf, i = r.stdout, 0
        for x in ok:
            j = buf.index(b"\n", i)
            head = buf[i:j].rsplit(b" ", 2)  # 「<sha> <種類> <大きさ>」か「<名前> missing」（名前は空白を含みうる）
            i = j + 1
            if head[-1] in (b"missing", b"ambiguous"):
                continue
            size = int(head[2])
            if head[1] == b"blob":  # ほか（ディレクトリなど）は読めない扱い
                out[x] = buf[i:i + size].decode("utf-8", "replace")
            i += size + 1
        return out


# ------------------------------------------------------------------ 検査
class Checker:
    def __init__(self, git, cfg, config_rel, config_text, keyed=True, explicit=False):
        """config_text: 設定の本文。keyed: 鍵を見るか（commit していない設定では見ない）。explicit: --config の指定。"""
        self.git, self.cfg, self.config_rel = git, cfg, config_rel
        self.config_text, self.keyed, self.explicit = config_text, keyed, explicit
        self.unregistered = None  # 対応表の鍵がある時だけ件数（SUMMARY の unregistered=）
        self.cov_subject = COV_KEY  # H-5c の行の主語
        self.table = None  # この変更の後の対応表の (パス, 項目)。読めた時だけ

    def exclusion(self, path):
        """参照元として見ない時は 'skip'、JSON の鍵を外して見る時は json_fields の集合、普通に見る時は None。"""
        if path == self.config_rel:
            return "skip"
        for e in self.cfg["reference_exclude"]:
            if e["re"].fullmatch(path):
                return set(e["json_fields"]) if "json_fields" in e else "skip"
        return None

    def ref_units(self, hits, where):
        """grep の当たりを、参照元ごとの (参照元, 位置, 候補) にする。json_fields の除外を当てる。"""
        units, json_done, broken = [], set(), set()
        for g, n, text in hits:
            ex = self.exclusion(g)
            if ex == "skip":
                continue
            if isinstance(ex, set) and g in broken:
                ex = None  # JSON として読めないファイルは、全部の行を普通の文書として見る
            if isinstance(ex, set):
                if g in json_done:
                    continue
                json_done.add(g)
                body = self.git.read(g, where)
                try:
                    data = json.loads(body) if body is not None else None
                except ValueError:
                    data = None
                if data is None:
                    broken.add(g)
                else:
                    for kp, s in json_strings(data, ex):
                        for c, _ in extract_refs(s):
                            units.append((g, f"{g}#{kp}", c))
                    continue
            for c, _ in extract_refs(text):
                units.append((g, f"{g}:{n}", c))
        return units

    def run(self, mode, base):
        git, cfg = self.git, self.cfg
        index = git.ls_files()
        lines_h1, lines_h2, lines_h3, lines_h4 = [], [], [], []
        if mode == "all":
            tree = set(index)
            head_files, base_ref, diff = [], None, DiffResult(set(), set(), set(), {}, set())
        else:
            base_rev = base or "HEAD"
            base_ref = base_rev if git.has_rev(base_rev) else None
            head_files = git.tree_files(base_ref)
            diff = git.diff(base_ref or EMPTY_TREE, cached=(mode == "staged"))
            tree = (set(index) | diff.added) - diff.deleted
        added, deleted = diff.added, diff.deleted
        where = "worktree" if mode == "worktree" else "cached"
        tree_dirs = _dirs_of(tree)
        toplevel = {p.split("/", 1)[0] for p in (head_files or tree)}

        # H-1・H-2
        targets = sorted(tree) if mode == "all" else sorted(added & tree)
        for p in targets:
            ext = posixpath.splitext(p)[1].lower()
            if ext in cfg["extensions"]:
                r = classify(p, cfg["rules"])
                if r is None or (r["formats"] is not None and ext not in [f.lower() for f in r["formats"]]):
                    lines_h1.append(MSG_H1.format(p=sanitize(p)))
        for d in retired_dirs(targets, cfg["retired_dir_names"]):
            lines_h2.append(MSG_H2.format(d=sanitize(d)))

        # H-3
        violations = 0
        if mode == "all":
            hits = git.grep([r"(docs|workflows|issue|\.claude)/"], "cached", fixed=False)
            seen = set()
            for g, loc, c in self.ref_units(hits, "cached"):
                c2 = c[2:] if c.startswith("./") else c
                if not c2.startswith(REPORT_PREFIX):
                    continue
                if any(x in tree or x in tree_dirs for x in resolve(c, g, toplevel)):
                    continue
                key = (loc, c)
                if key not in seen:
                    seen.add(key)
                    lines_h3.append((loc, MSG_H3R.format(g=sanitize(loc), c=sanitize(c))))
        elif deleted:
            ydirs = {d for p in deleted for d in _ancestors(p) if d not in tree_dirs}
            words = sorted({posixpath.basename(p) for p in deleted} | {posixpath.basename(d) for d in ydirs})
            hits = [h for h in git.grep(words, where) if h[0] in tree]
            seen = set()
            for g, loc, c in self.ref_units(hits, where):
                cands = resolve(c, g, toplevel)
                if not cands or any(x in tree or x in tree_dirs for x in cands):
                    continue
                for x in sorted(cands):
                    if x in deleted:
                        p = x
                    elif x in ydirs and "/" in x:
                        p = x + "/"
                    else:
                        continue
                    if (loc, p) not in seen:
                        seen.add((loc, p))
                        lines_h3.append((loc, MSG_H3.format(g=sanitize(loc), p=sanitize(p))))
                    break
            violations += len(seen)

        # H-4
        new = set()
        if mode != "staged" or self.may_add_orphans(set(head_files), tree, base_ref, diff, toplevel):
            new = after = self.orphans(tree, where, toplevel)
            if after & set(head_files):  # 基準の木に無い物だけなら、基準の木で孤立していたかは結果に効かない（CR-154）
                new = after - self.orphans(set(head_files), base_ref, toplevel)
        for p in sorted(new):
            lines_h4.append(MSG_H4.format(p=sanitize(p)))

        lines_h3.sort(key=lambda t: _loc_key(t[0]))
        reports = sum(1 for _, s in lines_h3 if s.startswith("REPORT"))
        out = lines_h1 + lines_h2 + [s for _, s in lines_h3] + lines_h4
        nviol = len(lines_h1) + len(lines_h2) + violations + len(lines_h4)
        cov_lines = self.coverage(mode, base_ref, set(head_files), tree, diff)
        out += cov_lines
        cov_reports = sum(1 for x in cov_lines if x.startswith("REPORT "))
        nviol += len(cov_lines) - cov_reports
        reports += cov_reports
        broken = self.broken_docs(mode, diff, where)
        out += broken
        nviol += len(broken)
        if mode == "staged" and not nviol:  # 時間がかかるので最後に置き、もう止まる変更では動かさない
            stale = self.stale_list(diff, tree)
            out += stale
            nviol += len(stale)
        return out, nviol, reports

    # -------------------------------------------------------------- docs の JSON と、対応表から作る一覧（H-8・H-7）
    def broken_docs(self, mode, diff, where):
        if mode == "all" or self.unregistered is None:  # None は、対応表の鍵が無い
            return []
        paths = sorted(p for p in diff.changed - diff.deleted if p.startswith("docs/") and p.endswith(".json"))
        known = {} if where == "worktree" else self.git.known_texts
        rest = [p for p in paths if ":" + p not in known]
        texts = self.git.read_many(rest, where) if rest else {}
        out = []
        for p in paths:
            text = texts[p] if p in texts else known[":" + p]
            if text is None:
                out.append(sanitize(MSG_H8_NONE.format(p=p)))
                continue
            try:
                _load_json(text)
            except json.JSONDecodeError as x:
                out.append(sanitize(MSG_H8.format(p=p, n=x.lineno)))
        return out

    def stale_list(self, diff, tree):
        if self.table is None:
            return []
        table, entries = self.table
        if table not in diff.changed or LIST_HTML in diff.changed or not {table, LIST_HTML, SITE, PORTAL} <= tree:
            return []
        try:
            why = self._list_state(table, entries, tree)
        except Exception as x:  # noqa: BLE001 — 確かめられない時は止める側に倒す
            why = type(x).__name__
        if why is None:
            return []
        return [MSG_H7 if why == STALE else MSG_H7_UNKNOWN.format(r=why)]

    def _list_state(self, table, entries, tree):
        """index の中身を一時の場所に写し、生成器で一覧を比べる。答えは page_state と同じ。"""
        site = only_pages(_load_json(self.git.read(SITE, "cached")), entries)
        if site is None:
            return None
        top = tempfile.mkdtemp(prefix="doc-hygiene-")
        try:
            os.mkdir(os.path.join(top, ".git"))  # 生成器は、.git のある所を repo の一番上と見る
            # 一覧でない HTML は比べないので写さない（写すと 2 倍の時間がかかった。無い HTML の DP-31 は page_state が見ない）
            files = sorted(p for p in tree if p in (table, PORTAL, LIST_HTML)
                           or p.startswith("docs/") and not p.endswith(".html"))
            self.git.run("checkout-index", "-z", "--stdin", "--prefix=" + top.replace(os.sep, "/") + "/",
                         stdin="".join(p + "\0" for p in files).encode("utf-8"))
            with open(os.path.join(top, SITE), "w", encoding="utf-8") as f:
                json.dump(site, f, ensure_ascii=False)
            # --no-subsites: 写しに無い下位サイトの HTML の DP-31 を、page_state が「比べ終えた」と読み違えないように
            p = subprocess.run([sys.executable, "-S", PORTAL, "verify", "--no-subsites", SITE], cwd=top,
                               capture_output=True,
                               env=dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1"))
            return page_state(p.returncode, p.stdout.decode("utf-8", "replace"))
        finally:
            shutil.rmtree(top, ignore_errors=True)

    # -------------------------------------------------------------- 対応表（H-5・H-5b・H-5c・H-5e・H-6・H-6d）
    def coverage(self, mode, base_ref, head_files, tree, diff):
        self.cov_subject = COV_KEY
        try:
            return self._coverage(mode, base_ref, head_files, tree, diff)
        except Exception as x:  # noqa: BLE001 — 表は信頼しない書き手が書くので、例外でも止める側に倒す
            return [sanitize(MSG_H5C_EXC.format(k=self.cov_subject, e=type(x).__name__))]

    def _key_lines(self, mode, base_ref, tree):
        """(この変更の後の設定, 基準の設定, H-5e の行)。鍵の無い設定は None。"""
        aud = self.config_rel
        new = _json_or_none(self.config_text) if self.keyed else None
        new = new if _has_key(new) else None
        if self.explicit:
            return new, None, []
        if mode == "all":
            lost = new is None and COV_DEFAULT in tree
            return new, None, [MSG_H5E.format(a=aud, r=WHY_TABLE_ONLY)] if lost else []
        base = _json_or_none(self.git.read(aud, base_ref)) if base_ref else None
        if not _has_key(base):
            return new, None, []
        if new is None:
            return new, base, [MSG_H5E.format(a=aud, r="coverage_config を消した")]
        if new[COV_KEY] != base[COV_KEY]:
            return new, base, [MSG_H5E.format(a=aud, r="coverage_config の値を変えた")]
        return new, base, []

    def _load_table(self, val, where, hook=None):
        """(表, None) か (None, 読めない理由)。"""
        text = self.git.read(val, where)
        if text is None:
            return None, "無い"
        try:
            return load_coverage(json.loads(text, object_pairs_hook=hook)), None
        except CoverageError as x:
            return None, str(x)
        except ValueError:
            return None, "JSON として読めない"

    def _entry_lines(self, scope, entries, kinds, tree, where):
        """scope の項目の H-5b の行。page と文書は 1 回の read_many で読む。"""
        need = set()
        for k in scope:
            docs = entries[k].get("docs")
            need |= {d.split("#", 1)[0] for d in docs if isinstance(d, str)} if isinstance(docs, list) else set()
        cache = self.git.read_many(sorted(need & tree), where)
        ctx = {"tree": tree, "kinds": kinds, "sections": lambda page: _section_ids(_json_or_none(cache.get(page))),
               "text": cache.get}
        return [MSG_H5B.format(p=k, r=r) for k in sorted(scope) for r in entry_problems(k, entries[k], ctx)]

    def _progress_only(self, pages, diff, base_ref, where):
        """pages のうち、この変更の違いが進み具合の欄だけの物。"""
        if not pages:
            return set()
        before = {new: was for was, new in diff.renamed.items()}
        olds = self.git.read_many(sorted(before.get(p, p) for p in pages), base_ref)
        news = self.git.read_many(sorted(pages), where)
        return {p for p in pages if only_progress_changed(olds[before.get(p, p)], news[p])}

    def _stale_lines(self, diff, old, entries, kinds, base_ref, where):
        """H-6 と H-6d の行。old は基準の表の項目、entries・kinds はこの変更の後の表の物。"""
        gone = {p for p in diff.deleted if kind_of(diff.renamed.get(p, ""), kinds) is None}
        fixed = diff.changed - diff.deleted  # 消した page と、改名した page の古いパスは直しに数えない
        rows = rows_changed(diff.changed, gone, set(old))
        linked = {p for k in rows for e in (old[k], entries.get(diff.renamed.get(k, k))) if e for p in pages_of(e)}
        fixed -= self._progress_only(linked & fixed, diff, base_ref, where)
        stale, notes = [], []
        for key in sorted(k for k in old if old[k].get("status") == "reflected"):
            write = diff.renamed.get(key, key)
            new = entries.get(write)
            status = new.get("status") if new else None
            pages = pages_of(old[key])
            also = pages_of(new) if status == "reflected" else []
            if key in rows and not fixed.intersection(pages + also) and not new_verified(write, new, old[key]):
                stale.append(MSG_H6.format(p=key, d="、".join(pages), w=write))
            elif status in STATUSES and status != "reflected":
                notes.append(MSG_H6D.format(p=write, s=status))
        return stale + notes

    def _coverage(self, mode, base_ref, head_files, tree, diff):
        where = "worktree" if mode == "worktree" else "cached"
        new_aud, base_aud, lines_e = self._key_lines(mode, base_ref, tree)
        if new_aud is None:
            return [sanitize(x) for x in lines_e]
        self.unregistered = 0  # 鍵がある時だけ SUMMARY に unregistered を付ける（この後の例外でも付く）
        val, why = new_aud[COV_KEY], None
        if '"' + COV_KEY + '"' not in self.config_text:  # gate は生の文字列で鍵を見る
            why = "鍵の名前を素の文字で書いていない"
        elif not isinstance(val, str):
            why = "coverage_config が文字列でない"
        elif not is_repo_relative(val):
            why = "coverage_config がリポジトリ相対でない"
        if why:
            return [sanitize(x) for x in lines_e + [MSG_H5C.format(k=COV_KEY, r=why)]]
        self.cov_subject = val
        seam = os.environ.get("DOC_HYGIENE_TEST_RAISE")
        if seam == "coverage":
            raise RuntimeError("test")
        if seam == "coverage-git":
            raise InputError("test")
        new_cov, why = self._load_table(val, where, _unique_pairs)
        if why:
            return [sanitize(x) for x in lines_e + [MSG_H5C.format(k=val, r=why)]]
        base_cov = None
        if base_aud is not None and is_repo_relative(base_aud[COV_KEY]):
            base_cov = self._load_table(base_aud[COV_KEY], base_ref)[0]
        kinds, entries = new_cov["kinds"], new_cov["entries"]
        self.table = (val, entries)
        candidates, scope, stale = (tree if mode == "all" else diff.added & tree), set(entries), []
        if base_cov is not None:
            old = base_cov["entries"]
            lines_e += [MSG_H5E_NARROW.format(k=val, i=kid) for kid in narrowed(base_cov, new_cov, head_files | tree)]
            candidates = candidates | (set(old) & tree)
            scope = {k for k in entries if k not in old or entries[k] != old[k]} | (set(entries) & diff.deleted)
            stale = self._stale_lines(diff, old, entries, kinds, base_ref, where)
        unreg = {f for f in candidates if f not in entries and kind_of(f, kinds)}
        self.unregistered = len(unreg)
        return [sanitize(x) for x in lines_e + [MSG_H5.format(p=f) for f in sorted(unreg)]
                + self._entry_lines(scope, entries, kinds, tree, where) + stale]

    def targets(self, tree):
        """H-4 の対象の md。"""
        return {p for p in tree if p.endswith(".md") and any(r.fullmatch(p) for r in self.cfg["orphan_scope"])
                and not any(e["re"].fullmatch(p) for e in self.cfg["orphan_exclude"])}

    def referenced(self, hits, targets, where, toplevel):
        """grep の当たりの中の参照が指す対象。"""
        names = {}
        for t in targets:
            names.setdefault(posixpath.basename(t), set()).add(t)
        out = set()
        for g, _, c in self.ref_units(hits, where):
            out |= {t for t in names.get(posixpath.basename(c), ()) if t != g}
            out |= {x for x in resolve(c, g, toplevel) if x in targets and x != g}
        return out

    def orphans(self, tree, where, toplevel):
        targets = self.targets(tree)
        if not targets:
            return set()
        hits = [h for h in self.git.grep(sorted({posixpath.basename(t) for t in targets}), where) if h[0] in tree]
        return targets - self.referenced(hits, targets, where, toplevel)

    def may_add_orphans(self, head, tree, base_ref, diff, toplevel):
        """この変更で新しい孤立が生まれうるか。偽なら H-4 は必ず空なので、負荷の高い時に遅い全文の検索を省ける（CR-206）。

        対象の md が同じなら、孤立が生まれるのは、変わったファイルのどれかが自分の参照を失った時だけである。比べるのは
        必ず同じファイルの前と後: 別のファイルへ移った参照は、行き先（属性やリンク）を git grep が読まないことがある。
        確かめられない時は真を返し、今までどおり全部を調べる。"""
        try:
            targets = self.targets(tree)
            if not targets or targets != self.targets(head) or head - tree:
                return True
            if diff.retyped or self.config_rel in diff.changed or not self.git.at_top():
                return True
            # 復号・行の分け方・段の番号（:0:a.txt は a.txt）で、別のファイルの名前に読める名前。変わっていない物も見る
            if any(c in p for p in tree for c in "\ufffd\n:"):
                return True
            paths = sorted(p for p in diff.changed & head if self.exclusion(p) != "skip")
            texts = self.git.batch([x for p in paths for x in (f"{base_ref}:{p}", ":" + p)])
            if None in texts.values() or any(c in texts[":" + p] for p in paths for c in "\0\ufffd"):
                return True  # git grep -I は NUL のあるファイルを読まない
            self.git.known_texts.update(texts)
            named = re.compile("|".join(re.escape(posixpath.basename(t)) for t in sorted(targets)))

            def refs(path, spec, where):
                hits = [(path, n, line) for n, line in enumerate(texts[spec].split("\n"), 1) if named.search(line)]
                return self.referenced(hits, targets, where, toplevel)
            return any(refs(p, f"{base_ref}:{p}", base_ref) - refs(p, ":" + p, "cached") for p in paths)
        except Exception:  # noqa: BLE001 — 省けると言い切れない時は、全部を調べる側に倒す
            return True


def _loc_key(loc):
    m = re.match(r"^(.*):(\d+)$", loc)
    return (m.group(1), int(m.group(2)), "") if m else (loc.split("#", 1)[0], 0, loc)


def _blocked(rel, why):
    """設定が無い・読めないので H-1〜H-4 を走らせられない時の H-5e。"""
    print(sanitize(MSG_H5E.format(a=rel, r=why)))
    print("SUMMARY violations=1 reports=0 unregistered=0")
    return 1


def _find_config(gv, rel, mode, base):
    """--config の無い時の設定。(本文 か None, commit していない設定か, 基準の木に鍵があるか)。"""
    text = gv.read(rel, "worktree" if mode == "worktree" else "cached")
    old = gv.read(rel, base) if gv.has_rev(base) else None
    if text is None and old is None and mode != "worktree":
        return gv.read(rel, "worktree"), True, False
    return text, False, _has_key(_json_or_none(old))


def _check(a, root, config):
    rel = os.path.relpath(os.path.abspath(config), os.path.abspath(root)).replace(os.sep, "/")
    gv = GitView(root)
    uncommitted = base_key = False
    if a.config:
        if not os.path.isfile(config):
            return 0
        with open(config, "rb") as f:
            text = f.read().decode("utf-8", "replace")
        gv.check_repo()
    else:
        try:
            gv.check_repo()
        except NotARepoError:
            if os.path.isfile(config):
                raise
            return 0
        try:
            text, uncommitted, base_key = _find_config(gv, rel, a.mode, "HEAD" if a.mode == "all" else a.base or "HEAD")
        except Exception as x:  # noqa: BLE001 — 確かめられない時は黙って 0 にせず、評価できないとして知らせる
            print(f"doc_hygiene: 基準の木の doc-audience.json を確かめられない（{type(x).__name__}）", file=sys.stderr)
            return 2
        if text is None:
            if a.mode == "all":
                return _blocked(rel, WHY_TABLE_ONLY) if COV_DEFAULT in gv.ls_files() else 0
            return _blocked(rel, "消した") if base_key else 0
    try:
        cfg = load_config(json.loads(text))
    except ValueError as x:
        if base_key and a.mode != "all":
            return _blocked(rel, "読めない")
        reason = x if isinstance(x, ConfigError) else type(x).__name__
        print(f"doc_hygiene: {os.path.basename(config)} を読めない（{reason}）", file=sys.stderr)
        return 2
    checker = Checker(gv, cfg, rel, text, keyed=not uncommitted, explicit=bool(a.config))
    out, nviol, reports = checker.run(a.mode, a.base)
    for line in out:
        print(line)
    unreg = checker.unregistered
    print(f"SUMMARY violations={nviol} reports={reports}" + (f" unregistered={unreg}" if unreg is not None else ""))
    return 1 if nviol else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="doc_hygiene.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    g = c.add_mutually_exclusive_group(required=True)
    g.add_argument("--staged", action="store_const", dest="mode", const="staged")
    g.add_argument("--worktree", action="store_const", dest="mode", const="worktree")
    g.add_argument("--all", action="store_const", dest="mode", const="all")
    c.add_argument("--base")
    c.add_argument("--root")
    c.add_argument("--config")
    a = ap.parse_args(argv)
    root = a.root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    config = a.config or os.path.join(root, ".claude", "doc-audience.json")
    try:
        if os.environ.get("DOC_HYGIENE_TEST_RAISE") == "exit1":
            sys.exit(1)
        if os.environ.get("DOC_HYGIENE_TEST_RAISE") == "1":
            raise RuntimeError("test")
        return _check(a, root, config)
    except InputError as x:
        print(f"doc_hygiene: {x}", file=sys.stderr)
        return 2
    except Exception as x:  # noqa: BLE001 — 想定外は型の名前だけを出して 3
        print(f"doc_hygiene: 想定外の例外（{type(x).__name__}）", file=sys.stderr)
        return 3


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):  # PYTHONUTF8 の無い Windows の Bash では、日本語を出せずに落ちる（CR-206）
        s.reconfigure(encoding="utf-8", errors=s.errors)
    sys.exit(main())
