"""국고보조금·공사부담금·보험차익의 자산별 충당금 설정과 환입을 계산한다."""
from typing import TYPE_CHECKING, Any

from ..errors import input_error
from ..exact import floor_won as _floor

# ── 일시상각충당금·압축기장충당금 ──────────────────────────────────

def _grant_asset(a, receipt_year, kind, 보험차익, lost_book_value, claim_by_return, 세무조정):
    처분익금 = 0
    asset_name = a["asset"]
    cost = a["cost"]
    if isinstance(cost, bool) or not isinstance(cost, int) or cost < 0:
        return input_error(f"assets[{a}].cost: 금액(원)을 넣으세요 — true/false 아님")
    used = a.get("used", cost)
    if isinstance(used, bool) or not isinstance(used, int) or used < 0:
        return input_error(f"assets[{a}].used: 금액(원)을 넣으세요 — true/false 아님")
    depreciable = a["depreciable"]
    dep_this_year = a.get("depreciation_this_year", 0)
    if isinstance(dep_this_year, bool) or not isinstance(dep_this_year, int) or dep_this_year < 0:
        return input_error(f"assets[{a}].depreciation_this_year: 금액(원)을 넣으세요 — true/false 아님")
    disposed = a.get("disposed", False)
    disposed_ratio = a.get("disposed_ratio", 1.0)
    prior_dep = a.get("prior_dep_on_grant", 0)
    book_provision = a.get("book_provision", 0)
    if isinstance(book_provision, bool) or not isinstance(book_provision, int):
        return input_error(f"assets[{a}].book_provision: 금액(원)을 넣으세요 — true/false 아님")
    book_reversal = a.get("book_reversal", 0)
    if isinstance(book_reversal, bool) or not isinstance(book_reversal, int):
        return input_error(f"assets[{a}].book_reversal: 금액(원)을 넣으세요 — true/false 아님")

    if receipt_year:
        if kind == "보험차익":
            한도 = min(보험차익, max(0, cost - lost_book_value))
            if not depreciable:
                한도 = 0
        else:
            한도 = max(0, used - prior_dep)

        구분 = "일시상각충당금" if depreciable else "압축기장충당금"

        if book_provision > 한도:
            손금불산입 = book_provision - 한도
            adj = {"과목": f"{구분} 한도초과", "조정": "손금불산입", "금액": 손금불산입,
                                "소득처분": "유보"}
            세무조정.append(adj)
            설정액 = 한도
        else:
            설정액 = book_provision
            if claim_by_return:
                추가손금 = 한도 - book_provision
                if 추가손금 > 0:
                    adj = {"과목": f"{구분} 설정", "조정": "손금산입", "금액": 추가손금,
                                        "소득처분": "△유보"}
                    세무조정.append(adj)
                    설정액 = 한도


        # 상계
        if depreciable and cost > 0 and dep_this_year > 0:
            상계액 = min(int(dep_this_year * 설정액 / cost), 설정액)
        else:
            상계액 = 0

        기말 = 설정액 - 상계액 - (처분익금 if disposed else 0)
    else:
        reserve_initial = a.get("reserve_initial", 0)
        reserve_opening = a.get("reserve_opening", 0)
        설정액 = reserve_initial

        if book_provision > 0:
            return input_error("이후 연도는 book_provision 설정 불가")

        구분 = "일시상각충당금" if depreciable else "압축기장충당금"

        if depreciable and cost > 0 and dep_this_year > 0:
            상계액 = min(int(dep_this_year * reserve_initial / cost), reserve_opening)
        else:
            상계액 = 0

        if disposed:
            if depreciable:
                처분익금 = _floor(reserve_opening - 상계액, disposed_ratio)
            else:
                처분익금 = _floor(reserve_opening, disposed_ratio)
        else:
            처분익금 = 0

        기말 = reserve_opening - 상계액 - 처분익금

    # 회사 환입과 비교
    세무상환입 = 상계액 + 처분익금
    if book_reversal == 0:
        # 회사가 환입을 계상하지 않은 경우: 세무상 상계액·처분익금을 그대로 익금산입
        if 상계액 > 0:
            adj = {"과목": f"{구분} 환입", "조정": "익금산입", "금액": 상계액,
                                "소득처분": "유보"}
            세무조정.append(adj)
        if 처분익금 > 0:
            adj = {"과목": f"{구분} 처분", "조정": "익금산입", "금액": 처분익금,
                                "소득처분": "유보"}
            세무조정.append(adj)
    elif 세무상환입 > book_reversal:
        차액 = 세무상환입 - book_reversal
        adj = {"과목": f"{구분} 환입 차액", "조정": "익금산입", "금액": 차액,
                            "소득처분": "유보"}
        세무조정.append(adj)
    elif 세무상환입 < book_reversal:
        차액 = book_reversal - 세무상환입
        adj = {"과목": f"{구분} 환입 차액", "조정": "익금불산입", "금액": 차액,
                            "소득처분": "△유보"}
        세무조정.append(adj)

    return {
        "asset": asset_name,
        "구분": 구분,
        "손금산입_한도": 설정액 if receipt_year else 0,
        "세무상_설정액": 설정액,
        "회사_설정액": book_provision,
        "기초_잔액": reserve_opening if not receipt_year else 0,
        "상계액": 상계액,
        "처분_익금산입": 처분익금,
        "회사_환입액": book_reversal,
        "기말_잔액": 기말,
    }


