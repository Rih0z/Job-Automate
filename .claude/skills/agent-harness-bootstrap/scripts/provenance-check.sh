#!/usr/bin/env bash
# provenance-check.sh — provenance.json（由来台帳）の整合性検査
#
# 目的: .claude/skills/agent-harness-bootstrap/provenance.json は「公式由来 / 著者嗜好」の
#   分離台帳で、別プロジェクトへのセットアップ時にユーザーへ提示する選択肢の SoT である。
#   台帳が実体（skills ディレクトリ・rubric 項目・各 SKILL.md の metadata.provenance）と
#   食い違うと、存在しない要素を提示したり、由来ラベルの二重管理が stale 化したりする。
#   本 check はその drift を検出する。
#
# 検査項目:
#   C1 provenance.json が妥当な JSON で、schema が harness-provenance/v1
#   C2 各 element の provenance が provenance_levels に定義された level
#   C3 各 element の skills[] / commands[] / files[] が実在する（.claude/skills/<name>/SKILL.md / .claude/commands/<name>.md / 相対パス）
#   C4 depends_on / soft_depends_on の参照先 id が台帳内に存在する（自己参照なし）
#   C5 rubric_items が rubric.md の実在項目番号を指す
#   C6 .claude/skills/*/SKILL.md の frontmatter metadata.provenance が台帳の provenance と一致する
#      （台帳に載っていない skill に metadata.provenance が付いている場合も報告）
#   C7 台帳の id に重複がない
#   C8 同じ skill / command が複数 element に所有されていない（provenance が同じでも違反。参照は related_skills を使う）
#   C9 rubric.md の「要素 id」列（逆方向）: 各 id が台帳に存在し、その element の rubric_items に当該行番号が含まれる
#   C10 operational-knowhow.md / hooks-reference.md の "> provenance: <level> · id: <ids>" 行: level が定義済みで、各 id が台帳に存在し provenance が一致する
#       （対象ファイルは PROVENANCE_KNOWHOW にコロン区切りで指定可）
#   C11 --selection <path> 指定時: 対象の harness-selection.json が schema harness-selection/v1・全要素を網羅・selected が boolean・
#       decided_by が user/default/excluded/scale・selected:true の depends_on が全て selected:true・repo-specific / portable:false が非選択
#       skill-group は selected:true なら skills[] が空でなく要素の skills の部分集合・repo-specific / portable:false ⇔ decided_by:excluded
#       （soft_depends_on の欠落は WARN 表示のみ・違反に数えない）
#       official の要素は selected:true が必須（公式由来は外せない）
#   C12 --target <対象ルート> 指定時: 対象の生成物を台帳の target_contract と突合する（--selection 省略時は
#       <対象>/.claude/harness-selection.json）。選択要素の when_selected / 非選択要素の when_unselected を全て評価し、
#       skills[] / commands[] / files[] の存在・不在も自動で検査する。共通: <!-- id: --> マーカーの残存禁止、
#       対象の直下に移植元の clone（中身で見つける。.setup-automate/ は名前でも見つける）があれば、.gitignore に <名前>/ の行があること
#       deferred: entry に {"selected": true, "deferred": true, "issue": "<対象内の issue ファイル>"} があれば
#       長期計画として扱い、契約（when_selected / when_unselected）と skills/commands/files の検査を skip する。
#       issue ファイルの実在は検査する（C11）。突合レビューは deferred 要素を「計画済み・未実装」として報告する
#       既存プロジェクト向け: 選択記録トップレベルの path_map {"契約パス": "実在パス"} で契約の path を読み替える。CLAUDE.md だけは、読み替えても
#       選んだ側は決まった場所の CLAUDE.md を見て（無ければ違反）、読み替え先は選ばない側だけが足して見る。
#       契約の path・path_map の先・deferred の issue は、対象の外・link の先・調べられない所なら、有無も中も言わずに「未確認」に出す（同じディレクトリの中の別名だけは解く）。
#       読む file が開けない・4 MiB を超える・UTF-8 の文章として読めない時も「未確認」に出す
#       （例 ".claude/rules/review.md" → "docs/protocols/rules-development.md"）。path が "CLAUDE.md" の grep /
#       grep_absent は @ の取り込み先（4 段まで）も見る。grep は、本文から直に「@<パス> だけの行」で取り込んだ先だけ（2 段目より先は「未確認」）。
#       grep_absent は、読まれうる @ の先の全部（囲みや ` の中も含む）と .claude/CLAUDE.md・CLAUDE.local.md・rules の @ の先。対象の外を指す @ は中を読まず
#       「未確認」に出す。読み替えた path の
#       frontmatter_paths / no_frontmatter_paths 検査は skip する（load 戦略は対象プロジェクト側の設計に従う）
#       no_frontmatter_paths: path のファイルが存在し、frontmatter に paths: が無い（= 起動時に常時 load される rules）
#   実行場所: cwd に依存しない（既定パスは本スクリプトの位置から解決。環境変数・--selection・--target の相対パスは呼び出し時の cwd 基準）
#
# usage:
#   bash .claude/skills/agent-harness-bootstrap/scripts/provenance-check.sh            # check（違反あれば exit 1）
#   bash .claude/skills/agent-harness-bootstrap/scripts/provenance-check.sh --report   # 件数サマリーのみ（exit 0）
#   bash .claude/skills/agent-harness-bootstrap/scripts/provenance-check.sh --selection <対象>/.claude/harness-selection.json  # C11 も検査
#   bash .claude/skills/agent-harness-bootstrap/scripts/provenance-check.sh --target <対象ルート>   # C11 + C12（生成物の契約検査）
# 終了コード: 0 = 違反も未確認も無い / 1 = 違反がある、または検査できない / 3 = 違反は無いが「未確認」の行がある（人か審査役が見るまで合格としない）

