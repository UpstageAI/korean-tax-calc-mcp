"""인정이자 익금산입의 귀속 소득과 사건일에 따른 제106조 다목·라목 판정."""
from datetime import date

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from korean_tax_calc_mcp.server_tools.corporate_limits import RecipientIncome
from korean_tax_calc_mcp.tools_cit import _business_disposition, _disposition_edition
from scripts.generate_tool_contract import call


LOAN = {"year_end": "2025-12-31", "movements": [{"date": "2025-01-01", "amount": 100_000_000}]}


def calculate(facts, **args):
    return call("deemed_interest", {**LOAN, "recipient_income": facts, **args})


@pytest.mark.parametrize("kind,included,expected", [
    ("내국법인", True, "기타사외유출"),
    ("외국법인", True, "기타사외유출"),
    ("외국법인", False, "기타소득"),
    ("거주자 개인사업자", True, "기타사외유출"),
    ("거주자 개인사업자", False, "기타소득"),
    ("비거주자 개인사업자", True, "기타사외유출"),
    ("비거주자 개인사업자", False, "기타소득"),
])
def test_income_of_recipient(kind, included, expected):
    response = calculate({"kind": kind, "included": included, "event_on": "2025-01-01"})
    result = response["결과"]
    disposition = result["소득처분"]
    assert (disposition["귀속자"], disposition["처분"]) == (kind, expected)
    assert disposition["금액"] == result["익금산입"] == 4_600_000
    assert "2025-01-01 시행, MST 267755" in disposition["근거"] in response["근거"]
    assert disposition["사건일"] == disposition["원문 기준일"] == "2025-01-01"
    if included:
        assert "다목 단서" in disposition["근거"] and "원천징수" not in disposition
    else:
        assert "라목" in disposition["근거"] and "확인 필요" in disposition["원천징수"]


@pytest.mark.parametrize("kind,category,condition", [
    ("외국법인", "법인", "외국법인 국내사업장의 각 사업연도 소득"),
    ("비거주자 개인사업자", "개인사업자", "비거주자 국내사업장의 사업소득"),
    (None, "법인", "내국법인 또는 외국법인 국내사업장의 각 사업연도 소득"),
])
def test_unconfirmed_income_returns_both_dispositions(kind, category, condition):
    response = calculate({"kind": kind, "event_on": "2025-01-01"}, recipient=category)
    disposition = response["결과"]["소득처분"]
    assert disposition["처분"] == "경우별" and disposition["금액"] == 4_600_000
    cases = disposition["경우별"]
    assert cases["소득 구성"]["처분"] == "기타사외유출"
    assert cases["소득 미구성"]["처분"] == "기타소득"
    assert "원천징수" not in cases["소득 구성"] and "확인 필요" in cases["소득 미구성"]["원천징수"]
    assert condition in disposition["확인할 것"][0]


@pytest.mark.parametrize("year_end,effective,mst", [
    ("2016-06-30", "2016-06-23", "184006"),
    ("2019-02-11", "2019-01-01", "205126"),
    ("2019-02-12", "2019-02-12", "207806"),
    ("2019-02-28", "2019-02-12", "207806"),
    ("2021-01-04", "2021-01-01", "214263"),
    ("2021-01-05", "2021-01-05", "227497"),
    ("2022-03-01", "2022-02-18", "240663"),
    ("2022-03-02", "2022-02-18", "240663"),
    ("2025-01-01", "2025-01-01", "267755"),
    ("2025-06-03", "2025-02-28", "269543"),
    ("2025-06-04", "2025-06-04", "269543"),
    ("2025-12-31", "2025-11-28", "279963"),
    ("2026-12-03", "2026-12-03", "292121"),
    ("2026-12-27", "2026-12-03", "292121"),
    ("2026-12-28", "2026-12-03", "292121"),
    ("2027-01-01", "2026-12-03", "292121"),
])
def test_year_end_selects_verified_edition(year_end, effective, mst):
    response = calculate({"kind": "외국법인", "included": False}, year_end=year_end,
                         movements=[{"date": year_end, "amount": 100_000_000}])
    disposition = response["결과"]["소득처분"]
    assert disposition["처분"] == "기타소득"
    assert disposition["금액"] == response["결과"]["익금산입"] > 0
    assert f"{effective} 시행, MST {mst}" in disposition["근거"] in response["근거"]
    assert disposition["원문 기준일"] == disposition["사건일"] == year_end


