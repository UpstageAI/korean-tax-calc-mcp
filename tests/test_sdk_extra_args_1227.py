import asyncio
import json
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

from korean_tax_calc_mcp.server import mcp


SAMPLES = json.loads((Path(__file__).parent / "data/tool_contract_calls.json").read_text(encoding="utf-8"))


def test_all_registered_input_models_forbid_extra():
    tools = mcp._tool_manager.list_tools()
    assert {tool.name for tool in tools} == SAMPLES.keys()
    assert [tool.name for tool in tools if tool.fn_metadata.arg_model.model_config.get("extra") != "forbid"] == []


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_sdk_call_rejects_extra_before_running_tool(name, monkeypatch):
    manager = mcp._tool_manager
    args = {k: v for k, v in SAMPLES[name].items() if k not in ("_파일", "_먼저", "_mock")}
    args["__unknown_argument__"] = 1

    def unexpected_call(**kwargs):
        pytest.fail(f"{name} 입력 검증에서 모르는 인자가 통과함")

    monkeypatch.setattr(manager.get_tool(name), "fn", unexpected_call)
    with pytest.raises(ToolError) as error:
        asyncio.run(manager.call_tool(name, args, context=None))
    cause = error.value.__cause__
    assert isinstance(cause, ValidationError)
    issue, = cause.errors()
    assert (issue["loc"], issue["type"]) == (("__unknown_argument__",), "extra_forbidden")


@pytest.mark.parametrize("name,args,expected", [
    ("corporate_tax", {"year": 2025},
     "corporate_taxArguments_NoExtra\nbase\n  Field required [type=missing, input_value={'year': 2025}, input_type=dict]"),
    ("calc_acquisition_house", {"house_count": "wrong"},
     "calc_acquisition_houseArguments\nhouse_count\n  Input should be a valid integer, unable to parse string as an integer "
     "[type=int_parsing, input_value='wrong', input_type=str]"),
])
def test_mcp_validation_keeps_model_name_and_message(name, args, expected):
    with pytest.raises(ToolError) as error:
        asyncio.run(mcp.call_tool(name, args))
    # 모델 이름(첫 줄)과 칸·오류 종류는 이 서버가 정한다. 그 뒤 꾸밈(입력값 표시 등)은 pydantic 판마다 다를 수 있어 앞부분만 본다.
    got, want = str(error.value).splitlines(), f"Error executing tool {name}: 1 validation error for {expected}".splitlines()
    assert got[:2] == want[:2]
    assert got[2].split(" [")[0] == want[2].split(" [")[0]
    assert want[2].split("[type=")[1].split(",")[0] in got[2]
