"""혼성금융상품 지급이자 — 지급일·사업연도로 조문(구 제15조의3 / 제25조), 미과세 비율(10%), 이자 상당액 율(10만분의 25 → 22) 손계산 대조."""
from tests._helpers import call, call_raw, dumps


def hy(**a): return call_raw("hybrid_instrument_interest", a)
NEW = dict(paid_on="2022-06-30", fiscal_start="2022-01-01", fiscal_end="2022-12-31", interest_paid=1_000_000_000, dividend_untaxed=1_000_000_000,
           period_end="2023-12-31", inclusion_fy_end="2023-12-31", tax_difference=200_000_000)


def test_new_regime_add_back_and_charge():
    # 2022 개시 사업연도 지급 → 제25조: 적정기간 종료 사업연도(2023) 익금산입 10억. 이자 상당액 2억 × 365일(2023.1.1.~12.31.) × 22/100,000 = 16,060,000
    r = hy(**NEW)
    assert (r["결과"]["처리"], r["결과"]["금액"], r["결과"]["이자 상당액"]) == ("적정기간 종료일이 속하는 사업연도에 익금산입", 1_000_000_000, 16_060_000)
    assert "제25조제2항" in r["결과"]["적용"] and "부칙 제2조" in dumps(r["판단"]) and "2024-03-31" in dumps(r["주의"])


def test_rate_split_at_2022_02_15():
    # 2021 사업연도 지급, 익금산입 2022 사업연도: 2022.1.1.~2.14. 45일 × 25 + 2.15.~12.31. 320일 × 22 → 1억 × (1,125 + 7,040)/100,000 = 8,165,000 (대통령령 제32423호 부칙 제8조)
    r = hy(**(NEW | dict(paid_on="2021-03-31", fiscal_start="2021-01-01", fiscal_end="2021-12-31", period_end="2022-12-31", inclusion_fy_end="2022-12-31", tax_difference=100_000_000)))
    assert r["결과"]["이자 상당액"] == 8_165_000
    assert [s["일수"] for s in r["결과"]["이자 상당액 계산"]["구간"]] == [45, 320]
    # 기간이 2022.2.14.에 끝나면 납부가 그 뒤여도 전 기간 10만분의 25: 2021.4.1.~2021.12.31. 275일 × 25 → 6,875,000
    r = hy(**(NEW | dict(paid_on="2021-02-01", fiscal_start="2021-01-01", fiscal_end="2021-03-31", period_end="2021-12-31", inclusion_fy_end="2021-12-31",
                         tax_difference=100_000_000)))
    assert r["결과"]["이자 상당액"] == 6_875_000 and [s["율"] for s in r["결과"]["이자 상당액 계산"]["구간"]] == ["1일 10만분의 25"]
    # 납부일은 익금산입 사업연도 종료일 뒤여야 함, 사업연도는 1년(365일 차이) 이하
    assert "error" in hy(**(NEW | {"payment_date": "2023-06-30"}))
    assert "error" in hy(**(NEW | {"paid_on": "2024-06-30", "fiscal_start": "2023-12-31", "fiscal_end": "2024-12-31", "period_end": "2025-12-31", "inclusion_fy_end": "2025-12-31"}))
    assert "error" not in hy(**(NEW | {"paid_on": "2024-06-30", "fiscal_start": "2024-02-29", "fiscal_end": "2025-02-28", "period_end": "2025-12-31", "inclusion_fy_end": "2026-02-28"}))


def test_old_regime_before_2021():
    # 2021.1.1. 전 지급분 → 종전 제15조의3(부칙 제24조): 지급한 사업연도 손금불산입, 이자 상당액 없음
    old = dict(paid_on="2020-06-30", fiscal_start="2020-01-01", fiscal_end="2020-12-31", interest_paid=500_000_000, dividend_untaxed=500_000_000)
    r = hy(**old)
    assert (r["결과"]["처리"], r["결과"]["금액"], r["결과"]["사업연도"]) == ("이자를 지급한 사업연도에 손금불산입", 500_000_000, "2020-01-01~2020-12-31")
    assert "부칙 제24조" in dumps(r["판단"]) and "이자 상당액" not in r["결과"] and "제2항" in dumps(r["주의"])
    # 손금에 넣었다가 뒤에 안 경우(구 제15조의3제3항) — 익금산입 + 이자 상당액 1억 × 365 × 25/100,000 = 9,125,000
    r = hy(**old, already_deducted=True, period_end="2021-12-31", inclusion_fy_end="2021-12-31", tax_difference=100_000_000)
    assert (r["결과"]["처리"], r["결과"]["이자 상당액"]) == ("적정기간 종료일이 속하는 사업연도에 익금산입", 9_125_000) and "확인할 것" not in r
    # 익금산입 사업연도가 2022.2.15. 뒤로 가면 종전 율로 두고 해석이라 확인할 것: 2021.1.1.~2022.12.31. 730일 × 25 → 18,250,000
    r = hy(**old, already_deducted=True, period_end="2022-06-30", inclusion_fy_end="2022-12-31", tax_difference=100_000_000)
    assert r["결과"]["이자 상당액"] == 18_250_000 and "해석" in dumps(r["확인할 것"])


