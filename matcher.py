"""File Matcher: takes two lists that should agree and shows where they do not.

It lines the two files up by a reference they share (an order number, an invoice number) and puts every reference
in a group: it matches, the amount is different, it is only in the first file, only in the second, or the amount
can't be read (that is never called a match).
Money is counted in whole pence, so 0.1 + 0.2 is 0.30 and never 0.30000000000000004.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

import pandas as pd

from readers import split_names, BELOW, BESIDE, below, same_key, HEAD_SIGNS, NO_HEADINGS, currency_column, end_notes, is_id, main_table, head_sign, number, printable, read, read_dates, sheet_names, tidy_headings, total_rows  # noqa: F401

MATCH, DIFF, ONLY_A, ONLY_B, UNCLEAR = "Matches", "Amount is different", "Only in file 1", "Only in file 2", "Amount not clear"


@dataclass
class Result:
    table: pd.DataFrame          # one row per reference
    notes: list[str]             # things for a person to look at
    total_a: Decimal
    total_b: Decimal
    sign: str = "£"              # how money is shown
    places: int = 2              # 4 for prices under a penny
    mixed: bool = False          # more than one currency, so the totals mean nothing

    def count(self, group: str) -> int:
        return int((self.table["Result"] == group).sum())

    def adds_up(self) -> bool:
        """The gap between the two totals must be explained, to the penny, by the lines that do not match."""
        gap = sum((d for d in self.table["_gap"]), Decimal(0))
        return gap == self.total_a - self.total_b


def read_file(data: bytes, name: str, sheet: str | None = None) -> pd.DataFrame:
    df = tidy_headings(split_names(main_table(read(data, name, sheet))))
    keep = ~df.map(lambda v: not str(v).strip()).all(axis=1)
    sums, unsure = total_rows(df)
    small = below(df)
    keep.iloc[small] = False
    under = end_notes(df)
    keep.iloc[under] = False
    keep.iloc[sums] = False                                  # the sheet's own total row is not a payment
    df["_row"] = range(df.attrs["first_row"], df.attrs["first_row"] + len(df))
    skipped = [int(df["_row"].iloc[i]) for i in sums]
    cell = {df.columns[i]: x for i, x in df.attrs.get("cell_signs", {}).items() if i < len(df.columns)}
    out = df[keep].copy()
    out.attrs = {**df.attrs, "below": [int(df["_row"].iloc[i]) for i in small], "money_signs": cell, "total_rows": skipped, "end_notes": [int(df["_row"].iloc[i]) for i in sorted(under)], "maybe_total": [int(df["_row"].iloc[i]) for i in unsure]}
    return out


def ref_key(v) -> str:
    """ " so-1001 " and "SO-1001" are the same reference. 1001.0 (Excel's habit) is 1001."""
    if v is None or (isinstance(v, float) and v != v):
        return ""
    if isinstance(v, float) and v == int(v):
        v = int(v)
    return re.sub(r"\s+", " ", str(v).replace("\u00a0", " ")).strip().casefold()


def money(v, places: int = 2) -> Decimal | None:
    n, _ = number(v)
    if n is None:
        return None
    if isinstance(v, str):                                   # from the text itself, so pennies are exact
        n = ("-" if n < 0 else "") + re.sub(r"[^\d.]", "", v)
    d = Decimal(str(n))
    return d.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP) if d.is_finite() else None


def _fine(m: Decimal) -> bool:
    return m != m.quantize(Decimal("0.01")) and m == m.quantize(Decimal("0.0001"))


def tiny(values) -> bool:
    """Trade prices like 0.012 each: rounding those to pennies would hide real differences."""
    return any((m := money(v, 6)) is not None and 0 < abs(m) < 1 and _fine(m) for v in values) or bool(k := [m for v in values if (m := money(v, 6)) is not None]) and sum(map(_fine, k)) >= .5 * len(k)


