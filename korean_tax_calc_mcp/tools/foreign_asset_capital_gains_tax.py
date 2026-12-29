"""국외자산 양도소득세(소득세법 제118조의2~제118조의8) — 환율 환산, 장기보유특별공제 없음, 외국납부세액공제 한도(자산마다 A×B/C)."""

from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt

from ..engine import calc_foreign_asset_cg as cg
from ..engine import errors
from ..engine.rate_table import select_rate
from . import Tool
from ._common import _READ_ONLY, CalendarDate, Won


class ForeignAmount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: Annotated[StrictInt | StrictFloat, Field(ge=0, le=10**15, allow_inf_nan=False, description="외화 금액")]
    rate: Annotated[StrictInt | StrictFloat, Field(gt=0, le=10**7, allow_inf_nan=False, description="그날 현재 외국환거래법에 따른 기준환율 또는 재정환율(외화 1단위당 원)")]
    date: Annotated[CalendarDate, Field(description="받거나 지출한 날(YYYY-MM-DD)")]


Amount = Won | ForeignAmount | Annotated[list[ForeignAmount], Field(min_length=1)]
_AMOUNT = "원화 정수, 또는 {amount, rate, date}(외화 금액·그날 기준환율 또는 재정환율·받거나 지출한 날). 여러 번 받거나 냈으면 그 목록"


class ForeignAsset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset_type: Annotated[str, Field(description="'부동산'(토지·건물)|'부동산권리'(부동산을 취득할 수 있는 권리·지상권·전세권·부동산임차권)|'기타자산'|'주식'(2019.12.31. 이전 양도만). 평소 말도 됨. 파생상품은 범위 밖")]
    transfer_date: Annotated[CalendarDate, Field(description="양도일(YYYY-MM-DD). 모든 자산이 같은 해여야 함")]
    acquisition_date: Annotated[CalendarDate, Field(description="취득일(YYYY-MM-DD)")]
    transfer_price: Annotated[Amount, Field(description="양도가액(양도 당시 실지거래가액) — " + _AMOUNT)]
    acquisition_price: Annotated[Amount, Field(description="취득가액(취득에 든 실지거래가액) — " + _AMOUNT)]
    capital_expenditure: Annotated[Amount, Field(description="자본적지출액 — " + _AMOUNT)] = 0
    transfer_expenses: Annotated[Amount, Field(description="양도비 — " + _AMOUNT)] = 0
    foreign_tax_paid: Annotated[Amount, Field(description="이 자산의 양도소득에 대해 외국에 냈거나 낼 세액 — " + _AMOUNT)] = 0
    foreign_tax_qualifies: Annotated[StrictBool | None, Field(description="외국에 낸 세액이 시행령 제178조의7제1항의 국외자산 양도소득세액(양도소득금액을 과세표준으로 과세된 세액·그 부가세액)인지. 생략하면 확인 요청")] = None
    fx_gain_on_foreign_loan: Annotated[Won, Field(description="국외에서 외화를 차입해 취득한 자산의 외화차입금 환차익(원, 제118조의2 단서) — 양도차익에서 뺌")] = 0
    sme: Annotated[StrictBool | None, Field(description="주식만: 중소기업 주식등인지(2019.12.31. 이전 양도는 10%·20%가 갈림)")] = None
    actual_price_confirmed: Annotated[StrictBool | None, Field(description="양도가액·취득가액을 실지거래가액으로 확인할 수 있는지. false면 시가·환산 방법이라 범위 밖, 생략하면 확인 요청")] = None
    reduction_claimed: Annotated[StrictBool, Field(description="감면소득이 있으면 true — 범위 밖")] = False
    name: Annotated[str | None, Field(description="자산 이름(결과 표시용)")] = None


_LABELS = {"transfer_price": "양도가액", "acquisition_price": "취득가액", "capital_expenditure": "자본적지출액",
           "transfer_expenses": "양도비", "foreign_tax_paid": "외국에 낸 세액"}


def _iso(day: date) -> str:
    return day.isoformat()


