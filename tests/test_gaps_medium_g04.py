"""임원 퇴직소득 한도와 근로소득 전환액 회귀 검증."""
import asyncio
import json

import pytest

from korean_tax_calc_mcp import server as S
from korean_tax_calc_mcp.engine import calc_income as I


def test_retirement_limit_registered_tool():
    args = {
        "retire_date": "20250220", "hire_date": "2011. 1. 20.",
        "retirement_pay": 464_000_000, "public_pension_lump_sum": 20_000_000,
        "nontaxable_retirement": 500_000, "avg_pay_2019": 96_000_000,
        "avg_pay_final": 120_000_000, "bylaw_amount_2011": 35_000_000,
    }
    response = asyncio.run(S.mcp.call_tool("executive_retirement_limit", args))
    result = json.loads((response.content[0] if hasattr(response, "content") else response[0][0]).text)
    assert result["결과"] == {
        "임원_퇴직소득_한도액": 354_400_000, "퇴직소득_한도초과액_근로소득": 74_600_000,
        "임원_퇴직소득금액_법인분": 389_400_000, "최종_퇴직소득금액": 409_400_000,
        "공적연금_일시금": 20_000_000, "근로소득_전환분": 74_600_000,
    }
    calc = result["계산"]
    assert calc["근무월수"] == {"2011이전": 12, "2012_2019": 96, "2020이후": 62, "합계": 170}
    assert calc["구간별_한도"] == {"2012_2019_3배": 230_400_000, "2020이후_2배": 124_000_000}
    assert calc["2011_퇴직가정액"] == {
        "안분": 32_752_941, "규정": 35_000_000, "적용방법": "규정", "적용금액": 35_000_000,
    }
    assert calc["한도비교_대상_퇴직급여"] == 429_000_000
    assert calc["비과세_퇴직소득"] == 500_000
    assert calc["퇴직소득세_연계"] is None


def test_retirement_before_change_despite_later_payment():
    # 2020년 1월 지급분도 2019년 12월 31일 퇴직이면 종전 규정을 적용한다.
    result = S.executive_retirement_limit("2019-12-31", 300_000_000, hire_date="2012-01-01",
                                         avg_pay_2019=100_000_000, months_2020_on=0)
    assert result["결과"]["임원_퇴직소득_한도액"] == 240_000_000
    assert result["결과"]["근로소득_전환분"] == 60_000_000
    assert result["계산"]["구간별_한도"]["2020이후_2배"] == 0
    assert "부칙 제3조·제14조" in result["근거"]


def test_short_period_annualization_and_pension_under_limit():
    result = S.executive_retirement_limit("2022-03-15", 20_000_000, hire_date="2020-06-01",
                                         pay_3y_to_retire=110_000_000, public_pension_lump_sum=3_000_000)
    assert result["계산"]["근무월수"]["2020이후"] == 22
    assert result["계산"]["연평균환산급여"]["퇴직일소급"] == 60_000_000
    assert result["결과"]["임원_퇴직소득_한도액"] == 22_000_000
    assert result["결과"]["근로소득_전환분"] == 0
    assert result["결과"]["최종_퇴직소득금액"] == 23_000_000


def test_first_day_of_new_rule_and_fractional_limits():
    result = S.executive_retirement_limit("2020-01-01", 100, hire_date="2019-12-31",
                                         avg_pay_2019=39, avg_pay_final=63)
    assert result["계산"]["근무월수"] == {"2011이전": 0, "2012_2019": 1, "2020이후": 1, "합계": 1}
    assert result["계산"]["구간별_한도"] == {"2012_2019_3배": 0, "2020이후_2배": 1}
    assert result["결과"]["임원_퇴직소득_한도액"] == 2


@pytest.mark.parametrize(("method", "selected"), [("최적", 24_000_000), ("안분", 24_000_000), ("규정", 20_000_000)])
def test_2011_selection_with_explicit_months(method, selected):
    result = S.executive_retirement_limit("2020-12-31", 132_000_001,
                                         months_before_2012=24, months_2012_2019=96, months_2020_on=12,
                                         avg_pay_2019=0, avg_pay_final=0,
                                         bylaw_amount_2011=20_000_000, method_2011=method)
    assert result["계산"]["2011_퇴직가정액"]["적용금액"] == selected


def test_linked_retirement_tax_current():
    result = S.executive_retirement_limit("2026-12-31", 100_000_000, hire_date="2020-01-01",
                                         avg_pay_final=60_000_000, include_tax=True)
    tax = result["계산"]["퇴직소득세_연계"]
    assert tax["근속연수"] == 7
    assert tax["산출세액"] == I.retirement_tax_steps(84_000_000, 7, 2026)["산출세액"]


def test_linked_retirement_tax_transition():
    result = S.executive_retirement_limit("2016-12-31", 100_000_000, hire_date="2011-01-20",
                                         pay_3y_to_2019=300_000_000, include_tax=True,
                                         service_years_for_tax=8)
    tax = result["계산"]["퇴직소득세_연계"]
    assert tax["2012년까지_근속연수"] == 2
    assert tax["근속연수"] == 8
    assert tax["산출세액"] == I.retirement_tax_transition(100_000_000, 8, 2016, 2)["산출세액"]


@pytest.mark.parametrize(("overrides", "field"), [
    ({"retire_date": "2011-12-31"}, "retire_date"),
    ({"retire_date": "20250230"}, "retire_date"),
    ({"hire_date": "2026-01-01"}, "hire_date"),
    ({"hire_date": None}, "months_before_2012"),
    ({"months_2020_on": 13}, "months_2020_on"),
    ({"avg_pay_final": None}, "avg_pay_final"),
    ({"avg_pay_final": -1}, "avg_pay_final"),
    ({"pay_3y_to_retire": 1}, "pay_3y_to_retire"),
    ({"method_2011": "규정"}, "bylaw_amount_2011"),
])
def test_invalid_retirement_inputs(overrides, field):
    args = {"retire_date": "2025-12-31", "retirement_pay": 100, "hire_date": "2025-01-01", "avg_pay_final": 100}
    result = S.executive_retirement_limit(**(args | overrides))
    assert result["error"] == "입력 확인 필요 — 계산하지 않음"
    assert field in result["문제"][0]
    assert result["필요 입력"]
    assert "결과" not in result


@pytest.mark.parametrize("query", ["임원 퇴직소득 한도", "퇴직소득 한도초과", "executive severance"])
def test_find_executive_retirement_limit(query):
    assert S.find_tool(query)["결과"]["후보"][0]["도구"] == "executive_retirement_limit"
