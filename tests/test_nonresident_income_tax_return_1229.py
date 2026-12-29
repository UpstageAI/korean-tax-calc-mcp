"""비거주자 소득세 과세방법·종합과세 신고(nonresident_income_tax_return) — 손계산·갈래·연도표 경계. 실조회 없음.

원문 요지(소득세법, 2016.1.1. 시행본과 현행 문언 같음)
- 제121조 ② 국내사업장이 있거나 국내원천 부동산소득이 있으면 종합과세(제156조제1항 원천징수 소득 제외), ③ 국내사업장이 없으면 소득별 분리과세,
  ④ 국내사업장이 있어도 제156조제1항 원천징수 소득은 분리과세, ⑤ 인적용역소득이 있으면 확정신고로 종합과세 선택.
- 제122조① 거주자 규정 준용, 본인 외 인적공제·제52조 특별소득공제·제59조의2 자녀세액공제·제59조의4 특별세액공제(⑨ 표준세액공제 포함, ⑩) 없음.
- 제126조⑤ 국내사업장이 없어도 근로·연금소득은 거주자 규정 준용(같은 제한).
- 세율(제55조①): 2016~2022 1,200만 6% / 4,600만 15% / 8,800만 24% …, 2023~ 1,400만 6% / 5,000만 15% / 8,800만 24% ….
"""
import pytest

from tests._helpers import call, dumps

TOOL = "nonresident_income_tax_return"


def run(**kw):
    args = {"year": 2025, "has_pe": False, **kw}
    return call(TOOL, args)


def ok(**kw):
    out = run(**kw)
    assert "결론" in out.get("결과", {}), out
    return out


# ================================================================================================================
# 손계산
# ================================================================================================================

def test_hand_1_wage_only_differs_from_wage_income_tax_by_standard_credit():
    # 총급여 60,000,000(2025): 근로소득공제 12,000,000 + 15,000,000 × 5% = 12,750,000 → 근로소득금액 47,250,000
    # 본인 기본공제 1,500,000 → 과세표준 45,750,000 → 840,000 + 31,750,000 × 15% = 5,602,500
    # 근로소득세액공제: 715,000 + 4,302,500 × 30% = 2,005,750 → 한도 max(660,000, 740,000 − 27,000,000 × 0.008) = 660,000
    # 결정세액 4,942,500. 거주자(wage_income_tax)는 표준세액공제 130,000을 더 빼 4,812,500 — 비거주자는 제59조의4⑨⑩·제126조⑤로 없음
    out = ok(incomes=[{"kind": "근로", "amount": 60_000_000, "withheld_tax": 3_000_000}])
    b = out["결과"]["근로·연금소득(제126조⑤)"]
    assert (b["과세표준"], b["산출세액"], b["세액공제"]["근로소득세액공제"], b["결정세액"]) == (45_750_000, 5_602_500, 660_000, 4_942_500)
    assert b["세액공제"]["특별세액공제(표준세액공제 포함)"] == 0 and b["납부할 세액"] == 1_942_500
    w = call("wage_income_tax", {"gross_pay": 60_000_000, "year": 2025})["결과"]
    assert (w["과세표준"], w["산출세액"], w["근로소득세액공제"]) == (b["과세표준"], b["산출세액"], b["세액공제"]["근로소득세액공제"])
    assert w["결정세액(참고)"] == 4_812_500 and b["결정세액"] - w["결정세액(참고)"] == w["표준세액공제"] == 130_000
    assert out["결과"]["결론"].startswith("종합과세 신고 대상 아님 — 근로·연금소득은") and "4,942,500원" in out["결과"]["결론"]


def test_hand_2_real_estate_rental_without_pe_is_global():
    # 국내사업장 없음 + 부동산 임대 소득금액 30,000,000 → 제121조② 종합과세. 본인 1,500,000 → 28,500,000
    #   2025: 840,000 + 14,500,000 × 15% = 3,015,000. 이자 1,000,000은 제156조① 원천징수로 끝남(분리)
    out = ok(incomes=[{"kind": "부동산", "amount": 40_000_000, "income_amount": 30_000_000},
                      {"kind": "이자", "amount": 1_000_000, "withheld_tax": 140_000}])
    assert out["결과"]["결론"].startswith("종합과세 신고 대상 — ") and "3,015,000원" in out["결과"]["결론"]
    assert out["결과"]["갈래"]["판정"] == "종합과세(제121조②)" and "부동산소득" in out["결과"]["갈래"]["근거"]
    g = out["결과"]["종합과세"]
    assert (g["종합소득금액"], g["과세표준"], g["산출세액"], g["결정세액"]) == (30_000_000, 28_500_000, 3_015_000, 3_015_000)
    assert [x["갈래"] for x in out["결과"]["소득별"]] == ["종합과세", "분리과세(원천징수)"]
    assert any(h["도구"] == "nonresident_withholding" for h in out["넘김"])


