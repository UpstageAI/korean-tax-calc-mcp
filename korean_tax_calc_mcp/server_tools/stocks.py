"""주식 양도·평가와 주가 조회를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
import asyncio
from typing import Annotated, Any, Literal

from mcp.types import ToolAnnotations
from pydantic import Field

from ..engine import errors
from ..engine import (
    calc_stock_price as SP,
    calc_stock as ST,
    calc_stock_val as SV,
    verified2027 as _V27,
    inputs as _chk,
)

from ._common import CALC
from ._year_rules import _UNLISTED_2027, _dates_2027, _same_text_2027


# ── 주식등 양도소득: 대주주 판정·세율 (소득세법 제94조①3호·제104조①11호·12호, 시행령 제157조·제167조의8) ─────────
def _stock_2027(transfer_date, tax: bool, out):
    """2027년 양도분 결과에 대조 기록을 붙인다(오류 응답과 그 전 양도분은 그대로)."""
    if isinstance(out, dict) and "error" not in out:
        rec = ST.verified_2027(transfer_date, tax)
        if rec:
            out["대조"] = rec
    return out


# ── 세무조정 계산기 결과 → 비상장주식 평가 순손익액 입력 연결(영 제56조④) ────────────────────────
_VAL_LINK: dict[str, Any] = {   # 도구 → [(구분, 항목, 결과 키 또는 키 목록)]; 구분 '각사업연도소득'은 기준값
    "income_adjustment_total": [("각사업연도소득", "", "각사업연도소득금액")],
    "corporate_tax": [("차감", "법인세", "산출세액")],
    "entertainment_adjustment": [("차감", "접대비 한도초과", "손금불산입_합계")],
    "donation_limit": [("차감", "기부금 한도초과", "한도초과(기타사외유출)"), ("가산", "기부금이월", "이월분 손금산입")],
    "dividend_received_deduction": [("가산", "수입배당금", "익금불산입액")],
    "business_car_expense": [("차감", "업무용승용차 한도초과", ["유지비 손금불산입(상여)", "감가상각 사적사용 손금불산입(상여)", "감가상각 한도초과(유보)"]), ("가산", "27조의2 손금산입", "감가상각 미계상 손금산입(유보)")],
    "nonbusiness_interest_disallowance": [("차감", "지급이자 손금불산입", "손금불산입(기타사외유출)")],
    "depreciation_adjustment": [("차감", "감가상각 시인부족", "전기부인액_추인")],
}


def register(mcp, _guard):
    def _link_income_calls(item: dict) -> tuple[dict, list[dict], list[str]]:
        """incomes 항목의 calls=[{tool, args}]를 서버가 실행해 각사업연도소득·가산·차감에 넣는다. (항목, 연결 줄, 문제)"""
        import json as _json
        it = dict(item); 가산 = dict(it.get("가산") or {}); 차감 = dict(it.get("차감") or {}); lines = []; problems = []
        for call in it.get("calls") or []:
            tool = call.get("tool", ""); args = call.get("args", {})
            if isinstance(args, str):
                try: args = _json.loads(args)
                except Exception: problems.append(f"{tool}: args가 JSON이 아님"); continue
            if tool not in _VAL_LINK:
                problems.append(f"{tool}: 순손익액 연결 미지원 도구 — 결과 숫자를 가산·차감에 직접 넣으세요(연결 지원: {', '.join(_VAL_LINK)})"); continue
            try:
                r = asyncio.run(mcp.call_tool(tool, args)); data = _json.loads(r.content[0].text if hasattr(r, "content") else r[0][0].text)
            except Exception as e:
                problems.append(f"{tool}: 호출 오류 {e}"); continue
            if "error" in data:
                msg = f"{tool}: {data['error']} {('— ' + ' / '.join(data.get('문제', []))) if data.get('문제') else ''}"
                problems.append(errors.RangeProblem(msg) if data.get(errors.ERROR_KIND) == errors.OUT_OF_RANGE else msg)
                continue
            res = data.get("결과", {})
            for 구분, 항목, keys in _VAL_LINK[tool]:
                ks = keys if isinstance(keys, list) else [keys]
                vals = [res.get(k) for k in ks if isinstance(res.get(k), (int, float))]
                if not vals:
                    problems.append(f"{tool}: 결과에 {ks} 없음"); continue
                amt = float(sum(vals))
                if 구분 == "각사업연도소득":
                    it["각사업연도소득"] = amt; lines.append({"도구": tool, "구분": "각사업연도소득", "금액": amt, "근거": "법인세법 제14조"})
                elif 구분 == "가산":
                    가산[항목] = 가산.get(항목, 0) + amt; lines.append({"도구": tool, "구분": "+ " + 항목, "금액": amt, "근거": "영 제56조④1호"})
                else:
                    차감[항목] = 차감.get(항목, 0) + amt; lines.append({"도구": tool, "구분": "− " + 항목, "금액": amt, "근거": "영 제56조④2호"})
        if it.get("각사업연도소득") is None and it.get("순손익액") is None and it.get("calls"):
            problems.append("각사업연도소득이 없음 — income_adjustment_total call을 넣거나 각사업연도소득을 직접 주세요")
        it["가산"] = 가산; it["차감"] = 차감; it.pop("calls", None)
        return it, lines, problems

    @mcp.tool(annotations=CALC)
    @_guard
    def stock_major_shareholder(transfer_date: Annotated[str, Field(description="양도일 YYYY-MM-DD(2016-01-01 ~ 2027-12-31) — 요건은 양도일 구간별로 다름")],
                                market: Annotated[str, Field(description="시장 — 코스피|코스닥|코넥스|비상장|K-OTC. 평소 말(유가증권·KOSDAQ·장외 등)도 됨")],
                                own_ratio: Annotated[float | None, Field(description="직전 사업연도 종료일 현재 본인 지분율 — 0~1 비율(0.015) 또는 %(1.5). 모르면 own_mcap만", ge=0)] = None,
                                own_mcap: Annotated[int | None, Field(description="직전 사업연도 종료일 현재 본인 보유 주식 시가총액(원) — 상장은 그날 최종시세가액 × 주식 수, 비상장은 상증법 평가액", ge=0)] = None,
                                related_ratio: Annotated[float | None, Field(description="특수관계인(기타주주) 지분율 합계 — 본인 제외. 구간에 따라 합산 여부·범위가 다르므로 아는 대로 넣으면 도구가 판단", ge=0)] = None,
                                related_mcap: Annotated[int | None, Field(description="특수관계인 보유 시가총액 합계(원), 본인 제외", ge=0)] = None,
                                is_max_group: Annotated[bool | None, Field(description="주주 1인과 특수관계인의 지분 합계가 그 법인 주주 중 최대인지(최대주주군). 2023.1.1.~ 양도분은 이것이 True일 때만 합산. 모르면 비움")] = None,
                                venture: Annotated[bool, Field(description="비상장·K-OTC만: 벤처기업 주식이면 True(시가총액 기준 40억)")] = False,
                                is_corporation: Annotated[bool, Field(description="주주가 법인이면 True(2025.2.28.~ 대주주 판정 대상 아님)")] = False,
                                post_acquisition_ratio: Annotated[float | None, Field(description="직전 사업연도 종료일 뒤 양도일 전에 주식을 더 취득했으면 취득 후 지분율(0~1 또는 %) — 지분율 기준에 이르면 취득일 이후 대주주(영 제157조제9항, 시가총액 기준은 적용 안 됨)", ge=0)] = None,
                                total_shares: Annotated[int | None, Field(description="주주 명부로 계산할 때: 직전 사업연도 종료일 현재 해당 법인 주식등 합계(보통주·우선주·자기주식 포함, 신주인수권증권·출자지분 포함). 이걸 주면 own_ratio 대신 명부에서 지분율을 계산", ge=1)] = None,
                                own_shares: Annotated[int | None, Field(description="명부: 본인 보유 주식 수(직전 사업연도 종료일 현재)", ge=0)] = None,
                                holders: Annotated[list | None, Field(description="명부: 다른 주주 [{이름, 관계, 주식수}] — 관계는 평소 말(배우자·아들·형·사촌·처남·장인·사위 …, '혈족 4촌'·'인척 3촌', 경영지배 관계 법인은 '경영지배'). 합산 여부·범위는 양도일 구간·최대주주군 여부로 도구가 판단해 주주별로 보여줌")] = None,
                                price: Annotated[float | None, Field(description="명부: 1주당 가액(원) — 상장은 직전 사업연도 종료일 최종시세가액, 비상장은 소득세법 시행령 제165조제4항 기준시가(stock_basis_income_tax). 없으면 시가총액 기준은 판정하지 않음", ge=0)] = None,
                                lent_shares: Annotated[int, Field(description="명부: 본인이 대여 중인 주식 수(반환받는 조건) — 대여자 소유로 봄(영 제157조제7항)", ge=0)] = 0,
                                pef_shares: Annotated[int, Field(description="명부: 사모집합투자기구를 통해 보유한 주식 중 본인 투자비율로 안분한 주식 수(영 제157조제8항)", ge=0)] = 0) -> dict:
        """Major shareholder test for stock capital gains tax by holding ratio and market value (대주주 판정).
    언제: 2016~2027년 주식 양도 시 지분율·시가총액·특수관계인 합산으로 대주주 여부를 확인할 때.
    입력: 양도일, 시장과 직전 사업연도 말 지분을 넣고 기중 추가 취득을 구분한다. 주주 명부 입력 시 최대주주군·친족 범위는 해당 시점 기준이다. 2027년 양도분은 요건이 2026과 같은 것을 대조해 기록을 붙인다."""
        return _stock_2027(transfer_date, False, ST.major_shareholder(transfer_date, market, own_ratio=own_ratio, own_mcap=own_mcap, related_ratio=related_ratio, related_mcap=related_mcap,
                                    is_max_group=is_max_group, venture=venture, is_corporation=is_corporation, post_acquisition_ratio=post_acquisition_ratio,
                                    total_shares=total_shares, own_shares=own_shares, holders=holders, price=price, lent_shares=lent_shares, pef_shares=pef_shares))

    @mcp.tool(annotations=CALC)
    @_guard
    def stock_capital_gains_tax(transfer_date: Annotated[str, Field(description="양도일 YYYY-MM-DD(2016-01-01 ~ 2027-12-31)")],
                                market: Annotated[str, Field(description="시장 — 코스피|코스닥|코넥스|비상장|K-OTC|국외. 평소 말도 됨")],
                                major_shareholder: Annotated[bool | None, Field(description="대주주 여부(stock_major_shareholder 판정값). 국외주식은 불필요")] = None,
                                sme: Annotated[bool | None, Field(description="발행법인이 중소기업인지(중소기업기본법 제2조, 판정 기준일은 결과 판단에 표시)")] = None,
                                mid_sized: Annotated[bool, Field(description="K-OTC만: 중견기업이면 True(소액주주 과세 제외 판정용)")] = False,
                                otc_trade: Annotated[bool, Field(description="상장주식을 증권시장 밖(장외)에서 양도했으면 True — 대주주가 아니어도 과세")] = False,
                                transfer_price: Annotated[int | None, Field(description="양도가액(원)", ge=0)] = None,
                                acquisition_price: Annotated[int | None, Field(description="취득가액(원, 취득 수수료 포함)", ge=0)] = None,
                                expenses: Annotated[int, Field(description="양도 시 필요경비(증권거래세·수수료 등, 원)", ge=0)] = 0,
                                gain: Annotated[int | None, Field(description="양도차익(원)을 이미 알면 가액 대신 이것만")] = None,
                                acquisition_date: Annotated[str, Field(description="취득일 YYYY-MM-DD — 대주주이고 중소기업이 아니면 필요(1년 미만 보유 30%)")] = "",
                                prior_basic_deduction: Annotated[int, Field(description="같은 해 주식등 양도에서 이미 쓴 기본공제(원, 연 250만원 한도)", ge=0)] = 0,
                                exit_departure_date: Annotated[str, Field(description="국외전출세를 낸 뒤 재입국해 양도할 때만: 출국일 YYYY-MM-DD(소득세법 제118조의17제5항)")] = "",
                                exit_reentry_date: Annotated[str, Field(description="재입국일 YYYY-MM-DD — 2027.1.1. 이후 재입국분부터 제5항 적용(법률 제22151호 부칙 제15조)")] = "",
                                exit_transfer_price: Annotated[int | None, Field(description="이번에 판 주식의 출국 때 양도가액(제118조의10제1항, 원). 일부만 팔았으면 그 주식 수만큼", ge=0)] = None,
                                exit_tax_paid: Annotated[bool | None, Field(description="그 주식의 국외전출세를 제118조의15에 따라 납부했으면 true, 납부유예 중이면 false")] = None) -> dict:
        """Stock capital gains tax on shares: taxability, basic deduction, rates (주식 양도소득세).
    주식등 양도소득세 — 과세 대상 여부(상장주식은 대주주 양도·장외 양도만, K-OTC 중소·중견 소액주주 제외), 양도차익 → 기본공제(연 250만원) → 과세표준 → 세율(대주주 20%·3억 초과 25%, 1년 미만 비중소 30%, 소액주주 중소 10%·그 밖 20%, 국외 10%/20%; 연도별) → 산출세액·지방소득세·예정신고기한(반기 말일+2개월).
    언제: 주식을 팔았을 때 세금이 얼마인지, 과세 대상인지 물을 때. 대주주 여부는 먼저 stock_major_shareholder로 판정한다.
    입력: 양도일 → transfer_date, 시장 → market, 대주주 → major_shareholder, 중소기업 → sme, 양도가액·취득가액·필요경비 → transfer_price·acquisition_price·expenses(또는 gain), 취득일 → acquisition_date.
    지원하지 않음: 2019 이전 국외주식(제118조의2), 파생상품, 상장주식 장내 소액주주(과세 대상 아님으로 답함), 양도차손 통산 계산,
      2027.1.1. 이후 발행법인의 자기주식 취득에 따른 양도 중 의제배당이 되는 것(소득세법 제17조제2항제1호의2 — 배당소득).
    2027년 양도분은 세율·기본공제·예정신고 조문이 2026과 같은 것을 대조해 기록(`대조`)을 붙인다.
    국외전출세를 납부하고 출국일부터 5년 후 재입국한 거주자의 양도: exit_* 네 칸을 넣으면 제118조의17제5항(2027.1.1. 이후 재입국분)으로 취득가액을 고르고 `취득가액 조정`에 적는다.
    결과: 과세대상·양도차익·기본공제·과세표준·적용세율·산출세액·지방소득세·예정신고기한, 세율 후보(경합 시 큰 세액), 판단, 근거."""
        조정 = None
        if exit_departure_date or exit_reentry_date or exit_transfer_price is not None or exit_tax_paid is not None:
            from ..engine.calc_branch_exit import reentry_acquisition_price
            if gain is not None:
                return errors.input_error("exit_* 입력(재입국 후 양도의 취득가액 조정)은 gain 대신 transfer_price·acquisition_price로")
            acquisition_price, 조정 = reentry_acquisition_price(exit_departure_date, exit_reentry_date, transfer_date, transfer_price,
                                                               acquisition_price, exit_transfer_price, exit_tax_paid)
        out = _stock_2027(transfer_date, True, ST.stock_gains_tax(transfer_date, market, major_shareholder=major_shareholder, sme=sme, mid_sized=mid_sized, otc_trade=otc_trade,
                                  transfer_price=transfer_price, acquisition_price=acquisition_price, expenses=expenses, gain=gain,
                                  acquisition_date=acquisition_date, prior_basic_deduction=prior_basic_deduction))
        if 조정 and isinstance(out, dict) and "error" not in out:
            out["결과"]["취득가액 조정"] = {"적용 취득가액": acquisition_price, "판단": 조정["결론"], "근거": 조정["근거"]}
            out.setdefault("판단", []).append(조정)
            if out["결과"].get("과세대상") is False:
                out["결과"]["취득가액 조정"]["판단"] += " — 과세 대상이 아니라 세액 계산에는 쓰이지 않음"
            else:
                out.setdefault("한계", []).append("제118조의17제5항은 취득가액만 정함 — 취득일(보유기간)은 실제 취득일 그대로. "
                                                 "출국 때 양도가액은 이번에 판 그 국외전출자 주식등의 몫, 양도 때 거주자인지는 호출자 확인")
        return out

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True))
    @_guard
    def stock_price_lookup(ticker: Annotated[str, Field(description="6자리 종목코드(예: 005930). 종목명은 받지 않음")],
                           day: Annotated[str, Field(description="기준일 YYYY-MM-DD — close면 그날(휴장이면 직전 거래일) 종가, avg_2m이면 평가기준일")],
                           mode: Annotated[Literal["close", "avg_2m"], Field(description="close: 최종시세가액(양도세 대주주 시가총액용, 직전 사업연도 종료일) / avg_2m: 평가기준일 전후 각 2개월 종가 평균(상속·증여 시가)")] = "close") -> dict:
        """Listed stock price lookup from KRX for year-end value or gift tax valuation (상장주식 시세).
    상장주식 시세 조회 — KRX 정보데이터시스템(pykrx)에서 종가를 가져와 (1) 직전 사업연도 종료일 최종시세가액(소득세법 시행령 제157조제4항제1호, 휴장이면 직전거래일) 또는 (2) 상속·증여 평가 시가(평가기준일 전후 2개월 종가 평균, 상증법 제63조제1항제1호가목)를 돌려준다.
    언제: 대주주 판정(stock_major_shareholder의 price·own_mcap)이나 상속·증여 주식 평가에 넣을 가액이 필요할 때.
    입력: 종목코드 → ticker, 기준일 → day, 용도 → mode(close|avg_2m).
    주의: 이 도구만 외부(KRX)로 조회하며 보내는 정보는 종목코드·날짜뿐. pykrx가 없으면 설치 안내를 돌려줌(pip install 'korean-tax-calc-mcp[stock]'). pykrx의 'KRX 로그인 실패' 경고는 종가 조회와 무관(로그인 불필요). 비상장주식은 상증법 보충적 평가 도구로.
    결과: 종가 또는 2개월 평균·거래일수·기간, 판단(직전거래일 사용 여부·기간 조정 확인 필요), 근거."""
        return SP.stock_price(ticker, day, mode=mode)

    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_UNLISTED_2027, _V27.no_pending("상속세 및 증여세법 시행령", "제49조·제53조~제56조")])
    def unlisted_stock_valuation(valuation_date: Annotated[str, Field(description="평가기준일(상속개시일·증여일) YYYY-MM-DD, 2016~2026")],
                                 shares: Annotated[int, Field(description="평가기준일 현재 발행주식총수", ge=1)],
                                 incomes: Annotated[list | None, Field(description="최근 3개 사업연도 [{사업연도, 순손익액 | 각사업연도소득 + 가산:{…} + 차감:{…} | calls:[{tool, args}](세무조정 계산기 호출을 주면 서버가 실행해 각사업연도소득·가산·차감을 채움), 주식수?}] — 1년 전부터. 순손익액을 바로 알면 숫자만, 세무조정계산서에서 뽑으면 각사업연도소득과 가감 항목으로(영 제56조제4항, 도구가 산출 과정을 보여줌). 사업 개시 3년 미만이면 생략 가능")] = None,
                                 net_asset: Annotated[int | dict | None, Field(description="평가기준일 현재 순자산가액(원), 또는 재무상태표 항목형 {자산_장부가액, 자산_평가차액?(상증법 평가액−장부가액), 부채_장부가액, 자산_가산:{지급받을 권리…}, 자산_차감:{선급비용, 영업권…}, 부채_가산:{미지급 법인세, 확정 배당, 퇴직급여추계액…}, 부채_차감:{충당금, 준비금…}} — 영 제55조·규칙 제17조의2 가감을 도구가 적용하고 산출 과정을 보여줌")] = None,
                                 equity: Annotated[int | None, Field(description="영업권 계산용 평가기준일 자기자본(원). goodwill을 직접 주면 불필요")] = None,
                                 goodwill: Annotated[int | None, Field(description="영업권 평가액(원)을 이미 알면 직접")] = None,
                                 real_estate_ratio: Annotated[float | None, Field(description="자산총액 중 부동산·부동산권리 비율(0~1) — 0.5 이상이면 2:3 가중, 0.8 이상이면 순자산가치만(2018.2.13.~)")] = None,
                                 stock_asset_ratio: Annotated[float | None, Field(description="자산총액 중 주식등 비율(0~1) — 0.8 이상이면 순자산가치만(2017.2.7.~)")] = None,
                                 business_start: Annotated[str, Field(description="사업개시일 YYYY-MM-DD(개시 후 3년 미만 판정용)")] = "",
                                 status: Annotated[str, Field(description="청산|휴폐업|존속3년(정관 존속기한 3년 이내) 해당 시")] = "",
                                 is_max_shareholder: Annotated[bool, Field(description="평가 대상 주식이 최대주주등 보유분이면 True(할증)")] = False,
                                 ratio_over_50: Annotated[bool | None, Field(description="2019.12.31.까지: 최대주주등 지분이 50% 초과면 True(30%), 아니면 False(20%)")] = None,
                                 sme: Annotated[bool | None, Field(description="중소기업 여부(할증 제외 판정) — 최대주주면 필수")] = None,
                                 mid_sized: Annotated[bool, Field(description="중견기업(직전 3개 사업연도 매출액 평균 5천억 미만)이면 True — 2023.1.1.~ 할증 제외")] = False,
                                 premium_exclusion: Annotated[str | None, Field(description="할증 제외 사유가 있으면 적음(3년 연속 결손·전부 매각·사업개시 3년 내 영업이익 0 이하·청산 확정·명의신탁 등, 영 제53조제8항)")] = None,
                                 capital_changes: Annotated[list | None, Field(description="평가기준일 전 3년 내 유상증자·감자 [{일자, 구분:'증자'|'감자', 주식수, 1주당금액}] — 각 연도 순손익액 가산·차감(영 제56조제5항)과 환산주식수(규칙 제17조의3제5항)를 도구가 계산")] = None,
                                 estimated_profit: Annotated[dict | None, Field(description="추정이익으로 평가하려면 {1주당추정이익평균(둘 이상 평가기관 산출 평균), 사유(자산수증이익|합병|분할|업종 변경|휴업|처분손익|매출 3년 미만|고시), 신고기한, 신고일, 산정기준일, 평가서작성일} — 영 제56조제2항 요건 4개를 판정해 충족 시 3년 가중평균 대신 적용")] = None,
                                 assets: Annotated[list | None, Field(description="자산별 평가로 평가차액을 만들려면 [{종류(토지|건물|주택|상장주식|비상장주식|예금|채권|매출채권|기타), 명칭?, 장부가액, 시가?|기준시가?|평가액?, 하한 예외?}] — 평가액>시가>기준시가>장부가액 순으로 고르고, 장부가액보다 낮으면 장부가액(영 제55조제1항), 합계를 자산_평가차액에 더함")] = None,
                                 kind: Annotated[Literal["상속", "증여"], Field(description="상속·증여 구분(추정이익 요건 4호 연도 판정용)")] = "증여") -> dict:
        """Unlisted stock valuation for inheritance and gift tax: net income and net asset value (비상장주식 평가).
    언제: 국내 비상장주식 상속·증여 평가에서 순손익·순자산가치와 최대주주 할증을 반영한 1주당 가액을 구할 때.
    입력: 평가기준일(2016~2026), 발행주식 수, 3년 순손익과 순자산을 넣는다. 자산별 시가는 평가기간(상속 전후 6개월, 증여 전 6개월~후 3개월) 안의 값만 넣는다. 양도세 기준시가는 stock_basis_income_tax를 쓴다."""
        _chk.supported_year("valuation_date", valuation_date)
        연결 = []
        if incomes:
            new_items = []
            for it in incomes:
                if isinstance(it, dict) and it.get("calls"):
                    it2, lines, probs = _link_income_calls(it)
                    if probs:
                        return errors.input_error(*probs)
                    연결.append({"사업연도": it2.get("사업연도") or it2.get("year"), "연결": lines}); it = it2
                new_items.append(it)
            incomes = new_items
        out = SV.unlisted_valuation(valuation_date, shares, incomes=incomes, net_asset=net_asset, equity=equity, goodwill=goodwill, real_estate_ratio=real_estate_ratio,
                                     stock_asset_ratio=stock_asset_ratio, business_start=business_start, status=status, is_max_shareholder=is_max_shareholder,
                                     ratio_over_50=ratio_over_50, sme=sme, mid_sized=mid_sized, premium_exclusion=premium_exclusion,
                                     capital_changes=capital_changes, estimated_profit=estimated_profit, assets=assets, kind=kind)
        if 연결 and isinstance(out, dict) and "계산" in out:
            out["계산"]["세무조정 연결"] = 연결
        return out

    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("소득세법", "제99조"), _same_text_2027("소득세법 시행령", "제157조·제165조"), _same_text_2027("소득세법 시행규칙", "제81조")])
    def stock_basis_income_tax(transfer_date: Annotated[str, Field(description="양도일(또는 대주주 판정 시 양도일) YYYY-MM-DD")],
                               shares: Annotated[int, Field(description="직전 사업연도 종료일 현재 발행주식총수", ge=1)],
                               prior_year_income: Annotated[int | None, Field(description="양도일이 속하는 사업연도의 직전 사업연도 순손익액(원)")] = None,
                               book_net_asset: Annotated[int | None, Field(description="직전 사업연도 종료일 현재 장부가액 순자산(원, 토지는 기준시가로 바꿔 계산한 값)")] = None,
                               real_estate_ratio: Annotated[float | None, Field(description="자산총액 중 부동산 비율(0~1), 0.5 이상이면 2:3")] = None,
                               stock_asset_ratio: Annotated[float | None, Field(description="자산총액 중 주식등 비율(0~1) — 2023.2.28.~ 0.8 이상이면 순자산가치만")] = None,
                               business_start: Annotated[str, Field(description="사업개시일 YYYY-MM-DD(개시 후 1년 미만이면 순자산가치만)")] = "",
                               status: Annotated[str, Field(description="청산|휴폐업|존속3년(2023.2.28. 이후 양도분)|3년연속결손(2023.2.27.까지 양도분, 구 시행령 제165조제4항제3호다목) 해당 시")] = "") -> dict:
        """Unlisted stock standard market price per share for capital gains tax (비상장주식 기준시가).
    비상장주식 소득세법 기준시가(영 제165조제4항) — 양도세 기준시가와 대주주 시가총액 판정(영 제157조제4항제2호)에 쓰는 1주당 가액. 상속·증여 평가와 달리 직전 사업연도 순손익만(÷10%), 순자산은 장부가액, 할증 없음, 하한 순자산가치×80%(2018.4.1.~).
    언제: 비상장주식 양도세에서 기준시가가 필요하거나, stock_major_shareholder의 price(1주당 가액)에 넣을 값이 필요할 때.
    입력: 양도일 → transfer_date, 발행주식총수 → shares, 직전 사업연도 순손익액 → prior_year_income, 장부 순자산 → book_net_asset.
    결과: 1주당 기준시가, 순손익가치·순자산가치, 평가방법, 판단(할증 없음·이자율 확인 필요), 근거."""
        _chk.supported_year("transfer_date", transfer_date)
        return SV.income_tax_unlisted_basis(transfer_date, shares, prior_year_income=prior_year_income, book_net_asset=book_net_asset, real_estate_ratio=real_estate_ratio,
                                            business_start=business_start, status=status, stock_asset_ratio=stock_asset_ratio)
