"""외부감사·외부세무조정 및 국제거래 자료 제출 의무와 제출기한을 판정한다."""

from dataclasses import dataclass
from datetime import date

from .. import errors, tp_era
from ..rate_table import rate_applies, rate_row_from_first, rate_years, select_rate
from .. import calc_deadline as _DLN
from ..calc_deadline import add_months
from ..date_basis import corp_filing_due, month_end_plus

# ── 도구 3: 외감·외부세무조정·국제거래 자료 제출 의무 판정 ─────────────────────────────
# SPEC_foreign_sub_tools_1110 §3. 근거: 외감법 제4조·시행령 제5조, 법인세법 제60조제9항·시행령 제97조의2,
# 국조법 제16조·시행령 제34조·제36조, 제58조.


@dataclass(frozen=True)
class _InternationalTransactions:
    관련물품: int
    관련용역: int
    관련무형: int
    상대최대물품: int
    상대최대용역: int
    상대최대무형: int
    제3자물품: int
    제3자용역: int
    제3자무형: int


def _company_filing_input_error(
    revenue, revenue_prev, assets, liabilities, employees, members, established_on, fe,
    year, reserve_balance
):
    if not isinstance(revenue, int) or revenue < 0:
        return errors.error("입력 오류: revenue — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")
    if not isinstance(revenue_prev, int) or revenue_prev < 0:
        return errors.error("입력 오류: revenue_prev — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")
    if not isinstance(assets, int) or assets < 0:
        return errors.error("입력 오류: assets — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")
    if not isinstance(liabilities, int) or liabilities < 0:
        return errors.error("입력 오류: liabilities — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")
    if not isinstance(employees, int) or employees < 0:
        return errors.error("입력 오류: employees — 0 이상의 정수로 넣으세요(예: 12)")
    if members is not None and (not isinstance(members, int) or members < 0):
        return errors.error("입력 오류: members — 0 이상의 정수로 넣으세요(예: 12)")
    if established_on is not None:
        try:
            if not isinstance(established_on, str) or len(established_on) != 10:
                raise ValueError
            _est = date.fromisoformat(established_on)
        except ValueError:
            return errors.error("입력 오류: established_on — YYYY-MM-DD 형식의 실제 날짜로 넣으세요(예: 2025-03-31)")
        # 최초 사업연도는 설립등기일에 시작(법인세법 시행령 제4조제1항제1호) — 설립일이 그 사업연도 종료일보다 뒤면 그 사업연도가 있을 수 없음(0.59.1)
        if _est > fe:
            return errors.error(f"입력 오류: established_on={established_on} — 설립일이 사업연도 종료일({fe.isoformat()}, year={year})보다 뒤. "
                             "설립 전 사업연도는 없음(법인세법 시행령 제4조제1항) — year·fy_end 또는 설립일을 확인하세요")
    if not isinstance(reserve_balance, int) or reserve_balance < 0:
        return errors.error("입력 오류: reserve_balance — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")


def _transaction_input_error(transactions):
    if not isinstance(transactions.관련물품, int) or transactions.관련물품 < 0:
        return errors.error("입력 오류: related_goods — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")
    if not isinstance(transactions.관련용역, int) or transactions.관련용역 < 0:
        return errors.error("입력 오류: related_services — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")
    if not isinstance(transactions.관련무형, int) or transactions.관련무형 < 0:
        return errors.error("입력 오류: related_intangibles — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")
    if not isinstance(transactions.상대최대물품, int) or transactions.상대최대물품 < 0:
        return errors.error("입력 오류: party_max_goods — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")
    if not isinstance(transactions.상대최대용역, int) or transactions.상대최대용역 < 0:
        return errors.error("입력 오류: party_max_services — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")
    if not isinstance(transactions.상대최대무형, int) or transactions.상대최대무형 < 0:
        return errors.error("입력 오류: party_max_intangibles — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")
    for _nm, _v in (("third_party_goods", transactions.제3자물품), ("third_party_services", transactions.제3자용역), ("third_party_intangibles", transactions.제3자무형)):
        if isinstance(_v, bool) or not isinstance(_v, int) or _v < 0:
            return errors.error(f"입력 오류: {_nm} — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")


