"""입력 범위 점검 — 도구 설명에 적힌 범위 밖 값은 계산하지 않는다.

ValueError를 던지면 서버 _guard가 {"error": "입력 오류: …"}로 돌려준다(조용히 계산하지 않음).
"""
from __future__ import annotations

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime
from collections.abc import Iterable
from typing import Any, TypeGuard

from .nested_numeric_paths import ENGINE_CHECKED_PATHS, GUARDED_PATHS

YEAR_MIN, YEAR_MAX = 2016, 2026

# 지금 부른 도구가 받는 마지막 해. 쓰는 조문을 다음 해 시행본과 대조한 도구만 그 호출 동안 넓힌다(engine/verified2027.py).
_YEAR_LIMIT: ContextVar[int] = ContextVar("year_limit", default=YEAR_MAX)


def year_limit() -> int:
    return _YEAR_LIMIT.get()


@contextmanager
def years_to(last: int):
    """이 블록 안에서만 연도 상한을 last로 둔다."""
    token = _YEAR_LIMIT.set(last)
    try:
        yield
    finally:
        _YEAR_LIMIT.reset(token)


def need(ok, msg: str) -> None:
    if not ok:
        raise ValueError(msg)


def int_range(name: str, v, lo: int, hi: int, what: str = "") -> None:
    """정수 v가 lo~hi 안인지. what은 값의 뜻(예: '사업연도 월수 ')."""
    need(isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi, f"{name}={v!r} — {what}{lo}~{hi}만 받음")


def is_number(v: Any) -> TypeGuard[int | float]:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


NUMERIC_BOOL_MESSAGE = "숫자 칸에 참거짓을 넣을 수 없습니다"


class NumericBoolError(ValueError):
    """하위 호출의 숫자 칸에서 원래 입력 경로를 보존해 계산을 중단한다."""


# 공개 스키마와 엔진 모두에서 확인한 숫자 경로. 기존 전용 검사는 엔진에 맡긴다.
_NESTED_NUMERIC_PATHS = {
    name: GUARDED_PATHS.get(name, ()) + ENGINE_CHECKED_PATHS.get(name, ())
    for name in GUARDED_PATHS.keys() | ENGINE_CHECKED_PATHS.keys()
}


def input_path_tree(paths):
    tree = {}
    for path in paths:
        node = tree
        for part in re.findall(r"(?:\\\.|[^.\[\]\\])+|\[\d*\]", path):
            if part == "[]":
                part = Ellipsis
            elif part.startswith("["):
                part = int(part[1:-1])
            else:
                part = part.replace(r"\.", ".")
            node = node.setdefault(part, {})
        # 한 위치가 숫자이면서 객체의 자리일 수도 있다. 예: comparables[]와 comparables[].값.
        node[None] = True
    return tree


numeric_path_tree = input_path_tree

NESTED_NUMERIC_FIELDS = {name: numeric_path_tree(paths) for name, paths in GUARDED_PATHS.items()}

# 통합 문서 도구는 목록 외에 JSON 문자열과 한 행짜리 객체도 읽는다.
JSON_ROW_ARGUMENTS = {
    "export_workbook": ("scenarios", "sources", "extra_sheets", "key_figures"),
    "verify_workbook": ("checks",),
}


