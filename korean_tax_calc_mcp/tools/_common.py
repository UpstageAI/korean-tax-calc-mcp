"""도구 등록에 쓰는 공통 입력 형과 읽기 전용 주석."""

import re
from datetime import date
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import BeforeValidator, Field, StrictInt


def _calendar_date(value: object) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("YYYY-MM-DD 형식의 날짜를 입력하세요.")
    return date.fromisoformat(value)


CalendarDate = Annotated[date, BeforeValidator(_calendar_date)]
Won = Annotated[StrictInt, Field(ge=0)]
_READ_ONLY = {"annotations": ToolAnnotations(read_only_hint=True, destructive_hint=False,
                                             idempotent_hint=True, open_world_hint=False)}
