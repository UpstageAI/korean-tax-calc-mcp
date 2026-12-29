"""상장주식 시세 — 한국거래소 직접 조회(녹화 응답만, 네트워크 없음).

녹화: tests/data/krx/ — 2026-12-29 data.krx.co.kr getJsonData.cmd 응답 그대로(finder_stkisu, MDCSTAT01701 adjStkPrc=1).
"""
import json
from pathlib import Path

import pytest

from korean_tax_calc_mcp.engine import calc_stock_price as SP

D = Path(__file__).parent / "data" / "krx"
DAILY = {("KR7005930003", p.name.split("_")[2], p.name.split("_")[3][:8]): p
         for p in D.glob("daily_005930_*.json")}


class Recorder:
    def __init__(self, finder=None, delisted=None):
        self.calls = []
        self.finder = finder if finder is not None else json.loads((D / "finder_005930.json").read_text("utf-8"))
        self.delisted = delisted or {"block1": []}

    def __call__(self, form, timeout=20):
        self.calls.append(dict(form))
        if form["bld"] == "dbms/comm/finder/finder_stkisu":
            return {"block1": [r for r in self.finder["block1"] if r["short_code"] == form["searchText"]]}
        if form["bld"] == "dbms/comm/finder/finder_listdelisu":
            return {"block1": [r for r in self.delisted["block1"] if r["short_code"] == form["searchText"]]}
        assert form["bld"] == "dbms/MDC/STAT/standard/MDCSTAT01701" and form["adjStkPrc"] == "1"
        s, e = form["strtDd"], form["endDd"]
        for (isin, a, b), p in DAILY.items():
            if isin == form["isuCd"] and a <= e <= b:   # 끝날이 녹화 안이면 녹화분만(종가 조회의 31일 창이 녹화 시작 전으로 조금 넘는 경우)
                rows = json.loads(p.read_text("utf-8"))["output"]
                return {"output": [r for r in rows if s <= r["TRD_DD"].replace("/", "") <= e]}
        raise AssertionError(f"녹화 없는 조회 {form}")


@pytest.fixture
def rec(monkeypatch):
    r = Recorder()
    monkeypatch.setattr(SP, "_krx_post", r)
    SP._ISIN.clear(); SP._RAW.clear()
    yield r
    SP._ISIN.clear(); SP._RAW.clear()


def test_close_and_name_from_exchange(rec):
    r = SP.stock_price("005930", "2024-12-30", mode="close")
    assert r["결과"]["종가"] == 53200 and r["결과"]["종목명"] == "삼성전자" and r["결과"]["직전거래일_사용"] is False
    assert r["출처"] == SP.KRX_SOURCE and "data.krx.co.kr" in r["출처"]
    h = SP.stock_price("005930", "2024-12-31", mode="close")           # 연말 휴장일 → 직전 거래일
    assert h["결과"]["거래일"] == "2024-12-30" and h["결과"]["직전거래일_사용"] is True
    assert all(c["bld"] != "dbms/comm/finder/finder_listdelisu" for c in rec.calls)


def test_avg_2m_matches_hand_sum(rec):
    r = SP.stock_price("005930", "2024-12-30", mode="avg_2m")
    res = r["결과"]
    assert res["기간"] == "2024-10-31 ~ 2025-02-28"
    rows = json.loads((D / "daily_005930_20241001_20250228.json").read_text("utf-8"))["output"]
    closes = [int(x["TDD_CLSPRC"].replace(",", "")) for x in rows if "2024/10/31" <= x["TRD_DD"] <= "2025/02/28"]
    assert res["거래일수"] == len(closes) and res["종가합계"] == sum(closes) and res["1주당_평가액"] == sum(closes) // len(closes)
    assert "기간_중_변동" not in res and not any(x["항목"] == "확인할 것" for x in r["판단"])


def test_unadjusted_close_before_split(rec):
    # 2018.5.4. 50:1 액면분할 전 날짜 — 예전 판(pykrx 기본 = 네이버 수정주가)은 50,960원을 돌려줬다. 그날 실제 종가는 2,548,000원
    r = SP.stock_price("005930", "2017-12-28", mode="close")
    assert r["결과"]["종가"] == 2548000