def test_hand_3_pe_business_with_withholding_credit_and_single_parent_reading():
    # 국내사업장 귀속 사업소득금액 80,000,000(2024), 본인 1,500,000 → 78,500,000
    #   840,000 + 36,000,000 × 15% + 28,500,000 × 24% = 840,000 + 5,400,000 + 6,840,000 = 13,080,000
    # 기납부: 원천징수 4,000,000(제124조① → 제76조 준용) + 중간예납 1,000,000 → 납부할 세액 8,080,000
    # 귀속되지 않는 사용료는 분리(제121조④), 귀속 이자 5,000,000 ≤ 2천만 → 제14조③6호 준용 분리(서이46017-10750)
    # 한부모 100만을 넣는 다른 읽기: 77,500,000 → 13,080,000 − 240,000 = 12,840,000
    out = ok(year=2024, has_pe=True, prepaid_tax=1_000_000, self_extra_claim="한부모", incomes=[
        {"kind": "사업", "amount": 200_000_000, "income_amount": 80_000_000, "pe_attributable": True, "withheld_tax": 4_000_000},
        {"kind": "사용료", "amount": 10_000_000, "pe_attributable": False, "withheld_tax": 2_000_000},
        {"kind": "이자", "amount": 5_000_000, "pe_attributable": True, "withheld_tax": 700_000}])
    g = out["결과"]["종합과세"]
    assert (g["과세표준"], g["산출세액"], g["기납부세액"]["합계"], g["납부할 세액"]) == (78_500_000, 13_080_000, 5_000_000, 8_080_000)
    assert [x["갈래"] for x in out["결과"]["소득별"]] == ["종합과세", "분리과세(원천징수)", "분리과세(제14조③6호 준용)"]
    assert out["결과"]["다른_읽기"]["한부모공제를 넣는 경우"]["결정세액"] == 12_840_000
    assert "원문·해석으로 확인되지 않음" in dumps(out["확인할 것"])


def test_hand_4_personal_services_election_two_amounts():
    # 국내사업장 없음, 인적용역 지급 30,000,000(원천징수 20% 6,000,000), 소득금액 20,000,000
    # 종합과세를 고르면: 20,000,000 − 1,500,000 = 18,500,000 → 840,000 + 4,500,000 × 15% = 1,515,000 → 환급 4,485,000
    out = ok(incomes=[{"kind": "인적용역", "amount": 30_000_000, "income_amount": 20_000_000, "withheld_tax": 6_000_000}])
    assert out["결과"]["결론"].startswith("종합과세 신고 대상 아님 — 지급할 때 원천징수로 끝남(제156조제1항)") and "제121조제5항" in out["결과"]["결론"]
    e = out["결과"]["인적용역_종합과세_선택"]
    assert e["원천징수로 끝내는 경우"] == {"원천징수세액 합계": 6_000_000}
    assert (e["종합과세를 고르는 경우"]["결정세액"], e["종합과세를 고르는 경우"]["환급받을 세액"], e["차이(종합과세 − 원천징수로 끝냄)"]) == (1_515_000, 4_485_000, -4_485_000)
    assert "정하지 않음" in e["안내"]


def test_hand_5_rate_table_2016_vs_2026():
    # 과세표준 28,500,000: 2016 → 720,000 + 16,500,000 × 15% = 3,195,000 / 2026 → 840,000 + 14,500,000 × 15% = 3,015,000
    for year, expected in ((2016, 3_195_000), (2022, 3_195_000), (2023, 3_015_000), (2026, 3_015_000)):
        g = ok(year=year, incomes=[{"kind": "부동산", "amount": 30_000_000}])["결과"]["종합과세"]
        assert g["산출세액"] == expected, year


