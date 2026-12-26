"""가산세 감면 구간의 마지막 날이 토요일·공휴일일 때.
- 국세기본법 제5조제1항(기한의 특례)은 신고·납부 등의 '기한'에 붙는다. 감면 구간('법정신고기한이 지난 후 1개월 이내' 등)은 '기간'이라
  제4조에 따라 민법을 따르고, 민법 제161조로 말일이 토요일·공휴일이면 그 다음 날 만료한다.
- 지방세는 지방세기본법 제23조(기간의 계산 — 민법)로 같다.
- 근로자의 날(2025년까지)은 공휴일이 아니라 늘어나지 않는다. 2026.5.1.부터 노동절은 공휴일이다."""
from _helpers import call as c

M = 1_000_000


def _under(due, on):
    return c("underreporting_penalty", {"additional_tax": 10 * M, "reduction": "수정신고", "due": due, "amended_on": on})


def _late(due, on):
    return c("nofiling_penalty", {"unfiled_tax": 3 * M, "due": due, "late_filed_on": on})


def test_underreporting_span_end_sunday_extends():
    # 기한 2026-04-30 → 1개월의 말일 5.31.(일) → 6.1.(월)까지 90%
    on = _under("2026-04-30", "2026-06-01")
    assert on["결과"]["감면율"] == 0.9 and on["결과"]["가산세"] == 100_000
    assert any("민법 제161조" in n and "2026-05-31" in n for n in on["주의"])
    assert _under("2026-04-30", "2026-06-02")["결과"]["감면율"] == 0.75
    # 말일이 평일이면 그대로 — 알림 없음
    plain = _under("2026-03-31", "2026-04-30")
    assert plain["결과"]["감면율"] == 0.9 and not any("민법" in n for n in plain.get("주의", []))


def test_underreporting_labor_day_only_from_2026():
    # 2025.5.1.(목) 근로자의 날은 공휴일이 아님 — 1개월 말일 그대로
    assert _under("2025-04-01", "2025-05-02")["결과"]["감면율"] == 0.75
    # 2026.5.1.(금) 노동절은 공휴일 — 토·일을 지나 5.4.(월)까지
    r = _under("2026-04-01", "2026-05-04")
    assert r["결과"]["감면율"] == 0.9 and any("노동절" in n for n in r["주의"])
    assert _under("2026-04-01", "2026-05-05")["결과"]["감면율"] == 0.75


def test_late_filing_span_end_saturday_extends_2019():
    # 기한 2019-05-31(종전 감면율) → 6개월의 말일 11.30.(토) → 12.2.(월)까지 20%
    r = _late("2019-05-31", "2019-12-02")
    assert r["결과"]["감면율"] == "20%" and r["결과"]["가산세"] == 480_000
    assert any("2019-11-30" in n and "민법 제161조" in n for n in r["주의"])
    assert _late("2019-05-31", "2019-12-03")["결과"]["가산세"] == 600_000


def test_late_filing_span_end_2026():
    r = _late("2026-04-30", "2026-06-01")
    assert r["결과"]["감면율"] == "50%" and r["결과"]["가산세"] == 300_000


def test_outside_table_year_note():
    # 기한 2027-12-31(표 안) → 1개월 말일 2028-01-31(월), 2.2. 신고 — 말일이 공휴일표 밖 연도라 알림
    r = _under("2027-12-31", "2028-02-02")
    assert r["결과"]["감면율"] == 0.75 and any(n.startswith("감면 구간의 마지막 날:") and "2028년" in n for n in r["주의"])
    # 말일에서 7일 넘게 지난 날이면 알리지 않음
    assert not any(n.startswith("감면 구간의 마지막 날:") for n in _under("2027-12-31", "2028-02-20").get("주의", []))


def test_civil_code_text_checked_from_2009_only():
    # 2009.8.9. 시행본 전 말일은 늘리지 않음 — 기한 2008-07-31, 6개월 말일 2009-01-31(토)이지만 달력대로 → 2.2. 신고는 1년 구간(종전 20%)
    old = _under("2008-07-31", "2009-02-02")
    assert old["결과"]["감면율"] == 0.2 and any("2009.8.9." in n and "민법 제161조" in n for n in old["주의"])
    # 그 뒤 말일은 늘림 — 기한 2009-07-31, 6개월 말일 2010-01-31(일) → 2.1.(월)까지 50%
    assert _under("2009-07-31", "2010-02-01")["결과"]["감면율"] == 0.5


def test_overseas_account_reduction_span_uses_civil_code():
    # 해외금융계좌 수정신고 감경(국조법 시행령 제147조④1호): 2024년분 신고기한 2025-06-30 → 6개월 끝 12.31.(전에는 12.30.)
    from _helpers import call as cc
    args = {"year": 2024, "month_end_totals_krw": [3_000_000_000] * 12}
    assert cc("overseas_account_reporting", {**args, "corrected_on": "2025-12-31"})["결과"]["감경비율"] == 90
    # 2022년분: 6개월 끝 2023-12-31(일) → 2024-01-02 — 늘어난 날을 주의에 적음
    r = cc("overseas_account_reporting", {**args, "year": 2022, "corrected_on": "2024-01-02"})
    assert r["결과"]["감경비율"] == 90 and "민법 제161조" in str(r)
