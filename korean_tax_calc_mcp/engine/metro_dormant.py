"""휴면법인 인수 후 비주택 취득. 인수일에는 영 제27조①②, 취득일에는 법 제13조②·영 제27조③을 대조한다."""
from datetime import date
from typing import NamedTuple

from .inputs import need
from .periods import period_end_excluding_first_day


EVENT = "휴면법인 인수"
_SHARE = "과점주주가 된 때 과점주주가 인수한 주식등의 비율"
_FIRST = "최초로 그 법인의 과점주주가 된 때"
_FIRST_DEFINED = _FIRST + "(지방세기본법 제46조제2호)"


class _Edition(NamedTuple):
    start: date
    takeover_rule: str


# 조문 전체의 글이 바뀐 시행일 순서. 각 행은 다음 행의 전날까지 적용한다.
# 제27조①의 여섯 유형과 ③의 '설립·설치·전입 이후 5년 이내'는 모든 판에서 같다. ③에 '인수'라는 말은 없고,
# 휴면법인 인수에 5년을 쓰는 것은 법 제13조②제1호가 '설립'에 휴면법인 인수를 포함하기 때문이다(검토 12/27).
_EDITIONS = (
    _Edition(date(2014, 1, 1), _SHARE),           # MST 149322
    _Edition(date(2014, 11, 19), _SHARE),         # MST 163340
    _Edition(date(2017, 1, 1), _SHARE),           # MST 190334
    _Edition(date(2017, 7, 26), _SHARE),          # MST 195649
    _Edition(date(2018, 1, 1), _FIRST),           # MST 200464 (2017.12.29. 공포)
    _Edition(date(2020, 1, 1), _FIRST),           # MST 213095
    _Edition(date(2023, 3, 14), _FIRST_DEFINED),  # MST 248737
)

# 지방세법 제13조와 시행령 제27조는 서로 다른 날 바뀔 수 있다.
_ACT_STARTS = (
    date(2014, 1, 1), date(2014, 11, 19), date(2016, 1, 1), date(2017, 1, 1),
    date(2017, 7, 26), date(2019, 1, 1), date(2020, 1, 1), date(2020, 8, 12),
    date(2023, 3, 14), date(2026, 1, 1), date(2026, 7, 1),
)


def _decree_at(on: date) -> _Edition:
    return next(row for row in reversed(_EDITIONS) if row.start <= on)


def judgment(facts: dict, acquired_on: date) -> dict:
    event_on = facts["event_on"]
    need(event_on is not None, "휴면법인 인수는 metro.event_on에 인수일을 넣으세요")
    need(acquired_on >= event_on, "휴면법인 인수는 인수 당일 또는 그 뒤 취득분만 계산합니다. 인수 전 취득은 직접 사용·추징 요건을 별도 확인하세요")
    need(facts["direct_office_use"] is None and facts["within_recapture_period"] is None,
         "휴면법인 인수 후 취득에는 direct_office_use·within_recapture_period를 생략하세요")
    need(event_on >= _EDITIONS[0].start, f"인수일 {event_on}의 지방세법 시행령 제27조 원문 필요")
    takeover = _decree_at(event_on)
    # 취득일의 지원 범위는 호출하는 일반 취득세 계산기의 adj_local.acquisition 표를 따른다.
    act_start = next(start for start in reversed(_ACT_STARTS) if start <= acquired_on)
    decree = _decree_at(acquired_on)
    dormant, shareholder = facts.get("dormant_basis"), facts.get("shareholder_event")
    need(dormant is not None and shareholder is not None, "휴면법인 인수는 metro.dormant_basis와 metro.shareholder_event의 호출자 확인값이 필요합니다")
    if dormant != "해당 없음" and shareholder == "다시 과점주주 성립" and takeover.takeover_rule != _SHARE:
        raise ValueError(f"인수일 기준은 ‘{takeover.takeover_rule}’입니다. 최초 성립 당시의 날짜와 휴면법인 해당 여부를 입력하세요")

    # 구 제27조②의 비율 적용 인수분은 지원하는 부동산 취득일에 이미 5년이 지나 비율 안분이 생기지 않는다.
    last = period_end_excluding_first_day(event_on, 5 * 12)
    applies = False
    if dormant == "해당 없음" or shareholder == "해당 없음":
        reason = "휴면법인 또는 과점주주 성립 요건을 충족하지 않음"
    elif not facts["property_in_metro"]:
        reason = "해당 대도시 밖의 부동산"
    elif facts["exempt_industry_direct_use"]:
        reason = "대도시 중과 제외 업종에 직접 사용할 목적으로 취득"
    elif acquired_on > last:
        reason = "인수 후 5년 경과"
    else:
        applies = True
        reason = "휴면법인 인수 후 5년 이내에 대도시 부동산 취득"
    return {
        "적용": applies, "사후 추징": False, "결론": reason,
        "인수 판단일": event_on.isoformat(), "취득일": acquired_on.isoformat(), "5년 말일": last.isoformat(),
        "인수 기준": takeover.takeover_rule,
        "호출자 확인값": {"휴면법인 유형": dormant, "과점주주 성립": shareholder,
                     "대도시 소재": facts["property_in_metro"], "제외 업종 직접 사용": facts["exempt_industry_direct_use"]},
        "대조 시행본": {"인수일 시행령 제27조제1항·제2항": takeover.start.isoformat(),
                    "취득일 지방세법 제13조제2항": act_start.isoformat(),
                    "취득일 시행령 제27조제3항": decree.start.isoformat()},
        "근거": "지방세법 제13조제2항제1호(설립에 휴면법인 인수 포함)·같은 항 단서, 지방세법 시행령 제26조·제27조제1항부터 제3항, 기간 계산 민법 제157조·제160조",
    }
