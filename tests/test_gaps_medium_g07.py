import pytest

from _helpers import call

TOOL = "vat_housing_land_rent_split"
BASE = {
    "period": "2022-1",
    "housing_area": 30,
    "footprint_area": 60,
    "total_land_area": 750,
    "land_value": 400_000_000,
    "building_value": 100_000_000,
    "days": 91,
}


def calculate(**overrides):
    return call(TOOL, BASE | overrides)


def test_separate_equal_area_with_excess_land():
    response = calculate(
        commercial_area=30, mode="분리임대", housing_rent=3_000_000, housing_deposit=21_900_000,
        commercial_rent=6_000_000, commercial_deposit=43_800_000, rate="0.015",
    )
    assert response["결과"] == {
        "과세표준_합계": 7_643_112,
        "건물_과세공급가액": 0,
        "토지_과세공급가액": 1_479_312,
        "상가_전액과세_공급가액": 6_163_800,
        "실지귀속_과세금액": 0,
        "면세_공급가액": 1_602_588,
        "부가가치세": 764_311,
    }
    calc = response["계산"]
    assert calc["간주임대료"] == {"전체": None, "주택계약": 81_900, "상가계약": 163_800}
    assert calc["주택_귀속토지면적"] == 375
    assert calc["면세_토지면적"] == 150
    assert calc["과세_토지면적"] == 600
    assert "제2항제2호" in calc["겸용주택_판정"]


def test_combined_three_story_building_uses_footprint():
    response = calculate(
        housing_area=200, commercial_area=100, footprint_area=100, total_land_area=1500,
        land_value=500_000_000, building_value=300_000_000, rent=30_000_000,
        deposit=438_000_000, days=181, rate=0.03,
    )
    assert response["계산"]["간주임대료"]["전체"] == 6_516_000
    assert response["계산"]["주택_부수토지_면세한도"] == 500
    assert response["결과"]["건물_과세공급가액"] == 0
    assert response["결과"]["토지_과세공급가액"] == 15_215_000
    assert response["결과"]["과세표준_합계"] == 15_215_000


def test_combined_leap_year_with_direct_fee_and_no_housing_land_excess():
    response = calculate(
        period="2024-1", commercial_area=60, footprint_area=90, total_land_area=300,
        land_value=200_000_000, building_value=800_000_000, rent=15_000_000,
        deposit=500_000_000, commercial_direct_fee=900_000, rate=0.029,
    )
    assert response["계산"]["간주임대료"]["전체"] == 3_605_191
    assert response["계산"]["주택_귀속토지면적"] == response["계산"]["면세_토지면적"] == 100
    assert response["결과"]["토지_과세공급가액"] == 2_480_692
    assert response["결과"]["건물_과세공급가액"] == 9_922_768
    assert response["결과"]["실지귀속_과세금액"] == 900_000
    assert response["결과"]["과세표준_합계"] == 13_303_460
    assert any("이자수익을 차감하지" in note for note in response["주의"])


@pytest.mark.parametrize(
    "period, article, mixed",
    [
        ("2024-06-30", "제1항·제2항", "제2항제2호"),
        ("2024-1", "제1항·제2항", "제2항제2호"),
        ("2024-07-01", "제1항~제3항", "제3항제2호"),
        ("2024-2", "제1항~제3항", "제3항제2호"),
    ],
)
def test_supply_period_application_rule(period, article, mixed):
    response = calculate(period=period, commercial_area=30, deposit=366_000_000, days=1)
    assert f"제41조{article}" in response["근거"]
    assert mixed in response["계산"]["겸용주택_판정"]
    assert response["계산"]["간주임대료"]["전체"] == 35_000


