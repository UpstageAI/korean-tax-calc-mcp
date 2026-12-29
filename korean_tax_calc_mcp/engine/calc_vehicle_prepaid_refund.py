"""자동차세 연세액을 한꺼번에 낸 뒤 이전·말소로 돌려받는 일할 환급액과 지방세환급가산금.

대조한 원문(2026-12-24)
  지방세법 제128조제3항(연세액 일시납부), 제130조(일할계산), 시행령 제126조
  지방세기본법 제62조제1항, 시행령 제43조제1항제2호
    "소유권이전등록일ㆍ양도일이나 사용을 폐지한 날. 다만, 납부일이 … 이후인 경우에는 그 납부일" — 그 다음 날이 기산일
  이율은 시행령 제43조제2항 본문(국세 기본이자율), 끝수는 지방세기본법 제59조(국고금 관리법 제47조 준용)
환급 본세는 자동차세 일할 계산 도구와 같은 함수(prorate_vehicle_tax)로 낸다.
"""
from typing import TYPE_CHECKING
from datetime import date

from . import calc_refund_interest as RI
from .calc_vehicle_tax_proration import prorate_vehicle_tax
from .inputs import need
from .rounding import LOCAL_ROUNDING_BASIS, pay_amount

BASIS = (
    "지방세법 제128조제3항·제130조, 시행령 제126조",
    "지방세기본법 제62조제1항, 시행령 제43조제1항제2호·제2항 본문",
    "국세기본법 시행령 제43조의3제2항 본문, 시행규칙 제19조의3",
    LOCAL_ROUNDING_BASIS,
)
NOTES = (
    "연세액을 한꺼번에 신고납부한 경우(지방세법 제128조제3항)의 일할 환급만 해당 — 착오납부·이중납부 환급은 local_tax_refund_interest",
    "양도인이 동의해 양수인이 연세액을 납부한 것으로 보는 경우(지방세법 제130조제3항 단서)에는 양도인 환급이 생기지 않음 — 판정하지 않음",
    "귀속기간·기준 세액·이전등록일(양도일·사용폐지일)은 입력한 대로 계산하며 판정하지 않음 — 요건은 조문 원문으로 확인",
    RI.YEAR_DAYS_NOTE,
)


def vehicle_prepaid_refund(*, paid_on: date | None = None, event_date: date | None = None,
                           end_date: date | None = None, **proration) -> dict:
    """event_date: 소유권이전등록일·양도일 또는 사용을 폐지한 날. end_date: 충당일 또는 지급결정일."""
    base = prorate_vehicle_tax(**proration)
    dates = {"paid_on": paid_on, "event_date": event_date, "end_date": end_date}
    missing = base.get("필요_입력", []) + [name for name, value in dates.items() if value is None]
    if base["상태"] != "계산" or missing:
        out = {"상태": "미확인", "필요_입력": missing}
        if "안내" in base:
            out["안내"] = base["안내"]
        return out

    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert paid_on is not None and event_date is not None and end_date is not None  # missing이 비었으면 세 날짜 모두 있음
    r = base["결과"]
    need(date.fromisoformat(r["과세기간_시작일"]) <= event_date <= date.fromisoformat(r["과세기간_종료일"]),
         "event_date(이전등록일·양도일·사용폐지일)는 과세기간 안에 있어야 합니다.")
    need(paid_on <= end_date and event_date <= end_date, "end_date(충당일·지급결정일)는 납부일과 event_date 이후여야 합니다.")
    refund = r["환급액"]
    paid_later = paid_on > event_date
    anchor = paid_on if paid_later else event_date          # 제43조제1항제2호 본문·단서
    result = {**r, "환급 본세": refund, "납부일": paid_on.isoformat(), "이전등록일·양도일·사용폐지일": event_date.isoformat(),
              "가산금 기준일": anchor.isoformat() + ("(납부일이 더 늦음 — 제2호 단서)" if paid_later else "(제2호 본문)"),
              "계산종료일": end_date.isoformat()}
    if refund <= 0:
        result.update({"지방세환급가산금": 0, "환급 합계": 0})
        return {"상태": "계산", "근거": base["근거"], "결과": result, "법령 근거": list(BASIS),
                "주의": ["일할 계산 결과 환급액이 없음"] + list(NOTES)}

    weighted, unknown, rows = RI._accrue(refund, [(anchor, refund)], end_date)
    amount = weighted // (365 * 1000)
    interest = RI._UNKNOWN if unknown else pay_amount(amount)
    result.update({
        "가산금 기산일": rows[0]["기산일"], "구간": rows[0]["구간"],
        "지방세환급가산금": RI._UNKNOWN if unknown else amount,
        "지방세환급가산금(10원 미만 버림)": interest,
        "환급 합계": RI._UNKNOWN if unknown else refund + interest,
        "산식": "환급 본세 × 연이율 × 일수 ÷ 365를 이율 구간별로 합산, 원 미만 버림",
    })
    out = {"상태": "계산", "근거": base["근거"], "결과": result, "법령 근거": list(BASIS), "주의": list(NOTES)}
    if unknown:
        out["확인 필요"] = RI.UNKNOWN_NOTE
    RI._note_2027(out, rows, local=True)       # 2027.1.1. 이후 일수가 들면 한계를 붙인다
    return out
