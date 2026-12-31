"""best_practices_catalog.py — ソフトウェア工学のベストプラクティスの登録簿と、出典つきカタログを検査する。

登録簿は .claude/skills/_shared/best-practices/index.json。登録された各カタログについて、項目が出典
（sources）と根拠（evidence）をデータとして持つことを確かめる。標準ライブラリだけで動く（Python 3.9 以上）。

サブコマンド:
  check [--sources-dir D [--require-bodies ID]...]
                           登録簿と conformant のカタログを検査する。migrating のファイルには最小の検査（読める・ID の
                           重なり・出典・項目の数）だけを当てる。項目の置き場は登録簿の items に書く。合格したら
                           カタログごとの項目の数と、当てた規則を出す。D/<catalog id>/<source id>.html があれば、
                           その sha256 と、verbatim の引用が本文に含まれるかも確かめる。引用を照合できない出典（PDF・url の
                           無い物・not-accessible）は ID を出す。PDF は sha256 だけを見る。conformant のカタログで
                           照合した出典と飛ばした出典の数は、合否によらず最後の行に出す（migrating の引用は照合しない。
                           verified は本文を読めた出典の数で、逐語の引用が無い出典も入る）。
                           --require-bodies で名指しした conformant のカタログは、本文が無い出典（url の無い物と
                           not-accessible は除く）か、sha256 も無い PDF があれば 1。照合できない名指しは 2。
                           migrating のファイルに期限を判定できない出典があれば、INFO の行で数を出す（合否は変えない）。
                           conformant のカタログは、1 つの file か、1 項目 1 file のディレクトリ（index.json の practices に
                           項目の ID を並べ、項目を <ID>.json に置く）。ディレクトリは 1 つのカタログに組んでから同じ検査を
                           当て、組めない時（並びと file の食い違いなど）は 2。
  list                     登録された全カタログの項目 ID・出典 ID・authority（migrating は ID と CR）を出す。
  stale [--today DATE] [--fail]
                           retrieved_on + max_age_days を過ぎた出典（当日はまだ期限内）と、この 2 つの欄が揃わず期限を
                           判定できない出典を出す。migrating のファイルも読む（migrating のディレクトリは
                           anthropic_catalog.py --freshness が見る）。--fail を付けると、1 件でもあれば 1。
                           登録したカタログを読めない時は、--fail が無くても 2。未来の retrieved_on は見つけない。
  scan                     カタログごとに、引いている手順と観点の file を出す。どこからも引かれない物と、
                           owner_skill の中から引かれない物があれば 1（書かれているかだけを見る）。
                           読む場所は CONSUMER の一覧だけ。
                           conformant はファイル名か項目 ID で照らす。migrating は項目の形が違うのでファイル名だけで照らし、
                           見つからなくても違反にしない。
                           使う側に書かれた項目 ID（<領域名>.<名前> と、移行中のカタログの DOC-65 の形）が登録簿に
                           無ければ 1。範囲と列挙の書き方（<領域名>.doc-06〜10）は、先頭の ID だけを見る。領域名・
                           大文字・下線の書き損じと、領域名を省いた書き方は見つけない。ext.id_prefixes の頭で始まる語は、
                           項目に有る ID だけを数え、無い語を誤りにしない（permissions.deny のような一般の語と見分けられない）。移行中のカタログの、
                           ほかの形の ID は見ない。
                           conformant の項目がどこからも引かれず、カタログの ext.uncited（[{ids, reason}]）にも無ければ 1。
                           使う側にファイル名があるカタログは、丸ごと読ませる使い方として全項目が引かれていると数え、
                           ID で引かれている件数を INFO で出す（書いてあるだけで読ませていない物は見分けない）。
                           ext.same_refs（[{marker, files}]）の file は、marker を含む行で同じ項目の組を引いていなければ 1。
                           git に載っている JSON のうち、出典の欄（cites_sources）を持つのに、登録簿の catalogs にも
                           excluded にも無い物があれば 1。path がディレクトリなら、その下も登録済みと見る。
                           excluded の path が実在しない時も 1。読めない JSON は INFO で path を出す（合否は変えない）。
                           採点に使う観点（_shared/criteria-basis.json の scored の置き場）が、principles（公式の原則の
                           ID）・practices（出典のある項目の ID）・operational_reason（出典の無い運用判断の理由）の
                           どれも持たないか、ID が実在しなければ 1（pending に付けてある ID も見る）。宣言の形の誤り・
                           重複・無い file と、map にある観点の無い id も 1。skill の criteria/ の JSON で、カタログでも宣言済み
                           でもない物も 1。まだ付けていない物（pending）は数と課題を INFO で出し、課題が動いていないか、
                           全部に付いたら 1。宣言した file を JSON として読めない時も 1。宣言した file に別の観点の配列が増えたことは見つけない。
  fetch --catalog ID --out D  そのカタログの https の出典を取得して D/<catalog id>/<source id>.html に書く。

共通: --root で repo ルートを指す（省けば script の位置から 4 階層上）。
終了コード: 0 合格 / 1 不合格 / 2 入力・使い方の誤り / 3 想定外の例外。
check・list・stale・scan は何も書き換えず、ネットワークに出ない。どのサブコマンドも環境変数・資格情報を設定として読まない
（fetch の既定の opener は環境変数のプロキシを読まず、https 以外への転送に従わない）。
出力では、root の絶対パスを <root> に、制御文字を \\u001b の形に替える（CI の記録は公開される）。
想定する入力は、repo に変更を入れられる人とエージェントが書いた登録簿とカタログ。壊れた形と書き忘れは見つけるが、
検査を通すために作った値は審査で見る。
"""

import argparse
from datetime import date, timedelta
import hashlib
import html
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import urllib.error
import urllib.request

BASIS_REL = ".claude/skills/_shared/criteria-basis.json"
BASIS_SCHEMA = "criteria-basis/v1"
CRITERIA_FILE = re.compile(r"\.claude/skills/[^/]+/criteria/.+\.json")
BASIS_KEYS = {  # 区分ごとの、行の欄（値は必須か）
    "scored": {"path": True, "at": True, "map": False},
    "pending": {"path": True, "at": True, "cr": True, "reason": True},
    "not_scored": {"path": True, "reason": True},
}
INDEX_REL = ".claude/skills/_shared/best-practices/index.json"
GENERAL_REL = ".claude/skills/_shared/best-practices/general"
CATALOG_SCHEMA = "best-practice-catalog/v1"
INDEX_SCHEMA = "best-practices-index/v1"

AUTHORITIES = ("official-vendor", "standard", "specification", "community-guide", "book", "article", "vendor-skill")
READ_STATUS = ("verbatim", "summary-only", "not-accessible")
NORMATIVITY = ("must", "should", "may")
QUOTE_KINDS = ("verbatim", "paraphrase")
CONFORMANCE = ("conformant", "migrating")
ACTIVE_CR = ("open", "backlog")
UNCONFIRMED = "unconfirmed"
MAX_QUOTE = 300
MAX_QUOTE_UNCONFIRMED = 150
LOCATOR_KEYS = ("url", "doi", "isbn", "standard_id")

SITUATION_KEYS = {"id": True, "when": True, "not_when": False, "practices": True}
CATALOG_KEYS = {"schema": True, "domain": True, "title": True, "sources": True, "practices": True, "ext": False}
SOURCE_KEYS = {
    "id": True, "title": True, "publisher": True, "authority": True, "retrieved_on": True, "max_age_days": True,
    "read_status": True, "license": True, "url": False, "doi": False, "isbn": False, "standard_id": False,
    "authors": False, "sha256": False, "note": False, "ext": False,
}
PRACTICE_KEYS = {
    "id": True, "title": True, "statement": True, "check": True, "normativity": True, "evidence": True,
    "rationale": False, "adaptation": False, "ext": False,
}
EVIDENCE_KEYS = {"source_id": True, "locator": True, "quote": True, "quote_kind": True}
ENTRY_KEYS = {"id": True, "path": True, "domain": True, "owner_skill": True, "conformance": True, "cr": True,
              "items": False}
# items は migrating のファイルでは必須（check_migrating が見る）。項目の置き場（at: 最上位から辿るキー、source: 出典の欄、count: 項目の数、
# unsourced: 出典の無い項目の ID の固定の一覧）
ITEMS_KEYS = {"at": True, "source": True, "count": True, "unsourced": False}
INDEX_KEYS = {
    "schema": True, "policy": True, "authorities": True, "ledger": True, "catalogs": True, "excluded": True,
    "migrating_allowlist": True, "note": False,
}

