from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from korean_tax_calc_mcp.audit.agents import upstage


def test_page_count_rejected_before_enumeration(monkeypatch):
    pypdf = pytest.importorskip("pypdf")

    class OversizedReader:
        root_object = {"/Pages": {"/Count": 501}}

        @property
        def pages(self):
            pytest.fail("쪽수 검사를 통과하기 전에 페이지에 접근했습니다")

    monkeypatch.setattr(pypdf, "PdfReader", lambda stream: OversizedReader())
    with pytest.raises(ValueError, match="페이지 수 상한"):
        upstage._pdf_reader(b"%PDF-")


def test_actual_page_count_is_checked_with_underreported_metadata(monkeypatch):
    pypdf = pytest.importorskip("pypdf")
    reader = SimpleNamespace(root_object={"/Pages": {"/Count": 1}}, pages=[None] * 501)
    monkeypatch.setattr(pypdf, "PdfReader", lambda stream: reader)
    with pytest.raises(ValueError, match="페이지 수 상한"):
        upstage._pdf_reader(b"%PDF-")


def test_text_over_budget_stops_current_page_and_skips_remaining_pages():
    def extract(*, visitor_text):
        visitor_text("마지막")
        pytest.fail("글자 수를 초과한 페이지에서 추출을 계속했습니다")

    first = Mock()
    first.extract_text.return_value = "첫째"
    last = Mock()
    reader = SimpleNamespace(pages=[first, SimpleNamespace(extract_text=extract), last])
    with pytest.raises(ValueError, match="텍스트 길이 상한"):
        upstage._extract_pdf_text(reader, 5)
    last.extract_text.assert_not_called()


def test_exact_text_budget_does_not_request_next_page():
    def extract_first(*, visitor_text):
        visitor_text("첫째")
        return "첫째"

    def extract_second(*, visitor_text):
        visitor_text("둘")
        visitor_text("째")
        return "둘째"

    def pages():
        yield SimpleNamespace(extract_text=extract_first)
        yield SimpleNamespace(extract_text=extract_second)
        pytest.fail("글자 수 상한에 도달한 뒤 다음 페이지를 읽었습니다")

    # 두 페이지의 텍스트 4자와 페이지 사이 줄바꿈 1자가 예산을 채운다.
    assert upstage._extract_pdf_text(SimpleNamespace(pages=pages()), 5) == "첫째\n둘째"


def test_pdf_timeout_returns_korean_tool_error(monkeypatch):
    from korean_tax_calc_mcp.server import extract_relations

    def run(command, *, timeout, **kwargs):
        assert timeout == 0.25
        raise subprocess.TimeoutExpired(command, timeout)

    monkeypatch.delenv("UPSTAGE_API_KEY", raising=False)
    monkeypatch.setenv("KTCM_PDF_PARSE_TIMEOUT", "0.25")
    monkeypatch.setattr(upstage, "_pdf_data", lambda path: b"%PDF-")
    monkeypatch.setattr(upstage.subprocess, "run", run)

    result = extract_relations("sample.pdf")
    assert result["error"] == "PDF 파싱 시간 상한(0.25초)을 초과했습니다"


def test_small_pdf_keeps_original_text(monkeypatch):
    pypdf = pytest.importorskip("pypdf")
    fixtures = Path(__file__).resolve().parents[1] / "fixtures"
    monkeypatch.setenv("KTCM_WORK_DIR", str(fixtures))
    monkeypatch.delenv("KTCM_PDF_PARSE_TIMEOUT", raising=False)
    expected = pypdf.PdfReader(fixtures / "text_pdf.pdf").pages[0].extract_text()
    assert expected
    assert upstage.extract_text_local("text_pdf.pdf") == expected
