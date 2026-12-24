"""2027 사업연도 경계 — 법인세법(법률 제22148호, 2026.12.22. 공포·2027.1.1. 시행)에서 그대로인 조문만 쓰는 도구.

제55조(세율)·제13조(이월결손금 한도)·제72조(결손금 소급공제)·제60조의2, 시행령 제10조·제97조의4·제110조는
2027.1.1. 시행본이 대조일(2026-12-24) 현재 시행본과 같다. 법인세 연도표는 늘리지 않고 이 도구들만 2027을 받는다.
"""
import json

import pytest

from korean_tax_calc_mcp.engine import calc_cit, calc_incentive
from tests._helpers import call

VERIFIED = "2026-12-24"
M = 1_000_000


def text(x):
    return json.dumps(x, ensure_ascii=False)


@pytest.mark.parametrize("base", [0, 1, 200 * M, 200 * M + 1, 20_000 * M, 20_000 * M + 1, 300_000 * M, 300_000 * M + 1])
@pytest.mark.parametrize("small", [False, True])
def test_corporate_tax_2027_equals_2026(base, small):
    r27 = call("corporate_tax", {"base": base, "year": 2027, "small_rental_corp": small})
    r26 = call("corporate_tax", {"base": base, "year": 2026, "small_rental_corp": small})
    assert r27["결과"]["산출세액"] == r26["결과"]["산출세액"]
    assert r27["결과"]["사업연도"] == 2027
    assert "법률 제22148호" in text(r27["대조"]) and VERIFIED in text(r27["대조"]) and "제55조" in text(r27["대조"])
    assert "대조" not in r26


def test_corporate_tax_2027_short_year_and_hand_value():
    # 과세표준 3억, 12개월: 2억 × 10% + 1억 × 20% = 4천만원(2026 세율표)
    assert call("corporate_tax", {"base": 300 * M, "year": 2027})["결과"]["산출세액"] == 40 * M
    r = call("corporate_tax", {"base": 100 * M, "year": 2027, "months": 6})
    assert r["결과"]["산출세액"] == call("corporate_tax", {"base": 100 * M, "year": 2026, "months": 6})["결과"]["산출세액"]


def test_corporate_tax_2028_blocked_and_table_not_extended():
    with pytest.raises(Exception):
        call("corporate_tax", {"base": 100 * M, "year": 2028})
    assert 2027 not in calc_cit.YEAR and calc_incentive.YEAR_MAX == 2026


def test_accounting_correction_stays_within_2026():
    r = call("corporate_tax", {"base": None, "year": 2027,
                               "accounting_correction": {"overpaid_tax": 100 * M, "available_tax": [50 * M]}})
    assert "결과" not in r and "2021~2026" in text(r)


@pytest.mark.parametrize(("sme", "ratio"), [(True, 1.0), (False, 0.8)])
def test_loss_limit_2027(sme, ratio):
    r27 = call("loss_carryforward_limit", {"year": 2027, "sme": sme})
    r26 = call("loss_carryforward_limit", {"year": 2026, "sme": sme})
    assert r27["결과"]["한도율"] == ratio == r26["결과"]["한도율"]
    assert "제13조" in text(r27["대조"]) and "법률 제22148호" in text(r27["대조"]) and "대조" not in r26
    with pytest.raises(Exception):
        call("loss_carryforward_limit", {"year": 2028, "sme": sme})


def test_loss_carryback_2027_uses_2026_rates():
    args = {"loss": 150 * M, "prior_base": 300 * M}
    r27 = call("loss_carryback_refund", {"year": 2027, **args})
    # 직전(2026) 산출세액 4천만원 − (3억 − 1.5억) × 10% = 1천5백만원 → 환급 2천5백만원
    assert r27["결과"]["환급세액"] == 25 * M
    assert r27["계산"]["직전_사업연도"] == 2026
    assert "제72조" in text(r27["대조"]) and "제110조" in text(r27["대조"]) and VERIFIED in text(r27["대조"])
    r26 = call("loss_carryback_refund", {"year": 2026, **args})
    assert "대조" not in r26 and r26["계산"]["직전_사업연도"] == 2025


def test_loss_carryback_2028_blocked_and_engine_default_unchanged():
    r = call("loss_carryback_refund", {"year": 2028, "loss": 150 * M, "prior_base": 300 * M})
    assert "결과" not in r and "2027" in text(r)
    # 엔진 기본 상한은 그대로(다른 도구가 쓰는 호출은 2027을 받지 않는다)
    assert "error" in calc_incentive.loss_carryback_refund(2027, 150 * M, 300 * M)
