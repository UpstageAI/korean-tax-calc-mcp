"""범칙 통고처분과 명의신탁·양도 부당행위 과세를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from typing import Annotated, Literal

from pydantic import Field

from ..engine import errors
from ..engine import calc_batch0300 as B, calc_nominee as NOM, calc_tax_crime_fine as TCF

from ._common import CALC, _neg_err, _ok


def register(mcp, _guard, assessment_limitation):
    @mcp.tool(annotations=CALC)
    @_guard
    def tax_crime_settlement_amount(offenses: Annotated[list[dict], Field(description="범칙행위 목록 [{offense, count, base, ...}]. offense: 제3조제1항본문·제3조제1항단서·제4조제1항·제4조제2항·제4조의2·제5조·제6조·제7조제1항·제2항·제7조제3항·제8조·제9조제1항·제9조제2항·제10조제1항·제10조제2항·제10조제3항·제10조제4항·제11조제1항·제11조제2항·제12조제1호~제3호·제12조제4호·제13조제1항·제13조제2항·제14조·제15조제1항·제16조제1항 (처벌법 조·항·호). count: 1·2·3(행위일 이전 최근 3년간 같은 범칙행위로 통고처분·유죄 확정받은 횟수 + 1). base: 그 범칙행위의 기준 금액(포탈세액등·체납액·공급가액·총급여·신고의무 위반금액 등). 선택: property_value(제7조 재산가액), vat_rate(기본 0.1), professional(제10조제4항 세무 대리 전문가), liquor(제6조 {kind: 탁주|위스키·브랜디|그 밖, liters, act: 가|나|다, liquor_tax}), habitual(제3조 상습), voluntary(제3조 수정신고·기한후신고 {type, due_date, filed_on, before_investigation, additional_tax_paid}), aiding_reduction(방조 감경률 0~1, 재량), impaired(심신미약·청각 및 언어 장애)")],
                                    notice_date: Annotated[str, Field(description="통고처분일 YYYY-MM-DD — 기본으로 이 날짜의 별표를 씀")],
                                    act_date: Annotated[str | None, Field(description="범칙행위일 YYYY-MM-DD — 처벌법 벌금 상한과, 표가 달라지는지 경고에 씀")] = None,
                                    table_basis: Annotated[Literal["통고일", "행위일"], Field(description="어느 날짜의 별표를 쓸지 — 개정 부칙에 적용례가 없어 해석 사항. 기본 통고일")] = "통고일") -> dict:
        """Tax crime settlement: notice of disposition fine equivalent amount (통고처분 벌금상당액).
    통고처분 벌금상당액 — 조세범칙행위에 대해 지방국세청장·세무서장이 통고하는 벌금상당액을 시행령 별표 부과기준(1차·2차·3차 이상, 가중·감경, 경합, 10원 미만 절사, 처벌법 벌금 상한)으로 계산. 언제: 조세범칙조사 뒤 통고처분 금액을 미리 계산하거나 검토할 때.
    입력: 범칙행위 목록 → offenses, 통고처분일 → notice_date, 행위일 → act_date, 표 기준일 → table_basis.
    계산 순서(별표 1호 사목): 위반 횟수 → 상습 50% 가중(제3조만) → 수정신고·기한 후 신고 감경 50·20·10%(제3조만, 조사 착수 전·추가세액 납부) → 방조 감경(재량, 입력) → 심신미약 등 50% 감경 → 경합(제7~9·11·15·16조 그룹은 가장 무거운 것 + 1/2, 합산액 한도 / 나머지는 합산 / 섞이면 각각 산정 후 합산). 10원 미만 절사, 처벌법 벌금 상한을 넘으면 상한.
    결과: 범칙행위별 개별기준·단계·벌금상당액, 경합, 합계, 적용 별표(2014.6.30.·2019.2.12.·2026.2.27. 개정본), 경고, 납부·고발 안내.
    범위 밖: 범칙행위·단서·상습·방조 해당 여부(조문 MCP tax_crime_guide), 통고·고발·무혐의 처분 선택과 위원회 심의."""
        r = TCF.settlement(offenses, notice_date, act_date, table_basis)
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 판단=r["판단"], 경고=r["경고"], 주의=r["주의"])

    @mcp.tool(annotations=CALC)
    @_guard
    def nominee_gift_tax(asset_value: Annotated[int, Field(ge=0, description="명의신탁재산의 가액(원) — 타인명의는 증여의제일, 명의개서해태는 소유권취득일 기준 평가액")],
                         trust_type: Annotated[Literal["타인명의", "명의개서해태"], Field(description="타인명의(명의자 명의로 등기등·명의개서) | 명의개서해태(취득 후 실제소유자 명의로 개서하지 않음)")] = "타인명의",
                         deemed_gift_date: Annotated[str | None, Field(description="증여의제일 YYYY-MM-DD — 타인명의는 명의자 명의로 등기등·명의개서한 날(주주명부·사원명부가 없는 법인이면 과세표준신고서에 적힌 소유권이전일, 없으면 주식등변동상황명세서에 적힌 거래일). 명의개서해태는 acquisition_date로 자동 계산")] = None,
                         acquisition_date: Annotated[str | None, Field(description="실제소유자의 소유권취득일 YYYY-MM-DD — 명의개서해태에 필요(증여의제일 = 다음 해 말일의 다음 날, 2018.12.31. 이전 취득분은 종전 규정)")] = None,
                         appraisal_fee: Annotated[int, Field(ge=0, description="감정평가업자 평가수수료(원) — 시행령 한도 적용")] = 0,
                         share_appraisal_fee: Annotated[int, Field(ge=0, description="비상장주식 신용평가전문기관 평가수수료(원)")] = 0,
                         share_appraisal_count: Annotated[int, Field(ge=1, description="비상장주식 평가기관 수")] = 1,
                         filed: Annotated[bool, Field(description="법정신고기한 내 신고 여부 — 신고세액공제, 부과제척기간 10년·15년")] = True,
                         nominee_kind: Annotated[Literal["개인", "영리법인", "비영리법인"], Field(description="명의자 구분 — 2018.12.31. 이전 의제분에서 영리법인이면 실제소유자가 납부")] = "개인",
                         prior_gifts_same_donor: Annotated[int, Field(ge=0, description="같은 증여자(실제소유자)로부터 10년 내 받은 다른 증여재산가액(원, 다른 명의신탁 의제분 포함) — 2019.1.1. 이후 의제분은 합산배제라 쓰지 않음, 종전 규정 의제분은 1천만원 이상이면 가산")] = 0,
                         prior_gift_tax_paid: Annotated[int, Field(ge=0, description="가산한 증여에 대한 증여세 산출세액(원) — 납부세액공제(제58조), 종전 규정 의제분에만")] = 0,
                         prior_gifts_deduction: Annotated[int, Field(ge=0, description="가산한 증여가 일반 증여일 때 그 증여에 적용된 증여재산공제(원) — 가산분이 명의신탁 의제분이면 0")] = 0,
                         no_shareholder_register: Annotated[bool, Field(description="주주명부·사원명부가 작성되지 않은 법인의 주식·출자지분이면 true — 증여일은 과세표준신고서에 적힌 소유권이전일(없으면 주식등변동상황명세서 거래일, 제45조의2제4항 후단·시행령 제34조의2). 명의개서해태와 함께 넣으면 계산하지 않음")] = False) -> dict:
        """Gift tax on deemed gift of nominee-held property: tax base, tax and taxpayer (명의신탁재산 증여의제).
    명의신탁재산 증여의제 증여세(상속세 및 증여세법 제45조의2) — 증여의제일의 시행본으로 과세표준(명의신탁재산의 금액 − 감정평가수수료, 증여재산공제 없음)·산출세액·신고세액공제·납부할세액, 납세의무자(2019.1.1. 이후 의제분 실제소유자, 명의자 물적납세의무), 신고기한과 부과제척기간 만료일. 언제: 차명주식·차명 등록재산이 증여의제로 과세될 때 세액과 누가 내는지, 언제까지 부과될 수 있는지 계산할 때.
    입력: 재산 가액 → asset_value, 유형 → trust_type, 증여의제일 → deemed_gift_date(타인명의), 소유권취득일 → acquisition_date(명의개서해태), 주주명부 없는 법인 → no_shareholder_register, 감정평가수수료 → appraisal_fee·share_appraisal_fee, 신고 여부 → filed, 명의자 구분 → nominee_kind.
    시점 구분(법률 제16102호 부칙 제3조·제6조): 2019.1.1. 이후 의제분은 실제소유자가 납세의무자(제4조의2제2항)이고 합산배제(제47조제1항). 2018.12.31. 이전 의제분과, 2018.12.31. 이전 취득 후 명의개서 해태로 2019.1.1. 이후 의제되는 분은 종전 규정(명의자 납세의무, 실제소유자 연대, 같은 증여자 10년 내 증여재산 1천만원 이상이면 가산하고 납부세액공제 — prior_gifts_same_donor·prior_gift_tax_paid).
    결과: 증여의제일·평가기준일·적용 규정·과세표준·산출세액·신고세액공제·납부할세액·납세의무자·연대·물적납세의무·법정신고기한·부과제척기간(assessment_limitation과 같은 계산). 2016~2027 의제분만.
    범위 밖: 증여의제 요건(대상 재산, 조세회피목적, 반복 과세 제한 — 조문 MCP nominee_trust_guide), 세대생략 할증(조심 2014서5656에 따라 계산하지 않음), 가산세. 부동산실명법 과징금은 계산하지 않음(부과기준 안내는 조문 MCP nominee_trust_guide)."""
        r = NOM.nominee_gift_tax(asset_value, trust_type, deemed_gift_date, acquisition_date, appraisal_fee, share_appraisal_fee,
                                 share_appraisal_count, filed, nominee_kind, prior_gifts_same_donor, prior_gift_tax_paid, prior_gifts_deduction,
                                 no_shareholder_register)
        if "error" in r:
            return r
        lim = assessment_limitation.__wrapped__(r["결과"]["법정신고기한(이월 전)"], case="일반" if filed else "무신고", inheritance_gift=True)
        if isinstance(lim, dict) and "결과" in lim:
            r["결과"]["부과제척기간"] = {k: lim["결과"][k] for k in lim["결과"] if k in ("제척기간(년)", "법정신고기한(적용)", "기산일", "만료일", "만료일(역법)")}
            r["근거"].append(["국세기본법", "제26조의2", "④", "상속세·증여세 부과제척기간(10년, 무신고 등 15년)"])
            _lim_notes = lim.get("주의") or []
            for _m in ([_lim_notes] if isinstance(_lim_notes, str) else _lim_notes):
                if "공휴일표" in _m and _m not in r["주의"]:
                    r["주의"].append(_m)       # 만료일이 공휴일표 밖의 해면 그 알림을 함께 싣는다
        else:
            r["주의"].append("부과제척기간을 계산하지 못함 — assessment_limitation으로 따로 확인: " + str((lim or {}).get("error") or (lim or {}).get("문제") or lim)[:200])
        return _ok(r["결과"], r["근거"], 판단=r["판단"], 주의=r["주의"])

    # ── 도구: 양도소득 부당행위계산 (소득세법 제101조, 영 제167조③④⑤⑥) ─────────────────
    # SPEC_batch0300_1110. 근거: 소득세법 제101조①②③, 시행령 제98조①·제167조③④⑤⑥.

    @mcp.tool(annotations=CALC)
    @_guard
    def capital_gains_unfair_transaction(
        mode: Annotated[Literal["저가고가", "증여후양도"], Field(description="'저가고가'(기본) | '증여후양도'")] = "저가고가",
        transaction: Annotated[str, Field(description="'양도' | '취득' — 저가고가 모드에서 사용")] = "양도",
        market_value: Annotated[int, Field(description="시가(원, 상증법 준용 평가액·양도일 전후 3개월)")] = 0,
        price: Annotated[int, Field(description="거래가액(원)")] = 0,
        related_party: Annotated[bool, Field(description="특수관계인 여부")] = False,
        counterparty_is_corporation: Annotated[bool, Field(description="상대방이 법인인지(기본 False)")] = False,
        corporate_tax_market_value_applies: Annotated[bool, Field(description="상대 법인 거래가 법인세법 시행령 제89조 가액이라 제52조 미적용인 경우(기본 False)")] = False,
        fraud: Annotated[bool, Field(description="사기·허위 등 부정 행위 여부(기본 False)")] = False,
        gift_date: Annotated[str | None, Field(description="증여일(YYYY-MM-DD) — 증여후양도 모드. 2023.1.1. 전 증여분은 증여 후 5년, 이후 증여분은 10년 이내 양도에 적용")] = None,
        transfer_date: Annotated[str | None, Field(description="양도일(YYYY-MM-DD) — 증여후양도 모드")] = None,
        donee_relation: Annotated[str | None, Field(description="'배우자' | '직계존비속' | '기타특수관계인' — 증여후양도 모드")] = None,
        donee_gift_tax: Annotated[int, Field(description="수증자가 낸 증여세(원, 증여후양도 모드)")] = 0,
        donee_capital_gains_tax: Annotated[int, Field(description="수증자가 낸 양도소득세(원, 증여후양도 모드)")] = 0,
        donor_direct_capital_gains_tax: Annotated[int, Field(description="증여자가 직접 양도했을 때 낼 양도소득세(원, 증여후양도 모드)")] = 0,
        income_belongs_to_donee: Annotated[bool, Field(description="소득이 수증자에게 실질적으로 귀속되는지(기본 False — 증여후양도 모드)")] = False,
    ) -> dict:
        """Capital gains wrongful calculation for related party transfers (양도소득 부당행위계산).
    양도소득 부당행위계산(소득세법 제101조(1항·2항·3항), 시행령 제98조(1항)·제167조(3항·4항·5항·6항)).

    언제: 특수관계인 간 자산 양도·취득이 시가와 현저히 차이가 나 부당행위계산 부인 대상인지,
    또는 증여 후 수증자가 양도할 때 증여자가 직접 양도한 것으로 볼지 계산한다.
    입력:
      mode — '저가고가'(기본) | '증여후양도'.
      [저가고가] transaction — '양도' | '취득'. market_value — 시가(원, 상증법 준용 평가액). price — 거래가액.
        related_party — 특수관계인 여부. counterparty_is_corporation, corporate_tax_market_value_applies,
        fraud — 법인 상대 거래 예외·영 제167조(6항) 관련.
      [증여후양도] gift_date, transfer_date — YYYY-MM-DD. donee_relation — '배우자' | '직계존비속' | '기타특수관계인'.
        donee_gift_tax, donee_capital_gains_tax, donor_direct_capital_gains_tax — 각 세액(원).
        income_belongs_to_donee — 수증자 귀속분이면 적용 제외.
    결과: [저가고가] 부당행위계산·차액·차액비율(정수 만분율)·기준_3억_충족·기준_5퍼센트_충족·조정후_양도가액|조정후_취득가액.
      [증여후양도] 증여자_직접양도_간주·수증자_세액합계·증여자_직접양도세액·적용제외_사유.
    """
        if transfer_date and str(transfer_date) < "2016-01-01":   # 2016년 전 양도는 계산하지 않음(증여일은 그 전이어도 됨 — 2014 증여·2017 양도 등)
            return errors.input_error(f"transfer_date={transfer_date} — 2016.1.1. 이후 양도분부터 지원(그 전 조문은 대조하지 않음)", kind=errors.OUT_OF_RANGE)
        _e = _neg_err(("market_value", market_value, "시가"), ("price", price, "거래가액"), ("donee_gift_tax", donee_gift_tax, "수증자가 낸 증여세"),
                      ("donee_capital_gains_tax", donee_capital_gains_tax, "수증자가 낸 양도소득세"),
                      ("donor_direct_capital_gains_tax", donor_direct_capital_gains_tax, "증여자가 직접 양도했을 때의 양도소득세"))
        if _e:
            return _e
        r = B.capital_gains_unfair_transaction(
            mode=mode, transaction=transaction, market_value=market_value, price=price,
            related_party=related_party, counterparty_is_corporation=counterparty_is_corporation,
            corporate_tax_market_value_applies=corporate_tax_market_value_applies, fraud=fraud,
            gift_date=gift_date, transfer_date=transfer_date, donee_relation=donee_relation,
            donee_gift_tax=donee_gift_tax, donee_capital_gains_tax=donee_capital_gains_tax,
            donor_direct_capital_gains_tax=donor_direct_capital_gains_tax,
            income_belongs_to_donee=income_belongs_to_donee,
        )
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 판단=r.get("판단", []), 주의=r.get("주의", []))
