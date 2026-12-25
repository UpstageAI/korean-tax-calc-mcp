"""겸영사업자 공통매입세액 안분·정산(common_input_tax) 본문 — server.py에서 분리. 도구 등록(스키마·docstring·_guard)은 server.py의 얇은 래퍼가 맡는다."""
import re
from datetime import date
from fractions import Fraction

from .engine.exact import floor_won as _floor_won, trunc_won as _trunc_won
from . import vocab
from .engine import calc_vat as V, inputs as _chk, verified2027 as _V27
from .engine.exact import exact as _exact


def _settlement_row(s):
    """정산 1건(영 제82조, 별지 제22호 ⑮~⑲). 반환 (행, 문제). 금액은 분수로 계산해 끝수를 버림."""
    허용 = {"항목", "총공통매입세액", "면적", "공급가액", "면세비율", "기불공제", "이미공제세액"}
    if not isinstance(s, dict):
        return None, "항목은 객체여야 함"
    모름 = sorted(set(s) - 허용)
    if 모름:
        return None, f"모르는 키 {모름} — 허용 키: {sorted(허용)}"
    if s.get("총공통매입세액") is None:
        return None, "총공통매입세액 필요"
    총 = int(s["총공통매입세액"])
    기준 = [k for k in ("면적", "공급가액", "면세비율") if s.get(k) is not None]
    if len(기준) != 1:
        return None, "확정 비율은 면적·공급가액·면세비율 중 하나만 입력"
    if 기준[0] == "면세비율":
        비율 = Fraction(str(s["면세비율"]))
        근거 = "제82조"
    else:
        값 = s[기준[0]]
        if not isinstance(값, dict) or 값.get("과세") is None or 값.get("면세") is None:
            return None, f"{기준[0]}은 {{과세, 면세}}로 입력"
        면세, 과세 = Fraction(str(값["면세"])), Fraction(str(값["과세"]))
        if 면세 < 0 or 과세 < 0 or 면세 + 과세 == 0:
            return None, f"{기준[0]} 합계가 0이거나 음수"
        비율 = 면세 / (면세 + 과세)
        근거 = "제82조 2호" if 기준[0] == "면적" else "제82조 1호"
    if not 0 <= 비율 <= 1:
        return None, "면세비율은 0~1"
    if (s.get("기불공제") is None) == (s.get("이미공제세액") is None):
        return None, "기불공제(⑱)와 이미공제세액 중 하나만 입력"
    기불공제 = int(s["기불공제"]) if s.get("기불공제") is not None else 총 - int(s["이미공제세액"])
    총액 = _trunc_won(총, 비율)
    return {"항목": s.get("항목") or "공통매입세액", "총공통매입세액": 총, "확정비율": float(비율), "불공제총액": 총액,
            "기불공제": 기불공제, "가산또는공제": 총액 - 기불공제, "근거": 근거}, None


