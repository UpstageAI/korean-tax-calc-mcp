"""중소기업 조세지원 계산 — 창업중소기업 세액감면, 중소기업 특별세액감면, 결손금 소급공제 환급. Claude 작성(2026-11-12).

창업중소기업 등 세액감면(조세특례제한법 제6조 — 2016~2026 각 시행본, 시행령 제5조, 시행규칙 제4조의2 대조):
  · 감면기간: 최초로 소득이 발생한 과세연도(사업 개시일부터 5년이 되는 날이 속하는 과세연도까지 소득이 없으면 그 과세연도)부터 5개 과세연도
  · 감면율(창업일 기준 — 법률 제14390호 부칙 제3조, 제15227호 부칙 제4조·제39조, 제15623호 부칙 제4조: 시행 전 창업은 종전 규정)
      2016년 창업: 수도권과밀억제권역 밖 50%
      2017년 창업: 수도권과밀억제권역 밖 50%, 청년창업은 처음 3개 과세연도 75%·다음 2개 과세연도 50%
      2018.5.29.~2025.12.31. 창업: 과밀억제권역 밖 청년 100%, 과밀억제권역 안 청년·밖 일반 50%
      2026.1.1. 이후 창업: 청년 — 수도권 밖·수도권 인구감소지역 100%, 수도권(과밀억제권역·인구감소지역 제외) 75%, 과밀억제권역 50%
                           일반 — 수도권 밖·수도권 인구감소지역 50%, 수도권(과밀억제권역·인구감소지역 제외) 25%
      2018.1.1.~5.28. 창업: 2018.1.1. 시행 제6조제1항(법률 제15227호, 부칙 제4조 — 시행 이후 창업분부터) — 감면율은 2017년 창업과 같음
                            (2018.2.9. 시행본 대조. 그 시행본의 신성장 서비스업 75% 특례(제5항)와 고용 증가 추가 감면(제6항)은 계산하지 않음)
  · 업종(제3항): 제조업(위탁제조 포함 — 국내 제조업체에 맡기고 직접 기획·자기 명의 제조·자기 책임 직접 판매. 2017.3.17. 전은 시행규칙 제2조제1항,
      그 뒤는 시행령 제5조제6항(2017.2.7. 신설)·시행규칙 제4조의2 — 요건 문언 같음. 2016년 창업 위탁제조는 서면-2017-소득-0523(2017.3.22.)),
      통신판매업은 2018.5.29. 이후 창업부터. 제3항 목록은 2020.1.1. 이후 창업분부터 개정 목록(법률 제16835호 부칙 제4조). 도매업·소매업은 대상이 아님
  · 청년창업: 창업 당시 15~29세(2018.5.29. 이후 창업은 15~34세 — 대통령령 제29116호 부칙 제2조)
  · 창업벤처중소기업(제2항): 창업 후 3년 안에 벤처기업 확인, 확인 후 최초 소득 과세연도부터 5개 과세연도 50%(제1항을 적용받으면 제외)
  · 감면세액 합계 한도 5억원(제13항): 2025.1.1. 이후 창업부터(법률 제20617호 부칙 제2조)
  · 최저한세(제132조제1항제4호): 제6조 감면은 대상. 100% 감면받는 과세연도는 제외
중소기업 특별세액감면(조세특례제한법 제7조 — 2016·2018·2020·2022·2024·2026 시행본, 시행령 제6조 대조):
  · 감면율: 소기업 도매업등(도매·소매·의료) 10%, 소기업 그 밖 업종 수도권 20%·수도권 밖 30%, 중기업 수도권 밖 도매업등 5%·그 밖 15%
    (중기업 수도권은 지식기반산업·일반 서적 출판업 등 시행본마다 다른 예외만 10% — 계산하지 않음). 본점이 수도권이면 모든 사업장을 수도권으로 봄
  · 한도(2018년부터): 1억원 − 상시근로자 감소 인원 × 500만원
  · 제6조 등과 같은 과세연도에 함께 적용할 수 있으면 하나만 선택(제127조제4항). 최저한세 대상
결손금 소급공제(법인세법 제72조 — 2016·2020·2021·2026 시행본, 시행령 제110조 대조):
  · 환급세액 = 직전 사업연도 산출세액 − (직전 과세표준 − 소급공제 결손금) × 직전 사업연도 세율, 한도 = 직전 산출세액 − 공제·감면세액
  · 중소기업만, 결손 사업연도와 직전 사업연도를 모두 기한 안에 신고한 경우"""
import math
import re
from datetime import date

from . import calc_cit as CC
from .rounding import num_text

YEAR_MIN, YEAR_MAX = 2016, 2026
REGIONS = ("수도권과밀억제권역", "수도권", "수도권 인구감소지역", "수도권 밖")
STARTUP_INDUSTRIES = ("제조업", "위탁제조", "통신판매업", "그 밖의 대상 업종", "도매업", "소매업")
_OEM_KEYS = {"domestic_maker": "국내(개성공업지구 포함) 제조업체에 맡겨 제조", "own_planning": "생산할 제품을 직접 기획(고안·디자인·견본 제작 등)",
             "own_name": "자기 명의로 제조", "own_sale": "제품을 인수해 자기 책임으로 직접 판매"}


def _d(s, name, 문제):
    try:
        return date.fromisoformat(s)
    except (TypeError, ValueError):
        문제.append(f"{name}={s!r} — YYYY-MM-DD")
        return None


def _won(v, name, 문제, allow_zero=True):
    if isinstance(v, bool) or not isinstance(v, int) or v < 0 or (v == 0 and not allow_zero):
        문제.append(f"{name} — 원 단위 {'0 이상' if allow_zero else '양의'} 정수")
        return False
    return True


def _startup_rate(founded, region, youth, k):
    """(감면율 또는 None, 근거 문구). k = 감면기간 중 몇 번째 과세연도(1~5)."""
    outside = region != "수도권과밀억제권역"
    if founded <= date(2016, 12, 31):
        return (0.5, "2016년 창업 — 수도권과밀억제권역 밖 50%") if outside else (None, "2016년 창업은 수도권과밀억제권역 밖에서 창업한 경우만 제1항 대상")
    if founded <= date(2018, 5, 28):      # 2018.1.1.~5.28. 창업: 2018.1.1. 시행 제6조제1항(법률 제15227호) — 율은 2017년 창업과 같음
        when = "2017년" if founded.year == 2017 else "2018.1.1.~5.28."
        if not outside:
            return None, f"{when} 창업은 수도권과밀억제권역 밖에서 창업한 경우만 제1항 대상"
        if youth:
            return (0.75, f"{when} 청년창업 — 처음 3개 과세연도 75%") if k <= 3 else (0.5, f"{when} 청년창업 — 4·5번째 과세연도 50%")
        return 0.5, f"{when} 창업 — 수도권과밀억제권역 밖 50%"
    if founded <= date(2025, 12, 31):
        if youth:
            return (1.0, "과밀억제권역 밖 청년창업 100%") if outside else (0.5, "과밀억제권역 안 청년창업 50%")
        return (0.5, "과밀억제권역 밖 창업 50%") if outside else (None, "2025.12.31. 이전에 수도권과밀억제권역 안에서 창업한 일반(청년이 아닌) 창업중소기업은 제1항에 감면율이 없음")
    far = region in ("수도권 밖", "수도권 인구감소지역")
    if youth:
        return (1.0, "수도권 밖·수도권 인구감소지역 청년창업 100%") if far else (0.75, "수도권(과밀억제권역·인구감소지역 제외) 청년창업 75%") if outside else (0.5, "과밀억제권역 청년창업 50%")
    return (0.5, "수도권 밖·수도권 인구감소지역 창업 50%") if far else (0.25, "수도권(과밀억제권역·인구감소지역 제외) 창업 25%") if outside else (None, "2026.1.1. 이후 수도권과밀억제권역 안에서 창업한 일반(청년이 아닌) 창업중소기업은 제1항에 감면율이 없음")


# 2027.1.1. 이후 창업: 법률 제22152호(2026.12.22. 공포, 2027.1.1. 시행)가 제6조를 전부 바꿨다(부칙 제40조제1항 — 시행 전 창업은 종전 규정).
# 새 제1항제2호의 감면율은 '지방우대권역 중 대통령령으로 정하는 1권역~4권역'별 25~100%인데, 그 권역을 정하는 규정을 시행령 2027.1.1. 시행본에서 찾지 못했다(ZONE_2027).
# 권역이 감면율을 정하므로 2027년 창업분은 계산하지 않고 사유를 알린다(값을 지어내지 않음).
# 조세특례제한법 시행령 2027.1.1. 시행본의 조문 450개(조 제목·본문)·별표 18개(서식 제외, 모두 글 있음)·부칙 284개를 2026-12-26에 훑었다: '지방우대' 글자 0건.
# 조 제목에 '권역'이 든 것은 제57조·제124조(수도권과밀억제권역), '인구감소'는 제68조의2뿐. 본문의 '권역'은 (제5조·제57조·제58조·제60조·제60조의2·제61조·제79조의3·제79조의8~10·제98조의3·제104조의21·제124조), '인구감소'는 제5조·제60조·제68조의2·제99조의4에 있다(낱말 쓰임은 조마다 읽지 않음). 별표에는 두 낱말 모두 없다.
ZONE_2027 = ("지방우대권역을 정하는 대통령령 규정을 조세특례제한법 시행령 2027.1.1. 시행본에서 찾지 못해 계산하지 않음 — 그 시행본의 조문 450개(조 제목·본문)·"
             "별표 18개·부칙 284개 어디에도 '지방우대'라는 글자가 없음(조회일 2026-12-26)")
_STARTUP_2027_FOUNDED = (
    "founded_on — 2016.1.1.~2026.12.31. 창업만 지원. 2027.1.1. 이후 창업은 조세특례제한법 제6조가 전부 개정되어(법률 제22152호, 2026.12.22. 공포) "
    "감면율이 지방우대권역 1~4권역별로 정해지는데(제1항제2호), " + ZONE_2027 + ". "
    "시행령 시행본에 권역 규정이 들어오면 korean-tax-mcp law_article(조세특례제한법 제6조·시행령 제5조, as_of=창업일)로 확인")
# 2027 과세연도의 종전 창업분: 부칙 제40조제1항으로 종전 제6조, 최저한세는 제132조제1항(2027.1.1. 이후 개시 과세연도부터 개정 — 부칙 제34조제1항)의
# 중소기업 100분의 7과 제4호가목(제6조제1항 100% 감면 과세연도 제외)이 그대로임을 확인.
_STARTUP_YEAR_MAX = 2027
_STARTUP_2027_NOTE = [
    "조세특례제한법 제6조 — 2026.12.31. 이전 창업분은 2027 과세연도에도 종전 규정(법률 제22152호 부칙 제40조제1항, 대조일 2026-12-24)",
    "제132조제1항 — 중소기업 최저한세율 100분의 7과 제4호가목(제6조제1항에 따라 100% 감면받는 과세연도는 최저한세 제외)이 2027.1.1. 시행본에서 그대로(같은 대조)",
    "제127조제4항 단서(제6조 감면과 제29조의7·제29조의8을 함께 적용하지 않음) — 2027.1.1. 시행본에서 그대로. 본문의 '하나만 선택' 대상에는 제7조의3·제29조가 더해짐(같은 대조)",
    "대조일 뒤에 공포되는 개정(시행령 포함)은 반영 전 — korean-tax-mcp law_article(as_of=과세연도 종료일)로 확인",
]


def startup_tax_reduction(founded_on, region, year, first_income_year, tax, taxable_base, eligible_income=None, youth=False,
                          industry="제조업", oem=None, venture_confirmed_on="", business_started_on=""):
    문제 = []
    founded = _d(founded_on, "founded_on", 문제)
    started = _d(business_started_on, "business_started_on", 문제) if business_started_on else founded
    venture = _d(venture_confirmed_on, "venture_confirmed_on", 문제) if venture_confirmed_on else None
    if region not in REGIONS:
        문제.append(f"region={region!r} — {' | '.join(REGIONS)} (수도권 = 과밀억제권역도 인구감소지역도 아닌 수도권)")
    if industry not in STARTUP_INDUSTRIES:
        문제.append(f"industry={industry!r} — {' | '.join(STARTUP_INDUSTRIES)}")
    if not isinstance(year, int) or not YEAR_MIN <= year <= _STARTUP_YEAR_MAX:
        문제.append(f"year={year!r} — {YEAR_MIN}~{_STARTUP_YEAR_MAX}")
    if not isinstance(first_income_year, int) or isinstance(first_income_year, bool):
        문제.append("first_income_year — 해당 사업에서 최초로 소득이 발생한 과세연도(정수)")
    _won(tax, "tax(산출세액)", 문제); ok_b = _won(taxable_base, "taxable_base(과세표준)", 문제, allow_zero=False)
    if eligible_income is not None and _won(eligible_income, "eligible_income(감면 대상 사업의 소득)", 문제) and ok_b and eligible_income > taxable_base:
        문제.append("eligible_income — 과세표준을 넘을 수 없음(감면세액 = 산출세액 × 감면 대상 소득 ÷ 과세표준 × 감면율)")
    if industry == "위탁제조":
        bad = [k for k in _OEM_KEYS if not isinstance((oem or {}).get(k), bool)]
        if bad:
            문제.append("oem — 위탁제조는 네 가지를 true/false로: " + ", ".join(f"{k}({_OEM_KEYS[k]})" for k in _OEM_KEYS))
    if founded:
        if founded > date(2026, 12, 31):
            문제.append(_STARTUP_2027_FOUNDED)
        elif founded < date(2016, 1, 1):
            문제.append("founded_on — 2016.1.1.~2026.12.31. 창업만 지원(지원 연도 2016~2026)")
        if isinstance(first_income_year, int) and first_income_year < founded.year:
            문제.append("first_income_year — 창업한 해보다 앞설 수 없음")
        if started and started < founded:
            문제.append("business_started_on — 창업일보다 앞설 수 없음")
        if venture and venture < founded:
            문제.append("venture_confirmed_on — 창업일보다 앞설 수 없음")
        if venture and venture > date(2026, 12, 31):
            문제.append("venture_confirmed_on — 2027.1.1. 이후 벤처기업 확인분은 개정 제6조제1항제1호라목(권역별 50~80%)을 적용(법률 제22152호 부칙 제40조제2항 — "
                      "시행 전 창업했더라도 시행 이후 확인받으면 개정규정). " + ZONE_2027)
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}

    판단, 주의 = [], []
    근거 = ["조세특례제한법 제6조제1항·제3항", "조세특례제한법 시행령 제5조"]
    elig = taxable_base if eligible_income is None else eligible_income

    # 1. 업종
    업종_가능, 업종_사유 = True, ""
    if industry in ("도매업", "소매업"):
        업종_가능, 업종_사유 = False, f"{industry}은 제6조제3항 업종에 없음(통신판매업·제조업 등만 대상). 온라인 판매가 주된 사업이면 통신판매업, 위탁생산 요건을 갖추면 제조업으로 판정"
    elif industry == "통신판매업" and founded < date(2018, 5, 29):
        업종_가능, 업종_사유 = False, "통신판매업은 2018.5.29. 이후 창업부터 대상(법률 제15623호 부칙 제4조 — 시행 전 창업은 종전 규정)"
    elif industry == "위탁제조":
        old_rule = founded < date(2017, 2, 7)      # 시행령 제5조제6항 신설(2017.2.7.) 전 창업 — 같은 요건이 시행규칙 제2조제1항(2017.3.17. 삭제 전)에 있었음
        근거.append("구 조세특례제한법 시행규칙 제2조제1항(2017.3.17. 삭제 전), 서면-2017-소득-0523(2017.3.22.)" if old_rule else "조세특례제한법 시행규칙 제4조의2")
        miss = [v for k, v in _OEM_KEYS.items() if not oem[k]]
        if miss:
            업종_가능, 업종_사유 = False, "위탁제조 요건 미충족: " + "; ".join(miss) + " — 제조업으로 보지 않음(해외 제조업체에 맡기는 경우 포함)"
        else:
            판단.append("위탁제조: 국내 제조업체 위탁·직접 기획·자기 명의 제조·자기 책임 직접 판매를 모두 갖춰 제조업으로 봄"
                      + ("(2017.2.7. 전 창업 — 당시 시행규칙 제2조제1항의 같은 요건을 갖추면 제조업으로 보아 제6조 감면 적용: 서면-2017-소득-0523, 2017.3.22. "
                         "2017.1.1. 이후 개시 과세연도는 시행령 제5조제6항·시행규칙 제4조의2: 대통령령 제27848호 부칙 제2조제1항)" if old_rule else "(시행규칙 제4조의2)"))

    # 2. 적용 조항·감면기간
    route, start = None, None
    cap = started.year + 5
    if 업종_가능:
        start1 = min(first_income_year, cap)
        k1 = year - start1 + 1
        r1, why1 = _startup_rate(founded, region, bool(youth), min(max(k1, 1), 5))
        if r1 is not None:
            route, start, rate, why = "제1항(창업중소기업)", start1, r1, why1
            if first_income_year > cap:
                판단.append(f"사업 개시일부터 5년이 되는 날이 속하는 {cap} 과세연도까지 소득이 없어 감면기간을 {cap} 과세연도부터 계산")
        else:
            판단.append("제1항: " + why1)
            if venture:
                lim = date(founded.year + 3, founded.month, min(founded.day, 28) if founded.month == 2 else founded.day)
                if venture > lim:
                    판단.append(f"제2항: 벤처기업 확인일 {venture}이 창업 후 3년({lim}) 뒤 — 창업벤처중소기업 아님")
                elif venture > date(2027, 12, 31):
                    판단.append("제2항: 벤처기업 확인 기한(2027.12.31.) 뒤")
                else:
                    vcap = venture.year + 5
                    if first_income_year < venture.year:
                        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["제2항(창업벤처중소기업)은 first_income_year에 벤처기업 확인일 이후 최초로 소득이 발생한 과세연도를 넣음"]}
                    route, start, rate, why = "제2항(창업벤처중소기업)", min(first_income_year, vcap), 0.5, "창업 후 3년 안에 벤처기업 확인 — 확인 후 최초 소득 과세연도부터 5개 과세연도 50%"
                    근거.append("조세특례제한법 제6조제2항")
                    주의.append("제2항 대상 벤처기업은 시행령 제5조제4항의 유형(벤처투자 유형 등 또는 연구개발비가 수입금액의 5% 이상)이어야 하고, 확인이 취소되거나 유효기간이 끝나 재확인받지 못하면 그 과세연도부터 감면하지 않음")
    else:
        판단.append("업종: " + 업종_사유)

    if route is None:
        return {"결과": {"감면세액": 0, "적용": "대상 아님"}, "계산": {"창업일": str(founded), "지역": region, "청년창업": bool(youth), "업종": industry},
                "판단": 판단 + ["창업중소기업 감면 대상이 아니면 중소기업 특별세액감면(sme_special_tax_reduction)을 검토"], "근거": 근거,
                "주의": ["제10항: 합병·분할·현물출자·사업 양수, 개인사업의 법인 전환, 폐업 후 같은 사업 재개, 사업 확장·업종 추가는 창업으로 보지 않음"]}

    k = year - start + 1
    계산 = {"창업일": str(founded), "지역": region, "청년창업": bool(youth), "업종": industry, "적용": route,
          "감면기간": f"{start}~{start + 4} 과세연도", "감면_연차": k if 1 <= k <= 5 else None}
    if not 1 <= k <= 5:
        판단.append(f"{year} 과세연도는 감면기간({start}~{start + 4}) 밖")
        return {"결과": {"감면세액": 0, "적용": "감면기간 아님"}, "계산": 계산, "판단": 판단, "근거": 근거, "주의": []}
    if route.startswith("제1항"):
        rate, why = _startup_rate(founded, region, bool(youth), k)
    대상세액 = math.floor(tax * elig / taxable_base)
    감면 = math.floor(대상세액 * rate)
    계산.update({"감면율": rate, "감면율_사유": why, "감면_대상_세액": 대상세액, "산식": "산출세액 × 감면 대상 소득 ÷ 과세표준 × 감면율", "한도_전_감면세액": 감면})
    if founded >= date(2025, 1, 1) and 감면 > 500_000_000:
        판단.append("감면세액 합계 한도 5억원 적용(제13항 — 2025.1.1. 이후 창업)")
        근거.append("조세특례제한법 제6조제13항, 법률 제20617호 부칙 제2조")
        감면 = 500_000_000
    최저한세 = CC.min_tax(taxable_base, sme=True, grace_year=0, year=min(year, YEAR_MAX))   # 2027: 중소기업 7% 그대로(_STARTUP_2027_NOTE)
    if rate == 1.0:
        적용액 = 감면
        판단.append("100% 감면받는 과세연도 — 최저한세 적용 대상에서 제외(제132조제1항제4호)")
    else:
        적용액 = max(0, min(감면, tax - 최저한세))
        if 적용액 < 감면:
            판단.append(f"최저한세 {최저한세:,}원(과세표준 × 7%) 때문에 감면 {감면 - 적용액:,}원은 적용하지 못함 — 세액감면은 이월되지 않음")
        계산["최저한세"] = 최저한세
    근거.append("조세특례제한법 제132조제1항제4호")
    판단.insert(0, f"{route} — {why}, 감면기간 {k}번째 과세연도")
    주의 += ["제10항: 합병·분할·현물출자·사업 양수, 개인사업의 법인 전환, 폐업 후 같은 사업 재개, 사업 확장·업종 추가는 창업으로 보지 않음",
           "같은 과세연도에 중소기업 특별세액감면(제7조)이나 통합투자세액공제(제24조) 등 제127조제4항에 적힌 세액공제와 함께 적용할 수 있으면 하나만 선택. 연구인력개발비 세액공제(제10조)는 2024·2025 시행본의 같은 항에 없음",
              "고용증대·통합고용세액공제(제29조의7·제29조의8): 2024.12.31.까지 창업한 기업은 제7항 추가 감면을 받는 경우에만 함께 적용하지 못하고, 2025.1.1. 이후 창업한 기업은 제6조 감면과 함께 적용하지 못함(제127조제4항 단서, 법률 제20617호 부칙 제2조). "
              "2016·2017 시행본 제127조제4항에는 이 단서가 없고(제29조의7은 2018.1.1. 시행), 2018.1.1.~5.28. 시행본의 단서는 고용 증가 추가 감면이 당시 제6조제6항(2018.5.29.부터 제7항)",
           "과세표준 신고와 함께 세액감면신청서를 내야 함(제12항). 최저한세 계산은 다른 공제·감면이 없다고 보고 한 것",
           "수입금액이 작은 창업기업 감면(제6항)과 상시근로자 증가에 따른 추가 감면(제7항)은 계산하지 않음"
           + (" — 2018.1.1.~5.28. 창업은 신성장 서비스업 75% 특례(당시 제5항)와 고용 증가 추가 감면(당시 제6항)" if date(2018, 1, 1) <= founded <= date(2018, 5, 28) else ""),
           "industry='그 밖의 대상 업종'은 창업일 당시 제6조제3항 목록 기준 — 2020.1.1. 이후 창업분부터 개정 목록(정보통신업·전문, 과학 및 기술 서비스업 등 대분류 방식, 법률 제16835호 부칙 제4조). 업종 해당 여부는 조문 MCP sme_incentives_guide"]
    if year >= 2027:
        근거.append("법률 제22152호 부칙 제40조제1항")
        주의.append("2027.1.1. 이후 신산업청년창업·에너지신기술·창업도약중소기업에 해당하게 되거나 벤처기업으로 확인받은 경우는 개정 제6조를 적용(부칙 제40조제2항) — 이 계산과 다름")
    if youth:
        age = "15~34세" if founded >= date(2018, 5, 29) else "15~29세(2018.5.29. 이후 창업부터 34세 — 대통령령 제29116호 부칙 제2조)"
        주의.append(f"청년창업: 대표자가 창업 당시 {age}(병역 기간은 6년 한도로 뺌)이고 법인은 최대주주여야 함. 감면기간 중 최대주주가 아니게 되면 그 과세연도부터 감면율이 낮아짐(시행령 제5조제1항·제2항)")
    return {"결과": {"감면세액": 적용액, "적용": route, "감면율": rate, "납부할_세액_감면_후": tax - 적용액}, "계산": 계산, "판단": 판단, "근거": 근거, "주의": 주의}


