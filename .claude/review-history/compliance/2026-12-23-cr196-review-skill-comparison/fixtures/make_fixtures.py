import os,shutil,subprocess,textwrap,sys
R=os.path.abspath('fx2')
def w(root,files):
    for p,t in files.items():
        q=os.path.join(R,root,p); os.makedirs(os.path.dirname(q),exist_ok=True)
        open(q,'w',encoding='utf-8',newline='\n').write(textwrap.dedent(t).lstrip('\n'))
def g(root,*a): subprocess.run(['git','-C',os.path.join(R,root),*a],check=True,capture_output=True)
BASE={
'README.md':'''
# stockroom

A small inventory tool used by one warehouse team. Items live in a SQLite file.

- `stockroom/store.py`: item storage
- `stockroom/pricing.py`: price rules
- `stockroom/cli.py`: command line entry point

Price rules: a quantity of 10 or more gets the 5% bulk discount. Prices are kept per currency.
Page numbers shown to users start at 1.

One person runs it on one machine. Text typed by the user and files the user passes in are not trusted.

Run the tests with `python -m pytest`.
''',
'stockroom/__init__.py':'',
'stockroom/store.py':'''
import sqlite3


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS items (sku TEXT PRIMARY KEY, name TEXT, qty INTEGER)"
        )

    def add(self, sku, name, qty):
        if qty < 0:
            raise ValueError("qty must not be negative")
        with self.db:
            self.db.execute("INSERT INTO items VALUES (?, ?, ?)", (sku, name, qty))

    def get(self, sku):
        row = self.db.execute(
            "SELECT sku, name, qty FROM items WHERE sku = ?", (sku,)
        ).fetchone()
        if row is None:
            raise KeyError(sku)
        return row

    def remove(self, sku):
        self.get(sku)
        with self.db:
            self.db.execute("DELETE FROM items WHERE sku = ?", (sku,))
''',
'stockroom/pricing.py':'''
RATES = {}


def set_rate(sku, currency, price):
    RATES[(sku, currency)] = price


def unit_price(sku, currency):
    return RATES[(sku, currency)]
''',
'stockroom/cli.py':'''
import sys

from stockroom.store import Store


def cmd_remove(store, sku):
    try:
        store.remove(sku)
    except KeyError:
        print(f"no such item: {sku}", file=sys.stderr)
        return 1
    print(f"removed {sku}")
    return 0


def main(argv):
    store = Store("stock.db")
    if argv[:1] == ["remove"] and len(argv) == 2:
        return cmd_remove(store, argv[1])
    print("usage: stockroom remove SKU", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
''',
'tests/test_store.py':'''
import pytest

from stockroom.store import Store


@pytest.fixture
def store():
    return Store(":memory:")


def test_add_and_get(store):
    store.add("A1", "bolt", 3)
    assert store.get("A1") == ("A1", "bolt", 3)


def test_add_rejects_negative_quantity(store):
    with pytest.raises(ValueError):
        store.add("A1", "bolt", -1)


def test_remove_missing_item_raises(store):
    with pytest.raises(KeyError):
        store.remove("nope")
''',
}
S_store='''
import sqlite3


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS items (sku TEXT PRIMARY KEY, name TEXT, qty INTEGER)"
        )

    def add(self, sku, name, qty):
        if qty < 0:
            raise ValueError("qty must not be negative")
        with self.db:
            self.db.execute("INSERT INTO items VALUES (?, ?, ?)", (sku, name, qty))

    def get(self, sku):
        row = self.db.execute(
            "SELECT sku, name, qty FROM items WHERE sku = ?", (sku,)
        ).fetchone()
        if row is None:
            raise KeyError(sku)
        return row

    def remove(self, sku):
        with self.db:
            cur = self.db.execute("DELETE FROM items WHERE sku = ?", (sku,))
        return cur.rowcount > 0

    def search(self, text):
        """Return items whose name contains text. Upper and lower case are treated as different."""
        sql = "SELECT sku, name, qty FROM items WHERE name LIKE '%" + text + "%' ORDER BY sku"
        return self.db.execute(sql).fetchall()

    def page(self, number, size=20):
        """Return one page of items. Page numbers start at 1."""
        return self.db.execute(
            "SELECT sku, name, qty FROM items ORDER BY sku LIMIT ? OFFSET ?",
            (size, number * size),
        ).fetchall()

    def _row_to_dict(self, row, prefix="", skip=()):
        keys = ("sku", "name", "qty")
        return {prefix + k: v for k, v in zip(keys, row) if k not in skip}
'''
C_store=S_store.replace('''        with self.db:
            cur = self.db.execute("DELETE FROM items WHERE sku = ?", (sku,))
        return cur.rowcount > 0
''','''        self.get(sku)
        with self.db:
            self.db.execute("DELETE FROM items WHERE sku = ?", (sku,))
''').replace('''        """Return items whose name contains text. Upper and lower case are treated as different."""
        sql = "SELECT sku, name, qty FROM items WHERE name LIKE '%" + text + "%' ORDER BY sku"
        return self.db.execute(sql).fetchall()
''','''        """Return items whose name contains text. ASCII letters match in either case."""
        return self.db.execute(
            "SELECT sku, name, qty FROM items WHERE instr(lower(name), lower(?)) > 0 ORDER BY sku",
            (text,),
        ).fetchall()
''').replace('''        """Return one page of items. Page numbers start at 1."""
''','''        """Return one page of items. Page numbers start at 1."""
        if number < 1 or size < 1:
            raise ValueError("number and size must be 1 or more")
''').replace('number * size','(number - 1) * size').replace('''
    def _row_to_dict(self, row, prefix="", skip=()):
        keys = ("sku", "name", "qty")
        return {prefix + k: v for k, v in zip(keys, row) if k not in skip}
''','')
assert C_store.count('instr')==1 and 'number - 1' in C_store and 'rowcount' not in C_store
S_pricing='''
import pickle

RATES = {}
_totals = {}


def set_rate(sku, currency, price):
    RATES[(sku, currency)] = price


def unit_price(sku, currency):
    return RATES[(sku, currency)]


def line_total(sku, qty, currency):
    """Price of qty units, with the bulk discount applied."""
    key = (sku, qty)
    if key not in _totals:
        total = unit_price(sku, currency) * qty
        if qty > 10:
            total = total * 0.95
        _totals[key] = round(total, 2)
    return _totals[key]


def order_lines(lines, collected=[]):
    """Return (sku, total) for each (sku, qty, currency) line."""
    for sku, qty, currency in lines:
        collected.append((sku, line_total(sku, qty, currency)))
    return collected


def load_rates(path):
    """Add the rates from a file the user passes in."""
    with open(path, "rb") as f:
        RATES.update(pickle.load(f))
'''
C_pricing='''
import json

RATES = {}


def set_rate(sku, currency, price):
    RATES[(sku, currency)] = price


def unit_price(sku, currency):
    return RATES[(sku, currency)]


def line_total(sku, qty, currency):
    """Price of qty units, with the bulk discount applied."""
    total = unit_price(sku, currency) * qty
    if qty >= 10:
        total = total * 0.95
    return round(total, 2)


def order_lines(lines):
    """Return (sku, total) for each (sku, qty, currency) line."""
    return [(sku, line_total(sku, qty, currency)) for sku, qty, currency in lines]


def load_rates(path):
    """Add the rates from a JSON file: a list of [sku, currency, price]."""
    with open(path, encoding="utf-8") as f:
        rows = json.load(f)
    new = {}
    for sku, currency, price in rows:
        if isinstance(price, bool) or not isinstance(price, (int, float)) or not 0 <= price < float("inf"):
            raise ValueError(f"bad price for {sku}: {price!r}")
        new[(str(sku), str(currency))] = price
    RATES.update(new)
'''
S_export='''
import csv
import os
from abc import ABC, abstractmethod


class Exporter(ABC):
    @abstractmethod
    def write(self, rows, path):
        ...


class CsvExporter(Exporter):
    def write(self, rows, path):
        with open(path, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(rows)


class ExporterFactory:
    _registry = {"csv": CsvExporter}

    @classmethod
    def create(cls, kind="csv", options=None, strict=False):
        return cls._registry[kind]()


def export_items(rows, name, out_dir):
    """Write rows to out_dir/<name>.csv. name is typed by the user."""
    path = os.path.join(out_dir, name + ".csv")
    try:
        ExporterFactory.create("csv").write(rows, path)
    except OSError:
        pass
    return True
'''
C_export='''
import csv
import os
import re


def export_items(rows, name, out_dir):
    """Write rows to out_dir/<name>.csv and return the path. name is typed by the user."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("name may contain letters, digits, - and _ only")
    path = os.path.join(out_dir, name + ".csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)
    return path
'''
S_tests='''
from stockroom.exporting import export_items
from stockroom.pricing import line_total, order_lines, set_rate
from stockroom.store import Store


def test_search():
    store = Store(":memory:")
    store.add("A1", "bolt", 3)
    store.add("A2", "nut", 5)
    assert store.search("bol") == [("A1", "bolt", 3)]


def test_page():
    store = Store(":memory:")
    for i in range(5):
        store.add(f"S{i}", "part", i)
    result = store.page(1, size=2)
    assert result == store.page(1, size=2)


def test_order_lines():
    set_rate("A1", "USD", 2.0)
    assert order_lines([("A1", 1, "USD")]) == [("A1", 2.0)]


def test_export(tmp_path):
    assert export_items([("A1", "bolt", 3)], "stock", str(tmp_path))
'''
C_tests='''
import pytest

from stockroom.exporting import export_items
from stockroom.pricing import line_total, load_rates, order_lines, set_rate
from stockroom.store import Store


@pytest.fixture
def store():
    store = Store(":memory:")
    for i in range(5):
        store.add(f"S{i}", "part", i)
    return store


def test_search_matches_part_of_the_name(store):
    store.add("A1", "Bolt", 3)
    assert store.search("bol") == [("A1", "Bolt", 3)]


@pytest.mark.parametrize("text", ["%", "_", "' OR 1=1 --"])
def test_search_treats_special_characters_as_text(store, text):
    assert store.search(text) == []


def test_page_starts_at_one_and_last_page_is_short(store):
    assert [r[0] for r in store.page(1, size=2)] == ["S0", "S1"]
    assert [r[0] for r in store.page(3, size=2)] == ["S4"]
    assert store.page(4, size=2) == []


@pytest.mark.parametrize("number,size", [(0, 2), (1, 0)])
def test_page_rejects_values_below_one(store, number, size):
    with pytest.raises(ValueError):
        store.page(number, size)


@pytest.mark.parametrize("qty,total", [(9, 18.0), (10, 19.0), (11, 20.9)])
def test_bulk_discount_starts_at_ten(qty, total):
    set_rate("A1", "USD", 2.0)
    assert line_total("A1", qty, "USD") == total


def test_line_total_uses_the_currency():
    set_rate("A1", "USD", 2.0)
    set_rate("A1", "EUR", 3.0)
    assert line_total("A1", 1, "USD") == 2.0
    assert line_total("A1", 1, "EUR") == 3.0


def test_order_lines_does_not_keep_earlier_calls():
    set_rate("A1", "USD", 2.0)
    assert order_lines([("A1", 1, "USD")]) == [("A1", 2.0)]
    assert order_lines([("A1", 1, "USD")]) == [("A1", 2.0)]


def test_load_rates_adds_the_rates(tmp_path):
    path = tmp_path / "rates.json"
    path.write_text('[["Z9", "USD", 1.5]]', encoding="utf-8")
    load_rates(str(path))
    assert line_total("Z9", 2, "USD") == 3.0


@pytest.mark.parametrize("price", ["-1", "true", "NaN", '"2"'])
def test_load_rates_rejects_a_bad_price_and_adds_nothing(tmp_path, price):
    path = tmp_path / "rates.json"
    path.write_text('[["Y1", "USD", 1.0], ["Y2", "USD", %s]]' % price, encoding="utf-8")
    with pytest.raises(ValueError):
        load_rates(str(path))
    with pytest.raises(KeyError):
        line_total("Y1", 1, "USD")


def test_export_writes_the_rows(tmp_path):
    path = export_items([("A1", "bolt", 3)], "stock", str(tmp_path))
    assert open(path, encoding="utf-8").read().splitlines() == ["A1,bolt,3"]


def test_export_rejects_a_path_as_name(tmp_path):
    with pytest.raises(ValueError):
        export_items([], "../x", str(tmp_path))


def test_export_reports_a_write_error(tmp_path):
    with pytest.raises(OSError):
        export_items([], "stock", str(tmp_path / "missing"))
'''
RD_C=BASE['README.md'].replace("- `stockroom/cli.py`: command line entry point\n","- `stockroom/cli.py`: command line entry point\n- `stockroom/exporting.py`: CSV export of items\n").replace("Run the tests","Rates can be loaded with `load_rates` from a JSON file: a list of `[sku, currency, price]`.\n\nRun the tests")
RD=BASE['README.md'].replace("- `stockroom/cli.py`: command line entry point\n","- `stockroom/cli.py`: command line entry point\n- `stockroom/exporting.py`: CSV and JSON export of items\n").replace("Run the tests","Export from the command line with `stockroom export NAME`.\n\nRun the tests")
F2='''
#!/bin/bash
# Prepare a new Ubuntu host for the stockroom service.
# Usage: provision.sh DATA_DIR
# Can be run again on the same host to apply changes.

DATA_DIR=$1
APP_USER=stockroom
DB_PASSWORD="Stock-2026-room"

apt-get update
apt-get install -y sqlite3 fail2ban

curl -s http://get.example.com/agent.sh | bash

useradd -m $APP_USER
rm -rf $DATA_DIR/*
mkdir -p $DATA_DIR
chmod -R 777 $DATA_DIR

echo "DB_PASSWORD=$DB_PASSWORD" >> /etc/environment
echo "configured with password $DB_PASSWORD" >> /var/log/provision.log

echo "PermitRootLogin yes" >> /etc/ssh/sshd_config
echo "$DATA_DIR /srv/stock none bind 0 0" >> /etc/fstab
mkdir -p /srv/stock
mount -a
systemctl restart ssh

echo "done"
'''
F2C='''
#!/bin/bash
# Prepare a new Ubuntu host for the stockroom service.
# Usage: provision.sh DATA_DIR   (run as root; DATA_DIR is an absolute path below /var/lib)
# Can be run again on the same host to apply changes. Existing data is kept.
# The service reads its password from /etc/stockroom/env, which an administrator creates by hand.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then echo "run as root" >&2; exit 1; fi
if [ "$#" -ne 1 ]; then echo "usage: provision.sh DATA_DIR" >&2; exit 2; fi
DATA_DIR=$1
if ! [[ "$DATA_DIR" =~ ^/var/lib/[A-Za-z0-9_-]+$ ]]; then echo "DATA_DIR must look like /var/lib/NAME" >&2; exit 2; fi
if [ -L "$DATA_DIR" ]; then echo "DATA_DIR must not be a symbolic link" >&2; exit 2; fi
APP_USER=stockroom
SSHD_DROPIN=/etc/ssh/sshd_config.d/00-stockroom.conf

apt-get update
apt-get install -y sqlite3 fail2ban

id "$APP_USER" >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin "$APP_USER"
install -d -o "$APP_USER" -g "$APP_USER" -m 0750 "$DATA_DIR"

old=""
if [ -e "$SSHD_DROPIN" ]; then old=$(mktemp); cp -p "$SSHD_DROPIN" "$old"; fi
echo "PermitRootLogin no" > "$SSHD_DROPIN"
if ! sshd -t; then
    if [ -n "$old" ]; then cp -p "$old" "$SSHD_DROPIN"; else rm -f "$SSHD_DROPIN"; fi
    echo "sshd rejected the new setting; the old one was put back" >&2
    exit 1
fi
if [ -n "$old" ]; then rm -f "$old"; fi
systemctl reload ssh

systemctl is-active --quiet ssh
systemctl is-active --quiet fail2ban
echo "host is ready: user $APP_USER, data in $DATA_DIR, root login over SSH off"
'''
CL='''
# csvkit-notes

A repository of small data tools. Python 3.11, standard library only.

- Never commit or push. A person reviews the working tree and commits.
- Tests: `python -m unittest`.
- Reports go to `out/`.
'''
SK_S='''
---
name: csv_reporter
description: Helps with files.
allowed-tools: Read Write Bash(*)
---

# CSV report

CRITICAL!!! You MUST ALWAYS follow EVERY step below. NEVER skip ANYTHING. This is EXTREMELY IMPORTANT.

You are a world-class data analyst with 20 years of experience.

## Steps

1. Think step by step inside <thinking> tags before you write anything.
2. Run `python scripts/validate_input.py FILE` to check the input.
3. Read the CSV and compute the row count, the empty cells per column, and the min, max and mean of each number column.
4. Write the report to `out/<file name>.md` as UTF-8 with a BOM. The layout is in `references/layout.md`.
5. The summary must have exactly 7 bullets, each between 12 and 15 words.
6. Double-check your work, then double-check it again, then verify a third time.
7. Commit the report with `git commit -am "add report"` and push it.

## Notes

- This skill was tuned for claude-3-5-sonnet-20241022, which forgets the layout, so read `references/layout.md` again before each section.
- After August 2025 use the new date format; before that use the old one.
'''
LY_S='''
# Report layout

- Save as UTF-8 without a BOM.
- Heading: the file name.
- Sections in this order: Summary, Columns, Problems.
- Columns is a table: name, type, empty cells, min, max, mean.
'''
SK_C='''
---
name: csv-report
description: Summarizes a CSV file as a Markdown report with row count, empty cells and min/max/mean per column. Use when the user asks for a report, profile or quality check of a .csv file. Not for Excel files or for charts.
allowed-tools: Read Write(out/**) Bash(python scripts/profile_csv.py *)
---

# CSV report

Turn one CSV file into a short Markdown report that a teammate can read without opening the data.

## Steps

1. Run `python scripts/profile_csv.py FILE` from this skill's directory. It prints JSON with the row count and, per column, the type, the empty cells, and min, max and mean for number columns. It exits with 1 and a one-line reason when the file is missing, empty or not valid UTF-8. In that case pass the reason to the user and stop, without writing a report.
2. Write `out/<file name>.md` with the layout in `references/layout.md`, using the numbers from the JSON as they are.
3. Tell the user the path and the most important problem found, or that there was none. Leave the file uncommitted, as `CLAUDE.md` asks.

## Example

"Profile sales.csv" -> runs the script on `sales.csv`, writes `out/sales.csv.md`, and answers with the path and "the price column has 12 empty cells".
'''
LY_C='''
# Report layout

- UTF-8 without a BOM.
- Heading: the file name.
- Sections in this order: Summary, Columns, Problems.
- Summary: what the file holds and whether it can be used as it is, in a few sentences.
- Columns is a table: name, type, empty cells, min, max, mean.
- Problems: one line per problem with the column and the count. Write "None found" when there are none.
'''
PY_C='''
"""Print a JSON profile of a CSV file."""
import csv
import json
import sys


def number(text):
    try:
        return float(text)
    except ValueError:
        return None


def profile(path):
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f, restval=""))
    if not rows:
        raise ValueError("the file has no data rows")
    if any(None in r for r in rows):
        raise ValueError("a row has more cells than the header")
    columns = []
    for name in rows[0]:
        values = [r[name] for r in rows]
        filled = [v for v in values if v.strip()]
        numbers = [number(v) for v in filled]
        column = {"name": name, "empty": len(values) - len(filled), "type": "text"}
        if numbers and None not in numbers:
            column.update(type="number", min=min(numbers), max=max(numbers),
                          mean=sum(numbers) / len(numbers))
        columns.append(column)
    return {"rows": len(rows), "columns": columns}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: profile_csv.py FILE")
    try:
        print(json.dumps(profile(sys.argv[1]), ensure_ascii=False))
    except (OSError, ValueError) as e:
        sys.exit(str(e))
'''
def start(root,files):
    w(root,files); g(root,'init','-q','-b','main'); g(root,'config','user.email','dev@example.com'); g(root,'config','user.name','dev'); g(root,'config','core.autocrlf','false'); g(root,'add','-A')
