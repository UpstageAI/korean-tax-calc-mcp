"""수정신고·기한 후 신고 시점 비교표 — 기존 가산세 도구와 같은 값인지, 감면 경계일이 하루도 어긋나지 않는지."""
from datetime import date, timedelta

import pytest
from _helpers import call as c

from korean_tax_calc_mcp import server

T = "amended_return_timing_compare"
M = 1_000_000


def rows(**kw):
    r = c(T, kw)
    assert "error" not in r, r
    return {x["신고·납부일"][:10]: x for x in r["결과"]["비교표"]}, r


def test_amended_return_tiers_and_late_payment_by_hand():
    # 과소신고 10,000,000원 → 가산세 1,000,000원. 법정신고기한 2026-06-01, 1일 0.022% = 2,200원
    t, r = rows(additional_tax=10 * M, due="2026-06-01", dates=["2026-07-01", "2026-07-02", "2026-12-01", "2026-12-02"])
    # 7.1.: 1개월의 마지막 날 — 90% 감면 100,000 + 29일(납부일 전날까지) 63,800
    assert (t["2026-07-01"]["감면율"], t["2026-07-01"]["신고_가산세"], t["2026-07-01"]["납부지연_일수"], t["2026-07-01"]["가산세_합계"]) == ("90%", 100_000, 29, 163_800)
    # 7.2.: 75% 감면 250,000 + 30일 66,000
    assert (t["2026-07-02"]["감면율"], t["2026-07-02"]["가산세_합계"]) == ("75%", 316_000)
    # 12.1.: 6개월의 마지막 날 — 50% 500,000 + 182일 400,400
    assert (t["2026-12-01"]["감면율"], t["2026-12-01"]["가산세_합계"]) == ("50%", 900_400)
    # 12.2.: 30% 700,000 + 183일 402,600
    assert (t["2026-12-02"]["감면율"], t["2026-12-02"]["가산세_합계"]) == ("30%", 1_102_600)
    assert t["2026-12-02"]["첫_시점보다"] == 1_102_600 - 163_800
    assert r["결과"]["하루_늦을_때_납부지연"] == 2_200
    assert [b["이_날까지"][:10] for b in r["결과"]["감면_경계일"]] == [
        "2026-07-01", "2026-09-01", "2026-12-01", "2027-06-01", "2027-12-01", "2028-06-01"]
    assert r["결과"]["다가오는_경계"].startswith("2026-07-01") and "90%" in r["결과"]["다가오는_경계"]


def test_month_end_due_uses_month_end_boundary():
    # 기한 4.30.(말일) → 1개월의 마지막 날은 5.31.(일) — 기간의 말일이 공휴일이라 6.1.(월)까지(국세기본법 제4조·민법 제161조)
    t, r = rows(additional_tax=10 * M, due="2026-04-30", dates=["2026-05-31", "2026-06-01", "2026-06-02"])
    assert t["2026-05-31"]["감면율"] == "90%" and t["2026-06-01"]["감면율"] == "90%" and t["2026-06-02"]["감면율"] == "75%"
    assert r["결과"]["감면_경계일"][0]["이_날까지"][:10] == "2026-06-01" and any("민법 제161조" in n for n in r["주의"])
    # 말일이 평일이면 그대로: 기한 2026-03-31 → 4.30.(목)
    t, _ = rows(additional_tax=10 * M, due="2026-03-31", dates=["2026-04-30", "2026-05-01"])
    assert t["2026-04-30"]["감면율"] == "90%" and t["2026-05-01"]["감면율"] == "75%"


def test_fraud_and_foreknown():
    t, _ = rows(additional_tax=10 * M, due="2026-06-01", fraud=True, dates=["2026-07-02"])
    assert t["2026-07-02"]["신고_가산세"] == 1_000_000          # 4,000,000 − 75%
    t, r = rows(additional_tax=10 * M, due="2026-06-01", foreknown=True, dates=["2026-07-02"])
    assert t["2026-07-02"]["신고_가산세"] == 1_000_000 and t["2026-07-02"]["감면율"] == "0%"
    assert "다가오는_경계" not in r["결과"] and any("미리 알고" in n for n in r["주의"])


def test_statutory_due_from_2027_counts_payment_day():
    # 법정납부기한 2027-01-25, 2.4. 납부: 90% 감면 100,000 + 10일(납부일까지) 22,000
    t, r = rows(additional_tax=10 * M, due="2027-01-25", dates=["2027-02-04"])
    assert (t["2027-02-04"]["납부지연_일수"], t["2027-02-04"]["가산세_합계"]) == (10, 122_000)
    assert "22143" in r["근거"]


