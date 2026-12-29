"""특별세액공제 도구에서 지출을 검증하고 보험료·의료비·교육비를 계산해 표준세액공제와 비교한다."""

from typing import Any

from .. import errors
from ... import vocab
from ..errors import input_error
from ..exact import exact as _x, floor_won as _floor
from ..rate_table import rate_years
from ._data import income_value
from .personal import ALLOWED_RELATIONS, RELATION_SYNONYMS


PRESCHOOL_INSTITUTIONS = ("유치원", "어린이집", "체육시설", "학원")      # 2027 지급분 교육비_취학전의 지급처


# ── 특별세액공제 ────────────────────────────────────────────────────
_KNOWN_KINDS = {
    "보장성보험", "장애인전용보장성보험",
    "의료비", "안경", "산후조리원",
    "미숙아·선천성이상아", "난임시술", "미용성형·건강증진",
    "교육비_취학전", "교육비_초중고", "교복", "체험학습",
    "교육비_대학", "대입전형료", "교육비_대학원",
    "직업훈련", "학자금상환", "직계비속학자금대출지급",
    "특수교육비", "발달재활서비스",
    "예체능학원_초등저학년",
}


def _validate_relations(persons):
    """persons 목록의 relation을 검증·정규화한다.

    반환: (문제가 있으면 문제 문자열 목록, 없으면 None).
    동의어는 허용값으로 매핑하고, 매핑에도 없는 값은 거부한다."""
    problems = []
    for p in persons:
        rel = p.get("relation", "")
        if rel in ALLOWED_RELATIONS:
            continue
        canon = RELATION_SYNONYMS.get(rel)
        if canon is not None:
            p["relation"] = canon  # 동의어 → 정식값 치환
            continue
        problems.append(
            f"persons[{persons.index(p)}].relation='{rel}'은(는) 허용값이 아님 "
            f"— 허용: {', '.join(ALLOWED_RELATIONS)}"
        )
    return problems if problems else None


def _is_basic_dependent(p, 기본공제대상자_map):
    """기본공제대상자 판정 (basic_dependent 오버라이드 지원)."""
    if p.get("basic_dependent") is not None:
        return p["basic_dependent"]
    rel = p["relation"]
    if rel == "본인":
        return True
    if not p.get("income_ok", True):
        return False
    if p.get("disabled", False):
        return True
    if rel == "배우자":
        return True
    if rel in ("직계비속", "입양자"):
        return p["age"] <= 20
    if rel == "형제자매":
        return p["age"] <= 20 or p["age"] >= 60
    if rel == "직계존속":
        return p["age"] >= 60
    # 위탁아동·수급자 등: 나이 무관
    return True


def _age_at_year_start(p, year=None):
    """과세기간 개시일(1월 1일) 현재 만 나이.

    제59조의4②2호나목(2024~)·제12조3호머목2) "과세기간 개시일 현재 6세 이하" 판정용.
    age_at_year_start가 있으면 그 값, birth_date(YYYY-MM-DD)와 year가 있으면 1월 1일 기준 계산,
    둘 다 없으면 age(과세기간 종료일 현재 만 나이)를 그대로 쓴다 — 종료일 6세 이하면 개시일에도 6세 이하,
    8세 이상이면 개시일에도 7세 이상이라 결론이 같다. 종료일 7세는 개시일 6세·7세가 갈리므로
    special_tax_credit 입력 검사에서 age_at_year_start 또는 birth_date를 묻는다.
    """
    if p.get("age_at_year_start") is not None:
        return int(p["age_at_year_start"])
    bd = p.get("birth_date")
    if bd and year:
        by, bm, bdd = (int(x) for x in str(bd)[:10].split("-"))
        return year - by - (1 if (bm, bdd) > (1, 1) else 0)
    return int(p.get("age", 0))


