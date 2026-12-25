"""'오늘'은 한국 날짜 — 서버 시계가 UTC여도 기한 당일·시행일 당일·연초에 하루 어긋나지 않게 이 함수 하나로만 읽는다."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))   # 한국은 일광절약시간이 없어 고정 +9시간


def now() -> datetime:
    """한국 시각(시간대 정보 포함)."""
    return datetime.now(KST)


def today() -> date:
    """한국 날짜. 패키지 안에서 date.today()·datetime.now()를 직접 부르지 않는다."""
    return now().date()
