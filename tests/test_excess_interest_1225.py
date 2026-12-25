"""지급이자 손금불산입 적용 순서(국조법 제22조·제24조~제26조) — 손계산 대조."""
from tests._helpers import call, call_raw, dumps


def ex(**a): return call_raw("excess_interest_limits", a)
BASE = dict(year=2026, interest_paid=5_000_000_000, interest_received=500_000_000, income=6_000_000_000, depreciation=2_000_000_000)


def test_earnings_stripping_cap():
    # 순이자비용 50억 − 5억 = 45억. 조정소득금액 = 60억 + 20억 + 45억 = 125억. 한도 30% = 37.5억. 손금불산입 45억 − 37.5억 = 7.5억(기타사외유출)
    r = ex(**BASE)["결과"]
    assert (r["순이자비용"], r["조정소득금액"], r["제24조 한도(30%)"], r["제24조 손금불산입액"]) == (4_500_000_000, 12_500_000_000, 3_750_000_000, 750_000_000)
    assert (r["적용 규정"], r["손금불산입액"], r["소득처분"]) == ("제24조", 750_000_000, "기타사외유출")
    # 한도 안이면 해당 없음
    r = ex(**(BASE | {"interest_paid": 1_000_000_000}))["결과"]
    assert (r["제24조 손금불산입액"], r["적용 규정"], r["손금불산입액"]) == (0, "해당 없음", 0)
    # 조정소득금액이 음수면 영(시행령 제54조④) → 순이자비용 전액. 수취이자가 더 많으면 순이자비용 영(제54조①)
    r = ex(year=2026, interest_paid=1_000_000_000, interest_received=0, income=-5_000_000_000, depreciation=500_000_000)["결과"]
    assert (r["조정소득금액"], r["제24조 손금불산입액"]) == (0, 1_000_000_000)
    assert ex(year=2026, interest_paid=1, interest_received=2, income=0, depreciation=0)["결과"]["순이자비용"] == 0


def test_only_the_larger_of_thin_cap_and_cap_applies():
    # 제26조①: 큰 것 하나만, 같으면 제22조
    r = ex(**BASE, thin_cap_disallowed=1_000_000_000)
    assert (r["결과"]["적용 규정"], r["결과"]["손금불산입액"]) == ("제22조", 1_000_000_000) and "제26조제1항" in dumps(r["판단"])
    assert ex(**BASE, thin_cap_disallowed=500_000_000)["결과"]["적용 규정"] == "제24조"
    assert ex(**BASE, thin_cap_disallowed=750_000_000)["결과"]["적용 규정"] == "제22조"
    # 금융·보험업은 제24조 적용 배제(제24조③) — 과소자본만
    r = ex(**BASE, thin_cap_disallowed=100, financial=True)["결과"]
    assert (r["제24조 손금불산입액"], r["적용 규정"], r["손금불산입액"]) == (0, "제22조", 100)


def test_order_and_scope():
    r = ex(**BASE, hybrid_untaxed=200_000_000)
    assert [s["순서"] for s in r["결과"]["적용 순서"]] == [1, 2, 3] and "제25조" in r["결과"]["적용 순서"][1]["규정"] and "제26조제2항" in dumps(r["판단"])
    assert "조문 MCP" in dumps(r["주의"])
    assert "error" in ex(**(BASE | {"year": 2018}))
    # 제22조에는 지급보증으로 제3자에게서 빌린 금액의 이자도 들어가므로(제22조②3호) 국외특수관계인 지급이자보다 클 수 있다 — 막지 않는다
    r = ex(**BASE, thin_cap_disallowed=6_000_000_000)
    assert (r["결과"]["적용 규정"], r["결과"]["손금불산입액"]) == ("제22조", 6_000_000_000) and "제22조제2항제3호" in dumps(r["주의"])
    assert call("find_tool", {"query": "소득 대비 과다이자 손금불산입"})["결과"]["후보"][0]["도구"] == "excess_interest_limits"


def test_year_notes_1225b():
    a = dict(interest_paid=100, interest_received=0, income=100, depreciation=0)
    note = "2027년분은 개정 여부를 조문 MCP에서 확인"
    assert note in dumps(ex(year=2027, **a)["주의"]) and note not in dumps(ex(year=2026, **a)["주의"])
    assert "2025.2.28. 개정 전" in dumps(ex(year=2024, **a)["주의"]) and "2025.2.28. 개정 전" not in dumps(ex(year=2025, **a)["주의"])
    assert "시행령 제60조의2" in dumps(ex(year=2026, **a)["주의"])