def _external_audit(args, revenue_prev, fs, corp_type, assets, liabilities, employees, members):
    # ── 외부감사 ───────────────────────────────────────────────────────────
    # 판정 값은 모두 '직전 사업연도' 기준(자산·부채·종업원은 직전 사업연도 말, 매출액은 직전 사업연도) — assets·liabilities·employees·revenue_prev.
    # 2019.10.31. 이전 개시 사업연도(12월 결산 2019년까지): 구 「주식회사의 외부감사에 관한 법률 시행령」 제2조① —
    #   자산 120억 이상 / 주권상장법인 / 부채 70억 + 자산 70억 이상 / 종업원 300명 + 자산 70억 이상. 주식회사만.
    #   (대통령령 제29269호 부칙 제2조: 2019.11.1. 전 개시 사업연도는 종전 제2조① — 1호 가목 회사(종전·신기준 모두 해당)는 2018.11.1.이 속하는 사업연도부터
    #    신기준이지만 신·구 모두 대상이라 결과 같음, 1호 나목·2호 회사는 2019.11.1. 이후 시작 사업연도부터 신기준)
    # 2019.11.1. 이후 개시 사업연도(12월 결산 2020년부터): 「주식회사 등의 외부감사에 관한 법률 시행령」 제5조 —
    #   자산 500억 또는 매출 500억 이상 / 4개(자산 120억·부채 70억·매출 100억·종업원 100명) 중 2개 이상, 유한회사는 사원 50명을 더한 5개 중 3개 이상.
    listed = bool(args.get("listed", False))
    매출 = revenue_prev
    충족조건 = []
    한도 = rate_row_from_first("cit.audit", fs).value
    구기준 = not 한도["복수요건"]
    if 구기준:
        if corp_type == "주식회사":
            if assets >= 한도["단독자산"]: 충족조건.append("직전 사업연도 말 자산 120억 원 이상")
            if listed: 충족조건.append("주권상장법인")
            if liabilities >= 한도["부채"] and assets >= 한도["복합자산"]: 충족조건.append("직전 사업연도 말 부채 70억 원 이상 + 자산 70억 원 이상")
            if employees >= 한도["종업원"] and assets >= 한도["복합자산"]: 충족조건.append("직전 사업연도 말 종업원 300명 이상 + 자산 70억 원 이상")
        외감대상 = bool(충족조건)
    else:
        요건수 = 0
        자산500억 = assets >= 한도["단독자산"]
        매출500억 = 매출 >= 한도["단독매출"]
        if listed: 충족조건.append("주권상장법인")
        if 자산500억: 충족조건.append("직전 사업연도 말 자산 500억 원 이상")
        if 매출500억: 충족조건.append("직전 사업연도 매출액 500억 원 이상")
        for ok_, 문구 in ((assets >= 한도["복합자산"], "직전 사업연도 말 자산 120억 원 이상"), (liabilities >= 한도["부채"], "직전 사업연도 말 부채 70억 원 이상"),
                         (매출 >= 한도["매출"], "직전 사업연도 매출액 100억 원 이상"), (employees >= 한도["종업원"], "직전 사업연도 말 종업원 100명 이상")):
            if ok_:
                요건수 += 1
                if not ((문구.endswith("120억 원 이상") and 자산500억) or (문구.endswith("100억 원 이상") and 매출500억)): 충족조건.append(문구)
        if corp_type == "유한회사" and members is not None and members >= 한도["사원"]:
            요건수 += 1; 충족조건.append("직전 사업연도 말 사원 50명 이상")
        외감대상 = listed or 자산500억 or 매출500억 or 요건수 >= (한도["주식회사요건수"] if corp_type == "주식회사" else 한도["유한회사요건수"])
    외감근거 = ("구 주식회사의 외부감사에 관한 법률 제2조·시행령 제2조①(2019.10.31. 이전 개시 사업연도, 대통령령 제29269호 부칙 제2조)" if 구기준
               else "주식회사 등의 외부감사에 관한 법률 제4조·시행령 제5조")

    외부감사 = {"대상": 외감대상, "충족조건": 충족조건 if 외감대상 else []}
    판단 = []
    if 외부감사["대상"]:
        판단.append({"항목": "외부감사", "결론": f"외부감사 대상 — 충족조건: {', '.join(외부감사['충족조건'])}", "근거": 외감근거})
    else:
        판단.append({"항목": "외부감사", "결론": "외부감사 대상 아님" + (" — 유한회사는 2019.11.1. 이후 시작 사업연도부터 대상" if 구기준 and corp_type == "유한회사" else ""),
                     "근거": 외감근거})
    return 외부감사, 외감근거, 판단


