"""지방세 부과 제척기간·경정청구 기한 — 조문 원문 대조에서 빠져 있던 안내(값은 그대로).

시행령 제19조제1항제1호 후단: "이 경우 예정신고기한, 중간예납기한 및 수정신고기한은 신고기한에 포함되지 아니한다."
시행령 제19조제2항제3호: "가. 법 또는 지방세관계법에서 비과세ㆍ감면세액등을 신고납부하도록 규정된 경우에는 그 신고기한의 다음 날 / 나. 가목 외의 경우에는 비과세ㆍ감면세액등을 부과할 수 있는 사유가 발생한 날"
법 제38조제1항 단서: "상호합의절차가 진행 중인 경우에는 「국제조세조정에 관한 법률」 제51조에서 정하는 바에 따른다."
법 제50조제1항 괄호: "그 결정 또는 경정이 있음을 안 날(결정 또는 경정의 통지를 받았을 때에는 통지받은 날)부터 90일 이내(법정신고기한이 지난 후 5년 이내로 한정한다)"
법 제50조제2항: "제1항에서 규정하는 기간에도 불구하고 그 사유가 발생한 것을 안 날부터 90일 이내에"
"""
from tests._helpers import call_raw


def test_limitation_notes_and_same_values():
    r = call_raw("local_assessment_limitation", {"base_date": "2025-03-14", "start": "추징사유발생일"})
    assert r["결과"]["만료일"] == "2030-03-13" and "제3호나목" in r["근거"]
    notes = str(r["주의"])
    assert "가목" in notes and "start='신고납부'" in notes and "제51조" in notes and "제38조제3항" in notes
    filed = call_raw("local_assessment_limitation", {"base_date": "2025-05-13", "start": "신고납부"})      # 추징세액 신고기한을 넣는 경우(가목)
    assert filed["결과"]["만료일"] == "2030-05-13" and "예정신고기한" in str(filed["주의"]) and "비과세·감면세액등" in str(filed["주의"]) and "같은 호 가목" in str(filed["주의"])
    levy = call_raw("local_assessment_limitation", {"base_date": "2025-06-01", "start": "납세의무성립일"})
    assert "예정신고기한" not in str(levy["주의"]) and "가목" not in str(levy["주의"])


def test_refund_claim_notes_and_same_values():
    late = call_raw("local_refund_claim_deadline", {"kind": "후발적", "due_date": "2023-05-31", "known_on": "2024-01-10"})
    assert late["결과"]["경정청구_기한"] == "2024-04-09" and late["결과"]["5년 기한"] == "2028-05-31"
    assert "제1항에서 규정하는 기간에도 불구하고" in str(late["주의"]) and "2028" in str(late["주의"])
    past = call_raw("local_refund_claim_deadline", {"kind": "후발적", "due_date": "2021-05-31", "known_on": "2026-08-03"})      # 5년 기한이 이미 지남
    assert "제1항에서 규정하는 기간에도 불구하고" not in str(past["주의"])
    only = call_raw("local_refund_claim_deadline", {"kind": "후발적", "known_on": "2026-08-03"})
    assert "제1항에서 규정하는 기간에도 불구하고" not in str(only["주의"])
    assessed = call_raw("local_refund_claim_deadline", {"kind": "결정경정", "due_date": "2024-05-31", "known_on": "2025-03-10"})
    assert assessed["결과"]["경정청구_기한"] == "2025-06-09" and "통지받은 날" in str(assessed["주의"])       # 3.10. + 90일 = 6.8.(일) → 6.9.
    plain = call_raw("local_refund_claim_deadline", {"kind": "통상", "due_date": "2022-05-31"})
    assert plain["결과"]["경정청구_기한"] == "2027-05-31" and "kind='결정경정'" in str(plain["주의"]) and "심사청구" in str(plain["주의"])
    special = call_raw("local_refund_claim_deadline", {"kind": "통상", "due_date": "2022-05-10", "special_collection": True})
    assert "특별징수의무자" in str(special["주의"])
