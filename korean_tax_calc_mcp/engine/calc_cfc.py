"""특정외국법인(CFC) 유보소득 배당간주액 `cfc_deemed_dividend` (0.31.0).

뼈대 Solar Pro 4, 보완 Claude(연도별 근거·주의, 분수 연산, 도매업 단서 뒤 수동소득 판정, 중복 반환 정리).
조문은 korean-tax-mcp로 2016~2026 각 연말 시행본을 받아 대조함(2026-11-11):
- 2016~2019 사업연도: 구 국제조세조정에 관한 법률 제17조·제18조·제18조의2·제19조, 영 제29조~제36조의3
- 2020 사업연도: 법 제17조·제17조의2·제17조의3·제18조·제19조, 영 제29조·제30조·제32조~제34조의2 (2019.12.31. 개정)
- 2021 사업연도~: 법 제27조~제31조, 영 제61조~제67조 (2020.12.22. 전부개정)
전 기간 같은 값: 10퍼센트 보유, 저세율 판정은 최근 3개 사업연도 합계 비교, 2억원(월할), 50퍼센트·5퍼센트 기준, 종료일 다음 날부터 60일.
연도별로 다른 값: 저세율 기준(_기준세율), 근거 조문 번호(_근거), 수동소득 범위·배당금 제외 범위(_연도별_주의),
2억원 적용배제의 비교 소득(_2억_판정, 2026-11-14 법제처 시행본 재대조):
- 2016~2019: 구 영 제34조의2 — 제29조제1항~제3항으로 계산한 금액(해당 사업연도 법인세 차감 전 당기순이익) → 해당 사업연도 값
- 2020: 구 영 제32조① — 제29조에 따라 계산한 실제발생소득(해당 사업연도 세전이익) → 해당 사업연도 값
- 2021: 영 제64조① — 제61조(2021년 시행본: 해당 사업연도 세전이익 조정액) → 해당 사업연도 값
- 2022~: 영 제64조① — 제61조①(2022.2.15. 개정: 최근 3개 사업연도 합계의 연평균액) → 3년 연평균
  (대통령령 제32423호 부칙 제2조: 2022.1.1. 이후 개시하는 과세연도부터)
"""
from __future__ import annotations

from datetime import date, timedelta
from fractions import Fraction

from .exact import trunc_won as _trunc_won

_LISTED_INDUSTRY = ("도매업", "금융 및 보험업", "부동산업", "전문·과학·기술 서비스업", "사업시설관리·사업지원·임대서비스업")
_DIST_KEYS = ("unappropriated_retained_earnings", "dividends", "bonuses_and_outflows", "mandatory_reserves",
              "previously_taxed_undistributed", "pre_cfc_earnings_undistributed", "unrealized_stock_gains")
_허용값 = {"year": "2016~2027", "pretax_incomes": "길이 1~3 (원)", "taxes_paid": "pretax_incomes와 같은 길이 (원, 0 이상)",
          "ownership_chains": "목록의 목록 (각 값 0 초과 1 이하, 곱의 합 1 이하)", "months": "1~12",
          "distributable": {k: "원, 0 이상" for k in _DIST_KEYS}, "listed_industry": list(_LISTED_INDUSTRY),
          "비율 입력": "0 이상 1 이하", "fy_end": "YYYY-MM-DD"}


def _오류(문제: list[str]) -> dict:
    return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제, "허용값": _허용값}


def _F(x) -> Fraction:
    return x if isinstance(x, Fraction) else Fraction(str(x))


def _기준세율(year: int) -> Fraction:
    """저세율 판정 기준. 2021 사업연도까지 15퍼센트(구 법 제17조①·2021년 시행 법 제27조①),
    2022 사업연도부터 법인세법 제55조 최고세율의 70퍼센트(법 제27조①1호, 2021.12.21. 개정):
    최고세율 2022년 25%, 2023~2025년 24%, 2026년 25%."""
    if year <= 2021:
        return Fraction(15, 100)
    top = Fraction(24, 100) if 2023 <= year <= 2025 else Fraction(25, 100)
    return top * Fraction(70, 100)


# 2026.12.22. 개정(법률 제22146호, 2027.1.1. 시행) 제27조제1항제1호: 실제부담세액이 실제발생소득의 100분의 15 '미만'.
# 부칙 제2조: 이 법 시행 이후 과세표준 및 세액을 신고하는 경우부터 — 특정외국법인 사업연도가 아니라 내국인의 신고일로 가름.
_개정_시행일 = date(2027, 1, 1)
_개정_기준 = Fraction(15, 100)
_개정_근거 = "국제조세조정에 관한 법률 제27조제1항제1호(2026.12.22. 개정, 법률 제22146호) — 실제부담세액이 실제발생소득의 100분의 15 미만, 부칙 제2조(2027.1.1. 이후 과세표준 및 세액을 신고하는 경우부터)"


