"""연금소득 도구의 과세 구분과 연금소득공제. 인적공제의 소득 항목 처리도 같은 공제를 쓴다."""

from .. import errors
from ..errors import input_error
from ..exact import floor_won as _floor
from ..inputs import numeric_bool_issue
from ..rate_table import rate_years
from ._data import income_value


# 연금소득금액 2027 귀속: 제20조의3·제14조제3항제9호·제47조의2·제64조의4·제40조와 시행령 제40조가 2027.1.1. 시행본에서 그대로
# (법률 제22151호 대조, 대조일 2026-12-24 — 제14조제3항은 제8호가목만 바뀜). 그래서 이 함수만 2027을 받는다.
PENSION_YEAR_MAX = rate_years("income.pension_threshold")[-1]


def pension_income(year, public_pension=0, private_pension=0,
                   retirement_source_pension=0, medical_withdrawal=0,
                   private_choice="분리", public_pension_detail=None):
    """연금소득금액 계산. 소득세법 제20조의3·제14조③9호·제47조의2·제64조의4·제40조.

    입력:
      year: 귀속연도(2016~2027)
      public_pension: 공적연금 과세분(2002년 이후 기여분 기준 금액). public_pension_detail 사용 시 0이어야 함.
      private_pension: 연금계좌 연금수령분 중 퇴직소득 재원·의료목적 인출 외
      retirement_source_pension: 퇴직소득 재원 연금수령 (항상 분리과세)
      medical_withdrawal: 의료목적·부득이한 사유 인출 (항상 분리과세)
      private_choice: "분리"|"종합" (기본 "분리")
      public_pension_detail: {수령액, 환산소득_2002이후, 환산소득_전체, 과세제외기여금?(기본 0)}.
        공적연금 과세분 = max(0, int(수령액 × 환산소득_2002이후 ÷ 환산소득_전체) − 과세제외기여금) (소득세법 시행령 제40조①, 국민연금 기준).
    결과: {"총연금액", "분리과세연금소득", "연금소득공제", "연금소득금액", 안내(선택), 근거}
    """
    if year not in rate_years("income.pension_threshold"):
        return input_error(f"year={year}은(는) 지원 범위(2016~{PENSION_YEAR_MAX}) 밖", kind=errors.year_kind(year))

    # public_pension_detail 처리
    if public_pension_detail is not None:
        if public_pension != 0:
            return input_error("public_pension과 public_pension_detail을 함께 입력할 수 없음 — 둘 중 하나만 사용")
        issue = numeric_bool_issue(public_pension_detail, ("수령액", "환산소득_2002이후", "환산소득_전체", "과세제외기여금"),
                                   "public_pension_detail")
        if issue:
            return input_error(issue)
        수령액 = int(public_pension_detail["수령액"])
        환산소득_2002이후 = int(public_pension_detail["환산소득_2002이후"])
        환산소득_전체 = int(public_pension_detail["환산소득_전체"])
        과세제외기여금 = int(public_pension_detail.get("과세제외기여금", 0))
        if 환산소득_전체 <= 0:
            return input_error("환산소득_전체 ≤ 0 불가능")
        if 환산소득_2002이후 > 환산소득_전체:
            return input_error("환산소득_2002이후 > 환산소득_전체 불가능")
        # 공적연금 과세분 = max(0, int(수령액 × 환산소득_2002이후 ÷ 환산소득_전체) − 과세제외기여금) (소득세법 시행령 제40조①)
        public_pension = max(0, int(수령액 * 환산소득_2002이후 / 환산소득_전체) - 과세제외기여금)

    # 분리과세 기준: 2023년 이하 12,000,000, 2024년 이상 15,000,000
    separate_threshold = income_value("income.pension_threshold", year)

    # 항상 분리과세연금소득: retirement_source_pension, medical_withdrawal
    always_separate = retirement_source_pension + medical_withdrawal

    # private_pension 처리
    included_private = 0
    private_separate = 0
    if private_pension > 0:
        if private_pension <= separate_threshold and private_choice == "분리":
            private_separate = private_pension
        else:
            included_private = private_pension

    # 총연금액 = public_pension + 포함된 private_pension
    총연금액 = public_pension + included_private

    # 분리과세연금소득 = 항상 분리 + 선택된 분리 private
    분리과세연금소득 = always_separate + private_separate

    # 연금소득공제(제47조의2)
    연금소득공제 = _pension_deduction(총연금액)

    연금소득금액 = 총연금액 - 연금소득공제

    # 안내: year ≥ 2023이고 총연금액에 private_pension이 포함되면
    안내 = None
    if income_value("income.pension_choice", year) and included_private > 0:
        안내 = f"사적연금 {included_private:,}원은 종합과세 대신 15% 분리 세액계산 선택 가능(제64조의4)"

    return {
        "결과": {
            "총연금액": 총연금액,
            "분리과세연금소득": 분리과세연금소득,
            "연금소득공제": 연금소득공제,
            "연금소득금액": 연금소득금액,
        },
        "안내": 안내,
        "근거": "소득세법 제20조의3·제14조③9호·제47조의2·제64조의4",
    }


def _pension_deduction(total_pension):
    """연금소득공제(제47조의2): 350만 이하 전액 / 700만 이하 350만+(초과분×40%) /
    1,400만 이하 490만+(초과분×20%) / 초과 630만+(초과분×10%), 최대 9,000,000,
    총연금액을 넘지 않음."""
    if total_pension <= 0:
        return 0
    if total_pension <= 3_500_000:
        ded = total_pension
    elif total_pension <= 7_000_000:
        ded = 3_500_000 + _floor(total_pension - 3_500_000, 0.40)
    elif total_pension <= 14_000_000:
        ded = 4_900_000 + _floor(total_pension - 7_000_000, 0.20)
    else:
        ded = 6_300_000 + _floor(total_pension - 14_000_000, 0.10)
    ded = int(ded)
    return min(ded, 9_000_000, total_pension)
