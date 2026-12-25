"""2027 사업연도: arm_length_range·unfair_transaction — 쓰는 조문이 2027.1.1. 시행본에서 그대로임을 확인한 뒤 연다.
2026-12-26에 조문마다 2026-12-26·2027-01-01·2027-12-31 기준으로 조회해 본문을 비교함(16개 조문 모두 세 기준일 본문 동일):
국제조세조정에 관한 법률 제4조·제6조·제7조·제8조·제13조(2027.1.1. 시행 법률 제22146호 — 부칙의 적용례·경과조치는 제27조·제80조·제91조에만 있음),
법인세법 제52조, 법인세법 시행령 제88조,
국제조세조정에 관한 법률 시행령 제4조·제14조·제15조·제22조~제25조(세 기준일 모두 2026.2.27. 시행본), 시행규칙 제6조·제7조(세 기준일 모두 2026.3.20. 시행본)."""
import pytest

from tests._helpers import call

RANGE = {"comparables": [0.02, 0.03, 0.04, 0.05], "tested_value": 0.01, "base_amount": 1_000_000_000, "tested_is_resident": True}
UNFAIR = {"market_price": 1000, "actual_price": 800, "quantity": 1_000_000}


def _strip(out):
    return {k: v for k, v in out.items() if k not in ("대조", "호출_id", "엑셀")}


def test_arm_length_range_2027_matches_2026_and_carries_the_check_record():
    y26, y27 = call("arm_length_range", RANGE | {"year": 2026}), call("arm_length_range", RANGE | {"year": 2027})
    assert "error" not in y27 and _strip(y27) == _strip(y26)
    assert "대조" not in y26 and "대조" not in call("arm_length_range", RANGE)
    record = " ".join(y27["대조"])
    assert "제6조·제7조·제8조·제13조 — 2026-12-26, 2027-01-01, 2027-12-31 기준 시행본의 본문이 모두 같음" in record
    assert "시행령 제14조·제15조·제22조~제25조" in record and "시행규칙 제6조·제7조" in record
    assert record.count("2026-12-26 조회") == 3 and "조회일(2026-12-26) 뒤에 공포되는 개정" in record and "2026-12-24" not in record and "기본통칙" in record
    out = call("arm_length_range", RANGE | {"year": 2028})
    assert "error" in out and any("2016~2027" in m for m in out["문제"])


@pytest.mark.parametrize("extra", [{}, {"foreign_related": True}, {"foreign_related": True, "transaction_type": "자본거래"}])
def test_unfair_transaction_2027_matches_2026_and_carries_the_check_record(extra):
    y26, y27 = call("unfair_transaction", UNFAIR | extra | {"year": 2026}), call("unfair_transaction", UNFAIR | extra | {"year": 2027})
    assert "error" not in y27 and _strip(y27) == _strip(y26)
    assert "대조" not in y26 and "대조" not in call("unfair_transaction", UNFAIR | extra)
    record = " ".join(y27["대조"])
    assert "법인세법 제52조, 법인세법 시행령 제88조 — 2026-12-26, 2027-01-01, 2027-12-31 기준" in record and "2026-12-24" not in record
    assert "국제거래일 때 — 국제조세조정에 관한 법률 제4조·제7조·제8조·제13조" in record and "시행령 제4조" in record


def test_unfair_transaction_2027_amount_and_2028_block():
    # 시가 10억 − 실제 8억 = 2억, 20% ≥ 5% → 부당행위계산
    assert call("unfair_transaction", UNFAIR | {"year": 2027})["결과"]["부당행위계산"] is True
    out = call("unfair_transaction", UNFAIR | {"year": 2028})
    assert "error" in out and any("2016~2027" in m for m in out["문제"])