SME_GROUPS = ("도매업등", "그 밖의 감면 업종")


# 중소기업 특별세액감면 2027 과세연도(2027.1.1. 이후 개시) — 조세특례제한법 제7조 개정(법률 제22152호, 2026.12.22. 공포) 대조(대조일 2026-12-24):
#  · 제1항제2호 감면 비율이 가~마목으로 재편됐으나 이 도구가 받는 여섯 구분의 율은 2026과 같다 —
#    가(수도권 소기업 도매업등 10%), 나(수도권 소기업 그 밖 20%), 라1)(수도권 밖 소기업 도매업등 10%), 라2)(수도권 밖 중기업 도매업등 5%),
#    마1)(수도권 밖 소기업 그 밖 30%), 마2)(수도권 밖 중기업 그 밖 15%). 수도권 중기업은 다목(출판업·창작예술 15%)만 있어 이 도구는 0으로 둔다.
#  · 제1항제3호 감면한도, 제1항 각 호 외의 부분(2028.12.31. 이전에 끝나는 과세연도까지)은 그대로. 제2항(성실사업자 110%) 삭제, 제3항은 졸업 유예 감면으로 바뀜(계산하지 않음).
#  · 부칙 제2조①: 제7조제1항 개정규정은 시행 이후 개시하는 과세연도부터. 제132조제1항 중소기업 최저한세율 100분의 7은 그대로.
SME_YEAR_MAX = 2027
SME_2027_NOTE = [
    "조세특례제한법 제7조제1항제2호 — 2027.1.1. 이후 개시 과세연도: 감면 비율이 가~마목으로 재편됐으나 이 구분의 율은 2026과 같음"
    "(대조: 법률 제22152호 2026.12.22. 공포, 부칙 제2조제1항, 대조일 2026-12-24)",
    "제7조제1항제3호(감면한도)·제132조제1항(중소기업 최저한세율 100분의 7) — 2027.1.1. 시행본이 2026 시행본과 같음(같은 대조)",
    "대조일 뒤에 공포되는 개정(시행령 포함)은 반영 전 — korean-tax-mcp law_article(as_of=과세연도 종료일)로 확인",
]


# 조문 MCP sme_tax_incentives_guide의 업종 이름·업종 구분 → 이 도구의 업종 묶음. 통신판매업은 한국표준산업분류에서 소매업.
# 위탁제조는 제조업으로 보는 요건을 갖춘 경우의 묶음(요건은 조문 MCP가 판정).
_SME_GROUP_ALIAS = {"제조업": "그 밖의 감면 업종", "위탁제조": "그 밖의 감면 업종", "그 밖의 대상 업종": "그 밖의 감면 업종",
                    "도매업": "도매업등", "소매업": "도매업등", "통신판매업": "도매업등", "의료업": "도매업등",
                    "도매업등(도매 및 소매업)": "도매업등"}


def sme_special_tax_reduction(year, size, hq_in_capital_area, industry_group, tax, taxable_base, eligible_income=None,
                              employees_prev=None, employees_now=None):
    문제 = []
    if not isinstance(year, int) or not YEAR_MIN <= year <= SME_YEAR_MAX:
        문제.append(f"year={year!r} — {YEAR_MIN}~{SME_YEAR_MAX}")
    if size not in ("소기업", "중기업"):
        문제.append("size — 소기업 | 중기업(중소기업 중 소기업이 아닌 기업)")
    if not isinstance(hq_in_capital_area, bool):
        문제.append("hq_in_capital_area — 본점(사업장)이 수도권이면 true")
    given_group = industry_group
    industry_group = _SME_GROUP_ALIAS.get(industry_group, industry_group) if isinstance(industry_group, str) else industry_group
    if industry_group not in SME_GROUPS:
        문제.append(f"industry_group={industry_group!r} — {' | '.join(SME_GROUPS)} (도매업등 = 도매·소매·의료업)")
    _won(tax, "tax(산출세액)", 문제); ok_b = _won(taxable_base, "taxable_base(과세표준)", 문제, allow_zero=False)
    if eligible_income is not None and _won(eligible_income, "eligible_income", 문제) and ok_b and eligible_income > taxable_base:
        문제.append("eligible_income — 과세표준을 넘을 수 없음")
    emp = (employees_prev, employees_now)
    if any(e is not None for e in emp):
        if any(isinstance(e, bool) or not isinstance(e, (int, float)) or e < 0 for e in emp):
            문제.append("employees_prev·employees_now — 직전·해당 과세연도 상시근로자 수를 둘 다(0 이상)")
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}

    wholesale = industry_group == "도매업등"
    if size == "소기업":
        rate = 0.10 if wholesale else 0.20 if hq_in_capital_area else 0.30
    else:
        rate = 0.0 if hq_in_capital_area else 0.05 if wholesale else 0.15
    why = f"{size} · {'수도권' if hq_in_capital_area else '수도권 밖'} · {industry_group}"
    elig = taxable_base if eligible_income is None else eligible_income
    대상세액 = math.floor(tax * elig / taxable_base)
    감면 = math.floor(대상세액 * rate)
    계산 = {"구분": why, "감면율": rate, "감면_대상_세액": 대상세액, "산식": "산출세액 × 감면 대상 소득 ÷ 과세표준 × 감면율", "한도_전_감면세액": 감면}
    판단 = [f"{why} — 감면율 {rate:.0%}"]
    주의 = []
    if given_group != industry_group:
        판단.insert(0, f"업종 '{given_group}' → 감면 업종 묶음 '{industry_group}'(조세특례제한법 제7조제1항제2호)")
    if rate == 0.0 and year >= 2027:
        판단.append("수도권 중기업은 감면율이 없음. 예외(2027 과세연도: 대통령령으로 정하는 출판업·창작, 예술 및 여가 관련 서비스업 15% — 제7조제1항제2호다목)는 계산하지 않음 — 조문 도구로 해당 업종인지 확인")
    elif rate == 0.0:
        판단.append("수도권 중기업은 감면율이 없음. 예외(2016~2022 시행본의 지식기반산업, 2026 시행본의 일반 서적 출판업 10%)는 시행본마다 달라 계산하지 않음 — 조문 도구로 그 해 제7조제1항제2호 마목을 확인")
    if year >= 2018:
        한도 = 100_000_000
        if employees_prev is not None and employees_now < employees_prev:
            한도 = max(0, 100_000_000 - math.floor((employees_prev - employees_now) * 5_000_000))
            판단.append(f"상시근로자 {num_text(employees_prev - employees_now)}명 감소 — 한도 1억원에서 1명당 500만원 차감")
        elif employees_prev is None:
            주의.append("상시근로자 수를 넣지 않아 한도를 1억원으로 계산 — 직전 과세연도보다 줄었으면 1명당 500만원씩 한도가 줄어듦")
        계산["감면한도"] = 한도
        if 감면 > 한도:
            판단.append(f"감면한도 {한도:,}원 적용")
            감면 = 한도
    else:
        판단.append("2017년까지는 감면한도 없음(한도는 2018년 시행본부터)")
    # 2027: 제132조제1항 중소기업 100분의 7은 그대로 — 법인세 연도표(2026까지)의 2026 값을 쓴다(SME_2027_NOTE)
    최저한세 = CC.min_tax(taxable_base, sme=True, grace_year=0, year=min(year, YEAR_MAX))
    적용액 = max(0, min(감면, tax - 최저한세))
    계산["최저한세"] = 최저한세
    if 적용액 < 감면:
        판단.append(f"최저한세 {최저한세:,}원(과세표준 × 7%) 때문에 감면 {감면 - 적용액:,}원은 적용하지 못함 — 세액감면은 이월되지 않음")
    주의 += ["소기업 여부: 매출액이 업종별 「중소기업기본법 시행령」 별표 3 기준 이내(시행령 제6조제4항) — 기준 금액은 이 도구가 판정하지 않음",
           "위탁제조: 제조업으로 보는지에 따라 industry_group(제조업이 아니면 '도매업등')과 소기업 기준이 바뀌어 감면율이 달라짐 — 요건 충족 여부는 이 도구가 판정하지 않음. "
           "판단 근거(결정례)는 조문 MCP(korean-tax-mcp) sme_tax_incentives_guide(founded_on=창업일, region=창업 지역, industry='위탁제조')의 '중소기업 특별세액감면' 업종 주의",
           "본점이 수도권이면 모든 사업장이 수도권에 있는 것으로 봄(제7조제1항 단서)",
           "창업중소기업 감면(제6조) 등과 같은 과세연도에 함께 적용할 수 있으면 하나만 선택(제127조제4항)",
           "2028.12.31. 이전에 끝나는 과세연도까지. 과세표준 신고와 함께 세액감면신청서 제출. 최저한세 계산은 다른 공제·감면이 없다고 보고 한 것",
           ("전기·수소차 자동차 임대업 50% 축소, 중소기업에 해당하지 않게 된 뒤 3년간의 감면(제3항 — 2027.1.1. 이후 개시 과세연도에 최초로 벗어난 경우)은 계산하지 않음. "
            "성실사업자 110% 특례(종전 제2항)는 2027.1.1. 이후 개시 과세연도부터 없음(삭제, 부칙 제2조제3항)" if year >= 2027 else
            "성실사업자 110% 특례(제2항), 전기·수소차 자동차 임대업 50% 축소, 알뜰주유소 특례(제3항)는 계산하지 않음")]
    out = {"결과": {"감면세액": 적용액, "감면율": rate, "납부할_세액_감면_후": tax - 적용액}, "계산": 계산, "판단": 판단,
           "근거": ["조세특례제한법 제7조제1항", "조세특례제한법 시행령 제6조", "조세특례제한법 제127조제4항", "조세특례제한법 제132조제1항제4호"], "주의": 주의}
    if year >= 2027:
        out["근거"][0] = "조세특례제한법 제7조제1항(법률 제22152호, 2026.12.22. 개정)"
        out["대조"] = list(SME_2027_NOTE)
    return out


def loss_carryback_refund(year, loss, prior_base, prior_credits=0, carryback=None, year_max=YEAR_MAX):
    """year_max: 결손 사업연도 상한. 2027 결손 사업연도는 직전(2026) 사업연도 세율로 환급세액을 계산하므로 2026 세율표로 답할 수 있다 —
    제72조·시행령 제110조가 2027.1.1. 시행본에서 그대로인 것을 대조한 호출자만 2027을 넘긴다."""
    문제 = []
    if not isinstance(year, int) or not YEAR_MIN + 1 <= year <= year_max:
        문제.append(f"year={year!r} — 결손금이 발생한 사업연도 {YEAR_MIN + 1}~{year_max}(직전 사업연도 세율표가 {YEAR_MIN}년부터)")
    _won(loss, "loss(결손금)", 문제, allow_zero=False); _won(prior_base, "prior_base(직전 사업연도 과세표준)", 문제)
    _won(prior_credits, "prior_credits(직전 사업연도 공제·감면세액)", 문제)
    if carryback is not None:
        _won(carryback, "carryback(소급공제 받으려는 결손금)", 문제, allow_zero=False)
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
    if carryback is not None and (carryback > loss or carryback > prior_base):
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["carryback — 해당 사업연도 결손금과 직전 사업연도 과세표준을 넘을 수 없음(시행령 제110조제5항)"]}
    py = year - 1
    직전세액 = CC.corp_tax(prior_base, py)
    한도 = max(0, 직전세액 - prior_credits)
    근거 = ["법인세법 제72조제1항", "법인세법 시행령 제110조제1항"]
    if prior_base == 0 or 한도 == 0:
        return {"결과": {"환급세액": 0, "소급공제_결손금": 0, "이월할_결손금": loss}, "계산": {"직전_산출세액": 직전세액, "한도": 한도},
                "판단": ["직전 사업연도에 과세된 법인세액(산출세액 − 공제·감면세액)이 없어 환급할 세액이 없음 — 결손금은 전부 이월"], "근거": 근거, "주의": []}
    x = min(loss, prior_base) if carryback is None else carryback
    f = lambda v: 직전세액 - CC.corp_tax(prior_base - v, py)
    차액 = f(x)
    환급 = min(차액, 한도)
    판단 = [f"{py} 사업연도 산출세액 {직전세액:,}원 − (과세표준 {prior_base:,} − 소급공제 {x:,})에 {py}년 세율을 적용한 {직전세액 - 차액:,}원 = {차액:,}원"]
    계산 = {"직전_사업연도": py, "직전_산출세액": 직전세액, "소급공제_결손금": x, "소급공제_후_세액": 직전세액 - 차액, "차액": 차액, "한도": 한도,
          "산식": "직전 산출세액 − (직전 과세표준 − 소급공제 결손금) × 직전 사업연도 세율, 한도 = 직전 산출세액 − 공제·감면세액"}
    if 차액 > 한도:
        lo, hi = 0, x          # 한도만큼 환급받는 가장 작은 소급공제액
        while lo < hi:
            mid = (lo + hi) // 2
            lo, hi = (lo, mid) if f(mid) >= 한도 else (mid + 1, hi)
        판단.append(f"환급은 직전 사업연도 법인세액(산출세액 − 공제·감면세액) {한도:,}원이 한도 — 소급공제는 {lo:,}원만 신청하고 나머지 {loss - lo:,}원을 이월하면 환급액은 같고 이월결손금이 더 남음")
        계산["한도만큼_환급받는_최소_소급공제액"] = lo
    주의 = ["중소기업만 신청. 결손 사업연도와 직전 사업연도 법인세를 모두 신고기한 안에 신고하고, 신고기한까지 소급공제법인세액환급신청서를 내야 함(제72조제2항·제4항)",
          "소급공제받은 결손금은 이월결손금 공제에서 이미 공제받은 것으로 봄 — 남은 금액만 이월",
          "뒤에 결손금이 줄거나 직전 사업연도 세액이 경정되면 환급세액에 이자상당액을 더해 징수(제72조제5항)",
          "1년 미만 사업연도, 토지등 양도소득에 대한 법인세는 계산하지 않음"]
    if year == 2021:
        주의.append("2021.12.31.이 속하는 과세연도의 결손금은 직전 2개 과세연도까지 소급공제하는 특례가 있음(조세특례제한법 제8조의4) — 이 도구는 직전 1개 사업연도만 계산")
    if year == 2020:
        주의.append("2020.12.31.이 속하는 과세연도는 상반기 결손금을 미리 환급받는 특례가 있었음(당시 조세특례제한법 제8조의4) — 이 도구는 계산하지 않음")
    return {"결과": {"환급세액": 환급, "소급공제_결손금": x, "이월할_결손금": loss - x}, "계산": 계산, "판단": 판단, "근거": 근거, "주의": 주의}


# ── 중소기업·소기업 해당 여부(조세특례제한법 시행령 제2조·제6조제4항, 중소기업기본법 시행령 별표 1·별표 3) ──
# 별표는 2015.6.30. 개정본(2016.12.31. 현재 — 제9차 한국표준산업분류 기호), 2017.10.17. 개정본(2017.12.31. 현재와 2018~2024 시행본 동일 — 제10차 기호)과
# 2025.9.1. 개정본(2025.10.1. 개정본과 업종 묶음·금액 동일)을 원문에서 뽑아 대조. 관계기업 합산(중소기업기본법 시행령 제7조의4·별표 2)은 2016·2018 시행본 문언 같음.
# 2016 과세연도: 조세특례제한법 시행령 제2조제1항이 대상 업종을 열거(2017.2.7. 개정 전 — 대통령령 제27848호 부칙 제3조: 2017.1.1. 이후 개시 과세연도부터 소비성서비스업만 제외).
# 소기업 경과조치: 2016.1.1. 전 기준(시행령 제6조제5항 — 상시근로자 제조업 100명·광업 건설업 등 50명·그 밖 10명 미만, 매출 100억원 미만)으로 소기업이던 기업은
#   2019.1.1.이 속하는 과세연도까지 소기업(대통령령 제26959호 부칙 제22조).
# 2025.9.1. 개정으로 기준이 낮아진 업종은 없음 — 12월 결산 2025 과세연도부터 새 기준(시행령 제2조제1항제1호는 과세연도 종료일 현재 별표, 제5항).
_EOK = 100_000_000
_SIZE_TABLES = {
    "y2016": {
        "중소": {1500: "C14 C15 C17 C24 C28 C32", 1000: "A B C10 C12 C13 C16 C19 C20 C22 C25 C26 C29 C30 C31 D F G",
               800: "C11 C18 C21 C23 C27 C33 E H J", 600: "M N Q R S", 400: "I K L P"},
        "소": {120: "C10 C11 C14 C15 C19 C20 C21 C23 C24 C25 C26 C28 C29 C30 C32 D", 80: "A B C12 C13 C16 C17 C18 C22 C27 C31 C33 F H K",
              50: "G J", 30: "E L M N R", 10: "I P Q S"}},
    "old": {
        "중소": {1500: "C14 C15 C17 C24 C28 C32", 1000: "A B C10 C12 C13 C16 C19 C20 C22 C25 C26 C29 C30 C31 D E36 F G",
               800: "C11 C18 C21 C23 C27 C33 E H J", 600: "C34 M N Q R S", 400: "I K L N76 P"},
        "소": {120: "C10 C11 C14 C15 C19 C20 C21 C23 C24 C25 C26 C28 C29 C30 C32 D E36", 80: "A B C12 C13 C16 C17 C18 C22 C27 C31 C33 F H K",
              50: "G J", 30: "E L M N R", 10: "C34 I P Q S"}},
    "new": {
        "중소": {1800: "C17 C24 C28", 1500: "C14 C15 C32", 1200: "C10 C20 C22 C25 C29 C30 C31 F G", 1000: "A B C12 C13 C16 C19 C26 C33 D E36 H J",
               800: "C11 C18 C21 C23 C27 E N", 600: "C34 M Q R S", 400: "I K L N76 P"},
        "소": {140: "C19 C24", 120: "C10 C11 C14 C15 C20 C21 C23 C25 C26 C28 C29 C30 C32 D E36", 100: "H K",
              80: "A B C12 C13 C16 C17 C18 C22 C27 C31 C33 F", 60: "G", 50: "J", 40: "E L", 30: "M N R", 15: "C34 I P Q S"}},
}
SIZE_CODES = sorted({c for t in _SIZE_TABLES.values() for g in t["중소"].values() for c in g.split()})


def _size_codes(year):
    return sorted({c for g in _SIZE_TABLES["new" if year >= 2025 else "y2016" if year == 2016 else "old"]["중소"].values() for c in g.split()})


def _size_limit(code, year, kind):
    table = _SIZE_TABLES["new" if year >= 2025 else "y2016" if year == 2016 else "old"][kind]
    key = "N" if (kind == "소" and code == "N76") else code      # 별표 3은 N 전체가 한 줄
    for eok, codes in table.items():
        if key in codes.split():
            return eok * _EOK
    return None


