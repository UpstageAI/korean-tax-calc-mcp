"""주택분 종부세 법정 구간, 공제 순서, 고지자료의 경계를 손계산과 대조한다."""
import pytest

from korean_tax_calc_mcp.engine.calc_housing_holding import housing_holding_tax


def home(price, *, year=2026, name="가", **fields):
    return {"year": year, "home_id": name, "official_price": price, **fields}


def statement(*, year=2026, **fields):
    return {"year": year, "source": "주택분 계산명세서", **fields}


def on_base(base, *, count=2, single=False, year=2026, **fields):
    return housing_holding_tax(
        year, house_count=count, one_household_one_home=single,
        assessment=statement(year=year, tax_base=base, **fields),
    )


def test_housing_credit_and_cap_breakdown():
    # (27억 - 12억) × 60% = 9억. 360만 + (9억 - 6억) × 1% = 660만.
    # 재산세 180만 × 48만 / 144만 = 60만. 산출세액 600만에 40% + 50%, 한도 80%.
    # 120만에서 명세서로 확인한 차감액 20만을 빼면 100만. 이 금액의 농특세는 20만.
    out = housing_holding_tax(
        2026, homes=[home(2_700_000_000, acquisition_date="2011-06-01", assessed_property_tax=1_800_000)],
        one_household_one_home=True, birth_date="1956-06-01",
        assessment=statement(overlap_standard_tax=480_000, total_standard_tax=1_440_000, cap_deduction=200_000),
    )
    assert out["상태"] == "산출내역"
    result = out["결과"]
    assert result["기본공제"] == 1_200_000_000
    assert result["과세표준"] == 900_000_000
    assert [row["세액"] for row in result["세율구간"]] == [1_500_000, 2_100_000, 3_000_000]
    assert result["재산세 공제 전 종합부동산세액"] == 6_600_000
    assert result["재산세 안분 입력"]["주택분 부과 본세"] == 1_800_000
    assert result["공제할 재산세액"] == 600_000
    assert result["산출세액"] == 6_000_000
    assert result["고령자공제액_합산한도전"] == 2_400_000
    assert result["장기보유공제액_합산한도전"] == 3_000_000
    assert result["적용공제율_pct"] == result["합산한도_pct"] == 80
    assert result["1세대 1주택 세액공제"] == 4_800_000
    assert result["세부담상한 전 종합부동산세액"] == 1_200_000
    assert result["확인된 상한 차감액"] == 200_000
    assert result["상한 차감 후 주택분 종합부동산세액"] == result["농어촌특별세 과세표준"] == 1_000_000
    assert result["농어촌특별세 산출세액"] == 200_000
    assert "고지세액" not in result

    direct = housing_holding_tax(
        2026, house_count=1, one_household_one_home=True, age=70, holding_years=15,
        assessment=statement(tax_base=900_000_000, property_tax_credit=600_000, cap_deduction=200_000),
    )["결과"]
    assert direct["입력경로"] == "명세서 과세표준"
    for key in ("산출세액", "1세대 1주택 세액공제", "세부담상한 전 종합부동산세액", "농어촌특별세 산출세액"):
        assert direct[key] == result[key]


@pytest.mark.parametrize(("year", "law", "decree", "rural"), [
    (2023, "제19342호", "제33266호", "제19196호"),
    (2024, "제19342호", "제34488호", "제19929호"),
    (2025, "제20779호", "제35352호", "제20615호"),
    (2026, "제21224호", "제36132호", "제21611호"),
])
def test_year_uses_june_first_editions(year, law, decree, rural):
    out = housing_holding_tax(year, homes=[home(1_400_000_000, year=year)], one_household_one_home=False)
    # 일반 개인은 (14억 - 9억) × 60% = 3억. 첫 구간 0.5%.
    assert out["결과"]["과세표준"] == 300_000_000
    assert out["결과"]["재산세 공제 전 종합부동산세액"] == 1_500_000
    basis = out["근거"]
    assert basis["as_of"] == f"{year}-06-01"
    assert basis["적용례"]
    for name, number in (("종합부동산세법", law), ("종합부동산세법 시행령", decree), ("농어촌특별세법", rural)):
        edition = basis["연도별 시행본"][name]
        assert edition["공포번호"].endswith(number)
        assert edition["시행일"] <= basis["as_of"]
        assert edition["원문"].startswith("https://www.law.go.kr/")
    assert "제4조의3제1항" in basis["재산세 공제"]


