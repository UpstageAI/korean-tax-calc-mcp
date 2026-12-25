"""회사별 확인 질문지 — 미확인 회사마다 '공개 자료에 없음'인 막는 사유만 모아 무엇을·어느 기간·왜를 한 줄씩. 범위·칸은 그대로. 가상 회사."""
from tests.test_tp_screen_three_bins_1225 import GOOD, _dist, run


def test_ask_list_only_for_reasons_missing_from_public_data():
    none = _dist("N", "주석 없는 회사", 0.10, related_party_purchase=None, data_gaps={"related_party_purchase": "특수관계자 절 못 찾음"})
    unread = _dist("R", "표 못 읽은 회사", 0.12, related_party_purchase=None, data_gaps={"related_party_purchase": "매입 열 못 찾음"})
    judge = _dist("J", "항목 없는 회사", 0.14, related_party_purchase=None, data_gaps={"related_party_purchase": "모델이 읽음 — 특수관계 주석 표에 매입 항목 없음(0으로 보지 않음)"})
    base = run(GOOD + none + unread + judge)["결과"]
    by = {u["이름"]: u for u in base["미확인_회사"]}
    ask = by["주석 없는 회사"]["요청_자료"]
    assert [a["사유"] for a in ask] == ["특수관계 매입"] and "매입 내역" in ask[0]["무엇을"] and "사업연도" in ask[0]["어느_기간"] and "독립" in ask[0]["왜"]
    assert "요청_자료" not in by["표 못 읽은 회사"] and "요청_자료" not in by["항목 없는 회사"]
    q = base["회사별_확인_질문지"]
    assert [c["이름"] for c in q["회사"]] == ["주석 없는 회사"] and q["회사"][0]["요청_자료"] == ask
    years = sorted({r["year"] for r in none})
    assert ask[0]["어느_기간"] == f"{years[0]}~{years[-1]} 사업연도"


def test_ask_list_changes_no_bin_or_range_and_is_absent_when_nothing_to_ask():
    res = run(GOOD)["결과"]
    assert "회사별_확인_질문지" not in res
    unread = _dist("R", "표 못 읽은 회사", 0.12, related_party_purchase=None, data_gaps={"related_party_purchase": "매입 열 못 찾음"})
    res = run(GOOD + unread)["결과"]
    assert res["세_칸"]["미확인"] == 1 and "회사별_확인_질문지" not in res
