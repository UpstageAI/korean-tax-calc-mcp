import json

import pytest

from korean_tax_calc_mcp import server
from korean_tax_calc_mcp.engine.calc_vat import SIMPLIFIED_E_FILING_BASIS


@pytest.fixture
def retail():
    return {
        "year": 2024,
        "business_type": "소매업",
        "ledger": {
            "공급": [{"항목": "카드매출", "금액": 46_000_000}, {"항목": "현금", "금액": 14_000_000}],
            "매입": [{"항목": "세금계산서", "금액": 22_000_000}],
        },
    }


@pytest.mark.parametrize("filed,source,credit,payable", [
    (True, "국세청 소매업 전자신고 예시 12쪽", 10_000, 182_000),
    (False, "합성 신고자료 2쪽 · 신고 방식 확인", 0, 192_000),
])
def test_retail_filing_review_matches_calculation(call, retail, filed, source, credit, payable):
    result = call("simplified_vat_return", {**retail, "e_filing": filed, "e_filing_source": source})

    review = result["전자신고_인계"]
    assert review["직접_전자신고"] is filed
    assert review["출처"] == source
    assert review["근거"] == SIMPLIFIED_E_FILING_BASIS
    assert review["과세연도"] == 2024
    assert review["공제_기준일"] == "2025-01-25"
    assert review["단위"] == "원"
    assert review["공제액"] == result["계산"]["전자신고세액공제"] == credit
    assert result["결과"]["차가감납부세액"] == payable


def test_omitted_filing_keeps_legacy_result(call, retail):
    result = call("simplified_vat_return", retail)
    assert result["결과"]["차가감납부세액"] == 192_000
    assert "전자신고세액공제" not in result["계산"]
    assert "전자신고_인계" not in result

    saved = json.loads(json.dumps(server.call_record(result["호출_id"])["args"]))
    assert "e_filing" not in saved
    replay = call("simplified_vat_return", saved)
    assert replay["결과"] == result["결과"]
    assert "전자신고_인계" not in replay


@pytest.mark.parametrize("year", [2020, 2024])
def test_unconfirmed_filing_asks_for_receipt_before_amounts(call, retail, year):
    result = call("simplified_vat_return", {
        **retail, "year": year, "e_filing": None, "filed_on": f"{year + 1}-01-25", "e_invoice_count": 3,
    })

    review = result["전자신고_인계"]
    assert review["직접_전자신고"] is None
    assert review["출처"] is None
    assert review["공제액"] is None
    assert review["근거"] == SIMPLIFIED_E_FILING_BASIS
    action = result["다음_행동"]
    assert action["담당"] == "세무 담당자"
    assert "접수증" in action["질문"] and "직접 전자 확정신고" in action["질문"]
    assert {"결과", "계산", "호출_id"}.isdisjoint(result)


def test_source_alone_does_not_confirm_filing(call, retail):
    result = call("simplified_vat_return", {**retail, "e_filing_source": "합성 신고접수 목록 3쪽"})
    assert result["전자신고_인계"]["직접_전자신고"] is None
    assert result["전자신고_인계"]["출처"] == "합성 신고접수 목록 3쪽"
    assert "다음_행동" in result and "결과" not in result


def test_pending_filing_can_be_reopened_before_ledger_is_ready(call, retail):
    args = {**retail, "e_filing": None, "ledger": {}}
    pending = call("simplified_vat_return", args)
    assert pending["전자신고_인계"]["공제액"] is None
    assert "접수증" in pending["다음_행동"]["질문"]
    assert "결과" not in pending
    assert call("simplified_vat_return", json.loads(json.dumps(args))) == pending


@pytest.mark.parametrize("filed,credit,payable", [(True, 10_000, 590_000), (False, 0, 600_000)])
def test_old_calculation_hands_off_explicit_boolean_without_source(call, filed, credit, payable):
    result = call("simplified_vat_return", {
        "year": 2020, "business_type": "소매업", "e_filing": filed,
        "ledger": {"공급": [{"항목": "현금", "금액": 60_000_000}], "매입": []},
    })
    review = result["전자신고_인계"]
    assert review["직접_전자신고"] is filed
    assert review["출처"] is None
    assert review["공제액"] == result["계산"]["전자신고세액공제"] == credit
    assert result["결과"]["차가감납부세액"] == payable


def test_review_uses_credit_limited_to_remaining_tax(call):
    result = call("simplified_vat_return", {
        "year": 2024, "business_type": "소매업", "e_filing": True, "filed_on": "2025-01-24",
        "ledger": {
            "공급": [{"항목": "현금", "금액": 60_000_000}],
            "매입": [{"항목": "세금계산서", "금액": 179_000_000}],
        },
    })
    assert result["전자신고_인계"]["공제_기준일"] == "2025-01-24"
    assert result["전자신고_인계"]["공제액"] == result["계산"]["전자신고세액공제"] == 5_000
    assert result["결과"]["차가감납부세액"] == 0
