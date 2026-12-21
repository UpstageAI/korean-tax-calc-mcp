import pytest

from korean_tax_calc_mcp import server
from tests._helpers import call


def calc(kind, **kwargs):
    return server.registration_license_tax(kind, kwargs.pop("as_of", "2026-12-03"), **kwargs)


def amounts(output):
    result = output["결과"]
    return tuple(result[key] for key in ("등록면허세", "지방교육세", "합계"))


def test_mortgage_setup_through_mcp():
    output = call("registration_license_tax", {
        "registration_type": "근저당권 설정", "as_of": "2026-12-03",
        "tax_base": 100_000_000,
    })
    # 제28조제1항제1호다목2): 1억 × 0.2%. 제151조제1항제2호: 본세 × 20%.
    assert amounts(output) == (200_000, 40_000, 240_000)
    assert "지방세법 제28조제1항제1호다목2)" in output["근거"]


@pytest.mark.parametrize("kind", ["말소", "단순 변경"])
def test_other_real_estate_registration(kind):
    # 제28조제1항제1호마목: 6,000원 × 2건. 제151조제1항제2호: 2,400원.
    output = calc(kind, count=2)
    assert amounts(output) == (12_000, 2_400, 14_400)
    assert output["결과"]["최저세액 적용"] is False


@pytest.mark.parametrize(("base", "registration", "education", "minimum"), [
    (2_999_999, 6_000, 1_200, True),
    (3_000_000, 6_000, 1_200, False),
    (3_005_000, 6_010, 1_202, False),
])
def test_real_estate_minimum_boundary(base, registration, education, minimum):
    # 제28조제1항 단서·제1호마목: 6,000 ÷ 0.002 = 300만 원.
    output = calc("근저당권 설정", tax_base=base)
    assert amounts(output) == (registration, education, registration + education)
    assert output["결과"]["최저세액 적용"] is minimum


@pytest.mark.parametrize(("metro", "excluded", "registration", "education"), [
    (False, None, 112_500, 22_500),
    (True, False, 337_500, 67_500),
    (True, True, 112_500, 22_500),
])
def test_corporate_formation(metro, excluded, registration, education):
    # 제28조제1항제6호가목1): 1,000만 × 0.4% = 4만 원이므로 112,500원.
    # 제28조제2항제1호: 중과 3배 시 337,500원. 제151조제1항제2호: 각 20%.
    output = calc("법인 설립", tax_base=10_000_000, metro_area=metro, exempt_industry=excluded)
    assert amounts(output) == (registration, education, registration + education)
    assert output["결과"]["최저세액 적용"] is True
    if excluded:
        assert "제28조제3항 판정 필요" in output["사후 중과"]


def test_metro_capital_increase():
    # 제28조제1항제6호가목2)와 제2항제1호·제2호: 5천만 × 0.4% × 3.
    args = {"tax_base": 50_000_000, "metro_area": True, "exempt_industry": False}
    assert amounts(calc("법인 증자", within_metro_five_years=True, **args)) == (600_000, 120_000, 720_000)
    assert amounts(calc("법인 증자", within_metro_five_years=False, **args)) == (200_000, 40_000, 240_000)
    assert calc("법인 증자", **args)["상태"] == "판정 필요"


def test_unresolved_industry_and_change():
    for output in (calc("법인 설립", tax_base=50_000_000, metro_area=True), calc("권리금액 변경")):
        assert output["상태"] == "판정 필요"
        assert "결과" not in output


@pytest.mark.parametrize(("kind", "clause"), [("면허분", "제34조"), ("주민세", "제74조")])
def test_unsupported_taxes(kind, clause):
    output = calc(kind)
    assert output["상태"] == "지원하지 않음"
    assert any(clause in basis for basis in output["근거"])


@pytest.mark.parametrize("day", ["2026-01-01", "2026-06-30", "2026-07-01", "2026-12-31"])
def test_2026_effective_dates(day):
    output = calc("말소", as_of=day)
    assert output["세율표 적용 시작일"] == "2026-01-01"
    assert amounts(output) == (6_000, 1_200, 7_200)


def test_ownership_requires_taxability_confirmation():
    args = {"tax_base": 100_000_000}
    assert calc("소유권 보존", **args)["상태"] == "판정 필요"
    assert calc("소유권 보존", taxable_ownership=False, **args)["상태"] == "지원하지 않음"
    # 제28조제1항제1호가목: 1억 × 0.8%.
    assert amounts(calc("소유권 보존", taxable_ownership=True, **args)) == (800_000, 160_000, 960_000)


def test_paid_housing_transfer_rate():
    # 제28조제1항제1호나목1) 단서: 확인된 주택 취득세율 1.67% × 50%.
    # 과세표준 7억 원 × 0.835% = 5,845,000원.
    output = calc("소유권 이전(유상)", tax_base=700_000_000, taxable_ownership=True,
                  housing_acquisition_rate_bps=167)
    assert amounts(output) == (5_845_000, 1_169_000, 7_014_000)


@pytest.mark.parametrize(("day", "edition"), [
    ("2027-01-01", "제21308호"), ("2027-09-08", "제21308호"),
    ("2027-09-09", "제21901호"), ("2027-09-10", "제21901호"), ("2027-12-31", "제21901호"),
])
@pytest.mark.parametrize(("kind", "base", "expected"), [
    ("말소", None, (6_000, 1_200, 7_200)),
    ("저당권 설정", 2_999_999, (6_000, 1_200, 7_200)),
    ("근저당권 설정", 100_000_000, (200_000, 40_000, 240_000)),
    ("전세권 설정", 3_005_000, (6_010, 1_202, 7_212)),
    ("가등기", 50_000_000, (100_000, 20_000, 120_000)),
])
def test_verified_2027_real_estate_registrations(day, edition, kind, base, expected):
    output = call("registration_license_tax", {
        "registration_type": kind, "as_of": day, "tax_base": base,
    })
    assert amounts(output) == expected
    assert output["세율표 적용 시작일"] == "2027-01-01"
    assert output["원문 확인일"] == "2026-12-21"
    assert any(edition in law for law in output["근거"])


@pytest.mark.parametrize("kind", ["법인 설립", "소유권 이전(상속)", "단순 변경", "권리금액 변경"])
def test_unverified_2027_registrations(kind):
    output = call("registration_license_tax", {"registration_type": kind, "as_of": "2027-01-01"})
    assert "2027년" in output["error"]
    assert "결과" not in output


@pytest.mark.parametrize("day", ["2025-12-31", "2028-01-01"])
def test_registration_outside_year_table(day):
    output = call("registration_license_tax", {"registration_type": "말소", "as_of": day})
    assert "error" in output and "결과" not in output
