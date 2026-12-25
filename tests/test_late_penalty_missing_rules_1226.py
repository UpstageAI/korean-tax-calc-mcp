"""납부지연가산세 — 조문 대조에서 빠져 있던 것(국세기본법 제5조제1항, 제47조의4제3항~제6항·제9항, 법률 제21212호 부칙 제1조·제3조·제4조)."""
import pytest

from tests._helpers import call_raw

M = 1_000_000


def test_scope_notes_and_addendum_citation():
    r = call_raw("late_payment_penalty", {"unpaid_tax": 10 * M, "due": "2024-01-25", "until": "2025-03-10"})
    scope = " ".join(r["가정"])
    assert "인지세" in scope and "제9항" in scope and "제3항" in scope and "제6항" in scope and "주의" not in r
    new = call_raw("late_payment_penalty", {"unpaid_tax": 10 * M, "due": "2026-03-31", "until": "2026-07-10"})
    assert "부칙 제1조 단서" in new["판단"][0]["근거"]
    a = call_raw("tax_accrual_date", {"tax": "납부지연가산세(지정납부기한 후 월분)", "base_date": "2026-06-30"})
    assert "부칙 제3조(제47조의4)·제4조(제47조의5)" in a["error"] and "withholding_late_payment_penalty" in a["error"]
    ok = call_raw("tax_accrual_date", {"tax": "납부지연가산세(지정납부기한 후 월분)", "base_date": "2026-07-01"})
    assert "부칙 제3조·제4조" in str(ok)


def test_due_in_table_weekday_is_not_shifted():
    r = call_raw("late_payment_penalty", {"unpaid_tax": 10 * M, "due": "2026-03-31", "until": "2026-04-30"})["결과"]
    assert r["일수"] == 30 and "법정납부기한(적용)" not in r


def test_stamp_tax_is_closed_and_exclusions_zero():
    base = {"unpaid_tax": 10 * M, "due": "2024-01-25", "until": "2025-03-10"}
    plain = call_raw("late_payment_penalty", base)
    assert plain["결과"]["가산세"] == 902_000
    st = call_raw("late_payment_penalty", {**base, "tax_item": "인지세"})
    assert "결과" not in st and "다루지 않는 경우" in st["error"] and "100분의 300" in str(st["문제"]) and "제9항" in str(st["문제"])
    for ho in ("1호", "2호", "4호", "5호", "6호", "7호"):
        r = call_raw("late_payment_penalty", {**base, "exclusion": ho})
        assert r["결과"]["가산세"] == 0 and r["결과"]["적용 제외 전 금액"] == 902_000 and f"제3항제{ho}" in str(r["판단"])
    for ov, ref in (("원천징수 등 납부지연가산세", "제4항"), ("중간예납·예정신고납부", "제5항")):
        r = call_raw("late_payment_penalty", {**base, "overlap": ov})
        assert r["결과"]["가산세"] == 0 and ref in str(r["판단"])
    assert "exclusion" in " ".join(plain["가정"]) and "overlap" in " ".join(plain["가정"])


def test_export_detail_uses_rolled_dates():
    """엑셀 '계산 상세' 계산식도 도구가 넘겨 쓴 기한으로 — 넘긴 기한 안 납부면 3%분 식이 0, 이율 구간은 넘긴 기한 다음 날부터."""
    from korean_tax_calc_mcp.forms_workbook import export_form_inputs
    T = "withholding_late_payment_penalty"
    a = {"unpaid_tax": 10 * M, "due": "2026-05-10", "until": "2026-05-11"}       # 5.10.(일) → 5.11.
    data = call_raw(T, a)
    steps = {s["이름"]: s for s in export_form_inputs(T, a, data)["계산식"]}
    assert data["결과"]["가산세"] == 0 and steps["기본가산세"]["식"] == "ROUNDDOWN(0,0)"
    a = {"unpaid_tax": 10 * M, "due": "2022-02-12", "until": "2022-03-10"}       # 2.12.(토) → 2.14., 2.15.부터 24일 모두 0.022%
    data = call_raw(T, a)
    out = export_form_inputs(T, a, data)
    inputs = {i["이름"]: i["값"] for i in out["계산식_입력"]}
    assert data["결과"]["일수분"] == 52_800 and inputs["일수1"] == 24 and "일수2" not in inputs


def test_exclusion_zeroes_alternative_reading_too_and_old_stamp_tax():
    old = {"unpaid_tax": 10 * M, "due": "2019-05-31", "until": "2026-08-10", "accrued_on": "2018-12-31"}
    plain = call_raw("late_payment_penalty", old)
    assert plain["결과"]["달리_볼_때"]["가산세"] > 0
    for extra in ({"exclusion": "6호"}, {"overlap": "중간예납·예정신고납부"}):
        r = call_raw("late_payment_penalty", {**old, **extra})
        alt = r["결과"]["달리_볼_때"]
        assert r["결과"]["가산세"] == 0 and alt["가산세"] == 0 and alt["적용 제외 전 금액"] == plain["결과"]["달리_볼_때"]["가산세"]
        assert "적용 제외·중복 배제 전 금액으로는" in str(r["주의"])
    st = call_raw("late_payment_penalty", {"unpaid_tax": 10 * M, "due": "2018-03-31", "until": "2018-06-30", "tax_item": "인지세"})
    assert "결과" not in st and "100분의 300" not in str(st["문제"]) and "as_of" in str(st["문제"])


def test_export_of_excluded_late_payment_penalty_has_no_formula():
    """적용 제외·중복 배제 입력은 late_payment_penalty에만 있고, 엑셀 계산식(export_form_inputs)은 withholding_late_payment_penalty에만 붙는다 —
    0원으로 닫힌 결과에 일수 × 이율 계산식이 붙어 도구 값과 어긋나는 일이 없다."""
    from korean_tax_calc_mcp.forms_workbook import export_form_inputs
    a = {"unpaid_tax": 10 * M, "due": "2024-01-25", "until": "2025-03-10", "exclusion": "6호"}
    data = call_raw("late_payment_penalty", a)
    out = export_form_inputs("late_payment_penalty", a, data)
    assert data["결과"]["가산세"] == 0 and out is data and "계산식" not in out and "계산식_입력" not in out
    with pytest.raises(Exception):
        call_raw("withholding_late_payment_penalty", {"unpaid_tax": 10 * M, "due": "2024-01-25", "until": "2025-03-10", "exclusion": "6호"})


def test_changelog_example_sunday_due_after_july_2026():
    """변경 기록 예시 — 기한 2026.8.30.(일) → 8.31., 납부 9.30.: 9.1.~9.29. 29일(법정납부기한의 다음 날부터 납부일의 전날까지 — 제47조의4제1항제1호)."""
    r = call_raw("late_payment_penalty", {"unpaid_tax": 10 * M, "due": "2026-08-30", "until": "2026-09-30"})
    assert r["결과"]["일수"] == 29 and r["결과"]["가산세"] == 63_800 and r["결과"]["법정납부기한(적용)"] == "2026-08-31"
