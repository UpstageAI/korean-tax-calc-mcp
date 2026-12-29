"""충당금·결손금 이월 장부와 세무조정 명세를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from typing import Annotated, Any, Literal

from pydantic import Field

from ..engine import errors
from ..engine.rate_table import rate_applies
from ..engine import (
    calc_cit as C,
    calc_foreign as F,
    calc_multiyear as MY,
    calc_provision as PV,
    tp_era,
    verified2027 as _V27,
)

from ._common import CALC, _adj, _neg_err, _ok, _range_err
from ._year_rules import (
    YEAR_TO_2027,
    _TREASURY_2027,
    _cit_2027,
    _dates_2027,
    _open_2027,
    _same_text_2027,
)
from .transfer_pricing import _CIT52_2027, _TP_DECREE_2027, _TP_LAW_2027, _TP_LIMIT_2027


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("법인세법", "제33조~제35조·제40조")])
    def provision_reserve_ledger(grants: Annotated[list, Field(description="연도별 적립액 [{year(2016~2026), amount(원)}] — 포인트는 그해 고객에게 적립해 준 금액(액면), 판매보증은 그해 판매분에서 생길 보증 대상 금액. 가장 이른 적립 연도부터 넣는다")],
                                 valid_years: Annotated[int, Field(description="유효기간(년) — 적립한 해 뒤 몇 년까지 쓸 수 있는지. 2면 적립한 해와 그 뒤 2개 연도까지 사용, 2년 되는 해 말에 미사용분 소멸", ge=0, le=10)],
                                 usage_pattern: Annotated[list, Field(description="경과연수별 실제 사용률 목록(적립한 해부터) — 예: [0.3, 0.4, 0.1]이면 적립한 해 30%, 1년 뒤 40%, 2년 뒤 10% 사용, 나머지 20%는 소멸. 합계 1 이하, 길이는 valid_years+1 이하")],
                                 expected_usage_rate: Annotated[float | None, Field(description="회계가 충당부채를 설정할 때 본 사용률(0~1). 생략하면 실제 사용률 합계와 같다고 봄(환입 없음). 1.0이면 적립액 전부를 설정했다가 소멸 때 환입", ge=0, le=1)] = None,
                                 cost_ratio: Annotated[float, Field(description="적립액 1원을 쓸 때 회사가 부담하는 금액의 비율(0 초과 1 이하, 기본 1.0) — 원가 기준으로 설정하면 원가율", gt=0, le=1)] = 1.0,
                                 kind: Annotated[Literal["포인트", "판매보증", "기타"], Field(description="충당부채 종류(안내 문구용)")] = "포인트",
                                 year: Annotated[int | None, Field(description="세무조정 항목을 낼 사업연도(선택) — 주면 그 해의 설정·사용·환입을 세무조정 항목으로 돌려줌(income_adjustment_total에 그대로 넣을 수 있음). 합계는 여러 해 누계라 한 해 신고에는 이 값을 씀")] = None) -> dict:
        """Provision tax adjustment ledger for points, mileage and warranty provisions over multiple years (충당부채 세무조정).
    충당부채(포인트·마일리지, 판매보증) 세무조정 다기간 추적 — 연도별 적립, 사용, 유효기간 소멸에 따른 손금불산입·손금산입·유보 잔액(법인세법 제40조). 언제: 포인트·마일리지나 판매보증 충당부채를 여러 사업연도에 걸쳐 설정·사용·환입할 때 연도별 세무조정과 유보 잔액을 구할 때.
    입력: 연도별 적립액 → grants, 유효기간(년) → valid_years, 경과연수별 실제 사용률 → usage_pattern, 회계 설정 사용률 → expected_usage_rate, 부담률 → cost_ratio, 종류 → kind.
    계산(적립 연도별 묶음): 적립한 해에 충당부채 = 적립액 × 설정 사용률 × 부담률 → 손금불산입(유보). 실제 사용한 해에 충당부채와 상계한 금액 → 손금산입(△유보).
      설정 잔액을 넘는 사용분은 그해 비용(세무조정 없음). 적립 후 유효기간이 되는 해 말에 남은 충당부채를 환입 → 익금불산입(△유보), 미사용 적립액은 소멸.
    근거: 손금으로 인정하는 충당금은 법에 따로 정한 것뿐(제33조~제35조)이고 그 밖의 충당부채는 손금이 확정된 사업연도에 손금(제40조제1항). 2016~2026 같음.
    결과: 유보 기말 잔액·합계, 계산(연도별 적립액·설정·사용·환입·소멸·유보 기말·세무조정 순액), 판단·근거·해석·주의. 2027년 이후에 생길 사용·환입·소멸은 예정으로 따로 표시.
    범위 밖: 매출을 이연수익(계약부채)으로 잡는 방식(K-IFRS 제1115호 고객충성제도)의 세무조정, 회사 장부의 실제 전입·환입액과의 대사."""
        r = PV.provision_reserve_ledger(grants, valid_years, usage_pattern, expected_usage_rate, cost_ratio, kind)
        if "error" in r:
            return r
        extra: dict[str, Any] = {}
        if year is not None:
            row = next((x for x in r["계산"]["연도별"] if x.get("year") == year), None)
            if row is None:
                return errors.input_error(f"year={year} — 계산한 연도({r['계산']['연도별'][0]['year']}~{r['계산']['연도별'][-1]['year']}) 밖")
            이름 = {"포인트": "포인트 충당부채", "판매보증": "판매보증 충당부채"}.get(kind, "충당부채")
            근거 = "법인세법 제40조①"
            extra["세무조정"] = [a for a in (
                _adj(f"{이름} 설정", "손금불산입", row["충당부채_설정_손금불산입"], "유보", 근거),
                _adj(f"{이름} 사용", "손금산입", row["사용_손금산입"], "△유보", 근거),
                _adj(f"{이름} 환입", "익금불산입", row["환입_익금불산입"], "△유보", 근거)) if a["금액"]]
            extra["세무조정_사업연도"] = year
        return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 해석=r["해석"], **extra, 주의=r["주의"])

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[
        _CIT52_2027,
        "국제거래일 때 — " + _TP_LAW_2027.format("제4조·제7조·제8조·제13조"),
        "국제거래일 때 — " + _TP_DECREE_2027.format("제4조")], limit=_TP_LIMIT_2027)
    def unfair_transaction(market_price: Annotated[float, Field(description="시가(단가, 원)")], actual_price: Annotated[float, Field(description="실제 거래 단가(원)")],
                           quantity: Annotated[int, Field(description="수량")],
                           wholly_owned_capital_increase: Annotated[bool, Field(description="100% 자회사 액면 증자 단독 인수 — True이면 차액이 있어도 부당행위계산=False로 계산. 해당 여부의 판단 근거는 조문 MCP(korean-tax-mcp) search_tax_rulings(query='100% 단독 출자 유상증자 신주 인수 부당행위계산')")] = False,
                           foreign_related: Annotated[bool, Field(description="거래 상대가 국외특수관계인(해외 자회사·해외 모회사 등)인지 — True면 국제거래라 법인세법 제52조 대신 국조법 정상가격 조정(3억·5% 기준 없음). transaction_type이 예외 유형이면 법인세법 제52조")] = False,
                           transaction_type: Annotated[Literal["일반", "무상이전·채무면제", "무수익자산", "출연금대납", "자본거래"], Field(description="거래 유형(foreign_related=True일 때만 의미) — '일반'(재화·용역·임대차·금전대차 등) 외 네 가지는 국제거래라도 법인세법 제52조를 적용하는 예외(국조령 제4조): 자산 무상 이전·채무 면제 / 수익 없는 자산 매입·현물출자·비용 부담 / 출연금 대신 부담 / 자본거래(증자·감자·합병 등)")] = "일반",
                           year: Annotated[int | None, Field(description="거래가 속한 사업연도(2016~2027, 선택) — 국조법 조문 번호 표기용(2020년까지 구법 제3조·제4조). 생략하면 현행 조문")] = None) -> dict:
        """Wrongful calculation test for related party transactions vs market price (KRW 300M or 5%) (부당행위계산).
    부당행위계산 기준(시가와 실제 거래가 차이 3억 원 이상 또는 5% 이상). 언제: 특수관계인과의 거래 가격이 시가와 크게 차이 나 부당행위계산 부인 대상인지 확인할 때.
