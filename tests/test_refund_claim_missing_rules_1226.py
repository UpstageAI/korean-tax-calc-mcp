"""경정청구 기한 — 조문에 있는데 빠져 있던 것(국세기본법 제45조의2, 법률 제19189호 부칙 제5조, 법률 제20611호 부칙 제6조)."""
from tests._helpers import call_raw


def R(**kw):
    return call_raw("refund_claim_deadline", kw)


def test_increase_notice_after_five_year_cap_gives_no_date():
    # 소득세 2019년분: 신고기한 2020.6.1.(5.31. 일) → 5년 한도 2025.6.2.(6.1. 일). 통지 2025.8.1.은 한도 뒤
    r = R(kind="증액경정", tax="소득세", year=2019, event_date="2025-08-01")
    assert "결과" not in r and "5년 이내로 한정" in r["error"] and "2025-06-02" in r["error"]
    ok = R(kind="증액경정", tax="소득세", year=2019, event_date="2025-05-01")["결과"]      # 한도 안에서 받은 통지 — 한도일까지
    assert ok["경정청구_기한"] == "2025-06-02"
    assert R(kind="증액경정", tax="소득세", year=2019, event_date="2025-06-02")["결과"]["경정청구_기한"] == "2025-06-02"   # 한도일 당일 통지


def test_holding_tax_assessed_needs_five_years_alive_on_2023():
    for y in (2016, 2017):                                          # 납부기한 후 5년이 2023.1.1. 전에 끝남
        r = R(tax="종합부동산세", year=y)
        assert "결과" not in r and "부칙 제5조제3항" in r["error"]
    ok = R(tax="종합부동산세", year=2018)                           # 2018.12.15.(토) → 12.17. → 2023.12.17.(일) → 12.18.
    assert ok["결과"]["경정청구_기한"] == "2023-12-18" and "제6항" in str(ok["근거"])
    filed = R(tax="종합부동산세", year=2017, holding_tax_filed=True)     # 신고한 경우는 제1항 — 전과 같은 날
    assert filed["결과"]["경정청구_기한"] == "2022-12-15" and "제6항" not in str(filed["근거"])
    old = R(kind="후발적", tax="종합부동산세", year=2018, event_date="2022-06-01")       # 제6항 준용 대상은 아님 — 단정하지 않고 판단으로
    row = next(p for p in old["판단"] if p["항목"] == "종합부동산세 고지분")
    assert old["결과"]["경정청구_기한"] == "2022-09-01" and "제6항 준용으로는 대상이 아님" in row["결론"] and "결정을 받은 자" in row["결론"]
    assert "5년(2022-12-15)" in next(p for p in R(kind="후발적", tax="종합부동산세", year=2017, event_date="2023-06-01")["판단"] if p["항목"] == "종합부동산세 고지분")["결론"]
    inc = R(kind="증액경정", tax="종합부동산세", year=2018, event_date="2022-05-02")       # 90일이 2023.1.1. 전에 끝남 — 제6항 시행 전
    assert "결과" not in inc and "2023.1.1. 시행" in inc["error"]
    assert R(kind="증액경정", tax="종합부동산세", year=2018, event_date="2022-11-01")["결과"]["경정청구_기한"] == "2023-01-30"
    f = R(tax="종합부동산세", year=2018, holding_tax_filed=True)["결과"]["법정신고기한"]["근거"]
    assert "제6항" not in f and "제1항" in f
    new = R(kind="후발적", tax="종합부동산세", year=2018, event_date="2023-06-01")
    assert new["결과"]["경정청구_기한"] == "2023-09-01" and "대상이 아님" not in str(new["판단"]) and any(p["항목"] == "종합부동산세 고지분" for p in new["판단"])
    assert "입력 오류" in R(tax="소득세", year=2020, holding_tax_filed=True)["error"]


def test_carryforward_credit_special_until_end_of_2025():
    plain = R(tax="법인세", year=2018)
    assert plain["결과"]["경정청구_기한"] == "2024-04-01" and any("carryforward_credit" in w for w in plain["주의"])
    r = R(tax="법인세", year=2018, carryforward_credit=True)
    assert r["결과"]["경정청구_기한"] == "2025-12-31" and r["결과"]["통상_5년_기한"] == "2024-04-01" and "부칙 제6조" in str(r["근거"])
    late = R(tax="법인세", year=2022, carryforward_credit=True)      # 5년 기한이 2025.12.31. 뒤 — 특례가 늦추지 않음
    assert late["결과"]["경정청구_기한"] == R(tax="법인세", year=2022)["결과"]["경정청구_기한"]
    assert "입력 오류" in R(kind="후발적", event_date="2025-03-01", carryforward_credit=True)["error"]
    assert "입력 오류" in R(tax="부가가치세", period="2019-1", carryforward_credit=True)["error"]


def test_withholding_and_subject_and_event_notes():
    w = R(tax="원천징수", due_date="2021-02-10")
    assert "제5항" in str(w["근거"]) and any("지급명세서" in x and "비거주자" in x for x in w["주의"])
    assert any("기한후과세표준신고서" in x for x in R(tax="소득세", year=2020)["주의"])
    assert any("제45조의2제3항" in x for x in R(tax="소득세", year=2020)["주의"])
    ev = R(kind="후발적", due_date="2025-03-31", event_date="2024-06-01")
    assert any(p["항목"] == "사유 발생 시점" for p in ev["판단"])
    fine = R(kind="후발적", due_date="2025-03-31", event_date="2025-06-01")
    assert not any(p["항목"] == "사유 발생 시점" for p in fine["판단"])
    assert "2023.1.1. 이후 결정이 확정" in str(fine["판단"]) and "종전 제4호" in str(fine["판단"])
    assert any("세목(tax)을 넣지 않음" in x for x in fine["주의"]) and not any("세목(tax)을 넣지 않음" in x for x in w["주의"])


def test_2027_dates_carry_amendment_note():
    assert any("법률 제22143호" in x for x in R(tax="소득세", year=2026)["주의"])
    assert not any("법률 제22143호" in x for x in R(tax="소득세", year=2019)["주의"])
