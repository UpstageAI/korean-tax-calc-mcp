"""부동산 공시가격·기준시가와 부동산·차량 지방세를 다룬다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from typing import Annotated, Literal

from mcp.types import ToolAnnotations
from pydantic import Field

from ..engine import (
    calc_building as BL,
    calc_official_price as OP,
    calc_property_tax as PT,
    calc_registration_license as RL,
    calc_vehicle_acquisition as VA,
    calc_vehicle_tax as VT,
    inputs as _chk,
)

from ._common import CALC


def register(mcp, _guard):
    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True))
    @_guard
    def official_property_price(address: Annotated[str, Field(description="지번 주소 또는 도로명 주소(예: '서울특별시 강남구 역삼동 737', '서울 강남구 테헤란로 7길 22'). pnu를 알면 생략")] = "",
                                pnu: Annotated[str, Field(description="필지번호 19자리(법정동코드 10 + 산 여부 1 + 본번 4 + 부번 4)를 알면 직접")] = "",
                                kind: Annotated[str, Field(description="토지|아파트(공동주택)|단독주택 — 평소 말(땅·대지·연립·다세대·다가구)도 됨")] = "토지",
                                year: Annotated[int | None, Field(description="공시 기준연도(1월 1일 기준). 비우면 조회되는 최신 연도. 평가기준일이 그 해 공시 전이면 전년도를 넣음", ge=1990, le=2030)] = None,
                                area_m2: Annotated[float | None, Field(description="토지만: 면적(㎡) — 주면 공시지가 × 면적 총액을 계산", ge=0)] = None,
                                dong: Annotated[str, Field(description="아파트만: 동(예: '101')")] = "",
                                ho: Annotated[str, Field(description="아파트만: 호(예: '1203')")] = "") -> dict:
        """Real estate officially announced price lookup: land, apartment and house prices (공시가격).
    부동산 공시가격 조회 — 주소(또는 PNU)로 개별공시지가(토지, 원/㎡)·공동주택가격(아파트, 세대별)·개별주택가격(단독)을 국토교통부 국가공간정보(브이월드)에서 가져온다. 상속·증여 보충적 평가(상증법 제61조제1항)와 양도세 기준시가(소득세법 제99조제1항제1호)에 쓰는 값.
    언제: 비상장주식 평가(unlisted_stock_valuation의 assets 기준시가), 상속·증여재산 평가(inheritance_gift_valuation의 supplementary_value), 양도세 기준시가가 필요할 때. 시가(매매·감정 사례)가 있으면 시가가 우선(법 제60조) — 이 도구는 공시가격만.
    입력: 주소 → address(또는 pnu), 종류 → kind, 기준연도 → year, 토지 면적 → area_m2, 아파트 동·호 → dong·ho.
    주의: 이 도구는 외부(브이월드)로 주소·PNU·연도를 보냄. 인증키 VWORLD_KEY가 필요(vworld.kr 오픈API 인증키, 국가중점API 포함) — 없으면 안내와 직접 입력 대안을 돌려줌.
    결과: 기준연도·공시가격(토지는 ㎡당과 총액), 연도별 목록, 판단(필지 확인·평가 사용법·기준일), 근거."""
        return OP.official_price(address=address, pnu=pnu, kind=kind, year=year, area_m2=area_m2, dong=dong, ho=ho)

    @mcp.tool(annotations=CALC)
    @_guard
    def residential_property_tax(
        year: Annotated[int, Field(description="6월 1일 기준 과세연도(2021~2029)")],
        official_price: Annotated[int, Field(description="해당 주택 전체 공시가격(원), official_property_price로 조회 가능", gt=0)],
        one_household_one_home: Annotated[bool, Field(description="과세기준일 현재 시행령 제110조의2에 따른 1세대 1주택 여부(9억원 초과도 포함)")],
        taxed_before_2024: Annotated[bool, Field(description="해당 주택에 2024년 전 주택 재산세 과세 이력이 있는지")],
        prior_official_price: Annotated[int | None, Field(description="직전 연도 공시가격(원), 없으면 null", gt=0)],
        urban_area: Annotated[bool, Field(description="조례상 재산세 도시지역분 적용 대상이면 true(표준 0.14%)")] = False,
        prior_tax_equivalent: Annotated[int | None, Field(description="세부담상한에 쓸 직전 연도 본세 상당액(원, 시행령 제118조)", ge=0)] = None,
        prior_urban_tax_equivalent: Annotated[int | None, Field(description="세부담상한에 쓸 직전 연도 도시지역분 상당액(원, 시행령 제118조)", ge=0)] = None,
        july_lump_sum: Annotated[bool, Field(description="조례에 따라 20만원 이하 재산세를 7월에 한꺼번에 부과하면 true")] = False,
    ) -> dict:
        """Residential property tax for one ordinary home (주택 재산세).
    언제: 6월 1일 공시가격으로 일반 주택 재산세·도시지역분·지방교육세를 구할 때.
    입력: 2021~2023년과 2024년 이후 경과조치 대상은 직전 연도 본세·도시지역분 상당액이 필요하다. 2027~2029년은 확인일까지 공포된 규정 기준이다."""
        return PT.residential_property_tax(
            year, official_price, one_household_one_home, taxed_before_2024, prior_official_price,
            urban_area=urban_area, prior_tax_equivalent=prior_tax_equivalent,
            prior_urban_tax_equivalent=prior_urban_tax_equivalent, july_lump_sum=july_lump_sum,
        )

    @mcp.tool(annotations=CALC)
    @_guard
    def building_standard_price(year: Annotated[int, Field(description="적용연도(양도·상속·증여일이 속한 해, 2007~2026). 새 고시 전이면 직전 연도. 2027년 고시는 아직 표에 없어 까닭을 알리고 멈춤", ge=2007)],
                                area_m2: Annotated[float, Field(description="평가대상 건물 연면적(㎡, 집합건물은 전용+공용)", gt=0)],
                                structure: Annotated[str, Field(description="구조 — 철근콘크리트·철골·경량철골·연와(벽돌)·블록·목조·조립식패널·컨테이너 등 평소 말(건축물대장 표기)")],
                                use: Annotated[str, Field(description="용도 — 사무실·근린생활시설(상가)·공장·창고·병원·호텔·학원 등 평소 말(건축물대장 주용도). 주택·아파트·오피스텔은 이 고시 대상 아님(공시가격·고시가격)")],
                                land_price_per_m2: Annotated[float | None, Field(description="부속토지 ㎡당 개별공시지가(원) — official_property_price(토지)로 조회", ge=0)] = None,
                                built_year: Annotated[int | None, Field(description="신축연도(사용승인일 기준; 가사용·사실상 사용이 앞서면 그 해; 증축은 증축연도)", ge=1900, le=2026)] = None,
                                purpose: Annotated[Literal["양도세", "상증세"], Field(description="양도세 기준시가(조정률 미적용) / 상증세 보충적 평가(개별건물 특성 조정률 적용)")] = "양도세",
                                floors: Annotated[int | None, Field(description="상증세만: 최고층수(지하·옥탑 제외) — 규모 조정률", ge=1)] = None,
                                total_area_m2: Annotated[float | None, Field(description="상증세만: 건물 전체 연면적(㎡) — 규모 조정률(비우면 area_m2)", gt=0)] = None,
                                roof: Annotated[str, Field(description="상증세만, 구조지수 100 미만 건물: 지붕재료(슬래브·기와|패널·유리·슬레이트|함석·천막·초가)")] = "",
                                floor_use: Annotated[str, Field(description="상증세만: 평가 부분이 상가 1층·2층·지하1층·지하2층·부속주차장·기계실·옥탑이면 적음")] = "",
                                safety_grade: Annotated[str, Field(description="상증세만: 안전진단 등급 B|C|D|E(납세자 입증)")] = "",
                                remodel_count: Annotated[int, Field(description="상증세만: 일부개축 횟수(개축 부분만 해당)", ge=0)] = 0) -> dict:
        """Building standard market price by NTS formula for capital gains and gift tax (건물 기준시가).
    건물 기준시가 — 국세청 「건물 기준시가 계산방법 고시」 산식(신축가격기준액 × 구조지수 × 용도지수 × 위치지수 × 경과연수별 잔가율 × (상증세만) 개별건물 특성 조정률, ㎡당 1,000원 미만 버림 × 면적). 양도세 기준시가(소득세법 제99조제1항제1호나목)와 상속·증여 보충적 평가(상증법 제61조제1항제2호)에 쓴다.
    언제: 일반 건물(상가·사무실·공장·창고 등)의 기준시가가 필요할 때 — 비상장주식 평가(unlisted_stock_valuation의 assets 기준시가), 상속·증여 신고, 양도세 환산취득가액. 주택·아파트는 공시가격(official_property_price), 오피스텔·일괄고시 상업용은 국세청 고시가격을 쓴다.
    입력: 적용연도 → year, 면적 → area_m2, 구조·용도 → structure·use, 부속토지 공시지가 → land_price_per_m2, 신축연도 → built_year, 상증세면 purpose='상증세'와 층수·연면적·지붕·층별·안전등급.
    지수표는 적용연도별 고시 원문(2017~2023·2025·2026). 2016·2024년은 국세청 해설서 지수표(법제처에 조문 없음). 2007~2015년은 그 해 신축가격기준액에 2016년 지수표를 적용한 근사(결과에 표시).
    결과: 기준시가·㎡당 금액·지수·잔가율·조정률, 판단(산식·시가 우선·국세청 감정평가 가능성·범위), 근거."""
        return BL.building_standard_price(year, area_m2, structure, use, land_price_per_m2, built_year, purpose=purpose, floors=floors, total_area_m2=total_area_m2,
                                          roof=roof, floor_use=floor_use, safety_grade=safety_grade, remodel_count=remodel_count)

    @mcp.tool(annotations=CALC)
    @_guard
    def registration_license_tax(
        registration_type: Annotated[str, Field(description="소유권 보존, 소유권 이전(유상), 소유권 이전(무상), 소유권 이전(상속), 저당권 설정, 근저당권 설정, 전세권 설정, 가등기, 말소, 단순 변경, 권리금액 변경, 법인 설립, 법인 증자, 비영리법인 설립, 비영리법인 출자·재산 증가, 자산재평가적립금 증자, 면허분, 주민세")],
        as_of: Annotated[str, Field(description="등기일 YYYY-MM-DD. 2027년은 부동산 저당권·근저당권·전세권 설정, 가등기, 과세 대상 말소만 지원")],
        tax_base: Annotated[int | None, Field(description="건당 과세표준(원). 채권금액, 전세금, 부동산 가액, 납입 자본금 또는 증자액", ge=0)] = None,
        count: Annotated[int, Field(description="종류·과표가 같은 독립 과세 건수. 같은 채권의 공동담보 저당권은 1건", ge=1)] = 1,
        metro_area: Annotated[bool | None, Field(description="법인 등기 소재지가 법령상 대도시인지 확인한 값")] = None,
        exempt_industry: Annotated[bool | None, Field(description="지방세법 시행령 제44조의 중과 제외 업종 여부를 확인한 값")] = None,
        within_metro_five_years: Annotated[bool | None, Field(description="설립·휴면법인 인수·대도시 전입 후 5년 이내 증자 여부를 확인한 값")] = None,
        taxable_ownership: Annotated[bool | None, Field(description="소유권 등기의 등록면허세 과세대상 여부(지방세법 제23조제1호)")] = None,
        housing_acquisition_rate_bps: Annotated[int | None, Field(description="유상 이전 주택의 확인된 취득세율(제11조제1항제8호, 1%=100, 해당 없음=0)", ge=0, le=300)] = None,
    ) -> dict:
        """Registration license tax and local education tax for real estate and corporations (등록면허세 등록분·지방교육세).
    언제: 부동산 등기(근저당권 설정·말소 등)와 법인 설립·증자의 등록면허세 등록분·지방교육세를 계산할 때.
    입력: 2026·2027년 등기일 기준 건당 과세표준과 독립 과세 건수를 넣는다. 근저당권은 채권최고액 기준. 2027년은 일부 부동산 등기만 지원한다. 감면·조례 가감·시행령 제45조 특례·추징은 별도다."""
        return RL.calculate(
            registration_type, as_of, tax_base, count, metro_area, exempt_industry,
            within_metro_five_years, taxable_ownership, housing_acquisition_rate_bps,
        )

    @mcp.tool(annotations=CALC)
    @_guard
    def vehicle_acquisition_tax(
            acquired_on: Annotated[str, Field(description="법정 취득일 YYYY-MM-DD(2026·2027년, 지방세법 시행령 제20조)")],
            cause: Annotated[str, Field(description="취득 원인. 표준 계산 지원 값은 '매매'")],
            vehicle_type: Annotated[str, Field(description="자동차관리법에 따라 등록하는 차량의 종류. '승용', '경형 승용', '기타 자동차', '경형 기타 자동차'. 기타 자동차에서 이륜·건설기계는 제외")],
            use: Annotated[str, Field(description="비영업용·영업용. 영업용은 운수사업 면허·등록을 받아 일반 수요에 제공하는 용도")],
            acquisition_price: Annotated[int | None, Field(description="사실상취득가격(원). 취득 전 직접·해당 간접비용 포함, 부가세 등 제외", ge=0, strict=True)] = None,
            standard_value: Annotated[int | None, Field(description="취득 당시 해당 차량의 시가표준액(원)", ge=0, strict=True)] = None,
            price_basis: Annotated[str | None, Field(description="신고 취득가격의 확인 근거(계약서·취득비용 명세 등)")] = None,
            standard_value_basis: Annotated[str | None, Field(description="취득연도 차량 시가표준액의 확인 근거")] = None,
            price_reported: Annotated[bool | None, Field(description="신고 또는 신고가액 표시가 없으면 false. 사실상취득가격 입력 시 생략 가능")] = None,
            standard_case: Annotated[bool | None, Field(description="국내 일반 매매로 연부·취득가 특례·특수관계·임시운행·시설대여·명의 특례·비과세·감면·중과·조례 가감이 없으면 true(별도 입력한 다자녀 감면 제외)")] = None,
            confirmed_family_relief: Annotated[Literal["2자녀", "3자녀 이상", "미확인"] | None, Field(description="취득일 기준 지방세특례제한법 제22조의2제1·2항상 확인된 다자녀 감면 구분. 미신청 시 생략")] = None,
            relief_vehicle_class: Annotated[Literal["그 밖의 승용", "7~10인승 승용", "15인승 이하 승합", "1톤 이하 화물"] | None, Field(description="감면 신청 시 확인한 법정 차종. 그 밖의 승용은 7~10인승 외 승용차")] = None,
    ) -> dict:
        """Vehicle acquisition tax for a standard sale (2026·2027년 차량·자동차 취득세).
    언제: 2026·2027년 자동차 일반 매매 취득세와 확인된 다자녀 감면 전후 세액을 구할 때.
    입력: 시가표준액과 근거는 필수이며 신고가액이 있으면 실제 취득가격과 근거도 넣는다. 감면은 확인한 법정 차종과 요건을 입력한다."""
        return VA.calculate(
            _chk.to_date("acquired_on", acquired_on), cause, vehicle_type, use, acquisition_price,
            standard_value, price_basis, standard_value_basis, price_reported, standard_case,
            confirmed_family_relief, relief_vehicle_class,
        )

    @mcp.tool(annotations=CALC)
    @_guard
    def vehicle_ownership_tax(
            year: Annotated[int, Field(description="과세연도(2026·2027년 지원)")],
            displacement_cc: Annotated[int | None, Field(description="배기량(cc). 전기 승용차는 생략 또는 0", ge=0)] = None,
            electric: Annotated[bool, Field(description="전기·태양열·알코올을 이용하는 승용차(그 밖의 승용자동차, 시행령 제123조제2호)면 true — 정액 10만원이라 배기량은 넣지 않음")] = False,
            age_start_on: Annotated[str | None, Field(description="배기량 차량의 법정 차령기산일 YYYY-MM-DD(자동차관리법 시행령 제3조)")] = None,
            prepay_month: Annotated[Literal[1, 3, 6, 9] | None, Field(description="연납 신고납부월. 생략 시 공제 전 세액")] = None,
    ) -> dict:
        """Annual vehicle ownership tax for non-commercial passenger cars (비영업용 승용 자동차세).
    언제: 2026·2027년 연중 보유한 비영업용 승용차의 자동차세·지방교육세를 계산할 때.
    입력: 배기량 차량은 cc·차령기산일, 전기·태양열·알코올 차량은 electric을 넣는다. 영업용 승용차는 세율이 달라 대상이 아니다. 신규·이전·말소는 vehicle_tax_proration을 쓴다.
    결과: 기분별 자동차세, 연간 지방교육세, 연납 공제와 납부기한(1·3·6·9월, 말일이 토·일·공휴일이면 그 다음 날), 연세액 10만원 이하면 제1기 일괄 부과 때의 금액."""
        age_start = _chk.to_date("age_start_on", age_start_on) if age_start_on is not None else None
        return VT.vehicle_tax(year, electric, displacement_cc, age_start, prepay_month)
