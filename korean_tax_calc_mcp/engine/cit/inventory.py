"""법인세 신고에 적용할 재고자산 평가방법과 전기·당기 유보 조정을 계산한다."""
from datetime import date

from .. import errors
from ..rate_table import rate_bounds
from ..errors import input_error
from ..periods import month_end_months_later, same_day_months_later
from .rates import months_in

# ── 재고자산 평가 세무조정 ──────────────────────────────────────
_METHOD_LITERALS = ("개별법", "선입선출법", "후입선출법", "총평균법", "이동평균법", "매출가격환원법")
_CATEGORY_LITERALS = ("제품·상품", "반제품·재공품", "원재료", "저장품", "매매목적부동산")


def _date_sub_months(dt, months):
    """날짜에서 months 개월을 뺀 날짜(일은 그대로, 월만 차감). 그 달에 해당일이 없으면 말일."""
    return same_day_months_later(dt, -months)


_date_add_months_last = month_end_months_later   # dt + months 개월 후 그 달의 말일


def _inventory_input_problems(items):
    problems = []
    if not isinstance(items, list) or not items:
        problems.append("items가 비어 있음")
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            problems.append(f"항목 {i+1}: {{키: 값}} 꼴의 객체로 넣으세요")
            continue
        cat = it.get("category")
        if cat not in _CATEGORY_LITERALS:
            problems.append(f"항목 {i+1}: category='{cat}' 허용값 아님 "
                            f"({_CATEGORY_LITERALS})")
        rm = it.get("reported_method")
        if rm not in _METHOD_LITERALS + ("무신고",):
            problems.append(f"항목 {i+1}: reported_method='{rm}' 허용값 아님")
        if rm == "무신고" and it.get("reported_lcm") is True:
            problems.append(f"항목 {i+1}: reported_method='무신고'인데 reported_lcm=True")
        um = it.get("used_method")
        if um not in _METHOD_LITERALS:
            problems.append(f"항목 {i+1}: used_method='{um}' 허용값 아님 "
                            f"({_METHOD_LITERALS})")
        cr = it.get("change_report")
        if cr is not None:
            if not isinstance(cr, dict):
                problems.append(f"항목 {i+1}: change_report — {{method: 신고한 평가방법, filed_on: 신고일(YYYY-MM-DD)}} 꼴의 객체로 넣으세요")
            else:
                cm = cr.get("method")
                if cm not in _METHOD_LITERALS:
                    problems.append(f"항목 {i+1}: change_report.method='{cm}' 허용값 아님")
                fo = cr.get("filed_on")
                if not isinstance(fo, str):
                    problems.append(f"항목 {i+1}: change_report.filed_on 형식 오류")
                else:
                    try:
                        date.fromisoformat(fo)
                    except Exception:
                        problems.append(f"항목 {i+1}: change_report.filed_on='{fo}' 형식 오류")
        bv = it.get("book_value")
        if isinstance(bv, bool) or not isinstance(bv, int) or bv < 0:
            problems.append(f"항목 {i+1}: book_value={bv!r} — 0 이상의 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")
        vals = it.get("valuations")
        if not isinstance(vals, dict):
            problems.append(f"항목 {i+1}: valuations — 평가방법별 금액(원)을 {{평가방법: 금액}} 꼴의 객체로 넣으세요(예: 총평균법 1000000, 시가 900000)")
        pa = it.get("prior_adjustment")
        if pa is not None and (isinstance(pa, bool) or not isinstance(pa, int)):
            problems.append(f"항목 {i+1}: prior_adjustment={pa!r} — 원 단위 정수로 넣으세요(손실·감소는 음수, 예: -1500000)")
    return problems


