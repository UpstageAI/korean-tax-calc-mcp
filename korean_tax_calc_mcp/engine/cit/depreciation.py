"""감가상각 한도와 업무용승용차 비용, 수선비 즉시상각의제를 계산한다."""

import math
from dataclasses import dataclass
from fractions import Fraction

from .. import errors
from ..rate_table import rate_bounds, rate_rows
from ..calc import won
from ..exact import exact as _x
from ..exact import floor_won as _floor
from .rates import YEAR, months_in


def depreciation(assets):
    """개별 자산별 시부인(법인세법 제23조). assets={자산: (상각범위액, 회사계상액)} — 자산 간 상계 안 함."""
    rows = {k: c - r for k, (r, c) in assets.items()}
    return {"자산별": rows, "손금불산입(유보)": sum(v for v in rows.values() if v > 0)}


def depreciation_recover(prior_disallowed, limit, booked):
    """전기 부인누계는 당기 시인부족액 한도로 추인(시행령 제32조①)."""
    short = max(0, limit - booked)
    return {"추인(△유보)": min(prior_disallowed, short), "차기이월": prior_disallowed - min(prior_disallowed, short)}


# 법인세법 제27조의2③2호(법률 제22148호, 2026.12.22. 공포·2027.1.1. 시행) — 감가상각비(상당액) 연 한도.
#   부칙 제7조: 시행 전에 취득하거나 임차한 업무용승용차는 종전(800만원). 부동산임대업 주업 등 법인은 400만원(같은 조 ⑤, 종전과 같음).
_CAR_CAP_OLD, _CAR_CAP_REVISED = rate_rows("cit_expense.car_cap")
CAR_CAP_NEW_FROM = _CAR_CAP_REVISED.start
CAR_CAP_NEW = _CAR_CAP_REVISED.value


def car_depreciation_cap(acquired_on, vehicle_type):
    """취득·임차일과 차량 구분 → (연 한도, 설명). 2027.1.1. 전 취득·임차 차량은 종전 800만원."""
    if acquired_on < CAR_CAP_NEW_FROM:
        return _CAR_CAP_OLD.value, f"취득·임차일 {acquired_on.isoformat()} — 2027.1.1. 전 차량은 종전 800만원(법률 제22148호 부칙 제7조)"
    cap = CAR_CAP_NEW[vehicle_type]
    kind = "전기자동차·수소전기자동차 1,000만원(제27조의2③2호가목)" if cap == 10_000_000 else "그 밖의 업무용승용차 700만원(제27조의2③2호나목)"
    return cap, f"취득·임차일 {acquired_on.isoformat()} — 2027.1.1. 이후 취득·임차 차량: {kind}"


def business_car(year, upkeep, depreciation_amt, booked_depreciation, log_kept, business_ratio=None, months=12, rental_corp=False,
                 plate_ok=True, dep_cap=None):
    """업무용승용차(법인세법 제27조의2, 2016.1.1. 이후 개시 사업연도). 감가상각 5년 정액 강제.
    운행기록 작성: 업무사용비율 그대로. 미작성: min(1, 기준 ÷ 총비용) — 기준 2019 이전 1,000만·2020 이후 1,500만, 임대법인(2017~) 500만.
    plate_ok=False: 2024.1.1. 이후 지출분은 전용번호판 미부착 시 업무사용금액 0원(영 제50조의2④ 단서).
    dep_cap: 감가상각비 연 한도를 취득·임차일·차량 구분으로 고른 값(car_depreciation_cap) — None이면 연도표(800만원). 임대법인 400만원은 그대로."""
    y = YEAR[year]
    total = upkeep + depreciation_amt
    cap_key = "승용차_유지한도_임대" if rental_corp and "승용차_유지한도_임대" in y else "승용차_유지한도"
    ratio = business_ratio if log_kept else min(1, y[cap_key] * months / 12 / total)
    if not plate_ok and y.get("승용차_번호판요건"): ratio = 0
    out = {"업무사용비율": ratio, "감가상각 미계상 손금산입(유보)": depreciation_amt - booked_depreciation}
    out["유지비 손금불산입(상여)"] = won(upkeep * (1 - ratio))
    out["감가상각 사적사용 손금불산입(상여)"] = won(depreciation_amt * (1 - ratio))
    biz_dep = depreciation_amt * ratio
    cap = y["승용차_상각한도_임대" if rental_corp and "승용차_상각한도_임대" in y else "승용차_상각한도"]
    if dep_cap is not None and not (rental_corp and "승용차_상각한도_임대" in y):
        cap = dep_cap
    out["감가상각 한도초과(유보)"] = won(biz_dep - min(biz_dep, cap * months / 12))
    return out


# 영 제26조①·④, 제27조⑤·⑥, 제29조①·⑤: 2016~2026 계산 규칙 동일.
_PRODUCTION_METHODS = {
    "광업권": ("생산량비례법", "정액법"),
    "폐기물매립시설": ("생산량비례법", "정액법"),
    "광업용_유형자산": ("생산량비례법", "정률법", "정액법"),
}
_RATE_DEPRECIATION_METHODS = ("정액법", "정률법")
_DEPRECIATION_METHODS = (*_RATE_DEPRECIATION_METHODS, "생산량비례법")
_LIFE_CHANGE_LIMITS = {
    "부식마모": 50, "가동률증가": 50, "신기술": 50, "가동률감소": 50,
    "KIFRS최초": 25, "기준내용연수변경": 25,
}
# 사업연도가 아닌 신고·결정·경정일의 연도표. 대통령령 제36130호 부칙 제4조.
_MINE_REMAINING_UNITS_FROM = rate_bounds("cit_expense.mine_units")[0]      # 이날 이후 신고·결정·경정분. 시행령 제26조는 2027.1.1. 시행본에서 그대로


