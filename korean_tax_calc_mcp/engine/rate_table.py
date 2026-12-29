"""시행일·적용 연도표. 이름은 data/rates/{묶음}.json 안의 '묶음.항목'으로 지정한다.

basis는 기존 호출자가 사용하는 기준(예: 창업일), kind는 year 또는 date다.
rows는 적용 시작(start)을 포함하는 오름차순이며 각 행은 완전한 value와 source를 갖는다.
마지막 행은 through(포함)까지 유효하다. through가 없으면 끝을 제한하지 않는다.
원 단위 정수는 JSON 정수, Decimal은 {"decimal": "0.10"}으로 쓴다.
기존 float나 문자열을 받는 계산은 해당 JSON 타입 그대로 쓴다.
"""
from bisect import bisect_right
from copy import deepcopy
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import lru_cache
from importlib.resources import files
import json
from operator import attrgetter
from typing import Any, cast


@dataclass(frozen=True)
class RateRow:
    start: Any  # kind가 year면 int, date면 date — 표마다 다르므로 호출자가 안다
    value: Any
    source: str


def _decode_value(obj):
    if obj.keys() == {"decimal"}:
        if not isinstance(obj["decimal"], str):
            raise ValueError("decimal 값은 십진 문자열이어야 함")
        return Decimal(obj["decimal"])
    return obj


@lru_cache(maxsize=None)
def _load(group):
    if not group.isidentifier():
        raise ValueError(group)
    path = files("korean_tax_calc_mcp") / "data" / "rates" / (group + ".json")
    return json.loads(path.read_text(encoding="utf-8"), object_hook=_decode_value)


@lru_cache(maxsize=None)
def _series(name):
    group, item = name.split(".", 1)
    spec = _load(group)[item]
    as_date = spec["kind"] == "date"
    rows = tuple(RateRow(date.fromisoformat(r["start"]) if as_date else r["start"],
                         r["value"], r["source"]) for r in spec["rows"])
    end = spec.get("through")
    return rows, date.fromisoformat(end) if as_date and end is not None else end


def rate_names(group: str) -> tuple[str, ...]:
    """묶음에 실린 항목 이름을 파일 순서대로 돌려준다."""
    return tuple(f"{group}.{item}" for item in _load(group))


def rate_rows(name: str) -> tuple[RateRow, ...]:
    """호환용 상수 등을 만들 때 쓰는 전체 행. 반환값을 고쳐도 원표에 영향이 없다."""
    return deepcopy(_series(name)[0])


def select_rate(name: str, at: int | date) -> RateRow | None:
    """start ≤ 기준값인 마지막 행. 지원 범위 밖은 None으로 돌려 호출자가 기존 오류를 처리한다."""
    rows, end = _series(name)
    if isinstance(at, bool) or not isinstance(at, type(rows[0].start)):
        raise TypeError(f"{name}: {type(rows[0].start).__name__} 기준값 필요")
    if end is not None and at > end:
        return None
    index = bisect_right(rows, at, key=attrgetter("start")) - 1
    return deepcopy(rows[index]) if index >= 0 else None


def known_rate(name: str, at: int | date) -> RateRow:
    """select_rate와 같되, 호출자가 지원 범위 안임을 이미 보장한 자리용(타입 검사에만 쓰임, 동작은 select_rate와 같다)."""
    return cast(RateRow, select_rate(name, at))


def rate_bounds(name: str) -> tuple[Any, Any]:
    """호환용 범위 상수에 쓸 첫 start와 through(포함). 끝 제한이 없으면 None."""
    rows, through = _series(name)
    return rows[0].start, through


def rate_row_from_first(name: str, at: int | date) -> RateRow:
    """하한 검사 없이 종전 값을 적용하던 계산용. 첫 행보다 앞서면 첫 값을 쓴다."""
    rows, end = _series(name)
    if end is not None:
        raise ValueError(f"{name}: 종료 기한이 있는 표")
    row = select_rate(name, at)
    return row if row is not None else deepcopy(rows[0])


def rate_applies(name: str, at: int | date) -> bool:
    """적용 여부 표에서 true인 구간만 적용한다. 범위 밖이나 false인 행은 제외한다."""
    row = select_rate(name, at)
    return row is not None and row.value is True


def rate_years(name: str) -> range:
    """끝 연도가 정해진 연도표의 지원 연도. 연도별 상수와 범위 검사에 쓴다."""
    rows, end = _series(name)
    if type(rows[0].start) is not int or end is None:
        raise ValueError(f"{name}: 끝 연도가 있는 연도표 필요")
    return range(rows[0].start, end + 1)


def year_values(name: str) -> dict[int, Any]:
    """끝이 정해진 연도표를 기존 모듈 상수용 연도별 사전으로 펼친다."""
    first, last = rate_bounds(name)
    if not isinstance(first, int) or not isinstance(last, int):
        raise ValueError(f"{name}: 지원 끝이 있는 연도표 필요")
    return {year: known_rate(name, year).value for year in range(first, last + 1)}
