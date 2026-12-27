"""금액·판정에 쓰는 입력 중 달력에 없는 YYYY-MM-DD만 거절한다."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from korean_tax_calc_mcp.engine import calc_vat


_CALLS = json.loads((Path(__file__).parent / "data/tool_contract_calls.json").read_text(encoding="utf-8"))

# /는 객체 안 칸, 0은 첫 행. 신고서 자료의 '기본.종료일' 등은 점까지 한 키다.
_FIELDS = {
    "vat_deemed_rent": "period",
    "vat_deemed_input_credit": "period",
    "kinship_check": "on",
    "return_precheck": (
        "data/기본.개시일 data/기본.종료일 data/기본.사업연도종료일 data/기본.신고일 data/창업감면.창업일 "
        "data/토지등.자산/0/양도일 data/토지등.자산/0/취득일 data/가지급금.일별변동/0/0 data/이월결손금.내역/0/개시일 "
        "data/신고.신고일 data/신고.과세기간종료일 data/가공세금계산서.수수일 data/재계산자산/0/취득일 "
        "data/지급명세서.근로제출일 data/일용근로자/0/제출일/2025-06 data/일용근로자/0/지급월/0 "
        "data/근로자/0/출산지원금지급일 data/근로자/0/부양가족/0/사망일 data/근로자/0/부양가족/0/생년월일 "
        "data/근로자/0/중기감면/계약일 data/근로자/0/중기감면/생년월일 data/근로자/0/중기감면/취업일 "
        "data/근로자/0/중기감면/최초감면취업일 data/근로자/0/중기감면/감면최종지급월 data/신고.과세기간 "
        "data/공통매입원장.과세기간/0/기간 data/공통매입원장.자산/0/취득기간 data/공통매입원장.자산/0/간주공급기간 "
        "data/공통매입원장.자산/0/공급/0 data/공통매입원장.신고/{key} data/일용근로자/0/제출일/{key} data/일용근로자/0/지급액/{key}"
    ),
    "simplified_vat_return": "filed_on business_start closed_on ledger/공급/0/공급일 ledger/매입/0/공급일",
    "vat_simplified_taxpayer": "filed_on",
    "vat_bad_debt_credit": "reason_date supply_date period",
    "vat_input_tax_deduction": "items/0/공급시기 items/0/발급일 items/0/폐업일",
    "vat_supply_timing": (
        "transactions/0/인도일 transactions/0/이용가능일 transactions/0/완료일 transactions/0/선적일 "
        "transactions/0/확정일 transactions/0/반출일 transactions/0/증여일 transactions/0/수령일 transactions/0/지급시기 "
        "transactions/0/세금계산서_발급일 transactions/0/대가/0/약정일 transactions/0/세금계산서/0/발급일 "
        "transactions/0/세금계산서/0/수령일 transactions/0/세금계산서/0/지급시기 transactions/0/대가_지급_약정/0/약정일 "
        "transactions/0/세금계산서/수령일 transactions/0/세금계산서/지급시기 transactions/0/세금계산서/발급일 "
        "transactions/0/감가상각/취득일 transactions/0/감가상각/공급일"
    ),
    "bundled_supply_split": "appraisal_date",
    "common_input_tax": "common_asset_sales/0/acquired_period",
    "local_comprehensive_income_tax": "filing_date",
    "underreporting_penalty": "amended_on",
    "refund_claim_deadline": "closed_on fiscal_year_end tax_base_date period",
    "capital_gains_income": "residence_end",
    "capital_gains_unfair_transaction": "gift_date transfer_date",
    "emigration_exit_tax_after_sale": "deferral_applied_on paid_on holdings/0/sale_date",
    "stock_capital_gains_tax": "acquisition_date",
    "unlisted_stock_valuation": "assets/0/이자기산일",
    "housing_rental_income": "houses/0/등록신청일 houses/0/단기에서_변경신고일",
    "overseas_subsidiary_statement": "subsidiary/investment_date",
    "special_tax_credit": "persons/0/birth_date",
    "earned_income_gross_pay": (
        "items/0/facts/settlement_date items/0/facts/paid_date items/0/facts/child_born_on items/0/facts/resolution_date"
    ),
    "individual_foreign_tax_credit": "countries/0/tax_paid_on",
    "deemed_dividend_bonus_shares": "capitalized_on",
    "dividend_received_deduction": "investees/0/record_date",
    "business_car_expense": "fy_start fy_end",
    "depreciation_adjustment": "tax_action_date in_service_date useful_life_change/prior_change_fy_end",
    "deemed_interest": "borrowings/0/borrowed_on borrowings/0/repaid_on",
    "entertainment_adjustment": "ledger/0/지출일",
    "nonbusiness_interest_disallowance": (
        "advances/0/지급일 advances/0/일자 advances/0/회수일 advances/0/반환일 advances/0/movements/0/일자 advances/0/movements/0/date "
        "deposits/0/지급일 deposits/0/일자 deposits/0/회수일 deposits/0/반환일 deposits/0/movements/0/일자 deposits/0/movements/0/date"
    ),
    "tax_priority_distribution": (
        "claims/0/법정기일 claims/0/기준일 claims/0/설정일 claims/0/압류일 claims/0/가압류일 "
        "prior_owner/최초설정일 prior_owner/체납/0/법정기일"
    ),
    "tunnelling_gift": "fiscal_year_start",
    "tunnelling_gift_nts": "fiscal_year_start",
}


def _args(tool, path, day):
    args = deepcopy(_CALLS[tool])
    if tool == "deemed_interest":
        args["borrowings"] = [{"amount": 100, "rate": 0.03, "borrowed_on": "2025-01-01"}]
    parts = path.split("/")
    row = args
    for key, following in zip(parts, parts[1:]):
        empty = [] if following == "0" else {}
        if key == "0":
            if not row:
                row.append(empty)
            row = row[0]
        else:
            if key == "세금계산서" and following != "0" and isinstance(row.get(key), list):
                row[key] = row[key][0]
            if row.get(key) is None:
                row[key] = empty
            row = row[key]
    if parts[-1] == "{key}":
        row[day] = "2025-07-31" if parts[-2] == "제출일" else (0 if parts[-2] == "지급액" else {})
    elif parts[-1] == "0":
        row[:1] = [day]
    else:
        row[parts[-1]] = day
    return args


@pytest.mark.parametrize("day", ["2025-02-30", "2025-13-01"])
@pytest.mark.parametrize(("tool", "path"), [(tool, path) for tool, fields in _FIELDS.items() for path in fields.split()])
def test_impossible_day_stops_the_call(call, tool, path, day):
    r = call(tool, _args(tool, path, day))
    assert "error" in r and "결과" not in r
    if tool in ("vat_deemed_rent", "vat_deemed_input_credit"):
        previous = call(tool, _args(tool, path, "2025-13"))
        assert r["error"] == previous["error"].replace("'2025-13'", repr(day), 1)
    else:
        assert day in str(r) or "filing_date" in r["error"]


@pytest.mark.parametrize("tool", ["vat_deemed_rent", "vat_deemed_input_credit"])
@pytest.mark.parametrize(("day", "period"), [
    ("2024-02-29", "2024-1"), ("2025-06-30", "2025-1"), ("2025-07-01", "2025-2"),
    ("2025-07-01T12:30:00", "2025-2"),
])
def test_day_and_half_year_use_same_rates(call, tool, day, period):
    assert call(tool, _args(tool, "period", day))["결과"] == call(tool, _args(tool, "period", period))["결과"]


@pytest.mark.parametrize("value", ["", "2025-1", "2025-2", "2025-06", "2024-02-29T10:00:00"])
def test_kinship_keeps_reference_string(call, value):
    result = call("kinship_check", {"family": [["갑", "을", "부모자녀"]], "a": "갑", "b": "을", "on": value})
    assert result["기준일"] == value
    assert result["국기법_친족"] is True


@pytest.mark.parametrize("value", [None, "", "2025-1", "2025-2", "2025-06", "2024-02-29T10:00:00"])
def test_simplified_filing_date_with_credit_off(call, value):
    args = _CALLS["simplified_vat_return"]
    assert call("simplified_vat_return", {**args, "filed_on": value})["결과"] == call("simplified_vat_return", args)["결과"]


def test_debt_credit_counts_period_for_leap_day_supply():
    # 공급일에서 10년 뒤인 2026년에 2월 29일이 없어도 제1기로 셈한다.
    assert calc_vat.bad_debt_eligible("2016-02-29", "2026-1")["공제가능"]
    assert not calc_vat.bad_debt_eligible("2016-02-29", "2026-2")["공제가능"]


def test_date_lookalike_in_free_text(call):
    args = {"a": "2025-02-30", "b": "을", "family": [["2025-02-30", "을", "배우자"]], "on": "2025-07-01"}
    assert call("kinship_check", args)["국기법_친족"] is True


# 같은 정상 날짜도 출국일·사업연도 또는 다른 필수 사실과 맞지 않으면 기존 오류를 낸다.
# 도구 계약 예시에서 원래 오류였던 (칸, 표기)만 적고 나머지는 성공 응답을 요구한다.
_LEGACY_ERRORS = [
    (('',), {
        "vat_deemed_input_credit": "period",
    }),
    (('2025-1', '2025-2', ''), {
        "return_precheck": "data/기본.개시일",
        "vat_supply_timing": "transactions/0/인도일 transactions/0/대가/0/약정일 transactions/0/세금계산서/0/발급일 transactions/0/세금계산서/발급일",
        "underreporting_penalty": "amended_on",
        "stock_capital_gains_tax": "acquisition_date",
        "nonbusiness_interest_disallowance": "advances/0/movements/0/일자 deposits/0/지급일 deposits/0/일자",
        "tax_priority_distribution": "prior_owner/체납/0/법정기일",
    }),
    (('2025-1', '2025-2'), {
        "simplified_vat_return": "business_start closed_on",
        "vat_input_tax_deduction": "items/0/공급시기 items/0/발급일",
        "vat_supply_timing": "transactions/0/세금계산서/0/수령일 transactions/0/세금계산서/0/지급시기 transactions/0/세금계산서/수령일 transactions/0/세금계산서/지급시기",
        "depreciation_adjustment": "in_service_date",
        "tax_priority_distribution": "claims/0/법정기일 claims/0/압류일 prior_owner/최초설정일",
    }),
    (('2025-02-28', '2025-1', '2025-2'), {
        "vat_input_tax_deduction": "items/0/폐업일",
        "vat_supply_timing": "transactions/0/세금계산서_발급일",
        "refund_claim_deadline": "closed_on",
        "nonbusiness_interest_disallowance": "deposits/0/회수일 deposits/0/반환일",
    }),
    (('2025-02-28', ''), {
        "refund_claim_deadline": "period",
    }),
    (('2025-02-28', '2025-1', '2025-2', ''), {
        "emigration_exit_tax_after_sale": "holdings/0/sale_date",
        "business_car_expense": "fy_start fy_end",
        "depreciation_adjustment": "useful_life_change/prior_change_fy_end",
        "nonbusiness_interest_disallowance": "deposits/0/movements/0/일자 deposits/0/movements/0/date",
    }),
]


# 날짜를 바꾸면 실제로 금액·기한이 달라지는 계약 예시의 기준값.
_RESULT_FIELD = {
    "vat_input_tax_deduction": "공제매입세액", "vat_supply_timing": "조회기간_과세표준",
    "underreporting_penalty": "가산세", "refund_claim_deadline": "경정청구_기한",
    "depreciation_adjustment": "상각범위액", "nonbusiness_interest_disallowance": "손금불산입_합계",
}
_CHANGED_RESULTS = {
    ("vat_input_tax_deduction", "items/0/공급시기", "2025-02-28"): 0,
    ("vat_input_tax_deduction", "items/0/발급일", "2025-02-28"): 0,
    ("vat_supply_timing", "transactions/0/인도일", "2025-02-28"): 0,
    ("underreporting_penalty", "amended_on", "2025-02-28"): 765_432,
    ("refund_claim_deadline", "period", "2025-1"): "2030-04-25",
    ("refund_claim_deadline", "period", "2025-2"): "2030-10-28",
    ("depreciation_adjustment", "in_service_date", "2025-02-28"): 8_662_500,
    ("nonbusiness_interest_disallowance", "deposits/0/지급일", "2025-02-28"): 10_068_493,
    ("nonbusiness_interest_disallowance", "deposits/0/일자", "2025-02-28"): 10_068_493,
    ("nonbusiness_interest_disallowance", "deposits/0/회수일", ""): 11_191_780,
    ("nonbusiness_interest_disallowance", "deposits/0/반환일", ""): 11_191_780,
    ("tax_priority_distribution", "prior_owner/체납/0/법정기일", "2025-02-28"): [11_500_000, 0, 68_500_000],
}


def _decision(tool, response):
    result = response.get("결과", response)
    if tool in _RESULT_FIELD:
        return result[_RESULT_FIELD[tool]]
    if tool == "tax_priority_distribution":
        return [row["배분액"] for row in result["배분"]]
    if tool == "return_precheck":
        return result["오류 의심"]
    if tool == "kinship_check":
        return result["국기법_친족"]
    return {k: v for k, v in result.items() if k not in ("호출_id", "엑셀", "안내")}


@pytest.mark.parametrize(("tool", "path"), [(t, p) for t, paths in _FIELDS.items() for p in paths.split()])
def test_existing_date_and_period_responses(call, tool, path):
    errors = {day for days, tools in _LEGACY_ERRORS if path in tools.get(tool, "").split() for day in days}
    reference = _decision(tool, call(tool, deepcopy(_CALLS[tool])))
    for day in ("2025-02-28", "2025-1", "2025-2", ""):
        result = call(tool, _args(tool, path, day))
        assert ("error" in result) == (day in errors), (tool, path, day)
        if day not in errors:
            assert _decision(tool, result) == _CHANGED_RESULTS.get((tool, path, day), reference)


@pytest.mark.parametrize(("founded", "limited"), [
    ("2024-12-31", False), ("2025-01-01", True), ("", False), ("2025-06", True),
])
def test_precheck_startup_uses_reported_founding_date(call, founded, limited):
    args = {"tax": "법인", "data": {"창업감면.창업일": founded, "창업감면.감면세액": 600_000_000}}
    result = call("return_precheck", args)
    items = [row for row in result["오류 의심"] if row["규칙"] == "A14-5"]
    assert [row["재계산"] for row in items] == ([500_000_000] if limited else [])


@pytest.mark.parametrize("day", ["2025-02-30", "2025-13-01"])
def test_simplified_filing_handoff_checks_the_supplied_date(call, day):
    args = {**_CALLS["simplified_vat_return"], "e_filing": None}
    assert "전자신고_인계" in call("simplified_vat_return", {**args, "filed_on": "2025-02-28"})
    assert day in call("simplified_vat_return", {**args, "filed_on": day})["error"]


def test_invalid_date_in_later_transaction(call):
    args = deepcopy(_CALLS["vat_supply_timing"])
    args["transactions"].append({"종류": "일반판매", "공급가액": 2000, "인도일": "2025-03-01", "선적일": "2025-02-30"})
    r = call("vat_supply_timing", args)
    assert r["error"] == "입력 확인 필요 — 계산하지 않음"
    assert f"transactions[{len(args['transactions']) - 1}].선적일" in r["문제"][0]
