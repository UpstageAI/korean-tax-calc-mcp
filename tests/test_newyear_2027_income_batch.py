"""2027년을 새로 받는 소득세 도구 8종 — 2026 결과와 대조, 대조 기록, 2028 거부, 개정 반영분."""
import pytest

from tests._helpers import call
from tests.test_newyear_2027_cit_adjust import shift
from tests.test_newyear_2027_open_five import year_free as _year_free


def year_free(obj):
    """발생 연도 칸(year)도 빼고 비교."""
    if isinstance(obj, dict):
        return {k: year_free(v) for k, v in obj.items() if k != "year"}
    if isinstance(obj, list):
        return [year_free(v) for v in obj]
    return _year_free(obj)

ME = {"name": "본인", "relation": "본인", "age": 40, "income_ok": True}
KID = {"name": "딸", "relation": "직계비속", "age": 5, "income_ok": True}
CASES = {
    "other_income_aggregate": {"year": 2026, "items": [
        {"kind": "일시적인적용역", "amount": 5_000_000},
        {"kind": "복권당첨금", "amount": 500_000_000, "actual_cost": 1_000},
        {"kind": "직무발명보상금_퇴직후", "amount": 10_000_000, "employment_exempt_used": 0}]},
    "religious_income": {"year": 2026, "amount": 40_000_000, "childcare_allowance": 2_400_000, "childcare_months": 12, "childcare_children": 1,
                         "meal_allowance": 2_400_000, "meal_months": 12, "meal_provided": False},
    "earned_income_gross_pay": {"year": 2026, "items": [
        {"kind": "급여", "amount": 50_000_000, "facts": {}},
        {"kind": "출산·보육수당", "amount": 6_000_000, "facts": {"purpose": "보육", "months": 12, "child_ages": [3, 5, 8]}},
        {"kind": "식사대", "amount": 3_000_000, "facts": {"months": 12, "meal_provided": False}}]},
    "income_loss_offset": {"year": 2026, "incomes": {"부동산임대": -5_000_000, "주거용임대": -3_000_000, "근로": 30_000_000},
                           "carryforwards": [{"year": 2022, "kind": "사업", "amount": 10_000_000}]},
    "individual_donation_expense": {"year": 2026, "base_income": 100_000_000, "hometown": 500_000, "general": 40_000_000},
    "special_tax_credit": {"year": 2026, "earner_type": "근로", "total_salary": 50_000_000, "persons": [ME, KID],
                           "expenses": [{"kind": "의료비", "amount": 3_000_000, "person": "본인"},
                                        {"kind": "교육비_취학전", "amount": 2_000_000, "person": "딸", "institution": "유치원"}],
                           "wage_computed_tax": 3_000_000},
    "daily_worker_withholding": {"year": 2026, "daily_wage": 200_000, "work_days": 7},
    "withholding_return": {"year": 2026, "month": 3, "lines": [{"코드": "A01", "인원": 3, "총지급액": 9_000_000, "소득세": 300_000},
                                                              {"코드": "A25", "인원": 1, "총지급액": 1_000_000, "소득세": 20_000}]},
}


@pytest.mark.parametrize("tool", sorted(CASES))
def test_2027_equals_2026(tool):
    old, new = call(tool, CASES[tool]), call(tool, shift(CASES[tool], 1))
    assert "error" not in old and "error" not in new, (old, new)
    assert "대조" not in old
    assert year_free(old["결과"]) == year_free(new["결과"])
    assert "2026-12-24" in " ".join(new["대조"])


@pytest.mark.parametrize("tool", sorted(CASES))
def test_2028_is_refused(tool):
    try:
        out = call(tool, shift(CASES[tool], 2))
    except Exception as exc:
        assert "2027" in str(exc)
    else:
        assert "error" in out


