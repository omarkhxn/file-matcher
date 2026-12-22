"""Opens the files data analysts get sent most: Excel (.xlsx, .xls), CSV, tab separated text and JSON. It also holds the
rules all three tools share for what counts as a number, a date, a total row and the same spelling.

Values come out exactly as they were typed. A title or blank lines above the headings are skipped, and the row numbers
in df.attrs["first_row"] still match what you see when you open the file.
"""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime

import pandas as pd

TYPES = ["xlsx", "xls", "xlsm", "csv", "tsv", "txt", "json"]


def is_excel(name: str) -> bool:
    return name.lower().endswith((".xlsx", ".xlsm", ".xls"))


def sheet_names(data: bytes, name: str) -> list[str]:
    return pd.ExcelFile(io.BytesIO(data)).sheet_names if is_excel(name) else []


def _text(data: bytes) -> str:
    order = ("utf-16",) if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252")
    for enc in order:
        try:
            text = data.decode(enc)
        except UnicodeDecodeError:
            continue
        if "\x00" not in text:
            return text
    raise ValueError("I can't read this file. It needs to be Excel, CSV, text or JSON.")


def _empty(v) -> bool:
    return v is None or v is pd.NaT or (isinstance(v, float) and v != v) or (isinstance(v, str) and not v.strip())


def read(data: bytes, name: str, sheet: str | None = None) -> pd.DataFrame:
    if not data.strip():
        raise ValueError("This file is empty.")
    if is_excel(name):
        grid = pd.read_excel(io.BytesIO(data), sheet_name=sheet or 0, dtype=object, header=None, keep_default_na=False).values.tolist()
        if not name.lower().endswith(".xls"):
            _unmerge(data, sheet, grid)
    elif name.lower().endswith(".json"):
        return _json(_text(data))
    else:
        text = _text(data).replace("\r\n", "\n").replace("\r", "\n")
        lines = [x for x in text.splitlines()[:20] if x.strip()]
        if not lines:
            raise ValueError("This file is empty.")
        # the separator is the one that splits the most lines into the same number of parts
        sep = max(",;\t|", key=lambda s: sum(x.count(s) > 0 for x in lines) * 100 + min(max(x.count(s) for x in lines), 99))
        grid = list(csv.reader(io.StringIO(text), delimiter=sep))
    if not any(not _empty(v) for r in grid for v in r):
        raise ValueError("This sheet is empty.")
    sizes = [len(r) for r in grid]
    width = max(sizes)
    grid = [list(r) + [""] * (width - len(r)) for r in grid]
    head = _heading_row(grid)
    bare = _no_headings(grid, head)
    if bare:                                               # the first line is already data: keep it, and number the columns
        grid.insert(head, [f"Column {i + 1}" for i in range(width)])
        sizes.insert(head, width)
    df = pd.DataFrame(grid[head + 1:], columns=["" if _empty(h) else h for h in grid[head]], dtype=object)
    df.attrs["first_row"] = head + (1 if bare else 2)
    df.attrs["no_headings"] = bare
    if is_excel(name) and not name.lower().endswith(".xls"):
        df.attrs["cell_signs"] = _cell_signs(data, sheet, df.attrs["first_row"])
    # 1,200 typed without quotes in a CSV splits into two cells and pushes the row past the headings. A spare comma at
    # the end of every single row is only untidy, so that is let through.
    if not is_excel(name):
        body = [i for i in range(head + 1, len(grid)) if any(not _empty(v) for v in grid[i])]
        wide = [i for i in body if sizes[i] > sizes[head]]
        spare = len(wide) == len(body) and all(_empty(v) for i in wide for v in grid[i][sizes[head]:])
        if wide and not spare:
            rows = ", ".join(str(i + (0 if bare else 1)) for i in wide[:5]) + (" and more" if len(wide) > 5 else "")
            raise ValueError(f"Row {rows} has more columns than the headings. This often means a number like 1,200 has a comma in it without "
                             "quotes. Save the file as Excel, or fix that row, and try again.")
    return df


NO_HEADINGS = "This file has no headings, so its first line was kept as data and the columns were numbered."


