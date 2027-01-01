"""신용카드 소득공제 답에 붙이는 근거와 전제. 계산에 실제로 쓴 항·호·목만 고르고 금액은 바꾸지 않는다.

조문 위치는 data/rates/income_cards.json의 articles에 귀속연도별로 있다."""

from ._data import income_value

_ARTICLE = "조세특례제한법 제126조의2"
COMBINED_CAP_NOTE = (
    "소득공제 종합한도를 적용하기 전 금액입니다. 특별소득공제(보험료 제외), 주택청약종합저축 등 "
    "조세특례제한법 제132조의2제1항 각 호의 공제와 합해 연 2,500만원을 넘으면 넘는 금액은 공제되지 않아 "
    "최종 공제액이 줄어들 수 있습니다(신용카드 등 소득공제는 같은 항 제9호)."
)


def _row(item, place):
    return {"항목": item, "조문": _ARTICLE + place}


def _reduction_place(places, threshold, amounts, low_pay):
    """최저사용금액이 신용카드사용분, 30% 구분까지의 합계 중 어디에 드는지로 차감액의 목을 고른다."""
    credit = amounts["신용카드"]
    if threshold <= credit:
        return places[0]
    if threshold <= credit + amounts["직불현금"] + amounts.get("문화체육", 0):
        return places[1]
    return places[2 if low_pay else 3]


def _base_limit_place(places, gross_pay, children):
    """기본한도가 실린 자리. 자녀등이 있고 가산이 있는 해는 그 호, 아니면 총급여 구간의 자리."""
    low_pay = gross_pay <= 70_000_000
    if children and places["기본한도_자녀"]:
        return places["기본한도_자녀"][0 if low_pay else 1]
    return places["기본한도"][0 if low_pay else 1 if gross_pay <= 120_000_000 else 2]


def used_articles(year, gross_pay, amounts, rates, *, threshold, growth, children,
                  additional, special_addition, growth_addition):
    """계산에 쓴 조문 목록. 최저사용금액을 넘지 않으면 제1항에서 끝난다."""
    rows = [_row("최저사용금액(총급여액의 25%)", "제1항")]
    if sum(amounts.values()) <= threshold:
        return rows
    places = income_value("income_cards.articles", year)
    low_pay = gross_pay <= 70_000_000
    rows += [_row(f"{key} 공제율 {rates[key]}%", places["구분"][key.split("_", 1)[0]])
             for key, amount in amounts.items() if amount]
    if threshold:
        rows.append(_row("최저사용금액 차감액", _reduction_place(places["차감"], threshold, amounts, low_pay)))
    if growth:
        rows.append(_row("소비증가분 공제액", places["증가분"]))
    rows.append(_row("기본한도", _base_limit_place(places, gross_pay, children)))
    if additional and special_addition:
        rows.append(_row("추가한도", places["추가한도"]))
    if additional and growth_addition:
        rows.append(_row("추가한도(소비증가분)", places["추가한도_증가분"]))
    return rows


def no_children_note(year, gross_pay, base_limit):
    """자녀등 수를 넣지 않았을 때의 전제. 자녀등 가산이 없는 귀속연도는 None."""
    child = income_value("income_cards.child_limit", year)
    if not child:
        return None
    step = child["저급여" if gross_pay <= 70_000_000 else "그밖"]
    places = income_value("income_cards.articles", year)
    none, some = (_base_limit_place(places, gross_pay, n) for n in (0, 1))
    return (f"자녀등 수(eligible_children)를 넣지 않아 0명으로 계산했습니다. 기본한도는 0명 {base_limit:,}원({_ARTICLE}{none}), "
            f"1명 {base_limit + step:,}원, {child['자녀수']}명 이상 {base_limit + child['자녀수'] * step:,}원(같은 조 {some})입니다.")
