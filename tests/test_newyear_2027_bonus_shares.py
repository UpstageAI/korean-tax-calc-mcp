"""무상주 의제배당 2027 — 법인세법 제16조①2호·소득세법 제17조②2호와 시행령 제12조·제27조는 그대로(제3호·제5호는 문구 정리).
자기주식처분이익 전입만 막는다: 법인세법 제17조①7호 신설(2027.1.1. 이후 처분분 익금불산입, 법률 제22148호 부칙 제3조)로
시행령 제12조①의 '법 제17조제1항 각 호의 금액'에 드는지가 처분 시점·시행령 개정에 달림."""
import pytest

from tests._helpers import call

BASE = {"capitalized_amount": 100_000_000, "par_value": 5_000,
        "shareholders": [{"name": "갑", "shares": 6_000}, {"name": "을", "shares": 3_000}, {"name": "회사", "shares": 1_000, "self_stock": True}],
        "self_stock_allotment": "미교부"}
SOURCES = ["주식발행초과금", "자본준비금", "재평가적립금", "이익잉여금", "재평가적립금_토지1%", "상환주식_주식발행초과금",
           "자기주식소각이익_2년내", "자기주식소각이익"]


@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("kind", ["법인", "개인"])
def test_2027_equals_2026(source, kind):
    old = call("deemed_dividend_bonus_shares", {**BASE, "year": 2026, "source": source, "shareholder_type": kind})
    new = call("deemed_dividend_bonus_shares", {**BASE, "year": 2027, "source": source, "shareholder_type": kind})
    assert "error" not in new and old["결과"] == new["결과"]
    text = " ".join(new["대조"])
    assert "대조" not in old and "제22148호" in text and "제22151호" in text and "2026-12-24" in text


def test_hand_calculation_2027():
    r = call("deemed_dividend_bonus_shares", {**BASE, "year": 2027, "source": "이익잉여금", "shareholder_type": "법인"})["결과"]
    # 신주 20,000주, 자기주식 몫 2,000주 미발행 → 갑 12,000주·을 6,000주 × 5,000원
    assert r["과세대상합계"] == 90_000_000
    assert r["주주별_의제배당"] == {"갑": 60_000_000, "을": 30_000_000, "회사": 0}


def test_treasury_disposal_gain_blocked_in_2027_only():
    args = {**BASE, "source": "자기주식처분이익", "shareholder_type": "법인"}
    assert "error" not in call("deemed_dividend_bonus_shares", {**args, "year": 2026})
    r = call("deemed_dividend_bonus_shares", {**args, "year": 2027})
    assert "error" in r and "제17조제1항제7호" in str(r) and "처분일" in str(r)
    with pytest.raises(Exception, match="2027"):
        call("deemed_dividend_bonus_shares", {**args, "year": 2028})
