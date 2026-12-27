"""2016~2018 일반법인 수입배당금 익금불산입률(구 법인세법 제18조의3제1항) — 원문과 표, 도구 결과 대조.

원문: tests/fixtures/law_records/cit_dividend/<MST>_18-3.txt(2016·2017·2018 시행본, 법제처 2026-12-27 조회).
"""
from pathlib import Path

import pytest

from korean_tax_calc_mcp.engine.cit.dividends import _get_general_exclusion_rate_2016_2018
from tests._helpers import call as c

M = 1_000_000
FIX = Path(__file__).parent / "fixtures" / "law_records" / "cit_dividend"


@pytest.mark.parametrize("mst", ["177533", "188351", "199738"])
def test_statute_text_same_three_editions(mst):
    text = (FIX / f"{mst}_18-3.txt").read_text(encoding="utf-8")
    assert "100분의 50(주권상장법인의 경우에는 100분의 30)을 초과하여 출자한" in text
    assert "수입배당금액에 100분의 50을 곱하여" in text and "전액을 출자한 경우에는" in text
    assert "제1호에서 정한 비율 이하로 출자한" in text and "100분의 30을 곱하여" in text


@pytest.mark.parametrize("listed,ratio,rate", [
    (True, 0.3, 0.3), (True, 0.3001, 0.5), (True, 0.99, 0.5), (True, 1.0, 1.0),
    (False, 0.5, 0.3), (False, 0.5001, 0.5), (False, 1.0, 1.0), (False, 0.1, 0.3)])
def test_rate_function_follows_text(listed, ratio, rate):
    assert _get_general_exclusion_rate_2016_2018(ratio, listed) == rate


@pytest.mark.parametrize("year", [2016, 2017, 2018])
@pytest.mark.parametrize("listed,ratio,rate", [(True, 0.3, 0.3), (True, 0.31, 0.5), (False, 0.5, 0.3), (False, 0.51, 0.5), (False, 1.0, 1.0)])
def test_tool_general_company_2016_2018(year, listed, ratio, rate):
    r = c("dividend_received_deduction", {"year": year, "company_type": "일반", "investees": [
        {"name": "갑", "listed": listed, "dividend": 10 * M, "ratio": ratio}]})
    row = r["결과"]["피출자법인별"][0]
    assert row["익금불산입률"] == rate
    assert r["결과"]["익금불산입액"] == int(10 * M * rate)
