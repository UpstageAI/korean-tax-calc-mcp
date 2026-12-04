import asyncio

import pytest

from korean_tax_calc_mcp import server


def test_booked_rent_with_prepaid_rent_and_financial_income():
    result = server.commercial_rental_income(2024, [{
        "보증금": 300_000_000, "임대일수": 366,
        "건설비": 200_000_000, "임대면적": 50, "건축물_연면적": 100,
        "선세금": 24_000_000, "계약시작일": "20240315", "계약종료일": "2026.03.14",
    }], financial_income=1_000_000)
    assert result["결과"] == {
        "총수입금액_합계": 16_000_000, "월임대료_합계": 0,
        "선세금_귀속액_합계": 10_000_000, "간주임대료": 6_000_000, "적용_정기예금이자율": 0.035,
    }
    assert result["계산"]["연_일수"] == 366
    assert result["계산"]["계약별"][0]["선세금_총월수"] == 24


def test_estimated_rent_ignores_construction_and_financial_income():
    result = server.commercial_rental_income(
        2025, [{"보증금": 200_000_000, "건설비": 150_000_000}],
        financial_income=2_000_000, estimated=True,
    )
    assert result["결과"]["간주임대료"] == 6_200_000
    assert result["계산"]["건설비상당액_적수_합계"] == result["계산"]["차감_금융수익"] == 0


@pytest.mark.parametrize("estimated", [False, True])
def test_sublease_deducts_paid_deposit_by_ratio(estimated):
    result = server.commercial_rental_income(2025, [{
        "전대여부": True, "지급보증금": 100_000_000, "전대면적비율": "60%",
        "보증금": 100_000_000, "건설비": 200_000_000,
    }], estimated=estimated)
    assert result["계산"]["보증금_적수_합계"] == 40_000_000 * 365
    assert result["결과"]["간주임대료"] == 1_240_000


@pytest.mark.parametrize("start,end,year,months,current,allocated", [
    ("2024-03-15", "2026-03-14", 2025, 24, 12, 12),
    ("2024-03-15", "2026-03-31", 2026, 25, 3, 2),
    ("2024-03-01", "2024-03-20", 2024, 1, 1, 24),
    ("2024-12-30", "2025-01-12", 2025, 1, 0, 0),
])
def test_prepaid_month_boundaries(start, end, year, months, current, allocated):
    result = server.commercial_rental_income(year, [{
        "선세금": 24, "계약시작일": start, "계약종료일": end, "임대료_당기": 10,
    }])
    lease = result["계산"]["계약별"][0]
    assert (lease["선세금_총월수"], lease["선세금_당기월수"], lease["선세금_당기귀속"]) == (
        months, current, allocated,
    )
    assert result["결과"]["총수입금액_합계"] == 10 + allocated


def test_deposit_changes_clip_to_year_and_cost_only_applies_on_deposit_days():
    result = server.commercial_rental_income(2024, [{
        "건설비": 100,
        "보증금변동": [
            {"시작일": "2024-12-30", "종료일": "2025-01-02", "보증금": 1_000},
            {"시작일": "2023-12-29", "종료일": "2024-01-03", "보증금": 2_000},
            {"시작일": "2024-01-04", "종료일": "2024-01-31", "보증금": 0},
        ],
    }], rate="10%")
    assert result["계산"]["보증금_적수_합계"] == 8_000
    assert result["계산"]["건설비상당액_적수_합계"] == 500
    assert result["결과"]["간주임대료"] == 2


def test_direct_products_and_site_level_offset():
    result = server.commercial_rental_income(2025, [
        {"보증금": 999, "보증금_적수": 365_000, "건설비": 1, "건설비상당액_적수": 730_000},
        {"보증금_적수": 1_095_000},
    ], financial_income=10)
    assert result["계산"]["차감후_보증금_적수"] == 730_000
    assert result["결과"]["간주임대료"] == 52
    assert any("사업장 단위로 통산" in note for note in result["주의"])


@pytest.mark.parametrize("lease,financial", [
    ({"보증금": 100, "건설비": 200}, 0),
    ({"보증금": 1_000}, 31),
    ({"전대여부": True, "보증금": 100, "지급보증금": 200}, 0),
])
def test_deemed_rent_has_zero_floor(lease, financial):
    assert server.commercial_rental_income(2025, [lease], financial)["결과"]["간주임대료"] == 0


def test_fractional_construction_cost_is_retained_until_final_floor():
    result = server.commercial_rental_income(2025, [{
        "보증금": 51, "건설비": 4, "임대면적": 1, "임대가능면적": 3,
    }], rate="2%")
    assert result["계산"]["건설비상당액_적수_합계"] == pytest.approx(4 * 365 / 3)
    assert result["결과"]["간주임대료"] == 0


@pytest.mark.parametrize("year,rate", [
    (2016, .018), (2017, .016), (2018, .018), (2019, .021), (2020, .018),
    (2021, .012), (2022, .012), (2023, .029), (2024, .035), (2025, .031), (2026, .031),
])
def test_year_rate_applies_to_income_before_amendment_date(year, rate):
    result = server.commercial_rental_income(year, [{
        "보증금": 366_000, "계약시작일": f"{year}-01-01", "계약종료일": f"{year}-01-01",
    }])
    assert result["결과"]["적용_정기예금이자율"] == rate
    assert result["계산"]["보증금_적수_합계"] == 366_000


def test_commercial_and_vat_treat_same_construction_cost_differently():
    deposit = 300_000_000
    income = server.commercial_rental_income(2024, [{"보증금": deposit, "건설비": 183_000_000, "임대일수": 182}])
    vat = server.vat_deemed_rent(deposit=deposit, days=182, period="2024-1")
    assert income["결과"]["간주임대료"] == 2_036_311
    assert vat["결과"]["간주임대료"] == 5_221_311


