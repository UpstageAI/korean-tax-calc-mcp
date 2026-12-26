"""법정서식 엑셀을 내보내고 통합 문서의 금액을 대조한다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
from typing import Annotated, Literal

from pydantic import Field

from ..result_en import english_result as _english_result
from ..tools_export import export_workbook_impl as _export_workbook_impl

from ._common import WRITES_FILE


def register(mcp, _guard, call_record, call_records):
    # ── export_workbook: 계산 근거 엑셀 내보내기(본문은 tools_export.py) ────────────────
    @mcp.tool(annotations=WRITES_FILE)
    @_guard
    def export_workbook(
        title: Annotated[str, Field(description="문서 제목 — 파일명 기본값")],
        calls: Annotated[list | str, Field(description="[{label, tool, args}] 1~30개 — JSON 문자열로 줘도 됨")],
        output_dir: Annotated[str, Field(description="내보낼 폴더 경로(기본: 현재 작업 폴더)")] = ".",
        filename: Annotated[str | None, Field(description="파일명 기본값(제목), 확장자 .xlsx 자동)")] = None,
        layout: Annotated[Literal["forms", "steps"], Field(description="'forms'(법정서식 틀 + 계산·입력가정·판단근거, 기본) 또는 'steps'(요약 + 계산 N)")] = "forms",
        company: Annotated[str, Field(description="법인명 또는 상호·성명(개인 세목) — 서식 머리에 표시, 기본 빈 문자열")] = "",
        period: Annotated[str, Field(description="사업연도 표기(예 '2025.01.01 ~ 2025.12.31', 기본 빈 문자열)")] = "",
        biz_no: Annotated[str, Field(description="사업자등록번호(서식 머리에 표시, 기본 빈 문자열)")] = "",
        review_notes: Annotated[list | str | None, Field(description="요약 시트의 검토·확인 사항. [{항목, 내용}] 또는 문장 목록. lang='en'이면 영문으로 작성")] = None,
        lang: Annotated[Literal["ko", "en"], Field(description="표기 언어. en은 영문 라벨에 국문 병기, 근거 조문은 영문 인용")] = "ko",
        scenarios: Annotated[list | str | None, Field(description="시나리오 [{sheet, title, subtitle, heading, columns:[{call, heading}], notes:{줄 이름:메모}, summary_note}]. 한 블록은 같은 도구 호출을 열로 비교. call은 label 또는 1부터 세는 순번")] = None,
        sources: Annotated[list | str | None, Field(description="출처 [{call, arg, source, assumption, from_call, from_row, less}]. arg는 입력명, source는 문서·조문. 다른 호출 결과에서 온 값은 from_call·from_row와 선택 차감액 less로 연결")] = None,
        issues: Annotated[list | str | None, Field(description="쟁점 표 [{no, issue, finding, risk, action}]. 국문 키 번호·쟁점·발견·위험도·조치도 허용")] = None,
        detail: Annotated[Literal["compact", "forms", "full"] | None, Field(description="scenarios·sources·issues 사용 시 뒤 시트 구성. compact는 계산 상세, forms는 신고서 추가, full은 호출별 계산·입력·근거 전부")] = None,
        labels: Annotated[dict | str | None, Field(description="{원래 키·라벨: 표시할 글} 또는 같은 JSON 문자열. en은 국문을 병기하며 번역_없음의 라벨도 지정 가능")] = None,
        extra_sheets: Annotated[list | str | None, Field(description="별도 표 [{sheet, title, note, headers, rows, total?, formats?, source?}]. 칸은 숫자·글·날짜·수식·{from_call, from_row}. 머리글 A4, 데이터 A5부터. 수식은 같은 표의 A1 참조·기본 함수만. formats는 amount·number·percent·date·text·source")] = None,
        actions: Annotated[list | str | None, Field(description="요약 시트 조치·기한 [{action, due, owner, basis}]. 국문 키 조치·기한·담당·근거도 허용")] = None,
        key_figures: Annotated[list | str | None, Field(description="요약 표 [{label, call, row, highlight?, note?}] 또는 [{label, sheet, cell, highlight?, note?}]. 호출의 결과 줄 또는 extra_sheets의 셀을 지정. 생략하면 시나리오 권고 열(없으면 첫 열) 사용")] = None,
    ) -> dict:
        """Builds Korean statutory return forms (법정서식 · 별지 서식) as an Excel (.xlsx) file — the filing forms with fixed box numbers and wording, amounts as live formulas — saved in output_dir with its absolute path in result '파일'. Not needed for a general workings workbook: build that yourself and run verify_workbook on the saved file.
