"""신고·납부 가산세, 부과제척기간, 환급과 경정청구를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
import re
from datetime import date, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from ..engine import errors
from ..engine import (
    calc_deadline as DL,
    calc_local_withholding_penalty as LWP,
    verified2027 as _V27,
    inputs as _chk,
)
from ..engine.exact import floor_won as _floor_won
from ..engine.rate_table import rate_applies, select_rate
from ..engine.offshore_scope import KIND_DESC as _OFFSHORE_KIND_DESC
from ..tools_procedure import (
    assessment_limitation_impl as _assessment_limitation_impl,
    invoice_penalty_bundle_impl as _invoice_penalty_bundle_impl,
    invoice_penalty_impl as _invoice_penalty_impl,
    late_payment_penalty_impl as _late_payment_penalty_impl,
    refund_claim_deadline_impl as _refund_claim_deadline_impl,
    underreporting_penalty_impl as _underreporting_penalty_impl,
    withholding_late_payment_penalty_impl as _withholding_late_payment_penalty_impl,
)

from ._common import CALC, WON, _ok
from ._year_rules import _VAT_JULY_2027, _dates_2027


def _local_withholding_penalty(unpaid_tax, due, until, notice_due, paid_on, dunning_fee, notice_amount, accrued_on):
    """withholding_late_payment_penalty(tax='local') — 지방소득세 특별징수 납부지연가산세(지방세기본법 제56조). 원문·해석 기준은 engine.calc_local_withholding_penalty."""
    try:
        d0, d1 = _chk.to_date("due", due), _chk.to_date("until", until)
        nd = _chk.to_date("notice_due", notice_due) if notice_due else None
        pd = _chk.to_date("paid_on", paid_on) if paid_on else None
    except ValueError as e:
        return errors.input_error(str(e), kind=errors.exception_kind(e))
    문제 = []
    if d1 < d0:
        문제.append(f"until={until} — 법정납부기한 due={due}보다 앞 날짜(기한 안 납부면 가산세 없음 — 기한 당일 납부는 until=due로 넣으면 가산세 0)")
    if not rate_applies("proc_local.withholding_due", d0):
        문제.append(errors.RangeProblem(f"due={due} — 2016.1.1. 이후 법정납부기한만 지원(그 전 시행본은 확인하지 못함 — 계산하지 않음)"))
    estimate = select_rate("proc_local.withholding_due_estimate", d0)
    pre2024 = estimate is None or estimate.value == "종전 추정"
    성립일_추정 = accrued_on is None and estimate is not None and pre2024
    if accrued_on is not None:
        try:
            ad = _chk.to_date("accrued_on", accrued_on)
            pre2024 = select_rate("proc_local.withholding_accrued", ad) is None
            if ad > d0:
                문제.append(f"accrued_on={accrued_on} — 납세의무 성립일(원천징수한 날)이 법정납부기한 due={due}보다 뒤일 수 없음")
        except ValueError as e:
            문제.append(errors.problem_text(e))
    if (nd is None) != (pd is None):
        문제.append("notice_due(납세고지서에 따른 납부기한)와 paid_on(고지 후 납부일)은 함께 — 고지 없이 납부했으면 둘 다 비우고 until=납부일")
    if nd is not None and nd < d1:
        문제.append(f"notice_due={notice_due} — 납세고지일 until={until}보다 앞일 수 없음")
    if nd is not None and pd is not None and pd < d1:
        문제.append(f"paid_on={paid_on} — 납세고지일 until={until}보다 앞(고지 전 납부면 until=납부일, notice_due·paid_on 비움)")
    if dunning_fee:
        문제.append("dunning_fee — 독촉비용은 국세(국세기본법 제47조의5제1항제4호)에만 있음. tax='local'에서는 비움")
    if notice_amount is not None and nd is None:
        문제.append("notice_amount — 납세고지가 있을 때만(notice_due와 함께)")
    if 문제:
        return errors.input_error(*문제)
    세목 = "지방소득세 특별징수분"
    한계 = ["특별징수의무·납부기한(지방세법 제103조의13·제103조의29)과 가산세를 부과하지 않는 경우(제103조의14 단서·제103조의29제4항 단서: 국가·지방자치단체 등, 제103조의13제3항 과부족 가감분), "
          "감면(지방세기본법 제57조)은 korean-tax-mcp law_article로 확인 — 이 도구는 주어진 세액·날짜로 금액만 계산",
          "미납세액 전부를 한 번에 낸 것으로 계산(분할 납부 미지원). 법정납부기한 2016.1.1. 전은 시행본을 확인하지 못해 계산하지 않음"]
    주의 = []
    why = DL.nonbusiness(d0)
    if why:
        주의.append(f"납부기한 {due}은(는) {why} — 납부기한이 토요일·일요일·공휴일이면 그 다음 날이 기한(지방세기본법 제24조제1항). "
                  "계산은 입력한 due 그대로이니, 연장된 기한으로 보려면 due를 그 다음 영업일로 넣으세요")
    if DL.outside_note_for(d0, nd):
        주의.append(f"{DL.outside_note_for(d0, nd)} — 입력한 기한이 휴일인지 이 도구가 다 확인하지 못함")
    if d1 == d0 and nd is None:
        결과 = {"세목": 세목, "가산세": 0, "3%분": 0, "일수분": 0, "한도_10%": _floor_won(unpaid_tax, 0.10), "한도_적용": False, "일수": 0,
              "고지후분": 0, "고지후_일수": 0, "경과_개월": 0, "독촉비용": 0, "한도_50%": None if pre2024 else _floor_won(unpaid_tax, 0.50), "50%한도_적용": False,
              "적용_규정": {"고지 전": "해당 없음(기한 안 납부)", "고지 후": None}, "2호의2분": 0, "3호분": 0, "기간별_이율": [], "끝수": LWP.ROUNDING}
        out = _ok(결과, "지방세기본법 제56조 — 법정납부기한까지 납부하면 가산세 없음", 산식="기한 당일 납부 — 가산세 0")
        out["판단"] = [{"항목": "납부일", "결론": f"납부일 {until} = 법정납부기한 {due} — 미납·과소납부 아님, 가산세 0", "근거": "지방세기본법 제56조"}]
        out["한계"] = 한계
        if 주의:
            out["주의"] = 주의 if len(주의) > 1 else 주의[0]
        return out
    r = LWP.local_withholding_penalty(unpaid_tax, d0, d1, nd, pd, notice_amount, pre2024=pre2024)
    기간 = [{"기간": f"{s['시작']}~{s['끝']}", "일수": s["일수"], "이율": s["이율_표기"], "근거": s["근거"]} for s in r["기간별_이율"]]
    일수식 = " + ".join(f"{unpaid_tax:,} × {s['일수']}일 × {s['이율_표기'][3:]}" for s in r["기간별_이율"]) or "0"
    산식 = f"min({unpaid_tax:,} × 3% + {일수식}, {unpaid_tax:,} × 10%)"
    성립 = ("accrued_on " + accrued_on) if accrued_on is not None else f"법정납부기한 {due} 기준으로 봄"
    판단 = []
    if pre2024:
        근거 = ["지방세기본법 제56조(2023.12.31.까지 시행본 — 특별징수납부 등 불성실가산세: 3% + 일수분, 10% 한도. 2017.3.27.까지 제53조의5)",
              "법률 제17768호 부칙 제1조제5호·제6조(2024.1.1. 전 납세의무 성립분은 종전 규정)"]
        판단.append({"항목": "적용 규정", "결론": f"2024.1.1. 전 원천징수분({성립}) — 종전 규정: 3% + 납부기한 다음 날부터 "
                   + ("납세고지일(2017.3.28.~2023 시행본 문언은 부과결정일)" if nd else "자진납부일") + f"까지 {r['일수']}일분, 합계 10% 한도. 50% 한도·2호의2·3호 없음",
                   "근거": "지방세기본법 제56조(종전), 법률 제17768호 부칙 제6조, 제34조제2항제1호(특별징수하는 지방소득세는 원천징수하는 때 성립)"})
        if nd is not None:
            주의.append("납세고지 후 체납분은 지방세징수법의 가산금(체납 지방세의 3%, 제30조)·중가산금(월 1만분의 75, 제31조) 대상 — 이 도구는 계산하지 않음")
    else:
        근거 = ["지방세기본법 제56조제1항(1호 3% + 2호 일수분, 1호·2호 10% 한도, 전체 50% 한도 — 법률 제17768호, 2024.1.1. 시행)"]
        판단.append({"항목": "적용 규정", "결론": f"2024.1.1. 이후 원천징수분({성립}) — 2호 일수 {r['일수']}일: 법정납부기한 다음 날부터 "
                   + ("납세고지일" if nd else "자진납부일") + "까지",
                   "근거": "지방세기본법 제56조제1항제1호·제2호, 법률 제17768호 부칙 제6조, 제34조제2항제1호"})
        if r["고지후_규정"]:
            근거.append("지방세기본법 제56조제1항제2호의2(법률 제20629호, 2025.1.1. 시행)·제3호·제2항, 시행령 제34조제2항(월 1만분의 66)")
            if r["2호의2_적용"]:
                판단.append({"항목": "2호의2", "결론": f"{r['2호의2분']:,}원 — 납세고지서에 따른 납부기한까지 내지 않은 세액 × 1만분의 66",
                           "근거": "지방세기본법 제56조제1항제2호의2, 법률 제20629호 부칙 제3조"})
                산식 += f" + {unpaid_tax:,} × 0.66%"
            else:
                _alt = _floor_won(unpaid_tax, 0.0066)
                판단.append({"항목": "2호의2", "결론": "적용 안 함 — 납세고지서에 따른 납부기한이 2025.1.1. 전(2호의2는 2025.1.1. 시행)",
                           "근거": "법률 제20629호 부칙 제1조·제3조, 지방세기본법 제34조제1항제12호라목(2호의2분은 그 납부기한이 경과하는 때 성립)"})
                주의.append("2호의2(세액 × 1만분의 66)는 '2025.1.1. 이후 특별징수 납부지연가산세를 부과하는 경우부터'(법률 제20629호 부칙 제3조) — 납세고지서에 따른 납부기한이 "
                          f"2025.1.1. 전이라 넣지 않았음. 2025.1.1. 이후 부과로 보아 넣는다면 {_alt:,}원이 더해짐(50% 한도 안에서). 해석례는 확인하지 못함 — 관할 지방자치단체에 확인")
            if r["소액_제외"]:
                판단.append({"항목": "3호", "결론": f"적용 안 함 — 납세고지서별·세목별 세액 {r['납세고지서_세액']:,}원 < 45만원" + ("" if notice_amount is not None else "(미납세액 + 고지 전 가산세로 봄 — 다르면 notice_amount)"),
                           "근거": "지방세기본법 제56조제2항"})
            else:
                판단.append({"항목": "3호", "결론": f"{r['3호분']:,}원 — 납세고지서에 따른 납부기한이 지난 날부터 경과 {r['경과_개월']}개월 × 월 1만분의 66(1개월 미만은 없음, 60개월 한도)",
                           "근거": "지방세기본법 제56조제1항제3호, 시행령 제34조제2항"})
                산식 += f" + {unpaid_tax:,} × {r['경과_개월']}개월 × 0.66%"
                if notice_amount is None and unpaid_tax < LWP.SMALL_NOTICE and r["3호분"]:
                    주의.append(f"3호(월분)를 넣은 것은 납세고지서별·세목별 세액을 미납세액 + 고지 전 가산세 = {r['납세고지서_세액']:,}원으로 보았기 때문 — 미납세액 {unpaid_tax:,}원만 보면 45만원 미만이라 "
                              f"3호 {r['3호분']:,}원은 적용하지 않음(제56조제2항). 조문은 그 세액에 가산세가 드는지 따로 적지 않으니 고지서의 세목별 세액을 notice_amount로 넣어 계산")
        if nd:
            산식 = f"min({산식}, {unpaid_tax:,} × 50%)"
    if any("부칙 제2조" in s["근거"] for s in r["기간별_이율"]):
        근거.append("지방세기본법 시행령 제34조, " + "·".join(b for b, k in (("대통령령 제29436호 부칙 제2조", "제29436호 부칙"), ("대통령령 제32665호 부칙 제2조", "제32665호 부칙"))
                                               if any(k in s["근거"] for s in r["기간별_이율"])))
    else:
        근거.append("지방세기본법 시행령 제34조(1일 이율)")
    근거.append("지방세법 제103조의14·제103조의29제4항(특별징수 의무불이행 가산세는 지방세기본법 제56조에 따라 산출 — 비거주자·외국법인분은 제103조의18제2항·제103조의52제2항으로 준용)")
    if d0 == LWP.RATE_2019 - timedelta(days=1):
        주의.append("법정납부기한이 2018.12.31. — 가산세 부과 사유가 2019.1.1.(대통령령 제29436호 시행일)에 발생한 것으로 보아 10만분의 25로 계산. "
                  "시행 전 사유 발생으로 보면 종전 1만분의 3(부칙 제2조) — 해석례는 확인하지 못함")
    if 성립일_추정:
        주의.append("법정납부기한이 2024.1.10. 이전이라 2023년 원천징수분으로 보고 종전 규정 적용 — 2024년에 원천징수한 분이면 accrued_on에 원천징수한 날을 넣는다")
    결과 = {"세목": 세목, "가산세": r["가산세"], "3%분": r["3%분"], "일수분": r["일수분"], "한도_10%": r["한도_10%"], "한도_적용": r["한도_적용"], "일수": r["일수"],
          "고지후분": r["고지후분"], "고지후_일수": 0, "경과_개월": r["경과_개월"], "독촉비용": 0, "한도_50%": r["한도_50%"], "50%한도_적용": r["50%한도_적용"],
          "적용_규정": {"고지 전": "종전(2023년 이전 원천징수분)" if pre2024 else "개정(2024.1.1. 이후 원천징수분)", "고지 후": r["고지후_규정"]},
          "2호의2분": r["2호의2분"], "3호분": r["3호분"], "기간별_이율": 기간, "끝수": LWP.ROUNDING}
    out = _ok(결과, ", ".join(근거), 산식=산식)
    out["판단"] = 판단
    out["한계"] = 한계
    if 주의:
        out["주의"] = 주의 if len(주의) > 1 else 주의[0]
    return out


# ── 세금계산서 가산세 묶음 계산 (중복 배제) ──
# 중복 배제 규칙 (부가법 제60조② 후문·⑨):
# - 같은 deal에서 지연발급(②1)·미발급·미발급_종이(②2)가 있으면 그 deal의 지연전송·미전송(②3·4)은 0
# - 같은 deal에서 미발급·미발급_종이(②2)·가공(③)이 있으면 그 deal의 매출처별합계표_*(⑥)·지연수취·신용카드매입공제(⑦·⑤)는 0
#   단 ⑤(신용카드매입공제)는 ⑨에 없으므로 그대로
# - 같은 deal에서 지연발급(②1)·지연전송·미전송(②3·4)이 있으면 그 deal의 매출처별합계표_*(⑥)는 0(⑨2호)


_BUNDLE_KINDS = {"가공", "지연발급", "미발급", "미발급_종이", "지연전송", "미전송", "지연수취",
                 "매출처별합계표_미제출", "매출처별합계표_예정분확정제출", "신용카드매입공제"}


def _claim_due(tax, due_date, year, fiscal_year_end, period, tax_base_date, sincere_filing, abroad,
               closed_on="", vat_type="일반", special="", consolidated=False):
    """경정청구 기산 기준이 되는 법정신고기한(기한 특례 적용 전)과 설명·근거, 그리고 성립일을 정할 (세목, 기준일) 또는 None."""
    if due_date:
        return _chk.to_date("due_date", due_date), "입력한 법정신고기한(due_date)", "입력값", None
    if not tax:
        raise ValueError("due_date(법정신고기한) 또는 tax(세목)와 그 기간(year·fiscal_year_end·period·tax_base_date)이 필요")
    if closed_on and tax != "부가가치세":
        raise ValueError("closed_on(폐업일)은 부가가치세에만 씀 — 법인세는 fiscal_year_end에 의제 사업연도 종료일을, 소득세는 year(폐업해도 과세기간은 1.1.~12.31.)를 넣음")
    if vat_type != "일반" and tax != "부가가치세":
        raise ValueError(f"vat_type={vat_type!r}은 부가가치세에만 씀")
    if special and tax != "소득세":
        raise ValueError(f"special={special!r}(사망·출국 확정신고 특례)은 소득세에만 씀")
    if consolidated and tax != "법인세":
        raise ValueError("consolidated(연결납세)는 법인세에만 씀")
    if tax == "법인세":
        if fiscal_year_end:
            fe = _chk.to_date("fiscal_year_end", fiscal_year_end)
        elif year:
            fe = date(year, 12, 31)
        else:
            raise ValueError("법인세는 fiscal_year_end(사업연도 종료일) 또는 year(12월 결산 사업연도)가 필요")
        if consolidated:                             # 연결모법인 — 4개월(법인세법 제76조의17제1항)
            return (DL.month_end_plus(fe, 4), f"연결사업연도 종료일 {fe.isoformat()}이 속하는 달의 말일부터 4개월(연결납세)",
                    "법인세법 제76조의17제1항", ("법인세", fe))
        m = 4 if sincere_filing else 3
        return (DL.month_end_plus(fe, m), f"사업연도 종료일 {fe.isoformat()}이 속하는 달의 말일부터 {m}개월"
                + (" (성실신고확인서 제출)" if sincere_filing else ""), "법인세법 제60조제1항", ("법인세", fe))
    if tax == "소득세":
        if special:                                  # 사망·출국 — 확정신고의 특례(소득세법 제74조)
            if not tax_base_date:
                raise ValueError(f"special={special!r}이면 tax_base_date({'상속개시일(사망일)' if special == '사망' else '출국일'})가 필요")
            b = _chk.to_date("tax_base_date", tax_base_date)
            if year is not None and year not in (b.year, b.year - 1):
                raise ValueError(f"year={year} — {special}한 해({b.year}) 또는 그 직전 과세기간({b.year - 1})만 이 특례 기한을 씀(소득세법 제74조)")
            if year == b.year - 1 and (b.month, b.day) > (5, 31):
                raise ValueError(f"year={year} — 직전 과세기간에 특례 기한을 쓰는 것은 1.1.~5.31. 사이에 {special}한 경우만"
                                 + ("이고, 사망은 그 과세기간 확정신고를 하지 않고 사망한 때만" if special == "사망" else "")
                                 + f"(소득세법 제74조제{'2' if special == '사망' else '5'}항). {b.isoformat()}이면 직전 과세기간은 5.31.이 기한이라 special 없이 year만 넣음")
            귀속 = year or b.year
            끝 = b if 귀속 == b.year else date(귀속, 12, 31)   # 사망·출국한 해의 과세기간은 그날까지(소득세법 제5조제2항·제3항)
            if special == "사망":
                return (DL.month_end_plus(b, 6), f"{귀속}년 귀속 — 상속개시일 {b.isoformat()}이 속하는 달의 말일부터 6개월(상속인이 신고, 그 사이 상속인이 출국하면 출국일 전날)",
                        "소득세법 제74조제" + ("1항" if 귀속 == b.year else "2항"), ("소득세", 끝))
            return (date.fromordinal(b.toordinal() - 1), f"{귀속}년 귀속 — 출국일 {b.isoformat()}의 전날", "소득세법 제74조제" + ("4항" if 귀속 == b.year else "5항"), ("소득세", 끝))
        if not year:
            raise ValueError("소득세는 year(귀속연도)가 필요")
        if sincere_filing:
            return date(year + 1, 6, 30), f"{year}년 귀속 — 다음 연도 6월 30일(성실신고확인대상사업자)", "소득세법 제70조의2제2항", ("소득세", date(year, 12, 31))
        return (date(year + 1, 5, 31), f"{year}년 귀속 — 다음 연도 5월 31일(종합소득·양도소득 확정신고)", "소득세법 제70조제1항·제110조제1항",
                ("소득세", date(year, 12, 31)))
    if tax == "양도소득세":
        if not year:
            raise ValueError("양도소득세는 year(양도일이 속하는 연도)가 필요")
        return (date(year + 1, 5, 31), f"{year}년 양도분 — 다음 연도 5월 31일(확정신고기한). 예정신고만 한 경우에도 경정청구의 법정신고기한은 확정신고기한(징세과-106, 2014.1.24.)",
                "소득세법 제110조제1항, 국세청 징세과-106(2014.1.24.)", ("소득세", date(year, 12, 31)))
    if tax == "부가가치세":
        if closed_on:                                # 폐업 — 과세기간은 개시일~폐업일, 신고기한은 폐업일이 속한 달의 다음 달 25일
            c = _chk.to_date("closed_on", closed_on)
            if vat_type == "예정":
                raise ValueError("폐업하면 예정신고가 아니라 폐업일까지의 확정신고 — vat_type='예정'과 closed_on은 함께 쓸 수 없음")
            nm = DL.add_months(date(c.year, c.month, 1), 1)
            return (date(nm.year, nm.month, 25), f"폐업일 {c.isoformat()}이 속한 달의 다음 달 25일(과세기간은 개시일부터 폐업일까지)",
                    "부가가치세법 제5조제3항, " + ("제67조제1항" if vat_type == "간이" else "제49조제1항"), ("부가가치세", c))
        if vat_type == "간이":                        # 간이과세자 — 과세기간 1.1.~12.31., 다음 해 1.25.
            mt = re.fullmatch(r"\s*(\d{4})\s*", period or "") or (None if period else (re.fullmatch(r"(\d{4})", str(year)) if year else None))
            if not mt:
                raise ValueError(f"period={period!r} — 간이과세자는 과세기간이 1년이라 'YYYY'(또는 year)가 필요")
            y = int(mt[1])
            return (date(y + 1, 1, 25), f"{y}년(간이과세자 과세기간 1.1.~12.31.) — 과세기간이 끝난 후 25일. 과세유형이 바뀐 해는 과세기간이 나뉘므로(부가가치세법 제5조제4항) due_date로 넣음",
                    "부가가치세법 제5조제1항제1호·제67조제1항", ("부가가치세", date(y, 12, 31)))
        mt = re.fullmatch(r"\s*(\d{4})\s*-\s*([12])\s*", period or "")
        if not mt:
            raise ValueError(f"period={period!r} — 부가가치세는 과세기간 'YYYY-1' 또는 'YYYY-2'가 필요(간이과세자는 vat_type='간이'와 'YYYY', 폐업은 closed_on)")
        y, h = int(mt[1]), int(mt[2])
        due = date(y, 7, 25) if h == 1 else date(y + 1, 1, 25)
        if vat_type == "예정":                        # 예정신고기간분 — 기한은 예정신고기한 기준(이른 쪽)으로 내고 확정신고기한 기준은 따로 알림
            pre = date(y, 4, 25) if h == 1 else date(y, 10, 25)
            return (pre, f"{y}년 제{h}기 예정신고기간 — 예정신고기간이 끝난 후 25일(예정신고기한). 확정신고기한은 {due.isoformat()}",
                    "부가가치세법 제48조제1항", ("부가가치세 예정신고", date(y, 3, 31) if h == 1 else date(y, 9, 30)))
        return due, f"{y}년 제{h}기 — 과세기간이 끝난 후 25일(확정신고)", "부가가치세법 제49조제1항", ("부가가치세", date(y, 6, 30) if h == 1 else date(y, 12, 31))
    if tax in ("상속세", "증여세"):
        if not tax_base_date:
            raise ValueError(f"{tax}는 tax_base_date({'상속개시일' if tax == '상속세' else '증여받은 날'})가 필요")
        b = _chk.to_date("tax_base_date", tax_base_date)
        if tax == "상속세":
            m = 9 if abroad else 6
            return (DL.month_end_plus(b, m), f"상속개시일 {b.isoformat()}이 속하는 달의 말일부터 {m}개월" + (" (외국 주소)" if abroad else ""),
                    "상속세 및 증여세법 제67조" + ("제4항" if abroad else "제1항"), ("상속세", b))
        return DL.month_end_plus(b, 3), f"증여받은 날 {b.isoformat()}이 속하는 달의 말일부터 3개월", "상속세 및 증여세법 제68조제1항", ("증여세", b)
    if tax == "원천징수":
        if not year:
            raise ValueError("원천징수는 due_date(연말정산세액·원천징수세액의 납부기한) 또는 year(연말정산 귀속연도)가 필요")
        return (date(year + 1, 3, 10), f"{year}년 귀속 연말정산 — 2월분 급여 지급 다음 달 10일(반기납부 등은 due_date로)",
                "국세기본법 제45조의2제5항(납부기한 기준), 소득세법 제128조제1항·제137조", None)
    if tax == "종합부동산세":
        if not year:
            raise ValueError("종합부동산세는 year(과세기준일이 속한 연도)가 필요")
        return (date(year, 12, 15), f"{year}년 — 납부기간 12월 1일~12월 15일", "국세기본법 제45조의2제6항(납부기한 기준), 종합부동산세법 제16조",
                ("종합부동산세", date(year, 6, 1)))
    raise ValueError(f"tax={tax!r} — 지원하지 않는 세목. 다음 중 하나: 법인세, 소득세, 양도소득세, 부가가치세, 상속세, 증여세, 원천징수, 종합부동산세")


class NationalTaxRefundPayment(BaseModel):
    paid_on: Annotated[str, Field(description="납부일 YYYY-MM-DD. 중간예납·원천징수분은 해당 세목의 법정신고기한 만료일")]
    amount: Annotated[int, Field(gt=0, strict=True, description="납부액(원)")]


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    def underreporting_penalty(additional_tax: WON, fraud: Annotated[bool, Field(description="부정행위로 인한 과소신고 여부")] = False,
                               reduction: Annotated[Literal["수정신고", "예정신고_확정수정"] | None, Field(description="수정신고 감면 종류 — '수정신고'|'예정신고_확정수정'(없으면 감면 없음)")] = None,
                               due: Annotated[str | None, Field(description="법정신고기한 YYYY-MM-DD")] = None,
                               amended_on: Annotated[str | None, Field(description="수정신고일 YYYY-MM-DD")] = None,
                               foreknown: Annotated[bool, Field(description="경정할 것을 미리 알았는지 여부(기본 False)")] = False,
                               prior_amended_on: Annotated[str | None, Field(description="같은 세목·과세기간을 전에 수정신고(또는 기한 후 신고)한 날 YYYY-MM-DD — 이번이 다시 하는 수정신고일 때. 2020.1.1. 전이면 이번 감면도 종전 비율(법률 제16841호 부칙 제22조 후단)")] = None,
                               fraud_tax: Annotated[int | None, Field(description="부정행위로 인한 과소신고납부세액(원) — 일부만 부정행위일 때. 나머지는 10%. 생략하면 전부 부정행위", ge=0)] = None,
                               offshore: Annotated[bool, Field(description="역외거래(국제거래 또는 거주자끼리의 국외 자산·용역 관련 거래)에서 발생한 부정행위면 true — 60%. 단 2019.12.31.까지 거래분은 국제거래에서 발생한 부정행위만 60%(법률 제16841호 부칙 제7조) — traded_on·offshore_kind로 가름")] = False,
                               fraud_revenue: Annotated[int | None, Field(description="소득세·법인세를 신고한 복식부기의무자·법인: 부정행위로 과소신고된 과세표준 관련 수입금액(원) — 1만분의 14와 비교해 큰 금액", ge=0)] = None,
                               zero_rated_base: Annotated[int | None, Field(description="부가가치세: 과소신고하거나 신고하지 않은 영세율과세표준(원) — 1천분의 5를 더함", ge=0)] = None,
                               traded_on: Annotated[str | None, Field(description="offshore일 때: 부정행위가 생긴 거래의 거래일 YYYY-MM-DD(선택) — 2020.1.1. 이후 거래분부터 역외거래 전체가 60%. 2019년 이전 거래와 그 뒤 거래가 섞이면 나눠 계산")] = None,
                               offshore_kind: Annotated[Literal["국제거래", "국외자산·용역"] | None, Field(description=_OFFSHORE_KIND_DESC)] = None) -> dict:
        """Underreporting penalty tax (10% general, 40% fraud, 60% offshore fraud) with amended return reduction (과소신고가산세).
    과소신고가산세(일반 과소신고 10%, 부정행위 40%, 역외거래 부정행위 60%)와 국세기본법 제48조제2항 수정신고 감면. 언제: 신고한 세액보다 실제 세액이 더 클 때 가산세 금액을 구하고, 수정신고를 했으면 감면을 적용한다.
