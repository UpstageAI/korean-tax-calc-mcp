"""'~부터 n개월' 기간의 말일 — 기산일이 달의 말일 근처일 때(민법 제157조·제160조). calc_deadline.after_months·period_last_day와 같은 기준."""
import pytest
from _helpers import call as c


@pytest.mark.parametrize(("bounced", "confirmed", "period"), [
    ("2026-06-30", "2027-01-01", "2027-1"),   # 7.1.부터 6개월은 12.31. 만료 — 지난 날은 다음 해 1.1.
    ("2026-02-28", "2026-09-01", "2026-2"),   # 3.1.부터 6개월은 8.31. 만료
    ("2026-08-20", "2027-02-21", "2027-1"),   # 말일이 아니면 그대로
    ("2026-08-31", "2027-03-01", "2027-1"),
])
def test_bounced_note_six_months(bounced, confirmed, period):
    r = c("vat_bad_debt_credit", {"bad_debt_incl_vat": 11_000_000, "reason": "부도", "reason_date": bounced, "receivable": "어음"})["결과"]
    assert (r["대손확정일"], r["공제_과세기간"]) == (confirmed, period), r


@pytest.mark.parametrize(("event_date", "due"), [
    ("2024-02-29", "2024-08-31"),   # 3.1.부터 6개월
    ("2024-03-01", "2024-09-01"),
    ("2024-04-30", "2024-10-31"),
    ("2024-08-31", "2025-02-28"),
])
def test_fx_securities_report_six_months(event_date, due):
    r = c("foreign_exchange_reporting", {"event": "신설출자", "ownership_ratio_after": 1.0, "amount_usd": 150_000,
                                        "event_date": event_date, "main_bank_type": "여신최다은행"})
    sched = {x["보고서"]: x for x in r["결과"]["사후관리"]}
    assert sched["외화증권취득보고서"]["기한"] == due


@pytest.mark.parametrize(("due", "filed", "fine"), [
    ("2025-03-30", "2025-09-30", 25_000_000),   # 3.31.부터 6개월은 9.30. 만료 — 50% 감경
    ("2025-03-30", "2025-10-01", 40_000_000),
    ("2025-08-30", "2026-02-28", 25_000_000),   # 8.31.부터 6개월은 2.28. 만료
    ("2025-03-31", "2025-09-30", 25_000_000),   # 말일 기한은 그대로
])
def test_tax_crime_voluntary_reduction_six_months(due, filed, fine):
    v = {"type": "수정신고", "due_date": due, "filed_on": filed, "before_investigation": True, "additional_tax_paid": True}
    r = c("tax_crime_settlement_amount", {"offenses": [{"offense": "제3조제1항본문", "base": 100_000_000, "voluntary": v}], "notice_date": "2026-06-01"})
    assert r["결과"]["벌금상당액_합계"] == fine, r
