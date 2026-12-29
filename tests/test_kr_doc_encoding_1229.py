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


def test_old_filing_declared_utf8_but_cp949():
    # 2002~2013년 접수 사업보고서(실조회 확인): 선언은 utf-8, 실제 글은 EUC-KR — 전에는 글자가 바뀌어 '사업의 개요'를 못 찾았음
    raw = _zip("1.xml", '<?xml version="1.0" encoding="utf-8"?><D>'.encode() + ("똠 " + TEXT).encode("cp949") + b"</D>")
    assert TEXT in C._zip_main(raw, "1")


@pytest.mark.parametrize("data", [
    '<?xml version="1.0" encoding="utf-8"?><D>'.encode() + b"\xff\xfe\xff" + b"</D>",   # utf-8도 cp949도 아님
    '<?xml version="1.0" encoding="euc-kr"?><D>'.encode() + b"\xff\xff" + b"</D>",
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
    bad = _zip("20250301000001.xml", '<?xml version="1.0" encoding="utf-8"?>'.encode() + b"\xff\xfe\xff")
    R = C._Run(_DC(bad), None, None)
    assert R.listed_doc("00000001", 2024) == (None, "20250301000001")
    assert R.read_failed == ["20250301000001"]
    good = _zip("20250301000001.xml", f'<?xml version="1.0" encoding="euc-kr"?><D>{TEXT}</D>'.encode("cp949"))
    R2 = C._Run(_DC(good), None, None)
    s, rc = R2.listed_doc("00000001", 2024)
    assert TEXT in s and R2.read_failed == []
    with pytest.raises(DartStop, match="회사 목록"):
        C._corp_list(_DC(_zip("CORPCODE.xml", '<?xml version="1.0" encoding="utf-8"?><r>'.encode() + b"\xff\xfe\xff" + b"</r>")))


@pytest.mark.parametrize("decl", ["euckr", "korean", "windows-949", "KS_C_5601-1987"])
def test_korean_aliases_read_cp949_only_chars(decl):
    raw = _zip("1.xml", f'<?xml version="1.0" encoding="{decl}"?><D>똠방각하 {TEXT}</D>'.encode("cp949"))
    assert "똠방각하" in C._zip_main(raw, "1")


class _AuditDC:
    def __init__(self, raw):
        self.raw, self.docs = raw, 0

    def get(self, endpoint, params, binary=False, **k):
        if endpoint == "list.json":
            return {"status": "000", "list": [{"report_nm": "감사보고서 (2024.12)", "rcept_no": "20250401000009"}]}
        self.docs += 1
        return self.raw


def test_unlisted_failure_is_reported_not_no_data():
    bad = _zip("20250401000009.xml", '<?xml version="1.0" encoding="utf-8"?>'.encode() + b"\xff\xfe\xff")
    dc = _AuditDC(bad)
    R = C._Run(dc, None, None)
    rows, parsed, docs = R.unlisted("00000009", [2023, 2024])     # 2023은 2024 보고서의 전기 열 — 같은 보고서
    assert rows == [] and R.read_failed == ["20250401000009"] and dc.docs == 1
    assert R.read_failed_years["00000009"] == [(2023, "20250401000009"), (2024, "20250401000009")]
    out = C._one(R, "비상장", "00000009", {"corp_name": "가", "induty_code": "204"}, [2023, 2024], "OFS", None, None)
    assert out.startswith("공시 원문 읽기 실패(20250401000009) —") and "읽지 못함" in out


def test_unreadable_business_desc_is_not_a_keyword_miss():
    from korean_tax_calc_mcp.engine.kr_comparables.schema import value
    p = {"business_desc": value(note="사업보고서 원문 읽기 실패(선언된 인코딩으로 풀 수 없음) — 없음이 아니라 읽지 못함")}
    assert C._unreadable(p) and C._kw_hits(p, ["화장품"]) == []
    assert not C._unreadable({"business_desc": value(note="사업의 개요 못 찾음")})


class _AuditListDC:
    def __init__(self, lst, docs):
        self.lst, self.docs = lst, docs

    def get(self, endpoint, params, binary=False, **k):
        if endpoint == "list.json":
            return {"status": "000", "list": self.lst}
        return self.docs[params["rcept_no"]]


def test_unlisted_partial_failure_names_row_year_and_report():
    good = _zip("20230301000001.xml", f'<?xml version="1.0" encoding="utf-8"?><D>{TEXT}</D>'.encode())
    bad = _zip("20250301000002.xml", b'<?xml version="1.0" encoding="utf-8"?><D>\xff\xfe\xff</D>')
    lst = [{"report_nm": "감사보고서 (2022.12)", "rcept_no": "20230301000001"},
           {"report_nm": "감사보고서 (2024.12)", "rcept_no": "20250301000002"}]
    R = C._Run(_AuditListDC(lst, {"20230301000001": good, "20250301000002": bad}), None, None)
    rows, _, _ = R.unlisted("00000010", [2022, 2023, 2024])
    assert [r["year"] for r in rows] == [2022]
    cc = rows[-1]["changed_cells"]
    assert "2023년 행(보고서 20250301000002) 원문 읽기 실패로 빠짐" in cc
    assert "2024년 행(보고서 20250301000002) 원문 읽기 실패로 빠짐" in cc
    assert "2023년 보고서" not in cc
