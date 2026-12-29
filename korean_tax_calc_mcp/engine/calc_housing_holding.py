"""개인의 국내 일반주택에 대한 종합부동산세 산출 내역 (금액 단위는 원)."""
from __future__ import annotations

import json
from datetime import date
from fractions import Fraction
from importlib.resources import files
from typing import TYPE_CHECKING, Annotated, Any, cast

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, validate_call

from .calc_capgains import full_years, held_years
from .exact import floor_won

_RULES = json.loads(
    (files("korean_tax_calc_mcp") / "data" / "housing_holding_rules.json").read_text(encoding="utf-8")
)
Nonnegative = Annotated[int, Field(strict=True, ge=0)]
Positive = Annotated[int, Field(strict=True, gt=0)]
Label = Annotated[str, Field(min_length=1, pattern=r"\S")]


class HousingHome(BaseModel):
    """해당 연도 한 주택. 전체 공시가격과 납세자 귀속 공시가격 중 하나를 입력한다."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    home_id: Label
    year: StrictInt
    kind: str = "일반주택"
    official_price: Positive | None = None
    attributed_price: Positive | None = None
    ownership_share: str | None = Field(
        default=None, pattern=r"^[0-9]+([/\.][0-9]+)?$",
        description="전체 공시가격에 곱할 지분. 1/2 또는 0.5 형식",
    )
    acquisition_date: date | None = None
    assessed_property_tax: Nonnegative | None = Field(default=None, description="이 주택에 부과된 해당 납세자의 재산세 본세")

    def taxable_price(self) -> Fraction:
        if self.attributed_price is not None:
            if self.official_price is not None or self.ownership_share is not None:
                raise ValueError("지분 반영 공시가격과 전체 공시가격·지분을 중복 입력할 수 없습니다.")
            return Fraction(self.attributed_price)
        if self.official_price is None:
            raise ValueError("해당 주택의 공시가격이 필요합니다.")
        try:
            share = Fraction(self.ownership_share if self.ownership_share is not None else "1")
        except (ValueError, ZeroDivisionError) as exc:
            raise ValueError("소유지분은 1/2와 같은 양의 비율이어야 합니다.") from exc
        if not 0 < share <= 1:
            raise ValueError("소유지분은 0 초과 1 이하여야 합니다.")
        return self.official_price * share


class HousingAssessment(BaseModel):
    """같은 납세자의 해당 연도 주택분 계산명세서에서 확인한 금액(원)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    year: StrictInt
    source: Label = Field(description="자료의 종류. 예: 주택분 종합부동산세 계산명세서")
    tax_base: Nonnegative | None = None
    property_tax_credit: Nonnegative | None = Field(default=None, description="명세서의 공제할 재산세액")
    assessed_property_tax: Nonnegative | None = Field(default=None, description="도시지역분·부가세목 제외 주택분 부과 본세 합계")
    overlap_standard_tax: Nonnegative | None = Field(default=None, description="종부세 과세표준에 대한 표준세율 재산세액")
    total_standard_tax: Positive | None = Field(default=None, description="주택을 합산한 총표준세율 재산세액")
    cap_deduction: Nonnegative | None = Field(default=None, description="명세서에서 확인한 주택분 세부담상한 초과 차감액")

    def credit(self, assessed_tax: int | None) -> int | None:
        parts = (assessed_tax, self.overlap_standard_tax, self.total_standard_tax)
        if self.property_tax_credit is not None and any(x is not None for x in parts):
            raise ValueError("명세서의 공제할 재산세액과 안분 구성액은 한 방식으로 입력하세요.")
        if all(x is not None for x in parts):
            if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
                assert assessed_tax is not None and self.overlap_standard_tax is not None and self.total_standard_tax is not None  # parts 전부 None 아님을 바로 위에서 확인
            if self.overlap_standard_tax > self.total_standard_tax:
                raise ValueError("과세표준 표준세율 재산세액이 총표준세율 재산세액을 초과합니다.")
            return floor_won(assessed_tax, self.overlap_standard_tax, div=self.total_standard_tax)
        return self.property_tax_credit


