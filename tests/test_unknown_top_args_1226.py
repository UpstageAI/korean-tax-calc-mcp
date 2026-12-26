"""맨 위 모르는 인자는 조용히 버리지 않고 오류로 알린다 — 세법 MCP(korean-tax-mcp)와 같은 문구 꼴, 비슷한 인자 이름을 함께. Claude 작성(2026-12-26).
전에는 FastMCP가 모르는 인자를 버리고 기본값으로 계산해, 틀린 이름으로 넣은 사실이 빠진 결과가 맞는 것처럼 나왔다."""
import asyncio

import pytest

from korean_tax_calc_mcp.server import mcp
from tests._helpers import call

CFC = {"year": 2024, "pretax_incomes": [1_000_000_000], "taxes_paid": [50_000_000], "ownership_chains": [[1.0]]}


def _err(tool, args):
    with pytest.raises(Exception) as e:
        asyncio.run(mcp.call_tool(tool, args))
    return str(e.value)


def test_misspelled_arg_rejected_with_suggestion():
    msg = _err("cfc_deemed_dividend", {**CFC, "listed_industy": "도매업"})
    assert msg.startswith("cfc_deemed_dividend: 모르는 인자 listed_industy — 계산하지 않음.")
    assert "비슷한 인자: listed_industy → listed_industry " in msg or "비슷한 인자: listed_industy → listed_industry." in msg   # 가장 가까운 이름이 맨 앞
    assert "쓸 수 있는 인자:" in msg and "ownership_chains" in msg


def test_case_only_difference_suggested():
    msg = _err("cfc_deemed_dividend", {**CFC, "Year": 2024})
    assert "이 이름을 쓰세요: Year → year." in msg


def test_unrelated_arg_lists_allowed_without_tip():
    msg = _err("cfc_deemed_dividend", {**CFC, "zzz": 1})
    assert "모르는 인자 zzz" in msg and "이 이름을 쓰세요" not in msg and "비슷한 인자" not in msg and "쓸 수 있는 인자:" in msg


def test_known_args_still_work():
    r = call("cfc_deemed_dividend", CFC)
    assert "error" not in r or "모르는 인자" not in str(r)


def test_every_tool_rejects_unknown():
    """모든 도구가 같은 길을 지나는지 — 필수 인자를 채우지 않아도 모르는 인자 검사가 먼저."""
    for t in mcp._tool_manager.list_tools():
        msg = _err(t.name, {"__no_such_arg__": 1})
        assert f"{t.name}: 모르는 인자 __no_such_arg__" in msg, (t.name, msg[:200])


@pytest.mark.parametrize("wrong", ["amount", "rate", "ratio", "price", "percent"])
def test_no_misleading_suggestion_for_meaning_words(wrong):
    """흔한 다른 뜻 이름에 엉뚱한 인자를 권하지 않음(권하면 값이 다른 칸에 들어가 오류 없이 틀린 계산)."""
    msg = _err("cfc_deemed_dividend", {**CFC, wrong: 1})
    assert "이 이름을 쓰세요" not in msg and "비슷한 인자" not in msg, msg


def test_http_path_same_check():
    from korean_tax_calc_mcp.security import HTTP_MODE
    tok = HTTP_MODE.set(True)
    try:
        msg = _err("cfc_deemed_dividend", {**CFC, "listed_industy": "도매업"})
        assert "listed_industy → listed_industry" in msg
        r = asyncio.run(mcp.call_tool("cfc_deemed_dividend", CFC))
        assert "모르는 인자" not in str(r)
    finally:
        HTTP_MODE.reset(tok)


def test_similar_names_listed_like_tax_mcp():
    """세법 MCP(#325)와 같은 꼴 — 여러 후보는 ' | '로, 앞부분이 같은 이름도 후보로."""
    msg = _err("minimum_tax_adjustment", {"year": 2025, "sme": False, "net_income": 1, "income_add": 0, "income_deduct": 0, "income": 1})
    assert "비슷한 인자: income → income_add | income_deduct | income_deduction." in msg, msg


@pytest.mark.parametrize("tool,wrong", [("startup_tax_reduction", "year_end"), ("startup_tax_reduction", "tax_rate"),
                                        ("deemed_interest", "rate")])
def test_no_reverse_or_single_prefix_suggestion(tool, wrong):
    """year_end → year·tax_rate → tax(넣은 이름이 실제 인자로 시작)나 rate → rate_mode(하나뿐인 앞부분 일치)는 권하지 않음."""
    msg = _err(tool, {wrong: 1})
    assert "비슷한 인자" not in msg, msg
