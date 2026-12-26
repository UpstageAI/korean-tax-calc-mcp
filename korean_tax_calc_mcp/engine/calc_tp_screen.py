"""비교대상 기업 선정(스크리닝) — 유료 데이터베이스에서 내보낸 후보 목록에 선정 기준을 재현 가능하게 적용. Claude 작성(2026-11-14).

이 도구가 메우는 고리: 데이터베이스 추출 목록 → [기준 적용·탈락 사유·다년 가중평균·차이 조정·민감도] → arm_length_range → 개별기업보고서 Ⅱ-11·12·13·15.
데이터베이스 검색 자체(모집단·업종·키워드)와 회사별 기능 비교(정성 판단)는 하지 않는다 — 정성 판단은 사람이 사유와 함께 넣어야만 반영한다.

근거(로컬 보관 법제처 원문 대조: 국조법 2016·2020·2026 시행본, 시행령 2016.2.5.·2020.8.12.·2021.2.17.·2026.1.2., 시행규칙 2016.4.6.·2020.3.13.·2021.3.16.·2022.3.18.·2025.3.21.):
- 2021.1.1. 이후 개시 사업연도(전부개정 시행령 부칙 제3조): 법 제8조①, 영 제8조①(거래순이익률 지표)·제14조(선택 기준·분석요소)·제15조①(분석 절차)·③(다년도)·④(차이 조정)·
  ⑤(둘 이상의 거래로 정상가격 범위)·⑥(범위 밖 기준점)·⑦(경제위기 손실기업, 2022.2.15. 신설), 시행규칙 제6조①③·제7조①·제9조,
  시행규칙 별지 제1호서식(거래가격 조정신고서) 작성방법 10 — 2022.3.18. 시행규칙부터 비교대상 수익성지표 값의 '정상사분위범위' 기재.
- 2016~2020 사업연도: 구 법 제5조①, 구 영 제4조(지표)·제5조(선택 기준)·제6조(분석 절차·범위·다년도), 구 시행규칙 제2조·제2조의2.
- 특수관계(독립성의 법정 하한): 법 제2조①3호, 영 제2조② — 의결권 있는 주식 50% 이상 직·간접 소유.
- 관행 기준값(독립성 %, 연구개발·광고 상한, 손실 연도 수, 이상치 배수 등)은 이 도구에 두지 않는다(0.61.0~) — screens로 받은 값만 적용하고 [관행]으로 표시.
  값·출처는 조문 MCP transfer_pricing_guide.

2026-12-25 고침(독립성은 거래로, 결과는 세 칸):
- 독립성은 후보의 거래가 특수관계 없는 자와의 거래인지로 본다(그때는 매출 ÷ 매출, 매입 ÷ 매출원가 50% 이상을 기본으로 뺐음 — 2026-12-26에 아래 합산 25%로 바꿈).
- 지분율은 확인 신호다. 시행령 제2조②의 50%는 거래 당사자 사이의 특수관계 기준이라, 개인·가족이 소유한 회사를 지분만으로 빼지 않는다.
  법인 지배주주(50% 이상)가 있거나, 지분 자료 없이 지배기업 서술만 있으면 그 주주·계열과의 거래를 사람이 확인하게 '미확인'으로 둔다.
- 관행 기준(지분 %, 연구개발·광고 상한)에 걸리면 기본은 확인 신호(미확인)이고, practice_action='exclude'일 때만 뺀다.
- 결과는 확인됨·미확인·제외 세 칸이다. 자료가 없어 못 해 본 검사는 통과로 치지 않고 미확인으로 두며, 회사마다 물을 것을 낸다. 범위는 '확인됨만'과 '미확인 포함' 두 줄.

2026-12-26 고침(특수관계 거래는 수익·비용 합산, 기본 문턱 25%):
- 독립성 판정(S9c)은 특수관계 수익(매출 + 그 밖의 수익)과 비용(매입 + 외주비·지급수수료·로열티·경영지원비·임차료·이자 등 그 밖의 비용)을 모두 더해
  매출로 나눈 값으로 본다 — 이익률이 특수관계 거래에 얼마나 좌우되는지 보는 시험이라 용역 대가도 비용으로 들어간다. 매출 쪽·비용 쪽·합산을 함께 보인다.
- 기본 문턱 25%(screens.related_total_max로 바꿈, null이면 끔). 25%는 해외 통례(인도 판례: 특수관계 거래 필터 문턱 15% 또는 25%(비교대상 수에 따라) — 예로 확인한 사건 U.L. India Pvt. Ltd. v. Dy. CIT, 인도 소득세 항소심판소(ITAT) 방갈로르 지부, 과세연도 2010-11·2011-12, (2022) 96 ITR 191 수록 — 판례 요약으로만 확인하고 결정문 원문은 보지 못함. 수익·비용을 합산해 본다는 점은 사건명을 확인하지 못한 2차 요약에서만 봄)를 따른 것이고 법령 기준이 아니다.
  OECD 지침에는 숫자 문턱이 없고(독립성 기준만) 국내 관행은 확인하지 못했다 — 결과에 그렇게 적는다. 뺀 회사는 사유(어느 항목이 몇 %)와 함께 되살릴 수 있다.
- 한 항목이라도 모르면(매출·매입·그 밖의 수익·비용) 아는 것만 더한 값이 이미 문턱 이상일 때만 빼고, 아니면 미확인으로 두고 빠진 항목을 묻는다.
- 시행령 제2조②3호 다목의 50%는 '실질 지배 신호'로 따로 표시만 한다(S9 매출 ÷ 매출, S9b 매입 ÷ 매출원가 — 판정에 쓰지 않음). related_max·related_purchase_max를
  사용자가 넣으면 그 값으로 따로 뺀다(기본은 끔).
"""
import json
import math
import re
import csv
from fractions import Fraction
from .. import kst

from .calc_tp import _quantile, quartile_sensitivity, QM_ALL, norm_qm, median_of, method_info
from .inputs import is_number
from .kr_comparables.schema import REL_OTHER_COLS

