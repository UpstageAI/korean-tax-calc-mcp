"""외부 조회 캐시(시세·조문·공시가격) — 같은 대상을 다시 받지 않고, 실패·빈 결과·끝나지 않은 기간·수명 지난 것은 다시 묻는다.
네트워크 없음: 거래소는 _krx_post, 법제처·브이월드는 urlopen을 가짜로 바꿔 끼운다. 인증키는 시험용 가짜 값만 쓴다. 작성 Claude 2026-12-29."""
import io
import json
import threading
import time
import urllib.error
import urllib.parse
from datetime import date, timedelta

import pytest

from korean_tax_calc_mcp import kst
from korean_tax_calc_mcp.audit.agents import law, related
from korean_tax_calc_mcp.engine import calc_official_price as OP
from korean_tax_calc_mcp.engine import calc_stock_price as SP
from korean_tax_calc_mcp.engine import lookup_cache
from korean_tax_calc_mcp.lawcore import calls

FAKE_OC = "example-law-credential-1229"
FAKE_VW = "example-vworld-credential-1229"
TODAY = date(2026, 12, 29)


def _clear_all():
    SP._ISIN.clear()
    SP._RAW.clear()
    OP._PRICE.clear()
    law._versions.cache_clear()
    related._CITE_CACHE.clear()


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    """매 시험 전후 캐시를 비우고, 수명·상한 환경을 기본값으로 둔다(이 파일 안에서만 — 다른 시험은 건드리지 않음)."""
    for name in ("KTC_CACHE_TTL", "LAWCORE_CALL_BUDGET", "LAWCORE_CALL_LOG"):
        monkeypatch.delenv(name, raising=False)
    calls.reset_for_tests()
    monkeypatch.setattr(kst, "today", lambda: TODAY)
    now = {"t": 1000.0}
    monkeypatch.setattr(lookup_cache, "_clock", lambda: now["t"])
    _clear_all()
    yield now
    _clear_all()
    calls.reset_for_tests()


# ────────────────────────── 시세(거래소) ──────────────────────────
class Exchange:
    """평일마다 종가 한 줄을 만드는 가짜 거래소. 받은 요청을 센다."""

    def __init__(self):
        self.forms = []
        self.fail_next = 0
        self.empty_next = 0
        self.gate = None

    def daily_calls(self):
        return [f for f in self.forms if f["bld"].endswith("MDCSTAT01701")]

    def __call__(self, form, timeout=20):
        self.forms.append(dict(form))
        if self.gate is not None and form["bld"].endswith("MDCSTAT01701"):
            self.gate.wait(5)
        if self.fail_next:
            self.fail_next -= 1
            raise SP._lookup_failed("가짜 장애")
        if form["bld"].endswith("finder_stkisu"):
            return {"block1": [{"short_code": form["searchText"], "full_code": "KR7" + form["searchText"] + "003", "codeName": "가상"}]}
        if form["bld"].endswith("finder_listdelisu"):
            return {"block1": []}
        if self.empty_next:
            self.empty_next -= 1
            return {"output": []}
        s = date(int(form["strtDd"][:4]), int(form["strtDd"][4:6]), int(form["strtDd"][6:]))
        e = date(int(form["endDd"][:4]), int(form["endDd"][4:6]), int(form["endDd"][6:]))
        rows, d, prev = [], s, None
        while d <= min(e, TODAY):
            if d.weekday() < 5:
                c = 50000 + (d.toordinal() % 97) * 10
                rows.append({"TRD_DD": d.strftime("%Y/%m/%d"), "TDD_CLSPRC": f"{c:,}", "CMPPREVDD_PRC": str(c - prev if prev else 0),
                             "ACC_TRDVOL": "100", "LIST_SHRS": "1000"})
                prev = c
            d += timedelta(days=1)
        return {"output": rows[::-1]}


@pytest.fixture
def krx(monkeypatch):
    ex = Exchange()
    monkeypatch.setattr(SP, "_krx_post", ex)
    return ex


