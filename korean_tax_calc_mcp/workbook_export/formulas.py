"""계산 시트와 서식 입력 시트가 공유하는 엑셀 수식의 식별자와 정의된 이름 규칙."""

import re as _re

from openpyxl.workbook.defined_name import DefinedName


_NAME_RE = _re.compile(r"[가-힣A-Za-z][가-힣A-Za-z0-9_]*")

_FUNCTIONS = frozenset({"MIN", "MAX", "IF", "ROUNDDOWN", "TRUE", "FALSE"})

_CELL_A1_RE = _re.compile(r"^[A-Za-z]{1,3}[0-9]+$")
_CELL_R1C1_RE = _re.compile(r"^[RrCc]$|^[Rr][0-9]*[Cc][0-9]*$")
_VALID_START_RE = _re.compile(r"^[가-힣A-Za-z_]$")
_SANITIZE_CHAIN = _re.compile(r"[^가-힣A-Za-z0-9_.]+")


def _sanitize_dname(raw: str, *, wb) -> str:
    """Excel 정의 이름 규칙에 맞게 이름 문자열을 정제한다.

    - 허용 문자(한글·영문·숫자·밑줄·마침표)만 남기고 나머지는 '_'로 치환.
    - 연속 '_'를 하나로 압축, 끝 '_' 제거.
    - 첫 글자가 한글·영문·밑줄이 아니면 앞에 '_'.
    - 셀 주소(A1, AB12, R, C, R1C1 등)로 읽히면 앞에 '_'.
    - 255자 초과 시 자름.
    - 이미 등록된 이름과 대소문자 무시로 겹치면 '_2', '_3'… 접미사.
    """
    s = _SANITIZE_CHAIN.sub("_", raw)
    s = _re.sub(r"_+", "_", s)
    s = s.rstrip("_")
    if not s:
        s = "_"
    if not _VALID_START_RE.match(s[0]):
        s = "_" + s
    if _CELL_A1_RE.match(s) or _CELL_R1C1_RE.match(s):
        s = "_" + s
    s = s[:255]
    key = s.lower()
    if key in wb.defined_names:
        base, ext = s, ""
        i = 2
        while f"{base}{ext}".lower() in wb.defined_names:
            ext = f"_{i}"
            i += 1
        s = f"{base}{ext}"
    return s


def _이름_치환(식: str, 이름_맵: dict[str, str]) -> str:
    """엑셀 수식 문법의 식에서 각 이름(식별자)을 정의 이름(호출N_이름)으로 치환한다.

    함수명(MIN/MAX/IF/ROUNDDOWN)과 TRUE/FALSE는 치환하지 않는다.
    괄호·쉼표·연산자·숫자는 그대로 보존하며, Excel이 연산자 우선순위를 해석한다.
    """
    tok: list[str] = []
    i, n = 0, len(식)
    while i < n:
        c = 식[i]
        if c in " \t":
            i += 1
            continue
        if c in "+-*/()":
            tok.append(c); i += 1; continue
        if c == ",":
            tok.append(","); i += 1; continue
        if c.isdigit() or (c == "." and i + 1 < n and 식[i + 1].isdigit()):
            j = i
            # 정수부
            while j < n and 식[j].isdigit():
                j += 1
            # 소수부
            if j < n and 식[j] == "." and j + 1 < n and 식[j + 1].isdigit():
                j += 1
                while j < n and 식[j].isdigit():
                    j += 1
            # 지수부: e/E 뒤에 숫자(또는 부호+숫자)가 있을 때만 포함
            if j < n and 식[j] in "eE":
                k = j + 1
                if k < n and 식[k] in "+-":
                    k += 1
                if k < n and 식[k].isdigit():
                    j = k
                    while j < n and 식[j].isdigit():
                        j += 1
                # e/E 뒤에 숫자(부호+숫자)가 없으면 거기서 숫자를 끝내고
                # e/E부터는 다음 반복에서 이름으로 읽는다
            tok.append(식[i:j]); i = j; continue
        m = _NAME_RE.match(식, i)
        if m:
            name = m.group(0)
            i = m.end()
            if name not in _FUNCTIONS:
                tok.append(이름_맵.get(name, name))
            else:
                tok.append(name)
        else:
            tok.append(c); i += 1
    return "".join(tok)


def define_row_name(wb, name, sheet, row):
    wb.defined_names[name] = DefinedName(name=name, attr_text=f"'{sheet}'!$B${row}")