def asset_grant_reserve(
    kind: str,
    received: int,
    assets: list,
    lost_book_value: int | None = None,
    receipt_year: bool = True,
    planned_use: int = 0,
    expired_unused: int = 0,
    claim_by_return: bool = True,
) -> dict:
    """국고보조금·공사부담금·보험차익 일시상각충당금·압축기장충당금 세무조정."""
    # 입력 검증: 알 수 없는 키는 모델 검증에서 처리됨 (extra='forbid')
    if not assets:
        return input_error("assets 목록이 비어 있음")

    if kind == "보험차익":
        if lost_book_value is None:
            return input_error("보험차익은 멸실자산 장부가액(lost_book_value) 필요")
        if len(assets) > 1:
            return input_error("보험차익은 자산 1개만")
        보험차익 = max(0, received - lost_book_value)
    else:
        보험차익 = None

    # used > received 검사는 국고보조금·공사부담금에만 적용 (보험차익은 used 개념 없음)
    if kind in ("국고보조금", "공사부담금") and received > 0:
        for ai, a in enumerate(assets):
            used_v = a.get("used", a["cost"])
            if isinstance(used_v, bool) or not isinstance(used_v, int):
                return input_error(f"assets[{ai}].used: 금액(원)을 넣으세요 — true/false 아님")
            cost_v = a["cost"]
            if isinstance(cost_v, bool) or not isinstance(cost_v, int) or cost_v < 0:
                return input_error(f"assets[{ai}].cost: 금액(원)을 넣으세요 — true/false 아님")
        if sum(a.get("used", a["cost"]) for a in assets) > received:
            return input_error("사용액 합계가 수령액을 넘음")

    사용기한 = {"국고보조금": 1, "공사부담금": 1, "보험차익": 2}[kind]

    사용계획손금 = 0
    미사용익금 = 0
    자산별 = []
    세무조정: list[dict[str, Any]] = []

    for a in assets:
        row = _grant_asset(a, receipt_year, kind, 보험차익, lost_book_value, claim_by_return, 세무조정)
        if "error" in row:
            return row
        자산별.append(row)

    # 사용계획
    if planned_use > 0:
        자가사용 = received - sum(a.get("used", a["cost"]) for a in assets)
        if kind == "보험차익":
            if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
                assert 보험차익 is not None  # kind == '보험차익'이면 위에서 정해짐
            미사용 = 보험차익 - sum(자산별[i]["손금산입_한도"] for i in range(len(자산별)))
        else:
            미사용 = 자가사용
        사용계획손금 = min(planned_use, 미사용)
        if 사용계획손금 > 0:
            adj = {"과목": "사용계획 손금산입", "조정": "손금산입", "금액": 사용계획손금,
                                "소득처분": "△유보"}
            세무조정.append(adj)
        미사용익금 = 미사용 - 사용계획손금

    # 미사용 익금산입
    if expired_unused > 0:
        adj = {"과목": "사용계획분 미사용 익금산입", "조정": "익금산입", "금액": expired_unused,
                            "소득처분": "유보"}
        세무조정.append(adj)
    for t in 세무조정:   # 다른 세무조정 도구와 같은 키(구분)도 함께 — 과목은 호환용으로 둠
        t.setdefault("구분", t["과목"])

    # 소득금액 순영향
    익금합계 = sum(t["금액"] for t in 세무조정 if t["조정"] == "익금산입")
    손금합계 = sum(t["금액"] for t in 세무조정 if t["조정"] == "손금산입")
    손금불산입합계 = sum(t["금액"] for t in 세무조정 if t["조정"] == "손금불산입")
    익금불산입합계 = sum(t["금액"] for t in 세무조정 if t["조정"] == "익금불산입")
    순영향 = (익금합계 + 손금불산입합계) - (손금합계 + 익금불산입합계)

    return {
        "결과": {
            "보험차익": 보험차익,
            "손금산입_한도": sum(a["손금산입_한도"] for a in 자산별) if receipt_year else 0,
            "충당금_설정액": sum(a["세무상_설정액"] for a in 자산별) if receipt_year else 0,
            "상계액": sum(a["상계액"] for a in 자산별),
            "처분_익금산입": sum(a["처분_익금산입"] for a in 자산별),
            "사용계획_손금산입": 사용계획손금,
            "미사용_익금산입": 미사용익금,
            "기말_충당금_잔액": sum(a["기말_잔액"] for a in 자산별),
            "사용기한_연": 사용기한,
            "소득금액_순영향": 순영향,
        },
        "세무조정": 세무조정,
        "계산": {"자산별": 자산별},
        "판단": [],
        "근거": "법인세법 제36조·제37조·제38조, 시행령 제64조·제65조·제66조·제98조②",
    }
