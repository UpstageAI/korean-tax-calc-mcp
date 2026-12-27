"""법제처 DRF 응답과 한국 날짜를 공급한다. HTTP 전송과 인증 정보는 호출자가 정한다."""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from email.message import Message
from operator import itemgetter
from threading import RLock
from typing import Callable, Protocol, TypedDict
from urllib.parse import parse_qsl

from . import calls, memo


PUBLIC_NAMES = ("get_response", "received_response", "valid_document")


class Source(Protocol):
    def get(self, path: str, query: str) -> dict: ...


class Clock(Protocol):
    def today(self) -> date: ...


def _day(value):
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}(-?)[0-9]{2}\1[0-9]{2}", value):
        try:
            return datetime.strptime(value.replace("-", ""), "%Y%m%d").date()
        except ValueError:
            pass
    raise ValueError("유효한 날짜를 YYYYMMDD 또는 YYYY-MM-DD 형식으로 입력하세요")


class SystemClock:
    """기본값은 환경변수를 생성 때 한 번 읽고 잘못된 날짜를 거부한다."""
    def __init__(self, env_name: str | None = None, *, read_each_time: bool = False,
                 ignore_invalid: bool = False, parse_date: Callable[[str], date] = _day,
                 now: Callable[[], datetime] | None = None):
        self._env_name = env_name
        self._read_each_time = read_each_time
        self._ignore_invalid = ignore_invalid
        self._parse_date = parse_date
        self._now = now
        self._fixed = None if read_each_time else self._read()

    def _read(self):
        value = (os.environ.get(self._env_name) or "").strip() if self._env_name is not None else ""
        if value:
            try:
                return self._parse_date(value)
            except ValueError as error:
                if not self._ignore_invalid:
                    raise ValueError(f"{self._env_name}: {error}") from None
        return None

    def today(self) -> date:
        fixed = self._read() if self._read_each_time else self._fixed
        if fixed is not None:
            return fixed
        korea = timezone(timedelta(hours=9))
        return (self._now().astimezone(korea) if self._now else datetime.now(korea)).date()


class FixedClock:
    def __init__(self, day: date | str):
        self._day = _day(day)

    def today(self) -> date:
        return self._day


class DrfSource:
    """request는 바이트를 반환한다. 전송 계층에서 이미 정리한 예외는 그대로 전달할 수 있다.

    mask는 호스트가 따로 넘긴다. 오류에는 mask(text), JSON 해석 전에는
    mask(raw, literal=False)를 호출한다. 두 꼴을 받으면 엔진과 같은 함수를 써도 된다.
    """
    passthrough_errors = ()

    def __init__(self, *, request=None, oc, base, ctx=None, mask=None, scrub=None, user_agent=None):
        if request is None:
            from .runtime import active
            request = active.open_request
        self.request = request
        self.oc = oc
        self.base = base
        self.ctx = ctx
        self.mask = mask
        self.scrub = scrub
        self.user_agent = user_agent

    def get(self, path: str, query: str) -> dict:
        oc = self.oc() if callable(self.oc) else self.oc
        url = f"{self.base}/{path}?OC={oc}&type=JSON&{query}"
        headers = {"User-Agent": self.user_agent} if self.user_agent else {}
        try:
            req = urllib.request.Request(url, headers=headers)
            if getattr(self.request, "lawcore_counts_attempts", False) is not True:
                calls.attempt("law", req)
            raw = self.request(req, site="law", ctx=self.ctx)
        except calls.CallBudgetExceeded:
            raise
        except self.passthrough_errors:
            raise
        except urllib.error.URLError as error:
            message = self.mask(str(error)) if self.mask else str(error)
            if isinstance(error, urllib.error.HTTPError):
                location = self.mask(error.url) if self.mask else error.url
                raise urllib.error.HTTPError(location, error.code, message, Message(), None) from None
            raise urllib.error.URLError(message) from None
        except Exception as error:
            raise RuntimeError(self.mask(str(error)) if self.mask else str(error)) from None
        if isinstance(raw, (bytes, bytearray)):
            raw = bytes(raw).decode(json.detect_encoding(raw), "surrogatepass")
        data = json.loads(self.mask(raw, literal=False) if self.mask else raw)
        return self.scrub(data) if self.scrub else data


