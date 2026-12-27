"""도구 검색에 쓰는 별칭과 검색어·설명문 처리 규칙을 담는다. 공용 호출 장치와 등록 순서는 server.py에 있다."""
import re


_VEHICLE_ACQUISITION_ALIASES = (
    "차량 취득세", "자동차 취득세", "중고차 취득세", "신차 취득세", "승용차 취득세", "경차 취득세",
    "다자녀 차량 취득세", "다자녀 자동차 취득세", "다자녀 취득세",
    "차량 이전등록 취득세", "자동차 이전등록 취득세", "차량 매매 취득세", "자동차 매매 취득세", "중고차 매매 취득세",
)


_TOOL_ALIASES: dict[str, list[str]] = {
    **dict.fromkeys(_VEHICLE_ACQUISITION_ALIASES, ["vehicle_acquisition_tax"]),
    "해외부동산등명세": ["overseas_reporting_obligations"], "해외부동산 명세": ["overseas_reporting_obligations"], "해외신탁명세": ["overseas_reporting_obligations"],
    "해외신탁 명세": ["overseas_reporting_obligations"], "해외 자산 신고": ["overseas_reporting_obligations"],
    "임시유보": ["tp_adjustment_followup"], "이전소득금액": ["tp_adjustment_followup"], "대응조정": ["tp_adjustment_followup"],
    "과다이자": ["excess_interest_limits"], "과다 지급이자": ["excess_interest_limits"], "혼성금융상품": ["hybrid_instrument_interest", "excess_interest_limits"], "혼성금융상품 이자": ["hybrid_instrument_interest"],
    "법인지방소득세": ["corporate_local_income_tax"], "주민세": ["resident_tax_business"], "사업소분": ["resident_tax_business"], "종업원분": ["resident_tax_business"],
    "취득세": ["acquisition_tax"], "부동산 취득세": ["acquisition_tax"], "토지 취득세": ["acquisition_tax"], "상가 취득세": ["acquisition_tax"],
    "과점주주": ["deemed_acquisition_majority_shareholder"], "간주취득": ["deemed_acquisition_majority_shareholder"],
    "재산세": ["residential_property_tax"], "주택 재산세": ["residential_property_tax"],
    "상가 재산세": ["nonresidential_property_tax"], "토지 재산세": ["nonresidential_property_tax"],
    "건축물 재산세": ["nonresidential_property_tax"], "상가 건물 재산세": ["nonresidential_property_tax"],
    "세부담상한": ["residential_property_tax"], "과세표준상한": ["residential_property_tax"],
    "신용카드 소득공제": ["credit_card_deduction"],
    "신용카드 등 사용금액 소득공제": ["credit_card_deduction"],
    "신용카드 공제": ["credit_card_deduction"],
    "현금영수증 공제": ["credit_card_deduction"],
    "체크카드 공제": ["credit_card_deduction"],
    "전통시장 소득공제": ["credit_card_deduction"],
    "대중교통 공제": ["credit_card_deduction"],
    "문화체육 공제": ["credit_card_deduction"],
    "credit card deduction": ["credit_card_deduction"],
    "cash receipt deduction": ["credit_card_deduction"],
    "해외직접투자 신고": ["foreign_exchange_reporting"], "외국환 신고": ["foreign_exchange_reporting"], "해외직접투자": ["foreign_exchange_reporting"],
    "청산보고": ["foreign_exchange_reporting"], "외화증권취득보고": ["foreign_exchange_reporting"], "해외법인 청산": ["foreign_exchange_reporting"],
    "외국환거래": ["foreign_exchange_reporting"], "해외법인 신고": ["foreign_exchange_reporting"], "외국환은행 신고": ["foreign_exchange_reporting"],
    "양도세": ["capital_gains_income", "capital_gains_tax"], "양도소득세": ["capital_gains_income", "capital_gains_tax"],
    "단기 양도": ["capital_gains_tax"], "미등기": ["capital_gains_tax"], "비사업용 토지": ["capital_gains_tax", "capital_gains_income"],
    "집 팔": ["capital_gains_income"], "아파트 매도": ["capital_gains_income"], "1세대1주택": ["capital_gains_income"],
    "다주택 중과": ["capital_gains_income", "capital_gains_tax"], "다주택자": ["capital_gains_income", "capital_gains_tax"],
    "조정대상지역": ["capital_gains_income", "capital_gains_tax"], "중과세율": ["capital_gains_tax", "capital_gains_income"],
    "고가주택": ["capital_gains_income"], "장기보유특별공제": ["capital_gains_income"], "부담부증여": ["capital_gains_income", "gift_tax"],
    "청산": ["liquidation_income"], "해산": ["liquidation_income"], "잔여재산": ["liquidation_income", "deemed_dividend_capital_reduction"],
    "보험차익": ["asset_grant_reserve"], "국고보조금": ["asset_grant_reserve"], "공사부담금": ["asset_grant_reserve"],
    "일시상각충당금": ["asset_grant_reserve"], "압축기장충당금": ["asset_grant_reserve"],
    "차가감소득금액": ["income_adjustment_total"], "각사업연도소득": ["income_adjustment_total", "corporate_tax"],
    "세무조정 합계": ["income_adjustment_total"], "소득금액조정합계표": ["income_adjustment_total"],
    "접대비": ["entertainment_adjustment"], "기업업무추진비": ["entertainment_adjustment"],
    "연말정산": ["wage_income_tax", "special_tax_credit", "personal_deduction", "earned_income_gross_pay"],
    "월정액급여": ["earned_income_gross_pay"], "비과세 근로소득": ["earned_income_gross_pay"], "식대": ["earned_income_gross_pay"],
    "가지급금": ["nonbusiness_interest_disallowance", "deemed_interest"], "업무무관": ["nonbusiness_interest_disallowance"],
    "지급이자 손금불산입": ["nonbusiness_interest_disallowance"], "채권자불분명": ["nonbusiness_interest_disallowance"],
    "건설자금이자": ["nonbusiness_interest_disallowance"], "가수금": ["nonbusiness_interest_disallowance"], "급료 가불": ["nonbusiness_interest_disallowance"],
    "기업구매자금": ["nonbusiness_interest_disallowance"], "미지급소득 대납": ["nonbusiness_interest_disallowance"],
    "대도시 중과": ["acquisition_tax"], "대도시 취득세": ["acquisition_tax"],
    "가업상속 사후관리": ["inheritance_tax"], "가업상속공제 추징": ["inheritance_tax"],
    "인정이자": ["deemed_interest"], "간주임대료": ["housing_deemed_rent_income", "vat_deemed_rent", "corporate_deemed_rent_income"],
    "주택 부수토지": ["vat_housing_land_rent_split"], "겸용주택 임대": ["vat_housing_land_rent_split"],
    "부수토지 면세 초과": ["vat_housing_land_rent_split"], "주택 임대 부가세": ["vat_housing_land_rent_split"],
    "상가주택 월세 안분": ["vat_housing_land_rent_split"], "mixed-use rental vat": ["vat_housing_land_rent_split"],
    "excess appurtenant land": ["vat_housing_land_rent_split"],
    "주택 임대 보증금": ["housing_deemed_rent_income"], "전세 보증금 소득세": ["housing_deemed_rent_income"], "주택임대": ["housing_rental_income", "housing_deemed_rent_income"],
    "월세": ["rent_tax_credit"], "월세 세액공제": ["rent_tax_credit"], "월세액": ["rent_tax_credit"], "rent tax credit": ["rent_tax_credit"],
    "주택임대소득": ["housing_rental_income"], "월세 소득세": ["housing_rental_income"], "분리과세 주택임대": ["housing_rental_income"],
    "1주택 비과세 임대": ["housing_rental_income"], "임대사업자 등록": ["housing_rental_income"], "2천만원 이하 임대": ["housing_rental_income"],
    "비주택 임대": ["commercial_rental_income"], "비주택 임대소득": ["commercial_rental_income"],
    "상가 임대소득": ["commercial_rental_income"], "상가 간주임대료": ["commercial_rental_income"],
    "상가 보증금 간주임대료": ["commercial_rental_income"],
    "비주택 간주임대료": ["commercial_rental_income"],
    "선세금": ["commercial_rental_income"],
    "임대보증금 간주임대료": ["commercial_rental_income"],
    "부동산임대 총수입금액": ["commercial_rental_income"],
    "commercial deemed rent": ["commercial_rental_income"],
    "prepaid commercial rent": ["commercial_rental_income"],
    "임대보증금": ["corporate_deemed_rent_income", "vat_deemed_rent"], "상속세": ["inheritance_tax", "inheritance_gift_valuation"],
    "증여세": ["gift_tax", "inheritance_gift_valuation"], "재산평가": ["inheritance_gift_valuation"], "시가": ["inheritance_gift_valuation"],
    "무상주": ["deemed_dividend_bonus_shares"], "감자": ["deemed_dividend_capital_reduction"], "의제배당": ["deemed_dividend_bonus_shares", "deemed_dividend_capital_reduction"],
    "금융소득": ["financial_income_aggregate"], "그로스업": ["financial_income_aggregate"], "gross-up": ["financial_income_aggregate"],
    "배당세액공제": ["dividend_tax_credit"], "비교산출세액": ["dividend_tax_credit"], "비교과세": ["dividend_tax_credit"], "금융소득 종합과세 산출세액": ["dividend_tax_credit", "financial_income_aggregate"],
    "결손금": ["income_loss_offset", "loss_carryforward_limit"], "이월결손금": ["loss_carryforward_limit", "income_loss_offset"],
    "연금저축": ["pension_account_withdrawal", "pension_income"], "연금수령한도": ["pension_account_withdrawal"], "IRP": ["pension_account_withdrawal"],
    "퇴직금": ["retirement_income_tax", "retirement_allowance_adjustment"], "퇴직소득": ["retirement_income_tax"],
    "내용연수 변경": ["depreciation_adjustment"], "상각방법 변경": ["depreciation_adjustment"],
    "감가상각 변경": ["depreciation_adjustment"], "생산량비례법 변경": ["depreciation_adjustment"],
    "depreciation method change": ["depreciation_adjustment"], "units of production": ["depreciation_adjustment"],
    "감가상각": ["depreciation_adjustment"], "수선비 역산": ["depreciation_adjustment"], "즉시상각의제": ["depreciation_adjustment"], "대손": ["bad_debt_adjustment", "bad_debt_allowance", "vat_bad_debt_credit"],
    "재고자산": ["inventory_valuation_adjustment"], "업무용승용차": ["business_car_expense"], "법인차": ["business_car_expense"],
    "기부금": ["donation_limit"], "최저한세": ["minimum_tax", "minimum_tax_adjustment"], "외국납부세액": ["foreign_tax_credit"],
    "사실과 다른 회계처리": ["corporate_tax"], "재해손실": ["disaster_loss_credit"], "부당행위": ["unfair_transaction", "deemed_interest"], "특수관계": ["related_judge", "kinship_check"],
    "친족": ["kinship_check"], "일감몰아주기": ["tunnelling_gift_nts", "tunnelling_gift", "dominant_shareholder"],
    "가산세": ["underreporting_penalty", "late_payment_penalty", "invoice_penalty", "nofiling_penalty"], "무신고": ["nofiling_penalty"], "기한후신고": ["nofiling_penalty", "amended_return_timing_compare"], "수정신고": ["amended_return_timing_compare", "underreporting_penalty"], "수정신고 시점": ["amended_return_timing_compare"], "수정신고 시점 비교": ["amended_return_timing_compare"], "납부지연": ["late_payment_penalty"],
    "원천징수 납부지연": ["withholding_late_payment_penalty"], "원천징수 납부지연가산세": ["withholding_late_payment_penalty"],
    "원천징수 가산세": ["withholding_late_payment_penalty"], "원천징수납부 불성실": ["withholding_late_payment_penalty"],
    "원천세 가산세": ["withholding_late_payment_penalty"], "원천세 납부지연": ["withholding_late_payment_penalty"],
    "제47조의5": ["withholding_late_payment_penalty"],
    "지방세 제척기간": ["local_assessment_limitation"], "지방세 부과제척기간": ["local_assessment_limitation"],
    "지방세 경정청구": ["local_refund_claim_deadline"], "지방세환급가산금": ["local_tax_refund_interest"], "지방세 환급가산금": ["local_tax_refund_interest"],
    "지방세 가산세": ["local_tax_penalty"], "취득세 가산세": ["local_tax_penalty"],
    "재산세 가산세": ["local_tax_penalty"], "지방세 무신고": ["local_tax_penalty"],
    "지방세 과소신고": ["local_tax_penalty"], "지방세 납부지연": ["local_tax_penalty"],
    "지방소득세 가산세": ["withholding_late_payment_penalty", "local_tax_penalty"], "특별징수 납부지연": ["withholding_late_payment_penalty"],
    "특별징수 가산세": ["withholding_late_payment_penalty"],
    "세금계산서": ["invoice_penalty", "vat_input_tax_deduction"], "공통매입세액": ["common_input_tax", "vat_common_input_allocation", "input_tax_recalculation"],
    "면세전용": ["vat_exempt_use_deemed_supply"], "간주공급": ["vat_deemed_supply_items", "vat_exempt_use_deemed_supply"],
    "세무조정 다년도": ["tax_adjustment_schedule"], "유보 잔액": ["tax_adjustment_schedule", "provision_reserve_ledger"], "소득금액조정합계표": ["tax_adjustment_schedule"],
    "각 사업연도 소득": ["tax_adjustment_schedule"], "자본금과 적립금 조정명세서": ["tax_adjustment_schedule"],
    "중소기업 판정": ["sme_status"], "중소기업 범위": ["sme_status"], "중소기업 졸업": ["sme_status"], "유예기간": ["sme_status"], "소기업 판정": ["sme_status"], "관계기업": ["sme_status"],
    "창업감면": ["startup_tax_reduction"], "창업중소기업": ["startup_tax_reduction"], "청년창업": ["startup_tax_reduction"], "창업벤처": ["startup_tax_reduction"], "벤처기업 감면": ["startup_tax_reduction"],
    "위탁제조": ["startup_tax_reduction"], "특별세액감면": ["sme_special_tax_reduction"], "중소기업 감면": ["sme_special_tax_reduction", "startup_tax_reduction"], "소기업": ["sme_special_tax_reduction"],
    "초과인출금": ["excess_withdrawal_interest"], "가사관련경비": ["excess_withdrawal_interest"], "개인사업자 지급이자": ["excess_withdrawal_interest"], "부채 초과": ["excess_withdrawal_interest"],
    "적격합병": ["qualified_merger_asset_adjustment"], "자산조정계정": ["qualified_merger_asset_adjustment"], "합병 자산": ["qualified_merger_asset_adjustment"],
    "소급공제": ["loss_carryback_refund", "personal_loss_carryback_refund", "loss_carryback_reassessment"], "결손금 환급": ["loss_carryback_refund", "personal_loss_carryback_refund"], "결손금 소급": ["loss_carryback_refund", "personal_loss_carryback_refund"],
    "개인 결손금 소급공제": ["personal_loss_carryback_refund"], "소급공제 이월공제 비교": ["loss_carryback_vs_carryforward"], "결손금 유불리": ["loss_carryback_vs_carryforward"], "소급공제 유불리": ["loss_carryback_vs_carryforward"], "소급공제 경정": ["loss_carryback_reassessment"], "환급취소세액": ["loss_carryback_reassessment"],
    "이월결손금 추적": ["loss_carryforward_ledger"], "결손금 잔액": ["loss_carryforward_ledger"], "결손금 소멸": ["loss_carryforward_ledger"], "이월결손금": ["loss_carryforward_ledger", "loss_carryforward_limit"],
    "해외법인 청산": ["foreign_subsidiary_liquidation", "foreign_exchange_reporting"], "자회사 청산 손실": ["foreign_subsidiary_liquidation"], "투자주식 손실": ["foreign_subsidiary_liquidation"],
    "정상가격 범위": ["arm_length_range"], "사분위": ["arm_length_range"], "사분위 계산법": ["arm_length_range", "tp_comparable_screen"], "quartile": ["arm_length_range"], "이전가격 조정액": ["arm_length_range"], "비교대상 이익률": ["arm_length_range", "tp_comparable_screen"], "비교대상 선정": ["tp_comparable_screen"], "비교기업": ["kr_comparable_candidates", "tp_comparable_screen"], "국내 비교기업": ["kr_comparable_candidates", "kr_comparable_profile_compare"], "프로필 비교": ["kr_comparable_profile_compare"], "기능 자산 위험 비교": ["kr_comparable_profile_compare"], "비교가능성 비교": ["kr_comparable_profile_compare"], "후보 비교": ["kr_comparable_profile_compare"], "비교기업 후보": ["kr_comparable_candidates"], "업종 코드": ["ksic_lookup"], "산업분류": ["ksic_lookup"], "표준산업분류": ["ksic_lookup"], "업종코드 찾기": ["ksic_lookup"], "전자공시 재무": ["kr_comparable_candidates"], "공시 재무제표": ["kr_comparable_candidates"], "감사보고서 재무": ["kr_comparable_candidates"], "특정외국법인 배당": ["cfc_actual_dividend"], "배당간주 실제 배당": ["cfc_actual_dividend"], "특정외국법인 주식 양도": ["cfc_share_disposal"], "통고처분": ["tax_crime_settlement_amount"], "벌금상당액": ["tax_crime_settlement_amount"], "조세범칙": ["tax_crime_settlement_amount"], "스크리닝": ["tp_comparable_screen"], "탈락 사유": ["tp_comparable_screen"], "벤치마크": ["tp_comparable_screen"],
    "마일리지충당부채": ["provision_reserve_ledger"], "포인트충당부채": ["provision_reserve_ledger"], "판매보증충당부채": ["provision_reserve_ledger"],
    "충당부채": ["provision_reserve_ledger"], "유효기간 소멸": ["provision_reserve_ledger"], "마일리지 유보": ["provision_reserve_ledger"],
    "마일리지": ["vat_tax_base_adjustments", "provision_reserve_ledger"], "포인트 결제": ["vat_tax_base_adjustments"], "반품": ["vat_tax_base_adjustments"], "환입": ["vat_tax_base_adjustments"],
    "매출에누리": ["vat_tax_base_adjustments"], "판매장려금": ["vat_tax_base_adjustments"], "매출할인": ["vat_tax_base_adjustments"],
    "의제매입": ["vat_deemed_input_credit"], "농산물": ["vat_deemed_input_credit"], "간이과세": ["simplified_vat_return", "vat_simplified_taxpayer"],
    "신용카드매출": ["vat_card_sales_credit"], "일괄공급": ["bundled_supply_split"], "토지 건물 안분": ["bundled_supply_split"],
    "공급시기": ["vat_supply_timing"], "직매장반출": ["vat_supply_timing"], "사업상증여": ["vat_supply_timing", "vat_deemed_supply_items"], "장기할부": ["vat_supply_timing"], "중간지급조건부": ["vat_supply_timing"],
    "완성도기준": ["vat_supply_timing"], "선발급": ["vat_supply_timing"], "세금계산서 먼저": ["vat_supply_timing"],
    "예정신고 귀속": ["vat_supply_timing"], "과세기간 귀속": ["vat_supply_timing"],
    "비거주자": ["nonresident_withholding"], "원천징수": ["withholding_tax", "nonresident_withholding", "daily_worker_withholding"], "협찬비 원천징수": ["payment_withholding_rows"], "여러 명 원천징수": ["payment_withholding_rows"], "지급 행 묶음": ["payment_withholding_rows"],
    "일용": ["daily_worker_withholding"], "추계": ["estimated_business_income"], "경비율": ["estimated_business_income"],
    "인적공제": ["personal_deduction"], "자녀세액공제": ["child_tax_credit"], "자녀공제": ["child_tax_credit", "personal_deduction", "inheritance_tax"],
    "출산공제": ["child_tax_credit"], "출생": ["child_tax_credit"], "입양": ["child_tax_credit"], "손자녀": ["child_tax_credit"],
    "다자녀": ["child_tax_credit"], "자녀 세액": ["child_tax_credit"], "의료비": ["special_tax_credit"], "교육비": ["special_tax_credit"], "보험료": ["special_tax_credit"],
    "기타소득": ["other_income_aggregate"], "종교인소득": ["religious_income"], "종교인": ["religious_income"], "목사": ["religious_income"], "사례비": ["religious_income"], "승려": ["religious_income"], "복권": ["other_income_aggregate"], "강연료": ["other_income_aggregate"],
    "소멸시효": ["collection_prescription"], "징수권 소멸시효": ["collection_prescription"], "시효 중단": ["collection_prescription"], "시효 정지": ["collection_prescription"],
    "납세의무 성립": ["tax_accrual_date"], "성립일": ["tax_accrual_date", "assessment_limitation"], "성립시기": ["tax_accrual_date"], "납세의무 확정": ["tax_accrual_date"],
    "부가가치세 과세기간": ["vat_period_due"], "부가세 신고기한": ["vat_period_due"], "부가가치세 신고기한": ["vat_period_due"], "예정신고기한": ["vat_period_due"],
    "예정고지": ["vat_period_due"], "예정부과": ["vat_period_due"], "폐업 부가가치세 신고": ["vat_period_due"], "최초 과세기간": ["vat_period_due"],
    "연금소득": ["pension_income"], "제척기간": ["assessment_limitation"], "과소자본": ["thin_capitalization"],
    "국세환급가산금": ["national_tax_refund_interest"], "환급가산금": ["national_tax_refund_interest"],
    "경정청구": ["refund_claim_deadline", "refund_claim_benefit", "assessment_limitation"], "경정청구 실익": ["refund_claim_benefit"], "경정청구 환급액": ["refund_claim_benefit"], "후발적 경정청구": ["refund_claim_deadline"], "제45조의2": ["refund_claim_deadline"],
    "법정신고기한": ["refund_claim_deadline", "assessment_limitation"], "기한의 특례": ["refund_claim_deadline", "assessment_limitation"],
    "기한 특례": ["refund_claim_deadline", "assessment_limitation"], "신고기한 공휴일": ["refund_claim_deadline"],
    "수입배당금": ["dividend_received_deduction"], "엑셀": ["verify_workbook", "export_workbook"], "서식": ["export_workbook"], "법정서식": ["export_workbook"], "별지 서식": ["export_workbook"], "신고 서식": ["export_workbook"],
    "excel": ["verify_workbook", "export_workbook"], "xlsx": ["verify_workbook", "export_workbook"], "workings": ["verify_workbook", "export_workbook"], "spreadsheet": ["verify_workbook", "export_workbook"],
    "workbook": ["verify_workbook", "export_workbook"], "statutory form": ["export_workbook"], "return form": ["export_workbook"], "검산": ["verify_workbook"], "엑셀 검증": ["verify_workbook", "export_workbook"], "엑셀 대조": ["verify_workbook", "export_workbook"],
    "verify": ["verify_workbook"], "tool check": ["verify_workbook"], "계산 근거": ["verify_workbook", "export_workbook"], "스프레드시트": ["verify_workbook", "export_workbook"], "워크북": ["verify_workbook", "export_workbook"], "신고서 검토": ["return_precheck", "precheck_schema"],
    "비상장주식 상속": ["unlisted_stock_valuation", "inheritance_tax"],
    "비상장주식 증여": ["unlisted_stock_valuation", "gift_tax"],
    "국세 우선": ["tax_priority_distribution"], "국세우선권": ["tax_priority_distribution"], "당해세": ["tax_priority_distribution"],
    "법정기일": ["tax_priority_distribution"], "배당표": ["tax_priority_distribution"], "배당 순위": ["tax_priority_distribution"], "매각대금 배분": ["tax_priority_distribution"],
    "경매": ["tax_priority_distribution"], "공매": ["tax_priority_distribution"], "매각대금": ["tax_priority_distribution"],
    "압류선착": ["tax_priority_distribution"], "저당권": ["tax_priority_distribution"], "전세권": ["tax_priority_distribution"],
    "소액임차": ["tax_priority_distribution"], "최우선변제": ["tax_priority_distribution"], "임금채권": ["tax_priority_distribution"],
    # 평소 말(처음 쓰는 사람 점검 2026-10-30): 연봉·월급·프리랜서·배당 같은 생활어
    "연봉": ["wage_income_tax", "earned_income_gross_pay"], "월급": ["wage_income_tax", "earned_income_gross_pay"],
    "직장인": ["wage_income_tax", "earned_income_gross_pay"], "근로자 세금": ["wage_income_tax"], "급여 세금": ["wage_income_tax"],
    "근로소득": ["wage_income_tax", "earned_income_gross_pay"], "총급여": ["wage_income_tax", "earned_income_gross_pay"],
    "프리랜서": ["estimated_business_income", "withholding_tax", "income_tax"], "3.3%": ["withholding_tax", "estimated_business_income"],
    "3.3": ["withholding_tax", "estimated_business_income"], "사업소득": ["estimated_business_income", "income_loss_offset", "income_tax"],
    "종합소득세": ["income_tax", "estimated_business_income", "financial_income_aggregate"], "종소세": ["income_tax", "estimated_business_income"],
    "배당": ["financial_income_aggregate", "dividend_tax_credit"], "이자소득": ["financial_income_aggregate"], "예금이자": ["financial_income_aggregate"],
    "종합과세": ["financial_income_aggregate", "dividend_tax_credit"], "2천만원 초과": ["financial_income_aggregate", "dividend_tax_credit"],
    "2천만 원 초과": ["financial_income_aggregate", "dividend_tax_credit"], "금융소득종합과세": ["financial_income_aggregate", "dividend_tax_credit"],
    "증여": ["gift_tax", "inheritance_gift_valuation"], "상속": ["inheritance_tax", "inheritance_gift_valuation"],
    "법인세": ["corporate_tax", "income_adjustment_total"], "퇴직소득세": ["retirement_income_tax", "executive_retirement_limit"],
    "임원 퇴직": ["executive_retirement_limit"],
    "임원 퇴직소득 한도": ["executive_retirement_limit"],
    "퇴직소득 한도초과": ["executive_retirement_limit"],
    "executive severance": ["executive_retirement_limit"],
    # 0.25.5 — 소득처분·인정상여·재정산·업무무관 경비·부가가치세 묶음(통합 시나리오에서 find_tool이 못 찾던 말)
    "소득처분": ["income_adjustment_total", "deemed_bonus_resettlement"], "상여 처분": ["deemed_bonus_resettlement", "income_adjustment_total"],
    "인정상여": ["deemed_bonus_resettlement", "earned_income_gross_pay", "income_adjustment_total"], "대표자 상여": ["deemed_bonus_resettlement", "income_adjustment_total"],
    "재정산": ["deemed_bonus_resettlement"], "연말정산 재정산": ["deemed_bonus_resettlement"], "소득금액변동": ["deemed_bonus_resettlement"],
    "추가 원천징수": ["deemed_bonus_resettlement"], "추가 납부 원천세": ["deemed_bonus_resettlement"],
    "세무조정": ["income_adjustment_total", "entertainment_adjustment", "depreciation_adjustment"], "손금불산입": ["income_adjustment_total", "nonbusiness_interest_disallowance", "entertainment_adjustment"],
    "업무무관 경비": ["income_adjustment_total", "deemed_bonus_resettlement", "nonbusiness_interest_disallowance"], "업무무관 비용": ["income_adjustment_total", "deemed_bonus_resettlement", "nonbusiness_interest_disallowance"],
    "개인 경비": ["income_adjustment_total", "deemed_bonus_resettlement", "nonbusiness_interest_disallowance"], "개인적 지출": ["income_adjustment_total", "deemed_bonus_resettlement"],
    "사적 경비": ["income_adjustment_total", "deemed_bonus_resettlement"], "사적 사용": ["income_adjustment_total", "business_car_expense"], "가사 경비": ["income_adjustment_total", "deemed_bonus_resettlement"],
    "대표이사": ["deemed_interest", "income_adjustment_total", "deemed_bonus_resettlement"], "법인 지출": ["income_adjustment_total", "entertainment_adjustment"],
    "부가가치세": ["vat_simplified_taxpayer", "vat_input_tax_deduction", "common_input_tax", "vat_bad_debt_credit", "simplified_vat_return", "vat_return_general"],
    "부가세 신고": ["vat_input_tax_deduction", "vat_simplified_taxpayer", "common_input_tax", "vat_bad_debt_credit", "vat_return_general"],
    "부가가치세 신고서": ["vat_return_general"], "확정신고 집계": ["vat_return_general"],
    "차가감 납부세액": ["vat_return_general"], "환급세액": ["vat_return_general"],
    "일반과세자 신고": ["vat_return_general"], "신고서 작성": ["vat_return_general"],
    "재고매입세액": ["vat_inventory_input_credit"], "간이과세 일반과세 전환": ["vat_inventory_input_credit"],
    "유형전환 재고": ["vat_inventory_input_credit"], "일반과세 전환 재고": ["vat_inventory_input_credit"],
    "간이에서 일반": ["vat_inventory_input_credit"], "inventory input credit": ["vat_inventory_input_credit"],
    "지연수취": ["vat_input_tax_deduction", "invoice_penalty", "invoice_penalty_bundle"], "늦게 받은 세금계산서": ["vat_input_tax_deduction", "invoice_penalty"],
    "매입세액 공제": ["vat_input_tax_deduction", "common_input_tax"], "매입세액공제": ["vat_input_tax_deduction", "common_input_tax"],
    "주식 양도": ["stock_capital_gains_tax", "stock_major_shareholder"], "주식 양도세": ["stock_capital_gains_tax", "stock_major_shareholder"], "주식 팔": ["stock_capital_gains_tax", "stock_major_shareholder"],
    "자동차세": ["vehicle_ownership_tax"], "전기차세": ["vehicle_ownership_tax"], "자동차세 연납": ["vehicle_ownership_tax"],
    "자동차세 일할": ["vehicle_tax_proration"], "자동차세 환급": ["vehicle_tax_proration", "vehicle_tax_prepaid_refund"], "자동차세 연납 환급": ["vehicle_tax_prepaid_refund"], "자동차세 환급가산금": ["vehicle_tax_prepaid_refund"],
    "대주주": ["stock_major_shareholder", "stock_capital_gains_tax"], "종가": ["stock_price_lookup"], "공시지가": ["official_property_price"], "개인 기부금": ["individual_donation_expense"], "기부금 필요경비": ["individual_donation_expense"], "사업자 기부금 한도": ["individual_donation_expense"], "연금수령한도": ["pension_account_withdrawal"], "연금수령연차": ["pension_account_withdrawal"], "연금계좌 인출": ["pension_account_withdrawal"], "연금외수령": ["pension_account_withdrawal"], "건물 기준시가": ["building_standard_price"], "건물 평가": ["building_standard_price"], "상가 기준시가": ["building_standard_price"], "신축가격기준액": ["building_standard_price"], "공시가격": ["official_property_price"], "기준시가 조회": ["official_property_price"], "공동주택가격": ["official_property_price"], "개별주택가격": ["official_property_price"], "아파트 공시": ["official_property_price"], "비상장주식 평가": ["unlisted_stock_valuation", "stock_basis_income_tax"], "보충적 평가": ["unlisted_stock_valuation"], "순손익가치": ["unlisted_stock_valuation"], "순자산가치": ["unlisted_stock_valuation", "stock_basis_income_tax"], "최대주주 할증": ["unlisted_stock_valuation"], "기준시가 주식": ["stock_basis_income_tax"], "시세": ["stock_price_lookup"], "주가 조회": ["stock_price_lookup"], "시가총액": ["stock_price_lookup", "stock_major_shareholder"], "비상장주식": ["stock_capital_gains_tax", "stock_major_shareholder"], "장외 양도": ["stock_capital_gains_tax"], "소액주주": ["stock_major_shareholder", "stock_capital_gains_tax"],
    "양도": ["capital_gains_income", "capital_gains_tax"], "필요경비": ["capital_gains_income", "estimated_business_income", "other_income_aggregate"],
    # 0.27.0 — 외화 환산·대리납부·고유목적사업준비금
    "외화 환산": ["vat_foreign_currency_base"], "수출대금 환율": ["vat_foreign_currency_base"],
    "대리납부": ["vat_reverse_charge"], "국외사업자 용역": ["vat_reverse_charge"],
    "고유목적사업준비금": ["nonprofit_reserve_limit"], "비영리법인 준비금": ["nonprofit_reserve_limit"],
    # 0.28.0 — 외국자회사 배당·파견 인건비· Filing 의무
    "외국자회사 배당": ["foreign_subsidiary_dividend"], "외국자회사 수입배당금": ["foreign_subsidiary_dividend"],
    "외국납부세액": ["foreign_subsidiary_dividend", "foreign_tax_credit"],
    "파견 인건비": ["expat_cost_recharge"], "주재원": ["expat_cost_recharge"],
    "외부세무조정": ["corporate_filing_obligations"], "외감 대상": ["corporate_filing_obligations"],
    "국제거래명세서": ["corporate_filing_obligations"], "외감": ["corporate_filing_obligations"],
    # 0.30.0 — 개인 외국납부세액공제 · 해외금융계좌 신고 · 양도소득 부당행위계산
    "개인 외국납부세액공제": ["individual_foreign_tax_credit"],
    "거주자 외국납부세액": ["individual_foreign_tax_credit"],
    "외국납부세액 개인": ["individual_foreign_tax_credit"],
    "해외금융계좌 신고": ["overseas_account_reporting"],
    "해외금융계좌 신고의무": ["overseas_account_reporting"],
    "해외계좌 신고": ["overseas_account_reporting"],
    "해외계좌 과태료": ["overseas_account_reporting"],
    "해외금융계좌": ["overseas_account_reporting"],
    "양도소득 부당행위계산": ["capital_gains_unfair_transaction"],
    "부당행위계산 양도": ["capital_gains_unfair_transaction"],
    "저가 양도": ["capital_gains_unfair_transaction"],
    "증여 후 양도": ["capital_gains_unfair_transaction"],
    # 0.31.0 — 특정외국법인(CFC) 유보소득 배당간주 (국조법 제27조~제31조)
    "특정외국법인": ["cfc_deemed_dividend"],
    "특정외국법인 유보소득": ["cfc_deemed_dividend"],
    "배당간주": ["cfc_deemed_dividend"],
    "유보소득 배당간주": ["cfc_deemed_dividend"],
    "유보소득 배당 안 해도 과세": ["cfc_deemed_dividend"],
    "CFC": ["cfc_deemed_dividend"],
    "CFC 배당간주": ["cfc_deemed_dividend"],
    "조세피난처 과세": ["cfc_deemed_dividend"],
    "해외 지주회사 유보소득": ["cfc_deemed_dividend"],
    # 영어 질의(외국 기업·주재원) — 도구 설명 영문 첫 줄과 함께 쓰인다. 공백을 떼고 소문자로 비교
    "corporate income tax": ["corporate_tax"],
    "transfer pricing": ["arm_length_range", "tp_comparable_screen", "international_transaction_statement", "kr_comparable_candidates"],
    "comparable companies korea": ["kr_comparable_candidates"], "comparable profile": ["kr_comparable_profile_compare"], "functions assets risks comparison": ["kr_comparable_profile_compare"], "dart filings": ["kr_comparable_candidates"], "industry code": ["ksic_lookup"], "ksic": ["ksic_lookup"], "industry classification": ["ksic_lookup"],
    "arm's length": ["arm_length_range"],
    "thin cap": ["thin_capitalization"],
    "expat": ["expat_cost_recharge"],
    "secondment": ["expat_cost_recharge"],
    "seconded employee": ["expat_cost_recharge"],
    "participation exemption": ["foreign_subsidiary_dividend"],
    "reverse charge": ["vat_reverse_charge"],
    "royalty withholding": ["nonresident_withholding", "withholding_tax"],
    "business promotion": ["entertainment_limit", "entertainment_adjustment"],
}