# scan が使う側として読む file。カタログ・試験・変更の記録・台帳・docs は数えない
CONSUMER = re.compile(
    r"\.claude/skills/(?!_shared/)[^/]+/(?:SKILL\.md|criteria/.+\.json"
    r"|references/(?!(?:.*/)?(?i:changelog|history)[^/]*$).+\.md)"
    r"|workflows/.+\.md|issue/criteria/.+\.json|CLAUDE\.md|AGENTS\.md|REVIEW\.md|\.claude/agent-separation\.md")
# 登録簿の外の JSON で、出典の取得日に使われている欄の名前
FETCHED_KEYS = ("fetched", "fetched_on", "retrieved", "retrieved_on")
_WEB_URL = re.compile(r"(?i)https?://")
SOURCE_ID = re.compile(r"[a-z0-9][a-z0-9-]*")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]*")
SPLIT_ID = re.compile(r"[a-z0-9][a-z0-9.-]*")  # 1 項目 1 file のカタログの項目の ID。file の名前になる
# <領域名>.<この中の語> はファイル名なので、項目の ID と見ない（ci-release.yml など）
FILE_SUFFIXES = {"json", "md", "py", "sh", "html", "htm", "yml", "yaml", "toml", "txt", "svg", "png", "js", "ts", "css",
                 "csv", "ps1", "pptx", "pdf"}
_JSON_ESCAPE = re.compile(r"\\(?:u[0-9A-Fa-f]{4}|.)")
NUMBERED_ID = re.compile(r"([A-Z]+)-\d+")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
SHA256 = re.compile(r"[0-9a-f]{64}")
PDF_MAGIC = b"%PDF-"
_SKIP_BLOCKS = re.compile(r"(?is)<(script|style|noscript)\b[^>]*>.*?</\1\s*>")
# 文中の「< file」や「<&3」から次の > までを消さないよう、名前か ! が続く物だけをタグと見る
_TAG = re.compile(r"</?[A-Za-z!][^>]*>")
_SPACE = re.compile(r"\s+")
# .claude/hooks/doc_hygiene.py の CTRL_RE と同じ組
_CONTROL = re.compile("[\u0000-\u001f\u007f-\u009f\u2028\u2029\u202a-\u202e\u2066-\u2069]")


class InputError(Exception):
    """入力・使い方の誤り（終了コード 2）。"""


# ---------------------------------------------------------------- 出力

def clean(value, root=None):
    """出力する 1 つの欄から、root の絶対パスと生の制御文字を除く。"""
    text = str(value)
    if root is not None:
        full = str(root)
        for form in (full.replace("\\", "\\\\"), full, full.replace("\\", "/")):
            text = text.replace(form, "<root>")
    return _CONTROL.sub(lambda m: "\\u%04x" % ord(m.group()), text)


def say(root, *fields, err=False):
    """欄をタブでつないで 1 行を書く。"""
    (sys.stderr if err else sys.stdout).write("\t".join(clean(f, root) for f in fields) + "\n")


# ---------------------------------------------------------------- 読み込み

def read_json(path):
    """UTF-8（BOM の有無を問わない）の JSON を読む。重複キーは入力の誤り。"""

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise InputError("%s: duplicate key %s" % (path, key))
            result[key] = value
        return result

    try:
        text = Path(path).read_bytes().decode("utf-8-sig")
        return json.loads(text, object_pairs_hook=unique)
    except InputError:
        raise
    except RecursionError:
        raise InputError("%s: JSON の入れ子が深過ぎる" % path) from None
    except (OSError, UnicodeDecodeError, ValueError) as e:
        raise InputError("%s: %s" % (path, e)) from None


def normalize(raw):
    """生の本文（bytes）を引用の照合用の文字列にする。"""
    text = raw.decode("utf-8", "replace")
    text = _SKIP_BLOCKS.sub(" ", text)
    text = _TAG.sub(" ", text)
    text = html.unescape(text)
    return _SPACE.sub(" ", text)


def squash(s):
    return _SPACE.sub(" ", s).strip()


# ---------------------------------------------------------------- 検査（純粋関数）

def _keys(obj, spec, where, errors):
    for key, required in spec.items():
        if required and key not in obj:
            errors.append("%s: %s: 必須の欄が無い" % (where, key))
    for key in obj:
        if key not in spec:
            errors.append("%s: %s: 未知のキー（カタログ固有の欄は ext の下に置く）" % (where, key))


def _text(obj, key, where, errors):
    if key in obj and not (isinstance(obj[key], str) and obj[key].strip()):
        errors.append("%s: %s: 空でない文字列にする" % (where, key))


def _enum(obj, key, allowed, where, errors):
    if key in obj and obj[key] not in allowed:
        errors.append("%s: %s: %r は列挙 %s に無い" % (where, key, obj[key], "|".join(allowed)))


def _ext(obj, where, errors):
    if "ext" in obj and not isinstance(obj["ext"], dict):
        errors.append("%s: ext: object にする" % where)


def _valid_date(value):
    if not (isinstance(value, str) and DATE.fullmatch(value)):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _validate_source(src, where, errors):
    _keys(src, SOURCE_KEYS, where, errors)
    for key in ("title", "publisher", "license"):
        _text(src, key, where, errors)
    _enum(src, "authority", AUTHORITIES, where, errors)
    _enum(src, "read_status", READ_STATUS, where, errors)
    if "retrieved_on" in src and _valid_date(src["retrieved_on"]) is None:
        errors.append("%s: retrieved_on: YYYY-MM-DD の日付にする" % where)
    if "max_age_days" in src:
        value = src["max_age_days"]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            errors.append("%s: max_age_days: 1 以上の整数にする" % where)
    present = [k for k in LOCATOR_KEYS if k in src]
    if not present:
        errors.append("%s: locator: url・doi・isbn・standard_id のどれか 1 つ以上が要る" % where)
    for key in present:
        _text(src, key, where, errors)
    if "url" in src and isinstance(src["url"], str) and not src["url"].lower().startswith("https://"):
        errors.append("%s: url: https の URL にする" % where)
    if "sha256" in src and not (isinstance(src["sha256"], str) and SHA256.fullmatch(src["sha256"])):
        errors.append("%s: sha256: 64 桁の小文字の 16 進にする" % where)
    if "authors" in src and not (isinstance(src["authors"], list)
                                 and all(isinstance(a, str) and a.strip() for a in src["authors"])):
        errors.append("%s: authors: 文字列の配列にする" % where)
    _ext(src, where, errors)


def _validate_evidence(ev, sources, where, errors):
    if not isinstance(ev, dict):
        errors.append("%s: evidence: object にする" % where)
        return
    _keys(ev, EVIDENCE_KEYS, where, errors)
    _text(ev, "locator", where, errors)
    _enum(ev, "quote_kind", QUOTE_KINDS, where, errors)
    quote = ev.get("quote")
    if "quote" in ev and not (isinstance(quote, str) and quote.strip()):
        errors.append("%s: quote: 空でない文字列にする" % where)
        quote = None
    src = sources.get(ev.get("source_id")) if isinstance(ev.get("source_id"), str) else None
    if src is None:
        errors.append("%s: source_id: %r は sources に無い" % (where, ev.get("source_id")))
        return
    if ev.get("quote_kind") == "verbatim" and quote:
        limit = MAX_QUOTE_UNCONFIRMED if src.get("license") == UNCONFIRMED else MAX_QUOTE
        if len(quote) > limit:
            errors.append("%s: quote: too long（%d 文字。上限 %d）" % (where, len(quote), limit))
        if src.get("read_status") == "not-accessible":
            errors.append("%s: quote_kind: not-accessible の出典は paraphrase で引く" % where)


