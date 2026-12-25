"""0.82.x — 납세의무 성립일 공용 함수, 국세징수권 소멸시효, 부과제척기간의 기산일 종류.

근거(원문 대조 2026-12-25, 현행 시행본): 국세기본법 제21조(성립시기)·제22조(확정)·제27조(소멸시효)·제28조(중단·정지),
시행령 제12조의3(부과제척기간의 기산일 — 제1항제1호 후문: 중간예납·예정신고기한과 수정신고기한은 과세표준신고기한에 포함되지 않음,
제1항제2호: 종합부동산세·인지세는 성립일, 제2항제3호: 공제세액등 추징은 사유 발생일), 제4조(민법 제161조)·제5조제1항.
"""
from datetime import date

import pytest

from korean_tax_calc_mcp.engine import tax_accrual as A
from tests._helpers import call_raw, dumps


@pytest.mark.parametrize("tax,base,expected,article", [
    ("소득세", "2026-12-31", "2026-12-31", "제21조제2항제1호"),
    ("법인세", "2026-03-31", "2026-03-31", "제21조제2항제1호"),            # 3월 결산
    ("부가가치세", "2026-06-30", "2026-06-30", "제21조제2항제4호"),
    ("부가가치세", "2026-08-17", "2026-08-17", "제21조제2항제4호"),         # 폐업일 = 과세기간 종료일(입력한 대로)
    ("부가가치세 예정신고", "2026-03-31", "2026-03-31", "제21조제3항제3호"),
    ("중간예납", "2026-06-30", "2026-06-30", "제21조제3항제3호"),
    ("예정신고납부 소득세", "2026-08-17", "2026-08-31", "제21조제3항제2호"),  # 발생한 달의 말일
    ("예정신고납부 소득세", "2028-02-10", "2028-02-29", "제21조제3항제2호"),  # 윤년
    ("원천징수", "2027-01-05", "2027-01-05", "제21조제3항제1호"),
    ("상속세", "2026-05-05", "2026-05-05", "제21조제2항제2호"),
    ("증여세", "2026-05-05", "2026-05-05", "제21조제2항제3호"),
    ("인지세", "2026-05-05", "2026-05-05", "제21조제2항제6호"),
    ("종합부동산세", "2026-06-01", "2026-06-01", "제21조제2항제10호"),
    ("무신고·과소신고가산세", "2026-06-01", "2026-06-02", "제21조제2항제11호가목"),   # 기한이 지나는 때
    ("무신고·과소신고가산세", "2025-05-31", "2025-06-03", "제21조제2항제11호가목"),   # 5.31.(토) → 기한 6.2.(월)
    ("원천징수 등 납부지연가산세(3%분)", "2026-06-10", "2026-06-11", "제21조제2항제11호마목"),
    ("납부지연가산세(일수분)", "2026-06-01", "2026-06-03", "제21조제2항제11호나목"),  # 6.2. 하루치가 6.2.이 지난 때(6.3. 0시) 성립
    ("납부지연가산세(일수분)", "2025-05-31", "2025-06-04", "제21조제2항제11호나목"),  # 기한 6.2.(월) → 첫날 6.3. → 6.4. 0시
])
def test_accrual_date_by_tax(tax, base, expected, article):
    r = call_raw("tax_accrual_date", {"tax": tax, "base_date": base})
    assert r["결과"]["성립일"] == expected and r["근거"] == f"국세기본법 {article}", r


def test_accrual_rejects_wrong_base_and_names_every_tax():
    assert "6월 1일" in call_raw("tax_accrual_date", {"tax": "종합부동산세", "base_date": "2026-12-01"})["error"]
    for tax in A.tax_kinds():                           # 세목 전부가 성립일과 확정 방식을 낸다
        base = date(2026, 6, 1)
        r = A.accrual(tax, base)
        assert r["성립일"] and r["확정"]["방식"] and r["확정"]["근거"].startswith("국세기본법 제22조"), tax


