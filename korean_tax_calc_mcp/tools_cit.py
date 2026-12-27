"""퇴직급여충당금·퇴직연금충당금 세무조정(retirement_allowance_adjustment) 본문 — server.py에서 분리. 도구 등록(스키마·docstring·_guard)은 server.py의 얇은 래퍼가 맡는다."""
from datetime import date, timedelta
from . import vocab
from .engine import calc as K, calc_cit as C, calc_foreign as F, inputs as _chk, tp_era as TPE, verified2027 as _V27
from .engine.rate_table import rate_applies, rate_bounds, rate_rows, select_rate
from .engine.exact import exact as _exact, trunc_won as _trunc_won
from .engine.cit.rates import VERIFIED_2027_TABLE_YEAR
from .engine.calc_cit import min_tax_adjust
from .engine import calc_cfc as CF


def retirement_allowance_adjustment_impl(year, allowance, prior_disallowed, estimate, salary, succeeded_disallowed, conversion_fund, pension) -> dict:
    """server.retirement_allowance_adjustment의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok   # 순환 import 회피 — 호출 시점에 가져옴

    # ── 입력 정리 ──
    opening = int(allowance.get("opening", 0))
    closing = int(allowance.get("closing", 0))
    provision = int(allowance.get("provision", 0) or 0)
    paid_cash = int(allowance.get("paid_cash", 0) or 0)
    paid_pension = int(allowance.get("paid_pension", 0) or 0)
    other_increase = int(allowance.get("other_increase", 0) or 0)

    has_prov = provision > 0
    has_pension = pension is not None
    needs_estimate = has_prov or has_pension
    needs_salary = has_prov

    # ── 입력 누락 검사 ──
    missing = []
    if needs_estimate and (estimate is None or int(estimate.get("lump_sum", 0) or 0) == 0):
        missing.append("estimate.lump_sum — 기말 일시퇴직기준 추계액")
    if needs_salary and (salary is None or int(salary.get("total", 0) or 0) == 0):
        missing.append("salary.total — 당기 총급여액")
    if paid_pension > 0 and pension is None:
        missing.append("pension.prior_deducted — 세무상 퇴직연금충당금 기초잔액")
    if missing:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"input 누락: {', '.join(missing)}"],
                "필요 입력": missing}

    # ── 장부 증감 검증 ──
    calc_closing = opening + provision + other_increase - paid_cash - paid_pension
    if calc_closing != closing:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"장부 증감 불일치: opening({opening:,}) + provision({provision:,}) + other_increase({other_increase:,}) − paid_cash({paid_cash:,}) − paid_pension({paid_pension:,}) = {calc_closing:,} ≠ closing({closing:,})"],
                "필요 입력": ["opening + provision + other_increase − paid_cash − paid_pension = closing 확인"]}

    # ── 어휘 규칙 ──
    rule_h = vocab.rule("퇴직급여충당금_한도", year)
    급여_비율 = rule_h.get("총급여_비율")
    적립비율 = rule_h.get("추계액_적립비율")
    if 급여_비율 is None:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["vocab '퇴직급여충당금_한도'에 총급여_비율이 없음"],
                "필요 입력": ["vocab 확인"]}

    # ── 추정 추계액 ──
    lump_sum = int(estimate.get("lump_sum", 0) or 0) if estimate else 0
    actuarial = int(estimate.get("actuarial", 0) or 0) if estimate else 0
    추계액 = max(lump_sum, actuarial)

    # DC 전환자 설정 전 기계상 퇴직급여충당금 (pension 없으면 0)
    dc_transferred = int(pension.get("dc_transferred_allowance", 0) or 0) if has_pension else 0
    # 법인세법 시행규칙 제31조②(2026.7.1. 시행본 대조): 설정 전 계상 퇴직급여충당금 = 직전 사업연도 종료일 현재 퇴직급여충당금 누적액
    #   × (해당 사업연도에 확정기여형이 설정된 자의 직전 사업연도말 추계액 ÷ 직전 사업연도말 재직자 전원의 추계액) — 누적액에서 차감(별지 제32호서식 ⑤, 작성방법 2).
    # 작성방법 3: ⑦ 기초충당금 부인누계액에서 '설정 전 기계상된 퇴직급여충당금과 관련된 부인액'은 제외. 확정급여형 퇴직연금이 없는 회사도 allowance.dc_conversion으로 입력.
    dcc = allowance.get("dc_conversion") or {}
    dc_산식, dc_related, dc_paid, dc_used = None, 0, 0, 0
    if dcc:
        _문제 = []
        _amt, _tot, _dc = dcc.get("amount"), dcc.get("prior_estimate_total"), dcc.get("prior_estimate_dc")
        if dc_transferred and (_amt is not None or _tot is not None):
            _문제.append("pension.dc_transferred_allowance와 allowance.dc_conversion을 함께 넣을 수 없음 — 한쪽만")
        if _amt is not None:
            if not isinstance(_amt, int) or isinstance(_amt, bool) or not 0 <= _amt <= opening:
                _문제.append("allowance.dc_conversion.amount — 0 이상, 장부상 기초잔액(opening) 이하의 정수(원)")
            else:
                dc_transferred = _amt
        elif _tot is not None or _dc is not None:
            if not all(isinstance(v, int) and not isinstance(v, bool) for v in (_tot, _dc)) or not 0 <= _dc <= _tot or _tot <= 0:
                _문제.append("allowance.dc_conversion — prior_estimate_total(직전 사업연도말 재직자 전원 추계액, 양의 정수)와 "
                           "prior_estimate_dc(그중 해당 사업연도에 확정기여형이 설정된 자의 추계액, 0 이상 전원 추계액 이하)를 함께 입력")
            else:
                dc_transferred = opening * _dc // _tot
                dc_산식 = f"직전 사업연도말 누적액 {opening:,} × 설정자 추계액 {_dc:,} ÷ 전원 추계액 {_tot:,} = {dc_transferred:,}원(원 미만 버림 — 끝수 규정 없음)"
        dc_related = dcc.get("related_disallowed", 0) or 0
        if not isinstance(dc_related, int) or isinstance(dc_related, bool) or not 0 <= dc_related <= min(int(prior_disallowed or 0), dc_transferred):
            _문제.append("allowance.dc_conversion.related_disallowed — 설정 전 기계상 퇴직급여충당금과 관련된 부인액(0 이상, prior_disallowed와 설정 전 충당금 이하)")
        dc_paid = dcc.get("paid", 0) or 0
        if not isinstance(dc_paid, int) or isinstance(dc_paid, bool) or not 0 <= dc_paid <= paid_cash:
            _문제.append("allowance.dc_conversion.paid — 설정 전 근무기간분 부담금으로 지출하고 장부 충당금과 상계한 금액(0 이상, paid_cash 이하 — paid_cash에 포함해 입력)")
            dc_paid = 0
        if _문제:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": _문제}
        # 법인세과-1032(2009.9.21.)·법인세과-4271(2008.12.30.): 설정 전 근무기간분 부담금 지출액은 시행규칙 제31조②에 따라 누적액에서 차감된
        # 퇴직급여충당금(⑤)에서 먼저 지출한 것으로 봄(초과 지출분은 손금) — ⑤에서 쓴 만큼은 ⑧ 기중 지급액(그 밖의 충당금 상계)에서 뺀다.
        dc_used = min(dc_paid, dc_transferred)
        paid_cash -= dc_used
    # ⑦ 기초충당금 부인누계액 = 전체 부인누계 − 설정 전 충당금 관련 부인액(작성방법 3)
    prior_disallowed_전체 = int(prior_disallowed or 0)
    prior_disallowed = prior_disallowed_전체 - dc_related
    dc_잔여 = dc_transferred - dc_used          # 지출 뒤 남은 설정 전 충당금(세무상 기말 잔액에 남는 몫)

    # ── 대상 총급여 ──
    총급여_전체 = int(salary.get("total", 0) or 0) if salary else 0
    dc_members = int(salary.get("dc_members", 0) or 0) if salary else 0
    not_eligible = int(salary.get("not_eligible", 0) or 0) if salary else 0
    대상_총급여 = 총급여_전체 - dc_members - not_eligible

    # ── 총급여 기준 한도 ──
    총급여기준_한도 = int(대상_총급여 * 급여_비율)

    # ── 추계액 기준 누적한도 ──
    # 누적한도 = max(일시퇴직, 보험수리) × 적립비율 + 퇴직금전환금 − 세무상 설정전 잔액(음수 0 처리 전)
    # 적립비율 적용 추계액 부분
    적립_추계액 = int(추계액 * 적립비율)
    # 세무상 설정전 잔액(아래에서 계산) 차감 전 임시값
    # 실제 계산시 세무상_설정전잔액을 먼저 구해야 함 — 순환 참조는 아님(세무상 설정전잔액은 당기 설정과 별개)
    # "세무상 설정전 잔액 = 기초 − 기초 부인누계 − (상계 중 세무상 잔액 사용분) + (other_increase − succeeded_disallowed)… 구체 산식은 어휘 처리"
    # 어휘 '처리'에 상세 산식이 없으므로 계산 규칙대로:
    # 세무상 설정전 잔액 = 기초 − 기초부인누계 − min(지급총액, max(0, 기초 − 기초부인누계)) + other_increase − succeeded_disallowed

    # 세무상 기초 잔액 = opening − prior_disallowed − dc(확정기여형 전환자 설정 전 충당금)
    세무_기초_잔액 = opening - prior_disallowed - dc_transferred

    # 지급액이 세무상 잔액 초과 여부
    # 운용자산 지급분 중 세무상 퇴직연금충당금과 상계되는 몫은 퇴직급여충당금을 쓰지 않는다(2026-10-30 수정: 종전엔 지급총액 전부를 세무상 잔액에서 뺐음)
    _pd_early = int(pension.get("prior_deducted", 0) or 0) if (pension is not None) else 0
    _book_paid_early = int(pension.get("book_paid", 0) or 0) if (pension is not None) else 0
    _연금감소총_early = min(_book_paid_early + paid_pension, _pd_early) if pension is not None else 0
    _연금상계_early = max(0, _연금감소총_early - min(_book_paid_early, _pd_early)) if pension is not None else 0
    지급총액 = paid_cash + paid_pension
    세무상_잔액_사용액 = min(paid_cash + (paid_pension - _연금상계_early), max(0, 세무_기초_잔액))

    # 세무상 설정전 잔액 (당기 설정 전)
    세무상_설정전잔액 = 세무_기초_잔액 - 세무상_잔액_사용액 + other_increase - succeeded_disallowed
    # 음수면 0 (한도 계산 시)
    세무_설정전잔액_하한 = max(0, 세무상_설정전잔액)

    # 누적한도 = 적립_추계액 + conversion_fund − 세무상 설정전잔액(음수 0 처리)
    누적한도 = 적립_추계액 + conversion_fund - 세무_설정전잔액_하한
    누적한도 = max(0, 누적한도)

    추계액기준_한도 = 누적한도
    누계액기준_한도 = 추계액기준_한도   # 판단·산식 문자열용 동의어

    # ── 퇴직급여충당금 한도 ──
    퇴직급여충당금_한도 = min(총급여기준_한도, 추계액기준_한도)

    # ── 한도초과액 ──
    한도초과액 = max(0, provision - 퇴직급여충당금_한도)

    # prior_deducted는 pension 블록 앞에서 미리 추출(pension 없으면 0) — 부인액_추인 계산에 필요
    _prior_deducted = int(pension.get("prior_deducted", 0) or 0) if has_pension else 0

    # ── 지급 상계 & 부인액 추인 ──
    # 1. 세무상 충당금(기초 − 기초 부인누계)과 지급 상계
    세무상_충당금_기초 = max(0, 세무_기초_잔액)
    # 2. 연금상계분을 뺀 과세 지급액만 세무상 충당금과 상계
    #    연금상계 = min(paid_pension, prior_deducted) (pension 있으면), 없으면 0
    # 2026-10-30: 위 _연금상계_early와 같은 식(장부 퇴직연금충당금 상계분 book_paid를 먼저 세무상 연금충당금에서 뺀 뒤 남는 몫) — CodeSolar 지적 반영
    연금상계 = _연금상계_early if has_pension else 0
    과세_지급액 = paid_cash + (paid_pension - 연금상계)
    # 3. 과세 지급액이 세무상 잔액을 초과하는 부분 = 부인액과 상계 → 손금산입△유보
    초과지급액 = max(0, 과세_지급액 - 세무상_충당금_기초)
    부인액_추인 = min(초과지급액, prior_disallowed)  # 부인누계(유보)와 상계 → 추인

    # ── 지급 후 세무상 잔액(설정 전) 재계산 ──
    # 실제 세무상 사용 후 잔액 = 세무상_설정전잔액(이미 computed) − 한도초과 반영 전
    # 한도초과는 provision에서 발생하므로 별도

    # ── 퇴직연금 조정일 때 ──
    # 연금충당금 상계액은 pension 유무와 무관하게 정의(pension 없으면 0)
    # 운용자산 지급분(paid_pension)은 먼저 세무상 연금충당금(prior_deducted)과 상계 →
    #     그 상계액만큼 퇴직연금충당금 손금불산입(유보) + 퇴직급여충당금 손금산입(△유보)
    #     초과분은 퇴직급여충당금 직접 지급으로 보아 부인누계(유보)와 상계 → 손금산입(△유보) 추인
    연금충당금_상계액 = 0
    연금초과 = max(0, paid_pension - 연금충당금_상계액)   # pension 없으면 paid_pension 전액
    퇴직연금_결과 = None
    if has_pension:
        asset_closing = int(pension.get("asset_closing", 0) or 0)
        prior_deducted = int(pension.get("prior_deducted", 0) or 0)
        book_provision = int(pension.get("book_provision", 0) or 0)

        # 운용자산 지급분 처리(2026-10-30 수정): 운용자산에서 지급된 금액은 장부에서 퇴직연금충당금과 상계한 몫(book_paid)과
        # 퇴직급여충당금과 상계한 몫(paid_pension)으로 나뉘지만, 세무상으로는 둘 다 먼저 세무상 퇴직연금충당금(prior_deducted)에서 빠진다.
        # book_paid 몫은 장부·세무가 같아 조정 없음, paid_pension 몫은 손금불산입(연금충당금)·손금산입(퇴직급여충당금)으로 바꾼다.
        book_paid = int(pension.get("book_paid", 0) or 0)
        세무_연금_감소총 = min(book_paid + paid_pension, prior_deducted)
        연금충당금_상계액 = max(0, 세무_연금_감소총 - min(book_paid, prior_deducted))
        연금초과 = max(0, paid_pension - 연금충당금_상계액)

        # 이미 손금산입한 부담금 = prior_deducted − 당기 세무상 감소 총액(장부 상계분 + 퇴직급여충당금 상계분)
        # (시행규칙 제24조②: 이미 손금산입한 부담금 = 누계 − 당기 수령·상계액)
        이미_손금산입한_부담금 = prior_deducted - 세무_연금_감소총

        # 기말 세무상 퇴직급여충당금(퇴직연금 반영 전)
        # DC 전환자 설정 전 충당금은 세무상 잔액에 그대로 남으므로 더해줌
        # 설정 후 세무상 잔액 = (dc 제외 설정전잔액) + min(provision, 한도) + dc
        세무상_퇴직급여충당금_기말 = 세무_설정전잔액_하한 + (provision - 한도초과액) + dc_잔여

        # DC 전환자 설정 전 기계상 퇴직급여충당금이 있으면 그만큼 차감(퇴직연금 한도 계산 시)
        # "추계액기준 연금한도 = 추계액 − 세무상 퇴직급여충당금 기말잔액(− dc_transferred_allowance 반영)"
        dc_조정_기말 = max(0, 세무상_퇴직급여충당금_기말 - dc_잔여)
        추계액기준_연금한도 = max(0, 추계액 - dc_조정_기말 - 이미_손금산입한_부담금)

        # 운용자산기준 연금한도 = max(0, asset_closing − 이미_손금산입한_부담금)
        운용자산기준_연금한도 = max(0, asset_closing - 이미_손금산입한_부담금)

        # 손금산입범위 = min(두 한도)
        손금산입범위 = min(추계액기준_연금한도, 운용자산기준_연금한도)
        손금산입범위 = max(0, 손금산입범위)

        # 결산 계상(book_provision)과 비교해 부족분 손금산입·△유보, 초과분 손금불산입·유보
        퇴직연금_납입_부족 = max(0, 손금산입범위 - book_provision)  # 손금산입·△유보
        퇴직연금_납입_초과 = max(0, book_provision - 손금산입범위)  # 손금불산입·유보

        # 세무상_퇴직연금충당금_기말 = 이미_손금산입한_부담금 + 당기 손금산입액
        # 당기 손금산입액 = max(0, 손금산입범위 − book_provision) = 퇴직연금_납입_부족
        세무상_퇴직연금충당금_기말 = 이미_손금산입한_부담금 + 퇴직연금_납입_부족

        퇴직연금_결과 = {
            "연금충당금_상계액": 연금충당금_상계액,
            "장부_연금충당금_상계(book_paid)": book_paid,
            "세무상_연금충당금_당기감소": 세무_연금_감소총,
            "이미_손금산입한_부담금": 이미_손금산입한_부담금,
            "추계액기준_연금한도": 추계액기준_연금한도,
            "운용자산기준_연금한도": 운용자산기준_연금한도,
            "퇴직연금_손금산입범위액": 손금산입범위,
            "퇴직연금_납입_부족": 퇴직연금_납입_부족,
            "퇴직연금_납입_초과": 퇴직연금_납입_초과,
            "세무상_퇴직연금충당금_기말": max(0, 세무상_퇴직연금충당금_기말),
        }

    # ── 세무조정 조립 ──
    settlements = []
    # 1. 한도초과(손금불산입·유보)
    if 한도초과액 > 0:
        settlements.append({"구분": "퇴직급여충당금 한도초과",
                            "조정": "손금불산입",
                            "금액": 한도초과액,
                            "소득처분": "유보",
                            "근거": "법인세법 제33조①·시행령 제60조①·②",
                            "이유": f"당기 설정액 {provision:,}원 > 한도 {퇴직급여충당금_한도:,}원 → 초과 {한도초과액:,}원 손금불산입(유보)"})
    # 2. 부인액 추인(손금산입·△유보)
    if 부인액_추인 > 0:
        settlements.append({"구분": "퇴직급여충당금(부인액 추인)",
                            "조정": "손금산입",
                            "금액": 부인액_추인,
                            "소득처분": "△유보",
                            "근거": "법인세법 제33조②·기본통칙 33-60…5",
                            "이유": f"지급 총액 {지급총액:,}원 중 퇴직연금충당금 상계 {연금상계:,}원을 뺀 {과세_지급액:,}원이 세무상 충당금 {세무상_충당금_기초:,}원을 넘는 {초과지급액:,}원 → 부인누계(유보)와 상계, {부인액_추인:,}원 추인(△유보)"})
    # 3. 퇴직연금 부족(손금산입·△유보) — 있으면
    if has_pension and 퇴직연금_결과:
        r = 퇴직연금_결과
        if r["퇴직연금_납입_부족"] > 0:
            settlements.append({"구분": "퇴직연금충당금",
                                "조정": "손금산입",
                                "금액": r["퇴직연금_납입_부족"],
                                "소득처분": "△유보",
                                "근거": "법인세법 제33조①·시행령 제44조의2④·시행규칙 제24조②",
                                "이유": f"손금산입범위 {r['퇴직연금_손금산입범위액']:,}원 − 결산 계상 {book_provision:,}원 = 부족 {r['퇴직연금_납입_부족']:,}원 → 신고조정 손금산입(△유보)"})
        if r["퇴직연금_납입_초과"] > 0:
            settlements.append({"구분": "퇴직연금충당금 한도초과",
                                "조정": "손금불산입",
                                "금액": r["퇴직연금_납입_초과"],
                                "소득처분": "유보",
                                "근거": "법인세법 제33조①·시행령 제44조의2④·시행규칙 제24조②",
                                "이유": f"결산 계상 {book_provision:,}원 > 손금산입범위 {r['퇴직연금_손금산입범위액']:,}원 → 초과 {r['퇴직연금_납입_초과']:,}원 손금불산입(유보)"})
        # 퇴직연금 지급 시 상계: 운용자산 지급분은 우선 연금충당금(prior_deducted)과 상계
        #   → 상계액만큼 퇴직연금충당금 손금불산입(유보) + 퇴직급여충당금 손금산입(△유보)
        #   → 남은 초과분은 퇴직급여충당금 직접 지급으로 보아 부인누계(유보)와 상계 → 추인
        if paid_pension > 0:
            if 연금충당금_상계액 > 0:
                settlements.append({"구분": "퇴직연금충당금(지급 상계)",
                                    "조정": "손금불산입",
                                    "금액": 연금충당금_상계액,
                                    "소득처분": "유보",
                                    "근거": "법인세법 제33조②·어휘 퇴직연금_지급(기본통칙 33-60…5)",
                                    "이유": f"퇴직연금운용자산에서 {paid_pension:,}원 지급, 그중 {연금충당금_상계액:,}원(min(지급액, prior_deducted {prior_deducted:,}))은 세무상 연금충당금과 상계 → 이미 손금산입(△유보)한 퇴직연금충당금 손금불산입(유보)"})
                settlements.append({"구분": "퇴직급여충당금(퇴직연금 지급 대체)",
                                    "조정": "손금산입",
                                    "금액": 연금충당금_상계액,
                                    "소득처분": "△유보",
                                    "근거": "법인세법 제33조②·어휘 퇴직연금_지급(기본통칙 33-60…5)",
                                    "이유": f"연금충당금 상계액 {연금충당금_상계액:,}원만큼 퇴직급여충당금과 상계 → 손금산입(△유보)"})


    # ── 소득처분별 합계 ──
    유보_합계 = sum(s["금액"] for s in settlements if s["소득처분"] == "유보")
    델타유보_합계 = sum(s["금액"] for s in settlements if s["소득처분"] == "△유보")
    손금불산입_합계 = sum(s["금액"] for s in settlements if s["조정"] == "손금불산입")
    손금산입_합계 = sum(s["금액"] for s in settlements if s["조정"] == "손금산입")
    익금산입_합계 = sum(s["금액"] for s in settlements if s["조정"] == "익금산입")
    소득금액_순영향 = 손금불산입_합계 + 익금산입_합계 - 손금산입_합계
    가산조정 = 손금불산입_합계 + 익금산입_합계
    차감조정 = 손금산입_합계

    처분별 = {}
    if 유보_합계 != 0:
        처분별["유보"] = 유보_합계
    if 델타유보_합계 != 0:
        처분별["△유보"] = 델타유보_합계

    result = {
        "소득처분별_합계": 처분별,
        "손금불산입_합계": 손금불산입_합계,
        "소득금액_순영향": 소득금액_순영향,
        "가산조정": 가산조정,
        "차감조정": 차감조정,
    }

    # ── 계산 키 재정의 ──
    # 퇴직급여충당금_상계 = (paid_cash + 연금초과) 중 세무상 충당금(기초 − 부인누계)과 실제 상계한 금액
    # 연금초과 = pension 없으면 paid_pension 전액, pension 있으면 paid_pension − 연금충당금_상계액
    과세_지급액 = paid_cash + 연금초과
    퇴직급여충당금_상계 = min(과세_지급액, max(0, 세무_기초_잔액))

    # 누적한도 = 추계액 × 적립비율 + 퇴직금전환금 (세무_설정전잔액 차감 전)
    누적한도_raw = 적립_추계액 + conversion_fund
    # 추계액을_기준으로_한도 = max(0, 누적한도 − 세무_설정전잔액)
    추계액을_기준으로_한도 = max(0, 누적한도_raw - 세무_설정전잔액_하한)
    # 퇴직급여충당금_한도 = min(총급여기준_한도, 추계액을_기준으로_한도)
    퇴직급여_한도 = min(총급여기준_한도, 추계액을_기준으로_한도)
    한도초과액 = max(0, provision - 퇴직급여_한도)

    calc = {
        "세무상_퇴직급여충당금_지급전잔액": 세무_설정전잔액_하한,
        "퇴직연금충당금_상계": 연금충당금_상계액,
        "퇴직급여충당금_상계": 퇴직급여충당금_상계,
        "부인액_추인": 부인액_추인,
        "세무상_설정전잔액": 세무_설정전잔액_하한,
        "대상_총급여": 대상_총급여,
        "총급여기준_한도": 총급여기준_한도,
        "추계액": 추계액,
        "추계액_적립비율": 적립비율,
        "누적한도": 누적한도_raw,
        "추계액기준_한도": 추계액을_기준으로_한도,
        "퇴직급여충당금_한도": 퇴직급여_한도,
        "세무상_퇴직급여충당금_기말": max(0, 세무_설정전잔액_하한 + min(provision, 퇴직급여_한도) + dc_잔여),
        "퇴직급여충당금_유보_기말": prior_disallowed + succeeded_disallowed + max(0, provision - 퇴직급여_한도) - 부인액_추인 - 연금충당금_상계액,
    }

    if 퇴직연금_결과:
        calc.update({
            "이미_손금산입한_부담금": 퇴직연금_결과["이미_손금산입한_부담금"],
            "추계액기준_연금한도": 퇴직연금_결과["추계액기준_연금한도"],
            "운용자산기준_연금한도": 퇴직연금_결과["운용자산기준_연금한도"],
            "퇴직연금_손금산입범위액": 퇴직연금_결과["퇴직연금_손금산입범위액"],
            "세무상_퇴직연금충당금_기말": 퇴직연금_결과["세무상_퇴직연금충당금_기말"],
            "퇴직연금_조정금액": 퇴직연금_결과["퇴직연금_납입_부족"] - 퇴직연금_결과["퇴직연금_납입_초과"],
        })

    근거_목록 = vocab.basis("퇴직급여충당금_한도", year)
    근거_문자열 = ", ".join(
        f"{b[0]} {b[1]} {b[2]}" + (f" {b[3]}" if b[3] else "")
        for b in 근거_목록
    )

    판단_목록 = [
        {"항목": "장부 증감 검증", "결론": "일치" if calc_closing == closing else "불일치",
         "근거": "기본통칙 33-60…5"},
        {"항목": "대상 총급여", "결론": f"{대상_총급여:,}원 (전체 {총급여_전체:,} − DC 설정자 {dc_members:,} − 지급대상 외 {not_eligible:,})",
         "근거": "법인세법 시행령 제60조①"},
        {"항목": "총급여 기준 한도", "결론": f"{총급여기준_한도:,}원 (= {대상_총급여:,} × {급여_비율*100:.0f}%)",
         "근거": "법인세법 시행령 제60조①"},
        {"항목": "추계액", "결론": f"{추계액:,}원 (일시퇴직 {lump_sum:,}원, 보험수리 {actuarial:,}원 중 큰 금액)",
         "근거": "법인세법 시행령 제60조②·제44조의2④"},
        {"항목": "추계액 적립비율", "결론": f"{적립비율*100:.0f}%",
         "근거": "법인세법 시행령 제60조②(연도별)"},
        {"항목": "추계액 기준 누적한도", "결론": f"{누계액기준_한도:,}원 (= {추계액:,} × {적립비율*100:.0f}% + 전환금 {conversion_fund:,} − 세무상 설정전 {세무_설정전잔액_하한:,})",
         "근거": "법인세법 시행령 제60조②·④"},
        {"항목": "퇴직급여충당금 한도", "결론": f"{퇴직급여충당금_한도:,}원 (= min(총급여기준 {총급여기준_한도:,}, 추계액기준 {누계액기준_한도:,}))",
         "근거": "법인세법 제33조①·시행령 제60조①·②"},
        {"항목": "한도초과", "결론": f"{한도초과액:,}원" if 한도초과액 > 0 else "없음",
         "근거": "법인세법 제33조①·시행령 제60조③"},
        {"항목": "퇴직금 지급 상계", "결론": (f"지급 {지급총액:,}원 = 퇴직연금충당금 상계 {연금충당금_상계액:,}원 + 퇴직급여충당금 상계 {calc['퇴직급여충당금_상계']:,}원"
                                            f"(세무상 기초잔액 {세무상_충당금_기초:,}원 범위) + 초과 {초과지급액:,}원 → 부인누계 추인 {부인액_추인:,}원"),
         "근거": "법인세법 제33조②·기본통칙 33-60…5"},
    ]

    if dc_transferred > 0:
        판단_목록.append({"항목": "확정기여형 전환 — 설정 전 기계상 퇴직급여충당금(⑤)",
            "결론": f"{dc_transferred:,}원을 퇴직급여충당금 누적액에서 차감" + (f" — {dc_산식}" if dc_산식 else " (입력 금액)")
                    + (f". ⑦ 기초충당금 부인누계액 = 전체 {prior_disallowed_전체:,}원 − 설정 전 충당금 관련 부인액 {dc_related:,}원 = {prior_disallowed:,}원" if dc_related else
                       ". ⑦ 기초충당금 부인누계액에 설정 전 충당금 관련 부인액이 들어 있으면 allowance.dc_conversion.related_disallowed로 구분"),
            "근거": "법인세법 시행규칙 제31조②, 별지 제32호서식(2026.7.1. 시행본) 작성방법 2·3·4"})
        판단_목록.append({"항목": "확정기여형 전환 — 설정 전 근무기간분 부담금 지출",
            "결론": (f"지출 {dc_paid:,}원 중 {dc_used:,}원은 누적액에서 차감된 설정 전 충당금(⑤)에서 먼저 지출한 것으로 봄"
                     + (f", 초과 {dc_paid - dc_used:,}원은 그 밖의 충당금 지급(⑧)으로 처리" if dc_paid > dc_used else "")
                     + f" — ⑤ 잔여 {dc_잔여:,}원" if dc_paid else
                     "설정 전 근무기간분 부담금을 지출해 충당금과 상계했으면 allowance.dc_conversion.paid에 입력(paid_cash에 포함) — 설정 전 충당금(⑤)에서 먼저 지출한 것으로 봄"),
            "근거": "법인세과-1032(2009.9.21.), 법인세과-4271(2008.12.30.), 법인세법 시행규칙 제31조②"})
    elif dc_members > 0:
        판단_목록.append({"항목": "확정기여형 설정자",
            "결론": "확정기여형 설정자의 급여는 ⑰ 총급여액에서 제외(작성방법 8). 해당 사업연도에 확정기여형으로 전환한 사람의 설정 전 근무분 충당금이 장부에 남아 있으면 "
                    "allowance.dc_conversion(prior_estimate_total·prior_estimate_dc 또는 amount)으로 입력 — 입력 확인 필요",
            "근거": "법인세법 시행규칙 제31조②, 별지 제32호서식 작성방법 2·8"})

    if has_pension and 퇴직연금_결과:
        r = 퇴직연금_결과
        판단_목록.extend([
            {"항목": "이미 손금산입한 부담금", "결론": f"{r['이미_손금산입한_부담금']:,}원 (누계 {prior_deducted:,} − 연금충당금 상계액 {r['연금충당금_상계액']:,})",
             "근거": "법인세법 시행규칙 제24조②"},
            {"항목": "추계액 기준 연금한도", "결론": f"{r['추계액기준_연금한도']:,}원 (= 추계액 {추계액:,} − (기말 세무상 퇴직급여충당금 {calc['세무상_퇴직급여충당금_기말']:,} − DC전환 {dc_transferred:,}))",
             "근거": "법인세법 시행령 제44조의2④"},
            {"항목": "운용자산 기준 연금한도", "결론": f"{r['운용자산기준_연금한도']:,}원 (= 운용자산 기말잔액 {asset_closing:,} − 이미 손금산입한 부담금 {r['이미_손금산입한_부담금']:,})",
             "근거": "법인세법 시행규칙 별지 제33호서식 ⑨"},
            {"항목": "퇴직연금 손금산입범위", "결론": f"{r['퇴직연금_손금산입범위액']:,}원 (= min(추계액기준 {r['추계액기준_연금한도']:,}, 운용자산기준 {r['운용자산기준_연금한도']:,}))",
             "근거": "법인세법 시행규칙 별지 제33호서식 ⑩"},
            {"항목": "퇴직연금 결산 계상", "결론": f"{book_provision:,}원",
             "근거": "법인세법 시행령 제44조의2④"},
            {"항목": "퇴직연금 부족/초과", "결론": (f"부족 {r['퇴직연금_납입_부족']:,}원(손금산입·△유보)" if r['퇴직연금_납입_부족'] > 0 else
                                                      f"초과 {r['퇴직연금_납입_초과']:,}원(손금불산입·유보)" if r['퇴직연금_납입_초과'] > 0 else "일치"),
             "근거": "법인세법 시행령 제44조의2④·시행규칙 제24조②"},
        ])

    result_data = {"세무조정": settlements, **result}
    산식_str = (
        f"① 장부 증감: opening({opening:,}) + provision({provision:,}) + other_increase({other_increase:,}) "
        f"− paid_cash({paid_cash:,}) − paid_pension({paid_pension:,}) = closing({closing:,}) [일치]\n"
        f"② 세무상 기초 잔액 = opening − prior_disallowed" + (f" − dc(확정기여형 전환자 설정 전 충당금) = {opening:,} − {prior_disallowed:,} − {dc_transferred:,} = {세무_기초_잔액:,}" if dc_transferred > 0 else f" = {opening:,} − {prior_disallowed:,} = {세무_기초_잔액:,}") + "\n"
        f"③ 세무상 충당금 지급 상계: 지급액 {지급총액:,} − 퇴직연금충당금 상계 {연금충당금_상계액:,} = {paid_cash + 연금초과:,}원, min({paid_cash + 연금초과:,}, 세무상 잔액 {세무상_충당금_기초:,}) = {calc['퇴직급여충당금_상계']:,}원 사용\n"
        f"④ 부인액 추인: min(max(0, {paid_cash + 연금초과:,} − 세무상 잔액 {세무상_충당금_기초:,}), prior_disallowed {prior_disallowed:,}) = {부인액_추인:,}원\n"
        f"⑤ 대상 총급여 = {총급여_전체:,} − DC {dc_members:,} − 지급대상 외 {not_eligible:,} = {대상_총급여:,}원\n"
        f"⑥ 총급여 기준 한도 = {대상_총급여:,} × {급여_비율*100:.0f}% = {총급여기준_한도:,}원\n"
        f"⑦ 추계 추계액 = max(일시퇴직 {lump_sum:,}, 보험수리 {actuarial:,}) = {추계액:,}원\n"
        f"⑧ 추계액 기준 누적한도 = {추계액:,} × {적립비율*100:.0f}% + 전환금 {conversion_fund:,} = {calc['누적한도']:,}원 (세무상 설정전 잔액 차감 전)\n"
        f"⑨ 추계액을_기준으로_한도 = max(0, ⑧ {calc['누적한도']:,} − 세무상 설정전 {세무_설정전잔액_하한:,}) = {calc['추계액기준_한도']:,}원\n"
        f"⑩ 퇴직급여충당금 한도 = min(⑥ {총급여기준_한도:,}, ⑨ {calc['추계액기준_한도']:,}) = {calc['퇴직급여충당금_한도']:,}원\n"
        f"⑪ 한도초과 = max(0, provision {provision:,} − 한도 {calc['퇴직급여충당금_한도']:,}) = {한도초과액:,}원 → 손금불산입(유보)\n"
        + (f"⑫ 퇴직연금: 이미 손금산입 부담금 = {prior_deducted:,} − 연금충당금 상계액 {r['연금충당금_상계액']:,} = {r['이미_손금산입한_부담금']:,}원\n"
           f"    추계액을_기준으로 연금한도 = {추계액:,} − (기말 충당금 {calc['세무상_퇴직급여충당금_기말']:,} − DC전환 {dc_transferred:,}) = {r['추계액기준_연금한도']:,}원\n"
           f"    운용자산 기준 연금한도 = {asset_closing:,} − 이미 손금산입 {r['이미_손금산입한_부담금']:,} = {r['운용자산기준_연금한도']:,}원\n"
           f"    손금산입범위 = min({r['추계액기준_연금한도']:,}, {r['운용자산기준_연금한도']:,}) = {r['퇴직연금_손금산입범위액']:,}원\n"
           f"    부족 {r['퇴직연금_납입_부족']:,}원 → 손금산입(△유보), 초과 {r['퇴직연금_납입_초과']:,}원 → 손금불산입(유보)\n"
           f"    퇴직연금 지급 상계: {r['연금충당금_상계액']:,}원 → 퇴직연금충당금 손금불산입(유보) + 퇴직급여충당금 손금산입(△유보)\n"
           f"    퇴직연금 지급 초과분: {연금초과:,}원 → 퇴직급여충당금 직접 지급(손금산입·△유보)\n"
           if has_pension and r else "")
    )

    # ── 계산식_입력 (이름·값·설명 목록) ──
    기중지급_세무상 = paid_cash + paid_pension - 연금충당금_상계액
    계산식_입력_목록 = [
        {"이름": "장부기초", "값": opening, "설명": "장부상 퇴직급여충당금 기초잔액"},
        {"이름": "DC설정전", "값": dc_transferred, "설명": "확정기여형 전환자 설정 전 기계상 퇴직급여충당금 (pension 없으면 0)"},
        {"이름": "기초부인누계", "값": prior_disallowed, "설명": "기초 퇴직급여충당금 부인누계(유보)"},
        {"이름": "기중지급", "값": 기중지급_세무상, "설명": "기중 지급(세무상 퇴직급여충당금에서 지급한 몫: paid_cash + paid_pension − 연금충당금_상계액)"},
        {"이름": "퇴직금전환금", "값": conversion_fund, "설명": "국민연금 퇴직금전환금 기말잔액"},
        {"이름": "회사계상", "값": provision, "설명": "당기 퇴직급여충당금 회사 계상액"},
        {"이름": "장부기말", "값": closing, "설명": "장부상 퇴직급여충당금 기말잔액"},
        {"이름": "추계액_일시퇴직", "값": lump_sum, "설명": "기말 일시퇴직기준 추계액"},
        {"이름": "추계액_보험수리", "값": actuarial, "설명": "기말 보험수리기준 추계액"},
        {"이름": "추계액_적립비율", "값": 적립비율, "설명": "연도별 추계액 적립비율"},
        {"이름": "퇴직연금여부", "값": has_pension, "설명": "확정급여형 퇴직연금 유무"},
    ]
    if has_pension:
        연금_수령 = book_paid + paid_pension
        계산식_입력_목록.extend([
            {"이름": "연금충당금_기초", "값": prior_deducted, "설명": "세무상 퇴직연금충당금 기초잔액(이미 손금산입한 부담금 누계)"},
            {"이름": "연금_수령", "값": 연금_수령, "설명": "퇴직연금운용자산에서 지급 + 장부 퇴직연금충당금 상계분(book_paid + paid_pension)"},
            {"이름": "연금_회사계상", "값": book_provision, "설명": "결산에 계상한 퇴직연금충당금"},
            {"이름": "운용자산기말", "값": asset_closing, "설명": "퇴직연금운용자산 기말잔액"},
        ])
        asset_opening = int(pension.get("asset_opening", 0) or 0) if pension else 0
        deposited = int(pension.get("deposited", 0) or 0) if pension else 0
        has_asset_opening = pension.get("asset_opening") is not None if pension else False
        has_deposited = pension.get("deposited") is not None if pension else False
        if has_asset_opening:
            계산식_입력_목록.append({"이름": "운용자산기초", "값": asset_opening, "설명": "퇴직연금운용자산 기초잔액"})
            계산식_입력_목록.append({"이름": "운용자산납입", "값": asset_closing - asset_opening + 연금_수령, "설명": "운용자산 기말잔액 − 기초잔액 + 연금 수령"})
        elif has_deposited:
            계산식_입력_목록.append({"이름": "운용자산납입", "값": deposited, "설명": "당기 퇴직연금예치금 등 납입액"})
            계산식_입력_목록.append({"이름": "운용자산기초", "값": asset_closing - deposited + 연금_수령, "설명": "운용자산 기말잔액 − 납입액 + 연금 수령"})
        # 둘 다 없으면 운용자산기초·운용자산납입 미포함

    # ── 서식_표 ──
    서식_표 = {}
    if salary:
        서식_표["32_총급여"] = [{
            "계정명": "총급여",
            "총급여_인원": "",
            "총급여": 총급여_전체 - dc_members,
            "지급대상외_인원": "",
            "지급대상외": not_eligible,
            "지급대상_인원": "",
        }]

    return _ok(result_data, 근거_문자열, 계산=calc, 판단=판단_목록, 산식=산식_str,
               계산식_입력=계산식_입력_목록, 서식_표=서식_표)


# 법인세법 시행령 제106조제1항제1호: 사외유출이 분명한 경우의 귀속자별 처분
_DEEMED_DISPOSITIONS = {
    "주주": ("배당", "가목"), "대표자": ("상여", "나목"), "임원": ("상여", "나목"), "직원": ("상여", "나목"),
    "법인": ("기타사외유출", "다목"), "개인사업자": ("기타사외유출", "다목"), "기타": ("기타소득", "라목"),
    "귀속 불분명": ("상여", "단서(대표자 귀속)·나목"),
}

# 법인세법 시행령 연혁의 (시행일, 법령 일련번호). 다음 시행일 전날까지 적용한다.
# 제106조가 그대로이거나 일련번호가 같아도 시행일이 다르면 별도 판이다.
_DISPOSITION_EDITIONS = (
    (date(2014, 1, 1), "132504"),
    (date(2014, 2, 21), "151425"),
    (date(2014, 3, 24), "152393"),
    (date(2014, 7, 22), "151425"),
    (date(2014, 10, 1), "159762"),
    (date(2014, 11, 19), "163132"),
    (date(2014, 12, 31), "165890"),
    (date(2015, 2, 3), "168083"),
    (date(2015, 6, 4), "171436"),
    (date(2015, 7, 1), "172604"),
    (date(2015, 7, 21), "173078"),
    (date(2015, 10, 25), "175719"),
    (date(2015, 12, 29), "177861"),
    (date(2016, 1, 1), "168083"),
    (date(2016, 1, 25), "180007"),
    (date(2016, 2, 12), "181075"),
    (date(2016, 3, 11), "181710"),
    (date(2016, 4, 1), "181075"),
    (date(2016, 4, 29), "182833"),
    (date(2016, 6, 23), "184006"),
    (date(2016, 7, 25), "184535"),
    (date(2016, 8, 12), "185478"),
    (date(2016, 9, 1), "185919"),
    (date(2016, 9, 30), "183434"),
    (date(2016, 11, 29), "187746"),
    (date(2017, 1, 1), "181075"),
    (date(2017, 2, 3), "191521"),
    (date(2017, 2, 4), "191521"),
    (date(2017, 3, 30), "193047"),
    (date(2017, 5, 30), "193967"),
    (date(2017, 7, 26), "195494"),
    (date(2018, 2, 13), "202174"),
    (date(2018, 4, 1), "202174"),
    (date(2018, 7, 17), "204066"),
    (date(2018, 7, 31), "204153"),
    (date(2018, 11, 1), "205126"),
    (date(2019, 1, 1), "205126"),
    (date(2019, 2, 12), "207806"),
    (date(2019, 7, 1), "209115"),
    (date(2019, 9, 16), "209009"),
    (date(2020, 1, 1), "207806"),
    (date(2020, 2, 11), "214263"),
    (date(2020, 4, 1), "216465"),
    (date(2020, 7, 30), "220207"),
    (date(2020, 8, 5), "220411"),
    (date(2020, 8, 7), "220751"),
    (date(2020, 8, 12), "220797"),
    (date(2020, 8, 19), "221015"),
    (date(2020, 8, 28), "221175"),
    (date(2020, 10, 7), "222271"),
    (date(2020, 12, 10), "223717"),
    (date(2021, 1, 1), "214263"),
    (date(2021, 1, 5), "227497"),
    (date(2021, 2, 17), "229325"),
    (date(2021, 5, 4), "231967"),
    (date(2021, 7, 1), "231967"),
    (date(2021, 7, 13), "233865"),
    (date(2021, 9, 10), "234893"),
    (date(2021, 12, 30), "238549"),
    (date(2022, 1, 1), "229325"),
    (date(2022, 2, 15), "240247"),
    (date(2022, 2, 18), "240663"),
    (date(2022, 4, 14), "240247"),
    (date(2022, 8, 2), "244071"),
    (date(2022, 8, 23), "244397"),
    (date(2022, 10, 27), "245089"),
    (date(2023, 1, 1), "247531"),
    (date(2023, 1, 12), "247641"),
    (date(2023, 2, 28), "248223"),
    (date(2023, 3, 1), "248223"),
    (date(2023, 7, 1), "248223"),
    (date(2023, 7, 10), "252417"),
    (date(2023, 9, 26), "254951"),
    (date(2023, 9, 29), "255043"),
    (date(2023, 12, 14), "256415"),
    (date(2023, 12, 21), "257099"),
    (date(2024, 1, 1), "248223"),
    (date(2024, 2, 29), "260949"),
    (date(2024, 5, 17), "262405"),
    (date(2024, 7, 1), "260949"),
    (date(2024, 7, 10), "263649"),
    (date(2024, 7, 31), "264239"),
    (date(2024, 11, 12), "266373"),
    (date(2025, 1, 1), "267755"),
    (date(2025, 2, 28), "269543"),
    (date(2025, 6, 4), "269543"),
    (date(2025, 10, 1), "277607"),
    (date(2025, 11, 28), "279963"),
    (date(2026, 1, 1), "269543"),
    (date(2026, 1, 2), "280853"),
    (date(2026, 2, 27), "283635"),
    (date(2026, 10, 1), "290843"),
    (date(2026, 12, 3), "292121"),
)
# 제106조제1항제1호 다목 단서와 라목은 위 모든 판에서 같다.
_DISPOSITION_DA_PROVISO = (
    "다만, 그 분여된 이익이 내국법인 또는 외국법인의 국내사업장의 각 사업연도의 소득이나 "
    "거주자 또는 「소득세법」 제120조에 따른 비거주자의 국내사업장의 사업소득을 구성하는 경우에 한한다."
)
_DISPOSITION_RA = "귀속자가 가목 내지 다목외의 자인 경우에는 그 귀속자에 대한 기타소득"

_RECIPIENT_INCOME = {
    "내국법인": ("법인", "내국법인의 각 사업연도 소득"),
    "외국법인": ("법인", "외국법인 국내사업장의 각 사업연도 소득"),
    "거주자 개인사업자": ("개인사업자", "거주자의 사업소득"),
    "비거주자 개인사업자": ("개인사업자", "비거주자 국내사업장의 사업소득"),
    "법인": ("법인", "내국법인 또는 외국법인 국내사업장의 각 사업연도 소득"),
    "개인사업자": ("개인사업자", "거주자 또는 비거주자 국내사업장의 사업소득"),
}


def _disposition_edition(event_on):
    for effective, mst in reversed(_DISPOSITION_EDITIONS):
        if effective <= event_on:
            return effective, mst
    raise ValueError(f"원문 필요 — {event_on}에 시행 중인 법인세법 시행령 제106조제1항제1호 다목·라목을 확인하세요")


def _business_disposition(recipient, facts, amount, event_on, edition):
    kind = facts.kind or recipient
    _chk.need(kind in _RECIPIENT_INCOME, "recipient_income.kind 또는 recipient에 법인·개인사업자 구분이 필요합니다")
    category, income = _RECIPIENT_INCOME[kind]
    _chk.need(recipient in (None, category), f"recipient_income의 {kind} 구분과 recipient={recipient}가 맞지 않습니다")
    effective, mst = edition
    source = f"법인세법 시행령 제106조제1항제1호 ({effective} 시행, MST {mst})"
    out = {"귀속자": kind, "금액": amount, "사건일": event_on.isoformat(), "원문 기준일": event_on.isoformat()}
    outflow = {"처분": "기타사외유출", "근거": f"{source} 다목 단서 — {_DISPOSITION_DA_PROVISO}"}
    other = {"처분": "기타소득", "근거": f"{source} 다목 단서·라목 — {_DISPOSITION_RA}", "원천징수": "기타소득 원천징수 대상 여부 확인 필요"}
    if not amount:
        return {**out, "처분": "해당 없음", "근거": source}
    if facts.included is None:
        return {**out, "처분": "경우별", "근거": other["근거"],
                "경우별": {"소득 구성": outflow, "소득 미구성": other},
                "확인할 것": [f"분여된 이익이 {income}을 구성하는지 확인하세요"]}
    return {**out, **(outflow if facts.included else other)}


def deemed_interest_impl(movements, year_end, market_rate, charged_rate, received_interest, fiscal_start, deposits, rate_mode, borrowings, foreign_related, recipient=None, recipient_income=None) -> dict:
    """server.deemed_interest의 본문(서명·설명은 그쪽 참조)."""
    from .server import _TP_DISP, _adj, _ok, _tp_disp, _weighted_average_rate   # 순환 import 회피 — 호출 시점에 가져옴
    from datetime import date as _date
    from fractions import Fraction
    if recipient_income is not None and foreign_related:
        return {"error": "recipient_income은 법인세법상 소득처분에 사용합니다. 국외특수관계인 대여에는 국제조세조정에 관한 법률을 적용합니다"}
    if recipient is not None and foreign_related:
        return {"error": "recipient는 국내 사외유출의 귀속자입니다. 국외특수관계인 대여는 국제조세조정에 관한 법률의 소득처분을 적용합니다"}
    if received_interest is not None and charged_rate != 0.0:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["received_interest와 charged_rate를 함께 입력할 수 없음 — 둘 중 하나만 사용"]}
    mv = [(m.date, int(m.amount)) for m in movements]
    y_end = _chk.to_date("year_end", year_end)
    if recipient_income is not None:
        event_on = recipient_income.event_on or y_end
        edition = _disposition_edition(event_on)
    _chk.supported_year("year_end", year_end)
    if foreign_related:
        문제 = []
        if rate_mode == "가중평균":
            문제.append("rate_mode='가중평균' — 가중평균차입이자율은 법인세법 방식. 국외특수관계인 대여는 rate_mode='당좌선택'(국조칙 제3조제1호 간주 정상이자율) 또는 '입력'(직접 산출한 정상이자율)")
        if 문제:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": 문제}
    for d_str, _amt in mv:
        _chk.need(_chk.to_date("movements.date", d_str) <= y_end,
                  f"movements.date={d_str} — 사업연도 종료일 year_end={year_end} 뒤의 증감은 이 사업연도 적수에 넣지 않음")
    # fiscal_start 없으면 year_end의 1년 전 다음 날
    if fiscal_start is None:
        from .engine.date_basis import year_start_from_end
        fiscal_start = year_start_from_end(y_end).isoformat()
    fs = _chk.parse_named_date("fiscal_start", fiscal_start)
    _chk.need(fs <= y_end, f"fiscal_start={fiscal_start}가 year_end={year_end}보다 뒤")
    if recipient_income is not None:
        _chk.need(fs <= event_on <= y_end, f"recipient_income.event_on={event_on}은 사업연도({fs}~{y_end}) 안의 사건 날짜여야 합니다")
    _tp_era = TPE.era(fs.year) if foreign_related else None      # 국조법령은 과세연도 개시일 기준(대통령령 제31448호 부칙 제3조, 제30405호 부칙 제2조)
    _deemed_gap = False
    if foreign_related and rate_mode == "당좌선택":      # 2021년 이후 개시분도 2017.2.7. 전 자금거래분은 구 시행령 제6조⑦(대통령령 제31448호 부칙 제17조)
        _from, _rule = _date(*TPE.DEEMED_RATE_FROM), _date(*TPE.DEEMED_RULE_FROM)
        _lent = [_date.fromisoformat(d_) for d_, a_ in mv if a_ > 0]
        if any(d_ < _from for d_ in _lent):
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"rate_mode='당좌선택' — 2017.2.7. 전에 대여한 금액({min(_lent).isoformat()})이 있음. 간주 정상이자율(구 국조령 제6조제7항제2호)은 2017.2.7. 이후 자금거래분부터라"
                           "(대통령령 제27837호 부칙 제2조, 제31448호 부칙 제17조) 그 전 대여분은 채무액·만기·보증·신용을 고려해 산출한 정상이자율을 rate_mode='입력'으로 넣는다. "
                           "2017.2.7. 이후 대여분만 따로 나눠 호출하면 '당좌선택' 가능"]}
        _deemed_gap = any(_from <= d_ < _rule for d_ in _lent)
    days = (y_end - fs).days + 1
    # 개시일 전 증감은 모두 개시일 잔액으로 합산
    opening = 0
    fy_movements = []
    for d_str, amt in mv:
        d = _date.fromisoformat(d_str)
        if d < fs:
            opening += amt
        else:
            fy_movements.append((d_str, amt))
    if opening != 0:
        fy_movements.insert(0, (fiscal_start, opening))
    by_day: dict[str, int] = {}
    for d_str, amt in fy_movements:
        by_day[d_str] = by_day.get(d_str, 0) + amt
    bal = 0
    for d_str in sorted(by_day):
        bal += by_day[d_str]
        _chk.need(bal >= 0, f"{d_str} 가지급금 잔액 {bal:,}원 — 회수(−)가 그때까지의 대여 잔액보다 큼. 날짜·부호 확인(대여 +, 회수 −)")
    j = C.jeoksu(fy_movements, year_end)  # 가지급금적수(상계 전)
    # ── 가수금 상계 (deposits) ──
    gupum_jeoksu = 0
    offset_blocked_jeoksu = 0
    if deposits:
        gupum_moves = {}
        blocked_moves = {}
        for d in deposits:
            who = d.name or "동일인"
            if d.offset_blocked:
                blocked_moves.setdefault(who, []).append((d.date, int(d.amount)))
            else:
                gupum_moves.setdefault(who, []).append((d.date, int(d.amount)))
        for who, moves in gupum_moves.items():
            info = {"잔액": 0}
            for d_str, amt in moves:
                dg = _chk.to_date("deposits.date", d_str)
                if dg < fs:
                    info["잔액"] += amt
            cur = fs
            bal = info["잔액"]
            for d_str, amt in sorted(moves):
                dg = _date.fromisoformat(d_str)
                if dg < fs: continue
                if dg > y_end: break
                gupum_jeoksu += bal * (dg - cur).days
                bal += amt
                cur = dg
            gupum_jeoksu += bal * ((y_end - cur).days + 1)
        for who, moves in blocked_moves.items():
            info = {"잔액": 0}
            for d_str, amt in moves:
                dg = _chk.to_date("deposits.date", d_str)
                if dg < fs:
                    info["잔액"] += amt
            cur = fs
            bal = info["잔액"]
            for d_str, amt in sorted(moves):
                dg = _date.fromisoformat(d_str)
                if dg < fs: continue
                if dg > y_end: break
                offset_blocked_jeoksu += bal * (dg - cur).days
                bal += amt
                cur = dg
            offset_blocked_jeoksu += bal * ((y_end - cur).days + 1)
    net_jeoksu = max(0, j - gupum_jeoksu)
    # ── 이자율 결정 ──
    overdraft_split = None
    종전이율, 개정이율 = rate_rows("cit_expense.overdraft")
    _CUT = 개정이율.start
    if rate_mode == "당좌선택":
        rate_used = Fraction(K.RATE_OVERDRAFT).limit_denominator(10**7)
        note = "선택한 사업연도와 이후 2개 사업연도 적용(영 제89조③2호, 규칙 제43조②)"
        loan_tranches = None
        if fs < _CUT:
            if deposits:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": ["사업연도에 2016.3.6. 이전 기간이 있어 당좌대출이자율이 6.9%(~2016.3.6.)와 4.6%(2016.3.7.~)로 나뉨 — 가수금 상계와 함께는 계산하지 않음. "
                               "가수금을 반영한 순 잔액으로 movements를 넣거나 기간을 나눠 계산"]}
            before = [(d_, a_) for d_, a_ in fy_movements if _date.fromisoformat(d_) < _CUT]
            j_before = C.jeoksu(before, (_CUT - timedelta(days=1)).isoformat()) if before else 0
            overdraft_split = (j_before, j - j_before)
            note += "; 2016.3.6.까지 발생분은 6.9%, 2016.3.7.부터 4.6%(시행규칙 제43조②, 2016.3.7. 개정 부칙 제4조). 2016.3.7. 전에 약정한 기간부 대여금은 약정 만료일까지 6.9%(부칙 제11조) — 해당하면 rate_mode='입력'으로 따로 계산"
    elif rate_mode == "가중평균":
        market, loan_tranches = _weighted_average_rate(mv, fs, y_end, days,
                                                          borrowings or [], j, net_jeoksu, gupum_jeoksu)
        note = None
    else:
        rate_used = Fraction(market_rate).limit_denominator(10**7)
        note = None
        loan_tranches = None
    # ── 시가이자·수령이자·차액 (원 미만 절사) ──
    if rate_mode == "가중평균":
        market_exact = Fraction(market)
    elif overdraft_split is not None:
        market_exact = (Fraction(overdraft_split[0]) * Fraction(종전이율.value) + Fraction(overdraft_split[1]) * Fraction(개정이율.value)) / days
    elif received_interest is not None:
        market_exact = Fraction(net_jeoksu) * rate_used / days
    else:
        market_exact = Fraction(net_jeoksu) * rate_used / days
    if received_interest is not None:
        charged = received_interest
        diff_exact = market_exact - Fraction(charged)
        market = _trunc_won(market_exact)
    else:
        charged_exact = Fraction(net_jeoksu) * Fraction(charged_rate).limit_denominator(10**7) / days
        diff_exact = market_exact - charged_exact
        market = _trunc_won(market_exact)
        charged = _trunc_won(charged_exact)
    diff = _trunc_won(diff_exact)
    hit = diff_exact >= 300_000_000 or (market_exact > 0 and diff_exact >= market_exact * Fraction(5, 100))
    result = {"적수": net_jeoksu,
              "가지급금적수": j,
              "가수금적수": gupum_jeoksu,
              "시가이자": market,
              "수령이자": charged if received_interest is None else received_interest,
              "차액": diff if diff > 0 else 0,
              "부당행위": bool(hit),
              "익금산입": diff if hit else 0}
    if rate_mode == "가중평균" and loan_tranches:
        result["계산"] = {"대여건별": loan_tranches}
        result["대여건별"] = loan_tranches
    judge_notes = []
    if deposits:
        if offset_blocked_jeoksu > 0:
            judge_notes.append(f"상계 불가 약정 — 상계 안 함(가수금 적수 중 {offset_blocked_jeoksu:,}원 제외). 근거: 규칙 제28조②(상환기간·이자율 약정으로 상계 불가)")
        if gupum_jeoksu > 0:
            judge_notes.append(f"동일인 가지급금 적수 {j:,}원에서 가수금 적수 {gupum_jeoksu:,}원을 연간 적수 합계로 상계(영 제53조③ 후단) → 상계 후 적수 {net_jeoksu:,}원. 근거: 질의회신 법인46012-2035(1997.7.23)·법인세과-476(2010.5.25)")
        if net_jeoksu == 0 and j > 0:
            judge_notes.append("가수금 적수가 가지급금 적수보다 커서 인정이자 없음")
    if rate_mode == "당좌선택" and note:
        judge_notes.append(note)
    if rate_mode == "가중평균" and loan_tranches and deposits and gupum_jeoksu > 0 and j > 0:
        judge_notes.append("가수금 상계분은 대여 건 이자율의 가중평균으로 안분(가정)")
    basis_notes = []
    if rate_mode == "가중평균" and loan_tranches:
        basis_notes = [tx["이자율_근거"] for tx in loan_tranches if tx.get("이자율_근거")]
    all_notes = judge_notes + basis_notes
    if foreign_related:
        # 국제거래: 법인세법 제52조 적용 배제(국조법 제4조②) → 정상이자율과의 차액 전부를 익금산입(제7조), 3억·5% 기준 없음
        result["부당행위"] = False
        result["정상가격_조정"] = diff > 0
        result["익금산입"] = diff if diff > 0 else 0
        all_notes = [n for n in all_notes if "이후 2개 사업연도" not in n]
        _old = _tp_era != TPE.ERA_NEW
        if _old:
            _rate_txt = ("구 시행규칙 제2조의2의 간주 정상이자율(당좌대출이자율) — 구 시행령 제6조⑦은 제1호(채무액·만기·보증·신용을 고려한 이자율)와 제2호(간주 이자율) 중 어느 하나로 정함"
                         if rate_mode == "당좌선택" else f"입력한 이자율 {market_rate:.2%}(구 시행령 제6조⑦1호 — 채무액·만기·보증·신용을 고려해 산출했는지 확인. 이 도구는 정상이자율인지 판정하지 않음)")
            _exc = "대여금 면제(채무 면제)나 자회사 증자 참여는 국제거래라도 법인세법 제52조 대상(" + ("구 국조령 제3조의3" if _tp_era == TPE.ERA_2020 else "구 국조령 제3조의2") + ") — unfair_transaction의 transaction_type으로 판정"
        else:
            _rate_txt = ("시행규칙 제3조제1호 간주 이자율(당좌대출이자율) — 법 제8조①6호의 방법이라 비교가능 제3자 가격방법 등 제1호~제5호로 정상이자율을 산출할 수 없는 경우에만 적용(법 제8조① 단서). 산출할 수 있으면 rate_mode='입력'"
                         if rate_mode == "당좌선택" else f"입력한 이자율 {market_rate:.2%}(채무액·만기·보증·신용을 고려해 법 제8조①의 방법으로 산출했는지 확인 — 이 도구는 정상이자율인지 판정하지 않음)")
            _exc = "대여금 면제(채무 면제)나 자회사 증자 참여는 국제거래라도 법인세법 제52조 대상(국조령 제4조) — unfair_transaction의 transaction_type으로 판정"
        all_notes.insert(0, F.related_party_law(True, "일반", fs.year)["결론"] + " 정상이자율은 " + _rate_txt + ". " + _exc)
        result["판단"] = "; ".join(all_notes)
        _db, _dn = _tp_disp(fs.year)
        _주의 = [_dn, "외화 대여, 해외 자회사에서 빌리는 경우(차입)는 이 도구 범위 밖(차입은 통화별 지표금리 + 1.5%" + (", 2020년까지는 통화별 12개월 LIBOR + 1.5% — 구 시행규칙 제2조의2" if _old else "") + ")"]
        if _deemed_gap:
            _주의.append("2017.2.7.~2017.3.16. 대여분: 간주 정상이자율을 둔 구 시행령 제6조⑦2호는 2017.2.7. 시행됐지만 그 이자율을 정한 구 시행규칙 제2조의2②는 2017.3.17. 공포·시행이고 부칙(기획재정부령 제613호)에 이 항의 적용례가 없음 — "
                       "근거 없음(구 국조령·국조칙 시행본과 부칙 대조, 2026-11-15), 서면질의 필요. 이 결과는 당좌대출이자율을 적용한 값이고, 적용되지 않는다고 보면 rate_mode='입력'으로 산출한 정상이자율을 넣는다")
        return _ok(result, TPE.loan_basis(fs.year),
                   세무조정=([_adj("대여금 정상이자(국외특수관계인)", "익금산입", result["익금산입"], _TP_DISP, ("국제조세조정에 관한 법률 제7조, " if not _old else "구 국제조세조정에 관한 법률 제4조, ") + _db)] if result["익금산입"] else []),
                   주의=_주의)
    if all_notes:
        result["판단"] = "; ".join(all_notes)
    basis = "법인세법 제52조, 시행령 제88조③·제89조③, 시행규칙 제43조(이자율)"
    if recipient_income is not None:
        disposition = _business_disposition(recipient, recipient_income, result["익금산입"], event_on, edition)
        result["소득처분"] = disposition
        basis += ", " + disposition["근거"]
    elif recipient is not None:
        kind, clause = _DEEMED_DISPOSITIONS[recipient]
        amount = result["익금산입"]
        result["소득처분"] = {"귀속자": recipient, "처분": kind if amount else "해당 없음", "금액": amount,
                            "근거": f"법인세법 시행령 제89조제3항·제106조제1항제1호 {clause}", "원문 기준일": "2025-01-01"}
    return _ok(result, basis)


def business_car_expense_impl(year, upkeep, depreciation, booked_depreciation, log_kept, business_ratio, months, rental_corp, plate_ok, acquisition_cost, fy_start, fy_end, share_from_2024, registered_on, acquired_on, vehicle_type) -> dict:
    """server.business_car_expense의 본문(서명·설명은 그쪽 참조)."""
    from .server import _neg_err, _ok   # 순환 import 회피 — 호출 시점에 가져옴
    _e = _neg_err(("upkeep", upkeep, "유지비"), ("depreciation", depreciation, "세법상 감가상각비"), ("booked_depreciation", booked_depreciation, "장부상 감가상각비"))
    if _e:
        return _e
    if log_kept and business_ratio is None:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["log_kept=True(운행기록부 작성)면 business_ratio(운행기록상 업무사용비율, 소수 0~1) 필요 — 운행기록부를 쓰지 않았으면 log_kept=False"]}
    plate_applies = (acquisition_cost is None) or (acquisition_cost >= 80_000_000)
    주의, 기준 = [], None
    # ── 감가상각비 연 한도(제27조의2③): 취득·임차일과 차량 구분으로 ──
    table_year = min(year, VERIFIED_2027_TABLE_YEAR)   # 2027 사업연도: 업무사용비율 기준금액(영 제50조의2⑦)·번호판 요건은 그대로 — 2026 연도표(법인세 연도표는 늘리지 않음)
    dep_cap, 한도_기준 = None, None
    임대법인_400 = rental_corp and year >= rate_bounds("cit_year.승용차_상각한도_임대")[0]
    acq = None
    if acquired_on is not None:
        try:
            acq = date.fromisoformat(acquired_on)
        except ValueError:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"acquired_on='{acquired_on}' — YYYY-MM-DD 형식"]}
        if acq.year > year + 1:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"acquired_on={acquired_on} — {year} 사업연도가 끝난 뒤의 날짜"]}
    취득일필수 = rate_applies("cit_expense.car_requires_acquisition", year)
    if 임대법인_400:
        한도_기준 = "부동산임대업 주업 등 법인 — 연 400만원(제27조의2⑤, 취득·임차일·차량 구분과 무관)"
    elif acq is not None:
        if acq >= C.CAR_CAP_NEW_FROM and vehicle_type is None:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"acquired_on={acquired_on} — 2027.1.1. 이후 취득·임차한 업무용승용차는 감가상각비 연 한도가 전기·수소차 1,000만원, 그 밖 700만원으로 갈림"
                             "(법인세법 제27조의2③2호, 법률 제22148호). vehicle_type('전기'|'수소'|'그밖') 필요"]}
        dep_cap, 한도_기준 = C.car_depreciation_cap(acq, vehicle_type)
        if acq >= C.CAR_CAP_NEW_FROM and year == 2026:
            주의.append("2026 개시 사업연도에 2027.1.1. 이후 취득·임차한 차량 — 개정 한도를 적용했음(법률 제22148호 부칙 제1조 시행일·제7조: 시행 전 취득·임차 차량만 종전). "
                      "사업연도가 2027년까지 걸치는 경우에만 해당하므로 fy_start·fy_end를 확인")
    elif 취득일필수:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["2027 사업연도는 감가상각비 연 한도가 차량마다 다름 — 2027.1.1. 전에 취득·임차한 차량은 800만원(법률 제22148호 부칙 제7조), "
                         "그 뒤 차량은 전기·수소차 1,000만원·그 밖 700만원(법인세법 제27조의2③2호). acquired_on(취득일 또는 임차 개시일)과, 2027.1.1. 이후 차량이면 vehicle_type 필요"]}
    _cap_now = 4_000_000 if 임대법인_400 else (dep_cap if dep_cap is not None else 8_000_000)
    _산식_한도 = f"감가상각 업무사용분 연 {_cap_now // 10_000:,}만원 한도"
    _extra27 = {}
    if 한도_기준 and (취득일필수 or acq is not None):
        _extra27["감가상각한도_기준"] = 한도_기준
    if year == 2027:
        _extra27["대조"] = [
            "법인세법 제27조의2제3항·제4항·제5항 — 감가상각비(상당액)·처분손실 연 한도가 800만원에서 전기·수소차 1,000만원, 그 밖 700만원으로 바뀜(부동산임대업 주업 등 법인 400만원은 그대로). "
            "시행 전에 취득하거나 임차한 차량은 종전(부칙 제7조)"
            f"(대조: {_V27.ACTS['법인세법']} 2026.12.22. 공포, 대조일 {_V27.VERIFIED_ON_TEXT})",
            _V27.same("법인세법", "제27조의2제1항·제2항(업무사용금액)"),
            "법인세법 시행령 제50조의2 — 2027.1.1. 시행본이 대조일 현재 시행본과 같음(업무사용비율 기준금액 1,500만원·번호판 요건 그대로). "
            f"같은 조 제11항·제13항의 이월액 손금 추인·처분손실 기준 800만원은 개정 전이라 이 도구가 계산하지 않음(대조일 {_V27.VERIFIED_ON_TEXT})",
            _V27.LIMIT]
    등록_전차량 = False
    if registered_on is not None:
        try:
            reg = date.fromisoformat(registered_on)
        except ValueError:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [f"registered_on='{registered_on}' — YYYY-MM-DD 형식"]}
        if not rate_applies("cit_expense.plate_registration", reg) and plate_applies:
            plate_applies, 등록_전차량 = False, True
    elif not plate_ok and plate_applies:
        주의.append("번호판 부착 대상은 2024.1.1. 이후 등록하거나 임차한 차량(국토교통부 고시 제2023-954호 부칙 제2조) — "
                  "그 전 차량이면 registered_on을 넣어 다시 계산(그 차량은 미부착이어도 업무사용비율 그대로)")
    if not plate_ok and plate_applies and (fy_start is not None or fy_end is not None):
        from .engine import date_basis as DB
        fs, fe, _ = DB.fiscal_year(year, fy_start, fy_end)
        지출시행일 = rate_bounds("cit_expense.plate_spending")[0]
        if fe < 지출시행일:
            share = 0.0
        elif fs >= 지출시행일:
            share = 1.0
        else:
            share = share_from_2024 if share_from_2024 is not None else DB.days_overlap(fs, fe, 지출시행일, fe) / ((fe - fs).days + 1)
        기준 = {"사업연도": f"{fs.isoformat()}~{fe.isoformat()}", "번호판요건_적용분": round(share, 6),
               "안분": "share_from_2024 입력" if share_from_2024 is not None and 0 < share < 1 else ("사업연도 일수" if 0 < share < 1 else "전부" if share == 1 else "없음(2024.1.1. 전 지출)")}
        base = C.business_car(table_year, upkeep, depreciation, booked_depreciation, log_kept, business_ratio, months, rental_corp, True, dep_cap=dep_cap)
        eff = base["업무사용비율"] * (1 - share)    # 2024.1.1. 이후 지출분은 업무사용금액 0원(영 제50조의2④ 단서), 그 전 지출분은 종전 비율
        r = C.business_car(table_year, upkeep, depreciation, booked_depreciation, True, eff, months, rental_corp, True, dep_cap=dep_cap)
        r["번호판 요건"] = (f"2024.1.1. 이후 지출분 비율 {share:.4f} — 그 부분 업무사용금액 0원, 나머지는 업무사용비율 {base['업무사용비율']:.4f} 그대로(대통령령 제34266호 부칙 제7조)"
                         if 0 < share < 1 else ("사업연도 전체가 2024.1.1. 이후 지출 — 업무사용금액 0원" if share == 1 else "2024.1.1. 전 지출분만 — 번호판 요건 적용 안 함"))
        return _ok(r, "법인세법 제27조의2, 시행령 제50조의2④ 단서, 대통령령 제34266호 부칙 제7조", 산식="업무사용비율 = 종전 비율 × (1 − 2024.1.1. 이후 지출분 비율), " + _산식_한도, 기준=기준,
                   **({"주의": 주의} if 주의 else {}), **_extra27)
    if not plate_ok and plate_applies and year == 2023:
        주의.append("번호판 요건은 2024.1.1. 이후 지출분부터(대통령령 제34266호 부칙 제7조) — 2023 개시 사업연도를 역년으로 보고 적용하지 않았음. 사업연도가 2024년까지 걸치면 fy_start·fy_end를 넣는다")
    r = C.business_car(table_year, upkeep, depreciation, booked_depreciation, log_kept, business_ratio, months, rental_corp, plate_ok or not plate_applies, dep_cap=dep_cap)
    if not plate_ok and 등록_전차량:
        r["번호판 요건"] = (f"등록·임차일 {registered_on} — 2024.1.1. 전 차량이라 법인업무용 번호판 부착 대상 아님(국토교통부 고시 제2023-954호 부칙 제2조: "
                         "시행일 이후 등록·대여 자동차부터 적용, 그 전 차량은 교체할 수 있음) — 미부착이어도 업무사용비율 그대로 적용. "
                         "고시 부칙을 세법 요건(영 제50조의2④ 단서)에 그대로 잇는 것은 해석이므로 세무 대리인 확인 권장")
    elif not plate_ok and not plate_applies:
        r["번호판 요건"] = (f"취득가액 {acquisition_cost:,}원 < 80,000,000원 → 법인업무용 번호판 부착 대상 아님 — 미부착이어도 업무사용비율 그대로 적용. "
                         "8천만원 기준은 국토교통부 운영 기준(2023.11.2. 고시 개정 행정예고 보도자료 '차량가액 8천만원 이상', 2024.4. 참고자료 '임차기간 합산 1년 이상'): "
                         "법인세법 시행규칙 제27조의2②가 넘기는 「자동차 등록번호판 등의 기준에 관한 고시」 본문에는 금액이 없음")
    elif not plate_ok and acquisition_cost is None:
        r["번호판 요건"] = "취득가액을 주지 않아 번호판 요건 대상으로 보고 업무사용금액 0원 적용 — 8천만원 미만 차량이면 acquisition_cost를 넣어 다시 계산"
    return _ok(r, "법인세법 제27조의2, 시행령 제50조의2", 산식="미작성 시 업무사용비율 = min(1, 기준금액 ÷ 총비용), " + _산식_한도, **({"주의": 주의} if 주의 else {}), **_extra27)


def donation_limit_impl(year, base_income, special, general, carried_loss, special_carry, general_carry, sme, social_enterprise, fy_start, fy_end, filing_date) -> dict:
    """server.donation_limit의 본문(서명·설명은 그쪽 참조)."""
    from .server import _LATE_NOTE, _late_due, _ok   # 순환 import 회피 — 호출 시점에 가져옴
    from .engine import date_basis as DB
    # 2027 사업연도: 제24조제2항제2호·제3항제2호 한도 계산식과 제5항·제6항이 그대로 — 2026 연도표 값으로 계산(법인세 연도표는 늘리지 않음)
    table_year = min(year, VERIFIED_2027_TABLE_YEAR)
    over = {}
    주의, 기준 = [], None
    if fy_start is not None or fy_end is not None or filing_date is not None:
        fs, fe, _ = DB.fiscal_year(year, fy_start, fy_end)
        filed, est = DB.filing_day(fe, filing_date)
        over["carry_first"] = rate_applies("cit_expense.donation_carry_filed", filed)
        if not rate_applies("cit_expense.social_by_opening_year", year):  # 30%는 개시 사업연도(21217 부칙§3) — 연도표 그대로
            row = select_rate("cit_expense.donation_social_filed", filed)
            over["social_ratio"] = row.value if row else 0   # 법률 16008 부칙§4①, 0 = 종전 10%
        기준 = {"사업연도": f"{fs.isoformat()}~{fe.isoformat()}", "신고일": filed.isoformat() + (" (신고기한 추정)" if est else ""),
               "이월분_먼저": over["carry_first"]}
        if "social_ratio" in over and social_enterprise:
            기준["사회적기업_비율"] = over["social_ratio"] or None
        _due = _late_due(fe, filing_date)
        if _due is not None:
            over_d = dict(over, carry_first=rate_applies("cit_expense.donation_carry_due", _due))
            if "social_ratio" in over:
                row = select_rate("cit_expense.donation_social_due", _due)
                over_d["social_ratio"] = row.value if row else 0
            _matters = (over_d["carry_first"] != over["carry_first"] and (special_carry or general_carry)) or \
                       (social_enterprise and over_d.get("social_ratio") != over.get("social_ratio"))
            if _matters:
                _alt = C.donation(base_income, carried_loss, special, general, special_carry, general_carry, sme, social_enterprise, year=table_year, **over_d)
                주의.append(_LATE_NOTE.format(filed=filed.isoformat(), due=_due.isoformat(), key="신고기한기준_결과")
                          + " (법률 제16833호 부칙 제4조·제16008호 부칙 제4조제1항)")
                over["_alt"] = {"이월분_먼저": over_d["carry_first"], **({"사회적기업_비율": over_d.get("social_ratio") or None} if social_enterprise else {}), "결과": _alt}
    else:
        if year in (2018, 2019) and (special_carry or general_carry):
            주의.append("이월분 먼저 공제는 2020.1.1. 이후 신고분부터(법률 제16833호 부칙 제4조) — 역년 사업연도로 보고 판정. 사업연도가 역년과 다르면 fy_start·fy_end 또는 filing_date를 넣는다")
        if year in (2017, 2018) and social_enterprise:
            주의.append("사회적기업 20%는 2019.1.1. 이후 신고분부터(법률 제16008호 부칙 제4조①) — 역년 사업연도로 보고 판정. 사업연도가 역년과 다르면 fy_start·fy_end 또는 filing_date를 넣는다")
    _alt_d = over.pop("_alt", None)
    r = C.donation(base_income, carried_loss, special, general, special_carry, general_carry, sme, social_enterprise, year=table_year, **over)
    extra = {k: v for k, v in (("기준", 기준), ("주의", 주의)) if v}
    if _alt_d:
        extra["신고기한기준_결과"] = _alt_d
    if year == 2027:
        extra["대조"] = [
            "법인세법 제24조제2항제2호·제3항제2호(손금산입한도액 계산식)·제5항·제6항 — 2027.1.1. 시행본이 2026 시행본과 같음. "
            "제2항제1호마목에 국립소방병원 추가(부칙 제5조: 시행 이후 과세표준을 신고하는 경우부터) — 기부금 구분은 입력값"
            f"(대조: {_V27.ACTS['법인세법']} 2026.12.22. 공포, 대조일 {_V27.VERIFIED_ON_TEXT})", _V27.LIMIT]
    return _ok(r, "법인세법 제24조" + (", 법률 제16833호 부칙 제4조·제16008호 부칙 제4조(신고일 기준)" if 기준 else ""),
               산식="특례 = (기준소득 − 결손금) × 50%, 일반 = (기준소득 − 결손금 − 특례 손금산입) × 10%(사회적기업: 2019.1.1. 이후 신고분 20%, 2026 개시 사업연도부터 30%)", **extra)


def missing_receipt_disallowance_impl(year, items, fy_start, fy_end) -> dict:
    """server.missing_receipt_disallowance의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok   # 순환 import 회피 — 호출 시점에 가져옴
    from .engine import date_basis as DB
    receipt_change = rate_rows("cit_expense.receipt")[1].start
    span = (year == receipt_change.year - 1)
    if fy_start is not None or fy_end is not None:
        fs, fe, _ = DB.fiscal_year(year, fy_start, fy_end)
        span = DB.spans(fs, fe, receipt_change)
    lo = vocab.rule_on("기업업무추진비_적격증빙미수취", DB.ymd(receipt_change - timedelta(days=1)))["기준"]
    hi = vocab.rule_on("기업업무추진비_적격증빙미수취", DB.ymd(receipt_change))["기준"]
    yr = vocab.rule("기업업무추진비_적격증빙미수취", min(year, VERIFIED_2027_TABLE_YEAR))["기준"]
    대조한_연말 = DB.ymd(date(VERIFIED_2027_TABLE_YEAR, 12, 31))
    total, 미정, 밖 = 0, [], []
    _fs, _fe, _ = DB.fiscal_year(year, fy_start, fy_end)
    for n, i in enumerate(items):
        if i.spent_on:
            d = _chk.to_date(f"items[{n}].spent_on", i.spent_on)
            _chk.supported_year(f"items[{n}].spent_on", i.spent_on, 2027)     # 기준금액 표 밖 지출일은 계산하지 않음(0.59.1). 2027: 영 제41조제1항이 그대로라 2026 표
            if not (_fs <= d <= _fe):
                밖.append(f"items[{n}].spent_on {d.isoformat()}")
            std = vocab.rule_on("기업업무추진비_적격증빙미수취", min(DB.ymd(d), 대조한_연말))["기준"]
        else:
            std = yr
            if span and not i.congratulatory and not i.qualified and lo["일반"] < int(i.amount) <= hi["일반"]:
                미정.append(n)
        base = std["경조금"] if i.congratulatory else std["일반"]
        if not i.qualified and int(i.amount) > base:
            total += int(i.amount)
    extra = {}
    if 미정:
        extra["주의"] = [f"items {미정} — 기준금액이 2021.1.1. 이후 지출분부터 {lo['일반']:,}원 → {hi['일반']:,}원(대통령령 제31443호 부칙 제9조)이라 지출일에 따라 결론이 갈림. "
                       f"사업연도 표({year})로 판정했음 — spent_on(지출일)을 넣는다"]
    if 밖:
        extra.setdefault("주의", []).append(f"{', '.join(밖)} — 지출일이 사업연도({_fs.isoformat()}~{_fe.isoformat()}) 밖. 기준금액은 지출일로 골라 계산했음 — "
                                            "그 사업연도의 기업업무추진비가 맞는지, 지출일을 잘못 넣지 않았는지 확인")
    return _ok({"손금불산입": total}, "법인세법 제25조②, 시행령 제41조①" + (", 대통령령 제31443호 부칙 제9조(지출일 기준)" if any(i.spent_on for i in items) else ""), **extra)