def _개정_적용(year: int, 기준일, 신고일):
    """2026.12.22. 개정 저세율 기준(15% 미만)을 쓰는지 — True(개정), False(종전), None(입력으로는 가를 수 없음).
    신고일을 넣으면 그 날짜로. 없으면: 배당간주 기준일(사업연도 종료일의 다음 날부터 60일이 되는 날)이 2027.1.1. 이후면
    그 날이 속하는 과세연도의 신고가 시행 뒤일 수밖에 없어 개정, 기준일이 2026년 안이면 12월 결산 법인·거주자는 2027년에 신고하지만
    과세연도가 일찍 끝나 2026년 안에 신고했을 수 있어 가를 수 없음, 2025년 이전이면 정기 신고가 시행 전이라 종전."""
    if 신고일 is not None:
        return 신고일 >= _개정_시행일
    if 기준일 is not None:
        if 기준일 >= _개정_시행일:
            return True
        return None if 기준일.year == 2026 else False
    if year >= 2027:
        return True
    return None if year >= 2025 else False


def _역년_안내(기준일, 조) -> str:
    """신고일이 없어 기준을 가르지 못할 때 — 익금 귀속 과세연도와 그 신고 연도를 내국인 과세연도 꼴별로 알린다."""
    y = 기준일.year
    return (f". 익금 귀속은 기준일 {기준일.isoformat()}이 속하는 내국인 과세연도({조['귀속']}) — 내국인 과세연도가 역년(1.1.~12.31., 거주자는 늘 역년)이면 "
            f"{y} 과세연도분이라 신고가 {y + 1}년이어서 개정 기준, 역년이 아닌 내국법인은 그 사업연도의 신고일로 가름"
            f"(예: {y}.6.30. 종료 사업연도는 신고기한이 {y}.9.30.이라 종전 기준)")


def _근거(year: int) -> str:
    if year <= 2019:
        return ("구 국제조세조정에 관한 법률(2019.12.31. 개정 전) 제17조①②③·제18조①④⑤·제18조의2·제19조①, "
                "구 시행령 제29조·제30조·제31조①·제34조의2·제35조②·제36조·제36조의2·제36조의3")
    if year == 2020:
        return ("구 국제조세조정에 관한 법률(2020.12.22. 전부개정 전) 제17조①②·제17조의2·제17조의3①②·제18조①②·제19조, "
                "구 시행령 제29조·제30조·제32조①·제33조·제34조①·제34조의2")
    if year == 2021:
        return ("국제조세조정에 관한 법률 제27조①②·제28조·제29조①②·제30조①②·제31조, "
                "시행령 제61조·제62조·제64조①·제65조·제66조①·제67조①④ (2021년 시행본: 실제부담세액이 실제발생소득의 15퍼센트 이하)")
    return ("국제조세조정에 관한 법률 제27조①②·제28조·제29조①②·제30조①②·제31조, "
            "시행령 제61조·제62조·제64조①·제65조·제66조①·제67조①④, 법인세법 제55조")


def _조문(year: int) -> dict:
    """판정 사유에 쓰는 연도별 조문 이름."""
    if year <= 2019:
        return {"특수관계": "구 법 제17조①", "10퍼센트": "구 법 제17조②", "저세율": "구 법 제17조①, 구 영 제30조",
                "2억": "구 법 제17조③, 구 영 제34조의2", "지주": "구 법 제18조의2", "고정시설": "구 법 제18조①",
                "업종": "구 법 제18조①1호", "수동사업": "구 법 제18조①2호", "수동소득": "구 법 제18조⑤, 구 영 제36조의3",
                "유보소득": "구 영 제31조①", "보유비율": "구 영 제34조의2", "배당간주": "구 법 제17조①", "귀속": "구 법 제19조①"}
    if year == 2020:
        return {"특수관계": "구 법 제17조①", "10퍼센트": "구 법 제17조②", "저세율": "구 법 제17조①, 구 영 제30조",
                "2억": "구 법 제17조의2 1호, 구 영 제32조①", "지주": "구 법 제17조의2 3호", "고정시설": "구 법 제17조의2 2호",
                "업종": "구 법 제17조의3①1호", "수동사업": "구 법 제17조의3①2호", "수동소득": "구 법 제17조의3②, 구 영 제33조④",
                "유보소득": "구 영 제34조①", "보유비율": "구 영 제34조의2①", "배당간주": "구 법 제18조①②", "귀속": "구 법 제19조"}
    return {"특수관계": "법 제27조①2호" if year >= 2022 else "법 제27조①", "10퍼센트": "법 제27조②",
            "저세율": "법 제27조①1호" if year >= 2022 else "법 제27조①, 영 제62조",
            "2억": "법 제28조1호, 영 제64조①", "지주": "법 제28조3호", "고정시설": "법 제28조2호",
            "업종": "법 제29조①1호", "수동사업": "법 제29조①2호", "수동소득": "법 제29조②, 영 제65조④",
            "유보소득": "영 제66조①", "보유비율": "영 제67조①", "배당간주": "법 제30조①②", "귀속": "법 제31조"}