def _no_headings(grid: list[list], head: int) -> bool:
    """True when the "headings" are really the first line of data: a number or a date sits where a name should be."""
    row, below = grid[head], [r for r in grid[head + 1:head + 40] if any(not _empty(v) for v in r)]
    if not below:
        return False
    hits = []
    for c, h in enumerate(row):
        if _empty(h):
            continue
        n = number(h)[0]
        if n is not None and not (float(n).is_integer() and 1900 <= n <= 2100):
            hits.append(("n", sum(number(r[c])[0] is not None for r in below if not _empty(r[c])), sum(not _empty(r[c]) for r in below)))
        elif n is None and read_dates([h]).values[0] is not None:
            hits.append(("d", sum(x is not None for x in read_dates([r[c] for r in below if not _empty(r[c])]).values), sum(not _empty(r[c]) for r in below)))
    if sum(k == "d" for k, _, _ in hits) > 1 and not any(k == "n" for k, _, _ in hits):
        return False                                       # a column for each date
    return any(like and like >= .6 * total for _, like, total in hits)


def _cell_signs(data: bytes, sheet: str | None, first_row: int) -> dict[int, set]:
    """Excel can show 5 as $5.00 through the cell's format. The currency is only there, not in the value."""
    import openpyxl
    book = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    ws = book[sheet] if sheet else book.worksheets[0]
    out: dict[int, set] = {}
    if not hasattr(ws, "iter_rows"):
        return out
    for row in ws.iter_rows(min_row=first_row, max_row=first_row + 2000):
        for c in row:
            if isinstance(c.value, (int, float)) and not isinstance(c.value, bool):
                m = re.search(r"[£€]|\$(?!-)|\[\$([^\]-]+)", c.number_format or "")
                if "%" in (c.number_format or ""):
                    out.setdefault(c.column - 1, set()).add("%")
                elif m:
                    out.setdefault(c.column - 1, set()).add(HEAD_SIGNS.get((m[1] or m[0]).strip().lower(), (m[1] or m[0]).strip()))
    return out


def _unmerge(data: bytes, sheet: str | None, grid: list[list]) -> None:
    """A cell merged down three rows belongs to all three, but the file only stores it in the first."""
    import openpyxl
    book = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    ws = book[sheet] if sheet else book.worksheets[0]
    if not hasattr(ws, "merged_cells"):
        return
    for m in ws.merged_cells.ranges:
        if m.max_row > m.min_row and m.min_row <= len(grid) and m.min_col <= len(grid[0]):
            for i in range(m.min_row, min(m.max_row, len(grid))):
                top = grid[m.min_row - 1][m.min_col - 1]
                heads = [r[m.min_col - 1] for r in grid[:m.min_row - 1] if isinstance(r[m.min_col - 1], str) and r[m.min_col - 1].strip()]
                # a name or an order number belongs to every row it covers. An amount does not: it would be added up again and again
                if _empty(grid[i][m.min_col - 1]) and (number(top)[0] is None or any(ID_NAME.search(h) for h in heads[-1:])):
                    grid[i][m.min_col - 1] = top


