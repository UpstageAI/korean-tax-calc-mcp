"""결손금 소급공제 대 이월공제 비교 — 손계산과 기존 소급공제 도구 대조."""
import pytest
from _helpers import call as c

from korean_tax_calc_mcp import server

T = "loss_carryback_vs_carryforward"
M = 1_000_000


def run(**kw):
    r = c(T, kw)
    assert "error" not in r, r
    return {x["소급공제_결손금"]: x for x in r["결과"]["비교표"]}, r


CORP = dict(kind="법인", year=2023, loss=300 * M, prior_base=500 * M, future_bases=[100 * M, 150 * M, 400 * M])


def test_corporate_full_carryback_vs_forward_by_hand():
    t, r = run(**CORP)
    # 2022년 세율(2억 10%·초과 20%): 5억 → 8,000만, 2억 → 2,000만 → 환급 6,000만
    assert t[300 * M]["소급공제_환급세액"] == 60 * M and t[300 * M]["세금_효과_합계"] == 60 * M
    # 전액 이월: 2024년 1억 × 9% = 900만, 2025년 1.5억 × 9% = 1,350만, 2026년(2억 10%·초과 20%) 4억 6,000만 → 3.5억 5,000만 = 1,000만
    f = t[0]
    assert [d["줄어드는_세액"] for d in f["연도별_이월공제"]] == [9 * M, 13_500_000, 10 * M]
    assert [d["이월결손금_공제"] for d in f["연도별_이월공제"]] == [100 * M, 150 * M, 50 * M]
    assert f["세금_효과_합계"] == 32_500_000 and f["기간_뒤_남는_결손금"] == 0
    assert r["결과"]["가장_큰_후보"] == "최대 소급공제" and "27,500,000원" in r["결과"]["판단"]
    assert r["결과"]["이월공제_기간"].startswith("2023년 발생분 15년(2038년")


def test_refund_matches_existing_tools():
    t, _ = run(**CORP, prior_credits=10 * M, carryback_options=[120 * M])
    for x in (120 * M, 300 * M):
        single = c("loss_carryback_refund", {"year": 2023, "loss": 300 * M, "prior_base": 500 * M, "prior_credits": 10 * M, "carryback": x})
        assert t[x]["소급공제_환급세액"] == single["결과"]["환급세액"]
    p = dict(kind="개인", year=2024, loss=60 * M, prior_base=100 * M, prior_decided_tax=15 * M, future_bases=[20 * M, 30 * M])
    t, _ = run(**p)
    single = c("personal_loss_carryback_refund", {"year": 2024, "loss": 60 * M, "prior_base": 100 * M, "prior_decided_tax": 15 * M,
                                                  "prior_all_business": True})
    assert t[60 * M]["소급공제_환급세액"] == single["결과"]["환급세액"] == 14_820_000


def test_refund_cap_makes_partial_carryback_best():
    # 직전 공제·감면 5,000만 → 한도 3,000만. 20% 구간에서 1.5억만 소급하면 한도를 채움
    t, r = run(**CORP, prior_credits=50 * M)
    assert t[300 * M]["세금_효과_합계"] == 30 * M
    part = next(x for x in t.values() if x["후보"] == "환급 한도까지만 소급공제")
    # 기존 소급공제 도구가 찾는 '한도만큼 환급받는 가장 작은 금액' — 원 미만 절사 때문에 1.5억보다 4원 적음
    assert part["소급공제_결손금"] == 149_999_996 and part["소급공제_환급세액"] == 30 * M
    # 남은 150,000,004원 이월: 2024년 1억 900만, 2025년 50,000,004원(1.5억 1,350만 → 99,999,996원 8,999,999원) 4,500,001원
    assert part["이월공제로_줄어드는_세액"] == 13_500_001 and part["세금_효과_합계"] == 43_500_001
    assert r["결과"]["가장_큰_후보"] == "환급 한도까지만 소급공제"


def test_individual_bracket_candidates_by_hand():
    t, r = run(kind="개인", year=2024, loss=60 * M, prior_base=100 * M, prior_decided_tax=15 * M, future_bases=[20 * M, 30 * M])
    # 전액 이월: 2,000만 세액 174만 전부, 3,000만 세액 324만 전부 → 498만, 1,000만 남음
    assert (t[0]["세금_효과_합계"], t[0]["기간_뒤_남는_결손금"]) == (4_980_000, 10 * M)
    # 8,800만 초과 구간 1,200만만 소급: 35% 420만 + 이월 4,800만(174만 + 324만 − 200만의 6% 12만 = 486만)
    assert t[12 * M]["소급공제_환급세액"] == 4_200_000 and t[12 * M]["세금_효과_합계"] == 9_060_000
    assert t[50 * M]["소급공제_환급세액"] == 13_320_000
    assert r["결과"]["가장_큰_후보"] == "최대 소급공제"


def test_forward_wins_when_future_rate_is_higher():
    t, r = run(kind="법인", year=2023, loss=100 * M, prior_base=100 * M, future_bases=[1_000 * M])
    assert t[100 * M]["세금_효과_합계"] == 10 * M      # 2022년 10%
    assert t[0]["세금_효과_합계"] == 19 * M            # 2024년 2억 초과 19%
    assert r["결과"]["가장_큰_후보"] == "전액 이월"


def test_present_value_discounting():
    t, _ = run(**CORP, discount_rate_pct=10)
    # 900만/1.1 + 1,350만/1.21 + 1,000만/1.331 = 26,851,990.98…
    assert t[0]["현재가치"] == 26_851_990 and t[0]["세금_효과_합계"] == 32_500_000
    assert t[300 * M]["현재가치"] == 60 * M


def test_no_prior_tax_leaves_only_forward():
    t, r = run(kind="법인", year=2023, loss=100 * M, prior_base=0, future_bases=[50 * M])
    assert list(t) == [0] and r["결과"]["가장_큰_후보"] == "전액 이월"


def test_general_corporation_forward_limit():
    t, _ = run(kind="법인", year=2023, loss=100 * M, prior_base=100 * M, future_bases=[100 * M], stays_sme=False)
    assert t[0]["연도별_이월공제"][0]["이월결손금_공제"] == 80 * M and t[0]["기간_뒤_남는_결손금"] == 20 * M


def test_years_without_rate_table_are_flagged():
    _, r = run(kind="법인", year=2026, loss=100 * M, prior_base=100 * M, future_bases=[10 * M] * 15)
    assert any("가장 최근 표" in x for x in r["한계"])
    _, r = run(**CORP)
    assert not any("가장 최근 표" in x for x in r["한계"])


@pytest.mark.parametrize("kw", [
    dict(kind="법인", year=2019, loss=M, prior_base=M, future_bases=[M] * 11),               # 2019년 발생분은 10년
    dict(kind="개인", year=2024, loss=M, prior_base=M, future_bases=[M]),                    # 개인 한도 없음
    dict(kind="법인", year=2024, loss=M, prior_base=M, future_bases=[M], prior_decided_tax=1),
    dict(kind="법인", year=2024, loss=M, prior_base=M, future_bases=[M], carryback_options=[2 * M]),
    dict(kind="법인", year=2016, loss=M, prior_base=M, future_bases=[M]),
])
def test_bad_input_is_not_calculated(kw):
    assert "error" in c(T, kw)


def test_registered_and_findable():
    assert server._entry_catalog.by_name[T] == "corporate"
    names = [item["도구"] for item in server.find_tool(query="결손금 소급공제 이월공제 비교")["결과"]["후보"][:3]]
    assert T in names
