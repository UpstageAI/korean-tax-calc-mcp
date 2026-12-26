"""국세기본법 제47조의2(무신고가산세)·제48조제2항제2호(기한 후 신고 감면).
2026-12-24에 2017-01-01·2020-01-01·2026-10-02 시행본(제47조의2)과 2019-01-01·2020-01-01·2026-10-02 시행본(제48조) 원문을 대조했다.
2026-12-26에 2016.7.1.·2018.1.1. 시행본(제47조의2)과 2016.7.1.·2017.1.1.·2018.1.1. 시행본(제48조), 법률 제14382호(2016.12.20.) 부칙을 더 대조해
법정신고기한 2017-01-01 이후분을 계산하고, 같은 날 2014.7.2.(2014.12.31. 기준)·2015.1.1.·2016.1.1. 시행본과 법률 제12848호 부칙 제8조·제10조를 대조해
2015-01-01~2016-12-31분은 세목별 기준일로 신·구 규정을 골라 계산한다(TAX_TYPES).
- 제47조의2: 2016.7.1. 시행본부터 비율(20%·40%·60%, 수입금액 1만분의 7·14, 영세율과세표준 1천분의 5)이 같다.
  법률 제14382호(2017.1.1. 시행)는 제1항·제2항을 호로 나누고 '교육세법 제9조에 따른 신고 중 금융·보험업자의 신고'를 대상에 넣었다(전에는 교육세 신고 전부 제외).
  부칙 제3조: 제47조의2제1항 개정규정은 시행 이후 시작되는 과세기간에 대하여 신고하는 분부터 — 그 전에 시작한 과세기간분은 금액은 같고 교육세만 다르다.
  제6항(겹치면 큰 것 하나)의 상대 조문은 시행본마다 다르다(_overlap_note).
- 제48조제2항제2호: 2016.7.1.~2019.12.31. 시행본은 1개월 50%·6개월 20%로 같다.
  2019.12.31. 개정으로 '국제거래'가 '역외거래'로 바뀌었고(법률 제16841호 부칙 제7조 — 2020.1.1. 이후 거래분부터, engine.offshore_scope),
  제3항제1호(전자적 용역 공급자 제외)는 2020.12.22. 삭제됐다.
- 제48조제2항제2호: 2020-01-01 시행본부터 50%·30%·20%(1·3·6개월)이고 그 전(2019.12.31. 시행본)은 50%·20%(1·6개월)였다.
  법률 제16841호 부칙 제8조: 개정규정은 시행 전에 법정신고기한이 지난 경우로서 시행 이후 최초로 기한 후 신고하는 분에도 적용.
  부칙 제22조: 시행 전에 기한 후 신고한 분(그 뒤 다시 기한 후 신고하는 분 포함)은 종전 규정. → 기한 후 신고일로 가른다.
- 법률 제22143호(2026.12.22. 공포, 2027-01-01 시행): 제48조제2항제2호에 '1주일 이내 75%'(가목)가 생기고 나머지가 한 목씩 밀렸다
  (나목 1개월 50%·다목 3개월 30%·라목 6개월 20%). 부칙 제6조 — 시행 이후 기한 후 신고를 하는 경우부터 적용. 제47조의2는 그대로.
"""

from datetime import date, timedelta

from . import offshore_scope as OS
from .calc_deadline import after_months, effective_due, outside_note_for, span_end, span_outside_note
from .verified_note import after_verified_note

