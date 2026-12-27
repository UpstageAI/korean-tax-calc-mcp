"""내보내는 계산 단계와 서식이 참조할 입력·중간값. 도구 응답은 그대로 둔다."""

from datetime import date

from openpyxl.utils import quote_sheetname

from .. import vocab
from ..engine.calc_capgains import _표1_공제율, _표2_공제율
from ..engine.cit.depreciation import car_depreciation_cap
from ..engine.cit.rates import YEAR, _REV_2020

TOOLS = {"entertainment_limit", "donation_limit", "business_car_expense", "capital_gains_income"}


# 원래 호출 인자에만 있는 금액은 입력·가정의 원본 칸을 가리킨다.
RAW_INPUTS = {
    "entertainment_limit": {"expensed"},
    "donation_limit": {"carried_loss"},
}


def _entertainment(data, args, results):
    year = YEAR[min(args["year"], 2026)]
    overlap = data.get("기준", {}).get("2020년_일수")
    inputs = data["계산식_입력"]
    if overlap:
        # 같은 경계의 두 구간표를 일수로 가중하면 수입금액별 안분과 같다.
        days, total = map(int, overlap.split("/"))
        normal = year.get("접대비_수입_법", year["접대비_수입"])
        rates = {f"수입구간{i}_비율": (special * days + rate * (total - days)) / total
                 for i, ((_, special), (_, rate)) in enumerate(zip(_REV_2020, normal), 1)}
        for item in inputs:
            if item["이름"] in rates:
                item["값"] = rates[item["이름"]]

    def tier(amount):
        return (f"(MIN({amount},수입구간1_한도)*수입구간1_비율"
                f"+MAX(0,MIN({amount},수입구간2_한도)-수입구간1_한도)*수입구간2_비율"
                f"+MAX(0,{amount}-수입구간2_한도)*수입구간3_비율)")

    general = tier("일반수입금액")
    revenue = f"({general}+({tier('일반수입금액+특수관계수입금액')}-{general})/10)"
    base = "IF(중소기업여부,기본한도_중소,기본한도_일반)*월수/12"
    ordinary = f"({base}+{revenue})"
    culture = f"MIN(문화금액,{ordinary}*{year['문화접대비_비율']})"
    market = f"MIN(전통시장등금액,{ordinary}*전통시장등비율)"
    results["한도"] = f"ROUND({ordinary}+{culture}+{market},0)"
    return {
        "기본한도": f"ROUND({base},0)", "수입금액한도": f"ROUND({revenue},0)",
        "일반한도": f"ROUND({ordinary},0)", "문화한도": f"ROUND({culture},0)",
        "전통시장한도": f"ROUND({market},0)", "시부인_대상": "expensed",
        "전통시장_지출": "전통시장등금액",
        "한도초과": f"ROUND(MAX(0,expensed-{ordinary}-{culture}-{market}),0)",
    }


def _donation(data, args, derived):
    from ..engine.cit.deductions import loss_limit_ratio

    year = args.get("year")
    sme = args.get("sme", True)
    ratio = (loss_limit_ratio(year, sme) if year and YEAR[min(year, 2026)]["기부금_결손금한도"]
             else 0.8 if year is None and not sme else 1)
    loss = "carried_loss" if args.get("carried_loss") is not None else "0"
    derived["이월결손금"] = f"MIN({loss},소득금액계*{ratio})"
    special = "ROUND(MAX(0,소득금액계-이월결손금)/2,0)"
    total = f"MIN(특례기부금+특례이월잔액,{special})"
    general = f"ROUND(MAX(0,소득금액계-이월결손금-{total})*일반한도율,0)"

    def excess(current, carried, limit):
        return f"MAX(0,{current}-MAX(0,{limit}-IF(이월우선,{carried},0)))"

    return {
        "한도초과": excess("특례기부금", "특례이월잔액", special) + "+" + excess("일반기부금", "일반이월잔액", general),
        "차기이월_합계": f"특례기부금+특례이월잔액-{total}+MAX(0,일반기부금+일반이월잔액-{general})",
    }