def test_same_stock_call_twice_sends_once(krx):
    first = SP.stock_price("005930", "2024-12-30", mode="avg_2m")
    n = len(krx.forms)
    second = SP.stock_price("005930", "2024-12-30", mode="avg_2m")
    assert n == 3, f"첫 호출은 종목찾기 1 + 일별 2여야 함: {krx.forms}"
    assert len(krx.forms) == n, "같은 호출 두 번째는 외부 요청이 없어야 함"
    assert first == second, "기억한 값으로 낸 결과가 같아야 함"


def test_failure_and_empty_result_are_asked_again(krx):
    krx.fail_next = 1
    out = SP.stock_price("005930", "2024-12-30", mode="close")
    assert "error" in out, "가짜 장애면 조회 실패로 답해야 함"
    ok = SP.stock_price("005930", "2024-12-30", mode="close")
    assert ok["결과"]["종가"], "장애 뒤 다음 호출은 다시 물어 값을 받아야 함"
    assert sum(f["bld"].endswith("finder_stkisu") for f in krx.forms) == 2, "실패한 종목찾기는 기억하지 않음"

    krx.empty_next = 1
    assert SP.krx_daily("005930", "20240101", "20240131") == [], "빈 응답은 그대로 빈 목록"
    assert SP.krx_daily("005930", "20240101", "20240131"), "빈 결과는 기억하지 않고 다시 받아야 함"
    assert ("005930", "20240101", "20240131") in SP._RAW, "값이 든 끝난 기간은 기억함"


def test_period_including_today_is_fetched_again(krx):
    for _ in range(2):
        SP.krx_daily("005930", "20261201", TODAY.strftime("%Y%m%d"))
    assert len(krx.daily_calls()) == 2, "끝날이 오늘인 기간은 기억하지 않음"
    SP.krx_daily("005930", "20261201", "20261228")
    SP.krx_daily("005930", "20261201", "20261228")
    assert len(krx.daily_calls()) == 3, "어제 끝난 기간은 한 번만"


def test_ttl_expiry_and_switch_off(krx, fresh, monkeypatch):
    SP.krx_daily("005930", "20240101", "20240131")
    fresh["t"] += lookup_cache.DEFAULT_TTL - 1
    SP.krx_daily("005930", "20240101", "20240131")
    assert len(krx.daily_calls()) == 1, "수명 안에서는 다시 받지 않음"
    fresh["t"] += 2
    SP.krx_daily("005930", "20240101", "20240131")
    assert len(krx.daily_calls()) == 2, "수명(24시간)이 지나면 다시 받음"

    monkeypatch.setenv("KTC_CACHE_TTL", "0")
    _clear_all()
    for _ in range(2):
        SP.krx_daily("005930", "20240301", "20240331")
    assert len(krx.daily_calls()) == 4, "KTC_CACHE_TTL=0이면 캐시를 쓰지 않음"
    assert len(SP._RAW) == 0, "캐시를 끄면 아무것도 남기지 않음"

    monkeypatch.setenv("KTC_CACHE_TTL", "60")
    SP.krx_daily("005930", "20240401", "20240430")
    fresh["t"] += 61
    SP.krx_daily("005930", "20240401", "20240430")
    assert len(krx.daily_calls()) == 6, "수명을 60초로 두면 61초 뒤 다시 받음"


def test_narrower_period_is_fetched_not_cut_and_copies_returned(krx, monkeypatch):
    SP.stock_price("005930", "2024-12-30", mode="avg_2m")
    n = len(krx.daily_calls())
    SP.stock_price("005930", "2024-12-20", mode="close")
    assert len(krx.daily_calls()) == n + 1, "수정주가가 조회 끝날에 따라 다를 수 있어 넓은 기간에서 잘라 쓰지 않고 다시 받음"
    rows = SP.krx_daily("005930", "20240401", "20240430")
    rows[0]["종가"] = -1
    assert SP.krx_daily("005930", "20240401", "20240430")[0]["종가"] != -1, "돌려준 줄을 고쳐도 기억한 값은 그대로"
    monkeypatch.setenv("KTC_CACHE_TTL", "0")
    m = len(krx.daily_calls())
    SP.krx_daily("005930", "20240401", "20240430")
    assert len(krx.daily_calls()) == m + 1, "도중에 캐시를 끄면 이미 든 것도 쓰지 않음"


