"""해외금융계좌 수정신고 감경 — 2020.2.11. 개정 감경표(70·50·20·10 → 90·70·50·30)는 수정신고일로 가른다.
대통령령 제30405호 부칙 제8조: 시행 전에 수정신고·기한 후 신고한 분은 종전 규정. 부과일과 무관하고 다른 경우 금액을 내지 않는다."""
from _helpers import call as c

ARGS = {"month_end_totals_krw": [3_000_000_000] * 12}


def test_corrected_before_2020_2_11_old_table_only():
    r = c("overseas_account_reporting", {**ARGS, "year": 2018, "corrected_on": "2019-10-01"})
    g = r["결과"]
    assert g["감경비율"] == 70 and "다른_경우_감경" not in g
    assert g["감경후_과태료"] == g["과태료"] * 30 // 100
    assert any("제30405호 부칙 제8조" in x for x in r["주의"])
    assert not any("질서위반행위규제법" in x for x in r["판단"] + r["주의"])


def test_assessed_date_does_not_change_table():
    a = c("overseas_account_reporting", {**ARGS, "year": 2018, "corrected_on": "2019-10-01", "assessed_on": "2020-01-15"})["결과"]
    b = c("overseas_account_reporting", {**ARGS, "year": 2018, "corrected_on": "2019-10-01", "assessed_on": "2020-06-15"})["결과"]
    assert a["감경비율"] == b["감경비율"] == 70 and "다른_경우_감경" not in b


def test_no_note_for_new_violation():
    r = c("overseas_account_reporting", {**ARGS, "year": 2019, "corrected_on": "2020-10-01"})
    assert r["결과"]["감경비율"] == 90 and not any("제30405호" in x for x in r["판단"])


def test_new_table_for_old_violation_cites_addenda():
    r = c("overseas_account_reporting", {**ARGS, "year": 2018, "corrected_on": "2020-03-02"})
    assert r["결과"]["감경비율"] == 70 and any("제30405호 부칙 제8조" in x and "개정 감경표" in x for x in r["판단"])