def _car(data, args, derived):
    table = YEAR[min(args["year"], 2026)]
    rental = args.get("rental_corp") and "승용차_유지한도_임대" in table
    if args.get("acquired_on") and not rental:
        cap, _ = car_depreciation_cap(date.fromisoformat(args["acquired_on"]), args.get("vehicle_type"))
        next(i for i in data["계산식_입력"] if i["이름"] == "상각한도")["값"] = cap
    if not args.get("log_kept"):
        cap = table["승용차_유지한도_임대" if rental else "승용차_유지한도"]
        # 번호판 안분은 같은 사업연도·차량의 판정. 엔진이 사용한 비율에서 보존한다.
        total = args["upkeep"] + args["depreciation"]
        ratio = min(1, cap * args.get("months", 12) / 12 / total) if total else 1
        factor = data["결과"]["업무사용비율"] / ratio
        derived["업무사용비율"] = f"IF(유지비+감가상각비=0,1,MIN(1,{cap}*보유월수/12/(유지비+감가상각비)))*{factor}"
    return {
        "감가상각_사적사용": "ROUND(감가상각비*(1-업무사용비율),0)",
        "유지비_업무외사용": "ROUND(유지비*(1-업무사용비율),0)",
        "감가상각_한도초과": "ROUND(MAX(0,감가상각비*업무사용비율-상각한도*보유월수/12),0)",
    }


def _capital(data, args, derived, results):
    result = data["결과"]
    if result.get("비과세") or data["계산"]["고가주택_기준"]:
        day = int(args["transfer_date"].replace("-", ""))
        ceiling = vocab.rule_on("1세대1주택_고가주택", day)["기준금액"]
        rule = vocab.rule_on("양도소득_장기보유특별공제", day)
        years, residence = result["보유기간_년"], result.get("거주기간_년") or 0
        code, rate = "03", 0
        if years >= rule["최소보유년"]:
            if residence >= rule.get("표2_거주요건년", 0):
                code = "01"
                rate = _표2_공제율(years, residence, rule["표2_보유"], rule.get("표2_거주"))
            else:
                code, rate = "02", _표1_공제율(years, rule["표1"])
        derived.update(비과세_전액=f"양도가액<={ceiling}", 고가주택_기준=f"IF(비과세_전액,0,{ceiling})",
                       공제율=f"IF(비과세_전액,0,{round(rate, 6)})")
        data["장기공제_과세코드"] = code

    gain = "MAX(0,양도가액-취득가액-기타필요경비)"
    taxable = f"IF(고가주택_기준>0,INT({gain}*(양도가액-고가주택_기준)/양도가액),{gain})"
    deduction = (f"IF(고가주택_기준>0,INT({gain}*공제율*(양도가액-고가주택_기준)/양도가액),"
                 f"INT({gain}*공제율))")
    if data["계산"]["취득가액_종류"].startswith("환산취득가액"):
        # 제97조②2호 단서. 도구와 같이 환산가액·개산공제와 실지경비 중 큰 금액을 쓴다.
        converted = "INT(양도가액*acquisition_standard_price/transfer_standard_price)"
        allowance = f"INT(acquisition_standard_price*{0.03 if args.get('registered', True) else 0.003})"
        actual = "+".join(k for k in ("capital_expenditure", "transfer_expenses") if args.get(k) is not None) or "0"
        use_converted = f"{converted}+{allowance}>={actual}"
        derived["취득가액"] = f"IF({use_converted},{converted},0)"
        derived["기타필요경비"] = f"IF({use_converted},{allowance},{actual})"
        # 환산 경로는 개산공제 경로에서 원 미만을 버린 과세차익 비율로 최종 경비를 안분한다.
        original_gain = f"MAX(0,양도가액-{converted}-{allowance})"
        ratio = f"INT({original_gain}*(양도가액-고가주택_기준)/양도가액)/MAX(1,{original_gain})"
        taxable = f"IF(고가주택_기준>0,INT({gain}*({ratio})),{gain})"
        deduction = f"IF(고가주택_기준>0,INT({gain}*공제율*({ratio})),INT({gain}*공제율))"
    income = f"IF(비과세_전액,0,MAX(0,{taxable}-{deduction}))"
    results.update(양도차익=gain, 과세대상_양도차익=f"IF(비과세_전액,0,{taxable})",
                   비과세_양도차익=f"{gain}-IF(비과세_전액,0,{taxable})",
                   장기보유특별공제액=f"IF(비과세_전액,0,{deduction})", 양도소득금액=income,
                   비과세="비과세_전액", 공제율="공제율")
    if args.get("apply_basic_deduction"):
        derived["양도소득금액"] = income
        derived["양도소득_기본공제"] = "기본공제"


def raw_inputs(cd):
    if cd["tool"] == "capital_gains_income" and cd["data"]["계산"]["취득가액_종류"].startswith("환산취득가액"):
        return ("acquisition_standard_price", "transfer_standard_price", "capital_expenditure", "transfer_expenses")
    return RAW_INPUTS.get(cd["tool"], ())