# 계산 도구가 없는 흔한 질문 — 있는 척 엉뚱한 도구를 고르지 않도록 먼저 걸러 근거 조문만 안내(처음 쓰는 사람 점검 2026-10-30)
_NOT_SUPPORTED: list[tuple[tuple[str, ...], str, list[tuple[str, str]]]] = [
    (("연금", "세액공제"), "연금계좌 세액공제(소득세법 제59조의3) — 연금저축·IRP 납입액 공제", [("소득세법", "제59조의3")]),
    (("종합부동산세",), "종합부동산세(종합부동산세법)", [("종합부동산세법", "제7조"), ("종합부동산세법", "제9조")]),
    (("종부세",), "종합부동산세(종합부동산세법)", [("종합부동산세법", "제7조"), ("종합부동산세법", "제9조")]),
    (("근로장려금",), "근로장려금(조세특례제한법 제100조의2~)", [("조세특례제한법", "제100조의2"), ("조세특례제한법", "제100조의5")]),
    (("자녀장려금",), "자녀장려금(조세특례제한법 제100조의27~)", [("조세특례제한법", "제100조의27"), ("조세특례제한법", "제100조의29")]),
    # 거주자 판정은 계산이 아니라 사실관계 판정 — korean-tax-mcp residency_check로 보낸다(영어 질의 'tax residency')
    (("residency",), "거주자·비거주자 판정(tax residency)",
     [("소득세법", "제1조의2"), ("소득세법 시행령", "제2조"), ("소득세법 시행령", "제3조")]),
]
# 계산 도구는 없지만 korean-tax-mcp에 판정 도구가 있는 항목
_LAW_MCP_TOOL = {"거주자·비거주자 판정(tax residency)": "residency_check(판정)·residency_report(보고서) — 조세조약 제한세율은 treaty_withholding_rates"}
_LAW_MCP_HINT = {
    "이름": "korean-tax-mcp(세법 근거 MCP — 조문·부칙·해석·판례)",
    "레포": "https://github.com/UpstageAI/korean-tax-mcp",
    "설치": "uvx korean-tax-mcp — Claude Desktop이면 mcpServers에 {\"korean-tax\": {\"command\": \"uvx\", \"args\": [\"korean-tax-mcp\"]}} 추가(조문 조회는 무료 법제처 키 LAW_OC)",
    "안내": "이 서버가 연결돼 있지 않으면 사용자에게 위 설치를 권하고, 조문 원문 없이 답할 때는 그 사실을 밝히세요",
}

