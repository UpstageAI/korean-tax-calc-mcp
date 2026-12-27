"""별지20의 기초가액·일반상각액에서 당기 시인범위액을 계산한다."""

from .. import vocab


def form_formulas(key, data, year):
    remaining = "({⑫})" if key == "별지20정률" else "({⑭}-{⑧}-{⑪}+{㉕})"
    memo = vocab.rule("감가상각_시부인", year)["상각종료_비망가액"]
    cap = f"MAX(0,{remaining}-MIN({{⑤}}*{memo['비율']},{memo['한도']}))"
    calc = data["계산"]
    production = calc["생산량비례_내역"]
    months = "[입력.사용월수]/[입력.연간월수]"
    recovery = (
        {"㉗": "=MIN(MAX({⑪},0),MAX(-{㉔},0))"}
        if key == "별지20정률"
        else {"㉔": "=MIN(MAX({㉕},0),MAX(-{㉑},0))"}
    )
    if production:
        return {
            **recovery,
            "⑬": "=[입력.당기생산량]/([식.기준예정량])",
            "⑭": "=ROUNDDOWN(MAX(0,([식.생산량비례_기준액])*[입력.당기생산량]/([식.기준예정량])),0)",
            "㉒": f"=ROUNDDOWN(MIN(MAX(0,{{⑯}}),{cap}),0)",
        }
    if key == "별지20정률":
        residual = "[입력.정률법_잔존가액]"
        raw = f"MAX(0,{{⑫}}*{{⑬}}*{months})"
        # 서식 ⑭는 원 단위로 적되, 잔존가액 가산 요건은 절사 전 금액으로 판단한다.
        full = f"({{⑯}}+MOD({raw},1))"
        return {
            **recovery,
            "⑭": f"=ROUNDDOWN({raw},0)",
            "㉒": f"=ROUNDDOWN(MIN({full}+IF({{⑫}}-{full}<={residual},{residual},0),{cap}),0)",
        }
    if any(i["이름"] == "적용내용연수" for i in data["계산식_입력"]):
        return {
            **recovery,
            "⑯": f"=ROUNDDOWN(MAX(0,{{⑭}}*{months}/[입력.적용내용연수]),0)",
            "⑲": f"=ROUNDDOWN(MIN({{⑱}},MAX(0,{remaining})),0)",
        }
    changed = calc["상각방법_변경"] or calc["내용연수_변경"]
    basis = "([식.정액법_적용기준액])" if calc["상각방법_변경"] else "{⑭}"
    raw = f"MAX(0,{basis}*{{⑮}}*{months})"
    allowed = f"MIN({{⑱}},{cap})"
    if not changed:
        allowed = f"IF({{⑱}}+MOD({raw},1)>{remaining},{allowed},{{⑱}})"
    return {**recovery, "⑯": f"=ROUNDDOWN({raw},0)", "⑲": f"=ROUNDDOWN({allowed},0)"}


def link_depreciation_results(wb, index, args, data):
    prefix = f"호출{index}_"
    rules = vocab.rule("감가상각_시부인", args["year"])
    memo = rules["상각종료_비망가액"]
    cost = prefix + "취득가액"
    linked = {
        "비망가액": f"=MIN({cost}*{memo['비율']},{memo['한도']})",
        "정률법_잔존가액": f"={cost}*{rules['정률법_잔존가액_비율']}",
    }
    for name, formula in linked.items():
        if prefix + name in wb.defined_names:
            sheet, addr = next(wb.defined_names[prefix + name].destinations)
            wb[sheet][addr] = formula
    for item in data["계산식"]:
        if item["이름"] in data["결과"]:
            linked[item["이름"]] = "=" + prefix + item["이름"]
    deemed = f"{prefix}시인부족액-{prefix}전기부인액_추인" if args.get("tax_exempt") else "0"
    end = f"{prefix}전기부인누계+{prefix}상각부인액-{prefix}전기부인액_추인-({deemed})"
    accumulated = f"{prefix}기초감가상각누계+{prefix}장부상각비"
    linked.update(
        {
            "손금불산입_합계": "=" + prefix + "상각부인액",
            "세무상 취득가액": "=" + prefix + "정액법_취득가액",
            "기초 미상각잔액(즉시상각의제 포함)": "=" + prefix + "정률법_기초미상각잔액",
            "즉시상각의제액": "=" + prefix + "즉시상각의제",
            "상각률": "=" + prefix + "상각률",
            "사용월수": "=" + prefix + "사용월수",
            "기초 감가상각누계액": "=" + prefix + "기초감가상각누계",
            "기말 감가상각누계액": "=" + accumulated,
            "감가상각의제": "=" + deemed,
            "소멸 시인부족액": f"={prefix}시인부족액-{prefix}전기부인액_추인-({deemed})",
            "기말_상각부인누계액": "=" + end,
            "세무상_미상각잔액": f"=MAX(0,{cost}-({accumulated})+({end}))",
        }
    )
    return linked


def move_step_inputs(book, ws, row):
    """계산 단계의 입력 이름을 입력·가정으로 옮겨 두 시트가 같은 값을 읽게 한다."""
    from .formulas import define_row_name
    from .step_links import TOOLS

    for i, cd in enumerate(book.results, 1):
        if cd["error"] or cd["tool"] not in TOOLS | {"depreciation_adjustment"}:
            continue
        prefix = f"호출{i}_"
        data = cd["data"]
        for item in data["계산식_입력"]:
            name = prefix + item["이름"]
            sheet, address = next(book.wb.defined_names[name].destinations)
            source = book.wb[sheet][address]
            row += 1
            ws.cell(row, 1, name)
            cell = ws.cell(row, 2, source.value)
            cell.number_format = source.number_format
            ws.cell(row, 3, item["설명"])
            define_row_name(book.wb, name, ws.title, row)
            source.value = "=" + name
        if cd["tool"] != "depreciation_adjustment":
            continue
        calc = data["계산"]
        if (
            calc["상각방법"] == "정액법"
            and not calc["상각방법_변경"]
            and not calc["내용연수_변경"]
            and not any(it["이름"] == "적용내용연수" for it in data["계산식_입력"])
        ):
            # 변경 전의 상각 종료 여부와 무관하게 입력을 새로 판단한다.
            memo = vocab.rule("감가상각_시부인", book.calls[i - 1]["args"]["year"])["상각종료_비망가액"]
            remaining = prefix + "정률법_기초미상각잔액"
            base = f"MAX(0,{prefix}정액법_취득가액*{prefix}상각률*{prefix}사용월수/{prefix}연간월수)"
            cap = f"MAX(0,{remaining}-MIN({prefix}취득가액*{memo['비율']},{memo['한도']}))"
            sheet, address = next(book.wb.defined_names[prefix + "상각범위액"].destinations)
            book.wb[sheet][address] = f"=ROUNDDOWN(IF({base}>{remaining},MIN({base},{cap}),{base}),0)"
