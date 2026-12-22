"""The bank file was made from the sales file with known problems put in, so there is a right answer to compare with."""
import json
import random
import sys
from decimal import Decimal
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent.parent
sys.path.insert(0, str(HERE))
import matcher as m  # noqa: E402


def t(rows, cols=("ref", "amt")):
    return pd.DataFrame(rows, columns=list(cols), dtype=object)


def refs(res, group):
    return sorted(res.table.loc[res.table["Result"] == group, "Reference"])


def test_example_finds_exactly_the_planted_problems():
    a = m.read_file((HERE / "examples/shop_sales.csv").read_bytes(), "a.csv")
    b = m.read_file((HERE / "examples/bank_payments.csv").read_bytes(), "b.csv")
    assert m.suggest(a, b) == ("Order ID", "Reference", "Total", "Amount")
    res = m.match(a, b, *m.suggest(a, b))
    want = json.loads((HERE / "examples/answer.json").read_text())
    assert (refs(res, m.ONLY_A), refs(res, m.DIFF), refs(res, m.ONLY_B)) == (want["missing"], want["different"], want["extra"])
    assert res.adds_up() and res.count(m.MATCH) == len(a) - len(want["missing"]) - len(want["different"])


def test_same_reference_written_differently_still_matches():
    res = m.match(t([(" so-1 ", "£1,000.00"), (1001.0, 5)]), t([("SO-1", 1000), ("1001", "5.00")]), "ref", "ref", "amt", "amt")
    assert res.count(m.MATCH) == 2


def test_pennies_are_exact():
    res = m.match(t([("a", 0.1), ("a", 0.2)]), t([("a", 0.3)]), "ref", "ref", "amt", "amt")
    assert res.count(m.MATCH) == 1 and "added together" in res.notes[0]


def test_allowed_difference():
    a, b = t([("a", 10)]), t([("a", "10.01")])
    assert m.match(a, b, "ref", "ref", "amt", "amt").count(m.DIFF) == 1
    assert m.match(a, b, "ref", "ref", "amt", "amt", "0.01").count(m.MATCH) == 1


def test_missing_reference_and_bad_amount_are_reported_not_hidden():
    res = m.match(t([("", 5), ("b", "ten")]), t([("b", 1)]), "ref", "ref", "amt", "amt")
    assert res.count(m.ONLY_A) == 1 and res.count(m.UNCLEAR) == 1 and len(res.notes) == 2


def test_random_files_always_add_up():
    rnd = random.Random(3)
    amounts = ["£5.10", 5.1, "(3.33)", "1,200.00", "", None, "x", 0, "0.005", float("nan")]
    for _ in range(300):
        a = t([(rnd.choice(["A", "b", "", "C-1", 7, 7.0, None]), rnd.choice(amounts)) for _ in range(rnd.randint(1, 20))])
        b = t([(rnd.choice(["a", "B", "", "c-1", "7", "z"]), rnd.choice(amounts)) for _ in range(rnd.randint(1, 20))])
        res = m.match(a, b, "ref", "ref", "amt", "amt")
        assert res.adds_up()
        assert res.total_a == sum((m.money(v, res.places) or Decimal(0) for v in a["amt"]), Decimal(0))
        m.to_excel(res)


def test_nothing_to_compare_does_not_crash():
    res = m.match(t([]), t([]), "ref", "ref", "amt", "amt")
    assert res.adds_up() and len(res.table) == 0
    m.to_excel(res)


def test_questions():
    a = m.read_file((HERE / "examples/shop_sales.csv").read_bytes(), "a.csv")
    b = m.read_file((HERE / "examples/bank_payments.csv").read_bytes(), "b.csv")
    res = m.match(a, b, *m.suggest(a, b))
    assert "gap of £37.50" in m.ask(res, "Why don't the totals agree?")
    two, one = m.ask(res, "what is missing from file 2?"), m.ask(res, "what is missing from file 1?")
    assert "SO-1279" in two and "SO-9000" not in two and "SO-9000" in one and "SO-1279" not in one
    assert m.ask(res, "biggest difference").startswith("SO-1318") and "£5.00" in m.ask(res, "what happened with so-1318?")
    assert m.ask(res, "How many match?") == "50 of 65 references match."
    assert "won't guess" in m.ask(res, "what is the weather")


