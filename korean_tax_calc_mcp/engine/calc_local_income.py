"""거주자의 일반 종합소득에 대한 개인지방소득세 확정신고 계산."""
import json
from pathlib import Path

from .calc_income import income_tax
from .exact import floor_won
from .rounding import PAY_KEY, pay_amount


_RULES = json.loads(
    (Path(__file__).resolve().parents[1] / "data" / "local_income_rules.json").read_text(encoding="utf-8")
)


def _won(value: int, name: str) -> int:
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
    if national_tax != income_tax(base, year):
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
) -> dict:
    """거주자의 일반 종합소득분을 표준세율로 계산한다. 금액은 원 단위다.

    확정 과세표준 또는 income_tax 호출 기록 {tool, args, data} 중 하나를 받는다.
    args는 국세 호출의 year·base, data는 해당 호출의 응답이다.
    local_credit·local_reduction은 해당 연도 지방세 적용 요건을 확인한 공제·감면액이다.
    prepayments는 같은 귀속연도의 지방세 내역 [{year, kind: 특별징수 또는 수시부과, amount}]이다.
    조례 가감세율, 분리과세·비교과세 등 특례, 가산세·분할납부는 지원 범위 밖이다.
    """
    if income_type != "종합소득":
        return {"error": "거주자의 일반 종합소득분만 지원합니다. 소득 유형을 확인하세요."}
    if type(year) is not int or str(year) not in _RULES["years"]:
        return {"error": "표준세율을 확인한 귀속연도를 입력하세요.", "지원연도": list(map(int, _RULES["years"]))}
    if (tax_base is None) == (national_call is None):
        return {"error": "직접 입력한 과세표준과 국세 계산 기록 중 하나가 필요합니다."}
    try:
        base = _won(tax_base, "과세표준") if national_call is None else _linked_tax_base(year, national_call)
        _won(local_credit, "지방세 세액공제")
        _won(local_reduction, "지방세 세액감면")
        prepaid = _prepaid_total(year, prepayments)
    except ValueError as exc:
        return {"error": str(exc)}

    schedule = _RULES["schedules"][_RULES["years"][str(year)]]
    brackets = schedule["brackets"]
    lower, fixed, rate = next((row for row in reversed(brackets) if base > row[0]), brackets[0])
    gross = fixed + floor_won(base - lower, rate, div=1000)
    relief = min(gross, local_credit + local_reduction)
    decided = gross - relief
    balance = decided - prepaid
    return {
        "결과": {
            "귀속연도": year, "과세표준": base,
            "구간 기준금액": lower, "구간 기본세액": fixed, "한계세율(천분율)": rate,
            "산출세액": gross, "입력 세액공제": local_credit, "입력 세액감면": local_reduction,
            "적용 공제·감면 합계": relief, "결정세액": decided, "기납부세액": prepaid,
            "차감납부세액": balance, PAY_KEY: pay_amount(max(0, balance)),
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