def test_hand_calculations_2027():
    o = call("other_income_aggregate", shift(CASES["other_income_aggregate"], 1))["결과"]
    # 일시적 인적용역 500만 × (1 − 60%) = 200만 × 20% = 40만 … 직무발명보상금 1,000만 − 비과세 700만 = 300만 × 20% = 60만
    assert o["종합소득_합산_기타소득금액"] == 5_000_000 and o["기납부_원천징수세액"] == 1_000_000
    # 복권 (5억 − 1,000) → 3억 × 20% + 199,999,000 × 30% = 119,999,700
    assert o["분리과세_원천징수세액"] == 119_999_700
    d = call("daily_worker_withholding", shift(CASES["daily_worker_withholding"], 1))["결과"]
    # (20만 − 15만) × 6% × 45% = 1,350 × 7일 = 9,450, 지방소득세 945 → 940
    assert d["원천징수세액"] == 9_450 and d["지방세 납부액(합산 지급)"] == 940
    e = call("earned_income_gross_pay", shift(CASES["earned_income_gross_pay"], 1))["결과"]
    # 비과세: 보육 20만 × 2명 × 12 = 480만 + 식사대 20만 × 12 = 240만
    assert e["비과세_합계"] == 4_800_000 + 2_400_000
    assert e["총급여액"] == 50_000_000 + 1_200_000 + 600_000


def test_pregnancy_period_birth_pay_from_2027_payments():
    item = {"kind": "출산·보육수당", "amount": 10_000_000,
            "facts": {"purpose": "출산", "during_pregnancy": True, "payment_count": 1, "related_party": False}}
    base = {"items": [{"kind": "급여", "amount": 50_000_000, "facts": {}}, item]}
    old, new = call("earned_income_gross_pay", {"year": 2026, **base}), call("earned_income_gross_pay", {"year": 2027, **base})
    assert old["결과"]["비과세_합계"] == 0 and old["결과"]["총급여액"] == 60_000_000
    assert any("2027.1.1. 이후 지급받는 분부터" in x for x in old["주의"])
    assert new["결과"]["비과세_합계"] == 10_000_000 and new["결과"]["총급여액"] == 50_000_000
    assert any("시행령 제17조의2제2항" in x for x in new["주의"])
    # 2027 귀속이라도 2026년에 지급받았으면 종전 요건
    early = {"year": 2027, "items": [base["items"][0], {**item, "facts": {**item["facts"], "paid_date": "2026-12-20"}}]}
    assert call("earned_income_gross_pay", early)["결과"]["비과세_합계"] == 0
    # 세 번째 지급·특수관계는 임신기간이어도 과세
    third = {"year": 2027, "items": [base["items"][0], {**item, "facts": {**item["facts"], "payment_count": 3}}]}
    assert call("earned_income_gross_pay", third)["결과"]["비과세_합계"] == 0
    assert "3번째 지급" in str(call("earned_income_gross_pay", third)) and "기간이 아님" not in str(call("earned_income_gross_pay", third))
    # 2026 귀속이라도 2027.1.1. 이후 지급받았으면 개정 규정(부칙 제2조제2항: 지급받는 분 기준)
    late = {"year": 2026, "items": [base["items"][0], {**item, "facts": {**item["facts"], "paid_date": "2027-01-10"}}]}
    assert call("earned_income_gross_pay", late)["결과"]["비과세_합계"] == 10_000_000


def test_preschool_academy_fee_is_blocked_only_for_2027_payments():
    def args(year, **extra):
        return {"year": year, "earner_type": "근로", "total_salary": 50_000_000, "persons": [ME, KID],
                "expenses": [{"kind": "교육비_취학전", "amount": 2_000_000, "person": "딸", **extra}], "wage_computed_tax": 3_000_000}
    assert call("special_tax_credit", args(2026))["결과"]["교육비_세액공제"] == 300_000          # 2026은 입력 없이 그대로
    need = call("special_tax_credit", args(2027))
    assert "error" in need and "institution" in need["문제"][0]
    blocked = call("special_tax_credit", args(2027, institution="학원"))
    assert "error" in blocked and "대통령령" in blocked["문제"][0]
    for inst in ("유치원", "어린이집", "체육시설"):
        assert call("special_tax_credit", args(2027, institution=inst))["결과"]["교육비_세액공제"] == 300_000
    assert call("special_tax_credit", args(2027, institution="학원", paid_before_2027=True))["결과"]["교육비_세액공제"] == 300_000


def test_2027_notes():
    o = call("other_income_aggregate", shift(CASES["other_income_aggregate"], 1))
    assert any("제22호의3" in x and "계산하지 않음" in x for x in o["대조"])
    r = call("religious_income", shift(CASES["religious_income"], 1))
    assert any("위탁아동" in x for x in r["대조"])
    i = call("income_loss_offset", shift(CASES["income_loss_offset"], 1))
    assert any("주거용 건물 임대업" in x for x in i["대조"])
    g = call("individual_donation_expense", shift(CASES["individual_donation_expense"], 1))
    assert any("제58조" in x and "법률 제22152호" in x for x in g["대조"])
