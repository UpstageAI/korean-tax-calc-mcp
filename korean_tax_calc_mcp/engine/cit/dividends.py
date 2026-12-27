"""내국법인의 수입배당금 익금불산입률과 피출자법인별 차감액을 계산한다."""

from dataclasses import dataclass

from ..inputs import is_ymd, to_date
from ..periods import same_day_months_later
from ..exact import exact as _x
from ..exact import floor_won as _floor

# ── 수입배당금 익금불산입 ──────────────────────────────────────────


def _date_key(s, name="날짜"):
    """실제 달력 날짜를 확인하고 연도표의 YYYYMMDD 키를 만든다."""
    if not is_ymd(s):
        raise ValueError(f"{name}={s!r} — YYYY-MM-DD 형식의 실제 날짜가 필요(예: 2025-03-31)")
    return int(s.replace("-", ""))


def _within_3m_cutoff(record_date):
    """기준일의 3개월 전 같은 날(없으면 말일). 경계일 다음 날 취득분부터 제외한다."""
    return same_day_months_later(to_date("record_date", record_date), -3).isoformat()


def _calc_ownership_ratio(inv):
    """피출자법인의 출자비율과 3개월 이내 취득분 배당금을 계산.

    inv: Investee dict
    returns: (출자비율 float, 제외배당 int)
    """
    # ratio 방식
    if "ratio" in inv:
        ratio = inv["ratio"]
        within_3m_div = inv.get("within_3m_dividend", 0)
        return ratio, within_3m_div

    # shares 방식
    if "shares" in inv:
        s = inv["shares"]
        issued = s["issued"]
        held = s["held"]
        within_3m = s.get("within_3m", 0)
        ratio = (held - within_3m) / issued if issued > 0 else 0
        # 제외 배당 = floor(dividend × within_3m / held)
        dividend = inv["dividend"]
        if held > 0:
            within_3m_div = int(dividend * within_3m / held)
        else:
            within_3m_div = 0
        return ratio, within_3m_div

    # lots 방식 (선입선출 양도)
    if "lots" in inv:
        lots = sorted(inv["lots"], key=lambda x: x["date"])
        record_date = inv["record_date"]
        shares_issued = inv["shares_issued"]
        record_key = _date_key(record_date, "record_date")
        cutoff_date = _within_3m_cutoff(record_date)
        cutoff_key = _date_key(cutoff_date)

        # record_date 이하만 반영, 양수(+)는 취득, 음수(-)는 양도
        balance = 0
        lot_balances = []  # [(date, shares)] 남은 취득 묶음
        for lot in lots:
            dk = _date_key(lot["date"], "lots.date")
            if dk > record_key:
                continue  # record_date 이후는 반영 안 함
            shares = lot["shares"]
            if shares > 0:
                lot_balances.append([dk, shares])
                balance += shares
            else:  # 양도 (선입선출: 가장 먼저 취득한 묶음부터 차감)
                to_remove = -shares
                remaining = to_remove
                new_lot_balances = []
                for lb_date, lb_shares in lot_balances:
                    if remaining <= 0:
                        new_lot_balances.append((lb_date, lb_shares))
                        continue
                    if lb_shares <= remaining:
                        remaining -= lb_shares
                        # 해당 묶음 전체 차감
                    else:
                        lb_shares -= remaining
                        new_lot_balances.append((lb_date, lb_shares))
                        remaining = 0
                lot_balances = new_lot_balances
                balance -= to_remove

        # 이제 lot_balances에 남은 묶음으로 3개월 이상/이내 판정
        held_total = balance
        within_3m_shares = 0
        for lb_date, lb_shares in lot_balances:
            if lb_date > cutoff_key:  # 취득일 > cutoff → 3개월 이내
                within_3m_shares += lb_shares

        held_over_3m = held_total - within_3m_shares
        ratio = held_over_3m / shares_issued if shares_issued > 0 else 0

        # 제외 배당 = floor(dividend × within_3m_shares / held)
        dividend = inv["dividend"]
        if held_total > 0:
            within_3m_div = int(dividend * within_3m_shares / held_total)
        else:
            within_3m_div = 0
        return ratio, within_3m_div

    return 0, 0