class RecordedSource:
    def __init__(self, responses=None, *, handler=None, strict=True):
        self.responses = dict(responses or {})
        self.handler = handler
        self.strict = strict
        self.calls = []

    @staticmethod
    def key(path, query):
        pairs = ((k, v) for k, v in parse_qsl(query, keep_blank_values=True)
                 if k.lower() not in ("oc", "type"))
        return path + "?" + "&".join(f"{k}={v}" for k, v in sorted(pairs, key=itemgetter(0)))

    def get(self, path: str, query: str) -> dict:
        self.calls.append((path, query))
        key = self.key(path, query)
        if key in self.responses:
            result = self.responses[key]
        elif self.handler is not None:
            result = self.handler(path, query)
        elif self.strict:
            raise LookupError(f"기록 응답 없음: {key}")
        else:
            return {}
        if isinstance(result, BaseException):
            raise result
        return result


class _DefaultSource:
    """이전 조회원도 돌려줄 수 있게 공장의 실행을 첫 조회까지 미룬다."""
    def __init__(self, factory: Callable[[], Source] | None):
        self.factory = factory
        self.instance: Source | None = None

    def resolve(self) -> Source:
        with _state["lock"]:
            if self.instance is None:
                if self.factory is None:
                    raise RuntimeError("기본 법제처 조회원 공장을 등록하세요")
                self.instance = self.factory()
            return self.instance

    def get(self, path: str, query: str) -> dict:
        return self.resolve().get(path, query)


class _RequiredState(TypedDict):
    lock: RLock
    source: Source
    clock: Clock
    callbacks: list[Callable[[], None]]


class _State(_RequiredState, total=False):
    defaults: tuple[_DefaultSource, Clock]


_state: _State = dict(lock=RLock(), source=_DefaultSource(None), clock=SystemClock(), callbacks=[])


def configure(factory: Callable[[], Source], default_clock: Clock) -> None:
    """호스트가 시작할 때 기본 조회원 공장과 시계를 등록한다."""
    default = _DefaultSource(factory)
    with _state["lock"]:
        _state["defaults"] = default, default_clock
        install(source=default, clock=default_clock)


def using_defaults() -> bool:
    """기본 조회원·시계의 영구 저장분을 읽거나 쓸 수 있는지 확인한다."""
    with _state["lock"]:
        if "defaults" not in _state:
            return False
        default, default_clock = _state["defaults"]
        current = _state["source"]
        return _state["clock"] is default_clock and (current is default or current is default.instance)


def source() -> Source:
    with _state["lock"]:
        current = _state["source"]
        if isinstance(current, _DefaultSource):
            current = _state["source"] = current.resolve()
        return current


def get_response(path: str, query: str) -> dict:
    """도구 호출 중에는 같은 조회원에서 받은 법제처 JSON을 재사용한다."""
    return memo.get(source(), path, query)


def valid_document(document: dict) -> bool:
    return memo._successful({"법령": document})


def received_response(path: str, query: str, *, reader: Source | None = None) -> dict | None:
    return memo.received(source() if reader is None else reader, path, query)


def clock() -> Clock:
    with _state["lock"]:
        return _state["clock"]


def install(*, source: Source | None = None, clock: Clock | None = None) -> tuple[Source, Clock]:
    """지정한 객체만 바꾸고 이전 (조회원, 시계)를 돌려준다."""
    with _state["lock"]:
        old = _state["source"], _state["clock"]
        if source is not None:
            _state["source"] = source
        if clock is not None:
            _state["clock"] = clock
        if _state["source"] is not old[0] or _state["clock"] is not old[1]:
            for callback in _state["callbacks"]:
                callback()
        return old


@contextmanager
def use(*, source=None, clock=None):
    old_source, old_clock = install(source=source, clock=clock)
    try:
        yield
    finally:
        install(source=old_source if source is not None else None,
                clock=old_clock if clock is not None else None)


def on_change(callback: Callable[[], None]):
    with _state["lock"]:
        _state["callbacks"].append(callback)