set -uo pipefail
# 既定パスは本スクリプトの位置（移植元リポジトリの skill ディレクトリ）から解決し、cwd に依存しない。
# 環境変数で上書きする相対パスは「呼び出し時の cwd」基準で絶対化してから使う（--selection も同様）。
SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT="${PROVENANCE_ROOT:-$(cd "$SKILL_DIR/../../.." && pwd)}"
abs() { case "$1" in /*|[A-Za-z]:[\\/]*) printf '%s' "$1" ;; *) printf '%s/%s' "$PWD" "$1" ;; esac; }
abs_list() { local out="" item; IFS=: read -ra items <<<"$1"; for item in "${items[@]}"; do [[ -z "$item" ]] && continue; out="${out:+$out:}$(abs "$item")"; done; printf '%s' "$out"; }

MANIFEST="$(abs "${PROVENANCE_MANIFEST:-$SKILL_DIR/provenance.json}")"
RUBRIC="$(abs "${PROVENANCE_RUBRIC:-$SKILL_DIR/rubric.md}")"
KNOWHOW="$(abs_list "${PROVENANCE_KNOWHOW:-$SKILL_DIR/operational-knowhow.md:$SKILL_DIR/hooks-reference.md}")"
SKILLS_DIR="$(abs "${PROVENANCE_SKILLS_DIR:-$ROOT/.claude/skills}")"
COMMANDS_DIR="$(abs "${PROVENANCE_COMMANDS_DIR:-$ROOT/.claude/commands}")"

MODE="check"; SELECTION=""; TARGET=""; SEL_DEFAULT=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --report) MODE="report"; shift ;;
    --selection) SELECTION="${2:-}"; [[ -n "$SELECTION" ]] || { echo "FAIL: --selection にはパスが必要" >&2; exit 1; }; SELECTION="$(abs "$SELECTION")"; shift 2 ;;
    --target) TARGET="${2:-}"; [[ -n "$TARGET" ]] || { echo "FAIL: --target にはパスが必要" >&2; exit 1; }; TARGET="$(abs "$TARGET")"; shift 2 ;;
    *) echo "FAIL: 不明な引数 $1" >&2; exit 1 ;;
  esac
done
if [[ -n "$TARGET" ]]; then
  [[ -d "$TARGET" ]] || { echo "FAIL: --target $TARGET がディレクトリでない" >&2; exit 1; }
  # 途中の .. を字の上で 1 度だけ畳む。選択記録・契約・git が、いつも同じディレクトリを見る
  TARGET="$(cd -- "$TARGET" > /dev/null && pwd)" || { echo "FAIL: --target のディレクトリに入れない" >&2; exit 1; }
  [[ -n "$SELECTION" ]] || { SELECTION="$TARGET/.claude/harness-selection.json"; SEL_DEFAULT=1; }
  # 既定の置き場が link なら、先に触れない（python の側が違反にする）
  [[ -n "$SEL_DEFAULT" && ( -L "$TARGET/.claude" || -L "$SELECTION" ) ]] || [[ -f "$SELECTION" ]] || { echo "FAIL: 選択記録 $SELECTION が無い（Step 0 を経ていない生成物は検査できない）" >&2; exit 1; }
fi
[[ -z "$SELECTION" || -n "$SEL_DEFAULT" || -f "$SELECTION" ]] || { echo "FAIL: $SELECTION が存在しない" >&2; exit 1; }

# python3 という名前の実行ファイルが PATH にあっても動作するとは限らない（Windows の
# Microsoft Store App Execution Alias スタブ等、`command -v` は成功するが実行すると
# 何もしない/エラーになる、あるいは実行自体がハングする — バックグラウンドブローカープロセスに
# 委譲され標準出力ハンドルが閉じないため `timeout` で kill してもコマンド置換 `$(...)` が
# 戻らないケースが実機で確認された）。実行を試みる前に、解決済みパスがこの既知の壊れた
# stub 配置（WindowsApps 配下）でないかを文字列一致だけで判定し、危険な実行を避ける。
# 安全と判定できた候補のみ `-c "print(1)"` を実際に実行して動作確認する。
resolve_python() {
  local cand p
  for cand in python3 python py; do
    p="$(command -v "$cand" 2>/dev/null)" || continue
    case "$p" in
      */WindowsApps/*|*\\WindowsApps\\*) continue ;;
    esac
    if "$cand" -c "print(1)" >/dev/null 2>&1; then
      printf '%s' "$cand"; return 0
    fi
  done
  return 1
}
PYTHON="$(resolve_python)" || { echo "FAIL: 動作する python (python3 / python / py) が見つからない" >&2; exit 1; }
# Windows のコンソールコードページ (cp1252 等) だと日本語 print() で UnicodeEncodeError になるため強制 UTF-8
export PYTHONUTF8=1
[[ -f "$MANIFEST" ]] || { echo "FAIL: $MANIFEST が存在しない" >&2; exit 1; }
# files[] の相対パスは移植元リポジトリのルート基準で解決する
cd "$ROOT" || { echo "FAIL: ROOT $ROOT に cd できない" >&2; exit 1; }

# Python 側で C1〜C11 をまとめて判定し、違反行を stdout に出す（1 行 1 違反。WARN 行は違反に数えない）。
# 末尾に "SUMMARY elements=<n> skills=<n> violations=<n>" を出す。
OUT=$("$PYTHON" - "$MANIFEST" "$RUBRIC" "$SKILLS_DIR" "$COMMANDS_DIR" "$KNOWHOW" "$SELECTION" "$TARGET" "$SEL_DEFAULT" <<'PY'
import errno, functools, json, os, re, stat, subprocess, sys, unicodedata
def stopped(kind, _, tb):
    # 想定外の例外。文と traceback はパスを含みうるので、種類と、この検査の中の行だけを出す
    n = 0
    while tb:
        n = tb.tb_lineno if tb.tb_frame.f_code.co_filename == "<stdin>" else n; tb = tb.tb_next
    print(f"検査が途中で止まった（{kind.__name__}、検査の中の python の {n} 行）", file=sys.stderr)
sys.excepthook = stopped
manifest, rubric, skills_dir, commands_dir, knowhow, selection, target, sel_default = sys.argv[1:9]
v = []
warns = []
holds = []   # 中を見られなかった物。違反に数えないが、見るまで合格としない
def why_unread(e):
    # 読めない理由。開けない誤りの文はパスを含むので、種類だけ
    return e if isinstance(e, ValueError) else type(e).__name__
def breaks(ch):
    # 行を割る・見えない・向きを変える字（制御文字・書式の字・行と段落の区切り）と、UTF-8 でない字
    return unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp", "Cs")
def clean(x):
    # 対象の中で見つけた名前
    return "".join("?" if breaks(ch) else ch for ch in x)
def said(x):
    # 選択記録に書かれた字。対象からの相対の形だけを、そのまま出す（ほかは利用者の名前や改行を含みうる）
    ok = isinstance(x, str) and re.fullmatch(r"(?!/)(?!(?:.*/)?\.\.(?:/|\Z))[^\\:~]+", x) and not any(map(breaks, x))
    return x if ok else "（出さない形の値）"
# 対象の中の物に触れる入口は、在るかの kind・読む read・ディレクトリの中の under の 3 つだけ。分からない物は例外 Unsure にし、無いとも合格とも言わない
MAX_FILE = 4 * 1024 * 1024                                      # 公式は、これを超える CLAUDE.md を読まない。契約が見る file も同じにする
lt = os.path.abspath(target) if target else ""
def _inside(root, p):
    # p が root の下か（normcase して commonpath で比べる。Windows でドライブが違う時の ValueError は外とする）
    try:
        r, q = os.path.normcase(root), os.path.normcase(p)
        return os.path.commonpath([r, q]) == r
    except ValueError:
        return False
def stream(p):
    # Windows でドライブの後にコロンのある名前（file の中の名前つきの流れ）か。link の名前に付くと、link と気づけないまま先へ行くので、触れない
    return os.name == "nt" and ":" in os.path.splitdrive(p)[1]
class Unsure(Exception):
    """分からない物。items = {置き場: 理由（固定の文）}。told = 選択記録の欄の名前で、もう「未確認」に出した"""
    def __init__(self, items, told=False):
        super().__init__(); self.items, self.told = items, told
class Over(Unsure):
    """調べる量の予算を使い切った。ここから後は、何を調べても分からない物になる"""
LIMIT = [50000, 16 * 1024 * 1024]                               # 検査の全体で調べてよい量 [名前の数, 読むバイト]
spent = [0, 0]
def over():
    return spent[0] > LIMIT[0] or spent[1] > LIMIT[1]
def pay(names=0, size=0):
    # 対象の側が増やせる仕事は、する前にここで数える: 名前・ディレクトリ・畳む前の字の段 1 つ = 名前 1 と、その字数。読んだ file = その大きさ。形ごとの上限は置かない
    if not over():
        spent[0] += names; spent[1] += size
    if over():
        raise Over({})
# link（symlink と junction）の先には触れない。先がネットワークの場所なら触れるだけでつながり、中の相対パスをどこから解くかも決められない
@functools.lru_cache(None)
def link_to(p):
    try:
        return None if stream(p) else os.readlink(p)
    except (OSError, ValueError):
        return None
def alias(to):
    # link に書かれた字が、同じディレクトリの中の別名（AGENTS.md・./AGENTS.md）なら、その名前。ほかは None
    to = re.sub(r"\A(?:\./)+", "", to)
    return None if to in ("", ".", "..") or re.search(r"[/\\:]", to) else to
above_link = {}
def link_in(d):
    # 畳んだ絶対パスのディレクトリ d の下に触れてよければ None。だめなら、その理由の所（対象の外の d か、対象の中の一番上の link）。答えはディレクトリごとに覚える
    if not _inside(lt, d):
        return d
    pay()                                                       # 使い切った後は、覚えている答えも出さない
    todo = []
    while d not in above_link and os.path.normcase(d) != os.path.normcase(lt):
        pay(1, len(d)); todo.append(d); d = os.path.dirname(d)
    hit = above_link.get(d)
    for x in reversed(todo):
        hit = above_link[x] = hit or (x if link_to(x) is not None else None)
    return hit
@functools.lru_cache(None)
def first_link(d):
    # 畳む前の字のディレクトリ d までの段にある、最初の link（無ければ None）。link を .. で戻る形も見つける。途中で対象の外を通る段は、触れずに進む
    drive, rest = os.path.splitdrive(os.path.join(os.getcwd(), d)); cur = drive + os.sep
    parts = re.split(r"[/\\]" if os.name == "nt" else "/", rest)
    n = max(0, len(parts) - 1 - lt.count(os.sep)); pay(n, n * len(rest))      # 対象より後ろの段
    for part in parts:
        cur = os.path.normpath(cur.rstrip(os.sep) + os.sep + part)      # つなぐだけ（join は「D:x」をドライブと読む）
        if _inside(lt, cur) and link_in(cur):
            return link_in(cur)
    return None