def test_hand_6_woman_deduction_reading_and_income_limit():
    # 부동산 소득금액 20,000,000: 기본 18,500,000 → 1,515,000 / 부녀자 50만 넣으면 18,000,000 → 840,000 + 600,000 = 1,440,000
    out = ok(self_extra_claim="부녀자", incomes=[{"kind": "부동산", "amount": 20_000_000}])
    assert out["결과"]["종합과세"]["결정세액"] == 1_515_000
    assert out["결과"]["다른_읽기"]["부녀자공제를 넣는 경우"]["결정세액"] == 1_440_000
    # 종합소득금액 3천만원 초과면 부녀자공제 요건 밖 — 다른 읽기 없음
    out = ok(self_extra_claim="부녀자", incomes=[{"kind": "부동산", "amount": 30_000_001}])
    assert "다른_읽기" not in out["결과"] and "3천만" not in out["결과"]["결론"]
    assert "30,000,000원 이하일 때만" in dumps(out["확인할 것"])


# ================================================================================================================
# 인적공제 경계
# ================================================================================================================

@pytest.mark.parametrize("birth_year,expected", [(1955, 2_500_000), (1956, 1_500_000), (1940, 2_500_000)])
def test_elderly_deduction_boundary(birth_year, expected):
    # 2025 귀속: 70세 이상(2025 − 출생연도 ≥ 70)이면 경로우대 100만
    g = ok(birth_year=birth_year, incomes=[{"kind": "부동산", "amount": 30_000_000}])["결과"]["종합과세"]
    assert g["인적공제"]["합계"] == expected


def test_disabled_and_cap_by_income():
    g = ok(disabled=True, incomes=[{"kind": "부동산", "amount": 30_000_000}])["결과"]["종합과세"]
    assert g["인적공제"]["합계"] == 3_500_000 and g["과세표준"] == 26_500_000
    # 인적공제가 종합소득금액을 넘으면 넘는 부분은 없음(제51조④)
    g = ok(incomes=[{"kind": "부동산", "amount": 1_000_000}], other_income_deductions=500_000)["결과"]["종합과세"]
    assert (g["인적공제"]["공제액(종합소득금액 한도)"], g["그 밖의 소득공제(입력)"], g["과세표준"], g["결정세액"]) == (1_000_000, 0, 0, 0)


# ================================================================================================================
# 갈래
# ================================================================================================================

def test_no_pe_no_real_estate_ends_with_withholding():
    out = ok(incomes=[{"kind": "사용료", "amount": 50_000_000, "withheld_tax": 10_000_000},
                      {"kind": "배당", "amount": 3_000_000, "withheld_tax": 600_000}])
    assert list(out)[0] == "결과" and list(out["결과"])[:2] == ["결론", "갈래"]
    assert out["결과"]["결론"] == "종합과세 신고 대상 아님 — 지급할 때 원천징수로 끝남(제156조제1항)"
    assert out["결과"]["갈래"]["근거"].endswith("제121조제3항 소득별 분리과세")
    assert "종합과세" not in out["결과"] and [h["도구"] for h in out["넘김"]] == ["nonresident_withholding", "nonresident_withholding"]


def test_pe_with_only_unattributed_income():
    out = ok(has_pe=True, incomes=[{"kind": "사용료", "amount": 10_000_000, "pe_attributable": False, "withheld_tax": 2_000_000}])
    assert out["결과"]["결론"].startswith("종합과세할 소득 없음 — 지급할 때 원천징수로 끝남(제121조제4항")


def test_pe_wage_joins_global():
    # 국내사업장이 있으면 근로소득도 종합과세(제119조제7호는 제156조① 대상 아님) — 사업 30,000,000 + 근로 총급여 20,000,000
    # 근로소득공제 7,500,000 + 5,000,000 × 15% = 8,250,000 → 11,750,000. 종합 41,750,000 − 1,500,000 = 40,250,000
    # 산출 840,000 + 26,250,000 × 15% = 4,777,500. 근로분 4,777,500 × 11,750,000/41,750,000 = 1,344,565(원 미만 버림)
    # 근로소득세액공제 715,000 + 44,565 × 30% = 728,369(원 미만 버림) → 한도 740,000 안 → 728,369. 결정 4,049,131
    out = ok(has_pe=True, incomes=[{"kind": "사업", "amount": 30_000_000, "pe_attributable": True}, {"kind": "근로", "amount": 20_000_000}])
    g = out["결과"]["종합과세"]
    assert (g["종합소득금액"], g["과세표준"], g["산출세액"]) == (41_750_000, 40_250_000, 4_777_500)
    assert (g["세액공제"]["근로소득 산출세액"], g["세액공제"]["근로소득세액공제"], g["결정세액"]) == (1_344_565, 728_369, 4_049_131)


