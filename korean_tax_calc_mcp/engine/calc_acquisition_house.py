"""개인의 주택 유상취득에 적용하는 취득세와 부가세."""
from datetime import date, timedelta
from fractions import Fraction

from . import calc_deadline as DL

# 지방세법 제11조·제13조의2·제151조, 농어촌특별세법 제5조.
# 검증한 적용 구간의 시작일과 표준세율(만분율).
_RATE_TABLE = {
    date(2025, 1, 1): {
        "low_price": 600_000_000, "high_price": 900_000_000,
        "low_rate": 100, "high_rate": 300, "other_real_estate": 400,
        "surcharge_base": 200, "rural_base": 200,
    },
}
# 지방세특례제한법 제36조의3·제36조의5. 한도는 두 적용본에서 같고,
# 법률 제21309호 부칙 제1조·제5조·제6조에 따라 2026-01-01부터 자격 요건이 달라진다.
# 자격은 적용본을 확인한 입력을 받는다.
_RELIEF_TABLE = {
    date(2025, 1, 1): (1_200_000_000, 2_000_000, 3_000_000, 5_000_000),
    date(2026, 1, 1): (1_200_000_000, 2_000_000, 3_000_000, 5_000_000),
}
_LAST_DATE = date(2028, 12, 31)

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


def _taxes(price, standard, surcharge, relief_cap, rates, rural_exempt):
    rate = rates["other_real_estate"] + surcharge if surcharge else standard
    gross = Fraction(price * rate, 10_000)
    relief = min(Fraction(price * standard, 10_000), Fraction(relief_cap))
    if surcharge:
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
):
    if acquisition_type != "개인 주택 매매":
        return {"결과": {"상태": "지원하지 않음", "유형": acquisition_type}, "근거": _UNSUPPORTED[acquisition_type]}
    if acquisition_date is None or price is None or adjusted_area is None or house_count is None or over_85sqm is None:
        return {"결과": {"상태": "입력 필요", "안내": "취득일, 취득가액, 조정대상지역 여부, 취득 후 세대 주택 수, 85㎡ 초과 여부를 입력하세요."}}
    as_of = acquisition_date.isoformat()
    if not min(_RATE_TABLE) <= acquisition_date <= _LAST_DATE:
        return {"결과": {"상태": "지원하지 않음", "취득일": as_of, "안내": "2025~2028년 취득분 적용표를 제공합니다."}}
    if filing_start_date is not None and not acquisition_date <= filing_start_date < date.max - timedelta(days=67):
        return {"결과": {"상태": "입력 확인", "안내": "취득일 이후의 유효한 신고기한 기산일을 입력하세요."}}
    if registration_date is not None and registration_date < acquisition_date:
        return {"결과": {"상태": "입력 확인", "안내": "등기 신청일은 취득일 이후여야 합니다."}}
    rates = _RATE_TABLE[max(d for d in _RATE_TABLE if d <= acquisition_date)]
    relief_start = max(d for d in _RELIEF_TABLE if d <= acquisition_date)
    relief_price, first_cap, special_cap, birth_cap = _RELIEF_TABLE[relief_start]
    standard = rates["low_rate"]
    if price > rates["high_price"]:
        standard = rates["high_rate"]
    elif price > rates["low_price"]:
        # 제11조제1항제8호나목의 소수 넷째 자리까지 반올림. 세율을 만분율로 유지한다.
        standard = int(Fraction(price * 2, 3_000_000) - 300 + Fraction(1, 2))

    first_home = first_home_eligible and price <= relief_price
    childbirth = childbirth_eligible and price <= relief_price
    tier = min(max(house_count - (1 if adjusted_area else 2), 0), 2)
    surcharge = tier * 2 * rates["surcharge_base"]
    if first_home or surcharge_exception is True:
        surcharge = 0
    pending = []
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
    taxes = _taxes(price, standard, surcharge, 0 if childbirth and surcharge else relief_cap, rates, exempt)
    alternatives = {}
    if surcharge and (surcharge_exception is None or childbirth):
        alternatives["중과를 적용하지 않는 경우"] = _taxes(price, standard, 0, relief_cap, rates, exempt)
    if special_pending:
        alternatives["생애최초 우대 주택에 해당하는 경우"] = _taxes(price, standard, 0, special_cap, rates, exempt)

    nominal_due = (filing_start_date or acquisition_date) + timedelta(days=60)
    rolled = DL.roll(nominal_due)
    due = rolled["날짜"]
    advice = []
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
        assumption = "중과 예외와 출산·양육 감면 미적용" if surcharge else "생애최초 일반 한도 적용"
        result.update({"판정 필요": pending, "계산_가정": assumption,
                       "조건부_계산": taxes, "다른_조건의_계산": alternatives})
    else:
        result.update(taxes)
    return {"결과": result, "근거": [{"law_name": law, "article": article, "as_of": as_of}
                                  for law, article in _ARTICLES]}
