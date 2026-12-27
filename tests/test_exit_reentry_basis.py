"""소득세법 제118조의17제5항(법률 제22151호 신설) — 국외전출세를 낸 뒤 5년 후 재입국한 거주자의 양도 취득가액.

원문: tests/fixtures/law_records/offshore/292829_118-17.txt(조문), 292829_22151_부칙.txt(부칙 제1조 시행일·제15조 적용례).
"""
from datetime import date
from pathlib import Path

import pytest

from korean_tax_calc_mcp import server
from korean_tax_calc_mcp.engine.rate_table import rate_rows

M = 1_000_000
FIX = Path(__file__).parent / "fixtures" / "law_records" / "offshore"
BASE = dict(transfer_date="2027-06-30", market="비상장", major_shareholder=True, sme=True,
            transfer_price=900 * M, acquisition_price=100 * M)
EXIT = dict(exit_departure_date="2021-03-01", exit_reentry_date="2027-02-01", exit_transfer_price=600 * M, exit_tax_paid=True)


def call(**more):
    return server.stock_capital_gains_tax(**{**BASE, **EXIT, **more})


def test_table_follows_addendum_15_reentry_date():
    text = (FIX / "292829_22151_부칙.txt").read_text("utf-8")
    assert "이 법은 2027년 1월 1일부터 시행한다" in text
    assert "제118조의17제5항의 개정규정은 이 법 시행 이후 국외전출자가 국내에 다시 입국한 경우부터 적용한다" in text
    rule = rate_rows("intl_transfer.exit_return_basis")[0]
    assert rule.start == date(2027, 1, 1) and "부칙 제15조" in rule.source
    article = (FIX / "292829_118-17.txt").read_text("utf-8")
    assert "출국일부터 5년 후에 국내에 다시 입국한 거주자" in article and "같거나 높은 경우" in article


def test_applies_exit_price_as_acquisition_price():
    r = call()
    assert r["결과"]["양도차익"] == 300 * M
    adj = r["결과"]["취득가액 조정"]
    assert adj["적용 취득가액"] == 600 * M and "제118조의17제5항" in adj["근거"]
    assert any("보유기간" in s and "거주자" in s for s in r["한계"])


def test_untaxed_sale_marks_adjustment_unused():
    r = call(market="코스피", major_shareholder=False, sme=None)
    assert r["결과"]["과세대상"] is False
    assert "쓰이지 않음" in r["결과"]["취득가액 조정"]["판단"] and not any("보유기간" in s for s in r.get("한계", []))


def test_without_exit_inputs_unchanged():
    assert server.stock_capital_gains_tax(**BASE)["결과"]["양도차익"] == 800 * M
    assert "취득가액 조정" not in server.stock_capital_gains_tax(**BASE)["결과"]


@pytest.mark.parametrize("day,applies", [("2026-12-31", False), ("2027-01-01", True)])
def test_reentry_before_2027_keeps_actual_cost(day, applies):
    r = call(exit_reentry_date=day, transfer_date="2027-06-30")
    assert r["결과"]["양도차익"] == (300 * M if applies else 800 * M)


@pytest.mark.parametrize("back,applies", [("2027-02-01", False), ("2027-02-02", True)])
def test_fifth_anniversary_is_still_within(back, applies):
    r = call(exit_departure_date="2022-02-01", exit_reentry_date=back)
    assert r["결과"]["양도차익"] == (300 * M if applies else 800 * M)


@pytest.mark.parametrize("price,applies", [(900 * M, True), (900 * M + 1, False)])
def test_sale_price_must_reach_exit_price(price, applies):
    r = call(exit_transfer_price=price)
    assert r["결과"]["양도차익"] == ((900 * M - price) if applies else 800 * M)


def test_deferred_tax_is_not_paid():
    r = call(exit_tax_paid=False)
    assert r["결과"]["양도차익"] == 800 * M and "납부" in r["결과"]["취득가액 조정"]["판단"]


@pytest.mark.parametrize("more", [dict(exit_tax_paid=None, exit_reentry_date="", exit_transfer_price=None),
                                  dict(exit_tax_paid=None), dict(exit_reentry_date=""), dict(transfer_date="2027-01-31"),
                                  dict(exit_reentry_date="2021-02-01"), dict(gain=800 * M, transfer_price=None, acquisition_price=None)])
def test_bad_inputs_are_errors(more):
    assert "error" in call(**more)


@pytest.mark.parametrize("departed,back,applies", [("2019-06-10", "2024-06-11", False), ("2021-06-10", "2027-01-04", True)])
def test_refund_note_follows_reentry_date(departed, back, applies):
    from tests.test_offshore_editions import refund
    note = refund(back, departed=departed)["실제 양도 시 취득가액 안내"]
    assert ("stock_capital_gains_tax" in note) is applies
    assert ("제97조제1항" in note) is not applies
