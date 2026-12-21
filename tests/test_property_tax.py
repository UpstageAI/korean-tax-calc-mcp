"""주택 재산세 손계산 대조."""
import pytest

from korean_tax_calc_mcp import server
from tests._helpers import call


def calculate(price, *, year=2026, single=True, old=False, prior_price=None, **kwargs):
    return server.residential_property_tax(year, price, single, old, prior_price, **kwargs)


def test_special_rate_and_urban_education_tax():
    # 3억 × 43% = 1.29억. 특례 3만 + 6900만 × 0.1% = 99,000.
    # 도시지역분 1.29억 × 0.14% = 180,600, 교육세 99,000 × 20% = 19,800.
    out = calculate(300_000_000, urban_area=True)
    tax = out["결과"]
    assert tax["과세표준"] == 129_000_000
    assert tax["1세대_1주택_특례세율_적용"]
    assert tax["재산세_본세"] == 99_000
    assert tax["도시지역분"] == 180_600
    assert tax["지방교육세"] == 19_800
    assert tax["연간_합계세액"] == 299_400
    assert [notice["합계세액"] for notice in tax["정기분_안분"]] == [149_700, 149_700]
    assert "제110조제3항" in out["근거"]["과세표준상한"]


@pytest.mark.parametrize(("price", "base", "tax"), [
    (100_000_000, 43_000_000, 21_500),
    (300_000_000, 129_000_000, 99_000),
    (500_000_000, 220_000_000, 260_000),
    (900_000_000, 405_000_000, 787_500),
])
def test_special_rate_each_bracket(price, base, tax):
    result = calculate(price)["결과"]
    assert result["1세대_1주택_특례세율_적용"]
    assert result["과세표준"] == base
    assert result["재산세_본세"] == tax


@pytest.mark.parametrize(("price", "single", "base", "tax"), [
    # 3억 × 60% = 1.8억 → 195,000 + 3000만 × 0.25%.
    (300_000_000, False, 180_000_000, 270_000),
    # 10억 × 45% = 4.5억 → 570,000 + 1.5억 × 0.4%.
    (1_000_000_000, True, 450_000_000, 1_170_000),
])
def test_standard_rate(price, single, base, tax):
    result = calculate(price, single=single)["결과"]
    assert not result["1세대_1주택_특례세율_적용"]
    assert result["과세표준"] == base
    assert result["재산세_본세"] == tax


def test_base_cap_uses_current_rate_for_both_prices():
    # 올해 5억 × 44% = 2.2억. 전년 2.5억 × 올해 비율 44% = 1.1억.
    # 상한 = 1.1억 + 2.2억 × 5% = 1.21억. 특례 = 3만 + 6100만 × 0.1%.
    tax = calculate(500_000_000, prior_price=250_000_000)["결과"]
    assert tax["상한_전_과세표준"] == 220_000_000
    assert tax["과세표준상한액"] == tax["과세표준"] == 121_000_000
    assert tax["과세표준상한_적용"]
    assert tax["재산세_본세"] == 91_000


@pytest.mark.parametrize(("prior_tax", "prior_urban", "applied", "tax", "urban"), [
    # 산출세액은 99,000과 180,600. 상한은 각각 84,000과 157,500.
    (80_000, 150_000, True, 84_000, 157_500),
    # 상한 105,000과 189,000이 각각 산출세액보다 높다.
    (100_000, 180_000, False, 99_000, 180_600),
    # 본세 상한만 걸린 경우 도시지역분을 본세 상한에 합산하지 않는다.
    (80_000, 180_000, True, 84_000, 180_600),
])
def test_burden_caps_are_separate(prior_tax, prior_urban, applied, tax, urban):
    result = calculate(
        300_000_000, old=True, urban_area=True,
        prior_tax_equivalent=prior_tax, prior_urban_tax_equivalent=prior_urban,
    )["결과"]
    assert result["세부담상한_적용"] is applied
    assert result["재산세_본세"] == tax
    assert result["도시지역분"] == urban
    assert result["지방교육세"] == tax // 5