FIRST_DUE = date(2015, 1, 1)
SPLIT_UNTIL = date(2017, 1, 1)      # 법정신고기한 2015-01-01~2016-12-31은 세목별 기준일로 신·구 규정을 가른다(법률 제12848호 부칙 제10조)
# 법률 제12848호(2014.12.23.) 부칙 제10조 — 제47조의2 개정규정의 세목별 적용 시기. 값: (개정규정이 적용되는 기준일의 첫날, 기준일 이름, 항)
# 2026-12-26 대조: 개정 전(2014.7.2. 시행본, 2014.12.31. 기준 조회)과 2015.1.1.·2016.1.1.·2016.7.1. 시행본.
TAX_TYPES = {
    "종합소득세": (date(2015, 1, 1), "과세기간 개시일", "제1항"),
    "법인세": (date(2015, 1, 1), "사업연도 개시일", "제1항"),
    "부가가치세": (date(2015, 1, 1), "과세기간 개시일", "제1항"),
    "양도소득세": (date(2015, 7, 1), "양도일", "제2항"),
    "퇴직소득세": (date(2015, 7, 1), "퇴직일", "제2항"),
    "청산소득_법인세": (date(2015, 7, 1), "해산·합병·분할일", "제3항"),
    "상속세": (date(2015, 7, 1), "상속개시일", "제4항"),
    "증여세": (date(2015, 7, 1), "증여일", "제4항"),
    "개별소비세등": (date(2015, 7, 1), "반출·출고·판매하거나 입장·유흥음식·영업행위를 한 날(개별소비세·교통·에너지·환경세·주세)", "제5항"),
    "증권거래세": (date(2015, 7, 1), "주권 등 양도일", "제6항"),
    "수입_부가가치세등": (date(2015, 7, 1), "수입신고일(수입 재화의 부가가치세·교통·에너지·환경세·개별소비세·주세)", "제9항"),
}
EXCLUSIONS_2015 = (   # 2015.1.1.·2016.1.1.·2016.7.1. 시행본(호 없음)
    "부가가치세법 제69조에 따라 납부의무가 면제되면 적용하지 않음(제47조의2제3항제2호)",
    "부가가치세법 제45조제3항 단서의 대손세액 상당 부분은 제외(제4항)",
    "예정신고·중간신고와 관련해 이미 가산세가 부과된 부분은 확정신고분에서 제외(제5항)",
    "소득세법 제81조제8항·제13항·제115조, 법인세법 제76조제1항 가산세와 겹치면 큰 금액 하나만(제6항, 2015.1.1. 시행본)",
    "교육세법·농어촌특별세법·종합부동산세법 신고는 대상이 아님(제1항 — 2016.12.31.까지의 시행본은 교육세 신고 전부 제외)",
)
OLD_EXCLUSIONS = (
    "소득세법 제114조 또는 상속세 및 증여세법 제76조에 따라 결정·경정하는 경우로서 추가로 납부할 세액(가산세 제외)이 없으면 적용하지 않음(구 제47조의2제3항제1호)",
    "부가가치세법 제69조에 따라 납부의무가 면제되면 적용하지 않음(구 제3항제2호)",
    "부가가치세법 제45조제3항 단서의 대손세액 상당 부분은 제외(구 제4항)",
    "예정신고·중간신고와 관련해 이미 가산세가 부과된 부분은 확정신고분에서 제외(구 제6항)",
    "소득세법 제81조제8항·제13항·제115조, 법인세법 제76조제1항 가산세와 겹치면 큰 금액 하나만(구 제7항)",
    "교육세법·농어촌특별세법·종합부동산세법 신고는 대상이 아님(구 제1항)",
    "기납부세액(구 제5항)은 국세기본법 시행령 제27조제1항의 세액(소득세법 제76조제3항 등 공제세액, 법인세법 제64조제1항 등 공제세액, 수시부과세액, 상속세 및 증여세법 제28조·제58조 공제 증여세액) — 넣은 값 그대로",
)
# 제48조제2항제2호의 50%·30%·20%는 2020-01-01 시행본부터 — 기한 후 신고일이 이 날 이후면 법정신고기한이 그 전이어도 적용(법률 제16841호 부칙 제8조),
# 그 전 신고는 종전 50%·20%(1·6개월, 부칙 제22조).
RELIEF_VERIFIED_FROM = date(2020, 1, 1)
LATE_RELIEF_2019 = ((1, 50, "가목"), (6, 20, "나목"))
E_SERVICE_EXCLUSION_UNTIL = date(2020, 12, 22)  # 제47조의2제3항제1호 삭제일
VERIFIED_ON = date(2026, 12, 24)
RATES = {"일반": (20, 7), "부정행위": (40, 14), "역외_부정행위": (60, 14)}  # (세액 대비 %, 수입금액 대비 1만분율)
LATE_RELIEF = ((1, 50, "가목"), (3, 30, "나목"), (6, 20, "다목"))
# 법률 제22143호 — 기한 후 신고일이 2027-01-01 이후인 경우(부칙 제6조). 첫 칸은 1주일.
RELIEF_2027_FROM = date(2027, 1, 1)
LATE_RELIEF_2027 = (("1주일", 75, "가목"), (1, 50, "나목"), (3, 30, "다목"), (6, 20, "라목"))


