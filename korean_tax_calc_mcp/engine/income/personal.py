"""인적공제 도구의 가족 관계와 소득 요건, 기본·추가공제 판정 및 사람별 명세를 담는다."""

from .. import errors
from ..errors import input_error
from ..rate_table import rate_rows, rate_years
from ._data import _load_income_rules, income_value
from .items import _process_income_items


# ── persons.relation 허용값 · 동의어 ────────────────────────────────────────
# 인적공제와 특별세액공제에서 인식하는 relation 값. 이 밖은 '문제'로 거부하고 계산하지 않는다.
ALLOWED_RELATIONS = (
    "본인", "배우자", "직계비속", "입양자", "형제자매", "직계존속",
    "위탁아동", "수급자",
)
# 문항 표현 그대로 들어오는 값을 허용값으로 매핑. 매핑에도 없는 값은 거부.
RELATION_SYNONYMS = {
    "자녀": "직계비속",
    "아들": "직계비속",
    "딸": "직계비속",
    "부모": "직계존속",
    "모친": "직계존속",
    "부친": "직계존속",
    "어머님": "직계존속",
    "아버님": "직계존속",
    "엄마": "직계존속",
    "아빠": "직계존속",
}


# 배우자·부양가족 기본공제 소득 요건(소득세법 제50조①2호·3호): (소득금액 합계액 한도, 근로소득만 있을 때 총급여액 한도)
#   2026 귀속까지 100만원·500만원, 2027.1.1. 이후 과세기간부터 300만원·750만원
#   (법률 제22151호, 2026.12.22. 공포. 부칙 제20조: 시행 전의 과세기간에 대한 기본공제는 종전 규정)
_dependent_rows = rate_rows("income.dependent_limits")
DEPENDENT_INCOME_LIMITS_FROM_2027 = tuple(_dependent_rows[-1].value)


def dependent_income_limits(year):
    return (DEPENDENT_INCOME_LIMITS_FROM_2027 if year >= _dependent_rows[-1].start
            else tuple(_dependent_rows[0].value))


def _validate_personal_family(taxpayer, persons):
    # 가족 관계 동의어를 정규화 후 허용값 검사
    for p in persons:
        rel = p.get("relation", "")
        if rel in RELATION_SYNONYMS:
            p["relation"] = RELATION_SYNONYMS[rel]  # 동의어 → 정식값 치환
            rel = p["relation"]
        if rel not in ALLOWED_RELATIONS or rel == "본인":
            return input_error(f"persons '{p.get('name', '?')}': relation '{rel}' 허용값 아님 — 허용: {', '.join(a for a in ALLOWED_RELATIONS if a != '본인')}")

    # birth_year 누락 검증 — KeyError 대신 명확한 오류 문장
    if "birth_year" not in taxpayer:
        return input_error(f"taxpayer: birth_year 필요 — 기본공제 본인 나이 계산용")
    for i, p in enumerate(persons):
        if "birth_year" not in p:
            rel = p.get("relation", "?")
            name = p.get("name", "")
            label = f"persons[{i}]" + (f" ({name})" if name else "") + f" ({rel}): birth_year 필요"
            return input_error(label)


def _prepare_dependent_incomes(year, persons_copy, rules):
    for p in persons_copy:
        income_items = p.get("income_items")
        # income_items 없이 income 또는 wage_only_gross만 오면 오류 (옛 금액 입력 거절)
        if income_items is None:
            if "income" in p or p.get("wage_only_gross") is not None:
                return input_error(
                    f"{p['name']}: 부양가족 소득은 income_items로 종류별로 넣어 주세요. "
                    f"예: [{{\"kind\": \"이자\", \"amount\": 10000000}}] "
                    f"근로소득만 있으면 {{\"kind\": \"근로_총급여\", ...}}"
                )
            p["_effective_income"] = 0
            p["_wage_only_gross"] = None
            p["_income_processing"] = None
        else:
            if "income" in p or p.get("wage_only_gross") is not None:
                return input_error(f"{p['name']}: income과 income_items를 함께 입력할 수 없음 — 둘 중 하나만 사용")
            try:
                result = _process_income_items(year, income_items, rules)
            except ValueError as e:
                return input_error(str(e))
            p["_effective_income"] = result["income"]
            p["_wage_only_gross"] = result["wage_only_gross"]
            p["_income_processing"] = result["processing"]