# 법인세법 제18조의2② 제외 종류 → 그 날 이후 받는 배당부터(investees[].exclusion 허용값)
_EXCLUSION_FROM = {
    "소득공제법인": 19000101,   # 2019.1.1~ (법률 제16833호 부칙 제3조로 2020.12.22 추가)
    "감면법인": 19000101,       # 2019.1.1~ (구 조문 포함 전 기간)
    "신탁재산": 20210101,       # 2021.1.1~ (법률 제17652호 부칙 제3조①)
    "재평가적립금감액": 20240101,  # 2024.1.1~ (법률 제19930호 부칙 제3조)
    "자본준비금감액": 20240101,    # 2024.1.1~ (법률 제19930호 부칙 제3조)
    "감자등의제배당": 20240101,    # 2024.1.1~ (법률 제19930호 부칙 제3조)
}


def _is_exclusion_applicable(exclusion_kind, received_on_key):
    """특정 exclusion kind가 받은 날(received_on_key)에 제외 대상인지 판정.

    returns: (적용됨 bool, 사유 str|None)
    """
    if exclusion_kind is None:
        return False, None

    exclusion_map = _EXCLUSION_FROM

    threshold = exclusion_map.get(exclusion_kind)
    if threshold is None:
        return False, f"알 수 없는 제외 종류: {exclusion_kind} — 다음 중 하나: {', '.join(_EXCLUSION_FROM)}"

    if received_on_key >= threshold:
        return True, None
    else:
        return False, f"해당 연도에는 제18조의2② 제외 대상 아님(2024.1.1 이후 받는 분부터)"


def _get_integrated_exclusion_rate(ratio):
    """2023.1.1 이후 통합 표: 50%↑ 100%, 20~50% 80%, 20%↓ 30%."""
    if ratio >= 0.5:
        return 1.0
    elif ratio >= 0.2:
        return 0.8
    else:
        return 0.3


def _get_general_exclusion_rate_2019_2022(ratio, listed, received_on_key):
    """2019~2022 일반 익금불산입률."""
    if received_on_key >= 20200101:
        # 2020~2022: 상장 100% 100, 30% 이상~100% 미만 50, 30% 미만 30
        #            비상장 100% 100, 50% 이상~100% 미만 50, 50% 미만 30
        if ratio >= 1.0:
            return 1.0
        elif listed:
            if ratio >= 0.3:  # 30% 이상
                return 0.5
            else:
                return 0.3
        else:
            if ratio >= 0.5:  # 50% 이상
                return 0.5
            else:
                return 0.3
    else:
        # 2019: 100% 100%, 30% 초과~100% 미만 50%, 30% 이하 30%
        # 비상장법인 50% 초과~100% 미만 50%, 50% 이하 30%
        if ratio >= 1.0:
            return 1.0
        elif listed:
            if ratio > 0.3:  # 30% 초과
                return 0.5
            else:
                return 0.3
        else:
            if ratio > 0.5:  # 50% 초과
                return 0.5
            else:
                return 0.3


def _get_general_exclusion_rate_2016_2018(ratio, listed):
    """2016~2018 일반(구 제18조의3) 익금불산입률."""
    # 상장: 100% 100%, 30% 초과 50%, 30% 이하 30%
    # 비상장: 100% 100%, 50% 초과 50%, 50% 이하 30%
    if ratio >= 1.0:
        return 1.0
    elif listed:
        if ratio > 0.3:
            return 0.5
        else:
            return 0.3
    else:
        if ratio > 0.5:
            return 0.5
        else:
            return 0.3


