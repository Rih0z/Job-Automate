#!/usr/bin/env python3
"""check_meaning_drift.py — 日本語の文章を直す前と後で、数値・否定・条件（限定を含む）が消えたり増えたりした所を候補に出す。

使い方:
  python .claude/skills/stop-ai-slop-jp/scripts/check_meaning_drift.py <直す前> <直した後>

出力: <直した後>:<行>: 数値|否定|条件|限定 <前> → <後> 「前の文」→「後の文」（文ごと消えた時は <直す前>:<行>）。最後に「候補 n 件。…」。
候補は確かめる場所で、合否ではない。0 件でも、意味が同じだとは言えない。
流れ: 文に分け、前後で同じ文を除き、残った文を字の重なりで組にして（1 文を 2 文に分けた直しと、その逆も 1 組）、組ごとに数を比べる。
見ない物:
  「一日・一時・一番・ひとつ」のような、数と決められない語。期限の「まで・から・前・以降・以前」と、数の後ろの「近く・余り」。「3 時半」の「半」。「すべて・毎日」のような範囲の語。「3万5000円」と「35,000円」が同じ額である事。「三畳」のように、表に無い漢字の数え方に付く漢数字。
  「数件・半分」のような、数字で書かない量。「数十人」と「十人」の違い（どちらも 10 と数える）。「3〜5 件」の「〜」のような範囲の記号（両端の数だけを比べる）。午前と午後。
  「不合格・無効」のように、語の中にある打ち消し（不可・不要・不明と、未〜・非〜は見る）。「許可せぬ」の「ぬ」。「押すと消える」の「と」、「雨でも・降っても」の「でも・ても」、「会員次第で」の「次第」、平仮名の「かぎり」の条件。
  主題・誰が誰に・「A だけでなく B も」から消えた A・禁止と許可の入れ替わり・許可と能力と義務の違い・名前、同じ組の中での入れ替わり。段落の途中で改行した文は、行ごとに見る。
時間: ほぼ同じ形の文が多いと、直した文の数の 2 乗で増える（そういう 2,000 行を全部直した file で 7 秒ほど）。
終了コード: 0 = 候補なし / 1 = 候補あり / 2 = 引数か file の誤り（stderr に 1 行）。
file を書かず、ネットワークも外部コマンドも使わない。標準ライブラリだけを使う（Python 3.8 以上）。
"""
import re
import sys
import unicodedata
from collections import Counter
from decimal import Decimal
from pathlib import Path

# 行の頭の見出し・引用・箇条の印と番号（数値に数えない）
MARK = re.compile(r"^\s*(?:#+\s*|>\s*|[-*+]\s+|[・※①-⑳]\s*|\d+[.)．）](?!\d)\s*)*")
SENTENCE = re.compile(r"[^。！？!?]+[。！？!?]*")

KANJI = {c: i for i, c in enumerate("〇一二三四五六七八九")}
TENS = {"十": 10, "百": 100, "千": 1000}
SCALE = {**TENS, "万": 10 ** 4, "億": 10 ** 8, "兆": 10 ** 12}
COUNTER = (r"(?:パーセント|ポイント|ページ|つ|人|名|件|個|本|枚|台|冊|社|部署|か所|箇所|種類|項目|章|回|倍|割|円|ドル|位|階|歳|年|行|文|匹|"
           r"[かカヵヶケ]月|月|週間|週|日間|時間|分間|秒|万|億|兆)")
