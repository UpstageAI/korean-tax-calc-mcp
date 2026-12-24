"""2027 사업연도 기업업무추진비 한도 — 법인세법 제25조·조세특례제한법 제136조 대조.

2026.12.22. 공포 개정(법률 제22148호·제22152호, 2027.1.1. 시행)에서 두 조문의 한도 규정이 그대로다
(제25조제4항제1호는 계산식 그림의 줄바꿈만 다름).
"""
import json

import pytest

from korean_tax_calc_mcp.engine import calc_cit
from tests._helpers import call

M = 1_000_000
BASE = {"sme": True, "general_revenue": 20_000 * M, "expensed": 120 * M}


def text(x):
    return json.dumps(x, ensure_ascii=False)


@pytest.mark.parametrize("kw", [
    {}, {"sme": False}, {"related_revenue": 5_000 * M}, {"culture": 30 * M, "market": 40 * M}, {"months": 6},
])
def test_entertainment_limit_2027_equals_2026(kw):
    r27 = call("entertainment_limit", {"year": 2027, **BASE, **kw})
    r26 = call("entertainment_limit", {"year": 2026, **BASE, **kw})
    assert r27["결과"] == r26["결과"]
    t = text(r27["대조"])
    assert "법률 제22148호" in t and "법률 제22152호" in t and "2026-12-24" in t
    assert "대조" not in r26


def test_entertainment_limit_2027_hand_value():
    # 기본한도 3,600만(중소) + 수입금액 100억×0.3% + 100억×0.2% = 3,000만 + 2,000만 → 일반한도 8,600만
    # 문화 추가한도 min(3,000만, 8,600만×20%=1,720만) = 1,720만, 전통시장등 min(4,000만, 1,720만) = 1,720만 → 한도 1억2,040만
    r = call("entertainment_limit", {"year": 2027, **BASE, "culture": 30 * M, "market": 40 * M})["결과"]
    assert r["기본한도"] == 36 * M and r["수입금액한도"] == 50 * M and r["일반한도"] == 86 * M
    assert r["문화한도"] == 17_200_000 and r["전통시장한도"] == 17_200_000 and r["한도"] == 120_400_000


def test_entertainment_limit_2027_dates_and_2028_blocked():
    r = call("entertainment_limit", {"year": 2027, **BASE, "market": 40 * M, "fy_start": "2027-01-01", "fy_end": "2027-12-31"})
    assert r["기준"]["전통시장등_비율"] == 0.2 and "온누리상품권" in r["기준"]["전통시장등_대상"]
    with pytest.raises(Exception):
        call("entertainment_limit", {"year": 2028, **BASE})
    assert 2027 not in calc_cit.YEAR


LEDGER = [
    {"항목": "거래처 식대", "금액": 90 * M, "증빙": "적격"},
    {"항목": "공연 관람권", "금액": 10 * M, "증빙": "적격", "성격": "문화"},
    {"항목": "전통시장 선물", "금액": 20 * M, "증빙": "적격", "성격": "전통시장"},
    {"항목": "증빙 없는 지출", "금액": 1 * M, "증빙": "없음"},
]
REV = {"매출액": 20_000 * M, "특수관계매출": 2_000 * M}


@pytest.mark.parametrize("kw", [{}, {"sme": False}, {"months": 9}, {"fy_start": "2027-01-01", "fy_end": "2027-12-31"}])
def test_entertainment_adjustment_2027_equals_2026(kw):
    kw26 = {k: v.replace("2027", "2026") if isinstance(v, str) else v for k, v in kw.items()}
    a27 = {"year": 2027, "sme": True, "ledger": LEDGER, "revenue": REV, **kw}
    a26 = {"year": 2026, "sme": True, "ledger": LEDGER, "revenue": REV, **kw26}
    r27, r26 = call("entertainment_adjustment", a27), call("entertainment_adjustment", a26)
    assert r27["결과"] == r26["결과"] and r27["세무조정"] == r26["세무조정"]
    assert "법률 제22148호" in text(r27["대조"]) and "대조" not in r26


def test_entertainment_adjustment_2028_blocked():
    with pytest.raises(Exception):
        call("entertainment_adjustment", {"year": 2028, "sme": True, "ledger": LEDGER, "revenue": REV})