def _get_holding_exclusion_rate_2019_2022(ratio, listed, received_on_key, is_subsidiary):
    """2019~2022 지주회사 익금불산입률."""
    if not is_subsidiary:
        # 자회사 아니면 일반 규정 적용 (법 제18조의2)
        if received_on_key >= 20200101:
            if ratio >= 1.0:
                return 1.0
            elif ratio >= 0.5:
                return 0.5
            else:
                return 0.3
        else:
            if ratio >= 1.0:
                return 1.0
            elif ratio > 0.5:
                return 0.5
            else:
                return 0.3

    # 자회사: 법 제18조의3 표
    if received_on_key >= 20200101:
        # 2020~2022: 40% 이상 100%, 30% 이상~40% 미만 90%, 30% 미만 80%
        # 비상장: 80% 이상 100%, 50% 이상~80% 미만 90%, 50% 미만 80%
        if listed:
            if ratio >= 0.4:
                return 1.0
            elif ratio >= 0.3:
                return 0.9
            else:
                return 0.8
        else:
            if ratio >= 0.8:
                return 1.0
            elif ratio >= 0.5:
                return 0.9
            else:
                return 0.8
    else:
        # 2019: 40% 초과 100%, 30% 초과~40% 이하 90%, 30% 이하 80%
        # 비상장: 80% 초과 100%, 50% 초과~80% 이하 90%, 50% 이하 80%
        if listed:
            if ratio > 0.4:
                return 1.0
            elif ratio > 0.3:
                return 0.9
            else:
                return 0.8
        else:
            if ratio > 0.8:
                return 1.0
            elif ratio > 0.5:
                return 0.9
            else:
                return 0.8


def _get_holding_exclusion_rate_2016_2018(ratio, listed, is_subsidiary):
    """2016~2018 지주회사(구 제18조의2) 익금불산입률."""
    if not is_subsidiary:
        # 자회사 아니면 구 제18조의3(일반) 적용
        return _get_general_exclusion_rate_2016_2018(ratio, listed)

    # 자회사: 구 법 제18조의2①1·2호
    # 상장 자회사: 40% 초과 100%, 이하 80%
    # 비상장 자회사: 80% 초과 100%, 이하 80%
    if listed:
        if ratio > 0.4:
            return 1.0
        else:
            return 0.8
    else:
        if ratio > 0.8:
            return 1.0
        else:
            return 0.8


def _check_subsidiary(ratio, listed, venture, subsidiary_flag):
    """지주회사 자회사 요건 판정.

    구 영 제17조의2②·영 제17조의3②: 직접 발행주식총수의 40%(상장·벤처 20%) 이상 보유
    subsidiary_flag가 있으면 그 값 사용, 없으면 출자비율로 판정
    """
    if subsidiary_flag is not None:
        return subsidiary_flag

    if listed or venture:
        return ratio >= 0.2
    else:
        return ratio >= 0.4


def _build_rule_text(received_on_key, company_type):
    """적용 규정 텍스트 생성."""
    if received_on_key >= 20230101:
        return "법인세법 제18조의2(2023.1.1 이후)"
    elif received_on_key >= 20190101:
        if company_type == "지주회사":
            return "법인세법 제18조의3(지주회사, 2019.1.1~2022.12.31)"
        return "법인세법 제18조의2(2019.1.1~2022.12.31)"
    else:
        if company_type == "지주회사":
            return "구 법인세법 제18조의2(지주회사, 2016.1.1~2018.12.31)"
        return "구 법인세법 제18조의3(일반, 2016.1.1~2018.12.31)"


@dataclass(frozen=True)
class _InvesteeDividend:
    name: str
    dividend: int
    received_on_key: int
    ratio: float
    within_3m_dividend: int
    exclusion_kind: str | None
    is_excluded: bool
    exclude_reason: str | None