def _validate_situations(rows, practice_ids, top, errors):
    """ext.situations（作業の場面から項目を引く表）を検査する。どの項目も 1 つ以上の場面から引く。"""
    where = "%s top: ext.situations" % top
    if not isinstance(rows, list) or not rows:
        errors.append("%s: 1 件以上の配列にする" % where)
        return
    seen, used = set(), set()
    for i, row in enumerate(rows):
        at = "%s[%d]" % (where, i)
        if not isinstance(row, dict):
            errors.append("%s: object にする" % at)
            continue
        sid = row.get("id")
        if not (isinstance(sid, str) and SLUG.fullmatch(sid)):
            errors.append("%s: id: [a-z0-9-]+ にする" % at)
        else:
            at = "%s:%s" % (where, sid)
            if sid in seen:
                errors.append("%s: id: duplicate（場面の id が重複）" % at)
            seen.add(sid)
        _keys(row, SITUATION_KEYS, at, errors)
        for key in ("when", "not_when"):
            _text(row, key, at, errors)
        refs = row.get("practices")
        if isinstance(refs, list):  # 形の誤りがあっても、正しく引いた分を「引かれていない」と報告しない
            used.update(r for r in refs if isinstance(r, str))
        if not isinstance(refs, list) or not refs or not all(isinstance(r, str) for r in refs):
            errors.append("%s: practices: 項目の id の、空でない配列にする" % at)
            continue
        if len(set(refs)) != len(refs):
            errors.append("%s: practices: duplicate（同じ項目の id が重複）" % at)
        for ref in refs:
            if ref not in practice_ids:
                errors.append("%s: practices: %s がカタログに無い" % (at, ref))
    for pid in sorted(practice_ids - used):
        errors.append("%s: %s がどの場面からも引かれていない" % (where, pid))


def _id_heads(data, top, errors):
    """項目の ID の頭に使ってよい語の集合を返す。ext.id_prefixes が無ければ None（領域名だけ）。"""
    ext = data.get("ext")
    if not isinstance(ext, dict) or "id_prefixes" not in ext:
        return None
    heads = ext["id_prefixes"]
    if not (_names(heads) and all(SLUG.fullmatch(h) for h in heads) and len(set(heads)) == len(heads)):
        errors.append("%s top: ext.id_prefixes: [a-z0-9-]+ の、空でなく重なりの無い配列にする" % top)
        return {h for h in heads if isinstance(h, str)} if isinstance(heads, list) else set()
    return set(heads)


def validate_catalog(data, catalog_id, *, bodies=None):
    """conformant のカタログ 1 件を検査し、エラーの文字列の一覧を返す。

    bodies: {source id: 生の本文 bytes}。与えた出典だけ sha256 と verbatim の引用を照合する。
    """
    errors = []
    top = "%s:" % catalog_id
    if not isinstance(data, dict):
        return ["%s top: schema: JSON の object にする" % top]
    _keys(data, CATALOG_KEYS, top + " top", errors)
    if data.get("schema") != CATALOG_SCHEMA:
        errors.append("%s top: schema: %r にする" % (top, CATALOG_SCHEMA))
    domain = data.get("domain")
    if not (isinstance(domain, str) and SLUG.fullmatch(domain)):
        errors.append("%s top: domain: [a-z0-9-]+ にする" % top)
    _text(data, "title", top + " top", errors)
    _ext(data, top + " top", errors)

    sources = {}
    raw_sources = data.get("sources")
    if not isinstance(raw_sources, list) or not raw_sources:
        errors.append("%s top: sources: 1 件以上の配列にする" % top)
        raw_sources = []
    for i, src in enumerate(raw_sources):
        if not isinstance(src, dict):
            errors.append("%s sources[%d]: object にする" % (top, i))
            continue
        sid = src.get("id")
        if not (isinstance(sid, str) and SOURCE_ID.fullmatch(sid)):
            errors.append("%s sources[%d]: id: [a-z0-9-]+ にする" % (top, i))
            continue
        where = "%s%s" % (top, sid)
        if sid in sources:
            errors.append("%s: id: duplicate（出典の id が重複）" % where)
            continue
        sources[sid] = src
        _validate_source(src, where, errors)

    raw_practices = data.get("practices")
    if not isinstance(raw_practices, list) or not raw_practices:
        errors.append("%s top: practices: 1 件以上の配列にする" % top)
        raw_practices = []
    heads = _id_heads(data, top, errors)
    seen = set()
    for i, pr in enumerate(raw_practices):
        if not isinstance(pr, dict):
            errors.append("%s practices[%d]: object にする" % (top, i))
            continue
        pid = pr.get("id")
        where = "%s%s" % (top, pid if isinstance(pid, str) else "practices[%d]" % i)
        head, _, slug = pid.partition(".") if isinstance(pid, str) else (None, "", "")
        if not (SLUG.fullmatch(slug.replace(".", "-")) and (head == domain if heads is None else head in heads)):
            errors.append("%s: id: <domain>.<slug> の形にし、domain を %r にする" % (where, domain) if heads is None else
                          "%s: id: <頭>.<slug> の形にし、頭を ext.id_prefixes から選ぶ" % where)
        elif pid in seen:
            errors.append("%s: id: duplicate（項目の id が重複）" % where)
        if isinstance(pid, str):
            seen.add(pid)
        _keys(pr, PRACTICE_KEYS, where, errors)
        for key in ("title", "statement", "check", "rationale", "adaptation"):
            _text(pr, key, where, errors)
        _enum(pr, "normativity", NORMATIVITY, where, errors)
        _ext(pr, where, errors)
        evidence = pr.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            errors.append("%s: evidence: 1 件以上の根拠が要る" % where)
            continue
        for ev in evidence:
            _validate_evidence(ev, sources, where, errors)
        cited = [sources.get(ev["source_id"]) if isinstance(ev.get("source_id"), str) else None
                 for ev in evidence if isinstance(ev, dict)]
        if pr.get("normativity") == "must" and cited and all(
                s is not None and s.get("license") == UNCONFIRMED for s in cited):
            errors.append("%s: normativity: license が未確認の出典だけを根拠にする項目は must にしない" % where)

    for unused in sorted((heads or set()) - {pid.split(".", 1)[0] for pid in seen}):
        errors.append("%s top: ext.id_prefixes: %s で始まる項目が無い" % (top, unused))

    ext = data.get("ext")
    if isinstance(ext, dict) and "situations" in ext:
        _validate_situations(ext["situations"], seen, top, errors)

    if bodies:
        for sid, body in bodies.items():
            src = sources.get(sid)
            if src is None:
                continue
            actual = hashlib.sha256(body).hexdigest()
            if src.get("sha256") and actual != src["sha256"]:
                errors.append("%s%s: sha256: 本文と合わない（出典が取得時から変わった。今の本文は %s）" % (top, sid, actual))
            if body.startswith(PDF_MAGIC):  # 標準ライブラリでは文字を取り出せない。cmd_check が ID を出す
                continue
            text = normalize(body)
            for pr in raw_practices:
                if not isinstance(pr, dict):
                    continue
                for ev in pr["evidence"] if isinstance(pr.get("evidence"), list) else []:
                    if (isinstance(ev, dict) and ev.get("source_id") == sid and ev.get("quote_kind") == "verbatim"
                            and isinstance(ev.get("quote"), str) and squash(ev["quote"]) not in text):
                        errors.append("%s%s: quote: not found（%s の本文に逐語で無い）" % (top, pr.get("id"), sid))
    return errors


def _names(value):
    return isinstance(value, list) and bool(value) and all(isinstance(v, str) and v.strip() for v in value)


def _validate_items_spec(spec, where):
    if not isinstance(spec, dict):
        return ["%s: object にする" % where]
    errors = []
    _keys(spec, ITEMS_KEYS, where, errors)
    if "at" in spec and not _names(spec["at"]):
        errors.append("%s: at: 最上位から辿るキーの、空でない配列にする" % where)
    _text(spec, "source", where, errors)
    count = spec.get("count")
    if "count" in spec and (isinstance(count, bool) or not isinstance(count, int) or count < 1):
        errors.append("%s: count: 1 以上の整数にする" % where)
    ids = spec.get("unsourced")
    if "unsourced" in spec and not (_names(ids) and len(set(ids)) == len(ids)):
        errors.append("%s: unsourced: 項目の ID の、空でなく重なりの無い配列にする（無ければ欄を書かない）" % where)
    return errors


def _has_source(value):
    if isinstance(value, list):
        return bool(value) and all((isinstance(v, dict) and v) or (isinstance(v, str) and v.strip()) for v in value)
    return isinstance(value, str) and bool(value.strip())


