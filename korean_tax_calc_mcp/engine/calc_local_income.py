"""거주자의 일반 종합소득에 대한 개인지방소득세 확정신고 계산."""
import json
from datetime import date
from pathlib import Path
from typing import Any

from . import errors
from . import verified2027
from .inputs import is_impossible_ymd
from .calc_income import income_tax
from .rate_table import select_rate
from .exact import floor_won
from .rounding import PAY_KEY, pay_amount


_RULES = json.loads(
    (Path(__file__).resolve().parents[1] / "data" / "local_income_rules.json").read_text(encoding="utf-8")
)


# 2027 귀속: 지방세법 2027.1.1. 시행본(법률 제21308호) 대조. 제93조제18항(가상자산소득 결정세액)은 2027.1.1. 시행(법률 제19230호 부칙 제1조제4호,
# 적용례 법률 제17769호 부칙 제6조)이지만, 그 조문이 가리키는 소득세법 제21조제1항제27호 가상자산소득 과세는 2026.12.22. 개정(법률 제22151호 —
# 법률 제17757호 부칙 제5조 개정)으로 2029.1.1. 이후 양도·대여분부터라 2027 귀속에는 그 소득이 생기지 않는다.
_RECORDS_2027 = [
    f"지방세법 제91조·제92조(표준세율)·제93조제1항·제94조·제95조·제100조 — 2027.1.1. 시행본(법률 제21308호)이 대조일 현재 시행본과 같음(대조일 {verified2027.VERIFIED_ON_TEXT})",
    "지방세법 제93조제18항(가상자산소득에 대한 개인지방소득세 결정세액 = (기타소득금액 − 250만원) × 1천분의 20)이 2027.1.1. 시행(법률 제19230호 부칙 제1조제4호, "
    "법률 제17769호 부칙 제6조: 시행일 이후 양도·대여분부터). 다만 소득세법의 가상자산소득 과세(제21조제1항제27호)는 2026.12.22. 개정(법률 제22151호)으로 "
    f"2029.1.1. 이후 양도·대여분부터 적용되어 2027년 귀속에는 이 계산이 생기지 않음(대조일 {verified2027.VERIFIED_ON_TEXT}) — 이 도구는 가상자산소득분을 계산하지 않음",
    verified2027.same("소득세법", "제55조제1항(income_tax 기록 확인용 기본세율)"),
    verified2027.no_pending("지방세법 시행령", "제92조제3항(분납)"),
    verified2027.no_pending("지방세기본법", "제59조"),
    verified2027.no_pending("국고금 관리법", "제47조제1항"),
    verified2027.LIMIT,
]


def daily_local_withholding(national_tax: int, payment_year: int, work_days: int = 1) -> dict:
    """거주자 한 사람에게 한 번에 지급하는 일급의 국세 합계로 특별징수액을 계산한다."""
    rule = _RULES["daily_withholding"]
    first, last = rule["payment_years"]
    if not first <= payment_year <= last:
        raise ValueError("해당 지급연도의 특별징수 세율을 확인하세요.")
    amount = national_tax * rule["percent_of_withheld_income_tax"] // 100
    pay_label = "지방세 납부액(1일분 단독 지급)" if work_days == 1 else "지방세 납부액(합산 지급)"
    return {
        "개인지방소득세 특별징수세액": amount,
        pay_label: pay_amount(amount),
    }


