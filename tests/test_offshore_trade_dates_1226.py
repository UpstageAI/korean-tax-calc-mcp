"""역외거래 부정행위 가산세 60%·부과제척기간 15년의 시점 — 그 전에는 '국제거래'만.

조문 근거(법제처 시행본, 조회일 2026-12-26):
- 국세기본법 제47조의2제1항제1호·제47조의3제1항제1호가목: 2019.1.1. 시행본 '국제거래에서 발생한 부정행위인 경우에는 100분의 60',
  2020.1.1. 시행본 '역외거래에서 발생한 부정행위인 경우에는 100분의 60'. 법률 제16841호 부칙 제7조: 개정규정은 이 법 시행(2020.1.1.) 이후 거래하는 분부터.
- 국세기본법 제26조의2제1항제1호: 2018.4.1. 시행본 '국제거래에서 발생한 부정행위로 … 15년간', 2019.1.1. 시행본 '역외거래{국제거래 및 거래 당사자 양쪽이
  거주자인 거래로서 국외에 있는 자산의 매매·임대차, 국외에서 제공하는 용역과 관련된 거래}에서 발생한 부정행위로 … 15년간'.
  법률 제16097호 부칙 제10조: 이 법 시행(2019.1.1.) 전에 납세의무가 성립한 분은 종전 규정.
"""
import pytest

from tests._helpers import call

M = 1_000_000
C60 = "60%: 국제거래에서 발생한 부정행위(또는 2020.1.1. 이후 거래한 역외거래)"
C40 = "40%: 2019.12.31.까지 거래한 거주자끼리의 국외 자산·용역 거래에서 발생한 부정행위"
C15 = "15년: 국제거래에서 발생한 부정행위"
C10 = "10년: 거주자끼리의 국외 자산·용역 거래에서 발생한 부정행위(2018.12.31.까지 성립분)"


def up(**kw):
    return call("underreporting_penalty", {"additional_tax": 100 * M, "fraud": True, "offshore": True, **kw})


def nf(**kw):
    return call("nofiling_penalty", {"unfiled_tax": 100 * M, "kind": "역외_부정행위", **kw})


def al(**kw):
    return call("assessment_limitation", {"case": "부정행위", "offshore": True, **kw})


# ── 과소신고가산세 ───────────────────────────────────────────────
@pytest.mark.parametrize("traded_on,kind,amount", [
    ("2019-12-31", "국외자산·용역", 40 * M), ("2020-01-01", "국외자산·용역", 60 * M),
    ("2019-12-31", "국제거래", 60 * M), ("2016-03-02", "국제거래", 60 * M),
    ("2020-01-01", None, 60 * M)])
def test_underreport_by_trade_date(traded_on, kind, amount):
    r = up(traded_on=traded_on, offshore_kind=kind, due="2020-05-31")
    assert r["결과"]["가산세"] == amount and r["결과"]["세율"] == amount / (100 * M)
    assert r["판단"][0]["항목"] == "역외거래 가산세율"
    if amount == 40 * M:
        assert "법률 제16841호 부칙 제7조" in r["판단"][0]["근거"]


@pytest.mark.parametrize("due", ["2017-05-31", "2019-12-31"])
def test_underreport_due_before_2020_without_kind_shows_both(due):
    r = up(due=due)
    assert "가산세" not in r["결과"]
    assert {k: v["가산세"] for k, v in r["결과"]["경우별"].items()} == {C60: 60 * M, C40: 40 * M}
    assert r["판단"][0]["결론"].startswith("확인 필요") and "offshore_kind" in r["판단"][0]["결론"]
    assert any("비거주자·외국법인" in x for x in r["확인할 것"])


def test_underreport_due_before_2020_domestic_is_40():
    r = up(due="2019-12-31", offshore_kind="국외자산·용역")
    assert r["결과"]["가산세"] == 40 * M


@pytest.mark.parametrize("due", ["2020-01-01", "2021-12-31", "2022-01-01", "2026-05-31", None])
@pytest.mark.parametrize("kind", [None, "국외자산·용역"])
def test_underreport_due_2020_or_later_without_trade_date_shows_both(due, kind):
    # 부칙 제7조는 '거래하는 분' — 2020.1.1. 이후 기한에도 2019년 이전 거래가 섞일 수 있어 기한으로 미루어 단정하지 않는다
    r = up(offshore_kind=kind, **({"due": due} if due else {}))
    assert {k: v["가산세"] for k, v in r["결과"]["경우별"].items()} == {C60: 60 * M, C40: 40 * M}
    assert "traded_on" in r["판단"][0]["결론"] and r["확인할 것"]