def test_late_return_crossing_2027_week_tier():
    # 무신고 10,000,000원 → 2,000,000원. 기한 2026-12-28
    t, r = rows(additional_tax=10 * M, due="2026-12-28", filing="무신고", dates=["2026-12-30", "2027-01-04", "2027-01-05"])
    assert (t["2026-12-30"]["감면율"], t["2026-12-30"]["가산세_합계"]) == ("50%", 1_002_200)   # 종전 1개월 50% + 1일
    assert (t["2027-01-04"]["감면율"], t["2027-01-04"]["가산세_합계"]) == ("75%", 513_200)     # 시행 뒤 7일째 75% + 6일
    assert (t["2027-01-05"]["감면율"], t["2027-01-05"]["가산세_합계"]) == ("50%", 1_015_400)   # 8일째 50% + 7일
    assert [(b["이_날까지"][:10], b["감면율"]) for b in r["결과"]["감면_경계일"]] == [
        ("2026-12-31", "50%"), ("2027-01-04", "75%"), ("2027-01-28", "50%"), ("2027-03-29", "30%"), ("2027-06-28", "20%")]   # 3.28.(일) → 3.29.(민법 제161조)


def test_late_return_revenue_floor_passes_through():
    t, _ = rows(additional_tax=10 * M, due="2026-06-01", filing="무신고", revenue=5_000 * M, dates=["2027-06-02"])
    assert t["2027-06-02"]["신고_가산세"] == 3_500_000        # 수입금액 1만분의 7, 6개월 지나 감면 없음


@pytest.mark.parametrize("due", ["2021-05-31", "2024-02-29", "2026-06-01", "2027-03-31"])
def test_rows_match_single_tools(due):
    d0 = date.fromisoformat(due)
    days = [(d0 + timedelta(days=n)).isoformat() for n in (1, 30, 31, 32, 91, 93, 184, 366, 400, 550, 731, 800)]
    t, _ = rows(additional_tax=7_654_321, due=due, dates=days)
    for day in days:
        u = c("underreporting_penalty", {"additional_tax": 7_654_321, "reduction": "수정신고", "due": due, "amended_on": day})["결과"]
        lp = c("late_payment_penalty", {"unpaid_tax": 7_654_321, "due": due, "until": day, "notice": False})["결과"]
        assert (t[day]["신고_가산세"], t[day]["납부지연가산세"], t[day]["납부지연_일수"]) == (u["가산세"], lp["가산세"], lp["일수"]), day


def test_default_dates_from_as_of():
    t, r = rows(additional_tax=10 * M, due="2026-06-01", as_of="2026-12-31")
    assert list(t) == ["2026-12-31", "2027-01-31", "2027-03-31"]


@pytest.mark.parametrize("kw", [
    dict(additional_tax=10 * M, due="2020-06-01", dates=["2021-01-05"]),            # 지원 범위 앞
    dict(additional_tax=10 * M, due="2026-06-01", dates=["2026-06-01"]),            # 기한 당일
    dict(additional_tax=10 * M, due="2026-06-01", revenue=1, dates=["2026-07-01"]),  # 과소신고에 수입금액
    dict(additional_tax=10 * M, due="2026-06-01", dates=[f"2026-07-{d:02d}" for d in range(1, 14)]),
])
def test_bad_input_is_not_calculated(kw):
    assert "error" in c(T, kw)


def test_registered_and_findable():
    assert server._entry_catalog.by_name[T] == "vat"
    names = [item["도구"] for item in server.find_tool(query="수정신고 시점 비교")["결과"]["후보"][:3]]
    assert T in names


def test_old_daily_rate_period_is_shown_not_mislabelled():
    # 기한 2021-05-31, 2021-06-30 납부: 30일 × 0.025% = 75,000원(2022.2.14.까지의 기간분)
    t, r = rows(additional_tax=10 * M, due="2021-05-31", dates=["2021-06-30", "2022-03-01"])
    assert (t["2021-06-30"]["납부지연_일수"], t["2021-06-30"]["납부지연가산세"]) == (30, 75_000)
    # 2022-03-01: 6.1.~2022.2.14. 259일 × 2,500 + 2.15.~3.1. 15일 × 2,200 = 680,500
    assert t["2022-03-01"]["납부지연가산세"] == 680_500
    assert "10만분의 25" in r["근거"] and all("0.025%" in x for x in r["계산"]["산식"])
    assert r["결과"]["하루_늦을_때_납부지연"] == 2_200
    _, r = rows(additional_tax=10 * M, due="2021-05-31", dates=["2021-06-30"])
    assert r["결과"]["하루_늦을_때_납부지연"] == 2_500
    _, r = rows(additional_tax=10 * M, due="2026-06-01", dates=["2026-07-01"])
    assert "10만분의 25" not in r["근거"] and "× 0.022% =" in r["계산"]["산식"][0]
    assert any("과소신고·무신고 모두" in x for x in r["한계"])