def _unfiled_valuation(is_realestate, vals, 재고구분, 판정):
    # 무신고 판정 (위 (가)에서 처리)
    세법상방법 = "개별법" if is_realestate else "선입선출법"
    key = 세법상방법
    if key not in vals:
        return input_error(f"{재고구분}: 무신고 판정에 필요한 valuations['{key}'] 없음")
    세법상평가액 = vals[key]
    근거 = "법인세법 시행령 제74조④1호"
    if 판정 == "기한후신고(무신고 준용)":
        근거 = "법인세법 시행령 제74조④1호·⑤"
    이유 = f"신고 없음 → {세법상방법} (영 제74조④1호)"
    return 세법상방법, 세법상평가액, 근거, 이유


def _initial_inventory_method(rm, cr, new_corp, first_deadline, change_deadline):
    if rm != "무신고":
        return None
    if not isinstance(cr, dict):
        return "무신고"
    try:
        fo_date = date.fromisoformat(cr.get("filed_on", ""))
    except Exception:
        return "무신고"
    deadline = first_deadline if new_corp else change_deadline
    if fo_date <= deadline and cr and cr.get("method") in _METHOD_LITERALS:
        return None
    return "기한후신고(무신고 준용)"


def _reported_inventory_value(eff_method, eff_lcm, vals, 재고구분):
    if eff_lcm:
        if "시가" not in vals:
            return input_error(f"{재고구분}: 저가법 판정에 필요한 valuations['시가'] 없음")
        세법상평가액 = min(vals[eff_method], vals["시가"])
        이유 = f"신고({eff_method}·저가법)대로 평가, min({eff_method} {vals[eff_method]:,}원, 시가 {vals['시가']:,}원) = {세법상평가액:,}원"
    else:
        if eff_method not in vals:
            return input_error(f"{재고구분}: 신고 방법 판정에 필요한 valuations['{eff_method}'] 없음")
        세법상평가액 = vals[eff_method]
        이유 = f"신고({eff_method})대로 평가"
    return 세법상평가액, 이유


def _reported_inventory_method(rm, rlcm, cr, change_deadline, vals, 재고구분):
    # 유효 신고 방법 결정 (변경신고 반영)
    is_late = False
    eff_method = rm
    eff_lcm = rlcm
    if cr is not None and isinstance(cr, dict):
        try:
            fo_date = date.fromisoformat(cr.get("filed_on", ""))
            if fo_date <= change_deadline:
                eff_method = cr.get("method", rm)
                eff_lcm = cr.get("lcm", rlcm)
                if cr.get("method") == rm and cr.get("lcm", rlcm) == rlcm:
                    판정 = "신고방법"
                else:
                    판정 = "변경신고(기한 내)"
            else:
                eff_method = cr.get("method", rm)
                eff_lcm = cr.get("lcm", rlcm)
                판정 = "기한후변경신고(임의변경)"
                is_late = True
        except Exception:
            eff_method = cr.get("method", rm) if cr else rm
            eff_lcm = cr.get("lcm", rlcm) if cr else rlcm
            판정 = "신고방법"
    else:
        eff_method = rm
        eff_lcm = rlcm
        판정 = "신고방법"
        # 세방법·평가액 결정 (신고방법과 같음)
        valuation = _reported_inventory_value(eff_method, eff_lcm, vals, 재고구분)
        if isinstance(valuation, dict):
            return valuation
    return 판정, eff_method, eff_lcm, is_late


