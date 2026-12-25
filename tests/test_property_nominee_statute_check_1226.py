"""재산세 도구 조문 대조(지방세법 제110조~제112조·제111조의2, 시행령 제109조의2·제118조 — 2026-12-26 조회)와
명의신탁 증여의제 증여세 신고기한의 휴일 넘김(국세기본법 제5조제1항)."""
import pytest

from korean_tax_calc_mcp.engine.calc_property_tax import residential_property_tax
from tests._helpers import call

BASE = dict(year=2026, official_price=500_000_000, one_household_one_home=True, taxed_before_2024=False, prior_official_price=480_000_000)


def notes(**over):
    return call("residential_property_tax", BASE | over)


def test_amounts_unchanged_and_special_rate_exceptions_are_noted():
    r = notes()
    # 5억 × 44% = 2.2억 → 120,000 + 7,000만 × 0.2% = 260,000 (제111조의2제1항)
    assert (r["결과"]["과세표준"], r["결과"]["재산세_본세"], r["결과"]["지방교육세"]) == (220_000_000, 260_000, 52_000)
    assert any("제111조의2제3항" in n and "같은 조 제4항" in n and "제92조의2" in n for n in r["주의"])
    assert r["결과"]["직전_공시가격_입력"] is True
    general = notes(one_household_one_home=False)
    assert not any("제111조의2제3항" in n for n in general["주의"])


def test_urban_area_ordinance_rate_is_noted_only_when_used():
    assert any("제112조제2항" in n and "2.3" in n for n in notes(urban_area=True)["주의"])
    assert not any("제112조제2항" in n for n in notes()["주의"])
    assert notes(urban_area=True)["결과"]["도시지역분"] == 308_000        # 2.2억 × 0.14%


def test_missing_prior_price_is_flagged_and_zero_is_rejected():
    r = notes(prior_official_price=None)
    assert r["결과"]["직전_공시가격_입력"] is False
    assert any("prior_official_price를 넣지 않아" in n for n in r["주의"])
    assert not any("prior_official_price를 넣지 않아" in n for n in notes()["주의"])
    # 시행령 제109조의2제1항: 직전 연도 시가표준액이 없으면 해당 연도 값 — 0원을 넣어 상한이 무너지지 않게 엔진에서도 막는다
    with pytest.raises(ValueError, match="양수"):
        residential_property_tax(2026, 500_000_000, True, False, 0)


def test_prior_tax_equivalent_guidance_only_when_burden_cap_applies():
    capped = notes(taxed_before_2024=True, prior_tax_equivalent=240_000)
    assert any("시행령 제118조" in n and "제3호에도 불구하고" in n and "제2호가목 본문·나목·다목" in n and "제2호라목" in n for n in capped["주의"])
    assert capped["결과"]["재산세_본세"] == 260_000 and capped["결과"]["본세_세부담상한액"] == 264_000   # 3억 초과 6억 이하 110%
    assert not any("시행령 제118조" in n for n in notes()["주의"])
    # 상한이 실제로 걸리는 경우: 직전 200,000원 × 110% = 220,000원 < 산출 260,000원
    bound = notes(taxed_before_2024=True, prior_tax_equivalent=200_000)
    assert (bound["결과"]["재산세_본세"], bound["결과"]["세부담상한_적용"], bound["결과"]["지방교육세"]) == (220_000, True, 44_000)
    # 2021~2023년분 안내에는 현행 시행본 기준임을 밝힘
    old = notes(year=2023, taxed_before_2024=True, prior_tax_equivalent=200_000, urban_area=True, prior_urban_tax_equivalent=300_000)
    assert sum("현재 시행본 기준 안내" in n for n in old["주의"]) == 3      # 도시지역분 조례 세율, 특례세율 예외, 시행령 제118조
    assert any("시행령 제118조" in n for n in old["주의"]) and any("제112조제2항" in n for n in old["주의"])
    assert all("현재 시행본 기준 안내" in n for n in old["주의"] if "시행령 제118조" in n or "제111조의2제3항" in n)
    assert not any("현재 시행본 기준 안내" in n for n in capped["주의"])


def test_special_rate_expiry_is_explained_from_2027():
    r = notes(year=2027)
    # 2027년분: 60% × 5억 = 3억, 상한 4.8억 × 60% + 3억 × 5% = 3.03억 → 과세표준 3억, 일반 세율 195,000 + 1.5억 × 0.25% = 570,000
    assert (r["결과"]["1세대_1주택_특례세율_적용"], r["결과"]["과세표준"], r["결과"]["재산세_본세"]) == (False, 300_000_000, 570_000)
    assert any("법률 제17769호 부칙 제2조" in n for n in r["주의"])
    assert not any("법률 제17769호 부칙 제2조" in n for n in notes(year=2027, one_household_one_home=False)["주의"])
    assert not any("법률 제17769호 부칙 제2조" in n for n in notes()["주의"])


@pytest.mark.parametrize("deemed, raw, due, rolled", [
    ("2026-02-10", "2026-05-31", "2026-06-01", True),     # 5.31. 일요일
    ("2026-03-10", "2026-06-30", "2026-06-30", False),
    ("2026-07-15", "2026-10-31", "2026-11-02", True),     # 10.31. 토요일
])
def test_nominee_gift_tax_due_rolls_over_holidays(deemed, raw, due, rolled):
    r = call("nominee_gift_tax", {"asset_value": 100_000_000, "deemed_gift_date": deemed})
    assert (r["결과"]["법정신고기한(이월 전)"], r["결과"]["법정신고기한"]) == (raw, due)
    assert r["결과"]["부과제척기간"]["법정신고기한(적용)"].startswith(due)
    assert any("국세기본법 제5조제1항" in n for n in r["주의"]) is rolled