SCREEN_NAMES = {
    "S0": "기능 대분류(제조·유통·서비스)", "S0b": "기능·품목 정성 검토(앞 단계)",
    "S1a": "독립성(지배주주 — 확인 신호)", "S1b": "독립성(관행)", "S2": "자료 충분성", "S3": "업종 코드", "S4": "규모",
    "S5": "지속 손실", "S6": "연구개발 강도", "S7": "광고 강도", "S8": "운전자본 강도", "S9": "특수관계 매출(실질 지배 신호)", "S9b": "특수관계 매입(실질 지배 신호)",
    "S9c": "특수관계 거래 합산(수익+비용)",
    "S10": "해당 부문 비중", "S11": "특수 상황", "S12": "정성 판단(사람)", "S13": "이상치",
}
FUNNEL_ORDER = ["S0", "S0b", "S1a", "S1b", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9c", "S9", "S9b", "S10", "S11", "S12"]
# 선정 기준 키 — 관행·우리 규칙 값은 두지 않는다(None = 그 기준 끔). 값은 조문 MCP transfer_pricing_guide(비교대상 선정 기준)가 주는 것을 screens로 받는다.
# 이 도구가 스스로 적용하는 것: 기능 대분류(S0), 특수관계 거래 합산 25%(S9c — 해외 통례, 바꾸거나 끌 수 있음), 비교대상 둘 이상(시행령 제15조⑤).
DEFAULT_SCREENS = {
    "independence_pct": None,                   # 최대주주 지분 % 상한(50 이하) — S1b
    "independence_bvd_reject": None,            # 데이터베이스 독립성 지표 중 탈락 등급 목록(예: ["C","D","U"]) — S1b
    "industry_codes": None,                     # 업종 코드 목록 — S3
    "size_min": None, "size_max": None,         # 평균 매출(입력 통화) — S4
    "loss_years": None, "crisis_exception": False,   # 분석 연도 중 영업손실 연도 수 — S5
    "loss_action": "review",                    # S5에 걸리면: review(사람 확인) / exclude(탈락)
    "require_all_years": False,                 # True면 분석 연도 모두에 자료가 있어야 함 — S2
    "rnd_max": None, "adv_max": None,           # 연구개발비/매출·광고선전비/매출 상한(소수) — S6·S7
    "wc_band": None,                            # 운전자본/매출 차이 표시 폭(소수) — S8
    "related_total_max": 0.25,                  # 특수관계 (수익 + 비용) 합산/매출 — 이 값 이상이면 탈락(기본 25% — 해외 통례, None이면 끔) — S9c
    "related_max": None, "segment_min": None,   # 특수관계 매출/매출 — 넣으면 이 값 이상 탈락(기본 끔 — 50% 이상은 실질 지배 신호로 표시만)·해당 부문 비중 하한(소수) — S9·S10
    "related_purchase_max": None,               # 특수관계 매입/매출원가 — 넣으면 이 값 이상 탈락(기본 끔 — 50% 이상은 실질 지배 신호로 표시만) — S9b
    "practice_action": "flag",                  # 관행 기준(지분 %, 독립성 등급, 연구개발·광고 상한)에 걸리면: flag(확인 신호 — 미확인, 기본) / exclude(탈락)
    "special_flags": None,                      # 탈락시킬 special_flag 값 목록 — S11
    "outlier_k": None,                          # 이상치 표시 IQR 배수 — S13(표시만)
    "sample_min": None, "spread_ratio": None,   # 표본·편차 경고(표시만)
    "op_tolerance": 0.005,                      # 영업이익 대사 허용 오차(매출 대비) — 데이터 검산용, 선정 기준 아님
}
# 특수관계 거래(S9c) — 특수관계 수익(매출 + 그 밖의 수익)과 비용(매입 + 그 밖의 비용)을 모두 더해 매출로 나눔, 기본 25% 이상 탈락(2026-12-26 결정).
# 25%는 해외 통례를 따른 것이고 법령 기준이 아니다 — 결과에 그렇게 적고, 뺀 회사는 manual_decisions accept(사유)로 되살린다.
# 비중은 기준과 상관없이 탈락_매트릭스·최종_비교대상에 매출 쪽·비용 쪽·합산 숫자로 낸다.
REL_TOTAL_DEFAULT = 0.25
REL_TOTAL_BASIS = ("25%는 해외 통례(인도 판례: 특수관계 거래 필터 문턱 15% 또는 25%(비교대상 수에 따라) — 예로 확인한 사건 U.L. India Pvt. Ltd. v. Dy. CIT, 인도 소득세 항소심판소(ITAT) 방갈로르 지부, 과세연도 2010-11·2011-12, (2022) 96 ITR 191 수록 — 판례 요약으로만 확인하고 결정문 원문은 보지 못함. 수익·비용을 합산해 본다는 점은 사건명을 확인하지 못한 2차 요약에서만 봄)를 따른 것이고 법령 기준이 아님. OECD 이전가격지침에는 숫자 문턱이 없고"
                   "(독립성 기준만 — 3.24·3.25) 국내 관행은 확인하지 못함. 되살리려면 manual_decisions에 {company_id, decision:'accept', reason}")
REL_USER = "사용자 입력 기준(법령·판례상 비교대상의 특수관계 거래 비중 숫자 기준 없음), 되살리려면 manual_decisions accept"
# 실질 지배 신호 — 시행령 제2조②3호 다목(사업활동의 50% 이상을 거래 당사자 한쪽과의 거래에 의존)을 빌린 표시. 판정에 쓰지 않는다(related_max·related_purchase_max를 넣을 때만 판정).
CONTROL_SIGNAL = 0.5
CONTROL_NOTE = ("실질 지배 신호 — 국조법 시행령 제2조②3호 다목(사업활동의 50% 이상을 거래 당사자 한쪽과의 거래에 의존)을 빌린 표시이고 판정에 쓰지 않음"
                "(판정은 S9c 합산). 이 값으로 빼려면 screens.related_max·related_purchase_max를 넣음")
# 조문 MCP의 검토 도구(tp_comparability_review)는 같은 회사를 '사람 확인'으로 둔다 — 두 도구의 답이 다른 이유를 결과에 한 줄로 적는다.
REL_TWO_TOOLS = ("특수관계 거래 합산이 문턱 이상인 회사를 조문 MCP tp_comparability_review는 '사람 확인'으로, 이 도구는 '제외'로 답함 — 거래 비중만으로 특수관계가 되지는 않아 검토 단계에서는 "
                 "단정하지 않고, 선별 단계에서는 독립성이 확인되지 않은 회사를 범위에 넣지 않으려고 기본으로 빼되 사유를 달면 되살릴 수 있게 둔 것")
REL_NOTE = "[사용자 기준] 특수관계 {} — 넣으면 이 값 이상 탈락(기본 끔 — 50% 이상은 실질 지배 신호로 표시만). "
REL_TOTAL_NOTE = "[해외 통례] 특수관계 (수익 + 비용) 합산 ÷ 매출 — 이 값 이상이면 탈락(기본 25%, null이면 끔). " + REL_TOTAL_BASIS
# 특수관계 거래의 세 갈래 — (이름, 열, 받으면 풀리는 것). 그 밖의 수익·비용은 세 열(수익·비용·방향 모름) 가운데 하나라도 값이 있으면 읽은 것으로 본다.
REL_PARTS = (("특수관계 매출", ("related_party_revenue",), "감사보고서 주석 '특수관계자와의 거래'의 매출 내역 또는 회사 확인"),
             ("특수관계 매입", ("related_party_purchase",), "감사보고서 주석 '특수관계자와의 거래'의 매입 내역 또는 회사 확인"),
             ("특수관계 그 밖의 수익·비용", REL_OTHER_COLS,
              "감사보고서 주석 '특수관계자와의 거래'의 매출·매입 밖 수익·비용(외주비·지급수수료·로열티·경영지원비·임차료·이자 등) 내역 또는 회사 확인"))
PRACTICE_KEYS = [k for k in DEFAULT_SCREENS if k not in ("crisis_exception", "loss_action", "require_all_years", "op_tolerance", "related_max", "related_purchase_max", "related_total_max", "practice_action")]
NO_PRACTICE = ("관행 기준 미적용 — 조문 MCP transfer_pricing_guide(비교대상 선정 기준)의 값을 screens로 넣으세요. 지금은 이 도구가 스스로 적용하는 기준"
               "(기능 대분류, 특수관계 거래 합산 25%, 비교대상 둘 이상)만 적용")
UNCONFIRMED = ("미확인", "검토 필요")          # 못 해 본 검사·사람이 확인해야 하는 신호 — 통과로 치지 않음
FUNCTIONS = ("제조", "유통", "서비스", "무형자산·플랫폼")
_FUNCTION_ALIAS = {"판매": "유통", "도매": "유통", "소매": "유통", "용역": "서비스"}
_SHARE_COLS = {"제조": "share_product", "유통": "share_merchandise", "서비스": "share_service"}
OWNER_KINDS = ("법인", "개인", "자기주식", "모름")
REVIEW_OK, REVIEW_ASK, REVIEW_OUT = ("포함", "확인됨"), ("사람 확인",), ("제외", "제외 후보")
SPLIT = "판정 갈림"          # 앞 단계 판정을 여러 번 받았는데 '제외'와 '제외 아님'이 갈린 회사 — 자동으로 넣지도 빼지도 않고 따로 둠
ASKS = UNCONFIRMED + (SPLIT,)


def review_values(q):
    """qualitative_review 칸 → 판정 목록. 같은 후보를 여러 번 판정했으면 '사람 확인|제외 후보|제외 후보'처럼 '|'로 이어 넣는다."""
    return [x.strip() for x in str(q or "").split("|") if x.strip()]
# 단계별 근거 — 법령·OECD 지침(2022) 원문과 대조한 것만 싣는다. 판례·심판례·통칙은 계산 MCP에 두지 않고(서버 역할 경계) 조문 MCP 도구로 안내한다.
CASES_AT = "조문 MCP transfer_pricing_cases(issue='비교대상')·transfer_pricing_guide(비교대상 선정 기준의 단계별 근거)"
EVIDENCE = [
    {"단계": "내부 비교대상 확인", "근거": "시행규칙 제7조①4호(분석대상 당사자가 특수관계 없는 독립된 사업자와 한 거래의 자료 수집) · OECD 지침 3.24(내부·외부 비교대상)"},
    {"단계": "S0 기능 대분류", "근거": "시행령 제14조②(재화·용역의 종류와 특성, 사업활동의 기능, 위험, 자산 등 분석) · OECD 지침 3.46(선정 기준은 거래의 가장 의미 있는 경제적 특성을 반영)"},
    {"단계": "S0b 기능·품목 정성 검토", "근거": "OECD 지침 3.43(정량·정성 기준을 함께 씀) · 3.33(양보다 질)"},
    {"단계": "S1a·S1b 지배주주(확인 신호)", "근거": "법 제2조①3호·시행령 제2조②(50%는 거래 당사자 사이의 특수관계 기준) · OECD 지침 3.24·3.25(특수관계 없는 당사자 사이의 거래만 비교대상)"},
    {"단계": "S9c 특수관계 거래 합산", "근거": "OECD 지침 3.24·3.25(특수관계 없는 당사자 사이의 거래만 비교대상 — 숫자 문턱 없음) · 25%는 해외 통례(인도 판례: 특수관계 거래 필터 문턱 15% 또는 25%(비교대상 수에 따라) — 예로 확인한 사건 U.L. India Pvt. Ltd. v. Dy. CIT, 인도 소득세 항소심판소(ITAT) 방갈로르 지부, 과세연도 2010-11·2011-12, (2022) 96 ITR 191 수록 — 판례 요약으로만 확인하고 결정문 원문은 보지 못함. 수익·비용을 합산해 본다는 점은 사건명을 확인하지 못한 2차 요약에서만 봄), 법령 기준 아님"},
    {"단계": "S9·S9b 실질 지배 신호", "근거": "시행령 제2조②3호 다목(사업활동의 50% 이상을 거래 상대방에 의존 — 빌린 표시, 판정에 쓰지 않음)"},
    {"단계": "S2 자료·다년도", "근거": "시행규칙 제6조③(같은 기준으로 측정) · 제9조(다년도 자료를 쓸 수 있는 경우)"},
    {"단계": "S4 규모", "근거": "OECD 지침 3.43(매출·자산·종업원 수 등 규모 기준) — 숫자 기준은 법령에 없음"},
    {"단계": "S5 지속 손실", "근거": "OECD 지침 3.64·3.65(손실만으로 빼지 않고 더 조사) · 시행령 제15조⑦(경제위기 손실기업)"},
    {"단계": "S6·S7 연구개발·광고(확인 신호)", "근거": "시행령 제14조②(기능·자산·위험) — 숫자 기준은 법령에 없음"},
    {"단계": "표본·범위", "근거": "시행령 제15조⑤(둘 이상의 거래로 정상가격 범위) · OECD 지침 3.57"},
    {"단계": "최종 곳 수", "근거": "최종 비교대상 수의 기준은 법령·지침에서 찾지 못함 — 목표 숫자를 두지 않음"},
]
SCREEN_NOTE = {"independence_pct": "[관행] 최대주주 지분 — 넘으면 확인 신호(practice_action=exclude일 때만 탈락)", "rnd_max": "[관행] 연구개발비/매출 — 넘으면 확인 신호(practice_action=exclude일 때만 탈락)", "adv_max": "[관행] 광고선전비/매출 — 넘으면 확인 신호(practice_action=exclude일 때만 탈락)",
               "related_max": REL_NOTE.format("매출/매출"), "related_purchase_max": REL_NOTE.format("매입/매출원가"), "related_total_max": REL_TOTAL_NOTE, "segment_min": "[관행] 해당 부문 비중 하한",
               "loss_years": "[관행] 손실 연도 수 — loss_action=review면 사람 확인, exclude면 탈락", "outlier_k": "[관행] 이상치 표시, 자동 탈락하지 않음"}
PLI = {"OM": "매출액 대비 거래순이익(영 제8조①1호)", "ROA": "자산 대비 거래순이익(영 제8조①2호)",
       "NCP": "매출원가·영업비용 대비 거래순이익(영 제8조①3호)", "BERRY": "영업비용 대비 매출총이익(영 제8조①4호)"}
NO_INDEP = "독립성 자료 없음(최대주주 지분율·독립성 지표)"
SRC_COLS = ("rcept_no", "fs_div", "accounting_standard", "collected_at", "source")   # 개별기업보고서 Ⅱ-12 출처 칸
NUM_COLS = ["revenue", "cogs", "opex", "operating_profit", "total_assets", "inventory", "receivables", "payables",
            "rnd_expense", "advertising_expense", "related_party_revenue", "related_party_purchase", *REL_OTHER_COLS, "max_shareholder_pct", "relevant_segment_share", "employees",
            "share_product", "share_merchandise", "share_service"]
META_COLS = ("company_name", "country", "industry_code", "currency", "bvd_independence", "special_flag", "manual_decision", "manual_reason", "evidence", "reviewer",
             "accounting_standard", "fiscal_year_end", "control_note", "owner_kind", "owner_name", "function_major", "function_basis", "qualitative_review", "review_questions")


JSON_COLS = ("data_gaps", "review_blockers", "review_marks", "related_zero_basis")   # data_gaps: {열 이름: 공시에서 못 읽은 까닭}(후보 찾기 도구가 채움) / review_blockers: 앞 단계 정성 검토가 남긴 막는 사유 [{사유, 상태, 까닭, 받으면_풀리는_것}]
# 미확인 회사를 막는 사유마다 '무엇을 받으면 풀리는가' — 스크린별 안내. 자료가 없어서 못 본 것(미확인)과 자료는 있는데 사람이 판단할 것(검토 필요)을 나눠 적는다.
RESOLVE = {
    "S0": ("기능 대분류", "매출 가운데 직접 만든 제품·사서 되판 상품·용역의 비중(매출 구성)", ("share_product", "share_merchandise", "share_service")),
    "S0b": ("기능·품목 정성 검토", "취급 품목·거래단계·마케팅·연구개발이 분석대상과 비슷한지에 대한 앞 단계 검토 결과", ()),
    "S1a": ("지분·지배 관계", "최대주주가 누구(법인·개인)인지와 그 주주·계열사와의 매출·매입 내역(감사보고서 주석 '특수관계자와의 거래' 또는 회사 확인)", ("max_shareholder_pct",)),
    "S1b": ("지분·지배 관계", "최대주주가 법인인지와 그 주주와의 매출·매입 내역(감사보고서 주석 '특수관계자와의 거래' 또는 회사 확인)", ("max_shareholder_pct",)),
    "S2": ("연도 자료", "분석 연도 전체의 매출·영업이익", ()),
    "S5": ("지속 손실", "손실이 일시적인지 구조적인지에 대한 판단(사업보고서·감사보고서의 손실 원인 서술)", ()),
    "S6": ("연구개발 강도", "연구개발비 금액(판매비와관리비 내역)", ("rnd_expense",)),
    "S7": ("광고 강도", "광고선전비 금액(판매비와관리비 내역)", ("advertising_expense",)),
    "S9": ("특수관계 매출", "감사보고서 주석 '특수관계자와의 거래'의 매출 내역 또는 회사 확인", ("related_party_revenue",)),
    "S9b": ("특수관계 매입", "감사보고서 주석 '특수관계자와의 거래'의 매입 내역 또는 회사 확인", ("related_party_purchase",)),
    "S9c": ("특수관계 거래 합산", "감사보고서 주석 '특수관계자와의 거래'의 수익·비용 내역 전부 또는 회사 확인", ()),     # 막는 사유는 빠진 갈래(REL_PARTS)마다 펼침
    "S10": ("해당 부문 비중", "부문별·제품별 매출 구성", ("relevant_segment_share",)),
    "S8": ("운전자본 자료", "재고·매출채권·매입채무 금액(재무상태표, 분석 연도 전부)", ("inventory", "receivables", "payables")),
}
_GAP_NONE = re.compile(r"절 못 찾음|하위 행 없음")          # 후보 찾기 도구가 '그 절·행이 공시에 없다'고 적은 까닭
_GAP_UNREAD = re.compile(r"열 못 찾음|못 읽음|읽지 않음")     # 절은 찾았는데 값을 못 읽은(또는 도구가 읽지 않은) 까닭
_GAP_NOITEM = re.compile(r"항목 없음")                     # 표는 읽었는데 그 항목(매출·매입) 줄이 없음 — 거래가 없다는 뜻인지는 사람이 확인(0으로 보지 않음)
NO_COGS = "특수관계 매입 금액은 있으나 매출원가(cogs)가 없어 비율을 내지 못함"
ZERO_COGS = "특수관계 매입 금액은 있으나 매출원가(cogs)가 0(영업비용 한 줄로 공시한 회사 등)이라 매입 ÷ 매출원가를 내지 못함"
STATE_NONE, STATE_UNREAD, STATE_JUDGE, STATE_GIVEN = "공개 자료에 없음", "공개 자료에 있으나 값을 읽지 못함", "자료는 있음 — 사람 판단 필요", "받은 자료에 없음"


# review_marks: 앞 단계 정성 검토가 막지 않고 표시만 한 것 [{사유, 상태, 까닭, 받으면_풀리는_것, 처리}] — 지금은 공시로 확인하지 못한 거래단계(2026-12-26 결정: 빼지 않고 넣되 회사마다 표시).
# related_zero_basis: 특수관계 갈래를 0으로 본 까닭 {열 이름: 까닭} — 주석 표에 그 거래가 없어 0으로 본 것(조문 MCP '선별에 넘길 특수관계 값'). S9c 결과에 함께 적음.
MARK_REJECT = "회사 답이 분석대상과 다르면 manual_decisions에 {company_id, decision:'reject', reason}로 뺌 — 답을 받기 전까지는 확인됨에 넣되 표시"
_REL_COL_NAME = {"related_party_revenue": "특수관계 매출", "related_party_purchase": "특수관계 매입", "related_party_other": "특수관계 그 밖의 수익·비용",
                 "related_party_other_income": "특수관계 그 밖의 수익·비용", "related_party_other_expense": "특수관계 그 밖의 수익·비용"}


def _marks(meta):
    """표시만 할 것 — 사유마다 하나(같은 사유가 여럿이면 앞의 것), 받으면_풀리는_것이 비면 까닭으로 채움(질문지에서 빠지지 않게)."""
    rm = meta.get("review_marks")
    out, seen = [], set()
    for x in rm if isinstance(rm, list) else []:
        if isinstance(x, dict) and x.get("사유") and str(x["사유"]) not in seen:
            seen.add(str(x["사유"]))
            out.append({**x, "받으면_풀리는_것": x.get("받으면_풀리는_것") or x.get("받으면 풀리는 것") or str(x.get("까닭") or x["사유"])[:200]})
    return out


def _zero_txt(meta):
    """0으로 본 특수관계 갈래 — ' · 0으로 본 갈래: 특수관계 매입(까닭)'. 없으면 ''."""
    z = meta.get("related_zero_basis")
    if not isinstance(z, dict) or not z:
        return ""
    by = {}
    for k, v in z.items():
        n, w = _REL_COL_NAME.get(k, str(k)), str(v or "")[:160]
        by[n] = w if n not in by or w in by[n] else f"{by[n]} / {w}"      # 표시 이름이 같은 열(그 밖의 수익·비용)은 까닭을 이어 붙임
    whys = set(by.values())
    if len(whys) == 1:                                    # 까닭이 하나면 한 번만
        w = next(iter(whys))
        return f" · 0으로 본 갈래: {'·'.join(by)}" + (f"({w})" if w else "")
    return " · 0으로 본 갈래: " + " / ".join(f"{n}({w})" if w else n for n, w in by.items())


# 회사별 확인 질문지 — 막는 사유마다 '왜 필요한지' 한 줄. 이름이 없는 사유는 그 사유의 까닭을 그대로 쓴다.
ASK_WHY = {
    "거래단계": "분석대상과 같은 거래단계(누구에게 파는지)인지 보아야 기능이 비슷한 회사인지 판단할 수 있음",
    "품목": "취급 품목이 분석대상과 비슷한지 보아야 비교가능성을 판단할 수 있음",
    "특수관계 매출": "특수관계 수익·비용을 모두 더한 비중이 기준(기본 25%) 이상이면 이익률이 특수관계 거래에 좌우돼 독립된 회사로 보기 어려워 비교대상에서 빠짐 — 매출 쪽을 알아야 더할 수 있음",
    "특수관계 매입": "특수관계 수익·비용을 모두 더한 비중이 기준(기본 25%) 이상이면 이익률이 특수관계 거래에 좌우돼 독립된 회사로 보기 어려워 비교대상에서 빠짐 — 매입을 알아야 더할 수 있음",
    "특수관계 그 밖의 수익·비용": "외주비·지급수수료·로열티·경영지원비·임차료 같은 용역 대가도 특수관계 비용이라 합산 비중(기본 25%)에 들어감 — 이것을 알아야 더할 수 있음",
    "지분·지배 관계": "지배주주·계열사와의 거래에 의존하는 회사인지 보아야 독립성을 판단할 수 있음",
    "해당 부문 비중": "분석대상과 같은 사업 부문의 매출 비중이 낮으면 회사 전체 이익률을 비교에 쓰기 어려움",
    "기능 대분류": "제조·유통·용역 가운데 무엇이 주된 기능인지 보아야 분석대상과 같은 기능인지 판단할 수 있음",
    "연구개발 강도": "연구개발 비중이 크면 무형자산을 가진 회사일 수 있어 단순 기능 회사와 견주기 어려움",
    "광고 강도": "광고 비중이 크면 자체 브랜드·마케팅 기능을 가진 회사일 수 있어 단순 기능 회사와 견주기 어려움",
    "연도 자료": "분석 연도 전체의 이익률을 내야 범위에 넣을 수 있음",
}


def _ask_list(blockers, years):
    """막는 사유 가운데 '공개 자료에 없음'인 것만 — 그 회사에 그대로 요청할 자료 목록 [{무엇을, 어느_기간, 왜}]. 판정·칸에는 쓰지 않는다."""
    ys = sorted(years or [])
    period = (f"{ys[0]}~{ys[-1]} 사업연도" if len(ys) > 1 else f"{ys[0]} 사업연도") if ys else "분석 연도"
    out = []
    for b in blockers:
        if not str(b.get("상태") or "").startswith(STATE_NONE) or not b.get("받으면_풀리는_것"):
            continue
        out.append({"사유": b["사유"], "무엇을": b["받으면_풀리는_것"], "어느_기간": period, "왜": ASK_WHY.get(b["사유"]) or str(b.get("까닭") or "")[:120] or "이 사유가 풀려야 비교대상으로 확인할 수 있음"})
    return out


def _blockers(meta, res):
    """미확인 회사를 막는 사유 전부 — [{기준, 사유, 상태, 까닭, 받으면_풀리는_것}]. 앞 단계 정성 검토(S0b)는 review_blockers가 있으면 그 사유들로 펼친다."""
    gaps = meta.get("data_gaps") if isinstance(meta.get("data_gaps"), dict) else {}
    out = []
    for k, (st, why) in res.items():
        if st not in UNCONFIRMED:
            continue
        name, need, cols = RESOLVE.get(k, (SCREEN_NAMES.get(k, k), "", ()))
        if k == "S0" and "분석대상 기능" in why:               # 후보 자료가 아니라 분석대상 입력이 있어야 풀리는 갈래
            need = ("분석대상의 기능(tested_party.function — 제조·유통·서비스) 입력" if "입력 없음" in why else "후보가 분석대상과 같은 기능인지 확인한 결과(후보 행의 function_major 열)")
        if k == "S9c" and st == "미확인":                     # 합산을 막는 것은 빠진 갈래 — 갈래마다 하나씩(무엇을 받으면 풀리는지가 다름)
            for pname, pcols, pneed in REL_PARTS:
                if pname not in (meta.get("_rel_missing") or ()):
                    continue
                note = next((str(gaps[c]) for c in (*pcols, "related_party_other") if gaps.get(c)), "")
                if _GAP_NONE.search(note):
                    pstate = f"{STATE_NONE}({note})"
                elif _GAP_NOITEM.search(note):
                    pstate = f"{STATE_JUDGE}({note[:60]}) — 거래가 없는 것인지 확인(0으로 보지 않음)"
                elif _GAP_UNREAD.search(note):
                    pstate = f"{STATE_UNREAD}({note[:80]}) — 공시 원문의 그 표를 직접 확인"
                else:
                    pstate = f"{STATE_GIVEN}({note or '공시에 있는지는 이 도구가 알 수 없음'})" + (" — 공시 원문을 직접 확인" if note else "")
                same = next((b for b in out if b["사유"] == pname), None)
                if same:                                      # 앞 단계가 같은 이름으로 넘긴 사유와 하나로 — 한 가지를 두 번 세지 않음
                    same["기준"] += "·" + k
                    same["까닭"] = (same["까닭"] + " / " + why)[:400]
                    if pneed not in same["받으면_풀리는_것"]:
                        same["받으면_풀리는_것"] = (same["받으면_풀리는_것"] + " / " + pneed)[:300]
                else:
                    out.append({"기준": k, "사유": pname, "상태": pstate, "까닭": why[:300], "받으면_풀리는_것": pneed})
            continue
        rb = meta.get("review_blockers") if k == "S0b" else None
        if isinstance(rb, list) and any(isinstance(x, dict) and x.get("사유") for x in rb):
            for x in rb:
                if isinstance(x, dict) and x.get("사유"):
                    out.append({"기준": k, "사유": str(x["사유"])[:60], "상태": str(x.get("상태") or STATE_JUDGE)[:80], "까닭": str(x.get("까닭") or why)[:300],
                                "받으면_풀리는_것": str(x.get("받으면_풀리는_것") or x.get("받으면 풀리는 것") or need)[:200]})
            continue
        if k == "S8" and WCA_TESTED_NO in why:            # 분석대상 쪽 자료가 빠짐 — 후보 회사에 물을 것이 아님(질문지에 싣지 않음)
            out.append({"기준": k, "사유": "분석대상 운전자본 자료", "상태": "분석대상 입력에 없음", "까닭": why[:300],
                        "받으면_풀리는_것": "분석대상(tested_party)의 재고·매출채권·매입채무(분석 연도 전부)"})
            continue
        if k == "S8" and WCA_FLIP in why:
            name, need = "운전자본 조정이 결과를 뒤집음", "조정 전·후 지표의 부호가 바뀌어도 이 회사를 비교대상으로 쓸 수 있는지에 대한 판단(OECD 3.51 — 큰 조정이 필요하면 비교가능성이 충분하지 않을 수 있음)"
        if st == "검토 필요":
            state = STATE_JUDGE
        else:
            note = next((str(gaps[c]) for c in cols if gaps.get(c)), "")
            if _GAP_NONE.search(note):
                state = f"{STATE_NONE}({note})"
            elif _GAP_NOITEM.search(note):
                state = f"{STATE_JUDGE}({note[:60]}) — 거래가 없는 것인지 확인(0으로 보지 않음)"
            elif k == "S9b" and NO_COGS in why:
                name, need = "매출원가", "매출원가 금액(손익계산서) — 특수관계 매입 금액은 이미 있음"
                state = f"{STATE_GIVEN}(특수관계 매입 금액은 있고 매출원가 금액이 없음)"
            elif k == "S9b" and ZERO_COGS in why:
                need = "특수관계 매입을 무엇에 견줄지(매출 등)에 대한 판단 — 매입 금액은 이미 있고 매출원가는 0"
                state = f"{STATE_JUDGE}(매출원가가 0이라 매입 ÷ 매출원가를 내지 못함)"
            elif _GAP_UNREAD.search(note):
                state = f"{STATE_UNREAD}({note}) — 공시 원문의 그 표를 직접 확인"
            elif k == "S0" and "분석대상 기능" in why:
                state = "분석대상 입력에 없음" if "입력 없음" in why else STATE_JUDGE
            else:                                             # 까닭이 없거나 위 두 갈래가 아닌 까닭(분모 없음·표 구조가 애매함 등) — 공시에 있는지 단정하지 않음
                state = f"{STATE_GIVEN}({note or '공시에 있는지는 이 도구가 알 수 없음'})" + (" — 공시 원문을 직접 확인" if note else "")
        same = next((b for b in out if b["사유"] == name), None)
        if same:                                              # 이름이 같은 사유(지분·지배 관계: S1a·S1b, 앞 단계가 같은 이름으로 넘긴 사유)는 하나로 — 한 가지를 두 번 세지 않음
            same["기준"] += "·" + k
            same["까닭"] = (same["까닭"] + " / " + why)[:400]
            if state != same["상태"] and state not in same["상태"]:
                same["상태"] = (same["상태"] + " / " + state)[:200]
            if need and need not in same["받으면_풀리는_것"]:
                same["받으면_풀리는_것"] = (same["받으면_풀리는_것"] + " / " + need)[:300]
            continue
        out.append({"기준": k, "사유": name, "상태": state, "까닭": why[:300], "받으면_풀리는_것": need})
    return out


def _fr(x):
    if x is None:
        return None
    if isinstance(x, bool):
        raise ValueError
    if isinstance(x, str):
        x = x.strip().replace(",", "")
        if x == "":
            return None
    return Fraction(str(x))


def _pct(x, d=3):
    return None if x is None else round(float(x) * 100, d)


def load_rows(file_path=None, rows=None, column_map=None):
    """CSV/XLSX(첫 시트, 첫 행 머리글) 또는 행 목록. column_map으로 DB 열 이름을 표준 열에 연결."""
    from itertools import islice
    from ..security import spreadsheet_file

    max_rows = 50_000
    if rows is None:
        if not file_path:
            raise ValueError("file_path 또는 rows 중 하나 필요")
        p = spreadsheet_file(file_path, {".xlsx", ".xlsm", ".csv"})
        if p.suffix.lower() in {".xlsx", ".xlsm"}:
            from openpyxl import load_workbook

            book = load_workbook(p, read_only=True, data_only=True, keep_links=False)
            try:
                ws = book.worksheets[0]
                if (ws.max_column or 0) > 256 or (ws.max_row or 0) > max_rows + 1:
                    raise ValueError("통합 문서 행 또는 열 수 상한을 초과했습니다")
                it = ws.iter_rows(values_only=True, max_col=ws.max_column or 256)
                head = [str(h).strip() if h is not None else "" for h in next(it, ())]
                records = list(islice(it, max_rows + 1))
                if len(records) > max_rows:
                    raise ValueError("입력 행 수 상한을 초과했습니다")
                rows = [dict(zip(head, r)) for r in records if any(v is not None for v in r)]
            finally:
                book.close()
        else:
            with p.open(encoding="utf-8-sig", newline="") as f:
                rows = list(islice(csv.DictReader(f), max_rows + 1))
    if len(rows) > max_rows:
        raise ValueError("입력 행 수 상한을 초과했습니다")
    cmap = column_map or {}
    return [{cmap.get(k, k): v for k, v in r.items()} for r in rows]


def _pli_parts(y, pli):
    """(분자, 분모) — 거래순이익은 매출 − 매출원가 − 판관비(cogs·opex가 있을 때), 없으면 보고 영업이익."""
    rev, cogs, opex = y.get("revenue"), y.get("cogs"), y.get("opex")
    op = (rev - cogs - opex) if (rev is not None and cogs is not None and opex is not None and y.get("_op_source") == "recalc") else y.get("operating_profit")
    if pli == "OM":
        return op, rev
    if pli == "NCP":
        return op, (cogs + opex) if cogs is not None and opex is not None else None
    if pli == "BERRY":
        return (rev - cogs) if cogs is not None else None, opex
    if pli == "ROA":
        return op, y.get("total_assets")
    raise ValueError(pli)


def _avg(years_data, years, pli, averaging):
    if averaging == "weighted":
        nums = [_pli_parts(years_data[y], pli) for y in years]
        if any(a is None or b is None for a, b in nums) or sum(b for _, b in nums) == 0:
            return None
        return sum(a for a, _ in nums) / sum(b for _, b in nums)
    vals = []
    for y in years:
        a, b = _pli_parts(years_data[y], pli)
        if a is None or not b:
            return None
        vals.append(a / b)
    return sum(vals) / len(vals)


def _wc_ratio(years_data, years):
    s = Fraction(0); r = Fraction(0)
    for y in years:
        d = years_data[y]
        if any(d.get(k) is None for k in ("inventory", "receivables", "payables")):
            return None
        s += d["inventory"] + d["receivables"] - d["payables"]; r += d["revenue"]
    return s / r if r else None


def _ratio_avg(years_data, years, field):
    """Σ항목 / Σ매출(지표의 가중평균과 같은 방식). 그 항목이 비어 있는 해는 분자·분모 모두 뺌."""
    ys = [y for y in years if years_data[y].get(field) is not None and years_data[y].get("revenue")]
    if not ys:
        return None
    return sum(years_data[y][field] for y in ys) / sum(years_data[y]["revenue"] for y in ys)


def _rel_total(yd, years):
    """특수관계 수익·비용 합산 ÷ 매출(S9c) — 특수관계 열이 하나라도 있는 분석 연도만 모아 금액을 더하고 그 해 매출 합으로 나눔(지표의 가중평균과 같은 방식).
    반환 None(특수관계 열이 있는 해가 없음) 또는 {'합산', '매출쪽', '비용쪽', '방향모름'(소수, 아는 금액만), '빠진': [갈래 이름], '연도'}.
    매출 쪽 = 매출 + 그 밖의 수익, 비용 쪽 = 매입 + 그 밖의 비용, 방향 모름 = 수익인지 비용인지 원문에 없는 그 밖의 거래(합산에만 들어감).
    그 밖의 수익·비용은 세 열 가운데 하나라도 값이 있으면 그 해는 읽은 것으로 본다(빈 열은 그 갈래에 거래가 없다는 뜻으로 0). 빠진 갈래가 있으면 합산은 아는 것만 더한 하한."""
    cols = ("related_party_revenue", "related_party_purchase", *REL_OTHER_COLS)
    ys = [y for y in years if y in yd and yd[y].get("revenue") and yd[y].get("operating_profit") is not None and any(yd[y].get(k) is not None for k in cols)]
    if not ys:
        return None
    rev = sum(yd[y]["revenue"] for y in ys)
    g = lambda k: sum((yd[y].get(k) or 0) for y in ys)
    missing = [name for name, pcols, _need in REL_PARTS if any(all(yd[y].get(k) is None for k in pcols) for y in ys)]
    sales, cost, undirected = g("related_party_revenue") + g("related_party_other_income"), g("related_party_purchase") + g("related_party_other_expense"), g("related_party_other")
    # 특수관계 매출(매입)을 모르는데 그 쪽에 더한 금액이 0이면 '매출 쪽 0.0%'로 보이지 않게 모름(None) — 0보다 크면 아는 것만 더한 값
    side = lambda v, part: None if part in missing and not v else v / rev
    return {"합산": (sales + cost + undirected) / rev, "매출쪽": side(sales, "특수관계 매출"), "비용쪽": side(cost, "특수관계 매입"), "방향모름": undirected / rev, "빠진": missing, "연도": ys}


def _rel_total_txt(t):
    """합산 한 줄 — '합산 31.2%(매출 쪽 0.4% · 비용 쪽 30.8%)'. 빠진 갈래가 있으면 하한이라고 적음."""
    if t is None:
        return "특수관계 거래 자료 없음"
    sd = lambda k, w: f"{w} 모름" if t[k] is None else f"{w} {_pct(t[k], 1)}%"
    parts = [sd("매출쪽", "매출 쪽"), sd("비용쪽", "비용 쪽")] + ([f"수익·비용 방향 모름 {_pct(t['방향모름'], 1)}%"] if t["방향모름"] else [])
    return f"합산 {_pct(t['합산'], 1)}%({' · '.join(parts)})" + (f" — {'·'.join(t['빠진'])} 모름(아는 것만 더한 하한)" if t["빠진"] else "")


def _related_shares(yd, years):
    """특수관계 매출 ÷ 매출, 매입 ÷ 매출원가(실질 지배 신호 S9·S9b와 같은 값)와 수익·비용 합산 ÷ 매출(S9c, 매출 쪽·비용 쪽) — 소수 퍼센트, 자료 없으면 None. 기준과 상관없이 표시용."""
    have = [y for y in years if y in yd and yd[y].get("revenue") is not None and yd[y].get("operating_profit") is not None]
    sv = _ratio_avg(yd, have, "related_party_revenue") if have else None
    pys = [y for y in have if yd[y].get("related_party_purchase") is not None and yd[y].get("cogs")]
    pv = sum(yd[y]["related_party_purchase"] for y in pys) / sum(yd[y]["cogs"] for y in pys) if pys else None
    t = _rel_total(yd, years)
    return {"특수관계_매출%": _pct(sv, 1), "특수관계_매입%": _pct(pv, 1),
            "특수관계_합산%": _pct(t["합산"], 1) if t else None, "특수관계_매출쪽%": _pct(t["매출쪽"], 1) if t else None, "특수관계_비용쪽%": _pct(t["비용쪽"], 1) if t else None,
            **({"특수관계_수익비용_방향모름%": _pct(t["방향모름"], 1)} if t and t["방향모름"] else {}),
            "특수관계_합산_빠진_갈래": (t["빠진"] if t else [n for n, _c, _x in REL_PARTS])}


LAW_CHECKED_YEAR = 2026      # 근거 조문을 법제처 시행본과 대조한 마지막 사업연도 — 그 뒤 사업연도는 선별은 하되 개정 여부를 확인하라고 알림


def _basis(tested_year):
    if tested_year >= 2021:
        b = ("국제조세조정에 관한 법률 제8조①, 시행령 제8조①·제14조·제15조①③④⑤⑥" + ("⑦" if tested_year >= 2022 else "")
             + ", 시행규칙 제6조①③·제7조①·제9조, 법 제2조①3호·영 제2조②(특수관계 50%)")
        if tested_year == 2021:
            b += " — 제15조⑦(2022.2.15. 신설)은 2022.2.15. 이후 신고하거나 결정·경정하는 경우부터라(대통령령 제32423호 부칙 제5조) 2021 사업연도분도 그 뒤에 신고하면 적용"
        if tested_year >= 2022:
            b += ", 시행규칙 별지 제1호서식 작성방법 10(정상사분위범위, 2022.3.18. 시행규칙부터)"
        return b
    return ("구 국제조세조정에 관한 법률 제5조①, 구 시행령 제4조·제5조·제6조①②④⑤⑨, 구 시행규칙 제2조·제2조의2 "
            "(2021.1.1. 전 개시 사업연도 — 조문 번호가 현행과 다름. 구 시행령 제6조④⑤를 거주자의 신고에도 쓰게 한 개정(대통령령 제30405호)은 부칙 제2조에 따라 2020.1.1. 이후 개시 과세연도분부터, "
            "분석절차는 구 시행규칙 제2조의2①(2019.3.20.부터 ②))")


def _parse(rows):
    문제, companies = [], {}
    pct_small = []
    seen = set()
    for i, r in enumerate(rows):
        cid = str(r.get("company_id") or "").strip()
        if not cid:
            문제.append(f"{i + 1}행 — company_id 없음"); continue
        try:
            y = int(str(r.get("year")).strip())
        except (TypeError, ValueError):
            문제.append(f"{i + 1}행({cid}) — year가 정수가 아님"); continue
        if (cid, y) in seen:
            문제.append(f"{cid} {y} — 회사×연도 중복"); continue
        seen.add((cid, y))
        rec = {}
        for k in NUM_COLS:
            try:
                rec[k] = _fr(r.get(k))
            except (ValueError, ArithmeticError):
                문제.append(f"{cid} {y} — {k} 숫자 아님: {r.get(k)!r}")
        if rec.get("revenue") is not None and rec["revenue"] < 0:
            문제.append(f"{cid} {y} — 매출이 음수")
        seg, msp = rec.get("relevant_segment_share"), rec.get("max_shareholder_pct")
        if seg is not None and not 0 <= seg <= 1:           # 해당 부문 비중은 소수(0.7) — 백분율(70)이면 S10이 늘 통과함
            문제.append(f"{cid} {y} — relevant_segment_share는 0~1 소수(백분율이 아님): {r.get('relevant_segment_share')!r}")
            rec["relevant_segment_share"] = None
        if msp is not None and not 0 <= msp <= 100:         # 최대주주 지분율은 백분율(60)
            문제.append(f"{cid} {y} — max_shareholder_pct는 0~100 백분율: {r.get('max_shareholder_pct')!r}")
            rec["max_shareholder_pct"] = None
        elif msp is not None and 0 < msp <= 1:              # 0.6은 60%를, 1은 100%를 소수로 넣었을 수 있음 — 0.6%로 읽으면 독립성 검사를 그냥 지나감
            pct_small.append(f"{cid} {y}: {float(msp)}")
        sh = [rec[k] for k in _SHARE_COLS.values() if rec.get(k) is not None]
        if any(v < 0 or v > 1 for v in sh) or sum(sh, Fraction(0)) > Fraction(1001, 1000):   # 매출 구성은 소수(0.4) — 백분율(40)로 넣으면 한쪽 기능으로 굳어 버림
            문제.append(f"{cid} {y} — 매출 구성 비율(share_product·share_merchandise·share_service)은 0~1 소수이고 합이 1을 넘을 수 없음(백분율이 아님)")
            for k in _SHARE_COLS.values():
                rec[k] = None
        c = companies.setdefault(cid, {"company_id": cid, "years": {}, "meta": {}})
        rec["_src"] = {k: str(r[k]).strip() for k in SRC_COLS if r.get(k) not in (None, "")}
        c["years"][y] = rec
        for k in JSON_COLS:                                   # 구조가 있는 칸 — 목록·사전 그대로(파일에서 오면 JSON 글)
            v = r.get(k)
            if isinstance(v, str) and v.strip()[:1] in "[{":
                try:
                    v = json.loads(v)
                except ValueError:
                    v = None
            if isinstance(v, (dict, list)) and v and k not in c["meta"]:
                c["meta"][k] = v
        for k in META_COLS:
            v = r.get(k)
            if v not in (None, "") and k not in c["meta"] and not (k in ("owner_kind", "owner_name") and c["meta"].get("_owner_locked")):
                c["meta"][k] = str(v).strip()
        msp_ = rec.get("max_shareholder_pct")
        if msp_ is not None and (c["meta"].get("max_shareholder_pct") is None or msp_ > c["meta"]["max_shareholder_pct"]):
            c["meta"]["max_shareholder_pct"] = msp_             # 연도마다 다르면 가장 큰 값(어느 해든 특수관계 수준이면 걸리게)
            c["meta"]["_owner_locked"] = True                   # 지분율이 한 번이라도 적히면 주주 종류·이름은 가장 큰 지분율 행에서만 받음
            for k in ("owner_kind", "owner_name"):              # 다른 해의 주주와 섞지 않음(그 행에 없으면 모름)
                v = r.get(k)
                if v not in (None, ""):
                    c["meta"][k] = str(v).strip()
                else:
                    c["meta"].pop(k, None)
        elif msp_ is not None and msp_ == c["meta"]["max_shareholder_pct"]:   # 같은 지분율이 적힌 다른 행 — 비어 있던 주주 종류·이름만 채움
            for k in ("owner_kind", "owner_name"):
                v = r.get(k)
                if v not in (None, "") and k not in c["meta"]:
                    c["meta"][k] = str(v).strip()
        if any(rec.get(k) is not None for k in _SHARE_COLS.values()) and y >= c["meta"].get("_share_year", y):   # 매출 구성은 가장 늦은 해 것
            c["meta"]["_share_year"] = y
            got = {f: rec.get(k) for f, k in _SHARE_COLS.items()}
            full = sum(v for v in got.values() if v is not None) >= Fraction(999, 1000)      # 넣은 칸만으로 매출 전부면 빈 칸은 0, 아니면 모르는 값으로 둠
            c["meta"]["_shares"] = {f: (Fraction(0) if v is None and full else v) for f, v in got.items()}
        if rec.get("relevant_segment_share") is not None:       # 가장 작은 값
            c["meta"]["relevant_segment_share"] = min(c["meta"].get("relevant_segment_share", rec["relevant_segment_share"]), rec["relevant_segment_share"])
        for k in ("manual_decision", "manual_reason"):          # 사람 판단은 어느 행에 적혀 있어도 받되, 회사 안에서 서로 다르면 오류
            v = str(r.get(k) or "").strip()
            if v and c["meta"].get(k) and c["meta"][k] != v:
                문제.append(f"{cid} — {k}가 행마다 다름({c['meta'][k]!r} / {v!r})")
    if not companies:
        문제.append("후보 행이 없음")
    for need in ("company_name", "country", "industry_code"):
        miss = [c for c, v in companies.items() if need not in v["meta"]]
        if miss:
            문제.append(f"{need} 없음: {', '.join(miss[:5])}")
    return 문제, companies, pct_small


def norm_function(x):
    """분석대상·후보의 기능 대분류 이름 → 제조·유통·서비스·무형자산·플랫폼(판매·도매·소매는 유통, 용역은 서비스). 모르는 값은 None."""
    v = str(x or "").strip()
    v = _FUNCTION_ALIAS.get(v, v)
    return v if v in FUNCTIONS else None


def _function(m):
    """후보의 기능 대분류 → (제조|유통|서비스|무형자산·플랫폼|혼합|None, 근거). function_major 열이 있으면 그것, 없으면 매출 구성 비율
    (share_product 제품·share_merchandise 상품·share_service 용역) 가운데 50% 이상인 것. 판정은 숫자로만 — 사업 설명 글은 보지 않는다."""
    given = str(m.get("function_major") or "").strip()
    if given:
        f = norm_function(given)
        return (f or ("혼합" if given == "혼합" else None)), (m.get("function_basis") or f"입력 function_major={given}")
    sh = m.get("_shares")
    if not sh:
        return None, "매출 구성 자료 없음(function_major·share_product·share_merchandise·share_service)"
    ev = "매출 구성 " + ", ".join(f"{k} {float(v) * 100:.0f}%" for k, v in sh.items() if v)
    known = {k: v for k, v in sh.items() if v is not None}
    top = max(known.values())
    lead = [k for k, v in known.items() if v == top]
    if top > Fraction(1, 2) or (top == Fraction(1, 2) and len(lead) == 1 and len(known) == len(sh)):   # 정확히 50%는 빈 칸이 없을 때만(빈 칸이 나머지 50%일 수 있음)
        return lead[0], ev
    if len(lead) > 1 and top == Fraction(1, 2):
        return "혼합", ev + " — 두 기능이 50%씩"
    if len(known) < len(sh):
        return None, ev + " — 일부 칸만 있어 가르지 못함"
    return "혼합", ev + " — 어느 하나도 50% 미만"


_KSIC_RANGE = {"제조": (10, 34), "유통": (45, 47)}       # 한국표준산업분류 대분류 C 제조업·G 도매 및 소매업의 중분류 번호


def _ksic_function(code):
    """국내 등록 업종코드 앞 두 자리 → 제조·유통(그 밖·모름은 None)."""
    d = "".join(ch for ch in str(code or "") if ch.isdigit())[:2]
    if len(d) < 2:
        return None
    return next((f for f, (lo, hi) in _KSIC_RANGE.items() if lo <= int(d) <= hi), None)


def _rel_values(yd, years):
    """(특수관계 매출 ÷ 매출, 특수관계 매입 ÷ 매출원가) — 자료 없으면 None."""
    have = [y for y in years if y in yd and yd[y].get("revenue") is not None and yd[y].get("operating_profit") is not None]
    sv = _ratio_avg(yd, have, "related_party_revenue") if have else None
    pys = [y for y in have if yd[y].get("related_party_purchase") is not None and yd[y].get("cogs")]
    pv = sum(yd[y]["related_party_purchase"] for y in pys) / sum(yd[y]["cogs"] for y in pys) if pys else None
    return sv, pv


def _screen_company(c, years, sc, tested):
    """회사 하나를 모든 스크린으로 평가 → {스크린: (상태, 사유)}.
    상태: 통과·탈락·표시·검토 필요(사람이 확인할 신호)·미확인(켜진 검사인데 자료가 없어 못 함)·건너뜀(꺼진 검사)."""
    m, yd = c["meta"], c["years"]
    out = {}
    # S0 기능 대분류 — 분석대상과 후보가 제조·유통·서비스 가운데 같은 쪽인지. 자료가 없으면 건너뛰지 않고 미확인.
    tf = tested.get("_function")
    cf, cev = _function(m)
    if tf is None:
        out["S0"] = ("미확인", "분석대상 기능(tested_party.function) 입력 없음 — 제조·유통 가르기를 하지 못함")
    elif cf is None or cf == "혼합":
        out["S0"] = ("미확인", f"후보 기능 대분류를 가르지 못함({cev}) — 물을 것: 매출 가운데 직접 만든 제품·사서 되판 상품·용역의 비중")
    elif cf != tf and tf not in _SHARE_COLS and not str(m.get("function_major") or "").strip():
        out["S0"] = ("미확인", f"분석대상 기능({tf})은 매출 구성 비율(제품·상품·용역)로 가를 수 없음({cev}) — 물을 것: 후보가 같은 기능인지 확인해 function_major 열에 넣기")
    elif cf != tf:
        out["S0"] = ("탈락", f"기능 대분류 다름 — 후보 {cf}({cev}), 분석대상 {tf}")
    else:
        out["S0"] = ("통과", "")
    # S0b 앞 단계 정성 검토(조문 MCP tp_comparability_review 권고, 또는 사람의 검토) — 결과가 없으면 미확인.
    qs = review_values(m.get("qualitative_review"))
    qq = (m.get("review_questions") or "").strip()
    outs = [q for q in qs if q in REVIEW_OUT]
    if not qs:
        out["S0b"] = ("미확인", "기능·품목 정성 검토 결과 없음(qualitative_review) — 물을 것: 취급 품목·거래단계·마케팅·연구개발이 분석대상과 비슷한지")
    elif SPLIT in qs or (outs and len(outs) < len(qs)):
        out["S0b"] = (SPLIT, f"앞 단계 정성 검토가 갈림({' / '.join(qs)}) — 같은 자료를 여러 번 판정했는데 제외와 제외 아님이 엇갈려 자동으로 넣지도 빼지도 않음. "
                             f"물을 것: {qq or '갈린 신호(품목·거래단계·마케팅·연구개발)의 근거 문장을 원문에서 확인'}")
    elif outs:
        out["S0b"] = ("탈락", f"앞 단계 정성 검토에서 제외 — {qq or '사유 입력 없음'}")
    elif all(q in REVIEW_OK for q in qs):
        mk = _marks(m)
        out["S0b"] = ("표시", "앞 단계 정성 검토 포함 — " + " / ".join(str(x.get("까닭") or x["사유"])[:160] for x in mk) + " · " + MARK_REJECT) if mk else ("통과", "")
    else:
        out["S0b"] = ("검토 필요", f"앞 단계 정성 검토가 사람 확인으로 남김 — 물을 것: {qq or '품목·거래단계·마케팅·연구개발 차이와 조정 가능 여부'}")
    # S1a 지배주주 — 확인 신호. 독립성 판정은 특수관계 거래 합산(S9c)이 한다.
    ind = (m.get("bvd_independence") or "").upper()
    sh = m.get("max_shareholder_pct")
    kind = str(m.get("owner_kind") or "").strip() or "모름"
    who = f"{m.get('owner_name') or '최대주주'} {float(sh):g}%" if sh is not None else ""
    note = (m.get("control_note") or "").strip()
    rt = _rel_total(yd, years)
    rel_known = rt is not None and not rt["빠진"]
    rel_txt = "특수관계 거래 " + _rel_total_txt(rt)
    ask_parent = "물을 것: 그 주주·계열사와의 매출·매입이 얼마이고 거래 조건이 독립 거래와 같은지"
    if kind == "자기주식":
        out["S1a"] = ("미확인", f"주주 표에서 가장 큰 칸이 자기주식({who}) — 자기주식은 주주가 아님. 물을 것: 자기주식을 뺀 최대주주가 누구(법인·개인)이고 지분율이 얼마인지")
    elif sh is None and not ind:
        if note:
            out["S1a"] = ("검토 필요", f"{NO_INDEP} · 지배·계열 관계 서술 있음({note}) — {ask_parent}(법 제2조①3호·영 제2조②)")
        else:
            out["S1a"] = ("건너뜀", f"{NO_INDEP} — 지분은 확인 신호일 뿐이라 독립성은 특수관계 거래 합산(S9c)으로 판정")
    elif sh is not None and sh >= 50:
        if kind == "개인":
            out["S1a"] = ("표시", f"{who}(개인) — 개인·가족 소유는 특수관계 거래를 뜻하지 않아 지분만으로 빼지 않음(영 제2조②의 50%는 거래 당사자 사이 기준). {rel_txt}")
        else:
            out["S1a"] = ("검토 필요", f"{who}({'법인' if kind == '법인' else '법인·개인 구분 모름'}) 지배주주 — 자동 탈락 아님, {ask_parent}. {rel_txt}")
    else:
        out["S1a"] = ("통과", "")
    lim = sc["independence_pct"]
    grades = [x.upper() for x in (sc["independence_bvd_reject"] or [])]
    if lim is None and not grades:
        out["S1b"] = ("건너뜀", "꺼짐")
    elif (sh is None or lim is None) and not ind:            # 지분 기준이 꺼져 있으면 등급이 없을 때 볼 것이 없음
        out["S1b"] = ("건너뜀", f"{NO_INDEP} — S1a·S9c에서 봄" if sh is None else "독립성 지표(bvd_independence) 없음 — 지분 기준은 꺼져 있어 등급으로만 봄")
    elif lim is not None and kind == "자기주식" and not (ind and ind in grades):
        out["S1b"] = ("건너뜀", "가장 큰 칸이 자기주식 — 최대주주 지분율이 아님(S1a에서 물음)")
    elif (lim is not None and sh is not None and sh >= lim) or (ind and ind in grades):   # 지분 기준을 끄고 등급만 켰으면 등급으로만 봄
        why = f"독립성 지표 {ind or '-'}·" + (f"최대주주 {float(sh):.0f}%" if sh is not None else "최대주주 지분 자료 없음") + (f" — 관행 기준 {lim}%" if lim is not None else f" — 탈락 등급 {'·'.join(grades)}(지분 기준은 꺼짐)")
        if sc.get("practice_action") == "exclude":
            out["S1b"] = ("탈락", why + "(practice_action=exclude)")
        elif kind == "개인":
            out["S1b"] = ("표시", why + " · 개인 주주 — 지분만으로 빼지 않음")
        elif rel_known:
            out["S1b"] = ("표시", why + f" · {rel_txt}로 독립성은 거래 합산(S9c)이 판정")
        else:
            out["S1b"] = ("검토 필요", why + f" · {rel_txt} — 물을 것: 최대주주가 법인인지, 그 주주와의 매출·매입이 얼마인지")
    else:
        out["S1b"] = ("통과", "")
    return _screen_rest(m, yd, years, sc, tested, out)


def _screen_rest(m, yd, years, sc, tested, out):
    """S2~S11 — 독립성(S1a·S1b) 뒤의 스크린."""
    have = [y for y in years if y in yd and yd[y].get("revenue") is not None and yd[y].get("operating_profit") is not None]
    if len(have) == len(years):
        out["S2"] = ("통과", "")
    elif sc.get("require_all_years") or not have:
        out["S2"] = ("탈락", f"분석 연도 {len(years)}개 중 {len(have)}개만 매출·영업이익 있음")
    else:
        out["S2"] = ("표시", f"분석 연도 {len(years)}개 중 {len(have)}개({', '.join(map(str, have))})만 자료 — 있는 연도로 평균(연도별 비교기업 갱신 허용)")
    codes = sc["industry_codes"]
    if codes:
        code = m.get("industry_code", "")
        out["S3"] = ("통과", "") if code in [str(x) for x in codes] else ("탈락", f"업종코드 {code} — 탐색 조건({', '.join(map(str, codes))}) 밖")
    else:
        out["S3"] = ("건너뜀", "업종코드 조건 없음")
    if not have:
        for k in ("S4", "S5", "S6", "S7", "S8", "S9c", "S9", "S9b", "S10"):
            out[k] = ("건너뜀", "자료 없음(S2에서 탈락)")
    else:
        if sc["size_min"] is None and sc["size_max"] is None:
            out["S4"] = ("건너뜀", "규모 조건 없음")
        elif sc.get("_mixed_currency") and not sc.get("fx"):
            out["S4"] = ("건너뜀", "통화가 섞였는데 환율(fx) 없음 — 규모를 비교하지 않음")
        else:
            cur = m.get("currency", "")
            if sc.get("_mixed_currency") and cur not in (sc.get("fx") or {}):
                out["S4"] = ("건너뜀", f"통화 {cur or '(없음)'}의 환율이 fx에 없음 — 규모를 비교하지 않음")
                rate = None
            else:
                rate = Fraction(str((sc.get("fx") or {}).get(cur, 1)))
        if have and out.get("S4") is None:
            ar = sum(yd[y]["revenue"] for y in have) / len(have) * rate
            lo, hi = sc["size_min"], sc["size_max"]
            ok = (lo is None or ar >= Fraction(str(lo))) and (hi is None or ar <= Fraction(str(hi)))
            out["S4"] = ("통과", "") if ok else ("탈락", f"평균 매출 {float(ar):,.0f} — 규모 범위 밖")
        losses = sum(1 for y in have if yd[y]["operating_profit"] < 0)
        if sc["loss_years"] is None:
            out["S5"] = ("건너뜀", "꺼짐")
        elif losses >= sc["loss_years"]:
            if sc["crisis_exception"]:
                out["S5"] = ("검토 필요", f"[L2] 영업손실 {losses}개 연도 — 경제위기 손실기업 예외(영 제15조⑦) 적용 여부 검토")
            elif sc.get("loss_action") == "exclude":
                out["S5"] = ("탈락", f"[L2] 분석 연도 중 {losses}개 연도 영업손실")
            else:
                out["S5"] = ("검토 필요", f"[L2] 분석 연도 {len(have)}개 중 {losses}개 연도 영업손실 — 사람 확인(손실만으로 제외하지 않음, OECD 3.64~3.65)")
        elif losses:
            out["S5"] = ("표시", f"[L1] 영업손실 {losses}개 연도 — 표시만")
        else:
            out["S5"] = ("통과", "")
        # S6·S7 연구개발·광고 — 관행 기준. 넘으면 확인 신호(사람이 기능 차이·조정 가능 여부를 확인), practice_action=exclude일 때만 탈락.
        for key, field, lim_key, label, ask in (("S6", "rnd_expense", "rnd_max", "연구개발비/매출", "연구개발이 이익률에 영향을 주는 기술·무형자산을 만드는지, 분석대상과의 차이를 조정할 수 있는지"),
                                                ("S7", "advertising_expense", "adv_max", "광고선전비/매출", "자체 브랜드·마케팅 기능이 있는지, 분석대상과의 차이를 조정할 수 있는지")):
            v = _ratio_avg(yd, have, field)
            if sc[lim_key] is None:
                out[key] = ("건너뜀", "꺼짐")
            elif v is None:
                out[key] = ("미확인", f"{field} 자료 없음 — 물을 것: {label}")
            elif v > Fraction(str(sc[lim_key])):
                why = f"{label} {_pct(v, 1)}% > {sc[lim_key] * 100:g}%[관행]"
                out[key] = ("탈락", why + "(practice_action=exclude)") if sc.get("practice_action") == "exclude" else ("검토 필요", why + f" — 자동 탈락 아님, 물을 것: {ask}")
            else:
                out[key] = ("통과", "")
        # S9c 특수관계 거래 합산 — 독립성 판정. 수익(매출 + 그 밖의 수익) + 비용(매입 + 그 밖의 비용) ÷ 매출이 기준 이상이면 탈락(기본 25% — 해외 통례, 되살릴 수 있음).
        # 빠진 갈래가 있으면 아는 것만 더한 하한이 이미 기준 이상일 때만 빼고, 아니면 미확인(빠진 갈래를 막는 사유로).
        rt = _rel_total(yd, years)
        lim = sc["related_total_max"]
        m["_rel_missing"] = [n for n, _c, _x in REL_PARTS] if rt is None else rt["빠진"]
        zt = _zero_txt(m) if rt is not None else ""
        if lim is None:
            out["S9c"] = ("건너뜀", "꺼짐(사용자가 끔)" + (f" — {_rel_total_txt(rt)}{zt}" if rt else ""))
        elif rt is not None and rt["합산"] >= Fraction(str(lim)):
            out["S9c"] = ("탈락", f"특수관계 (수익+비용)/매출 {_rel_total_txt(rt)} ≥ {lim * 100:g}% — " + (REL_TOTAL_BASIS if lim == REL_TOTAL_DEFAULT else REL_USER) + zt)
        elif rt is None or rt["빠진"]:
            miss = m["_rel_missing"]
            out["S9c"] = ("미확인", ("특수관계 거래 자료 없음" if rt is None else _rel_total_txt(rt) + f" < {lim * 100:g}%") + zt + f" — {'·'.join(miss)}을 몰라 독립성을 확인하지 못함. "
                                   f"물을 것: {'·'.join(miss)}이 얼마인지(감사보고서 주석 '특수관계자와의 거래')")
        else:
            out["S9c"] = ("표시", f"{_rel_total_txt(rt)} < {lim * 100:g}%{zt}") if zt else ("통과", f"{_rel_total_txt(rt)} < {lim * 100:g}%")   # 0으로 본 갈래가 있으면 확인 신호로 보임(막지 않음)
        # S9·S9b 실질 지배 신호 — 한쪽 비중(매출 ÷ 매출, 매입 ÷ 매출원가)이 50% 이상이면 표시만. related_max·related_purchase_max를 넣으면 그 값으로 탈락(사용자 기준).
        sv, pv = _rel_values(yd, years)
        for key, v, lim_key, label, need in (("S9", sv, "related_max", "특수관계 매출/매출", "related_party_revenue"),
                                             ("S9b", pv, "related_purchase_max", "특수관계 매입/매출원가", "related_party_purchase·cogs")):
            if sc[lim_key] is None:
                out[key] = (("표시", f"{label} {_pct(v, 1)}% ≥ {CONTROL_SIGNAL:.0%} — {CONTROL_NOTE}") if v is not None and v >= Fraction(str(CONTROL_SIGNAL))
                            else ("건너뜀", "판정 꺼짐(기본) — 독립성 판정은 S9c 합산" + (f", {label} {_pct(v, 1)}%" if v is not None else "")))
            elif v is None and key == "S9b" and (py := [y for y in years if y in yd and yd[y].get("revenue") is not None and yd[y].get("operating_profit") is not None
                                                      and yd[y].get("related_party_purchase") is not None]):     # 비율에 쓰는 해에 매입 금액은 있는데 분모(매출원가)가 없거나 0
                if any(yd[y].get("cogs") is None for y in py):
                    out[key] = ("미확인", f"{NO_COGS} — 독립성을 확인하지 못함. 물을 것: 매출원가가 얼마인지(손익계산서)")
                else:
                    out[key] = ("미확인", f"{ZERO_COGS} — 독립성을 확인하지 못함. 물을 것: 특수관계 매입을 매출 등 다른 금액에 견줄지")
            elif v is None:
                out[key] = ("미확인", f"{need} 자료 없음 — 독립성을 확인하지 못함. 물을 것: {label.split('/')[0]}이 얼마인지(감사보고서 주석 '특수관계자와의 거래')")
            elif v >= Fraction(str(sc[lim_key])):
                out[key] = ("탈락", f"{label} {_pct(v, 1)}% ≥ {sc[lim_key] * 100:g}% — " + REL_USER)
            else:
                out[key] = ("통과", "")
        wc = _wc_ratio(yd, have)
        if sc["wc_band"] is None or wc is None or tested.get("_wc") is None:
            out["S8"] = ("건너뜀", "기준 없음" if sc["wc_band"] is None else "운전자본 자료 없음")
        elif abs(wc - tested["_wc"]) > Fraction(str(sc["wc_band"])):
            out["S8"] = ("표시", f"운전자본/매출 {_pct(wc, 1)}% — 분석대상 {_pct(tested['_wc'], 1)}%와 차이 큼(운전자본 조정 검토)")
        else:
            out["S8"] = ("통과", "")
        seg = m.get("relevant_segment_share")
        if seg is None and tested.get("_function") in _SHARE_COLS and m.get("_shares"):
            seg = m["_shares"][tested["_function"]]           # 부문 비중을 따로 안 넣었으면 매출 구성에서 분석대상 기능 쪽 비중
        if sc["segment_min"] is None:
            out["S10"] = ("건너뜀", "꺼짐")
        elif seg is None:
            out["S10"] = ("미확인", "부문 자료 없음(relevant_segment_share·매출 구성) — 물을 것: 분석대상과 같은 사업부문의 매출 비중")
        else:
            out["S10"] = ("통과", "") if seg >= Fraction(str(sc["segment_min"])) else ("탈락", f"해당 부문 비중 {float(seg) * 100:.0f}% < {sc['segment_min'] * 100:g}%")
    flag = (m.get("special_flag") or "").strip()
    out["S11"] = ("탈락", f"특수 상황: {flag}") if flag and flag.lower() in [f.lower() for f in (sc["special_flags"] or [])] else (("표시", f"특수 상황 {flag} — 기준(special_flags) 없음, 사람 확인") if flag else ("통과", ""))
    return out


def _manual(c, decisions):
    d = decisions.get(c["company_id"])
    if d is None and c["meta"].get("manual_decision"):
        d = {"decision": c["meta"]["manual_decision"], "reason": c["meta"].get("manual_reason", ""),
             "evidence": c["meta"].get("evidence", ""), "reviewer": c["meta"].get("reviewer", "")}
    return d


def _run(companies, tested, years, tested_years, pli, averaging, sc, decisions, qmethod, wca, use_outlier_exclusion=False):
    rows = {}
    for cid, c in companies.items():
        res = _screen_company(c, years, sc, tested)
        d = _manual(c, decisions)
        if d:
            dec = str(d.get("decision", "")).lower()
            if dec == "reject":
                res["S12"] = ("탈락", f"수동 탈락: {d['reason']}")
            elif dec == "accept":                          # 사람이 사유를 달아 채택 — 탈락을 되살리고, 미확인·검토 필요를 확인한 것으로 봄
                for k in [k for k, (s, _) in res.items() if s == "탈락"]:
                    res[k] = ("통과(수동 채택)", res[k][1] + f" → 수동 채택: {d['reason']}")
                for k in [k for k, (s, _) in res.items() if s in ASKS]:
                    res[k] = ("통과(수동 확인)", res[k][1] + f" → 사람 확인: {d['reason']}")
                res["S12"] = ("채택", f"수동 채택: {d['reason']}")
        else:
            res["S12"] = ("통과", "")
        rows[cid] = res
    final = [cid for cid, r in rows.items() if not any(s == "탈락" for s, _ in r.values())]
    vals = {}
    def yrs(cid):
        yd = companies[cid]["years"]
        have = [y for y in years if y in yd and yd[y].get("revenue") is not None and yd[y].get("operating_profit") is not None]
        return years if sc.get("require_all_years") else have
    for cid in final:
        v = _avg(companies[cid]["years"], yrs(cid), pli, averaging)
        if v is None:
            rows[cid]["S2"] = ("탈락", f"{pli} 계산에 필요한 항목 없음")
            continue
        if wca:
            wc = _wc_ratio(companies[cid]["years"], yrs(cid))
            d = _manual(companies[cid], decisions)
            okd = d and str(d.get("decision", "")).lower() == "accept"        # 사람이 사유를 달아 채택한 회사는 새 S8 상태도 확인한 것으로 봄
            mark = lambda st, why: ("통과(수동 확인)", why + f" → 사람 확인: {d['reason']}") if okd else (st, why)
            if wc is None or tested.get("_wc") is None:     # 조정 때문에 빼지 않음(2026-12-26) — 조정하지 않은 지표로 남기고 미확인
                rows[cid]["S8"] = mark("미확인", WCA_NO_DATA + (f" — {WCA_TESTED_NO}" if tested.get("_wc") is None else ""))
            else:
                v0 = v
                v = v - Fraction(str(wca["rate"])) * (wc - tested["_wc"])     # 운전자본 조정(단순형)
                if v0 * v < 0:                                                 # 조정이 이익·손실 부호를 바꿈(0은 부호 변화로 보지 않음) — 사람 확인, 숫자 문턱은 두지 않음
                    prev = rows[cid]["S8"][1] if rows[cid].get("S8", ("", ""))[0] == "표시" else ""
                    rows[cid]["S8"] = mark("검토 필요", f"{WCA_FLIP}: 조정 전 {_pct(v0)}% → 조정 후 {_pct(v)}%" + (f" · {prev}" if prev else ""))
        vals[cid] = v
    split = [c for c in final if c in vals and any(s == SPLIT for s, _ in rows[c].values())]      # 값은 계산해 두되 범위에는 넣지 않음
    final = [c for c in final if c in vals and c not in split]
    stats = None
    if len(final) >= 2:
        xs = sorted(vals[c] for c in final)
        q1, q3 = _quantile(xs, Fraction(1, 4), qmethod), _quantile(xs, Fraction(3, 4), qmethod)
        out_ids = []
        if sc.get("outlier_k") is not None:
            k = Fraction(str(sc["outlier_k"]))
            out_ids = [c for c in final if vals[c] > q3 + k * (q3 - q1) or vals[c] < q1 - k * (q3 - q1)]
        for c in final:
            rows[c]["S13"] = (("표시", f"지표 {_pct(vals[c])}% — {sc['outlier_k']}×IQR 밖, 자동 탈락하지 않음(빼려면 수동 탈락에 사유)") if c in out_ids
                              else ("통과", "") if sc.get("outlier_k") is not None else ("건너뜀", "꺼짐"))
        if use_outlier_exclusion and out_ids:
            final = [c for c in final if c not in out_ids]
            xs = sorted(vals[c] for c in final)
            q1, q3 = _quantile(xs, Fraction(1, 4), qmethod), _quantile(xs, Fraction(3, 4), qmethod)
        if len(final) >= 2:
            stats = {"n": len(final), "min": xs[0], "q1": q1, "med": median_of(xs, qmethod), "q3": q3, "max": xs[-1],
                     "outliers": out_ids}
    tv = _avg(tested["years"], tested_years, pli, averaging if len(tested_years) > 1 else "weighted")
    return rows, final, vals, stats, tv


def comparable_screen(rows=None, file_path=None, column_map=None, tested_party=None, analysis_years=None, tested_year=None,
                      pli="OM", averaging="weighted", tested_years=None, screens=None, manual_decisions=None, search_log=None,
                      quartile_method="nts", wca=None, multi_year_reason=None, op_source="reported", fx=None, sensitivity=True,
                      internal_comparable=None):
    문제 = []
    if pli not in PLI:
        문제.append(f"pli — {', '.join(PLI)} 중 하나")
    if averaging not in ("weighted", "simple"):
        문제.append("averaging — 'weighted'(Σ분자/Σ분모, 기본) 또는 'simple'(연도별 지표의 산술평균)")
    if quartile_method not in QM_ALL:
        문제.append("quartile_method — 'nts'(국조법 기본통칙 8-15…1, 기본) · 'excel_inc'(엑셀 QUARTILE.INC, 0.60.x까지 기본 — 'inclusive'도 같음) · 'exclusive'(QUARTILE.EXC) · 'us'(26 CFR §1.482-1(e)(2)(iii)(C), 보간 없음)")
    quartile_method = norm_qm(quartile_method)
    if op_source not in ("reported", "recalc"):
        문제.append("op_source — 'reported'(보고 영업이익) 또는 'recalc'(매출−매출원가−판관비)")
    if not isinstance(analysis_years, list) or not analysis_years or not all(isinstance(y, int) for y in analysis_years):
        문제.append("analysis_years — 비교대상 분석 연도 목록(예: [2022, 2023, 2024])")
    y_max = max(LAW_CHECKED_YEAR, kst.today().year)      # 상한은 오늘이 속한 해 — 아직 오지 않은 해는 공시 자료가 없음
    if not isinstance(tested_year, int) or isinstance(tested_year, bool) or tested_year < 2016:
        문제.append("tested_year — 검토 대상 사업연도(2016 이후의 정수)")
    elif tested_year > y_max:
        문제.append(f"tested_year={tested_year} — 자료 없음: {y_max}년 뒤 사업연도는 아직 공시 자료가 없어 선별할 수 없음(검토 대상 사업연도는 2016~{y_max})")
    if not isinstance(tested_party, dict) or not isinstance(tested_party.get("is_resident"), bool) or not isinstance(tested_party.get("years"), dict):
        문제.append("tested_party — {name, is_resident(국내 법인이면 true, 국외특수관계인이면 false — 회사 이름으로 추측하지 않음), years: {연도: {revenue, cogs, opex, operating_profit, ...}}}")
    t_fn = None
    if isinstance(tested_party, dict) and tested_party.get("function") not in (None, ""):
        t_fn = norm_function(tested_party["function"])
        if t_fn is None:
            문제.append(f"tested_party.function={tested_party['function']!r} — {'·'.join(FUNCTIONS)} 중 하나(판매·도매·소매는 유통, 용역은 서비스로 읽음)")
    if internal_comparable is not None and (not isinstance(internal_comparable, dict) or not isinstance(internal_comparable.get("checked"), bool)
                                            or not str(internal_comparable.get("result") or "").strip()):
        문제.append("internal_comparable — {checked: true|false, result: '확인한 내용(예: 분석대상이 특수관계 없는 자에게 같은 제품을 판 거래 없음)'}")
    sc = dict(DEFAULT_SCREENS)
    for k, v in (screens or {}).items():
        if k not in DEFAULT_SCREENS:
            문제.append(f"screens.{k} — 알 수 없는 기준(가능: {', '.join(DEFAULT_SCREENS)})")
        else:
            sc[k] = v
    if sc["independence_pct"] is not None and (not is_number(sc["independence_pct"]) or sc["independence_pct"] > 50):
        문제.append(f"screens.independence_pct={sc['independence_pct']} — 50 이하(50% 이상 소유는 법정 특수관계, 법 제2조①3호·영 제2조②: 이보다 느슨하게 둘 수 없음)")
    for k in ("size_min", "size_max", "rnd_max", "adv_max", "wc_band", "segment_min",
              "outlier_k", "sample_min", "spread_ratio", "op_tolerance"):
        if isinstance(sc[k], bool):
            문제.append(f"screens.{k}={sc[k]!r} — 숫자가 아님")
    if sc["loss_years"] is not None and (not isinstance(sc["loss_years"], int) or isinstance(sc["loss_years"], bool) or sc["loss_years"] < 1):
        문제.append(f"screens.loss_years={sc['loss_years']!r} — 1 이상의 정수(손실 연도 수), 끄려면 비워 두세요(null)")
    if sc.get("practice_action") not in ("flag", "exclude"):
        문제.append(f"screens.practice_action={sc.get('practice_action')!r} — 'flag'(확인 신호, 기본) 또는 'exclude'(탈락)")
    for k in ("related_max", "related_purchase_max", "related_total_max"):
        if sc[k] is not None and (isinstance(sc[k], bool) or not isinstance(sc[k], (int, float)) or not 0 < sc[k] <= (2 if k == "related_total_max" else 1)):
            문제.append(f"screens.{k}={sc[k]!r} — " + ("0보다 크고 2 이하인 소수(25%는 0.25 — 수익과 비용을 더해 1을 넘을 수 있음, 기본 0.25)" if k == "related_total_max"
                                                    else "0보다 크고 1 이하인 소수(50%는 0.5, 기본 끔)") + ", 끄려면 null")
    if sc.get("loss_action") not in ("review", "exclude"):
        문제.append(f"screens.loss_action={sc.get('loss_action')!r} — 'review'(사람 확인, 기본) 또는 'exclude'(탈락)")
    wca_need_rate = isinstance(wca, dict) and wca.get("rate") is None      # 이자율을 넣지 않았으면 조정하지 않고 '이자율 입력 필요'(2026-12-26)
    if wca_need_rate:
        wca = None
    if wca is not None and (not isinstance(wca, dict) or isinstance(wca.get("rate"), bool) or not isinstance(wca.get("rate"), (int, float))
                            or not math.isfinite(wca["rate"]) or not 0 <= wca["rate"] < 1 or not str(wca.get("rate_basis", "")).strip()):
        문제.append("wca — {rate: 이자율(0 이상 1 미만 소수), rate_basis: 금리 근거(예: 'USD 1년 SOFR + 스프레드')} — 근거 없는 금리로는 조정하지 않음")
    decisions = {}
    for i, d in enumerate(manual_decisions or []):
        if not isinstance(d, dict) or str(d.get("decision", "")).lower() not in ("accept", "reject") or not d.get("company_id"):
            문제.append(f"manual_decisions[{i}] — {{company_id, decision: accept|reject, reason, evidence, reviewer}}"); continue
        if not str(d.get("reason", "")).strip():
            문제.append(f"manual_decisions[{i}]({d['company_id']}) — reason 없음: 사람의 판단은 사유가 있어야 반영(시행규칙 제7조①7호)"); continue
        decisions[str(d["company_id"]).strip()] = d
    if 문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
    try:
        raw = load_rows(file_path, rows, column_map)
    except (OSError, ValueError, StopIteration) as e:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"후보 목록을 읽지 못함: {e}"]}
    p2, companies, pct_small = _parse(raw)
    for cid, c in companies.items():
        md = c["meta"].get("manual_decision")
        if md and cid not in decisions and md.lower() not in ("accept", "reject"):
            p2.append(f"{cid} — manual_decision={md!r}: accept 또는 reject")
        if c["meta"].get("manual_decision") and not c["meta"].get("manual_reason") and cid not in decisions:
            p2.append(f"{cid} — manual_decision은 있는데 manual_reason 없음(사유 없는 사람 판단은 반영하지 않음)")
    tested_years = tested_years or analysis_years
    tested = {"years": {}, "_function": t_fn}
    for cid, c in companies.items():
        k = c["meta"].get("owner_kind")
        if k and k not in OWNER_KINDS:
            p2.append(f"{cid} — owner_kind={k!r}: {'·'.join(OWNER_KINDS)} 중 하나")
        q = c["meta"].get("qualitative_review")
        if q and any(x not in REVIEW_OK + REVIEW_ASK + REVIEW_OUT + (SPLIT,) for x in review_values(q)):
            p2.append(f"{cid} — qualitative_review={q!r}: {'·'.join(REVIEW_OK + REVIEW_ASK + REVIEW_OUT + (SPLIT,))} 중 하나(여러 번 판정했으면 '|'로 이어서)")
        f = c["meta"].get("function_major")
        if f and norm_function(f) is None and f != "혼합":
            p2.append(f"{cid} — function_major={f!r}: {'·'.join(FUNCTIONS)}·혼합 중 하나")
    if not p2:
        for y in tested_years:
            src = tested_party["years"].get(y, tested_party["years"].get(str(y)))
            if not isinstance(src, dict):
                p2.append(f"tested_party.years — {y}년 자료 없음"); continue
            try:
                tested["years"][y] = {k: _fr(src.get(k)) for k in NUM_COLS}
            except (ValueError, ArithmeticError):
                p2.append(f"tested_party.years[{y}] — 숫자 아님")
    if p2:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": p2}
    for c in list(companies.values()) + [tested]:
        for y in c["years"].values():
            y["_op_source"] = op_source
    tested["_wc"] = _wc_ratio(tested["years"], tested_years) if all(
        tested["years"][y].get(k) is not None for y in tested_years for k in ("inventory", "receivables", "payables")) else None
    currencies = {c["meta"].get("currency", "") for c in companies.values()}
    sc["_mixed_currency"] = len(currencies) > 1
    sc["fx"] = fx

    경고 = []
    if pct_small:                                           # 값은 그대로 쓰되(0.6%일 수도 있음) 단위를 다시 보게 알림
        경고.append("max_shareholder_pct가 0과 1 사이(1 포함) — 백분율(60)로 넣는 칸인데 소수(0.6)로 넣었는지 확인. 지금은 적힌 값 그대로(1% 이하 지분) 읽어 독립성 검사가 그냥 지나감: " + ", ".join(pct_small[:10]) + (f" 외 {len(pct_small) - 10}건" if len(pct_small) > 10 else ""))
    # S0b 영업이익 대사(표시)
    대사 = []
    for cid, c in companies.items():
        for y, d in c["years"].items():
            if None not in (d.get("revenue"), d.get("cogs"), d.get("opex"), d.get("operating_profit")) and d["revenue"]:
                gap = abs(d["operating_profit"] - (d["revenue"] - d["cogs"] - d["opex"])) / d["revenue"]
                if gap > Fraction(str(sc["op_tolerance"])):
                    대사.append({"company_id": cid, "연도": y, "차이_매출대비%": _pct(gap, 2)})
    if 대사:
        경고.append(f"보고 영업이익과 (매출−매출원가−판관비)가 매출의 {sc['op_tolerance'] * 100:g}% 넘게 다른 행 {len(대사)}개 — 기타영업손익이 섞였는지 확인, "
                  "op_source='recalc'면 재계산 값으로 지표 계산(영 제8조①1호, 시행규칙 제6조③ 같은 기준 측정)")

    rows_res, final, vals, stats, tv = _run(companies, tested, analysis_years, tested_years, pli, averaging, sc, decisions, quartile_method, wca)
    if len(analysis_years) > 1 and not (isinstance(multi_year_reason, dict) and multi_year_reason.get("code") in (1, 2, 3) and str(multi_year_reason.get("text", "")).strip()):
        경고.append("다년도 자료를 쓰는데 multi_year_reason 없음 — 다년도 자료는 요건이 있을 때 쓸 수 있음(시행규칙 제9조 1호 경기 변동·2호 사업전략·3호 그 밖의 합리적 사유, "
                  "구법 구 시행령 제6조⑨). 개별기업보고서 Ⅱ-11을 채울 수 없음")
    if len(tested_years) != len(analysis_years) or set(tested_years) != set(analysis_years):
        경고.append(f"분석대상 기간 {tested_years}과 비교대상 기간 {analysis_years}이 다름 — 기간을 맞추거나 다르게 쓴 이유를 보고서에 적어야 함")
    stds = {c["meta"].get("accounting_standard") for c in companies.values() if c["meta"].get("accounting_standard")}
    if len(stds) > 1:
        경고.append(f"회계기준이 섞임({', '.join(sorted(stds))}) — 판매장려금·매출할인·외환손익 분류를 같은 기준으로(시행규칙 제6조③1호), 회계기준 차이 조정(제7조①8호)")
    if sc["_mixed_currency"] and not fx and (sc["size_min"] is not None or sc["size_max"] is not None):
        경고.append("통화가 섞였는데 환율(fx) 없음 — 규모 기준(S4)을 건너뜀. 지표는 비율이라 그대로 계산")
    if not search_log:
        경고.append("search_log 없음 — 데이터베이스 이름·추출일·검색 단계별 조건과 남은 수를 넣지 않으면 앞단 탐색 과정을 재현할 수 없음(개별기업보고서 Ⅱ-12)")

    no_indep = [cid for cid in companies if NO_INDEP in rows_res[cid]["S1a"][1]]
    if no_indep:
        review = sum(1 for cid in no_indep if rows_res[cid]["S1a"][0] == "검토 필요")
        경고.append(f"지분 자료 없는 후보 {len(no_indep)}곳 — 최대주주 지분율·독립성 지표가 없음"
                  + (f"(그중 지배·계열 관계 서술이 있는 {review}곳은 '검토 필요')" if review else "") + ". 지분은 확인 신호이고 독립성은 특수관계 거래 합산(S9c)으로 판정")
    # 탐색 업종 코드가 분석대상 기능과 맞는지 — 등록 업종(한국표준산업분류: 제조업 10~34, 도매 및 소매업 45~47)의 대분류가 다른 후보 수를 알림. 코드만으로 빼지는 않음(S0이 매출 구성으로 가름).
    if t_fn in _KSIC_RANGE:
        other = "제조" if t_fn == "유통" else "유통"
        off = [cid for cid, c in companies.items() if str(c["meta"].get("country") or "KR").strip().upper() in ("KR", "KOR") and _ksic_function(c["meta"].get("industry_code")) == other]
        if off:
            lo, hi = _KSIC_RANGE[t_fn]
            경고.append(f"등록 업종이 {other}업인 후보 {len(off)}곳(전체 {len(companies)}곳) — 분석대상은 {t_fn}. 후보 탐색 업종 코드를 분석대상 기능에 맞추세요(한국표준산업분류 {lo}~{hi}). "
                      "등록 코드만으로 빼지는 않고 매출 구성(S0)으로 가름")
    # 못 한 검사 — 결과 맨 위. 자료·입력이 없어 못 한 검사를 조용히 건너뛰지 않는다.
    못함 = []
    n_left = f"남긴 {len(final)}곳 가운데"                    # 이미 뺀 회사의 못 한 검사는 세지 않음
    def _cnt(k, state="미확인"):
        return sum(1 for c in final if rows_res[c].get(k, ("", ""))[0] == state)
    if t_fn is None:
        못함.append("제조·유통 가르기 못 함 — 분석대상 기능(tested_party.function: 제조·유통·서비스)이 없음. 후보 전부가 미확인으로 남음(시행령 제14조②: 사업활동의 기능)")
    elif _cnt("S0"):
        못함.append(f"제조·유통 가르기 못 한 후보 {_cnt('S0')}곳({n_left}) — 매출 구성 자료(function_major 또는 share_product·share_merchandise·share_service)가 없거나 한쪽으로 가르지 못함(50% 미만·50%씩·일부 칸만)")
    if _cnt("S0b"):
        못함.append(f"기능·품목 정성 검토 결과가 없는 후보 {_cnt('S0b')}곳({n_left}) — 이 도구는 품목·거래단계를 스스로 비교하지 않음. "
                  "조문 MCP tp_comparability_review 권고를 qualitative_review 열로 넘기거나 사람이 manual_decisions로 확인")
    n_qual = sum(1 for r in rows_res.values() if r.get("S0b", ("", ""))[0] == "탈락")
    if n_qual:
        경고.append(f"앞 단계 정성 검토(품목·거래단계 판정)로 뺀 후보 {n_qual}곳 — 이 판정은 숫자 검사와 달리 사업 설명 글을 읽고 내린 것이라 판정을 새로 받으면 달라질 수 있음. "
                  "제외_회사의 사유(근거 문장)를 확인하고, 잘못 뺀 회사는 manual_decisions의 accept(사유)로 되살림")
    if _cnt("S9c"):
        miss = {}
        for c in final:
            if rows_res[c].get("S9c", ("", ""))[0] == "미확인":
                for x in companies[c]["meta"].get("_rel_missing") or ():
                    miss[x] = miss.get(x, 0) + 1
        못함.append(f"특수관계 거래 합산을 못 본 후보 {_cnt('S9c')}곳({n_left}) — 모르는 갈래({', '.join(f'{k} {v}곳' for k, v in miss.items())})가 있어 독립성을 확인하지 못함")
    for k, label in (("S9", "특수관계 매출"), ("S9b", "특수관계 매입")):
        if _cnt(k):
            못함.append(f"{label} 비중을 못 본 후보 {_cnt(k)}곳({n_left}) — 자료가 없어 사용자 기준을 확인하지 못함")
    for k, label in (("S6", "연구개발 강도를"), ("S7", "광고 강도를"), ("S10", "해당 부문 비중을")):
        if _cnt(k):
            못함.append(f"{label} 못 본 후보 {_cnt(k)}곳({n_left}) — 자료 없음")
    if internal_comparable is None:
        못함.append("내부 비교대상 확인 여부 입력 없음(internal_comparable) — 분석대상이 특수관계 없는 자와 한 같은 종류의 거래가 있는지 먼저 확인(시행규칙 제7조①4호, OECD 지침 3.24). 있으면 외부 회사보다 그 거래가 먼저")
    elif not internal_comparable["checked"]:
        못함.append(f"내부 비교대상을 확인하지 않음 — {internal_comparable['result']}(시행규칙 제7조①4호)")
    if len(analysis_years) > 1 and not (isinstance(multi_year_reason, dict) and multi_year_reason.get("code") in (1, 2, 3) and str(multi_year_reason.get("text", "")).strip()):
        못함.append("다년도 자료를 쓰는 사유 없음(multi_year_reason) — 시행규칙 제9조 각 호(경기 변동·사업전략·그 밖의 합리적 사유) 가운데 무엇인지 적어야 다년 범위를 주 결과로 씀")
    confirmed = [c for c in final if not any(s_ in UNCONFIRMED for s_, _ in rows_res[c].values())]
    split = [c for c, r in rows_res.items() if c in vals and c not in final and any(s_ == SPLIT for s_, _ in r.values()) and not any(s_ == "탈락" for s_, _ in r.values())]
    n_excl = sum(1 for r in rows_res.values() if any(s_ == "탈락" for s_, _ in r.values()))
    칸 = {"확인됨": len(confirmed), "미확인": len(final) - len(confirmed), **({SPLIT: len(split)} if split else {}), "제외": n_excl}
    갈림 = [{"company_id": c, "이름": companies[c]["meta"].get("company_name"), "지표%": _pct(vals[c]),
            "갈린_판정": review_values(companies[c]["meta"].get("qualitative_review")),
            "물을_것": [f"{k} {SCREEN_NAMES[k]}: {why}" for k, (st, why) in rows_res[c].items() if st in ASKS],
            "확인하면": "근거 문장을 원문에서 확인한 뒤 manual_decisions에 {company_id, decision:'accept'|'reject', reason} — accept면 확인됨으로, reject면 제외로"}
           for c in sorted(split, key=lambda c: vals[c])]
    if split:
        경고.append(f"판정 갈림 {len(split)}곳 — 앞 단계 정성 검토를 여러 번 받았는데 제외와 제외 아님이 갈린 회사. 범위(확인됨만·미확인 포함)에 넣지 않았고 빼지도 않음. "
                  "판정_갈림_회사의 물을 것을 확인해 manual_decisions로 정함. 범위_두_줄의 '판정 갈림까지 포함'은 참고")
    if len(final) < 2:
        return {**({"안내": NO_PRACTICE} if not any(sc.get(k) not in (None, [], "") for k in PRACTICE_KEYS) else {}),
                "error": "비교대상이 둘 미만 — 정상가격 범위를 산정할 수 없음(시행령 제15조⑤: 둘 이상의 거래)",
                "못_한_검사": 못함, "세_칸": 칸, **({"판정_갈림_회사": 갈림} if 갈림 else {}),
                "넓히는_길": WIDEN, "제외_회사": _excluded(companies, rows_res),
                "탈락_매트릭스": _matrix(companies, rows_res), "깔때기": _funnel(companies, rows_res), "경고": 경고, "영업이익_대사": 대사}
    if tested_year > LAW_CHECKED_YEAR:
        경고.append(f"{tested_year} 사업연도 — 근거 조문은 {LAW_CHECKED_YEAR}년 시행본까지 대조한 것. 그 뒤 국조법령 개정 여부를 조문 MCP에서 확인")
    if len(final) <= 3:
        경고.append(f"최종 비교대상 {len(final)}개 — 사분위 범위의 의미가 약할 수 있음(OECD 3.57)")
    spread = stats["q3"] - stats["q1"]
    if (sc.get("sample_min") and len(final) < sc["sample_min"]) or (sc.get("spread_ratio") and stats["med"] != 0 and spread > Fraction(str(sc["spread_ratio"])) * abs(stats["med"])):
        경고.append(f"[우리 규칙] 표본 {len(final)}개, 사분위 폭 {_pct(spread)}%p(중위값 {_pct(stats['med'])}%) — 표본이 {sc.get('sample_min')}개 미만이거나 폭이 중위값의 {sc.get('spread_ratio')}배보다 크면 "
                  "편차 원인을 분석하고 영업 특성이 비슷한 비교대상 추가를 검토(판례는 조문 MCP transfer_pricing_cases)")
    t_loss = [y for y in tested_years if (tested["years"].get(y) or {}).get("operating_profit") is not None and tested["years"][y]["operating_profit"] < 0]
    if sc.get("loss_years") is not None and sc.get("loss_action") == "exclude" and t_loss:
        경고.insert(0, f"분석대상이 {t_loss}년 영업손실인데 손실 후보를 일괄 제외(loss_action=exclude) — 분석대상 손실 원인을 분석하고 손실 후보 중 비교 가능한 기업이 있는지 "
                      "사람이 확인(판례는 조문 MCP transfer_pricing_cases)")
    inside = stats["q1"] <= tv <= stats["q3"]
    시나리오 = []
    if sensitivity:
        def scen(name, **kw):
            sc2 = dict(sc); sc2.update(kw.pop("sc", {}))
            r2, f2, v2, s2, t2 = _run(companies, tested, kw.get("years", analysis_years), kw.get("tyears", tested_years), pli, averaging, sc2, decisions,
                                      kw.get("qm", quartile_method), kw.get("wca", wca), kw.get("excl", False))
            if s2 is None:
                시나리오.append({"시나리오": name, "최종_수": len(f2), "범위": "비교대상 둘 미만"}); return
            시나리오.append({"시나리오": name, "최종_수": s2["n"], "제1사분위%": _pct(s2["q1"]), "중위값%": _pct(s2["med"]), "제3사분위%": _pct(s2["q3"]),
                         "분석대상%": _pct(t2), "범위_안": s2["q1"] <= t2 <= s2["q3"]})
        scen("A 기본")
        if sc["independence_pct"] is not None and sc["independence_pct"] < 50:
            scen("B 독립성 관행 기준 끔(법정 50%만)", sc={"independence_pct": None, "independence_bvd_reject": None})
        if sc["loss_years"] is not None:
            if sc.get("loss_action") == "exclude":
                scen("C 손실기업 포함", sc={"loss_years": None})
            else:
                scen("C 지속 손실기업 제외", sc={"loss_action": "exclude"})
        if len(analysis_years) > 1:
            last = max(analysis_years)
            if last in tested["years"]:
                scen(f"D {last} 단년(기준도 그 해 자료로 다시 적용)", years=[last], tyears=[last])
        for alt in [m for m in ("nts", "excel_inc", "us") if m != quartile_method]:
            scen(f"F 사분위 계산법 {alt}", qm=alt)
        if stats["outliers"]:
            scen("G 이상치 제외", excl=True)
        if sc["related_total_max"] is not None or sc["related_max"] is not None or sc["related_purchase_max"] is not None:
            scen("H 특수관계 거래 비중 기준 끔(합산 문턱과 사용자 기준을 쓰지 않을 때)", sc={"related_total_max": None, "related_max": None, "related_purchase_max": None})
        if len({s.get("범위_안") for s in 시나리오 if "범위_안" in s}) > 1:
            경고.insert(0, "선정 기준에 민감 — 시나리오에 따라 범위 안/밖 결론이 뒤집힘. 기준 선택 이유를 보고서에 밝히고 과세당국 재산정 가능성(법 제7조①)을 검토")

    final_rows = []
    for cid in sorted(final, key=lambda c: vals[c]):
        c = companies[cid]
        have = [y for y in analysis_years if y in c["years"] and c["years"][y].get("revenue") is not None and c["years"][y].get("operating_profit") is not None]
        wcr = _wc_ratio(c["years"], have)
        final_rows.append({"company_id": cid, "이름": c["meta"].get("company_name"), "국가": c["meta"].get("country"), "업종": c["meta"].get("industry_code"),
                           "연도별": {y: {"매출": float(c["years"][y]["revenue"]), "영업이익": float(c["years"][y]["operating_profit"]),
                                        "지표%": _pct(_avg(c["years"], [y], pli, "weighted")),
                                        "출처_접수번호": c["years"][y]["_src"].get("rcept_no") or c["years"][y]["_src"].get("source") or "입력 없음",
                                        "재무제표_구분": {"OFS": "별도", "CFS": "연결"}.get(c["years"][y]["_src"].get("fs_div"), c["years"][y]["_src"].get("fs_div") or "입력 없음"),
                                        "회계기준": c["years"][y]["_src"].get("accounting_standard") or c["meta"].get("accounting_standard") or "입력 없음",
                                        "수집_기준_시점": c["years"][y]["_src"].get("collected_at") or (search_log or {}).get("collected_at") or "입력 없음"} for y in have},
                           "자료_연도": have,
                           ("가중평균%" if averaging == "weighted" else "평균%"): _pct(vals[cid]),
                           "운전자본/매출%": _pct(wcr) if wcr is not None else None, **_related_shares(c["years"], analysis_years)})
    def _line(ids):
        if len(ids) < 2:
            return {"n": len(ids), "범위": "비교대상 둘 미만 — 산정하지 않음(시행령 제15조⑤)"}
        xs_ = sorted(vals[c] for c in ids)
        a, b = _quantile(xs_, Fraction(1, 4), quartile_method), _quantile(xs_, Fraction(3, 4), quartile_method)
        return {"n": len(ids), "제1사분위%": _pct(a), "중위값%": _pct(median_of(xs_, quartile_method)), "제3사분위%": _pct(b), "분석대상%": _pct(tv), "범위_안": a <= tv <= b}
    unconf = [c for c in final if c not in confirmed]
    두줄 = {"확인됨만": _line(confirmed), "미확인 포함": _line(final), **({"판정 갈림까지 포함": _line(final + split)} if split else {}),
          "읽는 법": "확인됨만 = 켜진 검사를 모두 해 보고 통과한 회사. 미확인 포함 = 거기에 자료가 없어 못 본 검사·사람이 확인할 신호가 남은 회사를 더한 것(제외는 뺌). "
                  "두 줄이 크게 다르면 미확인 회사의 물을 것을 먼저 확인"
                  + (". 판정 갈림까지 포함 = 앞 단계 판정이 갈려 따로 둔 회사까지 더한 참고 값" if split else "")}
    민감 = _leave_one_out(final, vals, tv, quartile_method, companies)
    blk = {c: _blockers(companies[c]["meta"], rows_res[c]) for c in unconf}
    dist = {}
    for c in unconf:
        for x in {b["사유"] for b in blk[c]}:
            dist[x] = dist.get(x, 0) + 1
    one = sum(len(b) == 1 for b in blk.values())
    ask = {c: _ask_list(blk[c], analysis_years) for c in unconf}
    mk_ask = {c: _ask_list([{**x, "상태": STATE_NONE} for x in _marks(companies[c]["meta"])], analysis_years) for c in final}   # 표시만 한 것도 회사에 물을 것(막지 않음)
    for c in final:
        for x in mk_ask[c]:
            x["막음"] = "아니오 — 표시만(확인됨에 넣음). " + MARK_REJECT
        if c in ask:
            ask[c] = ask[c] + [x for x in mk_ask[c] if x["사유"] not in {a["사유"] for a in ask[c]}]
    by_hand = [c for c in confirmed if any(st.startswith("통과(수동") for st, _w in rows_res[c].values())]     # 사람 판단(accept)으로 상태가 바뀐 곳만 — 자료만으로 통과한 회사에 단 accept는 세지 않음
    요약 = (f"받은 자료만으로 확인된 곳 {len(confirmed) - len(by_hand)}곳" + (f"(따로, 사람 판단으로 확인됨에 넣은 곳 {len(by_hand)}곳)" if by_hand else "") + (f" — 미확인 {len(unconf)}곳을 막는 사유(한 회사에 여럿이면 겹쳐 셈): "
                                                + ", ".join(f"{k} {v}" for k, v in sorted(dist.items(), key=lambda kv: (-kv[1], kv[0])))
                                                + f". 한 가지만 풀면 확인됨이 되는 곳 {one}곳 — 미확인_회사는 막는 사유가 적은 순" if unconf else ""))
    결과 = {"확인_요약": 요약, "못_한_검사": 못함, "세_칸": 칸, "범위_두_줄": 두줄, "표본_민감도": 민감,
          **({"넓히는_길": WIDEN} if len(confirmed) < 2 or 민감.get("결론_뒤집힘") else {}), **({"판정_갈림_회사": 갈림} if 갈림 else {}),
          **({"안내": NO_PRACTICE} if not any(sc.get(k) not in (None, [], "") for k in PRACTICE_KEYS) else {}), "후보_수": len(companies), "최종_수": len(final), "확인됨_수": len(confirmed), "지표": {"종류": pli, "뜻": PLI[pli], "평균방식": averaging, "연도": analysis_years},
          "범위": {"제1사분위%": _pct(stats["q1"]), "중위값%": _pct(stats["med"]), "제3사분위%": _pct(stats["q3"]), "최솟값%": _pct(stats["min"]),
                 "최댓값%": _pct(stats["max"]), "계산법": quartile_method, "계산법_설명": _QM_NAME[quartile_method], "n": stats["n"], "조정점": "중위값",
                 "근거": method_info(quartile_method, stats["n"])["근거"]}, "분석대상_값%": _pct(tv), "범위_안": inside,
          "이상치_표시": stats["outliers"],
          "연도별_범위": _yearly(companies, final, analysis_years, tested, pli, quartile_method),
          "사분위_민감도": {m: {"이름": x["이름"], "제1사분위%": _pct(x["제1사분위"]), "중위값%": _pct(x["중위값"]), "제3사분위%": _pct(x["제3사분위"]), "범위_안": x["범위_안"]}
                       for m, x in quartile_sensitivity([vals[c] for c in final], tv).items()},
          "사람_확인": [{"company_id": cid, "이름": companies[cid]["meta"].get("company_name"), "사유": why}
                    for cid in final for k, (st, why) in rows_res[cid].items() if st == "검토 필요"],
          "확인됨_회사": [{"company_id": cid, "이름": companies[cid]["meta"].get("company_name"), "지표%": _pct(vals[cid]),
                       "확인 신호": [f"{k} {SCREEN_NAMES[k]}: {why}" for k, (st, why) in rows_res[cid].items() if st == "표시"],
                       **({"회사에_확인할_것": mk_ask[cid]} if mk_ask.get(cid) else {})} for cid in sorted(confirmed, key=lambda c: vals[c])],
          "미확인_회사": [{"company_id": cid, "이름": companies[cid]["meta"].get("company_name"), "지표%": _pct(vals[cid]),
                       "막는_사유_수": len(blk[cid]), "막는_사유": blk[cid], **({"요청_자료": ask[cid]} if ask[cid] else {}),
                       "물을_것": [f"{k} {SCREEN_NAMES[k]}: {why}" for k, (st, why) in rows_res[cid].items() if st in UNCONFIRMED],
                       "확인하면": "막는 사유를 모두 확인한 뒤 manual_decisions에 {company_id, decision:'accept', reason}로 넣으면 확인됨으로, 'reject'면 제외로"}
                      for cid in sorted(unconf, key=lambda c: (len(blk[c]), vals[c]))],
          **({"회사별_확인_질문지": {"읽는 법": "미확인 회사마다 막는 사유 가운데 '공개 자료에 없음'인 것만 모은 요청 자료 목록 — 그 회사(또는 자료를 가진 쪽)에 그대로 보낼 수 있게 무엇을·어느 기간·왜 필요한지 한 줄씩. "
                                                "공시에 있으나 못 읽은 것·사람 판단이 필요한 것은 여기 싣지 않음(미확인_회사의 막는_사유 참고). 받은 답은 후보 행의 해당 열이나 manual_decisions로 넣음. "
                                                "'막음: 아니오'인 줄은 확인됨을 막지 않고 표시만 한 것(공시로 확인하지 못한 거래단계 — 확인됨 회사도 실림). " + MARK_REJECT,
                                         "회사": [{"company_id": cid, "이름": companies[cid]["meta"].get("company_name"), "칸": "미확인" if cid in unconf else "확인됨",
                                                 "요청_자료": ask[cid] if cid in unconf else mk_ask[cid]}
                                                for cid in sorted(unconf, key=lambda c: (len(blk[c]), vals[c])) + sorted((c for c in confirmed if mk_ask.get(c)), key=lambda c: vals[c])
                                                if (ask[cid] if cid in unconf else mk_ask[cid])]}} if any(ask.values()) or any(mk_ask.get(c) for c in confirmed) else {}),
          "제외_회사": _excluded(companies, rows_res),
          "같은_잣대_점검": _same_yardstick(companies, rows_res, final, decisions, analysis_years),
          "내부_비교대상": internal_comparable or "입력 없음 — 못_한_검사 참고",
          "단계별_근거": {"표": EVIDENCE, "읽는 법": "법제처 시행본·OECD 이전가격지침(2022) 원문과 대조한 근거만 실음. 단계별 판례·심판례·통칙은 " + CASES_AT + "에서 확인"}}
    결과["범위"]["대상"] = "미확인 포함(제외를 뺀 전부) — 확인된 회사만의 범위는 범위_두_줄의 '확인됨만'"
    why_not = ([f"확인된 회사가 {len(confirmed)}곳(둘 미만)"] if len(confirmed) < 2 else []) + (["한 곳이 빠지면 범위 안/밖 결론이 뒤집힘"] if 민감.get("결론_뒤집힘") else [])
    결과["범위_판정"] = ("잠정 — 범위와 범위 안/밖을 단정하지 않음: " + ", ".join(why_not) + ". 미확인_회사의 물을 것을 확인하고 넓히는_길을 검토한 뒤 다시 돌림") if why_not else "산정 — 확인된 회사 둘 이상이고 한 곳이 빠져도 결론이 같음"
    if len(confirmed) >= 2 and 두줄["확인됨만"]["범위_안"] != inside:      # 주 범위(미확인 포함)와 다음 단계 입력(확인됨만)의 결론이 다르면 알림
        경고.insert(0, f"범위 안/밖 결론이 대상에 따라 다름 — 미확인 포함({len(final)}곳)은 {'범위 안' if inside else '범위 밖'}, 확인됨만({len(confirmed)}곳)은 "
                      f"{'범위 안' if 두줄['확인됨만']['범위_안'] else '범위 밖'}. arm_length_range_입력은 확인됨만을 씀 — 미확인_회사의 물을 것을 확인해 한쪽으로 정한 뒤 결론을 냄")
    multi_ok = len(analysis_years) > 1 and isinstance(multi_year_reason, dict) and multi_year_reason.get("code") in (1, 2, 3) and str(multi_year_reason.get("text", "")).strip()
    if len(analysis_years) == 1:
        결과["주_결과"] = "범위(단년)"
    elif multi_ok:
        결과["주_결과"] = "범위(다년 — multi_year_reason 입력, 서식 Ⅱ-11) · 단년_범위 함께"
    else:
        결과["주_결과"] = "단년_범위(서식 Ⅱ-11: 다년도는 수행한 경우에만 사유 기재 — 사유가 없어 단년을 주 결과로)"
    결과["단년_범위"] = 결과["연도별_범위"].get(tested_year, f"{tested_year}년이 분석 연도에 없음")
    v0 = None
    if wca:
        r0, f0, v0, s0, t0 = _run(companies, tested, analysis_years, tested_years, pli, averaging, sc, decisions, quartile_method, None)
        결과["조정_전_범위"] = ({"제1사분위%": _pct(s0["q1"]), "중위값%": _pct(s0["med"]), "제3사분위%": _pct(s0["q3"]), "n": s0["n"], "분석대상_값%": _pct(t0),
                            "범위_안": s0["q1"] <= t0 <= s0["q3"]} if s0 else "비교대상 둘 미만")
        결과["조정_후_범위"] = "범위(운전자본 조정 후)"
        doc = _wca_doc(companies, final, vals, tested, analysis_years, sc, pli, averaging, wca)
        결과["운전자본_조정_문서"] = {"읽는 법": "회사마다 조정 이유·계산식·쓴 이자율과 출처·조정 전/후 지표·조정 크기와 조정 전 지표 대비 비율. "
                                           "부호가 바뀐 회사는 S8 검토 필요(사람 확인), 자료 없는 회사는 조정하지 않은 지표로 남기고 미확인. " + WCA_BASIS,
                                 "회사": doc,
                                 "부호_바뀐_회사": [d["이름"] for d in doc if d.get("상태") == WCA_FLIP], "자료_없는_회사": [d["이름"] for d in doc if str(d.get("상태", "")).startswith(WCA_NO_DATA)]}
    elif wca_need_rate:
        결과["운전자본_조정_문서"] = WCA_NEED_RATE
    alr_ids = confirmed if len(confirmed) >= 2 else final
    alr = {"대상_안내": "확인됨만" if len(confirmed) >= 2 else f"미확인 포함(잠정) — 확인된 회사가 {len(confirmed)}곳뿐이라 미확인 회사를 더한 값. 미확인_회사의 물을 것을 확인한 뒤 다시 계산",
           "comparables": [{"이름": companies[c]["meta"].get("company_name", c), "값": float(vals[c])} for c in sorted(alr_ids, key=lambda c: vals[c])],
           "tested_value": float(tv), "quartile_method": quartile_method, "tested_is_resident": tested_party["is_resident"],
           "base_amount_안내": "다년 평균 지표를 썼으면 어느 해 매출(지표 분모)을 곱할지 정해서 base_amount로 넣음 — 연도별 배분은 따로"}
    from .calc_tp import YEAR_MAX as _ALR_YEAR_MAX
    if 2021 <= tested_year <= _ALR_YEAR_MAX:
        alr["year"] = tested_year
    elif tested_year > _ALR_YEAR_MAX:                    # 다음 도구가 아직 받지 않는 해 — 넘기면 오류가 나므로 뺌
        alr["year_안내"] = f"arm_length_range는 {_ALR_YEAR_MAX}년까지의 조문 번호만 대조함 — year를 넣지 않았고, {tested_year} 사업연도의 조문 개정은 따로 확인"
    부록 = {"탐색_조건": {"search_log": search_log, "적용_기준": _criteria(sc, analysis_years, pli, averaging, quartile_method, screens)},
          "단계별_탈락": _funnel(companies, rows_res), "최종_비교대상_재무_요약": final_rows,
          "차이_조정": ({"운전자본_조정": "단순형: 조정 지표 = 지표 − 이자율 × (비교대상 운전자본/매출 − 분석대상 운전자본/매출)", "이자율": wca["rate"],
                     "이자율_근거": wca["rate_basis"], "분석대상_운전자본/매출%": _pct(tested["_wc"]), "한계": WCA_LIMIT,
                     "적용_쪽": "비교대상(비교대상 지표를 분석대상 운전자본 수준에 맞춰 조정 — 분석대상 값은 그대로)",
                     "조정_전후": [{"이름": companies[c]["meta"].get("company_name", c), "조정_전%": _pct(v0[c]) if v0 and c in v0 else None, "조정_후%": _pct(vals[c])}
                               for c in sorted(final, key=lambda c: vals[c])]} if wca else WCA_NEED_RATE if wca_need_rate else "하지 않음 — 차이가 지표에 영향을 주면 합리적으로 조정해야 함(영 제15조④)"),
          "다년도_사유": multi_year_reason,
          "사람_판단": [{"company_id": cid, "이름": companies[cid]["meta"].get("company_name") if cid in companies else None, "결정": d.get("decision"), "사유": d.get("reason"),
                     "근거": d.get("evidence"), "검토자": d.get("reviewer")} for cid, d in decisions.items()],
          "Ⅱ-8_지표_선정_이유": tested_party.get("pli_reason") or "입력 필요 — tested_party.pli_reason(지표 선정 이유·선정하지 않은 방법의 이유)",
          "Ⅱ-9_분석대상_선정_이유": tested_party.get("selection_reason") or "입력 필요 — tested_party.selection_reason(분석대상 선정 이유)",
          "개별기업보고서_연결": {"Ⅱ-11": "다년도 분석 사유(multi_year_reason)", "Ⅱ-12": "탐색 조건·단계별 탈락·최종 비교대상 재무 요약(행별 접수번호·연결/별도·회계기준·수집 기준 시점)·사람 판단", "Ⅱ-8": "Ⅱ-8_지표_선정_이유", "Ⅱ-9": "Ⅱ-9_분석대상_선정_이유",
                           "Ⅱ-13": "차이 조정(적용 쪽·조정 전후 값)", "Ⅱ-15": "범위·분석대상 값·판정"}}
    판단 = [{"항목": "선정", "결론": f"후보 {len(companies)}개 — 확인됨 {len(confirmed)}개, 미확인 {len(unconf)}개, " + (f"판정 갈림 {len(split)}개, " if split else "") + f"제외 {n_excl}개", "근거": "시행규칙 제7조①5호·7호(외부 비교대상 수집·선정)" if tested_year >= 2021 else "구 시행규칙 제2조의2"},
          {"항목": "범위", "결론": ("[잠정 — 단정하지 않음] " if why_not else "") + f"{PLI[pli]} 사분위 범위(미확인 포함 {len(final)}개) {_pct(stats['q1'])}% ~ {_pct(stats['q3'])}%, 분석대상 {_pct(tv)}% → " + ("범위 안" if inside else "범위 밖")
           + (f" · 확인됨만 {len(confirmed)}개 {두줄['확인됨만']['제1사분위%']}% ~ {두줄['확인됨만']['제3사분위%']}% → " + ("범위 안" if 두줄['확인됨만']['범위_안'] else "범위 밖") if len(confirmed) >= 2 else f" · 확인됨만은 {len(confirmed)}개라 산정하지 않음"),
           "근거": ("시행령 제15조⑤⑥, 시행규칙 별지 제1호서식 작성방법 10(정상사분위범위)" if tested_year >= 2022 else "시행령 제15조⑤⑥" if tested_year >= 2021 else "구 시행령 제6조④⑤")}]
    return {"결과": 결과, "탈락_매트릭스": _matrix(companies, rows_res, analysis_years), "최종_비교대상": final_rows, "민감도": 시나리오,
            "arm_length_range_입력": alr, "보고서_부록": 부록, "영업이익_대사": 대사, "경고": 경고, "판단": 판단, "근거": _basis(tested_year),
            "주의": ["데이터베이스 검색(모집단·업종·키워드)과 회사별 기능·거래단계 비교는 이 도구가 하지 않음 — 정성 판단은 manual_decisions에 사유와 함께",
                   "이 도구가 스스로 적용하는 기준은 기능 대분류(S0)·특수관계 거래 합산 25%(S9c, 해외 통례이고 법령 기준 아님 — 바꾸거나 끄거나 되살릴 수 있음)·비교대상 둘 이상뿐 — [관행] 기준은 screens로 넣은 값만 적용하고 걸려도 확인 신호(값·출처는 조문 MCP transfer_pricing_guide), 선택 이유를 보고서에 적어야 함",
                   REL_TWO_TOOLS,
                   "지분율은 확인 신호 — 시행령 제2조②의 50%는 거래 당사자 사이의 특수관계 기준이라 후보의 지분 구조만으로 빼지 않음. 법인 지배주주가 있으면 그 주주·계열과의 거래를 사람이 확인",
                   "최종 비교대상 수에 정해진 기준은 법령·지침에서 찾지 못함 — 수를 맞추려고 기준을 조이거나 풀지 않음(OECD 지침 3.33: 양보다 질)",
                   "운전자본 조정 식은 OECD 이전가격지침(2022) 3장 부속서 예시와 같음 — 조정 지표 = 비교대상 지표 + (분석대상 (매출채권+재고−매입채무)/매출 − 비교대상 같은 비율) × 이자율(부속서 문단 6·7, 2026-11-15 원문 대조). "
                   "부속서와 다른 점: 부속서는 지표의 분모에 맞춰 운전자본 수준을 재라고 함(문단 6 a) — 이 도구는 지표가 원가·영업비용 기준이어도 매출 대비로 잼. 부속서 예시는 연도별 기말 잔액, 이 도구는 분석 연도 합계 비율(기말이 연중 수준을 대표하지 않으면 평균 — 문단 8). "
                   "이자율은 분석대상 당사자와 같은 시장의 상업적 기업에 적용되는 이자율(대개 상업 대출 금리), 운전자본이 음수면 다른 이자율이 맞을 수 있음(문단 8). 조정은 신뢰성을 높일 때만(문단 1, 3.50·3.52)",
                   WCA_LIMIT,
                   "연도별_범위를 함께 보고 연도마다 같은 기준을 쓸 것 — 다년도 분석 요건·경정 범위는 조문 MCP에서 확인",
                   "과세당국은 다른 데이터베이스·다른 검색으로 다시 산정할 수 있음(법 제7조①, 제16조⑦)"]}


