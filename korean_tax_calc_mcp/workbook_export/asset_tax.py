"""별도 신고서 틀이 없는 상속·국외증여·국외전출의 과표와 산출세액을 계산 시트에 쓴다."""

import re

from .. import vocab
from ..engine.calc_branch_exit import BASIC_DED, _FOREIGN_FLOOR
from ..engine.calc_inhgift import _rate_table, _parse_legal_share
from .tax_rates import bracket_formulas, write_brackets

TOOLS = {"inheritance_tax", "foreign_gift_tax", "emigration_exit_tax"}


def input_name(tool, path):
    if tool == "emigration_exit_tax":
        m = re.fullmatch(r"holdings\[(\d+)\]\.(market_value|acquisition_cost)", path)
        if m:
            kind = "시가" if m[2] == "market_value" else "취득가"
            return f"주식{int(m[1]) + 1}_{kind}"
    editable = {
        "inheritance_tax": (
            "estate_value",
            "deemed_estate",
            "debts",
            "public_charges",
            "nontaxable",
            "excluded",
            "prior_gifts_heirs",
            "prior_gifts_others",
            "business_farm_deduction",
            "bequest_to_non_heirs",
            "renounced_to_next",
            "prior_gift_deductions",
        ),
        "foreign_gift_tax": ("gift_value", "prior_gifts_same_donor", "assumed_debt", "prior_deduction_same_donor"),
    }
    return path if path in editable.get(tool, ()) else None


def _tax(ws, base, tax_cell, table, minimum=0):
    row = ws[tax_cell].row
    rate, deduction = bracket_formulas(base, table)
    ws[f"D{row}"] = "세율 · 누진공제"
    ws[f"E{row}"] = rate
    ws[f"E{row}"].number_format = "0%"
    ws[f"F{row}"] = deduction
    ws[f"F{row}"].number_format = "#,##0"
    ws[tax_cell] = f"=IF({base}<{minimum},0,ROUNDDOWN(ROUND({base}*E{row},4),0)-F{row})"


def _inheritance(ws, cells, args, raw):
    year = args["year"]

    def put(key, expr):
        ws[cells[key]] = "=" + expr
        return cells[key]

    estate = put("상속재산가액", f"{raw('estate_value')}+{raw('deemed_estate')}+{cells['추정상속재산']}")
    charges = put("공과금_장례비용_채무", f"{raw('debts')}+{raw('public_charges')}+{cells['장례비용']}")
    prior = f"{raw('prior_gifts_heirs')}+{raw('prior_gifts_others')}"
    net = put("과세가액", f"MAX(0,{estate}-{raw('nontaxable')}-{raw('excluded')}-{charges})+{prior}")
    spouse = args.get("spouse")
    if spouse:
        n, d = _parse_legal_share(spouse["legal_share"])
        rule = vocab.rule("배우자상속공제", year)
        share = (
            f"({estate}-{raw('nontaxable')}-{raw('public_charges')}-{raw('debts')}"
            f"-{raw('excluded')}-{raw('bequest_to_non_heirs')}+{raw('prior_gifts_heirs')})"
        )
        limit = put(
            "배우자공제_한도", f"MAX(0,INT({share}*{n}/{d})-{int(spouse.get('prior_gift_tax_base') or 0)})"
        )
        put("배우자상속공제", f"MAX({rule['최소']},MIN({int(spouse['actual'])},{limit},{rule['최대']}))")
    farm = put("가업영농상속공제", raw("business_farm_deduction"))
    total = put(
        "상속공제_한도전",
        f"{cells['인적공제_적용액']}+{cells['배우자상속공제']}+"
        f"{cells['금융재산상속공제']}+{cells['동거주택상속공제']}+{farm}",
    )
    limit = put(
        "공제적용한도",
        f"MAX(0,{net}-{raw('bequest_to_non_heirs')}-{raw('renounced_to_next')}"
        f"-IF({net}>500000000,MAX(0,{prior}-{raw('prior_gift_deductions')}),0))",
    )
    deductions = put("상속공제_합계", f"MIN({total},{limit})")
    base = put("과세표준", f"MAX(0,{net}-{deductions}-{cells['감정평가수수료']})")
    table = write_brackets(ws, _rate_table(), f"{year}년 상속세율")
    _tax(ws, base, cells["산출세액"], table, vocab.rule("상증_과세최저한", year)["금액"])


def _foreign_gift(ws, cells, args, raw):
    date = int(args["gift_date"].replace("-", ""))
    year = date // 10000
    table = write_brackets(ws, _rate_table(), f"{year}년 증여세율")
    prior, gift = raw("prior_gifts_same_donor"), raw("gift_value")
    combined = f"AND({prior}>0,{gift}+{prior}>=10000000)"
    net = f"(MAX(0,{gift}-{raw('assumed_debt')})+IF({combined},{prior},0))"
    relation = args.get("relation", "기타")
    if relation == "직계존속" and args.get("recipient_minor"):
        relation = "직계존속_미성년"
    ceiling = vocab.rule_on("증여재산공제", date).get(relation, 0)
    for case in ("증여재산공제_적용", "증여재산공제_미적용"):
        deduction = cells[case + ".증여재산공제"]
        allowed = ceiling if case.endswith("_적용") else 0
        ws[deduction] = f"=MIN({net},MAX(0,{allowed}-IF({combined},0,{raw('prior_deduction_same_donor')})))"
        base = cells[case + ".과세표준"]
        fee = cells[case + ".감정평가수수료"]
        ws[base] = f"=MAX(0,{net}-{deduction}-{fee})"
        _tax(ws, base, cells[case + ".산출세액"], table, vocab.rule("상증_과세최저한", year)["금액"])


