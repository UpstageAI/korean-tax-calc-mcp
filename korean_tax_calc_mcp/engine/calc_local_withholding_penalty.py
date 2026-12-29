"""지방소득세 특별징수 납부지연가산세(지방세기본법 제56조) — 시행본별 계산.

원문(법제처, 조문 MCP 배포본으로 2026-11-16 조회)
  법률
    2016.1.1.·2016.11.30. 시행본 제53조의5(특별징수납부 등 불성실가산세): 미납·과소납부 세액의 10% 한도로
      1호 3% + 2호 세액 × "납부기한의 다음 날부터 자진납부일 또는 납세고지일까지의 기간" × 대통령령 이자율
    2017.3.28. 시행본(전부개정 법률 제14474호) 제56조: 같은 구조, 2호 끝날 문언만 "자진납부일 또는 부과결정일까지"
      — 2021.1.1.·2023.6.1. 시행본도 같은 문언
    2024.1.1. 시행본(법률 제17768호, 2호 문언·제2항은 법률 제19859호) 제56조(특별징수 납부지연가산세):
      제1항 50% 한도(1호·2호 합계는 10%) — 1호 3%, 2호 세액 × "법정납부기한의 다음 날부터 자진납부일 또는 납세고지일까지의 일수" × 이자율,
        3호 "납세고지서에 따른 납부기한이 지난 날부터 1개월이 지날 때마다" 세액(가산세 제외) × 이자율, 3호 기간은 60개월(1개월 미만 없음) 한도
      제2항 납세고지서별·세목별 세액 45만원 미만이면 3호 적용 안 함
    2025.1.1. 시행본(법률 제20629호): 제1항제2호의2 신설 — 납세고지서에 따른 납부기한까지 내지 않은 세액(가산세 제외) × 1만분의 66.
      그 뒤 2026.10.2. 시행본(현행)까지 이 조 그대로
  부칙
    법률 제17768호(2020.12.29.) 부칙 제1조제5호: 제56조 개정규정 시행 2024.1.1.(2021.12.28. 개정으로 고쳐진 날짜),
      제6조: 그 시행일 전에 납세의무가 성립된 분은 종전의 규정
    법률 제19859호(2023.12.29.) 부칙: 2024.1.1. 시행, 제56조 적용례 없음
    법률 제20629호(2024.12.31.) 부칙 제1조: 2025.1.1. 시행, 제3조: 제56조제1항제2호의2는 "이 법 시행 이후 특별징수 납부지연가산세를 부과하는 경우부터"
  납세의무 성립(제34조, 2023.6.1.·2026.10.2. 시행본): 제2항제1호 특별징수하는 지방소득세 — 소득세·법인세를 원천징수하는 때.
    제1항제12호(현행): 나목 2호분은 법정납부기한 경과 후 1일마다, 라목 2호의2분은 납세고지서에 따른 납부기한이 경과하는 때,
      마목 3호분은 그 납부기한 경과 후 1개월마다, 바목 1호분은 법정납부기한이 경과하는 때
  시행령(이자율)
    2016.1.1.·2017.1.20. 시행본 제33조: 1일 1만분의 3
    2017.3.28.·2018.1.1. 시행본 제34조: 1일 1만분의 3
    2019.1.1. 시행본(대통령령 제29436호): 1일 10만분의 25 — 부칙 제2조 "이 영 시행 전에 … 가산세를 부과해야 하는 사유가 발생한 경우에는
      제34조의 개정규정에도 불구하고 종전의 규정에 따른다"(기간 안분이 아니라 사유 발생일 기준 — 국세와 다름)
    2022.6.7. 시행본(대통령령 제32665호, 공포일 시행): 1일 10만분의 22 — 부칙 제2조 "이 영 시행일 전의 기간분 … 종전의 규정,
      이 영 시행 이후의 기간분 … 개정규정"(기간 안분). 2022.6.6. 시행본은 10만분의 25
    2024.1.1. 시행(대통령령 제34077호): 제1항 1일 10만분의 22 그대로, 제2항 신설 — 제56조제1항제3호의 이자율 월 1만분의 66. 현행까지 그대로
  종전 고지 후분(계산 안 함): 지방세징수법 제30조 가산금 3%, 제31조 중가산금 월 1만분의 75(2023.4.1. 시행본)
  끝수: 지방세기본법 제59조(2016년 시행본 제75조) — 국고금 관리법 제47조 준용(engine/rounding.py)

해석이 필요한 곳(해석례는 찾지 않음 — 결과의 주의에 밝힌다)
  - 법률 제17768호 부칙 제6조의 "납세의무가 성립된 분"은 특별징수하는 지방소득세의 성립일(원천징수하는 때, 제34조제2항제1호)로 본다.
  - 대통령령 제29436호 부칙 제2조의 "사유가 발생한" 때는 법정납부기한이 경과하는 때로 본다 — 법정납부기한이 2018.12.30. 이전이면 종전 이율.
  - 법률 제20629호 부칙 제3조: 2호의2분은 납세고지서에 따른 납부기한이 경과하는 때 성립하므로 그 납부기한이 2025.1.1. 이후인 경우에 적용한다.
"""
from __future__ import annotations

from typing import TYPE_CHECKING
from datetime import date, timedelta

from .calc_income import _civil_months_elapsed
from .exact import exact as _x, floor_won as _floor
from .rate_table import rate_rows, select_rate
from .rounding import LOCAL_ROUNDING_BASIS

