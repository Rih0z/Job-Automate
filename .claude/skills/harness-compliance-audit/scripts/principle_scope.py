"""変更した file の種類から、監査のレビュアーへ渡す公式の原則を引く。対応表の正本は ../reference/principle-scope.json。

  python principle_scope.py <リポジトリ相対の file>...   区分と、区分ごとの原則 file の絶対パスを JSON で出す
  python principle_scope.py --check                     原則の全件が区分か適用外のどちらかに分類され、区分に名指しした script が実在するかを確かめる

終了コード: 0 = 出せた・漏れなし / 1 = 分類の誤りか、名指しの script が無い / 2 = 使い方の誤りか、カタログ・対応表を読めない。書き込みはしない。
"""
import argparse
from fnmatch import fnmatchcase
import json
from pathlib import Path
from posixpath import normpath
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]
CATALOG = ROOT / ".claude/skills/_shared/anthropic-principles"
SCOPE = Path(__file__).resolve().parents[1] / "reference/principle-scope.json"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_shared/scripts"))
from anthropic_catalog import load_catalog, read_json  # noqa: E402


def expand(names, index):
    """対応表の principles を、原則の ID の集合と、カタログに無い名前の一覧にする。"""
    ids, unknown = set(), []
    for name in names:
        found = [name] if name in index["order"] else index["by_kind"].get(name)
        if found is None:
            unknown.append(name)
        else:
            ids.update(found)
    return ids, unknown


def check(index, scope):
    reached, errors, left_out = set(), [], []
    for row in scope["kinds"]:
        ids, unknown = expand(row["principles"], index)
        reached |= ids
        errors += [f"区分 {row['kind']}: カタログに無い名前か ID: {name}" for name in unknown]
        errors += [f"区分 {row['kind']}: files の script が無い（名前を変えたか消した）: {name}" for name in row["files"]
                   if name.startswith(".claude/skills/") and not set(name) & set("*[") and not (ROOT / name).is_file()]
    for row in scope["not_covered"]:
        name = row["id"]
        if name in left_out:
            errors.append(f"適用外に 2 回ある: {name}")
            continue
        left_out.append(name)
        if name not in index["order"]:
            errors.append(f"適用外に、カタログに無い ID: {name}")
        if name in reached:
            errors.append(f"区分と適用外の両方にある: {name}")
        if not row["reason"].strip() or not row["when"].strip():
            errors.append(f"適用外の理由（reason）か見る時（when）が空: {name}")
    missing = [name for name in index["order"] if name not in reached and name not in left_out]
    errors += [f"未分類: {name}（reference/principle-scope.json の kinds か not_covered に足す）" for name in missing]
    print(f"公式の原則 {len(index['order'])} 件: 区分で届く {len(reached)}・適用外 {len(left_out)}・未分類 {len(missing)}")
    print("".join(f"{line}\n" for line in errors), end="")
    return 1 if errors else 0


def resolve(files, index, scope):
    kinds = {name: next((row["kind"] for row in scope["kinds"]
                         if any(fnmatchcase(name, pattern) for pattern in row["files"])), None) for name in files}
    principles = {}
    for row in scope["kinds"]:
        if row["kind"] in kinds.values():
            ids, unknown = expand(row["principles"], index)
            if unknown:
                raise ValueError(f"区分 {row['kind']}: カタログに無い名前か ID: {unknown}")
            principles[row["kind"]] = [(CATALOG / f"{name}.json").resolve().as_posix()
                                       for name in index["order"] if name in ids]
    print(json.dumps({"files": kinds, "principles": principles}, ensure_ascii=False, indent=2))
    return 0


def main(argv):
    parser = argparse.ArgumentParser(description="変更した file の種類から、渡す公式の原則を引く")
    parser.add_argument("files", nargs="*", help="リポジトリ相対の file")
    parser.add_argument("--check", action="store_true", help="原則の分類の漏れと、名指しした script の実在を確かめる")
    args = parser.parse_args(argv)
    if args.check == bool(args.files):
        parser.error("file か --check のどちらか一方を渡す")
    files = [normpath(name.replace("\\", "/")) for name in args.files]
    for name in files:
        if Path(name).is_absolute() or name.startswith("../") or not (ROOT / name).is_file():
            parser.error(f"リポジトリ相対の、実在する file を渡す: {name}")
    try:
        index, _ = load_catalog(CATALOG)
        scope = read_json(SCOPE)
        return check(index, scope) if args.check else resolve(files, index, scope)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"カタログか対応表を読めない: {type(error).__name__}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
