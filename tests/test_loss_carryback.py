"""개인 결손금 소급공제(소득세법 제85조의2)와 소급공제 뒤 경정(법인세법 제72조제5항·제6항, 시행령 제110조)."""

from datetime import date

import pytest

from korean_tax_calc_mcp.engine import calc_cit, calc_income
from korean_tax_calc_mcp.engine import calc_loss_carryback as calc
from korean_tax_calc_mcp.engine.calc_incentive import loss_carryback_refund as corporate_refund
from korean_tax_calc_mcp.tools import loss_carryback as tool

D = date.fromisoformat


def test_personal_refund_is_difference_of_prior_year_tax():
    out = calc.personal_refund(2025, 30_000_000, 80_000_000, 12_000_000, prior_all_business=True)
    expected = calc_income.income_tax(80_000_000, 2024) - calc_income.income_tax(50_000_000, 2024)
    assert expected == 7_200_000                      # 13,440,000 − 6,240,000
    assert out["결과"] == {"환급세액": 7_200_000, "소급공제_결손금": 30_000_000, "이월할_결손금": 0}


def test_personal_refund_capped_by_decided_tax_and_suggests_smaller_carryback():
    out = calc.personal_refund(2025, 30_000_000, 80_000_000, 5_000_000, prior_all_business=True)
    assert out["결과"]["환급세액"] == 5_000_000
    least = out["계산"]["한도만큼_환급받는_최소_소급공제액"]
    tax = lambda v: calc_income.income_tax(80_000_000, 2024) - calc_income.income_tax(80_000_000 - v, 2024)
    assert tax(least) >= 5_000_000 > tax(least - 1)


def test_personal_refund_loss_larger_than_prior_base():
    out = calc.personal_refund(2025, 100_000_000, 40_000_000, 99_000_000, prior_all_business=True)
    assert out["결과"]["소급공제_결손금"] == 40_000_000
    assert out["결과"]["이월할_결손금"] == 60_000_000
    assert out["결과"]["환급세액"] == calc_income.income_tax(40_000_000, 2024)


def test_personal_refund_zero_when_no_prior_tax():
    out = calc.personal_refund(2025, 10_000_000, 50_000_000, 0, prior_all_business=True)
    assert out["결과"] == {"환급세액": 0, "소급공제_결손금": 0, "이월할_결손금": 10_000_000}


def test_personal_refund_with_other_income_is_not_calculated():
    out = calc.personal_refund(2025, 10_000_000, 50_000_000, 3_000_000)
    assert "판정 필요" in out and "결과" not in out


@pytest.mark.parametrize("kwargs", [
    {"year": 2016}, {"year": 2028}, {"carryback": 90_000_000}, {"carryback": 40_000_000, "loss": 30_000_000},
])
def test_personal_refund_rejects_bad_input(kwargs):
    args = {"year": 2025, "loss": 30_000_000, "prior_base": 80_000_000, "prior_decided_tax": 12_000_000,
            "prior_all_business": True, **kwargs}
    with pytest.raises(ValueError):
        calc.personal_refund(**args)


def test_reduced_loss_uses_not_carried_back_loss_first():
    # 결손금 8천만 중 5천만 소급공제. 4천만 감소 → 소급공제받지 않은 3천만이 먼저 줄고 1천만만 환급 취소
    out = calc.reassessment("법인", 2025, 9_500_000, 50_000_000, loss=80_000_000, reduced_loss=40_000_000)
    assert out["결과"]["징수세액"] == 9_500_000 * 10_000_000 // 50_000_000 == 1_900_000
    assert "이자상당액" not in out["결과"]


def test_reduced_loss_within_not_carried_back_part_collects_nothing():
    out = calc.reassessment("법인", 2025, 9_500_000, 50_000_000, loss=80_000_000, reduced_loss=30_000_000)
    assert out["결과"]["징수세액"] == 0 and out["결과"]["구분"] == "변동 없음"


def test_reduced_loss_interest_from_day_after_notice_to_billing():
    out = calc.reassessment("개인", 2025, 9_500_000, 50_000_000, loss=80_000_000, reduced_loss=40_000_000,
                            notified_on=D("2026-05-01"), billed_on=D("2026-11-01"))
    assert out["결과"]["이자_일수"] == 184
    assert out["결과"]["이자상당액"] == 1_900_000 * 184 * 22 // 100_000 == 76_912
    assert out["결과"]["징수할_합계"] == 1_976_912
    assert "소득세법 시행령 제149조의2제4항" in out["근거"]


def test_interest_not_calculated_before_rate_change():
    out = calc.reassessment("법인", 2022, 9_500_000, 50_000_000, loss=50_000_000, reduced_loss=50_000_000,
                            notified_on=D("2022-02-14"), billed_on=D("2023-01-01"))
    assert out["결과"]["징수세액"] == 9_500_000
    assert "이자상당액" not in out["결과"]


def test_prior_year_increase_gives_additional_refund():
    first = corporate_refund(2025, 50_000_000, 180_000_000)["결과"]["환급세액"]     # 9% 구간 4,500,000
    assert first == 4_500_000
    new_limit = calc_cit.corp_tax(400_000_000, 2024)
    out = calc.reassessment("법인", 2025, first, 50_000_000, new_prior_base=400_000_000, new_prior_limit=new_limit)
    assert out["결과"]["재계산_환급세액"] == 9_500_000                               # 19% 구간
    assert out["결과"]["구분"] == "추가 환급" and out["결과"]["추가_환급세액"] == 5_000_000


def test_prior_year_decrease_collects_and_drops_excess_carryback():
    out = calc.reassessment("법인", 2025, 9_500_000, 50_000_000, new_prior_base=30_000_000,
                            new_prior_limit=calc_cit.corp_tax(30_000_000, 2024),
                            notified_on=D("2026-04-01"), billed_on=D("2026-04-11"))
    assert out["결과"]["인정되는_소급공제_결손금"] == 30_000_000
    assert out["결과"]["재계산_환급세액"] == 2_700_000
    assert out["결과"]["징수세액"] == 6_800_000
    assert out["결과"]["이자상당액"] == 6_800_000 * 10 * 22 // 100_000


def test_prior_year_recalculation_respects_new_limit():
    out = calc.reassessment("개인", 2025, 7_200_000, 30_000_000, new_prior_base=80_000_000, new_prior_limit=4_000_000)
    assert out["결과"]["재계산_환급세액"] == 4_000_000 and out["결과"]["징수세액"] == 3_200_000


@pytest.mark.parametrize("kwargs", [
    {},                                                                  # 사유 없음
    {"reduced_loss": 1, "loss": 80_000_000, "new_prior_base": 1},         # 두 사유 동시
    {"reduced_loss": 10_000_000},                                        # 당초 결손금 없음
    {"reduced_loss": 90_000_000, "loss": 80_000_000},                    # 결손금보다 큰 감소
    {"new_prior_base": 100_000_000},                                     # 한도 없음
])
def test_reassessment_rejects_bad_input(kwargs):
    with pytest.raises(ValueError):
        calc.reassessment("법인", 2025, 9_500_000, 50_000_000, **kwargs)


def test_tools_return_errors_instead_of_raising():
    assert "error" in tool.personal_loss_carryback_refund(2030, 1, 1, 1, prior_all_business=True)
    assert "error" in tool.loss_carryback_reassessment("법인", 2025, 1, 1)
    ok = tool.loss_carryback_reassessment("법인", 2025, 9_500_000, 50_000_000, new_prior_base=450_000_000, new_prior_limit=65_500_000)
    assert ok["결과"]["구분"] == "변동 없음"