def _dependent_income_ok(p, 소득한도, 총급여한도):
    """소득 요건: _effective_income ≤ 소득한도(2026까지 100만, 2027부터 300만). _wage_only_gross가 있으면 추가로 ≤ 총급여한도(500만 / 750만) 필요.
    (근로소득만 있는 경우 총급여가 한도 이하면 소득금액과 관계없이 요건 충족,
    총급여가 한도를 넘으면 소득금액이 한도 이하라도 소득 요건 불충족 — 종전 판정 그대로)"""
    inc = p.get("_effective_income", 0)
    wog = p.get("_wage_only_gross")
    if inc <= 소득한도:
        # income 요건 충족. wage_only_gross가 있으면 추가 확인
        if wog is not None:
            return wog <= 총급여한도
        return True
    if wog is not None and wog <= 총급여한도:
        return True
    return False


def _dependent_age_ok(rel, a, disabled):
    """나이 요건 충족 여부. disabled면 나이 요건 면제."""
    if disabled:
        return True
    if rel == "배우자" or rel == "수급자" or rel == "위탁아동":
        return True  # 나이 요건 없음
    if rel == "직계존속":
        return a >= 60
    if rel in ("직계비속", "입양자"):
        return a <= 20
    if rel == "형제자매":
        return a <= 20 or a >= 60
    return False


def _dependent_cohabiting_ok(rel, p):
    """동거 요건: 형제자매·수급자는 cohabiting=True 필요.
    직계존속은 별거해도 인정(제53조③). 그 외 동거 요건 없음."""
    if rel in ("형제자매", "수급자"):
        return bool(p.get("cohabiting", True))
    return True  # 나머지 관계는 동거 요건 없음


def _basic_deductions(year, taxpayer, persons_copy, 소득한도, 총급여한도):
    # 본인
    본인_name = "본인"

    # 기본공제 대상자 판정
    기본공제대상자 = {}  # name → bool
    사람별_detail = []  # 출력 순서: 본인(맨 앞) + persons 순서

    # 본인: 항상 기본공제 대상
    기본공제대상자[본인_name] = True
    사람별_detail.append({
        "name": 본인_name,
        "기본공제": True,
        "사유": None,
        "추가공제": [],
        "_is_self": True,
        "_relation": None,
        "_p": {"birth_year": taxpayer["birth_year"], "disabled": taxpayer.get("disabled", False),
               "income": 0, "wage_only_gross": None},
    })

    for p in persons_copy:
        rel = p["relation"]
        a = year - p["birth_year"]
        ok_income = _dependent_income_ok(p, 소득한도, 총급여한도)
        ok_age = _dependent_age_ok(rel, a, p.get("disabled", False))
        ok_cohab = _dependent_cohabiting_ok(rel, p)

        name = p["name"]
        if ok_income and ok_age and ok_cohab:
            기본공제대상자[name] = True
            사유 = None
        else:
            기본공제대상자[name] = False
            # 사유 구성
            사유_parts = []
            if not ok_income:
                inc = p.get("_effective_income", 0)
                wog = p.get("_wage_only_gross")
                if wog is not None:
                    if inc > 소득한도:
                        사유_parts.append(f"소득금액 {소득한도 // 10_000:,}만원 초과")
                    사유_parts.append(f"총급여 {wog:,}원 > {총급여한도 // 10_000:,}만원")
                else:
                    사유_parts.append(f"소득금액 {소득한도 // 10_000:,}만원 초과")
            if not ok_age and not p.get("disabled", False):
                if rel == "직계존속":
                    사유_parts.append(f"직계존속 {a}세(60세 미만)")
                elif rel in ("직계비속", "입양자"):
                    사유_parts.append(f"{rel} {a}세(20세 초과)")
                elif rel == "형제자매":
                    사유_parts.append(f"형제자매 {a}세(20세 초과 & 60세 미만)")
            if not ok_cohab:
                if rel == "형제자매":
                    사유_parts.append("형제자매 동거 아님")
                elif rel == "수급자":
                    사유_parts.append("수급자 동거 아님")
            사유 = ", ".join(사유_parts) if 사유_parts else None

        사람별_detail.append({
            "name": name,
            "기본공제": 기본공제대상자[name],
            "사유": 사유,
            "추가공제": [],
            "_is_self": False,
            "_relation": rel,
            "_p": p,
        })
    return 기본공제대상자, 사람별_detail