WCA_NO_DATA = "운전자본 자료 없음, 조정 못 함 — 조정하지 않은 지표로 범위에 남김(다른 회사는 조정 후 지표라 같은 잣대가 아님)"
WCA_TESTED_NO = "분석대상 운전자본 자료 없음"
WCA_FLIP = "조정이 결과를 뒤집음 — 비교가능성 재검토(OECD 3.51)"            # 조정 전·후 지표의 부호가 서로 반대일 때(0은 부호 변화로 보지 않음)
WCA_NEED_RATE = "이자율 입력 필요 — 운전자본 조정은 사용자가 이자율과 그 출처(wca의 rate·rate_basis)를 넣을 때만 함. 넣지 않아 조정하지 않음"
WCA_BASIS = ("OECD 이전가격지침(2022) 3.49·3.50(정확성·신뢰성을 높일 때만 조정, 늘 하는 조정이 아님)·3.51(큰 조정이 필요하면 비교가능성이 충분하지 않을 수 있음)·"
             "3.53(운전자본 조정을 논란 없는 일상 조정으로 보지 않음)·3.54(회사마다 이유·계산·결과 변화를 문서화). 조정 크기의 숫자 문턱은 지침에 없어 두지 않음 — 비율만 보임")


def _wca_doc(companies, final, vals, tested, years, sc, pli, averaging, wca):
    """OECD 3.54 — 운전자본 조정을 회사마다 문서화: 이유·계산식·이자율과 출처·조정 전/후 지표·조정 크기와 조정 전 지표 대비 비율."""
    out = []
    for cid in sorted(final, key=lambda c: vals[c]):
        yd = companies[cid]["years"]
        ys = years if sc.get("require_all_years") else [y for y in years if y in yd and yd[y].get("revenue") is not None and yd[y].get("operating_profit") is not None]
        pre, wc = _avg(yd, ys, pli, averaging), _wc_ratio(yd, ys)
        row = {"company_id": cid, "이름": companies[cid]["meta"].get("company_name"), "조정_전%": _pct(pre) if pre is not None else None,
               "이자율": float(wca["rate"]), "이자율_출처": wca["rate_basis"]}
        if wc is None or tested.get("_wc") is None or pre is None:
            out.append({**row, "상태": WCA_NO_DATA + (f" — {WCA_TESTED_NO}" if tested.get("_wc") is None else ""), "조정_후%": row["조정_전%"]})
            continue
        adj = vals[cid] - pre
        out.append({**row, "조정_이유": f"운전자본/매출 차이 — 비교대상 {_pct(wc, 1)}% vs 분석대상 {_pct(tested['_wc'], 1)}%(차이 {_pct(wc - tested['_wc'], 1)}%p): 재고·매출채권·매입채무 수준 차이가 이익률에 주는 영향을 맞춤",
                    "계산식": f"{_pct(pre)}% − {float(wca['rate']):g} × ({_pct(wc, 1)}% − {_pct(tested['_wc'], 1)}%) = {_pct(vals[cid])}%",
                    "조정_후%": _pct(vals[cid]), "조정_크기%p": _pct(adj),
                    "조정_전_대비%": (round(float(abs(adj) / abs(pre)) * 100, 1) if pre else None),
                    **({"상태": WCA_FLIP} if pre * vals[cid] < 0 else {})})
    return out


