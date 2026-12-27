"""달력에 없는 날짜를 거부한 칸과 기존 오류 응답 꼴을 확인한다."""
import json

import pytest

from scripts.generate_tool_contract import CALLS, call

_SAMPLES = json.loads(CALLS.read_text(encoding="utf-8"))


@pytest.mark.parametrize("bad", ["2025-02-30", "2025-13-01"])
@pytest.mark.parametrize("tool,field", [
    ("capital_gains_income", "transfer_date"),
    ("capital_gains_tax", "acquisition_date"),
    ("capital_gains_tax", "transfer_date"),
    ("deemed_interest", "fiscal_start"),
    ("gift_tax", "gift_date"),
    ("pension_account_withdrawal", "birth_date"),
    ("pension_account_withdrawal", "join_date"),
    ("stock_capital_gains_tax", "transfer_date"),
    ("stock_major_shareholder", "transfer_date"),
    ("unlisted_stock_valuation", "business_start"),
])
def test_calendar_error_names_field(tool, field, bad):
    result = call(tool, {**_SAMPLES[tool], field: bad})
    assert set(result) == {"error", "오류 종류"} and result["오류 종류"] == "입력"   # 1.6: 오류 종류 칸 더함
    assert f"{field}={bad!r}" in result["error"]


@pytest.mark.parametrize("bad", ["2025-02-30", "2025-13-01"])
@pytest.mark.parametrize("field", ["deemed_gift_date", "acquisition_date"])
def test_nominee_gift_calendar_error_in_problem_list(field, bad):
    result = call("nominee_gift_tax", {**_SAMPLES["nominee_gift_tax"], field: bad})
    assert set(result) == {"error", "문제", "오류 종류"} and result["오류 종류"] == "입력"
    assert result["error"] == "입력 확인 필요 — 계산하지 않음"
    issue, = result["문제"]
    assert f"{field}={bad!r}" in issue


@pytest.mark.parametrize("bad", ["2025-02-30", "2025-13-01"])
def test_reverse_charge_calendar_error_names_row(bad):
    sample = _SAMPLES["vat_reverse_charge"]
    first = {**sample["items"][0], "이름": bad}
    second = {**sample["items"][0], "지급일": bad}
    result = call("vat_reverse_charge", {**sample, "items": [first, second]})
    assert set(result) == {"error", "오류 종류"} and result["오류 종류"] == "입력"   # 1.6: 오류 종류 칸 더함
    assert f"items[1].지급일={bad!r}" in result["error"]
