"""금융소득 종합과세, 배당세액공제와 기타소득을 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from datetime import date
from typing import Annotated, Any, Literal, cast

from pydantic import Field

from ..engine import errors
from ..engine.income._data import income_value
from ..engine.rate_table import rate_rows
from .. import vocab
from ..engine import calc_cit as C, calc_income as I, verified2027 as _V27
from ..engine.exact import floor_won as _floor_won, trunc_won as _trunc_won
from ..tools_income import (
    dividend_tax_credit_impl as _dividend_tax_credit_impl,
    other_income_aggregate_impl as _other_income_aggregate_impl,
    religious_income_impl as _religious_income_impl,
)

from ._common import CALC, _ok
from ._item_specs import _specs_from_vocab, _validate_items
from ._year_rules import YEAR_TO_2027, _open_2027, _rate_year
from .debt_and_dividends import _bonus_share_sources


def _fin_2027(credit: bool = False) -> list:
    """2027 귀속 금융소득 합산·배당세액공제에 붙이는 대조 기록."""
    out = [
        "소득세법 제17조제3항 배당가산율 100분의 11 — 2027.1.1. 시행(법률 제21221호, 2025.12.23. 공포, 부칙 제1조제2호), "
        "2026.12.31. 이전에 지급받은 배당은 종전 100분의 10(같은 부칙 제14조) — 지급일(paid_date)로 나눔"
        f"(대조일 {_V27.VERIFIED_ON_TEXT})",
        _V27.same("소득세법", "제14조제3항제6호(종합과세기준금액 2천만원)·제16조·제55조제1항·제56조·제62조·제63조·제129조제1항제1호·제2호"),
        "소득세법 제17조제2항제1호의2·제3항제1호의2(자기주식등 취득에 따른 의제배당 — 2027.1.1. 이후 취득분, 부칙 제4조·제5조)와 "
        "제4항(자본준비금 감액배당 중 주권비상장법인 주주·주권상장법인 대주주의 주식 장부가액 초과분) 신설"
        f"({_V27.ACTS['소득세법']} 2026.12.22. 공포) — 이 두 유형은 kind에 없어 계산하지 않음. 해당 금액은 넣지 말고 따로 판단",
        "조세특례제한법 제104조의27 — 고배당기업 요건(제1항제2호·제3호다목·라목)만 바뀌고 세율(제2항)은 그대로"
        f"({_V27.ACTS['조세특례제한법']} 2026.12.22. 공포). 요건 충족 여부는 입력으로 받음",
    ]
    if not credit:
        out.append(f"소득세법 시행령 제25조·제26조·제26조의3·제27조·제27조의3 — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 {_V27.VERIFIED_ON_TEXT})")
    else:
        out.append(f"소득세법 시행령 제116조의2 — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 {_V27.VERIFIED_ON_TEXT})")
    return out + [_V27.LIMIT]


def _직장공제회_원천(amt: int, 납입연수, year: int) -> str:
    """직장공제회 초과반환금 원천징수 설명 — 기본세율 연분연승(소득세법 제129조①1호다목, 제63조①).
    납입연수가 없으면 금액을 내지 않고 계산 방법만 적는다."""
    방법 = "분리과세(제14조③3호), 원천징수는 기본세율(제129조①1호다목) 연분연승(제63조①): (초과반환금 − 40% − 납입연수공제) ÷ 납입연수 × 기본세율 × 납입연수"
    if 납입연수 is None:
        return 방법 + " — 납입연수(contribution_years) 입력 시 세액 계산, 금융소득 합계·합산액 모두 제외"
    if isinstance(납입연수, bool) or not isinstance(납입연수, (int, float)) or 납입연수 < 0 or (납입연수 >= 1 and 납입연수 != int(납입연수)):
        return 방법 + f" — contribution_years={납입연수!r}: 납입연수는 정수 연수로 입력(1년 미만은 1년), 세액 미계산, 금융소득 합계·합산액 모두 제외"
    n = max(1, int(납입연수))   # 1년 미만은 1년(제63조①)
    if n <= 5:
        연수공제 = 300_000 * n
    elif n <= 10:
        연수공제 = 1_500_000 + 500_000 * (n - 5)
    elif n <= 20:
        연수공제 = 4_000_000 + 800_000 * (n - 10)
    else:
        연수공제 = 12_000_000 + 1_200_000 * (n - 20)
    과표 = max(0, amt - _floor_won(amt, 0.4) - 연수공제)
    연평균 = 과표 // n
    세액 = I.income_tax(연평균, _rate_year(year)) * n
    return (방법 + f" — 납입연수 {n}년: ({amt:,} − {_floor_won(amt, 0.4):,} − {연수공제:,}) ÷ {n} = {연평균:,}원,"
            f" 기본세율 세액 {I.income_tax(연평균, _rate_year(year)):,}원 × {n} = 산출세액 {세액:,}원, 금융소득 합계·합산액 모두 제외")


# 조세특례제한법 제104조의27제2항 특례배당소득 세율표(법률 제21223호 신설, 2026.9.18. 시행본 MST 284389 원문 대조 2026-11-14)
_HIGH_DIV_BRACKETS = ((20_000_000, 0, 0.14, 0), (300_000_000, 2_800_000, 0.20, 20_000_000),
                      (5_000_000_000, 58_800_000, 0.25, 300_000_000), (None, 1_233_800_000, 0.30, 5_000_000_000))


def _high_dividend_tax(x: int) -> int:
    for upper, base, r, over in _HIGH_DIV_BRACKETS:
        if upper is None or x <= upper:
            return base + _trunc_won(x - over, r)
    raise AssertionError("마지막 구간의 상한이 None이라 도달하지 않음")


def _high_dividend_formula(x: int) -> str:
    for upper, base, r, over in _HIGH_DIV_BRACKETS:
        if upper is None or x <= upper:
            return (f"{x:,} × {r:.0%}" if not base else f"{base:,} + ({x:,} − {over:,}) × {r:.0%}") + f" = {_high_dividend_tax(x):,}원"
    raise AssertionError("마지막 구간의 상한이 None이라 도달하지 않음")


# ── 배당세액공제(소득세법 제56조)와 비교과세(제62조) ─────────────────────────────
# 연도표(조문·부칙 대조, Claude 10-28):
#   · 제56조①④(배당세액공제 = Gross-up 금액, 대상은 2천만원 초과 배당), 제15조2호 후단(공제 후 세액이
#     제62조2호 금액보다 작아지지 않게 — 곧 공제 한도 = 산출세액 − 제62조2호 금액): 2016~2027 문언 같음.
#   · Gross-up 가산율: 지급일 기준 11%(2023.12.31.까지 지급)·10%(2024.1.1.~2026.12.31. 지급)·11%(2027.1.1.~) — Gross-up 금액은 financial_income_aggregate가 항목별 paid_date로 계산한 값을 쓴다.
#   · 제62조2호 가목 단서(원천징수되지 않은 이자소득등의 세율):
#       2016 — "제127조에 따라 원천징수되지 아니하는 소득에 대해서는 제129조제1항제1호라목의 세율"(14%) 하나.
#       2017~ — 2)·3)으로 나뉨: 원천징수되지 않은 비영업대금의 이익(제16조①11호)은 제129조①1호나목(25%),
#               그 밖은 라목(14%). 법률 제14389호(2016.12.20) 부칙 제1조(2017.1.1. 시행)·
#               제2조①("이 법 시행 이후 발생하는 소득분부터 적용") → 2017 귀속부터.
#   · 비영업대금 중 온라인투자연계금융업자 경유 이자 14%: 엔진 I.withholding_rate("온투업이자", year) 연도표를 그대로 쓴다.
#   · 2016~2018 제62조1호 나목 단서·2호 가목 1)(조세특례제한법 제104조의27 배당)은 2018.12.31. 삭제 — 지원하지 않음.
_DTC_비영업대금 = ("비영업대금이익", "소비대차전환이자")   # 제16조①11호 (소비대차전환이자도 같은 호, 시행령 제26조③)


def _기타소득_분리_원천징수(소득: int, rule: dict) -> tuple:
    """복권·승마투표권·슬롯머신 등(제14조③8호라목·마목) 원천징수세액: 소득금액 3억원 이하 20%, 초과분 30%(제129조①6호가목·라목)."""
    기준 = rule.get("고율기준금액")
    세율 = rule.get("원천징수세율", 0.2)
    if 기준 is not None and 소득 > 기준:
        고율 = rule.get("고율세율", 0.3)
        return int(기준 * 세율 + (소득 - 기준) * 고율), f"{기준:,} × {세율 * 100:.0f}% + 초과분 {소득 - 기준:,} × {고율 * 100:.0f}%"
    return int(소득 * 세율), f"{소득:,} × {세율 * 100:.0f}%"


# ── 종교인소득(기타소득 제21조①26호) ──────────────────
# 2018.1.1. 시행 — 부칙 <제13558호,2015.12.15> 제1조 단서: "제12조, 제14조, 제21조, 제73조, 제80조, 제145조의3,
# 제155조의6, 제164조 및 제170조의 개정규정은 2018년 1월 1일부터 시행한다." → 2016·2017 과세기간은 과세 전.
# 연도표: (부터, 까지, 값, 근거). 까지=None이면 2026까지.
def _종교인_구간(name):
    rows = rate_rows(name)
    return [(row.start, rows[i + 1].start - 1 if i + 1 < len(rows) else None, *row.value, row.source)
            for i, row in enumerate(rows)]



_종교인_식사대_월한도 = _종교인_구간("income.religious_meal")
_종교인_보육_월한도 = _종교인_구간("income.religious_care")
_종교인_자가운전_임차포함 = _종교인_구간("income.religious_vehicle")
# 시행령 제87조3호 표(2018~2026 같은 표 — 기준일별 law_article로 대조): (구간 상한, 기본액, 초과분 비율, 구간 하한)
_종교인_필요경비표 = [(20_000_000, 0, 0.8, 0), (40_000_000, 16_000_000, 0.5, 20_000_000),
                     (60_000_000, 26_000_000, 0.3, 40_000_000), (None, 32_000_000, 0.2, 60_000_000)]


def _연도값(표, year):
    for row in 표:
        if row[0] <= year and (row[1] is None or year <= row[1]):
            return row[2:]
    raise C.NoYearTable(f"{year}년 종교인소득 연도표 없음")


def _종교인_필요경비_표(받은금액: int) -> tuple[int, str]:
    for 상한, 기본, 율, 하한 in _종교인_필요경비표:
        if 상한 is None or 받은금액 <= 상한:
            금액 = int(기본 + (받은금액 - 하한) * 율)
            if 기본 == 0:
                return 금액, f"{받은금액:,} × {율 * 100:.0f}% = {금액:,}"
            return 금액, f"{기본:,} + ({받은금액:,} − {하한:,}) × {율 * 100:.0f}% = {금액:,}"
    raise ValueError("필요경비 표 구간 없음")


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    def financial_income_aggregate(year: YEAR_TO_2027,
                                   items: Annotated[list, Field(description="금융소득 항목 [{kind, amount, withheld?, ...}]. "
                                       "kind: 예금이자·비영업대금이익·소비대차전환이자·외상매출금지급기일연장이자·저축성보험차익·투자신탁환매이익·파생결합사채이익·장내파생상품이익·"
                                       "상장법인현금배당·비상장법인현금배당·의제배당_잉여금자본전입·인정배당·의제배당_감자·재평가적립금감액배당·자본준비금감액배당·고배당기업배당·출자공동사업자배당·외국법인배당·환매조건부매매차익·법원보증금이자·비실명이자·비실명배당·직장공제회초과반환금·통합발행채권할인액·손해배상법정이자·공익신탁이익. "
                                       "비실명이자·비실명배당: 실지명의 미확인 소득(제129조제2항제2호, 분리과세·합계 제외), real_name_act=true면 금융실명법 제5조 세율. "
                                       "withheld=false: 국내에서 원천징수되지 않은 이자·배당(개인 간 대여 이자, 국외 배당)은 2천만원 이하여도 종합과세(제14조제3항제6호), 기본 true. "
                                       "의제배당_잉여금자본전입은 source 필수 — 이익잉여금·자기주식처분이익·상환주식_주식발행초과금·자기주식소각이익_2년내(과세) / 주식발행초과금·자본준비금·재평가적립금·합병차익·분할차익·주식의포괄적교환차익·주식의포괄적이전차익·자기주식소각이익(과세 제외) / 재평가적립금_토지1%. "
                                       "투자신탁환매이익은 components 필수 — [{asset, gain}] 목록, asset이 '상장주식'인 손익만 빼고 나머지(채권·비상장주식·배당·이자 등 아무 이름)는 합산, 손실은 음수. "
                                       "예: {kind:'투자신탁환매이익', amount:18000000, components:[{asset:'상장주식', gain:3000000}, {asset:'배당', gain:15000000}]}. "
                                       "직장공제회초과반환금은 contribution_years(납입연수)를 주면 연분연승 세액까지. "
                                       "paid_date(YYYY-MM-DD, 선택): 배당 가산율·Gross-up 제외(2025.1.1. 이후 취득·지급분)·비실명 세율을 지급일로 정함 — 없으면 귀속연도 안 지급으로 봄")]) -> dict:
        """Financial income global taxation: interest and dividend aggregation and gross-up (금융소득 종합과세).
    종합소득 합산 금융소득(이자·배당)과 Gross-up 계산(소득세법 제14·16·17·56조).
    언제: 종합소득세 신고에서 금융소득 종합과세 대상 여부와 배당가산(Gross-up)액을 계산할 때.
    입력: 귀속연도(2016~2027) → year, 금융소득 항목 목록 [{kind, amount, ...}] → items. 2027 귀속은 2026.12.22. 개정과 대조한 기록을 `대조`에 붙인다(자기주식 취득 의제배당 등 새 유형은 계산하지 않음).
      kind 허용값(어휘 기반, 별칭 포함):
        · 예금이자 / 비영업대금이익 / 소비대차전환이자(거래 대금이 소비대차로 바뀐 뒤의 이자)
        · 외상매출금지급기일연장이자 — 지급기일 연장 대가(사업소득)
        · 저축성보험차익 — 만기·해지 보험금 − 납입보험료
        · 투자신탁환매이익 / 파생결합사채이익 / 장내파생상품이익(양도소득)
        · 상장법인현금배당·비상장법인현금배당·인정배당 — Gross-up 대상(paid_date로 지급일 가산율)
        · 의제배당_잉여금자본전입 — 무상주(재원 source)
        · 의제배당_감자 — 감자 의제배당(2025.1.1. 이후 취득분 중 법인세 미과세는 corp_tax_paid=false → Gross-up 제외)
        · 재평가적립금감액배당·자본준비금감액배당 — 제17조제3항제6호·제7호(2025.1.1. 이후 지급분 Gross-up 제외, paid_date)
        · 고배당기업배당 — 조특법 제104조의27(2026.1.1. 이후 받는 배당, 법률 제21223호 부칙 제23조): separate_election=true면 특례배당소득을 종합과세표준·Gross-up에서 빼고 분리 산출세액(2천만 이하 14%, 3억 이하 280만+20%, 50억 이하 5,880만+25%, 초과 123,380만+30%), false면 일반 상장배당. 2천만원 기준금액 판정 포함 여부는 근거 없음(해석례 없음)이라 두 경우를 함께 보여줌
        · 출자공동사업자배당 — 무조건 종합과세, 2천만원 판정 제외, 원천 25%
        · 외국법인배당·환매조건부매매차익 — 조건부 종합과세
        · 법원보증금이자·비실명이자·비실명배당(paid_date로 지급일 세율)·직장공제회초과반환금 — 분리과세, 합계 제외
        · 손해배상법정이자(기타소득)·공익신탁이익(비과세)·통합발행채권할인액 — 합계 제외
    결과: 판단(항목별 이자/배당/제외·Gross-up 대상 여부)·결과(이자소득금액·배당소득금액·합산액)·계산(중간값). 금융소득 종합과세·배당가산."""

        # 어휘의 항목 이름과 다른 흔한 표기를 정식 이름으로 해결(예: 장내파생상품→장내파생상품이익)
        _kind_별칭 = {"장내파생상품": "장내파생상품이익",
                     # 평소 말(처음 쓰는 사람 점검 2026-10-30): 내국법인 현금배당은 상장·비상장 계산이 같아 상장으로 둠, 이자는 예금이자로
                     "배당": "상장법인현금배당", "배당금": "상장법인현금배당", "현금배당": "상장법인현금배당", "배당소득": "상장법인현금배당", "주식배당금": "상장법인현금배당",
                     "이자": "예금이자", "이자소득": "예금이자", "은행이자": "예금이자", "적금이자": "예금이자", "예금 이자": "예금이자"}
        _해석 = []
        for it in items:
            k = it.get("kind", "")
            if k in _kind_별칭:
                it["kind"] = _kind_별칭[k]
                _해석.append(f"kind '{k}' → '{it['kind']}'" + ("(내국법인 현금배당은 상장·비상장 계산이 같음)" if it["kind"] == "상장법인현금배당" else ""))

        _extra = [f"항목 {i+1}(저축성보험차익): 계약 {year - int(cast(Any, it.get('contract_year')))}년 유지 — 비과세 요건(시행령 제25조: 납입 한도·월적립식 등) 충족 여부를 'exempt_conditions_met'(true/false)로 입력 필요"
                  for i, it in enumerate(items or []) if isinstance(it, dict) and it.get("kind") == "저축성보험차익" and it.get("contract_year")
                  and year - int(cast(Any, it.get("contract_year"))) >= 10 and it.get("exempt_conditions_met") is None]
        _excl = tuple(k for k, v in vocab.rule("의제배당_잉여금자본전입", year)["재원별"].items() if v == "의제배당 아님")
        _extra += [f"항목 {i+1}(의제배당_잉여금자본전입, {it.get('source')}): 과세 제외 재원이라 무상주 자체는 의제배당이 아니지만, 법인이 자기주식을 보유해 다른 주주의 지분율이 오른 부분은 의제배당(소득세법 제17조②5호, Gross-up 비대상) — 그 금액을 'self_stock_shift'로 입력 필요(없으면 0)"
                   for i, it in enumerate(items or []) if isinstance(it, dict) and it.get("kind") == "의제배당_잉여금자본전입"
                   and it.get("source") in _excl and it.get("self_stock_shift") is None]   # 과세 제외 재원이면 자기주식 미배정 상승분이 빠지지 않도록
        _v = _validate_items(items, "kind", _specs_from_vocab("financial_income_aggregate", "kind"), extra=_extra)
        if _v: return _v

        # Gross-up 가산율은 어휘에서 가져온다(연도별)
        배당_규칙 = vocab.rule("상장법인현금배당", year)
        rate = 배당_규칙.get("Gross-up가산율", 0.1)
        # 가산율은 지급일 기준(소득세법 제17조③: 법률 제19933호 부칙 제14조 — 2024.1.1. 이후 지급분 10%, 법률 제21221호 부칙 — 2027.1.1. 이후 지급분 11%).
        # 항목에 paid_date가 있으면 그 날짜로, 없으면 귀속연도 안에 지급한 것으로 보고 연도 가산율(어휘)을 쓴다.
        def _gu_rate_on(paid):
            if not paid:
                return rate, None
            d = date.fromisoformat(str(paid))
            return vocab.rule_on("상장법인현금배당", int(d.strftime("%Y%m%d"))).get("Gross-up가산율", rate), d
        gu_by_rate: dict[float, int] = {}
        cur_rate = rate
        cur_pd = None
        지급일_주의: list[str] = []
        판단, inc, div_n, div_g, exc = [], 0, 0, 0, 0
        항목별: list[dict] = []  # 계산.항목별용: [{항목, 금액, 구분}]

        특례배당 = 0        # 조특법 제104조의27 특례배당소득(합산배제 신청분) — 종합소득과세표준 밖, 분리 산출세액
        미원천 = 0          # 국내에서 원천징수되지 않은 이자·배당 — 2천만원 이하여도 종합과세(제14조③6호)
        미원천_이자 = 0
        cur_withheld = True

        def add(항목, 구분, 금액, 근거, 이유, gu=None):
            nonlocal inc, div_n, div_g, exc, 미원천, 미원천_이자, cur_rate
            if 구분 == "배당" and gu and cur_pd is not None and cur_pd.year != year and cur_rate != rate:
                지급일_주의.append(f"{항목} {금액:,}원: 귀속연도 {year}년이지만 지급일 {cur_pd} — 가산율 {cur_rate:.0%}(지급일 기준, 소득세법 제17조③ 개정 부칙)")
            if 구분 in ("이자", "배당") and not cur_withheld and 항목 != "출자공동사업자배당":
                미원천 += 금액
                if 구분 == "이자":
                    미원천_이자 += 금액
                이유 = 이유 + " / 원천징수되지 않음 — 2천만원 이하여도 종합과세(소득세법 제14조③6호)"
            if 구분 == "이자": inc += 금액
            elif 구분 == "배당" and gu:
                div_g += 금액
                gu_by_rate[cur_rate] = gu_by_rate.get(cur_rate, 0) + 금액
            elif 구분 == "배당": div_n += 금액
            else: exc += 금액
            결론 = {"이자": "이자소득", "배당": "배당소득(Gross-up 대상)" if gu else "배당소득(Gross-up 비대상)"}.get(구분, "금융소득 제외")
            판단.append({"항목": 항목, "결론": 결론, "금액": 금액, "근거": 근거, "이유": 이유})
            # 계산.항목별용 세부 구분 결정
            if 구분 == "이자":
                세부구분 = "이자"
            elif 구분 == "배당":
                if 항목 == "출자공동사업자배당":
                    세부구분 = "출자공동"
                elif gu:
                    세부구분 = "GU대상"
                else:
                    세부구분 = "GU비대상"
            else:
                세부구분 = "제외"
            항목별.append({"항목": 항목, "금액": 금액, "구분": 세부구분})

        for it in items:
            k, amt = it.get("kind", ""), int(it.get("amount", 0))
            cur_withheld = it.get("withheld", True) is not False
            try:
                cur_rate, _pd = _gu_rate_on(it.get("paid_date"))
            except ValueError:
                raise ValueError(f"paid_date={it.get('paid_date')!r} — 지급일을 YYYY-MM-DD 형식의 실제 날짜로 넣으세요(예: 2025-04-30)")
            cur_pd = _pd
            _규칙_지급일 = (lambda n: vocab.rule_on(n, int(_pd.strftime("%Y%m%d")))) if _pd else (lambda n: vocab.rule(n, year))
            if k == "예금이자":
                add(k, "이자", amt, "소득세법 제16조①1호", "국내 예금 이자")
            elif k in ("비영업대금이익", "소비대차전환이자"):
                add(k, "이자", amt, "소득세법 제16조①11호, 시행령 제26조③", "금전 대여 이익 — 외상매출금이 소비대차로 전환된 이자 포함")
            elif k == "외상매출금지급기일연장이자":
                add(k, "제외", amt, "소득세법 시행령 제26조③", "물품 대금 지급기일 연장 이자는 사업소득(금융소득 아님)")
            elif k == "장내파생상품이익":
                add(k, "제외", amt, "소득세법 제94조①5호", "파생상품 거래 이익은 양도소득")
            elif k == "저축성보험차익":
                gain = int(it.get("payout", amt)) - int(it.get("premium", 0))
                held = year - int(it.get("contract_year", year))
                if held >= 10 and it.get("exempt_conditions_met") is True:
                    add(k, "제외", max(gain, 0), "소득세법 제16조①9호, 시행령 제25조①", f"계약 {held}년 유지 + 비과세 요건(납입 한도 등) 충족 — 비과세")
                elif it.get("annuity"):
                    add(k, "제외", max(gain, 0), "소득세법 제16조①9호, 시행령 제25조", "비과세 요건 연금형 — 과세 제외(요건 충족 전제)")
                else:
                    add(k, "이자", max(gain, 0), "소득세법 제16조①9호, 시행령 제25조", f"만기보험금 − 납입보험료 = {gain:,}원(10년 미만 등 비과세 요건 미충족)")
            elif k == "투자신탁환매이익":
                comps = it.get("components") or []
                if comps and not (isinstance(comps, list) and all(isinstance(c, dict) for c in comps)):   # dict 형태 components는 크래시 대신 형식 안내
                    return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": [f"항목({k}): 'components'는 [{{'asset': '상장주식'|'채권'|'비상장주식'|…, 'gain': 원(손실은 음수)}}] 목록이어야 함 — 집합투자기구 이익 중 상장주식 양도차익은 제외(소득세법 시행령 제26조의2④)"],
                            "예시": {"kind": "투자신탁환매이익", "amount": 12000000, "components": [{"asset": "상장주식", "gain": 10000000}, {"asset": "채권", "gain": -3000000}, {"asset": "비상장주식", "gain": 5000000}]}})
                net = sum(int(c.get("gain", 0)) for c in comps if c.get("asset") != "상장주식") if comps else amt
                add(k, "배당", max(net, 0), "소득세법 제17조①5호, 시행령 제26조의2", "상장주식 양도·평가 손익 제외, 나머지 손익 통산", gu=False)
            elif k == "파생결합사채이익":
                add(k, "배당", amt, "소득세법 제17조①5호의2", "파생결합사채 이익 — 배당소득, Gross-up 비대상", gu=False)
            elif k in ("상장법인현금배당", "비상장법인현금배당"):
                add(k, "배당", amt, "소득세법 제17조①1호, 제56조", "내국법인 이익배당 — 법인세 과세 재원, Gross-up 대상", gu=True)
            elif k == "인정배당":
                add(k, "배당", amt, "소득세법 제17조①4호, 제56조", "법인세법상 배당 소득처분 — Gross-up 대상", gu=True)
            elif k in ("의제배당_감자", "재평가적립금감액배당", "자본준비금감액배당"):
                # 제17조③1호·6호·7호(2024.12.31. 신설) — 법률 제20615호 부칙: 2025.1.1. 이후 자본의 감소 또는 재평가적립금·자본준비금의 감액으로
                # 취득하거나 지급받는 소득분부터 Gross-up 제외. paid_date = 취득·지급일(없으면 귀속연도 안에 취득·지급한 것으로 봄)
                _r = _규칙_지급일(k)
                _기준 = f"취득·지급일 {_pd}" if _pd else f"{year}년 귀속(취득·지급일 미입력)"
                if k == "의제배당_감자":
                    if _r.get("Gross-up_제외_법인세미과세"):
                        if it.get("corp_tax_paid") is None:
                            return errors.input_error(f"의제배당_감자 {amt:,}원({_기준}): 2025.1.1. 이후 자본의 감소로 취득한 의제배당은 법인의 소득에 법인세가 과세되지 않은 배당이면 Gross-up 제외(소득세법 제17조③1호) — corp_tax_paid(감자 재원에 법인세가 과세됐는지 true/false) 입력 필요")
                        if it["corp_tax_paid"] is False:
                            add(k, "배당", amt, "소득세법 제17조②1호, 제17조③1호(법률 제20615호 부칙)", f"자본 감소 의제배당 중 법인세가 과세되지 않은 배당 — Gross-up 제외({_기준}, 2025.1.1. 이후분)", gu=False)
                        else:
                            add(k, "배당", amt, "소득세법 제17조②1호, 제56조", f"자본 감소 의제배당 — 법인세 과세 재원이라 Gross-up 대상({_기준})", gu=True)
                    else:
                        add(k, "배당", amt, "소득세법 제17조②1호, 제56조", f"자본 감소 의제배당 — Gross-up 대상({_기준}: 2024.12.31. 이전분은 제17조③에 제외 사유 없음)", gu=True)
                else:
                    _호 = "6호" if k == "재평가적립금감액배당" else "7호"
                    _뜻 = "자산재평가법 제28조② 위반 재평가적립금 감액 배당" if _호 == "6호" else "법인세법 제18조8호나목·다목 자본준비금 감액 배당"
                    if _r.get("Gross-up") is False:
                        add(k, "배당", amt, f"소득세법 제17조①1호, 제17조③{_호}(법률 제20615호 부칙)", f"{_뜻} — Gross-up 제외({_기준}, 2025.1.1. 이후분)", gu=False)
                    else:
                        add(k, "배당", amt, "소득세법 제17조①1호, 제56조", f"{_뜻} — {_기준}: 2024.12.31. 이전분은 제17조③에 제외 사유가 없어 Gross-up 대상으로 계산(당시 과세·가산 여부는 해석 확인)", gu=True)
                if not _pd and income_value("income.dividend_payment_note", year):
                    지급일_주의.append(f"{k} {amt:,}원: 2025.1.1. 이후 취득·지급분부터 Gross-up 제외(법률 제20615호 부칙) — 2024년 귀속이지만 2025년에 취득·지급했다면 paid_date를 넣어 다시 계산")
            elif k == "고배당기업배당":
                _r = _규칙_지급일(k)
                if _r.get("특례대상") and it.get("separate_election") is False:
                    add(k, "배당", amt, "소득세법 제17조①1호, 제56조", "고배당기업 배당이지만 분리과세 특례를 신청하지 않음 — 일반 상장법인 배당으로 계산(Gross-up 대상)", gu=True)
                    지급일_주의.append(f"{k} {amt:,}원: 조세특례제한법 제104조의27 특례 미신청으로 보고 일반 배당으로 계산 — 신청하면 separate_election=true로 분리 산출세액 계산")
                elif _r.get("특례대상") and it.get("separate_election") is True:
                    # 조특법 제104조의27①: 특례배당소득은 종합소득과세표준에 합산하지 않음, ②: 따로 세율표로 산출세액, ③: 합산배제 신청.
                    # 특례배당소득 = 금전으로 받은 금액(조특령 제104조의24①) — amount에 금전 배당액을 넣는 것으로 봄.
                    특례배당 += amt
                    _기준 = f"지급일 {_pd}" if _pd else f"{year}년 귀속(지급일 미입력 — 귀속연도 안에 받은 것으로 봄)"
                    판단.append({"항목": k, "결론": "특례배당소득 — 종합소득과세표준·Gross-up·배당세액공제에서 제외, 분리 산출세액", "금액": amt,
                               "근거": "조세특례제한법 제104조의27제1항·제2항·제3항, 법률 제21223호 부칙 제23조",
                               "이유": f"2026.1.1. 이후 받은 고배당기업 배당({_기준})을 합산배제 신청"})
                    항목별.append({"항목": k, "금액": amt, "구분": "특례분리"})
                    if _pd and income_value("income.dividend_business_year_check", _pd):
                        지급일_주의.append(f"{k} {amt:,}원: 특례는 '2028년 12월 31일이 속하는 사업연도까지 발생하는 배당소득'(제104조의27제1항) — 지급일 {_pd}이면 발생 사업연도를 확인")
                else:
                    if _r.get("특례대상"):
                        return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                                "문제": [f"고배당기업배당 {amt:,}원({'지급일 ' + str(_pd) if _pd else str(year) + '년 귀속'}): 조세특례제한법 제104조의27제3항 합산배제 신청 여부 — separate_election(true/false) 입력 필요"],
                                "안내": "신청했으면 separate_election=true(분리 산출세액 14·20·25·30%), 신청하지 않았으면 false(일반 상장법인 배당, Gross-up 대상)."})
                    return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": [f"고배당기업배당 {amt:,}원({'지급일 ' + str(_pd) if _pd else str(year) + '년 귀속'}): {_r.get('미지원', '조세특례제한법 제104조의27 특례 미지원')}"],
                            "안내": "2025.12.31.까지 받은 배당에는 제104조의27(2025.12.23. 신설, 법률 제21223호 부칙 제23조: 2026.1.1. 이후 받는 배당부터) 특례가 없음 — 상장법인현금배당으로 입력."})
            elif k == "의제배당_잉여금자본전입":
                src, shift = it.get("source", ""), int(it.get("self_stock_shift", 0))
                _non, _tax, _gu_false = _bonus_share_sources(year)
                if src in _non:
                    add(f"{k}({src})", "제외", amt - shift, "소득세법 제17조②2호 단서, 시행령 제27조④", "과세되지 않는 자본잉여금 전입 — 의제배당 아님")
                    if shift:
                        add(f"{k}({src}) 자기주식 미배정 지분율 상승분", "배당", shift, "소득세법 제17조②5호", "자기주식 몫 미배정으로 다른 주주 지분 증가 — 의제배당, Gross-up 비대상", gu=False)
                elif src in _gu_false and src != "재평가적립금_토지1%":
                    add(f"{k}({src})", "배당", amt - shift, "소득세법 제17조②2호, 제17조③", f"{src} 자본전입 — 의제배당, Gross-up 제외(제17조③)", gu=False)
                    if shift:
                        add(f"{k}({src}) 자기주식 미배정 지분율 상승분", "배당", shift, "소득세법 제17조②5호", "자기주식 몫 미배정으로 다른 주주 지분 증가 — 의제배당, Gross-up 비대상", gu=False)
                elif src == "재평가적립금_토지1%":
                    add(f"{k}({src})", "배당", amt - shift, "소득세법 제17조②2호 나목, 제56조", "토지 재평가차액(재평가세 1%) 자본전입 — 의제배당, Gross-up 제외(소득세법 제17조③)", gu=False)
                    if shift:
                        add(f"{k}({src}) 자기주식 미배정 지분율 상승분", "배당", shift, "소득세법 제17조②5호", "자기주식 몫 미배정으로 다른 주주 지분 증가 — 의제배당, Gross-up 비대상", gu=False)
                else:
                    add(f"{k}({src})", "배당", amt - shift, "소득세법 제17조②2호, 제56조", f"{src} 자본전입 — 의제배당, 법인세 과세 재원이라 Gross-up 대상", gu=True)
                    if shift:
                        add(f"{k}({src}) 자기주식 미배정 지분율 상승분", "배당", shift, "소득세법 제17조②5호", "자기주식 몫 미배정으로 다른 주주 지분 증가 — 의제배당, Gross-up 비대상", gu=False)
            elif k == "출자공동사업자배당":
                wr = vocab.rule("출자공동사업자배당", year)
                wr_rate = wr.get("원천징수세율", 0.25)
                add(k, "배당", amt, "소득세법 제17조①8호, 제14조③6호 괄호, 제129조①2호가목", f"무조건 종합과세 — 2천만원 이하라도 합산액에 포함, 원천징수 {wr_rate * 100:.0f}%(제129조①2호가목), Gross-up 비대상", gu=False)
            elif k == "외국법인배당":
                add(k, "배당", amt, "소득세법 제17조①6호, 제14조③6호", "외국법인 배당 — 조건부 종합과세, Gross-up 비대상(법인세 과세 재원 아님)")
            elif k == "환매조건부매매차익":
                add(k, "이자", amt, "소득세법 제16조①8호", "환매조건부매매(RP) 차익 — 이자소득, 조건부 종합과세")
            elif k == "법원보증금이자":
                원천율 = vocab.rule("법원보증금이자", year).get("원천징수세율", 0.14)
                원천징수세액 = _trunc_won(amt, 원천율)
                add(k, "제외", amt, "소득세법 제129조②1호, 제14조③3호", f"민사집행법상 법원 보증금·경락대금 이자 — 원천징수 {원천율 * 100:.0f}%(제129조②1호) {원천징수세액:,}원으로 분리과세, 금융소득 합계·합산액 모두 제외")
            elif k in ("비실명이자", "비실명배당"):
                # 원천징수세율은 지급분 기준(법률 제15225호·제16104호 적용례, 제19196호 경과조치 '시행 전에 지급한 … 실지명의가 확인되지 아니한 소득' 종전) — paid_date 있으면 그 날짜
                _규칙 = _규칙_지급일(k)
                if not _pd and income_value("income.anonymous_rate_note", year):
                    지급일_주의.append(f"{k}: 원천징수세율이 {year + 1}.1.1. 이후 지급분부터 바뀜 — {year}년 귀속이지만 {year + 1}년에 지급했다면 paid_date를 넣어 다시 계산")
                _실명법 = bool(it.get("real_name_act"))
                원천율 = _규칙.get("원천징수세율_금융실명법", 0.9) if _실명법 else _규칙.get("원천징수세율", 0.45)
                원천징수세액 = amt * round(원천율 * 100) // 100
                add(k, "제외", amt, "소득세법 제129조②2호, 제14조③3호",
                    f"실지명의가 확인되지 않는 {'이자' if k == '비실명이자' else '배당'}소득 — 원천징수 {원천율 * 100:.0f}%(제129조②2호"
                    + (" 단서·금융실명법 제5조" if _실명법 else "") + f") {원천징수세액:,}원으로 분리과세, 금융소득 합계·합산액 모두 제외")
            elif k == "직장공제회초과반환금":
                add(k, "제외", amt, "소득세법 제16조①10호, 제14조③3호, 제129조①1호다목, 제63조①", _직장공제회_원천(amt, it.get("contribution_years"), year))
            elif k == "손해배상법정이자":
                add(k, "제외", amt, "소득세법 제21조①10호, 제16조", "이자소득 아님 — 기타소득(소득세법 제21조①10호)")
            elif k == "공익신탁이익":
                add(k, "제외", amt, "소득세법 제12조1호", "비과세 — 공익신탁의 이익(소득세법 제12조1호)")
            elif k == "통합발행채권할인액":
                add(k, "제외", amt, "소득세법 시행령 제22조의2②, 제16조①1호·2호", "공개시장 통합발행 채권의 매각가액−액면가액 차액 — 이자·할인액에 포함되지 않음, 금융소득 합계 제외")
            else:
                판단.append({"항목": k, "결론": "확인 필요", "금액": amt, "근거": "", "이유": "지원하지 않는 항목 — 직접 판단 필요"})

        # 출자공동사업자배당은 2천만원 판정 합계에서 제외하되 합산액에는 항상 포함
        partner_div = next((h["금액"] for h in 판단 if h["항목"] == "출자공동사업자배당"), 0)
        cond_total = inc + div_n + div_g - partner_div   # 출자공동사업자배당 제외한 조건부 합계
        threshold = 20_000_000
        if cond_total <= threshold:
            gu_base = 0
            grossup = 0
            합산 = partner_div + 미원천
            분리과세 = True
        else:
            filled = min(threshold, inc + (div_n - partner_div))   # 이자 → 비대상 배당(비출자공동) 순으로 2천만 원 채움
            gu_base = div_g - max(0, threshold - filled)
            gu_base = max(0, min(div_g, gu_base))
            if len(gu_by_rate) <= 1:
                rate = next(iter(gu_by_rate), rate)
                grossup = _trunc_won(gu_base, rate)
            else:   # 지급일에 따라 가산율이 섞이면 Gross-up 기준액을 대상 배당 금액 비율로 나눠 각각 적용(어느 배당이 2천만원 초과분인지 법령에 순서 규정 없음)
                grossup = sum(_trunc_won(gu_base * amt_r / div_g, r) for r, amt_r in sorted(gu_by_rate.items()))
                지급일_주의.append("지급일에 따라 가산율이 다른 Gross-up 대상 배당이 섞임 — 기준액을 금액 비율로 나눠 " + ", ".join(f"{r:.0%} {a:,}원" for r, a in sorted(gu_by_rate.items())) + "에 각각 적용(초과분 귀속 순서는 법령에 없음)")
            합산 = cond_total + grossup + partner_div
            분리과세 = False
        # ── 조특법 제104조의27 특례배당소득 분리 산출세액(제2항 세율표) ──────────────
        특례_결과: dict[str, Any] = {}
        if 특례배당:
            특례세액 = _high_dividend_tax(특례배당)
            # 기준금액(2천만원) 판정에 특례배당소득을 넣는지: 소득세법 제14조제3항제6호는 "제3호부터 제5호까지의 규정 외의" 이자·배당의 합계로
            # 판정하고 제5호는 "「조세특례제한법」에 따라 분리과세되는 소득". 제104조의27제1항은 "종합소득과세표준에 합산하지 아니한다"고만 해
            # 제5호에 드는지 문언으로 정해지지 않음(소득세법 시행령 제116조의2제2호의 제104조의27 언급은 2015.2.3. 개정 문언). 기본 결과는 넣지 않은 것,
            # 넣는 경우를 함께 보여준다(근거 없음 — 국세법령정보시스템 검색 2026-11-15, 서면질의 필요).
            _alt_total = cond_total + 특례배당
            if _alt_total <= threshold:
                _alt = {"분리과세": True, "Gross-up": 0, "합산액": partner_div + 미원천}
            else:
                _filled = min(threshold, inc + (div_n - partner_div) + 특례배당)   # 영 제116조의2: 이자 → 비대상 배당 → 제104조의27 배당 → Gross-up 대상
                _gb = max(0, min(div_g, div_g - max(0, threshold - _filled)))
                _gu = _trunc_won(_gb, rate) if len(gu_by_rate) <= 1 else sum(_trunc_won(_gb * a / div_g, r) for r, a in sorted(gu_by_rate.items()))
                _alt = {"분리과세": False, "Gross-up": _gu, "합산액": cond_total + _gu + partner_div}
            특례_결과 = {"특례배당소득": 특례배당, "특례배당_산출세액": 특례세액}
            판단.append({"항목": "특례배당소득 산출세액", "결론": f"{특례배당:,}원 → {특례세액:,}원(지방소득세 별도)", "금액": 특례세액,
                       "근거": "조세특례제한법 제104조의27제2항", "이유": _high_dividend_formula(특례배당)})
            지급일_주의.append("특례배당소득 산출세액은 종합소득 산출세액과 따로 — 종합소득 결정세액에 더해 납부. 고배당기업 요건(제104조의27제1항 각 호)·합산배제 신청(조특령 제104조의24)은 충족한 것으로 보고 계산")
            if _alt["합산액"] != 합산 or _alt["분리과세"] != (cond_total <= threshold):
                지급일_주의.append(f"근거 없음 — 특례배당소득을 금융소득 종합과세 기준금액(2천만원) 판정에 넣는지 원문으로 정해지지 않음(소득세법 제14조제3항제5호·제6호, 조특법 제104조의27제1항. "
                               f"국세법령정보시스템 검색 '고배당기업 배당소득 분리과세 금융소득 종합과세 기준금액 2천만원'·'조세특례제한법 제104조의27 종합과세기준금액' 2026-11-15 — 2026년 시행 규정을 다룬 문서 없음), 서면질의 필요. "
                               f"이 결과는 넣지 않은 경우. 넣으면(영 제116조의2 순서: 이자 → 비대상 배당 → 특례배당 → Gross-up 대상) "
                               f"{'분리과세' if _alt['분리과세'] else '종합과세'}, 합산액 {_alt['합산액']:,}원, Gross-up {_alt['Gross-up']:,}원")
                특례_결과["기준금액_포함시"] = _alt
            else:
                지급일_주의.append("근거 없음 — 특례배당소득을 기준금액(2천만원) 판정에 넣는지 원문으로 정해지지 않음(소득세법 제14조제3항제5호·제6호, 국세법령정보시스템 검색 2026-11-15 해당 문서 없음), 서면질의 필요. 이 입력에서는 넣든 빼든 합산액·Gross-up이 같음")

        # ── 계산식 단계 (SPEC_export_workbook_f) ──────────────────────────────
        결과_배당소득금액 = (div_n + div_g + grossup) if not 분리과세 else partner_div + (미원천 - 미원천_이자)
        결과_합산액 = 합산
        결과_Grossup = grossup

        계산식_입력 = [
            {"이름": "종합과세기준금액", "값": 20000000, "설명": "금융소득 종합과세 기준액 = 2,000만 원 (소득세법 제14조③6호)"},
            {"이름": "가산율", "값": rate, "설명": f"Gross-up 가산율 = {rate} (지급일 기준 — paid_date가 없으면 {year}년 안 지급으로 봄, 소득세법 제17조③ 개정 부칙)"},
            {"이름": "이자소득금액", "값": inc, "설명": f"이자소득 총수입금액(2천만원 판정용) = {inc:,}원"
             + (" — 분리과세면 결과의 이자소득금액에는 합산하지 않음" if 분리과세 and inc else "")},
            {"이름": "배당비대상소득", "값": div_n, "설명": f"배당소득 중 Gross-up 비대상 = {div_n:,}원" + (f" ({', '.join(dict.fromkeys(h['항목'] for h in 항목별 if h['구분'] in ('GU비대상', '출자공동')))})" if div_n else "")},
            {"이름": "배당대상소득", "값": div_g, "설명": f"배당소득 중 Gross-up 대상 = {div_g:,}원 (상장법인·비상장법인 배당, 의제배당 등)"},
            {"이름": "출자공동사업자배당", "값": partner_div, "설명": f"출자공동사업자배당(always 합산 포함, 2천만원 판정 제외) = {partner_div:,}원"},
            {"이름": "제외합계", "값": exc, "설명": f"분리과세·제외 금융소득 합계 = {exc:,}원"
             + (f" ({', '.join(dict.fromkeys(h['항목'] for h in 항목별 if h['구분'] == '제외'))})" if exc else "")},
        ]

        # 판정합계 = 이자 + 배당비대상 + 배당대상 − 출자공동사업자배당 (출자공동사업자배당은 2천만원 판정에서 제외)
        판정합계_식 = f"이자소득금액+배당비대상소득+배당대상소득-출자공동사업자배당"
        # Gross-up 기준액: 2천만원을 이자→배당비대상(출자공동 제외)→배당대상 순으로 채운 뒤 남은 배당대상 × 가산율
        grossup_기준액_식 = f"MAX(0,MIN(배당대상소득,배당대상소득-MAX(0,종합과세기준금액-MIN(종합과세기준금액,이자소득금액+배당비대상소득-출자공동사업자배당))))"
        grossup_식 = f"ROUNDDOWN({grossup_기준액_식}*가산율,0)"
        # 배당소득금액: 판정합계(이자+배당비대상+배당대상−출자공동) > 기준금액이면 종합과세
        #   → 배당비대상+배당대상+grossup, 아니면 분리과세 → max(0, 출자공동사업자배당)
        배당소득금액_식 = f"IF({판정합계_식}>종합과세기준금액,배당비대상소득+배당대상소득+{grossup_식},MAX(0,출자공동사업자배당))"
        # 합산액: 판정합계 > 기준금액이면 판정합계+grossup+출자공동사업자배당, 아니면 MAX(0, 출자공동사업자배당)
        합산액_식 = f"IF({판정합계_식}>종합과세기준금액,{판정합계_식}+{grossup_식}+출자공동사업자배당,MAX(0,출자공동사업자배당))"

        if 분리과세:
            # 분리과세면 판정합계는 합산하지 않는다 — 설명 산식도 실제로 더한 값만(예전: '3,000,000 + 0 + 0 = 0원')
            _분리_머리 = f"분리과세 — 판정합계 {cond_total:,}원 ≤ 기준 {threshold:,}원이라 이자·배당은 원천징수로 끝나고 합산하지 않음."
            _미원천_배당 = 미원천 - 미원천_이자
            배당소득금액_설명 = (f"{_분리_머리} 배당소득금액 = 출자공동사업자배당 {partner_div:,}"
                           + (f" + 원천징수되지 않은 배당 {_미원천_배당:,}" if _미원천_배당 else "") + f" = {결과_배당소득금액:,}원")
            합산액_설명 = (f"{_분리_머리} 합산액 = 출자공동사업자배당 {partner_div:,}"
                        + (f" + 원천징수되지 않은 금융소득 {미원천:,}" if 미원천 else "") + f" = {결과_합산액:,}원")
        else:
            배당소득금액_설명 = f"배당비대상 + 배당대상 + Gross-up = {div_n:,} + {div_g:,} + {grossup:,} = {결과_배당소득금액:,}원"
            합산액_설명 = f"판정합계 + Gross-up + 출자공동사업자배당 = {cond_total:,} + {grossup:,} + {partner_div:,} = {결과_합산액:,}원"
        판단.append({"항목": "종합과세 판정",
                   "결론": (f"분리과세 — 판정합계 {cond_total:,}원 ≤ {threshold:,}원, 합산액 {결과_합산액:,}원" if 분리과세
                          else f"종합과세 — 판정합계 {cond_total:,}원 > {threshold:,}원, 합산액 {결과_합산액:,}원(Gross-up {grossup:,}원 포함)"),
                   "금액": 결과_합산액, "근거": "소득세법 제14조③6호"})

        계산식 = [
            {"이름": "배당소득금액",
             "식": 배당소득금액_식,
             "값": 결과_배당소득금액,
             "설명": 배당소득금액_설명},
            {"이름": "합산액",
             "식": 합산액_식,
             "값": 결과_합산액,
             "설명": 합산액_설명},
            {"이름": "GrossUp",
             "식": grossup_식,
             "값": 결과_Grossup,
             "설명": f"Gross-up = MAX(0, MIN(배당대상소득, 배당대상소득 − MAX(0, 종합과세기준금액 − MIN(종합과세기준금액, 이자소득금액 + 배당비대상소득 − 출자공동사업자배당)))) × 가산율 = {grossup:,}원"},
        ]

        return _ok({"이자소득금액": inc if not 분리과세 else 미원천_이자,
                    "배당소득금액": (div_n + div_g + grossup) if not 분리과세 else partner_div + (미원천 - 미원천_이자),
                    "합산액": 합산, "분리과세": 분리과세, "Gross-up": grossup, **특례_결과},
                   "소득세법 제14조·제16조·제17조·제56조" + (", 조세특례제한법 제104조의27" if 특례배당 else ""),
                   계산={"이자": inc, "배당(Gross-up 비대상)": div_n, "배당(Gross-up 대상)": div_g,
                         "금융소득 합계(조건부)": cond_total, "출자공동사업자배당(always 포함)": partner_div,
                         "원천징수되지 않은 금융소득(2천만원 이하여도 종합과세)": 미원천,
                         "제외 합계": exc, "Gross-up 기준액": gu_base, "가산율": rate,
                         "가산율별 Gross-up 대상": {f"{r:.0%}": a for r, a in sorted(gu_by_rate.items())},
                         "항목별": 항목별},
                   판단=판단,
                   산식="판정합계(이자+배당비대상+배당대상−출자공동사업자배당) ≤ 2천만 원이면 분리과세(배당소득금액=출자공동사업자배당, 합산액=출자공동사업자배당). 초과 시 이자 → 배당비대상(출자공동 제외) → 배당대상 순으로 2천만 원을 채우고, 2천만 원을 넘는 배당대상 × 가산율 = Gross-up. 출자공동사업자배당은 항상 합산액에 포함되고 2천만원 판정 합계에서는 제외.",
                   계산식_입력=계산식_입력,
                   계산식=계산식, **({"입력 해석": _해석} if _해석 else {}),
                   **({"주의": 지급일_주의} if 지급일_주의 else {}),
                   **({"가산율_안내": "Gross-up 가산율은 지급일 기준(2023.12.31.까지 지급 11%, 2024.1.1.~2026.12.31. 지급 10%, 2027.1.1. 이후 지급 11%) — "
                       "귀속연도와 다른 해에 지급받은 배당(예: 잉여금처분결의는 12월, 지급은 다음 해 1월)은 항목에 paid_date를 넣으면 그 날짜로 계산"}
                      if (income_value("income.gross_up_note", year) and div_g and not 지급일_주의) else {}),
                   **({"대조": _fin_2027()} if year == _V27.YEAR_2027_START.year else {}))

    @mcp.tool(annotations=CALC)
    @_guard
    def dividend_tax_credit(year: YEAR_TO_2027,
                            items: Annotated[list | None, Field(description="금융소득 항목 — financial_income_aggregate의 items와 같은 형식 [{kind, amount, withheld?, ...}]. 비영업대금이익·소비대차전환이자는 온라인투자연계금융업자 경유면 p2p=true. items를 주면 아래 숫자 입력(grossup·financial_14·financial_25·partner_dividend)은 비움")] = None,
                            other_base: Annotated[int | None, Field(description="이자소득등(금융소득, Gross-up 포함)을 뺀 나머지 종합소득 과세표준(원) — 출자공동사업자배당은 여기에 포함. taxable_base와 둘 중 하나만", ge=0)] = None,
                            taxable_base: Annotated[int | None, Field(description="종합소득 과세표준 전체(원, 금융소득·Gross-up 포함). other_base 대신 줄 때만", ge=0)] = None,
                            grossup: Annotated[int | None, Field(description="숫자 입력: Gross-up 금액(원, financial_income_aggregate 결과 'Gross-up')", ge=0)] = None,
                            financial_14: Annotated[int | None, Field(description="숫자 입력: 종합과세되는 이자소득등 중 14% 적용분(원, Gross-up 제외, 출자공동사업자배당 제외)", ge=0)] = None,
                            financial_25: Annotated[int | None, Field(description="숫자 입력: 종합과세되는 이자소득등 중 25% 적용분(원, 비영업대금의 이익)", ge=0)] = None,
                            partner_dividend: Annotated[int | None, Field(description="숫자 입력: 출자공동사업자 배당소득금액(원, other_base 안에 들어 있는 금액)", ge=0)] = None) -> dict:
        """Dividend tax credit and comparative tax under financial income global taxation (배당세액공제).
    배당세액공제와 금융소득 종합과세 비교산출세액(소득세법 제56조·제62조·제15조2호).