def counts_rows(values) -> bool:
    """1, 2, 3, 4 down the side only numbers the lines of this file. It says nothing about the other file."""
    n = [number(v)[0] for v in values if ref_key(v)]
    return len(n) > 1 and n[0] in (0, 1) and all(x is not None and x == n[0] + i for i, x in enumerate(n))


def loose(k: str) -> str:
    """00123, INV-123 and #123 all become 123."""
    d = re.sub(r"\D", "", k)
    return d.lstrip("0") or d


NAME_REF = re.compile(r"\b(ref|reference|order|invoice|inv|id|no|number|booking|receipt|transaction|description|name)\b", re.I)
MONEY_NAME = re.compile(r"total(?! (hours|days|units|qty|quantity|stock))|amount|paid|value|gross|\bnet\b|price|cost|balance|fee|salary|wage|\bpay\b|sales|revenue|£", re.I)
THINGS = re.compile(r"\b(hours?|days?|units?|qty|quantity|stock|count|counted|minutes?|miles?)\b", re.I)
NAME_AMOUNT = re.compile(r"total|amount|paid|value|gross|net|price|cost|balance|vat|tax|fee|£|\bin\b|\bout\b", re.I)


def suggest(a: pd.DataFrame, b: pd.DataFrame) -> tuple[str, str, str, str]:
    """Best guess at the columns to use: the pair sharing the most references, then the amount-like columns."""
    a, b = a.drop(columns="_row", errors="ignore"), b.drop(columns="_row", errors="ignore")

    def as_ref(df, c):
        """How much a column looks like references: different on every line, and not money."""
        if c in dated.get(id(df), ()):
            return 0.01
        if counts_rows(df[c]):
            return 0.02
        if THINGS.search(c) and not NAME_REF.search(c):      # a quantity is never what two lines are matched on
            return 0.0
        if NAME_AMOUNT.search(c) and not NAME_REF.search(c) or any(isinstance(v, str) and re.search(r"[£$€]", v) for v in df[c]):
            return 0.0
        k = [x for x in map(ref_key, df[c]) if x]
        if not k or sum("." in x and money(x) is not None for x in k) > len(k) / 2:
            return 0.0
        return (len(set(k)) / max(1, len(df))) ** 2 * (1.5 if NAME_REF.search(c) else 1.0) * (0.5 if re.search(r"date", c, re.I) else 1.0)
    dated = {id(df): {c for c in df.columns if sum(x is not None for x in read_dates(df[c], c).values) >= .8 * max(1, sum(bool(ref_key(v)) for v in df[c]))} for df in (a, b)}
    best, ka, kb = 0.0, None, None
    for exact in (True, False):                              # the same reference first, then the same digits
        f = ref_key if exact else (lambda v: loose(ref_key(v)))
        keys_b = {c: {k for k in map(f, b[c]) if k} for c in b.columns}
        for ca in [c for c in a.columns if c not in dated[id(a)]]:         # two files can share dates without sharing a single line
            sa = {k for k in map(f, a[ca]) if k}
            for cb, sb in keys_b.items():
                if cb in dated[id(b)]:
                    continue
                score = len(sa & sb) * as_ref(a, ca) * as_ref(b, cb)
                if score > best:
                    best, ka, kb = score * (1.2 if exact else 1), ca, cb
        if ka is not None and best > .3 * min(len(a), len(b)):
            break
    if ka is None:                                           # takings and bank deposits, day by day
        for ca in dated[id(a)]:
            for cb in dated[id(b)]:
                x, y = ({v.date() for v in read_dates(d[c], c).values if v} for d, c in ((a, ca), (b, cb)))
                if len(x & y) > max(best, .3 * min(len(x), len(y))):
                    best, ka, kb = len(x & y), ca, cb
    if ka is None:                                           # nothing in common: go by the column names
        ka, kb = max(a.columns, key=lambda c: as_ref(a, c)), max(b.columns, key=lambda c: as_ref(b, c))

    def values(df, key, amt):
        return dict(zip(map(ref_key, df[key]), map(money, df[amt])))

    def amounts(df, key):
        c = [c for c in df.columns if c != key and sum(money(v) is not None for v in df[c]) >= max(1, .3 * len(df))]
        return c or [c for c in df.columns if c != key] or [key]

    def by_name(c):
        n = c.casefold()
        return (3 if "total" in n else 2 if re.search(r"amount|paid|value|gross|fee", n) else 1 if NAME_AMOUNT.search(n) else 0) \
            - (4 if re.search(r"\b(vat|tax|taxes|discount|shipping|balance|qty|quantity|date)\b|\bout\b", n) else 0)
    pick, top = (amounts(a, ka)[0], amounts(b, kb)[0]), None
    for va in amounts(a, ka):                                # the pair of columns that agree on the most lines, then the best names
        x = values(a, ka, va)
        for vb in amounts(b, kb):
            y = values(b, kb, vb)
            agree = sum(k in y and v is not None and v == y[k] for k, v in x.items())
            score = (agree / max(1, len(x)) * 4 + by_name(va) + by_name(vb), by_name(va) + by_name(vb))
            if top is None or score > top:
                pick, top = (va, vb), score
    return ka, kb, *pick


