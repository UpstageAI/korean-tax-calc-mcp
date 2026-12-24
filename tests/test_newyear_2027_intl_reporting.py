"""국제거래 자료 제출 3종·법인 신고의무 2027 — 국제조세조정에 관한 법률(법률 제22146호, 2026.12.22. 공포)에서 바뀐 조는 제27·80·87·91조뿐.
이 도구들이 쓰는 제16조·제52조~제54조·제58조·제90조·제91조①, 시행령·시행규칙, 외부감사법령, 법인세법 제60조⑨·시행령 제97조의2는 2027.1.1. 시행본에서 그대로 — 2026 결과와 같아야 한다."""
import pytest

from tests._helpers import call

M = 1_000_000
ACC = {"month_end_totals_krw": [600 * M] * 12}
SUB = {"ownership_direct": 0.6, "equity_investment": 500 * M, "related_party": True, "loss_single_year": 6_000 * M,
       "financials": {"01": 900 * M, "14": 300 * M, "21": 600 * M}}
ITS = {"parties": [{"name": "Sample Sub Ltd", "country": "VN", "relationship": "지배",
                    "sales": {"inventory": 7_000 * M, "royalty": 300 * M, "loans": [{"amount": 1_000 * M, "days": 365}]},
                    "purchases": {"other_services": 200 * M}}], "revenue": 50_000 * M}
CFO = {"revenue": 150_000 * M, "revenue_prev": 120_000 * M, "assets": 60_000 * M, "liabilities": 8_000 * M, "employees": 120,
       "tax_incentive": True, "foreign_subsidiary": True, "foreign_direct_investment": True,
       "related_goods": 60_000 * M, "related_services": 300 * M, "related_intangibles": 200 * M,
       "party_max_goods": 40_000 * M, "party_max_services": 300 * M, "party_max_intangibles": 200 * M}


def _strip(v, y):
    """연도가 들어간 문구(기한·날짜)를 맞춰 비교."""
    return str(v).replace(str(y + 1), "Y1").replace(str(y), "Y0")


@pytest.mark.parametrize("tool,args", [("overseas_account_reporting", ACC), ("overseas_subsidiary_statement", SUB),
                                       ("international_transaction_statement", ITS), ("corporate_filing_obligations", CFO)])
def test_2027_same_as_2026(tool, args):
    old, new = call(tool, {**args, "year": 2026}), call(tool, {**args, "year": 2027})
    assert "error" not in new, new
    assert "대조" not in old and "제22146호" in " ".join(new["대조"]) and "2026-12-24" in " ".join(new["대조"])
    assert _strip(old.get("판단"), 2026) == _strip(new.get("판단"), 2027)
    # 2026은 평년, 2027도 평년 — 날짜 계산(일수·기한)도 연도만 다름
    assert _strip(old["결과"], 2026) == _strip(new["결과"], 2027)
    r28 = None
    try:
        r28 = call(tool, {**args, "year": 2028})
    except Exception as e:      # 스키마에서 막는 도구
        assert "2027" in str(e)
    else:
        assert "error" in r28


def test_values_2027():
    r = call("overseas_account_reporting", {**ACC, "year": 2027})["결과"]
    assert r["신고의무"] is True and r["최고잔액"] == 600 * M and r["신고기한"] == "2028-06-30"
    assert r["과태료"] == 60 * M                                    # 미신고 6억 × 10%(제90조①, 영 제147조①)
    s = call("overseas_subsidiary_statement", {**SUB, "year": 2027})
    assert "2028-06-30" in str(s["판단"])                            # 종료일이 속하는 달의 말일부터 6개월
    t = call("international_transaction_statement", {**ITS, "year": 2027})
    assert any("제87조" in x and "대통령령" in x for x in t["주의"])
    assert not any("제87조" in x for x in call("international_transaction_statement", {**ITS, "year": 2026})["주의"])
