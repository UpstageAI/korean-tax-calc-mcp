"""청산소득과 세무조정 후 각 사업연도 소득을 계산한다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from typing import Annotated

from pydantic import Field

from .. import vocab
from ..tools_adjustments import income_adjustment_total_impl as _income_adjustment_total_impl
from ..tools_cit import liquidation_income_impl as _liquidation_income_impl

from ._common import CALC, WON


_소득처분_허용 = ("유보", "△유보", "상여", "배당", "기타소득", "기타사외유출", "기타", "임시유보", "출자의 증가", "이전소득 배당")
# 국조령 제22조~제25조에 따른 처분(별지 제15호서식 작성방법 3.) — 임시유보·이전소득 배당은 익금산입에만, 출자의 증가는 익금·손금 모두
_소득처분_가산만 = ("임시유보", "이전소득 배당")
_소득처분_별칭 = {"출자의증가": "출자의 증가", "출자 증가": "출자의 증가", "이전소득배당": "이전소득 배당", "대표자상여": "상여", "인정상여": "상여", "사내유보": "유보", "-유보": "△유보", "(-)유보": "△유보", "유보(-)": "△유보", "(△)유보": "△유보"}
_조정_방향 = {"익금산입": "가산", "손금불산입": "가산", "손금산입": "차감", "익금불산입": "차감"}
# 흔히 쓰는 다른 이름·다른 세무조정 도구가 내는 구분 → 사전 종류
_세무조정_종류_별칭 = {
    "법인세": "법인세비용", "법인세등": "법인세비용", "국세환급가산금": "환급금이자", "지방세환급가산금": "환급금이자",
    "자기주식처분이익": "자기주식처분이익(자본잉여금)", "미수이자": "미수이자(원천징수대상)", "재산세": "사업용 재산세",
    "접대비 한도초과": "기업업무추진비 한도초과", "벌금": "벌금·과태료·가산세", "과태료": "벌금·과태료·가산세", "가산세": "벌금·과태료·가산세",
    "기업업무추진비 한도초과액": "기업업무추진비 한도초과", "접대비 한도초과액": "기업업무추진비 한도초과",
    "상각부인액": "감가상각비 한도초과", "감가상각비 상각부인액": "감가상각비 한도초과", "감가상각비 한도초과액": "감가상각비 한도초과",
    "부인 대손": "대손금 부인", "대손금 부인(비망가액)": "대손금 부인", "대손충당금 한도초과액": "대손충당금 한도초과",
    "퇴직급여충당금 한도초과액": "퇴직급여충당금 한도초과", "퇴직연금충당금 한도초과액": "퇴직연금충당금 한도초과",
    "Gross-up": "간접외국납부세액 익금산입(Gross-up)", "간접외국납부세액": "간접외국납부세액 익금산입(Gross-up)",
    "간주익금": "임대보증금 간주익금", "임대보증금 등 간주익금": "임대보증금 간주익금",
    "인정이자": "가지급금 인정이자", "가지급금인정이자": "가지급금 인정이자", "기부금 한도초과액": "기부금 한도초과",
}


def _조정_근거(it: dict, 항목명: str, kd: dict | None, 조정_입력) -> str:
    """세무조정 항목의 근거: 항목에 준 '근거'(앞 도구 결과의 근거) → 사전 종류의 근거 → 항목 이름으로 정한 조문 → 근거 미지정 안내."""
    g = it.get("근거")
    if isinstance(g, str) and g.strip():
        return g.strip()
    if kd is not None and kd.get("근거"):
        return kd["근거"]
    by_name = vocab.income_adjustment_basis_by_name(str(항목명))
    if by_name:
        return f"{by_name}(항목 이름 기준)"
    if kd is not None:
        return "근거 미지정 — 항목에 '근거'(앞 도구 결과의 근거 조문)를 주면 그대로 표시"
    return "입력 조정 기준" if 조정_입력 else "입력 방향 기준"


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    def liquidation_income(
        assets_realized: Annotated[int | list, Field(description="환가 총액(원) 또는 [{항목, 금액(원)}]")],
        liabilities_paid: WON,
        capital: WON,
        surplus: WON,
        yubo: Annotated[int, Field(description="세무상 유보 잔액(원, △유보는 음수)", ge=None)] = 0,
        carryforward_loss: Annotated[int, Field(description="세무상 이월결손금 잔액(원)", ge=0)] = 0,
        capitalized_surplus_2y: Annotated[int, Field(description="해산등기일 전 2년 이내 자본금에 전입한 잉여금(원)", ge=0)] = 0,
        refund_tax: Annotated[int, Field(description="해산등기일 현재 환급될 법인세(원)", ge=0)] = 0,
    ) -> dict:
        """Corporate liquidation income on dissolution (청산소득금액).
    청산소득금액(법인세법 제79조). 언제: 법인이 해산·청산할 때 청산소득금액을 계산한다.