def _external_tax_adjustment(
    revenue_prev, 외부감사, tax_incentive, reserve_balance, established_on, fe, revenue,
    assessed, merger_within_3y, foreign_subsidiary, foreign_branch, 판단
):
    # ── 외부세무조정 (법인세법 제60조제9항·시행령 제97조의2 제1항) ────────────
    세무조정사유 = []
    # 1호: 직전 수입 70억↑ 또는 외감 대상
    if revenue_prev >= 7_000_000_000 or 외부감사["대상"]:
        세무조정사유.append("제1호 직전 사업연도 수입금액 70억 원 이상(또는 외부감사 대상)")
    # 2호: 직전 사업연도 수입 3억↑ + 조특 특례(영 제97조의2①2호 — 20161231·20261111 시행본 모두 '직전 사업연도의 수입금액')
    if revenue_prev >= 300_000_000 and tax_incentive:
        세무조정사유.append("제2호 직전 사업연도 수입금액 3억 원 이상 + 조세특례 적용")
    # 3호: 직전 사업연도 수입 3억↑ + 준비금 잔액 3억↑
    if revenue_prev >= 300_000_000 and reserve_balance >= 300_000_000:
        세무조정사유.append("제3호 직전 사업연도 수입금액 3억 원 이상 + 준비금 잔액 3억 원 이상")
    # 4호: 설립 2년 이내 + 당기 수입 3억↑ (법인세법 시행령 제97조의2 제1항4호)
    if established_on is not None:
        if fe <= add_months(date.fromisoformat(established_on), 24) and revenue >= 300_000_000:
            세무조정사유.append("제4호 설립 2년 이내 사업연도 + 당기 수입금액 3억 원 이상")
    # 5호: 결정·경정
    if assessed:
        세무조정사유.append("제5호 법인세 결정·경정")
    # 6호: 3년 내 합병·분할
    if merger_within_3y:
        세무조정사유.append("제6호 3년 내 합병·분할")
    # 7호: 국외사업장·외국자회사
    if foreign_subsidiary or foreign_branch:
        사유 = "제7호"
        if foreign_subsidiary:
            사유 += " 외국자회사(지분 10% 이상)"
        if foreign_branch:
            사유 += " 국외사업장"
        세무조정사유.append(사유)

    외부세무조정 = {"대상": bool(세무조정사유), "사유": 세무조정사유}
    if 외부세무조정["대상"]:
        판단.append({"항목": "외부세무조정", "결론": f"외부세무조정 대상 — 사유: {', '.join(외부세무조정['사유'])}",
                     "근거": "법인세법 제60조제9항·시행령 제97조의2 제1항"})
    else:
        판단.append({"항목": "외부세무조정", "결론": "외부세무조정 대상 아님", "근거": "법인세법 제60조제9항·시행령 제97조의2 제1항"})
    return 외부세무조정


@dataclass(frozen=True)
class _FilingDeadline:
    six_months: bool
    statutory: date
    effective: date
    calendar_note: str | None
    coverage_note: str | None