입력: 과소신고한 세액(원) → additional_tax, 부정행위 여부 → fraud(기본 False), 감면 종류 → reduction, 법정신고기한 → due, 수정신고일 → amended_on, 미리 알았는지 → foreknown(기본 False), 전에 한 수정신고일 → prior_amended_on.
  일부만 부정행위면 그 세액 → fraud_tax, 역외거래 → offshore, 복식부기의무자·법인의 관련 수입금액 → fraud_revenue, 영세율과세표준 → zero_rated_base. 부정행위인지는 판정하지 않는다.
역외거래 60%의 시점: 2020.1.1. 이후 거래분은 역외거래 전체, 2019.12.31.까지 거래분은 국제거래(거래 상대가 비거주자·외국법인)에서 발생한 부정행위만 60%이고 거주자끼리의 국외 자산·용역 거래는 40%(구 제47조의3제1항제1호가목, 법률 제16841호 부칙 제7조).
  거래일 → traded_on, 거래 종류 → offshore_kind. 넣은 값과 법정신고기한(due)으로 갈리지 않으면 두 금액을 '경우별'로 함께 보이고 무엇을 확인할지 적는다(법정신고기한으로는 2020.1.1. 전 기한이면 그 전 거래로만 봄 — 그 뒤 기한은 2019년 이전 거래가 섞일 수 있어 거래일이 없으면 두 금액).
