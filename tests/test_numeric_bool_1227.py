import json
from pathlib import Path

import pytest


DATA = Path(__file__).parent / "data"
SCREEN_SAMPLE = json.loads((DATA / "tool_contract_calls.json").read_text(encoding="utf-8"))["tp_comparable_screen"]
SCREENS = {
    "independence_pct": 25, "size_min": 5_000_000, "size_max": 1_000_000_000,
    "rnd_max": 0.03, "adv_max": 0.05, "wc_band": 0.15, "segment_min": 0.75,
    "outlier_k": 1.5, "sample_min": 8, "spread_ratio": 2, "op_tolerance": 0.005,
    "loss_years": 2, "related_max": 0.25, "related_purchase_max": 0.25, "related_total_max": 0.25,
}


@pytest.fixture
def screen_args(monkeypatch):
    monkeypatch.setenv("KTCM_WORK_DIR", str(DATA.resolve()))
    return {k: v for k, v in SCREEN_SAMPLE.items() if k != "_파일"}


@pytest.mark.parametrize("field", SCREENS)
@pytest.mark.parametrize("flag", [True, False])
def test_screen_rejects_boolean_threshold(call, screen_args, field, flag):
    result = call("tp_comparable_screen", {**screen_args, "screens": {**SCREENS, field: flag}})
    assert result["error"] == "입력 확인 필요 — 계산하지 않음"
    issue, = result["문제"]
    assert issue.startswith(f"screens.{field}={flag!r} — ")
    assert "결과" not in result


def test_numeric_screen_thresholds_keep_selection(call, screen_args):
    result = call("tp_comparable_screen", {**screen_args, "screens": SCREENS})
    assert result["결과"]["세_칸"] == {"확인됨": 0, "미확인": 16, "제외": 4}


@pytest.mark.parametrize("group,field,values,expected", [
    ("secured_debt", "채권최고액", {"채권최고액": 800, "채무액": 900}, 800),
    ("secured_debt", "채무액", {"채무액": 700}, 700),
    ("secured_debt", "임대보증금", {"임대보증금": 600}, 600),
    ("secured_debt", "전세금", {"전세금": 500}, 500),
    ("lease", "연간임대료", {"연간임대료": 120}, 1000),
    ("lease", "월임대료", {"월임대료": 15}, 1500),
    ("lease", "임대보증금", {"월임대료": 0, "임대보증금": 400}, 400),
    ("market_values", "가액", {"가액": 300, "대상": "해당재산", "종류": "매매", "날짜": "2025-11-20"}, 300),
])
def test_property_valuation_requires_numeric_amount(call, group, field, values, expected):
    args = {"kind": "증여", "valuation_date": "2025-11-20", "supplementary_value": 100}
    for value in (values[field], True, False):
        item = {**values, field: value}
        args[group] = [item] if group == "market_values" else item
        result = call("inheritance_gift_valuation", args)
        if isinstance(value, bool):
            assert result["error"] == "입력 확인 필요 — 계산하지 않음"
            issue, = result["문제"]
            assert issue.startswith(group) and "0 이상의 숫자가 아님" in issue
            assert "결과" not in result
        else:
            assert result["결과"]["평가액"] == expected


def _sample(tool):
    return json.loads((DATA / "tool_contract_calls.json").read_text(encoding="utf-8"))[tool]


def _assert_input_issue(result, field):
    assert result["error"] == "입력 확인 필요 — 계산하지 않음"
    assert any(field in issue for issue in result["문제"])
    assert "결과" not in result


_PROFILE_FIELDS = {
    "main_share": "매출 구성", "ppe_ratio": "유형자산", "rnd_ratio": "연구개발",
    "advert_ratio": "광고판촉", "inv_to_sales": "재고", "sga_ratio": "판관비율",
}


@pytest.mark.parametrize("field,label", _PROFILE_FIELDS.items())
@pytest.mark.parametrize("value", [True, False, 0.25])
def test_tested_profile_ratio(call, field, label, value):
    name = "kr_comparable_profile_compare"
    args = _sample(name)
    args["tested"][field] = value
    result = call(name, args)
    if isinstance(value, bool):
        detail = "0~1 비율" if field == "main_share" else "0 이상 비율"
        assert result["error"] == f"입력 오류: tested.{field}는 {detail}"
        assert "결과" not in result
    else:
        assert result["결과"]["비교표"][0][label]["분석대상"] == value


@pytest.mark.parametrize("field", [
    "mix_coverage", "mix_product", "mix_merchandise", "mix_service", "mix_sw_license", "mix_platform_fee",
    "mix_other", "inv_to_sales", "ppe_ratio", "rnd_ratio", "advert_ratio", "sga_ratio", "max_shareholder_pct",
    "related_sales_ratio", "related_purchase_ratio", "owner_pct", "loss_years",
])
def test_candidate_profile_numeric_value(call, field):
    name = "kr_comparable_profile_compare"
    args = _sample(name)
    args["tested"]["sga_ratio"] = 0.25
    if field.startswith("mix_") and field != "mix_coverage":
        args["tested"]["main_category"] = field[4:]
    for value in (1, True, False):
        args["candidates"][0][field] = {"status": "확보", "value": value}
        result = call(name, args)
        if isinstance(value, bool):
            assert result["error"] == f"입력 오류: candidates.{field}는 숫자"
            assert "결과" not in result
        else:
            assert result["결과"]["비교표"][0]["company_id"] == "C1"


