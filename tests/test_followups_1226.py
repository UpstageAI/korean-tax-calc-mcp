"""0.89.0 검토에서 넘긴 권고 — 안내 문구(값은 그대로)."""
from tests._helpers import call_raw


def test_refund_benefit_mentions_carryforward_special_when_refused_in_2025():
    base = dict(tax="법인세", refund_amount=1_000_000, payments=[{"paid_on": "2019-04-01", "amount": 5_000_000}], due_date="2019-03-31",
                end_date="2025-09-01")
    r = call_raw("refund_claim_benefit", {**base, "claim_date": "2025-06-10"})      # 5년 기한 2024.4.1. 뒤 청구
    assert r["국세"]["청구 가능"] is False and "2025.12.31.까지" in r["국세"]["청구 불가 까닭"]
    v = call_raw("refund_claim_benefit", {**base, "tax": "부가가치세", "due_date": "2019-07-25", "claim_date": "2025-06-10"})
    assert "2025.12.31.까지" not in v["국세"]["청구 불가 까닭"]


def test_nominee_unregistered_note_does_not_point_to_closed_path():
    r = call_raw("nominee_gift_tax", {"asset_value": 500_000_000, "trust_type": "명의개서해태", "acquisition_date": "2020-03-10"})
    w = next(x for x in r["주의"] if "주주명부" in x)
    assert "nominee_trust_guide" in w and "no_shareholder_register=true" not in w
    t = call_raw("nominee_gift_tax", {"asset_value": 500_000_000, "deemed_gift_date": "2026-04-10"})
    assert any("no_shareholder_register=true" in x for x in t["주의"])


def test_refund_deadline_carryforward_without_tax_is_flagged():
    r = call_raw("refund_claim_deadline", {"due_date": "2019-04-01", "carryforward_credit": True})
    assert r["결과"]["경정청구_기한"] == "2025-12-31" and any("법인세·소득세분" in x for x in r["주의"])