def dividend_received_deduction_impl(year, investees, interest_paid, interest_excluded, total_assets_jeoksu, fy_start, fy_end, company_type, holding_legacy_election) -> dict:
    """server.dividend_received_deduction의 본문(서명·설명은 그쪽 참조)."""
    r = C.dividend_received_deduction(
        year=year, investees=investees, interest_paid=interest_paid,
        interest_excluded=interest_excluded, total_assets_jeoksu=total_assets_jeoksu,
        fy_start=fy_start, fy_end=fy_end, company_type=company_type,
        holding_legacy_election=holding_legacy_election,
    )
    if "error" in r:
        return r
    result_data = r.pop("결과")
    calc_data = r.pop("계산")
    판단_data = r.pop("판단")
    근거_data = r.pop("근거")

    # ── 계산식 단계 (SPEC_export_workbook_f) ──────────────────────────────
    A = calc_data["차입금이자"]  # max(0, interest_paid - interest_excluded)
    total_assets = calc_data["자산총액_적수"]  # total_assets_jeoksu if A > 0 else None

    # 원본 입력값(지급이자, 제외이자)을 계산식_입력에 추가 → 차입금이자는 단계로 계산
    계산식_입력 = [
        {"이름": "지급이자", "값": interest_paid, "설명": f"지급이자(원금 상환액 포함) = {interest_paid:,}원"},
        {"이름": "제외이자", "값": interest_excluded, "설명": f"차감 제외 이자 = {interest_excluded:,}원 (법 제18조의2①2호)"},
        {"이름": "자산총액적수", "값": total_assets if total_assets else 0, "설명": f"자산총계 적수(원·일) = {total_assets:,}" if total_assets else "자산총계 적수 없음 (차입금이자 0)"},
    ]

    # 입력 investees에서 book_value_jeoksu 등 추가 정보 추출 (결과에는 없는 값)
    inv_input_map = {inv.get("name"): inv for inv in investees}

    계산식 = []
    # 차입금이자 단계 (A > 0이든 0이든 같은 식)
    계산식.append({
        "이름": "차입금이자",
        "식": "MAX(0,지급이자-제외이자)",
        "값": A,
        "설명": f"차감 대상 지급이자 = MAX(0, 지급이자 − 제외이자) = MAX(0, {interest_paid:,} − {interest_excluded:,}) = {A:,}원 (법 제18조의2①2호)",
    })
    대상액_합 = 0
    차감액_합 = 0

    for idx, inv_result in enumerate(result_data.get("피출자법인별", []), 1):
        name = inv_result.get("이름", f"피출자법인{idx}")
        대상액 = inv_result.get("익금불산입_대상액", 0)
        차감액 = inv_result.get("차감액", 0)
        대상배당금 = inv_result.get("대상_배당금", 0)
        익금불산입률 = inv_result.get("익금불산입률", 0)
        수입배당금액 = inv_result.get("수입배당금액", 0)
        제외배당금 = inv_result.get("제외_배당금", 0)

        # 입력에서 book_value_jeoksu 가져오기
        inv_input = inv_input_map.get(name, {})
        장부가액적수 = inv_input.get("book_value_jeoksu", 0)

        대상액_합 += 대상액
        차감액_합 += 차감액

        계산식_입력.extend([
            {"이름": f"수입배당금액{idx}", "값": 수입배당금액, "설명": f"{name} 수입배당금액 = {수입배당금액:,}원"},
            {"이름": f"제외배당금{idx}", "값": 제외배당금, "설명": f"{name} 3개월 이내 취득 주식 배당 제외분 = {제외배당금:,}원 (법 제18조의2②)" if 제외배당금 else f"{name} 3개월 이내 취득분 없음"},
            {"이름": f"익금불산입률{idx}", "값": 익금불산입률, "설명": f"{name} 적용 익금불산입률 = {익금불산입률} (출자비율·상장 여부·연도 기준, 법 제18조의2①)"},
            {"이름": f"장부가액적수{idx}", "값": 장부가액적수, "설명": f"{name} 익금불산입 대상 주식 장부가액 적수 = {장부가액적수:,}원·일 (법 제18조의2①2호·영 제17조의2③)"},
        ])

        # 대상배당금{idx}는 단계 (값이 0이어도 같은 식)
        계산식.append({
            "이름": f"대상배당금{idx}",
            "식": f"수입배당금액{idx}-제외배당금{idx}",
            "값": 대상배당금,
            "설명": f"{name} 익금불산입 대상 배당 = 수입배당금액 − 제외배당금 = {수입배당금액:,} − {제외배당금:,} = {대상배당금:,}원",
        })
        계산식.append({
            "이름": f"대상액{idx}",
            "식": f"ROUNDDOWN(대상배당금{idx}*익금불산입률{idx},0)",
            "값": 대상액,
            "설명": f"{name} 대상액 = 대상배당금 × 익금불산입률 = {대상배당금:,} × {익금불산입률} = {대상액:,}원",
        })
        # 차감액{idx}: 차입금이자 0이어도 같은 식 (MAX(1, 자산총액적수)로 0 나누기 방지)
        계산식.append({
            "이름": f"차감액{idx}",
            "식": f"ROUNDDOWN(차입금이자*장부가액적수{idx}*익금불산입률{idx}/MAX(1,자산총액적수),0)",
            "값": 차감액,
            "설명": f"{name} 차감액 = ROUNDDOWN(차입금이자 × 장부가액적수 × 익금불산입률 ÷ MAX(1, 자산총액적수), 0) = {A:,} × {장부가액적수:,} × {익금불산입률} ÷ {max(1, total_assets) if total_assets else 1:,} = {차감액:,}원",
        })

    # 익금불산입액 식 구성
    n = len(result_data.get('피출자법인별', []))
    if n > 1:
        대상액_parts = "+".join([f"대상액{i}" for i in range(1, n + 1)])
        차감액_parts = "+".join([f"차감액{i}" for i in range(1, n + 1)])
        익금불산입액_식 = f"MAX(0,{대상액_parts}-({차감액_parts}))"
    else:
        익금불산입액_식 = "MAX(0,대상액1-차감액1)"

    계산식.append({
        "이름": "익금불산입액",
        "식": 익금불산입액_식,
        "값": result_data["익금불산입액"],
        "설명": f"익금불산입액 = max(0, Σ대상액 − Σ차감액) = max(0, {대상액_합:,} − {차감액_합:,}) = {result_data['익금불산입액']:,}원 (법 제18조의2①)",
    })

    return {"결과": result_data, "계산": calc_data, "판단": 판단_data,
            "근거": 근거_data,
            "계산식_입력": 계산식_입력, "계산식": 계산식}


