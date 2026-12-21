"""상가 건물분과 토지의 6월 1일 시가표준액에서 재산세 본세까지 대조한다."""

import pytest

from tests._helpers import call


def calculate(asset_class, value, **kwargs):
    return call("nonresidential_property_tax", dict(year=2026, asset_class=asset_class, standard_value=value) | kwargs)


@pytest.mark.parametrize(("kind", "value", "base", "rate", "gross"), [
    # 건물은 금액 누진 없이 단일 세율. 과세표준 400원마다 산출세액이 1원 증가한다.
    ("일반 상가 건축물", 99_999_999, 69_999_999, "0.0025", 174_999),
    ("일반 상가 건축물", 100_000_000, 70_000_000, "0.0025", 175_000),
    ("일반 상가 건축물", 100_000_572, 70_000_400, "0.0025", 175_001),
    # 각 누진 경계는 해당 구간의 상한을 포함한다. 초과 구간의 세율과 원 단위 산출액도 확인.
    ("종합합산 토지", 71_428_570, 49_999_999, "0.002", 99_999),
    ("종합합산 토지", 71_428_572, 50_000_000, "0.002", 100_000),
    ("종합합산 토지", 71_428_573, 50_000_001, "0.003", 100_000),
    ("종합합산 토지", 142_857_142, 99_999_999, "0.003", 249_999),
    ("종합합산 토지", 142_857_143, 100_000_000, "0.003", 250_000),
    ("종합합산 토지", 142_857_145, 100_000_001, "0.005", 250_000),
    ("종합합산 토지", 200_000_000, 140_000_000, "0.005", 450_000),
    ("별도합산 토지", 285_714_285, 199_999_999, "0.002", 399_999),
    ("별도합산 토지", 285_714_286, 200_000_000, "0.002", 400_000),
    ("별도합산 토지", 285_714_288, 200_000_001, "0.003", 400_000),
    ("별도합산 토지", 1_428_571_428, 999_999_999, "0.003", 2_799_999),
    ("별도합산 토지", 1_428_571_429, 1_000_000_000, "0.003", 2_800_000),
    ("별도합산 토지", 1_428_571_430, 1_000_000_001, "0.004", 2_800_000),
    ("별도합산 토지", 2_000_000_000, 1_400_000_000, "0.004", 4_400_000),
    ("분리과세 농지·임야", 30_000_000, 21_000_000, "0.0007", 14_700),
    ("분리과세 골프장·고급오락장", 30_000_000, 21_000_000, "0.04", 840_000),
    ("분리과세 그 밖의 토지", 30_000_000, 21_000_000, "0.002", 42_000),
])
@pytest.mark.parametrize("year", [2026, 2027])
def test_property_tax_base_and_rate(kind, value, base, rate, gross, year):
    out = calculate(kind, value, year=year)
    assert out["as_of"] == f"{year}-06-01"
    if year == 2027:
        assert any("제36878호" in text for text in out["근거"])
    result = out["결과"]
    assert result["공정시장가액비율"] == "0.70"
    assert (result["과세표준"], result["한계세율"], result["재산세_산출세액"]) == (base, rate, gross)
    assert result["재산세_본세"] is None


@pytest.mark.parametrize(("prior", "cap", "amount"), [(100_001, 150_001, 150_001), (120_000, 180_000, 175_000)])
@pytest.mark.parametrize("year", [2026, 2027])
def test_cap_on_building_principal(prior, cap, amount, year):
    result = calculate("일반 상가 건축물", 100_000_000, prior_tax_equivalent=prior, year=year)["결과"]
    assert (result["본세_세부담상한액"], result["재산세_본세"]) == (cap, amount)


@pytest.mark.parametrize("year", [2025, 2028])
def test_property_tax_requires_verified_year(year):
    assert "error" in calculate("종합합산 토지", 100_000_000, year=year)


@pytest.mark.parametrize(("query", "tool"), [
    ("상가 건물 재산세", "nonresidential_property_tax"), ("건축물 재산세", "nonresidential_property_tax"),
    ("토지 재산세", "nonresidential_property_tax"), ("주택 재산세", "residential_property_tax"),
    ("다자녀 차량 취득세", "vehicle_acquisition_tax"), ("다자녀 취득세", "vehicle_acquisition_tax"),
])
def test_public_discovery(query, tool):
    assert call("find_tool", {"query": query})["결과"]["후보"][0]["도구"] == tool
