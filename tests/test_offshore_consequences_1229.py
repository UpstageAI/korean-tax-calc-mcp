"""역외 부과·가산세 개정 경계와 행위일에 따른 처벌 금액 기준을 MCP 입구에서 대조한다."""
from unittest import TestCase

import pytest

from tests._helpers import call

CHECK = TestCase()
BASE = {"tax": "소득세", "due_date": "2020-06-01", "accrued_on": "2019-12-31",
        "filing": "과소신고", "evaded_tax": 100_000_000, "fraud": True, "offshore": True}


def report(**changes):
    return call("offshore_consequences", {**BASE, **changes})


def result(**changes):
    return report(**changes)["결과"]


def crime(**changes):
    return result(**changes)["처벌 기준 대조(참고)"]


@pytest.mark.parametrize("accrued,due,years", [
    ("2018-12-31", "2019-05-31", 5), ("2019-12-31", "2020-05-31", 7),
])
def test_ordinary_offshore(accrued, due, years):
    out = result(accrued_on=accrued, due_date=due, fraud=False)
    CHECK.assertEqual(out["제척기간"]["결과"]["제척기간(년)"], years)
    CHECK.assertEqual(out["가산세"]["결과"]["세율"], 0.1)


@pytest.mark.parametrize("kind,years", [("국제거래", 15), ("국외자산·용역", 10), (None, None)])
def test_earlier_fraud_limitation(kind, years):
    box = result(accrued_on="2018-12-31", due_date="2019-05-31", offshore_kind=kind)["제척기간"]["결과"]
    if years is None:
        CHECK.assertEqual({x["제척기간(년)"] for x in box["경우별"].values()}, {10, 15})
    else:
        CHECK.assertEqual(box["제척기간(년)"], years)


@pytest.mark.parametrize("filing", ["과소신고", "무신고"])
@pytest.mark.parametrize("trade,rate", [("2019-12-31", 40), ("2020-01-01", 60), (None, None)])
def test_trade_and_totals(filing, trade, rate):
    out = result(filing=filing, accrued_on="2020-12-31", due_date="2021-05-31", paid_on="2021-06-15",
                 offshore_kind="국외자산·용역", traded_on=trade)
    late = out["납부지연가산세"]["결과"]["가산세"]
    if rate is None:
        cases = out["가산세"]["결과"]["경우별"]
        CHECK.assertEqual({x["가산세"] for x in cases.values()}, {40_000_000, 60_000_000})
        for name, branch in cases.items():
            CHECK.assertEqual(out["합계"]["경우별"][name]["총액"], BASE["evaded_tax"] + branch["가산세"] + late)
    else:
        CHECK.assertEqual(out["가산세"]["결과"]["가산세"], rate * 1_000_000)
        CHECK.assertEqual(out["합계"]["총액"], BASE["evaded_tax"] + rate * 1_000_000 + late)


@pytest.mark.parametrize("day,article,fine,amount,hit", [
    ("2018-06-30", "제34조의2", "20% 이하", 6_000_000_000, True),
    ("2018-12-31", "제34조의2", "20% 이하", 5_000_000_000, False),
    ("2019-01-01", "제16조", "13% 이상 20% 이하", 5_000_000_001, True),
    ("2019-07-01", "제16조", "13% 이상 20% 이하", 6_000_000_000, True),
    ("2020-12-31", "제34조제1항", "13% 이상", 5_000_000_000, False),
    ("2021-01-01", "제53조제1항", "13% 이상", 5_000_000_000, False),
])
def test_account(day, article, fine, amount, hit):
    box = crime(account_filing_due=day, unreported_account_amount=amount)["해외금융계좌"]
    CHECK.assertIn(article, box["근거"])
    CHECK.assertIn(fine, box["법정형"])
    CHECK.assertEqual(box["적용 판(행위일)"]["행위일"], day)
    CHECK.assertIs(box["닿는지"], hit)


@pytest.mark.parametrize("amount,total,first,second", [
    (299_999_999, 900_000_000, False, False), (300_000_000, 1_000_000_000, True, False),
    (300_000_000, 1_000_000_001, False, False), (599_800_000, 2_000_000_000, False, True),
    (499_999_999, None, None, False), (500_000_000, None, None, True),
])
def test_evasion(amount, total, first, second):
    rows = crime(evaded_tax=amount, tax_due_total=total)
    CHECK.assertIs(rows["제3조제1항 단서 제1호"]["닿는지"], first)
    CHECK.assertIs(rows["제3조제1항 단서 제2호"]["닿는지"], second)


