"""세무조정·소득 항목의 입력을 어휘와 대조한다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from ..engine import errors
from .. import vocab


# ── 끝에서 끝까지 계산기 공용 입력 검증 (Claude 10-13): 모르는 kind·빠진 사실관계는 조용히 기본값으로 계산하지 않고 바로 돌려보낸다 ──
def _validate_items(items, field, specs, extra=None):
    """items: 목록, field: 종류 필드명, specs: {종류: {"필요": [필드...], "허용": [필드...], "설명": str}}.
    문제가 있으면 {"error", "문제", "허용값", "안내"} 반환, 없으면 None.
    항목의 키 중 kind·field_Name과 sp["필요"]·sp["허용"]에 없는 키가 있으면 오류로 반환."""
    problems = []
    if not isinstance(items, list) or not items:
        problems.append(f"{field} 목록이 비어 있음")
    for i, it in enumerate(items or []):
        k = (it or {}).get(field)
        if k not in specs:
            problems.append(f"항목 {i+1}: {field}='{k}' 은(는) 지원하지 않음 — 다음 중 하나: {', '.join(specs)}")
            continue
        sp = specs[k]
        for need in sp.get("필요", []):
            if it.get(need) in (None, "", []):
                problems.append(f"항목 {i+1}({k}): '{need}' 입력 필요 — {sp.get('설명', '')}")
        # 항목에 모르는 키가 있으면 오류
        필요셋 = set(sp.get("필요", []))
        허용셋 = set(sp.get("허용", []))
        허용전체 = 필요셋 | 허용셋 if 허용셋 else 필요셋
        항목키 = set((it or {}).keys()) - {field}
        모르는키 = 항목키 - 허용전체
        if 모르는키:
            problems.append(f"항목 {i+1}({k}): 모르는 키 {sorted(모르는키)} — 허용 키: {sorted(허용전체)}")
    if extra:
        problems += extra
    if not problems:
        # 별칭(예: 파산 → 회수불능)으로 들어온 종류는 정식 이름으로 바꿔 계산 분기가 알아보게 함
        for it in items:
            k = it.get(field)
            try: canon = vocab.resolve(k)["이름"]
            except Exception: continue
            if canon != k and canon in specs:
                it[field] = canon
        return None
    return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음", "문제": problems,
            "허용값": {k: {"필요": v.get("필요", []), "허용": v.get("허용", []), "설명": v.get("설명", "")} for k, v in specs.items()},
            "안내": "문제·장부에 적힌 사실관계를 위 허용값의 종류로 나눠 다시 호출하세요. 한 금액에 두 성격이 섞여 있으면 항목을 나누세요."})


# 한글 사실관계 필드명 → 도구 입력 필드명 매핑
# 도구별로 필수로 요구할 입력 필드 (vocab의 필요한사실 중 일부만 필수 처리)
# 대손금 항목의 법 제19조의2② 채권 표시 키(bad_debt_adjustment)
_BD_EXCL_KEYS = ["excluded_reason", "recipient", "lent_on", "related_at_lending", "related_at_event", "guarantee_item", "guarantor_business"]

_도구별_필수필드 = {
    "financial_income_aggregate": {
        "예금이자": {"필요": ["amount"], "허용": ["withheld"]},
        "비영업대금이익": {"필요": ["amount"], "허용": ["withheld"]},
        "소비대차전환이자": {"필요": ["amount"], "허용": ["withheld"]},
        "외상매출금지급기일연장이자": {"필요": ["amount"], "허용": ["withheld"]},
        "저축성보험차익": {"필요": ["premium", "payout", "contract_year"], "허용": ["withheld", "amount", "annuity", "exempt_conditions_met"]},
        "투자신탁환매이익": {"필요": ["amount", "components"], "허용": ["withheld"]},
        "파생결합사채이익": {"필요": ["amount"], "허용": ["withheld"]},
        "장내파생상품이익": {"필요": ["amount"], "허용": ["withheld"]},
        "상장법인현금배당": {"필요": ["amount"], "허용": ["withheld", "paid_date"]},
        "비상장법인현금배당": {"필요": ["amount"], "허용": ["withheld", "paid_date"]},
        "의제배당_잉여금자본전입": {"필요": ["amount", "source"], "허용": ["withheld", "self_stock_shift", "paid_date"]},
        "인정배당": {"필요": ["amount"], "허용": ["withheld", "paid_date"]},
        "의제배당_감자": {"필요": ["amount"], "허용": ["withheld", "paid_date", "corp_tax_paid"]},
        "재평가적립금감액배당": {"필요": ["amount"], "허용": ["withheld", "paid_date"]},
        "자본준비금감액배당": {"필요": ["amount"], "허용": ["withheld", "paid_date"]},
        "고배당기업배당": {"필요": ["amount"], "허용": ["withheld", "paid_date", "separate_election"]},
        "손해배상법정이자": {"필요": ["amount"], "허용": ["withheld"]},
        "공익신탁이익": {"필요": ["amount"], "허용": ["withheld"]},
        "통합발행채권할인액": {"필요": ["amount"]},
        "외국법인배당": {"필요": ["amount"], "허용": ["withheld"]},
        "환매조건부매매차익": {"필요": ["amount"], "허용": ["withheld"]},
        "출자공동사업자배당": {"필요": ["amount"]},
        "법원보증금이자": {"필요": ["amount"]},
        "비실명이자": {"필요": ["amount"], "허용": ["withheld", "real_name_act", "paid_date"]},
        "비실명배당": {"필요": ["amount"], "허용": ["withheld", "real_name_act", "paid_date"]},
        "직장공제회초과반환금": {"필요": ["amount"], "허용": ["contribution_years"]},
    },
    "bad_debt_adjustment": {
        "소멸시효완성": {"필요": ["amount", "arose_in"], "허용": ["instrument", "date", "account", "detail", "booked", "memo_excluded", *_BD_EXCL_KEYS]},
        "화해·확정판결": {"필요": ["amount", "arose_in"], "허용": ["instrument", "date", "account", "detail", "booked", "memo_excluded", *_BD_EXCL_KEYS]},
        "부도6개월": {"필요": ["amount", "arose_in", "instrument", "months_since_default"], "허용": ["mortgage", "date", "account", "detail", "booked", "memo_excluded", *_BD_EXCL_KEYS]},
        "회수불능": {"필요": ["amount", "arose_in"], "허용": ["instrument", "date", "account", "detail", "booked", "memo_excluded", *_BD_EXCL_KEYS]},
        "회수기일2년경과": {"필요": ["amount", "arose_in", "months_since_due", "related_party"], "허용": ["instrument", "date", "account", "detail", "booked", "memo_excluded", *_BD_EXCL_KEYS]},
    },
    "entertainment_adjustment": {
        "없음": {"필요": ["amount"]},
        "영수증 등": {"필요": ["amount"]},
        "적격": {"필요": ["amount"]},
    },
    "other_income_aggregate": {
        "산업재산권대여": {"필요": ["amount"], "허용": ["actual_cost", "actual_expense", "receipt_date"]},
        "공익사업지상권대여": {"필요": ["amount"], "허용": ["actual_cost", "actual_expense", "receipt_date"]},
        "서화골동품양도": {"필요": ["amount"], "허용": ["actual_cost", "held_years", "museum", "living_domestic_artist", "business_setup"]},
        "일시적인적용역": {"필요": ["amount"], "허용": ["actual_cost", "actual_expense", "receipt_date"]},
        "뇌물": {"필요": ["amount"], "허용": ["forfeited"]},
        "위약금·배상금": {"필요": ["amount"], "허용": ["deposit_substituted"]},
        "주택입주지체상금": {"필요": ["amount"]},
        "연금외수령": {"필요": ["amount"]},
        "직무발명보상금_퇴직후": {"필요": ["amount", "employment_exempt_used"], "허용": ["related_party", "paid_date"]},
        "승마투표권환급금": {"필요": ["amount"], "허용": ["occurred_on", "unit_bet", "ticket_total", "per_bet_refund"]},
        "슬롯머신당첨금": {"필요": ["amount"], "허용": ["occurred_on", "stake"]},
        "복권당첨금": {"필요": ["amount"], "허용": ["actual_cost"]},
    },
    "earned_income_gross_pay": {
        "급여": {"허용": ["facts", "service_year", "regular_monthly"]},
        "상여": {"허용": ["facts", "service_year"]},
        "잉여금처분상여": {"허용": ["facts", "resolution_date"]},
        "인정상여": {"허용": ["facts", "service_year"]},
        "식사대": {"허용": ["facts", "months", "meal_provided", "regular_monthly", "paid_date"]},
        "자가운전보조금": {"허용": ["facts", "months", "vehicle", "business_use", "actual_travel_reimbursed", "regular_monthly"]},
        "출산·보육수당": {"허용": ["facts", "purpose", "months", "child_age", "child_ages", "child_count", "child", "within_2y_of_birth", "payment_count", "related_party", "regular_monthly", "paid_date"]},
        "직무발명보상금": {"허용": ["facts", "retired", "related_party", "regular_monthly"]},
        "연장근로수당": {"허용": ["facts", "eligible_occupation", "monthly_regular_wage", "prior_year_gross", "mine_or_daily", "months", "paid_date"]},
        "사택제공이익": {"허용": ["facts", "position", "regular_monthly"]},
        "주택자금대여이익": {"허용": ["facts", "sme", "related_party", "regular_monthly", "accrued_before_20240229"]},
        "단체보험료": {"허용": ["facts", "regular_monthly"]},
        "학자금": {"허용": ["facts", "beneficiary", "requirements_met", "regular_monthly"]},
        "실비변상여비": {"허용": ["facts", "actual_cost", "regular_monthly"]},
        "사회보험료_본인부담분_회사대납": {"허용": ["facts", "regular_monthly"]},
        "사회보험료_사용자부담분": {"허용": ["facts"]},
    },
}


def _specs_from_vocab(tool_name: str, field: str) -> dict:
    """vocab.items_for로 _validate_items용 specs를 생성한다.

    허용값 키: kind 필드는 항목 이름, evidence 필드는 매핑값(='evidence=값'의 값).
    별칭도 허용값에 포함하고, 설명에는 항목의 뜻을 쓴다.
    필수 필드(필요)는 도구별_필수필드에서 가져온다(어휘의 필요한사실보다 완화된 기준).
    허용 필드(허용)는 도구별_필수필드에 명시된 추가 허용 키 목록 — 미지수 키 검증용.
    """
    specs: dict = {}
    필수맵 = _도구별_필수필드.get(tool_name, {})

    for item in vocab.items_for(tool_name, field):
        의미 = item.get("뜻", "")
        aliases = [a[0] for a in item.get("별칭", [])]

        # 필수 필드는 도구별 맵에서 가져온다
        if "_매핑값" in item:
            key = item["_매핑값"]
        else:
            key = item["이름"]

        필드설정 = 필수맵.get(key, {"필요": ["amount"]})
        필요 = 필드설정.get("필요", ["amount"])
        허용 = 필드설정.get("허용", [])

        specs[key] = {"필요": 필요, "허용": 허용, "설명": 의미}
        # 별칭도 허용값에 추가
        for alias in aliases:
            if alias not in specs:
                specs[alias] = {"필요": 필요, "허용": 허용, "설명": 의미}
    return specs
