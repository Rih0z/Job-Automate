"""git の pre-commit・pre-push の本体: 確定する内容で変わった skill だけ、レビューの記録を確かめる（CR-91）。

`.githooks/pre-commit` が HEAD のこの file と gate 一式を OS の一時ディレクトリに書き出して起動する。
- pre-commit: index（git が設定した GIT_INDEX_FILE）で変わった skill を `--source=INDEX` で判定する。
- pre-push: 標準入力の行ごとに、送る範囲で変わった skill を `--source=<local sha>` で判定する。
- 評価できない時（git の失敗・gate が 0/1 以外・時間切れ）は止める（exit 1）。出力は NEEDS_REVIEW の行・WARN の行（一時ディレクトリのパスは gate が伏せる）・案内・評価不能の理由の 1 行。
"""
import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import skill_review_scope as scope  # noqa: E402

PFX = "[skill-review-githook] "


class Unevaluable(Exception):
    pass


def git(root, *args, ok=(0,)):
    exe = shutil.which("git")
    if not exe:
        raise Unevaluable("git が見つからない")
    try:
        r = subprocess.run([exe] + list(args), cwd=str(root), capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        raise Unevaluable("git %s を実行できない（%s）" % (args[0], type(e).__name__))
    if r.returncode not in ok:
        raise Unevaluable("git %s が終了コード %d で終わった" % (args[0], r.returncode))
    return r.returncode, r.stdout


def zsplit(out):
    return [p.decode("utf-8", "surrogateescape") for p in out.split(b"\0") if p]


def has_head(root):
    code, _ = git(root, "rev-parse", "--verify", "--quiet", "HEAD", ok=(0, 1))
    return code == 0


def run_gate(root, skills_value, source, deadline):
    gate = Path(__file__).resolve().parent / "skill_review_gate.py"
    left = deadline - time.time()
    if left <= 0:
        raise Unevaluable("時間切れ")
    cmd = [sys.executable, "-S", str(gate), "--repo-root=%s" % root, "--strict", "--skills=%s" % skills_value,
           "--source=%s" % source]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=left)
    except subprocess.TimeoutExpired:
        raise Unevaluable("gate が時間切れ")
    out = p.stdout.decode("utf-8", "replace").replace("\r", "")
    if p.returncode == 0:
        return []
    if p.returncode == 1:
        lines = [l for l in out.splitlines() if l.startswith("NEEDS_REVIEW") or l.startswith("WARN")]
        return lines or ["NEEDS_REVIEW: （gate が 1 で終わった。詳細の行なし）"]
    err = p.stderr.decode("utf-8", "replace").replace("\r", "").strip().splitlines()
    raise Unevaluable("gate が終了コード %d で終わった%s" % (p.returncode, "（%s）" % err[0][:200] if err else ""))


def pre_commit(root, deadline):
    if has_head(root):
        _, out = git(root, "diff", "--cached", "--name-only", "-z", "--no-renames")
    else:
        _, out = git(root, "ls-files", "-z")
    s = scope.scope_from_paths(zsplit(out))
    if not s:
        return []
    return run_gate(root, scope.skills_arg(s), "INDEX", deadline)


def pre_push(root, lines, deadline):
    def exists(sha):
        return git(root, "cat-file", "-e", sha + "^{commit}", ok=(0, 1, 128))[0] == 0

    try:
        ranges = scope.push_ranges(lines, exists)
    except ValueError as e:
        raise Unevaluable(str(e))
    bad = []
    for local, rng in ranges:
        _, out = git(root, "log", "--name-only", "--no-renames", "-m", "--format=", "-z", *rng)
        s = scope.scope_from_paths(zsplit(out))
        if s:
            bad += run_gate(root, scope.skills_arg(s), local, deadline)
    return bad


def main(argv):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", choices=("pre-commit", "pre-push"), required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("rest", nargs="*")
    a = ap.parse_args(argv)
    try:
        timeout = float(os.environ.get("SKILL_REVIEW_GITHOOK_TIMEOUT_SEC") or 180)  # PreToolUse の SKILL_REVIEW_TIMEOUT_SEC（既定 20）とは別の変数
    except ValueError:
        timeout = 180.0  # 本物のリポジトリで --skills=* の 1 回が 22〜50 秒（Windows、約 620 ファイルの書き出しと約 1,200 回の open）。pre-push の 2 行分を見込む
    deadline = time.time() + timeout
    try:
        if a.kind == "pre-commit":
            bad = pre_commit(a.root, deadline)
        else:
            bad = pre_push(a.root, sys.stdin.read().splitlines(), deadline)  # remote の名前と URL（引数）は使わない。範囲は送る行の sha で決まる
    except Unevaluable as e:
        sys.stderr.write(PFX + "評価不能: %s。止めます。手動で確かめる: python .claude/skills/review-skill/scripts/skill_review_gate.py --all --strict\n" % e)
        return 1
    if bad:
        sys.stderr.write(PFX + "レビューの記録が PASS でない skill があります:\n  " + "\n  ".join(bad) + "\n"
                         + PFX + "review-skill で別エージェントのレビューを通し、記録も commit してから実行してください。\n")
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as e:
        sys.stderr.write(PFX + "評価不能: 内部エラー（%s）。止めます。\n" % type(e).__name__)
        sys.exit(1)