def unalias(p):
    # 同じディレクトリの中の別名（CLAUDE.md -> AGENTS.md など）だけを解いた先。相対の先が変わらない。ほかの link は None
    for _ in range(11):                                         # 10 個までの別名の連なりと、その先の file（OS の上限 40 より小さくし、いつもここで止める）
        to = link_to(p)
        if to is None:
            return p
        if alias(to) is None:
            return None
        p = os.path.join(os.path.dirname(p), alias(to))
    return None
def shut(p):
    # p（字の上で畳んだ絶対パス）に触れてよければ None。だめなら、対象の外の所か、link の置き場
    return link_in(os.path.dirname(p)) or (p if unalias(p) is None else None)
def state(p):
    # 在るか: "file"・"dir"・None（無い）。無いと言えるのは、無い・途中がディレクトリでない・名前が長すぎる・名前に使えない字の時だけ
    # Windows の python は、調べられない物（1920 など）も EINVAL にするので、名前に使えない字（123）だけを通す
    try:
        m = os.stat(p).st_mode
    except ValueError:
        return None
    except OSError as e:
        if e.errno in (errno.ENOENT, errno.ENOTDIR, errno.ENAMETOOLONG) or e.errno == errno.EINVAL and getattr(e, "winerror", None) in (None, 123):
            return None
        raise Unsure({p: "を調べられない"})
    if not (stat.S_ISREG(m) or stat.S_ISDIR(m)):
        raise Unsure({p: "が、ふつうの file でもディレクトリでもない"})
    return "file" if stat.S_ISREG(m) else "dir"
def kind(p):
    # 渡すのは、畳んだ絶対パス（os.path.abspath）。同じ字で触れる。対象の外と link の先には、有無を調べるためにも触れない
    if stream(p):                                               # ディレクトリの別の書き方（docs::$INDEX_ALLOCATION）もあるので、元の名前が在れば「分からない」
        drive, rest = os.path.splitdrive(p); head = rest.split(":")[0]
        if head[-1:] in ("\\", "/") or kind(os.path.abspath(drive + head)) is None:
            return None
        raise Unsure({p: "は Windows でコロンのある名前なので、中を見ていない"})
    b = shut(p)
    if b:
        raise Unsure({b: "が link なので、先の有無も中も見ていない"})
    return state(p)
raws = {}
def raw_of(p):
    # ふつうの file の中身。同じ file は 1 度だけ読む
    if p not in raws:
        pay()                                                   # 予算を使い切った後は、開かない
        try:
            with open(p, "rb") as fh:
                raws[p] = fh.read(MAX_FILE + 1)
        except OSError:
            raws[p] = None
        pay(size=len(raws[p] or b""))
    if raws[p] is None:
        raise Unsure({p: "を開けないので、中を見ていない"})
    if len(raws[p]) > MAX_FILE:
        raise Unsure({p: "が 4 MiB を超えるので、中を見ていない"})
    return raws[p]
def text_of(p, raw):
    # 本文。読めたと言えるのは、UTF-8 として正しく、タブと改行のほかの制御文字が無い file だけ。文字コードの種類は見分けず、ほかは全部「分からない」にする
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = "\0"
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", text):
        raise Unsure({p: "を UTF-8 の文章として読めないので、中を見ていない"})
    return text.replace("\r\n", "\n").replace("\r", "\n")
def read(p):
    return text_of(p, raw_of(p))
@functools.lru_cache(None)
def under(top):
    # ディレクトリ top の下の、ディレクトリでない物（link を含む。link の先には入らない）と、入れない所 {置き場: 理由}
    out = []; bad = {}; stack = [top]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                es = sorted(it, key=lambda e: e.name)
        except OSError:
            bad[d] = "を調べられない"; continue
        pay(len(es), sum(len(e.path) for e in es))
        for e in es:
            (stack if link_to(e.path) is None and e.is_dir(follow_symlinks=False) else out).append(e.path)
    return out, bad
def recorded(raw):
    # 選択記録に書かれたパスは、全部ここを通す。None = 分からない、False = 無いか、使えない値、ほかは kind の答え
    full = os.path.abspath(os.path.join(lt, raw)) if isinstance(raw, str) else lt
    if os.path.normcase(full) == os.path.normcase(lt):
        return False
    try:
        return kind(full) or False
    except Unsure:
        return None
try:
    d = json.load(open(manifest, encoding="utf-8"))
except Exception as e:
    print(f"C1 JSON parse error: {why_unread(e)}")
    print("SUMMARY elements=0 skills=0 violations=1")
    sys.exit(0)
if d.get("schema") != "harness-provenance/v1":
    v.append(f"C1 schema が harness-provenance/v1 ではない: {d.get('schema')}")
levels = set(d.get("provenance_levels", {}).keys())
elements = d.get("elements", [])
ids = [e.get("id") for e in elements]
for i in ids:
    if ids.count(i) > 1:
        v.append(f"C7 id 重複: {i}")
idset = set(ids)

# rubric 項目番号と「要素 id」列の抽出（| 1 | 項目 | id / id | Y/N | 形式。28b のような枝番も許容）
rubric_ids = set()
rubric_row_ids = {}  # row number -> [element ids]（id 列が無い行は登録しない）
if os.path.isfile(rubric):
    for line in open(rubric, encoding="utf-8"):
        m = re.match(r"^\|\s*(\d+[a-z]?)\s*\|", line)
        if not m:
            continue
        rubric_ids.add(m.group(1))
        # コードスパン内のエスケープ済み \| はセル区切りではないので先に退避する
        cells = [c.strip() for c in line.replace("\\|", "\x00").strip().strip("|").split("|")]
        if len(cells) >= 4:
            rubric_row_ids[m.group(1)] = [i.strip() for i in cells[2].split("/") if i.strip()]
else:
    v.append(f"C5 rubric が存在しない: {rubric}")

prov_by_skill = {}  # skill name -> 台帳側 provenance（最初に登録した element のもの）
owner_by_skill = {}  # skill name -> element id
owner_by_command = {}  # command name -> element id
for e in elements:
    eid = e.get("id", "?")
    if e.get("provenance") not in levels:
        v.append(f"C2 {eid}: provenance '{e.get('provenance')}' は provenance_levels に未定義")
    for s in e.get("skills", []):
        if not os.path.isfile(os.path.join(skills_dir, s, "SKILL.md")):
            v.append(f"C3 {eid}: skill '{s}' が {skills_dir}/{s}/SKILL.md に存在しない")
        if s in owner_by_skill:
            v.append(f"C8 {eid}: skill '{s}' は {owner_by_skill[s]} が既に所有（所有は 1 element に絞り、参照は related_skills を使う）")
        prov_by_skill.setdefault(s, e.get("provenance"))
        owner_by_skill.setdefault(s, eid)
    for c in e.get("commands", []):
        if not os.path.isfile(os.path.join(commands_dir, c + ".md")):
            v.append(f"C3 {eid}: command '{c}' が {commands_dir}/{c}.md に存在しない")
        if c in owner_by_command:
            v.append(f"C8 {eid}: command '{c}' は {owner_by_command[c]} が既に所有")
        owner_by_command.setdefault(c, eid)
    for f in e.get("files", []):
        if not os.path.exists(f):
            v.append(f"C3 {eid}: file '{f}' が存在しない")
    for key in ("depends_on", "soft_depends_on"):
        for dep in e.get(key, []):
            if dep == eid:
                v.append(f"C4 {eid}: {key} が自己参照")
            elif dep not in idset:
                v.append(f"C4 {eid}: {key} の参照先 '{dep}' が台帳に存在しない")
    for r in e.get("rubric_items", []):
        if str(r) not in rubric_ids:
            v.append(f"C5 {eid}: rubric_items '{r}' が {rubric} に存在しない")

# C9: rubric の id 列 → 台帳（逆方向）。id が実在し、その element の rubric_items に行番号が載っていること
rubric_items_by_id = {e.get("id"): {str(r) for r in e.get("rubric_items", [])} for e in elements}
for row, row_ids in rubric_row_ids.items():
    for rid in row_ids:
        if rid not in idset:
            v.append(f"C9 rubric 行 {row}: 要素 id '{rid}' が台帳に存在しない")
        elif row not in rubric_items_by_id.get(rid, set()):
            v.append(f"C9 rubric 行 {row}: 要素 '{rid}' の rubric_items に {row} が含まれていない（片方向 drift）")

