"""별지4의 미달 세액을 법정·신고 순서로 배제하고 같은 배제액을 별지8(갑)에 쓴다."""

from openpyxl.utils import quote_sheetname

from ..engine.cit.minimum_tax import _adjust_credit_codes_for_2027, _code_table_for_year, _ordered_exclusions

_INCOME_ROWS = {"105": 10, "106": 11, "113": 18, "114": 19, "117": 22}
_CARRY_EXEMPT = {"16A", "10D", "16B", "10A", "10B", "10C"}


def _sum(terms):
    return "+".join(terms) or "0"


def _brackets(ws, prefix):
    # 누진세액은 각 구간의 (과표 × 세율 − 누진공제) 중 최댓값이다.
    # 따라서 목표 세액에 처음 닿는 과표는 각 구간 역산값 중 최솟값을 원 단위로 올린 금액이다.
    for col, label in zip("STU", ("구간 하한(기간 환산)", "세율(만분율)", "누진공제(만분율 적용 전)")):
        ws[col + "1"] = label
        ws.column_dimensions[col].width = 23
    for i in range(1, 5):
        row = i + 1
        ws[f"S{row}"] = (f"={prefix}법인세_구간{i-1}_상한*{prefix}사업연도월수/12" if i > 1 else 0)
        ws[f"T{row}"] = f"={prefix}법인세율{i}_만분율"
        ws[f"U{row}"] = f"=U{i}+S{row}*(T{row}-T{i})" if i > 1 else 0


def link_minimum_tax(wb, ws, index, args, result):
    year = args["year"]
    credits, reductions = args.get("credits") or [], args.get("reductions") or []
    table, _ = _code_table_for_year(year)
    table = _adjust_credit_codes_for_2027(table, year, reductions, [], [], credits)
    order, _ = _ordered_exclusions(year, credits, reductions, table, args.get("exclusion_order"))
    prefix = f"호출{index}_"
    sheet = quote_sheetname(ws.title)

    def amount(code):
        stem = f"{prefix}별지8_{code}_"
        if "대상세액" in result["별지8"][code]:
            return stem + "대상세액"
        return stem + "전기이월액+" + stem + "당기발생액"

    def link_cut(code, expr):
        name = f"{prefix}별지8_{code}_배제액"
        tab, addr = next(wb.defined_names[name].destinations)
        wb[tab][addr] = expr

    # 조정이 사라지면 ⑤란은 공란이다. 최초 도구 값과의 대조도 공란을 처리한다.
    for row in (23, 30):
        if ws[f"J{row}"].data_type == "f":
            ws[f"J{row}"] = f'=IF(ISNUMBER(G{row}),IF(G{row}=I{row},"일치","확인 필요"),"")'
    # 엔진은 최저한세만 원 단위 반올림하고 일반 산출세액은 원 미만을 버린다.
    if args.get("months", 12) == 12 and (args.get("sme", True) or args.get("grace_year")):
        ws["E27"] = f"=ROUND(E25*{prefix}최저한세율1_만분율/10000,0)"
    else:
        ws["E27"] = ws["E27"].value.replace("ROUNDDOWN", "ROUND")
    _brackets(ws, prefix)
    for col, label in zip("KLMNOPQ", ("배제 순서", "대상 금액", "필요 산출세액", "배제액", "조정 과세표준",
                                      "남은 감면·공제", "남은 미달액")):
        ws[col + "1"] = label
        ws.column_dimensions[col].width = 18
    # 서식 판본의 소계와 해당 연도의 대상 코드가 다를 수 있어 실제 대상액을 합한다.
    ws["D28"] = "=" + _sum(amount(code) for kind, code, _ in order if kind == "감면")
    ws["D29"] = "=" + _sum(amount(code) for kind, code, _ in order if kind == "공제")
    ws["K2"], ws["O2"], ws["P2"], ws["Q2"] = "배제 전", "=D23", "=D28+D29", "=MAX(0,E27-D30)"
    cuts = {"공제": [], "감면": []}
    for row, (kind, code, _) in enumerate(order, 3):
        prev = row - 1
        ws[f"K{row}"] = f"{kind} {code}"
        ws[f"M{row}"] = f"=E27+P{prev}"
        if kind == "소득":
            line = _INCOME_ROWS[code]
            ws[f"L{row}"] = f"=E{line}"
            inverse = ",".join(f"(M{row}*10000+U{i})/T{i}" for i in range(2, 6))
            ws[f"N{row}"] = f"=IF(Q{prev}>0,MIN(L{row},MAX(0,-INT(-MIN({inverse}))-O{prev})),0)"
            ws[f"F{line}"] = f'=IF(D30<E27,N{row},"")'
            ws[f"O{row}"], ws[f"P{row}"] = f"=O{prev}+N{row}", f"=P{prev}"
        else:
            ws[f"L{row}"] = "=" + amount(code)
            ws[f"N{row}"] = f"=MIN(Q{prev},L{row})"
            ws[f"O{row}"], ws[f"P{row}"] = f"=O{prev}", f"=P{prev}-N{row}"
            link_cut(code, f"={sheet}!N{row}")
            cuts[kind].append(f"N{row}")
        tax = ",".join(f"O{row}*T{i}-U{i}" for i in range(2, 6))
        ws[f"Q{row}"] = f"=MAX(0,E27+P{row}-INT(MAX(0,{tax})/10000))"
    ws["F28"] = f'=IF(D30<E27,{_sum(cuts["감면"])},"")'
    ws["F29"] = f'=IF(D30<E27,{_sum(cuts["공제"])},"")'

    # 제144조 이월 가능한 적용제외 공제는 감면과 이월되지 않는 공제를 먼저 뺀 잔액까지만 쓴다.
    exempt = [code for code in result["별지8"] if table[code]["묶음"].startswith("제외")]
    available = "IF(D30<E27,G30,D30)-(" + _sum(amount(c) for c in exempt if c not in _CARRY_EXEMPT) + ")"
    row = len(order) + 4
    for code in exempt:
        if code in _CARRY_EXEMPT:
            ws[f"K{row}"] = f"적용제외 {code}"
            ws[f"L{row}"] = "=" + amount(code)
            ws[f"N{row}"] = f"=MAX(0,L{row}-MAX(0,{available}))"
            ws[f"P{row}"] = f"=MAX(0,{available}-L{row})"
            link_cut(code, f"={sheet}!N{row}")
            available = f"P{row}"
            row += 1
