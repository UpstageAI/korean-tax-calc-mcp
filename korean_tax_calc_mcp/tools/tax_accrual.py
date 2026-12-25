"""납세의무 성립일·확정 방식과 국세징수권 소멸시효의 MCP 입력."""

import re
from datetime import date
from typing import Annotated, Literal

from mcp.types import ToolAnnotations
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StrictInt

from ..engine import tax_accrual as _acc
from . import Tool


def _calendar_date(value: object) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("YYYY-MM-DD 형식의 날짜를 입력하세요.")
    return date.fromisoformat(value)


CalendarDate = Annotated[date, BeforeValidator(_calendar_date)]
_READ_ONLY = {"annotations": ToolAnnotations(read_only_hint=True, destructive_hint=False,
                                             idempotent_hint=True, open_world_hint=False)}
TaxKind = Literal[
    "소득세", "법인세", "청산소득 법인세", "상속세", "증여세", "부가가치세", "수입재화 부가가치세", "개별소비세", "주세",
    "교통·에너지·환경세", "인지세", "증권거래세", "교육세(국세분)", "교육세(금융·보험업)", "농어촌특별세", "종합부동산세",
    "무신고·과소신고가산세", "납부지연가산세(일수분)", "납부지연가산세(지정납부기한 후 월분)", "납부지연가산세(지정납부기한 후 3%분)",
    "원천징수 등 납부지연가산세(3%분)", "그 밖의 가산세",
    "원천징수", "납세조합 징수 소득세", "예정신고납부 소득세", "중간예납", "부가가치세 예정신고", "수시부과"]
assert set(TaxKind.__args__) == set(_acc.ACCRUAL)


