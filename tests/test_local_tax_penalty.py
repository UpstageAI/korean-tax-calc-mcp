import asyncio
from datetime import date

import pytest

from korean_tax_calc_mcp import server
from korean_tax_calc_mcp.engine import calc_local_penalty
from tests._helpers import call


def calculate(**overrides):
    args = dict(tax="취득세", principal=1_000_000, reported_tax=1_000_000,
                paid_tax=1_000_000, filing_due="2026-04-30", filed_on="2026-04-30",
                payment_due="2026-04-30", paid_on="2026-04-30")
    return call("local_tax_penalty", args | overrides)["결과"]


@pytest.mark.parametrize("fraud, expected, article", [(False, 200_000, "제53조제1항"),
                                                     (True, 400_000, "제53조제2항")])
def test_nonfiling(fraud, expected, article):
    # 지방세기본법 제53조제1항·제2항. 100만원 × 20% 또는 40%.
    result = calculate(filed_on=None, reported_tax=0, fraud=fraud, as_of="2026-05-01")
    item = result["가산세별"]["무신고가산세"]
    assert result["합계"] == item["금액"] == expected
    assert article in item["근거"]


def test_underreporting():
    # 지방세기본법 제54조제1항. (100만원 − 60만원) × 10% = 4만원.
    result = calculate(reported_tax=600_000, as_of="2026-05-01")
    assert result["합계"] == result["가산세별"]["과소신고가산세"]["금액"] == 40_000


def test_mixed_fraud():
    # 지방세기본법 제54조제2항제1호·제2호. 부정 10만원 × 40% + 일반 30만원 × 10%.
    assert calculate(reported_tax=600_000, fraud=True, fraud_tax=100_000,
                     as_of="2026-05-01")["합계"] == 70_000


def test_missing_fraud_tax():
    # 제54조제2항제1호·제2호의 세율이 달라 부정 과소신고액을 확인해야 한다.
    result = calculate(reported_tax=600_000, fraud=True, as_of="2026-05-01")
    assert result["합계"] is None
    assert "과소신고가산세" not in result["가산세별"]
    assert any("fraud_tax" in item for item in result["판정 필요"])


def test_late_payment():
    # 제55조제1항제1호, 시행령 제34조제1항. 100만원 × 5일 × 0.022% = 1,100원.
    assert calculate(paid_on="2026-05-05")["합계"] == 1_100


def test_rate_change():
    # 제55조제1항제1호, 시행령 제34조 및 제32665호 부칙 제2조.
    # 6월 4~6일 250원씩 + 6월 7~8일 220원씩 = 1,190원.
    result = calculate(filing_due="2022-06-03", filed_on="2022-06-03",
                       payment_due="2022-06-03", paid_on="2022-06-08")
    assert result["합계"] == 1_190
    assert [item["일수"] for item in result["기간별_이율"]] == [3, 2]


def test_post_notice():
    # 제55조제1항제1·3·4호, 시행령 제34조제1·2항.
    # 100만원 × 10일 × 0.022% + 100만원 × 3% + 100만원 × 2개월 × 0.66%.
    result = calculate(notice=True, notice_on="2026-05-10", notice_due="2026-05-29",
                       notice_amount=1_002_200, accrued_on="2026-04-01", paid_on="2026-08-01")
    assert [item["금액"] for item in result["가산세별"].values()] == [2_200, 30_000, 13_200]
    assert result["합계"] == 45_400


def test_property_tax_small_notice():
    # 제55조제1항제3호·제4항. 40만원 × 3% = 12,000원. 45만원 미만 월분 제외.
    result = calculate(tax="재산세", principal=400_000, reported_tax=0, paid_tax=400_000,
                       filing_due=None, filed_on=None, notice=True, notice_amount=400_000,
                       accrued_on="2026-06-01", payment_due="2026-07-31", paid_on="2026-09-01")
    assert result["합계"] == 12_000
    assert result["가산세별"]["납부지연가산세_고지후월분"]["금액"] == 0


def fixed_rate_projection(*, due, until, principal, assessed=False):
    # 현행 산식의 장기 한도 검증용. 공개 도구는 법령 확인 기준일 이후의 요청을 거절한다.
    return calc_local_penalty.calculate(
        tax="재산세" if assessed else "취득세", principal=principal, reported_tax=0 if assessed else principal,
        paid_tax=0 if assessed else principal, filing_due=None if assessed else due, filed_on=None if assessed else due,
        payment_due=due, paid_on=None if assessed else until, as_of=until,
        notice=assessed, notice_on=None, notice_due=due if assessed else None,
        notice_amount=principal if assessed else None, accrued_on=due, fraud=False,
        fraud_tax=None, amended_on=None, foreknown=None, decision_on=None,
    )