@pytest.mark.parametrize("amount,lower,upper", [
    (499_000_000, False, False), (500_000_000, True, False), (999_999_999, True, False), (1_000_000_000, False, True),
])
def test_annual(amount, lower, upper):
    rows = crime(annual_evaded_tax=amount)
    CHECK.assertIs(rows["특가법 제8조제1항제2호"]["닿는지"], lower)
    CHECK.assertIs(rows["특가법 제8조제1항제1호"]["닿는지"], upper)


@pytest.mark.parametrize("changes", [
    {"fraud": False, "offshore_kind": "국제거래"},
    {"offshore": False, "fraud_tax": 30_000_000, "books_or_corporation": True, "revenue": 50_000_000_000},
    {"offshore_kind": "국외자산·용역", "traded_on": "2019-12-31"},
    {"filing": "무신고", "offshore_kind": "국제거래", "books_or_corporation": True, "revenue": 50_000_000_000},
    {"filing": "무신고", "fraud": False, "tax": "부가가치세", "zero_rated_base": 15_000_000, "notice_on": "2020-06-15"},
    {"accrual_base": "2018-12-31", "accrued_on": None, "due_date": "2019-05-31", "filing": "무신고"},
    {"tax": "상속세", "inheritance_gift": True, "filing": "무신고"},
])
def test_component_payloads(changes):
    r = report(**{**{"paid_on": None if "notice_on" in changes else "2020-06-15"}, **changes})
    tools = {"제척기간": "assessment_limitation", "납부지연가산세": "late_payment_penalty",
             "가산세": "nofiling_penalty" if changes.get("filing") == "무신고" else "underreporting_penalty"}
    for box, name in tools.items():
        args = r["넘길 도구"][name]
        direct = call(name, args)
        for transport in ("엑셀", "호출_id", "안내"):
            direct.pop(transport, None)
        CHECK.assertIn("결과", direct)
        CHECK.assertEqual(r["결과"][box], direct)
    late_args = r["넘길 도구"]["late_payment_penalty"]
    CHECK.assertEqual(late_args["accrued_on"], changes.get("accrual_base", BASE["accrued_on"]))
    CHECK.assertIs(late_args["notice"], "notice_on" in changes)


def test_absent_facts_and_unknown_total():
    required = {k: v for k, v in BASE.items() if k not in ("offshore", "fraud")}
    r = call("offshore_consequences", required)
    CHECK.assertNotIn("오류 종류", r)
    CHECK.assertTrue({"offshore", "fraud"}.issubset(r["필요한 입력"]))
    CHECK.assertIn("부정행위", " ".join(r["확인할 것"]))
    CHECK.assertNotIn("가산세", r["결과"])
    r = report(offshore=False)
    CHECK.assertIn("paid_on", " ".join(r["필요한 입력"]))
    CHECK.assertIsNone(r["결과"]["합계"]["총액"])
    CHECK.assertEqual(r["결과"]["합계"]["본세와 가산세 소계"], 140_000_000)
    CHECK.assertIn("evaded_tax", " ".join(r["가정"]))
    CHECK.assertEqual(crime()["특가법 제8조제1항제2호"]["넣은 금액"]["연간 포탈세액등"], BASE["evaded_tax"])


def test_alternate_late_payment_totals():
    out = result(offshore_kind="국외자산·용역", paid_on="2026-07-02")
    alt = out["납부지연가산세"]["결과"]["달리_볼_때"]["가산세"]
    for name, row in out["합계"]["경우별"].items():
        CHECK.assertEqual(row["달리_볼_때"]["총액"], BASE["evaded_tax"] + out["가산세"]["결과"]["경우별"][name]["가산세"] + alt)


def test_partial_fraud_and_conflicting_inputs():
    r = crime(evaded_tax=500_000_000, fraud_tax=100_000_000)
    CHECK.assertFalse(r["제3조제1항 단서 제2호"]["닿는지"])
    bad = report(paid_on="2020-06-02", notice_on="2020-06-03")
    CHECK.assertEqual(list(bad)[-1], "오류 종류")
    CHECK.assertEqual(bad["오류 종류"], "입력")


@pytest.mark.parametrize("event,old", [("2014-12-31", True), ("2015-01-01", False)])
def test_early_amendment(event, old):
    args = dict(due_date="2016-05-31", accrued_on="2015-12-31", tax_type="종합소득세", event_on=event, offshore_kind="국제거래")
    box = result(**args)["가산세"]
    if old:
        CHECK.assertEqual(box["오류 종류"], "범위 밖")
    else:
        CHECK.assertEqual(box["결과"]["가산세"], 60_000_000)
    if old:
        args.update(old_computed_tax=100_000_000, old_prepaid_tax=0)
    nf = result(**args, filing="무신고")["가산세"]["결과"]
    CHECK.assertEqual(nf["가산세"], 40_000_000 if old else 60_000_000)


