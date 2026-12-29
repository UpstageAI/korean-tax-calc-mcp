"""비거주자·외국법인 원천징수의 국내세율·조약세율, 순액 약정과 소득 종류별 쟁점을 계산한다."""

import math
from typing import cast

from .. import nonresident_issues as NI
from ..exact import exact as _x, floor_won as _floor
from ..rate_table import rate_rows, rate_years
from ._data import _load_issues, income_value


# ── 비거주자·외국법인 원천징수(소득세법 제156조 / 법인세법 제98조) ──────────────────
DOMESTIC_WH_RATES = {
    "이자": 0.20, "배당": 0.20, "사용료": 0.20, "인적용역": 0.20, "기타": 0.20,
}
DOMESTIC_WH_BASIS = {
    "이자": "소득세법 제156조①1호 / 법인세법 제98조①1호",
    "배당": "소득세법 제156조①2호 / 법인세법 제98조①2호",
    "사용료": "소득세법 제156조①6호 / 법인세법 제98조①6호",
    "인적용역": "소득세법 제156조①4호 / 법인세법 제98조①4호",
    "기타": "소득세법 제156조①8호 / 법인세법 제98조①8호",
}
# 2018.12.31. 개정(2019.1.1. 시행) 전 호 배치 — 이자·배당·사용료·기타는 3호(채권이자 14%는 3호 단서), 인적용역은 2호. 세율은 같음
DOMESTIC_WH_BASIS_OLD = {
    "이자": "소득세법 제156조①3호 / 법인세법 제98조①3호",
    "배당": "소득세법 제156조①3호 / 법인세법 제98조①3호",
    "사용료": "소득세법 제156조①3호 / 법인세법 제98조①3호",
    "인적용역": "소득세법 제156조①2호 / 법인세법 제98조①2호",
    "기타": "소득세법 제156조①3호 / 법인세법 제98조①3호",
}


# 조세조약 대상조세 조문에 한국의 지방소득세(주민세)가 들어 있는지 — 법인세법 제98조의7①·소득세법 제156조의8①(이자·배당·사용료)
# 각 조약 대상조세 조문 국문 원문 대조(국세법령정보시스템, 2026-11-04). 조문 번호는 조약마다 다름 — 한미 조약은 제1조(2026-11-15 원문 확인).
# 표에 없는 나라는 treaty_includes_local_tax로 지정.
TREATY_COVERS_LOCAL_TAX = {
    "일본": True, "중국": True, "독일": True, "영국": True, "프랑스": True, "싱가포르": True,
    "네덜란드": True, "캐나다": True, "호주": True, "베트남": True,
    "미국": False,   # 한미조약 제1조(대상조세) (a): 소득세 및 법인세만 — 제2조는 일반적 정의
}
_TREATY_COUNTRY_ALIAS = {
    "JP": "일본", "JPN": "일본", "JAPAN": "일본", "CN": "중국", "CHN": "중국", "CHINA": "중국", "중화인민공화국": "중국",
    "DE": "독일", "DEU": "독일", "GERMANY": "독일", "GB": "영국", "UK": "영국", "GBR": "영국", "UNITEDKINGDOM": "영국",
    "FR": "프랑스", "FRA": "프랑스", "FRANCE": "프랑스", "SG": "싱가포르", "SGP": "싱가포르", "SINGAPORE": "싱가포르",
    "NL": "네덜란드", "NLD": "네덜란드", "NETHERLANDS": "네덜란드", "CA": "캐나다", "CAN": "캐나다", "CANADA": "캐나다",
    "AU": "호주", "AUS": "호주", "AUSTRALIA": "호주", "오스트레일리아": "호주", "VN": "베트남", "VNM": "베트남", "VIETNAM": "베트남",
    "US": "미국", "USA": "미국", "UNITEDSTATES": "미국", "미합중국": "미국",
}


def _treaty_country(country):
    k = str(country or "").replace(" ", "").replace(".", "")
    return _TREATY_COUNTRY_ALIAS.get(k.upper(), k)