def sme_status(year, industry_code, revenue, total_assets, domestic_affiliates=None, in_disclosure_group=False, large_corp_owner=False,
               excluded_business=False, first_exceeded_year=None, founded_on="", small_under_pre2016_rule=False):
    문제 = []
    # 2027 과세연도: 조특령 제2조·제6조제4항, 중소기업기본법 시행령 별표 1·3이 2027.1.1. 기준 시행본에서 그대로(대조일 2026-12-24)
    year_ok = isinstance(year, int) and not isinstance(year, bool) and YEAR_MIN <= year <= SME_YEAR_MAX
    if not year_ok:
        문제.append(f"year={year!r} — {YEAR_MIN}~{SME_YEAR_MAX}")
    code = (industry_code or "").strip().upper() if isinstance(industry_code, str) else ""
    codes = _size_codes(year) if year_ok else SIZE_CODES
    if code not in codes:
        문제.append(f"industry_code={industry_code!r} — 주된 업종의 한국표준산업분류 기호: " + " ".join(codes)
                  + (" (2016 과세연도는 2015.6.30. 개정 별표 — 제9차 분류 기호: 수도사업은 D, 임대업은 L, 산업용 기계 수리업은 S)" if year_ok and year == 2016
                     else " (제조업은 중분류 C10~C34, 수도업 E36, 임대업 N76)"))
    _won(revenue, "revenue(해당 과세연도 손익계산서 매출액)", 문제); _won(total_assets, "total_assets(과세연도 종료일 자산총액)", 문제)
    for i, a in enumerate(domestic_affiliates or []):
        rv, own = (a or {}).get("revenue"), (a or {}).get("ownership")
        if isinstance(rv, bool) or not isinstance(rv, int) or rv < 0:
            문제.append(f"domestic_affiliates[{i}].revenue — 그 국내기업의 매출액(원)")
        if isinstance(own, bool) or not isinstance(own, (int, float)) or not 0.3 <= own <= 1:
            문제.append(f"domestic_affiliates[{i}].ownership — 주식등 소유비율 0.3~1(30% 이상 소유하면서 최다출자자인 관계만 관계기업)")
    founded = _d(founded_on, "founded_on", 문제) if founded_on else None
    if first_exceeded_year is not None and (not isinstance(first_exceeded_year, int) or isinstance(year, int) and first_exceeded_year > year):
        문제.append("first_exceeded_year — 규모 기준을 처음 넘은 과세연도(해당 과세연도 이전)")
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}

    한도, 소한도 = _size_limit(code, year, "중소"), _size_limit(code, year, "소")
    합산 = revenue + sum(a["revenue"] if a["ownership"] >= 0.5 else math.floor(a["revenue"] * a["ownership"]) for a in domestic_affiliates or [])
    판단, 주의 = [], []
    근거 = ["조세특례제한법 시행령 제2조제1항", "중소기업기본법 시행령 별표 1" + ("(2025.9.1. 개정)" if year >= 2025 else "(2015.6.30. 개정)" if year == 2016 else "(2017.10.17. 개정)")]
    계산 = {"주된_업종": code, "매출액": revenue, "관계기업_합산_매출액": 합산, "중소기업_매출_기준": 한도, "자산총액": total_assets, "자산총액_기준": 5_000 * _EOK,
          "소기업_매출_기준": 소한도}
    매출초과, 자산초과 = 합산 > 한도, total_assets >= 5_000 * _EOK
    if domestic_affiliates:
        근거.append("중소기업기본법 시행령 제3조의2·제7조의4·별표 2")
        판단.append(f"관계기업 합산: 50% 이상 소유는 전액, 50% 미만은 소유비율만큼 더해 {합산:,}원")
    구분, 중소 = None, False
    if in_disclosure_group or large_corp_owner or excluded_business:
        why = ("공시대상기업집단 소속" if in_disclosure_group else "자산총액 5천억원 이상 법인이 30% 이상 소유한 최다출자자" if large_corp_owner
               else "제2조제1항에 열거된 업종이 아닌 사업이 주된 사업(2017.1.1. 전에 개시한 과세연도는 대상 업종 열거 방식)" if year == 2016
               else "소비성서비스업이 주된 사업(2017 시행본 제2조제1항제4호)" if year == 2017 else "부동산임대업 또는 소비성서비스업이 주된 사업")
        구분 = "중소기업 아님"
        판단.append(f"{why} — 중소기업이 아님" + ("" if excluded_business else ". 독립성 요건을 잃은 경우에는 유예기간도 적용하지 않음(제2조제2항제3호)"))
    elif not 매출초과 and not 자산초과:
        중소 = True
        구분 = "소기업" if revenue <= 소한도 else "중기업"
        판단.append(f"매출액 {합산:,}원 ≤ 기준 {한도:,}원, 자산총액 5천억원 미만 — 중소기업")
        판단.append(f"소기업 기준 {소한도:,}원 " + ("이내 — 소기업" if 구분 == "소기업" else "초과 — 중기업(특별세액감면 감면율이 달라짐)"))
        근거.append("조세특례제한법 시행령 제6조제4항, 중소기업기본법 시행령 별표 3" if year >= 2018 else "조세특례제한법 시행령 제6조제5항, 중소기업기본법 시행령 별표 3")
        if 구분 == "중기업" and small_under_pre2016_rule and year <= 2019:
            구분 = "소기업"
            판단.append("2016.1.1. 전 기준으로 소기업이던 기업 — 매출액 기준을 넘어도 2019.1.1.이 속하는 과세연도까지 소기업으로 봄(대통령령 제26959호 부칙 제22조)")
            근거.append("대통령령 제26959호(2016.2.5.) 부칙 제22조")
        elif 구분 == "중기업" and year <= 2019:
            주의.append("2016.1.1. 전 기준(상시근로자 제조업 100명·광업 건설업 출판업 물류산업 여객운송업 등 50명·그 밖 10명 미만이고 매출 100억원 미만)으로 소기업이던 기업은 "
                      "2019.1.1.이 속하는 과세연도까지 소기업(대통령령 제26959호 부칙 제22조) — 해당하면 small_under_pre2016_rule=true")
    else:
        why = " · ".join(x for x in (f"매출액 {합산:,}원 > 기준 {한도:,}원" if 매출초과 else "", "자산총액 5천억원 이상" if 자산초과 else "") if x)
        fy = first_exceeded_year or year
        n = 5 if fy >= 2024 else 3
        근거.append("조세특례제한법 시행령 제2조제2항" + (", 대통령령(2024.11.12.) 부칙 제2조" if fy >= 2024 else ""))
        계산.update({"최초_초과_과세연도": fy, "유예기간": f"{fy}~{fy + n} 과세연도"})
        if founded and fy <= founded.year + 2:
            구분 = "중소기업 아님"
            판단.append(f"{why}. 창업일이 속하는 과세연도 종료일부터 2년 이내({founded.year}~{founded.year + 2})에 기준을 넘어 유예기간을 적용하지 않음(제2조제2항제4호)")
        elif year <= fy + n:
            중소, 구분 = True, "유예기간 중"
            판단.append(f"{why}. 처음 넘은 {fy} 과세연도와 그 다음 {n}개 과세연도({fy + n}까지)는 중소기업으로 봄 — {year}은 유예기간 중")
        else:
            구분 = "중소기업 아님"
            판단.append(f"{why}. 유예기간({fy}~{fy + n})이 지나 {year} 과세연도는 중소기업이 아님")
        주의.append("유예기간: 2024.11.12.이 속하는 과세연도 이후 처음 사유가 생기면 5개 과세연도(그 전은 3개). 상장법인 7개 과세연도 특례, 중소기업 아닌 기업과의 합병은 계산하지 않음")
        주의.append("유예기간 중 기업은 창업감면·최저한세 7% 등 중소기업 규정을 적용받지만 소기업은 아님")
    if year == 2016:
        판단.append("2016 과세연도: 제2조제1항에 열거된 업종(제조업·도매 및 소매업·건설업·출판업 등)을 주된 사업으로 해야 중소기업 — 열거 업종이 아니면 excluded_business=true. "
                  "목록 원문은 조문 MCP law_article(law_name='조세특례제한법 시행령', article='2', as_of='20161231')")
        주의.append("2016 과세연도 업종 기호는 제9차 한국표준산업분류(별표 1 2015.6.30. 개정본) — J는 출판, 영상, 방송통신 및 정보서비스업, L은 부동산업 및 임대업, E는 하수·폐기물 처리, 원료재생 및 환경복원업")
    if year == 2017:
        주의.append("2017 과세연도는 종료일이 2017.10.17. 이후면 2017.10.17. 개정 별표(제10차 분류 기호) — 그 전에 끝난 과세연도는 year=2016 기준표로 판정. "
                  "별표 개정으로 중소기업에 해당하지 않게 되면 그 과세연도와 다음 3개 과세연도까지 중소기업(시행령 제2조제5항)")
    주의 += ["주된 업종: 둘 이상의 사업을 하면 사업수입금액이 큰 사업(시행령 제2조제3항). 업종 분류는 한국표준산업분류 — 위탁생산 회사가 제조업인지 도매업인지는 이 도구가 판정하지 않음",
           "위탁생산의 업종 분류: 제조업(industry_code='C')인지 도매업(industry_code='G')인지에 따라 규모 기준이 바뀜 — 판단이 갈리면 두 코드로 각각 판정해 볼 것. "
           "분류 기준은 조문 MCP(korean-tax-mcp) sme_tax_incentives_guide(founded_on=창업일, region=창업 지역, industry='위탁제조')의 '중소기업 특별세액감면' 업종 분류 주의",
           "매출액은 과세연도 종료일 현재 기업회계기준 손익계산서 기준. 창업·분할·합병한 과세연도는 연간으로 환산(시행규칙 제2조제4항)",
           "관계기업은 국내기업만 — 해외 자회사 매출은 합산하지 않음(중소기업기본법 시행령 제3조의2제1항). 손자기업 간접 지배, 개인 최다출자자를 통한 합산은 계산하지 않음",
           "별표 비고의 예외(자동차·철도·항공기용 의자 제조업)와 벤처투자회사 등 관계기업 제외는 반영하지 않음"]
    return {"결과": {"중소기업": 중소, "구분": 구분}, "계산": 계산, "판단": 판단, "근거": 근거, "주의": 주의}


