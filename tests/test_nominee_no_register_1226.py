"""명의신탁 증여의제 — 주주명부·사원명부가 없는 법인의 증여일(상속세 및 증여세법 제45조의2제4항 후단, 시행령 제34조의2)과 신고기한 이월."""
from tests._helpers import call_raw


def R(**kw):
    return call_raw("nominee_gift_tax", kw)


def test_no_register_date_rule_is_stated():
    r = R(asset_value=500_000_000, deemed_gift_date="2026-04-10", no_shareholder_register=True)
    row = next(p for p in r["판단"] if p["항목"].startswith("증여일(주주명부"))
    assert "소유권이전일" in row["결론"] and "주식등변동상황명세서" in row["결론"] and "시행령 제34조의2" in row["근거"]
    assert r["결과"]["법정신고기한(이월 전)"] == "2026-07-31"                    # 넣은 증여일이 속한 달의 말일부터 3개월
    plain = R(asset_value=500_000_000, deemed_gift_date="2026-04-10")
    assert any("no_shareholder_register" in w for w in plain["주의"]) and plain["결과"]["납부할세액"] == r["결과"]["납부할세액"]


def test_no_register_with_unregistered_transfer_is_not_computed():
    r = R(asset_value=500_000_000, trust_type="명의개서해태", acquisition_date="2020-03-10", no_shareholder_register=True)
    assert "결과" not in r and "다루지 않는 경우" in str(r) and "제45조의2제4항" in str(r)


def test_due_date_on_saturday_rolls_before_limitation_start():
    # 2020년 취득 → 의제일 2022.1.1. → 신고기한 2022.4.30.(토) → 5.2.(월), 제척기간 기산일 5.3.
    lim = R(asset_value=500_000_000, trust_type="명의개서해태", acquisition_date="2020-03-10")["결과"]["부과제척기간"]
    assert lim["법정신고기한(적용)"].startswith("2022-05-02") and "2022-05-03" in lim["기산일"]
