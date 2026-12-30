#!/usr/bin/env python3
"""対象の harness の全体を、公式原則の全件に当てて監査し、原則ごとの採点表にする（skills-audit のステップ 5）。

使い方（移植元のルートで動かす）:
  python harness_audit.py status --target DIR                # 3 行のどれが済みかを出す。何も書かない
  python harness_audit.py run --target DIR --row ROW         # 1 行（instructions・enforcement・rest）を監査して記録を残す
  python harness_audit.py summary --target DIR               # 記録から採点表を作る。審査役は起動しない

- 審査役は、制限付きの別の claude（道具は Read だけ）。対象から決めた物だけを写した一時ディレクトリで起動する。
  設定の env などの値は、写す前に伏せる。写しは、できてもできなくても消す。
- 起動と片付けは handoff-cold-read の run_cold_read.py の部品を使う。その skill が無い環境では run だけができず、
  まだ済んでいない行は未実施のまま残る（合格に数えない）。
- 書くのは <移植元>/.tmp/skills-audit/ と、OS の一時ディレクトリだけ。対象の中身は実行しない。
- 終了コード: 0 = できた、0 以外 = できなかった（標準エラーに理由の 1 行。標準出力には何も出さない）。
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from audit_records import RECORDS, _digest, record_path  # noqa: E402  （_shared/scripts への道もここで通る）
from anthropic_catalog import load_catalog  # noqa: E402
from skill_roster_check import _ncase, _real, _utf8_stream, _write_atomic, default_source_root  # noqa: E402

ROWS = ("instructions", "enforcement", "rest")
KINDS = {"instructions": ("claude-md", "rules"), "enforcement": ("settings", "hooks", "permissions")}  # 残りは rest
PROMPT = ".claude/skills/skills-audit/references/harness-prompt.md"
PARTS = ".claude/skills/handoff-cold-read/scripts/run_cold_read.py"
PRINCIPLES = ".claude/skills/_shared/anthropic-principles"
PREFIX = "skills-audit-"
ARGV = ["claude", "-p", "--model", "opus", "--restricted", "--safe-mode", "--strict-mcp-config", "--tools", "Read",
        "--no-session-persistence", "--output-format", "stream-json", "--verbose"]

# 写す場所と物。依頼文（references/harness-prompt.md）の表と同じにする（試験 09b が比べる）
PLACES = {
    "anywhere": ("CLAUDE.md", "AGENTS.md", ".mcp.json"),  # .claude/ の外の、どの階層でも
    "root": (".gitignore", "README.md", "REVIEW.md"),
    "dot_claude": ("settings.json", ".gitignore"),  # .claude/ の直下。ほかに *.md
    "folders": ("skills", "agents", "rules", "hooks", "commands", "output-styles", "workflows"),
    "extensions": (".md", ".py", ".sh", ".ps1", ".js", ".mjs", ".cjs", ".ts"),
}
IGNORED = (".git", "node_modules", ".tmp", "__pycache__")  # 入らず、見ない物にも出さない
HIDDEN = {"settings.json": {"env", "headers"}, ".mcp.json": {"env", "headers", "args", "url"}}
MASKED = "<伏せた値>"
# 設定と文書の写しには十分に大きく、誤って大きな木を指した時に止めるための値。測って決めた値ではない
MAX_BYTES = 100 * 1024 * 1024

FIELDS = ("location", "note", "should")
NEEDED = {"ok": ("location",), "gap": ("location", "note", "should"), "na": ("note",), "unseen": ("note",)}
JUDGED = {"gap": ("未達", "0"), "unseen": ("未実施", "-"), "ok": ("達成", "100"), "na": ("対象なし", "-")}  # 表の並び
NORMATIVITY = {"requirement": "必須", "recommendation": "推奨"}
REASONS = {"unlisted": "写す表に無い", "clone": "中に別のリポジトリがある", "link": "指す先が別の場所にある",
           "broken-json": "設定を読めない"}


class Failed(Exception):
    """できなかった理由。文は自分で書いた物だけにし、パスと答えの文を入れない。"""


# ---- 対象の範囲と写す中身
def _entries(target: str):
    """(相対パス, 絶対パス, 見ない理由か None) を返す。写す物は理由が None。"""
    todo = [("", os.path.realpath(target), None)]  # (相対パス, 実パス, .claude/ の中の深さ: 外は None、直下は 0)
    while todo:
        folder, real, depth = todo.pop()
        for name in sorted(os.listdir(real)):
            if name in IGNORED:
                continue
            rel, full = f"{folder}/{name}" if folder else name, os.path.join(real, name)
            is_dir, inside = os.path.isdir(full), depth is not None
            if not is_dir and not inside:
                if name == "CLAUDE.local.md":
                    yield rel, full, "unlisted"
                    continue
                if name not in PLACES["anywhere"] and (folder or name not in PLACES["root"]):
                    continue
            if _ncase(full) != _real(full):
                yield rel, full, "link"
            elif is_dir and os.path.lexists(os.path.join(full, ".git")):
                yield rel, full, "clone"
            elif name == ".claude-plugin" or (inside and ".local." in name):
                yield rel, full, "unlisted"
            elif is_dir:
                if depth == 0 and name not in PLACES["folders"]:
                    yield rel, full, "unlisted"
                else:
                    todo.append((rel, full, depth + 1 if inside else 0 if name == ".claude" else None))
            elif not os.path.isfile(full):
                yield rel, full, "unlisted"
            elif not inside:
                yield rel, full, None
            elif depth == 0:
                yield rel, full, None if name in PLACES["dot_claude"] or name.endswith(".md") else "unlisted"
            else:
                yield rel, full, None if os.path.splitext(name)[1] in PLACES["extensions"] else "unlisted"


TOKEN = re.compile(r'"(?:[^"\\]+|\\.)*"|[{}\[\]:,]|[^\s{}\[\]:,"]+|\s+')


def mask(body: bytes, keys: set):
    """設定の keys の欄の下にある値を全部伏せる。(中身, 伏せた数) を返し、JSON として読めなければ None。

    標準の json で読めた文だけを字句ごとにたどり、欄の位置で決める。値のほかの字は変えない。
    """
    try:
        text = body.decode("utf-8")
        bom, text = ("\ufeff", text[1:]) if text.startswith("\ufeff") else ("", text)
        json.loads(text)
    except (ValueError, RecursionError):
        return None
    out, stack, count = [bom], [], 0
    hide, at_key, key = False, False, None
    for token in TOKEN.findall(text):
        if token in "{[":
            stack.append((token, hide))
            at_key = token == "{"
        elif token in "}]":
            hide, at_key = stack.pop()[1], False
        elif token == ":":
            hide, at_key = hide or key in keys, False
        elif token == ",":
            kind, hide = stack[-1]
            at_key = kind == "{"
        elif token.isspace():
            pass
        elif at_key:
            key = json.loads(token)  # エスケープで書いた名前も、読んだ後の字で比べる
        elif hide:
            token, count = json.dumps(MASKED, ensure_ascii=False), count + 1
        out.append(token)
    return "".join(out).encode("utf-8"), count


def _broken_line(body: bytes):
    """JSON として読めなくなった行の番号。行が決まらない壊れ方（UTF-8 でない・入れ子が深すぎる）では None。"""
    try:
        json.loads(body.decode("utf-8-sig"))
    except json.JSONDecodeError as e:
        return e.lineno
    except (ValueError, RecursionError):
        pass
    return None


def _without_line(skipped: list) -> list:
    """見ない物の一覧から行の番号を除く。審査役に渡す一覧と hash に使い、番号だけの違いで監査し直さない。"""
    return [{"path": s["path"], "reason": s["reason"]} for s in skipped]


def _lines(body: bytes) -> int:
    """LF で分けた行の数。末尾の LF の後は数えない。"""
    return body.count(b"\n") + (1 if body and not body.endswith(b"\n") else 0)


def read_target(target: str) -> dict:
    """対象を 1 回だけ読む。審査役に渡す物と hash は、ここで読んだバイト列だけから作る。"""
    if not os.path.isdir(target):
        raise Failed("対象を読めない（--target が無いか、ディレクトリでない）")
    files, skipped = [], []
    try:
        found = sorted(_entries(target))
        if sum(os.path.getsize(full) for _, full, reason in found if reason is None) > MAX_BYTES:
            raise Failed(f"対象が大きすぎる（写す物の合計が {MAX_BYTES} バイトを超える）")
        for rel, full, reason in found:
            line = None
            if reason is None:
                with open(full, "rb") as fh:
                    body = fh.read()
                keys = HIDDEN.get(rel.rsplit("/", 1)[-1])
                got = mask(body, keys) if keys else (body, 0)
                if got:
                    files.append({"path": rel, "body": got[0], "lines": _lines(got[0]), "masked": got[1]})
                else:
                    reason, line = "broken-json", _broken_line(body)
            if reason:
                skipped.append({"path": rel, "reason": reason, **({"line": line} if line else {})})
    except OSError as e:
        raise Failed(f"対象を読めない（{type(e).__name__}）") from None
    digest = _digest({"files": {f["path"]: hashlib.sha256(f["body"]).hexdigest() for f in files},
                      "skipped": _without_line(skipped)})
    return {"files": files, "skipped": skipped, "sha256": digest}


# ---- 基準
def split_rows(index: dict) -> dict:
    """原則の全件を 3 行に分ける。rest は引き算なので、新しい種類の原則も漏れない。"""
    taken = {row: {i for kind in kinds for i in index["by_kind"].get(kind, ())} for row, kinds in KINDS.items()}
    rows = {row: [i for i in index["order"] if i in taken[row]] for row in KINDS}
    rows["rest"] = [i for i in index["order"] if not any(i in ids for ids in taken.values())]
    return rows


def _principle(item: dict) -> dict:
    """審査役に渡す欄。判定に使わない欄（取得日など）は入れない。"""
    return {"id": item["id"], "statement": item.get("current_statement", item["statement"]),
            "applies_to": sorted(set(item["applies_to"])), "normativity": item["normativity"],
            "normativity_note": item.get("normativity_note", ""), "section_url": item.get("section_url", ""),
            "additional_section_urls": sorted(set(item.get("additional_section_urls", []))),
            "check": item["check"], "quote": item["quote"]}


def _json_lines(items: list) -> str:
    """要素ごとに 1 行の配列。長い 1 行は、審査役の Read が途中で切るため。"""
    return "[\n" + ",\n".join(json.dumps(x, ensure_ascii=False) for x in items) + "\n]"


def read_basis(source: Path) -> dict:
    part = "harness-prompt.md"
    try:
        prompt = (source / PROMPT).read_bytes()
        part = "anthropic-principles"
        index, items = load_catalog(source / PRINCIPLES)
        rows = {}
        for row, ids in split_rows(index).items():
            principles = [_principle(items[i]) for i in ids]
            text = _json_lines(principles) + "\n"
            rows[row] = {"ids": ids, "text": text,
                         "sha256": _digest({"prompt": hashlib.sha256(prompt).hexdigest(), "principles": text})}
        return {"prompt": prompt, "rows": rows, "order": list(index["order"]),
                "items": {p: _principle(items[p]) for p in index["order"]}}
    except Exception as e:  # 基準が欠けた・壊れた形は、例外の種類を問わず同じ理由にする
        raise Failed(f"基準を読めない（{part}、{type(e).__name__}）") from None


# ---- 答えの照合
def _location_error(location: str, files: dict, opened: set, line_needed: bool):
    """根拠の場所の外れの理由。外れていなければ None。"""
    found = re.fullmatch(r"(.+):([0-9]{1,9})", location, re.S)
    path = (found.group(1) if found else location).replace("\\", "/")
    if path.startswith("/") or re.match(r"[A-Za-z]:", path) or ".." in path.split("/"):
        return "場所が、対象からの相対パスでない"
    if not found:
        return "場所の行の形が違う" if line_needed or ":" in path else None
    path = path[2:] if path.startswith("./") else path
    if path not in files:
        return "場所が、写しに無い file を指す"
    if path not in opened:
        return "場所が、審査役の開いていない file を指す"
    return None if 1 <= int(found.group(2)) <= files[path] else "場所の行が、file の中に無い"


def _answer_error(given: list, files: dict, opened: set):
    if len(given) != 1:
        return "答えが無い" if not given else "答えが重なっている"
    answer = given[0]
    result = answer.get("result")
    if not isinstance(result, str) or result not in NEEDED:
        return "知らない判定"
    if any(not isinstance(answer.get(name, ""), str) for name in FIELDS):
        return "欄が文字列でない"
    if any(not answer.get(name, "").strip() for name in NEEDED[result]):
        return "要る欄が空"
    if result in ("ok", "gap"):
        return _location_error(answer["location"].strip(), files, opened, result == "ok")
    return None


def check_answers(answers: list, ids: list, files: dict, opened: set):
    """(原則ごとの答え, 替えた件数)。形に合わない答えは、その原則だけを未実施に替える。"""
    out, replaced = [], 0
    for identifier in ids:
        given = [a for a in answers if isinstance(a, dict) and a.get("id") == identifier]
        error = _answer_error(given, files, opened)
        if error:
            replaced += 1
            out.append({"id": identifier, "result": "unseen", "location": "", "should": "",
                        "note": f"審査役の答えを使えない（{error}）。監査し直せば決まる"})
        else:
            out.append({"id": identifier, "result": given[0]["result"], **{k: given[0].get(k, "") for k in FIELDS}})
    return out, replaced


# ---- 審査役の起動
def load_parts(source: Path):
    """冷読の起動の部品を読み込み、一時ディレクトリの名前だけを替える（読み込んだ側だけ。元は変わらない）。"""
    name = PARTS.rsplit("/", 1)[-1]
    parts, missing = None, []  # 足りない物を、調べる順に
    if shutil.which("git") is None:
        missing.append("git が見つからない")
    if not (source / PARTS).is_file():
        missing.append(f"{name} が無い")
    else:
        old, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # 隣の skill に __pycache__ を作らない
        try:
            spec = importlib.util.spec_from_file_location("skills_audit_parts", source / PARTS)
            parts = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(parts)
        except Exception:
            missing.append(f"{name} を読み込めない")
        else:
            functions = ("make_workdir", "remove_workdir", "default_runner", "last_text", "last_result")
            lacking = [] if hasattr(parts, "PREFIX") else ["PREFIX"]
            lacking += [n for n in functions if not callable(getattr(parts, n, None))]
            if lacking:
                missing.append(f"{name} に {'・'.join(lacking)} が無い")
        finally:
            sys.dont_write_bytecode = old
    if missing:
        raise Failed("起動の部品が無い（handoff-cold-read の run_cold_read.py と git が要る。"
                     "無い環境では監査できず、まだ済んでいない行は未実施のまま残る）: " + "・".join(missing))
    parts.PREFIX = PREFIX
    return parts


def _stream(path: Path) -> list:
    """stream-json の行のうち、JSON の object の物。読めない行は飛ばす（答えの取り出しは部品の last_text が断る）。"""
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").split("\n"):
        try:
            item = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(item, dict):
            out.append(item)
    return out


def _model(stream: list, view: Path) -> str:
    """init の行で、制限が効いていたことを確かめて、モデルの名前を返す。"""
    inits = [x for x in stream if x.get("type") == "system" and x.get("subtype") == "init"]
    for x in inits:
        cwd, model = x.get("cwd"), x.get("model")
        if (x.get("tools") != ["Read"] or x.get("mcp_servers") != [] or not isinstance(cwd, str)
                or _real(cwd) != _real(str(view)) or not isinstance(model, str) or not model.strip()):
            break
    else:
        if inits:
            return inits[0]["model"]
    raise Failed("制限が効いていない（起動した審査役の道具・MCP・場所が、決めた物と違うか、確かめられない）")


def _opened(stream: list, view: Path, files: dict) -> set:
    """審査役が Read で開き、エラーでない結果が返った、写しの file。"""
    asked, done = {}, set()
    for item in stream:
        message = item.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for block in content if isinstance(content, list) else ():
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use" and block.get("name") == "Read" and isinstance(block.get("input"), dict):
                asked[str(block.get("id"))] = block["input"].get("file_path")
            elif block.get("type") == "tool_result" and not block.get("is_error"):
                done.add(str(block.get("tool_use_id")))
    paths = {_real(str(view / path)) for key, path in asked.items() if key in done and isinstance(path, str)}
    return {rel for rel in files if _real(str(view / "target" / rel)) in paths}


def _fill_view(work: Path, scope: dict, prompt: bytes, extra: dict) -> Path:
    view = work / "view"
    (view / "target").mkdir(parents=True)
    for item in scope["files"]:
        path = view / "target" / item["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(item["body"])
    files = _json_lines([{k: f[k] for k in ("path", "lines", "masked")} for f in scope["files"]])
    listing = f'{{"files": {files},\n"skipped": {_json_lines(_without_line(scope["skipped"]))}}}\n'
    for path, body in ((view / "files.json", listing.encode("utf-8", "replace")), (work / "prompt.txt", prompt),
                       *((view / name, text.encode("utf-8", "replace")) for name, text in extra.items())):
        with open(path, "wb") as fh:
            fh.write(body)
    return view


def launch(parts, runner, target: str, scope: dict, prompt: bytes, extra: dict) -> tuple:
    """制限付きの claude を 1 回起動して、(答えの object, モデルの名前, 開いた写しの file) を返す。

    extra は、写しの隣に置く file（名前 → 中身の文）。写しは、できてもできなくても消す。
    """
    try:
        work = parts.make_workdir(Path(target))
    except (OSError, RuntimeError) as e:
        raise Failed(f"置き場を作れない（{type(e).__name__}。OS の一時ディレクトリが、対象の下か git の中にある時もなる）") from None
    try:
        try:
            view = _fill_view(work, scope, prompt, extra)
        except OSError as e:
            raise Failed(f"置き場を作れない（写しを書けない: {type(e).__name__}）") from None
        output = work / "output.jsonl"
        try:
            code = (runner or parts.default_runner)(ARGV, view, work / "prompt.txt", output)
        except TimeoutError:
            raise Failed("時間切れ（審査役が、決めた時間で終わらない）") from None
        except OSError as e:
            raise Failed(f"起動できない（{type(e).__name__}。claude の CLI が要る）") from None
        if code != 0:
            raise Failed("起動できない（claude が 0 以外で終わった。--restricted を知らない版でもなる）")
        stream = _stream(output)
        model = _model(stream, view)
        answer = parts.last_result(parts.last_text(output))
        if answer is None:
            raise Failed("答えの形が違う（JSON の object 1 つでない）")
        return answer, model, _opened(stream, view, {f["path"]: f["lines"] for f in scope["files"]})
    finally:
        try:
            parts.remove_workdir(work, work)
        except (OSError, ValueError):
            print(f"注意: 一時ディレクトリ {work.name} を消せなかった（対象の写しを含む。OS の一時ディレクトリにある）", file=sys.stderr)


def ask(parts, runner, target: str, scope: dict, prompt: bytes, basis: dict) -> dict:
    """審査役を 1 回起動して、答えを照らした結果を返す。"""
    answer, model, opened = launch(parts, runner, target, scope, prompt, {"principles.json": basis["text"]})
    if not isinstance(answer.get("principles"), list):
        raise Failed("答えの形が違う（principles の配列を持つ JSON の object 1 つでない）")
    files = {f["path"]: f["lines"] for f in scope["files"]}
    principles, replaced = check_answers(answer["principles"], basis["ids"], files, opened)
    return {"model": model, "read": [len(opened), len(files)], "replaced": replaced, "principles": principles}


# ---- 記録
def _write(source: Path, rel: str, text: str) -> None:
    try:
        (source / rel).parent.mkdir(parents=True, exist_ok=True)
        ignore = source / RECORDS / ".gitignore"  # 記録は対象の引用を含むので、commit されないようにする
        if not ignore.exists():
            _write_atomic(str(ignore), "*\n")
        _write_atomic(str(source / rel), text)
    except OSError as e:
        raise Failed(f"記録を書けない（{type(e).__name__}）") from None


def _count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def usable(record, target_sha256: str, basis: dict) -> bool:
    """今の対象と基準の記録で、全部の欄がそろい、原則の過不足が無い。"""
    if not isinstance(record, dict) or not isinstance(record.get("principles"), list):
        return False
    read = record.get("read")
    return ((record.get("target_sha256"), record.get("basis_sha256")) == (target_sha256, basis["sha256"])
            and all(isinstance(record.get(k), str) for k in ("saved_at", "model")) and _count(record.get("replaced"))
            and isinstance(read, list) and len(read) == 2 and all(_count(n) for n in read)
            and all(isinstance(p, dict) and all(isinstance(p.get(k), str) for k in ("id", "result", *FIELDS))
                    and p["result"] in NEEDED for p in record["principles"])
            and [p["id"] for p in record["principles"]] == basis["ids"])


def _paths(target: str) -> dict:
    return {row: record_path(target, {"kind": "harness", "name": row}) for row in ROWS}


def load_records(source: Path, target: str, scope: dict, basis: dict) -> dict:
    """使える記録だけを、行の名前ごとに返す。"""
    out = {}
    for row, rel in _paths(target).items():
        try:
            record = json.loads((source / rel).read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            continue
        if usable(record, scope["sha256"], basis["rows"][row]):
            out[row] = record
    return out


def _counts(results: list) -> dict:
    return {name: results.count(name) for name in NEEDED}


def row_of(name: str, rel: str, record) -> dict:
    if record is None:
        return {"name": name, "done": False, **dict.fromkeys(
            ("record", "model", "counts", "replaced", "gaps", "read"))}
    results = [p["result"] for p in record["principles"]]
    return {"name": name, "done": record["replaced"] == 0, "record": rel, "model": record["model"],
            "counts": _counts(results), "replaced": record["replaced"],
            "gaps": [p["id"] for p in record["principles"] if p["result"] == "gap"], "read": record["read"]}


# ---- 原則ごとの表
def score(counts: dict):
    """達成 ÷（達成 + 未達）の百分率。切り捨てなので、1 件でも未達なら 100 にならない。割る数が 0 なら None。"""
    judged = counts["ok"] + counts["gap"]
    return counts["ok"] * 100 // judged if judged else None


def _cell(text: str) -> str:
    """信頼しない文を、表を崩さず、画像や HTML としても読まれない形にする。長さでは切らない。"""
    flat = re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", " ", text)
    return re.sub(r"([\\`*_\[\]<>|!&~#])", r"\\\1", flat).strip()


def _skipped_row(item: dict) -> str:
    line = f"（{item['line']} 行目で読めなくなった。直す所は、その前の行のこともある）" if "line" in item else ""
    return f"- {_cell(item['path'])}{line}"


def render(basis: dict, records: dict, skipped: list) -> tuple:
    """採点表の文と、標準出力に出す値を作る。file は読み書きしない。"""
    answers = {p["id"]: p for record in records.values() for p in record["principles"]}
    for row in ROWS:
        if row not in records:
            answers.update({i: {"id": i, "result": "unseen", "location": "", "should": "",
                                "note": f"監査していない（{row}）"} for i in basis["rows"][row]["ids"]})
    ranked = [answers[i] for kind in JUDGED for i in basis["order"] if answers[i]["result"] == kind]
    counts = _counts([a["result"] for a in ranked])
    total, not_run = score(counts), [row for row in ROWS if row not in records]
    replaced = sum(record["replaced"] for record in records.values())
    complete = not not_run and not replaced
    numbers = " / ".join(f"{JUDGED[k][0]} {counts[k]}" for k in ("ok", "gap", "unseen", "na"))
    title, basis_of_score = "全体の点数", ""
    if not complete:
        title = "途中の点数"
        basis_of_score = (f"{len(ROWS)} 行のうち {len(ROWS) - len(not_run)} 行、"
                          f"達成と未達の {counts['ok'] + counts['gap']} 件から。")
    lines = ["# 公式原則ごとの採点表", "",
             f"{title}: {'点数なし' if total is None else total}（{basis_of_score}{numbers}）", ""]
    if not complete:
        lines += [f"途中の結果。使える記録の無い行: {'・'.join(not_run) or 'なし'}。替えた原則: {replaced} 件", ""]
    for row in ROWS:
        record = records.get(row)
        lines.append(f"- {row}: 監査していない（使える記録が無い）" if record is None else
                     f"- {row}: {_cell(record['saved_at'])}、モデル {_cell(record['model'])}、"
                     f"開いた file {record['read'][0]} / 写しの file {record['read'][1]}")
    lines += ["", "| 原則 | 判定・点数 | 根拠 | 何がいけないか | どうあるべきか | 公式の決まり |", "|---|---|---|---|---|---|"]
    for answer in ranked:
        item = basis["items"][answer["id"]]
        lines.append("| " + " | ".join([
            f"{_cell(answer['id'])}（{NORMATIVITY.get(item['normativity'], '未確認')}）",
            " ".join(JUDGED[answer["result"]]), *(_cell(answer[k]) for k in FIELDS),
            f"確かめる事: {_cell(item['check'])} 引用: {_cell(item['quote'])} {item['section_url']}"]) + " |")
    lines += ["", "## 写しに入れなかった物", ""]
    for reason, text in REASONS.items():
        items = [s for s in skipped if s["reason"] == reason]
        if items:
            lines += [f"{reason}（{text}）: {len(items)} 件", "", *(_skipped_row(s) for s in items), ""]
    lines += ["## 見ていない場所", "", "- 利用者のホーム（`~/.claude/`）", "- 組織の管理設定",
              "- 写す表の場所のほか（ソースコードなど。範囲は references/harness-prompt.md の表）", ""]
    return "\n".join(lines), {"complete": complete, "counts": counts, "score": total,
                              "gaps": [a["id"] for a in ranked if a["result"] == "gap"], "not_run": not_run}


# ---- 命令
def status(source: Path, target: str, scope: dict, basis: dict) -> dict:
    records, paths = load_records(source, target, scope, basis), _paths(target)
    return {"rows": [row_of(row, paths[row], records.get(row)) for row in ROWS], "skipped": scope["skipped"]}


def run(source: Path, target: str, scope: dict, basis: dict, row: str, runner) -> dict:
    with contextlib.redirect_stdout(sys.stderr):  # 部品の注意を、結果の JSON に混ぜない
        got = ask(load_parts(source), runner, target, scope, basis["prompt"], basis["rows"][row])
    record = {"target_sha256": scope["sha256"], "basis_sha256": basis["rows"][row]["sha256"],
              "saved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **got}
    rel = _paths(target)[row]
    _write(source, rel, json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    return row_of(row, rel, record)


def summary(source: Path, target: str, scope: dict, basis: dict) -> dict:
    text, values = render(basis, load_records(source, target, scope, basis), scope["skipped"])
    rel = _paths(target)["rest"].rsplit("/", 1)[0] + "/principles.md"
    _write(source, rel, text)
    return {"table": rel, **values}


def _parser():
    p = argparse.ArgumentParser(description="対象の harness の全体を、公式原則の全件に当てて監査する")
    commands = p.add_subparsers(dest="command", required=True)
    for name, text in (("status", "3 行のどれが済みかを出す"), ("run", "1 行を監査して記録を残す"),
                       ("summary", "記録から、原則ごとの採点表を作る")):
        c = commands.add_parser(name, help=text)
        c.add_argument("--target", required=True)
        if name == "run":
            c.add_argument("--row", required=True, choices=ROWS)
    return p


def main(argv=None, source_root=None, runner=None) -> int:
    _utf8_stream(sys.stderr)
    _utf8_stream(sys.stdout)
    args = _parser().parse_args(argv)
    source = Path(source_root or default_source_root())
    try:
        scope, basis = read_target(args.target), read_basis(source)
        if args.command == "run":
            out = run(source, args.target, scope, basis, args.row, runner)
        else:
            out = (status if args.command == "status" else summary)(source, args.target, scope, basis)
        text = json.dumps(out, ensure_ascii=False, indent=2)
    except Failed as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # 例外の文には、パスや答えの文が入りうるので、種類だけを出す
        print(f"error: 想定外（{type(e).__name__}）", file=sys.stderr)
        return 1
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
