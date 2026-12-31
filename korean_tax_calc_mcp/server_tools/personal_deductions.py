"""종합소득 공제와 연금소득금액을 계산한다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from decimal import Decimal
from typing import Annotated, Literal, cast

from pydantic import BaseModel, Field

from ..engine import calc_income as I, verified2027 as _V27

from ._common import CALC, WON, _neg_err, _ok
from ._year_rules import YEAR_TO_2027, _open_2027


# ── 자녀세액공제(소득세법 제59조의2) ────────────────────────────────────────
class ChildEntry(BaseModel):
    model_config = {"extra": "forbid"}
    name: str | None = None
    relation: str = "자녀"
    age: int | None = None
    birth_date: str | None = None
    birth_year: int | None = None
    basic_deduction: bool
    born_or_adopted_this_year: bool = False
    order: int | str | None = None
    school_enrolled: bool | None = None


class _Omitted(int):
    """공개 기본값 0을 그대로 두고 '넣지 않음'과 '0을 넣음'을 가르는 표시."""


def register(mcp, _guard):
    # ── 특별세액공제 ────────────────────────────────────────────────────
    @mcp.tool(annotations=CALC)
    @_guard
    @_open_2027(records=[_V27.same("소득세법", "제59조의4제1항·제2항·제3항(제1호라목 외)·제9항"),
                         "소득세법 제59조의4제3항제1호라목 — 취학 전 아동 학원이 예능 학원으로서 대통령령으로 정하는 학원으로 좁아짐(법률 제22151호 부칙 제22조: 2027.1.1. 전 지급분은 종전). 대통령령 공포 전이라 2027 지급 학원 교육비는 계산하지 않음(대조일 " + _V27.VERIFIED_ON_TEXT + ")",
                         "소득세법 시행령 제118조의5~제118조의7"" — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 " + _V27.VERIFIED_ON_TEXT + ")"])
    def special_tax_credit(
        year: YEAR_TO_2027,
        earner_type: Annotated[Literal["근로", "일용근로", "근로소득없음"], Field(description="근로소득 종류")],
        total_salary: Annotated[int, Field(description="총급여액(원). 문항에 총급여액이 없으면 0이 아니라 생략 — 0이면 의료비 문턱(total_salary×문턱비율)이 0이 되어 모든 의료비가 특정지출로 분류됨")],
        persons: Annotated[list, Field(description=(
            "[{name, relation, age, disabled?, income_ok?, severe_illness?, age_at_year_start?, birth_date?, school_grade?}] — "
            "name: 사람 표시 이름(문자열, 중복 불가). "
            "relation: 공제대상자와의 관계. 허용값: 본인·배우자·직계비속·입양자·형제자매·직계존속·위탁아동·수급자. "
            "문항 표현 그대로 '자녀'·'아들'·'딸'은 '직계비속', '부모'·'모친'·'부친'은 '직계존속'으로 적을 것. "
            "age: 과세기간 종료일(12/31) 현재 만 나이(정수). disabled: 장애인 여부(bool). "
            "age_at_year_start: 과세기간 개시일(1/1) 현재 만 나이 — 의료비 6세 이하 특정지출(2024~)에서 age=7이면 필요, "
            "birth_date(YYYY-MM-DD)로 대신 가능. school_grade: 초등학교 학년(예체능학원_초등저학년에서 age 9 이상일 때 필요). "
            "income_ok: 그해 기본공제 소득 요건(2026 귀속까지 연 소득금액 100만원 이하, 근로소득만 있으면 총급여 500만원 이하)을 충족하면 true — 문항의 '소득 없음'은 true로 입력. "
            "severe_illness: 중증질환자·희귀난치성질환자·결핵환자 여부(bool) — 2018년부터 의료비 특정지출, 2016~2017은 일반(700만원 한도). "
            "예시: [{'name':'본인','relation':'본인','age':50,'income_ok':true}, {'name':'딸','relation':'직계비속','age':16,'income_ok':true}]"
        ))],
        expenses: Annotated[list, Field(description=(
            "[{kind, amount, person, reimbursed?}] — person은 persons의 name. "
            "1명당 연 한도는 같은 person의 지출을 합산해 적용: 안경 50만원, 교복 50만원, 체험학습 30만원(2017~), "
            "취학전·초중고 300만원(교복·체험학습 포함), 대학 900만원. 같은 사람의 지출은 같은 name으로 넣을 것. "
            "kind 교육비_취학전은 2027년부터 institution(유치원|어린이집|체육시설|학원) 필요 — 학원 지급분은 대통령령 공포 전이라 계산하지 않음, 2026.12.31.까지 지급분은 paid_before_2027=true. "
            "kind 예체능학원_초등저학년(2026~, 제59조의4제3항제1호마목): 종료일 현재 9세 미만 또는 2학년 이하 초등학생의 "
            "예능학원·체육시설 월 단위·주 1회 이상 교습과정 수강료, 300만원 한도에 합산"))],
        wage_computed_tax: Annotated[int | None, Field(description="근로소득 종합소득산출세액")] = None,
        monthly_rent_credit: WON = 0,
        donation_credit: WON = 0,
        special_income_deduction: WON = 0,
    ) -> dict:
        """Special tax credit for insurance, medical and education expenses vs standard tax credit (특별세액공제).
    근로소득자 특별세액공제(보험료·의료비·교육비)와 표준세액공제 비교. 언제: 연말정산·종합소득세 신고에서 특별세액공제와 표준세액공제 중 선택할 때.
