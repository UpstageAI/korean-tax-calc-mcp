"""인적공제와 비거주자 원천징수에서 사용하는 소득 항목 규칙 및 쟁점 자료를 읽는다."""

import json
import os
from numbers import Number

from ..rate_table import select_rate


def income_value(name, at):
    """적용되는 행의 값. 해당 기간 밖이면 None."""
    if isinstance(at, Number) and not isinstance(at, int) and at == int(at):
        at = int(at)
    row = select_rate(name, at)
    return row.value if row is not None else None


def _read_data(filename):
    engine_dir = os.path.dirname(os.path.dirname(__file__))
    path = os.path.join(engine_dir, "..", "data", filename)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _load_income_rules():
    """personal_income_rules.json 로드. 항목형 소득 입력 처리 규칙."""
    return _read_data("personal_income_rules.json")


# 쟁점 데이터는 korean_tax_calc_mcp/data/issues.json에서 읽음 (SPEC r1d §1 — 하드코딩 금지)
def _load_issues():
    return _read_data("issues.json")
