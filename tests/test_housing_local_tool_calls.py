"""Discover and call both calculators with synthetic inputs through MCP."""

import pytest

from korean_tax_calc_mcp.engine.calc_housing_holding import housing_holding_tax
from korean_tax_calc_mcp.engine.calc_local_income import local_comprehensive_income_tax
from tests.test_entry_tool_catalog import stdio_peer


HOUSING = "housing_holding_tax"
LOCAL = "local_comprehensive_income_tax"


def check_engine(response, expected):
    # MCP may add call history and workbook guidance to the engine's response.
    assert {key: response[key] for key in expected} == expected


def test_discover_select_and_call():
    examples = [
        ("주택분 보유세", HOUSING, {"year": 2025, "house_count": 2,
                              "assessment": {"year": 2025, "source": "명세서", "tax_base": 0}}),
        ("개인지방소득세 종합소득분", LOCAL, {"year": 2025, "tax_base": 0}),
    ]
    with stdio_peer() as peer:
        assert set(peer.listing()) == {"find_tool"}
        for query, name, args in examples:
            match = peer.call("find_tool", query=query)["결과"]["후보"][0]
            assert (match["도구"], match["묶음"]) == (name, "local_tax")
            assert peer.call(match["도구"], **args)["결과"]["과세표준"] == 0
        for group in ("local_tax", "full"):
            peer.call("find_tool", group=group)
            listing = peer.listing()
            for _, name, args in examples:
                assert args.keys() <= listing[name]["inputSchema"]["properties"].keys()
                assert peer.call(name, **args)["호출_id"]

        for name, args, field in [
            (HOUSING, {"homes": [{"home_id": "가", "year": 2025, "official_price": 10.5}]}, "official_price"),
            (LOCAL, {"tax_base": 10.5}, "tax_base"),
        ]:
            reply = peer.request("tools/call", {"name": name, "arguments": {"year": 2025, **args}})
            assert reply["isError"] and field in reply["content"][0]["text"]


@pytest.mark.parametrize("year", range(2023, 2027))
def test_housing_credits_and_as_of(call, year):
    args = {
        "year": year, "as_of": f"{year}-06-01", "one_household_one_home": True,
        "homes": [{"home_id": "가", "year": year, "official_price": 1_700_000_000,
                   "acquisition_date": f"{year - 10}-06-01"}],
        "birth_date": f"{year - 68}-06-01",
        "assessment": {"source": "명세서", "year": year, "property_tax_credit": 100_000,
                       "cap_deduction": 20_000},
    }
    out = call(HOUSING, args)
    check_engine(out, housing_holding_tax(**args))
    assert out["근거"]["as_of"] == args["as_of"]
    result = out["결과"]
    assert result["과세표준"] == 300_000_000
    assert result["1세대 1주택 세액공제"] == 980_000
    assert result["농어촌특별세 산출세액"] == 80_000


@pytest.mark.parametrize(("statement", "missing"), [
    ({}, "공제할 재산세액"), ({"property_tax_credit": 0}, "세부담상한"),
])
def test_housing_unconfirmed_amounts(call, statement, missing):
    args = {"year": 2025, "house_count": 2, "assessment": {
        "year": 2025, "source": "명세서", "tax_base": 100_000_000, **statement,
    }}
    out = call(HOUSING, args)
    check_engine(out, housing_holding_tax(**args))
    assert out["상태"] == "자료 필요" and missing in out["필요자료"][0]
    assert "농어촌특별세 산출세액" not in out["결과"]


@pytest.mark.parametrize("fields", [
    {"year": 2022}, {"year": 2027}, {"scope": "법인"}, {"scope": "토지분"},
    {"request": "고지세액"}, {"request": "세부담상한"},
])
def test_housing_outside_scope(call, fields):
    args = {"year": 2025, **fields}
    out = call(HOUSING, args)
    check_engine(out, housing_holding_tax(**args))
    assert out["상태"] == "지원 밖" and "결과" not in out


@pytest.mark.parametrize("year", range(2021, 2027))
def test_local_direct_and_national_handoff(call, year):
    national = {"year": year, "base": 20_000_000}
    record = {"tool": "income_tax", "args": national, "data": call("income_tax", national)}
    args = {"year": year, "local_credit": 15_000, "local_reduction": 5_000,
            "prepayments": [{"year": year, "kind": "특별징수", "amount": 200_000}]}
    for source in ({"tax_base": national["base"]}, {"national_call": record}):
        inputs = {**args, **source}
        out = call(LOCAL, inputs)
        check_engine(out, local_comprehensive_income_tax(**inputs))
        result = out["결과"]
        assert result["산출세액"] == (192_000 if year <= 2022 else 174_000)
        assert result["환급·충당 대상액"] == 220_000 - result["산출세액"]
        assert result["납부할 금액(10원 미만 버림)"] == 0


def test_local_rounding_after_prepayment(call):
    args = {"year": 2025, "tax_base": 20_000_000, "local_credit": 15_000, "local_reduction": 5_000,
            "prepayments": [{"year": 2025, "kind": "수시부과", "amount": 40_001}]}
    out = call(LOCAL, args)
    check_engine(out, local_comprehensive_income_tax(**args))
    assert out["결과"]["차감납부세액"] == 113_999
    assert out["결과"]["납부할 금액(10원 미만 버림)"] == 113_990


@pytest.mark.parametrize("fields", [
    {"year": 2020}, {"year": 2028}, {"income_type": "양도소득"},
    {"tax_base": None}, {"prepayments": [{"year": 2024, "kind": "수시부과", "amount": 500}]},
    {"prepayments": [{"year": 2025, "kind": "특별징수", "amount": 5.5}]},
])
def test_local_engine_errors(call, fields):
    args = {"year": 2025, "tax_base": 0, **fields}
    out = call(LOCAL, args)
    check_engine(out, local_comprehensive_income_tax(**args))
    assert out["error"] and "결과" not in out


def test_local_unsupported_work(call):
    out = call(LOCAL, {"year": 2025, "tax_base": 20_000_000, "request": "특별징수"})
    assert out["상태"] == "지원 밖" and "결과" not in out


@pytest.mark.parametrize("request_type", ["분납", "분할납부"])
def test_local_ineligible_installment_keeps_final_return(call, request_type):
    args = {"year": 2025, "tax_base": 20_000_000}
    ordinary = call(LOCAL, args)
    out = call(LOCAL, {**args, "request": request_type})
    assert out["상태"] == "분납 대상 아님" and "error" not in out
    assert out["결과"] == ordinary["결과"]
    assert out["납부할 금액"] == out["결과"]["납부할 금액(10원 미만 버림)"] == 174_000
    assert out["분납할 금액"] == 0
