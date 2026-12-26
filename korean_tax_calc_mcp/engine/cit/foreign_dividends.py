"""외국자회사 배당의 익금불산입과 외국납부세액공제 적용 여부를 판정한다."""
from dataclasses import dataclass
from fractions import Fraction

from ..errors import input_error
from .dividends import _date_key

# ── 도구 1: 외국자회사 수입배당금 — 익금불산입 vs 외국납부세액공제 ──────────────────────
# SPEC_foreign_sub_tools_1110 §1. 근거: 법인세법 제18조의4·제57조·시행령 제18조·제57조·제94조·제21조, 부칙 법률 19193호.


@dataclass(frozen=True)
class _DividendFacts:
    received_on: str
    ownership: float
    held_months: int
    dividend: int
    foreign_withholding: int
    subsidiary_tax: int
    subsidiary_income: int
    resource_dev: bool
    in_kind: bool
    hybrid: bool
    cfc_low_tax: bool
    cfc_no_retained: bool
    borrowing_interest: int | None
    sub_book_days: int | None
    assets_days: int | None
    ymd: int
    has_subsidiary_tax: bool


def _foreign_dividend_amounts(facts):
    # ── 지분율 요건 ─────────────────────────────────────────────────────
    # 2023.1.1. 이후 수령: 10%(자원개발 5%), 그 전: 25%
    if facts.ymd >= 20230101:
        기준지분 = 0.10 if not facts.resource_dev else 0.05
    else:
        기준지분 = 0.25 if not facts.resource_dev else 0.05
    지분충족 = facts.ownership >= 기준지분
    보유충족 = facts.held_months >= 6

    # ── 조세특례제한법 제23조의2(법률 제21549호, 2026.4.21. 신설) — 2026.1.1.~2026.12.31. 받은 수입배당금액 100% 익금불산입 ──
    # 부칙 제2조: 2026.1.1. 이후 외국자회사로부터 수입배당금액을 받는 경우부터 적용. 기간은 조문 자체가 2026.12.31.까지로 정함.
    특례기간 = 20260101 <= facts.ymd <= 20261231
    # 제2항: 배당 가능한 유보소득이 없어 배당간주금액이 없는 특정외국법인(국조법 제27조제1항)에서 받은 배당은
    # 법인세법 제18조의4제4항제1호에도 불구하고 100% 익금불산입
    cfc_특례 = 특례기간 and facts.cfc_low_tax and facts.cfc_no_retained

    # ── 익금불산입 요건 판정 ─────────────────────────────────────────────
    요건충족 = (facts.ymd >= 20230101) and 지분충족 and 보유충족 and (not facts.hybrid) and ((not facts.cfc_low_tax) or cfc_특례)

    판단 = []
    if facts.ymd < 20230101:
        판단.append({"항목": "적용 시기", "결론": f"수령일 {facts.received_on} → 2023.1.1. 이전(부칙 제19조 종전 규정 적용)", "근거": "법률 19193호 부칙 제19조"})
    elif facts.ymd >= 20230101:
        판단.append({"항목": "적용 시기", "결론": f"수령일 {facts.received_on} → 2023.1.1. 이후(부칙 제4조)", "근거": "법률 19193호 부칙 제4조"})
    if not 보유충족:
        판단.append({"항목": "보유기간", "결론": f"보유 {facts.held_months}개월 < 6개월 → 익금불산입 대상 아님(시행령 제18조제1항)", "근거": "법인세법 시행령 제18조제1항"})
    if not 지분충족:
        판단.append({"항목": "지분율", "결론": f"지분율 {facts.ownership:.0%} < {기준지분:.0%}{'(자원개발 5%)' if facts.resource_dev else ''} → 익금불산입 대상 아님", "근거": "법인세법 제18조의4제1항"})
    if facts.hybrid:
        판단.append({"항목": "혼성금융상품", "결론": "혼성금융상품 해당 → 익금불산입 제외(제18조의4제4항제2호)", "근거": "법인세법 제18조의4제4항제2호"})
    if facts.cfc_low_tax and not cfc_특례:
        판단.append({"항목": "특정외국법인", "결론": "특정외국법인 저세율(국조법 제27조) → 익금불산입 제외(제18조의4제4항제1호)", "근거": "법인세법 제18조의4제4항제1호"})

    주의 = []
    if cfc_특례:
        판단.append({"항목": "특정외국법인 배당 특례", "결론": "배당 가능한 유보소득이 없어 배당간주금액이 없는 특정외국법인에서 2026년에 받은 배당 → "
                     "법인세법 제18조의4제4항제1호에도 불구하고 100% 익금불산입(조세특례제한법 제23조의2제2항)", "근거": "조세특례제한법 제23조의2제2항"})
    if 요건충족 and 특례기간:
        제도 = "익금불산입"
        # 조세특례제한법 제23조의2제1항·제2항: 수입배당금액의 100분의 100. 제3항: 차입금 이자가 있으면 시행령 제20조제2항 차감금액을 뺌(0 미만이면 0)
        # 원 미만 처리 규정이 조문에 없음 → 중간값(차감금액)은 자르지 않고 분수 그대로 빼고, 최종 익금불산입액만 원 미만 절사
        차감금액 = Fraction(0)
        if facts.borrowing_interest:
            차감금액 = Fraction(facts.borrowing_interest * facts.sub_book_days, facts.assets_days)
        익금불산입액 = max(int(Fraction(facts.dividend) - 차감금액), 0)        # int(): 0 이상 값의 원 미만 절사
        익금산입액 = facts.dividend - 익금불산입액
        if facts.borrowing_interest:
            주의.append("원 미만 처리 규정 없음 — 최종 금액에서 절사")
        판단.append({"항목": "적용 시기(조특법 특례)", "결론": f"수령일 {facts.received_on} → 2026.1.1.~2026.12.31. 수령분, 익금불산입률 100%(법인세법 제18조의4제1항의 95% 대신)",
                     "근거": "조세특례제한법 제23조의2제1항, 법률 제21549호(2026.4.21.) 부칙 제2조"})
        if facts.borrowing_interest:
            _차감표시 = (f"{int(차감금액):,}원" if 차감금액.denominator == 1
                        else f"{int(차감금액):,}원 + {차감금액 - int(차감금액)}원(원 미만 그대로)")
            판단.append({"항목": "차입금 이자 차감", "결론": f"{facts.borrowing_interest:,} × {facts.sub_book_days:,} ÷ {facts.assets_days:,} = {_차감표시} → "
                         f"익금불산입액 {facts.dividend:,} − {_차감표시} = {익금불산입액:,}(최종 금액에서 원 미만 절사)",
                         "근거": "조세특례제한법 제23조의2제3항, 시행령 제20조제2항"})
        else:
            주의.append("2026년 수령분 100% 특례는 그 사업연도에 지급한 차입금 이자가 있으면 '이자 × 외국자회사 주식 장부가액 일별 잔액 합계 ÷ 자산총액 일별 잔액 합계'를 빼고 익금불산입함"
                        "(조세특례제한법 제23조의2제3항, 시행령 제20조제2항) — 이자가 있으면 borrowing_interest·subsidiary_book_value_daily_sum·total_assets_daily_sum을 넣을 것. 지금은 이자 없음으로 계산")
        주의.append("차감금액은 외국자회사별 금액의 합계를 그 사업연도 수입배당금액 합계에서 뺌(제23조의2제3항) — 외국자회사가 여럿이면 자회사별로 따로 넣은 결과를 합산해 확인")
        직접외국납부세액 = 0
        간접외국납부세액 = 0
        공제대상_외국법인세액 = 0
        grossup = 0
        외국세_손금불산입 = facts.foreign_withholding
        판단.append({"항목": "제도 적용", "결론": "조세특례제한법 제23조의2에 따라 법인세법 제18조의4제1항을 적용(익금불산입률 100%) — 제57조제7항에 따라 외국납부세액공제 불가",
                     "근거": "조세특례제한법 제23조의2·법인세법 제18조의4제1항·제57조제7항"})
        근거 = ("조세특례제한법 제23조의2(외국자회사 수입배당금의 익금불산입 특례, 2026.1.1.~12.31. 수령분 100%)·시행령 제20조, 법률 제21549호 부칙 제2조, "
                "법인세법 제18조의4(수입배당금 익금불산입)·제57조제7항(익금불산입 배당은 외국납부세액공제 배제)·제21조제1호(외국납부 세액은 손금불산입)")
        서식 = "외국자회사 수입배당금액 명세서(제18조의4제5항)"
    elif 요건충족:
        제도 = "익금불산입"
        익금불산입액 = facts.dividend if facts.in_kind else int(facts.dividend * 95 // 100)          # trunc(dividend × 95/100), 원 미만 절사
        익금산입액 = facts.dividend - 익금불산입액
        직접외국납부세액 = 0
        간접외국납부세액 = 0
        공제대상_외국법인세액 = 0
        grossup = 0
        외국세_손금불산입 = facts.foreign_withholding
        if facts.in_kind:
            판단.append({"항목": "현물배당 100% 익금불산입", "결론": "외국손자회사 주식 전부의 현물배당으로 제5항 세 요건을 모두 충족한다고 입력됨 → 95% 대신 100% 익금불산입. 요건 충족 여부는 판단하지 않음",
                         "근거": "법인세법 제18조의4제5항, 법률 제22148호 부칙 제4조"})
            주의.append("과세표준 신고 때 제5항 각 호의 사실을 증명하는 서류를 명세서와 함께 제출(법인세법 제18조의4제6항제2호)")
        판단.append({"항목": "제도 적용", "결론": "제18조의4 제1항 익금불산입 적용 — 제57조제7항에 따라 외국납부세액공제 불가",
                     "근거": "법인세법 제18조의4제1항·제57조제7항"})
        근거 = "법인세법 제18조의4(수입배당금 익금불산입)·제57조제7항(익금불산입 배당은 외국납부세액공제 배제)·제21조제1호(외국납부 세액은 손금불산입)"
        서식 = "외국자회사 수입배당금액 명세서(제18조의4제5항)"
    else:
        제도 = "외국납부세액공제"
        익금불산입액 = 0
        익금산입액 = facts.dividend
        직접외국납부세액 = facts.foreign_withholding
        # 간접외국납부세액: 지분율 충족 + subsidiary_tax·subsidiary_income 있으면 계산
        간접충족 = 지분충족 and (facts.subsidiary_tax is not None and facts.subsidiary_tax > 0) and (facts.subsidiary_income is not None and facts.subsidiary_income > 0)
        if 간접충족 and (facts.subsidiary_income - facts.subsidiary_tax) > 0:
            간접외국납부세액 = int(facts.subsidiary_tax * facts.dividend // (facts.subsidiary_income - facts.subsidiary_tax))
        else:
            간접외국납부세액 = 0
        grossup = 간접외국납부세액
        if 지분충족 and not facts.has_subsidiary_tax:
            판단.append({"항목": "간접외국납부세액", "결론": "자회사 법인세액·소득금액(subsidiary_tax·subsidiary_income)을 넣지 않아 간접외국납부세액은 0으로 둠 — 둘 다 넣으면 계산",
                         "근거": "법인세법 제57조제4항"})
        공제대상_외국법인세액 = 직접외국납부세액 + 간접외국납부세액
        외국세_손금불산입 = 0
        # 사유 기록
        if facts.ymd < 20230101:
            판단.append({"항목": "제도 적용", "결론": "수령일이 2023.1.1. 전 → 종전 규정 적용, 외국납부세액공제(부칙 제19조)", "근거": "법률 19193호 부칙 제19조"})
        if not 보유충족:
            판단.append({"항목": "제도 적용", "결론": "보유 6개월 미만 → 외국납부세액공제", "근거": "법인세법 시행령 제18조제1항"})
        if not 지분충족:
            판단.append({"항목": "제도 적용", "결론": f"지분율 {facts.ownership:.0%} < {기준지분:.0%} → 외국납부세액공제", "근거": "법인세법 제18조의4제1항"})
        if facts.cfc_low_tax:
            판단.append({"항목": "제도 적용", "결론": "특정외국법인 저세율 → 외국납부세액공제(제18조의4제4항제1호)", "근거": "법인세법 제18조의4제4항제1호"})
        if facts.hybrid:
            판단.append({"항목": "제도 적용", "결론": "혼성금융상품 → 외국납부세액공제(제18조의4제4항제2호)", "근거": "법인세법 제18조의4제4항제2호"})
        근거 = "법인세법 제57조(외국납부세액공제) — 직접·간접외국납부세액, 공제대상 외국법인세액"
        서식 = "외국납부세액공제 세액계산서(제57조)"

    결과 = {
        "제도": 제도,
        "수입배당금액": facts.dividend,
        "익금불산입액": 익금불산입액,
        "익금산입액": 익금산입액,
        "직접외국납부세액": 직접외국납부세액,
        "간접외국납부세액": 간접외국납부세액,
        "공제대상_외국법인세액": 공제대상_외국법인세액,
        "Gross_up_익금산입": grossup,
        "외국세_손금불산입": 외국세_손금불산입,
    }
    return {
        "결과": 결과,
        "판단": 판단,
        "근거": 근거,
        "서식": 서식,
        "주의": 주의,
    }


def foreign_subsidiary_dividend(args: dict):
    """외국자회사 수입배당금: 익금불산입(제18조의4) vs 외국납부세액공제(제57조) 판정·계산.

    입력(dict): received_on(YYYY-MM-DD 필수), ownership_ratio(0<r≤1 필수), held_months(int≥0 필수),
      dividend(원 int>0 필수), foreign_withholding(원 int≥0, 기본 0), subsidiary_tax(원, 선택),
      subsidiary_income(원, 선택), hybrid(bool 기본 False), cfc_low_tax(bool 기본 False),
      resource_development(bool 기본 False), cfc_no_retained_earnings(bool 기본 False — 배당간주금액이 없는 특정외국법인, 조특법 제23조의2제2항),
      borrowing_interest·subsidiary_book_value_daily_sum·total_assets_daily_sum(원, 선택 — 조특법 제23조의2제3항 차입금 이자 차감).
    2026.1.1.~2026.12.31. 수령분은 조세특례제한법 제23조의2(법률 제21549호)로 익금불산입률 100%(차입금 이자 차감 후).
    반환: {"결과": {제도, 수입배당금액, 익금불산입액, 익금산입액, 직접외국납부세액, 간접외국납부세액,
                     공제대상_외국법인세액, Gross_up_익금산입, 외국세_손금불산입},
           "판단": [...], "근거": "...", "서식": "..."} 또는 {"error": ...}.
    """
    received_on = args.get("received_on", "")
    ownership = args.get("ownership_ratio", 0)
    held_months = args.get("held_months", 0)
    dividend = args.get("dividend", 0)
    foreign_withholding = args.get("foreign_withholding", 0) or 0
    _tax_in, _inc_in = args.get("subsidiary_tax", None), args.get("subsidiary_income", None)
    subsidiary_tax = _tax_in or 0
    subsidiary_income = _inc_in or 0
    hybrid = bool(args.get("hybrid", False))
    cfc_low_tax = bool(args.get("cfc_low_tax", False))
    resource_dev = bool(args.get("resource_development", False))
    cfc_no_retained = args.get("cfc_no_retained_earnings", False)
    borrowing_interest = args.get("borrowing_interest", None)
    sub_book_days = args.get("subsidiary_book_value_daily_sum", None)
    assets_days = args.get("total_assets_daily_sum", None)

    # ── 입력 검증 ──────────────────────────────────────────────────────
    in_kind = args.get("in_kind_restructuring", False)
    if not isinstance(in_kind, bool):
        return {"error": "입력 오류: in_kind_restructuring — true 또는 false로 넣으세요"}
    if not isinstance(cfc_no_retained, bool):
        return {"error": "입력 오류: cfc_no_retained_earnings — true 또는 false로 넣으세요"}
    for _k, _v in (("borrowing_interest", borrowing_interest), ("subsidiary_book_value_daily_sum", sub_book_days),
                   ("total_assets_daily_sum", assets_days)):
        if _v is not None and (not isinstance(_v, int) or isinstance(_v, bool) or _v < 0):
            return {"error": f"입력 오류: {_k} — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if borrowing_interest and (sub_book_days is None or not assets_days):
        return input_error("borrowing_interest(차입금 이자)를 넣으면 subsidiary_book_value_daily_sum(외국자회사 주식 장부가액 일별 잔액 합계)과 "
                         "total_assets_daily_sum(자산총액 일별 잔액 합계, 0 초과)도 필요 — 조세특례제한법 시행령 제20조제2항 차감금액 = 이자 × 장부가액 합계 ÷ 자산총액 합계")
    if sub_book_days is not None and assets_days and sub_book_days > assets_days:
        return {"error": "입력 오류: subsidiary_book_value_daily_sum이 total_assets_daily_sum보다 큼"}
    if not isinstance(received_on, str) or received_on == "":
        return {"error": "입력 오류: received_on(YYYY-MM-DD) 필요"}
    try:
        ymd = _date_key(received_on)
        if len(received_on) != 10 or received_on[4] != "-" or received_on[7] != "-":
            raise ValueError
    except Exception:
        return {"error": "입력 오류: received_on — YYYY-MM-DD 형식의 실제 날짜로 넣으세요(예: 2025-03-31)"}
    if not (0 < ownership <= 1):
        return {"error": "입력 오류: ownership_ratio는 0 초과 1 이하"}
    if not isinstance(held_months, int) or held_months < 0:
        return {"error": "입력 오류: held_months — 0 이상의 정수로 넣으세요(예: 12)"}
    if not isinstance(dividend, int) or dividend <= 0:
        return {"error": "입력 오류: dividend — 0보다 큰 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if not isinstance(foreign_withholding, int) or foreign_withholding < 0:
        return {"error": "입력 오류: foreign_withholding — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if not isinstance(subsidiary_tax, int) or subsidiary_tax < 0:
        return {"error": "입력 오류: subsidiary_tax — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)"}
    if not isinstance(subsidiary_income, int):
        return {"error": "입력 오류: subsidiary_income — 원 단위 정수로 넣으세요(손실·감소는 음수, 예: -1500000)"}
    # 자회사 법인세액·소득금액은 선택 입력 — 둘 다 넣었을 때만 대소를 본다(안 넣으면 간접외국납부세액 없이 계산)
    if _tax_in is not None and _inc_in is not None and subsidiary_income <= subsidiary_tax:
        return {"error": "입력 오류: subsidiary_income(≤ subsidiary_tax) — 간접외국납부세액 계산 불가 (소득 ≤ 법인세)"}

    if in_kind and ymd < 20270101:
        return input_error(f"in_kind_restructuring — 법인세법 제18조의4제5항(현물배당 100% 익금불산입)은 2027.1.1. 이후 받는 수입배당금액부터(법률 제22148호 부칙 제4조). received_on={received_on}")
    if in_kind and ownership != 1:
        return input_error(f"in_kind_restructuring — 내국법인이 발행주식총수를 전부 소유한 외국자회사여야 함(제18조의4제5항제1호). ownership_ratio={ownership}")

    has_subsidiary_tax = _tax_in is not None and _inc_in is not None
    facts = _DividendFacts(
        received_on=received_on, ownership=ownership, held_months=held_months,
        dividend=dividend, foreign_withholding=foreign_withholding,
        subsidiary_tax=subsidiary_tax, subsidiary_income=subsidiary_income,
        resource_dev=resource_dev, in_kind=in_kind, hybrid=hybrid, cfc_low_tax=cfc_low_tax,
        cfc_no_retained=cfc_no_retained, borrowing_interest=borrowing_interest,
        sub_book_days=sub_book_days, assets_days=assets_days, ymd=ymd,
        has_subsidiary_tax=has_subsidiary_tax
    )
    return _foreign_dividend_amounts(facts)
