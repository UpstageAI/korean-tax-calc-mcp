"""국외 증여·국외전출세의 시행일, 부칙의 기준 행위, 실제 도구의 경계값."""
import hashlib
import json
import re
from datetime import date
from pathlib import Path

import pytest

from korean_tax_calc_mcp import server
from korean_tax_calc_mcp.engine.rate_table import rate_bounds, select_rate

RECORDS = Path(__file__).parent / "fixtures" / "law_records" / "offshore"
EDITIONS = json.loads((RECORDS / "editions.json").read_text(encoding="utf-8"))
M = 1_000_000


def body(name):
    return (RECORDS / (name + ".txt")).read_text(encoding="utf-8").split("\n\n", 1)[1].removesuffix("\n")


def start(series):
    return rate_bounds("intl_transfer." + series)[0]


@pytest.mark.parametrize("edition", EDITIONS, ids=lambda row: row["file"])
def test_excerpt_identity(edition):
    header, article = (RECORDS / edition["file"]).read_bytes().decode().split("\n\n", 1)
    assert f"{edition['article']} — 시행일 {edition['effective']} 판(MST {edition['mst']}," in header
    assert hashlib.sha256(article.removesuffix("\n").encode()).hexdigest() == edition["sha256"]


@pytest.mark.parametrize("edition", [row for row in EDITIONS if row["article"] == "제21조"])
def test_legacy_gift_rules_follow_paragraphs(edition):
    text = body(Path(edition["file"]).stem)
    on = date.fromisoformat("-".join((edition["effective"][:4], edition["effective"][4:6], edition["effective"][6:])))
    row = select_rate("intl_transfer.old_foreign_gift", on)
    rule = row.value
    assert edition["mst"] in row.source
    assert rule["unrelated_required"] == ("특수관계인이 아닌 경우" in text)
    assert rule["foreign_credit"] == ("증여세 산출세액에서 공제한다" in text)
    assert (rule["excluded_property"] is not None) == ("재산 중 국외에 있는 재산은 제외한다" in text)
    if rule["excluded_property"]:
        assert rule["excluded_property"] + "에 따른 재산" in text
    assert rule["references"] + "를 준용한다" in text
    incorporation = next(line for line in text.splitlines() if "를 준용한다" in line)
    assert rule["incorporation"] == f"제21조제{'①②③④⑤'.index(incorporation[0]) + 1}항"
    assert "②" in text and "현황을 반영한 시가" in text and rule["valuation"] == "제21조제2항"


def test_dates_and_both_credit_caps_from_records():
    transition = body("224311_17651")
    assert "2015년 1월 1일 이후 증여하는 분" in transition
    assert "2017년 1월 1일 이후 거주자가 비거주자에게" in transition
    old, new = body("220783_38-2"), body("229421_72")
    assert f"[본조신설 {start('old_gift_credit'):%Y.%-m.%-d}]" in old
    assert "공포한 날부터 시행" in body("220783_26078")
    assert "비율이 1보다 큰 경우에는 비율을 1로" in old
    assert "공제한도는 「상속세 및 증여세법」에 따른 증여세 산출세액을 초과할 수 없다" in new
    for text in (old, new):
        formula = re.sub(r"[\s│]", "", text.split("②")[1].split("③")[0])
        assert "외국의법령에따라증여세를납부한증여재산의" in formula
        assert "「상속세및증여세법」에따른증여세과세표준" in formula
    assert "과세연도" in body("229421_31448") and "소득세 및 법인세" in body("229421_31448")


def test_exit_table_uses_distinct_events():
    effective = body("206312_16104")
    assert "2019년 1월 1일" in effective and start("exit_sale_claim") == date(2019, 1, 1)
    assert "시행 이후 거주자가 출국하는 경우" in effective
    assert "제118조의15제5항의 개정규정은 이 법 시행 이후 국외전출자 국내주식등을 양도하는 분" in effective
    assert "다시 취득한 것으로 본다" in body("199742_118-15")
    assert "실제 양도한 날부터 2년 이내" in body("206312_118-15")
    assert "2022년 1월 1일" in body("237497_18578") and start("exit_refund_penalty") == date(2022, 1, 1)
    assert "환급하지 아니한다" not in body("199742_118-17")
    for mst in ("237497", "247467", "280405", "292829"):
        article = body(mst + "_118-17")
        assert "그 사유가 발생한 날부터 1년 이내" in article
        assert "산출세액에 더하여진 금액은 환급하지 아니한다" in article
        assert "국세환급가산금을 가산하지 아니한다" in article
    assert start("exit_return_basis") == date(2027, 1, 1)
    assert "양도가액과 같거나 높은 경우" in body("292829_118-17")