# ── 구분경리: 감면 사업과 그 밖의 사업을 함께 할 때 감면 대상 소득 ──────────────────────────────────────────
# 근거(2016·2025 시행본 대조 — 아래 조문은 두 시행본의 내용이 같음):
#   조세특례제한법 제143조①(감면대상사업과 그 밖의 사업 겸영 시 구분경리)·③(결손 사업의 결손금은 소득이 난 사업의 소득금액에 비례해 안분해 공제),
#   시행령 제136조(법인세법 제113조 준용), 법인세법 시행규칙 제75조②(감면 사업 겸영 법인은 제76조⑥⑦ 준용, 업종 구분은 한국표준산업분류 소분류),
#   제76조⑥(공통익금은 수입금액 비례, 공통손금은 업종이 같으면 수입금액 비례·다르면 개별손금 비례)·⑦,
#   법인세법 제59조②(감면세액 = 산출세액 × 감면소득 ÷ 과세표준, 100% 한도), 시행령 제96조(공제한 이월결손금 등: 감면사업 발생분은 전액, 불분명하면 소득금액 비례),
#   조세특례제한법 시행령 제2조③(둘 이상 사업이면 사업수입금액이 큰 사업이 주된 사업).
def _split(total, weights):
    """total을 weights 비율로 나눔(원 미만 버림, 남는 원은 마지막 0 아닌 몫에)."""
    s = sum(weights)
    parts = [total * w // s for w in weights]
    rest = total - sum(parts)
    for i in range(len(weights) - 1, -1, -1):
        if weights[i]:
            parts[i] += rest
            break
    return parts


def reduction_income_segments(segments, common_income=0, common_expenses=0, same_industry=False, deductions=None):
    문제 = []
    if not isinstance(segments, list) or len(segments) < 2:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": ["segments — 사업 2개 이상 [{name, eligible(감면 대상이면 true), revenue, direct_expenses, direct_income?}]"]}
    names = set()
    for i, s in enumerate(segments):
        s = s or {}
        if not s.get("name") or s.get("name") in names:
            문제.append(f"segments[{i}].name — 사업 이름(겹치지 않게)")
        names.add(s.get("name"))
        if not isinstance(s.get("eligible"), bool):
            문제.append(f"segments[{i}].eligible — 감면 대상 사업이면 true, 아니면 false")
        _won(s.get("revenue"), f"segments[{i}].revenue(수입금액)", 문제)
        _won(s.get("direct_expenses"), f"segments[{i}].direct_expenses(개별손금)", 문제)
        if s.get("direct_income") is not None:
            _won(s.get("direct_income"), f"segments[{i}].direct_income(수입금액 외 개별익금)", 문제)
    _won(common_income, "common_income(공통익금)", 문제)
    _won(common_expenses, "common_expenses(공통손금)", 문제)
    ded = {"eligible": 0, "other": 0, "unclear": 0}
    for k, v in (deductions or {}).items():
        if k not in ded:
            문제.append(f"deductions.{k} — eligible(감면 사업에서 발생) | other(그 밖의 사업에서 발생) | unclear(어느 사업인지 불분명)")
        elif _won(v, f"deductions.{k}", 문제):
            ded[k] = v
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
    rev = [s["revenue"] for s in segments]
    dexp = [s["direct_expenses"] for s in segments]
    if common_income and not sum(rev):
        return {"error": "계산하지 않음", "문제": ["공통익금을 나눌 수입금액이 없음 — 시행규칙 제76조⑥ 단서(국세청장이 정하는 작업시간·사용시간·사용면적 등 기준)는 계산하지 않음"]}
    exp_w = rev if same_industry else dexp
    if common_expenses and not sum(exp_w):
        return {"error": "계산하지 않음", "문제": [("수입금액" if same_industry else "개별손금") + "이 없어 공통손금을 나눌 수 없음 — 시행규칙 제76조⑥ 단서(국세청장이 정하는 작업시간·사용시간·사용면적 등 기준)는 계산하지 않음"]}
    ci = _split(common_income, rev) if common_income else [0] * len(segments)
    ce = _split(common_expenses, exp_w) if common_expenses else [0] * len(segments)
    inc = [s["revenue"] + (s.get("direct_income") or 0) - s["direct_expenses"] + a - b for s, a, b in zip(segments, ci, ce)]
    loss_total = -sum(x for x in inc if x < 0)
    pos_total = sum(x for x in inc if x > 0)
    total = pos_total - loss_total
    판단, rows, elig_sum = [], [], 0
    cuts = _split(min(loss_total, pos_total), [x if x > 0 else 0 for x in inc]) if (loss_total and pos_total) else [0] * len(inc)      # 원 미만 나머지는 마지막 소득 사업에
    for s, r, d, a, b, x, cut in zip(segments, rev, dexp, ci, ce, inc, cuts):
        after = max(0, x - cut) if x > 0 else 0
        rows.append({"사업": s["name"], "감면_대상": s["eligible"], "수입금액": r, "개별익금_외": s.get("direct_income") or 0, "개별손금": d, "공통익금_배분": a, "공통손금_배분": b,
                     "소득금액": x, "결손금_안분_공제": cut, "공제_후_소득금액": after})
        if s["eligible"]:
            elig_sum += after
    if loss_total:
        판단.append(f"결손이 난 사업의 결손금 합계 {loss_total:,}원을 소득이 난 사업의 소득금액에 비례해 나눠 공제(조세특례제한법 제143조③)")
    ded_total = ded["eligible"] + ded["other"] + ded["unclear"]
    unclear_cut = ded["unclear"] * elig_sum // total if (ded["unclear"] and total > 0) else 0
    base = max(0, total - ded_total)
    elig = max(0, elig_sum - ded["eligible"] - unclear_cut)
    if ded_total:
        판단.append(f"과세표준 계산에서 공제한 이월결손금 등 {ded_total:,}원 가운데 감면 사업 발생분 {ded['eligible']:,}원은 전액, 불분명한 {ded['unclear']:,}원은 소득금액 비례로 {unclear_cut:,}원을 감면 대상 소득에서 뺌(법인세법 시행령 제96조)")
    capped = min(elig, base)
    if elig > base:
        판단.append("감면 대상 소득이 과세표준보다 커 비율을 100%로 제한(법인세법 제59조②)")
    top = max(range(len(segments)), key=lambda i: rev[i])
    tie = [s["name"] for s, r in zip(segments, rev) if r == rev[top]]
    판단.append(f"주된 사업: {segments[top]['name']}(사업수입금액 {rev[top]:,}원이 가장 큼 — 조세특례제한법 시행령 제2조③)" if len(tie) == 1
              else f"사업수입금액이 같은 사업이 여럿({', '.join(tie)}) — 주된 사업을 정하지 않음")
    판단.append("공통손금은 " + ("업종이 같아 수입금액에 비례해" if same_industry else "업종이 달라 개별손금에 비례해") + " 나눔(법인세법 시행규칙 제76조⑥)")
    결과 = {"감면_대상_소득": capped, "과세표준": base, "감면_소득_비율": (capped / base if base else 0.0), "각사업연도소득": total,
           "주된_사업": segments[top]["name"] if len(tie) == 1 else None}
    계산 = {"사업별": rows, "공통익금": common_income, "공통손금": common_expenses, "공통손금_기준": "수입금액" if same_industry else "개별손금",
           "결손_사업_결손금_합계": loss_total, "감면_사업_소득금액_합계": elig_sum, "공제액등": ded, "불분명_공제액_안분": unclear_cut, "한도_전_감면_대상_소득": elig}
    return {"결과": 결과, "계산": 계산, "판단": 판단,
            "근거": ["조세특례제한법 제143조제1항·제3항", "조세특례제한법 시행령 제136조", "법인세법 시행규칙 제75조제2항·제76조제6항·제7항", "법인세법 제59조제2항", "법인세법 시행령 제96조", "조세특례제한법 시행령 제2조제3항"],
            "주의": ["감면_대상_소득을 startup_tax_reduction·sme_special_tax_reduction의 eligible_income에, 과세표준을 taxable_base에 넣어 감면세액을 계산",
                   "업종이 같은지는 한국표준산업분류 소분류(없으면 중분류)로 구분(시행규칙 제75조제2항) — 온라인 직접 판매(무점포 소매업)와 도매업은 서로 다른 업종. 분류 자체는 이 도구가 판정하지 않음",
                   "수입금액·개별손금은 세무조정을 사업별로 반영한 금액을 넣는다. 공통익금은 과세표준이 되는 것, 공통손금은 익금에 대응하는 것만(시행규칙 제76조제7항)",
                   "개별손금이 없거나 위 기준을 쓰기 불합리한 경우의 작업시간·사용시간·사용면적 기준(제76조제6항 단서), 감면율이 다른 감면 사업이 여럿일 때 사업별 감면세액, 비과세소득·소득공제의 사업별 귀속 판단은 계산하지 않음",
                   "주된 사업은 중소기업 해당 업종·규모 기준을 볼 때 쓰는 기준(시행령 제2조제3항). 세액감면은 주된 사업과 관계없이 감면 대상 사업에서 생긴 소득에 적용"]}


# ── 농어촌특별세: 조세특례제한법에 따른 법인세·소득세 감면세액 × 20% ────────────────────────────────────────
# 근거(2016~2025 각 연말과 2026.11.12. 시행본 대조): 농어촌특별세법 제2조①(감면 = 비과세·세액면제·세액감면·세액공제·소득공제), 제3조1호, 제5조①1호(감면세액의 20%),
#   제4조(비과세) 3호·3의3호·11의2호·11의3호·11의4호·12호, 시행령 제4조(법 제4조제12호의 목록 — 2022년까지 제6항, 2023년부터 제7항)제1호.
# 비과세 목록의 연도별 변화(각 연말 시행본):
#   법 제4조 3의3호(조특법 제16조 소득공제): 2017년 시행본부터.
#   시행령 목록 2016~2018: 제10조, 제10조의2, 제11조, 제12조, 제12조의2, 제13조, 제14조, 제18조, 제18조의2, 제29조의6, 제30조, 제30조의3, 제33조, 제63조, 제63조의2, 제64조,
#     제76조①, 제95조의2, 제98조의3, 제98조의5, 제104조의8①③, 제104조의21, 제104조의28, 제121조의2~제121조의4, 제121조의13, 제126조의2, 제126조의6, 제126조의7⑨
#   2019: + 제19조②, 제99조의9, 제104조의24 / 2020: + 제18조의3, 제25조①1호, 제99조의11, 제118조의2, − 제11조 / 2021: − 제25조①1호 / 2022: + 제104조의31
#   2023: + 제16조의2 / 2025: + 제92조 / 2024·2026: 변화 없음
# 개정 부칙 적용례(농어촌특별세법 시행령 부칙 원문 대조) — 아래 _RST_DECREE_CHANGES의 '적용 과세연도'는 12월 말 종료 과세연도를 법정 기한 안에 신고하는 경우 기준:
#   대통령령 제29528호(2019.2.12.) 부칙 제2조제3항: 제19조② 2019.1.1. 이후 지급받는 분, 제99조의9 2018.1.1. 이후 지정·선포된 위기지역의 지정일·선포일이 속하는
#     과세연도의 과세표준을 2019.1.1. 이후 신고하는 경우, 제104조의24 2019.2.12. 이후 과세표준을 신고하는 경우 → 뒤 둘은 2018 과세연도 신고분부터
#   제30407호(2020.2.11.) 부칙 제2조: 제18조의3 2020.1.1. 이후 취업, 제25조①1호 2020.2.11. 이후 과세표준 신고(→ 2019 과세연도 신고분부터), 제118조의2 시행 이후 수입신고.
#     제11조 삭제는 적용례 없음(과세연도 말 시행본 기준 유지)
#   제30610호(2020.4.14., 제99조의11 추가): 공포일 시행, 적용례 없음 / 제31458호(2021.2.17.) 부칙 제2조: 2021.1.1. 이후 신고분부터, 다만 법률 제17759호 부칙 제36조①로
#     종전 제25조를 적용받는 경우는 종전 규정(비과세 유지) → 제25조①1호는 2019 과세연도 이후 계속 비과세
#   제32431호(2022.2.15.) 부칙 제2조: 제104조의31은 2021.1.1. 이후 개시 사업연도분에도 적용 / 제33282호(2023.2.28.) 부칙 제2조: 제16조의2는 시행 이후 신고·결정·경정분부터
#     (→ 2022 과세연도 신고분부터) / 제35360호(2025.2.28.) 부칙 제2조②: 제92조는 2025.1.1. 이후 확정신고·연말정산으로 감면받는 경우부터(→ 2024년 귀속분부터)
_RST_LAW = {"제6조": "제3호", "제7조": "제3호", "제20조": "제11호의2", "제100조": "제11호의2", "제140조": "제11호의2", "제141조": "제11호의2",
            "제30조의2": "제11호의3", "제30조의4": "제11호의3", "제121조의24": "제11호의4"}
_RST_DECREE_BASE = {"제10조": None, "제10조의2": None, "제11조": None, "제12조": None, "제12조의2": None, "제13조": None, "제14조": None, "제18조": None, "제18조의2": None,
                    "제29조의6": None, "제30조": None, "제30조의3": None, "제33조": None, "제63조": None, "제63조의2": None, "제64조": None, "제76조": "제1항",
                    "제95조의2": None, "제98조의3": None, "제98조의5": None, "제104조의8": "제1항·제3항", "제104조의21": None, "제104조의28": None,
                    "제121조의2": None, "제121조의3": None, "제121조의4": None, "제121조의13": None, "제126조의2": None, "제126조의6": None, "제126조의7": "제9항"}
# 조문: (목록에 든 항, 비과세가 시작되는 과세연도, 부칙 적용례)
_RST_DECREE_ADDED = {
    "제19조": ("제2항", 2019, "2019.1.1. 이후 지급받는 분부터(대통령령 제29528호 부칙 제2조제3항)"),
    "제99조의9": (None, 2018, "2018.1.1. 이후 지정·선포된 위기지역의 지정일·선포일이 속하는 과세연도의 과세표준을 2019.1.1. 이후 신고하는 경우부터(대통령령 제29528호 부칙 제2조제3항)"),
    "제104조의24": (None, 2018, "2019.2.12. 이후 과세표준을 신고하는 경우부터(대통령령 제29528호 부칙 제2조제3항) — 12월 결산 2018 과세연도 신고분 포함"),
    "제18조의3": (None, 2020, "2020.1.1. 이후 연구기관등에 취업하는 경우부터(대통령령 제30407호 부칙 제2조)"),
    "제25조": ("제1항", 2019, "제1항제1호 감면만 — 2020.2.11. 이후 과세표준을 신고하는 경우부터(대통령령 제30407호 부칙 제2조, 12월 결산 2019 과세연도 신고분 포함). "
                            "2021.2.17. 개정으로 목록에서 빠졌지만 종전 제25조를 적용받는 경우(법률 제17759호 부칙 제36조제1항)는 종전 규정대로 비과세(대통령령 제31458호 부칙 제2조제2항)"),
    "제99조의11": (None, 2020, "2020.4.14. 개정(대통령령 제30610호)으로 추가 — 공포일 시행, 부칙에 적용례 없음"),
    "제118조의2": (None, 2020, "2020.2.11. 이후 수입신고하는 경우부터(대통령령 제30407호 부칙 제2조)"),
    "제104조의31": (None, 2021, "2021.1.1. 이후 개시한 사업연도분에도 적용(대통령령 제32431호 부칙 제2조)"),
    "제16조의2": (None, 2022, "2023.2.28. 이후 과세표준·세액을 신고하거나 결정·경정하는 경우부터(대통령령 제33282호 부칙 제2조) — 12월 결산 2022 과세연도 신고분 포함"),
    "제92조": (None, 2024, "2025.1.1. 이후 종합소득과세표준 확정신고를 하거나 연말정산하여 소득세를 감면받는 경우부터(대통령령 제35360호 부칙 제2조제2항) — 2024년 귀속분 포함"),
}
_RST_DECREE_REMOVED = {"제11조": (2020, "2020.2.11. 개정(대통령령 제30407호)으로 목록에서 삭제 — 부칙에 적용례가 없어 과세연도 말 시행본 기준(2019 과세연도까지 비과세)")}
_RST_SAVINGS = range(86, 92)       # 제86조의3~제91조의…: 저축·이자·배당 감면(세율 10%, 법 제5조①2호) — 계산하지 않음


def _rst_decree(year):
    """(그 과세연도에 비과세인 시행령 목록 {조문: 항 제한}, 개정 부칙 적용례가 있는 조문 {조문: (비과세 여부, 적용례 문구)})."""
    cur, notes = dict(_RST_DECREE_BASE), {}
    for art, (limit, start, why) in _RST_DECREE_ADDED.items():
        if year >= start:
            cur[art] = limit
        notes[art] = (year >= start, f"{start} 과세연도분부터 비과세 — {why}")
    for art, (end, why) in _RST_DECREE_REMOVED.items():
        if year >= end:
            cur.pop(art, None)
        notes[art] = (year < end, f"{end} 과세연도분부터 과세 — {why}")
    return cur, notes


def _rst_article(s):
    import re
    m = re.fullmatch(r"\s*(?:조세특례제한법\s*)?제?\s*(\d+)\s*조?(?:\s*의\s*(\d+))?\s*(?:제?\s*(\d+)\s*항)?\s*", str(s or ""))
    if not m:
        return None, None, None
    return f"제{m.group(1)}조" + (f"의{m.group(2)}" if m.group(2) else ""), int(m.group(1)), (f"제{m.group(3)}항" if m.group(3) else None)


def rural_special_tax(year, items):
    문제 = []
    # 2027 과세연도: 농어촌특별세법 제3조·제5조 그대로, 제4조는 제4호·제11호의2만 개정(법률 제22147호), 시행령 제4조 그대로(대조일 2026-12-24)
    if not isinstance(year, int) or isinstance(year, bool) or not YEAR_MIN <= year <= 2027:
        문제.append(f"year={year!r} — {YEAR_MIN}~2027 과세연도")
    if not isinstance(items, list) or not items:
        문제.append("items — [{article('제24조'처럼 조세특례제한법 조문), amount(그 조문으로 실제 적용받은 감면세액, 원), name?}] 1건 이상")
    parsed = []
    for i, it in enumerate(items if isinstance(items, list) else []):
        it = it or {}
        art, num, para = _rst_article(it.get("article"))
        if art is None:
            문제.append(f"items[{i}].article={it.get('article')!r} — 조세특례제한법 조문을 '제24조'·'제29조의8'·'제76조제1항'처럼")
        ok = _won(it.get("amount"), f"items[{i}].amount(감면세액)", 문제)
        if art and ok and num in _RST_SAVINGS:
            문제.append(f"items[{i}].article={art} — 저축·이자소득·배당소득 감면(제86조의3~제91조의…)은 세율과 비과세 범위가 달라 계산하지 않음(농어촌특별세법 제5조①2호·④, 제4조4호)")
        if art == "제20조" and isinstance(year, int) and year >= 2027:
            문제.append(f"items[{i}].article=제20조 — 조세특례제한법 제20조(공공차관 도입에 따른 과세특례)는 2026.12.22. 개정으로 삭제(법률 제22152호, 2027.1.1. 시행)되고 "
                      "농어촌특별세법 제4조제11호의2에서도 빠짐. 2027 과세연도에 종전 규정으로 감면받는 경우의 경과 규정은 이 도구가 판단하지 않아 계산하지 않음")
        parsed.append((art, para, it.get("amount"), it.get("name")))
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
    decree, changed = _rst_decree(year)
    항_번호 = "제6항" if year <= 2022 else "제7항"
    rows, 판단, total_base, total_tax = [], [], 0, 0
    for art, para, amt, name in parsed:
        row = {"조문": art + (para or ""), **({"이름": name} if name else {}), "감면세액": amt}
        exempt, why = False, ""
        if art in _RST_LAW:
            exempt, why = True, f"농어촌특별세법 제4조{_RST_LAW[art]}"
        elif art == "제16조" and year >= 2017:
            exempt, why = True, "농어촌특별세법 제4조제3호의3"
        elif art in decree:
            limit = decree[art]
            exempt, why = True, f"농어촌특별세법 제4조제12호, 시행령 제4조{항_번호}제1호"
            if limit and (para is None or para not in limit):
                row["확인"] = f"시행령 목록은 {art}{limit}만 — 적용받은 항이 맞는지 확인"
                판단.append(f"{art}: 비과세 목록에는 {limit}만 있음. 다른 항의 감면이면 과세(20%)")
        if art in changed:
            row["적용례"] = changed[art][1]
            판단.append(f"{art}: {changed[art][1]}")
        if art == "제21조":
            row["확인"] = "비거주자·외국법인에 대한 감면이면 비과세(법 제4조제5호) — 이 도구는 과세로 계산"
        if exempt:
            row.update({"과세": False, "농어촌특별세": 0, "근거": why})
        else:
            tax = amt * 20 // 100
            row.update({"과세": True, "세율": 0.2, "농어촌특별세": tax, "근거": "농어촌특별세법 제5조제1항제1호"})
            total_base += amt
            total_tax += tax
        rows.append(row)
    if total_tax:
        판단.append(f"과세 대상 감면세액 {total_base:,}원 × 20% = {total_tax:,}원")
    else:
        판단.append("입력한 감면은 모두 비과세 — 농어촌특별세 없음")
    return {"결과": {"농어촌특별세": total_tax, "과세_대상_감면세액": total_base, "비과세_감면세액": sum(r["감면세액"] for r in rows if not r["과세"])},
            "계산": {"항목별": rows, "세율": 0.2},
            "판단": 판단,
            "근거": ["농어촌특별세법 제2조제1항·제3조제1호", "농어촌특별세법 제4조", "농어촌특별세법 제5조제1항제1호", f"농어촌특별세법 시행령 제4조{항_번호}"],
            "주의": ["감면세액은 한도·최저한세를 적용한 뒤 그 과세연도에 실제로 적용받은 금액(이월되어 공제받는 해에 과세). 세액공제·세액감면만 넣는다 — 소득공제·비과세의 감면세액 환산은 계산하지 않음",
                   "비과세 목록은 그 과세연도 말 시행본과 개정 부칙 적용례 기준 — 12월 말 종료 과세연도를 법정 기한 안에 신고하는 경우. 적용례가 '시행 이후 신고분부터'인 조문"
                   "(제25조제1항제1호·제104조의24·제16조의2 등)을 개정 시행 전에 신고했거나 과세연도 종료일이 다르면 항목별 '적용례'로 판단",
                   "창업중소기업 감면(제6조)·중소기업 특별세액감면(제7조)·연구인력개발비 세액공제(제10조)는 비과세. 통합투자세액공제(제24조)·통합고용세액공제(제29조의8)처럼 목록에 없는 공제는 20% 과세",
                   "농어촌특별세는 본세(법인세·소득세)와 함께 신고·납부. 저축·이자·배당 감면, 관세·취득세·등록면허세 감면, 지방세특례제한법 감면은 계산하지 않음"]}


# 국세청 2026.3.25. 공지(조문 MCP employment_credit_requirements_guide가 2025 과세연도 인원 계산에서 인용)의 첨부 파일 — 2026-11-15에 다시 찾았으나 받지 못함.
NTS_NOTICE_20260325 = ("근거 없음 — 국세청 2026.3.25. 공지의 첨부 파일: 국세청 누리집 공지사항 게시판 검색(제목 '통합고용' 0건, 제목+내용 '상시근로자' 2건 — 2016·2020년 글)과 "
                       "웹 검색(2026-11-15)에서 찾지 못함, 사람이 내려받아야 함. 이 공지에 달린 값: 2025 과세연도 headcounts를 세는 방법"
                       "(최초 공제분은 근무개월 수 방식과 100분의 1 미만 버림 단위, 2차·3차 공제분은 종전 매월 말 방식) — 이 도구는 넣은 인원으로만 계산하며 공제 금액·산식은 이 공지와 무관")

# ── 통합고용세액공제(조세특례제한법 제29조의8) — 2023~2026 과세연도 ─────────────────────────────────────────
# 근거(2023·2024·2025 연말 시행본과 2026.11.12. 시행본 대조): 법 제29조의8①(기본공제: 상시근로자 증가 인원 × 1인당 금액, 해당 과세연도와 그 뒤 1년 — 중소·중견 2년),
#   ②(2025.3.14. 개정 뒤 ③ — 최초 공제 과세연도보다 전체가 줄면 그 해부터 제1항 미적용, 청년등이 줄면 제1항제1호 미적용, 공제세액 추가 납부),
#   ③(개정 뒤 ④ — 정규직 전환 1,300만원·중견 900만원), ④(개정 뒤 ⑤ — 육아휴직 복귀 1,300만원·중견 900만원),
#   시행령 제26조의8⑥(상시근로자 수 = 매월 말 인원 합 ÷ 개월 수, 100분의 1 미만 버림)·⑧(창업한 해는 직전 0), 제23조⑩(상시근로자 범위).
# 1인당 금액(2023~2025 같음): 청년등 — 중소기업 수도권 1,450만·수도권 밖 1,550만, 중견 800만, 그 밖 400만 / 청년등 외 — 중소기업 수도권 850만·수도권 밖 950만, 중견 450만, 그 밖 0.
# 정규직 전환: 2023 과세연도는 2022.6.30. 당시 고용자를 2023.12.31.까지, 2024 과세연도는 2023.6.30. 당시 고용자를 2024.1.1.~12.31. 전환(2023.12.31. 개정). 2025년 전환분 규정 없음.
# 2026 과세연도부터 2028 과세연도까지: 직전 3개 과세연도(2024.12.31. 이전에 개시한 과세연도 제외) 대비 증가 인원별 계산식(2025.12.23. 개정, 법률 제21223호 — 2026.1.1. 시행본 대조).
#   제1항제1호(청년등)·제2호(청년등 외) 금액 = A(직전 대비 증가 × 금액) + B(전전 대비) + C(전전전 대비). 2026 과세연도는 전전(2024)·전전전(2023) 과세연도가 제외되어 A만.
#   A의 1인당 금액: 청년등 — 중소 700만(수도권 밖 1,000만), 중견 500만, 그 밖 300만 / 청년등 외 — 중소 400만(수도권 밖 700만), 중견 300만, 그 밖 없음.
#   중소기업이 아니면 증가 인원이 최소고용증가인원수(시행령 제26조의8제3항, 2026.2.27. 신설: 중견 5명, 그 밖 10명)를 넘을 때만 공제하고 제3호 금액을 뺌 —
#     중견: 청년등 외 증가 ≥ 최소면 최소 × 300만, 미만이면 청년등 외 증가 × 300만 + (최소 − 청년등 외 증가) × 500만 / 그 밖: 청년등 외 증가 ≥ 최소면 0, 미만이면 (최소 − 청년등 외 증가) × 300만.
#   개정 제29조의8에는 제1항 공제의 추가 납부 규정이 없음(사후관리 조항이던 제3항은 2025.12.23. 삭제). 육아휴직 복귀(제5항)는 2026.12.31.까지 복직분, 정규직 전환(제4항)은 2024.12.31.까지 전환분.
#   원 미만 처리 규정이 없어 인원(100분의 1 미만 버림) × 금액의 결과에서 원 미만만 버림.
#   부칙 제34조(통합고용세액공제에 관한 경과조치, NTIS 조특법 시행본 부칙 원문 대조): 2024.12.31. 또는 2025.12.31.이 속하는 과세연도에 상시근로자 수가
#   직전보다 증가한 경우 그 과세연도와 종료일부터 1년(중소·중견 2년)이 되는 날이 속하는 과세연도의 세액공제·추가 납부는 종전 규정 → 2026 과세연도의
#   2024·2025 증가분 2차·3차 공제와 추가 납부는 종전 식으로 계산.
_IEC_YEARS = (2023, 2024, 2025)
_IEC26_AMT = {("중소기업", False): (7_000_000, 4_000_000), ("중소기업", True): (10_000_000, 7_000_000), ("중견기업", False): (5_000_000, 3_000_000),
              ("중견기업", True): (5_000_000, 3_000_000), ("일반", False): (3_000_000, 0), ("일반", True): (3_000_000, 0)}
_IEC26_MIN = {"중견기업": 5, "일반": 10}


def _iec_2026(prev, cur, size, outside):
    """2026 과세연도 증가분 — 개정 제29조의8제1항(직전 과세연도 대비 A 금액, 제3호 차감). prev·cur = (전체, 청년등, …) Fraction."""
    from fractions import Fraction as F
    inc = cur[0] - prev[0]
    if inc <= 0:
        return None
    youth = min(max(cur[1] - prev[1], F(0)), inc)
    other = min(max((cur[0] - cur[1]) - (prev[0] - prev[1]), F(0)), inc)
    a_y, a_o = _IEC26_AMT[(size, outside)]
    out = {"전체_증가": inc, "청년등_증가": youth, "청년등_외_증가": other, "1인당_금액": {"청년등": a_y, "청년등_외": a_o},
           "청년등_공제": int(youth * a_y), "청년등_외_공제": int(other * a_o), "차감액": 0}
    floor = _IEC26_MIN.get(size)
    if floor is not None:
        out["최소고용증가인원수"] = floor
        if inc <= floor:
            out.update({"청년등_공제": 0, "청년등_외_공제": 0, "미달": True})
            return out
        if size == "중견기업":
            out["차감액"] = int(floor * 3_000_000) if other >= floor else int(other * 3_000_000 + (floor - other) * 5_000_000)
        else:
            out["차감액"] = 0 if other >= floor else int((floor - other) * 3_000_000)
    out["공제액"] = max(0, out["청년등_공제"] + out["청년등_외_공제"] - out["차감액"])
    return out
# 2027 과세연도(2026.12.22. 개정, 법률 제22152호 — 2027.1.1. 시행본 대조, 대조일 2026-12-24):
#   제1항 대상이 중소기업·중견기업만(제1호다목·제3호나목 삭제), 계산식 A + B + C는 2025.12.23. 개정과 같음. 2027 과세연도는 전전(2025) 과세연도 대비 금액 B가 처음 생기고
#   전전전(2024) 과세연도는 2024.12.31. 이전에 개시해 C는 없음. B의 증가 인원 = min(해당, 직전) − 전전. 제5항 육아휴직 복귀는 2027.12.31.까지 복직분.
#   부칙 제11조: 개정 제1항은 2027.1.1. 이후 개시하는 과세연도를 최초 공제연도로 신청하는 경우부터, 그 전에 개시한 과세연도를 최초 공제연도로 신청한 경우는 종전 규정
#   → 중소·중견기업은 두 규정의 식·금액이 같고, 그 밖의 기업은 2026 과세연도에 신청했을 때만 종전 제1호다목(A 300만·B 500만)이 남는다.
#   법률 제21223호 부칙 제34조: 2025 과세연도 증가분의 3차 공제·추가 납부(중소·중견)는 2027 과세연도까지 종전 규정.
#   시행령 제26조의8은 2027.1.1. 시행본이 대조일 현재 시행본과 같음(최소고용증가인원수 중견 5명).
#   중견기업·그 밖의 기업에 B가 생기는 경우: 단서(최소고용증가인원수 초과)와 제3호 금액을 직전 대비·전전 대비에 어떻게 나눠 적용하는지 법문에 계산 순서가 없어 계산하지 않는다.
_IEC27_B = {("중소기업", False): (16_000_000, 9_000_000), ("중소기업", True): (19_000_000, 12_000_000)}


def _iec_2027(hc, size, outside, outside_prev, claimed_2026):
    """2027 과세연도 제1항 금액. → (행 또는 None, 판단 목록, 문제 목록)."""
    from fractions import Fraction as F
    cur, prev, pp = hc[2027], hc[2026], hc[2025]
    oth = lambda h: h[0] - h[1]
    clamp = lambda v, cap: min(max(v, F(0)), max(cap, F(0)))
    inc_a = cur[0] - prev[0]
    inc_b = min(cur[0], prev[0]) - pp[0]
    num = lambda x: float(x) if x.denominator != 1 else int(x)
    if size == "일반":
        if claimed_2026 is None:
            return None, [], ["claimed_2026 — 중소·중견기업이 아닌 기업은 2026 과세연도를 최초 공제연도로 통합고용세액공제를 신청했는지(true|false)가 필요함: "
                              "2027.1.1. 이후 개시하는 과세연도를 최초 공제연도로 신청하면 개정 제29조의8제1항(중소·중견기업만), 그 전이면 종전 규정(법률 제22152호 부칙 제11조)"]
        if not claimed_2026:
            return None, ["2027 과세연도: 개정 제29조의8제1항은 중소기업·중견기업만 대상(제1호다목 삭제) — 2027 과세연도를 최초 공제연도로 하는 그 밖의 기업은 제1항 공제 없음(법률 제22152호 부칙 제11조제1항)"], []
    if inc_a <= 0 and inc_b <= 0:
        return None, ["2027 과세연도 상시근로자 수가 직전(2026)·전전(2025) 과세연도보다 늘지 않아 제1항 공제 없음(전전전 2024 과세연도는 2024.12.31. 이전에 개시해 비교 대상에서 제외)"], []
    if size != "중소기업":
        if inc_b > 0:
            return None, [], [f"2027 과세연도 {size}: 전전(2025) 과세연도 대비 증가 인원 {num(inc_b)}명이 있어 B 금액이 생기는 경우 — 제29조의8제1항 단서(최소고용증가인원수 초과)와 제3호 금액을 "
                              "직전 대비·전전 대비에 어떻게 나눠 적용하는지 법문에 계산 순서가 없어 계산하지 않음. 필요한 것: 이 경우의 계산례(시행규칙 서식 작성방법 또는 예규)"]
        new = _iec_2026(prev, cur, size, outside)
        if new is None:
            return None, ["2027 과세연도 상시근로자 수가 2026 과세연도보다 늘지 않아 제1항 공제 없음"], []
        row = {"최초_공제_과세연도": 2027, "차수": 1,
               "적용_규정": ("종전 제29조의8제1항(2025.12.23. 개정) — 2026 과세연도를 최초 공제연도로 신청(부칙 제11조제2항)" if size == "일반"
                           else "제29조의8제1항(2026.12.22. 개정) — 직전 과세연도 대비 금액(A)"),
               "전체_증가": num(new["전체_증가"]), "청년등_증가": num(new["청년등_증가"]), "청년등_외_증가": num(new["청년등_외_증가"]), "1인당_금액": new["1인당_금액"],
               "최소고용증가인원수": new["최소고용증가인원수"]}
        if new.get("미달"):
            row.update({"청년등_공제": 0, "청년등_외_공제": 0, "공제액": 0, "상태": "최소고용증가인원수 이하"})
            return row, [f"2027 과세연도 증가 {num(new['전체_증가'])}명 — 중소기업이 아니면 최소고용증가인원수 {new['최소고용증가인원수']}명을 넘게 늘어야 공제(제29조의8제1항 단서, 시행령 제26조의8제3항)"], []
        row.update({"청년등_공제": new["청년등_공제"], "청년등_외_공제": new["청년등_외_공제"], "차감액_제3호": new["차감액"], "공제액": new["공제액"], "상태": "공제"})
        return row, [f"2027 과세연도 증가분({size}): 직전(2026) 과세연도 대비 금액 {new['청년등_공제'] + new['청년등_외_공제']:,}원 − 제3호 금액 {new['차감액']:,}원 = {new['공제액']:,}원. "
                     "전전(2025) 과세연도 대비 증가는 없어 B 금액 없음"], []
    a_y, a_o = _IEC26_AMT[(size, outside)]
    ya, oa = clamp(cur[1] - prev[1], inc_a), clamp(oth(cur) - oth(prev), inc_a)
    yb, ob = clamp(min(cur[1], prev[1]) - pp[1], inc_b), clamp(min(oth(cur), oth(prev)) - oth(pp), inc_b)
    if (yb or ob) and outside_prev is None:
        return None, [], ["prior_year_outside_capital_area — 전전(2025) 과세연도 대비 증가 인원(B 금액)이 수도권 밖에서 늘었는지(true|false)가 필요함: "
                          "B의 1인당 금액이 수도권 1,600만·900만원, 수도권 밖 1,900만·1,200만원으로 다름(제29조의8제1항제1호가목·제2호가목)"]
    b_y, b_o = _IEC27_B[(size, bool(outside_prev))]
    amt_a = int(ya * a_y) + int(oa * a_o)
    amt_b = int(yb * b_y) + int(ob * b_o)
    row = {"최초_공제_과세연도": 2027, "차수": 1, "적용_규정": "제29조의8제1항(2026.12.22. 개정) — A(직전 과세연도 대비) + B(전전 과세연도 대비). 2025.12.23. 개정 규정과 식·금액 같음",
           "A_직전_대비": {"전체_증가": num(max(inc_a, F(0))), "청년등_증가": num(ya), "청년등_외_증가": num(oa), "1인당_금액": {"청년등": a_y, "청년등_외": a_o},
                       "지역": "수도권 밖" if outside else "수도권", "금액": amt_a},
           "B_전전_대비": {"전체_증가": num(max(inc_b, F(0))), "청년등_증가": num(yb), "청년등_외_증가": num(ob), "1인당_금액": {"청년등": b_y, "청년등_외": b_o},
                       "지역": "수도권 밖" if outside_prev else "수도권", "금액": amt_b},
           "청년등_공제": int(ya * a_y) + int(yb * b_y), "청년등_외_공제": int(oa * a_o) + int(ob * b_o), "공제액": amt_a + amt_b, "상태": "공제"}
    notes = [f"2027 과세연도 제1항 금액 = A {amt_a:,}원(2026 과세연도 대비 청년등 {num(ya)}명·청년등 외 {num(oa)}명) + B {amt_b:,}원"
             f"(해당·직전 과세연도 중 적은 인원 − 2025 과세연도 인원: 청년등 {num(yb)}명·청년등 외 {num(ob)}명) = {amt_a + amt_b:,}원. "
             "C(전전전 2024 과세연도 대비)는 2024.12.31. 이전에 개시한 과세연도라 없음",
             "증가 인원은 비교하는 과세연도마다 전체 상시근로자 증가 인원을 한도로 계산(제1항제1호·제2호 괄호) — 전전 과세연도 대비 전체 증가 인원은 법문에 따로 정의가 없어 "
             "청년등과 같은 방식(해당·직전 과세연도 중 적은 수 − 전전 과세연도 수)으로 셈. 개정 제29조의8에는 제1항 공제의 추가 납부 규정이 없음"]
    return row, notes, []


_IEC_AMT = {("중소기업", False): (14_500_000, 8_500_000), ("중소기업", True): (15_500_000, 9_500_000), ("중견기업", False): (8_000_000, 4_500_000),
            ("중견기업", True): (8_000_000, 4_500_000), ("일반", False): (4_000_000, 0), ("일반", True): (4_000_000, 0)}


def _iec_first(prev, cur, size, outside):
    """최초 공제 과세연도의 증가 인원과 공제액. prev·cur = (전체, 청년등) — Fraction."""
    from fractions import Fraction as F
    inc = cur[0] - prev[0]
    if inc <= 0:
        return None
    youth = min(max(cur[1] - prev[1], F(0)), inc)
    other = min(max((cur[0] - cur[1]) - (prev[0] - prev[1]), F(0)), inc)
    a_y, a_o = _IEC_AMT[(size, outside)]
    return {"전체_증가": inc, "청년등_증가": youth, "청년등_외_증가": other, "청년등_공제": int(youth * a_y), "청년등_외_공제": int(other * a_o)}


def _iec_recapture(hc, first, at, base, a_y, a_o, count):
    """시행령 제26조의8제4항 산식 — 최초 공제 과세연도(first) 대비 at 과세연도의 감소분. hc[y] = (전체, 청년등, 추가 납부 계산용 청년등)."""
    from fractions import Fraction as F
    dt = hc[first][0] - hc[at][0]
    dy = hc[first][1] - hc[at][2]
    do = (hc[first][0] - hc[first][1]) - (hc[at][0] - hc[at][2])
    yi = base["청년등_증가"]
    if dt > 0:
        if dy >= dt:
            return int((max(min(dy, yi) - dt, F(0)) * (a_y - a_o) + dt * a_y) * count), "전체 감소, 청년등 감소 인원이 전체 감소 인원 이상"
        return int((min(max(dy, F(0)), dt) * a_y + min(max(do, F(0)), dt) * a_o) * count), "전체 감소, 그 밖의 경우"
    if dy > 0:
        return int(min(dy, yi) * (a_y - a_o) * count), "전체 유지, 청년등 감소"
    return 0, ""


def integrated_employment_credit(year, size, headcounts, outside_capital_area=False, converted=0, returned_from_leave=0, credits_taken=None, carryforward_left=None,
                                 prior_year_outside_capital_area=None, claimed_2026=None):
    from fractions import Fraction as F
    문제 = []
    if not isinstance(year, int) or isinstance(year, bool):
        문제.append("year — 과세연도(정수)")
    elif year >= 2028:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"year={year!r} — 2023~2027 과세연도. 2028 과세연도는 전전전 과세연도 대비 금액(C)이 더해짐 — "
                                                         "요건은 조문 MCP employment_credit_requirements_guide(year=과세연도, credit='통합고용')로 확인"]}
    elif year <= 2022:
        return {"error": "계산하지 않음", "문제": ["통합고용세액공제는 2023 과세연도부터. 2022 과세연도까지 늘어난 인원은 고용을 증대시킨 기업에 대한 세액공제(조세특례제한법 제29조의7) 대상 — 이 도구는 계산하지 않음"]}
    if size not in ("중소기업", "중견기업", "일반"):
        문제.append(f"size={size!r} — 중소기업 | 중견기업 | 일반")
    hc = {}
    if not isinstance(headcounts, list) or not headcounts:
        문제.append("headcounts — [{year, total(상시근로자 수), youth(청년등상시근로자 수)}] 해당 과세연도와 직전 과세연도는 반드시")
    for i, h in enumerate(headcounts if isinstance(headcounts, list) else []):
        h = h or {}
        y, t, yo = h.get("year"), h.get("total"), h.get("youth")
        ok = True
        if not isinstance(y, int) or isinstance(y, bool):
            문제.append(f"headcounts[{i}].year — 과세연도"); ok = False
        for nm, v in (("total", t), ("youth", yo)):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
                문제.append(f"headcounts[{i}].{nm} — 0 이상(매월 말 인원 합 ÷ 개월 수)"); ok = False
        if ok and yo > t:
            문제.append(f"headcounts[{i}] — 청년등({yo})이 전체({t})보다 많음"); ok = False
        yr_ = h.get("youth_for_recapture", yo)
        if ok and (isinstance(yr_, bool) or not isinstance(yr_, (int, float)) or yr_ < yo or yr_ > t):
            문제.append(f"headcounts[{i}].youth_for_recapture — 최초 공제 과세연도에 청년등이던 사람을 계속 청년등으로 본 인원(youth 이상, total 이하)"); ok = False
        if ok:
            tr = lambda v: F(int(F(str(v)) * 100), 100)                                # 100분의 1 미만 버림
            hc[y] = (tr(t), tr(yo), tr(yr_))
    for nm, v in (("converted", converted), ("returned_from_leave", returned_from_leave)):
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            문제.append(f"{nm} — 인원(0 이상 정수)")
    taken, left = {}, {}
    for i, c in enumerate(credits_taken or []):
        c = c or {}
        if not isinstance(c.get("first_year"), int) or not isinstance(c.get("year"), int) or not _won(c.get("amount"), f"credits_taken[{i}].amount", 문제):
            문제.append(f"credits_taken[{i}] — {{first_year(최초 공제 과세연도), year(공제받은 과세연도), amount(그 해에 실제로 공제받은 세액, 원)}}")
        else:
            taken.setdefault(c["first_year"], {})[c["year"]] = taken.get(c["first_year"], {}).get(c["year"], 0) + c["amount"]
    for i, c in enumerate(carryforward_left or []):
        c = c or {}
        if not isinstance(c.get("first_year"), int) or not _won(c.get("amount"), f"carryforward_left[{i}].amount", 문제):
            문제.append(f"carryforward_left[{i}] — {{first_year, amount(그 최초 공제 과세연도분 가운데 아직 공제받지 못하고 이월된 세액, 원)}}")
        else:
            left[c["first_year"]] = left.get(c["first_year"], 0) + c["amount"]
    if not 문제 and (year not in hc or year - 1 not in hc):
        문제.append(f"headcounts에 {year - 1}·{year} 과세연도가 모두 있어야 함(창업한 해면 직전 과세연도를 0으로)")
    if not 문제 and year == 2027 and any(y not in hc for y in (2024, 2025)):
        문제.append("headcounts에 2024·2025·2026·2027 과세연도가 모두 있어야 함 — 2027 과세연도에는 ① 2025 과세연도 증가분의 3차 공제·추가 납부(종전 규정), "
                  "② 2026 과세연도 대비 금액(A), ③ 2025 과세연도 대비 금액(B)이 겹쳐 네 해의 전체·청년등 인원이 필요함(사업 개시 전 과세연도는 0)")
    for nm, v in (("prior_year_outside_capital_area", prior_year_outside_capital_area), ("claimed_2026", claimed_2026)):
        if v is not None and not isinstance(v, bool):
            문제.append(f"{nm} — true | false")
    if not 문제 and converted and year >= 2025:
        문제.append("converted — 정규직 전환 공제는 2024.12.31.까지 전환한 인원까지(제29조의8제4항 — 2025·2026년 전환분 규정 없음)")
    if not 문제 and (converted or returned_from_leave) and size == "일반":
        문제.append("정규직 전환·육아휴직 복귀 공제는 중소기업·중견기업만")
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
    outside = bool(outside_capital_area)
    keep_years = 2 if size in ("중소기업", "중견기업") else 1
    num = lambda x: float(x) if x.denominator != 1 else int(x)
    rows, 판단, total_credit, total_recapture = [], [], 0, 0
    a_y, a_o = _IEC_AMT[(size, outside)]
    if year == 2026:
        판단.append("2026 과세연도: 2024·2025 과세연도 증가분의 2차·3차 공제와 추가 납부는 종전 규정(법률 제21223호 부칙 제34조), "
                  "2026 과세연도에 2025 과세연도보다 늘어난 인원은 개정 제29조의8제1항(직전 과세연도 대비 금액)으로 계산")
    if year == 2027:
        판단.append("2027 과세연도: 2025 과세연도 증가분의 3차 공제와 추가 납부는 종전 규정(법률 제21223호 부칙 제34조 — 중소·중견기업), "
                  "2026·2025 과세연도 대비 증가 인원은 제29조의8제1항 계산식(A + B)으로 계산. 2027.1.1. 이후 개시하는 과세연도를 최초 공제연도로 신청하면 2026.12.22. 개정 규정, "
                  "그 전이면 종전 규정(법률 제22152호 부칙 제11조) — 중소·중견기업은 두 규정의 식과 금액이 같음")
    for first in (year, year - 1, year - 2):
        if year == 2027 and first == 2027:
            row27, notes27, problems27 = _iec_2027(hc, size, outside, prior_year_outside_capital_area, claimed_2026)
            if problems27:
                return {"error": "입력 확인 필요 — 계산하지 않음", "문제": problems27}
            판단.extend(notes27)
            if row27:
                total_credit += row27["공제액"]
                rows.append(row27)
            continue
        if year == 2027 and first == 2026:
            continue                      # 2026 과세연도 증가분의 2027 금액은 위 계산식의 B(전전 과세연도 대비)에 들어 있음
        if year == 2026 and first == 2026:
            new = _iec_2026(hc[2025], hc[2026], size, outside)
            if new is None:
                판단.append("2026 과세연도 상시근로자 수가 2025 과세연도보다 늘지 않아 개정 제1항 공제 없음(전전·전전전 과세연도는 2024.12.31. 이전에 개시해 비교 대상에서 제외)")
                continue
            row = {"최초_공제_과세연도": 2026, "차수": 1, "적용_규정": "개정 제29조의8제1항(2025.12.23. 개정) — 직전 과세연도 대비 금액(A)",
                   "전체_증가": num(new["전체_증가"]), "청년등_증가": num(new["청년등_증가"]), "청년등_외_증가": num(new["청년등_외_증가"]), "1인당_금액": new["1인당_금액"]}
            if new.get("미달"):
                row.update({"최소고용증가인원수": new["최소고용증가인원수"], "청년등_공제": 0, "청년등_외_공제": 0, "공제액": 0, "상태": "최소고용증가인원수 이하"})
                판단.append(f"2026 과세연도 증가 {num(new['전체_증가'])}명 — 중소기업이 아니면 최소고용증가인원수 {new['최소고용증가인원수']}명을 넘게 늘어야 공제(제29조의8제1항 단서, 시행령 제26조의8제3항)")
            else:
                row.update({"청년등_공제": new["청년등_공제"], "청년등_외_공제": new["청년등_외_공제"], "공제액": new["공제액"], "상태": "공제"})
                if "최소고용증가인원수" in new:
                    row.update({"최소고용증가인원수": new["최소고용증가인원수"], "차감액_제3호": new["차감액"]})
                    판단.append(f"2026 과세연도 증가분: 최소고용증가인원수 {new['최소고용증가인원수']}명에 대한 제3호 금액 {new['차감액']:,}원을 뺌 — "
                              f"{new['청년등_공제'] + new['청년등_외_공제']:,}원 − {new['차감액']:,}원 = {new['공제액']:,}원")
                판단.append("2026 과세연도 증가분: 전전(2024)·전전전(2023) 과세연도는 2024.12.31. 이전에 개시해 제외 — 직전(2025) 과세연도 대비 증가 인원 × 금액만. "
                          "개정 제29조의8에는 제1항 공제의 추가 납부 규정이 없음")
                total_credit += new["공제액"]
            rows.append(row)
            continue
        if year in (2026, 2027) and first == year - 2 and keep_years == 1:
            if first in hc and first - 1 in hc and hc[first][0] > hc[first - 1][0]:
                판단.append(f"{first} 과세연도 증가분(중소·중견기업이 아닌 기업): 부칙 제34조가 종전 규정을 적용하는 기간은 {first}·{first + 1} 과세연도(해당 과세연도와 종료일부터 1년이 되는 날이 속하는 과세연도)까지이고 "
                          f"개정 제29조의8에는 제1항 공제의 추가 납부 규정이 없어 {year} 과세연도 추가 납부는 없는 것으로 계산")
            continue
        if first < 2023 or first - 1 not in hc or first not in hc or year - first > 2:
            if first < 2023 and first in hc and first - 1 in hc and hc[first][0] > hc[first - 1][0] and year - first <= 2:
                판단.append(f"{first} 과세연도에 늘어난 인원은 고용을 증대시킨 기업에 대한 세액공제(제29조의7) 대상 — 이 도구에 넣지 않음")
            continue
        base = _iec_first(hc[first - 1], hc[first], size, outside)
        if base is None:
            if first == year:
                판단.append(f"{year} 과세연도 상시근로자 수가 직전보다 늘지 않아 새로 생기는 기본공제 없음")
            continue
        nth = year - first + 1
        row = {"최초_공제_과세연도": first, "차수": nth, "전체_증가": num(base["전체_증가"]), "청년등_증가": num(base["청년등_증가"]), "청년등_외_증가": num(base["청년등_외_증가"])}
        y_credit, o_credit, status = base["청년등_공제"], base["청년등_외_공제"], "공제"
        expired, mark = year - first > keep_years, len(판단)      # 공제 기간은 끝났어도 사후관리는 최초 공제 과세연도 종료일부터 2년
        if nth > 1:
            mids = [y for y in range(first + 1, year + 1)]
            if expired and any(y not in hc for y in mids):
                continue
            if any(y not in hc for y in mids):
                return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"{first} 과세연도분의 {nth}차 공제를 보려면 headcounts에 {mids} 과세연도가 모두 있어야 함"]}
            if any(hc[y][0] < hc[first][0] for y in mids):
                y_credit = o_credit = 0
                status = "중단"
                판단.append(f"{first} 과세연도분: 전체 상시근로자 수가 최초 공제 과세연도({num(hc[first][0])}명)보다 줄어 그 해부터 공제하지 않음(제29조의8 사후관리)")
            elif any(hc[y][1] < hc[first][1] for y in mids):
                y_credit = int(base["청년등_증가"] * a_o)
                status = "청년등 외 금액으로 공제"
                lost = min(max(hc[first][1] - hc[y][1] for y in mids), base["청년등_증가"])
                alt = int((base["청년등_증가"] - lost) * a_y) + int(lost * a_o) + o_credit
                row["다른_해석_공제액"] = alt
                판단.append(f"{first} 과세연도분: 청년등상시근로자 수가 최초 공제 과세연도({num(hc[first][1])}명)보다 줄어 청년등 금액(제1항제1호)을 적용하지 않고, 남은 공제연도에는 청년등 증가 인원에도 청년등 외 금액을 적용 — {y_credit + o_credit:,}원. "
                          "같은 문언인 제29조의7에 대한 해석(기획재정부 조세특례제도과-215, 2023.3.6.; 서면-2022-법규법인-4716, 2023.9.4.)을 따른 것. "
                          f"다른 해석(조심2023광8267, 2025.6.12. — 제29조의7): 연령 증가로 청년등이 아니게 된 인원만 청년등 외 금액, 나머지 청년등은 청년등 금액 계속 — {alt:,}원. "
                          "제29조의8에 대한 해석은 근거 없음(국세법령정보시스템 2026-11-15 검색: '통합고용세액공제 청년등 상시근로자 감소 사후관리' 등 4개 검색어 — 해당 해석례 없음), 서면질의 필요")
            # 추가 납부(시행령 제26조의8제4항): 1년 이내는 제1호, 2년 이내는 제2호(제1호 금액 제외, 공제받은 횟수를 곱함)
            amt1, why1 = _iec_recapture(hc, first, first + 1, base, a_y, a_o, 1)
            if nth == 2:
                formula, why, count, period = amt1, why1, 1, "1년 이내(제4항제1호)"
            else:
                count = 1 + (0 if hc[first + 1][0] < hc[first][0] else 1)      # 직전 2년 이내 과세연도에 공제받은 횟수(2차 연도에 전체가 줄어 중단됐으면 1)
                amt2, why = _iec_recapture(hc, first, year, base, a_y, a_o, count)
                formula, period = max(0, amt2 - amt1), "2년 이내(제4항제2호)"
            if formula:
                rec = {"구분": period, "사유": why, "공제받은_횟수": count, "산식_금액": formula}
                if first in taken:
                    cap = sum(v for y, v in taken[first].items() if first <= y < year)
                    pay = min(formula, cap)
                    rec.update({"공제받은_세액_한도": cap, "납부액": pay, "이월액_차감": min(formula - pay, left.get(first, 0))})
                else:
                    pay = formula
                    rec.update({"납부액": pay, "확인": "공제받은 세액(credits_taken)을 넣지 않아 한도를 적용하지 않은 산식 금액"})
                    판단.append(f"{first} 과세연도분 추가 납부: 실제로 공제받은 세액을 넣지 않아 산식 금액 {formula:,}원을 그대로 표시 — 공제받은 세액이 한도이고, 못 쓰고 이월한 금액은 납부 대신 이월액에서 차감")
                row["추가_납부"] = rec
                total_recapture += pay
                if amt1 and nth == 3:
                    판단.append(f"{first} 과세연도분: 2차 연도 감소분으로 계산한 {amt1:,}원은 제외(시행령 제26조의8제4항제2호)")
        if expired:
            del 판단[mark:]
            row.pop("다른_해석_공제액", None)
            if "추가_납부" not in row:
                continue
            y_credit, o_credit, status = 0, 0, "공제 기간 종료(사후관리)"
            판단.append(f"{first} 과세연도분: 공제 기간은 끝났지만 최초 공제 과세연도 종료일부터 2년 안에 인원이 줄어 추가 납부 대상")
        row.update({"청년등_공제": y_credit, "청년등_외_공제": o_credit, "공제액": y_credit + o_credit, "상태": status})
        total_credit += y_credit + o_credit
        rows.append(row)
    extra = {"정규직_전환": 0, "육아휴직_복귀": 0}
    if converted or returned_from_leave:
        per = 13_000_000 if size == "중소기업" else 9_000_000
        if hc[year][0] < hc[year - 1][0]:
            판단.append("상시근로자 수가 직전 과세연도보다 줄어 정규직 전환·육아휴직 복귀 공제는 적용하지 않음(제29조의8 단서)")
        else:
            extra = {"정규직_전환": converted * per, "육아휴직_복귀": returned_from_leave * per}
            if converted:
                판단.append(f"정규직 전환 {converted}명 × {per:,}원 — {year - 1}.6.30. 당시 고용하던 기간제·단시간·파견 근로자를 "
                          + ("2023.12.31.까지" if year == 2023 else "2024.1.1.~12.31.에") + " 전환한 인원만")
            if returned_from_leave:
                판단.append(f"육아휴직 복귀 {returned_from_leave}명 × {per:,}원 — 1년 이상 근무, 육아휴직 연속 6개월 이상, 자녀 1명당 한 차례" + ("(2026.12.31.까지 복직 — 제29조의8제5항)" if year == 2026 else "(2027.12.31.까지 복직 — 제29조의8제5항, 2026.12.22. 개정)" if year == 2027 else ""))
    결과 = {"기본공제": total_credit, "정규직_전환_공제": extra["정규직_전환"], "육아휴직_복귀_공제": extra["육아휴직_복귀"], "공제_대상_세액": total_credit + sum(extra.values())}
    if any("추가_납부" in r for r in rows):
        결과["추가_납부세액"] = total_recapture
    return {"결과": 결과,
            "계산": {"기업": size, "지역": "수도권 밖" if outside else "수도권", "1인당_금액": {"청년등": a_y, "청년등_외": a_o}, "공제_기간": f"최초 공제 과세연도와 그 뒤 {keep_years}년",
                   "최초_공제_과세연도별": rows, "상시근로자": {y: {"전체": num(v[0]), "청년등": num(v[1])} for y, v in sorted(hc.items())}},
            "판단": 판단,
            "근거": ["조세특례제한법 제29조의8제1항부터 제5항까지", "조세특례제한법 시행령 제26조의8(추가 납부는 제4항·제5항)", "조세특례제한법 시행령 제23조제10항·제11항·제13항"]
                    + (["조세특례제한법 제29조의8제1항(2025.12.23. 개정, 2026.1.1. 시행)·시행령 제26조의8제3항(2026.2.27. 신설)", "법률 제21223호 부칙 제34조"] if year == 2026 else [])
                    + (["조세특례제한법 제29조의8제1항·제5항(2026.12.22. 개정, 법률 제22152호)·부칙 제11조", "조세특례제한법 제29조의8제1항(2025.12.23. 개정)·시행령 제26조의8제3항", "법률 제21223호 부칙 제34조"] if year == 2027 else []),
            "주의": ["요건과 과세연도별 적용 여부는 이 도구가 판정하지 않음 — 계산 전에 조문 MCP(korean-tax-mcp)로 그 과세연도 요건을 확인: employment_credit_requirements_guide(year=과세연도, credit='통합고용', workers) — 상시근로자·청년등 범위, 인원 계산, 창업감면·고용증대와의 관계. 원문은 law_article(law_name='조세특례제한법', article='29의8', as_of=과세연도 말)",
                   "공제 대상 세액은 그 과세연도에 공제할 수 있는 금액 — 최저한세 대상이고 못 쓴 금액은 10년 이월(minimum_tax_adjustment의 코드 18S, 전환 1B4, 육아휴직 1B5). 공제받은 세액에는 농어촌특별세 20%(rural_special_tax)",
                   "상시근로자 수(headcounts)는 입력값 — 세는 방법이 과세연도와 공제 차수에 따라 다르므로(2024 과세연도까지는 매월 말 인원 합 ÷ 개월 수, 2025.1.1. 이후 개시 과세연도를 최초 공제연도로 신청하는 분부터 근무개월 수 방식 — 시행령 제26조의8제6항, 2026.2.27. 개정) 조문 MCP employment_credit_requirements_guide(year, credit='통합고용')의 '인원 계산'대로 센 값을 넣을 것. 근로계약 1년 미만, 월 60시간 미만 단시간근로자, 임원, 최대주주와 그 배우자·친족, 원천징수·4대 보험 납부 사실이 없는 사람은 제외. 월 60시간 이상 단시간근로자는 0.5명(요건을 갖추면 0.75명)",
                   "청년등: 15~34세(병역 기간 6년 한도 차감) 정규직, 장애인 등, 근로계약일 현재 60세 이상, 경력단절 여성(2025.3.14. 개정 뒤 경력단절 근로자, 2025.6.30. 시행령 개정으로 북한이탈주민 추가). 최초 공제 과세연도의 청년은 사후관리에서 계속 청년등으로 봄",
                   "창업한 과세연도는 직전 과세연도 인원을 0으로 봄(합병·분할·사업 양수·법인 전환은 승계 인원 조정 — 계산하지 않음). 소비성서비스업은 제외. 기업 규모가 중간에 바뀐 경우와 지역이 섞인 경우는 계산하지 않음",
                   "창업중소기업 감면(제6조)과의 관계: 2024.12.31.까지 창업한 기업은 제7항 추가 감면을 받는 경우에만 함께 적용하지 못하고, 2025.1.1. 이후 창업한 기업은 함께 적용하지 못함(제127조제4항 단서, 법률 제20617호 부칙 제2조)",
                   "추가 납부(인원이 최초 공제 과세연도보다 준 해): 시행령 제26조의8제4항 산식 금액을 실제로 공제받은 세액(credits_taken)을 한도로 그 해 법인세에 더해 납부하고, 남는 금액은 이월된 공제액에서 차감(사전-2020-법령해석소득-0478 — 제29조의7에 대한 해석). "
                   "추가 납부 계산에서는 최초 공제 과세연도에 청년이던 사람을 나이가 넘어도 청년등으로 봄(제5항) — 그 인원은 headcounts의 youth_for_recapture에(과세연도마다 한 값만 받으므로 최초 공제 과세연도가 여럿이고 값이 서로 다르면 연도별로 따로 호출). 제4항제2호가목2)는 문장으로 규정되어 감소 인원 × 1인당 금액 × 공제받은 횟수로 계산",
                   "2026 과세연도: 새로 늘어난 인원은 개정 제29조의8제1항(직전 과세연도 대비 증가 인원 × 청년등 중소 700만·수도권 밖 1,000만·중견 500만·그 밖 300만, 청년등 외 중소 400만·수도권 밖 700만·중견 300만), "
                   "중소기업이 아니면 최소고용증가인원수(중견 5명·그 밖 10명)를 넘어야 하고 제3호 금액을 뺌. 2026 과세연도 인원은 근무개월 수 방식(시행령 제26조의8제6항 → 제11조의2제8항)으로 센 값을 넣을 것. "
                   "2024·2025 증가분의 2차·3차 공제·추가 납부는 종전 규정(법률 제21223호 부칙 제34조). 2022 과세연도 이전 증가분은 제29조의7(employment_increase_credit)"],
            "한계": ([NTS_NOTICE_20260325] if year >= 2025 else [])}


