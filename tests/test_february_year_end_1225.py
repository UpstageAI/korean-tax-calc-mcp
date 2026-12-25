"""2월 말 결산 법인과 2월 29일 — 사업연도 개시일·종료일을 하루도 어긋나지 않게(2026-12-25 재점검)."""
from datetime import date

import pytest

from korean_tax_calc_mcp.engine.date_basis import fiscal_year, next_year_end, year_start_from_end
from tests._helpers import call

M = 1_000_000


@pytest.mark.parametrize("end, start", [("2025-02-28", "2024-03-01"), ("2024-02-29", "2023-03-01"), ("2026-02-28", "2025-03-01"),
                                        ("2025-12-31", "2025-01-01"), ("2025-03-31", "2024-04-01"), ("2024-02-28", "2023-03-01")])
def test_year_start_from_end(end, start):
    assert year_start_from_end(date.fromisoformat(end)) == date.fromisoformat(start)
    assert fiscal_year(int(start[:4]), None, end)[0] == date.fromisoformat(start)


@pytest.mark.parametrize("end, after", [("2023-02-28", "2024-02-29"), ("2024-02-29", "2025-02-28"), ("2025-12-31", "2026-12-31"), ("2025-06-30", "2026-06-30")])
def test_next_year_end(end, after):
    assert next_year_end(date.fromisoformat(end)) == date.fromisoformat(after)


def test_deemed_interest_of_a_february_company():
    # 2024-03-01~2025-02-28은 365일. 전에는 2024-02-29부터 세어 하루가 더 들어감
    a = {"movements": [{"date": "2023-05-01", "amount": 100 * M}], "year_end": "2025-02-28", "market_rate": 0.046, "charged_rate": 0}
    assert call("deemed_interest", a)["결과"] == call("deemed_interest", {**a, "fiscal_start": "2024-03-01"})["결과"]


def test_liquidation_loss_year_of_a_february_company():
    a = {"tax_basis": 500 * M, "distribution": 100 * M, "completed_on": "2025-02-10", "fy_end": "2024-02-29"}
    r = call("foreign_subsidiary_liquidation", a)
    assert r["결과"]["손금_귀속"]["사업연도_종료일"] == "2025-02-28"


def test_capital_reduction_resolved_on_a_leap_day():
    a = {"shareholder_type": "법인", "event": "주식소각", "cash_received": 20 * M, "cancelled_shares": 100,
         "acquisitions": [{"date": "2020-01-10", "shares": 1000, "kind": "유상취득", "unit_cost": 100_000}]}
    leap = call("deemed_dividend_capital_reduction", {**a, "resolution_date": "2024-02-29"})
    assert leap["결과"] == call("deemed_dividend_capital_reduction", {**a, "resolution_date": "2024-03-01"})["결과"]
