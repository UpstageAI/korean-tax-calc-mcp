"""일반 주택 한 채의 재산세. 과세기준일은 해당 연도 6월 1일."""
from __future__ import annotations

from datetime import date
from typing import Any

from . import errors
from . import calc_deadline as DL
from .verified2027 import YEAR_2027_START
from .rate_table import select_rate, year_values
from .exact import exact, floor_won

_PRICE_BREAKS = (300_000_000, 600_000_000)
# 1세대 1주택의 가격대별 비율. None이면 해당 연도 시행령 제109조의 일반 비율을 사용한다.
_MARKET_RATES = {
    year: tuple(rates) if rates is not None else None
    for year, rates in year_values("vat_local.housing_market").items()
}
_HISTORICAL_BASIS = year_values("vat_local.housing_historical_basis")
# 법 제111조제1항제3호나목 및 제111조의2제1항. 하한, 기본세액, 한계세율.
_STANDARD_TAX = (
    (300_000_000, 570_000, "0.004"),
    (150_000_000, 195_000, "0.0025"),
    (60_000_000, 60_000, "0.0015"),
    (0, 0, "0.001"),
)
_SPECIAL_TAX = (
    (300_000_000, 420_000, "0.0035"),
    (150_000_000, 120_000, "0.002"),
    (60_000_000, 30_000, "0.001"),
    (0, 0, "0.0005"),
)
_BASIS = {
    "공시가격·과세기준일": "지방세법 제4조제1항·제114조",
    "공정시장가액비율·1세대 1주택": "지방세법 제110조제1항, 시행령 제109조제1항제2호·제110조의2",
    "과세표준상한": "지방세법 제110조제3항, 시행령 제109조의2",
    "세율": "지방세법 제111조제1항제3호나목·제111조의2제1항, 법률 제17769호 부칙 제2조(개정된 유효기간)",
    "세부담상한": "지방세법 종전 제122조, 법률 제19230호 부칙 제1조·제15조, 지방세법 시행령 제118조",
    "도시지역분·지방교육세": "지방세법 제112조제1항·제151조제1항제6호",
    "납기·분할납부": "지방세법 제115조제1항제3호·제118조, 시행령 제116조",
}


_CURRENT_TEXT = " (2026-12-26 현재 시행본 기준 안내 — 해당 연도 시행본의 글자는 조문 MCP에서 확인하세요.)"


