"""2027 귀속·과세연도 경계 — 조세특례제한법(법률 제22152호, 2026.12.22. 공포·2027.1.1. 시행) 2차.

월세액 세액공제(제95조의2): 한도 1천만원 → 1천400만원(부칙 제55조 — 시행 전 지급분은 종전), 청년 17%(제1항제2호)는 대통령령 공포 전.
중소기업 특별세액감면(제7조): 감면 비율 재편(이 도구의 여섯 구분은 율이 같음), 부칙 제2조① 시행 이후 개시 과세연도부터.
"""
import json

import pytest

from tests._helpers import call

VERIFIED = "2026-12-24"


def text(x):
    return json.dumps(x, ensure_ascii=False)


def rent(**kw):
    inputs = {"year": 2027, "gross_pay": 60_000_000, "comprehensive_income": 50_000_000, "annual_rent": 15_000_000,
              "homeless_household": True, "eligible_claimant": True, "eligible_dwelling_type": True, "exclusive_area": 85,
              "standard_value": 300_000_000, "address_matches": True, "eligible_contract_holder": True,
              "attached_land_within_limit": True}
    return call("rent_tax_credit", {**inputs, **kw})


def test_rent_limit_is_10m_for_2026_and_14m_for_2027():
    r26, r27 = rent(year=2026), rent()
    assert r26["결과"]["공제대상월세액"] == 10_000_000 and r26["결과"]["월세액세액공제"] == 1_500_000
    assert r27["결과"]["공제대상월세액"] == 14_000_000 and r27["결과"]["월세액세액공제"] == 2_100_000
    assert r27["결과"]["법정월세액한도"] == 14_000_000
    assert "법률 제22152호" in text(r27["근거"]) and "부칙 제55조" in text(r27["근거"])
    assert VERIFIED in text(r27["대조"]) and "대조" not in r26
    assert "법률 제22152호" not in text(r26["근거"])


@pytest.mark.parametrize(("rent_paid", "eligible"), [(13_999_999, 13_999_999), (14_000_000, 14_000_000), (14_000_001, 14_000_000)])
def test_rent_limit_boundary_2027(rent_paid, eligible):
    assert rent(annual_rent=rent_paid)["결과"]["공제대상월세액"] == eligible


def test_rent_rates_2027_same_income_thresholds():
    assert rent(gross_pay=55_000_000, comprehensive_income=45_000_000)["결과"]["공제율"] == 0.17
    assert rent(gross_pay=55_000_001, comprehensive_income=45_000_000)["결과"]["공제율"] == 0.15
    assert rent(gross_pay=80_000_001)["결과"]["요건충족"] is False


def test_youth_rate_is_blocked_only_when_it_decides_the_rate():
    # 소득 기준으로 이미 17%면 청년 여부가 결과를 바꾸지 않는다 — 계산
    r = rent(gross_pay=50_000_000, comprehensive_income=40_000_000, youth=True)
    assert r["결과"]["공제율"] == 0.17
    # 소득 기준 밖이면 청년 범위(대통령령)가 율을 정한다 — 계산하지 않고 사유를 알림
    blocked = rent(youth=True)
    assert "결과" not in blocked and "대통령령" in text(blocked) and VERIFIED in text(blocked)
    # 청년이 아니라고 넣으면 15%, 청년 17% 안내가 붙는다
    assert rent()["결과"]["공제율"] == 0.15 and "청년" in text(rent()["주의"])
    # 2026 귀속에는 청년 규정이 없다
    assert "결과" not in rent(year=2026, youth=True)


def test_spouse_extra_shares_14m_limit_in_2027():
    r = rent(head_claimed_rent=9_000_000, spouse_conditions_met=True, annual_rent=8_000_000)
    assert r["결과"]["적용월세액한도"] == 5_000_000 and r["결과"]["공제대상월세액"] == 5_000_000
    r26 = rent(year=2026, head_claimed_rent=9_000_000, spouse_conditions_met=True, annual_rent=8_000_000)
    assert r26["결과"]["적용월세액한도"] == 1_000_000


def test_rent_2028_out_of_range():
    with pytest.raises(Exception):
        rent(year=2028)


def sme(year, size, capital, group, tax=100_000_000, base=1_000_000_000, **kw):
    return call("sme_special_tax_reduction", {"year": year, "size": size, "hq_in_capital_area": capital, "industry_group": group,
                                              "tax": tax, "taxable_base": base, **kw})


@pytest.mark.parametrize(("size", "capital", "group", "rate"), [
    ("소기업", True, "도매업등", 0.10),            # 가목
    ("소기업", True, "그 밖의 감면 업종", 0.20),   # 나목
    ("소기업", False, "도매업등", 0.10),           # 라목1)
    ("중기업", False, "도매업등", 0.05),           # 라목2)
    ("소기업", False, "그 밖의 감면 업종", 0.30),  # 마목1)
    ("중기업", False, "그 밖의 감면 업종", 0.15),  # 마목2)
    ("중기업", True, "도매업등", 0.0),
    ("중기업", True, "그 밖의 감면 업종", 0.0),
])
def test_sme_rates_2027(size, capital, group, rate):
    r27, r26 = sme(2027, size, capital, group), sme(2026, size, capital, group)
    assert r27["결과"]["감면율"] == rate
    assert r27["결과"] == r26["결과"]
    assert "법률 제22152호" in text(r27["근거"]) and VERIFIED in text(r27["대조"]) and "부칙 제2조" in text(r27["대조"])
    assert "대조" not in r26 and "법률 제22152호" not in text(r26["근거"])


def test_sme_2027_notes_changed_exceptions():
    r = sme(2027, "중기업", True, "그 밖의 감면 업종")
    assert "다목" in text(r["판단"]) and "15%" in text(r["판단"])
    assert "삭제" in text(r["주의"]) and "제3항" in text(r["주의"])
    assert "일반 서적 출판업 10%" in text(sme(2026, "중기업", True, "그 밖의 감면 업종")["판단"])


def test_sme_limit_and_min_tax_2027_same():
    kw = dict(tax=2_000_000_000, base=10_000_000_000, employees_prev=10, employees_now=8)
    r27, r26 = sme(2027, "소기업", False, "그 밖의 감면 업종", **kw), sme(2026, "소기업", False, "그 밖의 감면 업종", **kw)
    assert r27["계산"]["감면한도"] == 90_000_000 == r26["계산"]["감면한도"]
    assert r27["계산"]["최저한세"] == 700_000_000 == r26["계산"]["최저한세"]


def test_sme_2028_out_of_range():
    r = None
    try:
        r = sme(2028, "소기업", True, "도매업등")
    except Exception as exc:  # 입력 검증에서 막혀도 된다
        assert "2027" in str(exc) or "2028" in str(exc)
    if r is not None:
        assert "결과" not in r
