"""2027년 공급분·과세기간 — 부가가치세법(법률 제22149호, 2026.12.22. 공포·2027.1.1. 시행) 대조.

제46조①3호: 신용카드매출전표 등 발행세액공제 1.3%·연 1천만원 기한 2026.12.31. → 2027.12.31.
제42조① 표: 음식점 개인사업자 과세표준 2억원 이하 109분의 9 기한 2026.12.31. → 2028.12.31.
시행령 제84조②(의제매입세액 한도 특례)는 2027.12.31.까지(대조일 현재 시행 예정 개정 없음).
"""
import json

import pytest

from korean_tax_calc_mcp.engine import calc_vat
from tests._helpers import call

M = 1_000_000
VERIFIED = "2026-12-24"


def text(x):
    return json.dumps(x, ensure_ascii=False)


@pytest.mark.parametrize("day", ["2027-01-01", "2027-06-30", "2027-12-31"])
def test_card_sales_credit_2027(day):
    r = call("vat_card_sales_credit", {"amount": 100 * M, "supplied_on": day})
    assert r["결과"] == {"공제액": 1_300_000, "공제율": 0.013}
    assert "법률 제22149호" in text(r["대조"]) and "2027.12.31." in text(r["대조"]) and VERIFIED in text(r["대조"])
    r26 = call("vat_card_sales_credit", {"amount": 100 * M, "supplied_on": "2026-12-31"})
    assert r26["결과"] == r["결과"] and "대조" not in r26


def test_card_sales_credit_2027_cap_and_2028_blocked():
    r = call("vat_card_sales_credit", {"amount": 1_000 * M, "supplied_on": "2027-07-01"})
    assert r["결과"]["공제액"] == 10 * M
    r = call("vat_card_sales_credit", {"amount": 1_000 * M, "supplied_on": "2027-07-01", "used_this_year": 9_500_000})
    assert r["결과"]["공제액"] == 500_000
    blocked = call("vat_card_sales_credit", {"amount": 100 * M, "supplied_on": "2028-01-01"})
    assert "결과" not in blocked
    assert calc_vat.VAT_LAST == (2026, 2)


@pytest.mark.parametrize("half", ["1", "2"])
@pytest.mark.parametrize(("industry", "individual", "base", "rate"), [
    ("음식점", True, 200 * M, (9, 109)), ("음식점", True, 200 * M + 1, (8, 108)), ("음식점", False, 100 * M, (6, 106)),
    ("유흥", True, 100 * M, (2, 102)), ("제조_떡방앗간등", True, 100 * M, (6, 106)), ("제조", True, 100 * M, (4, 104)), ("기타", True, 100 * M, (2, 102)),
])
def test_deemed_input_2027_equals_2026(half, industry, individual, base, rate):
    args = {"industry": industry, "purchase": 80 * M, "base": base, "individual": individual}
    r27 = call("vat_deemed_input_credit", {"period": f"2027-{half}", **args})
    r26 = call("vat_deemed_input_credit", {"period": f"2026-{half}", **args})
    assert (r27["결과"]["공제율_분자"], r27["결과"]["공제율_분모"]) == rate
    assert r27["결과"] == r26["결과"]
    assert "법률 제22149호" in text(r27["대조"]) and "2028.12.31." in text(r27["대조"]) and "제84조" in text(r27["대조"])
    assert "대조" not in r26


def test_deemed_input_2027_hand_value_and_2028_blocked():
    # 음식점 개인, 과세표준 1.5억(1억 초과 2억 이하 한도율 70% → 한도 1.05억), 매입 5천만 × 9/109 = 4,128,440원
    r = call("vat_deemed_input_credit", {"period": "2027-1", "industry": "음식점", "purchase": 50 * M, "base": 150 * M})
    assert r["결과"]["한도율"] == 0.7 and r["결과"]["의제매입세액"] == 4_128_440
    blocked = call("vat_deemed_input_credit", {"period": "2028-1", "industry": "음식점", "purchase": 50 * M, "base": 150 * M})
    assert "결과" not in blocked