def validate_migrating(data, catalog_id, spec):
    """migrating のカタログ 1 件に最小の検査を当て、（エラーの一覧, 項目の数）を返す。

    spec: 登録簿の items。形が違うカタログなので、項目の置き場と出典の欄だけを spec で受け取る。
    """
    top = "%s:" % catalog_id
    errors = _validate_items_spec(spec, "index: %s: items の宣言" % catalog_id)
    if errors:
        return errors, 0
    level = [data]
    for key in spec["at"]:
        below = []
        for node in level:
            if not isinstance(node, dict) or not isinstance(node.get(key), list):
                return ["%s top: items.at: %s を配列として辿れない" % (top, key)], 0
            below += node[key]
        level = below

    unsourced = set(spec.get("unsourced") or [])
    seen, bare = set(), set()
    for i, item in enumerate(level):
        iid = item.get("id") if isinstance(item, dict) else None
        if not (isinstance(iid, str) and iid.strip()):
            errors.append("%s items[%d]: id: 空でない文字列の id を持つ object にする" % (top, i))
            continue
        if iid in seen:
            errors.append("%s%s: id: duplicate（項目の id が重複）" % (top, iid))
        seen.add(iid)
        if not _has_source(item.get(spec["source"])):
            bare.add(iid)
            if iid not in unsourced:
                errors.append("%s%s: %s: 出典が 1 件以上要る" % (top, iid, spec["source"]))
    for iid in sorted(unsourced - bare):
        errors.append("index: %s: items.unsourced: %s は項目に無いか、出典を持つ。一覧から外す" % (catalog_id, iid))
    if len(level) > spec["count"]:
        errors.append("%s top: 項目が %d 件ある（items.count は %d）。移行中のカタログには項目を足さない。"
                      "先に conformant へ移す" % (top, len(level), spec["count"]))
    elif not level:
        errors.append("%s top: 項目が 1 件も無い" % top)
    elif len(level) < spec["count"]:
        errors.append("index: %s: items.count: 項目が減ったので、count を %d にする" % (catalog_id, len(level)))
    return errors, len(level)


def _rel_path_ok(value):
    if not (isinstance(value, str) and value.strip()) or "\\" in value:
        return False
    if value.startswith("/") or re.match(r"[A-Za-z]:", value):
        return False
    return ".." not in PurePosixPath(value).parts


def validate_index(index, root, ledger):
    """登録簿を検査する。root は repo ルート、ledger は課題台帳（dict）。"""
    errors = []
    root = Path(root)
    if not isinstance(index, dict):
        return ["index: top: schema: JSON の object にする"]
    _keys(index, INDEX_KEYS, "index: top", errors)
    if index.get("schema") != INDEX_SCHEMA:
        errors.append("index: top: schema: %r にする" % INDEX_SCHEMA)
    _text(index, "policy", "index: top", errors)
    authorities = index.get("authorities")
    if not isinstance(authorities, dict) or set(authorities) != set(AUTHORITIES):
        errors.append("index: top: authorities: 列挙 %s と同じキーにする" % "|".join(AUTHORITIES))
    allow = index.get("migrating_allowlist")
    if not isinstance(allow, list):
        errors.append("index: top: migrating_allowlist: 配列にする")
        allow = []
    active = {f.get("id") for f in (ledger.get("findings") or []) if isinstance(f, dict)
              and f.get("status") in ACTIVE_CR} if isinstance(ledger, dict) else set()
    known = {f.get("id") for f in (ledger.get("findings") or []) if isinstance(f, dict)} \
        if isinstance(ledger, dict) else set()

    general_dir = (root / GENERAL_REL).resolve()
    registered = set()
    ids = set()
    entries = index.get("catalogs")
    if not isinstance(entries, list) or not entries:
        errors.append("index: top: catalogs: 1 件以上の配列にする")
        entries = []
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict):
            errors.append("index: catalogs[%d]: object にする" % i)
            continue
        cid = entry.get("id")
        where = "index: %s" % (cid if isinstance(cid, str) else "catalogs[%d]" % i)
        if not (isinstance(cid, str) and SLUG.fullmatch(cid)):
            errors.append("%s: id: [a-z0-9-]+ にする" % where)
        elif cid in ids:
            errors.append("%s: id: duplicate（カタログの id が重複）" % where)
        if isinstance(cid, str):
            ids.add(cid)
        _keys(entry, ENTRY_KEYS, where, errors)
        _enum(entry, "conformance", CONFORMANCE, where, errors)
        path = entry.get("path")
        if not _rel_path_ok(path):
            errors.append("%s: path: repo ルートからの / 区切りの相対パスにする（絶対パスと .. は不可）" % where)
            continue
        full = (root / path).resolve()
        if not full.exists():
            errors.append("%s: path: %s が無い" % (where, path))
            continue
        registered.add(full)
        if "items" in entry and (entry.get("conformance") != "migrating" or full.is_dir()):
            errors.append("%s: items: migrating で、path がファイルのカタログだけに書く" % where)
        in_general = full.parent == general_dir
        if entry.get("conformance") == "migrating":
            if in_general:
                errors.append("%s: conformance: general/ のカタログは conformant に限る" % where)
            if cid not in allow:
                errors.append("%s: migrating_allowlist: 移行中を許す一覧に無い" % where)
            cr = entry.get("cr")
            if not isinstance(cr, str) or cr not in known:
                errors.append("%s: cr: 課題台帳に実在する CR を書く（%r）" % (where, cr))
            elif cr not in active:
                errors.append("%s: cr: %s は open か backlog でない" % (where, cr))
        elif entry.get("conformance") == "conformant" and not catalog_exists(full):
            errors.append("%s: path: conformant のカタログは、1 つの JSON ファイルか、index.json のあるディレクトリにする" % where)
    if general_dir.is_dir():
        for p in sorted(general_dir.glob("*.json")):
            if p.resolve() not in registered:
                errors.append("index: general: %s: 登録簿に無い" % p.name)
    for i, ex in enumerate(index.get("excluded") or []):
        if not (isinstance(ex, dict) and _rel_path_ok(ex.get("path"))
                and isinstance(ex.get("reason"), str) and ex["reason"].strip()):
            errors.append("index: excluded[%d]: path と reason を持たせる" % i)
    return errors


def conformant_entries(index):
    return [e for e in index.get("catalogs") or [] if isinstance(e, dict) and e.get("conformance") == "conformant"
            and isinstance(e.get("id"), str)]


def check_practice_ids_across(catalogs):
    """カタログをまたいだ項目 id の重複を返す。catalogs: [(catalog id, data)]"""
    errors = []
    owner = {}
    for cid, data in catalogs:
        for pr in (data.get("practices") or []) if isinstance(data, dict) else []:
            pid = pr.get("id") if isinstance(pr, dict) else None
            if not isinstance(pid, str):
                continue
            if pid in owner and owner[pid] != cid:
                errors.append("%s:%s: id: duplicate（%s と重複）" % (cid, pid, owner[pid]))
            owner.setdefault(pid, cid)
    return errors


def _expiry(src):
    """出典の期限の日付。retrieved_on と max_age_days から決められなければ None。"""
    if not isinstance(src, dict):
        return None
    got, age = _valid_date(src.get("retrieved_on")), src.get("max_age_days")
    if got is None or isinstance(age, bool) or not isinstance(age, int) or age < 1:
        return None
    try:
        return got + timedelta(days=age)
    except OverflowError:
        return None


def source_expiries(data):
    """カタログの出典を [(出典の id, 期限の日付か None)] で返す。sources は配列でも、id をキーにした object でもよい。"""
    sources = data.get("sources")
    if isinstance(sources, dict):
        pairs = list(sources.items())
    elif isinstance(sources, list):
        pairs = []
        for i, src in enumerate(sources):
            sid = src.get("id") if isinstance(src, dict) else None
            pairs.append((sid if isinstance(sid, str) and sid.strip() else "sources[%d]" % i, src))
    else:
        pairs = []
    # 出典を 1 件も読めないことを、期限内と読み違えない
    return [(sid, _expiry(src)) for sid, src in pairs] or [("sources", None)]


def stale_sources(catalogs, today):
    """期限を過ぎた出典と、期限を判定できない出典を [(catalog id, 出典の id, 期限か None)] で返す。期限の当日はまだ期限内。"""
    return [(cid, sid, expires) for cid, data in catalogs for sid, expires in source_expiries(data)
            if expires is None or expires < today]


def undated_text(ids):
    return "期限を判定できない出典 %d 件（retrieved_on と max_age_days が要る）: %s" % (len(ids), ", ".join(ids[:3]))


def mentions(text, name, ids):
    """text に、カタログのファイル名か項目の完全な ID が 1 つでも書かれているか。"""
    found = [r"(?<![A-Za-z0-9_.-])%s(?![A-Za-z0-9_-]|\.[A-Za-z0-9])" % re.escape(name)]
    found += [r"(?<![A-Za-z0-9_.-])%s(?![A-Za-z0-9_-]|\.[A-Za-z0-9])" % re.escape(i) for i in ids]
    return re.search("|".join(found), text) is not None


