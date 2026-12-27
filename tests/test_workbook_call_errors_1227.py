"""하위 호출 오류 사전을 직접 호출, 내보내기 응답, 엑셀 사이에서 대조한다."""
import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from openpyxl import load_workbook

from korean_tax_calc_mcp import server
from korean_tax_calc_mcp.workbook_export.request import sdk_message
from tests._helpers import call_raw


pytestmark = pytest.mark.usefixtures("workbook_work_dir")


@pytest.mark.parametrize("tool,args,exception", [
    pytest.param("corporate_tax", {"base": None, "year": 2025}, False, id="tool-input"),
    pytest.param("minimum_tax_adjustment", {
        "year": 2025, "sme": False, "net_income": 100_000, "income_add": 0, "income_deduct": 0,
        "credits": [{"code": "없는 코드", "current": 1}],
    }, False, id="allowed-values"),
    pytest.param("corporate_tax", {"base": 1}, True, id="missing-field"),
    pytest.param("corporate_tax", {"base": 1, "Year": 2025}, True, id="unknown-argument"),
    pytest.param("child_tax_credit", {"year": 2025, "children": [{"age": True}]}, False, id="nested-bool"),
])
def test_error_matches_direct_call_and_cells(tmp_path, tool, args, exception):
    # 반복 호출 안내가 달라지지 않도록 두 경로 모두 첫 호출로 비교한다.
    server._reset_call_memo()
    if exception:
        with pytest.raises(ToolError) as raised:
            call_raw(tool, args)
        expected = {"error": "입력 확인 필요 — 계산하지 않음", "문제": [sdk_message(raised.value)]}
    else:
        expected = call_raw(tool, args)
        assert expected.pop("오류 종류") == "입력"
        assert "error" in expected
    server._reset_call_memo()
    result = call_raw("export_workbook", {
        "title": "오류 대조", "layout": "steps", "output_dir": str(tmp_path),
        "calls": [{"tool": tool, "args": args}],
    })["결과"]

    assert result["오류_call"] == [""]
    assert result["오류_call_상세"] == [{"순번": 1, "label": "", "tool": tool, "오류": expected}]
    assert "오류_call_정보" not in result
    book = load_workbook(result["파일"])
    assert json.loads(book["계산 1"]["B3"].value) == expected
    assert json.loads(book["요약"]["C5"].value) == expected
    book.close()


def test_english_workbook_preserves_errors_and_call_order(tmp_path):
    tool = "child_tax_credit"
    args = {"year": 2025, "children": [{"age": False}]}
    expected = call_raw(tool, args)
    assert expected.pop("오류 종류") == "입력"
    assert "문제" in expected
    result = call_raw("export_workbook", {
        "title": "Call errors", "lang": "en", "output_dir": str(tmp_path),
        "calls": [{"label": "A", "tool": tool, "args": args},
                  {"label": "A", "tool": "corporate_tax", "args": {"year": 2025, "base": 1}},
                  {"label": "A", "tool": tool, "args": args},
                  {"label": "0", "tool": "corporate_tax", "args": "{"}],
    })["result"]
    bad_json = {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["args — 올바른 JSON이 아님"]}
    assert result["failed_calls"] == ["A", "A", "0"]
    assert result["failed_call_details"] == [
        {"call_number": 1, "label": "A", "tool": tool, "error": expected},
        {"call_number": 3, "label": "A", "tool": tool, "error": expected},
        {"call_number": 4, "label": "0", "tool": "corporate_tax", "error": bad_json},
    ]
    assert "failed_call_info" not in result
    book = load_workbook(result["file"])
    for n in (1, 3):
        assert json.loads(book[f"Calc {n} (계산 {n})"]["B3"].value) == expected
    for sheet in ("Summary (요약)", "Sheet list (목록)"):
        details = [cell for row in book[sheet].values for cell in row
                   if isinstance(cell, str) and cell.startswith('{"error"')]
        assert [json.loads(cell) for cell in details] == [expected, expected, bad_json]
    book.close()


@pytest.mark.parametrize("encoded,reason", [
    ("{", "args — 올바른 JSON이 아님"),
    ("[]", "args — {인자 이름: 값} 꼴의 JSON 객체로 넣으세요"),
])
def test_bad_encoded_arguments_are_local_to_call(tmp_path, encoded, reason):
    result = call_raw("export_workbook", {
        "title": "호출 인자", "output_dir": str(tmp_path),
        "calls": [{"tool": "corporate_tax", "args": encoded},
                  {"tool": "corporate_tax", "args": {"base": 1, "year": 2025}}],
    })["결과"]
    assert result["오류_call"] == [""]
    assert result["오류_call_상세"] == [{
        "순번": 1, "label": "", "tool": "corporate_tax",
        "오류": {"error": "입력 확인 필요 — 계산하지 않음", "문제": [reason]},
    }]


def test_long_error_survives_sheet_renaming_and_cell_limit(tmp_path):
    # 두 번 이름이 바뀌는 요약 시트와 같은 글이 오류 문구에 들어간다.
    tool = "corporate_tax"
    args = {"'요약' 'Summary (요약)' " + "a" * 33_000: 1}
    with pytest.raises(ToolError) as raised:
        call_raw(tool, args)
    result = call_raw("export_workbook", {
        "title": "Call error", "lang": "en", "layout": "steps", "detail": "full",
        "output_dir": str(tmp_path), "calls": [{"tool": tool, "args": args},
                                              {"tool": tool, "args": {"base": 1000, "year": 2025}}],
        "scenarios": [{"sheet": "Review", "columns": [1, 2]}],
    })["result"]
    expected = {"error": "입력 확인 필요 — 계산하지 않음", "문제": [sdk_message(raised.value)]}
    assert result["failed_calls"] == [""]
    assert result["failed_call_details"] == [{"call_number": 1, "label": "", "tool": tool, "error": expected}]
    book = load_workbook(result["file"])
    for sheet, first, second in (("Call summary (호출 요약)", "C5", "D5"),
                                 ("Calc 1 (계산 1)", "B3", "C3"), ("Review", "B6", "B7")):
        assert json.loads(book[sheet][first].value + book[sheet][second].value) == expected
    book.close()


def test_non_object_child_response_is_error():
    # 하위 도구가 JSON 객체가 아닌 값을 돌려줘도 내보내기가 멈추지 않고 오류로 담는다(검토 12/27).
    from types import SimpleNamespace

    from korean_tax_calc_mcp.workbook_export.request import execute_calls

    class FakeMcp:
        async def call_tool(self, tool, args):
            return SimpleNamespace(content=[SimpleNamespace(text="[1, 2]")])

    out = execute_calls(FakeMcp(), [{"label": "목록", "tool": "corporate_tax", "args": {}}])
    assert out[0]["result"] is None
    assert out[0]["data"] == {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["하위 도구 응답이 JSON 객체가 아님"]}