def test_confirmation_modes():
    assert A.confirmation("부가가치세")["방식"] == "신고로 확정"
    assert A.confirmation("상속세")["방식"] == "정부 결정으로 확정" and A.confirmation("증여세")["근거"] == "국세기본법 제22조제3항"
    for tax, ho in (("인지세", "제1호"), ("원천징수", "제2호"), ("납세조합 징수 소득세", "제3호")):
        c = A.confirmation(tax)
        assert c["방식"] == "성립과 동시에 확정" and c["근거"] == f"국세기본법 제22조제4항{ho}"
    assert "신고" in A.confirmation("종합부동산세")["방식"] and "제16조제3항" in A.confirmation("종합부동산세")["설명"]
    assert "소득세는 제22조제4항에 없어" in A.confirmation("중간예납")["설명"]
    # 지정납부기한 후의 가산세만 자동 확정(제22조제4항제5호) — 법정납부기한이 지날 때 한 번 생기는 3%분은 아니다
    assert A.confirmation("납부지연가산세(일수분)")["방식"] == "지정납부기한 뒤의 분만 성립과 동시에 확정"
    assert A.confirmation("원천징수 등 납부지연가산세(3%분)")["방식"] == "정부 결정으로 확정"


def test_accrual_notes_rolled_due_and_years_outside_holiday_table():
    r = A.accrual("납부지연가산세(일수분)", date(2025, 5, 31))
    assert "제5조제1항" in r["판단"][0] and "2025-06-02" in r["판단"][0]
    assert "내장 공휴일표" in dumps(A.accrual("무신고·과소신고가산세", date(2030, 5, 31))["판단"])


# ── 소멸시효 ─────────────────────────────────────────────────────────────────────

def presc(**kw):
    return call_raw("collection_prescription", kw)


def test_prescription_period_and_start():
    r = presc(tax_amount=30_000_000, start="고지", due="2021-03-31")["결과"]
    assert (r["시효기간(년)"], r["기산일"][:10], r["완성일"]) == (5, "2021-04-01", "2026-03-31")
    r = presc(tax_amount=500_000_000, start="고지", due="2021-03-31")["결과"]         # 5억원 '이상'
    assert (r["시효기간(년)"], r["완성일"]) == (10, "2031-03-31")
    assert presc(tax_amount=499_999_999, start="고지", due="2021-03-31")["결과"]["시효기간(년)"] == 5
    # 신고분: 법정 신고납부기한 2025-05-31(토) → 6.2.(월)이 기한, 다음 날 6.3.부터 5년 → 2030-06-02(일) → 6.3.(월)
    r = presc(tax_amount=10_000_000, start="신고", due="2025-05-31")
    assert (r["결과"]["기산일"][:10], r["결과"]["완성일"], r["결과"]["완성일(역법)"][:10]) == ("2025-06-03", "2030-06-03", "2030-06-02")
    assert "제27조제1항" in r["근거"] and "제3항제1호" in r["근거"]