def test_classified_income_handoffs():
    out = ok(incomes=[{"kind": "퇴직", "amount": 50_000_000}, {"kind": "부동산등양도", "amount": 300_000_000}])
    assert [x["갈래"] for x in out["결과"]["소득별"]] == ["분류과세", "분류과세"]
    tools = [h["도구"] for h in out["넘김"]]
    assert "retirement_income_tax" in tools and "capital_gains_tax" in tools
    assert "제89조제1항제3호" in dumps(out["넘김"])


def test_housing_rental_treatments():
    out = ok(incomes=[{"kind": "부동산", "amount": 15_000_000, "housing_rental_treatment": "분리과세", "separate_tax": 560_000}])
    assert out["결과"]["결론"].startswith("종합소득세 확정신고 대상(분리과세 주택임대소득") and "560,000원" in out["결과"]["결론"]
    out = ok(incomes=[{"kind": "부동산", "amount": 15_000_000, "housing_rental_treatment": "비과세"}])
    assert out["결과"]["결론"].startswith("종합과세할 소득 없음")
    out = ok(incomes=[{"kind": "부동산", "amount": 30_000_000, "housing_rental_treatment": "분리과세", "separate_tax": 1_000_000},
                      {"kind": "부동산", "amount": 30_000_000, "name": "상가"}])
    g = out["결과"]["종합과세"]
    assert g["결정세액 합계(제64조의2)"] == g["결정세액"] + 1_000_000 and g["결정세액"] == 3_015_000
    # 결론 금액은 분리과세 세액까지 더한 4,015,000. 합산하면 60,000,000 − 1,500,000 = 58,500,000 → 840,000 + 36,000,000 × 15% + 8,500,000 × 24% = 8,280,000
    assert "납부할 세액 4,015,000원(종합과세분 3,015,000원 + 분리과세 주택임대 세액 1,000,000원)" in out["결과"]["결론"]
    assert out["결과"]["다른_읽기"]["주택임대소득을 종합과세로 합하는 경우(제64조의2①)"]["결정세액"] == 8_280_000
    out = ok(incomes=[{"kind": "부동산", "amount": 15_000_000, "housing_rental_treatment": "분리과세"}, {"kind": "부동산", "amount": 30_000_000}])
    assert "separate_tax)을 넣어야" in out["결과"]["결론"] and "원" not in out["결과"]["결론"].split("—")[1].split("separate_tax")[0]
    out = ok(incomes=[{"kind": "부동산", "amount": 15_000_000}])
    assert "housing_rental_treatment" in dumps(out["확인할 것"]) and "서면-2020-법령해석국조-3106" in dumps(out["확인할 것"])


def test_financial_over_limit_is_out_of_range_and_at_limit_separated():
    out = run(has_pe=True, incomes=[{"kind": "이자", "amount": 20_000_001, "pe_attributable": True}])
    assert out["오류 종류"] == "범위 밖" and "financial_income_aggregate" in dumps(out)
    out = ok(has_pe=True, incomes=[{"kind": "이자", "amount": 12_000_000, "pe_attributable": True},
                                   {"kind": "배당", "amount": 8_000_000, "pe_attributable": True}])
    assert out["결과"]["결론"].startswith("종합과세할 소득 없음")


def test_other_income_300man_default_separate_with_reading():
    # 국내사업장 귀속 기타소득금액 3,000,000 ≤ 300만 → 분리가 기본, 합산하면: 사업 30,000,000 + 3,000,000 − 1,500,000 = 31,500,000
    #   기본(사업만) 28,500,000 → 3,015,000 / 합산 31,500,000 → 840,000 + 17,500,000 × 15% = 3,465,000
    out = ok(has_pe=True, incomes=[{"kind": "사업", "amount": 30_000_000, "pe_attributable": True},
                                   {"kind": "기타", "amount": 3_000_000, "pe_attributable": True}])
    assert out["결과"]["종합과세"]["결정세액"] == 3_015_000
    assert out["결과"]["다른_읽기"]["기타소득(300만원 이하)을 합산하는 경우"]["결정세액"] == 3_465_000
    out = ok(has_pe=True, incomes=[{"kind": "사업", "amount": 30_000_000, "pe_attributable": True},
                                   {"kind": "기타", "amount": 3_000_001, "pe_attributable": True}])
    assert "다른_읽기" not in out["결과"] and out["결과"]["종합과세"]["종합소득금액"] == 33_000_001