def late_relief_raw(due, filed_on):
    """기한 후 신고 감면 구간 [(달력으로 센 마지막 날, 감면율 %, 목)] — 신고일이 2027-01-01 이후면 개정 구간."""
    table = LATE_RELIEF_2027 if filed_on >= RELIEF_2027_FROM else LATE_RELIEF if filed_on >= RELIEF_VERIFIED_FROM else LATE_RELIEF_2019
    return [(due + timedelta(days=7) if span == "1주일" else after_months(due, span), rate, item) for span, rate, item in table]


def late_relief_table(due, filed_on):
    """기한 후 신고 감면 구간 [(그 구간의 마지막 날, 감면율 %, 목)] — 말일이 토요일·공휴일이면 그 다음 날(국세기본법 제4조·민법 제161조)."""
    return [(span_end(last)[0], rate, item) for last, rate, item in late_relief_raw(due, filed_on)]
EXCLUSIONS = (
    "부가가치세법 제69조에 따라 납부의무가 면제되면 적용하지 않음(제47조의2제3항제2호)",
    "부가가치세법 제45조제3항 단서의 대손세액 상당 부분은 제외(제4항)",
    "예정신고·중간신고와 관련해 이미 가산세가 부과된 부분은 확정신고분에서 제외(제5항)",
    "소득세법 제81조의5·제115조, 법인세법 제75조의3 가산세와 겹치면 큰 금액 하나만(제6항)",
    "교육세법 제9조 신고 중 금융·보험업자가 아닌 자의 신고, 농어촌특별세법·종합부동산세법 신고는 대상이 아님(제1항)",
)


def _overlap_note(due):
    """제6항 — 겹치면 큰 가산세 하나만. 상대 조문은 법정신고기한이 지날 때의 시행본으로(2017.1.1.·2018.1.1.·2019.1.1. 시행본 대조, 2020년부터는 EXCLUSIONS)."""
    if due < date(2018, 1, 1):
        return "소득세법 제81조제8항·제13항·제115조, 법인세법 제76조제1항 가산세와 겹치면 큰 금액 하나만(제6항, 2017.1.1. 시행본)"
    if due < date(2019, 1, 1):
        return "소득세법 제81조제8항·제115조, 법인세법 제76조제1항 가산세와 겹치면 큰 금액 하나만(제6항, 2018.1.1. 시행본)"
    if due < date(2020, 1, 1):
        return "소득세법 제81조제8항·제115조, 법인세법 제75조의3 가산세와 겹치면 큰 금액 하나만(제6항, 2019.1.1. 시행본)"
    return EXCLUSIONS[3]


def _limits(due, rule="2017"):
    if rule == "old":
        return list(OLD_EXCLUSIONS)
    if rule == "2015":
        return list(EXCLUSIONS_2015)
    out = list(EXCLUSIONS)
    if isinstance(due, date):
        out[3] = _overlap_note(due)
        if due < date(2019, 1, 1):
            out[4] = ("교육세법 제9조 신고 중 금융·보험업자가 아닌 자의 신고, 농어촌특별세법·종합부동산세법 신고는 대상이 아님(제1항). "
                      "2016.12.31. 이전에 시작한 과세기간분이면 교육세법 신고는 모두 대상이 아님(구 제47조의2제1항, 법률 제14382호 부칙 제3조)")
    return out


def _won(name, value, problems, required=True):
    if value is None:
        if required:
            problems.append(f"{name}: 값이 필요합니다(원 단위 정수).")
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        problems.append(f"{name}: 0 이상의 원 단위 정수로 입력하세요.")
        return 0
    return value