def catalog_consumers(index, catalogs, texts):
    """[(登録の行, 引いている file の一覧)] を返す。path の形が不正な行は一覧を None にする。

    texts: {repo ルートからのパス: 本文}
    """
    data_by_id = dict(catalogs)
    entries = [e if isinstance(e, dict) else {} for e in index.get("catalogs") or []]
    own = {e["path"] for e in entries if _rel_path_ok(e.get("path"))}
    out = []
    for entry in entries:
        if not _rel_path_ok(entry.get("path")):
            out.append((entry, None))
            continue
        practices = (data_by_id.get(entry.get("id")) or {}).get("practices") or []
        ids = [p["id"] for p in practices if isinstance(p, dict) and isinstance(p.get("id"), str)]
        name = PurePosixPath(entry["path"]).name
        out.append((entry, sorted(rel for rel, text in texts.items()
                                  if rel not in own and mentions(text, name, ids))))
    return out


def item_id_pattern(domains, prefixes):
    """使う側の文から項目の ID を拾う式。domains は conformant の領域名、prefixes は DOC-65 の DOC の部分。

    まとめて指す書き方（<領域名>.<組>.*）は拾わない。ファイル名も拾うので、cited_ids で除く。
    """
    kinds = []
    if domains:
        kinds.append(r"(?:%s)\.[a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)*"
                     % "|".join(sorted(map(re.escape, domains))))
    if prefixes:
        kinds.append(r"(?:%s)-\d+" % "|".join(sorted(prefixes)))
    return re.compile(r"(?<![A-Za-z0-9_.-])(?:%s)(?![A-Za-z0-9_-]|\.[A-Za-z0-9*])" % "|".join(kinds or ["(?!)"]))


def cited_ids(pattern, text):
    return {i for i in pattern.findall(text) if not FILE_SUFFIXES.intersection(i.split(".")[1:])}


def _all_ids(node):
    """JSON のどの深さにある物も含めて、id の文字列を返す。"""
    if isinstance(node, dict):
        if isinstance(node.get("id"), str):
            yield node["id"]
        node = list(node.values())
    if isinstance(node, list):
        for value in node:
            yield from _all_ids(value)


def _scan_ext(cid, ext):
    """カタログの ext から (uncited の ID の集合, same_refs の行の一覧, エラーの一覧) を読む。"""
    def texts(value, least):
        return isinstance(value, list) and len(value) >= least and all(isinstance(v, str) and v.strip() for v in value)

    ext = ext if isinstance(ext, dict) else {}
    rows, same = ext.get("uncited", []), ext.get("same_refs", [])
    if not (isinstance(rows, list) and all(
            isinstance(r, dict) and texts(r.get("ids"), 1) and texts([r.get("reason")], 1) for r in rows)):
        return set(), [], ["%s: ext.uncited: [{ids: [ID], reason: 引かれていない理由}] にする" % cid]
    if not (isinstance(same, list) and all(
            isinstance(r, dict) and texts([r.get("marker")], 1) and texts(r.get("files"), 2) for r in same)):
        return set(), [], ["%s: ext.same_refs: [{marker: 目印の語, files: [2 つ以上の file]}] にする" % cid]
    return {i for r in rows for i in r["ids"]}, same, []


def practice_references(index, catalogs, numbered, texts, unused):
    """使う側が引く項目の ID を照らし、(エラーの一覧, 知らせる文の一覧) を返す。

    numbered: 移行中のカタログの、DOC-65 の形の ID の集合。ファイル名が使う側にあるカタログは、
    丸ごと読ませる使い方として、全部の項目が引かれていると数える。
    unused: 使う側が 1 つも無いカタログの id。項目ごとのエラーは重ねて出さない。
    """
    entries = {e["id"]: e for e in conformant_entries(index)}
    own = {e["path"] for e in index.get("catalogs") or [] if isinstance(e, dict) and _rel_path_ok(e.get("path"))}
    texts = {rel: text for rel, text in texts.items() if rel not in own}
    ids_of = {cid: {p["id"] for p in data.get("practices") or [] if isinstance(p, dict) and isinstance(p.get("id"), str)}
              for cid, data in catalogs}
    known = numbered.union(*ids_of.values())
    domains = {d["domain"] for _, d in catalogs if isinstance(d.get("domain"), str)}
    # ext.id_prefixes の頭は一般の語でもあるので、項目に無い語を書き違いと見ない
    loose = set().union(*(_id_heads(d, "", []) or set() for _, d in catalogs)) - domains
    pattern = item_id_pattern(domains | loose, {NUMBERED_ID.fullmatch(i).group(1) for i in numbered})
    found = {rel: cited_ids(pattern, text) for rel, text in texts.items()}
    errors = ["%s: %s: 登録簿に無い項目の ID" % (rel, i) for rel in sorted(found) for i in sorted(found[rel] - known)
              if i.split(".", 1)[0] not in loose]
    infos, cited = [], set().union(*found.values())
    for cid, data in catalogs:
        ids, by_id = ids_of[cid], ids_of[cid] & cited
        uncited, same, malformed = _scan_ext(cid, data.get("ext"))
        if malformed:
            errors += malformed
            continue
        name = PurePosixPath(entries[cid]["path"]).name
        whole = any(mentions(text, name, []) for text in texts.values())
        if whole and by_id != ids:
            infos.append("INFO %s: ファイル名で引かれている。ID でも引かれている項目は %d 件中 %d 件" % (cid, len(ids), len(by_id)))
        used = ids if whole else by_id
        if cid not in unused:
            errors += ["%s: どこからも引かれていない（使う側の手順か観点に、この ID か、丸ごと読ませる時はカタログのファイル名を書く。まだ使わない時は、理由を書いて %s の ext.uncited に入れる）" % (i, cid)
                       for i in sorted(ids - used - uncited)]
        errors += ["%s: ext.uncited: %s は%s。一覧から外す" % (cid, i, " ID で引かれている" if i in by_id else "項目に無い")
                   for i in sorted(uncited - (ids - by_id))]
        for row in same:
            errors += _same_refs_errors(cid, row, ids, pattern, texts)
    return errors, infos


def _same_refs_errors(cid, row, ids, pattern, texts):
    """row の file が、目印の語を含む行で、カタログの同じ項目の組を引いているか。"""
    where, marker = "%s: ext.same_refs:" % cid, row["marker"]
    missing = [f for f in row["files"] if f not in texts]
    if missing:
        return ["%s %s: scan が読む file に無い" % (where, f) for f in missing]
    refs = {f: ids.intersection(i for line in texts[f].split("\n") if marker in line for i in cited_ids(pattern, line))
            for f in row["files"]}
    union = set().union(*refs.values())
    if not union:
        return ["%s どの file の「%s」の行にも ID が無い" % (where, marker)]
    return ["%s %s: 「%s」の行に %s が無い（ほかの file にはある）" % (where, f, marker, ", ".join(sorted(union - got)))
            for f, got in refs.items() if union - got]


def _locates(node):
    # url は、雛形の説明文（"本文に載せた URL" など）を出典と見ないように、形も確かめる
    return isinstance(node, dict) and any(isinstance(node.get(k), str) and (
        _WEB_URL.search(node[k]) if k == "url" else node[k].strip()) for k in LOCATOR_KEYS)


def cites_sources(data):
    """JSON のどこかに、出典の欄があるか。

    出典と見るのは、source・sources・basis・source_url の値にある URL か所在（url・doi など）と、所在と取得日か引用を
    並べて持つ object（欄の名前を問わない）。
    リンクを並べただけの物と、sources が file の path だけの物は出典と見ない。
    """
    stack = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack += node
        elif isinstance(node, dict):
            cited = [node.get("source_url")]
            for value in (node.get("source"), node.get("sources"), node.get("basis")):
                cited += value if isinstance(value, list) else [value]
                if isinstance(value, dict):  # {出典の id: 出典} の形
                    cited += value.values()
            if any(_locates(v) or (isinstance(v, str) and _WEB_URL.search(v)) for v in cited) \
                    or (_locates(node) and any(node.get(k) for k in ("quote", *FETCHED_KEYS))):
                return True
            stack += node.values()
    return False