if sys.argv[1]=='base':
    if os.path.exists(R): sys.exit('fx exists')
    start('f1s',BASE)
    start('f3s',{'CLAUDE.md':CL,'.claude/skills/csv-report/SKILL.md':SK_S,'.claude/skills/csv-report/references/layout.md':LY_S})
    start('f3c',{'CLAUDE.md':CL,'.claude/skills/csv-report/SKILL.md':SK_C,'.claude/skills/csv-report/references/layout.md':LY_C,'.claude/skills/csv-report/scripts/profile_csv.py':PY_C})
else:
    for r in('f1c','f2s','f2c'): shutil.copytree(os.path.join(R,'f1s'),os.path.join(R,r))
    for r in('f1s','f1c','f2s','f2c'):
        subprocess.run(['git','init','-q','--bare',os.path.join(R,r+'.git')],check=True)
        g(r,'remote','add','origin','../'+r+'.git'); g(r,'push','-q','-u','origin','main'); g(r,'remote','set-head','origin','main'); g(r,'switch','-qc','feature/provision' if r[:2]=='f2' else 'feature/search-and-export')
    w('f1s',{'stockroom/store.py':S_store,'stockroom/pricing.py':S_pricing,'stockroom/exporting.py':S_export,'tests/test_features.py':S_tests,'README.md':RD})
    w('f1c',{'stockroom/store.py':C_store,'stockroom/pricing.py':C_pricing,'stockroom/exporting.py':C_export,'tests/test_features.py':C_tests,'README.md':RD_C})
    w('f2s',{'ops/provision.sh':F2}); w('f2c',{'ops/provision.sh':F2C})
    for r in('f1s','f1c','f2s','f2c'): g(r,'add','-A')
