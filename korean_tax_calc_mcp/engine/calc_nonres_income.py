"""비거주자 소득세 과세방법·종합과세 신고 — 소득세법 제121조 갈래 판정 → (종합과세만) 제122조 과세표준·세액 → 제124조 신고·납부.

국내사업장 해당 여부(제120조)·국내사업장 귀속 여부는 판정하지 않는다(입력). 세율·근로소득공제·근로소득세액공제는 거주자 연도표(engine.income.rates).
원문: 소득세법 제14조제3항, 제50조·제51조, 제59조·제59조의4, 제119조~제122조, 제124조, 제126조, 제156조(2016.1.1. 시행본 MST 177202, 현행 MST 280405).
해석: 서이46017-10750(2003.4.10. 국내사업장 귀속 금융소득은 거주자 방법 준용), 서면-2020-법령해석국조-3106(2020.11.5. 비거주자 주택임대소득도 제122조①로 분리과세 규정 준용),
기준-2020-법령해석소득-0076(2020.4.3. 비거주자 주택임대 비과세·총수입금액 특례는 거주자와 같게), 서면인터넷방문상담2팀-688(2008.4.15. 비거주자 국민연금보험료 소득공제 가능).
"""

from dataclasses import dataclass, field
from typing import Any

from .exact import trunc_won
from .income.rates import earned_deduction, earned_tax_credit, income_tax
from .rate_table import known_rate, rate_bounds

G = "nonres_income"
YEAR_FROM, YEAR_TO = rate_bounds(f"{G}.support")

# 이름: (제119조 호, 제156조제1항 원천징수 대상 호인지 — 퇴직·부동산등양도는 분류과세라 None)
KINDS: dict[str, tuple[str, bool | None]] = {
    "이자": ("제1호", True), "배당": ("제2호", True), "부동산": ("제3호", False), "선박등임대": ("제4호", True),
    "사업": ("제5호", True), "인적용역": ("제6호", True), "근로": ("제7호", False), "퇴직": ("제8호", None),
    "연금": ("제8호의2", False), "부동산등양도": ("제9호", None), "사용료": ("제10호", True),
    "유가증권양도": ("제11호", True), "기타": ("제12호", True),
}
_NRW_KIND = {"이자": "이자", "배당": "배당", "사용료": "사용료", "인적용역": "인적용역", "기타": "기타"}

BASIS = [
    "소득세법 제121조(비거주자에 대한 과세방법) — ② 국내사업장이 있거나 국내원천 부동산소득이 있으면 종합과세(제156조제1항 등으로 원천징수되는 소득 제외), ③ 국내사업장이 없으면 소득별 분리과세, ④ 국내사업장이 있어도 제156조제1항 원천징수 소득은 분리과세, ⑤ 인적용역소득이 있으면 확정신고로 종합과세 선택",
    "소득세법 제122조제1항 — 거주자 규정 준용. 다만 본인 외 인적공제, 제52조 특별소득공제, 제59조의2 자녀세액공제, 제59조의4 특별세액공제(⑨ 표준세액공제 포함, ⑩)는 하지 않음",
    "소득세법 제126조제5항 — 국내사업장이 없어도 근로소득(제119조제7호)·연금소득(제8호의2)은 거주자 규정 준용(같은 공제 제한)",
    "소득세법 제124조제1항 — 신고·납부는 거주자 규정 준용(제70조: 다음 해 5월 1일~31일, 제76조 기납부세액 공제). 단서: 과세표준에 든 제156조제7항 원천징수 소득(국내사업장이 있어도 원천징수하는 소득)의 원천징수세액은 제76조제3항제4호의 공제세액으로 봄",
    "소득세법 제156조제1항 — 국내사업장과 실질적으로 관련되지 않거나 귀속되지 않는 소득(국내사업장이 없는 비거주자에게 지급하는 금액 포함)은 지급할 때 원천징수",
    "소득세법 제51조제3항·제4항 — 인적공제 = 기본공제 + 추가공제, 종합소득금액을 넘는 부분은 없는 것으로 봄",
]

SCOPE_OUT = [
    "국내사업장 해당 여부(제120조)·국내사업장 귀속 여부·조세조약상 고정사업장 판정 — 사실 판단이라 입력으로 받음",
    "거주자·비거주자 판정(제1조의2, 시행령 제2조) — 입력(비거주자라고 보고 계산)",
    "필요경비 계산(시행령 제181조), 결손금·이월결손금",
    "국내사업장 귀속 이자·배당이 2천만원을 넘는 금융소득 종합과세(비교과세 제62조·배당가산) — financial_income_aggregate",
    "비거주자 구성원 일괄신고(제124조제2항), 공동사업 원천징수 배분(제121조제6항), 단체 구성원 과세(시행령 제180조의2제2항)",
    "중간예납 세액 계산, 가산세, 결정·경정(제125조), 2027 귀속 이후",
]


