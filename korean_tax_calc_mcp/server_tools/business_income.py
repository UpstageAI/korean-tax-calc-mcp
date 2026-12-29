"""사업소득의 지급이자·주택임대소득과 결손금 공제를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
import calendar
from datetime import date
from typing import Annotated, Any, cast

from pydantic import Field

from ..engine import errors
from ..engine import (
    calc_excess_withdrawal as EXW,
    calc_income as I,
    calc as K,
    verified2027 as _V27,
    inputs as _chk,
)
from ..engine.rate_table import rate_years
from ..engine.income._data import income_value
from ..engine.exact import floor_won as _floor_won
from ..tools_income import housing_rental_income_impl as _housing_rental_income_impl

from ._common import CALC, _neg_err, _ok, _rows
from ._year_rules import YEAR_TO_2027, _open_2027


# ── 주택 임대 보증금 간주임대료(소득세법 제25조①, 시행령 제53조) ─────────────────
def _소형주택_제외기준(year: int) -> tuple[int, int] | None:
    """주택 수에서 빼는 소형주택 기준(면적㎡, 기준시가) — 제25조① 단서 괄호, 연도별."""
    criteria = income_value("income_business.small_home", max(year, rate_years("income_business.small_home")[0]))
    return tuple(criteria) if criteria is not None else None


_RENT_RATE_2027 = ("2027년 귀속 정기예금이자율(소득세법 시행규칙 제23조제1항)은 대조일(2026-12-24) 현재 공포 전 — 통상 그 해 3월 시행규칙 개정으로 정함. "
                   "간주임대료가 생기는 경우라 계산하지 않음. 이자율이 공포된 뒤 rate에 넣으면 계산")
_RENT_2027 = [
    "소득세법 제12조제2호나목 — '1개의 주택을 소유하는 자'가 '1개의 주택을 소유하는 거주자'로 개정(법률 제22151호 부칙 제2조제1항: 2027.1.1. 이후 발생하는 주택임대소득부터, 대조일 "
    + _V27.VERIFIED_ON_TEXT + "). 이 도구는 거주자 기준으로 계산",
    "소득세법 제25조제1항 — 소형주택(40㎡ 이하·기준시가 2억원 이하)을 주택 수에서 빼는 기한이 2026.12.31. → 2029.12.31.로 연장, 그 밖은 같음(법률 제22151호, 대조일 " + _V27.VERIFIED_ON_TEXT + ")",
    _V27.same("소득세법", "제14조제3항제7호·제64조의2·제55조제1항"),
    "소득세법 시행령 제8조의2·제53조·제122조의2 — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + ")",
    "소득세법 시행규칙 제23조제1항(정기예금이자율) — 2027년 귀속분 이자율은 공포 전. 간주임대료가 생기는 경우에는 rate를 넣어야 계산",
    "조세특례제한법 제96조(소형주택 임대사업자 세액감면)는 감면율이 개정됨(법률 제22152호) — 이 도구는 그 감면을 계산하지 않음",
]


주택간주임대료_이자율 = I.INCOME_DEEMED_RENT_RATE


def _주택간주임대료_계산식(rows: list, days: int, rate: float, 금융: int, estimated: bool,
                         적수합: int, 전: int, 산입액: int, 사유: str) -> tuple[list, list]:
    """간주임대료 계산식_입력·계산식 — 3억 차감은 적수가 큰 주택부터 차례로 MIN(보증금, 남은 공제)로(행 순서가 그 판단)."""
    입력 = [{"이름": "공제기준_3억", "값": 300_000_000, "설명": f"보증금 합계에서 빼는 3억원(제25조①, 시행령 제53조③) — 과세 판정: {사유}"}]
    단계 = []
    차감들, 적수들 = [], []
    for k, row in enumerate(rows, 1):
        입력.append({"이름": f"보증금{k}", "값": row["보증금"], "설명": f"{row['주택']} 보증금(적수 큰 순서 {k}번째)"})
        입력.append({"이름": f"일수{k}", "값": row["일수"], "설명": f"{row['주택']} 보증금 받은 일수"})
    for k, row in enumerate(rows, 1):
        남은 = "공제기준_3억" + "".join(f"-차감{j}" for j in range(1, k))
        단계.append({"이름": f"차감{k}", "식": f"MIN(보증금{k},MAX({남은},0))", "값": row["3억_차감"],
                   "설명": f"{row['주택']} — 3억 중 남은 공제액을 적수 큰 주택부터 차감"})
        단계.append({"이름": f"적수{k}", "식": f"(보증금{k}-차감{k})*일수{k}", "값": row["적수"], "설명": f"{row['주택']} (보증금 − 차감) × 일수"})
        차감들.append(f"차감{k}"); 적수들.append(f"적수{k}")
    입력 += [{"이름": "연일수", "값": days, "설명": "그 해 일수(윤년 366)"},
             {"이름": "정기예금이자율", "값": rate, "설명": "시행규칙 제23조 정기예금이자율"},
             {"이름": "금융수익", "값": 금융, "설명": "추계 — 빼지 않음(시행령 제53조④)" if estimated else "임대사업 금융수익(시행령 제53조③1호)"}]
    단계 += [{"이름": "적수_합계", "식": "+".join(적수들) or "0*연일수", "값": 적수합, "설명": "주택별 적수 합계"},
             {"이름": "금융수익_차감_전", "식": "ROUNDDOWN(적수_합계*0.6/연일수*정기예금이자율,0)", "값": 전, "설명": "적수 × 60% ÷ 연일수 × 정기예금이자율"},
             {"이름": "간주임대료", "식": "MAX(0,금융수익_차감_전-금융수익)", "값": 산입액, "설명": "금융수익 차감, 0 미만이면 0 — 총수입금액 산입액"}]
    return 입력, 단계


def _주택간주임대료(year: int, houses: list, financial_income: int = 0, estimated: bool = False,
                   rate: float | None = None) -> dict:
    """housing_deemed_rent_income 본체 — housing_rental_income도 같은 계산을 쓴다."""
    if not houses or not all(isinstance(h, dict) for h in houses):
        return errors.input_error("houses는 [{기준시가, 면적, 보증금, 일수?}] 목록")
    days_in_year = 366 if calendar.isleap(year) else 365
    r = rate if rate is not None else 주택간주임대료_이자율.get(year)
    if r is None and not income_value("income_business.pending_rate", year):
        return errors.input_error(f"{year}년 정기예금이자율 연도표 없음 — rate 입력")
    소형 = _소형주택_제외기준(year)
    판단: list[dict[str, Any]] = []
    대상: list[dict[str, Any]] = []
    for i, h in enumerate(houses):
        nm = h.get("이름") or f"주택{i + 1}"
        price, area, dep = int(h.get("기준시가", 0)), float(h.get("면적", 0) or 0), int(h.get("보증금", 0) or 0)
        days = int(h.get("일수", days_in_year) or days_in_year)
        if 소형 and area and area <= 소형[0] and price <= 소형[1]:
            판단.append({"항목": nm, "결론": f"소형주택 — 주택 수·보증금 합계에서 제외({소형[0]}㎡ 이하·기준시가 {소형[1]:,}원 이하)",
                       "근거": "소득세법 제25조① 단서 괄호"})
            continue
        대상.append({"이름": nm, "기준시가": price, "보증금": dep, "일수": days})
    주택수 = len(대상)
    보증금합계 = sum(h["보증금"] for h in 대상)
    과세, 사유 = False, ""
    고가한도 = income_value("income_business.expensive_pair", year)
    if 주택수 >= 3 and 보증금합계 > 300_000_000:
        과세, 사유 = True, f"{주택수}주택, 보증금 합계 {보증금합계:,}원 > 3억 (제25조①1호)"
    elif 고가한도 is not None:
        고가 = [h for h in 대상 if h["기준시가"] > 고가한도]
        고가보증금 = sum(h["보증금"] for h in 고가)
        if len(고가) >= 2 and 고가보증금 > 고가한도:
            과세, 사유 = True, f"기준시가 12억 초과 {len(고가)}주택, 보증금 합계 {고가보증금:,}원 > 12억 (제25조①2호, 시행령 제53조①, 2026 과세기간부터)"
            대상 = 고가
    if not 과세:
        why = f"주택 수 {주택수}(소형 제외), 보증금 합계 {보증금합계:,}원 — 3주택 이상·3억 초과" + (" 또는 기준시가 12억 초과 2주택·12억 초과" if 고가한도 is not None else "") + " 요건 미충족"
        return _ok({"과세": False, "총수입금액_산입액": 0, "주택_수": 주택수}, "소득세법 제25조①",
                   판단=판단 + [{"항목": "간주임대료 과세 여부", "결론": why, "근거": "소득세법 제25조①"}])
    if r is None:      # 2027 귀속: 과세 요건을 넘어 이자율이 결과를 좌우하는 경우만 막음
        return errors.with_kind({"error": "입력 확인 필요 — 계산하지 않음", "문제": ["간주임대료 과세 대상(" + 사유 + ") — " + _RENT_RATE_2027],
                "필요 입력": {"rate": "정기예금이자율(소수, 예: 0.031)"}})
    남은공제 = 300_000_000
    적수합 = 0
    계산 = []
    for h in sorted(대상, key=lambda x: -x["보증금"] * x["일수"]):
        차감 = min(h["보증금"], 남은공제)
        남은공제 -= 차감
        적수 = (h["보증금"] - 차감) * h["일수"]
        적수합 += 적수
        계산.append({"주택": h["이름"], "보증금": h["보증금"], "3억_차감": 차감, "일수": h["일수"], "적수": 적수})
    전 = _floor_won(적수합, 0.6, r, div=days_in_year)
    금융 = 0 if estimated else financial_income
    산입액 = max(0, 전 - 금융)
    판단.append({"항목": "간주임대료 과세 여부", "결론": "과세 — " + 사유, "근거": "소득세법 제25조①"})
    판단.append({"항목": "금융수익 차감", "결론": "추계 — 빼지 않음(시행령 제53조④)" if estimated else f"{금융:,}원 차감(시행령 제53조③1호)",
               "근거": "소득세법 시행령 제53조③④"})
    계산식_입력, 계산식 = _주택간주임대료_계산식(계산, days_in_year, r, 금융, estimated, 적수합, 전, 산입액, 사유)
    return _ok({"과세": True, "총수입금액_산입액": 산입액, "주택_수": len(대상), "정기예금이자율": r},
               "소득세법 제25조①, 시행령 제53조③1호·④1호",
               계산={"주택별": 계산, "적수_합계": 적수합, "금융수익_차감_전": 전, "연_일수": days_in_year},
               판단=판단, 계산식_입력=계산식_입력, 계산식=계산식,
               산식=f"(보증금 − 3억, 적수 큰 주택부터)의 적수 {적수합:,} × 60% ÷ {days_in_year} × {r} = {전:,}원 − 금융수익 {금융:,}원 = {산입액:,}원")


# ── 개인 주택임대소득: 1주택 비과세·소액 비과세(~2018)·분리과세 선택(2019~) ─────────────
# 연도표 — 근거 조문과 부칙(적용 시점):
#  · 1주택 비과세 고가주택 기준(제12조2호나목 괄호): 기준시가 9억 초과 제외 → 12억 초과 제외.
#    2022.12.31. 개정(법률 제19196호, 2023.1.1. 시행) 부칙 제11조 "이 법 시행 전에 발생한 주택임대소득의 비과세기준에 관하여는
#    제12조제2호나목의 개정규정에도 불구하고 종전의 규정에 따른다" → 2022 귀속까지 9억, 2023 귀속부터 12억.
#    판정 시점: 과세기간 종료일 또는 양도일(시행령 제8조의2⑤).
#  · 총수입금액 2천만원 이하 비과세(제12조2호나목 후단): 2014.12.23. 개정 때 "2016년 12월 31일 이전에 끝나는 과세기간까지",
#    2016.12.20. 개정으로 "2018년 12월 31일 이전에 끝나는 과세기간까지" → 2014~2018 귀속 비과세(이 도구는 2016~2018).
#  · 분리과세 선택(제14조③7호, 제64조의2): 법률 제12852호(2014.12.23.) 부칙 제1조 단서·제4조 "2019년 1월 1일 이후 발생하는
#    소득분부터 적용"(2016.12.20. 개정) → 2019 귀속부터. 세율 14%, 필요경비율 50%(등록임대 60%), 다른 종합소득금액 2천만원
#    이하면 200만원(등록임대 400만원) 추가 차감 — 2019~2026 시행본 같은 문구.
#  · 등록임대주택 범위(시행령 제122조의2①): 2019 시행본은 공공지원·장기일반·단기 모두. 2020.10.7. 개정으로 아파트 매입
#    장기일반·단기는 2020.7.10. 이전 등록 신청분만, 2020.7.11. 이후 단기→장기 변경 신고분 제외(같은 조②).
#    대통령령 제31083호(2020.10.7.) 부칙: 제1조 "공포한 날부터 시행", 제2조~제5조는 양도소득세 규정만 — 제122조의2에 관한 적용례·경과조치 없음
#    (2020.10.7. 시행본 부칙 전문 대조, 2026-11-15). 소득세 납세의무는 과세기간이 끝나는 때 성립(국세기본법 제21조제2항제1호)하므로
#    2020 귀속(2020.12.31. 현재 시행본)부터 개정 문언을 적용한다. 개정 문언 자체가 2020.7.10. 이전 신청분을 등록임대주택으로 남겨 둔다.
#  · 의무임대기간(제64조의2③2호): 4년 → 10년(2020.12.29. 개정) — 부칙 제13조② "2020년 8월 18일 이후 등록을 신청하는
#    민간임대주택부터 적용", 제36조 그 전 신청분은 종전(4년). ③ 단서(자동말소 등 추징 제외)는 부칙 제13조① 2020.8.18. 이후 말소분.
_주택임대_고가기준 = {y: income_value("income_business.home_price", y) for y in rate_years("income_business.home_price")}   # 2027: 제12조2호나목 괄호(12억) 그대로


def _등록임대_판정(year: int, h: dict, nm: str) -> tuple[bool | None, str]:
    """등록임대주택(시행령 제122조의2①②) 해당 여부. (None, 사유)면 입력 확인 필요."""
    유형 = h.get("임대유형")
    if 유형 not in ("공공지원", "장기일반", "단기"):
        return None, f"{nm}: 등록임대=True면 임대유형(공공지원|장기일반|단기) 입력"
    신청일 = h.get("등록신청일")
    변경일 = h.get("단기에서_변경신고일")
    if 신청일 and _chk.to_date(f"{nm}.등록신청일", 신청일) > date(year, 12, 31):   # 0.59.1: 그 해 뒤에 등록 신청한 주택은 그 해 등록임대주택이 아님
        return None, f"{nm}: 등록신청일 {신청일}이 과세연도 {year}년 뒤 — 그 해에는 등록하지 않은 주택. 등록임대=false로 넣거나 날짜를 확인"
    if income_value("income_business.all_registered", year):
        return True, f"{유형}민간임대주택 — 2019 시행본은 공공지원·장기일반·단기 모두 등록임대주택(시행령 제122조의2①1호)"
    제한대상 = 유형 == "단기" or (유형 == "장기일반" and h.get("아파트"))
    if 제한대상 and not 신청일:
        return None, f"{nm}: {'단기' if 유형 == '단기' else '아파트 장기일반(매입)'} 임대 — 등록신청일(YYYY-MM-DD) 입력(2020.7.10. 이전 신청분만 등록임대주택)"
    늦은신청 = bool(제한대상 and income_value("income_business.late_application", date.fromisoformat(cast(str, 신청일))))  # 제한대상이면 위에서 신청일 없는 경우를 이미 돌려보냄
    늦은변경 = bool(변경일 and income_value("income_business.late_conversion", date.fromisoformat(변경일)))
    꼬리 = (" 2020 귀속: 대통령령 제31083호 부칙에 이 조 적용례·경과조치가 없어 과세기간 종료일(2020.12.31.) 시행본 적용"
            if income_value("income_business.registration_transition", year) else "")
    if 늦은신청:
        return False, f"{유형} 등록 신청 {신청일} — 2020.7.10. 이전 신청분만 등록임대주택(시행령 제122조의2①1호 나·다목)" + 꼬리
    if 늦은변경:
        return False, f"단기→장기 변경 신고 {변경일} — 2020.7.11. 이후 변경 신고분은 등록임대주택 제외(시행령 제122조의2②)" + 꼬리
    return True, f"{유형}민간임대주택 — 등록임대주택(시행령 제122조의2①1호)"


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    def excess_withdrawal_interest(borrowings: Annotated[list[dict], Field(description="차입금 목록 [{차입금?: 이름, 이자율: 연 %(차입금이 둘 이상이면 필수), 지급이자: 원, 적수: 차입금 적수(원·일), 채권자불분명_이자?: 그중 채권자불분명 차입금 이자(원), 건설자금_이자?: 그중 건설자금 이자(원), 제외_적수?: 앞 순서로 부인된 이자의 차입금 적수(원·일, 비우면 이자 비율로 계산)}]")],
                                   excess_jeoksu: Annotated[int | None, Field(description="초과인출금 적수(원·일)를 직접 계산했으면 넣는다. months와 둘 중 하나", ge=0)] = None,
                                   months: Annotated[list[dict] | None, Field(description="기간별 잔액 [{기간?: 이름, 자산: 사업용 자산 합계(원), 부채: 부채 합계(원), 충당금준비금?: 부채에 포함된 필요경비 산입 충당금·준비금(원), 일수: 그 잔액이 유지된 일수}] — 초과인출금이 있는 달만 넣어도 된다")] = None) -> dict:
        """Sole proprietor: non-deductible interest on liabilities exceeding business assets (초과인출금 지급이자 필요경비불산입).
    초과인출금 지급이자 필요경비불산입 — 개인사업자의 부채 합계가 사업용 자산 합계를 넘는 금액(초과인출금)에 상당하는 지급이자를, 이자율이 높은 차입금부터 채워 계산한다(소득세법 제33조제1항제5호, 시행령 제61조제1항제2호·제78조의2, 시행규칙 제27조). 언제: 개인사업자 장부에서 부채가 사업용 자산보다 많은 기간이 있을 때, 지급이자 중 필요경비에 넣지 못하는 금액을 정할 때. 이자율이 다른 차입금이 섞여 있거나 채권자불분명 차입금 이자가 함께 있으면 손으로 계산하지 말고 이 도구를 쓴다.
    입력: 차입금별 이자율·지급이자·차입금 적수 → borrowings, 초과인출금 적수 → excess_jeoksu 또는 기간별 자산·부채·충당금·일수 → months.
    계산: 초과인출금 = 부채(필요경비에 산입한 충당금·준비금 제외) − 사업용 자산. 채권자불분명·건설자금 이자와 그 차입금 적수를 먼저 뺀다(시행령 제78조의2제1항). 초과인출금 적수(차입금 적수 한도, 시행규칙 제27조제2항)를 높은 이자율 차입금 적수부터 채우고(시행령 제78조의2제2항), 차입금별로 지급이자 × 배분된 적수 ÷ 차입금 적수를 더한다. 원 미만은 합계에서 한 번 절사.
    결과: 필요경비불산입액, 계산(초과인출금 적수, 이자율별 배분·금액, 기간별 초과인출금), 판단·근거·주의·산식. 2016~2026 과세기간 산식 같음.
    범위 밖: 사업용 자산·부채 해당 여부, 채권자불분명·건설자금 해당 여부(입력 그대로 씀), 업무무관 지급이자(시행령 제78조제3호), 공동사업 출자를 위한 차입금 이자, 법인(nonbusiness_interest_disallowance)."""
        r = EXW.excess_withdrawal_interest(borrowings, excess_jeoksu, months)
        if "error" in r:
            return r
        return _ok(r["결과"], r["근거"], 계산=r["계산"], 판단=r["판단"], 주의=r["주의"], 산식=r["산식"])

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=_RENT_2027[1:2] + _RENT_2027[3:5])
    def housing_deemed_rent_income(
        year: YEAR_TO_2027,
        houses: Annotated[list, Field(description=(
            "소유 주택 전부 [{이름?, 기준시가(원), 면적?(㎡, 주거 전용 — 소형주택 판정용, 모르면 생략하면 소형 아님으로 봄), 보증금(원, 임대 안 하면 0), 일수?(보증금 받은 일수, 기본 그 해 일수)}] — "
            "임대하지 않는 주택도 주택 수 판정에 넣는다(부부 합산 등 주택 수 계산은 시행령 제8조의2 — 합산한 목록을 넣을 것)"))],
        financial_income: Annotated[int, Field(description="임대사업 부분에서 생긴 수입이자·할인료·배당금(장부로 보증금 운용이 확인되는 것, 원). 추계면 무시", ge=0)] = 0,
        estimated: Annotated[bool, Field(description="추계신고·결정이면 True — 금융수익을 빼지 않음(시행령 제53조제4항)")] = False,
        rate: Annotated[float | None, Field(description="정기예금이자율(소수). 생략 시 연도표(소득세법 시행규칙 제23조제1항 2016~2026 시행본 — 개정된 해의 귀속분 전체에 적용). 2027년 귀속은 공포 전이라 간주임대료가 생기면 필수")] = None,
    ) -> dict:
        """Housing deemed rent on lease deposits as individual business income (주택 간주임대료).
    주택 임대 보증금 간주임대료 — 개인 사업소득 총수입금액 산입액(소득세법 제25조제1항, 시행령 제53조제3항·제4항).
    언제: 개인이 주택을 전세·보증금으로 임대할 때 종합소득세(사업소득) 간주임대료를 계산한다. 부가가치세 간주임대료는 vat_deemed_rent, 법인은 corporate_deemed_rent_income.
    입력: 귀속연도 → year, 소유 주택 전부(기준시가·면적·보증금·일수) → houses, 임대 금융수익 → financial_income, 추계 여부 → estimated, 정기예금이자율 → rate(생략 시 연도표).
    판정(연도별): 3주택 이상 + 보증금 합계 3억 초과(전 기간) / 2026~: 2주택(기준시가 12억 이하 주택은 주택 수 제외) + 보증금 합계 12억 초과.
      소형주택(면적·기준시가 기준 이하)은 주택 수에서 뺀다 — 2016 85㎡·3억, 2017~2018 60㎡·3억, 2019~2027 40㎡·2억.
      2027년 귀속: 과세 요건에 들지 않으면 그대로 답하고, 간주임대료가 생기면 정기예금이자율(rate)을 넣어야 계산(2027년 이자율 공포 전).
    산식: (보증금 − 3억, 적수가 큰 주택부터 차감)의 적수 × 60% × 1/365(윤년 366) × 정기예금이자율 − 금융수익(추계면 빼지 않음). 0보다 작으면 0.
    결과: 과세 여부·주택 수(제외 사유)·총수입금액 산입액·주택별 적수·근거."""
        return _주택간주임대료(year, houses, financial_income, estimated, rate)

    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=_RENT_2027)
    def housing_rental_income(
        year: YEAR_TO_2027,
        houses: Annotated[list, Field(description=(
            "본인과 배우자가 소유한 주택 전부(주택 수는 부부 합산, 시행령 제8조의2제3항제4호) — "
            "[{이름?, 소유자?('본인'|'배우자', 기본 본인), 소재?('국내'|'국외', 기본 국내), 기준시가(원, 국내 주택), 면적?(㎡, 주거 전용 — 보증금 있으면 필요), "
            "월세?(그 해 본인 귀속 월세·사용료 합계, 원), 보증금?(원), 일수?(보증금 받은 일수), "
            "등록임대?(bool), 임대유형?('공공지원'|'장기일반'|'단기'), 아파트?(bool), 등록신청일?(YYYY-MM-DD), 등록_월수?(그 해 등록임대로 임대한 월수 1~12, 기본 12), "
            "단기에서_변경신고일?(YYYY-MM-DD), 공동소유?(bool), 주택수_산입?(공동소유일 때 본인 주택 수에 넣는지 bool), 겸용?(bool)}]"))],
        other_income_amount: Annotated[int | None, Field(description="분리과세 주택임대소득을 뺀 그 해 종합소득금액(원) — 2019~ 분리과세 추가 차감(200만·400만) 요건 판정용", ge=0)] = None,
        other_taxable_base: Annotated[int | None, Field(description="종합과세 비교용: 주택임대소득을 뺀 종합소득 과세표준(원)", ge=0)] = None,
        comprehensive_rental_income: Annotated[int | None, Field(description="종합과세 비교용: 종합과세할 때의 주택임대 사업소득금액(장부 또는 추계, 원)", ge=0)] = None,
        financial_income: Annotated[int, Field(description="간주임대료에서 뺄 임대사업 금융수익(원, 시행령 제53조제3항)", ge=0)] = 0,
        estimated: Annotated[bool, Field(description="추계신고·결정이면 True — 간주임대료에서 금융수익을 빼지 않음")] = False,
        rate: Annotated[float | None, Field(description="간주임대료 정기예금이자율(소수). 생략 시 연도표")] = None,
    ) -> dict:
        """Individual housing rental income taxation: exemption and separate taxation (주택임대소득).
    개인 주택임대소득 과세 판정 — 1주택 비과세, 총수입금액 2천만원 이하 비과세(~2018)·분리과세 선택(2019~), 분리과세 세액과 종합과세 참고값(소득세법 제12조2호나목, 제14조제3항제7호, 제64조의2).
    언제: 개인이 주택을 월세·전세로 임대할 때 과세 여부와 분리과세(14%) 세액을 구하고, 분리과세와 종합과세 중 무엇을 고를지 비교한다. 간주임대료만 필요하면 housing_deemed_rent_income.
    입력: 귀속연도 → year(2016~2027 — 2027은 간주임대료가 생기면 rate 필요), 부부 합산 소유 주택 전부(월세·보증금·기준시가·등록임대 여부) → houses, 다른 종합소득금액 → other_income_amount(2019~ 분리과세 계산 시 필요),
          종합과세 비교용 다른 과세표준 → other_taxable_base, 종합과세 시 주택임대 소득금액 → comprehensive_rental_income, 간주임대료 금융수익·추계·이자율 → financial_income·estimated·rate.
    판정(연도별): 주택 수 1개(부부 합산·국외 포함)이고 국내·기준시가 기준 이하면 전액 비과세 — 기준 2016~2022 9억, 2023~ 12억(2022.12.31. 개정 부칙 제11조).
      총수입금액(월세 + 간주임대료, 시행령 제8조의2제6항) 2천만원 이하: 2016~2018 비과세 / 2019~ 분리과세 선택 가능. 초과면 종합과세.
    분리과세 산식: (총수입금액 − 필요경비 50%, 등록임대 60% − 다른 종합소득금액 2천만원 이하면 200만원, 등록임대 400만원 — 섞이면 수입금액 비율 안분) × 14%.
      등록임대: 2019 공공지원·장기일반·단기 / 2020~ 아파트 매입 장기일반·단기는 2020.7.10. 이전 등록 신청분만(대통령령 제31083호, 2020.10.7. 시행). 의무임대기간 4년, 2020.8.18. 이후 등록 신청분 10년.
    지원하지 않음(입력 확인 필요로 멈춤): 겸용주택 주택 부분 판정(제8조의2제4항), 공동소유 주택의 주택 수 판정(제8조의2제3항제2호 — 주택수_산입을 직접 입력하면 계산),
      국외주택 보증금 간주임대료, 조특법 제96조 소형주택 임대 감면, 비거주자(2027년 발생분부터 1주택 비과세는 거주자만), 2016 전·2028 이후 연도.
    결과: 과세 여부·구분(비과세|분리과세 선택 가능|종합과세)·주택 수·총수입금액(월세·간주임대료)·분리과세 세액·종합과세 참고 세액·의무임대기간·근거."""
        return _housing_rental_income_impl(year, houses, other_income_amount, other_taxable_base, comprehensive_rental_income, financial_income, estimated, rate)

    # ── 결손금·이월결손금 공제(소득세법 제45조) ──────────────────────────────────────
    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=["소득세법 제45조 — 제3항제2호에 '주거용 건물 임대업은 제외'를 명시하고 제6항 인용을 고침(법률 제22151호). 주거용 건물 임대업 결손금을 사업 결손금처럼 다루는 이 계산은 그대로(대조일 " + _V27.VERIFIED_ON_TEXT + ")"])
    def income_loss_offset(
        year: YEAR_TO_2027,
        incomes: Annotated[dict, Field(description=(
            "{부동산임대, 주거용임대, 근로, 연금, 기타, 이자, 배당} — 각 소득금액(원), 음수=결손금. "
            "부동산임대 = 주거용 건물 임대업을 뺀 부동산임대업(결손금은 부동산임대 소득에서만 공제, 제45조제2항). "
            "주거용임대 = 주거용 건물 임대업(결손금도 다른 종합소득에서 공제, 제45조제2항 단서) — 임대 결손금은 주거용분을 꼭 나눠 넣는다. "
            "사업소득은 business로 입력(사업소득은 incomes['사업']으로 넣지 않음)."
        ))],
        carryforwards: Annotated[list | None, Field(description=(
            "[{year, kind, amount}] — 이월결손금 목록. kind: '사업'|'부동산임대'. "
            "예: [{\"year\":2022, \"kind\":\"사업\", \"amount\":10000000}]"
        ))] = None,
        estimated: Annotated[bool, Field(description="추계 과세 여부(True면 그 연도에는 이월결손금을 공제하지 않고 소멸 없이 다음 연도로 넘김, 제45조제4항)")] = False,
        financial_flat_rate: Annotated[int, Field(description="이자·배당 중 원천징수세율 적용분 합계(원, 이자에서 먼저 차감)")] = 0,
        business: Annotated[dict | None, Field(description=(
            "{book_income, adjustments} — 사업소득 계산용. book_income: 장부상 사업 손익(원, 손실은 음수). "
            "adjustments: [{kind, amount}]. kind: 사업주_본인_급여·가사관련경비·기타_가산·기타_차감. "
            "예: {\"book_income\":-90000000, \"adjustments\":[{\"kind\":\"사업주_본인_급여\",\"amount\":30000000}]}"
        ))] = None,
        history: Annotated[list | None, Field(description=(
            "[{year, incomes, business?, financial_flat_rate?, estimated?}] — 대상 연도보다 앞선 연도들. "
            "year 오름차순으로 계산 후 이월결손금을 다음 연도로 넘김. "
            "history와 carryforwards 중 하나만 사용. "
            "예: [{\"year\":2022, \"incomes\":{\"근로\":15000000}, \"business\":{\"book_income\":-30000000, \"adjustments\":[]}}]"
        ))] = None,
    ) -> dict:
        """Global income after loss offset and loss carryforward deduction (결손금 공제).
    결손금·이월결손금 공제 후 종합소득금액. 언제: 사업소득 결손금이나 이월결손금을 다른 종합소득에서 공제할 때.
    입력: 귀속연도 → year, 소득 목록 → incomes(사업소득 제외), 이월결손금 → carryforwards(선택),
          추계 여부 → estimated, 금융소득 분리과세분 → financial_flat_rate, 사업소득 상세 → business(선택),
          이전 연도 이력 → history(선택, carryforwards와 상호 배제).
    결과: 공제 후 소득금액·종합소득금액·이월결손금(다음 연도)·공제 내역·소멸·이력_계산·근거."""
        # 결손금은 사업소득(부동산임대 포함)에서만 생김(소득세법 제45조제1항) — 근로·연금·기타·이자·배당 소득금액은 음수가 될 수 없음
        _src = [("", incomes)] + [(f"history[{_i}].", _h.get("incomes")) for _i, _h in _rows(history)]
        _e = _neg_err(("financial_flat_rate", financial_flat_rate, "원천징수세율 적용 이자·배당 합계"),
                      *[(f"{_p}incomes.{_k}", (_inc or {}).get(_k), f"{_k}소득금액(결손금은 사업소득에서만 생김, 소득세법 제45조제1항)")
                        for _p, _inc in _src if isinstance(_inc, dict) for _k in ("근로", "연금", "기타", "이자", "배당")])
        if _e:
            return _e
        return K.income_loss_offset(year=year, incomes=incomes, carryforwards=carryforwards,
                                    estimated=estimated, financial_flat_rate=financial_flat_rate,
                                    business=business, history=history)
