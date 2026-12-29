"""취득세 감면 세액(지방세특례제한법) — 감면 전 → 감면 → 최소납부세제(제177조의2) → 지방교육세·농어촌특별세 → 추징 이자상당액(제178조제2항)."""

from decimal import Decimal
from fractions import Fraction
from typing import Annotated, Any, Literal

from pydantic import Field, StrictBool, StrictFloat

from ..engine import calc_local_relief as LR
from ..engine import errors
from . import Tool
from ._common import _READ_ONLY, CalendarDate, Won



def _fraction(value: float | int, name: str, problems: list[str]) -> Fraction:
    d = Decimal(str(value)).normalize()
    exp = d.as_tuple().exponent
    if isinstance(exp, int) and exp < -4:
        problems.append(f"{name}={value} — 소수 넷째 자리까지 넣으세요.")
    return Fraction(d) / 100


def local_tax_relief(
    acquired_on: Annotated[CalendarDate, Field(description="취득일(납세의무 성립일, YYYY-MM-DD) — 제177조의2 판·적용 시작일을 이 날로 고름. 2018-01-01~2028-12-31")],
    tax_base: Annotated[Won, Field(description="취득세 과세표준(원)")],
    rate_percent: Annotated[StrictFloat, Field(gt=0, le=20, allow_inf_nan=False, description="적용 표준세율(%) — 예: 4(부동산 매매), 1(6억원 이하 주택), 7(비영업용 승용차). 중과가 걸리면 일반세율을 넣고 중과세율은 surcharge_rate_percent")],
    object_class: Annotated[Literal["부동산", "주택 유상거래", "부동산 외", "자동차"], Field(description="물건 — 지방교육세 본문 계산을 고름: 부동산(토지·건물 등, (세율 − 2%) × 20%), 주택 유상거래(지방세법 제11조제1항제8호, 세율 × 50% × 20%), 부동산 외(기계장비·선박·항공기 등), 자동차(제124조 — 지방교육세 없음). 이자상당액은 부동산·주택만")],
    relief_type: Annotated[Literal["면제", "감면율", "공제", "한도"], Field(description="감면 방식 — 면제(세액감면율 100% 또는 세율 전부 경감), 감면율(relief_percent% 경감), 공제('relief_amount원 이하면 면제, 넘으면 relief_amount원 공제'형), 한도(relief_percent% 경감하되 relief_cap원까지)")],
    relief_article: Annotated[str, Field(min_length=1, max_length=200, description="감면 조문 — 예: '제22조의2제1항', '제36조의3제1항제1호'(취득일 시행본의 조·항·호). 감면조례·조세특례제한법이면 그 조문 이름. 제177조의2 제외 목록·적용 시작일 대조와 근거 표시에 씀(해당 여부는 판정하지 않음)")],
    relief_percent: Annotated[StrictFloat | None, Field(gt=0, le=100, allow_inf_nan=False, description="감면율(%) — relief_type이 감면율·한도일 때. 예: 50")] = None,
    relief_amount: Annotated[Won | None, Field(description="공제액(원) — relief_type이 공제일 때. 예: 생애최초 2,000,000")] = None,
    relief_cap: Annotated[Won | None, Field(description="감면 한도(원) — relief_type이 한도일 때")] = None,
    relief_basis: Annotated[Literal["지방세특례제한법", "감면조례", "감면조례(조세특례제한법 위임)", "조세특례제한법"], Field(description="감면 근거 — 지방세특례제한법(기본), 지방자치단체 감면조례, 조세특례제한법 위임 감면조례(제177조의2제2항 단서), 조세특례제한법")] = "지방세특례제한법",
    ordinance_minimum_tax: Annotated[StrictBool | None, Field(description="감면조례만: 조례가 제177조의2제1항을 적용하기로(true)·적용하지 않기로(false) 정했는지(같은 조 제3항). 생략하면 제2항대로 적용하고 확인 요청")] = None,
    minimum_tax_applies: Annotated[StrictBool | None, Field(description="지방세특례제한법 감면만: 조문 MCP로 확인한 제177조의2 대상 여부(제외 목록·조문별 적용 시작일). 넣으면 도구의 표 대신 이 값을 씀. 200만원 기준은 도구가 셈")] = None,
    aggregated_tax: Annotated[Won | None, Field(description="2022.1.1. 이후 취득: 연부취득 매회 세액 합산, 1년 이내 동일 소유자·연접 부동산 취득 세액 합산(제177조의2제1항제1호 괄호, 원). 200만원 기준 판정에만 씀")] = None,
    surcharge_rate_percent: Annotated[StrictFloat | None, Field(gt=0, le=20, allow_inf_nan=False, description="면제 대상에 지방세법 제13조 중과세율이 걸리면 그 세율(%). 판정하지 않고 두 금액을 함께 냄")] = None,
    rural_exempt_relief: Annotated[StrictBool | None, Field(description="농어촌특별세 감면분(제5조제1항제1호)이 비과세(제4조 — 예: 제12호·시행령 제4조제7항)인지. 생략하면 과세로 계산하고 확인 요청")] = None,
    rural_exempt_base: Annotated[StrictBool | None, Field(description="농어촌특별세 본세분(제5조제1항제6호)이 비과세(제4조 — 예: 제9호·제11호 서민주택, 제10호의2 자동차)인지. 생략하면 자동차는 비과세, 그 밖은 과세로 계산하고 확인 요청")] = None,
    clawback_on: Annotated[CalendarDate | None, Field(description="추징 사유가 발생한 날(YYYY-MM-DD) — 넣으면 추징세액과 이자상당액을 계산")] = None,
    payment_due: Annotated[CalendarDate | None, Field(description="당초 감면받은 취득세의 납부기한(YYYY-MM-DD) — 추징 때 필수. 이자 기간은 그 다음 날부터")] = None,
    clawback_ratio: Annotated[StrictFloat, Field(gt=0, le=1, allow_inf_nan=False, description="추징할 '그 해당 부분'의 비율(0 초과 1 이하, 기본 1) — 예: 면적 40%만 다른 용도면 0.4")] = 1,
    relief_granted_on: Annotated[CalendarDate | None, Field(description="부동산 취득세 감면을 받은 날(YYYY-MM-DD) — 2020.1.15. 이후면 이자상당액 가산. 생략하면 취득일이 2020.1.15. 이후일 때 그 뒤 감면으로 봄")] = None,
    unavoidable: Annotated[StrictBool, Field(description="파산선고·천재지변 등 부득이한 사유로 추징되는지(시행령 제123조의2제2항) — 이자상당액 없음")] = False,
    refunded_before_clawback: Annotated[StrictBool, Field(description="지방세기본법 제60조로 환급·충당한 뒤 추징 사유가 생겼는지 — true면 범위 밖")] = False,
) -> dict:
    """Special Local Taxation Act relief amounts: exemption or reduction, the 85% minimum-payment limit (Art. 177-2), local education and rural special tax effects, and clawback interest (Art. 178(2)) (지방세 감면 세액).
    언제: 취득세가 지방세특례제한법·감면조례로 면제·경감되는 취득의 감면 뒤 세액(본세·지방교육세·농어촌특별세)과, 감면 뒤 추징 사유가 생겼을 때 추징세액·이자상당액이 필요할 때.
    입력: 취득일, 과세표준, 표준세율, 물건, 감면 방식(면제·감면율·공제·한도)과 감면 조문. 감면 해당 여부는 판정하지 않음 — 세법 MCP(korean-tax-mcp)의 local_tax_relief_guide·law_article로 확인한 결과를 넣는다.
    차례: 감면 전 세액 → 감면액 → 최소납부세제(면제이고 산출세액 200만원 초과면 85%, 제외 목록·조문별 적용 시작일은 취득일 판) → 지방교육세(감면율만큼 감면) → 농어촌특별세(감면세액 20% + 2% 세액 10%) → 추징 이자상당액(2023.12.31.까지 기간 1일 10만분의 25, 2024.1.1.부터 22).
    원문으로 하나로 정해지지 않는 곳은 기본값과 다른 읽기 금액을 함께 낸다: 공제·한도형의 지방교육세 감면율, 농어촌특별세 제6호의 감면 반영, 면제에 중과세율이 겹친 경우.
    범위 밖: 2017.12.31. 이전·2029년 이후 취득, 재산세·등록면허세 감면, 환급·충당 뒤 추징, 추징세액 신고기한·가산세(local_tax_penalty), 중과가 걸린 감면율·공제·한도 감면.
    결과: 감면 전·감면액·감면 후 취득세, 최소납부세제 판단, 지방교육세·농어촌특별세(다른 읽기 포함), 납부 합계, 추징(추징세액·이자 기간·이자상당액), 단계·판단·확인할 것·가정·범위 밖."""
    problems: list[str] = []
    rate = _fraction(rate_percent, "rate_percent", problems)
    pct = _fraction(relief_percent, "relief_percent", problems) if relief_percent is not None else None
    surcharge = _fraction(surcharge_rate_percent, "surcharge_rate_percent", problems) if surcharge_rate_percent is not None else None
    ratio = Fraction(Decimal(str(clawback_ratio)))
    needs = {"면제": (), "감면율": ("relief_percent",), "공제": ("relief_amount",), "한도": ("relief_percent", "relief_cap")}[relief_type]
    given = {"relief_percent": relief_percent, "relief_amount": relief_amount, "relief_cap": relief_cap}
    for k in needs:
        if given[k] is None:
            problems.append(f"relief_type='{relief_type}'에는 {k}가 필요합니다.")
    for k, v in given.items():
        if v is not None and k not in needs:
            problems.append(f"relief_type='{relief_type}'에는 {k}를 넣지 않습니다(필요한 칸: {', '.join(needs) or '없음'}).")
    ref = None
    if relief_basis == "지방세특례제한법":
        ref = LR.parse_ref(relief_article)
        if ref is None and minimum_tax_applies is None:
            problems.append(f"relief_article '{relief_article}' — 조·항·호로 넣으세요(예: '제22조의2제1항', '제36조의3제1항제1호'). 읽을 수 없는 꼴이면 minimum_tax_applies로 제177조의2 대상 여부를 넣으세요.")
    if minimum_tax_applies is not None and relief_basis != "지방세특례제한법":
        problems.append("minimum_tax_applies는 relief_basis='지방세특례제한법'일 때만 넣습니다.")
    if ordinance_minimum_tax is not None and relief_basis != "감면조례":
        problems.append("ordinance_minimum_tax는 relief_basis='감면조례'일 때만 넣습니다.")
    if surcharge is not None and surcharge <= rate:
        problems.append("surcharge_rate_percent는 rate_percent(일반세율)보다 커야 합니다.")
    claw_fields = {"payment_due": payment_due, "relief_granted_on": relief_granted_on}
    if clawback_on is None:
        extra = [k for k, v in claw_fields.items() if v is not None] + (["clawback_ratio"] if ratio != 1 else []) + (["unavoidable"] if unavoidable else []) \
            + (["refunded_before_clawback"] if refunded_before_clawback else [])
        if extra:
            problems.append(f"{', '.join(extra)}는 추징(clawback_on)을 넣을 때만 씁니다.")
    else:
        if payment_due is None:
            problems.append("추징을 계산하려면 payment_due(당초 취득세 납부기한)가 필요합니다.")
        elif payment_due < acquired_on:
            problems.append("payment_due가 취득일보다 이릅니다.")
        if clawback_on < acquired_on:
            problems.append("clawback_on(추징 사유 발생일)이 취득일보다 이릅니다.")
        if relief_granted_on is not None and relief_granted_on < acquired_on:
            problems.append("relief_granted_on이 취득일보다 이릅니다.")
        if relief_granted_on is not None and relief_granted_on > clawback_on:
            problems.append("relief_granted_on(감면받은 날)이 clawback_on(추징 사유 발생일)보다 늦습니다.")
    if problems:
        return errors.input_error(*problems)

    if not LR.in_support(acquired_on):
        return errors.input_error(errors.RangeProblem(
            f"취득일 {acquired_on.isoformat()} — 이 도구는 {LR.SUPPORT_FROM.isoformat()}~{LR.SUPPORT_TO.isoformat()} 취득분만 계산합니다. "
            "2015.1.1.~2017.12.31. 취득분은 조문별 적용 시작일이 부칙 세 겹(법률 제12955호 부칙 제12조·제13637호 부칙 제5조·제14477호 부칙 제9조)이라 받지 않습니다."),
            kind=errors.OUT_OF_RANGE)
    ranges = []
    if refunded_before_clawback:
        ranges.append("환급·충당한 뒤 생긴 추징 사유의 이자상당액(시행령 제123조의2제1항제1호 단서 — 지방세기본법 시행령 제43조제1항의 날부터)은 범위 밖입니다.")
    is_exemption = relief_type == "면제" or (relief_type == "감면율" and pct == 1)
    if surcharge is not None and not is_exemption:
        ranges.append("중과세율이 걸린 감면율·공제·한도 감면은 범위 밖입니다 — 감면 대상 세액(중과분 포함 여부)과 지방교육세(지방세법 제151조제1항제1호 가목·나목·라목)가 감면 조문마다 다릅니다.")
    if surcharge is not None and clawback_on is not None:
        ranges.append("중과세율이 걸린 면제의 추징은 범위 밖입니다 — 감면된 세액이 두 읽기마다 다릅니다.")
    if ranges:
        return errors.input_error(*[errors.RangeProblem(x) for x in ranges])

    inp = LR.Inputs(acquired_on=acquired_on, tax_base=tax_base, rate=rate, object_class=object_class, relief_type=relief_type,
                    relief_article=relief_article.strip(), relief_percent=pct, relief_amount=relief_amount, relief_cap=relief_cap,
                    relief_basis=relief_basis, ordinance_minimum_tax=ordinance_minimum_tax, minimum_tax_applies=minimum_tax_applies,
                    aggregated_tax=aggregated_tax, surcharge_rate=surcharge, rural_exempt_relief=rural_exempt_relief,
                    rural_exempt_base=rural_exempt_base, clawback_on=clawback_on, payment_due=payment_due, clawback_ratio=ratio,
                    relief_granted_on=relief_granted_on, unavoidable=unavoidable)
    rep = LR.Report()
    tax = LR.trunc_won(tax_base, rate)
    if aggregated_tax is not None:
        if not LR.known_rate(f"{LR.G}.aggregation", acquired_on).value:
            rep.assumptions.append("2021.12.31. 이전 취득은 제177조의2제1항제1호에 합산 규정이 없어 aggregated_tax를 쓰지 않았습니다.")
        elif aggregated_tax < tax:
            return errors.input_error(f"aggregated_tax({aggregated_tax:,}원)는 이번 취득의 산출세액({tax:,}원) 이상이어야 합니다(합산한 세액).")
    v = LR.trunc_won(tax_base, 2, div=100)
    exemption_now = is_exemption or any(LR._is_exempt(inp, t, LR._raw_relief(inp, t)) for t in (tax, v))
    cover = LR.article_cover(inp, ref, rep) if exemption_now else LR.Cover("대상 아님", "면제 아님")

    article_label = ("지방세특례제한법 " + LR.ref_text(ref)) if ref is not None else relief_article.strip()
    result: dict[str, Any] = {"취득일": acquired_on.isoformat(), "감면_조문": article_label, "감면_근거": relief_basis, "감면_방식": relief_type}
    if surcharge is not None:
        names = ["제177조의2를 적용하는 경우", "적용하지 않는 경우"] if cover.status == "판정 필요" else [None]
        cases: dict[str, Any] = {}
        for nm in names:
            covered = cover.status == "대상" if nm is None else nm.startswith("제177조의2를")
            for k, v in LR.surcharge_cases(inp, covered, cover.reason or "제177조의2 비대상(판정 필요의 한 경우)").items():
                cases[k if nm is None else f"{nm} — {k}"] = v
        rep.pending.append("면제 대상에 지방세법 제13조 중과세율이 걸린 경우 — 제177조의2제1항 괄호('제13조제1항부터 제4항까지의 세율은 적용하지 아니한 감면율')를 "
                           "'중과를 빼고 일반세율 세액만 감면'으로 읽는지, '일반세율분만 감면하고 중과분은 전액 납부'로 읽는지, 감면 조문이 중과를 배제하는지에 따라 금액이 갈려 판정하지 않음")
        rep.checks.append("중과가 겹친 면제의 지방교육세(지방세법 제151조제1항제1호 가목·나목·라목)와 농어촌특별세는 두 읽기마다 달라 계산하지 않았습니다.")
        rep.assumptions.append("200만원 기준은 지방세법에 따라 산출한 세액(중과세율 세액)으로 판정했습니다.")
        result.update({"상태": "판정 필요", "판정 필요": rep.pending, "경우별": cases})
    elif cover.status == "판정 필요":
        cases = {"제177조의2를 적용하는 경우": LR.compute_case(inp, True, "", rep, notes=True),
                 "제177조의2를 적용하지 않는 경우": LR.compute_case(inp, False, "제177조의2 비대상(판정 필요의 한 경우)", rep, notes=False)}
        if cases["제177조의2를 적용하는 경우"]["납부"] == cases["제177조의2를 적용하지 않는 경우"]["납부"]:
            rep.pending.clear()
            result.update({"상태": "계산", **cases["제177조의2를 적용하는 경우"]})
            result["최소납부세제"]["이유"] += " — 제외 목록·적용 시작일과 상관없이 같은 금액"
        else:
            result.update({"상태": "판정 필요", "판정 필요": rep.pending, "경우별": cases})
    else:
        result.update({"상태": "계산", **LR.compute_case(inp, cover.status == "대상", cover.reason, rep, notes=True)})

    if rural_exempt_relief is None and object_class != "자동차":
        rep.checks.append("농어촌특별세 비과세(농어촌특별세법 제4조·시행령 제4조 — 서민주택, 자경농민 농지, 제12호의 감면 목록 등)는 판정하지 않았습니다. 해당하면 rural_exempt_relief·rural_exempt_base에 넣으세요.")
    elif rural_exempt_relief is None:
        rep.checks.append("자동차 취득세 감면분의 농어촌특별세(제5조제1항제1호)가 비과세인지(농어촌특별세법 제4조제12호·시행령 제4조제7항 등) 확인해 rural_exempt_relief로 넣으세요. 넣지 않아 과세로 계산했습니다.")
    if ref is not None:
        rep.checks.append("감면 조문은 취득일 시행본의 조·항·호로 넣어야 제177조의2 목록과 맞게 대조됩니다(조문 번호가 판마다 바뀐 곳이 있음 — 예: 제20조제1호 → 제20조제1항제1호).")
    if clawback_on is not None:
        rep.checks.append("추징 사유(제178조제1항 또는 개별 감면 조문의 추징 규정)와 '그 해당 부분'의 비율은 판정하지 않았습니다(입력).")
    report: dict[str, Any] = {
        "결과": result, "근거": LR.BASIS, "판단": rep.judgements, "필요한 입력": rep.needed, "확인할 것": list(dict.fromkeys(rep.checks)),
        "가정": list(dict.fromkeys(["산출세액(과세표준 × 세율)과 감면액·추징세액은 원 미만을 버렸습니다(추정 — 신고서 원 단위)."] + rep.assumptions)),
        "범위 밖": LR.SCOPE_OUT,
        "감면_요건_확인": [
            {"서버": "korean-tax-mcp", "도구": "local_tax_relief_guide", "안내": "감면 해당 여부·추징 요건"},
            {"서버": "korean-tax-mcp", "도구": "law_article", "law_name": "지방세특례제한법", "article": "177의2", "as_of": acquired_on.strftime("%Y%m%d"),
             "안내": "제외 목록·조례 적용 여부를 항·호까지 확인"},
        ],
    }
    if ref is not None:
        report["감면_요건_확인"].append({"서버": "korean-tax-mcp", "도구": "law_article", "law_name": "지방세특례제한법",
                                     "article": LR.ref_text(ref).removeprefix("제").split("제")[0].replace("조", ""),
                                     "as_of": acquired_on.strftime("%Y%m%d"), "안내": "감면 조문의 감면 방식·한도·추징 규정"})
    return report


TOOLS = (
    Tool(fn=local_tax_relief, group="local_tax",
         ko="지방세 감면 세액 — 취득세 감면액, 최소납부세제(지방세특례제한법 제177조의2, 취득일 판의 제외 목록·조문별 적용 시작일), 지방교육세·농어촌특별세, 추징 이자상당액(제178조제2항)",
         en="Acquisition-tax relief under the Special Local Taxation Act — relief, 85% minimum-tax limit by edition, education and rural special tax effects, clawback interest",
         sample={"acquired_on": "2026-03-10", "tax_base": 50_000_000, "rate_percent": 7, "object_class": "자동차",
                 "relief_type": "면제", "relief_article": "제22조의2제1항", "rural_exempt_relief": True}, options=_READ_ONLY),
)