def _validate_special_inputs(year, earner_type, persons, expenses):
    problems = []

    # ── 입력 검사 ──────────────────────────────────────────────────────────
    if earner_type != "근로":
        return input_error(f"earner_type='{earner_type}'은(는) 지원하지 않음 — '근로'만 계산",
                           kind=errors.OUT_OF_RANGE if earner_type in ("일용근로", "근로소득없음") else errors.INPUT)

    if year not in rate_years("income.preschool_institution"):      # 2027: 제59조의4는 제3항제1호라목(취학 전 아동 학원)만 개정 — engine/verified2027.py
        problems.append(errors.year_problem(year, f"year={year}은(는) 지원 범위(2016~2027) 밖"))

    # 본인 수 검사
    본인_list = [p for p in persons if p.get("relation") == "본인"]
    if len(본인_list) == 0:
        problems.append("본인(relation='본인')이 없음")
    elif len(본인_list) > 1:
        problems.append("본인(relation='본인')이 2명 이상")

    # name 중복 검사
    names_seen = {}
    for p in persons:
        n = p.get("name", "")
        if n in names_seen:
            problems.append(f"name 중복: '{n}'")
        names_seen[n] = names_seen.get(n, 0) + 1

    # expense.person 존재 검사 + reimbursed 검증 + 모르는 kind 검사
    person_names = {p["name"] for p in persons}
    for i, e in enumerate(expenses):
        k = e.get("kind", "")
        if k not in _KNOWN_KINDS:
            problems.append(f"지출 {i+1}: kind='{k}'은(는) 지원하지 않음 — 다음 중 하나: {', '.join(sorted(_KNOWN_KINDS))}")
            continue
        pn = e.get("person", "")
        if pn not in person_names:
            problems.append(f"지출 {i+1}: person='{pn}'이(가) persons 목록에 없음")
        amt = e.get("amount", 0)
        if isinstance(amt, bool) or not isinstance(amt, int):
            problems.append(f"지출 {i+1}: amount={amt!r} — 원 단위 정수로 넣으세요(예: 1500000 — 쉼표·소수점 없이)")
            continue
        reb = e.get("reimbursed", 0)
        if isinstance(reb, bool) or not isinstance(reb, int):
            problems.append(f"지출 {i+1}: reimbursed={reb!r} — 보전받은 금액을 원 단위 정수로 넣으세요(없으면 0)")
            continue
        if reb > amt:
            problems.append(f"지출 {i+1}: reimbursed({e.get('reimbursed', 0)}) > amount({e.get('amount', 0)})")

    # 6세 이하 의료비(2024~, 제59조의4②2호나목)는 과세기간 개시일 기준 — 종료일 7세는 개시일 6세·7세가 갈림
    if not problems and vocab.rule("특별세액공제_의료비", year).get("6세이하_특정"):
        _pd = {p.get("name"): p for p in persons}
        for i, e in enumerate(expenses):
            if e.get("kind") not in ("의료비", "안경", "미숙아·선천성이상아"):
                continue
            p = _pd.get(e.get("person"), {})
            if (p.get("relation") != "본인" and p.get("age") == 7
                    and p.get("age_at_year_start") is None and not p.get("birth_date")):
                problems.append(
                    f"지출 {i+1}: person='{p.get('name')}' age=7(과세기간 종료일 현재) — 의료비 6세 이하 특정지출"
                    f"(제59조의4②2호나목, 2024~)은 과세기간 개시일 현재 나이로 판정. "
                    f"age_at_year_start(1월 1일 현재 만 나이) 또는 birth_date(YYYY-MM-DD)를 넣을 것")

    # 초등 저학년 예체능학원(2026~, 제59조의4③1호마목): 종료일 현재 9세 미만 또는 2학년 이하
    if not problems and vocab.rule("특별세액공제_교육비", year).get("초등저학년_예체능"):
        _pd = {p.get("name"): p for p in persons}
        for i, e in enumerate(expenses):
            if e.get("kind") != "예체능학원_초등저학년":
                continue
            p = _pd.get(e.get("person"), {})
            if p.get("age", 0) >= 9 and p.get("school_grade") is None:
                problems.append(
                    f"지출 {i+1}: person='{p.get('name')}' age={p.get('age')} — 예체능학원 교육비(제59조의4③1호마목)는 "
                    f"과세기간 종료일 현재 9세 미만 또는 2학년 이하 초등학생만 해당. school_grade(학년)를 넣을 것")

    # 2027.1.1. 이후 지급하는 취학 전 아동 교육비: 학원은 '예능을 교습하는 학원으로서 대통령령으로 정하는 학원'만(제59조의4③1호라목, 법률 제22151호 부칙 제22조).
    # 대통령령이 공포되기 전이라 학원 지급분은 계산하지 않는다 — 지급처(institution)를 받아 그 경우만 막는다.
    if not problems and income_value("income.preschool_institution", year):
        for i, e in enumerate(expenses):
            if e.get("kind") != "교육비_취학전" or e.get("paid_before_2027"):
                continue
            inst = e.get("institution")
            if inst not in PRESCHOOL_INSTITUTIONS:
                problems.append(f"지출 {i+1}: 교육비_취학전 — 2027.1.1. 이후 지급분은 지급처 institution({'·'.join(PRESCHOOL_INSTITUTIONS)})이 필요함"
                                "(학원은 예능 학원으로서 대통령령으로 정하는 학원만 공제 — 제59조의4제3항제1호라목 개정). "
                                "2026.12.31.까지 지급한 교육비면 paid_before_2027=true(종전 규정, 부칙 제22조)")
            elif inst == "학원":
                problems.append(errors.RangeProblem(f"지출 {i+1}: 교육비_취학전(학원) — 2027.1.1. 이후 지급분은 '예능을 교습하는 학원으로서 대통령령으로 정하는 학원'만 공제 대상인데 "
                                "그 대통령령이 대조일(2026-12-24) 현재 공포되지 않아 계산하지 않음. 유치원·어린이집·체육시설 지급분은 나눠 넣으면 계산"))

    if problems:
        return input_error(*problems)

    # persons.relation 검증·정규화 (동의어 매핑, 허용값 밖은 거부)
    rel_problems = _validate_relations(persons)
    if rel_problems:
        return input_error(*rel_problems)


