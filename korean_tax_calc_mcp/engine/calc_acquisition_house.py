"""개인의 주택 유상취득에 적용하는 취득세와 부가세."""
from datetime import date, timedelta
from fractions import Fraction

from .rate_table import rate_bounds, rate_rows, select_rate, known_rate
from . import calc_deadline as DL

# 지방세법 제11조·제13조의2·제151조, 농어촌특별세법 제5조.
# 검증한 적용 구간의 시작일과 표준세율(만분율).
# 2020.1.1.(법률 제16855호): 제11조제1항제8호 6억~9억 구간 산식, 제11조제4항제2호 1세대 4주택 이상은 제8호를 쓰지 않음(제7호나목 4%).
# 2020.8.12.(법률 제17473호): 제11조제4항제2호 삭제, 제13조의2 다주택 중과·제151조제1항제1호나목 신설.
# 2020.8.12.본과 2024.2.16.본 양끝을 대조: 주택 세율 문언(제11조제1항제8호, 제13조의2, 제151조제1항제1호)은 같고 참조 조문 번호만 바뀜
# (그 밖에 제11조제5항 법인 합병·분할 신설, 제151조 주민세 문구 변경). 사이 시행본과 농어촌특별세법 시행령은 대조하지 않음. 2024.2.17. 이후는 조문 이력으로 같음.
# 농어촌특별세법 제5조제1항제6호(표준세율 2% 가상세액의 10%)는 2020.1.1.·2023.1.1.·2025.1.1. 시행본에서 같음(대조 2026-12-26).
SURCHARGE_FROM = rate_bounds("vat_acquisition.house_surcharge")[0]
_FIRST_DATE, _LAST_DATE = rate_bounds("vat_acquisition.house")
_RELIEF_FROM = rate_bounds("vat_acquisition.house_relief")[0]
_NEW_RELIEF_FROM = rate_bounds("vat_acquisition.house_relief_eligibility")[0]
_RATE_TABLE = {
    row.start: known_rate("vat_acquisition.house", row.start).value
    for row in rate_rows("vat_acquisition.house_review")
}
_RELIEF_TABLE = {
    day: tuple(known_rate("vat_acquisition.house_relief", day).value) for day in (_RELIEF_FROM, _NEW_RELIEF_FROM)
}

_UNSUPPORTED = {
    "법인": "지방세법 제13조의2제1항제1호",
    "상속": "지방세법 제11조제1항제1호",
    "증여": "지방세법 제11조제1항제2호 및 제13조의2제2항",
    "원시취득": "지방세법 제11조제1항제3호",
    "기타": "지방세법 제11조",
}
_ARTICLES = [
    ("지방세법", "제11조"), ("지방세법", "제13조의2"), ("지방세법", "제13조의3"), ("지방세법", "제151조"),
    ("지방세법 시행령", "제28조의2"), ("지방세법 시행령", "제28조의4"), ("지방세법 시행령", "제28조의5"),
    ("농어촌특별세법", "제4조"), ("농어촌특별세법", "제5조"),
    ("농어촌특별세법 시행령", "제4조"), ("주택법", "제2조"),
    ("지방세특례제한법", "제36조의3"), ("지방세특례제한법", "제36조의5"),
    ("지방세특례제한법", "제177조의2"), ("지방세특례제한법", "제180조"),
    ("지방세법", "제20조"), ("지방세기본법", "제24조"), ("지방세기본법", "제59조"),
    ("국고금 관리법", "제47조"),
]


def _payment(value: Fraction) -> int:
    return value // 10 * 10


