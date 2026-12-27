"""비거주자 원천징수와 국외 상속·증여 과세를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from typing import Annotated, Literal

from pydantic import Field

from ..engine import calc_income as I, verified2027 as _V27
from ..engine.rounding import num_text as _num_text

from ._common import CALC, WON, _ok, _range_err
from ._year_rules import _open_2027


_NONRES_2027 = [
    _V27.same("소득세법", "제119조(비거주자의 국내원천소득)·제126조·제156조제1항(원천징수 세율)·제156조의2·제156조의8"),
    _V27.same("법인세법", "제93조·제98조제1항제1호~제6호·제98조의4·제98조의7"),
    "법인세법 제98조제1항제7호·제8호, 제92조제2항제1호 — 2027.1.1. 시행본에서 가상자산 원천징수 규정이 들어오며 목이 나뉨(법률 제17652호). 다만 소득 구분 조문인 제93조제10호카목은 종전 문언 그대로이고, 법률 제22148호 부칙 제9조가 2027.1.1.~2028.12.31.에는 다목의 '가목 및 나목'을 '가목'으로 보게 함. "
    "유가증권양도소득 10%·양도차익 20%와 그 밖의 기타소득 20%의 율·산식은 같음(대조일 " + _V27.VERIFIED_ON_TEXT + "). 가상자산소득은 계산하지 않음",
    "소득세법 시행령 제179조제11항·법인세법 시행령 제132조제8항(상장주식 25%), 지방세법 제103조의18·제103조의52(특별징수 10%) — "
    "2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + ")",
]


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=_NONRES_2027)
    def nonresident_withholding(income_kind: Annotated[Literal["이자", "배당", "사용료", "인적용역", "기타"],
                                                       Field(description="소득 종류(비거주자·외국법인 국내원천) — 이자·배당·사용료·인적용역·기타")],
                                amount: WON,
                                recipient_type: Annotated[Literal["개인", "법인"], Field(description="수취인 구분 — 개인(비거주자) / 법인(외국법인)")],
                                residence_country: Annotated[str, Field(description="거주지국(ISO 2자 코드 또는 국명)")],
                                treaty_rate: Annotated[float | None, Field(description="조세조약 제한세율(소수, 예: 0.15 = 15%) — korean-tax-mcp treaty_withholding_rates로 확인한 값. 생략 시 국내세율로 계산하고 쟁점에 제한세율 확인 안내")] = None,
                                bond_interest: Annotated[bool, Field(description="채권 이자 여부 — 이자 소득에서만 의미, 특례 적용 필요 시 별도 확인")] = False,
                                related_party: Annotated[bool, Field(description="수취인이 국외지배주주일 가능성 — 이자 소득에서 과소자본 쟁점 표시 시 사용")] = False,
                                treaty_includes_local_tax: Annotated[bool | None, Field(description="조세조약의 대상조세 조문에 한국 지방소득세(주민세)가 포함되는지(조문 번호는 조약마다 다름 — 한미 조약은 제1조). 생략 시 내장 표(일본·중국·독일·영국·프랑스·싱가포르·네덜란드·캐나다·호주·베트남 포함, 미국 미포함), 표에 없으면 미포함으로 계산하고 확인 표시")] = None,
                                service_location: Annotated[Literal["국내", "국외"] | None, Field(description="인적용역 제공 장소 — 인적용역 소득에서만 의미, '국내'면 20%, '국외'면 국내원천소득 아님(0%), None이면 현행(20%+쟁점)")] = None,
                                year: Annotated[int | None, Field(description="지급 연도(2016~2027) — 세율은 같고 근거 조문의 호만 달라짐: 2018년까지 이자·배당·사용료·기타는 제1항제3호, 인적용역은 제2호. 생략하면 현행 호")] = None,
                                net_of_tax: Annotated[bool, Field(description="순액(세금부담) 약정 — true면 amount를 '국내 세법에 의한 제세를 공제한 금액'으로 약정한 순액으로 보고 과세표준 = 약정액 ÷ (1 − 원천징수세율)로 역산(법인세법 기본통칙 98-0…2)")] = False,
                                payer_bears_local_tax: Annotated[bool, Field(description="순액 약정에서 지급자가 지방소득세까지 부담 — true면 세율에 지방소득세분(국세분의 10%)을 더해 역산(유추 — 국이22601-403 요지에서 추론). true면 net_of_tax도 true로 봄")] = False,
                                treaty_covered_taxes_article: Annotated[str | None, Field(description="근거 문구에 쓸 조약 대상조세 조문 번호(예: '제2조') — 조문 MCP tax_treaty로 확인한 값. 생략하면 확인된 나라(미국 제1조)만 번호를 쓰고 그 밖은 번호 없이 표기")] = None) -> dict:
        """Nonresident withholding on Korean-source income and net-of-tax gross-up; royalty eligibility: royalty_withholding_guide (비거주자 원천징수).
    언제: 비거주자·외국법인의 국내원천 이자·배당·사용료·인적용역·기타소득의 원천징수와 세후 약정액 역산이 필요할 때.
    입력: 2016~2027년. 소득 구분과 조약 제한세율을 확인한다. 세후 순액(net_of_tax)은 지급자의 지방세 부담(payer_bears_local_tax), 조약 대상조세 조항(treaty_covered_taxes_article)과 지방세 포함 여부를 구분한다."""
        _e = _range_err(("year", year), max_year=2027)
        if _e: return _e
        if treaty_rate is not None and not (0 <= treaty_rate <= 1):
            hint = f" — {_num_text(treaty_rate, 6)}%라면 {_num_text(treaty_rate / 100, 6)}" if 1 < treaty_rate <= 100 else ""
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"treaty_rate={_num_text(treaty_rate, 6)} — 조세조약 제한세율은 0~1 소수로 넣으세요(예: 15%면 0.15){hint}. "
                             "퍼센트 숫자를 소수로 바꾸거나 국내세율로 대신 계산하지 않음"]}
        r = I.nonresident_withholding(income_kind, amount, recipient_type, residence_country, treaty_rate, bond_interest, related_party,
                                      treaty_includes_local_tax, service_location, year, net_of_tax, payer_bears_local_tax,
                                      treaty_covered_taxes_article)
        top = ("쟁점", "판단", "한계")      # 결과 밖 최상위로 내보내는 키
        extra = {k: r[k] for k in top[1:] if r.get(k)}
        return _ok({k: v for k, v in r.items() if k not in top}, r["근거"], 쟁점=r["쟁점"], **extra)

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=_NONRES_2027)
    def nonresident_capital_gains_withholding(
            seller_type: Annotated[Literal["개인", "법인"], Field(description="양도자 — 개인(비거주자) / 법인(외국법인)")],
            asset_kind: Annotated[Literal["부동산등", "주식", "기타유가증권"], Field(description="양도 자산 — 부동산등(국내 토지·건물·부동산 권리·비상장 부동산주식등: 소득세법 제119조제9호·법인세법 제93조제7호), 주식(상장 부동산주식등 포함: 제119조제11호·제93조제9호), 기타유가증권(채권 등)")],
            year: Annotated[int, Field(description="지급 연도(2016~2027) — 2018년까지는 원천징수 근거가 제1항제4호·제5호, 2019년부터 제5호·제7호", ge=2016, le=2027)],
            gross_price: Annotated[int, Field(ge=0, description="지급금액(양도가액, 원)")],
            acquisition_cost: Annotated[int | None, Field(ge=0, description="확인되는 취득가액(원) — 확인되면 지급금액 10%와 양도차익 20% 중 적은 금액. 확인되지 않으면 비움")] = None,
            transfer_expenses: Annotated[int, Field(ge=0, description="확인되는 양도비용(원) — acquisition_cost와 함께")] = 0,
            normal_price: Annotated[int | None, Field(ge=0, description="국내사업장 없는 양도자의 특수관계인 간 저가 유가증권 거래일 때 정상가격(원) — 지급금액 대신 씀(소득세법 제126조제6항·법인세법 제92조제2항제2호)")] = None,
            payer_is_individual: Annotated[bool, Field(description="부동산등 양수자(지급자)가 개인(거주자·비거주자)이면 true — 원천징수의무 없음")] = False,
            attributable_to_pe: Annotated[bool, Field(description="양도소득이 양도자의 국내사업장에 실질적으로 관련·귀속되면 true — 원천징수 대상 아님")] = False,
            has_domestic_pe: Annotated[bool, Field(description="양도자에게 국내사업장이 있음 — 외국법인 상장주식 25% 미만 제외 판단과 정상가격 요건에 씀")] = False,
            listed_via_exchange: Annotated[bool, Field(description="상장주식을 증권시장을 통해 양도(자본시장법 제78조 중개 포함)")] = False,
            max_ownership_ratio: Annotated[float | None, Field(ge=0, le=1, description="양도자와 특수관계인이 양도일이 속하는 연도와 직전 5년 중 소유한 최대 지분율(소수, 0.25 = 25%) — 계속 25% 미만이면 국내원천소득 아님")] = None,
            treaty_exempt: Annotated[bool, Field(description="조세조약상 양도소득 비과세·면제를 받고 비과세·면제신청서를 낸 경우 true(입력값 — 조약 요건은 조문 MCP tax_treaty·treaty_withholding_rates로 확인)")] = False,
            residence_country: Annotated[str | None, Field(description="거주지국(ISO 2자 코드 또는 국명) — treaty_exempt와 함께 기록용")] = None) -> dict:
        """Nonresident/foreign corporation capital gains withholding on Korean real estate and securities (비거주자·외국법인 양도소득 원천징수).
    언제: 비거주자·외국법인의 국내 부동산·주식 양도대금에 대한 원천징수세액을 구할 때.
    입력: 2016~2027년. 지급자 유형, 국내사업장 귀속, 조약 면제 및 상장주식 지분 요건을 확인하고 취득가액·양도비용 확인 여부를 구분한다."""
        from ..engine import calc_nonresident_transfer as NRT
        r = NRT.capital_gains_withholding(seller_type, asset_kind, year, gross_price, acquisition_cost, transfer_expenses, normal_price,
                                          payer_is_individual, attributable_to_pe, has_domestic_pe, listed_via_exchange, max_ownership_ratio,
                                          treaty_exempt, residence_country)
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 신고안내=r["신고안내"], 한계=r["한계"])

    @mcp.tool(annotations=CALC)
    @_guard
    def nonresident_inheritance_gift(
            kind: Annotated[Literal["상속", "증여"], Field(description="상속(비거주자 피상속인) / 증여(비거주자 수증자)")],
            event_date: Annotated[str, Field(description="상속개시일 또는 증여일(YYYY-MM-DD, 2016~2027)")],
            value: Annotated[int, Field(ge=0, description="상속: 국내에 있는 상속재산가액(원) / 증여: 과세대상 증여재산가액(원, 2017년부터 국내 재산만)")],
            deemed_estate: Annotated[int, Field(ge=0, description="상속: 국내 간주상속재산(원)")] = 0,
            nontaxable: WON = 0,
            excluded: WON = 0,
            public_charges: Annotated[int, Field(ge=0, description="상속: 해당 상속재산에 관한 공과금(원, 상증법 제14조제2항제1호)")] = 0,
            debts: Annotated[int, Field(ge=0, description="상속: 해당 상속재산을 목적으로 하는 유치권·질권·전세권·임차권·양도담보권·저당권 등으로 담보된 채무와 국내사업장 장부로 확인되는 사업상 공과금·채무(원, 제14조제2항제2호·제3호)")] = 0,
            prior_gifts_heirs: Annotated[int, Field(ge=0, description="상속: 10년 내 상속인에게 증여한 국내 재산(원, 제13조제2항)")] = 0,
            prior_gifts_others: Annotated[int, Field(ge=0, description="상속: 5년 내 상속인 아닌 자에게 증여한 국내 재산(원)")] = 0,
            prior_gift_deductions: WON = 0,
            bequest_to_non_heirs: WON = 0,
            renounced_to_next: WON = 0,
            foreign_address: Annotated[bool, Field(description="상속: 피상속인이나 상속인이 외국에 주소를 둠 → 신고기한 9개월(제67조제4항), false면 6개월")] = True,
            relation: Annotated[Literal["배우자", "직계존속", "직계비속", "기타친족", "기타"], Field(description="증여: 수증자 기준 증여자 관계(비거주자는 증여재산공제가 없어 기록·할증 판단용)")] = "기타",
            recipient_minor: Annotated[bool, Field(description="증여: 수증자가 미성년자(세대생략 40% 판단)")] = False,
            prior_gifts_same_donor: Annotated[int, Field(ge=0, description="증여: 10년 내 같은 증여자 증여재산(합산, 원)")] = 0,
            assumed_debt: Annotated[int, Field(ge=0, description="증여: 부담부증여 인수채무(원)")] = 0,
            generation_skip: Annotated[bool, Field(description="증여: 자녀 아닌 직계비속 수증(세대생략 할증)")] = False,
            generation_skip_surcharge: Annotated[int, Field(ge=0, description="상속: 세대생략 할증세액(원, 입력값)")] = 0,
            prior_gift_tax_paid: Annotated[int, Field(ge=0, description="증여: 합산한 사전증여의 증여세 산출세액(원, 제58조) / 상속: 증여세액공제(원)")] = 0,
            prior_tax_base_same_donor: Annotated[int | None, Field(ge=0, description="증여: 가산한 사전증여의 과세표준(원)")] = None,
            appraisal_fee: WON = 0,
            other_credits: WON = 0,
            filed: Annotated[bool, Field(description="법정신고기한 안 신고(신고세액공제)")] = True) -> dict:
        """Nonresident inheritance and gift tax (비거주자 상속세·증여세).
    언제: 비거주자 피상속인 또는 비거주자 수증자의 국내재산 상속세·증여세와 신고기한을 구할 때.
    입력: 상속개시일·증여일(2016~2027)과 국내 과세재산을 입력한다. 2016년 증여는 거주자가 준 일부 국외재산도 포함한다. 상속은 외국 주소 여부에 따라 신고기한 6·9개월, 증여는 3개월이다."""
        from ..engine import calc_nonresident_transfer as NRT
        _e = _range_err(("event_date", event_date), max_year=2027)   # 2027: 법률 제22150호 대조(engine/calc_nonresident_transfer.py)
        if _e: return _e
        if kind == "상속":
            증여전용 = [n for n, v in (("relation", relation != "기타"), ("recipient_minor", recipient_minor), ("prior_gifts_same_donor", prior_gifts_same_donor),
                                      ("assumed_debt", assumed_debt), ("generation_skip", generation_skip), ("prior_tax_base_same_donor", prior_tax_base_same_donor is not None)) if v]
            if 증여전용:
                return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"상속에서 쓰지 않는 증여 입력: {', '.join(증여전용)}"]}
            return NRT.inheritance_gift("상속", event_date, value, deemed_estate=deemed_estate, nontaxable=nontaxable, excluded=excluded,
                                        public_charges=public_charges, debts=debts, prior_gifts_heirs=prior_gifts_heirs, prior_gifts_others=prior_gifts_others,
                                        prior_gift_deductions=prior_gift_deductions, bequest_to_non_heirs=bequest_to_non_heirs, renounced_to_next=renounced_to_next,
                                        appraisal_fee=appraisal_fee, generation_skip_surcharge=generation_skip_surcharge, gift_tax_credit=prior_gift_tax_paid,
                                        other_credits=other_credits, filed=filed, foreign_address=foreign_address)
        상속전용 = [n for n, v in (("deemed_estate", deemed_estate), ("public_charges", public_charges), ("debts", debts), ("prior_gifts_heirs", prior_gifts_heirs),
                                  ("prior_gifts_others", prior_gifts_others), ("prior_gift_deductions", prior_gift_deductions), ("bequest_to_non_heirs", bequest_to_non_heirs),
                                  ("renounced_to_next", renounced_to_next), ("generation_skip_surcharge", generation_skip_surcharge), ("foreign_address", not foreign_address)) if v]
        if 상속전용:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"증여에서 쓰지 않는 상속 입력: {', '.join(상속전용)}"]}
        return NRT.inheritance_gift("증여", event_date, value, relation=relation, recipient_minor=recipient_minor, prior_gifts_same_donor=prior_gifts_same_donor,
                                    nontaxable=nontaxable, excluded=excluded, assumed_debt=assumed_debt, appraisal_fee=appraisal_fee, generation_skip=generation_skip,
                                    prior_gift_tax_paid=prior_gift_tax_paid, prior_tax_base_same_donor=prior_tax_base_same_donor, other_credits=other_credits,
                                    filed=filed, prior_deduction_same_donor=0 if prior_gifts_same_donor else None)

    @mcp.tool(annotations=CALC)
    @_guard
    def foreign_gift_tax(
            gift_date: Annotated[str, Field(description="증여일(YYYY-MM-DD, 2014~2027)")],
            gift_value: Annotated[int, Field(ge=0, description="국외 증여재산가액(원) — 재산이 있는 나라의 증여 당시 시가를 원화로 환산한 값(구 국조령 제38조·신 제71조, 평가·환산은 호출자)")],
            relation: Annotated[Literal["배우자", "직계존속", "직계비속", "기타친족", "기타"], Field(description="수증자 기준 증여자 관계(증여재산공제 갈래·세대생략 할증)")] = "기타",
            exempt: Annotated[bool, Field(description="증여일 당시 납부의무 면제 요건을 충족한다는 판정. 구 국조법 제21조제1항·신 제35조제3항")] = False,
            recipient_minor: Annotated[bool, Field(description="수증자가 미성년자(세대생략 40% 판단)")] = False,
            generation_skip: Annotated[bool, Field(description="자녀 아닌 직계비속 수증(세대생략 할증, 상증법 제57조 준용)")] = False,
            prior_gifts_same_donor: Annotated[int, Field(ge=0, description="10년 내 같은 증여자 증여재산(합산, 원, 상증법 제47조 준용)")] = 0,
            prior_gift_tax_paid: Annotated[int, Field(ge=0, description="합산한 사전증여의 증여세 산출세액(원, 상증법 제58조 준용)")] = 0,
            prior_tax_base_same_donor: Annotated[int | None, Field(ge=0, description="가산한 사전증여의 과세표준(원)")] = None,
            prior_deduction_same_donor: Annotated[int | None, Field(ge=0, description="사전증여에서 이미 받은 증여재산공제(원, 공제 적용 갈래에서만)")] = None,
            assumed_debt: Annotated[int, Field(ge=0, description="부담부증여 인수채무(원)")] = 0,
            appraisal_fee: WON = 0,
            foreign_tax_paid: Annotated[int, Field(ge=0, description="외국 법령에 따라 실제 낸 증여세(원화, 가산세 제외, 부가세액 포함 — 국조령 제72조제1항)")] = 0,
            foreign_tax_base: Annotated[int | None, Field(ge=0, description="외국 법령에 따른 증여세 과세표준(원화, 증여일 기준환율·재정환율 — 국조령 제72조제3항). foreign_tax_paid를 넣으면 필수")] = None,
            filed: Annotated[bool, Field(description="법정신고기한 안 신고(신고세액공제)")] = True,
            related_party: Annotated[bool | None, Field(description="증여자의 특수관계인 여부. 2015년부터 비특수관계·외국 증여세 부과 시 면제. 생략하면 exempt 판정을 따름")] = None,
            foreign_tax_assessed: Annotated[bool | None, Field(description="외국에서 증여세 부과(세액 면제를 포함). 2014년에는 특수관계와 관계없이 면제")] = None,
            domestic_gift_tax: Annotated[bool, Field(description="2014년은 해당 재산에 상증법상 증여세 부과, 2015~2016년은 제21조제1항 본문의 상증법상 제외 재산에 해당하는지")] = False) -> dict:
        """Gift tax on a resident's gift of foreign property to a nonresident (국외 증여 증여세, 국조법 제35조).
    언제: 거주자가 비거주자에게 국외 재산을 증여해 증여자가 내는 증여세와 외국납부세액공제를 구할 때.
    입력: 증여일(2014~2027)·원화 환산 시가·관계와 외국 납부세액·외국 과세표준을 넣는다. 증여재산공제 준용이 문언으로 갈리지 않아 공제 적용·미적용 두 결과를 함께 준다. 구법의 상증법상 제외 재산과 외국 증여세 부과 여부는 선택 입력으로 받는다."""
        from ..engine import calc_foreign_gift as FG
        r = FG.foreign_gift_tax(gift_date, gift_value, relation=relation, exempt=exempt, recipient_minor=recipient_minor, generation_skip=generation_skip,
                                prior_gifts_same_donor=prior_gifts_same_donor, prior_gift_tax_paid=prior_gift_tax_paid,
                                prior_tax_base_same_donor=prior_tax_base_same_donor, prior_deduction_same_donor=prior_deduction_same_donor,
                                assumed_debt=assumed_debt, appraisal_fee=appraisal_fee, foreign_tax_paid=foreign_tax_paid,
                                foreign_tax_base=foreign_tax_base, filed=filed, related_party=related_party,
                                foreign_tax_assessed=foreign_tax_assessed, domestic_gift_tax=domestic_gift_tax)
        if "error" in r:
            return r
        return _ok(r.pop("결과"), r.pop("근거"), **r)