def _insurance_amounts(expenses, persons_dict, 기본공제대상자, problems):
    # ── 보험료 (제59조의4①) ──────────────────────────────────────────────
    일반대상 = 0
    장애인전용대상 = 0
    for e in expenses:
        k = e["kind"]
        pn = e["person"]
        if k == "보장성보험":
            if 기본공제대상자.get(pn, False):
                일반대상 += e["amount"]
        elif k == "장애인전용보장성보험":
            p = persons_dict.get(pn, {})
            if not p.get("disabled", False):
                problems.append(f"장애인전용보장성보험: person='{pn}'은(는) 장애인이 아님")
                continue
            if 기본공제대상자.get(pn, False):
                장애인전용대상 += e["amount"]
            else:
                problems.append(f"장애인전용보장성보험: person='{pn}'은(는) 기본공제대상자 아님")
    return 일반대상, 장애인전용대상


def _insurance_credit(year, 일반대상, 장애인전용대상):
    voc_p = vocab.rule("특별세액공제_보험료", year)
    일반한도 = voc_p["그룹_한도"]
    장애인한도 = voc_p["그룹_한도"]
    일반대상 = min(일반대상, 일반한도)
    장애인전용대상 = min(장애인전용대상, 장애인한도)
    일반공제액 = _floor(일반대상, voc_p["일반_율"])
    장애인전용공제액 = _floor(장애인전용대상, voc_p["장애인전용_율"])
    보험료공제 = 일반공제액 + 장애인전용공제액
    return 보험료공제, {
        "일반_대상액": 일반대상, "장애인전용_대상액": 장애인전용대상,
        "일반_공제액": 일반공제액, "장애인전용_공제액": 장애인전용공제액,
    }