# ── 고용을 증대시킨 기업에 대한 세액공제(조세특례제한법 제29조의7) — 2018~2024 과세연도에 늘어난 인원 ─────────────────
# 근거(2018~2025 각 연말 시행본 대조): 법 제29조의7①(증가 인원 × 1인당 금액, 해당 과세연도와 그 뒤 1년 — 중소·중견 2년)·②(사후관리),
#   시행령 제26조의7③(청년등: 15~29세 정규직, 장애인 등, 2021년부터 60세 이상)·⑤(추가 납부 산식 — 제29조의8과 같은 구조)·⑥, 제127조⑪(통합고용과의 관계).
# 1인당 금액: 2018.12.24. 개정(법률 제16009호) — 청년등 일반 400만·중견 800만·중소 1,100만(수도권 밖 1,200만), 청년등 외 일반 0·중견 450만·중소 700만(수도권 밖 770만).
#   부칙 제13조: 2019.1.1. 이후 과세표준을 신고하는 경우부터 적용 → 12월 결산법인은 2018 과세연도분부터. 그 전에 신고한 2018 과세연도분(300만·700만·1,000만/1,100만, 중소·중견만 1년 더)은 계산하지 않음.
#   2021·2022 과세연도에 수도권 밖에서 늘어난 청년등은 일반 500만·중견 900만·중소 1,300만 — 제29조의7①1호 단서(2021.12.28. 개정, 법률 제18634호)가
#   '2021년 12월 31일이 속하는 과세연도부터 2022년 12월 31일이 속하는 과세연도까지'라고 직접 정함. 국세청 조특법 집행기준 29의7-26의7-1도 2021~2022년.
# 사후관리 식(제29조의7②): 2019.12.31. 개정(법률 제16835호)으로 '공제받은 직전 과세연도 대비'에서 '최초로 공제받은 과세연도 대비'로 바뀜 — 부칙 제17조: 2020.1.1. 이후
#   과세표준을 신고하는 분부터(시행령 제26조의7⑤⑥은 대통령령 제30390호 부칙 제8조·제26조: 2020.2.11. 이후 신고분부터). 이 도구가 다루는 최초 공제 과세연도(2018~, 12월 결산)의
#   감소 과세연도는 2019 과세연도(2020.3. 신고) 이후라 모두 개정 식. 2020.1.1. 전에 신고한 감소 과세연도(12월 결산이 아닌 법인)는 종전 식이라 계산하지 않음.
# 2020년 감소 유예(제29조의7⑤~⑦, 2021.3.16. 신설 — 법률 제17926호 부칙 제2조: 2020.12.31.이 속하는 과세연도 신고분부터): 2018·2019년 최초 공제분이 2020년에 줄면
#   ⑤ 2020년은 추가 납부 없음, 사후관리 기간을 최초 공제 과세연도 종료일부터 3년으로 / ⑥ 2021년에 줄지 않았으면 2021년부터 최초 공제 과세연도 종료일부터 2년(중소·중견 3년)이
#   되는 날이 속하는 과세연도까지 제1항 금액 공제 / ⑦ ⑥ 적용 뒤 2022년에 줄면 3년이 되는 날이 속하는 과세연도 종료일까지 제2항 적용.
#   시행령 제26조의7⑤는 1년 이내(제1호)·2년 이내(제2호) 산식만 있고 3년차 산식이 없음(2021.12.31.·현행 시행본 대조). 해석: 2018년 최초분이 2020년보다 2021년에 더 줄면
#   2020년 추가납부세액을 한도로 추가 납부(서면-2022-법규법인-3938, 2023.9.5.), 유예되는 2020년에 전체는 늘고 청년등만 줄면 청년등 외 금액은 2020년에도 공제(서면-2022-법인-1042, 2023.5.12.).
#   ⑦의 2022년 3년차 추가 납부 산식은 해석례를 찾지 못함(국세법령정보시스템 2026-11-15 검색) — 제2호 산식을 준용한 금액을 표시.
# 청년등만 준 경우 다른 해석: 조심2023광8267(2025.6.12.) — 연령 증가로 청년등이 아니게 된 인원만 제2호 금액, 나머지 청년등은 제1호 금액 계속.
# 해석: 청년등만 줄고 전체가 유지되면 남은 공제연도는 청년등 외 금액(기획재정부 조세특례제도과-215, 2023.3.6.), 추가 납부는 공제받은 세액 한도·나머지는 이월액 차감(사전-2020-법령해석소득-0478),
#   2022년 고용증대 공제분은 2024년까지 제29조의7로 계속 공제하고 2023년 새 증가분은 고용증대와 통합고용 중 선택(서면-2023-법인-1263, 2023.6.8.).
# 2027 과세연도에 멈추는 까닭(조회일 2026-12-26, 법제처 시행본 2026-12-26·2027-01-01·2027-12-31 기준 대조).
_Y2027_ON = "조회일 2026-12-26"
# 지방우대권역: 법 제6조제1항제2호가목1) — '지방우대지수를 반영하여 대통령령으로 정하는 권역'. 시행령 2027.1.1. 시행본의 조문·별표·부칙에 '지방우대' 글자가 없다(ZONE_2027).
_Y2027_WHERE = "시행령 시행본에 권역 규정이 들어오면 korean-tax-mcp law_article(law_name='조세특례제한법 시행령', as_of=해당일)로 확인"
# 제29조의7: 세 기준일 본문이 같다. 제1항 — 새로 늘어난 인원은 '2024년 12월 31일이 속하는 과세연도까지', 공제는 그 과세연도와
#   그 종료일부터 1년(중소·중견 2년)이 되는 날이 속하는 과세연도까지. 제2항 — 사후관리는 최초 공제 과세연도 종료일부터 2년이 되는 날이 속하는 과세연도 종료일까지.
#   12월 결산이면 마지막(2024 과세연도 증가분) 공제·사후관리가 2026 과세연도에 끝난다. 법률 제22152호(2027.1.1. 시행) 부칙에 제29조의7 적용례·경과조치 없음.
EIC_2027 = ("year=2027 — 고용증대 세액공제는 2027 과세연도에 계산할 연차가 남지 않음(12월 결산 기준): 새로 늘어난 인원은 2024년 12월 31일이 속하는 과세연도분까지이고"
            "(조세특례제한법 제29조의7제1항), 공제는 그 과세연도 종료일부터 2년(일반기업 1년)이 되는 날이 속하는 과세연도까지, 사후관리(추가 납부)도 최초 공제 과세연도 종료일부터 "
            "2년이 되는 날이 속하는 과세연도까지(제2항)라 2024 과세연도 증가분도 2026 과세연도에 끝남. 제29조의7은 2027.1.1. 시행본이 2026 시행본과 글자가 같고 "
            f"법률 제22152호 부칙에 이 조의 적용례·경과조치가 없음({_Y2027_ON}). 공제받지 못해 이월된 금액의 2027년 공제는 minimum_tax_adjustment"
            "(법률 제22152호 부칙 제69조: 시행 전에 공제받지 못한 세액상당액의 이월공제는 종전 제144조), 2027 과세연도의 통합고용세액공제는 integrated_employment_credit. 12월 결산이 아닌 법인의 과세연도는 이 도구가 다루지 않음")