# C10: operational-knowhow.md / hooks-reference.md の "> provenance: <level> · id: <a> / <b>（...）" 行を台帳と突合
prov_by_id = {e.get("id"): e.get("provenance") for e in elements}
for knowhow in [k for k in knowhow.split(":") if k and os.path.isfile(k)]:
    for ln, line in enumerate(open(knowhow, encoding="utf-8"), 1):
        m = re.match(r"^>\s*provenance:\s*([a-z-]+)\s*·\s*id:\s*(.+)$", line.strip())
        if not m:
            continue
        level, rest = m.group(1), m.group(2)
        if level not in levels:
            v.append(f"C10 {knowhow}:{ln}: level '{level}' は provenance_levels に未定義")
        ids_part = re.split(r"[（(]", rest, maxsplit=1)[0]
        for kid in [i.strip() for i in ids_part.split("/") if i.strip()]:
            if kid not in idset:
                v.append(f"C10 {knowhow}:{ln}: id '{kid}' が台帳に存在しない")
            elif prov_by_id[kid] != level:
                v.append(f"C10 {knowhow}:{ln}: id '{kid}' は台帳では '{prov_by_id[kid]}'、本文は '{level}'")

# C11: --selection 指定時、対象の harness-selection.json を台帳と突合
sels = path_map = None   # 選択記録を読めない時は None のままで、C12 に進まない
if selection:
    by_id = {e.get("id"): e for e in elements}
    try:
        if sel_default:
            kind(os.path.abspath(selection))
        raw = raw_of(selection)
        pay(raw.count(b","))                                    # 中の項目の数。値が使えるかを見る前に、1 度に数える。多過ぎれば、中を見ない
        s = json.loads(raw.decode("utf-8"))
        if not isinstance(s, dict):
            v.append("C11 選択記録の一番上が object でない")
    except Unsure as ex:
        s = None
        v.append(f"C11 選択記録{next(iter(ex.items.values()), 'の中を見ていない（項目が多過ぎて、調べる量が上限に達した）')}")
    except Exception as ex:
        s = None
        v.append(f"C11 selection JSON parse error: {why_unread(ex)}")
    if isinstance(s, dict):
        if s.get("schema") != "harness-selection/v1":
            v.append("C11 selection schema が harness-selection/v1 ではない")
        if s.get("decided_by") not in ("user", "default"):
            v.append("C11 selection トップレベル decided_by が user / default のいずれかでない")
        sels = s.get("selections", {})
        if isinstance(sels, dict):
            path_map = s.get("path_map", {})
        else:
            v.append("C11 selection の selections が object でない")
            sels = None
        for i in ids if sels is not None else []:
            if i not in sels:
                v.append(f"C11 selection に要素 '{i}' の entry が無い（全要素を載せる）")
        valid_by = ("user", "default", "excluded", "scale")
        for i, ent in (sels or {}).items():
            if i not in idset:
                v.append(f"C11 selection の '{said(i)}' は台帳に存在しない id")
                continue
            if not isinstance(ent, dict) or not isinstance(ent.get("selected"), bool):
                v.append(f"C11 selection '{i}': selected が boolean でない")
                continue
            if ent.get("decided_by") not in valid_by:
                v.append(f"C11 selection '{i}': decided_by が {list(valid_by)} のいずれかでない")
            e = by_id[i]
            is_group_d = e.get("provenance") == "repo-specific" or e.get("portable") is False
            if is_group_d and ent.get("decided_by") != "excluded":
                v.append(f"C11 selection '{i}': repo-specific / portable:false の要素は decided_by:excluded にする")
            if not is_group_d and ent.get("decided_by") == "excluded":
                v.append(f"C11 selection '{i}': decided_by:excluded は repo-specific / portable:false の要素にのみ使う")
            if e.get("provenance") == "official" and ent.get("selected") is not True:
                v.append(f"C11 selection '{i}': official（Anthropic 公式由来）の要素は外せない。selected:true にする")
            if ent.get("deferred"):
                if not ent.get("selected"):
                    v.append(f"C11 selection '{i}': deferred は selected:true と組み合わせる（採用するが長期計画で実装）")
                iss = ent.get("issue")
                if not isinstance(iss, str) or not iss:
                    v.append(f"C11 selection '{i}': deferred には issue（対象内の issue ファイルパス）が必要")
                elif target:
                    found = recorded(iss)
                    if found is None:
                        holds.append(f"選択記録の deferred の issue: 要素 '{i}' の '{said(iss)}' は、対象の外・link の先・調べられない所のどれかなので、有無も言えない")
                    elif found != "file":
                        v.append(f"C11 selection '{i}': deferred の issue '{said(iss)}' が対象に存在しない")
            if not ent["selected"]:
                continue
            if is_group_d:
                v.append(f"C11 selection '{i}': repo-specific / portable:false は selected:true にできない")
            if e.get("kind") == "skill-group":
                chosen = ent.get("skills")
                if not isinstance(chosen, list) or not chosen:
                    v.append(f"C11 selection '{i}': skill-group は selected:true なら skills[] を空でなく列挙する（省略を全採用とみなさない）")
                else:
                    for sk in chosen:
                        if sk not in e.get("skills", []):
                            v.append(f"C11 selection '{i}': skills[] の '{said(sk)}' は要素の skills に存在しない")
            def _sel(dep):
                d = sels.get(dep)
                return isinstance(d, dict) and d.get("selected") is True
            for dep in e.get("depends_on", []):
                if not _sel(dep):
                    v.append(f"C11 selection '{i}': depends_on '{dep}' が非選択（成立しない組合せ。選び直す）")
            for dep in e.get("soft_depends_on", []):
                if not _sel(dep):
                    warns.append(f"WARN selection '{i}': soft_depends_on '{dep}' が非選択 → 縮退形で採用: {e.get('note', '(note なし)')}")

