"""Hours and Salary side by side: it must ask which one to compare, never pick the one that happens to agree."""
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

HERE = Path(__file__).parent.parent
sys.path.insert(0, str(HERE))
import matcher as m  # noqa: E402

read = lambda t: m.read_file(t.encode(), "x.csv")      # noqa: E731
A = "Staff ID,Hours per week,Salary\nE1,37.5,24000\nE2,37.5,31000\nE3,20,18000\n"
B = A.replace("31000", "31500")


def test_it_does_not_settle_when_two_numbers_could_fit():
    for t in (A, "SKU,Counted,Price\nA1,5,2\nA2,6,3\n", "Staff ID,Hours,Overtime hours\nE1,5,2\nE2,6,3\n"):
        a = read(t)
        assert m.settled(a, m.suggest(a, a)[0]) is None
    assert m.settled(read("Order,VAT,Total\nA1,1,6\nA2,2,12\n"), "Order") == "Total"
    assert m.settled(read("Order,Date,Paid in\nA1,2026-01-01,6\nA2,2026-01-01,12\n"), "Order") == "Paid in"


def test_other_columns_that_differ_are_named():
    a, b = read(A), read(B)
    res = m.match(a, b, "Staff ID", "Staff ID", "Hours per week", "Hours per week")
    assert res.count(m.MATCH) == 3 and res.sign == ""
    assert "Salary is different on 1 of the 3 references" in m.also_differ(a, b, res, "Staff ID", "Staff ID", "Hours per week", "Hours per week")[0]
    assert m.match(a, b, "Staff ID", "Staff ID", "Salary", "Salary").count(m.DIFF) == 1


def test_a_total_under_each_client_is_not_a_reference():
    a = read("Client,Invoice,Amount\nC1,INV-1,5\nC1,INV-2,6\nC1,Total,11\nC2,INV-3,7\nC2,Total,7\n")
    assert len(a) == 3


def test_the_screen_asks():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    def f(t, n):
        class F:
            name = n
            getvalue = staticmethod(lambda: t.encode())
        return F()
    with patch("streamlit.delta_generator.DeltaGenerator.file_uploader", side_effect=lambda label, **k: f(A, "a.csv") if label == "File 1" else f(B, "b.csv")):
        at = AppTest.from_file(str(HERE / "app.py"), default_timeout=60).run()
        assert not at.exception and not at.metric and not at.success
        at.selectbox(key="ask a Staff ID").select("Salary").run()
        assert at.selectbox(key="ask b Staff ID Salary").value == "Salary"
        assert not at.exception and at.metric[1].value == "1" and not at.success
        at.selectbox(key="ask a Staff ID").select("Hours per week").run()
        assert any("Salary is different on 1 of" in w.value for w in at.warning) and "Everything matches." not in [x.value for x in at.success]


def pair(x, y):
    a, b = read(x), read(y)
    ka, kb, va, vb = m.suggest(a, b)
    return a, b, ka, m.match(a, b, ka, kb, m.settled(a, ka) or va, m.settled(b, kb) or vb)


@pytest.mark.parametrize("head", ["No", "ID", "S/N", "#"])
def test_a_row_counter_is_not_the_reference(head):
    _, _, key, r = pair(f"{head},Invoice,Amount\n1,A-1,10\n2,A-2,20\n3,A-3,30\n4,A-4,40\n", f"{head},Invoice,Amount\n1,A-1,10\n2,A-3,30\n3,A-4,40\n")
    assert key == "Invoice" and (r.count(m.MATCH), r.count(m.ONLY_A), r.count(m.DIFF)) == (3, 1, 0)


def test_a_wrong_reference_is_pointed_out():
    a, b = read("Staff no,Order,Amount\nX5,A-1,1\nX6,A-2,2\nX7,A-3,3\n"), read("Staff no,Order,Amount\nX5,A-3,3\nX6,A-1,1\nX7,A-2,2\n")
    r = m.match(a, b, "Staff no", "Staff no", "Amount", "Amount")
    assert any("If Order is the real reference" in x for x in m.also_differ(a, b, r, "Staff no", "Staff no", "Amount", "Amount"))


def test_prices_under_a_penny_are_compared_in_full():
    *_, r = pair("Code,Price each\nA,0.012\nB,0.021\n", "Code,Price each\nA,0.014\nB,0.021\n")
    assert r.count(m.DIFF) == 1 and r.places == 4 and "0.0120" in m.ask(r, "What is the biggest difference?")


def test_a_currency_column_is_used():
    *_, r = pair("Order,Currency,Amount\nA1,USD,5\nA2,GBP,6\n", "Order,Currency,Amount\nA1,GBP,5\nA2,GBP,6\n")
    assert r.count(m.UNCLEAR) == 1 and r.count(m.MATCH) == 1 and r.mixed


def test_minus_amounts_are_explained():
    *_, r = pair("Order,Amount\nA1,5\nA2,6\n", "Order,Amount\nA1,-5\nA2,-6\n")
    assert any("Ignore minus signs" in n for n in r.notes)


