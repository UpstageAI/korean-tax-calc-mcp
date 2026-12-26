"""무신고가산세 법정신고기한 2017·2018년분 — 국세기본법 제47조의2(2016.7.1.·2017.1.1.·2018.1.1. 시행본), 제48조제2항제2호(같은 기간 1개월 50%·6개월 20%),
법률 제14382호 부칙 제3조(제47조의2제1항 개정규정은 2017.1.1. 이후 시작되는 과세기간분부터 — 금액은 같고 교육세 대상만 다름)."""
from _helpers import call as c

M = 1_000_000


def test_2017_due_amount_and_relief():
    # 기한 2017-05-31, 신고 2017-06-30(1개월 이내 50%) — 300만원 × 20% = 60만 → 30만
    r = c("nofiling_penalty", {"unfiled_tax": 3 * M, "due": "2017-05-31", "late_filed_on": "2017-06-30"})
    assert r["결과"]["가산세"] == 300_000 and r["결과"]["감면율"] == "50%"
    # 6개월 이내 20% — 48만
    assert c("nofiling_penalty", {"unfiled_tax": 3 * M, "due": "2017-05-31", "late_filed_on": "2017-11-30"})["결과"]["가산세"] == 480_000
    # 6개월 넘으면 감면 없음
    assert c("nofiling_penalty", {"unfiled_tax": 3 * M, "due": "2017-05-31", "late_filed_on": "2017-12-01"})["결과"]["가산세"] == 600_000


def test_2018_books_and_fraud():
    r = c("nofiling_penalty", {"unfiled_tax": 1 * M, "due": "2018-03-31", "kind": "부정행위", "books_or_corporation": True, "revenue": 10_000 * M})
    assert r["결과"]["가산세"] == 14_000_000          # 수입금액 1만분의 14가 큼


def test_versioned_limits():
    lim17 = c("nofiling_penalty", {"unfiled_tax": M, "due": "2017-05-31"})["한계"]
    assert any("제81조제8항·제13항" in x and "제76조제1항" in x for x in lim17)
    assert any("법률 제14382호 부칙 제3조" in x for x in lim17)
    lim18 = c("nofiling_penalty", {"unfiled_tax": M, "due": "2018-05-31"})["한계"]
    assert any("제81조제8항·제115조, 법인세법 제76조제1항" in x for x in lim18)
    lim19 = c("nofiling_penalty", {"unfiled_tax": M, "due": "2019-05-31"})["한계"]
    assert any("제81조제8항·제115조, 법인세법 제75조의3" in x and "2019.1.1. 시행본" in x for x in lim19)
    lim20 = c("nofiling_penalty", {"unfiled_tax": M, "due": "2020-05-31"})["한계"]
    assert any("제75조의3" in x for x in lim20) and not any("14382" in x for x in lim20)


def test_before_2017_stops():
    assert "error" in c("nofiling_penalty", {"unfiled_tax": M, "due": "2016-12-31"})


def test_item3_ra_note_only_from_2018():
    early = c("nofiling_penalty", {"unfiled_tax": 3 * M, "due": "2017-05-31", "late_filed_on": "2017-06-30"})
    assert not any("제3호라목" in n for n in early["주의"])
    late = c("nofiling_penalty", {"unfiled_tax": 3 * M, "due": "2017-09-30", "late_filed_on": "2018-01-15"})
    assert any("제3호라목" in n and "대조하지 않음" in n for n in late["주의"])
    new = c("nofiling_penalty", {"unfiled_tax": 3 * M, "due": "2020-05-31", "late_filed_on": "2020-06-15"})
    assert any("제3호라목" in n and "대조하지 않음" not in n for n in new["주의"])