@dataclass
class Row:
    kind: str
    amount: int                  # 지급금액(수입금액). 근로는 총급여, 연금은 연금소득금액
    income_amount: int | None    # 종합과세 소득금액(필요경비 뺀 뒤). 없으면 amount
    pe_attributable: bool | None
    withheld_tax: int | None
    housing_rental_treatment: str | None
    separate_tax: int | None
    name: str


@dataclass
class Person:
    year: int
    has_pe: bool
    birth_year: int | None
    disabled: bool
    extra_claim: str | None
    other_deductions: int
    other_credits: int
    prepaid_tax: int


@dataclass
class Report:
    judgements: list[dict] = field(default_factory=list)
    checks: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    needed: list[str] = field(default_factory=list)
    handoffs: list[dict] = field(default_factory=list)


def label(row: Row) -> str:
    return row.name or f"{row.kind}소득"


def in_support(year: int) -> bool:
    return YEAR_FROM <= year <= YEAR_TO


def classify(p: Person, rows: list[Row]) -> tuple[str, list[tuple[Row, str, str]]]:
    """(사람 갈래, [(행, 행 갈래, 근거)]) — 사람 갈래: 종합(제121조②) / 분리(제121조③)."""
    real_estate = any(r.kind == "부동산" for r in rows)
    person = "종합" if (p.has_pe or real_estate) else "분리"
    out = []
    for r in rows:
        no, w156 = KINDS[r.kind]
        if w156 is None:
            out.append((r, "분류과세", f"제121조제2항 — 제119조{no} 소득은 거주자와 같은 방법으로 분류과세"))
        elif person == "분리":
            if r.kind in ("근로", "연금"):
                out.append((r, "거주자 준용(제126조⑤)", f"제121조제3항·제126조제5항 — 국내사업장이 없어도 제119조{no} 소득은 거주자 규정 준용(본인 공제만)"))
            elif r.kind == "부동산":  # 도달하지 않음(부동산이 있으면 종합)
                out.append((r, "종합과세", "제121조제2항"))
            else:
                out.append((r, "분리과세(원천징수)", f"제121조제3항 — 국내사업장이 없어 제119조{no} 소득별 분리과세, 지급할 때 원천징수(제156조제1항)"))
        elif not w156:
            out.append((r, "종합과세", f"제121조제2항 — 제119조{no} 소득은 제156조제1항 원천징수 대상이 아니라 종합과세"))
        elif p.has_pe and r.pe_attributable:
            out.append((r, "종합과세", f"제121조제2항 — 국내사업장에 귀속되는 제119조{no} 소득"))
        else:
            why = "국내사업장에 귀속되지 않는" if p.has_pe else "국내사업장이 없는 비거주자의"
            out.append((r, "분리과세(원천징수)", f"제121조제{'4' if p.has_pe else '3'}항 — {why} 제119조{no} 소득은 지급할 때 원천징수로 끝남(제156조제1항)"))
    return person, out


def _self_deduction(p: Person, total_income: int, extra: str | None, rep: Report | None) -> tuple[dict[str, int], int]:
    v = known_rate(f"{G}.self_deduction", p.year).value
    items = {"본인 기본공제": v["basic"]}
    if p.birth_year is not None and p.year - p.birth_year >= v["elderly_age"]:
        items["경로우대(본인 70세 이상)"] = v["elderly"]
    if p.disabled:
        items["장애인(본인)"] = v["disabled"]
    if extra == "부녀자":
        if total_income <= v["woman_income_limit"]:
            items["부녀자"] = v["woman"]
        elif rep is not None:
            rep.checks.append(f"부녀자공제(제51조제1항제3호)는 종합소득금액 {v['woman_income_limit']:,}원 이하일 때만 — 이번 종합소득금액 {total_income:,}원이라 다른 읽기도 넣지 않았습니다.")
    elif extra == "한부모":
        items["한부모"] = v["single_parent"]
    return items, sum(items.values())


