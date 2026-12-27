"""도구 주석, 금액 입력 형과 공통 입력 오류·결과 형식을 정의한다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
import re
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from ..engine import errors
from ..engine import inputs as _chk
from ..security import mask_secrets


CALC = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
# 조회만 하되 외부(법제처·Upstage API)를 부를 수 있는 도구
CALC_OPEN = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True)
# 작업 폴더에 파일을 저장하는 도구(엑셀) — 읽기 전용이 아님. 기존 자료를 지우지는 않음
WRITES_FILE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
YEAR = Annotated[int, Field(description="사업연도·귀속연도(2016~2026)", ge=2016, le=2026)]


WON = Annotated[int, Field(description="금액(원)", ge=0)]


def _ok(r, basis, **extra):
    return {"결과": r, "근거": basis, **extra}


def _adj(구분, 조정, 금액, 소득처분, 근거):
    """다른 도구(income_adjustment_total·export_workbook)가 그대로 받는 세무조정 항목 한 줄."""
    return {"구분": 구분, "조정": 조정, "금액": int(금액), "소득처분": 소득처분, "근거": 근거}


def _front(r):
    """결과 dict의 키 순서를 결과 → 계산 → 나머지로 (답이 되는 값을 먼저 보이게, Claude 10-14)"""
    if isinstance(r, dict) and "결과" in r:
        return {k: r[k] for k in ("결과", "계산") if k in r} | {k: v for k, v in r.items() if k not in ("결과", "계산")}
    return r


_re_iso = re.compile(r"\d{4}-\d{2}-\d{2}")
_NO_TIDY = frozenset({"export_workbook", "verify_workbook", "find_tool"})   # 파일·검색 결과 — 금액 표기 정리 대상 아님


def _range_err(*pairs, max_year: int | None = None):
    """(이름, 값) 쌍마다 연도(int) 또는 날짜(YYYY-MM-DD)가 2016~2026 안인지 — 벗어나면 오류 dict, 모두 안이면 None. 값이 비면 건너뜀.
    max_year는 다음 해 시행본과 대조를 마친 도구만 넓힌다(없으면 지금 도구의 상한 — _dates_2027)."""
    문제 = []
    for name, value in pairs:
        if value in (None, ""):
            continue
        try:
            _chk.supported_year(name, value, max_year)
        except ValueError as e:
            문제.append(errors.problem_text(e))
    return errors.input_error(*문제) if 문제 else None


def _neg_err(*items) -> dict | None:
    """음수가 법적으로 의미 없는 금액·수량 입력 검사. items=(이름, 값, 뜻) — 음수면 고칠 방법을 말하는 오류(결손금·환급·차감처럼
    음수가 맞는 입력은 여기에 넣지 않는다). 숫자가 아닌 값은 건드리지 않는다(각 도구의 기존 검증 몫)."""
    bad = [f"{n}={v:,} — {what}은(는) 음수일 수 없음. 0 이상으로 넣으세요"
           for n, v, what in items if isinstance(v, (int, float)) and not isinstance(v, bool) and v < 0]
    return errors.input_error(*bad) if bad else None


def _rows(lst):
    """[(i, dict)] — 목록 인자에서 dict 항목만."""
    return [(i, x) for i, x in enumerate(lst or []) if isinstance(x, dict)]


def _nonneg_int(v) -> bool:
    """정수로 읽히는 0 이상의 값인지(문자열 숫자 포함, bool 제외)."""
    if isinstance(v, bool):
        return False
    try:
        return int(v) >= 0
    except (TypeError, ValueError):
        return False


def _executive_retirement_error(problem):
    return errors.with_kind({
        "error": "입력 확인 필요 — 계산하지 않음",
        "문제": [str(problem)],
        "필요 입력": [
            "retire_date와 retirement_pay",
            "hire_date 또는 months_before_2012·months_2012_2019·months_2020_on",
            "근무 구간별 avg_pay_2019 또는 pay_3y_to_2019, avg_pay_final 또는 pay_3y_to_retire",
            "method_2011이 규정이면 bylaw_amount_2011",
        ],
    }, errors.exception_kind(problem))


def _inventory_credit_error(exc) -> dict:
    problem = errors.problem_text(exc)
    field = re.split(r"[= ]", problem, maxsplit=1)[0]
    return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
            "문제": [mask_secrets(problem)], "필요 입력": [field]}, errors.exception_kind(exc))