def _value_reported_inventory(
    판정, eff_method, is_realestate, vals, 재고구분, um, eff_lcm, ulcm, is_late, rm
):
    # ── 세법상 방법·평가액 결정 ────────────────────────────────────────
    if eff_method is None:
        valuation = _unfiled_valuation(is_realestate, vals, 재고구분, 판정)
        if isinstance(valuation, dict):
            return valuation
        세법상방법, 세법상평가액, 근거, 이유 = valuation
    elif eff_method == um and eff_lcm == ulcm and not is_late:
        valuation = _reported_inventory_value(eff_method, eff_lcm, vals, 재고구분)
        if isinstance(valuation, dict):
            return valuation
        세법상평가액, 이유 = valuation
        세법상방법 = eff_method
        근거 = "법인세법 시행령 제74조①·③"
    elif (eff_method == um) and (eff_lcm == ulcm):
        # 신고한 방법대로 평가 → 신고 방법 적용
        세법상방법 = eff_method
        if eff_lcm:
            if "시가" not in vals:
                return input_error(f"{재고구분}: 저가법 판정에 필요한 valuations['시가'] 없음")
            old_rm_val = vals.get(rm, 0)
            eff_val_new = min(vals[eff_method], vals["시가"])
            세법상평가액 = max(old_rm_val, eff_val_new)
            이유 = (f"기한 후 변경신고({eff_method}·저가법)대로 평가 → "
                    f"영 제74조④3호·⑤ max(종전{rm} {old_rm_val:,}원, {eff_method} {eff_val_new:,}원) = {세법상평가액:,}원")
        else:
            if eff_method not in vals:
                return input_error(f"{재고구분}: 신고 방법 판정에 필요한 valuations['{eff_method}'] 없음")
            old_rm_val = vals.get(rm, 0)
            eff_val_new = vals[eff_method]
            세법상평가액 = max(old_rm_val, eff_val_new)
            이유 = (f"기한 후 변경신고({eff_method})대로 평가 → "
                    f"영 제74조④3호·⑤ max(종전{rm} {old_rm_val:,}원, {eff_method} {eff_val_new:,}원) = {세법상평가액:,}원")
        근거 = "법인세법 시행령 제74조①·③"
    else:
        # 임의변경 → max(선입선출법(부동산 개별법), 유효 신고 방법 평가액)
        ref_method = "개별법" if is_realestate else "선입선출법"
        if ref_method not in vals:
            return input_error(f"{재고구분}: 임의변경 판정에 필요한 valuations['{ref_method}'] 없음")
        ref_val = vals[ref_method]
        if eff_lcm:
            if "시가" not in vals:
                return input_error(f"{재고구분}: 임의변경·저가법 판정에 필요한 valuations['시가'] 없음")
            eff_val = min(vals[eff_method], vals["시가"])
        else:
            eff_val = vals[eff_method]
        세법상평가액 = max(ref_val, eff_val)
        세법상방법 = eff_method
        if 판정 == "기한후변경신고(임의변경)":
            이유 = (f"회사 평가({um}{'+저가' if ulcm else ''}) ≠ 유효 신고({eff_method}{'+저가' if eff_lcm else ''}) → "
                    f"영 제74조④3호·⑤ max({ref_method} {ref_val:,}원, {eff_method} {eff_val:,}원) = {세법상평가액:,}원")
        else:
            판정 = "임의변경"
            이유 = (f"회사 평가({um}{'+저가' if ulcm else ''}) ≠ 유효 신고({eff_method}{'+저가' if eff_lcm else ''}) → "
                    f"영 제74조④2호 단서 max({ref_method} {ref_val:,}원, {eff_method} {eff_val:,}원) = {세법상평가액:,}원")
        근거 = "법인세법 시행령 제74조④2·3호 단서"
    return 판정, 세법상방법, 세법상평가액, 근거, 이유