def _medical_credit(year, total_salary, expenses, persons_dict, 기본공제대상자, voc_m):
    # ── 의료비 (제59조의4②) ──────────────────────────────────────────────
    의료비일반 = 0       # 1호 후보 (일반 지출)
    의료비특정 = 0       # 2호 후보 (특정 지출)
    의료비미숙아 = 0     # 3호 후보 (2022~)
    의료비난임 = 0       # 4호 후보 (2022~), 3호 (2017~2021), 2호 (2016)
    문턱 = total_salary * voc_m["문턱_비율"]
    일반한도_m = voc_m["일반_한도"]
    안경한도 = voc_m["안경_한도"]

    def _의료비_특정대상(p):
        """제59조의4②2호 대상자 여부.
        본인 / 과세기간 종료일 현재 65세 이상 / 장애인 / 중증질환자·희귀난치성질환자·결핵환자(2018~,
        2017.12.19 개정) / 과세기간 개시일 현재 6세 이하(2024~). 2016~2017 중증질환자는 1호 일반."""
        if p.get("relation") == "본인":
            return True
        if voc_m.get("6세이하_특정") and _age_at_year_start(p, year) <= 6:
            return True
        severe = p.get("severe_illness", False) and voc_m.get("중증_특정", False)
        return p.get("age", 0) >= 65 or p.get("disabled", False) or severe

    안경_사람별 = {}
    for e in expenses:
        k = e["kind"]
        pn = e["person"]
        amount = max(0, e["amount"] - e.get("reimbursed", 0))

        # 미숙아·선천성이상아 의료비는 2022년부터 3호(20%)로 따로 공제. 그 전에는 일반 의료비와 같이 1·2호로 분류.
        if k == "미숙아·선천성이상아" and not voc_m.get("미숙아_율", 0):
            k = "의료비"

        if k == "의료비":
            if _의료비_특정대상(persons_dict.get(pn, {})):
                의료비특정 += amount
            else:
                의료비일반 += amount

        elif k == "안경":
            # 1명당 연 50만원(영 제118조의5①4호) — 사람별로 모은 뒤 아래에서 한도 적용·분류
            안경_사람별[pn] = 안경_사람별.get(pn, 0) + amount

        elif k == "산후조리원":
            if not voc_m.get("산후조리", False):
                continue
            if not 기본공제대상자.get(pn, False):
                continue
            상한 = voc_m.get("산후조리_총급여_상한")
            if 상한 is not None and total_salary > 상한:
                continue
            의료비일반 += min(amount, voc_m["산후조리_한도"])

        elif k == "미숙아·선천성이상아":
            의료비미숙아 += amount

        elif k == "난임시술":
            의료비난임 += amount

        elif k == "미용성형·건강증진":
            pass  # 공제 제외

    # 안경·콘택트렌즈: 기본공제대상자(나이·소득 무관) 1명당 연 50만원 한도 후, 사람에 따라 1호·2호 분류
    의료비_한도판단 = []
    for pn, 합 in 안경_사람별.items():
        인정 = min(합, 안경한도)
        if 합 > 안경한도:
            의료비_한도판단.append({"항목": "안경", "결론": (
                f"'{pn}' 안경·콘택트렌즈 합계 {합:,}원 → 1명당 연 {안경한도:,}원 한도로 {인정:,}원 인정"
                "(같은 person의 지출을 합산)"), "근거": "소득세법 시행령 제118조의5①4호"})
        if _의료비_특정대상(persons_dict.get(pn, {})):
            의료비특정 += 인정
        else:
            의료비일반 += 인정

    # 미달액 순서로 1호→2호→3호→4호 공제대상 계산
    미달액 = max(0, 문턱 - 의료비일반)
    h1_target = min(max(0, 의료비일반 - 문턱), 일반한도_m)

    h2_target = max(0, 의료비특정 - 미달액)
    미달액 = max(0, 미달액 - 의료비특정)

    h3_target = max(0, 의료비미숙아 - 미달액)
    미달액 = max(0, 미달액 - 의료비미숙아)

    h4_target = max(0, 의료비난임 - 미달액)

    미숙아율 = voc_m.get("미숙아_율", 0)
    난임율 = voc_m.get("난임_율", 0)
    의료비공제 = _floor((_x(h1_target) + h2_target) * _x(0.15) +
                       _x(h3_target) * _x(미숙아율) + _x(h4_target) * _x(난임율))
    계산 = {
        "문턱": 문턱,
        "일반": 의료비일반,
        "특정": 의료비특정,
        "미숙아": 의료비미숙아,
        "난임": 의료비난임,
        "1호_공제대상": h1_target,
        "2호_공제대상": h2_target,
        "3호_공제대상": h3_target,
        "4호_공제대상": h4_target,
        "공제율": {"1호": 0.15, "2호": 0.15,
                   "3호": 미숙아율 if 미숙아율 else None,
                   "4호": 난임율 if 난임율 else None},
    }
    return 의료비공제, 계산, 의료비_한도판단


