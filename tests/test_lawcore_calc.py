"""계산 MCP 시행본·조문·인용을 같은 가짜 HTTP 응답에서 기준판과 대조한다."""
import io
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from functools import lru_cache

import pytest

from korean_tax_calc_mcp import kst
from korean_tax_calc_mcp.audit.agents import law, related
from korean_tax_calc_mcp.audit.agents.law import _get
from korean_tax_calc_mcp.lawcore import edition, source


# 99bab8b의 조회 함수. 패키지 상대 경로인 kst만 위에서 가져온다.
def _list(x):
    return x if isinstance(x, list) else ([x] if x else [])


def jo6(article):
    """'제52조' → '005200', '제28조의2' → '002802'."""
    m = re.fullmatch(r"제?(\d+)조(?:의(\d+))?", (article or "").strip())
    if not m:
        raise ValueError("조문은 '제52조' 형식")
    return f"{int(m.group(1)):04d}{int(m.group(2) or 0):02d}"


@lru_cache(maxsize=128)
def _versions(law):
    d = _get("lawSearch.do", "target=eflaw&display=100&query=" + urllib.parse.quote(law))
    return [v for v in _list(d.get("LawSearch", {}).get("law")) if v.get("법령명한글") == law]


def version(law, as_of=""):
    """기준일(YYYYMMDD, 없으면 오늘)에 시행 중이던 연혁본 → (MST, 시행일자)."""
    day = as_of or kst.today().strftime("%Y%m%d")
    vs = [v for v in _versions(law) if v.get("시행일자", "99999999") <= day]
    if not vs:
        return None, None
    v = max(vs, key=lambda x: x["시행일자"])
    return v["법령일련번호"], v["시행일자"]