WCA_LIMIT = ("운전자본 조정은 재고·매출채권·매입채무 수준 차이만 조정함 — 품목·거래단계·마케팅 기능 차이는 해소하지 못하므로 별도 근거·조정이 필요"
             "(판례는 조문 MCP transfer_pricing_cases)")


_QM_NAME = {"excel_inc": "excel_inc(엑셀 QUARTILE.INC, 위치 (n−1)q 보간 — 0.60.x까지 기본)", "exclusive": "exclusive(QUARTILE.EXC)",
            "us": "us(26 CFR §1.482-1(e)(2)(iii)(C), 보간 없음)",
            "nts": "nts(국조법 기본통칙 8-15…1 — 위치 (n+2)/4·(3n+2)/4, 소수 위치면 인접 두 값 평균)"}


# 표본이 적을 때 — 몇 곳 이상이어야 한다는 숫자 기준은 법령·지침에서 찾지 못했다(OECD 지침 3.57은 '상당한 수'라고만 함). 숫자를 박지 않고
# 한 곳이 빠질 때 중위값·사분위·결론이 얼마나 바뀌는지를 낸다. 넓히는 길은 OECD 지침 3.38이 든 선택지 — 순서는 정해져 있지 않고 사안에 따라 고른다.
WIDEN = {"언제": "확인된 회사가 둘 미만이거나(시행령 제15조⑤: 둘 이상), 한 곳이 빠질 때 범위 안/밖 결론이 뒤집힐 때 — 범위를 단정하지 말고 아래에서 사안에 맞는 길을 골라 표본을 넓힘",
         "먼저": "미확인_회사·판정_갈림_회사의 물을 것을 확인해 확인됨으로 옮기는 것이 먼저(후보를 더 찾기 전에 있는 후보를 확정)",
         "길": [{"길": "같은 업종·비슷한 시장에서, 사업전략·사업모델이 조금 다른 회사까지", "근거": "OECD 지침 3.38", "할 일": "앞 단계 정성 검토에서 사람 확인으로 남은 회사의 차이가 지표에 주는 영향을 보고 차이를 조정(시행령 제15조④). 차이가 가격이나 순이익에 중대한 영향을 주지 않으면 조정 없이도 비교가능성이 높은 경우에 해당(시행령 제14조①1호가목) — 그렇게 채택한다면 그 사유를 보고서에 적음(사유를 적으라는 조문은 찾지 못함 — 사유 기재는 도구의 권고)"},
               {"길": "같은 업종의 다른 지역 시장(국외 비교대상)", "근거": "OECD 지침 3.35·3.38", "할 일": "국외 회사는 국외라는 이유만으로 빼지 않되 시장 차이·회계기준 차이를 사안별로 확인"},
               {"길": "같은 시장의 다른 업종(인접 분류)", "근거": "OECD 지침 3.38", "할 일": "후보 탐색의 업종 분류를 같은 기능의 이웃 분류로 넓히고(kr_comparable_candidates), 품목 차이가 지표에 주는 영향을 적음"},
               {"길": "기간(다년도 자료)", "근거": "시행규칙 제9조, OECD 지침 3.75", "할 일": "경기 변동·사업전략 등 사유가 있을 때 여러 사업연도 자료를 씀(multi_year_reason) — 연수에 정해진 기준은 없음"}],
         "주의": "어느 길을 먼저 갈지는 정해져 있지 않음 — 비교가능성 결함이 분석의 신뢰성에 주는 영향을 보고 고름(OECD 지침 3.38). 수를 맞추려고 기준을 풀지 않음(3.2: 비교가능성이 낮은 것은 뺌)"}


