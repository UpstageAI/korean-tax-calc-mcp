"""세액이나 적용 시기를 가르는 입력은 실제 달력 날짜여야 한다."""
import pytest


@pytest.mark.parametrize("bad", ["2025-02-30", "2025-13-01"])
def test_indirect_foreign_credit_date(call, bad):
    # 법인세법 제57조④·시행령 제94조: 배당 수령일 기준.
    r = call("foreign_tax_credit", {
        "year": 2025, "base": 100_000, "base_includes_grossup": False, "method": "세액공제",
        "countries": [{"country": "갑", "foreign_income": 1000, "direct_tax": 0,
                       "subsidiaries": [{"name": "을", "dividend": 200, "ownership": 0.3,
                                         "holding_months": 12, "received_on": bad, "resource_dev": False,
                                         "sub_income": 1000, "sub_tax": 200, "participation_exempt": False}]}],
    })
    assert "error" in r and "received_on" in str(r)


@pytest.mark.parametrize("field", ["date", "lent_on"])
def test_bad_debt_dates(call, field):
    # 법인세법 제19조의2·영 제19조의2: 대손 사유일·대여일.
    r = call("bad_debt_adjustment", {
        "year": 2025, "sme": True, "receivables_end_book": 1000, "receivables_prev_end_book": 1000,
        "book": {"closing": 0, "offset": 0, "opening": 0, "provision": 0},
        "writeoffs": [{"kind": "파산", "amount": 1000, "arose_in": "당기", "booked": "손비",
                       field: "2025-02-30"}],
    })
    assert field in str(r["문제"])


@pytest.mark.parametrize("kind,field,facts", [
    ("잉여금처분상여", "resolution_date", {}),
    ("출산·보육수당", "child_born_on", {"purpose": "출산", "within_2y_of_birth": False,
                                "months": 1, "payment_count": 1}),
])
def test_earned_income_fact_dates(call, kind, field, facts):
    # 소득세법 제12조제3호머목·영 제49조: 출생일과 잉여금처분 결의일.
    r = call("earned_income_gross_pay", {"year": 2024, "items": [
        {"kind": kind, "amount": 100_000, "facts": {**facts, field: "2024-02-30"}},
    ]})
    assert field in str(r["문제"])


@pytest.mark.parametrize("kind,year,field", [
    ("슬롯머신당첨금", 2016, "occurred_on"), ("승마투표권환급금", 2016, "occurred_on"),
    ("일시적인적용역", 2018, "receipt_date"),
])
def test_other_income_dates(call, kind, year, field):
    # 소득세법 제84조·영 제87조: 당첨일 또는 수입일 기준.
    r = call("other_income_aggregate", {"year": year, "items": [
        {"kind": kind, "amount": 3_000_000, field: f"{year}-02-30",
         **({"unit_bet": 100, "per_bet_refund": 1000, "ticket_total": 100} if kind == "승마투표권환급금" else {})},
    ]})
    assert field in str(r["문제"])


def test_volunteer_service_date(call):
    # 소득세법 시행령 제81조⑤: 봉사일 단가의 적용일.
    r = call("individual_donation_expense", {"year": 2024, "base_income": 1_000_000,
                                            "volunteer": {"hours": 8, "served_on": "2024-02-30"}})
    assert "served_on" in str(r["문제"])


def test_individual_foreign_tax_payment_date(call):
    # 소득세법 시행령 제117조①, 대통령령 제34265호 부칙 제9조.
    r = call("individual_foreign_tax_credit", {
        "year": 2023, "total_income": 2000, "calculated_tax": 500,
        "countries": [{"country": "러시아", "foreign_income": 1000, "foreign_tax": 200,
                       "russia_override": True, "tax_paid_on": "2023-13-01"}],
    })
    assert r["허용값"] == {"tax_paid_on": "YYYY-MM-DD"}


@pytest.mark.parametrize("field", ["취득일", "공급일"])
@pytest.mark.parametrize("deducted", [True, False])
def test_vat_asset_period_dates(call, field, deducted):
    # 부가가치세법 시행령 제66조: 취득·공급 과세기간 수.
    asset = {"구분": "기타", "취득가액": 1_000_000, "취득일": "2025-02-01", "공급일": "2025-09-01"}
    asset[field] = "2025-02-30"
    r = call("vat_deemed_supply_items", {"period": "2025-2", "items": [
        {"항목": "비품", "거래": "개인적공급", "매입세액공제": deducted, "감가상각": asset},
    ]})
    assert field in str(r["문제"])


@pytest.mark.parametrize("kind", ["기타", "토지", "비상각"])
def test_exempt_use_acquisition_date(call, kind):
    r = call("vat_exempt_use_deemed_supply", {"use_date": "2025-08-20", "mode": "전부", "assets": [
        {"구분": kind, "취득일": "2025-02-30", "취득가액": 4_000_000, "시가": 3_000_000, "매입세액공제": True},
    ]})
    assert "취득일" in str(r["문제"])


def test_vat_currency_exchange_date(call):
    # 부가가치세법 시행령 제59조: 공급시기 전 환가액.
    r = call("vat_foreign_currency_base", {"items": [{
        "외화금액": 100, "공급시기": "2025-05-15", "공급시기_환율": 1400,
        "환가": [{"환가일": "2025-02-30", "외화금액": 100, "원화금액": 130_000}],
    }]})
    assert "error" in r and "환가일" in str(r)


@pytest.mark.parametrize("rows,items,field", [
    ("adjustments", {"종류": "환입", "금액": 100}, "발생일"),
    ("mileage_sales", {"현금등": 100, "자기적립마일리지": 10}, "공급일"),
])
def test_vat_base_adjustment_dates(call, rows, items, field):
    # 부가가치세법 제29조·영 제61조 및 제70조: 사유 발생일과 공급일.
    r = call("vat_tax_base_adjustments", {"period": "2025-1", "sales": 1000,
                                          rows: [{**items, field: "2025-02-30"}]})
    assert field in str(r["문제"])


@pytest.mark.parametrize("side", ["공급", "매입"])
@pytest.mark.parametrize("period", [None, "상반기"])
def test_simplified_vat_ledger_date(call, side, period):
    # 법률 제17653호 부칙 제8조·제10조: 2021년 7월 1일 전후 반기 배분.
    ledger = {"공급": [{"항목": "카드매출", "금액": 100_000, "공급일": "2021-06-30"}],
              "매입": [{"항목": "세금계산서 매입", "금액": 1000, "공급일": "2021-07-01"}]}
    ledger[side][0]["공급일"] = "2021-02-30"
    if period:
        ledger[side][0]["기간"] = period
    r = call("simplified_vat_return", {"year": 2021, "business_type": "음식점업", "ledger": ledger})
    assert "공급일" in str(r["문제"])