감면율: 수정신고일이 2020.1.1. 이후면 90·75·50·30·20·10%(1개월·3개월·6개월·1년·1년 6개월·2년 이내), 그 전이면 50·20·10%(6개월·1년·2년 이내).
  2020.1.1. 전에 수정신고한 분을 2020.1.1. 이후 다시 수정신고하면 종전 비율(법률 제16841호 부칙 제22조 후단) — prior_amended_on.
결과: 가산세·감면전_가산세·감면율·감면액, 근거(국세기본법 제47조의3, 감면은 제48조제2항). Under-reporting penalty with amended-return reduction under Article 48(2)."""
        return _underreporting_penalty_impl(additional_tax, fraud, reduction, due, amended_on, foreknown, prior_amended_on, fraud_tax, offshore, fraud_revenue, zero_rated_base,
                                            traded_on, offshore_kind)

    @mcp.tool(annotations=CALC)
    @_guard
    def late_payment_penalty(unpaid_tax: WON, due: Annotated[str, Field(description="법정납부기한(YYYY-MM-DD)")],
                             until: Annotated[str, Field(description="납부일·고지일(YYYY-MM-DD)")],
                             notice: Annotated[bool | None, Field(description="until이 납부고지일이면 true, 고지 전 자진납부일이면 false. 2020.1.1. 이후 성립분은 고지일을 일수에서 뺌")] = None,
                             accrued_on: Annotated[str | None, Field(description="납세의무 성립일(YYYY-MM-DD, 선택 — 소득세·법인세·부가가치세는 과세기간 끝나는 날). 2020.1.1. 전이면 종전 규정(고지일까지 포함). 생략하면 due가 2020.1.1. 전인지로 봄")] = None,
                             tax_item: Annotated[Literal["일반", "인지세"], Field(description="세목 구분 — 「인지세법」 제8조제1항에 따른 인지세면 '인지세'(일수분 대상이 아니라 계산하지 않고 제47조의4제9항을 안내). 그 밖의 국세는 '일반'")] = "일반",
                             exclusion: Annotated[Literal["", "1호", "2호", "4호", "5호", "6호", "7호"], Field(description="제47조의4제3항 각 호(가산세를 적용하지 않는 경우)에 해당하면 그 호 — 1호 다른 사업장 부가가치세에 더해 신고납부, 2호 대손세액 상당분, 4호 법인세 결정·경정으로 증여의제이익 변경(부정행위 제외), 5호 그로 인한 주식등 취득가액 감소, 6호 상속세·증여세 신고·납부 뒤 재산 평가로 결정·경정, 7호 부담부증여 양도소득세 신고·납부 뒤 재산 평가로 결정·경정. 비우면 해당 없음으로 보고 계산")] = "",
                             overlap: Annotated[Literal["", "원천징수 등 납부지연가산세", "중간예납·예정신고납부"], Field(description="넣은 미납 세액에 이미 다른 납부지연가산세가 부과되면 그 종류 — 원천징수 등 납부지연가산세(제47조의5, 제4항) / 중간예납·예정신고납부·중간신고납부분(제5항). 넣으면 0원. 비우면 겹치지 않는다고 보고 계산")] = "") -> dict:
        """Late payment penalty tax: unpaid tax x days x daily rate, split at rate changes (납부지연가산세).
    납부지연가산세(미납 세액 × 일수 × 이율, 이율 변경일 기준 기간 안분). 언제: 세금을 법정납부기한보다 늦게 납부했을 때 일수분 가산세를 계산한다.
