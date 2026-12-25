"""2027.1.1. 시행 법인세법·소득세법 신설 조항 — 자기주식 취득 의제배당(제16조제1항제1호의2), 외국손자회사 주식 현물배당 100% 익금불산입(제18조의4제5항)."""
import json

import pytest

from tests._helpers import call

M = 1_000_000


def dumps(x):
    return json.dumps(x, ensure_ascii=False)


def _dd(event, day, **kw):
    a = {"shareholder_type": "법인", "event": event, "resolution_date": day, "cash_received": 30 * M, "cancelled_shares": 1000,
         "acquisitions": [{"date": "2020-03-02", "shares": 2000, "kind": "유상취득", "unit_cost": 10_000}]}
    return call("deemed_dividend_capital_reduction", {**a, **kw})


@pytest.mark.parametrize("who, basis", [("법인", "제16조제1항제1호의2"), ("개인", "제17조제2항제1호의2")])
def test_treasury_stock_bought_off_market_is_deemed_dividend(who, basis):
    r = _dd("자기주식취득", "2027-03-02", on_market=False, shareholder_type=who)
    assert r["결과"]["의제배당금액"] == 20 * M          # 3,000만 − 1,000주 × 1만
    assert basis in dumps(r["근거"]) and "대조" in r and "공포 전" in dumps(r["주의"])
    assert ("Gross-up" in dumps(r["주의"])) == (who == "개인")


def test_treasury_stock_on_market_is_not_dividend():
    r = _dd("자기주식취득", "2027-03-02", on_market=True)
    assert r["결과"]["의제배당금액"] == 0 and "단서" in r["근거"] and "대통령령" in dumps(r["주의"])


def test_treasury_stock_inputs():
    assert "on_market" in dumps(_dd("자기주식취득", "2027-03-02"))
    r = _dd("자기주식취득", "2026-12-31", on_market=False)
    assert "error" in r and "2027.1.1. 이후" in dumps(r)
    assert "cancelled_shares" in dumps(_dd("자기주식취득", "2027-03-02", on_market=False, cancelled_shares=None))


def test_short_term_cancellation_rule_only_for_cancellation():
    acq = [{"date": "2020-03-02", "shares": 1000, "kind": "유상취득", "unit_cost": 10_000},
           {"date": "2026-06-01", "shares": 1000, "kind": "무상주_비과세", "source": "자본준비금"}]
    cancel = _dd("감자", "2027-03-02", acquisitions=acq)
    buyback = _dd("자기주식취득", "2027-03-02", acquisitions=acq, on_market=False)
    assert cancel["결과"]["의제배당금액"] == 30 * M      # 비과세 무상주 1,000주를 먼저 소각, 취득가액 0
    assert buyback["결과"]["의제배당금액"] == 25 * M     # 총평균 5,000원 × 1,000주


def test_cancellation_2027_same_amount_with_notice():
    r26, r27 = _dd("주식소각", "2026-03-02"), _dd("주식소각", "2027-03-02")
    assert r26["결과"] == r27["결과"] and "대조" not in r26
    assert "제1호 단서" in dumps(r27["주의"]) and "제1호 단서" not in dumps(r26.get("주의", ""))
    assert "error" in _dd("주식소각", "2028-03-02")


D = {"ownership_ratio": 1.0, "held_months": 72, "dividend": 100 * M, "received_on": "2027-06-30"}


def test_foreign_subsidiary_dividend_2027():
    assert call("foreign_subsidiary_dividend", D)["결과"]["익금불산입액"] == 95 * M
    r = call("foreign_subsidiary_dividend", {**D, "in_kind_restructuring": True})
    assert r["결과"]["익금불산입액"] == 100 * M and r["결과"]["익금산입액"] == 0
    assert "제18조의4제5항" in dumps(r["판단"]) and "제18조의4⑤" in dumps(r["세무조정"]) and "대조" in r


@pytest.mark.parametrize("kw, hint", [({"received_on": "2026-12-31"}, "2027.1.1. 이후"), ({"ownership_ratio": 0.9}, "전부 소유")])
def test_in_kind_restructuring_guards(kw, hint):
    r = call("foreign_subsidiary_dividend", {**D, "in_kind_restructuring": True, **kw})
    assert "error" in r and hint in dumps(r)


def test_in_kind_restructuring_not_applied_to_excluded_dividends():
    # 제5항 괄호: 제4항(특정외국법인 저세율·혼성금융상품) 수입배당금액은 제외
    for k in ("cfc_low_tax", "hybrid"):
        r = call("foreign_subsidiary_dividend", {**D, "in_kind_restructuring": True, k: True})
        assert r["결과"]["제도"] == "외국납부세액공제" and r["결과"]["익금불산입액"] == 0


def test_foreign_liquidation_2027():
    a = {"tax_basis": 500 * M, "distribution": 200 * M, "completed_on": "2027-05-20"}
    r = call("foreign_subsidiary_liquidation", a)
    assert r["결과"]["청산손실"] == 300 * M and r["결과"]["손금_귀속"]["사업연도_종료일"] == "2027-12-31" and "대조" in r
    assert "error" in call("foreign_subsidiary_liquidation", {**a, "completed_on": "2028-05-20"})


@pytest.mark.parametrize("kw, hint", [
    ({"on_market": "false"}, "on_market"), ({"on_market": True, "shareholder_type": "조합"}, "조합"),
    ({"on_market": True, "cash_received": -1}, "cash_received"), ({"on_market": True, "cancelled_shares": 0}, "cancelled_shares"),
    ({"on_market": False, "cancelled_shares": 1.5}, "cancelled_shares"), ({"on_market": False, "cancelled_shares": "천주"}, "cancelled_shares"),
    ({"on_market": True, "acquisitions": [{"date": "2020-03-02", "shares": -5, "kind": "유상취득", "unit_cost": 1}]}, "shares"),
])
def test_treasury_stock_inputs_are_checked_without_schema(kw, hint):
    # 입력 형식 검사를 거치지 않고 함수로 바로 불러도 잘못된 값은 계산하지 않는다
    from korean_tax_calc_mcp.server import deemed_dividend_capital_reduction as tool
    a = {"shareholder_type": "법인", "event": "자기주식취득", "resolution_date": "2027-03-02", "cash_received": 30 * M, "cancelled_shares": 1000,
         "acquisitions": [{"date": "2020-03-02", "shares": 2000, "kind": "유상취득", "unit_cost": 10_000}]}
    r = tool(**{**a, **kw})
    assert "error" in r and hint in dumps(r), r