def _installments(year: int, payable: int, filing_date: str | None) -> dict:
    rule = _RULES["installments"]
    # 일자를 생략하면 일반 정기 확정신고 기간의 첫날을 기준으로 한다.
    try:
        filed = date(year + 1, 5, 1) if filing_date is None else date.fromisoformat(filing_date)
    except (TypeError, ValueError):
        return errors.error("확정신고일(filing_date)을 YYYY-MM-DD로 입력하세요.")
    if filing_date is not None and filing_date != filed.isoformat():
        return errors.error("확정신고일(filing_date)을 YYYY-MM-DD로 입력하세요.")
    if filed.year < year:
        return errors.error("귀속연도 이후의 확정신고일을 YYYY-MM-DD로 입력하세요.")

    guidance = {
        "as_of": filed.isoformat(),
        "기준일 구분": "정기 확정신고 가정" if filing_date is None else "입력한 확정신고일",
        "근거": rule["basis"] + ", " + rule["application"],
        "요건 확인": (
            "세법 조문 MCP의 law_article에서 as_of를 확정신고일로 지정해 거주자·확정신고 요건을 확인하세요. "
            "2023년 3월 14일 개정법 부칙 제7조에서 최초 적용 신고일과 수정신고 제외를 함께 확인하세요."
        ),
    }
    minimum = rule["minimum_exclusive"]
    if filed.isoformat() < rule["first_final_return"]:
        return errors.with_kind({"상태": "지원 밖", "error": "분납 적용 전 확정신고입니다.", **guidance}, errors.OUT_OF_RANGE)
    if payable <= minimum:
        return {"상태": "분납 대상 아님", "납부할 금액": payable, "분납할 금액": 0,
                "분납 안내": guidance}

    if payable <= rule["middle_band_maximum"]:
        deferred = payable - minimum
    else:
        deferred = pay_amount(payable * rule["upper_band_max_percent"] // 100)
    return {
        "1차 납부액": payable - deferred,
        "2차 납부액(최대)": deferred,
        "2차 납부기한": "납부기한이 지난 후 2개월 이내",
        "끝수 근거": "지방세기본법 제59조, 국고금 관리법 제47조제1항 및 같은 법 시행령 제109조의2제1항",
        **guidance,
    }


def _won(value: Any, name: str) -> int:   # 정수가 아니면 아래에서 ValueError
    if type(value) is not int or value < 0:
        raise ValueError(f"{name}에 0 이상의 원 단위 정수가 필요합니다.")
    return value


def _linked_tax_base(year: int, call: dict) -> int:
    """income_tax 호출 기록의 원래 인자와 응답이 한 계산에 해당하는지 확인한다."""
    if not isinstance(call, dict) or call.get("tool") != "income_tax":
        raise ValueError("종합소득세 income_tax의 도구명·원래 입력·결과를 함께 넘겨 주세요.")
    args, data = call.get("args"), call.get("data")
    if not isinstance(args, dict) or type(args.get("year")) is not int or args["year"] != year:
        raise ValueError("국세 계산의 귀속연도가 없거나 지방세 귀속연도와 다릅니다.")
    base = _won(args.get("base"), "국세 과세표준")
    if not isinstance(data, dict) or "error" in data or not isinstance(data.get("결과"), dict):
        raise ValueError("국세 계산에 성공한 원래 결과가 필요합니다.")
    national_tax = _won(data["결과"].get("산출세액"), "국세 산출세액")
    reference = select_rate("vat_local.linked_national_year", year)
    if national_tax != income_tax(base, reference.value if reference else year):      # 2027 귀속: 소득세법 제55조①이 그대로 — 2026 세율표
        raise ValueError("국세 산출세액이 원래 귀속연도·과세표준으로 계산한 금액과 다릅니다.")
    return base


def _prepaid_total(year: int, payments: list[dict] | None) -> int:
    if payments is None:
        return 0
    if not isinstance(payments, list):
        raise ValueError("기납부 내역을 year·kind·amount가 있는 목록으로 입력하세요.")
    total = 0
    for payment in payments:
        if not isinstance(payment, dict) or payment.get("kind") not in ("특별징수", "수시부과"):
            raise ValueError("기납부 유형은 개인지방소득세 특별징수·수시부과만 지원합니다.")
        if type(payment.get("year")) is not int or payment["year"] != year:
            raise ValueError("기납부 내역의 귀속연도가 없거나 신고 귀속연도와 다릅니다.")
        total += _won(payment.get("amount"), "지방세 기납부세액")
    return total


def local_comprehensive_income_tax(
    year: int,
    *,
    tax_base: int | None = None,
    national_call: dict | None = None,
    income_type: str = "종합소득",
    local_credit: int = 0,
    local_reduction: int = 0,
    prepayments: list[dict] | None = None,
    request: str = "확정신고",
    filing_date: str | None = None,
) -> dict:
    """거주자의 일반 종합소득분을 표준세율로 계산한다. 금액은 원 단위다.

    확정 과세표준 또는 income_tax 호출 기록 {tool, args, data} 중 하나를 받는다.
    args는 국세 호출의 year·base, data는 해당 호출의 응답이다.
    local_credit·local_reduction은 해당 연도 지방세 적용 요건을 확인한 공제·감면액이다.
    prepayments는 같은 귀속연도의 지방세 내역 [{year, kind: 특별징수 또는 수시부과, amount}]이다.
    조례 가감세율, 분리과세·비교과세 등 특례, 가산세는 지원 범위 밖이다.
    """
    if request not in ("확정신고", "분납", "분할납부"):
        return errors.with_kind({"상태": "지원 밖", "error": f"request={request!r} — '확정신고'·'분납'·'분할납부' 가운데 하나(종합소득분 확정신고와 분납을 지원). 일용근로 특별징수는 daily_worker_withholding에서 계산하세요."})
    if income_type != "종합소득":
        return errors.error("거주자의 일반 종합소득분만 지원합니다. 소득 유형을 확인하세요.", kind=errors.OUT_OF_RANGE)
    if type(year) is not int or str(year) not in _RULES["years"]:
        return errors.with_kind({"error": "표준세율을 확인한 귀속연도를 입력하세요.", "지원연도": list(map(int, _RULES["years"]))}, errors.year_kind(year))
    if (tax_base is None) == (national_call is None):
        return errors.error("직접 입력한 과세표준과 국세 계산 기록 중 하나가 필요합니다.")
    try:
        base = _won(tax_base, "과세표준") if national_call is None else _linked_tax_base(year, national_call)
        _won(local_credit, "지방세 세액공제")
        _won(local_reduction, "지방세 세액감면")
        prepaid = _prepaid_total(year, prepayments)
    except ValueError as exc:
        return errors.error(str(exc), kind=errors.exception_kind(exc))

    if is_impossible_ymd(filing_date, allow_time=False):
        return errors.error("확정신고일(filing_date)을 YYYY-MM-DD로 입력하세요.")
    schedule = _RULES["schedules"][_RULES["years"][str(year)]]
    brackets = schedule["brackets"]
    lower, fixed, rate = next((row for row in reversed(brackets) if base > row[0]), brackets[0])
    gross = fixed + floor_won(base - lower, rate, div=1000)
    relief = min(gross, local_credit + local_reduction)
    decided = gross - relief
    balance = decided - prepaid
    payable = pay_amount(max(0, balance))
    response: dict[str, Any] = {
        "결과": {
            "귀속연도": year, "과세표준": base,
            "구간 기준금액": lower, "구간 기본세액": fixed, "한계세율(천분율)": rate,
            "산출세액": gross, "입력 세액공제": local_credit, "입력 세액감면": local_reduction,
            "적용 공제·감면 합계": relief, "결정세액": decided, "기납부세액": prepaid,
            "차감납부세액": balance, PAY_KEY: payable,
            "환급·충당 대상액": max(0, -balance),
        },
        "계산 범위": "거주자의 일반 종합소득분 표준세율, 가산세 없는 확정신고",
        "근거": {
            "과세표준·세율": "지방세법 제91조제1항·제92조제1항 및 제3항",
            "세율 적용례": schedule["application"], "세율 원문": schedule["source"],
            "공제·감면": "지방세법 제93조제1항·제94조",
            "기납부·환급 또는 충당": "지방세법 제95조제3항·제100조제2항",
            "납부 끝수": "지방세기본법 제59조, 국고금 관리법 제47조제1항",
            "법령 확인 기준일": _RULES["checked_on"],
        },
    }
    if year == verified2027.YEAR_2027_START.year:
        response["대조"] = _RECORDS_2027
    if request in ("분납", "분할납부"):
        installments = _installments(year, payable, filing_date)
        if "error" in installments:
            return installments
        if "상태" in installments:
            return {**response, **installments}
        response["결과"]["분납"] = installments
    return response