@pytest.mark.parametrize("query,tool,args,expected", [
    ("비주택 임대소득", "commercial_rental_income",
     {"year": 2024, "leases": [{"보증금": 300_000_000, "건설비": 183_000_000, "임대일수": 182}]}, 2_036_311),
    ("부가세 상가 보증금 간주임대료", "vat_deemed_rent",
     {"deposit": 300_000_000, "days": 182, "period": "2024-1"}, 5_221_311),
])
def test_find_and_call_registered_rental_tools(call, query, tool, args, expected):
    names = [item.name for item in asyncio.run(server.mcp.list_tools())]
    assert names.count(tool) == 1
    candidate = call("find_tool", {"query": query})["결과"]["후보"][0]["도구"]
    assert candidate == tool
    response = call(candidate, args)
    assert response["결과"]["간주임대료"] == expected
    assert server.call_record(response["호출_id"])["tool"] == candidate


@pytest.mark.parametrize("lease", [
    {"선세금": 1},
    {"계약시작일": "2025-03-03", "계약종료일": "2025-03-02"},
    {"계약시작일": "20250230", "계약종료일": "2025-03-02"},
    {"계약시작일": "2025-02-30", "계약종료일": "2025-03-02"},
    {"보증금": -1},
    {"임대일수": 366},
    {"보증금_적수": 365_000, "임대일수": 0},
    {"임대면적": 10, "건축물_연면적": 0},
    {"보증금변동": [
        {"시작일": "20250101", "종료일": "20250110", "보증금": 1},
        {"시작일": "20250110", "종료일": "20250111", "보증금": 2},
    ]},
    {"보증금변동": [{"시작일": "20250101", "종료일": "20250110", "보증금": -1}]},
])
def test_conflicting_or_invalid_inputs_stop_calculation(lease):
    result = server.commercial_rental_income(2025, [lease])
    assert result["error"] == "입력 확인 필요 — 계산하지 않음"
    assert result["문제"] and result["필요 입력"]


def test_tool_search_and_input_bounds(call):
    result = server.find_tool("상가 간주임대료")
    name = result["결과"]["후보"][0]["도구"]
    assert name == "commercial_rental_income"
    lease = {"계약시작일": "2024-12-31", "계약종료일": "2025-01-15",
             "보증금": 3_660_000, "선세금": 1_000_000}
    income = call(name, {"year": 2024, "leases": [lease]})["결과"]
    assert income["간주임대료"] == 350
    assert income["총수입금액_합계"] == 1_000_350
    for result in [
        server.commercial_rental_income(2027, [{}]),
        server.commercial_rental_income(2025, []),
        server.commercial_rental_income(2025, [{}], rate="101%"),
    ]:
        assert result["문제"] and result["필요 입력"]


@pytest.mark.parametrize("query,tool", [
    ("부가가치세 상가 간주임대료", "vat_deemed_rent"),
    ("상가 간주임대료 부가세", "vat_deemed_rent"),
    ("법인세 상가 보증금 간주임대료", "corporate_deemed_rent_income"),
])
def test_commercial_deemed_rent_search_with_explicit_tax(query, tool):
    assert server.find_tool(query)["결과"]["후보"][0]["도구"] == tool


@pytest.mark.parametrize("year,rate,commercial_amount,housing_amount", [
    (2021, .012, 3_800_000, 0),
    (2024, .035, 13_000_000, 1_100_000),
])
def test_housing_and_commercial_share_the_same_income_tax_rate(year, rate, commercial_amount, housing_amount):
    houses = [{"기준시가": 300_000_000, "면적": 60, "보증금": balance}
              for balance in (200_000_000, 100_000_000, 100_000_000)]
    housing = server.housing_deemed_rent_income(year, houses, financial_income=1_000_000)
    commercial = server.commercial_rental_income(year, [{"보증금": 400_000_000}], financial_income=1_000_000)
    assert housing["결과"]["정기예금이자율"] == commercial["결과"]["적용_정기예금이자율"] == rate
    assert housing["결과"]["총수입금액_산입액"] == housing_amount
    assert commercial["결과"]["간주임대료"] == commercial_amount


@pytest.mark.parametrize("year,days,prepaid,deemed", [
    (2023, 0, 0, 0),
    (2024, 1, 1_000_000, 350),
    (2025, 15, 0, 4_662),
    (2026, 0, 0, 0),
])
def test_deposit_days_and_prepaid_months_across_year_end(year, days, prepaid, deemed):
    lease = {"계약시작일": "2024-12-31", "계약종료일": "2025-01-15",
             "보증금": 3_660_000, "선세금": 1_000_000}
    result = server.commercial_rental_income(year, [lease])
    assert result["계산"]["보증금_적수_합계"] == days * lease["보증금"]
    assert result["결과"]["선세금_귀속액_합계"] == prepaid
    assert result["결과"]["간주임대료"] == deemed
    assert result["결과"]["총수입금액_합계"] == prepaid + deemed


def test_zero_deposit_days_preserves_prepaid_rent():
    lease = {"계약시작일": "2024-12-31", "계약종료일": "2025-01-15",
             "임대일수": 0, "보증금": 3_660_000, "선세금": 1_000_000}
    result = server.commercial_rental_income(2024, [lease])["결과"]
    assert result["간주임대료"] == 0
    assert result["선세금_귀속액_합계"] == result["총수입금액_합계"] == 1_000_000
