"""지원하지 않는 경우의 '알릴 곳' 안내 — 사용자가 부른 도구의 답에만, 고정 글자 그대로 붙는지 본다."""
import json

import pytest
from openpyxl import load_workbook

from korean_tax_calc_mcp import server
from korean_tax_calc_mcp.engine import errors
from tests._helpers import call_raw, dumps

FIELD = "알릴 곳"
# 코드의 값을 가져오지 않고 글자를 그대로 적는다 — 값이 섞이거나 글이 바뀌면 실패한다.
GUIDE = (
    "이 도구가 지원하지 않는 경우입니다. 필요한 기능이면 여기에 알려 주세요: "
    "https://github.com/UpstageAI/korean-tax-calc-mcp/issues/new/choose (개인정보·API 키는 넣지 마세요) / "
    "Not supported by this tool. If you need it, tell us here: "
    "https://github.com/UpstageAI/korean-tax-calc-mcp/issues/new/choose (do not include personal data or API keys)"
)
COMPANY, AMOUNT, URL = "가짜상회칠사일구", 987_654_321, "https://qqzz.xyzw/?q=9182736450"
DAILY_2015 = {"daily_wage": 230_000, "year": 2015}
DAILY_2015_ERROR = {"error": "소득세 연도표 없음: 2015", "주의": "연도표 없는 해는 추정 계산하지 않음", "오류 종류": "범위 밖"}


@pytest.fixture(autouse=True)
def _first_call():
    server._reset_call_memo()   # 반복 호출 '안내'가 다른 시험의 호출 때문에 붙지 않게


def _check_last(body):
    assert list(body)[-1] == FIELD and body[FIELD] == GUIDE
    assert dumps(body).count(FIELD) == 1


def _without(body):
    return {k: v for k, v in body.items() if k != FIELD}


# ── 맨 바깥 '범위 밖' ─────────────────────────────────────────────────────────
def test_raised_range_error_keeps_existing_fields():
    body = call_raw("daily_worker_withholding", DAILY_2015)
    _check_last(body)
    assert list(_without(body).items()) == list(DAILY_2015_ERROR.items())


def test_returned_range_error():
    body = call_raw("stock_major_shareholder", {"market": "국외", "transfer_date": "2025-03-31"})
    _check_last(body)
    assert list(_without(body).items()) == [
        ("error", "국외주식은 대주주 판정이 없음 — 세율은 중소기업 여부로만 갈림(법 제104조①12호). "
                  "stock_capital_gains_tax를 바로 부르세요"),
        ("오류 종류", "범위 밖"),
    ]


def test_repeated_call_has_one_guide_at_the_end():
    call_raw("daily_worker_withholding", DAILY_2015)
    body = call_raw("daily_worker_withholding", DAILY_2015)
    assert list(body)[0] == "안내" and "2번째" in body["안내"]
    _check_last(body)


def test_early_return_from_date_check(monkeypatch):
    def reject(*args):
        raise errors.OutOfRange(f"{COMPANY} {AMOUNT} {URL}")

    def fake_early(company):
        raise AssertionError("날짜 검사에서 멈춰야 함")

    monkeypatch.setattr(server, "_normalize_call_dates", reject)
    body = server._guard(fake_early)(COMPANY)
    _check_last(body)
    assert _without(body) == {"error": f"입력 오류: {COMPANY} {AMOUNT} {URL}", "오류 종류": "범위 밖"}


@pytest.mark.parametrize("returned", [True, False])
def test_input_values_do_not_reach_the_guide(returned):
    def fake_range(company, amount, link):
        message = f"{company} {amount} {link} — 지원하지 않음"
        if returned:
            return errors.input_error(message, kind=errors.OUT_OF_RANGE)
        raise errors.OutOfRange(message)

    body = server._guard(fake_range)(COMPANY, AMOUNT, link=URL)
    rest = dumps(_without(body))
    assert COMPANY in rest and str(AMOUNT) in rest and URL in rest   # 오류 글에는 값이 있는 채로 비교한다
    _check_last(body)


# ── 붙지 않는 답 ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("kind", ["입력", "조회 실패", "시간 초과"])
def test_other_kinds_have_no_guide(kind):
    def fake_kind(company):
        return errors.error(f"{company} 범위 밖", kind=kind)

    assert server._guard(fake_kind)(COMPANY) == {"error": f"{COMPANY} 범위 밖", "오류 종류": kind}


def test_input_error_and_success_have_no_guide():
    body = call_raw("stock_major_shareholder", {"market": COMPANY, "transfer_date": "2025-03-31"})
    assert body["오류 종류"] == "입력" and FIELD not in dumps(body)
    body = call_raw("daily_worker_withholding", {"daily_wage": 230_000, "year": 2025})
    assert "결과" in body and FIELD not in dumps(body)


# ── 안쪽 결과 ────────────────────────────────────────────────────────────────
def _inner_direct():
    return server.daily_worker_withholding(**DAILY_2015)


def _inner_mcp():
    return call_raw("daily_worker_withholding", DAILY_2015)   # 묶음 도구와 같은 asyncio.run(mcp.call_tool(...))


