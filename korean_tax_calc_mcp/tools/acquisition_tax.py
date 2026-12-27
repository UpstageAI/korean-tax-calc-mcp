"""부동산 취득세(일반)와 과점주주 간주취득의 MCP 입력."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ..engine import errors
from ..engine import calc_acquisition_general as _acq
from . import Tool
from ._common import CalendarDate, Won, _READ_ONLY

Ratio = Annotated[float, Field(ge=0, le=1)]


class MetroAcquisition(BaseModel):
    """지방세법 제13조제2항 단독 적용. 제1항·제5항의 중복 중과, 조례·감면은 별도 확인."""
    model_config = ConfigDict(extra="forbid")
    event: Literal["대도시 설립", "대도시 지점·분사무소 설치", "대도시 전입", "대도시 공장 신설·증설", "휴면법인 인수", "해당 없음"] = Field(
        description="법 제13조제2항의 원인. 공장은 제2호에 따른 신설·증설과 취득의 관련성 및 제2항 단독 적용을 확인한 경우")
    property_in_metro: StrictBool = Field(description="해당 대도시 안의 부동산인지. 산업단지 제외, 제2호 공장은 유치지역·공업지역도 제외")
    exempt_industry_direct_use: StrictBool = Field(description="시행령 제26조의 제외 업종에 직접 사용할 목적인지")
    event_on: CalendarDate | None = Field(default=None, description="법인 설립·설치·전입일. 휴면법인 인수는 대도시에서 과점주주가 된 날(최초 성립 요건은 당시 시행령 기준). acquired_on에는 그날 이후 취득일을 입력. 공장은 취득 후 중과대상이 된 경우에만 그 날짜를 입력")
    direct_office_use: StrictBool | None = Field(default=None, description="사건 전 취득분이 본점·지점 등 직접 사용 목적이고 채권 보전·행사용이 아닌지")
    within_recapture_period: StrictBool | None = Field(default=None, description="사건 전 취득분이 지방세법 제16조제4항의 위임기간 안에 중과대상이 되었는지 확인한 값")
    dormant_basis: Literal["해산", "해산간주", "폐업", "계속등기", "재등록", "무실적·임원교체", "해당 없음"] | None = Field(
        default=None, description="휴면법인 인수 전용 호출자 확인값(시행령 제27조제1항). 상법상 해산·해산간주, 부가가치세법 시행령 제13조에 따른 폐업, "
        "인수 전 1년 이내 해산·해산간주법인의 법정 계속등기 또는 폐업법인의 사업자 재등록, "
        "인수 전 2년 이상 사업 실적이 없고 인수일 전후 1년 이내 인수법인 임원 50% 이상 교체 중 해당하는 것 하나. 어느 것에도 해당하지 않으면 '해당 없음'")
    shareholder_event: Literal["최초 과점주주 성립", "다시 과점주주 성립", "해당 없음"] | None = Field(
        default=None, description="휴면법인 인수 전용 호출자 확인값. event_on의 과점주주 성립 여부와 최초 여부. 인수일 시행령 제27조제2항의 기준으로 판정")


def acquisition_tax(
    cause: Annotated[Literal["매매·교환", "상속", "증여", "원시취득", "합병·분할", "공유물·합유물 분할", "개수·지목변경"], Field(description="취득 원인 — 매매·교환(유상승계), 상속, 증여(상속 외 무상), 원시취득(신축 등), 합병·분할(법인 — 세액만, 신고기한은 계산하지 않음), 공유물·합유물 분할(2.3% — 세액만, 신고기한은 계산하지 않음), 개수·지목변경(면적이 늘지 않는 개수·토지 지목변경 등 가액 증가 — 2%)")],
    asset: Annotated[Literal["농지", "농지 외 부동산", "주택"], Field(description="물건 — 농지, 농지 외 부동산(토지·상가·오피스텔 등), 주택. 주택 매매는 calc_acquisition_house")],
    tax_base: Annotated[Won, Field(description="과세표준(원) — 매매는 사실상취득가격, 상속은 시가표준액, 증여는 시가인정액(또는 시가표준액), 원시취득은 사실상취득가격")],
    acquired_on: Annotated[CalendarDate, Field(description="취득일(YYYY-MM-DD) — 상속은 상속개시일. 2023-03-14~2027-12-31")],
    nonprofit: Annotated[StrictBool, Field(description="증여받는 자가 대통령령으로 정하는 비영리사업자인지(세율 2.8%) — 요건은 조문 MCP에서 확인")] = False,
    one_house_inheritance: Annotated[StrictBool, Field(description="상속 주택이 1가구 1주택 특례(지방세법 제15조제1항제2호가목) 대상인지 — 요건은 조문 MCP에서 확인")] = False,
    rural_exempt: Annotated[StrictBool, Field(description="농어촌특별세 비과세(농어촌특별세법 제4조 — 서민주택·농가주택, 자경농민 농지 등) 대상인지 — 요건은 조문 MCP에서 확인")] = False,
    heir_abroad: Annotated[StrictBool, Field(description="외국에 주소를 둔 상속인이 있는지(신고기한 9개월)")] = False,
    registered_on: Annotated[CalendarDate | None, Field(description="등기·등록 신청서 접수일(선택) — 신고기한보다 빠르면 그 날까지 신고·납부. cause가 합병·분할, 공유물·합유물 분할이면 기한을 계산하지 않아 받지 않음")] = None,
    qualified_merger: Annotated[StrictBool, Field(description="합병이 법인세법 제44조제2항·제3항에 해당해 세율의 특례(지방세법 제15조제1항제3호) 대상인지 — 요건은 조문 MCP에서 확인")] = False,
    burdened_gift: Annotated[StrictBool, Field(description="부담부 증여에서 채무액 부분을 유상취득(cause='매매·교환')으로 계산하는 경우인지 — 신고기한이 말일부터 3개월. 2024-01-01 이후 취득분")] = False,
    special_case: Annotated[Literal["환매", "공유물 분할", "건축물 이전", "재산분할", "형식적 취득"] | None, Field(description="세율의 특례(지방세법 제15조제1항 — 표준세율에서 2%를 뺌) 대상(선택): 환매(제1호, cause=매매·교환), 공유물 분할(제4호, cause=공유물·합유물 분할), 건축물 이전(제5호, cause=원시취득), 재산분할(제6호 이혼, cause=증여), 형식적 취득(제7호) — 요건은 조문 MCP에서 확인")] = None,
    disappearance_declared_on: Annotated[CalendarDate | None, Field(description="실종으로 인한 상속의 실종선고일(선택) — 신고기한을 이 날이 속하는 달의 말일부터 셈")] = None,
    total_price: Annotated[Won | None, Field(description="연부로 취득하는 물건의 총 취득가액(원, 선택) — cause='매매·교환'일 때만. tax_base에는 이번 연부금액, acquired_on에는 그 지급일을 넣고, 면세점(50만원)은 이 가액으로 판정")] = None,
    metro: Annotated[MetroAcquisition | None, Field(description="대도시 비주택 취득 중과 판정(지방세법 제13조제2항 단독 적용)", json_schema_extra={"x-opt-in": True})] = None,
) -> dict:
    """Korean real-estate acquisition tax at standard rates by cause, with local education tax, rural special tax and the filing due date (부동산 취득세).
    언제: 토지·상가·농지의 매매, 부동산의 상속·증여, 신축 등 원시취득, 법인 합병·분할로 취득할 때 취득세·지방교육세·농어촌특별세와 신고·납부기한이 필요할 때.
    입력: 취득 원인 → cause, 물건 → asset, 과세표준 → tax_base, 취득일 → acquired_on. 1가구 1주택 상속·농특세 비과세는 조문 MCP에서 요건을 확인한 뒤 true로.
    결과: 과세표준, 세율, 취득세·지방교육세·농어촌특별세·합계, 성립일, 신고·납부기한(휴일이면 다음 날), 판단(세율 근거·과세표준에 넣을 가액), 계산식.
    예: 상가 매매 10억원 → 취득세 4%, 지방교육세 0.4%, 농어촌특별세 0.2%, 합계 4,600만원. 농지 외 부동산 상속 5억원 → 2.8%+0.16%+0.2%.
    공유물·합유물 분할(2.3%), 면적이 늘지 않는 개수·지목변경(2%, 지방교육세 없음), 세율의 특례(환매·재산분할 등 → special_case), 실종 상속(disappearance_declared_on), 연부취득(total_price)도 계산.
    metro를 넣으면 비주택 일반 취득의 법인 설립·설치·전입 또는 공장 신설·증설 중과 여부와 세목별 합계를 계산한다. 제외 업종 직접 사용 여부는 호출자가 확인한다.
    Optional metro facts apply the metropolitan corporate surcharge to eligible non-residential acquisitions.
    제13조제1항·제5항과 중복되는 취득, 법인 분할·합병 예외, 조례·감면은 별도 확인.
    개인의 주택 매매는 calc_acquisition_house, 차량은 vehicle_acquisition_tax, 과점주주는 deemed_acquisition_majority_shareholder, 가산세는 local_tax_penalty."""
    try:
        return _acq.acquisition_tax(cause, asset, tax_base, acquired_on, nonprofit, one_house_inheritance, rural_exempt, heir_abroad, registered_on, qualified_merger, burdened_gift,
                                    special_case, disappearance_declared_on, total_price,
                                    metro=metro.model_dump() if metro is not None else None)
    except ValueError as exc:
        return errors.error(str(exc), kind=errors.exception_kind(exc))


def deemed_acquisition_majority_shareholder(
    case: Annotated[Literal["최초", "지분 증가", "다시 과점주주"], Field(description="최초(처음 과점주주가 됨), 지분 증가(이미 과점주주인데 비율이 늘어남), 다시 과점주주(과점주주가 아니게 됐다가 다시 됨)")],
    ratio_after: Annotated[Ratio, Field(description="취득 뒤 과점주주(특수관계인 합산)의 주식·출자 비율 — 0.5 초과 1 이하의 소수(60%는 0.6)")],
    property_total: Annotated[Won, Field(description="법인 결산서·장부상 취득세 과세대상(부동산·차량·기계장비·회원권 등)의 총가액(원)")],
    acquired_on: Annotated[CalendarDate, Field(description="과점주주가 된 날 또는 비율이 늘어난 날(YYYY-MM-DD). 2023-03-14~2027-12-31")],
    ratio_before_max: Annotated[Ratio, Field(description="지분 증가: 이전에 가지고 있던 최고비율. 다시 과점주주: 그 이전에 과점주주가 된 당시의 비율(50% 초과, 지금 직전의 비율이 아님). 최초는 생략")] = 0.0,
    at_incorporation: Annotated[StrictBool, Field(description="법인설립 시에 발행하는 주식·지분을 취득해 과점주주가 된 경우인지(취득으로 보지 않음) — 조문 MCP에서 확인")] = False,
) -> dict:
    """Deemed acquisition tax when a shareholder group crosses or raises a majority (over 50%) stake in a company holding taxable property (과점주주 간주취득세).
    언제: 비상장법인 주식을 사서 과점주주가 되거나 과점주주 지분이 늘 때, 법인이 가진 부동산등에 대한 간주취득세가 필요할 때.
    입력: 경우 → case, 취득 뒤 비율 → ratio_after, 이전 비율 → ratio_before_max, 법인 장부상 과세대상 총가액 → property_total, 날짜 → acquired_on.
    결과: 취득으로 보는 지분, 과세표준(총가액 × 지분), 취득세 2%(중과기준세율), 농어촌특별세(취득세의 10%), 지방교육세 0, 신고·납부기한(60일), 판단.
    예: 40% → 60% 최초, 총가액 50억원 → 지분 60% 전부, 과세표준 30억원, 취득세 6,000만원, 농어촌특별세 600만원. 60% → 70% 증가 → 10%만.
    과점주주 해당 여부(특수관계인 범위·실질적 권리 행사·상장법인 제외)와 감면은 조문 MCP(korean-tax-mcp)에서 확인. 중과 대상 부동산은 계산하지 않는다."""
    try:
        return _acq.deemed_acquisition(case, ratio_after, property_total, acquired_on, ratio_before_max, at_incorporation)
    except ValueError as exc:
        return errors.error(str(exc), kind=errors.exception_kind(exc))


TOOLS = (
    Tool(
        fn=acquisition_tax, group="local_tax",
        ko="부동산 취득세(일반) — 매매·상속·증여·원시취득·합병·공유물 분할·개수의 세율과 세율 특례, 대도시 법인 중과, 지방교육세·농어촌특별세, 신고·납부기한",
        en="Real-estate acquisition tax at standard rates by cause, with optional metropolitan corporate surcharge, local education tax, rural special tax and due date",
        sample={"cause": "매매·교환", "asset": "농지 외 부동산", "tax_base": 1_000_000_000, "acquired_on": "2026-03-10"},
        options=_READ_ONLY,
    ),
    Tool(
        fn=deemed_acquisition_majority_shareholder, group="local_tax",
        ko="과점주주 간주취득세 — 취득으로 보는 지분(최초·증가·재취득), 과세표준, 취득세 2%·농어촌특별세, 신고기한",
        en="Deemed acquisition tax for majority shareholders: deemed share, tax base, 2% tax, rural special tax and due date",
        sample={"case": "최초", "ratio_after": 0.6, "property_total": 5_000_000_000, "acquired_on": "2026-03-10"},
        options=_READ_ONLY,
    ),
)
