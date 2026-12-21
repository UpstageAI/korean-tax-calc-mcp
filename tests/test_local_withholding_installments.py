import pytest


DAILY = "daily_worker_withholding"
LOCAL = "local_comprehensive_income_tax"
PAY = "납부할 금액(10원 미만 버림)"


@pytest.mark.parametrize(("year", "wage", "national", "local", "local_pay"), [
    (2016, 137_037, 0, 0, 0),
    (2016, 137_038, 1_000, 100, 100),
    (2026, 187_037, 0, 0, 0),
    (2026, 187_038, 1_000, 100, 100),
    (2025, 190_371, 1_090, 109, 100),
    (2025, 190_741, 1_100, 110, 110),
])
def test_daily_local_withholding(call, year, wage, national, local, local_pay):
    out = call(DAILY, {"year": year, "daily_wage": wage})
    result = out["결과"]
    assert result["원천징수세액"] == national
    assert result["개인지방소득세 특별징수세액"] == local
    assert result["지방세 납부액(1일분 단독 지급)"] == local_pay
    if national:
        assert result[PAY] == national // 10 * 10
    assert "세법 조문 MCP" in out["요건확인"] and "as_of" in out["요건확인"]


@pytest.mark.parametrize(("work_date", "local"), [("2018-12-31", 270), ("2019-01-01", 135)])
def test_local_uses_national_tax_after_work_date_deduction(call, work_date, local):
    result = call(DAILY, {"year": 2019, "daily_wage": 200_000, "work_date": work_date})["결과"]
    assert result["개인지방소득세 특별징수세액"] == local


def test_daily_withholding_one_payment_or_seven(call):
    args = {"year": 2023, "daily_wage": 200_000}
    separate = [call(DAILY, args)["결과"] for _ in range(7)]
    assert call(DAILY, {**args, "work_days": 1})["결과"] == separate[0]
    assert sum(day["지방세 납부액(1일분 단독 지급)"] for day in separate) == 910

    # 일용근로소득 지급명세서 작성 예시: 1일 1,350원 × 7일, 지급분 지방세 945원.
    combined = call(DAILY, {**args, "work_days": 7})["결과"]
    assert combined["원천징수세액"] == combined[PAY] == 9_450
    assert combined["개인지방소득세 특별징수세액"] == 945
    assert combined["지방세 납부액(합산 지급)"] == 940
    assert "지방세 납부액(1일분 단독 지급)" not in combined


@pytest.mark.parametrize(("daily_wage", "national", "local"), [
    (168_500, 0, 0),          # 일별 499원 × 2일 < 1천원
    (168_520, 1_000, 100),    # 일별 500원 × 2일 = 1천원
    (170_000, 1_080, 108),    # 일별 540원 × 2일 > 1천원
])
def test_small_withholding_threshold_per_payment(call, daily_wage, national, local):
    result = call(DAILY, {"daily_wage": daily_wage, "work_days": 2})["결과"]
    assert result["원천징수세액"] == national
    assert result["개인지방소득세 특별징수세액"] == local
    assert result["지방세 납부액(합산 지급)"] == local // 10 * 10


@pytest.mark.parametrize("days", [0, -1, 1.5, "7", True])
def test_daily_withholding_invalid_work_days(call, days):
    from mcp.server.mcpserver.exceptions import ToolError
    from korean_tax_calc_mcp.server import daily_worker_withholding

    direct = daily_worker_withholding(200_000, work_days=days)
    assert "work_days" in direct["error"] and "결과" not in direct
    with pytest.raises(ToolError, match="work_days"):
        call(DAILY, {"daily_wage": 200_000, "work_days": days})


def test_daily_combined_work_date_before_deduction_change(call):
    args = {"year": 2019, "daily_wage": 150_000, "work_date": "2018-12-31", "work_days": 7}
    result = call(DAILY, args)["결과"]
    assert result["원천징수세액"] == 9_450
    assert result["지방세 납부액(합산 지급)"] == 940


def test_daily_combined_keeps_national_units_until_payment(call):
    # 하루 국세 1,053원을 먼저 1,050원으로 절사하면 7일분 국세와 지방세가 모두 줄어든다.
    result = call(DAILY, {"daily_wage": 189_000, "work_days": 7})["결과"]
    assert result["원천징수세액"] == 7_371
    assert result[PAY] == 7_370
    assert result["개인지방소득세 특별징수세액"] == 737
    assert result["지방세 납부액(합산 지급)"] == 730