def test_row_numbers_are_the_ones_in_the_file():
    a = m.read_file(b"Bank list\n\nRef,Name,Amount\nx1,A,5\n\nx2,B,6\n", "a.csv")
    b = m.read_file(b"Ref,Name,Amount\nx1,A,5\n", "b.csv")
    res = m.match(a, b, "Ref", "Ref", "Amount", "Amount")
    assert res.table.loc[res.table["Reference"] == "x2", "File 1 row"].item() == "6"


# ---- found by an independent review on 22 December: each of these once gave a wrong result without a warning

def files(a, b):
    a, b = m.read_file(a.encode(), "a.csv"), m.read_file(b.encode(), "b.csv")
    cols = m.suggest(a, b)
    return cols, m.match(a, b, *cols)


def test_order_numbers_are_never_treated_as_money():
    cols, res = files("Order,Total\n00123,10\n00124,20\n00125,5\n", "Order,Paid\n123,10\n124,20\n125,5\n")
    assert cols == ("Order", "Order", "Total", "Paid") and res.total_a == 35 and res.count(m.MATCH) == 3 and "digits" in res.notes[0]
    cols, res = files("Order ID,Total\n1001,10\n1002,20\n", "Reference,Amount\nINV-1001,10\nINV-1002,25\n")
    assert res.count(m.MATCH) == 1 and refs(res, m.DIFF) == ["1002"]


def test_loose_matching_never_joins_two_different_references():
    _, res = files("Ref,Amount\nA-1,10\nB-1,20\n", "Ref,Amount\n1,10\n7,20\n")
    assert res.count(m.MATCH) == 0


def test_an_amount_nobody_can_read_is_never_a_match():
    _, res = files("Ref,Amount\nA1,ten\nA2,£5\nA3,1\n", "Ref,Amount\nA1,eleven\nA2,$5\nA3,1\n")
    assert res.count(m.UNCLEAR) == 2 and res.count(m.MATCH) == 1


def test_vat_total_rows_and_bank_statements():
    cols, _ = files("Ref,VAT amount,Total\nA1,2,12\nA2,4,24\n", "Ref,Amount\nA1,12\nA2,24\n")
    assert cols[2] == "Total"
    _, res = files("Ref,Name,Amount\nA1,x,10\nA2,y,20\nTotal,,30\n", "Ref,Name,Amount\nA1,x,10\nA2,y,20\n")
    assert res.total_a == 30 and res.count(m.ONLY_A) == 0 and "own total" in res.notes[0]
    cols, res = files("Invoice,Total\nINV1,10\nINV2,20\n", "Date,Description,Paid out,Paid in,Balance\n2026-01-01,INV1,,10,110\n2026-01-02,INV2,,20,130\n")
    assert cols[1::2] == ("Description", "Paid in") and res.count(m.MATCH) == 2


def test_more_questions():
    _, res = files("Ref,Amount\nX1,10\nX2,20\nX3,5\n", "Ref,Amount\nX1,10\nX2,25\nZ9,50\n")
    assert "X3" in m.ask(res, "what is in file 1 only") and "Z9" not in m.ask(res, "what is in file 1 only")
    assert "Z9" in m.ask(res, "what is in file 2 but not file 1") and "X3" not in m.ask(res, "what is in file 2 but not file 1")
    assert m.ask(res, "biggest missing payment").startswith("Z9 for £50.00") and "File 1 has 3" in m.ask(res, "how many references are in file 1")


# ---- second independent review, 22 December

