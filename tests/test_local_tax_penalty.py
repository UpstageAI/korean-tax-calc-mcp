import asyncio
from datetime import date

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from korean_tax_calc_mcp import server
from korean_tax_calc_mcp.engine import calc_local_penalty
from tests._helpers import call


@pytest.fixture
def verified_1217(monkeypatch):
    """확인 기준일 앞뒤로 나누는 계산을 보는 시험은 기준일을 2026-12-17로 고정한다(기준일을 올려도 시험 날짜를 다시 맞추지 않게)."""
    monkeypatch.setattr(calc_local_penalty, "VERIFIED_THROUGH", date(2026, 12, 17))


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
    # 마지막 확인 이율이 유지되는 경우의 장기 한도 검증용.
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


def test_holiday_at_relief_boundary_extends_to_next_day():
    # 4월 30일 다음 날부터 1개월의 말일은 5월 31일(일) — 기간의 말일이 공휴일이면 다음 날 만료(제23조·민법 제161조)
    on = calculate(filed_on="2026-06-01", as_of="2026-06-01", foreknown=False)
    assert on["합계"] == 100_000 and "민법 제161조" in on["가산세별"]["무신고가산세"]["근거"]
    after = calculate(filed_on="2026-06-02", as_of="2026-06-02", foreknown=False)
    assert after["합계"] == 140_000 and "민법" not in after["가산세별"]["무신고가산세"]["근거"]


def test_relief_band_outside_table_only_near_boundary():
    # 기한 2027-11-30 → 3개월 말일 2028-02-29(표 밖 연도). 그 뒤 7일 안 신고만 판정 필요, 넉 달 뒤면 계산
    base = dict(filing_due="2027-11-30", payment_due="2027-11-30", paid_on="2027-11-30", foreknown=False)
    near = calculate(**base, filed_on="2028-03-02", as_of="2028-03-02")
    assert near["합계"] is None and any("공휴일표 밖" in n for n in near["판정 필요"])
    far = calculate(**base, filed_on="2028-04-03", as_of="2028-04-03")
    assert far["가산세별"]["무신고가산세"]["산식"].endswith("(1 − 20%)")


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
    ("취득세", {"as_of": "2026-12-18"}, "법정신고기한"),
    ("부가가치세", {}, "지방세"), ("취득세", {"notice": True}, "신고기한"),
    ("재산세", {"filing_due": "2026-04-30"}, "부과고지"),
    ("취득세", {"filing_due": "2019-12-31"}, "2020-01-01"),
])
def test_input_scope(tax, overrides, message):
    args = dict(tax=tax, principal=100, reported_tax=0, paid_tax=0,
                payment_due="2026-04-30", as_of="2026-05-05")
    response = call("local_tax_penalty", args | overrides)
    assert "결과" not in response and message in response["error"]


@pytest.mark.parametrize("field", ["paid_on", "as_of"])
@pytest.mark.parametrize("day, expected, estimated", [
    (16, 220, 0), (17, 440, 0), (18, 660, 220), (21, 1_320, 880),
])
def test_payment_verification_boundary(verified_1217, field, day, expected, estimated):
    due = date(2026, 12, 15)
    end = date(2026, 12, day)
    args = dict(tax="취득세", principal=1_000_000, reported_tax=1_000_000,
                paid_tax=1_000_000 if field == "paid_on" else 0,
                filing_due=due, filed_on=due, payment_due=due, paid_on=None, as_of=None,
                notice=False, notice_on=None, notice_due=None, accrued_on=None, notice_amount=None,
                fraud=False, fraud_tax=None, amended_on=None, foreknown=None, decision_on=None)
    args[field] = end
    result = calc_local_penalty.calculate(**args)
    payload = {key: value.isoformat() if isinstance(value, date) else value for key, value in args.items()}
    assert call("local_tax_penalty", payload)["결과"] == result
    assert result["합계"] == result["가산세별"]["납부지연가산세_일수분"]["금액"] == expected
    segments = result["기간별_이율"]
    assert all(s["이율"] == "0.00022" and s["대상세액"] == 1_000_000 for s in segments)
    assert [(s["시작"], s["끝"], s["일수"]) for s in segments if not s.get("예상액")] == [
        ("2026-12-16", date(2026, 12, min(17, day)).isoformat(), min(day, 17) - 15)]
    if estimated:
        assert [(s["시작"], s["끝"], s["일수"]) for s in segments if s.get("예상액")] == [
            ("2026-12-18", end.isoformat(), day - 17)]
        assert result["납부지연가산세_구분"] == {
            "법령_확인일": "2026-12-17", "확인일까지_금액": 440, "확인일_이후_예상액": estimated}
        assert "예상액" in result["합계_기준"]
        assert any(all(word in note for word in ("2026-12-17", "마지막 확인 이율", "조문 MCP",
                                                  f"as_of={end}", "제55조", "제34조")) for note in result["판정 필요"])
    else:
        assert "납부지연가산세_구분" not in result and "예상액" not in str(result)