def treaty_covers_local_tax(country):
    """거주지국 → 조약 대상조세에 지방소득세(주민세) 포함 여부(True/False), 표에 없으면 None."""
    return TREATY_COVERS_LOCAL_TAX.get(_treaty_country(country))


def _match(issue_match, *, income_kind, treaty_rate, related_party):
    """issues.json 쟁점의 match 필드와 실제 사실 관계 비교. AND 조건 — 적힌 키는 모두 만족해야 True."""
    if "income_kind" in issue_match:
        ik = issue_match["income_kind"]
        if isinstance(ik, list):
            if income_kind not in ik: return False
        elif income_kind != ik:
            return False
    if "treaty_rate_given" in issue_match:
        if (treaty_rate is not None) != issue_match["treaty_rate_given"]:
            return False
    if "related_party" in issue_match:
        if related_party != issue_match["related_party"]:
            return False
    return True


def _domestic_withholding_rate(income_kind, service_location, bond_interest, year, side, 판단_목록):
    old = year is not None and year <= rate_years("income_withholding.legacy_articles")[-1]     # 지급 연도 2018년까지는 개정 전 호 배치
    if service_location == "국외" and income_kind == "인적용역":
        domestic = 0.0
        basis = ("소득세법 제119조제6호 / 법인세법 제93조제6호 — 국내원천 인적용역소득 = 국내에서 제공하는 인적용역"
                 if side == 0 else
                 "법인세법 제93조제6호 — 국내원천 인적용역소득 = 국내에서 제공하는 인적용역")
        note = (income_value("income_withholding.overseas_service", year) if year is not None
                else rate_rows("income_withholding.overseas_service")[-1].value)
        if note is None:
            last_legacy_year = rate_years("income_withholding.legacy_articles")[-1]
            note = income_value("income_withholding.overseas_service", last_legacy_year)
        판단_목록.append(note)
        return domestic, basis
    if service_location is not None and income_kind != "인적용역":
        판단_목록.append(f"service_location은 인적용역 소득에서만 의미 — {income_kind}에는 적용하지 않음")

    if bond_interest and income_kind == "이자":
        domestic = 0.14
        basis = (("소득세법 제156조①3호 단서", "법인세법 제98조①3호 단서") if old else
                 ("소득세법 제156조①1호가목", "법인세법 제98조①1호가목"))[side] + " (국가·지방자치단체·내국법인 발행 채권 이자)"
    else:
        domestic = DOMESTIC_WH_RATES[income_kind]
        basis = (DOMESTIC_WH_BASIS_OLD if old else DOMESTIC_WH_BASIS)[income_kind].split(" / ")[side]
        if old:
            basis += " (2018.12.31. 개정 전 호)"
        if year is not None and income_value("income_withholding.foreign_corp_other", year) and side == 1 and income_kind == "기타":
            # 법인세법 제98조①8호가 2027.1.1.부터 가·나·다목으로 나뉨(법률 제17652호) — 그 밖의 기타소득 20%는 다목
            basis = "법인세법 제98조①8호다목"
            판단_목록.append("2027.1.1. 이후 지급분 — 법인세법 제98조제1항제8호가 가목(제93조제10호차목 소득 15%)·나목(가상자산소득)·다목(그 밖의 기타소득 20%)으로 나뉨"
                         "(법률 제17652호, 2027.1.1. 시행. 법률 제22148호 부칙 제9조: 2027~2028년에는 다목의 '가목 및 나목'을 '가목'으로 봄). "
                         "이 도구의 '기타'는 다목 20%만 계산 — 가목 15%와 가상자산소득은 계산하지 않음")
    return domestic, basis