def _education_credit(persons, expenses, voc_e):
    # ── 교육비 (제59조의4③) ──────────────────────────────────────────────
    교육비대상합계 = 0
    사람별 = []
    교육비_한도판단 = []
    체험할아이면 = voc_e.get("체험학습", False)
    학자금상환이면 = voc_e.get("학자금상환", False)
    대입전형료이면 = voc_e.get("대입전형료", False)
    초등저학년예체능이면 = voc_e.get("초등저학년_예체능", False)  # 2026~ 1호마목
    부양가족소득요건 = voc_e.get("부양가족_소득요건", True)  # 2026~ false

    취학전초중고한도 = voc_e["취학전초중고_한도"]
    대학한도 = voc_e["대학_한도"]

    for p in persons:
        name = p["name"]
        rel = p["relation"]
        age = p["age"]
        disabled = p.get("disabled", False)
        income_ok = p.get("income_ok", True)

        person_total = 0
        취학전초중고합 = 0  # 취학전+초중고 (교복·체험학습은 따로 모아 1명당 한도 적용 후 300만원 한도에 합산)
        교복합 = 0
        체험합 = 0
        대학합 = 0
        for e in expenses:
            if e["person"] != name:
                continue
            kind = e["kind"]
            amount = max(0, e["amount"] - e.get("reimbursed", 0) - e.get("tax_exempt_subsidy", 0))

            # 본인 외 제외 항목
            if kind in ("교육비_대학원", "직업훈련"):
                if rel == "본인":
                    person_total += amount
                continue
            if kind == "학자금상환":
                if 학자금상환이면 and rel == "본인":
                    person_total += amount
                continue
            if kind == "직계비속학자금대출지급":
                continue  # 2017~ 공제 제외
            if kind == "특수교육비":
                if disabled:
                    person_total += amount
                continue
            if kind == "발달재활서비스":
                if disabled and age < 18:
                    person_total += amount
                continue
            if rel == "직계존속" and kind not in ("특수교육비", "발달재활서비스"):
                continue

            # 부양가족 소득 요건 (2026~ 폐지)
            if rel != "본인" and rel in ("배우자", "직계비속", "입양자", "위탁아동", "형제자매"):
                if 부양가족소득요건 and not income_ok:
                    continue

            _교육종류 = ("교육비_취학전", "교육비_초중고", "교복", "체험학습",
                         "교육비_대학", "대입전형료", "특수교육비", "발달재활서비스")
            if rel == "본인":
                if kind in _교육종류:
                    person_total += amount
            elif rel in ("배우자", "직계비속", "입양자", "위탁아동", "형제자매"):
                # 한도는 모두 학생 1명당 연 금액 — 항목별이 아니라 사람별로 합산한 뒤 적용
                if kind == "교복":
                    교복합 += amount
                elif kind == "체험학습":
                    if 체험할아이면:
                        체험합 += amount
                elif kind in ("교육비_취학전", "교육비_초중고"):
                    취학전초중고합 += amount
                elif kind == "예체능학원_초등저학년":
                    if 초등저학년예체능이면 and (age < 9 or (p.get("school_grade") is not None
                                                            and int(p["school_grade"]) <= 2)):
                        취학전초중고합 += amount
                elif kind in ("교육비_대학", "대입전형료"):
                    if kind == "대입전형료" and not 대입전형료이면:
                        continue
                    대학합 += amount

        if rel != "본인":
            # 교복 1명당 연 50만원(영 제118조의6①4호), 체험학습 1명당 연 30만원(같은 항 6호, 2017~)
            교복인정 = min(교복합, voc_e["교복_한도"])
            체험인정 = min(체험합, voc_e["체험학습_한도"])
            # 취학전·초중고(교복·체험학습 포함) 1명당 연 300만원, 대학생 1명당 연 900만원(법 제59조의4③1호 단서)
            초중고인정 = min(취학전초중고합 + 교복인정 + 체험인정, 취학전초중고한도)
            대학인정 = min(대학합, 대학한도)
            person_total += 초중고인정 + 대학인정
            for _항목, _합, _인정, _한도 in (("교복", 교복합, 교복인정, voc_e["교복_한도"]),
                                             ("체험학습", 체험합, 체험인정, voc_e["체험학습_한도"]),
                                             ("교육비_대학", 대학합, 대학인정, 대학한도)):
                if _합 > _한도:
                    교육비_한도판단.append({"항목": _항목, "결론": (
                        f"'{name}' {_항목} 합계 {_합:,}원 → 1명당 연 {_한도:,}원 한도로 {_인정:,}원 인정"
                        "(같은 person의 지출을 합산. person이 같으면 같은 사람으로 봄)"),
                        "근거": "소득세법 제59조의4③1호 단서, 시행령 제118조의6①4·6호"})

        사람별.append({"name": name, "대상액": person_total, "한도": None, "공제대상": person_total})
        교육비대상합계 += person_total

    교육비공제 = _floor(교육비대상합계, voc_e["율"])
    return 교육비공제, {"사람별": 사람별, "공제대상_합계": 교육비대상합계}, 교육비_한도판단


