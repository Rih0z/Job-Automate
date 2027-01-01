#!/usr/bin/env python
"""このリポジトリの検査と試験をまとめて回す。GitHub の CI（.github/workflows/checks.yml）も同じ script を呼ぶ。

使い方（リポジトリのルートで）: python .claude/skills/_shared/scripts/run_checks.py [オプション]
  --only 文字列     名前にこの文字列を含む物だけを回す（何度でも指定できる）
  --shard i/n       全体を n 個に分けた i 番目だけを回す（CI で分けて同時に回す時に使う）
  --jobs N          同時に走らせる数
  --timeout 秒      1 本ごとの時間の上限（超えたら FAIL）
  --list            回さずに名前だけを出す
終了コード: 0 = 全部通った / 1 = 1 本でも落ちた / 2 = 使い方の誤りか、回す物が 1 本も無い

検査は CHECKS に手で足す。試験は git が追跡するファイルから名前で見つけるので、足す時に登録は要らない。
入れるのは、リポジトリ全体を決まった引数で確かめられ、同じ commit なら同じ結果になる物だけ。
決まりの文にあるのに回さない物は、理由を EXCLUDED に書く。
"""
import argparse
import fnmatch
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
S = ".claude/skills/"
SHARED = S + "_shared/"
PORTAL = S + "docs-portal-html/scripts/build_portal.py"

HARNESS = "<harness の file>"  # harness_check.sh が中身を見る種別の追跡ファイル。組に分けて渡す
HARNESS_GLOBS = ["CLAUDE.md", "*/CLAUDE.md", ".claude/rules/*.md", ".claude/skills/*/SKILL.md", ".claude/skills/*.md",
                 ".claude/commands/*.md", ".claude/agents/*.md", ".claude/settings.json"]
HARNESS_GROUP = 12

CHECKS = [
    [SHARED + "scripts/check_compliance_status.py"],
    [SHARED + "scripts/lint_code.py"],
    [SHARED + "scripts/best_practices_catalog.py", "check"],
    [SHARED + "scripts/best_practices_catalog.py", "scan"],
    [SHARED + "scripts/anthropic_catalog.py", SHARED + "anthropic-principles",
     "--check", SHARED + "anthropic-best-practices.json"],
    [SHARED + "scripts/file_issue.py", "check"],
    [SHARED + "scripts/validate_slide_data.py", "practices", SHARED + "slide-best-practices.json",
     "--fetch-log", SHARED + "slide-sources/fetch-log.json"],
    [S + "architecture-diagram-docs/scripts/check_doc_practices.py", "check",
     S + "architecture-diagram-docs/criteria/doc-practices.json"],
    [S + "review-skill/scripts/check_skill_review_consistency.py"],
    [S + "review-skill/scripts/skill_review_gate.py", "--all", "--strict"],
    [S + "agent-harness-bootstrap/scripts/knowhow_check.py"],
    [S + "agent-harness-bootstrap/scripts/provenance-check.sh"],
    [S + "agent-harness-bootstrap/scripts/contract-selfcheck.sh"],
    [S + "select-slop-viewpoints/scripts/select_viewpoints.py", "--validate"],
    [S + "workflow-coverage-and-structure/scripts/workflow-doc-coverage-check.sh"],
    [".claude/hooks/doc_hygiene.py", "check", "--all"],
    [PORTAL, "check", "docs/site.json", "--strict"],
    [PORTAL, "verify", "docs/site.json"],
    [S + "harness-compliance-audit/scripts/harness_check.sh", HARNESS],
]

