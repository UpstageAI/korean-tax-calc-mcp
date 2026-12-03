"""조특법 제95조의2·시행령 제95조 월세액 세액공제 손계산 대조."""

import pytest

from tests._helpers import call


def calculate(**overrides):
    inputs = {
        "year": 2025,
        "gross_pay": 55_000_000,
        "comprehensive_income": 45_000_000,
        "annual_rent": 6_000_000,
        "homeless_household": True,
        "eligible_claimant": True,
        "eligible_dwelling_type": True,
        "exclusive_area": 85,
        "standard_value": 450_000_000,
        "address_matches": True,
        "eligible_contract_holder": True,
        "attached_land_within_limit": True,
    }
    return call("rent_tax_credit", {**inputs, **overrides})


@pytest.mark.parametrize("year", [2024, 2025, 2026])
@pytest.mark.parametrize(("pay", "income", "rate", "credit"), [
    # 600만 × 17% = 102만 원. 두 경계 이하 및 경계와 같은 금액.
    (54_999_999, 44_999_999, 0.17, 1_020_000),
    (55_000_000, 45_000_000, 0.17, 1_020_000),
    # 두 기준 중 어느 하나라도 1원 초과하면 600만 × 15% = 90만 원.
    (55_000_001, 45_000_000, 0.15, 900_000),
    (55_000_000, 45_000_001, 0.15, 900_000),
])
def test_income_rate_boundaries(year, pay, income, rate, credit):
    output = calculate(year=year, gross_pay=pay, comprehensive_income=income)
    assert output["결과"]["공제율"] == rate
    assert output["결과"]["월세액세액공제"] == credit
    assert any("제95조의2제1항" in basis for basis in output["근거"])
    assert any("시행령 제95조" in basis for basis in output["근거"])


def test_rent_cap():
    # min(1,200만, 1,000만) × 15% = 150만 원. 소득 상한은 이하이므로 포함.
    result = calculate(gross_pay=80_000_000, comprehensive_income=70_000_000,
                       annual_rent=12_000_000)["결과"]
    assert result["공제대상월세액"] == 10_000_000
    assert result["월세액세액공제"] == 1_500_000


@pytest.mark.parametrize(("overrides", "reason"), [
    ({"homeless_household": False}, "무주택"),
    ({"exclusive_area": 85.01}, "주택 규모"),
    ({"gross_pay": 80_000_001}, "총급여"),
    ({"comprehensive_income": 70_000_001}, "종합소득금액"),
    ({"address_matches": False}, "주소 불일치"),
])
def test_failed_requirements(overrides, reason):
    # 요건 미충족 시 공제대상 0원, 따라서 세액공제 0원.
    result = calculate(**overrides)["결과"]
    assert result["요건충족"] is False
    assert any(reason in text for text in result["미충족사유"])
    assert result["공제대상월세액"] == result["월세액세액공제"] == 0


def test_area_or_value_and_large_family():
    # 100㎡라도 기준시가 4억 원 이하면 600만 × 17% = 102만 원.
    assert calculate(exclusive_area=100, standard_value=400_000_000)["결과"]["월세액세액공제"] == 1_020_000
    # 기준시가 4억 초과인 100㎡ 주택은 2026년 다자녀 기준에만 해당.
    assert calculate(year=2025, exclusive_area=100, dependent_children=3)["결과"]["월세액세액공제"] == 0
    assert calculate(year=2026, exclusive_area=100, dependent_children=3)["결과"]["월세액세액공제"] == 1_020_000


def test_spouse_shared_cap():
    # 배우자 월세 600만 + 세대주 월세 700만 = 1,300만. 초과 300만 차감 후 300만 × 17% = 51만 원.
    output = calculate(year=2026, head_claimed_rent=7_000_000, spouse_conditions_met=True)
    assert output["결과"]["공제대상월세액"] == 3_000_000
    assert output["결과"]["월세액세액공제"] == 510_000
    assert any("부칙 제1조·제17조" in basis for basis in output["근거"])