입력: 미납 세액(원) → unpaid_tax, 법정납부기한(YYYY-MM-DD) → due, 납부일·고지일(YYYY-MM-DD) → until, 납부고지 여부 → notice, 납세의무 성립일 → accrued_on.
일수(납세의무 성립일 기준): 2020.1.1. 전 성립분은 납부일·납세고지일까지(구 제47조의4제1항제1호, 법률 제16097호 부칙 제11조).
  2020.1.1. 이후 성립분은 납부일까지, 납부고지가 있으면 납세고지일부터 고지서 납부기한까지 빼므로 고지일 전날까지(notice=true).
  until이 2026.7.1. 이후면 납부고지일(고지 전 납부는 납부일)의 전날까지(법률 제21212호).
  법정납부기한이 2027.1.1. 이후면 자진납부는 납부일까지, 납부고지는 고지일 전날까지(법률 제22143호 부칙 제5조).
결과: 가산세 총액·일수, 판단(일수 끝점과 근거), 근거(국세기본법 제47조의4, 시행령 제27조의4). 법정납부기한 2016.1.1. 이후만 지원. 납부고지서에 따른 납부기한 뒤의 가산세(3%·일수분·월 이율)는 계산하지 않음.
until이 due와 같은 날이면 가산세 0. due가 토·일·공휴일·대체공휴일·노동절이면 그 다음 날을 기한으로 보고 계산(국세기본법 제5조제1항 — 결과에 넘긴 기한을 적음).
인지세(tax_item='인지세')는 일수분 대상이 아니라 계산하지 않고 제9항을 안내. 제3항 각 호에 해당하면(exclusion) 0원, 제47조의5 가산세나 중간예납·예정신고납부분 가산세와 겹치면(overlap) 0원. 이 입력들을 비우면 해당 없음으로 보고 계산하며 그 가정을 결과의 '가정'에 적음(제6항 과세기간 오적용은 until에 실제 신고납부일). Late payment penalty with daily rate split at rate-change dates."""
        return _late_payment_penalty_impl(unpaid_tax, due, until, notice, accrued_on, tax_item, exclusion, overlap)

    @mcp.tool(annotations=CALC)
    @_guard
    def withholding_late_payment_penalty(unpaid_tax: WON,
                                         due: Annotated[str, Field(description="법정납부기한(YYYY-MM-DD) — 원천징수세액은 보통 징수일이 속하는 달의 다음 달 10일(반기 납부 승인이면 반기 마지막 달의 다음 달 10일)")],
                                         until: Annotated[str, Field(description="고지 전 자진납부면 납부일, 납부고지가 있었으면 납부고지일(YYYY-MM-DD, 이때 notice_due·paid_on도). 날짜는 그대로 넣는다 — 2026.7.1. 이후 '전날까지' 세는 것은 도구가 처리(하루를 미리 빼지 않음)")],
                                         notice_due: Annotated[str, Field(description="지정납부기한 = 납부고지서에 따른 납부기한(YYYY-MM-DD) — 납부고지가 있었을 때만")] = "",
                                         paid_on: Annotated[str, Field(description="납부고지 후 실제 납부일(YYYY-MM-DD) — notice_due와 함께")] = "",
                                         dunning_fee: Annotated[int, Field(ge=0, description="독촉에 드는 비용(원, 제47조의5제1항제4호·영 제27조의4제3항 등기우편 요금) — 개정 규정의 고지 후분에만")] = 0,
                                         notice_amount: Annotated[int | None, Field(ge=0, description="납부고지서별·세목별 세액(원, 제5항 소액 기준: 2021.12.31.까지의 날 100만원, 2022.1.1.부터의 날 150만원 — 법률 제18586호 부칙 제7조) — 생략하면 미납세액 + 고지 전 가산세")] = None,
                                         accrued_on: Annotated[str | None, Field(description="납세의무 성립일 = 소득을 지급한 날(YYYY-MM-DD, 선택). 2020.1.1. 전이면 종전 규정(3% + 고지일까지 일수분, 10% 한도). 생략하면 법정납부기한이 2020.1.10. 이전인 경우 2019년 성립분으로 봄")] = None,
                                         tax: Annotated[Literal["national", "local"], Field(description="세목 — 'national'(기본, 원천징수한 소득세·법인세: 국세기본법 제47조의5) 또는 'local'(함께 특별징수한 지방소득세: 지방세기본법 제56조). 'local'이면 unpaid_tax에 미납 지방소득세액을 넣고, accrued_on(원천징수한 날)은 2024.1.1. 전후 규정을 가름")] = "national") -> dict:
        """Withholding tax late payment penalty tax: 3% plus daily portion, 50% cap (원천징수 납부지연가산세).
    언제: 원천징수 국세 또는 특별징수 지방소득세의 미납·과소납부 가산세를 계산할 때.
    입력: 국세 national·지방세 local → tax. 지방세는 미납 지방세액을 넣는다. 성립일·법정기한·고지일·지정납부기한·납부일은 실제 날짜 그대로 입력한다(국세의 법정납부기한·지정납부기한이 토·일·공휴일·노동절이면 도구가 그 다음 날을 기한으로 보고 계산). 국세는 2020.1.1. 전 성립분, 2026.7.1. 개정 전후, 법정·지정납부기한 2027.1.1. 전후를, 지방세는 2024.1.1. 전후 원천징수분을 구분한다."""
        return _withholding_late_payment_penalty_impl(unpaid_tax, due, until, notice_due, paid_on, dunning_fee, notice_amount, accrued_on, tax)

    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("부가가치세법", "제60조(가산세)·제54조제2항"), _VAT_JULY_2027])
    def invoice_penalty(supply_amount: WON, kind: Annotated[Literal["가공", "지연발급", "미발급", "미발급_종이", "지연전송", "미전송", "지연수취",
                                                                   "매출처별합계표_미제출", "매출처별합계표_예정분확정제출", "신용카드매입공제"],
                                                           Field(description="가산세 유형 — 가공=실물 없는 발급·수취")],
                        supplied_on: Annotated[str, Field(description="공급일 YYYY-MM-DD — 세율 기준일(가공은 실제 공급이 없으므로 세금계산서등을 발급·수취한 날을 넣거나 issued_on 사용)")] = "",
                        e_invoice_transmitted: Annotated[bool | None, Field(description="전자세금계산서 발급명세 전송 여부 — True면 전송함, False면 미전송, None이면 미확인")] = None,
                        issued_on: Annotated[str, Field(description="가공 세금계산서등을 발급하거나 발급받은 날 YYYY-MM-DD — kind='가공'의 세율 기준일(2017.12.31. 이전 2%, 2018.1.1. 이후 3%, 2026.1.1. 이후 4%). 없으면 supplied_on, 둘 다 없으면 계산하지 않음")] = "") -> dict:
        """VAT tax invoice penalty tax for fictitious, missing or late invoices and e-invoice transmission (세금계산서 가산세).
    세금계산서 가산세(가공 2%·3%·4%는 발급·수취일 기준, 미발급 2%, 지연발급 1% 등은 공급일 기준 세율)와 합계표 가산세·전자세금계산서 전송 면제. 언제: 세금계산서 발급·수취 의무를 위반했을 때 가산세 금액을 구한다.
