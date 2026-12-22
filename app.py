"""The screen for the File Matcher. The matching rules are in matcher.py."""
from pathlib import Path

import streamlit as st

import matcher as m
from readers import TYPES

EX = Path(__file__).parent / "examples"
st.set_page_config(page_title="File Matcher", page_icon="🔗", layout="centered")
st.title("File Matcher")
st.write("Put in two lists that should agree, like sales and bank payments. See what's missing and what's different.")

c1, c2 = st.columns(2)
f1 = c1.file_uploader("File 1", type=TYPES)
f2 = c2.file_uploader("File 2", type=TYPES)
if st.button("Try it with an example"):
    st.session_state.example = True
if f1 or f2:
    st.session_state.example = False
if st.session_state.get("example"):
    one, two = ((EX / n).read_bytes() for n in ("shop_sales.csv", "bank_payments.csv"))
    n1, n2 = "shop_sales.csv", "bank_payments.csv"
    st.caption("Example: a made up shop's card and PayPal sales for September and October, against its bank payments.")
elif f1 and f2:
    one, two, n1, n2 = f1.getvalue(), f2.getvalue(), f1.name, f2.name
else:
    st.stop()

# every new file starts with nothing answered: a choice made for the last file must not be carried over
if st.session_state.get("seen") != (mark := hash((n1, one, n2, two))):
    st.session_state.seen, st.session_state.turn = mark, st.session_state.get("turn", 0) + 1


def K(key: str) -> str:
    tab = (globals().get("t1") or "") + (globals().get("t2") or "")                    # another sheet of the same workbook starts fresh too
    return key + (f" #{st.session_state.turn}" if st.session_state.turn > 1 else "") + (f" [{tab}]" if tab else "")


try:
    s1, s2 = m.sheet_names(one, n1), m.sheet_names(two, n2)
    t1 = c1.selectbox("Which sheet in file 1?", s1, index=None, placeholder="Choose a sheet", key=K("s1")) if len(s1) > 1 else None
    t2 = c2.selectbox("Which sheet in file 2?", s2, index=None, placeholder="Choose a sheet", key=K("s2")) if len(s2) > 1 else None
    if len(s1) > 1 and t1 is None or len(s2) > 1 and t2 is None:
        st.stop()
    a, b = m.read_file(one, n1, t1), m.read_file(two, n2, t2)
    if a.empty or b.empty:
        raise ValueError("One of the files has headings but no rows.")
    ka, kb, va, vb = m.suggest(a, b)
except ValueError as e:
    st.error(str(e))
    st.stop()
except Exception:
    st.error("I couldn't read one of these files. Open it, save it as .xlsx or .csv, and try again.")
    st.stop()

A, B = [c for c in a.columns if c != "_row"], [c for c in b.columns if c != "_row"]
names_only = m.just_names(a, b, ka, kb)
if names_only:
    a[m.PRESENT], b[m.PRESENT] = 1, 1
    A, B, va, vb = [*A, m.PRESENT], [*B, m.PRESENT], m.PRESENT, m.PRESENT
    st.info("There are no numbers in these lists, so I checked who or what is in each one.")
elif sure := m.choose(a, b, ka, kb):
    va, vb = sure
elif m.amount_choices(a, ka) and m.amount_choices(b, kb):
    st.subheader("Which numbers should I compare?")
    st.write("Pick the column that should be the same in both files.")
    p, q = st.columns(2)
    can_a, can_b = m.amount_choices(a, ka), m.amount_choices(b, kb)
    va = p.selectbox("Column in file 1", can_a, index=0 if len(can_a) == 1 else None, placeholder="Choose one", key=K(f"ask a {ka}"))
    vb = q.selectbox("Column in file 2", can_b, index=can_b.index(va) if va in can_b else 0 if len(can_b) == 1 else None, placeholder="Choose one", key=K(f"ask b {kb} {va}"))
    if va is None or vb is None:
        st.stop()

with st.expander("Which columns are being compared"):
    p, q = st.columns(2)
    ka = p.selectbox("Reference in file 1", A, A.index(ka), key=K("ka"))
    va = p.selectbox("Amount in file 1", A, A.index(va), key=K(f"va {va}"))
    kb = q.selectbox("Reference in file 2", B, B.index(kb), key=K("kb"))
    vb = q.selectbox("Amount in file 2", B, B.index(vb), key=K(f"vb {vb}"))
    allow = st.number_input("Ignore differences up to", 0.0, 1000.0, 0.0, 0.01, key=K("allow"))
    plus = st.checkbox("Ignore minus signs", key=K("plus"))
if ka == va or kb == vb:
    st.error("The reference and the amount can't be the same column. Pick two different ones just above.")
    st.stop()
if plus:
    for d_, col in ((a, va), (b, vb)):
        d_[col] = [v if (n := m.money(v, 6)) is None or n >= 0 else str(v).replace("-", "").replace("(", "").replace(")", "") if isinstance(v, str) else abs(v) for v in d_[col]]
res = m.match(a, b, ka, kb, va, vb, f"{allow:.2f}")

if not res.count(m.MATCH) and not res.count(m.DIFF) and not res.count(m.UNCLEAR):
    st.warning("None of the references are in both files. Check the right columns are being compared, just above.")
st.write(f"Comparing **{ka}** with **{kb}**, and **{va}** with **{vb}**.".replace("$", "\\$"))
groups = [m.MATCH, m.DIFF, m.ONLY_A, m.ONLY_B] + ([m.UNCLEAR] if res.count(m.UNCLEAR) else [])
for col, g in zip(st.columns(len(groups)), groups):
    col.metric(g, f"{res.count(g):,}")
gap = res.total_a - res.total_b
S = res.sign.replace("$", "\\$")
if names_only:
    st.write(f"File 1 has **{res.total_a:,.0f}** lines and file 2 has **{res.total_b:,.0f}**.")
elif not res.mixed:
    st.write(f"File 1 adds up to **{S}{res.total_a:,.{res.places}f}** and file 2 to **{S}{res.total_b:,.{res.places}f}**. " +
             ("The totals agree." if gap == 0 else f"File 1 is **{S}{abs(gap):,.{res.places}f} {'more' if gap > 0 else 'less'}**, and the lines below explain all of it."))

st.subheader("Ask about these files")
for col, e in zip(st.columns(2) + st.columns(2), m.EXAMPLES):
    if col.button(e, width="stretch"):
        st.session_state[K("q")] = e
q = st.text_input("Your question", key=K("q"), placeholder="What is missing from file 2?", label_visibility="collapsed")
if q:
    st.info(m.ask(res, q).replace("$", "\\$"))

t = res.table.drop(columns="_gap").copy()
for c in ("File 1 amount", "File 2 amount", "Difference"):
    t[c] = ["" if v is None else f"{'-' if v < 0 else ''}{res.sign}{abs(v):,.{res.places}f}" for v in t[c]]
others = m.also_differ(a, b, res, ka, kb, va, vb)
for n in others:
    st.warning(n.replace("$", "\\$"))
look, every = st.tabs(["To look at", "Everything"])
bad = t[t["Result"] != m.MATCH].sort_values("Result", kind="stable")
if len(bad):
    look.dataframe(bad, hide_index=True, width="stretch")
else:
    look.success("Both lists have the same names in them." if names_only else f"Every line matches on {va}.".replace("$", "\\$"))
every.dataframe(t, hide_index=True, width="stretch")
for n in res.notes:
    st.info(n)
st.download_button("Download the results in Excel", m.to_excel(res), "match_results.xlsx", type="primary")
st.caption("Made by Omar Khan with AI (Claude). Your files stay on your own computer.")