def _depreciation_error(field, problem):
    return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음", "문제": [problem], "필요 입력": [field]})


def _depreciation_changes(method, useful_life, method_change, life_change, fy_start):
    from ..calc_deadline import add_months
    from ..inputs import to_date

    method_detail = life_detail = None
    if method_change is not None:
        if not isinstance(method_change, dict):
            raise ValueError("method_change는 객체로 입력하세요")
        prior = method_change.get("prior_method")
        approved = method_change.get("approved", True)
        change_year = method_change.get("is_change_year", True)
        if prior not in _DEPRECIATION_METHODS or method not in _DEPRECIATION_METHODS:
            raise ValueError("method와 prior_method에 구체적인 상각방법이 필요합니다(영 제27조) — 다음 중 하나: " + ", ".join(_DEPRECIATION_METHODS))
        if type(approved) is not bool or type(change_year) is not bool:
            raise ValueError("approved와 is_change_year는 참·거짓으로 입력하세요")
        method_detail = {
            "변경전": prior, "변경후": method, "승인": approved, "변경연도": change_year,
            "적용조문": "법인세법 시행령 제27조" + (
                "⑤" if not approved else "⑥" + {"정액법": "1호", "정률법": "2호", "생산량비례법": "3호"}[method]
                if prior != method else "①"),
        }
        if not approved:
            method = prior

    if life_change is not None:
        if not isinstance(life_change, dict):
            raise ValueError("useful_life_change는 객체로 입력하세요")
        prior = life_change.get("prior_useful_life")
        approved = life_change.get("approved", True)
        if type(prior) is not int or prior < 1 or type(approved) is not bool:
            raise ValueError("prior_useful_life(양의 정수)와 approved(참·거짓)를 확인하세요")
        if type(useful_life) is not int or useful_life < 1:
            raise ValueError("변경 후 useful_life(양의 정수)가 필요합니다")
        life_detail = {"변경전": prior, "변경후": useful_life, "승인": approved, "법정범위": None}
        if approved:
            reason = life_change.get("reason")
            base = life_change.get("base_useful_life")
            book = life_change.get("book_useful_life")
            if reason is not None and reason not in _LIFE_CHANGE_LIMITS:
                raise ValueError("영 제29조①에 해당하는 내용연수 변경 사유가 필요합니다 — 다음 중 하나: " + ", ".join(_LIFE_CHANGE_LIMITS))
            for field, value in (("base_useful_life", base), ("book_useful_life", book)):
                if value is not None and (type(value) is not int or value < 1):
                    raise ValueError(f"{field}는 양의 정수로 입력하세요")
            if base is not None:
                if reason is None:
                    raise ValueError("base_useful_life와 함께 변경 사유 reason을 입력하세요")
                pct = _LIFE_CHANGE_LIMITS[reason]
                lower = _x(base) * (100 - pct) / 100
                upper = _x(base) * (100 + pct) / 100
                if not lower <= useful_life <= upper:
                    raise ValueError(f"변경 후 내용연수가 기준내용연수 ±{pct}% 범위 밖입니다(영 제29조①)")
                life_detail["법정범위"] = [float(lower), float(upper)]
            if reason in ("KIFRS최초", "기준내용연수변경") and useful_life < prior:
                if book is None:
                    raise ValueError("내용연수 단축 시 book_useful_life가 필요합니다(영 제29조①5·6호)")
                if reason == "기준내용연수변경" and base is None:
                    raise ValueError("결산내용연수 하한 판정에는 변경된 base_useful_life가 필요합니다(영 제29조①6호)")
                # 제6호 단서: 결산내용연수가 변경된 기준내용연수의 ±25% 안에 있는 경우에만 하한 적용.
                if (reason == "KIFRS최초" or lower <= book <= upper) and useful_life < book:
                    raise ValueError("변경 후 내용연수는 결산내용연수 이상이어야 합니다(영 제29조①5·6호)")
            prior_end = life_change.get("prior_change_fy_end")
            if prior_end is not None:
                earliest = add_months(to_date("prior_change_fy_end", prior_end), 36)
                if earliest > to_date("fy_start", fy_start):
                    raise ValueError("최초 변경 적용 사업연도 종료일부터 3년이 지나야 합니다(영 제29조⑤)")
                life_detail["재변경_가능일"] = earliest.isoformat()
        else:
            useful_life = prior
    return method, useful_life, method_detail, life_detail


def _changed_depreciation_base(change):
    base = change.get("change_year_tax_base")
    if type(base) is not int or base < 0:
        raise ValueError("후속 사업연도의 change_year_tax_base(0 이상 정수)가 필요합니다")
    return base


def _production_quantity(units, field, default=None, *, positive=False):
    value = units.get(field, default)
    if (type(value) not in (int, float) or (isinstance(value, float) and not math.isfinite(value))
            or value < 0 or (positive and value == 0)):
        raise ValueError(f"{field}에 {'양수' if positive else '0 이상의 수'}를 입력하세요")
    return value


