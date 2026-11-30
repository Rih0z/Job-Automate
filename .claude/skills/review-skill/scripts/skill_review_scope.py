"""変更のパスから、レビューの記録を確かめる skill の範囲を決める（git の hook が使う純粋な関数。CR-91）。"""
import re

SKILLS = ".claude/skills/"
HISTORY = ".claude/review-history/skill-review/"
GLOBAL_PREFIXES = (SKILLS + "review-skill/criteria/", SKILLS + "_shared/anthropic-principles/")
GLOBAL_FILES = (SKILLS + "_shared/anthropic-best-practices.json", HISTORY + "baseline-unreviewed.json")
HOOK_PATHS = (".githooks/", ".gitattributes")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")  # skill_review_lib._NAME_RE と同じ形（lib を読まずに使うため写す）


def scope_from_paths(paths):
    """パスの並び → skill 名の集合か "*"（全 skill）。

    - criteria・原則カタログ・SoT・負債台帳は他の全 skill の記録を失効させうるので "*"。
    - `.githooks/` と `.gitattributes`（git の hook の入口）の変更は review-skill を足す。
    - `_` で始まる名前（`_shared` など）と `.claude/skills` 直下のファイルは skill でないので外す。
    - 名前の形が `_NAME_RE` に合わない skill があれば "*"（名前で絞れないので広く取る）。
    """
    names = set()
    for p in paths:
        p = p.replace("\\", "/")
        if p.startswith(GLOBAL_PREFIXES) or p in GLOBAL_FILES:
            return "*"
        if p.startswith(HOOK_PATHS[0]) or p == HOOK_PATHS[1]:
            names.add("review-skill")
            continue
        for prefix in (SKILLS, HISTORY):
            if p.startswith(prefix):
                name, sep, _ = p[len(prefix):].partition("/")
                if not sep or name.startswith("_"):
                    break
                if not NAME_RE.match(name):
                    return "*"
                names.add(name)
                break
    return names


def is_zero(sha):
    """全 0 の sha（削除・remote に無い）。SHA-1 は 40 文字、SHA-256 のリポジトリは 64 文字。"""
    return bool(sha) and set(sha) == {"0"}


def push_ranges(lines, sha_exists):
    """pre-push の標準入力の行 → [(local sha, git log に渡す範囲の引数)]。

    範囲は remote sha が手元にある時 `<remote sha>..<local sha>`、全 0 か手元に無い時 `<local sha> --not --remotes`。
    local sha が全 0（削除）の行は飛ばす。形の合わない行は ValueError。
    """
    out = []
    for line in lines:
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 4:
            raise ValueError("pre-push の入力の形が想定と違う")
        _local_ref, local, _remote_ref, remote = parts
        if is_zero(local):
            continue
        if not is_zero(remote) and sha_exists(remote):
            out.append((local, ["%s..%s" % (remote, local)]))
        else:
            out.append((local, [local, "--not", "--remotes"]))
    return out


def skills_arg(scope):
    return "*" if scope == "*" else ",".join(sorted(scope))