def _dividend_investee_facts(
    inv, i, problems, is_calendar_year, year, fy_start_key, fy_end_key, A,
    total_assets_jeoksu
):
    name = inv.get("name", f"피출자법인{i+1}")

    # 출자비율 정보 확인
    has_ratio = "ratio" in inv
    has_shares = "shares" in inv
    has_lots = "lots" in inv

    if has_ratio + has_shares + has_lots != 1:
        problems.append(f"{name}: ratio·shares·lots 중 정확히 하나만 필요")
        return None

    dv = inv.get("dividend")
    if dv is not None and (isinstance(dv, bool) or not isinstance(dv, int)):
        problems.append(f"{name}: dividend={dv!r} — 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")

    # 배당 받은 날
    received_on = inv.get("received_on")
    if received_on is None:
        if is_calendar_year:
            received_on = f"{year}-06-30"
        else:
            problems.append(f"{name}: received_on 필요 (사업연도가 역년 아님)")
            return None
    try:
        received_on_key = _date_key(received_on, "received_on")
    except ValueError as exc:
        problems.append(f"{name}: {exc}")
        return None

    # 사업연도 밖 배당인지 확인
    if received_on_key < fy_start_key or received_on_key > fy_end_key:
        problems.append(f"{name}: received_on({received_on})이 사업연도 밖")
        return None

    # 출자비율·제외 배당 계산
    try:
        ratio, within_3m_dividend = _calc_ownership_ratio(inv)
    except ValueError as exc:
        problems.append(f"{name}: {exc}")
        return None

    if ratio < 0 or ratio > 1:
        problems.append(f"{name}: ratio({ratio})가 0~1 범위 밖")
        return None

    dividend = inv["dividend"]
    if within_3m_dividend > dividend:
        problems.append(f"{name}: within_3m_dividend > dividend")
        return None

    # shares 검증
    if has_shares:
        s = inv["shares"]
        if s["held"] > s["issued"]:
            problems.append(f"{name}: shares.held > issued")
            return None
        if s.get("within_3m", 0) > s["held"]:
            problems.append(f"{name}: within_3m > held")
            return None
        if s["held"] == 0 and dividend > 0:
            problems.append(f"{name}: held=0인데 dividend>0")
            return None

    # lots 검증
    if has_lots:
        if "record_date" not in inv:
            problems.append(f"{name}: lots 입력 시 record_date 필요")
            return None
        if "shares_issued" not in inv:
            problems.append(f"{name}: lots 입력 시 shares_issued 필요")
            return None

    # 차감 이자 관련 검증
    if A > 0 and total_assets_jeoksu <= 0:
        problems.append(f"차감 이자(A={A}) > 0인데 total_assets_jeoksu 없음")
        return None

    exclusion_kind = inv.get("exclusion")
    if not exclusion_kind:          # 없음·""·false·0은 제외 대상 아님(전과 같음)
        exclusion_kind = None
    elif exclusion_kind not in _EXCLUSION_FROM:
        problems.append(f"{name}: exclusion={exclusion_kind!r} — 다음 중 하나(제외 대상이 아니면 넣지 않음): {', '.join(_EXCLUSION_FROM)}")
        return None
    is_excluded, exclude_reason = _is_exclusion_applicable(exclusion_kind, received_on_key)

    if not is_excluded and A > 0:
        if "book_value_jeoksu" not in inv:
            problems.append(f"{name}: 차감 이자 > 0이고 익금불산입률 적용 대상인데 book_value_jeoksu 없음")
            return None
    return _InvesteeDividend(name, dividend, received_on_key, ratio, within_3m_dividend,
                            exclusion_kind, is_excluded, exclude_reason)