def _production_depreciation(units, asset_class, change, converted, tax_action_date,
                             acquisition, opening, deemed_capex):
    from ..inputs import supported_year, to_date

    if not isinstance(units, dict):
        raise ValueError("생산량비례법에는 production_units 객체가 필요합니다")
    current = _production_quantity(units, "current_output")
    total = _production_quantity(units, "total_estimated", positive=True)
    cumulative = _production_quantity(units, "prior_cumulative_output", 0)
    inferred_basis = None
    if asset_class in _PRODUCTION_METHODS:
        inferred_basis = "폐기물매립시설" if asset_class == "폐기물매립시설" else "광구"
    change_year = converted and change.get("is_change_year", True)
    unit_basis = units.get("unit_basis")
    if unit_basis is None:
        unit_basis = inferred_basis
    if ((unit_basis is not None or not change_year) and unit_basis not in ("광구", "폐기물매립시설")
            or (inferred_basis and inferred_basis != unit_basis)):
        raise ValueError("자산 종류에 맞는 unit_basis(광구 또는 폐기물매립시설)가 필요합니다")

    revised = False
    if unit_basis == "광구" and not change_year:
        action = to_date("tax_action_date", tax_action_date)
        supported_year("tax_action_date", action, max_year=2027)
        revised = action >= _MINE_REMAINING_UNITS_FROM
    article = "법인세법 시행령 제26조②3호" + ("가목" if unit_basis == "광구" else "나목")
    if change_year or revised:
        base = opening
        denominator = _x(total) - _x(cumulative)
        source = "기초미상각"
        if change_year:
            article = "법인세법 시행령 제27조⑥3호"
        else:
            article += " (대통령령 제36130호 부칙 제4조)"
    elif converted:
        base = _changed_depreciation_base(change) + deemed_capex
        denominator = _x(_production_quantity(change, "change_year_remaining_estimated", positive=True))
        source = "변경연도"
        article = "법인세법 시행령 제27조⑥3호 (변경 시점 기준)"
    else:
        base, denominator, source = acquisition, _x(total), "취득가액"
    if denominator <= 0:
        raise ValueError("총채굴(매립)예정량은 기준일 전 누적 채굴(매립)량보다 커야 합니다")
    ratio = _x(current) / denominator
    detail = {
        "기준금액": base, "기준금액_구분": source, "당기생산량": current,
        "총예정량": total, "변경전_누적생산량": cumulative,
        "분모_기준예정량": int(denominator) if denominator.denominator == 1 else float(denominator),
        "적용조문": article,
    }
    return ratio, detail


@dataclass(frozen=True)
class _DepreciationMethod:
    실제방법: str
    방법변경: dict | None
    연수변경: dict | None
    방법전환: bool
    기타무형: bool
    생산량비례: bool
    무형자산_내용연수: int | None
    최종상각률: float | None


def _check_intangible_method(기타무형, fy_e, fy_s, 적용방법, rate, method, useful_life):
    # ── 기타 무형자산(영 제24조제1항제2호차목, 대통령령 제35350호 2025.2.28.) ──────────
    # 부칙 제6조: 제24조①2호·제26조①④·제28조①2호 개정규정은 "이 영 시행일이 속하는 사업연도에 감가상각하는 경우부터".
    # 신고: 제26조①9호 — 연 단위 신고 내용연수(기업회계기준 내용연수)에 따라 매 사업연도별 경과월수에 비례.
    # 무신고: 제26조④6호 — 5년 동안 매년 균등액. 내용연수범위(제28조①2호)·별표4 상각률은 적용하지 않음.
    if 기타무형:
        문제 = []
        if fy_e < rate_bounds("cit_expense.other_intangible")[0].isoformat():
            문제.append(errors.RangeProblem(f"사업연도 {fy_s}~{fy_e} — 영 제24조①2호차목(기타 무형자산)은 2025.2.28.이 속하는 사업연도부터(대통령령 제35350호 부칙 제6조). "
                      "그 전 사업연도에는 차목이 없어 감가상각자산 목록 밖 — 이 도구 범위 밖(확인 필요)"))
        if 적용방법 in ("정률법", "생산량비례법"):
            문제.append("기타 무형자산은 영 제26조①9호(신고 내용연수 경과월수 비례) 또는 ④6호(무신고 5년 균등)만 — method='정액법'(내용연수 신고) 또는 '무신고'")
        if rate is not None:
            문제.append("기타 무형자산은 별표4 상각률을 쓰지 않음 — rate 대신 useful_life(신고) 또는 method='무신고'")
        if method == "정액법" and (useful_life is None or useful_life < 1):
            문제.append("기타 무형자산 신고분은 useful_life에 연 단위로 신고한 내용연수(기업회계기준 내용연수, 1년 이상) 필요(영 제26조①9호)")
        if 문제:
            return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제, "필요 입력": ["기타 무형자산 적용 조건 확인"]})