def gift(day, **inputs):
    return server.foreign_gift_tax(gift_date=day, gift_value=100 * M, **inputs)


def test_foreign_assessment_exemption_changed_on_gift_date():
    facts = {"related_party": True, "foreign_tax_assessed": True}
    assert gift("2014-12-31", **facts)["결과"]["납부할세액"] == 0
    r = gift("2015-01-01", **facts)
    assert r["결과"]["납세의무"] == "있음(증여자)"
    assert r["결과"]["납부할세액"] is None and "상증법" in r["문제"][0]
    assert gift("2015-01-01", related_party=False, foreign_tax_assessed=True)["결과"]["납부할세액"] == 0
    assert gift("2014-01-01", domestic_gift_tax=True)["결과"]["납부할세액"] == 0
    assert "error" in gift("2013-12-31")


def test_removed_property_exclusion_and_year_specific_filing_credit():
    assert gift("2016-12-31", domestic_gift_tax=True)["결과"]["납세의무"] == "특례 대상 아님"
    assert gift("2016-12-31")["결과"]["증여재산공제_미적용"]["납부할세액"] == 9 * M
    assert gift("2017-01-01", domestic_gift_tax=True)["결과"]["증여재산공제_미적용"]["납부할세액"] == 9_300_000


@pytest.mark.parametrize("day", ["2020-12-31", "2021-01-01", "2021-02-16", "2021-02-17"])
@pytest.mark.parametrize("foreign_base,limit", [(50 * M, 5 * M), (150 * M, 10 * M)])
def test_gift_credit_boundaries(day, foreign_base, limit):
    r = gift(day, foreign_tax_paid=8 * M, foreign_tax_base=foreign_base)
    out = r["결과"]["증여재산공제_미적용"]
    credit = min(8 * M, limit)
    assert (out["외국납부세액공제_한도"], out["외국납부세액공제"]) == (limit, credit)
    assert out["납부할세액"] == (10 * M - credit) * 97 // 100
    if "2021-01-01" <= day < "2021-02-17":
        assert "두 시행령의 한도 식이 같아 어느 쪽을 적용해도 같은 금액" in str(r["근거"])


HOLDING = {"market_value": 200 * M, "acquisition_cost": 100 * M}
EXIT = {"residence_years_in_10": 8, "major_shareholder": True, "holdings": [HOLDING],
        "holdings_reported": False, "unreported_face_value": 10 * M}


def refund(day, reason="재입국", departed="2019-06-10", **more):
    return server.emigration_exit_tax(departure_date=departed, refund_reason=reason, refund_event_date=day,
                                      **EXIT, **more)["결과"]["재전입 등 환급 계산"]


@pytest.mark.parametrize("day,eligible", [("2024-06-09", True), ("2024-06-10", True), ("2024-06-11", False)])
def test_fifth_anniversary_inclusive(day, eligible):
    r = refund(day)
    assert r["환급액"] == (19_500_000 if eligible else 0)
    assert r["환급가산금 가산"] is eligible
    if day == "2024-06-10":
        assert r["신청기한"] == "2025-06-10"
    elif not eligible:
        assert r["신청기한"] is None and "실제 양도할 때" in r["실제 양도 시 취득가액 안내"]


@pytest.mark.parametrize("reason", ["증여", "상속", "재입국"])
def test_2022_penalty_exclusion_is_for_paid_refunds_only(reason):
    before, after = (refund(day, reason) for day in ("2021-12-31", "2022-01-01"))
    assert before["환급액"] == 19_700_000 and before["가산액 환급 제외"] == 0
    assert "시행 후 신청·환급" in before["시행 전후 신청"]
    assert after["환급액"] == 19_500_000 and after["가산액 환급 제외"] == 200_000
    assert after["환급가산금 가산"] is (reason == "재입국")
    assert refund("2022-01-01", reason, deferred=True)["납부유예 취소액"] == 19_700_000
    assert refund("2022-01-01", reason, refund_tax_amount=10 * M)["환급액"] == 9_800_000