@pytest.mark.parametrize(("single", "deduction"), [(False, 900_000_000), (True, 1_200_000_000)])
@pytest.mark.parametrize(("extra", "base", "gross"), [(-1, 0, 0), (0, 0, 0), (1, 0, 0), (2, 1, 0), (1_000, 600, 3)])
def test_deduction_and_subwon_boundaries(single, deduction, extra, base, gross):
    # 공제 경계 ±1원. 공제 후 2원 × 60% = 1.2원, 과세표준은 1원.
    result = housing_holding_tax(2026, homes=[home(deduction + extra)], one_household_one_home=single)["결과"]
    assert result["과세표준"] == base
    assert result["재산세 공제 전 종합부동산세액"] == gross
    if not gross:
        assert result["농어촌특별세 산출세액"] == 0
        assert result["확인된 상한 차감액"] is None


@pytest.mark.parametrize(("upper", "two_tax", "three_tax", "rate_below", "two_above", "three_above"), [
    # 법 제9조제1항 각 구간의 상한 누적세액. 다음 구간 1,000원에 천분율만큼 추가된다.
    (300_000_000, 1_500_000, 1_500_000, (5, 5), 7, 7),
    (600_000_000, 3_600_000, 3_600_000, (7, 7), 10, 10),
    (1_200_000_000, 9_600_000, 9_600_000, (10, 10), 13, 20),
    (2_500_000_000, 26_500_000, 35_600_000, (13, 20), 15, 30),
    (5_000_000_000, 64_000_000, 110_600_000, (15, 30), 20, 40),
    (9_400_000_000, 152_000_000, 286_600_000, (20, 40), 27, 50),
])
def test_bracket_endpoints(upper, two_tax, three_tax, rate_below, two_above, three_above):
    for count, amount, below, above in ((2, two_tax, rate_below[0], two_above), (3, three_tax, rate_below[1], three_above)):
        for extra, expected, rate in ((-1, amount - 1, below), (0, amount, below), (1, amount, above), (1_000, amount + above, above)):
            result = on_base(upper + extra, count=count)["결과"]
            assert result["재산세 공제 전 종합부동산세액"] == expected
            assert result["세율구간"][-1]["세율_천분율"] == rate


@pytest.mark.parametrize(("birth", "acquired", "age_rate", "long_rate"), [
    ("1966-06-02", "2021-06-02", 0, 0),
    ("1966-06-01", "2021-06-01", 20, 20),
    ("1961-06-02", "2016-06-02", 20, 20),
    ("1961-06-01", "2016-06-01", 30, 40),
    ("1956-06-02", "2011-06-02", 30, 40),
    ("1956-06-01", "2011-06-01", 40, 50),
])
def test_credit_anniversaries(birth, acquired, age_rate, long_rate):
    result = housing_holding_tax(
        2026, homes=[home(1_700_000_000, acquisition_date=acquired)], one_household_one_home=True,
        birth_date=birth, assessment=statement(property_tax_credit=500_000, cap_deduction=0),
    )["결과"]
    # 과표 3억 × 0.5% - 재산세 50만 = 100만. 공제율 1%당 1만원.
    assert result["고령자공제율_pct"] == age_rate
    assert result["장기보유공제율_pct"] == long_rate
    assert result["1세대 1주택 세액공제"] == min(80, age_rate + long_rate) * 10_000


def test_housing_incomplete_assessment():
    # 부과 본세는 공제할 재산세액과 다른 금액이다. 부분 입력으로는 안분할 수 없다.
    pending = on_base(300_000_000, assessed_property_tax=800_000, overlap_standard_tax=400_000)
    assert pending["상태"] == "자료 필요" and "총표준세율" in pending["필요자료"][0]
    assert "산출세액" not in pending["결과"]
    assert "농어촌특별세 산출세액" not in pending["결과"]
    single = on_base(300_000_000, count=1, single=True, property_tax_credit=0)
    assert single["결과"]["산출세액"] == 1_500_000
    assert "세부담상한 전 종합부동산세액" not in single["결과"]
    assert "만 나이" in single["필요자료"][0]
    pending_cap = on_base(300_000_000, property_tax_credit=0)
    assert pending_cap["결과"]["세부담상한 전 종합부동산세액"] == 1_500_000
    assert "농어촌특별세 산출세액" not in pending_cap["결과"]
    assert "차감액" in pending_cap["필요자료"][0] and pending_cap["인계"]
    confirmed = on_base(300_000_000, property_tax_credit=0, cap_deduction=0)
    assert confirmed["결과"]["농어촌특별세 산출세액"] == 300_000