def test_underreport_both_cases_keep_reduction_and_parts():
    r = up(fraud_tax=30 * M, reduction="수정신고", due="2020-05-31", amended_on="2020-06-30")
    a, b = r["결과"]["경우별"][C60], r["결과"]["경우별"][C40]
    assert (a["감면전_가산세"], a["감면율"], a["가산세"]) == (25 * M, 0.9, 2_500_000)       # 30 × 60% + 70 × 10%
    assert (b["감면전_가산세"], b["감면율"], b["가산세"]) == (19 * M, 0.9, 1_900_000)       # 30 × 40% + 70 × 10%
    assert set(r["계산"]) == {C60, C40}


def test_underreport_non_offshore_unchanged():
    assert call("underreporting_penalty", {"additional_tax": 100 * M, "fraud": True})["결과"] == {"가산세": 40 * M, "세율": 0.4}


@pytest.mark.parametrize("kw,word", [
    ({"offshore": False, "offshore_kind": "국제거래"}, "offshore_kind"),
    ({"offshore": False, "traded_on": "2019-01-01"}, "traded_on"),
    ({"traded_on": "2019-13-01"}, "traded_on"),
])
def test_underreport_input_checks(kw, word):
    r = up(**kw)
    assert r["error"] == "입력 확인 필요 — 계산하지 않음" and word in " ".join(r["문제"])


# ── 무신고가산세 ─────────────────────────────────────────────────
def test_nofiling_by_trade_date_and_kind():
    assert nf(due="2020-05-31", traded_on="2019-12-31", offshore_kind="국외자산·용역")["결과"]["가산세"] == 40 * M
    assert nf(due="2020-05-31", traded_on="2020-01-01", offshore_kind="국외자산·용역")["결과"]["가산세"] == 60 * M
    assert nf(due="2019-05-31", offshore_kind="국제거래")["결과"]["가산세"] == 60 * M
    assert set(nf(due="2026-05-31")["결과"]["경우별"]) == {C60, C40}                    # 거래일이 없으면 기한이 늦어도 두 금액
    assert nf(due="2026-05-31", traded_on="2025-03-01")["결과"]["가산세"] == 60 * M
    both = nf(due="2019-05-31")
    assert {k: v["가산세"] for k, v in both["결과"]["경우별"].items()} == {C60: 60 * M, C40: 40 * M}
    # 40%로 갈린 경우의 근거는 일반 부정행위 조문(제1항제1호)
    r = nf(due="2019-05-31", offshore_kind="국외자산·용역")
    assert r["결과"]["적용_비율"] == "40%" and "제47조의2제1항제1호" in r["근거"]


def test_nofiling_both_keeps_revenue_floor():
    r = nf(due="2019-05-31", books_or_corporation=True, revenue=100_000 * M)          # 수입금액 × 1만분의 14 = 140백만 > 세액 기준
    assert [v["가산세"] for v in r["결과"]["경우별"].values()] == [140 * M, 140 * M]


def test_nofiling_both_keeps_limits():
    single = nf(due="2019-05-31", offshore_kind="국제거래")
    both = nf(due="2019-05-31")
    assert both["한계"] == single["한계"] and len(both["한계"]) == 5
    assert both["근거"] == single["근거"] == "국세기본법 제47조의2제1항제1호"     # 두 경우 같은 조문이면 한 줄


def test_nofiling_input_checks():
    r = call("nofiling_penalty", {"unfiled_tax": 1, "due": "2020-05-31", "kind": "부정행위", "offshore_kind": "국제거래"})
    assert "offshore_kind" in " ".join(r["문제"])
    r = call("nofiling_penalty", {"unfiled_tax": 1, "due": "2020-05-31", "kind": "부정행위", "traded_on": "2019-01-01"})
    assert "traded_on" in " ".join(r["문제"])


