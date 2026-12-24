"""경정청구 실익 한 장 — 손계산과 기존 기한 도구에 맞춘 시험."""
from datetime import date

import pytest

from korean_tax_calc_mcp.engine import calc_refund_claim_benefit as benefit
from korean_tax_calc_mcp.engine import calc_refund_interest as interest
from tests._helpers import call_raw

D = date.fromisoformat


def run(**kw):
    args = {"tax": "소득세", "refund_amount": 3_650_000, "due_date": "2024-05-31", "claim_date": "2026-06-01",
            "end_date": "2026-07-31", "payments": [{"paid_on": "2024-05-31", "amount": 5_000_000}]}
    args.update(kw)
    return call_raw("refund_claim_benefit", args)


def test_income_tax_with_local_income_tax():
    out = run(local_refund_amount=365_000, local_payments=[{"paid_on": "2024-05-31", "amount": 500_000}],
              local_due_date="2024-05-31")
    # 2024-06-01~2025-03-20 293일 3.5%, 2025-03-21~2026-07-31 498일 3.1%
    # 3,650,000 × (0.035×293 + 0.031×498) ÷ 365 = 256,930
    assert out["국세"]["청구 가능"] is True
    assert out["국세"]["경정청구_기한"] == "2029-05-31"
    assert out["국세"]["국세환급가산금"] == 256_930
    assert out["국세"]["환급 합계"] == 3_906_930
    # 365,000 × 25.693 ÷ 365 = 25,693 → 10원 미만 버림 25,690
    assert out["지방소득세"]["지방세환급가산금"] == 25_690
    assert out["지방소득세"]["환급 합계"] == 390_690
    assert out["환급 총액(본세+가산금)"] == 4_297_620
    assert any("제45조의2" in x for x in out["근거"]) and any("제43조제1항제1호" in x for x in out["근거"])


def test_without_local_input_local_is_not_estimated():
    out = run()
    assert out["지방소득세"]["계산"] == "하지 않음"
    assert out["환급 총액(본세+가산금)"] == 3_906_930


def test_vat_has_no_local_income_tax():
    out = run(tax="부가가치세", due_date="2024-07-25", payments=[{"paid_on": "2024-07-25", "amount": 5_000_000}])
    assert "지방소득세" not in out
    # 2024-07-26~2025-03-20 238일 3.5%, 498일 3.1% → 3,650,000 × 23.768 ÷ 365 = 237,680
    assert out["국세"]["국세환급가산금"] == 237_680
    bad = run(tax="부가가치세", local_refund_amount=1000, local_payments=[{"paid_on": "2024-05-31", "amount": 1000}],
              local_due_date="2024-05-31")
    assert "지방소득세가 없습니다" in bad["error"]


def test_deadline_last_day_and_next_day():
    # 법정신고기한 2021-05-31 → 5년 기한 2026-05-31(일) → 6-1(월)
    pay = [{"paid_on": "2021-05-31", "amount": 5_000_000}]
    ok = run(due_date="2021-05-31", payments=pay, claim_date="2026-06-01")
    assert ok["국세"]["경정청구_기한"] == "2026-06-01" and ok["국세"]["청구 가능"] is True
    late = run(due_date="2021-05-31", payments=pay, claim_date="2026-06-02")
    assert late["국세"]["청구 가능"] is False
    assert "기한 2026-06-01(월) 뒤" in late["국세"]["청구 불가 까닭"]
    assert "환급 본세" not in late["국세"]
    assert late["환급 총액(본세+가산금)"] == 0
    assert late["판정"].startswith("청구 불가")


def test_past_rates_across_rate_changes():
    # 납부 2021-05-31, 지급결정 2023-06-30: 2021-06-01~2023-03-19 657일 1.2%, 2023-03-20~06-30 103일 2.9%
    # 3,650,000 × (0.012×657 + 0.029×103) ÷ 365 = 10,000 × 10.871 = 108,710
    out = run(due_date="2021-05-31", payments=[{"paid_on": "2021-05-31", "amount": 5_000_000}],
              claim_date="2023-05-01", end_date="2023-06-30")
    rows = out["국세"]["납부별내역"][0]["구간"]
    assert [(r["일수"], r["연이율"]) for r in rows] == [(657, 0.012), (103, 0.029)]
    assert out["국세"]["국세환급가산금"] == 108_710