def test_split_inside_window_is_flagged_not_adjusted(rec):
    r = SP.stock_price("005930", "2018-04-30", mode="avg_2m")
    res = r["결과"]
    assert res["기간"] == "2018-03-01 ~ 2018-06-29"
    ev = res["기간_중_변동"]
    assert ev["기준가 조정"] == [{"날짜": "2018-05-04", "전날 종가": 2650000, "기준가": 53000}]
    assert ev["상장주식수 변동"] == [{"날짜": "2018-05-04", "전": 128386494, "후": 6419324700}]
    assert ev["거래량 0"] == ["2018-04-30", "2018-05-02", "2018-05-03"]
    notes = [x for x in r["판단"] if x["항목"] == "확인할 것"]
    assert len(notes) == 2 and "제52조의2②" in notes[0]["근거"] and "제52조의2③" in notes[1]["근거"]
    assert "가를 수 없음" in notes[0]["결론"] and "조정하지 않은" in notes[0]["결론"]
    # 참고 구간 = 기준가 조정이 없는 기준일 쪽 구간(2018-03-01 ~ 2018-05-03)
    rows = json.loads((D / "daily_005930_20180301_20180630.json").read_text("utf-8"))["output"]
    pre = [int(x["TDD_CLSPRC"].replace(",", "")) for x in rows if "2018/03/01" <= x["TRD_DD"] <= "2018/05/03"]
    assert "2018-03-02 ~ 2018-05-03" in notes[0]["결론"] and f"1주당 {sum(pre) // len(pre):,}원" in notes[0]["결론"]
    # 기본 평균은 법정 전후 2개월 그대로(조정하지 않음) — 분할 전후 값이 섞인 값
    allc = [int(x["TDD_CLSPRC"].replace(",", "")) for x in rows if "2018/03/01" <= x["TRD_DD"] <= "2018/06/29"]
    assert res["1주당_평가액"] == sum(allc) // len(allc)


def test_same_response_used_for_actions_no_extra_call(rec):
    SP.stock_price("005930", "2018-04-30", mode="avg_2m")
    daily = [c for c in rec.calls if c["bld"].endswith("MDCSTAT01701")]
    assert len(daily) == 2                      # 기준일 확인 31일 창 + 평균 창, 변동 판별은 캐시
    assert sum(c["bld"].endswith("finder_stkisu") for c in rec.calls) == 1


def test_unknown_ticker_and_delisted_fallback(monkeypatch):
    r = Recorder(finder={"block1": []}, delisted={"block1": [
        {"short_code": "030270", "full_code": "KRA030270151", "codeName": "가희 11R"},
        {"short_code": "030270", "full_code": "KR7030270003", "codeName": "에스마크"}]})
    monkeypatch.setattr(SP, "_krx_post", r)
    SP._ISIN.clear(); SP._RAW.clear()
    assert SP.krx_isin("030270") == ("KR7030270003", "에스마크")
    assert SP.krx_isin("999999") == (None, None)
    out = SP.stock_price("999999", "2024-12-30", mode="close")
    assert out["error"].startswith("2024-12-30 전후 거래 자료 없음") and not any(c["bld"].endswith("MDCSTAT01701") for c in r.calls)
    SP._ISIN.clear(); SP._RAW.clear()


def test_long_range_is_split_into_two_year_requests(monkeypatch):
    seen = []

    def post(form, timeout=20):
        seen.append(form)
        if "finder" in form["bld"]:
            return {"block1": [{"short_code": "005930", "full_code": "KR7005930003", "codeName": "삼성전자"}]}
        return {"output": [{"TRD_DD": f"{form['endDd'][:4]}/{form['endDd'][4:6]}/{form['endDd'][6:]}", "TDD_CLSPRC": "1,000", "CMPPREVDD_PRC": "0",
                            "ACC_TRDVOL": "1", "LIST_SHRS": "10"}]}
    monkeypatch.setattr(SP, "_krx_post", post)
    SP._ISIN.clear(); SP._RAW.clear()
    rows = SP.krx_fetcher("005930", "20150101", "20180101")
    spans = [(f["strtDd"], f["endDd"]) for f in seen if f["bld"].endswith("MDCSTAT01701")]
    assert spans == [("20150101", "20161231"), ("20170101", "20180101")] and [d for d, _ in rows] == ["2016-12-31", "2018-01-01"]
    SP._ISIN.clear(); SP._RAW.clear()


