import pytest

from _helpers import call


TOOL = "vat_inventory_input_credit"
M = 1_000_000


def asset(kind="재고품", acquired="2023-06-01", **fields):
    return {"구분": kind, "취득일": acquired, **fields}


def calculate(*items, switched="2023-07-01", **fields):
    return call(TOOL, {"switch_date": switched, "items": list(items), **fields})


def test_inventory_input_credit_mixed_assets():
    result = calculate(
        asset(항목="상품", 취득가액=1_100_000, 시가=2 * M),
        asset("기타감가상각자산", "2023-01-01", 항목="기계장치", 시가=55 * M),
        asset("기타감가상각자산", "2022-09-01", 항목="화물자동차", 취득가액=22 * M),
        asset("건물·구축물", "2021-03-01", 항목="건물", 취득가액=110 * M),
        value_added_rate=0.2,
    )
    summary = result["결과"]
    assert summary["재고매입세액_합계"] == 5_694_500
    assert (summary["공제대상_건수"], summary["제외_건수"]) == (2, 2)
    assert "2023-07-25" in summary["공제_귀속시기_안내"]
    assert "승인일" in summary["공제_귀속시기_안내"]
    rows = result["계산"]["자산별"]
    assert [row["재고매입세액"] for row in rows] == [94_500, 0, 0, 5_600_000]
    assert [row["경과과세기간수"] for row in rows] == [None, 1, 2, 3]
    assert [row["공제계수"] for row in rows] == [0.945, 0.945, 0.945, 0.8]
    assert "미확인" in rows[1]["제외사유"]
    assert rows[2]["체감계수"] == 0
    assert "purchase_other_credit" in result["주의"][0]


def test_inventory_input_credit_supply_date_boundary_and_rounding():
    result = calculate(
        asset(acquired="20210630", 취득가액=1_100_000),
        asset(acquired="2021-07-01", 취득가액=1_100_000),
        asset(acquired="2021-07-01", 취득가액=11),
        asset(acquired="2021-07-01", 취득가액=11),
        value_added_rate="20%",
    )
    rows = result["계산"]["자산별"]
    assert rows[0]["취득일"] == "2021-06-30"
    assert [row["재고매입세액"] for row in rows] == [80_000, 94_500, 0, 0]
    assert result["결과"]["재고매입세액_합계"] == 174_500


def test_inventory_input_credit_construction_and_self_produced_assets():
    result = calculate(
        asset("건설중인자산", 매입세액=M),
        asset("건물·구축물", "2022-08-01", 취득방식="자가건설제작", 매입세액=10 * M),
        asset("기타감가상각자산", 취득방식="자가건설제작", 매입세액=M),
    )
    rows = result["계산"]["자산별"]
    assert [row["재고매입세액"] for row in rows] == [945_000, 7_560_000, 472_500]


def test_inventory_input_credit_january_waiver_uses_previous_year_only():
    result = calculate(
        asset("건물·구축물", "2020-11-01", 취득가액=110 * M),
        asset("건설중인자산", "2020-12-01", 매입세액=M),
        switched="2021-01-01", switch_reason="간이포기", value_added_rate="20%",
    )
    rows = result["계산"]["자산별"]
    assert rows[0]["경과과세기간수"] == 1
    assert [row["재고매입세액"] for row in rows] == [7_200_000, 800_000]


def test_inventory_input_credit_april_waiver_and_period_override():
    result = calculate(
        asset("기타감가상각자산", "2023-03-31", 취득가액=22 * M),
        asset("건물·구축물", "2022-03-01", 취득가액=110 * M, 경과과세기간수=1),
        switched="2023-04-01", switch_reason="간이포기",
    )
    rows = result["계산"]["자산별"]
    assert [row["경과과세기간수"] for row in rows] == [1, 1]
    assert [row["재고매입세액"] for row in rows] == [945_000, 8_505_000]
    assert "2023-04-25" in result["결과"]["공제_귀속시기_안내"]


def test_inventory_input_credit_eligibility_exclusions_and_asset_age():
    result = calculate(
        asset(취득가액=1_100_000, 취득가액_확인=False),
        asset(취득가액=1_100_000, 공제대상_매입=False),
        asset(취득가액=1_100_000, 재전환_재고납부미적용=True),
        asset("건물·구축물", "2013-06-30", 취득가액=110 * M, 경과과세기간수=1),
        asset("건물·구축물", "2013-07-01", 취득가액=110 * M, 경과과세기간수=10),
        value_added_rate="20%",
    )
    rows = result["계산"]["자산별"]
    assert result["결과"]["제외_건수"] == 5
    assert result["결과"]["재고매입세액_합계"] == 0
    for row, reason in zip(rows, ("제86조②", "공제 대상 아님", "제86조⑤", "10년 초과", "잔액 없음")):
        assert reason in row["제외사유"]


@pytest.mark.parametrize(("items", "fields", "needed"), [
    ([asset(acquired="2021-06-30", 취득가액=M)], {}, "value_added_rate"),
    ([asset(acquired="2023-07-01", 취득가액=M)], {}, "items[0].취득일"),
    ([asset(취득가액=-1)], {}, "items[0].취득가액"),
    ([asset("건설중인자산", 취득가액=M)], {}, "items[0].매입세액"),
    ([asset(취득가액=M)], {"switched": "2027-07-01"}, "switch_date"),
    ([asset(취득가액=M)], {"switched": "20230230"}, "switch_date"),
    ([asset(취득가액=M)], {"switched": "2023-04-01"}, "switch_date"),
    ([asset(취득가액=M)], {"value_added_rate": "120%"}, "value_added_rate"),
])
def test_inventory_input_credit_rejects_invalid_inputs(items, fields, needed):
    result = calculate(*items, **fields)
    assert result["error"] == "입력 확인 필요 — 계산하지 않음"
    assert result["필요 입력"] == [needed]
    assert "결과" not in result


def test_inventory_input_credit_finder():
    for query in ("간이과세 일반과세 전환", "재고매입세액", "inventory input credit"):
        result = call("find_tool", {"query": query, "n": 1})["결과"]
        assert result["후보"][0]["도구"] == TOOL