def _연도별_주의(year: int) -> list[str]:
    out = []
    if year <= 2020:
        out.append("수동소득은 주식·채권 보유, 지식재산권 제공, 선박·항공기·장비 임대, 투자신탁·기금 투자에서 생긴 소득만 넣는다. "
                   "관련 자산의 매각손익은 2021년 이후 개시 사업연도부터 수동소득에 들어간다(법 제29조②2호)")
    else:
        out.append("수동소득에는 관련 자산의 매각손익도 넣는다(법 제29조②2호). 금융 및 보험업 수행과 관련해 보유한 주식·채권의 매각손익을 빼는 개정과 해외지주회사 배제(법 제28조3호) 개정은 "
                   "2023.1.1. 이후 과세표준 및 세액을 신고하는 경우부터(법률 제19191호 부칙 제3조·제4조) — 특정외국법인 2022 사업연도분이라도 2023.1.1. 이후 신고하면 적용")
    if year == 2016:
        out.append("수동소득에서 빼는 배당금: 2016년은 다른 외국법인 주식을 10퍼센트 이상 보유한 경우 그 배당금 전부(구 영 제36조의3① 단서, 2017.2.7. 개정 전). "
                   "개정 적용 시기는 부칙 확인")
    elif year <= 2020:
        out.append("수동소득에서 빼는 배당금: 구 법 제18조① 각 호(수동적 업종) 외의 사업을 하는 외국법인 주식을 10퍼센트 이상 보유한 경우의 배당금(2017.2.7. 개정)")
    else:
        out.append("수동소득에서 빼는 배당금: 법 제29조① 각 호 외의 사업을 하는 외국법인 또는 같은 국가등 판매 요건을 갖춘 도매업 외국법인의 주식을 10퍼센트 이상 보유한 경우의 배당금(영 제65조④ 단서)")
    if year >= 2022:
        out.append("최근 3개 사업연도에는 법 제29조① 각 호의 업종·행위를 한 사업연도만 넣는다(영 제61조②, 2022.2.15. 신설). "
                   "본점·주사무소 외에 실질적 관리장소가 저세율국에 있어도 대상이다")
    if year in (2019, 2020, 2021, 2022):
        out.append("개정 조문이 어느 사업연도부터 적용되는지는 year(사업연도 개시연도) 기준으로 나눴다. 사업연도가 역년과 다르면 개정 부칙의 적용례를 확인한다")
    if year in (2021, 2022, 2025):
        out.append("저세율 기준(2022 개시 과세연도부터 법인세법 제55조 최고세율의 70%, 그 전 15%)에서 특정외국법인 사업연도가 역년과 달라 이듬해까지 걸치면 "
                   "어느 기준·어느 시점의 최고세율을 쓰는지(법률 제18588호 부칙 제4조의 '과세연도'가 누구의 것인지, 2023년·2026년 최고세율 개정) 정한 조문·해석이 없음 — "
                   "이 도구는 특정외국법인 개시연도 기준으로 판정하고, fy_end를 넣으면 종료연도 기준으로 판정이 갈리는지 함께 보여 줌")
    return out