# ================================================================================================================
# 입력 오류·범위 밖
# ================================================================================================================

@pytest.mark.parametrize("kw,text", [
    ({"incomes": [{"kind": "사용료", "amount": 1, "pe_attributable": True}]}, "has_pe=true일 때만"),
    ({"has_pe": True, "incomes": [{"kind": "사용료", "amount": 1}]}, "pe_attributable)를 넣으세요"),
    ({"has_pe": True, "incomes": [{"kind": "근로", "amount": 1, "pe_attributable": True}]}, "행에만 넣습니다"),
    ({"incomes": [{"kind": "근로", "amount": 10, "income_amount": 5}]}, "income_amount는 넣지 않습니다"),
    ({"incomes": [{"kind": "사업", "amount": 10, "income_amount": 11}]}, "보다 큽니다"),
    ({"incomes": [{"kind": "이자", "amount": 10, "housing_rental_treatment": "비과세"}]}, "부동산(주택임대) 행에만"),
    ({"incomes": [{"kind": "부동산", "amount": 10, "separate_tax": 1}]}, "'분리과세'일 때만"),
])
def test_input_errors(kw, text):
    out = run(**kw)
    assert out.get("오류 종류") == "입력" and text in dumps(out), out


@pytest.mark.parametrize("year", [2015, 2027])
def test_years_out_of_support(year):
    assert run(year=year, incomes=[{"kind": "사용료", "amount": 1}])["오류 종류"] == "범위 밖"


def test_scope_out_and_pe_checklist():
    out = ok(incomes=[{"kind": "사용료", "amount": 1_000_000}])
    assert any("제120조" in x for x in out["범위 밖"]) and any("financial_income_aggregate" in x for x in out["범위 밖"])
    assert "종속대리인" in dumps(out["확인할 것"]) and "residence_country" in dumps(out["확인할 것"])


def test_wage_income_tax_points_to_nonresident_tool():
    from korean_tax_calc_mcp.server import mcp
    assert "nonresident_income_tax_return" in mcp._tool_manager.get_tool("wage_income_tax").description


def test_local_relief_rural_6_message_marks_aggregation():
    # 30,000,000 × 4% = 1,200,000, 합산 세액 3,000,000(2022.1.1. 이후) → 85% 적용. 2% 세액 600,000은 합산 없이 200만원 이하 → 다른 읽기에 합산 표시
    out = call("local_tax_relief", {"acquired_on": "2026-03-10", "tax_base": 30_000_000, "rate_percent": 4, "object_class": "부동산",
                                    "relief_type": "면제", "relief_article": "제57조의2제1항", "aggregated_tax": 3_000_000})
    assert "실제 산출세액(합산 포함) 3,000,000원으로 판단하면" in dumps(out["확인할 것"])


# ================================================================================================================
# 검토 1차 지적 고침
# ================================================================================================================

@pytest.mark.parametrize("has_pe", [False, True])
def test_classified_only_conclusion_is_not_withholding(has_pe):
    out = ok(has_pe=has_pe, incomes=[{"kind": "퇴직", "amount": 50_000_000}, {"kind": "부동산등양도", "amount": 300_000_000}])
    c = out["결과"]["결론"]
    assert "원천징수로 끝남" not in c and "분류과세" in c and "제121조제2항" in c
    assert "확정신고 없음" not in out["결과"]["신고·납부"] or "분류과세 소득은 따로" in out["결과"]["신고·납부"]
    if not has_pe:
        assert out["결과"]["갈래"]["판정"] == "분류과세만(제121조②)"


def test_classified_mixed_with_withholding():
    out = ok(incomes=[{"kind": "퇴직", "amount": 50_000_000}, {"kind": "사용료", "amount": 1_000_000}])
    c = out["결과"]["결론"]
    assert c.startswith("종합과세 신고 대상 아님 — 지급할 때 원천징수로 끝남(제156조제1항)") and "퇴직소득은 거주자와 같은 방법으로 분류과세" in c
    assert "분류과세 소득: 따로 신고·납부" in out["결과"]["신고·납부"]