def test_projection_tracks_unpaid_portions_and_rounds_once(verified_1217):
    facts = dict(principal=333_333, reported_tax=333_333, filing_due="2026-12-15", filed_on="2026-12-15",
                 payment_due="2026-12-15", paid_on="2026-12-16", as_of="2026-12-21")
    settled = calculate(**facts, paid_tax=333_333)
    assert settled["합계"] == 73 and "예상액" not in str(settled)
    partial = calculate(**facts, paid_tax=99_999)
    # 확인분 124.66674원 + 이후분 205.33392원. 합산 후 절사한 330원에서 확인분 124원을 빼면 206원.
    assert partial["합계"] == 330
    assert partial["납부지연가산세_구분"]["확인일까지_금액"] == 124
    assert partial["납부지연가산세_구분"]["확인일_이후_예상액"] == 206
    assert [s["대상세액"] for s in partial["기간별_이율"] if s.get("예상액")] == [233_334]


def test_daily_charge_entirely_after_verification(verified_1217):
    result = calculate(filing_due="2026-12-18", filed_on="2026-12-18", payment_due="2026-12-18",
                       paid_on="2026-12-21")
    segment, = result["기간별_이율"]
    assert (segment["시작"], segment["끝"], segment["일수"], segment["예상액"]) == (
        "2026-12-19", "2026-12-21", 3, True)
    assert result["납부지연가산세_구분"]["확인일까지_금액"] == 0
    assert result["합계"] == result["납부지연가산세_구분"]["확인일_이후_예상액"] == 660


@pytest.mark.parametrize("due, confirmed, estimate", [
    ("2026-11-17", 30_000, 6_600), ("2026-12-17", 0, 30_000),
])
def test_post_notice_projection(verified_1217, due, confirmed, estimate):
    result = calculate(tax="재산세", filed_on=None, filing_due=None, reported_tax=0, paid_tax=0, paid_on=None,
                       payment_due=due, as_of="2026-12-21", notice=True, accrued_on="2026-01-01",
                       notice_amount=1_000_000)
    assert result["합계"] == confirmed + estimate
    assert result["납부지연가산세_구분"]["확인일까지_금액"] == confirmed
    assert result["납부지연가산세_구분"]["확인일_이후_예상액"] == estimate


@pytest.mark.parametrize("overrides, message", [
    ({"paid_on": "2026-12-21", "paid_tax": 1_000_000, "as_of": "2026-12-18"}, "실제 신고·납부"),
    ({"paid_on": "2026-12-21"}, "실제 납부일"),
])
def test_projection_preserves_other_penalties_and_input_errors(verified_1217, overrides, message):
    args = dict(tax="취득세", principal=1_000_000, reported_tax=1_000_000, paid_tax=0,
                filing_due="2026-12-15", filed_on="2026-12-15", payment_due="2026-12-15", as_of="2026-12-21")
    response = call("local_tax_penalty", args | overrides)
    assert "결과" not in response and message in response["error"]


@pytest.mark.parametrize("overrides, name, amount", [
    ({"filed_on": "2026-12-18", "foreknown": False}, "무신고가산세", 100_000),          # 1개월 이내 기한 후 신고 50% 감면
    ({"reported_tax": 900_000, "amended_on": "2026-12-18", "foreknown": False}, "과소신고가산세", 1_000),   # 1개월 이내 수정신고 90% 감면
])
def test_filing_date_after_verification_boundary_gets_caution(verified_1217, overrides, name, amount):
    args = dict(tax="취득세", principal=1_000_000, reported_tax=1_000_000, paid_tax=0,
                filing_due="2026-12-15", filed_on="2026-12-15", payment_due="2026-12-15", as_of="2026-12-21")
    response = call("local_tax_penalty", args | overrides)
    assert response["결과"]["가산세별"][name]["금액"] == amount
    assert any("확인 기준일(2026-12-17) 이후 — 개정 여부 미확인" in line for line in response["주의"])


