"""조문 MCP가 쓰는 이름·값을 그대로 받는지 — 거주기간 목록, 중소기업 감면 업종 이름."""
import json

import pytest

from tests._helpers import call

M = 1_000_000
BASE = {"asset_type": "주택", "acquisition_date": "2012-05-10", "transfer_date": "2026-11-20", "transfer_price": 1800 * M,
        "acquisition_price": 800 * M, "one_house": True, "exempt_met": True, "apply_basic_deduction": True}


def income(**kw):
    return call("capital_gains_income", {**BASE, **kw})


def dumps(x):
    return json.dumps(x, ensure_ascii=False)


def test_residence_periods_are_added_up():
    r = income(residence_periods=[{"from": "2012-06-01", "to": "2014-08-31"}, {"from": "2018-01-01", "to": "2020-06-30"}])
    assert r["결과"]["거주기간_년"] == 4          # 821일 + 911일 = 1,732일
    assert r["결과"] == income(residence_years=4)["결과"]


def test_single_period_counts_by_calendar_and_open_end():
    assert income(residence_periods=[{"from": "2020-03-01", "to": "2024-03-01"}])["결과"]["거주기간_년"] == 4
    assert income(residence_periods=[{"from": "2020-03-01"}])["결과"]["거주기간_년"] == 6      # 양도일까지
    assert income(residence_periods=[])["결과"]["거주기간_년"] == 0


def test_residence_outside_holding_period_is_cut():
    # 취득 전 임차 거주는 보유기간 중 거주가 아님
    assert income(residence_periods=[{"from": "2010-01-01", "to": "2015-05-10"}])["결과"]["거주기간_년"] == 3


@pytest.mark.parametrize("periods, hint", [
    ([{"from": "2020-01-01", "to": "2019-01-01"}], "앞섬"),
    ([{"from": "2015-01-01", "to": "2017-01-01"}, {"from": "2016-06-01", "to": "2018-01-01"}], "겹침"),
    ([["2015-01-01", "2017-01-01"]], "from"),
    ([{"from": "2013-01-01", "to": "2014-01-01"}, {"from": "2017-01-01", "to": "2018-01-01"}], "경계"),      # 730일 — 2년인지 윤년에 달림
    ([{"from": "2016-01-01", "to": "2017-01-01"}, {"from": "2020-01-01", "to": "2020-12-31"}], "경계"),     # 731일이지만 두 기간 모두 윤년 — 하루 모자람
    ([{"from": "2016-01-01", "to": "2017-01-01"}, {"from": "2020-01-01", "to": "2021-01-01"}, {"from": "2024-01-01", "to": "2024-12-30"}], "경계"),
])
def test_residence_period_problems(periods, hint):
    r = income(residence_periods=periods)
    assert "error" in r and hint in dumps(r)


def test_residence_periods_conflicts():
    p = [{"from": "2013-01-01", "to": "2017-06-01"}]
    assert "함께 입력할 수 없음" in dumps(income(residence_periods=p, residence_start="2013-01-01"))
    assert "다름" in dumps(income(residence_periods=p, residence_years=2))


@pytest.mark.parametrize("name, group, rate", [
    ("제조업", "그 밖의 감면 업종", 0.3), ("위탁제조", "그 밖의 감면 업종", 0.3), ("그 밖의 대상 업종", "그 밖의 감면 업종", 0.3),
    ("통신판매업", "도매업등", 0.1), ("도매업", "도매업등", 0.1), ("소매업", "도매업등", 0.1), ("도매업등(도매 및 소매업)", "도매업등", 0.1),
])
def test_sme_reduction_accepts_law_mcp_industry_names(name, group, rate):
    a = {"year": 2026, "size": "소기업", "hq_in_capital_area": False, "tax": 40 * M, "taxable_base": 300 * M}
    r = call("sme_special_tax_reduction", {**a, "industry_group": name})
    assert r["계산"]["감면율"] == rate and r["결과"] == call("sme_special_tax_reduction", {**a, "industry_group": group})["결과"]
    assert name in dumps(r["판단"])


def test_unknown_industry_is_still_refused():
    r = call("sme_special_tax_reduction", {"year": 2026, "size": "소기업", "hq_in_capital_area": False, "industry_group": "부동산임대업", "tax": M, "taxable_base": M})
    assert "error" in r