def _inventory_item_valuation(item, new_corp, first_deadline, change_deadline):
    cat = item["category"]
    name = item.get("name", "")
    재고구분 = name if name else cat
    rm = item["reported_method"]
    rlcm = item.get("reported_lcm", False)
    um = item["used_method"]
    ulcm = item.get("used_lcm", False)
    cr = item.get("change_report")
    bv = item["book_value"]
    vals = item["valuations"]

    is_realestate = (cat == "매매목적부동산")

    판정 = _initial_inventory_method(rm, cr, new_corp, first_deadline, change_deadline)

    # ── (나) 신고된 방법대로 평가했는지 판정 ──────────────────────────────
    if 판정 is None:
        filing = _reported_inventory_method(rm, rlcm, cr, change_deadline, vals, 재고구분)
        if isinstance(filing, dict):
            return filing
        판정, eff_method, eff_lcm, is_late = filing

        valuation = _value_reported_inventory(
            판정, eff_method, is_realestate, vals, 재고구분, um, eff_lcm, ulcm, is_late, rm
        )
        if isinstance(valuation, dict):
            return valuation
        판정, 세법상방법, 세법상평가액, 근거, 이유 = valuation
    else:
        valuation = _unfiled_valuation(is_realestate, vals, 재고구분, 판정)
        if isinstance(valuation, dict):
            return valuation
        세법상방법, 세법상평가액, 근거, 이유 = valuation
    # ── 조정액 계산 ───────────────────────────────────────────────────────
    조정액 = 세법상평가액 - bv

    # 구분별 결과
    return {
        "재고구분": 재고구분,
        "판정": 판정 if 판정 else "신고방법",
        "세법상_방법": 세법상방법,
        "세법상_평가액": 세법상평가액,
        "회사_평가액": bv,
        "조정액": 조정액,
        "이유": 이유,
        "근거": 근거,
    }


def _reverse_inventory_reserves(익금합계, 손금합계, items):
    # ── 전기 유보 추인 (세무조정 목록 앞쪽에 추가) ───────────────────────────
    추인목록 = []
    for item in items:
        prior = item.get("prior_adjustment", 0)
        if prior == 0:
            continue
        cat = item["category"]
        name = item.get("name", "")
        재고구분 = name if name else cat
        if prior > 0:
            추인목록.append({
                "재고구분": 재고구분,
                "구분": "전기 재고자산평가감 추인",
                "조정": "손금산입",
                "금액": prior,
                "소득처분": "△유보",
                "근거": "법인세법 시행령 제74조(전기 유보 추인)",
                "이유": f"전기말 재고자산 평가 유보 {prior:,}원 전액 추인(당기 출고 간주)",
            })
            손금합계 += prior
        else:
            추인목록.append({
                "재고구분": 재고구분,
                "구분": "전기 재고자산평가증 추인",
                "조정": "익금산입",
                "금액": -prior,
                "소득처분": "유보",
                "근거": "법인세법 시행령 제74조(전기 유보 추인)",
                "이유": f"전기말 재고자산 평가 유보 {prior:,}원 전액 추인(당기 출고 간주)",
            })
            익금합계 += -prior
    return 추인목록, 익금합계, 손금합계