USUAL = re.compile(r"(grand |order |invoice |sales |line )?total( paid| amount)?|amount( paid| due)?", re.I)
NOT_COMPARED = re.compile(r"\b(phone|mobile|tel|postcode)\b|^(year|month|week|age|date|time|day|row|line|no\.?|#)( no| number)?$", re.I)


def amount_choices(df: pd.DataFrame, key: str) -> list[str]:
    """Every column of numbers that could be the one to compare."""
    out = []
    for c in df.columns:
        have = [v for v in df[c] if ref_key(v)] if c not in (key, "_row") else []
        if have and sum(money(v) is not None for v in have) >= .5 * len(have) and not NOT_COMPARED.search(c) and not (is_id(c, have) and not df.attrs.get("money_signs", {}).get(c)) and not counts_rows(have) and not re.search(r"\bsku\b|^s/?n$", c, re.I):
            out.append(c)
    return out


def settled(df: pd.DataFrame, key: str) -> str | None:
    """The amount column, when only one makes sense: the only numbers there are, or the only Total or Amount. With
    Hours and Salary side by side nobody can tell which one matters, so the answer is None and a person chooses."""
    could = amount_choices(df, key)
    usual = [c for c in could if USUAL.fullmatch(re.sub(r"\(.*?\)|[£$€]", "", c).strip())]
    return could[0] if len(could) == 1 else usual[0] if len(usual) == 1 else None


PRESENT = "Times in the list"


def just_names(a: pd.DataFrame, b: pd.DataFrame, ka: str, kb: str) -> bool:
    """Two lists of people or emails, with no numbers at all: then only who is in each one can be checked."""
    return not amount_choices(a, ka) and not amount_choices(b, kb) and not any(re.search(r"[£$€]", str(v)) for d in (a, b) for c in d.columns for v in d[c]) \
        and not any(MONEY_NAME.search(c) for d in (a, b) for c in d.columns)


def choose(a: pd.DataFrame, b: pd.DataFrame, ka: str, kb: str) -> tuple[str, str] | None:
    """The two amount columns when there is no doubt, or None when a person has to say."""
    x, y = settled(a, ka), settled(b, kb)
    if x is None or y is None:
        return None
    if x != y and (x in amount_choices(b, kb) or y in amount_choices(a, ka)):       # Quantity here, Line total there: not the same thing
        return None
    return x, y


