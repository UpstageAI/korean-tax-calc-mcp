"""지방세법상 등록면허세(등록분)와 지방교육세의 표준세율 계산."""
from __future__ import annotations

from typing import TYPE_CHECKING
from dataclasses import dataclass
from datetime import date

from . import errors
from .rate_table import select_rate, year_values
from .inputs import need, to_date


@dataclass(frozen=True)
class CorporateRates:
    minimum: int
    surcharge_multiplier: int
    per_mille: tuple[int, ...]


@dataclass(frozen=True)
class RegistrationRates:
    real_estate_other: int
    education_percent: int
    real_estate_rates: dict[str, int | None]
    corporate: CorporateRates | None = None


# 제28조제1항제1호 다목·라목·마목. None은 정액 등기이다.
def _registration_rates(values):
    corporate = values["corporate"]
    if corporate is not None:
        corporate = CorporateRates(corporate["minimum"], corporate["surcharge_multiplier"], tuple(corporate["per_mille"]))
    return RegistrationRates(
        values["real_estate_other"], values["education_percent"], values["real_estate_rates"],
        corporate,
    )


RATES_BY_YEAR = {
    year: _registration_rates(values) for year, values in year_values("vat_local.registration").items()
}
_RIGHTS_RATES = RATES_BY_YEAR[2027].real_estate_rates

REAL_ESTATE = {
    "소유권 보존": "가목",
    "소유권 이전(유상)": "나목1)",
    "소유권 이전(무상)": "나목2)",
    "소유권 이전(상속)": "나목2) 단서",
    "저당권 설정": "다목2)",
    "근저당권 설정": "다목2)",
    "전세권 설정": "다목4)",
    "가등기": "라목4)",
    "말소": "마목",
    "단순 변경": "마목",
}
CORPORATION = {
    "법인 설립": (0, "가목1)"),
    "법인 증자": (0, "가목2)"),
    "비영리법인 설립": (1, "나목1)"),
    "비영리법인 출자·재산 증가": (1, "나목2)"),
    "자산재평가적립금 증자": (2, "다목"),
}
OWNERSHIP = {"소유권 보존", "소유권 이전(유상)", "소유권 이전(무상)", "소유권 이전(상속)"}
CAPITAL_INCREASE = {"법인 증자", "비영리법인 출자·재산 증가", "자산재평가적립금 증자"}
UNSUPPORTED = {
    "면허분": ["지방세법 제23조제2호", "지방세법 제34조"],
    "주민세": ["지방세법 제74조", "지방세법 제78조·제81조·제84조의3"],
}


