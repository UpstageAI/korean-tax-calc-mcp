import pytest


@pytest.fixture
def retail_review():
    return {
        "year": 2024,
        "business_type": "소매업",
        "filed_on": "2025-01-25",
        "e_filing_source": "신고자료 2쪽",
        "ledger": {
            "공급": [{"항목": "카드매출", "금액": 46_000_000}, {"항목": "현금", "금액": 14_000_000}],
            "매입": [{"항목": "세금계산서", "금액": 22_000_000}],
        },
    }


@pytest.mark.parametrize(("filed", "credit", "payable"), [
    (True, 10_000, 182_000),
    (False, 0, 192_000),
])
def test_confirmed_retail_filing(call, retail_review, filed, credit, payable):
    result = call("simplified_vat_return", {**retail_review, "e_filing": filed})

    review = result["전자신고_인계"]
    assert review["직접_전자신고"] is filed
    assert review["공제액"] == result["계산"]["전자신고세액공제"] == credit
    assert result["결과"]["차가감납부세액"] == payable


def test_retail_review_without_filing_method(call, retail_review):
    result = call("simplified_vat_return", retail_review)

    review = result["전자신고_인계"]
    assert review["직접_전자신고"] is None
    assert review["공제액"] is None
    question = result["다음_행동"]["질문"]
    assert "접수증" in question and "직접 전자 확정신고" in question
    assert "계산" not in result and "결과" not in result