def test_two_threads_same_period_send_once(krx):
    SP.krx_isin("005930")
    krx.gate = threading.Event()
    got = []
    ts = [threading.Thread(target=lambda: got.append(SP.krx_daily("005930", "20240101", "20240131"))) for _ in range(2)]
    for t in ts:
        t.start()
    time.sleep(0.2)
    krx.gate.set()
    for t in ts:
        t.join(5)
    assert len(got) == 2 and got[0] == got[1], "두 스레드 모두 같은 값을 받아야 함"
    assert len(krx.daily_calls()) == 1, "같은 키를 동시에 부르면 한 번만 받음"


# ────────────────────────── 조문(법제처) ──────────────────────────
NAME = "법인세법 시행령"
EDITIONS = [("2001", "20230101", "20221230"), ("2002", "20250101", "20241231")]


class _Body(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class LawSite:
    def __init__(self):
        self.sent = []
        self.search_reply = None
        self.fail_next = 0

    def __call__(self, request, *, context=None, timeout=None):
        url = urllib.parse.urlsplit(request.full_url)
        q = dict(urllib.parse.parse_qsl(url.query))
        endpoint = url.path.rsplit("/", 1)[-1]
        self.sent.append((endpoint, q.get("query") or q.get("JO")))
        if self.fail_next:
            self.fail_next -= 1
            raise urllib.error.HTTPError("https://www.law.go.kr/DRF/" + endpoint, 503, "점검 중", None, None)
        oc = q.get("OC", "")
        if endpoint == "lawSearch.do":
            if self.search_reply is not None:
                body = self.search_reply
            else:   # 법제처는 응답 링크에 OC가 든 주소를 되돌려 준다 — 받는 즉시 가려져야 함
                rows = [{"법령명한글": q["query"], "법령일련번호": m, "시행일자": ef, "공포일자": pub, "공포번호": "1",
                         "법령상세링크": f"/DRF/lawService.do?OC={oc}&target=eflaw&MST={m}"} for m, ef, pub in EDITIONS]
                body = {"LawSearch": {"totalCnt": str(len(rows)), "law": rows}}
        else:
            body = {"법령": {"조문": {"조문단위": {"조문내용": f"제2조(정의) ⑧ 법 제2조제12호에서 특수관계인이란 다음과 같다. MST {q['MST']}"}}}}
        return _Body(json.dumps(body, ensure_ascii=False).encode())

    def searches(self):
        return [s for s in self.sent if s[0] == "lawSearch.do"]


@pytest.fixture
def site(monkeypatch):
    s = LawSite()
    monkeypatch.setenv("LAW_OC", FAKE_OC)
    monkeypatch.setattr("urllib.request.urlopen", s)
    return s


def test_edition_list_once_and_date_change_picks_again(site, monkeypatch):
    assert law.version(NAME, "") == ("2002", "20250101"), "오늘(2026-12-29) 시행본"
    monkeypatch.setattr(kst, "today", lambda: date(2024, 6, 30))
    assert law.version(NAME, "") == ("2001", "20230101"), "날짜가 바뀌면 같은 목록에서 그날 시행본을 다시 고름"
    assert len(site.searches()) == 1, "시행본 목록은 한 번만 받음"


def test_article_body_is_still_sent_each_time(site):
    law.article(NAME, "제2조", "20250630")
    law.article(NAME, "제2조", "20250630")
    assert [e for e, _ in site.sent] == ["lawSearch.do", "lawService.do", "lawService.do"], "조문 본문은 매번 받아 현재 인증을 확인(기존 동작 유지)"


@pytest.mark.parametrize("reply", [
    {"result": "사용자 정보 검증에 실패하였습니다."},                                     # 키 오류(HTTP 200)
    {"LawSearch": {"resultCode": "99", "law": [{"법령명한글": NAME, "법령일련번호": "9", "시행일자": "20200101"}]}},   # 실패 코드인데 행이 있음
    {"LawSearch": {"totalCnt": "0"}},                                                   # 빈 결과
    ["모양이 다름"],                                                                     # 응답 모양 이상
])
def test_failed_edition_responses_are_not_remembered(site, reply):
    site.search_reply = reply
    try:
        law.version(NAME, "20250630")
    except Exception:
        pass
    site.search_reply = None
    assert law.version(NAME, "20250630") == ("2002", "20250101"), "실패 뒤 다음 호출은 다시 물어 올바른 판을 고름"
    assert len(site.searches()) == 2, "실패·빈 결과는 기억하지 않고 다시 요청"
    law.version(NAME, "20250630")
    assert len(site.searches()) == 2, "성공한 목록은 기억"


def test_http_failure_and_missing_key_are_not_remembered(site, monkeypatch):
    site.fail_next = 1
    with pytest.raises(Exception):
        law.version(NAME, "20250630")
    assert law.version(NAME, "20250630") == ("2002", "20250101"), "HTTP 실패 뒤 다시 요청"
    assert len(site.searches()) == 2, "실패는 기억하지 않음"

    law._versions.cache_clear()
    monkeypatch.delenv("LAW_OC")
    with pytest.raises(law.NoKey):
        law.version(NAME, "20250630")
    monkeypatch.setenv("LAW_OC", FAKE_OC)
    assert law.version(NAME, "20250630") == ("2002", "20250101"), "키를 넣은 뒤 다시 요청"


def test_citation_remembers_only_confirmed_text(site, monkeypatch):
    monkeypatch.delenv("LAW_OC")
    fixed = related.cite_at("법인", "2025-06-30")
    assert fixed == related._cite_fixed("법인", "2025-06-30"), "키가 없으면 고정 이동표"
    assert not related._CITE_CACHE, "고정 이동표 답은 기억하지 않음"
    monkeypatch.setenv("LAW_OC", FAKE_OC)
    got = related.cite_at("법인", "2025-06-30")
    assert got != fixed and "(기준일 2025-06-30 시행본) — ⑧ 법 제2조제12호" in got[2], "키를 넣은 다음 호출은 법제처 원문으로 인용"
    n = len(site.sent)
    assert related.cite_at("법인", "2025-06-30") == got and len(site.sent) == n, "확인한 인용은 기억해 다시 받지 않음"


def test_law_cache_holds_no_credential(site):
    related.cite_at("법인", "2025-06-30")
    stored = list(law._versions.cache.items()) + list(related._CITE_CACHE.items())
    assert stored, "기억한 것이 있어야 함"
    text = json.dumps(stored, ensure_ascii=False, default=str)
    assert FAKE_OC not in text and "OC=***" in text, "캐시 키·값에 인증키가 없고, 되돌아온 링크의 키는 가려져 있어야 함"


# ────────────────────────── 공시가격(브이월드) ──────────────────────────
PNU = "1168010100107370000"


class VWorld:
    def __init__(self):
        self.sent = []
        self.land_reply = None

    def __call__(self, url, timeout=None):
        parts = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(parts.query))
        self.sent.append((parts.path, q.get("query") or q.get("pnu")))
        if parts.path == "/req/search":
            body = ({"response": {"status": "OK", "result": {"items": [{"id": PNU, "address": {"parcel": "서울특별시 강남구 역삼동 737", "road": ""}}]}}}
                    if q["category"] == "parcel" else {"response": {"status": "NOT_FOUND"}})
        elif self.land_reply is not None:
            body = self.land_reply
        else:
            body = {"indvdLandPrices": {"field": [{"pnu": PNU, "stdrYear": "2025", "pblntfPclnd": "16000000", "pblntfDe": "20250530"}]}}
        return _Body(json.dumps(body, ensure_ascii=False).encode())


