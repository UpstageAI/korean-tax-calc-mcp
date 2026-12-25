"""경정청구 기한 도구가 신고기한을 스스로 정하는 경우를 넓힘 — 폐업·간이과세자·예정신고기간분, 양도소득세, 소득세 사망·출국, 연결납세.

근거(원문 대조 2026-12-25): 부가가치세법 제49조제1항·제67조제1항(과세기간이 끝난 후 25일, 폐업하면 폐업일이 속한 달의 다음 달 25일),
소득세법 제74조제1항·제2항(사망 — 상속개시일이 속하는 달의 말일부터 6개월)·제4항·제5항(출국 — 출국일 전날),
법인세법 제76조의17제1항(연결사업연도 종료일이 속하는 달의 말일부터 4개월),
국세청 징세과-106(2014.1.24. — 양도소득세 예정신고분 경정청구의 법정신고기한은 제110조제1항의 확정신고기한).
"""
import pytest

from tests._helpers import call_raw, dumps


def claim(**kw):
    return call_raw("refund_claim_deadline", kw)


def due_and_end(r):
    return r["결과"]["법정신고기한"]["법령상"][:10], r["결과"]["법정신고기한"]["적용"][:10], r["결과"]["경정청구_기한"]


def test_existing_calls_keep_their_dates():
    assert due_and_end(claim(tax="법인세", year=2023)) == ("2024-03-31", "2024-04-01", "2029-04-02")
    assert due_and_end(claim(tax="부가가치세", period="2020-1")) == ("2020-07-25", "2020-07-27", "2025-07-28")
    assert due_and_end(claim(due_date="2021-05-31")) == ("2021-05-31", "2021-05-31", "2026-06-01")
    assert "납세의무 성립일" not in claim(due_date="2021-05-31")["결과"]          # 날짜를 직접 넣으면 세목을 몰라 성립일을 내지 않는다


def test_vat_closed_business():
    r = claim(tax="부가가치세", closed_on="2024-08-17")
    assert due_and_end(r) == ("2024-09-25", "2024-09-25", "2029-09-25")
    assert r["결과"]["납세의무 성립일"]["날짜"] == "2024-08-17" and "제5조제3항" in r["결과"]["법정신고기한"]["근거"]
    # 12월 폐업 → 다음 해 1월 25일. 2026-12-10 폐업 → 2027-01-25(월)
    assert due_and_end(claim(tax="부가가치세", closed_on="2026-12-10"))[0] == "2027-01-25"
    assert "제67조제1항" in claim(tax="부가가치세", vat_type="간이", closed_on="2024-08-17")["결과"]["법정신고기한"]["근거"]
    assert "error" in claim(tax="부가가치세", vat_type="예정", closed_on="2024-08-17")
    assert "부가가치세에만" in claim(tax="소득세", year=2023, closed_on="2023-05-01")["error"]


def test_vat_simplified_taxpayer_year_period():
    r = claim(tax="부가가치세", vat_type="간이", period="2023")
    assert due_and_end(r) == ("2024-01-25", "2024-01-25", "2029-01-25") and r["결과"]["납세의무 성립일"]["날짜"] == "2023-12-31"
    # 2025-01-25(토) → 1.27.(임시공휴일)·1.28.~30.(설 연휴) → 1.31.(금)
    assert due_and_end(claim(tax="부가가치세", vat_type="간이", period="2024")) == ("2025-01-25", "2025-01-31", "2030-01-31")
    assert "간이과세자는 vat_type='간이'" in claim(tax="부가가치세", period="2024")["error"]
    assert "error" in claim(tax="부가가치세", vat_type="간이", period="2024-1")