def test_refund_leap_day_and_required_pair():
    r = refund("2024-02-29", departed="2020-02-29")
    assert r["5년 만료일"] == "2025-02-28" and r["신청기한"] == "2025-02-28"
    assert "refund_event_date" in server.emigration_exit_tax(departure_date="2019-06-10", refund_reason="증여", **EXIT)["error"]
    assert "error" in server.emigration_exit_tax(departure_date="2019-06-10", refund_reason="재입국",
                                                 refund_event_date="2019-06-09", **EXIT)


def sale(*days, **more):
    holdings = [dict(HOLDING, sale_price=150 * M, sale_date=day) for day in days]
    return server.emigration_exit_tax_after_sale(departure_date="2018-06-30", residence_years_in_10=8,
                                                major_shareholder=True, holdings=holdings, **more)["결과"]


def test_2018_sale_and_2019_claim_boundary_for_same_departure():
    early = sale("2018-12-31")
    assert early["출국 때 산출세액"] == 19_500_000 and early["출국분 납부 시 재취득가액"][0]["재취득가액"] == 200 * M
    assert early["종전 양도분"][0]["경정청구 기한"] is None and "확인 필요" in early["종전 양도분"][0]["확인"]
    later = sale("2019-01-01")
    assert later["낮은_세율"]["조정공제"] == 10 * M and later["낮은_세율"]["공제 뒤 세액(미신고 가산 포함)"] == 9_500_000
    assert later["경정청구"][0]["경정청구 기한"] == "2021-01-04"
    mixed = sale("2018-12-31", "2019-01-01")
    assert [x["종목"] for x in mixed["경정청구"]] == ["2"]
    assert [x["종목"] for x in mixed["종전 양도분"]] == ["1"]


def test_2018_deferred_filing_due_and_basis():
    r = sale("2019-01-01", deferred=True, deferral_applied_on="2018-09-01", paid_on="2019-01-31")
    assert r["출국분 납부 시 재취득가액"][0]["재취득가액"] is None
    assert r["납부유예"]["출국분 신고기한"].startswith("2018-10-01")


def test_amendment_dates_match_received_edition_list():
    rows = json.loads((RECORDS / "effective_dates.json").read_text(encoding="utf-8"))
    for row in rows:
        day = row["시행일자"]
        on = date(int(day[:4]), int(day[4:6]), int(day[6:]))
        table = "old_gift_credit" if row["법령명한글"].endswith("시행령") else "old_foreign_gift"
        selected = select_rate("intl_transfer." + table, on)
        assert selected.start == on and row["공포번호"] in selected.source


def test_known_credit_formula_since_decree_and_first_weeks_without_it():
    facts = {"foreign_tax_paid": M, "foreign_tax_base": 10 * M}
    first = gift("2015-01-01", **facts)
    assert any("제38조의2 신설 전" in issue for issue in first["문제"])
    assert all("제38조의2 신설 전" not in issue for issue in gift("2015-02-03", **facts)["문제"])
    assert gift("2016-02-03", **facts)["결과"]["증여재산공제_미적용"]["외국납부세액공제"] == M
    assert gift("2014-12-31", related_party=True, foreign_tax_paid=M)["결과"]["납부할세액"] == 0


def test_paid_basis_differs_from_original_cost_for_foreign_credit():
    holding = {"market_value": 1000 * M, "acquisition_cost": 200 * M, "sale_price": 800 * M,
               "sale_date": "2019-03-10", "foreign_tax": 50 * M}
    r = server.emigration_exit_tax_after_sale(departure_date="2018-06-30", residence_years_in_10=8,
                                              major_shareholder=True, holdings=[holding])["결과"]
    assert r["출국분 납부 시 재취득가액"][0]["실제 양도가액과 재취득가액 차액"] == -200 * M
    assert (r["낮은_세율"]["조정공제"], r["낮은_세율"]["공제 뒤 세액(미신고 가산 포함)"]) == (40 * M, 69_500_000)
    assert r["낮은_세율"]["종목별"][0]["외국납부세액공제"] == 50 * M