def prepare_steps(cd, args):
    """입력 이름을 가리킬 식을 엑셀 전용 데이터에 붙인다."""
    tool, data = cd["tool"], cd["data"]
    results = cd["결과식"] = {}
    derived = {}
    steps = {}
    if tool == "entertainment_limit":
        steps = _entertainment(data, args, results)
    elif tool == "donation_limit":
        steps = _donation(data, args, derived)
    elif tool == "business_car_expense":
        steps = _car(data, args, derived)
    elif tool == "capital_gains_income":
        _capital(data, args, derived, results)
    for item in data.get("계산식", []):
        if item["이름"] in steps:
            item["식"] = steps[item["이름"]]
    for item in data["계산식_입력"]:
        if item["이름"] in derived:
            item["입력식"] = derived[item["이름"]]


def link_form_steps(ws, key, cd, index, wb):
    """서식이 있으면 계산 단계도 같은 호출의 서식 칸을 읽는다."""
    reference = quote_sheetname(ws.title) + "!"
    slots = {}
    if key == "별지21":
        slots = {"한도초과": "E18", "차기이월_합계": "I26"}
    elif key == "별지29":
        slots = {"감가상각_사적사용": "H12", "유지비_업무외사용": "J12", "감가상각_한도초과": "N12"}
    elif key == "별지23갑" and cd["tool"] == "entertainment_limit":
        slots = {"기본한도": "D9", "일반한도": "D19", "문화한도": "D21", "전통시장한도": "D25",
                 "시부인_대상": "D8", "한도초과": "D27"}
        cd["결과_참조"] = {"한도": f"=ROUND({reference}D26,0)"}
        cd["단계_참조"] = {"수입금액한도": f"=ROUND({reference}D17+{reference}D18,0)"}
    if slots:
        refs = cd.setdefault("단계_참조", {})
        for name, addr in slots.items():
            refs[name] = f"=ROUND({reference}{addr},0)"

    prefix = f"호출{index}_"
    if key == "별지84부표1":
        if raw_inputs(cd):
            expr = result_formulas(cd, prefix, {})
            ws["E27"], ws["F28"] = expr["과세대상_양도차익"], expr["장기보유특별공제액"]
        cd["결과_참조"] = {key: "=" + reference + addr for key, addr in {
            "양도차익": "E25", "비과세_양도차익": "E26", "과세대상_양도차익": "E27",
            "장기보유특별공제액": "F28", "양도소득금액": "E30",
        }.items()}
        ref = quote_sheetname(ws.title)
        if prefix + "양도소득금액" in wb.defined_names:
            sheet, address = next(wb.defined_names[prefix + "양도소득금액"].destinations)
            wb[sheet][address] = f"={ref}!E30"
        code = cd["data"].get("장기공제_과세코드")
        if code:
            exempt = prefix + "비과세_전액"
            ws["E8"] = f'=IF({exempt},"( 3 )","( 2 )")'
            ws["E28"] = f'=IF({exempt},"(  )","( {code} )")'
            years = cd["result"].get("거주기간_년")
            if code == "01" and years is not None:
                ws["E29"] = f'=IF({exempt},"년 이상","{years}년 이상")'
                ws["F29"] = f'=IF({exempt},"년 미만","{years + 1}년 미만")'
    elif key == "별지23을" and cd["tool"] == "entertainment_limit":
        ws["C11"] = f"={prefix}expensed"


def result_formulas(cd, prefix, linked):
    from .formulas import _이름_치환

    names = {i["이름"]: prefix + i["이름"] for i in cd["data"]["계산식_입력"]}
    names.update(cd.get("입력_이름", {}))
    names.update({name: prefix + name for name in raw_inputs(cd)})
    result = {k: "=" + _이름_치환(v, names) for k, v in cd["결과식"].items()}
    result.update(linked)
    result.update(cd.get("결과_참조", {}))
    aliases = {
        "한도초과(기타사외유출)": "한도초과", "감가상각 사적사용 손금불산입(상여)": "감가상각_사적사용",
        "유지비 손금불산입(상여)": "유지비_업무외사용", "감가상각 한도초과(유보)": "감가상각_한도초과",
        "양도소득_과세표준": "과세표준",
    }
    if cd["tool"] == "entertainment_limit":
        aliases.update({k: "시부인_대상" for k in cd["result"] if k.startswith("세무상 ")})
    result.update({k: linked[source] for k, source in aliases.items() if source in linked})
    return result
