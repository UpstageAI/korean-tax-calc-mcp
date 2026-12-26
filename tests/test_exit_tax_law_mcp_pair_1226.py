"""세법 MCP(korean-tax-mcp) exit_tax_requirements_guide → 계산 MCP emigration_exit_tax 연결 시험.

tests/data/tax_mcp_exit_handoff.json은 세법 MCP가 낸 '결론'·'계산 다음 단계'를 그대로 옮긴 고정본이다.
판정(거주기간 5년·대주주·외국인근로자 제외)은 세법 MCP가 정하고, 계산 MCP는 넘겨받은 인자로 같은 쪽 결론을 내야 한다.
"""
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from tests import _tax_mcp_pair as P
from tests._helpers import call_raw

CASES = P.load("exit")
HOLD = [{"name": "가상 주식", "market_value": 1_000_000_000, "acquisition_cost": 200_000_000},
        {"name": "가상 국외주식", "market_value": 600_000_000, "acquisition_cost": 100_000_000, "foreign": True}]   # 5억원 초과 — 2027 출국분부터 대상


# 판정 항목별 읽는 법 — 값이 이 집합에 들면 요건을 갖춤. None은 납세의무 결론에 쓰지 않는 항목(대상 종목 범위)
RULES = {"시행 시기": {"해당"}, "거주기간 5년(제118조의9제1항제1호)": {"충족"}, "대주주(제118조의9제1항제2호)": {"충족"},
         "외국인근로자 국외주식등 제외(시행령 제178조의8제2항제2호)": None}


def _law_has(case):
    """세법 MCP 판정 값을 항목 이름별로 읽어 가름(결론 문구에 기대지 않음)."""
    v = [x for x in P.read(case, RULES).values() if x != "skip"]
    assert "?" not in v, case["판정"]
    return all(x == "ok" for x in v)


def _ids(c):
    return c["이름"]


@pytest.mark.parametrize("case", CASES, ids=_ids)
def test_handoff_args_fit_calc_inputs(case):
    if not case["도구"]:
        assert not case["인자"]
        return
    assert P.tool_name(case) == "emigration_exit_tax"
    P.check_args(case)


@pytest.mark.parametrize("case", [c for c in CASES if c["도구"] and not set(c["채울 인자"]) - {"holdings"}], ids=_ids)
def test_calc_reaches_same_conclusion(case):
    r = call_raw("emigration_exit_tax", {**case["인자"], "holdings": HOLD})
    assert "error" not in r, r
    law_has = _law_has(case)
    assert (r["결과"]["납세의무"] == "있음") == law_has, (case["이름"], r["결과"])
    if law_has:
        foreign = next(x for x in r["종목"] if x.get("국외주식등"))
        in_scope = case["인자"]["departure_date"] >= "2027-01-01" and not case["인자"].get("foreign_worker_exempt")
        assert (foreign.get("대상") != "제외") == in_scope, (case["이름"], foreign)
    if law_has and case["인자"]["departure_date"] >= "2019-01-01":
        sale = [{**HOLD[0], "sale_price": 800_000_000, "sale_date": "2027-12-15"}, HOLD[1]]
        after = call_raw("emigration_exit_tax_after_sale", {**case["인자"], "holdings": sale})
        assert "error" not in after and after["결과"]["출국 때 산출세액"] == r["결과"]["산출세액"]


def test_pre_2018_and_unsettled_cases():
    pre = next(c for c in CASES if c["결론"].startswith("납세의무 없음 — 2018.1.1. 전"))
    r = call_raw("emigration_exit_tax", {"departure_date": pre["입력"]["departure_date"], "residence_years_in_10": 10,
                                         "major_shareholder": True, "holdings": HOLD})
    assert r["결과"]["납세의무"] == "없음"
    # 세법 MCP가 확인 필요로 둔 인자는 넘기지 않음 — 계산 MCP는 그 인자 없이 계산하지 않음
    for c in CASES:
        if c["결론"].startswith("확인 필요"):
            missing = set(c["채울 인자"]) - {"holdings"}
            assert missing and not missing & set(c["인자"])
            with pytest.raises(ToolError) as e:
                call_raw("emigration_exit_tax", {**c["인자"], "holdings": HOLD})
            assert all(m in str(e.value) for m in missing), str(e.value)


def test_boundary_values_cross_five_years_the_same_way():
    by = {c["이름"]: c for c in CASES}
    assert by["연속 5년 딱 채움(2021-07-01~)"]["인자"]["residence_years_in_10"] >= 5
    assert by["연속 5년 하루 모자람(2021-07-02~)"]["인자"]["residence_years_in_10"] < 5


def test_foreign_worker_exemption_changes_the_tax():
    c = next(x for x in CASES if x["인자"].get("foreign_worker_exempt"))
    on = call_raw("emigration_exit_tax", {**c["인자"], "holdings": HOLD})["결과"]
    off = call_raw("emigration_exit_tax", {**c["인자"], "foreign_worker_exempt": False, "holdings": HOLD})["결과"]
    assert on["양도소득금액"] == 800_000_000 and off["양도소득금액"] == 1_300_000_000 and on["산출세액"] < off["산출세액"]


def test_2026_2027_edge_switches_foreign_shares():
    by = {c["이름"]: c for c in CASES}
    a = call_raw("emigration_exit_tax", {**by["2026-12-31 출국(개정 전 마지막 날)"]["인자"], "holdings": HOLD})["결과"]
    b = call_raw("emigration_exit_tax", {**by["2027-01-01 출국(개정 첫날)"]["인자"], "holdings": HOLD})["결과"]
    assert (a["양도소득금액"], b["양도소득금액"]) == (800_000_000, 1_300_000_000)


def test_every_judgement_name_has_a_rule():
    for c in CASES:
        P.read(c, RULES)
