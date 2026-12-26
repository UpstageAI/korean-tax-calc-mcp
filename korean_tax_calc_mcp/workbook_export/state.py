"""시트 작성과 저장 단계가 공유하는 한 통합 문서의 입력, 서식과 출력 목록."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

if TYPE_CHECKING:
    from ..workbook_i18n import Labels, Translator


@dataclass
class WorkbookState:
    wb: Workbook
    calls: list
    results: list[dict]
    bold: Font
    header_fill: PatternFill
    labels: Labels | None
    translator: Translator | None
    sheet_names: list[str] = field(default_factory=list)
    form_info: dict[str, str] = field(default_factory=dict)
    warnings: list[str | None] = field(default_factory=list)