한국 법정서식(별지 서식) 엑셀을 만든다 — 칸 번호·문구가 정해진 신고 서식. 일반 계산 근거 통합 문서에는 쓰지 않아도 된다.
언제: 법정 신고서·세무조정 서식에 계산 결과를 채울 때.
입력: title, calls([{label, tool, args}]), output_dir·filename, layout, company·period·biz_no, review_notes.
lang — 'en' gives an English view for foreign readers. With lang='en', write review_notes in English. 미번역 라벨은 번역_없음에 표시한다.
선택: 표준 틀의 계산 근거가 필요할 때 scenarios·sources·issues·actions·key_figures·extra_sheets·labels(표기 치환)·detail을 쓴다.
자산별 같은 서식의 두 번째 시트는 (2), 신고서 한 부의 이전 호출 시트는 (호출 N)으로 구분한다.
Re-saving the file with openpyxl drops stored values. 파일을 다시 저장하면 계산값이 지워지므로 입력을 고쳐 재호출하거나 verify_workbook으로 채운다."""
        out = _export_workbook_impl(title, calls, output_dir, filename, layout, company, period, biz_no, review_notes, lang,
                                    scenarios, sources, issues, detail, labels, extra_sheets, actions, key_figures)
        return _english_result(out) if lang == "en" else out     # 0.59.1: lang='en'이면 결과 키·고정 문구도 영어

    # ── verify_workbook: 직접 만든 통합 문서의 금액 칸을 계산 도구 결과와 대조(본문은 workbook_verify.py) ────────
    @mcp.tool(annotations=WRITES_FILE)
    @_guard
    def verify_workbook(
        path: Annotated[str, Field(description="대조할 통합 문서(.xlsx)의 절대 경로 — 원본은 고치지 않음")],
        checks: Annotated[list | str | None, Field(description="대조 목록 0~200개 또는 JSON 문자열. {cell, call?, tool?, args?, key?, tolerance?, label?}. cell은 시트!칸 또는 정의된 이름. call은 호출_id, 대신 tool·args 가능. key 생략 시 호출의 숫자 중 일치값, cell만 주면 모든 기록에서 찾음. tolerance는 허용 차이(원, 기본 0)")] = None,
        annotate: Annotated[bool, Field(description="true(기본)면 대조 결과 시트('검산', lang='en'이면 'Tool check') 한 장을 붙인 사본을 저장. false면 대조 결과만 돌려줌")] = True,
        output_dir: Annotated[str | None, Field(description="사본을 저장할 폴더(기본: path와 같은 폴더)")] = None,
        filename: Annotated[str | None, Field(description="사본 파일명(기본: 원본 이름 + '_verified', 확장자 .xlsx 자동). 같은 이름이 있으면 ' (2)'를 붙임")] = None,
        lang: Annotated[Literal["ko", "en"], Field(description="검산 시트 언어. en은 국문을 병기하고 조문을 영문 인용. 미번역 키는 국문 유지")] = "ko",
        labels: Annotated[dict | str | None, Field(description="결과 키·근거 표기 {원래 글: 표시할 글} 또는 JSON 문자열. 번역_없음 항목도 지정 가능")] = None,
        auto: Annotated[bool, Field(description="checks 외 금액 칸을 호출 기록의 값과 자동 대조. 같은 숫자가 우연히 일치할 수 있음")] = False,
    ) -> dict:
        """After saving an Excel workbook (.xlsx file or spreadsheet — workings or a report) you built yourself, call this tool (직접 만든 엑셀 검산).
    직접 만든 Excel을 저장한 뒤 이 도구를 부른다 — 금액 칸을 계산 도구 결과와 대조해 검산 시트 한 장을 붙인다.
    언제: 직접 만든 계산 근거 엑셀의 금액을 검산하거나 다시 저장한 법정서식의 계산값을 채울 때.
    입력: path와 checks에 {cell, call: 호출_id} 또는 {cell, tool, args}를 넣는다. auto는 값 일치만 찾으므로 중요한 칸은 call로 지정한다.
    annotate로 사본 작성, output_dir·filename으로 위치, lang·labels로 표기를 정한다. 대조하지 않은 금액은 사용자에게 밝힌다."""
        from ..workbook_verify import verify_workbook_impl
        out = verify_workbook_impl(path, checks, annotate, output_dir, filename, lang, labels, auto, log=(call_record, call_records))
        return _english_result(out) if lang == "en" else out     # 0.59.1: lang='en'이면 결과 키·고정 문구도 영어