def _leave_one_out(ids, vals, tv, qm, companies):
    """표본 민감도 — 한 곳씩 뺐을 때 중위값·사분위 범위·범위 안/밖이 어떻게 바뀌는지. 몇 곳 이상이어야 한다는 기준을 두지 않고 흔들리는 정도를 보여 준다."""
    n = len(ids)
    if n < 3:
        return {"n": n, "안내": "표본이 3곳 미만 — 한 곳을 빼면 범위를 산정할 수 없음(시행령 제15조⑤: 둘 이상)", **({"결론_뒤집힘": True} if n == 2 else {})}
    xs = sorted(vals[c] for c in ids)
    med0 = median_of(xs, qm)
    in0 = _quantile(xs, Fraction(1, 4), qm) <= tv <= _quantile(xs, Fraction(3, 4), qm)
    rows = []
    for c in ids:
        ys = sorted(vals[x] for x in ids if x != c)
        q1, q3, md = _quantile(ys, Fraction(1, 4), qm), _quantile(ys, Fraction(3, 4), qm), median_of(ys, qm)
        rows.append({"뺀_회사": companies[c]["meta"].get("company_name") or c, "company_id": c, "중위값%": _pct(md), "중위값_변화%p": _pct(md - med0),
                     "제1사분위%": _pct(q1), "제3사분위%": _pct(q3), "범위_안": q1 <= tv <= q3})
    big = max(rows, key=lambda r: abs(r["중위값_변화%p"]))
    flips = [r["뺀_회사"] for r in rows if r["범위_안"] != in0]
    return {"n": n, "중위값%": _pct(med0), "한_곳_빠질_때_중위값%": [min(r["중위값%"] for r in rows), max(r["중위값%"] for r in rows)],
            "가장_크게_바꾸는_회사": {"이름": big["뺀_회사"], "중위값_변화%p": big["중위값_변화%p"]},
            "결론_뒤집힘": bool(flips), "뒤집는_회사": flips, "표": sorted(rows, key=lambda r: -abs(r["중위값_변화%p"])),
            "읽는 법": f"표본 {n}곳 — 한 곳이 빠지면 중위값이 {min(r['중위값%'] for r in rows)}%~{max(r['중위값%'] for r in rows)}% 사이로 바뀜(지금 {_pct(med0)}%). "
                     + (f"{len(flips)}곳은 빠지면 분석대상의 범위 안/밖 결론이 뒤집힘 — 그 회사의 비교가능성을 먼저 확인" if flips else "어느 한 곳이 빠져도 범위 안/밖 결론은 같음")
                     + ". 표본이 몇 곳 이상이어야 한다는 숫자 기준은 법령·지침에서 찾지 못함(OECD 지침 3.57은 '상당한 수'라고만 함)"}