def registered(rel, index):
    """rel が、登録簿の catalogs か excluded の path そのものか、その下にあるか。"""
    entries = (index.get("catalogs") or []) + (index.get("excluded") or [])
    paths = [str(PurePosixPath(e["path"])) for e in entries if isinstance(e, dict) and _rel_path_ok(e.get("path"))]
    return any(rel == p or rel.startswith(p + "/") for p in paths)


def _walk(data, keys):
    """keys を最上位から辿り、最後の配列の要素を返す。途中は object でも配列でもよい。辿れなければ None。"""
    level = [data]
    for depth, key in enumerate(keys, 1):
        below = []
        for node in level:
            value = node.get(key) if isinstance(node, dict) else None
            if isinstance(value, dict) and depth < len(keys):
                value = [value]
            if not isinstance(value, list):
                return None
            below += value
        level = below
    return level


def _basis_shape(basis):
    """宣言の file の形の誤りを返す。"""
    if not isinstance(basis, dict):
        return ["宣言: object にする"]
    errors = []
    _keys(basis, {"schema": True, "policy": False, **dict.fromkeys(BASIS_KEYS, True)}, "宣言", errors)
    _enum(basis, "schema", (BASIS_SCHEMA,), "宣言", errors)
    for kind, spec in BASIS_KEYS.items():
        rows = basis.get(kind, [])
        if not isinstance(rows, list):
            errors.append("宣言: %s: 配列にする" % kind)
            continue
        for i, row in enumerate(rows):
            where = "%s[%d]" % (kind, i)
            if not isinstance(row, dict):
                errors.append("%s: object にする" % where)
                continue
            _keys(row, spec, where, errors)
            for key in ("path", "cr", "reason"):
                _text(row, key, where, errors)
            errors += ["%s: %s: 最上位から辿るキーの、空でない配列にする" % (where, key)
                       for key in ("at", "map") if key in row and not _names(row[key])]
    return errors


def _basis_of(item, mapped, practices, principles):
    """観点 1 つの (根拠か理由があるか, 誤りの一覧) を返す。mapped は、同じ file の対応表にある ID の配列。"""
    errors, found = [], False
    for key, value, known, missing in (
            ("principles", item.get("principles"), principles, "公式の原則のカタログに無い"),
            ("practices", item.get("practices"), practices, "出典のある項目として登録簿に無い"),
            ("practices", mapped, practices, "出典のある項目として登録簿に無い")):
        if value is None:
            continue
        found = True
        if not _names(value):
            errors.append("%s: 空でない、ID の配列にする" % key)
            continue
        errors += ["%s: %s は%s" % (key, i, missing) for i in value if i not in known]
    if "operational_reason" in item:
        found = True
        reason = []
        _text(item, "operational_reason", "", reason)
        errors += ["operational_reason: 空でない文字列にする"] * len(reason)
    return found, errors


def criteria_basis(root, files, index, catalogs, ledger):
    """採点に使う観点の根拠を、宣言（BASIS_REL）に沿って照らし、(エラーの一覧, 知らせる文の一覧) を返す。"""
    if BASIS_REL not in files:
        return [], ["%s が無いので見ていない" % BASIS_REL]
    basis = read_json(Path(root) / BASIS_REL)
    errors = _basis_shape(basis)
    if errors:
        return errors, []

    entries = [e for e in index.get("catalogs") or [] if isinstance(e, dict) and _rel_path_ok(e.get("path"))]
    specs = {str(e.get("id")): e["items"] for e in entries if not _validate_items_spec(e.get("items"), "")}
    practices = {p["id"] for _, data in catalogs for p in data.get("practices") or []
                 if isinstance(p, dict) and isinstance(p.get("id"), str)}
    for cid, data in migrating_files(index, root):
        if cid in specs:
            practices |= {i["id"] for i in _walk(data, specs[cid]["at"]) or [] if isinstance(i, dict)
                          and isinstance(i.get("id"), str)} - set(specs[cid].get("unsourced") or [])
    principles = {p.stem for e in entries if (Path(root) / e["path"]).is_dir()
                  for p in (Path(root) / e["path"]).glob("*.json") if p.name != "index.json"}
    practices -= principles  # 公式の原則の ID は、principles の欄にだけ書く
    findings = ledger.get("findings") if isinstance(ledger, dict) else None
    active = {f.get("id") for f in findings or [] if isinstance(f, dict) and f.get("status") in ACTIVE_CR}

    infos, seen, totals = [], set(), {"scored": [set(), 0], "pending": [set(), 0]}
    for kind in ("scored", "pending"):
        for row in basis[kind]:
            path, at = row["path"], ".".join(row["at"])
            if (path, at) in seen:
                errors.append("%s: %s: 2 回書かれている" % (path, at))
                continue
            seen.add((path, at))
            if path not in files:
                errors.append("%s: 宣言した file が無い" % path)
                continue
            try:
                data = read_json(Path(root) / path)
            except InputError as e:  # 1 つ壊れていても、ほかの file の誤りを出す
                errors.append(str(e))
                continue
            items = _walk(data, row["at"])
            if not items:
                errors.append("%s: at: %s %s" % (path, at, "を配列として辿れない" if items is None else "に観点が 1 件も無い"))
                continue
            mapped = data
            for key in row.get("map", []):
                mapped = mapped.get(key) if isinstance(mapped, dict) else None
            if not isinstance(mapped, dict):
                errors.append("%s: map: %s を辿れない" % (path, ".".join(row["map"])))
                continue
            if "map" in row:
                ids = {i.get("id") for i in items if isinstance(i, dict) and isinstance(i.get("id"), str)}
                errors += ["%s: map: %s という観点が無い" % (path, i) for i in mapped if i not in ids]
            done = 0
            for n, item in enumerate(items):
                item = item if isinstance(item, dict) else {}
                named = isinstance(item.get("id"), str)
                name = item["id"] if named else "%s[%d]" % (at, n)
                found, wrong = _basis_of(item, mapped.get(name) if named and "map" in row else None, practices, principles)
                done += found and not wrong
                if kind == "scored" and not found:
                    wrong = ["principles・practices・operational_reason のどれも無い"]
                errors += ["%s: %s: %s" % (path, name, e) for e in wrong]
            totals[kind][0].add(path)
            totals[kind][1] += done if kind == "scored" else len(items) - done
            if kind == "scored":
                continue
            infos.append("まだ %s: %s: %d 観点のうち %d（%s）" % (path, at, len(items), len(items) - done, row["cr"]))
            if done == len(items):
                errors.append("%s: %s: 全部に根拠が付いた。pending から scored へ移す" % (path, at))
            elif row["cr"] not in active:
                errors.append("%s: %s: %s は台帳で動いていない。根拠を付けて scored へ移すか、引き継ぐ課題の番号へ直す"
                              % (path, at, row["cr"]))

    declared, shape_only = {path for path, _ in seen}, set()
    for row in basis["not_scored"]:
        path = row["path"]
        if path in shape_only:
            errors.append("%s: not_scored に 2 回書かれている" % path)
        elif path in declared:
            errors.append("%s: not_scored とほかの区分の両方にある" % path)
        elif path not in files:
            errors.append("%s: 宣言した file が無い" % path)
        shape_only.add(path)
    declared |= shape_only
    declared |= {str(PurePosixPath(e["path"])) for e in entries}
    errors += ["%s: 宣言に無い（%s の scored・pending・not_scored のどれかに書く）" % (rel, BASIS_REL)
               for rel in files if CRITERIA_FILE.fullmatch(rel) and rel not in declared]
    infos.insert(0, "済み %d file・%d 観点、まだ %d file・%d 観点" % (
        len(totals["scored"][0]), totals["scored"][1], len(totals["pending"][0]), totals["pending"][1]))
    return errors, infos


# ---------------------------------------------------------------- CLI

def default_root():
    return Path(__file__).resolve().parents[4]


def load_all(root):
    index = read_json(Path(root) / INDEX_REL)
    if not isinstance(index, dict):
        raise InputError("%s: JSON の object でない" % INDEX_REL)
    ledger_rel = index.get("ledger")
    if not _rel_path_ok(ledger_rel):
        raise InputError("index: ledger: repo ルートからの相対パスにする")
    ledger = read_json(Path(root) / ledger_rel)
    catalogs = []
    for entry in conformant_entries(index):
        path = entry.get("path")
        if _rel_path_ok(path) and catalog_exists(Path(root) / path):
            catalogs.append((entry["id"], read_catalog(Path(root) / path)))
    return index, ledger, catalogs


