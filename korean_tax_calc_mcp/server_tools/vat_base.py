"""부가가치세 임대료 과세표준과 매입세액 공제 여부를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from datetime import date
from typing import Annotated, Literal

from pydantic import Field

from ..engine import calc_vat as V, verified2027 as _V27, inputs as _chk

from ._common import CALC, WON, _neg_err, _ok
from ._year_rules import _VAT_RENT_2027, _dates_2027


def register(mcp, _guard):
    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("부가가치세법", "제29조제10항(부동산임대용역의 공급가액)"), _V27.no_pending("부가가치세법 시행령", "제65조"), _VAT_RENT_2027])
    def vat_deemed_rent(deposit: WON, days: Annotated[int, Field(description="과세기간 중 임대 일수(1~184)")],
                        period: Annotated[str, Field(description="과세기간('YYYY-1' 또는 'YYYY-2', 정기예금이자율 연도표 기준)")],
                        rate: Annotated[float | None, Field(description="적용 이자율(소수, 예 0.015 = 1.5%). 생략 시 연도표")]=None) -> dict:
        """VAT deemed rent on lease deposits (deposit x interest rate x days) (간주임대료).
    간주임대료(보증금 × 정기예금이자율 × 일수/연일수, 윤년이면 연수 366). 언제: 상가·오피스텔 등 임대 보증금을 받을 때 부가가치세 간주임대료를 계산한다.