def test_subsequent_event_three_months_and_local_ninety_days():
    base = dict(kind="후발적", event_date="2026-03-15", due_date="2023-05-31",
                payments=[{"paid_on": "2023-05-31", "amount": 5_000_000}],
                local_refund_amount=365_000, local_payments=[{"paid_on": "2023-05-31", "amount": 500_000}],
                local_due_date="2023-05-31")
    out = run(**base, claim_date="2026-06-15", end_date="2026-08-14")
    assert out["국세"]["3개월 기한"] == "2026-06-15" and out["국세"]["청구 가능"] is True
    # 지방세는 안 날의 다음 날부터 90일 = 2026-06-13(토) → 6-15(월)
    assert out["지방소득세"]["90일 기한"] == "2026-06-15"
    late = run(**base, claim_date="2026-06-16", end_date="2026-08-14")
    assert late["국세"]["청구 가능"] is False and "kind='통상'" in late["국세"]["청구 불가 까닭"]
    assert late["지방소득세"]["청구 가능"] is False
    assert "error" in run(kind="후발적")


def test_local_part_blocked_before_2021_keeps_national():
    out = run(due_date="2020-06-01", payments=[{"paid_on": "2020-06-01", "amount": 5_000_000}], claim_date="2025-05-30",
              end_date="2025-07-30", local_refund_amount=365_000,
              local_payments=[{"paid_on": "2020-06-01", "amount": 500_000}], local_due_date="2020-06-01")
    assert out["국세"]["청구 가능"] is True
    assert out["지방소득세"]["계산"] == "하지 않음" and "2021-01-01" in out["지방소득세"]["까닭"]
    assert out["환급 총액(본세+가산금)"] == out["국세"]["환급 합계"]


def test_outside_rate_table_is_not_summed():
    out = run(end_date="2028-01-15", local_refund_amount=365_000,
              local_payments=[{"paid_on": "2024-05-31", "amount": 500_000}], local_due_date="2024-05-31")
    assert out["국세"]["국세환급가산금"] == "○○○" and out["지방소득세"]["지방세환급가산금"] == "○○○"
    assert out["환급 총액(본세+가산금)"] == "○○○"
    assert "확인 필요" in out["국세"]


@pytest.mark.parametrize("kw, text", [
    (dict(end_date="2021-12-31", claim_date="2021-12-01", due_date="2020-06-01",
          payments=[{"paid_on": "2020-06-01", "amount": 5_000_000}]), "2022-01-01"),
    (dict(claim_date="2026-08-01"), "end_date"),
    (dict(refund_amount=6_000_000), "납부액 합계"),
    (dict(payments=[{"paid_on": "2026-06-02", "amount": 5_000_000}]), "납부일"),
    (dict(due_date="2011-05-31", payments=[{"paid_on": "2011-05-31", "amount": 5_000_000}]), "종전 3년"),
    (dict(local_refund_amount=365_000), "모두 필요"),
])
def test_input_errors(kw, text):
    assert text in run(**kw)["error"]


@pytest.mark.parametrize("due, event", [
    ("2021-05-31", None), ("2023-02-28", None), ("2022-01-25", None), ("2020-06-01", None), ("2024-03-31", None),
    ("2023-05-31", "2026-03-15"), ("2023-05-31", "2026-11-30"), ("2023-05-31", "2025-11-30"),
])
def test_deadline_equals_refund_claim_deadline_tool(due, event):
    kind = "후발적" if event else "통상"
    args = {"kind": kind, "due_date": due} | ({"event_date": event} if event else {})
    expected = call_raw("refund_claim_deadline", args)["결과"]["경정청구_기한"]
    got = benefit.national_deadline(kind, D(due), D(event) if event else None)
    assert got["기한"].isoformat() == expected