def _heading_row(grid: list[list]) -> int:
    """Skips report titles ("Sales report", "Period: March 2026") that sit above the real headings."""
    used = [sum(not _empty(v) for v in r) for r in grid]
    top = next(i for i, n in enumerate(used) if n)
    words = lambda i: all(isinstance(v, str) and number(v)[0] is None for v in grid[i] if not _empty(v))      # noqa: E731
    for i in range(top, min(15, len(grid))):              # a short block, a blank line, then a longer table
        if used[i] == 0:
            low = next((j for j in range(i, len(grid)) if used[j]), None)
            below = [used[j] for j in range(low, len(grid)) if used[j]] if low is not None else []
            if low is not None and i - top <= 8 and len(below) > i - top and used[low] >= max(used[top:i]) and used[low] > 1 and words(low) \
                    and not (used[top] == used[low] and i - top > 1 and not all(isinstance(v, str) for v in grid[low] if not _empty(v))) and _new_table(grid, used, top, i, low):
                return _heading_row([[None]] * low + grid[low:]) if low > top else low
            break
    after = sorted(n for n in used[top + 1:] if n)
    if after:
        usual = after[len(after) // 2]
        for i in range(top, min(top + 10, len(grid) - 1)):
            if used[i] and used[i] >= .75 * usual and (used[i] > 1 or usual <= 1):
                return i
    return top


def _new_table(grid, used, top, i, low) -> bool:
    """True when the lines above the blank are notes ("Account Name:", "Business") and not the start of the same table."""
    above = [j for j in range(top, i) if used[j]]
    wider = used[low] > max(used[j] for j in above)
    notes = all(str(next(v for v in grid[j] if not _empty(v))).strip().endswith(":") for j in above)
    return wider or notes or len(above) == 1 and used[top] == 1


def _json(text: str) -> pd.DataFrame:
    try:
        d = json.loads(text)
    except json.JSONDecodeError:
        try:                                               # one record on each line
            d = [json.loads(x) for x in text.splitlines() if x.strip()]
        except json.JSONDecodeError:
            raise ValueError("This JSON file has a mistake in it, so I can't read it.") from None
    if isinstance(d, dict):                                # {"orders": [...]}: use the longest list inside
        lists = [v for v in d.values() if isinstance(v, list) and v and isinstance(v[0], dict)]
        d = max(lists, key=len) if lists else [d]
    if not isinstance(d, list) or not d or not all(isinstance(x, dict) for x in d):
        raise ValueError("This JSON file isn't a list of records, so there is no table to show.")
    df = pd.json_normalize(d).astype(object)
    for c in df.columns:
        df[c] = [json.dumps(v) if isinstance(v, (list, dict)) else "" if _empty(v) else v for v in df[c]]
    df.attrs["first_row"] = 1
    return df


def split_names(df: pd.DataFrame) -> pd.DataFrame:
    """InvoiceNumber and order_id, as other programs write them, become Invoice Number and order id."""
    out = df.copy()
    out.columns = [re.sub(r"(?<=[a-z]{3})(?=[A-Z][a-z])|(?<=\w)_(?=\w)", " ", h) if isinstance(h, str) else h for h in df.columns]
    out.attrs = dict(df.attrs)
    return out


def tidy_headings(df: pd.DataFrame) -> pd.DataFrame:
    """No blank headings and no two the same."""
    heads: list[str] = []
    for i, h in enumerate(df.columns):
        base = " ".join(str(h).split()) or f"Column {i + 1}"
        name, n = base, 2
        while name in heads:
            name, n = f"{base} ({n})", n + 1
        heads.append(name)
    out = df.copy()
    out.columns = heads
    out.attrs = dict(df.attrs)
    return out


# ---------------------------------------------------------------- numbers

BLANKS = {"", "n/a", "na", "null", "nan", "-", "--", "?", "#n/a"}       # "None" is left alone: it can be a real answer
HEAD_SIGNS = {"£": "£", "gbp": "£", "$": "$", "usd": "$", "€": "€", "eur": "€", "aud": "AUD ", "cad": "CAD ", "inr": "INR ", "pkr": "PKR ", "aed": "AED ", "chf": "CHF ", "jpy": "JPY "}


def currency_column(df: pd.DataFrame) -> str | None:
    """A column that only says GBP, USD, EUR beside each amount."""
    for c in df.columns:
        have = {str(v).strip().lower() for v in df[c] if not _empty(v)}
        if have and have <= set(HEAD_SIGNS):
            return c
    return None


def main_table(df: pd.DataFrame) -> pd.DataFrame:
    """A small summary often sits beside the real table, with an empty column between. Only the long one is the data."""
    blank = [_empty(h) and all(_empty(v) for v in df.iloc[:, i]) for i, h in enumerate(df.columns)]
    blocks: list[list[int]] = []
    for i, b in enumerate(blank):
        if not b:
            blocks[-1].append(i) if blocks and i and not blank[i - 1] else blocks.append([i])
    size = [sum(any(not _empty(v) for v in r) for r in df.iloc[:, b].values.tolist()) for b in blocks]
    if len(blocks) < 2 or sorted(size)[-2] >= .6 * max(size):
        return df
    best = blocks[size.index(max(size))]
    out = df.iloc[:, best].copy()
    out.attrs = {**df.attrs, "beside": True, "cell_signs": {best.index(i): s for i, s in df.attrs.get("cell_signs", {}).items() if i in best}}
    return out


BESIDE = "There is a second, smaller table beside the main one. Only the main one is used."


def head_sign(name: str) -> str:
    """The currency a heading names: "Revenue (USD)" is in dollars."""
    found = {HEAD_SIGNS[x.lower()] for x in re.findall(r"[£$€]|\b(?:GBP|USD|EUR|AUD|CAD|INR|PKR|AED|CHF|JPY)\b", str(name), re.I)}
    return found.pop() if len(found) == 1 else ""


SIGNS = {"£": "£", "$": "$", "€": "€", "gbp": "£", "usd": "$", "eur": "€"}
CODES = re.compile(r"\b(phone|mobile|tel|telephone|card (no|num|number)|sort ?code|code|postcode|ref|reference|section|version|clause|account|iban)\b", re.I)
MONEYISH = re.compile(r"sale|total|amount|balance|paid|fee|taking|value|cost|price|spend|income|revenue|charge|£|\$|€", re.I)
ID_NAME = re.compile(r"\b(invoice|order|booking|receipt|transaction|ticket|job|case|customer|client|patient|member|account|employee|staff|delivery|appointment|basket|ref|reference|id|"
                     r"no|number|sku|code)\b(?!.*(value|total|amount|count|size|date|quantity|qty|per|price|cost|pay|paid|balance|fee|charge|rent|wage|salary|sales|spend|budget|hours|deposit|£))", re.I)


def code_name(name: str) -> bool:
    """"Phone" and "Card number" hold codes. "Card sales" and "Account balance" hold money."""
    return bool(CODES.search(str(name))) and not MONEYISH.search(str(name))


def is_id(name: str, values) -> bool:
    """Invoice 1001, 1002, 1003 are names for things, not amounts. "Bookings: 120, 90" (more than one) is a count."""
    v = [number(x)[0] for x in values if not _empty(x)]
    if re.match(r"(number|no\.?|count) of\b", str(name).strip(), re.I):          # "Number of orders" is a count
        return False
    if not ID_NAME.search(str(name)) or not v or any(n is None or not float(n).is_integer() or n < 0 for n in v):
        return False
    if any(isinstance(x, str) and re.search(r"[£$€,.]", x) for x in values):
        return False
    if re.search(r"\b(no|number|id|ref|reference)\b\.?$|#$", str(name).strip(), re.I):
        return True                                        # Order no 1, 1, 1, 2, 2: small, but still a name
    if re.fullmatch(r"(order|invoice|booking|receipt|transaction|ticket|job|case|basket|ref|reference|id)", str(name).strip(), re.I) and all(b - a in (0, 1) for a, b in zip(v, v[1:])):
        return True
    return len(set(v)) >= .5 * len(v) or min(v) >= 100


def number(v) -> tuple[float | int | None, str]:
    """"£1,200.50" -> (1200.5, "£"). "(40)" -> (-40, ""). (None, "") when it is not clearly a number."""
    if isinstance(v, bool) or v is None:
        return None, ""
    if isinstance(v, (int, float)):
        return (None, "") if v != v else (v, "")
    m = re.fullmatch(r"(\()?([-+]?)\s*(£|\$|€|GBP|USD|EUR)?\s*([-+]?)(\d+|\d{1,3}(?:,\d{3})+)?(\.\d+)?\s*(£|€|GBP|USD|EUR)?(\))?", str(v).strip(), re.I)
    if not m or not (m[5] or m[6]) or bool(m[1]) != bool(m[8]) or (m[2] and m[4]) or (m[3] and m[7]):
        return None, ""
    n = float((m[5] or "0").replace(",", "") + (m[6] or ""))
    if m[1] or "-" in (m[2] + m[4]):
        n = -n
    return (int(n) if not m[6] and abs(n) < 2 ** 53 else n), SIGNS.get((m[3] or m[7] or "").lower(), "")


def looks_like_code(name: str, values) -> bool:
    """Phone, card and account numbers are made of digits but are not amounts: 0207..., 00123, 16-digit cards."""
    if any(isinstance(v, str) and re.search(r"[£$€]", v) for v in values):
        return False                                       # a takings column called "Card" is money, not card numbers
    if code_name(name):
        return True
    t = [re.sub(r"[\s-]", "", v) for v in values if isinstance(v, str) and re.fullmatch(r"\+?[\d\s-]+", v.strip())]
    if any(re.fullmatch(r"0\d+", x) or len(x) >= 11 for x in t):
        return True
    seen: dict[float, set] = {}                              # plot 1.1 and plot 1.10 are two plots, not one number
    for v in values:
        if isinstance(v, str) and re.fullmatch(r"\d+\.\d+", v.strip()):
            seen.setdefault(float(v), set()).add(v.strip())
    return any(len(x) > 1 and not all(re.fullmatch(r"\d+\.\d{2}|\d+\.0", y) for y in x) for x in seen.values()) and \
        not re.search(r"price|cost|amount|total|value|paid|fee|sales|revenue|£", str(name), re.I)


# ---------------------------------------------------------------- dates

@dataclass
class Dates:
    values: list                                   # a datetime, or None when it is not a real date
    day_first: bool = True
    unclear: list[int] = field(default_factory=list)      # places where day and month could be swapped
    both: bool = False                             # some are clearly day/month and some clearly month/day
    guessed_century: list[int] = field(default_factory=list)


NAMES = {m[:3]: i for i, m in enumerate("january february march april may june july august september october november december".split(), 1)}
_NUM = re.compile(r"(\d{1,2})([-/.])(\d{1,2})\2(\d{4}|\d{2})")
_ISO = re.compile(r"(\d{4})([-/.])(\d{1,2})\2(\d{1,2})")
_TIME = re.compile(r"[T\s,]+(\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*(am|pm)?\s*(Z|UTC|GMT|[-+]\d{2}:?\d{2})?$", re.I)


def read_dates(values, name: str = "") -> Dates:
    """Reads a whole column at once, because one 25/12 settles which way round 02/03 is."""
    vals = list(values)
    split = []
    for v in vals:
        if isinstance(v, str):
            t = v.strip()
            m = _TIME.search(t)
            h = mi = sec = 0
            if m:
                h, mi, sec = int(m[1]), int(m[2]), int(m[3] or 0)
                if m[4]:
                    h = h % 12 + (12 if m[4].lower() == "pm" else 0)
                t = t[:m.start()]
            split.append((t.strip(), (h, mi, sec)))
        else:
            split.append(None)
    pairs = [(i, int(m[1]), int(m[3])) for i, x in enumerate(split) if x and (m := _NUM.fullmatch(x[0]))]
    day, month = any(a > 12 >= b for _, a, b in pairs), any(b > 12 >= a for _, a, b in pairs)
    out = Dates([], day_first=not (month and not day), both=day and month)
    if out.both or (pairs and not day and not month):
        out.unclear = [i for i, a, b in pairs if a <= 12 and b <= 12 and a != b]
    if code_name(name):
        return Dates([None] * len(vals))
    for i, (v, x) in enumerate(zip(vals, split)):
        if isinstance(v, pd.Timestamp):
            out.values.append(None if v is pd.NaT else v.tz_localize(None).to_pydatetime() if v.tz else v.to_pydatetime())
            continue
        if isinstance(v, datetime):
            out.values.append(v)
            continue
        if isinstance(v, date):
            out.values.append(datetime(v.year, v.month, v.day))
            continue
        got = None
        if x:
            t, clock = x
            if m := _ISO.fullmatch(t):
                y, mo, d = int(m[1]), int(m[3]), int(m[4])
            elif m := _NUM.fullmatch(t):
                a, b, y = int(m[1]), int(m[3]), int(m[4])
                d, mo = (a, b) if out.day_first else (b, a)
                if out.both and mo > 12:
                    d, mo = mo, d
                y, short = _century(y, m[4])
                if short:
                    out.guessed_century.append(i)
            elif m := re.fullmatch(r"(?:[A-Za-z]{3,9},?\s+)?(\d{1,2})(?:st|nd|rd|th)?[\s-]+([A-Za-z]{3,9})\.?,?[\s-]+(\d{4}|\d{2})", t):
                d, mo = int(m[1]), NAMES.get(m[2][:3].lower(), 0)
                y, short = _century(int(m[3]), m[3])
                if short:
                    out.guessed_century.append(i)
            elif m := re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", t):
                d, mo, y = int(m[2]), NAMES.get(m[1][:3].lower(), 0), int(m[3])
            else:
                out.values.append(None)
                continue
            try:
                got = datetime(y, mo, d, *clock)
            except ValueError:
                got = None
            if got and not 1700 <= got.year <= 2200:
                got = None
        out.values.append(got)
    out.guessed_century = [i for i in out.guessed_century if out.values[i]]
    return out


def _century(y: int, typed: str) -> tuple[int, bool]:
    """85 is 1985 and 26 is 2026: more than 10 years ahead must mean the last century. True = it was moved back."""
    if len(typed) == 4:
        return y, False
    ahead = 2000 + y > date.today().year + 10
    return (1900 if ahead else 2000) + y, ahead


# ---------------------------------------------------------------- spellings and total rows

def same_key(v: str) -> str:
    """Two spellings with the same key are the same word: capitals, extra spaces, and tea-towel / tea towel.
    With a digit in it only capitals and spaces are ignored: A-11 is not A 11. Grade A- is not grade A."""
    t = re.sub(r"\s+", " ", v.strip()).casefold()
    return t if re.search(r"\d", t) else re.sub(r"(?<=\w)[\s\-_]+(?=\w)", " ", t)


def best_spelling(counts) -> str:
    """The most used one. A tie goes to Normal Case over CAPITALS."""
    return max(counts, key=lambda s: (counts[s], s[:1].isupper() and not s.isupper(), s))


QUARTER = re.compile(r"(Q[1-4]|quarter( [1-4])?|H[12]|half[- ]?year|(full |whole )?year|ytd|year to date)( total)?( (19|20)\d\d)?:?", re.I)
TOTAL_WORD = re.compile(r"(grand |sub[- ]?|overall )?totals?:?|sum:?", re.I)


def total_rows(df: pd.DataFrame) -> tuple[list[int], list[int]]:
    """Places of rows that are the sheet's own sums, not more data. Two lists: sure, and maybe (a person should look).

    Sure: the row says Total and holds nothing else but numbers, and it either says only that or the number really is
    the sum of the rows above. A last row with no words at all counts too, when it is exactly the sum of everything."""
    rows = [list(t) for t in df.itertuples(index=False, name=None)]
    nums = [[number(v)[0] if not _empty(v) else None for v in r] for r in rows]
    cols = range(len(df.columns))
    sure, maybe = [], []

    def adds_up(i: int, fewest: int = 2) -> bool:
        body = [j for j in range(i) if j not in sure]
        since = [j for j in body if not sure or j > sure[-1]]
        for part in (body, since):
            hit = [c for c in cols if nums[i][c] is not None and sum(nums[j][c] is not None for j in part) >= fewest]
            if hit and any(abs(sum(nums[j][c] or 0 for j in part) - nums[i][c]) < .015 for c in hit):
                return True
        return False
    for i, row in enumerate(rows):
        full = [c for c in cols if not _empty(row[c])]
        words = [c for c in full if nums[i][c] is None and not (hasattr(row[c], "year") or isinstance(row[c], str) and read_dates([row[c]]).values[0] is not None)]
        if len(full) < 1 or not any(nums[i][c] is not None for c in full):
            continue
        said = str(row[words[0]]).strip() if len(words) == 1 else ""
        if re.fullmatch(r"(grand |sub[- ]?|overall )?totals?:?|sum:?", said, re.I) and len(full) >= 2:
            sure.append(i)
        elif QUARTER.fullmatch(said) and adds_up(i) and not all(any(isinstance(v, str) and QUARTER.fullmatch(v.strip()) for v in rows[j]) for j in range(i)):      # January, February, March, Q1
            sure.append(i)
        elif len(words) > 1 and any(TOTAL_WORD.fullmatch(str(row[c]).strip()) for c in words):      # North, Total, 150
            (sure if adds_up(i, 1) else maybe).append(i)
        elif re.search(r"\b(sub)?totals?\b", said, re.I) and re.match(r"(sub)?totals?\b|.*\b(sub)?totals?:?$", said, re.I):
            (sure if adds_up(i) else maybe).append(i)
        elif re.fullmatch(r"(average|avg|mean|minimum|maximum|highest|lowest|count|number of|median)( .*)?|(min|max):?", said, re.I) and len(full) >= 2:
            body = [j for j in range(i) if j not in sure]
            for c in full:
                x = [nums[j][c] for j in body if nums[j][c] is not None]
                if nums[i][c] is not None and len(x) >= 2 and (sure or any(abs(nums[i][c] - y) < .015 for y in (sum(x) / len(x), min(x), max(x), len(x)))):
                    sure.append(i)
                    break
        elif i == len(rows) - 1 and re.search(r"\b(balance|due|owed|owing|outstanding|sum|overall|net|gross)\b", said, re.I) and adds_up(i):
            sure.append(i)
        elif len(full) == sum(nums[i][c] is not None for c in full) and 2 <= i < len(rows) - 1 and adds_up(i, 2 if len(cols) > 2 else 3) and \
                all(any(nums[j][c] is None and not _empty(rows[j][c]) for c in cols) for j in range(i) if j not in sure and any(not _empty(v) for v in rows[j])):
            sure.append(i)                                   # a line with only a number on it, in a table where every other line says what it is
        elif not words and i == len(rows) - 1 and i >= 2 and any(nums[j][c] is None and not _empty(rows[j][c]) for j in range(i) for c in cols) and adds_up(i):
            sure.append(i)
    return sure, maybe


def below(df: pd.DataFrame) -> list[int]:
    """Places of a small summary written under the table, after a blank line. It repeats the data, so it is not more data."""
    rows = [list(t) for t in df.itertuples(index=False, name=None)]
    blocks: list[list[int]] = [[]]
    for i, r in enumerate(rows):
        if all(_empty(v) for v in r):
            blocks.append([])
        else:
            blocks[-1].append(i)
    blocks = [b for b in blocks if b]
    if len(blocks) < 2:
        return []
    main = max(blocks, key=len)

    def kind(v):
        return "" if _empty(v) else "n" if number(v)[0] is not None else "d" if read_dates([v]).values[0] is not None else "w"
    usual = []
    for c in range(len(df.columns)):
        k = [kind(rows[i][c]) for i in main]
        usual.append(next((x for x in "ndw" if k.count(x) >= .8 * len(k)), None))
    out = []
    for b in blocks[blocks.index(main) + 1:]:
        if len(b) >= len(main) or all(any(isinstance(v, str) and TOTAL_WORD.fullmatch(v.strip()) for v in rows[i]) for i in b):
            continue
        ks = [[kind(rows[i][c]) for i in b] for c in range(len(df.columns))]
        if any(u and all(x == "" for x in k) or u in ("n", "d") and any(x == "w" for x in k) for u, k in zip(usual, ks)):
            out += b
    return out


BELOW = "is a separate little table under the main one, so it is not counted."


def end_notes(df: pd.DataFrame) -> list[int]:
    """Places of lines under the table that are only a remark ("Exported on 4 October"): one cell of words, at the very end,
    in a table that normally fills several."""
    filled = [[v for v in t if not _empty(v)] for t in df.itertuples(index=False, name=None)]
    sizes = sorted(len(x) for x in filled if x)
    if not sizes or sizes[len(sizes) // 2] < 3:
        return []
    out = []
    for i in range(len(filled) - 1, 0, -1):
        if not filled[i]:
            continue
        if len(filled[i]) == 1 and isinstance(filled[i][0], str) and number(filled[i][0])[0] is None:
            out.append(i)
        else:
            break
    return out


def printable(v):
    """Excel files cannot hold a few invisible control characters."""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", v) if isinstance(v, str) else v
