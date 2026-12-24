"""부가가치세 신고 3종 2027년 과세기간 — 2026 결과와 대조, 발행세액공제 기한 연장(부가가치세법 제46조제1항제3호, 법률 제22149호)."""
import pytest

from korean_tax_calc_mcp import vocab
from tests._helpers import call

CASES = {
    "vat_return_general": {"period": "1", "sales_invoice": 100_000_000, "sales_card_cash": 20_000_000, "purchase_invoice": 50_000_000,
                           "e_filing": True, "card_sales_credit": 260_000},
    "simplified_vat_return": {"business_type": "소매업", "prior_year_supplies": 60_000_000, "e_filing": True, "e_invoice_count": 3,
                              "ledger": {"공급": [{"항목": "신용카드 매출", "금액": 66_000_000}], "매입": [{"항목": "세금계산서 수취 매입", "금액": 22_000_000}]}},
    "vat_simplified_taxpayer": {"supply_incl_vat": 66_000_000, "card_cash_receipt_supply_incl_vat": 66_000_000,
                                "invoice_purchase_incl_vat": 22_000_000, "e_filing": True, "e_invoice_count": 3},
}


@pytest.mark.parametrize("tool", list(CASES))
def test_2027_equals_2026(tool):
    old, new = call(tool, {**CASES[tool], "year": 2026}), call(tool, {**CASES[tool], "year": 2027})
    assert "대조" not in old and old["결과"] == new["결과"]
    text = " ".join(new["대조"])
    assert "법률 제22149호" in text and "2026-12-24" in text


@pytest.mark.parametrize("tool", list(CASES))
def test_2028_refused(tool):
    try:
        out = call(tool, {**CASES[tool], "year": 2028})
    except Exception as e:      # 연도 범위(2027 이하) 입력 검증
        assert "2027" in str(e)
    else:
        assert "error" in out


def test_simplified_by_hand_2027():
    # 소매업 15%: 6,600만 × 15% × 10% = 99만 / 매입 2,200만 × 0.5% = 11만 / 발행공제 6,600만 × 1.3% = 85.8만 / 전자신고 5천 / 전자세금계산서 3건 × 200
    r = call("vat_simplified_taxpayer", {**CASES["vat_simplified_taxpayer"], "year": 2027})["결과"]
    assert (r["납부세액"], r["매입세금계산서등_공제"], r["카드발행세액공제"], r["차가감_납부세액"]) == (990_000, 110_000, 858_000, 16_400)
    r2 = call("simplified_vat_return", {**CASES["simplified_vat_return"], "year": 2027})["결과"]
    assert r2["차가감납부세액"] == 16_400


def test_card_credit_cap_2027():
    # 발급 10억 × 1.3% = 1,300만 → 연 1천만원 한도
    r = call("vat_simplified_taxpayer", {"supply_incl_vat": 1_000_000_000, "card_cash_receipt_supply_incl_vat": 1_000_000_000, "value_added_rate": 0.4, "year": 2027})
    assert r["결과"]["카드발행세액공제"] == 10_000_000


def test_card_rule_by_year():
    name = "신용카드매출전표등발급세액공제"
    assert vocab.rule(name, 2026) == vocab.rule(name, 2027) == {"공제율": 0.013, "한도": 10_000_000}
    assert vocab.rule(name, 2028) == {"공제율": 0.01, "한도": 5_000_000}
    assert "법률 제22149호" in str(vocab.basis(name, 2027)) and "법률 제22149호" not in str(vocab.basis(name, 2026))


def test_general_return_by_hand_2027():
    # 과세표준 1.2억 × 10% = 1,200만 − 매입 500만 = 700만 − 전자신고 5천 − 발행공제 26만 = 673.5만
    r = call("vat_return_general", {**CASES["vat_return_general"], "year": 2027})["결과"]
    assert (r["매출세액"], r["매입세액"], r["차가감_납부세액"]) == (12_000_000, 5_000_000, 6_735_000)