@pytest.mark.parametrize("inner", [_inner_direct, _inner_mcp])
def test_inner_result_has_no_guide(inner):
    def fake_bundle():
        return {"결과": {"행": [inner()]}, "근거": "시험"}

    body = server._guard(fake_bundle)()
    assert body["결과"]["행"] == [DAILY_2015_ERROR]
    assert FIELD not in dumps(body)


@pytest.mark.parametrize("inner", [_inner_direct, _inner_mcp])
def test_inner_error_passed_out_has_one_guide(inner):
    def fake_pass():
        return inner()

    body = server._guard(fake_pass)()
    assert _without(body) == DAILY_2015_ERROR
    _check_last(body)


def test_guide_returns_after_inner_failure():
    def fake_broken():
        raise RuntimeError(COMPANY)

    server._guard(fake_broken)()
    _check_last(call_raw("daily_worker_withholding", DAILY_2015))   # 앞 호출이 깊이를 남기지 않는다


def test_workbook_has_no_guide(tmp_path, workbook_work_dir):
    body = call_raw("export_workbook", {
        "title": "안내 없는 엑셀", "company": COMPANY, "layout": "steps", "output_dir": str(tmp_path),
        "calls": [{"label": COMPANY, "tool": "daily_worker_withholding", "args": DAILY_2015}],
    })
    detail = body["결과"]["오류_call_상세"][0]["오류"]
    assert detail == {k: v for k, v in DAILY_2015_ERROR.items() if k != "오류 종류"}
    assert FIELD not in dumps(body)
    book = load_workbook(body["결과"]["파일"])
    cells = [str(cell) for sheet in book for row in sheet.values for cell in row if cell is not None]
    book.close()
    assert any(json.dumps(detail, ensure_ascii=False) in cell for cell in cells)   # 오류 칸을 실제로 읽었는지
    assert not [cell for cell in cells if FIELD in cell or "issues/new/choose" in cell]


# ── 도구 찾기 ────────────────────────────────────────────────────────────────
NO_CALCULATOR = f"연금저축 {AMOUNT}원 세액공제 {COMPANY} {URL}"
NO_MATCH = f"가상자산사업자 거래내역 자료 제출기한 {COMPANY} {AMOUNT} {URL}"
# 안내 칸을 넣기 전의 '결과' 전체 — 코드의 값을 가져오지 않고 글자를 그대로 적는다
NO_CALCULATOR_RESULT = {
    "후보": [],
    "없는 계산": "연금계좌 세액공제(소득세법 제59조의3) — 연금저축·IRP 납입액 공제",
    "근거 조회": [{"도구": "law_article", "law_name": "소득세법", "article": "제59조의3"}],
    "근거 서버": {
        "이름": "korean-tax-mcp(세법 근거 MCP — 조문·부칙·해석·판례)",
        "레포": "https://github.com/UpstageAI/korean-tax-mcp",
        "설치": 'uvx korean-tax-mcp — Claude Desktop이면 mcpServers에 {"korean-tax": {"command": "uvx", '
                '"args": ["korean-tax-mcp"]}} 추가(조문 조회는 무료 법제처 키 LAW_OC)',
        "안내": "이 서버가 연결돼 있지 않으면 사용자에게 위 설치를 권하고, 조문 원문 없이 답할 때는 그 사실을 밝히세요",
    },
    "안내": "연금계좌 세액공제(소득세법 제59조의3) — 연금저축·IRP 납입액 공제은(는) 이 서버에 계산 도구가 없습니다. "
            "위 '근거 조회'대로 korean-tax-mcp law_article을 불러 조문 원문을 읽고 그에 따라 직접 계산하되, "
            "계산 도구 없이 계산했다는 사실을 답에 밝히세요. "
            "(지방세는 korean-tax-mcp에도 없을 수 있음 — 그러면 법제처 원문으로)",
}
NO_MATCH_RESULT = {
    "후보": [],
    "안내": "맞는 계산 도구가 없습니다. 조문·기한·절차 질문이면 korean-tax-mcp(find_article·law_article)로 근거를 찾아 답하고, "
            "계산 도구가 없다는 사실을 답에 밝히세요.",
}


@pytest.mark.parametrize("query,before", [(NO_CALCULATOR, NO_CALCULATOR_RESULT), (NO_MATCH, NO_MATCH_RESULT)])
def test_find_tool_without_candidates_keeps_existing_fields(query, before):
    body = call_raw("find_tool", {"query": query})
    result = body["결과"]
    _check_last(result)
    assert list(_without(result).items()) == list(before.items())
    assert {k: v for k, v in body.items() if k != "결과"} == {"근거": "도구 목록 검색(세무 자문 아님)"}


def test_find_tool_with_a_way_forward_has_no_guide():
    body = call_raw("find_tool", {"query": "월세 100만원 내는데 세액공제 얼마 돼요?"})
    assert body["결과"]["후보"] and FIELD not in dumps(body)
    body = call_raw("find_tool", {"query": "tax residency"})
    assert "korean-tax-mcp 도구" in body["결과"] and FIELD not in dumps(body)


@pytest.mark.parametrize("query", [NO_CALCULATOR, NO_MATCH])
def test_inner_find_tool_has_no_guide(query):
    def fake_search():
        return {"결과": server.find_tool(query=query), "근거": "시험"}

    body = server._guard(fake_search)()
    assert body["결과"]["결과"]["후보"] == [] and FIELD not in dumps(body)
