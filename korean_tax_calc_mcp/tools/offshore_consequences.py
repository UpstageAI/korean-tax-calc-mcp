"""역외 한 건의 제척기간·신고 및 납부 가산세·처벌 금액 기준 대조."""

from datetime import date, timedelta
from typing import Annotated, Any, Literal

from pydantic import Field, StrictBool

from .. import tools_procedure as procedure
from ..engine import errors, offshore_crime, offshore_scope, tax_accrual
from ..engine.calc_nofiling_penalty import FIRST_DUE, SPLIT_UNTIL, TAX_TYPES, nofiling_penalty
from ..engine.rate_table import select_rate
from . import Tool
from ._common import CalendarDate, Won, _READ_ONLY
from .tax_accrual import TaxKind


def _iso(day: date | None) -> str | None:
    return day.isoformat() if day is not None else None


def _totals(principal: int, penalty: dict, late: dict | None) -> dict:
    """납부일 미입력은 미확정으로 남기고, 두 부품에 분기가 있으면 각 금액을 함께 보인다."""
    def amounts(filing_amount: int) -> dict:
        subtotal = principal + filing_amount
        out: dict = {"본세": principal, "가산세": filing_amount, "본세와 가산세 소계": subtotal,
                "납부지연가산세": None, "총액": None}
        if late is not None:
            out["납부지연가산세"] = late["가산세"]
            out["총액"] = subtotal + late["가산세"]
        if late is not None and "달리_볼_때" in late:
            alt = late["달리_볼_때"]
            out["달리_볼_때"] = {"가정": alt["가정"], "납부지연가산세": alt["가산세"], "총액": subtotal + alt["가산세"]}
        return out

    if "경우별" in penalty:
        return {"경우별": {key: amounts(case["가산세"]) for key, case in penalty["경우별"].items()}}
    return amounts(penalty["가산세"])


