"""기간·날짜 셈을 한곳에 모은다 — 첫날을 넣어 세는지(초일 산입) 빼고 세는지(초일 불산입)가 함수 이름에 드러나게.

같은 셈이 파일마다 따로 적혀 있어 하루 차이 오류가 났다(보유기간, 평가기간). 새로 기간을 셀 때는 여기 있는 것을 쓴다.
옛 이름(add_months, period_last_day, after_months, held_years, full_years …)은 각 모듈에 별칭으로 남아 있다.

| 셈 | 함수 | 예 |
|---|---|---|
| n개월 뒤 같은 날(없으면 말일) | same_day_months_later | 1/31 + 1개월 → 2/28 |
| 첫날을 넣은 n개월 기간의 마지막 날 | period_end_counting_first_day | 5/1부터 12개월 → 다음 해 4/30 |
| 그날 다음 날부터 센 n개월 기간의 마지막 날 | period_end_excluding_first_day | 4/30 + 3개월 → 7/31 |
| 그 달 말일부터 n개월 | month_end_months_later | 3/15 + 3개월 → 6/30 |
| 만 년수, 첫날을 넣음 | full_years_counting_first_day | 2024-05-01 ~ 2026-04-30 → 2 |
| 만 년수, 첫날을 뺌 | full_years_excluding_first_day | 2024-05-01 ~ 2026-04-30 → 1 |
"""
import calendar
from datetime import date, timedelta

ONE_DAY = timedelta(days=1)


def _year_month(d: date, months: int) -> tuple[int, int]:
    m = d.month - 1 + months
    return d.year + m // 12, m % 12 + 1


def same_day_months_later(d: date, months: int) -> date:
    """민법 제160조 — 초일 불산입(제157조)으로 d 다음 날부터 기산한 n개월의 말일 = d의 n개월 뒤 같은 날(없으면 그 달 말일). months는 음수도 된다."""
    y, m = _year_month(d, months)
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def period_end_counting_first_day(first_day: date, months: int) -> date:
    """민법 제160조 — first_day 0시부터 시작하는 n개월(년) 기간의 마지막 날(초일 산입).
    최후의 달에서 기산일에 해당한 날의 전날, 그 달에 해당일이 없으면 그 달 말일."""
    y, m = _year_month(first_day, months)
    last = calendar.monthrange(y, m)[1]
    return date(y, m, last) if first_day.day > last else date(y, m, first_day.day) - timedelta(days=1)


def period_end_excluding_first_day(day: date, months: int) -> date:
    """'day가 지난 후 n개월(년) 이내', 'day부터 n개월 이내'의 마지막 날 — day 다음 날을 기산일로 한 기간의 말일(민법 제157조·제160조, 초일 불산입).
    day가 달의 말일이면 n개월 뒤 달의 말일이 된다(예: 4월 30일 → 3개월 → 7월 31일, 2023-02-28 → 5년 → 2028-02-29)."""
    return period_end_counting_first_day(day + timedelta(days=1), months)


def month_end_months_later(d: date, months: int) -> date:
    """'d가 속하는 달의 말일부터 n개월 이내' — 그 기간의 마지막 날(n개월 뒤 달의 말일)."""
    y, m = _year_month(d, months)
    return date(y, m, calendar.monthrange(y, m)[1])


def months_elapsed_counting_first_day(start: date, last_day: date, cap: int | None = None) -> int:
    """start(기산일, 넣어 셈)부터 last_day(마지막 날, 포함)까지 경과한 개월 수 — 민법 제160조(국세기본법 제4조):
    n개월은 n개월 뒤 기산일에 해당한 날의 전일에 만료, 그 달에 해당일이 없으면 그 달 말일에 만료."""
    n = 0
    while cap is None or n < cap:
        if period_end_counting_first_day(start, n + 1) > last_day:
            break
        n += 1
    return n


def same_day_years_later(d: date, n: int) -> date:
    """n년 뒤(앞) 같은 날. 2월 29일이 없는 해면 2월 28일."""
    try:
        return d.replace(year=d.year + n)
    except ValueError:
        return d.replace(year=d.year + n, day=28)


def same_day_years_later_or_march_1(d: date, n: int) -> date:
    """n년 뒤(앞) 같은 날. 2월 29일이 없는 해면 3월 1일(그 전날이 2월 말일이 되도록)."""
    try:
        return d.replace(year=d.year + n)
    except ValueError:
        return date(d.year + n, 3, 1)


def full_years_counting_first_day(start: date, end: date) -> int:
    """만 년수 — 첫날(start)을 넣어 센다(민법 제157조 초일 불산입을 쓰지 않음). 양도소득세 보유기간이 이렇게 센다.
    예: 2024-05-01 ~ 2026-04-30은 2년."""
    n = 0
    while period_end_counting_first_day(start, 12 * (n + 1)) <= end:
        n += 1
    return n


def full_years_excluding_first_day(start: date, end: date) -> int:
    """만 년수 — 첫날을 빼고 센다(생일로 세는 나이 등). start의 n년 뒤 같은 날 ≤ end인 최대 n.
    예: 2016-02-29 → 2019-02-28은 3년."""
    n = 0
    while same_day_years_later(start, n + 1) <= end:
        n += 1
    return n
