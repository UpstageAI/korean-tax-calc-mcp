"""fbb4c4f의 사업연도·행위일 분기와 세무조정 인용문을 표 및 도구 응답과 대조한다."""
import json
from importlib.resources import files

import pytest

from korean_tax_calc_mcp.engine.rate_table import rate_bounds, rate_rows, select_rate


_CFC_BASIS = (
    (2016, "구 국제조세조정에 관한 법률 제17조①·제19조①"),
    (2020, "구 국제조세조정에 관한 법률 제18조①·제19조"),
    (2021, "국제조세조정에 관한 법률 제27조①·제31조"),
)


def test_cfc_adjustment_rows():
    name = "intl_cfc.adjustment_basis"
    path = files("korean_tax_calc_mcp") / "data" / "rates" / "intl_cfc.json"
    spec = json.loads(path.read_text(encoding="utf-8"))["adjustment_basis"]
    assert spec["kind"] == "year" and spec["basis"] == "특정외국법인 사업연도 개시연도(year)"
    assert rate_bounds(name) == (2016, 2027)
    rows = rate_rows(name)
    assert tuple((row.start, row.value) for row in rows) == _CFC_BASIS
    assert all(type(row.start) is int and "국제조세조정에 관한 법률" in row.source for row in rows)
    previous = None
    for row in rows:
        assert select_rate(name, row.start - 1) == previous
        assert select_rate(name, row.start) == row
        previous = row
    assert select_rate(name, 2027) == rows[-1]
    assert select_rate(name, 2028) is None


@pytest.mark.parametrize("year,basis", [(2019, _CFC_BASIS[0][1]), (2020, _CFC_BASIS[1][1]),
                                        (2021, _CFC_BASIS[2][1]), (2027, _CFC_BASIS[2][1])])
def test_cfc_adjustment_citation(call, year, basis):
    result = call("cfc_deemed_dividend", {
        "year": year, "fy_end": f"{year}-12-31", "pretax_incomes": [1_000_000_000],
        "taxes_paid": [50_000_000], "ownership_chains": [[1]],
        "distributable": {"unappropriated_retained_earnings": 800_000_000},
    })
    adjustment, = result["세무조정"]
    assert adjustment["근거"] == basis + ", 법인세법 시행령 제106조①2호"


_CAR = {"upkeep": 6_000_000, "depreciation": 14_000_000, "booked_depreciation": 14_000_000,
        "log_kept": True, "business_ratio": 1.0}


@pytest.mark.parametrize("year,acquired,excess,overlap,verified", [
    (2026, "2026-12-31", 6_000_000, False, False), (2026, "2027-01-01", 7_000_000, True, False),
    (2027, "2026-12-31", 6_000_000, False, True), (2027, "2027-01-01", 7_000_000, False, True),
])
def test_car_acquisition_and_fiscal_year(call, year, acquired, excess, overlap, verified):
    result = call("business_car_expense", {**_CAR, "year": year, "acquired_on": acquired, "vehicle_type": "그밖"})
    assert result["결과"]["감가상각 한도초과(유보)"] == excess
    assert any(s.startswith("2026 개시 사업연도에 2027.1.1. 이후 취득") for s in result.get("주의", [])) is overlap
    assert ("대조" in result) is verified


@pytest.mark.parametrize("year,registered,notice", [
    (2022, None, False), (2023, None, True), (2024, None, False),
    (2023, "2023-12-31", False), (2023, "2024-01-01", True),
])
def test_car_plate_transition_notice(call, year, registered, notice):
    result = call("business_car_expense", {**_CAR, "year": year, "plate_ok": False, "registered_on": registered})
    assert "결과" in result
    assert any(s.startswith("번호판 요건은 2024.1.1. 이후 지출분부터") for s in result.get("주의", [])) is notice


@pytest.mark.parametrize("year,verified", [(2026, False), (2027, True)])
def test_donation_verification_year(call, year, verified):
    result = call("donation_limit", {"year": year, "base_income": 100_000_000})
    assert "결과" in result
    assert ("대조" in result) is verified


@pytest.mark.parametrize("day,article", [("2020-12-31", "제21조"), ("2021-01-01", "제35조")])
def test_foreign_gift_citation_at_gift_date(call, day, article):
    result = call("nonresident_inheritance_gift", {"kind": "증여", "event_date": day, "value": 100_000_000})
    assert f"「국제조세조정에 관한 법률」 {article} 국외 증여" in result["한계"][0]