# 제24조제1항: 2027.1.1. 시행본에서 기본공제 = 투자금액 × 1)~4) 비율 × 5) 투자지역에 따른 비율(제10조제1항제1호나목 1~4권역 100·110·130·150%), 제3호(임시 투자 세액공제) 삭제.
#   법률 제22152호 부칙 제44조: 시행 전에 개시한 과세연도에 투자한 경우의 기본공제금액은 종전 규정 → 2027.1.1. 이후 개시 과세연도 투자분부터 새 식.
#   권역과 투자지역 판정방법은 대통령령(제24조제5항) — 시행령 제21조 2027.1.1. 시행본은 2026 시행본과 글자가 같고 그 규정이 없음.
IIC_2027 = ("year=2027 — 2027.1.1. 이후 개시하는 과세연도의 투자분부터 기본공제 금액이 '투자금액 × 자산·규모별 비율 × 투자지역에 따른 비율(지방우대권역 1권역 100%·2권역 110%·"
            "3권역 130%·4권역 150%)'로 바뀜(조세특례제한법 제24조제1항제2호가목, 법률 제22152호 2026.12.22. 공포 — 부칙 제44조: 시행 전에 개시한 과세연도에 투자한 경우의 기본공제금액은 종전 규정). "
            "투자지역은 대통령령으로 판정하는데(제10조제1항제1호나목·제24조제5항) "
            f"{ZONE_2027}. {_Y2027_WHERE}. 2026년에 개시해 2027년에 끝나는 과세연도는 fy_start(과세연도 개시일)를 넣으면 종전 규정으로 계산")
IIC_2027_OLD = ("과세연도 개시일 {} — 2027.1.1. 전에 개시한 과세연도에 투자한 경우의 기본공제금액은 종전 규정(법률 제22152호 부칙 제44조)이라 2026 과세연도 율표로 계산. "
                "추가공제(제24조제1항제2호나목: 직전 3년 연평균 초과분의 100분의 10, 기본공제의 2배 한도)는 2027.1.1. 시행본과 2026 시행본의 글자가 같음(조회일 2026-12-26). "
                "2027.1.1. 시행본에서 삭제된 제3호(임시 투자 세액공제)는 2025년 12월 31일이 속하는 과세연도까지라 이 과세연도와 무관")
# 제10조제1항제3호: 2027.1.1. 시행본에서 당기분·증가분 모두 '기업유형별 비율 × 제1호나목 1)~4) 지역 비율(100분의 50 한도)'.
#   부칙 제41조: 시행 전에 개시한 과세연도에 발생한 연구·인력개발비는 종전 규정. 발생 지역 판단과 권역은 대통령령 — 시행령 제9조 2027.1.1. 시행본은 2026 시행본과 글자가 같음.
RND_2027 = ("year=2027 — 2027.1.1. 이후 개시하는 과세연도에 발생한 일반연구·인력개발비부터 공제율이 '기업유형별 비율 × 발생 지역에 따른 비율(지방우대권역 1권역 100%·2권역 110%·"
            "3권역 130%·4권역 150%), 100분의 50 한도'로 바뀜(조세특례제한법 제10조제1항제3호·제1호나목, 법률 제22152호 2026.12.22. 공포 — 부칙 제41조: 시행 전에 개시한 과세연도 발생분은 "
            "종전 규정). 발생 지역은 대통령령으로 판단하는데(제1호나목) "
            f"{ZONE_2027}. {_Y2027_WHERE}. 2026년에 개시해 2027년에 끝나는 과세연도는 fy_start(과세연도 개시일)를 넣으면 종전 규정으로 계산")
RND_2027_OLD = ("과세연도 개시일 {} — 2027.1.1. 전에 개시한 과세연도에 발생한 연구·인력개발비는 종전 규정(법률 제22152호 부칙 제41조)이라 2026 과세연도 공제율로 계산")
# 12월 결산이 아닌 법인: 제29조의7에서 증가분 기한(제1항)은 'N년 12월 31일이 속하는 과세연도' 꼴이고 공제기간(제1항)·사후관리(제2항)는 '종료일부터 n년이 되는 날이 속하는 과세연도' 꼴이다.
#   사업연도가 모두 12개월이면 과세연도를 개시일이 속하는 연도로 세어 12월 결산과 같은 연도가 된다. 12개월이 아닌 사업연도(설립 첫해·사업연도 변경)가 끼면 이 대응이 깨진다.
EIC_2027_FY_OLD = ("year=2027 — 개시일이 2026년인 과세연도는 '2026년 12월 31일이 속하는 과세연도'라, 2024년 12월 31일이 속하는 과세연도(2024년 개시) 증가분의 3차 공제·사후관리 "
                   "연도일 수 있음(조세특례제한법 제29조의7제1항·제2항). 이 도구는 연도를 12월 결산 기준으로 세므로 그대로 계산하지 않음 — year와 headcounts·credits_taken의 연도를 "
                   "과세연도 개시일이 속하는 연도로 바꿔(이 과세연도는 2026) fy_start 없이 다시 계산. 신고일을 기준으로 한 부칙(법률 제16009호 부칙 제13조, 법률 제16835호 부칙 제17조)은 "
                   "12월 결산을 전제로 넣었으므로 2018·2019년에 개시한 과세연도가 걸리면 부칙 원문으로 확인. 개시 연도로 세는 것은 사업연도가 모두 12개월일 때만 맞으므로 "
                   "12개월이 아닌 사업연도(설립 첫해·사업연도 변경)가 끼면 제29조의7제1항·제2항 원문으로 확인")
EIC_2027_FY_NEW = ("year=2027 — 2027.1.1. 이후 개시하는 과세연도에는 고용증대 세액공제로 계산할 연차가 남지 않음: 새로 늘어난 인원은 2024년 12월 31일이 속하는 과세연도분까지이고"
                   "(조세특례제한법 제29조의7제1항), 공제와 사후관리는 그 과세연도 종료일부터 2년이 되는 날이 속하는 과세연도까지라 사업연도가 모두 12개월이면 늦어도 2026년에 개시한 과세연도에서 끝남"
                   "(12개월이 아닌 사업연도(설립 첫해·사업연도 변경)가 끼면 '종료일부터 2년이 되는 날이 속하는 과세연도'가 2027.1.1. 이후 개시 과세연도일 수 있으므로 제29조의7제1항·제2항 원문으로 확인). "
                   f"제29조의7은 2027.1.1. 시행본이 2026 시행본과 글자가 같음({_Y2027_ON}). 이월된 금액의 공제는 minimum_tax_adjustment"
                   "(법률 제22152호 부칙 제69조: 시행 전에 공제받지 못한 세액상당액의 이월공제는 종전 제144조), 통합고용세액공제는 integrated_employment_credit")


def _eic_amt(first, size, outside):
    youth = {"일반": 4_000_000, "중견기업": 8_000_000, "중소기업": 12_000_000 if outside else 11_000_000}[size]
    if outside and first in (2021, 2022):
        youth = {"일반": 5_000_000, "중견기업": 9_000_000, "중소기업": 13_000_000}[size]
    other = {"일반": 0, "중견기업": 4_500_000, "중소기업": 7_700_000 if outside else 7_000_000}[size]
    return youth, other


def _fy_2027(year, fy_start, name="fy_start"):
    """2027 과세연도와 과세연도 개시일(fy_start)을 받아 2027.1.1. 경계를 가른다.
    돌려주는 값: (갈래, 오류 문구) — 갈래는 None(개시일 없음·경계와 무관) | '종전'(2026년에 개시해 2027년에 끝나는 과세연도) | '개정'(2027.1.1. 이후 개시)."""
    if fy_start in (None, ""):
        return None, None
    try:
        if not isinstance(fy_start, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fy_start):
            raise ValueError(fy_start)     # 파이썬 3.11부터 fromisoformat이 '20260701' 꼴도 받아 판마다 갈리지 않게
        d = date.fromisoformat(fy_start)
    except (TypeError, ValueError):
        return None, f"{name}={fy_start!r} — 과세연도 개시일 YYYY-MM-DD"
    if isinstance(year, bool) or not isinstance(year, int):
        return None, None
    if year == 2027:
        if date(2026, 1, 2) <= d <= date(2026, 12, 31):
            return "종전", None
        if date(2027, 1, 1) <= d <= date(2027, 12, 31):
            return "개정", None
        return None, f"{name}={fy_start} — 2027년에 끝나거나 시작하는 과세연도의 개시일은 2026.1.2.~2027.12.31."
    if d.year != year:
        return None, (f"{name}={fy_start} — 개시일의 연도가 year={year}와 다름. {name}는 2027.1.1. 경계(2026년에 개시해 2027년에 끝나는 과세연도)를 가르는 데만 쓰고, "
                      "그 밖의 과세연도는 12월 결산 기준 연도표라 개시일로 가르지 않음")
    return None, None