def test_prescription_interruption_restarts_and_suspension_extends():
    r = presc(tax_amount=30_000_000, start="고지", due="2021-03-31", interruptions=[{"kind": "독촉", "until": "2021-04-30"}])["결과"]
    assert (r["새 기산일(중단 반영)"][:10], r["완성일"]) == ("2021-05-01", "2026-04-30")
    # 압류가 2024-08-15에 해제 → 다음 날부터 새로 5년. 앞선 독촉은 더 이른 날이라 영향 없음
    r = presc(tax_amount=30_000_000, start="고지", due="2021-03-31",
              interruptions=[{"kind": "압류", "until": "2024-08-15"}, {"kind": "독촉", "until": "2021-04-30"}])["결과"]
    assert (r["새 기산일(중단 반영)"][:10], r["완성일(역법)"][:10]) == ("2024-08-16", "2029-08-15")
    # 정지 2022-01-01~2022-12-31(365일)만큼 뒤로: 2026-03-31 + 365일 = 2027-03-31
    r = presc(tax_amount=30_000_000, start="고지", due="2021-03-31",
              suspensions=[{"kind": "국외 6개월 이상 체류", "start": "2022-01-01", "end": "2022-12-31"}])["결과"]
    assert (r["정지 일수"], r["완성일"]) == (365, "2027-03-31")
    # 겹치는 정지는 한 번만, 기산일 전·완성일 뒤의 정지는 세지 않음
    r = presc(tax_amount=30_000_000, start="고지", due="2021-03-31", suspensions=[
        {"kind": "분납기간", "start": "2022-01-01", "end": "2022-06-30"},
        {"kind": "국외 6개월 이상 체류", "start": "2022-04-01", "end": "2022-12-31"},
        {"kind": "연부연납기간", "start": "2020-01-01", "end": "2020-12-31"},
        {"kind": "압류·매각 유예", "start": "2030-01-01", "end": "2030-12-31"}])["결과"]
    assert (r["정지 일수"], r["완성일"]) == (365, "2027-03-31")


def test_prescription_input_errors():
    assert "error" in presc(tax_amount=1, start="고지", due="2015-12-31")
    assert "error" in presc(tax_amount=1, start="고지", due="2021-03-31", interruptions=[{"kind": "독촉", "until": "2021-03-01"}])
    # 고지서 납부기한 당일에 끝난 사유는 기산일(다음 날) 전 — 중단으로 세지 않는다
    assert "error" in presc(tax_amount=1, start="고지", due="2021-03-31", interruptions=[{"kind": "납부고지", "until": "2021-03-31"}])
    assert "error" not in presc(tax_amount=1, start="고지", due="2021-03-31", interruptions=[{"kind": "독촉", "until": "2021-04-01"}])


def test_suspension_starting_between_calendar_end_and_rolled_end_counts():
    # 고지 납부기한 2021-05-01 → 기산 5.2. → 역법상 말일 2026-05-01(금, 근로자의 날은 제161조 대상 아님) … 토요일 말일 사례로 확인:
    # 납부기한 2020-05-30 → 기산 5.31. → 5년 말일 2025-05-30(금). 납부기한 2020-05-31 → 말일 2025-05-31(토) → 완성 6.2.(월)
    base = presc(tax_amount=1, start="고지", due="2020-05-31")["결과"]
    assert (base["완성일(역법)"][:10], base["완성일"]) == ("2025-05-31", "2025-06-02")
    # 6.1.(일)부터 10일 정지: 아직 완성 전이라 센다 — 6.2.에서 10일 뒤 6.12.
    r = presc(tax_amount=1, start="고지", due="2020-05-31",
              suspensions=[{"kind": "국외 6개월 이상 체류", "start": "2025-06-01", "end": "2025-06-10"}])["결과"]
    assert (r["정지 일수"], r["완성일"]) == (10, "2025-06-12")
    # 6.3.에 시작한 정지는 완성 뒤 — 세지 않는다
    r = presc(tax_amount=1, start="고지", due="2020-05-31",
              suspensions=[{"kind": "국외 6개월 이상 체류", "start": "2025-06-03", "end": "2025-06-10"}])["결과"]
    assert (r["정지 일수"], r["완성일"]) == (0, "2025-06-02")
    with pytest.raises(Exception):
        presc(tax_amount=1, start="부과", due="2021-03-31")


# ── 부과제척기간의 기산일 ─────────────────────────────────────────────────────────

def lim(**kw):
    return call_raw("assessment_limitation", kw)


def test_limitation_default_is_unchanged():
    r = lim(due_date="2025-05-31")
    assert r["결과"] == {"제척기간(년)": 5, "법정신고기한(적용)": "2025-06-02(월)",
                        "기산일": "법정신고기한 다음 날(국세기본법 시행령 제12조의3①1호) — 2025-06-03(화)",
                        "만료일": "2030-06-03", "만료일(역법)": "2030-06-02(일)"}
    assert not any(x["항목"] == "기한 종류 확인" for x in r.get("판단", []))


