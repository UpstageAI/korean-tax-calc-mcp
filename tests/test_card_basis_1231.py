"""신용카드 소득공제 답의 근거·전제 — 계산에 쓴 항·호·목, 공제율, 총급여, 자녀등 0명 전제, 종합한도 안내.

조문 위치는 조세특례제한법 제126조의2의 귀속연도별 시행본과 부칙(법률 제17759호 제33조, 제19199호 제27조,
제21223호 제47조, 제22152호 제68조)을 읽고 손으로 적었다."""
import pytest

from korean_tax_calc_mcp.engine.income import cards
from tests._helpers import call

M = 1_000_000
LAW = "조세특례제한법 제126조의2"


def card(year, gross, summary, **kw):
    return call("credit_card_deduction", {"year": year, "gross_pay": gross, "summary": summary, **kw})


def places(r):
    rows = r["계산"]["적용_조문"]
    assert all(row["조문"].startswith(LAW) for row in rows)
    return {row["항목"]: row["조문"][len(LAW):] for row in rows}


def test_inquiry_2026_lists_only_used_articles():
    r = card(2026, 62 * M, {"신용카드": 18 * M, "직불현금": 7 * M, "전통시장": 1_200_000, "대중교통": 900_000})
    assert r["결과"]["신용카드등_소득공제금액"] == 3_315_000
    assert places(r) == {
        "최저사용금액(총급여액의 25%)": "제1항",
        "신용카드 공제율 15%": "제2항제5호", "직불현금 공제율 30%": "제2항제4호",
        "전통시장 공제율 40%": "제2항제1호", "대중교통 공제율 40%": "제2항제2호",
        "최저사용금액 차감액": "제2항제6호가목", "기본한도": "제10항 본문", "추가한도": "제11항제1호",
    }
    assert r["계산"]["총급여"] == 62 * M
    assert r["계산"]["구분별_공제율"] == {"신용카드": "15%", "직불현금": "30%", "전통시장": "40%", "대중교통": "40%", "문화체육": "30%"}
    assert r["근거"] == "조세특례제한법 제126조의2, 시행령 제121조의2"


@pytest.mark.parametrize("year,gross,summary,place", [
    (2016, 40 * M, {"신용카드": 10 * M, "직불현금": M}, "제2항제5호가목"),
    (2017, 40 * M, {"신용카드": 10 * M - 1, "직불현금": 9 * M}, "제2항제5호나목"),
    (2026, 40 * M, {"신용카드": 10 * M, "직불현금": M}, "제2항제6호가목"),
    (2026, 40 * M, {"신용카드": 9 * M, "직불현금": M, "전통시장": M}, "제2항제6호나목"),
    (2026, 40 * M, {"신용카드": 8 * M, "직불현금": M, "문화체육": M, "전통시장": M}, "제2항제6호나목"),
    (2026, 40 * M, {"신용카드": 8 * M, "직불현금": M, "전통시장": 2 * M}, "제2항제6호다목1)"),
    (2026, 80 * M, {"신용카드": 8 * M, "직불현금": M, "전통시장": 20 * M}, "제2항제6호다목2)"),
    (2027, 80 * M, {"신용카드": 8 * M, "직불현금": M, "전통시장": 20 * M}, "제2항제6호다목"),
    (2020, 40 * M, {"신용카드": 20 * M}, "제2항제6호 단서 및 별표"),
    (2022, 40 * M, {"신용카드": 8 * M, "직불현금": M, "전통시장": 2 * M}, "제2항제6호"),
    (2023, 40 * M, {"신용카드": 20 * M}, "제2항제6호 단서 및 별표"),
])
def test_reduction_item(year, gross, summary, place):
    assert places(card(year, gross, summary))["최저사용금액 차감액"] == place


@pytest.mark.parametrize("year,gross,base,extra", [
    (2016, 50 * M, "제2항 본문", "제2항 단서"), (2017, 130 * M, "제10항제3호", "제10항 단서"),
    (2019, 50 * M, "제10항제1호", "제10항 단서"), (2021, 90 * M, "제10항제2호", "제10항 단서"),
    (2022, 90 * M, "제11항제2호", "제11항 단서"), (2023, 50 * M, "제10항 본문", "제10항 단서"),
    (2025, 50 * M, "제10항 본문", "제10항제1호"), (2026, 50 * M, "제10항 본문", "제11항제1호"),
    (2027, 130 * M, "제10항 본문", "제11항제1호"),
])
def test_limit_articles_by_year(year, gross, base, extra):
    p = places(card(year, gross, {"신용카드": 100 * M, "전통시장": 10 * M}))
    assert (p["기본한도"], p["추가한도"]) == (base, extra)


