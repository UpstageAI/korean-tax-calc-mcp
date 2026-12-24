"""2027 사업연도 기부금 손금산입 한도 — 법인세법 제24조(법률 제22148호, 2026.12.22. 공포·2027.1.1. 시행) 대조.

한도 계산식(제2항제2호·제3항제2호)과 이월(제5항·제6항)은 그대로이고, 특례기부금 대상 병원에 국립소방병원이 추가됐다(부칙 제5조).
"""
import json

import pytest

from korean_tax_calc_mcp.engine import calc_cit
from tests._helpers import call

M = 1_000_000
BASE = {"base_income": 1_000 * M, "special": 600 * M, "general": 200 * M, "carried_loss": 100 * M}


def text(x):
    return json.dumps(x, ensure_ascii=False)


@pytest.mark.parametrize("kw", [
    {}, {"sme": False}, {"social_enterprise": True}, {"special_carry": 10 * M, "general_carry": 5 * M},
])
def test_donation_limit_2027_equals_2026(kw):
    r27 = call("donation_limit", {"year": 2027, **BASE, **kw})
    r26 = call("donation_limit", {"year": 2026, **BASE, **kw})
    assert r27["결과"] == r26["결과"]
    assert "법률 제22148호" in text(r27["대조"]) and "2026-12-24" in text(r27["대조"]) and "국립소방병원" in text(r27["대조"])
    assert "대조" not in r26


def test_donation_limit_2027_hand_value():
    # 특례한도 = (10억 − 결손금 1억) × 50% = 4.5억, 일반한도 = (10억 − 1억 − 특례 손금산입 4.5억) × 10% = 4,500만
    r = call("donation_limit", {"year": 2027, **BASE})
    assert r["결과"]["특례한도"] == 450 * M and r["결과"]["일반한도"] == 45 * M
    # 사회적기업 30%(2026.1.1. 이후 개시 사업연도부터 — 그대로)
    assert call("donation_limit", {"year": 2027, **BASE, "social_enterprise": True})["결과"]["일반한도"] == 135 * M


def test_donation_limit_2027_with_fiscal_dates_and_2028_blocked():
    r = call("donation_limit", {"year": 2027, **BASE, "fy_start": "2027-01-01", "fy_end": "2027-12-31", "special_carry": 10 * M})
    assert r["기준"]["이월분_먼저"] is True and r["결과"]["이월분 손금산입"] == 10 * M
    with pytest.raises(Exception):
        call("donation_limit", {"year": 2028, **BASE})
    assert 2027 not in calc_cit.YEAR
