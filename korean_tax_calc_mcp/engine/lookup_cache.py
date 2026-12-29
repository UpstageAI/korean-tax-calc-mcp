"""외부 조회(거래소 시세·법제처 조문·브이월드 공시가격) 결과를 프로세스 안 메모리에만 잠시 기억한다 — 같은 대상을 다시 받지 않게.

- 수명: 환경변수 KTC_CACHE_TTL(초, 기본 86400 = 24시간). 0 이하면 기억하지 않는다(캐시 끔). 부를 때마다 읽는다.
- 크기: 캐시마다 상한, 넘으면 가장 오래 쓰지 않은 것부터 버린다.
- 스레드 안전: 잠금 안에서 고치고, 같은 키를 동시에 부르면 한 스레드만 받고 나머지는 그 결과를 쓴다.
- 무엇을 기억할지는 부르는 쪽이 정한다(load가 (값, 기억할지)를 돌려줌) — 실패·빈 결과·끝나지 않은 기간은 기억하지 않는다.
- 디스크에 쓰지 않는다. 키에는 조회 대상(종목·기간, 법령명, PNU·연도 등)만 넣고 인증키는 넣지 않는다.
작성 Claude 2026-12-29."""
from __future__ import annotations

import os
import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Hashable, Iterator

DEFAULT_TTL = 86400
_clock: Callable[[], float] = time.monotonic     # 시험은 이 시계를 바꿔 끼운다
_MISS = object()


def ttl_seconds() -> float:
    """KTC_CACHE_TTL(초). 비었거나 숫자가 아니면 기본 24시간, 0 이하면 캐시 끔."""
    raw = (os.environ.get("KTC_CACHE_TTL") or "").strip()
    if not raw:
        return DEFAULT_TTL
    try:
        return float(raw)
    except ValueError:
        return DEFAULT_TTL


class TTLCache:
    """수명·상한이 있는 메모리 캐시. dict처럼 `key in c`, `c.get(key)`, `c[key] = v`, `c.clear()`, `len(c)`를 쓸 수 있다."""

    def __init__(self, name: str, maxsize: int):
        self.name = name
        self.maxsize = maxsize
        self._data: OrderedDict[Hashable, tuple[Any, float]] = OrderedDict()
        self._lock = threading.Lock()
        self._inflight: dict[Hashable, threading.Lock] = {}

    # ── 읽기 ──
    def _live(self, key: Hashable) -> Any:
        """잠금 안에서 부른다. 수명이 지난 것은 지운다. 캐시를 끄면(KTC_CACHE_TTL 0 이하) 이미 든 것도 쓰지 않는다."""
        if ttl_seconds() <= 0:
            return _MISS
        hit = self._data.get(key)
        if hit is None:
            return _MISS
        if _clock() >= hit[1]:
            del self._data[key]
            return _MISS
        self._data.move_to_end(key)
        return hit[0]

    def get(self, key: Hashable, default: Any = None) -> Any:
        with self._lock:
            v = self._live(key)
        return default if v is _MISS else v

    def __contains__(self, key: object) -> bool:
        with self._lock:
            return self._live(key) is not _MISS     # type: ignore[arg-type]

    def __len__(self) -> int:
        if ttl_seconds() <= 0:
            return 0
        with self._lock:
            now = _clock()
            return sum(1 for _, exp in self._data.values() if now < exp)

    def items(self) -> Iterator[tuple[Hashable, Any]]:
        """살아 있는 (키, 값)의 사본 — 잠금 밖에서 훑어도 된다."""
        if ttl_seconds() <= 0:
            return iter([])
        with self._lock:
            now = _clock()
            snap = [(k, v) for k, (v, exp) in self._data.items() if now < exp]
        return iter(snap)

    # ── 쓰기 ──
    def _put(self, key: Hashable, value: Any) -> None:
        ttl = ttl_seconds()
        if ttl <= 0:
            return
        self._data[key] = (value, _clock() + ttl)
        self._data.move_to_end(key)
        while len(self._data) > self.maxsize:
            self._data.popitem(last=False)

    def __setitem__(self, key: Hashable, value: Any) -> None:
        with self._lock:
            self._put(key, value)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self._inflight.clear()

    cache_clear = clear     # functools.lru_cache와 같은 이름

    def get_or_load(self, key: Hashable, load: Callable[[], tuple[Any, bool]]) -> Any:
        """기억한 값이 있으면 그것, 없으면 load() 한 번. load는 (값, 기억할지)를 돌려준다.
        같은 키를 동시에 부르면 먼저 온 스레드만 load하고, 기억되지 않았으면(실패·빈 결과) 기다린 스레드가 다시 부른다.
        예외는 기억하지 않고 그대로 올린다."""
        if ttl_seconds() <= 0:
            return load()[0]
        with self._lock:
            v = self._live(key)
            if v is not _MISS:
                return v
            key_lock = self._inflight.setdefault(key, threading.Lock())
        with key_lock:
            with self._lock:
                v = self._live(key)
                if v is not _MISS:
                    return v
            try:
                value, keep = load()
                if keep:
                    with self._lock:
                        self._put(key, value)
                return value
            finally:
                with self._lock:
                    if self._inflight.get(key) is key_lock:
                        del self._inflight[key]