입력: 환가 총액(원) 또는 [{항목, 금액}] → assets_realized, 부채 상환액(원) → liabilities_paid, 자본금(원) → capital, 자본잉여금+이익잉여금(원) → surplus, 세무상 유보 잔액(원, △유보는 음수) → yubo, 이월결손금 잔액(원) → carryforward_loss, 2년 이내 자본전입 잉여금(원) → capitalized_surplus_2y, 환급 법인세(원) → refund_tax.
결과: 청산소득금액·계산(잔여재산가액·자기자본총액·결손금_상계·자본금·잉여금)·판단, 근거(법인세법 제79조)."""
        return _liquidation_income_impl(assets_realized, liabilities_paid, capital, surplus, yubo, carryforward_loss, capitalized_surplus_2y, refund_tax)

    @mcp.tool(annotations=CALC)
    @_guard
    def income_adjustment_total(
        net_income: Annotated[int, Field(description="당기순이익(원, 당기순손실이면 음수)")],
        items: Annotated[list, Field(description="[{항목(이름), 종류, 금액(원, 0 이상), 조정?('익금산입'|'손금불산입'|'손금산입'|'익금불산입'), 방향?('가산'|'차감'|'없음'), 소득처분?('유보'|'△유보'|'상여'|'배당'|'기타소득'|'기타사외유출'|'기타'|'임시유보'|'출자의 증가'|'이전소득 배당')}] — "
                                                     "종류: 법인세비용·법인지방소득세·벌금·과태료·가산세·환급금이자·자기주식처분이익(자본잉여금)·미수이자(원천징수대상)·비지정기부금·기업업무추진비 한도초과·감가상각비 한도초과·업무무관 지급이자·수입배당금 익금불산입·이월결손금 보전 자산수증이익·사업용 재산세·기부금 한도초과·"
                                                     "대손금 부인·대손충당금 한도초과·퇴직급여충당금 한도초과·퇴직연금충당금 한도초과·간접외국납부세액 익금산입(Gross-up)·임대보증금 간주익금·가지급금 인정이자(소득처분 필수)·"
                                                     "기업업무추진비 적격증빙 미수취·채권자불분명 사채이자(소득처분 필수)·업무무관자산 비용·미지급기부금·한도초과(소득처분 필수) "
                                                     "(별칭: 법인세·국세환급가산금·재산세·기업업무추진비 한도초과액·상각부인액·인정이자·간주익금·Gross-up 등). "
                                                     "다른 세무조정 도구의 세무조정 항목 {구분, 조정, 금액, 소득처분}을 그대로 넣어도 됨. 사전에 없으면 조정 또는 방향을 주면 됨. "
                                                     "근거?: 그 항목의 근거 조문(앞 도구 결과의 근거) — 주면 판단 근거에 그대로, 없으면 종류·항목 이름으로 정함")],
        donation_excess: Annotated[int, Field(description="기부금 한도초과액(원), 차가감 이후 가산", ge=0)] = 0,
        donation_carryover_deduction: Annotated[int, Field(description="기부금 한도초과 이월액 손금산입(원)", ge=0)] = 0,
    ) -> dict:
        """Corporate adjusted taxable income from net income plus and minus tax adjustments (차가감소득금액).
    차가감소득금액 집계(법인세 과세표준 및 세액조정계산서). 언제: 당기순이익에서 세법상 익금산입·손금산입을 가감해 차가감소득금액과 각 사업연도소득금액을 구할 때.
입력: 당기순이익(원, 손실은 음수) → net_income, 조정 항목 목록 [{항목, 종류, 금액, 조정, 방향, 소득처분}] → items(다른 세무조정 도구의 세무조정 항목을 그대로 넣어도 됨), 기부금 한도초과액(원) → donation_excess, 기부금 한도초과 이월액 손금산입(원) → donation_carryover_deduction.
결과: 차가감소득금액·각사업연도소득금액·익금산입_손금불산입·손금산입_익금불산입·세무조정({구분, 조정(익금산입·손금불산입·손금산입·익금불산입), 금액, 소득처분}), 판단, 근거(법인세법 제18·19·21·23·24·25·28조 등). 소득처분은 유보·△유보·상여·배당·기타소득·기타사외유출·기타와, 국외특수관계인 거래의 정상가격 조정에 쓰는 임시유보·출자의 증가·이전소득 배당(국제조세조정에 관한 법률 시행령 제22조~제25조)만 받음."""
        return _income_adjustment_total_impl(net_income, items, donation_excess, donation_carryover_deduction)