@pytest.mark.parametrize(("balance", "payable", "first", "second"), [
    (-1, 0, 0, 0),
    (0, 0, 0, 0),
    (999_999, 999_990, 999_990, 0),
    (1_000_000, 1_000_000, 1_000_000, 0),
    (1_000_009, 1_000_000, 1_000_000, 0),
    (1_000_010, 1_000_010, 1_000_000, 10),
    (1_999_999, 1_999_990, 1_000_000, 999_990),
    (2_000_000, 2_000_000, 1_000_000, 1_000_000),
    (2_000_010, 2_000_010, 1_000_010, 1_000_000),
    (2_000_029, 2_000_020, 1_000_010, 1_000_010),
])
def test_installments_after_relief_and_prepayment(call, balance, payable, first, second):
    # 과세표준 1억 5천만원의 산출세액 3,706,000원에서 공제·감면과 같은 해 기납부액을 뺀다.
    args = {"year": 2025, "tax_base": 150_000_000, "local_credit": 4_000, "local_reduction": 2_000,
            "prepayments": [{"year": 2025, "kind": "특별징수", "amount": 3_700_000 - balance}]}
    ordinary = call(LOCAL, args)["결과"]
    assert ordinary["차감납부세액"] == balance and ordinary[PAY] == payable
    out = call(LOCAL, {**args, "request": "분할납부"})
    if not second:
        assert out["상태"] == "분납 대상 아님" and "error" not in out
        assert out["결과"] == ordinary
        assert out["결과"]["환급·충당 대상액"] == max(0, -balance)
        assert (out["납부할 금액"], out["분납할 금액"]) == (first, second)
        return
    plan = out["결과"]["분납"]
    assert (plan["1차 납부액"], plan["2차 납부액(최대)"]) == (first, second)
    assert plan["1차 납부액"] + plan["2차 납부액(최대)"] == ordinary[PAY]
    assert "세법 조문 MCP" in plan["요건 확인"]


def test_installments_follow_final_return_date(call):
    args = {"year": 2021, "tax_base": 150_000_000, "request": "분납"}
    for date_fields in ({}, {"filing_date": "2022-12-31"}):
        assert "적용 전" in call(LOCAL, {**args, **date_fields})["error"]
    first = call(LOCAL, {**args, "filing_date": "2023-01-01"})["결과"]["분납"]
    assert first["as_of"] == "2023-01-01" and first["2차 납부액(최대)"] == 1_880_000
    regular = call(LOCAL, {**args, "year": 2022})["결과"]["분납"]
    assert regular["as_of"] == "2023-05-01" and regular["2차 납부액(최대)"] == 1_880_000


@pytest.mark.parametrize("filing_date", ["", "2025-02-30", "2020-05-01"])
def test_invalid_filing_date(call, filing_date):
    out = call(LOCAL, {"year": 2025, "tax_base": 150_000_000,
                       "request": "분납", "filing_date": filing_date})
    assert "확정신고일" in out["error"] and "결과" not in out


def test_stdio_withholding_and_linked_installments():
    from tests.test_entry_tool_catalog import stdio_peer

    with stdio_peer() as peer:
        peer.call("find_tool", group="full")
        wage = peer.call(DAILY, year=2025, daily_wage=200_000)["결과"]
        assert wage["원천징수세액"] == 1_350
        assert wage["개인지방소득세 특별징수세액"] == 135
        assert wage["지방세 납부액(1일분 단독 지급)"] == 130
        week = peer.call(DAILY, year=2025, daily_wage=200_000, work_days=7)["결과"]
        assert week["원천징수세액"] == 9_450
        assert week["지방세 납부액(합산 지급)"] == 940

        args = {"year": 2025, "base": 150_000_000}
        record = {"tool": "income_tax", "args": args, "data": peer.call("income_tax", **args)}
        result = peer.call(LOCAL, year=2025, national_call=record, request="분납")["결과"]
        assert result[PAY] == 3_706_000
        assert result["분납"]["1차 납부액"] == result["분납"]["2차 납부액(최대)"] == 1_853_000

        inputs = {"year": 2025, "national_call": record, "local_credit": 2_706_000}
        ordinary = peer.call(LOCAL, **inputs)
        out = peer.call(LOCAL, **inputs, request="분납")
        assert out["상태"] == "분납 대상 아님" and "error" not in out
        assert out["결과"] == ordinary["결과"]
        assert out["납부할 금액"] == out["결과"][PAY] == 1_000_000
        assert out["분납할 금액"] == 0