입력: 보증금(원) → deposit, 과세기간 중 임대 일수(1~184) → days, 과세기간('YYYY-1' 또는 'YYYY-2') → period, 적용 이자율(소수, 생략 시 연도표) → rate.
결과: 간주임대료·적용_이자율, 근거(부가가치세법 시행령 제65조). VAT deemed rent on lease deposits."""
        if period:
            y, h = V._period(period)
            if len(str(period).strip()) < 10:   # 'YYYY-1'·'YYYY-2'면 그 과세기간 일수까지(제1기 181·182일, 제2기 184일)
                _chk.int_range("days", days, 1, (date(y, 7, 1) - date(y, 1, 1)).days if h == 1 else 184, f"{y}년 제{h}기 임대 일수 ")
        _chk.int_range("days", days, 1, 184, "과세기간 중 임대 일수 ")
        결과 = V.deemed_rent(deposit, days, period=period, rate=rate)
        적용이자율 = rate if rate is not None else V._deemed_rent_rate(V._period(period)[0]) if period else 0.031
        return _ok({"간주임대료": 결과, "적용_이자율": 적용이자율}, "부가가치세법 시행령 제65조")

    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("부가가치세법", "제26조제1항제12호(주택과 부수토지 임대 면세)·제29조제10항"), _V27.no_pending("부가가치세법 시행령", "제41조·제65조"), _VAT_RENT_2027])
    def vat_housing_land_rent_split(
        period: Annotated[str, Field(description="공급분 과세기간(YYYY-1·YYYY-2) 또는 그 기간의 공급일(YYYY-MM-DD)")],
        housing_area: Annotated[float, Field(description="상시주거용 주택 연면적(㎡, 지하층·지상층 주차용·주민공동시설 제외)")],
        footprint_area: Annotated[float, Field(description="전체 건물 정착면적(㎡)")],
        total_land_area: Annotated[float, Field(description="전체 임대 토지 면적(㎡)")],
        land_value: Annotated[int, Field(description="토지 안분 가액(원, 신고기간 종료일 현재 기준시가)")],
        building_value: Annotated[int, Field(description="건물 안분 가액(원, 신고기간 종료일 현재 기준시가)")],
        days: Annotated[int, Field(description="신고기간 중 임대 일수(1~184일, 해당 과세기간 일수 이내)")],
        urban_area: Annotated[bool, Field(description="도시지역이면 true(5배), 도시지역 밖이면 false(10배)")] = True,
        commercial_area: Annotated[float, Field(description="함께 설치된 과세 사업용 건물 면적(㎡)")] = 0.0,
        housing_footprint_area: Annotated[float | None, Field(description="주택 정착면적(㎡). 겸용주택 구분 과세 시 생략하면 연면적 비율로 안분")] = None,
        value_basis: Annotated[Literal["감정평가가액", "기준시가", "장부가액", "취득가액"], Field(description="입력한 가액의 기준명")] = "기준시가",
        mode: Annotated[Literal["일괄임대", "분리임대"], Field(description="임대료·보증금이 통합 약정인지 계약별 별도 약정인지")] = "일괄임대",
        rent: Annotated[int, Field(description="일괄임대의 해당 신고기간 임대료 합계(부가세 제외 원)")] = 0,
        deposit: Annotated[int, Field(description="일괄임대 보증금(원)")] = 0,
        housing_rent: Annotated[int, Field(description="분리임대의 주택 임대료(부가세 제외 원)")] = 0,
        housing_deposit: Annotated[int, Field(description="분리임대의 주택 보증금(원)")] = 0,
        commercial_rent: Annotated[int, Field(description="분리임대의 상가 임대료(부가세 제외 원)")] = 0,
        commercial_deposit: Annotated[int, Field(description="분리임대의 상가 보증금(원)")] = 0,
        commercial_direct_fee: Annotated[int, Field(description="상가 전용 청소비·관리비 등 전액 과세 요금(부가세 제외 원)")] = 0,
        rate: Annotated[float | str | None, Field(description="정기예금이자율(예: 0.015). 생략 시 연도표")] = None,
    ) -> dict:
        """VAT apportionment for residential and commercial rent and lease deposits (주택 부수토지 임대료 안분).
    언제: 주택 부수토지가 면세 면적을 넘거나 주택과 상가가 섞인 겸용주택의 임대료·보증금을 과세와 면세로 안분할 때 사용한다.
    입력: 과세기간 또는 공급일, 건물·토지 면적, 안분 가액, 기간 임대 일수, 약정별 임대료·보증금.
    결과: 과세표준, 건물·토지별 과세공급가액, 상가 계약 전액과세 공급가액, 면세공급가액, 부가가치세.
    범위: 2016~2026년 상시주거용 주택, 일정 면적·보증금. 토지임대부 분양주택 특례는 별도 검토.
    """
        negative = _neg_err(*(
            (name, value, "임대 금액") for name, value in (
                ("rent", rent), ("deposit", deposit), ("housing_rent", housing_rent),
                ("housing_deposit", housing_deposit), ("commercial_rent", commercial_rent),
                ("commercial_deposit", commercial_deposit), ("commercial_direct_fee", commercial_direct_fee),
            )
        ))
        if negative:
            return {**negative, "필요 입력": [problem.split("=", 1)[0] for problem in negative["문제"]]}
        result = V.housing_land_rent_split(
            period=period, housing_area=housing_area, footprint_area=footprint_area, total_land_area=total_land_area,
            land_value=land_value, building_value=building_value, days=days, urban_area=urban_area,
            commercial_area=commercial_area, housing_footprint_area=housing_footprint_area, value_basis=value_basis,
            mode=mode, rent=rent, deposit=deposit, housing_rent=housing_rent, housing_deposit=housing_deposit,
            commercial_rent=commercial_rent, commercial_deposit=commercial_deposit,
            commercial_direct_fee=commercial_direct_fee, rate=rate,
        )
        if "error" in result:
            return result
        return _ok(result["결과"], result["근거"], 계산=result["계산"], 판단=result["판단"],
                   산식=result["산식"], 주의=result["주의"], 한계=result["한계"])

    @mcp.tool(annotations=CALC)
    @_guard
    @_dates_2027([_V27.same("부가가치세법", "제38조·제39조(매입세액 공제·불공제)·제46조제3항"), _V27.no_pending("부가가치세법 시행령", "제74조·제75조·제88조")])
    def vat_input_tax_deduction(period: Annotated[str, Field(description="과세기간('YYYY-1' 또는 'YYYY-2')")],
                                filing: Annotated[Literal["예정", "확정"], Field(description="예정신고 또는 확정신고")],
                                items: Annotated[list, Field(description="[{항목, 증빙, 공급가액?|공급대가?, 성격, 공급자?, 공급시기?, 발급일?, 실제공급가액?, 폐업일?}] — 폐업일(YYYY-MM-DD)은 폐업한 과세기간의 매입에만: 늦게 받은 세금계산서의 확정신고기한을 폐업일이 속한 달의 다음 달 25일로 봄. 공급시기 전에 발급받은 세금계산서는 공급시기가 발급일부터 6개월 이내일 때만 공제(시행령 제75조8호)")]) -> dict:
        """VAT input tax deduction: deductible vs non-deductible items (매입세액 공제).
    매입세액 공제 판정(부가가치세법 제38조·제39조·제46조, 시행령 제75조). 언제: 부가가치세 신고에서 매입세액 중 공제·불공제 금액을 항목별로 판정할 때.
    입력: period=과세기간('YYYY-1'|'YYYY-2'), filing='예정'|'확정', items=[{항목, 증빙, 공급가액?|공급대가?, 성격, 공급자?, 공급시기?, 발급일?, 실제공급가액?, 폐업일?}].
      증빙: '세금계산서'|'신용카드'|'현금영수증'|'영수증'.
      성격: '일반'|'접대'|'비영업용승용차'|'토지관련'|'면세사업'|'사업무관'.
      공급자: '일반과세자'(기본)|'간이과세자_세금계산서'|'간이과세자_영수증'.
      공급가액·공급대가 중 하나 이상 필요. 공급가액만 있으면 ×10%, 공급대가만 있으면 ×10/110.
      실제공급가액이 있으면 필요적 기재사항 착오로 실제분 공제(영 제75조2호).
    결과: {결과: {공제매입세액, 불공제매입세액}, 계산: {항목별: [{항목, 세액, 공제세액, 불공제사유?}], 판단: [{항목, 결론, 근거}]}}.
    판단 순서: (1)성격별 불공제(접대·비영업용승용차·토지관련·면세사업·사업무관) → (2)증빙 '영수증' → (3)신용카드·현금영수증 + 간이과세자_영수증 → (4)세금계산서 발급시기(지연수취 가산세) → (5)실제공급가액(착오 기재).
    확정신고기한 뒤 발급분(영 제75조7호)은 공급시기별로 다름 — 2019.2.11.까지 공급분은 불공제(7호 없음), 2019.2.12.~2022.2.14. 공급분은 6개월 이내, 2022.2.15. 이후 공급분은 1년 이내 발급분만 공제로 세되 수정신고·경정청구 또는 결정·경정이 있는 경우에 한한다는 주의를 붙인다.
    간이과세자가 발급한 신용카드매출전표·현금영수증(공급자 '간이과세자_세금계산서')은 2021.7.1. 이후 공급분부터 공제, 2021.6.30.까지 공급분은 불공제(공급시기가 없으면 과세기간으로 판단: 2021년 제1기까지 불공제)."""
        r = V.vat_input_tax_deduction(period, filing, items)
        if "error" in r:
            return r
        calc = r.pop("계산", None)
        판단 = r.pop("판단", None)
        주의 = r.pop("주의", None)
        if calc and "판단" in calc:
            calc = {k: v for k, v in calc.items() if k != "판단"}
        return _ok(r, "부가가치세법 제38조·제39조·제46조, 시행령 제75조", 계산=calc, 판단=판단, **({"주의": 주의} if 주의 else {}))