def test_no_network_library_dependency():
    import korean_tax_calc_mcp.engine.calc_stock_price as mod
    src = Path(mod.__file__).read_text("utf-8")
    assert "import pykrx" not in src and "from pykrx" not in src and "import requests" not in src


def test_network_failure_is_lookup_error_not_input_error(monkeypatch):
    from korean_tax_calc_mcp.engine import errors
    SP._ISIN.clear(); SP._RAW.clear()

    def down(*a, **k):
        raise OSError("연결 거부")
    monkeypatch.setattr(SP.urllib.request, "urlopen", down)
    r = SP.stock_price("005930", "2025-12-30")
    assert r["error"].startswith("한국거래소 시세 조회 실패") and "대안" in r and r[errors.ERROR_KIND] == errors.LOOKUP_FAILED

    def slow(*a, **k):
        raise TimeoutError("timed out")
    monkeypatch.setattr(SP.urllib.request, "urlopen", slow)
    SP._ISIN.clear()
    assert SP.stock_price("005930", "2025-12-30", mode="avg_2m")[errors.ERROR_KIND] == errors.TIMED_OUT
    SP._ISIN.clear(); SP._RAW.clear()


def test_unfinished_window_is_not_cached(monkeypatch, rec):
    from datetime import date
    cut = {"v": "20250115"}
    inner = SP._krx_post

    def until_today(form, timeout=20):
        out = inner(form, timeout)
        if "output" in out:
            out = {"output": [r for r in out["output"] if r["TRD_DD"].replace("/", "") <= cut["v"]]}
        return out
    monkeypatch.setattr(SP, "_krx_post", until_today)
    monkeypatch.setattr(SP.kst, "today", lambda: date(2025, 1, 15))
    n0 = len(rec.calls)
    mid = SP.stock_price("005930", "2024-12-30", mode="avg_2m")
    assert sum(c["bld"].endswith("MDCSTAT01701") for c in rec.calls[n0:]) == 2     # 끝나지 않은 기간도 한 조회 안에서 두 번 부르지 않음
    assert mid["결과"]["끝거래일"] == "2025-01-15" and any("아직 끝나지 않음" in j["결론"] for j in mid["판단"])
    cut["v"] = "20991231"
    monkeypatch.setattr(SP.kst, "today", lambda: date(2025, 3, 10))
    done = SP.stock_price("005930", "2024-12-30", mode="avg_2m")["결과"]
    assert done["거래일수"] == 80 and done["1주당_평가액"] == 55037


def test_missed_isin_is_not_remembered(monkeypatch):
    answers = [{}, json.loads((D / "finder_005930.json").read_text("utf-8"))]

    def post(form, timeout=20):
        if form["bld"].endswith("finder_listdelisu"):
            return {"block1": []}
        return answers.pop(0) if form["bld"].endswith("finder_stkisu") else {"output": []}
    monkeypatch.setattr(SP, "_krx_post", post)
    SP._ISIN.clear(); SP._RAW.clear()
    assert SP.krx_isin("005930") == (None, None) and "005930" not in SP._ISIN
    assert SP.krx_isin("005930")[0] == "KR7005930003"
    SP._ISIN.clear(); SP._RAW.clear()


@pytest.mark.parametrize("body", [None, [], {"block1": "x"}, {"block1": [1, 2]}])
def test_odd_response_shape_is_lookup_failure(monkeypatch, body):
    from korean_tax_calc_mcp.engine import errors

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n=-1): return json.dumps(body).encode()
    monkeypatch.setattr(SP.urllib.request, "urlopen", lambda *a, **k: R())
    monkeypatch.setattr("korean_tax_calc_mcp.security.bounded_read", lambda r, n: r.read())
    SP._ISIN.clear(); SP._RAW.clear()
    r = SP.stock_price("005930", "2024-12-30")
    assert r["error"].startswith("한국거래소 시세 조회 실패") and "대안" in r and r[errors.ERROR_KIND] == errors.LOOKUP_FAILED


