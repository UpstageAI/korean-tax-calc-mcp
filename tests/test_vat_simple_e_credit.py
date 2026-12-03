import pytest

from korean_tax_calc_mcp import server


def _rows(*items):
    return [{"항목": name, "금액": amount} for name, amount in items]


@pytest.mark.parametrize(
    "industry,rate,sales,purchases,card,count,before,after",
    [
        pytest.param(
            "소매업", 0.15,
            _rows(("신용카드", 40_000_000), ("현금영수증", 6_000_000), ("현금", 14_000_000)),
            _rows(("세금계산서", 7_700_000), ("세금계산서", 13_200_000),
                  ("신용카드", 550_000), ("신용카드", 550_000)),
            46_000_000, 0, 192_000, 182_000, id="nts-retail",
        ),
        pytest.param(
            "운수업", 0.30,
            _rows(("기타 전자세금계산서 발급분", 27_500_000), ("기타 종이세금계산서 발급분", 33_000_000)),
            _rows(("전자세금계산서", 550_000), ("종이세금계산서", 1_100_000),
                  ("신용카드", 11_000_000), ("신용카드", 660_000), ("신용카드", 1_650_000)),
            0, 5, 1_740_200, 1_729_200, id="nts-cargo",
        ),
    ],
)
def test_nts_examples(industry, rate, sales, purchases, card, count, before, after):
    # 국세청 2025년 1월 안내 자료의 2024년 과세기간. 공급가액과 세액은 공급대가로 합산한다.
    flat = {
        "year": 2024,
        "supply_incl_vat": sum(item["금액"] for item in sales),
        "value_added_rate": rate,
        "invoice_purchase_incl_vat": sum(item["금액"] for item in purchases),
        "card_cash_receipt_supply_incl_vat": card,
    }
    ledger = {"year": 2024, "business_type": industry, "ledger": {"공급": sales, "매입": purchases}}
    assert server.vat_simplified_taxpayer(**flat)["결과"]["차가감_납부세액"] == before
    assert server.simplified_vat_return(**ledger)["결과"]["차가감납부세액"] == before

    electronic = {"e_filing": True, "e_invoice_count": count}
    flat_result = server.vat_simplified_taxpayer(**flat, **electronic)["결과"]
    ledger_result = server.simplified_vat_return(**ledger, **electronic)
    assert flat_result["차가감_납부세액"] == ledger_result["결과"]["차가감납부세액"] == after
    for credits in (flat_result, ledger_result["계산"]):
        assert credits["전자신고세액공제"] == 10_000
        assert credits["전자세금계산서발급세액공제"] == count * 200


def test_electronic_credits_limited_to_remaining_tax():
    flat = server.vat_simplified_taxpayer(
        year=2024, supply_incl_vat=60_000_000, invoice_purchase_incl_vat=177_900_000,
        e_filing=True, e_invoice_count=5,
    )["결과"]
    ledger = server.simplified_vat_return(
        year=2024, business_type="소매업", e_filing=True, e_invoice_count=5,
        ledger={"공급": _rows(("현금", 60_000_000)), "매입": _rows(("세금계산서", 177_900_000))},
    )
    assert flat["차가감_납부세액"] == ledger["결과"]["차가감납부세액"] == 0
    for credits in (flat, ledger["계산"]):
        assert credits["전자신고세액공제"] == 10_000
        assert credits["전자세금계산서발급세액공제"] == 500


@pytest.mark.parametrize(
    "year,filed_on,filing_credit,invoice_credit",
    [
        (2022, "2023-01-25", 10_000, 0),
        (2025, "2026-02-26", 10_000, 200),
        (2025, "2026-02-27", 5_000, 200),
    ],
)
def test_electronic_credit_dates_and_annual_cap(year, filed_on, filing_credit, invoice_credit):
    result = server.vat_simplified_taxpayer(
        year=year, supply_incl_vat=60_000_000, e_filing=True, filed_on=filed_on,
        e_invoice_count=5, e_invoice_credit_used=999_800,
    )["결과"]
    assert result["전자신고세액공제"] == filing_credit
    assert result["전자세금계산서발급세액공제"] == invoice_credit