def _resolve_depreciation_method(
    useful_life, rate, method, method_change, useful_life_change, fy_s, 판단_목록,
    asset_class, fy_e, in_service_date, 무신고_상각방법, 정액법만_허용, 상각률표
):
    try:
        적용방법, useful_life, 방법변경, 연수변경 = _depreciation_changes(
            method, useful_life, method_change, useful_life_change, fy_s)
    except (ValueError, TypeError, OverflowError) as exc:
        return _depreciation_error("method_change 또는 useful_life_change", errors.problem_text(exc))
    방법전환 = bool(방법변경 and 방법변경["승인"] and 방법변경["변경전"] != 적용방법)
    if 연수변경:
        판단_목록.append({"항목": "내용연수 변경", "결론": f"{useful_life}년 적용",
                          "근거": "법인세법 시행령 제29조①·⑤",
                          "이유": "변경 승인" if 연수변경["승인"] else "미승인으로 종전 내용연수 유지"})
        if not 연수변경["승인"]:
            rate = None

    기타무형 = asset_class == "기타무형자산"
    error = _check_intangible_method(기타무형, fy_e, fy_s, 적용방법, rate, method, useful_life)
    if error is not None:
        return error

    n = None
    # ── 상각 방법 결정 (무신고) ──────────────────────────────────────
    실제방법 = 적용방법
    if 기타무형:
        실제방법 = "정액법"
        n = useful_life if method == "정액법" else 5
        판단_목록.append({"항목": "상각방법(기타 무형자산)",
                          "결론": (f"신고 내용연수 {n}년(기업회계기준) — 매 사업연도별 경과월수에 비례: 취득가액 × 경과월수 ÷ ({n} × 12)"
                                   if method == "정액법" else "무신고 — 5년 동안 매년 균등액: 취득가액 ÷ 5"),
                          "근거": ("법인세법 시행령 제26조①9호" if method == "정액법" else "법인세법 시행령 제26조④6호")
                                  + "(대통령령 제35350호, 부칙 제6조: 2025.2.28.이 속하는 사업연도부터)",
                          "이유": "영 제24조①2호차목 무형자산 — 내용연수범위·별표4 상각률 미적용(영 제28조①2호)"})
        if method == "무신고" and in_service_date is not None and in_service_date > fy_s:
            # 영 제26조⑨(2025.2.28. 시행본): "제1항의 규정을 적용함에 있어서 사업연도 중에 취득하여 사업에 사용한 감가상각자산에 대한 상각범위액은
            # 사업에 사용한 날부터 당해 사업연도종료일까지의 월수에 따라 계산" — 자산 종류를 가리지 않는 문언이라 ④6호 균등액에도 적용.
            판단_목록.append({"항목": "사업연도 중 사용개시(무신고 기타 무형자산)",
                              "결론": "취득가액 ÷ 5의 균등액을 사업에 사용한 날부터 사업연도 종료일까지의 월수로 계산(1월 미만은 1월)",
                              "근거": "법인세법 시행령 제26조⑨·④6호",
                              "이유": "⑨은 '감가상각자산에 대한 상각범위액' 전체에 적용되는 문언. 이 경우를 직접 다룬 해석·판례는 없음"
                                      "(국세법령정보시스템 검색 '기타 무형자산 무신고 5년 균등 월할'·'시행령 제26조 제4항 제6호', 2026-11-15)"})
    elif method == "무신고":
        if asset_class is None:
            return _depreciation_error("asset_class", "무신고 시 asset_class 필요 (영 제26조④)")
        실제방법 = (_PRODUCTION_METHODS[asset_class][0] if asset_class in _PRODUCTION_METHODS
                  else 무신고_상각방법.get(asset_class))
        판단_목록.append({"항목": "상각방법(무신고)", "결론": f"무신고 → {asset_class} 법정방법 {실제방법} 적용",
                          "근거": "법인세법 시행령 제26조④", "이유": f"자산 구분 '{asset_class}'의 무신고 법정 상각방법"})
    else:
        판단_목록.append({"항목": "상각방법", "결론": f"신고방법 {실제방법} 적용",
                          "근거": "법인세법 제23조①", "이유": "신고한 상각방법"})

    허용방법 = _PRODUCTION_METHODS.get(asset_class, _RATE_DEPRECIATION_METHODS)
    if asset_class in 정액법만_허용 or 기타무형:
        허용방법 = ("정액법",)
    if (실제방법 not in 허용방법 or
            (방법변경 and (방법변경["변경전"] not in 허용방법 or 방법변경["변경후"] not in 허용방법))):
        return _depreciation_error("method, prior_method, asset_class",
                                   f"자산 구분 '{asset_class}'의 허용 상각방법: {', '.join(허용방법)}만 허용(영 제26조①)")
    if 방법변경:
        판단_목록.append({"항목": "상각방법 변경", "결론": f"{실제방법} 적용",
                          "근거": 방법변경["적용조문"],
                          "이유": "변경 승인" if 방법변경["승인"] else "미승인 임의 변경으로 종전 방법 유지"})
    생산량비례 = 실제방법 == "생산량비례법"
    if 생산량비례:
        useful_life = rate = None

    최종상각률 = None
    # ── 상각률 결정 ─────────────────────────────────────────────────
    표상각률 = None
    if 기타무형:
        최종상각률 = 1 / n          # 표시·엑셀용. 계산은 분수 1/n
        useful_life = None          # 별표4 조회 건너뜀
        rate = None
    useful_life_key = str(useful_life) if useful_life is not None else None
    if useful_life is not None:
        if useful_life_key not in 상각률표:
            return _depreciation_error("useful_life (2~60년)", f"내용연수 {useful_life}년 — 별표4 범위(2~60년) 벗어남")
        표상각률 = 상각률표[useful_life_key][실제방법]
        판단_목록.append({"항목": "상각률", "결론": f"별표4 {useful_life}년 {실제방법} 상각률 {표상각률:.4f}",
                          "근거": "법인세법 시행규칙 별표4", "이유": f"내용연수 {useful_life}년"})

    if rate is not None:
        if useful_life is not None and 표상각률 is not None:
            if abs(rate - 표상각률) > 1e-9:
                return _depreciation_error("rate 또는 useful_life 하나만으로 계산", f"rate({rate})와 별표4 상각률({표상각률}) 불일치")
            판단_목록.append({"항목": "상각률(직접 입력)", "결론": f"직접 입력 rate={rate} ≅ 별표4 {표상각률} (일치 확인)",
                              "근거": "법인세법 시행규칙 별표4", "이유": "useful_life와 rate 모두 주어짐"})
        최종상각률 = rate
    elif 표상각률 is not None:
        최종상각률 = 표상각률
    elif 기타무형 or 생산량비례:
        pass
    else:
        return _depreciation_error("useful_life 또는 rate", "useful_life 또는 rate 필요 — 상각률 미확정")
    return _DepreciationMethod(실제방법, 방법변경, 연수변경, 방법전환, 기타무형, 생산량비례, n, 최종상각률)


