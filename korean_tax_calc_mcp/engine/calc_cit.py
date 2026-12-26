"""법인세 세무조정 계산 — 국세청 「법인세 신고안내」 계산 예시로 검증. 작성 Mia(윤승미)
한도·세율은 사업연도별 표(YEAR)에서 고른다(사실관계 시점의 법 적용). 표에 없는 연도는 법령 확인 후 추가.
플레이북: knowledge/07_법인세_신고안내_조사포인트.md

새 계산은 cit/ 아래 해당 주제 파일에 둔다.
세율·연도표는 rates, 기업업무추진비·증빙은 entertainment, 업무무관 이자는 nonbusiness_interest,
감가상각·승용차는 depreciation, 최저한세는 minimum_tax, 과소자본은 thin_cap에서 관리한다.
국외 세액공제·배당·파견 인건비는 foreign_credit·foreign_dividends·expat_payroll,
국내 수입배당은 dividends, 보조금 충당금은 grant_reserves, 재고평가는 inventory,
기부금·결손금 등 소득·세액 조정은 deductions, 신고 의무는 filing에 둔다.
"""
import math  # noqa: F401
import re  # noqa: F401
from datetime import date, timedelta  # noqa: F401
from fractions import Fraction  # noqa: F401
from .calc import won  # noqa: F401
from . import calc_deadline as _DLN  # noqa: F401
from .errors import NoYearTable  # noqa: F401
from .exact import exact as _x, floor_won as _floor, round_won as _round, trunc_won, tier  # noqa: F401
from .periods import month_end_months_later, same_day_months_later  # noqa: F401

from .cit.deductions import (  # noqa: F401
    pension, bad_debt_allowance, donation, loss_limit_ratio, late_payment_penalty,
    accounting_correction_credit,
)
from .cit.depreciation import (  # noqa: F401
    depreciation, depreciation_recover, CAR_CAP_NEW_FROM, CAR_CAP_NEW, car_depreciation_cap,
    business_car, _PRODUCTION_METHODS, _RATE_DEPRECIATION_METHODS, _DEPRECIATION_METHODS,
    _LIFE_CHANGE_LIMITS, _MINE_REMAINING_UNITS_FROM, _depreciation_error,
    _depreciation_changes, _changed_depreciation_base, _production_quantity,
    _production_depreciation, depreciation_adjustment, reverse_deemed_repair,
)
from .cit.dividends import (  # noqa: F401
    _date_key, _within_3m_cutoff, _calc_ownership_ratio, _EXCLUSION_FROM,
    _is_exclusion_applicable, _get_integrated_exclusion_rate,
    _get_general_exclusion_rate_2019_2022, _get_general_exclusion_rate_2016_2018,
    _get_holding_exclusion_rate_2019_2022, _get_holding_exclusion_rate_2016_2018,
    _check_subsidiary, _build_rule_text, dividend_received_deduction,
)
from .cit.entertainment import (  # noqa: F401
    ent_term, _MARKET_BY_FILING, _ONNURI_FROM, market_regime, entertain, receipt_disallowed,
    QUALIFIED, CARDLIKE, receipt_check,
)
from .cit.expat_payroll import (  # noqa: F401
    _국조_정상가격_조문, expat_cost_recharge, _파견인건비_특례_시대, _파견인건비_특례,
)
from .cit.filing import (  # noqa: F401
    corporate_filing_obligations,
)
from .cit.foreign_credit import (  # noqa: F401
    foreign_tax_credit,
)
from .cit.foreign_dividends import (  # noqa: F401
    foreign_subsidiary_dividend,
)
from .cit.grant_reserves import (  # noqa: F401
    asset_grant_reserve,
)
from .cit.inventory import (  # noqa: F401
    _METHOD_LITERALS, _CATEGORY_LITERALS, _date_sub_months, _date_add_months_last,
    inventory_valuation_adjustment,
)
from .cit.minimum_tax import (  # noqa: F401
    min_tax, apply_min_tax, _load_code_table, _MINTAX_NOT_SUBJECT_TO_2019,
    _MINTAX_ALL_SUBJECT_TO_2019, MINTAX_2027_NEWLY_SUBJECT, MINTAX_2027_UNSETTLED,
    _code_table_for_year, _min_tax_rate, _min_tax_amount, _top_rate_for_base,
    _min_tax_top_rate, _exclude_order_codegen, min_tax_adjust,
)
from .cit.nonbusiness_interest import (  # noqa: F401
    jeoksu, nonbusiness_interest, _NB_RULE_7_2_FROM, _NB_LOAN_KIND, _NB_TARGETS, _NB_REASONS,
    _nb_d, _nb_jeoksu, _nb_ledger, _nb_moves, _nb_advance, _NB_EMPLOYEE_ONLY, _nb_related,
    nonbusiness_interest_judge, deemed_interest_check,
)
from .cit.rates import (  # noqa: F401
    _T_OLD, _T_25, _T_24, _T_26, _REV_OLD, _REV_NEW, _REV_2020, _MIN_TAX, _year, YEAR, _tier,
    months_in, corp_tax, CORP_DEEMED_RENT_RATE, CORP_DEEMED_RENT_MIDYEAR, require_year,
)
from .cit.thin_cap import (  # noqa: F401
    thin_cap_basis, thin_capitalization, THIN_CAP_KINDS, thin_cap_loans_basis,
    thin_cap_order_note, thin_capitalization_loans,
)