def test_received_domestic_editions_and_cross_references():
    editions = json.loads((RECORDS / "gift_editions.json").read_text())
    for edition in editions:
        mst = edition["법령일련번호"]
        stamp = edition["시행일자"]
        on = date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:]))
        row = select_rate("intl_transfer.old_gift_edition", on)
        assert row.start == on and mst in row.value
        assert "제55조에 따른 과세표준에 제26조에 규정된 세율" in body(mst + "_56")
        assert "30억원을 초과하는 금액의 100분의 50" in body(mst + "_26")
        assert "과세표준이 50만원 미만" in body(mst + "_55")
        assert "③" in body("149363_21") and "제53조, 제56조부터 제58조까지" in body("165307_21")
        assert "100분의 30" in body(mst + "_57") and "100분의 40" not in body(mst + "_57")
        assert "제1항 각 호의 금액을 공제한 금액의 100분의 10" in body(mst + "_69")
    for num in (26, 47, 53, 55, 56, 57, 58, 68, 69):
        assert body(f"149360_{num}") == body(f"162087_{num}")
    assert "증여받는 분부터 적용" in body("149360_12168")
    assert "제80조제2항" in body("162087_12844")


@pytest.mark.parametrize("day,mst", [("2014-01-01", "149360"), ("2014-11-18", "149360"),
                                     ("2014-11-19", "162087"), ("2015-12-31", "162087")])
@pytest.mark.parametrize("relation,deduction", [("기타", 0), ("기타친족", 5*M), ("직계비속", 30*M),
                                                 ("직계존속", 50*M), ("배우자", 100*M)])