def test_incomplete_read_and_single_wait_on_failure(monkeypatch):
    import http.client
    from korean_tax_calc_mcp.engine import errors
    calls = []

    def broken(*a, **k):
        calls.append(1)
        raise http.client.IncompleteRead(b"")
    monkeypatch.setattr(SP.urllib.request, "urlopen", broken)
    SP._ISIN.clear(); SP._RAW.clear()
    r = SP.stock_price("005930", "2024-12-30")
    assert r["error"].startswith("한국거래소 시세 조회 실패") and r[errors.ERROR_KIND] == errors.LOOKUP_FAILED
    assert len(calls) == 1                     # 종목명 조회가 먼저 나가 두 번 기다리지 않음


def test_days_without_close_are_reported(monkeypatch):
    def post(form, timeout=20):
        if "finder" in form["bld"]:
            return {"block1": [{"short_code": "005930", "full_code": "KR7005930003", "codeName": "삼성전자"}]}
        rows = []
        for d in ("2024/12/02", "2024/12/03", "2024/12/04", "2024/12/05"):
            rows.append({"TRD_DD": d, "TDD_CLSPRC": "-" if d.endswith("03") else "1,000", "CMPPREVDD_PRC": "0",
                         "ACC_TRDVOL": "5", "LIST_SHRS": "10" if d < "2024/12/03" else "20"})
        return {"output": [r for r in rows if form["strtDd"] <= r["TRD_DD"].replace("/", "") <= form["endDd"]]}
    monkeypatch.setattr(SP, "_krx_post", post)
    SP._ISIN.clear(); SP._RAW.clear()
    r = SP.stock_price("005930", "2024-12-04", mode="avg_2m")
    assert r["결과"]["거래일수"] == 3 and r["결과"]["기간_중_변동"]["종가 없음"] == ["2024-12-03"]
    assert r["결과"]["기간_중_변동"]["기준가 조정"] == []
    assert r["결과"]["기간_중_변동"]["상장주식수 변동"] == [{"날짜": "2024-12-03", "전": 10, "후": 20}]
    assert any("종가가 없는 날 1일(2024-12-03)" in j["결론"] for j in r["판단"])
    assert SP._days(["a", "b", "c", "d", "e", "f"]) == "a, b, c 외 3일"
    SP._ISIN.clear(); SP._RAW.clear()


def test_share_change_across_blank_suspended_row(monkeypatch):
    def post(form, timeout=20):
        if "finder" in form["bld"]:
            return {"block1": [{"short_code": "005930", "full_code": None, "codeName": "?"},
                               {"short_code": "005930", "full_code": "KR7005930003", "codeName": "삼성전자"}]}
        rows = [{"TRD_DD": "2024/12/02", "TDD_CLSPRC": "1,000", "CMPPREVDD_PRC": "0", "ACC_TRDVOL": "5", "LIST_SHRS": "10"},
                {"TRD_DD": "2024/12/03", "TDD_CLSPRC": "-", "CMPPREVDD_PRC": "-", "ACC_TRDVOL": "0", "LIST_SHRS": "-"},
                {"TRD_DD": "2024/12/04", "TDD_CLSPRC": "1,000", "CMPPREVDD_PRC": "0", "ACC_TRDVOL": "5", "LIST_SHRS": "20"}]
        return {"output": [r for r in rows if form["strtDd"] <= r["TRD_DD"].replace("/", "") <= form["endDd"]]}
    monkeypatch.setattr(SP, "_krx_post", post)
    SP._ISIN.clear(); SP._RAW.clear()
    r = SP.stock_price("005930", "2024-12-04", mode="avg_2m")
    assert r["결과"]["종목명"] == "삼성전자"
    assert r["결과"]["기간_중_변동"]["상장주식수 변동"] == [{"날짜": "2024-12-04", "전": 10, "후": 20}]
    assert any("기업행위로 보이는 변동" in j["결론"] for j in r["판단"])
    SP._ISIN.clear(); SP._RAW.clear()