def test_vat_preliminary_period_gives_early_date_and_says_why():
    r = claim(tax="부가가치세", vat_type="예정", period="2024-1")
    assert due_and_end(r) == ("2024-04-25", "2024-04-25", "2029-04-25")
    assert r["결과"]["확정신고기한_기준_5년"] == "2029-07-25"
    assert r["결과"]["납세의무 성립일"] == {"날짜": "2024-03-31", "성립시기": "예정신고기간·예정부과기간이 끝나는 때", "근거": "국세기본법 제21조제3항제3호"}
    note = [x for x in r["판단"] if x["항목"] == "예정신고기간분"][0]["결론"]
    assert "서면-2020-법규기본-6397" in note and "찾지 못함" in note
    r2 = claim(tax="부가가치세", vat_type="예정", period="2024-2")
    assert due_and_end(r2)[0] == "2024-10-25" and r2["결과"]["확정신고기한_기준_5년"] == "2030-01-31"      # 확정신고기한 2025-01-25(토) → 1.31.


def test_capital_gains_uses_final_return_due_date():
    r = claim(tax="양도소득세", year=2024)
    assert due_and_end(r) == ("2025-05-31", "2025-06-02", "2030-06-03")
    assert "징세과-106" in dumps(r["판단"]) and r["결과"]["납세의무 성립일"]["날짜"] == "2024-12-31"
    assert "제21조제3항제2호" in r["결과"]["납세의무 성립일"]["안내"]          # 예정신고납부분은 양도한 달의 말일에 성립


def test_income_tax_death_and_departure():
    r = claim(tax="소득세", special="사망", tax_base_date="2024-03-10")
    assert due_and_end(r) == ("2024-09-30", "2024-09-30", "2029-10-01")       # 2029-09-30은 일요일
    assert r["결과"]["납세의무 성립일"]["날짜"] == "2024-03-10" and r["결과"]["법정신고기한"]["근거"] == "소득세법 제74조제1항"
    prev = claim(tax="소득세", special="사망", tax_base_date="2024-03-10", year=2023)   # 1.1.~5.31. 사망 — 직전 과세기간도 같은 기한
    assert due_and_end(prev)[0] == "2024-09-30" and prev["결과"]["납세의무 성립일"]["날짜"] == "2023-12-31"
    assert prev["결과"]["법정신고기한"]["근거"] == "소득세법 제74조제2항"
    # 직전 과세기간의 6개월 기한은 확정신고를 하지 않고 사망한 때만(제74조제2항) — 이미 신고했으면 5.31.이라는 것을 알린다
    assert "확정신고를 하지 않고" in dumps(prev["판단"]) and "special 없이" in dumps(prev["판단"])
    assert "직전 과세기간분" not in dumps(r["판단"])
    # 경계: 5.31. 사망은 직전 과세기간 특례 대상, 6.1.은 아님
    assert due_and_end(claim(tax="소득세", special="사망", tax_base_date="2024-05-31", year=2023))[0] == "2024-11-30"
    assert "1.1.~5.31." in dumps(claim(tax="소득세", special="사망", tax_base_date="2024-06-01", year=2023))
    assert "1.1.~5.31." in dumps(claim(tax="소득세", special="사망", tax_base_date="2024-07-10", year=2023))
    # 출국: 직전 과세기간분도 출국일 전날(제74조제5항)
    dep_prev = claim(tax="소득세", special="출국", tax_base_date="2024-03-10", year=2023)
    assert due_and_end(dep_prev)[0] == "2024-03-09" and dep_prev["결과"]["법정신고기한"]["근거"] == "소득세법 제74조제5항"
    assert dep_prev["결과"]["납세의무 성립일"]["날짜"] == "2023-12-31"
    r = claim(tax="소득세", special="출국", tax_base_date="2024-09-10")
    assert due_and_end(r) == ("2024-09-09", "2024-09-09", "2029-09-10") and r["결과"]["법정신고기한"]["근거"] == "소득세법 제74조제4항"
    assert "error" in claim(tax="소득세", special="출국")
    assert "error" in claim(tax="소득세", special="출국", tax_base_date="2024-09-10", year=2021)
    assert "소득세에만" in claim(tax="법인세", year=2023, special="사망", tax_base_date="2024-03-10")["error"]