언제: 금융소득이 2천만원을 넘어 종합과세될 때 일반산출세액(제62조1호)·비교산출세액(제62조2호)·종합소득 산출세액·배당세액공제액(Gross-up과 한도 중 적은 금액)을 구할 때.
입력: 귀속연도(2016~2027) → year, 금융소득 항목(financial_income_aggregate 형식) → items 또는 그 결과 숫자(grossup, financial_14, financial_25, partner_dividend), 금융소득을 뺀 종합소득 과세표준 → other_base(또는 과세표준 전체 → taxable_base).
결과: 일반산출세액(1호: (이자소득등 − 2천만 + 다른 과세표준) × 기본세율 + 2천만 × 14%), 비교산출세액(2호: 이자소득등(Gross-up 제외) × 원천징수세율 + 다른 과세표준 × 기본세율, 출자공동사업자배당 비교세액 포함), 종합소득 산출세액(큰 금액), 배당세액공제 한도(산출세액 − 비교산출세액), 배당세액공제액 = min(Gross-up, 한도), 공제 후 세액.
연도: 2016~2027(2027 귀속은 세율표·제56조·제62조가 2026과 같아 2026 세율표로 계산하고 대조 기록을 붙임). Gross-up 가산율은 지급일 기준 — 2023.12.31.까지 지급 11%, 2024.1.1.~2026.12.31. 지급 10%(법률 제19933호 부칙), 2027.1.1. 이후 지급 11%. 항목에 paid_date를 주면 그 날짜로, 없으면 귀속연도 안 지급으로 봄. 원천징수되지 않은 비영업대금 이익은 2016년 14%, 2017년부터 25%(제62조2호 가목, 법률 제14389호 부칙 제2조제1항).
지원하지 않음(입력 확인 필요로 멈춤): 종합소득공제가 금융소득 외 소득보다 커서 다른 과세표준이 음수(또는 출자공동사업자배당보다 작음)인 경우, 조세특례제한법 제104조의27 배당(2016~2018 옛 특례). 2026.1.1. 이후 고배당기업 배당 특례(separate_election=true)는 종합과세에서 빠지고 그 분리 산출세액은 financial_income_aggregate 결과 '특례배당_산출세액'으로 따로 — 이 도구 산출세액에는 넣지 않음, 외국납부세액공제 등 다른 세액공제·감면(제15조2호 — 이 도구 결과 뒤에 적용), 비거주자."""
        return _dividend_tax_credit_impl(year, items, other_base, taxable_base, grossup, financial_14, financial_25, partner_dividend)

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[_V27.same("소득세법", "제12조제5호라목·제37조제1항·제84조·제127조·제129조제1항제6호(기타소득 비과세·필요경비·과세최저한·원천징수)"),
                         "소득세법 제37조제2항제2호(필요경비 의제 대상 문구 정비 — 계산 방법은 대통령령)·제14조제3항제8호가목·제21조제1항제22호의3(퇴직 임원등 할인 구매 이익 신설, 법률 제22151호 부칙 제3조: 2027.1.1. 이후 제공받거나 구입하는 분부터) — 이 도구가 받는 종류의 계산은 같음. 제22호의3 소득은 계산하지 않음(대조일 " + _V27.VERIFIED_ON_TEXT + ")",
                         "소득세법 시행령 제18조제2항·제21조·제87조"" — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + ")"])
    def other_income_aggregate(year: YEAR_TO_2027,
                               items: Annotated[list, Field(description="기타소득 항목 [{kind, amount, ...}] — kind: 산업재산권대여·공익사업지상권대여·서화골동품양도·일시적인적용역·뇌물·위약금·배상금·주택입주지체상금·연금외수령·직무발명보상금_퇴직후·승마투표권환급금·슬롯머신당첨금")]) -> dict:
        """Resident other income: taxable classification, necessary expenses, withholding and aggregation (기타소득).
    거주자의 기타소득 항목을 원래 사실관계로 받아 (1) 항목별 과세 구분(종합/분리/비과세/제외) (2) 비과세·필요경비 (3) 소득금액·원천징수세액 (4) 종합소득 합산액과 기납부세액까지 계산한다(소득세법 제21조·제12조·제14조제3항·제37조·제84조·제127조·제129조, 시행령 제18조제2항·제21조·제87조).
    언제: 종합소득세 신고에서 기타소득의 과세 구분·필요경비·원천징수세액·종합소득 합산액을 계산할 때.
    입력: 귀속연도(2016~2027) → year, 기타소득 항목 목록 [{kind, amount, ...}] → items. 2027년부터 생긴 퇴직 임원등 할인 구매 이익(제21조제1항제22호의3)은 받지 않음.
      kind 허용값(어휘 기반, 별칭 포함):
        · 산업재산권대여 — 광업권·어업권·산업재산권·산업정보 등을 양도·대여하고 받는 금품
        · 공익사업지상권대여 — 공익사업 관련 지역권·지상권 설정·대여 대가(필요경비율은 산업재산권대여와 같음, 공익사업과 무관한 지상권 대여는 사업소득)
        · 서화골동품양도 — 개당·점당 6천만원 이상 서화·골동품 양도(필요경비: 2020 과세기간부터 1억 이하 90%·초과분 80%, 2019년까지 80%, held_years≥10이면 90% — 2020.2.11. 개정 부칙 제36조, business_setup=true(2021~ 사업장 갖춤)면 사업소득이라 제외, museum=true 박물관·미술관 양도 비과세, living_domestic_artist=true 생존 국내 작가 작품 과세 제외, 무조건 분리과세 20%)
        · 일시적인적용역 — 고용관계 없이 일시적으로 제공한 강연·방송 해설·자문 등 인적용역의 대가
          (산업재산권대여·공익사업지상권대여·일시적인적용역 필요경비율: ~2017 80%, 2018은 receipt_date(받은 날) 필수 — 2018.3.31.까지 80%·2018.4.1.부터 70%, 2019~ 60%, 시행령 제87조)
        · 뇌물 — 뇌물로 받은 금품(몰수·추징 확정액은 forfeited로 입력, 기본 0)
        · 위약금·배상금 — 계약의 위약·해약으로 받는 위약금·배상금(계약금 대체분은 deposit_substituted로 입력, 기본 0, 주택입주 지체상금 제외. 계약금 대체분은 원천징수되지 않아 2019년 이전에는 선택적 분리과세 대상 아님 — 제14조제3항제8호가목 2020.1.1. 개정)
        · 주택입주지체상금 — 주택 입주 지연으로 받는 지체상금
        · 연금외수령 — 연금계좌의 세액공제분·운용수익을 연금 외의 방식으로 수령한 금액(무조건 분리과세)
        · 직무발명보상금_퇴직후 — 퇴직 후 사용자등으로부터 받는 직무발명보상금(제21조제1항제22호의2, 같은 해 재직 중 받은 비과세액은 employment_exempt_used로 필수 입력, 비과세 연 한도 2017~2018 300만·2019~2023 500만·2024~ 700만(시행령 제18조제2항), 2024.1.1. 이후 지급분은 사용자등과 특수관계면 related_party=true — 비과세 없음(제12조5호라목 단서), paid_date(지급일) 선택, 2016은 22호의2가 없어 계산하지 않음, 선택적 분리과세는 2020~)
        · 배임수재 — 배임수재로 받은 금품(무조건 종합과세, 원천징수 제외, 소득세법 제21조제1항제24호)
        · 알선수재 — 알선수재로 받은 금품(무조건 종합과세, 원천징수 제외, 소득세법 제21조제1항제24호)
        · 복권당첨금 — 복권 당첨금(제21조제1항제2호, 제14조제3항제8호라목 무조건 분리과세, 필요경비는 actual_cost(구입비)만, 원천징수 20%·소득금액 3억원 초과분 30%(제129조제1항제6호가목). 과세최저한: year≥2023은 당첨금(분할 지급이면 합계) 건별 200만원 이하(제84조2호), 그 전은 소득금액 건별 5만원 이하)
        · 승마투표권환급금 — 승마·경륜·경정·소싸움·체육진흥투표권 환급금(제21조제1항제4호, 제14조제3항제8호마목 무조건 분리과세, 원천징수 20%·소득금액 3억원 초과분 30%). unit_bet=적중된 투표권의 단위투표금액(필요경비, 제37조제1항제1호, 기본 0), per_bet_refund=적중한 개별투표당 환급금(기본 amount), ticket_total=건별 권면 표시 금액 합계. 과세최저한(제84조1호): ticket_total≤10만원이고 (개별투표당 환급금≤10만원 또는 (≤unit_bet×100이면서 ≤200만원)) — 가·나목에 해당하면 ticket_total 필수
        · 슬롯머신당첨금 — 슬롯머신·투전기 등 당첨금품(제21조제1항제14호, 제14조제3항제8호마목 무조건 분리과세, 원천징수 20%·소득금액 3억원 초과분 30%). stake=당첨 당시 투입한 금액(필요경비, 제37조제1항제2호, 기본 0). 당첨금 건별 200만원 이하 과세최저한(제84조2호)
    결과: 판단(항목별 과세 구분·근거)·결과(종합소득 합산액·기납부세액·분리과세·비과세·선택적 분리과세 가능)·계산(항목별 소득금액·원천징수세액)."""
        return _other_income_aggregate_impl(year, items)

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[_V27.same("소득세법", "제21조제1항제26호·제37조·제145조의3"),
                         "소득세법 제12조제5호아목4) — 6세 이하 자녀에 위탁아동(제50조제1항제3호마목)을 포함(법률 제22151호 부칙 제2조제2항: 2027.1.1. 이후 지급받는 분부터). childcare_children에 위탁아동을 포함해 넣음(대조일 " + _V27.VERIFIED_ON_TEXT + ")",
                         "소득세법 시행령 제19조·제87조제3호·제202조"" — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + ")"])
    def religious_income(year: YEAR_TO_2027,
                         amount: Annotated[int, Field(strict=True, description="해당 과세기간에 종교단체로부터 받은 금액 총액(원, 아래 비과세 지급액 포함)", ge=0)],
                         scholarship: Annotated[int, Field(strict=True, description="학자금(원) — 종교 활동 관련 교육·훈련을 위한 학교·평생교육시설 입학금·수업료 등(시행령 제19조제1항), 전액 비과세", ge=0)] = 0,
                         meals_in_kind: Annotated[int, Field(strict=True, description="종교단체가 현물로 제공한 식사·음식물(원), 전액 비과세(시행령 제19조제2항제1호)", ge=0)] = 0,
                         meal_allowance: Annotated[int, Field(strict=True, description="식사대(원)", ge=0)] = 0,
                         meal_months: Annotated[int | None, Field(description="식사대를 받은 개월 수(1~12)", ge=1, le=12)] = None,
                         meal_provided: Annotated[bool | None, Field(description="식사(현물)를 제공받았는지 — true면 식사대는 과세(시행령 제19조제2항제2호)")] = None,
                         vehicle_allowance: Annotated[int, Field(strict=True, description="자가운전보조금(원) — 실제 여비 대신 종교단체 지급기준에 따라 받은 금액", ge=0)] = 0,
                         vehicle_months: Annotated[int | None, Field(description="자가운전보조금을 받은 개월 수(1~12)", ge=1, le=12)] = None,
                         vehicle: Annotated[Literal["본인소유", "본인명의임차", "기타"] | None, Field(description="차량: 본인소유|본인명의임차(2025~ 비과세)|기타")] = None,
                         expense_reimbursement: Annotated[int, Field(strict=True, description="일직·숙직료, 실비 정도의 여비, 재해로 받은 지급액(원), 전액 비과세(시행령 제19조제3항제1호·제2호·제4호)", ge=0)] = 0,
                         religious_activity_fund: Annotated[int, Field(strict=True, description="종교활동비(원) — 규약·의결기구 결정 지급기준에 따라 종교 활동에 쓰도록 받은 금액·물품, 전액 비과세(시행령 제19조제3항제3호·제12조18호)", ge=0)] = 0,
                         childcare_allowance: Annotated[int, Field(strict=True, description="출산·보육 관련 지급액(원, 본인·배우자 출산 또는 6세 이하 자녀 보육)", ge=0)] = 0,
                         childcare_months: Annotated[int | None, Field(description="출산·보육 지급액을 받은 개월 수(1~12)", ge=1, le=12)] = None,
                         childcare_children: Annotated[int | None, Field(description="출산 자녀 또는 과세기간 개시일 기준 6세 이하 자녀 수(0이면 전액 과세)", ge=0)] = None,
                         housing_benefit: Annotated[int, Field(strict=True, description="사택 제공 이익(원, 시행규칙 사택 요건 충족분), 전액 비과세", ge=0)] = 0,
                         actual_expense: Annotated[int, Field(strict=True, description="실제 소요된 필요경비(원) — 표 금액보다 크면 이 금액(시행령 제87조3호 단서)", ge=0)] = 0,
                         withheld: Annotated[bool | None, Field(description="종교단체가 원천징수(간이세액표·연말정산)를 했는지 — 선택적 분리과세·신고의무 판단용, 모르면 생략")] = None,
                         route: Annotated[Literal["기타소득", "근로소득"], Field(description="기타소득(기본) | 근로소득(근로소득으로 원천징수·신고를 선택한 경우 — 이 도구는 계산하지 않고 안내)")] = "기타소득") -> dict:
        """Religious worker income as other income: exemptions, expenses, withholding (종교인소득).
    언제: 2018~2027년 목사·신부·승려 등 종교인의 사례비를 기타소득으로 계산할 때.
    입력: 비과세 항목은 지급액과 지급 개월 수, 실제 필요경비는 별도로 넣는다. 식사대(2023년), 보육(2024·2026년), 본인 명의 임차차량(2025년)부터 기준이 달라진다. 근로소득 선택·월별 간이세액 계산은 지원하지 않음."""
        return _religious_income_impl(year, amount, scholarship, meals_in_kind, meal_allowance, meal_months, meal_provided, vehicle_allowance, vehicle_months, vehicle, expense_reimbursement, religious_activity_fund, childcare_allowance, childcare_months, childcare_children, housing_benefit, actual_expense, withheld, route)