def _yearly(companies, final, years, tested, pli, qm):
    """연도별 사분위 범위 — 그해 자료가 있는 최종 비교대상만(연도별로 비교기업이 달라도 됨)."""
    out = {}
    for y in years:
        xs = []
        for cid in final:
            yd = companies[cid]["years"]
            if y in yd:
                v = _avg(yd, [y], pli, "weighted")
                if v is not None:
                    xs.append(v)
        xs.sort()
        tvy = _avg(tested["years"], [y], pli, "weighted") if y in tested["years"] else None
        if len(xs) < 2:
            out[y] = {"n": len(xs), "범위": "비교대상 둘 미만"}
            continue
        q1, q3 = _quantile(xs, Fraction(1, 4), qm), _quantile(xs, Fraction(3, 4), qm)
        med = median_of(xs, qm)
        out[y] = {"n": len(xs), "제1사분위%": _pct(q1), "중위값%": _pct(med), "제3사분위%": _pct(q3),
                  "분석대상%": _pct(tvy) if tvy is not None else None, "범위_안": (q1 <= tvy <= q3) if tvy is not None else None}
    return out


def _criteria(sc, years, pli, averaging, qm, given=None):
    given = set(given or {})
    src = lambda k: "사용자 입력" if k in given else "입력 없음 — 꺼짐(값·출처는 조문 MCP transfer_pricing_guide)"
    out = [{"기준": "S0 기능 대분류", "값": "분석대상과 다른 쪽(제조·유통·서비스)이면 탈락, 가르지 못하면 미확인", "성격": "시행령 제14조②(사업활동의 기능)", "입력": "항상 적용 — tested_party.function과 후보 매출 구성"},
           {"기준": "S0b 정성 검토", "값": "앞 단계 권고(qualitative_review)가 없으면 미확인", "성격": "OECD 지침 3.43(정량·정성 기준)", "입력": "후보 행의 qualitative_review·review_questions"},
           {"기준": "S1a 지배주주", "값": "법인 지배주주 50% 이상은 검토 필요(탈락 아님), 개인 주주는 표시만. 지배기업 서술(control_note)은 지분율·독립성 지표가 없을 때만 봄", "성격": "[확인 신호] 법 제2조①3호·영 제2조②의 50%는 거래 당사자 사이 기준", "입력": "max_shareholder_pct·owner_kind·control_note"}]
    for k, label in (("independence_pct", "S1b 독립성"), ("loss_years", "S5 지속 손실(연도 수)"), ("rnd_max", "S6 연구개발비/매출 상한"),
                     ("adv_max", "S7 광고선전비/매출 상한"), ("related_total_max", "S9c 특수관계 (수익+비용) 합산/매출 상한"), ("related_max", "S9 특수관계 매출 상한"),
                     ("related_purchase_max", "S9b 특수관계 매입/매출원가 상한"), ("segment_min", "S10 해당 부문 비중 하한"), ("outlier_k", "S13 이상치 IQR 배수")):
        rel = k in ("related_max", "related_purchase_max", "related_total_max")
        out.append({"기준": label, "값": sc[k] if sc[k] is not None else "꺼짐", "성격": SCREEN_NOTE.get(k, "[관행]"),
                    "입력": ("사용자 입력" if k in given else "기본값 25%(해외 통례 — 법령 기준 아님)" if k == "related_total_max"
                           else "기본 꺼짐(50% 이상은 실질 지배 신호로 표시만)") if rel else src(k)})
    out.append({"기준": "관행 기준에 걸렸을 때", "값": sc.get("practice_action"), "성격": "flag = 확인 신호(미확인), exclude = 탈락", "입력": "사용자 입력" if "practice_action" in given else "기본값"})
    out += [{"기준": "S3 업종 코드", "값": sc["industry_codes"] or "꺼짐", "성격": "[관행] 데이터베이스 검색 조건 재확인", "입력": src("industry_codes")},
            {"기준": "S4 규모(평균 매출)", "값": [sc["size_min"], sc["size_max"]], "성격": "[관행]", "입력": src("size_min") if "size_min" in given else src("size_max")},
            {"기준": "S11 특수 상황", "값": sc["special_flags"] or "꺼짐", "성격": "[관행]", "입력": src("special_flags")},
            {"기준": "지표·기간", "값": f"{pli} {averaging} {years}, 사분위 {qm}", "성격": "영 제8조①, 시행규칙 제9조"},
            {"기준": "표본·편차 경고", "값": [sc["sample_min"], sc["spread_ratio"]], "성격": "[우리 규칙] 표시만",
             "입력": "사용자 입력" if {"sample_min", "spread_ratio"} & given else "입력 없음 — 꺼짐"}]
    return out