def test_transition_ends_after_2028():
    # 공포된 규정상 3억 × 60% → 일반세율 본세 270,000. 2028년엔 80,000 × 105%로 제한.
    before = calculate(300_000_000, year=2028, old=True, prior_tax_equivalent=80_000)["결과"]
    after = calculate(300_000_000, year=2029, old=True)["결과"]
    assert before["재산세_본세"] == 84_000
    assert not after["세부담상한_경과조치_대상"]
    assert after["재산세_본세"] == 270_000


def test_missing_prior_tax_does_not_yield_final_amount():
    out = calculate(300_000_000, old=True, urban_area=True, prior_tax_equivalent=80_000)
    assert "○○○" in out["미확인"]
    assert "연간_합계세액" not in out["결과"]


def test_july_lump_sum_and_installment_limit():
    # 99,000 ≤ 200,000이면 조례에 따라 7월에 교육세 19,800과 함께 부과.
    small = calculate(300_000_000, july_lump_sum=True)["결과"]["정기분_안분"]
    assert len(small) == 1 and small[0]["합계세액"] == 118_800
    # 30억 × 60% = 18억 → 570,000 + 15억 × 0.4% = 6,570,000.
    # 회차별 3,285,000에서 250만원을 뺀 785,000까지 분할납부.
    large = calculate(3_000_000_000, single=False)["결과"]["정기분_안분"]
    assert [notice["분할납부_가능_최대액"] for notice in large] == [785_000, 785_000]


def test_find_tool_routes_residential_property_tax():
    result = server.find_tool("아파트 주택 재산세 계산")["결과"]
    assert result["후보"][0]["도구"] == "residential_property_tax"
    assert server.find_tool("토지 재산세")["결과"]["후보"][0]["도구"] == "nonresidential_property_tax"


@pytest.mark.parametrize(("year", "ratio", "base", "tax"), [
    (2021, "0.60", 180_000_000, 180_000),
    (2022, "0.45", 135_000_000, 105_000),
    (2023, "0.43", 129_000_000, 99_000),
    (2024, "0.43", 129_000_000, 99_000),
])
def test_public_year_rules(year, ratio, base, tax):
    out = call("residential_property_tax", {
        "year": year, "official_price": 300_000_000, "one_household_one_home": True,
        "taxed_before_2024": True, "prior_official_price": None, "prior_tax_equivalent": 300_000,
    })
    result = out["결과"]
    assert out["근거"]["과세기준일"] == f"{year}-06-01"
    assert (result["공정시장가액비율"], result["과세표준"], result["재산세_본세"]) == (ratio, base, tax)
    assert result["연간_합계세액"] == tax + tax // 5
    assert result["세부담상한_경과조치_대상"] is (year == 2024)
    assert result["과세표준상한액"] == (135_450_000 if year == 2024 else None)
    months = 3 if year == 2024 else 2
    assert any(f"{months}개월" in note for note in out["주의"])


@pytest.mark.parametrize(("price", "ratio", "cap_percent"), [
    (300_000_000, "0.43", 105),
    (300_000_001, "0.44", 110),
    (600_000_000, "0.44", 110),
    (600_000_001, "0.45", 130),
])
def test_historical_burden_caps_apply_without_transition_flag(price, ratio, cap_percent):
    args = dict(year=2023, prior_price=1, urban_area=True, prior_tax_equivalent=50_000)
    partial = calculate(price, **args)
    assert "연간_합계세액" not in partial["결과"]
    assert "도시지역분" in partial["미확인"]
    result = calculate(price, prior_urban_tax_equivalent=30_000, **args)["결과"]
    assert result["공정시장가액비율"] == ratio
    assert result["재산세_본세"] == 500 * cap_percent
    assert result["도시지역분"] == 300 * cap_percent
    assert result["과세표준상한액"] is None


def test_historical_special_rate_and_general_ratio():
    # 2021년 개정은 6월 1일 성립분에 소급한다. 9억원은 특례, 9억원 초과는 일반세율.
    assert calculate(900_000_000, year=2021)["결과"]["재산세_산출세액"] == 1_260_000
    assert not calculate(900_000_001, year=2021)["결과"]["1세대_1주택_특례세율_적용"]
    assert calculate(900_000_001, year=2022)["결과"]["공정시장가액비율"] == "0.45"
    assert calculate(300_000_000, year=2023, single=False)["결과"]["재산세_산출세액"] == 270_000
    assert "결과" not in calculate(300_000_000, year=2020)
