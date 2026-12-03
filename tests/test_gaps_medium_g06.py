import pytest

from _helpers import call


M = 1_000_000


def card(year, gross_pay, **kwargs):
    return call("credit_card_deduction", {"year": year, "gross_pay": gross_pay, **kwargs})


def purchase(amount, category="일반", method="신용카드", **details):
    return {"금액": amount, "수단": method, "구분": category, **details}


def test_family_spending_and_wage_tax_base():
    response = card(2025, 50 * M, items=[
        purchase(1_500_000, "대중교통"),
        purchase(M, "영화관"),
        purchase(700_000, 항목성격="국외사용"),
        purchase(400_000, 항목성격="세금공과금"),
        purchase(10 * M),
        purchase(3 * M, 사용자="직계존속", 항목성격="병원비", 설명="부친 병원비"),
        purchase(4 * M, "전통시장", 사용자="직계존속"),
        purchase(2_500_000, method="직불카드", 사용자="형제자매"),
    ])
    assert response["결과"] == {
        "신용카드등_소득공제금액": 2_575_000,
        "기본공제액": 2_575_000,
        "추가공제액": 0,
        "최저사용금액": 12_500_000,
        "총_공제대상_사용금액": 19_500_000,
    }
    assert response["계산"]["최저사용금액_차감액"] == 1_875_000
    assert [row["금액"] for row in response["계산"]["제외_항목"]] == [700_000, 400_000, 2_500_000]

    persons = call("personal_deduction", {
        "year": 2025,
        "taxpayer": {"sex": "남", "birth_year": 1996, "has_spouse": False, "comprehensive_income": 38 * M},
        "persons": [
            {"name": "부친", "relation": "직계존속", "birth_year": 1953,
             "income_items": [{"kind": "이자", "amount": 7 * M}]},
            {"name": "모친", "relation": "직계존속", "birth_year": 1960, "income_items": []},
            {"name": "동생", "relation": "형제자매", "birth_year": 2005,
             "income_items": [{"kind": "근로_총급여", "amount": 3 * M}]},
        ],
    })
    total_deductions = persons["결과"]["인적공제"] + response["결과"]["신용카드등_소득공제금액"]
    assert total_deductions == 9_575_000
    baseline = call("wage_income_tax", {"year": 2025, "gross_pay": 50 * M})
    tax_base = baseline["결과"]["근로소득금액"] - total_deductions
    wage = call("wage_income_tax", {"year": 2025, "gross_pay": 50 * M, "tax_base": tax_base})
    assert wage["결과"]["과세표준"] == tax_base


def test_2020_period_keys_and_five_rate_threshold():
    rows = [
        (purchase(M, 사용월=2), "신용카드", 150_000),
        (purchase(M, 사용월=3), "신용카드_3월", 300_000),
        (purchase(M, 사용월=4), "신용카드_4_7월", 800_000),
        (purchase(M, method="직불카드", 사용월=3), "직불현금_3월", 600_000),
        (purchase(M, method="직불카드", 사용월=7), "직불현금_4_7월", 800_000),
        (purchase(M, "도서공연", 사용월=3), "문화체육_3월", 600_000),
        (purchase(M, "도서공연", 사용월=7), "문화체육_4_7월", 800_000),
        (purchase(M, "전통시장", 사용월=3), "전통시장_3_7월", 800_000),
        (purchase(M, "대중교통", 사용월=7), "대중교통_3_7월", 800_000),
        (purchase(M, "전통시장", 사용월=8), "전통시장", 400_000),
    ]
    summary = card(2020, 24 * M, summary={key: M for _, key, _ in rows})
    ledger = card(2020, 24 * M, items=[item for item, _, _ in rows])
    assert ledger["계산"] == summary["계산"]
    assert all(ledger["계산"]["구분별_산출공제액"][key] == amount for _, key, amount in rows)
    assert ledger["계산"]["최저사용금액_차감액"] == 2_850_000
    assert ledger["결과"]["신용카드등_소득공제금액"] == 3_200_000