def _matrix(companies, rows_res, years=None):
    out = []
    for cid, r in rows_res.items():
        row = {"company_id": cid, "이름": companies[cid]["meta"].get("company_name")}
        if years:
            row.update(_related_shares(companies[cid]["years"], years))
        for k in SCREEN_NAMES:
            if k in r:
                s, why = r[k]
                row[k] = s + (f": {why}" if why and s != "통과" else "")
        fails = [k for k in FUNNEL_ORDER if k in r and r[k][0] == "탈락"]
        asks = [k for k in SCREEN_NAMES if k in r and r[k][0] in UNCONFIRMED]
        is_split = not fails and any(k in r and r[k][0] == SPLIT for k in SCREEN_NAMES)
        row["최종"] = f"탈락({', '.join(fails)})" if fails else f"{SPLIT}(범위에 넣지 않음)" if is_split else "선정"
        row["칸"] = "제외" if fails else SPLIT if is_split else (f"미확인({', '.join(asks)})" if asks else "확인됨")
        out.append(row)
    return out


def _excluded(companies, rows_res):
    """제외한 회사와 사유 — 되살리는 법을 함께."""
    out = []
    for cid, r in rows_res.items():
        fails = [(k, r[k][1]) for k in FUNNEL_ORDER + ["S13"] if k in r and r[k][0] == "탈락"]
        if fails:
            out.append({"company_id": cid, "이름": companies[cid]["meta"].get("company_name"), "사유": [f"{k} {SCREEN_NAMES[k]}: {why}" for k, why in fails],
                        "되살리려면": "manual_decisions에 {company_id, decision:'accept', reason: 되살리는 사유}"})
    return out


