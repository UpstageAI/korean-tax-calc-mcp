"""기한·기간 계산 — 국세기본법 제4조(기간 계산, 민법 준용)·제5조제1항(기한의 특례)·제45조의2(경정 등의 청구).

공휴일은 data/kr_holidays.json(2016~2027)에서 꺼낸다. 표 밖의 해는 토·일, 날짜가 고정된 공휴일과(표 뒤의 해는) 그 대체공휴일만 보고,
설·추석·부처님 오신 날과 그 대체공휴일·선거일·임시공휴일은 확인하지 못했다고 결과에 밝힌다.
"""
import json
import os
from datetime import date, timedelta
from .rate_table import rate_rows, select_rate
from .periods import month_end_months_later, period_end_counting_first_day, period_end_excluding_first_day, same_day_months_later

_WD = "월화수목금토일"
_HOL: dict | None = None


def _table() -> dict:
    global _HOL
    if _HOL is None:
        p = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "kr_holidays.json")
        with open(p, encoding="utf-8") as f:
            raw = json.load(f)
        days = {}
        for rows in raw["공휴일"].values():
            for e in rows:
                days[date.fromisoformat(e["날짜"])] = (e["이름"], e["구분"])
        _HOL = {"범위": tuple(raw["범위"]), "days": days}
    return _HOL


def table_range() -> tuple[int, int]:
    return _table()["범위"]


def in_table(d: date) -> bool:
    lo, hi = table_range()
    return lo <= d.year <= hi


def fmt(d: date) -> str:
    return f"{d.isoformat()}({_WD[d.weekday()]})"


def labor_day_name(d: date) -> str:
    # 국세기본법 제5조제1항제3호: 2025.11.11. 개정 전 「근로자의 날 제정에 관한 법률」의 근로자의 날, 이후 「노동절 제정에 관한 법률」의 노동절
    row = select_rate("proc_deadline.labor_day", d)
    return row.value if row else "근로자의 날"


# 토·일요일과 겹치면 대체공휴일이 생기는 날짜 고정 공휴일(관공서의 공휴일에 관한 규정 제3조제1항제1호 — 국경일, 노동절, 어린이날, 기독탄신일).
# 1월 1일·현충일은 대체 대상이 아니다.
_SUBSTITUTED = ((3, 1), (5, 1), (5, 5), (7, 17), (8, 15), (10, 3), (10, 9), (12, 25))


def _fixed_holidays(y: int) -> dict:
    """표 밖의 해 — 날짜가 고정된 공휴일만(음력·대체·선거·임시 제외).
    한글날은 2013년부터(관공서의 공휴일에 관한 규정 제2조제2호, 2012.12.28. 시행 — 2012.10.9.에는 '3·1절, 광복절 및 개천절'만),
    노동절·제헌절은 2026년부터 공휴일이다. 2007년 이전의 제헌절·식목일은 당시 규정을 확인하지 못해 넣지 않는다."""
    fx = {(1, 1): "1월 1일", (3, 1): "3·1절", (5, 5): "어린이날", (6, 6): "현충일", (8, 15): "광복절",
          (10, 3): "개천절", (12, 25): "기독탄신일"}
    row = select_rate("proc_deadline.fixed_holidays", y)
    if row:
        fx.update({(m, d): name for m, d, name in row.value})
    return fx


def _outside_table_holidays(y: int) -> dict:
    """표 밖의 해의 공휴일 — 날짜 고정 공휴일과, 표 뒤의 해(2028년~)는 그 공휴일이 토·일요일과 겹칠 때의 대체공휴일
    (그 공휴일 다음의 첫 번째 비공휴일 — 관공서의 공휴일에 관한 규정 제3조제1항·제3항).
    설·추석·부처님 오신 날과 그 대체공휴일, 선거일, 임시공휴일은 알 수 없어 넣지 않는다 — 그래서 대체공휴일이 하루 더 밀리는 경우도 잡지 못한다."""
    days = {date(y, m, d): f"{name}(공휴일)" for (m, d), name in _fixed_holidays(y).items()}
    if y > table_range()[1]:
        for m, d in _SUBSTITUTED:
            day = date(y, m, d)
            if day in days and day.weekday() >= 5:
                sub = day + timedelta(days=1)
                while sub.weekday() >= 5 or sub in days:
                    sub += timedelta(days=1)
                days[sub] = days[day].replace("(공휴일)", "") + " 대체공휴일(대체공휴일)"
    return days