def json_row_list(value):
    """통합 문서가 지원하는 한 행 또는 JSON 목록을 참거짓 검사에서만 펼친다."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            return None  # 형식 오류는 원래 검증에서 처리한다.
    return [value] if isinstance(value, dict) else value


def nested_numeric_bool_issue(value, fields: dict, path: str = "", *, json_rows=()) -> str | None:
    """등록한 경로만 따라가서 실제 행 번호와 함께 첫 번째 참거짓 오류를 돌려준다."""
    if isinstance(value, bool) and None in fields:
        return f"{path} — {NUMERIC_BOOL_MESSAGE}"
    if isinstance(value, dict):
        keys = value if "*" in fields else fields
        for key in keys:
            if key is None or key not in value:
                continue
            children: Any = fields.get(key, fields.get("*"))
            item = json_row_list(value[key]) if key in json_rows else value[key]
            issue = nested_numeric_bool_issue(item, children, f"{path}.{key}" if path else str(key))
            if issue:
                return issue
    elif isinstance(value, (list, tuple)):
        indices: Iterable[int]
        if Ellipsis in fields:
            indices = range(len(value))
        else:
            indices = (i for i in fields if isinstance(i, int) and i < len(value))
        for i in indices:
            children = fields.get(i, fields.get(Ellipsis))
            issue = nested_numeric_bool_issue(value[i], children, f"{path}[{i}]")
            if issue:
                return issue
    return None


def numeric_bool_issue(data, fields, path: str) -> str | None:
    """엔진에서 한 행의 숫자 칸 이름만 넘기는 경우에도 같은 경로 검사를 쓴다."""
    if isinstance(data, dict):
        return nested_numeric_bool_issue(data, {field: {None: True} for field in fields}, path)
    return None


def parse_ymd(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


_ISO_HEAD = re.compile(r"\d{4}-\d{2}-\d{2}")


def ymd_error(name, value):
    return f"{name}={value!r} — YYYY-MM-DD 형식의 실제 날짜가 필요(예: 2025-03-31)"


def to_date(name: str, s) -> date:
    """YYYY-MM-DD(뒤에 시각이 붙어도 앞 10자) → date. YYYYMMDD 등 다른 꼴은 도구 입구(normalize_dates)에서 바꿔 들어온다.
    date.fromisoformat은 파이썬 3.11부터 '20250101'도 받으므로, 판마다 결과가 달라지지 않게 꼴을 먼저 본다."""
    head = str(s)[:10]
    try:
        if not _ISO_HEAD.fullmatch(head):
            raise ValueError
        return date.fromisoformat(head)
    except (TypeError, ValueError):
        raise ValueError(ymd_error(name, s)) from None


def is_ymd(value) -> bool:
    """정확히 YYYY-MM-DD이고 달력에 있는 날인지 확인한다."""
    if not isinstance(value, str) or not _ISO_HEAD.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def is_impossible_ymd(value, *, allow_time=True) -> bool:
    """YYYY-MM-DD 꼴(뒤 시각 허용)인데 달력에 없는 날(2025-02-30, 2025-13-01)인지. 꼴이 다른 값·빈 값은 False."""
    if not isinstance(value, str):
        return False
    day = value[:10] if allow_time else value
    return bool(_ISO_HEAD.fullmatch(day)) and not is_ymd(day)


class ImpossibleDateError(ValueError):
    """실제 달력에 없는 YYYY-MM-DD 입력."""


def parse_named_date(name: str, value: str, parser=date.fromisoformat) -> date:
    """기존 파서의 허용 범위를 유지하고 달력 오류에만 입력 칸 이름을 붙인다."""
    try:
        return parser(value)
    except ValueError:
        if is_impossible_ymd(value, allow_time=False):
            raise ImpossibleDateError(ymd_error(name, value)) from None
        raise


def impossible_date_issue(value, fields, path=""):
    """등록한 날짜 값과 월별 사전의 키({key})에서 첫 달력 오류의 경로를 찾는다."""
    if None in fields and is_impossible_ymd(value, allow_time=False):
        return ymd_error(path, value)
    if hasattr(type(value), "model_fields") and hasattr(value, "model_dump"):
        value = {key: getattr(value, key) for key in fields if key in type(value).model_fields}
    if isinstance(value, dict):
        if "{key}" in fields:
            for key in value:
                if is_impossible_ymd(key, allow_time=False):
                    return ymd_error(f"{path} 키", key)
        keys = value if "*" in fields else fields
        for key in keys:
            if key not in value or (key == "{key}" and "*" not in fields):
                continue
            child = fields["*"] if "*" in fields else fields[key]
            issue = impossible_date_issue(value[key], child, f"{path}.{key}" if path else key)
            if issue:
                return issue
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            child = fields.get(i, fields.get(Ellipsis))
            if child:
                issue = impossible_date_issue(item, child, f"{path}[{i}]")
                if issue:
                    return issue
    return None


# ── 날짜 문자열 정규화(도구 입구) ──
# 엔진은 날짜 문자열을 그대로 비교하거나(s >= "2021-07-01") 잘라 쓴다(s[5:7]). 그래서 YYYYMMDD·YYYY.MM.DD 같은 꼴이 들어오면
# 검증은 지나가도 값이 조용히 틀린다. 서버 _guard가 모든 도구 인자를 계산 전에 이 함수로 YYYY-MM-DD로 바꾼다.
# 날짜 자리는 이름으로 알아본다 — 인자·키 이름이 날짜를 뜻하는 것(…date·…_on·…_start·…_end·due·until·day, …일·…시기·…기한·…일자·날짜)이고
# 값이 아래 꼴과 정확히 맞을 때만 바꾼다. 연도-기수('2025-1')·연월('2025-06')·코드·금액은 꼴이 맞지 않아 그대로 둔다.
DATE_KEY = re.compile(r"(date|_on$|^on$|_start$|_end$|(^|_)due($|_)|until|^day$|일$|시기$|기한$|일자$|날짜$)", re.IGNORECASE)
_DATE_FORMS = (
    re.compile(r"(\d{4})(\d{2})(\d{2})"),                                        # 20250131
    re.compile(r"(\d{4})\s*([./-])\s*(\d{1,2})\s*\2\s*(\d{1,2})\s*\.?"),           # 2025-1-31 · 2025.01.31 · 2025. 1. 31. · 2025/01/31
    re.compile(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일"),                  # 2025년 1월 31일
)


def normalize_date_str(name: str, s: str) -> str:
    """날짜 자리의 문자열 하나를 YYYY-MM-DD로. 꼴이 맞지 않으면 그대로 돌려준다(엔진의 기존 검증이 처리).
    꼴은 맞는데 실제 날짜가 아니면(20250230) 고칠 방법을 말하는 ValueError."""
    if _ISO_HEAD.fullmatch(s):
        return s                      # 이미 YYYY-MM-DD — 실제 날짜인지는 엔진의 기존 검증이 본다(오류 문구를 바꾸지 않음)
    t = s.strip()
    for i, rx in enumerate(_DATE_FORMS):
        m = rx.fullmatch(t)
        if not m:
            continue
        g = m.groups()
        y, mo, d = (g[0], g[2], g[3]) if i == 1 else g
        try:
            return date(int(y), int(mo), int(d)).isoformat()
        except ValueError:
            raise ValueError(f"{name}={s!r} — 실제 날짜가 아님. YYYY-MM-DD 형식의 실제 날짜로 넣으세요(예: 2025-03-31)") from None
    return s


def normalize_dates(value, name: str = "", in_date: bool = False):
    """인자 값 하나를 훑어 날짜 자리의 문자열을 YYYY-MM-DD로 바꾼 사본을 돌려준다(바뀐 것이 없으면 원래 객체).
    dict는 키 이름, 목록은 바깥 이름을 이어받는다. Pydantic 모델은 필드 이름으로 본다."""
    if isinstance(value, str):
        return normalize_date_str(name, value) if in_date else value
    if isinstance(value, dict):
        out, changed = {}, False
        for k, v in value.items():
            nv = normalize_dates(v, f"{name}.{k}" if name else str(k), bool(DATE_KEY.search(str(k))))
            changed |= nv is not v
            out[k] = nv
        return out if changed else value
    if isinstance(value, (list, tuple)):
        items = [normalize_dates(v, f"{name}[{i}]", in_date) for i, v in enumerate(value)]
        if all(a is b for a, b in zip(items, value)):
            return value
        return type(value)(items) if isinstance(value, tuple) else items
    fields = getattr(type(value), "model_fields", None)
    if fields is not None and hasattr(value, "model_copy"):
        upd = {}
        for f in fields:
            v = getattr(value, f, None)
            nv = normalize_dates(v, f"{name}.{f}" if name else f, bool(DATE_KEY.search(f)))
            if nv is not v:
                upd[f] = nv
        return value.model_copy(update=upd) if upd else value
    return value


def normalize_date_args(args: dict) -> dict:
    """도구 인자 {이름: 값} 전체를 정규화한 새 dict."""
    return {k: normalize_dates(v, k, bool(DATE_KEY.search(k))) for k, v in args.items()}


def supported_year(name: str, value, max_year: int | None = None) -> None:
    """연도(int) 또는 날짜(YYYY-MM-DD)가 연도표 범위(2016~2026) 안인지.

    max_year: 그 도구가 쓰는 조문을 다음 해 시행본과 대조해 넣은 경우에만 넓힌다(engine/verified2027.py). 없으면 지금 도구의 상한(year_limit)."""
    max_year = year_limit() if max_year is None else max_year
    y = value if isinstance(value, int) and not isinstance(value, bool) else to_date(name, value).year
    if not YEAR_MIN <= y <= max_year:
        from .errors import OutOfRange
        raise OutOfRange(f"{name}={value} — {YEAR_MIN}~{max_year}만 지원(연도표 없는 해는 계산하지 않음)")