def _plain(value: Any) -> Any:
    """pydantic 값 → 엔진용(원화 정수 그대로, 외화는 dict)."""
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, ForeignAmount):
        return {"amount": value.amount, "rate": value.rate, "date": value.date}
    return value


def foreign_asset_capital_gains_tax(
    assets: Annotated[list[ForeignAsset], Field(min_length=1, description="같은 해에 양도한 국외자산 목록")],
    resident_5y: Annotated[StrictBool | None, Field(description="양도일까지 계속 5년 이상 국내에 주소 또는 거소를 둔 거주자인지(제118조의2 본문). 생략하면 domicile_start로 계산하거나 확인 요청")] = None,
    domicile_start: Annotated[CalendarDate | None, Field(description="국내에 주소·거소를 둔 첫날(YYYY-MM-DD). 입국해 거소를 둔 경우 입국일 다음 날(시행령 제4조제1항). 넣으면 자산마다 양도일까지 5년인지 계산")] = None,
    foreign_tax_method: Annotated[Literal["세액공제", "필요경비", ""], Field(description="외국납부세액 방법(제118조의6제1항) — '세액공제' 또는 '필요경비'. 비우면 두 방법을 경우별로 모두 계산")] = "",
) -> dict:
    """Capital gains tax on a resident's transfer of foreign assets: FX conversion, no long-term holding allowance, per-asset limit on foreign tax relief (국외자산 양도소득세).
    언제: 해외 부동산·부동산에 관한 권리·기타자산을 판 거주자, 2019.12.31. 이전에 국외 주식을 판 거주자의 양도소득세를 계산할 때(2019.12.31. 이전 국외 주식은 이 도구).
    입력: 같은 해에 양도한 자산 목록(종류·양도일·취득일·양도가액·취득가액·자본적지출액·양도비·외국에 낸 세액 — 외화는 받거나 낸 날의 환율과 함께), 5년 거주 여부 또는 주소·거소 첫날, 외국납부세액 방법.
    판(환율·거주기간·세율·기본공제·한도식)은 양도일로 고른다. 2019.12.31. 이전은 제1·2·5호 자산과 제3호 주식등에서 기본공제를 각각 250만원, 2020.1.1. 이후는 250만원 한 번.
    세율은 제55조제1항(양도일이 속한 해의 구간표, 보유기간 무관), 옛 판 주식등은 중소기업 10%·그 밖 20%. 외국납부세액공제 한도 = 국외자산 산출세액 × 해당 자산 양도소득금액 / 국외자산 양도소득금액(두 판 모두).
    2020.1.1. 이후 양도한 국외 주식은 계산하지 않고 stock_capital_gains_tax(market='국외')로 넘길 인자를 낸다.
    범위 밖: 2016.1.1. 전·2027년 이후 양도, 파생상품, 시가·환산 가액, 감면, 양도차손이 있는 자산(통산). 5년 거주·실지거래가액·외국 세액의 성격은 판정하지 않고 입력으로 받는다.
    결과: 자산별 원화 환산·양도차익·양도소득금액·기본공제, 과세표준·산출세액·외국납부세액공제(자산별 A·B·C·한도)·결정세액·지방소득세, 예정·확정 신고기한, 단계·판단·확인할 것."""
    problems: list[str] = []
    ranges: list[str] = []
    notes: list[str] = []
    rows = []
    for i, a in enumerate(assets):
        name = a.name or f"자산{i + 1}"
        kind, note = cg.normalize_type(a.asset_type)
        if note:
            notes.append(note)
        if kind is None:
            problems.append(f"assets[{i}].asset_type '{a.asset_type}' — 허용값: 부동산·부동산권리·기타자산·주식(평소 말: 토지·건물·주택·분양권·지상권·전세권·부동산임차권·주식등 등)")
            continue
        if a.acquisition_date > a.transfer_date:
            problems.append(f"{name}: acquisition_date가 transfer_date보다 늦습니다.")
        if a.sme is not None and kind != "주식":
            problems.append(f"{name}: sme는 주식에만 입력하세요.")
        rows.append((i, name, kind, a))
    if not problems:
        years = sorted({a.transfer_date.year for _, _, _, a in rows})
        if len(years) > 1:
            problems.append(f"자산의 양도일이 서로 다른 해({', '.join(map(str, years))})입니다. 한 번에 같은 과세기간(같은 해 양도)의 자산만 넣으세요.")
    if domicile_start is not None and any(domicile_start > a.transfer_date for _, _, _, a in rows):
        problems.append("domicile_start가 양도일보다 늦습니다.")
    if problems:
        return errors.input_error(*problems)

    day = min(a.transfer_date for _, _, _, a in rows)
    year = day.year
    if cg.rule("support", day) is None or select_rate("income.brackets", year) is None:
        return errors.input_error(errors.RangeProblem(
            f"양도일 {_iso(day)} — 이 도구는 2016.1.1.~2026.12.31. 양도분만 계산합니다(받아 둔 원문과 제55조제1항 연도표 범위)."), kind=errors.OUT_OF_RANGE)
    for i, name, kind, a in rows:
        if kind == "파생상품":
            current = cg.rule("derivative", a.transfer_date)
            ranges.append(f"{name}: 파생상품등은 이 도구의 범위 밖입니다" + (" — 이 양도일의 판에는 구 제118조의2제4호가 있으나 세율(제104조제1항제12호 준용)을 대조하지 않았습니다."
                          if current and current.value else " — 제118조의2제4호는 삭제<2017.12.19>되었습니다."))
        if a.actual_price_confirmed is False:
            ranges.append(f"{name}: 실지거래가액을 확인할 수 없는 경우의 시가·환산 방법(제118조의3제1항 단서·제118조의4제1항제1호 단서, 시행령 제178조의3)은 범위 밖입니다.")
        if a.reduction_claimed:
            ranges.append(f"{name}: 감면소득(제118조의7제2항의 감면소득금액 먼저 공제)은 범위 밖입니다.")
    if ranges:
        return errors.input_error(*[errors.RangeProblem(x) for x in ranges])

    needed: list[str] = []
    checks: list[str] = []
    assumptions = ["외화 금액 × 환율의 원 미만은 항목(양도가액·취득가액 등)마다 합계에서 한 번 버렸습니다(추정 — 받아 둔 원문에 원 미만 처리 규정 없음).",
                   "외국납부세액공제 한도(A×B/C)와 옛 판 주식등 산출세액의 원 미만은 버렸습니다(추정)."]
    judgements: list[dict] = []
    handoff: list[dict] = []
    stock_rule = cg.known("stock", day)
    credit_rule = cg.known("credit_limit", day)
    deduction_rule = cg.known("basic_deduction", day)
    judgements.append({"항목": "적용 판", "결론": f"양도일이 속한 {year}년 — {credit_rule.value['edition']}의 세율·기본공제·외국납부세액공제 한도식",
                       "근거": f"{deduction_rule.source}; {credit_rule.source}"})

    converted: dict[int, dict[str, dict]] = {}
    fx_used = False
    for i, name, kind, a in rows:
        boxes = {}
        for field in ("transfer_price", "acquisition_price", "capital_expenditure", "transfer_expenses", "foreign_tax_paid"):
            boxes[field] = cg.to_won(_plain(getattr(a, field)))
            fx_used = fx_used or boxes[field]["외화"] is not None
        converted[i] = boxes

    items: list[cg.Item] = []
    excluded: list[dict] = []
    stock_in_scope = bool(stock_rule.value["in_scope"])
    for i, name, kind, a in rows:
        won = {k: v["원화"] for k, v in converted[i].items()}
        if kind == "주식" and not stock_in_scope:
            args: dict[str, Any] = {"transfer_date": _iso(a.transfer_date), "market": "국외", "transfer_price": won["transfer_price"],
                                    "acquisition_price": won["acquisition_price"],
                                    "expenses": won["capital_expenditure"] + won["transfer_expenses"], "acquisition_date": _iso(a.acquisition_date)}
            if a.sme is not None:
                args["sme"] = a.sme
            else:
                checks.append(f"{name}: stock_capital_gains_tax에 넘길 때 sme(발행법인이 중소기업인지)를 인자에 넣어야 합니다 — 이 도구 입력에 없어 넘길 인자에서 뺐습니다.")
            handoff.append({"이름": name, "인자": args})
            continue
        rate = None
        if kind == "주식":
            if a.sme is None:
                needed.append(f"assets[{i}].sme")
                continue
            rate = stock_rule.value["sme"] if a.sme else stock_rule.value["other"]
        if a.actual_price_confirmed is None:
            needed.append(f"assets[{i}].actual_price_confirmed")
        tax_used = won["foreign_tax_paid"]
        if tax_used and a.foreign_tax_qualifies is False:
            judgements.append({"항목": f"{name} 외국 세액", "결론": f"foreign_tax_qualifies=false — 외국에 낸 {tax_used:,}원은 공제·필요경비 산입에 쓰지 않음",
                               "근거": "소득세법 제118조의6제1항, 시행령 제178조의7제1항"})
            tax_used = 0
        elif tax_used and a.foreign_tax_qualifies is None:
            needed.append(f"assets[{i}].foreign_tax_qualifies")
        met = resident_5y
        if domicile_start is not None:
            end = cg.residence_end(domicile_start)
            computed_met = a.transfer_date >= end
            judgements.append({"항목": f"{name} 5년 거주", "결론": f"주소·거소 첫날 {_iso(domicile_start)}부터 5년이 끝나는 날 {_iso(end)} — 양도일 {_iso(a.transfer_date)}"
                               + (" 충족" if computed_met else " 미충족(납세의무 없음)"),
                               "근거": "소득세법 제118조의2 본문(양도일까지 계속 5년 이상), 시행령 제2조의2·제4조제1항, 민법 제160조"})
            if resident_5y is not None and resident_5y != computed_met:
                return errors.input_error(f"{name}: resident_5y={str(resident_5y).lower()}와 domicile_start로 계산한 5년 요건({'충족' if computed_met else '미충족'})이 다릅니다.")
            met = computed_met
        if met is False:
            excluded.append({"이름": name, "이유": "양도일까지 계속 5년 이상 국내에 주소·거소를 둔 거주자가 아님 — 국외자산 양도소득세 납세의무 없음(제118조의2 본문)"})
            continue
        items.append(cg.Item(index=i, name=name, kind=kind, number=cg.NUMBER[kind], transfer=a.transfer_date, acquisition=a.acquisition_date,
                             price=won["transfer_price"], acquisition_price=won["acquisition_price"], capex=won["capital_expenditure"],
                             expenses=won["transfer_expenses"], foreign_tax=tax_used, fx_gain=a.fx_gain_on_foreign_loan, rate=rate))
    if any(x.startswith("assets[") and x.endswith(".sme") for x in needed):
        return errors.input_error("2019.12.31. 이전 양도한 국외 주식등은 중소기업 여부로 세율이 갈립니다(구 제118조의5제1항제2호). sme를 넣으세요.",
                                  **{"필요 입력": [x for x in needed if x.endswith(".sme")]})

    calls: dict[str, Any] = {}
    if handoff:
        calls["stock_capital_gains_tax"] = [h["인자"] for h in handoff]
        judgements.append({"항목": "2020.1.1. 이후 양도한 국외 주식",
                           "결론": "범위 밖 — 국내 주식과 같은 칸(제94조제1항제3호다목)이라 이 도구가 계산하지 않음. 넘길 도구의 stock_capital_gains_tax(market='국외') 인자로 계산하세요: "
                                   + ", ".join(h["이름"] for h in handoff), "근거": stock_rule.source})
        checks.append("넘긴 국외 주식: 자본적지출액과 양도비는 expenses 한 칸으로 합쳤습니다. 같은 해 다른 주식등 양도로 이미 쓴 기본공제는 stock_capital_gains_tax의 prior_basic_deduction에 넣고, "
                      "외국에 낸 세액과 원화 환산 방법은 그 도구 인자에 없으니 따로 확인하세요.")
        if not items and not excluded:
            no_sme = "" if all("sme" in h["인자"] for h in handoff) else " sme(발행법인이 중소기업인지)를 넣지 않은 자산은 넘길 인자에 sme를 더해 부르세요."
            return errors.input_error(errors.RangeProblem("2020.1.1. 이후 양도한 국외 주식은 이 도구의 범위 밖입니다 — 국내 주식과 같은 칸(제94조제1항제3호다목). "
                                                          "넘길 도구의 stock_capital_gains_tax(market='국외') 인자로 계산하세요." + no_sme),
                                      kind=errors.OUT_OF_RANGE, **{"넘길 도구": calls})

    if resident_5y is None and domicile_start is None:
        needed.append("resident_5y 또는 domicile_start")
        checks.append("5년 요건 미충족이면 납세의무 없음(제118조의2 본문 — 양도일까지 계속 5년 이상 국내에 주소 또는 거소를 둔 거주자만). 요건을 충족한다고 보고 계산했습니다.")
    elif domicile_start is not None:
        checks.append("domicile_start 뒤로 계속 국내에 주소·거소를 두었다고 보고 셌습니다. 중간에 끊긴 기간이 있으면 '계속 5년'을 따로 확인하세요(시행령 제2조의2).")

    report: dict[str, Any] = {"결과": {}, "근거": "", "판단": judgements, "필요한 입력": needed, "확인할 것": checks, "가정": assumptions, "넘길 도구": calls}
    if notes:
        report["입력 해석"] = notes
    sources = ["소득세법 제118조의2~제118조의8", "시행령 제178조의2·제178조의3·제178조의5·제178조의7", deduction_rule.source, credit_rule.source]
    if any(it.number == 3 for it in items):
        sources.append(stock_rule.source)
    report["근거"] = "; ".join(sources)
    if not items:
        report["결과"] = {"과세기간": year, "제외한 자산": excluded, "과세표준": 0, "산출세액": 0, "결정세액": 0, "지방소득세": 0}
        judgements.append({"항목": "납세의무", "결론": "과세할 국외자산이 없음 — 넣은 자산 모두 5년 거주 요건 미충족(납세의무 없음)", "근거": "소득세법 제118조의2 본문"})
        return report

    by_index = {it.index: it for it in items}
    asset_rows = []
    for i, name, kind, a in rows:
        if i not in by_index:
            continue
        it = by_index[i]
        box = converted[i]
        asset_rows.append({"이름": name, "자산 종류": f"제118조의2제{it.number}호 {cg.LABEL[it.number]}", "양도일": _iso(it.transfer), "취득일": _iso(it.acquisition),
                           "양도가액": box["transfer_price"]["원화"], "취득가액": box["acquisition_price"]["원화"],
                           "자본적지출액": box["capital_expenditure"]["원화"], "양도비": box["transfer_expenses"]["원화"],
                           "외국에 낸 세액": box["foreign_tax_paid"]["원화"], "외국납부세액으로 쓴 금액": it.foreign_tax,
                           "외화차입금 환차익": it.fx_gain,
                           "원화 환산": {_LABELS[k]: v["식"] for k, v in box.items() if v["외화"] is not None},
                           "세율 근거": ("구 제118조의5제1항제2호 " + ("중소기업 주식등 10%" if a.sme else "그 밖의 주식등 20%")) if it.number == 3
                           else f"제118조의5제1항 — 제55조제1항({year}년 구간표)"})

    any_tax = any(it.foreign_tax for it in items)
    methods: list[str | None]
    if not any_tax:
        methods = [None]
        if foreign_tax_method:
            assumptions.append(f"외국납부세액으로 쓸 금액이 없어 foreign_tax_method='{foreign_tax_method}'는 쓰지 않았습니다.")
    elif foreign_tax_method:
        methods = [foreign_tax_method]
    else:
        methods = ["세액공제", "필요경비"]
    cases: dict[str, Any] = {}
    for method in methods:
        try:
            cases[method or "없음"] = cg.compute(items, year, day, method)
        except cg.Loss as exc:
            if method == "필요경비" and len(methods) > 1:
                cases[method] = errors.input_error(errors.RangeProblem(f"필요경비 산입 경우: {exc}"))
                continue
            return errors.input_error(errors.RangeProblem(str(exc)), **({"넘길 도구": calls} if calls else {}))
    common = {"과세기간": year, "적용 판": credit_rule.value["edition"], "자산별": asset_rows}
    if excluded:
        common["제외한 자산"] = excluded
    if len(cases) == 1:
        (key, case), = cases.items()
        rows_out = case.pop("자산별")
        for row, calc in zip(asset_rows, rows_out):
            row.update({k: v for k, v in calc.items() if k != "이름"})
        report["결과"] = {**common, "외국납부세액 방법": None if key == "없음" else key, **case}
    else:
        report["결과"] = {**common, "외국납부세액 방법": None, "경우별": cases}
        done = {k: v for k, v in cases.items() if "결정세액" in v}
        if len(done) == 2:
            a_tax, b_tax = done["세액공제"]["결정세액"], done["필요경비"]["결정세액"]
            report["결과"]["세액이 적은 방법"] = "같음" if a_tax == b_tax else ("세액공제" if a_tax < b_tax else "필요경비")
        checks.append("외국납부세액은 세액공제와 필요경비 산입 중 납세자가 고릅니다(제118조의6제1항). 두 경우의 결정세액만 비교했고 권하지 않습니다. 지방소득세는 비교에 넣지 않았습니다.")
    report["결과"]["신고기한"] = cg.deadlines(items, year, day)

    judgements.append({"항목": "장기보유특별공제", "결론": "0원 — 국외자산은 장기보유특별공제를 공제하지 않음", "근거": "소득세법 제118조의8 단서"})
    judgements.append({"항목": "세율", "결론": "제1·2·5호 자산은 보유기간과 상관없이 제55조제1항 세율(단기 보유 세율·중과 없음)"
                       + ("; 제3호 주식등은 중소기업 10%·그 밖 20%" if any(it.number == 3 for it in items) else ""),
                       "근거": "소득세법 제118조의5제1항, 제55조제1항(양도일이 속한 해의 구간표)"})
    judgements.append({"항목": "기본공제", "결론": ("제1·2·5호 자산과 제3호 주식등에서 각각 연 250만원" if deduction_rule.value["by_group"] else "국외자산 양도소득금액에서 연 250만원")
                       + " — 먼저 양도한 자산의 양도소득금액부터", "근거": deduction_rule.source})
    judgements.append({"항목": "국내자산과 구분", "결론": "같은 해 국내자산을 양도했어도 국외자산의 과세표준·산출세액은 따로 계산하고 국외자산 결손금은 국내자산과 통산하지 않음",
                       "근거": "서면인터넷방문상담4팀-962(2005.6.16., 부동산거래관리과-629 관련참고자료)"})
    if any(it.number == 3 for it in items):
        checks.append("제118조의2제3호의 '대통령령으로 정하는 주식등' 해당 여부 — 그때 시행령 원문은 받아 두지 않았습니다.")
    for it in items:
        if it.number == 2:
            listed = cg.rule("rights_listed", it.transfer)
            if listed is not None and not listed.value:
                checks.append(f"{it.name}: 제118조의2제2호는 2016.1.1. 판이 '대통령령으로 정하는 부동산에 관한 권리', 2019.1.1. 판이 가·나·다목입니다. 그 사이 개정 시행일은 받아 둔 원문으로 확정하지 못했으니 그해 법문과 시행령으로 범위를 확인하세요.")
        if it.number == 5:
            checks.append(f"{it.name}: 기타자산의 범위는 시행령 제178조의2제4항(제94조제1항제4호 기타자산, 미등기 부동산에 관한 권리)으로 확인하세요(2026.12.29. 기준 문언).")
        if it.fx_gain:
            checks.append(f"{it.name}: 외화차입금 환차익 {it.fx_gain:,}원은 넣은 금액을 양도차익에서 뺐습니다. 환차익 금액의 계산은 도구가 하지 않습니다(제118조의2 단서).")
    if fx_used:
        checks.append("환율은 양도가액·필요경비를 받거나 지출한 날 현재 외국환거래법에 따른 기준환율 또는 재정환율입니다(시행령 제178조의5제1항). 도구는 환율을 조회하지 않고 넣은 값을 씁니다.")
        checks.append("장기할부조건(시행령 제162조제1항제3호)이면 그 호의 양도일·취득일을 받은 날·지출한 날로 보아 그날의 환율로 넣으세요(시행령 제178조의5제2항).")
    if any(converted[i]["foreign_tax_paid"]["외화"] is not None for i, _, _, _ in rows if i in by_index):
        checks.append("외국에 낸 세액의 원화 환산 기준일·환율은 받아 둔 원문(시행령 제178조의5는 양도가액·필요경비)에 정해져 있지 않아 넣은 date·rate로 환산했습니다.")
    if any(converted[i]["foreign_tax_paid"]["원화"] for i, _, _, _ in rows if i in by_index):
        checks.append("외국에 낸 세액이 시행령 제178조의7제1항의 국외자산 양도소득세액(외국정부가 개인의 양도소득금액을 과세표준으로 과세한 세액 또는 그 부가세액)인지 확인하세요.")
        checks.append("국외에서 원천징수된 세액 가운데 납부하였거나 납부할 것으로 확정되지 않은 금액은 공제 대상이 아닙니다(서면법규과-1015, 2014.9.21.).")
        checks.append("세액공제·필요경비 산입 신청서는 확정신고(예정신고 포함)기한 안에 납세지 관할세무서장에게 냅니다(시행령 제178조의7제2항).")
    if any(it.number != 3 for it in items):
        checks.append("제118조의5제2항이 준용하는 제104조제4항(세율 조정)은 반영하지 않았습니다 — 받아 둔 원문에 제104조가 없습니다.")
    if needed and any(x.endswith("actual_price_confirmed") for x in needed):
        checks.append("양도가액·취득가액을 실지거래가액으로 확인할 수 있다고 보고 계산했습니다. 확인할 수 없으면 시가·환산 방법(제118조의3제1항 단서·제118조의4제1항제1호 단서)이라 이 도구의 범위 밖입니다.")
    checks.append("지방소득세는 기존 양도세 도구와 같이 산출세액의 10%로 냈습니다. 외국납부세액공제가 지방소득세에 미치는지는 지방세법 원문을 받아 두지 않아 확인하세요.")
    if len({it.transfer for it in items}) < len(items):
        assumptions.append("같은 날 양도한 자산은 넣은 순서대로 기본공제를 뺐습니다(추정).")
    return report