def inventory_valuation_adjustment(
    year: int,
    items: list,
    fy_start: str | None = None,
    fy_end: str | None = None,
    new_corp: bool = False,
) -> dict:
    """재고자산 평가 세무조정(세법상 평가방법 결정·평가차 유보). 근거: 법인세법 제42조, 시행령 제73조·제74조.

    입력:
      year — 사업연도 개시 연도(2016~2027)
      fy_start/fy_end — 사업연도 개시일·종료일(YYYY-MM-DD). 생략 시 year-01-01/year-12-31
      new_corp — 설립(수익사업 개시) 첫 사업연도인지 (최초 신고기한 적용)
      items — [{'category': '제품·상품'|..., 'name'?, 'reported_method': ...,
                'reported_lcm'?, 'used_method': ..., 'used_lcm'?,
                'change_report'?: {method, lcm?, filed_on}, 'book_value': int,
                'valuations': {방법별: int, 시가?}, 'prior_adjustment'?: int}]
    """
    # ── 입력 검사 ──────────────────────────────────────────────────────────
    first, last = rate_bounds("cit.inventory_years")
    if not (first <= year <= last):   # 2027: 제42조·영 제73조·제74조가 2027.1.1. 시행본에서 그대로
        return input_error(f"year={year}은(는) 2016~2027 범위를 벗어남", kind=errors.year_kind(year))

    if fy_start is None:
        fy_start = f"{year}-01-01"
    if fy_end is None:
        fy_end = f"{year}-12-31"

    fy_s = date.fromisoformat(fy_start)
    fy_e = date.fromisoformat(fy_end)
    if fy_s > fy_e:
        return input_error(f"사업연도 시작일({fy_start})이 종료일({fy_end})보다 늦음")
    mos = months_in(fy_start, fy_end)
    if mos > 12:
        return input_error(f"사업연도가 {mos}개월로 12개월 초과")

    problems = _inventory_input_problems(items)

    if problems:
        return errors.input_error(*problems)


    # ── 기한 계산 ──────────────────────────────────────────────────────────
    if fy_e.month == 12 and fy_e.day == 31:
        change_deadline = date(fy_e.year, 9, 30)
    elif fy_e.month == 3 and fy_e.day == 31:
        change_deadline = date(fy_e.year - 1, 12, 31)
    else:
        change_deadline = _date_sub_months(fy_e, 3)

    if new_corp:
        first_deadline = _date_add_months_last(fy_e, 3)
    else:
        first_deadline = None

    change_dl_str = change_deadline.isoformat()
    first_dl_str = first_deadline.isoformat() if first_deadline else None

    # ── 구분별 계산 ──────────────────────────────────────────────────────────
    정산 = []
    구분별 = []
    익금합계 = 0
    손금합계 = 0

    for item in items:
        valuation = _inventory_item_valuation(item, new_corp, first_deadline, change_deadline)
        if "error" in valuation:
            return valuation
        구분별.append(valuation)
        조정액 = valuation["조정액"]
        재고구분, 근거, 이유 = valuation["재고구분"], valuation["근거"], valuation["이유"]

        # 세무조정 항목 구성
        if 조정액 > 0:
            정산.append({
                "재고구분": 재고구분,
                "구분": "재고자산평가감",
                "조정": "익금산입",
                "금액": 조정액,
                "소득처분": "유보",
                "근거": 근거,
                "이유": 이유,
            })
            익금합계 += 조정액
        elif 조정액 < 0:
            정산.append({
                "재고구분": 재고구분,
                "구분": "재고자산평가증",
                "조정": "손금산입",
                "금액": -조정액,
                "소득처분": "△유보",
                "근거": 근거,
                "이유": 이유,
            })
            손금합계 += -조정액

    추인목록, 익금합계, 손금합계 = _reverse_inventory_reserves(익금합계, 손금합계, items)

    정산 = 추인목록 + 정산
    순조정액 = 익금합계 - 손금합계

    # ── 최종 결과 구성 ────────────────────────────────────────────────────────
    결과 = {
        "세무조정": 정산,
        "구분별": 구분별,
        "익금산입_합계": 익금합계,
        "손금산입_합계": 손금합계,
        "순조정액": 순조정액,
    }
    계산 = {
        "사업연도": f"{fy_start}~{fy_end}",
        "변경신고_기한": change_dl_str,
        "최초신고_기한": first_dl_str,
        "산식": [f"세법상 평가액 − 회사 장부 평가액 = 조정액 (원 단위)"],
    }
    판단 = [
        {"항목": "변경신고 기한", "결론": f"{change_dl_str} (사업연도 종료일 − 3개월, 영 제74조③2호)", "근거": "법인세법 시행령 제74조③2호"},
        {"항목": "최초 신고기한" if new_corp else "최초 신고기한(해당 없음)",
         "결론": first_dl_str if new_corp else "신설법인 아님",
         "근거": "법인세법 제60조①, 시행령 제74조③1호"} if new_corp else
        {"항목": "최초 신고기한(해당 없음)", "결론": "신설법인 아님", "근거": "해당 없음"},
    ]
    return {
        "결과": 결과,
        "계산": 계산,
        "판단": 판단,
        "근거": "법인세법 제42조①2호·②, 시행령 제73조1호·제74조①~⑥",
    }
