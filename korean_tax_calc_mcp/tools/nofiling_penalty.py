"""무신고가산세(국세기본법 제47조의2)와 기한 후 신고 감면."""

import re
from datetime import date
from typing import Annotated, Literal

from mcp.types import ToolAnnotations
from pydantic import BeforeValidator, Field, StrictBool, StrictInt

from ..engine.calc_nofiling_penalty import nofiling_penalty as _calc
from . import Tool


def _calendar_date(value: object) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("YYYY-MM-DD 형식의 날짜를 입력하세요.")
    return date.fromisoformat(value)


CalendarDate = Annotated[date, BeforeValidator(_calendar_date)]


def nofiling_penalty(
    unfiled_tax: Annotated[StrictInt, Field(description="무신고납부세액(원) — 그 신고로 납부해야 할 세액, 가산세·이자 상당액 제외")],
    due: Annotated[CalendarDate, Field(description="법정신고기한(YYYY-MM-DD), 2019-01-01 이후")],
    kind: Annotated[Literal["일반", "부정행위", "역외_부정행위"], Field(description="일반 20%, 부정행위 40%, 역외거래 부정행위 60%")] = "일반",
    books_or_corporation: Annotated[StrictBool, Field(description="소득세·법인세 무신고자가 복식부기의무자 또는 법인이면 true — 수입금액 기준과 비교")] = False,
    revenue: Annotated[StrictInt | None, Field(description="수입금액(원). books_or_corporation=true일 때 필수")] = None,
    zero_rated_base: Annotated[StrictInt | None, Field(description="부가가치세 무신고의 영세율과세표준(원)")] = None,
    late_filed_on: Annotated[CalendarDate | None, Field(description="기한 후 신고일(YYYY-MM-DD). 법정신고기한이 2020-01-01 이후면 감면 계산")] = None,
    foreknown: Annotated[StrictBool, Field(description="결정할 것을 미리 알고 낸 기한 후 신고인지")] = False,
) -> dict:
    """No-filing penalty tax (20%, fraud 40%, offshore fraud 60%) with late-filing reduction (무신고가산세).
    언제: 법정신고기한까지 과세표준 신고를 하지 않았을 때 가산세를, 기한 후 신고를 했으면 감면까지 구할 때.
    입력: 무신고납부세액과 법정신고기한을 넣는다. 복식부기의무자·법인은 수입금액을, 부가가치세는 영세율과세표준을 함께 넣는다. 부정행위 여부는 판정하지 않는다."""
    return _calc(unfiled_tax=unfiled_tax, due=due, kind=kind, books_or_corporation=books_or_corporation,
                 revenue=revenue, zero_rated_base=zero_rated_base, late_filed_on=late_filed_on, foreknown=foreknown)


TOOLS = (
    Tool(
        fn=nofiling_penalty, group="vat",
        ko="무신고가산세 — 일반 20%·부정행위 40%·역외 부정행위 60%, 수입금액 기준 비교, 영세율과세표준 가산, 기한 후 신고 감면",
        en="No-filing penalty tax with revenue-based floor, zero-rated base add-on and late-filing reduction",
        sample={"unfiled_tax": 10_000_000, "due": "2026-05-31", "kind": "일반"},
        options={"annotations": ToolAnnotations(
            read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False,
        )},
    ),
)
