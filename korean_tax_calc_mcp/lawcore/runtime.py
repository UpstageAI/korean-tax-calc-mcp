"""호스트는 엔진 모듈을 import하기 전에 configure(runtime)를 호출한다.

엔진은 import할 때 캐시와 검색표를 만든다. 등록을 생략하면 캐시를 쓰지 않는
함수와 빈 검색표가 확정되고, 이후에는 configure로 바꿀 수 없다.
"""
from __future__ import annotations

import time
from contextlib import nullcontext
from dataclasses import dataclass, field
from functools import lru_cache, partial
from typing import Callable, Protocol
from urllib.error import URLError

from . import source


class NoKey(RuntimeError):
    pass


def _no_transport(request, **options):
    raise RuntimeError("법령 전송 함수를 등록하세요")


def _inline(job):
    try:
        result = job(), None
    except Exception as error:
        result = None, error
    return lambda: result


def _batch(fn, items):
    return [_inline(partial(fn, item))() for item in items]


def _uncached(*, maxsize):
    return lru_cache(maxsize=0)


@dataclass(frozen=True)
class Profile:
    """조회 대상·검색 어휘·분야별 안내 문구."""
    default_laws: tuple = ()
    extra_laws: dict = field(default_factory=dict)
    concepts: dict = field(default_factory=dict)
    application_pattern: str = r"(?:부터\s*적용한다|종전의\s*규정에\s*따른다)"
    addenda_guide: str = "이 조를 언급한 적용례와 일반 적용례를 확인하세요."
    event_guide: str = "사건 일자 전후의 적용례와 경과조치를 확인하세요."
    history_hint: str = "더 이전 판과 개정 부칙의 적용례를 확인하세요."
    addenda_lookup: str = "원문 위치에서 해당 시행본의 부칙과 공포번호를 확인하세요."
    prior_addenda_hint: str = "없음 — 해당 개정의 일반 적용례를 확인하세요."
    appendix_lookup: str = "별표 번호를 지정해 본문을 조회하세요."
    find_key_error: str = "법제처 조회 인증 정보가 없습니다."
    find_key_hint: str = "법제처 조회 인증 정보를 확인하세요."
    law_name_hint: str = "법령 정식 명칭을 확인하세요."
    english_key_error: str = "No official English translation found. Check access to English laws."
    date_rules: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Runtime:
    """start_job(job)의 반환값은 호출하면 (값, 예외)를 주는 대기 함수다.

    job_scope(workers)는 한 묶음의 자원 수명을 정한다. batch는 입력 순서대로
    (값, 예외)를 반환한다. ttl_cache에는 수명을 정한 장식자 공장을 넘긴다.
    엔진은 mask(text)로 오류 문구를 가린다.
    DrfSource와 함수를 공유하려면 mask(raw, literal=False)도 받을 수 있어야 한다.
    """
    open_request: Callable = _no_transport
    monotonic: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    start_job: Callable = _inline
    job_scope: Callable = nullcontext
    batch: Callable = _batch
    max_concurrent: int = 1
    ttl_cache: Callable = _uncached
    interrupted: tuple[type[Exception], ...] = ()
    request_errors: tuple[type[Exception], ...] = (URLError,)
    no_key: type[Exception] = NoKey
    mask: Callable = str
    profile: Profile = field(default_factory=Profile)
    remaining: Callable[[], float | None] = lambda: None
    start_timed_job: Callable = lambda seconds, job: _inline(job)


active = Runtime()
_configured = False
_bound = False


class _Clearable(Protocol):
    def cache_clear(self) -> None: ...


_caches: list[_Clearable] = []


def configure(runtime: Runtime):
    global active, _configured
    if _bound:
        raise RuntimeError("법령 엔진을 불러오기 전에 런타임을 등록하세요")
    active = runtime
    _configured = True


def is_configured() -> bool:
    """호스트가 configure를 호출했으면 빈 검색표를 넘긴 경우에도 참이다."""
    return _configured


def bind() -> Runtime:
    """모듈이 캐시나 검색표를 만들 때 사용할 설정을 확정한다."""
    global _bound
    _bound = True
    return active


def cached(*, maxsize):
    decorate = bind().ttl_cache(maxsize=maxsize)

    def register(fn):
        wrapped = decorate(fn)
        _caches.append(wrapped)
        return wrapped

    return register


def clear_caches():
    """조회원·시계에 의존하는 모든 엔진 캐시를 한 번씩 비운다."""
    for cached_fn in _caches:
        cached_fn.cache_clear()


def job_result(wait):
    value, error = wait()
    if error is not None:
        raise error
    return value


source.on_change(clear_caches)
