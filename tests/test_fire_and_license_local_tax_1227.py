"""소방분 지역자원시설세(지방세법 제146조)·등록면허세 면허분(제34조·제35조)."""
import pytest

from korean_tax_calc_mcp.tools.fire_facility_resource_tax import _BRACKETS, fire_facility_resource_tax as F
from korean_tax_calc_mcp.tools.license_registration_tax import license_registration_tax as L
from tests._helpers import call_raw

M = 1_000_000


def test_fire_bracket_table_is_continuous():
    # 제146조제3항제1호 표의 누적 세액이 앞 구간 끝 세액과 이어지는지(표를 옮겨 적을 때 틀리지 않았는지)
    rows = sorted(_BRACKETS)
    for (lo, fixed, rate), (nxt, nfixed, _) in zip(rows, rows[1:]):
        assert fixed + round((nxt - lo) * float(rate)) == nfixed


@pytest.mark.parametrize("value,tax", [(6 * M, 1_680), (8_571_428, 2_399), (8_571_429, 2_400),   # 과세표준 6백만원(=시가 857만여원 × 70%) 경계
                                       (30 * M, 10_700), (300 * M, 224_300)])
def test_fire_non_house_2026(value, tax):
    r = F(year=2026, building_kind="주택 외 건축물", standard_value=value)["결과"]
    base = r["과세표준"]
    assert base == value * 7 // 10
    assert r["산출세액"] == tax, (base, r)


def test_fire_risk_multipliers_and_mixed_use():
    one = F(year=2026, building_kind="주택 외 건축물", standard_value=300 * M)["결과"]["산출세액"]
    assert F(year=2026, building_kind="주택 외 건축물", standard_value=300 * M, fire_risk="화재위험")["결과"]["산출세액"] == 2 * one
    assert F(year=2026, building_kind="주택 외 건축물", standard_value=300 * M, fire_risk="대형 화재위험")["결과"]["산출세액"] == 3 * one
    mix = F(year=2026, building_kind="주택 외 건축물", standard_value=300 * M, fire_risk_value=100 * M, large_fire_risk_value=50 * M)["결과"]
    # 시행규칙 제75조제3항: X + X×(1/3) + 2X×(1/6)
    assert (mix["기본 세액(X)"], mix["화재위험 가산(Y)"], mix["대형 화재위험 가산(Z)"]) == (224_300, 74_766, 74_766)
    assert mix["납부할 금액(10원 미만 버림)"] == 373_830


def test_fire_house_ratio_by_year():
    one = dict(building_kind="주택(건축물 부분)", standard_value=50 * M)
    assert F(year=2021, **one)["결과"]["공정시장가액비율"] == "0.60"
    assert F(year=2025, one_household_one_home=True, official_price=500 * M, **one)["결과"]["공정시장가액비율"] == "0.44"
    assert F(year=2022, one_household_one_home=True, official_price=500 * M, **one)["결과"]["공정시장가액비율"] == "0.45"
    assert F(year=2027, one_household_one_home=True, official_price=500 * M, **one)["결과"]["공정시장가액비율"] == "0.60"
    r = F(year=2025, one_household_one_home=True, official_price=500 * M, **one)["결과"]
    assert (r["과세표준"], r["산출세액"]) == (22 * M, 11_300)        # 5,900 + 900만 × 6/10,000


def test_fire_unverified_ratio_years_need_input():
    e = F(year=2025, building_kind="주택 외 건축물", standard_value=50 * M)
    assert "확인 필요" in e["문제"][0]
    assert F(year=2025, building_kind="주택 외 건축물", standard_value=50 * M, fair_market_ratio=0.7)["결과"]["과세표준"] == 35 * M
    assert "확인 필요" in F(year=2020, building_kind="주택(건축물 부분)", standard_value=50 * M)["문제"][0]
    assert F(year=2016, building_kind="주택(건축물 부분)", standard_value=50 * M, fair_market_ratio=0.6)["결과"]["산출세액"] == 16_900
    assert "2016~2027" in F(year=2015, building_kind="주택 외 건축물", standard_value=1)["문제"][0]
    assert "2016~2027" in F(year=2028, building_kind="주택 외 건축물", standard_value=1)["문제"][0]


