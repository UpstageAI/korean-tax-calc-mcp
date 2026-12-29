"""비거주자 소득세 과세방법·종합과세 신고(소득세법 제121조·제122조·제124조·제126조제5항) — 대부분은 '원천징수로 끝남'이 답이다."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from ..engine import calc_nonres_income as NR
from ..engine import errors
from ..engine.rate_table import known_rate
from . import Tool
from ._common import _READ_ONLY, Won

Kind = Literal["이자", "배당", "부동산", "선박등임대", "사업", "인적용역", "근로", "퇴직", "연금", "부동산등양도", "사용료", "유가증권양도", "기타"]


class IncomeRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Annotated[Kind, Field(description="국내원천소득 구분(소득세법 제119조): 이자(1호)·배당(2호)·부동산(3호, 임대 등)·선박등임대(4호)·사업(5호)·인적용역(6호)·근로(7호)·퇴직(8호)·연금(8호의2)·부동산등양도(9호)·사용료(10호)·유가증권양도(11호)·기타(12호)")]
    amount: Annotated[Won, Field(description="지급금액(수입금액, 원). 근로는 총급여(비과세 제외), 연금은 연금소득금액(pension_income으로 구한 값)")]
    income_amount: Annotated[Won | None, Field(description="종합과세할 때의 소득금액(필요경비를 뺀 금액, 원). 생략하면 amount 그대로(필요경비 0). 근로·연금·퇴직·부동산등양도에는 넣지 않음")] = None
    pe_attributable: Annotated[StrictBool | None, Field(description="국내사업장에 귀속되는 소득인지(제156조제1항: 국내사업장과 실질적으로 관련되거나 귀속). has_pe=true일 때 이자·배당·선박등임대·사업·인적용역·사용료·유가증권양도·기타 행에 넣음. 판정은 하지 않음")] = None
    withheld_tax: Annotated[Won | None, Field(description="이 소득에서 원천징수된 소득세(원, 지방소득세 제외). 종합과세 행은 기납부세액으로 공제(제124조제1항 → 제76조 준용, 제156조제7항 원천징수분은 같은 항 단서)")] = None
    housing_rental_treatment: Annotated[Literal["비과세", "분리과세", "종합과세"] | None, Field(description="부동산 행이 주택임대소득이면 housing_rental_income으로 가린 결과(제12조제2호나목 비과세·제14조제3항제7호 분리과세 — 비거주자도 제122조제1항으로 준용)")] = None
    separate_tax: Annotated[Won | None, Field(description="housing_rental_treatment='분리과세'일 때 housing_rental_income의 분리과세 세액(원)")] = None
    name: Annotated[str | None, Field(max_length=100, description="결과에 보일 이름(예: '서울 아파트 임대')")] = None


def nonresident_income_tax_return(
    year: Annotated[StrictInt, Field(description="귀속연도(2016~2026)")],
    has_pe: Annotated[StrictBool, Field(description="국내사업장이 있는지(소득세법 제120조 — 고정된 장소, 지점·사무소·6개월 넘는 건설현장 등, 종속대리인). 도구는 판정하지 않음")],
    incomes: Annotated[list[IncomeRow], Field(min_length=1, max_length=50, description="그 해 국내원천소득 행 목록")],
    birth_year: Annotated[StrictInt | None, Field(ge=1900, description="본인 출생연도 — 경로우대 추가공제(70세 이상), 귀속연도보다 늦을 수 없음")] = None,
    disabled: Annotated[StrictBool, Field(description="본인이 장애인(추가공제 200만원)이면 true")] = False,
    self_extra_claim: Annotated[Literal["부녀자", "한부모"] | None, Field(description="본인이 부녀자(제51조제1항제3호)·한부모(제6호) 요건을 갖췄다고 보면 — 비거주자에게 되는지 원문·해석으로 확인되지 않아 기본 계산에는 넣지 않고 다른 읽기 금액만 냄")] = None,
    other_income_deductions: Annotated[Won, Field(description="그 밖의 소득공제(원) — 연금보험료공제(제51조의3) 등. 특별소득공제(제52조)는 넣지 않음")] = 0,
    other_tax_credits: Annotated[Won, Field(description="그 밖의 세액공제(원) — 기장세액공제·연금계좌세액공제 등. 자녀세액공제·특별세액공제(표준세액공제 포함)는 넣지 않음")] = 0,
    prepaid_tax: Annotated[Won, Field(description="중간예납·수시부과 등 이미 낸 소득세(원, 원천징수 제외)")] = 0,
    residence_country: Annotated[str | None, Field(max_length=60, description="거주지국(조약 제한세율 확인 안내용, 예: 'US')")] = None,
) -> dict:
    """Nonresident income tax: taxation method by Income Tax Act Art. 121, and the global income tax return only where it applies (비거주자 소득세 과세방법·종합과세 신고).
    언제: 비거주자의 국내원천소득을 원천징수로 끝내는지, 종합소득세 확정신고를 하는지 가르고 그 세액을 구할 때. 대부분은 '종합과세 신고 대상 아님 — 지급할 때 원천징수로 끝남(제156조제1항)'.
    갈래: 국내사업장이 없고 국내원천 부동산소득도 없으면 소득별 분리과세(제121조제3항) — 근로·연금소득만 거주자처럼 계산(제126조제5항), 인적용역소득이 있으면 종합과세 선택(제121조제5항) 두 금액.
      국내사업장이 있거나 부동산소득이 있으면 종합과세(제121조제2항) — 국내사업장에 귀속되지 않는 원천징수 소득은 분리(제4항). 퇴직·부동산등양도는 분류과세(기존 도구로 넘김).
    종합과세: 거주자 규정 준용(제122조제1항) — 본인 기본·추가공제만, 본인 외 인적공제·특별소득공제·제59조의2·제59조의4 세액공제(표준세액공제 포함) 없음.
    입력: 귀속연도, 국내사업장 여부(has_pe), 소득 행(종류·지급금액·소득금액·국내사업장 귀속 여부·원천징수세액), 본인 출생연도·장애 여부. 국내사업장 해당·귀속 여부는 판정하지 않음."""
    problems: list[str] = []
    for i, inc in enumerate(incomes):
        tag = f"incomes[{i}]({inc.kind})"
        w156 = NR.KINDS[inc.kind][1]
        if inc.pe_attributable is not None and not has_pe:
            problems.append(f"{tag}: pe_attributable은 has_pe=true일 때만 넣습니다.")
        if has_pe and w156 and inc.pe_attributable is None:
            problems.append(f"{tag}: has_pe=true면 국내사업장 귀속 여부(pe_attributable)를 넣으세요 — 귀속되지 않으면 지급할 때 원천징수로 끝남(제121조④·제156조①).")
        if inc.pe_attributable is not None and not w156:
            problems.append(f"{tag}: pe_attributable은 이자·배당·선박등임대·사업·인적용역·사용료·유가증권양도·기타 행에만 넣습니다.")
        if inc.income_amount is not None and inc.kind in ("근로", "연금", "퇴직", "부동산등양도"):
            problems.append(f"{tag}: income_amount는 넣지 않습니다(근로는 총급여, 연금은 연금소득금액을 amount에).")
        if inc.income_amount is not None and inc.income_amount > inc.amount:
            problems.append(f"{tag}: income_amount({inc.income_amount:,})가 amount({inc.amount:,})보다 큽니다.")
        if inc.kind != "부동산" and (inc.housing_rental_treatment is not None or inc.separate_tax is not None):
            problems.append(f"{tag}: housing_rental_treatment·separate_tax는 부동산(주택임대) 행에만 넣습니다.")
        if inc.withheld_tax is not None and inc.withheld_tax > inc.amount:
            problems.append(f"{tag}: withheld_tax({inc.withheld_tax:,})가 amount({inc.amount:,})보다 큽니다.")
        if inc.separate_tax is not None and inc.housing_rental_treatment != "분리과세":
            problems.append(f"{tag}: separate_tax는 housing_rental_treatment='분리과세'일 때만 넣습니다.")
    if birth_year is not None and birth_year > year:
        problems.append(f"birth_year({birth_year})가 귀속연도({year})보다 늦습니다.")
    if problems:
        return errors.input_error(*problems)
    if not NR.in_support(year):
        return errors.input_error(errors.RangeProblem(f"귀속연도 {year} — 이 도구는 {NR.YEAR_FROM}~{NR.YEAR_TO} 귀속만 계산합니다."), kind=errors.year_kind(year))
    if not known_rate(f"{NR.G}.housing_separate", year).value and any(x.housing_rental_treatment == "분리과세" for x in incomes):
        return errors.input_error(f"housing_rental_treatment='분리과세': {year} 귀속에는 주택임대소득 분리과세가 없습니다(2019년 귀속부터, 2018년 귀속까지 총수입금액 2천만원 이하는 비과세 — 제12조제2호나목). housing_rental_income으로 가린 값을 넣으세요.")

    p = NR.Person(year, has_pe, birth_year, disabled, self_extra_claim, other_income_deductions, other_tax_credits, prepaid_tax)
    rows = [NR.Row(x.kind, x.amount, x.income_amount, x.pe_attributable, x.withheld_tax, x.housing_rental_treatment, x.separate_tax, x.name or "") for x in incomes]
    rep = NR.Report()
    person, cls = NR.classify(p, rows)
    lines: list[dict[str, Any]] = []
    kind_of: dict[int, str] = {}
    for idx, (row, g, why) in enumerate(cls):
        kind_of[idx] = g
        lines.append({"소득": NR.label(row), "제119조": NR.KINDS[row.kind][0], "금액": row.amount, "갈래": g, "근거": why,
                      **({"원천징수세액": row.withheld_tax} if row.withheld_tax is not None else {})})
        if g == "분리과세(원천징수)":
            rep.handoffs.append(NR.handoff_separate(p, row, residence_country))
        elif g == "분류과세":
            rep.handoffs.append(NR.handoff_classified(p, row))
    limits = known_rate(f"{NR.G}.separate_limits", year)
    result: dict[str, Any] = {"귀속연도": year, "국내사업장": "있음(입력)" if has_pe else "없음(입력)", "소득별": lines}
    alts: dict[str, Any] = {}
    classified = [rows[i] for i in kind_of if kind_of[i] == "분류과세"]
    classified_note = ""
    if classified:
        names = "·".join(dict.fromkeys(f"{r.kind}소득" if r.kind == "퇴직" else "부동산등양도소득" for r in classified))
        classified_note = f"{names}은 거주자와 같은 방법으로 분류과세 — 따로 계산·신고(제121조제2항, '넘김')"
    sep_rows = [rows[i] for i in kind_of if kind_of[i] == "분리과세(원천징수)"]
    sep_note = f"지급할 때 원천징수로 끝남(제121조제{'4' if has_pe else '3'}항·제156조제1항)"
    services = [r for r in sep_rows if r.kind == "인적용역"]
    unused: list[str] = []

    def _set(idx: int, g: str, why: str) -> None:
        kind_of[idx] = g
        lines[idx].update({"갈래": g, "근거": why})

    if person == "종합":
        basis = ("국내사업장 있음" if has_pe else "국내사업장 없음, 국내원천 부동산소득(제119조제3호) 있음") + " → 제121조제2항 종합과세"
        g_idx = [i for i in kind_of if kind_of[i] == "종합과세"]
        reasons: list[str] = []
        housing_sep_rows: list[NR.Row] = []
        for i in list(g_idx):
            r = rows[i]
            if r.kind != "부동산":
                continue
            if r.housing_rental_treatment == "비과세":
                _set(i, "주택임대 비과세(입력)", "제12조제2호나목(그 해 판) — 비거주자도 거주자와 같게(제122조①, 기준-2020-법령해석소득-0076)")
                g_idx.remove(i)
                reasons.append("주택임대소득은 비과세(제12조제2호나목)")
                if r.withheld_tax is not None or r.income_amount is not None:
                    unused.append(NR.label(r))
            elif r.housing_rental_treatment == "분리과세":
                _set(i, "분리과세 주택임대소득(입력)", "제14조제3항제7호·제64조의2 — 비거주자도 준용(제122조①, 서면-2020-법령해석국조-3106)")
                g_idx.remove(i)
                housing_sep_rows.append(r)
                if r.separate_tax is None:
                    rep.needed.append(f"{NR.label(r)}: separate_tax(housing_rental_income의 분리과세 세액) — 없으면 납부할 세액을 내지 않음")
            elif r.housing_rental_treatment is None:
                rep.checks.append(f"{NR.label(r)}: 주택임대소득이면 housing_rental_income으로 비과세(제12조제2호나목)·분리과세(제14조제3항제7호) 여부를 가려 housing_rental_treatment로 넣으세요 — "
                                  "비거주자도 제122조제1항으로 준용(서면-2020-법령해석국조-3106, 기준-2020-법령해석소득-0076). 넣지 않아 종합과세로 계산했습니다.")
        housing_sep_tax = sum(r.separate_tax or 0 for r in housing_sep_rows)
        housing_tax_known = all(r.separate_tax is not None for r in housing_sep_rows)
        fin = [i for i in g_idx if rows[i].kind in ("이자", "배당")]
        fin_total = sum(rows[i].amount for i in fin)
        if fin_total > limits.value["financial"]:
            return errors.input_error(errors.RangeProblem(
                f"국내사업장 귀속 이자·배당 합계 {fin_total:,}원이 {limits.value['financial']:,}원을 넘는 금융소득 종합과세(비교과세 제62조·배당가산)는 이 도구에서 계산하지 않습니다 — financial_income_aggregate로 계산하세요."))
        for i in fin:
            _set(i, "분리과세(제14조③6호 준용)", f"이자·배당 합계 {fin_total:,}원 ≤ {limits.value['financial']:,}원 — 거주자 방법 준용(제122조①, 서이46017-10750)")
            g_idx.remove(i)
            if rows[i].withheld_tax is not None:
                unused.append(NR.label(rows[i]))
        if fin:
            reasons.append("국내사업장 귀속 이자·배당은 제14조제3항제6호 준용으로 원천징수로 끝남(서이46017-10750)")
            rep.assumptions.append("국내사업장 귀속 이자·배당은 제127조에 따라 원천징수됐다고 보고 제14조제3항제6호를 준용했습니다(원천징수로 끝남).")
        other_idx = [i for i in g_idx if rows[i].kind == "기타"]
        other_total = sum(_income(rows[i]) for i in other_idx)
        other_rows: list[NR.Row] = []
        if other_idx and other_total <= limits.value["other"]:
            other_rows = [rows[i] for i in other_idx]
            for i in other_idx:
                _set(i, "분리과세(제14조③8호가목 준용)", f"기타소득금액 합계 {other_total:,}원 ≤ {limits.value['other']:,}원 — 합산하지 않는 쪽을 기본으로 함")
                g_idx.remove(i)
            reasons.append("국내사업장 귀속 기타소득은 제14조제3항제8호가목 준용으로 분리(기본 — 합산 금액은 '다른_읽기')")
            rep.checks.append("국내사업장 귀속 기타소득금액 300만원 이하의 분리과세(제14조제3항제8호가목, 합산 선택 가능)가 비거주자에게도 준용되는지는 원문·해석으로 확인되지 않음 — "
                              "합산한 금액은 '다른_읽기'. 8호가목은 제21조제1항 일부 호(복권 등 제외)에만 해당")
        if sep_rows:
            reasons.append(("원천징수 대상 소득은 " if reasons else "") + sep_note)
        g_rows = [rows[i] for i in g_idx]
        block = None
        if g_rows:
            block = NR.compute(p, g_rows, rep, title="종합과세(제122조)")
            result["종합과세"] = block
            net = block.get("납부할 세액", -block.get("환급받을 세액", 0))
            if housing_sep_rows:
                block["분리과세 주택임대 세액(입력)"] = housing_sep_tax
                block["결정세액 합계(제64조의2)"] = block["결정세액"] + housing_sep_tax
            head = "종합과세 신고 대상 — 다음 해 5월 1일~31일 종합소득세 확정신고(제124조제1항·제70조제1항): "
            if housing_sep_rows and not housing_tax_known:
                conclusion = head + "분리과세 주택임대 세액(separate_tax)을 넣어야 납부할 세액이 정해짐"
            else:
                total_due = net + housing_sep_tax
                conclusion = head + (f"납부할 세액 {total_due:,}원" if total_due >= 0 else f"환급받을 세액 {-total_due:,}원")
                if housing_sep_rows:
                    conclusion += f"(종합과세분 {net:,}원 + 분리과세 주택임대 세액 {housing_sep_tax:,}원)"
            if self_extra_claim:
                alt = NR.compute(p, g_rows, rep, title="종합과세(제122조)", extra=self_extra_claim, notes=False)
                if alt["결정세액"] != block["결정세액"]:
                    alts[f"{self_extra_claim}공제를 넣는 경우"] = _short(alt)
        elif housing_sep_rows:
            conclusion = ("종합소득세 확정신고 대상(분리과세 주택임대소득, 제70조 준용) — "
                          + (f"분리과세 세액 {housing_sep_tax:,}원" if housing_tax_known else "분리과세 세액(separate_tax)을 넣어야 세액이 정해짐")
                          + (". 그 밖의 소득: " + "; ".join(reasons) if reasons else ""))
        elif reasons:
            conclusion = "종합과세할 소득 없음 — " + "; ".join(reasons)
        else:
            conclusion = "종합과세할 소득 없음"
        if other_rows:
            alt = NR.compute(p, g_rows + other_rows, rep, title="종합과세(제122조)", notes=False)
            alts["기타소득(300만원 이하)을 합산하는 경우"] = _short(alt)
        if housing_sep_rows:
            alt = NR.compute(p, g_rows + [NR.Row("부동산", r.amount, r.income_amount, None, r.withheld_tax, None, None, r.name) for r in housing_sep_rows],
                             rep, title="종합과세(제122조)", notes=False)
            alts["주택임대소득을 종합과세로 합하는 경우(제64조의2①)"] = _short(alt)
            rep.checks.append("분리과세 주택임대소득은 '분리과세 세액 + 나머지 결정세액'과 '모두 합산한 결정세액' 중 고를 수 있음(제64조의2제1항) — 합산 금액은 '다른_읽기'(소득금액은 income_amount, 없으면 amount). 도구는 고르지 않음")
        if services:
            conclusion += ". 인적용역소득이 있어 확정신고로 종합과세를 고를 수 있음(제121조제5항) — 두 금액은 '인적용역_종합과세_선택'"
            result["인적용역_종합과세_선택"] = _election(p, g_rows, sep_rows, block, rep, limits.value["financial"])
        if g_rows or housing_sep_rows or services:
            result["신고·납부"] = ("다음 해 5월 1일~5월 31일(제124조제1항 → 제70조제1항; 성실신고확인 대상은 6월 30일, 제70조의2). 기한이 토요일·공휴일이면 다음 날(국세기본법 제5조)"
                                + ("" if g_rows or housing_sep_rows else " — 인적용역 종합과세를 고를 때만(제121조제5항)"))
            rep.handoffs.append({"소득": "개인지방소득세", "도구": "local_comprehensive_income_tax", "인자": {"year": year},
                                 "안내": "종합소득분 개인지방소득세(지방세법 제103조의19 등)는 따로 계산"})
        else:
            result["신고·납부"] = "종합과세할 소득이 없어 종합소득세 확정신고 없음" + (" — 분류과세 소득은 따로 신고" if classified else "")
        rep.checks.append("국내사업장에 귀속되는 소득이라도 제156조의3~제156조의6에 따라 원천징수되는 소득은 종합과세에서 빠집니다(제121조제2항) — 해당하면 pe_attributable=false로 넣으세요. "
                          "근로·연금소득이 이 원천징수 대상인지는 도구가 가리지 않음 — 해당하면 그 행은 종합과세 계산에서 빼고 넣으세요.")
        judged = "종합과세(제121조②)"
    else:
        basis = "국내사업장 없음, 국내원천 부동산소득(제119조제3호) 없음 → 제121조제3항 소득별 분리과세"
        w_rows = [rows[i] for i in kind_of if kind_of[i] == "거주자 준용(제126조⑤)"]
        parts = []
        if sep_rows:
            parts.append("지급할 때 원천징수로 끝남(제156조제1항)")
        block = None
        if w_rows:
            block = NR.compute(p, w_rows, rep, title="근로·연금소득(제126조⑤)")
            result["근로·연금소득(제126조⑤)"] = block
            parts.append(f"근로·연금소득은 거주자와 같은 방법(본인 공제만)으로 결정세액 {block['결정세액']:,}원(제126조제5항)")
            rep.checks.append("근로·연금소득을 제156조의5에 따른 원천징수로 납부했으면 확정신고 예외(제73조제1항)를 준용함(제126조제5항 단서) — 그렇지 않으면 다음 해 5월 확정신고.")
            if self_extra_claim:
                alt = NR.compute(p, w_rows, rep, title="근로·연금소득(제126조⑤)", extra=self_extra_claim, notes=False)
                if alt["결정세액"] != block["결정세액"]:
                    alts[f"{self_extra_claim}공제를 넣는 경우"] = _short(alt)
        conclusion = ("종합과세 신고 대상 아님 — " + ". ".join(parts)) if parts else "종합과세 신고·원천징수로 끝나는 소득 없음"
        if services:
            conclusion += ". 인적용역소득이 있어 확정신고로 종합과세를 고를 수 있음(제121조제5항) — 두 금액은 '인적용역_종합과세_선택'"
            result["인적용역_종합과세_선택"] = _election(p, w_rows, sep_rows, block, rep, limits.value["financial"])
        how = []
        if sep_rows:
            how.append("원천징수 소득: 원천징수의무자가 지급할 때 원천징수해 다음 달 10일까지 납부(제156조제1항) — 비거주자 본인의 확정신고 없음")
        if w_rows:
            how.append("근로·연금소득: 거주자 규정 준용으로 신고·납부(제126조제5항)")
        if services:
            how.append("인적용역 종합과세를 고르면 다음 해 5월 1일~31일 확정신고(제121조제5항 → 제70조)")
        if classified:
            how.append("분류과세 소득: 따로 신고·납부")
        result["신고·납부"] = "; ".join(how)
        judged = "분리과세(제121조③)" if (sep_rows or w_rows) else "분류과세만(제121조②)"
    if classified_note:
        conclusion += ". " + classified_note
    if unused:
        rep.checks.append("비과세·분리과세로 끝난 행에 넣은 withheld_tax·income_amount는 계산에 쓰지 않았습니다: " + ", ".join(dict.fromkeys(unused)))
    if alts:
        result["다른_읽기"] = alts
    if self_extra_claim:
        rep.checks.append(f"{self_extra_claim}공제(제51조제1항제{'3' if self_extra_claim == '부녀자' else '6'}호)는 본인에게 주는 공제지만 배우자·부양가족·기본공제대상 직계비속 요건이 있어, "
                          "제122조제1항의 '본인 외의 자에 대한 공제'에서 빠지는지 원문·해석으로 확인되지 않음 — 기본 계산에는 넣지 않고 넣은 금액은 '다른_읽기'. "
                          "(옛 소수공제자추가공제는 비거주자에게 적용된다는 해석이 있음: 법인46013-3184, 1997.12.9.)")
    if any(r.kind == "근로" for r in rows):
        rep.handoffs.append({"소득": "근로소득", "도구": "foreign_worker_flat_tax", "인자": {"year": year, "first_work_date": "(국내 최초 근로일)", "taxable_pay": sum(r.amount for r in rows if r.kind == "근로")},
                             "안내": "외국인 근로자는 조세특례제한법 제18조의2 단일세율 과세특례를 고를 수 있음 — 누진세액과 비교"})
    if any(r.kind == "연금" for r in rows):
        rep.checks.append("연금소득은 연금소득금액(연금소득공제 뒤)을 넣고, 분리과세연금소득(제14조제3항제9호)은 pension_income으로 가려 빼고 넣으세요.")
    rep.checks.append("국내사업장 해당 여부(제120조): ① 사업의 전부·일부를 수행하는 고정된 장소, ② 지점·사무소·영업소, 상점 등 판매장소, 작업장·공장·창고, 6개월 넘는 건설·조립·설치 현장, "
                      "고용인을 통해 12개월 중 6개월 넘게(또는 2년 이상 반복) 용역을 제공하는 장소, 광산·채석장 등, ③ 계약 체결 권한을 반복 행사하거나 계약 체결에 중요한 역할을 반복하는 종속대리인, "
                      "④ 예비적·보조적 활동만 하는 장소는 제외(⑤ 특수관계인과의 보완적 활동이면 포함). 조세조약의 고정사업장 조항도 함께 확인.")
    if residence_country is None:
        rep.checks.append("조세조약(거주지국): 제한세율·고정사업장 정의·인적용역·근로소득 면제 조항이 국내 세율보다 우선할 수 있음 — residence_country를 넣고 korean-tax-mcp 조약 도구로 확인")
    result = {"결론": conclusion, "갈래": {"판정": judged, "근거": basis}, **result}
    report: dict[str, Any] = {
        "결과": result,
        "근거": NR.BASIS,
        "판단": rep.judgements,
        "필요한 입력": list(dict.fromkeys(rep.needed)),
        "확인할 것": list(dict.fromkeys(rep.checks)),
        "가정": list(dict.fromkeys(["비거주자라고 보고 계산했습니다(거주자 판정은 소득세법 제1조의2·시행령 제2조 — 입력)."] + rep.assumptions)),
        "범위 밖": NR.SCOPE_OUT,
        "넘김": rep.handoffs,
        "요건_확인": [{"서버": "korean-tax-mcp", "도구": "law_article", "law_name": "소득세법", "article": a, "안내": t} for a, t in
                    (("120", "국내사업장"), ("121", "과세방법"), ("122", "종합과세 계산"), ("126", "분리과세·근로·연금"), ("156", "원천징수 세율"))],
    }
    return report


def _income(row: NR.Row) -> int:
    return row.amount if row.income_amount is None else row.income_amount


def _short(block: dict) -> dict:
    out = {k: block[k] for k in ("과세표준", "산출세액", "결정세액")}
    for k in ("납부할 세액", "환급받을 세액"):
        if k in block:
            out[k] = block[k]
    return out


def _election(p: NR.Person, base_rows: list[NR.Row], sep: list[NR.Row], block: dict | None, rep: NR.Report, fin_limit: int) -> dict:
    """제121조⑤ — 제3항·제4항으로 원천징수되는 인적용역소득이 있는 비거주자가 확정신고로 종합과세를 고르는 경우와 원천징수로 끝내는 경우.
    base_rows는 이미 종합(또는 제126조⑤)으로 계산하는 행, sep은 제156조제1항으로 원천징수되는 행."""
    fin = sum(r.amount for r in base_rows + sep if r.kind in ("이자", "배당"))
    stay = sum(r.withheld_tax or 0 for r in sep) + (block["결정세액"] if block else 0)
    out: dict[str, Any] = {"원천징수로 끝내는 경우": {"원천징수세액 합계" + (" + 지금 계산의 결정세액" if block else ""): stay}}
    if any(r.withheld_tax is None for r in sep):
        rep.needed.append("인적용역 종합과세 선택을 비교하려면 원천징수 행마다 withheld_tax가 필요합니다: " + ", ".join(NR.label(r) for r in sep if r.withheld_tax is None))
    if fin > fin_limit:
        out["종합과세를 고르는 경우"] = f"이자·배당 합계 {fin:,}원이 {fin_limit:,}원을 넘어 금융소득 종합과세가 겹치므로 계산하지 않음 — financial_income_aggregate"
        return out
    elect = NR.compute(p, base_rows + sep, rep, title="인적용역 종합과세 선택(제121조⑤)", notes=False)
    out["종합과세를 고르는 경우"] = _short(elect)
    out["차이(종합과세 − 원천징수로 끝냄)"] = elect["결정세액"] - stay
    out["안내"] = ("어느 쪽을 고를지는 납세자의 선택(제121조제5항 '할 수 있다') — 도구는 정하지 않음. 종합과세를 고르면 원천징수세액은 기납부세액으로 공제. "
                 "비과세·분리과세 주택임대소득과 제14조제3항 분리 소득은 두 경우 모두 같게 둠")
    if any(r.kind in ("이자", "배당") for r in sep):
        rep.checks.append("인적용역 종합과세 선택(제121조제5항)에서 제156조제1항으로 원천징수된 이자·배당은 제14조제3항제6호('제127조에 따라 원천징수된 소득')가 그대로 맞지 않아 전액 합산했습니다 — 원문·해석으로 확인되지 않음")
    return out


TOOLS = (
    Tool(fn=nonresident_income_tax_return, group="international",
         ko="비거주자 소득세 과세방법·종합과세 신고 — 제121조 갈래 판정(대부분 원천징수로 끝남), 국내사업장·부동산소득이 있을 때만 종합과세 세액(본인 공제만, 특별·표준세액공제 없음), 근로·연금 거주자 준용(제126조⑤), 인적용역 종합과세 선택 두 금액",
         en="Nonresident income tax — taxation method under ITA Art. 121 (mostly final withholding), global income tax only with a domestic place of business or real-estate income (own personal deduction only, no special or standard credits), wages and pensions under Art. 126(5), personal-services election",
         sample={"year": 2025, "has_pe": False, "incomes": [{"kind": "사용료", "amount": 50_000_000, "withheld_tax": 10_000_000}]},
         options=_READ_ONLY),
)