@pytest.mark.parametrize("field", ["매출액", "특수관계 매출", "특수관계 매입", "amount"])
def test_candidate_evidence_amount(call, field):
    name = "kr_comparable_profile_compare"
    args = _sample(name)
    candidate = args["candidates"][0]
    amounts = {"매출액": 100, "특수관계 매출": 20, "특수관계 매입": 10}
    for value in (amounts.get(field, 100), True, False):
        if field == "amount":
            candidate["mix_coverage"]["evidence"]["rows"] = [{"label": "상품", "amount": value}]
        else:
            candidate["related_amounts"] = {"status": "확보", "value": {**amounts, field: value}}
        result = call(name, args)
        if isinstance(value, bool):
            assert field in result["error"] and "결과" not in result
        else:
            row = result["결과"]["비교표"][0]
            if field == "amount":
                assert row["매출 구성"]["후보"] == candidate["mix_merchandise"]["value"]
            else:
                assert row["특수관계_거래_비중"]["합산_하한"] == 0.3


@pytest.mark.parametrize("field", ["expected_usage_rate", "cost_ratio"])
@pytest.mark.parametrize("value", [True, False, 0.5, 1])
def test_provision_ratio(call, field, value):
    args = {"grants": [{"year": 2025, "amount": 1000}], "valid_years": 1, "usage_pattern": [1],
            "expected_usage_rate": 1, "cost_ratio": 1, field: value}
    result = call("provision_reserve_ledger", args)
    if isinstance(value, bool):
        _assert_input_issue(result, field)
    else:
        assert result["결과"]["합계"]["충당부채_설정_손금불산입"] == int(1000 * value)


@pytest.mark.parametrize("area", [True, False, 0, 400.5])
def test_resident_site_area(call, area):
    result = call("resident_tax_business", {"kind": "사업소분", "year": 2025, "owner": "개인", "area": area})
    if isinstance(area, bool):
        assert result["error"] == "area(사업소 연면적, ㎡)는 0 이상"
        assert "결과" not in result
    else:
        assert result["결과"]["연면적분"] == (100_120 if area else 0)


@pytest.mark.parametrize("name,field", [
    ("tunnelling_gift", "sales_total"), ("tunnelling_gift_nts", "sales_total"),
    ("tunnelling_gift", "sales_by_corp"), ("tunnelling_gift_nts", "sales_by_corp"),
    ("tunnelling_gift_nts", "relations"), ("tunnelling_gift_nts", "holdings_in_related"),
    ("tunnelling_gift_nts", "excluded_by_corp"),
])
def test_tunnelling_numeric_input(call, name, field):
    args = {"size": "일반", "sales_total": 100, "sales_by_corp": {"A": 80}, "fiscal_year_end": "2025-12-31"}
    if name == "tunnelling_gift":
        args.update(beneficiary="수혜", after_tax_op_profit=1000, family=[],
                    people={"갑": {"구분": "개인"}, "수혜": {"구분": "법인"}, "A": {"구분": "법인"}},
                    stakes=[["갑", "수혜", 0.5], ["갑", "A", 1]])
        expected = 375
    else:
        args.update(op_income=1000, taxable_income=1000, tax=0, relations={"직접": 0.5},
                    holdings_in_related={"A": 0.25}, excluded_by_corp={"B": 1})
        expected = 275
    assert call(name, args)["합계"] == expected
    for flag in (True, False):
        bad = {next(iter(args[field])): flag} if isinstance(args[field], dict) else flag
        result = call(name, {**args, field: bad})
        _assert_input_issue(result, field)
        assert "합계" not in result


@pytest.mark.parametrize("field", ["비과세.식대", "비과세합계", "총급여"])
@pytest.mark.parametrize("value", [True, False, 50])
def test_precheck_wage_total(call, field, value):
    worker = {"총급여": 100, "비과세.기타": 10, field: value}
    data = {"근로자": [worker], "원천세신고.근로소득총지급액": 500}
    result = call("return_precheck", {"tax": "소득", "data": data})
    status = "자료 부족" if isinstance(value, bool) else "오류 의심"
    row, = [row for row in result[status] if row["규칙"] == "I-PR18"]
    if isinstance(value, bool):
        assert row["필요"] == f"근로자[0].{field}"
        assert "재계산" not in row
    else:
        assert row["재계산"] == {"비과세.식대": 160, "비과세합계": 150, "총급여": 60}[field]


@pytest.mark.parametrize("reported,recomputed", [
    (True, 1), (False, 0), (0, False), (1, True), (True, 100), (False, 100), (True, False),
])
def test_precheck_avoids_boolean_difference(reported, recomputed):
    from korean_tax_calc_mcp.audit.agents.precheck import check
    result = check(reported, recomputed)
    assert result["결과"] == "오류 의심"
    assert result["차이"] is None


