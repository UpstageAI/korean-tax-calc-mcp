"""통합고용세액공제 2027 과세연도 — 조세특례제한법 제29조의8(법률 제22152호), 부칙 제11조, 법률 제21223호 부칙 제34조."""
from tests._helpers import call

T = "integrated_employment_credit"
H = [{"year": 2024, "total": 10, "youth": 4}, {"year": 2025, "total": 12, "youth": 5},
     {"year": 2026, "total": 15, "youth": 7}, {"year": 2027, "total": 17, "youth": 8}]


def run(**kw):
    return call(T, {"year": 2027, "size": "중소기업", "headcounts": H, **kw})


def test_sme_three_layers_by_hand():
    r = run(prior_year_outside_capital_area=False)
    new, old = r["계산"]["최초_공제_과세연도별"]
    # A: 2026 대비 전체 2(청년등 1·외 1) → 700만 + 400만
    assert new["A_직전_대비"]["금액"] == 7_000_000 + 4_000_000
    # B: min(17, 15) − 12 = 3, 청년등 min(8, 7) − 5 = 2, 외 min(9, 8) − 7 = 1 → 2 × 1,600만 + 900만
    assert new["B_전전_대비"]["금액"] == 2 * 16_000_000 + 9_000_000
    # 2025 증가분 3차(종전): 전체 2(청년등 1·외 1) → 1,450만 + 850만
    assert (old["최초_공제_과세연도"], old["차수"], old["공제액"]) == (2025, 3, 23_000_000)
    assert r["결과"]["기본공제"] == 11_000_000 + 41_000_000 + 23_000_000
    text = " ".join(r["대조"])
    assert "법률 제22152호" in text and "2026-12-24" in text


def test_outside_capital_area_amounts():
    r = run(outside_capital_area=True, prior_year_outside_capital_area=True)
    new = r["계산"]["최초_공제_과세연도별"][0]
    assert new["A_직전_대비"]["금액"] == 10_000_000 + 7_000_000
    assert new["B_전전_대비"]["금액"] == 2 * 19_000_000 + 12_000_000


def test_b_region_is_required_when_b_exists():
    out = run()
    assert "error" in out and "prior_year_outside_capital_area" in out["문제"][0]


def test_four_years_required():
    out = call(T, {"year": 2027, "size": "중소기업", "headcounts": H[2:]})
    assert "error" in out and "2024·2025·2026·2027" in out["문제"][0]


def test_b_uses_smaller_of_current_and_prior_and_caps_at_total():
    # 2026에 줄었다가 2027에 회복: A는 2027 − 2026, B는 min(2027, 2026) − 2025 = 음수 → 0
    hc = [{"year": 2024, "total": 12, "youth": 5}, {"year": 2025, "total": 12, "youth": 5},
          {"year": 2026, "total": 10, "youth": 4}, {"year": 2027, "total": 14, "youth": 6}]
    r = call(T, {"year": 2027, "size": "중소기업", "headcounts": hc})
    row = r["계산"]["최초_공제_과세연도별"][0]
    assert row["A_직전_대비"]["금액"] == 2 * 7_000_000 + 2 * 4_000_000 and row["B_전전_대비"]["금액"] == 0
    assert r["결과"]["기본공제"] == 22_000_000


def test_no_increase():
    hc = [{"year": y, "total": 10, "youth": 4} for y in (2024, 2025, 2026, 2027)]
    r = call(T, {"year": 2027, "size": "중소기업", "headcounts": hc})
    assert r["결과"]["기본공제"] == 0 and any("늘지 않아" in s for s in r["판단"])


def test_midsize_without_b_and_with_b():
    hc = [{"year": 2024, "total": 100, "youth": 30}, {"year": 2025, "total": 100, "youth": 30},
          {"year": 2026, "total": 90, "youth": 25}, {"year": 2027, "total": 98, "youth": 28}]
    r = call(T, {"year": 2027, "size": "중견기업", "headcounts": hc})
    row = r["계산"]["최초_공제_과세연도별"][0]
    # 전체 8 > 최소 5: 청년등 3 × 500만 + 외 5 × 300만 − 5 × 300만 = 1,500만
    assert (row["청년등_공제"], row["청년등_외_공제"], row["차감액_제3호"], row["공제액"]) == (15_000_000, 15_000_000, 15_000_000, 15_000_000)
    hc[2] = {"year": 2026, "total": 104, "youth": 31}
    hc[3] = {"year": 2027, "total": 112, "youth": 34}
    out = call(T, {"year": 2027, "size": "중견기업", "headcounts": hc})
    assert "error" in out and "계산 순서" in out["문제"][0]


def test_large_company_needs_claim_answer():
    hc = [{"year": 2024, "total": 100, "youth": 30}, {"year": 2025, "total": 100, "youth": 30},
          {"year": 2026, "total": 100, "youth": 30}, {"year": 2027, "total": 120, "youth": 40}]
    args = {"year": 2027, "size": "일반", "headcounts": hc}
    out = call(T, args)
    assert "error" in out and "claimed_2026" in out["문제"][0]
    r = call(T, {**args, "claimed_2026": False})
    assert r["결과"]["기본공제"] == 0 and any("중소기업·중견기업만" in s for s in r["판단"])


def test_returning_from_leave_deadline_text():
    r = run(prior_year_outside_capital_area=False, returned_from_leave=1)
    assert r["결과"]["육아휴직_복귀_공제"] == 13_000_000 and any("2027.12.31." in s for s in r["판단"])


def test_2026_unchanged_and_2028_refused():
    r = call(T, {"year": 2026, "size": "중소기업", "headcounts": H[:3]})
    assert "대조" not in r and r["계산"]["최초_공제_과세연도별"][0]["공제액"] == 2 * 7_000_000 + 4_000_000
    out = call(T, {"year": 2028, "size": "중소기업", "headcounts": H})
    assert "error" in out and "2028" in out["문제"][0]
