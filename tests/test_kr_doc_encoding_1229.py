"""공시 원문(document.xml·corpCode.xml zip) 인코딩 — 선언대로 엄격하게 풀고, 못 풀면 '원문 읽기 실패'로 알린다(합성 자료만)."""
import io
import zipfile

import pytest

from korean_tax_calc_mcp.engine.kr_comparables import candidates as C
from korean_tax_calc_mcp.engine.kr_comparables.dart import DartStop

TEXT = "가. 사업의 개요 - 특수관계자 매출"


def _zip(name, data):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, data)
    return buf.getvalue()


@pytest.mark.parametrize("decl,enc", [("utf-8", "utf-8"), ("UTF-8", "utf-8"), ("euc-kr", "cp949"), ("EUC-KR", "euc-kr"), (None, "utf-8")])
def test_declared_encoding_is_used(decl, enc):
    head = f'<?xml version="1.0" encoding="{decl}"?>' if decl else '<?xml version="1.0"?>'
    raw = _zip("1.xml", (head + f"<D>{TEXT}</D>").encode(enc))
    assert TEXT in C._zip_main(raw, "1")


def test_bom_utf8():
    assert TEXT in C._zip_main(_zip("1.xml", b"\xef\xbb\xbf" + f"<D>{TEXT}</D>".encode()), "1")


@pytest.mark.parametrize("data", [
    '<?xml version="1.0" encoding="utf-8"?><D>'.encode() + TEXT.encode("cp949") + b"</D>",   # 선언은 utf-8, 실제는 EUC-KR
    b'<?xml version="1.0" encoding="no-such-codec"?><D>x</D>',
])
def test_undecodable_raises_read_error_not_replacement(data):
    with pytest.raises(C.DocReadError) as e:
        C._zip_main(_zip("1.xml", data), "1")
    assert str(e.value).startswith("공시 원문 읽기 실패(1.xml)")


class _DC:
    def __init__(self, raw):
        self.raw = raw

    def get(self, endpoint, params, binary=False, **k):
        if endpoint == "list.json":
            return {"list": [{"report_nm": "사업보고서 (2024.12)", "rcept_no": "20250301000001"}]}
        return self.raw


def test_listed_doc_records_failure_and_corp_list_stops():
    bad = _zip("20250301000001.xml", '<?xml version="1.0" encoding="utf-8"?>'.encode() + TEXT.encode("cp949"))
    R = C._Run(_DC(bad), None, None)
    assert R.listed_doc("00000001", 2024) == (None, "20250301000001")
    assert R.read_failed == ["20250301000001"]
    good = _zip("20250301000001.xml", f'<?xml version="1.0" encoding="euc-kr"?><D>{TEXT}</D>'.encode("cp949"))
    R2 = C._Run(_DC(good), None, None)
    s, rc = R2.listed_doc("00000001", 2024)
    assert TEXT in s and R2.read_failed == []
    with pytest.raises(DartStop, match="회사 목록"):
        C._corp_list(_DC(_zip("CORPCODE.xml", '<?xml version="1.0" encoding="utf-8"?><r>'.encode() + TEXT.encode("cp949") + b"</r>")))