def _accumulated_depreciation(accumulated_dep_begin, accumulated_dep_end, booked_depreciation):
    # ── 기초/기말 감가상각누계액 ─────────────────────────────────────
    기초누계 = accumulated_dep_begin
    기말누계 = accumulated_dep_end
    if 기초누계 is None and 기말누계 is not None:
        기초누계 = 기말누계 - booked_depreciation
    elif 기초누계 is not None and 기말누계 is None:
        기말누계 = 기초누계 + booked_depreciation
    elif 기초누계 is not None and 기말누계 is not None:
        if 기초누계 + booked_depreciation != 기말누계:
            return _depreciation_error("accumulated_dep_begin 또는 accumulated_dep_end — 기초 또는 기말 감가상각누계액 (둘 다 주면 일치해야 함)", f"기초 누계({기초누계}) + 당기 감가상각비({booked_depreciation}) ≠ 기말 누계({기말누계})")
    else:
        return _depreciation_error("accumulated_dep_begin 또는 accumulated_dep_end — 기초 또는 기말 감가상각누계액", "accumulated_dep_begin 또는 accumulated_dep_end 필요")
    return 기초누계, 기말누계


def _deemed_capital_expenditure(
    repair_total, expensed_capex, 소액수선비_기준, prior_book_value, 수선비_장부가액_비율,
    periodic_repair, 판단_목록
):
    # ── 즉시상각의제 여부 판단 (영 제31조③) ──────────────────────
    당기즉시상각의제 = expensed_capex
    if repair_total is None:
        repair_total = expensed_capex

    소액기준충족 = repair_total < 소액수선비_기준
    장부가액5퍼센트충족 = (prior_book_value is not None
                            and prior_book_value > 0
                            and repair_total < prior_book_value * 수선비_장부가액_비율)
    주기적수선충족 = periodic_repair  # 3년 미만 주기적 수선

    # 수선비 총액이 소액수선비 기준 이상이고 주기적 수선도 아니며
    #   prior_book_value가 없으면 5% 기준을 판단할 수 없으므로 error
    if not 소액기준충족 and not 주기적수선충족 and prior_book_value is None:
        return _depreciation_error("prior_book_value — 직전 사업연도말 장부가액(수선비 5% 기준)", f"수선비 총액 {repair_total:,}원 >= 소액수선비 기준 {소액수선비_기준:,}원, "
                         f"prior_book_value 없음 — 수선비 5% 기준 판단 불가 (영 제31조③2호)")

    # 영 제31조③: 아래 중 하나라도 해당하면 즉시상각의제 아님(비용 처리 지출 그대로 손금)
    면제사유 = []
    if 소액기준충족:
        면제사유.append(f"수선비 총액 {repair_total:,}원 < 소액수선비 기준 {소액수선비_기준:,}원 (영 제31조③1호)")
    if prior_book_value is not None and prior_book_value > 0 and 장부가액5퍼센트충족:
        면제사유.append(f"수선비 총액 {repair_total:,}원 < 직전 장부가액 {prior_book_value:,}원의 5%({prior_book_value * 수선비_장부가액_비율:,.0f}원) 미만 (영 제31조③2호)")
    if 주기적수선충족:
        면제사유.append("3년 미만 주기적 수선 (영 제31조③3호)")

    if 면제사유:
        당기즉시상각의제 = 0
        판단_목록.append({"항목": "즉시상각의제 예외(영 제31조③)", "결론": "즉시상각의제 아님(비용 처리 지출 그대로 손금)",
                          "근거": "법인세법 시행령 제31조③", "이유": " · ".join(면제사유)})
    elif expensed_capex > 0:
        판단_목록.append({"항목": "즉시상각의제(법 제23조④2호, 영 제31조②)", "결론": f"즉시상각의제 해당 → 당기 즉시상각의제액 {당기즉시상각의제:,}원",
                          "근거": "법인세법 제23조④2호, 시행령 제31조②(③ 예외 해당 없음)", "이유": "비용 처리한 자본적 지출은 당기 감가상각비에 합산"})
    return 당기즉시상각의제


