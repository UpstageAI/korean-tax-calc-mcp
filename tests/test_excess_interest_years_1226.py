"""소득 대비 과다이자 — 사업연도(개시일)별 조문: 2019~2020 구 제15조의2·제16조, 2021 새 조문(음수 영 규정 전), 2022~ 음수 영, 2025~ 순서·시행령 개정."""
import pytest

from tests._helpers import call_raw, dumps


def ex(**a): return call_raw("excess_interest_limits", a)
NEG = dict(interest_paid=1_000_000_000, interest_received=0, income=-5_000_000_000, depreciation=500_000_000)
BASE = dict(interest_paid=5_000_000_000, interest_received=500_000_000, income=6_000_000_000, depreciation=2_000_000_000)


@pytest.mark.parametrize("year", [2019, 2020, 2021])
def test_negative_adjusted_income_kept_before_2022(year):
    # 조정소득금액 = −50억 + 5억 + 10억 = −35억. 음수 영 규정(시행령 제54조④)은 2022.1.1. 이후 개시분부터라 음수 그대로, 한도 −10.5억.
    # 손금불산입은 순이자비용 10억까지(해석 — 확인할 것)
    r = ex(year=year, **NEG)
    assert (r["결과"]["조정소득금액"], r["결과"]["제24조 한도(30%)"], r["결과"]["제24조 손금불산입액"]) == (-3_500_000_000, -1_050_000_000, 1_000_000_000)
    assert "음수 그대로" in dumps(r["판단"]) and "해석" in dumps(r["확인할 것"])


@pytest.mark.parametrize("year", [2022, 2025, 2026])
def test_negative_adjusted_income_zero_from_2022(year):
    r = ex(year=year, **NEG)
    assert (r["결과"]["조정소득금액"], r["결과"]["제24조 한도(30%)"], r["결과"]["제24조 손금불산입액"]) == (0, 0, 1_000_000_000)
    assert "확인할 것" not in r


@pytest.mark.parametrize("year", [2019, 2020, 2021, 2022, 2024, 2025, 2026])
def test_same_amount_every_year_when_positive(year):
    # 문언이 같은 계산 — 순이자 45억, 조정소득 125억, 한도 37.5억, 불산입 7.5억
    r = ex(year=year, **BASE)["결과"]
    assert (r["순이자비용"], r["조정소득금액"], r["제24조 한도(30%)"], r["제24조 손금불산입액"], r["소득처분"]) == (4_500_000_000, 12_500_000_000, 3_750_000_000, 750_000_000, "기타사외유출")


def test_old_article_numbers_2019_2020():
    r = ex(year=2020, **BASE, thin_cap_disallowed=750_000_000)
    assert r["결과"]["적용 규정"] == "구 제14조"            # 구 제16조①: 같으면 제14조
    assert "법률(2020.12.22. 전부개정 전) 제16조제1항" in dumps(r["판단"]) and "구 국제조세조정에 관한 법률" in r["근거"]
    assert ex(year=2019, **BASE)["결과"]["적용 규정"] == "구 제15조의2"
    assert ex(year=2021, **BASE)["결과"]["적용 규정"] == "제24조"


def test_order_text_by_year():
    last = lambda y: ex(year=y, **BASE)["결과"]["적용 순서"][-1]["규정"]
    assert last(2019).startswith("구 제4조(") and "제4조의2" not in last(2019)          # 구 제16조② 2019.1.1. 시행본
    assert "구 제4조·제4조의2" in last(2020)                                            # 2019.12.31. 개정
    assert "법인세법 제40조" not in last(2024) and "법인세법 제40조" in last(2025)       # 2024.12.31. 개정, 2025.1.1. 이후 개시분
    assert "구 국제조세조정에 관한 법률 제16조제2항" in dumps(ex(year=2019, **BASE)["판단"]) and "제26조제2항" in dumps(ex(year=2024, **BASE)["판단"])


def test_hybrid_label_by_year():
    old = ex(year=2020, **BASE, hybrid_untaxed=100)["결과"]["적용 순서"][1]
    new = ex(year=2021, **BASE, hybrid_untaxed=100)["결과"]["적용 순서"][1]
    assert "구 제15조의3" in old["규정"] and "지급한 사업연도에 손금불산입" in old["적용"]
    assert "제25조" in new["규정"] and "익금산입" in new["적용"]


def test_financial_scope_and_income_notes_by_year():
    assert "지주회사 제외 단서 없음" in dumps(ex(year=2024, **BASE, financial=True)["판단"])
    assert "금융지주회사가 아닌 지주회사는 제외" in dumps(ex(year=2025, **BASE, financial=True)["판단"])
    assert "구 시행령 제28조의3제5항" in dumps(ex(year=2019, **BASE, financial=True)["판단"])
    assert "시행령 제60조의2" in dumps(ex(year=2025, **BASE)["주의"]) and "시행령 제60조의2는 빠짐" in dumps(ex(year=2023, **BASE)["주의"])
    r = ex(year=2019, **BASE)
    assert "정하지 않음" in dumps(r["주의"]) and "확인할 것" in r and "최근 차입한 금액부터" in dumps(r["주의"])
    assert "2022.2.15. 신설" in dumps(ex(year=2021, **BASE)["주의"])
    assert "error" in ex(year=2018, **BASE) and "error" in ex(year=2028, **BASE)


def test_no_negative_note_without_net_interest_or_when_financial():
    # 순이자비용 0이거나 금융업 배제면 낼 손금불산입액이 없으므로 음수 판단·확인할 것을 붙이지 않음
    r = ex(year=2019, interest_paid=0, interest_received=0, income=-100, depreciation=0)
    assert "해석" not in dumps(r.get("확인할 것", [])) and "조정소득금액이 음수" not in dumps(r["판단"])
    r = ex(year=2021, **NEG, financial=True)
    assert "확인할 것" not in r and r["결과"]["제24조 손금불산입액"] == 0
    assert "부칙 제24조" in dumps(ex(year=2020, **BASE, hybrid_untaxed=1)["결과"]["적용 순서"]) and "부칙 제24조" in dumps(ex(year=2021, **BASE, hybrid_untaxed=1)["주의"])