def also_differ(a: pd.DataFrame, b: pd.DataFrame, res: Result, key_a: str, key_b: str, amt_a: str, amt_b: str) -> list[str]:
    """Every other column the two files share, compared too: a status, a date, a name, another number."""
    names = {same_key(c): c for c in b.columns if c != "_row"}
    ia, ib = (d if "_row" in d else d.assign(_row=range(2, len(d) + 2)) for d in (a, b))
    place = [{r: i for i, r in enumerate(d["_row"])} for d in (ia, ib)]
    both = [(r["Reference"], [place[0][int(x)] for x in r["File 1 row"].split(", ")], [place[1][int(x)] for x in r["File 2 row"].split(", ")])
            for _, r in res.table.iterrows() if r["File 1 row"] and r["File 2 row"]]
    out = []
    for ca in [c for c in a.columns if c not in ("_row", key_a)]:
        cb = names.get(same_key(ca))
        if cb is None or cb == key_b or (ca, cb) == (amt_a, amt_b) or not both or counts_rows(a[ca]) and counts_rows(b[cb]):
            continue
        va, vb = list(a[ca]), list(b[cb])
        filled = [v for v in va + vb if ref_key(v)]
        numeric = bool(filled) and sum(money(v) is not None for v in filled) >= .8 * len(filled)
        da, db = read_dates(va, ca), read_dates(vb, cb)
        if numeric:
            x, y = [money(v, 4) if money(v) is not None else ref_key(v) for v in va], [money(v, 4) if money(v) is not None else ref_key(v) for v in vb]
        elif filled and sum(v is not None for v in da.values + db.values) >= .8 * len(filled):
            x, y = [d.date() if d else ref_key(v) for d, v in zip(da.values, va)], [d.date() if d else ref_key(v) for d, v in zip(db.values, vb)]
        else:
            x, y = [same_key(ref_key(v)) for v in va], [same_key(ref_key(v)) for v in vb]
        odd = []
        for ref, ra, rb in both:
            p, q = sorted((str(x[i]) for i in ra)), sorted((str(y[i]) for i in rb))
            if (p != q) if len(p) == len(q) else set(p) != set(q):
                odd.append((ref, ra[0], rb[0]))
        if odd:
            few = "; ".join(f"{r}: {str(va[i]).strip() or 'blank'} and {str(vb[j]).strip() or 'blank'}" if len(odd) and str(va[i]) != str(vb[j]) else str(r) for r, i, j in odd[:3])
            out.append(f"{ca} is different on {len(odd)} of the {len(both)} references in both files ({few}{' ...' if len(odd) > 3 else ''})."
                       + (f" To compare it line by line, choose {ca} as the amount." if numeric and ca in amount_choices(a, key_a) else f" If {ca} is the real reference, choose it just above." if NAME_REF.search(ca) and len(odd) > .1 * len(both) else ""))
    return out