LOOSE = r"日|時|番|分|度|点|字|歩"  # 漢数字の「一」だけの語とは紛れる数え方（「一番・一時」）
UNIT = r"%|" + COUNTER + "|" + LOOSE + r"|[A-Za-z]+|[ァ-ヶー]+"
SAME_UNIT = {"パーセント": "%", "箇所": "か所", "日間": "日", "週間": "週", "分間": "分", **{c + "月": "か月" for c in "カヵヶケ"}}
# 漢数字は、数える語が続く時だけ数にする。「一」だけの語は「一部・一日中・一時的・一番」と紛れるので、狭く見る
KANJI_NUMBER = re.compile(
    r"(?<=分の)[一二三四五六七八九十]+|(?<=第)[一二三四五六七八九十]+(?!者)|"
    r"(?:[二三四五六七八九][〇一二三四五六七八九十百千]*|[一十百千][〇一二三四五六七八九十百千]+)(?=" + COUNTER + "|" + LOOSE + r")|"
    r"(?<!\d)[十百千](?=" + COUNTER + r"|日|時|番|点)|(?<!一人)一(?=" + COUNTER + r"(?![一-龥]|ひとり)|[万億兆])")
NUMBER = re.compile(
    r"(?P<least>(?:最大|最低|最長|最短|少なくとも|多くとも)(?=[でも]{0,2}、?(?:約|およそ|ほぼ)?\d))?[でも]{0,2}、?"
    r"(?P<about>(?<![契予節要倹制解成規条公集特婚誓密盟締売])約|(?<=約)約|およそ|ほぼ|おおよそ)?"
    r"(?P<num>(?<![0-9.])(?:(?<![A-Za-z0-9])-)?\d+(?:\.\d+)*)(?P<man>[百千]?[万億兆]|[百千])?(?P<unit>" + UNIT + r")?"
    r"(?P<tail>以上|以下|以内|未満|を?超|を?上回|を?下回|より前|より後|ほど|程度|くらい|ぐらい|前後|弱(?![点体気いくま])|強(?![調化制引力いくまめ]))?")
SAME_LIMIT = dict.fromkeys(("約", "およそ", "ほぼ", "おおよそ", "ほど", "程度", "くらい", "ぐらい", "前後"), "約")
SAME_LIMIT.update({"少なくとも": "以上", "最低": "以上", "多くとも": "以下", **dict.fromkeys(("を超", "を上回", "上回"), "超"), **dict.fromkeys(("を下回", "下回"), "未満")})

# 否定に見えるが、打ち消しではない形（先に消す）
NOT_NEGATION = re.compile(
    r"(?:な|無)(?:ければ|くては|いと)(?:なら|なり|いけ)(?:ない|ず|ません|なかった)|(?:ざるを得|ねばなら)(?:ない|ず|ません)|"
    r"かも(?:しれ|知れ)(?:ない|ません)|に(?:違い|ちがい|相違)(?:ない|ありません)|(?:に|と)?(?:ほか|他)な(?:らない|りません)|"
    r"だけ(?:で|じゃ)(?:は)?なく|のみならず|(?:では|じゃ)(?:ない|ありません)(?:だろう|でしょう)?か(?!ら)|"
    r"(?:(?<=[がはもの、])|(?<=すべて)|(?<=全て)|(?<=ほとんど))なくな[らりるれっ]|をなく[さしすせそ]|こな[さしすせそ]|(?:^|、)まず|必ず|(?<![一-龥])はず|わずか|思わず|つな[いぐ]|まもなく|間もなく|(?:^|(?<=[とをはに、]))みな[しさす]|少な(?:い|く|か)|すくな(?:い|く)|危な(?:い|く)|申し訳(?:ない|ありません)|やむを得(?:ない|ず|ません)|仕方な[くい]|とんでもない|さりげな[くい]|何気な[くい]|不可[欠避分逆]|欠かせ(?:ない|ません)|是非|未然|相変わらず")
ONLY = re.compile(r"(?<!た)しか(?![しもっ])([^、。]*?)(?:ない|なかった|ません)")  # 「しか〜ない」は限定。打ち消しに数えない
NEGATION = re.compile(
    r"(?:な|無)(?:い|く|かっ|けれ|し(?!遂|と?げ)|さ(?=そう|すぎ))|ません|ず(?=に|、|と|$|[一-龥ァ-ヶ])|(?<=[せわからばた])ず(?![つらねけかいはれを])|"
    r"(?<=[うくすつぬむるぐぶ])な(?=よ?$)|不(?:可能?|要|明)|未(?=[一-龥])(?!来|満|明)|非(?=[一-龥])(?!常)")
