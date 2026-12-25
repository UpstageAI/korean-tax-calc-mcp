"""비영업용 승용 자동차세를 MCP 도구 입구에서 손계산과 대조한다."""

import pytest

from tests._helpers import call


@pytest.mark.parametrize(("cc", "rate", "annual"), [
    (1000, 80, 80_000),     # 1,000 × 80
    (1001, 140, 140_140),  # 1,001 × 140
    (1600, 140, 224_000),  # 1,600 × 140
    (1601, 200, 320_200),  # 1,601 × 200
])
def test_displacement_brackets(cc, rate, annual):
    out = call("vehicle_ownership_tax", {"year": 2026, "displacement_cc": cc, "age_start_on": "2025-01-01"})
    result = out["결과"]
    assert result["cc당_세액"] == rate
    assert result["자동차세_연세액"] == annual
    assert result["지방교육세_연세액"] == annual * 30 // 100
    assert "제127조제1항제1호" in out["근거"]


@pytest.mark.parametrize(("start", "rates", "annual"), [
    ("2024-06-30", (5, 5), 212_800),  # 112,000 × 95% × 2
    ("2024-07-01", (0, 5), 218_400),  # 112,000 + 106,400
    ("2005-07-01", (50, 50), 112_000),  # 112,000 × 50% × 2
])
def test_age_relief(start, rates, annual):
    result = call("vehicle_ownership_tax", {
        "year": 2026, "displacement_cc": 1600, "age_start_on": start,
    })["결과"]
    assert (result["제1기_경감률(%)"], result["제2기_경감률(%)"]) == rates
    assert result["자동차세_연세액"] == annual


def test_electric_flat_rate():
    out = call("vehicle_ownership_tax", {"year": 2026, "electric": True, "age_start_on": "2010-01-01"})
    result = out["결과"]
    # 차령과 무관하게 정액 100,000원, 교육세 100,000 × 30%.
    assert result["자동차세_연세액"] == 100_000
    assert result["지방교육세_연세액"] == 30_000
    assert result["공제_전_합계"] == 130_000
    assert "제127조제1항제3호" in out["근거"]


@pytest.mark.parametrize(("month", "days", "denominator", "discount"), [
    (1, 334, 365, 9_992),  # 218,400 × 334/365 × 5%
    (3, 275, 365, 8_227),  # 218,400 × 275/365 × 5%
    (6, 184, 184, 5_320),  # 106,400 × 5%
    (9, 92, 184, 2_660),   # 106,400 × 92/184 × 5%
])
def test_prepayment(month, days, denominator, discount):
    out = call("vehicle_ownership_tax", {
        "year": 2026, "displacement_cc": 1600, "age_start_on": "2024-07-01", "prepay_month": month,
    })
    result = out["결과"]
    assert (result["연납_공제일수"], result["연납_기준일수"]) == (days, denominator)
    assert result["자동차세_연납공제액"] == discount
    assert "제125조제3항·제6항" in out["근거"]
    if month == 9:
        # (218,400 − 2,660) × 30% = 64,722원, 합계 280,462원.
        assert result["자동차세_공제_후_연세액"] == 215_740
        assert result["지방교육세_공제_후_연세액"] == 64_722
        assert result["공제_후_연간_합계"] == 280_462


def test_discovery_and_year_boundary():
    found = call("find_tool", {"query": "전기차 자동차세 연납"})["결과"]
    assert found["후보"][0]["도구"] == "vehicle_ownership_tax"
    output = call("vehicle_ownership_tax", {"year": 2027, "electric": True})
    assert output["결과"]["공제_전_합계"] == 130_000
    assert "제21901호" in output["근거"]
    assert "error" in call("vehicle_ownership_tax", {"year": 2028, "electric": True})


def test_2027_age_and_prepayment():
    args = {"year": 2027, "displacement_cc": 1600, "age_start_on": "2025-07-01"}
    result = call("vehicle_ownership_tax", args)["결과"]
    assert (result["제1기_경감률(%)"], result["제2기_경감률(%)"]) == (0, 5)
    assert result["자동차세_연세액"] == 218_400
    assert result["지방교육세_연세액"] == 65_520
    # 2027년 연납: 제128조제3항(2027-09-09 시행본)·시행령 제125조제6항이 2026-12-26 기준 시행본과 같음(2026-12-26 조회)
    output = call("vehicle_ownership_tax", {**args, "prepay_month": 1})
    prepaid = output["결과"]
    # 218,400 × 334/365 × 5% = 9,992.5… → 공제 후 208,407, 지방교육세 62,522
    assert (prepaid["연납_공제일수"], prepaid["연납_기준일수"], prepaid["자동차세_연납공제액"]) == (334, 365, 9_992)
    assert (prepaid["자동차세_공제_후_연세액"], prepaid["지방교육세_공제_후_연세액"], prepaid["공제_후_연간_합계"]) == (208_407, 62_522, 270_929)
    assert sum("2026-12-26 조회 기준" in note and "2027-01-01·09-09 시행본" in note for note in output["주의"]) == 1
    # 9월: 제2기분 106,400 × 92/184 × 5% = 2,660
    assert call("vehicle_ownership_tax", {**args, "prepay_month": 9})["결과"]["자동차세_연납공제액"] == 2_660


def test_first_supported_ownership_year():
    out = call("vehicle_ownership_tax", {"year": 2025, "electric": True})
    assert "error" in out and "결과" not in out
    for year in (2026, 2027):
        result = call("vehicle_ownership_tax", {"year": year, "electric": True})["결과"]
        assert result["공제_전_합계"] == 130_000