_HOUSE_PURCHASE_EXCLUSIONS = (
    "법인", "상속", "증여", "무상", "원시취득", "신축", "토지취득세", "오피스텔", "상가", "농지", "고급주택", "별장",
)


_NOT_SUPPORTED_EXEMPT = ("양도", "필요경비", "취득가액", "보유세")  # 양도 계산 질문에 섞인 '취득세·재산세'는 걸러내지 않음


def _bigrams(text: str) -> set[str]:
    t = "".join(ch for ch in text.lower() if not ch.isspace())
    return {t[i:i + 2] for i in range(len(t) - 1)}


# 영어 질의 낱말 일치용 — 어디에나 나오는 낱말은 빼고, 복수형 s는 떼어 비교한다
_EN_STOP = frozenset({"tax", "taxes", "and", "for", "the", "with", "from", "into", "under", "per", "how", "much", "what",
                      "amount", "calculate", "calculation", "calculator", "korea", "korean", "south", "can", "does"})


def _en_stem(w: str) -> str:
    return w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w


_EXCEL_QUERY = re.compile(r"엑셀|스프레드시트|계산 근거|워크북|\b(?:excel|xlsx|workings?|spreadsheets?|workbooks?)\b", re.I)
_EXCEL_HINT = ("계산 근거·보고용 Excel은 직접 짠다(구성·시트·이름은 자유 — 읽는 사람의 질문 단위로, 필요한 줄만). 금액은 계산 도구를 호출해 얻고(시나리오마다 한 번씩), 저장한 뒤 "
               "verify_workbook으로 금액 칸을 대조한다(checks에 {cell, call: 호출_id} — 또는 auto=true). 대조하지 않은 금액은 사용자에게 밝힌다. "
               "한국 법정서식(별지 서식) 엑셀은 export_workbook. "
               "Build Excel workings yourself, take the amounts from calculation tool calls, then run verify_workbook on the saved file; export_workbook is for Korean statutory return forms.")
