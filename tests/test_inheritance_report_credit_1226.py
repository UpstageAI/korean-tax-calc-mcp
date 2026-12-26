"""상속세 신고세액공제율 — 상증법 제69조 시행본과 부칙(법률 제14388호 제2조, 법률 제15224호 제8조)."""
from tests._helpers import call


def test_report_credit_rate_basis():
    for y, rate, basis in ((2016, "10%", "2016 시행본"), (2017, "7%", "제14388호"), (2018, "5%", "제15224호 부칙 제8조")):
        r = call("inheritance_tax", {"year": y, "estate_value": 3_000_000_000, "children": 1})
        j = str(r)
        assert f"{rate} — year를 상속개시일이 속하는 해로" in j and basis in j and "특례 적용 여부 확인" not in j
    assert "신고세액공제율\': {" not in str(call("inheritance_tax", {"year": 2019, "estate_value": 3_000_000_000, "children": 1}))