def offshore_consequences(
    tax: Annotated[TaxKind, Field(description="세목(tax_accrual_date와 같음). 본세 한 건 기준")],
    due_date: Annotated[CalendarDate, Field(description="법정신고기한. 일수분은 같은 날을 법정납부기한으로 봄")],
    filing: Annotated[Literal["과소신고", "무신고"], Field(description="신고 구분")],
    evaded_tax: Annotated[Won, Field(description="과소신고납부세액등 또는 무신고납부세액(원). 본세 및 미납세액")],
    fraud: Annotated[StrictBool | None, Field(description="이 건에 부정행위가 있는지. 생략하면 확인 요청")] = None,
    offshore: Annotated[StrictBool | None, Field(description="이 건이 역외거래인지. 생략하면 확인 요청")] = None,
    accrued_on: Annotated[CalendarDate | None, Field(description="납세의무 성립일")] = None,
    accrual_base: Annotated[CalendarDate | None, Field(description="성립일 계산용 기준일. 예를 들어 소득세는 과세기간 종료일")] = None,
    offshore_kind: Annotated[Literal["국제거래", "국외자산·용역"] | None, Field(description=offshore_scope.KIND_DESC)] = None,
    traded_on: Annotated[CalendarDate | None, Field(description="역외 거래일. 부정행위 가산세율의 개정 경계에 사용")] = None,
    fraud_tax: Annotated[Won | None, Field(description="과소신고 중 부정행위로 인한 세액. 제3조 대조에도 이 금액 사용")] = None,
    books_or_corporation: Annotated[StrictBool, Field(description="복식부기의무자 또는 법인 여부")] = False,
    revenue: Annotated[Won | None, Field(description="무신고 시 수입금액, 부정 과소신고 시 해당 부정분의 관련 수입금액")] = None,
    zero_rated_base: Annotated[Won | None, Field(description="부가가치세 영세율과세표준 미신고·과소신고분")] = None,
    inheritance_gift: Annotated[StrictBool, Field(description="상속세·증여세 제척기간")] = False,
    withholding: Annotated[StrictBool, Field(description="원천징수분 제척기간")] = False,
    paid_on: Annotated[CalendarDate | None, Field(description="고지 전 납부일. notice_on과 택일")] = None,
    notice_on: Annotated[CalendarDate | None, Field(description="납부고지일. paid_on과 택일")] = None,
    tax_due_total: Annotated[Won | None, Field(description="제3조 단서 제1호의 비율 분모인 신고·납부할 세액(원)")] = None,
    annual_evaded_tax: Annotated[Won | None, Field(description="특가법 제8조의 연간 포탈세액등(원). 생략하면 evaded_tax")] = None,
    unreported_account_amount: Annotated[Won | None, Field(description="해외금융계좌 신고의무 위반금액(원)")] = None,
    account_filing_due: Annotated[CalendarDate | None, Field(description="해외금융계좌의 법정 신고기한")] = None,
    act_date: Annotated[CalendarDate | None, Field(description="정부 결정 세목 등에서 확인한 처벌 기준 대조용 행위일. 신고납세 세목은 due_date 사용")] = None,
    tax_type: Annotated[str | None, Field(description="2015~2016년 신고기한분의 세목 세분류(nofiling_penalty와 같음)")] = None,
    event_on: Annotated[CalendarDate | None, Field(description="법률 제12848호 부칙 제10조의 세목별 기준일. 과세기간·사업연도 개시일, 양도일 등")] = None,
    old_computed_tax: Annotated[Won | None, Field(description="구 무신고가산세 규정의 산출세액등")] = None,
    old_prepaid_tax: Annotated[Won | None, Field(description="구 무신고가산세 규정의 기납부세액")] = None,
    old_prepaid_revenue: Annotated[Won | None, Field(description="구 무신고가산세 규정의 기납부세액 관련 수입금액")] = None,
) -> dict:
    """Compare assessment periods, filing and late-payment penalties, and criminal thresholds for one offshore case (역외 탈루 한 건의 결과).
    언제: 역외 한 건의 부과 가능 기한과 납부할 금액을 함께 확인할 때.
    입력: 세목·신고기한·세액과 신고 유형, 부정행위·역외거래 여부. 결과: 부품별 근거와 경우별 금액, 본세 포함 합계.
    부정행위·역외거래 여부는 입력으로 받는다. 처벌 조문은 행위시점의 금액 기준만 비교하며 범죄 성립은 판정하지 않는다.
    """
    needed = []
    checks = ["부정행위 해당 여부와 근거 사실(국세기본법 시행령 제12조의2, 조세범 처벌법 제3조제6항)",
              "역외거래 해당 여부와 종류(거래 상대의 거주지·국내사업장, 국외 자산·용역), 거래일과 납세의무 성립일",
              "국세기본법 제26조의2의 조세정보 요청·상호합의·경정청구 특례는 별도 확인",
              "조세범칙 절차는 세법 MCP tax_crime_guide, 통고처분 금액은 계산 MCP tax_crime_settlement_amount",
              "조세범 처벌법 제3조제5항제2호의 신고납세 세목은 신고·납부기한이 지난 날(due_date 다음 날)을 행위일로 대조. 정부 결정 세목은 같은 항 제1호의 기한을 별도 확인",
              "해외금융계좌 처벌 기준의 판은 account_filing_due(신고기한)로 골랐습니다",
              "해외금융계좌 신고의무자 여부와 미신고·과소신고의 정당한 사유"]
    if paid_on and notice_on:
        return errors.input_error("paid_on(납부일)과 notice_on(납부고지일) 중 하나만 입력하세요.")
    if offshore is False and (offshore_kind or traded_on):
        return errors.input_error("offshore_kind·traded_on은 offshore=true인 역외거래에만 입력하세요.")
    if fraud_tax is not None and (filing != "과소신고" or fraud is False or fraud_tax > evaded_tax):
        return errors.input_error("fraud_tax는 부정행위 과소신고 시 evaded_tax 이하로 입력하세요.")
    if zero_rated_base is not None and tax != "부가가치세":
        return errors.input_error("zero_rated_base는 부가가치세의 영세율과세표준입니다.")
    if books_or_corporation and tax not in ("소득세", "법인세"):
        return errors.input_error("books_or_corporation은 소득세·법인세의 수입금액 기준에 사용합니다.")
    if revenue is not None and not books_or_corporation:
        return errors.input_error("revenue는 books_or_corporation=true일 때 입력하세요.")
    if revenue is not None and filing == "과소신고" and fraud is False:
        return errors.input_error("과소신고의 revenue는 fraud=true인 부정 과소신고분의 관련 수입금액입니다.")
    if tax_type is not None:
        tax_names = {"소득세": ("종합소득세", "양도소득세", "퇴직소득세"), "청산소득 법인세": ("청산소득_법인세",),
                     "수입재화 부가가치세": ("수입_부가가치세등",), "주세": ("개별소비세등", "수입_부가가치세등"),
                     "개별소비세": ("개별소비세등", "수입_부가가치세등"), "교통·에너지·환경세": ("개별소비세등", "수입_부가가치세등")}
        if tax_type not in TAX_TYPES or tax_type not in tax_names.get(tax, (tax,)):
            return errors.input_error("tax_type은 tax에 해당하는 부칙 제10조의 세목 세분류로 입력하세요.")
    if tax_due_total == 0:
        return errors.input_error("tax_due_total은 비율의 분모입니다. 양수로 넣거나 비워 두세요.")
    if (tax in ("상속세", "증여세")) != inheritance_gift or (tax in ("원천징수", "납세조합 징수 소득세")) != withholding:
        return errors.input_error("tax에 맞게 inheritance_gift(상속·증여)와 withholding(원천징수·납세조합)을 입력하세요.")
    if tax in procedure._LIM_NO_TAX:
        return errors.input_error("확정신고기한 기준으로 제척기간을 세는 본세를 입력하세요. 이 세목의 기산점은 assessment_limitation에서 확인하세요.",
                                  kind=errors.OUT_OF_RANGE)

    accrual_date = _iso(accrued_on)
    if accrual_base:
        try:
            derived = tax_accrual.accrual(tax, accrual_base)["성립일"]
        except ValueError as exc:
            return errors.input_error(str(exc), kind=errors.exception_kind(exc))
        if accrual_date and accrual_date != derived:
            return errors.input_error("accrued_on과 tax·accrual_base로 계산한 성립일이 서로 다릅니다.")
        accrual_date = derived
    due = due_date.isoformat()
    if accrual_date and accrual_date > due:
        return errors.input_error("성립일이 due_date보다 늦습니다.")

    compared = evaded_tax if fraud_tax is None else fraud_tax
    if tax_due_total is not None and tax_due_total < compared:
        return errors.input_error("tax_due_total(신고·납부할 세액)이 포탈세액등보다 작습니다.")
    if annual_evaded_tax is not None and annual_evaded_tax < compared:
        return errors.input_error("annual_evaded_tax(연간 포탈세액등)가 이번 건의 포탈세액등보다 작습니다.")

    calls: dict[str, dict[str, Any]] = {}
    result: dict[str, Any] = {}
    assumptions = ["본세 전액이 미납이고 신고기한과 납부기한이 같다고 보고 일수분을 계산합니다."]
    compared_name = "evaded_tax" if fraud_tax is None else "fraud_tax"
    if annual_evaded_tax is None:
        assumptions.append(f"annual_evaded_tax를 비워 연간 포탈세액등을 이번 건의 {compared_name}로 보았습니다.")
    assumptions.append(f"제3조 포탈세액등 대조에 {compared_name}를 사용했습니다.")
    crime_day = act_date
    evasion = fraud is not False
    if tax_accrual.confirmation(tax)["방식"] == "신고로 확정":
        passed = due_date + timedelta(days=1)
        if evasion and act_date and act_date not in (due_date, passed):
            return errors.input_error("신고납세 세목은 신고·납부기한이 지난 날(due_date 다음 날)을 행위일로 씁니다. act_date는 비워 두세요.")
        crime_day = passed
        if evasion and act_date:
            assumptions.append(f"신고납세 세목이라 act_date는 쓰지 않고 신고·납부기한이 지난 날 {passed.isoformat()}로 대조했습니다.")
    elif crime_day is None and evasion:
        needed.append("act_date (정부 결정 세목 등은 조세범 처벌법 제3조제5항의 기한 확인)")
    result["처벌 기준 대조(참고)"] = offshore_crime.compare(
        crime_day, compared, tax_due_total, compared if annual_evaded_tax is None else annual_evaded_tax,
        unreported_account_amount, account_filing_due, evasion=evasion, assumed=fraud is None)
    if fraud_tax is not None and fraud_tax < evaded_tax:
        checks.append("부정행위 제척기간이 적용되는 세액의 범위와 나머지 과소신고분의 제척기간을 구분하세요.")
    if tax_due_total is None:
        needed.append("tax_due_total (제3조제1항 단서 제1호의 30% 비율)")
    if unreported_account_amount is None or account_filing_due is None:
        needed.extend(k for k, value in (("unreported_account_amount", unreported_account_amount),
                                         ("account_filing_due", account_filing_due)) if value is None)

    until = paid_on or notice_on
    late = None
    if notice_on:
        assumptions.append("notice_on을 넣어 납부고지일까지의 일수분만 반영했습니다. 고지서의 납부기한까지 내지 않으면 "
                           "국세기본법 제47조의4제1항제3호(3%)와 그 뒤 일수분이 더해지며, 이 합계에는 없습니다.")
    if until:
        args = dict(unpaid_tax=evaded_tax, due=due, until=until.isoformat(), notice=notice_on is not None, accrued_on=accrual_date)
        if tax == "인지세":
            args["tax_item"] = "인지세"
        calls["late_payment_penalty"] = args
        try:
            late = procedure.late_payment_penalty_impl(**args)
        except ValueError as exc:
            return errors.input_error(str(exc), kind=errors.exception_kind(exc))
        result["납부지연가산세"] = late
    else:
        needed.append("paid_on 또는 notice_on (납부지연가산세와 총액)")

    report = {"결과": result, "필요한 입력": needed, "확인할 것": checks, "가정": assumptions, "넘길 도구": calls}
    if fraud is None or offshore is None:
        needed.extend(k for k, value in (("fraud", fraud), ("offshore", offshore)) if value is None)
        return report

    by_accrual = tax in ("인지세", "종합부동산세")
    case = "부정행위" if fraud else ("무신고" if filing == "무신고" and not by_accrual else "일반")
    lim_args = dict(due_date=due, case=case, offshore=offshore, inheritance_gift=inheritance_gift,
                    withholding=withholding, accrued_on=_iso(accrued_on), offshore_kind=offshore_kind)
    if accrual_base:
        lim_args.update(tax=tax, accrual_base=accrual_base.isoformat())
    if by_accrual and not accrual_date:
        needed.append("accrued_on 또는 accrual_base (인지세·종합부동산세 제척기간 기산일)")
    else:
        if by_accrual:
            lim_args.update(start="성립일", due_date=accrual_date, tax=tax, accrual_base=accrual_date)
        calls["assessment_limitation"] = lim_args
        result["제척기간"] = procedure.assessment_limitation_impl(**lim_args)

    old_amounts = dict(old_computed_tax=old_computed_tax, old_prepaid_tax=old_prepaid_tax, old_prepaid_revenue=old_prepaid_revenue)
    offshore_fraud = fraud and offshore
    trade = traded_on if offshore_fraud else None
    kind = offshore_kind if offshore_fraud else None
    if traded_on and not offshore_fraud:
        assumptions.append("traded_on은 역외 부정행위 가산세율의 경계에만 쓰여, fraud=false인 이번 건에는 쓰지 않았습니다.")
    if books_or_corporation and filing == "과소신고" and not fraud:
        assumptions.append("books_or_corporation은 무신고·부정 과소신고의 수입금액 기준에만 쓰여, 이번 건에는 쓰지 않았습니다.")
    if tax == "인지세":
        result["가산세"] = errors.input_error("인지세는 인지를 붙이거나 전자수입인지 등으로 내는 세목(인지세법 제8조)이라 신고 가산세 부품의 "
                                          "대조 범위 밖입니다. 납부하지 않은 인지세의 가산세(국세기본법 제47조의4제9항)는 납부지연가산세 결과를 보세요.",
                                          kind=errors.OUT_OF_RANGE)
        return report
    if tax == "종합부동산세" and filing == "무신고":
        result["가산세"] = {"결과": {"가산세": 0}, "근거": "국세기본법 제47조의2제1항 괄호",
                          "판단": "「종합부동산세법」에 따른 신고는 무신고가산세 대상에서 제외됩니다. 신고하지 않은 종합부동산세는 정부가 부과·고지합니다."}
        if late is None or "결과" in late:
            result["합계"] = _totals(evaded_tax, result["가산세"]["결과"], late["결과"] if late else None)
        return report
    if due_date < FIRST_DUE:
        result["가산세"] = errors.input_error("신고기한이 가산세 부품의 원문 대조 범위보다 앞섭니다.", kind=errors.OUT_OF_RANGE)
        return report
    if filing == "무신고":
        nf_kind = "일반"
        if fraud:
            nf_kind = "역외_부정행위" if offshore else "부정행위"
        nf_args = dict(unfiled_tax=evaded_tax, due=due_date, kind=nf_kind,
                       traded_on=trade, offshore_kind=kind, books_or_corporation=books_or_corporation, revenue=revenue,
                       zero_rated_base=zero_rated_base, tax_type=tax_type, event_on=event_on, **old_amounts)
        calls["nofiling_penalty"] = {k: (v.isoformat() if isinstance(v, date) else v) for k, v in nf_args.items()}
        penalty = nofiling_penalty(**nf_args)
    else:
        if any(value is not None for value in old_amounts.values()):
            return errors.input_error("old_computed_tax·old_prepaid_tax·old_prepaid_revenue는 구 규정 무신고분에만 사용합니다.")
        if due_date < SPLIT_UNTIL:
            if tax_type not in TAX_TYPES or event_on is None:
                needed.append("tax_type·event_on (법률 제12848호 부칙 제10조의 세목별 적용일)")
                return report
            if event_on > due_date:
                return errors.input_error("event_on이 due_date보다 늦습니다.")
            if select_rate("proc_nofiling_events." + tax_type, event_on) is None:
                result["가산세"] = errors.input_error("종전 제47조의3 적용분은 과소신고 부품의 산출세액 기준 대조 범위 밖입니다.",
                                                  kind=errors.OUT_OF_RANGE)
                return report
        elif tax_type or event_on:
            return errors.input_error("tax_type·event_on은 세목별 신·구 규정이 갈리는 신고기한분에만 입력하세요.")
        if fraud and books_or_corporation and revenue is None:
            needed.append("revenue (부정 과소신고분 관련 수입금액)")
            return report
        up_args = dict(additional_tax=evaded_tax, fraud=fraud, due=due, fraud_tax=fraud_tax, offshore=offshore_fraud,
                       fraud_revenue=revenue, zero_rated_base=zero_rated_base, traded_on=_iso(trade), offshore_kind=kind)
        calls["underreporting_penalty"] = up_args
        try:
            penalty = procedure.underreporting_penalty_impl(reduction=None, amended_on=None, foreknown=False,
                                                           prior_amended_on=None, **up_args)
        except ValueError as exc:
            return errors.input_error(str(exc), kind=errors.exception_kind(exc))
    result["가산세"] = penalty
    if "결과" in penalty and (late is None or "결과" in late):
        result["합계"] = _totals(evaded_tax, penalty["결과"], late["결과"] if late else None)
    return report


TOOLS = (
    Tool(fn=offshore_consequences, group="tax_crime",
         ko="역외 탈루 한 건의 부과제척기간·신고 가산세·납부지연가산세·합계와 처벌 금액 기준 대조",
         en="Assessment period, filing and late-payment penalties, total and criminal thresholds for one offshore case",
         sample={"tax": "소득세", "due_date": "2020-06-01", "accrued_on": "2019-12-31",
                 "filing": "과소신고", "evaded_tax": 300000000, "fraud": True, "offshore": True,
                 "offshore_kind": "국제거래", "paid_on": "2020-06-15", "tax_due_total": 1000000000}, options=_READ_ONLY),
)