class Interruption(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Annotated[Literal["납부고지", "독촉", "교부청구", "압류"], Field(description="중단 사유(국세기본법 제28조제1항)")]
    until: Annotated[CalendarDate, Field(description="고지·독촉한 납부기간의 마지막 날, 교부청구가 끝난 날, 압류해제일(YYYY-MM-DD) — 그 다음 날부터 새로 진행")]
    on: Annotated[CalendarDate | None, Field(description="사유가 생긴 날(고지일·독촉일·교부청구일·압류일, 선택) — 넣으면 시효가 이미 완성된 뒤의 사유는 중단으로 세지 않음")] = None


class Suspension(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    kind: Annotated[Literal["분납기간", "납부고지 유예·기한 연장·징수 유예", "압류·매각 유예", "연부연납기간",
                            "사해행위 취소·채권자대위 소송", "국외 6개월 이상 체류"], Field(description="정지 사유(국세기본법 제28조제3항)")]
    start: Annotated[CalendarDate, Field(description="정지 기간 첫날(YYYY-MM-DD)")]
    end: Annotated[CalendarDate, Field(description="정지 기간 마지막 날(YYYY-MM-DD)")]


def tax_accrual_date(
    tax: Annotated[TaxKind, Field(description="세목. 예정신고·중간예납·원천징수는 따로 고름(성립일이 본세와 다름)")],
    base_date: Annotated[CalendarDate, Field(description="그 세목이 요구하는 날(YYYY-MM-DD): 소득세·법인세·부가가치세는 과세기간(사업연도)이 끝나는 날, 상속세는 상속개시일, 증여세는 증여로 취득한 날, 원천징수는 지급일, 예정신고납부 소득세는 양도일 등 금액이 발생한 날, 종합부동산세는 그 해 6월 1일, 가산세(무신고·납부지연)는 법정신고기한·법정납부기한, 지정납부기한 후의 납부지연가산세 두 가지는 지정납부기한")],
) -> dict:
    """When a national tax liability accrues and how it becomes fixed (납세의무 성립일·확정 방식).
    언제: 개정 세법 부칙의 '이 법 시행 이후 납세의무가 성립하는 분부터', 제척기간의 역외거래 경과규정, 제2차 납세의무·국세 우선권의 기준일처럼 성립일이 필요한 때.
    입력: 세목과 그 세목이 요구하는 날 하나. 결과: 성립일, 성립시기 문구와 근거 호(국세기본법 제21조), 확정 방식(제22조 — 신고로 확정·정부 결정으로 확정·성립과 동시에 확정).
    예: 부가가치세 1기 확정(base_date 2026-06-30) → 성립일 2026-06-30, 예정신고기간분(base_date 2026-03-31)은 '부가가치세 예정신고'로 → 2026-03-31. 양도소득세 예정신고(양도일 2026-08-17) → 2026-08-31.
    과세기간이 언제 끝나는지(폐업·사망·출국·사업연도 의제)는 판정하지 않는다 — 끝나는 날을 넣는다. 지방세는 지방세기본법 제34조라 범위 밖."""
    try:
        r = _acc.accrual(tax, base_date)
    except ValueError as exc:
        return {"error": str(exc)}
    근거 = r.pop("근거")
    return {"결과": r, "근거": 근거,
            "주의": ["과세기간이 끝나는 날은 입력한 대로 봄 — 폐업(부가가치세법 제5조제3항), 사망·출국(소득세법 제5조), 해산·합병 등 사업연도 의제(법인세법 제8조)면 그 날을 넣을 것",
                     "성립일과 법정신고기한은 다른 날 — 제척기간(assessment_limitation)·경정청구(refund_claim_deadline)는 법정신고기한에서 셈"]}


def collection_prescription(
    tax_amount: Annotated[StrictInt, Field(ge=0, description="가산세를 뺀 국세 금액(원) — 5억원 이상이면 10년, 미만이면 5년")],
    start: Annotated[Literal["신고", "고지"], Field(description="신고: 신고한 세액(기산일 = 법정 신고납부기한 다음 날) / 고지: 정부가 결정·경정·수시부과해 납부고지한 세액, 원천징수·인지세 고지분(기산일 = 고지서의 납부기한 다음 날)")],
    due: Annotated[CalendarDate, Field(description="start='신고'면 법정 신고납부기한, '고지'면 고지서에 적힌 납부기한(YYYY-MM-DD). 토·일·공휴일이면 도구가 다음 날로 넘김. 기한이 연장됐으면 연장된 기한")],
    interruptions: Annotated[list[Interruption] | None, Field(description="시효 중단 사유 목록(납부고지·독촉·교부청구·압류) — 마지막으로 끝난 사유의 다음 날부터 새로 진행")] = None,
    suspensions: Annotated[list[Suspension] | None, Field(description="시효 정지 기간 목록(분납·징수 유예·연부연납·사해행위 취소소송·국외 6개월 이상 체류 등) — 그 일수만큼 완성일이 늦어짐")] = None,
) -> dict:
    """Extinctive prescription of the right to collect national tax (국세징수권 소멸시효).
    언제: 체납 국세·고지 세액의 징수권이 언제 시효로 소멸하는지 셀 때. 부과제척기간(assessment_limitation)과 다르다 — 제척기간은 세금을 매길 수 있는 기간, 소멸시효는 매긴 세금을 걷을 수 있는 기간.
    입력: 가산세를 뺀 국세 금액, 신고분인지 고지분인지, 그 기한, 있으면 중단·정지 사유.
    결과: 시효기간(5억원 이상 10년·그 밖 5년), 기산일, 중단을 반영한 새 기산일, 정지 일수, 완성일(토요일·공휴일이면 다음 날, 이월 전 날짜 함께). 근거 국세기본법 제27조·제28조, 제4조·제5조.
    중단·정지 사유에 해당하는지는 판정하지 않고 입력한 대로 센다. 기한 2016-01-01~2027-12-31만. 국외 체류는 6개월 이상(첫날 빼고 셈) 계속된 기간만 받음. 지방세는 지방세기본법 제39조라 범위 밖."""
    try:
        return _acc.collection_prescription(
            tax_amount, start, due,
            [{"kind": i.kind, "until": i.until.isoformat(), "on": i.on.isoformat() if i.on else None} for i in (interruptions or [])],
            [{"kind": s.kind, "from": s.start.isoformat(), "to": s.end.isoformat()} for s in (suspensions or [])])
    except ValueError as exc:
        return {"error": str(exc)}


TOOLS = (
    Tool(
        fn=tax_accrual_date, group="vat",
        ko="납세의무 성립일·확정 방식 — 세목별 성립시기(예정신고·중간예납·원천징수·가산세 포함)와 신고·결정·자동 확정 구분",
        en="When a national tax liability accrues and how it becomes fixed, by tax type",
        sample={"tax": "부가가치세 예정신고", "base_date": "2026-03-31"},
        options=_READ_ONLY,
    ),
    Tool(
        fn=collection_prescription, group="vat",
        ko="국세징수권 소멸시효 — 5억원 이상 10년·그 밖 5년, 기산일, 중단·정지 반영 완성일",
        en="Extinctive prescription of national tax collection (5 or 10 years) with interruption and suspension",
        sample={"tax_amount": 30_000_000, "start": "고지", "due": "2021-03-31",
                "interruptions": [{"kind": "독촉", "until": "2021-04-30"}]},
        options=_READ_ONLY,
    ),
)