def common_input_tax_impl(year, period, filing, supplies, new_business, prior_nondeductible, prior_period_supplies, common_asset_sales, ledger, prior_common_input_tax, settlements) -> dict:
    """server.common_input_tax의 본문(서명·설명은 그쪽 참조)."""

    # 기간 유효성 검사
    if period not in ("1기", "2기"):
        return {"error": f"period='{period}' 은(는) 지원하지 않음 — '1기' 또는 '2기'여야 함"}

    # 정산(영 제82조): 입력을 먼저 검증한다
    if settlements and filing != "확정":
        return {"error": "입력 확인 필요 — 공통매입세액 정산은 확정신고 때 함(부가가치세법 시행령 제82조). filing='확정'으로 입력하세요"}
    정산_행 = []
    for s in settlements or []:
        행, 문제 = _settlement_row(s)
        if 문제:
            return {"error": f"입력 확인 필요 — 정산 항목: {문제}"}
        정산_행.append(행)

    # 빈 원장 거부
    if not ledger and not 정산_행:
        return {"error": "입력 확인 필요 — 원장 항목이 없음",
                "허용값": {"사용처": ["과세", "면세", "공통", "실지귀속", "불공제"]}}

    # 공급가액 검증
    예정 = supplies.get("예정")
    확정 = supplies.get("확정")
    if (예정 is None or 예정.get("taxable") is None or 예정.get("exempt") is None) and \
       (확정 is None or 확정.get("taxable") is None or 확정.get("exempt") is None) and not 정산_행:
        return {"error": "공급가액 입력 필요 — 예정·확정 중 하나는 과세·면세 공급가액을 모두 입력해야 함"}

    # 어휘에서 기준값 읽기
    안분_규칙 = vocab.rule("공통매입세액_안분", year)
    공급_규칙 = vocab.rule("공통사용재화_공급", year)

    면세비율미만_기준 = 안분_규칙["전액공제_면세비율미만"]
    공통매입세액_상한 = 안분_규칙["전액공제_면세비율미만_공통매입세액상한"]
    공통매입세액_전액기준 = 안분_규칙["전액공제_공통매입세액미만"]

    직전면세비율미만_기준 = 공급_규칙["전액과세_직전면세비율미만"]
    직전면세비율미만_상한 = 공급_규칙["전액과세_직전면세비율미만_공급가액상한"]
    공급가액_전액기준 = 공급_규칙["전액과세_공급가액미만"]

    # 공급가액 파싱
    def _get_supplies(s):
        if s is None:
            return 0, 0
        return int(s.get("taxable", 0)), int(s.get("exempt", 0))

    예정_과세, 예정_면세 = _get_supplies(예정)
    확정_과세, 확정_면세 = _get_supplies(확정)

    # ── 원장형 입력 처리 ──
    taxable_only = 0
    taxable_only_nondeductible = 0
    exempt_only = 0
    attributed = []
    common_예정 = 0
    common_확정 = 0

    판단_목록 = []
    산식_목록 = []

    _ledger_허용키 = {"항목", "매입세액", "매입가액", "사용처", "과세비율", "횟수", "면적", "신축건물"}

    for item in ledger:
        # ledger 키 끝의 물음표 제거 (모델이 매입세액 물음표를 그대로 입력한 경우 대응)
        item = {k[:-1] if k.endswith("?") else k: v for k, v in item.items()}

        항목명 = item.get("항목", "")
        매입세액 = item.get("매입세액", None)
        매입가액 = item.get("매입가액", None)
        사용처 = item.get("사용처", "")
        과세비율 = item.get("과세비율", None)
        횟수 = item.get("횟수", None)
        면적 = item.get("면적", None)

        # 모르는 키 검사
        모르는키 = sorted(set(item.keys()) - _ledger_허용키)
        if 모르는키:
            return {"error": f"입력 확인 필요 — 계산하지 않음",
                    "문제": [f"항목 '{항목명}': 모르는 키 {모르는키} — 허용 키: {_ledger_허용키}"],
                    "모르는 키": 모르는키, "허용 키": sorted(_ledger_허용키)}

        if 매입세액 is not None:
            금액 = int(매입세액)
        elif 매입가액 is not None:
            금액 = int(매입가액) * 10 // 100
        else:
            return {"error": f"입력 확인 필요 — 항목 '{항목명}': 매입세액 또는 매입가액 필요"}

        if 사용처 == "과세":
            taxable_only += 금액
        elif 사용처 == "면세":
            exempt_only += 금액
        elif 사용처 == "불공제":
            taxable_only += 금액                      # 과세사업분이지만 제39조로 불공제 — 기존 필드 의미(taxable_only 중 불공제분)에 맞춰 둘 다에 더해 순효과 0
            taxable_only_nondeductible += 금액
        elif 사용처 == "공통":
            신축 = item.get("신축건물", False)
            if 신축 and 면적 is not None:
                과세 = 면적.get("과세", 0)
                총면적 = 과세 + 면적.get("면세", 0)
                if 총면적 == 0:
                    return {"error": f"입력 확인 필요 — 항목 '{항목명}': 신축건물인데 면적 합계 0"}
                비율 = 과세 / 총면적
                attributed.append({"input_tax": 금액, "taxable_ratio": 비율})
                판단_목록.append({"항목": f"{항목명}", "결론": f"건물 신축·취득 겸용 예정 → 예정사용면적비율 {비율:.4f} 우선 적용 (영 제81조④ 단서)", "근거": "부가가치세법 시행령 제81조④"})
                산식_목록.append(f"{항목명}: 건물 신축·취득 겸용 예정 → 예정사용면적비율 {비율:.4f} = {과세}/{총면적} 우선 적용, 공제 = {금액:,} × {비율:.4f} = {int(금액 * 비율):,}원 (영 제81조④ 단서)")
            elif 신축 and 면적 is None:
                return {"error": f"입력 확인 필요 — 항목 '{항목명}': 신축건물인데 면적 없음"}
            else:
                if filing == "확정":
                    common_확정 += 금액
                else:
                    common_예정 += 금액
        elif 사용처 == "실지귀속":
            if 과세비율 is not None:
                비율 = float(과세비율)
            elif 횟수 is not None:
                과세 = 횟수.get("과세", 0)
                면세 = 횟수.get("면세", 0)
                합계 = 과세 + 면세
                if 합계 == 0:
                    return {"error": f"입력 확인 필요 — 항목 '{항목명}': 실지귀속 횟수 합계 0"}
                비율 = 과세 / 합계
            elif 면적 is not None:
                과세 = 면적.get("과세", 0)
                총면적 = 과세 + 면적.get("면세", 0)
                if 총면적 == 0:
                    return {"error": f"입력 확인 필요 — 항목 '{항목명}': 실지귀속 면적 합계 0"}
                비율 = 과세 / 총면적
            else:
                return {"error": f"입력 확인 필요 — 항목 '{항목명}': 실지귀속인데 과세비율·횟수·면적 없음"}

            attributed.append({"input_tax": 금액, "taxable_ratio": 비율})
        else:
            return {"error": f"입력 확인 필요 — 항목 '{항목명}': 사용처='{사용처}' 은(는) 지원하지 않음 — '과세'|'면세'|'공통'|'실지귀속'|'불공제'"}

    if prior_common_input_tax is not None:
        common_예정 = int(prior_common_input_tax)

    # ── 1. 면세비율 계산 ──
    # 예정신고: 예정 기간 비율
    if filing == "예정":
        총예정 = 예정_과세 + 예정_면세
        if 총예정 == 0:
            return {"error": "예정신고 기간 공급가액이 없음 — 안분 불가"}
        면세비율_예정 = 예정_면세 / 총예정
        면세비율_과세기간 = 면세비율_예정  # 예정신고는 과세기간 개념 없음
    else:  # 확정
        총예정 = 예정_과세 + 예정_면세
        총확정 = 확정_과세 + 확정_면세
        총과세기간 = 총예정 + 총확정
        if 총과세기간 == 0 and (not 정산_행 or common_예정 + common_확정 > 0):
            return {"error": "확정신고 과세기간 전체 공급가액이 없음 — 안분 불가"}
        면세비율_과세기간 = (예정_면세 + 확정_면세) / 총과세기간 if 총과세기간 else 0.0
        if 총예정 > 0:
            면세비율_예정 = 예정_면세 / 총예정
        else:
            면세비율_예정 = 0.0  # 예정 공급 없음

    # ── 2. 공통매입세액 계산 ──

    불공제_예정 = 0
    불공제_확정 = 0
    if filing == "예정":
        # 예정신고: 공제 = common.예정 × (1 − 예정 면세비율)
        공통매입세액_합계 = common_예정
        불공제_예정 = _floor_won(common_예정, 예정_면세, div=총예정)
        공통매입세액_공제 = common_예정 - 불공제_예정
        판단_목록.append({"항목": "공통매입세액 예정 공제", "결론": f"안분 공제 {공통매입세액_공제:,}원 (불공제 {불공제_예정:,}원 = {common_예정:,} × {면세비율_예정:.4f})",
                          "근거": "부가가치세법 시행령 제81조①"})
        산식_목록.append(f"불공제 = 공통매입세액 × 면세비율 = {common_예정:,} × {면세비율_예정:.4f} = {불공제_예정:,}원 (영 제81조①)")
        산식_목록.append(f"공제 = {common_예정:,} − {불공제_예정:,} = {공통매입세액_공제:,}원")
    else:  # 확정
        공통매입세액_합계 = common_예정 + common_확정
        불공제_과세기간합계 = 0
        불공제_예정반영 = 0
        불공제_확정 = 0

        # 전액 공제 예외 판단 (영 제81조②) — new_business는 공통사용재화 매입세액에 적용, 공통매입세액은 정산 대상
        if 공통매입세액_합계 == 0 and 정산_행:
            공통매입세액_공제 = 0  # 정산만 하는 신고
        elif 공통매입세액_합계 < 공통매입세액_전액기준:
            공통매입세액_공제 = 공통매입세액_합계
            판단_목록.append({"항목": "공통매입세액 확정 공제", "결론": f"전액 공제(공통매입세액 합계 {공통매입세액_합계:,}원 < {공통매입세액_전액기준:,}원, 영 제81조②2호)",
                              "근거": "부가가치세법 시행령 제81조②2호"})
            산식_목록.append(f"공통매입세액 합계 {공통매입세액_합계:,}원 < {공통매입세액_전액기준:,}원 → 전액 공제 (영 제81조②2호)")
        elif 면세비율_과세기간 < 면세비율미만_기준 and 공통매입세액_합계 < 공통매입세액_상한:
            공통매입세액_공제 = 공통매입세액_합계
            판단_목록.append({"항목": "공통매입세액 확정 공제", "결론": f"전액 공제(면세비율 {면세비율_과세기간:.1%} < 5%, 공통매입세액 합계 {공통매입세액_합계:,}원 < 500만원, 영 제81조②1호)",
                              "근거": "부가가치세법 시행령 제81조②1호"})
            산식_목록.append(f"면세비율 {면세비율_과세기간:.1%} < 5% & 공통매입세액 합계 {공통매입세액_합계:,}원 < 500만원 → 전액 공제 (영 제81조②1호)")
        else:
            # 정산 계산 (영 제82조)
            불공제_과세기간합계 = _floor_won(공통매입세액_합계, 예정_면세 + 확정_면세, div=총과세기간) if 총과세기간 else 0

            # 불공제_예정반영: prior_nondeductible이 있으면 그대로, 없으면 예정 기간 비율로 계산
            if prior_nondeductible is not None:
                불공제_예정반영 = prior_nondeductible
            else:
                # 예정 기간 비율로 계산 = common.예정 × 예정 면세비율
                불공제_예정반영 = _floor_won(common_예정, 예정_면세, div=총예정) if common_예정 > 0 and 총예정 else 0

            불공제_확정 = 불공제_과세기간합계 - 불공제_예정반영
            공통매입세액_공제 = common_확정 - 불공제_확정

            판단_목록.append({"항목": "공통매입세액 확정 정산", "결론": (
                f"과세기간 합계 {공통매입세액_합계:,}원, 면세비율 {면세비율_과세기간:.4f}, "
                f"불공제 총액 {불공제_과세기간합계:,}원, 기불공제 {불공제_예정반영:,}원, "
                f"확정 불공제 {불공제_확정:,}원, 확정 공제 {공통매입세액_공제:,}원"
                ),
                "근거": "부가가치세법 시행령 제81조①·제82조"})

            산식_목록.append(f"공통매입세액 과세기간 합계 = {common_예정:,} + {common_확정:,} = {공통매입세액_합계:,}원")
            산식_목록.append(f"불공제 총액 = {공통매입세액_합계:,} × {면세비율_과세기간:.4f} = {불공제_과세기간합계:,}원 (영 제81조①)")
            산식_목록.append(f"기불공제 = {불공제_예정반영:,}원 (예정신고 때 불공제)")
            산식_목록.append(f"확정 불공제 = {불공제_과세기간합계:,} − {불공제_예정반영:,} = {불공제_확정:,}원 (영 제82조)")
            산식_목록.append(f"공통매입세액 공제 = {common_확정:,} − {불공제_확정:,} = {공통매입세액_공제:,}원")

    # ── 3. 실지귀속 공제 ──
    실지귀속_공제 = 0
    for attr in attributed:
        attr_tax = int(attr.get("input_tax", 0))
        attr_ratio = float(attr.get("taxable_ratio", 1.0))
        실지귀속_공제 += _floor_won(attr_tax, attr_ratio)
    if attributed:
        산식_목록.append(f"실지귀속 공제 = Σ(input_tax × taxable_ratio) = {실지귀속_공제:,}원")

    # ── 4. 공통사용재화 공급 계산 ──
    공통사용재화_공급_과세표준 = 0
    공통사용재화_매입세액_공제 = 0
    추가_매출세액 = 0
    현재_과세기간 = f"{year}-{period[0]}"  # "2026-1" 또는 "2026-2"
    공통사용재화_주의 = []  # acquired_period 관련 주의 메시지

    if common_asset_sales:
        직전_과세 = int((prior_period_supplies or {}).get("taxable", 0))
        직전_면세 = int((prior_period_supplies or {}).get("exempt", 0))
        직전_총계 = 직전_과세 + 직전_면세
        직전_과세비율 = 직전_과세 / 직전_총계 if 직전_총계 > 0 else 0.0
        직전_면세비율 = 직전_면세 / 직전_총계 if 직전_총계 > 0 else 0.0

        for sale in common_asset_sales:
            sale_price = int(sale.get("sale_price", 0))
            sale_input_tax = int(sale.get("input_tax", 0))
            acquired_period = sale.get("acquired_period")  # 선택: 'YYYY-1' 또는 'YYYY-2'

            # 전액 과세표준 여부 판단 (영 제63조③)
            if new_business:
                # ③3호: 신규 사업은 전액 과세표준
                과세표준 = sale_price
                판단_목록.append({"항목": f"공통사용재화 공급(공급가액 {sale_price:,}원)", "결론": f"전액 과세표준(신규 사업, 영 제63조③3호)",
                                  "근거": "부가가치세법 시행령 제63조③3호"})
                산식_목록.append(f"신규 사업 → 공급가액 {sale_price:,}원 전액 과세표준 (영 제63조③3호)")
            elif sale_price < 공급가액_전액기준:
                # ③2호: 공급가액 50만 원 미만 전액
                과세표준 = sale_price
                판단_목록.append({"항목": f"공통사용재화 공급(공급가액 {sale_price:,}원)", "결론": f"전액 과세표준(50만원 미만, 영 제63조③2호)",
                                  "근거": "부가가치세법 시행령 제63조③2호"})
                산식_목록.append(f"공급가액 {sale_price:,}원 < 50만원 → 전액 과세표준 (영 제63조③2호)")
            elif 직전_총계 > 0 and 직전_면세비율 < 직전면세비율미만_기준 and sale_price < 직전면세비율미만_상한:
                # ③1호: 직전 면세비율 5% 미만이고 5천만 원 미만
                과세표준 = sale_price
                판단_목록.append({"항목": f"공통사용재화 공급(공급가액 {sale_price:,}원)", "결론": f"전액 과세표준(직전 면세비율 {직전_면세비율:.1%} < 5%, 5천만원 미만, 영 제63조③1호)",
                                  "근거": "부가가치세법 시행령 제63조③1호"})
                산식_목록.append(f"직전 면세비율 {직전_면세비율:.1%} < 5% & 공급가액 {sale_price:,}원 < 5천만원 → 전액 과세표준 (영 제63조③1호)")
            elif prior_period_supplies is not None and 직전_총계 > 0:
                # 직전 과세기간 과세비율로 안분
                과세표준 = _floor_won(sale_price, 직전_과세, div=직전_총계)
                판단_목록.append({"항목": f"공통사용재화 공급(공급가액 {sale_price:,}원)", "결론": f"과세표준 {과세표준:,}원 = {sale_price:,} × 직전 과세비율 {직전_과세비율:.4f}",
                                  "근거": "부가가치세법 시행령 제63조①"})
                산식_목록.append(f"과세표준 = {sale_price:,} × 직전 과세비율 {직전_과세비율:.4f} = {과세표준:,}원 (영 제63조①)")
            else:
                return {"error": f"공통사용재화 공급가액 {sale_price:,}원 — 신규 사업이 아니고 직전 과세기간 자료가 없음 → 안분 불가"}

            공통사용재화_공급_과세표준 += 과세표준
            추가_매출세액 += 과세표준 // 10

            # 그 재화의 매입세액 공제 판단
            if new_business:
                # ③3호 적용 재화: 매입세액 전액 공제 (영 제81조②3호)
                공통사용재화_매입세액_공제 += sale_input_tax
                판단_목록.append({"항목": f"공통사용재화 매입세액(입력세액 {sale_input_tax:,}원)", "결론": f"전액 공제(신규 사업 재화, 영 제81조②3호)",
                                  "근거": "부가가치세법 시행령 제81조②3호"})
                산식_목록.append(f"신규 사업 재화 매입세액 {sale_input_tax:,}원 전액 공제 (영 제81조②3호)")
            else:
                # acquired_period 확인: 공급받은 과세기간과 공급한 과세기간이 같을 때만 안분 공제 (규칙 제54조③)
                if acquired_period is not None:
                    if acquired_period != 현재_과세기간:
                        # 공급받은 과세기간이 다르면 이미 그 과세기간에 안분했으므로 이번 공제 0
                        공통사용재화_매입세액_공제 += 0
                        판단_목록.append({"항목": f"공통사용재화 매입세액(입력세액 {sale_input_tax:,}원, 공급받은 과세기간 {acquired_period})",
                                          "결론": f"공급받은 과세기간에 이미 안분 — 이번 공제 없음(시행규칙 제54조③)",
                                          "근거": "부가가치세법 시행규칙 제54조③"})
                        산식_목록.append(f"공통사용재화 매입세액 {sale_input_tax:,}원: 공급받은 과세기간 {acquired_period} ≠ 이번 과세기간 {현재_과세기간} → 공제 0 (규칙 제54조③)")
                    else:
                        # 같은 과세기간: 직전 과세기간 비율로 안분 공제
                        if prior_period_supplies is not None and 직전_총계 > 0:
                            공제액 = _floor_won(sale_input_tax, 직전_과세, div=직전_총계)
                            공통사용재화_매입세액_공제 += 공제액
                            판단_목록.append({"항목": f"공통사용재화 매입세액(입력세액 {sale_input_tax:,}원)", "결론": f"공통사용재화 매입세액 {sale_input_tax:,}원 × 직전 과세비율 {직전_과세비율:.4f} = {공제액:,}원 공제 (시행규칙 제54조③)",
                                              "근거": "부가가치세법 시행규칙 제54조③"})
                            산식_목록.append(f"공통사용재화 매입세액 {sale_input_tax:,}원 × 직전 과세비율 {직전_과세비율:.4f} = {공제액:,}원 공제 (규칙 제54조③)")
                else:
                    # acquired_period 없음: 직전 과세기간 비율로 안분 공제하되 주의 표시
                    if prior_period_supplies is not None and 직전_총계 > 0:
                        공제액 = _floor_won(sale_input_tax, 직전_과세, div=직전_총계)
                        공통사용재화_매입세액_공제 += 공제액
                        판단_목록.append({"항목": f"공통사용재화 매입세액(입력세액 {sale_input_tax:,}원)", "결론": f"공통사용재화 매입세액 {sale_input_tax:,}원 × 직전 과세비율 {직전_과세비율:.4f} = {공제액:,}원 공제 (시행규칙 제54조③)",
                                          "근거": "부가가치세법 시행규칙 제54조③"})
                        산식_목록.append(f"공통사용재화 매입세액 {sale_input_tax:,}원 × 직전 과세비율 {직전_과세비율:.4f} = {공제액:,}원 공제 (규칙 제54조③)")
                    # 주의: acquired_period가 없으면 공급받은 과세기간 확인 필요
                    공통사용재화_주의.append("공급받은 과세기간과 공급한 과세기간이 같을 때만 안분 공제(규칙 제54조③) — acquired_period로 확인")

    # ── 5. 공제매입세액 합계 ──
    공제매입세액 = (taxable_only - taxable_only_nondeductible) + 실지귀속_공제 + 공통매입세액_공제 + 공통사용재화_매입세액_공제

    # ── 정산(영 제82조, 별지 제22호 ⑮~⑲): ⑲ = ⑰ − ⑱, +면 불공제가 늘어 납부세액에 가산 ──
    정산_합계 = sum(행["가산또는공제"] for 행 in 정산_행)
    공제매입세액 -= 정산_합계
    for 행 in 정산_행:
        방향 = "납부세액에 가산(공제매입세액 감소)" if 행["가산또는공제"] > 0 else ("공제(공제매입세액 증가)" if 행["가산또는공제"] < 0 else "조정 없음")
        판단_목록.append({"항목": f"공통매입세액 정산({행['항목']})", "결론": (
            f"불공제 총액 {행['불공제총액']:,}원({행['총공통매입세액']:,} × 확정 면세비율 {행['확정비율']:.4f}) − "
            f"기불공제 {행['기불공제']:,}원 = {행['가산또는공제']:,}원 → {방향}"),
            "근거": f"부가가치세법 시행령 {행['근거']}"})
        산식_목록.append(f"정산({행['항목']}) = {행['총공통매입세액']:,} × {행['확정비율']:.4f} − {행['기불공제']:,} = {행['가산또는공제']:,}원 (영 {행['근거']}, 별지 제22호 ⑮~⑲)")

    # 판단 추가
    판단_목록.append({"항목": "공제매입세액 합계", "결론": (
        f"과세사업분 {taxable_only - taxable_only_nondeductible:,}(사용처 과세·불공제 합계 {taxable_only:,} − 불공제 {taxable_only_nondeductible:,}) + "
        f"실지귀속 {실지귀속_공제:,} + "
        f"공통매입세액 {공통매입세액_공제:,} + "
        f"공통사용재화 {공통사용재화_매입세액_공제:,} = {공제매입세액:,}원"
        ),
        "근거": "부가가치세법 제40조, 시행령 제81조"})

    # ── 계산식 단계 (SPEC_export_workbook_f) ──────────────────────────────
    # 공통사용재화 공급 계산 관련 입력/식
    # 직전 과세기간 공급가액은 입력했을 때만 넘긴다 — 넣지 않은 값을 0으로 쓰지 않음(서식 부가근거63은 없으면 '입력 없음')
    계산식_입력 = [
        {"이름": "과세공급가액", "값": 확정_과세 + 예정_과세, "설명": f"당기 과세 공급가액 합계 = 확정 {확정_과세:,} + 예정 {예정_과세:,} = {확정_과세 + 예정_과세:,}원"},
        {"이름": "면세공급가액", "값": 확정_면세 + 예정_면세, "설명": f"당기 면세 공급가액 합계 = 확정 {확정_면세:,} + 예정 {예정_면세:,} = {확정_면세 + 예정_면세:,}원"},
    ]
    if prior_period_supplies is not None:
        계산식_입력 += [
            {"이름": "직전과세공급가액", "값": int(prior_period_supplies.get("taxable", 0)), "설명": f"직전 과세기간 과세 공급가액 = {int(prior_period_supplies.get('taxable', 0)):,}원"},
            {"이름": "직전면세공급가액", "값": int(prior_period_supplies.get("exempt", 0)), "설명": f"직전 과세기간 면세 공급가액 = {int(prior_period_supplies.get('exempt', 0)):,}원"},
        ]
    계산식_입력.append({"이름": "공급가액_전액기준", "값": 500000, "설명": "공급가액 50만 원 미만 전액 과세표준 기준 (영 제63조③2호)"})

    # 공통사용재화 공급 과세표준 계산 (공통사용재화_공급_과세표준을 구하는 식)
    계산식 = []

    if common_asset_sales:
        # 직전 과세기간 과세비율은 입력이 아니라 단계에서 계산한다 (SPEC h).
        # 여러 공통사용재화가 같은 직전 과세기간 비율을 공유하므로 한 번만 추가.
        직전_총계 = int((prior_period_supplies or {}).get("taxable", 0)) + int((prior_period_supplies or {}).get("exempt", 0))
        직전_면세비율 = int((prior_period_supplies or {}).get("exempt", 0)) / 직전_총계 if 직전_총계 > 0 else 0
        직전_과세비율 = int((prior_period_supplies or {}).get("taxable", 0)) / 직전_총계 if 직전_총계 > 0 else 0
        안분_사용 = prior_period_supplies is not None and 직전_총계 > 0  # 직전 비율로 안분하는 경우에만 단계 추가

        # 각 공통사용재화 공급에 대한 식 생성
        for idx, sale in enumerate(common_asset_sales, 1):
            sale_price = int(sale.get("sale_price", 0))
            sale_input_tax = int(sale.get("input_tax", 0))

            if new_business:
                # 신규 사업: 전액 과세표준
                과세표준_식 = f"공급가액{idx}"
                설명_이유 = "신규 사업 (영 제63조③3호)"
            elif sale_price < 500000:
                # 50만 원 미만: 전액 과세표준
                과세표준_식 = f"공급가액{idx}"
                설명_이유 = "50만 원 미만 (영 제63조③2호)"
            elif 직전_총계 > 0 and 직전_면세비율 < 0.05 and sale_price < 50000000:
                # 직전 면세비율 5% 미만 & 5천만 원 미만: 전액 과세표준
                과세표준_식 = f"공급가액{idx}"
                설명_이유 = f"직전 면세비율 {직전_면세비율:.1%} < 5% & 5천만 원 미만 (영 제63조③1호)"
            elif 안분_사용:
                # 직전 과세기간 과세비율로 안분 — 단계 직전과세비율 참조
                과세표준_식 = f"ROUNDDOWN(공급가액{idx}*직전과세비율,0)"
                설명_이유 = f"직전 과세비율 {직전_과세비율:.4f} 안분 (영 제63조①)"
            else:
                과세표준_식 = "0"
                설명_이유 = "안분 불가"

            계산식_입력.extend([
                {"이름": f"공급가액{idx}", "값": sale_price, "설명": f"공통사용재화 공급가액 {idx} = {sale_price:,}원"},
            ])

            계산식.append({
                "이름": f"과세표준{idx}" if len(common_asset_sales) > 1 else "공통사용재화_공급_과세표준",
                "식": 과세표준_식,
                "값": int(sale_price * 직전_과세비율) if (안분_사용 and not (new_business or sale_price < 500000 or (직전_총계 > 0 and 직전_면세비율 < 0.05 and sale_price < 50000000))) else sale_price,
                "설명": f"공통사용재화 {idx} 과세표준: {설명_이유}",
            })

        # 직전 과세기간 과세비율 단계 (안분에 사용한 경우에만)
        if 안분_사용:
            계산식.insert(0, {
                "이름": "직전과세비율",
                "식": "직전과세공급가액 / (직전과세공급가액 + 직전면세공급가액)",
                "값": 직전_과세비율,
                "설명": f"직전 과세기간 과세비율 = 직전과세공급가액 / (직전과세공급가액 + 직전면세공급가액) = {직전_과세비율:.4f}",
            })

        # 공통사용재화_공급_과세표준 합계 식 (여러 개인 경우)
        if len(common_asset_sales) > 1:
            과세표준_parts = "+".join([f"과세표준{n}" for n in range(1, len(common_asset_sales) + 1)])
            계산식.append({
                "이름": "공통사용재화_공급_과세표준",
                "식": 과세표준_parts,
                "값": 공통사용재화_공급_과세표준,
                "설명": f"공통사용재화 공급 과세표준 합계 = Σ 과세표준(1~{len(common_asset_sales)}) = {공통사용재화_공급_과세표준:,}원",
            })
            # 도구 코드와 같은 위치에서 절사: 각 재화별 과세표준에 10% 곱한 후 합산 (개별 ROUNDDOWN 후 합)
            추가_매출세액_식 = "+".join([f"ROUNDDOWN(과세표준{n}*0.1,0)" for n in range(1, len(common_asset_sales) + 1)])
        else:
            추가_매출세액_식 = "ROUNDDOWN(공통사용재화_공급_과세표준*0.1,0)"

        계산식.append({
            "이름": "추가_매출세액",
            "식": 추가_매출세액_식,
            "값": 추가_매출세액,
            "설명": f"추가 매출세액 = Σ ROUNDDOWN(과세표준_i × 10%, 0) = {추가_매출세액:,}원 (영 제63조)",
        })
    else:
        # 공통사용재화 공급이 없는 경우
        계산식_입력.append({"이름": "공통사용재화_공급_과세표준", "값": 0, "설명": "공통사용재화 공급 없음"})
        계산식.append({
            "이름": "공통사용재화_공급_과세표준",
            "식": "0",
            "값": 0,
            "설명": "공통사용재화 공급 없음 → 과세표준 0",
        })
        계산식.append({
            "이름": "추가_매출세액",
            "식": "0",
            "값": 0,
            "설명": "공통사용재화 공급 없음 → 추가 매출세액 0",
        })

    # 공제매입세액 식
    계산식.append({
        "이름": "공제매입세액",
        "식": f"ROUNDDOWN((과세전용매입세액-불공제매입세액)+실지귀속공제+공통매입세액공제+공통사용재화매입세액공제,0)",
        "값": 공제매입세액,
        "설명": f"공제매입세액 = (과세사업분 − 불공제) + 실지귀속 + 공통매입세액 + 공통사용재화매입세액{' − 정산' if 정산_행 else ''} = {공제매입세액:,}원 (법 제40조, 영 제81조)",
    })
    if 정산_행:
        계산식[-1]["식"] = "ROUNDDOWN((과세전용매입세액-불공제매입세액)+실지귀속공제+공통매입세액공제+공통사용재화매입세액공제-정산가산또는공제,0)"
        계산식_입력.append({"이름": "정산가산또는공제", "값": 정산_합계, "설명": f"공통매입세액 정산 ⑲ 합계 = {정산_합계:,}원 (영 제82조)"})

    계산식_입력.extend([
        {"이름": "과세전용매입세액", "값": taxable_only - taxable_only_nondeductible, "설명": f"과세사업분 공제 매입세액 = 사용처 과세·불공제 합계 {taxable_only:,} − 불공제 {taxable_only_nondeductible:,} = {taxable_only - taxable_only_nondeductible:,}원"},
        {"이름": "불공제매입세액", "값": taxable_only_nondeductible, "설명": f"불공제 매입세액 = {taxable_only_nondeductible:,}원"},
        {"이름": "실지귀속공제", "값": 실지귀속_공제, "설명": f"실지귀속 공제 = {실지귀속_공제:,}원"},
        {"이름": "공통매입세액공제", "값": 공통매입세액_공제, "설명": f"공통매입세액 공제 = {공통매입세액_공제:,}원"},
        {"이름": "공통사용재화매입세액공제", "값": 공통사용재화_매입세액_공제, "설명": f"공통사용재화 매입세액 공제 = {공통사용재화_매입세액_공제:,}원"},
    ])

    공통_결과 = {
        "판단": 판단_목록,
        "계산": {
            "면세비율_예정": 면세비율_예정,
            "면세비율_과세기간": 면세비율_과세기간,
            "공통매입세액_과세기간합계": 공통매입세액_합계 if filing == "확정" else 공통매입세액_합계,
            "불공제_과세기간합계": _floor_won(공통매입세액_합계, 예정_면세 + 확정_면세, div=총과세기간) if filing == "확정" and 공통매입세액_합계 > 0 and 총과세기간 else 0,
            "불공제_예정반영": 불공제_예정반영 if filing == "확정" else 0,
            "불공제_확정": 불공제_확정 if filing == "확정" else 0,
            "공통매입세액_공제": 공통매입세액_공제,
            "실지귀속_공제": 실지귀속_공제,
            "공통사용재화_공급_과세표준": 공통사용재화_공급_과세표준,
            "공통사용재화_매입세액_공제": 공통사용재화_매입세액_공제,
        },
        "결과": {
            "공제매입세액": 공제매입세액,
            "추가_매출세액": 추가_매출세액,
        },
        "산식": 산식_목록,
        "근거": vocab.basis("공통매입세액_안분", year) + vocab.basis("공통사용재화_공급", year),
        "계산식_입력": 계산식_입력,
        "계산식": 계산식,
    }
    if 공통사용재화_주의:
        공통_결과["주의"] = 공통사용재화_주의
    if 정산_행:
        공통_결과["계산"]["정산_명세"] = 정산_행
        공통_결과["결과"]["정산_가산또는공제"] = 정산_합계
        공통_결과["서식_표"] = {"22_정산": 정산_행}
    # 별지 제22호서식은 안분계산(3.)·정산(4.)·재계산(5.)을 따로 적는다 — 한 금액으로 합쳐 읽는 일이 되풀이돼 줄별로 나눠 보인다(2026-11-26)
    안분_불공제 = 불공제_예정 if filing == "예정" else 불공제_확정
    구분 = {"3_공통매입세액_안분계산분": 안분_불공제}
    if 정산_행:
        구분["4_공통매입세액_정산분"] = 정산_합계
    구분["5_납부세액_재계산분"] = "이 도구는 계산하지 않음 — input_tax_recalculation 결과를 따로 적는다"
    구분["읽는_법"] = ("공제받지 못할 매입세액 명세서(별지 제22호서식)의 줄별 금액. '공통매입세액 안분계산'을 물으면 3번만 답하고, "
                    "정산분(4)·재계산분(5)은 합치지 않는다. 불공제 합계를 물을 때만 더한다")
    공통_결과["결과"]["별지22_줄별_불공제"] = 구분
    return 공통_결과