def _exit(ws, cells, args, prefix):
    year = int(args["departure_date"][:4])
    table = write_brackets(ws, [(300_000_000, 0.20), (None, 0.25)], "국내주식 누진세율", column=16)
    # 엔진과 같은 순서로 차손을 통산하고 기본공제를 배분한다. 2019년 중소·2027년 국외는 단일세율.
    groups = []
    ws["K1"] = "국외주식 과세대상"
    first_holding = 5
    last_holding = first_holding + len(args["holdings"]) - 1

    def column_range(column):
        return f"{column}{first_holding}:{column}{last_holding}"

    ws["K2"] = (
        f'=SUMIF({column_range("I")},"국외",{column_range("J")})>{_FOREIGN_FLOOR}'
        if year >= 2027 and not args.get("foreign_worker_exempt")
        else "=0"
    )
    for col, label in enumerate(("소재지", "출국일 시가", "과세 시가", "필요경비", "세율 구분", "양도손익"), 9):
        ws.cell(4, col, label)
    for i, h in enumerate(args["holdings"], 1):
        row = first_holding + i - 1
        foreign = bool(h.get("foreign"))
        group = (
            ("국외중소" if h.get("sme") else "국외일반")
            if foreign
            else ("중소" if year == 2019 and h.get("sme") else "국내")
        )
        groups.append(group)
        ws[f"I{row}"] = "국외" if foreign else "국내"
        ws[f"J{row}"] = f"={prefix}주식{i}_시가"
        cost = f"{prefix}주식{i}_취득가"
        ws[f"K{row}"] = f"=IF(K2,J{row},0)" if foreign else f"=J{row}"
        ws[f"L{row}"] = f"=IF(K2,{cost},0)" if foreign else "=" + cost
        ws[f"M{row}"] = group
        ws[f"N{row}"] = f"=K{row}-L{row}"
    for key, col in (("양도가액 합계", "K"), ("필요경비 합계", "L")):
        ws[cells[key]] = f"=SUM({column_range(col)})"
    ws[cells["양도소득금액"]] = f"={cells['양도가액 합계']}-{cells['필요경비 합계']}"
    ws[cells["기본공제"]] = f"=MIN(MAX(0,{cells['양도소득금액']}),{BASIC_DED})"
    row = ws.max_row + 2
    for i, heading in enumerate(
        ("세율 구분", "양도손익", "차손 통산 후", "기본공제", "과세표준", "산출세액", "세율", "누진공제"), 1
    ):
        ws.cell(row, i, heading)
    first = row + 1
    active = [k for k in ("국내", "중소", "국외일반", "국외중소") if k in groups]
    last = row + len(active)
    positives = "+".join(f"MAX(0,B{i})" for i in range(first, last + 1))
    for row, kind in enumerate(active, first):
        ws[f"A{row}"] = kind
        ws[f"B{row}"] = f"=SUMIF({column_range('M')},A{row},{column_range('N')})"
        net = f"MAX(0,SUM(B{first}:B{last}))"
        ws[f"C{row}"] = (
            f"=IF(B{row}<=0,0,IF(({positives})={net},B{row},"
            f"IF(({positives})=B{row},{net},B{row}*{net}/({positives}))))"
        )
        used = f"SUM(D{first}:D{row - 1})" if row > first else "0"
        ws[f"D{row}"] = f"=MIN(C{row},{BASIC_DED}-{used})"
        ws[f"E{row}"] = f"=ROUNDDOWN(C{row}-D{row},0)"
        rate, deduct = bracket_formulas(f"E{row}", table)
        if year == 2018 or kind != "국내":
            rate, deduct = (0.10 if kind == "국외중소" else 0.20), 0
        ws[f"G{row}"], ws[f"H{row}"] = rate, deduct
        ws[f"G{row}"].number_format = "0%"
        ws[f"F{row}"] = f"=ROUNDDOWN(ROUND(E{row}*G{row},4),0)-H{row}"
    for key, col in (("과세표준", "E"), ("산출세액", "F")):
        ws[cells[key]] = f"=SUM({col}{first}:{col}{last})"


def write_asset_tax(ws, cd, args, index):
    res, tool = cd["result"], cd["tool"]
    if "산출세액" not in res and "증여재산공제_적용" not in res:
        return
    cells = {a.value: b.coordinate for a, b in ws.iter_rows(max_col=2) if a.value is not None}
    ws["D1"] = "과세표준·산출세액은 수식입니다. 세액공제·납부할 세액은 내보낼 때의 도구 값입니다."
    prefix = f"호출{index}_"

    def raw(key):
        return prefix + key if args.get(key) is not None else "0"

    if tool == "inheritance_tax":
        _inheritance(ws, cells, args, raw)
    elif tool == "foreign_gift_tax":
        _foreign_gift(ws, cells, args, raw)
    elif tool == "emigration_exit_tax":
        _exit(ws, cells, args, prefix)
