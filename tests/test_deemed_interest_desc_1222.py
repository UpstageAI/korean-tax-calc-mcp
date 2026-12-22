"""가지급금 인정이자(deemed_interest) 설명과 실제 동작이 맞는지.

설명을 줄이면서 '2017.2.7. 전 대여는 입력', '당좌선택은 선순위 방법으로 산출할 수 없을 때만'이
국내 대여에도 걸리는 것처럼 읽혔다. 코드에서 이 제한은 국외특수관계인 대여(foreign_related=True)에만 있고,
국내 대여는 당좌대출이자율(rate_mode='당좌선택')을 고를 수 있다. 국외특수관계인 대여에 '가중평균'을 주면 오류를 돌려준다.
"""
from korean_tax_calc_mcp.server import mcp
from tests._helpers import call


def _input_line() -> str:
    # 도구 설명은 docstring 그대로라 둘째 줄부터 들여쓰기가 붙는다 — 앞 공백을 떼고 찾는다
    desc = mcp._tool_manager._tools["deemed_interest"].description
    return next(s for s in (ln.strip() for ln in desc.splitlines()) if s.startswith("입력:"))


def _split_foreign(line: str) -> tuple[str, str]:
    """입력 줄을 국외특수관계인 대여 안내 앞(국내·공통)과 그 뒤(국외 한정)로 나눈다."""
    key = "국외특수관계인 대여(foreign_related=True)"
    assert key in line, line
    head, _, tail = line.partition(key)
    return head, tail


def test_domestic_current_account_rate_before_2017_computes_and_desc_limits_to_foreign():
    # 검토 재현 입력: 국내 대여, 2017.2.7. 전 대여, 당좌선택 → 오류 없이 계산
    r = call("deemed_interest", {"movements": [{"date": "2016-05-01", "amount": 100_000_000}],
                                 "year_end": "2016-12-31", "rate_mode": "당좌선택", "foreign_related": False})
    assert "error" not in r, r
    assert r.get("결과", r)["시가이자"] > 0, r
    # 설명: 국내 대여는 당좌선택을 고를 수 있다고 적고, 2017.2.7.·선순위 제한은 국외특수관계인 안내 뒤에만 둔다
    head, tail = _split_foreign(_input_line())
    assert "국내 대여는 rate_mode='당좌선택'" in head
    for phrase in ("2017.2.7.", "선순위"):
        assert phrase in tail and phrase not in head, phrase


def test_foreign_weighted_average_rejected_and_desc_says_so():
    r = call("deemed_interest", {"movements": [{"date": "2025-01-01", "amount": 100_000_000}],
                                 "year_end": "2025-12-31", "rate_mode": "가중평균", "foreign_related": True,
                                 "borrowings": [{"borrowed_on": "2025-01-01", "amount": 100_000_000, "rate": 0.05}]})
    assert r.get("error", "").startswith("입력 확인 필요"), r
    assert any("가중평균" in p for p in r["문제"])
    _, tail = _split_foreign(_input_line())
    assert "'가중평균' 대신 '당좌선택' 또는 '입력'" in tail
