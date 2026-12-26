"""소득세·원천세 계산(2016~2026 귀속 연도표, 기본 2025 귀속) — 국세청 연말정산·중소기업 취업자 감면 안내 예시로 검증. 작성 Mia(윤승미)
플레이북: knowledge/14_소득세_원천세_연말정산_조사포인트.md. 2026 귀속 변경분은 표 추가 후 적용.

새 계산은 income/에서 해당 주제의 파일에 넣는다.
rates.py 기본세율·근로소득, items.py 가족 소득 항목, _data.py 규칙 자료 읽기
withholding.py 원천징수·가산세, nonresident.py 비거주자 원천징수, retirement.py 퇴직소득·상여 재정산
personal.py 인적공제, special.py 특별세액공제, pension.py 연금소득, child.py 자녀세액공제
cards.py 신용카드 소득공제, rental.py 상가 임대소득
"""
from calendar import monthrange  # noqa: F401
from datetime import date  # noqa: F401
from fractions import Fraction  # noqa: F401
import json  # noqa: F401
import math  # noqa: F401
import os  # noqa: F401

from .. import vocab  # noqa: F401
from . import inputs as _chk  # noqa: F401
from .calc_deadline import period_last_day  # noqa: F401
from .errors import NoYearTable  # noqa: F401
from .exact import exact as _x, floor_won as _floor, round_won as _round, tier  # noqa: F401
from .inputs import supported_year  # noqa: F401
from .periods import months_elapsed_counting_first_day as _civil_months_elapsed  # noqa: F401

from .income._data import _load_income_rules, _load_issues  # noqa: F401
from .income.cards import (  # noqa: F401
    _CARD_YEAR_RULES, CARD_YEAR_MAX, CARD_TRANSIT_UNTIL, CARD_VERIFIED_2027, _CARD_PERIODS,
    _CARD_CULTURE_START, _CARD_EXCLUDED, _CARD_SPECIAL, _CARD_MILLION, _card_error,
    _card_item_bucket, credit_card_deduction,
)
from .income.child import (  # noqa: F401
    CHILD_CREDIT_YEARS, CHILD_BIRTH_CREDIT_UNTIL, _CHILD_REL, _ORDER_WORDS, _child_basic_amounts,
    _child_basic_amount, _child_age_rule, child_tax_credit,
)
from .income.items import _process_income_items  # noqa: F401
from .income.nonresident import (  # noqa: F401
    DOMESTIC_WH_RATES, DOMESTIC_WH_BASIS, DOMESTIC_WH_BASIS_OLD, TREATY_COVERS_LOCAL_TAX,
    _TREATY_COUNTRY_ALIAS, treaty_covers_local_tax, _match, nonresident_withholding,
)
from .income.pension import PENSION_YEAR_MAX, pension_income, _pension_deduction  # noqa: F401
from .income.personal import (  # noqa: F401
    ALLOWED_RELATIONS, RELATION_SYNONYMS, DEPENDENT_INCOME_LIMITS_FROM_2027,
    dependent_income_limits, personal_deduction,
)
from .income.rates import (  # noqa: F401
    _R2016, _R2017, _R2018, _R2021, _R2023, RATES, _y, _tier, _NoYear, _NOYEAR, earned_deduction,
    income_tax, income_tax_expr, earned_tax_credit, sme_youth_reduction,
)
from .income.rental import (  # noqa: F401
    INCOME_DEEMED_RENT_RATE, _rental_money, _rental_ratio, _rental_dates, _rental_prepaid,
    _rental_deposit, _rental_overlap, _rental_area_ratio, _commercial_lease, _rental_output_number,
    commercial_rental_income,
)
from .income.retirement import (  # noqa: F401
    retirement_service_deduction, converted_pay_deduction, retirement_tax_steps,
    RETIREMENT_NEW_RULE_SHARE, retirement_tax_transition, retirement_tax, deemed_bonus_resettlement,
    _ceil_months, exec_retirement_limit, exec_retirement_excess, _EXEC_RETIREMENT_MULTIPLIERS,
    _EXEC_SERVICE_START, _EXEC_SPLIT_DATE, _EXEC_2019_END, _EXEC_2011_END, _EXEC_MONTH_FIELDS,
    _service_months_ceil, _exec_service_months, _exec_annual_pay, exec_retirement_limit_detail,
)
from .income.special import (  # noqa: F401
    PRESCHOOL_INSTITUTIONS, _KNOWN_KINDS, _validate_relations, _is_basic_dependent,
    _age_at_year_start, special_tax_credit,
)
from .income.withholding import (  # noqa: F401
    daily_worker_tax, withholding_late_penalty, WL_AMEND_DATE, WL_2027_DATE,
    withholding_late_penalty_full, payment_statement_penalty, WITHHOLDING_RATES,
    WITHHOLDING_ALIASES, WITHHOLDING_BUSINESS_3PCT, WITHHOLDING_BUSINESS_2PCT_FROM,
    WITHHOLDING_YEARS, withholding_kinds, withholding_rate, withholding_tax,
)