@pytest.mark.parametrize("year,item,limit", [
    (2021, "제2항제7호", "제10항 단서"), (2022, "제2항제8호", "제11항 단서"), (2024, "제2항제7호", "제10항제2호"),
])
def test_growth_articles(year, item, limit):
    p = places(card(year, 50 * M, {"신용카드": 100 * M}, prior_year_total=10 * M, prior_year_market=0))
    assert p["소비증가분 공제액"] == item and p["추가한도(소비증가분)"] == limit
    assert "추가한도" not in p


def test_unused_items_are_left_out():
    p = places(card(2026, 50 * M, {"신용카드": 100 * M}))
    assert "추가한도" not in p and [k for k in p if "공제율" in k] == ["신용카드 공제율 15%"]
    assert places(card(2026, 50 * M, {"신용카드": 12_500_000})) == {"최저사용금액(총급여액의 25%)": "제1항"}
    assert "문화체육" not in card(2026, 80 * M, {"신용카드": 30 * M})["계산"]["구분별_공제율"]


@pytest.mark.parametrize("gross,children,place", [
    (50 * M, 1, "제10항제1호"), (50 * M, 2, "제10항제1호"), (80 * M, 1, "제10항제2호"), (80 * M, 0, "제10항 본문"),
])
def test_child_limit_article(gross, children, place):
    assert places(card(2026, gross, {"신용카드": 100 * M}, eligible_children=children))["기본한도"] == place


def test_omitted_children_is_told_only_when_omitted():
    summary = {"신용카드": 30 * M}
    omitted, zero = card(2026, 50 * M, summary), card(2026, 50 * M, summary, eligible_children=0)
    note = [x for x in omitted["주의"] if "0명으로 계산" in x]
    assert len(note) == 1
    assert omitted["결과"] == zero["결과"] and zero["주의"] == []
    assert not any("0명으로" in x for x in card(2026, 50 * M, summary, eligible_children=1)["주의"])
    # 자녀등 가산은 2026년 귀속부터라 그 전에는 전제가 금액에 닿지 않는다
    assert card(2025, 50 * M, summary)["주의"] == []


@pytest.mark.parametrize("year", (2026, 2027))
@pytest.mark.parametrize("gross,limits,item", [
    (50 * M, (3_000_000, 3_500_000, 4_000_000), "제10항제1호"),
    (70 * M, (3_000_000, 3_500_000, 4_000_000), "제10항제1호"),
    (70 * M + 1, (2_500_000, 2_750_000, 3_000_000), "제10항제2호"),
    (130 * M, (2_500_000, 2_750_000, 3_000_000), "제10항제2호"),
])
def test_omitted_children_note_cites_each_limit(year, gross, limits, item):
    """0명 한도는 제10항 본문, 1명·2명 이상 한도는 호. 자녀 수를 넣은 답의 기본한도·조문과 같아야 한다."""
    summary = {"신용카드": 100 * M}
    none, one, two = limits
    r = card(year, gross, summary)
    assert [x for x in r["주의"] if "0명으로 계산" in x] == [
        f"자녀등 수(eligible_children)를 넣지 않아 0명으로 계산했습니다. 기본한도는 0명 {none:,}원({LAW}제10항 본문), "
        f"1명 {one:,}원, 2명 이상 {two:,}원(같은 조 {item})입니다."]
    assert places(r)["기본한도"] == "제10항 본문" and r["결과"]["기본공제액"] == none
    for children, limit in ((1, one), (2, two), (3, two)):
        with_children = card(year, gross, summary, eligible_children=children)
        assert places(with_children)["기본한도"] == item and with_children["결과"]["기본공제액"] == limit


@pytest.mark.parametrize("year", range(2016, 2028))
def test_combined_cap_note_every_year(year):
    limits = card(year, 50 * M, {"신용카드": 30 * M})["한계"]
    assert sum("제132조의2제1항" in x and "2,500만원" in x and "제9호" in x for x in limits) == 1


def test_engine_reads_none_as_omitted():
    a = cards.credit_card_deduction(2026, 50 * M, summary={"신용카드": 30 * M})
    b = cards.credit_card_deduction(2026, 50 * M, summary={"신용카드": 30 * M}, eligible_children=0)
    assert a["결과"] == b["결과"] and len(a["주의"]) == 1 and b["주의"] == []