def _settle_depreciation(
    booked_depreciation, 당기즉시상각의제, 범위액, prior_disallowed, tax_exempt, acquisition_cost,
    기말누계
):
    # ── 회사계상액 ────────────────────────────────────────────────
    회사계상액 = booked_depreciation + 당기즉시상각의제

    # ── 상각부인액 / 시인부족액 ───────────────────────────────────
    상각부인액 = max(0, 회사계상액 - 범위액)
    시인부족액 = max(0, 범위액 - 회사계상액)

    # ── 전기부인액 추인 (영 제32조①) ─────────────────────────────
    전기부인추인 = 0
    if 시인부족액 > 0 and prior_disallowed > 0:
        전기부인추인 = min(시인부족액, prior_disallowed)

    # 추인 후 남은 시인부족액
    추인후시인부족 = 시인부족액 - 전기부인추인

    # ── 감가상각의제 (영 제30조, 감면법인) ───────────────────────
    감가상각의제액 = 0
    if tax_exempt and 추인후시인부족 > 0:
        감가상각의제액 = 추인후시인부족

    소멸시인부족 = 추인후시인부족 - 감가상각의제액

    # ── 기말 상각부인누계액 ───────────────────────────────────────
    # formula: prior_disallowed + 상각부인액 − 전기부인추인 − 감가상각의제 (max(0, …) 자르기 금지)
    기말부인누계 = prior_disallowed + 상각부인액 - 전기부인추인 - 감가상각의제액

    # ── 세무상 미상각잔액 (명세서 정의) ───────────────────────────
    # 기말_상각부인누계액 = prior_disallowed + 상각부인액 − 전기부인추인 − 감가상각의제 (자르기 금지)
    세무상미상각잔액 = acquisition_cost - 기말누계 + 기말부인누계
    # 원 미만 버림, 음수면 0
    세무상미상각잔액 = max(0, int(세무상미상각잔액))

    # ── 세무조정 구성 ────────────────────────────────────────────
    settlements = []
    if 상각부인액 > 0:
        settlements.append({"구분": "상각부인액", "조정": "손금불산입", "금액": 상각부인액, "소득처분": "유보"})
    if 전기부인추인 > 0:
        settlements.append({"구분": "전기 상각부인액 추인", "조정": "손금산입", "금액": 전기부인추인, "소득처분": "△유보"})
    if 감가상각의제액 > 0:
        settlements.append({"구분": "감가상각의제", "조정": "손금산입", "금액": 감가상각의제액, "소득처분": "△유보"})

    처분별 = {}
    for s in settlements:
        처분별[s["소득처분"]] = 처분별.get(s["소득처분"], 0) + s["금액"]
    처분별 = {k: v for k, v in 처분별.items() if v != 0}
    손금불산입 = sum(v for k, v in 처분별.items() if k != "△유보")
    결과 = {
        "세무조정": settlements,
        "소득처분별_합계": 처분별,
        "손금불산입_합계": 손금불산입,
        "상각범위액": 범위액,
        "회사계상액": 회사계상액,
        "상각부인액": 상각부인액,
        "시인부족액": 시인부족액,
        "전기부인액_추인": 전기부인추인,
        "감가상각의제": 감가상각의제액,
        "기말_상각부인누계액": 기말부인누계,
        "세무상_미상각잔액": 세무상미상각잔액,
    }
    return 결과, 소멸시인부족


@dataclass(frozen=True)
class _DepreciationLimit:
    범위액: int
    기준구분: str
    비망가액: Fraction
    정액기준: int | None
    정액상한: bool
    최종상각률: float
    생산량내역: dict | None


def _depreciation_limit(
    plan, 사용월수, acquisition_cost, 상각종료_비망가액, 기초세무상미상각, 세무상취득가액, production_units,
    asset_class, method_change, tax_action_date, 당기즉시상각의제, 판단_목록, 정률법_잔존가액_비율
):
    # ── 상각범위액 ─────────────────────────────────────────────────
    최종상각률 = plan.최종상각률
    월할계수 = _x(사용월수) / 12   # 분수로 계산(상각률 0.451 같은 곱의 부동소수 절사 오차 방지), 원 미만은 아래에서 버림

    비망가액 = min(_x(acquisition_cost) * _x(상각종료_비망가액["비율"]), 상각종료_비망가액["한도"])
    상각종료상한 = max(0, 기초세무상미상각 - 비망가액)
    정액기준 = 세무상취득가액 if plan.실제방법 == "정액법" else None
    기준구분 = "취득가액" if plan.실제방법 == "정액법" else "기초미상각"
    정액상한 = False
    생산량내역 = None
    if plan.생산량비례:
        try:
            ratio, 생산량내역 = _production_depreciation(
                production_units, asset_class, method_change, plan.방법전환, tax_action_date,
                세무상취득가액, 기초세무상미상각, 당기즉시상각의제)
        except (ValueError, TypeError, OverflowError) as exc:
            return _depreciation_error("production_units, tax_action_date 또는 method_change", errors.problem_text(exc))
        기준구분 = 생산량내역["기준금액_구분"]
        최종상각률 = float(ratio)
        범위액 = min(max(0, _x(생산량내역["기준금액"]) * ratio), 상각종료상한)
        판단_목록.append({"항목": "생산량비례법", "결론": f"{기준구분} 기준",
                          "근거": 생산량내역["적용조문"], "이유": "당기 생산량을 기준예정량으로 나눈 비율"})
    elif plan.기타무형:
        from fractions import Fraction as _F
        범위액 = max(0, _x(세무상취득가액) * _F(1, plan.무형자산_내용연수) * 월할계수)
        if 범위액 > max(0, 기초세무상미상각):   # 5년(신고 내용연수) 균등 — 누계가 취득가액을 넘지 않게 미상각잔액에서 멈춤
            범위액 = max(0, 기초세무상미상각)
            판단_목록.append({"항목": "상각범위액 상한", "결론": f"세무상 미상각잔액 {기초세무상미상각:,}원에서 멈춤",
                              "근거": "법인세법 시행령 제26조①9호·④6호", "이유": "균등 상각 누계는 취득가액 이내"})
    elif plan.실제방법 == "정액법":
        if plan.방법전환:
            if plan.방법변경["변경연도"]:
                정액기준, 기준구분 = 기초세무상미상각, "기초미상각"
            else:
                try:
                    정액기준 = _changed_depreciation_base(method_change) + 당기즉시상각의제
                except ValueError as exc:
                    return _depreciation_error("method_change.change_year_tax_base", errors.problem_text(exc))
                기준구분 = "변경연도"
        범위액 = max(0, _x(정액기준) * _x(최종상각률) * 월할계수)
        정액상한 = bool(plan.방법변경 or plan.연수변경 or 범위액 > 기초세무상미상각)
        if 정액상한:
            범위액 = min(범위액, 상각종료상한)
    else:  # 정률법 — 영 제26조⑥⑦: 잔존가액 5%를 미리 빼지 않음
        # 기본 상각범위액 = 기초 미상각잔액 × 상각률 × 월할 (잔존가액 차감 없음)
        기본범위액 = max(0, _x(기초세무상미상각) * _x(최종상각률) * 월할계수)
        # 미상각잔액 − 기본범위액 ≤ 취득가액×5% 가 처음 되는 해 → 잔존가액(5%) 가산 (영 제26조⑥)
        상각후잔액 = 기초세무상미상각 - 기본범위액
        # 미상각잔액 − 기본범위액 ≤ 취득가액×5% 이면 잔존가액(5%) 가산 (영 제26조⑥)
        if 상각후잔액 <= _x(acquisition_cost) * _x(정률법_잔존가액_비율):
            기본범위액 += _x(acquisition_cost) * _x(정률법_잔존가액_비율)
        # 상각범위액 상한 = 미상각잔액 − 비망가액 (영 제26조⑦)
        상한 = 기초세무상미상각 - 비망가액
        범위액 = max(0, min(기본범위액, 상한))

    범위액 = _floor(범위액)
    return _DepreciationLimit(범위액, 기준구분, 비망가액, 정액기준, 정액상한, 최종상각률, 생산량내역)


