"""임대 3종 2027 귀속 — 소득세법 제12조2호나목('거주자' 추가, 법률 제22151호 부칙 제2조①), 제25조①(소형주택 기한 2029.12.31.) 개정.
정기예금이자율(시행규칙 제23조①)은 2027년분 공포 전 — 간주임대료가 생기는 계산만 rate를 요구하고 나머지는 2026과 같은 결과."""
import pytest

from tests._helpers import call

M = 1_000_000
H3 = [{"이름": "가", "기준시가": 500 * M, "면적": 84, "보증금": 400 * M},
      {"이름": "나", "기준시가": 400 * M, "면적": 59, "보증금": 300 * M},
      {"이름": "다", "기준시가": 300 * M, "면적": 59, "보증금": 0}]


def test_deemed_rent_not_taxable_same_as_2026():
    two = H3[:2]                                    # 2주택(12억 이하) — 과세 요건 미충족
    old, new = call("housing_deemed_rent_income", {"year": 2026, "houses": two}), call("housing_deemed_rent_income", {"year": 2027, "houses": two})
    assert old["결과"] == new["결과"] and new["결과"]["과세"] is False
    assert "대조" not in old and "2029.12.31." in " ".join(new["대조"]) and "제22151호" in " ".join(new["대조"])


def test_deemed_rent_taxable_needs_rate_in_2027():
    r = call("housing_deemed_rent_income", {"year": 2027, "houses": H3})
    assert "error" in r and "rate" in str(r) and "공포 전" in str(r)
    with_rate = call("housing_deemed_rent_income", {"year": 2027, "houses": H3, "rate": 0.031})
    old = call("housing_deemed_rent_income", {"year": 2026, "houses": H3})       # 2026 연도표 3.1%, 둘 다 평년
    # (7억 − 3억) × 365 × 60% ÷ 365 × 3.1% = 7,440,000
    assert with_rate["결과"]["총수입금액_산입액"] == old["결과"]["총수입금액_산입액"] == 7_440_000


def test_small_house_still_excluded_in_2027():
    hs = H3[:2] + [{"이름": "소형", "기준시가": 200 * M, "면적": 40, "보증금": 100 * M}]
    r = call("housing_deemed_rent_income", {"year": 2027, "houses": hs})
    assert r["결과"]["과세"] is False and r["결과"]["주택_수"] == 2
    assert any("소형주택" in d["결론"] for d in r["판단"])
    with pytest.raises(Exception, match="2027"):
        call("housing_deemed_rent_income", {"year": 2028, "houses": hs, "rate": 0.03})


def test_housing_rental_income_2027():
    one = [{"이름": "한채", "기준시가": 900 * M, "월세": 12 * M}]
    r = call("housing_rental_income", {"year": 2027, "houses": one})
    assert r["결과"]["구분"] == "비과세(1주택)" and any(d["항목"] == "거주자 요건" for d in r["판단"])
    assert not any(d["항목"] == "거주자 요건" for d in call("housing_rental_income", {"year": 2026, "houses": one})["판단"])
    two = [{"이름": "가", "기준시가": 700 * M, "월세": 10 * M}, {"이름": "나", "기준시가": 500 * M, "월세": 6 * M, "소유자": "배우자"}]
    args = {"houses": two, "other_income_amount": 15 * M, "other_taxable_base": 40 * M, "comprehensive_rental_income": 6 * M}
    old, new = call("housing_rental_income", {"year": 2026, **args}), call("housing_rental_income", {"year": 2027, **args})
    assert old["결과"] == new["결과"]
    # 본인 월세 1,000만: (1,000만 − 50% − 200만) × 14% = 42만
    assert new["결과"]["분리과세_세액"] == 420_000
    assert "제22151호" in " ".join(new["대조"]) and "제96조" in " ".join(new["대조"])


def test_housing_rental_income_2027_blocks_only_when_deemed_rent_arises():
    hs = [{**h, "월세": 3 * M} for h in H3]
    r = call("housing_rental_income", {"year": 2027, "houses": hs, "other_income_amount": 0})
    assert "error" in r and "공포 전" in str(r)
    ok = call("housing_rental_income", {"year": 2027, "houses": hs, "other_income_amount": 0, "rate": 0.031})
    assert ok["결과"]["간주임대료"] == 7_440_000 and ok["결과"]["총수입금액"] == 9 * M + 7_440_000


def test_commercial_rental_income_2027():
    no_dep = [{"임대료_당기": 36 * M}]
    old, new = call("commercial_rental_income", {"year": 2026, "leases": no_dep}), call("commercial_rental_income", {"year": 2027, "leases": no_dep})
    assert new["결과"]["총수입금액_합계"] == old["결과"]["총수입금액_합계"] == 36 * M
    assert new["결과"]["간주임대료"] == 0 and new["결과"]["적용_정기예금이자율"] is None and "대조" in new and "대조" not in old
    dep = [{"임대료_당기": 36 * M, "보증금": 300 * M, "건설비": 100 * M}]
    r = call("commercial_rental_income", {"year": 2027, "leases": dep})
    assert "error" in r and "공포 전" in str(r)
    with_rate = call("commercial_rental_income", {"year": 2027, "leases": dep, "rate": 0.031})
    assert with_rate["결과"] == call("commercial_rental_income", {"year": 2026, "leases": dep})["결과"]
    assert with_rate["결과"]["간주임대료"] == 6_200_000          # (3억 − 1억) × 3.1%
    covered = [{"임대료_당기": 36 * M, "보증금": 100 * M, "건설비": 300 * M}]      # 건설비 상당액이 보증금 이상 — 이자율 무관
    assert call("commercial_rental_income", {"year": 2027, "leases": covered})["결과"]["간주임대료"] == 0