def test_2020_fiscal_year_paid_in_2021_shows_both():
    # 2020.7.1. 개시 사업연도 안의 2021.3.31. 지급 — 부칙 제2조(개시 과세연도)와 제24조(시행 전 지급분)로 갈려 두 경우
    r = hy(paid_on="2021-03-31", fiscal_start="2020-07-01", fiscal_end="2021-06-30", interest_paid=100, dividend_untaxed=100)
    cases = r["결과"]["경우별"]
    assert len(cases) == 2 and {c["처리"] for c in cases.values()} == {"이자를 지급한 사업연도에 손금불산입", "적정기간 종료일이 속하는 사업연도에 익금산입"}
    assert "확인 필요" in dumps(r["판단"]) and "어느 것을 적용" in r["확인할 것"][0]


def test_untaxed_ratio_ten_percent():
    base = NEW | dict(interest_paid=1_000_000, dividend_received=1_000_000)
    assert hy(**(base | {"dividend_untaxed": 950_000}))["결과"]["금액"] == 950_000         # 과세 5% < 10% → 미과세 95%
    r = hy(**(base | {"dividend_untaxed": 900_000}))                                           # 과세 10% → 범위 밖
    assert r["결과"]["금액"] == 0 and r["결과"]["이자 상당액"] is None and "10% 이상" in dumps(r["판단"])
    # 배당소득이 이자와 다르면 비율로: 과세 1/30(3.3%) → 이자 301 × 29/30 = 290.9 → 290(버림)
    assert hy(**(NEW | dict(interest_paid=301, dividend_received=30, dividend_untaxed=29)))["결과"]["금액"] == 290


def test_missing_inputs_and_errors():
    r = hy(**{k: v for k, v in NEW.items() if k != "tax_difference"})
    assert r["결과"]["이자 상당액"] is None and "tax_difference" in dumps(r["확인할 것"])
    assert "error" in hy(**(NEW | {"paid_on": "2017-12-31", "fiscal_start": "2017-01-01", "fiscal_end": "2017-12-31"}))
    assert "error" in hy(**(NEW | {"paid_on": "2018-03-01", "fiscal_start": "2017-04-01", "fiscal_end": "2018-03-31"}))  # 2018.1.1. 전 개시 사업연도(법률 제15221호 부칙 제2조)
    assert "error" in hy(**(NEW | {"paid_on": "2023-01-05"}))                                 # 사업연도 밖
    assert "error" in hy(**(NEW | {"period_end": "2022-12-31"}))                              # 적정기간 종료일이 사업연도 종료일 뒤가 아님
    assert "error" in hy(**(NEW | {"inclusion_fy_end": "2025-01-31"}))                        # 적정기간 종료일이 속하는 사업연도가 아님
    assert "error" in hy(**{k: v for k, v in NEW.items() if k != "period_end"})
    assert "error" in hy(**(NEW | {"dividend_untaxed": 2_000_000_000}))
    # 익금산입 사업연도가 2027년 이후면 시행본 주의
    assert "2027.1.1. 시행본" in dumps(hy(**(NEW | dict(paid_on="2026-06-30", fiscal_start="2026-01-01", fiscal_end="2026-12-31", period_end="2027-12-31", inclusion_fy_end="2027-12-31")))["주의"])


def test_period_before_2019_02_12_split_by_decree_29525():
    # 대통령령 제29525호 부칙 제7조: 2019.2.12. 이후 납부하면 2019.2.11.까지는 종전 1만분의 3
    # 2019-02-01~02-11 11일 × 30/100,000 + 2019-02-12~2020-01-31 354일 × 25/100,000 → 1천만 × (330 + 8,850)/100,000 = 918,000
    r = hy(paid_on="2019-01-15", fiscal_start="2018-02-01", fiscal_end="2019-01-31", interest_paid=100_000_000, dividend_untaxed=100_000_000,
           already_deducted=True, period_end="2019-12-31", inclusion_fy_end="2020-01-31", tax_difference=10_000_000)
    assert r["결과"]["이자 상당액"] == 918_000 and "제29525호 부칙 제7조" in dumps(r["결과"])
    assert "참고_나눈_금액" not in dumps(r)


def test_paid_2018_old_regime():
    # 2018 개시 사업연도 지급 → 구 제15조의3(법률 제15221호 부칙 제2조): 지급 사업연도 손금불산입. 2018.2.13. 전 지급이면 시행령 신설일 주의
    r = hy(paid_on="2018-01-31", fiscal_start="2018-01-01", fiscal_end="2018-12-31", interest_paid=100_000_000, dividend_untaxed=100_000_000)
    assert (r["결과"]["처리"], r["결과"]["금액"]) == ("이자를 지급한 사업연도에 손금불산입", 100_000_000)
    assert "제28643호" in dumps(r["주의"])
    # 손금에 넣었다가 뒤에 안 경우: 이자 상당액 기간 2019-01-01~2019-12-31, 2020-03-31 납부 → 42일 × 30 + 323일 × 25 → 1천만 × 9,335/100,000 = 933,500
    r = hy(paid_on="2018-06-30", fiscal_start="2018-01-01", fiscal_end="2018-12-31", interest_paid=100_000_000, dividend_untaxed=100_000_000,
           already_deducted=True, period_end="2019-12-31", inclusion_fy_end="2019-12-31", tax_difference=10_000_000)
    assert r["결과"]["이자 상당액"] == 933_500


def test_find_tool():
    assert call("find_tool", {"query": "혼성금융상품 이자"})["결과"]["후보"][0]["도구"] == "hybrid_instrument_interest"
