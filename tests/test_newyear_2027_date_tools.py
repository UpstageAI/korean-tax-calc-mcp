"""2027년 날짜로 부르는 도구의 경계 시험 — 12/31·1/1, 2027·2028.

2026.12.22. 공포 개정(2027.1.1. 시행)과 조 단위로 대조해 '계산에 쓰는 조문이 그대로'로 확인한 도구만 2027년을 받는다.
받는 해의 결과에는 대조한 공포번호와 대조일이 판단·근거·한계·주의 가운데 하나에 나와야 하고, 2028년은 계속 멈춘다.
"""
import json

import pytest

from _helpers import call

VERIFIED = "2026-12-24"


def text(r):
    return json.dumps(r, ensure_ascii=False)


# ── 국세 우선순위 배분 ──────────────────────────────────────────────────────────
def _priority(sale_date):
    return call("tax_priority_distribution", {
        "sale_amount": 100_000_000, "sale_date": sale_date, "execution_cost": 1_000_000, "property_type": "기타",
        "claims": [{"종류": "근저당권", "금액": 60_000_000, "설정일": "2024-03-01"},
                   {"종류": "국세", "금액": 50_000_000, "법정기일": "2025-05-31"}]})


def test_priority_2026_and_2027_distribute_the_same_amounts():
    last, first, end = _priority("2026-12-31"), _priority("2027-01-01"), _priority("2027-12-31")
    for r in (last, first, end):
        assert "error" not in r, r
    # 99,000,000 = 근저당 60,000,000(법정기일보다 먼저 설정) + 국세 39,000,000
    for r in (last, first, end):
        assert [row["배분액"] for row in r["결과"]["배분"]] == [60_000_000, 39_000_000]
    assert VERIFIED not in text(last["판단"])
    for r in (first, end):
        note = [j for j in r["판단"] if j["항목"] == "2027년 매각(결정)분 적용 규정"]
        assert len(note) == 1
        assert "법률 제22143호" in note[0]["결론"] and VERIFIED in note[0]["결론"]


def test_priority_2028_stays_blocked_with_reason():
    r = _priority("2028-01-01")
    assert "error" in r and "2027-12-31" in text(r) and VERIFIED in text(r)


# ── 환급가산금 ──────────────────────────────────────────────────────────────────
def _refund(end_date, paid_on):
    return call("national_tax_refund_interest", {
        "refund_amount": 3_650_000, "end_date": end_date, "payments": [{"paid_on": paid_on, "amount": 3_650_000}]})["결과"]


def test_refund_interest_across_new_year_uses_rate_in_force_and_says_so():
    # 12/31~1/9 양 끝 포함 10일. 3,650,000 × 3.1% × 10 ÷ 365 = 3,100원.
    r = _refund("2027-01-09", "2026-12-30")
    assert r["국세환급가산금"] == 3_100
    assert r["납부별내역"][0]["구간"] == [{"시작일": "2026-12-31", "종료일": "2027-01-09", "일수": 10, "연이율": 0.031}]
    assert "재정경제부령 제18호" in r["한계"][0] and VERIFIED in r["한계"][0]


def test_refund_interest_within_2026_has_no_limit_note():
    r = _refund("2026-12-31", "2026-12-21")
    assert r["국세환급가산금"] == 3_100 and "한계" not in r


def test_refund_interest_2028_days_stay_unknown():
    r = _refund("2028-01-01", "2027-12-30")
    assert r["국세환급가산금"] == "○○○" and "2027-12-31" in r["확인 필요"]


# ── 부가가치세 공급시기 ─────────────────────────────────────────────────────────
def _timing(day):
    return call("vat_supply_timing", {"transactions": [{"이름": "기계", "종류": "일반", "인도일": day, "대가": [{"약정일": day, "금액": 11_000_000}]}]})


def test_vat_timing_2027_note_cites_promulgation_and_2028_asks_recheck():
    r26, r27, r28 = _timing("2026-12-31"), _timing("2027-01-01"), _timing("2028-01-01")
    for r in (r26, r27, r28):
        assert "error" not in r, r
    assert VERIFIED not in text(r26)
    assert "법률 제22149호" in text(r27) and VERIFIED in text(r27) and "2027년 공급시기 적용 규정" in text(r27)
    assert "2028년 이후 공급시기" in text(r28) and "법률 제22149호" not in text(r28)


# ── 증여세·상속세·명의신탁·비거주자 ────────────────────────────────────────────
def _gift(day):
    return call("gift_tax", {"gift_date": day, "gift_value": 200_000_000, "relation": "직계존속"})


def test_gift_tax_2027_equals_2026_and_cites_promulgation():
    r26, r27, r27_end = _gift("2026-12-31"), _gift("2027-01-01"), _gift("2027-12-31")
    # (2억 − 5천만) = 1.5억 → 1천만 + 5천만 × 20% = 2천만, 신고세액공제 3% 60만
    for r in (r26, r27, r27_end):
        assert "error" not in r, r
        assert r["결과"]["산출세액"] == 20_000_000
    assert "2027년_적용_규정" not in r26["판단"]
    for r in (r27, r27_end):
        note = r["판단"]["2027년_적용_규정"]["결론"]
        assert "법률 제22150호" in note and VERIFIED in note and "2028.1.1." in note