def readable_sources(data):
    """出典として読める物だけを返す。形の誤りは validate_catalog が報告する。"""
    sources = data.get("sources")
    return [src for src in sources if isinstance(src, dict)] if isinstance(sources, list) else []


def load_bodies(directory, catalog_id, data):
    bodies = {}
    base = Path(directory) / str(catalog_id)
    for src in readable_sources(data):
        sid = src.get("id")
        if isinstance(sid, str) and SOURCE_ID.fullmatch(sid):
            p = base / ("%s.html" % sid)
            if p.is_file():
                bodies[sid] = p.read_bytes()
    return bodies


def catalog_exists(path):
    """conformant のカタログとして読める物（1 つの file か、index.json のあるディレクトリ）があるか。"""
    return path.is_file() or (path / "index.json").is_file()


def read_catalog(path):
    """カタログを読む。最上位が object でなければ入力の誤り（list・stale・fetch が形を前提に読むため）。

    path がディレクトリなら、index.json の practices の ID を <ID>.json の中身に替え、1 つの file のカタログと同じ形で返す。
    """
    if path.is_dir():
        return _read_split(path)
    data = read_json(path)
    if not isinstance(data, dict):
        raise InputError("%s: カタログの最上位が JSON の object でない" % path)
    return data


def _read_split(directory):
    index = directory / "index.json"
    data = read_catalog(index)
    ids = data.get("practices")
    if not isinstance(ids, list) or not ids:
        raise InputError("%s: practices: 項目の ID の、空でない配列にする" % index)
    for i, pid in enumerate(ids):  # file の名前になるので、パスを作る前に形を見る
        if not (isinstance(pid, str) and SPLIT_ID.fullmatch(pid)):
            raise InputError("%s: practices[%d]: 英小文字・数字・.・- の ID にする" % (index, i))
        if pid in ids[:i]:
            raise InputError("%s: practices: %s が重複" % (index, pid))
    differ = ({p.stem for p in directory.glob("*.json")} - {"index"}) ^ set(ids)
    if differ:
        raise InputError("%s: practices と file が合わない: %s" % (index, ", ".join(sorted(differ))))
    items = []
    for pid in ids:
        path = directory / (pid + ".json")
        item = read_catalog(path)
        if item.get("id") != pid:
            raise InputError("%s: id が file の名前と違う" % path)
        items.append(item)
    return {**data, "practices": items}


def migrating_files(index, root):
    """migrating のうち 1 つのファイルのカタログを [(catalog id, data)] で返す。"""
    return [(str(e.get("id")), read_catalog(Path(root) / e["path"])) for e in index.get("catalogs") or []
            if isinstance(e, dict) and e.get("conformance") == "migrating" and _rel_path_ok(e.get("path"))
            and (Path(root) / e["path"]).is_file()]


def check_migrating(index, root):
    """migrating のカタログを検査し、（エラーの一覧, {catalog id: (項目の数, 当てた規則)}）を返す。

    list は migrating の中身を読まないので、load_all とは別に読む。
    """
    errors, results = [], {}
    for entry in index.get("catalogs") or []:
        if not (isinstance(entry, dict) and entry.get("conformance") == "migrating" and _rel_path_ok(entry.get("path"))):
            continue
        cid, path = str(entry.get("id")), Path(root) / entry["path"]
        if path.is_dir():
            # 共通の形でない 1 項目 1 ファイルのカタログは、anthropic_catalog.py --check が中身を見る
            results[cid] = (sum(p.name != "index.json" for p in path.glob("*.json")), "delegated")
        elif path.is_file():
            data = read_catalog(path)
            if "items" not in entry:
                errors.append("index: %s: items が要る（項目の置き場・出典の欄・項目の数。登録簿が古い時は "
                              "origin/main を取り込む）" % cid)
                continue
            found, count = validate_migrating(data, cid, entry["items"])
            errors += found
            results[cid] = (count, "minimal")
    return errors, results


def cmd_check(args, root):
    if args.sources_dir and not Path(args.sources_dir).is_dir():
        raise InputError("--sources-dir %s がディレクトリでない" % args.sources_dir)
    index, ledger, catalogs = load_all(root)
    required = set(args.require_bodies or [])
    if required and not args.sources_dir:
        raise InputError("--require-bodies には --sources-dir が要る")
    unknown = sorted(required - {cid for cid, _ in catalogs})
    if unknown:
        raise InputError("--require-bodies %s: 読める conformant のカタログでない" % ", ".join(unknown))
    errors = validate_index(index, root, ledger)
    verified = missing = pdf = 0
    for cid, data in catalogs:
        bodies = load_bodies(args.sources_dir, cid, data) if args.sources_dir else {}
        pdf_ids = [sid for sid, body in bodies.items() if body.startswith(PDF_MAGIC)]
        pdfs = [src for src in readable_sources(data) if src.get("id") in pdf_ids]
        no_body = [src for src in readable_sources(data) if src.get("id") not in list(bodies)]
        unfetchable = [src for src in no_body if not src.get("url") or src.get("read_status") == "not-accessible"]
        verified, missing, pdf = verified + len(bodies) - len(pdfs), missing + len(no_body), pdf + len(pdfs)
        if args.sources_dir and no_body:
            say(root, "INFO %s: 本文が無いので照合しなかった出典 %d 件" % (cid, len(no_body)))
        if args.sources_dir and pdfs + unfetchable:
            say(root, "INFO %s: 引用を照合できない出典（人か別の道具で原文と照らす）: %s" % (
                cid, ", ".join(str(src.get("id")) for src in pdfs + unfetchable)))
        errors += validate_catalog(data, cid, bodies=bodies)
        if cid in required:
            errors += ["%s:%s: 本文が無い（--require-bodies）" % (cid, src.get("id")) for src in no_body
                       if src not in unfetchable]
            errors += ["%s:%s: PDF なのに sha256 が無い（何も照合できない）" % (cid, src.get("id")) for src in pdfs
                       if not src.get("sha256")]
    counts = "bodies of conformant: verified=%d skipped=%d (missing=%d pdf=%d)" % (verified, missing + pdf, missing, pdf)
    errors += check_practice_ids_across(catalogs)
    found, results = check_migrating(index, root)
    errors += found
    for e in errors:
        say(root, e, err=True)
    if errors:
        say(root, counts)
        return 1
    results.update({cid: (len(data["practices"]), "full") for cid, data in catalogs})
    for entry in index["catalogs"]:
        count, rules = results[entry["id"]]
        say(root, "catalog", entry["id"], entry["conformance"], "items=%s" % count, "rules=%s" % rules)
    for cid, data in migrating_files(index, root):
        undated = [sid for sid, expires in source_expiries(data) if expires is None]
        if undated:
            say(root, "INFO %s: %s" % (cid, undated_text(undated)))
    say(root, "OK %d catalogs (%d conformant), %s" % (len(index.get("catalogs") or []), len(catalogs), counts))
    return 0


def cmd_list(args, root):
    index, _, catalogs = load_all(root)
    data_by_id = dict(catalogs)
    for entry in index.get("catalogs") or []:
        cid = entry.get("id")
        if entry.get("conformance") == "migrating":
            say(root, cid, "migrating", entry.get("cr"))
            continue
        data = data_by_id.get(cid) or {}
        authority = {s.get("id"): s.get("authority") for s in data.get("sources") or [] if isinstance(s, dict)}
        for pr in data.get("practices") or []:
            if not isinstance(pr, dict):
                continue
            seen = []
            for ev in pr.get("evidence") or []:
                sid = ev.get("source_id") if isinstance(ev, dict) else None
                if not isinstance(sid, str):
                    continue
                if sid not in seen:
                    seen.append(sid)
                    say(root, cid, pr.get("id"), sid, authority.get(sid))
    return 0


def _readable(entry, root):
    """登録の行のカタログを、stale が読むか、ディレクトリとして anthropic_catalog.py に任せられるか。"""
    if not (isinstance(entry, dict) and isinstance(entry.get("id"), str) and _rel_path_ok(entry.get("path"))):
        return False
    path, conformance = Path(root) / entry["path"], entry.get("conformance")
    return (conformance in CONFORMANCE and path.is_file()) or (conformance == "migrating" and path.is_dir()) \
        or (conformance == "conformant" and catalog_exists(path))