# C12: --target 指定時、対象の生成物を target_contract と突合
if target and sels is not None:
    if not isinstance(path_map, dict):
        v.append("C12 common: path_map が object でない"); path_map = {}
    for k_, v_ in path_map.items():
        if over():                                              # 使い切ったら、残りは全体の「未確認」の 1 行が言う
            break
        found = recorded(v_)
        if found is None and k_ != "CLAUDE.md":                 # CLAUDE.md の読み替え先は、下の取り込みの所で「未確認」に出す
            holds.append(f"選択記録の path_map: '{said(k_)}' → '{said(v_)}' は、対象の外・link の先・調べられない所のどれかなので、有無も中も見ていない")
        elif found is False or found == "dir" and k_ == "CLAUDE.md":
            v.append(f"C12 common: path_map '{said(k_)}' → '{said(v_)}' の実在パスが無い（空・文字列でない値・対象のルート自身と、CLAUDE.md の先がディレクトリなのも使えない）")
    path_map = {k_: v_ for k_, v_ in path_map.items() if isinstance(v_, str) and v_}
    notes = {}                                                  # 契約と共通の検査で、分からなかった物 {置き場: 理由}
    def mp(p):
        return path_map.get(p, p)
    fold = functools.lru_cache(None)(lambda p: os.path.abspath(os.path.join(lt, p)))
    def at(p, fixed=False):
        # 契約の path の (絶対パス, kind の答え)。fixed = path_map で読み替えない
        full = fold(p if fixed else mp(p))
        try:
            return full, kind(full)
        except Unsure as e:
            raise Unsure(e.items, told=not fixed and p in path_map)     # 読み替えた物は、上で鍵ごとに出している
    def text_at(p, fixed=False):
        # 契約の path が file なら本文、file が無ければ None
        full, k = at(p, fixed)
        return read(full) if k == "file" else None
    def look(fn, *a):
        # 契約と共通の検査は、全部ここから呼ぶ。分からない時は「未確認」に書き、None を返す（無いとも合格とも言わない）
        try:
            return fn(*a)
        except Unsure as e:
            if not e.told:
                notes.update(e.items)
            return None
    def grep_any(p, pattern, sure=False):
        # sure = 選んだ側。.claude/rules で読み込まれるのは .md だけなので、ほかの file の語を根拠にしない
        # True = 語がある、False = 全部見て無い、None = path が無い。語が見つからず、見ていない物がある時は「分からない」
        ap, k = at(p)
        if k is None:
            return None
        rx = re.compile(pattern); to = {}; files = [ap]
        in_rules = os.path.normcase(ap) == os.path.normcase(os.path.join(lt, ".claude", "rules"))
        if k == "dir":
            files, bad = under(ap); to.update(bad)
        for f in files:
            try:
                if k == "dir":
                    if sure and in_rules and unalias(f) is not None and not f.lower().endswith(".md"):
                        continue
                    kf = kind(f)
                    if kf is None:                              # 一覧に出たのに、調べると無い（先の無い別名など）
                        raise Unsure({f: "を調べられない"})
                    if kf == "dir":                             # 同じディレクトリの中の別名。先は本来の置き場で見る
                        continue
                if rx.search(read(f)):
                    return True
            except Over:
                raise
            except Unsure as e:
                to.update(e.items)
        if to:
            raise Unsure(to)
        return False
    def _fields_ok(c, names):
        return all(isinstance(c.get(k), str) and c.get(k) for k in names)
    def sure_refs(text):
        # 囲み・コード・HTML に隠れようのない「@<パス> だけの行」のパス。迷う所は取らない（読まれない file を合格の根拠にしない）
        # 囲みや塊の HTML が閉じる所は追わない。最初の印から後は、全部取らない
        out = []; block = []
        hidden = lambda x: "\\`" in x or re.search(r"[`<\[]", re.sub(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)", "", x))
        for n, l in enumerate(text.split("\n") + [""]):
            l = re.sub(r"<!--[^`<\[\\]*?-->", "x", l)              # 1 行で閉じる comment は普通の字とみなす
            stop = re.search(r"```|~~~|<(?:!|\?|(?:pre|script|style|textarea)\b)", l, re.I) or (n == 0 and l.startswith("---"))
            if l.strip(" \t") and not stop:
                block.append(l); continue
            got = []
            for x in block:
                r = x.lstrip(" ").startswith("@") and re.fullmatch(r" {0,3}@([A-Za-z0-9./](?:\\ |(?<=[^\W_])_(?=[^\W_])|[^\W_]|[./-]){0,999})[ \t]*", x)
                if r and r.group(1).endswith((".md", ".txt")):  # ほかの拡張子は、読まれない物がある（.mdc など）
                    got.append(r.group(1).replace("\\ ", " "))
            if got and not any(hidden(x) for x in block):       # 行をまたいで隠れうる段落は取らない
                out += got
            block = []
            if stop:
                break
        return out
    # CLAUDE.md の取り込み。公式の読み方（文の途中の @・4 段まで・書いた file からの相対）と実測に合わせ、2 つの集まりに分ける:
    # 確かに読まれる file（選んだ側の grep の根拠）と、読まれうる file の全部（選ばない側の grep_absent。囲みの中の @ も含む）
    # 処理の量は、1 file の大きさと全体の予算（pay）で必ず止まる。文字列の処理は、長さに比例する時間で終わる物だけを使う
    unread = {}; texts = {}; seen_refs = {}; shown = {}         # unread = 中を確かめられない物 {書いた file: {パス}}
    real = functools.lru_cache(None)(unalias)                   # 渡すのは kind を通った名前だけ。途中に link は無いので、別名を解けば実体が決まる
    def is_file(p):
        # True = 読む file、False = 無い、None = 確かめられない
        try:
            return kind(p) == "file"
        except Unsure:
            return None
    def start(f):
        # 起点の file を読めるか。確かめられない時は「未確認」に出す
        ok = is_file(f)
        if ok is None:
            unread.setdefault(f, set()).add(f)
        return ok
    def load(f):
        # f の本文。分からない時は None。本文は実体ごとに 1 度だけ解く
        k = real(f)
        if k not in texts:
            texts[k] = None
            try:
                texts[k] = text_of(f, raw_of(f))
            except Over:
                pass                                            # 全体の「未確認」に出る
            except Unsure:
                unread.setdefault(f, set()).add(f)
        return texts[k]
    def visible(f):
        # context に入る文（選んだ側の語探し用）。公式は塊の comment を、実測では先頭の frontmatter も除く
        # 行の中の comment と、閉じない comment から後の全部も除く（狭い側へ外す）
        if f not in shown:
            text = re.sub(r"\A---[ \t]*\n.*?(?:\n---[ \t]*(?:\n|\Z)|\Z)", "", texts[real(f)], flags=re.S)
            out = []; i = 0
            while i >= 0:
                a = text.find("<!--", i)
                out.append(text[i:] if a < 0 else text[i:a])
                b = text.find("-->", a + 4) if a >= 0 else -1
                i = b + 3 if b >= 0 else -1
            shown[f] = " ".join(out)
        return shown[f]
    def import_refs(f, sure):
        # f に書かれた @ の先の file（対象の中に実在する物だけ）。字の上で対象の外の物と link は、触れる前に止める（//host/ は触れるだけでつながる）
        if (f, sure) in seen_refs:
            return seen_refs[f, sure]
        text = texts[real(f)]; out = {}; base = os.path.dirname(f)
        seen_refs[f, sure] = out
        one = re.compile(r"(?:\\ |\S){1,1001}")
        wide = (m.group().replace("\\ ", " ") for m in (one.match(text, a.end()) for a in re.finditer("@", text)) if m)
        try:
            for ref in sure_refs(text) if sure else wide:
                if len(ref) > 1000:                                 # 長すぎる名前。始めの 1,000 字の中は見る
                    unread.setdefault(f, set()).add(ref); ref = ref[:1000]
                full = os.path.join(base, ref)
                closed = ref.startswith("~") or not _inside(lt, os.path.abspath(full)) or first_link(os.path.dirname(full)) is not None
                # 広い方は、後ろに続く字（句点・#sec など）を 1 字ずつ外した名前も全部見る
                for n in range(len(ref), len(ref) - 1 if sure or closed else 0, -1):
                    pay(1, len(base) + n)
                    p = os.path.abspath(os.path.join(base, ref[:n]))       # OS が触れる形にする。.. は字の上で解く（実測。無いディレクトリを戻る形も読まれる）
                    if n < len(ref) and not _inside(lt, p) or os.path.normcase(p) == os.path.normcase(lt):      # 字を外すと対象の外へ出る名前とルート自身には触れない。@ の先でもないが、# で切った名前だけは、読まれうるので「未確認」
                        if ref[n:n + 1] == "#" and not _inside(lt, p):
                            unread.setdefault(f, set()).add(ref)
                        continue
                    ok = None if closed else is_file(p)
                    if ok is None:
                        unread.setdefault(f, set()).add(ref)
                    elif ok:
                        out[p] = 1
        except Over:
            pass                                                # 見つけた所までを返す。残りは全体の「未確認」に出る
        return out
    def loaded_files(roots, sure, limit=4):
        # {実体: file}。limit = 起点から何段目まで読むか（公式の上限は 4）
        files = {}; done = set()
        queue = [(r, 0) for r in roots if start(r)]
        for f, depth in queue:
            k = os.path.normcase(real(f))
            if k in done:
                continue                                       # 浅い段から順にたどるので、2 度目は見なくてよい
            done.add(k)
            if load(f) is None:
                continue
            files[k] = f
            if depth < limit:
                queue += [(p, depth + 1) for p in import_refs(f, sure)]
        return files
    # 起動の時に読まれる物。CLAUDE.md は、path_map で読み替えても、決まった場所の file を選ばない側に含める
    main_md, root_md = os.path.abspath(os.path.join(lt, mp("CLAUDE.md"))), [os.path.join(lt, *x) for x in (("CLAUDE.md",), (".claude", "CLAUDE.md"), ("CLAUDE.local.md",))]
    # 選んだ側の根拠は、本文と、本文から直に取り込んだ file だけ（読む順によらず、必ず読まれる）。2〜4 段目は、長い道で先に
    # 4 段目として読まれると、その先が読まれない。読む順は解かず、そこにだけ語がある時は「未確認」に出す。読み替え先は起点にしない。
    # 予算が切れても根拠が欠けないように、最初に読む
    sure_files = loaded_files(root_md[:1], True, 1)
    rules_md = []; to = {}; top = os.path.join(lt, ".claude", "rules")
    try:
        found, bad = under(top) if kind(top) == "dir" else ([], {})
        to.update(bad)
    except Over:
        found = []
    except Unsure:
        to[top] = ""; found = []
    for p in found:
        if p.lower().endswith(".md"):
            rules_md.append(p)
        elif link_to(p) is not None:
            to[p] = ""
    for p in to:
        unread.setdefault(p, set()).add(p)
    wide_files = {**sure_files, **loaded_files([main_md, *root_md], False)}
    far_files = loaded_files(root_md[:1], True)
    claude_md = (texts.get(real(main_md)) if start(main_md) else None) or ""
    by_rules = loaded_files(rules_md, False)
    of_rules = set(rules_md)
    rule_files = {k_: f for k_, f in by_rules.items() if f in of_rules and k_ not in wide_files}
    wide_files.update({k_: f for k_, f in by_rules.items() if k_ not in rule_files})
    def rel(f):
        if not _inside(lt, os.path.abspath(f)):                 # path_map の読み替え先だけ。利用者の名前を含みうるので出さない（別のドライブでは相対パスも作れない）
            return "path_map で読み替えた、対象の外のパス"
        return clean(os.path.relpath(os.path.abspath(f), lt).replace(os.sep, "/"))
    def wide_hit(pattern, files=wide_files):
        # 語のある、読まれうる file の名前（無ければ None）
        return next((rel(f) for f in files.values() if re.search(pattern, texts[real(f)])), None)
    def sure_hit(pattern, files):
        return next((rel(f) for f in files.values() if re.search(pattern, visible(f))), None)
    excludes = False
    for f in (os.path.join(lt, ".claude", x) for x in ("settings.json", "settings.local.json")):
        if start(f):
            excludes = "claudeMdExcludes" in (load(f) or "") or excludes
    for f, refs in unread.items():
        holds.append(f"CLAUDE.md の取り込み: {rel(f)} に、中を確かめられない物が {len(refs)} 件ある（対象の外を指す・link・読めない・名前が長すぎる・4 MiB を超える・UTF-8 の文章でない）")
    def there(p):
        try:
            os.lstat(p); return True
        except (FileNotFoundError, NotADirectoryError):
            return False
        except OSError:                                         # 権限が無いなど。無いとは言えない
            return True
    @functools.lru_cache(None)
    def git(*a, ok=(0,)):
        # git に聞くのはここだけ。設定に書かれた監視の program（core.fsmonitor）は動かさない。repo に入れて運べる「git の repo の形をしたディレクトリ」の中では、
        # git は起動しただけでその中の設定を読むので、.git より先に HEAD のある階が見つかる時は、git を起動しない
        d = os.path.realpath(target)
        while not there(os.path.join(d, ".git")):
            if there(os.path.join(d, "HEAD")) or os.path.dirname(d) == d:
                raise OSError
            d = os.path.dirname(d)
        # 20 秒: どの命令もふつう 1 秒かからない。混んだ端末でも終わり、git が待ち続けても検査が止まったままにならない長さ。過ぎたら「確かめられない」になる
        r = subprocess.run(["git", "-c", "core.fsmonitor=", "-C", target, *a], capture_output=True, timeout=20,
                           env={**{k: x for k, x in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE")}, "LC_ALL": "C"})
        if r.returncode not in ok or b"could not open" in r.stderr:       # 入れないディレクトリがある時は、一覧が足りない
            raise OSError
        return r.stdout.decode("utf-8", errors="surrogateescape")      # link を元の名前で調べる
    if excludes:
        holds.append("CLAUDE.md の取り込み: settings に claudeMdExcludes がある。読み込まれない file を、選んだ要素の根拠に数えているかもしれない")
    def _place(path):
        # 違反の時だけ作る置き場の表示（設計 design-l2l3.md rev.5 の (a)〜(c)）。表示は git が返した置き場から作り、
        # symlink をたどらない（追跡対象の symlink の先の名前を報告に入れない）。realpath は (b) の判定にだけ使う
        lt, lp = os.path.normpath(os.path.abspath(target)), os.path.normpath(os.path.abspath(path))
        if _inside(lt, lp):
            return clean(os.path.relpath(lp, lt).replace(os.sep, "/"))       # (a) 字の上で対象の中
        if _inside(os.path.realpath(target), os.path.realpath(path)):
            return "対象の中の置き場（綴りが対象と違う）"                     # (b) 8.3 の短い名前など綴りの違い
        return "対象の外の置き場"                                            # (c) ユーザー名を含む絶対パスを写さない
    def check_git_pre_push_hook(c):
        # local_targets.py の hook_install_decision と同じ判定（違反の文を選ぶ順は CR-118 の設計）
        if not _fields_ok(c, ("entry", "mark", "chained_pattern")):
            return False, "check の欄が不正"
        try:
            rx = re.compile(c["chained_pattern"])
        except re.error:
            return False, "check の欄が不正"
        try:
            hooks_path_set = git("config", "--get", "core.hooksPath", ok=(0, 1)).strip() != ""      # 1 = 設定が無い
            hook = git("rev-parse", "--git-path", "hooks/pre-push").strip()
            if not hook:
                return False, "git の hook を確かめられない"
            # hook は、push の時に git が動かす file そのもの。置き場は git の設定が決めるので、link もたどって読む
            if not os.path.isabs(hook):
                hook = os.path.join(target, hook)
            if not _inside(lt, os.path.abspath(os.path.join(lt, mp(c["entry"])))):
                return False, f"入口が対象の外（{c['entry']}）"                # (3a) path_map で対象の外の file を読まない
            entry, k = at(c["entry"])
            if k != "file":
                return False, f"入口が無い（{c['entry']}）"
            try:
                raw = None if state(hook) is None else read(hook) if hooks_path_set else raw_of(hook)
            except Over:
                raise
            except Unsure:
                raise OSError                                   # git の側の物なので、「未確認」でなく、下の「確かめられない」の違反にする
            if raw is None:
                return False, f"pre-push の hook が無い（{_place(hook)}）"
            if os.name != "nt" and not os.access(hook, os.X_OK):
                return False, f"pre-push の hook に実行の権限が無い（{_place(hook)}）"
            if hooks_path_set:
                # local_targets.py の _SH_COMMENT の写し（ずれは試験 T108 が見る）。字を見るだけで、実行されるかは見分けない
                if rx.search(re.sub(r"(?m)(?:^|(?<=[\s;&|()]))#.*$", "", raw)):
                    return True, ""
                return False, f"pre-push の hook が入口を呼んでいない（{_place(hook)}）"
            if c["mark"].encode() in raw and raw.replace(b"\r\n", b"\n") == raw_of(entry).replace(b"\r\n", b"\n"):      # バイトで比べ、違う字を同じに見ない
                return True, ""
            return False, f"pre-push の hook が入口と違う（古い版か別の hook）（{_place(hook)}）"
        except Unsure:
            raise
        except Exception as e:
            return False, f"git の hook を確かめられない（{type(e).__name__}）"
    def check_settings_hook(c):
        if not _fields_ok(c, ("event", "pattern")):
            return False, "check の欄が不正"
        try:
            rx = re.compile(c["pattern"])
        except re.error:
            return False, "check の欄が不正"
        base = f"settings.json の {c['event']} に /{c['pattern']}/ に当たる登録が無い"
        # 固定の場所。path_map で読み替えない（移植で共有し、Claude Code が project の設定として読む file はここ。設計 design-l2l3.md rev.4）
        text = text_at(".claude/settings.json", True)
        if text is None:
            return False, base + "（settings.json が無い）"
        try:
            doc = json.loads(text)
        except Exception:
            return False, base + "（JSON として読めない）"
        hooks = doc.get("hooks") if isinstance(doc, dict) else None
        groups = hooks.get(c["event"]) if isinstance(hooks, dict) else None
        for g in groups if isinstance(groups, list) else []:        # 形が違う要素は読み飛ばす
            hs = g.get("hooks") if isinstance(g, dict) else None
            for h in hs if isinstance(hs, list) else []:
                if isinstance(h, dict) and isinstance(h.get("command"), str) and rx.search(h["command"]):
                    return True, ""
        return False, base
    def check_settings_deny(c, who):
        # allow や別の欄にある字を根拠にしないよう、deny の配列の要素だけを、公式の文書にある書き方の一覧と丸ごと比べる（glob は解かない）
        any_of = c.get("any_of")
        if not isinstance(any_of, list) or not any_of or not all(isinstance(x, str) and x for x in any_of):
            return False, "check の欄が不正"
        text = text_at(".claude/settings.json", True)           # 固定の場所（settings_hook と同じ）
        doc = None; why = "（settings.json が無い）"
        if text is not None:
            try:
                doc = json.loads(text); why = ""
            except (ValueError, RecursionError):
                why = "（JSON として読めない）"
        perms = doc.get("permissions") if isinstance(doc, dict) else None
        deny = perms.get("deny") if isinstance(perms, dict) else None
        rules = [x for x in deny if isinstance(x, str)] if isinstance(deny, list) else []
        if not any(x in any_of for x in rules):
            return False, "settings.json の permissions.deny に、次のどれも無い: " + " / ".join(any_of) + why
        if any(x.startswith("Read(!") for x in rules):
            holds.append(f"{who} deny の打ち消し: settings.json の permissions.deny に Read(!…) の行がある。.env を deny から外していないかは、この検査では分からない")
        return True, ""
    def check_same_dir(c):
        # 呼ぶ側の script は、自分の置き場から相手を探す。path_map で読み替えた後の親を、字の上で比べる（file の有無は file_exists が見る）
        if not _fields_ok(c, ("path", "with")):
            return False, "check の欄が不正"
        a, b = (os.path.normcase(os.path.dirname(at(c[k])[0])) for k in ("path", "with"))
        return a == b, f"{c['path']} と {c['with']} が別のディレクトリにある（path_map で読み替えた後の置き場をそろえる）"
    def run_check(c, eid, mode):
        ty = c.get("type"); p = c.get("path", ""); pat = c.get("pattern", "")
        ok, msg = True, ""
        if ty == "file_exists":
            ok = at(p)[1] == "file"; msg = f"{p} が無い"
        elif ty == "file_absent":
            ok = at(p)[1] is None; msg = f"{p} が存在する（非選択要素の混入）"
        elif ty == "dir_absent":
            ok = at(p)[1] != "dir"; msg = f"{p}/ が存在する（非選択要素の混入）"
        elif ty == "grep":
            r = grep_any(p, pat, True) if p != "CLAUDE.md" else sure_hit(pat, sure_files) is not None if os.path.lexists(root_md[0]) else None
            far = sure_hit(pat, far_files) if r is False and p == "CLAUDE.md" else None
            if far:
                r = True; holds.append(f"{eid} [{mode}] /{pat}/ は、2 段目より先の取り込み（{far}）にだけある。読む順によっては読み込まれない（CLAUDE.md から直に取り込めば確かめられる）")
            if not r and p == "CLAUDE.md":
                pay()                                           # 予算を使い切っていれば、見ていない取り込みがあるので「無い」と言わない
            ok = (r is True); msg = f"{p} に /{pat}/ が無い" + ("（path 自体が無い）" if r is None else "")
            hit = wide_hit(pat) if not ok and p == "CLAUDE.md" else None
            if hit and wide_hit(pat, sure_files):
                msg += f"。{hit} の、読み込まれない所（comment・先頭の frontmatter・閉じない <!-- の後）にはある。その外に書く"
            elif hit:
                msg += f"。確かに読まれると言えない @ の先（{hit}）にはある。CLAUDE.md の、最初の囲みと塊の HTML より前に、@<パス> だけの行で直に書く"
        elif ty == "grep_absent":
            hit = wide_hit(pat) if p == "CLAUDE.md" else None
            ok = not hit if p == "CLAUDE.md" else grep_any(p, pat) is not True
            in_rules = wide_hit(pat, rule_files) if ok and p == "CLAUDE.md" else None
            if in_rules:                                        # rules を見る契約が無い要素もあるので、黙って通さない
                holds.append(f"{eid} [{mode}] rules の本文（{in_rules}）に /{pat}/ がある。選ばない要素の決まりかもしれない")
            msg = f"{p} に /{pat}/ が現れている（非選択要素の混入）" + (f"（{hit}。@ の先と .claude/CLAUDE.md も見る）" if hit else "")
        elif ty == "import":
            ok = at(p)[1] == "file" and re.search(r"^@" + re.escape(mp(p)) + r"\s*$", claude_md, re.M) is not None
            msg = f"CLAUDE.md に、契約の '{p}'" + (f"（読み替え先 '{said(mp(p))}'）" if p in path_map else "") + " の @ の行が無いか、その file が無い（名ばかり常時 load）"
        elif ty == "frontmatter_paths":
            if p in path_map:
                return  # 読み替え先は対象プロジェクトの load 戦略に従う（paths: を要求しない）
            txt = text_at(p); ok = False
            if txt is not None:
                m = re.match(r"^---\n(.*?)\n---", txt, re.S)
                ok = bool(m and re.search(r"^paths:", m.group(1), re.M))
            msg = f"{p} の frontmatter に paths: が無い（path-scope になっていない）"
        elif ty == "no_frontmatter_paths":
            # 常時 load の担保: frontmatter（先頭の --- 〜 ---）に paths: が無いこと。本文中の paths: は対象外
            if p in path_map:
                return  # 読み替え先は対象プロジェクトの load 戦略に従う
            txt = text_at(p); ok = False
            if txt is not None:
                m = re.match(r"^---\n(.*?)\n---", txt, re.S)
                ok = not (m and re.search(r"^paths:", m.group(1), re.M))
            msg = f"{p} が無いか、frontmatter に paths: がある（常時 load になっていない）"
        elif ty == "emphasis_max":
            txt = text_at(p); n = len(re.findall(r"IMPORTANT|YOU MUST", txt or ""))
            ok = txt is not None and n <= int(c.get("max", 5)); msg = f"{p} の emphasis が {n} 件（上限 {c.get('max', 5)}）" if txt is not None else f"{p} が無い"
        elif ty == "gitignore":
            ok = any(l.strip() in (pat, *c.get("alternatives", [])) for l in (text_at(".gitignore") or "").split("\n"))
            msg = f".gitignore に {' か '.join(repr(x) for x in (pat, *c.get('alternatives', [])))} の行が無い"
        elif ty == "git_pre_push_hook":
            ok, msg = check_git_pre_push_hook(c)
        elif ty == "settings_hook":
            ok, msg = check_settings_hook(c)
        elif ty == "settings_deny":
            ok, msg = check_settings_deny(c, f"{eid} [{mode}]")
        elif ty == "same_dir":
            ok, msg = check_same_dir(c)
        else:
            ok = False; msg = f"未知の check type '{ty}'"
        if not ok:
            v.append(f"C12 {eid} [{mode}] {ty}: {msg}")
    def is_selected(i):
        d0 = sels.get(i)
        return isinstance(d0, dict) and d0.get("selected") is True
    def is_deferred(i):
        d0 = sels.get(i)
        return isinstance(d0, dict) and d0.get("deferred") is True
    def has_file(p):
        return at(p)[1] == "file"
    required_files = set()
    for e in elements:
        if is_selected(e.get("id")) and not is_deferred(e.get("id")):
            required_files.update(e.get("files", []))
    for e in elements:
        eid = e.get("id"); selected = is_selected(eid)
        if is_deferred(eid):
            continue  # 長期計画: issue の実在は C11 で確認済み。契約・付随物の検査は実装時に行う
        contract = e.get("target_contract", {})
        for c in contract.get("when_selected" if selected else "when_unselected", []):
            look(run_check, c, eid, "selected" if selected else "unselected")
        # skills / commands / files の自動検査
        chosen = sels.get(eid, {}).get("skills") if isinstance(sels.get(eid), dict) else None
        for s in e.get("skills", []):
            want = selected and (e.get("kind") != "skill-group" or (isinstance(chosen, list) and s in chosen))
            exists = look(has_file, f".claude/skills/{s}/SKILL.md")
            if want and exists is False:
                v.append(f"C12 {eid} [selected] skill: .claude/skills/{s}/SKILL.md が無い")
            if (not want) and exists:
                v.append(f"C12 {eid} [unselected] skill: .claude/skills/{s}/ が存在する（非選択 skill の混入）")
        for cmd in e.get("commands", []):
            exists = look(has_file, f".claude/commands/{cmd}.md")
            if selected and exists is False:
                v.append(f"C12 {eid} [selected] command: .claude/commands/{cmd}.md が無い")
            if (not selected) and exists:
                v.append(f"C12 {eid} [unselected] command: .claude/commands/{cmd}.md が存在する（非選択 command の混入）")
        for f in e.get("files", []):
            exists = look(lambda p: at(p)[1] is not None, f)
            if selected and exists is False:
                v.append(f"C12 {eid} [selected] file: {f} が無い")
            if (not selected) and exists and f not in required_files:
                v.append(f"C12 {eid} [unselected] file: {f} が存在する（非選択要素の付随ファイルの混入）")
    # 共通契約
    if re.search(r"<!-- id:", claude_md):
        v.append("C12 common: CLAUDE.md に <!-- id: --> マーカーが残っている")
    if look(grep_any, ".claude/rules", r"<!-- id:") is True:
        v.append("C12 common: .claude/rules に <!-- id: --> マーカーが残っている")
    # 対象の直下の、移植元の clone は .gitignore に <名前>/ の行が要る。.setup-automate は名前だけで決め（中が空でも・link でも）、ほかは置き場の名前が自由なので、台帳を持つかで見分ける
    ignored = look(lambda p: {l.strip() for l in (text_at(p) or "").split("\n")}, ".gitignore")
    def dirs():
        try:
            with os.scandir(lt) as it:
                names = sorted(e.name for e in it if e.is_dir(follow_symlinks=False) and link_to(e.path) is None)
        except OSError:
            raise Unsure({lt: "を調べられない"})
        pay(len(names), sum(len(lt) + len(n) for n in names))
        return [n for n in names if os.path.normcase(n) != ".setup-automate"]
    def is_clone(n):
        try:
            return at(n + "/.claude/skills/agent-harness-bootstrap/provenance.json", True)[1] == "file"
        except Over:
            raise
        except Unsure:                                          # 1 つを調べられなくても、ほかは調べる
            raise Unsure({os.path.join(lt, n): "が移植元の clone かを調べられない"})
    if ignored is not None:
        found = [".setup-automate"] if ".setup-automate/" not in ignored and look(lambda p: at(p)[1] == "dir", ".setup-automate") else []
        found += [n for n in look(dirs) or [] if n + "/" not in ignored and look(is_clone, n)]
        v += [f"C12 common: 移植元の clone '{clean(n)}/' があるのに、.gitignore に '{clean(n)}/' の行が無い" for n in found]
    told = {os.path.normcase(os.path.abspath(f)) for f in unread}
    holds += [f"契約のパス: {rel(b)} {why}" for b, why in notes.items() if os.path.normcase(b) not in told]
    git_list = lambda *a: [x for x in git("ls-files", "-z", *a).split("\0") if x]
    # 下の階と上の階。契約の検査の後に行う（git に入れていない file が多くて予算を使い切っても、契約の違反は出す）
    above = n_links = 0
    try:
        kept = [x.split("\t", 1) for x in git_list("-s")]; new = git_list("-o", "--exclude-standard")
        # .claude と .claude/rules で終わる名前は、それ自身が link の時だけ出る。大文字と小文字を区別しない file system でも読まれるので、どの OS でも区別しない
        nested = lambda x: x != ".claude/claude.md" and (x.endswith(("/claude.md", "/claude.local.md", "/.claude", "/.claude/rules")) or "/.claude/rules/" in x and x.endswith(".md"))
        below = {x for x in [n for _, n in kept] + new if nested(x.lower())}
        below |= {x for x in new if x.endswith("/")} | {n for m, n in kept if m.startswith("160000 ")}      # 中の別の git の repo
        # link は、先がどこでも数える（git に入れた link は、symlink の使えない端末では普通の file になっている）。同じディレクトリの中の別名だけを外す
        names = [(True, n) for m, n in kept if m.startswith("120000 ")] + [(False, n) for n in new]
        try:
            pay(len(names), sum(len(lt) + len(n) for _, n in names))
            links = [(link_in(os.path.dirname(q)), q, m) for m, q in ((m, os.path.abspath(os.path.join(lt, n))) for m, n in names)]
            ends = [(None if via else link_to(q), m) for via, q, m in links]
            n_links = sum(alias(to) is None if to is not None else m for to, m in ends) + len({via for via, _, m in links if via and not m})
        except Over:
            pass
        # 対象が repo の下のディレクトリの時、上の階（repo の一番上まで）の物も起動の時に読まれる
        up = [os.path.join(target, *[".."] * n) for n in range(1, git("rev-parse", "--show-cdup").count("..") + 1)]
        for d in up:
            dot = os.path.join(d, ".claude")
            above += sum(there(os.path.join(d, x)) for x in ("CLAUDE.md", "CLAUDE.local.md"))
            above += 1 if link_to(dot) is not None else sum(there(os.path.join(dot, x)) for x in ("CLAUDE.md", "rules"))
    except (OSError, subprocess.SubprocessError):
        below = None
    if above:
        holds.append(f"CLAUDE.md の取り込み: この repo の上の階に CLAUDE.md・.claude/rules が {above} 件ある。この検査は中を見ない")
    if below is None or below or n_links:
        holds.append("CLAUDE.md の取り込み: " + (f"下の階の CLAUDE.md・rules・別の git の repo が {len(below)} 件、link が {n_links} 件ある" if below is not None else "git に聞けないので、下の階の CLAUDE.md・rules の有無が分からない")
                     + "。この検査は中を見ない")
    if over():
        holds.append(f"調べる量が上限（名前 {LIMIT[0]:,} 個、読む量 {LIMIT[1] >> 20} MiB）に達したので、残りを見ていない（CLAUDE.md の @ の先と .claude/rules の量か、git に入れていない file の数〔.gitignore の漏れ〕を減らす）")

# C6: 各 SKILL.md の metadata.provenance と台帳の突合
n_skills = 0
if os.path.isdir(skills_dir):
    for name in sorted(os.listdir(skills_dir)):
        p = os.path.join(skills_dir, name, "SKILL.md")
        if not os.path.isfile(p):
            continue
        n_skills += 1
        txt = open(p, encoding="utf-8").read()
        fm = txt.split("---", 2)
        if len(fm) < 3 or not txt.startswith("---"):
            continue
        # frontmatter 内の "metadata:" ブロック配下の provenance を取る（簡易 YAML 走査）
        declared = None
        in_meta = False
        for line in fm[1].splitlines():
            if re.match(r"^metadata:\s*$", line):
                in_meta = True
                continue
            if in_meta:
                if line.startswith("  "):
                    m = re.match(r"^\s+provenance:\s*(\S+)", line)
                    if m:
                        declared = m.group(1).strip('"').strip("'")
                else:
                    in_meta = False
        expected = prov_by_skill.get(name)
        if declared == "mixed" and name != "agent-harness-bootstrap":
            v.append(f"C6 {name}: metadata.provenance 'mixed' は agent-harness-bootstrap（台帳の保持者）にのみ許す")
        elif declared is None and expected is not None and name != "agent-harness-bootstrap":
            v.append(f"C6 {name}: 台帳では '{expected}' だが SKILL.md に metadata.provenance が無い")
        elif declared is not None and expected is None and declared != "mixed":
            v.append(f"C6 {name}: SKILL.md に metadata.provenance '{declared}' があるが台帳に未登録")
        elif declared is not None and expected is not None and declared != expected:
            v.append(f"C6 {name}: SKILL.md は '{declared}'、台帳は '{expected}' で不一致")

for line in warns + ["未確認 " + x for x in holds]:
    print(line)
for line in v:
    print(line)
print(f"SUMMARY elements={len(elements)} skills={n_skills} violations={len(v)}" + (f" unconfirmed={len(holds)}" if holds else ""))
PY
) || { echo "FAIL: 検査が途中で止まったので、結果は無い" >&2; exit 1; }   # --report でも、結果が無いのに 0 で終わらない

SUMMARY=$(printf '%s\n' "$OUT" | tail -n 1)
VIOL=$(printf '%s\n' "$OUT" | sed '$d')
N_VIOL=$(printf '%s' "$SUMMARY" | sed -E 's/.*violations=([0-9]+).*/\1/')

# 中を見られなかった物がある時は、合格の行だけで終わらせない
N_HOLD=$(printf '%s' "$SUMMARY" | sed -nE 's/.*unconfirmed=([0-9]+).*/\1/p')
hold_note() { if [[ -n "$N_HOLD" ]]; then echo "未確認 $N_HOLD 件: 上の「未確認」の行を人か審査役が見るまで、合格としない"; fi; }

if [[ "$MODE" == "report" ]]; then
  echo "=== provenance-check report ==="
  echo "$SUMMARY"
  [[ -n "$VIOL" ]] && printf '%s\n' "$VIOL"
  hold_note
  exit 0
fi

if [[ "$N_VIOL" != "0" ]]; then
  echo "FAIL: provenance.json と実体の不整合 ($N_VIOL 件)"
  printf '%s\n' "$VIOL"
  hold_note
  exit 1
fi
if [[ -n "$N_HOLD" ]]; then                                    # 合格と見分けが付くよう、合格の行を出さず、終了コードも変える
  echo "違反 0 件（未確認あり）: $SUMMARY"
  printf '%s\n' "$VIOL"
  hold_note
  exit 3
fi
echo "PASS: provenance.json は実体と整合 ($SUMMARY)"
[[ -n "$VIOL" ]] && printf '%s\n' "$VIOL"   # WARN 行（soft_depends_on の欠落）があれば表示
exit 0