def test_gift_tax_2028_blocked_with_reason():
    r = _gift("2028-01-01")
    assert "error" in r and "법률 제22150호" in text(r)


def test_inheritance_tax_2027_equals_2026_and_2028_rejected():
    args = {"estate_value": 3_000_000_000, "children": 2}
    r26 = call("inheritance_tax", {"year": 2026, **args})
    r27 = call("inheritance_tax", {"year": 2027, **args})
    assert "error" not in r26 and "error" not in r27, (r26, r27)
    assert r27["결과"] == r26["결과"]
    note = r27["판단"]["2027년_적용_규정"]["결론"]
    assert "법률 제22150호" in note and VERIFIED in note and "2027.7.1." in note
    assert "2027년_적용_규정" not in r26["판단"]
    with pytest.raises(Exception):
        call("inheritance_tax", {"year": 2028, **args})


def test_nominee_gift_tax_boundary():
    r26 = call("nominee_gift_tax", {"asset_value": 500_000_000, "deemed_gift_date": "2026-12-31"})
    r27 = call("nominee_gift_tax", {"asset_value": 500_000_000, "deemed_gift_date": "2027-01-01"})
    r28 = call("nominee_gift_tax", {"asset_value": 500_000_000, "deemed_gift_date": "2028-01-01"})
    assert r26["결과"]["산출세액"] == r27["결과"]["산출세액"] == 90_000_000
    assert VERIFIED not in text(r26["판단"])
    assert "법률 제22150호" in text(r27["판단"]) and VERIFIED in text(r27["판단"])
    assert "error" in r28 and "2027-12-31" in text(r28)


def test_nonresident_inheritance_gift_boundary():
    def run(kind, day):
        return call("nonresident_inheritance_gift", {"kind": kind, "event_date": day, "value": 1_000_000_000})

    for kind in ("상속", "증여"):
        r26, r27, r28 = run(kind, "2026-12-31"), run(kind, "2027-01-01"), run(kind, "2028-01-01")
        assert "error" not in r26 and "error" not in r27, (r26, r27)
        assert r27["결과"]["산출세액"] == r26["결과"]["산출세액"]
        assert "법률 제22150호" in text(r27["판단"]) and VERIFIED in text(r27["판단"])
        assert "2027년_적용_규정" not in r26["판단"]
        assert "error" in r28 and "2016~2027" in text(r28)


# ── 외환 신고 ───────────────────────────────────────────────────────────────────
def _fx(day):
    return call("foreign_exchange_reporting", {"event": "유보금증자", "ownership_ratio_after": 1.0,
                                               "amount_usd": 2_000_000, "event_date": day})


def test_fx_reporting_2027_uses_notice_in_force_and_says_so():
    r26, r27 = _fx("2026-12-31"), _fx("2027-01-01")
    assert (r26["결과"]["신고"]["구분"], r26["결과"]["신고"]["기한"]) == ("사후보고", "2027-03-31")
    assert (r27["결과"]["신고"]["구분"], r27["결과"]["신고"]["기한"]) == ("사후보고", "2027-04-01")
    assert not any("2027년 이벤트" in note for note in r26["주의"])
    note = [n for n in r27["주의"] if n.startswith("2027년 이벤트")]
    assert len(note) == 1 and "제2026-117호" in note[0] and "법률 제22146호" in note[0] and VERIFIED in note[0]
    assert "error" in _fx("2028-01-01")


def test_local_refund_interest_across_new_year_adds_local_basis():
    r = call("local_tax_refund_interest", {
        "refund_amount": 3_650_000, "end_date": "2027-01-09", "payments": [{"paid_on": "2026-12-30", "amount": 3_650_000}]})
    assert "error" not in r, r
    assert r["결과"]["지방세환급가산금"] == 3_100
    limits = r["결과"]["한계"]
    assert VERIFIED in limits[0] and "대통령령 제36728호" in limits[1]


def test_2027_basis_note_is_not_mutated_by_nonresident_calls():
    """비거주자 도구가 2027 대조 문구에 덧붙인 내용이 거주자 도구 결과나 다음 호출에 남지 않는다."""
    from korean_tax_calc_mcp.engine import calc_inhgift as G
    before_inh, before_gift = dict(G._2027_상속), dict(G._2027_증여)
    for kind in ("상속", "증여"):
        args = {"kind": kind, "event_date": "2027-01-01", "value": 1_000_000_000}
        first, second = call("nonresident_inheritance_gift", args), call("nonresident_inheritance_gift", args)
        assert "error" not in first
        assert first["판단"] == second["판단"]
    assert G._2027_상속 == before_inh and G._2027_증여 == before_gift


def test_national_refund_interest_2027_note_names_the_act_and_decree():
    note = _refund("2027-01-09", "2026-12-30")["한계"][0]
    # 모법(국세기본법 제52조 — 법률 제22143호 대조), 시행령 제43조의3(현행 대통령령 제36125호), 시행규칙 제19조의3(현행 재정경제부령 제18호)
    assert "국세기본법 제52조" in note and "법률 제22143호" in note
    assert "국세기본법 시행령 제43조의3" in note and "대통령령 제36125호" in note
    assert "국세기본법 시행규칙 제19조의3" in note and "재정경제부령 제18호" in note