_LOCAL = "この端末だけの設定か状態（gitignore した資料・.git/hooks）を見るので、clone しただけの場所では確かめられない"
_ARTIFACT = "作った成果物を 1 つずつ渡して確かめる道具で、リポジトリ全体に当てる決まった引数が無い"
_DATED = "日付で結果が変わり、commit が無くても落ちるようになる"
EXCLUDED = {  # 「script」か「script と引数」 → 回さない理由
    ".claude/hooks/local_targets.py": _LOCAL,
    ".claude/hooks/local_propagation.py": _LOCAL,
    ".claude/hooks/local_diff.py": _LOCAL,
    ".claude/hooks/catalog_gate.py": _LOCAL + "。中で呼ぶ 3 つの検査は CHECKS にある",
    S + "agent-harness-bootstrap/scripts/session_ledger.py": _LOCAL,
    S + "agent-harness-bootstrap/scripts/handoff_lifecycle.py": _LOCAL,
    S + "issue-lifecycle-tracking/scripts/issue_tracker.py":
        "棚卸しの候補を出す道具で、合否が無い。check-new は commit の前の差分を見る物で、commit した後には見る物が無い",
    S + "skills-audit/scripts/skill_roster_check.py": "一覧の候補を出す道具で、利用者のホームの skill も見る",
    S + "skills-audit/scripts/audit_records.py": "一括監査の途中の記録を読み書きする道具で、合否が無い",
    S + "skills-audit/scripts/harness_audit.py": _ARTIFACT + "。別の claude を起動する",
    S + "skills-audit/scripts/audit_plan.py": _ARTIFACT + "。別の claude を起動する",
    S + "architecture-diagram-docs/scripts/check_diagram_html.py": _ARTIFACT,
    S + "article-html-from-json/scripts/render_article.py": _ARTIFACT,
    S + "readable-tech-docs/scripts/check_essence.py": _ARTIFACT,
    S + "readable-tech-docs/scripts/check_message_plan.py": _ARTIFACT,
    S + "readable-tech-docs/scripts/count_body_chars.py": _ARTIFACT,
    S + "slide-clarity-review/scripts/check_deck.py": _ARTIFACT,
    S + "slide-japanese-review/scripts/check_ja_slide.py": _ARTIFACT,
    S + "slide-clarity-review/scripts/finalize_review.py": _ARTIFACT,
    S + "stop-ai-slop-jp/scripts/check_concision.py": _ARTIFACT,
    S + "stop-ai-slop-jp/scripts/check_meaning_drift.py": _ARTIFACT,
    S + "handoff-cold-read/scripts/handoff_digest.py": _ARTIFACT,
    S + "handoff-cold-read/scripts/run_cold_read.py": _ARTIFACT + "。別の claude を起動する",
    S + "progress-report-format/scripts/render_report.py": _ARTIFACT,
    S + "sns-square-slides/scripts/make_square_cards.py": _ARTIFACT,
    S + "test-first-development/scripts/requirements_ledger.py": "開発対象の要件台帳を見る道具で、ここには台帳が無い",
    S + "agent-harness-bootstrap/scripts/provenance-check.sh --target": "移植先のリポジトリを渡す形（--selection も選択の記録を渡す形）。引数なしの形は CHECKS にある",
    SHARED + "scripts/validate_slide_data.py deck-spec": _ARTIFACT + "（palette も同じ）。practices は CHECKS にある",
    SHARED + "scripts/anthropic_catalog.py --freshness": _DATED + "。合否は無く、レビューの前に動かす",
    SHARED + "scripts/best_practices_catalog.py stale": "日付で変わる候補を出す道具。--fail を付けた時だけ合否がある",
    SHARED + "scripts/check_tdd_gate_mapping.py":
        "判断のページの 35・36 の答えを待つ間は、判断待ちが残る印の終了コード 3 で終わる。答えを当てたら CHECKS へ移す（CR-148）",
    PORTAL + " inventory": _DATED + "。課題を終えた時に手元で回す",
}

_TIMED = "経過時間の上限を見る試験があり、ほかと同時に走ると負荷で落ちる（CR-206）"
SERIAL = {
    ".claude/hooks/test_pre_git_commit_identity_gate.py": _TIMED,
    ".claude/hooks/test_pre_git_skill_review_gate.py": _TIMED,
    ".claude/hooks/test_pre_git_doc_hygiene_gate.py": _TIMED,
    SHARED + "scripts/test_file_issue.py": _TIMED,
    S + "agent-harness-bootstrap/scripts/test_session_ledger.py": _TIMED,
}


def tracked(root):
    done = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True)
    return sorted(filter(None, done.stdout.decode("utf-8").split("\0")))


def find_tests(root):
    files = tracked(root)
    runners = {f.rsplit("/", 1)[0] for f in files if f.endswith("scripts/tests/run_tests.py")}
    found = []
    for rel in files:
        folder, _, name = rel.rpartition("/")
        if "fixtures" in folder.split("/"):
            continue
        if folder in runners:
            if name == "run_tests.py":
                found.append(rel)
        elif re.fullmatch(r"test_.*\.(py|sh)|.*\.test\.sh", name):
            found.append(rel)
    return found


def find_bash():
    """Windows で素の bash を呼ぶと WSL が起動することがあるので、Git に付く bash を場所で決める。"""
    git = shutil.which("git") if os.name == "nt" else None
    for parent in Path(git).resolve().parents if git else ():
        if (parent / "bin/bash.exe").is_file() and (parent / "cmd").is_dir():
            return str(parent / "bin/bash.exe")
    return shutil.which("bash") or "bash"


