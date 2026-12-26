"""공개 숫자 칸의 원래 값을 MCP·SDK 양쪽에서 변환 전에 확인한다."""
import asyncio
import json
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

from korean_tax_calc_mcp.server import mcp
from tests._helpers import call_raw


DATA = Path(__file__).parent / "data"
SAMPLES = json.loads((DATA / "tool_contract_calls.json").read_text(encoding="utf-8"))
CONTRACT = json.loads((DATA / "tool_contract.json").read_text(encoding="utf-8"))
ENGINE_ISSUES = {
    ("provision_reserve_ledger", "expected_usage_rate"): "expected_usage_rate — 회계가 충당부채를 설정할 때 본 사용률(0~1)",
    ("provision_reserve_ledger", "cost_ratio"): "cost_ratio — 적립액 1원을 쓸 때 회사가 부담하는 금액의 비율(0 초과 1 이하)",
    ("resident_tax_business", "area"): "area(사업소 연면적, ㎡)는 0 이상",
    ("tunnelling_gift", "sales_total"): "sales_total={flag} — 총 매출액(원)은 0 이상의 숫자",
    ("tunnelling_gift_nts", "sales_total"): "sales_total={flag} — 총 매출액(원)은 0 이상의 숫자",
}


def numeric_fields():
    for name in sorted(SAMPLES):
        for field, spec in CONTRACT[name]["입력"]["properties"].items():
            types = {part.get("type") for part in spec.get("anyOf", [spec])}
            types.discard("null")
            if types in ({"integer"}, {"number"}, {"integer", "number"}):
                yield name, field


@pytest.mark.parametrize("name,field", list(numeric_fields()))
def test_numeric_field_rejects_bool_on_both_paths(name, field, monkeypatch):
    manager = mcp._tool_manager
    args = {k: v for k, v in SAMPLES[name].items() if k not in ("_파일", "_먼저", "_mock")}
    engine_issue = ENGINE_ISSUES.get((name, field))
    unconfirmed_unit = name in ("vehicle_tax_proration", "vehicle_tax_prepaid_refund") and field == "truncate_unit"

    def unexpected_calculation(**kwargs):
        pytest.fail(f"{name}.{field}의 참거짓 값이 계산 함수에 도달함")

    if engine_issue is None and not unconfirmed_unit:
        monkeypatch.setattr(manager.get_tool(name), "fn", unexpected_calculation)
    for flag in (True, False):
        bad = {**args, field: flag}
        if unconfirmed_unit:
            expected = {"상태": "미확인", "필요_입력": [field], "안내": "확정된 1원 또는 10원 단위 버림만 계산할 수 있습니다."}
            assert call_raw(name, bad) == expected
            assert asyncio.run(manager.call_tool(name, bad, context=None)) == expected
        elif engine_issue:
            expected = engine_issue.format(flag=flag)
            for result in (call_raw(name, bad), asyncio.run(manager.call_tool(name, bad, context=None))):
                assert result.get("문제", [result["error"]]) == [expected]
                assert "결과" not in result and "합계" not in result
        else:
            for invoke in (mcp.call_tool, manager.call_tool):
                with pytest.raises(ToolError) as exc:
                    asyncio.run(invoke(name, bad, context=None))
                cause = exc.value.__cause__
                assert isinstance(cause, ValidationError)
                issue, = cause.errors()
                assert issue["loc"] == (field,)
                assert "숫자 칸에 참거짓" in issue["msg"]


@pytest.mark.parametrize("name,field,value,parsed", [
    ("corporate_tax", "base", 100, 100),
    ("corporate_tax", "base", 100.0, 100),
    ("corporate_tax", "base", "100", 100),
    ("corporate_tax", "base", None, None),
    ("emigration_exit_tax", "residence_years_in_10", 7.5, 7.5),
    ("emigration_exit_tax", "residence_years_in_10", "7.5", 7.5),
    ("corporate_tax", "small_rental_corp", True, True),
    ("corporate_tax", "small_rental_corp", False, False),
])
def test_model_preserves_numeric_coercion_and_flags(name, field, value, parsed):
    args = {**SAMPLES[name], field: value}
    actual = mcp._tool_manager.get_tool(name).fn_metadata.validate_arguments(args)[field]
    assert type(actual) is type(parsed) and actual == parsed


def test_stdio_rejects_boolean_tax_base_and_keeps_numeric_string():
    from tests.test_entry_tool_catalog import stdio_peer

    with stdio_peer() as peer:
        for value in (100, "100"):
            result = peer.call("corporate_tax", year=2025, base=value)["결과"]
            assert (result["과세표준"], result["산출세액"]) == (100, 9)
        for flag in (True, False):
            reply = peer.request("tools/call", {"name": "corporate_tax", "arguments": {"year": 2025, "base": flag}})
            assert reply["isError"]
            message = reply["content"][0]["text"]
            assert "base" in message and "숫자 칸에 참거짓" in message