def depreciation_adjustment(year, method, acquisition_cost, booked_depreciation,
                            useful_life=None, rate=None, asset_class=None,
                            accumulated_dep_begin=None, accumulated_dep_end=None,
                            expensed_capex=0, repair_total=None, periodic_repair=False,
                            prior_book_value=None, prior_deemed_capex=0, prior_disallowed=0,
                            in_service_date=None, fy_start=None, fy_end=None, tax_exempt=False,
                            method_change=None, useful_life_change=None, production_units=None,
                            tax_action_date=None):
    """법인세 감가상각 시부인(법인세법 제23조, 시행령 제26조·제28조·제30조·제31조·제32조)."""
    from ... import vocab
    from ..inputs import is_impossible_ymd, supported_year, ymd_error

    prior_end = useful_life_change.get("prior_change_fy_end") if isinstance(useful_life_change, dict) else None
    for field, value in (("in_service_date", in_service_date), ("tax_action_date", tax_action_date),
                         ("useful_life_change.prior_change_fy_end", prior_end)):
        if is_impossible_ymd(value, allow_time=False):
            return _depreciation_error(field, ymd_error(field, value))
    try:
        supported_year("year", year, 2027)   # 제23조·영 제24조~제32조·규칙 별표가 2027.1.1. 시행본에서 그대로(engine/verified2027.py)
    except ValueError as exc:
        return _depreciation_error("year", errors.problem_text(exc))

    # ── 연도별 판단 규칙 ──────────────────────────────────────────────
    rule_data = vocab.rule("감가상각_시부인", year)
    상각률표 = rule_data["상각률표"]
    무신고_상각방법 = rule_data["무신고_상각방법"]
    정액법만_허용 = rule_data["정액법만_허용"]
    정률법_잔존가액_비율 = rule_data["정률법_잔존가액_비율"]
    상각종료_비망가액 = rule_data["상각종료_비망가액"]
    수선비_장부가액_비율 = rule_data["수선비_장부가액_비율"]
    소액수선비_기준 = rule_data["소액수선비_기준"]

    판단_목록 = []

    # ── 사업연도 기간 ──────────────────────────────────────────────────
    fy_s = fy_start or f"{year}-01-01"
    fy_e = fy_end or f"{year}-12-31"
    총월수 = months_in(fy_s, fy_e)
    if 총월수 != 12:
        return _depreciation_error("사업연도 12개월 확인", errors.RangeProblem(f"사업연도 월수가 {총월수}개월 — 12개월만 지원"))

    plan = _resolve_depreciation_method(
        useful_life, rate, method, method_change, useful_life_change, fy_s, 판단_목록,
        asset_class, fy_e, in_service_date, 무신고_상각방법, 정액법만_허용, 상각률표
    )
    if isinstance(plan, dict):
        return plan

    accumulated = _accumulated_depreciation(
        accumulated_dep_begin, accumulated_dep_end, booked_depreciation
    )
    if isinstance(accumulated, dict):
        return accumulated
    기초누계, 기말누계 = accumulated

    # ── 사용월수 ───────────────────────────────────────────────────
    사용월수 = 총월수
    if plan.생산량비례:
        판단_목록.append({"항목": "월할", "결론": "월할 미적용", "근거": "법인세법 시행령 제26조②3호",
                          "이유": "사업연도의 실제 채굴량·매립량을 사용"})
    elif in_service_date is not None:
        사용개시일 = in_service_date if in_service_date > fy_s else fy_s
        사용월수 = months_in(사용개시일, fy_e)
        판단_목록.append({"항목": "사용월수(월할)", "결론": f"{사용월수}개월 (사용개시일 {사용개시일} ~ 사업연도 종료 {fy_e})",
                          "근거": "법인세법 시행령 제26조⑨·제28조④", "이유": "사업연도 중 취득·사용개시"})

    repair = _deemed_capital_expenditure(
        repair_total, expensed_capex, 소액수선비_기준, prior_book_value, 수선비_장부가액_비율,
        periodic_repair, 판단_목록
    )
    if isinstance(repair, dict):
        return repair
    당기즉시상각의제 = repair

    # ── 세무상 취득가액 / 기초 미상각잔액 ──────────────────────────
    세무상취득가액 = acquisition_cost + prior_deemed_capex + 당기즉시상각의제

    # 기초 세무상 미상각잔액 (정률법)
    기초세무상미상각 = acquisition_cost - 기초누계 + prior_disallowed + 당기즉시상각의제

    limit = _depreciation_limit(
        plan, 사용월수, acquisition_cost, 상각종료_비망가액, 기초세무상미상각, 세무상취득가액, production_units,
        asset_class, method_change, tax_action_date, 당기즉시상각의제, 판단_목록, 정률법_잔존가액_비율
    )
    if isinstance(limit, dict):
        return limit

    결과, 소멸시인부족 = _settle_depreciation(
        booked_depreciation, 당기즉시상각의제, limit.범위액, prior_disallowed, tax_exempt, acquisition_cost,
        기말누계
    )

    # ── 계산 근거 판단 ──────────────────────────────────────────
    if plan.방법변경:
        plan.방법변경["기준금액_구분"] = limit.기준구분
    계산_근거 = []
    계산_근거.append({"항목": f"상각범위액({plan.실제방법})",
                      "금액": limit.범위액,
                      "산식": (f"({세무상취득가액:,}) × 1/{plan.무형자산_내용연수} × {사용월수}/{12} (기타 무형자산)" if plan.기타무형 else
                               f"기준금액 {limit.생산량내역['기준금액']:,} × {limit.생산량내역['당기생산량']} ÷ {limit.생산량내역['분모_기준예정량']} (비망가액 상한 적용)"
                               if plan.생산량비례 else
                               f"({limit.정액기준:,}) × {limit.최종상각률} × {사용월수}/{12}"
                               if plan.실제방법 == "정액법" else
                               f"기초 미상각잔액 {기초세무상미상각:,} × 상각률 {limit.최종상각률} × {사용월수}/{12} (잔존가액 5% 사전차감 없음, 상각 종료 시 비망가액 적용, 영 제26조⑥⑦)")})

    # ── 결과 조립 ────────────────────────────────────────────────
    계산 = {
        "상각방법": plan.실제방법,
        "상각방법_변경": plan.방법변경,
        "내용연수_변경": plan.연수변경,
        "정액법_적용기준액": limit.정액기준,
        "정액법_상각종료_상한적용": limit.정액상한,
        "생산량비례_내역": limit.생산량내역,
        "비망가액": float(limit.비망가액),
        "정률법_잔존가액": float(_x(acquisition_cost) * _x(정률법_잔존가액_비율)),
        "상각률": limit.최종상각률,
        "사용월수": 사용월수,
        "즉시상각의제액": 당기즉시상각의제,
        "세무상 취득가액": 세무상취득가액,
        "기초 미상각잔액(즉시상각의제 포함)": 기초세무상미상각,
        "기초 감가상각누계액": 기초누계,
        "기말 감가상각누계액": 기말누계,
        "소멸 시인부족액": 소멸시인부족,
    }
    return {"결과": 결과, "계산": 계산, "판단": 판단_목록, "산식": 계산_근거}


