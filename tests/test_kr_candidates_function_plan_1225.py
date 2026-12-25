"""후보 찾기를 분석대상 기능 기준으로(2026-12-25) — 기능이 다른 분류는 빼고 이유를 적는다. 분류표(한국표준산업분류)만 쓰고 네트워크 호출 없음."""
import pytest

from korean_tax_calc_mcp.engine.kr_comparables import candidates as C
from korean_tax_calc_mcp.engine.kr_comparables import ksic as KS


def test_function_of_code():
    assert KS.function_of("2922") == "제조" and KS.function_of("46539") == "유통" and KS.function_of("62") == "그 밖" and KS.function_of("C2922") == "제조"
    assert KS.function_of("4") is None and KS.function_of("") is None
    assert KS.in_function("4653", "도매") and not KS.in_function("4711", "도매") and KS.in_function("4711", "소매") and KS.in_function("4711", "유통")
    assert KS.in_function("6201", "서비스") and not KS.in_function("2922", "서비스") and KS.in_function("9", "유통") is None


def test_plan_drops_codes_of_other_function_with_reason():
    codes, plan = C.function_plan("판매", ["4653", "2922"])
    assert codes == ["4653"] and plan["분석대상_기능"] == "유통" and plan["찾는_범위"] == "한국표준산업분류 중분류 45~47"
    assert [d["code"] for d in plan["뺀_분류"]] == ["2922"] and "제조 분류" in plan["뺀_분류"][0]["이유"] and "가공 공작기계 제조업" == plan["뺀_분류"][0]["name"]
    assert "시행령 제14조제2항" in plan["근거"] and "3.4" in plan["근거"] and "입력한 코드" in plan["쓴_분류"][0]["이유"]
    codes, plan = C.function_plan("제조", ["4653", "2922"])
    assert codes == ["2922"] and plan["뺀_분류"][0]["code"] == "4653"


def test_plan_adds_same_function_classes_by_product_word():
    codes, plan = C.function_plan("도매", None, ["기계"])
    assert codes and all(KS.in_function(c, "도매") for c in codes) and "46533" in codes and "46106" in codes
    assert all("분류 이름에 '기계'" in u["이유"] for u in plan["쓴_분류"]) and plan["찾는_범위"] == "한국표준산업분류 중분류 46"
    codes2, plan2 = C.function_plan("도매", ["4653"], ["기계"])
    assert codes2[0] == "4653" and not any(c.startswith("4653") and c != "4653" for c in codes2)      # 이미 든 분류의 아래 항목은 다시 넣지 않음
    assert len(C.function_plan("제조", None, ["제조업"])[0]) == C.PLAN_MAX_CODES and "잘림" in C.function_plan("제조", None, ["제조업"])[1]


def test_plan_errors():
    with pytest.raises(ValueError, match="맞는 분류가 남지 않음"):
        C.function_plan("유통", ["2922"])
    with pytest.raises(ValueError, match="tested_function은"):
        C.function_plan("연구", ["2922"])
    with pytest.raises(ValueError, match="tested_function"):
        C.run(industry_codes=["4653"], years=[2024], product_keywords=["기계"], client=object())