def employment_increase_credit(year, size, headcounts, outside_capital_area=False, credits_taken=None, carryforward_left=None, only_first_years=None, fy_start=None):
    from fractions import Fraction as F
    문제 = []
    갈래, bad = _fy_2027(year, fy_start)
    if bad:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [bad]}
    if year == 2027 and not isinstance(year, bool):
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [EIC_2027_FY_OLD if 갈래 == "종전" else EIC_2027_FY_NEW if 갈래 == "개정" else EIC_2027]}
    if not isinstance(year, int) or isinstance(year, bool) or not 2018 <= year <= 2026:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"year={year!r} — 2018~2026 과세연도(새로 늘어난 인원은 2024 과세연도분까지, 2025·2026은 앞 해 분의 2차·3차 공제만). 2017년 이전은 다른 제도라 계산하지 않음"]}
    if size not in ("중소기업", "중견기업", "일반"):
        문제.append(f"size={size!r} — 중소기업 | 중견기업 | 일반")
    hc, tr = {}, lambda v: F(int(F(str(v)) * 100), 100)
    if not isinstance(headcounts, list) or not headcounts:
        문제.append("headcounts — [{year, total(상시근로자 수), youth(청년등상시근로자 수), youth_for_recapture?}] 해당 과세연도와 직전 과세연도는 반드시")
    for i, h in enumerate(headcounts if isinstance(headcounts, list) else []):
        h = h or {}
        y, t, yo = h.get("year"), h.get("total"), h.get("youth")
        yr_ = h.get("youth_for_recapture", yo)
        if (not isinstance(y, int) or isinstance(y, bool) or any(isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 for v in (t, yo, yr_)) or yo > t or yr_ < yo or yr_ > t):
            문제.append(f"headcounts[{i}] — {{year, total, youth(전체 이하), youth_for_recapture?(youth 이상·total 이하)}}, 인원은 매월 말 인원 합 ÷ 개월 수")
        else:
            hc[y] = (tr(t), tr(yo), tr(yr_))
    taken, left = {}, {}
    for i, c in enumerate(credits_taken or []):
        c = c or {}
        if not isinstance(c.get("first_year"), int) or not isinstance(c.get("year"), int) or not _won(c.get("amount"), f"credits_taken[{i}].amount", 문제):
            문제.append(f"credits_taken[{i}] — {{first_year, year, amount(그 해에 실제로 공제받은 세액, 원)}}")
        else:
            taken.setdefault(c["first_year"], {})[c["year"]] = taken.get(c["first_year"], {}).get(c["year"], 0) + c["amount"]
    for i, c in enumerate(carryforward_left or []):
        c = c or {}
        if not isinstance(c.get("first_year"), int) or not _won(c.get("amount"), f"carryforward_left[{i}].amount", 문제):
            문제.append(f"carryforward_left[{i}] — {{first_year, amount(이월된 세액, 원)}}")
        else:
            left[c["first_year"]] = left.get(c["first_year"], 0) + c["amount"]
    if only_first_years is not None and (not isinstance(only_first_years, list) or any(isinstance(v, bool) or not isinstance(v, int) for v in only_first_years)):
        문제.append("only_first_years — 이 공제를 적용한 최초 공제 과세연도 목록(예: [2021, 2022]). 비우면 2018~2024년에 늘어난 해 전부")
    if not 문제 and (year not in hc or year - 1 not in hc):
        문제.append(f"headcounts에 {year - 1}·{year} 과세연도가 모두 있어야 함(창업한 해면 직전 과세연도를 0으로)")
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
    outside = bool(outside_capital_area)
    keep_years = 2 if size in ("중소기업", "중견기업") else 1
    num = lambda x: float(x) if x.denominator != 1 else int(x)
    rows, 판단, total_credit, total_recapture = [], [], 0, 0
    def dec(first, y):      # 최초 공제 과세연도보다 전체 또는 청년등이 줄었는지
        return hc[y][0] < hc[first][0] or hc[y][1] < hc[first][1]

    def record(row, first, formula, why, count, period):
        nonlocal total_recapture
        rec = {"구분": period, "사유": why, "공제받은_횟수": count, "산식_금액": formula}
        if first in taken:
            cap = sum(v for y, v in taken[first].items() if first <= y < year)
            pay = min(formula, cap)
            rec.update({"공제받은_세액_한도": cap, "납부액": pay, "이월액_차감": min(formula - pay, left.get(first, 0))})
        else:
            pay = formula
            rec.update({"납부액": pay, "확인": "공제받은 세액(credits_taken)을 넣지 않아 한도를 적용하지 않은 산식 금액"})
        row["추가_납부"] = rec
        total_recapture += pay

    firsts = [year, year - 1, year - 2]
    if year - 3 in (2018, 2019) and all(y in hc for y in range(year - 4, year + 1)) and dec(year - 3, 2020):
        firsts.append(year - 3)      # 2020 사후관리 유예로 사후관리·공제 기간이 1년 늘어난 최초 공제분
    for first in firsts:
        if only_first_years is not None and first not in only_first_years:
            continue
        if not 2018 <= first <= 2024 or first - 1 not in hc or first not in hc or year - first > 3:
            if first == year and year >= 2025:
                판단.append("2025 과세연도부터 새로 늘어난 인원은 이 공제 대상이 아님(적용기한 2024.12.31.이 속하는 과세연도) — 통합고용세액공제(integrated_employment_credit)")
            continue
        inc = hc[first][0] - hc[first - 1][0]
        if inc <= 0:
            if first == year:
                판단.append(f"{year} 과세연도 상시근로자 수가 직전보다 늘지 않아 새로 생기는 공제 없음")
            continue
        a_y, a_o = _eic_amt(first, size, outside)
        base = {"전체_증가": inc, "청년등_증가": min(max(hc[first][1] - hc[first - 1][1], F(0)), inc),
                "청년등_외_증가": min(max((hc[first][0] - hc[first][1]) - (hc[first - 1][0] - hc[first - 1][1]), F(0)), inc)}
        nth = year - first + 1
        full = (int(base["청년등_증가"] * a_y), int(base["청년등_외_증가"] * a_o))
        y_credit, o_credit, status = full[0], full[1], "공제"
        row = {"최초_공제_과세연도": first, "차수": nth, "전체_증가": num(base["전체_증가"]), "청년등_증가": num(base["청년등_증가"]), "청년등_외_증가": num(base["청년등_외_증가"]),
               "1인당_금액": {"청년등": a_y, "청년등_외": a_o}}
        expired, mark = year - first > keep_years, len(판단)      # 공제 기간은 끝났어도 사후관리는 최초 공제 과세연도 종료일부터 2년
        mids = list(range(first + 1, year + 1))
        if nth > 1 and any(y not in hc for y in mids):
            if expired:
                continue
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"{first} 과세연도분의 {nth}차 공제를 보려면 headcounts에 {mids} 과세연도가 모두 있어야 함"]}

        def stopped(upto):      # 제2항 전단: 전체가 준 해가 있으면 중단, 청년등만 줄었으면 청년등 외 금액
            ys = range(first + 1, upto + 1)
            if any(hc[y][0] < hc[first][0] for y in ys):
                return 0, 0, "중단"
            if any(hc[y][1] < hc[first][1] for y in ys):
                return int(base["청년등_증가"] * a_o), full[1], "청년등 외 금액으로 공제"
            return full[0], full[1], "공제"

        def aged_out_alt(upto):      # 조심2023광8267: 줄어든 청년등 인원만 청년등 외 금액, 나머지 청년등은 청년등 금액
            lost = min(max(hc[first][1] - hc[y][1] for y in range(first + 1, upto + 1)), base["청년등_증가"])
            return int((base["청년등_증가"] - lost) * a_y) + int(lost * a_o) + full[1]

        if first in (2018, 2019) and year >= 2020 and dec(first, 2020):
            # ── 2020 사후관리 유예(제29조의7제5항~제7항) ──
            last6 = first + (3 if keep_years == 2 else 2)      # 제6항으로 공제하는 마지막 과세연도
            recap = lambda at, count: _iec_recapture(hc, first, at, base, a_y, a_o, count)
            if year == 2020:
                y_credit, o_credit, status = stopped(2020) if not expired else (0, 0, "공제 기간 종료(사후관리 유예)")
                판단.append(f"{first} 과세연도분: 2020 과세연도에 최초 공제 과세연도보다 인원이 줄었지만 2020 과세연도는 추가 납부하지 않고, 사후관리 기간이 최초 공제 과세연도 종료일부터 3년이 되는 날이 속하는 "
                          f"{first + 3} 과세연도까지로 늘어남(제29조의7제5항, 2020.12.31.이 속하는 과세연도 신고분부터 — 법률 제17926호 부칙 제2조)")
                if status == "청년등 외 금액으로 공제":
                    판단.append(f"{first} 과세연도분: 전체는 줄지 않고 청년등만 줄어 2020 과세연도에도 청년등 외 금액으로 공제(서면-2022-법인-1042, 2023.5.12.)")
            elif year == 2021 and not dec(first, 2021):
                if year <= last6:
                    y_credit, o_credit, status = full[0], full[1], "공제(제6항 — 2021년 인원 회복)"
                    판단.append(f"{first} 과세연도분: 2021 과세연도 인원이 최초 공제 과세연도보다 줄지 않아 제1항 금액을 2021 과세연도부터 {last6} 과세연도까지 공제(제29조의7제6항)")
                else:
                    y_credit, o_credit, status = 0, 0, "공제 기간 종료"
                    판단.append(f"{first} 과세연도분: 2021 과세연도에 인원을 회복했지만 중소·중견기업이 아니면 제6항 공제 기간이 최초 공제 과세연도 종료일부터 2년({last6} 과세연도)까지라 2021 과세연도 공제 없음, 추가 납부도 없음")
            elif year == 2021:
                y_credit, o_credit, status = stopped(2021) if not expired else (0, 0, "공제 기간 종료(사후관리)")
                if first == 2019:      # 2년 이내 — 2020년분 제1호 금액은 유예로 없음
                    count = 1 + (0 if hc[2020][0] < hc[first][0] else 1)
                    formula, why = recap(2021, count)
                    period = "2년 이내(시행령 제26조의7제5항제2호 — 2020 과세연도분은 유예되어 제외할 제1호 금액 없음)"
                else:                  # 2018년 최초분의 3년차 — 2020년에 유예된 금액 한도
                    count = 1 + (0 if hc[2019][0] < hc[first][0] else 1)
                    amt1 = recap(2019, 1)[0]
                    f20, f21 = max(0, recap(2020, count)[0] - amt1), max(0, recap(2021, count)[0] - amt1)
                    formula, why = min(f20, f21), recap(2021, count)[1]
                    period = "3년 이내(제29조의7제5항 — 2020 과세연도에 유예된 추가납부세액 한도, 서면-2022-법규법인-3938)"
                    row["유예_계산"] = {"2020_유예된_금액": f20, "2021_감소_기준_금액": f21}
                    판단.append(f"{first} 과세연도분: 2021 과세연도에도 인원이 줄어 추가 납부 — 2021년 감소 기준 {f21:,}원과 2020년에 유예된 {f20:,}원 중 적은 금액(서면-2022-법규법인-3938, 2023.9.5.: 2020년 추가납부세액을 한도로 추가 납부)")
                if formula:
                    record(row, first, formula, why, count, period)
            elif year == 2022 and not dec(first, 2021):      # 제6항 적용 뒤
                if dec(first, 2022):                          # 제7항 → 제2항
                    y_credit, o_credit, status = ((0, 0, "중단") if hc[2022][0] < hc[first][0] else (int(base["청년등_증가"] * a_o), full[1], "청년등 외 금액으로 공제")) if year <= last6 else (0, 0, "공제 기간 종료(사후관리)")
                    count = (0 if hc[2020][0] < hc[first][0] else 1) + 1      # 직전 2년(2020·2021 과세연도)에 공제받은 횟수
                    formula, why = recap(2022, count)
                    if formula:
                        record(row, first, formula, why, count, "3년 이내(제29조의7제7항 — 시행령에 3년차 산식이 없어 제26조의7제5항제2호 산식을 준용)")
                        판단.append(f"{first} 과세연도분: 제6항으로 공제받은 뒤 2022 과세연도에 인원이 줄어 제2항 적용(제29조의7제7항). 3년차 추가 납부 산식은 시행령에 없어 제2호 산식(감소 인원 × 1인당 금액 × 직전 2년 공제 횟수 {count})을 준용 — "
                                  "근거 없음(국세법령정보시스템 2026-11-15 검색: '고용증대 사후관리 유예', '제29조의7제7항' — 해당 해석례 없음), 서면질의 필요. 어느 산식이든 실제로 공제받은 세액이 한도")
                elif year <= last6:
                    y_credit, o_credit, status = full[0], full[1], "공제(제6항)"
                    판단.append(f"{first} 과세연도분: 2021·2022 과세연도 모두 최초 공제 과세연도보다 줄지 않아 제6항 공제를 {last6} 과세연도까지 계속")
                else:
                    y_credit, o_credit, status = 0, 0, "공제 기간 종료"
            else:      # 2022 과세연도, 2021년에 이미 감소(제5항으로 3년까지 제2항 적용)
                y_credit, o_credit, status = 0, 0, "공제 기간 종료(사후관리)"
                count = 1 + (0 if hc[2020][0] < hc[first][0] else 1)
                extra = max(0, recap(2022, count)[0] - recap(2021, count)[0])
                row["유예_계산"] = {"2022_추가_감소분_제2호_산식_준용": extra}
                판단.append(f"{first} 과세연도분: 2022 과세연도는 늘어난 사후관리 기간(3년) 안이지만 시행령에 3년차 산식이 없고, 추가 납부 대상 금액은 2021 과세연도(2년 이내, 제2호)에 계산됨 — 2022년에 더 줄어든 인원분은 납부액에 넣지 않음. "
                          f"제2호 산식을 준용하면 {extra:,}원(2021년 금액 초과분). 근거 없음(국세법령정보시스템 2026-11-15 검색 — 2018년 최초분에 대한 서면-2022-법규법인-3938만 있음), 서면질의 필요")
            row.update({"청년등_공제": y_credit, "청년등_외_공제": o_credit, "공제액": y_credit + o_credit, "상태": status, "사후관리_유예": "제29조의7제5항~제7항"})
            total_credit += y_credit + o_credit
            rows.append(row)
            continue
        if year - first > 2:
            continue
        if nth > 1:
            y_credit, o_credit, status = stopped(year)
            if status == "중단":
                판단.append(f"{first} 과세연도분: 전체 상시근로자 수가 최초 공제 과세연도({num(hc[first][0])}명)보다 줄어 그 해부터 공제하지 않음(제29조의7제2항)")
            elif status != "공제":
                alt = aged_out_alt(year)
                row["다른_해석_공제액"] = alt
                판단.append(f"{first} 과세연도분: 청년등상시근로자 수가 최초 공제 과세연도({num(hc[first][1])}명)보다 줄어 남은 공제연도에는 청년등 증가 인원에도 청년등 외 금액을 적용(기획재정부 조세특례제도과-215, 2023.3.6.) — {y_credit + o_credit:,}원. "
                          f"다른 해석: 연령 증가로 청년등이 아니게 된 인원만 청년등 외 금액, 나머지 청년등은 청년등 금액 계속(조심2023광8267, 2025.6.12.) — {alt:,}원(줄어든 청년등 인원이 모두 연령 증가 때문일 때)")
            amt1, why1 = _iec_recapture(hc, first, first + 1, base, a_y, a_o, 1)
            if nth == 2:
                formula, why, count, period = amt1, why1, 1, "1년 이내(시행령 제26조의7제5항제1호)"
            else:
                count = 1 + (0 if hc[first + 1][0] < hc[first][0] else 1)
                amt2, why = _iec_recapture(hc, first, year, base, a_y, a_o, count)
                formula, period = max(0, amt2 - amt1), "2년 이내(시행령 제26조의7제5항제2호)"
            if formula:
                record(row, first, formula, why, count, period)
        if expired:
            del 판단[mark:]
            row.pop("다른_해석_공제액", None)
            if "추가_납부" not in row:
                continue
            y_credit, o_credit, status = 0, 0, "공제 기간 종료(사후관리)"
            판단.append(f"{first} 과세연도분: 공제 기간은 끝났지만 최초 공제 과세연도 종료일부터 2년 안에 인원이 줄어 추가 납부 대상")
        row.update({"청년등_공제": y_credit, "청년등_외_공제": o_credit, "공제액": y_credit + o_credit, "상태": status})
        total_credit += y_credit + o_credit
        rows.append(row)
    if year in (2023, 2024) and any(r["최초_공제_과세연도"] == year for r in rows):
        판단.append(f"{year} 과세연도에 새로 늘어난 인원은 이 공제와 통합고용세액공제 중 하나만 선택(제127조제11항) — integrated_employment_credit와 비교. 앞 해 분의 2차·3차 공제는 이 공제로 계속(서면-2023-법인-1263, 2023.6.8.)")
    결과 = {"공제_대상_세액": total_credit}
    if any("추가_납부" in r for r in rows):
        결과["추가_납부세액"] = total_recapture
    return {"결과": 결과,
            "계산": {"기업": size, "지역": "수도권 밖" if outside else "수도권", "공제_기간": f"최초 공제 과세연도와 그 뒤 {keep_years}년", "최초_공제_과세연도별": rows,
                   "상시근로자": {y: {"전체": num(v[0]), "청년등": num(v[1])} for y, v in sorted(hc.items())}},
            "판단": 판단,
            "근거": ["조세특례제한법 제29조의7제1항·제2항", "조세특례제한법 시행령 제26조의7제3항·제5항·제6항", "조세특례제한법 제127조제11항", "법률 제16009호 부칙 제13조"]
                    + (["조세특례제한법 제29조의7제5항부터 제7항까지(2021.3.16. 신설), 법률 제17926호 부칙 제2조"] if any("사후관리_유예" in r for r in rows) else []),
            "주의": ["요건과 과세연도별 적용 여부는 이 도구가 판정하지 않음 — 계산 전에 조문 MCP(korean-tax-mcp)로 그 과세연도 요건을 확인: employment_credit_requirements_guide(year=과세연도, credit='고용증대', workers) — 상시근로자·청년등 범위, 인원 계산, 창업감면과의 관계. 원문은 law_article(law_name='조세특례제한법', article='29의7', as_of=과세연도 말)",
                   "청년등은 15~29세 정규직(병역 기간 6년 한도 차감) — 통합고용세액공제(34세)와 다름. 장애인 등 포함, 60세 이상은 2021년부터. 상시근로자 범위와 인원 계산(매월 말 인원 합 ÷ 개월 수, 100분의 1 미만 버림)은 통합고용과 같음",
                   "1인당 금액은 2019.1.1. 이후 신고분 기준(12월 결산법인의 2018 과세연도분부터). 2021·2022 과세연도에 수도권 밖에서 늘어난 청년등은 일반 500만·중견 900만·중소 1,300만원(제29조의7제1항제1호 단서: 2021.12.31.이 속하는 과세연도부터 2022.12.31.이 속하는 과세연도까지, 2021.12.28. 개정)",
                   "최저한세 대상이고 못 쓴 금액은 10년 이월(minimum_tax_adjustment 코드 18F). 공제받은 세액에는 농어촌특별세 20%(rural_special_tax, 조문 '제29조의7'). 창업중소기업 감면(제6조)과는 제7항 추가 감면을 받는 경우에만 함께 적용하지 못함",
                   "추가 납부는 실제로 공제받은 세액(credits_taken)을 한도로 하고 남는 금액은 이월액에서 차감(사전-2020-법령해석소득-0478). 추가 납부 계산용 청년등 인원은 youth_for_recapture(시행령 제26조의7제6항) — 과세연도마다 한 값만 받으므로 최초 공제 과세연도가 여럿이고 값이 서로 다르면 연도별로 따로 호출",
                   "2020 과세연도에 인원이 줄어든 2018·2019년 최초 공제분은 사후관리 유예(제29조의7제5항~제7항)로 계산 — 2020년 추가 납부 없음, 2021년에 회복하면 공제 재개, 다시 줄면 추가 납부. "
                   "앞 해에 이 특례로 추가 납부를 미뤘는지는 headcounts로만 판단하므로 2018년부터의 인원을 모두 넣을 것",
                   "사후관리 식은 2020.1.1. 이후 신고분 기준(최초 공제 과세연도 대비 — 법률 제16835호 부칙 제17조). 2020.1.1. 전에 신고한 감소 과세연도(12월 결산이 아닌 법인)의 종전 식(공제받은 직전 과세연도 대비)과 "
                   "2019.1.1. 전에 신고한 2018 과세연도분, 합병·분할 승계 인원 조정, 규모·지역이 중간에 바뀐 경우는 계산하지 않음"]}


# ── 통합투자세액공제(조세특례제한법 제24조) — 2021~2026 과세연도 ────────────────────────────────────────────
# 근거(2021~2025 각 연말과 2026.11.12. 시행본 대조): 법 제24조①2호(기본공제·추가공제)·3호(임시 투자 세액공제, 2023~2025 과세연도),
#   시행령 제21조①(소비성서비스업, 부동산임대 및 공급업 제외)·⑦(투자금액)·⑧(직전 3년간 연평균 투자금액)·⑨(평균이 없으면 추가공제 없음), 제130조(수도권과밀억제권역 증설투자 배제).
# 부칙: 국가전략기술 시설은 2021.7.1. 이후 투자분부터(법률 제18634호 부칙 제7조), 15%·25%는 2023.1.1. 이후 투자분부터(제19328호 부칙 제3조),
#   2023 임시는 2023.12.31.이 속하는 과세연도 투자분(같은 부칙 제3조③), 2024 임시는 2025.1.1. 이후 신고분부터·2025 임시는 2025.1.1. 이후 개시 과세연도 투자분(2025.3.14. 개정 부칙 제4조②③),
#   반도체·연구개발시설은 2025.1.1. 이후 투자분부터(같은 부칙 제4조①).
# 기본공제율(%) — (일반기업, 중견기업, 중소기업). 2025년부터 '중소기업 졸업 뒤 3년'(최초로 중소기업에 해당하지 않게 된 과세연도 개시일부터 3년 안에 끝나는 과세연도) 구간 추가.
_IIC_MAIN = {
    2021: {"일반": (1, 3, 10), "신성장": (3, 5, 12), "국가전략": (6, 8, 16)},
    2022: {"일반": (1, 3, 10), "신성장": (3, 5, 12), "국가전략": (6, 8, 16)},
    2023: {"일반": (1, 5, 10), "신성장": (3, 6, 12), "국가전략": (15, 15, 25)},
    2024: {"일반": (1, 5, 10), "신성장": (3, 6, 12), "국가전략": (15, 15, 25)},
}
_IIC_2025 = {"일반": {"일반": 1, "중견기업": 5, "졸업 뒤 3년": "7.5", "중소기업": 10}, "신성장": {"일반": 3, "중견기업": 6, "졸업 뒤 3년": 9, "중소기업": 12},
             "국가전략": {"일반": 15, "중견기업": 15, "졸업 뒤 3년": 20, "중소기업": 25}, "반도체": {"일반": 20, "중견기업": 20, "졸업 뒤 3년": 25, "중소기업": 30}}
_IIC_TEMP = {2023: {"일반": (3, 7, 12), "신성장": (6, 10, 18)}, 2024: {"일반": (1, 7, 12), "신성장": (3, 8, 14)}, 2025: {"일반": (1, 7, 12), "신성장": (3, 8, 14)}}
_IIC_SIZE = {"일반": 0, "중견기업": 1, "중소기업": 2}


def _iic_rate(year, kind, size, temp):
    from fractions import Fraction as F
    if temp and kind in _IIC_TEMP[year]:
        return None if size == "졸업 뒤 3년" else F(_IIC_TEMP[year][kind][_IIC_SIZE[size]], 100)      # 제3호에는 중소·중견·그 밖 율만 — 졸업 기업은 graduate_status로
    if year >= 2025:
        return F(str(_IIC_2025[kind][size])) / 100
    return F(_IIC_MAIN[year][kind][_IIC_SIZE[size]], 100)


