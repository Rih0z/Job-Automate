"""skill_review_own.py — Stop の skill レビューの判定を、その session が編集した skill に絞るための純粋な関数（CR-91 の (d)）。

hook-skill-review-gate.sh の python が読み込む（gate と整合の検査からは読まない）。記録の置き場（.tmp/skill-review-gate/edits-<sid>/）と
ファイルの読み書きは hook が持ち、ここは記録の中身の形と判定だけを持つ。標準ライブラリだけ。
"""
import json
import os
import re

import skill_review_scope

HOOK_NAME = "hook-skill-review-gate.sh"


def rel_in_root(root, path, cwd):
    """編集されたファイルのパス → root からの相対パス（`/` 区切り）。root の外なら None。

    `\\` は `/` に置き換える。相対パスは cwd（無ければ root）を基にする。realpath で実体にしてから normcase で比べる。
    """
    if not path:
        return None
    p = str(path).replace("\\", "/")
    base = cwd or root
    if not os.path.isabs(p):
        p = os.path.join(str(base), p)
    real_root = os.path.realpath(str(root))
    real_p = os.path.realpath(p)
    nr, np_ = os.path.normcase(real_root), os.path.normcase(real_p)
    if np_ == nr or not np_.startswith(nr.rstrip(os.sep) + os.sep):
        return None
    return os.path.relpath(real_p, real_root).replace(os.sep, "/").replace("\\", "/")


def record_obj(rel):
    """相対パス → 記録の中身（dict）か None（skill に関係しない）。"""
    scope = skill_review_scope.scope_from_paths([rel])
    if scope == "*":
        return {"all": True}
    if not scope:
        return None
    return {"names": sorted(scope)}


def _matches(matcher, tool):
    if matcher is None or matcher == "" or matcher == "*":
        return True
    try:
        return re.fullmatch(str(matcher), tool) is not None
    except re.error:
        return False


def registered(settings_obj):
    """settings.json の中身に、Write と Edit の両方に当たる PostToolUse の本 hook の登録があるか。

    整合の検査（check_skill_review_consistency.py の chk_hook）は command だけを見る。ここは絞り込むかどうかを決めるので matcher も見る。
    片方を直す時はもう片方も見直す。
    """
    hooks = settings_obj.get("hooks") if isinstance(settings_obj, dict) else None
    blocks = hooks.get("PostToolUse") if isinstance(hooks, dict) else None
    if not isinstance(blocks, list):
        return False
    for blk in blocks:
        if not isinstance(blk, dict):
            continue
        if not (_matches(blk.get("matcher"), "Write") and _matches(blk.get("matcher"), "Edit")):
            continue
        for h in blk.get("hooks") or []:
            if isinstance(h, dict) and HOOK_NAME in str(h.get("command", "")):
                return True
    return False


def read_own(texts):
    """記録のファイルの中身の並び → casefold した skill 名の集合か "*"（範囲を決められない＝全件）。"""
    names = set()
    started = False
    for t in texts:
        try:
            obj = json.loads(t)
        except ValueError:
            return "*"
        if not isinstance(obj, dict):
            return "*"
        if obj.get("all") is True or "fail" in obj:
            return "*"
        if set(obj) == {"start"} and obj["start"] is True:  # 型まで比べる（1 は start と認めない）
            started = True
            continue
        n = obj.get("names")
        if set(obj) == {"names"} and isinstance(n, list) and all(isinstance(x, str) for x in n):
            names.update(x.casefold() for x in n)
            continue
        return "*"
    return names if started else "*"


def split(needs, own):
    """needs（[(name, state)]）→ (mine, others)。own が "*" なら全部が mine。"""
    if own == "*":
        return list(needs), []
    mine = [x for x in needs if x[0].casefold() in own]
    others = [x for x in needs if x[0].casefold() not in own]
    return mine, others
