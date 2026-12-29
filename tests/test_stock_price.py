"""시세 조회 — 가짜 fetcher로 종가·직전거래일·2개월 평균 계산 검사(네트워크 없음). 작성 Claude 2026-10-30."""
from korean_tax_calc_mcp.engine.calc_stock_price import average_window, stock_price, _add_months
from datetime import date


def fake(ticker, start, end):
    # 2025-12-22 ~ 2026-03-06 매 평일 종가 = 1000 + 일 번호, 12/31은 휴장
    rows = []
    d = date(2025, 10, 20); n = 0
    while d <= date(2026, 3, 10):
        if d.weekday() < 5 and d != date(2025, 12, 31):
            n += 1; rows.append((d.isoformat(), 1000 + n))
        d = d.fromordinal(d.toordinal() + 1)
    s = f"{start[:4]}-{start[4:6]}-{start[6:]}"; e = f"{end[:4]}-{end[4:6]}-{end[6:]}"
    return [r for r in rows if s <= r[0] <= e]


def test_close_uses_previous_trading_day_on_holiday():
    r = stock_price("005930", "2025-12-31", mode="close", fetch=fake, name_lookup=lambda t: "삼성전자")
    assert r["결과"]["거래일"] == "2025-12-30" and r["결과"]["직전거래일_사용"] is True and r["결과"]["종목명"] == "삼성전자"
    r2 = stock_price("005930", "2025-12-30", mode="close", fetch=fake, name_lookup=lambda t: None)
    assert r2["결과"]["직전거래일_사용"] is False and r2["결과"]["종가"] == r["결과"]["종가"]


def test_two_month_average_window():
    r = stock_price("005930", "2026-01-05", mode="avg_2m", fetch=fake, name_lookup=lambda t: None)
    res = r["결과"]
    assert res["기간"] == "2025-11-06 ~ 2026-03-04" and res["기간_기준일"] == "2026-01-05"      # 평가기준일을 넣어 셈
    rows = fake("005930", "20251106", "20260304")
    assert res["거래일수"] == len(rows) and abs(res["평균"] - sum(c for _, c in rows) / len(rows)) < 1e-9
    assert res["1주당_평가액"] == sum(c for _, c in rows) // len(rows)
    assert any("제52조의2" in x["근거"] for x in r["판단"])


def test_window_matches_nts_reply():
    # 서일46014-10598: 평가기준일 2001.12.31.(납회기간) → 전일 2001.12.28. 기준 2001.10.29. ~ 2002.2.27.
    assert average_window(date(2001, 12, 28)) == (date(2001, 10, 29), date(2002, 2, 27))
    # 끝 달에 해당일이 없으면 그 달 말일까지
    assert average_window(date(2025, 12, 31)) == (date(2025, 11, 1), date(2026, 2, 28))
    assert average_window(date(2026, 4, 30)) == (date(2026, 3, 1), date(2026, 6, 29))


def test_closed_weekday_is_not_shifted_after_decree(monkeypatch):
    from korean_tax_calc_mcp import kst
    monkeypatch.setattr(kst, "today", lambda: date(2026, 12, 29))
    # 영 제52조의2④(2017.2.7. 신설): 매매가 없는 날 = 공휴일·대체공휴일·토요일. 연말 휴장일(평일)은 옮기지 않음
    r = stock_price("005930", "2025-12-31", mode="avg_2m", fetch=fake, name_lookup=lambda t: None)
    assert r["결과"]["기간_기준일"] == "2025-12-31" and r["결과"]["기간"] == "2025-11-01 ~ 2026-02-28"
    assert any("기준일을 옮기지 않음" in x["결론"] for x in r["판단"])
    h = stock_price("005930", "2026-01-01", mode="avg_2m", fetch=fake, name_lookup=lambda t: None)   # 공휴일 → 그 전일 12/31(휴장이지만 목록 밖)
    assert h["결과"]["기간_기준일"] == "2025-12-31" and any("그 전일 2025-12-31" in x["결론"] for x in h["판단"])
    w = stock_price("005930", "2026-01-04", mode="avg_2m", fetch=fake, name_lookup=lambda t: None)   # 일·토 → 금요일
    assert w["결과"]["기간_기준일"] == "2026-01-02"


def _weekdays(closed=()):
    def f(ticker, start, end):
        a, b = date.fromisoformat(f"{start[:4]}-{start[4:6]}-{start[6:]}"), date.fromisoformat(f"{end[:4]}-{end[4:6]}-{end[6:]}")
        out, d = [], a
        while d <= b:
            if d.weekday() < 5 and d.isoformat() not in closed:
                out.append((d.isoformat(), 1000 + d.toordinal() % 97))
            d = d.fromordinal(d.toordinal() + 1)
        return out
    return f