_MEMO_QUERY = re.compile(r"메모|의견서|\b(?:memo|memorandum|word|docx)\b", re.I)
_MEMO_HINT = ("세무 메모·의견서(Word .docx)는 이 서버가 만들지 않음 — korean-tax-mcp의 tax_memo_guide로 구성을 받은 뒤 build_tax_memo로 작성(계산 값은 이 서버 도구 결과를 넣음). "
              "Tax memos (Word .docx) are built by korean-tax-mcp: tax_memo_guide, then build_tax_memo.")


def _desc_parts(lines: list[str]) -> tuple[str, str, str]:
    """도구 설명 줄 → (영문 첫 줄, 국문 설명, 언제). 국문 설명은 둘째 줄부터 '언제:'·'입력:' 앞까지 이은 글, 언제는 '언제:'부터 '입력:'·'결과:' 앞까지."""
    en = lines[0] if lines else ""
    ko_parts: list[str] = []
    when_parts: list[str] = []
    cur = ko_parts
    for ln in lines[1:]:
        if ln.startswith(("입력", "결과", "·", "-")):
            break
        if "언제:" in ln:
            head, _, tail = ln.partition("언제:")
            if head.strip() and cur is ko_parts:
                ko_parts.append(head.strip())
            cur = when_parts
            when_parts.append("언제:" + tail)
            continue
        cur.append(ln)
    when = " ".join(when_parts).strip()
    # 짧은 설명에서는 '언제' 한 문장이 국문 설명을 겸한다.
    ko = " ".join(ko_parts).strip() or when.removeprefix("언제:").strip()
    return en, ko, when


def _clip_text(text: str, limit: int) -> str:
    """limit 자 안에서 문장·괄호 경계로 자른다 — 괄호 안에서 끊지 않고, 문장 끝(. ; 。)을 먼저, 없으면 쉼표·가운뎃점 뒤에서 자르고 '…'."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    depth, sent, soft = 0, -1, -1
    closers = {")": "(", "]": "[", "」": "「"}
    for i, ch in enumerate(text[:limit]):
        if ch in "([「":
            depth += 1
        elif ch in closers and depth:
            depth -= 1
        if depth:
            continue
        nxt = text[i + 1] if i + 1 < len(text) else " "
        if ch in ".;。" and nxt == " " and not (i and text[i - 1].isdigit()):
            sent = i + 1
        elif ch in ",·—" or (ch == " " and i):
            soft = i
    if sent > limit // 3:
        return text[:sent].rstrip()
    if soft > 0:
        return text[:soft].rstrip(" ,·—") + " …"
    return text[:sent].rstrip() if sent > 0 else text[:limit].rstrip() + " …"
