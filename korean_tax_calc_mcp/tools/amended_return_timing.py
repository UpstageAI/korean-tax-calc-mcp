"""수정신고·기한 후 신고 시점별 가산세 비교표."""

import re
from datetime import date
from typing import Annotated, Literal

from mcp.types import ToolAnnotations
from pydantic import BeforeValidator, Field, StrictBool, StrictInt

from ..engine.calc_amend_timing import amend_timing_compare as _calc
from . import Tool


def _calendar_date(value: object) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("YYYY-MM-DD 형식의 날짜를 입력하세요.")
    return date.fromisoformat(value)


CalendarDate = Annotated[date, BeforeValidator(_calendar_date)]


def amended_return_timing_compare(
    additional_tax: Annotated[StrictInt, Field(gt=0, description="추가로 낼 세액(원) — 과소신고한 세액 또는 무신고납부세액")],
    due: Annotated[CalendarDate, Field(description="법정신고기한(YYYY-MM-DD), 2021-01-01 이후")],
    filing: Annotated[Literal["과소신고", "무신고"], Field(description="과소신고 → 수정신고 / 무신고 → 기한 후 신고")] = "과소신고",
    fraud: Annotated[StrictBool, Field(description="부정행위면 true(40%)")] = False,
    dates: Annotated[list[CalendarDate] | None, Field(description="비교할 신고·납부일 목록(최대 12개). 비우면 as_of·1개월 뒤·3개월 뒤")] = None,
    as_of: Annotated[CalendarDate | None, Field(description="기준일. 비우면 오늘")] = None,
    foreknown: Annotated[StrictBool, Field(description="경정·결정할 것을 미리 알고 내는 신고면 true — 감면 없음")] = False,
    payment_due: Annotated[CalendarDate | None, Field(description="법정납부기한이 신고기한과 다르면 입력")] = None,
    revenue: Annotated[StrictInt | None, Field(ge=0, description="무신고 + 복식부기의무자·법인일 때 수입금액(원)")] = None,
    zero_rated_base: Annotated[StrictInt | None, Field(ge=0, description="부가가치세 무신고의 영세율과세표준(원)")] = None,
) -> dict:
    """Compare penalties by when an amended or late return is filed: reduced filing penalty plus late payment penalty per date (수정신고 시점 비교표).
    언제: 수정신고나 기한 후 신고를 지금 할지 미룰지, 시점마다 가산세가 얼마나 달라지는지 한 표로 볼 때.
    입력: 추가 세액과 법정신고기한을 넣는다. 날짜마다 신고와 납부를 같은 날 한다고 보고 감면 후 가산세·납부지연가산세·합계와 감면율이 바뀌는 경계일을 돌려준다."""
    return _calc(additional_tax=additional_tax, due=due, filing=filing, fraud=fraud, dates=dates, as_of=as_of,
                 foreknown=foreknown, payment_due=payment_due, revenue=revenue, zero_rated_base=zero_rated_base)


TOOLS = (
    Tool(
        fn=amended_return_timing_compare, group="vat",
        ko="수정신고·기한 후 신고 시점 비교표 — 날짜마다 감면 후 가산세·납부지연가산세·합계와 감면율 경계일",
        en="Amended or late return timing table: reduced filing penalty, late payment penalty and relief cut-off dates per filing date",
        sample={"additional_tax": 10_000_000, "due": "2026-05-31", "dates": ["2026-12-24", "2027-01-24", "2027-03-24"]},
        options={"annotations": ToolAnnotations(
            read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False,
        )},
    ),
)