입력: 시가(단가, 원) → market_price, 실제 거래 단가(원) → actual_price, 수량 → quantity, 100% 자회사 액면 증자 단독 인수 여부 → wholly_owned_capital_increase(기본 False).
결과: 시가총액·차액·차액비율·부당행위계산 여부, 근거(법인세법 제52조, 시행령 제88조제3항). 부당행위계산 기준(시가와 실제 거래가 차액이 3억 원 이상 또는 5% 이상이면 부인 대상).
wholly_owned_capital_increase=True(시가가 액면 미만인 법인의 신주를 100% 단독 출자 법인이 전부 인수)면 차액이 있어도 부당행위계산=False로 계산 — 판단 근거는 조문 MCP(korean-tax-mcp) search_tax_rulings(query='100% 단독 출자 유상증자 신주 인수 부당행위계산').
국외특수관계인 거래(foreign_related=True): 국제거래에는 법인세법 제52조를 적용하지 않음(국조법 제4조제2항) → 결과의 적용_규정이 '국조법 정상가격 조정', 부당행위계산은 False, 차액 전부가 조정대상_차액(3억·5% 기준 없음). 입력한 시가를 정상가격으로 본 차액이며 정상가격 산출 자체는 하지 않음.
  예외 — transaction_type이 무상이전·채무면제, 무수익자산, 출연금대납, 자본거래면 국제거래라도 법인세법 제52조(국조령 제4조)로 종전처럼 판정."""
        _e = _range_err(("year", year), max_year=2027)   # 2027: 아래 대조 기록(_open_2027)
        if _e: return _e
        _e = _neg_err(("market_price", market_price, "시가(단가)"), ("actual_price", actual_price, "실제 거래 단가"), ("quantity", quantity, "수량"))
        if _e:
            return _e
        law = F.related_party_law(foreign_related, transaction_type, year)
        gap = abs(market_price - actual_price) * quantity; base = market_price * quantity
        if law["적용"] == "국조법":
            종전국조법 = tp_era.era(year) != tp_era.ERA_NEW
            판단 = [law["결론"],
                   "차액은 입력한 시가를 정상가격으로 본 금액 — 이 도구는 입력한 시가가 정상가격인지 판정하지 않음. 정상가격은 국조법 " + ("제5조" if 종전국조법 else "제8조") + "의 산출방법(비교가능 제3자 가격·재판매가격·원가가산·거래순이익률·이익분할, 그 밖의 방법은 앞의 방법으로 산출할 수 없을 때만)으로 따로 산출",
                   "익금산입액이 국외특수관계인에게서 반환된 것으로 확인되지 않으면 배당으로 처분하거나 출자로 조정(국조법 제13조①)" if not 종전국조법 else "익금산입액 미반환분의 처분은 당시 국조법 소득처분 규정 확인",
                   "국조법의 특수관계(지분 50% 이상 소유·공통 지배 등)는 법인세법의 특수관계와 범위가 다름 — 국외특수관계인 해당 여부는 호출자 판정"]
            if law.get("주의"): 판단.append(law["주의"])
            return _ok({"시가총액": int(base), "차액": int(gap), "차액비율": round(gap / base, 4) if base else None,
                        "부당행위계산": False, "적용_규정": "국조법 정상가격 조정", "정상가격_조정_대상": gap > 0, "조정대상_차액": int(gap)},
                       law["근거"], 판단=판단)
        extra = {"판단": [law["결론"]] + ([law["주의"]] if law.get("주의") else [])} if foreign_related else {}
        basis = law["근거"] + ", 시행령 제88조③" if foreign_related else "법인세법 제52조, 시행령 제88조③"
        규정 = {"적용_규정": "법인세법 제52조"} if foreign_related else {}
        if wholly_owned_capital_increase and gap > 0:          # 100% 단독 인수 액면 증자 — 시가 0이든 액면 미만이든 부당행위 아님
            return _ok({"시가총액": int(base), "차액": int(gap), "차액비율": None,
                        "부당행위계산": False, **규정}, basis,
                       판단=extra.get("판단", []) + ["100% 자회사 액면 증자 단독 인수(wholly_owned_capital_increase=True) — 부당행위계산=False로 계산. 판단 근거는 조문 MCP(korean-tax-mcp) search_tax_rulings(query='100% 단독 출자 유상증자 신주 인수 부당행위계산')"])
        return _ok({"시가총액": int(base), "차액": int(gap), "차액비율": round(gap / base, 4) if base else None,
                    "부당행위계산": bool(gap >= 300_000_000 or (base and gap >= base * 0.05)), **규정}, basis, **extra)

    @mcp.tool(annotations=CALC)
    @_guard
    def loss_carryforward_limit(year: YEAR_TO_2027, sme: Annotated[bool, Field(description="중소기업 등 여부(시행령 제10조제1항 각 호 법인 — 회생계획 이행 등 — 도 True)")]) -> dict:
        """Net operating loss carryforward deduction limit rate by business year (이월결손금 공제 한도).
    이월결손금 공제 한도율(사업연도 개시일 기준). 언제: 이월결손금이 있을 때 해당 사업연도에 얼마까지 공제되는지 한도율을 확인한다.
