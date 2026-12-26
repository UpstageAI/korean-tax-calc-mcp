"""허용값 밖 입력의 오류 문구에 받는 값 목록을 함께 싣는지 — 모델이 오류를 받고 한 번에 고쳐 부를 수 있게. Claude 작성(2026-12-26).
전에는 '허용값 밖'·'모르는 키'·'없는 코드'만 말하고 무엇을 넣어야 하는지는 설명·코드를 따로 봐야 했다.
수입배당금 exclusion은 모르는 값을 오류 없이 '제외 대상 아님'으로 계산하던 것을 멈추게 했다."""
import json

import pytest

from korean_tax_calc_mcp.engine import calc_cfc as CF
from korean_tax_calc_mcp.engine import calc_cit as CIT
from korean_tax_calc_mcp.engine import calc_intl_statement as IS
from korean_tax_calc_mcp.engine import calc_overseas_sub as OS
from korean_tax_calc_mcp.engine.calc_local_income import local_comprehensive_income_tax
from korean_tax_calc_mcp.tools.local_tax_penalty import LOCAL_TAXES, local_tax_penalty
from tests._helpers import call

CFC = dict(year=2024, pretax_incomes=[1_000_000_000], taxes_paid=[50_000_000], ownership_chains=[[1.0]])


def _text(r):
    return json.dumps(r, ensure_ascii=False)


def test_cfc_listed_industry_message_lists_values():
    r = CF.cfc_deemed_dividend(**CFC, listed_industry="전문,과학·기술 서비스업")
    msg = " ".join(r["문제"])
    assert all(v in msg for v in CF._LISTED_INDUSTRY), msg


def test_cfc_distributable_unknown_key_lists_keys():
    r = CF.cfc_deemed_dividend(**CFC, distributable={"이익잉여금": 1})
    msg = " ".join(r["문제"])
    assert all(k in msg for k in CF._DIST_KEYS), msg


def test_dividend_exclusion_unknown_value_stops_with_list():
    r = call("dividend_received_deduction", {"year": 2024, "investees": [
        {"name": "갑", "listed": False, "dividend": 10_000_000, "ratio": 0.6, "exclusion": "감면"}]})
    assert "error" in r, r                      # 전에는 '제외 대상 아님'으로 계산해 버렸다
    msg = _text(r)
    assert all(k in msg for k in CIT._EXCLUSION_FROM), msg


@pytest.mark.parametrize("kind", list(CIT._EXCLUSION_FROM) + [""])
def test_dividend_exclusion_known_values_still_accepted(kind):
    inv = {"name": "갑", "listed": False, "dividend": 10_000_000, "ratio": 0.6}
    if kind:
        inv["exclusion"] = kind
    r = call("dividend_received_deduction", {"year": 2024, "investees": [inv]})
    assert "error" not in r, (kind, r)


def test_dividend_exclusion_values_in_description():
    from korean_tax_calc_mcp import server as S
    t = next(t for t in S.mcp._tool_manager.list_tools() if t.name == "dividend_received_deduction")
    d = t.parameters["properties"]["investees"]["description"]
    assert all(k in d for k in CIT._EXCLUSION_FROM), d


def test_min_tax_unknown_code_returns_code_table():
    r = call("minimum_tax_adjustment", {"year": 2025, "sme": False, "net_income": 3_000_000_000, "income_add": 0, "income_deduct": 0,
                                        "reductions": [{"code": "중소기업감면", "amount": 1}],
                                        "credits": [{"code": "통합투자", "current": 1}]})
    assert "error" in r
    assert "111" in r["허용값"]["reductions"] and "13W" in r["허용값"]["credits"]
    assert "13W" not in r["허용값"]["reductions"] and "111" not in r["허용값"]["credits"]


