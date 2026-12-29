"""afc1e09의 개시일·귀속연도 경계와 안내 문구를 표 및 실제 호출과 대조한다."""
import json
from importlib.resources import files

import pytest

from korean_tax_calc_mcp.audit.agents.precheck import Missing, corp, income
from korean_tax_calc_mcp.engine.rate_table import rate_bounds, rate_rows, select_rate


@pytest.mark.parametrize("name,start,through,value,source", [
    ("proc_multiyear.legacy_loss_years", 1, 2008, 5, "법률 제9267호 부칙 제3조"),
    ("cit.foreign_excluded_cost_note", 2022, None, True, "대통령령 제33265호 부칙 제10조"),
])
def test_new_year_rows(name, start, through, value, source):
    group, item = name.split(".")
    path = files("korean_tax_calc_mcp") / "data" / "rates" / (group + ".json")
    spec = json.loads(path.read_text(encoding="utf-8"))[item]
    assert spec["kind"] == "year" and "사업연도" in spec["basis"]
    assert rate_bounds(name) == (start, through)
    row, = rate_rows(name)
    assert row.start == start and type(row.start) is int
    assert row.value == value and type(row.value) is type(value)
    assert source in row.source
    assert select_rate(name, start - 1) is None
    assert select_rate(name, start) == row
    if through is None:
        assert select_rate(name, 9999) == row
    else:
        assert select_rate(name, through) == row
        assert select_rate(name, through + 1) is None


@pytest.mark.parametrize("start,period", [
    ("0001-01-01", 5), ("2008-12-31", 5), ("2009-01-01", 10),
    ("2019-12-31", 10), ("2020-01-01", 15), ("9999-12-31", 15),
])
def test_corporate_loss_period_at_fiscal_start(start, period):
    assert corp._limit_years(start) == period


@pytest.mark.parametrize("year", [2016, 2026])
def test_income_precheck_ordinary_year(year):
    assert income._Y({"귀속연도": year}) == year
    assert income._Y27({"귀속연도": year}) == (year, year)


def test_income_precheck_verified_rules_only():
    data = {"귀속연도": "2027"}
    assert income._Y27(data) == (2027, 2026)
    with pytest.raises(Missing) as exc:
        income._Y(data)
    assert str(exc.value) == "귀속연도 2027 — 이 규칙의 2027년 기준은 시행령 공포 전이거나 대조하지 않음"


@pytest.mark.parametrize("year", [2015, 2028])
def test_income_precheck_unsupported_year(year):
    for rule_year in (income._Y, income._Y27):
        with pytest.raises(Missing) as exc:
            rule_year({"귀속연도": year})
        assert str(exc.value) == f"귀속연도 {year} — 연도표(2016~2027) 밖"


@pytest.mark.parametrize("year,article", [
    (2019, "구 국제조세조정에 관한 법률 제4조"), (2020, "구 국제조세조정에 관한 법률 제4조"),
    (2021, "국제조세조정에 관한 법률 제7조"),
])
def test_expat_normal_price_article(call, year, article):
    result = call("expat_cost_recharge", {
        "year": year, "items": [{"급여": 1_000_000, "귀속": "현지법인", "청구액": 10_000}],
    })
    adjustment = next(j for j in result["판단"] if j["항목"] == "정상가격 조정")
    assert adjustment["근거"] == article
    assert f", {article}, " in result["근거"]


@pytest.mark.parametrize("year,attribution,notice", [
    (2022, "현지법인", False), (2023, "현지법인", True), (2024, "현지법인", False),
    (2023, "본사", False),
])
def test_expat_amendment_during_fiscal_year(call, year, attribution, notice):
    result = call("expat_cost_recharge", {"year": year, "items": [{"급여": 1_000_000, "귀속": attribution}]})
    assert "결과" in result
    if attribution == "본사":
        assert "주의" not in result
    assert any(s.startswith("2023년에 개시한 사업연도라도 2024.2.29.") for s in result.get("주의", [])) is notice


_OLD_PERIOD = "발생 당시 5년 — 법률 제17652호 부칙으로 10년"
_NEW_PERIOD = "10년 (법 제57조②, 법률 제17652호)"


@pytest.mark.parametrize("year,cost,period,notice", [
    (2020, 10_000_000, _OLD_PERIOD, False), (2021, 10_000_000, _NEW_PERIOD, False),
    (2022, 10_000_000, _NEW_PERIOD, True), (2023, 10_000_000, _NEW_PERIOD, True),
    (2022, 0, _NEW_PERIOD, False),
])
def test_foreign_credit_period_and_excluded_cost_notice(call, year, cost, period, notice):
    result = call("foreign_tax_credit", {
        "year": year, "base": 100_000_000, "base_includes_grossup": False, "method": "세액공제",
        "countries": [{"foreign_income": 50_000_000, "direct_tax": 6_000_000, "related_costs": cost}],
    })["결과"]
    assert result["이월공제기간_참고"] == period
    excluded = result["이월배제액"]
    assert (excluded > 0) == (cost > 0)
    if notice:
        assert result["확인 필요"] == (
            f"2023.1.1. 이후 발생한 국외원천소득분이면 이월배제액 {excluded:,}원은 공제받지 못한 사업연도의 다음 사업연도 소득금액 계산 때 손금 산입 가능"
            "(법인세법 시행령 제94조제15항 후단, 대통령령 제33265호 부칙 제10조). 2023.1.1. 전 발생분은 종전 규정에 따름(같은 부칙 제10조제2항)")
    else:
        assert "확인 필요" not in result


@pytest.mark.parametrize("year,verified", [(2026, False), (2027, True)])
@pytest.mark.parametrize("tool,args,key", [
    ("personal_loss_carryback_refund", {"loss": 100_000, "prior_base": 200_000, "prior_decided_tax": 20_000,
                                        "prior_all_business": True}, "대조"),
    ("loss_carryback_vs_carryforward", {"kind": "법인", "loss": 100_000, "prior_base": 200_000,
                                        "future_bases": [200_000]}, "대조"),
    ("commercial_rental_income", {"leases": [{"임대료_당기": 200_000}]}, "대조"),
    ("license_registration_tax", {"license_class": "제3종", "area": "군", "occasion": "신규·변경"}, "판단"),
    ("fire_facility_resource_tax", {"building_kind": "주택 외 건축물", "standard_value": 100_000_000}, "판단"),
])
def test_verified_year_note(call, year, verified, tool, args, key):
    result = call(tool, {"year": year, **args})
    assert "결과" in result
    assert (key in result) is verified


@pytest.mark.parametrize("year,verified", [(2026, False), (2027, True)])
def test_property_tax_verified_year_basis(call, year, verified):
    result = call("nonresidential_property_tax", {
        "year": year, "asset_class": "일반 상가 건축물", "standard_value": 100_000_000,
    })
    assert any(s.startswith("2026-12-21 확인: 지방세법 2027-01-01 시행본") for s in result["근거"]) is verified


@pytest.mark.parametrize("prior_years,tax", [(2, 1_491_960), (3, 1_432_560), (4, None)])
def test_retirement_prior_service_limit(call, prior_years, tax):
    result = call("retirement_income_tax", {
        "income": 30_000_000, "retire_year": 2019, "years_of_service": 3, "years_before_2013": prior_years,
    })
    if tax is None:
        assert result["문제"] == ["years_before_2013=4 — 근속연수 3년 이내"]
    else:
        assert result["결과"]["퇴직소득세"] == tax
