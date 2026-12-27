"""계산 방식·항목 종류에 따라 엔진에서 읽지 않을 수도 있는 날짜 입력.

거래처 이름이나 자유 문구에 날짜처럼 보이는 문자열이 올 수도 있어 실제 날짜 칸만 지정한다.
"""
from ..engine import errors
from ..engine.errors import input_error
from ..engine.inputs import impossible_date_issue, input_path_tree


# ValueError를 서버의 '입력 오류'로 돌려주는 도구.
_VALUE_ERROR_FIELDS = {
    "bundled_supply_split": ("appraisal_date",),
    "business_car_expense": ("fy_start", "fy_end"),
    "capital_gains_income": ("residence_end",),
    "deemed_interest": ("borrowings[].borrowed_on", "borrowings[].repaid_on"),
    "emigration_exit_tax_after_sale": ("deferral_applied_on", "paid_on", "holdings[].sale_date"),
    "entertainment_adjustment": ("ledger[].지출일",),
    "housing_rental_income": ("houses[].등록신청일", "houses[].단기에서_변경신고일"),
    "kinship_check": ("on",),
    "refund_claim_deadline": ("fiscal_year_end", "tax_base_date", "closed_on", "period"),
    "simplified_vat_return": ("filed_on", "business_start", "closed_on"),
    "stock_capital_gains_tax": ("acquisition_date",),
    "underreporting_penalty": ("amended_on",),
    "vat_bad_debt_credit": ("reason_date", "supply_date", "period"),
    "vat_simplified_taxpayer": ("filed_on",),
}

# 도구가 문제 목록으로 돌려주는 입력.
_PROBLEM_FIELDS = {
    "capital_gains_unfair_transaction": ("gift_date", "transfer_date"),
    "common_input_tax": ("common_asset_sales[].acquired_period",),
    "nonbusiness_interest_disallowance": tuple(
        f"{rows}[].{field}"
        for rows in ("advances", "deposits")
        for field in ("지급일", "일자", "회수일", "반환일", "movements[].일자", "movements[].date")
    ),
    "special_tax_credit": ("persons[].birth_date",),
    "tax_priority_distribution": (
        "claims[].기준일", "claims[].법정기일", "claims[].설정일", "claims[].압류일", "claims[].가압류일",
        "prior_owner.최초설정일", "prior_owner.체납[].법정기일",
    ),
    "tunnelling_gift": ("fiscal_year_start",),
    "tunnelling_gift_nts": ("fiscal_year_start",),
    "unlisted_stock_valuation": ("assets[].이자기산일",),
    "vat_input_tax_deduction": ("items[].공급시기", "items[].발급일", "items[].폐업일"),
    "vat_supply_timing": tuple(
        f"transactions[].{field}" for field in (
            "인도일", "이용가능일", "완료일", "선적일", "확정일", "반출일", "증여일", "수령일", "지급시기",
            "세금계산서_발급일", "대가[].약정일", "대가_지급_약정[].약정일", "세금계산서[].발급일", "세금계산서[].수령일", "세금계산서[].지급시기",
            "세금계산서.발급일", "세금계산서.수령일", "세금계산서.지급시기", "감가상각.취득일", "감가상각.공급일",
        )
    ),
}

DATE_FIELDS = {name: input_path_tree(paths) for name, paths in (_VALUE_ERROR_FIELDS | _PROBLEM_FIELDS).items()}


def calendar_input_error(tool, args, fields):
    issue = impossible_date_issue(args, fields)
    if issue:
        return input_error(issue) if tool in _PROBLEM_FIELDS else errors.error(f"입력 오류: {issue}")
    return None