def _foreign_investment_deadline(foreign_direct_investment, fe, fs):
    # ── 해외현지법인 명세서등 ─────────────────────────────────────────────
    # 2019 사업연도까지: 법인세 신고기한(구 법인세법 제121조의2① — 12월 결산 다음 해 3.31.)
    # 2020 사업연도부터: 사업연도 종료일이 속하는 달의 말일부터 6개월(국조법 제58조① — 2021.1.1. 시행, 법률 제17651호 부칙 제17조:
    #   시행 전에 개시한 사업연도분도 종전 제출기한이 지나지 않았으면 적용 → 2020 사업연도분부터 6.30.)
    #   비역년 사업연도는 종전 기한(법인세 신고기한 = 종료일이 속하는 달의 말일부터 3개월)이 2021.1.1. 현재 지나지 않았는지로 나눈다(부칙 제17조·제28조).
    해외직접 = {"대상": foreign_direct_investment}
    종전기한 = corp_filing_due(fe)
    개시일규정 = select_rate("cit.filing_six_months", fs)
    기한규정 = 개시일규정 or select_rate("cit.filing_six_months_due", 종전기한)
    해외_6개월 = 기한규정 is not None
    # 기한이 토·일·공휴일이면 그 다음 날(국세기본법 제5조제1항). 경과규정 판정(해외_6개월)은 이월 전 날짜로 한다
    _국조기한 = month_end_plus(fe, 기한규정.value) if 해외_6개월 else 종전기한
    _국조적용, _국조알림, _국조표밖 = _DLN.due_with_notes(_국조기한)
    해외직접["기한"] = _국조적용.isoformat() if foreign_direct_investment else None
    if foreign_direct_investment:
        해외직접["기한(이월 전)"] = _국조기한.isoformat()
    해외근거 = ("국제조세조정에 관한 법률 제58조①(사업연도 종료일이 속하는 달의 말일부터 6개월)" + ("" if 개시일규정 else ", 법률 제17651호 부칙 제17조(종전 기한이 2021.1.1. 현재 지나지 않은 분)") if 해외_6개월
               else "구 법인세법 제121조의2①(법인세 신고기한까지), 법률 제17651호 부칙 제28조(2021.1.1. 전에 종전 기한이 지난 분)")
    return 해외직접, 해외근거, _FilingDeadline(해외_6개월, _국조기한, _국조적용, _국조알림, _국조표밖)


