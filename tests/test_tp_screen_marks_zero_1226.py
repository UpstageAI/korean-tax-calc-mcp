"""2026-12-26 — 공시로 확인하지 못한 거래단계는 막지 않고 표시(review_marks), 주석 표에 없는 특수관계 갈래는 0으로 본 까닭 표시(related_zero_basis). 가상 회사."""
from tests.test_tp_screen_three_bins_1225 import GOOD, _dist, _mx, run

MARK = [{"사유": "거래단계", "상태": "공개 자료에 없음(받은 공시 자료에 판매 상대가 적힌 문장 0)", "까닭": "거래단계는 공시로 확인하지 못함 — 회사에 확인할 것",
         "받으면_풀리는_것": "주요 판매 상대(도매상·소매상·최종소비자) 구성", "처리": "회사 답이 다르면 reject"}]
ZERO = {"related_party_purchase": "0으로 봄(주석 표에 그 거래 없음 — 사람 확인 가능)"}


def test_review_marks_show_but_do_not_block():
    m = _dist("M", "표시 회사", 0.05, review_marks=MARK)
    r = run(GOOD + m)["결과"]
    assert r["세_칸"]["미확인"] == 0 and r["세_칸"]["확인됨"] == 4
    hit = next(c for c in r["확인됨_회사"] if c["이름"] == "표시 회사")
    assert any(s.startswith("S0b") and "회사에 확인할 것" in s for s in hit["확인 신호"])
    assert hit["회사에_확인할_것"][0]["사유"] == "거래단계" and hit["회사에_확인할_것"][0]["막음"].startswith("아니오")
    q = r["회사별_확인_질문지"]["회사"]
    assert [(c["이름"], c["칸"]) for c in q] == [("표시 회사", "확인됨")]
    # 같은 회사가 다른 사유로 미확인이면 질문지에 막는 사유와 표시가 함께 실림
    u = _dist("U", "주석 없는 회사", 0.10, review_marks=MARK, related_party_purchase=None, data_gaps={"related_party_purchase": "특수관계자 절 못 찾음"})
    r = run(GOOD + u)["결과"]
    q = next(c for c in r["회사별_확인_질문지"]["회사"] if c["이름"] == "주석 없는 회사")
    assert q["칸"] == "미확인" and [a["사유"] for a in q["요청_자료"]] == ["특수관계 매입", "거래단계"] and "막음" in q["요청_자료"][1]
    # 앞 단계가 사람 확인·제외면 표시는 S0b 판정을 바꾸지 않음
    assert _mx(run(GOOD + _dist("X", "제외", 0.05, review_marks=MARK, qualitative_review="제외 후보")))["X"]["S0b"].startswith("탈락")


def test_zero_basis_shown_in_related_total():
    z = _dist("Z", "0으로 본 회사", 0.05, related_zero_basis=ZERO)
    mx = _mx(run(GOOD + z))
    assert mx["Z"]["S9c"].startswith("표시") and mx["Z"]["칸"] == "확인됨"
    assert mx["A"]["S9c"] == "통과"
    r = run(GOOD + z)["결과"]
    assert any(s.startswith("S9c") and "0으로 본 갈래: 특수관계 매입" in s for s in next(c for c in r["확인됨_회사"] if c["이름"] == "0으로 본 회사")["확인 신호"])


def test_marks_without_need_or_duplicated_still_listed_once():
    bare = [{"사유": "거래단계", "까닭": "거래단계는 공시로 확인하지 못함 — 회사에 확인할 것"}, {"사유": "거래단계", "까닭": "둘째"}]
    r = run(GOOD + _dist("M", "표시 회사", 0.05, review_marks=bare))["결과"]
    q = next(c for c in r["회사별_확인_질문지"]["회사"] if c["이름"] == "표시 회사")["요청_자료"]
    assert len(q) == 1 and "회사에 확인할 것" in q[0]["무엇을"]


def test_zero_basis_lists_each_reason():
    z = _dist("Z", "두 까닭", 0.05, related_zero_basis={"related_party_purchase": "까닭 가", "related_party_other": "까닭 나"})
    r = run(GOOD + z)["결과"]
    sig = " ".join(next(c for c in r["확인됨_회사"] if c["이름"] == "두 까닭")["확인 신호"])
    assert "특수관계 매입(까닭 가)" in sig and "특수관계 그 밖의 수익·비용(까닭 나)" in sig


def test_zero_basis_same_name_columns_keep_both_reasons():
    z = _dist("Z", "같은 이름", 0.05, related_zero_basis={"related_party_other_income": "가" * 150 + "까닭 가", "related_party_other_expense": "까닭 나"})
    sig = " ".join(next(c for c in run(GOOD + z)["결과"]["확인됨_회사"] if c["이름"] == "같은 이름")["확인 신호"])
    assert "까닭 가" in sig and "까닭 나" in sig