def test_government_assessed_tax_needs_act_date_but_account_has_own_date():
    args = {"tax": "증여세", "inheritance_gift": True, "account_filing_due": "2018-12-31", "unreported_account_amount": 6_000_000_000}
    rows = crime(**args)
    CHECK.assertNotIn("제3조제1항 단서 제1호", rows)
    CHECK.assertIn("act_date", rows["필요한 입력"])
    CHECK.assertTrue(rows["해외금융계좌"]["닿는지"])
    rows = crime(**args, act_date="2021-01-05")
    CHECK.assertEqual(rows["제3조제1항 본문"]["적용 판(행위일)"]["행위일"], "2021-01-05")


def test_law_table_coverage_and_missing_account():
    rows = crime(due_date="2027-01-01", account_filing_due="2015-12-31")
    CHECK.assertIn("대조 범위 밖", rows)
    CHECK.assertIsNone(rows["해외금융계좌"]["닿는지"])
    rows = crime(unreported_account_amount=6_000_000_000)
    CHECK.assertIsNone(rows["해외금융계좌"]["법정형"])


def test_no_fraud_skips_evasion_rows_but_keeps_account():
    rows = crime(fraud=False, evaded_tax=600_000_000, account_filing_due="2019-07-01", unreported_account_amount=6_000_000_000)
    CHECK.assertIn("조세포탈", rows)
    CHECK.assertNotIn("제3조제1항 단서 제2호", rows)
    CHECK.assertNotIn("특가법 제8조제1항제1호", rows)
    CHECK.assertNotIn("필요한 입력", rows)
    CHECK.assertTrue(rows["해외금융계좌"]["닿는지"])


def test_annual_default_follows_fraud_tax():
    r = report(evaded_tax=900_000_000, fraud_tax=500_000_000)
    CHECK.assertEqual(r["결과"]["처벌 기준 대조(참고)"]["특가법 제8조제1항제2호"]["넣은 금액"]["연간 포탈세액등"], 500_000_000)
    CHECK.assertIn("fraud_tax로 보았습니다", " ".join(r["가정"]))


def test_property_and_stamp_tax_filing_penalty_scope():
    base = dict(tax="종합부동산세", due_date="2024-12-16", accrued_on="2024-06-01",
                filing="무신고", evaded_tax=10_000_000, fraud=False, offshore=False, paid_on="2025-01-15")
    out = call("offshore_consequences", base)["결과"]
    CHECK.assertEqual(out["제척기간"]["결과"]["제척기간(년)"], 5)
    CHECK.assertEqual(out["가산세"]["결과"]["가산세"], 0)
    CHECK.assertEqual(out["합계"]["가산세"], 0)
    CHECK.assertEqual(out["합계"]["본세와 가산세 소계"], 10_000_000)
    stamp = call("offshore_consequences", {**base, "tax": "인지세", "filing": "과소신고"})["결과"]
    CHECK.assertNotIn("합계", stamp)
    CHECK.assertIn("인지세법 제8조", str(stamp["가산세"]))


@pytest.mark.parametrize("changes", [
    {"tax_due_total": 100}, {"annual_evaded_tax": 1},
    {"fraud": False, "revenue": 5_000_000, "books_or_corporation": True},
])
def test_inconsistent_amounts_rejected(changes):
    out = report(**changes)
    CHECK.assertNotIn("결과", out)


def test_crime_day_is_day_after_due_and_assumed_fraud_noted():
    rows = crime(due_date="2015-12-31", accrued_on="2014-12-31", fraud=None)
    CHECK.assertEqual(rows["제3조제1항 단서 제2호"]["적용 판(행위일)"]["행위일"], "2016-01-01")
    CHECK.assertIn("가정", rows)
    CHECK.assertNotIn("가정", crime())


def test_no_fraud_tolerates_act_date_and_notes_unused_inputs():
    out = report(fraud=False, act_date="2020-07-01", traded_on="2019-06-30", notice_on="2020-07-01")
    CHECK.assertIn("결과", out)
    joined = " ".join(out["가정"])
    CHECK.assertIn("traded_on", joined)
    CHECK.assertIn("제47조의4제1항제3호", joined)
    CHECK.assertNotIn("결과", report(act_date="2020-07-01"))


def test_unknown_fraud_with_revenue_asks_instead_of_error_and_act_date_note():
    out = report(fraud=None, books_or_corporation=True, revenue=5_000_000)
    CHECK.assertIn("fraud", out["필요한 입력"])
    joined = " ".join(report(act_date="2020-06-01")["가정"])
    CHECK.assertIn("act_date는 쓰지 않고", joined)
