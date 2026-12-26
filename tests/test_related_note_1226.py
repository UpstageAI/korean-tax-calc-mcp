"""특수관계 주석 원문 싣기 — 도구가 금액을 못 읽은 후보에 주석 원문을 실어 읽는 쪽(모델)에 넘기고, 선별은 매출원가가 없어 막힌 곳과 '항목 없음'을 따로 표시한다. 가상 회사."""
from korean_tax_calc_mcp.engine import calc_tp_screen as T
from korean_tax_calc_mcp.engine.kr_comparables import candidates as C, statements as ST
from tests.test_related_party_tables import _doc, _tr
from tests.test_tp_screen_three_bins_1225 import GOOD, _dist, run


def _note_doc():
    rows = [_tr("특수관계자", "임대료 수입", "이자수익", th=True), _tr("가상물류", "60,000", "35,043")]
    return _doc(12, "특수관계자와의 거래", [("(단위: 천원)", rows)])


def test_related_note_text_keeps_rows_and_numbers():
    n = ST.related_note(_note_doc(), False)
    assert "특수관계자 | 임대료 수입 | 이자수익" in n["text"] and "가상물류 | 60,000 | 35,043" in n["text"] and "(단위: 천원)" in n["text"]
    assert n["truncated"] is False and n["chars"] == len(n["text"]) and "<" not in n["text"]
    assert ST.related_note("<P>1. 일반사항</P>", False) is None


def test_related_note_is_cut_at_limit_with_flag():
    rows = [_tr("특수관계자", "임대료 수입", th=True)] + [_tr(f"가상회사{i}", f"{i},000") for i in range(400)]
    n = ST.related_note(_doc(12, "특수관계자와의 거래", [("(단위: 천원)", rows)]), False, limit=500)
    assert n["truncated"] is True and len(n["text"]) <= 500 and n["chars"] > 500 and not n["text"].endswith("|")
    assert all(ln in ST.note_plain(_doc(12, "특수관계자와의 거래", [("(단위: 천원)", rows)])) for ln in n["text"].split("\n"))     # 줄 중간에서 자르지 않음


def test_profile_carries_note_whenever_section_exists():
    """2026-12-26: 그 밖의 수익·비용(외주비·수수료 등)은 도구가 읽지 않으므로 절이 있으면 늘 원문을 싣고 need에 '그 밖의 수익·비용'을 넣음."""
    s = _note_doc()
    none = {"ratio": None}
    cell = C._related_note_cell(s, False, {"related_sales": none, "related_purchases": {"ratio": 0.1}}, "20260101000001")
    assert cell["value"]["need"] == ["매출", "그 밖의 수익·비용"] and "임대료 수입" in cell["value"]["text"] and cell["evidence"]["rcept_no"] == "20260101000001"
    both = C._related_note_cell(s, False, {"related_sales": {"ratio": 0.0}, "related_purchases": {"ratio": 0.1}}, "x")
    assert both["value"]["need"] == ["그 밖의 수익·비용"] and "임대료 수입" in both["value"]["text"]
    prof = {"related_note": both}
    assert C.gap_cells(prof) == {"related_party_other": C.REL_OTHER_UNREAD} and "읽지 않음" in C.REL_OTHER_UNREAD
    assert C.gap_cells({"related_note": {"value": None, "note": "특수관계자 절 못 찾음"}}) == {"related_party_other": "특수관계자 절 못 찾음"}
    assert C._related_note_cell("<P>1. 일반사항</P>", False, {"related_sales": none, "related_purchases": none}, "x")["note"] == "특수관계자 절 못 찾음"


def test_screen_separates_missing_cogs_and_no_item_note():
    S9B = {"related_purchase_max": 0.5, "related_total_max": None}          # 매입 ÷ 매출원가 사용자 기준(S9b)만 켜고 합산은 끔 — 분모 없음 갈래를 보려고
    res = run(GOOD + _dist("U", "매출원가 없음", 0.10, cogs=None, related_party_purchase=300), S9B)["결과"]
    b = res["미확인_회사"][0]["막는_사유"]
    assert [x["사유"] for x in b] == ["매출원가"] and "매출원가 금액" in b[0]["받으면_풀리는_것"] and not b[0]["상태"].startswith("공개 자료에 없음")
    note = "모델이 읽음 — 특수관계 주석 표에 매입 항목 없음(0으로 보지 않음)"
    res = run(GOOD + _dist("V", "항목 없음", 0.10, related_party_purchase=None, data_gaps={"related_party_purchase": note}))["결과"]
    b = res["미확인_회사"][0]["막는_사유"]
    assert res["결과" if False else "세_칸"]["미확인"] == 1 and b[0]["사유"] == "특수관계 매입" and b[0]["상태"].startswith("자료는 있음") and "0으로 보지 않음" in b[0]["상태"]


def test_missing_cogs_notice_only_for_years_used_in_the_ratio():
    """매출원가를 받으라는 안내는 비율에 쓰는 해에 매입은 있고 매출원가가 빈 경우에만. 매출원가가 0이면 다른 분모를 쓸지 사람 판단으로."""
    late = _dist("W", "분석 연도 밖 매입", 0.10, related_party_purchase=None) + [{"company_id": "W", "company_name": "분석 연도 밖 매입", "country": "KR", "industry_code": "46539", "currency": "KRW",
                                                                             "year": 2025, "revenue": 1000, "operating_profit": 100, "total_assets": 800, "cogs": 800, "related_party_purchase": 300}]
    b = run(GOOD + late)["결과"]["미확인_회사"][0]["막는_사유"]
    assert [x["사유"] for x in b] == ["특수관계 매입"] and "매출원가" not in b[0]["받으면_풀리는_것"]
    noop = [{**r, "operating_profit": None, "related_party_purchase": 300 if r["year"] == 2024 else None} if r["year"] == 2024 else {**r, "related_party_purchase": None} for r in _dist("X", "영업이익 없는 해", 0.10)]
    b = run(GOOD + noop)["결과"]["미확인_회사"][0]["막는_사유"]
    assert "매출원가" not in [x["사유"] for x in b]
    zero = run(GOOD + _dist("Z", "매출원가 0", 0.10, cogs=0, related_party_purchase=300), {"related_purchase_max": 0.5, "related_total_max": None})["결과"]["미확인_회사"][0]["막는_사유"]
    assert [x["사유"] for x in zero] == ["특수관계 매입"] and zero[0]["상태"].startswith("자료는 있음") and "매출원가 금액(손익계산서)" not in zero[0]["받으면_풀리는_것"]
