"""국외특수관계인 지급이자 손금불산입의 적용 순서 — 과소자본(제22조)·소득 대비 과다이자(제24조)·혼성금융상품(제25조).

근거: 국제조세조정에 관한 법률 제22조·제24조·제25조·제26조, 시행령 제54조·제55조.
제22조 금액은 thin_capitalization 결과를 받는다. 국외지배주주·국외특수관계인 해당 여부, 혼성금융상품 해당 여부는 조문 MCP(korean-tax-mcp)에서 확인한 값을 받는다.
"""
from fractions import Fraction

from .inputs import need

_FIRST, _LAST = 2022, 2027       # 조정소득금액 음수는 영으로 봄(시행령 제54조제4항, 2022.2.15. 신설) 뒤의 사업연도


def excess_interest_limits(year: int, interest_paid: int, interest_received: int, income: int, depreciation: int,
                           thin_cap_disallowed: int = 0, hybrid_untaxed: int = 0, financial: bool = False) -> dict:
    need(type(year) is int and _FIRST <= year <= _LAST, f"year는 {_FIRST}~{_LAST}(사업연도)")
    need(all(type(v) is int and v >= 0 for v in (interest_paid, interest_received, depreciation, thin_cap_disallowed, hybrid_untaxed)),
         "interest_paid·interest_received·depreciation·thin_cap_disallowed·hybrid_untaxed는 0 이상의 정수(원)")
    need(type(income) is int, "income(각 사업연도의 소득금액, 원)은 정수 — 결손이면 음수")
    판단, 주의 = [], []
    순이자 = max(interest_paid - interest_received, 0)                      # 시행령 제54조①: 음수면 영
    조정소득 = max(income + depreciation + 순이자, 0)                        # 법 제24조①2호, 시행령 제54조④: 음수면 영
    한도 = int(Fraction(조정소득) * 30 // 100)
    if financial:
        소득대비 = 0
        판단.append({"항목": "소득 대비 과다이자(제24조)", "결론": "금융 및 보험업을 하는 내국법인(금융지주회사가 아닌 지주회사는 제외)에는 적용하지 않음 — 넣은 대로", "근거": "국제조세조정에 관한 법률 제24조제3항, 시행령 제55조"})
    else:
        소득대비 = max(순이자 - 한도, 0)
        판단.append({"항목": "소득 대비 과다이자(제24조)", "결론": f"순이자비용 {순이자:,}원 − 조정소득금액 {조정소득:,}원 × 30%({한도:,}원) = {소득대비:,}원" + (" — 한도 안" if not 소득대비 else ""),
                     "근거": "국제조세조정에 관한 법률 제24조제1항·제2항, 시행령 제54조"})
    if thin_cap_disallowed and 소득대비:
        적용 = "제22조" if thin_cap_disallowed >= 소득대비 else "제24조"
        판단.append({"항목": "제22조와 제24조가 동시에 적용", "결론": f"제22조 {thin_cap_disallowed:,}원, 제24조 {소득대비:,}원 — 손금불산입액이 크게 계산되는 하나만 적용"
                     + ("(같으면 제22조)" if thin_cap_disallowed == 소득대비 else "") + f" → {적용}", "근거": "국제조세조정에 관한 법률 제26조제1항"})
    else:
        적용 = "제22조" if thin_cap_disallowed else ("제24조" if 소득대비 else None)
    불산입 = {"제22조": thin_cap_disallowed, "제24조": 소득대비, None: 0}[적용]
    처분 = {"제22조": "배당 또는 기타사외유출(시행령으로 정하는 바에 따라 — thin_capitalization 결과의 소득처분)", "제24조": "기타사외유출", None: None}[적용]
    순서 = [{"순서": 1, "규정": "제22조(출자금액 대비 과다차입금) 또는 제24조(소득 대비 과다이자)", "금액": 불산입, "적용": 적용 or "해당 없음", "소득처분": 처분}]
    if hybrid_untaxed:
        순서.append({"순서": 2, "규정": "제25조(혼성금융상품)", "금액": hybrid_untaxed, "적용": "적정기간 종료일이 속하는 사업연도에 익금산입(넣은 금액)", "소득처분": "기타사외유출"})
        주의.append("제25조 익금산입액은 넣은 값 그대로임 — 제22조·제24조로 이미 손금불산입한 이자와 겹치는 부분의 처리, 익금산입에 따르는 이자 상당액(제25조제2항 후단)은 이 도구가 계산하지 않음. 조문 MCP에서 확인")
    순서.append({"순서": len(순서) + 1, "규정": "제6조·제7조(정상가격에 의한 과세조정), 법인세법 제28조(지급이자 손금불산입), 법인세법 제40조의 손금 귀속사업연도 규정 중 대통령령으로 정하는 것",
               "적용": "위 규정을 먼저 적용한 뒤 남은 이자에 적용"})
    판단.append({"항목": "적용 순서", "결론": "제22조 또는 제24조 → 제25조 → 제6조·제7조, 법인세법 제28조 등", "근거": "국제조세조정에 관한 법률 제26조제2항·제3항"})
    주의 += ["조정소득금액의 소득금액은 제6조·제7조·제22조·제23조·제25조, 법인세법 제28조 등을 적용하기 전의 각 사업연도 소득금액, 감가상각비는 법인세법 제23조에 따라 손비로 계상한 금액(시행령 제54조제3항) — 넣은 income·depreciation이 그 금액인지 확인",
             "서로 다른 이자율이 함께 있으면 높은 이자율부터, 이자율이 같으면 차입시기가 늦은 차입금부터 손금불산입(제24조제4항, 시행령 제54조제5항) — 차입별 배분은 이 도구가 하지 않음",
             "제22조에는 국외지배주주의 지급보증으로 제3자에게서 차입한 금액의 이자도 들어가지만(제22조제2항제3호) 제24조의 순이자비용은 국외특수관계인에게 지급한 이자만 셈 — 두 금액의 대상 이자가 다를 수 있음",
             "국외특수관계인·국외지배주주 해당 여부와 제3자 개입 차입(제23조)은 조문 MCP(korean-tax-mcp)에서 확인. 제22조 금액은 thin_capitalization으로 계산"]
    return {"결과": {"순이자비용": 순이자, "조정소득금액": 조정소득, "제24조 한도(30%)": 한도, "제24조 손금불산입액": 소득대비, "제22조 손금불산입액": thin_cap_disallowed,
                     "적용 규정": 적용 or "해당 없음", "손금불산입액": 불산입, "소득처분": 처분, "적용 순서": 순서},
            "판단": 판단, "계산": {"순이자비용": f"max({interest_paid:,} − {interest_received:,}, 0)", "조정소득금액": f"max({income:,} + 감가상각비 {depreciation:,} + 순이자비용 {순이자:,}, 0)"},
            "주의": 주의, "근거": "국제조세조정에 관한 법률 제22조·제24조·제25조·제26조, 시행령 제54조·제55조"}