IF = re.compile(
    r"場合|(?<=[うくぐすつぬぶむるただいのなんァ-ヶー一-龥])(?<![日数何同当臨一毎定常随即平瞬実国])(?:時|とき|際)(?=は|に|、|だけ|の|も)|なら(?![なびべぶずう]|では)|(?<!も)[ただ]ら(?![しさせなけ])|"
    r"(?<=[えけげせてねべめれ])(?<!例え)(?<!たとえ)(?<!言え)(?<!によれ)ば(?!かり)(?=[、一-龥ぁ-んァ-ヶ0-9])|(?<!できる)(?<!出来る)(?<!可能な)(?<!に)限り(?!で|あ[るり]|な[くい])")
LIMIT = re.compile(r"(?<!できる)(?<!出来る)だけ(?!ど)|のみ|限る|(?<=に)限り|限定(?!的)|限って|限られ|以外|(?<!り)除[いくき]|専用|一部|ただし|例外")


def kanji_to_digits(match):
    total = digit = 0
    for c in match.group():
        if c in TENS:
            total, digit = total + (digit or 1) * TENS[c], 0
        else:
            digit = digit * 10 + KANJI[c]
    return str(total + digit)


def units(text):
    """(行番号, 文, 比べる形) の並び。"""
    found = []
    for no, line in enumerate(text.splitlines(), 1):
        for part in SENTENCE.findall(MARK.sub("", line)):
            shown = part.strip().rstrip("。！？!?")
            plain = re.sub(r"[\s*`_]", "", unicodedata.normalize("NFKC", re.sub(r"(?<=\d)[ 　]+(?=\d)", "・", shown)).replace("\u2212", "-"))
            plain = re.sub(r"(?<=\d),(?=\d{3})", "", KANJI_NUMBER.sub(kanji_to_digits, plain))
            if plain:
                found.append((no, shown, plain))
    return found


def without_same(before, after):
    """前後にある同じ文を、同じ数だけ除く（並べ替えで候補を出さない）。"""
    same = Counter(u[2] for u in before) & Counter(u[2] for u in after)

    def rest(side):
        left, kept = Counter(same), []
        for unit in side:
            if left[unit[2]]:
                left[unit[2]] -= 1
            else:
                kept.append(unit)
        return kept
    return rest(before), rest(after)


def shape(plain):
    """似た文を探すための 2 字の組。平仮名だけの組は、どの文にもあるので外す。"""
    pairs = {plain[i:i + 2] for i in range(len(plain) - 1)}
    return {p for p in pairs if not re.fullmatch(r"[ぁ-ん、]+", p)} or pairs or {plain}


def groups(before, after):
    """どちらかから見て一番似た相手どうしを結び、つながった文を 1 組にする。"""
    nodes = [(0, u) for u in before] + [(1, u) for u in after]
    shapes = [shape(u[2]) for _, u in nodes]
    parent = list(range(len(nodes)))

    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i

    size, has = [len(s) for s in shapes], ({}, {})  # has[側][組] = その組を持つ文の番号
    for j, (side, _) in enumerate(nodes):
        for pair in shapes[j]:
            has[side].setdefault(pair, []).append(j)
    for i, (side, unit) in enumerate(nodes):
        shared = Counter()  # shared[j] = 文 i と、反対の側の文 j に共通する組の数
        for pair in shapes[i]:
            shared.update(has[1 - side].get(pair, ()))
        like = {j: both / min(size[i], size[j]) for j, both in shared.items()}
        top = max(like.values(), default=0)
        best = max((j for j in like if like[j] == top), default=None, key=lambda j: (
            shared[j] / (size[i] + size[j] - shared[j]), -abs(unit[0] - nodes[j][1][0]), -j))
        # 0.4 以上では、言い換えた文が別の組になり、試験の正しい言い換えが候補に出た。0.1〜0.3 は試験の結果が同じで、無関係な文を結びにくい 0.3 にした
        if best is not None and top >= 0.3:
            parent[root(i)] = root(best)
    packed = {}
    for i, node in enumerate(nodes):
        packed.setdefault(root(i), ([], []))[node[0]].append(node[1])
    return list(packed.values())