def build_jobs(root, checks):
    """(名前, 引数の並び, 試験か) の一覧。検査が先、試験が後。"""
    jobs = []
    for check in checks:
        if check[-1] != HARNESS:
            jobs.append((" ".join(check), check, False))
            continue
        files = [f for f in tracked(root) if any(fnmatch.fnmatch(f, g) for g in HARNESS_GLOBS)]
        groups = [files[i:i + HARNESS_GROUP] for i in range(0, len(files), HARNESS_GROUP)]
        jobs += [(f"{check[0]} 組 {i}/{len(groups)}", check[:-1] + g, False) for i, g in enumerate(groups, 1)]
    return jobs + [(rel, [rel], True) for rel in find_tests(root)]


def kill_tree(process):
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
    else:
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def run_job(root, job, timeout):
    """(名前, 通ったか, 秒, 出力) を返す。"""
    name, args, is_test = job
    if is_test and args[0].endswith(".py"):
        try:
            text = (root / args[0]).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            return name, False, 0.0, f"試験の file を読めない（git は追跡している）: {error}\n"
        if re.search(r"^(import|from) unittest", text, re.M) and "__main__" not in text:
            return name, False, 0.0, "`__main__` の入口が無いので、起動しても試験が 1 件も走らない。unittest.main() を足す\n"
    head = [find_bash()] if args[0].endswith(".sh") else [sys.executable, "-X", "utf8", "-B"]
    begin = time.monotonic()
    # 出力は file で受ける。pipe だと、残った孫の process が口を持つ間、上限を過ぎても待ち続ける
    with tempfile.TemporaryFile() as sink:
        process = subprocess.Popen(head + args, cwd=root, stdin=subprocess.DEVNULL, stdout=sink,
                                   stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
        try:
            passed, extra = process.wait(timeout) == 0, ""
        except subprocess.TimeoutExpired:
            kill_tree(process)
            passed, extra = False, f"\n時間の上限（{timeout:g} 秒）を超えたので止めた\n"
        sink.seek(0)
        return name, passed, time.monotonic() - begin, sink.read().decode("utf-8", "replace") + extra


def skipped(output):
    """通った試験の中で飛ばした件数。飛ばした物を、確かめた物と読み違えないように見せる。"""
    return sum(int(n) for n in re.findall(r"^OK \(.*?skipped=(\d+)", output, re.M))


def positive(text):
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError("1 以上の整数にする")
    return int(text)


def shard(text):
    match = re.fullmatch(r"(\d+)/(\d+)", text)
    if not match or not 1 <= int(match[1]) <= int(match[2]):
        raise argparse.ArgumentTypeError("i/n の形で、1 <= i <= n にする")
    return int(match[1]), int(match[2])


def main(argv, root=ROOT, checks=CHECKS, serial=SERIAL):
    parser = argparse.ArgumentParser(description="検査と試験をまとめて回す")
    parser.add_argument("--only", action="append", default=[])
    parser.add_argument("--shard", type=shard, default=(1, 1))
    parser.add_argument("--jobs", type=positive, default=max(1, min(4, (os.cpu_count() or 1) // 2)))
    parser.add_argument("--timeout", type=float, default=1800)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)

    jobs = build_jobs(root, checks)
    if not any(is_test for _, _, is_test in jobs):
        print("試験が 1 本も見つからない（git の作業ツリーのルートか、名前の規則を確かめる）")
        return 2
    index, count = args.shard
    jobs = [j for j in jobs if not args.only or any(word in j[0] for word in args.only)][index - 1::count]
    if not jobs:
        print("回す物が無い（--only か --shard を確かめる）")
        return 2
    if args.list:
        print("\n".join(name for name, _, _ in jobs))
        return 0

    failed = []

    def report(result):
        name, passed, seconds, output = result
        note = f"（中で飛ばした試験 {skipped(output)} 件）" if skipped(output) else ""
        print(f"{'PASS' if passed else 'FAIL'} {seconds:6.1f}s {name}{note}", flush=True)
        if not passed:
            failed.append(name)
            print("".join(f"    | {line}\n" for line in output.splitlines()[-60:]), flush=True)

    with ThreadPoolExecutor(args.jobs) as pool:
        for result in pool.map(lambda j: run_job(root, j, args.timeout), [j for j in jobs if j[0] not in serial]):
            report(result)
    for job in (j for j in jobs if j[0] in serial):
        report(run_job(root, job, args.timeout))
    print(f"SUMMARY PASS={len(jobs) - len(failed)} FAIL={len(failed)}")
    for name in failed:
        print(f"  FAIL {name}")
    return 1 if failed else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