_YARD_WORDS = (("S5", ("손실", "적자", "결손")), ("S6", ("연구개발", "R&D")), ("S7", ("광고", "마케팅", "브랜드")), ("S9c", ("특수관계", "계열", "그룹")),
               ("S4", ("규모", "매출액")), ("S0", ("제조", "유통", "도매", "용역")))


def _same_yardstick(companies, rows_res, final, decisions, years):
    """같은 잣대 점검 — 어떤 회사를 뺀 사유가 남긴 회사에도 있는지(선정·제외 기준을 일관되게 — 판례는 조문 MCP transfer_pricing_cases).
    ① 같은 검사에서 누구는 빠졌는데 남긴 회사는 그 검사를 못 해 봤거나(미확인) 사람이 되살린 경우
    ② 사람이 뺀 사유(manual reject)의 낱말이 가리키는 검사에서, 남긴 회사에 같은 신호(표시·검토 필요)가 있는 경우."""
    out = []
    name = lambda c: companies[c]["meta"].get("company_name") or c
    for k in FUNNEL_ORDER:
        gone = [c for c, r in rows_res.items() if r.get(k, ("", ""))[0] == "탈락"]
        if not gone or k == "S12":
            continue
        blind = [c for c in final if rows_res[c].get(k, ("", ""))[0] == "미확인"]
        revived = [c for c in final if rows_res[c].get(k, ("", ""))[0] == "통과(수동 채택)"]
        if blind:
            out.append({"검사": f"{k} {SCREEN_NAMES[k]}", "알림": f"이 검사로 {len(gone)}곳을 뺐는데 남긴 {len(blind)}곳은 자료가 없어 이 검사를 못 해 봄 — 같은 사유가 있을 수 있음",
                        "남긴_회사": [name(c) for c in blind][:20]})
        if revived:
            out.append({"검사": f"{k} {SCREEN_NAMES[k]}", "알림": f"이 검사로 {len(gone)}곳을 뺐는데 {len(revived)}곳은 같은 사유가 있어도 사람이 되살림 — 되살린 사유가 뺀 회사에는 왜 해당하지 않는지 보고서에 적어야 함",
                        "남긴_회사": [name(c) for c in revived][:20]})
    for cid, d in decisions.items():
        if str(d.get("decision", "")).lower() != "reject" or cid not in companies:
            continue
        why = str(d.get("reason", ""))
        for k, words in _YARD_WORDS:
            if not any(w in why for w in words):
                continue
            same = [c for c in final if rows_res[c].get(k, ("", ""))[0] in ("표시", "검토 필요", "통과(수동 채택)", "통과(수동 확인)")
                    or (k == "S5" and any((companies[c]["years"].get(y) or {}).get("operating_profit") is not None and companies[c]["years"][y]["operating_profit"] < 0 for y in years))]
            if same:
                out.append({"검사": f"S12 사람이 뺀 사유 ↔ {k} {SCREEN_NAMES[k]}", "알림": f"'{name(cid)}'을 뺀 사유({why[:60]})와 같은 신호가 남긴 {len(same)}곳에도 있음 — 같은 잣대인지 확인",
                            "남긴_회사": [name(c) for c in same][:20]})
    return out or [{"검사": "전체", "알림": "뺀 사유가 남긴 회사에도 있는 경우를 찾지 못함(숫자 기준은 모든 후보에 같은 값으로 적용)"}]


def _funnel(companies, rows_res):
    left = len(companies)
    out = [{"단계": "후보", "탈락": 0, "남음": left}]
    gone = set()
    for k in FUNNEL_ORDER:
        n = sum(1 for cid, r in rows_res.items() if cid not in gone and k in r and r[k][0] == "탈락")
        gone |= {cid for cid, r in rows_res.items() if k in r and r[k][0] == "탈락"}
        if n:
            left -= n
            out.append({"단계": f"{k} {SCREEN_NAMES[k]}", "탈락": n, "남음": left})
    n = sum(1 for cid, r in rows_res.items() if cid not in gone and any(v[0] == SPLIT for v in r.values()))
    if n:                                                # 탈락은 아니지만 범위에 넣지 않으므로 남은 수에서 따로 뺌 — 최종 비교대상 수와 맞춤
        out.append({"단계": f"{SPLIT}(따로 둠 — 탈락 아님)", "탈락": 0, "따로_둠": n, "남음": left - n})
    return out