def test_nonfiling_is_calculated_when_only_as_of_is_after_verification(verified_1217):
    # 무신고가산세는 법정신고기한(12.15.)으로 정해짐 — 계산 기준일(12.21.)이 확인 기준일(12.17.) 뒤여도 계산. 납부지연가산세만 확인분·예상액으로 나뉨.
    result = calculate(principal=1_000_000, reported_tax=0, paid_tax=0, filed_on=None, paid_on=None,
                       filing_due="2026-12-15", payment_due="2026-12-15", as_of="2026-12-21")
    assert result["가산세별"]["무신고가산세"]["금액"] == 200_000
    assert result["납부지연가산세_구분"] == {"법령_확인일": "2026-12-17", "확인일까지_금액": 440, "확인일_이후_예상액": 880}


def test_filing_dates_after_verification_are_calculated_with_caution(monkeypatch):
    """법령 확인 기준일 2026-12-26(지방세기본법 제53조~제57조·시행령 제34조, 2026.10.2. 시행본 — 2027.1.1.·2028.12.31. 기준 조회도 같은 시행본).
    무신고·과소신고가산세와 신고 감면은 법정신고기한·신고일·수정신고일로 정해지고, as_of에 달린 것은 납부지연가산세뿐.
    기준일을 올릴 때는 이 시험의 날짜와 PENDING_CHECKED_ON·PENDING_FROM(시행 예정 개정 조회)을 함께 고친다."""
    assert calc_local_penalty.VERIFIED_THROUGH == calc_local_penalty.PENDING_CHECKED_ON == date(2026, 12, 26)
    assert calc_local_penalty.PENDING_CHECKED_UNTIL == date(2028, 12, 31)
    assert calc_local_penalty.PENDING_FROM is None
    unfiled = dict(principal=1_000_000, reported_tax=0, paid_tax=0, filed_on=None, paid_on=None)
    early, late = calculate(**unfiled, as_of="2026-12-01"), calculate(**unfiled, as_of="2026-12-28")
    assert early["가산세별"]["무신고가산세"] == late["가산세별"]["무신고가산세"] and late["가산세별"]["무신고가산세"]["금액"] == 200_000
    assert "납부지연가산세_구분" not in early and late["납부지연가산세_구분"]["법령_확인일"] == "2026-12-26"
    assert late["납부지연가산세_구분"]["확인일_이후_예상액"] == 440            # 12.27.~12.28. 2일 × 100만원 × 0.00022
    # 기한 후 신고의 감면율은 신고일로 정해짐 — 신고일이 확인 기준일 안이면 as_of가 뒤여도 같은 감면
    filed = dict(principal=1_000_000, reported_tax=1_000_000, paid_tax=0, paid_on=None, filed_on="2026-05-20", foreknown=False)
    a, b = calculate(**filed, as_of="2026-12-01"), calculate(**filed, as_of="2026-12-28")
    assert a["가산세별"]["무신고가산세"] == b["가산세별"]["무신고가산세"] and b["가산세별"]["무신고가산세"]["금액"] == 100_000     # 1개월 이내 50% 감면
    base = dict(tax="취득세", filing_due="2026-04-30", filed_on="2026-04-30", payment_due="2026-04-30")
    caution = "확인 기준일(2026-12-26) 이후 — 개정 여부 미확인"
    # 날짜가 모두 확인 기준일 안이면(as_of만 뒤) 이 주의는 붙지 않음
    inside = call("local_tax_penalty", base | unfiled | {"as_of": "2026-12-28"})
    assert caution not in str(inside["주의"]) and "신고가산세_법령확인" not in inside["결과"]
    # 경계: 신고일이 확인 기준일 당일이면 주의 없음, 다음 날이면 있음. 과소신고액이 0이면(신고가산세 항목 없음) 날짜가 뒤여도 없음
    late_filing = dict(unfiled, reported_tax=1_000_000, foreknown=False, as_of="2026-12-29")
    assert caution not in str(call("local_tax_penalty", base | late_filing | {"filed_on": "2026-12-26"})["주의"])
    assert caution in str(call("local_tax_penalty", base | late_filing | {"filed_on": "2026-12-27"})["주의"])
    no_item = call("local_tax_penalty", base | dict(principal=1_000_000, reported_tax=1_000_000, paid_tax=0, paid_on=None,
                                                    filing_due="2026-12-28", filed_on="2026-12-28", payment_due="2026-12-28", as_of="2026-12-29"))
    assert "결과" in no_item and caution not in str(no_item["주의"])
    # 시행 예정 개정 조회는 2028-12-31 기준까지 — 그 뒤 날짜에는 '없음'을 붙이지 않음
    far = call("local_tax_penalty", base | dict(unfiled, filing_due="2029-01-02", payment_due="2029-01-02", as_of="2029-01-03"))
    far_note = next(line for line in far["주의"] if caution in line)
    assert far["결과"]["가산세별"]["무신고가산세"]["금액"] == 200_000 and "조회 기준 없음" not in far_note
    # 법정신고기한·신고일·수정신고일 가운데 하나라도 확인 기준일 뒤 → 값은 내고 주의(조회일과 함께)
    after = (
        (dict(unfiled, filing_due="2026-12-28", payment_due="2026-12-28", as_of="2026-12-29"), "무신고가산세", 200_000),
        (dict(unfiled, reported_tax=1_000_000, filed_on="2026-12-28", foreknown=False, as_of="2026-12-29"), "무신고가산세", 200_000),   # 기한 후 6개월 초과 — 감면 없음
        (dict(principal=1_000_000, reported_tax=900_000, paid_tax=0, paid_on=None, amended_on="2026-12-28", foreknown=False, as_of="2026-12-29"),
         "과소신고가산세", 7_000),                                                                                                  # 6개월 초과 1년 이내 수정신고 30% 감면
    )
    for args, name, amount in after:
        response = call("local_tax_penalty", base | args)
        assert response["결과"]["가산세별"][name]["금액"] == amount, args
        note = next(line for line in response["주의"] if caution in line)
        assert "지방세기본법 제53조~제57조·시행령 제34조에 시행 예정으로 공포된 개정은 2026-12-26 조회 기준 없음" in note and "조문 MCP" in note
        assert response["결과"]["신고가산세_법령확인"] == note       # 엔진 결과에도 같은 문구
    # 시행 예정 개정이 공포돼 있으면 그 시행일부터는 계산하지 않고, 그 전 날짜는 '없음' 문구 없이 주의만
    monkeypatch.setattr(calc_local_penalty, "PENDING_FROM", date(2026, 12, 29))
    for args, _, _ in after:
        blocked = call("local_tax_penalty", base | {k: (v.replace("12-28", "12-29") if isinstance(v, str) else v) for k, v in args.items()} | {"as_of": "2026-12-30"})
        assert "결과" not in blocked and "2026-12-29 시행 개정이 공포" in blocked["error"], args
        before = call("local_tax_penalty", base | args)
        note = next(line for line in before["주의"] if caution in line)
        assert "결과" in before and "조회 기준 없음" not in note and "2026-12-29 시행 개정이 공포되어 있음 — 이 날짜는 그 전" in note


