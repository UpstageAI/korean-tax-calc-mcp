"""계산 MCP의 전송, 한국 시계, 시행본 목록 캐시를 공용 법령 조회에 연결한다."""
import urllib.request
from contextvars import ContextVar
from functools import lru_cache, update_wrapper
from urllib.parse import parse_qsl, quote, urlencode

from ... import kst
from ...engine.lookup_cache import TTLCache
from ...lawcore import calls, runtime, source
from ...lawcore.law_text import as_list
from ...security import bounded_read

# 지금 실행 중인 기억 대상 함수들의 '실패 표시'(바깥부터 안쪽 순). 법제처 응답이 실패·모양 이상이면 모두에 표시해 기억하지 않는다.
_OPEN: ContextVar[tuple[list, ...]] = ContextVar("calc_law_cache_frames", default=())


def _mark_failed():
    for frame in _OPEN.get():
        frame[0] = True


def _received_ok(body):
    """법제처가 결과를 준 응답인지 — 키 오류·실패 안내(HTTP 200으로 오는 것 포함)·모양 이상이면 거짓."""
    if not isinstance(body, dict) or len(body) != 1:
        return False
    data = next(iter(body.values()))
    if not isinstance(data, dict) or any(k in data for k in ("오류", "에러")):
        return False
    status = {k.lower(): v for k, v in data.items() if isinstance(k, str) and k.isascii()}
    if any(k.startswith("error") for k in status):
        return False
    if "resultcode" in status or "resultmsg" in status:
        return str(status.get("resultcode", "")).lower() in ("0", "00", "0000", "success", "info-000")
    return True


@calls.counts_own_attempts
def _open_request(request, *, site, ctx):
    calls.attempt(site, request)
    with urllib.request.urlopen(request, context=ctx, timeout=20) as response:
        return bounded_read(response)


class _CalcSource:
    @staticmethod
    def get(path, query):
        try:
            return _CalcSource._get(path, query)
        except BaseException:
            _mark_failed()
            raise

    @staticmethod
    def _get(path, query):
        from .law import _get

        params = dict(parse_qsl(query, keep_blank_values=True))
        if params.get("target") != "eflaw" or "page" not in params or "query" not in params:
            data = _get(path, query)
            if not _received_ok(data):
                _mark_failed()
            return data

        # 계산기의 기준 출력은 nw 구분 없이 받은 첫 페이지의 정확한 법령명에 한정된다.
        del params["page"]
        params.pop("nw", None)
        data = _get(path, urlencode(params, quote_via=quote, safe="/"))
        if not _received_ok(data):
            _mark_failed()
        rows = as_list(data.get("LawSearch", {}).get("law"))
        return {"LawSearch": {"law": [v for v in rows if v.get("법령명한글") == params["query"]]}}


# 호출을 넘어 기억하는 함수. 시행본 목록만 — 조문 본문(_jo 등)은 같은 판이어도 매번 받아 현재 인증을 확인한다(기존 시험이 지키는 동작).
_REMEMBER = frozenset({"_versions"})


def _remember_success(fn, maxsize):
    """성공한 결과만 수명(KTC_CACHE_TTL, 기본 24시간) 동안 기억한다. 키 없음·키 오류·HTTP 실패·응답 모양 이상·예외·빈 결과는 기억하지 않아
    다음 호출에서 다시 묻는다. 키는 함수 인자(법령명 등)뿐 — 인증키는 전송할 때 붙으므로 들어가지 않는다.
    시행본 목록은 기준일과 무관한 전체 목록이라, 날짜가 바뀌면 version()이 같은 목록에서 그날 시행본을 다시 고른다."""
    cache = TTLCache(f"조문.{fn.__name__}", maxsize=maxsize)

    def wrapper(*args, **kwargs):
        def load():
            frame = [False]
            token = _OPEN.set(_OPEN.get() + (frame,))
            try:
                value = fn(*args, **kwargs)
            finally:
                _OPEN.reset(token)
            return value, not frame[0] and bool(value)
        return cache.get_or_load((args, tuple(sorted(kwargs.items()))), load)

    update_wrapper(wrapper, fn)
    wrapper.cache_clear = cache.clear
    wrapper.cache = cache
    return wrapper


def _cache(*, maxsize):
    def decorate(fn):
        if fn.__name__ in _REMEMBER:
            return _remember_success(fn, maxsize)
        return lru_cache(maxsize=0)(fn)

    return decorate


def configure(no_key, mask):
    runtime.configure(runtime.Runtime(open_request=_open_request, ttl_cache=_cache, no_key=no_key, mask=mask))
    source.configure(factory=_CalcSource, default_clock=kst)

    # 엔진은 import 시점에 캐시 장식자를 확정한다.
    from ...lawcore import edition, text

    return edition, text