@pytest.mark.parametrize("event_on,effective,mst", [
    (date(2014, 1, 1), date(2014, 1, 1), "132504"),
    (date(2014, 12, 30), date(2014, 11, 19), "163132"),
    (date(2015, 1, 1), date(2014, 12, 31), "165890"),
])
def test_edition_preceding_supported_calculation_years(event_on, effective, mst):
    assert _disposition_edition(event_on) == (effective, mst)


def test_unverified_dates_request_source():
    year_end = "2013-12-31"
    response = calculate({"kind": "외국법인"}, year_end=year_end, movements=[])
    assert "원문 필요" in response["error"] and year_end in response["error"]
    assert "결과" not in response


@pytest.mark.parametrize("effective,mst", [
    ("2014-01-01", "132504"), ("2016-02-12", "181075"), ("2019-02-12", "207806"),
    ("2020-02-11", "214263"), ("2021-01-05", "227497"), ("2021-02-17", "229325"),
])
def test_clauses_in_each_revision_of_article_106(effective, mst):
    event_on = date.fromisoformat(effective)
    edition = _disposition_edition(event_on)
    facts = RecipientIncome(kind="외국법인")
    cases = _business_disposition(None, facts, 100, event_on, edition)["경우별"]
    source = f"법인세법 시행령 제106조제1항제1호 ({effective} 시행, MST {mst})"
    proviso = ("다만, 그 분여된 이익이 내국법인 또는 외국법인의 국내사업장의 각 사업연도의 소득이나 "
               "거주자 또는 「소득세법」 제120조에 따른 비거주자의 국내사업장의 사업소득을 구성하는 경우에 한한다.")
    clause_ra = "귀속자가 가목 내지 다목외의 자인 경우에는 그 귀속자에 대한 기타소득"
    assert cases["소득 구성"]["처분"] == "기타사외유출"
    assert source in cases["소득 구성"]["근거"] and proviso in cases["소득 구성"]["근거"]
    assert cases["소득 미구성"]["처분"] == "기타소득"
    assert source in cases["소득 미구성"]["근거"] and clause_ra in cases["소득 미구성"]["근거"]


def test_no_disposition_without_inclusion():
    result = calculate({"kind": "외국법인", "event_on": "2025-01-01"}, charged_rate=0.045)["결과"]
    disposition = result["소득처분"]
    assert disposition["처분"] == "해당 없음" and disposition["금액"] == result["익금산입"] == 0
    assert "원천징수" not in disposition and "경우별" not in disposition


@pytest.mark.parametrize("args,problem", [
    ({"foreign_related": True}, "국제조세조정"),
    ({"recipient": "주주"}, "recipient"),
    ({"recipient": "개인사업자"}, "recipient"),
    ({"fiscal_start": "2025-02-01"}, "사업연도"),
])
def test_inconsistent_inputs(args, problem):
    response = calculate({"kind": "외국법인", "event_on": "2025-01-01"}, **args)
    assert problem in response["error"]


def test_omitting_income_facts_preserves_legacy_result():
    plain = call("deemed_interest", LOAN)
    assert "소득처분" not in plain["결과"]
    legacy = call("deemed_interest", {**LOAN, "recipient": "법인"})
    assert legacy["결과"] == {
        **plain["결과"], "소득처분": {"귀속자": "법인", "처분": "기타사외유출", "금액": 4_600_000,
                              "근거": "법인세법 시행령 제89조제3항·제106조제1항제1호 다목", "원문 기준일": "2025-01-01"}}
    assert legacy["근거"] == plain["근거"]
    assert calculate(None, recipient="법인")["결과"] == legacy["결과"]


def test_old_unknown_argument_message_with_recipient():
    with pytest.raises(ToolError) as exc:
        call("deemed_interest", {**LOAN, "recipient": "법인", "zzz": 1})
    assert "recipient" in str(exc.value) and "recipient_income" not in str(exc.value)