def test_nofiling_and_local_penalty_share_the_after_verified_wording():
    # 국세 무신고가산세 도구와 같은 문구·같은 자리(주의)
    from korean_tax_calc_mcp.engine import calc_nofiling_penalty
    from korean_tax_calc_mcp.engine.verified_note import after_verified_note
    assert after_verified_note(date(2026, 12, 24)) == "확인 기준일(2026-12-24) 이후 — 개정 여부 미확인. 그 날짜에 시행되는 조문은 조문 MCP(korean-tax-mcp)에서 확인"
    national = call("nofiling_penalty", {"unfiled_tax": 1_000_000, "due": "2026-12-28"})
    expected = "법정신고기한·기한 후 신고일이 확인 기준일(2026-12-24) 이후 — 개정 여부 미확인(2027-01-01 시행 법률 제22143호의 기한 후 신고 감면 개정은 반영). "
    assert any(line.startswith(expected) for line in national["주의"]), national
    assert calc_nofiling_penalty.VERIFIED_ON == date(2026, 12, 24)


@pytest.mark.parametrize("field", ["as_of", "paid_on"])
def test_invalid_calendar_date_is_rejected(field):
    args = dict(tax="취득세", principal=100, reported_tax=100, paid_tax=100 if field == "paid_on" else 0,
                filing_due="2026-12-15", filed_on="2026-12-15", payment_due="2026-12-15")
    with pytest.raises(ToolError, match=field):
        call("local_tax_penalty", args | {field: "2026-12-32"})
