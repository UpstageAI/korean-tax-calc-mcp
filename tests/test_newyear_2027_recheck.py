"""2027년 재점검에서 나온 고침 — 신고서 사전검토의 부양가족 소득요건, 부과제척기간 안내."""
import json

import pytest

from tests._helpers import call


def _pr02(year, **person):
    data = {"근로자": [{"이름": "갑", "부양가족": [{"주민번호": "p1", "관계": "직계존속", **person}]}]}
    if year:
        data["귀속연도"] = year
    r = call("return_precheck", {"tax": "소득", "data": data})
    return [x for x in r["오류 의심"] if x["규칙"] == "I-PR02"]


@pytest.mark.parametrize("person, limit_2026, limit_2027", [
    ({"근로소득만": True, "총급여": None}, 5_000_000, 7_500_000),
    ({"소득금액합계": None}, 1_000_000, 3_000_000),
])
def test_dependent_income_requirement_by_year(person, limit_2026, limit_2027):
    key = "총급여" if "총급여" in person else "소득금액합계"
    for year, limit in ((2026, limit_2026), (2027, limit_2027)):
        assert _pr02(year, **{**person, key: limit}) == []
        assert len(_pr02(year, **{**person, key: limit + 1})) == 1


def test_dependent_income_without_year_uses_2026_limit_and_says_so():
    hit = _pr02(None, 근로소득만=True, 총급여=6_000_000)
    assert len(hit) == 1 and "귀속연도 없음" in hit[0]["내용"] and "750만원" in hit[0]["내용"]


def _limit(**a):
    r = call("assessment_limitation", a)
    return r["결과"], json.dumps(r["주의"], ensure_ascii=False)


def test_assessment_limitation_notes_2027_amendment():
    res, notes = _limit(due_date="2024-03-31")
    assert res["제척기간(년)"] == 5
    assert "제22143호 부칙 제3조" in notes and "제22143호 부칙 제4조" in notes
    res, notes = _limit(due_date="2024-03-31", case="무신고")
    assert res["제척기간(년)"] == 7 and "부칙 제3조" not in notes and "부칙 제4조" in notes
    # 2027년 전에 끝난 기간, 상속세·증여세, 부정행위에는 붙이지 않는다
    for a in ({"due_date": "2020-03-31"}, {"due_date": "2024-03-31", "inheritance_gift": True}, {"due_date": "2024-03-31", "case": "부정행위"}):
        assert "제22143호" not in _limit(**a)[1]


def test_missing_field_in_a_list_item_stops_only_that_rule():
    r = call("return_precheck", {"tax": "소득", "data": {"귀속연도": 2026, "근로자": [
        {"이름": "가", "총급여": 40_000_000, "부양가족": [{"관계": "직계비속", "생년월일": "2020-01-01"}]}]}})
    assert "error" not in r
    lack = [x for x in r["자료 부족"] if x["규칙"] == "I-PR01"]
    assert lack and "주민번호" in lack[0]["필요"]
