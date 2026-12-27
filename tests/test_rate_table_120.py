"""1.2.0 소득처분·휴면법인 시행본과 간이과세 반기 경계를 대조한다."""
import json
from datetime import date, timedelta
from importlib.resources import files

import pytest

from korean_tax_calc_mcp import tools_cit
from korean_tax_calc_mcp.engine import metro_dormant
from korean_tax_calc_mcp.engine.rate_table import rate_bounds, rate_rows, select_rate


# 0b79ee4의 tools_cit._DISPOSITION_EDITIONS와 metro_dormant 상수에서 옮긴 대조값.
# CI의 얕은 체크아웃에서도 과거 커밋을 읽지 않고 행마다 비교한다.
_DISPOSITION = (
    ("2014-01-01", "132504"),
    ("2014-02-21", "151425"),
    ("2014-03-24", "152393"),
    ("2014-07-22", "151425"),
    ("2014-10-01", "159762"),
    ("2014-11-19", "163132"),
    ("2014-12-31", "165890"),
    ("2015-02-03", "168083"),
    ("2015-06-04", "171436"),
    ("2015-07-01", "172604"),
    ("2015-07-21", "173078"),
    ("2015-10-25", "175719"),
    ("2015-12-29", "177861"),
    ("2016-01-01", "168083"),
    ("2016-01-25", "180007"),
    ("2016-02-12", "181075"),
    ("2016-03-11", "181710"),
    ("2016-04-01", "181075"),
    ("2016-04-29", "182833"),
    ("2016-06-23", "184006"),
    ("2016-07-25", "184535"),
    ("2016-08-12", "185478"),
    ("2016-09-01", "185919"),
    ("2016-09-30", "183434"),
    ("2016-11-29", "187746"),
    ("2017-01-01", "181075"),
    ("2017-02-03", "191521"),
    ("2017-02-04", "191521"),
    ("2017-03-30", "193047"),
    ("2017-05-30", "193967"),
    ("2017-07-26", "195494"),
    ("2018-02-13", "202174"),
    ("2018-04-01", "202174"),
    ("2018-07-17", "204066"),
    ("2018-07-31", "204153"),
    ("2018-11-01", "205126"),
    ("2019-01-01", "205126"),
    ("2019-02-12", "207806"),
    ("2019-07-01", "209115"),
    ("2019-09-16", "209009"),
    ("2020-01-01", "207806"),
    ("2020-02-11", "214263"),
    ("2020-04-01", "216465"),
    ("2020-07-30", "220207"),
    ("2020-08-05", "220411"),
    ("2020-08-07", "220751"),
    ("2020-08-12", "220797"),
    ("2020-08-19", "221015"),
    ("2020-08-28", "221175"),
    ("2020-10-07", "222271"),
    ("2020-12-10", "223717"),
    ("2021-01-01", "214263"),
    ("2021-01-05", "227497"),
    ("2021-02-17", "229325"),
    ("2021-05-04", "231967"),
    ("2021-07-01", "231967"),
    ("2021-07-13", "233865"),
    ("2021-09-10", "234893"),
    ("2021-12-30", "238549"),
    ("2022-01-01", "229325"),
    ("2022-02-15", "240247"),
    ("2022-02-18", "240663"),
    ("2022-04-14", "240247"),
    ("2022-08-02", "244071"),
    ("2022-08-23", "244397"),
    ("2022-10-27", "245089"),
    ("2023-01-01", "247531"),
    ("2023-01-12", "247641"),
    ("2023-02-28", "248223"),
    ("2023-03-01", "248223"),
    ("2023-07-01", "248223"),
    ("2023-07-10", "252417"),
    ("2023-09-26", "254951"),
    ("2023-09-29", "255043"),
    ("2023-12-14", "256415"),
    ("2023-12-21", "257099"),
    ("2024-01-01", "248223"),
    ("2024-02-29", "260949"),
    ("2024-05-17", "262405"),
    ("2024-07-01", "260949"),
    ("2024-07-10", "263649"),
    ("2024-07-31", "264239"),
    ("2024-11-12", "266373"),
    ("2025-01-01", "267755"),
    ("2025-02-28", "269543"),
    ("2025-06-04", "269543"),
    ("2025-10-01", "277607"),
    ("2025-11-28", "279963"),
    ("2026-01-01", "269543"),
    ("2026-01-02", "280853"),
    ("2026-02-27", "283635"),
    ("2026-10-01", "290843"),
    ("2026-12-03", "292121"),
)
_SHARE = "과점주주가 된 때 과점주주가 인수한 주식등의 비율"
_FIRST = "최초로 그 법인의 과점주주가 된 때"
_FIRST_DEFINED = _FIRST + "(지방세기본법 제46조제2호)"
_DECREE = (
    ("2014-01-01", _SHARE, "MST 149322"),
    ("2014-11-19", _SHARE, "MST 163340"),
    ("2017-01-01", _SHARE, "MST 190334"),
    ("2017-07-26", _SHARE, "MST 195649"),
    ("2018-01-01", _FIRST, "MST 200464 (2017.12.29. 공포)"),
    ("2020-01-01", _FIRST, "MST 213095"),
    ("2023-03-14", _FIRST_DEFINED, "MST 248737"),
)
_ACT = (
    "2014-01-01", "2014-11-19", "2016-01-01", "2017-01-01", "2017-07-26",
    "2019-01-01", "2020-01-01", "2020-08-12", "2023-03-14", "2026-01-01", "2026-07-01",
)
_DAY = timedelta(days=1)