def corporate_deemed_rent_income_impl(year, rentals, financial_income, rate, debt_over_2x, rental_main_business) -> dict:
    """server.corporate_deemed_rent_income의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok, _rate_norm   # 순환 import 회피 — 호출 시점에 가져옴
    import calendar as _cal
    rate = _rate_norm(rate)
    year_days = 366 if _cal.isleap(year) else 365
    applies = debt_over_2x and rental_main_business
    from_table = rate is None and applies
    if rate is None and applies:
        rate = C.CORP_DEEMED_RENT_RATE.get(year)
        if rate is None:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"rate: {year} 사업연도에 쓸 정기예금이자율(조세특례제한법 시행규칙 제59조제4항 → 법인세법 시행규칙 제6조)이 아직 정해지지 않아 계산하지 않음 — "
                             "법인세법 시행규칙 제6조는 2027.1.1. 시행본에서도 2026 시행본과 같은 연 1천분의 31이지만(조회일 2026-12-26), "
                             "이 이율은 시행규칙 개정으로 바뀌어 왔고 원문으로 본 2020·2021·2023·2024·2025년 개정 규칙의 부칙이 '그 해 1월 1일 이후 개시하는 사업연도'부터 적용했으므로(연도표 2016~2026: 1.2~3.5%) 2027년에 개시하는 사업연도의 이율로 확정되지 않았고 지난해 이율로 대신하지 않음. 개정이 공포되면(또는 개정 없이 유지되면) korean-tax-mcp "
                             "law_article(law_name='법인세법 시행규칙', article='제6조', as_of=해당일)과 그 부칙 적용례로 확인해 rate에 넣으면 계산"]}

    if not applies:
        return _ok({"간주익금": 0, "세무조정": []},
                   "조세특례제한법 제138조①",
                   계산={"보증금적수": 0, "건설비상당액적수": 0, "제외_주택보증금": 0},
                   판단=[{"항목": "적용요건", "결론": "적용 대상 아님 — 차입금 과다·부동산임대 주업 법인만 (조특법 제138조①)", "근거": "조특법 제138조①"}],
                   산식=f"적용요건 미충족(부채과다={debt_over_2x}, 주업={rental_main_business}) → 간주익금 0")

    보증금적수 = 0
    건설비상당액적수 = 0
    제외_주택보증금 = 0
    판단 = []

    for r in rentals:
        구분 = r.get("구분", "")
        보증금 = int(r.get("보증금", 0) or 0)
        건설비 = int(r.get("건설비", 0) or 0)
        _임대면적비율_raw = r.get("임대면적비율")
        if _임대면적비율_raw is None:
            임대면적비율 = 1
        else:
            임대면적비율 = _rate_norm(_임대면적비율_raw)
        일수 = int(r.get("일수", 0) or year_days)
        if 구분 == "주택":
            제외_주택보증금 += 보증금
            판단.append({"항목": f"{구분} 보증금 {보증금:,}원",
                         "결론": "제외 — 주택(부수토지 포함) 임대보증금은 간주익금 대상 아님 (조특법 제138조① 괄호)",
                         "근거": "조특법 제138조①"})
        elif 구분 == "비주택":
            보증금적수 += 보증금 * 일수
            건설비상당액적수 += 건설비 * 임대면적비율 * 일수
            판단.append({"항목": f"{구분} 보증금 {보증금:,}원 · 건설비 {건설비:,}원 · 비율 {임대면적비율} · 일수 {일수}",
                         "결론": f"적용 — 보증금적수 {보증금*일수:,}원, 건설비상당액적수 {건설비*임대면적비율*일수:,}원",
                         "근거": "조특법 제138조①, 조특령 제132조"})
        else:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"rentals: 구분='{구분}'은(는) 허용값 아님 — '주택'|'비주택'"]}

    net_jeoksu = max(0, 보증금적수 - 건설비상당액적수)
    간주익금 = _trunc_won(max(0, _exact(net_jeoksu) / year_days * _exact(rate) - financial_income))
    세무조정 = []
    if 간주익금 > 0:
        세무조정.append({"구분": "임대보증금 간주익금", "조정": "익금산입", "금액": 간주익금, "소득처분": "기타사외유출"})

    return _ok({"간주익금": 간주익금, "세무조정": 세무조정},
               "조세특례제한법 제138조①②, 시행령 제132조",
               계산={"보증금적수": 보증금적수, "건설비상당액적수": 건설비상당액적수, "제외_주택보증금": 제외_주택보증금},
               판단=판단,
               산식=f"max(0, ({보증금적수:,} − {건설비상당액적수:,}) ÷ {year_days} × {rate} − {financial_income:,}) = {간주익금:,}원",
               **({"주의": [C.CORP_DEEMED_RENT_MIDYEAR[year]]} if from_table and year in C.CORP_DEEMED_RENT_MIDYEAR else {}))


def liquidation_income_impl(assets_realized, liabilities_paid, capital, surplus, yubo, carryforward_loss, capitalized_surplus_2y, refund_tax) -> dict:
    """server.liquidation_income의 본문(서명·설명은 그쪽 참조)."""
    from .server import _neg_err, _ok, _rows   # 순환 import 회피 — 호출 시점에 가져옴
    _e = _neg_err(*([("assets_realized", assets_realized, "환가 총액")] if not isinstance(assets_realized, list) else
                    [(f"assets_realized[{_i}].금액", _x.get("금액"), "자산 환가액") for _i, _x in _rows(assets_realized)]))
    if _e:
        return _e
    # 환가 총액
    if isinstance(assets_realized, list):
        환가총액 = sum(int(a.get("금액", 0) or 0) for a in assets_realized)
    else:
        환가총액 = int(assets_realized) if assets_realized else 0

    잔여재산가액 = 환가총액 - liabilities_paid

    # 2년 이내 자본전입 잉여금 조정: 전입하지 않은 것으로 봄
    자본금 = capital - int(capitalized_surplus_2y)
    잉여금 = int(surplus) + int(yubo) + int(capitalized_surplus_2y)

    판단 = []
    if int(capitalized_surplus_2y) > 0:
        판단.append({"항목": "2년 이내 자본전입 잉여금", "결론": f"{int(capitalized_surplus_2y):,}원 — 전입하지 않은 것으로 봄: 자본금 {capital:,}→{자본금:,}원, 잉여금 +{int(capitalized_surplus_2y):,}원 (법 제79조⑤)",
                     "근거": "법인세법 제79조⑤"})

    # 이월결손금 상계
    상계액 = min(int(carryforward_loss), 잉여금)
    잉여금_after = 잉여금 - 상계액
    if 상계액 > 0:
        판단.append({"항목": "이월결손금 상계", "결론": f"min({int(carryforward_loss):,}원, 잉여금 {잉여금:,}원) = {상계액:,}원 상계, 잔여 잉여금 {잉여금_after:,}원 (법 제79조④)",
                     "근거": "법인세법 제79조④"})
    elif int(carryforward_loss) > 잉여금:
        판단.append({"항목": "이월결손금", "결론": f"이월결손금 {int(carryforward_loss):,}원 > 잉여금 {잉여금:,}원 → 초과분 없는 것으로 봄 (법 제79조④)",
                     "근거": "법인세법 제79조④"})

    자기자본총액 = 자본금 + 잉여금_after + int(refund_tax)
    청산소득금액 = 잔여재산가액 - 자기자본총액

    if 청산소득금액 <= 0:
        판단.append({"항목": "청산소득금액", "결론": "청산소득 없음", "근거": "법인세법 제79조"})

    return _ok({"청산소득금액": int(청산소득금액)},
               "법인세법 제79조",
               계산={"잔여재산가액": 잔여재산가액, "자기자본총액": 자기자본총액,
                     "결손금_상계": 상계액, "자본금": 자본금, "잉여금": 잉여금_after},
               판단=판단,
               산식=f"잔여재산가액 {잔여재산가액:,} − 자기자본총액 {자기자본총액:,} = {청산소득금액:,}원")


def minimum_tax_adjustment_impl(year, sme, grace_year, months, *, net_income, income_add, income_deduct, reserve, special_depreciation, donation_excess, donation_carryover, loss_carryforward, nontaxable, nontaxable_mt, exclusion_mt, income_deduction, income_deduction_mt, reductions, credits, exclusion_order, fy_start, fy_end, filing_date) -> dict:
    """server.minimum_tax_adjustment의 본문(서명·설명은 그쪽 참조)."""
    from .server import _LATE_NOTE, _late_due, _ok, _rate_year   # 순환 import 회피 — 호출 시점에 가져옴
    reductions = reductions or []
    credits = credits or []
    exclusion_order = exclusion_order or []
    carry10, 기준, 주의_기준, carry10_due = None, None, [], None
    if fy_start is not None or fy_end is not None or filing_date is not None:
        from .engine import date_basis as DB
        _fs, _fe, _ = DB.fiscal_year(year, fy_start, fy_end)
        _filed, _est = DB.filing_day(_fe, filing_date)
        carry10 = rate_applies("cit_expense.credit_carry_filed", _filed)  # 조특법 법률 제17759호 부칙 제35조: 2021.1.1. 이후 신고분부터 10년
        _due = _late_due(_fe, filing_date)
        if _due is not None:
            due_rule = rate_applies("cit_expense.credit_carry_due", _due)
            if due_rule != carry10:
                carry10_due = due_rule
        기준 = {"사업연도": f"{_fs.isoformat()}~{_fe.isoformat()}", "신고일": _filed.isoformat() + (" (신고기한 추정)" if _est else ""),
               "이월공제기간_10년": carry10}
    elif year in (2019, 2020) and any((c or {}).get("carryforward") for c in credits if isinstance(c, dict)):
        주의_기준.append("미공제 세액 이월공제기간 10년은 2021.1.1. 이후 신고분부터(법률 제17759호 부칙 제35조) — 역년 사업연도로 보고 2020 사업연도부터 적용했음. "
                     "사업연도가 역년과 다르면 fy_start·fy_end 또는 filing_date를 넣는다")
    r = min_tax_adjust(
        year=year, sme=sme, grace_year=grace_year, months=months,
        net_income=net_income, income_add=income_add, income_deduct=income_deduct,
        reserve=reserve, special_depreciation=special_depreciation,
        donation_excess=donation_excess, donation_carryover=donation_carryover,
        loss_carryforward=loss_carryforward, nontaxable=nontaxable, nontaxable_mt=nontaxable_mt,
        exclusion_mt=exclusion_mt, income_deduction=income_deduction, income_deduction_mt=income_deduction_mt,
        reductions=reductions, credits=credits, exclusion_order=exclusion_order, carry10=carry10,
    )
    if "error" in r:
        return r
    calc_inputs = [
        {"이름": "당기순이익", "값": net_income, "설명": "101 결산서상 당기순이익"},
        {"이름": "익금산입", "값": income_add, "설명": "102 익금산입"},
        {"이름": "손금산입", "값": income_deduct, "설명": "103 손금산입(익금불산입 포함)"},
        {"이름": "준비금", "값": reserve, "설명": "105 최저한세 적용대상 준비금"},
        {"이름": "특별상각", "값": special_depreciation, "설명": "106 특별상각 및 특례자산 감가상각비"},
        {"이름": "기부금한도초과", "값": donation_excess, "설명": "108 기부금 한도초과액"},
        {"이름": "기부금이월손금산입", "값": donation_carryover, "설명": "109 기부금 한도초과 이월액 손금산입"},
        {"이름": "이월결손금", "값": loss_carryforward, "설명": "111 이월결손금"},
        {"이름": "비과세소득", "값": nontaxable, "설명": "112 비과세소득"},
        {"이름": "최저한세대상_비과세", "값": nontaxable_mt, "설명": "113 그중 최저한세 적용대상"},
        {"이름": "최저한세대상_익금불산입손금산입", "값": exclusion_mt, "설명": "114 최저한세 적용대상 익금불산입·손금산입"},
        {"이름": "소득공제", "값": income_deduction, "설명": "116 소득공제"},
        {"이름": "최저한세대상_소득공제", "값": income_deduction_mt, "설명": "117 그중 최저한세 적용대상"},
        {"이름": "유예연차", "값": grace_year, "설명": "127 중소기업 유예기간 종료 후 연차"},
    ]
    산식 = ""
    if r["최저한세_미달"]:
        산식 = f"감면후세액 {r['감면후세액']:,}원 < 최저한세 {r['최저한세']:,}원 → 미달 {r['최저한세'] - r['감면후세액']:,}원, 조정 후 차감세액 {r['차감세액']:,}원"
    else:
        산식 = f"감면후세액 {r['감면후세액']:,}원 ≥ 최저한세 {r['최저한세']:,}원 → 최저한세 적용 없음"
    판단목록 = []
    if r["최저한세_미달"]:
        판단목록.append({"항목": "최저한세",
                          "결론": f"미달 {r['최저한세'] - r['감면후세액']:,}원",
                          "근거": "조세특례제한법 제132조①"})
    else:
        판단목록.append({"항목": "최저한세",
                          "결론": "미달 없음",
                          "근거": "조세특례제한법 제132조①"})
    감면전_산출세액 = r.get("감면전_산출세액", 0)
    if 감면전_산출세액 < r["최저한세"]:
        r1 = C.YEAR[_rate_year(year)]["세율"][0][1]
        m1 = C.YEAR[_rate_year(year)]["최저한세"]["일반"][0][1]
        if not sme and grace_year == 0 and r1 < m1:
            이유 = (f" {year} 사업연도 법인세율(과세표준 2억원 이하 {r1:.0%})이 "
                    f"최저한세율(100억원 이하 {m1:.0%})보다 낮기 때문"
                    f"(2023~2025 사업연도 개시분 9%, 2022 이전·2026 이후 10%).")
        else:
            이유 = " 최저한세율이 해당 과세표준 구간의 법인세율보다 높기 때문."
        판단목록.append({"항목": "최저한세가 산출세액보다 큼",
                          "결론": (f"감면 전 과세표준 {r['과세표준']['최저한세']:,}원의 산출세액 {감면전_산출세액:,}원이 "
                                   f"최저한세 {r['최저한세']:,}원보다 적음 — 감면 등을 모두 배제해도 최저한세에 못 미치며, "
                                   f"조세특례제한법 제132조①은 미달 부분만큼 감면 등을 배제하는 규정이므로 납부할 세액은 "
                                   f"감면 등을 모두 배제한 산출세액 {감면전_산출세액:,}원."
                                   f"{이유}"),
                          "근거": ("법인세법 제55조①(2022.12.31. 법률 제19193호 개정, 2023.1.1.~2025.12.31. 개시 사업연도 2억원 이하 9%; "
                                   "2025.12.23. 개정, 2026.1.1. 이후 개시 사업연도 10%), 조세특례제한법 제132조①")})
    if r["배제_내역"] or exclusion_order:
        if exclusion_order:
            판단목록.append({"항목": "배제 순서",
                              "결론": "납세의무자 선택 순서",
                              "근거": "시행령 제126조제5항(경정 때 순서) — 신고 때는 납세의무자 선택"})
        else:
            판단목록.append({"항목": "배제 순서",
                              "결론": "법정 순서(손금산입·익금불산입 → 세액공제 → 감면 → 소득공제·비과세)",
                              "근거": "시행령 제126조제5항"})
    if r["조정"] and any(v for k, v in r["조정감"].items() if k in ("준비금", "특별상각", "익금불산입손금산입", "비과세", "소득공제")):
        for bn in r["배제_내역"]:
            if bn["코드"] in ("105", "106", "114", "113", "117"):
                판단목록.append({"항목": "세무조정",
                                  "결론": f"{bn['코드']} {bn['구분']} {bn['배제액']:,}원 {bn['처리']}",
                                  "근거": "조세특례제한법 제132조①2호"})
    if r["조정"] and any(v for k, v in r["조정감"].items() if k == "세액공제"):
        총이월 = sum(x["금액"] for x in r["이월_미공제"])
        _new10 = rate_applies("cit_minimum.credit_carry", year) if carry10 is None else carry10
        if 총이월 > 0:
            판단목록.append({"항목": "이월공제",
                              "결론": (f"{총이월:,}원 다음 사업연도부터 10년 이월" if _new10 else
                                       f"{총이월:,}원 다음 사업연도부터 이월 — 당시 규정 5년(창업 중소기업 제5조 7년·제10조 10년). "
                                       "2015 사업연도 이후 발생분은 2020.12.29. 개정으로 10년(2021.1.1. 전에 종전 기간이 지난 세액은 제외)"),
                              "근거": "조세특례제한법 제144조①" + ("" if _new10 else "(2020.12.29. 개정 전), 법률 제17759호 부칙 제35조·제51조, 서면-2022-법인-1779")})
    if r["최저한세_적용제외"]["감면세액"] + r["최저한세_적용제외"]["세액공제"] > r["차감세액"]:
        판단목록.append({"항목": "적용제외 공제감면",
                          "결론": "산출세액을 넘음 — 법인세법 제59조 순서·이월공제 확인 필요",
                          "근거": "법인세법 제59조"})
    extra = {k: v for k, v in (("기준", 기준), ("주의", 주의_기준)) if v}
    if 기준 is not None and carry10_due is not None:
        _alt = min_tax_adjust(
            year=year, sme=sme, grace_year=grace_year, months=months,
            net_income=net_income, income_add=income_add, income_deduct=income_deduct,
            reserve=reserve, special_depreciation=special_depreciation,
            donation_excess=donation_excess, donation_carryover=donation_carryover,
            loss_carryforward=loss_carryforward, nontaxable=nontaxable, nontaxable_mt=nontaxable_mt,
            exclusion_mt=exclusion_mt, income_deduction=income_deduction, income_deduction_mt=income_deduction_mt,
            reductions=reductions, credits=credits, exclusion_order=exclusion_order, carry10=carry10_due)
        extra.setdefault("주의", []).append(_LATE_NOTE.format(filed=_filed.isoformat(), due=_due.isoformat(), key="신고기한기준_결과")
                                          + f" — 이월공제기간 10년: 신고일 기준 {carry10}, 신고기한 기준 {carry10_due}(법률 제17759호 부칙 제35조)")
        extra["신고기한기준_결과"] = {"이월공제기간_10년": carry10_due,
                                    **({k: _alt[k] for k in ("최저한세", "감면후세액", "차감세액", "최저한세_미달") if k in _alt} if "error" not in _alt else {"error": _alt["error"]})}
    return _ok(r, "조세특례제한법 제132조①·제144조, 시행령 제126조⑤, 법인세법 시행규칙 별지 제4호·제8호서식(갑)",
               계산={"산식": 산식}, 판단=판단목록, 계산식_입력=calc_inputs, **extra)


def foreign_subsidiary_dividend_impl(received_on, ownership_ratio, held_months, dividend, foreign_withholding, subsidiary_tax, subsidiary_income, hybrid, cfc_low_tax, resource_development, cfc_no_retained_earnings, borrowing_interest, subsidiary_book_value_daily_sum, total_assets_daily_sum, in_kind_restructuring) -> dict:
    """server.foreign_subsidiary_dividend의 본문(서명·설명은 그쪽 참조)."""
    from .server import _adj, _ok   # 순환 import 회피 — 호출 시점에 가져옴
    try:
        _chk.supported_year("received_on", received_on)
    except ValueError as e:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(e)]}
    r = C.foreign_subsidiary_dividend({
        "received_on": received_on,
        "ownership_ratio": ownership_ratio,
        "held_months": held_months,
        "dividend": dividend,
        "foreign_withholding": foreign_withholding,
        "subsidiary_tax": subsidiary_tax,
        "subsidiary_income": subsidiary_income,
        "hybrid": hybrid,
        "cfc_low_tax": cfc_low_tax,
        "resource_development": resource_development,
        "cfc_no_retained_earnings": cfc_no_retained_earnings,
        "borrowing_interest": borrowing_interest,
        "subsidiary_book_value_daily_sum": subsidiary_book_value_daily_sum,
        "total_assets_daily_sum": total_assets_daily_sum,
        "in_kind_restructuring": in_kind_restructuring,
    })
    if "error" in r:
        return r
    res = r["결과"]
    세무조정 = [a for a in (
        _adj("외국자회사 수입배당금", "익금불산입", res.get("익금불산입액") or 0, "기타",
             "조세특례제한법 제23조의2·법인세법 제18조의4①" if "제23조의2" in r["근거"] else "법인세법 제18조의4" + ("⑤" if in_kind_restructuring and res.get("제도") == "익금불산입" else "①")),
        _adj("외국자회사 배당 관련 외국법인세액", "손금불산입", res.get("외국세_손금불산입") or 0, "기타사외유출", "법인세법 제21조1호"),
        _adj("간접외국납부세액 익금산입(Gross-up)", "익금산입", res.get("Gross_up_익금산입") or 0, "기타사외유출", "법인세법 제15조②2호·제57조④")) if a["금액"]]
    return _ok(res, r["근거"], 판단=r.get("판단", []), 세무조정=세무조정, 서식=r.get("서식", ""),
               주의=["세무조정의 외국법인세액 손금불산입은 그 세액을 결산에서 비용으로 계상한 경우의 조정 — 비용으로 계상하지 않았으면 넣지 않음"] + list(r.get("주의") or []))


def cfc_deemed_dividend_impl(year, pretax_incomes, taxes_paid, ownership_chains, ownership_with_related_ratio, related_party, months, fy_end, distributable, fixed_facility_active_business, holding_company_exemption, listed_industry, listed_industry_share, listed_industry_related_share, same_country_unrelated_sales_share, passive_main_business, passive_income, passive_excluded_dividends, total_revenue, current_year_income, filing_date) -> dict:
    """server.cfc_deemed_dividend의 본문(서명·설명은 그쪽 참조)."""
    from .server import _adj, _ok   # 순환 import 회피 — 호출 시점에 가져옴
    r = CF.cfc_deemed_dividend(
        year=year, pretax_incomes=pretax_incomes, taxes_paid=taxes_paid,
        ownership_chains=ownership_chains,
        ownership_with_related_ratio=ownership_with_related_ratio,
        related_party=related_party, months=months, fy_end=fy_end,
        distributable=distributable,
        fixed_facility_active_business=fixed_facility_active_business,
        holding_company_exemption=holding_company_exemption,
        listed_industry=listed_industry,
        listed_industry_share=listed_industry_share,
        listed_industry_related_share=listed_industry_related_share,
        same_country_unrelated_sales_share=same_country_unrelated_sales_share,
        passive_main_business=passive_main_business,
        passive_income=passive_income, passive_excluded_dividends=passive_excluded_dividends,
        total_revenue=total_revenue,
        current_year_income=current_year_income, filing_date=filing_date,
    )
    if "error" in r:
        return r
    res = r["결과"]
    # 서식 틀용 값 — 국조30갑은 배당간주를 적용한 경우에만(틀 when), 국조31갑·을·병·32갑·을(판정 명세서)은 판정 결과와 무관하게
    import math as _math
    from fractions import Fraction as _Fr
    _own = sum(_math.prod(_Fr(str(v)) for v in ch) for ch in ownership_chains)
    _direct = sum(_math.prod(_Fr(str(v)) for v in ch) for ch in ownership_chains if len(ch) == 1)
    _d = {k: int((distributable or {}).get(k) or 0) for k in CF._DIST_KEYS}
    _passive = res.get("적용방식") == "수동소득"
    if res.get("배당간주_적용"):
        res["주식보유비율"] = float(_own)
        res["배당간주금액_전부"] = 0 if _passive else res["배당간주금액"]
        res["배당간주금액_수동"] = res["배당간주금액"] if _passive else 0
    _ratio = ((int(passive_income or 0) - int(passive_excluded_dividends or 0)) / int(total_revenue)) if (_passive and total_revenue) else 0
    # 판정 명세서(국조31갑·을·병, 32을) 확인 값 — 새 키(기존 키 값은 그대로)
    _inc = [max(0, int(v)) for v in pretax_incomes]
    _판정비율 = _Fr(str(ownership_with_related_ratio)) if ownership_with_related_ratio is not None else _own
    res["판정보유비율"] = float(_판정비율)
    res["조정후세전이익_합계"] = sum(_inc)
    res["납부세액_합계"] = sum(int(v) for v in taxes_paid)
    res["실제부담세율"] = (res["납부세액_합계"] / res["조정후세전이익_합계"]) if res["조정후세전이익_합계"] > 0 else None
    res["수동소득비율"] = ((int(passive_income) - int(passive_excluded_dividends or 0)) / int(total_revenue)
                      if passive_income is not None and total_revenue else None)
    _half = _Fr(1, 2)
    _업종 = (listed_industry is not None and listed_industry_share is not None and listed_industry_related_share is not None
            and _Fr(str(listed_industry_share)) > _half and _Fr(str(listed_industry_related_share)) > _half
            and not (listed_industry == "도매업" and same_country_unrelated_sales_share is not None
                     and _Fr(str(same_country_unrelated_sales_share)) > _half))
    _수동기준 = (2 if res["수동소득비율"] is None else 1 if _Fr(int(passive_income) - int(passive_excluded_dividends or 0)) > _Fr(int(total_revenue)) * _Fr(5, 100) else 0)
    _31 = [("직접보유비율", float(_direct)), ("간접보유비율", float(_own - _direct)), ("판정보유비율", float(_판정비율)),
           ("특수관계인비율입력", 0 if ownership_with_related_ratio is None else 1), ("연수", len(pretax_incomes)),
           ("저세율기준", res["기준세율_만분율"] / 10000), ("개정기준", 1 if res.get("저세율_개정기준_적용") else 0), ("고정시설", 1 if fixed_facility_active_business else 0),
           ("업종기준", (1 if _업종 else 0) if fixed_facility_active_business else 2),
           ("주된사업기준", (1 if passive_main_business else 0) if fixed_facility_active_business else 2),
           ("수동소득기준", _수동기준 if fixed_facility_active_business else 2), ("해외지주회사", 1 if holding_company_exemption else 0)]
    _31 += [(f"세전이익_{i + 1}", int(v)) for i, v in enumerate(pretax_incomes)]
    _31 += [(f"납부세액_{i + 1}", int(v)) for i, v in enumerate(taxes_paid)]
    _31 += [(n, v) for n, v in (("업종명", listed_industry), ("업종비율", listed_industry_share), ("특수관계거래비율", listed_industry_related_share),
                                ("비특수관계매출비율", same_country_unrelated_sales_share), ("수동소득", passive_income),
                                ("수동소득배제배당", passive_excluded_dividends if passive_income is not None else None),
                                ("총수입금액", total_revenue)) if v is not None]
    r["계산식_입력"] = [{"이름": n, "값": v} for n, v in (
        ("사업연도", year), ("처분전이익잉여금", _d["unappropriated_retained_earnings"]), ("적용제외유보소득", _d["pre_cfc_earnings_undistributed"]),
        ("배당금", _d["dividends"]), ("상여금등", _d["bonuses_and_outflows"]), ("의무적립금", _d["mandatory_reserves"]),
        ("기과세간주배당잔여액", _d["previously_taxed_undistributed"]), ("미실현평가이익", _d["unrealized_stock_gains"]),
        ("월할2억원", 200_000_000 * months // 12), ("수동소득방식", 1 if _passive else 0), ("수동소득비율", _ratio), ("주식보유비율", float(_own)),
        *_31)]
    세무조정, 주의 = [], list(r.get("주의", []))
    if res.get("배당간주_적용") and res.get("배당간주금액"):
        _cfc_b = ("구 국제조세조정에 관한 법률 제17조①·제19조①" if year <= 2019 else "구 국제조세조정에 관한 법률 제18조①·제19조" if year == 2020
                  else "국제조세조정에 관한 법률 제27조①·제31조")
        세무조정.append(_adj("특정외국법인 배당간주금액", "익금산입", res["배당간주금액"], "유보", _cfc_b + ", 법인세법 시행령 제106조①2호"))
        주의.append("세무조정의 유보: 배당간주금액은 사외로 나간 금액이 아니어서 법인세법 시행령 제106조①2호(사외에 유출되지 않은 금액)에 따라 유보로 둠 — 이 처분을 직접 다룬 해석례는 근거 없음(국세법령정보시스템 해석·판례 검색 '특정외국법인 배당간주 유보 소득처분' 등, 2026-11-14·11-15), 서면질의 필요. 가까운 회신: 국업46017-76(2000.2.10., 요지 — 실제 배당 전 주식을 매각해도 이미 과세된 간주배당분은 세무조정 없이 비망계정으로 관리). "
                  "실제 배당을 받는 해에 그 금액을 익금불산입(국조법 제32조① — cfc_actual_dividend). 익금에 넣는 사업연도는 특정외국법인 사업연도 종료일의 다음 날부터 60일이 되는 날이 속하는 사업연도(제31조)")
    extra = {"계산식_입력": r["계산식_입력"]} if r.get("계산식_입력") else {}
    return _ok(res, r["근거"], 세무조정=세무조정, 주의=주의, 단계별_계산=r.get("단계별_계산", []), **extra)