def numbers(text):
    """数ごとの (値, 単位, 限り)。"""
    found = []
    for m in NUMBER.finditer(text):
        value = m["num"]
        if m["man"] and value.count(".") < 2:
            value = Decimal(value)
            for c in m["man"]:
                value *= SCALE[c]
            value = format(value.normalize(), "f")
        elif "." not in value:
            value = value[0] * (value[0] == "-") + (value.lstrip("-").lstrip("0") or "0")
        limits = [SAME_LIMIT.get(w, w) for w in (m["about"], m["least"], m["tail"]) if w]
        found.append((value, SAME_UNIT.get(m["unit"], m["unit"] or ""), "".join(sorted(set(limits)))))
    return found


def number_changes(before, after):
    """値が同じ物から対にし、単位（両方にある時だけ）と限りの違いも変わりとして返す。"""
    gone, left = [], list(after)
    for value, unit, limit in before:
        same = [x for x in left if x[0] == value]
        best = next((x for x in same if x[1:] == (unit, limit)), None) or next(
            (x for x in same if x[2] == limit and (not x[1] or not unit)), None)
        if best:
            left.remove(best)
        else:
            gone.append((value, unit, limit))
    return gone, left


def counts(text):
    """(否定, 条件, 限定) の数。"""
    text = NOT_NEGATION.sub("＿", text)
    limits = len(LIMIT.findall(text)) + len(ONLY.findall(text))
    return len(NEGATION.findall(ONLY.sub(r"\1", text))), len(IF.findall(text)), limits


def show(items):
    return "・".join("%s%s%s" % (limit, value, unit) for value, unit, limit in items) or "なし"


def find(before_text, after_text):
    """(場所, 種類, 前, 後, 前の文, 後の文) の並び。場所は (0 = 直す前 / 1 = 直した後, 行)。"""
    found = []
    for before, after in groups(*without_same(units(before_text), units(after_text))):
        olds, news = [u[2] for u in before], [u[2] for u in after]
        place = (1, after[0][0]) if after else (0, before[0][0])  # 文ごと消えた時は、直す前の行
        old_text, new_text = (" / ".join(u[1] for u in side) for side in (before, after))
        gone, added = number_changes([n for t in olds for n in numbers(t)], [n for t in news for n in numbers(t)])
        if gone or added:
            found.append((place, "数値", show(gone), show(added), old_text, new_text))
        old, new = (tuple(map(sum, zip((0, 0, 0), *map(counts, side)))) for side in (olds, news))
        for kind, a, b in zip(("否定", "条件", "限定"), old, new):
            if a != b:
                found.append((place, kind, a, b, old_text, new_text))
    return sorted(found, key=lambda f: f[0])


def short(text):
    return "「%s」" % text if text else "（無い）"


def main(argv):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    if len(argv) != 2:
        sys.stderr.write("check_meaning_drift: 引数は <直す前> <直した後> の 2 つ\n")
        return 2
    texts = []
    for name in argv:
        try:
            texts.append(Path(name).read_bytes().decode("utf-8-sig"))
        except (OSError, ValueError) as e:
            sys.stderr.write("check_meaning_drift: %s を読めない（%s）\n" % (Path(name).name, type(e).__name__))
            return 2
    found = find(*texts)
    for (side, line), kind, old, new, old_text, new_text in found:
        print("%s:%d: %s %s → %s %s→%s" % (argv[side].replace("\\", "/"), line, kind, old, new, short(old_text), short(new_text)))
    print("候補 %d 件。候補は合否でない。0 件でも、意味が同じとは限らない" % len(found))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