def test_past_rate_table_matches_published_court_schedule():
    # 판결 별지의 지방세환급가산금 계산표: 환급액 18,098,920원, 2016-10-01~2021-10-15.
    out = interest.local_tax_refund_interest(18_098_920, [(D("2016-09-30"), 18_098_920)], D("2021-10-15"))
    rows = out["납부별내역"][0]["구간"]
    assert [(r["시작일"], r["일수"], r["연이율"]) for r in rows] == [
        ("2016-10-01", 165, 0.018), ("2017-03-15", 369, 0.016), ("2018-03-19", 366, 0.018),
        ("2019-03-20", 359, 0.021), ("2020-03-13", 368, 0.018), ("2021-03-16", 214, 0.012)]
    per_row = [18_098_920 * int(rate * 1000) * days // 365_000 for _, days, rate in
               ((r["시작일"], r["일수"], r["연이율"]) for r in rows)]
    # 별지의 구간별 금액. 2월 29일이 든 넷째 구간만 별지가 366일로 나눠 372,808원(이 도구는 365일로 373,829원).
    assert per_row == [147_270, 292_756, 326_673, 373_829, 328_458, 127_337]
    assert 18_098_920 * 21 * 359 // 366_000 == 372_808
    # 18,098,920 × 32,193 ÷ 365,000 = 1,596,324 (별지 합계 1,595,302 + 넷째 구간 차이 1,021 + 구간별 버림 1)
    assert out["지방세환급가산금"] == 1_596_324


def test_rate_table_blocks_before_first_verified_period():
    out = interest.national_tax_refund_interest(1_000_000, [(D("2015-03-04"), 1_000_000)], D("2015-03-10"))
    assert out["국세환급가산금"] == "○○○"
    assert out["납부별내역"][0]["구간"][0]["연이율"] == "○○○"
    ok = interest.national_tax_refund_interest(3_650_000, [(D("2015-03-05"), 3_650_000)], D("2015-03-07"))
    assert ok["국세환급가산금"] == 500   # 2일 × 2.5%
    assert "기산일 주의" in ok


def test_corporate_tax_deadlines_can_differ_from_local():
    # 법인세 신고기한 2021-03-31 → 5년 2026-03-31, 법인지방소득세 2021-04-30 → 2026-04-30
    base = dict(tax="법인세", due_date="2021-03-31", payments=[{"paid_on": "2021-03-31", "amount": 5_000_000}],
                local_refund_amount=365_000, local_payments=[{"paid_on": "2021-04-30", "amount": 500_000}],
                local_due_date="2021-04-30", claim_date="2026-04-10", end_date="2026-06-10")
    out = run(**base)
    assert out["국세"]["청구 가능"] is False and out["지방소득세"]["청구 가능"] is True
    assert out["판정"].startswith("국세는 경정청구 기한이 지남")
    assert out["환급 총액(본세+가산금)"] == out["지방소득세"]["환급 합계"]
    assert any("제103조의24제4항" in x for x in out["주의"])


def test_subsequent_event_local_ninety_days_shorter_than_three_months():
    # 안 날 2026-05-01: 국세 3개월 2026-08-01(토) → 8-3(월), 지방세 90일 2026-07-30
    out = run(kind="후발적", event_date="2026-05-01", due_date="2023-05-31",
              payments=[{"paid_on": "2023-05-31", "amount": 5_000_000}], claim_date="2026-07-31", end_date="2026-09-30",
              local_refund_amount=365_000, local_payments=[{"paid_on": "2023-05-31", "amount": 500_000}],
              local_due_date="2023-05-31")
    assert out["국세"]["3개월 기한"] == "2026-08-03" and out["지방소득세"]["90일 기한"] == "2026-07-30"
    assert out["국세"]["청구 가능"] is True and out["지방소득세"]["청구 가능"] is False
    assert out["판정"].startswith("국세는 청구 가능, 지방소득세는")
    assert out["환급 총액(본세+가산금)"] == out["국세"]["환급 합계"]


def test_total_is_plain_sum_of_parts():
    out = run(refund_amount=100_005)
    assert out["환급 총액(본세+가산금)"] == out["국세"]["환급 합계"] == 100_005 + out["국세"]["국세환급가산금"]


def test_2027_days_carry_the_limit_note():
    out = run(end_date="2027-01-15", local_refund_amount=365_000,
              local_payments=[{"paid_on": "2024-05-31", "amount": 500_000}], local_due_date="2024-05-31")
    # 2025-03-21~2027-01-15 666일 3.1%: 3,650,000 × (0.035×293 + 0.031×666) ÷ 365 = 309,010
    assert out["국세"]["국세환급가산금"] == 309_010
    assert "한계" in out["국세"] and "한계" in out["지방소득세"]