입력: 귀속연도 → year, 근로소득 종류('근로'|'일용근로'|'근로소득없음' — 계산은 '근로'만, 나머지는 특별세액공제 대상 아님으로 입력 확인 필요) → earner_type, 총급여액 → total_salary, 공제대상자 → persons, 지출 목록 → expenses, 근로소득 산출세액 → wage_computed_tax(선택), 월세액 세액공제액(원, 세액공제 한도·합계에 포함) → monthly_rent_credit, 기부금 세액공제액(원, 항목별 합계에 포함) → donation_credit, 특별소득공제 합계(원, 0이 아니면 표준세액공제 선택 불가) → special_income_deduction.
결과: 보험료·의료비·교육비 공제액·특별세액공제 합계·표준세액공제 선택·적용 공제·근거. 특별세액공제 vs 표준세액공제 비교.
연도별: 의료비 특정(2호) 중증질환자 등 2018~, 과세기간 개시일 현재 6세 이하 2024~, 미숙아·선천성이상아 20% 2022~. 교육비 체험학습 2017~, 대입전형료 2023~."""
        return I.special_tax_credit(
            year=year, earner_type=earner_type, total_salary=total_salary,
            persons=persons, expenses=expenses, wage_computed_tax=cast(int, wage_computed_tax),
            monthly_rent_credit=monthly_rent_credit, donation_credit=donation_credit,
            special_income_deduction=special_income_deduction,
        )

    @mcp.tool(annotations=CALC)
    @_guard
    def credit_card_deduction(
        year: Annotated[YEAR_TO_2027, Field(strict=True)],
        gross_pay: Annotated[int, Field(ge=0, strict=True, description="해당 귀속연도 총급여액(원, 비과세 제외)")],
        items: Annotated[list[dict] | None, Field(description=(
            "항목별 원장. summary와 택일. 각 항목의 필수 키는 금액(원)과 수단(신용카드·직불카드·현금영수증·선불카드). "
            "선택 키는 사용자(본인·배우자·직계존속·직계비속·형제자매·기타), 사용자_소득초과(bool), 타인_기본공제(bool), "
            "구분(일반·전통시장·대중교통·도서공연·박물관미술관·신문·영화관·체육시설), 사용월(1~12), 설명, "
            "항목성격(일반·병원비·취학전학원·교복·중고차·신차·국외사용·세금공과금·보험료·학교교육비·상품권·리스·"
            "금융수수료·월세세액공제·기부금세액공제·면세점·사업비용·체육강습입회비). "
            "사용월 필수: 2020년 적격 지출 전부, 2022년 대중교통, 2023년 전통시장. 총급여 7천만원 이하이면 "
            "2018년 도서공연, 2019년 박물관미술관, 2023년 적격 문화 항목(영화관 포함), 2025년 체육시설도 필수."
        ))] = None,
        summary: Annotated[dict | None, Field(description=(
            "적격 사용액(원) 집계. items와 택일. 기본 키는 신용카드·직불현금·전통시장·대중교통(2026년 사용분까지)·문화체육"
            "(2018년부터 총급여 7천만원 이하, 2027년부터 총급여와 관계없이). 기간 키 금액은 기본 키에서 빼고 입력. "
            "2020년 기본 키는 1~2월과 8~12월, 기간 키는 신용카드_3월·신용카드_4_7월·직불현금_3월·직불현금_4_7월·"
            "문화체육_3월·문화체육_4_7월·전통시장_3_7월·대중교통_3_7월. "
            "2022년 대중교통은 상반기, 대중교통_하반기는 하반기. 2023년 전통시장·문화체육은 1~3월, "
            "전통시장_4_12월·문화체육_4_12월은 4~12월 적격분."
        ))] = None,
        prior_year_total: Annotated[Annotated[int, Field(ge=0, strict=True)] | None, Field(
            description="직전연도 적격 사용액 합계(원). 2021·2022·2024년 증가분 공제용. 생략하면 이 증가분은 계산하지 않음"
        )] = None,
        prior_year_market: Annotated[Annotated[int, Field(ge=0, strict=True)] | None, Field(
            description="2021년 전통시장사용분(원). 2022년 전통시장 증가분 공제용. 생략하면 이 증가분은 계산하지 않음"
        )] = None,
        eligible_children: Annotated[int, Field(ge=0, strict=True, description="2026년부터 자녀등 기본한도 가산 요건을 충족하는 인원")] = _Omitted(0),
    ) -> dict:
        """Credit card deduction for employee income: credit/debit cards and cash receipts (신용카드 등 사용금액 소득공제).
    연말정산 신용카드 등 사용금액 소득공제. 언제: 근로자의 신용카드·체크카드·현금영수증 사용액으로 소득공제를 계산할 때.
    입력: 귀속연도(2016~2027), 총급여, 원장 또는 집계와 해당 연도의 소비증가분·자녀등 한도 자료.
    결과: 소득공제액, 최저사용금액, 총급여, 구분별 사용액·공제율·산출공제액, 제외 항목, 계산에 쓴 항·호·목(계산.적용_조문).
    2027년 사용분(법률 제22152호, 부칙 제68조): 대중교통 40% 구분 삭제(결제수단별 15%·30%), 문화체육 30%는 총급여와 관계없이,
    추가한도는 전통시장·문화체육 합계 100만원(총급여 7천만원 이하 200만원). 결과에 대조 기록을 붙인다.
    """
        negative = _neg_err(
            ("gross_pay", gross_pay, "총급여"), ("eligible_children", eligible_children, "자녀등 수"),
            ("prior_year_total", prior_year_total, "직전연도 사용액"),
            ("prior_year_market", prior_year_market, "직전연도 전통시장 사용액"),
        )
        if negative:
            return {**negative, "필요 입력": ["해당 금액 또는 수량을 0 이상의 정수로 입력하세요"]}
        calculated = I.credit_card_deduction(
            year, gross_pay, items, summary, prior_year_total, prior_year_market,
            None if isinstance(eligible_children, _Omitted) else eligible_children,
        )
        if "error" in calculated:
            return calculated
        result = calculated.pop("결과")
        return _ok(result, "조세특례제한법 제126조의2, 시행령 제121조의2", **calculated)

    # ── 종합소득 인적공제(소득세법 제50조·제51조·제53조) ─────────────────────────────
    @mcp.tool(annotations=CALC)
    @_guard
    def personal_deduction(
        year: YEAR_TO_2027,
        taxpayer: Annotated[dict, Field(description=(
            "{sex, birth_year, has_spouse, comprehensive_income, disabled?, household_head?} — "
            "sex: '남'|'여'. birth_year: 출생연도(정수). has_spouse: 배우자 유무(bool). "
            "comprehensive_income: 종합소득금액(원, 기본공제 한도 판단용). "
            "disabled: 장애인 여부(bool, 기본 무시). household_head: 세대주 여부(bool, 부녀자 공제 판단용)."
        ))],
        persons: Annotated[list, Field(description=(
            "[{name, relation, birth_year, income_items?, income?, wage_only_gross?, disabled?, cohabiting?}] — "
            "name: 사람 표시 이름(문자열, 중복 불가). "
            "relation: 공제대상자와의 관계. 허용값: 배우자·직계존속·직계비속·입양자·형제자매·수급자·위탁아동. "
            "문항 표현 그대로 '아들'·'딸'·'자녀'는 '직계비속', '부친'·'모친'·'부모'는 '직계존속'으로 적을 것. "
            "birth_year: 출생연도(정수, 나이 계산용). "
            "income_items: [{kind, amount}] — 부양가족 소득 종류·금액 목록. kind 허용값: 근로_총급여·사업소득금액·이자·배당·공적연금·사적연금·기타소득금액·양도소득금액·퇴직소득금액·전통주_제조소득_농어촌·비과세·공적연금_과세제외. "
            "income_items를 쓰면 income·wage_only_gross는 함께 입력할 수 없음. "
            "disabled: 장애인 여부(bool). cohabiting: 동거 여부(bool, 기본 True, 형제자매·수급자는 동거 필요). "
            "소득 없음 → income_items: []. 근로소득만 있음 → income_items: [{\"kind\": \"근로_총급여\", \"amount\": 총급여}]. "
            "예시: [{\"name\":\"부친\",\"relation\":\"직계존속\",\"birth_year\":1938,\"income_items\":[{\"kind\":\"공적연금_과세제외\",\"amount\":30000000}]}]"
        ))],
    ) -> dict:
        """Personal deduction for global income tax: basic and additional (인적공제).
    종합소득 인적공제(기본공제·추가공제). 언제: 종합소득세 신고에서 기본공제·추가공제 금액을 구할 때.
    입력: 귀속연도(2016~2027) → year, 납세자 정보 → taxpayer, 부양가족 목록 → persons.
    기준: 배우자·부양가족 소득 요건은 2026 귀속까지 소득금액 100만원(근로소득만 있으면 총급여 500만원) 이하,
      2027 귀속부터 300만원(총급여 750만원) 이하(제50조제1항제2호·제3호, 법률 제22151호 부칙 제20조). 2027 귀속 결과에는 대조 기록을 붙인다.
    결과: 기본공제·추가공제·인적공제·사람별 내역·근거. 기본공제 1인당 150만원, 추가공제(경로우대 100만·장애인 200만·부녀자 50만·한부모 100만)."""
        r = I.personal_deduction(year=year, taxpayer=taxpayer, persons=persons)
        if "error" in r:
            return r
        extra = {}
        if year == _V27.YEAR_2027_START.year:
            extra["대조"] = [
                "소득세법 제50조제1항제2호·제3호 — 배우자·부양가족 소득 요건이 소득금액 합계액 300만원(총급여액 750만원 이하의 근로소득만 있는 사람 포함) 이하로 바뀜. "
                "시행 전의 과세기간(2026 귀속까지)은 종전 100만원·500만원(부칙 제20조)"
                f"(대조: {_V27.ACTS['소득세법']} 2026.12.22. 공포, 대조일 {_V27.VERIFIED_ON_TEXT})",
                _V27.same("소득세법", "제50조제1항제1호·제2항·제3항(기본공제 150만원·나이 요건)·제51조(추가공제)·제53조·제47조·제47조의2·제14조제3항제6호·제9호(부양가족 소득금액 계산에 쓰는 조문)"),
                "소득세법 제14조제3항제8호가목에 제21조제1항제22호의3(퇴직 임원 등 할인 구매 이익, 신설)이 더해짐 — 기타소득금액 300만원 이하 분리과세 기준은 그대로이고 금액은 입력값",
                _V27.LIMIT]
        return _ok(r["결과"], "소득세법 제50조·제51조·제53조", 사람별=r["결과"]["사람별"], **extra)

    @mcp.tool(annotations=CALC)
    @_guard
    def child_tax_credit(
        year: Annotated[int, Field(description="귀속연도(2016~2027)", ge=2016, le=2027)],
        children: Annotated[list[ChildEntry], Field(description=(
            "[{name?, relation?, age?|birth_date?|birth_year?, basic_deduction, born_or_adopted_this_year?, order?, school_enrolled?}] — "
            "relation: 자녀(기본, 입양자·위탁아동 포함)·손자녀. age: 과세기간 종료일 현재 만 나이(= 귀속연도 − 출생연도), "
            "birth_date(YYYY-MM-DD)·birth_year로 대신 입력 가능. basic_deduction: 이 납세자의 기본공제대상자인지(필수). "
            "born_or_adopted_this_year: 해당 과세기간에 출생·입양 신고(기본 false). order: 출산·입양 자녀의 순서 1·2·3(셋째 이상) 또는 '첫째'·'둘째'·'셋째' "
            "(2017 귀속부터 출산·입양 자녀에 필수). school_enrolled: 2019 귀속 6세 자녀의 취학 여부(그때만 필수). "
            "예: [{\"age\":10,\"basic_deduction\":true},{\"age\":0,\"basic_deduction\":true,\"born_or_adopted_this_year\":true,\"order\":2}]"
        ))],
        settlement_date: Annotated[str | None, Field(description=(
            "신고·결정·연말정산일(YYYY-MM-DD). 2023년 이전 귀속분에 손자녀가 있을 때만 필요 — "
            "손자녀 포함은 2024.1.1 이후 신고·결정·연말정산분부터(2023.12.31 개정 부칙 제3조제1항)"))] = None,
    ) -> dict:
        """Child tax credit by tax year, incl. birth and adoption credit (자녀세액공제).
    자녀세액공제(소득세법 제59조의2) 귀속연도별 계산 — 기본공제대상 자녀 수별 금액·6세 이하 추가공제·출산·입양 공제. Child tax credit by tax year (2016~2027).
    언제: 종합소득세 신고·연말정산에서 자녀세액공제 금액을 구할 때(자녀 수·나이·출산·입양·손자녀).
    입력: 귀속연도(2016~2027) → year, 자녀 목록 → children(나이·기본공제대상 여부·출산·입양·순서), 손자녀가 있는 2023년 이전 귀속분만 신고·연말정산일 → settlement_date.
    결과: 자녀세액공제 합계와 제1항 인원별 금액·제2항 6세 이하 추가(2016~2017)·제3항 출산·입양, 자녀별 판단·산식·근거(개정 부칙 포함).
    연도별: 제1항 2016~2023 15만·30만·초과 1명당 30만 / 2024 15만·35만·30만 / 2025~ 25만·55만·40만. 연령 2019 7세 이상(7세 미만 취학아동 포함)·2020 7세·2023 8세·2026 9세·2027 10세(2017년생은 13세, 2026.4.21 부칙). 손자녀 2024~(2023 귀속은 2024 이후 연말정산·신고분). 제2항 6세 이하 추가 2016~2017만. 제3항 2016 1명당 30만, 2017~2026 첫째 30만·둘째 50만·셋째 이상 70만, 2027 귀속부터 없음(2026.12.22 삭제).
    지원 안 함: 2016 전·2028 이후 귀속, 산출세액 초과분 처리(제61조)·다른 공제와 적용순서, 2022년 이전 귀속 손자녀를 2024년 이후 신고·결정하는 경우(입력 확인 필요로 멈춤). 아동수당 수급 여부는 조문 요건이 아니어서 묻지 않는다."""
        return I.child_tax_credit(year=year, children=[c.model_dump(exclude_none=True) for c in children],
                                  settlement_date=settlement_date)

    @mcp.tool(annotations=CALC)
    @_guard
    def rent_tax_credit(
        year: Annotated[int, Field(description="귀속연도(2024~2027)", ge=2024, le=2027)],
        gross_pay: Annotated[int, Field(description="근로소득 총급여액(비과세 제외, 원)", ge=0)],
        comprehensive_income: Annotated[int, Field(description="종합소득과세표준에 합산하는 종합소득금액(원)")],
        annual_rent: Annotated[int, Field(description="해당 귀속연도에 지급한 월세 중 주소 등 임대차 요건을 충족한 금액(원, 한도 적용 전). 연도에 걸친 계약은 계약상 월세 총액 ÷ 계약일수 × 해당 과세기간 임차일수로 안분", ge=0)],
        homeless_household: Annotated[bool, Field(description="과세기간 종료일에 시행령 제95조제1항의 세대 전체가 무주택이면 true")],
        eligible_claimant: Annotated[bool, Field(description="세대주, 세대주가 법 제95조의2제1항에서 열거한 공제를 받지 않은 세대원, 요건을 충족한 외국인 또는 제2항 별거 배우자로 신청할 수 있으면 true. 외국인은 시행령 제95조제4항 확인")],
        eligible_dwelling_type: Annotated[bool, Field(description="주택, 주거용 오피스텔 또는 고시원업 시설이면 true")],
        exclusive_area: Annotated[Decimal, Field(description="주거전용면적(㎡, 다가구는 가구당)", gt=0)],
        standard_value: Annotated[int, Field(description="주택 기준시가(원). 면적 요건을 별도로 충족하고 기준시가를 모르면 0", ge=0)],
        address_matches: Annotated[bool, Field(description="임대차계약증서와 주민등록표 등본의 주소가 일치하면 true. 외국인은 조문상 국내 체류지 또는 국내거소 적용")],
        eligible_contract_holder: Annotated[bool, Field(description="거주자 또는 소득세법 제50조제1항제2호·제3호의 해당 기본공제대상자가 계약했으면 true")],
        attached_land_within_limit: Annotated[bool, Field(description="부수토지가 없거나 시행령 제95조제2항제2호의 배율 이내이면 true(도시지역 5배, 그 외 10배)")],
        rural_area_exception: Annotated[bool, Field(description="수도권 밖의 비도시 읍·면 지역이면 true(국민주택규모 100㎡, 그 외 85㎡)")] = False,
        dependent_children: Annotated[int, Field(description="소득세법상 기본공제대상 자녀(입양자·위탁아동 포함)와 손자녀 수. 2026년 지급분부터 3명 이상이면 100㎡ 기준 적용", ge=0)] = 0,
        head_claimed_rent: Annotated[int | None, Field(description="2026년부터 제2항으로 추가 공제를 신청하는 배우자만, 세대주가 공제받은 월세의 한도 적용 전 금액(원)을 입력. 세대주 공제액 자체가 아님", gt=0)] = None,
        spouse_conditions_met: Annotated[bool, Field(description="제2항 추가 공제 신청 시 세대주와 주소지가 다른 시·군·자치구이고, 배우자와 같은 주소인 양쪽 직계존비속(그 배우자 포함)과 형제자매가 연말 무주택이면 true")] = False,
        youth: Annotated[bool, Field(description="2027년부터: 제1항제2호의 '대통령령으로 정하는 청년'으로 17%를 적용하려면 true — 그 범위를 정한 시행령이 공포 전이라 소득 기준으로 17%가 되는 경우가 아니면 계산하지 않고 사유를 알림")] = False,
    ) -> dict:
        """Employee monthly rent tax credit by tax year (근로자 월세액 세액공제).
    언제: 2024~2027년 귀속 연말정산·종합소득세 신고에서 월세액 세액공제 요건과 금액을 확인할 때.
    입력: 총급여·종합소득금액, 귀속연도의 요건을 충족한 월세 합계, 연말 세대 무주택 여부, 신청인과 주택·계약 요건.
    규칙: 연간 월세액 1,000만 원(2027년 지급분부터 1,400만 원 — 법률 제22152호 부칙 제55조) 한도에 15% 또는 17% 적용. 2026년 이후 지급분의 별거 배우자 추가 공제는 세대주 월세와 한도를 공유.
    결과: 적용 요건과 미충족 사유, 공제대상 월세액, 적용 공제율, 세액공제 계산액, 산식과 근거 조문.
    산출세액과 다른 공제를 반영한 결정세액이나 환급액은 별도 정산 대상이다.
    """
        from ..engine import calc_rent_credit

        return calc_rent_credit.rent_tax_credit(
            year=year, gross_pay=gross_pay, comprehensive_income=comprehensive_income,
            annual_rent=annual_rent, homeless_household=homeless_household,
            eligible_claimant=eligible_claimant, eligible_dwelling_type=eligible_dwelling_type,
            exclusive_area=exclusive_area, standard_value=standard_value, address_matches=address_matches,
            eligible_contract_holder=eligible_contract_holder, attached_land_within_limit=attached_land_within_limit,
            rural_area_exception=rural_area_exception, dependent_children=dependent_children,
            head_claimed_rent=head_claimed_rent, spouse_conditions_met=spouse_conditions_met, youth=youth,
        )

    # ── 연금소득금액(소득세법 제20조의3·제14조③9호·제47조의2·제64조의4·제40조) ────────
    @mcp.tool(annotations=CALC)
    @_guard
    def pension_income(
        year: YEAR_TO_2027,
        public_pension: Annotated[int, Field(description="공적연금 과세분(2002년 이후 기여분 기준 금액, 원). public_pension_detail 사용 시 0이어야 함")] = 0,
        private_pension: Annotated[int, Field(description="연금계좌 연금수령분 중 퇴직소득 재원·의료목적 인출 외(원)")] = 0,
        retirement_source_pension: Annotated[int, Field(description="퇴직소득 재원 연금수령액(원, 항상 분리과세)")] = 0,
        medical_withdrawal: Annotated[int, Field(description="의료목적·부득이한 사유 인출액(원, 항상 분리과세)")] = 0,
        private_choice: Annotated[Literal["분리", "종합"], Field(description="사적연금 처리 선택(기본 '분리')")] = "분리",
        public_pension_detail: Annotated[dict | None, Field(description=(
            "{수령액, 환산소득_2002이후, 환산소득_전체, 과세제외기여금?} — "
            "공적연금 과세분 = max(0, int(수령액 × 환산소득_2002이후 ÷ 환산소득_전체) − 과세제외기여금) (소득세법 시행령 제40조제1항, 국민연금 기준). "
            "과세제외기여금: 연금보험료 소득공제를 받지 않은 기여분(소득세법 시행령 제40조 과세제외기여금), 기본 0. "
            "예: {\"수령액\":45000000, \"환산소득_2002이후\":380000000, \"환산소득_전체\":480000000, \"과세제외기여금\":5625000}"
        ))] = None,
    ) -> dict:
        """Pension income amount and global vs separate taxation (연금소득금액).
    연금소득금액 계산. 언제: 연금소득의 종합과세·분리과세 구분과 연금소득금액을 구할 때.
    입력: 귀속연도 → year, 공적연금 과세분 → public_pension, 사적연금 → private_pension,
          퇴직소득 재원 연금 → retirement_source_pension, 의료목적 인출 → medical_withdrawal,
          사적연금 선택 → private_choice, 공적연금 상세 → public_pension_detail(수령액·환산소득·과세제외기여금).
    결과: 총연금액·분리과세연금소득·연금소득공제·연금소득금액·안내·근거. 공적연금 과세분은 public_pension_detail로 계산하거나 직접 입력.
    2027 귀속은 제20조의3·제14조제3항제9호·제47조의2·제64조의4가 그대로라 2026과 같은 식으로 계산하고 대조 기록을 붙인다."""
        out = I.pension_income(year=year, public_pension=public_pension, private_pension=private_pension,
                               retirement_source_pension=retirement_source_pension, medical_withdrawal=medical_withdrawal,
                               private_choice=private_choice, public_pension_detail=public_pension_detail)
        if year == _V27.YEAR_2027_START.year and "error" not in out:
            out["대조"] = [_V27.same("소득세법", "제20조의3·제14조제3항제9호·제40조·제47조의2·제64조의4"),
                         f"소득세법 시행령 제40조 — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(대조일 {_V27.VERIFIED_ON_TEXT})", _V27.LIMIT]
        return out