def vat_deemed_input_credit_impl(period, industry, purchase, items, base, individual, sme, purchase_total, freight_included, used_taxable, used_exempt, ending_inventory_common, taxable_supply, exempt_supply, filing) -> dict:
    """server.vat_deemed_input_credit의 본문(서명·설명은 그쪽 참조)."""
    from .server import _USAGE_ERROR_FORMAT, _merge_items_with_same_identity, _neg_err, _normalize_usage, _ok, _rows   # 순환 import 회피 — 호출 시점에 가져옴
    from .engine.calc_vat import deemed_input, deemed_input_rate, deemed_input_limit_ratio

    # 2027년 과세기간: 법 제42조① 표(음식점 개인 과세표준 2억원 이하 109분의 9 — 2028.12.31.까지로 연장, 법률 제22149호)와
    # 시행령 제84조②(한도 특례 2027.12.31.까지)가 2026년 과세기간과 같은 값 — 2026년 표로 계산한다(부가가치세 연도표는 늘리지 않음)
    calc_period = period
    extra_2027 = {}
    if period in ("2027-1", "2027-2"):
        calc_period = "2026-" + period[-1]
        extra_2027["대조"] = [
            "부가가치세법 제42조제1항 표 — 2027.1.1. 시행본: 음식점 개인사업자 과세표준 2억원 이하 109분의 9의 기한이 2026.12.31. → 2028.12.31.로 연장, "
            f"나머지 율은 2026 시행본과 같음(대조: {_V27.ACTS['부가가치세법']} 2026.12.22. 공포, 대조일 {_V27.VERIFIED_ON_TEXT})",
            _V27.no_pending("부가가치세법 시행령", "제84조제2항(한도 특례 2027.12.31.까지)"), _V27.LIMIT]

    _e = _neg_err(("purchase", purchase, "공제대상 매입가액"), ("base", base, "과세표준"), ("purchase_total", purchase_total, "면세농산물 등 총 구입액"),
                  ("freight_included", freight_included, "운반비"), ("used_taxable", used_taxable, "과세사업 사용액"), ("used_exempt", used_exempt, "면세사업 사용액"),
                  ("ending_inventory_common", ending_inventory_common, "기말재고"), ("taxable_supply", taxable_supply, "과세 공급가액"),
                  ("exempt_supply", exempt_supply, "면세 공급가액"),
                  *[(f"items[{_i}].{_k}", _x.get(_k), "매입가액·관세 과세가격·관세") for _i, _x in _rows(items)
                    for _k in ("purchase_price", "customs_value", "customs_duty")])
    if _e:
        return _e
    # items와 purchase/purchase_total 동시 입력 거부
    if items is not None and (purchase > 0 or purchase_total > 0):
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["items와 purchase/purchase_total을 동시에 입력할 수 없음 — 둘 중 하나만 사용"]}

    # items 기반 계산
    품목별_결과 = None
    if items is not None:
        try:
            items = _merge_items_with_same_identity(items)
            품목별_결과 = []
            총_공제대상 = 0
            for item in items:
                name = item.get("name", "")
                purchase_price = int(item.get("purchase_price", 0))
                imported = bool(item.get("imported", False))
                customs_value = int(item.get("customs_value", 0))
                customs_duty = int(item.get("customs_duty", 0))
                freight_included = int(item.get("freight_included", 0))
                taxable_goods = bool(item.get("taxable_goods", False))
                usage = _normalize_usage(item.get("usage", {}))

                # usage 비율 합 검증
                usage_sum = sum(usage.values()) if usage else 0
                if usage_sum != 100:
                    return {"error": "입력 확인 필요 — 계산하지 않음",
                            "문제": [f"품목 '{name}'의 usage 비율 합이 {usage_sum}%로 100이 아님"]}

                # 기준 매입가액 계산
                if imported:
                    기준매입가액 = customs_value  # 관세의 과세가격 (관세 미포함)
                else:
                    기준매입가액 = max(0, purchase_price - freight_included)

                # taxable_goods (세금계산서 수취 과세 물품)면 공제대상 0
                if taxable_goods:
                    공제대상 = 0
                    판단_문구 = "과세 물품은 의제매입세액 대상 아님"
                else:
                    # usage별 포함/제외 판정
                    포함_usage = {"제조", "재고"}
                    제외_usage = {"재판매", "종업원제공", "면세사업"}
                    공제대상 = 0
                    판단_부분 = []
                    for 구분, 비율 in usage.items():
                        비율_int = int(비율)
                        if 구분 in 포함_usage:
                            공제대상 += int(기준매입가액 * 비율_int / 100)
                            판단_부분.append(f"{구분} {비율_int}% 포함")
                        elif 구분 in 제외_usage:
                            판단_부분.append(f"{구분} {비율_int}% 제외")
                        else:
                            return {"error": "입력 확인 필요 — 계산하지 않음",
                                    "문제": [f"품목 '{name}'의 usage 구분 '{구분}'은(는) 허용되지 않음 — 허용: 제조, 재판매, 재고, 종업원제공, 면세사업"]}
                    판단_문구 = ", ".join(판단_부분) if 판단_부분 else ""

                품목별_결과.append({
                    "name": name,
                    "기준매입가액": 기준매입가액,
                    "공제대상": 공제대상,
                    "판단": 판단_문구,
                })
                총_공제대상 += 공제대상
            eligible_purchase = 총_공제대상
        except Exception as e:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [_USAGE_ERROR_FORMAT]}
    else:
        품목별_결과 = None

    # base가 없으면 taxable_supply를 base로 사용 (명세서 검산 예시 호환)
    effective_base = base if base > 0 else taxable_supply

    # 운반비 제외 비율: purchase_total > 0이면 항상 계산 (freight_included 기본 0)
    if purchase_total > 0:
        freight_ratio = freight_included / purchase_total if purchase_total > 0 else 0
        non_freight_factor = 1 - freight_ratio
        # 운반비 제외 = 금액 × (총구입액 − 운반비) ÷ 총구입액 — 분수로 계산 후 원 미만 버림(0.94 같은 부동소수 곱의 1원 절사 오차 방지)
        used_taxable_adj = _floor_won(used_taxable, purchase_total - freight_included, div=purchase_total)
        used_exempt_adj = _floor_won(used_exempt, purchase_total - freight_included, div=purchase_total)
        inventory_adj = _floor_won(ending_inventory_common, purchase_total - freight_included, div=purchase_total)
    else:
        used_taxable_adj = used_taxable
        used_exempt_adj = used_exempt
        inventory_adj = ending_inventory_common

    # 과세 공급가액 비율 계산
    if taxable_supply > 0 and exempt_supply > 0:
        taxable_ratio = taxable_supply / (taxable_supply + exempt_supply)
    else:
        taxable_ratio = 1.0  # 과세만 있는 경우

    # items가 제공되면 items 기반 계산 결과 사용, 아니면 기존 로직
    if items is None:
        # 공제대상 매입가액 = 과세 사용분 + 공통 재고 × 과세 공급가액 비율
        eligible_purchase = used_taxable_adj + (_floor_won(inventory_adj, taxable_supply, div=taxable_supply + exempt_supply)
                                                if taxable_supply > 0 and exempt_supply > 0 else inventory_adj)

        # 사용처 구분이 모두 0이면 purchase 또는 purchase_total − freight_included
        if used_taxable == 0 and used_exempt == 0 and ending_inventory_common == 0:
            if purchase > 0:
                eligible_purchase = purchase
            else:
                eligible_purchase = max(0, purchase_total - freight_included)

        # used_taxable이 매입가액 초과 시 오류
        매입가액 = purchase if purchase > 0 else max(0, purchase_total - freight_included)
        if used_taxable > 매입가액 and 매입가액 > 0:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"used_taxable({used_taxable:,}원) > 매입가액({매입가액:,}원) — used_taxable이 매입가액보다 클 수 없음"]}

    # 기존 방식(purchase, base 사용)의 공제율·한도율
    num, den = deemed_input_rate(industry, calc_period, individual, effective_base, sme)
    # effective_base가 0이면 한도 계산 생략 (한도 무한대)
    if filing == "예정":
        limit_ratio = float("inf")  # 예정신고는 한도 없이 공제, 확정신고 때 과세기간 전체로 정산
    elif effective_base > 0:
        limit_ratio = deemed_input_limit_ratio(calc_period, individual, industry == "음식점", effective_base)
    else:
        limit_ratio = None  # 한도 없음

    # 의제매입세액 계산
    deemed_tax = deemed_input(
        eligible_purchase if eligible_purchase > 0 else purchase,
        effective_base,
        rate_num=num, rate_den=den, limit_ratio=limit_ratio,
        period=calc_period, industry=industry, individual=individual, sme=sme
    )
    if filing == "예정":
        limit_ratio = None  # 출력용 — JSON에 Infinity를 내보내지 않음

    # 운반비율 적용 결과
    freight_exclusion = {
        "총_구입액": purchase_total,
        "운반비": freight_included,
        "운반비_비율": freight_ratio if purchase_total > 0 else 0,
        "운반비_제외_계수": non_freight_factor if purchase_total > 0 else 1,
        "과세_사용분_조정": used_taxable_adj,
        "면세_사용분_조정": used_exempt_adj,
        "공통_재고_조정": inventory_adj,
    } if purchase_total > 0 else {}

    # 과세 공급가액 비율
    allocation = {
        "과세_공급가액": taxable_supply,
        "면세_공급가액": exempt_supply,
        "과세_공급가액_비율": taxable_ratio,
    } if taxable_supply > 0 else {}

    # 한도액 = 과세표준 × 한도율(원 미만 버림), 한도 적용 매입가액 = min(공제대상 매입가액, 한도액)
    한도액 = _floor_won(effective_base, limit_ratio) if limit_ratio is not None else None
    매입가액_적용 = eligible_purchase if eligible_purchase > 0 else purchase
    한도적용_매입 = min(매입가액_적용, 한도액) if 한도액 is not None else 매입가액_적용

    # 단계별 계산: 입력한 단계만(간단 입력이면 운반비·안분 단계는 빼고, 쓰지 않은 0·비율 1.0을 보이지 않음)
    steps = []
    if purchase_total > 0:
        steps.extend([
            {"항목": "총 구입액(운반비 포함)", "금액": purchase_total, "근거": "부가가치세법 제42조"},
            {"항목": "채취 운반비", "금액": freight_included, "근거": "부가가치세법 제42조"},
            {"항목": "운반비 제외 비율", "비율": freight_ratio, "근거": "부가가치세법 제42조"},
            {"항목": "운송비 제외 계수 (1 − 운반비 비율)", "비율": non_freight_factor, "근거": "부가가치세법 제42조"},
        ])
        if used_taxable or used_exempt or ending_inventory_common:
            steps.extend([
                {"항목": "과세 사용·소비액(운반비 제외)", "금액": used_taxable_adj, "근거": "부가가치세법 제42조"},
                {"항목": "면세 사용·판매액(운반비 제외)", "금액": used_exempt_adj, "근거": "부가가치세법 제42조"},
                {"항목": "공통 기말재고(실지귀속 불분명, 운반비 제외)", "금액": inventory_adj, "근거": "부가가치세법 제42조"},
            ])
    if taxable_supply > 0 and exempt_supply > 0:
        steps.extend([
            {"항목": "과세 공급가액", "금액": taxable_supply, "근거": "부가가치세법 시행령 제81조"},
            {"항목": "면세 공급가액", "금액": exempt_supply, "근거": "부가가치세법 시행령 제81조"},
            {"항목": "과세 공급가액 비율", "비율": taxable_ratio, "근거": "부가가치세법 시행령 제81조"},
        ])
    if items is not None:
        매입_항목 = "공제대상 매입가액 = 품목별 공제대상 합계(제조·재고 사용분)"
    elif used_taxable or used_exempt or ending_inventory_common:
        매입_항목 = "공제대상 매입가액 = 과세 사용분 + 공통 재고 × 과세비율"
    elif purchase_total > 0:
        매입_항목 = "공제대상 매입가액 = 총 구입액 − 운반비"
    else:
        매입_항목 = "공제대상 매입가액(입력)"
    # 근거 위치: 공제율은 2017년 과세기간까지 시행령 제84조① 표, 2018년부터 법 제42조① 표(2017.12.19. 개정). 한도는 시행령 제84조②(전 기간)
    _old_law = int(period[:4]) <= 2017
    _b_rate = "부가가치세법 시행령 제84조① 표(2017.12.19. 법 개정 전)" if _old_law else "부가가치세법 제42조① 표"
    _b_limit = "부가가치세법 시행령 제84조②" if _old_law else "부가가치세법 제42조① 괄호, 시행령 제84조②"
    _b_all = ("부가가치세법 제42조, 시행령 제81조·제84조(공제율 제84조① 표·한도 제84조②)" if _old_law
              else "부가가치세법 제42조(공제율 ① 표), 시행령 제81조·제84조(한도 제84조②)")
    steps.append({"항목": 매입_항목, "금액": 매입가액_적용, "근거": "부가가치세법 제42조, 시행령 제84조, 제81조"})
    if 한도액 is not None:
        steps.extend([
            {"항목": "과세표준", "금액": effective_base, "근거": _b_limit},
            {"항목": f"한도율 ({limit_ratio})", "비율": limit_ratio, "근거": _b_limit},
            {"항목": "한도액 = 과세표준 × 한도율", "금액": 한도액, "근거": _b_limit},
            {"항목": "한도 적용 매입가액 = min(공제대상 매입가액, 한도액)", "금액": 한도적용_매입, "근거": _b_limit},
        ])
    else:
        steps.append({"항목": "한도 — " + ("예정신고라 한도 없이 공제(확정신고 때 과세기간 전체로 정산)" if filing == "예정"
                                          else "과세표준 없음(base·taxable_supply 0)이라 한도 미적용"),
                      "근거": _b_limit})
    steps.extend([
        {"항목": f"공제율 ({num}/{den})", "비율": f"{num}/{den}", "근거": _b_rate},
        {"항목": "의제매입세액 = 한도 적용 매입가액 × 공제율", "금액": deemed_tax, "근거": _b_rate},
    ])

    result = {
        "공제대상_매입가액": eligible_purchase,
        "의제매입세액": deemed_tax,
        "공제율_분자": num,
        "공제율_분모": den,
        "한도율": limit_ratio,
        "한도액": 한도액,
        "한도_적용_매입가액": 한도적용_매입,
        "과세_공급가액_비율": taxable_ratio,
        "운반비율_적용": freight_exclusion,
        "안분_정보": allocation,
        "단계별_계산": steps,
    }
    if 품목별_결과 is not None:
        return _ok(result, _b_all,
                   계산={"품목별": 품목별_결과},
                   산식="공제대상 매입 = 과세 사용분 + 공통 재고 × 과세비율(운반비 제외 후), 의제매입세액 = min(공제대상 매입, 과세표준 × 한도율) × 공제율", **extra_2027)
    return _ok(result, _b_all,
               산식="공제대상 매입 = 과세 사용분 + 공통 재고 × 과세비율(운반비 제외 후), 의제매입세액 = min(공제대상 매입, 과세표준 × 한도율) × 공제율", **extra_2027)