def test_depreciation_method_change_lists_methods():
    r = call("depreciation_adjustment", {"year": 2025, "method": "정액법", "useful_life": 5, "acquisition_cost": 1_000_000,
                                         "booked_depreciation": 0, "method_change": {"prior_method": "감가상각"}})
    msg = " ".join(r["문제"])
    assert all(m in msg for m in CIT._DEPRECIATION_METHODS), msg


def test_depreciation_life_change_reason_lists_reasons():
    r = call("depreciation_adjustment", {"year": 2025, "method": "정액법", "useful_life": 5, "acquisition_cost": 1_000_000,
                                         "booked_depreciation": 0,
                                         "useful_life_change": {"prior_useful_life": 8, "reason": "노후"}})
    msg = " ".join(r["문제"])
    assert all(m in msg for m in CIT._LIFE_CHANGE_LIMITS), msg


def test_overseas_sub_unknown_code_lists_codes():
    r = OS.statement(2024, financials={"99": 1})
    msg = " ".join(r["문제"])
    assert "01" in msg and "93" in msg, msg


def test_intl_statement_party_unknown_key_lists_keys():
    r = IS.statement({"year": 2024, "parties": [{"name": "갑", "nation": "US"}]})
    msg = " ".join(r.get("문제", []))
    assert "'nation'" in msg and "country" in msg, msg


def test_local_income_request_lists_values():
    r = local_comprehensive_income_tax(2024, tax_base=10_000_000, request="수정신고")
    assert all(v in r["error"] for v in ("확정신고", "분납", "분할납부")) and "수정신고" in r["error"], r


def test_local_tax_penalty_lists_tax_names():
    from datetime import date
    r = local_tax_penalty("취득세금", 1, 0, 0, date(2025, 1, 31), filing_due=date(2025, 1, 31), as_of=date(2025, 2, 1))
    assert all(t in r["error"] for t in LOCAL_TAXES), r


def test_validate_items_unknown_kind_lists_kinds():
    from korean_tax_calc_mcp import server as S
    r = S._validate_items([{"kind": "없는종류"}], "kind", {"갑": {}, "을": {}})
    assert "다음 중 하나: 갑, 을" in " ".join(r["문제"]), r


def test_capital_reduction_unknown_acquisition_kind_lists_kinds():
    from korean_tax_calc_mcp.tools_adjustments import deemed_dividend_capital_reduction_impl as f
    r = f("법인", "감자", "2025-06-30", [{"kind": "매입", "date": "2024-01-01", "shares": 10, "cost": 1000}], 0, 0, 10, 100, False)
    msg = _text(r)
    assert all(k in msg for k in ("유상취득", "무상주_과세", "무상주_비과세", "처분")), msg


def test_special_tax_credit_unknown_expense_kind_lists_kinds():
    from korean_tax_calc_mcp.engine import calc_income as CI
    r = CI.special_tax_credit(2025, "근로", 50_000_000, [{"name": "본인", "relation": "본인"}],
                              [{"kind": "병원비", "person": "본인", "amount": 1}])
    msg = " ".join(r["문제"])
    assert "의료비" in msg and "보장성보험" in msg, msg


@pytest.mark.parametrize("none_like", [False, 0])
def test_dividend_exclusion_false_or_zero_means_none(none_like):
    base = {"name": "갑", "listed": False, "dividend": 10_000_000, "ratio": 0.6}
    a = call("dividend_received_deduction", {"year": 2024, "investees": [base]})
    b = call("dividend_received_deduction", {"year": 2024, "investees": [{**base, "exclusion": none_like}]})
    assert "error" not in b and a["결과"] == b["결과"]


def test_min_tax_2027_allowed_omits_rejected_codes():
    r = call("minimum_tax_adjustment", {"year": 2027, "sme": False, "net_income": 3_000_000_000, "income_add": 0, "income_deduct": 0,
                                        "credits": [{"code": "없는코드", "current": 1}]})
    allowed = {**r["허용값"]["reductions"], **r["허용값"]["credits"]}
    assert not set(CIT.MINTAX_2027_UNSETTLED) & set(allowed) and "13W" in allowed