def test_separate_housing_majority_combines_contracts():
    response = calculate(
        period="2025-2", housing_area=80, commercial_area=40, mode="분리임대",
        housing_rent=700_000, commercial_rent=300_000, housing_deposit=36_500_000,
        commercial_deposit=73_000_000, days=10,
    )
    assert response["계산"]["간주임대료"] == {"전체": None, "주택계약": 31_000, "상가계약": 62_000}
    result = response["결과"]
    assert result["상가_전액과세_공급가액"] == result["건물_과세공급가액"] == 0
    assert result["과세표준_합계"] == result["토지_과세공급가액"] == 524_640
    assert result["면세_공급가액"] == 568_360
    assert any("두 계약의 대가를 합산" in note for note in response["주의"])


def test_rural_multiple_and_floor_area_limit():
    rural = calculate(urban_area=False, total_land_area=600, rent=1_000_000)
    assert rural["계산"]["배수"] == 10
    assert rural["계산"]["면세_토지면적"] == 600
    assert rural["결과"]["과세표준_합계"] == 0
    tall = calculate(housing_area=350, rent=1_000_000)
    assert tall["계산"]["주택_부수토지_면세한도"] == 350
    assert tall["결과"]["토지_과세공급가액"] == 426_666


def test_explicit_housing_footprint():
    response = calculate(commercial_area=30, housing_footprint_area=20.25, rent=1_000_000)
    assert response["계산"]["면세_토지면적"] == 101.25
    assert response["결과"]["토지_과세공급가액"] == 692_000


@pytest.mark.parametrize(
    "period, expected",
    [("2016-1", 18_000), ("2022-2", 12_000), ("2026-2", 31_000)],
)
def test_default_rate_table(period, expected):
    year_days = 366 if period.startswith("2016") else 365
    response = calculate(period=period, days=1, deposit=year_days * 1_000_000)
    assert response["계산"]["간주임대료"]["전체"] == expected


def test_taxable_land_and_building_are_floored_separately():
    response = calculate(
        housing_area=1, commercial_area=3, footprint_area=4, total_land_area=20,
        land_value=100, building_value=100, rent=2,
    )
    # 두 과세 공급가액이 각각 0.75원이므로 각 구성액의 원 미만을 버린다.
    assert response["결과"]["과세표준_합계"] == 0
    assert response["결과"]["면세_공급가액"] == 2


@pytest.mark.parametrize(
    "overrides, field",
    [
        ({"period": "2024-02-30"}, "period"),
        ({"period": "2024-07-01suffix"}, "period"),
        ({"period": "2015-2"}, "period"),
        ({"period": "2027-1"}, "period"),
        ({"housing_area": 0}, "housing_area"),
        ({"footprint_area": 0}, "footprint_area"),
        ({"total_land_area": 0}, "total_land_area"),
        ({"commercial_area": -1}, "commercial_area"),
        ({"housing_footprint_area": 61}, "housing_footprint_area"),
        ({"housing_footprint_area": 0}, "housing_footprint_area"),
        ({"land_value": 0}, "land_value"),
        ({"building_value": 0}, "building_value"),
        ({"mode": "분리임대", "rent": 1}, "mode"),
        ({"housing_deposit": 1}, "mode"),
        ({"mode": "분리임대", "commercial_rent": 1}, "commercial_area"),
        ({"deposit": -1}, "deposit"),
        ({"days": 183}, "days"),
        ({"period": "2022-07-01", "days": 185}, "days"),
        ({"rate": "1/0"}, "rate"),
        ({"rate": -0.01}, "rate"),
    ],
)
def test_invalid_inputs_do_not_calculate(overrides, field):
    result = calculate(**overrides)
    assert result["error"] == "입력 확인 필요 — 계산하지 않음"
    assert result["문제"] and field in result["필요 입력"]
    assert "결과" not in result


@pytest.mark.parametrize("query", ["상가주택 월세 안분", "주택 부수토지", "mixed-use rental vat"])
def test_find_tool(query):
    response = call("find_tool", {"query": query})
    assert response["결과"]["후보"][0]["도구"] == TOOL