def match(a: pd.DataFrame, b: pd.DataFrame, key_a: str, key_b: str, amt_a: str, amt_b: str,
          allow: Decimal | str = "0") -> Result:
    allow, notes, places = Decimal(str(allow)), [], 4 if tiny(a[amt_a]) or tiny(b[amt_b]) else 2
    name_of = ref_key
    days = [read_dates(d[c], c).values for d, c in ((a, key_a), (b, key_b))]
    if all(len(d) and sum(v is not None for v in x) >= .8 * len(d) for d, x in zip((a, b), days)):       # matching day by day: 5 March is the same day however it is written
        a, b = (d.assign(**{c: [f"{v:%Y-%m-%d}" if v else k for v, k in zip(x, d[c])]}) for d, c, x in zip((a, b), (key_a, key_b), days))
    exact_a, exact_b = ({k for k in map(ref_key, d[c]) if k} for d, c in ((a, key_a), (b, key_b)))
    if exact_a and exact_b and len(exact_a & exact_b) < .5 * min(len(exact_a), len(exact_b)):
        la, lb = {loose(k) for k in exact_a} - {""}, {loose(k) for k in exact_b} - {""}
        # only when no two references in a file end up the same, so nothing is joined by accident
        if len(la) == len(exact_a) and len(lb) == len(exact_b) and len(la & lb) >= .5 * min(len(la), len(lb)):
            name_of = lambda v: loose(ref_key(v))            # noqa: E731
            notes.append("The references are written differently in the two files, so they were matched on their digits: 00123 and INV-123 both count as 123. Check a few by eye.")

    def collect(df, key, amt, label):
        got: dict[str, dict] = {}
        no_ref, bad = [], []
        if df.attrs.get("no_headings"):
            notes.append(f"{label}: {NO_HEADINGS[0].lower()}{NO_HEADINGS[1:]}")
        if t := df.attrs.get("end_notes"):
            notes.append(f"{label}: row {', '.join(map(str, t))} looks like a note under the table, so it was left out.")
        if t := df.attrs.get("total_rows"):
            notes.append(f"{label}: row {', '.join(map(str, t))} is the sheet's own total, so it was left out.")
        if t := df.attrs.get("maybe_total"):
            notes.append(f"{label}: row {', '.join(map(str, t))} says 'total' but doesn't add up to the rows above. If it is a total, delete it.")
        if df.attrs.get("beside"):
            notes.append(f"{label}: {BESIDE[0].lower()}{BESIDE[1:]}")
        if t := df.attrs.get("below"):
            notes.append(f"{label}: row {', '.join(map(str, t))} {BELOW}")
        cur = currency_column(df)
        said = [HEAD_SIGNS.get(str(v).strip().lower(), "") for v in df[cur]] if cur else [""] * len(df)
        rows = df["_row"] if "_row" in df else range(2, len(df) + 2)          # the row numbers you see in the spreadsheet
        for i, k, v, own in zip(rows, df[key], df[amt], said):
            m, sign = money(v, places), number(v)[1] or own or (next(iter(shown)) if len(shown := df.attrs.get("money_signs", {}).get(amt, set()) - {"%"}) == 1 else head_sign(amt))
            r = name_of(k)
            if not r:
                no_ref.append(i)
                r = k = f"(no reference, {label} row {i})"
            e = got.setdefault(r, {"ref": str(k).strip() if not isinstance(k, float) else ref_key(k), "sum": Decimal(0), "rows": [], "each": [], "clear": True, "signs": set()})
            if m is None:
                bad.append(i)
                e["clear"] = False
            else:
                e["sum"] += m
                e["each"].append(m)
            if sign:
                e["signs"].add(sign)
            e["rows"].append(i)
        twice = [e for e in got.values() if len(e["rows"]) > 1]
        if twice:
            few = ", ".join(f"{e['ref']} (rows {', '.join(map(str, e['rows'][:4]))})" for e in twice[:4])
            notes.append(f"{label}: {len(twice)} reference{'s appear' if len(twice) > 1 else ' appears'} more than once. "
                         f"Their amounts were added together: {few}{' ...' if len(twice) > 4 else ''}")
        for rows_, what in ((no_ref, "no reference"), (bad, "no clear amount (not counted in the totals)")):
            if rows_:
                notes.append(f"{label}: {len(rows_)} row{'s' if len(rows_) > 1 else ''} with {what}: "
                             f"{', '.join(map(str, rows_[:8]))}{' ...' if len(rows_) > 8 else ''}")
        return got

    ga, gb = collect(a, key_a, amt_a, "File 1"), collect(b, key_b, amt_b, "File 2")
    out, money_mix = [], False
    for r in [*ga, *(k for k in gb if k not in ga)]:
        ea, eb = ga.get(r), gb.get(r)
        va, vb = ea["sum"] if ea else None, eb["sum"] if eb else None
        gap = (va or Decimal(0)) - (vb or Decimal(0))
        what = ONLY_A if eb is None else ONLY_B if ea is None else MATCH if abs(gap) <= allow else DIFF
        if ea and eb:
            signs = ea["signs"] | eb["signs"]
            money_mix |= len(signs) > 1
            if not ea["clear"] or not eb["clear"] or len(signs) > 1:
                what = UNCLEAR
        out.append({"Result": what, "Reference": (ea or eb)["ref"], "File 1 amount": va, "File 2 amount": vb,
                    "Difference": gap if what == DIFF else None,
                    "File 1 row": ", ".join(map(str, ea["rows"])) if ea else "", "File 2 row": ", ".join(map(str, eb["rows"])) if eb else "",
                    "_gap": gap})
    both = [(ga[r]["sum"], gb[r]["sum"]) for r in ga if r in gb and ga[r]["sum"]]
    if len(both) > 1 and sum(x == -y for x, y in both) > .5 * len(both):
        notes.append("Most amounts are the same but one file shows them as minus. If that is only how the bank writes money going out, tick 'Ignore minus signs'.")
    hidden = [ga[r]["ref"] for r in ga if r in gb and len(ga[r]["each"]) == len(gb[r]["each"]) > 1 and ga[r]["sum"] == gb[r]["sum"] and sorted(ga[r]["each"]) != sorted(gb[r]["each"])]
    if hidden:
        notes.append(f"{len(hidden)} reference{'s have' if len(hidden) > 1 else ' has'} the same total in both files but different lines inside it: {', '.join(hidden[:5])}{' ...' if len(hidden) > 5 else ''}. One line may be too high and another too low.")
    if money_mix:
        notes.append("Some lines are in different currencies in the two files. They are marked 'Amount not clear', not compared.")
    every = set().union(*(e["signs"] for e in [*ga.values(), *gb.values()])) if ga or gb else set()
    if len(every) > 1:
        notes.append(f"These files use more than one currency ({' and '.join(sorted(every))}), so the totals are not added up. Each line is still compared.")
    cols = ["Result", "Reference", "File 1 amount", "File 2 amount", "Difference", "File 1 row", "File 2 row", "_gap"]
    return Result(pd.DataFrame(out, columns=cols), notes, sum((e["sum"] for e in ga.values()), Decimal(0)),
                  sum((e["sum"] for e in gb.values()), Decimal(0)), "" if len(every) > 1 else next(iter(every), "£" if (MONEY_NAME.search(amt_a) or MONEY_NAME.search(amt_b)) and not THINGS.search(amt_a + " " + amt_b) else ""), places, len(every) > 1)