def integrated_investment_credit(year, size, investments, prior3_total=0, history_months=None, months=12, in_overconcentration_zone=False, expansion=False,
                                 graduated_year=None, graduate_status=None, fy_start=None):
    """year 2020: 법률 제17759호 부칙 제4조제1항 — 제24조 개정규정은 2021.1.1. 이후 과세표준을 신고하는 경우부터 적용하므로
    2021.1.1. 이후 신고하는 2020 과세연도분도 통합투자세액공제 가능(2021 율표, 국가전략기술 구분 없음). 부칙 제36조: 2021.12.31.까지 투자 완료분은
    종전 공제(제5조·제25조 등)를 받을 수 있되, 그러면 다른 자산에 통합투자세액공제를 적용하지 못함.
    '졸업 뒤 3년' 율(7.5%·9%·20%·25%): 법률 제20617호 부칙 제5조제2항 — 2025.1.1. 이후 개시하는 과세연도에 최초로 중소기업에 해당하지 않게 된 경우부터.
    graduated_year(최초로 중소기업에 해당하지 않게 된 과세연도)가 2025 전이면 중견기업 율(중견기업 요건을 갖추지 못하면 size='일반'로)."""
    from fractions import Fraction as F
    문제 = []
    갈래, bad = _fy_2027(year, fy_start)
    if bad:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [bad]}
    if year == 2027 and not isinstance(year, bool):
        if 갈래 != "종전":
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [IIC_2027 + (f" (fy_start={fy_start} — 2027.1.1. 이후 개시)" if 갈래 == "개정" else "")]}
        r = integrated_investment_credit(2026, size, investments, prior3_total, history_months, months, in_overconcentration_zone, expansion, graduated_year, graduate_status)
        if "error" not in r:
            r["판단"] = [IIC_2027_OLD.format(fy_start)] + list(r["판단"])
        return r
    if not isinstance(year, int) or isinstance(year, bool) or not 2020 <= year <= 2026:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"year={year!r} — 2020~2026 과세연도(통합투자세액공제는 2021.1.1. 이후 신고분부터 — 법률 제17759호 부칙 제4조제1항. 2019 과세연도 이전은 자산별 투자세액공제라 계산하지 않음)"]}
    sizes = ("중소기업", "중견기업", "일반") + (("졸업 뒤 3년",) if year >= 2025 else ())
    if size not in sizes:
        문제.append(f"size={size!r} — {' | '.join(sizes)}" + ("" if year >= 2025 else " ('졸업 뒤 3년' 구간은 2025 과세연도부터)"))
    if graduated_year is not None and (isinstance(graduated_year, bool) or not isinstance(graduated_year, int) or graduated_year > year):
        문제.append(f"graduated_year={graduated_year!r} — 최초로 중소기업에 해당하지 않게 된 과세연도(정수, 해당 과세연도 이하)")
    elif graduated_year is not None and size != "졸업 뒤 3년":
        문제.append("graduated_year — size='졸업 뒤 3년'일 때만")
    if graduate_status is not None and (graduate_status not in ("중견기업", "일반") or size != "졸업 뒤 3년"):
        문제.append("graduate_status — size='졸업 뒤 3년'일 때 그 기업이 지금 중견기업인지(중견기업 | 일반). 임시 투자 세액공제(제24조제1항제3호) 율을 정하는 데 씀")
    kinds = ("일반", "신성장") + (("국가전략",) if year >= 2021 else ()) + (("반도체",) if year >= 2025 else ())
    inv = {}
    if not isinstance(investments, list) or not investments:
        문제.append("investments — [{kind(일반|신성장|국가전략|반도체), amount(그 과세연도 투자금액, 원)}] 1건 이상")
    for i, it in enumerate(investments if isinstance(investments, list) else []):
        it = it or {}
        if it.get("kind") not in kinds:
            문제.append(f"investments[{i}].kind={it.get('kind')!r} — {' | '.join(kinds)}" + ("" if year >= 2025 else " (반도체 구분은 2025.1.1. 이후 투자분부터)")
                      + (" (국가전략기술 시설은 2021.7.1. 이후 투자분부터 — 법률 제18634호 부칙 제7조)" if year == 2020 else ""))
        elif _won(it.get("amount"), f"investments[{i}].amount", 문제):
            inv[it["kind"]] = inv.get(it["kind"], 0) + it["amount"]
    _won(prior3_total, "prior3_total(직전 3년간 투자한 금액의 합계)", 문제)
    if history_months is not None and (isinstance(history_months, bool) or not isinstance(history_months, int) or not 1 <= history_months <= 36):
        문제.append("history_months — 투자금액이 처음 생긴 과세연도 개시일부터 해당 과세연도 개시일까지의 개월 수(36 미만일 때만, 1~36)")
    if isinstance(months, bool) or not isinstance(months, int) or not 1 <= months <= 12:
        문제.append("months — 해당 과세연도 개월 수(1~12)")
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
    판단 = []
    rate_year = 2021 if year == 2020 else year      # 2020 과세연도(2021.1.1. 이후 신고분)는 제24조 개정규정(2021 시행) 율표
    졸업_주의 = None
    if size == "졸업 뒤 3년":
        if graduated_year is None:
            졸업_주의 = ("graduated_year(최초로 중소기업에 해당하지 않게 된 과세연도) 미입력 — '졸업 뒤 3년' 율로 계산. 이 율은 2025.1.1. 이후 개시하는 과세연도에 "
                     "처음 졸업한 경우부터(법률 제20617호 부칙 제5조제2항) — 2024 과세연도 이전에 졸업했으면 graduated_year를 넣거나 size='중견기업'(요건 미충족이면 '일반')으로 다시 계산하세요")
            판단.append(졸업_주의)
        elif graduated_year < 2025:
            size = "중견기업"
            판단.append(f"최초로 중소기업에 해당하지 않게 된 과세연도 {graduated_year} — 2025.1.1. 이후 개시 과세연도 졸업이 아니라 '졸업 뒤 3년' 율을 적용하지 않고 중견기업 율로 계산"
                      "(법률 제20617호 부칙 제5조제2항). 중견기업 요건을 갖추지 못하면 size='일반'으로 다시 계산하세요")
        else:
            판단.append(f"최초로 중소기업에 해당하지 않게 된 과세연도 {graduated_year} — 2025.1.1. 이후 개시 과세연도 졸업이라 '졸업 뒤 3년' 율(법률 제20617호 부칙 제5조제2항)")
    if year == 2020:
        판단.append("2020 과세연도: 2021.1.1. 이후 과세표준을 신고하는 경우 통합투자세액공제 적용(법률 제17759호 부칙 제4조제1항) — 2021 율표로 계산. "
                  "2021.12.31.까지 투자를 완료한 분은 종전 공제(제5조 중소기업 등 투자세액공제, 제25조 특정시설 투자세액공제 등)를 대신 받을 수 있고, 그러면 다른 공제대상 자산에 통합투자세액공제를 적용하지 못함(같은 부칙 제36조) — 종전 공제는 계산하지 않음")
    if in_overconcentration_zone and (expansion or size != "중소기업"):
        why = ("수도권과밀억제권역 안 사업장의 증설투자는 통합투자세액공제를 적용하지 않음(조세특례제한법 제130조제1항)" if size == "중소기업"
               else "중소기업이 아닌 자가 1990.1.1. 이후 수도권과밀억제권역에 새로 설치·이전한 사업장의 사업용 고정자산은 통합투자세액공제를 적용하지 않음(제130조제2항)")
        return {"결과": {"기본공제": 0, "추가공제": 0, "공제_대상_세액": 0, "적용": "배제"}, "계산": {"투자금액": inv}, "판단": [why],
                "근거": ["조세특례제한법 제130조", "조세특례제한법 제24조"],
                "주의": ["산업단지·공업지역 안 증설투자와 시행령이 정하는 사업용 고정자산(제130조 단서)은 배제되지 않음 — 해당하면 in_overconcentration_zone을 false로 넣어 계산",
                       "증설투자가 아닌 대체투자는 중소기업이면 공제 대상. 증설·대체 구분과 1989.12.31. 이전부터 사업하던 사업장인지는 이 도구가 판정하지 않음"]}
    total = sum(inv.values())
    base_total = prior3_total if not history_months or history_months >= 36 else int(F(prior3_total) * 36 / history_months)
    avg = F(base_total, 3) * months / 12
    excess = max(F(0), total - avg) if avg > 0 else F(0)
    if avg == 0:
        판단.append("직전 3년간 연평균 투자금액이 없어 추가공제 없음(시행령 제21조제9항)")
    elif history_months and history_months < 36:
        판단.append(f"투자 이력이 {history_months}개월이라 그 기간 투자액 {prior3_total:,}원을 36개월로 환산({base_total:,}원)해 3년 합계로 봄(시행령 제21조제8항)")

    def scheme(temp, as_size=None):
        rows, basic = [], F(0)
        for k, a in inv.items():
            # as_size: 졸업 기업의 임시 공제(제3호) 율을 볼 지위. 국가전략·반도체 시설은 제3호가 제2호가목 금액을 그대로 쓰므로 원래 구간 율
            r = _iic_rate(rate_year, k, as_size if as_size and k in _IIC_TEMP.get(rate_year, {}) else size, temp)
            if r is None:
                return None
            rows.append({"구분": k, "투자금액": a, "공제율": float(r), "기본공제": int(a * r)})
            basic += int(a * r)
        if temp or rate_year >= 2025:
            add_rate, mixed = F(10, 100), False
        else:
            rates = {F(4, 100) if k == "국가전략" else F(3, 100) for k in inv}
            add_rate, mixed = (rates.pop(), False) if len(rates) == 1 else (None, True)
        if mixed and excess > 0:
            add, note = None, "국가전략기술 시설(4%)과 그 밖의 자산(3%)이 섞여 있어 초과 투자액을 어느 쪽으로 나눌지 조문만으로 정할 수 없음 — 추가공제는 계산하지 않음"
        else:
            raw = int(excess * add_rate) if add_rate is not None else 0
            cap = int(basic * 2)
            add, note = min(raw, cap), (f"추가공제 {raw:,}원이 기본공제의 2배 {cap:,}원을 넘어 한도 적용" if raw > cap else "")
        return {"구분별": rows, "기본공제": int(basic), "추가공제율": float(add_rate) if add_rate is not None else None, "추가공제": add, "한도_안내": note,
                "합계": int(basic) + (add or 0)}

    main = scheme(False)
    temp = scheme(True) if year in _IIC_TEMP else None
    if year == 2023:
        chosen, label = temp, "임시 투자 세액공제(2023 과세연도 투자분은 제3호 적용)"
        if temp is None:
            return {"error": "계산하지 않음", "문제": ["2023 과세연도 임시 투자 세액공제에는 '졸업 뒤 3년' 구간이 없음"]}
    elif temp is not None and temp["합계"] > main["합계"]:
        chosen, label = temp, f"임시 투자 세액공제(제3호) — 본칙(제2호) {main['합계']:,}원보다 커서 선택"
    else:
        chosen, label = main, "본칙(제2호)" + (f" — 임시(제3호) {temp['합계']:,}원 이하" if temp is not None else "")
    임시_졸업 = None
    if year in _IIC_TEMP and size == "졸업 뒤 3년":
        # 제24조제1항제3호(임시 투자 세액공제)의 율은 중소기업·중견기업·그 밖 세 가지뿐 — 졸업 기업은 그 과세연도의 실제 지위(중견기업 요건 충족 여부)로 정해짐
        cand = {st: scheme(True, st) for st in ("중견기업", "일반")}
        임시_졸업 = {st: v["합계"] for st, v in cand.items()}
        if graduate_status:
            t = cand[graduate_status]
            if t["합계"] > main["합계"]:
                chosen, label = t, f"임시 투자 세액공제(제3호, {graduate_status} 율) — 본칙(제2호 '졸업 뒤 3년' 율) {main['합계']:,}원보다 커서 선택"
            else:
                label += f" — 임시(제3호, {graduate_status} 율) {t['합계']:,}원 이하"
        else:
            판단.append(f"임시 투자 세액공제(제3호)는 중소기업·중견기업·그 밖의 율만 정함 — 졸업 기업은 중견기업이면 {임시_졸업['중견기업']:,}원, 중견기업 요건을 갖추지 못하면 {임시_졸업['일반']:,}원. "
                      f"본칙(제2호 '졸업 뒤 3년' 율) {main['합계']:,}원으로 계산했고, 임시 공제가 더 크면 graduate_status('중견기업'|'일반')를 넣어 다시 계산")
    if chosen["한도_안내"]:
        판단.append(chosen["한도_안내"])
    판단.append(f"적용: {label}")
    if "국가전략" in inv and year == 2021:
        판단.append("국가전략기술 시설의 공제율은 2021.7.1. 이후 투자분부터(법률 제18634호 부칙 제7조) — 그 전 투자분은 일반·신성장으로 넣을 것")
    if year == 2024 and chosen is temp:
        판단.append("2024 과세연도 임시 공제는 2025.1.1. 이후 과세표준을 신고하는 경우부터 적용(2025.3.14. 개정 부칙 제4조제2항)")
    결과 = {"기본공제": chosen["기본공제"], "추가공제": chosen["추가공제"], "공제_대상_세액": chosen["합계"], "적용": "본칙" if chosen is main else "임시"}
    return {"결과": 결과,
            "계산": {"기업": size, **({"졸업_과세연도": graduated_year} if graduated_year is not None else {}), **({"율표_연도": rate_year} if rate_year != year else {}), "투자금액_합계": total, "직전_3년_합계": base_total, "직전_3년_연평균": int(avg), "초과_투자액": int(excess),
                   "본칙": main, **({"임시": temp} if temp is not None else {}), **({"임시_졸업_기업_지위별": 임시_졸업} if 임시_졸업 else {})},
            "판단": 판단,
            "근거": ["조세특례제한법 제24조제1항·제2항", "조세특례제한법 시행령 제21조제1항·제7항·제8항·제9항", "조세특례제한법 제130조"],
            "주의": ["요건과 과세연도별 적용 여부는 이 도구가 판정하지 않음 — 계산 전에 조문 MCP(korean-tax-mcp)로 그 과세연도 요건을 확인: law_article(law_name='조세특례제한법', article='24', as_of=과세연도 말)과 시행령 제21조·시행규칙(대상 자산), 제130조(수도권과밀억제권역)",
                   "대상: 기계장치 등 사업용 유형자산과 시행령·시행규칙이 정하는 자산(연구·시험, 직업훈련, 에너지 절약, 환경보전 또는 근로자복지 증진 등의 목적으로 쓰는 사업용자산, 중소·중견기업이 취득한 특허권 등). 토지·건축물 등 시행규칙이 뺀 자산, 중고품, 리스 투자, 임대용 자산(2025년부터)은 제외 — 대상 여부는 이 도구가 판정하지 않음",
                   "투자금액은 총투자금액 × 작업진행률과 그 과세연도까지 실제 지출액 중 큰 금액에서 이미 공제받은 투자금액을 뺀 금액(시행령 제21조제7항). 신성장·국가전략·반도체 시설은 시설 인정을 받은 금액만",
                   "소비성서비스업, 부동산임대 및 공급업은 제외. 수도권과밀억제권역 안 증설투자는 배제(제130조) — in_overconcentration_zone·expansion으로 판정",
                   "창업중소기업 감면(제6조)·중소기업 특별세액감면(제7조)과는 하나만 선택(제127조제4항). 최저한세 대상이고 못 쓴 금액은 10년 이월(minimum_tax_adjustment 코드 13W 일반·13X 신성장·13Y 국가전략·13Z 반도체, 임시 1B1·1B2·1B3·1B9). 공제받은 세액에는 농어촌특별세 20%(rural_special_tax)",
                   "투자 완료 뒤 일정 기간 안에 다른 목적으로 쓰면 공제세액과 이자 상당액을 납부(제24조제3항) — 계산하지 않음. 2023.1.1. 전 투자분의 종전 공제율 경과조치, 국가전략 시설과 그 밖의 자산이 섞였을 때의 추가공제(2021·2022·2024 본칙)는 계산하지 않음"]}


# ── 일반 연구·인력개발비 세액공제(조세특례제한법 제10조제1항제3호) — 2016~2026 과세연도 ──────────────────────────
# 근거(2016~2025 각 연말과 2026.11.12. 시행본 대조): 법 제10조①3호 — 가목(증가분: 직전 과세연도 초과액 × 율)과 나목(당기분: 발생액 × 율) 중 선택.
#   단서: 소급 4년간 발생하지 않았거나 직전 과세연도 발생액이 4년 연평균 발생액보다 적으면 나목만. 시행령 제9조⑨(연평균 = 4년 합계 ÷ 발생한 과세연도 수(4 한도) × 개월 수/12).
# 증가분 율: 2016 일반·중견 40%·중소 50% / 2017 일반 30%·중견 40%·중소 50% / 2018~ 일반 25%·중견 40%·중소 50%
# 당기분 율: 중소 25%, 졸업 뒤 3년 15%·그 뒤 2년 10%(2025.1.1. 이후 개시 과세연도에 처음 졸업한 기업은 20%·15% — 법률 제20617호 부칙 제3조①), 중견 8%,
#   일반기업 2016 min(3%, 2% + 비율/2) / 2017 min(3%, 1% + 비율/2) / 2018~ min(2%, 비율/2) — 비율 = 일반연구·인력개발비 ÷ 수입금액
_RND_SIZES = ("중소기업", "졸업 뒤 3년", "졸업 뒤 4~5년", "중견기업", "일반")


def rnd_tax_credit(year, size, current, prior4, revenue=None, graduated_year=None, months=12, fy_start=None):
    from fractions import Fraction as F
    문제 = []
    갈래, bad = _fy_2027(year, fy_start)
    if bad:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [bad]}
    if year == 2027 and not isinstance(year, bool):
        if 갈래 != "종전":
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [RND_2027 + (f" (fy_start={fy_start} — 2027.1.1. 이후 개시)" if 갈래 == "개정" else "")]}
        r = rnd_tax_credit(2026, size, current, prior4, revenue, graduated_year, months)
        if "error" not in r:
            r["판단"] = [RND_2027_OLD.format(fy_start)] + list(r["판단"])
        return r
    if not isinstance(year, int) or isinstance(year, bool) or not YEAR_MIN <= year <= YEAR_MAX:
        문제.append(f"year={year!r} — {YEAR_MIN}~{YEAR_MAX} 과세연도")
    if size not in _RND_SIZES:
        문제.append(f"size={size!r} — {' | '.join(_RND_SIZES)}")
    _won(current, "current(해당 과세연도 일반연구·인력개발비)", 문제)
    if not isinstance(prior4, list) or len(prior4) != 4 or any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in prior4):
        문제.append("prior4 — 직전 4개 과세연도의 일반연구·인력개발비 [직전, 2년 전, 3년 전, 4년 전](원, 없던 해는 0)")
    if size == "일반" and (isinstance(revenue, bool) or not isinstance(revenue, int) or revenue <= 0):
        문제.append("revenue — 일반기업은 당기분 공제율 계산에 해당 과세연도 수입금액(원)이 필요")
    if size in ("졸업 뒤 3년", "졸업 뒤 4~5년") and isinstance(year, int) and year >= 2025 and (not isinstance(graduated_year, int) or isinstance(graduated_year, bool)):
        문제.append("graduated_year — 2025 과세연도부터는 최초로 중소기업에 해당하지 않게 된 과세연도가 필요(2025년 이후면 20%·15%, 그 전이면 15%·10%)")
    if isinstance(months, bool) or not isinstance(months, int) or not 1 <= months <= 12:
        문제.append("months — 해당 과세연도 개월 수(1~12)")
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
    판단 = []
    # 당기분
    if size == "중소기업":
        cur_rate, cur_why = F(25, 100), "중소기업 25%"
    elif size in ("졸업 뒤 3년", "졸업 뒤 4~5년"):
        new = year >= 2025 and graduated_year >= 2025
        pct = {("졸업 뒤 3년", False): 15, ("졸업 뒤 4~5년", False): 10, ("졸업 뒤 3년", True): 20, ("졸업 뒤 4~5년", True): 15}[(size, new)]
        cur_rate, cur_why = F(pct, 100), f"{size} {pct}%" + (" (2025.1.1. 이후 개시 과세연도에 처음 졸업 — 법률 제20617호 부칙 제3조)" if new else "")
    elif size == "중견기업":
        cur_rate, cur_why = F(8, 100), "중견기업 8%"
    else:
        ratio = F(current, revenue)
        if year == 2016:
            cur_rate, formula = min(F(3, 100), F(2, 100) + ratio / 2), "2% + 비율 × 1/2, 3% 한도"
        elif year == 2017:
            cur_rate, formula = min(F(3, 100), F(1, 100) + ratio / 2), "1% + 비율 × 1/2, 3% 한도"
        else:
            cur_rate, formula = min(F(2, 100), ratio / 2), "비율 × 1/2, 2% 한도"
        cur_why = f"일반기업 — 수입금액 대비 비율 {float(ratio):.4%} → {formula}"
    cur_credit = int(current * cur_rate)
    # 증가분
    inc_pct = 50 if size == "중소기업" else (40 if size != "일반" or year == 2016 else (30 if year == 2017 else 25))
    if size in ("졸업 뒤 3년", "졸업 뒤 4~5년"):
        판단.append("증가분 공제율은 중견기업 율(40%)로 계산 — 졸업 뒤 기업이 시행령의 중견기업 요건을 갖추지 못하면 일반기업 율")
    prior1, n = prior4[0], sum(1 for v in prior4 if v > 0)
    avg = F(sum(prior4), n) * months / 12 if n else F(0)
    if n == 0:
        inc_ok, why = False, "소급 4년간 일반연구·인력개발비가 발생하지 않아 당기분만"
    elif prior1 < avg:
        inc_ok, why = False, f"직전 과세연도 발생액 {prior1:,}원이 4년 연평균 {int(avg):,}원보다 적어 당기분만"
    else:
        inc_ok, why = True, ""
    inc_credit = int(max(0, current - prior1) * F(inc_pct, 100)) if inc_ok else None
    if not inc_ok:
        판단.append(why + "(제10조제1항제3호 단서)")
    if inc_credit is not None and inc_credit > cur_credit:
        chosen, credit = "증가분", inc_credit
    else:
        chosen, credit = "당기분", cur_credit
    판단.append(f"당기분 {cur_credit:,}원({cur_why})" + (f", 증가분 {inc_credit:,}원(초과액 × {inc_pct}%)" if inc_credit is not None else "") + f" → {chosen} 선택")
    sme = size == "중소기업"
    return {"결과": {"공제_대상_세액": credit, "선택": chosen, "당기분": cur_credit, "증가분": inc_credit},
            "계산": {"기업": size, "당기_발생액": current, "직전_발생액": prior1, "4년_연평균": int(avg), "발생한_과세연도_수": n, "당기분_공제율": float(cur_rate),
                   "증가분_공제율": inc_pct / 100, "증가분_적용_가능": inc_ok},
            "판단": 판단,
            "근거": ["조세특례제한법 제10조제1항제3호·제2항", "조세특례제한법 시행령 제9조제8항·제9항·제10항"],
            "주의": ["요건과 과세연도별 적용 여부는 이 도구가 판정하지 않음 — 계산 전에 조문 MCP(korean-tax-mcp)로 그 과세연도 요건을 확인: rnd_credit_requirements_guide(year=과세연도, staff·costs·outsourced_to) — 전담부서등 인정, 인건비 대상자, 주주인 임원 제외, 위탁 기관, 정부 출연금 제외가 연도별로 다름",
                   "일반연구·인력개발비만 계산. 신성장·원천기술(제1호)과 국가전략기술(제2호) 연구개발비는 공제율과 구분경리 요건이 달라 계산하지 않음",
                   "연구·인력개발비에 해당하는 비용(시행령 별표 6 — 전담부서 인건비, 재료비, 위탁·공동연구개발비 등)인지와 연구소·전담부서 인정 여부는 이 도구가 판정하지 않음. 정부 출연금 등으로 지출한 금액은 제외",
                   ("중소기업의 이 공제는 최저한세 적용제외(minimum_tax_adjustment 코드 16B)" if sme else "중소기업이 아니면 최저한세 대상(minimum_tax_adjustment 코드 13M)")
                   + ". 못 쓴 금액은 10년 이월. 농어촌특별세는 비과세(농어촌특별세법 시행령 제4조)",
                   "창업중소기업 감면(제6조)·중소기업 특별세액감면(제7조)과 함께 적용 가능(제127조제4항에 제10조가 없음 — 2024·2025 시행본)",
                   "4년 연평균은 4년 합계 ÷ 발생한 과세연도 수(4 한도) × 개월 수/12(시행령 제9조제9항). 합병·분할·사업 양수 등으로 승계한 발생액 조정(제10항)은 계산하지 않음"]}