def vat_simplified_taxpayer_impl(supply_incl_vat, value_added_rate, invoice_purchase_incl_vat, mileage_supply_incl_vat, card_cash_receipt_supply_incl_vat, no_invoice_purchase_incl_vat, prior_year_supply_incl_vat, prepaid_tax, year, business_start, closed_on, industries, food_lodging, invoice_purchase_before_202107, card_cash_receipt_before_202107, no_invoice_purchase_before_202107, e_filing, filed_on, e_invoice_count, e_invoice_credit_used) -> dict:
    """server.vat_simplified_taxpayer의 본문(서명·설명은 그쪽 참조)."""
    from .server import _neg_err, _ok, _rows, _simplified_annualize   # 순환 import 회피 — 호출 시점에 가져옴
    _e = _neg_err(("supply_incl_vat", supply_incl_vat, "공급대가"), ("invoice_purchase_incl_vat", invoice_purchase_incl_vat, "세금계산서 등 수취 매입 공급대가"),
                  ("mileage_supply_incl_vat", mileage_supply_incl_vat, "마일리지 결제분 공급대가"),
                  ("card_cash_receipt_supply_incl_vat", card_cash_receipt_supply_incl_vat, "카드·현금영수증 발급분 공급대가"),
                  ("no_invoice_purchase_incl_vat", no_invoice_purchase_incl_vat, "세금계산서 미수취 매입 공급대가"),
                  ("prior_year_supply_incl_vat", prior_year_supply_incl_vat, "직전 연도 공급대가"),
                  *[(f"industries[{_i}].supply_incl_vat", _x.get("supply_incl_vat"), "업종별 공급대가") for _i, _x in _rows(industries)])
    if _e:
        return _e
    from .engine.calc_vat import (
        SIMPLIFIED_E_FILING_BASIS, SIMPLIFIED_E_INVOICE_BASIS,
        simplified_electronic_credits, simplified_exempt_threshold,
    )

    # ── 2021.7.1. 전후 구분(법률 제17653호 부칙 제8조·제10조·제12조: 2021.7.1. 전에 공급하거나 공급받은 분은 종전 규정) ──
    try:
        _chk.supported_year("year", year, max_year=2027)
    except ValueError as _e:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(_e)]}
    _splits = {"invoice_purchase": (invoice_purchase_incl_vat, invoice_purchase_before_202107),
               "card_cash_receipt": (card_cash_receipt_supply_incl_vat, card_cash_receipt_before_202107),
               "no_invoice_purchase": (no_invoice_purchase_incl_vat, no_invoice_purchase_before_202107)}
    _문제 = []
    _before = {}
    for _k, (_tot, _b) in _splits.items():
        if year <= 2020:
            _before[_k] = _tot
            if _b is not None:
                _문제.append(f"{_k}_before_202107는 year=2021일 때만 사용 — {year}년은 전부 2021.6.30. 이전 규정으로 계산")
        elif year == 2021:
            if _tot and _b is None:
                _문제.append(f"year=2021 — {_k} 금액 {_tot:,}원 가운데 2021.6.30.까지분을 {_k}_before_202107에 넣어야 함"
                            "(2021.7.1. 전후 산식이 다름: 법률 제17653호 부칙 제8조·제10조·제12조)")
            elif _b is not None and _b > _tot:
                _문제.append(f"{_k}_before_202107={_b:,}원이 전체 {_tot:,}원보다 큼")
            _before[_k] = _b or 0
        else:
            _before[_k] = 0
            if _b is not None:
                _문제.append(f"{_k}_before_202107는 year=2021일 때만 사용 — {year}년은 전부 2021.7.1. 이후 규정으로 계산")
    if industries is not None and _before["invoice_purchase"]:
        _문제.append("겸영(industries)이면서 2021.6.30. 이전 매입분이 있음 — 종전 매입 공제는 업종별 부가가치율을 곱하므로 업종을 나눠 각각 계산")
    if _문제:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": _문제}

    # 입력 검증: supply_incl_vat와 industries 동시 제공 시 error
    if industries is not None and supply_incl_vat != 0:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["supply_incl_vat와 industries를 같이 입력할 수 없음 — 둘 중 하나만 사용"]}

    # industries 제공 시: 공급대가 합계, 업종별 납부세액 계산(제63조2항 후문)
    if industries is not None:
        total_supply = 0
        tax_due = 0
        for ind in industries:
            ind_supply = int(ind.get("supply_incl_vat", 0))
            ind_var = float(ind.get("value_added_rate", 0.15))
            total_supply += ind_supply
            tax_due += _floor_won(ind_supply, ind_var, 0.1)
        tax_base = total_supply - mileage_supply_incl_vat
        supply_incl_vat = total_supply  # 면제 판정 등에 사용
    else:
        # 과세표준 = 공급대가 − 마일리지
        tax_base = supply_incl_vat - mileage_supply_incl_vat
        # 납부세액 = 과세표준 × 부가가치율 × 10%
        tax_due = _floor_won(tax_base, value_added_rate, 0.1)

    # 매입세금계산서 등 공제: 2021.6.30.까지 공급받은 분 = 매입세액(공급대가 × 10/110) × 부가가치율(구 제63조③), 이후 = 공급대가 × 0.5%
    _inv_old = _before["invoice_purchase"]
    input_credit_old = _floor_won(_floor_won(_inv_old, 10, div=110), value_added_rate) if _inv_old else 0
    input_credit = input_credit_old + _floor_won(invoice_purchase_incl_vat - _inv_old, 0.005)

    # 신용카드매출전표등 발행세액공제(제46조①): 2021.6.30.까지 공급분은 음식점업·숙박업 간이과세자 2.6%, 그 밖 1.3% / 이후 1.3%.
    # 연 한도 500만원(2017 과세기간까지) → 1,000만원(2018.12.31. 개정 부칙 제4조: 시행 이후 신고분 → 간이과세자는 2018 과세기간부터)
    _card_old = _before["card_cash_receipt"]
    _card_rate_old = 0.026 if food_lodging else 0.013
    _card_cap = 5_000_000 if year <= 2017 else 10_000_000
    card_credit = min(_floor_won(_card_old, _card_rate_old) + _floor_won(card_cash_receipt_supply_incl_vat - _card_old, 0.013), _card_cap)

    # 세금계산서 미수취 가산세(제68조의2②, 0.5%): 2021.7.1. 이후 공급받은 분만(부칙 제12조)
    no_invoice_penalty = _floor_won(no_invoice_purchase_incl_vat - _before["no_invoice_purchase"], 0.005)

    # 공제 합계 (납부세액 한도)
    total_credits = min(input_credit + card_credit, tax_due)

    # 가산세 합계
    total_penalties = no_invoice_penalty

    # ── 납부의무 면제 판정 (제69조) ──
    exempt_threshold = simplified_exempt_threshold(year)

    # 제69조3항: 사업 개시일·휴업·폐업·유형전환일이 있으면 12개월 환산
    면제_판정_공급대가, 환산_개월수 = _simplified_annualize(supply_incl_vat, year, business_start, closed_on)

    exempt = 면제_판정_공급대가 < exempt_threshold

    electronic = e_filing or e_invoice_count
    if electronic:
        filing_credit, invoice_credit = simplified_electronic_credits(
            year, 0 if exempt else max(0, tax_due - total_credits),
            e_filing, filed_on, e_invoice_count, e_invoice_credit_used,
        )
        total_credits += filing_credit + invoice_credit

    # 차가감 납부세액 = 납부세액 − 공제 합계 + 가산세 (공제는 납부세액 한도, 음수이면 0)
    # 제69조①: 납부의무 면제면 차가감_납부세액 0 (납부세액은 계산된 값 유지, 판단에만 0 기재)
    if exempt:
        # 제69조①: 면제되는 것은 제63조② 납부세액뿐 — 가산세(제68조의2 등)는 남고, 제60조①(미등록)만 적용 안 함(제69조②)
        net_before_prepaid = total_penalties
        tax_due_display = tax_due  # 계산된 납부세액은 유지
    else:
        net_before_prepaid = max(0, tax_due - total_credits) + total_penalties
        tax_due_display = tax_due

    # 제67조②: 예정부과(제66조①본문)·예정신고 납부(제66조⑤)·수시부과(제68조②) 세액은 확정신고 때 공제하고 납부
    # 공제 뒤 음수면 환급세액(면제 사업자의 자진 납부분 환급은 제69조④)
    prepaid_tax = int(prepaid_tax or 0)
    net_tax = net_before_prepaid - prepaid_tax
    refund = max(0, -net_tax)

    # 판단 문구
    exempt_reason = "납부의무 면제 — 납부세액 0, 가산세는 남음(제69조①②, 재고납부세액은 별도)" if exempt else None
    if exempt and prepaid_tax > 0:
        exempt_reason += f"; 자진 납부한 예정부과세액 {prepaid_tax:,}원은 환급(제69조④)" + (f" — 남은 가산세 {total_penalties:,}원 충당 뒤 {refund:,}원" if total_penalties else "")

    steps = [
        {"항목": "공급대가(부가세 포함)", "금액": supply_incl_vat, "근거": "부가법 제63조"},
        {"항목": "자기적립마일리지 등 차감", "금액": mileage_supply_incl_vat, "근거": "부가가치세법 제63조"},
        {"항목": "과세표준(공급대가 − 마일리지)", "금액": tax_base, "근거": "부가법 제63조"},
        {"항목": f"납부세액(과세표준 × 부가가치율 {value_added_rate} × 10%)", "금액": tax_due_display, "근거": "부가가치세법 제63조"},
        {"항목": ("매입세금계산서 등 공제(수취 매입 × 0.5%)" if not _inv_old else
                 f"매입세금계산서 등 공제(2021.6.30.까지 {_inv_old:,}원 × 10/110 × 부가가치율 {value_added_rate} = {input_credit_old:,}원"
                 + (f" + 이후 {invoice_purchase_incl_vat - _inv_old:,}원 × 0.5%)" if invoice_purchase_incl_vat > _inv_old else ")")),
         "금액": input_credit, "근거": "부가가치세법 제63조" + ("(2020.12.22. 개정 전 제3항), 법률 제17653호 부칙 제10조" if _inv_old else "")},
        {"항목": (f"신용카드매출전표등 발행세액공제({'2021.6.30.까지 ' + format(_card_rate_old * 100, '.1f') + '%' + (', 이후 1.3%' if card_cash_receipt_supply_incl_vat > _card_old else '') if _card_old else '1.3%'}, "
                 f"한도 {_card_cap // 10_000:,}만원)"), "금액": card_credit, "근거": "부가가치세법 제46조"},
        *([
            {"항목": "전자신고세액공제", "금액": filing_credit, "근거": SIMPLIFIED_E_FILING_BASIS},
            {"항목": "전자세금계산서발급세액공제", "금액": invoice_credit, "근거": SIMPLIFIED_E_INVOICE_BASIS},
        ] if electronic else []),
        {"항목": "공제 합계(납부세액 한도)", "금액": total_credits, "근거": "부가가치세법 제63조"},
        {"항목": "세금계산서 미수취 가산세(0.5%" + (", 2021.7.1. 이후 공급받은 분만)" if year <= 2021 else ")"), "금액": no_invoice_penalty,
         "근거": "부가가치세법 제68조의2" + ("(2021.7.1. 시행, 법률 제17653호 부칙 제12조)" if year <= 2021 else "")},
        {"항목": "가산세 합계", "금액": total_penalties, "근거": "부가가치세법 제68조의2"},
        {"항목": "납부세액 − 공제 + 가산세(음수 0)", "금액": net_before_prepaid, "근거": "부가가치세법 제63조"},
        {"항목": "예정부과·예정신고·수시부과 세액 공제", "금액": prepaid_tax, "근거": "부가가치세법 제67조2항"},
        {"항목": "차가감 납부세액(음수면 환급세액)", "금액": net_tax, "근거": "부가가치세법 제67조2항"},
    ]

    if business_start is not None or closed_on is not None:
        steps.append({"항목": f"면제 판정용 환산 공급대가(12개월 환산, {환산_개월수}개월)", "금액": 면제_판정_공급대가, "근거": "부가가치세법 제69조3항"})
        if exempt:
            steps.append({"항목": f"납부의무 면제 여부(환산 공급대가 {면제_판정_공급대가:,}원, 기준 {exempt_threshold:,}원 미만)", "금액": "면제", "근거": "부가가치세법 제69조3항"})
        else:
            steps.append({"항목": f"납부의무 면제 여부(환산 공급대가 {면제_판정_공급대가:,}원, 기준 {exempt_threshold:,}원 미만)", "금액": "해당없음", "근거": "부가가치세법 제69조3항"})
    else:
        steps.append({"항목": f"납부의무 면제 여부(해당 과세기간 공급대가 {supply_incl_vat:,}원, 기준 {exempt_threshold:,}원 미만)", "금액": "면제" if exempt else "해당없음", "근거": "부가가치세법 제69조"})

    result = {
        "과세표준": tax_base,
        "납부세액": tax_due_display,
        "매입세금계산서등_공제": input_credit,
        "카드발행세액공제": card_credit,
        "가산세": total_penalties,
        **({"전자신고세액공제": filing_credit, "전자세금계산서발급세액공제": invoice_credit} if electronic else {}),
        "공제_합계": total_credits,
        "예정부과세액_공제": prepaid_tax,
        "차가감_납부세액": net_tax,
        "환급세액": refund,
        "납부의무_면제": exempt,
        "직전_연도_공급대가": prior_year_supply_incl_vat,
        "면제_기준": exempt_threshold,
        "면제_판정_공급대가": 면제_판정_공급대가,
        "환산_개월수": 환산_개월수,
        "단계별_계산": steps,
    }
    if exempt_reason:
        result["판단"] = exempt_reason
    if year <= 2021:
        result["주의"] = ("2021.6.30.까지 공급분은 종전 규정 — 업종별 부가가치율도 2021.7.1.에 바뀌었으므로(5~30% → 15~40%) 그 과세기간의 율을 넣어야 함. "
                        "종전 규정의 의제매입세액공제(음식점업 등)는 이 도구가 계산하지 않음")
    return _ok(result, "부가가치세법 제46조·제63조·제67조·제68조의2·제69조" + (", 법률 제17653호 부칙 제8조·제10조·제12조" if year <= 2021 else ""),
               산식="과세표준 = 공급대가 − 마일리지, 납부세액 = 과세표준 × 부가가치율 × 10%, 차가감 = max(0, 납부세액 − min(매입공제+카드공제" +
               ("+전자신고공제+전자세금계산서발급공제" if electronic else "") +
               ", 납부세액)) + 가산세 − 예정부과·수시부과세액(음수면 환급)" +
               (" (면제 — 납부세액 0)" if exempt else ""))