def _append_expense_notes(
    판단, expenses, persons_dict, 기본공제대상자, year, total_salary, voc_m, voc_e, 교육비대상합계,
):
    for e in expenses:
        k = e["kind"]
        pn = e["person"]
        p = persons_dict.get(pn, {})
        rel = p.get("relation")
        age = p.get("age", 0)
        disabled = p.get("disabled", False)

        if k == "보장성보험":
            if not 기본공제대상자.get(pn, False):
                판단.append({"항목": k, "결론": "기본공제대상자 아님 — 보험료 공제 제외",
                             "근거": "소득세법 제50조①"})
        elif k == "장애인전용보장성보험":
            if not p.get("disabled", False):
                판단.append({"항목": k, "결론": "장애인이 아닌 사람의 장애인전용보장성보험 — 오류 처리됨",
                             "근거": "소득세법 제59조의4①1호"})
            elif not 기본공제대상자.get(pn, False):
                판단.append({"항목": k, "결론": "기본공제대상자 아님 — 보험료 공제 제외",
                             "근거": "소득세법 제50조①"})
        elif k == "산후조리원":
            if not voc_m.get("산후조리", False):
                판단.append({"항목": k, "결론": f"{year}년 산후조리원 공제 대상 아님",
                             "근거": "소득세법 시행령 제118조의5①7호"})
            elif voc_m.get("산후조리_총급여_상한") is not None and total_salary > voc_m["산후조리_총급여_상한"]:
                판단.append({"항목": k, "결론": f"총급여 {total_salary:,}원이 상한 {voc_m['산후조리_총급여_상한']:,}원 초과 — 산후조리원 공제 제외",
                             "근거": "소득세법 시행령 제118조의5①7호, 부칙"})
        elif k == "체험학습":
            if not voc_e.get("체험학습", False):
                판단.append({"항목": k, "결론": f"{year}년 체험학습 공제 대상 아님",
                             "근거": "소득세법 시행령 제118조의6①6호"})
        elif k == "학자금상환":
            if not voc_e.get("학자금상환", False):
                판단.append({"항목": k, "결론": f"{year}년 학자금상환 공제 대상 아님",
                             "근거": "소득세법 제59조의4③2호라목"})
        elif k == "대입전형료":
            if not voc_e.get("대입전형료", False):
                판단.append({"항목": k, "결론": f"{year}년 대입전형료 공제 대상 아님",
                             "근거": "소득세법 제59조의4③1호가목, 시행령 제118조의6①7호"})
        elif k == "예체능학원_초등저학년":
            if not voc_e.get("초등저학년_예체능", False):
                판단.append({"항목": k, "결론": f"{year}년 초등학생 예체능학원·체육시설 수강료 공제 대상 아님(2026~)",
                             "근거": "소득세법 제59조의4③1호마목"})
            elif rel not in ("배우자", "직계비속", "입양자", "위탁아동", "형제자매"):
                판단.append({"항목": k, "결론": "직계비속등(1호) 대상 항목 — 공제 제외",
                             "근거": "소득세법 제59조의4③1호마목"})
            elif not (age < 9 or (p.get("school_grade") is not None and int(p["school_grade"]) <= 2)):
                판단.append({"항목": k, "결론": f"'{pn}' 종료일 현재 9세 이상·3학년 이상 — 공제 제외",
                             "근거": "소득세법 제59조의4③1호마목"})
            else:
                판단.append({"항목": k, "결론": (
                    "예능학원(학원법 시행령 별표 2 예능분야)·체육시설의 월 단위·주 1회 이상 교습과정 수강료만 해당. "
                    "취학전·초중고 1명당 연 300만원 한도에 합산"),
                    "근거": "소득세법 제59조의4③1호마목, 시행령 제118조의6⑩"})
        elif k == "직계비속학자금대출지급":
            판단.append({"항목": k, "결론": "직계비속등이 학자금 대출로 낸 교육비 — 공제 제외(2017~)",
                         "근거": "소득세법 제59조의4③1호 단서"})
        elif k == "미용성형·건강증진":
            판단.append({"항목": k, "결론": "미용·성형·건강증진 의료비 — 공제 제외",
                         "근거": "소득세법 시행령 제118조의5②"})
        elif k == "의료비":
            # 의료비는 소득·나이 무관 공제대상(제59조의4② 괄호)
            if (p.get("severe_illness") and not voc_m.get("중증_특정", False) and p.get("relation") != "본인"
                    and not (age >= 65 or disabled)):
                판단.append({"항목": k, "결론": f"{year}년은 중증질환자 등 의료비가 특정의료비(2호)가 아님 — 2018년부터(2017.12.19 개정). 일반 의료비(1호, 연 700만원 한도)로 계산",
                             "근거": "소득세법 제59조의4②1호(2017.12.19 개정 전)"})
            if voc_m.get("6세이하_특정") and p.get("relation") != "본인" and _age_at_year_start(p, year) <= 6 \
                    and not (p.get("age", 0) >= 65 or p.get("disabled") or p.get("severe_illness")):
                판단.append({"항목": k, "결론": f"'{pn}' 과세기간 개시일 현재 {_age_at_year_start(p, year)}세(6세 이하) — 특정의료비(2호, 한도 없음)",
                             "근거": "소득세법 제59조의4②2호나목(2024~)"})
        elif k == "미숙아·선천성이상아":
            if not voc_m.get("미숙아_율", 0):
                판단.append({"항목": k, "결론": f"{year}년은 미숙아·선천성이상아 의료비 별도 공제율(20%) 전 — 일반·특정 의료비(15%)로 분류",
                             "근거": "소득세법 제59조의4②3호(2022~)"})
        elif k == "교육비_대학원":
            if rel != "본인":
                판단.append({"항목": k, "결론": "본인 외 대학원 교육비 — 공제 제외",
                             "근거": "소득세법 제59조의4③1호 단서·2호나목"})
        elif k == "직업훈련":
            if rel != "본인":
                판단.append({"항목": k, "결론": "본인 외 직업훈련 교육비 — 공제 제외",
                             "근거": "소득세법 제59조의4③2호다목"})
        elif k == "발달재활서비스":
            if disabled and age >= 18:
                판단.append({"항목": k, "결론": "발달재활서비스: 종료일 현재 18세 이상 — 공제 제외",
                             "근거": "소득세법 제59조의4③3호나목"})
        elif k == "특수교육비":
            if not disabled:
                판단.append({"항목": k, "결론": "장애인이 아닌 사람의 특수교육비 — 공제 제외",
                             "근거": "소득세법 제59조의4③3호가·다목"})
        elif k in ("교육비_취학전", "교육비_초중고", "교육비_대학", "교육비_대학원", "교복", "체험학습", "대입전형료"):
            # company subsidy 판단
            employer_subsidy = e.get("employer_subsidy", 0)
            tax_exempt_subsidy = e.get("tax_exempt_subsidy", 0)
            if employer_subsidy > 0:
                판단.append({"항목": k, "결론": f"회사 지급 학자금 {employer_subsidy:,}원은 근로소득으로 과세되므로 교육비에서 차감하지 않음(시행령 제118조의6②은 소득세·증여세 비과세 학자금·장학금만 제외)",
                             "근거": "소득세법 시행령 제118조의6②"})
            if tax_exempt_subsidy > 0:
                판단.append({"항목": k, "결론": f"비과세 학자금·장학금 {tax_exempt_subsidy:,}원 차감",
                             "근거": "소득세법 시행령 제118조의6②"})

    # 교육비 지출이 하나라도 있으면 employer_subsidy 입력 여부와 무관하게 규칙을 항상 표기
    _교육비_종류 = ("교육비_취학전", "교육비_초중고", "교육비_대학", "교육비_대학원",
                   "교복", "체험학습", "대입전형료", "특수교육비", "발달재활서비스")
    if any(e.get("kind") in _교육비_종류 for e in expenses) and 교육비대상합계 > 0:
        판단.append({"항목": "교육비(일반)", "결론": (
            "회사·학교 등에서 받은 학자금·보조금: 근로소득으로 과세된 것은 교육비에서 차감하지 않음, "
            "소득세·증여세 비과세인 장학금·학자금만 차감(시행령 제118조의6②). "
            "차감 전 금액을 amount에 넣고 보조금은 employer_subsidy/tax_exempt_subsidy에 넣을 것"
        ), "근거": "소득세법 시행령 제118조의6②"})


