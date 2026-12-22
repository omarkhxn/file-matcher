"""Runs the real screen: the example, every suggested question, and odd files. Any error box from Python fails the test."""
from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = str(Path(__file__).parent.parent / "app.py")
FILES = [b"Ref,Amount\na,1\nb,x\n", b"Ref,Amount\n", b"", b"Ref\na\n", b"\x00\xff", b"[1,2]", "Ref,Cost\nA,£1,200\n".encode(), b"Title\n\nRef,B,C\n1,2,3\n1,2,3\n$,=1+1,\n",
         b"Shop,Note,Note,,Total\nA,x,y,,1\nB,p,q,,2\n", b"Shop,Note\nA,one\x0btwo\nB,ok\n", b"a,b\r1,2\r", b"Ref,Amount\n" + b"".join(b"r%d,%d\n" % (i, i) for i in range(1500))]


def test_example_and_every_suggested_question():
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.button[0].click().run()
    assert not at.exception and at.metric
    for i in range(1, len(at.button)):
        at.button[i].click().run()
        assert not at.exception and at.info
    for sb in range(len(at.selectbox)):
        for o in list(at.selectbox[sb].options):
            at.selectbox[sb].select(o).run()
            assert not at.exception, o


@pytest.mark.parametrize("data", FILES)
@pytest.mark.parametrize("name", ["f.csv", "f.json", "f.xlsx", "f.txt"])
def test_odd_files_get_a_result_or_a_plain_message(data, name):
    class F:
        getvalue = staticmethod(lambda: data)
    F.name = name
    with patch("streamlit.delta_generator.DeltaGenerator.file_uploader", return_value=F()), patch("streamlit.file_uploader", return_value=F()):
        at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception, at.exception
    assert at.error or at.metric or any("Which numbers" in x.value for x in at.subheader)