def _texts(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if k.endswith("내용") and k != "개정문내용" and isinstance(v, str):
                yield v
            elif isinstance(v, list) and v and all(isinstance(x, str) for x in v):
                yield "\n".join(v)
            elif isinstance(v, list) and v and all(isinstance(x, list) for x in v):
                for row in v:
                    yield "\n".join(x for x in row if isinstance(x, str))
            else:
                yield from _texts(v)
    elif isinstance(o, list):
        for v in o:
            yield from _texts(v)


def article(law, article_no, as_of=""):
    """조문 본문(문자열). as_of(YYYYMMDD)를 주면 그날 시행 중이던 버전.
    기준일 시행본 조문 원문을 반환한다."""
    mst, ef = version(law, as_of)
    if not mst:
        return ""
    d = _get("lawService.do", f"target=eflaw&MST={mst}&efYd={ef}&JO={jo6(article_no)}")
    body = "\n".join(t.strip() for t in _texts(d.get("법령", d)) if t.strip())
    return body or "조문 없음 — 조번호 확인"


NAMES = {"국기": "국세기본법 시행령", "법인": "법인세법 시행령", "상증": "상속세 및 증여세법 시행령"}
# MST, 시행일, 공포일, 특수관계인 조문, 항. 같은 시행일의 두 판에는 서로 다른 항을 둔다.
EDITIONS = {
    NAMES["국기"]: [("10", "20120101", "20111201", "제1조의2", "①")],
    NAMES["법인"]: [
        ("20", "20120101", "20111201", "제87조", "①"),
        ("21", "20190212", "20190201", "제2조", "⑤"),
        ("22", "20190212", "20190211", "제2조", "⑥"),
        ("23", "20240101", "20231201", "제2조", "⑧"),
    ],
    NAMES["상증"]: [
        ("30", "20120101", "20111201", "제12조의2", "①"),
        ("31", "20160205", "20160201", "제2조의2", "①"),
    ],
}
DATES = ("2016-02-04", "2016-02-05", "2019-02-11", "2019-02-12", "2023-12-31", "2024-01-01")


def search_row(name, mst, effective, published):
    return {"법령명한글": name, "법령일련번호": mst, "시행일자": effective, "공포일자": published}


def reply(path, query):
    assert query["target"] == "eflaw" and query["type"] == "JSON"
    if path == "lawSearch.do":
        name = query["query"]
        rows = [search_row(name, *row[:3]) for row in EDITIONS[name]]
        return {"LawSearch": {"totalCnt": str(len(rows)), "law": rows[0] if len(rows) == 1 else rows}}
    assert path == "lawService.do"
    for editions in EDITIONS.values():
        for mst, effective, _, jo, mark in editions:
            if (mst, effective, jo6(jo)) == (query["MST"], query["efYd"], query["JO"]):
                unit = {"조문내용": f"{jo}(특수관계인의 범위)", "항": [{
                    "항내용": f"{mark} 법 제2조제12호에서 정하는 특수관계인은 다음 각 호와 같다.",
                    "호": {"호내용": ["1. 다음 각 목의 사람"], "목": [
                        {"목내용": [["가. 첫째", "나. 둘째"], ["다. 셋째"]]},
                    ]},
                }]}
                return {"법령": {"조문": {"조문단위": unit}}}
    return {"법령": {"조문": {}}}


def install_transport(monkeypatch, respond=reply):
    calls = []

    def urlopen(request, *, context, timeout):
        assert context is law.CTX and timeout == 20
        url = urllib.parse.urlsplit(request.full_url)
        assert url.netloc == "www.law.go.kr"
        path = url.path.rsplit("/", 1)[-1]
        query = dict(urllib.parse.parse_qsl(url.query))
        del query["OC"]
        calls.append((path, query))
        return io.BytesIO(json.dumps(respond(path, query), ensure_ascii=False).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return calls


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv("LAW_OC", "test")
    monkeypatch.setattr(related, "_CITE_CACHE", {})
    install_transport(monkeypatch)
    _versions.cache_clear()
    law._versions.cache_clear()
    yield
    _versions.cache_clear()
    law._versions.cache_clear()


@pytest.mark.parametrize("on, mst, query_jo, has_body", [
    ("20110101", None, "제2조", False),             # 기준일 뒤의 판만 있음
    ("20190211", "20", "제87조", True),
    ("20190212", "22", "제2조", True),              # 같은 날 시행된 두 판 중 늦게 공포한 판
    ("20240101", "23", "제2조", True),
    ("", "22", "제2조", True),                      # 계산 MCP 시계
    ("2019-02-12", "20", "제87조", True),           # 기존 함수는 구분 기호를 정규화하지 않음
    ("20190211", "20", "제2조", False),             # 시행본은 있고 본문은 없음
])
def test_version_and_article(monkeypatch, on, mst, query_jo, has_body):
    monkeypatch.setattr(kst, "today", lambda: date(2019, 2, 12))
    calls = install_transport(monkeypatch)
    name = NAMES["법인"]
    old_version, old_body = version(name, on), article(name, query_jo, on)
    old_calls = calls.copy()
    calls.clear()
    expected_version, expected_body = old_version, old_body
    if mst == "22":
        assert old_version == ("21", "20190212") and "⑤" in old_body
        expected_version = ("22", "20190212")
        expected_body = old_body.replace("⑤", "⑥")
        path, query = old_calls[1]
        assert path == "lawService.do" and query["MST"] == "21"
        old_calls[1] = path, {**query, "MST": "22"}
    assert law.version(name, on) == expected_version
    assert law.article(name, query_jo, on) == expected_body
    assert calls == old_calls
    assert expected_version[0] == mst
    if has_body:
        assert old_body.startswith(f"{query_jo}(특수관계인의 범위)\n")
        assert old_body.endswith("\n1. 다음 각 목의 사람\n가. 첫째\n나. 둘째\n다. 셋째")
    else:
        assert old_body == ("조문 없음 — 조번호 확인" if mst else "")


def test_unadapted_edition_breaks_ties_by_promulgation_and_mst():
    name = NAMES["법인"]
    data = reply("lawSearch.do", {"query": name, "target": "eflaw", "type": "JSON"})
    later = source.RecordedSource(handler=lambda path, query: data)
    with source.use(source=later):
        assert edition.version(name, "20190212") == ("22", "20190212")
    assert version(name, "20190212") == ("21", "20190212")
    assert law.version(name, "20190212") == ("22", "20190212")


@pytest.mark.parametrize("name, day, editions, expected, default_mst", [
    ("소득세법 시행규칙", "20270101",
     [("267943", "20241231", "01098"), ("284987", "20260320", "00022")], "284987", "284987"),
    ("법인세법 시행령", "20201210",
     [("223717", "20201208", "31221"), ("224001", "20201208", "31220")], "223717", "223717"),
    ("소득세법", "19900101",
     [("53001", "19891230", "04165"), ("53002", "19891230", "04163")], "53001", "53001"),
])
def test_recorded_ties(monkeypatch, name, day, editions, expected, default_mst):
    # 기록 목록의 첫 행을 먼저 두고, 같은 행을 역순으로 받은 경우도 확인한다.
    # 정본 3판부터 기본 경로(edition.version)도 edition_order를 써서 계산 쪽 선택과 같다.
    rows = [{**search_row(name, mst, day, published), "공포번호": number}
            for mst, published, number in editions]
    for ordered in (rows, rows[::-1]):
        install_transport(monkeypatch, lambda p, q: {"LawSearch": {"law": ordered}})
        _versions.cache_clear()
        law._versions.cache_clear()
        assert version(name, day) == (ordered[0]["법령일련번호"], day)
        assert edition.version(name, day) == (default_mst, day)
        assert law.version(name, day) == (expected, day)


def test_ties_compare_numbers_then_serials_as_integers(monkeypatch):
    name, day = "예시법", "20260101"
    rows = [{**search_row(name, mst, day, day), "공포번호": number}
            for mst, number in [("100", "9"), ("9", "10"), ("10", "10")]]
    install_transport(monkeypatch, lambda p, q: {"LawSearch": {"law": rows}})
    assert law.version(name, day) == ("10", day)


@pytest.mark.parametrize("field, bad_date", [("시행일자", "20190230"), ("공포일자", "날짜 미상")])
def test_unreadable_edition_dates(monkeypatch, field, bad_date):
    name, day = NAMES["법인"], "20190301"
    good = search_row(name, "22", "20190212", "20190211")
    bad = {**good, "법령일련번호": "99", field: bad_date}
    rows = [bad, good]
    install_transport(monkeypatch, lambda p, q: {"LawSearch": {"law": rows}})
    assert law.version(name, day) == ("22", "20190212")

    rows.remove(good)
    law._versions.cache_clear()
    assert law.version(name, day) == (None, None)
    assert related.cite_at("법인", "2019-03-01") == related._cite_fixed("법인", "2019-03-01")


@pytest.mark.parametrize("broken", [{"법령일련번호": None}, {"법령일련번호": "가나"}, "drop"])
def test_unreadable_edition_serial(monkeypatch, broken):
    # 일련번호가 없거나 숫자가 아닌 행도 건너뛴다(검토 12/27).
    name, day = NAMES["법인"], "20190301"
    good = search_row(name, "22", "20190212", "20190211")
    bad = {**good, "시행일자": "20190220"}
    if broken == "drop":
        del bad["법령일련번호"]
    else:
        bad.update(broken)
    install_transport(monkeypatch, lambda p, q: {"LawSearch": {"law": [bad, good]}})
    assert law.version(name, day) == ("22", "20190212")


def test_search_scope_and_exact_name(monkeypatch):
    name = NAMES["법인"]
    older = search_row(name, "1", "20120101", "20111201")
    spaced = search_row(name.replace(" ", ""), "2", "20190101", "20181201")
    second_page = search_row(name, "3", "20240101", "20231201")
    pages = {"1": [older] + [spaced] * 99, "2": [second_page]}

    def paged(path, query):
        # 매 요청은 별도의 JSON 목록을 반환한다.
        return {"LawSearch": {"totalCnt": "101", "law": list(pages[query.get("page", "1")])}}

    calls = install_transport(monkeypatch, paged)
    with source.use(source=source.RecordedSource(handler=lambda p, q: paged(p, dict(urllib.parse.parse_qsl(q))))):
        assert edition.version(name, "20190101")[0] == "2"
        assert edition.version(name, "20240101")[0] == "3"
    for on in ("20190101", "20240101"):
        assert law.version(name, on) == version(name, on) == ("1", "20120101")
    assert len(calls) == 2 and calls[0] == calls[1]
    assert set(calls[0][1]) == {"target", "type", "display", "query"}


def test_article_preserves_response_order_and_all_string_lists(monkeypatch):
    payload = {"항내용": "① 본문", "조문내용": "제2조(제목) <개정 2019.2.1.>",
               "개정문내용": "제외", "참고": ["첫째", "둘째"], "호내용": '<img src="formula.png">'}
    install_transport(monkeypatch, lambda p, q: reply(p, q) if p == "lawSearch.do" else {"법령": payload})
    args = NAMES["법인"], "제2조", "20190212"
    assert law.article(*args) == article(*args) == (
        '① 본문\n제2조(제목) <개정 2019.2.1.>\n첫째\n둘째\n<img src="formula.png">'
    )


def legacy_citation(monkeypatch, key, on):
    with monkeypatch.context() as legacy:
        legacy.setattr(law, "article", article)
        legacy.setattr(related, "_CITE_CACHE", {})
        return related.cite_at(key, on)


@pytest.mark.parametrize("key", NAMES)
@pytest.mark.parametrize("on", DATES)
def test_cite_at_boundaries(monkeypatch, key, on):
    old = legacy_citation(monkeypatch, key, on)
    name, jo, quote = related.cite_at(key, on)
    if key == "법인" and on in ("2019-02-12", "2023-12-31"):
        assert old[1] == related._cite_fixed(key, on)[1] == "제2조⑤"
        assert (name, jo, quote) == (old[0], "제2조⑥", old[2].replace("⑤", "⑥"))
    else:
        assert (name, jo, quote) == old
        assert jo == related._cite_fixed(key, on)[1]
    assert name == NAMES[key]
    assert f"(기준일 {on} 시행본) — " in quote


@pytest.mark.parametrize("key", NAMES)
@pytest.mark.parametrize("failure", ["no_key", "http_search", "http_article", "bad_search", "bad_article"])
def test_cite_at_fixed_on_failure(monkeypatch, key, failure):
    def respond(path, query):
        if failure == ("http_search" if path == "lawSearch.do" else "http_article"):
            raise urllib.error.HTTPError("https://example.invalid", 503, "조회 실패", {}, None)
        if failure == "bad_search":
            return {"LawSearch": []}
        if failure == "bad_article" and path == "lawService.do":
            return []
        return reply(path, query)

    calls = install_transport(monkeypatch, respond)
    if failure == "no_key":
        monkeypatch.delenv("LAW_OC")
    on = "2019-02-12"
    assert legacy_citation(monkeypatch, key, on) == related.cite_at(key, on) == related._cite_fixed(key, on)
    assert bool(calls) == (failure != "no_key")


def test_only_edition_list_is_cached(monkeypatch):
    calls = install_transport(monkeypatch)
    args = NAMES["법인"], "제2조", "20190212"
    assert law.article(*args) == law.article(*args)
    assert [p for p, _ in calls] == ["lawSearch.do", "lawService.do", "lawService.do"]
    monkeypatch.delenv("LAW_OC")
    with pytest.raises(law.NoKey):
        law.article(*args)