def _dividend_rule_and_rate(
    company_type, received_on_key, ratio, inv, holding_legacy_election, is_excluded
):
    # 지주회사 자회사 요건 판정 (2016~2022)
    is_subsidiary = None
    if company_type == "지주회사" and received_on_key < 20230101:
        is_subsidiary = _check_subsidiary(
            ratio,
            inv.get("listed", False),
            inv.get("venture", False),
            inv.get("subsidiary"),
        )

    # 지주회사 종전 선택(holding_legacy_election)이면 subsidiary 여부도 판정
    if company_type == "지주회사" and holding_legacy_election and received_on_key >= 20230101 and received_on_key <= 20261231:
        if is_subsidiary is None:
            is_subsidiary = _check_subsidiary(
                ratio,
                inv.get("listed", False),
                inv.get("venture", False),
                inv.get("subsidiary"),
            )

    # 적용 규정 텍스트
    rule_text = _build_rule_text(received_on_key, company_type)

    # 익금불산입률 계산
    if is_excluded:
        exclusion_rate = 0
    elif received_on_key >= 20230101:
        if company_type == "지주회사" and holding_legacy_election and received_on_key <= 20261231 and is_subsidiary:
            exclusion_rate = _get_holding_exclusion_rate_2019_2022(ratio, inv.get("listed", False), received_on_key, True)
        else:
            exclusion_rate = _get_integrated_exclusion_rate(ratio)
    elif received_on_key >= 20190101:
        if company_type == "지주회사":
            if is_subsidiary:
                exclusion_rate = _get_holding_exclusion_rate_2019_2022(ratio, inv.get("listed", False), received_on_key, True)
            else:
                exclusion_rate = _get_general_exclusion_rate_2019_2022(ratio, inv.get("listed", False), received_on_key)
        else:
            exclusion_rate = _get_general_exclusion_rate_2019_2022(ratio, inv.get("listed", False), received_on_key)
    else:
        if company_type == "지주회사":
            if is_subsidiary:
                exclusion_rate = _get_holding_exclusion_rate_2016_2018(ratio, inv.get("listed", False), True)
            else:
                exclusion_rate = _get_general_exclusion_rate_2016_2018(ratio, inv.get("listed", False))
        else:
            exclusion_rate = _get_general_exclusion_rate_2016_2018(ratio, inv.get("listed", False))
    return rule_text, exclusion_rate