def _international_filing_obligations(
    transactions, year, revenue, foreign_direct_investment, fe, fs, 외부감사, 외부세무조정, 판단,
    fy_given, 외감근거
):
    # ── 국제거래 자료(연도별) ───────────────────────────────────────────────
    # 2023.1.1. 이후 개시 과세연도(영 제36조, 대통령령 제33272호 부칙 제2조): 국제거래명세서 면제(재화 5억·용역 1억·무형 1억 모두 이하) 신설,
    #   요약손익계산서·정상가격 산출방법 신고서 면제 요건에 무형자산 기준 추가.
    # 2022년까지: 국제거래명세서는 국외특수관계인과 국제거래가 있으면 제출(면제 금액 기준 없음 — 구 법 제11조①, 2021·2022년 영 제36조),
    #   요약손익계산서는 재화 10억·용역 2억 이하면 생략(구 시행규칙 제6조② → 2021년 영 제36조1호), 정상가격 신고서는 재화·용역 기준만(구 영 제7조① → 영 제36조2호).
    국제거래합계 = transactions.관련물품 + transactions.관련용역 + transactions.관련무형
    한도 = rate_row_from_first("cit.transaction_limits", year).value
    무형포함 = 한도["무형포함"]
    if 무형포함:
        물품, 용역, 무형 = 한도["국제거래명세서"]
        국제거래명세서 = (transactions.관련물품 > 물품) or (transactions.관련용역 > 용역) or (transactions.관련무형 > 무형)
    else:
        국제거래명세서 = 국제거래합계 > 0
    요약한도 = 한도["요약손익"]
    요약손익 = (transactions.관련물품 > 요약한도[0] or transactions.관련용역 > 요약한도[1] or (무형포함 and transactions.관련무형 > 요약한도[2]))
    # 정상가격 산출방법 신고서 면제 가목(전체 50억·10억, 2023년부터 무형 10억)은 '해당 사업연도의 국제거래' 전체 금액 —
    #   국외특수관계 없는 자와의 국제거래도 들어감(사전-2022-법규국조-0527, 2022.5.27. — 2021·2022년 영 제36조제2호가목에 대한 회신).
    #   문언: 구 영 제7조①1호(2016.2.5.·2020.2.11. 시행본) "전체 재화거래 금액의 합계", 영 제36조2호가목(2021.2.17.), 제3호가목(2023.2.28.~) "해당 사업연도의 국제거래".
    #   나목(국외특수관계인별)·요약손익계산서·국제거래명세서 면제는 '국외특수관계인과의' 거래라 더하지 않음.
    전체물품, 전체용역, 전체무형 = transactions.관련물품 + transactions.제3자물품, transactions.관련용역 + transactions.제3자용역, transactions.관련무형 + transactions.제3자무형
    전체한도 = 한도["정상가격_전체"]
    전체모두이하 = (전체물품 <= 전체한도[0] and 전체용역 <= 전체한도[1] and (not 무형포함 or 전체무형 <= 전체한도[2]))
    상대한도 = 한도["정상가격_상대"]
    상대모두이하 = (transactions.상대최대물품 <= 상대한도[0] and transactions.상대최대용역 <= 상대한도[1] and (not 무형포함 or transactions.상대최대무형 <= 상대한도[2]))
    정상가격신고서 = 국제거래합계 > 0 and not 전체모두이하 and not 상대모두이하
    현행국조법 = tp_era.era(year) == tp_era.ERA_NEW
    if 현행국조법:
        국조근거 = "국제조세조정에 관한 법률 제16조·시행령 제34조·제36조" + ("(2023.1.1. 이후 개시 과세연도, 대통령령 제33272호 부칙 제2조)" if 무형포함 else "(2022년까지 — 재화·용역 기준만, 국제거래명세서 면제 없음)")
    else:
        국조근거 = "구 국제조세조정에 관한 법률 제11조, 구 시행령 제7조①·제21조의2(2020년은 제21조의3), 구 시행규칙 제6조②(2020.12.22. 전부개정 전)"

    # ── 국제거래정보통합보고서: 매출 1,000억 초과 & 국외특수관계인 거래 500억 초과(구 영 제21조의2 → 영 제34조, 금액 같음) ─────────
    통합보고서 = revenue > 100_000_000_000 and 국제거래합계 > 50_000_000_000

    해외직접, 해외근거, deadline = _foreign_investment_deadline(foreign_direct_investment, fe, fs)

    결과 = {
        "외부감사": 외부감사,
        "외부세무조정": 외부세무조정,
        "국제거래명세서": 국제거래명세서,
        "요약손익계산서": 요약손익,
        "정상가격산출방법신고서": 정상가격신고서,
        "국제거래정보통합보고서": 통합보고서,
        "해외직접투자명세": 해외직접,
    }

    # ── 통합·개별기업보고서 제출자와 국제거래명세서 등의 관계(12월 결산 사업연도 기준) ─────────
    # ~2018: 구 법 제11조① — 국제거래명세서를 내고 통합보고서는 추가 제출(갈음 단서 없음, 2016·2019.1.1. 시행본 대조)
    # 2020.1.1. 이후 개시 사업연도: 구 법 제11조① 단서(통합·개별기업보고서 제출로 국제거래명세서 제출을 갈음할 수 있음) —
    #   법률 제16843호(2019.12.31., 2020.1.1. 시행) 부칙 제2조 "이 법 시행 이후 개시하는 과세연도분부터"(2019.1.1.·2020.1.1. 시행본 제11조, 부칙 대조 2026-11-15).
    #   따라서 2019.12.31. 이전 개시 사업연도분에는 갈음 단서가 없음
    # 2020~2023: 법 제16조② 괄호 "통합기업보고서 및 개별기업보고서를 제출하여야 하는 납세의무자는 제외"(법률 제17651호, 부칙: 종전 국제거래명세서 기한이
    #   지나지 않았으면 2021.1.1. 전 개시 사업연도에도 적용 → 12월 결산 2020 사업연도분부터)
    # 2024~: 괄호 삭제(법률 제19928호, 부칙: 2024.1.1. 전 개시 사업연도분은 종전 규정) → 함께 제출
    if 통합보고서 and (국제거래명세서 or 요약손익 or 정상가격신고서):
        별도제출 = rate_applies("cit.separate_reports", year)
        if deadline.six_months and not 별도제출:      # 법률 제17651호 부칙 제5조②: 종전 국제거래명세서 기한(=종전기한)이 2021.1.1. 현재 지나지 않은 분부터
            결과["통합보고서_제출자_제외"] = True
            판단.append({"항목": "통합·개별기업보고서 제출자", "결론": "통합·개별기업보고서 제출 대상이라 국제거래명세서·요약손익계산서·정상가격 산출방법 신고서 제출 대상에서 제외(법 제16조② 괄호)",
                         "근거": "국제조세조정에 관한 법률 제16조②(법률 제17651호, 2021.1.1. 시행 — 부칙에 따라 12월 결산 2020 사업연도분부터), 2023.12.31. 개정 전"})
            국제거래명세서 = 요약손익 = 정상가격신고서 = False
            결과.update({"국제거래명세서": False, "요약손익계산서": False, "정상가격산출방법신고서": False})
        elif 별도제출:
            판단.append({"항목": "통합·개별기업보고서 제출자", "결론": "통합·개별기업보고서와 별도로 국제거래명세서 등도 제출해야 함 — 2023.12.31. 개정으로 제출자 제외 괄호 삭제",
                         "근거": "국제조세조정에 관한 법률 제16조②(법률 제19928호, 2024.1.1. 시행 — 부칙: 시행 전 개시 사업연도분은 종전 규정)"})
        elif rate_applies("cit.filing_substitution", fs):
            결과["국제거래명세서_갈음_가능"] = True
            판단.append({"항목": "통합·개별기업보고서 제출자", "결론": "통합·개별기업보고서를 제출하면 국제거래명세서 제출을 갈음할 수 있음(선택) — 갈음하지 않으면 국제거래명세서도 제출",
                         "근거": "구 국제조세조정에 관한 법률 제11조① 단서(법률 제16843호, 2020.1.1. 시행 — 부칙 제2조: 시행 이후 개시하는 과세연도분부터)"})
        else:
            판단.append({"항목": "통합·개별기업보고서 제출자", "결론": "국제거래명세서를 내고 국제거래정보통합보고서를 추가로 제출(갈음 규정 없음 — 갈음 단서는 2020.1.1. 이후 개시 과세연도분부터)",
                         "근거": "구 국제조세조정에 관한 법률 제11조①(2019.1.1. 시행본), 법률 제16843호 부칙 제2조"})
    if 국제거래명세서 or 요약손익 or 정상가격신고서:
        # 법률 제17651호 부칙 제5조①·제23조①: 2021.1.1. 전 개시 사업연도도 종전 기한(법인세 신고기한)이 2021.1.1. 현재 지나지 않았으면 6개월
        결과["제출기한"] = (f"{deadline.effective.isoformat()}(사업연도 종료일이 속하는 달의 말일부터 6개월)" if deadline.six_months
                       else f"{deadline.effective.isoformat()}(법인세 신고기한)")
        결과["제출기한(이월 전)"] = deadline.statutory.isoformat()
    if 국제거래명세서:
        판단.append({"항목": "국제거래명세서", "결론": ("국제거래명세서 제출 대상 — 국외특수관계인 거래 재화 5억·용역 1억·무형자산 1억 중 하나 초과(영 제36조 1호)" if 무형포함
                                                    else "국제거래명세서 제출 대상 — 국외특수관계인과 국제거래가 있음(금액 기준 면제는 2023.1.1. 이후 개시 과세연도부터)")
                                                   + f" — 기한 {결과['제출기한']}",
                     "근거": 국조근거 + (", 법률 제17651호 부칙 제5조①(종전 기한이 2021.1.1. 현재 지나지 않은 분도 6개월)" if deadline.six_months and select_rate("cit.filing_six_months", fs) is None else "")})
    elif 국제거래합계 > 0 and not 결과.get("통합보고서_제출자_제외"):
        판단.append({"항목": "국제거래명세서", "결론": "국제거래명세서 제출 면제 — 재화 5억·용역 1억·무형자산 1억 모두 이하(영 제36조 1호)", "근거": 국조근거})
    if 요약손익:
        판단.append({"항목": "요약손익계산서", "결론": ("요약손익계산서 제출 대상 — 국외특수관계인 거래 재화 10억·용역 2억" + ("·무형자산 2억" if 무형포함 else "")
                                                    + " 중 하나 초과(해외현지법인 명세서·재무상황표를 제출하면 면제)"), "근거": 국조근거})
    if 정상가격신고서:
        판단.append({"항목": "정상가격산출방법신고서", "결론": ("정상가격 산출방법 신고서 제출 대상 — 전체 재화 50억·용역 10억" + ("·무형자산 10억" if 무형포함 else "")
                                                        + " 이하도 아니고 국외특수관계인별 재화 10억·용역 2억" + ("·무형자산 2억" if 무형포함 else "") + " 이하도 아님"),
                     "근거": 국조근거})
    if transactions.제3자물품 or transactions.제3자용역 or transactions.제3자무형:
        결과["정상가격신고서_가목_전체금액"] = {"재화": 전체물품, "용역": 전체용역, **({"무형자산": 전체무형} if 무형포함 else {})}
        판단.append({"항목": "정상가격산출방법신고서 가목 금액",
                   "결론": (f"국제거래 전체 금액(국외특수관계인 + 국외특수관계 없는 자) 재화 {전체물품:,}원·용역 {전체용역:,}원" + (f"·무형자산 {전체무형:,}원" if 무형포함 else "")
                          + " — 재화 50억·용역 10억" + ("·무형자산 10억" if 무형포함 else "") + (" 모두 이하" if 전체모두이하 else " 중 하나 초과")
                          + ("" if 무형포함 or not transactions.제3자무형 else ". 2022년까지는 무형자산 금액 기준이 없어 third_party_intangibles는 쓰지 않음")),
                   "근거": "사전-2022-법규국조-0527(2022.5.27. — 영 제36조제2호가목의 '국제거래'에는 국외특수관계 없는 자와의 국제거래도 포함), " + 국조근거})
    if not 무형포함 and transactions.관련무형 > 0:
        판단.append({"항목": "무형자산 거래", "결론": "2022년까지는 요약손익계산서·정상가격 산출방법 신고서 면제 요건에 무형자산 금액 기준이 없음 — 재화·용역 금액만으로 판정",
                     "근거": 국조근거})
    if 통합보고서:
        판단.append({"항목": "국제거래정보통합보고서", "결론": "국제거래정보 통합보고서 제출 대상 — 매출 1,000억↑ & 국외특수관계인 거래 500억↑",
                     "근거": "국제조세조정에 관한 법률 제16조·시행령 제34조" if 현행국조법 else "구 국제조세조정에 관한 법률 제11조②, 구 시행령 제21조의2(2020년 제21조의3)"})
    if 해외직접["대상"]:
        판단.append({"항목": "해외직접투자명세", "결론": f"해외현지법인 명세서등 제출 대상 — 기한: {해외직접['기한']}" + ("" if fy_given else "(12월 결산 기준)"), "근거": 해외근거})

    주의 = []
    if (foreign_direct_investment or 결과.get("제출기한")) and deadline.calendar_note:
        주의.append(deadline.calendar_note)
    if (foreign_direct_investment or 결과.get("제출기한")) and deadline.coverage_note:
        주의.append(deadline.coverage_note)
    if not fy_given and year in (2019, 2020):
        주의.append(f"사업연도를 역년({year}.1.1.~{year}.12.31.)으로 보고 판정 — 사업연도가 역년과 다르면 fy_start·fy_end를 넣는다"
                  "(외부감사 신기준은 2019.11.1. 이후 시작 사업연도, 국제거래명세서·해외현지법인 자료 6개월 기한은 종전 기한이 2021.1.1. 현재 지나지 않은 분부터)")
    근거 = (외감근거 + ", 법인세법 제60조제9항·시행령 제97조의2 제1항, " + 국조근거 + ", " + 해외근거)
    out = {
        "결과": 결과,
        "판단": 판단,
        "근거": 근거,
    }
    if fy_given:
        out["사업연도"] = {"개시일": fs.isoformat(), "종료일": fe.isoformat()}
    if 주의:
        out["주의"] = 주의
    return out


