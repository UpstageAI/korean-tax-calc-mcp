"""결손금 소급공제 — 개인 중소기업 환급(소득세법 제85조의2)과 환급 뒤 경정에 따른 추가 환급·징수.

대조한 원문(2026-12-24): 소득세법 제85조의2, 시행령 제149조의2, 법인세법 제72조, 시행령 제110조.
- 환급세액: 직전 산출세액 − (직전 과세표준 − 소급공제 결손금)에 직전 세율을 적용한 산출세액. 한도는 법인이 직전 산출세액 − 공제·감면세액,
  개인이 직전 과세기간 그 중소기업 사업소득에 부과된 종합소득 결정세액.
- 결손금이 줄면: 당초 환급세액 × (감소된 결손금 − 소급공제받지 않은 결손금) ÷ 소급공제 결손금(소급공제받지 않은 결손금이 먼저 감소).
- 직전 연도 과세표준·세액이 달라지면: 환급세액을 다시 계산해 차액을 추가 환급하거나 징수.
- 이자상당액: 당초 환급세액 통지일 다음 날부터 고지일까지 1일 10만분의 22.
개인은 직전 과세기간 종합소득이 전부 그 중소기업 사업소득인 경우만 계산한다(다른 소득이 섞인 때의 산출세액 안분은 대조하지 않음).
"""
from datetime import date
from typing import TYPE_CHECKING, Any

from . import errors
from . import calc_cit as CC
from . import calc_income as INC
from .inputs import need
from .rate_table import rate_applies, rate_bounds, rate_rows, select_rate

VERIFIED_ON = date(2026, 12, 24)
_interest_row = rate_rows("wht_loss.interest")[0]
INTEREST_FROM = _interest_row.start
_RATE_NUM, _RATE_DEN = _interest_row.value
# 직전 연도 세율표가 2016년부터. 2027 결손 연도는 직전(2026) 세율표로 계산 — 소득세법 제85조의2·법인세법 제72조와
# 시행령 제149조의2·제110조가 2027.1.1. 시행본에서 그대로(engine/verified2027.py)
YEAR_FIRST, YEAR_LAST = rate_bounds("wht_loss.supported")


def verified_2027(kind: str) -> list[str]:
    """2027 결손 연도 결과에 붙이는 대조 기록."""
    from . import verified2027 as V
    if kind == "법인":
        law, dec = V.same("법인세법", "제72조(결손금 소급공제)·제55조(세율)"), "법인세법 시행령 제110조"
    else:
        law, dec = V.same("소득세법", "제85조의2(결손금 소급공제)·제55조제1항(세율)"), "소득세법 시행령 제149조의2"
    return [law, f"{dec} — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 {V.VERIFIED_ON_TEXT})", V.LIMIT]


def _tax(kind: str, base: int, year: int) -> int:
    return CC.corp_tax(base, year) if kind == "법인" else INC.income_tax(base, year)


def _refund(kind: str, prior_year: int, prior_base: int, carryback: int, limit: int) -> tuple[int, int, int]:
    before = _tax(kind, prior_base, prior_year)
    after = _tax(kind, prior_base - carryback, prior_year)
    return min(before - after, limit), before, after


def _check_year(year) -> None:
    errors.require_year(isinstance(year, int) and not isinstance(year, bool) and select_rate("wht_loss.supported", year) is not None, year,
         f"year={year!r} — 결손금이 발생한 연도 {YEAR_FIRST}~{YEAR_LAST}만 계산합니다(직전 연도 세율표가 2016년부터).")


