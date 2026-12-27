"""없는 날짜만 새로 거절한다 — 빈 날짜·null·시각이 붙은 날짜는 1.0.2와 같이 계산한다."""
import copy

import pytest


def _strip_ids(r):
    r = copy.deepcopy(r)
    if isinstance(r, dict):
        for key in ("호출_id", "엑셀"):
            r.pop(key, None)
        if str(r.get("안내", "")).startswith("같은 입력으로"):
            r.pop("안내")
    return r


@pytest.mark.parametrize("value", [None, ""])
def test_exempt_use_land_without_acquisition_date(call, value):
    base = {"use_date": "2025-08-20", "mode": "전부",
            "assets": [{"구분": "토지", "취득가액": 4_000_000, "시가": 3_000_000, "매입세액공제": True}]}
    given = copy.deepcopy(base)
    given["assets"][0]["취득일"] = value
    r = call("vat_exempt_use_deemed_supply", given)
    assert "error" not in r
    assert r["결과"] == call("vat_exempt_use_deemed_supply", base)["결과"]


def test_bad_debt_blank_event_date(call):
    def args(row):
        return {"year": 2025, "sme": True, "receivables_end_book": 1000, "receivables_prev_end_book": 1000,
                "book": {"closing": 0, "offset": 0, "opening": 0, "provision": 0},
                "writeoffs": [{"kind": "파산", "amount": 1000, "arose_in": "당기", "booked": "손비", **row}]}
    r = call("bad_debt_adjustment", args({"date": ""}))
    assert "error" not in r
    assert _strip_ids(r) == _strip_ids(call("bad_debt_adjustment", args({})))


def test_simplified_vat_blank_supply_date_uses_period(call):
    def args(row):
        return {"year": 2021, "business_type": "음식점업", "ledger": {
            "공급": [{"항목": "카드매출", "금액": 100_000, "기간": "상반기", **row}], "매입": []}}
    r = call("simplified_vat_return", args({"공급일": ""}))
    assert "error" not in r
    assert _strip_ids(r) == _strip_ids(call("simplified_vat_return", args({})))


def test_resolution_date_with_time(call):
    def args(value):
        return {"year": 2024, "items": [{"kind": "잉여금처분상여", "amount": 100_000,
                                         "facts": {"resolution_date": value}}]}
    r = call("earned_income_gross_pay", args("2024-03-15T10:00:00"))
    assert "error" not in r
    assert _strip_ids(r) == _strip_ids(call("earned_income_gross_pay", args("2024-03-15")))