입력: 공급가액(원) → supply_amount, 가산세 유형 → kind, 공급일(YYYY-MM-DD, 세율 기준) → supplied_on, 가공 세금계산서등 발급·수취일 → issued_on(kind='가공'은 issued_on 또는 supplied_on 필수), 전자세금계산서 전송 여부 → e_invoice_transmitted.
결과: 가산세·적용 세율, 근거(부가가치세법 제60조제2항·제5항·제6항·제7항, 가공은 제60조제3항제1호·제2호와 법률 제21218호 부칙 제3조 — 2026.1.1. 전 발급·수취분은 종전 3%). 매출처별합계표 미제출·예정분확정제출은 e_invoice_transmitted로 면제 여부 확인.
  True → 가산세 0(제54조제2항), None → 주의 메시지, False → 기존 금액."""
        return _invoice_penalty_impl(supply_amount, kind, supplied_on, e_invoice_transmitted, issued_on)

    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("부가가치세법", "제60조(가산세)·제54조제2항"), _VAT_JULY_2027])
    def invoice_penalty_bundle(items: Annotated[list, Field(description="[{deal(거래 이름), kind(invoice_penalty의 kind와 같은 값), supply_amount, supplied_on?, issued_on?(가공 세금계산서등 발급·수취일 — kind='가공'은 issued_on 또는 supplied_on 필수)}] — 같은 거래(deal) 안에서 중복 배제 적용")]) -> dict:
        """VAT tax invoice penalty tax bundle with overlap exclusion for one supply (세금계산서 가산세).
    세금계산서 가산세 묶음 계산(부가가치세법 제60조2항 후문·9항 중복 배제 적용). 언제: 하나의 거래(공급건)에 여러 가산세 사유가 함께 있을 때 중복을 배제하고 합계를 구한다.