def _rule(due, tax_type, event_on, problems):
    """법정신고기한 2015~2016년분의 적용 규정 — ('2015' 개정규정 | 'old' 구 규정 | None, 판단 dict). 2017년 이후는 ('2017', None)."""
    if not isinstance(due, date) or due >= SPLIT_UNTIL or due < FIRST_DUE:
        if tax_type is not None or event_on is not None:
            problems.append("tax_type·event_on은 법정신고기한 2015-01-01~2016-12-31일 때만 넣습니다(그때만 세목별로 신·구 규정이 갈림).")
        return "2017", None
    if tax_type not in TAX_TYPES:
        problems.append("tax_type: 법정신고기한이 2015-01-01~2016-12-31이면 세목이 필요합니다 — " + " | ".join(TAX_TYPES)
                        + " (교육세·농어촌특별세·종합부동산세 신고는 이때 무신고가산세 대상이 아님)")
        return None, None
    start, what, para = TAX_TYPES[tax_type]
    if not isinstance(event_on, date):
        problems.append(f"event_on: {tax_type}의 기준일({what}, YYYY-MM-DD)이 필요합니다 — 법률 제12848호 부칙 제10조{para}")
        return None, None
    if event_on > due:
        problems.append("event_on: 기준일이 법정신고기한보다 늦습니다.")
        return None, None
    new_rule = event_on >= start
    j = {"항목": "적용 규정(법정신고기한 2015~2016년분)",
         "결론": (f"{tax_type} — {what} {event_on.isoformat()}이 {start.isoformat()} 이후라 2015.1.1. 시행 개정규정(무신고납부세액 기준)"
                if new_rule else
                f"{tax_type} — {what} {event_on.isoformat()}이 {start.isoformat()} 전이라 구 제47조의2(2014.7.2. 시행본: 산출세액등에서 기납부세액을 뺀 금액 기준, 부정행위 40%, 60% 없음)"),
         "근거": f"법률 제12848호 부칙 제10조{para}"}
    return ("2015" if new_rule else "old"), j


def nofiling_penalty(*, unfiled_tax, due, kind="일반", books_or_corporation=False, revenue=None,
                     zero_rated_base=None, late_filed_on=None, foreknown=False, traded_on=None, offshore_kind=None,
                     tax_type=None, event_on=None, old_computed_tax=None, old_prepaid_tax=None, old_prepaid_revenue=None):
    """역외거래 부정행위(kind='역외_부정행위')는 거래일·거래 종류로 60%인지 먼저 가른다 — 2019.12.31.까지 거래분은 국제거래만 60%
    (법률 제16841호 부칙 제7조, engine.offshore_scope). 갈리지 않으면 두 금액을 함께 낸다.
    법정신고기한 2015-01-01~2016-12-31이면 tax_type·event_on으로 법률 제12848호 부칙 제10조의 신·구 규정을 가른다."""
    offshore = kind == "역외_부정행위"
    problems = []
    rule, rule_j = _rule(due, tax_type, event_on, problems)
    if rule != "old" and any(v is not None for v in (old_computed_tax, old_prepaid_tax, old_prepaid_revenue)):
        problems.append("old_computed_tax·old_prepaid_tax·old_prepaid_revenue는 구 제47조의2가 적용될 때(법정신고기한 2015~2016년이고 기준일이 개정규정 적용 전)만 넣습니다.")
    if rule != "old":
        problems += OS.check_kind(offshore, offshore_kind)
        if traded_on is not None and not offshore:
            problems.append("traded_on(거래일)은 kind='역외_부정행위'일 때만")
        if traded_on is not None and not isinstance(traded_on, date):
            problems.append("traded_on: 거래일(YYYY-MM-DD)을 입력하세요.")
    if problems:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": problems}
    args = dict(unfiled_tax=unfiled_tax, due=due, books_or_corporation=books_or_corporation, revenue=revenue,
                zero_rated_base=zero_rated_base, late_filed_on=late_filed_on, foreknown=foreknown)
    if rule == "old":
        return _old_rule(kind=kind, rule_j=rule_j, old_computed_tax=old_computed_tax, old_prepaid_tax=old_prepaid_tax,
                         old_prepaid_revenue=old_prepaid_revenue, **args)
    if rule_j:
        args["rule"], args["pre_judgments"] = rule, [rule_j]
    if not offshore or not isinstance(due, date):
        return _nofiling(kind=kind, **args)
    rate, judgment = OS.penalty_offshore(offshore_kind, traded_on, due)
    if rule == "2015":                                  # 2016.12.31.까지의 시행본은 호가 없어 60%가 제2항 본문 괄호에 있음
        judgment = {**judgment, "근거": "국세기본법 제47조의2제2항 본문 괄호(2015.1.1. 시행본: 국제거래에서 발생한 부정행위는 100분의 60), 법률 제12848호 부칙 제10조, 법률 제16841호 부칙 제7조"}
    if rate is None:
        a, b = _nofiling(kind="역외_부정행위", **args), _nofiling(kind="부정행위", **args)
        if "error" in a or "error" in b:
            return a if "error" in a else b
        return OS.both(OS.CASE60, a, OS.CASE40, b, judgment)
    out = _nofiling(kind="역외_부정행위" if rate == 60 else "부정행위", **args)
    if "error" not in out:
        out["판단"] = [judgment] + (out.get("판단") or [])
        if "확인할 것" in judgment:
            out["확인할 것"] = judgment["확인할 것"]
    return out