def nonbusiness(d: date, labor_day: bool = True) -> str | None:
    """d가 기한 특례 대상 날이면 그 사유, 아니면 None.
    labor_day=True: 국세기본법 제5조제1항(토·일, 공휴일·대체공휴일, 근로자의 날·노동절).
    labor_day=False: 민법 제161조(토요일·공휴일 — 근로자의 날은 공휴일이 아님, 2026.5.1.부터 노동절은 공휴일)."""
    if d.weekday() == 5:
        return "토요일"
    if d.weekday() == 6:
        return "일요일"
    if in_table(d):
        h = _table()["days"].get(d)
        if h:
            return f"{h[0]}({h[1]})"
    else:
        n = _outside_table_holidays(d.year).get(d)
        if n:
            return n
    if labor_day and (d.month, d.day) == (5, 1):
        return labor_day_name(d)
    return None


def roll(d: date, labor_day: bool = True) -> dict:
    """기한 특례 — 기한이 특례 대상 날이면 그 다음 날(반복). 결과: 적용일·건너뛴 날·표 밖 여부."""
    skipped, cur, outside = [], d, []
    while True:
        if not in_table(cur):
            outside.append(cur.year)
        why = nonbusiness(cur, labor_day)
        if not why:
            break
        skipped.append({"날짜": fmt(cur), "사유": why})
        cur += timedelta(days=1)
    return {"날짜": cur, "건너뜀": skipped, "표_밖_연도": sorted(set(outside))}


CIVIL_161_FROM = rate_rows("proc_deadline.civil_saturday")[0].start   # 민법 제161조 '토요일 또는 공휴일'을 확인한 가장 이른 시행본(2009.1.1. 기준 시행본은 '공휴일'만) — 그 전 말일은 늘리지 않음


def span_outside_note(raws, day: date) -> str | None:
    """day 바로 앞의 구간 말일(달력)이 공휴일표 밖 연도이고 day가 그 뒤 7일 안이면 — 휴일로 늘어났는지 다 확인하지 못했다는 알림."""
    passed = [r for r in raws if r < day]
    if passed and not in_table(max(passed)) and (day - max(passed)).days <= 7:
        last = max(passed)
        if last < CIVIL_161_FROM:
            return (f"감면 구간의 마지막 날 {fmt(last)}: 민법 제161조는 2009.1.1. 기준 시행본(2008.1.1. 시행)까지 '공휴일'만, 2009.8.9. 시행본부터 '토요일 또는 공휴일'이고 그 사이 바뀐 날을 확인하지 못해 2009.8.9. 전 말일은 늘리지 않고 달력 날짜로 가름(일요일·공휴일 말일이면 실제로는 다음 날까지일 수 있음). " + outside_note([last.year]))
        return "감면 구간의 마지막 날: " + outside_note([last.year])
    return None


def span_end(raw: date) -> tuple[date, str | None]:
    """기간의 마지막 날 — 말일이 토요일·공휴일이면 그 다음 날로 만료(국세기본법 제4조·민법 제161조).
    국세기본법 제5조제1항은 신고·납부 등의 '기한'에 붙는 특례라 감면 구간 같은 '기간'에는 제4조로 민법을 따른다
    (이 해석을 뒷받침하는 판례·결정례는 조문 MCP의 해석·판례 검색으로 확인).
    2009.8.9. 전 말일은 그때 민법 문언을 대조하지 않아 늘리지 않는다. (만료일, 넘겼으면 알림 문장)."""
    if raw < CIVIL_161_FROM:
        return raw, None
    end = roll(raw, labor_day=False)["날짜"]
    if end == raw:
        return raw, None
    return end, f"{fmt(raw)}은(는) {nonbusiness(raw, labor_day=False)} — 기간의 말일이라 토요일·공휴일이 아닌 다음 날인 {fmt(end)}까지(국세기본법 제4조·민법 제161조)"


