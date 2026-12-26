"""숫자를 문자열·객체·배열과 함께 받는 칸도 참거짓은 계산 전에 거부한다."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from korean_tax_calc_mcp.server import _numeric_schema, mcp


SAMPLES = json.loads((Path(__file__).parent / "data" / "tool_contract_calls.json").read_text(encoding="utf-8"))
UNION_FIELDS = [
    ("vat_housing_land_rent_split", "rate"),
    ("vat_inventory_input_credit", "value_added_rate"),
    ("rent_tax_credit", "exclusive_area"),
    ("corporate_deemed_rent_income", "rate"),
    ("estimated_business_income", "base_rate"),
    ("estimated_business_income", "simple_rate"),
    ("estimated_business_income", "multiplier"),
    ("liquidation_income", "assets_realized"),
    ("unlisted_stock_valuation", "net_asset"),
    ("commercial_rental_income", "rate"),
]


def test_union_numeric_fields_are_all_listed():
    found = []
    for tool in mcp._tool_manager.list_tools():
        for field, schema in tool.parameters.get("properties", {}).items():
            if _numeric_schema(schema) and "anyOf" in schema:
                kinds = {part.get("type") for part in schema["anyOf"]} - {"null"}
                if not kinds <= {"integer", "number"}:
                    found.append((tool.name, field))
    assert sorted(found) == sorted(UNION_FIELDS)


@pytest.mark.parametrize("name,field", UNION_FIELDS)
def test_union_numeric_field_rejects_bool(name, field):
    meta = mcp._tool_manager.get_tool(name).fn_metadata
    args = {k: v for k, v in SAMPLES[name].items() if k not in ("_파일", "_먼저", "_mock")}
    for flag in (True, False):
        with pytest.raises(ValidationError) as exc:
            meta.arg_model.model_validate({**args, field: flag})
        assert any(e["loc"] == (field,) and "숫자 칸에 참거짓" in e["msg"] for e in exc.value.errors())


@pytest.mark.parametrize("name,field", UNION_FIELDS)
def test_union_numeric_field_keeps_non_bool_values(name, field):
    meta = mcp._tool_manager.get_tool(name).fn_metadata
    args = {k: v for k, v in SAMPLES[name].items() if k not in ("_파일", "_먼저", "_mock")}
    if field in args:
        assert meta.validate_arguments(args)[field] == args[field]