def personal_refund(year: int, loss: int, prior_base: int, prior_decided_tax: int, *,
                    carryback: int | None = None, prior_all_business: bool = False) -> dict:
    _check_year(year)
    need(loss > 0, "loss(결손금)는 양수여야 합니다.")
    need(prior_base >= 0 and prior_decided_tax >= 0, "직전 과세표준과 결정세액은 0 이상이어야 합니다.")
    need(carryback is None or 0 < carryback <= min(loss, prior_base),
         "carryback — 해당 과세기간 결손금과 직전 과세기간 종합소득과세표준을 넘을 수 없습니다(시행령 제149조의2제2항제2호).")
    if not prior_all_business:
        return {"판정 필요": ["직전 과세기간에 그 중소기업 사업소득 말고 다른 종합소득이 있으면 '해당 중소기업에 대한 종합소득산출세액'을 따로 나눠야 합니다. "
                          "이 도구는 직전 종합소득이 전부 그 중소기업 사업소득인 경우(prior_all_business=true)만 계산합니다. "
                          "나누는 방법은 결손금소급공제세액환급신청서(소득세법 시행규칙 별지 제40호의4서식)를 확인하세요."]}
    py = year - 1
    근거 = ["소득세법 제85조의2제1항", "소득세법 시행령 제149조의2제2항"]
    주의 = ["조세특례제한법 제6조제1항의 중소기업을 경영하는 거주자만 신청 — 요건은 판정하지 않음",
          "부동산임대업에서 생긴 결손금은 소급공제 대상이 아님(제85조의2제1항)",
          "결손 과세기간과 직전 과세기간 소득세를 모두 신고기한 안에 신고하고, 확정신고기한까지 환급신청서를 내야 함(제85조의2제2항·제4항)",
          "소급공제받은 결손금은 이월결손금 공제에서 이미 공제받은 것으로 봄 — 남은 금액만 이월",
          "뒤에 결손금이 줄거나 직전 과세기간 세액이 경정되면 loss_carryback_reassessment로 추가 환급·징수액을 계산"]
    if rate_applies("wht_loss.temporary_carryback", year):
        주의.append(f"{year}.12.31.이 속하는 과세연도에는 결손금 소급공제 한시 특례(당시 조세특례제한법 제8조의4)가 있었음 — 이 도구는 직전 1개 과세기간 일반 규정만 계산")
    if prior_base == 0 or prior_decided_tax == 0:
        return {"결과": {"환급세액": 0, "소급공제_결손금": 0, "이월할_결손금": loss},
                "판단": ["직전 과세기간에 그 중소기업 사업소득에 부과된 결정세액이 없어 환급할 세액이 없음 — 결손금은 전부 이월"],
                "근거": ", ".join(근거), "주의": 주의, "원문 대조일": VERIFIED_ON.isoformat()}
    x = min(loss, prior_base) if carryback is None else carryback
    refund, before, after = _refund("개인", py, prior_base, x, prior_decided_tax)
    계산 = {"직전_과세기간": py, "직전_산출세액": before, "소급공제_후_산출세액": after, "차액": before - after,
          "한도(직전 결정세액)": prior_decided_tax,
          "산식": "직전 산출세액 − (직전 과세표준 − 소급공제 결손금) × 직전 과세기간 세율, 한도 = 직전 과세기간 그 중소기업 사업소득에 부과된 결정세액"}
    판단 = [f"{py}년 산출세액 {before:,}원 − (과세표준 {prior_base:,} − 소급공제 {x:,})에 {py}년 세율을 적용한 {after:,}원 = {before - after:,}원"]
    if before - after > prior_decided_tax:
        lo, hi = 0, x                 # 한도만큼 환급받는 가장 작은 소급공제액
        while lo < hi:
            mid = (lo + hi) // 2
            if before - _tax("개인", prior_base - mid, py) >= prior_decided_tax:
                hi = mid
            else:
                lo = mid + 1
        계산["한도만큼_환급받는_최소_소급공제액"] = lo
        판단.append(f"환급은 직전 결정세액 {prior_decided_tax:,}원이 한도 — 소급공제는 {lo:,}원만 신청하고 나머지 {loss - lo:,}원을 이월하면 환급액은 같고 이월결손금이 더 남음")
    return {"결과": {"환급세액": refund, "소급공제_결손금": x, "이월할_결손금": loss - x},
            "계산": 계산, "판단": 판단, "근거": ", ".join(근거), "주의": 주의, "원문 대조일": VERIFIED_ON.isoformat()}


def _interest(kind: str, amount: int, notified_on: date | None, billed_on: date | None, 주의: list) -> dict:
    if amount <= 0:
        return {}
    if notified_on is None or billed_on is None:
        주의.append("이자상당액은 notified_on(당초 환급세액 통지일)과 billed_on(징수세액 고지일)을 넣으면 계산")
        return {}
    need(billed_on >= notified_on, "billed_on(고지일)은 notified_on(통지일) 이후여야 합니다.")
    rate = select_rate("wht_loss.interest", notified_on)
    if rate is None:
        주의.append("통지일이 2022-02-15 전이면 그 전 기간의 이자율이 달라 이자상당액을 계산하지 않음 — 당시 시행령과 부칙을 확인")
        return {}
    days = (billed_on - notified_on).days          # 통지일 다음 날부터 고지일까지
    numerator, denominator = rate.value
    interest = amount * days * numerator // denominator
    if kind == "법인":
        주의.append("과다 환급에 정당한 사유가 있으면 국세기본법 시행령 제43조의3제2항 본문 이자율을 적용(법인세법 시행령 제110조제4항제2호 단서) — 이 도구는 1일 10만분의 22로 계산")
    else:
        주의.append("이자율은 국세기본법 시행령 제27조의4제1항의 율(1일 10만분의 22)로 계산(소득세법 시행령 제149조의2제4항)")
    return {"이자상당액": interest, "이자_일수": days, "징수할_합계": amount + interest}