@pytest.mark.parametrize("name", ["intl_disposition.editions", "local_dormant.decree", "local_dormant.act"])
def test_date_series_shape_and_boundaries(name):
    group, item = name.split(".")
    path = files("korean_tax_calc_mcp") / "data" / "rates" / (group + ".json")
    spec = json.loads(path.read_text(encoding="utf-8"))[item]
    assert spec["kind"] == "date" and spec["basis"].strip()
    rows = rate_rows(name)
    assert rows and len(rows) == len(spec["rows"])
    previous = None
    for row, raw in zip(rows, spec["rows"]):
        assert type(row.start) is date and row.start.isoformat() == raw["start"]
        assert row.source == raw["source"] and row.source.strip()
        assert row.value == raw["value"] and type(row.value) is type(raw["value"])
        # 기준판은 적용 시작일부터 그날 시행본을 근거에 표시한다.
        cited_day = row.value if name == "local_dormant.act" else row.value["effective"]
        assert cited_day == row.start.isoformat()
        assert previous is None or previous.start < row.start
        assert select_rate(name, row.start - _DAY) == previous
        assert select_rate(name, row.start) == row
        previous = row
    assert rate_bounds(name) == (rows[0].start, None)
    assert select_rate(name, date.max) == rows[-1]


@pytest.mark.parametrize("index,edition", list(enumerate(_DISPOSITION)))
def test_disposition_edition_matches_original(index, edition):
    start, mst = edition
    day = date.fromisoformat(start)
    editions = tools_cit._DISPOSITION_EDITIONS
    assert type(editions) is tuple and type(editions[index]) is tuple
    assert editions[index] == (day, mst)
    assert tools_cit._disposition_edition(day) == (day, mst)
    assert f"MST {mst}" in select_rate("intl_disposition.editions", day).source
    if index:
        prior_day, prior_mst = _DISPOSITION[index - 1]
        assert tools_cit._disposition_edition(day - _DAY) == (date.fromisoformat(prior_day), prior_mst)
    else:
        with pytest.raises(ValueError, match="원문 필요"):
            tools_cit._disposition_edition(day - _DAY)


def test_dormant_decree_keeps_original_wording_and_sources():
    editions = metro_dormant._EDITIONS
    assert type(editions) is tuple
    assert (metro_dormant._SHARE, metro_dormant._FIRST, metro_dormant._FIRST_DEFINED) == (_SHARE, _FIRST, _FIRST_DEFINED)
    previous = None
    for index, (start, rule, citation) in enumerate(_DECREE):
        day = date.fromisoformat(start)
        entry = editions[index]
        assert type(entry) is metro_dormant._Edition
        assert (entry.start, entry.takeover_rule) == (day, rule)
        assert metro_dormant._decree_at(day) == entry
        assert citation in select_rate("local_dormant.decree", day).source
        if previous is not None:
            assert metro_dormant._decree_at(day - _DAY) == previous
        previous = entry


def test_dormant_act_keeps_original_effective_dates():
    starts = metro_dormant._ACT_STARTS
    assert type(starts) is tuple
    expected = tuple(date.fromisoformat(day) for day in _ACT)
    assert starts[:len(expected)] == expected


@pytest.mark.parametrize("year,filing,expected", [
    (2020, {}, "ledger.공급[0].공급일"),
    (2021, {}, "항목마다 기간"),
    (2021, {"e_filing": None}, "ledger.공급[0].공급일"),
    (2021, {"e_filing_source": "신고서"}, "ledger.공급[0].공급일"),
    (2022, {}, "ledger.공급[0].공급일"),
])
def test_simplified_vat_checks_supply_dates_in_the_original_order(call, year, filing, expected):
    entry = {"항목": "현금매출", "금액": 200_000, "공급일": f"{year}-02-30"}
    response = call("simplified_vat_return", {
        "year": year, "business_type": "소매업", "ledger": {"공급": [entry]}, **filing,
    })
    assert expected in response["문제"][0]