def _old_rule(*, kind, rule_j, old_computed_tax, old_prepaid_tax, old_prepaid_revenue, unfiled_tax, revenue, **args):
    """구 제47조의2(2014.7.2. 시행본) — 산출세액등의 20%(부정행위 40%, 국제거래 60% 없음). 제5항: '제1항을 적용할 때' 기납부세액을 빼고
    수입금액에서 그 관련 수입금액을 뺀다 — 제2항(부정행위)에도 빼는지는 문언에 없어, 빼야 할 금액이 있으면 두 경우를 함께 낸다."""
    problems = []
    computed = _won("old_computed_tax", old_computed_tax, problems)
    prepaid = _won("old_prepaid_tax", old_prepaid_tax, problems, required=False)
    prepaid_rev = _won("old_prepaid_revenue", old_prepaid_revenue, problems, required=False)
    if prepaid > computed:
        problems.append("old_prepaid_tax: 기납부세액이 산출세액등보다 큽니다.")
    if prepaid_rev and not args.get("books_or_corporation"):
        problems.append("old_prepaid_revenue: 복식부기의무자·법인의 소득세·법인세 무신고(books_or_corporation=true)일 때만 넣습니다.")
    if prepaid_rev and isinstance(revenue, int) and prepaid_rev > revenue:
        problems.append("old_prepaid_revenue: 기납부세액 관련 수입금액이 수입금액보다 큽니다.")
    if problems:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": problems}
    js = [rule_j]
    if kind == "역외_부정행위":
        js.append({"항목": "역외 부정행위", "결론": "구 제47조의2제2항에는 국제거래 부정행위 60%가 없어 부정행위 40%로 계산",
                   "근거": "구 국세기본법 제47조의2제2항(2014.7.2. 시행본), 법률 제12848호 부칙 제10조"})
        kind = "부정행위"
    if args.get("late_filed_on") is not None:
        js.append({"항목": "기한 후 신고 감면", "결론": "2015.1.1. 이후 기한 후 신고분이라 개정 제48조제2항제2호(1개월 50%·6개월 20%)",
                   "근거": "법률 제12848호 부칙 제8조"})
    note_tax = (f"넣은 unfiled_tax {unfiled_tax:,}원은 쓰지 않음" if isinstance(unfiled_tax, int) and unfiled_tax else "unfiled_tax는 쓰지 않음") + \
               " — 구 규정은 산출세액등(old_computed_tax)에서 기납부세액(old_prepaid_tax)을 뺀 금액 기준"

    def run(deduct):
        base = computed - (prepaid if deduct else 0)
        rev = None if revenue is None else revenue - (prepaid_rev if deduct else 0)
        label = f"산출세액등 {computed:,}원" + (f" − 기납부세액 {prepaid:,}원" if deduct and prepaid else "")
        out = _nofiling(kind=kind, unfiled_tax=base, revenue=rev, rule="old", tax_label=label, pre_judgments=js,
                        rev_label=(f"수입금액 {revenue:,}원 − 기납부세액 관련 수입금액 {prepaid_rev:,}원" if deduct and prepaid_rev and revenue is not None else None),
                        cite_extra=("제5항" if deduct and (prepaid or prepaid_rev) else None), **args)
        if "error" not in out:
            out["주의"] = [note_tax] + out["주의"]
        return out

    if kind == "일반" or not (prepaid or prepaid_rev):
        return run(kind == "일반")
    a, b = run(True), run(False)
    if "error" in a or "error" in b:
        return a if "error" in a else b
    j = {"항목": "기납부세액(구 제5항)과 부정행위",
         "결론": "확인 필요 — 구 제47조의2제5항은 '제1항을 적용할 때' 기납부세액과 그 관련 수입금액을 뺀다고만 정해, 부정행위(제2항)에도 빼는지 문언에 없음. 두 금액을 함께 냄",
         "근거": "구 국세기본법 제47조의2제2항·제5항(2014.7.2. 시행본), 국세기본법 시행령 제27조(2014.11.19. 시행본)",
         "확인할 것": ["구 제47조의2제2항 부정행위 무신고가산세에 제5항(기납부세액 차감)을 적용하는지"]}
    return OS.both("제5항을 제2항에도 적용(기납부세액을 뺌)", a, "제5항 문언대로 제1항에만(빼지 않음)", b, j)