입력: items=[{deal(거래 이름), kind(invoice_penalty의 kind와 같은 값), supply_amount(공급가액, 원), supplied_on?(공급일 YYYY-MM-DD, 선택), issued_on?(가공 세금계산서등 발급·수취일)}].
  kind='가공'은 세율이 발급·수취일로 갈려(2%·3%·4%, 법률 제21218호 부칙 제3조) issued_on 또는 supplied_on이 없으면 계산하지 않음.
  kind: 지연발급·미발급·미발급_종이·지연전송·미전송·지연수취·매출처별합계표_미제출·매출처별합계표_예정분확정제출·신용카드매입공제·가공.
  같은 deal 안에서:
    · 지연발급(제60조2항1호)·미발급·미발급_종이(2호)가 있으면 그 deal의 지연전송·미전송(3·4호)은 0
    · 미발급·미발급_종이(2호)·가공(3호)이 있으면 그 deal의 매출처별합계표_*(6호)·지연수취·신용카드매입공제(7·5호)는 0 (단 5호 신용카드매입공제는 9항에 없으므로 그대로)
    · 지연발급(1호)·지연전송·미전송(3·4호)이 있으면 그 deal의 매출처별합계표_*(6호)는 0(9항2호)
결과: 가산세_합계, 계산.항목별: [{deal, kind, 가산세, 배제사유?}], 근거(부가가치세법 제60조2항 후문·9항)."""
        return _invoice_penalty_bundle_impl(items)

    @mcp.tool(annotations=CALC)
    @_guard
    def assessment_limitation(due_date: Annotated[str, Field(description="법정신고기한(YYYY-MM-DD, 부과할 수 있는 날 = 그 다음 날). 원천징수의무자에게 부과하는 원천징수분은 법정납부기한. 토·일·공휴일이면 국세기본법 제5조제1항으로 다음 날로 미뤄 계산")],
                              case: Annotated[Literal["일반", "무신고", "부정행위", "거짓·누락신고"], Field(description="일반(과소신고 등) / 무신고 / 부정행위로 포탈·환급 / 거짓·누락신고(상속세·증여세만 — 그 부분 15년)")] = "일반",
                              offshore: Annotated[bool, Field(description="역외거래(국제거래 또는 국외 자산·용역 관련 거래) 여부")] = False,
                              inheritance_gift: Annotated[bool, Field(description="상속세·증여세 여부")] = False,
                              withholding: Annotated[bool, Field(description="원천징수의무자(또는 납세조합)에게 부과하는 원천징수세액이면 True — 기산일이 법정납부기한 다음 날(국세기본법 시행령 제12조의3제2항제1호)")] = False,
                              accrued_on: Annotated[str | None, Field(description="납세의무 성립일(YYYY-MM-DD, 선택) — 역외거래 7년·10년은 2019.1.1. 이후 성립분부터. 법정신고기한이 2019년이고 offshore면 필요(예: 2018년 귀속 소득세는 성립일 2018-12-31)")] = None,
                              start: Annotated[Literal["신고기한", "성립일", "추징사유발생일"], Field(description="due_date가 무슨 날인지. 신고기한(기본): 확정신고기한·원천징수분 법정납부기한 — 그 다음 날부터 / 성립일: 종합부동산세(고지분·신고분 모두)는 과세기준일(6.1.)을 넣어 그 날부터, 인지세는 tax='인지세'·accrual_base와 함께 작성일을 넣어 그 다음 날부터 / 추징사유발생일: 공제·감면·비과세·낮은 세율 적용분을 의무불이행으로 추징하는 사유가 생긴 날 — 그 다음 날부터(국세기본법 시행령 제12조의3, 기간 셈은 민법 제157조)")] = "신고기한",
                              tax: Annotated[str | None, Field(description="세목(선택) — accrual_base와 함께 넣으면 납세의무 성립일을 계산해 accrued_on 대신 씀. 값은 tax_accrual_date의 tax와 같음(소득세·법인세·부가가치세·상속세·증여세·종합부동산세·인지세·원천징수 등)")] = None,
                              accrual_base: Annotated[str | None, Field(description="그 세목의 기준일(YYYY-MM-DD, 선택): 소득세·법인세·부가가치세는 과세기간이 끝나는 날, 상속세는 상속개시일, 증여세는 증여일, 원천징수는 지급일, 종합부동산세는 그 해 6월 1일")] = None,
                              offshore_kind: Annotated[Literal["국제거래", "국외자산·용역"] | None, Field(description=_OFFSHORE_KIND_DESC)] = None) -> dict:
        """Statute of limitations: national tax assessment limitation period and expiry date (부과제척기간).
    국세 부과제척기간과 만료일(2020년 이후 부과분 기준 현행 조문). 언제: 어느 과세기간의 세금이든 부과·제척기간이 언제까지인지 역산한다.
