"""자동차세 도구 조문 대조(지방세법 제127조·제128조·제150조·제151조, 시행령 제122조·제123조·제125조 — 2026-12-26 조회)."""
from tests._helpers import call


def test_totals_equal_the_sum_of_displayed_amounts():
    # 1,001cc, 차령기산일 2024-08-01 → 제1기 70,070 + 제2기 66,566.5 → 연세액 136,636, 지방교육세 40,990
    r = call("vehicle_ownership_tax", {"year": 2026, "displacement_cc": 1001, "age_start_on": "2024-08-01"})["결과"]
    assert (r["제1기분_자동차세"], r["제2기분_자동차세"], r["자동차세_연세액"], r["지방교육세_연세액"]) == (70_070, 66_566, 136_636, 40_990)
    assert r["공제_전_합계"] == r["자동차세_연세액"] + r["지방교육세_연세액"] == 177_626
    # 전기 승용차 1월 연납: 공제 100,000 × 334/365 × 5% = 4,575.3… → 공제 후 95,424, 지방교육세 28,627
    p = call("vehicle_ownership_tax", {"year": 2026, "electric": True, "prepay_month": 1})["결과"]
    assert (p["자동차세_연납공제액"], p["자동차세_공제_후_연세액"], p["지방교육세_공제_후_연세액"]) == (4_575, 95_424, 28_627)
    assert p["공제_후_연간_합계"] == p["자동차세_공제_후_연세액"] + p["지방교육세_공제_후_연세액"] == 124_051


def test_lump_sum_levy_for_annual_tax_up_to_100k():
    # 제128조제4항: 연세액 10만원 이하 → 제1기분 부과 때 전액 부과 가능, 제2기분 세액 × 5% 공제
    out = call("vehicle_ownership_tax", {"year": 2026, "electric": True})
    assert out["결과"]["제1기_일괄부과_시"] == {"공제율(%)": 5, "공제액": 2_500, "자동차세_연세액": 97_500, "지방교육세": 29_250, "합계": 126_750}
    assert out["결과"]["공제_전_합계"] == 130_000 and any("제128조제4항" in n for n in out["주의"])
    # 1,400cc 차령 12년 이상: 196,000 × 50% = 98,000 → 공제 49,000 × 5% = 2,450
    old = call("vehicle_ownership_tax", {"year": 2026, "displacement_cc": 1400, "age_start_on": "2010-03-01"})["결과"]
    assert old["자동차세_연세액"] == 98_000 and old["제1기_일괄부과_시"]["자동차세_연세액"] == 95_550
    # 2027년 일괄 부과에도 이자율 확인 문구(연납과 겹쳐도 한 번만)
    for extra in ({}, {"prepay_month": 6}):
        y27 = call("vehicle_ownership_tax", {"year": 2027, "electric": True, **extra})
        assert y27["결과"]["제1기_일괄부과_시"]["자동차세_연세액"] == 97_500
        assert sum("2026-12-26 조회 기준" in n for n in y27["주의"]) == 1
    assert not any("2026-12-26 조회 기준" in n for n in out["주의"])
    # 10만원 초과면 없음
    over = call("vehicle_ownership_tax", {"year": 2026, "displacement_cc": 1600, "age_start_on": "2025-01-01"})
    assert "제1기_일괄부과_시" not in over["결과"] and not any("제128조제4항" in n for n in over["주의"])


def test_notes_cover_education_tax_exclusion_and_in_year_registration():
    out = call("vehicle_ownership_tax", {"year": 2026, "displacement_cc": 1600, "age_start_on": "2025-01-01"})
    assert any("제150조제7호" in n and "학교법인" in n for n in out["주의"])
    assert any("제128조제2항" in n and "영업용·비영업용 전환" in n for n in out["주의"])
    assert any("제151조제2항" in n for n in out["주의"])
    assert not any("제128조제2항제1호" in n for n in out["주의"])
    same_year = call("vehicle_ownership_tax", {"year": 2026, "displacement_cc": 1600, "age_start_on": "2026-03-02"})
    assert any("제128조제2항제1호 '수시로 부과할 수 있다'" in n and "vehicle_tax_proration" in n for n in same_year["주의"])
    assert all("그 해에 신규등록한 차량은 수시 부과 대상" in o["주의"][0] for o in (out, same_year))
    # 두 기분 세액의 합과 연세액의 1원 차이(66,566.5 × 2 = 133,133)는 주의에 밝힘
    half = call("vehicle_ownership_tax", {"year": 2026, "displacement_cc": 1001, "age_start_on": "2024-03-01"})
    assert (half["결과"]["제1기분_자동차세"], half["결과"]["제2기분_자동차세"], half["결과"]["자동차세_연세액"]) == (66_566, 66_566, 133_133)
    assert any("두 기분 세액의 합과 연세액" in n for n in half["주의"])
    assert same_year["결과"]["자동차세_연세액"] == 224_000