def _nofiling(*, unfiled_tax, due, kind="일반", books_or_corporation=False, revenue=None,
              zero_rated_base=None, late_filed_on=None, foreknown=False, rule="2017", pre_judgments=(),
              tax_label=None, rev_label=None, cite_extra=None):
    problems = []
    tax = _won("unfiled_tax", unfiled_tax, problems)
    if kind not in RATES:
        problems.append("kind: '일반', '부정행위', '역외_부정행위' 가운데 하나를 입력하세요.")
    if not isinstance(due, date):
        problems.append("due: 법정신고기한(YYYY-MM-DD)이 필요합니다.")
    elif due < FIRST_DUE:
        problems.append("due: 법정신고기한 2015-01-01 이후분만 계산합니다. 그 전은 당시 시행본과 부칙 적용례를 조문에서 확인하세요.")
    rev = _won("revenue", revenue, problems, required=bool(books_or_corporation))
    if revenue is not None and not books_or_corporation:
        problems.append("revenue: 복식부기의무자·법인의 소득세·법인세 무신고일 때만 입력합니다(books_or_corporation=true).")
    zero = _won("zero_rated_base", zero_rated_base, problems, required=False)
    if books_or_corporation and zero_rated_base is not None:
        problems.append("zero_rated_base: 부가가치세 무신고에만 입력합니다. 수입금액 기준(books_or_corporation)과 함께 쓸 수 없습니다.")
    if late_filed_on is not None and isinstance(due, date):
        if not isinstance(late_filed_on, date):
            problems.append("late_filed_on: 기한 후 신고일(YYYY-MM-DD)을 입력하세요.")
        elif late_filed_on <= due:
            problems.append("late_filed_on: 법정신고기한 다음 날 이후여야 합니다.")
        elif late_filed_on <= effective_due(due)[0]:
            problems.append(f"late_filed_on: {effective_due(due)[1]} — 그날까지 신고했으면 기한 안의 신고입니다."
                            + (f" {outside_note_for(due)}" if outside_note_for(due) else ""))
    if problems:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": problems}

    pct, per_10k = RATES[kind]
    by_tax = tax * pct // 100
    steps = [f"{tax_label or f'무신고납부세액 {tax:,}원'}" + (f" = {tax:,}원" if tax_label and '−' in tax_label else "") + f" × {pct}% = {by_tax:,}원"]
    hang = "제1항" if kind == "일반" else "제2항"          # 2016.12.31.까지의 시행본(개정 전·2015.1.1. 시행본)은 호 없이 제1항(일반)·제2항(부정행위)
    if rule == "2017":
        basis = ["국세기본법 제47조의2제1항제" + ("2호" if kind == "일반" else "1호")]
    else:
        basis = [("구 국세기본법 제47조의2" if rule == "old" else "국세기본법 제47조의2") + f"{hang} 본문"
                 + ("(2014.7.2. 시행본)" if rule == "old" else "(2015.1.1. 시행본)")]
    before = by_tax
    result = {"세액_기준_금액": by_tax, "적용_비율": f"{pct}%"}
    if books_or_corporation:
        by_revenue = rev * per_10k // 10_000
        before = max(by_tax, by_revenue)
        result["수입금액_기준_금액"] = by_revenue
        steps.append(f"{(rev_label + f' = {rev:,}원') if rev_label else f'수입금액 {rev:,}원'} × 1만분의 {per_10k} = {by_revenue:,}원 → 큰 금액 {before:,}원")
        basis.append("제2항제1호" + ("나목" if kind == "일반" else "가목") if rule == "2017" else f"{hang} 단서")
    elif zero_rated_base is not None:
        add = zero * 5 // 1_000
        before = by_tax + add
        result["영세율과세표준_가산액"] = add
        steps.append(f"영세율과세표준 {zero:,}원 × 1천분의 5 = {add:,}원 → 합계 {before:,}원")
        basis.append("제2항제2호" if rule == "2017" else f"{hang} 단서")
    if cite_extra:
        basis.append(cite_extra)

    penalty, notes, judgments = before, [], list(pre_judgments)
    if late_filed_on is not None:
        적용기한, 넘김 = effective_due(due)
        if 넘김:
            notes.append(넘김)
        if outside_note_for(due):
            notes.append(outside_note_for(due))
        if foreknown:
            judgments.append({"항목": "기한 후 신고 감면", "결론": "결정할 것을 미리 알고 낸 기한 후 신고로 입력되어 감면하지 않음",
                              "근거": "국세기본법 제48조제2항제2호"})
        else:
            if due < RELIEF_VERIFIED_FROM:
                judgments.append({"항목": "기한 후 신고 감면율", "결론": ("기한 후 신고일이 2020.1.1. 이후라 법정신고기한이 그 전이어도 개정 감면율(1·3·6개월 50%·30%·20%) — "
                                  "그 전에 이미 기한 후 신고한 분을 다시 신고한 것이면 종전 감면율(부칙 제22조 후단)") if late_filed_on >= RELIEF_VERIFIED_FROM
                                  else "기한 후 신고일이 2020.1.1. 전이라 종전 감면율(1개월 50%·6개월 20%)",
                                  "근거": "국세기본법 제48조제2항제2호, 법률 제16841호 부칙 " + ("제8조" if late_filed_on >= RELIEF_VERIFIED_FROM else "제22조")})
            for raw_last, rate, item in late_relief_raw(적용기한, late_filed_on):
                last_day, 말일_넘김 = span_end(raw_last)
                if late_filed_on <= last_day:
                    if 말일_넘김 and late_filed_on > raw_last:
                        notes.append(f"감면 구간({item})의 마지막 날 {말일_넘김}")
                    relief = before * rate // 100
                    penalty = before - relief
                    result.update({"감면전_가산세": before, "감면율": f"{rate}%", "감면액": relief})
                    steps.append(f"기한 후 신고 감면 {rate}%({item}) {relief:,}원 → {penalty:,}원")
                    basis.append(f"제48조제2항제2호{item}" + ("(법률 제22143호, 부칙 제6조)" if late_filed_on >= RELIEF_2027_FROM else ""))
                    break
            else:
                judgments.append({"항목": "기한 후 신고 감면", "결론": "법정신고기한이 지난 뒤 6개월을 넘겨 감면 없음",
                                  "근거": "국세기본법 제48조제2항제2호"})
            _밖 = span_outside_note([r for r, _, _ in late_relief_raw(적용기한, late_filed_on)], late_filed_on)
            if _밖:
                notes.append(_밖)
            if late_filed_on >= date(2018, 1, 1):    # 제3호라목은 2018.1.1. 시행본에서 생김(2017.1.1. 시행본에는 없음)
                notes.append("예정·중간신고 무신고분을 확정신고기한까지 기한 후 신고한 경우의 50% 감면(제48조제2항제3호라목)은 따로 계산하지 않음"
                             + ("(이 목은 2018.1.1. 시행본에서 생겼고, 그 전 법정신고기한분에 적용되는지는 대조하지 않음)" if due < date(2018, 1, 1) else ""))
    if not books_or_corporation and due < E_SERVICE_EXCLUSION_UNTIL and rule != "old":
        notes.append("부가가치세 무신고라면: 2020.12.22. 전에는 부가가치세법 제53조의2에 따라 전자적 용역을 공급하는 자의 부가가치세에 무신고가산세를 적용하지 않았음(당시 제47조의2제3항제1호)")
    if isinstance(due, date) and max(due, late_filed_on or due) > VERIFIED_ON:
        notes.append("법정신고기한·기한 후 신고일이 " + after_verified_note(
            VERIFIED_ON, f"{RELIEF_2027_FROM.isoformat()} 시행 법률 제22143호의 기한 후 신고 감면 개정은 반영"))
    result = {"가산세": penalty, **result}
    out = {"결과": result, "근거": ", ".join(basis), "계산": {"산식": steps},
           "한계": _limits(due, rule), "주의": notes + [
               ("산출세액등은 구 제47조의2제1항 각 호의 금액(소득세·법인세·상속세·증여세는 산출세액, 부가가치세는 납부세액, 개별소비세 등은 산출세액에서 공제·환급세액을 뺀 금액)" if rule == "old"
                else "무신고납부세액은 가산세와 이자 상당 가산액을 뺀, 그 신고로 납부해야 할 세액임"),
               "부정행위·역외거래 해당 여부와 복식부기의무자 여부는 입력한 대로 계산함(이 도구는 판정하지 않음)"]}
    if judgments:
        out["판단"] = judgments
    return out