def vat_bad_debt_credit_impl(bad_debt_incl_vat, supply_receivable, recovered, reason, reason_date, receivable, sme, mortgage, supply_date, period) -> dict:
    """server.vat_bad_debt_credit의 본문(서명·설명은 그쪽 참조)."""
    from .server import _neg_err, _ok   # 순환 import 회피 — 호출 시점에 가져옴
    _e = _neg_err(("bad_debt_incl_vat", bad_debt_incl_vat, "대손금액(회수분이면 회수한 대손금액 — 회수는 recovered=True로 표시)"))
    if _e:
        return _e
    if not supply_receivable:
        return _ok({"대손세액": 0, "구분": "대상 아님", "회수": bool(recovered), "공급_대가_채권_여부": False},
                   "부가가치세법 제45조① — 재화·용역의 공급 대가가 아닌 채권은 대손세액공제 대상 아님")
    if recovered:
        세액 = V.bad_debt_vat(bad_debt_incl_vat)
        return _ok({"대손세액": 세액, "구분": "회수 — 매출세액에 가산", "회수": True, "매출세액_가산": 세액, "공급_대가_채권_여부": True},
                   "부가가치세법 제45조① 단서(회수한 대손금액에 관련된 대손세액은 회수한 날이 속하는 과세기간 매출세액에 더함)")

    # 대손 사유·확정일 확인
    if reason is None or reason_date is None:
        return _ok({"대손세액": V.bad_debt_vat(bad_debt_incl_vat), "구분": "공제 — 매출세액에서 뺌", "회수": False, "공급_대가_채권_여부": True,
                    "대손확정일": None, "공제_과세기간": None, "공제가능": None},
                   "부가가치세법 제45조① — 대손 사유·확정일을 확인하지 않음 — reason·reason_date를 주면 공제 과세기간을 판정")

    from datetime import date, timedelta
    from .engine.calc_deadline import after_months

    # 범위 밖·서로 맞지 않는 날짜(0.59.1): 신고 과세기간은 지원 범위(2016년) 이후 — 2026년 사유가 2027년에 확정되면 2027년 과세기간도 맞으므로 뒤쪽은 막지 않음.
    # 공급일은 대손 사유 발생일보다 앞(공급 전에는 그 공급대가 채권이 없음)
    if period is not None:
        _m = re.fullmatch(r"(\d{4})-([12])", str(period))
        _chk.need(_m is not None, f"period={period!r} — 과세기간은 'YYYY-1'(1기) 또는 'YYYY-2'(2기)로 넣으세요(예: 2025-2)")
        _chk.need(int(_m.group(1)) >= _chk.YEAR_MIN, f"period={period} — {_chk.YEAR_MIN}년 이후 과세기간만 지원(그 전 과세기간은 계산하지 않음)")
    _chk.to_date("reason_date", reason_date)
    if supply_date:
        _chk.need(_chk.to_date("supply_date", supply_date) <= _chk.to_date("reason_date", reason_date),
                  f"supply_date={supply_date} — 공급일이 대손 사유 발생일 reason_date={reason_date}보다 뒤. 공급 전에는 그 공급대가 채권이 없어 대손 사유가 생길 수 없음 — 날짜를 확인하세요")

    # 대손확정일 계산
    if reason == "부도":
        부도발생일 = date.fromisoformat(reason_date)
        # 부도발생일 다음 날부터 센 6개월의 말일(민법 제157조·제160조)이 지난 다음 날(법인령 제19조의2①9호) — 6.30. 부도면 12.31. 만료, 다음 해 1.1.
        대손확정일 = after_months(부도발생일, 6) + timedelta(days=1)
    else:
        대손확정일 = date.fromisoformat(reason_date)

    # 공제_과세기간 = 대손확정일이 속하는 과세기간
    d = 대손확정일
    if d.month <= 6:
        공제_과세기간 = f"{d.year}-1"
    else:
        공제_과세기간 = f"{d.year}-2"

    # 부도 사유 제한 검사
    if reason == "부도":
        if mortgage:
            # mortgage=True면 부도 사유 불가
            return _ok({"대손세액": 0, "구분": "공제 불가 — 대상 아님", "회수": False, "공급_대가_채권_여부": True,
                        "대손확정일": 대손확정일.isoformat(), "공제_과세기간": 공제_과세기간, "공제가능": False,
                        "사유": "저당권 설정(mortgage=True) — 부도 사유 불가"},
                       "부가가치세법 제45조① — 채무자 재산에 저당권이 설정된 경우 부도 사유로 대손세액 공제 불가")
        if receivable in ("외상매출금", "미수금") and not sme:
            # 외상매출금·미수금은 sme=True일 때만 부도 사유 인정
            return _ok({"대손세액": 0, "구분": "공제 불가 — 대상 아님", "회수": False, "공급_대가_채권_여부": True,
                        "대손확정일": 대손확정일.isoformat(), "공제_과세기간": 공제_과세기간, "공제가능": False,
                        "사유": "외상매출금·미수금은 중소기업(sme=True)일 때만 부도 사유 인정 — sme=False"},
                       "부가가치세법 제45조① — 외상매출금·미수금은 중소기업일 때만 부도 사유로 대손세액 공제 가능")

    # supply_date가 있으면 부가령 제87조② 기간 요건 검사
    공제가능 = True
    if supply_date:
        eligibility = V.bad_debt_eligible(supply_date, 공제_과세기간)
        if not eligibility["공제가능"]:
            공제가능 = False

    # period를 줬고 공제_과세기간과 다르면 대손세액 0 (단, period < 공제_과세기간이면 공제가능은 True 유지)
    대손세액 = 0
    사유 = None
    if 공제가능:
        if period is not None and period != 공제_과세기간:
            if period < 공제_과세기간:
                사유 = f"아직 대손 확정 전 — {공제_과세기간} 확정신고에서 공제"
            else:
                사유 = f"대손 확정 과세기간은 {공제_과세기간} — 그 기간 확정신고에서 공제했어야 함(경정청구 검토)"
                공제가능 = False
        else:
            대손세액 = V.bad_debt_vat(bad_debt_incl_vat)

    if not 공제가능:
        msg = "부가가치세법 제45조① — "
        if 사유:
            msg += 사유
        elif supply_date:
            msg += f"공급일부터 {eligibility['기간(년)']}년 경과 과세기간 안에 대손 확정되어야 함(부가령 제87조②)"
        else:
            msg += "공제 요건 미충족"
        return _ok({"대손세액": 0, "구분": "공제 불가 — 대상 아님", "회수": False, "공급_대가_채권_여부": True,
                    "대손확정일": 대손확정일.isoformat(), "공제_과세기간": 공제_과세기간, "공제가능": False,
                    "사유": 사유} if 사유 else
                   {"대손세액": 0, "구분": "공제 불가 — 대상 아님", "회수": False, "공급_대가_채권_여부": True,
                    "대손확정일": 대손확정일.isoformat(), "공제_과세기간": 공제_과세기간, "공제가능": False},
                   msg)

    # period 불일치로 대손세액 0이지만 공제가능은 True인 경우
    if 사유:
        return _ok({"대손세액": 0, "구분": "공제 대기 — 대손 확정 전", "회수": False, "공급_대가_채권_여부": True,
                    "대손확정일": 대손확정일.isoformat(), "공제_과세기간": 공제_과세기간, "공제가능": True,
                    "사유": 사유},
                   "부가가치세법 제45조① — " + 사유)

    return _ok({"대손세액": 대손세액, "구분": "공제 — 매출세액에서 뺌", "회수": False, "공급_대가_채권_여부": True,
                "대손확정일": 대손확정일.isoformat(), "공제_과세기간": 공제_과세기간, "공제가능": True},
               "부가가치세법 제45조①")