def reverse_deemed_repair(year, method, acquisition_cost, booked_depreciation,
                          observed_disallowed, prior_book_value, periodic_repair=False, **options):
    """비용 처리한 자본적 성격의 수선비 전액이 해당 자산의 당기 수선비 총액인 경우."""
    from bisect import bisect_left, bisect_right

    if min(acquisition_cost, booked_depreciation, observed_disallowed, prior_book_value) < 0:
        raise ValueError("금액은 0원 이상")

    def forward(repair):
        return depreciation_adjustment(
            year, method, acquisition_cost, booked_depreciation,
            expensed_capex=repair, prior_book_value=prior_book_value,
            periodic_repair=periodic_repair, **options,
        )

    baseline = forward(0)
    if "error" in baseline:
        return baseline
    if not 0 < baseline["계산"]["상각률"] < 1:
        raise ValueError("수선비 역산에는 0 초과 1 미만 상각률 필요")

    def disallowed(repair):
        return forward(repair)["결과"]["상각부인액"]

    if baseline["결과"]["상각부인액"] > observed_disallowed:
        lowest = highest = None
    elif periodic_repair:
        lowest, highest = (0, None) if baseline["결과"]["상각부인액"] == observed_disallowed else (None, None)
    else:
        # 두 상각방법 모두 상각범위액의 증가폭은 수선비 증가폭 이하이다.
        # 정률법 잔존가액 가산이 끝나는 경계에서는 상각부인액이 위로 뛸 수 있다.
        upper = max(1, observed_disallowed)
        while disallowed(upper) <= observed_disallowed:
            upper *= 2
        candidates = range(upper + 1)
        lowest = bisect_left(candidates, observed_disallowed, key=disallowed)
        highest = bisect_right(candidates, observed_disallowed, key=disallowed) - 1
        if highest < lowest:
            lowest = highest = None

    status = "해 없음" if lowest is None else "금액 확정" if lowest == highest else "복수 가능"
    result = {"판정": status, "수선비": lowest if status == "금액 확정" else None,
              "가능_최소": lowest, "가능_최대": highest}
    if status == "금액 확정":
        check = forward(lowest)
        result.update(즉시상각의제액=check["계산"]["즉시상각의제액"],
                      상각범위액=check["결과"]["상각범위액"],
                      상각부인액=check["결과"]["상각부인액"])
    citation = ("법인세법 제23조①, 시행령 제26조②·⑥·⑦·⑨·제31조①~③" if year < 2019
                else "법인세법 제23조①·④2호, 시행령 제26조②·⑥·⑦·⑨·제31조②·③")
    return {"결과": result, "근거": f"{citation} ({year}년 사업연도)"}
