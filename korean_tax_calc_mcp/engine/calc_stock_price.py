"""상장주식 시세 조회 — 직전 사업연도 종료일 최종시세가액(소득세법 시행령 제157조④1호)과 상증법 시가(평가기준일 전후 2개월 종가 평균, 법 제63조①1호가목).
시세는 한국거래소 정보데이터시스템(data.krx.co.kr)의 개별종목 시세 추이에서 단순종가(수정주가 아님)로 직접 받는다. 키·로그인·추가 설치 없음(표준 라이브러리).
외부로 나가는 건 종목코드·날짜뿐. 작성 Claude 2026-10-30, 거래소 직접 조회로 바꿈 2026-12-29(전에는 pykrx 기본값 = 네이버 수정주가라 분할 전 날짜 값이 틀렸음)."""
from __future__ import annotations

import http.client
import json
import ssl
import urllib.parse
import urllib.request
from datetime import date, timedelta
from typing import Any, Callable, cast
from . import errors
from .. import kst
from .lookup_cache import TTLCache
from .inputs import parse_ymd as _d
from .periods import same_day_months_later as _add_months
from .rate_table import select_rate

Fetcher = Callable[[str, str, str], list[tuple[str, int]]]   # (ticker, start YYYYMMDD, end YYYYMMDD) -> [(YYYY-MM-DD, close)]

KRX_URL = "https://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd"
KRX_SOURCE = "한국거래소 정보데이터시스템(data.krx.co.kr, 단순종가) — 외부로 나간 정보: 종목코드·날짜"
_HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://data.krx.co.kr/contents/MDC/MDI/outerLoader/index.cmd",
            "X-Requested-With": "XMLHttpRequest", "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"}
_MAX_SPAN_DAYS = 730          # 거래소 화면이 한 번에 주는 기간(2년) — 넘으면 나눠 부른다
_MAX_BYTES = 8 * 1024 * 1024


def _ssl_ctx() -> ssl.SSLContext:
    c = ssl.create_default_context()
    # 인증서·호스트 검증은 그대로 둔다. Python 3.13+가 기본으로 켠 X509 엄격 검사만 끈다(3.12 이하와 같은 검증 수준) — kr_comparables/dart.py와 같은 처리
    if hasattr(ssl, "VERIFY_X509_STRICT"):
        c.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return c


def _lookup_failed(why: object, cause: BaseException | None = None) -> RuntimeError:
    err = RuntimeError(f"한국거래소 시세 조회 실패 — {why}. 잠시 뒤 다시, 아니면 종가를 직접 넣으세요")
    err.lookup_error_kind = errors.lookup_kind(cause) if cause is not None else errors.LOOKUP_FAILED   # type: ignore[attr-defined]
    return err