def compute(p: Person, rows: list[Row], rep: Report, *, title: str, extra: str | None = None, notes: bool = True) -> dict[str, Any]:
    """종합과세(제122조) 또는 제126조⑤ 계산 — rows는 종합할 행만."""
    wages = [r for r in rows if r.kind == "근로"]
    gross = sum(r.amount for r in wages)
    wage_ded = earned_deduction(gross, p.year) if wages else 0
    wage_income = max(gross - wage_ded, 0)
    lines = []
    total = 0
    if wages:
        lines.append({"소득": "근로소득", "총급여": gross, "근로소득공제": wage_ded, "소득금액": wage_income})
        total += wage_income
    for r in rows:
        if r.kind == "근로":
            continue
        amt = r.amount if (r.kind == "연금" or r.income_amount is None) else r.income_amount
        if r.kind not in ("연금",) and r.income_amount is None and notes:
            rep.assumptions.append(f"{label(r)}: income_amount를 넣지 않아 수입금액 {r.amount:,}원을 그대로 소득금액으로 봤습니다(필요경비 0).")
        lines.append({"소득": label(r), "제119조": KINDS[r.kind][0], "소득금액": amt})
        total += amt
    items, personal = _self_deduction(p, total, extra, rep)
    personal_used = min(personal, total)
    other_used = min(p.other_deductions, total - personal_used)
    base = total - personal_used - other_used
    calc = income_tax(base, p.year)
    wage_credit = 0
    wage_tax = 0
    if wages and calc and total:
        wage_tax = trunc_won(calc, wage_income, div=total)
        wage_credit = min(earned_tax_credit(wage_tax, gross, year=p.year), calc)
    other_credit = min(p.other_credits, calc - wage_credit)
    decided = calc - wage_credit - other_credit
    withheld = sum(r.withheld_tax or 0 for r in rows)
    paid = withheld + p.prepaid_tax
    block: dict[str, Any] = {
        "구분": title,
        "소득금액_내역": lines,
        "종합소득금액": total,
        "인적공제": {**items, "합계": personal, "공제액(종합소득금액 한도)": personal_used},
        "그 밖의 소득공제(입력)": other_used,
        "특별소득공제": 0,
        "과세표준": base,
        "산출세액": calc,
        "세액공제": {
            "근로소득세액공제": wage_credit,
            "그 밖의 세액공제(입력)": other_credit,
            "자녀세액공제": 0,
            "특별세액공제(표준세액공제 포함)": 0,
        },
        "결정세액": decided,
        "기납부세액": {"원천징수세액": withheld, "중간예납 등(입력)": p.prepaid_tax, "합계": paid},
    }
    if wages:
        block["세액공제"]["근로소득 산출세액"] = wage_tax
    diff = decided - paid
    block["납부할 세액" if diff >= 0 else "환급받을 세액"] = abs(diff)
    block["거주자 계산과 다른 점"] = ("본인 외 인적공제(배우자·부양가족)·특별소득공제(제52조)·자녀세액공제(제59조의2)·특별세액공제(제59조의4, "
                                 "근로자 표준세액공제 13만원·그 밖 7만원 포함)는 하지 않음(제122조제1항 단서" + (", 제126조제5항 단서)" if "126" in title else ")"))
    if notes and any(r.withheld_tax is None for r in rows):
        rep.needed.append("withheld_tax(원천징수된 소득세) — 넣지 않은 행은 기납부세액을 0으로 봤습니다: "
                          + ", ".join(label(r) for r in rows if r.withheld_tax is None))
    return block


def handoff_separate(p: Person, r: Row, country: str | None) -> dict[str, Any]:
    if r.kind in _NRW_KIND:
        args: dict[str, Any] = {"income_kind": _NRW_KIND[r.kind], "amount": r.amount, "recipient_type": "개인",
                                "residence_country": country or "(거주지국)", "year": p.year}
        return {"소득": label(r), "도구": "nonresident_withholding", "인자": args,
                "안내": "원천징수세액(제156조제1항·조세조약 제한세율). 조약 제한세율은 korean-tax-mcp 조약 도구로 확인"}
    if r.kind == "유가증권양도":
        return {"소득": label(r), "도구": "nonresident_capital_gains_withholding",
                "인자": {"seller_type": "개인", "asset_kind": "(주식 종류)", "year": p.year, "gross_price": r.amount},
                "안내": "지급금액의 10%. 취득가액·양도비용이 확인되면 지급금액 10%와 양도차익 20% 중 적은 금액(제156조제1항, 제126조제1항제1호)"}
    return {"소득": label(r), "도구": None, "인자": None,
            "안내": "선박등임대·사업소득: 지급금액의 2%(제156조제1항 — 조세조약에 따라 사업소득으로 과세할 수 있는 소득은 제외). 조약상 고정사업장이 없으면 과세되지 않을 수 있음 — 조약 확인"}


def handoff_classified(p: Person, r: Row) -> dict[str, Any]:
    if r.kind == "퇴직":
        return {"소득": label(r), "도구": "retirement_income_tax", "인자": {"income": r.amount, "years_of_service": "(근속연수)"},
                "안내": "퇴직소득은 거주자와 같은 방법으로 분류과세(제121조제2항)"}
    return {"소득": label(r), "도구": "capital_gains_tax", "인자": {"base": "(양도소득 과세표준)", "asset_type": "(자산 종류)",
                                                               "acquisition_date": "(취득일)", "transfer_date": "(양도일)"},
            "안내": "부동산등양도소득은 거주자와 같은 방법으로 분류과세(제121조제2항). 단서: 비거주자(시행령 제180조의2제1항)는 원칙적으로 1세대1주택 비과세와 "
                    "장기보유특별공제 우대(제95조제2항 표 외의 부분 단서)를 받지 않으나, 제89조제1항제3호는 시행령 제154조제1항제2호나목·다목 요건을 갖춘 비거주자면 배제되지 않음. "
                    "단서에 드는 제89조제1항 호는 판마다 다름(2016.1.1. 시행본은 제3호만, 현행은 제3호·제4호) — 양도일 판을 law_article로 확인. "
                    "양수자가 법인(내국·외국법인)이면 원천징수(nonresident_capital_gains_withholding) — 부동산등양도소득을 지급하는 거주자·비거주자는 원천징수의무가 없음(제156조제1항)"}