def _taxes(price, standard, surcharge, relief_cap, rates, rural_exempt, four_homes=False):
    # four_homes: 2020.1.1.~2020.8.11. 제11조제4항제2호 — 제8호 대신 제7호나목 4%. 지방교육세는 (4% − 2%) × 20%(제151조제1항제1호 본문)
    rate = rates["other_real_estate"] + surcharge if (surcharge or four_homes) else standard
    gross = Fraction(price * rate, 10_000)
    relief = min(Fraction(price * standard, 10_000), Fraction(relief_cap))
    if surcharge or four_homes:
        education = Fraction(price * (rates["other_real_estate"] - rates["surcharge_base"]), 50_000)
    else:
        # 지방세법 제151조제1항제1호 본문과 다목. 표준세율분은 취득세 감면율을 반영한다.
        education = (gross - relief) / 10
    rural = Fraction(0)
    if not rural_exempt:
        # 농어촌특별세법 제5조제1항제6호의 2% 가상세액에 중과 가산분을 포함한다.
        rural_basis = Fraction(price * (rates["rural_base"] + surcharge), 10_000)
        rural = max(rural_basis - relief, Fraction(0)) / 10 + relief / 5
    acquisition, education, rural = map(_payment, (gross - relief, education, rural))
    return {
        "취득세율": float(Fraction(rate, 10_000)),
        "취득세": acquisition,
        "지방교육세": education,
        "농어촌특별세": rural,
        "취득세_감면액": int(relief),
        "납부_합계": acquisition + education + rural,
    }