입력: 확정신고기한(원천징수분은 법정납부기한, YYYY-MM-DD) → due_date — 예정신고·중간예납기한은 넣지 않는다(기산일이 아님, 넣은 날이 그 모양이면 알림). 종합부동산세(신고분 포함)·인지세는 성립일, 감면 추징은 사유 발생일을 넣고 start로 구분, 부과 성격(일반·무신고·부정행위) → case, 역외거래 여부 → offshore, 상속세·증여세 여부 → inheritance_gift, 원천징수분 → withholding.
기한 특례: 법정신고기한(납부기한)이 토·일·공휴일·대체공휴일·노동절이면 다음 날이 기한(국세기본법 제5조제1항)이라 그다음 날부터 기산하고, 만료일이 토요일·공휴일이면 다음 날 만료(국세기본법 제4조·민법 제161조, 기본통칙 4-0…2). 공휴일표 2016~2027.
결과: 제척기간(년)·법정신고기한(적용)(원천징수분은 법정납부기한(적용))·기산일·만료일(이월 전 역법상 만료일 함께), 근거(국세기본법 제26조의2제1항·제2항·제4항, 시행령 제12조의3, 기한이 미뤄졌으면 제5조제1항, 만료일이 미뤄졌으면 제4조). 일반 5년(역외 7년), 무신고 7년(역외 10년), 부정행위 10년(역외 15년), 상속·증여 10년(부정 등 15년). 역외 7년·10년은 2019.1.1. 이후 납세의무 성립분부터이고 그 전 성립분은 5년·7년. 역외 부정행위 15년도 2018.12.31.까지 성립분은 국제거래(거래 상대가 비거주자·외국법인)에서 발생한 부정행위만이고 거주자끼리의 국외 자산·용역 거래는 10년(구 제26조의2제1항제1호, 법률 제16097호 부칙 제10조) — offshore_kind로 가르고, 비우면 두 결과를 '경우별'로 함께 보임(국제거래 15년은 법률 제12848호 부칙 제4조로 2015.1.1. 이후 부과할 수 있는 날이 개시하는 분부터라 이 도구 범위인 법정신고기한 2016.1.1. 이후분은 모두 15년). 법정신고기한 2016.1.1. 이후만 지원.
경정청구가 있으면 제척기간이 지나도 청구일부터 2개월 안에 경정할 수 있음(제26조의2제6항제3호) — 경정청구 기한은 refund_claim_deadline."""
        return _assessment_limitation_impl(due_date, case, offshore, inheritance_gift, withholding, accrued_on, start, tax, accrual_base, offshore_kind)

    @mcp.tool(annotations=CALC)
    @_guard
    def national_tax_refund_interest(
        refund_amount: Annotated[int, Field(gt=0, strict=True, description="가산금을 제외한 국세환급금(원)")],
        payments: Annotated[list[NationalTaxRefundPayment], Field(min_length=1, description="같은 국세의 납부 내역. 일시납은 한 건, 분할납부는 각 건을 입력")],
        end_date: Annotated[str, Field(description="충당일 또는 지급결정일 YYYY-MM-DD. 국세기본법 제51조제8항에 따른 충당은 지급결정일")],
    ) -> dict:
        """National tax refund interest by effective rate period (국세환급가산금).
    언제: 착오·이중납부 및 납부 후 경정·취소로 발생한 환급에 기본이율을 적용할 때.
    입력: 환급 원금은 refund_amount, 납부일·납부액 목록은 payments, 충당일 또는 지급결정일은 end_date.
    마지막 납부부터 환급 원금을 배정하고, 각 납부일 다음 날부터 종료일까지 이율 구간별로 계산한다.
    이율표 범위는 2015-03-06~2027-12-31이다(2027년 구간은 대조일 2026-12-24 현재 시행 이율 기준, 결과에 한계 표시). 시행령 제43조의3제2항 단서의 가중이율,
    제1항제2호~제4호의 별도 기산일, 국세기본법 제52조제3항의 가산 제외 판정은 이 도구의 적용 범위 밖이다.
    """
        from ..engine import calc_refund_interest

        result = calc_refund_interest.national_tax_refund_interest(
            refund_amount,
            [(_chk.to_date("paid_on", payment.paid_on), payment.amount) for payment in payments],
            _chk.to_date("end_date", end_date),
        )
        return _ok(result, " / ".join(calc_refund_interest.BASIS))

    @mcp.tool(annotations=CALC)
    @_guard
    def refund_claim_deadline(kind: Annotated[Literal["통상", "후발적", "증액경정"],
                                              Field(description="통상 = 법정신고기한이 지난 후 5년(제45조의2제1항 본문) / 후발적 = 사유가 발생한 것을 안 날부터 3개월(제2항) / "
                                                                "증액경정 = 결정·경정으로 증가된 세액, 처분이 있음을 안 날(통지를 받은 날)부터 3개월(2024년까지 안 날은 90일, 제1항 단서)")] = "통상",
                              tax: Annotated[Literal["", "법인세", "소득세", "양도소득세", "부가가치세", "상속세", "증여세", "원천징수", "종합부동산세"], Field(description="세목 — 법정신고기한을 직접 주지 않을 때 기간으로 계산(법인세·소득세·양도소득세·부가가치세·상속세·증여세·원천징수·종합부동산세). 양도소득세는 예정신고만 했어도 확정신고기한(다음 해 5.31.) 기준")] = "",
                              due_date: Annotated[str, Field(description="법정신고기한(YYYY-MM-DD, 법령상 날짜 — 토·일·공휴일·대체공휴일·노동절이면 도구가 다음 날로 미룸). 원천징수는 납부기한, 종합부동산세는 납부기한 — 이 둘은 tax도 함께 넣음(tax를 비우면 그 세목의 청구 요건·적용 시기를 보지 않음). 주면 year 등 기간 입력보다 우선")] = "",
                              year: Annotated[int | None, Field(description="법인세: 12월 결산 사업연도 / 소득세: 귀속연도(사망·출국 특례에서 직전 과세기간분이면 그 연도) / 양도소득세: 양도한 연도(토지거래허가 대상은 허가일이 속하는 연도) / 원천징수: 연말정산 귀속연도 / 종합부동산세: 과세연도", ge=2010, le=2030)] = None,
                              fiscal_year_end: Annotated[str, Field(description="법인세 사업연도 종료일(YYYY-MM-DD) — 12월 결산이 아니면")] = "",
                              period: Annotated[str, Field(description="부가가치세 과세기간 'YYYY-1' 또는 'YYYY-2'(확정신고 기준, vat_type='예정'이면 그 기의 예정신고기간). 간이과세자(vat_type='간이')는 'YYYY'")] = "",
                              tax_base_date: Annotated[str, Field(description="상속세: 상속개시일 / 증여세: 증여받은 날 / 소득세 special='사망': 사망일(상속개시일), special='출국': 출국일(YYYY-MM-DD)")] = "",
                              event_date: Annotated[str, Field(description="후발적: 사유가 발생한 것을 안 날(판결 확정을 안 날 등) / 증액경정: 처분이 있음을 안 날(통지를 받은 날). YYYY-MM-DD")] = "",
                              sincere_filing: Annotated[bool, Field(description="성실신고확인서 제출(법인세 4개월, 소득세 6월 30일)")] = False,
                              abroad: Annotated[bool, Field(description="상속세: 피상속인이나 상속인이 외국에 주소(신고기한 9개월)")] = False,
                              closed_on: Annotated[str, Field(description="부가가치세: 폐업일(YYYY-MM-DD) — 신고기한이 폐업일이 속한 달의 다음 달 25일(부가가치세법 제49조제1항·제67조제1항). 넣으면 period는 쓰지 않음")] = "",
                              vat_type: Annotated[Literal["일반", "간이", "예정"], Field(description="부가가치세: 일반(확정신고, 기본) / 간이(간이과세자 — period 'YYYY', 다음 해 1.25.) / 예정(예정신고기간분 — period 'YYYY-1'·'YYYY-2', 예정신고기한 기준으로 내고 확정신고기한 기준 날짜도 함께)")] = "일반",
                              special: Annotated[Literal["", "사망", "출국"], Field(description="소득세 확정신고 특례(소득세법 제74조): 사망 = 상속개시일이 속하는 달의 말일부터 6개월 / 출국 = 출국일 전날. tax_base_date에 사망일·출국일")] = "",
                              consolidated: Annotated[bool, Field(description="법인세: 연결납세(연결모법인) — 신고기한 4개월(법인세법 제76조의17제1항)")] = False,
                              holding_tax_filed: Annotated[bool, Field(description="종합부동산세: 종합부동산세법 제16조제3항에 따라 신고한 경우 true(제45조의2제1항). 기본 false = 부과·고지받은 경우(제6항 — 2023.1.1. 당시 납부기한 후 5년이 지나지 않은 분만, 후발적은 2023.1.1. 이후 사유만)")] = False,
                              carryforward_credit: Annotated[bool, Field(description="통상(법인세·소득세): 이월하여 공제받는 세액공제액의 경정청구이면 true — 5년이 지났어도 2025.12.31.까지(법률 제20611호 부칙 제6조제3항)")] = False) -> dict:
        """Refund claim deadline: request for rectification, 5-year and 3-month subsequent claims (경정청구).
    경정청구 기한(국세기본법 제45조의2) — 통상 5년·후발적 3개월·증액경정분 3개월, 기한 특례(제5조제1항) 반영. 언제: '경정청구 언제까지 할 수 있나', 경정청구기간 계산, 후발적 경정청구 기한.
