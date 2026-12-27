"""별도 신고서 틀이 없는 상속·국외증여·국외전출의 과표와 산출세액을 계산 시트에 쓴다."""

import re
from datetime import date

from .. import vocab
from ..engine.calc_branch_exit import BASIC_DED
from ..engine.calc_inhgift import _rate_table, _parse_legal_share, _인적공제
from ..engine.rate_table import rate_applies, select_rate
from ..engine.rounding import PAY_KEY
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
            "gift_tax_credit", "generation_skip_surcharge", "other_credits",
            "foreign_tax_imposed", "foreign_tax_base", "filed",
        ),
        "foreign_gift_tax": (
            "gift_value", "prior_gifts_same_donor", "assumed_debt", "prior_deduction_same_donor",
            "prior_tax_base_same_donor", "prior_gift_tax_paid", "foreign_tax_paid", "foreign_tax_base",
            "filed", "generation_skip", "recipient_minor",
        ),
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


def _credit_limit(tax, part, base):
    return f"IF({base}>0,INT({tax}*{part}/{base}),0)"


def _payable(ws, cells, subtotal, filing_rate):
    credit = cells["신고세액공제"]
    payable = cells["납부할세액"]
    ws[credit] = f"=INT(MAX(0,{subtotal})*{filing_rate})"
    ws[payable] = f"=MAX(0,{subtotal}-{credit})"
    if PAY_KEY in cells:
        ws[cells[PAY_KEY]] = f"=ROUNDDOWN({payable},-1)"


def _inheritance(ws, cells, args, raw):
    year = args["year"]
    for key, sources in {
        "신고세액공제율": ("year",),
        "장례비용": ("funeral_cost", "enshrinement_cost"),
        "추정상속재산": ("presumed_items",),
        "금융재산상속공제": ("net_financial_assets",),
        "동거주택상속공제": ("cohabiting_house",),
        "감정평가수수료": ("appraisal_fee", "share_appraisal_fee", "share_appraisal_count"),
    }.items():
        if any(source in args for source in sources):
            ws[cells[key]].offset(column=1).value = "해당 조건을 바꾸면 다시 내보내야 맞음"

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
    filed = raw("filed", "1")
    if "filed" in args:
        family = (year, args.get("children", 0), args.get("minors") or [], args.get("seniors", 0),
                  args.get("disabled") or [], args.get("sole_spouse_heir", False))
        late = args.get("late_filed_on")
        timely_amount, timely_lump = _인적공제(*family, True)
        late_choice = bool(late and rate_applies("adj_inhgift.late_filing", date.fromisoformat(late)))
        late_amount, late_lump = _인적공제(*family, late_choice)
        personal = put("인적공제_적용액", f"IF({filed},{timely_amount},{late_amount})")
        put("일괄공제_적용", f"IF({filed},{int(timely_lump)},{int(late_lump)})")
        put("그밖의인적공제", f"{personal}-{cells['기초공제']}")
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

    tax = cells["산출세액"]
    gift_credit = put("증여세액공제", raw("gift_tax_credit"))
    surcharge = put("세대생략할증", raw("generation_skip_surcharge"))
    limit = _credit_limit(tax, raw("foreign_tax_base"), base)
    if "외국납부세액공제_계산식" in cells:
        limit = put("외국납부세액공제_계산식", limit)
        put("외국_부과세액", raw("foreign_tax_imposed"))
        put("외국_과세표준", raw("foreign_tax_base"))
    foreign = put("외국납부세액공제", f"MAX(0,MIN({limit},{raw('foreign_tax_imposed')},{tax}-{gift_credit}))")
    rate = f"IF({filed},{cells['신고세액공제율']},0)"
    _payable(ws, cells, f"{tax}+{surcharge}-{gift_credit}-{foreign}-{raw('other_credits')}", rate)