def test_before_decree_uses_previous_trading_day():
    # 2017.2.6. 이전 평가기준일: 직전 매매일(서일46014-10598 — 납회일 2001.12.31. → 2001.12.28.)
    r = stock_price("005930", "2001-12-31", mode="avg_2m", fetch=_weekdays({"2001-12-31"}), name_lookup=lambda t: None)
    assert r["결과"]["기간_기준일"] == "2001-12-28" and r["결과"]["기간"] == "2001-10-29 ~ 2002-02-27"
    assert any("직전 거래일 2001-12-28" in x["결론"] for x in r["판단"])
    assert all("시행령 제52조의2④" not in x["근거"] for x in r["판단"] if x["항목"] == "평가기간")
    # 경계: 거래 없는 평일이 2017-02-06이면 직전 매매일, 2017-02-07이면 옮기지 않음
    pre = stock_price("005930", "2017-02-06", mode="avg_2m", fetch=_weekdays({"2017-02-06"}), name_lookup=lambda t: None)
    assert pre["결과"]["기간_기준일"] == "2017-02-03"
    on = stock_price("005930", "2017-02-07", mode="avg_2m", fetch=_weekdays({"2017-02-07"}), name_lookup=lambda t: None)
    assert on["결과"]["기간_기준일"] == "2017-02-07"
    assert any("시행령 제52조의2④" in x["근거"] for x in on["판단"] if x["항목"] == "평가기간")


def _base(day, closed=()):
    return stock_price("005930", day, mode="avg_2m", fetch=_weekdays(closed), name_lookup=lambda t: None)


def test_base_day_holidays_after_decree():
    cases = {"2025-10-09": "2025-10-02",   # 한글날 — 개천절·추석 연휴·대체공휴일을 거슬러 오름
             "2025-05-01": "2025-05-01",   # 근로자의 날(2025년까지 공휴일 아님) — 옮기지 않음
             "2026-05-01": "2026-04-30",   # 노동절(2026년 공휴일)
             "2025-06-03": "2025-06-02",   # 임시공휴일(선거일)
             "2024-04-10": "2024-04-09"}   # 임기만료 선거일
    for day, want in cases.items():
        assert _base(day, {day})["결과"]["기간_기준일"] == want, day
    long = _base("2025-10-09", {"2025-10-09"})
    assert any("그 전일(전일도 매매가 없는 날이라 거슬러 올라가) 2025-10-02" in x["결론"] for x in long["판단"])


def test_no_trade_weekday_is_not_called_exchange_holiday(monkeypatch):
    from korean_tax_calc_mcp import kst
    monkeypatch.setattr(kst, "today", lambda: date(2026, 12, 29))
    halt = _base("2026-03-10", {"2026-03-10"})      # 그 종목만 거래정지된 평일
    t = next(x["결론"] for x in halt["판단"] if x["항목"] == "평가기간")
    assert halt["결과"]["기간_기준일"] == "2026-03-10" and "휴장일이지만" not in t and "거래 자료가 없지만" in t
    today = _base("2026-12-29", {"2026-12-29"})     # 오늘 — 아직 공표 전일 수 있음
    t = next(x["결론"] for x in today["판단"] if x["항목"] == "평가기간")
    assert "거래 자료가 없지만" not in t and "옮기지 않음" not in t


def test_future_day_without_quotes_says_not_yet(monkeypatch):
    from korean_tax_calc_mcp import kst
    monkeypatch.setattr(kst, "today", lambda: date(2026, 12, 29))
    r = stock_price("005930", "2027-03-10", mode="avg_2m", fetch=lambda t, a, b: [], name_lookup=lambda t: None)
    assert "아직 오지 않은 날" in r["error"]


def test_outside_holiday_table_note_even_when_not_shifted(monkeypatch):
    from korean_tax_calc_mcp.engine import calc_deadline
    lo, hi = calc_deadline.table_range()
    day = date(hi + 1, 3, 2)
    while day.weekday() >= 5:
        day = day.fromordinal(day.toordinal() + 1)
    r = _base(day.isoformat())
    t = next(x["결론"] for x in r["판단"] if x["항목"] == "평가기간")
    assert r["결과"]["기간_기준일"] == day.isoformat() and f"공휴일 표({lo}~{hi}) 밖의 해" in t


def test_bad_inputs_and_missing_pykrx_message():
    assert stock_price("삼성전자", "2025-12-30", fetch=fake)["error"].startswith("입력 확인 필요")
    assert stock_price("005930", "2025/12/30", fetch=fake)["error"].startswith("입력 확인 필요")
    def boom(t, s, e):
        raise RuntimeError("pykrx가 설치돼 있지 않음 — 안내")
    r = stock_price("005930", "2025-12-30", fetch=boom, name_lookup=lambda t: None)
    assert "pykrx" in r["error"] and "대안" in r


def test_add_months_edges():
    assert _add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert _add_months(date(2026, 3, 31), -1) == date(2026, 2, 28)
