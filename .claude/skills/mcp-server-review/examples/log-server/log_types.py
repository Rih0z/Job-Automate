"""ログの種類の宣言と、種類ごとの読み取り関数。種類を足す時に直すのは、このファイルと samples/ だけ。

読み取り関数は、ファイルのパスを受けて 1 件ずつ dict を yield する（全部を貯めない）。キーは次の 8 つ:
    record_no（1 からの、前の件より大きい番号。見本では行の番号）、time_raw（元の文字）、time（datetime か None）、
    level_raw（元の文字）、level（1 致命的〜5 詳細か None）、source、message、attrs（ほかの値の dict）
ログの形の誤りは LogFormatError で知らせる。行の中身は文に入れない。
"""

import json
import math
import re
from datetime import datetime

LINE_LIMIT = 1 << 20  # 1 行のバイト数と、続きの行をつないだ本文の字数の上限

LEVELS = {"fatal": 1, "critical": 1, "error": 2, "warn": 3, "warning": 3, "info": 4, "debug": 5, "trace": 5}

# 秒まで合えば、新しい記録の始まりとみなす。小数は、すぐ後ろが空白か行の終わりの時だけ時刻に含める
TEXT_TIME = re.compile(r"((\d{4})-(\d\d)-(\d\d) (\d\d):(\d\d):(\d\d))(?:\.(\d{1,6})(?= |\Z))?", re.ASCII)
TEXT_FIELDS = re.compile(r"([A-Za-z]+) ([^\s:]+): (.*)\Z", re.DOTALL)


class LogFormatError(ValueError):
    """ログの形の誤り。文はそのまま表示されるので、行の中身を入れない。"""


def lines(path):
    """（行の番号, 改行を除いた行）を 1 行ずつ返す。UTF-8（BOM 付きも可）、改行は LF か CRLF。"""
    with open(path, "rb") as stream:
        number = 0
        while raw := stream.readline(LINE_LIMIT + 5):  # 5 = BOM と CRLF
            number += 1
            if number == 1:
                raw = raw.removeprefix(b"\xef\xbb\xbf")
            if raw.endswith(b"\n"):
                raw = raw[:-1].removesuffix(b"\r")
            if len(raw) > LINE_LIMIT:
                raise LogFormatError(f"{number} 行目: 1 行が {LINE_LIMIT} バイトを超えています")
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                raise LogFormatError(f"{number} 行目: UTF-8 として読めません") from None
            yield number, text


def read_textline(path):
    """「2026-01-02 03:04:05.123 ERROR app: message」の形。時刻で始まらない行は、前の記録の続き。"""
    record, blanks = None, 0
    parts, size = [], 0

    def finished():
        record["message"] = "".join(parts)  # 終わりの空行は parts に入れていない
        return record

    for number, text in lines(path):
        head = TEXT_TIME.match(text)
        if head:
            if record:
                yield finished()
            record = _text_record(number, text, head)
            parts, size, blanks = [record["message"]], len(record["message"]), 0
        elif not text:
            blanks += 1
        elif record is None:
            raise LogFormatError(f"{number} 行目: 時刻で始まっていません。ログの種類が違うかもしれません")
        else:
            part = "\n" * (blanks + 1) + text
            size += len(part)
            if size > LINE_LIMIT:
                raise LogFormatError(f"{number} 行目: 続きの行をつないだ本文が {LINE_LIMIT} 字を超えています")
            parts.append(part)
            blanks = 0
    if record:
        yield finished()


def _text_record(number, text, head):
    fraction = head[8] or ""
    try:
        time = datetime(*(int(head[i]) for i in range(2, 8)), int(fraction.ljust(6, "0")))
    except ValueError:
        raise LogFormatError(f"{number} 行目: 暦に無い日時です") from None
    rest = text[head.end():].removeprefix(" ")
    fields = TEXT_FIELDS.match(rest)
    level, source, message = fields.groups() if fields else (None, None, rest)
    return {"record_no": number, "time_raw": head[0], "time": time, "level_raw": level,
            "level": LEVELS.get(level.lower()) if level else None, "source": source, "message": message, "attrs": {}}


def read_jsonl(path):
    """1 行に 1 つの JSON の object。ts・level・logger・msg のほかは attrs に入れる。"""
    for number, text in lines(path):
        if not text.strip():
            continue
        try:
            data = json.loads(text, object_pairs_hook=_unique, parse_constant=_no_constant, parse_float=_finite)
        except LogFormatError as error:
            raise LogFormatError(f"{number} 行目: {error}") from None
        except (ValueError, RecursionError):
            raise LogFormatError(f"{number} 行目: JSON として読めないか、入れ子が深すぎます") from None
        if not isinstance(data, dict):
            raise LogFormatError(f"{number} 行目: JSON の object ではありません")
        known = {key: data.pop(key, None) for key in ("ts", "level", "logger", "msg")}
        for key, value in known.items():
            if not isinstance(value, str) and (value is not None or key == "msg"):
                raise LogFormatError(f"{number} 行目: {key} が文字列ではありません")
        level = known["level"]
        yield {"record_no": number, "time_raw": known["ts"], "time": _aware(known["ts"], number), "level_raw": level,
               "level": LEVELS.get(level.lower()) if level else None, "source": known["logger"],
               "message": known["msg"], "attrs": data}


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise LogFormatError("同じキーが 2 回あります")
    return data


def _no_constant(name):
    raise LogFormatError(f"{name} は JSON の値ではありません")


def _finite(text):
    value = float(text)
    if not math.isfinite(value):
        raise LogFormatError("数が大きすぎます")
    return value


def _aware(text, number):
    if text is None:
        return None
    try:
        time = datetime.fromisoformat(text)
    except ValueError:
        time = None
    if time is None or time.utcoffset() is None:
        raise LogFormatError(f"{number} 行目: ts が、時差つきの ISO 8601 の日時ではありません")
    return time


# time: "utc" は読み取り関数が時差つきの datetime を返す種類、"local" は時差の無い datetime を返す種類
LOG_TYPES = {
    "textline": {"label": "時刻 重大度 出し元: 本文", "time": "local", "read": read_textline, "sample": "textline.txt"},
    "jsonl": {"label": "1 行 1 件の JSON", "time": "utc", "read": read_jsonl, "sample": "jsonl.txt"},
}