def dividend_received_deduction(
    year: int,
    investees: list,
    interest_paid: int = 0,
    interest_excluded: int = 0,
    total_assets_jeoksu: int = 0,
    fy_start: str = None,
    fy_end: str = None,
    company_type: str = "일반",
    holding_legacy_election: bool = False,
) -> dict:
    """내국법인 수입배당금액 익금불산입(피출자법인별 익금불산입률·지급이자 차감·세무조정)."""

    # ── 1. 입력 검사 ──
    problems = []
    needed = []

    if year < 2016 or year > 2027:   # 2027: 제18조의2·영 제17조의2가 2027.1.1. 시행본에서 그대로
        problems.append(f"year({year})가 2016~2027 범위 밖")

    if not investees:
        problems.append("investees 목록이 비어 있음")

    # 사업연도 설정
    if fy_start is None:
        fy_start = f"{year}-01-01"
    if fy_end is None:
        fy_end = f"{year}-12-31"

    try:
        fy_start_key = _date_key(fy_start, "fy_start")
        fy_end_key = _date_key(fy_end, "fy_end")
    except ValueError as exc:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(exc)], "필요 입력": needed}
    is_calendar_year = (fy_start == f"{year}-01-01" and fy_end == f"{year}-12-31")

    # 차감 이자 계산
    A = max(0, interest_paid - interest_excluded)
    if interest_excluded > interest_paid:
        problems.append(f"interest_excluded({interest_excluded}) > interest_paid({interest_paid})")

    # 사채권자의 이자 등(idx) 계산 필요 여부

    per_investee_results = []
    대상액_합계 = 0
    차감액_합계 = 0
    산식_목록 = []
    판단_목록 = []

    for i, inv in enumerate(investees):
        facts = _dividend_investee_facts(
            inv, i, problems, is_calendar_year, year, fy_start_key, fy_end_key, A,
            total_assets_jeoksu
        )
        if facts is None:
            continue

        # 제외 대상 처리
        if facts.is_excluded:
            대상_배당금 = 0
            제외_배당금 = facts.dividend
            제외_사유 = facts.exclusion_kind
            if facts.exclude_reason:
                판단_목록.append({"항목": f"{facts.name} 제외 대상", "결론": facts.exclude_reason, "근거": "법인세법 제18조의2②"})
        else:
            제외_배당금 = facts.within_3m_dividend
            제외_사유 = "3개월 이내 취득 주식분 배당금" if facts.within_3m_dividend > 0 else None
            대상_배당금 = facts.dividend - 제외_배당금

        rule_text, exclusion_rate = _dividend_rule_and_rate(
            company_type, facts.received_on_key, facts.ratio, inv, holding_legacy_election, facts.is_excluded
        )

        # 익금불산입 대상액 = floor(대상 배당 × 익금불산입률)
        대상액 = _floor(대상_배당금, exclusion_rate)
        대상액_합계 += 대상액

        # 차감액 = floor(A × B / C × D), where B는 익금불산입 대상 주식의 장부가액 적수
        # 3개월 이내 취득분 배당을 제외했으면 그 몫에 대응하는 주식 적수도 차감에서 뺀다
        #   (법 제18조의2①2호·영 제17조의2③: 익금불산입 대상 주식의 장부가액 적수)
        book_value = inv.get("book_value_jeoksu", 0)
        if A > 0 and not facts.is_excluded:
            # 차감 대상 주식 적수 = book_value_jeoksu × (대상_배당금 ÷ 수입배당금액)
            # 즉, 3개월 이내 취득분이 제외되었으면 그 배당만큼 주식 적수도 차감에서 뺀다
            # (법 제18조의2①2호·영 제17조의2③: 익금불산입 대상 주식의 장부가액 적수)
            if facts.within_3m_dividend > 0 and facts.dividend > 0:
                target_ratio = _x(facts.dividend - facts.within_3m_dividend) / facts.dividend
            elif facts.dividend == 0:
                target_ratio = 0
            else:
                target_ratio = 1
            차감액 = _floor(A, book_value, target_ratio, exclusion_rate, div=total_assets_jeoksu)
        else:
            차감액 = 0
        차감액_합계 += 차감액

        산식_목록.append(f"{facts.name}: 대상액 = {대상_배당금:,} × {exclusion_rate} = {대상액:,}원, 차감액 = {A:,} × {book_value:,} / {total_assets_jeoksu:,} × {exclusion_rate} = {차감액:,}원")

        per_investee_results.append({
            "이름": facts.name,
            "적용규정": rule_text,
            "출자비율": facts.ratio,
            "익금불산입률": exclusion_rate,
            "수입배당금액": facts.dividend,
            "제외_배당금": 제외_배당금,
            "제외_사유": 제외_사유,
            "대상_배당금": 대상_배당금,
            "익금불산입_대상액": 대상액,
            "차감액": 차감액,
            "익금불산입액": max(0, 대상액 - 차감액),
        })

    if problems:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": problems, "필요 입력": needed}

    # ── 8. 합계 익금불산입액 = max(0, Σ대상액 - Σ차감액) ──
    총익금불산입액 = max(0, 대상액_합계 - 차감액_합계)

    # ── 9. 세무조정 ──
    세무조정 = []
    if 총익금불산입액 > 0:
        세무조정.append({
            "구분": "수입배당금 익금불산입",
            "조정": "익금불산입",
            "금액": 총익금불산입액,
            "소득처분": "기타",
            "근거": "법인세법 제18조의2①",
            "이유": f"수입배당금 익금불산입 합계 {총익금불산입액:,}원",
        })

    return {
        "결과": {
            "세무조정": 세무조정,
            "익금불산입액": 총익금불산입액,
            "피출자법인별": per_investee_results,
        },
        "계산": {
            "차입금이자": A,
            "자산총액_적수": total_assets_jeoksu if A > 0 else None,
            "익금불산입_대상액_합계": 대상액_합계,
            "차감액_합계": 차감액_합계,
            "산식": 산식_목록,
        },
        "판단": 판단_목록,
        "근거": "법인세법 제18조의2, 시행령 제17조의2·제17조의3",
    }
