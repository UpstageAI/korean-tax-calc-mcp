"""계산 MCP의 전송, 한국 시계, 시행본 목록 캐시를 공용 법령 조회에 연결한다."""
import urllib.request
from functools import lru_cache
from urllib.parse import parse_qsl, quote, urlencode

from ... import kst
from ...lawcore import calls, runtime, source
from ...lawcore.law_text import as_list
from ...security import bounded_read


@calls.counts_own_attempts
def _open_request(request, *, site, ctx):
    calls.attempt(site, request)
    with urllib.request.urlopen(request, context=ctx, timeout=20) as response:
        return bounded_read(response)


class _CalcSource:
    @staticmethod
    def get(path, query):
        from .law import _get

        params = dict(parse_qsl(query, keep_blank_values=True))
        if params.get("target") != "eflaw" or "page" not in params or "query" not in params:
            return _get(path, query)

        # 계산기의 기준 출력은 nw 구분 없이 받은 첫 페이지의 정확한 법령명에 한정된다.
        del params["page"]
        params.pop("nw", None)
        data = _get(path, urlencode(params, quote_via=quote, safe="/"))
        rows = as_list(data.get("LawSearch", {}).get("law"))
        return {"LawSearch": {"law": [v for v in rows if v.get("법령명한글") == params["query"]]}}


def _cache(*, maxsize):
    def decorate(fn):
        # 시행본 목록만 재사용한다. 조문은 같은 판이어도 현재 인증·응답을 확인한다.
        return lru_cache(maxsize=maxsize if fn.__name__ == "_versions" else 0)(fn)

    return decorate


def configure(no_key, mask):
    runtime.configure(runtime.Runtime(open_request=_open_request, ttl_cache=_cache, no_key=no_key, mask=mask))
    source.configure(factory=_CalcSource, default_clock=kst)

    # 엔진은 import 시점에 캐시 장식자를 확정한다.
    from ...lawcore import edition, text

    return edition, text