def test_2022_transit_and_two_growth_components():
    response = card(2022, 20 * M, prior_year_total=10 * M, prior_year_market=2 * M, items=[
        purchase(4 * M, "대중교통", 사용월=6),
        purchase(4 * M, "대중교통", 사용월=7),
        purchase(4 * M, "전통시장"),
    ])
    calc = response["계산"]
    assert calc["구분별_산출공제액"]["대중교통"] == 1_600_000
    assert calc["구분별_산출공제액"]["대중교통_하반기"] == 3_200_000
    assert calc["최저사용금액_차감액"] == 2 * M
    assert calc["소비증가분_공제액"] == 680_000
    assert response["결과"]["추가공제액"] == 2_080_000


def test_2023_five_rate_threshold_and_cinema_start():
    response = card(2023, 24 * M, items=[
        purchase(M), purchase(M, "도서공연", 사용월=3),
        purchase(M, "영화관", 사용월=6), purchase(M, "영화관", 사용월=7),
        purchase(M, "전통시장", 사용월=3), purchase(M, "전통시장", 사용월=4),
        purchase(4 * M, "대중교통"),
    ])
    calc = response["계산"]
    assert calc["구분별_산출공제액"] == {
        "신용카드": 300_000, "직불현금": 0, "문화체육": 300_000,
        "문화체육_4_12월": 400_000, "전통시장": 400_000,
        "전통시장_4_12월": 500_000, "대중교통": 3_200_000,
    }
    assert calc["최저사용금액_차감액"] == 1_900_000
    assert response["결과"]["신용카드등_소득공제금액"] == 3_200_000


def test_2024_growth_cap_and_combined_special_limit():
    response = card(2024, 60 * M, summary={"신용카드": 25 * M, "전통시장": 20 * M}, prior_year_total=20 * M)
    assert response["계산"]["소비증가분_공제액"] == 2_400_000
    assert response["계산"]["추가한도"] == 4 * M
    assert response["결과"]["추가공제액"] == 4 * M
    assert response["결과"]["신용카드등_소득공제금액"] == 7 * M


def test_2025_sports_facility_application_date():
    response = card(2025, 60 * M, items=[
        purchase(M, "체육시설", 사용월=6), purchase(M, "체육시설", 사용월=7),
        purchase(M, "체육시설", 항목성격="체육강습입회비"),
    ])
    assert response["계산"]["구분별_산출공제액"]["신용카드"] == 150_000
    assert response["계산"]["구분별_산출공제액"]["문화체육"] == 300_000
    assert response["결과"]["총_공제대상_사용금액"] == 2 * M


@pytest.mark.parametrize("year,category", [
    (2018, "도서공연"), (2019, "박물관미술관"), (2020, "일반"), (2022, "대중교통"),
    (2023, "전통시장"), (2023, "도서공연"), (2023, "박물관미술관"), (2023, "신문"),
    (2023, "영화관"), (2025, "체육시설"),
])
def test_month_required_for_eligible_spending(year, category):
    error = card(year, 50 * M, items=[purchase(M, category)])
    assert error["error"] == "입력 확인 필요 — 계산하지 않음"
    assert error["필요 입력"] == ["해당 항목의 사용월 (1~12)"]


@pytest.mark.parametrize("year,gross,children,limit", [
    (2016, 10 * M, 0, 2 * M), (2017, 120 * M, 0, 3 * M),
    (2017, 120 * M + 1, 0, 2 * M), (2020, 50 * M, 0, 3_300_000),
    (2020, 90 * M, 0, 2_800_000), (2020, 130 * M, 0, 2_300_000),
    (2023, 10 * M, 0, 3 * M), (2025, 70 * M, 2, 3 * M),
    (2026, 70 * M, 1, 3_500_000), (2026, 70 * M, 2, 4 * M),
    (2026, 70 * M + 1, 1, 2_750_000), (2026, 70 * M + 1, 3, 3 * M),
])
def test_basic_limits_and_child_application_year(year, gross, children, limit):
    response = card(year, gross, summary={"신용카드": 70 * M}, eligible_children=children)
    assert response["계산"]["기본한도"] == limit
    assert response["결과"]["기본공제액"] == limit
    if year == 2025:
        assert any("2026년" in note for note in response["주의"])