def test_aggregate_taxpayer_shares_and_property_tax():
    # 귀속 가격 8억 × 1/2 + 10억 = 14억. 본세 합계 90만에서 1/3인 30만만 공제.
    result = housing_holding_tax(
        2026, homes=[home(800_000_000, ownership_share="1/2", assessed_property_tax=300_000),
                     {"year": 2026, "home_id": "나", "attributed_price": 1_000_000_000, "assessed_property_tax": 600_000}],
        assessment=statement(overlap_standard_tax=400_000, total_standard_tax=1_200_000, cap_deduction=0),
    )["결과"]
    assert result["귀속 공시가격 합계_원미만버림"] == 1_400_000_000
    assert result["기본공제"] == 900_000_000
    assert result["공제할 재산세액"] == 300_000
    assert result["농어촌특별세 산출세액"] == 240_000


@pytest.mark.parametrize(("year", "options", "needed"), [
    (2008, {"request": "세부담상한"}, "2008년"),
    (2022, {}, "2022년"),
    (2027, {}, "2027년"),
    (2026, {"scope": "토지분 종합합산"}, "토지분"),
    (2026, {"scope": "토지분 별도합산"}, "토지분"),
    (2026, {"scope": "법인 주택분"}, "법인"),
    (2026, {"scope": "공동명의 특례"}, "공동명의"),
    (2026, {"homes": [home(900_000_000), home(500_000_000, name="나", kind="합산배제")]}, "합산배제"),
    (2026, {"request": "고지세액"}, "고지서"),
    (2026, {"request": "세부담상한"}, "직전 연도"),
])
def test_unsupported_scope_stops_before_calculation(year, options, needed):
    out = housing_holding_tax(year, **options)
    assert out["상태"] == "지원 밖"
    assert any(needed in item for item in out["확인할 항목"])
    assert out["인계"] and "결과" not in out
    if year in (2008, 2022, 2027):
        assert "근거" not in out
    elif options.get("request"):
        assert out["근거"]["as_of"] == "2026-06-01"
        assert "제10조" in out["근거"]["세부담상한"]
        assert "제16조" in out["근거"]["고지"]


def test_verified_zero_credit_and_full_cap_deduction():
    # 과표 1억 × 0.5% = 50만. 공제 0원, 확인된 차감액 50만원이면 농특세 과표도 0원.
    result = on_base(100_000_000, property_tax_credit=0, cap_deduction=500_000)["결과"]
    assert result["세부담상한 전 종합부동산세액"] == result["확인된 상한 차감액"] == 500_000
    assert result["상한 차감 후 주택분 종합부동산세액"] == result["농어촌특별세 산출세액"] == 0


def test_unknown_eligibility_stops_before_deduction():
    out = housing_holding_tax(2026, homes=[home(1_400_000_000)])
    assert out["상태"] == "자료 필요" and "1세대 1주택" in out["필요자료"][0]
    assert "과세표준" not in out["결과"]


@pytest.mark.parametrize("options", [
    {"as_of": "2026-05-31"},
    {"homes": [home(900_000_000, year=2025)]},
    {"homes": [home(900_000_000), home(900_000_000)]},
    {"homes": [home(900_000_000, acquisition_date="2026-06-02")]},
    {"homes": [home(900_000_000, attributed_price=450_000_000)]},
    {"homes": [{"year": 2026, "home_id": "가", "attributed_price": 450_000_000, "ownership_share": "1/2"}]},
    {"homes": [home(900_000_000, ownership_share="3/2")]},
    {"homes": [home(900_000_000, ownership_share="0/0")]},
    {"homes": [home(900_000_000, ownership_share="1e99")]},
    {"homes": [home(-1)]},
    {"homes": [home(True)]},
    {"homes": [home(1_700_000_000)], "house_count": 2},
    {"house_count": 3},
    {"assessment": statement(year=2025, tax_base=100_000)},
    {"homes": [home(1_700_000_000)], "assessment": statement(tax_base=1)},
    {"assessment": statement(tax_base=300_000_000, property_tax_credit=0, assessed_property_tax=0)},
    {"assessment": statement(tax_base=300_000_000, assessed_property_tax=0, total_standard_tax=0)},
    {"assessment": statement(tax_base=300_000_000, assessed_property_tax=1, overlap_standard_tax=2, total_standard_tax=1)},
    {"homes": [home(1_700_000_000, assessed_property_tax=100_000)], "assessment": statement(assessed_property_tax=200_000)},
    {"assessment": statement(tax_base=300_000_000, property_tax_credit=1_500_001)},
    {"homes": [home(1_700_000_000)], "assessment": statement(property_tax_credit=0, cap_deduction=1_500_001),
     "age": 59, "holding_years": 4},
    {"homes": [home(1_700_000_000, acquisition_date="2011-06-01")], "assessment": statement(property_tax_credit=0),
     "holding_years": 14},
])
def test_rejects_mixed_or_inconsistent_inputs(options):
    with pytest.raises(ValueError):
        housing_holding_tax(2026, **{"house_count": 1, "one_household_one_home": True, **options})
