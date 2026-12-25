"""과소신고가산세를 부정분·나머지로 나누고 역외거래 60%, 수입금액 0.14%, 영세율과세표준 0.5%를 넣은 계산(국세기본법 제47조의3제1항·제2항)."""
import json

import pytest

from tests._helpers import call

M = 1_000_000


def run(**kw):
    return call("underreporting_penalty", {"additional_tax": 100 * M, **kw})


def test_plain_results_do_not_change():
    assert run()["결과"] == {"가산세": 10 * M, "세율": 0.1}
    assert run(fraud=True)["결과"] == {"가산세": 40 * M, "세율": 0.4}
    assert "계산" not in run()


@pytest.mark.parametrize("kw, total", [
    ({"fraud": True, "fraud_tax": 30 * M}, 19 * M),                                      # 30 × 40% + 70 × 10%
    ({"fraud": True, "offshore": True, "offshore_kind": "국제거래"}, 60 * M),
    ({"fraud": True, "offshore": True, "fraud_tax": 30 * M, "traded_on": "2020-03-02"}, 25 * M),   # 30 × 60% + 70 × 10%
    ({"fraud": True, "fraud_tax": 30 * M, "fraud_revenue": 10_000 * M}, 21 * M),         # max(12, 14) + 7
    ({"fraud": True, "fraud_tax": 30 * M, "fraud_revenue": 5_000 * M}, 19 * M),          # max(12, 7) + 7
    ({"zero_rated_base": 200 * M}, 11 * M),                                              # 10 + 1
    ({"fraud": True, "zero_rated_base": 200 * M}, 41 * M),
])
def test_parts(kw, total):
    assert run(**kw)["결과"]["가산세"] == total


def test_zero_rated_base_without_additional_tax():
    assert run(additional_tax=0, zero_rated_base=200 * M)["결과"]["가산세"] == M


def test_reduction_applies_to_the_whole():
    r = run(fraud=True, fraud_tax=30 * M, reduction="수정신고", due="2026-03-31", amended_on="2026-04-30")["결과"]
    assert (r["감면전_가산세"], r["감면율"], r["가산세"]) == (19 * M, 0.9, 1_900_000)


@pytest.mark.parametrize("kw", [{"offshore": True}, {"fraud_tax": M}, {"fraud_revenue": M}, {"fraud": True, "fraud_tax": 101 * M},
                                {"fraud": True, "fraud_revenue": M, "zero_rated_base": M}])
def test_inputs_that_do_not_fit(kw):
    r = run(**kw)
    assert "error" in r and "fraud" in json.dumps(r, ensure_ascii=False)
