"""return_precheck detail='요약' — 같은 칸을 두고 '이상 없음'·'자료 부족' 목록만 비운다(1.5 뒤 추가 입력).
기본(detail 없음·'전체')은 예전 응답과 같아야 한다."""
import json

import pytest

from tests._helpers import call as _call

def c(tool, args):
    """같은 입력을 다시 부를 때 붙는 '안내' 한 줄은 이 비교와 무관해 뺀다."""
    out = _call(tool, args)
    out.pop("안내", None)
    return out

DATA = {"기본.사업연도종료일": "2025-12-31", "기업업무추진비.해당액": 50_000_000, "수입금액.일반": 10_000_000_000}


def test_default_is_full_and_same_as_explicit_full():
    a = c("return_precheck", {"data": DATA, "tax": "법인"})
    b = c("return_precheck", {"data": DATA, "tax": "법인", "detail": "전체"})
    assert a == b
    assert "세부" not in a
    assert a["자료 부족"]


def test_summary_keeps_keys_counts_and_findings():
    full = c("return_precheck", {"data": DATA, "tax": "법인"})
    short = c("return_precheck", {"data": DATA, "tax": "법인", "detail": "요약"})
    assert set(full) <= set(short) and set(short) - set(full) == {"세부"}
    assert short["오류 의심"] == full["오류 의심"]
    assert short["사실 확인 필요"] == full["사실 확인 필요"]
    assert short["요약"] == full["요약"]
    assert short["자료 부족 안내"] == full["자료 부족 안내"]
    assert short["이상 없음"] == [] and short["자료 부족"] == []
    assert f"자료 부족 {len(full['자료 부족'])}건" in short["세부"]
    assert len(json.dumps(short, ensure_ascii=False)) * 2 < len(json.dumps(full, ensure_ascii=False))


def test_summary_rejects_unknown_detail():
    try:
        r = _call("return_precheck", {"data": DATA, "detail": "짧게"})
    except Exception as e:
        r = {"error": str(e)}
    assert "error" in r


@pytest.mark.parametrize("tax", [None, "부가", "소득"])
def test_summary_other_taxes(tax):
    base = {"data": DATA} if tax is None else {"data": DATA, "tax": tax}
    full = c("return_precheck", base)
    short = c("return_precheck", {**base, "detail": "요약"})
    assert short["자료 부족"] == [] and short["이상 없음"] == [] and "세부" in short
    for k in ("오류 의심", "사실 확인 필요", "요약", "자료 부족 안내"):
        assert short[k] == full[k]


def test_summary_and_full_are_separate_inputs_for_repeat_note():
    data = {"기본.사업연도종료일": "2024-12-31", "수입금액.일반": 7_777_777_777}
    first = _call("return_precheck", {"data": data, "detail": "요약"})
    other = _call("return_precheck", {"data": data, "detail": "전체"})
    again = _call("return_precheck", {"data": data, "detail": "요약"})
    assert "안내" not in first and "안내" not in other
    assert "2번째" in again["안내"]