def vat_supply_timing_impl(transactions, business, period) -> dict:
    """server.vat_supply_timing의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok   # 순환 import 회피 — 호출 시점에 가져옴
    from .engine import calc_vat_timing as VT
    try:
        r, rows, 판단 = VT.judge(transactions, business, period)
    except VT.InputError as e:
        return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(e)]}
    # ── 계산식 단계: 거래별·공급시기별 금액(공급시기 판정 결과)을 입력으로, 기간별 합계는 그 행들의 합 ──
    계산식_입력: list[dict] = []
    기간행: dict[str, list[str]] = {}
    조회행: list[str] = []
    q = VT.parse_query(period, business.startswith("간이"))
    for n, row in enumerate(rows, 1):
        for m, it in enumerate(row["공급시기별"], 1):
            nm = f"거래{n}_공급{m}"
            계산식_입력.append({"이름": nm, "값": it["금액"],
                             "설명": f"{row['거래']} — 공급시기 {it['공급시기']} · {it['신고기간']} ({it['사유']}; {it['근거']})"})
            기간행.setdefault(it["신고기간"], []).append(nm)
            if q and q[0] <= date.fromisoformat(it["공급시기"]) <= q[1]:
                조회행.append(nm)
    계산식 = []
    기간이름: list[str] = []
    for k, (기간, 이름들) in enumerate(sorted(기간행.items()), 1):
        nm = "과세표준_" + re.sub(r"_+", "_", re.sub(r"[^가-힣A-Za-z0-9]", "_", 기간.split("(")[0])).strip("_")
        if nm in 기간이름:
            nm = f"{nm}_{k}"
        기간이름.append(nm)
        계산식.append({"이름": nm, "식": "+".join(이름들), "값": r["기간별_과세표준"][기간],
                     "설명": f"{기간} 과세표준(공급가액) 합계 — 이 기간에 공급시기가 든 거래 행의 합"})
    if 계산식:
        계산식.append({"이름": "거래_합계", "식": "+".join(기간이름), "값": r["거래_합계"], "설명": "모든 기간 합계"})
    if q:
        if 조회행:
            계산식.append({"이름": "조회기간_과세표준", "식": "+".join(조회행), "값": r["조회기간_과세표준"], "설명": f"조회기간 {r['조회기간']} 귀속 합계"})
        else:
            계산식_입력.append({"이름": "조회기간_과세표준", "값": 0, "설명": f"조회기간 {r['조회기간']} 귀속 공급 없음"})
    basis = "부가가치세법 제15조·제16조·제17조, 시행령 제28조·제29조·제30조, 시행규칙 제17조~제20조, 제5조①·제48조①·제66조①"
    if any(str(tx.get("종류", "")).replace(" ", "") in VT.DEEMED_KINDS for tx in transactions):
        basis += " / 간주공급: 부가가치세법 제10조③·⑤·제29조③4·5호, 시행령 제20조·제28조④·제60조①·제66조"
    return _ok(r, basis,
               거래별=rows, 판단=판단, 계산식_입력=계산식_입력, 계산식=계산식)


def vat_inventory_input_credit_impl(switch_date, items, value_added_rate, switch_reason) -> dict:
    """server.vat_inventory_input_credit의 본문(서명·설명은 그쪽 참조)."""
    from .server import _inventory_credit_error, _neg_err, _ok, _rows   # 순환 import 회피 — 호출 시점에 가져옴
    from .engine.calc_vat import inventory_input_credit

    negative = _neg_err(*(
        (f"items[{index}].{field}", row.get(field), field)
        for index, row in _rows(items) for field in ("취득가액", "매입세액", "경과과세기간수")
    )) if isinstance(items, list) else None
    if negative:
        return _inventory_credit_error(negative["문제"][0])
    try:
        result = inventory_input_credit(switch_date, items, value_added_rate, switch_reason)
    except ValueError as exc:
        return _inventory_credit_error(str(exc))

    rows = result["계산"]["자산별"]
    return _ok(
        result["결과"],
        "부가가치세법 제5조·제44조·제62조·제67조·제70조, 시행령 제66조·제86조, "
        "대통령령 제31445호 부칙 제1조·제15조, 시행규칙 제59조(별지 제18호서식)",
        계산=result["계산"],
        판단=[
            {"항목": row["항목"], "결론": row["제외사유"] or "재고매입세액 산정 대상"}
            for row in rows
        ],
        산식=result["산식"],
        주의=[
            "전환 직전 간이과세 확정신고에 별지 제18호서식을 첨부하세요. 승인된 금액을 "
            "승인일이 속하는 vat_return_general의 purchase_other_credit에 반영하세요.",
            "자산별 계산 결과의 원 미만을 버린 뒤 합산합니다.",
        ],
        한계=[
            "종전 업종별 부가가치율은 감가상각자산의 취득일 또는 그 밖의 자산의 전환 직전일이 "
            "속한 과세기간 기준입니다. 단일 입력값이므로 적용률이 다른 자산은 나누어 계산하세요.",
            "경과 과세기간은 취득부터 전환 직전까지 간이과세가 이어졌다고 보고 계산합니다. "
            "실제 과세기간 수가 다르면 감가상각자산별 경과과세기간수를 입력하세요.",
            "취득일은 공제계수의 적용 기준인 공급받은 날로 입력하세요. "
            "건설·제작 매입이 개정 경계를 걸치면 공급분별 적용 규정과 경과 과세기간을 확인하세요.",
        ],
    )


def vat_exempt_use_deemed_supply_impl(use_date, mode, assets, supplies) -> dict:
    """server.vat_exempt_use_deemed_supply의 본문(서명·설명은 그쪽 참조)."""
    from .server import _ok, _re_iso   # 순환 import 회피 — 호출 시점에 가져옴
    _chk.supported_year("use_date", use_date)
    if mode == "일부" and (supplies is None or not isinstance(supplies, dict) or "taxable" not in supplies or "exempt" not in supplies):
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["일부 전용 시 supplies={taxable, exempt} 필요"]}

    판단 = []
    자산별 = []
    간주시가_합 = 0

    for a in assets:
        구분 = a.get("구분", "")
        취득일 = str(a.get("취득일", ""))
        취득가액 = int(a.get("취득가액", 0) or 0)
        매입세액공제 = bool(a.get("매입세액공제", True))
        시가 = a.get("시가")
        취득구분 = a.get("취득구분", "자기매입")  # 기본: 자기매입
        if 취득구분 not in ("자기매입", "사업양수", "수출영세율"):
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"취득구분 '{취득구분}' — 허용값: 자기매입, 사업양수, 수출영세율"]}

        if 구분 not in ("건물", "구축물", "기타", "토지", "비상각"):
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"assets: 구분='{구분}'은(는) 허용값 아님 — '건물'|'구축물'|'기타'|'토지'|'비상각'"]}

        # 아직 취득하지 않은 재화는 면세사업에 쓸 수 없음 — 구분과 무관하게 서로 맞지 않는 입력(0.59.1, 상각 자산은 종전에도 아래 경과 계산에서 막음)
        if _re_iso.fullmatch(취득일[:10]) and 취득일[:10] > str(use_date)[:10]:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"자산 '{구분}': 취득일 {취득일}이 전용일 use_date={use_date}보다 뒤 — 취득 전에 면세사업에 쓸 수 없음. 날짜를 확인하세요"]}

        # 토지 제외
        if 구분 == "토지":
            자산별.append({"구분": 구분, "제외사유": "토지 — 면세 재화(부가법 제10조① 괄호)",
                           "근거": "부가법 제10조①"})
            판단.append({"항목": f"{구분} {취득일} 취득가액 {취득가액:,}원", "결론": "제외 — 토지(면세 재화)",
                         "근거": "부가법 제10조①"})
            continue

        # 매입세액공제 받지 않은 자산 제외 (자기매입만 해당, 사업양수·수출영세율은 제외)
        if not 매입세액공제 and 취득구분 == "자기매입":
            자산별.append({"구분": 구분, "제외사유": "매입세액공제 받지 않은 자산(부가법 제10조① 괄호)",
                           "근거": "부가법 제10조①"})
            판단.append({"항목": f"{구분} {취득일} 취득가액 {취득가액:,}원", "결론": "제외 — 매입세액공제 미수령 자산",
                         "근거": "부가법 제10조①"})
            continue

        # 취득구분에 따른 근거 표시
        if 취득구분 == "사업양수":
            판단.append({"항목": f"{구분} {취득일} 취득가액 {취득가액:,}원", "결론": "사업양수 재화 — 양도자가 매입세액 공제받은 재화(제10조①2호). 경과 과세기간은 사업을 양도한 자가 당초 취득한 날부터 셈 — 취득일에 양도자의 당초 취득일을 입력(부가46015-1921, 1999.7.3.)",
                         "근거": "부가가치세법 제10조①2호"})
        elif 취득구분 == "수출영세율":
            판단.append({"항목": f"{구분} {취득일} 취득가액 {취득가액:,}원", "결론": "수출영세율 재화 — 영세율 적용받은 재화(제10조①3호)",
                         "근거": "부가가치세법 제10조①3호"})

        # 비상각 재화
        if 구분 == "비상각":
            if 시가 is None:
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"assets: 비상각 자산은 시가 필수"]}
            간주시가 = int(시가)
            자산별.append({"구분": 구분, "경과과세기간수": 0, "간주시가": 간주시가})
            간주시가_합 += 간주시가
            판단.append({"항목": f"{구분} {취득일} 취득가액 {취득가액:,}원, 시가 {간주시가:,}원",
                         "결론": f"비상각 재화 — 시가 {간주시가:,}원 적용",
                         "근거": "부가령 제66조①"})
            continue

        # 감가상각자산
        체감률 = 0.05 if 구분 in ("건물", "구축물") else 0.25
        경과 = V.elapsed_periods(취득일, use_date)
        if 경과 < 0:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": [f"자산 '{구분}': 전용일이 취득일보다 앞섬"]}
        간주시가 = _trunc_won(max(0, _exact(취득가액) * (1 - _exact(체감률) * 경과)))
        자산별.append({"구분": 구분, "경과과세기간수": 경과, "간주시가": 간주시가})
        간주시가_합 += 간주시가
        판단.append({"항목": f"{구분} {취득일} 취득, 취득가액 {취득가액:,}원",
                     "결론": f"경과과세기간수 {경과}기, 간주시가 {취득가액:,}×(1−{체감률}×{경과})={간주시가:,}원",
                     "근거": "부가령 제66조①"})

    if mode == "전부":
        과세표준 = 간주시가_합
        면세비율 = None
    else:
        taxable = int(supplies.get("taxable", 0) or 0)
        exempt = int(supplies.get("exempt", 0) or 0)
        total = taxable + exempt
        면세비율 = exempt / total if total > 0 else 0
        if 면세비율 < 0.05:
            과세표준 = 0
            판단.append({"항목": "면세비율", "결론": f"{면세비율*100:.1f}% < 5% → 과세표준 0 (부가령 제66조③ 단서)",
                         "근거": "부가령 제66조③"})
        else:
            과세표준 = _trunc_won(간주시가_합, 면세비율)
            판단.append({"항목": "면세비율", "결론": f"면세 공급가액 {exempt:,} / 총 {total:,} = {면세비율*100:.1f}% ≥ 5%",
                         "근거": "부가령 제66조③"})

    계산 = {"자산별": 자산별}
    if mode == "일부":
        계산["면세비율"] = 면세비율

    return _ok({"과세표준": 과세표준},
               "부가가치세법 제10조①, 시행령 제66조",
               계산=계산,
               판단=판단,
               산식=("전부: 간주시가 합 = " + f"{간주시가_합:,}원" if mode == "전부" else
                     f"간주시가 합 {간주시가_합:,} × 면세비율 {면세비율*100:.1f}% = {과세표준:,}원"))