def calculate(
    acquisition_type, acquisition_date, price, adjusted_area, house_count,
    over_85sqm, first_home_eligible, childbirth_eligible,
    surcharge_exception, first_home_special, rural_exempt, registration_date, filing_start_date,
    contract_date=None, presale=None,
):
    if acquisition_type != "개인 주택 매매":
        return {"결과": {"상태": "지원하지 않음", "유형": acquisition_type}, "근거": _UNSUPPORTED[acquisition_type]}
    if acquisition_date is None or price is None or adjusted_area is None or house_count is None or over_85sqm is None:
        return {"결과": {"상태": "입력 필요", "안내": "취득일, 취득가액, 조정대상지역 여부, 취득 후 세대 주택 수, 85㎡ 초과 여부를 입력하세요."}}
    as_of = acquisition_date.isoformat()
    rate_row = select_rate("vat_acquisition.house", acquisition_date)
    if rate_row is None:
        return {"결과": {"상태": "지원하지 않음", "취득일": as_of, "안내": "2020~2028년 취득분 적용표를 제공합니다."}}
    relief = select_rate("vat_acquisition.house_relief", acquisition_date)
    if relief is None and (first_home_eligible or childbirth_eligible):
        return {"결과": {"상태": "지원하지 않음", "취득일": as_of,
                       "안내": "2024년 이전 취득분의 생애최초·출산 감면은 이 도구가 대조하지 않았습니다(지방세특례제한법 제36조의3은 2020.8.12. 신설 뒤 한도·요건이 여러 번 바뀜). "
                             "감면 없이 계산하려면 first_home_eligible·childbirth_eligible을 빼고, 감면은 취득일 시행본과 부칙을 조문 MCP에서 확인하세요."}}
    if contract_date is not None and contract_date > acquisition_date:
        return {"결과": {"상태": "입력 확인", "안내": "매매계약일은 취득일 이전이어야 합니다."}}
    if filing_start_date is not None and not acquisition_date <= filing_start_date < date.max - timedelta(days=67):
        return {"결과": {"상태": "입력 확인", "안내": "취득일 이후의 유효한 신고기한 기산일을 입력하세요."}}
    if registration_date is not None and registration_date < acquisition_date:
        return {"결과": {"상태": "입력 확인", "안내": "등기 신청일은 취득일 이후여야 합니다."}}
    rates = rate_row.value
    relief_price, first_cap, special_cap, birth_cap = relief.value if relief else (0, 0, 0, 0)
    surcharge_applies = select_rate("vat_acquisition.house_surcharge", acquisition_date) is not None
    transition = select_rate("vat_acquisition.house_transition", acquisition_date)
    ordinary_purchase = transition is not None and transition.value == "매매·분양"
    show_alternative = select_rate("vat_acquisition.house_contract_alternative", acquisition_date) is not None
    pending = []
    advice = []
    # 법률 제17473호 부칙 제6조: 주택을 1개 이상 가진 1세대가 2020.7.10. 이전에 매매(분양)계약 → 제13조의2 대신 종전 규정
    old_6 = (surcharge_applies and house_count >= 2 and contract_date is not None
             and select_rate("vat_acquisition.house_new_surcharge_contract", contract_date) is None)
    # 법률 제16855호 부칙 제14조: 2019.12.31. 이전 계약, 7.5억 초과 9억 이하, 2020.1.1.부터 3개월(공동주택 분양계약은 3년) 안 취득 → 종전 제11조제1항제8호(6억 초과 9억 이하 2%)
    # old_14: True(적용) / False(아님) / None(계약일 또는 분양계약 여부를 몰라 판정 필요)
    in_band = 750_000_000 < price <= 900_000_000
    if not in_band or transition is None or (presale is False and not ordinary_purchase):
        old_14 = False
    elif contract_date is not None and select_rate("vat_acquisition.house_new_price_contract", contract_date):
        old_14 = False
    elif contract_date is not None and (ordinary_purchase or presale):
        old_14 = True
    else:
        old_14 = None
    standard = rates["low_rate"]
    if price > rates["high_price"]:
        standard = rates["high_rate"]
    elif price > rates["low_price"]:
        # 제11조제1항제8호나목의 소수 넷째 자리까지 반올림. 세율을 만분율로 유지한다.
        standard = 200 if old_14 else int(Fraction(price * 2, 3_000_000) - 300 + Fraction(1, 2))
    if old_14:
        advice.append("2019.12.31. 이전 매매계약이고 7억5천만원 초과 9억원 이하 주택을 경과기간 안에 취득해 종전 제11조제1항제8호(6억원 초과 9억원 이하 1천분의 20)를 적용했습니다(법률 제16855호 부칙 제14조).")
    elif old_14 is None and contract_date is None:
        pending.append("2019.12.31. 이전 매매계약 여부(2020.4.1. 이후 취득이면 공동주택 분양계약인지도) — 해당하면 종전 1천분의 20(법률 제16855호 부칙 제14조). contract_date·presale을 넣으면 반영")
    elif old_14 is None:
        pending.append("공동주택 분양계약인지 — 분양계약이면 2022.12.31.까지 취득분에 종전 1천분의 20(법률 제16855호 부칙 제14조), 매매계약이면 2020.3.31.까지만. presale을 넣으면 반영")

    first_home = first_home_eligible and price <= relief_price
    childbirth = childbirth_eligible and price <= relief_price
    surcharge_law = surcharge_applies and not old_6
    tier = min(max(house_count - (1 if adjusted_area else 2), 0), 2)
    surcharge = tier * 2 * rates["surcharge_base"] if surcharge_law else 0
    if first_home or surcharge_exception is True:
        surcharge = 0
    # 종전 규정(2020.1.1.~2020.8.11. 시행본, 또는 부칙 제6조): 1세대 4주택 이상은 제8호가 아니라 제7호나목 4%(제11조제4항제2호)
    four_homes = not surcharge_law and house_count >= 4
    if not surcharge_law:
        advice.append(("2020.8.12. 전 취득이라" if not surcharge_applies else "2020.7.10. 이전 매매계약이라(법률 제17473호 부칙 제6조)")
                      + " 다주택 중과(제13조의2)가 아니라 종전 규정 — 1세대 4주택 이상(종전 시행령 기준)은 제11조제4항제2호로 1천분의 40, 그 밖에는 제11조제1항제8호를 적용했습니다.")
        if old_6:
            advice.append("부칙 제6조는 계약금을 지급한 사실 등이 증빙서류로 확인되고, 계약 당시 국내에 주택을 1개 이상 가진 1세대일 때만 적용됩니다 — house_count는 취득 후 기준이라 계약 당시 보유 여부는 따로 확인하세요.")
    elif tier and contract_date is None and show_alternative:
        pending.append("2020.7.10. 이전 매매계약(분양계약 포함, 계약금 증빙) 여부 — 해당하면 중과 대신 종전 규정(법률 제17473호 부칙 제6조). contract_date를 넣으면 반영")
    elif tier and contract_date is None:
        advice.append("2020.7.10. 이전에 매매계약(분양계약 포함)을 했다면 중과 대신 종전 규정이 적용될 수 있습니다(법률 제17473호 부칙 제6조) — contract_date를 넣으면 반영")
    if four_homes and old_14 is not False:
        pending.append("1세대 4주택 이상이면서 법률 제16855호 부칙 제14조(종전 제8호)에 해당할 수 있는 경우 — 제11조제4항제2호(제8호를 쓰지 않음, 1천분의 40)와 부칙(종전 제8호, 1천분의 20) 중 어느 쪽인지로 두 금액이 갈림. "
                       "확인할 것: " + ("" if contract_date else "계약일이 2019.12.31. 이전인지, ")
                       + ("" if presale is not None or ordinary_purchase else "분양계약인지(분양계약이면 취득일이 2022.12.31. 이전이어야 함), ")
                       + "두 규정의 관계(조문 MCP·해석)")
    if surcharge_applies and contract_date is not None and select_rate("vat_acquisition.house_new_count_contract", contract_date) is None:
        advice.append("2020.8.12. 전에 매매계약(오피스텔 분양계약 포함)을 했으면 주택 수에 조합원입주권·주택분양권·오피스텔을 넣는 제13조의3제2호~제4호를 적용하지 않습니다(법률 제17473호 부칙 제7조) — house_count에 반영해 넣으세요.")
    if surcharge and surcharge_exception is None:
        pending.append("지방세법 시행령 제28조의2·제28조의5의 중과 제외 주택 및 일시적 2주택 해당 여부")
    special_pending = first_home and not childbirth and first_home_special is None and price * standard > first_cap * 10_000
    if special_pending:
        pending.append("지방세특례제한법 제36조의3제1항제1호의 생애최초 우대 주택 해당 여부")
    if childbirth and surcharge:
        pending.append("출산·양육 감면 자격과 지방세법 제13조의2 중과 적용의 관계")

    exempt = not over_85sqm if rural_exempt is None else rural_exempt
    relief_cap = max(
        (special_cap if first_home_special else first_cap) if first_home else 0,
        birth_cap if childbirth else 0,
    )
    # 출산·양육 감면과 중과가 함께 표시된 경우 조건부 금액만 제공한다.
    taxes = _taxes(price, standard, surcharge, 0 if childbirth and surcharge else relief_cap, rates, exempt, four_homes)
    alternatives = {}
    if surcharge_law and tier and contract_date is None and show_alternative:
        alternatives["2020.7.10. 이전 계약(종전 규정)인 경우"] = _taxes(price, standard, 0, relief_cap, rates, exempt, house_count >= 4)
    if old_14 is None:
        # 2019.12.31. 이전 계약이면 2020.7.10. 이전 계약이기도 하다 — 2020.8.12. 이후 취득에 주택이 있는 1세대면 부칙 제6조로 중과도 없음
        via_6 = surcharge_applies and house_count >= 2
        alt = (_taxes(price, 200, 0, relief_cap, rates, exempt) if via_6
               else _taxes(price, 200, surcharge, relief_cap, rates, exempt, four_homes))
        if via_6 and house_count >= 4:
            # 2019 계약 → 부칙 제6조로 종전 규정. 종전 규정 안에서 4주택 이상은 제11조제4항제2호(4%)와 부칙 제14조(종전 제8호 2%)가 부딪힘 — 두 금액을 함께
            alternatives["2019.12.31. 이전 계약 — 부칙 제6조 종전 규정 중 제11조제4항제2호(1천분의 40)인 경우"] = _taxes(price, 200, 0, relief_cap, rates, exempt, True)
            alternatives["2019.12.31. 이전 계약 — 부칙 제6조 종전 규정 중 부칙 제14조 종전 제8호(1천분의 20)인 경우"] = alt
            pending.append("2019.12.31. 이전 계약이고 1세대 4주택 이상이면 두 금액으로 갈림 — 2020.7.10. 이전 계약이고 계약금 증빙이 있으면 부칙 제6조로 중과 대신 종전 규정이 되고, "
                           "계약이 2019.12.31. 이전이면 법률 제16855호 부칙 제14조(종전 제8호, 1천분의 20)도 후보가 됨. 그때 제11조제4항제2호(4주택 이상은 제8호를 쓰지 않음, 1천분의 40)와 부칙 제14조 중 어느 쪽인지는 두 규정의 관계로 정해짐. "
                           "확인할 것: " + ("" if contract_date else "계약일·") + "계약금 증빙, " + ("" if presale is not None else "분양계약인지(분양계약이면 2022.12.31.까지 취득분, 매매계약이면 2020.3.31.까지라 이 취득은 부칙 제14조 해당 없음), ")
                           + "두 규정의 관계(조문 MCP·해석)")
        elif alt != taxes:
            alternatives["2019.12.31. 이전 계약(부칙 제14조 종전 1천분의 20" + (", 부칙 제6조 종전 규정" if via_6 else "") + ")인 경우"] = alt
        elif not four_homes:
            # 중과 등으로 종전 2%가 금액을 바꾸지 않으면 묻지 않는다
            pending = [x for x in pending if "법률 제16855호 부칙 제14조" not in x]
    if four_homes and old_14 is not False:
        alternatives["부칙 제14조로 종전 제8호(1천분의 20)를 적용하는 경우"] = _taxes(price, 200, 0, relief_cap, rates, exempt)
    if surcharge and (surcharge_exception is None or childbirth):
        alternatives["중과를 적용하지 않는 경우"] = _taxes(price, standard, 0, relief_cap, rates, exempt)
    if special_pending:
        alternatives["생애최초 우대 주택에 해당하는 경우"] = _taxes(price, standard, 0, special_cap, rates, exempt)

    nominal_due = (filing_start_date or acquisition_date) + timedelta(days=60)
    rolled = DL.roll(nominal_due)
    due = rolled["날짜"]
    if first_home or childbirth:
        advice.append("취득일 적용본의 감면 자격을 충족한다는 입력을 사용했습니다. 감면 후 추징 요건이 적용될 수 있습니다.")
    if registration_date is None:
        advice.append("신고기한 전에 등기를 신청하면 등기 신청서를 접수하는 날까지 신고·납부해야 합니다(지방세법 제20조제4항).")
    if rolled["표_밖_연도"]:
        advice.append(DL.outside_note(rolled["표_밖_연도"]))
    if rural_exempt is None:
        advice.append("농어촌특별세는 일반적인 85㎡ 기준으로 계산했습니다. 비수도권 비도시 읍·면의 100㎡ 기준과 부속토지 요건은 서민주택 해당 여부로 별도 입력할 수 있습니다.")
    due = min(due, registration_date) if registration_date else due
    result = {"상태": "판정 필요" if pending else "계산", "취득일": as_of,
              "신고기한": due.isoformat(), "60일_기준일": nominal_due.isoformat(), "안내": advice}
    if pending:
        assumption = ("중과 예외와 출산·양육 감면 미적용" if surcharge else "생애최초 일반 한도 적용" if special_pending
                      else "제11조제4항제2호(1천분의 40) 적용" if four_homes and old_14 else "경과조치(종전 규정) 미적용")
        result.update({"판정 필요": pending, "계산_가정": assumption,
                       "조건부_계산": taxes, "다른_조건의_계산": alternatives})
    else:
        result.update(taxes)
    return {"결과": result, "근거": [{"law_name": law, "article": article, "as_of": as_of}
                                  for law, article in _ARTICLES]}
