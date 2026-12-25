"""조문 산식으로 손으로 다시 셈한 금액(2026-12-25 재점검) — 구간 경계마다 한 건씩."""
import pytest
from tests._helpers import call

M = 1_000_000


@pytest.mark.parametrize("gross, deduction, tax, credit", [
    (4 * M, 2_800_000, 0, 0),                         # 500만 이하 70%
    (15 * M, 7_500_000, 360_000, 198_000),            # 350만 + 초과 40% / 산출세액 55%
    (30 * M, 9_750_000, 1_552_500, 740_000),          # 750만 + 초과 15% / 한도 74만
    (50 * M, 12_250_000, 4_177_500, 660_000),         # 1,200만 + 초과 5% / 한도 하한 66만
    (80 * M, 13_750_000, 9_780_000, 500_000),         # 한도 하한 50만
    (150 * M, 15_750_000, 31_022_500, 200_000),       # 1,475만 + 초과 2% / 한도 하한 20만
    (300 * M, 18_750_000, 86_365_000, 200_000),
])
def test_wage_income_deduction_and_credit(gross, deduction, tax, credit):
    # 소득세법 제47조①, 제55조①, 제59조①·②
    r = call("wage_income_tax", {"gross_pay": gross, "year": 2025})["결과"]
    assert (r["근로소득공제"], r["산출세액"], r["근로소득세액공제"]) == (deduction, tax, credit)


@pytest.mark.parametrize("base, tax", [(14 * M, 840_000), (50 * M, 6_240_000), (88 * M, 15_360_000), (150 * M, 37_060_000),
                                       (300 * M, 94_060_000), (500 * M, 174_060_000), (1_000 * M, 384_060_000), (1_200 * M, 474_060_000)])
def test_income_tax_brackets_2025(base, tax):
    assert call("income_tax", {"base": base, "year": 2025})["결과"]["산출세액"] == tax      # 소득세법 제55조①


def test_retirement_income_tax_converted_pay():
    # 제48조·제55조②: 근속 10년 공제 1,500만 → 환산급여 1억 200만 → 환산급여공제 6,170만 + 200만×45% → 과세표준 3,940만 → 465만 × 10/12
    r = call("retirement_income_tax", {"income": 100 * M, "years_of_service": 10, "retire_year": 2025})["결과"]
    assert (r["근속연수공제"], r["환산급여"], r["환산급여공제"], r["환산산출세액"], r["퇴직소득세"]) == (15 * M, 102 * M, 62_600_000, 4_650_000, 3_875_000)


@pytest.mark.parametrize("args, deduction, tax, payable", [
    ({"gift_value": 200 * M, "relation": "직계존속"}, 50 * M, 20 * M, 19_400_000),
    ({"gift_value": 700 * M, "relation": "배우자"}, 600 * M, 10 * M, 9_700_000),
    ({"gift_value": 100 * M, "relation": "직계존속", "recipient_minor": True}, 20 * M, 8 * M, 7_760_000),
    ({"gift_value": 3_500 * M, "relation": "직계존속"}, 50 * M, 1_265 * M, 1_227_050_000),
])
def test_gift_tax(args, deduction, tax, payable):
    # 상속세 및 증여세법 제53조·제56조·제69조
    r = call("gift_tax", {"gift_date": "2026-06-01", **args})["결과"]
    assert (r["증여재산공제"], r["산출세액"], r["납부할세액"]) == (deduction, tax, payable)


@pytest.mark.parametrize("actual, deductions, tax", [(1_000 * M, 1_500 * M, 438 * M), (200 * M, 1_000 * M, 638 * M), (2_500 * M, 2_300 * M, 148_500_000)])
def test_inheritance_spouse_deduction(actual, deductions, tax):
    # 제19조: 실제 상속액과 법정상속분 한도(30억×3/5 = 18억) 중 작은 금액, 최소 5억 — 일괄공제 5억과 합산.
    # 한도의 '상속재산의 가액'은 자산총액에서 비과세·공과금 및 채무·과세가액 불산입 재산만 뺀다(시행령 제17조①1~4호) —
    # 장례비용은 그 목록에 없어 한도에서는 빼지 않고, 과세가액(29억 9,500만 = 30억 − 장례비용 최저 500만)에서만 뺀다.
    r = call("inheritance_tax", {"year": 2026, "estate_value": 3_000 * M, "spouse": {"legal_share": "3/5", "actual": actual}, "children": 1})["결과"]
    assert (r["상속공제_합계"], r["산출세액"]) == (deductions, tax)


@pytest.mark.parametrize("base, sme, tax", [(5_000 * M, False, 500 * M), (50_000 * M, False, 5_800 * M), (200_000 * M, False, 28_800 * M), (500 * M, True, 35 * M)])
def test_minimum_tax_tiers(base, sme, tax):
    assert call("minimum_tax", {"base_before_incentives": base, "year": 2025, "sme": sme})["결과"]["최저한세"] == tax      # 조세특례제한법 제132조①


@pytest.mark.parametrize("args, credit", [
    ({"industry": "음식점", "purchase": 109 * M, "base": 150 * M, "individual": True}, 8_669_724),    # 9/109, 한도 70%
    ({"industry": "음식점", "purchase": 108 * M, "base": 300 * M, "individual": True}, 8_000_000),    # 8/108, 한도 60%
    ({"industry": "음식점", "purchase": 212 * M, "base": 300 * M, "individual": False}, 8_490_566),   # 6/106, 한도 50%
    ({"industry": "제조", "purchase": 104 * M, "base": 300 * M, "individual": True, "sme": True}, 4_000_000),   # 4/104, 한도 55%
])
def test_vat_deemed_input_credit(args, credit):
    assert call("vat_deemed_input_credit", {"period": "2026-1", **args})["결과"]["의제매입세액"] == credit      # 부가가치세법 제42조, 시행령 제84조


@pytest.mark.parametrize("due, until, penalty", [("2022-01-25", "2022-03-31", 149_000), ("2019-01-25", "2019-03-31", 171_000)])
def test_late_payment_penalty_splits_at_rate_change(due, until, penalty):
    # 국세기본법 시행령 제27조의4: 2019.2.12.부터 1일 0.025%, 2022.2.15.부터 0.022%
    assert call("late_payment_penalty", {"unpaid_tax": 10 * M, "due": due, "until": until})["결과"]["가산세"] == penalty


def test_high_value_one_house():
    # 시행령 제160조: 양도차익 × (양도가액 − 12억)/양도가액, 표2 보유 40% + 거주 40%
    r = call("capital_gains_income", {"asset_type": "주택", "acquisition_date": "2014-03-02", "transfer_date": "2026-03-01", "transfer_price": 2_000 * M,
                                      "acquisition_price": 1_000 * M, "one_house": True, "exempt_met": True, "residence_years": 11, "apply_basic_deduction": True})["결과"]
    assert (r["과세대상_양도차익"], r["장기보유특별공제액"], r["양도소득_과세표준"], r["산출세액"]) == (400 * M, 320 * M, 77_500_000, 12_840_000)


@pytest.mark.parametrize("year, income, withheld", [(2017, 2 * M, 400_000), (2019, 4 * M, 800_000), (2025, 4 * M, 800_000)])
def test_other_income_expense_rate_by_year(year, income, withheld):
    # 시행령 제87조: 2018.3.31.까지 80%, 2019년부터 60%
    r = call("other_income_aggregate", {"year": year, "items": [{"kind": "일시적인적용역", "amount": 10 * M}]})["결과"]
    assert (r["종합소득_합산_기타소득금액"], r["기납부_원천징수세액"]) == (income, withheld)