def test_conditions_are_refused_and_dont_match_counts_everything():
    _, res = files("Order,Total\nSO-1,600\nSO-2,50\nSO-3,70\nSO-4,80\nSO-5,190\n", "Reference,Paid in\nSO-1,600\nSO-2,45\nSO-9,500\nSO-4,80\n")
    for q in ("What is missing from file 2 over £100?", "What is missing from the bank?", "missing in March", "What is the biggest payment?", "average difference"):
        a = m.ask(res, q)
        assert "won't guess" in a or "can only answer" in a, (q, a)
    assert m.ask(res, "How many don't match?") == "4 don't match: 1 with a different amount, 2 only in file 1, 1 only in file 2."
    assert "SO-3" in m.ask(res, "which orders in file 1 are not in file 2") and "SO-9" not in m.ask(res, "which orders in file 1 are not in file 2")
    assert m.ask(res, "smallest difference").startswith("SO-2")


def test_total_due_row():
    _, res = files("Invoice,Amount\nA1,10\nA2,20\nTotal due,30\n", "Ref,Amount\nA1,10\nA2,20\n")
    assert res.total_a == 30 and res.count(m.ONLY_A) == 0


# ---- third independent review, 22 December

def test_no_headings_never_hides_the_first_line():
    _, res = files("S-1,Ann,10\nS-2,Bob,20\nS-3,Cat,30\n", "S-1,Ann,99\nS-2,Bob,20\nS-3,Cat,30\n")
    assert m.ask(res, "How many match?") == "2 of 3 references match." and refs(res, m.DIFF) == ["S-1"] and "no headings" in res.notes[0]


def test_average_row_and_currencies():
    _, res = files("Product,Sales\nTea,10\nCup,20\nTotal,30\nAverage,15\n", "Product,Sales\nTea,10\nCup,20\n")
    assert res.count(m.ONLY_A) == 0 and res.total_a == 30
    _, res = files("Ref,Amount\nA1,£10\nA2,€20\nA3,£5\n", "Ref,Amount\nA1,£10\nA2,€20\nA3,£4\n")
    assert res.mixed and "more than one currency" in m.ask(res, "why don't the totals agree?") and res.count(m.MATCH) == 2
    _, res = files("Ref,Amount\nA1,€10\nA2,€20\n", "Ref,Amount\nA1,€10\nA2,€25\n")
    assert "€20.00" in m.ask(res, "biggest difference") and "£" not in m.ask(res, "why don't the totals agree")


# ---- fourth independent review, 22 December

def test_dates_are_never_the_reference():
    a = "Invoice,Date,Total\n" + "".join(f"INV-{1001 + i},2026-03-{i + 2:02},{100 + i}\n" for i in range(20))
    b = "Ref,Date,Amount\n" + "".join(f"{1001 + i},2026-03-{i + 3:02},{100 + i}\n" for i in range(20))
    cols, res = files(a, b)
    assert cols[:2] == ("Invoice", "Ref") and m.ask(res, "how many match") == "20 of 20 references match."


# ---- fifth independent review, 22 December

def test_a_balance_line_or_a_note_under_the_payments_is_not_a_payment():
    _, res = files("Invoice,Customer,Total\nINV-1,A,100\nINV-2,B,50\nINV-3,C,25\n", "Ref,Customer,Paid\n1,A,100\n2,B,50\n3,C,25\nBalance due,,175\n")
    assert res.total_b == 175 and res.count(m.MATCH) == 3 and res.count(m.ONLY_B) == 0 and "own total" in " ".join(res.notes)
    _, res = files("Ref,Name,Amount\nX1,A,10\nX2,B,20\n", "Ref,Name,Amount\nX1,A,10\nX2,B,20\nExported on 4 October 2026,,\n")
    assert res.count(m.MATCH) == 2 and len(res.table) == 2 and "note under the table" in " ".join(res.notes)