def special_tax_credit(
    year: int,
    earner_type: str,
    total_salary: int,
    persons: list,
    expenses: list,
    wage_computed_tax: int | None = None,
    monthly_rent_credit: int = 0,
    donation_credit: int = 0,
    special_income_deduction: int = 0,
):
    """근로소득자 특별세액공제(보험료·의료비·교육비)와 표준세액공제 비교.

    연도별 한도·대상(소득세법 제59조의4, 시행령 제118조의5·제118조의6):
      의료비 — 일반(1호) 연 700만원. 특정(2호): 본인·종료일 65세 이상·장애인(전 연도),
        중증질환자 등(2018~), 개시일 현재 6세 이하(2024~). 미숙아·선천성이상아 20%(2022~),
        난임 20%(2017~2021)·30%(2022~). 안경·콘택트렌즈 1명당 연 50만원, 산후조리원 출산 1회 200만원(2019~).
      교육비 — 1명당 연 한도(같은 person 지출 합산): 취학전·초중고 300만원(교복 50만원·체험학습
        30만원(2017~) 포함), 대학생 900만원. 대입전형료 2023~. 부양가족 소득요건 2025년까지.
        초등 저학년(종료일 9세 미만·2학년 이하) 예체능학원·체육시설 수강료 2026~(1호마목, 300만원 한도에 합산).
    """
    error = _validate_special_inputs(year, earner_type, persons, expenses)
    if error:
        return error

    persons_dict = {p["name"]: p for p in persons}

    # ── 기본공제대상자 판정 (보험료용) ──────────────────────────────────────
    기본공제대상자: dict[str, Any] = {}
    for p in persons:
        기본공제대상자[p["name"]] = _is_basic_dependent(p, 기본공제대상자)

    problems: list[str] = []
    일반대상, 장애인전용대상 = _insurance_amounts(expenses, persons_dict, 기본공제대상자, problems)
    if problems:
        return input_error(*problems)
    보험료공제, 보험료계산 = _insurance_credit(year, 일반대상, 장애인전용대상)

    voc_m = vocab.rule("특별세액공제_의료비", year)
    의료비공제, 의료비계산, 의료비_한도판단 = _medical_credit(year, total_salary, expenses, persons_dict, 기본공제대상자, voc_m)
    voc_e = vocab.rule("특별세액공제_교육비", year)
    교육비공제, 교육비계산, 교육비_한도판단 = _education_credit(persons, expenses, voc_e)

    # ── 합계 · 한도 · 표준세액공제 비교 ──────────────────────────────────
    특별합계 = 보험료공제 + 의료비공제 + 교육비공제

    한도초과액 = 0
    한도반영 = 특별합계
    if wage_computed_tax is not None:
        한도초과액 = max(0, 특별합계 + monthly_rent_credit - wage_computed_tax)
        한도반영 = max(0, 특별합계 - 한도초과액)

    항목별합계 = 한도반영 + donation_credit + monthly_rent_credit
    표준세액공제 = 130000
    표준적용가능 = special_income_deduction == 0
    if 표준적용가능:
        선택 = "항목별" if 항목별합계 >= 표준세액공제 else "표준세액공제"
    else:
        선택 = "항목별"

    적용세액공제 = 항목별합계 if 선택 == "항목별" else 표준세액공제

    # ── 판단_목록 ──────────────────────────────────────────────────────────
    판단 = list(교육비_한도판단) + list(의료비_한도판단)
    _append_expense_notes(
        판단, expenses, persons_dict, 기본공제대상자, year, total_salary, voc_m, voc_e, 교육비계산["공제대상_합계"],
    )

    return {
        "결과": {
            "보험료_세액공제": 보험료공제,
            "의료비_세액공제": 의료비공제,
            "교육비_세액공제": 교육비공제,
            "특별세액공제_합계": 특별합계,
            "한도초과액": 한도초과액,
            "특별세액공제_한도반영": 한도반영,
            "표준세액공제": 표준세액공제,
            "항목별_합계": 항목별합계,
            "표준세액공제_적용가능": 표준적용가능,
            "선택": 선택,
            "적용_세액공제": 적용세액공제,
        },
        "계산": {
            "보험료": 보험료계산,
            "의료비": 의료비계산,
            "교육비": 교육비계산,
            "기본공제대상자": 기본공제대상자,
        },
        "판단": 판단,
        "근거": "소득세법 제59조의4①②③⑨, 제61조①, 시행령 제118조의4·제118조의5·제118조의6·제119조의3",
    }