def effective_due(d: date, 이름: str = "법정신고기한") -> tuple[date, str | None]:
    """법정기한이 토·일·공휴일·근로자의 날이면 그 다음 날이 기한(국세기본법 제5조제1항). (적용 기한, 넘겼으면 알림 문장)."""
    day = roll(d)["날짜"]
    if day == d:
        return d, None
    return day, f"{이름} {fmt(d)}은(는) {nonbusiness(d)} — 다음 날인 {fmt(day)}을 기한으로 보고 계산함(국세기본법 제5조제1항)"


def due_with_notes(d: date, 이름: str = "제출기한") -> tuple[date, str | None, str | None]:
    """기한 특례를 적용한 날, 넘겼으면 알림 문장, 그 해가 공휴일표 밖이면 알림 문장 — 기한을 내는 도구가 같은 말로 알리게 한다."""
    r = roll(d)
    day, note = effective_due(d, 이름)
    return day, note, (outside_note(r["표_밖_연도"]) if r["표_밖_연도"] else None)


def local_due(d: date, 이름: str = "납부기한") -> tuple[date, str | None, str | None]:
    """지방세 기한 — 토·일, 공휴일·대체공휴일, 노동절이면 그 다음 날(지방세기본법 제24조제1항).
    (적용 기한, 넘겼으면 알림 문장, 그 해가 공휴일표 밖이면 알림 문장)."""
    r = roll(d)
    day = r["날짜"]
    skipped = "·".join(f"{s['날짜']} {s['사유']}" for s in r["건너뜀"])
    note = None if day == d else f"{이름} {fmt(d)}이 휴일({skipped})이라 {fmt(day)}이 기한(지방세기본법 제24조제1항)"
    return day, note, (outside_note(r["표_밖_연도"]) if r["표_밖_연도"] else None)


add_months = same_day_months_later                    # n개월 뒤 같은 날(없으면 말일) — 옛 이름


period_last_day = period_end_counting_first_day     # 첫날을 넣은 기간의 마지막 날 — 옛 이름


after_months = period_end_excluding_first_day       # 그날 다음 날부터 센 기간의 마지막 날 — 옛 이름


month_end_plus = month_end_months_later             # 그 달 말일부터 n개월 — 옛 이름


def skip_reasons(skipped: list) -> str:
    """건너뛴 날의 사유를 한 문장 조각으로 — 하루면 사유만, 여러 날이면 날짜마다 사유를 붙인다('토요일, 2021-05-02(일) 일요일' — 한 날짜에 몰려 읽히지 않게)."""
    if len(skipped) <= 1:
        return ", ".join(x["사유"] for x in skipped)
    return skipped[0]["사유"] + ", " + ", ".join(f"{x['날짜']} {x['사유']}" for x in skipped[1:])


def rolled_skip_reasons(rolled: dict) -> str:
    return skip_reasons(rolled["건너뜀"])


def outside_note(years: list[int]) -> str:
    lo, hi = table_range()
    return (f"{', '.join(map(str, years))}년은 내장 공휴일표({lo}~{hi}) 밖 — 토·일, 날짜가 고정된 공휴일과 그 대체공휴일({hi + 1}년부터)만 반영했고 "
            "설·추석·부처님 오신 날과 그 대체공휴일·선거일·임시공휴일은 확인하지 못함. 그해 공휴일을 확인해 다시 보세요")


def outside_note_for(*days) -> str | None:
    """기한으로 쓰는 날(들)과 그 날에서 넘겨 간 날 가운데 공휴일표 밖의 해가 있으면 알림 문장, 없으면 None."""
    years = sorted({y for d in days if d is not None for y in roll(d)["표_밖_연도"]})
    return outside_note(years) if years else None