def _foreign_gift(ws, cells, args, raw):
    date = int(args["gift_date"].replace("-", ""))
    year = date // 10000
    table = write_brackets(ws, _rate_table(), f"{year}년 증여세율")
    prior, gift = raw("prior_gifts_same_donor"), raw("gift_value")
    combined = f"AND({prior}>0,{gift}+{prior}>=10000000)"
    net = f"(MAX(0,{gift}-{raw('assumed_debt')})+IF({combined},{prior},0))"
    relation = args.get("relation", "기타")
    rules = vocab.rule_on("증여재산공제", date)
    minor = raw("recipient_minor")
    ceiling = rules.get(relation, 0)
    if relation == "직계존속":
        ceiling = f"IF({minor},{rules['직계존속_미성년']},{ceiling})"
    for case in ("증여재산공제_적용", "증여재산공제_미적용"):
        deduction = cells[case + ".증여재산공제"]
        allowed = ceiling if case.endswith("_적용") else 0
        ws[deduction] = f"=MIN({net},MAX(0,{allowed}-IF({combined},0,{raw('prior_deduction_same_donor')})))"
        base = cells[case + ".과세표준"]
        fee = cells[case + ".감정평가수수료"]
        if "appraisal_fee" in args:
            ws[fee].offset(column=1).value = "감정평가수수료를 바꾸면 다시 내보내야 맞음"
        ws[base] = f"=MAX(0,{net}-{deduction}-{fee})"
        _tax(ws, base, cells[case + ".산출세액"], table, vocab.rule("상증_과세최저한", year)["금액"])

        branch = {key[len(case) + 1:]: addr for key, addr in cells.items()
                  if isinstance(key, str) and key.startswith(case + ".")}
        tax, extra = branch["산출세액"], branch["할증세액"]
        rate = f"IF(AND({minor},{gift}+IF({combined},{prior},0)>2000000000),0.4,0.3)"
        ws[extra] = f"=IF({raw('generation_skip')},INT({tax}*{rate}),0)"
        prior_base = raw("prior_tax_base_same_donor")
        if args.get("prior_tax_base_same_donor") is None:
            used = raw("prior_deduction_same_donor") if case.endswith("_적용") else 0
            prior_base = f"MAX(0,{prior}-{used})"
        prior_credit = branch["기납부세액공제"]
        ws[prior_credit] = (f"=IF({combined},MIN({raw('prior_gift_tax_paid')},"
                            f"{_credit_limit(tax, prior_base, base)},{tax}+{extra}),0)")
        limit, foreign = branch["외국납부세액공제_한도"], branch["외국납부세액공제"]
        paid = raw("foreign_tax_paid")
        ws[limit] = f"=IF({paid}>0,MIN({tax},{_credit_limit(tax, raw('foreign_tax_base'), base)}),0)"
        ws[foreign] = f"=MIN({paid},{limit},MAX(0,{tax}+{extra}-{prior_credit}))"
        rate = vocab.rule_on("상증_신고세액공제율", date)["율"]
        _payable(ws, branch, f"{tax}+{extra}-{prior_credit}-{foreign}", f"IF({raw('filed', '1')},{rate},0)")


def _exit(ws, cells, args, prefix):
    # 서식은 입력한 출국연도로 판을 고른다. 출국일 표의 해당 연도 첫날 값을 읽는다.
    year_start = date(int(args["departure_date"][:4]), 1, 1)
    flat = select_rate("intl_transfer.exit_flat", year_start)
    progressive = select_rate("intl_transfer.exit_progressive", year_start)
    foreign_rule = select_rate("intl_transfer.exit_foreign", year_start)
    table = write_brackets(ws, [(300_000_000, 0.20), (None, 0.25)], "국내주식 누진세율", column=16)
    # 엔진과 같은 순서로 차손을 통산하고 기본공제를 배분한다. 2019년 중소·2027년 국외는 단일세율.
    groups = []
    ws["K1"] = "국외주식 과세대상"
    first_holding = 5
    last_holding = first_holding + len(args["holdings"]) - 1

    def column_range(column):
        return f"{column}{first_holding}:{column}{last_holding}"

    ws["K2"] = (
        f'=SUMIF({column_range("I")},"국외",{column_range("J")})>{foreign_rule.value["floor"]}'
        if foreign_rule is not None and not args.get("foreign_worker_exempt")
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
            else ("중소" if flat and progressive and h.get("sme") else "국내")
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
        if (flat and not progressive) or kind != "국내":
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
    ws["D1"] = ("과세표준·산출세액은 수식입니다. 세액공제·납부할 세액은 내보낼 때의 도구 값입니다."
                if tool == "emigration_exit_tax" else "과세표준부터 공제와 납부할 세액까지 입력 금액으로 계산합니다.")
    prefix = f"호출{index}_"

    def raw(key, default="0"):
        return prefix + key if args.get(key) is not None else default

    if tool == "inheritance_tax":
        _inheritance(ws, cells, args, raw)
    elif tool == "foreign_gift_tax":
        _foreign_gift(ws, cells, args, raw)
    elif tool == "emigration_exit_tax":
        _exit(ws, cells, args, prefix)