def _krx_post(form: dict[str, str], timeout: float = 20) -> dict[str, Any]:
    """거래소 정보데이터시스템 JSON 조회 한 번. 시험은 이 함수를 녹화 응답으로 바꿔 끼운다."""
    from ..security import bounded_read
    req = urllib.request.Request(KRX_URL, data=urllib.parse.urlencode(form).encode(), headers=_HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as r:
            body = json.loads(bounded_read(r, _MAX_BYTES).decode("utf-8"))
    except (OSError, ValueError, http.client.HTTPException) as e:   # 통신 실패·시간 초과·덜 받음·응답이 JSON이 아님 → 조회 실패(입력 오류가 아님)
        raise _lookup_failed(e, e) from e
    if not isinstance(body, dict):
        raise _lookup_failed("응답 모양이 예상과 다름")
    return body


def _rows(res: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """응답의 목록 칸. 없거나 비었으면 빈 목록, 목록이 아니거나 줄이 dict가 아니면 조회 실패."""
    v = res.get(key)
    if not v:
        return []
    if not isinstance(v, list) or not all(isinstance(r, dict) for r in v):
        raise _lookup_failed("응답 모양이 예상과 다름")
    return v


# 프로세스 안 메모리만(디스크 없음), 수명 KTC_CACHE_TTL(기본 24시간) — lookup_cache 참고
_ISIN = TTLCache("시세.종목코드", maxsize=256)


def krx_isin(ticker: str) -> tuple[str | None, str | None]:
    """6자리 종목코드 → (ISIN, 종목명). 상장 종목에서 찾고 없으면 상장폐지 종목에서(같은 코드가 여럿이면 ISIN 순 첫째)."""
    def load() -> tuple[tuple[str | None, str | None], bool]:
        found: tuple[str | None, str | None] = (None, None)
        for bld in ("dbms/comm/finder/finder_stkisu", "dbms/comm/finder/finder_listdelisu"):
            rows = _rows(_krx_post({"bld": bld, "locale": "ko_KR", "mktsel": "ALL", "searchText": ticker, "typeNo": "0"}), "block1")
            hits = sorted((r for r in rows if r.get("short_code") == ticker and r.get("full_code")), key=lambda r: str(r["full_code"]))
            if hits:
                found = (hits[0].get("full_code"), hits[0].get("codeName"))
                break
        return found, bool(found[0])   # 찾은 것만 기억 — 한 번 빈 응답이 와도 다음 조회는 다시 찾는다
    return _ISIN.get_or_load(ticker, load)


def _num(text: Any) -> int | None:
    t = str(text or "").replace(",", "").strip()
    try:
        return int(t)
    except ValueError:
        return None


_RAW = TTLCache("시세.기간", maxsize=128)


def _iso(ymd: str) -> str:
    return f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}"


def _from_wider(ticker: str, start: str, end: str) -> list[dict[str, Any]] | None:
    """이미 받아 기억한 더 넓은 끝난 기간에서 잘라 쓴다 — 거래소는 날마다 같은 줄을 주므로 좁은 기간을 따로 받은 것과 같다.
    잘라 낸 줄이 없으면 쓰지 않고 거래소에 다시 묻는다(빈 결과는 기억으로 답하지 않음)."""
    lo, hi = _iso(start), _iso(end)
    for key, rows in _RAW.items():
        t, a, b = cast(tuple[str, str, str], key)
        if t == ticker and a <= start and end <= b:
            part = [r for r in rows if lo <= r["날짜"] <= hi]
            if part:
                return part
    return None


def _krx_daily_fetch(ticker: str, start: str, end: str) -> list[dict[str, Any]]:
    isin, _ = krx_isin(ticker)
    out: list[dict[str, Any]] = []
    if isin:
        s, e = _d(_iso(start)), _d(_iso(end))
        while s <= e:
            t = min(e, s + timedelta(days=_MAX_SPAN_DAYS))
            res = _krx_post({"bld": "dbms/MDC/STAT/standard/MDCSTAT01701", "isuCd": isin,
                             "strtDd": s.strftime("%Y%m%d"), "endDd": t.strftime("%Y%m%d"), "adjStkPrc": "1"})
            for r in _rows(res, "output"):
                close, diff = _num(r.get("TDD_CLSPRC")), _num(r.get("CMPPREVDD_PRC"))
                if not close or close <= 0:
                    close = None
                out.append({"날짜": str(r.get("TRD_DD", "")).replace("/", "-"), "종가": close,
                            "기준가": close - diff if close is not None and diff is not None else None,
                            "거래량": _num(r.get("ACC_TRDVOL")), "상장주식수": _num(r.get("LIST_SHRS"))})
            s = t + timedelta(days=1)
    out.sort(key=lambda x: x["날짜"])
    return out


def krx_daily(ticker: str, start: str, end: str) -> list[dict[str, Any]]:
    """개별종목 시세 추이(단순종가) — [{날짜, 종가, 기준가, 거래량, 상장주식수}] 오래된 날부터. 종가가 없는(0·'-') 줄은 종가 None으로 남긴다.
    끝날이 오늘 이후(오늘 포함)인 기간(아직 종가가 다 나오지 않음)과 빈 결과·실패는 기억하지 않는다. 끝난 기간은 (종목, 시작, 끝)으로 기억하고,
    기억한 더 넓은 끝난 기간 안이면 잘라 쓴다."""
    if end >= kst.today().strftime("%Y%m%d"):
        return _krx_daily_fetch(ticker, start, end)
    key = (ticker, start, end)
    hit = _RAW.get(key)
    if hit is not None:
        return hit
    part = _from_wider(ticker, start, end)
    if part is not None:
        return part

    def load() -> tuple[list[dict[str, Any]], bool]:
        out = _krx_daily_fetch(ticker, start, end)
        return out, bool(out)
    return _RAW.get_or_load(key, load)


def krx_fetcher(ticker: str, start: str, end: str) -> list[tuple[str, int]]:
    return [(r["날짜"], r["종가"]) for r in krx_daily(ticker, start, end) if r["종가"] is not None]


def krx_name(ticker: str) -> str | None:
    """시세 조회 뒤에 부른다 — 그때는 ISIN을 이미 기억해 추가 조회가 없고, 통신 장애면 시세 쪽에서 한 번만 기다린다."""
    try:
        return krx_isin(ticker)[1]
    except Exception:
        return None


def corporate_actions(rows: list[dict[str, Any]]) -> dict[str, list]:
    """거래소 응답만으로 보이는 변동 — 기준가가 전날 종가와 다른 날(분할·병합·권리락·합병 등으로 기준가를 조정한 날), 상장주식수가 바뀐 날, 거래량 0인 날,
    종가가 공표되지 않은 날(평균에서 빠짐). 무엇 때문인지(증자·합병·분할…)는 이 자료로 가를 수 없다."""
    adjusted, shares = [], []
    no_close = [r["날짜"] for r in rows if r.get("종가") is None]
    last: int | None = None                       # 상장주식수가 있는 마지막 줄과 비교 — 종가 없는 날도 주식수가 있으면 그날로, 비었으면 다음 날로
    for r in rows:
        n = r.get("상장주식수")
        if not n:
            continue
        if last is not None and n != last:
            shares.append({"날짜": r["날짜"], "전": last, "후": n})
        last = n
    rows = [r for r in rows if r.get("종가") is not None]
    for prev, cur in zip(rows, rows[1:]):
        if cur.get("기준가") is not None and cur["기준가"] != prev["종가"]:
            adjusted.append({"날짜": cur["날짜"], "전날 종가": prev["종가"], "기준가": cur["기준가"]})
    no_trade = [r["날짜"] for r in rows if r.get("거래량") == 0]
    out: dict[str, list] = {"기준가 조정": adjusted, "상장주식수 변동": shares, "거래량 0": no_trade}
    if no_close:
        out["종가 없음"] = no_close
    return out


def _days(days: list[str]) -> str:
    """띄엄띄엄 있는 날을 이어진 기간처럼 쓰지 않는다 — 다섯 날까지는 모두, 넘으면 앞 셋과 남은 날 수."""
    return ", ".join(days) if len(days) <= 5 else ", ".join(days[:3]) + f" 외 {len(days) - 3}일"


def last_close_on_or_before(ticker: str, day: str, fetch: Fetcher) -> dict[str, Any]:
    """그날 최종시세가액, 없으면(휴장) 직전 거래일 — 영 제157조④1호 단서."""
    d = _d(day)
    with errors.external_lookup():
        rows = fetch(ticker, (d - timedelta(days=31)).strftime("%Y%m%d"), d.strftime("%Y%m%d"))   # 긴 연휴·거래정지를 넘길 수 있게 31일 창
    rows = [r for r in rows if r[0] <= day]
    if not rows:
        return errors.error(f"{day} 전후 거래 자료 없음 — 종목코드·날짜 확인(상장 전이거나 거래정지일 수 있음)", kind=errors.LOOKUP_FAILED)
    dt, close = rows[-1]
    return {"기준일": day, "거래일": dt, "종가": close, "직전거래일_사용": dt != day}


def average_window(base: date) -> tuple[date, date]:
    """평가기준일 이전·이후 각 2개월 — 평가기준일을 넣어 센다. 기준일 2001.12.28.이면 2001.10.29.~2002.2.27.
    (국세청 회신 서일46014-10598, 2002.5.6. — 서면인터넷방문상담4팀-1646, 2004.10.18.에 같은 내용 인용). 끝 달에 해당일이 없으면 그 달 말일까지."""
    end = _add_months(base, 2)
    if end.day == base.day:
        end -= timedelta(days=1)
    return _add_months(base, -2) + timedelta(days=1), end


def valuation_base_day(d: date, last_trade: date) -> dict[str, Any]:
    """상증법 평가기준일 — 2017.2.7. 이후는 매매가 없는 날(영 제52조의2④: 공휴일·대체공휴일·토요일)이면 그 전일(전일도 그런 날이면 거슬러 올라감).
    거래소 휴장일이라도 그 목록에 없는 날(예: 연말 휴장일)은 옮기지 않는다. 그 전은 직전 매매일(국세청 회신 서일46014-10598)."""
    from .calc_deadline import fmt, in_table, nonbusiness
    if select_rate("inh_stock_price.base_day_shift", d) is None:
        return {"기준일": last_trade, "건너뜀": [], "시행령": False, "표_밖": False}
    cur, skipped, outside = d, [], False
    while True:
        outside = outside or not in_table(cur)
        why = nonbusiness(cur, labor_day=False)
        if not why:
            break
        skipped.append({"날짜": fmt(cur), "사유": why})
        cur -= timedelta(days=1)
    return {"기준일": cur, "건너뜀": skipped, "시행령": True, "표_밖": outside}


def two_month_average(ticker: str, base_day: str, fetch: Fetcher,
                      daily: Callable[[str, str, str], list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    """평가기준일 이전·이후 각 2개월 동안 공표된 매일의 최종시세가액 평균(상증법 제63조①1호가목) — 소수점은 원 단위 올림 없이 반올림하지 않고 그대로."""
    d = _d(base_day)
    with errors.external_lookup():
        near = [r for r in fetch(ticker, (d - timedelta(days=31)).strftime("%Y%m%d"), d.strftime("%Y%m%d")) if r[0] <= base_day]
    if not near and d > kst.today():
        return errors.error(f"{base_day}은 아직 오지 않은 날이라 그 앞 31일 안에 공표된 시세가 없음 — 평가기준일을 확인하거나 날이 지난 뒤 다시 계산", kind=errors.LOOKUP_FAILED)
    if not near:
        return errors.error(f"{base_day} 이전 31일 안에 거래 자료 없음 — 종목코드·날짜 확인(상장 전이거나 거래정지일 수 있음)", kind=errors.LOOKUP_FAILED)
    base = valuation_base_day(d, _d(near[-1][0]))   # 평가기준일이 매매가 없는 날이면 그 전일(법 제63조①1호가목 괄호, 영 제52조의2④)
    used = base["기준일"]
    start, end = average_window(used)
    with errors.external_lookup():
        rows = fetch(ticker, start.strftime("%Y%m%d"), end.strftime("%Y%m%d"))
    rows = [r for r in rows if start.isoformat() <= r[0] <= end.isoformat()]
    if not rows:
        return errors.error(f"{start}~{end} 거래 자료 없음", kind=errors.LOOKUP_FAILED)
    closes = [c for _, c in rows]
    avg = sum(closes) / len(closes)
    out = {"평가기준일": base_day, "기간_기준일": used.isoformat(), "기간": f"{start.isoformat()} ~ {end.isoformat()}", "거래일수": len(rows), "종가합계": sum(closes), "평균": avg, "1주당_평가액": sum(closes) // len(closes),
           "첫거래일": rows[0][0], "끝거래일": rows[-1][0]}
    out["_기준일"] = {"건너뜀": base["건너뜀"], "시행령": base["시행령"], "표_밖": base["표_밖"], "그날_거래": near[-1][0] == base_day,
                     "지난날": d < kst.today()}
    if daily is not None:
        with errors.external_lookup():
            raw = [r for r in daily(ticker, start.strftime("%Y%m%d"), end.strftime("%Y%m%d")) if start.isoformat() <= r["날짜"] <= end.isoformat()]
        ev = corporate_actions(raw)
        if any(ev.values()):
            out["_변동"] = ev
            cuts = [x["날짜"] for x in ev["기준가 조정"]]
            lo = max([c for c in cuts if c <= used.isoformat()], default=None)      # 기준일 쪽 새 가격 첫날
            hi = min([c for c in cuts if c > used.isoformat()], default=None)       # 기준일 뒤 처음 바뀐 날(그 전날까지)
            if cuts:
                sub = [(dd, c) for dd, c in rows if (lo is None or dd >= lo) and (hi is None or dd < hi)]
                if sub:
                    sc = [c for _, c in sub]
                    out["_참고구간"] = {"기간": f"{sub[0][0]} ~ {sub[-1][0]}", "거래일수": len(sub), "평균": sum(sc) / len(sc), "1주당_평가액": sum(sc) // len(sc)}
    return out


def _base_day_text(day: str, used: str, bd: dict[str, Any]) -> str:
    if not bd["시행령"]:
        return "" if used == day else f". {day}은 매매가 없는 날이라 직전 거래일 {used}을 기준으로 셈"
    from .calc_deadline import table_range
    lo, hi = table_range()
    outside = f" — 공휴일 표({lo}~{hi}) 밖의 해라 토·일, 날짜가 고정된 공휴일과 그 대체공휴일만 보았으니, 그날이나 그 앞날이 설·추석·선거일 같은 공휴일인지 확인할 것" if bd["표_밖"] else ""
    if bd["건너뜀"]:
        why = ", ".join(f"{x['날짜']} {x['사유']}" for x in bd["건너뜀"])
        back = "(전일도 매매가 없는 날이라 거슬러 올라가) " if len(bd["건너뜀"]) > 1 else " "
        return f". {day}은 매매가 없는 날({why})이라 그 전일{back}{used}을 기준으로 셈" + outside
    t = ""
    if not bd["그날_거래"] and bd["지난날"]:
        t = (f". {day}에는 이 종목의 거래 자료가 없지만(거래소 휴장·거래정지 등) 시행령 제52조의2④의 매매가 없는 날"
             "(공휴일·대체공휴일·토요일)이 아니라 기준일을 옮기지 않음")
    return t + outside


def stock_price(ticker: str, day: str, mode: str = "close", fetch: Fetcher | None = None, name_lookup=None,
                daily: Callable[[str, str, str], list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    exchange = fetch is None or fetch is krx_fetcher
    if exchange and daily is None:
        memo: dict[tuple[str, str, str], list[dict[str, Any]]] = {}   # 이 조회 한 번 안에서만 쓰는 메모 — 끝나지 않은 기간도 두 번 부르지 않는다

        def daily(t: str, a: str, b: str) -> list[dict[str, Any]]:
            if (t, a, b) not in memo:
                memo[(t, a, b)] = krx_daily(t, a, b)
            return memo[(t, a, b)]

        def fetch(t: str, a: str, b: str) -> list[tuple[str, int]]:    # 시세와 같은 응답에서 기준가·상장주식수·거래량을 읽는다 — 추가 조회 없음
            return [(r["날짜"], r["종가"]) for r in daily(t, a, b) if r["종가"] is not None]
    fetch = fetch or krx_fetcher
    ticker = (ticker or "").strip().upper()
    if not (ticker.isdigit() and len(ticker) == 6):
        return errors.input_error(f"ticker='{ticker}' — 6자리 종목코드(예: 005930)만 받음. 종목명만 알면 KRX·포털에서 코드를 확인해 넣으세요")
    try:
        _d(day)
    except ValueError:
        return errors.input_error(f"day='{day}' — YYYY-MM-DD")
    def name() -> str | None:
        return (name_lookup or krx_name)(ticker) if exchange or name_lookup else None
    try:
        if mode == "close":
            r = last_close_on_or_before(ticker, day, fetch)
            if "error" in r:
                return r
            res = {"종목": ticker, "종목명": name(), **r}
            판단 = [{"항목": "용도", "결론": f"{day} 최종시세가액 {r['종가']:,}원" + (f" — 그날 거래가 없어 직전거래일 {r['거래일']} 종가" if r["직전거래일_사용"] else "") + ". 양도세 대주주 시가총액은 직전 사업연도 종료일 기준이니 그 날짜를 넣었는지 확인", "근거": "소득세법 시행령 제157조④1호(최종시세가액, 없으면 직전거래일)"}]
            return {"결과": res, "판단": 판단, "근거": "소득세법 시행령 제157조④1호", "출처": KRX_SOURCE}
        if mode == "avg_2m":
            r = two_month_average(ticker, day, fetch, daily)
            if "error" in r:
                return r
            ev, ref, bd = r.pop("_변동", None), r.pop("_참고구간", None), r.pop("_기준일")
            res = {"종목": ticker, "종목명": name(), **r}
            if ev:
                res["기간_중_변동"] = ev
            판단 = [{"항목": "용도", "결론": f"상속·증여 평가 시가 = 평가기준일 전후 각 2개월 종가 평균 {r['평균']:,.2f}원(거래일 {r['거래일수']}일) → 1주당 {r['1주당_평가액']:,}원(원 미만 버림)", "근거": "상속세 및 증여세법 제63조①1호가목, 상속세 및 증여세법 기본통칙 60-0…1"},
                  {"항목": "평가기간", "결론": f"{r['기간']} — 평가기준일을 넣어 앞뒤로 2개월씩 셈" + _base_day_text(day, r["기간_기준일"], bd),
                   "근거": ("상속세 및 증여세법 제63조①1호가목(괄호: 매매가 없는 날이면 그 전일), 시행령 제52조의2④, 서면인터넷방문상담4팀-1646(2004.10.18.)·서일46014-10598(2002.5.6.)"
                            if bd["시행령"] else "상속세 및 증여세법 제63조①1호가목, 서일46014-10598(2002.5.6.)·서면인터넷방문상담4팀-1646(2004.10.18.)")},
                  {"항목": "확인 필요", "결론": "기간 중 증자·합병 등으로 주가가 바뀐 사유가 있으면 평균 기간을 조정(영 제52조의2) — 이 도구는 조정하지 않음. 평가기준일 전후 2개월 안의 거래정지·관리종목 기간도 그대로 포함됨", "근거": "상속세 및 증여세법 시행령 제52조의2"}]
            if ev and (ev["기준가 조정"] or ev["상장주식수 변동"]):
                seen = ", ".join(f"{x['날짜']} 기준가 {x['기준가']:,}원(전날 종가 {x['전날 종가']:,}원)" for x in ev["기준가 조정"]) or "기준가 조정 없음"
                shr = ", ".join(f"{x['날짜']} {x['전']:,}→{x['후']:,}주" for x in ev["상장주식수 변동"]) or "없음"
                text = (f"기간 안에 기업행위로 보이는 변동이 있음 — 기준가 조정: {seen} / 상장주식수 변동: {shr}. 거래소 자료로는 무엇 때문인지(증자·합병·분할·병합 등) 가를 수 없음. "
                        "'증자·합병 등의 사유'로 평균이 부적당하면 영 제52조의2②의 기간(사유 발생일 다음 날부터 / 그 전일까지)으로 다시 계산할 것 — 이 도구의 평균은 조정하지 않은 전후 각 2개월 값")
                if ref:
                    text += f". 참고: 기준가 조정이 없는 구간 {ref['기간']}(거래일 {ref['거래일수']}일) 평균 {ref['평균']:,.2f}원 → 1주당 {ref['1주당_평가액']:,}원 — 기준가 조정일로 자른 구간이라 법정 기간(사유 발생일 기준)과 하루 이상 다를 수 있으니 사유 발생일을 확인한 뒤 쓸 것"
                판단.append({"항목": "확인할 것", "결론": text, "근거": "상속세 및 증여세법 제63조①1호가목 괄호, 시행령 제52조의2②"})
            if ev and ev["거래량 0"]:
                days = ev["거래량 0"]
                판단.append({"항목": "확인할 것", "결론": f"거래량 0인 날 {len(days)}일({_days(days)}) — 평균에는 그날 공표된 종가를 넣었음(거래실적 유무를 따지지 않음). "
                             "거래정지·관리종목 지정 기간이면 상장주식 평가 대상에서 빠질 수 있음(2017.2.7. 이후 평가기준일이면 시행령 제52조의2③) — 확인할 것",
                             "근거": "상속세 및 증여세법 제63조①1호가목, 시행령 제52조의2③"})
            if ev and ev.get("종가 없음"):
                days = ev["종가 없음"]
                판단.append({"항목": "확인할 것", "결론": f"거래소 자료에 종가가 없는 날 {len(days)}일({_days(days)}) — 평균에서 빠졌음. "
                             "거래정지 등으로 시세가 공표되지 않은 날인지 확인할 것(2017.2.7. 이후 평가기준일이면 시행령 제52조의2③)",
                             "근거": "상속세 및 증여세법 제63조①1호가목, 시행령 제52조의2③"})
            if r["기간"][-10:] >= kst.today().isoformat():
                판단.append({"항목": "확인 필요", "결론": f"평가기간이 아직 끝나지 않음 — {r['끝거래일']}까지의 종가만 들어간 중간값. 기간이 끝난 뒤 다시 조회", "근거": "상속세 및 증여세법 제63조①1호가목"})
            return {"결과": res, "판단": 판단, "근거": "상속세 및 증여세법 제63조①1호가목, 시행령 제52조의2", "출처": KRX_SOURCE}
        return errors.input_error(f"mode='{mode}' — close(그날 종가) | avg_2m(전후 2개월 평균)")
    except RuntimeError as e:
        return errors.with_kind({"error": str(e), "대안": "종가를 알면 stock_major_shareholder의 price(1주당 가액)나 own_mcap에 직접 넣으세요"}, errors.lookup_kind(e))