@pytest.mark.parametrize("due,final", [("2026-04-25", "2026-07-25"), ("2026-10-25", "2027-01-25"),
                                       ("2026-11-30", "2027-05-31"), ("2026-08-31", "2027-03-31")])
def test_limitation_flags_dates_that_look_like_interim_due_dates(due, final):
    r = lim(due_date=due)
    flag = [x for x in r["판단"] if x["항목"] == "기한 종류 확인"]
    assert flag and final in flag[0]["결론"] and "제12조의3제1항제1호 후문" in flag[0]["근거"]
    assert "예정신고기한" in dumps(r["주의"])
    assert not [x for x in lim(due_date=due, withholding=True).get("판단", []) if x["항목"] == "기한 종류 확인"]   # 원천징수 납부기한은 해당 없음


def test_limitation_from_accrual_date_and_clawback_event():
    # 종합부동산세(고지분): 성립일 2026-06-01 그날부터 5년 → 2031-05-31(토) → 2031-06-02(월)
    r = lim(due_date="2026-06-01", start="성립일")
    assert (r["결과"]["만료일(역법)"][:10], r["결과"]["만료일"]) == ("2031-05-31", "2031-06-02") and r["근거"].endswith("시행령 제12조의3①2호")
    assert r["결과"]["기산일"].endswith("2026-06-01(월)")
    # 신고기한으로 넣으면 다음 날부터라 하루 늦다 — 두 방식이 다르다는 것
    assert lim(due_date="2026-06-01")["결과"]["만료일(역법)"][:10] == "2031-06-01"
    # 감면 추징: 사유 발생일 2024-09-10부터 5년 → 2029-09-09(일) → 9.10.(월)
    r = lim(due_date="2024-09-10", start="추징사유발생일")
    assert (r["결과"]["만료일(역법)"][:10], r["결과"]["만료일"]) == ("2029-09-09", "2029-09-10") and r["근거"].endswith("시행령 제12조의3②3호")
    assert "error" in lim(due_date="2026-06-01", start="성립일", case="무신고")
    assert "error" in lim(due_date="2026-06-01", start="성립일", withholding=True)


def test_limitation_uses_shared_accrual_function():
    # 12월 결산 법인의 2018 사업연도(신고기한 2019-03-31): 성립일 2018-12-31 → 역외거래 가산 없음(법률 제16097호 부칙 제10조)
    assert "error" in lim(due_date="2019-03-31", offshore=True)
    by_tax = lim(due_date="2019-03-31", offshore=True, tax="법인세", accrual_base="2018-12-31")
    by_date = lim(due_date="2019-03-31", offshore=True, accrued_on="2018-12-31")
    assert by_tax["결과"]["제척기간(년)"] == by_date["결과"]["제척기간(년)"] == 5 and by_tax["결과"]["납세의무 성립일"] == "2018-12-31"
    # 3월 결산 법인의 2019.3.31. 종료 사업연도(신고기한 2019-06-30): 2019.1.1. 이후 성립 → 7년
    assert lim(due_date="2019-06-30", offshore=True, tax="법인세", accrual_base="2019-03-31")["결과"]["제척기간(년)"] == 7
    assert "서로 다름" in lim(due_date="2019-03-31", offshore=True, tax="법인세", accrual_base="2018-12-31", accrued_on="2018-06-30")["error"]
    assert "종합부동산세·인지세만" in lim(due_date="2026-06-01", start="성립일", tax="소득세", accrual_base="2026-06-01")["error"]
    assert "함께" in lim(due_date="2019-03-31", tax="법인세")["error"]
    assert "앞설 수 없음" in lim(due_date="2019-03-31", tax="법인세", accrual_base="2019-12-31")["error"]