def _withholding_issues(income_kind, treaty_rate, related_party, side, base, net_of_tax, payer_bears_local_tax):
    # 쟁점 부착 — issues.json match 필드 기반(SPEC r1f §1) + 소득 종류별 절차·시기 쟁점(nonresident_issues)
    _issues = _load_issues().get("nonresident_withholding", [])
    issues: list[dict] = [NI.pointer_issue()]     # 첫 줄 — 판단은 조문 MCP로
    for it in _issues:
        m = it.get("match")
        if m is None:
            continue  # match 없는 쟁점은 부착하지 않음
        if _match(m, income_kind=income_kind, treaty_rate=treaty_rate, related_party=related_party):
            issues.append(it)
    if income_kind == "사용료":
        issues += NI.royalty_issues(side, treaty_rate is not None, base, net_of_tax, payer_bears_local_tax)
    else:
        issues += NI.common_issues(side, income_kind, treaty_rate is not None, net_of_tax, payer_bears_local_tax)
    return issues


def nonresident_withholding(income_kind, amount, recipient_type, residence_country,
                            treaty_rate=None, bond_interest=False, related_party=False, treaty_includes_local_tax=None,
                            service_location: str | None = None, year: int | None = None,
                            net_of_tax: bool = False, payer_bears_local_tax: bool = False,
                            treaty_covered_taxes_article: str | None = None):
    """비거주자·외국법인 국내원천소득 원천징수. 적용세율 = min(국내세율, 조약 제한세율).
    net_of_tax=True이면 amount를 세금 공제 후 약정 순액으로 보고 과세표준 = 약정액 ÷ (1 − 원천징수세율)로 역산(법인세법 기본통칙 98-0…2).
    payer_bears_local_tax=True이면 지방소득세분까지 세율에 더해 역산(유추 — 국이22601-403 요지). 과세표준은 원 미만 버림, 세액은 역산 전 분수에서 계산해 마지막에만 절사.
    treaty_covered_taxes_article은 근거 문구에 쓸 조약 대상조세 조문 번호(예: '제2조') — 생략하면 확인된 나라(미국 제1조)만 번호를 쓰고 그 밖은 번호 없이 표기.
    domestic_rate는 소득세법 제156조(비거주자)·법인세법 제98조(외국법인)에 따르며, 수취인 구분(개인/법인)과
    관계없이 소득 종류 기준 동일 세율. 조약_rate 미지정 시 국내세율만 적용.
    채권이자(bond_interest=True, income_kind='이자')는 국가·지방자치단체·내국법인 발행 채권 이자로
    소득세법 제156조①1호가목·법인세법 제98조①1호가목 특례 14% 적용.
    related_party=True이면 수취인이 국외지배주주일 가능성을 고려하여 과소자본 쟁점(국제조세조정에 관한 법률 제22조)을 함께 표시한다.
    service_location='국외'이고 income_kind='인적용역'이면 국내원천소득이 아님(소득세법 제119조제6호·법인세법 제93조제6호) — 적용세율 0.
    service_location='국내'이면 현행 20% 적용. None이면 현행(20% + 쟁점 표시). 인적용역이 아닌 소득에 service_location을 주면 무시."""
    side = 0 if recipient_type == "개인" else 1   # 근거: 개인 → 소득세법, 법인 → 법인세법
    country_kr = _treaty_country(residence_country)
    covered = NI.covered_taxes_phrase(country_kr, treaty_covered_taxes_article)
    if payer_bears_local_tax:
        net_of_tax = True       # 지방소득세까지 부담 = 순액 약정
    판단_목록: list[str] = []
    domestic, basis = _domestic_withholding_rate(income_kind, service_location, bond_interest, year, side, 판단_목록)
    applicable = min(domestic, treaty_rate) if treaty_rate is not None else domestic
    note = ""
    포함: bool | None = None
    if treaty_rate is not None and income_kind in ("이자", "배당", "사용료"):
        포함 = treaty_includes_local_tax if treaty_includes_local_tax is not None else treaty_covers_local_tax(residence_country)
    if 포함:
        cap = _x(domestic) * _x(1.1)
        combined = min(_x(treaty_rate), cap)
        applicable = float(combined)
        national = combined / _x(1.1)            # 국세분 세율
        note = (f" · 조약 대상조세에 지방소득세(주민세) 포함 — 제한세율 {float(treaty_rate)*100:g}%와 국내세율에 지방소득세 10%를 반영한 "
                f"{float(cap)*100:g}% 중 낮은 {applicable*100:g}%가 국세+지방소득세 합계 상한(국세분 = 지급액 × {applicable*100:g}% × 10/11) "
                + ("법인세법 제98조의7①2호 · 지방세법 제103조의52①" if side else "소득세법 제156조의8①2호 · 지방세법 제103조의18①"))
    else:
        national = _x(applicable)
        if treaty_rate is not None and treaty_rate > domestic and service_location != "국외":
            note = " · 조약세율이 국내세율보다 높아 국내세율 적용"
        if 포함 is False and treaty_includes_local_tax is None:
            note += (f" · 조약 대상조세에 지방소득세 없음({covered}) — 지방소득세 10% 별도("
                     + ("법인세법 제98조의7①1호 · 지방세법 제103조의52①" if side else "소득세법 제156조의8①1호 · 지방세법 제103조의18①") + ")")
    # 과세표준 — 순액 약정이면 역산(법인세법 기본통칙 98-0…2). 분수로 계산하고 마지막 금액에서만 절사
    역산 = None
    base_exact = _x(amount)
    if net_of_tax:
        den_rate = national + (national / 10 if payer_bears_local_tax else 0)
        if den_rate >= 1:
            raise ValueError("역산할 수 없음 — 원천징수세율이 100% 이상")
        base_exact = _x(amount) / (1 - den_rate)
        역산 = {
            "산식": "과세표준 = 지급하기로 약정한 금액 ÷ (1 − 원천징수세율)",
            "역산에_쓴_세율": float(den_rate),
            "세율_구성": (f"국세분 {float(national)*100:g}% + 지방소득세분 {float(national/10)*100:g}%" if payer_bears_local_tax
                      else f"국세분 {float(national)*100:g}%(지방소득세는 수취인 부담으로 봄)"),
            "원_단위_세액": {"원천징수세액": math.floor(base_exact * national), "지방소득세": math.floor(base_exact * national / 10)},
            "근거": "법인세법 기본통칙 98-0…2" + (" · 국이22601-403(1991.7.19. 요지 — 제세에는 주민세도 포함)" if payer_bears_local_tax else ""),
            "확신도": ("유추 — 지방소득세분을 세율에 더해 역산하는 산식은 국이22601-403 요지에서 추론(회신 본문 산식 미확인)" if payer_bears_local_tax
                    else "확인함 — 통칙 98-0…2 산식") + ("" if side else " / 비거주자(개인)에 이 통칙 산식을 쓰는 것은 유추"),
            "끝수": "과세표준은 원 미만 버림(통칙에 끝수 규정 없음 — 마지막 금액에서만 절사), 세액은 역산 전 분수에서 계산해 10원 미만 버림(국고금 관리법 제47조제1항 — 납부하는 금액). 원 단위 값은 '원_단위_세액'",
        }
    wh_amount = math.floor(base_exact * national) // 10 * 10
    local_income_tax = _floor(wh_amount, 0.10) // 10 * 10
    base = math.floor(base_exact)
    issues = _withholding_issues(income_kind, treaty_rate, related_party, side, base, net_of_tax, payer_bears_local_tax)

    # 수취인 송금액 — 순액 약정이면 약정한 금액(통칙 98-0…2 "제세를 공제한 금액을 지급하도록" 약정한 그 금액)이지 과세표준 − 세액이 아니다.
    # 과세표준(원 미만 버림)과 세액(10원 미만 버림)의 끝수 때문에 과세표준 − 세액은 약정 순액과 몇 원 다르다 → '끝수_차이'로 따로 낸다.
    total_tax = wh_amount + local_income_tax
    if not net_of_tax:
        remit = amount - total_tax                                  # 수취인 부담: 지급액 − 세액
    elif payer_bears_local_tax:
        remit = amount                                              # 지방소득세까지 지급자 부담: 약정 순액 그대로
    else:
        remit = amount - local_income_tax                           # 국세분만 지급자 부담: 지방소득세는 수취인 몫에서 차감
    ret = {
        "국내세율": domestic,
        "조약세율": treaty_rate,
        "적용세율": applicable,
        "원천징수세액": wh_amount,
        "지방소득세": local_income_tax,
        "합계": total_tax,
        "수취인_송금액": remit,
        "근거": basis + (f" · 조세조약 제한세율 {treaty_rate*100:.0f}%" if treaty_rate else "") + note
              + (" · 순액 약정 역산(법인세법 기본통칙 98-0…2)" if net_of_tax else ""),
        "쟁점": issues,
    }
    if net_of_tax:
        gap = base - total_tax - remit                              # 0 이상(과세표준에서 버린 1원 미만 < 세액에서 버린 끝수 + 1)
        ret = {"약정_순액": amount, "과세표준": base} | ret | {"역산": 역산}
        ret["끝수_차이"] = gap
        ret["끝수_설명"] = (
            ("수취인 송금액은 약정 순액 " if payer_bears_local_tax else "수취인 송금액은 약정 순액 − 지방소득세(수취인 부담) = ") + f"{remit:,}원. "
            + (f"과세표준은 원 미만(국고금 관리법 제47조제2항), 세액은 10원 미만(같은 조 제1항, 지방소득세는 지방세기본법 제59조 준용)을 버려 과세표준 − 세액 합계({base - total_tax:,}원)가 "
               f"송금액과 {gap:,}원 다르다 — 그 {gap:,}원은 송금하지도 납부하지도 않는 끝수이고, 지급자가 실제로 내는 돈은 송금액 + 세액 합계 = {remit + total_tax:,}원"
               if gap else
               f"과세표준 − 세액 합계({base - total_tax:,}원)와 같다(끝수 없음). 지급자가 실제로 내는 돈은 송금액 + 세액 합계 = {remit + total_tax:,}원"))
        판단_목록.append(f"순액 약정: 약정 순액 {amount:,}원 → 과세표준 {base:,}원(÷ (1 − {float(den_rate)*100:g}%)). "
                     + ("지방소득세까지 지급자 부담 — 유추" if payer_bears_local_tax else "법인세(소득세)만 지급자 부담, 지방소득세는 수취인 몫에서 차감")
                     + ". 서식(export_workbook)에 넣을 때는 amount에 과세표준을 넣어 net_of_tax 없이 계산한 결과를 쓴다")
    ret["지방소득세_근거"] = NI.local_tax_basis(side, 포함)
    ret["한계"] = [NI.POINTER, NI.POINTER_EN,
                 "끝수: 원천징수세액·지방소득세는 한 번 지급분을 납부하는 금액이라 10원 미만 버림(국고금 관리법 제47조제1항, 지방세기본법 제59조 준용, 원천세과-240·법인22601-2481). 여러 건을 한꺼번에 지급하면 소득자별로 더한 뒤 버림",
                 "조약 제한세율·요건은 내장하지 않음 — treaty_rate가 없으면 국내세율로 계산하며, 제한세율 상한은 korean-tax-mcp treaty_withholding_rates·tax_treaty로 확인해 넣는다"]
    if 판단_목록:
        ret["판단"] = 판단_목록
    return ret | ({"조약_대상조세_지방소득세": cast("dict[bool | None, str]", {True: "포함 — 제한세율이 국세+지방소득세 합계 상한", False: "미포함 — 지방소득세 10% 별도"}).get(
        포함, f"'{residence_country}' 조약 확인 필요 — 표에 없어 미포함으로 계산. 조약의 대상조세 조문에 주민세·지방소득세가 있으면 treaty_includes_local_tax=True")}
        if treaty_rate is not None and income_kind in ("이자", "배당", "사용료") else {})
