"""배당 수령일은 실재하는 날이어야 하고, 3개월의 경계는 역으로 계산한다."""
import pytest

from korean_tax_calc_mcp.engine import calc_cit
from korean_tax_calc_mcp.engine.cit.dividends import _within_3m_cutoff


@pytest.mark.parametrize("record,cutoff,next_day", [
    ("2025-12-31", "2025-09-30", "2025-10-01"),
    ("2025-05-31", "2025-02-28", "2025-03-01"),
    ("2024-05-31", "2024-02-29", "2024-03-01"),
    ("2025-01-15", "2024-10-15", "2024-10-16"),
])
def test_three_month_boundary(call, record, cutoff, next_day):
    # 민법 제160조②·③, 법인세법 제18조의2②1호·영 제17조의2①.
    assert _within_3m_cutoff(record) == cutoff
    r = call("dividend_received_deduction", {"year": int(record[:4]), "investees": [{
        "name": "갑", "dividend": 30_000, "shares_issued": 200, "record_date": record,
        "lots": [{"date": cutoff, "shares": 100}, {"date": next_day, "shares": 50}],
    }]})
    row = r["결과"]["피출자법인별"][0]
    assert row["출자비율"] == 0.5
    assert row["제외_배당금"] == 10_000
    assert row["익금불산입액"] == 20_000


@pytest.mark.parametrize("bad", ["2025-02-30", "2025-13-01"])
def test_foreign_dividend_receipt_date(call, bad):
    # 법인세법 제18조의4·법률 제19193호 부칙 제19조: 수령일 기준.
    args = {"ownership_ratio": 1, "held_months": 6, "dividend": 100, "received_on": bad}
    assert calc_cit.foreign_subsidiary_dividend(args) == {
        "error": "입력 오류: received_on — YYYY-MM-DD 형식의 실제 날짜로 넣으세요(예: 2025-03-31)",
        "오류 종류": "입력",
    }
    tool_error = call("foreign_subsidiary_dividend", args)
    assert tool_error["error"] == "입력 확인 필요 — 계산하지 않음"
    assert "received_on" in tool_error["문제"][0]
    args["received_on"] = "2024-02-29"
    assert calc_cit.foreign_subsidiary_dividend(args)["결과"]["익금불산입액"] == 95


@pytest.mark.parametrize("field", ["received_on", "record_date", "lots.date", "fy_start", "fy_end"])
@pytest.mark.parametrize("bad", ["2025-02-30", "2025-13-01"])
def test_domestic_dividend_dates(call, field, bad):
    inv = {"name": "갑", "dividend": 100, "received_on": "2025-06-01", "record_date": "2025-06-01",
           "shares_issued": 10, "lots": [{"date": "2024-01-01", "shares": 10}]}
    args = {"year": 2025, "investees": [inv]}
    if field == "lots.date":
        inv["lots"][0]["date"] = bad
    elif field.startswith("fy_"):
        args[field] = bad
    else:
        inv[field] = bad
    error = call("dividend_received_deduction", args)
    assert "error" in error
    assert field.split(".")[-1] in str(error)
    assert "실제 날짜" in str(error)