def test_used_car_eligibility_and_salary_boundary():
    used = purchase(15 * M, method="직불카드", 항목성격="중고차")
    assert card(2016, 10 * M, items=[used])["결과"]["총_공제대상_사용금액"] == 0
    assert card(2017, 10 * M, items=[used])["계산"]["구분별_산출공제액"]["직불현금"] == 450_000
    arts = purchase(M, "영화관")
    assert card(2025, 70 * M, items=[arts])["계산"]["구분별_산출공제액"]["문화체육"] == 300_000
    assert card(2025, 70 * M + 1, items=[arts])["계산"]["구분별_산출공제액"]["신용카드"] == 150_000


@pytest.mark.parametrize("year,gross,summary", [
    (2025, 70 * M, {"기타": M}), (2025, 70 * M, {"전통시장_4_12월": 0}),
    (2025, 70 * M, {"신용카드_3월": M}), (2025, 70 * M + 1, {"문화체육": M}),
    (2025, 50 * M, {"신용카드": 1.5}),
])
def test_invalid_summary(year, gross, summary):
    assert card(year, gross, summary=summary)["error"] == "입력 확인 필요 — 계산하지 않음"


@pytest.mark.parametrize("year", [2016, 2017])
@pytest.mark.parametrize("amount", [0, M])
def test_summary_rejects_culture_key_before_2018(year, amount):
    response = card(year, 50 * M, summary={"문화체육": amount})
    assert response["error"] == "입력 확인 필요 — 계산하지 않음"
    assert response["문제"] == [f"{year}년 summary에서 사용할 수 없는 키입니다. 문화체육"]


@pytest.mark.parametrize("kwargs", [
    {}, {"items": [], "summary": {}}, {"items": [purchase(True)]},
    {"items": [purchase(M, 사용월=13, 항목성격="국외사용")]},
    {"items": [purchase(M, 사용자_소득초과="false")]},
])
def test_invalid_input(kwargs):
    assert card(2025, 50 * M, **kwargs)["error"] == "입력 확인 필요 — 계산하지 않음"


def test_threshold_and_growth_at_105_percent():
    assert card(2024, 40 * M, summary={"신용카드": 10 * M}, prior_year_total=0)[
        "결과"]["신용카드등_소득공제금액"] == 0
    response = card(2021, 40 * M, summary={"신용카드": 10_500_000}, prior_year_total=10 * M)
    assert response["계산"]["소비증가분_공제액"] == 0
    assert response["결과"]["신용카드등_소득공제금액"] == 75_000


@pytest.mark.parametrize("query", ["신용카드 소득공제", "체크카드 공제", "credit card deduction"])
def test_find_card_tool(query):
    result = call("find_tool", {"query": query})["결과"]
    assert "없는 계산" not in result
    assert result["후보"][0]["도구"] == "credit_card_deduction"


def test_2023_sports_facility_before_introduction_needs_no_month():
    response = card(2023, 50 * M, items=[purchase(M, "체육시설")])
    assert response["계산"]["구분별_산출공제액"]["신용카드"] == 150_000


def test_2022_threshold_reaches_second_half_transit():
    response = card(2022, 20 * M, summary={"대중교통": 2 * M, "대중교통_하반기": 4 * M},
                    prior_year_total=6 * M, prior_year_market=0)
    assert response["계산"]["최저사용금액_차감액"] == 3_200_000
    assert response["결과"]["신용카드등_소득공제금액"] == 800_000