def test_precheck_preserves_numeric_tolerance_and_boolean_flags():
    from korean_tax_calc_mcp.audit.agents.precheck import check
    assert check(4, 7)["차이"] == 3
    assert check(4, 5)["결과"] == "이상 없음"
    assert check(4.5, 5)["차이"] == 0.5
    assert check(True, True)["결과"] == check(False, False)["결과"] == "이상 없음"


@pytest.mark.parametrize("group,field", [
    ("adjustments", "금액"), ("mileage_sales", "현금등"), ("mileage_sales", "보전금액"),
    ("mileage_sales", "자기적립마일리지"), ("mileage_sales", "그외마일리지"), ("mileage_sales", "시가"),
])
def test_vat_adjustment_amount(call, group, field):
    for value in (100, True, False):
        if group == "adjustments":
            item = {"종류": "환입", field: value}
            expected = 900
        else:
            item = {"공급일": "2025-01-01", "현금등": 20, "보전금액": 10, field: value}
            if field == "시가":
                item["특수관계_저가보전"] = True
            expected = {"현금등": 1110, "보전금액": 1120, "시가": 1100}.get(field, 1030)
        result = call("vat_tax_base_adjustments", {"period": "2025-1", "sales": 1000, group: [item]})
        if isinstance(value, bool):
            _assert_input_issue(result, f"{group}[0].{field}")
        else:
            assert result["결과"]["과세표준"] == expected


def test_vat_penalty_amount(call):
    name = "vat_return_general"
    args = _sample(name)
    for amount in (100, True, False):
        result = call(name, {**args, "penalties": [{"kind": "기타", "amount": amount}]})
        if isinstance(amount, bool):
            assert "penalties amount" in result["error"]
            assert "결과" not in result
        else:
            assert result["결과"]["가산세액계"] == amount


@pytest.mark.parametrize("field", ["amount", "opening", "offset", "provision", "closing", "reversal"])
def test_bad_debt_amount(call, field):
    name = "bad_debt_adjustment"
    args = _sample(name)
    for value in (100, True, False):
        if field == "amount":
            args["writeoffs"][0][field] = value
        else:
            args["book"][field] = value
        result = call(name, args)
        if isinstance(value, bool):
            _assert_input_issue(result, field)
        elif field == "amount":
            assert result["결과"]["세법상_당기_대손금_인정합계"] == value
        else:
            book = args["book"]
            expected = book["opening"] - book["offset"] - book["closing"] + book["provision"] - book.get("reversal", 0)
            assert result["결과"]["과소환입_과다환입"] == expected


@pytest.mark.parametrize("field", ["property_value", "liters", "liquor_tax"])
def test_settlement_numeric_input(call, field):
    for value in (100, True, False):
        if field == "property_value":
            offense = {"offense": "제7조제1항·제2항", "base": 1000, field: value}
            expected = 100
        else:
            offense = {"offense": "제6조", "liquor": {"kind": "탁주", "liters": 10, field: value}}
            expected = 1_000_000 if field == "liters" else 500_000
        result = call("tax_crime_settlement_amount", {"notice_date": "2026-06-01", "offenses": [offense]})
        if isinstance(value, bool):
            _assert_input_issue(result, field)
        else:
            assert result["결과"]["벌금상당액_합계"] == expected


@pytest.mark.parametrize("name,field", [
    ("provision_reserve_ledger", "expected_usage_rate"), ("provision_reserve_ledger", "cost_ratio"),
    ("resident_tax_business", "area"), ("tunnelling_gift", "sales_total"), ("tunnelling_gift_nts", "sales_total"),
])
def test_sdk_numeric_validation_before_coercion(name, field):
    import asyncio
    from korean_tax_calc_mcp.server import mcp

    args = _sample(name)
    manager = mcp._tool_manager
    for flag in (True, False):
        result = asyncio.run(manager.call_tool(name, {**args, field: flag}, context=None))
        assert field in str(result.get("문제", result["error"]))
        assert "결과" not in result and "합계" not in result
    metadata = manager.get_tool(name).fn_metadata
    # SDK가 받던 숫자 문자열과 실제 숫자는 같은 값으로 검증된다.
    assert metadata.validate_arguments({**args, field: str(args[field])})[field] == args[field]


@pytest.mark.parametrize("reported,expected_difference", [(True, None), (False, None), (25, 75)])
def test_precheck_reported_amount(call, reported, expected_difference):
    result = call("return_precheck", {"tax": "소득", "data": {
        "원천세신고.근로소득총지급액": reported, "근로자": [{"총급여": 100}],
    }})
    row, = [row for row in result["오류 의심"] if row["규칙"] == "I-PR18"]
    assert row["재계산"] == 100
    assert row["차이"] == expected_difference


@pytest.mark.parametrize("cell", [{"status": "불명", "value": False}, {"status": "못찾음", "value": True}])
def test_comparable_unknown_cell_ignores_bool_value(cell):
    from korean_tax_calc_mcp.engine.kr_comparables import compare as CMP
    assert CMP._num({"inv_to_sales": cell}, "inv_to_sales") is None   # 값을 읽지 않는 칸은 1.0.0처럼 '불명'
