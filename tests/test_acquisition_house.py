import pytest

from korean_tax_calc_mcp.server import find_tool
from tests._helpers import call


def calculate(**overrides):
    inputs = {
        "acquisition_date": "2026-11-03",
        "acquisition_price": 500_000_000,
        "adjusted_area": False,
        "house_count": 1,
        "over_85sqm": False,
        **overrides,
    }
    return call("calc_acquisition_house", inputs)["결과"]


@pytest.mark.parametrize(("price", "expected_tax", "expected_education"), [
    # 지방세법 제11조제1항제8호 및 제151조제1항제1호. 지방교육세는 표준 취득세의 10%.
    (500_000_000, 5_000_000, 500_000),    # 5억 × 1%
    (600_000_000, 6_000_000, 600_000),    # 6억 × 1%
    (700_000_000, 11_690_000, 1_169_000),  # (7억 × 2 / 3억 - 3) / 100 → 0.0167
    (750_000_000, 15_000_000, 1_500_000),  # 7.5억 × 2%
    (900_000_000, 27_000_000, 2_700_000),  # 9억 × 3% (구간 산식)
    (1_000_000_000, 30_000_000, 3_000_000),  # 10억 × 3%
])
def test_standard_rates(price, expected_tax, expected_education):
    result = calculate(acquisition_price=price)
    assert result["취득세"] == expected_tax
    assert result["지방교육세"] == expected_education
    assert result["농어촌특별세"] == 0
    assert result["납부_합계"] == expected_tax + expected_education
    # 지방세법 제20조, 지방세기본법 제24조. 60일째인 1월 2일은 토요일.
    assert result["60일_기준일"] == "2027-01-02"
    assert result["신고기한"] == "2027-01-04"


def test_adjusted_two_homes():
    result = calculate(adjusted_area=True, house_count=2, surcharge_exception=False, over_85sqm=True)
    # 지방세법 제13조의2제1항제2호: 5억 × (4% + 2% × 2) = 4천만원.
    # 제151조제1항제1호나목: 5억 × (4% - 2%) × 20% = 200만원.
    # 농어촌특별세법 제5조제1항제6호: 5억 × (2% + 2% × 2) × 10% = 300만원.
    assert (result["취득세"], result["지방교육세"], result["농어촌특별세"]) == (40_000_000, 2_000_000, 3_000_000)
    pending = calculate(adjusted_area=True, house_count=2)
    assert pending["상태"] == "판정 필요"
    assert pending["조건부_계산"]["취득세"] == 40_000_000
    assert pending["다른_조건의_계산"]["중과를 적용하지 않는 경우"]["취득세"] == 5_000_000


def test_relief():
    # 지방세특례제한법 제36조의3제1항제2호: 500만원 - 200만원 = 300만원.
    result = calculate(first_home_eligible=True, first_home_special=False)
    assert (result["취득세"], result["취득세_감면액"], result["지방교육세"]) == (3_000_000, 2_000_000, 300_000)
    # 같은 법 제36조의5 및 제180조: 500만원 한도, 생애최초와 중복 적용하지 않음.
    result = calculate(first_home_eligible=True, childbirth_eligible=True)
    assert (result["취득세"], result["취득세_감면액"], result["납부_합계"]) == (0, 5_000_000, 0)


def test_rural_tax():
    # 농어촌특별세법 제5조제1항제6호: 5억 × 2% × 10% = 100만원.
    result = calculate(over_85sqm=True)
    assert result["농어촌특별세"] == 1_000_000
    assert result["납부_합계"] == 6_500_000


@pytest.mark.parametrize("kind", ["법인", "상속", "증여", "원시취득"])
def test_unsupported(kind):
    assert calculate(acquisition_type=kind)["상태"] == "지원하지 않음"
    # 주택 매매 도구가 받지 않는 취득은 일반 취득세 도구로 안내한다
    assert find_tool(query=f"{kind} 주택 취득세")["결과"]["후보"][0]["도구"] == "acquisition_tax"


def test_find_tool_and_registration():
    assert find_tool(query="아파트 매매 취득세")["결과"]["후보"][0]["도구"] == "calc_acquisition_house"
    assert find_tool(query="취득세")["결과"]["후보"][0]["도구"] == "acquisition_tax"
    assert calculate(registration_date="2026-11-18")["신고기한"] == "2026-11-18"


def test_first_supported_acquisition_date():
    before = calculate(acquisition_date="2019-12-31")
    assert before["상태"] == "지원하지 않음"
    assert "납부_합계" not in before
    assert calculate(acquisition_date="2024-12-31")["납부_합계"] == 5_500_000
    assert calculate(acquisition_date="2024-12-31", first_home_eligible=True)["상태"] == "지원하지 않음"
    for day in ("2025-01-01", "2026-01-01"):
        assert calculate(acquisition_date=day)["납부_합계"] == 5_500_000