def _additional_deductions(year, taxpayer, 기본공제대상자, 사람별_detail):
    # --- 추가공제 ---
    # 경로우대 100만: 기본공제대상자 & 70세 이상
    # 장애인 200만: 기본공제대상자 & disabled (본인도 가능)
    # 부녀자 50만: 본인 여성 & 종합소득 ≤ 3천만 & (has_spouse 또는 (배우자 없음 + household_head + 기본공제대상 부양가족 1명 이상(배우자 제외)))
    # 한부모 100만: 배우자 없음 & 기본공제대상 직계비속/입양자 1명 이상. 부녀자와 중복 시 한부모만.

    경로우대_대상 = set()
    장애인_대상 = set()
    부녀자_대상 = False
    한부모_대상 = False

    # 경로우대·장애인은 모든 기본공제대상자 대상 (본인 포함)
    for entry in 사람별_detail:
        name = entry["name"]
        if not 기본공제대상자.get(name, False):
            continue
        p = entry["_p"]
        a = year - p["birth_year"] if not entry["_is_self"] else (year - taxpayer["birth_year"])
        disabled = p.get("disabled", False) if not entry["_is_self"] else taxpayer.get("disabled", False)
        if a >= 70:
            경로우대_대상.add(name)
        if disabled:
            장애인_대상.add(name)

    # 부녀자 요건
    spend = taxpayer.get("comprehensive_income", 0)
    sex = taxpayer.get("sex", "남")
    has_spouse = taxpayer.get("has_spouse", False)
    hh = bool(taxpayer.get("household_head", False))

    if sex == "여" and spend <= 30_000_000:
        if has_spouse:
            부녀자_대상 = True
        elif not has_spouse and hh:
            # 배우자 없는 기본공제대상 부양가족(배우자 제외) 1명 이상
            fam_deps = [e for e in 사람별_detail
                        if not e["_is_self"] and e["_relation"] != "배우자" and 기본공제대상자.get(e["name"], False)]
            if len(fam_deps) >= 1:
                부녀자_대상 = True

    # 한부모 요건: 배우자 없음 & 기본공제대상 직계비속/입양자 1명 이상
    if not has_spouse:
        child_deps = [e for e in 사람별_detail
                      if not e["_is_self"] and e["_relation"] in ("직계비속", "입양자") and 기본공제대상자.get(e["name"], False)]
        if len(child_deps) >= 1:
            한부모_대상 = True

    # 사람별 추가공제 구성
    for entry in 사람별_detail:
        name = entry["name"]
        if not 기본공제대상자.get(name, False):
            continue
        extra = []
        if name in 경로우대_대상:
            extra.append({"항목": "경로우대", "금액": 1_000_000})
        if name in 장애인_대상:
            extra.append({"항목": "장애인", "금액": 2_000_000})
        if entry["_is_self"] and 부녀자_대상 and not 한부모_대상:
            extra.append({"항목": "부녀자", "금액": 500_000})
        if entry["_is_self"] and 한부모_대상:
            extra.append({"항목": "한부모", "금액": 1_000_000})
        entry["추가공제"] = extra
    return spend


