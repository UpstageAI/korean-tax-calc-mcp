"""무신고가산세 법정신고기한 2015~2016년분 — 법률 제12848호 부칙 제10조로 신·구 규정을 가른다.
개정규정(2015.1.1. 시행본): 무신고납부세액 × 20%(부정행위 40%, 국제거래 60%). 구 규정(2014.7.2. 시행본): (산출세액등 − 기납부세액) × 20%(부정행위 40%, 60% 없음)."""
from datetime import date

from korean_tax_calc_mcp.engine.calc_nofiling_penalty import nofiling_penalty as f


def test_new_rule_by_period_start():
    r = f(unfiled_tax=3_000_000, due=date(2016, 5, 31), tax_type="종합소득세", event_on=date(2015, 1, 1), late_filed_on=date(2016, 6, 30))
    assert r["결과"]["가산세"] == 300_000 and "2015.1.1. 시행본" in r["근거"] and "제10조제1항" in str(r["판단"])
    lim = str(r["한계"])
    assert "제6항, 2015.1.1. 시행본" in lim and "금융·보험업자가 아닌 자" not in lim and "60%" not in str(r["판단"][0])


def test_old_rule_transfer_before_2015_07_01():
    # 양도일 2015-03-10 → 구 규정: (500만 − 100만) × 20% = 80만
    r = f(unfiled_tax=0, due=date(2016, 5, 31), tax_type="양도소득세", event_on=date(2015, 3, 10), old_computed_tax=5_000_000, old_prepaid_tax=1_000_000)
    assert r["결과"]["가산세"] == 800_000 and r["근거"].startswith("구 국세기본법 제47조의2제1항 본문") and "제5항" in r["근거"]
    assert any("unfiled_tax는 쓰지 않음" in x for x in r["주의"]) and "소득세법 제114조" in str(r["한계"])
    r2 = f(unfiled_tax=9_999_999, due=date(2016, 5, 31), tax_type="양도소득세", event_on=date(2015, 3, 10), old_computed_tax=5_000_000, old_prepaid_tax=1_000_000)
    assert r2["결과"]["가산세"] == 800_000 and any("9,999,999원은 쓰지 않음" in x for x in r2["주의"])
    # 양도일 2015-07-01 → 개정규정
    r = f(unfiled_tax=4_000_000, due=date(2016, 5, 31), tax_type="양도소득세", event_on=date(2015, 7, 1))
    assert r["결과"]["가산세"] == 800_000 and "2015.1.1. 시행본" in r["근거"]


def test_old_rule_fraud_with_prepaid_gives_both():
    r = f(unfiled_tax=0, due=date(2016, 5, 31), tax_type="양도소득세", event_on=date(2015, 3, 10), kind="부정행위",
          old_computed_tax=5_000_000, old_prepaid_tax=1_000_000)
    cases = r["결과"]["경우별"]
    assert sorted(v["가산세"] for v in cases.values()) == [1_600_000, 2_000_000] and r["확인할 것"]


def test_old_rule_no_60_percent_and_books():
    r = f(unfiled_tax=0, due=date(2015, 12, 31), tax_type="상속세", event_on=date(2015, 6, 1), kind="역외_부정행위", old_computed_tax=5_000_000)
    assert r["결과"]["가산세"] == 2_000_000 and "60%가 없어" in str(r["판단"])
    # 복식부기: max((1,000만 − 200만) × 20%, (10억 − 2억) × 7/10,000) = max(160만, 56만)
    r = f(unfiled_tax=0, due=date(2015, 5, 31), tax_type="종합소득세", event_on=date(2014, 1, 1), books_or_corporation=True, revenue=1_000_000_000,
          old_computed_tax=10_000_000, old_prepaid_tax=2_000_000, old_prepaid_revenue=200_000_000)
    assert r["결과"]["가산세"] == 1_600_000 and r["결과"]["수입금액_기준_금액"] == 560_000


def test_new_rule_offshore_60_cites_2015_text():
    r = f(unfiled_tax=10_000_000, due=date(2016, 3, 31), tax_type="법인세", event_on=date(2015, 1, 1), kind="역외_부정행위",
          offshore_kind="국제거래", traded_on=date(2015, 5, 1))
    assert r["결과"]["가산세"] == 6_000_000 and "제2항 본문 괄호" in str(r["판단"]) and "제1항제1호" not in str(r["판단"][0]["근거"])


def test_inputs_required_and_scoped():
    assert "tax_type" in str(f(unfiled_tax=1, due=date(2016, 5, 31))["문제"])
    assert "event_on" in str(f(unfiled_tax=1, due=date(2016, 5, 31), tax_type="증여세")["문제"])
    assert "2015-01-01 이후분만" in str(f(unfiled_tax=1, due=date(2014, 12, 31))["문제"])
    assert "때만" in str(f(unfiled_tax=1, due=date(2018, 5, 31), tax_type="종합소득세")["문제"])
    assert "old_computed_tax" in str(f(unfiled_tax=1, due=date(2016, 5, 31), tax_type="종합소득세", event_on=date(2015, 1, 1), old_computed_tax=1)["문제"])
    assert "old_computed_tax" in str(f(unfiled_tax=0, due=date(2016, 5, 31), tax_type="양도소득세", event_on=date(2015, 3, 1))["문제"])