_withholding = rate_rows("proc_local.withholding_accrued")[0]
NEW_LAW_DATE = _withholding.start
ITEM_2_2_DATE = rate_rows("proc_local.withholding_notice")[0].start
_first_cause, _revised_cause = rate_rows("proc_local.daily_cause")[:2]
_period_rates = rate_rows("proc_local.daily_period")
RATE_2019 = _revised_cause.start
RATE_2022 = _period_rates[0].start
MONTHLY_RATE = _withholding.value["monthly"]
SMALL_NOTICE = _withholding.value["small_notice"]
ROUNDING = "가산세는 원 미만을 버리고, 납부할 때 10원 미만 끝수는 버림 — " + LOCAL_ROUNDING_BASIS

_R3, _R25 = tuple(_first_cause.value), tuple(_revised_cause.value)
_R22 = tuple(_period_rates[0].value)


def cause_before_2019(due: date) -> bool:
    """대통령령 제29436호 부칙 제2조 — 시행(2019.1.1.) 전에 가산세 부과 사유가 발생했는지(법정납부기한이 2018.12.30. 이전)."""
    return due + timedelta(days=1) < RATE_2019


def daily_rate_segments(due: date, days: int) -> list[dict]:
    """법정납부기한 다음 날부터 days일을 시행본별 1일 이율로 나눈다 — [{시작, 끝, 일수, 이율, 이율_표기, 근거}]."""
    start = due + timedelta(days=1)
    end = start + timedelta(days=days)          # 끝 다음 날
    if cause_before_2019(due):
        old = (_R3[0], _R3[1], _R3[2] + " — 대통령령 제29436호 부칙 제2조(시행 전 사유 발생분은 종전 이율)")
        cuts = [(_first_cause.start, old)]
    else:
        cause = select_rate("proc_local.daily_cause", start)
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert cause is not None  # 시행 전 사유가 아닌 경우의 시행본 표(None이면 원래도 AttributeError)
        cuts = [(cause.start, cause.value)]
    cuts.extend((row.start, row.value) for row in _period_rates)
    out = []
    for i, (c, (label, rate, basis)) in enumerate(cuts):
        nxt = cuts[i + 1][0] if i + 1 < len(cuts) else date(9999, 12, 31)
        a, b = max(start, c), min(end, nxt)
        if b > a:
            out.append({"시작": a.isoformat(), "끝": (b - timedelta(days=1)).isoformat(), "일수": (b - a).days,
                        "이율": rate, "이율_표기": "1일 " + label, "근거": basis})
    if len(out) > 1 and out[-1]["이율"] == _R22[1]:
        out[-1]["근거"] += ", 대통령령 제32665호 부칙 제2조(시행일 전 기간분은 종전 이율)"
    return out


def local_withholding_penalty(unpaid: int, due: date, until: date, notice_due: date | None = None, paid_on: date | None = None,
                              notice_amount: int | None = None, pre2024: bool = False) -> dict:
    """지방소득세 특별징수 납부지연가산세. until = 자진납부일(고지 전) 또는 납세고지일(종전 2017.3.28.~2023 문언은 부과결정일).
    pre2024 = 2024.1.1. 전 납세의무 성립분(법률 제17768호 부칙 제6조) — 종전: 3% + 일수분, 10% 한도, 고지 후분은 지방세징수법 가산금이라 계산 안 함.
    그 뒤 성립분: 1호 3% + 2호 일수분(합계 10% 한도) + 2호의2(지정 납부기한 2025.1.1. 이후) + 3호 월 1만분의 66 × 경과 개월(60개월 한도,
    납세고지서별·세목별 45만원 미만 제외), 전체 50% 한도."""
    u = _x(unpaid)
    days = max(0, (until - due).days)                       # 다음 날부터 끝날까지(끝날 포함)
    segs = daily_rate_segments(due, days)
    p1 = u * _x("0.03")
    p2 = sum((u * _x(s["이율"]) * s["일수"] for s in segs), _x(0))
    cap10 = u * _x("0.10")
    pre = min(p1 + p2, cap10)
    noticed = notice_due is not None
    out = {"규정": "종전" if pre2024 else "개정", "일수": days, "3%분": _floor(p1), "일수분": _floor(p2), "한도_10%": _floor(cap10),
           "한도_적용": p1 + p2 > cap10, "기간별_이율": segs, "고지후_규정": None, "2호의2분": 0, "3호분": 0, "고지후분": 0,
           "경과_개월": 0, "소액_제외": False, "납세고지서_세액": None, "2호의2_적용": None, "한도_50%": None, "50%한도_적용": False}
    if pre2024:
        out["고지후_규정"] = "지방세징수법 가산금·중가산금(계산 안 함)" if noticed else None
        out["가산세"] = _floor(pre)
        return out
    post = _x(0)
    if notice_due is not None and paid_on is not None and paid_on > notice_due:  # noticed와 같은 조건
        out["고지후_규정"] = "개정"
        item_2_2 = select_rate("proc_local.withholding_notice", notice_due)
        out["2호의2_적용"] = item_2_2 is not None
        p22 = u * _x(item_2_2.value) if item_2_2 else _x(0)
        고지세액 = notice_amount if notice_amount is not None else unpaid + _floor(pre)
        out["납세고지서_세액"] = 고지세액
        p3 = _x(0)
        if 고지세액 < SMALL_NOTICE:
            out["소액_제외"] = True
        else:
            months = _civil_months_elapsed(notice_due + timedelta(days=1), paid_on - timedelta(days=1), cap=_withholding.value["months"])
            out["경과_개월"] = months
            p3 = u * _x(MONTHLY_RATE) * months
        out["2호의2분"], out["3호분"] = _floor(p22), _floor(p3)
        post = p22 + p3
        out["고지후분"] = _floor(post)
    cap50 = u * _x(_withholding.value["total_cap"])
    out["한도_50%"] = _floor(cap50)
    out["50%한도_적용"] = pre + post > cap50
    out["가산세"] = _floor(min(pre + post, cap50))
    return out