def test_fire_input_errors_and_2027_note():
    assert F(year=2026, building_kind="주택 외 건축물", standard_value=100, fire_risk="화재위험", fire_risk_value=10)["error"]
    assert F(year=2026, building_kind="주택 외 건축물", standard_value=100, fire_risk_value=80, large_fire_risk_value=30)["error"]
    assert F(year=2026, building_kind="주택 외 건축물", standard_value=100, one_household_one_home=True)["error"]
    assert F(year=2026, building_kind="주택(건축물 부분)", standard_value=100, one_household_one_home=True)["error"]
    r = F(year=2027, building_kind="주택 외 건축물", standard_value=100 * M)
    assert "2027.9.9." in r["판단"][0]["결론"] and "지방교육세" in " ".join(r["주의"])
    assert "판단" not in F(year=2026, building_kind="주택 외 건축물", standard_value=100 * M)


@pytest.mark.parametrize("cls,area,per", [("제1종", "인구 50만 이상 시", 67_500), ("제1종", "군", 27_000), ("제2종", "그 밖의 시", 34_000),
                                          ("제3종", "인구 50만 이상 시", 40_500), ("제4종", "그 밖의 시", 15_000), ("제5종", "군", 4_500)])
def test_license_rate_table(cls, area, per):
    for year in (2016, 2021, 2026, 2027):
        r = L(year=year, license_class=cls, area=area, count=3)["결과"]
        assert (r["건당 세액"], r["등록면허세"], r["지방교육세"]) == (per, 3 * per, 0)


def test_license_occasions():
    assert "정기분이 없음" in L(year=2026, license_class="제5종", area="군", validity="1년 이하")["문제"][0]
    assert "정기분이 없음" in L(year=2026, license_class="제5종", area="군", one_time=True)["문제"][0]
    new = L(year=2026, license_class="제5종", area="군", occasion="신규·변경")["결과"]["신고납부·부과"]
    assert "발급받거나 송달받기 전까지" in new and "한꺼번에" in new
    assert "확인 필요" in L(year=2020, license_class="제5종", area="군", occasion="신규·변경")["결과"]["신고납부·부과"]
    once = L(year=2026, license_class="제5종", area="군", occasion="신규·변경", one_time=True)["결과"]["신고납부·부과"]
    assert "다음 해 정기분이 없음" in once and "한꺼번에" not in once
    assert "1월 1일" in L(year=2026, license_class="제5종", area="군")["결과"]["신고납부·부과"]
    assert "2016~2027" in L(year=2015, license_class="제5종", area="군")["문제"][0]
    assert "판단" in L(year=2027, license_class="제5종", area="군")


def test_tools_via_server():
    r = call_raw("license_registration_tax", {"year": 2026, "license_class": "제3종", "area": "인구 50만 이상 시"})
    assert r["결과"]["등록면허세"] == 40_500
    r = call_raw("fire_facility_resource_tax", {"year": 2026, "building_kind": "주택 외 건축물", "standard_value": 300 * M})
    assert r["결과"]["산출세액"] == 224_300


def test_fire_ratio_source_notes():
    one = dict(building_kind="주택(건축물 부분)", standard_value=50 * M, one_household_one_home=True, official_price=500 * M)
    assert "해석" in F(year=2025, **one)["결과"]["공정시장가액비율 출처"]
    assert "특례 비율이 없어 일반 비율" in F(year=2027, **one)["결과"]["공정시장가액비율 출처"]
    assert "각 구별" in " ".join(F(year=2026, building_kind="주택 외 건축물", standard_value=M)["주의"])