EXAMPLES = ["Why don't the totals agree?", "What is missing from file 2?", "What is the biggest difference?", "How many match?"]


KNOWN = set("""a an the is are was were be been there any how many much number what which who why did do does don doesn isn aren t s not no it i we my our these this those two both
    in on of to for from with and or but have has had show me tell list give please all every each only just between the
    file files one 1 2 first second list lists total totals agree add up explain gap reference references ref refs order orders payment payments invoice invoices line lines row rows
    match matches matched matching mismatch mismatches missing extra different difference differences amount amounts same biggest largest smallest twice duplicate duplicates
    repeated once more than happened happen about unpaid paid wrong""".split())


def ask(res: Result, question: str) -> str:
    """Answers about the comparison, read straight from the results. One word it does not know and it stops, because
    that word could change the answer ("what is missing over £100?")."""
    sorry = "I can only answer questions about these two files. Try: " + " ".join(EXAMPLES)
    q = " " + re.sub(r"\s+", " ", re.sub(r"[?!,\"]", " ", question.casefold().replace("\u2019", "'"))).strip() + " "
    if not q.strip():
        return sorry
    t = res.table

    def gbp(v):
        return f"{'-' if v < 0 else ''}{res.sign}{abs(v):,.{res.places}f}"

    def few(d, how):
        return "; ".join(how(r) for _, r in d.head(8).iterrows()) + (f"; and {len(d) - 8} more." if len(d) > 8 else ".")
    named = None                                            # a reference by name: "what happened with SO-1283?"
    for _, r in t.iloc[t["Reference"].astype(str).str.len().argsort()[::-1]].iterrows():
        k = str(r["Reference"]).casefold()
        if (len(k) >= 3 or len(k) == 2 and not k.isdigit()) and re.search(rf"(?<![\w-]){re.escape(k)}(?![\w-])", q):
            named, q = r, q.replace(k, " ")
            break
    odd = [w for w in re.findall(r"[^\s']+", re.sub(r"\.(?=\s)", " ", q)) if w not in KNOWN]
    if odd:
        who = " Say file 1 or file 2, so I know which one you mean." if any(w in ("bank", "sales", "shop", "statement", "left", "right") for w in odd) else ""
        return f"I don't know what {', '.join(repr(w) for w in odd[:3])} means here, so I won't guess.{who} Try: " + " ".join(EXAMPLES)
    if named is not None:
        r, a, b = named, named["File 1 amount"], named["File 2 amount"]
        if r["Result"] == ONLY_A:
            return f"{r['Reference']} is only in file 1 (row {r['File 1 row']}), for {gbp(a)}."
        if r["Result"] == ONLY_B:
            return f"{r['Reference']} is only in file 2 (row {r['File 2 row']}), for {gbp(b)}."
        if r["Result"] == UNCLEAR:
            return f"{r['Reference']} is in both files (rows {r['File 1 row']} and {r['File 2 row']}), but I can't read or compare the amounts."
        return f"{r['Reference']} is {gbp(a)} in file 1 and {gbp(b)} in file 2. " + ("They match." if r["Result"] == MATCH else f"The difference is {gbp(a - b)}.")
    only_a, only_b, diff, unclear = (t[t["Result"] == g] for g in (ONLY_A, ONLY_B, DIFF, UNCLEAR))
    gap = res.total_a - res.total_b
    top, small = re.search(r"\b(biggest|largest)\b", q), re.search(r"\bsmallest\b", q)
    one_ = re.search(r"\b(file|list) (1|one)\b|\bfirst (file|list)\b", q)
    two_ = re.search(r"\b(file|list) (2|two)\b|\bsecond (file|list)\b", q)
    absent = re.search(r"\b(missing|extra|only|unpaid)\b|\bnot (in|on)\b|n't (in|on)\b|but not", q)
    if top or small:
        if re.search(r"\b(missing|only|extra|unpaid)\b", q) and not (one_ or two_):
            lone = pd.concat([only_a, only_b])
            if not len(lone):
                return "Nothing is missing from either file."
            size = lone["_gap"].map(abs)
            r = lone.loc[size.idxmax() if top else size.idxmin()]
            return f"{r['Reference']} for {gbp(abs(r['_gap']))}, which is {r['Result'].lower()}."
        if re.search(r"\b(differences?|different|gap|mismatch|wrong)\b", q) and not absent:
            if not len(diff):
                return "No reference has different amounts in the two files."
            size = diff["_gap"].map(abs)
            r = diff.loc[size.idxmax() if top else size.idxmin()]
            return f"{r['Reference']}: {gbp(r['File 1 amount'])} in file 1 and {gbp(r['File 2 amount'])} in file 2, a difference of {gbp(r['_gap'])}."
        return sorry
    if absent:
        q2 = re.sub(r"\bbut not (in |on )?(the )?((file|list) (1|2|one|two)|(first|second) (file|list))", " ", q)
        first_, second_ = re.search(r"\b(file|list) (1|one)\b|\bfirst (file|list)\b", q2), re.search(r"\b(file|list) (2|two)\b|\bsecond (file|list)\b", q2)
        if first_ and second_:                              # "which orders in file 1 are not in file 2"
            x = re.search(r"\b(?:in|from|on) (?:file|list) (1|2)\b.*\bnot (?:in|on) (?:file|list) (1|2)\b", q)
            if not x or x[1] == x[2]:
                return sorry
            q2 = f" only in file {x[1]} "
            first_, second_ = x[1] == "1", x[1] == "2"
        away = re.search(r"\b(missing|not (in|on)|unpaid)\b|n't (in|on)\b", q2)       # "missing FROM file 2" and "only IN file 1" are the same thing
        show_a, show_b = True, True
        if first_ or second_:
            show_a = bool(second_) if away else bool(first_)
            show_b = not show_a
        elif re.search(r"\bunpaid\b", q):
            return "Say which file is the payments, like: What is missing from file 2?"
        parts = []
        if show_a:
            parts.append(f"In file 1 but not file 2 ({len(only_a)}): " + few(only_a, lambda r: f"{r['Reference']} {gbp(r['File 1 amount'])}") if len(only_a) else "Nothing is missing from file 2.")
        if show_b:
            parts.append(f"In file 2 but not file 1 ({len(only_b)}): " + few(only_b, lambda r: f"{r['Reference']} {gbp(r['File 2 amount'])}") if len(only_b) else "Nothing is missing from file 1.")
        return " ".join(parts)
    if re.search(r"\bhow (many|much)\b", q) and (one_ or two_) and not re.search(r"match|differ", q):
        both = len(t) - len(only_a) - len(only_b)
        if res.mixed:
            return f"File 1 has {both + len(only_a)} references and file 2 has {both + len(only_b)}. {both} are in both. The totals are not added up, because there is more than one currency."
        return (f"File 1 has {both + len(only_a)} references, adding up to {gbp(res.total_a)}. File 2 has {both + len(only_b)}, adding up to {gbp(res.total_b)}. {both} are in both.")
    if re.search(r"twice|duplicat|repeat|more than once", q):
        n = [x for x in res.notes if "more than once" in x]
        return " ".join(n) if n else "No reference appears more than once in either file."
    if re.search(r"\b(not|don't|doesn't|didn't|do not|mismatch(es)?|wrong)\b", q) and re.search(r"match|agree|wrong", q) and not re.search(r"\btotals?\b", q):
        n = len(only_a) + len(only_b) + len(diff) + len(unclear)
        return "Every amount matches." if not n else (f"{n} don't match: {len(diff)} with a different amount, {len(only_a)} only in file 1, {len(only_b)} only in file 2"
                                                    + (f", {len(unclear)} with an amount I can't read" if len(unclear) else "") + ".")
    if re.search(r"\b(why|agree|totals?|gap|explain|add up)\b", q):
        if res.mixed:
            return "These files use more than one currency, so their totals can't be added up or compared."
        if gap == 0 and not len(only_a) + len(only_b) + len(diff) + len(unclear):
            return "The totals agree and every amount matches."
        s = lambda d: sum(d["_gap"], Decimal(0))           # noqa: E731
        return (f"File 1 is {gbp(res.total_a)} and file 2 is {gbp(res.total_b)}, a gap of {gbp(gap)}. It comes from: {len(only_a)} only in file 1 "
                f"({gbp(s(only_a))}), {len(only_b)} only in file 2 ({gbp(s(only_b))}), and {len(diff)} with different amounts ({gbp(s(diff))})."
                + (f" {len(unclear)} more have an amount I can't read or compare ({gbp(s(unclear))})." if len(unclear) else ""))
    if re.search(r"\b(different|differences?)\b", q):
        return f"{len(diff)} with different amounts: " + few(diff, lambda r: f"{r['Reference']} {gbp(r['File 1 amount'])} and {gbp(r['File 2 amount'])}") if len(diff) else "No amounts are different."
    if re.search(r"\b(match|matches|matched|same)\b", q):
        return f"{res.count(MATCH)} of {len(t)} references match."
    return sorry


def to_excel(res: Result) -> bytes:
    """A sheet of problems to chase first, then everything."""
    t = res.table.drop(columns="_gap").map(printable)
    for c in ("File 1 amount", "File 2 amount", "Difference"):
        t[c] = [None if v is None else float(v) for v in t[c]]
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for name, d in (("To look at", t[t["Result"] != MATCH]), ("Everything", t), ("Notes", pd.DataFrame({"Note": res.notes}))):
            d.to_excel(w, sheet_name=name, index=False)
            ws = w.sheets[name]
            ws.freeze_panes = "A2"
            for cells in ws.columns:
                ws.column_dimensions[cells[0].column_letter].width = min(80, max(12, max(len(str(c.value or "")) for c in cells) + 2))
                for c in cells:
                    if isinstance(c.value, str) and c.value.startswith("="):
                        c.data_type = "s"
                    elif isinstance(c.value, float):
                        c.number_format = "#,##0." + "0" * res.places
    return buf.getvalue()