def reassessment(kind: str, year: int, original_refund: int, carryback: int, *, loss: int | None = None,
                 reduced_loss: int | None = None, new_prior_base: int | None = None, new_prior_limit: int | None = None,
                 notified_on: date | None = None, billed_on: date | None = None) -> dict:
    need(kind in ("법인", "개인"), "kind는 법인·개인 중 하나여야 합니다.")
    _check_year(year)
    need(original_refund > 0 and carryback > 0, "original_refund(당초 환급세액)와 carryback(소급공제 결손금)은 양수여야 합니다.")
    need((reduced_loss is None) != (new_prior_base is None),
         "reduced_loss(결손금 감소)와 new_prior_base(직전 연도 과세표준 변경) 중 하나만 넣으세요.")
    법 = "법인세법 제72조" if kind == "법인" else "소득세법 제85조의2"
    령 = "법인세법 시행령 제110조" if kind == "법인" else "소득세법 시행령 제149조의2"
    주의: list[str] = []
    결과: dict[str, Any]
    if reduced_loss is not None:
        need(loss is not None and loss >= carryback, "결손금 감소를 계산하려면 loss(당초 결손금)가 필요하고 carryback 이상이어야 합니다.")
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert loss is not None  # 바로 위 need에서 확인
        need(0 < reduced_loss <= loss, "reduced_loss(감소된 결손금액)는 0보다 크고 당초 결손금 이하여야 합니다.")
        not_carried = loss - carryback
        excess = max(0, reduced_loss - not_carried)
        collect = original_refund * excess // carryback
        결과 = {"구분": "징수" if collect else "변동 없음", "징수세액": collect,
              "소급공제받지_않은_결손금": not_carried, "소급공제분에서_감소된_결손금": excess}
        판단 = [f"감소된 결손금 {reduced_loss:,}원 중 소급공제받지 않은 결손금 {not_carried:,}원이 먼저 감소 — 초과 {excess:,}원",
              f"당초 환급세액 {original_refund:,} × {excess:,} ÷ 소급공제 결손금 {carryback:,} = {collect:,}원"]
        결과.update(_interest(kind, collect, notified_on, billed_on, 주의))
        근거 = f"{법}제5항제1호, {령}제{'3' if kind == '법인' else '4'}항"
    else:
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert new_prior_base is not None  # reduced_loss가 None이면 위 need(둘 중 하나만)로 new_prior_base가 있음
        need(new_prior_base >= 0, "new_prior_base는 0 이상이어야 합니다.")
        need(new_prior_limit is not None and new_prior_limit >= 0,
             "new_prior_limit(경정 후 한도 — 법인: 직전 산출세액 − 공제·감면세액, 개인: 직전 그 중소기업 사업소득에 부과된 결정세액)이 필요합니다.")
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert new_prior_limit is not None  # 바로 위 need에서 확인
        x = min(carryback, new_prior_base)        # 과세표준을 넘는 결손금은 소급공제 결손금으로 보지 않음
        new_refund, before, after = _refund(kind, year - 1, new_prior_base, x, new_prior_limit)
        diff = new_refund - original_refund
        결과 = {"구분": "추가 환급" if diff > 0 else "징수" if diff < 0 else "변동 없음",
              "재계산_환급세액": new_refund, "당초_환급세액": original_refund,
              "추가_환급세액": max(diff, 0), "징수세액": max(-diff, 0), "인정되는_소급공제_결손금": x}
        판단 = [f"경정 후 {year - 1}년 산출세액 {before:,}원 − (과세표준 {new_prior_base:,} − 소급공제 {x:,})의 산출세액 {after:,}원 = {before - after:,}원, 한도 {new_prior_limit:,}원 → 재계산 환급세액 {new_refund:,}원"]
        if x < carryback:
            판단.append(f"소급공제 결손금 {carryback:,}원 중 경정 후 과세표준을 넘는 {carryback - x:,}원은 소급공제 결손금으로 보지 않음 — 이월결손금으로 남는지는 따로 확인")
        결과.update(_interest(kind, -diff, notified_on, billed_on, 주의))
        if diff > 0:
            주의.append("추가 환급세액의 환급가산금은 계산하지 않음")
        if kind == "개인":
            주의.append("개인은 직전 과세기간 종합소득이 전부 그 중소기업 사업소득인 경우의 계산 — 다른 소득이 있으면 산출세액 안분을 따로 확인")
        근거 = (f"{법}제6항, {령}제1항·제5항" if kind == "법인" else f"{법}제5항제2호, {령}제2항·제5항")
    주의.append("중소기업 요건을 갖추지 못하고 환급받은 경우(환급세액 전액 징수)는 이 도구로 계산하지 않음")
    return {"결과": 결과, "판단": 판단, "근거": 근거, "주의": 주의, "원문 대조일": VERIFIED_ON.isoformat()}