def test_no_global_income_reasons_are_specific():
    out = ok(incomes=[{"kind": "부동산", "amount": 15_000_000, "housing_rental_treatment": "비과세"}])
    assert out["결과"]["결론"] == "종합과세할 소득 없음 — 주택임대소득은 비과세(제12조제2호나목)"
    out = ok(has_pe=True, incomes=[{"kind": "이자", "amount": 5_000_000, "pe_attributable": True, "withheld_tax": 700_000}])
    assert "제14조제3항제6호 준용" in out["결과"]["결론"] and "제156조제1항" not in out["결과"]["결론"]
    assert "계산에 쓰지 않았습니다" in dumps(out["확인할 것"])


def test_other_income_alone_still_shows_combined_reading():
    # 국내사업장 귀속 기타소득금액 2,500,000만: 합산하면 2,500,000 − 1,500,000 = 1,000,000 × 6% = 60,000
    out = ok(has_pe=True, incomes=[{"kind": "기타", "amount": 2_500_000, "pe_attributable": True}])
    assert out["결과"]["결론"].startswith("종합과세할 소득 없음 — 국내사업장 귀속 기타소득은 제14조제3항제8호가목 준용")
    assert out["결과"]["다른_읽기"]["기타소득(300만원 이하)을 합산하는 경우"]["결정세액"] == 60_000


def test_personal_services_election_also_in_global_branch():
    # 국내사업장 있음: 귀속 사업소득금액 30,000,000(종합 3,015,000) + 귀속되지 않는 인적용역 20,000,000(원천징수 4,000,000, 제121조④)
    # 원천징수로 끝내면 3,015,000 + 4,000,000 = 7,015,000
    # 종합을 고르면 50,000,000 − 1,500,000 = 48,500,000(15% 구간) → 840,000 + (48,500,000 − 14,000,000) × 15% = 6,015,000
    out = ok(has_pe=True, incomes=[{"kind": "사업", "amount": 30_000_000, "pe_attributable": True},
                                   {"kind": "인적용역", "amount": 20_000_000, "pe_attributable": False, "withheld_tax": 4_000_000}])
    e = out["결과"]["인적용역_종합과세_선택"]
    assert list(e["원천징수로 끝내는 경우"].values()) == [7_015_000]
    assert e["종합과세를 고르는 경우"]["결정세액"] == 6_015_000 and e["차이(종합과세 − 원천징수로 끝냄)"] == -1_000_000
    assert "제121조제5항" in out["결과"]["결론"]


def test_input_checks_added_after_review():
    assert "귀속연도(2016)보다 늦습니다" in dumps(run(year=2016, birth_year=2020, incomes=[{"kind": "사용료", "amount": 1}]))
    assert "보다 큽니다" in dumps(run(incomes=[{"kind": "사용료", "amount": 10, "withheld_tax": 11}]))
    for year in (2016, 2018):
        out = run(year=year, incomes=[{"kind": "부동산", "amount": 10, "housing_rental_treatment": "분리과세", "separate_tax": 1}])
        assert out.get("오류 종류") == "입력" and "2019년 귀속부터" in dumps(out), year
    assert "결론" in ok(year=2019, incomes=[{"kind": "부동산", "amount": 10, "housing_rental_treatment": "분리과세", "separate_tax": 1}])["결과"]


def test_wage_only_final_note_conditioned_on_156_5():
    out = ok(incomes=[{"kind": "근로", "amount": 30_000_000}])
    assert "제156조의5에 따른 원천징수로 납부했으면" in dumps(out["확인할 것"])


def test_handoff_argument_names_match_target_tools():
    import asyncio
    from korean_tax_calc_mcp.server import mcp
    tools = {t.name: t for t in asyncio.run(mcp.list_tools())}
    out = ok(has_pe=False, residence_country="US", incomes=[
        {"kind": "이자", "amount": 1}, {"kind": "배당", "amount": 1}, {"kind": "사용료", "amount": 1}, {"kind": "인적용역", "amount": 1},
        {"kind": "기타", "amount": 1}, {"kind": "유가증권양도", "amount": 1}, {"kind": "퇴직", "amount": 1}, {"kind": "부동산등양도", "amount": 1},
        {"kind": "근로", "amount": 1}])
    seen = set()
    for h in out["넘김"]:
        if not h["도구"]:
            continue
        props = tools[h["도구"]].input_schema["properties"]
        assert set(h["인자"]) <= set(props), (h["도구"], set(h["인자"]) - set(props))
        seen.add(h["도구"])
    assert {"nonresident_withholding", "nonresident_capital_gains_withholding", "retirement_income_tax", "capital_gains_tax", "foreign_worker_flat_tax"} <= seen