def test_domestic_gift_uses_edition_on_day(day, mst, relation, deduction):
    response = gift(day, relation=relation)
    a, b = (response["결과"][key] for key in ("증여재산공제_적용", "증여재산공제_미적용"))
    assert mst in str(response["근거"])
    assert (a["증여재산공제"], a["산출세액"]) == (deduction, (100*M - deduction) // 10)
    assert a["신고세액공제"] == a["산출세액"] // 10
    assert b["납부할세액"] == 9*M


def test_legacy_surcharge_floor_and_aggregation():
    r = server.foreign_gift_tax(gift_date="2015-12-31", gift_value=2_100*M, relation="직계존속",
                                recipient_minor=True, generation_skip=True, filed=False)
    a = r["결과"]["증여재산공제_적용"]
    assert (a["증여재산공제"], a["산출세액"], a["할증세액"], a["신고세액공제"]) == (20*M, 672*M, 201_600_000, 0)
    for value, tax in [(499_999, 0), (500_000, 50_000)]:
        r = server.foreign_gift_tax(gift_date="2014-01-01", gift_value=value)
        assert r["결과"]["증여재산공제_미적용"]["산출세액"] == tax
    # 제47조② 합산 요건은 이번 증여와 종전 증여를 합친 금액 — 2015 판과 2016 이후 판이 같게 판정한다.
    for day in ("2015-12-31", "2016-01-01"):
        below = server.foreign_gift_tax(gift_date=day, gift_value=5*M, prior_gifts_same_donor=5*M - 1)
        assert below["결과"]["증여재산공제_미적용"]["과세표준"] == 5*M
        reach = server.foreign_gift_tax(gift_date=day, gift_value=5*M, prior_gifts_same_donor=5*M)
        assert reach["결과"]["증여재산공제_미적용"]["과세표준"] == 10*M
    at = gift("2015-12-31", prior_gifts_same_donor=10*M, prior_gift_tax_paid=M, assumed_debt=10*M)
    a = at["결과"]["증여재산공제_미적용"]
    assert (a["과세표준"], a["기납부세액공제"], a["납부할세액"]) == (100*M, M, 8_100_000)


@pytest.mark.parametrize("mst", ["143602", "151403", "163136", "168103", "171442"])
def test_gift_appraisal_decree_2014_2015_same_limits(mst):
    # 2014~2015 시행 상증령 다섯 판: 제46조의2가 제20조의3을 증여에 준용, 한도 500만원·1천만원은 2016 이후와 같다.
    text = (RECORDS / f"{mst}_20-3_46-2.txt").read_text(encoding="utf-8")
    assert '"대통령령으로 정하는 증여재산의 감정평가 수수료"란 제20조의3에 따른 수수료' in text
    assert "500만원을 초과하는 경우에는 이를 500만원으로" in text and "각각 1천만원을 한도로" in text
    assert ("3. 제52조제2항제2호에 따른 유형재산 평가에 대한 감정수수료" in text) is (mst != "143602")


@pytest.mark.parametrize("day,item3_note", [("2014-02-20", True), ("2014-02-21", False), ("2015-12-31", False)])
def test_gift_appraisal_fee_uses_contemporaneous_limit(day, item3_note):
    r = gift(day, appraisal_fee=7*M)
    a = r["결과"]["증여재산공제_미적용"]
    assert (a["감정평가수수료"], a["과세표준"]) == (5*M, 95*M)
    assert a["납부할세액"] is not None and "수수료 차감 전 과세표준" not in a
    assert any("유형재산 감정수수료(3호)" in s for s in r["한계"]) is item3_note
    assert any("제20조의3②" in s for s in r["한계"])
    assert start("old_gift_fee_item3") == date(2014, 2, 21)


def test_credit_decree_before_and_after_promulgation():
    assert body("151405_38-39_titles").splitlines()[1].startswith("제39조(")
    assert "[본조신설 2015.2.3]" in body("168111_38-2")
    transition = body("168111_26078")
    assert "개시하는 과세연도" in transition and "제38조의2" not in transition
    for day in ("2015-01-01", "2015-02-02"):
        for base in (None, 50*M):
            r = gift(day, related_party=True, foreign_tax_paid=8*M, foreign_tax_base=base)
            a = r["결과"]["증여재산공제_미적용"]
            assert a["산출세액"] == 10*M and a["외국납부세액공제"] is None
            assert a["신고세액공제"] is None and a["납부할세액"] is None
            assert "151405" in str(r["근거"]) and "제26078호" in str(r["근거"])
        assert gift(day)["결과"]["증여재산공제_미적용"]["납부할세액"] == 9*M
    for base, credit in [(50*M, 5*M), (200*M, 8*M)]:
        r = gift("2015-02-03", foreign_tax_paid=8*M, foreign_tax_base=base)
        a = r["결과"]["증여재산공제_미적용"]
        assert a["외국납부세액공제"] == credit and a["납부할세액"] == (10*M - credit) * 9 // 10
        assert "168111" in str(r["근거"])


def test_legacy_sale_law_and_procedure_editions():
    for article in ("118-11", "118-12", "118-13", "118-14", "118-15"):
        assert body("199742_" + article) == body("202803_" + article)
    assert "실제 양도한 날부터 3개월 이내" in body("204914_178-10")
    assert "국세정보통신망" in body("204914_178-10")
    assert "양도소득과세표준신고서 및 납부계산서" in body("204914_178-11")
    assert "납부유예 신청일 현재" in body("204914_178-12")
    assert "제178조의8부터 제178조의12까지)의 개정규정은 2018년 1월 1일부터" in body("204914_27829")
    for day, end, mst in [("2018-06-30", "2018-10-01", "199742"), ("2018-09-20", "2018-12-20", "199742"),
                          ("2018-09-21", "2018-12-21", "202803"), ("2018-12-31", "2019-04-01", "202803")]:
        r = sale(day)
        application = r["종전 양도분"][0]
        assert application["세액공제 신청기한"] == end and mst in application["근거"]
        assert application["경정청구 기한"] is None and r["경정청구"] == []
        assert r["낮은_세율"]["공제 뒤 세액(미신고 가산 포함)"] == 9_500_000


@pytest.mark.parametrize("price,ft,wh,adjustment,credit", [
    (150*M, 2*M, 0, 10*M, 2*M), (150*M, 15*M, 0, 10*M, 9_500_000),
    (150*M, 15*M, M, 10*M, M), (300*M, 10*M, 0, 0, 5*M), (200*M, 10*M, 0, 0, 10*M)])
def test_legacy_sale_credit_order_and_basis(price, ft, wh, adjustment, credit):
    holding = dict(HOLDING, sale_price=price, sale_date="2018-12-31", foreign_tax=ft, nonresident_withholding=wh)
    result = server.emigration_exit_tax_after_sale(departure_date="2018-06-30", residence_years_in_10=8,
                                                   major_shareholder=True, holdings=[holding])["결과"]
    amounts = result["낮은_세율"]
    assert amounts["조정공제"] == adjustment and amounts["외국납부세액공제·비거주자 세액공제"] == credit
    assert amounts["공제 뒤 세액(미신고 가산 포함)"] == 19_500_000 - adjustment - credit


def test_mixed_sale_and_deferred_application():
    r = sale("2018-12-31", "2019-01-01")
    assert r["낮은_세율"]["조정공제"] == 10*M
    assert r["전체 양도분"]["조정공제"] == 20*M
    assert r["전체 양도분"]["공제 뒤 세액(미신고 가산 포함)"] == 19_500_000
    r = sale("2018-11-05", deferred=True, deferral_applied_on="2018-08-31", paid_on="2018-11-30")
    assert r["종전 양도분"][0]["세액공제 신청기한"] == "2019-02-07"
    assert "2019-02-28" in r["납부유예"]["실제 양도 때 납부기한"]
    assert r["납부유예"]["이자상당액(공제 뒤 세액 기준, 낮은 세율)"]["유예세액"] == 9_500_000


def test_old_foreign_credit_zero_denominator_leaves_only_dependent_amounts_open():
    other = dict(HOLDING, name="보유 중")
    sold = dict(HOLDING, sale_date="2018-12-31", sale_price=100*M, foreign_tax=M)
    def run(holding, other_holdings):
        return server.emigration_exit_tax_after_sale(departure_date="2018-06-30", residence_years_in_10=8,
                                                     major_shareholder=True, holdings=[holding, *other_holdings],
                                                     deferred=True, deferral_applied_on="2018-09-01",
                                                     paid_on="2019-01-31")["결과"]

    r = run(sold, [other])
    assert r["낮은_세율"]["조정공제"] == 20*M
    assert r["종전 양도분"][0]["외국납부세액공제"] is None
    assert r["낮은_세율"]["공제 뒤 세액(미신고 가산 포함)"] is None
    assert r["납부유예"]["이자상당액(공제 뒤 세액 기준, 낮은 세율)"] is None
    assert run(sold, [])["낮은_세율"]["공제 뒤 세액(미신고 가산 포함)"] == 0
    r = run(dict(sold, sale_price=90*M), [other])
    assert r["종전 양도분"][0]["외국납부세액공제"] == M
    assert r["낮은_세율"]["공제 뒤 세액(미신고 가산 포함)"] == 16_500_000


@pytest.mark.parametrize("name,phrase", [("nts_법규재산2013-187", "제47조 제2항 이 적용되는 것"),
                                         ("nts_사전-2014-법령해석재산-20870", "제47조 제2항은 적용되지 않는 것"),
                                         ("nts_재삼46014-820", "비거주자인 때에는 배우자 증여재산공제를 받을 수 없")])
def test_aggregation_interpretation_records(name, phrase):
    text = (RECORDS / (name + ".txt")).read_text(encoding="utf-8")
    assert phrase in text and "[사실관계]" not in text  # 첨부 사실관계(개인 정보)는 싣지 않음


@pytest.mark.parametrize("day", ["2015-06-10", "2022-06-10"])
@pytest.mark.parametrize("kw,word", [({}, "국내 재산 증여 뒤 국외 재산을 증여하면 합산"),
                                     (dict(exempt=True, foreign_tax_assessed=True), "합산하지 않음"),
                                     (dict(exempt=True), "(외국 증여세 부과가 면제 사유인 경우)")])
def test_aggregation_note_follows_exemption(day, kw, word):
    r = server.foreign_gift_tax(gift_date=day, gift_value=100*M, **kw)
    note = r["판단"]["다른 증여와 합산"]
    assert word in note["결론"]
    assert ("제35조 판에 대한 해석은 받지 않음" in note["결론"]) is (day >= "2021-01-01")


def test_domestic_tax_exemption_has_no_foreign_reading():
    r = server.foreign_gift_tax(gift_date="2014-06-10", gift_value=100*M, domestic_gift_tax=True)
    assert r["결과"]["납세의무"] == "면제"
    assert r["판단"]["다른 증여와 합산"]["결론"] == "상증법에 따른 증여세 부과로 면제된 경우의 합산은 받은 해석 없음"


def test_no_note_when_not_special_case_or_error():
    from korean_tax_calc_mcp.engine import calc_foreign_gift as FG
    assert "error" in FG.foreign_gift_tax("2013-12-31", 100*M)
    r = FG.foreign_gift_tax("2015-06-10", 100*M, "기타", False, False, False, 20*M)
    assert any("앞선 국외 증여를 넣을지는 받은 해석 없음" in s for s in r["한계"])


def test_prior_gift_guidance_only_with_prior_gifts():
    with_prior = server.foreign_gift_tax(gift_date="2015-06-10", gift_value=100*M, prior_gifts_same_donor=20*M)
    without = server.foreign_gift_tax(gift_date="2015-06-10", gift_value=100*M)
    assert any("국내 재산 증여를 넣음" in s for s in with_prior["한계"])
    assert not any("국내 재산 증여를 넣음" in s for s in without["한계"])