# ── 부과제척기간 ─────────────────────────────────────────────────
@pytest.mark.parametrize("acc,kind,years", [
    ("2018-12-31", "국외자산·용역", 10), ("2019-01-01", "국외자산·용역", 15),
    ("2018-12-31", "국제거래", 15), ("2019-01-01", None, 15)])
def test_limitation_by_accrual_date(acc, kind, years):
    r = al(due_date="2019-07-25", accrued_on=acc, offshore_kind=kind)
    assert r["결과"]["제척기간(년)"] == years


def test_limitation_before_2019_without_kind_shows_both():
    r = al(due_date="2017-05-31")
    cases = r["결과"]["경우별"]
    assert (cases[C15]["제척기간(년)"], cases[C15]["만료일"]) == (15, "2032-05-31")
    assert (cases[C10]["제척기간(년)"], cases[C10]["만료일"]) == (10, "2027-05-31")
    assert r["판단"][0]["결론"].startswith("확인 필요") and "법률 제16097호 부칙 제10조" in r["판단"][0]["근거"]


def test_limitation_2019_due_needs_accrual_unless_international():
    r = al(due_date="2019-05-31")
    assert "error" in r and "offshore_kind='국제거래'" in r["문제"][0]
    assert al(due_date="2019-05-31", offshore_kind="국제거래")["결과"]["제척기간(년)"] == 15
    # 성립일을 세목·기준일로 넣어도 같음 — 2018년 귀속 소득세(성립 2018-12-31)
    r = al(due_date="2019-05-31", tax="소득세", accrual_base="2018-12-31", offshore_kind="국외자산·용역")
    assert r["결과"]["제척기간(년)"] == 10 and any(j["항목"] == "역외거래 부정행위 제척기간" for j in r["판단"])


def test_limitation_after_2019_unchanged():
    assert al(due_date="2020-05-31")["결과"]["제척기간(년)"] == 15
    assert al(due_date="2026-05-31", offshore_kind="국외자산·용역")["결과"]["제척기간(년)"] == 15


def test_limitation_other_cases_unchanged_by_kind():
    # 일반·무신고의 역외 가산(7년·10년)은 국제거래도 2019.1.1. 이후 성립분부터
    assert call("assessment_limitation", {"due_date": "2018-05-31", "case": "일반", "offshore": True, "offshore_kind": "국제거래"})["결과"]["제척기간(년)"] == 5
    assert call("assessment_limitation", {"due_date": "2018-05-31", "case": "부정행위"})["결과"]["제척기간(년)"] == 10
    r = call("assessment_limitation", {"due_date": "2018-05-31", "offshore_kind": "국제거래"})
    assert "offshore_kind" in " ".join(r["문제"])


def test_limitation_reason_date_needs_accrual_for_domestic_fraud():
    r = al(due_date="2020-03-02", start="추징사유발생일")
    assert "error" in r and "accrued_on" in r["error"]
    assert al(due_date="2020-03-02", start="추징사유발생일", offshore_kind="국제거래")["결과"]["제척기간(년)"] == 15


def test_overseas_reporting_passes_both_cases():
    r = call("overseas_reporting_obligations", {"tax_due_date": "2018-05-31", "tax_case": "부정행위"})
    lim = r["결과"]["역외거래 부과제척기간"]
    assert {c: v["제척기간(년)"] for c, v in lim["경우별"].items()} == {C15: 15, C10: 10}
    assert "offshore_kind" in lim["확인할 것"]
    r = call("overseas_reporting_obligations", {"tax_due_date": "2022-05-31", "tax_case": "부정행위"})
    assert r["결과"]["역외거래 부과제척기간"]["제척기간(년)"] == 15


@pytest.mark.parametrize("case,years", [("부정행위", (15, 10)), ("일반", (7, 5)), ("무신고", (10, 7))])
def test_overseas_reporting_2019_due_shows_both_accrual_cases(case, years):
    # 전에는 일반·무신고는 accrued_on을 받지 않는 도구에서 오류, 부정행위는 언제나 15년
    r = call("overseas_reporting_obligations", {"tax_due_date": "2019-05-31", "tax_case": case})
    lim = r["결과"]["역외거래 부과제척기간"]
    assert tuple(v["제척기간(년)"] for v in lim["경우별"].values()) == years
    assert "accrued_on" in lim["확인할 것"] or "성립일" in lim["확인할 것"]
