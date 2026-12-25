"""2027년 과세기간·공급일을 받는 부가가치세 도구 — 법률 제22149호(2026.12.22. 공포)가 이 도구들이 쓰는 조문을 바꾸지 않음(조 단위 대조)."""
import copy
import json

import pytest

from korean_tax_calc_mcp.engine import inputs
from tests._helpers import call

M = 1_000_000
CASES = [
    ("invoice_penalty", {"supply_amount": 10 * M, "kind": "가공", "issued_on": "2026-03-02"}, "가산세", 400_000),
    ("invoice_penalty", {"supply_amount": 10 * M, "kind": "미발급", "supplied_on": "2026-08-02"}, "가산세", 200_000),
    ("invoice_penalty_bundle", {"items": [{"deal": "A", "kind": "지연발급", "supply_amount": 10 * M, "supplied_on": "2026-05-01"},
                                          {"deal": "A", "kind": "미전송", "supply_amount": 10 * M, "supplied_on": "2026-05-01"}]}, "가산세_합계", 100_000),
    ("vat_input_tax_deduction", {"period": "2026-1", "filing": "확정", "items": [
        {"항목": "매입", "성격": "일반", "공급가액": 100 * M, "증빙": "세금계산서", "공급시기": "2026-02-11", "발급일": "2026-03-10"},
        {"항목": "접대", "성격": "접대", "공급가액": 5 * M, "증빙": "세금계산서"}]}, "공제매입세액", 10 * M),
    ("vat_tax_base_adjustments", {"period": "2026-1", "sales": 100 * M, "adjustments": [{"종류": "매출에누리", "금액": 3 * M}, {"종류": "판매장려금", "금액": M}]}, "과세표준", 97 * M),
    ("vat_deemed_supply_items", {"period": "2026-1", "items": [{"항목": "상품", "거래": "개인적공급", "매입세액공제": True, "시가": 2 * M}]}, "과세표준", 2 * M),
    ("vat_exempt_use_deemed_supply", {"use_date": "2026-03-01", "mode": "전부", "assets": [
        {"구분": "건물", "취득일": "2024-01-10", "취득가액": 100 * M}]}, "과세표준", 80 * M),
    ("vat_foreign_currency_base", {"items": [{"외화금액": 1000, "공급시기": "2026-03-01", "공급시기_환율": 1300}]}, "과세표준_합계", 1_300_000),
]


def shift(x):
    return json.loads(json.dumps(x, ensure_ascii=False).replace("2026-", "2027-").replace("2024-", "2025-"))


@pytest.mark.parametrize("tool, args, key, expected", CASES)
def test_2027_same_as_2026_with_record(tool, args, key, expected):
    r26, r27 = call(tool, copy.deepcopy(args)), call(tool, shift(args))
    assert r26["결과"][key] == expected and r27["결과"][key] == expected
    assert "대조" not in r26
    text = json.dumps(r27["대조"], ensure_ascii=False)
    assert "제22149호" in text and "2026-12-24" in text


@pytest.mark.parametrize("tool, args, key, expected", CASES)
def test_2028_is_still_refused(tool, args, key, expected):
    r = call(tool, json.loads(json.dumps(args, ensure_ascii=False).replace("2026-", "2028-")))
    assert "error" in r, r


def test_recalculation_and_bundle_split():
    a = {"asset_type": "건물·구축물", "acquired": {"year": 2026, "period": 2}, "input_tax": 10 * M,
         "ratios": [{"year": 2026, "period": 2, "exempt_ratio": 0.2}, {"year": 2027, "period": 1, "exempt_ratio": 0.4}]}
    r = call("input_tax_recalculation", a)
    # 1,000만 × (1 − 5% × 1) × (40% − 20%) = 190만
    assert "1900000" in json.dumps(r["결과"]) and "대조" in r
    r = call("bundled_supply_split", {"total_price": 100 * M, "vat_included": False, "standard_value": {"building": 40 * M, "land": 60 * M}, "supply_date": "2027-03-01"})
    assert r["결과"]["부가가치세"] == 4 * M and "대조" in r


def test_inventory_credit_2027_switch():
    a = {"switch_date": "2027-07-01", "items": [{"구분": "재고품", "취득일": "2027-03-02", "취득가액": 1_100_000}]}
    r = call("vat_inventory_input_credit", a)
    b = json.loads(json.dumps(a).replace("2027-", "2026-"))
    assert r["결과"]["재고매입세액_합계"] == call("vat_inventory_input_credit", b)["결과"]["재고매입세액_합계"] == 94_500
    assert "2027-07-26" in r["결과"]["공제_귀속시기_안내"] and "대조" in r      # 2027.7.25.은 일요일


def test_deemed_rent_needs_rate_for_2027():
    a = {"deposit": 365 * M, "days": 181, "period": "2027-1"}
    r = call("vat_deemed_rent", a)
    assert "정기예금이자율" in r["error"] and "rate" in r["error"]
    r = call("vat_deemed_rent", {**a, "rate": 0.03})
    assert r["결과"] == {"간주임대료": 5_430_000, "적용_이자율": 0.03} and "시행규칙 제47조" in json.dumps(r["대조"], ensure_ascii=False)


def test_housing_land_split_2027_rate_only_when_deposit():
    a = {"period": "2027-1", "housing_area": 30, "footprint_area": 60, "total_land_area": 750, "land_value": 400 * M,
         "building_value": 100 * M, "days": 181, "rent": 6 * M}
    r27, r26 = call("vat_housing_land_rent_split", a), call("vat_housing_land_rent_split", {**a, "period": "2026-1"})
    assert r27["결과"] == r26["결과"] and "대조" in r27 and r27["계산"]["적용_이자율"] is None
    assert "rate" in json.dumps(call("vat_housing_land_rent_split", {**a, "deposit": 100 * M}), ensure_ascii=False)
    with_rate = call("vat_housing_land_rent_split", {**a, "deposit": 100 * M, "rate": 0.031})
    assert with_rate["결과"] == call("vat_housing_land_rent_split", {**a, "deposit": 100 * M, "period": "2026-1"})["결과"]


def test_year_limit_does_not_leak():
    call("invoice_penalty", {"supply_amount": M, "kind": "미발급", "supplied_on": "2027-01-04"})
    assert inputs.year_limit() == inputs.YEAR_MAX == 2026
    from korean_tax_calc_mcp.server import _guard

    @_guard
    def unopened_tool():
        return {"limit": inputs.year_limit()}

    with inputs.years_to(2027):          # 넓힌 상한 안에서 다른 도구를 불러도 그 도구는 기본 상한으로 본다
        assert unopened_tool()["limit"] == 2026
        assert inputs.year_limit() == 2027
    assert inputs.year_limit() == 2026
