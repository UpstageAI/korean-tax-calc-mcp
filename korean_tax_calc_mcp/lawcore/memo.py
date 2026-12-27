"""한 도구 호출과 그 하위 작업에서 받은 법제처 JSON을 공유한다."""
from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from contextvars import ContextVar
from operator import itemgetter
from threading import Condition, Lock
from typing import TYPE_CHECKING
from urllib.parse import parse_qsl

if TYPE_CHECKING:
    from .source import Source

PUBLIC_NAMES = ("request_scope", "in_request", "received")

_Key = tuple[int, str, tuple[tuple[str, str], ...]]
_Wait = Callable[[Future[str | None]], str | None]


class _Memo:
    def __init__(self, wait: _Wait):
        self.wait = wait
        self.lock = Lock()
        self.entries: dict[_Key, Future[str | None]] = {}
        self.arrived = Condition(self.lock)
        self.decoded: dict[_Key, dict] = {}
        # 호출 중 조회원을 교체해도 기존 객체의 id를 새 조회원이 재사용하지 않는다.
        self.sources: dict[int, Source] = {}

    def discard(self, key: _Key) -> None:
        with self.arrived:
            del self.entries[key]
            self.arrived.notify_all()


_active: ContextVar[_Memo | None] = ContextVar("law_request_memo", default=None)


def in_request() -> bool:
    return _active.get() is not None


@contextmanager
def request_scope(*, wait: _Wait = Future.result) -> Iterator[None]:
    """도구 진입점에서 열고, 작업 스레드에는 호출자의 contextvars를 전달한다."""
    token = _active.set(_Memo(wait))
    try:
        yield
    finally:
        _active.reset(token)


# 성공한 검색의 빈 목록은 재사용한다. HTTP 200으로 온 오류 안내는 제외한다.
_RESULT_FIELDS = {
    "LawSearch": {"totalCnt", "law"}, "AdmRulSearch": {"totalCnt", "admrul"},
    "PrecSearch": {"totalCnt", "prec"}, "ExpcSearch": {"totalCnt", "expc"},
    "Decc": {"totalCnt", "decc"}, "LspttnThdCmpLawXService": {"위임조문삼단비교"},
    "법령": {"기본정보", "조문", "조문내용", "부칙", "별표"}, "Law": {"JoSection"},
    "AdmRulService": {"행정규칙기본정보", "조문내용", "부칙"},
    "SpecialDeccService": {"사건명", "주문", "재결요지"},
    "PrecService": {"사건번호", "판례내용"}, "ExpcService": {"안건번호", "회답"},
}


def _successful(body: dict) -> bool:
    if not isinstance(body, dict) or len(body) != 1:
        return False
    name, data = next(iter(body.items()))
    if not isinstance(data, dict) or _RESULT_FIELDS.get(name, set()).isdisjoint(data):
        return False
    status = {k.lower(): v for k, v in data.items() if k.isascii()}
    if any(k in data for k in ("오류", "에러")) or any(k.startswith("error") for k in status):
        return False
    if "resultcode" in status or "resultmsg" in status:
        return str(status.get("resultcode", "")).lower() in ("0", "00", "0000", "success", "info-000")
    return True


def _key(reader: Source, path: str, query: str) -> _Key:
    # 인증 정보는 조회원이 전송할 때 붙인다. 같은 이름이 반복된 인자의 순서는 보존한다.
    # 잘못된 UTF-8 바이트도 서로 다른 키가 되도록 surrogateescape로 푼다.
    pairs = tuple(sorted(parse_qsl(query, keep_blank_values=True, errors="surrogateescape"), key=itemgetter(0)))
    return id(reader), path, pairs


def received(reader: Source, path: str, query: str) -> dict | None:
    """현재 호출에서 이미 받은 성공 응답. 공유하는 반환 객체와 그 안의 값은 수정하면 안 된다."""
    memo = _active.get()
    if memo is None:
        return None
    key = _key(reader, path, query)
    with memo.lock:
        if key in memo.decoded:
            return memo.decoded[key]
        future = memo.entries.get(key)
        if future is None or not future.done():
            return None
        snapshot = future.result()
        if snapshot is None:
            return None
    body = json.loads(snapshot)
    with memo.lock:
        return memo.decoded.setdefault(key, body)


def get(reader: Source, path: str, query: str) -> dict:
    memo = _active.get()
    if memo is None:
        return reader.get(path, query)
    key = _key(reader, path, query)
    with memo.lock:
        memo.sources[id(reader)] = reader
        future = memo.entries.get(key)
        owner = future is None
        if future is None:
            future = memo.entries[key] = Future()
    if not owner:
        shared = memo.wait(future)
        if shared is None:  # JSON으로 옮길 수 없는 응답은 공유하지 않고 각자 받는다.
            return reader.get(path, query)
        # 응답을 수정하는 호출자에게도 원본과 독립된 사본을 준다.
        return json.loads(shared)

    try:
        body = reader.get(path, query)
        try:
            snapshot: str | None = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError):
            snapshot = None
        reusable = snapshot is not None and _successful(body)
    except BaseException as error:
        memo.discard(key)
        future.set_exception(error)
        raise

    if not reusable:
        memo.discard(key)
    # Future의 완료 콜백은 다른 조회를 할 수 있으므로 잠금 밖에서 부른다.
    future.set_result(snapshot)
    if reusable:
        with memo.arrived:
            memo.arrived.notify_all()
    return body