def test_daily_cap():
    # 제55조제1항 후단. 2020-01-02부터 2030-01-01까지 최소 이율 0.022%만으로도 75% 초과.
    # 100만원 × 75% = 750,000원.
    result = fixed_rate_projection(due=date(2020, 1, 2), until=date(2030, 1, 1), principal=1_000_000)
    assert result["합계"] == 750_000
    assert result["한도_적용"]


@pytest.mark.parametrize("foreknown, expected", [(False, 100_000), (True, 200_000), (None, 200_000)])
def test_late_filing_relief(foreknown, expected):
    # 제53조제1항·제57조제2항제2호가목. 20만원에서 1개월 이내 기한후신고 50% 감면.
    result = calculate(filed_on="2026-05-30", as_of="2026-05-30", foreknown=foreknown)
    assert result["합계"] == expected
    if foreknown is None:
        assert any("사전 인지 여부" in item for item in result["판정 필요"])


def test_amended_relief():
    # 제54조제1항·제57조제2항제1호가목. 과소신고 40만원 × 10% × (1 − 90%).
    result = calculate(reported_tax=600_000, amended_on="2026-05-30",
                       as_of="2026-05-30", foreknown=False)
    assert result["합계"] == 4_000


def test_unknown_notice_amount():
    # 제55조제4항. 월분의 소액 제외 여부를 알 수 없으므로 확정 합계는 비운다.
    result = calculate(notice=True, notice_on="2026-05-10", notice_due="2026-05-29",
                       accrued_on="2026-04-01", paid_on="2026-08-01")
    assert result["합계"] is None
    assert result["계산된_소계"] == 32_200


def test_partial_payment():
    # 제55조제1항제1호. 60만원 × 2일 × 0.022% + 40만원 × 5일 × 0.022%.
    assert calculate(paid_tax=600_000, paid_on="2026-05-02", as_of="2026-05-05")["합계"] == 704


def test_registration_and_discovery():
    tools = {tool.name for tool in asyncio.run(server.mcp.list_tools())}
    assert "local_tax_penalty" in tools
    assert server.find_tool(query="지방세 가산세")["결과"]["후보"][0]["도구"] == "local_tax_penalty"


@pytest.mark.parametrize("as_of, missing, short", [
    ("2024-01-16", 0, 0), ("2024-01-17", 200_000, 40_000),
])
def test_filing_due_and_following_day(as_of, missing, short):
    facts = dict(filing_due="2024-01-16", payment_due="2024-01-16", paid_on="2024-01-16", as_of=as_of)
    assert calculate(**facts, filed_on=None, reported_tax=0)["합계"] == missing
    assert calculate(**facts, filed_on="2024-01-16", reported_tax=600_000)["합계"] == short


@pytest.mark.parametrize("filed_on, expected", [
    ("2024-02-16", 100_000), ("2024-02-17", 140_000),
    ("2024-04-16", 140_000), ("2024-04-17", 160_000),
    ("2024-07-16", 160_000), ("2024-07-17", 200_000),
])
def test_late_filing_relief_boundaries(filed_on, expected):
    result = calculate(filing_due="2024-01-16", filed_on=filed_on, payment_due="2024-01-16",
                       paid_on="2024-01-16", as_of=filed_on, foreknown=False)
    assert result["합계"] == expected


@pytest.mark.parametrize("amended_on, expected", [
    ("2024-02-16", 4_000), ("2024-02-17", 10_000),
    ("2024-04-16", 10_000), ("2024-04-17", 20_000),
    ("2024-07-16", 20_000), ("2024-07-17", 28_000),
    ("2025-01-16", 28_000), ("2025-01-17", 32_000),
    ("2025-07-16", 32_000), ("2025-07-17", 36_000),
    ("2026-01-16", 36_000), ("2026-01-17", 40_000),
])
def test_amended_relief_boundaries(amended_on, expected):
    result = calculate(filing_due="2024-01-16", filed_on="2024-01-16", payment_due="2024-01-16",
                       paid_on="2024-01-16", reported_tax=600_000, amended_on=amended_on,
                       as_of=amended_on, foreknown=False)
    assert result["합계"] == expected


@pytest.mark.parametrize("accrued_on, daily, total", [
    ("2023-12-31", 1_320, None), ("2024-01-01", 2_200, 32_200),
])
def test_notice_regime_uses_accrual_not_payment_date(accrued_on, daily, total):
    result = calculate(accrued_on=accrued_on, notice=True, decision_on="2026-05-06",
                       notice_on="2026-05-10", notice_due="2026-06-01", paid_on="2026-06-02")
    assert result["가산세별"]["납부지연가산세_일수분"]["금액"] == daily
    assert result["합계"] == total


