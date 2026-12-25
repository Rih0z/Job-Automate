"""TDD の必須の項目と、工程の審査（review-gate）の観点の対応に、食い違いが無いかを確かめる。書き込みはしない。

必須の項目（ext.must_pass が true）は、次のどれかであること:
  - ID を practices に持つ観点のどれかが must_pass で、profile を持つ工程では全部の profile がその観点を採点する
  - ext.gate_exclusion（判定しない理由）がある
  - ext.gate_pending（食い違いのまま、利用者の判断を待っている）がある
check の文が項目を本当に問うているかは、機械では決められない（review-gate の手順 4 の承認で見る）。

出力: 標準出力に、必須の項目ごとの「ID<TAB>判定する観点か理由」。標準エラーに、違反か判断待ち。
終了コード: 0 = 違反も判断待ちも無い / 1 = 違反がある / 2 = file が読めないか形が違う /
           3 = 違反は無いが判断待ちが残る（合格ではない。対応がもう付いていても、印が残る間は 0 にしない）
"""
import argparse
import json
import sys
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[2]


def text(ext, key, name):
    """理由の文。欄が無ければ空。文でない値を空と読むと、判断待ちの印が黙って消えるので、確かめられない扱いにする。"""
    value = ext.get(key, "")
    if not isinstance(value, str):
        raise ValueError(f"{name}: {key} が文でない: {value!r}")
    return value.strip()


def is_must(value, name):
    """必須かどうか。真偽値でない値を任意と読むと、必須の項目を黙って飛ばすので、確かめられない扱いにする。"""
    if not isinstance(value, bool):
        raise ValueError(f"{name}: must_pass が真偽値でない: {value!r}")
    return value


def cited_by(stages):
    """{項目の ID: [(観点の名前, 必須で判定するか)]}"""
    cited = {}
    for stage in stages:
        profiles = [p["criteria"] for p in (stage.get("profiles") or {}).values()]
        for c in stage["criteria"]:
            name = f"{stage['stage']}.{c['id']}"
            judged = is_must(c.get("must_pass"), name) and all(c["id"] in ids for ids in profiles)
            for pid in c.get("practices", []):
                if pid.startswith("testing."):
                    cited.setdefault(pid, []).append((name, judged))
    return cited


def check(items, stages):
    """戻り値は (対応の行, 違反, 判断待ち)。"""
    rows, errors, waiting = [], [], []
    cited = cited_by(stages)
    exts = {i["id"]: i["ext"] for i in items}
    for pid in sorted(set(cited) - set(exts)):
        errors.append(f"{pid}: {'・'.join(name for name, _ in cited[pid])} が引いているが、項目が無い")
    for pid, ext in exts.items():
        reason, pending = text(ext, "gate_exclusion", pid), text(ext, "gate_pending", pid)
        if reason and pending:
            errors.append(f"{pid}: gate_exclusion と gate_pending の両方がある（決めたのか、待っているのか分からない）")
        elif pending:
            waiting.append(f"{pid}: {pending}")
        if not is_must(ext.get("must_pass"), pid):
            continue
        judged = [name for name, ok in cited.get(pid, []) if ok]
        rows.append(f"{pid}\t{'・'.join(judged) or reason or pending or '無い'}")
        if not (judged or reason or pending):
            others = "・".join(name for name, _ in cited.get(pid, [])) or "無い"
            errors.append(f"{pid}: 必須の項目なのに、必須で判定する観点も、外す理由も無い（引いている観点: {others}）")
    return rows, errors, waiting


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tdd", type=Path, default=SKILLS / "test-first-development/criteria/tdd-practices.json")
    parser.add_argument("--criteria-dir", type=Path, default=SKILLS / "review-gate/criteria")
    args = parser.parse_args(argv)
    try:
        items = json.loads(args.tdd.read_text(encoding="utf-8"))["practices"]
        stages = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(args.criteria_dir.glob("*.json"))]
        if not stages:
            raise ValueError(f"{args.criteria_dir} に観点定義の JSON が無い")
        rows, errors, waiting = check(items, stages)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"確かめられない: {type(error).__name__}: {error}", file=sys.stderr)
        return 2
    print("\n".join(rows))
    for line in errors:
        print(f"違反\t{line}", file=sys.stderr)
    if waiting:
        print(f"判断待ち {len(waiting)} 件（合格ではない）", *waiting, sep="\n  ", file=sys.stderr)
    return 1 if errors else 3 if waiting else 0


if __name__ == "__main__":
    sys.exit(main())