def _tax_bands(tax_base, brackets, group):
    bands = []
    lower = 0
    for row in brackets:
        upper = row["상한_원"]
        rate = row[f"{group}_천분율"]
        amount = tax_base - lower if upper is None else min(tax_base, upper) - lower
        bands.append({
            "하한": lower, "상한": upper, "적용금액": amount,
            "세율_천분율": rate, "세액": floor_won(amount, rate, div=1000),
        })
        if upper is None or tax_base <= upper:
            break
        lower = upper
    return bands


def _years_at(start, stated_years, as_of, label):
    if start is None:
        return stated_years
    if start > as_of:
        raise ValueError(f"{label} 기준일이 과세기준일보다 늦습니다.")
    years = full_years(start, as_of)
    if stated_years is not None and years != stated_years:
        raise ValueError(f"{label} 날짜와 입력 연수가 일치하지 않습니다.")
    return years


def _credit_rate(years, thresholds):
    if years is None:
        return None
    return max((rate for low, rate in thresholds if years >= low), default=0)


def _legal_basis(edition, day):
    sources = {}
    for law in ("종합부동산세법", "종합부동산세법 시행령", "농어촌특별세법"):
        number, effective, seq = edition[law]
        sources[law] = {
            "공포번호": number, "시행일": effective, "원문": f"https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq={seq}",
        }
    return {
        "as_of": day.isoformat(), "법령확인일": _RULES["확인일"], "연도별 시행본": sources,
        "적용례": edition["적용례"], **_RULES["근거조문"],
    }


