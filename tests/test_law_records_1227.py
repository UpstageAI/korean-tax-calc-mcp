"""받은 시행본 목록·조문·동률 응답으로 계산 근거를 오프라인에서 대조한다."""
import hashlib
import json
import re
from datetime import date, timedelta
from functools import cache
from itertools import groupby
from pathlib import Path
from urllib.parse import parse_qsl

import pytest

from korean_tax_calc_mcp import tools_cit
from korean_tax_calc_mcp.audit.agents import law
from korean_tax_calc_mcp.engine import calc_business_recapture, metro_dormant
from korean_tax_calc_mcp.engine.rate_table import rate_rows, select_rate
from korean_tax_calc_mcp.lawcore import edition, source

ROOT = Path(__file__).parent / "fixtures" / "law_records"
INHERITANCE = "inheritance_15"
CORPORATE = "corporate_106"
LOCAL = "local_13"
DECREE = "local_decree_27"
ARTICLES = {
    INHERITANCE: ("상속세 및 증여세법 시행령", "제15조"),
    CORPORATE: ("법인세법 시행령", "제106조"),
    LOCAL: ("지방세법", "제13조"),
    DECREE: ("지방세법 시행령", "제27조"),
}
REPEAT = "adj_recapture.repeat_disposal"


def read_json(path):
    return json.loads(path.read_bytes())


def as_date(day):
    return date(int(day[:4]), int(day[4:6]), int(day[6:]))


@cache
def rows(book):
    return read_json(ROOT / book / "editions.json")["LawSearch"]["law"]


def days(book):
    return [row["시행일자"] for row in rows(book)]


def text_dates(book):
    return sorted(path.stem for path in (ROOT / book).glob("*.txt"))


@cache
def recorded_file(book, day):
    text = (ROOT / book / f"{day}.txt").read_bytes().decode("utf-8")
    header, body = text.split("\n\n", 1)
    return header, body.removesuffix("\n")


@cache
def bodies(book):
    # 본문 파일의 시행일과 법령 전체의 시행일은 다를 수 있다.
    starts = set(text_dates(book))
    result = {}
    body = None
    for day in days(book):
        if day in starts:
            _, body = recorded_file(book, day)
        assert body, f"{book} {day}에 대응하는 조문 파일 없음"
        result[day] = body
    return result


def paragraph(body, mark):
    # 줄바꿈 없이 이어진 판도 있어 항 기호 사이에서 찾는다.
    return re.split("[①-⑳㉑-㉟]", body.partition(mark)[2], maxsplit=1)[0]


@pytest.mark.parametrize("book", ARTICLES)
def test_recorded_text_and_edition_identity(book):
    search = read_json(ROOT / book / "editions.json")["LawSearch"]
    index = read_json(ROOT / book / "fingerprints.json")
    assert days(book) == sorted(index) and len(index) == int(search["totalCnt"]) > 0
    starts = [next(group)[0] for _, group in groupby(sorted(index.items()), key=lambda item: item[1])]
    assert text_dates(book) == starts
    name, article = ARTICLES[book]
    for row in rows(book):
        day = row["시행일자"]
        assert row["법령명한글"] == name
        if day in starts:
            header, _ = recorded_file(book, day)
            assert header.startswith(f"{name} {article} — 시행일 {day} 판(MST {row['법령일련번호']}, "
                                     f"공포 {row['공포일자']} 제{row['공포번호']}호)")
        assert hashlib.sha256(bodies(book)[day].encode()).hexdigest()[:12] == index[day], day


def repeat_clauses(body):
    """본문에 있는 재차 처분 근거·추징률 조항·적용 규정 연도를 찾는다."""
    disposal = "가업용자산의 처분비율은"
    table = "제2호의 기간별추징율 표"
    tenth, fifteenth = paragraph(body, "⑩"), paragraph(body, "⑮")
    if disposal in paragraph(body, "⑧"):
        assert table in paragraph(body, "⑪")
        return "제15조제8항", "제15조제11항", None, False
    assert disposal in tenth
    if "종전에 처분한 자산의 가액을 제외하고 계산한다" in tenth:
        assert "100분의 100을 말한다" in fifteenth
        return "제15조제10항 후단", "제15조제15항", 2023, True
    if "종전에 처분한 자산의 가액은 제외하고 산정한다" in fifteenth:
        assert table in fifteenth and "다만," in fifteenth
        return "제15조제15항 단서", "제15조제15항제2호", 2020, True
    thirteenth = paragraph(body, "⑬")
    assert table in thirteenth and "종전에 처분한 자산" not in body
    if "자산처분비율에 기간별추징율을 곱한 율" in thirteenth:
        return "제15조제10항", "제15조제13항 단서", 2019, False
    return "제15조제10항", "제15조제13항", 2019, False