def cfc_deemed_dividend(
    year: int,
    pretax_incomes: list,
    taxes_paid: list,
    ownership_chains: list,
    ownership_with_related_ratio: float | None = None,
    related_party: bool = True,
    months: int = 12,
    fy_end: str | None = None,
    distributable: dict | None = None,
    fixed_facility_active_business: bool = False,
    holding_company_exemption: bool = False,
    listed_industry: str | None = None,
    listed_industry_share: float | None = None,
    listed_industry_related_share: float | None = None,
    same_country_unrelated_sales_share: float | None = None,
    passive_main_business: bool = False,
    passive_income: int | None = None,
    passive_excluded_dividends: int | None = None,
    total_revenue: int | None = None,
    current_year_income: int | None = None,
    filing_date: str | None = None,
) -> dict:
    """특정외국법인 유보소득 배당간주액. 판정 순서: 특수관계 → 10퍼센트 보유 → 저세율 → 2억원 이하 배제 →
    해외지주회사 배제 → 고정 시설 실질 사업 배제와 그 예외(업종·수동적 사업·수동소득) → 유보소득 × 보유비율."""
    distributable = distributable or {}
    문제: list[str] = []
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)

    if not (isinstance(year, int) and not isinstance(year, bool) and 2016 <= year <= 2027):
        문제.append(f"year={year} — 2016~2027만 지원(연도마다 기준세율·조문이 달라 범위 밖은 계산하지 않음)")
    if not isinstance(pretax_incomes, list) or not 1 <= len(pretax_incomes) <= 3 or not all(num(v) for v in pretax_incomes):
        문제.append("pretax_incomes — 최근 3개 사업연도 이내 세전이익 1~3개(숫자)")
    if not isinstance(taxes_paid, list) or not isinstance(pretax_incomes, list) or len(taxes_paid) != len(pretax_incomes):
        문제.append("taxes_paid — pretax_incomes와 같은 길이여야 함")
    elif not all(num(v) and v >= 0 for v in taxes_paid):
        문제.append("taxes_paid — 0 이상 숫자")
    보유비율 = Fraction(0)
    if not isinstance(ownership_chains, list) or not ownership_chains or not all(isinstance(ch, list) and ch for ch in ownership_chains):
        문제.append("ownership_chains — 비어 있지 않은 목록의 목록")
    elif not all(num(v) and 0 < v <= 1 for ch in ownership_chains for v in ch):
        문제.append("ownership_chains — 각 단계 보유비율은 0 초과 1 이하")
    else:
        for ch in ownership_chains:
            p = Fraction(1)
            for v in ch:
                p *= _F(v)
            보유비율 += p
        if 보유비율 > 1:
            문제.append(f"ownership_chains — 곱의 합이 1을 넘음({보유비율})")
    if not (isinstance(months, int) and not isinstance(months, bool) and 1 <= months <= 12):
        문제.append(f"months={months} — 1~12")
    if not isinstance(distributable, dict):
        문제.append("distributable — {항목: 금액(원)} 꼴의 객체로 넣으세요")
    else:
        for k, v in distributable.items():
            if k not in _DIST_KEYS:
                문제.append(f"distributable['{k}'] — 모르는 키(쓸 수 있는 키: {', '.join(_DIST_KEYS)})")
            elif v is not None and not (num(v) and v >= 0):
                문제.append(f"distributable['{k}']={v} — 0 이상 숫자")
    if listed_industry is not None and listed_industry not in _LISTED_INDUSTRY:
        문제.append(f"listed_industry='{listed_industry}' — 허용값 밖(다음 중 하나를 글자 그대로: {' / '.join(_LISTED_INDUSTRY)})")
    for 이름, v in (("listed_industry_share", listed_industry_share), ("listed_industry_related_share", listed_industry_related_share),
                    ("same_country_unrelated_sales_share", same_country_unrelated_sales_share),
                    ("ownership_with_related_ratio", ownership_with_related_ratio)):
        if v is not None and not (num(v) and 0 <= v <= 1):
            문제.append(f"{이름}={v} — 0 이상 1 이하")
    if current_year_income is not None and not num(current_year_income):
        문제.append(f"current_year_income={current_year_income} — 숫자(원)")
    for 이름, v in (("passive_income", passive_income), ("passive_excluded_dividends", passive_excluded_dividends), ("total_revenue", total_revenue)):
        if v is not None and not (num(v) and v >= 0):
            문제.append(f"{이름}={v} — 0 이상 숫자")
    기준일 = None
    긴_사업연도 = False
    if fy_end is not None:
        try:
            _fe = date.fromisoformat(fy_end)
            기준일 = _fe + timedelta(days=60)   # 종료일의 다음 날부터 60일이 되는 날
        except (TypeError, ValueError):
            문제.append(f"fy_end='{fy_end}' — YYYY-MM-DD 형식의 실제 날짜로 넣으세요(예: 2025-12-31)")
        else:
            # 사업연도는 개시일 뒤에 끝난다 — 종료일이 개시연도(year)보다 앞이면 서로 맞지 않는 입력(0.59.1)
            if isinstance(year, int) and _fe.year < year:
                문제.append(f"fy_end='{fy_end}' — 특정외국법인 사업연도 종료일이 개시연도 year={year}보다 앞섬. "
                            f"year는 그 사업연도 개시일이 속하는 연도 — year 또는 fy_end를 확인하세요")
            elif isinstance(year, int) and _fe.year > year + 1:
                긴_사업연도 = True
    신고일 = None
    if filing_date is not None:
        try:
            신고일 = date.fromisoformat(filing_date)
        except (TypeError, ValueError):
            문제.append(f"filing_date='{filing_date}' — YYYY-MM-DD 형식의 실제 날짜로 넣으세요(예: 2027-03-31)")
        else:
            if 기준일 is not None and 신고일 < 기준일:
                문제.append(f"filing_date='{filing_date}' — 배당간주금액을 익금에 넣는 기준일({기준일.isoformat()}, 사업연도 종료일의 다음 날부터 60일이 되는 날)보다 앞섬. "
                            "그 날이 속하는 과세연도의 과세표준·세액을 신고하는 날을 넣으세요")
            elif isinstance(year, int) and 신고일.year < year:
                문제.append(f"filing_date='{filing_date}' — 특정외국법인 사업연도 개시연도 year={year}보다 앞섬. 배당간주금액은 그 사업연도가 끝난 뒤에 신고함")
    if 문제:
        return _오류(문제)

    조 = _조문(year)
    종전_기준세율 = _기준세율(min(year, 2026))      # 2027 개시 사업연도는 개정 규정만 적용되어 종전 값은 쓰이지 않음
    개정 = _개정_적용(year, 기준일, 신고일)
    소득합_판정 = sum(Fraction(max(0, int(v))) for v in pretax_incomes)
    세액합_판정 = sum(Fraction(int(v)) for v in taxes_paid)
    종전_해당 = 세액합_판정 <= 소득합_판정 * 종전_기준세율
    개정_해당 = 세액합_판정 < 소득합_판정 * _개정_기준
    if 개정 is None and 종전_해당 != 개정_해당:
        return _오류([
            f"filing_date — 저세율 판정이 신고일에 따라 갈려 계산하지 않음: 종전 기준(실제발생소득의 {float(종전_기준세율 * 100):g}% 이하)으로는 "
            f"{'특정외국법인' if 종전_해당 else '특정외국법인 아님'}, 2026.12.22. 개정 기준(100분의 15 미만)으로는 {'특정외국법인' if 개정_해당 else '특정외국법인 아님'}. "
            "개정 규정은 2027.1.1. 이후 과세표준 및 세액을 신고하는 경우부터 적용(법률 제22146호 부칙 제2조) — "
            "이 배당간주금액을 익금에 넣는 과세연도의 신고일(filing_date, YYYY-MM-DD)을 넣으세요"
            + (_역년_안내(기준일, 조) if 기준일 is not None else "")
            + ("" if fy_end is not None else ". 특정외국법인 사업연도 종료일(fy_end)을 넣으면 익금 귀속 시점이 2027년 이후인 경우 신고일 없이도 가름")])
    기준세율 = _개정_기준 if 개정 else 종전_기준세율
    if 개정:
        조 = {**조, "저세율": "법 제27조①1호(2026.12.22. 개정)"}
    만분율 = lambda f: _trunc_won(f * 10000)
    연수 = len(pretax_incomes)
    소득합 = sum(Fraction(max(0, int(v))) for v in pretax_incomes)      # 결손 사업연도는 0
    세액합 = sum(Fraction(int(v)) for v in taxes_paid)
    월할_2억_정확 = Fraction(200_000_000 * months, 12)               # 비교는 원 미만을 자르지 않은 값으로
    월할_2억 = _trunc_won(월할_2억_정확)                               # 유보소득 차감·표시용(종전과 같음)
    if year <= 2021:      # 해당 사업연도 실제발생소득(구 영 제34조의2·구 영 제32조①·2021년 시행 영 제64조①)
        당해 = current_year_income if current_year_income is not None else pretax_incomes[0]
        배제_판정소득 = Fraction(int(당해))
        배제_판정기준 = "해당 사업연도 실제발생소득"
    else:                 # 영 제64조① → 제61조①(2022.2.15. 개정) 최근 3개 사업연도 연평균액
        배제_판정소득 = 소득합 / 연수
        배제_판정기준 = f"최근 {연수}개 사업연도 실제발생소득 연평균"

    결과 = {
        "특정외국법인_해당": False, "배당간주_적용": False, "적용방식": "없음", "적용제외_사유": None,
        "실제발생소득_연평균": _trunc_won(소득합 / 연수), "실제부담세액_연평균": _trunc_won(세액합 / 연수),
        "기준세율_만분율": 만분율(기준세율), "실제부담세율_만분율": 만분율(세액합 / 소득합) if 소득합 > 0 else None,
        "주식보유비율_만분율": 만분율(보유비율), "배당가능_유보소득": 0, "배당간주금액": 0,
        "익금귀속_기준일": 기준일.isoformat() if 기준일 else None, "익금귀속_과세연도": 기준일.year if 기준일 else None,
        "적용배제_판정소득": _trunc_won(배제_판정소득) if 배제_판정소득 >= 0 else int(배제_판정소득), "적용배제_판정기준": 배제_판정기준,
    }
    주의 = [
        "금액은 호출자가 원화로 환산해 넣는다. 배당간주금액은 사업연도 종료일의 다음 날부터 60일이 되는 날의 기준환율·재정환율로 환산(영 제67조③)",
        "실제 배당 때 익금불산입·배당소득 제외(법 제32조), 실제 배당 시 외국납부세액은 경정청구로 공제(법 제33조)",
        "특정외국법인 재무제표·유보소득 계산 명세서 등 제출(법 제34조, 영 제70조)",
        *_연도별_주의(year),
    ]
    if year <= 2019:      # 2016.1.1.·2019.1.1. 시행본 대조(2026-11-14). 자료 제출 조문(구 법 제20조의2·구 영 제37조)은 2026-11-15 대조
        주의[:3] = ["금액은 호출자가 원화로 환산해 넣는다. 배당간주금액은 사업연도 종료일의 다음 날부터 60일이 되는 날의 기준환율·재정환율로 환산",
                   "실제 배당 때는 이미 배당간주로 과세된 금액을 법인세법 제18조제2호의 이월익금으로 봄(구 법 제20조①, 구 영 제36조의6 — 발생 순서대로), "
                   "주식 양도 때는 양도차익 한도로 같음(구 법 제20조②). 실제 배당 시 외국납부세액은 익금산입 과세연도의 외국납부세액으로 보아 경정청구(구 법 제19조②④) — cfc_actual_dividend·cfc_share_disposal",
                   "특정외국법인 재무제표·법인세 신고서·유보소득 계산 명세서 등을 신고기한까지 제출(구 법 제20조의2, 구 영 제37조 — 2016.1.1.~2020.6.9. 법률·2016.2.5.~2020.8.12. 시행령 시행본 대조)"]
    elif year == 2020:    # 2020.1.1. 시행본 대조
        주의[:3] = ["금액은 호출자가 원화로 환산해 넣는다. 배당간주금액은 사업연도 종료일의 다음 날부터 60일이 되는 날의 기준환율·재정환율로 환산",
                   "실제 배당 때 익금에 산입하지 아니하는 소득으로 봄(구 법 제19조의2①, 구 영 제35조 — 발생 순서대로), 주식 양도 때는 양도차익 한도(구 법 제19조의2②). "
                   "실제 배당 시 외국납부세액은 경정청구로 공제(구 법 제20조) — cfc_actual_dividend·cfc_share_disposal",
                   "특정외국법인 재무제표·법인세 신고서·유보소득 계산 명세서 등을 신고기한까지 제출(구 법 제20조의2, 구 영 제37조 — 2016.1.1.~2020.6.9. 법률·2016.2.5.~2020.8.12. 시행령 시행본 대조)"]
    else:
        주의[1] = 주의[1].rstrip(")") + ") — cfc_actual_dividend·cfc_share_disposal로 계산"
    if year <= 2021 and current_year_income is None:
        주의.append("2억원 적용배제는 해당 사업연도 실제발생소득으로 판정(2021 사업연도까지 — 구 영 제34조의2·구 영 제32조①·영 제64조①이 가리키는 실제발생소득이 "
                   "해당 사업연도 세전이익) — current_year_income을 넣지 않아 pretax_incomes의 첫 값을 해당 사업연도로 봄")
    elif year >= 2022 and current_year_income is not None:
        주의.append("2022 개시 사업연도부터 2억원 적용배제는 영 제61조①의 실제발생소득(최근 3개 사업연도 연평균액)으로 판정(영 제64조①) — "
                   "current_year_income은 이 판정에 쓰지 않음")
    if year in (2021, 2022):
        주의.append("2억원 적용배제 비교 소득이 2022.1.1. 이후 개시하는 과세연도부터 해당 사업연도 값에서 3년 연평균으로 바뀜(대통령령 제32423호 부칙 제2조) — "
                   "'과세연도'를 특정외국법인 사업연도 개시일 기준으로 보아 year로 나눔")
    if holding_company_exemption or fixed_facility_active_business:
        주의.append("해외지주회사·고정 시설 실질 사업 요건 충족 여부는 호출자 판정")
    if 개정:
        결과["저세율_개정기준_적용"] = True
        주의.append(f"저세율 기준: {_개정_근거}. "
                   + ("신고일(filing_date) 기준으로 적용" if 신고일 is not None else
                      "배당간주금액을 익금에 넣는 기준일이 2027.1.1. 이후라 신고가 시행 뒤" if 기준일 is not None else
                      "2027 개시 사업연도분은 신고가 시행 뒤")
                   + (f" — 종전 기준(최고세율의 70% = {float(종전_기준세율 * 100):g}% 이하)은 쓰지 않음" if 2022 <= year <= 2026 else ""))
        if 신고일 is not None and (기준일.year if 기준일 is not None else year + 1) <= 2025:
            주의.append("익금 귀속 과세연도의 정기 신고기한이 2027.1.1. 전에 지난 뒤 기한 후 신고·수정신고를 하는 경우에도 부칙 제2조의 '신고하는 경우'에 드는지는 "
                       "이 도구가 문언대로 적용한 것 — 해석(서면질의)으로 확인")
    elif 개정 is None:
        결과["개정_기준세율_만분율"] = 만분율(_개정_기준)
        주의.append("2026.12.22. 개정(법률 제22146호)으로 저세율 기준이 '실제발생소득의 100분의 15 미만'으로 바뀌고 2027.1.1. 이후 과세표준 및 세액을 신고하는 경우부터 적용(부칙 제2조). "
                   "신고일(filing_date)을 넣지 않아 어느 기준인지 가르지 못했으나 이 입력은 두 기준의 판정이 같아 종전 기준으로 계산함"
                   + (_역년_안내(기준일, 조) if 기준일 is not None else ""))
    elif 신고일 is not None and year >= 2025:
        주의.append("신고일(filing_date)이 2027.1.1. 전이라 종전 저세율 기준으로 판정 — 2027.1.1. 이후 신고분은 2026.12.22. 개정 기준(100분의 15 미만, 법률 제22146호 부칙 제2조)")
    if 긴_사업연도:
        주의.append(f"fy_end {fy_end}가 개시연도 year={year}의 다음 해보다 뒤 — 사업연도가 1년을 넘는지 확인. 익금 귀속은 fy_end로, 세율·조문은 year로 계산함")
    # 비역년: 사업연도가 이듬해로 걸치고 두 해의 저세율 기준이 다르면, 종료연도 기준도 함께 판정(2026-11-14 원문·해석 재검색 — 시점 규정 없음)
    if 기준일 is not None and 소득합 > 0 and not 개정:
        종료연도 = date.fromisoformat(fy_end).year
        if 종료연도 == year + 1 and 종료연도 <= 2026 and _기준세율(종료연도) != 기준세율:
            대체 = _기준세율(종료연도)
            결과["종료연도_기준세율_만분율"] = 만분율(대체)
            낮은, 높은 = sorted((기준세율, 대체))
            갈림 = 낮은 < 세액합 / 소득합 <= 높은
            결과["저세율_판정_기준시점_갈림"] = 갈림
            if 갈림:
                결과["종료연도_기준_특정외국법인_해당"] = 세액합 <= 소득합 * 대체
                주의.append(f"저세율 판정이 기준 시점에 따라 갈림 — 개시연도({year}) 기준 {만분율(기준세율) / 100:g}%, 종료연도({종료연도}) 기준 {만분율(대체) / 100:g}%. "
                           "어느 시점의 법인세법 제55조 최고세율을 쓰는지(대통령령 제32423호 부칙 제2조의 '과세연도'가 특정외국법인의 것인지 포함)는 근거 없음 — 국세법령정보시스템 해석·판례, 법제처 부칙, 국세청 가이드북(2026-11-14), 서면질의(법규국조) 필요. "
                           "서면-2022-법규국조-2209(2022.6.30.)는 2020.12.22. 개정 국조법 부칙의 '사업연도'를 특정외국법인의 사업연도로 봄 — 개시일 기준으로 읽을 여지(유추), "
                           "법 제27조의 '각 사업연도 말 현재' 문언으로 종료일 기준으로 읽을 여지도 있음. 국세청 「2026 해외진출기업을 위한 세무 가이드북」은 16.8%를 ’25년 귀속 법인세 신고 기준(최고세율 24%×70%)으로 설명(안내 책자 — 해석 아님). 확정하려면 서면질의")
    단계: list[str] = []

    def 끝(사유: str | None = None) -> dict:
        결과["적용제외_사유"] = 사유
        근거 = _근거(year)
        if 개정:
            근거 = (근거[:-len(", 법인세법 제55조")] if 근거.endswith(", 법인세법 제55조") else 근거) + " / 저세율 기준: " + _개정_근거
        return {"결과": 결과, "근거": 근거, "주의": 주의, "단계별_계산": 단계}

    # 1~3. 특정외국법인 해당 여부
    if not related_party:
        return 끝(f"특수관계 없음({조['특수관계']})")
    판정비율 = _F(ownership_with_related_ratio) if ownership_with_related_ratio is not None else 보유비율
    if 판정비율 < Fraction(10, 100):
        return 끝(f"10퍼센트 미만 보유({조['10퍼센트']})")
    단계.append(f"저세율 판정: 최근 {연수}개 사업연도 실제부담세액 합계 {int(세액합):,} {'<' if 개정 else '≤'} 실제발생소득 합계 {int(소득합):,} × "
                f"{만분율(기준세율) / 100:g}% = {_trunc_won(소득합 * 기준세율):,} ({조['저세율']})")
    if (세액합 >= 소득합 * 기준세율) if 개정 else (세액합 > 소득합 * 기준세율):
        return 끝(f"실제부담세액이 기준({만분율(기준세율) / 100:g}%) {'이상' if 개정 else '초과'} — 특정외국법인 아님({조['저세율']})")
    결과["특정외국법인_해당"] = True

    # 4~5. 적용 배제
    _한도표시 = f"{int(월할_2억_정확):,}" if 월할_2억_정확.denominator == 1 else f"{float(월할_2억_정확):,.2f}"
    _소득표시 = f"{배제_판정소득.numerator:,}" if 배제_판정소득.denominator == 1 else f"{float(배제_판정소득):,.2f}"
    단계.append(f"적용배제 판정: {배제_판정기준} {_소득표시} ≤ 2억원" + ("" if months == 12 else f" × {months}/12")
                + f"({_한도표시}원)인지 — 원 미만을 자르지 않고 비교 ({조['2억']})")
    if 배제_판정소득 <= 월할_2억_정확:
        return 끝(f"{배제_판정기준} 2억원 이하({조['2억']})" if months == 12 else f"{배제_판정기준} 2억원 × {months}/12 이하({조['2억']})")
    if holding_company_exemption:
        return 끝(f"해외지주회사({조['지주']})")

    # 6~7. 고정 시설을 둔 실질 사업과 그 예외
    방식 = "전부"
    수동순액 = Fraction(0)
    if fixed_facility_active_business:
        half = Fraction(1, 2)
        업종요건 = (listed_industry is not None and listed_industry_share is not None and listed_industry_related_share is not None
                    and _F(listed_industry_share) > half and _F(listed_industry_related_share) > half)
        도매단서 = (listed_industry == "도매업" and same_country_unrelated_sales_share is not None
                    and _F(same_country_unrelated_sales_share) > half)
        if passive_main_business:
            방식 = "전부"                                                    # 수동적 행위가 주된 사업
        elif 업종요건 and not 도매단서:
            방식 = "전부"                                                    # 업종 요건
        else:                                                               # 고정 시설 배제 또는 도매업 단서 → 수동소득만 다시 본다
            방식 = "없음"
            if passive_income is not None and total_revenue:
                수동순액 = Fraction(int(passive_income)) - Fraction(int(passive_excluded_dividends or 0))
                if 수동순액 > Fraction(int(total_revenue)) * Fraction(5, 100):
                    방식 = "수동소득"
        if 방식 == "없음":
            return 끝(f"고정 시설을 둔 실질 사업({조['고정시설']})")

    # 8~9. 배당 가능한 유보소득, 배당간주금액
    d = {k: int(distributable.get(k) or 0) for k in _DIST_KEYS}
    유보 = max(0, d["unappropriated_retained_earnings"] - sum(d[k] for k in _DIST_KEYS[1:]) - 월할_2억)
    결과.update({"배당간주_적용": True, "적용방식": 방식, "배당가능_유보소득": 유보})
    단계.append("배당 가능한 유보소득 = 처분 전 이익잉여금 " + f"{d['unappropriated_retained_earnings']:,}"
                + "".join(f" − {d[k]:,}" for k in _DIST_KEYS[1:] if d[k]) + f" − {월할_2억:,}(2억원×{months}/12) = {유보:,} ({조['유보소득']})")
    단계.append("주식 보유비율 = " + " + ".join(" × ".join(f"{(_F(v) * 100).numerator}%" if (_F(v) * 100).denominator == 1 else str(_F(v)) for v in ch)
                                              for ch in ownership_chains) + f" = {보유비율.numerator}/{보유비율.denominator} ({조['보유비율']})")
    if 방식 == "전부":
        결과["배당간주금액"] = _trunc_won(유보 * 보유비율)
        단계.append(f"배당간주금액 = {유보:,} × {보유비율.numerator}/{보유비율.denominator} = {결과['배당간주금액']:,} ({조['배당간주']})")
    else:
        결과["배당간주금액"] = _trunc_won(유보 * 보유비율 * 수동순액 / int(total_revenue))
        단계.append(f"배당간주금액 = {유보:,} × {보유비율.numerator}/{보유비율.denominator} × (수동소득 {int(passive_income):,} − 제외 배당금 "
                    f"{int(passive_excluded_dividends or 0):,}) ÷ 총 수입금액 {int(total_revenue):,} = {결과['배당간주금액']:,} ({조['수동소득']})")
    if 기준일:
        단계.append(f"익금 귀속: 사업연도 종료일 {fy_end}의 다음 날부터 60일이 되는 날 {기준일.isoformat()}이 속하는 과세연도({조['귀속']})")
    return 끝()