def calculate(
    registration_type: str,
    as_of: str,
    tax_base: int | None,
    count: int,
    metro_area: bool | None,
    exempt_industry: bool | None,
    within_metro_five_years: bool | None,
    taxable_ownership: bool | None,
    housing_acquisition_rate_bps: int | None,
) -> dict:
    kind = registration_type.strip()
    if kind in UNSUPPORTED:
        return {"상태": "지원하지 않음", "근거": UNSUPPORTED[kind]}
    need(kind in REAL_ESTATE or kind in CORPORATION or kind == "권리금액 변경",
         "registration_type에 도구 설명에 열거된 등기 종류를 입력하세요.")
    day = to_date("as_of", as_of)
    rates = RATES_BY_YEAR.get(day.year)
    errors.require_range(rates is not None, "as_of는 지원 연도(2026·2027년)의 등기일을 입력하세요.")
    if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
        assert rates is not None  # 바로 위 require_range에서 None이면 이미 예외
    edition = select_rate("vat_local.registration_edition", day)
    if edition is not None:
        need(kind in rates.real_estate_rates,
             "2027년은 부동산 저당권·근저당권·전세권 설정, 가등기, 과세 대상 말소만 확인했습니다.")
    need(count > 0, "count는 양의 정수여야 합니다.")

    basis = ["지방세법 제23조제1호"]
    context = {"기준일": day.isoformat(), "세율표 적용 시작일": date(day.year, 1, 1).isoformat()}
    if edition is not None:
        context["원문 확인일"] = "2026-12-21"
        context["적용 범위"] = "비과세·감면·중과에 해당하지 않는 부동산 등기의 표준세율"
        basis.extend([f"지방세법 {edition.value} 시행본", "지방세기본법 제34조제1항제2호가목",
                      "법률 제12153호 부칙 제2조 및 법률 제21308호 부칙 제1조"])
    if kind == "권리금액 변경":
        basis.extend(["지방세법 제27조", "지방세법 제28조제1항제1호다목·마목"])
        return {"상태": "판정 필요", "근거": basis, **context,
                "판단": "권리금액 변경 내용에 따라 비례세율 또는 그 밖의 등기 정액에 해당하는지 확인하세요."}

    corporate = kind in CORPORATION
    if corporate:
        rate_index, clause = CORPORATION[kind]
        rate = rates.corporate.per_mille[rate_index]
        minimum = rates.corporate.minimum
        basis.append(f"지방세법 제28조제1항제6호{clause}")
    else:
        clause = REAL_ESTATE[kind]
        rate = rates.real_estate_rates[kind]
        minimum = rates.real_estate_other
        basis.append(f"지방세법 제28조제1항제1호{clause}")
        if rate is not None:
            basis.append("지방세법 제27조제1항부터 제4항까지")

    if kind in OWNERSHIP and taxable_ownership is not True:
        if taxable_ownership is False:
            return {"상태": "지원하지 않음", "근거": basis, **context,
                    "판단": "제23조제1호에 따른 등록면허세 과세대상 등기를 입력하세요."}
        return {"상태": "판정 필요", "근거": basis, **context,
                "판단": "제23조제1호에 따른 등록면허세 과세대상인지 확인하세요."}

    multiplier = 1
    notes = []
    if corporate and metro_area is not False:
        basis.extend(["지방세법 제28조제2항제1호·제2호 및 제3항",
                      "지방세법 시행령 제44조·제45조"])
        if metro_area is None:
            notes.append("법령상 대도시 해당 여부를 확인하세요.")
        elif kind not in CAPITAL_INCREASE or within_metro_five_years is not False:
            if kind in CAPITAL_INCREASE and within_metro_five_years is None:
                notes.append("설립·휴면법인 인수·전입 후 5년 이내 증자에 해당하는지 확인하세요.")
            if exempt_industry is None:
                notes.append("대도시 중과 제외 업종 해당 여부를 확인하세요.")
            if exempt_industry is False:
                multiplier = rates.corporate.surcharge_multiplier
        if metro_area is True and exempt_industry is True:
            context["사후 중과"] = "등기 후 2년 이내 업종 변경·추가 시 제28조제3항 판정 필요"

    # 분모를 통일해 비례세액이 최저세액에 정확히 도달했는지 비교한다.
    denominator = 20_000
    rate_numerator = (rate or 0) * (denominator // 1_000)
    if kind == "소유권 이전(유상)":
        if housing_acquisition_rate_bps is None:
            notes.append("제11조제1항제8호 적용 주택인지 확인하고 해당 취득세율을 입력하세요. 해당 없으면 0을 입력하세요.")
        elif housing_acquisition_rate_bps > 0:
            need(100 <= housing_acquisition_rate_bps <= 300, "주택 취득세율은 100~300(1~3%)을 입력하세요.")
            rate_numerator = housing_acquisition_rate_bps
            basis.append("지방세법 제11조제1항제8호")
    if notes:
        return {"상태": "판정 필요", "근거": basis, "판단": notes, **context}

    minimum_applied = False
    if rate is None:
        amount_numerator = minimum * denominator
    else:
        need(tax_base is not None and tax_base > 0, "비례세율 등기는 건당 과세표준(양의 정수 원)이 필요합니다.")
        if TYPE_CHECKING:  # 타입 검사에만 쓰는 단언 — 실행 동작은 바꾸지 않음
            assert tax_base is not None  # 바로 위 need에서 확인
        proportional = tax_base * rate_numerator
        amount_numerator = max(proportional, minimum * denominator)
        minimum_applied = proportional < amount_numerator
        if minimum_applied:
            basis.append("지방세법 제28조제1항제6호가목1)" if corporate
                         else "지방세법 제28조제1항 단서 및 제1호마목")
    amount_numerator *= multiplier
    registration_tax = amount_numerator // denominator * count
    education_tax = amount_numerator * rates.education_percent // (denominator * 100) * count
    basis.append("지방세법 제151조제1항제2호")
    return {
        "상태": "계산 완료",
        "결과": {
            "등록면허세": registration_tax,
            "지방교육세": education_tax,
            "합계": registration_tax + education_tax,
            "건수": count,
            "최저세액 적용": minimum_applied,
            "중과 배수": multiplier,
        },
        "근거": list(dict.fromkeys(basis)),
        **context,
    }