TOOLS = (
    Tool(fn=foreign_asset_capital_gains_tax, group="international",
         ko="국외자산 양도소득세 — 받은 날·낸 날 환율 환산, 장기보유특별공제 없음, 기본공제(2019년까지 묶음별), 외국납부세액공제 자산별 한도(A×B/C) 또는 필요경비 산입, 2019.12.31. 이전 국외 주식 10%·20% (소득세법 제118조의2~제118조의8)",
         en="Capital gains tax on a resident's foreign assets — FX at receipt/payment dates, no long-term holding deduction, basic deduction (by group through 2019), per-asset foreign tax credit limit (A×B/C) or expense deduction, pre-2020 foreign shares at 10%/20% (ITA Arts. 118-2 to 118-8)",
         sample={"assets": [{"asset_type": "부동산", "transfer_date": "2026-03-15", "acquisition_date": "2018-06-01",
                             "transfer_price": {"amount": 800000, "rate": 1400, "date": "2026-03-15"},
                             "acquisition_price": {"amount": 500000, "rate": 1100, "date": "2018-06-01"},
                             "transfer_expenses": 20000000, "foreign_tax_paid": 30000000, "foreign_tax_qualifies": True,
                             "actual_price_confirmed": True, "name": "미국 주택"}],
                 "resident_5y": True}, options=_READ_ONLY),
)
