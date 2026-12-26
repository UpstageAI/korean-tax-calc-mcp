import asyncio
import json

from mcp.types import CallToolResult, TextContent

from korean_tax_calc_mcp import server


def test_calculation_text_is_compact_json():
    response = asyncio.run(server.mcp.call_tool("corporate_tax", {"base": 300_000_000, "year": 2026}))
    block, = response.content
    assert block.text == json.dumps(json.loads(block.text), ensure_ascii=False, separators=(",", ":"))
    assert '"결과":{' in block.text and not response.is_error


def test_strings_and_lists_keep_their_text_blocks():
    mcp = server._TaxCalculatorServer("test")
    literal = '{\n  "문자열": "안의 공백"\n}'

    @mcp.tool()
    def plain() -> str:
        return literal

    @mcp.tool(structured_output=False)
    def mixed() -> list:
        return [literal, [{"첫째": 1, "둘째": "두 칸"}]]

    plain_result = asyncio.run(mcp.call_tool("plain", {}))
    assert [b.text for b in plain_result.content] == [literal]
    mixed_result = asyncio.run(mcp.call_tool("mixed", {}))
    assert [b.text for b in mixed_result.content] == [literal, '{"첫째":1,"둘째":"두 칸"}']


def test_structured_output_keeps_its_schema_and_data():
    mcp = server._TaxCalculatorServer("test")

    @mcp.tool(structured_output=True)
    def amounts() -> dict[str, int]:
        return {"을": 2, "갑": 1}

    assert mcp._tool_manager.get_tool("amounts").output_schema
    response = asyncio.run(mcp.call_tool("amounts", {}))
    assert response.structured_content == {"을": 2, "갑": 1}
    assert [b.text for b in response.content] == ['{"을":2,"갑":1}']


def test_explicit_error_result_preserves_its_text():
    mcp = server._TaxCalculatorServer("test")
    message = '{\n  "오류": "문구 보존"\n}'

    @mcp.tool()
    def problem() -> CallToolResult:
        return CallToolResult(is_error=True, content=[TextContent(type="text", text=message)])

    response = asyncio.run(mcp.call_tool("problem", {}))
    assert response.is_error and response.structured_content is None
    assert [b.text for b in response.content] == [message]
