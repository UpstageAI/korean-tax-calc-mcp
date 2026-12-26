"""중첩 숫자 칸 하나를 바꿨을 때 오류 위치와 정상 금액을 함께 확인한다."""
import json
from copy import deepcopy
from pathlib import Path

import pytest

from korean_tax_calc_mcp.workbook_export.reserves import _유보_기초


SAMPLES = json.loads((Path(__file__).parent / "data/tool_contract_calls.json").read_text(encoding="utf-8"))


def assert_issue(result, field):
    assert result.get("error")
    assert field in str(result.get("문제", result["error"]))
    assert "결과" not in result


@pytest.mark.parametrize("field", ["급여", "사회보험", "체재비", "청구액", "국외근로_개월", "마크업", "공통비율"])
def test_expat_item(call, field):
    name = "expat_cost_recharge"
    item = {"급여": 10_000, "사회보험": 1000, "체재비": 200, "청구액": 1500, "국외근로_개월": 2,
            "귀속": "공통", "공통비율": 0.5, "마크업": 0.05}
    args = {"year": 2025, "items": [item]}
    totals = call(name, args)["결과"]["합계"]
    assert (totals["정상청구액"], totals["청구액"], totals["근로자_비과세"]) == (5880, 1500, 2_000_000)
    for flag in (True, False):
        assert_issue(call(name, {**args, "items": [{**item, field: flag}]}), f"items[0].{field}")


def test_business_income_item(call):
    name = "personal_deduction"
    args = deepcopy(SAMPLES[name])
    person = args["persons"][0]
    for value in (1_000_001, "1000001", True, False):
        person["income_items"] = [{"kind": "사업소득금액", "amount": value}]
        result = call(name, args)
        if isinstance(value, bool):
            assert_issue(result, "income_items[0].amount")
        else:
            spouse = result["결과"]["사람별"][1]
            assert spouse["소득처리내역"][0]["반영금액"] == 1_000_001
            assert spouse["기본공제"] is False


@pytest.mark.parametrize("field", ["수령액", "환산소득_2002이후", "환산소득_전체", "과세제외기여금"])
def test_pension_detail(call, field):
    name = "pension_income"
    detail = {"수령액": 10_000_000, "환산소득_2002이후": 1, "환산소득_전체": 2, "과세제외기여금": 100}
    for value in (detail[field], str(detail[field]), True, False):
        result = call(name, {"year": 2025, "public_pension_detail": {**detail, field: value}})
        if isinstance(value, bool):
            assert_issue(result, f"public_pension_detail.{field}")
        else:
            assert result["결과"]["총연금액"] == 4_999_900


@pytest.mark.parametrize("tool,field,account,sign", [
    ("bad_debt_adjustment", "prior_excess", "대손충당금", 1),
    ("retirement_allowance_adjustment", "prior_disallowed", "퇴직급여충당금", 1),
    ("retirement_allowance_adjustment", "prior_deducted", "퇴직연금충당금", -1),
    ("tax_adjustment_schedule", "amount", "준비금", 1),
])
def test_workbook_opening_balance(call, tmp_path, monkeypatch, tool, field, account, sign):
    monkeypatch.setenv("KTCM_WORK_DIR", str(tmp_path))
    args = deepcopy(SAMPLES[tool])
    calls = [{"label": "기초", "tool": tool, "args": args}]
    target = args
    if field == "prior_deducted":
        target = args["pension"] = {"asset_closing": 1000}
    elif field == "amount":
        target = {"name": account}
        args["opening_reserves"] = [target]
    for value in (100, True, False):
        target[field] = value
        if isinstance(value, bool):
            with pytest.raises(ValueError, match=field):
                _유보_기초(lambda name: 0 if name == tool else None, calls, [{}])
            for layout in ("forms", "steps"):
                result = call("export_workbook", {"title": "유보", "calls": calls, "layout": layout})
                assert_issue(result, field)
            assert not list(tmp_path.glob("*.xlsx"))
        else:
            balances = _유보_기초(lambda name: 0 if name == tool else None, calls, [{}])
            assert balances[account] == sign * value


@pytest.mark.parametrize("name,group,field,result_key,expected", [
    ("emigration_exit_tax", "holdings", field, "산출세액", 119_500_000)
    for field in ("market_value", "acquisition_cost")
] + [
    ("emigration_exit_tax_after_sale", "holdings", field, "출국 때 산출세액", 184_375_000)
    for field in ("market_value", "acquisition_cost", "sale_price", "foreign_tax")
] + [
    ("unlisted_stock_valuation", "net_asset", field, "1주당_평가액", 48_000)
    for field in ("자산_장부가액", "부채_장부가액")
] + [
    ("bundled_supply_split", "standard_value", field, "부가가치세", 30_000_000)
    for field in ("building", "land")
])
def test_nested_amounts_changing_tax_or_value(call, name, group, field, result_key, expected):
    args = deepcopy(SAMPLES[name])
    assert call(name, args)["결과"][result_key] == expected
    target = args[group][0] if isinstance(args[group], list) else args[group]
    for flag in (True, False):
        target[field] = flag
        assert_issue(call(name, args), field)
