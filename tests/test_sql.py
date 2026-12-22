"""The SQL gives the same answers as the matcher."""
import os
import sys
from pathlib import Path

import pytest

duckdb = pytest.importorskip("duckdb")
HERE = Path(__file__).parent.parent
sys.path.insert(0, str(HERE))
import matcher as m  # noqa: E402


def answers(file):
    here = os.getcwd()
    os.chdir(HERE)
    try:
        text = "\n".join(x for x in (HERE / file).read_text().splitlines() if not x.startswith("--"))
        con, out = duckdb.connect(), []
        for stmt in [x for x in text.split(";") if x.strip()]:
            got = con.execute(stmt).fetchall()
            if not stmt.strip().startswith("CREATE"):
                out.append(got)
        return out
    finally:
        os.chdir(here)


def test_sql_and_matcher_agree():
    out = answers("sql/match.sql")
    a, b = (m.read_file((HERE / "examples" / f).read_bytes(), f) for f in ("shop_sales.csv", "bank_payments.csv"))
    r = m.match(a, b, *m.suggest(a, b))
    t = r.table
    assert dict(out[0]) == {g: r.count(g) for g in (m.MATCH, m.DIFF, m.ONLY_A, m.ONLY_B)}
    assert [x[0] for x in out[1]] == sorted(t[t["Result"] == m.ONLY_A]["Reference"])
    assert {x[0]: x[3] for x in out[2]} == dict(zip(t[t["Result"] == m.DIFF]["Reference"], t[t["Result"] == m.DIFF]["Difference"]))
    assert sum(x[1] for x in out[3]) == r.total_a - r.total_b
