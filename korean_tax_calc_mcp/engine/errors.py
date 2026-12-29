"""계산을 멈춘 이유. 공개 응답에는 기존 칸 뒤에 종류 하나를 붙인다."""

import http.client
from contextlib import contextmanager
from urllib.error import HTTPError, URLError


ERROR_KIND = "오류 종류"
INPUT, OUT_OF_RANGE, LOOKUP_FAILED, TIMED_OUT = "입력", "범위 밖", "조회 실패", "시간 초과"
ERROR_KINDS = (INPUT, OUT_OF_RANGE, LOOKUP_FAILED, TIMED_OUT)


class OutOfRange(ValueError):
    """이 도구가 계산하지 않는 연도·시점·사례."""


class NoYearTable(OutOfRange):
    """해당 연도·과세기간의 연도표가 없어 추정 계산을 멈춤."""


class MissingRate(NoYearTable):
    """이율을 직접 넣으면 같은 연도도 계산할 수 있다."""


class RangeProblem(str):
    """여러 문제를 모을 때 지원 범위 검사에서 나온 문장임을 보존한다."""


def _plausible_year(year):
    """연도로 읽을 수 있는 정수인지 — -1·0·20 같은 값은 지원 범위 밖이 아니라 잘못 넣은 값(입력)."""
    return type(year) is int and 1900 <= year <= 2100


def year_kind(year):
    """지원 연도 검사에서 연도다운 정수는 범위 밖, 누락·형식 오류·연도가 아닌 수는 입력."""
    return OUT_OF_RANGE if _plausible_year(year) else INPUT


def year_problem(year, message):
    return RangeProblem(message) if _plausible_year(year) else message


def problem_text(exc, message=None):
    text = str(exc) if message is None else message
    return RangeProblem(text) if exception_kind(exc) == OUT_OF_RANGE else text


def require_range(ok, message):
    if not ok:
        raise OutOfRange(message)


def require_year(ok, year, message):
    if not ok:
        if _plausible_year(year):
            raise OutOfRange(message)
        raise ValueError(message)


def exception_kind(exc):
    if isinstance(exc, MissingRate):
        return INPUT
    if isinstance(exc, OutOfRange):
        return OUT_OF_RANGE
    if hasattr(exc, "lookup_error_kind"):
        return exc.lookup_error_kind
    if isinstance(exc, LookupFailure):
        return exc.kind
    if isinstance(exc, (TimeoutError, URLError, ConnectionError, http.client.HTTPException)):
        return lookup_kind(exc)
    if isinstance(exc, OSError) and not isinstance(exc, _LOCAL_FILE_ERRORS):
        return lookup_kind(exc)   # ssl.SSLError·socket.gaierror 등 감싸지 않고 올라온 통신 오류
    return INPUT


# 로컬 파일(엑셀·PDF 경로) 문제는 값을 고치면 되는 입력 오류
_LOCAL_FILE_ERRORS = (FileNotFoundError, PermissionError, IsADirectoryError, NotADirectoryError, FileExistsError)


class LookupFailure(RuntimeError):
    def __init__(self, message, kind=LOOKUP_FAILED):
        super().__init__(message)
        self.kind = kind


def lookup_kind(exc):
    if isinstance(exc, LookupFailure):
        return exc.kind
    if hasattr(exc, "lookup_error_kind"):
        return exc.lookup_error_kind
    if isinstance(exc, HTTPError) and exc.code in (408, 504):
        return TIMED_OUT
    if isinstance(exc, URLError):
        exc = exc.reason
    if isinstance(exc, TimeoutError):
        return TIMED_OUT
    if isinstance(exc, OSError):
        try:
            from requests.exceptions import Timeout  # type: ignore[import-untyped]  # requests가 깔린 환경에서만(이 패키지는 쓰지 않음) — 타입 스텁 없음
        except ImportError:
            return LOOKUP_FAILED
        if isinstance(exc, Timeout):
            return TIMED_OUT
    return LOOKUP_FAILED


@contextmanager
def external_lookup():
    """외부 호출에서 난 예외는 기존 예외형·문구를 유지해 호출자에게 넘긴다."""
    try:
        yield
    except Exception as exc:
        try:
            exc.lookup_error_kind = lookup_kind(exc)
        except Exception:
            pass   # 속성을 붙일 수 없는 예외형이면 종류 없이 그대로 넘김(원래 오류를 가리지 않게)
        raise


def with_kind(response, kind=None):
    """kind를 주지 않으면 '문제'가 모두 RangeProblem일 때만 범위 밖. 문제 글을 모은 뒤 +·f-string·replace로
    바꾸면 보통 str이 되어 입력으로 내려가므로, RangeProblem은 다 만든 문장에 씌운다."""
    if ERROR_KIND in response:
        response = dict(response)
        kind = response.pop(ERROR_KIND)
    if kind is None:
        problems = response.get("문제")
        kind = OUT_OF_RANGE if problems and all(isinstance(p, RangeProblem) for p in problems) else INPUT
    return {**response, ERROR_KIND: kind}


def input_error(*msgs, kind=None, **fields):
    return with_kind({"error": "입력 확인 필요 — 계산하지 않음", "문제": list(msgs), **fields}, kind)


def error(message, *, kind=INPUT):
    return {"error": message, ERROR_KIND: kind}