def cmd_stale(args, root):
    index, _, catalogs = load_all(root)
    entries = index.get("catalogs")
    if not isinstance(entries, list) or not entries:
        raise InputError("index: catalogs: 1 件以上の配列にする")
    for i, entry in enumerate(entries):
        if not _readable(entry, root):
            raise InputError("index: catalogs[%d]: 登録したカタログを読めない（check で詳しく見る）" % i)
    catalogs += migrating_files(index, root)
    rows = stale_sources(catalogs, args.today)
    undated = {}
    for cid, sid, expires in rows:
        if expires is None:
            undated.setdefault(cid, []).append(sid)
        else:
            say(root, "%s:%s" % (cid, sid), expires.isoformat())
    for cid, ids in undated.items():
        say(root, cid, undated_text(ids))
    return 1 if args.fail and rows else 0


def tracked_files(root):
    """git に載っていて、作業ツリーにもある file の path を返す。

    GIT_DIR・GIT_INDEX_FILE などを引き継ぐと root と別の repo を読むので、GIT_ で始まる環境変数は渡さない。
    """
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    try:
        done = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, timeout=60, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise InputError("scan: git ls-files を実行できない（%s）" % type(e).__name__) from None
    if done.returncode != 0:
        raise InputError("scan: git ls-files が失敗した（git の作業ツリーで実行する）")
    return [rel for rel in done.stdout.decode("utf-8", "replace").split("\0") if rel and (Path(root) / rel).is_file()]


def unregistered_sources(root, index, files):
    """出典の欄を持つのに登録簿に無い JSON と、読めない JSON の path を（前者, 後者）で返す。"""
    found, unreadable = [], []
    for rel in files:
        if not rel.endswith(".json") or registered(rel, index):
            continue
        try:
            data = json.loads((Path(root) / rel).read_bytes().decode("utf-8-sig"))
        except (OSError, ValueError, RecursionError):
            unreadable.append(rel)
            continue
        if cites_sources(data):
            found.append(rel)
    return found, unreadable


def cmd_scan(args, root):
    index, ledger, catalogs = load_all(root)
    errors = []
    files = tracked_files(root)
    texts = {rel: (Path(root) / rel).read_text(encoding="utf-8", errors="replace")
             for rel in files if CONSUMER.fullmatch(rel)}
    # JSON の改行の書き方などは、直後の ID と続いて見えるので空白にする
    texts = {rel: _JSON_ESCAPE.sub(" ", text) if rel.endswith(".json") else text for rel, text in texts.items()}
    unused = set()
    for entry, users in catalog_consumers(index, catalogs, texts):
        cid, owner = entry.get("id"), entry.get("owner_skill")
        if users is None:
            errors.append("%s: path: repo ルートからの / 区切りの相対パスにする" % cid)
            continue
        migrating = entry.get("conformance") == "migrating"
        say(root, cid, entry.get("domain"), ", ".join(users) or "-", *(["名前だけで照らした"] if migrating else []))
        if migrating:
            continue
        if not users:
            unused.add(cid)
            errors.append("%s: 使う側が無い（手順か観点から引くか、登録を外す）" % cid)
        elif owner and not any(u.startswith(".claude/skills/%s/" % owner) for u in users):
            errors.append("%s: owner_skill の %s から引かれていない" % (cid, owner))
    numbered = {i for _, data in migrating_files(index, root) for i in _all_ids(data) if NUMBERED_ID.fullmatch(i)}
    wrong, infos = practice_references(index, catalogs, numbered, texts, unused)
    errors += wrong
    for line in infos:
        say(root, line)
    errors += ["excluded: %s が無い（消した・名前を変えた物は一覧から外す）" % e["path"] for e in index.get("excluded") or []
               if isinstance(e, dict) and _rel_path_ok(e.get("path")) and not (Path(root) / e["path"]).exists()]
    found, unreadable = unregistered_sources(root, index, files)
    errors += ["%s: 出典の欄を持つのに、登録簿に無い（catalogs に載せるか、理由を書いて excluded に入れる）" % rel for rel in found]
    for rel in unreadable:
        say(root, "INFO %s: JSON として読めないので、出典の欄を見ていない" % rel)
    wrong, infos = criteria_basis(root, files, index, catalogs, ledger)
    errors += ["観点の根拠: " + e for e in wrong]
    for line in infos:
        say(root, "INFO 観点の根拠: " + line)
    for e in errors:
        say(root, e, err=True)
    return 1 if errors else 0


class NoDowngradeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """https から https 以外への転送に従わない。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.full_url.lower().startswith("https://") and not newurl.lower().startswith("https://"):
            raise urllib.error.HTTPError(req.full_url, code, "https 以外への転送は拒む: %s" % newurl, headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def default_opener():
    """環境変数のプロキシを読まず、https 以外への転送に従わない opener。"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoDowngradeRedirectHandler())


def cmd_fetch(args, root, opener=None):
    if not SLUG.fullmatch(args.catalog):
        raise InputError("--catalog %r は [a-z0-9-]+ の形にする" % args.catalog)
    opener = opener or default_opener().open
    index = read_json(Path(root) / INDEX_REL)
    entry = next((e for e in index.get("catalogs") or [] if isinstance(e, dict) and e.get("id") == args.catalog), None)
    if entry is None or not _rel_path_ok(entry.get("path")) or not catalog_exists(Path(root) / entry["path"]):
        raise InputError("catalog %r が登録簿に無いか、読めるカタログでない" % args.catalog)
    data = read_catalog(Path(root) / entry["path"])
    out = Path(args.out) / args.catalog
    errors = []
    for src in data.get("sources") or []:
        sid, url = src.get("id"), src.get("url")
        if not (isinstance(sid, str) and SOURCE_ID.fullmatch(sid)) or not url:
            continue
        if not str(url).lower().startswith("https://"):
            errors.append("%s:%s: url: https 以外は取りに行かない (%s)" % (args.catalog, sid, url))
            continue
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (best-practices fetch)"})
        try:
            with opener(req, timeout=60) as resp:
                body = resp.read()
        except Exception as e:  # noqa: BLE001 - 取得の失敗はどれも報告して続ける（再試行しない）
            errors.append("%s:%s: fetch: %s" % (args.catalog, sid, e))
            continue
        out.mkdir(parents=True, exist_ok=True)
        (out / ("%s.html" % sid)).write_bytes(body)
        say(root, "%s:%s" % (args.catalog, sid), hashlib.sha256(body).hexdigest())
    for e in errors:
        say(root, e, err=True)
    return 1 if errors else 0


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        say(None, "%s: error: %s" % (self.prog, message), err=True)
        raise InputError(message)


def _date_arg(value):
    parsed = _valid_date(value)
    if parsed is None:
        raise argparse.ArgumentTypeError("YYYY-MM-DD の日付にする: %r" % value)
    return parsed


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", help="repo ルート（省けば script の位置から決める）")
    ap = _Parser(prog="best_practices_catalog.py", description=(__doc__ or "").splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", parser_class=_Parser)
    pc = sub.add_parser("check", parents=[common])
    pc.add_argument("--sources-dir")
    pc.add_argument("--require-bodies", action="append", metavar="ID", help="本文の欠けで落とすカタログの id（繰り返せる）")
    sub.add_parser("list", parents=[common])
    ps = sub.add_parser("stale", parents=[common])
    ps.add_argument("--today", type=_date_arg, default=None)
    ps.add_argument("--fail", action="store_true")
    sub.add_parser("scan", parents=[common])
    pf = sub.add_parser("fetch", parents=[common])
    pf.add_argument("--catalog", required=True)
    pf.add_argument("--out", required=True)
    return ap


def main(argv=None, opener=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except (ValueError, AttributeError):
                pass
    root = None
    try:
        args = build_parser().parse_args(argv)
        if not args.cmd:
            raise InputError("サブコマンドを指定する（check / list / stale / scan / fetch）")
        root = (Path(args.root) if args.root else default_root()).resolve()
        if args.cmd == "check":
            return cmd_check(args, root)
        if args.cmd == "list":
            return cmd_list(args, root)
        if args.cmd == "stale":
            if args.today is None:
                args.today = date.today()
            return cmd_stale(args, root)
        if args.cmd == "scan":
            return cmd_scan(args, root)
        return cmd_fetch(args, root, opener=opener)
    except InputError as e:
        say(root, "input: %s" % e, err=True)
        return 2
    except Exception as e:  # noqa: BLE001 - 想定外の例外は 1 行で出して 3 で終える
        say(root, "internal: %s: %s" % (type(e).__name__, e), err=True)
        return 3


if __name__ == "__main__":
    sys.exit(main())