def test_a_quantity_is_never_the_reference_and_an_id_is_never_the_amount():
    a, b, key, r = pair("SKU,Location,Qty\n101,Shop,28\n101,Store,15\n102,Shop,13\n102,Store,7\n", "SKU,Location,Qty\n101,Shop,28\n101,Store,14\n102,Shop,13\n102,Store,7\n")
    assert key == "SKU" and (r.count(m.MATCH), r.count(m.DIFF)) == (1, 1)
    a = read("ID,Email,Donated\n201,a@x.com,5\n202,b@x.com,6\n")
    assert m.settled(a, "Email") == "Donated"


def test_two_mistakes_that_cancel_out_are_pointed_out():
    *_, r = pair("SKU,Location,Qty\nP1,Shop,5\nP1,Store,5\nP2,Shop,1\n", "SKU,Location,Qty\nP1,Shop,4\nP1,Store,6\nP2,Shop,1\n")
    assert any("different lines inside it: P1" in n for n in r.notes)


def test_a_whole_pound_price_is_a_number_to_compare():
    for head in ("Job price", "Order cost", "Employee pay", "Ticket price", "Account balance"):
        a = read(f"Job no,{head},Deposit\n1,250,50.00\n2,400,50.00\n3,310,50.00\n")
        assert m.amount_choices(a, "Job no") == [head, "Deposit"] and m.choose(a, a, "Job no", "Job no") is None


def test_a_quantity_is_not_compared_with_a_total():
    a, b = read("PO number,Quantity,Unit price\nP1,3,2.00\nP2,5,4.00\n"), read("PO number,Quantity,Unit price,Line total\nP1,3,2.00,6.00\nP2,5,4.00,20.00\n")
    assert m.choose(a, b, "PO number", "PO number") is None
    assert m.choose(read("PO,Quantity\nP1,3\n"), read("PO,Quantity,Line total\nP1,3,6.00\n"), "PO", "PO") is None


@pytest.mark.parametrize("x,y,said", [
    ("Invoice,Amount,Status\nINV-1,10.50,Paid\nINV-2,20.00,Due\n", "Invoice,Amount,Status\nINV-1,10.50,Paid\nINV-2,20.00,Paid\n", "Status is different on 1 of the 2 references in both files (INV-2: Due and Paid)"),
    ("Order,Product,Quantity,Line total\n1,Mug,2,5.00\n1,Card,1,3.00\n2,Mug,1,2.50\n", "Order,Product,Quantity,Line total\n1,Mug,99,5.00\n1,Card,1,3.00\n2,Mug,1,2.50\n", "Quantity is different on 1 of"),
    ("Order,Date,Total\nA1,2026-03-05,5\nA2,2026-03-15,6\n", "Order,Date,Total\nA1,05/03/2026,5\nA2,16/03/2026,6\n", "Date is different on 1 of")])
def test_every_shared_column_is_compared(x, y, said):
    a, b = read(x), read(y)
    ka, kb = m.suggest(a, b)[:2]
    va, vb = m.choose(a, b, ka, kb) or ("Line total", "Line total")
    r = m.match(a, b, ka, kb, va, vb)
    assert r.count(m.DIFF) == 0 and said in " ".join(m.also_differ(a, b, r, ka, kb, va, vb))
    assert m.also_differ(a, a, m.match(a, a, ka, ka, va, va), ka, ka, va, va) == []


def test_fuel_prices_and_people_called_max():
    *_, r = pair("Site ref,Price per litre\nS1,1.459\nS2,1.402\n", "Site ref,Price per litre\nS1,1.462\nS2,1.402\n")
    assert r.count(m.DIFF) == 1
    assert len(read("Name,Hours\nAnn,30\nBob,40\nMax Reed,40\n")) == 3


def test_days_match_however_they_are_written():
    *_, r = pair("Date,Takings\n2026-03-05,5\n2026-03-15,6\n2026-03-16,7\n", "Date,Paid in\n05/03/2026,5\n15/03/2026,6\n17/03/2026,7\n")
    assert (r.count(m.MATCH), r.count(m.ONLY_A), r.count(m.ONLY_B)) == (2, 1, 1)


def test_two_lists_with_no_numbers():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    x, y = "Name,Email\nAnn,a@x.com\nBob,b@x.com\nCat,c@x.com\n", "Name,Email\nAnn,a@x.com\nCat,c@x.com\n"

    def f(t, n):
        class F:
            name = n
            getvalue = staticmethod(lambda: t.encode())
        return F()
    with patch("streamlit.delta_generator.DeltaGenerator.file_uploader", side_effect=lambda label, **k: f(x if label == "File 1" else y, "a.csv")):
        at = AppTest.from_file(str(HERE / "app.py"), default_timeout=60).run()
    assert not at.exception and [v.value for v in at.metric] == ["2", "0", "1", "0"] and not any("totals agree" in v.value for v in at.markdown)
    assert not m.just_names(read("Ref,Amount\na,x\n"), read("Ref,Amount\na,y\n"), "Ref", "Ref")


def test_names_from_other_programs_are_read():
    a = read("InvoiceNumber,unit_price,order_id\nA1,5,1\n")
    assert list(a.columns)[:3] == ["Invoice Number", "unit price", "order id"]
