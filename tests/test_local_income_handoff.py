"""개인지방소득세 일반 종합소득분의 국세 인계와 신고세액."""
import pytest

from korean_tax_calc_mcp.engine.calc_local_income import local_comprehensive_income_tax
from korean_tax_calc_mcp.server import call_record


def _income_call(call, year, base):
    response = call("income_tax", {"year": year, "base": base})
    record = call_record(response["호출_id"])
    return {"tool": record["tool"], "args": record["args"], "data": response}


def _assert_error(response, message):
    assert message in response["error"]
    assert "결과" not in response


@pytest.mark.parametrize(("year", "expected"), [
    (2021, 678_000), (2022, 678_000), (2023, 624_000),
    (2024, 624_000), (2025, 624_000), (2026, 624_000),
])
def test_local_comprehensive_direct_matches_linked(call, year, expected):
    # 제92조①. 2022년까지 582,000 + 400만 × 24/1000,
    # 2023년부터 84,000 + 3,600만 × 15/1000.
    record = _income_call(call, year, 50_000_000)
    adjustments = {
        "local_credit": 10_000,
        "prepayments": [{"year": year, "kind": "특별징수", "amount": 15_000}],
    }
    linked = local_comprehensive_income_tax(year, national_call=record, **adjustments)
    direct = local_comprehensive_income_tax(year, tax_base=50_000_000, **adjustments)
    assert linked == direct
    assert linked["결과"]["산출세액"] == expected
    assert linked["결과"]["차감납부세액"] == expected - 25_000


def test_local_comprehensive_credit_and_prepayment():
    # 624,000 + 1천만 × 24/1000 = 864,000. 지방세 공제·감면 후 834,000,
    # 특별징수 40,000과 수시부과 60,000을 차감하면 납부액은 734,000원.
    result = local_comprehensive_income_tax(
        2025, tax_base=60_000_000, local_credit=10_000, local_reduction=20_000,
        prepayments=[{"year": 2025, "kind": "특별징수", "amount": 40_000},
                     {"year": 2025, "kind": "수시부과", "amount": 60_000}],
    )["결과"]
    assert result["산출세액"] == 864_000
    assert result["적용 공제·감면 합계"] == 30_000
    assert result["결정세액"] == 834_000
    assert result["기납부세액"] == 100_000
    assert result["납부할 금액(10원 미만 버림)"] == result["차감납부세액"] == 734_000
    assert result["환급·충당 대상액"] == 0


def test_credit_limit_precedes_prepayment_refund():
    # 제94조 단서로 공제·감면은 산출세액 6,000원이 한도. 기납부액만 환급·충당 대상.
    result = local_comprehensive_income_tax(
        2024, tax_base=1_000_000, local_credit=4_000, local_reduction=4_000,
        prepayments=[{"year": 2024, "kind": "특별징수", "amount": 3_000}],
    )["결과"]
    assert result["적용 공제·감면 합계"] == 6_000
    assert result["결정세액"] == result["납부할 금액(10원 미만 버림)"] == 0
    assert result["차감납부세액"] == -3_000
    assert result["환급·충당 대상액"] == 3_000


@pytest.mark.parametrize(("paid", "balance", "excess"), [(6_000, 0, 0), (6_500, -500, 500)])
def test_payments_settle_only_the_remaining_liability(paid, balance, excess):
    # 결정세액 100만 × 6/1000 = 6,000원. 같은 금액을 냈으면 0원, 6,500원을 냈으면 초과 500원.
    result = local_comprehensive_income_tax(
        2025, tax_base=1_000_000, prepayments=[{"year": 2025, "kind": "특별징수", "amount": paid}],
    )["결과"]
    assert result["차감납부세액"] == balance
    assert result["환급·충당 대상액"] == excess
    assert result["납부할 금액(10원 미만 버림)"] == 0


@pytest.mark.parametrize(("base", "gross", "rate"), [
    (0, 0, 6),
    (13_999_999, 83_999, 6), (14_000_000, 84_000, 6), (14_000_001, 84_000, 15),
    (50_000_000, 624_000, 15), (88_000_000, 1_536_000, 24),
    (150_000_000, 3_706_000, 35), (300_000_000, 9_406_000, 38),
    (500_000_000, 17_406_000, 40), (1_000_000_000, 38_406_000, 42),
    (1_000_000_200, 38_406_009, 45),
])
def test_statutory_bracket_and_rounding(base, gross, rate):
    # 제92조① 표의 경계는 "이하". 최고 구간에서 200 × 45/1000 = 9원은
    # 산출세액에 남고 납부 단계에서만 10원 미만 끝수가 빠진다.
    result = local_comprehensive_income_tax(2025, tax_base=base)["결과"]
    assert result["한계세율(천분율)"] == rate
    assert result["산출세액"] == result["결정세액"] == gross
    assert result["납부할 금액(10원 미만 버림)"] == gross // 10 * 10


@pytest.mark.parametrize("year", [2020, 2027, 2025.0, True])
def test_local_comprehensive_unknown_year(year):
    _assert_error(local_comprehensive_income_tax(year, tax_base=50_000_000), "귀속연도")


def test_handoff_rejects_year_mismatch_even_with_identical_rates(call):
    record = _income_call(call, 2024, 50_000_000)
    _assert_error(local_comprehensive_income_tax(2025, national_call=record), "귀속연도")


def test_handoff_checks_source_and_original_inputs(call):
    record = _income_call(call, 2025, 50_000_000)
    _assert_error(local_comprehensive_income_tax(2025, national_call=record["data"]), "원래 입력")
    for update, message in [
        ({"tool": "corporate_tax"}, "종합소득세"),
        ({"args": {"base": 50_000_000}}, "귀속연도"),
        ({"args": {"year": 2025}}, "과세표준"),
        ({"args": {"year": 2025, "base": 60_000_000}}, "산출세액"),
        ({"data": {"결과": {}}}, "국세 산출세액"),
        ({"data": {**record["data"], "error": "오류"}}, "성공"),
    ]:
        _assert_error(local_comprehensive_income_tax(2025, national_call={**record, **update}), message)
    _assert_error(local_comprehensive_income_tax(2025, tax_base=0, national_call=record), "하나")
    _assert_error(local_comprehensive_income_tax(2025), "하나")


@pytest.mark.parametrize("income_type", ["양도소득", "퇴직소득", "법인소득", "금융소득 비교과세"])
def test_unsupported_income_type_has_no_amount(income_type):
    _assert_error(local_comprehensive_income_tax(2025, tax_base=0, income_type=income_type), "일반 종합소득")


@pytest.mark.parametrize(("inputs", "message"), [
    ({"tax_base": -1}, "과세표준"),
    ({"local_credit": True}, "세액공제"), ({"local_reduction": -1}, "세액감면"),
    ({"prepayments": {}}, "목록"),
    ({"prepayments": [{"year": 2024, "kind": "특별징수", "amount": 50}]}, "귀속연도"),
    ({"prepayments": [{"year": 2025, "kind": "국세 원천징수", "amount": 50}]}, "기납부 유형"),
    ({"prepayments": [{"year": 2025, "kind": "특별징수", "amount": -1}]}, "정수"),
    ({"prepayments": [{"year": 2025, "kind": "특별징수", "amount": 1.5}]}, "정수"),
    ({"prepayments": [{"year": 2025, "kind": "수시부과"}]}, "정수"),
])
def test_malformed_local_amounts_have_no_result(inputs, message):
    _assert_error(local_comprehensive_income_tax(2025, **{"tax_base": 0, **inputs}), message)