@pytest.fixture
def vworld(monkeypatch):
    v = VWorld()
    monkeypatch.setenv("VWORLD_KEY", FAKE_VW)
    monkeypatch.setattr(OP.urllib.request, "urlopen", v)
    return v


def test_same_price_call_twice_sends_once(vworld):
    a = OP.official_price(address="서울 강남구 역삼동 737", kind="토지", area_m2=500)
    b = OP.official_price(address="서울 강남구 역삼동 737", kind="토지", area_m2=500)
    assert a == b and a["결과"]["공시지가_원_㎡"] == 16_000_000, "같은 결과"
    assert [p for p, _ in vworld.sent] == ["/req/search", "/ned/data/getIndvdLandPriceAttr"], "주소 검색·공시지가 각 한 번"


def test_empty_or_echoed_key_price_is_not_remembered(vworld):
    vworld.land_reply = {"response": {"status": "NOT_FOUND"}}
    assert "error" in OP.official_price(pnu=PNU, kind="토지", year=2025), "자료 없음"
    vworld.land_reply = {"indvdLandPrices": {"field": [{"pnu": PNU, "stdrYear": "2025", "pblntfPclnd": "1", "note": FAKE_VW}]}}
    OP.official_price(pnu=PNU, kind="토지", year=2025)
    vworld.land_reply = None
    OP.official_price(pnu=PNU, kind="토지", year=2025)
    OP.official_price(pnu=PNU, kind="토지", year=2025)
    assert len(vworld.sent) == 3, "빈 결과·키가 되돌아온 응답은 기억하지 않고, 정상 응답부터 기억"
    text = json.dumps(list(OP._PRICE.items()), ensure_ascii=False)
    assert FAKE_VW not in text and PNU in text, "캐시 키·값에 인증키가 없어야 함"