def test_recapture_table_starts_when_calculation_clause_changes():
    changes = groupby(days(INHERITANCE), key=lambda day: repeat_clauses(bodies(INHERITANCE)[day]))
    assert [row.start for row in rate_rows(REPEAT)] == [as_date(next(group)) for _, group in changes]


@pytest.mark.parametrize("day", days(INHERITANCE))
def test_repeat_disposal_requires_exclusion_in_applicable_paragraph(day):
    basis, rate, rules, exclude_prior = repeat_clauses(bodies(INHERITANCE)[day])
    on = as_date(day)
    row = select_rate(REPEAT, on)
    assert row.value["rules"] == rules and row.value["exclude_prior"] is exclude_prior
    assert basis in row.source and rate in row.value["rate_clause"]
    if exclude_prior:
        citation = calc_business_recapture._repeat_provision(on, on, None)
        assert basis in citation and rate in citation
    else:
        with pytest.raises(ValueError, match="종전 처분분을 제외한다는 규정이 없습니다"):
            calc_business_recapture._repeat_provision(on, on, None)


@pytest.mark.parametrize("day", text_dates(INHERITANCE))
def test_recapture_percentages_match_article(day):
    body = bodies(INHERITANCE)[day]
    _, _, rules, _ = repeat_clauses(body)
    if rules is None:
        assert select_rate("adj_recapture.rules", as_date(day).year) is None
        return
    rule = select_rate("adj_recapture.rules", rules).value
    clause = paragraph(body, "⑬" if rules == 2019 else "⑮")
    bands = re.findall(r"(\d+)년 미만\s*│\s*100분의 (\d+)", clause)
    assert rule["bands"] == [[int(end), int(percent)] for end, percent in bands]
    if bands:
        assert rule["flat_recapture_percent"] is None
    else:
        assert f"100분의 {rule['flat_recapture_percent']}을 말한다" in clause


def test_disposition_table_matches_effective_dates_and_serials():
    expected = [(as_date(row["시행일자"]), row["법령일련번호"]) for row in rows(CORPORATE)]
    assert list(tools_cit._DISPOSITION_EDITIONS) == expected
    with pytest.raises(ValueError, match="원문 필요"):
        tools_cit._disposition_edition(expected[0][0] - timedelta(days=1))


@pytest.mark.parametrize("row", rows(CORPORATE), ids=days(CORPORATE))
def test_disposition_selected_edition_contains_da_and_ra(row):
    day = row["시행일자"]
    first = paragraph(bodies(CORPORATE)[day], "①").split("\n1. ", 1)[1].split("\n2. ", 1)[0]
    da = next(line for line in first.splitlines() if line.startswith("다. "))
    ra = next(line for line in first.splitlines() if line.startswith("라. "))
    assert da[da.index("다만,"):] == tools_cit._DISPOSITION_DA_PROVISO
    assert ra.removeprefix("라. ") == tools_cit._DISPOSITION_RA
    assert tools_cit._disposition_edition(as_date(day)) == (as_date(day), row["법령일련번호"])


def test_metro_tables_start_on_article_changes():
    assert list(metro_dormant._ACT_STARTS) == [as_date(day) for day in text_dates(LOCAL)]
    assert [row.start for row in metro_dormant._EDITIONS] == [as_date(day) for day in text_dates(DECREE)]


@pytest.mark.parametrize("day", days(LOCAL))
def test_local_act_includes_takeover_in_establishment(day):
    clause = paragraph(bodies(LOCAL)[day], "②").split("\n1. ", 1)[1].split("\n2. ", 1)[0]
    assert '법인을 설립[대통령령으로 정하는 휴면(休眠)법인(이하 "휴면법인"이라 한다)을 인수하는 경우를 포함한다' in clause