입력: 사업연도(2016~2027) → year, 중소기업 등 여부 → sme.
결과: 한도율(소수)과 근거(법인세법 제13조제1항 단서). 2027 사업연도는 제13조·시행령 제10조가 그대로라 2026과 같은 한도율이고 대조 기록을 붙인다. 시행령 제10조제1항 각 호 법인(회생계획·경영정상화계획 이행 등)은 sme=True로 넣으면 100% —
  같은 항 제7호(조세특례제한법 제74조에 따라 고유목적사업준비금을 손금산입할 수 있는 비영리내국법인)는 2024.1.1. 이후 개시 사업연도의 신고분부터(대통령령 제34266호 부칙 제2조). Limit on using loss carryforwards in a year; returns the deduction limit ratio by fiscal year start."""
        extra = {}
        if not sme and rate_applies("cit.nonprofit_loss", year):
            extra["주의"] = ["시행령 제10조제1항 각 호 법인(제7호: 조세특례제한법 제74조제1항(제4호~제6호 제외)·제4항 고유목적사업준비금 손금산입 비영리내국법인 — 2024.1.1. 이후 개시 사업연도부터, "
                           "대통령령 제34266호 부칙 제2조)이면 한도 100% — sme=True로 다시 계산"]
        elif not sme:
            extra["주의"] = ["시행령 제10조제1항 각 호 법인(회생계획·경영정상화계획 이행 등)이면 한도 100% — sme=True로 다시 계산. 제7호(고유목적사업준비금 비영리법인)는 2024.1.1. 이후 개시 사업연도부터라 이 사업연도엔 해당 없음"]
        if year == _V27.YEAR_2027_START.year:
            extra["대조"] = _cit_2027("제13조제1항(이월결손금 공제 한도)", "제10조제1항")
        return _ok({"한도율": C.loss_limit_ratio(year, sme)}, "법인세법 제13조① 단서", **extra)

    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("법인세법", "제13조제1항"), _same_text_2027("법인세법 시행령", "제10조")])
    def loss_carryforward_ledger(years: Annotated[list, Field(description="사업연도별 각 사업연도 소득 [{year(2016~2026), income(원, 결손이면 음수), sme?(그 해만 다르면)}] — 연도 오름차순, 빠진 해 없이")],
                                 sme: Annotated[bool, Field(description="중소기업 등(공제 한도 100%) 여부 — 회생계획 이행 법인 등 시행령 제10조제1항의 법인도 True. 연도별로 다르면 years의 sme로 지정")] = True,
                                 opening_losses: Annotated[list | None, Field(description="첫 사업연도 전에 생겨 아직 공제하지 못한 결손금 [{year(발생연도, 2009 이후), amount(원)}]")] = None) -> dict:
        """Net operating loss carryforward ledger: yearly deduction, balance and expiry (이월결손금).
    이월결손금 다기간 추적 — 여러 사업연도의 소득·결손을 넣으면 발생 연도별 결손금 잔액, 연도별 공제액·과세표준, 공제기간이 지나 소멸하는 금액(법인세법 제13조제1항, 시행령 제10조제2항). 언제: 적자와 흑자가 섞인 여러 사업연도에 걸쳐 이월결손금을 어느 해에 얼마 공제하고 얼마가 남는지 볼 때.
    입력: 사업연도별 소득 → years, 중소기업 등 여부 → sme, 기초 결손금 → opening_losses.
    계산: 먼저 발생한 사업연도의 결손금부터 공제(시행령 제10조제2항). 공제 한도 = 각 사업연도 소득 × 한도율(중소기업 등 100%, 그 외 2017년까지 80%·2018년 70%·2019~2022년 60%·2023년부터 80%).
      공제기간: 2019년까지 발생한 결손금은 10년, 2020년부터 발생한 결손금은 15년 안에 개시한 사업연도까지(법률 제17652호 부칙 제4조·제15조).
    결과: 공제액 합계·과세표준 합계·소멸 합계·기말 결손금 잔액, 계산(연도별 한도율·공제한도·발생 연도별 공제·과세표준·결손금 잔액·소멸), 판단·근거·주의.
    범위 밖: 채무면제이익 충당, 결손금 소급공제, 합병·분할 승계 결손금, 1년 미만 사업연도, 2008년 이전 발생 결손금."""
        r = MY.loss_carryforward_ledger(years, sme, opening_losses)
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"])

    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("법인세법", "제13조·제14조·제55조·제67조"), _same_text_2027("법인세법 시행령", "제10조·제106조"), _TREASURY_2027])
    def tax_adjustment_schedule(years: Annotated[list, Field(description="사업연도별 [{year(2016~2026), book_income(결산서상 당기순손익, 원 — 손실이면 음수), adjustments: [{name, amount(원), kind('익금산입'|'손금불산입'|'손금산입'|'익금불산입'), disposition}], sme?}] — 연도 오름차순, 빠진 해 없이. disposition: 익금산입·손금불산입은 유보|상여|배당|기타소득|기타사외유출|기타와, 국외특수관계인 거래의 정상가격 조정에 쓰는 임시유보(반환 여부 확인 전 — 기본)|출자의 증가|이전소득 배당(2021 사업연도부터). 손금산입·익금불산입은 유보(△유보)|기타. 같은 유보 항목은 같은 name으로")],
                                sme: Annotated[bool, Field(description="중소기업 등(이월결손금 공제 한도 100%) 여부. 연도별로 다르면 years의 sme")] = True,
                                opening_reserves: Annotated[list | None, Field(description="첫 사업연도 기초 유보 잔액 [{name, amount(원, △유보 잔액이면 음수)}]")] = None,
                                opening_losses: Annotated[list | None, Field(description="첫 사업연도 전에 생긴 미공제 결손금 [{year(2009 이후), amount(원)}]")] = None) -> dict:
        """Multi-year tax adjustment schedule: taxable income, tax base, calculated tax and yubo balances (연도별 세무조정).
    연도별 세무조정 묶음 — 여러 사업연도의 결산서상 순손익과 세무조정을 넣으면 각 사업연도 소득, 이월결손금 공제, 과세표준, 산출세액, 항목별 유보 잔액을 해마다 이어서 계산(법인세법 제14조·제13조·제55조·제67조). 언제: 여러 해에 걸친 세무조정(인정이자, 충당부채, 이전가격 조정, 한도초과 등)을 한 표로 모아 연도별 세액과 유보·결손금 잔액을 볼 때.
    입력: 사업연도별 순손익과 조정 → years, 중소기업 등 여부 → sme, 기초 유보 → opening_reserves, 기초 결손금 → opening_losses.
    계산: 각 사업연도 소득 = 결산서상 당기순손익 + 익금산입·손금불산입 − 손금산입·익금불산입. 유보로 처분한 조정은 항목별 잔액(기초·증가·감소·기말)으로 다음 해에 넘김.
      출자의 증가로 조정한 금액은 유보·사외유출과 따로 항목별 당기·누계로 보여 줌(국제조세조정에 관한 법률 제13조, 시행령 제23조).
      결손이 난 해의 결손금은 먼저 발생한 것부터 뒤 사업연도 소득에서 공제(loss_carryforward_ledger와 같은 규칙) → 과세표준 × 그 해 세율 = 산출세액.
    결과: 합계(각 사업연도 소득·과세표준·산출세액·기말 유보·기말 결손금 잔액), 계산(연도별 순손익·가산·차감·각 사업연도 소득·소득처분 사외유출 합계·유보 표·이월결손금 공제·과세표준·산출세액), 판단·근거·서식·주의.
    범위 밖: 각 조정 금액이 맞는지(각 계산 도구로 구해 넣음), 세액공제·감면·최저한세, 다른 조정 뒤 소득으로 다시 계산하는 한도(기부금 등), 1년 미만 사업연도."""
        r = MY.tax_adjustment_schedule(years, sme, opening_reserves, opening_losses)
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 서식=r["서식"], 주의=r["주의"])