입력: 청구 종류 → kind, 법정신고기한 → due_date(또는 세목 → tax와 기간 → year·fiscal_year_end·period·tax_base_date), 사유를 안 날·통지받은 날 → event_date, 성실신고확인 → sincere_filing, 상속 외국 주소 → abroad.
신고기한을 스스로 정하는 경우: 법인세(3개월·성실신고 4개월·연결납세 4개월), 소득세(5.31.·성실신고 6.30.·사망 6개월·출국 전날), 양도소득세(확정신고기한), 부가가치세(확정 25일·폐업 다음 달 25일·간이과세자 다음 해 1.25.·예정신고기간분), 상속세·증여세, 연말정산 원천징수, 종합부동산세. 세목과 기간으로 정한 경우 결과에 납세의무 성립일도 함께 냄.
계산: 법정신고기한이 토·일·공휴일·대체공휴일·노동절이면 다음 날이 기한(제5조제1항) → 그 기한이 지난 후 5년(민법 제157조·제159조·제160조, 국세기본법 제4조: 기한의 5년 뒤 같은 날, 없으면 그 달 말일) → 그 날이 다시 토·일·공휴일이면 다음 날.
  후발적은 안 날의 3개월 뒤 같은 날(제2항, 통상 기간과 별개), 증액경정은 통지받은 날의 3개월 뒤 같은 날(법정신고기한 후 5년 한도). 2024.12.31. 개정(2025.1.1. 시행) 전 증액경정분은 90일 — 시행 당시 3개월이 지나지 않았으면 3개월(부칙 제6조제1항).
공휴일표: 2016~2027(법정공휴일·대체공휴일·선거일·임시공휴일, data/kr_holidays.json). 표 밖의 해는 토·일·고정 공휴일만 보고 결과에 '확인하지 못함'으로 표시.
결과: 경정청구_기한·요일, 법정신고기한(법령상·적용·건너뛴 날), 기간_말일, 판정·근거. 원천징수(제45조의2제5항)는 납부기한, 종합부동산세(제6항)는 납부기한 기준.
종합부동산세 고지분(기본): 납부기한 후 5년이 2023.1.1. 전에 지난 분(대체로 2017년분까지)의 통상·증액경정과 2023.1.1. 전에 끝나는 증액경정 기한은 계산하지 않고, 후발적은 제6항 준용 대상이 아니라는 판단을 붙여 3개월을 냄(법률 제19189호 부칙 제5조제3항) — 신고한 경우는 holding_tax_filed. 증액경정 통지를 5년 한도 뒤에 받은 경우는 기한을 내지 않음. 이월세액공제 경정청구 특례(2025.12.31.까지)는 carryforward_credit.
지원하지 않음: 2016년 전 사유·통지, 종전 3년 청구기간이 2015.1.1. 전에 끝난 분(법정신고기한이 대체로 2011년 이전 — 부칙 제7조제2항에 따라 종전 규정, 입력 오류로 돌려줌), 후발적 2개월 경과조치, 비거주자·외국법인의 원천징수분 경정청구. 사유가 후발적 사유(제2항 각 호, 시행령 제25조의2)에 해당하는지는 판단하지 않음."""
        return _refund_claim_deadline_impl(kind, tax, due_date, year, fiscal_year_end, period, tax_base_date, event_date, sincere_filing, abroad,
                                           closed_on, vat_type, special, consolidated, holding_tax_filed, carryforward_credit)

    return assessment_limitation