def _personal_deduction_result(기본공제대상자, 사람별_detail, spend):
    기본공제_금액 = sum(1_500_000 for e in 사람별_detail if 기본공제대상자.get(e["name"], False))
    추가공제_금액 = sum(e["금액"] for entry in 사람별_detail for e in entry["추가공제"])

    공제전합계 = 기본공제_금액 + 추가공제_금액
    인적공제 = min(공제전합계, spend)  # 제51조④: comprehensive_income 초과분 없음

    # 사람별 출력: 본인 맨 앞, 추가공제 항목 정리, 소득처리내역 포함
    결과_사람별 = []
    for entry in 사람별_detail:
        name = entry["name"]
        추가목록 = [{"항목": e["항목"], "금액": e["금액"]} for e in entry["추가공제"]]
        사람별항목 = {
            "name": name,
            "기본공제": 기본공제대상자.get(name, False),
            "사유": entry["사유"],
            "추가공제": 추가목록,
        }
        # 소득처리내역(income_items 사용 시)
        p = entry.get("_p", {})
        if p.get("_income_processing") is not None:
            사람별항목["소득처리내역"] = p["_income_processing"]
        결과_사람별.append(사람별항목)

    return {
        "결과": {
            "기본공제": 기본공제_금액,
            "추가공제": 추가공제_금액,
            "공제 전 합계": 공제전합계,
            "인적공제": 인적공제,
            "사람별": 결과_사람별,
        },
        "근거": "소득세법 제50조·제51조·제53조",
    }


def personal_deduction(year, taxpayer, persons):
    """종합소득 인적공제(기본공제·추가공제). 소득세법 제50조·제51조·제53조.

    입력:
      year: 귀속연도(2016~2027). 2027 귀속부터 배우자·부양가족 소득 요건이 소득금액 300만원(근로소득만 있으면 총급여 750만원) 이하
        (제50조①2호·3호, 법률 제22151호 부칙 제20조 — 시행 전 과세기간은 종전 100만원·500만원)
      taxpayer: {sex, birth_year, has_spouse, household_head(False), comprehensive_income, disabled(False)}
      persons: [{name, relation, birth_year, income(0), wage_only_gross(없으면 생략), disabled(False), cohabiting(True),
                 income_items([{kind, amount}])}] — income_items가 있으면 income/wage_only_gross 대신 사용.
        relation: 배우자|직계존속|직계비속|입양자|형제자매|수급자|위탁아동 (동의어: 아들·딸·자녀→직계비속, 부친·모친·부모→직계존속 등)
    결과: {"기본공제", "추가공제", "공제 전 합계", "인적공제", "사람별": [{name, 기본공제(bool), 사유(str|null), 추가공제:[{항목, 금액}], 소득처리내역(선택)}]}
    """
    if year not in rate_years("income.dependent_limits"):
        return input_error(f"year={year}은(는) 지원 범위(2016~2027) 밖", kind=errors.year_kind(year))
    소득한도, 총급여한도 = income_value("income.dependent_limits", year)
    error = _validate_personal_family(taxpayer, persons)
    if error:
        return error

    # income_items 처리: rules 로드
    rules = _load_income_rules()

    # 사람별 소득 처리 — 입력 dict를 복사해 내부 값(_effective_income 등)을 덧붙이지 않음
    persons_copy = [dict(p) for p in persons]
    error = _prepare_dependent_incomes(year, persons_copy, rules)
    if error:
        return error

    기본공제대상자, 사람별_detail = _basic_deductions(year, taxpayer, persons_copy, 소득한도, 총급여한도)
    spend = _additional_deductions(year, taxpayer, 기본공제대상자, 사람별_detail)
    return _personal_deduction_result(기본공제대상자, 사람별_detail, spend)