@pytest.mark.parametrize("kind,prefix", [("상속", "상속세 및 증여세법 제3조·제13조·제14조·제18조·제67조"),
                                          ("증여", "상속세 및 증여세법 제4조의2제1항·제6항")])
@pytest.mark.parametrize("day,verified", [("2026-12-31", False), ("2027-01-01", True), ("2027-12-31", True)])
def test_nonresident_verification_at_event_date(call, kind, prefix, day, verified):
    result = call("nonresident_inheritance_gift", {"kind": kind, "event_date": day, "value": 100_000_000})
    note = result["판단"].get("2027년_적용_규정")
    if verified:
        assert note["결론"].startswith(prefix)
    else:
        assert note is None


@pytest.mark.parametrize("year,basis,amended,verified", [
    (2019, "구 국제조세조정에 관한 법률 제16조제2항·제3항(2019.1.1. 시행본)", False, False),
    (2020, "구 국제조세조정에 관한 법률 제16조제2항·제3항(2019.12.31. 개정 — 제4조의2 추가)", True, False),
    (2021, "국제조세조정에 관한 법률 제26조제2항·제3항(2024.12.31. 개정 전 — 법인세법 제40조 귀속 규정은 2025.1.1. 이후 개시 사업연도부터)", False, False),
    (2026, "국제조세조정에 관한 법률 제26조제2항·제3항(2024.12.31. 개정, 법률 제20612호 부칙 제4조)", False, False),
    (2027, "국제조세조정에 관한 법률 제26조제2항·제3항(2024.12.31. 개정, 법률 제20612호 부칙 제4조)", False, True),
])
def test_interest_order_and_notices(call, year, basis, amended, verified):
    result = call("excess_interest_limits", {"year": year, "interest_paid": 100, "interest_received": 0,
                                             "income": 200, "depreciation": 0})
    order, = (r for r in result["판단"] if r["항목"] == "적용 순서")
    assert order["근거"] == basis
    assert any(s.startswith("2020년 개시 사업연도는 구 제16조") for s in result["주의"]) is amended
    assert any(s.startswith("국제조세조정에 관한 법률 제24조~제26조는 2027") for s in result["주의"]) is verified


@pytest.mark.parametrize("year,filed,notice,verified", [
    (2024, None, False, False), (2025, None, True, False), (2025, "2026-03-31", False, False),
    (2026, None, False, False), (2027, None, False, True),
])
def test_market_rate_notice_without_filing_date(call, year, filed, notice, verified):
    ledger = [{"항목": "선물", "금액": 100_000, "성격": "전통시장", "증빙": "적격"}]
    result = call("entertainment_adjustment", {"year": year, "sme": True, "ledger": ledger, "filing_date": filed})
    assert any(r["항목"] == "전통시장등 비율(2025 사업연도)" for r in result["판단"]) is notice
    assert ("대조" in result) is verified


@pytest.mark.parametrize("start,end,notice", [
    ("2022-12-31", "2027-12-31", False), ("2023-01-01", "2028-01-03", True),
])
def test_limitation_notice_at_adjusted_expiry(call, start, end, notice):
    result = call("assessment_limitation", {"due_date": start, "start": "추징사유발생일"})
    assert result["결과"]["만료일"] == end
    assert any(s.startswith("만료일까지 시행될 조문은") for s in result["주의"]) is notice


@pytest.mark.parametrize("args,end,notice", [
    ({"kind": "통상", "due_date": "2021-12-31"}, "2026-12-31", False),
    ({"kind": "통상", "due_date": "2021-12-31", "event_date": "2027-01-01"}, "2026-12-31", True),
    ({"kind": "후발적", "event_date": "2026-10-01"}, "2027-01-04", True),
    ({"kind": "후발적", "event_date": "2026-09-30", "due_date": "2026-12-31"}, "2026-12-31", False),
    ({"kind": "후발적", "event_date": "2026-09-30", "due_date": "2027-01-01"}, "2026-12-31", True),
])
def test_refund_notice_checks_expiry_event_and_due_date(call, args, end, notice):
    result = call("refund_claim_deadline", args)
    assert result["결과"]["경정청구_기한"] == end
    assert any(s.startswith("2027년 이후 날짜가 걸림") for s in result["주의"]) is notice