def test_price_per_year_and_explicit_fetch_untouched(vworld):
    OP.official_price(pnu=PNU, kind="토지", year=2025)
    OP.official_price(pnu=PNU, kind="토지", year=2024)
    assert len(vworld.sent) == 2, "연도가 다르면 다른 대상"
    seen = []

    def own(path, params):
        seen.append(path)
        return {"indvdLandPrices": {"field": [{"pnu": PNU, "stdrYear": "2025", "pblntfPclnd": "5"}]}}
    for _ in range(2):
        OP.official_price(pnu=PNU, kind="토지", fetch=own)
    assert len(seen) == 2, "호출자가 넘긴 fetch는 캐시를 거치지 않음(기존 동작)"


def test_mutating_result_does_not_change_cache(vworld):
    a = OP.official_price(pnu=PNU, kind="토지", year=2025)
    a["연도별"][0]["공시지가_원_㎡"] = -1
    b = OP.official_price(pnu=PNU, kind="토지", year=2025)
    assert b["연도별"][0]["공시지가_원_㎡"] == 16_000_000, "돌려준 값을 고쳐도 기억한 응답은 그대로"



def test_ttl_expiry_law(site, fresh):
    law.version(NAME, "20250630")
    fresh["t"] += lookup_cache.DEFAULT_TTL + 1
    law.version(NAME, "20250630")
    assert len(site.searches()) == 2, "수명이 지나면 시행본 목록을 다시 받음"


def test_ttl_expiry_price(vworld, fresh):
    OP.official_price(pnu=PNU, kind="토지", year=2025)
    fresh["t"] += lookup_cache.DEFAULT_TTL + 1
    OP.official_price(pnu=PNU, kind="토지", year=2025)
    assert len(vworld.sent) == 2, "수명이 지나면 공시가격을 다시 받음"