@validate_call
def housing_holding_tax(
    year: StrictInt, *,
    homes: list[HousingHome] | None = None,
    assessment: HousingAssessment | None = None,
    house_count: Positive | None = None,
    one_household_one_home: StrictBool | None = None,
    birth_date: date | None = None,
    age: Nonnegative | None = None,
    holding_years: Nonnegative | None = None,
    as_of: date | None = None,
    scope: str = "개인 일반주택",
    request: str = "산출내역",
) -> dict:
    """개인 일반주택의 종부세. 연도별 6월 1일 기준이며 특례·감면·가산액은 지원 밖이다.

    homes에는 납세자 1인의 일반주택 전체를, 또는 assessment.tax_base와 house_count를 넣는다.
    one_household_one_home은 일반 1세대 1주택 요건을 확인한 값이다. age와 holding_years는
    과세기준일의 만 나이·만 보유연수다. 공제할 재산세액과 상한 초과 차감액의 미입력은 미확인이다.
    request가 고지세액 또는 세부담상한이면 담당자 확인 사항만 반환한다.
    """
    years = _RULES["연도"]
    support = {
        "과세연도": list(map(int, years)),
        "대상": "개인의 국내 일반주택 및 요건이 확인된 일반 1세대 1주택",
        "지원 밖": ["토지분", "법인", "합산배제·감면·신탁·공동명의 등 특례 판정", "이자상당가산액·가산세",
                  "세부담상한 자체 계산", "고지세액 확정"],
    }
    issues = []
    if str(year) not in years:
        issues.append(f"{year}년 과세기준일의 법령과 부칙 적용례")
    if scope != "개인 일반주택":
        issues.append(f"{scope}의 납세의무·과세대상 구분 및 특례")
    if homes:
        issues.extend(f"{home.home_id}의 {home.kind} 과세 구분" for home in homes if home.kind != "일반주택")
    if request != "산출내역":
        issues.append({
            "세부담상한": "해당 연도와 직전 연도의 주택분 총세액상당액 및 세부담상한 초과액",
            "고지세액": "세부담상한, 가산액, 고지서의 최종 결정·징수 내역",
        }.get(request, f"{request}의 계산 범위"))
    if issues:
        outside: dict[str, Any] = {"상태": "지원 밖", "요청연도": year, "지원범위": support, "확인할 항목": issues,
                   "인계": "관할 세무서 종합부동산세 담당자에게 해당 연도 자료 확인"}
        if str(year) in years and request in ("고지세액", "세부담상한") and scope == "개인 일반주택":
            outside["근거"] = _legal_basis(years[str(year)], date(year, 6, 1))
        return outside

    day = date(year, 6, 1)
    if as_of is not None and as_of != day:
        raise ValueError(f"해당 연도의 과세기준일은 {day}입니다.")
    edition = years[str(year)]
    rule = _RULES["규칙표"][edition["규칙"]]
    result: dict[str, Any] = {}
    response: dict[str, Any] = {
        "상태": "자료 필요", "결과": result, "지원범위": support, "근거": _legal_basis(edition, day),
    }
    if assessment is not None:
        if assessment.year != year:
            raise ValueError("고지자료 연도와 과세연도가 다릅니다.")
        result["자료 출처"] = assessment.source
    base = assessment.tax_base if assessment else None
    assessed_tax = assessment.assessed_property_tax if assessment else None
    if homes is not None:
        if not homes or len({home.home_id for home in homes}) != len(homes):
            raise ValueError("주택 목록은 비어 있거나 동일한 주택이 중복될 수 없습니다.")
        if any(home.year != year for home in homes):
            raise ValueError("공시가격 기준연도와 과세연도가 다릅니다.")
        if any(home.acquisition_date and home.acquisition_date > day for home in homes):
            raise ValueError("과세기준일 이후 취득한 주택이 포함되어 있습니다.")
        if house_count is not None and house_count != len(homes):
            raise ValueError("일반주택 목록과 세율 판정용 주택 수가 일치해야 합니다.")
        house_count = len(homes)
        amounts = [home.assessed_property_tax for home in homes]
        if any(amount is not None for amount in amounts):
            if None in amounts:
                raise ValueError("주택별 재산세 본세는 같은 납세자의 모든 주택에 입력해야 합니다.")
            total = sum(cast("list[int]", amounts))  # None이 있으면 바로 위에서 ValueError
            if assessed_tax is not None and assessed_tax != total:
                raise ValueError("주택별 재산세 본세의 합계가 명세서의 주택분 본세와 다릅니다.")
            assessed_tax = total
    property_credit = assessment.credit(assessed_tax) if assessment else None
    if house_count is None or (house_count == 1 and one_household_one_home is None):
        response["필요자료"] = ["세율 판정용 주택 수 및 6월 1일 현재 1세대 1주택 해당 여부"]
        return response
    if one_household_one_home and house_count != 1:
        raise ValueError("일반 1세대 1주택은 주택 수가 1이어야 합니다. 주택 수 제외 특례는 지원 밖입니다.")

    if homes:
        price = sum(home.taxable_price() for home in homes)
        deduction = rule["기본공제_원"]["1세대1주택" if one_household_one_home else "일반"]
        ratio = rule["공정시장가액비율_pct"]
        computed = floor_won(max(0, price - deduction), ratio, div=100)
        if base is not None and base != computed:
            raise ValueError("공시가격으로 계산한 과세표준과 명세서의 주택분 과세표준이 다릅니다.")
        base = computed
        result.update({"입력경로": "공시가격", "귀속 공시가격 합계_원미만버림": floor_won(price),
                       "기본공제": deduction, "공정시장가액비율_pct": ratio})
    elif base is not None:
        result["입력경로"] = "명세서 과세표준"
    else:
        response["필요자료"] = ["주택별 공시가격 또는 명세서의 주택분 과세표준"]
        return response

    group = "2주택 이하" if house_count <= 2 else "3주택 이상"
    bands = _tax_bands(base, rule["세율구간"], group)
    gross = sum(band["세액"] for band in bands)
    result.update({"과세표준": base, "주택 수": house_count, "세율표": group, "세율구간": bands,
                   "재산세 공제 전 종합부동산세액": gross})
    if property_credit is None and gross:
        parts = {
            "해당 연도 주택분 부과 본세": assessed_tax,
            "과세표준 표준세율 재산세액": assessment.overlap_standard_tax if assessment else None,
            "총표준세율 재산세액": assessment.total_standard_tax if assessment else None,
        }
        missing = "·".join(name for name, value in parts.items() if value is None)
        response["필요자료"] = [f"명세서의 공제할 재산세액 또는 안분에 필요한 {missing}"]
        return response
    if property_credit is not None and property_credit > gross:
        raise ValueError("공제할 재산세액이 재산세 공제 전 종합부동산세액을 초과합니다.")
    property_credit = property_credit or 0
    credit_base = gross - property_credit
    result.update({"공제할 재산세액": property_credit, "산출세액": credit_base})
    if assessment is not None and assessment.total_standard_tax is not None and assessed_tax is not None:
        result["재산세 안분 입력"] = {"주택분 부과 본세": assessed_tax,
                                "과세표준 표준세율 재산세액": assessment.overlap_standard_tax,
                                "총표준세율 재산세액": assessment.total_standard_tax}

    age_rate = holding_rate = 0
    if one_household_one_home:
        age = _years_at(birth_date, age, day, "연령")
        start = homes[0].acquisition_date if homes else None
        holding_years = _years_at(start, holding_years, day, "보유기간")
        missing_inputs = [name for name, value in (("만 나이 또는 생년월일", age), ("만 보유연수 또는 취득일", holding_years))
                          if value is None]
        if credit_base and missing_inputs:
            response["필요자료"] = missing_inputs
            return response
        age_rate = _credit_rate(age, rule["고령자_만나이_pct"])
        holding_rate = _credit_rate(holding_years, rule["장기보유_만연수_pct"])
    limit = rule["세액공제한도_pct"]
    rate = None if age_rate is None or holding_rate is None else min(limit, age_rate + holding_rate)
    credit = floor_won(credit_base, rate, div=100) if credit_base else 0
    before_cap = credit_base - credit
    if one_household_one_home and start and held_years(start, day) != holding_years:
        response["보유기간 경계"] = (f"취득일 {start}을 넣어 세면 과세기준일에 만 {held_years(start, day)}년, 다음 날부터 세면 만 {holding_years}년 — "
                              "종합부동산세 보유기간에 취득일을 넣는지 정한 규정·회신을 확인하지 못해 다음 날부터 센 값으로 계산함(양도소득세는 취득일을 넣음). 관할 세무서에 확인")
    result.update({"고령자공제율_pct": age_rate, "장기보유공제율_pct": holding_rate,
                   "고령자공제액_합산한도전": floor_won(credit_base, age_rate, div=100) if credit_base else 0,
                   "장기보유공제액_합산한도전": floor_won(credit_base, holding_rate, div=100) if credit_base else 0,
                   "합산한도_pct": limit,
                   "적용공제율_pct": rate, "1세대 1주택 세액공제": credit, "세부담상한 전 종합부동산세액": before_cap})
    cap = assessment.cap_deduction if assessment else None
    if cap is None and before_cap:
        response["필요자료"] = ["명세서에서 확인한 주택분 세부담상한 초과 차감액(해당 없으면 0원)"]
        response["인계"] = "관할 세무서 종합부동산세 담당자에게 전년·당해 연도 총세액상당액 확인"
        return response
    if cap is not None and cap > before_cap:
        raise ValueError("확인된 상한 차감액이 상한 전 주택분 종합부동산세액을 초과합니다.")
    rural_base = before_cap - (cap or 0)
    result.update({"확인된 상한 차감액": cap, "상한 차감 후 주택분 종합부동산세액": rural_base,
                   "농어촌특별세 과세표준": rural_base,
                   "농어촌특별세율_pct": rule["농어촌특별세율_pct"],
                   "농어촌특별세 산출세액": floor_won(rural_base, rule["농어촌특별세율_pct"], div=100)})
    response["상태"] = "산출내역"
    return response