def corporate_filing_obligations(args: dict):
    """외감·외부세무조정·국제거래 자료 제출 의무 판정.

    입력(dict): year(2016~2027), corp_type:'주식회사'|'유한회사'(기본 주식회사),
      revenue(당기 수입금액), revenue_prev(직전), assets, liabilities, employees,
      members(유한회사 사원 수, 선택), established_on(YYYY-MM-DD 선택), listed(주권상장법인 여부),
      ※ 외부감사 판정의 assets·liabilities·employees는 직전 사업연도 말, 매출액은 revenue_prev(직전 사업연도).
      foreign_subsidiary(bool, 지분 10%↑), foreign_branch(bool),
      tax_incentive(bool), reserve_balance(원 기본0), assessed(bool),
      merger_within_3y(bool), foreign_direct_investment(bool),
      related_goods·related_services·related_intangibles(국외특수관계인 거래 합계, 원 기본0),
      party_max_goods·party_max_services·party_max_intangibles(국외특수관계인별 최대, 기본0),
      third_party_goods·third_party_services·third_party_intangibles(국외특수관계 없는 자와의 국제거래 금액, 기본0 —
        정상가격 산출방법 신고서 면제 가목의 '국제거래' 전체 금액에만 더함: 사전-2022-법규국조-0527).
    반환: {"결과": {외부감사:{대상,충족조건:...}, 외부세무조정:{대상,사유:[...]},
                     국제거래명세서, 요약손익계산서, 정상가격산출방법신고서,
                     국제거래정보통합보고서, 해외직접투자명세:{대상,기한}},
           "판단": [...], "근거": "..."} 또는 {"error": ..., "허용값": ...}.
    """
    year = args.get("year", 0)
    corp_type = args.get("corp_type", "주식회사") or "주식회사"
    if corp_type not in ("주식회사", "유한회사"):
        return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"corp_type='{corp_type}' 은(는) 지원하지 않음 — '주식회사'|'유한회사'"],
                "허용값": {"corp_type": ["주식회사", "유한회사"]}})
    revenue = args.get("revenue", 0) or 0
    revenue_prev = args.get("revenue_prev", 0) or 0
    assets = args.get("assets", 0) or 0
    liabilities = args.get("liabilities", 0) or 0
    employees = args.get("employees", 0) or 0
    members = args.get("members", None)
    established_on = args.get("established_on", None)
    foreign_subsidiary = bool(args.get("foreign_subsidiary", False))
    foreign_branch = bool(args.get("foreign_branch", False))
    tax_incentive = bool(args.get("tax_incentive", False))
    reserve_balance = args.get("reserve_balance", 0) or 0
    assessed = bool(args.get("assessed", False))
    merger_within_3y = bool(args.get("merger_within_3y", False))
    foreign_direct_investment = bool(args.get("foreign_direct_investment", False))
    transactions = _InternationalTransactions(
        관련물품=args.get("related_goods", 0) or 0,
        관련용역=args.get("related_services", 0) or 0,
        관련무형=args.get("related_intangibles", 0) or 0,
        상대최대물품=args.get("party_max_goods", 0) or 0,
        상대최대용역=args.get("party_max_services", 0) or 0,
        상대최대무형=args.get("party_max_intangibles", 0) or 0,
        제3자물품=args.get("third_party_goods", 0) or 0,
        제3자용역=args.get("third_party_services", 0) or 0,
        제3자무형=args.get("third_party_intangibles", 0) or 0,
    )

    # 2027: 외부감사법 시행령 제5조, 법인세법 제60조⑨·시행령 제97조의2, 국조법 제16조·제58조·시행령 제34조·제36조가 2027.1.1. 기준 시행본에서 그대로(대조일 2026-12-24)
    if not isinstance(year, int) or isinstance(year, bool) or year not in rate_years("cit.filing_years"):
        return errors.error("입력 오류: year은 2016~2027", kind=errors.year_kind(year))
    from ..date_basis import fiscal_year
    fs, fe, fy_given = fiscal_year(year, args.get("fy_start"), args.get("fy_end"))
    error = _company_filing_input_error(
        revenue, revenue_prev, assets, liabilities, employees, members, established_on, fe,
        year, reserve_balance
    )
    if error is not None:
        return error
    error = _transaction_input_error(transactions)
    if error is not None:
        return error

    외부감사, 외감근거, 판단 = _external_audit(
        args, revenue_prev, fs, corp_type, assets, liabilities, employees, members
    )

    외부세무조정 = _external_tax_adjustment(
        revenue_prev, 외부감사, tax_incentive, reserve_balance, established_on, fe, revenue,
        assessed, merger_within_3y, foreign_subsidiary, foreign_branch, 판단
    )

    return _international_filing_obligations(
        transactions, year, revenue, foreign_direct_investment, fe, fs, 외부감사, 외부세무조정, 판단,
        fy_given, 외감근거
    )