@pytest.mark.parametrize("notice_amount, paid_on, expected", [
    (449_999, "2026-06-01", 12_000), (450_000, "2026-05-31", 12_000),
    (450_000, "2026-06-01", 14_640),
])
def test_notice_exemption_and_month_boundary(notice_amount, paid_on, expected):
    result = calculate(tax="재산세", principal=400_000, paid_tax=400_000, paid_on=paid_on,
                       reported_tax=0, filed_on=None, filing_due=None, payment_due="2026-04-30",
                       notice=True, accrued_on="2026-01-01", notice_amount=notice_amount)
    assert result["합계"] == expected


def test_missing_fraud_component_stays_unresolved_after_notice():
    result = calculate(reported_tax=600_000, fraud=True, paid_on="2026-05-05", notice=True,
                       notice_on="2026-05-04", notice_due="2026-05-20", accrued_on="2026-04-01")
    assert result["합계"] is None
    assert result["계산된_소계"] == 880


def test_article_55_rounding_after_adding_components():
    # 333,333원 × 1일 × 0.00022 + 333,333원 × 3% = 10,073.32326원.
    result = calculate(principal=333_333, reported_tax=333_333, paid_tax=333_333,
                       notice=True, notice_on="2026-05-01", notice_due="2026-05-20",
                       accrued_on="2026-04-01", paid_on="2026-05-21")
    assert result["합계"] == 10_073


def test_special_withholding_stays_separate():
    result = call("local_tax_penalty", {"tax": "지방소득세 특별징수", "principal": 100,
                  "reported_tax": 100, "paid_tax": 0, "payment_due": "2026-04-30"})
    assert "결과" not in result and "withholding_late_payment_penalty" in str(result["판정 필요"])
    assert call("find_tool", {"query": "특별징수 가산세"})["결과"]["후보"][0]["도구"] == "withholding_late_payment_penalty"


def test_holiday_at_relief_boundary_requires_confirmation():
    # 4월 30일 다음 날부터 1개월의 말일은 5월 31일(일). 다음 영업일 신고는 별도 판정한다.
    result = calculate(filed_on="2026-06-01", as_of="2026-06-01", foreknown=False)
    assert result["합계"] is None and any("휴일" in note for note in result["판정 필요"])


def test_holiday_on_notice_is_not_an_effective_deadline():
    args = dict(tax="취득세", principal=1_000_000, reported_tax=1_000_000, paid_tax=1_000_000,
                payment_due="2026-04-30", filing_due="2026-04-30", filed_on="2026-04-30",
                notice=True, notice_on="2026-05-10", accrued_on="2026-04-01", notice_amount=1_002_200,
                paid_on="2026-08-01")
    invalid = call("local_tax_penalty", dict(args, notice_due="2026-05-31"))
    assert "결과" not in invalid and "2026-06-01" in invalid["error"]
    # 확인된 기한 6월 1일 다음 날부터 8월 1일 납부 전까지는 1개월만 경과.
    assert calculate(**args, notice_due="2026-06-01")["합계"] == 38_800


@pytest.mark.parametrize("paid_on, expected", [
    ("2022-06-03", 0), ("2022-06-04", 250), ("2022-06-06", 750), ("2022-06-07", 970),
])
def test_first_overdue_day_and_rate_transition(paid_on, expected):
    assert calculate(filing_due="2022-06-03", filed_on="2022-06-03",
                     payment_due="2022-06-03", paid_on=paid_on)["합계"] == expected


def test_month_cap_for_unpaid_balance():
    # 2024년 성립, 고지서별 50만원. 5년 초과 시 월분 50만원 × 0.66% × 60 = 198,000원.
    result = fixed_rate_projection(due=date(2024, 7, 31), until=date(2029, 10, 1), principal=500_000, assessed=True)
    assert result["가산세별"]["납부지연가산세_고지후월분"]["금액"] == 198_000
    assert result["합계"] == 213_000 and result["한도_적용"]


@pytest.mark.parametrize("tax, overrides, message", [
    ("취득세", {"as_of": "2026-12-18"}, "법령 확인 기준일"),
    ("부가가치세", {}, "지방세"), ("취득세", {"notice": True}, "신고기한"),
    ("재산세", {"filing_due": "2026-04-30"}, "부과고지"),
    ("취득세", {"filing_due": "2019-12-31"}, "2020-01-01"),
])
def test_input_scope(tax, overrides, message):
    args = dict(tax=tax, principal=100, reported_tax=0, paid_tax=0,
                payment_due="2026-04-30", as_of="2026-05-05")
    response = call("local_tax_penalty", args | overrides)
    assert "결과" not in response and message in response["error"]