def residential_property_tax(
    year: int,
    official_price: int,
    one_household_one_home: bool,
    taxed_before_2024: bool,
    prior_official_price: int | None,
    urban_area: bool = False,
    prior_tax_equivalent: int | None = None,
    prior_urban_tax_equivalent: int | None = None,
    july_lump_sum: bool = False,
) -> dict:
    basis = {"과세기준일": f"{year}-06-01", "법령 확인 기준일": "2026-12-03", **_BASIS}
    if year not in _MARKET_RATES:
        return errors.with_kind({"error": "2021~2029년분만 지원합니다.", "미확인": "해당 연도 적용 규정 ○○○", "근거": basis}, errors.year_kind(year))
    amounts = (prior_official_price, prior_tax_equivalent, prior_urban_tax_equivalent)
    if official_price <= 0 or any(amount is not None and amount < 0 for amount in amounts):
        raise ValueError("공시가격은 양수, 직전 연도 입력 금액은 0 이상이어야 합니다.")
    if prior_official_price == 0:
        raise ValueError("직전 연도 공시가격은 양수여야 합니다. 직전 연도 공시가격이 없는 주택이면 비워 두세요(시행령 제109조의2제1항).")

    price_tier = sum(official_price > threshold for threshold in _PRICE_BREAKS)
    reduced_rates = _MARKET_RATES[year]
    market_rate = reduced_rates[price_tier] if one_household_one_home and reduced_rates else "0.60"
    raw_base = exact(official_price) * exact(market_rate)
    historical = year in _HISTORICAL_BASIS
    prior_base = base_cap = None
    if historical:
        basis.update({
            "법령 확인 기준일": "2026-12-21",
            "공정시장가액비율·1세대 1주택": _HISTORICAL_BASIS[year] + ", 시행령 제110조의2",
            "과세표준상한": "적용 전(법률 제19230호 부칙 제1조제2호, 2024-01-01 시행)",
            "세율": "지방세법 제111조·제111조의2, 법률 제18294호 부칙 제1~3조(2021-06-01 성립분부터)",
            "세부담상한": "해당 연도 지방세법 제122조, 시행령 제118조",
        })
    else:
        prior_price = official_price if prior_official_price is None else prior_official_price
        prior_base = exact(prior_price) * exact(market_rate)
        base_cap = prior_base + raw_base * exact("0.05")
    tax_base = floor_won(raw_base if base_cap is None else min(raw_base, base_cap))

    special_limit = select_rate("vat_local.housing_special", int(year))
    special = special_limit is not None and one_household_one_home and official_price <= special_limit.value
    brackets = _SPECIAL_TAX if special else _STANDARD_TAX
    lower, fixed, marginal_rate = next(row for row in brackets if tax_base >= row[0])
    gross_tax = fixed + floor_won(tax_base - lower, marginal_rate)
    gross_urban_tax = floor_won(tax_base, "0.0014") if urban_area else 0

    transition = taxed_before_2024 and select_rate("vat_local.housing_burden_transition", int(year)) is not None
    burden_rate = (105, 110, 130)[price_tier] if historical or transition else None
    result = {
        "공정시장가액비율": market_rate,
        "상한_전_과세표준": floor_won(raw_base),
        "직전_연도_과세표준_상당액": None if prior_base is None else floor_won(prior_base),
        "과세표준상한액": None if base_cap is None else floor_won(base_cap),
        "과세표준상한_적용": base_cap is not None and raw_base > base_cap,
        **({} if historical else {"직전_공시가격_입력": prior_official_price is not None}),
        "과세표준": tax_base,
        "1세대_1주택_특례세율_적용": special,
        "한계세율": marginal_rate,
        "재산세_산출세액": gross_tax,
        "도시지역분_산출세액": gross_urban_tax,
        "세부담상한_경과조치_대상": transition,
        "세부담상한율": burden_rate,
    }
    notes = [
        "일반 주택 한 채의 표준세율 기준 계산입니다. 조례 가감세율, 감면, 지분 안분, 지역자원시설세는 별도입니다.",
    ]
    if historical:
        notes.append("2021~2023년에는 과세표준상한이 없고, 당시 세부담상한은 직전 연도 세액 상당액을 기준으로 적용합니다.")
    else:
        notes.append("직전 공시가격이 없는 주택은 해당 연도 공시가격을 사용합니다(시행령 제109조의2제1항)."
                     + ("" if prior_official_price is not None else
                        " prior_official_price를 넣지 않아 '직전 공시가격 없음'으로 계산했습니다 — 직전 연도 공시가격이 있는 주택이면 넣어 다시 계산하세요(과세표준상한이 달라질 수 있음)."))
    if urban_area:
        notes.append("도시지역분은 표준 1천분의 1.4로 계산했습니다. 조례로 1천분의 2.3까지 다르게 정할 수 있습니다(지방세법 제112조제2항) — 해당 지방자치단체 조례를 확인하세요." + _CURRENT_TEXT * (year in _HISTORICAL_BASIS))
    if special:
        notes.append("1세대 1주택 특례세율은 ① 조례로 가감한 세율을 적용한 세액이 특례세율 세액보다 적으면 적용하지 않고(지방세법 제111조의2제3항), "
                     "② 지방세특례제한법의 재산세 경감 규정(같은 법 제92조의2의 자동이체 등 납부 세액공제는 제외)과 겹치면 경감 효과가 큰 것 하나만 적용합니다(같은 조 제4항) "
                     "— 이 도구는 두 경우를 판정하지 않습니다." + _CURRENT_TEXT * historical)
    elif special_limit is None and one_household_one_home and official_price <= 900_000_000:
        notes.append("1세대 1주택 특례세율은 2026년 성립분까지만 적용되어(법률 제17769호 부칙 제2조 — 시행일부터 6년이 되는 날까지 성립한 납세의무) 일반 세율로 계산했습니다.")
    if burden_rate is not None:
        notes.append("직전 연도 세액 상당액은 지방세법 시행령 제118조에 따라 산정한 값을 넣습니다 — 직전 연도의 법령과 과세표준으로 산출한 세액이고, "
                     "직전 연도에 같은 납세의무자에게 그 주택에 과세된 세액이 있으면 그 세액(제2호가목). "
                     "다만 올해 1세대 1주택 특례세율·조례 가감세율·비과세·감면이 적용되는지가 직전 연도와 다르면 직전 연도에도 올해와 같게 보고 계산합니다(제3호). "
                     "직전 연도에 특례세율을 적용받은 주택이 올해 시가표준액 9억원 초과로 일반 세율이 되면(납세의무자 동일) 제3호에도 불구하고 직전 연도에 과세된 세액입니다(제4호). "
                     "실제 과세된 세액이 없어 계산한 세액(제2호가목 본문·나목·다목)이 주택가격이 비슷한 인근 주택에 실제 과세된 세액과 현저히 다르면 그 세액을 고려합니다(제2호라목). 이 도구는 넣은 값을 그대로 씁니다." + _CURRENT_TEXT * historical)
    if year >= YEAR_2027_START.year:
        notes.append("2027~2029년분은 확인 기준일까지 공포된 규정 기준입니다. 이후 개정에 따라 결과가 달라질 수 있습니다.")

    # 재산세액 상당액은 시행령 제118조에 따라 산정한 값을 구분해서 받는다.
    tax_cap = urban_cap = None
    if burden_rate is not None:
        if prior_tax_equivalent is None or (urban_area and prior_urban_tax_equivalent is None):
            return {
                "결과": result,
                "미확인": "직전 연도 재산세액 상당액(본세 및 해당 시 도시지역분) ○○○",
                "주의": notes + ["직전 연도 세액 상당액을 입력해야 세부담상한 적용 후 세액을 확정할 수 있습니다."],
                "근거": basis,
            }
        tax_cap = floor_won(prior_tax_equivalent, burden_rate, div=100)
        if urban_area:
            urban_cap = floor_won(prior_urban_tax_equivalent, burden_rate, div=100)

    tax = gross_tax if tax_cap is None else min(gross_tax, tax_cap)
    urban_tax = gross_urban_tax if urban_cap is None else min(gross_urban_tax, urban_cap)
    education_tax = floor_won(tax, "0.20")
    property_tax = tax + urban_tax
    total = property_tax + education_tax
    result.update({
        "본세_세부담상한액": tax_cap,
        "도시지역분_세부담상한액": urban_cap,
        "세부담상한_적용": tax < gross_tax or urban_tax < gross_urban_tax,
        "재산세_본세": tax,
        "도시지역분": urban_tax,
        "재산세액": property_tax,
        "지방교육세": education_tax,
        "연간_합계세액": total,
    })

    lump_sum = july_lump_sum and property_tax <= 200_000
    # 정기분 안분 금액. 분할납부 기준은 지방교육세를 뺀 재산세액이다.
    july_tax = property_tax if lump_sum else property_tax // 2
    july_education = education_tax if lump_sum else education_tax // 2
    schedule: list[dict[str, Any]] = [{
        "법정납기": f"{year}-07-16 ~ {year}-07-31",
        "납부기한": date(year, 7, 31),
        "재산세액": july_tax,
        "지방교육세": july_education,
    }]
    if not lump_sum:
        schedule.append({
            "법정납기": f"{year}-09-16 ~ {year}-09-30",
            "납부기한": date(year, 9, 30),
            "재산세액": property_tax - july_tax,
            "지방교육세": education_tax - july_education,
        })
    for notice in schedule:
        applied, roll_note, outside = DL.local_due(notice["납부기한"], "납기 말일")
        notice["납부기한"] = applied.isoformat()
        for extra in (roll_note, outside):
            if extra and extra not in notes:
                notes.append(extra)
        amount = notice["재산세액"]
        notice["합계세액"] = amount + notice["지방교육세"]
        notice["분할납부_가능_최대액"] = max(0, amount - 2_500_000) if amount <= 5_000_000 else amount // 2
    result["정기분_안분"] = schedule
    notes.append("정기분은 원 단위 안분입니다. 고지서별 끝수·소액 징수면제는 실제 고지에서 확인합니다.")
    months = 2 if historical else 3
    notes.append(f"분할납부는 납부기한까지 신청하며, 허용 기간은 납부기한 경과 후 {months}개월 이내입니다.")
    return {"결과": result, "주의": notes, "근거": basis}