@pytest.mark.parametrize("day", days(DECREE))
def test_metro_takeover_uses_share_or_first_shareholder(day):
    body = bodies(DECREE)[day]
    clause = paragraph(body, "②")
    assert "설립ㆍ설치ㆍ전입 이후 5년 이내" in paragraph(body, "③")
    facts = {"event_on": as_date(day), "dormant_basis": "해산", "shareholder_event": "다시 과점주주 성립",
             "direct_office_use": None, "within_recapture_period": None,
             "property_in_metro": True, "exempt_industry_direct_use": False}
    if "과점주주가 된 때 과점주주가 인수한 주식등의 비율" in clause:
        expected = "과점주주가 된 때 과점주주가 인수한 주식등의 비율"
        assert metro_dormant.judgment(facts, as_date(day))["적용"]
    else:
        assert "최초로 그 법인의 과점주주" in clause and "가 된 때 이루어진 것으로 본다" in clause
        expected = "최초로 그 법인의 과점주주가 된 때"
        if "「지방세기본법」 제46조제2호" in clause:
            expected += "(지방세기본법 제46조제2호)"
        with pytest.raises(ValueError, match="최초 성립"):
            metro_dormant.judgment(facts, as_date(day))
    result = metro_dormant.judgment({**facts, "shareholder_event": "최초 과점주주 성립"}, as_date(day))
    assert result["인수 기준"] == expected


def search_page(query, name, search):
    assert query["target"] == "eflaw" and query["query"] == name
    size = int(query["display"])
    offset = (int(query["page"]) - 1) * size
    return {"LawSearch": {**search, "law": search["law"][offset:offset + size]}}


@pytest.mark.parametrize("sample", read_json(ROOT / "as_of.json"),
                         ids=lambda s: f"{s['법령명한글']}-{s['기준일']}")
def test_law_lookup_matches_independent_as_of_sample(sample):
    name, article, on = sample["법령명한글"], sample["조문"], sample["기준일"]
    book = next(book for book, identity in ARTICLES.items() if identity == (name, article))
    mst, day = sample["법령일련번호"], sample["시행일자"]
    search = read_json(ROOT / book / "editions.json")["LawSearch"]
    body = bodies(book)[day]
    jo = f"{int(article[1:-1]):04d}00"

    def respond(path, raw_query):
        query = dict(parse_qsl(raw_query))
        if path == "lawSearch.do":
            return search_page(query, name, search)
        assert path == "lawService.do"
        assert query == {"target": "eflaw", "MST": mst, "efYd": day, "JO": jo}
        return {"법령": {"조문": {"조문단위": {"조문내용": body}}}}

    with source.use(source=source.RecordedSource(handler=respond)):
        assert law.version(name, as_of=on) == (mst, day)
        actual = law.article(name, article, as_of=on)
    assert actual == body
    assert hashlib.sha256(actual.encode()).hexdigest() == sample["SHA256"]


TIES = read_json(ROOT / "ties" / "cases.json")


@pytest.mark.parametrize("reverse", [False, True], ids=["received", "reversed"])
@pytest.mark.parametrize("key", TIES)
def test_law_version_resolves_recorded_ties_in_either_order(key, reverse):
    name, day = key.split("|")
    case = TIES[key]
    expected = case["선택 MST"]
    search = case["LawSearch"]
    assert max(search["law"], key=edition.edition_order)["법령일련번호"] == expected
    ordered = list(reversed(search["law"])) if reverse else search["law"]

    def respond(path, raw_query):
        assert path == "lawSearch.do"
        return search_page(dict(parse_qsl(raw_query)), name, {**search, "law": ordered})

    with source.use(source=source.RecordedSource(handler=respond)):
        assert law.version(name, as_of=day) == (expected, day)


@pytest.mark.parametrize("key", TIES)
def test_tie_candidates_match_service_metadata_addendum_and_amendment(key):
    name, day = key.split("|")
    case = TIES[key]
    candidates = {r["법령일련번호"]: r for r in case["LawSearch"]["law"]}
    assert case["선택 MST"] in case["상세 응답 MST"]
    assert len(set(case["상세 응답 MST"])) >= 2
    for mst in case["상세 응답 MST"]:
        doc = read_json(ROOT / "ties" / f"{mst}.json")["법령"]
        basic = doc["기본정보"]
        row = candidates[mst]
        assert basic["법령명_한글"] == row["법령명한글"] == name
        assert basic["시행일자"] == row["시행일자"] == day
        assert basic["제개정구분"] == row["제개정구분명"]
        addendum, = doc["부칙"]["부칙단위"]
        assert basic["공포일자"] == row["공포일자"] == addendum["부칙공포일자"]
        number = row["공포번호"]
        assert basic["공포번호"] == number == addendum["부칙공포번호"]
        assert doc["법령키"] == basic["법령ID"] + basic["공포일자"] + number
        title = f"제{int(number)}호"
        assert title in addendum["부칙내용"][0][0]
        assert title in doc["개정문"]["개정문내용"][0][0]