def test_consolidated_corporate_group_four_months():
    r = claim(tax="법인세", year=2023, consolidated=True)
    assert due_and_end(r) == ("2024-04-30", "2024-04-30", "2029-04-30") and r["결과"]["법정신고기한"]["근거"] == "법인세법 제76조의17제1항"
    assert due_and_end(claim(tax="법인세", fiscal_year_end="2024-06-30", consolidated=True))[0] == "2024-10-31"
    assert "법인세에만" in claim(tax="소득세", year=2023, consolidated=True)["error"]


@pytest.mark.parametrize("args,accrual", [
    ({"tax": "법인세", "fiscal_year_end": "2024-03-31"}, "2024-03-31"),
    ({"tax": "소득세", "year": 2023}, "2023-12-31"),
    ({"tax": "부가가치세", "period": "2024-2"}, "2024-12-31"),
    ({"tax": "상속세", "tax_base_date": "2024-02-10"}, "2024-02-10"),
    ({"tax": "증여세", "tax_base_date": "2024-02-10"}, "2024-02-10"),
    ({"tax": "종합부동산세", "year": 2024}, "2024-06-01"),
])
def test_accrual_date_is_reported_when_tax_and_period_are_known(args, accrual):
    assert claim(**args)["결과"]["납세의무 성립일"]["날짜"] == accrual


def test_closure_due_date_on_holiday_and_inputs_that_are_ignored_or_refused():
    # 2026년 11월 폐업 → 12.25.(금, 기독탄신일) → 12.28.(월), 5년 뒤 2031-12-28은 공휴일표 밖(일요일은 넘김)
    r = claim(tax="부가가치세", closed_on="2026-11-10")
    assert due_and_end(r)[:2] == ("2026-12-25", "2026-12-28")
    # 신고기한을 직접 넣으면 새 인자는 쓰지 않는다
    assert due_and_end(claim(due_date="2021-05-31", tax="부가가치세", closed_on="2024-08-17", vat_type="간이")) == ("2021-05-31", "2021-05-31", "2026-06-01")
    # 후발적 경정청구에는 성립일 칸이 없다(안 날부터 3개월)
    late = claim(kind="후발적", event_date="2024-03-10")
    assert "error" not in late and "납세의무 성립일" not in late["결과"]
    # 양도소득세·예정신고기간분 안내
    assert "토지거래허가" in dumps(claim(tax="양도소득세", year=2024)["주의"])
    assert "예정고지" in dumps(claim(tax="부가가치세", vat_type="예정", period="2024-1")["주의"])


def test_preliminary_period_alternative_date_outside_holiday_table_is_flagged():
    # 2022년 2기 예정분: 예정신고기한 기준 2027-10-25(표 안), 확정신고기한 기준 2028-01-25는 공휴일표 밖 — 그 사실을 알린다
    r = claim(tax="부가가치세", vat_type="예정", period="2022-2")
    assert r["결과"]["확정신고기한_기준_5년"] == "2028-01-25" and "2028년은 내장 공휴일표" in dumps(r["주의"])
    # 출국도 직전 과세기간 특례는 5.31.까지 출국한 경우만
    assert "1.1.~5.31." in dumps(claim(tax="소득세", special="출국", tax_base_date="2024-06-01", year=2023))


def test_preliminary_period_note_for_increased_assessment_names_the_cap_not_a_deadline():
    # 증액경정분(제45조의2제1항 단서)의 기한은 '안 날부터 3개월'과 5년 한도 중 이른 날 — 확정신고기한 기준 날짜를 기한처럼 적지 않는다
    r = call_raw("refund_claim_deadline", {"kind": "증액경정", "tax": "부가가치세", "vat_type": "예정", "period": "2024-1", "event_date": "2026-03-10"})
    t = dumps(r["판단"])
    assert r["결과"]["경정청구_기한"] == "2026-06-10" and "한도는 2029-07-25" in t and "기준이면 2029-07-25" not in t
    t = dumps(call_raw("refund_claim_deadline", {"tax": "부가가치세", "vat_type": "예정", "period": "2024-1"})["판단"])
    assert "기준이면 2029-07-25" in t
